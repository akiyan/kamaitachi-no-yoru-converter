import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
import rom_banks
from rom_banks import CELL_BYTES, FIRST_BANK, MAP_BYTES, PAGE_BYTES, TILE_BYTES, WINDOW

OPS = dict(BG=0, SILHOUETTE=10, UNSILHOUETTE=11, GOTO=18, TEXT=8, END=23, PORT_ON_CHOICE=44)


def tiles(*counts):
    data = bytearray()
    for i, count in enumerate(counts):
        data += bytes([i + 1]) * (count * TILE_BYTES)
    return bytes(data)


def offsets(*counts):
    result = [0]
    for count in counts[:-1]:
        result.append(result[-1] + count)
    return result


class MapperPageTests(unittest.TestCase):
    def test_people_swapped_around_short_waits_are_burned_in_rom(self):
        ops = dict(OPS, WAIT=7)
        program = [ops['SILHOUETTE'], 1 | 0x4000, ops['SILHOUETTE'], 2 | 0x8000, ops['WAIT'], 10,
                   ops['UNSILHOUETTE'], 1, ops['WAIT'], 18, ops['SILHOUETTE'], 3,
                   ops['WAIT'], 90, ops['SILHOUETTE'], 4]
        self.assertEqual(rom_banks.swapped_masks(program, ops), {1, 2, 3})

    def test_masks_follow_the_latest_background_and_resumes(self):
        program = [OPS['BG'], 2, OPS['SILHOUETTE'], 0x8000 | 4, OPS['TEXT'], 0,
                   OPS['BG'], 0, OPS['UNSILHOUETTE'], 1, OPS['SILHOUETTE'], 0x4000 | 3]
        drawn = rom_banks.drawn_masks(program, OPS, [(1, [5, 6]), (2, [])])
        self.assertEqual(drawn, {2: {4}, 0: {1, 3}, 1: {5, 6}})

    def test_masks_follow_branches_and_jumps(self):
        # Picture 1, then a choice: option 1 jumps to a branch on picture 3 that returns into the
        # route, so the route's mask 2 is drawn on both pictures. Code after END is not run.
        program = [OPS['BG'], 1, OPS['PORT_ON_CHOICE'], 1, OPS['GOTO'], 12,
                   OPS['SILHOUETTE'], 2, OPS['END'], 0, OPS['BG'], 9,
                   OPS['BG'], 3, OPS['SILHOUETTE'], 7, OPS['GOTO'], 6]
        self.assertEqual(rom_banks.drawn_masks(program, OPS), {1: {2}, 3: {2, 7}})

    def test_backgrounds_sharing_a_mask_share_a_page(self):
        groups = rom_banks.groups(4, {0: {2}, 3: {2, 1}, 1: {0}})
        self.assertEqual(groups, [([0, 3], [1, 2]), ([1], [0]), ([2], [])])

    def test_pages_keep_each_background_with_its_masks(self):
        # 9,000 tiles is 288,000 bytes: two such pictures cannot share a page.
        counts = [9000, 9000, 100]
        masks = bytes([0xA0]) * (3 * CELL_BYTES) + bytes([0xB0]) * (2 * CELL_BYTES)
        maps = b''.join(bytes([0x10 + i]) * MAP_BYTES for i in range(3))
        pages, back, sil = rom_banks.pack(counts, offsets(*counts), tiles(*counts), maps,
                                          [3, 2, 4], masks + bytes(4 * CELL_BYTES), {1: {1}, 2: {0}})
        self.assertEqual(len(pages), 2)
        self.assertTrue(all(len(p) <= PAGE_BYTES for p in pages))
        # First fit: picture 2 and its mask fill the first page after picture 0.
        self.assertEqual([b for b, _, _ in back], [FIRST_BANK, FIRST_BANK + 1, FIRST_BANK])
        self.assertEqual(back[0][1], WINDOW)
        self.assertEqual(back[0][2], WINDOW + 9000 * TILE_BYTES)
        self.assertEqual(sil[2], None)
        # Every part starts on a long word, also after an 18-byte mask cell.
        self.assertTrue(all(a % 4 == 0 for _, a, _ in back) and all(e[1] % 4 == 0 for e in sil if e))
        for picture, (bank, address, map_address) in enumerate(back):
            page = pages[bank - FIRST_BANK]
            start = address - WINDOW
            self.assertEqual(set(page[start:start + counts[picture] * TILE_BYTES]), {picture + 1})
            self.assertEqual(set(page[map_address - WINDOW:map_address - WINDOW + MAP_BYTES]), {0x10 + picture})
        for mask, value, cells in ((0, 0xA0, 3), (1, 0xB0, 2)):
            bank, address = sil[mask]
            self.assertEqual(bank, back[{0: 2, 1: 1}[mask]][0])
            page = pages[bank - FIRST_BANK]
            self.assertEqual(set(page[address - WINDOW:address - WINDOW + cells * CELL_BYTES]), {value})

    def test_parts_after_odd_masks_are_long_aligned(self):
        counts = [1, 1]
        maps = bytes(2 * MAP_BYTES)
        pages, back, sil = rom_banks.pack(counts, offsets(*counts), tiles(*counts), maps, [1], bytes(CELL_BYTES),
                                          {0: {0}})
        # Picture 0, its 18-byte mask, two bytes of padding, then picture 1.
        self.assertEqual(sil[0][1], WINDOW + TILE_BYTES + MAP_BYTES)
        self.assertEqual(back[1][1], WINDOW + TILE_BYTES + MAP_BYTES + CELL_BYTES + 2)
        self.assertEqual(len(pages[0]), 2 * (TILE_BYTES + MAP_BYTES) + CELL_BYTES + 2)

    def test_lenses_follow_the_map_of_their_picture(self):
        data = bytes([1]) * 8 + bytes([2]) * 4 + bytes([3]) * 4
        listed = [dict(md_id=1, offset=0, bytes=8), dict(md_id=0, offset=8, bytes=4), dict(md_id=1, offset=12, bytes=4)]
        attached, places = rom_banks.lens_blocks(listed, data)
        self.assertEqual(places, [(1, MAP_BYTES), (0, MAP_BYTES), (1, MAP_BYTES + 8)])
        pages, back, sil = rom_banks.pack([1, 1], offsets(1, 1), tiles(1, 1), bytes(2 * MAP_BYTES), [], b'', {},
                                          attached=attached)
        for n, (picture, offset) in enumerate(places):
            bank, _, map_address = back[picture]
            start = map_address + offset - WINDOW
            self.assertEqual(pages[bank - FIRST_BANK][start:start + 4], bytes([n + 1]) * 4)
        header, source = rom_banks.sources('bank_img.h', back, sil, lenses=places)
        self.assertIn('extern const u8 *const back_lens_data[3];', header)
        self.assertIn(f'0x{back[1][2] + MAP_BYTES + 8:06X}UL', source)
        with self.assertRaises(ValueError):
            rom_banks.lens_blocks([dict(md_id=0, offset=8, bytes=16)], data)

    def test_oversized_group_and_mismatched_assets_fail(self):
        with self.assertRaises(ValueError):
            rom_banks.pack([20000], [0], tiles(20000), bytes(MAP_BYTES), [], b'', {})
        with self.assertRaises(ValueError):
            rom_banks.pack([1], [0], tiles(1), bytes(MAP_BYTES - 2), [], b'', {})
        with self.assertRaises(ValueError):
            rom_banks.pack([1], [0], tiles(1), bytes(MAP_BYTES), [2], bytes(CELL_BYTES), {})
        with self.assertRaises(ValueError):
            rom_banks.pack([1], [0], tiles(1), bytes(MAP_BYTES), [1], bytes(CELL_BYTES), {0: {3}})

    def test_burned_tiles_follow_their_mask_and_match_the_runtime_burn(self):
        # One cell (cell 1) of a picture whose map points cell 1 at tile 0, palette row 1.
        tile = bytes(range(32))
        tile_map = bytearray(rom_banks.MAP_BYTES)
        tile_map[2:4] = (1 << 13).to_bytes(2, 'big')
        palette = [[0] * 16, [i * 0x222 for i in range(8)] * 2, [0] * 16, [0] * 16]
        mask = (1).to_bytes(2, 'big') + bytes([0xC0, 0x80, 0x40, 0, 0, 0, 0, 0])
        burned = rom_banks.burn_tiles(tile, tile_map, palette, 3, mask)
        self.assertEqual(len(burned), 32)
        # Grey i less (7, 7, 1), to black or an ink (13-15: greys 5-7 here): grey 2 (87) gives
        # (30, 30, 79), black; grey 7 gives (198, 198, 247), grey 6 (ink 14).
        nibble = rom_banks.burn_nibbles(palette[1], 1, rom_banks.SIL_COLOR_BASE)
        self.assertEqual((nibble[0], nibble[2], nibble[7]), (0, 0, 14))
        def burn(v): return nibble[v >> 4] << 4 | nibble[v & 15]
        # Row 0: both pixels of byte 0; row 1: the left pixel of byte 4; row 2: the right of byte 8.
        self.assertEqual(burned[0], burn(tile[0]))
        self.assertEqual(burned[1:4], tile[1:4])
        self.assertEqual(burned[4], burn(tile[4]) & 0xF0 | tile[4] & 15)
        self.assertEqual(burned[8], tile[8] & 0xF0 | burn(tile[8]) & 15)
        self.assertEqual(burned[12:], tile[12:])
        self.assertEqual(burned[5:8] + burned[9:12], tile[5:8] + tile[9:12])
        # The stock's colour (31, 0, 31) keeps only green: grey 7 -> (0, 255, 0), nearer black than a grey ink.
        self.assertEqual(rom_banks.burn_nibbles(palette[1], 1, 31775)[7], 0)
        pages, back, sil = rom_banks.pack([1], [0], tile, bytes(tile_map), [1], mask, {0: {0}}, {0: burned})
        page = pages[0]
        start = sil[0][1] - rom_banks.WINDOW
        stored = page[start + rom_banks.aligned(len(mask)):start + rom_banks.aligned(len(mask)) + 32]
        self.assertEqual(bytes(stored), burned)

    def test_build_writes_tables_and_padded_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets, src, out = root / 'assets', root / 'src', root / 'out'
            for path in (assets, src, out):
                path.mkdir()
            (assets / 'manifest.json').write_text(json.dumps(dict(version=4, resources=[
                dict(md_id=1, tiles=2, tile_offset=3), dict(md_id=0, tiles=3, tile_offset=0)])))
            (assets / 'back_tiles.bin').write_bytes(tiles(3, 2))
            (assets / 'back_maps.bin').write_bytes(bytes(2 * MAP_BYTES))
            (assets / 'silhouettes.json').write_text(json.dumps(dict(version=5, mask_cells=[1, 1])))
            (assets / 'silhouette_masks.bin').write_bytes(bytes(2 * CELL_BYTES))
            report = rom_banks.build(assets / 'manifest.json', assets / 'silhouettes.json',
                                     [OPS['BG'], 1, OPS['SILHOUETTE'], 1], OPS, [], src, out)
            self.assertEqual(report['pages'], [dict(bank=FIRST_BANK, bytes=5 * TILE_BYTES + 2 * MAP_BYTES + CELL_BYTES)])
            self.assertEqual(report['undrawn_masks'], [0])
            self.assertEqual(len((out / 'banks.bin').read_bytes()), PAGE_BYTES)
            source = (src / 'bank_img.c').read_text()
            self.assertIn(f'const u8 back_bank[BACK_IMAGES] = {{{FIRST_BANK},{FIRST_BANK}}};', source)
            self.assertIn('const SilCell *const sil_cells[SIL_COUNT] = {0,(const SilCell *)0x', source)
            self.assertIn('#define BANK_REGISTER 0xA130FF', (src / 'bank_img.h').read_text())
            table = bytes(range(16)) * 4
            report = rom_banks.build(assets / 'manifest.json', assets / 'silhouettes.json',
                                     [OPS['BG'], 1], OPS, [], src, out, dict(KANJI_GRID=table))
            at = rom_banks.aligned(5 * TILE_BYTES + 2 * MAP_BYTES)
            self.assertEqual(report['tables'], dict(KANJI_GRID=dict(bank=FIRST_BANK, bytes=64)))
            self.assertEqual((out / 'banks.bin').read_bytes()[at:at + 64], table)
            self.assertIn(f'#define BANK_KANJI_GRID_DATA 0x{rom_banks.WINDOW + at:06X}UL', (src / 'bank_img.h').read_text())
            full = [bytearray(PAGE_BYTES - 8)]
            self.assertEqual(rom_banks.place_tables(full, dict(T=table)), dict(T=(FIRST_BANK + 1, rom_banks.WINDOW)))
            (assets / 'manifest.json').write_text(json.dumps(dict(version=3, resources=[])))
            with self.assertRaises(ValueError):
                rom_banks.build(assets / 'manifest.json', assets / 'silhouettes.json', [], OPS, [], src, out)


if __name__ == '__main__':
    unittest.main()
