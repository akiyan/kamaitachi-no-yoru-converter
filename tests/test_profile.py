"""Profile screens: source tables read from a synthetic ROM (no game data)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md')]
import build_profile as bp  # noqa: E402


def put_words(rom, address, values):
    offset = bp.file_offset(address)
    for i, value in enumerate(values):
        rom[offset + 2 * i:offset + 2 * i + 2] = value.to_bytes(2, 'little')


class SourceTables(unittest.TestCase):
    def setUp(self):
        self.rom = bytearray(0x300000)
        put_words(self.rom, bp.DEFAULT_NAMES, [0x111, 0xFFFF, 0x222, 0x333, 0xFFFF])
        put_words(self.rom, bp.DIGITS, list(range(0x600, 0x60B)) + [0xFFFF])
        put_words(self.rom, bp.CARD_GLYPHS, [0x700, 0x701, 0x702, 0x703, 0x704, 0xFFFF])
        put_words(self.rom, bp.PLACEHOLDER, [0x6A4])
        hiragana = [0x650 + i if i % 7 else 0 for i in range(90)]
        put_words(self.rom, bp.HIRAGANA, hiragana)
        put_words(self.rom, bp.KATAKANA, [0x6B0 + i % 40 for i in range(90)])
        rows = (bp.KANJI_END - bp.KANJI) // 2 // bp.ROW
        kanji = []
        for row in range(rows):
            # A reading starts every fourth row with a hiragana from the table.
            kanji += ([hiragana[1]] if row % 4 == 0 else [0x10 + row]) + [0x20 + row] * 9
        put_words(self.rom, bp.KANJI, kanji)

    def test_names_and_card_glyphs(self):
        self.assertEqual(bp.names(self.rom), [[0x111], [0x222, 0x333]])
        glyphs = bp.card_glyphs(self.rom)
        self.assertEqual(glyphs['digits'][10], 0x60A)
        self.assertEqual((glyphs['to'], glyphs['times'], glyphs['ordinal'], glyphs['chapter']),
                         (0x700, 0x701, 0x702, 0x703))

    def test_name_table(self):
        table = bp.table(self.rom)
        self.assertEqual(len(table['hiragana']), 90)
        self.assertEqual(table['placeholder'], 0x6A4)
        self.assertEqual(table['kanji_readings'][:3], [0, 4, 8])
        self.assertEqual(len(table['kanji']) % bp.ROW, 0)

    def test_table_rejects_non_glyphs_and_long_names(self):
        put_words(self.rom, bp.KATAKANA, [0x8000])
        with self.assertRaises(ValueError):
            bp.table(self.rom)
        put_words(self.rom, bp.DEFAULT_NAMES, [1, 2, 3, 4, 5, 6, 7, 0xFFFF, 1, 0xFFFF])
        with self.assertRaises(ValueError):
            bp.names(self.rom)

    def test_strips_follow_each_other(self):
        for address, tiles, _, _ in bp.STRIPS.values():
            offset = bp.file_offset(address)
            self.rom[offset:offset + 32 * tiles] = b'\x01' * (32 * tiles)
        strips = bp.strips(self.rom)
        self.assertEqual(strips['welcome']['tiles'], 29)
        self.assertIsNone(strips['guest_suffix']['column'])
        # The strips and the cursor fill one area of bank $04 without gaps.
        spans = sorted((a, a + 32 * n) for a, n, _, _ in bp.STRIPS.values())
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])))

    def test_bookmark_colors_stay_warm_or_green(self):
        for color in (0x0044, 0x0886, 0x214C, 0x4A96):        # sepia ramp
            word = bp.md_bookmark(color)
            r, g, b = word >> 1 & 7, word >> 5 & 7, word >> 9 & 7
            self.assertTrue(r >= g >= b, hex(word))
        word = bp.md_bookmark(0x00C0)                          # ribbon green
        self.assertEqual(word >> 1 & 7, 0)
        self.assertGreater(word >> 5 & 7, 0)
        self.assertEqual(bp.md_bookmark(0), 0)


if __name__ == '__main__':
    unittest.main()
