// Synchronous worker API. Input is a headerless Uint8Array. Event rows are
// the tuples of converter/common/rom_song.py expressed as JavaScript arrays.
import { SAMPLE_CYCLES } from './core.js';
import { DSP } from './dsp.js';
import { Host, SAMPLES, sampleLists, soundDescriptor, tableRecord } from './host.js';
export { Host, SPC_CLOCK, soundDescriptor } from './host.js';

export const DSP_RATE = 32040;
const STEP = 32, HEAD = Math.floor(DSP_RATE * 60 / 1000);
const mean = (sum, count) => count ? sum / count : 0;

class Trace {
  constructor(dsp, logical, ids, byDSP) {
    this.dsp = dsp;
    this.logical = logical;
    this.ids = ids;
    this.byDSP = byDSP;
    this.events = [];
    this.now = 0;
    this.power = new Float64Array(8);
    this.head = new Float64Array(8);
    this.loud = new Float64Array(8);
    this.loudHead = new Float64Array(8);
    this.count = new Uint32Array(8);
    this.heads = new Uint32Array(8);
  }

  gain(i) {
    const signed = this.dsp.signed;
    return Math.abs(signed[i << 4]) + Math.abs(signed[(i << 4) | 1]);
  }

  pitch(base) {
    const regs = this.dsp.regs;
    return regs[base + 2] | ((regs[base + 3] & 63) << 8);
  }

  sample() {
    for (let i = 0; i < 8; i++) {
      const output = this.dsp.voices[i].output;
      if (!output) continue;
      const heard = output * (this.gain(i) / 256);
      this.power[i] += output * output;
      this.loud[i] += heard * heard;
      this.count[i]++;
      if (this.heads[i] < HEAD) {
        this.head[i] += output * output;
        this.loudHead[i] += heard * heard;
        this.heads[i]++;
      }
    }
    if (this.byDSP) this.now++;
  }

  level(i) {
    this.events.push(
      [this.now, 'level', i, mean(this.power[i], this.count[i])],
      [this.now, 'head', i, mean(this.head[i], this.heads[i])],
      [this.now, 'loud', i, mean(this.loud[i], this.count[i]), mean(this.loudHead[i], this.heads[i])],
    );
    this.power[i] = this.head[i] = this.loud[i] = this.loudHead[i] = 0;
    this.count[i] = this.heads[i] = 0;
  }

  write(address, value) {
    const regs = this.dsp.regs;
    if (address === 0x4c || address === 0x5c) {
      for (let i = 0; i < 8; i++) {
        if (!(value & (1 << i))) continue;
        this.level(i);
        if (address === 0x4c) {
          const srcn = regs[(i << 4) + 4];
          if (srcn >= this.ids.length) {
            throw new Error(`Sound ${this.logical}: voice ${i} plays sample number ${srcn} not loaded`);
          }
          this.events.push([this.now, 'on', i, this.ids[srcn], this.pitch(i << 4), this.gain(i) >> 1]);
        } else {
          this.events.push([this.now, 'off', i]);
        }
      }
      return;
    }
    const voice = address >> 4, base = address & 0x70;
    switch (address & 15) {
      case 0: case 1:
        this.events.push([this.now, 'vol', voice, this.gain(voice) >> 1]);
        break;
      case 3:
        this.events.push([this.now, 'pitch', voice, this.pitch(base)]);
        break;
      case 5: case 6: case 7:
        this.events.push([this.now, 'env', voice, regs[base + 5], regs[base + 6], regs[base + 7],
                          mean(this.loud[voice], this.count[voice])]);
        break;
    }
  }
}

