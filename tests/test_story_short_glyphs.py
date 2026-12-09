import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
from port_font import SHORT_COUNT, SHORT_FIRST, SourceFont

GLYPHS = 200


def synthetic_font(root):
    assets = root / 'assets/font'
    (assets / 'charmap').mkdir(parents=True)
    rows = '\n'.join(f'{r:04X}' for r in [0, 0] + [0x8000] * 14)
    (assets / 'kamaitachi_rom_font.bdf').write_text(
        ''.join(f'ENCODING {code}\nBITMAP\n{rows}\nENDCHAR\n' for code in range(1, GLYPHS + 1)))
    (assets / 'kamaitachi_font_metadata.json').write_text(json.dumps([dict(code=c, width=9) for c in range(1, GLYPHS + 1)]))
    (assets / 'charmap/kamaitachi_charmap_full.json').write_text(json.dumps({'Ａ': '0x0001', '。': '0x0002'}))
    return SourceFont(root, 'Ａ')


def read(data, short):
    """What novel.c revealOne takes from the bytes: control bytes, and glyphs as their two-byte code."""
    out, i = [], 0
    while i < len(data):
        c = data[i]
        if c >= SHORT_FIRST and short:
            out.append(short[c - SHORT_FIRST]); i += 1
        elif 0x81 <= c <= 0x9F:
            out.append(c << 8 | data[i + 1]); i += 2
        else:
            out.append(c); i += 1
    return out


class ShortGlyphTests(unittest.TestCase):
    def test_the_most_used_glyphs_are_one_byte_and_read_back_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            font = synthetic_font(Path(tmp))
            # Glyph g is used GLYPHS - g + 1 times, so the first SHORT_COUNT are the most used; the
            # string runs carry control bytes, an argument and a mark.
            texts = [[['\x12\x41', [g] * (GLYPHS - g + 1), '\n。']] for g in range(1, GLYPHS + 1)]
            short = font.short_codes(runs for block in texts for runs in block)
            self.assertEqual(len(short), SHORT_COUNT)
            self.assertEqual(sorted(short.values()), list(range(SHORT_FIRST, 0x100)))
            # The mark is glyph 2 as well (the punctuation keeps its shift_jis code).
            mark = int.from_bytes('。'.encode('shift_jis'), 'big')
            self.assertEqual(font.mapping[2], mark)
            self.assertEqual(set(short), {font.mapping[g] for g in range(1, SHORT_COUNT + 1)})
            table = [code for code, _ in sorted(short.items(), key=lambda item: item[1])]
            for block in texts:
                for runs in block:
                    plain, packed = font.runs_bytes(runs), font.runs_bytes(runs, short)
                    self.assertEqual(read(packed, table), read(plain, None))
                    self.assertTrue(packed.startswith(b'\x12\x41'))
            common, rare = font.runs_bytes([[1]], short), font.runs_bytes([[GLYPHS]], short)
            self.assertEqual(len(common), 1)
            self.assertEqual(rare, font.mapping[GLYPHS].to_bytes(2, 'big'))

    def test_a_byte_the_renderer_reads_as_a_glyph_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            font = synthetic_font(Path(tmp))
            with self.assertRaises(ValueError):
                font.runs_bytes(['ｱ'])        # one shift_jis byte from 0xA1: a one-byte glyph's place


if __name__ == '__main__':
    unittest.main()
