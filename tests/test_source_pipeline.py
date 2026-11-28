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
            assets, songs = root / 'assets', root / 'songs'
            assets.mkdir(); songs.mkdir()
            config = assets / 'audio.json'
            config.write_text(json.dumps({'bgm': {'0': 7}}))
            original = config.read_bytes()
            (songs / '7.xgm').write_bytes(b'changed')
            (songs / 'manifest.json').write_text(json.dumps({'tracks': [dict(
                id='7', xgm_sha256=hashlib.sha256(b'original').hexdigest(), rom_logical=0)]}))
            with self.assertRaisesRegex(ValueError, 'changed'):
                link(assets, songs)
            self.assertEqual(config.read_bytes(), original)
            self.assertFalse((assets / 'bgm/07.xgm').exists())

    def test_a_track_without_a_song_from_the_rom_stops_the_link(self):
        # The fan-made MIDI left the Mega Drive on 2026-11-28: there is nothing to fall back to.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets, songs = root / 'assets', root / 'songs'
            assets.mkdir(); songs.mkdir()
            (assets / 'audio.json').write_text(json.dumps({'bgm': {'0': 7}}))
            (songs / 'manifest.json').write_text(json.dumps({'tracks': []}))
            with self.assertRaisesRegex(ValueError, 'md_parts'):
                link(assets, songs)


if __name__ == '__main__': unittest.main()
