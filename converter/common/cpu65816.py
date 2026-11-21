#!/usr/bin/env python3
"""A 65816 interpreter for running small, self-contained routines of the SFC ROM.

Like the SPC700 core that renders the sound effects, this runs the game's own
code instead of a hand-written copy of it, so the converted data follows the
ROM exactly. It models the CPU only (native mode); the caller supplies a bus
with read(address) and write(address, value) on 24-bit addresses, and may
register hooks that replace the instruction at a given address.

Cycle timing is not modelled: callers count frames by their own hooks.
"""

N, V, M, X, D, I, Z, C = 0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01


class Stop(Exception):
    """Raised by a hook to end run()."""


class CPU:
    def __init__(self, bus):
        self.bus = bus
        self.a = self.x = self.y = 0
        self.s = 0x1FFF
        self.d = 0
        self.dbr = self.pbr = 0
        self.pc = 0
        self.p = M | X | I
        self.hooks = {}
        self.steps = 0

    # Flags -----------------------------------------------------------------
    @property
    def m8(self):
        return bool(self.p & M)

    @property
    def x8(self):
        return bool(self.p & X)

    def set_p(self, value):
        self.p = value & 0xFF
        if self.p & X:
            self.x &= 0xFF
            self.y &= 0xFF

    def flag(self, bit, on):
        self.p = (self.p | bit) if on else (self.p & ~bit & 0xFF)

    def nz(self, value, wide):
        mask = 0xFFFF if wide else 0xFF
        value &= mask
        self.flag(Z, value == 0)
        self.flag(N, value & (0x8000 if wide else 0x80))
        return value

    # Memory ----------------------------------------------------------------
    def rd(self, address):
        return self.bus.read(address & 0xFFFFFF) & 0xFF

    def wr(self, address, value):
        self.bus.write(address & 0xFFFFFF, value & 0xFF)

    def rd16(self, address, wrap_bank=False):
        low = self.rd(address)
        nxt = (address & 0xFF0000) | ((address + 1) & 0xFFFF) if wrap_bank else address + 1
        return low | self.rd(nxt) << 8

    def wr16(self, address, value, wrap_bank=False):
        self.wr(address, value)
        nxt = (address & 0xFF0000) | ((address + 1) & 0xFFFF) if wrap_bank else address + 1
        self.wr(nxt, value >> 8)

    def read(self, address, wide):
        return self.rd16(address) if wide else self.rd(address)

    def write(self, address, value, wide):
        if wide:
            self.wr16(address, value)
        else:
            self.wr(address, value)

    def fetch(self):
        value = self.rd(self.pbr << 16 | self.pc)
        self.pc = (self.pc + 1) & 0xFFFF
        return value

    def fetch16(self):
        low = self.fetch()
        return low | self.fetch() << 8

    def fetch24(self):
        low = self.fetch16()
        return low | self.fetch() << 16

    def push(self, value):
        self.wr(self.s, value)
        self.s = (self.s - 1) & 0xFFFF

    def pull(self):
        self.s = (self.s + 1) & 0xFFFF
        return self.rd(self.s)

    def push16(self, value):
        self.push(value >> 8)
        self.push(value)

    def pull16(self):
        low = self.pull()
        return low | self.pull() << 8

    # Addressing ------------------------------------------------------------
    def ea(self, mode):
        """Effective 24-bit address for a memory operand."""
        if mode == 'dp':
            return (self.d + self.fetch()) & 0xFFFF
        if mode == 'dpx':
            return (self.d + self.fetch() + self.x) & 0xFFFF
        if mode == 'dpy':
            return (self.d + self.fetch() + self.y) & 0xFFFF
        if mode == 'abs':
            return self.dbr << 16 | self.fetch16()
        if mode == 'absx':
            return ((self.dbr << 16 | self.fetch16()) + self.x) & 0xFFFFFF
        if mode == 'absy':
            return ((self.dbr << 16 | self.fetch16()) + self.y) & 0xFFFFFF
        if mode == 'long':
            return self.fetch24()
        if mode == 'longx':
            return (self.fetch24() + self.x) & 0xFFFFFF
        if mode == 'ind':          # (dp)
            pointer = (self.d + self.fetch()) & 0xFFFF
            return self.dbr << 16 | self.rd16(pointer, True)
        if mode == 'indx':         # (dp,X)
            pointer = (self.d + self.fetch() + self.x) & 0xFFFF
            return self.dbr << 16 | self.rd16(pointer, True)
        if mode == 'indy':         # (dp),Y
            pointer = (self.d + self.fetch()) & 0xFFFF
            return ((self.dbr << 16 | self.rd16(pointer, True)) + self.y) & 0xFFFFFF
        if mode == 'indl':         # [dp]
            pointer = (self.d + self.fetch()) & 0xFFFF
            return self.rd16(pointer, True) | self.rd((pointer + 2) & 0xFFFF) << 16
        if mode == 'indly':        # [dp],Y
            pointer = (self.d + self.fetch()) & 0xFFFF
            return ((self.rd16(pointer, True) | self.rd((pointer + 2) & 0xFFFF) << 16) + self.y) & 0xFFFFFF
        if mode == 'sr':
            return (self.s + self.fetch()) & 0xFFFF
        if mode == 'sry':          # (sr),Y
            pointer = (self.s + self.fetch()) & 0xFFFF
            return ((self.dbr << 16 | self.rd16(pointer, True)) + self.y) & 0xFFFFFF
        raise ValueError(mode)

    def operand(self, mode, wide):
        if mode == 'imm':
            return self.fetch16() if wide else self.fetch()
        return self.read(self.ea(mode), wide)

    # ALU -------------------------------------------------------------------
    def adc(self, value):
        wide = not self.m8
        mask, sign = (0xFFFF, 0x8000) if wide else (0xFF, 0x80)
        a = self.a & mask
        carry = self.p & C
        if self.p & D:
            result, digit = 0, carry
            for shift in range(0, 16 if wide else 8, 4):
                digit = ((a >> shift) & 0xF) + ((value >> shift) & 0xF) + digit
                if digit > 9:
                    digit += 6
                result |= (digit & 0xF) << shift
                digit = 1 if digit > 0xF else 0
            self.flag(V, ~(a ^ value) & (a ^ result) & sign)
            self.flag(C, digit)
        else:
            result = a + value + carry
            self.flag(V, ~(a ^ value) & (a ^ result) & sign)
            self.flag(C, result > mask)
        result &= mask
        self.set_a(result)
        self.nz(result, wide)

    def sbc(self, value):
        wide = not self.m8
        mask, sign = (0xFFFF, 0x8000) if wide else (0xFF, 0x80)
        a = self.a & mask
        if self.p & D:
            borrow = 0 if self.p & C else 1
            result = 0
            for shift in range(0, 16 if wide else 8, 4):
                digit = ((a >> shift) & 0xF) - ((value >> shift) & 0xF) - borrow
                borrow = 1 if digit < 0 else 0
                if digit < 0:
                    digit += 10
                result |= (digit & 0xF) << shift
            binary = a - value - (0 if self.p & C else 1)
            self.flag(V, (a ^ value) & (a ^ binary) & sign)
            self.flag(C, not borrow)
        else:
            result = a + (value ^ mask) + (self.p & C)
            self.flag(V, ~(a ^ (value ^ mask)) & (a ^ result) & sign)
            self.flag(C, result > mask)
        result &= mask
        self.set_a(result)
        self.nz(result, wide)

    def compare(self, register, value, wide):
        mask = 0xFFFF if wide else 0xFF
        result = (register & mask) - value
        self.flag(C, result >= 0)
        self.nz(result, wide)

    def set_a(self, value):
        if self.m8:
            self.a = (self.a & 0xFF00) | (value & 0xFF)
        else:
            self.a = value & 0xFFFF

    def set_index(self, name, value):
        setattr(self, name, value & (0xFF if self.x8 else 0xFFFF))

    def modify(self, mode, fn):
        """Read-modify-write on the accumulator or memory with the M width."""
        wide = not self.m8
        if mode == 'acc':
            result = fn(self.a & (0xFFFF if wide else 0xFF), wide)
            self.set_a(result)
        else:
            address = self.ea(mode)
            result = fn(self.read(address, wide), wide)
            self.write(address, result, wide)

    def branch(self, taken):
        offset = self.fetch()
        if taken:
            self.pc = (self.pc + (offset - 256 if offset & 0x80 else offset)) & 0xFFFF

    # Execution -------------------------------------------------------------
    def run(self, max_steps=10_000_000):
        try:
            while self.steps < max_steps:
                self.step()
            raise RuntimeError(f'65816 routine did not finish in {max_steps} steps')
        except Stop:
            return

    def step(self):
        address = self.pbr << 16 | self.pc
        hook = self.hooks.get(address)
        if hook is not None:
            hook(self)
            return
        self.steps += 1
        op = self.fetch()
        handler = OPS.get(op)
        if handler is None:
            raise NotImplementedError(f'65816 opcode ${op:02X} at ${address:06X}')
        handler(self)


