from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/common'))
from cpu65816 import CPU, Stop, C, N, V, Z  # noqa: E402


class Memory:
    """Flat 16 MB address space for synthetic programs."""

    def __init__(self):
        self.data = {}

    def read(self, address):
        return self.data.get(address, 0)

    def write(self, address, value):
        self.data[address] = value & 0xFF


def run(code, setup=None, start=0x008000):
    memory = Memory()
    for i, byte in enumerate(code):
        memory.data[start + i] = byte
    cpu = CPU(memory)
    cpu.pbr, cpu.pc = start >> 16, start & 0xFFFF
    cpu.p = 0x30
    if setup:
        setup(cpu, memory)
    end = start + len(code)

    def stop(_):
        raise Stop

    cpu.hooks[end] = stop
    cpu.run(10_000)
    return cpu, memory


class CPUTests(unittest.TestCase):
    def test_8_and_16_bit_add_with_carry_and_overflow(self):
        # LDA #$7F; CLC; ADC #$01 (8-bit) -> $80, V set
        cpu, _ = run(bytes([0xA9, 0x7F, 0x18, 0x69, 0x01]))
        self.assertEqual(cpu.a & 0xFF, 0x80)
        self.assertTrue(cpu.p & V and cpu.p & N)
        # REP #$20; LDA #$FFFF; CLC; ADC #$0001 -> $0000 with carry
        cpu, _ = run(bytes([0xC2, 0x20, 0xA9, 0xFF, 0xFF, 0x18, 0x69, 0x01, 0x00]))
        self.assertEqual(cpu.a, 0)
        self.assertTrue(cpu.p & C and cpu.p & Z)

    def test_subtract_compare_and_branch(self):
        # LDA #$05; SEC; SBC #$07 -> $FE with a borrow (carry clear)
        cpu, _ = run(bytes([0xA9, 0x05, 0x38, 0xE9, 0x07]))
        self.assertEqual(cpu.a & 0xFF, 0xFE)
        self.assertFalse(cpu.p & C)
        # ... CMP #$FE sets Z and C; BEQ skips LDA #$00
        cpu, _ = run(bytes([0xA9, 0x05, 0x38, 0xE9, 0x07, 0xC9, 0xFE, 0xF0, 0x02, 0xA9, 0x00]))
        self.assertEqual(cpu.a & 0xFF, 0xFE)
        self.assertTrue(cpu.p & C and cpu.p & Z)

    def test_decimal_mode(self):
        # SED; LDA #$19; CLC; ADC #$28 -> $47 ; SEC; SBC #$48 -> $99 with borrow
        cpu, _ = run(bytes([0xF8, 0xA9, 0x19, 0x18, 0x69, 0x28, 0x38, 0xE9, 0x48]))
        self.assertEqual(cpu.a & 0xFF, 0x99)
        self.assertFalse(cpu.p & C)

    def test_accumulator_high_byte_survives_8_bit_mode_and_xba(self):
        # REP #$20; LDA #$1234; SEP #$20; LDA #$56; XBA -> A = $5612
        cpu, _ = run(bytes([0xC2, 0x20, 0xA9, 0x34, 0x12, 0xE2, 0x20, 0xA9, 0x56, 0xEB]))
        self.assertEqual(cpu.a, 0x5612)

    def test_index_width_and_indirect_long_indexed_store(self):
        def setup(cpu, memory):
            memory.data.update({0x10: 0x00, 0x11: 0x20, 0x12: 0x7E})   # [$10] = $7E:2000
        # REP #$10; LDY #$0102; LDA #$AB; STA [$10],Y ; SEP #$10 clears the index high bytes
        cpu, memory = run(bytes([0xC2, 0x10, 0xA0, 0x02, 0x01, 0xA9, 0xAB, 0x97, 0x10, 0xE2, 0x10]), setup)
        self.assertEqual(memory.data[0x7E2102], 0xAB)
        self.assertEqual(cpu.y, 0x02)

    def test_subroutines_stack_and_bit_operations(self):
        code = bytes([
            0x20, 0x0E, 0x80,           # $8000 JSR $800E
            0x22, 0x14, 0x80, 0x00,     # $8003 JSL $008014
            0xF4, 0x34, 0x12,           # $8007 PEA $1234
            0x68,                       # $800A PLA (8-bit: $34)
            0x4C, 0x1B, 0x80,           # $800B JMP $801B (end)
            0xA9, 0x0F,                 # $800E LDA #$0F
            0x0C, 0x00, 0x30,           # $8010 TSB $3000
            0x60,                       # $8013 RTS
            0xA9, 0x03,                 # $8014 LDA #$03
            0x1C, 0x00, 0x30,           # $8016 TRB $3000
            0x6B,                       # $8019 RTL
            0xEA,                       # $801A
        ])

        def setup(cpu, memory):
            memory.data[0x3000] = 0xF0
            cpu.s = 0x01FF
        cpu, memory = run(code, setup)
        self.assertEqual(memory.data[0x3000], 0xFC)
        self.assertEqual(cpu.a & 0xFF, 0x34)
        self.assertEqual(cpu.s, 0x01FE)            # one byte of PEA left on the stack

    def test_block_move(self):
        def setup(cpu, memory):
            for i in range(4):
                memory.data[0x7E1000 + i] = i + 1
        # REP #$30; LDA #$0003; LDX #$1000; LDY #$2000; MVN $7F,$7E
        cpu, memory = run(bytes([0xC2, 0x30, 0xA9, 0x03, 0x00, 0xA2, 0x00, 0x10, 0xA0, 0x00, 0x20, 0x54, 0x7F, 0x7E]), setup)
        self.assertEqual([memory.data[0x7F2000 + i] for i in range(4)], [1, 2, 3, 4])
        self.assertEqual(cpu.a, 0xFFFF)
        self.assertEqual(cpu.dbr, 0x7F)

    def test_unknown_opcode_and_hooks(self):
        with self.assertRaises(NotImplementedError):
            run(bytes([0xDB]))                      # STP is not modelled
        calls = []

        def setup(cpu, _):
            def hook(c):
                calls.append(c.a & 0xFF)
                c.pc += 1                           # skip the hooked byte
            cpu.hooks[0x008002] = hook
        run(bytes([0xA9, 0x42, 0x00]), setup)       # the BRK at $8002 is replaced by the hook
        self.assertEqual(calls, [0x42])


if __name__ == '__main__':
    unittest.main()
