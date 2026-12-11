import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'targets/md/engine'
BACKGROUNDS = ('bg_title', 'bg_title_stage01', 'bg_title_stage02')
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md')]
import build_title  # noqa: E402


def generate(root, mode='--art-dir', check=True):
    output = root / 'generated'
    result = subprocess.run([sys.executable, str(ENGINE / 'scripts/gentitle.py'), mode, str(root),
                             '--output-dir', str(output), '--symbol-prefix', 'port_'], check=check,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if not check:
        return result
    return (output / 'title_img.h').read_text(), (output / 'title_img.c').read_text()


def values(source, name):
    data = re.search(rf'\b{name}\[[^\n]+?\]\s*=\s*\{{(.*?)\}};', source, re.S).group(1)
    return [int(value, 0) for value in re.findall(r'0x[0-9A-F]+|\d+', data)]


def steps(source, name):
    colors = values(source, name)
    return [colors[i:i + 16] for i in range(0, len(colors), 16)]


def pixel_index(tilemap, patterns, x, y):
    tile = tilemap[(y // 8) * 32 + x // 8] & 0x7ff
    return (patterns[tile * 8 + y % 8] >> (28 - (x % 8) * 4)) & 15


class TitleArt(unittest.TestCase):
    def test_red_fill_and_gray_outline_survive_palette_and_alpha_conversion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in BACKGROUNDS:
                Image.new('RGB', (256, 224), 'white').save(root / f'{name}.png')
            foreground = Image.new('RGBA', (256, 224), (240, 80, 0, 0))
            draw = ImageDraw.Draw(foreground)
            draw.rectangle((8, 8, 15, 15), fill=(96, 96, 96, 255))
            draw.rectangle((9, 9, 14, 14), fill=(218, 0, 0, 255))
            for i in range(24):
                x = 24 + i * 8
                draw.rectangle((x, 8, x + 7, 13), fill=(i % 6 * 44, 220, i // 6 * 44, 255))
            foreground.save(root / 'fg_title.png')

            header, source = generate(root)
            self.assertIn('#define title_logo_steps port_title_logo_steps', header)
            logo = steps(source, 'title_logo_steps')
            self.assertEqual(len(logo), 32)
            palette = logo[-1]
            snow_palette = steps(source, 'title_snow_steps')[0]
            self.assertEqual(snow_palette[1:6], snow_palette[6:11])
            self.assertEqual(snow_palette[1:6], snow_palette[11:16])
            tilemap = values(source, 'fg_title_map')
            patterns = values(source, 'fg_title_tiles')

            gray = pixel_index(tilemap, patterns, 8, 8)
            red = pixel_index(tilemap, patterns, 10, 10)
            self.assertIn(palette[gray], (0x0444, 0x0666))
            # The outline starts in the splash red and turns gray with the blend.
            self.assertEqual(logo[0][gray] & 0x0ee0, 0)
            self.assertGreater(logo[0][gray] & 0xe, 0)
            self.assertNotEqual(red, 0)
            self.assertEqual(palette[red] & 0x0ee0, 0)
            self.assertGreater(palette[red] & 0xe, 0)
            self.assertEqual(pixel_index(tilemap, patterns, 7, 8), 0)
            self.assertEqual(len(set(palette[1:])), 15)

    def test_indexed_palettes_share_only_equal_color_sequences(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pixels = Image.new('P', (256, 224))
            draw = ImageDraw.Draw(pixels)
            for block, index in enumerate([*range(15), 255]):
                x = block * 8
                draw.rectangle((x, 0, x + 7, 7), fill=index)
            first = {1: (255, 0, 0)}
            first.update({i: (36 * (1 + (i - 3) % 7), 36 * (1 + (i - 3) // 7), 0)
                          for i in range(3, 15)})
            stages = ({}, first, {1: (0, 0, 255), 2: (0, 255, 0)})
            for name, colors in zip(BACKGROUNDS, stages):
                pixels.putpalette([c for i in range(256) for c in colors.get(i, (146, 146, 146))])
                pixels.save(root / f'{name}.png')
            Image.new('RGBA', (256, 224)).save(root / 'fg_title.png')

            _, source = generate(root)
            snow = steps(source, 'title_snow_steps')
            phases = snow[:3]
            tilemap = values(source, 'title_map')
            patterns = values(source, 'title_tiles')
            base, early, late, high = [pixel_index(tilemap, patterns, x, 0) for x in (0, 8, 16, 120)]
            self.assertNotEqual(base, 0)
            self.assertEqual(high, base)
            self.assertEqual({pixel_index(tilemap, patterns, x, 0) for x in range(0, 128, 8)},
                             set(range(1, 16)))
            self.assertEqual([row[early] for row in phases], [0x0888, 0x000e, 0x0e00])
            self.assertEqual([row[late] for row in phases], [0x0888, 0x0888, 0x00e0])
            self.assertEqual(len(snow), 34)
            self.assertEqual(snow[-1], phases[0])

    def test_second_rgb_phase_updates_an_existing_color_band(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, color in zip(BACKGROUNDS, ('#929292', 'red', 'blue')):
                background = Image.new('RGB', (256, 224), '#929292')
                ImageDraw.Draw(background).rectangle((8, 8, 15, 15), fill=color)
                background.save(root / f'{name}.png')
            Image.new('RGBA', (256, 224)).save(root / 'fg_title.png')

            _, source = generate(root)
            phases = steps(source, 'title_snow_steps')
            index = pixel_index(values(source, 'title_map'), values(source, 'title_tiles'), 8, 8)
            self.assertEqual([row[index] for row in phases[:3]], [0x0888, 0x000e, 0x0e00])


def write_title_source(root, snow, logo, snow_steps=None, logo_steps=None):
    for name, pixels in (('snow', snow), ('logo', logo)):
        image = Image.new('P', (256, 224))
        image.putdata([v for row in pixels for v in row])
        image.putpalette([c for i in range(256) for c in (i, 255 - i, i // 2)])
        image.save(root / f'{name}.png')
    snow_steps = snow_steps or [[0] + [(i % 7 + 1) << 1 | step % 8 << 9 for i in range(15)] for step in range(34)]
    logo_steps = logo_steps or [[0] + [(i % 7 + 1) << 5 | step % 8 << 9 for i in range(15)] for step in range(32)]
    (root / 'title.json').write_text(json.dumps(dict(
        format='kamaitachi-md-title', version=1, snow='snow.png', logo='logo.png', music=48,
        blend_steps=31, snow_steps=snow_steps, logo_steps=logo_steps)))
    return snow_steps, logo_steps


class SourceTitle(unittest.TestCase):
    def test_source_indices_and_palette_steps_are_preserved(self):
        snow = [[1 + (x // 3 + y) % 15 for x in range(256)] for y in range(224)]
        logo = [[(x + y) % 16 if 64 <= x < 96 and 32 <= y < 48 else 0 for x in range(256)] for y in range(224)]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            snow_steps, logo_steps = write_title_source(root, snow, logo)
            header, source = generate(root, '--source-dir')
            self.assertIn('#define TITLE_SNOW_STEPS 34', header)
            self.assertIn('#define TITLE_LOGO_STEPS 32', header)
            self.assertEqual(steps(source, 'title_snow_steps'), snow_steps)
            self.assertEqual(steps(source, 'title_logo_steps'), logo_steps)
            tilemap, patterns = values(source, 'title_map'), values(source, 'title_tiles')
            fg_map, fg_patterns = values(source, 'fg_title_map'), values(source, 'fg_title_tiles')
            for x, y in ((0, 0), (17, 5), (255, 223), (70, 40), (95, 47)):
                self.assertEqual(pixel_index(tilemap, patterns, x, y), snow[y][x])
                self.assertEqual(pixel_index(fg_map, fg_patterns, x, y), logo[y][x])
            self.assertTrue(all(cell >> 13 == 1 for cell in tilemap))
            # PAL2, low priority: the brightness fade darkens both planes in shadow mode (title_fade.py)
            self.assertTrue(all(cell & 0xE000 == 0x4000 for cell in fg_map))
            self.assertEqual(fg_map[0] & 0x7FF, 0)
            self.assertEqual(fg_patterns[:8], [0] * 8)

    def test_source_title_rejects_backdrop_snow_and_bad_steps(self):
        logo = [[0] * 256 for _ in range(224)]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_title_source(root, [[0] * 256 for _ in range(224)], logo)
            self.assertIn('indices 1-15', generate(root, '--source-dir', check=False).stderr)
            write_title_source(root, [[1] * 256 for _ in range(224)], logo, logo_steps=[[0x0001] * 16] * 32)
            self.assertIn('Unexpected title palette steps', generate(root, '--source-dir', check=False).stderr)


def snes_tile(pixels):
    data = bytearray(32)
    for y, row in enumerate(pixels):
        for x, value in enumerate(row):
            for plane in range(4):
                if value >> plane & 1:
                    data[(plane // 2) * 16 + y * 2 + plane % 2] |= 0x80 >> x
    return bytes(data)


def put_words(rom, address, colors):
    offset = build_title.file_offset(address)
    for i, color in enumerate(colors):
        rom[offset + 2 * i:offset + 2 * i + 2] = color.to_bytes(2, 'little')


class TitleConversion(unittest.TestCase):
    def source(self, root, logo_entry=2 << 10):
        rom = bytearray(0x300000)
        gray = [0x5294, 0x4E73, 0x4A52, 0x4631, 0x4210]
        put_words(rom, build_title.SNOW_HIDDEN, [0] + gray * 3)
        put_words(rom, build_title.BLOOD, [0x000E, 0x000C, 0x000A, 0x0008, 0x0006])
        rom[build_title.file_offset(build_title.SPRAY_STARTS):build_title.file_offset(build_title.SPRAY_STARTS) + 2] = b'\x01\x06'
        put_words(rom, build_title.LOGO_START, [0] + [0x000E] * 15)
        put_words(rom, build_title.LOGO_END, [0] + [0x000E] * 5 + gray * 2)
        table = build_title.file_offset(build_title.BLEND_TABLE)
        for t in range(32):
            for d in range(-31, 32):
                rom[table + (t << 6 | (d + 32))] = round(d * t / 31) & 0xFF
        (root / 'original.smc').write_bytes(rom)
        backgrounds = root / 'out/backgrounds/rom_decompressed_v000'
        (backgrounds / 'tilesets').mkdir(parents=True)
        (backgrounds / 'tilemaps').mkdir()
        tiles = snes_tile([[1 + (x + y) % 15 for x in range(8)] for y in range(8)]) + snes_tile(
            [[0] * 8 for _ in range(8)])
        (backgrounds / 'tilesets/00_000000.bin').write_bytes(tiles)
        (backgrounds / 'tilemaps/00_00_000000.bin').write_bytes(
            b''.join((1 << 10 | (0x4000 if cell % 2 else 0)).to_bytes(2, 'little') for cell in range(896)))
        (backgrounds / 'tilesets/67_000000.bin').write_bytes(tiles)
        (backgrounds / 'tilemaps/67_00_000000.bin').write_bytes(
            logo_entry.to_bytes(2, 'little') + (1).to_bytes(2, 'little') * 895)
        return rom

    def test_source_palettes_spray_and_blend_back_to_hidden_snow(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.source(root)
            manifest = build_title.build(root, root / 'title')
            snow, logo = manifest['source_snow_steps'], manifest['source_logo_steps']
            hidden = snow[0]
            self.assertEqual(snow[1][1:6], [0x000E, 0x000C, 0x000A, 0x0008, 0x0006])
            self.assertEqual(snow[1][6:], hidden[6:])
            self.assertEqual(snow[2][6:11], snow[2][1:6])
            self.assertEqual(snow[2][11:], hidden[11:])
            self.assertEqual(snow[-1], hidden)
            self.assertEqual(logo[0][6], 0x000E)
            self.assertEqual(logo[-1][6:11], hidden[1:6])
            self.assertEqual(manifest['music'], 48)
            # Each component takes the level whose DAC output is nearest by lightness: the red 12
            # (99) falls to 87. The gray 16 (132) and the red 8 (66) are ties; the side that keeps
            # the border with the values beside them wins: 16 goes below the snow's main 146, 8
            # above the red 6 (49) it borders here.
            self.assertEqual(manifest['snow_steps'][0][1:6], [0x0AAA, 0x0888, 0x0888, 0x0888, 0x0666])
            self.assertEqual(manifest['snow_steps'][1][1:6], [0x0006, 0x0004, 0x0004, 0x0004, 0x0002])
            # The blend starts at the sprayed palette and ends at the hidden snow, and no component
            # turns back on the way.
            md = manifest['snow_steps']
            self.assertEqual(md[2][1:6], md[1][1:6])
            self.assertEqual(md[-1], md[0])
            for index in range(1, 16):
                for shift in (1, 5, 9):
                    levels = [row[index] >> shift & 7 for row in md[2:]]
                    self.assertTrue(levels == sorted(levels) or levels == sorted(levels, reverse=True), levels)
            snow_image = list(Image.open(root / 'title/snow.png').tobytes())
            logo_image = list(Image.open(root / 'title/logo.png').tobytes())
            self.assertEqual(snow_image[:8], [1 + x % 15 for x in range(8)])
            self.assertEqual(snow_image[8:16], [1 + (7 - x) % 15 for x in range(8)])   # horizontal flip
            self.assertEqual(logo_image[:8], [1 + x % 15 for x in range(8)])
            self.assertEqual(logo_image[8:16], [0] * 8)

    def test_lettering_outside_its_palette_row_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.source(root, logo_entry=0)
            with self.assertRaisesRegex(ValueError, 'palette row 0'):
                build_title.build(root, root / 'title')


if __name__ == '__main__':
    unittest.main()