export function trace(rom, logical, seconds, clock = 'render', control = null, controls = [], progress) {
  const [sequence, first] = soundDescriptor(rom, logical);
  const [before, after] = sampleLists(rom, sequence);
  const host = new Host(rom);
  host.boot();
  const observer = new Trace(host.dsp, logical, [...before, ...after], clock === 'dsp');
  host.dsp.observer = observer;
  host.play(sequence, control ?? first);
  const pending = [...controls].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  let next = 0;
  let tenths = 1;
  progress?.(0);
  // DSP time advances even inside play/control; render time only changes at
  // block boundaries. No PCM needs to be allocated or retained for a trace.
  while (observer.now < seconds * DSP_RATE) {
    while (next < pending.length && observer.now >= pending[next][0] * DSP_RATE) {
      host.control(sequence, pending[next++][1]);
    }
    host.spc.run(STEP * SAMPLE_CYCLES);
    if (!observer.byDSP) observer.now += STEP;
    if (progress && observer.now >= tenths * (DSP_RATE / 10) && tenths / 10 < seconds) {
      progress(tenths++ / 10);
    }
  }
  for (let i = 0; i < 8; i++) {
    if (observer.count[i]) observer.level(i);
  }
  progress?.(seconds);
  return observer.events;
}

// Python round() chooses the even integer on ties.
function round(value) {
  const floor = Math.floor(value);
  return value - floor === 0.5 ? floor + (floor & 1) : Math.round(value);
}

export function echoOf(rom, logical, control = null, seconds = 2.5) {
  const [sequence, first] = soundDescriptor(rom, logical);
  const host = new Host(rom);
  host.boot();
  host.play(sequence, control ?? first);
  const count = round(seconds * DSP_RATE / STEP / 64);
  for (let i = 0; i < count; i++) host.spc.run(STEP * 64 * SAMPLE_CYCLES);
  const { regs, signed } = host.dsp;
  const voices = [0, 1, 2, 3, 4, 5, 6, 7];
  return {
    evol: signed[0x2c], efb: signed[0x0d], edl: regs[0x7d] & 15,
    fir: voices.map(i => signed[(i << 4) | 15]),
    voices: voices.filter(i => regs[0x4d] & (1 << i)),
  };
}

// decoder/tools/render_sample.py: one sample record, without running the
// driver. Use the same DSP for its envelope, interpolation and optional echo.
export function renderSample(rom, sampleId, pitch, adsr1 = null, adsr2 = null, gain = null,
                             seconds = 2, echo = null) {
  const directory = 0x200, brrStart = 0x1000;
  const [start, length] = tableRecord(rom, SAMPLES, sampleId);
  const brr = rom.subarray(start + 7, start + length);
  if (!brr.length || brr.length % 9 || brrStart + brr.length > 0x10000) {
    throw new Error(`Unexpected BRR length for sample ${sampleId}`);
  }
  const dsp = new DSP(1); // No driver can key on any other voice here.
  const ram = dsp.ram = new Uint8Array(65536);
  ram.set(brr, brrStart);
  const loop = brrStart + Math.min(rom[start] | (rom[start + 1] << 8), brr.length - 9);
  ram.set([brrStart & 255, brrStart >> 8, loop & 255, loop >> 8], directory);
  const regs = dsp.regs;
  regs[0x5d] = directory >> 8;
  regs[0x6c] = 0x20;
  regs[0x0c] = regs[0x1c] = 0x7f;
  regs.set([0x7f, 0x7f, pitch & 255, (pitch >> 8) & 63, 0,
            adsr1 ?? rom[start + 2], adsr2 ?? rom[start + 3], gain ?? rom[start + 4]]);
  if (echo) {
    const page = (brrStart + brr.length + 255) >> 8;
    const delay = echo.edl & 15;
    if ((page << 8) + delay * 0x800 > 0x10000) {
      throw new Error(`No room for the echo buffer after sample ${sampleId}`);
    }
    regs[0x6c] = 0;
    regs[0x6d] = page;
    regs[0x7d] = delay;
    regs[0x0d] = echo.efb;
    regs[0x2c] = regs[0x3c] = echo.evol;
    regs[0x4d] = 1;
    echo.fir.forEach((value, index) => { regs[15 | (index << 4)] = value; });
  }
  dsp.write(0x4c, 1);
  const frames = Math.max(0, round(seconds * DSP_RATE));
  const pcm = dsp.pcm = new Int16Array(frames * 2);
  let started = false, end = 0;
  for (let i = 0; i < frames; i++) {
    dsp.sample();
    // Compact the completed stereo pair in place, keeping only the left channel.
    pcm[i] = pcm[2 * i];
    if (pcm[i]) end = i + 1;
    if (dsp.voices[0].env) started = true;
    else if (started && !echo) break;
  }
  return pcm.slice(0, end);
}
