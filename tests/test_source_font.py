from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
from port_font import render, index, transport, SourceFont


class SourceFontTests(unittest.TestCase):
    def test_transport_roundtrip(self):
        for slot in range(60*188):
            self.assertEqual(index(transport(slot)), slot)

    def test_full_height_width_and_shadow(self):
        rows = [0, 0] + [0x8000 | (1 << 3)] * 14
        fragment = render(rows, False)
        def pixel(x, y):
            value = fragment[y*8+x//2]
            return value >> 4 if x % 2 == 0 else value & 15
        for y in range(14):
            self.assertEqual(pixel(0, y), 15)
            self.assertEqual(pixel(12, y), 15)
        self.assertEqual(pixel(13, 14), 14)
        self.assertEqual(pixel(14, 14), 0)
        bold = render(rows, True)
        self.assertEqual(bold[14*8+7] >> 4, 14)

    def test_raw_glyphs_never_alias_other_raw_glyphs(self):
        root = ROOT / 'targets/md/engine'
        if not (root / 'assets/font/kamaitachi_rom_font.bdf').exists(): self.skipTest('local source font absent')
        font = SourceFont(root, '透真理セーブデータ')
        self.assertEqual(len(font.mapping), len(set(font.mapping.values())))
        for rows in font.rows.values():
            self.assertEqual(len(render(rows, False)), 128)
        for raw in font.mapping:
            encoded = font.encode_runs([[raw]])
            self.assertTrue(encoded.startswith('"\\x'))

    def test_ui_is_built_from_rom_font_without_legacy_bitmap(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);assets=root/'assets/font';(assets/'charmap').mkdir(parents=True)
            rows=[0,0]+[0x8000]*14
            (assets/'kamaitachi_rom_font.bdf').write_text('ENCODING 1\nBITMAP\n'+'\n'.join(f'{r:04X}' for r in rows)+'\nENDCHAR\n')
            (assets/'kamaitachi_font_metadata.json').write_text(json.dumps([dict(code=1,width=9)]))
            (assets/'charmap/kamaitachi_charmap_full.json').write_text(json.dumps({'Ａ':'0x0001'}))
            font=SourceFont(root,'Ａ');font.encode_runs([[1]])
            output=root/'res';output.mkdir();report=font.write(output)
            glyphs = (output/'font12_1bpp.bin').read_bytes()
            widths = (output/'font12_w.bin').read_bytes()
            indices = (output/'font12_idx.bin').read_bytes()
            slots = {index(code) for code in (*font.ui, font.mapping[1])}
            self.assertEqual(report['font_bytes'], 28 * len(slots))
            ui_slot = int.from_bytes(indices[2 * index(0x8260):2 * index(0x8260) + 2], 'big')
            self.assertEqual(glyphs[ui_slot * 28:(ui_slot + 1) * 28], b''.join(r.to_bytes(2, 'big') for r in rows[2:]))
            self.assertEqual(widths[index(0x8260)] & 63, 9)
            last_slot = max(slots)
            self.assertEqual(len(widths), last_slot + 1)
            self.assertEqual(len(indices), 2 * len(widths))
            self.assertEqual(widths[1], 0)
            self.assertEqual(indices[2:4], b'\xff\xff')
            self.assertFalse((root/'res/font/kamaitachi').exists())
