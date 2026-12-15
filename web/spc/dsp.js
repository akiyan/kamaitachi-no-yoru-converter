// Per-sample model from decoder/tools/sdsp.py. Keep the individual wrap,
// saturation and rounding stages: changing their order changes note levels.
import { GAUSS } from './tables.js';

const RATES = [30721, 2048, 1536, 1280, 1024, 768, 640, 512, 384, 320, 256, 192, 160, 128, 96, 80,
               64, 48, 40, 32, 24, 20, 16, 12, 10, 8, 6, 5, 4, 3, 2, 1];
const OFFSETS = [1, ...Array.from({ length: 30 }, (_, i) => [0, 1040, 536][i % 3]), 0];
const ATTACK = 0, DECAY = 1, SUSTAIN = 2, RELEASE = 3;
const clamp = v => Math.max(-32768, Math.min(32767, v));
const s16 = v => (v << 16) >> 16;
const word = (ram, addr) => ram[addr] | (ram[(addr + 1) & 0xffff] << 8);

class Voice {
  constructor() {
    this.buf = new Int16Array(24);
    this.pos = this.phase = this.addr = this.delay = 0;
    this.offset = 1;
    this.mode = RELEASE;
    this.env = this.hidden = this.output = 0;
  }

  decode(ram, header) {
    const shift = header >> 4, filter = header & 12;
    const at = (this.addr + this.offset) & 0xffff;
    let data = (ram[at] << 8) | ram[(at + 1) & 0xffff];
    const buf = this.buf;
    let pos = this.pos;
    for (let i = 0; i < 4; i++, pos++) {
      let sample = (s16(data) >> 12) << shift >> 1;
      data <<= 4;
      if (shift >= 13) sample = sample < 0 ? -2048 : 0;
      const p1 = buf[pos + 11], p2 = buf[pos + 10] >> 1;
      if (filter >= 8) {
        sample += p1 - p2;
        if (filter === 8) sample += (p2 >> 4) + ((p1 * -3) >> 6);
        else sample += ((p1 * -13) >> 7) + ((p2 * 3) >> 4);
      } else if (filter) {
        sample += (p1 >> 1) + (-p1 >> 5);
      }
      buf[pos] = buf[pos + 12] = clamp(sample) * 2;
    }
    this.pos = pos % 12;
  }

  interpolate() {
    const k = (this.phase >> 4) & 255, start = (this.phase >> 12) + this.pos;
    const b = this.buf;
    let out = (GAUSS[255 - k] * b[start]) >> 11;
    out += (GAUSS[511 - k] * b[start + 1]) >> 11;
    out += (GAUSS[256 + k] * b[start + 2]) >> 11;
    return clamp(s16(out) + ((GAUSS[k] * b[start + 3]) >> 11)) & ~1;
  }

  envelope(dsp, base) {
    let env = this.env;
    if (this.mode === RELEASE) {
      this.env = Math.max(0, env - 8);
      return;
    }
    const adsr = dsp.regs[base + 5];
    let data, rate;
    if (adsr & 128) {
      data = dsp.regs[base + 6];
      if (this.mode >= DECAY) {
        env--;
        env -= env >> 8;
        rate = this.mode === DECAY ? ((adsr >> 3) & 14) + 16 : data & 31;
      } else {
        rate = (adsr & 15) * 2 + 1;
        env += rate < 31 ? 32 : 1024;
      }
    } else {
      data = dsp.regs[base + 7];
      const mode = data >> 5;
      rate = data & 31;
      if (mode < 4) {
        env = data * 16;
        rate = 31;
      } else if (mode === 4) {
        env -= 32;
      } else if (mode === 5) {
        env--;
        env -= env >> 8;
      } else {
        env += mode === 7 && (this.hidden >>> 0) >= 0x600 ? 8 : 32;
      }
    }
    if ((env >> 8) === (data >> 5) && this.mode === DECAY) this.mode = SUSTAIN;
    this.hidden = env;
    if (env < 0 || env > 2047) {
      env = env < 0 ? 0 : 2047;
      if (this.mode === ATTACK) this.mode = DECAY;
    }
    if (dsp.due(rate)) this.env = env;
  }
}

export class DSP {
  constructor(voiceCount = 8) {
    this.ram = null;
    this.regs = new Uint8Array(128);
    this.signed = new Int8Array(this.regs.buffer);
    this.regs[0x6c] = 0xe0;
    this.voices = Array.from({ length: voiceCount }, () => new Voice());
    this.counter = this.newKon = 0;
    this.everyOther = true;
    this.noise = 0x4000;
    this.history = new Int16Array(16);
    this.histPos = this.echoOffset = this.echoLength = 0;
    this.main = new Int16Array(2);
    this.echoIn = new Int16Array(2);
    this.echoOut = new Int16Array(2);
    // The caller may request PCM, register/voice tracing, or neither.
    // Incoming commands can clock the DSP outside a render request.
    this.pcm = null;
    this.cursor = 0;
    this.keyed = 0;
    this.level = new Float64Array(8);
    this.observer = null;
  }

