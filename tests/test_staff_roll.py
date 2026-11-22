"""Staff roll: the bank $5E tables read from a synthetic ROM (no game data)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'targets/md/engine/scripts')]
import staff_roll as sr  # noqa: E402


def put(rom, address, data):
    offset = sr.file_offset(address)
    rom[offset:offset + len(data)] = bytes(data)


def code(rom, spec, value):
    address, opcode, store = spec
    put(rom, address, opcode + value.to_bytes(2, 'little') + store)


def glyph(seed):
    # Three tile rows of three tiles; the middle tile of the last row stays empty.
    data = bytearray(72)
    for row in range(3):
        for part in range(3):
            if (row, part) != (2, 1):
                data[24 * row + 8 * part:24 * row + 8 * part + 8] = bytes([seed + row * 3 + part] * 8)
    return data


class StaffRoll(unittest.TestCase):
    def setUp(self):
        self.rom = bytearray(0x300000)
        code(self.rom, sr.BLANK_ROWS, 2)
        code(self.rom, sr.TAIL_ROWS, 1)
        code(self.rom, sr.ROW_PIXELS, 32)
        put(self.rom, sr.PROGRAM, [0, 0x80, 1, 0xFF])
        lines = [[1, 0, 2, 0xFF], [0, 0, 2, 0xFF]]
        offsets, data = [], []
        for line in lines:
            offsets.append(len(data))
            data += line
        put(self.rom, sr.OFFSETS, b''.join(v.to_bytes(2, 'little') for v in offsets))
        put(self.rom, sr.STRINGS, data)
        glyphs = 0x5F8000
        put(self.rom, sr.GLYPHS, b''.join((glyphs + 72 * i).to_bytes(3, 'little') for i in range(2)))
        put(self.rom, glyphs, glyph(0x10) + glyph(0x40))

    def test_rows_expand_blank_entries_and_the_tail(self):
        roll = sr.decode(bytes(self.rom))
        # Line 0, two blank rows, line 1, then the end row and one tail row.
        self.assertEqual(roll['rows'], [0, None, None, 1, None, None])
        self.assertEqual(roll['stop_pixels'], sr.FIRST_ROW_PIXELS + 32 * 5 + 1)
        self.assertEqual(roll['program'], [0, 0x80, 1, 0xFF])

    def test_glyphs_are_three_tiles_wide_and_spaces_one(self):
        roll = sr.decode(bytes(self.rom))
        first = roll['lines'][0]
        # Glyph 1 at columns 0-2, a space, glyph 2 at columns 4-6; tiles are numbered row by row.
        self.assertEqual(first['map'][0][:8], [1, 2, 3, 0, 4, 5, 6, 0])
        self.assertEqual(first['map'][2][:7], [13, 0, 14, 0, 15, 0, 16])
        self.assertEqual(bytes.fromhex(first['tiles'][0]), bytes([0x10] * 8))
        second = roll['lines'][1]
        self.assertEqual(second['map'][0][2:5], [1, 2, 3])
        self.assertEqual(len(second['tiles']), 8)

    def test_code_and_width_checks(self):
        broken = bytearray(self.rom)
        put(broken, sr.TAIL_ROWS[0], b'\xEA')
        with self.assertRaises(ValueError):
            sr.decode(bytes(broken))
        wide = bytearray(self.rom)
        put(wide, sr.STRINGS, [1] * 11 + [0xFF])
        with self.assertRaises(ValueError):
            sr.decode(bytes(wide))

    def test_md_header_holds_rows_and_tiles(self):
        import json
        import tempfile
        from compile_port import credits_header
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'staff-roll.json'
            path.write_text(json.dumps(sr.decode(bytes(self.rom))))
            header = credits_header(path)
        self.assertIn('#define CRD_ROWS 6', header)
        self.assertIn('static const unsigned char CRD_ROW_LINE[] = {0,255,255,1,255,255};', header)
        self.assertIn('#define CRD_SLOT_TILES 16', header)
        self.assertIn('#define CRD_LINES 0', credits_header(None))
        self.assertIn('#define CRD_SLOW_COUNT 0', header)
        with tempfile.TemporaryDirectory() as tmp:
            # The measured slow pixels reach the header in pixel order.
            path = Path(tmp) / 'staff-roll.json'
            path.write_text(json.dumps(dict(sr.decode(bytes(self.rom)), pixel_frames={'519': 4, '36': 5})))
            header = credits_header(path)
        self.assertIn('#define CRD_SLOW_COUNT 2', header)
        self.assertIn('static const unsigned short CRD_SLOW_PIXEL[] = {36,519};', header)
        self.assertIn('static const unsigned char CRD_SLOW_FRAMES[] = {5,4};', header)


if __name__ == '__main__':
    unittest.main()
