import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
import rom_banks
from rom_banks import CELL_BYTES, FIRST_BANK, MAP_BYTES, PAGE_BYTES, TILE_BYTES, WINDOW

OPS = dict(BG=0, SILHOUETTE=10, UNSILHOUETTE=11, GOTO=18, TEXT=8, END=23, PORT_ON_CHOICE=44,
           PORT_IF_FLAG=63, PORT_IF_WORK=84, PORT_IF_NOT_WORK=85)


def tiles(*counts):
    data = bytearray()
    for i, count in enumerate(counts):
        data += bytes([i + 1]) * (count * TILE_BYTES)
    return bytes(data)


def cells(*rows_of_cells, first=0):
    """A mask in the assets' form: cell first, first + 1, ... with the given eight rows each."""
    return b''.join((first + n).to_bytes(2, 'big') + bytes(rows) for n, rows in enumerate(rows_of_cells))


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

    def test_masks_past_a_gate_are_found_on_both_sides(self):
        # A gate (a later play's flag, or a working flag the runtime carries) takes a way that ends
        # the story, so the code after the gate is only reached by falling through it. Walking one
        # side left the figures of the other without their page (2026-12-10, the working-flag ways).
        for gate in ('PORT_IF_FLAG', 'PORT_IF_WORK', 'PORT_IF_NOT_WORK'):
            program = [OPS['BG'], 1, OPS[gate], 3, OPS['GOTO'], 12,
                       OPS['SILHOUETTE'], 2, OPS['END'], 0, OPS['BG'], 9,
                       OPS['BG'], 3, OPS['SILHOUETTE'], 7, OPS['END'], 0]
            self.assertEqual(rom_banks.drawn_masks(program, OPS), {1: {2}, 3: {7}}, gate)

    def test_backgrounds_sharing_a_mask_share_a_page(self):
        groups = rom_banks.groups(4, {0: {2}, 3: {2, 1}, 1: {0}})
        self.assertEqual(groups, [([0, 3], [1, 2]), ([1], [0]), ([2], [])])

    def test_pages_keep_each_background_with_its_masks(self):
        # 9,000 tiles is 288,000 bytes: two such pictures cannot share a page.
        counts = [9000, 9000, 100]
        mask0, mask1 = cells(*[[0xA0] * 8] * 3), cells(*[[0xB0] * 8] * 2, first=5)
        maps = b''.join(bytes([0x10 + i]) * MAP_BYTES for i in range(3))
        pages, back, sil = rom_banks.pack(counts, offsets(*counts), tiles(*counts), maps,
                                          [3, 2, 4], mask0 + mask1 + bytes(4 * CELL_BYTES), {1: {1}, 2: {0}})
        self.assertEqual(len(pages), 2)
        self.assertTrue(all(len(p) <= PAGE_BYTES for p in pages))
        # First fit: picture 2 and its mask fill the first page after picture 0.
        self.assertEqual([e[0] for e in back], [FIRST_BANK, FIRST_BANK + 1, FIRST_BANK])
        # Each page starts with the kinds of rows of its masks' cells: one kind each here.
        self.assertEqual(bytes(pages[0][:8]), bytes([0xA0]) * 8)
        self.assertEqual(bytes(pages[1][:8]), bytes([0xB0]) * 8)
        self.assertEqual(back[0][1], WINDOW + 8)
        self.assertEqual(back[0][2], WINDOW + 8 + 9000 * TILE_BYTES)
        self.assertEqual(sil[2], None)
        # Every part starts on a long word, also after a mask of an odd number of words.
        self.assertTrue(all(e[1] % 4 == 0 for e in back) and all(e[1] % 4 == 0 for e in sil if e))
        for picture, (bank, address, map_address, _) in enumerate(back):
            page = pages[bank - FIRST_BANK]
            start = address - WINDOW
            self.assertEqual(set(page[start:start + counts[picture] * TILE_BYTES]), {picture + 1})
            self.assertEqual(set(page[map_address - WINDOW:map_address - WINDOW + MAP_BYTES]), {0x10 + picture})
        for mask, first, count in ((0, 0, 3), (1, 5, 2)):
            bank, address = sil[mask]
            self.assertEqual(bank, back[{0: 2, 1: 1}[mask]][0])
            page = pages[bank - FIRST_BANK]
            words = b''.join((first + n).to_bytes(2, 'big') + bytes(2) for n in range(count))   # rows number 0
            self.assertEqual(bytes(page[address - WINDOW:address - WINDOW + 4 * count]), words)

    def test_masks_on_one_page_share_its_table_of_rows(self):
        a, b = [0x0F] * 8, [0xF0] * 8
        pages, back, sil = rom_banks.pack([1, 1], offsets(1, 1), tiles(1, 1), bytes(2 * MAP_BYTES), [2, 1],
                                          cells(a, b) + cells(b, first=4), {0: {0}, 1: {1}})
        self.assertEqual(len(pages), 1)
        self.assertEqual(bytes(pages[0][:16]), bytes(a) + bytes(b))
        start = sil[1][1] - WINDOW
        self.assertEqual(bytes(pages[0][start:start + 4]), (4).to_bytes(2, 'big') + (1).to_bytes(2, 'big'))

    def test_first_fit_counts_only_the_rows_a_page_lacks(self):
        # Picture 0 and its five cells of rows a leave the page exactly room for picture 1 with one
        # cell: when that cell's rows are a too, the table does not grow and both share the page.
        a, b = [0x0F] * 8, [0xF0] * 8
        counts = [16270, 1]
        for rows, shared in ((a, True), (b, False)):
            masks = cells(*[a] * 5) + cells(rows, first=9)
            pages, back, sil = rom_banks.pack(counts, offsets(*counts), tiles(*counts), bytes(2 * MAP_BYTES),
                                              [5, 1], masks, {0: {0}, 1: {1}})
            self.assertEqual(len(pages), 1 if shared else 2)
            if shared:
                self.assertEqual(len(pages[0]), PAGE_BYTES)

    def test_a_full_cell_is_its_number_alone_and_others_number_their_rows(self):
        full, part, empty = [0xFF] * 8, [0xFF] * 7 + [0x7F], [0] * 8
        mask = cells(full, part, full, full, empty, part, first=890)
        self.assertEqual(rom_banks.mask_rows(mask), [bytes(part), bytes(empty)])
        rows_at = {bytes(part): 3, bytes(empty): 0x1234}
        packed = rom_banks.pack_mask(mask, rows_at)
        F = rom_banks.SIL_CELL_FULL
        def word(v): return v.to_bytes(2, 'big')
        self.assertEqual(packed, word(890 | F) + word(891) + word(3) + word(892 | F) + word(893 | F)
                         + word(894) + word(0x1234) + word(895) + word(3))
        self.assertEqual(len(packed), rom_banks.packed_mask_bytes(mask))
        # As main.c silSkip and silRowsOf walk it: the number, then the rows the next word numbers in
        # the page's table, eight set ones for a full cell.
        table = {n: r for r, n in rows_at.items()}
        walked, at = [], 0
        while at < len(packed):
            number = int.from_bytes(packed[at:at + 2], 'big')
            if number & F:
                walked.append((number & ~F, bytes([0xFF] * 8))); at += 2
            else:
                walked.append((number, table[int.from_bytes(packed[at + 2:at + 4], 'big')])); at += 4
        self.assertEqual(walked, [(890 + n, bytes(r)) for n, r in enumerate((full, part, full, full, empty, part))])
        with self.assertRaises(ValueError):
            rom_banks.pack_mask(cells(part, first=F), rows_at)
        with self.assertRaises(ValueError):
            rom_banks.pack_mask(mask[:-1], rows_at)
        # In the page: its table first, and the next part still starts on a long word after 18 bytes.
        pages, back, sil = rom_banks.pack([1, 1], offsets(1, 1), tiles(1, 1), bytes(2 * MAP_BYTES), [6], mask, {0: {0}})
        self.assertEqual(bytes(pages[0][:16]), bytes(part) + bytes(empty))
        start = sil[0][1] - WINDOW
        self.assertEqual(bytes(pages[0][start:start + len(packed)]),
                         rom_banks.pack_mask(mask, {bytes(part): 0, bytes(empty): 1}))
        self.assertEqual(back[1][1], sil[0][1] + rom_banks.aligned(len(packed)))

    def test_parts_after_odd_masks_are_long_aligned(self):
        counts = [1, 1]
        maps = bytes(2 * MAP_BYTES)
        pages, back, sil = rom_banks.pack(counts, offsets(*counts), tiles(*counts), maps, [1], cells([0xFF] * 8),
                                          {0: {0}})
        # Picture 0, its 2-byte mask (a full cell: no rows, so no table), two bytes of padding, then picture 1.
        self.assertEqual(sil[0][1], WINDOW + TILE_BYTES + MAP_BYTES)
        self.assertEqual(back[1][1], WINDOW + TILE_BYTES + MAP_BYTES + 4)
        self.assertEqual(len(pages[0]), 2 * (TILE_BYTES + MAP_BYTES) + 4)

    def test_lenses_keep_picture_colours_but_share_shapes_and_repeated_masks(self):
        colors, end = rom_banks.LENS_COLORS, rom_banks.FIXED_END
        a, b = bytes([17]) * TILE_BYTES, bytes([34]) * TILE_BYTES
        cells = b'\0\0\xff\xff\0\1\0\2\0\1'.ljust(MAP_BYTES, b'\0')
        repeated = b'\0\0\xff\xff\0\2\0\1\0\3'.ljust(MAP_BYTES, b'\0')
        blocks = [bytes([1]) * colors + repeated + b + a + a, bytes([2]) * colors + cells + a + b,
                  bytes([3]) * colors + cells + b + a]
        data = b''.join(blocks)
        listed = [dict(md_id=p, offset=sum(map(len, blocks[:i])), bytes=len(blocks[i]))
                  for i, p in enumerate([1, 0, 1])]
        attached, places, at, shapes = rom_banks.lens_blocks(listed, data)
        self.assertEqual(shapes, cells + a + b + cells + b + a)
        self.assertEqual(at, end - len(shapes))
        self.assertEqual(places, [(1, MAP_BYTES, at), (0, MAP_BYTES, at),
                                  (1, MAP_BYTES + colors, at + len(shapes) // 2)])
        pages, back, sil = rom_banks.pack([1, 1], offsets(1, 1), tiles(1, 1), bytes(2 * MAP_BYTES), [], b'', {},
                                          attached=attached)
        for n, (picture, offset, _) in enumerate(places):
            bank, _, map_address, _ = back[picture]
            start = map_address + offset - WINDOW
            self.assertEqual(pages[bank - FIRST_BANK][start:start + colors], blocks[n][:colors])
        header, source = rom_banks.sources('bank_img.h', back, sil, lenses=places)
        self.assertIn('extern const u8 *const back_lens_data[3];', header)
        self.assertIn(f'0x{back[1][2] + MAP_BYTES + colors:06X}UL', source)
        self.assertIn('extern const u16 *const back_lens_cells[3];', header)
        self.assertEqual(source.count(f'0x{at:06X}UL'), 2)
        # Exactly enough padding above the layers, or one byte too little: go below instead.
        layer = end - 0x8000
        self.assertEqual(rom_banks.lens_blocks(listed, data, (layer, at - layer))[2], at)
        self.assertEqual(rom_banks.lens_blocks(listed, data, (layer, at - layer + 1))[2], layer - len(shapes))

    def test_invalid_lens_block_or_mask_fails_at_build_time(self):
        with self.assertRaises(ValueError):
            rom_banks.lens_blocks([dict(md_id=0, offset=8, bytes=16)], bytes(20))
        for shape in (bytes(MAP_BYTES - 2), bytes(MAP_BYTES + 1), b'\0\2' + bytes(MAP_BYTES - 2 + TILE_BYTES)):
            with self.assertRaises(ValueError):
                rom_banks.lens_shape(shape)

    def test_table_tails_align_skip_and_do_not_open_another_window_page(self):
        pages = [bytearray(PAGE_BYTES - 7), bytearray(PAGE_BYTES - 16)]
        small, large = b'abcd', b'x' * 14
        placed = rom_banks.place_tables(pages, dict(SMALL=small, LEFT=bytes(8), LARGE=large), 4, grow=False)
        self.assertEqual(placed, dict(SMALL=(4, WINDOW + PAGE_BYTES - 4), LARGE=(5, WINDOW + PAGE_BYTES - 16)))
        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0][-7:], bytes(3) + small)
        self.assertEqual(pages[1][-14:], large)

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
        pages, back, sil = rom_banks.pack([1], [0], tile, bytes(tile_map), [1], mask, {0: {0}}, {0: (0, burned)})
        page = pages[0]
        # The picture keeps the burned tile after its map, on a long word; the word right before the mask
        # numbers the cell's tile there (main.c finds it back from the mask's address).
        pool = back[0][3] - WINDOW
        self.assertEqual(pool, 8 + TILE_BYTES + MAP_BYTES)            # after the rows, the picture's tile and map
        self.assertEqual(bytes(page[pool:pool + 32]), burned)
        start = sil[0][1] - WINDOW
        self.assertEqual(bytes(page[start - 2:start + 4]), bytes(2) + mask[:2] + bytes(2))
        self.assertEqual(pool % 4, 0)

    def test_burned_tiles_are_kept_once_for_their_picture(self):
        rows = [0xF0] * 8
        t1, t2, t3 = (bytes([n]) * TILE_BYTES for n in (1, 2, 3))
        masks = cells(rows, rows, first=1) + cells(rows, rows, first=2)
        pages, back, sil = rom_banks.pack([1], [0], tiles(1), bytes(MAP_BYTES), [2, 2], masks, {0: {0, 1}},
                                          {0: (0, t1 + t2), 1: (0, t2 + t3)})
        page, pool = pages[0], back[0][3] - WINDOW
        self.assertEqual(bytes(page[pool:pool + 3 * TILE_BYTES]), t1 + t2 + t3)
        for mask, numbers in ((0, (0, 1)), (1, (1, 2))):
            start = sil[mask][1] - WINDOW
            self.assertEqual(bytes(page[start - 4:start]), b''.join(n.to_bytes(2, 'big') for n in numbers))
        with self.assertRaises(ValueError):                           # a tile for each cell
            rom_banks.pack([1], [0], tiles(1), bytes(MAP_BYTES), [2, 2], masks, {0: {0}}, {0: (0, t1)})
        with self.assertRaises(ValueError):                           # on a picture of the mask's group
            rom_banks.pack([1, 1], [0, 1], tiles(1, 1), bytes(2 * MAP_BYTES), [2, 2], masks, {0: {0}}, {0: (1, t1 + t2)})

    def test_a_page_kept_in_the_fixed_area_is_read_there_and_the_later_pages_close_up(self):
        W, F = rom_banks.WINDOW, FIRST_BANK
        pages = [bytearray(b'a' * 8), bytearray(b'b' * 8), bytearray(b'c' * 8)]
        back = [(F, W, W + 4), (F + 1, W + 4, W + 6), (F + 2, W, W + 2)]
        sil = [None, (F + 1, W)]
        placed = dict(T=(F + 2, W + 4))
        kept_pages, back, sil, placed, kept = rom_banks.keep_fixed(pages, back, sil, placed, F, (1, 0x1F0000))
        self.assertEqual([bytes(p) for p in kept_pages], [b'a' * 8, b'c' * 8])
        self.assertEqual(kept, b'b' * 8)
        self.assertEqual(back, [(F, W, W + 4), (rom_banks.FIXED_PAGE, 0x1F0004, 0x1F0006), (F + 1, W, W + 2)])
        self.assertEqual(sil, [None, (rom_banks.FIXED_PAGE, 0x1F0000)])
        self.assertEqual(placed, dict(T=(F + 1, W + 4)))
        # The kept page's masks number their rows in the table at its start (main.c silRowsOf).
        header, _ = rom_banks.sources('bank_img.h', [e + (e[1],) for e in back], sil, fixed_at=0x1F0000)
        self.assertIn('#define BANK_FIXED_AT 0x1F0000UL', header)
        with self.assertRaises(ValueError):
            rom_banks.keep_fixed(pages, back, sil, placed, F, (3, 0x1F0000))
        with self.assertRaises(ValueError):
            rom_banks.keep_fixed(pages, back, sil, placed, F, (0, rom_banks.FIXED_END - 4))

    def test_build_writes_tables_and_padded_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets, src, out = root / 'assets', root / 'src', root / 'out'
            for path in (assets, src, out):
                path.mkdir()
            (assets / 'manifest.json').write_text(json.dumps(dict(version=5, resources=[
                dict(md_id=1, tiles=2, tile_offset=3, own_tiles=True), dict(md_id=0, tiles=3, tile_offset=0, own_tiles=True)])))
            (assets / 'back_tiles.bin').write_bytes(tiles(3, 2))
            (assets / 'back_maps.bin').write_bytes(bytes(2 * MAP_BYTES))
            (assets / 'silhouettes.json').write_text(json.dumps(dict(version=5, mask_cells=[1, 1])))
            (assets / 'silhouette_masks.bin').write_bytes(bytes(2 * CELL_BYTES))
            report = rom_banks.build(assets / 'manifest.json', assets / 'silhouettes.json',
                                     [OPS['BG'], 1, OPS['SILHOUETTE'], 1], OPS, [], src, out)
            # The table of the one kind of rows, the pictures, then the mask's one cell and its rows' number.
            self.assertEqual(report['pages'], [dict(bank=FIRST_BANK, bytes=8 + 5 * TILE_BYTES + 2 * MAP_BYTES + 4)])
            self.assertEqual(report['mask_rows'], {str(FIRST_BANK): 1})
            self.assertEqual(report['undrawn_masks'], [0])
            self.assertEqual(len((out / 'banks.bin').read_bytes()), PAGE_BYTES)
            source = (src / 'bank_img.c').read_text()
            self.assertIn(f'const u8 back_bank[BACK_IMAGES] = {{{FIRST_BANK},{FIRST_BANK}}};', source)
            self.assertIn('const u16 *const sil_cells[SIL_COUNT] = {0,(const u16 *)0x', source)
            self.assertIn('const u32 *const back_burned[BACK_IMAGES] = {', source)
            self.assertIn('#define BANK_REGISTER 0xA130FF', (src / 'bank_img.h').read_text())
            self.assertIn(f'#define BANK_FIXED_AT 0x{WINDOW:06X}UL', (src / 'bank_img.h').read_text())
            table = bytes(range(16)) * 4
            report = rom_banks.build(assets / 'manifest.json', assets / 'silhouettes.json',
                                     [OPS['BG'], 1], OPS, [], src, out, dict(KANJI_GRID=table))
            at = rom_banks.aligned(5 * TILE_BYTES + 2 * MAP_BYTES)
            self.assertEqual(report['tables'], dict(KANJI_GRID=dict(bank=FIRST_BANK, address=WINDOW + at, bytes=64)))
            self.assertEqual((out / 'banks.bin').read_bytes()[at:at + 64], table)
            self.assertIn(f'#define BANK_KANJI_GRID_DATA 0x{rom_banks.WINDOW + at:06X}UL', (src / 'bank_img.h').read_text())
            full = [bytearray(PAGE_BYTES - 8)]
            self.assertEqual(rom_banks.place_tables(full, dict(T=table)), dict(T=(FIRST_BANK + 1, rom_banks.WINDOW)))
            # Earlier physical pages are still read through the picture window. Keeping the
            # picture page in the fixed area must not move the table that fit in an earlier one.
            earlier = [bytearray(PAGE_BYTES - 64), bytearray(PAGE_BYTES)]
            report = rom_banks.build(assets / 'manifest.json', assets / 'silhouettes.json',
                                     [OPS['BG'], 1], OPS, [], src, out, dict(A=table, B=table),
                                     first_bank=6, earlier_pages=earlier, fixed=(0, 0x180000))
            self.assertEqual(earlier[0][-64:], table)
            self.assertEqual(report['tables']['A'], dict(bank=4, address=WINDOW + PAGE_BYTES - 64, bytes=64))
            self.assertEqual(report['tables']['B'], dict(bank=rom_banks.FIXED_PAGE, address=0x180000 + at, bytes=64))
            self.assertEqual((out / 'banks_fixed.bin').read_bytes()[at:], table)
            (assets / 'manifest.json').write_text(json.dumps(dict(version=4, resources=[])))
            with self.assertRaises(ValueError):
                rom_banks.build(assets / 'manifest.json', assets / 'silhouettes.json', [], OPS, [], src, out)


ALL_OPS = dict(OPS, PORT_IF_FLAG=63, PORT_BLADES=48, PORT_IRIS=57, WAIT=7)


def entry(md_id, tile_count, offset, own=False):
    return dict(md_id=md_id, tiles=tile_count, tile_offset=offset, own_tiles=own)


class CompressedPictureTests(unittest.TestCase):
    def test_only_pictures_the_runtime_just_loads_are_compressed(self):
        ops = ALL_OPS
        program = [ops['BG'], 0, ops['TEXT'], 0,
                   ops['BG'], 1, ops['PORT_BLADES'], 0,                 # the blades read picture 1
                   ops['BG'], 2, ops['SILHOUETTE'], 3,                  # people on picture 2
                   ops['PORT_IF_FLAG'], 1, ops['GOTO'], 24,
                   ops['BG'], 4, ops['PORT_IRIS'], 0,                   # reached past the skipped GOTO
                   ops['BG'], 5, ops['END'], 0,
                   ops['BG'], 6, ops['WAIT'], 1]
        entries = [entry(i, 4, 4 * i) for i in range(8)]
        entries[5]['own_tiles'] = True                                  # a lens, the curtain, an overlay
        drawn = rom_banks.drawn_masks(program, ops)
        # 3 and 7 are never shown by the program (as the bookmark screen's picture): only loaded.
        self.assertEqual(rom_banks.compressed_pictures(program, ops, entries, drawn), {0, 3, 6, 7})

    def test_an_op_nobody_sorted_stops_the_build(self):
        ops = dict(ALL_OPS, PORT_SOMETHING_NEW=99)
        with self.assertRaises(ValueError):
            rom_banks.compressed_pictures([ops['BG'], 0], ops, [entry(0, 1, 0)], {})
        self.assertFalse(set(OPS) - rom_banks.READS_PICTURE - rom_banks.LEAVES_PICTURE)
        self.assertFalse(rom_banks.READS_PICTURE & rom_banks.LEAVES_PICTURE)

    def test_every_op_of_the_compiler_is_sorted(self):
        import compile_port
        self.assertFalse(set(compile_port.OPS) - rom_banks.READS_PICTURE - rom_banks.LEAVES_PICTURE)
        self.assertFalse(rom_banks.READS_PICTURE - set(compile_port.OPS))

    def test_compressed_tiles_unpack_by_block(self):
        rng = __import__('random').Random(3)
        data = bytes(rng.choice((0x00, 0x11, 0x23)) for _ in range(70 * TILE_BYTES))
        packed = rom_banks.compress_tiles(data)
        blocks = -(-70 // rom_banks.CHUNK_TILES)
        starts = [int.from_bytes(packed[2 * k:2 * k + 2], 'big') for k in range(blocks)]
        self.assertEqual(starts[0], 2 * blocks)
        for k, start in enumerate(starts):
            self.assertEqual(start % 2, 0)
            tile = rom_banks.CHUNK_TILES * TILE_BYTES
            self.assertEqual(rom_banks.lz4w.unpack(packed[start:]), data[k * tile:(k + 1) * tile])
        self.assertLess(len(packed), len(data))

    def test_build_compresses_the_loaded_pictures_and_keeps_their_maps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets, src, out = root / 'assets', root / 'src', root / 'out'
            for path in (assets, src, out):
                path.mkdir()
            (assets / 'manifest.json').write_text(json.dumps(dict(version=5, resources=[
                entry(0, 40, 0), entry(1, 2, 40, own=True)])))
            plain = bytes([0x11, 0x22] * 16) * 40
            (assets / 'back_tiles.bin').write_bytes(plain + tiles(2))
            maps = bytes(range(256)) * 7
            (assets / 'back_maps.bin').write_bytes(maps * 2)
            (assets / 'silhouettes.json').write_text(json.dumps(dict(version=5, mask_cells=[1])))
            (assets / 'silhouette_masks.bin').write_bytes(bytes(CELL_BYTES))
            report = rom_banks.build(assets / 'manifest.json', assets / 'silhouettes.json',
                                     [OPS['BG'], 0, OPS['TEXT'], 0, OPS['BG'], 1], OPS, [], src, out)
            self.assertEqual(report['compressed_pictures'], [0])
            packed = rom_banks.compress_tiles(plain)
            self.assertEqual(report['compressed_bytes'], dict(plain=len(plain), compressed=len(packed)))
            source = (src / 'bank_img.c').read_text()
            self.assertIn('const u8 back_tile_chunks[BACK_IMAGES] = {2,0};', source)
            page = (out / 'banks.bin').read_bytes()
            self.assertEqual(page[:len(packed)], packed)
            map_at = rom_banks.aligned(len(packed))
            self.assertEqual(page[map_at:map_at + MAP_BYTES], maps)
            self.assertIn(f'(const u16 *)0x{rom_banks.WINDOW + map_at:06X}UL', source)
            self.assertIn('#define BACK_CHUNK_TILES 32', (src / 'bank_img.h').read_text())


if __name__ == '__main__':
    unittest.main()
