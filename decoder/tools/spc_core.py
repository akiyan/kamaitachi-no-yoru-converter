"""SPC700 CPU with timers, ports and DSP bus for running the original sound driver.

This runs the driver uploaded from the user's ROM. It is table driven and
counts SPC700 cycles so that timers and the 32 kHz DSP clock advance together.
The host (65816 side) talks to it through four ports, as the game does.
"""
from __future__ import annotations

N, V, P, B, H, I, Z, C = 0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01

# Base cycle counts (taken branches add two cycles in their handlers).
CYCLES = (
    2, 8, 4, 5, 3, 4, 3, 6, 2, 6, 5, 4, 5, 4, 6, 8,
    2, 8, 4, 5, 4, 5, 5, 6, 5, 5, 6, 5, 2, 2, 4, 6,
    2, 8, 4, 5, 3, 4, 3, 6, 2, 6, 5, 4, 5, 4, 5, 4,
    2, 8, 4, 5, 4, 5, 5, 6, 5, 5, 6, 5, 2, 2, 3, 8,
    2, 8, 4, 5, 3, 4, 3, 6, 2, 6, 4, 4, 5, 4, 6, 6,
    2, 8, 4, 5, 4, 5, 5, 6, 5, 5, 4, 5, 2, 2, 4, 3,
    2, 8, 4, 5, 3, 4, 3, 6, 2, 6, 4, 4, 5, 4, 5, 5,
    2, 8, 4, 5, 4, 5, 5, 6, 5, 5, 5, 5, 2, 2, 3, 6,
    2, 8, 4, 5, 3, 4, 3, 6, 2, 6, 5, 4, 5, 2, 4, 5,
    2, 8, 4, 5, 4, 5, 5, 6, 5, 5, 5, 5, 2, 2, 12, 5,
    3, 8, 4, 5, 3, 4, 3, 6, 2, 6, 4, 4, 5, 2, 4, 4,
    2, 8, 4, 5, 4, 5, 5, 6, 5, 5, 5, 5, 2, 2, 3, 4,
    3, 8, 4, 5, 4, 5, 4, 7, 2, 5, 6, 4, 5, 2, 4, 9,
    2, 8, 4, 5, 5, 6, 6, 7, 4, 5, 5, 5, 2, 2, 6, 3,
    2, 8, 4, 5, 3, 4, 3, 6, 2, 4, 5, 3, 4, 3, 4, 3,
    2, 8, 4, 5, 4, 5, 5, 6, 3, 4, 5, 4, 2, 2, 4, 3,
)
TIMER_PERIODS = (128, 128, 16)
SAMPLE_CYCLES = 32


class Halted(RuntimeError):
    pass


