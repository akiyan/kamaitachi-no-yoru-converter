"""SPC700, S-DSP and ROM table checks on synthetic data (no game ROM needed)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'decoder/tools')]
from sdsp import DSP  # noqa: E402
from spc_core import SPC700  # noqa: E402
from spc_host import sample_lists, table_record  # noqa: E402
from render_sample import render_sample  # noqa: E402
from romlib import lorom_to_file  # noqa: E402


def machine(program, at=0x0200):
    ram = bytearray(0x10000)
    ram[at:at + len(program)] = program
    return SPC700(ram, DSP(), at), ram


def step(cpu, count):
    for _ in range(count):
        op = cpu.ram[cpu.pc]
        cpu.pc = (cpu.pc + 1) & 0xFFFF
        cpu.cycles += cpu.ops[op]()


class Core(unittest.TestCase):
    def test_arithmetic_and_flags(self):
        # MOV A,#$F0; ADC A,#$20 (carry clear); MOV Y,#$12; MUL YA
        cpu, _ = machine(bytes([0xE8, 0xF0, 0x88, 0x20, 0x8D, 0x12, 0xCF]))
        step(cpu, 2)
        self.assertEqual(cpu.a, 0x10)
        self.assertTrue(cpu.psw & 0x01)
        step(cpu, 2)
        self.assertEqual((cpu.y << 8) | cpu.a, 0x12 * 0x10)

    def test_division_and_words(self):
        # MOV A,#$34; MOV Y,#$12; MOV X,#$10; DIV YA,X; MOVW $20,YA; INCW $20
        cpu, ram = machine(bytes([0xE8, 0x34, 0x8D, 0x12, 0xCD, 0x10, 0x9E, 0xDA, 0x20, 0x3A, 0x20]))
        step(cpu, 4)
        self.assertEqual((cpu.a, cpu.y), (0x23, 0x04))   # quotient overflows 8 bits
        self.assertTrue(cpu.psw & 0x40)
        step(cpu, 2)
        self.assertEqual(ram[0x20] | ram[0x21] << 8, ((cpu.y << 8) | cpu.a) + 1)

    def test_branch_cycles_and_call(self):
        # BRA +2; NOP; NOP; CALL $0300 ; at $0300: RET
        cpu, ram = machine(bytes([0x2F, 0x02, 0x00, 0x00, 0x3F, 0x00, 0x03]))
        ram[0x0300] = 0x6F
        cpu.run(64)
        self.assertGreaterEqual(cpu.cycles, 64)
        self.assertNotEqual(cpu.pc, 0x0200)

    def test_timer_counts_and_clears_on_read(self):
        # MOV $FA,#$02 (timer 0 target); MOV $F1,#$01 (enable); then spin.
        cpu, _ = machine(bytes([0x8F, 0x02, 0xFA, 0x8F, 0x01, 0xF1, 0x2F, 0xFE]))
        cpu.run(128 * 2 * 5 + 40)
        self.assertEqual(cpu.io_read(0xFD), 5)
        self.assertEqual(cpu.io_read(0xFD), 0)

    def test_ports_and_dsp_bus(self):
        # MOV A,$F4; MOV $F5,A; MOV $F2,#$4C; MOV $F3,#$01
        cpu, _ = machine(bytes([0xE4, 0xF4, 0xC4, 0xF5, 0x8F, 0x4C, 0xF2, 0x8F, 0x01, 0xF3]))
        cpu.in_ports[0] = 0x5A
        step(cpu, 4)
        self.assertEqual(cpu.out_ports[1], 0x5A)
        self.assertEqual(cpu.dsp.new_kon, 1)


class Dsp(unittest.TestCase):
    def test_brr_filter_zero_and_end_silences(self):
        dsp = DSP()
        ram = bytearray(0x10000)
        dsp.ram = ram
        # DIR at $0100 -> sample at $0200: shift 12, filter 0; the second block ends without loop.
        ram[0x0100:0x0104] = bytes([0x00, 0x02, 0x00, 0x02])
        ram[0x0200] = 0xC0
        ram[0x0201:0x0209] = bytes([0x12, 0x34, 0x56, 0x70, 0x00, 0x00, 0x00, 0x00])
        ram[0x0209] = 0xC1
        for addr, value in ((0x5D, 0x01), (0x6C, 0x00), (0x00, 0x7F), (0x01, 0x7F), (0x02, 0x00),
                            (0x03, 0x10), (0x04, 0x00), (0x05, 0x00), (0x07, 0x7F), (0x0C, 0x7F), (0x1C, 0x7F)):
            dsp.write(addr, value)
        dsp.write(0x4C, 0x01)
        heard = False
        decoded = set()
        for _ in range(80):
            dsp.sample()
            heard = heard or any(dsp.samples[-2:])
            decoded.update(dsp.voices[0].buf[:12])
        voice = dsp.voices[0]
        # Shift 12: nibble n decodes to (n << 12) >> 1, stored doubled.
        self.assertTrue({4096, 8192, 12288} <= decoded)
        self.assertTrue(heard)
        self.assertEqual(voice.env, 0)       # the end block without loop silences the voice
        self.assertTrue(dsp.regs[0x7C] & 1)


class RomTables(unittest.TestCase):
    def test_length_prefixed_tables_and_sample_lists(self):
        rom = bytearray(0x200000)
        start = lorom_to_file(0x108000)
        rom[start:start + 9] = bytes([3, 0, 1, 2, 3, 2, 0, 9, 9])
        self.assertEqual(table_record(rom, 0x108000, 1), (start + 7, 2))
        lists = lorom_to_file(0x00DE18)
        rom[lists:lists + 8] = bytes([1, 1, 5, 3, 1, 6, 7, 8])
        self.assertEqual(sample_lists(rom, 0), ([5], []))
        self.assertEqual(sample_lists(rom, 1), ([6], [7, 8]))


def drum_rom():
    """A ROM whose sample table holds one two-block, unlooped BRR sample."""
    rom = bytearray(0x200000)
    brr = bytes([0xC0, 0x77, 0x77, 0x77, 0x77, 0x99, 0x99, 0x99, 0x99, 0xC1]) + bytes(8)
    record = bytes([0, 0, 0xFF, 0xE0, 0x7F, 0, 0x10]) + brr
    start = lorom_to_file(0x108000)
    rom[start:start + 2 + len(record)] = len(record).to_bytes(2, 'little') + record
    return bytes(rom)


class RenderSample(unittest.TestCase):
    def test_one_shot_sample_renders_and_ends(self):
        samples = render_sample(drum_rom(), 0, 0x1000)
        self.assertTrue(any(samples))
        self.assertLess(len(samples), 64)      # two BRR blocks at 1:1 pitch, then silence
        faster = render_sample(drum_rom(), 0, 0x2000)
        self.assertLess(len(faster), len(samples))


if __name__ == '__main__':
    unittest.main()
