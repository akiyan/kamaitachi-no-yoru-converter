// SPC700 bus, timers and instruction timing, matching decoder/tools/spc_core.py.
import { CYCLES } from './tables.js';

const N = 128, V = 64, P = 32, B = 16, H = 8, I = 4, Z = 2, C = 1;
const BRANCH_FLAGS = [N, V, C, Z];
const PERIOD = [128, 128, 16];
export const SAMPLE_CYCLES = 32;

export class SPC700 {
  constructor(ram, dsp, pc = 0x200) {
    this.ram = dsp.ram = ram;
    this.dsp = dsp;
    this.pc = pc;
    this.sp = 0xef;
    this.a = this.x = this.y = this.psw = 0;
    this.cycles = 0;
    this.nextSample = SAMPLE_CYCLES;
    this.in_ports = new Uint8Array(4);
    this.out_ports = new Uint8Array(4);
    this.dspAddr = 0;
    this.timers = PERIOD.map(period => ({
      period, enabled: false, target: 256, stage: 0, counter: 0, last: 0,
    }));
  }

  syncTimer(i) {
    const t = this.timers[i];
    const ticks = Math.floor((this.cycles - t.last) / t.period);
    t.last += ticks * t.period;
    if (ticks && t.enabled) {
      const total = t.stage + ticks;
      t.counter = (t.counter + Math.floor(total / t.target)) & 15;
      t.stage = total % t.target;
    }
    return t;
  }

  read(addr) {
    if (addr < 0xf0 || addr > 0xff || addr === 0xf8 || addr === 0xf9) return this.ram[addr];
    if (addr === 0xf2) return this.dspAddr;
    if (addr === 0xf3) return this.dsp.regs[this.dspAddr & 127];
    if (addr >= 0xf4 && addr <= 0xf7) return this.in_ports[addr - 0xf4];
    if (addr < 0xfd) return 0;
    const t = this.syncTimer(addr - 0xfd);
    const value = t.counter;
    t.counter = 0;
    return value;
  }

  write(addr, value) {
    if (addr < 0xf0 || addr > 0xff || addr === 0xf8 || addr === 0xf9) {
      this.ram[addr] = value;
    } else if (addr === 0xf1) {
      for (let i = 0; i < 3; i++) {
        const t = this.syncTimer(i);
        const enabled = !!(value & (1 << i));
        if (enabled && !t.enabled) t.stage = t.counter = 0;
        t.enabled = enabled;
      }
      if (value & 16) this.in_ports[0] = this.in_ports[1] = 0;
      if (value & 32) this.in_ports[2] = this.in_ports[3] = 0;
    } else if (addr === 0xf2) {
      this.dspAddr = value;
    } else if (addr === 0xf3) {
      if (this.dspAddr < 128) this.dsp.write(this.dspAddr, value);
    } else if (addr >= 0xf4 && addr <= 0xf7) {
      this.out_ports[addr - 0xf4] = value;
    } else if (addr >= 0xfa && addr <= 0xfc) {
      this.syncTimer(addr - 0xfa).target = value || 256;
    }
  }

  run(cycles) {
    const end = this.cycles + cycles;
    while (this.cycles < end) {
      const limit = Math.min(end, this.nextSample);
      while (this.cycles < limit) {
        const op = this.fetch();
        this.cycles += CYCLES[op] + this.execute(op);
      }
      // Finish the whole instruction before clocking the DSP, even at a run boundary.
      if (this.cycles >= this.nextSample) {
        this.dsp.sample();
        this.nextSample += SAMPLE_CYCLES;
      }
    }
  }

  fetch() {
    const value = this.ram[this.pc];
    this.pc = (this.pc + 1) & 0xffff;
    return value;
  }

  fetch16() { return this.fetch() | (this.fetch() << 8); }
  page() { return (this.psw & P) << 3; }
  dp(offset = 0) { return this.page() | ((this.fetch() + offset) & 255); }
  next(addr) { return (addr & 0xff00) | ((addr + 1) & 255); }
  readWord(addr) { return this.read(addr) | (this.read(this.next(addr)) << 8); }
  writeWord(addr, word) {
    this.write(addr, word & 255);
    this.write(this.next(addr), word >> 8);
  }