class SPC700:
    def __init__(self, ram: bytearray, dsp, pc: int = 0x0200):
        self.ram = ram
        self.dsp = dsp
        dsp.ram = ram
        self.a = self.x = self.y = 0
        self.sp = 0xEF
        self.pc = pc
        self.psw = 0
        self.cycles = 0
        self.next_sample = SAMPLE_CYCLES
        self.in_ports = [0, 0, 0, 0]       # written by the host, read by the SPC
        self.out_ports = [0, 0, 0, 0]      # written by the SPC, read by the host
        self.dsp_addr = 0
        self.timer_enabled = [False, False, False]
        self.timer_target = [256, 256, 256]
        self.timer_stage = [0, 0, 0]
        self.timer_counter = [0, 0, 0]
        self.timer_last = [0, 0, 0]
        self.ops = self._build()

    # ---- I/O ---------------------------------------------------------------
    def _sync_timer(self, t):
        period = TIMER_PERIODS[t]
        ticks = (self.cycles - self.timer_last[t]) // period
        if ticks:
            self.timer_last[t] += ticks * period
            if self.timer_enabled[t]:
                total = self.timer_stage[t] + ticks
                target = self.timer_target[t]
                self.timer_counter[t] = (self.timer_counter[t] + total // target) & 15
                self.timer_stage[t] = total % target

    def io_read(self, a):
        if a == 0xF3:
            return self.dsp.read(self.dsp_addr & 0x7F)
        if a == 0xF2:
            return self.dsp_addr
        if 0xF4 <= a <= 0xF7:
            return self.in_ports[a - 0xF4]
        if a >= 0xFD:
            t = a - 0xFD
            self._sync_timer(t)
            value = self.timer_counter[t]
            self.timer_counter[t] = 0
            return value
        if a in (0xF8, 0xF9):
            return self.ram[a]
        return 0

    def io_write(self, a, v):
        if a == 0xF1:
            for t in range(3):
                self._sync_timer(t)
                on = bool(v >> t & 1)
                if on and not self.timer_enabled[t]:
                    self.timer_stage[t] = 0
                    self.timer_counter[t] = 0
                self.timer_enabled[t] = on
            if v & 0x10:
                self.in_ports[0] = self.in_ports[1] = 0
            if v & 0x20:
                self.in_ports[2] = self.in_ports[3] = 0
        elif a == 0xF2:
            self.dsp_addr = v
        elif a == 0xF3:
            if self.dsp_addr < 0x80:
                self.dsp.write(self.dsp_addr, v)
        elif 0xF4 <= a <= 0xF7:
            self.out_ports[a - 0xF4] = v
        elif a in (0xF8, 0xF9):
            self.ram[a] = v
        elif 0xFA <= a <= 0xFC:
            t = a - 0xFA
            self._sync_timer(t)
            self.timer_target[t] = v or 256

    # ---- execution ---------------------------------------------------------
    def run(self, cycles):
        """Execute until ``cycles`` more SPC cycles have elapsed."""
        end = self.cycles + cycles
        ops = self.ops
        ram = self.ram
        dsp = self.dsp
        while self.cycles < end:
            limit = min(end, self.next_sample)
            while self.cycles < limit:
                op = ram[self.pc]
                self.pc = (self.pc + 1) & 0xFFFF
                self.cycles += ops[op]() + CYCLES[op]
            if self.cycles >= self.next_sample:
                dsp.sample()
                self.next_sample += SAMPLE_CYCLES

    def _build(self):
        s = self
        ram = s.ram

        def rd(a):
            return ram[a] if a < 0xF0 or a > 0xFF else s.io_read(a)

        def wr(a, v):
            if a < 0xF0 or a > 0xFF:
                ram[a] = v
            else:
                s.io_write(a, v)

        def fetch():
            v = ram[s.pc]
            s.pc = (s.pc + 1) & 0xFFFF
            return v

        def fetch16():
            lo = ram[s.pc]
            hi = ram[(s.pc + 1) & 0xFFFF]
            s.pc = (s.pc + 2) & 0xFFFF
            return lo | hi << 8

        def dpb():
            return 0x100 if s.psw & P else 0

        def nz(v):
            s.psw = (s.psw & ~(N | Z)) | (v & N) | (0 if v else Z)
            return v

        def nz16(v):
            s.psw = (s.psw & ~(N | Z)) | (N if v & 0x8000 else 0) | (0 if v else Z)
            return v

        def setc(on):
            s.psw = (s.psw | C) if on else (s.psw & ~C)

        def push(v):
            ram[0x100 | s.sp] = v & 0xFF
            s.sp = (s.sp - 1) & 0xFF

        def pop():
            s.sp = (s.sp + 1) & 0xFF
            return ram[0x100 | s.sp]

        def push_pc():
            push(s.pc >> 8)
            push(s.pc)

        def rel(taken):
            r = fetch()
            if taken:
                s.pc = (s.pc + (r - 256 if r & 0x80 else r)) & 0xFFFF
                return 2
            return 0

        # addressing: each returns an address
        def a_dp():
            return dpb() | fetch()

        def a_dpx():
            return dpb() | ((fetch() + s.x) & 0xFF)

        def a_dpy():
            return dpb() | ((fetch() + s.y) & 0xFF)

        def a_abs():
            return fetch16()

        def a_absx():
            return (fetch16() + s.x) & 0xFFFF

        def a_absy():
            return (fetch16() + s.y) & 0xFFFF

        def a_ix():
            return dpb() | s.x

        def a_iy():
            return dpb() | s.y

        def a_idx():   # [d+X]
            base = dpb()
            d = (fetch() + s.x) & 0xFF
            return ram[base | d] | ram[base | ((d + 1) & 0xFF)] << 8

        def a_idy():   # [d]+Y
            base = dpb()
            d = fetch()
            return ((ram[base | d] | ram[base | ((d + 1) & 0xFF)] << 8) + s.y) & 0xFFFF

        def rdw(a):
            base = a & 0xFF00
            return rd(a) | rd(base | ((a + 1) & 0xFF)) << 8

        def wrw(a, v):
            base = a & 0xFF00
            wr(a, v & 0xFF)
            wr(base | ((a + 1) & 0xFF), v >> 8)

        # ALU
        def adc(a, b):
            c = s.psw & C
            r = a + b + c
            psw = s.psw & ~(V | H | C)
            if ~(a ^ b) & (a ^ r) & 0x80:
                psw |= V
            if (a & 15) + (b & 15) + c > 15:
                psw |= H
            if r > 0xFF:
                psw |= C
            s.psw = psw
            return nz(r & 0xFF)

        def sbc(a, b):
            return adc(a, b ^ 0xFF)

        def cmp(a, b):
            setc(a >= b)
            nz((a - b) & 0xFF)

        def f_or(a, b): return nz(a | b)
        def f_and(a, b): return nz(a & b)
        def f_eor(a, b): return nz(a ^ b)

        ops = [None] * 256

        def alu(base, fn, store=True):
            def a_op(addr_fn):
                def op():
                    v = fn(s.a, rd(addr_fn()))
                    if store:
                        s.a = v
                    return 0
                return op

            def imm():
                v = fn(s.a, fetch())
                if store:
                    s.a = v
                return 0

            def dd():
                src = rd(a_dp())
                dst = a_dp()
                v = fn(rd(dst), src)
                if store:
                    wr(dst, v)
                return 0

            def di():
                imm_v = fetch()
                dst = a_dp()
                v = fn(rd(dst), imm_v)
                if store:
                    wr(dst, v)
                return 0

            def xy():
                src = rd(a_iy())
                dst = a_ix()
                v = fn(rd(dst), src)
                if store:
                    wr(dst, v)
                return 0

            ops[base + 0x04] = a_op(a_dp)
            ops[base + 0x05] = a_op(a_abs)
            ops[base + 0x06] = a_op(a_ix)
            ops[base + 0x07] = a_op(a_idx)
            ops[base + 0x08] = imm
            ops[base + 0x09] = dd
            ops[base + 0x14] = a_op(a_dpx)
            ops[base + 0x15] = a_op(a_absx)
            ops[base + 0x16] = a_op(a_absy)
            ops[base + 0x17] = a_op(a_idy)
            ops[base + 0x18] = di
            ops[base + 0x19] = xy

        def cmp_fn(a, b):
            cmp(a, b)
            return a
        alu(0x00, f_or)
        alu(0x20, f_and)
        alu(0x40, f_eor)
        alu(0x60, cmp_fn, store=False)
        alu(0x80, adc)
        alu(0xA0, sbc)

        # shifts / rotates / inc / dec on memory and A
        def asl(v):
            setc(v & 0x80)
            return nz((v << 1) & 0xFF)

        def rol(v):
            c = s.psw & C
            setc(v & 0x80)
            return nz(((v << 1) | c) & 0xFF)

        def lsr(v):
            setc(v & 1)
            return nz(v >> 1)

        def ror(v):
            c = s.psw & C
            setc(v & 1)
            return nz((v >> 1) | (c << 7))

        def dec(v): return nz((v - 1) & 0xFF)
        def inc(v): return nz((v + 1) & 0xFF)

        def rmw(fn, addr_fn):
            def op():
                a = addr_fn()
                wr(a, fn(rd(a)))
                return 0
            return op

        def acc(fn):
            def op():
                s.a = fn(s.a)
                return 0
            return op

        for base, fn in ((0x00, asl), (0x20, rol), (0x40, lsr), (0x60, ror)):
            ops[base + 0x0B] = rmw(fn, a_dp)
            ops[base + 0x0C] = rmw(fn, a_abs)
            ops[base + 0x1B] = rmw(fn, a_dpx)
            ops[base + 0x1C] = acc(fn)
        ops[0x8B] = rmw(dec, a_dp)
        ops[0x8C] = rmw(dec, a_abs)
        ops[0x9B] = rmw(dec, a_dpx)
        ops[0x9C] = acc(dec)
        ops[0xAB] = rmw(inc, a_dp)
        ops[0xAC] = rmw(inc, a_abs)
        ops[0xBB] = rmw(inc, a_dpx)
        ops[0xBC] = acc(inc)

        def reg_op(get, put, fn):
            def op():
                put(fn(get()))
                return 0
            return op
        gx = lambda: s.x
        gy = lambda: s.y
        def px(v): s.x = v
        def py(v): s.y = v
        ops[0x1D] = reg_op(gx, px, dec)
        ops[0x3D] = reg_op(gx, px, inc)
        ops[0xDC] = reg_op(gy, py, dec)
        ops[0xFC] = reg_op(gy, py, inc)

        # compares with X / Y
        def cmp_reg(get, addr_fn=None):
            def op():
                b = fetch() if addr_fn is None else rd(addr_fn())
                cmp(get(), b)
                return 0
            return op
        ops[0xC8] = cmp_reg(gx)
        ops[0x3E] = cmp_reg(gx, a_dp)
        ops[0x1E] = cmp_reg(gx, a_abs)
        ops[0xAD] = cmp_reg(gy)
        ops[0x7E] = cmp_reg(gy, a_dp)
        ops[0x5E] = cmp_reg(gy, a_abs)

        # loads
        def load_a(addr_fn):
            def op():
                s.a = nz(rd(addr_fn()))
                return 0
            return op

        def load_x(addr_fn):
            def op():
                s.x = nz(rd(addr_fn()))
                return 0
            return op

        def load_y(addr_fn):
            def op():
                s.y = nz(rd(addr_fn()))
                return 0
            return op

        def mov_a_imm():
            s.a = nz(fetch())
            return 0

        def mov_x_imm():
            s.x = nz(fetch())
            return 0

        def mov_y_imm():
            s.y = nz(fetch())
            return 0
        ops[0xE8] = mov_a_imm
        ops[0xCD] = mov_x_imm
        ops[0x8D] = mov_y_imm
        ops[0xE4] = load_a(a_dp)
        ops[0xE5] = load_a(a_abs)
        ops[0xE6] = load_a(a_ix)
        ops[0xE7] = load_a(a_idx)
        ops[0xF4] = load_a(a_dpx)
        ops[0xF5] = load_a(a_absx)
        ops[0xF6] = load_a(a_absy)
        ops[0xF7] = load_a(a_idy)
        ops[0xF8] = load_x(a_dp)
        ops[0xF9] = load_x(a_dpy)
        ops[0xE9] = load_x(a_abs)
        ops[0xEB] = load_y(a_dp)
        ops[0xFB] = load_y(a_dpx)
        ops[0xEC] = load_y(a_abs)

        def mov_a_xinc():
            s.a = nz(rd(a_ix()))
            s.x = (s.x + 1) & 0xFF
            return 0
        ops[0xBF] = mov_a_xinc

        # stores
        def store(get, addr_fn):
            def op():
                wr(addr_fn(), get())
                return 0
            return op
        ga = lambda: s.a
        ops[0xC4] = store(ga, a_dp)
        ops[0xC5] = store(ga, a_abs)
        ops[0xC6] = store(ga, a_ix)
        ops[0xC7] = store(ga, a_idx)
        ops[0xD4] = store(ga, a_dpx)
        ops[0xD5] = store(ga, a_absx)
        ops[0xD6] = store(ga, a_absy)
        ops[0xD7] = store(ga, a_idy)
        ops[0xD8] = store(gx, a_dp)
        ops[0xD9] = store(gx, a_dpy)
        ops[0xC9] = store(gx, a_abs)
        ops[0xCB] = store(gy, a_dp)
        ops[0xDB] = store(gy, a_dpx)
        ops[0xCC] = store(gy, a_abs)

        def mov_xinc_a():
            wr(a_ix(), s.a)
            s.x = (s.x + 1) & 0xFF
            return 0
        ops[0xAF] = mov_xinc_a

        def mov_dp_imm():
            v = fetch()
            wr(a_dp(), v)
            return 0
        ops[0x8F] = mov_dp_imm

        def mov_dp_dp():
            v = rd(a_dp())
            wr(a_dp(), v)
            return 0
        ops[0xFA] = mov_dp_dp

        # register transfers
        def t_xa():
            s.x = nz(s.a)
            return 0

        def t_ax():
            s.a = nz(s.x)
            return 0

        def t_ya():
            s.y = nz(s.a)
            return 0

        def t_ay():
            s.a = nz(s.y)
            return 0

        def t_xsp():
            s.x = nz(s.sp)
            return 0

        def t_spx():
            s.sp = s.x
            return 0
        ops[0x5D] = t_xa
        ops[0x7D] = t_ax
        ops[0xFD] = t_ya
        ops[0xDD] = t_ay
        ops[0x9D] = t_xsp
        ops[0xBD] = t_spx

        # 16-bit
        def movw_ya_d():
            v = rdw(a_dp())
            s.a, s.y = v & 0xFF, v >> 8
            nz16(v)
            return 0

        def movw_d_ya():
            wrw(a_dp(), s.y << 8 | s.a)
            return 0

        def incw():
            a = a_dp()
            wrw(a, nz16((rdw(a) + 1) & 0xFFFF))
            return 0

        def decw():
            a = a_dp()
            wrw(a, nz16((rdw(a) - 1) & 0xFFFF))
            return 0

        def addw():
            w = rdw(a_dp())
            ya = s.y << 8 | s.a
            r = ya + w
            psw = s.psw & ~(V | H | C)
            if ~(ya ^ w) & (ya ^ r) & 0x8000:
                psw |= V
            if (ya & 0xFFF) + (w & 0xFFF) > 0xFFF:
                psw |= H
            if r > 0xFFFF:
                psw |= C
            s.psw = psw
            r &= 0xFFFF
            nz16(r)
            s.a, s.y = r & 0xFF, r >> 8
            return 0

        def subw():
            w = rdw(a_dp())
            ya = s.y << 8 | s.a
            r = (ya - w) & 0xFFFF
            psw = s.psw & ~(V | H | C)
            if (ya ^ w) & (ya ^ r) & 0x8000:
                psw |= V
            if (ya & 0xFFF) >= (w & 0xFFF):
                psw |= H
            if ya >= w:
                psw |= C
            s.psw = psw
            nz16(r)
            s.a, s.y = r & 0xFF, r >> 8
            return 0

        def cmpw():
            w = rdw(a_dp())
            ya = s.y << 8 | s.a
            setc(ya >= w)
            nz16((ya - w) & 0xFFFF)
            return 0
        ops[0xBA] = movw_ya_d
        ops[0xDA] = movw_d_ya
        ops[0x3A] = incw
        ops[0x1A] = decw
        ops[0x7A] = addw
        ops[0x9A] = subw
        ops[0x5A] = cmpw

        def mul():
            r = s.y * s.a
            s.a, s.y = r & 0xFF, r >> 8
            nz(s.y)
            return 0

        def div():
            ya = s.y << 8 | s.a
            x = s.x
            psw = s.psw & ~(V | H)
            if s.y >= x:
                psw |= V
            if (s.y & 15) >= (x & 15):
                psw |= H
            s.psw = psw
            if s.y < (x << 1):
                a, y = divmod(ya, x)
            else:
                a = 255 - (ya - (x << 9)) // (256 - x)
                y = x + (ya - (x << 9)) % (256 - x)
            s.a, s.y = a & 0xFF, y & 0xFF
            nz(s.a)
            return 0
        ops[0xCF] = mul
        ops[0x9E] = div

        def daa():
            a = s.a
            if s.psw & C or a > 0x99:
                a += 0x60
                setc(True)
            if s.psw & H or (a & 15) > 9:
                a += 6
            s.a = nz(a & 0xFF)
            return 0

        def das():
            a = s.a
            if not s.psw & C or a > 0x99:
                a -= 0x60
                setc(False)
            if not s.psw & H or (a & 15) > 9:
                a -= 6
            s.a = nz(a & 0xFF)
            return 0

        def xcn():
            s.a = nz(((s.a >> 4) | (s.a << 4)) & 0xFF)
            return 0
        ops[0xDF] = daa
        ops[0xBE] = das
        ops[0x9F] = xcn

        # branches
        def branch(cond):
            def op():
                return rel(cond())
            return op
        ops[0x10] = branch(lambda: not s.psw & N)
        ops[0x30] = branch(lambda: s.psw & N)
        ops[0x50] = branch(lambda: not s.psw & V)
        ops[0x70] = branch(lambda: s.psw & V)
        ops[0x90] = branch(lambda: not s.psw & C)
        ops[0xB0] = branch(lambda: s.psw & C)
        ops[0xD0] = branch(lambda: not s.psw & Z)
        ops[0xF0] = branch(lambda: s.psw & Z)
        ops[0x2F] = lambda: rel(True) - 2

        def bbs(bit, want):
            def op():
                v = rd(a_dp())
                return rel(bool(v >> bit & 1) == want)
            return op
        for bit in range(8):
            ops[0x03 + bit * 0x20] = bbs(bit, True)
            ops[0x13 + bit * 0x20] = bbs(bit, False)

        def cbne(addr_fn):
            def op():
                v = rd(addr_fn())
                return rel(s.a != v)
            return op
        ops[0x2E] = cbne(a_dp)
        ops[0xDE] = cbne(a_dpx)

        def dbnz_dp():
            a = a_dp()
            v = (rd(a) - 1) & 0xFF
            wr(a, v)
            return rel(v != 0)

        def dbnz_y():
            s.y = (s.y - 1) & 0xFF
            return rel(s.y != 0)
        ops[0x6E] = dbnz_dp
        ops[0xFE] = dbnz_y

        # bit operations
        def set1(bit, on):
            def op():
                a = a_dp()
                v = rd(a)
                wr(a, v | 1 << bit if on else v & ~(1 << bit))
                return 0
            return op
        for bit in range(8):
            ops[0x02 + bit * 0x20] = set1(bit, True)
            ops[0x12 + bit * 0x20] = set1(bit, False)

        def tset1():
            a = a_abs()
            v = rd(a)
            nz((s.a - v) & 0xFF)
            wr(a, v | s.a)
            return 0

        def tclr1():
            a = a_abs()
            v = rd(a)
            nz((s.a - v) & 0xFF)
            wr(a, v & ~s.a & 0xFF)
            return 0
        ops[0x0E] = tset1
        ops[0x4E] = tclr1

        def membit():
            w = fetch16()
            return w & 0x1FFF, w >> 13

        def bitop(kind):
            def op():
                a, bit = membit()
                v = rd(a) >> bit & 1
                c = s.psw & C
                if kind == 'or':
                    setc(c or v)
                elif kind == 'orn':
                    setc(c or not v)
                elif kind == 'and':
                    setc(c and v)
                elif kind == 'andn':
                    setc(c and not v)
                elif kind == 'eor':
                    setc(c ^ v)
                elif kind == 'mov':
                    setc(v)
                return 0
            return op
        ops[0x0A] = bitop('or')
        ops[0x2A] = bitop('orn')
        ops[0x4A] = bitop('and')
        ops[0x6A] = bitop('andn')
        ops[0x8A] = bitop('eor')
        ops[0xAA] = bitop('mov')

        def mov1_m_c():
            a, bit = membit()
            v = rd(a)
            wr(a, v | 1 << bit if s.psw & C else v & ~(1 << bit))
            return 0

        def not1():
            a, bit = membit()
            wr(a, rd(a) ^ 1 << bit)
            return 0
        ops[0xCA] = mov1_m_c
        ops[0xEA] = not1

        # flags
        def flag(clear=0, set_=0):
            def op():
                s.psw = (s.psw & ~clear) | set_
                return 0
            return op
        ops[0x20] = flag(P)
        ops[0x40] = flag(0, P)
        ops[0x60] = flag(C)
        ops[0x80] = flag(0, C)
        ops[0xA0] = flag(0, I)
        ops[0xC0] = flag(I)
        ops[0xE0] = flag(V | H)

        def notc():
            s.psw ^= C
            return 0
        ops[0xED] = notc

        # stack
        def push_reg(get):
            def op():
                push(get())
                return 0
            return op
        ops[0x0D] = push_reg(lambda: s.psw)
        ops[0x2D] = push_reg(ga)
        ops[0x4D] = push_reg(gx)
        ops[0x6D] = push_reg(gy)

        def pop_psw():
            s.psw = pop()
            return 0

        def pop_a():
            s.a = pop()
            return 0

        def pop_x():
            s.x = pop()
            return 0

        def pop_y():
            s.y = pop()
            return 0
        ops[0x8E] = pop_psw
        ops[0xAE] = pop_a
        ops[0xCE] = pop_x
        ops[0xEE] = pop_y

        # flow
        def jmp_abs():
            s.pc = fetch16()
            return 0

        def jmp_indx():
            a = (fetch16() + s.x) & 0xFFFF
            s.pc = ram[a] | ram[(a + 1) & 0xFFFF] << 8
            return 0

        def call():
            target = fetch16()
            push_pc()
            s.pc = target
            return 0

        def pcall():
            target = 0xFF00 | fetch()
            push_pc()
            s.pc = target
            return 0

        def tcall(n):
            def op():
                push_pc()
                a = 0xFFDE - 2 * n
                s.pc = ram[a] | ram[a + 1] << 8
                return 0
            return op

        def ret():
            lo = pop()
            s.pc = lo | pop() << 8
            return 0

        def reti():
            s.psw = pop()
            lo = pop()
            s.pc = lo | pop() << 8
            return 0

        def brk():
            push_pc()
            push(s.psw)
            s.psw = (s.psw | B) & ~I
            s.pc = ram[0xFFDE] | ram[0xFFDF] << 8
            return 0

        def nop():
            return 0

        def halt():
            s.pc = (s.pc - 1) & 0xFFFF
            raise Halted(f'SPC700 halted at ${s.pc:04X}')
        ops[0x5F] = jmp_abs
        ops[0x1F] = jmp_indx
        ops[0x3F] = call
        ops[0x4F] = pcall
        for n in range(16):
            ops[0x01 + n * 0x10] = tcall(n)
        ops[0x6F] = ret
        ops[0x7F] = reti
        ops[0x0F] = brk
        ops[0x00] = nop
        ops[0xEF] = halt
        ops[0xFF] = halt
        missing = [f'{i:02X}' for i, op in enumerate(ops) if op is None]
        if missing:
            raise AssertionError(f'Unimplemented SPC700 opcodes: {missing}')
        return ops