# Instruction table ------------------------------------------------------------
OPS = {}

ALU_MODES = {0x01: 'indx', 0x03: 'sr', 0x05: 'dp', 0x07: 'indl', 0x09: 'imm', 0x0D: 'abs', 0x0F: 'long',
             0x11: 'indy', 0x12: 'ind', 0x13: 'sry', 0x15: 'dpx', 0x17: 'indly', 0x19: 'absy', 0x1D: 'absx',
             0x1F: 'longx'}


def _alu(base, fn):
    for low, mode in ALU_MODES.items():
        def op(cpu, mode=mode):
            fn(cpu, cpu.operand(mode, not cpu.m8))
        OPS[base | low] = op


def _ora(cpu, v):
    cpu.set_a((cpu.a | v)); cpu.nz(cpu.a, not cpu.m8)


def _and(cpu, v):
    cpu.set_a((cpu.a & v) | (cpu.a & 0xFF00 if cpu.m8 else 0)); cpu.nz(cpu.a, not cpu.m8)


def _eor(cpu, v):
    cpu.set_a((cpu.a ^ v)); cpu.nz(cpu.a, not cpu.m8)


def _lda(cpu, v):
    cpu.set_a(v); cpu.nz(v, not cpu.m8)


def _cmp(cpu, v):
    cpu.compare(cpu.a, v, not cpu.m8)


