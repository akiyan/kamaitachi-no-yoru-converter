"""Minimal 65816 interpreter, just enough to run Kamaitachi's script-stream leaf
routines faithfully: $00:9B06 (read Huffman token), $00:9BBE+$9C18 (read embedded
pointer). Used by script_engine.py to resolve pointers exactly as the game does,
instead of the linear approximation in script_parser.py.

Memory model: low RAM ($00-$1FFF, bank-agnostic) is a dict; everything >= $8000
reads from ROM via LoROM mapping. Direct page D=0. Good enough for these routines.
"""
from __future__ import annotations

from romlib import load_rom, lorom_to_file


class CPU:
    def __init__(self, rom):
        self.rom = rom
        self.ram = {}            # low RAM $0000-$1FFF
        self.A = 0
        self.X = 0
        self.Y = 0
        self.SP = 0x1FF
        self.PC = 0
        self.PBR = 0x00
        self.DBR = 0x01          # data bank (tree tables live in $01)
        self.C = 0
        self.Z = 0
        self.N = 0
        self.V = 0
        self.M = 0               # 0 = 16-bit accumulator
        self.XF = 0              # 0 = 16-bit index
        self.trace = False

    # ---- memory ----
    def r8(self, bank, addr):
        addr &= 0xFFFF
        if addr < 0x2000:
            return self.ram.get(addr, 0)
        return self.rom[lorom_to_file(((bank & 0xFF) << 16) | addr)]

    def w8(self, bank, addr, val):
        addr &= 0xFFFF
        if addr < 0x2000:
            self.ram[addr] = val & 0xFF
        # ignore ROM/IO writes

    def r16(self, bank, addr):
        return self.r8(bank, addr) | (self.r8(bank, (addr + 1) & 0xFFFF) << 8)

    def w16(self, bank, addr, val):
        self.w8(bank, addr, val & 0xFF)
        self.w8(bank, (addr + 1) & 0xFFFF, (val >> 8) & 0xFF)

    # direct page (D=0): zp at bank 0
    def dp_r(self, off, width16):
        return self.r16(0, off) if width16 else self.r8(0, off)

    def dp_w(self, off, val, width16):
        if width16:
            self.w16(0, off, val)
        else:
            self.w8(0, off, val)

    # ---- fetch ----
    def fetch8(self):
        b = self.r8(self.PBR, self.PC)
        self.PC = (self.PC + 1) & 0xFFFF
        return b

    def fetch16(self):
        lo = self.fetch8()
        hi = self.fetch8()
        return lo | (hi << 8)

    # ---- stack ----
    def push8(self, v):
        self.ram[self.SP] = v & 0xFF
        self.SP = (self.SP - 1) & 0xFFFF

    def pop8(self):
        self.SP = (self.SP + 1) & 0xFFFF
        return self.ram.get(self.SP, 0)

    def push16(self, v):
        self.push8((v >> 8) & 0xFF)
        self.push8(v & 0xFF)

    def pop16(self):
        lo = self.pop8()
        hi = self.pop8()
        return lo | (hi << 8)

    def setnz(self, val, width16):
        m = 0xFFFF if width16 else 0xFF
        val &= m
        self.Z = 1 if val == 0 else 0
        self.N = 1 if val & ((m + 1) >> 1) else 0

    def amask(self):
        return 0xFFFF if self.M == 0 else 0xFF

    def xmask(self):
        return 0xFFFF if self.XF == 0 else 0xFF

    def run(self, pc, pbr=0x00, max_steps=200000):
        """Run from pc until the initial RTS pops back (stack underflow sentinel)."""
        self.PBR = pbr
        self.PC = pc
        self.push16(0xFFFF)        # fake return address
        sentinel = self.SP         # SP after pushing fake; final RTS sees this
        steps = 0
        while steps < max_steps:
            steps += 1
            op = self.fetch8()
            if not self.exec(op, sentinel):
                return
        raise RuntimeError("max steps exceeded")

    # returns False when the top-level routine RTS'd
    def exec(self, op, sentinel):
        a16 = self.M == 0
        x16 = self.XF == 0
        if op == 0x08:   # PHP
            p = (self.C) | (self.Z << 1) | (self.N << 7) | (self.M << 5) | (self.XF << 4) | (self.V << 6)
            self.push8(p)
        elif op == 0x28:  # PLP
            p = self.pop8()
            self.C = p & 1; self.Z = (p >> 1) & 1; self.N = (p >> 7) & 1
            self.M = (p >> 5) & 1; self.XF = (p >> 4) & 1; self.V = (p >> 6) & 1
        elif op == 0xC2:  # REP #imm
            imm = self.fetch8()
            if imm & 0x01: self.C = 0
            if imm & 0x02: self.Z = 0
            if imm & 0x20: self.M = 0
            if imm & 0x10: self.XF = 0
            if imm & 0x80: self.N = 0
            if imm & 0x40: self.V = 0
        elif op == 0xE2:  # SEP #imm
            imm = self.fetch8()
            if imm & 0x20: self.M = 1
            if imm & 0x10: self.XF = 1
            if imm & 0x01: self.C = 1
        elif op == 0x48:  # PHA
            (self.push16 if a16 else self.push8)(self.A)
        elif op == 0x68:  # PLA
            self.A = self.pop16() if a16 else self.pop8()
            self.setnz(self.A, a16)
        elif op == 0xDA:  # PHX
            (self.push16 if x16 else self.push8)(self.X)
        elif op == 0xFA:  # PLX
            self.X = self.pop16() if x16 else self.pop8()
            self.setnz(self.X, x16)
        elif op == 0x5A:  # PHY
            (self.push16 if x16 else self.push8)(self.Y)
        elif op == 0x7A:  # PLY
            self.Y = self.pop16() if x16 else self.pop8()
            self.setnz(self.Y, x16)
        elif op == 0xA9:  # LDA #imm
            self.A = self.fetch16() if a16 else self.fetch8()
            self.setnz(self.A, a16)
        elif op == 0xA2:  # LDX #imm
            self.X = self.fetch16() if x16 else self.fetch8()
            self.setnz(self.X, x16)
        elif op == 0xA0:  # LDY #imm
            self.Y = self.fetch16() if x16 else self.fetch8()
            self.setnz(self.Y, x16)
        elif op == 0xA5:  # LDA dp
            self.A = self.dp_r(self.fetch8(), a16); self.setnz(self.A, a16)
        elif op == 0xA6:  # LDX dp
            self.X = self.dp_r(self.fetch8(), x16); self.setnz(self.X, x16)
        elif op == 0xA4:  # LDY dp
            self.Y = self.dp_r(self.fetch8(), x16); self.setnz(self.Y, x16)
        elif op == 0x85:  # STA dp
            self.dp_w(self.fetch8(), self.A, a16)
        elif op == 0x86:  # STX dp
            self.dp_w(self.fetch8(), self.X, x16)
        elif op == 0x84:  # STY dp
            self.dp_w(self.fetch8(), self.Y, x16)
        elif op == 0x64:  # STZ dp
            self.dp_w(self.fetch8(), 0, a16)
        elif op == 0xE6:  # INC dp
            off = self.fetch8(); v = (self.dp_r(off, a16) + 1) & self.amask()
            self.dp_w(off, v, a16); self.setnz(v, a16)
        elif op == 0xC6:  # DEC dp
            off = self.fetch8(); v = (self.dp_r(off, a16) - 1) & self.amask()
            self.dp_w(off, v, a16); self.setnz(v, a16)
        elif op == 0x1A:  # INC A
            self.A = (self.A + 1) & self.amask(); self.setnz(self.A, a16)
        elif op == 0x3A:  # DEC A
            self.A = (self.A - 1) & self.amask(); self.setnz(self.A, a16)
        elif op == 0xE8:  # INX
            self.X = (self.X + 1) & self.xmask(); self.setnz(self.X, x16)
        elif op == 0xC8:  # INY
            self.Y = (self.Y + 1) & self.xmask(); self.setnz(self.Y, x16)
        elif op == 0xCA:  # DEX
            self.X = (self.X - 1) & self.xmask(); self.setnz(self.X, x16)
        elif op == 0x88:  # DEY
            self.Y = (self.Y - 1) & self.xmask(); self.setnz(self.Y, x16)
        elif op == 0xA7:  # LDA [dp]   (long indirect, bank from dp+2)
            off = self.fetch8()
            lo = self.r8(0, off); mid = self.r8(0, off + 1); bank = self.r8(0, off + 2)
            ptraddr = lo | (mid << 8)
            self.A = self.r16(bank, ptraddr) if a16 else self.r8(bank, ptraddr)
            self.setnz(self.A, a16)
        elif op == 0xBC:  # LDY abs,X
            ab = self.fetch16(); addr = (ab + self.X) & 0xFFFF
            self.Y = self.r16(self.DBR, addr) if x16 else self.r8(self.DBR, addr)
            self.setnz(self.Y, x16)
        elif op == 0xBD:  # LDA abs,X
            ab = self.fetch16(); addr = (ab + self.X) & 0xFFFF
            self.A = self.r16(self.DBR, addr) if a16 else self.r8(self.DBR, addr)
            self.setnz(self.A, a16)
        elif op == 0xAD:  # LDA abs
            ab = self.fetch16()
            self.A = self.r16(self.DBR, ab) if a16 else self.r8(self.DBR, ab)
            self.setnz(self.A, a16)
        elif op == 0x8D:  # STA abs
            ab = self.fetch16()
            if a16: self.w16(self.DBR, ab, self.A)
            else: self.w8(self.DBR, ab, self.A)
        elif op == 0x4A:  # LSR A
            self.C = self.A & 1; self.A = (self.A >> 1) & self.amask(); self.setnz(self.A, a16)
        elif op == 0x0A:  # ASL A
            m = self.amask(); self.C = 1 if self.A & ((m + 1) >> 1) else 0
            self.A = (self.A << 1) & m; self.setnz(self.A, a16)
        elif op == 0x6A:  # ROR A
            m = self.amask(); newc = self.A & 1
            self.A = ((self.A >> 1) | (self.C * ((m + 1) >> 1))) & m
            self.C = newc; self.setnz(self.A, a16)
        elif op == 0x2A:  # ROL A
            m = self.amask(); newc = 1 if self.A & ((m + 1) >> 1) else 0
            self.A = ((self.A << 1) | self.C) & m; self.C = newc; self.setnz(self.A, a16)
        elif op == 0x46:  # LSR dp
            off = self.fetch8(); v = self.dp_r(off, a16); self.C = v & 1
            v = (v >> 1) & self.amask(); self.dp_w(off, v, a16); self.setnz(v, a16)
        elif op == 0x06:  # ASL dp
            off = self.fetch8(); m = self.amask(); v = self.dp_r(off, a16)
            self.C = 1 if v & ((m + 1) >> 1) else 0; v = (v << 1) & m
            self.dp_w(off, v, a16); self.setnz(v, a16)
        elif op == 0x66:  # ROR dp
            off = self.fetch8(); m = self.amask(); v = self.dp_r(off, a16); newc = v & 1
            v = ((v >> 1) | (self.C * ((m + 1) >> 1))) & m
            self.dp_w(off, v, a16); self.C = newc; self.setnz(v, a16)
        elif op == 0x26:  # ROL dp
            off = self.fetch8(); m = self.amask(); v = self.dp_r(off, a16)
            newc = 1 if v & ((m + 1) >> 1) else 0; v = ((v << 1) | self.C) & m
            self.dp_w(off, v, a16); self.C = newc; self.setnz(v, a16)
        elif op == 0x29:  # AND #imm
            imm = self.fetch16() if a16 else self.fetch8(); self.A &= imm; self.setnz(self.A, a16)
        elif op == 0x09:  # ORA #imm
            imm = self.fetch16() if a16 else self.fetch8(); self.A |= imm; self.setnz(self.A, a16)
        elif op == 0x49:  # EOR #imm
            imm = self.fetch16() if a16 else self.fetch8(); self.A ^= imm; self.setnz(self.A, a16)
        elif op == 0x89:  # BIT #imm
            imm = self.fetch16() if a16 else self.fetch8(); self.Z = 1 if (self.A & imm) == 0 else 0
        elif op == 0x69:  # ADC #imm
            imm = self.fetch16() if a16 else self.fetch8(); m = self.amask()
            s = self.A + imm + self.C; self.C = 1 if s > m else 0
            self.A = s & m; self.setnz(self.A, a16)
        elif op == 0xE9:  # SBC #imm
            imm = self.fetch16() if a16 else self.fetch8(); m = self.amask()
            s = self.A - imm - (1 - self.C); self.C = 0 if s < 0 else 1
            self.A = s & m; self.setnz(self.A, a16)
        elif op == 0x04:  # TSB dp
            off = self.fetch8(); v = self.dp_r(off, a16)
            self.Z = 1 if (v & self.A) == 0 else 0; self.dp_w(off, v | self.A, a16)
        elif op == 0x14:  # TRB dp
            off = self.fetch8(); v = self.dp_r(off, a16)
            self.Z = 1 if (v & self.A) == 0 else 0; self.dp_w(off, v & ~self.A & self.amask(), a16)
        elif op == 0x18:  # CLC
            self.C = 0
        elif op == 0x38:  # SEC
            self.C = 1
        elif op == 0xAA:  # TAX
            self.X = self.A & self.xmask(); self.setnz(self.X, x16)
        elif op == 0xA8:  # TAY
            self.Y = self.A & self.xmask(); self.setnz(self.Y, x16)
        elif op == 0x8A:  # TXA
            self.A = self.X & self.amask(); self.setnz(self.A, a16)
        elif op == 0x98:  # TYA
            self.A = self.Y & self.amask(); self.setnz(self.A, a16)
        elif op == 0xBB:  # TYX
            self.X = self.Y & self.xmask(); self.setnz(self.X, x16)
        elif op == 0x9B:  # TXY
            self.Y = self.X & self.xmask(); self.setnz(self.Y, x16)
        elif op == 0xEB:  # XBA
            lo = self.A & 0xFF; hi = (self.A >> 8) & 0xFF
            self.A = (lo << 8) | hi; self.setnz(hi, False)
        # branches
        elif op == 0xD0:  # BNE
            self._branch(self.Z == 0)
        elif op == 0xF0:  # BEQ
            self._branch(self.Z == 1)
        elif op == 0x10:  # BPL
            self._branch(self.N == 0)
        elif op == 0x30:  # BMI
            self._branch(self.N == 1)
        elif op == 0x90:  # BCC
            self._branch(self.C == 0)
        elif op == 0xB0:  # BCS
            self._branch(self.C == 1)
        elif op == 0x80:  # BRA
            self._branch(True)
        elif op == 0x20:  # JSR abs
            target = self.fetch16(); self.push16((self.PC - 1) & 0xFFFF); self.PC = target
        elif op == 0x60:  # RTS
            if self.SP == sentinel:
                return False  # top-level return (fake address still on stack)
            self.PC = (self.pop16() + 1) & 0xFFFF
        elif op == 0x4C:  # JMP abs
            self.PC = self.fetch16()
        elif op == 0xEA:  # NOP
            pass
        else:
            raise NotImplementedError("opcode %02X at %02X:%04X" % (op, self.PBR, (self.PC - 1) & 0xFFFF))
        return True

    def _branch(self, cond):
        rel = self.fetch8()
        if rel & 0x80:
            rel -= 0x100
        if cond:
            self.PC = (self.PC + rel) & 0xFFFF