  // ALU, load and store opcodes share these eight address forms. Pointers
  // are fetched directly from RAM; only the final operand uses the I/O bus.
  address(mode) {
    switch (mode) {
      case 0x04: return this.dp();
      case 0x05: return this.fetch16();
      case 0x06: return this.page() | this.x;
      case 0x14: return this.dp(this.x);
      case 0x15: return (this.fetch16() + this.x) & 0xffff;
      case 0x16: return (this.fetch16() + this.y) & 0xffff;
      case 0x07: case 0x17: {
        const a = this.dp(mode === 7 ? this.x : 0);
        const ptr = this.ram[a] | (this.ram[this.next(a)] << 8);
        return (ptr + (mode === 7 ? 0 : this.y)) & 0xffff;
      }
    }
  }

  push(value) {
    this.ram[256 | this.sp] = value;
    this.sp = (this.sp - 1) & 255;
  }
  pop() {
    this.sp = (this.sp + 1) & 255;
    return this.ram[256 | this.sp];
  }
  pushPC() { this.push(this.pc >> 8); this.push(this.pc); }
  relative(taken) {
    const distance = (this.fetch() << 24) >> 24;
    if (!taken) return 0;
    this.pc = (this.pc + distance) & 0xffff;
    return 2;
  }

  carry(on) { this.psw = (this.psw & ~C) | (on ? C : 0); }
  nz(value) {
    value &= 255;
    this.psw = (this.psw & ~(N | Z)) | (value & N) | (value ? 0 : Z);
    return value;
  }
  nz16(value) {
    value &= 0xffff;
    this.psw = (this.psw & ~(N | Z)) | ((value >> 8) & N) | (value ? 0 : Z);
    return value;
  }
  compare(a, b) { this.carry(a >= b); this.nz(a - b); }
  alu(group, a, b) {
    switch (group) {
      case 0: return this.nz(a | b);
      case 1: return this.nz(a & b);
      case 2: return this.nz(a ^ b);
      case 3: this.compare(a, b); return a;
      case 5: b ^= 255; break; // SBC = ADC with one's complement
    }
    const c = this.psw & C;
    const r = a + b + c;
    this.psw &= ~(V | H | C);
    if (~(a ^ b) & (a ^ r) & 128) this.psw |= V;
    if ((a & 15) + (b & 15) + c > 15) this.psw |= H;
    if (r > 255) this.psw |= C;
    return this.nz(r);
  }

  modify(group, value) {
    const c = this.psw & C;
    switch (group) {
      case 0: case 1:
        this.carry(value & 128);
        return this.nz((value << 1) | (group ? c : 0));
      case 2: case 3:
        this.carry(value & 1);
        return this.nz((value >> 1) | (group === 3 ? c << 7 : 0));
      case 4: return this.nz(value - 1);
      case 5: return this.nz(value + 1);
    }
  }

  word(op) {
    const addr = this.dp();
    const ya = (this.y << 8) | this.a;
    if (op === 0xda) return this.writeWord(addr, ya);
    const w = this.readWord(addr);
    let result = w;
    if (op === 0x1a || op === 0x3a) {
      return this.writeWord(addr, this.nz16(w + (op === 0x3a ? 1 : -1)));
    }
    if (op === 0x5a) {
      this.carry(ya >= w);
      this.nz16(ya - w);
      return;
    }
    if (op === 0x7a || op === 0x9a) {
      const sub = op === 0x9a;
      const rhs = sub ? w ^ 0xffff : w;
      result = ya + rhs + Number(sub);
      this.psw &= ~(V | H | C);
      if (~(ya ^ rhs) & (ya ^ result) & 0x8000) this.psw |= V;
      if ((ya & 4095) + (rhs & 4095) + Number(sub) > 4095) this.psw |= H;
      if (result > 0xffff) this.psw |= C;
    }
    this.a = result & 255;
    this.y = this.nz16(result) >> 8;
  }

  divide() {
    const { a, x, y } = this;
    const ya = (y << 8) | a;
    this.psw &= ~(V | H);
    if (y >= x) this.psw |= V;
    if ((y & 15) >= (x & 15)) this.psw |= H;
    if (y < x * 2) {
      this.a = this.nz(Math.floor(ya / x));
      this.y = ya % x;
    } else {
      const rest = ya - (x << 9);
      this.a = this.nz(255 - Math.floor(rest / (256 - x)));
      this.y = x + rest % (256 - x);
    }
  }