_alu(0x00, _ora)
_alu(0x20, _and)
_alu(0x40, _eor)
_alu(0x60, lambda cpu, v: cpu.adc(v))
_alu(0xA0, _lda)
_alu(0xC0, _cmp)
_alu(0xE0, lambda cpu, v: cpu.sbc(v))
for low, mode in ALU_MODES.items():
    if mode == 'imm':
        continue
    def _sta(cpu, mode=mode):
        cpu.write(cpu.ea(mode), cpu.a, not cpu.m8)
    OPS[0x80 | low] = _sta
OPS[0x89] = lambda cpu: cpu.flag(Z, (cpu.a & cpu.operand('imm', not cpu.m8) & (0xFF if cpu.m8 else 0xFFFF)) == 0)


def _shift(kind):
    def fn(cpu, value, wide):
        top = 0x8000 if wide else 0x80
        mask = 0xFFFF if wide else 0xFF
        carry = cpu.p & C
        if kind == 'asl':
            cpu.flag(C, value & top); value = (value << 1) & mask
        elif kind == 'lsr':
            cpu.flag(C, value & 1); value >>= 1
        elif kind == 'rol':
            cpu.flag(C, value & top); value = ((value << 1) | carry) & mask
        else:
            cpu.flag(C, value & 1); value = (value >> 1) | (top if carry else 0)
        return cpu.nz(value, wide)
    return fn


for base, kind in ((0x00, 'asl'), (0x20, 'rol'), (0x40, 'lsr'), (0x60, 'ror')):
    for low, mode in ((0x06, 'dp'), (0x0A, 'acc'), (0x0E, 'abs'), (0x16, 'dpx'), (0x1E, 'absx')):
        OPS[base | low] = lambda cpu, mode=mode, fn=_shift(kind): cpu.modify(mode, lambda v, w: fn(cpu, v, w))

