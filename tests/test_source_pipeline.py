import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common'), str(Path(__file__).resolve().parents[1] / 'converter/md')]
from prepare_source import prepare
from render_route_sfx import trim
from link_route_music import link


class SourcePipelineTests(unittest.TestCase):
    def test_unknown_rom_does_not_create_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rom = root / 'input.smc'
            rom.write_bytes(bytes(0x300000))
            with self.assertRaisesRegex(ValueError, 'Unsupported ROM'):
                prepare(rom, root / 'output', root / 'missing-decoder')
            self.assertFalse((root / 'output').exists())

    def test_trim_negative_full_scale_and_padding(self):
        pcm = np.zeros((1000, 2), dtype=np.int16)
        pcm[500, 0] = -32768
        result = trim(pcm, 1000)
        self.assertEqual(len(result), 75)
        self.assertEqual(result[35, 0], -32768)
        with self.assertRaisesRegex(ValueError, 'silent'):
            trim(np.zeros((100, 2), dtype=np.int16), 1000)

    def test_music_hash_is_checked_before_config_is_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets, music = root / 'assets', root / 'music'
            assets.mkdir(); music.mkdir()
            config = assets / 'audio.json'
            config.write_text(json.dumps({'bgm': {'0': 7}}))
            original = config.read_bytes()
            (music / '07.vgm').write_bytes(b'changed')
            (music / 'manifest.json').write_text(json.dumps({'tracks': [dict(
                id='07', vgm_sha256=hashlib.sha256(b'original').hexdigest(),
                midi_sha256='0' * 64, flags=[])]}))
            with self.assertRaisesRegex(ValueError, 'changed'):
                link(assets, music)
            self.assertEqual(config.read_bytes(), original)
            self.assertFalse((assets / 'bgm/07.vgm').exists())


if __name__ == '__main__': unittest.main()
