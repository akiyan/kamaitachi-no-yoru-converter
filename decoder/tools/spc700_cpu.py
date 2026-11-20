"""Minimal but complete SPC700 CPU core (executes the uploaded Kamaitachi driver).

Used to run the real sequence interpreter so loop/volta/duration semantics are
exactly the hardware's, not a hand model. DSP/timer ports are stubbed (we only
care about the sequence pointer math and the note number the driver computes).
"""
from __future__ import annotations


class SPC700:
    def __init__(self, ram: bytearray):
        self.m = ram                 # 64KB ARAM (bytearray)
        self.A = 0; self.X = 0; self.Y = 0
        self.SP = 0xFF
        self.PC = 0
        self.psw = 0                 # N V P B H I Z C
        self.dsp = bytearray(128)
        self.dsp_addr = 0
        self.cycles = 0
        self.hook = None             # optional callable(self) before each instr

    # ---- flags ----
    @property
    def fN(self): return (self.psw >> 7) & 1
    @property
    def fV(self): return (self.psw >> 6) & 1
    @property
    def fP(self): return (self.psw >> 5) & 1
    @property
    def fH(self): return (self.psw >> 3) & 1
    @property
    def fC(self): return self.psw & 1
    @property
    def fZ(self): return (self.psw >> 1) & 1

    def setN(self, b): self.psw = (self.psw | 0x80) if b else (self.psw & ~0x80)
    def setV(self, b): self.psw = (self.psw | 0x40) if b else (self.psw & ~0x40)
    def setP(self, b): self.psw = (self.psw | 0x20) if b else (self.psw & ~0x20)
    def setH(self, b): self.psw = (self.psw | 0x08) if b else (self.psw & ~0x08)
    def setC(self, b): self.psw = (self.psw | 0x01) if b else (self.psw & ~0x01)
    def setZ(self, b): self.psw = (self.psw | 0x02) if b else (self.psw & ~0x02)

    def nz(self, v):
        v &= 0xFF
        self.setZ(v == 0); self.setN(v & 0x80)
        return v

    # ---- memory ----
    def rd(self, a):
        a &= 0xFFFF
        if a == 0xF3:           # DSP data read
            return self.dsp[self.dsp_addr & 0x7F]
        if a in (0xFD, 0xFE, 0xFF):
            return 0            # timer outputs (stub)
        return self.m[a]

    def wr(self, a, v):
        a &= 0xFFFF; v &= 0xFF
        if a == 0xF2:
            self.dsp_addr = v; return
        if a == 0xF3:
            self.dsp[self.dsp_addr & 0x7F] = v; return
        if 0xF0 <= a <= 0xFF:
            self.m[a] = v; return   # other IO -> just store
        self.m[a] = v

    def dp(self, d):
        return ((0x100 if self.fP else 0) + (d & 0xFF)) & 0xFFFF

    def fetch(self):
        b = self.m[self.PC]; self.PC = (self.PC + 1) & 0xFFFF; return b

    def fetch16(self):
        lo = self.fetch(); hi = self.fetch(); return lo | (hi << 8)

    def push(self, v):
        self.m[0x100 + self.SP] = v & 0xFF; self.SP = (self.SP - 1) & 0xFF

    def pop(self):
        self.SP = (self.SP + 1) & 0xFF; return self.m[0x100 + self.SP]

    def push16(self, v):
        self.push((v >> 8) & 0xFF); self.push(v & 0xFF)

    def pop16(self):
        lo = self.pop(); hi = self.pop(); return lo | (hi << 8)

    # ---- ALU ----
    def op_adc(self, a, b):
        c = self.fC
        r = a + b + c
        self.setH(((a & 0xF) + (b & 0xF) + c) > 0xF)
        self.setV((~(a ^ b) & (a ^ r) & 0x80) != 0)
        self.setC(r > 0xFF)
        return self.nz(r)

    def op_sbc(self, a, b):
        return self.op_adc(a, (~b) & 0xFF)

    def op_cmp(self, a, b):
        r = a - b
        self.setC(a >= b)
        self.nz(r & 0xFF)
        return a

    def op_asl(self, v):
        self.setC(v & 0x80); return self.nz((v << 1) & 0xFF)

    def op_lsr(self, v):
        self.setC(v & 1); return self.nz(v >> 1)

    def op_rol(self, v):
        c = self.fC; self.setC(v & 0x80); return self.nz(((v << 1) | c) & 0xFF)

    def op_ror(self, v):
        c = self.fC; self.setC(v & 1); return self.nz((v >> 1) | (c << 7))

    # 16-bit helpers (dp word)
    def rdw(self, a):
        return self.rd(a) | (self.rd((a & 0xFF00) | ((a + 1) & 0xFF)) << 8) if a < 0x100 else (self.rd(a) | (self.rd(a + 1) << 8))

    def step(self):
        if self.hook:
            self.hook(self)
        op = self.fetch()
        m = self.m
        # --- helpers for addressing ---
        def imm():
            return self.fetch()
        def dpaddr():
            return self.dp(self.fetch())
        def dpx():
            return self.dp((self._d + self.X) & 0xFF) if False else self.dp((self.fetch() + self.X) & 0xFF)
        def absa():
            return self.fetch16()
        def rel(off):
            return (self.PC + (off - 256 if off >= 128 else off)) & 0xFFFF

        # huge dispatch
        if op == 0x00:  # NOP
            return
        if op == 0xEF or op == 0xFF:  # SLEEP/STOP -> halt
            self.PC = (self.PC - 1) & 0xFFFF; self.halted = True; return

        # ---- MOV A,#imm etc (loads) ----
        if op == 0xE8: self.A = self.nz(imm()); return
        if op == 0xCD: self.X = self.nz(imm()); return
        if op == 0x8D: self.Y = self.nz(imm()); return
        if op == 0xE4: self.A = self.nz(self.rd(dpaddr())); return
        if op == 0xF8: self.X = self.nz(self.rd(dpaddr())); return
        if op == 0xEB: self.Y = self.nz(self.rd(dpaddr())); return
        if op == 0xE5: self.A = self.nz(self.rd(absa())); return
        if op == 0xE9: self.X = self.nz(self.rd(absa())); return
        if op == 0xEC: self.Y = self.nz(self.rd(absa())); return
        if op == 0xF4: self.A = self.nz(self.rd(self.dp((self.fetch() + self.X) & 0xFF))); return
        if op == 0xF5: self.A = self.nz(self.rd((absa() + self.X) & 0xFFFF)); return
        if op == 0xF6: self.A = self.nz(self.rd((absa() + self.Y) & 0xFFFF)); return
        if op == 0xF9: self.X = self.nz(self.rd(self.dp((self.fetch() + self.Y) & 0xFF))); return
        if op == 0xFB: self.Y = self.nz(self.rd(self.dp((self.fetch() + self.X) & 0xFF))); return
        if op == 0xE6: self.A = self.nz(self.rd(self.dp(self.X))); return          # MOV A,(X)
        if op == 0xBF:                                                              # MOV A,(X)+
            self.A = self.nz(self.rd(self.dp(self.X))); self.X = (self.X + 1) & 0xFF; return
        if op == 0xE7:                                                              # MOV A,(d+X)
            d = self.fetch(); a = self.dp((d + self.X) & 0xFF)
            ptr = self.rd(a) | (self.rd(self.dp((d + self.X + 1) & 0xFF)) << 8)
            self.A = self.nz(self.rd(ptr)); return
        if op == 0xF7:                                                              # MOV A,(d)+Y
            d = self.fetch()
            ptr = self.rd(self.dp(d)) | (self.rd(self.dp((d + 1) & 0xFF)) << 8)
            self.A = self.nz(self.rd((ptr + self.Y) & 0xFFFF)); return

        # ---- MOV stores ----
        if op == 0xC4: self.wr(dpaddr(), self.A); return
        if op == 0xD8: self.wr(dpaddr(), self.X); return
        if op == 0xCB: self.wr(dpaddr(), self.Y); return
        if op == 0xC5: self.wr(absa(), self.A); return
        if op == 0xC9: self.wr(absa(), self.X); return
        if op == 0xCC: self.wr(absa(), self.Y); return
        if op == 0xD4: self.wr(self.dp((self.fetch() + self.X) & 0xFF), self.A); return
        if op == 0xD5: self.wr((absa() + self.X) & 0xFFFF, self.A); return
        if op == 0xD6: self.wr((absa() + self.Y) & 0xFFFF, self.A); return
        if op == 0xD9: self.wr(self.dp((self.fetch() + self.Y) & 0xFF), self.X); return
        if op == 0xDB: self.wr(self.dp((self.fetch() + self.X) & 0xFF), self.Y); return
        if op == 0xC6: self.wr(self.dp(self.X), self.A); return                     # MOV (X),A
        if op == 0xAF:                                                              # MOV (X)+,A
            self.wr(self.dp(self.X), self.A); self.X = (self.X + 1) & 0xFF; return
        if op == 0xC7:                                                              # MOV (d+X),A
            d = self.fetch(); a = self.dp((d + self.X) & 0xFF)
            ptr = self.rd(a) | (self.rd(self.dp((d + self.X + 1) & 0xFF)) << 8)
            self.wr(ptr, self.A); return
        if op == 0xD7:                                                              # MOV (d)+Y,A
            d = self.fetch()
            ptr = self.rd(self.dp(d)) | (self.rd(self.dp((d + 1) & 0xFF)) << 8)
            self.wr((ptr + self.Y) & 0xFFFF, self.A); return
        if op == 0x8F:                                                              # MOV d,#imm
            imm_v = self.fetch(); d = self.dp(self.fetch()); self.wr(d, imm_v); return
        if op == 0xFA:                                                              # MOV dd (mem to mem)
            src = self.dp(self.fetch()); dst = self.dp(self.fetch())
            self.wr(dst, self.rd(src)); return

        # ---- reg-reg moves ----
        if op == 0x7D: self.A = self.nz(self.X); return     # MOV A,X
        if op == 0xDD: self.A = self.nz(self.Y); return     # MOV A,Y
        if op == 0x5D: self.X = self.nz(self.A); return     # MOV X,A
        if op == 0xFD: self.Y = self.nz(self.A); return     # MOV Y,A
        if op == 0x9D: self.X = self.nz(self.SP); return    # MOV X,SP
        if op == 0xBD: self.SP = self.X; return             # MOV SP,X (no flags)

        # ---- INC/DEC ----
        if op == 0xBC: self.A = self.nz(self.A + 1); return
        if op == 0x9C: self.A = self.nz(self.A - 1); return
        if op == 0x3D: self.X = self.nz(self.X + 1); return
        if op == 0x1D: self.X = self.nz(self.X - 1); return
        if op == 0xFC: self.Y = self.nz(self.Y + 1); return
        if op == 0xDC: self.Y = self.nz(self.Y - 1); return
        if op == 0xAB: a = dpaddr(); self.wr(a, self.nz(self.rd(a) + 1)); return
        if op == 0x8B: a = dpaddr(); self.wr(a, self.nz(self.rd(a) - 1)); return
        if op == 0xBB: a = self.dp((self.fetch() + self.X) & 0xFF); self.wr(a, self.nz(self.rd(a) + 1)); return
        if op == 0x9B: a = self.dp((self.fetch() + self.X) & 0xFF); self.wr(a, self.nz(self.rd(a) - 1)); return
        if op == 0xAC: a = absa(); self.wr(a, self.nz(self.rd(a) + 1)); return
        if op == 0x8C: a = absa(); self.wr(a, self.nz(self.rd(a) - 1)); return

        # ---- ADC/SBC/CMP/AND/OR/EOR (A,*) ----
        def src_for(opbase):
            # returns operand value for the standard 8 addressing variants
            pass

        # CMP A,*
        if op == 0x68: self.op_cmp(self.A, imm()); return
        if op == 0x64: self.op_cmp(self.A, self.rd(dpaddr())); return
        if op == 0x65: self.op_cmp(self.A, self.rd(absa())); return
        if op == 0x66: self.op_cmp(self.A, self.rd(self.dp(self.X))); return
        if op == 0x74: self.op_cmp(self.A, self.rd(self.dp((self.fetch() + self.X) & 0xFF))); return
        if op == 0x75: self.op_cmp(self.A, self.rd((absa() + self.X) & 0xFFFF)); return
        if op == 0x76: self.op_cmp(self.A, self.rd((absa() + self.Y) & 0xFFFF)); return
        if op == 0x77:
            d = self.fetch(); ptr = self.rd(self.dp(d)) | (self.rd(self.dp((d+1)&0xFF))<<8)
            self.op_cmp(self.A, self.rd((ptr+self.Y)&0xFFFF)); return
        if op == 0x67:
            d = self.fetch(); a=self.dp((d+self.X)&0xFF); ptr=self.rd(a)|(self.rd(self.dp((d+self.X+1)&0xFF))<<8)
            self.op_cmp(self.A, self.rd(ptr)); return
        if op == 0xC8: self.op_cmp(self.X, imm()); return       # CMP X,#i
        if op == 0x3E: self.op_cmp(self.X, self.rd(dpaddr())); return
        if op == 0x1E: self.op_cmp(self.X, self.rd(absa())); return
        if op == 0xAD: self.op_cmp(self.Y, imm()); return       # CMP Y,#i
        if op == 0x7E: self.op_cmp(self.Y, self.rd(dpaddr())); return
        if op == 0x5E: self.op_cmp(self.Y, self.rd(absa())); return

        # ADC A,*
        if op == 0x88: self.A = self.op_adc(self.A, imm()); return
        if op == 0x84: self.A = self.op_adc(self.A, self.rd(dpaddr())); return
        if op == 0x85: self.A = self.op_adc(self.A, self.rd(absa())); return
        if op == 0x86: self.A = self.op_adc(self.A, self.rd(self.dp(self.X))); return
        if op == 0x94: self.A = self.op_adc(self.A, self.rd(self.dp((self.fetch()+self.X)&0xFF))); return
        if op == 0x95: self.A = self.op_adc(self.A, self.rd((absa()+self.X)&0xFFFF)); return
        if op == 0x96: self.A = self.op_adc(self.A, self.rd((absa()+self.Y)&0xFFFF)); return
        # SBC A,*
        if op == 0xA8: self.A = self.op_sbc(self.A, imm()); return
        if op == 0xA4: self.A = self.op_sbc(self.A, self.rd(dpaddr())); return
        if op == 0xA5: self.A = self.op_sbc(self.A, self.rd(absa())); return
        if op == 0xA6: self.A = self.op_sbc(self.A, self.rd(self.dp(self.X))); return
        if op == 0xB4: self.A = self.op_sbc(self.A, self.rd(self.dp((self.fetch()+self.X)&0xFF))); return
        if op == 0xB5: self.A = self.op_sbc(self.A, self.rd((absa()+self.X)&0xFFFF)); return
        if op == 0xB6: self.A = self.op_sbc(self.A, self.rd((absa()+self.Y)&0xFFFF)); return

        # AND A,*
        if op == 0x28: self.A = self.nz(self.A & imm()); return
        if op == 0x24: self.A = self.nz(self.A & self.rd(dpaddr())); return
        if op == 0x25: self.A = self.nz(self.A & self.rd(absa())); return
        if op == 0x26: self.A = self.nz(self.A & self.rd(self.dp(self.X))); return
        if op == 0x34: self.A = self.nz(self.A & self.rd(self.dp((self.fetch()+self.X)&0xFF))); return
        if op == 0x35: self.A = self.nz(self.A & self.rd((absa()+self.X)&0xFFFF)); return
        if op == 0x36: self.A = self.nz(self.A & self.rd((absa()+self.Y)&0xFFFF)); return
        # OR A,*
        if op == 0x08: self.A = self.nz(self.A | imm()); return
        if op == 0x04: self.A = self.nz(self.A | self.rd(dpaddr())); return
        if op == 0x05: self.A = self.nz(self.A | self.rd(absa())); return
        if op == 0x06: self.A = self.nz(self.A | self.rd(self.dp(self.X))); return
        if op == 0x14: self.A = self.nz(self.A | self.rd(self.dp((self.fetch()+self.X)&0xFF))); return
        if op == 0x15: self.A = self.nz(self.A | self.rd((absa()+self.X)&0xFFFF)); return
        if op == 0x16: self.A = self.nz(self.A | self.rd((absa()+self.Y)&0xFFFF)); return
        # EOR A,*
        if op == 0x48: self.A = self.nz(self.A ^ imm()); return
        if op == 0x44: self.A = self.nz(self.A ^ self.rd(dpaddr())); return
        if op == 0x45: self.A = self.nz(self.A ^ self.rd(absa())); return
        if op == 0x46: self.A = self.nz(self.A ^ self.rd(self.dp(self.X))); return
        if op == 0x54: self.A = self.nz(self.A ^ self.rd(self.dp((self.fetch()+self.X)&0xFF))); return
        if op == 0x55: self.A = self.nz(self.A ^ self.rd((absa()+self.X)&0xFFFF)); return
        if op == 0x56: self.A = self.nz(self.A ^ self.rd((absa()+self.Y)&0xFFFF)); return

        # AND/OR/EOR/ADC/SBC/CMP with dp,#imm and (X),(Y) and dd
        if op in (0x18,0x38,0x58,0x98,0xB8,0x78,0x09,0x29,0x49,0x89,0xA9,0x69,0x19,0x39,0x59,0x99,0xB9,0x79):
            if op in (0x18,0x38,0x58,0x98,0xB8,0x78):   # op d,#imm
                imm_v = self.fetch(); a = self.dp(self.fetch()); v = self.rd(a)
                if op==0x18: self.wr(a,self.nz(v|imm_v))
                elif op==0x38: self.wr(a,self.nz(v&imm_v))
                elif op==0x58: self.wr(a,self.nz(v^imm_v))
                elif op==0x98: self.wr(a,self.op_adc(v,imm_v))
                elif op==0xB8: self.wr(a,self.op_sbc(v,imm_v))
                elif op==0x78: self.op_cmp(v,imm_v)
                return
            if op in (0x09,0x29,0x49,0x89,0xA9,0x69):   # op dd (src dp -> dst dp)
                src=self.dp(self.fetch()); dst=self.dp(self.fetch())
                sv=self.rd(src); dv=self.rd(dst)
                if op==0x09: self.wr(dst,self.nz(dv|sv))
                elif op==0x29: self.wr(dst,self.nz(dv&sv))
                elif op==0x49: self.wr(dst,self.nz(dv^sv))
                elif op==0x89: self.wr(dst,self.op_adc(dv,sv))
                elif op==0xA9: self.wr(dst,self.op_sbc(dv,sv))
                elif op==0x69: self.op_cmp(dv,sv)
                return
            # (X),(Y) forms
            sv=self.rd(self.dp(self.Y)); a=self.dp(self.X); dv=self.rd(a)
            if op==0x19: self.wr(a,self.nz(dv|sv))
            elif op==0x39: self.wr(a,self.nz(dv&sv))
            elif op==0x59: self.wr(a,self.nz(dv^sv))
            elif op==0x99: self.wr(a,self.op_adc(dv,sv))
            elif op==0xB9: self.wr(a,self.op_sbc(dv,sv))
            elif op==0x79: self.op_cmp(dv,sv)
            return

        # ---- shifts/rotates ----
        if op == 0x1C: self.A = self.op_asl(self.A); return
        if op == 0x5C: self.A = self.op_lsr(self.A); return
        if op == 0x3C: self.A = self.op_rol(self.A); return
        if op == 0x7C: self.A = self.op_ror(self.A); return
        if op == 0x0B: a=dpaddr(); self.wr(a,self.op_asl(self.rd(a))); return
        if op == 0x4B: a=dpaddr(); self.wr(a,self.op_lsr(self.rd(a))); return
        if op == 0x2B: a=dpaddr(); self.wr(a,self.op_rol(self.rd(a))); return
        if op == 0x6B: a=dpaddr(); self.wr(a,self.op_ror(self.rd(a))); return
        if op == 0x0C: a=absa(); self.wr(a,self.op_asl(self.rd(a))); return
        if op == 0x4C: a=absa(); self.wr(a,self.op_lsr(self.rd(a))); return
        if op == 0x2C: a=absa(); self.wr(a,self.op_rol(self.rd(a))); return
        if op == 0x6C: a=absa(); self.wr(a,self.op_ror(self.rd(a))); return
        if op == 0x1B: a=self.dp((self.fetch()+self.X)&0xFF); self.wr(a,self.op_asl(self.rd(a))); return
        if op == 0x5B: a=self.dp((self.fetch()+self.X)&0xFF); self.wr(a,self.op_lsr(self.rd(a))); return
        if op == 0x3B: a=self.dp((self.fetch()+self.X)&0xFF); self.wr(a,self.op_rol(self.rd(a))); return
        if op == 0x7B: a=self.dp((self.fetch()+self.X)&0xFF); self.wr(a,self.op_ror(self.rd(a))); return
        if op == 0x9F:  # XCN swap nibbles
            self.A = self.nz(((self.A>>4)|(self.A<<4))&0xFF); return
        if op == 0xDF:  # DAA (approx)
            if self.fC or self.A>0x99: self.A=(self.A+0x60)&0xFF; self.setC(1)
            if self.fH or (self.A&0xF)>9: self.A=(self.A+0x06)&0xFF
            self.A=self.nz(self.A); return
        if op == 0xBE:  # DAS (approx)
            if not self.fC or self.A>0x99: self.A=(self.A-0x60)&0xFF; self.setC(0)
            if not self.fH or (self.A&0xF)>9: self.A=(self.A-0x06)&0xFF
            self.A=self.nz(self.A); return

        # ---- 16-bit word ops ----
        if op == 0xBA:  # MOVW YA,d
            d=self.fetch(); self.A=self.rd(self.dp(d)); self.Y=self.rd(self.dp((d+1)&0xFF))
            w=self.A|(self.Y<<8); self.setZ(w==0); self.setN(w&0x8000); return
        if op == 0xDA:  # MOVW d,YA
            d=self.fetch(); self.wr(self.dp(d),self.A); self.wr(self.dp((d+1)&0xFF),self.Y); return
        if op == 0x3A:  # INCW d
            d=self.fetch(); w=(self.rd(self.dp(d))|(self.rd(self.dp((d+1)&0xFF))<<8))+1
            self.wr(self.dp(d),w&0xFF); self.wr(self.dp((d+1)&0xFF),(w>>8)&0xFF)
            self.setZ((w&0xFFFF)==0); self.setN(w&0x8000); return
        if op == 0x1A:  # DECW d
            d=self.fetch(); w=(self.rd(self.dp(d))|(self.rd(self.dp((d+1)&0xFF))<<8))-1
            self.wr(self.dp(d),w&0xFF); self.wr(self.dp((d+1)&0xFF),(w>>8)&0xFF)
            self.setZ((w&0xFFFF)==0); self.setN(w&0x8000); return
        if op == 0x7A:  # ADDW YA,d
            d=self.fetch(); w2=self.rd(self.dp(d))|(self.rd(self.dp((d+1)&0xFF))<<8)
            ya=self.A|(self.Y<<8); r=ya+w2
            self.setH(((ya&0xFFF)+(w2&0xFFF))>0xFFF)
            self.setV((~(ya^w2)&(ya^r)&0x8000)!=0); self.setC(r>0xFFFF)
            r&=0xFFFF; self.A=r&0xFF; self.Y=(r>>8)&0xFF; self.setZ(r==0); self.setN(r&0x8000); return
        if op == 0x9A:  # SUBW YA,d
            d=self.fetch(); w2=self.rd(self.dp(d))|(self.rd(self.dp((d+1)&0xFF))<<8)
            ya=self.A|(self.Y<<8); r=ya-w2
            self.setC(ya>=w2); self.setV(((ya^w2)&(ya^r)&0x8000)!=0)
            self.setH(((ya&0xFFF)-(w2&0xFFF))>=0)
            r&=0xFFFF; self.A=r&0xFF; self.Y=(r>>8)&0xFF; self.setZ(r==0); self.setN(r&0x8000); return
        if op == 0x5A:  # CMPW YA,d
            d=self.fetch(); w2=self.rd(self.dp(d))|(self.rd(self.dp((d+1)&0xFF))<<8)
            ya=self.A|(self.Y<<8); r=ya-w2; self.setC(ya>=w2); self.setZ((r&0xFFFF)==0); self.setN(r&0x8000); return
        if op == 0xCF:  # MUL YA = Y*A
            r=self.Y*self.A; self.A=r&0xFF; self.Y=(r>>8)&0xFF; self.setZ(self.Y==0); self.setN(self.Y&0x80); return
        if op == 0x9E:  # DIV YA,X
            ya=self.A|(self.Y<<8)
            if self.X==0:
                q=0xFFFF; rem=0
            else:
                q=ya//self.X; rem=ya%self.X
            self.setV(q>0xFF)
            self.A=q&0xFF; self.Y=rem&0xFF; self.setZ(self.A==0); self.setN(self.A&0x80); return

        # ---- branches ----
        if op == 0x2F: self.PC = rel(self.fetch()); return                    # BRA
        if op == 0x10: o=self.fetch(); self.PC = rel(o) if not self.fN else self.PC; return  # BPL
        if op == 0x30: o=self.fetch(); self.PC = rel(o) if self.fN else self.PC; return      # BMI
        if op == 0x90: o=self.fetch(); self.PC = rel(o) if not self.fC else self.PC; return  # BCC
        if op == 0xB0: o=self.fetch(); self.PC = rel(o) if self.fC else self.PC; return      # BCS
        if op == 0xD0: o=self.fetch(); self.PC = rel(o) if not self.fZ else self.PC; return  # BNE
        if op == 0xF0: o=self.fetch(); self.PC = rel(o) if self.fZ else self.PC; return      # BEQ
        if op == 0x50: o=self.fetch(); self.PC = rel(o) if not self.fV else self.PC; return  # BVC
        if op == 0x70: o=self.fetch(); self.PC = rel(o) if self.fV else self.PC; return      # BVS
        if op == 0x2E:  # CBNE d,r
            a=dpaddr(); o=self.fetch()
            if self.rd(a)!=self.A: self.PC=rel(o)
            return
        if op == 0xDE:  # CBNE d+X,r
            a=self.dp((self.fetch()+self.X)&0xFF); o=self.fetch()
            if self.rd(a)!=self.A: self.PC=rel(o)
            return
        if op == 0x6E:  # DBNZ d,r
            a=dpaddr(); o=self.fetch(); v=(self.rd(a)-1)&0xFF; self.wr(a,v)
            if v!=0: self.PC=rel(o)
            return
        if op == 0xFE:  # DBNZ Y,r
            o=self.fetch(); self.Y=(self.Y-1)&0xFF
            if self.Y!=0: self.PC=rel(o)
            return
        # BBS/BBC d.bit,r
        if op in (0x03,0x23,0x43,0x63,0x83,0xA3,0xC3,0xE3,0x13,0x33,0x53,0x73,0x93,0xB3,0xD3,0xF3):
            bit=(op>>5)&7; isset=(op&0x10)==0
            a=dpaddr(); o=self.fetch(); b=(self.rd(a)>>bit)&1
            if (b==1)==isset: self.PC=rel(o)
            return

        # ---- jumps/calls ----
        if op == 0x5F: self.PC=absa(); return                 # JMP abs
        if op == 0x1F:                                         # JMP (abs+X)
            a=(absa()+self.X)&0xFFFF; self.PC=self.rd(a)|(self.rd((a+1)&0xFFFF)<<8); return
        if op == 0x3F: a=absa(); self.push16(self.PC); self.PC=a; return   # CALL abs
        if op == 0x4F: a=self.fetch(); self.push16(self.PC); self.PC=0xFF00|a; return  # PCALL
        if 0x01 <= op <= 0xF1 and (op & 0x0F)==1 and op in (0x01,0x11,0x21,0x31,0x41,0x51,0x61,0x71,0x81,0x91,0xA1,0xB1,0xC1,0xD1,0xE1,0xF1):
            n=(op>>4)&0xF                                      # TCALLn
            vec=0xFFDE-n*2
            self.push16(self.PC); self.PC=self.rd(vec)|(self.rd(vec+1)<<8); return
        if op == 0x6F: self.PC=self.pop16(); return           # RET
        if op == 0x7F:                                        # RETI
            self.psw=self.pop(); self.PC=self.pop16(); return

        # ---- stack ----
        if op == 0x2D: self.push(self.A); return
        if op == 0x4D: self.push(self.X); return
        if op == 0x6D: self.push(self.Y); return
        if op == 0x0D: self.push(self.psw); return
        if op == 0xAE: self.A=self.pop(); return
        if op == 0xCE: self.X=self.pop(); return
        if op == 0xEE: self.Y=self.pop(); return
        if op == 0x8E: self.psw=self.pop(); return

        # ---- flag ops ----
        if op == 0x60: self.setC(0); return
        if op == 0x80: self.setC(1); return
        if op == 0xED: self.setC(self.fC^1); return
        if op == 0xE0: self.setV(0); self.setH(0); return     # CLRV
        if op == 0x20: self.setP(0); return
        if op == 0x40: self.setP(1); return
        if op == 0xA0: self.psw|=0x04; return                 # EI
        if op == 0xC0: self.psw&=~0x04; return                # DI

        # ---- bit ops on memory (SET1/CLR1/TSET/TCLR/AND1/OR1/EOR1/MOV1/NOTC) ----
        if op in (0x02,0x22,0x42,0x62,0x82,0xA2,0xC2,0xE2):   # SET1 d.bit
            bit=(op>>5)&7; a=dpaddr(); self.wr(a,self.rd(a)|(1<<bit)); return
        if op in (0x12,0x32,0x52,0x72,0x92,0xB2,0xD2,0xF2):   # CLR1 d.bit
            bit=(op>>5)&7; a=dpaddr(); self.wr(a,self.rd(a)&~(1<<bit)); return
        if op == 0x0E: a=absa(); v=self.rd(a); self.nz(self.A - v); self.wr(a, v|self.A); return   # TSET1
        if op == 0x4E: a=absa(); v=self.rd(a); self.nz(self.A - v); self.wr(a, v&~self.A); return  # TCLR1
        if op in (0x0A,0x2A,0x4A,0x6A,0x8A,0xAA,0xCA,0xEA):   # membit ops
            v=absa(); a=v&0x1FFF; bit=(v>>13)&7; b=(self.rd(a)>>bit)&1
            if op==0x0A: self.setC(self.fC | b)               # OR1 C,m
            elif op==0x2A: self.setC(self.fC | (b^1))         # OR1 C,/m
            elif op==0x4A: self.setC(self.fC & b)             # AND1
            elif op==0x6A: self.setC(self.fC & (b^1))         # AND1 /m
            elif op==0x8A: self.setC(self.fC ^ b)             # EOR1
            elif op==0xAA: self.setC(b)                       # MOV1 C,m
            elif op==0xCA:                                    # MOV1 m,C
                nb=(self.rd(a)&~(1<<bit))|(self.fC<<bit); self.wr(a,nb)
            elif op==0xEA:                                    # EOR1 m,C? (actually NOT used) -> treat EOR1
                self.setC(self.fC ^ b)
            return

        raise NotImplementedError(f"opcode 0x{op:02X} at PC~0x{(self.PC-1)&0xFFFF:04X}")

    def run_until_ret(self, entry, max_steps=2_000_000):
        """CALL `entry` and run until it RETs back to the synthetic return marker."""
        self.halted = False
        MARK = 0xFFEE
        self.push16((MARK - 1) & 0xFFFF)   # so RET pops MARK
        self.PC = entry
        steps = 0
        while steps < max_steps:
            if self.PC == MARK:
                return steps
            self.step()
            if getattr(self, "halted", False):
                return steps
            steps += 1
        raise RuntimeError("run_until_ret step overflow")
