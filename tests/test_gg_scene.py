import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_picture  # noqa: E402
import gg_scene  # noqa: E402
import gg_video as video  # noqa: E402
import route_text  # noqa: E402


def control(token, *values, cursor='$06:8146'):
    return dict(event=dict(op='control', token=token, source_ready_cursor=dict(lorom=cursor),
                           arguments=[dict(type='value', value=v) for v in values]))


class TokenTests(unittest.TestCase):
    def test_background_tokens(self):
        route = dict(events=[control(0x1029, 110, 1, cursor='$05:FE80'), control(0x1028, 122),
                             control(0x1027, 122, 74), control(0x102A, 100),
                             control(0x1024), control(0x1027, 122, 9), control(0x1025)])
        self.assertEqual(route_text.tokens(route, {}), [
            ('bg', 1, 111, False, '$05:FE80'), ('bg_out', 122, True, '$06:8146'), ('bg', 74, 122, True, '$06:8146'),
            ('bg_out', 100, False, '$06:8146'), ('clear',)])

    def test_input_delays(self):
        import gg_text
        tokens = [('bg', 1, 122, True, '$06:0001'), ('wait',), ('bg_out', 122, True, '$06:0002'),
                  ('bg', 1, 122, True, '$06:0001'), ('bg_out', 122, True)]
        measured = {'$06:0001': 30, '$06:0001#2': 300, '$06:0002': 7}
        self.assertEqual(gg_text.input_delays(tokens, measured), {0: 30, 2: 7, 3: 300})
        scene = [dict(steps=[(0, 0)], load=14, maximum=20), dict(maximum=19)]
        data = gg_text.program([('bg', 1, 122, True, '$06:8146'), ('bg_out', 100, False, '$06:A9FC')], None, scene)
        delays = gg_text.input_delays([('bg', 1, 122, True, '$06:8146'), ('bg_out', 100, False, '$06:A9FC')])
        expected = []
        if 0 in delays:
            expected += [gg_text.INPUT_DELAY, delays[0] >> 8, delays[0] & 0xFF]
        expected += [gg_text.PICTURE, 0, 0, 14, 122, 20 | 0x80]
        if 1 in delays:
            expected += [gg_text.INPUT_DELAY, delays[1] >> 8, delays[1] & 0xFF]
        self.assertEqual(list(data), expected + [gg_text.FADE_OUT, 100, 19, gg_text.END])


