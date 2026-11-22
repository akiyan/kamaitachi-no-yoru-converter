import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md')]
from build_route_backgrounds import build, conversion_settings


class BackgroundTileTests(unittest.TestCase):
    def test_packed_patterns_keep_cell_attributes_and_mutable_vram_size(self):
        converter = ROOT / 'targets/md/engine/scripts/genback.py'
        spec = importlib.util.spec_from_file_location('genback', converter)
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        settings = json.loads((ROOT / 'data/config/background-tuning.json').read_text())
        converter_hash = hashlib.sha256(converter.read_bytes()).hexdigest()
        palette = [list(range(16)) for _ in range(4)]
        black = bytes(32)
        foreground = bytes([0x12, 0x30, 0, 0]) * 8
        cell_attributes = [0x2800, 0xD000, 0x6000]
        tilemap = [cell_attributes[0] | 1, cell_attributes[1] | 2, cell_attributes[2]] + [0] * 893

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            route = root / 'route.json'
            route.write_text(json.dumps({'route': 'fixture', 'events': [
                {'event': {'token': 0x1027, 'arguments': [{}, {'value': 201}]}},
                {'event': {'token': 0x1027, 'arguments': [{}, {'value': 202}]}},
                {'event': {'token': 0x102B}},
            ]}))
            (root / 'original.smc').write_bytes(bytes(0x300000))
            manifest = root / 'out/backgrounds/background_manifest_rom_v000.json'
            manifest.parent.mkdir(parents=True)
            assets = root / 'assets'
            assets.mkdir()
            resources = []
            for bg, mutable in ((201, False), (202, True)):
                source = root / f'{bg}.png'
                source.write_bytes(b'prequantized fixture %d' % bg)      # two pictures
                resources.append(dict(gfx_id=bg, variants=[dict(role='primary', output=[source.name])],
                                      palette_pointer=dict(file_offset='$0000'), palette=dict(color_count=1)))
                params = dict(version=2, converter_sha256=converter_hash,
                              source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                              settings=conversion_settings(settings, bg, mutable),
                              silhouette_rgb=gen.SIL_PAL3 if mutable else None)
                cache = dict(params=params, tiles=(black + foreground * 2).hex(), tilemap=tilemap, palette=palette)
                (assets / f'cache-{bg}.json').write_text(json.dumps(cache))
            manifest.write_text(json.dumps(dict(resources=resources)))

            build(route, root, assets)

            self.assertEqual((assets / 'back_tiles.bin').read_bytes(), (black + foreground) * 2)
            result = json.loads((assets / 'manifest.json').read_text())
            self.assertEqual([r['tiles'] for r in result['resources']], [2, 2])
            self.assertEqual([r['vram_tiles'] for r in result['resources']], [2, 896])
            header = (assets / 'back_img.h').read_text()
            self.assertIn('#define BACK_PACKED_TILES 1', header)
            self.assertIn('#define BACK_MAXTILES 896', header)
            source = (assets / 'back_img.c').read_text()

            def array(name):
                value = re.search(rf'\b{name}\b[^=]*= ({{.*}});', source).group(1)
                return json.loads(value.replace('{', '[').replace('}', ']'))

            self.assertEqual([r['tile_offset'] for r in result['resources']], [0, 2])
            self.assertEqual(array('back_numtiles'), [2, 2])
            self.assertEqual(array('back_nsil'), [0, 3])
            self.assertEqual(array('back_pal'), [palette, palette])
            # Maps go to the mapper pages as big-endian words.
            expected = [cell_attributes[0] | 1, cell_attributes[1] | 1, cell_attributes[2]] + [0] * 893
            self.assertEqual((assets / 'back_maps.bin').read_bytes(),
                             b''.join(v.to_bytes(2, 'big') for v in expected) * 2)
            self.assertNotIn('back_map', source)