for code, mode, delta in ((0xC6, 'dp', -1), (0xCE, 'abs', -1), (0xD6, 'dpx', -1), (0xDE, 'absx', -1), (0x3A, 'acc', -1),
                          (0xE6, 'dp', 1), (0xEE, 'abs', 1), (0xF6, 'dpx', 1), (0xFE, 'absx', 1), (0x1A, 'acc', 1)):
    OPS[code] = lambda cpu, mode=mode, delta=delta: cpu.modify(mode, lambda v, w: cpu.nz(v + delta, w))


def _tsb(cpu, mode, set_bits):
    wide = not cpu.m8
    address = cpu.ea(mode)
    value = cpu.read(address, wide)
    a = cpu.a & (0xFFFF if wide else 0xFF)
    cpu.flag(Z, (value & a) == 0)
    cpu.write(address, value | a if set_bits else value & ~a, wide)


OPS[0x04] = lambda cpu: _tsb(cpu, 'dp', True)
OPS[0x0C] = lambda cpu: _tsb(cpu, 'abs', True)
OPS[0x14] = lambda cpu: _tsb(cpu, 'dp', False)
OPS[0x1C] = lambda cpu: _tsb(cpu, 'abs', False)


def _bit(cpu, mode):
    wide = not cpu.m8
    value = cpu.operand(mode, wide)
    cpu.flag(Z, (cpu.a & value & (0xFFFF if wide else 0xFF)) == 0)
    cpu.flag(N, value & (0x8000 if wide else 0x80))
    cpu.flag(V, value & (0x4000 if wide else 0x40))


for code, mode in ((0x24, 'dp'), (0x2C, 'abs'), (0x34, 'dpx'), (0x3C, 'absx')):
    OPS[code] = lambda cpu, mode=mode: _bit(cpu, mode)

# Index registers
for code, mode in ((0xA2, 'imm'), (0xA6, 'dp'), (0xAE, 'abs'), (0xB6, 'dpy'), (0xBE, 'absy')):
    OPS[code] = lambda cpu, mode=mode: (cpu.set_index('x', cpu.operand(mode, not cpu.x8)), cpu.nz(cpu.x, not cpu.x8))
for code, mode in ((0xA0, 'imm'), (0xA4, 'dp'), (0xAC, 'abs'), (0xB4, 'dpx'), (0xBC, 'absx')):
    OPS[code] = lambda cpu, mode=mode: (cpu.set_index('y', cpu.operand(mode, not cpu.x8)), cpu.nz(cpu.y, not cpu.x8))
for code, mode in ((0x86, 'dp'), (0x8E, 'abs'), (0x96, 'dpy')):
    OPS[code] = lambda cpu, mode=mode: cpu.write(cpu.ea(mode), cpu.x, not cpu.x8)
for code, mode in ((0x84, 'dp'), (0x8C, 'abs'), (0x94, 'dpx')):
    OPS[code] = lambda cpu, mode=mode: cpu.write(cpu.ea(mode), cpu.y, not cpu.x8)
for code, mode in ((0x64, 'dp'), (0x74, 'dpx'), (0x9C, 'abs'), (0x9E, 'absx')):
    OPS[code] = lambda cpu, mode=mode: cpu.write(cpu.ea(mode), 0, not cpu.m8)
for code, mode in ((0xE0, 'imm'), (0xE4, 'dp'), (0xEC, 'abs')):
    OPS[code] = lambda cpu, mode=mode: cpu.compare(cpu.x, cpu.operand(mode, not cpu.x8), not cpu.x8)
for code, mode in ((0xC0, 'imm'), (0xC4, 'dp'), (0xCC, 'abs')):
    OPS[code] = lambda cpu, mode=mode: cpu.compare(cpu.y, cpu.operand(mode, not cpu.x8), not cpu.x8)
OPS[0xE8] = lambda cpu: (cpu.set_index('x', cpu.x + 1), cpu.nz(cpu.x, not cpu.x8))
OPS[0xC8] = lambda cpu: (cpu.set_index('y', cpu.y + 1), cpu.nz(cpu.y, not cpu.x8))
OPS[0xCA] = lambda cpu: (cpu.set_index('x', cpu.x - 1), cpu.nz(cpu.x, not cpu.x8))
OPS[0x88] = lambda cpu: (cpu.set_index('y', cpu.y - 1), cpu.nz(cpu.y, not cpu.x8))

