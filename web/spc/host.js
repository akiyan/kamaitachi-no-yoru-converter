// The driver's 65816-side upload and command protocol (decoder/tools/spc_host.py).
import { SPC700, SAMPLE_CYCLES } from './core.js';
import { DSP } from './dsp.js';

const SEQUENCES = 0x2382ec, SAMPLE_LISTS = 0x00de18;
export const SAMPLES = 0x108000;
const PLAY = 0x0c, SEQUENCE = 0x10, SAMPLE = 0, CONTROL = 5;
export const SPC_CLOCK = 1024000;

const lorom = addr => (addr >> 16) * 32768 + (addr & 32767);
function word(rom, at) {
  if (at + 1 >= rom.length) throw new RangeError('Truncated SPC data');
  return rom[at] | (rom[at + 1] << 8);
}

function driver(rom, dsp) {
  const ram = new Uint8Array(65536);
  let offset = 0x3a3f;
  while (true) {
    const length = word(rom, offset), dest = word(rom, offset + 2);
    if (!length) return new SPC700(ram, dsp, dest);
    offset += 4;
    ram.set(rom.subarray(offset, offset + length), dest);
    offset += length;
  }
}

export function tableRecord(rom, table, index) {
  let offset = lorom(table);
  for (let i = 0; i < index; i++) offset += word(rom, offset) + 2;
  return [offset + 2, word(rom, offset)];
}

export function sampleLists(rom, sequence) {
  let offset = lorom(SAMPLE_LISTS);
  for (let i = 0; i < sequence; i++) offset += rom[offset] + 2;
  const total = rom[offset], before = rom[offset + 1];
  offset += 2;
  if (!(offset + total <= rom.length)) throw new RangeError('Truncated sample list');
  const ids = rom.subarray(offset, offset + total);
  return [ids.subarray(0, before), ids.subarray(before)];
}

export function soundDescriptor(rom, logical) {
  if (!Number.isInteger(logical) || logical < 0 || logical > 255) {
    throw new RangeError('Logical sound ID must fit in one byte');
  }
  const descriptor = word(rom, 0xbbcb + logical * 2);
  return [descriptor & 255, (descriptor >> 8) & 127];
}

export class Host {
  constructor(rom, timeout = SPC_CLOCK * 4) {
    this.rom = rom;
    this.dsp = new DSP();
    this.spc = driver(rom, this.dsp);
    this.timeout = timeout;
    this.strobe = this.toggle = 0;
    this.started = 0;
    this.acknowledged = () => !((this.spc.out_ports[0] ^ this.toggle) & 128);
    this.keyed = 0;
    this.level = this.dsp.level;
  }

  runUntil(condition, step = 64) {
    const limit = this.spc.cycles + this.timeout;
    while (!condition()) {
      if (this.spc.cycles > limit) throw new Error(`SPC did not respond: ports ${this.spc.out_ports}`);
      this.spc.run(step);
    }
  }

  boot() {
    const input = this.spc.in_ports, output = this.spc.out_ports;
    input.set([0x43, 0x68, 0x75, 0x6e]);
    this.runUntil(() => output[0] === 0x53 && output[1] === 0x4f && output[2] === 0x46 && output[3] === 0x54);
    input[0] = 0;
    this.runUntil(() => output[0] === 0);
  }

  packet(values, data) {
    this.runUntil(this.acknowledged);
    this.toggle ^= 128;
    this.spc.in_ports.set(values, 1);
    this.strobe ^= 1;
    this.spc.in_ports[0] = (data ? 128 : 0) | this.strobe;
  }

  command(...values) {
    this.packet(values, false);
    this.runUntil(this.acknowledged);
    return this.spc.out_ports[0];
  }

  upload(command, index, table) {
    if (!(this.command(command, index) & 64)) return false;
    const [start, length] = tableRecord(this.rom, table, index);
    if (!(this.command(length & 255, length >> 8) & 64)) return false;
    // Include the final packet even when the length is an exact multiple of three.
    for (let at = start; at <= start + length; at += 3) {
      this.packet(this.rom.subarray(at, at + 3), true);
    }
    return true;
  }

  play(sequence, control = 0, deferredDelay = 0) {
    const [before, after] = sampleLists(this.rom, sequence);
    let reply = this.command(PLAY, sequence, control);
    if (!(reply & 64)) {
      this.upload(SEQUENCE, sequence, SEQUENCES);
      for (const id of before) this.upload(SAMPLE, id, SAMPLES);
      reply = this.command(PLAY, sequence, control);
    }
    if (!(reply & 64)) throw new Error(`SPC did not start sound ${sequence}: reply ${reply.toString(16)}`);
    this.started = this.spc.cycles;
    if (!(reply & 32) && after.length) {
      this.spc.run(deferredDelay);
      for (const id of after) this.upload(SAMPLE, id, SAMPLES);
    }
    return reply;
  }

  control(sequence, program) { return this.command(CONTROL, sequence, program); }

  // As in gg_sfx.py, level and keyed include the DSP tick of a possible
  // instruction overrun, but only the requested number of frames goes to PCM.
  render(samples) {
    const pcm = new Int16Array(samples * 2);
    this.dsp.pcm = pcm;
    this.dsp.cursor = this.dsp.keyed = 0;
    this.level.fill(0);
    this.spc.run(samples * SAMPLE_CYCLES);
    this.keyed = this.dsp.keyed;
    this.dsp.pcm = null;
    return pcm;
  }
}
