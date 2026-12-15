"""Exercise the story resource boundary without a cartridge or compiler."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import build
from .resources import pack


class Resources(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.res = Path(tmp.name)
        (self.res / 'data').write_bytes(b'abc')
        (self.res / 'sfx.res').write_text('// empty\n')

    def test_order_padding_and_sizes(self):
        (self.res / 'resources.res').write_text(
            'BIN font12_1bpp "data" 2 2 0 0 FALSE\n'
            'BIN font12_idx "data" 2 2 0 0 FALSE\n'
            'BIN font12_w "data" 1 1 0 0 FALSE\n'
            'TILESET debug_font8 "../vendor/sgdk/res/image/font_default.png" NONE NONE\n'
            'XGM2 bgm01 "data"\n')
        (self.res / 'sfx.res').write_text('BIN port_pcm_resource_12 "data" 256 256 0 NONE FALSE\n')
        packed = pack(self.res, lambda data: data[::-1])
        self.assertEqual(list(packed), ['font12_1bpp', 'font12_idx', 'font12_w', 'port_pcm_resource_12', 'bgm01'])
        self.assertEqual(packed['font12_1bpp'], b'abc\0')
        self.assertEqual(packed['font12_w'], b'abc')
        self.assertEqual(packed['port_pcm_resource_12'], b'abc' + bytes(253))
        self.assertEqual(packed['bgm01'], b'cba' + bytes(253))
        header = (self.res / 'resources.h').read_text()
        self.assertIn('extern const u8 font12_w[3];', header)
        self.assertIn('extern const u8 bgm01[256];', header)
        self.assertIn('extern const TileSet debug_font8;', header)
        self.assertIn('extern const u8 port_pcm_resource_12[256];', (self.res / 'sfx.h').read_text())

    def test_unexpected_resource_is_not_silently_skipped(self):
        for text in ('XGM2 bgm01 ../data', 'XGM2 bgm01 data\nXGM2 bgm01 data',
                     'BIN font12_w data 2 2 0 NONE TRUE', 'IMAGE picture data'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                (self.res / 'resources.res').write_text(text)
                pack(self.res, bytes)


class Assembly(unittest.TestCase):
    def test_relink_with_room_for_fixed_sound(self):
        """Exercise the shared placement loop, stubbing only the IR compiler and linker."""
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        route = root / 'route.json'
        route.write_text('{}')
        (root / 'audio.json').write_text('{"bgm_files":{}}')
        (root / 'font').mkdir()
        for name in ('kamaitachi_rom_font.bdf', 'kamaitachi_font_metadata.json', 'ui-glyphs.json'):
            (root / 'font' / name).touch()
        for stem in ('back_img', 'silhouette_img', 'effect_img'):
            for ext in ('.c', '.h'):
                (root / (stem + ext)).touch()
        rooms = []

        def compile_ir(ir, header, glyphs, **kwargs):
            rooms.append(int(compiler.os.environ['PORT_FIXED_ROOM']))
            self.assertEqual(ir, route)
            self.assertEqual((header.parent / 'main.c').read_bytes(), b'engine')
            res = header.parents[1] / 'res'
            (res / 'resources.res').write_text('BIN font12_1bpp "font" 2 2 0 0 FALSE')
            (res / 'font').write_bytes(b'12')
            (res / 'sfx.res').write_text('')
            out = glyphs.parent
            (out / 'banks.json').write_text('{"pages":[]}')
            (out / 'port-source-map.json').write_text('{}')
            (out / 'fixed_sounds.json').write_text('{"offer":256,"bytes":256,"sounds":{}}')
            (out / 'story.bin').write_bytes(b's' * 0x80000)
            (out / 'banks.bin').write_bytes(b'b' * 0x80000)

        def link(work, mapper, resources):
            self.assertEqual(mapper, 'sega')
            self.assertEqual(resources, {'font12_1bpp': b'12'})
            (work / 'out/rom.bin').write_bytes(b'\0\0\0\2' + bytes(12))
            (work / 'out/symbol.txt').write_text(
                '10 A _stext\n0 A _sdata\n10 T _etext\nff0000 B _bend\n'
                '0 T port_compiled_font_bytes\n2 A font12_1bpp_size\n4 T port_heap_need\n')

        compiler = SimpleNamespace(compile_ir=compile_ir, os=None, subprocess=None)
        engine = SimpleNamespace(link=link, main_source=lambda: b'engine')
        web = Path(__file__).resolve().parents[1]
        with (patch.dict(sys.modules, {'compile_port': compiler, 'megadrive.engine': engine}),
              patch.object(sys, 'path', [str(web), str(web.parent / 'converter/md'), *sys.path])):
            report = build(root / 'build', route, root)
        self.assertEqual(rooms, [0, 0x200000 - 16])
        self.assertIsNone(compiler.subprocess)
        self.assertIsNone(compiler.os)
        self.assertEqual(report['mbit'], 24)
        self.assertEqual(Path(report['rom']).read_bytes()[0x200000:], b's' * 0x80000 + b'b' * 0x80000)