# Transfers
OPS[0xAA] = lambda cpu: (cpu.set_index('x', cpu.a), cpu.nz(cpu.x, not cpu.x8))
OPS[0xA8] = lambda cpu: (cpu.set_index('y', cpu.a), cpu.nz(cpu.y, not cpu.x8))
OPS[0x8A] = lambda cpu: (cpu.set_a(cpu.x), cpu.nz(cpu.a, not cpu.m8))
OPS[0x98] = lambda cpu: (cpu.set_a(cpu.y), cpu.nz(cpu.a, not cpu.m8))
OPS[0x9B] = lambda cpu: (cpu.set_index('y', cpu.x), cpu.nz(cpu.y, not cpu.x8))
OPS[0xBB] = lambda cpu: (cpu.set_index('x', cpu.y), cpu.nz(cpu.x, not cpu.x8))
OPS[0xBA] = lambda cpu: (cpu.set_index('x', cpu.s), cpu.nz(cpu.x, not cpu.x8))
OPS[0x9A] = lambda cpu: setattr(cpu, 's', cpu.x)
OPS[0x5B] = lambda cpu: (setattr(cpu, 'd', cpu.a & 0xFFFF), cpu.nz(cpu.d, True))
OPS[0x7B] = lambda cpu: (setattr(cpu, 'a', cpu.d), cpu.nz(cpu.a, True))
OPS[0x1B] = lambda cpu: setattr(cpu, 's', cpu.a & 0xFFFF)
OPS[0x3B] = lambda cpu: (setattr(cpu, 'a', cpu.s), cpu.nz(cpu.a, True))
OPS[0xEB] = lambda cpu: (setattr(cpu, 'a', ((cpu.a & 0xFF) << 8) | (cpu.a >> 8)), cpu.nz(cpu.a & 0xFF, False))

# Flags
OPS[0x18] = lambda cpu: cpu.flag(C, False)
OPS[0x38] = lambda cpu: cpu.flag(C, True)
OPS[0x58] = lambda cpu: cpu.flag(I, False)
OPS[0x78] = lambda cpu: cpu.flag(I, True)
OPS[0xB8] = lambda cpu: cpu.flag(V, False)
OPS[0xD8] = lambda cpu: cpu.flag(D, False)
OPS[0xF8] = lambda cpu: cpu.flag(D, True)
OPS[0xC2] = lambda cpu: cpu.set_p(cpu.p & ~cpu.fetch())
OPS[0xE2] = lambda cpu: cpu.set_p(cpu.p | cpu.fetch())
OPS[0xFB] = lambda cpu: None   # XCE: the routines stay in native mode
OPS[0xEA] = lambda cpu: None
OPS[0x42] = lambda cpu: cpu.fetch()

# Stack
OPS[0x48] = lambda cpu: cpu.push(cpu.a) if cpu.m8 else cpu.push16(cpu.a)
OPS[0x68] = lambda cpu: (cpu.set_a(cpu.pull() if cpu.m8 else cpu.pull16()), cpu.nz(cpu.a, not cpu.m8))
OPS[0xDA] = lambda cpu: cpu.push(cpu.x) if cpu.x8 else cpu.push16(cpu.x)
OPS[0xFA] = lambda cpu: (cpu.set_index('x', cpu.pull() if cpu.x8 else cpu.pull16()), cpu.nz(cpu.x, not cpu.x8))
OPS[0x5A] = lambda cpu: cpu.push(cpu.y) if cpu.x8 else cpu.push16(cpu.y)
OPS[0x7A] = lambda cpu: (cpu.set_index('y', cpu.pull() if cpu.x8 else cpu.pull16()), cpu.nz(cpu.y, not cpu.x8))
OPS[0x08] = lambda cpu: cpu.push(cpu.p)
OPS[0x28] = lambda cpu: cpu.set_p(cpu.pull())
OPS[0x8B] = lambda cpu: cpu.push(cpu.dbr)
OPS[0xAB] = lambda cpu: (setattr(cpu, 'dbr', cpu.pull()), cpu.nz(cpu.dbr, False))
OPS[0x4B] = lambda cpu: cpu.push(cpu.pbr)
OPS[0x0B] = lambda cpu: cpu.push16(cpu.d)
OPS[0x2B] = lambda cpu: (setattr(cpu, 'd', cpu.pull16()), cpu.nz(cpu.d, True))
OPS[0xF4] = lambda cpu: cpu.push16(cpu.fetch16())
OPS[0xD4] = lambda cpu: cpu.push16(cpu.rd16((cpu.d + cpu.fetch()) & 0xFFFF, True))