  bitOperation(group) {
    const word = this.fetch16();
    const addr = word & 8191, mask = 1 << (word >> 13);
    const value = this.read(addr), bit = !!(value & mask), c = this.psw & C;
    switch (group) {
      case 0: this.carry(c || bit); break;
      case 1: this.carry(c || !bit); break;
      case 2: this.carry(c && bit); break;
      case 3: this.carry(c && !bit); break;
      case 4: this.carry(c ^ bit); break;
      case 5: this.carry(bit); break;
      case 6: this.write(addr, c ? value | mask : value & ~mask); break;
      case 7: this.write(addr, value ^ mask); break;
    }
  }

  // Return the extra cycles of a taken conditional branch (zero otherwise).
  execute(op) {
    const col = op & 15, mode = op & 31, group = op >> 5;
    let addr, value;
    if (col >= 4 && col <= 7) {
      addr = this.address(mode);
      if (group === 6) this.write(addr, this.a);
      else if (group === 7) this.a = this.nz(this.read(addr));
      else this.a = this.alu(group, this.a, this.read(addr));
      return 0;
    }
    if (group < 6) {
      if (mode === 0x08) {
        this.a = this.alu(group, this.a, this.fetch());
        return 0;
      }
      if (col === 9 || mode === 0x18) {
        if (mode === 0x19) {
          value = this.read(this.page() | this.y);
          addr = this.page() | this.x;
        } else {
          value = mode === 9 ? this.read(this.dp()) : this.fetch();
          addr = this.dp();
        }
        const result = this.alu(group, this.read(addr), value);
        if (group !== 3) this.write(addr, result);
        return 0;
      }
      if (col === 11 || col === 12) {
        if (mode === 0x1c) this.a = this.modify(group, this.a);
        else {
          addr = col === 12 ? this.fetch16() : this.dp(mode === 11 ? 0 : this.x);
          this.write(addr, this.modify(group, this.read(addr)));
        }
        return 0;
      }
    }
    if (mode === 0x10) return this.relative(!!(this.psw & BRANCH_FLAGS[group >> 1]) === !!(group & 1));
    if (col === 1) { // TCALL
      this.pushPC();
      addr = 0xffde - 2 * (op >> 4);
      this.pc = this.ram[addr] | (this.ram[addr + 1] << 8);
      return 0;
    }
    if (col === 2 || col === 3) {
      addr = this.dp();
      value = this.read(addr);
      const bit = 1 << group;
      if (col === 3) return this.relative(!!(value & bit) === !(op & 16));
      this.write(addr, (op & 16) ? value & ~bit : value | bit);
      return 0;
    }
    if (mode === 0x0a) { this.bitOperation(group); return 0; }
    if (mode === 0x1a && op !== 0xfa) { this.word(op); return 0; }
    switch (op) {
      case 0x00: break;
      case 0x1d: this.x = this.nz(this.x - 1); break;
      case 0x3d: this.x = this.nz(this.x + 1); break;
      case 0xdc: this.y = this.nz(this.y - 1); break;
      case 0xfc: this.y = this.nz(this.y + 1); break;
      case 0xc8: this.compare(this.x, this.fetch()); break;
      case 0x3e: this.compare(this.x, this.read(this.dp())); break;
      case 0x1e: this.compare(this.x, this.read(this.fetch16())); break;
      case 0xad: this.compare(this.y, this.fetch()); break;
      case 0x7e: this.compare(this.y, this.read(this.dp())); break;
      case 0x5e: this.compare(this.y, this.read(this.fetch16())); break;
      // Loads, stores and transfers.
      case 0xe8: this.a = this.nz(this.fetch()); break;
      case 0xcd: this.x = this.nz(this.fetch()); break;
      case 0x8d: this.y = this.nz(this.fetch()); break;
      case 0xf8: this.x = this.nz(this.read(this.dp())); break;
      case 0xf9: this.x = this.nz(this.read(this.dp(this.y))); break;
      case 0xe9: this.x = this.nz(this.read(this.fetch16())); break;
      case 0xeb: this.y = this.nz(this.read(this.dp())); break;
      case 0xfb: this.y = this.nz(this.read(this.dp(this.x))); break;
      case 0xec: this.y = this.nz(this.read(this.fetch16())); break;
      case 0xd8: this.write(this.dp(), this.x); break;
      case 0xd9: this.write(this.dp(this.y), this.x); break;
      case 0xc9: this.write(this.fetch16(), this.x); break;
      case 0xcb: this.write(this.dp(), this.y); break;
      case 0xdb: this.write(this.dp(this.x), this.y); break;
      case 0xcc: this.write(this.fetch16(), this.y); break;
      case 0xaf: case 0xbf:
        addr = this.page() | this.x;
        if (op === 0xaf) this.write(addr, this.a);
        else this.a = this.nz(this.read(addr));
        this.x = (this.x + 1) & 255;
        break;
      case 0x8f: case 0xfa:
        value = op === 0x8f ? this.fetch() : this.read(this.dp());
        this.write(this.dp(), value);
        break;
      case 0x5d: this.x = this.nz(this.a); break;
      case 0x7d: this.a = this.nz(this.x); break;
      case 0xfd: this.y = this.nz(this.a); break;
      case 0xdd: this.a = this.nz(this.y); break;
      case 0x9d: this.x = this.nz(this.sp); break;
      case 0xbd: this.sp = this.x; break;
      case 0xcf:
        value = this.y * this.a;
        this.a = value & 255;
        this.y = this.nz(value >> 8);
        break;
      case 0x9e: this.divide(); break;
      case 0xdf: case 0xbe: {
        const add = op === 0xdf;
        value = this.a;
        if (!!(this.psw & C) === add || value > 0x99) {
          value += add ? 96 : -96;
          this.carry(add);
        }
        if (!!(this.psw & H) === add || (value & 15) > 9) value += add ? 6 : -6;
        this.a = this.nz(value);
        break;
      }
      case 0x9f: this.a = this.nz((this.a >> 4) | (this.a << 4)); break;
      case 0x2f: this.relative(true); break;
      case 0x2e: case 0xde: return this.relative(this.a !== this.read(this.dp(op === 0x2e ? 0 : this.x)));
      case 0x6e:
        addr = this.dp();
        value = (this.read(addr) - 1) & 255;
        this.write(addr, value);
        return this.relative(value);
      case 0xfe:
        this.y = (this.y - 1) & 255;
        return this.relative(this.y);
      case 0x0e: case 0x4e:
        addr = this.fetch16();
        value = this.read(addr);
        this.nz(this.a - value);
        this.write(addr, op === 0x0e ? value | this.a : value & ~this.a);
        break;
      // Status, stack and control flow.
      case 0x20: this.psw &= ~P; break;
      case 0x40: this.psw |= P; break;
      case 0x60: this.psw &= ~C; break;
      case 0x80: this.psw |= C; break;
      case 0xa0: this.psw |= I; break;
      case 0xc0: this.psw &= ~I; break;
      case 0xe0: this.psw &= ~(V | H); break;
      case 0xed: this.psw ^= C; break;
      case 0x0d: this.push(this.psw); break;
      case 0x2d: this.push(this.a); break;
      case 0x4d: this.push(this.x); break;
      case 0x6d: this.push(this.y); break;
      case 0x8e: this.psw = this.pop(); break;
      case 0xae: this.a = this.pop(); break;
      case 0xce: this.x = this.pop(); break;
      case 0xee: this.y = this.pop(); break;
      case 0x5f: this.pc = this.fetch16(); break;
      case 0x1f:
        addr = (this.fetch16() + this.x) & 0xffff;
        this.pc = this.ram[addr] | (this.ram[(addr + 1) & 0xffff] << 8);
        break;
      case 0x3f: case 0x4f:
        addr = op === 0x3f ? this.fetch16() : 0xff00 | this.fetch();
        this.pushPC();
        this.pc = addr;
        break;
      case 0x6f: case 0x7f:
        if (op === 0x7f) this.psw = this.pop();
        this.pc = this.pop() | (this.pop() << 8);
        break;
      case 0x0f:
        this.pushPC();
        this.push(this.psw);
        this.psw = (this.psw | B) & ~I;
        this.pc = this.ram[0xffde] | (this.ram[0xffdf] << 8);
        break;
      case 0xef: case 0xff:
        this.pc = (this.pc - 1) & 0xffff;
        throw new Error(`SPC700 halted at $${this.pc.toString(16)}`);
      default: throw new Error(`Unknown SPC700 opcode: ${op.toString(16)}`);
    }
    return 0;
  }
}
