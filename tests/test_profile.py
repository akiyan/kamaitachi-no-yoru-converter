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

    def test_culprit_check_tables(self):
        for address, code in bp.CULPRIT_CODE.items():
            offset = bp.file_offset(address)
            self.rom[offset:offset + 3] = bytes.fromhex(code)
        put_words(self.rom, bp.CULPRIT_DROP, [0x6A4, 0xFFFF])
        put_words(self.rom, bp.CULPRIT_SUFFIXES, [0x10, 0x11, 0xFFFF, 0x12, 0xFFFF, 0xFFFF])
        put_words(self.rom, bp.CULPRIT_NAMES, [0x39, 0x20, 0xFFFF, 0x21, 0x22, 0xFFFF, 0x39, 0x23, 0xFFFF, 0xFFFF])
        put_words(self.rom, bp.CULPRIT_RESULTS, [0x9000, 0x9010, 0x9020])
        for index, pointer in enumerate((0x019000, 0x019010, 0x019020)):
            offset = bp.file_offset(pointer)
            self.rom[offset:offset + 3] = bytes([4, index, 9])
        check = bp.culprit(self.rom)
        self.assertEqual(check['drop'], [0x6A4])
        self.assertEqual(check['suffixes'], [[0x10, 0x11], [0x12]])
        self.assertEqual(check['people'], [[[0x20], [0x21, 0x22]], [[0x23]]])
        self.assertEqual(check['results'], [[4, 0, 9], [4, 1, 9], [4, 2, 9]])
        offset = bp.file_offset(0x04977A)
        self.rom[offset] = 0xEA
        with self.assertRaises(ValueError):
            bp.culprit(self.rom)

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

    def test_tone_colors_keep_the_tables_hue(self):
        def levels(word):
            return word >> 1 & 7, word >> 5 & 7, word >> 9 & 7
        # A sepia ramp: red a step over green, blue about 0.77 of red (synthetic, the shape of $5F:E9DC).
        for n in range(1, 32):
            r, g, b = levels(bp.tone_word((n * 77 // 100) << 10 | (n - 1) << 5 | n))
            self.assertEqual(r, g, n)
            self.assertGreaterEqual(g, b, n)
        self.assertEqual(levels(bp.tone_word(10 << 10 | 12 << 5 | 13)), (3, 3, 2))   # not the pink (3, 2, 2)
        self.assertEqual(levels(bp.tone_word(8 << 10 | 10 << 5 | 11)), (2, 2, 1))    # warm, not a grey
        self.assertEqual(bp.tone_word(0), 0)
        r, g, b = levels(bp.tone_word(4 << 10 | 4 << 5 | 24))                        # components apart: free
        self.assertGreater(r, g)


if __name__ == '__main__':
    unittest.main()