def _per(cpu):
    offset = cpu.fetch16()
    cpu.push16((cpu.pc + offset) & 0xFFFF)


OPS[0x62] = _per

# Branches and jumps
OPS[0x10] = lambda cpu: cpu.branch(not cpu.p & N)
OPS[0x30] = lambda cpu: cpu.branch(cpu.p & N)
OPS[0x50] = lambda cpu: cpu.branch(not cpu.p & V)
OPS[0x70] = lambda cpu: cpu.branch(cpu.p & V)
OPS[0x90] = lambda cpu: cpu.branch(not cpu.p & C)
OPS[0xB0] = lambda cpu: cpu.branch(cpu.p & C)
OPS[0xD0] = lambda cpu: cpu.branch(not cpu.p & Z)
OPS[0xF0] = lambda cpu: cpu.branch(cpu.p & Z)
OPS[0x80] = lambda cpu: cpu.branch(True)


def _brl(cpu):
    offset = cpu.fetch16()
    cpu.pc = (cpu.pc + offset) & 0xFFFF


OPS[0x82] = _brl
OPS[0x4C] = lambda cpu: setattr(cpu, 'pc', cpu.fetch16())


def _jml(cpu):
    target = cpu.fetch24()
    cpu.pbr, cpu.pc = target >> 16, target & 0xFFFF


OPS[0x5C] = _jml
OPS[0x6C] = lambda cpu: setattr(cpu, 'pc', cpu.rd16(cpu.fetch16(), True))
OPS[0x7C] = lambda cpu: setattr(cpu, 'pc', cpu.rd16(cpu.pbr << 16 | ((cpu.fetch16() + cpu.x) & 0xFFFF), True))


def _jml_ind(cpu):
    pointer = cpu.fetch16()
    target = cpu.rd16(pointer, True) | cpu.rd((pointer + 2) & 0xFFFF) << 16
    cpu.pbr, cpu.pc = target >> 16, target & 0xFFFF


OPS[0xDC] = _jml_ind


def _jsr(cpu):
    target = cpu.fetch16()
    cpu.push16((cpu.pc - 1) & 0xFFFF)
    cpu.pc = target


def _jsr_indx(cpu):
    pointer = cpu.fetch16()
    cpu.push16((cpu.pc - 1) & 0xFFFF)
    cpu.pc = cpu.rd16(cpu.pbr << 16 | ((pointer + cpu.x) & 0xFFFF), True)


def _jsl(cpu):
    target = cpu.fetch16()
    bank = cpu.fetch()
    cpu.push(cpu.pbr)
    cpu.push16((cpu.pc - 1) & 0xFFFF)
    cpu.pbr, cpu.pc = bank, target


def _rtl(cpu):
    cpu.pc = (cpu.pull16() + 1) & 0xFFFF
    cpu.pbr = cpu.pull()


def _rti(cpu):
    cpu.set_p(cpu.pull())
    cpu.pc = cpu.pull16()
    cpu.pbr = cpu.pull()


OPS[0x20] = _jsr
OPS[0xFC] = _jsr_indx
OPS[0x22] = _jsl
OPS[0x60] = lambda cpu: setattr(cpu, 'pc', (cpu.pull16() + 1) & 0xFFFF)
OPS[0x6B] = _rtl
OPS[0x40] = _rti


def _block_move(cpu, step):
    dest = cpu.fetch()
    source = cpu.fetch()
    cpu.dbr = dest
    while True:
        cpu.wr(dest << 16 | cpu.y, cpu.rd(source << 16 | cpu.x))
        cpu.set_index('x', cpu.x + step)
        cpu.set_index('y', cpu.y + step)
        cpu.a = (cpu.a - 1) & 0xFFFF
        if cpu.a == 0xFFFF:
            return


OPS[0x54] = lambda cpu: _block_move(cpu, 1)
OPS[0x44] = lambda cpu: _block_move(cpu, -1)