class SceneTests(unittest.TestCase):
    def fake_source(self, directory, palettes):
        """A source directory and ROM with one palette record per background {number: [BGR15 colors]}."""
        rom = bytearray(0x10000)
        resources, offset = [], 0x100
        for number, colors in palettes.items():
            rom[offset] = 0x80
            for k, c in enumerate(colors):
                rom[offset + 1 + 2 * k:offset + 3 + 2 * k] = c.to_bytes(2, 'little')
            resources.append(dict(gfx_id=number, palette_pointer=dict(file_offset=f'${offset:06X}'),
                                  palette=dict(color_count=len(colors)), variants=[]))
            offset += 0x100
        path = directory / 'out/backgrounds'
        path.mkdir(parents=True)
        (path / 'background_manifest_rom_v000.json').write_text(json.dumps(dict(resources=resources)))
        return bytes(rom)

    def test_commands(self):
        with tempfile.TemporaryDirectory() as name:
            source = Path(name)
            rom = self.fake_source(source, {1: [19 << 5, 3], 74: [31, 2 << 10]})
            (source / 'out/silhouettes').mkdir(parents=True)
            (source / 'out/silhouettes/silhouette_manifest_oam_v000.json').write_text(json.dumps(dict(sets=[])))
            tokens = [('bg', 1, 111, False, '$05:FE80'), ('glyph', 5), ('bg_out', 122, True),
                      ('bg', 74, 122, True, '$0A:B63E'), ('bg_out', 100, False), ('bg', 1, 122, True, '$06:0000')]
            states, commands, snowy = gg_scene.plan(tokens, source, rom)
        timing = json.loads((ROOT / 'data/config/background-transition-timing.json').read_text())
        self.assertEqual((states, snowy), ([(1, (), None), (74, (), None)], set()))
        self.assertEqual(commands, [
            dict(steps=[(0, 0)], maximum=19, load=timing['backgrounds']['1']),
            dict(maximum=18),
            dict(steps=[(1, 0)], maximum=31, load=timing['commands']['$0A:B63E']),
            dict(maximum=30),
            dict(steps=[(0, 0)], maximum=19, load=timing['backgrounds']['1'])])

    def test_figures(self):
        animations = {5: [(0, 2)], 6: [(10, 6), (11, 8)], 7: [(20, 2)], 8: [(30, 2)]}
        blocks = {5: 2, 6: 1, 7: 2, 8: 1}
        tokens = [('bg', 1), ('figure', 5, True), ('figure', 6, True), ('figure', 5, True),
                  ('figure', 7, True),                  # no free run of 2 blocks left: ignored
                  ('figure', 5, False), ('bg_out',), ('figure', 8, True), ('bg', 2), ('figure', 8, False)]
        states, steps, snowy = gg_scene.scenes(tokens, animations, blocks)
        self.assertEqual([s[:2] for s in states], [(1, ()), (1, ((5, 0),)), (1, ((5, 0), (6, 10))),
                                                   (1, ((5, 0), (6, 11))), (1, ((6, 11),)), (2, ((8, 30),)), (2, ())])
        self.assertEqual(steps, [[(0, 0)], [(1, 0)], [(2, 6), (3, 8)], [], [], [(4, 0)],
                                 [],                    # loaded while black: shows with the next background
                                 [(5, 0)], [(6, 0)]])

    def test_shutter_frees_every_figure(self):
        # The corridor's figure takes all 4 blocks; after the shutter ($07) the screen is black and the next
        # load frees it, so the next figure shows with the next background. A fade-out alone frees nothing
        # here (blocks free at 'bg_out' as before), and without the effect the load finds no blocks.
        animations, blocks = {267: [(0, 2)], 528: [(660, 2)]}, {267: 4, 528: 1}
        tokens = [('bg', 3), ('figure', 267, True), ('effect', 0x07), ('figure', 528, True), ('bg', 10)]
        states, steps, _ = gg_scene.scenes(tokens, animations, blocks)
        self.assertEqual(states[steps[-1][0][0]][:2], (10, ((528, 660),)))
        tokens = [('bg', 3), ('figure', 267, True), ('figure', 528, True), ('bg', 10)]
        states, steps, _ = gg_scene.scenes(tokens, animations, blocks)
        self.assertEqual(steps[2], [])
        self.assertEqual(states[steps[-1][0][0]][:2], (10, ()))

    def test_curtains_and_snow(self):
        tokens = [('effect', 8), ('bg', 2), ('bg_out',), ('effect', 0), ('bg', 45), ('effect', 0x30), ('effect', 0),
                  ('bg', 45), ('effect', 0x30)]
        states, steps, snowy = gg_scene.scenes(tokens, {}, {})
        self.assertEqual(snowy, {2})
        self.assertEqual(states[2:11], [(45, (), (left, right)) for left in gg_scene.CURTAIN_LEFT
                                        for right in gg_scene.CURTAIN_RIGHT])
        self.assertEqual(steps, [[], [(0, 0)], [], [(1, 0)], [(2, 0)], [], [(1, 0)], [(2, 0)]])

    def test_lens(self):
        # $0B while black: the next picture and its figures are states in the lens until $00; $37 is variant 1.
        tokens = [('effect', 0x0B), ('bg', 3), ('figure', 5, True), ('bg_out',), ('effect', 0),
                  ('bg', 3), ('bg_out',), ('effect', 0x37), ('bg', 4)]
        states, steps, snowy = gg_scene.scenes(tokens, {5: [(0, 2)]}, {5: 1})
        lens = (gg_scene.LENS, 0)
        self.assertEqual([s[:2] for s in states], [(3, (lens,)), (3, ((5, 0), lens)), (3, ()),
                                                   (4, ((gg_scene.LENS, 1),))])
        self.assertEqual([gg_scene.lensed(s) for s in states], [True, True, False, True])

    def test_lens_keeps_to_the_palette_with_black(self):
        bright = np.full((video.HEIGHT, video.WIDTH, 3), 200.0)
        rimmed = bright.copy()
        rimmed[:, :8] = 0                       # the lens's black at the left
        rimmed[:, 8:16] = 40                    # its rim: darker than any color of the picture
        cram, levels, shown = gg_scene.fit([bright], 31, more=[rimmed], dark=[1])
        slots, palette = shown[1]
        screen = gg_picture.render([cram[:16], cram[16:]], slots, palette)
        self.assertFalse(screen[:, :16].any())          # black, and the rim's 40 nearer black than 200
        self.assertTrue((slots[:, 16:] == shown[0][0][:, 16:]).all())       # the rest as the picture

    def test_stretch_lines_for_both_palettes(self):
        # A cell of palette 1 next to one of palette 0: each version keeps its palette's cells and gives the
        # other's pixels the nearest of its own colors (or black).
        slots = np.zeros((video.HEIGHT, video.WIDTH), dtype=np.int64)
        slots[:, 8:16] = 2
        palette = np.zeros((18, 20), dtype=np.int64)
        palette[:, 1] = 1
        white, red = int(video.color_word((15, 15, 15))), int(video.color_word((15, 0, 0)))
        cram = [0, white] + [0] * 14 + [0, 0, red] + [0] * 13
        data = gg_scene.stretch_data(slots, palette, cram)
        self.assertEqual(len(data), 2 * 0x4000)
        self.assertEqual(data[0x4000:0x4000 + 80], gg_scene.stretch_data(slots)[:80])     # palette 1's: its own
        self.assertEqual(data[4:8], bytes(4))       # palette 0's: the red cell as its nearest (0, black)

    def test_wave(self):
        # A sine of 32767 at index 32 (the source's): the largest amplitude's shifts reach WAVE_MAX, floor as the source.
        rom = bytearray(0x300000)
        at = (gg_scene.WAVE_SINE >> 16) * 0x8000 + (gg_scene.WAVE_SINE & 0x7FFF)
        for i in range(128):
            rom[at + 2 * i:at + 2 * i + 2] = int(round(32767 * np.sin(2 * np.pi * i / 128))).to_bytes(2, 'little', signed=True)
        data = gg_scene.wave_data(bytes(rom))
        tables = len(gg_scene.WAVE_AMPLITUDES)
        self.assertEqual(len(data), tables * 256 + video.HEIGHT)
        last = [v - 256 if v > 127 else v for v in data[(tables - 1) * 256:tables * 256]]
        self.assertEqual(last[:128], last[128:])                     # twice: the frame + phase needs no mask
        self.assertEqual((min(last), max(last)), (-(gg_scene.WAVE_MAX - 1), gg_scene.WAVE_MAX))     # negated
        self.assertEqual(list(data[tables * 256:tables * 256 + 3]), [0, 6, 12])    # lines 0, 1, 2: rows 0, 2, 4

    def test_shutter(self):
        # Above s as it is; below it black but line s + 1 + k(k + 1)/2, which shows row s + 1 + k.
        rows = gg_scene.shutter_rows(100)
        black = gg_scene.SOURCE_LINES
        self.assertEqual(rows[:100], list(range(100)))
        self.assertEqual(rows[100:108], [black, black, 102, black, 103, black, black, 104])
        # While s is negative the source's ADC adds the carry: line 12 shows row 1 for s = -5.
        rows = gg_scene.shutter_rows(-5)
        self.assertEqual([(line, row) for line, row in enumerate(rows) if row < black][:3], [(12, 1), (18, 2), (25, 3)])
        self.assertTrue(all(row == black for row in gg_scene.shutter_rows(gg_scene.SHUTTER_LAST)))
        lines = gg_scene.shutter_lines(223)
        self.assertEqual(lines[:-1], list(range(video.HEIGHT - 1)))

    def test_collapse(self):
        # The source's head (row 91) as measured on MesenCE: lines 118, 146, 174, 199, 222 at frames 20-100.
        heads = [next(y for y, row in enumerate(gg_scene.collapse_rows(n)) if 91 <= row < 224) for n in (20, 40, 60, 80, 100)]
        self.assertEqual(heads, [119, 147, 175, 199, 223])
        rows = gg_scene.collapse_rows(20)
        self.assertEqual((rows[39] >= 224, rows[40]), (True, 0))      # above the band: none; its first line row 0
        self.assertFalse(any(row < 224 for row in gg_scene.collapse_rows(gg_scene.COLLAPSE_FRAMES)))
        # The squash's states, then the picture without the figure (the end glyph's way).
        tokens = [('bg', 3), ('figure', 5, True), ('effect', 0x4C), ('effect', 0x4E)]
        states, steps, snowy = gg_scene.scenes(tokens, {5: [(0, 2)]}, {5: 1})
        last = steps[-1]
        self.assertEqual(len(last), len(gg_scene.COLLAPSE_STEPS) + 1)
        self.assertEqual(states[last[0][0]][1], ((5, 0), (gg_scene.COLLAPSE, gg_scene.COLLAPSE_STAY)))
        self.assertEqual(states[last[-1][0]][:2], (3, ()))

    def test_dissolve(self):
        # $51 removes the glyph but leaves the picture and its figure. With no glyph, only the runtime
        # ink changes.
        tokens = [('bg', 3), ('figure', 5, True), ('effect', 0x4B), ('effect', 0x51), ('effect', 0x51)]
        states, steps, _ = gg_scene.scenes(tokens, {5: [(0, 2)]}, {5: 1})
        self.assertEqual(steps[-1], [])
        self.assertEqual(steps[-2][-1][0], steps[1][0][0])
        self.assertEqual(sum(stay for _, stay in steps[-2]), 256)  # source: 32 rewrites, 8 frames apart
        self.assertEqual(len(steps[-2]), gg_scene.DISSOLVE_STEPS)
        self.assertEqual(gg_scene.dissolve_masks()[0], [255, 245, 255, 251, 255, 255, 110, 159])
        # Even a picture loaded by PICTURE needs a direct map if the last SHOW restores it.
        way = route_text.Way([('bg', 3), ('effect', 0x4B), ('effect', 0x51)])
        plain, sequence, _ = gg_scene.scenes(way.tokens, {}, {})
        commands = [dict(steps=sequence[0], load=1), dict(steps=sequence[1]), dict(steps=sequence[2])]
        self.assertEqual(gg_scene.direct_states([way], [commands]), set(range(len(plain))))
        # All dots set in the synthetic glyph. At each step the very same rows get masked as for
        # the engine's text, and each dot goes exactly once.
        rom = bytes(gg_scene.END_GLYPH_DATA) + bytes([255]) * 256
        rows = np.full(8, 255, np.uint8)
        for i, (mask, (state, _)) in enumerate(zip(gg_scene.dissolve_masks(), steps[-2], strict=True)):
            rows &= np.array(mask, np.uint8)
            self.assertEqual(np.unpackbits(rows).sum(), 64 - 8 * (i + 1))
            if rows.any():
                marks = dict(states[state][1])
                dots = gg_scene.end_glyph(rom, marks[gg_scene.END_GLYPH])
                np.testing.assert_array_equal(dots, np.tile(np.unpackbits(rows).reshape(8, 8), (4, 4)))

    def test_white_end_mark_on_a_uniform_background(self):
        rom = bytes(gg_scene.END_GLYPH_DATA) + bytes([255]) * 256
        base = np.full((video.HEIGHT, video.WIDTH), 3)
        full = len(gg_scene.END_GLYPH_STEPS) - 1
        counts = []
        for step in range(full, full + gg_scene.DISSOLVE_STEPS + 1):
            slots = gg_scene.ending_slots(base, rom, step)
            self.assertTrue(np.isin(slots, [3, gg_scene.SLOT_TEXT]).all())
            counts.append(np.count_nonzero(slots == gg_scene.SLOT_TEXT))
        self.assertGreater(counts[0], 350)
        self.assertEqual(counts[-1], 0)
        self.assertTrue(all(a > b for a, b in zip(counts, counts[1:])))

    def test_records_and_tiles(self):
        slots = np.zeros((video.HEIGHT, video.WIDTH), dtype=np.int64)
        slots[:8, 8:16] = 3                     # cell (0, 1): a tile of color 3
        palette = np.zeros((18, 20), dtype=np.int64)
        palette[0, 1] = 1
        cram = list(range(32))
        levels = np.full((32, 3), 7)
        fitted = [(cram, levels, slots, palette)]
        records, tiles, count = gg_scene.pack(fitted)
        self.assertEqual(count, 3)                              # the blank tile, the shadow's and color 3
        self.assertEqual(tiles[32:64], bytes([0, 0xFF, 0xFF, 0xFF] * 8))     # slot 14 in every pixel
        self.assertEqual(tiles[64:96], bytes([0xFF, 0xFF, 0, 0] * 8))
        (colors, shared, cells), = records
        self.assertEqual(int.from_bytes(colors[2:4], 'little'), 1)
        self.assertEqual(colors[64:67], bytes([7, 7, 7]))
        self.assertEqual(shared, bytes(2) + b'\xff' * 6)
        self.assertEqual(cells[:3], [0, 2 | 0x8000, 0])

    def test_cell_runs(self):
        # The literal count is in words; a run's length is its low six bits plus two.
        literal = list(range(0, 256, 2))
        cells = literal + [0x8123] * 65 + list(range(0x80fe, 0x813f)) + [5, 6, 7 | 0x8000, 7 | 0x8000]
        self.assertEqual(gg_scene.cell_runs(cells),
                         b'\x7f' + struct.pack('<127H', *literal[:127]) + b'\x01\xfe\x00'
                         b'\xbf\x23\x81\xff\xfe\x80\xc0\x05\x00\x80\x07\x80\x00')

    def test_compact(self):
        colors, other = bytes(162), bytes(161) + b'\x01'
        shared = struct.pack('<4H', 0x8001, 2, 0xffff, 0xffff)
        flat = (colors, shared, [2] * 360)
        records = [flat, flat, (other, *flat[1:]), flat]
        # Incompressible maps, including ones that must start in the next bank.
        records += [(colors, shared, list(range(k, k + 720, 2))) for k in range(30)]
        data, stats = gg_scene.compact(records, {3})
        self.assertEqual(stats, dict(palettes=2, run_maps=3))
        self.assertGreater(len(data), 0x4000)
        for index, (palette, tiles, cells) in enumerate(records):
            address, bank, runs, color, color_bank = struct.unpack_from('<HBBHB', data, 7 * index)
            self.assertEqual(runs, index < 3)
            mapping = tiles + (gg_scene.cell_runs(cells) if runs else struct.pack('<360H', *cells))
            for block, at, number in ((mapping, address, bank), (palette, color, color_bank)):
                self.assertTrue(0x4000 <= at <= 0x8000 - len(block))
                start = number * 0x4000 + at - 0x4000
                self.assertEqual(data[start:start + len(block)], block)
        self.assertEqual(data[:7], data[7:14])        # identical state
        self.assertEqual(data[:3], data[14:17])      # same map but different colors
        self.assertEqual(data[4:7], data[25:28])     # same colors but a direct map
        with self.assertRaisesRegex(ValueError, 'directory'):
            gg_scene.compact([flat] * (0x4000 // 7 + 1), set())

    def test_direct_maps_on_any_way(self):
        tokens = [('bg', 1), ('effect', gg_scene.EFFECT_CURTAINS), ('effect', gg_scene.EFFECT_BLADES_OPEN),
                  ('bg_out',), ('bg', 2), ('bg', 3), ('bg', 4), ('effect', gg_scene.EFFECT_IRIS_OPEN), ('bg', 5)]
        commands = [dict(load=1, steps=[(0, 0)]), dict(steps=[(1, 0)]), dict(steps=[]), dict(maximum=0),
                    dict(load=1, steps=[(10, 0)]), dict(load=1, steps=[(11, 0), (12, 1)]),
                    dict(load=1, steps=[(13, 3)]), dict(steps=[]), dict(load=1, steps=[(14, 0)])]
        ways = [route_text.Way(tokens), route_text.Way([('figure', 1, True)])]
        direct = gg_scene.direct_states(ways, [commands, [dict(steps=[(0, 0)])]])
        self.assertEqual(direct, set(range(15)) - {11})

    def test_blades(self):
        order = gg_scene.blades()
        cells, frames = [e & 511 for e in order], [e >> 9 for e in order]
        self.assertEqual(sorted(cells), list(range(gg_scene.CELLS)))
        self.assertEqual(frames, sorted(frames))
        self.assertLess(frames[-1], gg_scene.BLADE_FRAMES)
        columns = video.WIDTH // 8
        at = {cell: frame for cell, frame in zip(cells, frames)}
        # Counterclockwise from up and right: the top middle before the left middle, opposite cells together.
        top, left = 0 * columns + columns // 2, (9 * columns)
        self.assertLess(at[top], at[left])
        self.assertLessEqual(abs(at[3 * columns + 3] - at[14 * columns + 16]), 1)
        # Just past the ray up and right goes first, just before it last.
        self.assertLess(at[0 * columns + 17], 10)
        self.assertGreater(at[2 * columns + 19], gg_scene.BLADE_FRAMES - 10)

    def test_stretch(self):
        def portStretchTable(boundary):         # the Mega Drive's (targets/md main.c): row offsets
            rows, y, run, offset = [0] * 224, 0, 1, 0
            if boundary < 0:
                run = -boundary
                blank = min(0 if run == 1 else run * (run + 1) // 2, 224)
                while y < blank:
                    rows[y] = 224 - y
                    y += 1
                offset = -blank
            else:
                while y < boundary:
                    rows[y] = 0
                    y += 1
            while y < 224:
                n = 0
                while n < run and y < 224:
                    rows[y] = offset
                    offset -= 1
                    y += 1
                    n += 1
                offset += 1
                run += 1
            return [y + rows[y] for y in range(224)]

        def runtime(boundary):                  # stretch.c's table()
            if boundary >= 0:
                first, row, run = boundary, boundary, 1
            else:
                run, row = -boundary, 0
                first = min(0 if run == 1 else run * (run + 1) // 2, 224)
            start, out = first, []
            for y in range(video.HEIGHT):
                s = gg_scene.SOURCE_OF[y]
                if s < first:
                    out.append(gg_scene.DISPLAY_OF[s] if boundary >= 0 else gg_scene.STRETCH_BLACK)
                    continue
                while s >= start + run:
                    start, row, run = start + run, row + 1, run + 1
                out.append(gg_scene.DISPLAY_OF[row])
            return out

        boundaries = gg_scene.stretch_boundaries()
        self.assertEqual((len(boundaries), boundaries[0], boundaries[-1]), (144, 223, -63))
        for boundary in boundaries:
            self.assertEqual(gg_scene.stretch_rows(boundary), portStretchTable(boundary), boundary)
            self.assertEqual(gg_scene.stretch_lines(boundary), runtime(boundary), boundary)
        self.assertEqual(gg_scene.stretch_lines(223), list(range(video.HEIGHT)))   # nothing moves yet
        self.assertEqual(set(gg_scene.stretch_lines(-63)), {gg_scene.STRETCH_BLACK})
        rows = gg_scene.stretch_rows(100)
        self.assertEqual(rows[99:106], [99, 100, 101, 101, 102, 102, 102])
        # The lines' bytes are the tiles' rows.
        slots = np.random.default_rng(1).integers(0, 16, (video.HEIGHT, video.WIDTH))
        data = np.frombuffer(gg_scene.stretch_data(slots), np.uint8).reshape(video.HEIGHT, 20, 4)
        tiles = video.ring_tiles(slots).reshape(18, 20, 8, 4)
        self.assertTrue((data.reshape(18, 8, 20, 4).transpose(0, 2, 1, 3) == tiles).all())

    def test_stretch_program_and_palette(self):
        import gg_picture
        import gg_text
        data = gg_text.program([('effect', 6)], None, [dict(steps=[], stretch=79)])
        self.assertEqual(list(data), [gg_text.STRETCH, 0, gg_text.END])
        self.assertEqual(list(gg_text.program([('effect', 6)], None, [dict(steps=[])])),
                         [gg_text.DARKEN, 151, gg_text.END])         # no picture: as before
        self.assertEqual(gg_scene.stretch_states([[dict(stretch=4), dict(stretch=2)], [dict(stretch=4)]]), [4, 2])
        rng = np.random.default_rng(2)
        image = np.zeros((video.HEIGHT, video.WIDTH, 3))
        image[:, :80] = rng.integers(0, 256, (video.HEIGHT, 80, 1)) * [1, 0, 0]   # reds left, blues right
        image[:, 80:] = rng.integers(0, 256, (video.HEIGHT, 80, 1)) * [0, 0, 1]
        words, [(slots, palette)] = gg_picture.fit([image], reserved={13: (0, 0, 0)}, single=True)
        self.assertEqual(words[0], words[1])
        self.assertFalse(palette.any())
        way = route_text.Way([('bg', 5, 122, True, '$06:0000'), ('effect', 1), ('glyph', 1),
                              ('bg', 6, 122, True, '$06:0010'), ('glyph', 1), ('effect', 1)])
        self.assertEqual(gg_scene.grayed([way]), {5})

    def test_lowered_picture(self):
        from PIL import Image
        source = np.zeros((224, 256, 3), dtype=np.uint8)
        source[8:160, 8:248] = 200                      # a framed picture above the source's text at y 168
        source[168:] = 90                               # below it: left out
        shown = gg_scene.lowered(Image.fromarray(source), 168, 90)
        self.assertEqual(shown.shape, (video.HEIGHT, video.WIDTH, 3))
        rows, columns = np.nonzero(shown.sum(axis=2) > 0)
        self.assertLess(rows.max(), 90)
        self.assertEqual((columns.min() + columns.max()) // 2, video.WIDTH // 2 - 1)   # centered
        self.assertLess(columns.max() - columns.min(), 130)  # 240 of 256 at 5/6 of the usual 160

    def test_defines(self):
        with self.assertRaisesRegex(ValueError, 'Rebuild'):
            gg_scene.defines(dict(version=4))
        values = gg_scene.defines(dict(version=5, curtain_script=[[2, 0], [4, 1]],
                                       noise_colors=[[i, 0, 1] for i in range(15)]))
        self.assertEqual((values['SCENE_POOL'], values['NOISE_FLAG']), (160, 161))
        self.assertEqual((values['NOISE_SLOTS'], values['NOISE_RAMP'], values['NOISE_BRIGHTEN']), (12, 14, 44))
        self.assertEqual(values['NOISE_COLORS'], '{' + ','.join('{%d,0,1}' % i for i in range(15)) + '}')
        self.assertEqual(values['NOISE_OFFSETS'], '{0,1,2,4,5,6,7,8,9,11,12,13}')
        self.assertEqual(values['SCENE_SHUTTER_TABLES'], 352)
        self.assertEqual((values['SCENE_CURTAIN_STEPS'], values['SCENE_CURTAIN_SCRIPT']), (2, '{2,0,4,1}'))
        names = [int(v) for v in values['SCENE_NT_ADDRESSES'].strip('{}').split(',')]
        self.assertEqual((names[0], names[19], names[20]), (0x3800 + (3 * 32 + 6) * 2, 0x3800 + (3 * 32 + 25) * 2,
                                                           0x3800 + (4 * 32 + 6) * 2))
        nearest = [int(v) for v in values['SCENE_NEAREST'].strip('{}').split(',')]
        self.assertEqual((len(nearest), nearest[0], nearest[31]), (32, 0, 15))
        text = [int(v) for v in values['SCENE_TEXT_CRAM'].strip('{}').split(',')]
        self.assertEqual(text[2:], [0, 0, 0xFF, 0x0F])           # shadow black, text white


if __name__ == '__main__':
    unittest.main()
