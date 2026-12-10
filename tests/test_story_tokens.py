"""The story's text with its most used glyphs as a byte and its repeated runs as one code
(story_tokens.encode), read back the way novel.c revealOne reads it. Synthetic glyphs only."""
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
from port_font import SHORT_COUNT, SHORT_FIRST, SourceFont, index, transport
import story_tokens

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


def read(data, coded):
    """What revealOne takes from an item's bytes: control bytes, and glyphs as their two-byte code,
    a run's glyphs read in the table and the text taken up again after its code."""
    short, table = coded['short'], coded['table']
    out, i, back, data = [], 0, None, bytes(data) + b'\0'
    while True:
        c = data[i]
        if c == 0:
            if back is None:
                return out
            data, i, back = back
            continue
        if c >= SHORT_FIRST:
            code, size = short[c - SHORT_FIRST], 1
        elif 0x81 <= c <= 0x9F:
            code, size = c << 8 | data[i + 1], 2
        else:
            out.append(c); i += 1
            continue
        slot = index(code)
        if back is None and coded['first'] is not None and coded['first'] <= slot <= coded['last']:
            at = int.from_bytes(table[2 * (slot - coded['first']):][:2], 'big')
            if at:
                back = (data, i + size, None)
                data, i = table, at
                continue
        out.append(code); i += size


class StoryTokenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.font = synthetic_font(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def items(self):
        """Lines of glyph runs between control bytes (0x12 and its argument 0x41, a newline): a few
        phrases repeated in a random order, and some glyphs used once."""
        rng = random.Random(3)
        phrases = [[rng.randrange(1, GLYPHS + 1) for _ in range(rng.randrange(2, 7))] for _ in range(40)]
        lines = []
        for n in range(300):
            runs = ['\x12\x41']
            for _ in range(rng.randrange(1, 5)):
                runs.append(rng.choice(phrases) + [rng.randrange(1, GLYPHS + 1)])
                runs.append('\n')
            lines.append(list(self.font.codes(runs)))
        return lines

    def test_the_text_reads_back_the_same_and_shrinks(self):
        items = self.items()
        coded = story_tokens.encode(items, self.font.token_codes())
        self.assertGreater(coded['runs'], 0)
        self.assertEqual(len(coded['short']), SHORT_COUNT)
        for item, data in zip(items, coded['items']):
            self.assertEqual(read(data, coded), item)
            self.assertTrue(data.startswith(b'\x12\x41'))
            self.assertNotIn(0, data)
        plain = sum(sum(1 if u < 0x100 else 2 for u in item) for item in items)
        self.assertLess(sum(map(len, coded['items'])) + len(coded['table']), plain * 0.7)

    def test_runs_take_codes_no_glyph_has(self):
        codes = self.font.token_codes()
        glyphs = set(self.font.mapping.values()) | self.font.reserved
        self.assertFalse(glyphs & set(codes))
        self.assertGreater(index(codes[0]), max(index(c) for c in self.font.mapping.values()))
        coded = story_tokens.encode(self.items(), codes)
        self.assertEqual(coded['first'], index(codes[0]))

    def test_a_reserved_glyph_among_the_codes_stays_a_glyph(self):
        codes = self.font.token_codes()
        reserved = codes.pop(3)          # as the UI keeps a glyph between the runs' codes
        items = self.items() + [[reserved, reserved]]
        coded = story_tokens.encode(items, codes)
        self.assertGreater(coded['last'], index(reserved))
        hole = index(reserved) - coded['first']
        self.assertEqual(coded['table'][2 * hole:2 * hole + 2], b'\0\0')
        for item, data in zip(items, coded['items']):
            self.assertEqual(read(data, coded), item)

    def test_control_bytes_never_go_in_a_run(self):
        coded = story_tokens.encode(self.items(), self.font.token_codes())
        offsets = 2 * (coded['last'] - coded['first'] + 1)
        runs = coded['table'][offsets:].split(b'\0')[:-1]
        self.assertEqual(len(runs), coded['runs'])
        for run in runs:
            i = 0
            while i < len(run):          # a byte code, or a lead byte and its trail
                self.assertTrue(run[i] >= SHORT_FIRST or 0x81 <= run[i] <= 0x9F)
                i += 1 if run[i] >= SHORT_FIRST else 2
            self.assertEqual(i, len(run))

    def test_text_without_repeats_keeps_its_glyphs(self):
        items = [[0x12, 0x41] + list(self.font.codes([[g]])) for g in range(1, 50)]
        coded = story_tokens.encode(items, self.font.token_codes())
        self.assertEqual((coded['runs'], coded['table']), (0, b''))
        for item, data in zip(items, coded['items']):
            self.assertEqual(read(data, coded), item)

    def test_a_byte_the_renderer_reads_as_a_glyph_stops_the_build(self):
        with self.assertRaises(ValueError):
            self.font.runs_bytes(['ｱ'])        # one shift_jis byte from 0xA1: a one-byte glyph's place


if __name__ == '__main__':
    unittest.main()