  write(addr, value) {
    this.regs[addr] = addr === 0x7c ? 0 : value;
    if (addr === 0x4c) {
      this.newKon = value;
      this.keyed |= value;
    }
    if (this.observer) this.observer.write(addr, value);
  }

  due(rate) { return (this.counter + OFFSETS[rate]) % RATES[rate] === 0; }

  echoInput(ptr) {
    const hist = this.history;
    this.histPos = (this.histPos + 2) & 15;
    for (let ch = 0; ch < 2; ch++) {
      const pos = this.histPos + ch;
      hist[pos] = s16(word(this.ram, (ptr + ch * 2) & 0xffff)) >> 1;
      let total = 0;
      for (let i = 0; i < 7; i++) {
        total += (hist[(pos + 2 + i * 2) & 15] * this.signed[(i << 4) | 15]) >> 6;
      }
      this.echoIn[ch] = clamp(s16(total) + s16((hist[pos] * this.signed[0x7f]) >> 6)) & ~1;
      this.main[ch] = this.echoOut[ch] = 0;
    }
  }

  mix(ptr, flags) {
    const signed = this.signed;
    for (let ch = 0; ch < 2; ch++) {
      if (this.pcm && this.cursor < this.pcm.length) {
        const dry = s16((this.main[ch] * signed[0x0c | (ch << 4)]) >> 7);
        const wet = s16((this.echoIn[ch] * signed[0x2c | (ch << 4)]) >> 7);
        this.pcm[this.cursor++] = flags & 64 ? 0 : clamp(dry + wet);
      }
      if (!(flags & 32)) {
        const addr = (ptr + ch * 2) & 0xffff;
        const feedback = s16((this.echoIn[ch] * signed[0x0d]) >> 7);
        const value = clamp(this.echoOut[ch] + feedback) & ~1;
        this.ram[addr] = value;
        this.ram[(addr + 1) & 0xffff] = value >> 8;
      }
    }
    this.echoOffset += 4;
    if (this.echoOffset >= this.echoLength) this.echoOffset = 0;
  }

  sample() {
    const regs = this.regs, ram = this.ram, flags = regs[0x6c];
    this.counter = this.counter ? this.counter - 1 : 30719;
    if (this.due(flags & 31)) {
      const feedback = (this.noise << 13) ^ (this.noise << 14);
      this.noise = (feedback & 0x4000) ^ (this.noise >> 1);
    }
    this.everyOther = !this.everyOther;
    const kon = this.everyOther ? this.newKon : 0;
    const koff = this.everyOther ? regs[0x5c] : 0;
    this.newKon &= ~kon;
    if (!this.echoOffset) this.echoLength = (regs[0x7d] & 15) * 2048;
    const ptr = ((regs[0x6d] << 8) + this.echoOffset) & 0xffff;
    this.echoInput(ptr);

    const pmon = regs[0x2d], non = regs[0x3d], eon = regs[0x4d], dir = regs[0x5d] << 8;
    let endx = regs[0x7c], previous = 0;
    for (let i = 0; i < this.voices.length; i++) {
      const v = this.voices[i], bit = 1 << i, base = i << 4;
      let pitch = regs[base + 2] | ((regs[base + 3] & 63) << 8);
      if (i && (pmon & bit)) pitch += ((previous >> 5) * pitch) >> 10;
      if (v.delay) {
        if (v.delay === 5) {
          v.addr = word(ram, (dir + regs[base + 4] * 4) & 0xffff);
          v.offset = 1;
          v.pos = 0;
        }
        v.env = v.hidden = 0;
        v.delay--;
        v.phase = (v.delay & 3) ? 0x4000 : 0;
        pitch = 0;
      }
      const raw = (non & bit) ? s16(this.noise * 2) : v.interpolate();
      const out = ((raw * v.env) >> 11) & ~1;
      previous = v.output = out;
      regs[base + 8] = v.env >> 4;
      regs[base + 9] = out >> 8;
      const header = ram[v.addr];
      if ((flags & 128) || (header & 3) === 1) {
        v.mode = RELEASE;
        v.env = 0;
      }
      if (koff & bit) v.mode = RELEASE;
      if (kon & bit) {
        v.delay = 5;
        v.mode = ATTACK;
        endx &= ~bit;
      }
      if (!v.delay) v.envelope(this, base);
      if (v.phase >= 0x4000) {
        v.decode(ram, header);
        v.offset += 2;
        if (v.offset >= 9) {
          v.addr = (v.addr + 9) & 0xffff;
          if (header & 1) {
            v.addr = word(ram, (dir + regs[base + 4] * 4 + 2) & 0xffff);
            endx |= bit;
          }
          v.offset = 1;
        }
      }
      v.phase = Math.min((v.phase & 0x3fff) + pitch, 0x7fff);
      if (out) {
        if (this.pcm) this.level[i] += Math.abs(out);
        for (let ch = 0; ch < 2; ch++) {
          const amp = (out * this.signed[base + ch]) >> 7;
          this.main[ch] = clamp(this.main[ch] + amp);
          if (eon & bit) this.echoOut[ch] = clamp(this.echoOut[ch] + amp);
        }
      }
    }
    regs[0x7c] = endx;
    this.mix(ptr, flags);
    if (this.observer) this.observer.sample();
  }
}
