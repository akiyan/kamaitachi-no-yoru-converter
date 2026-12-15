"""Synthetic checks: run this script with the converter venv after msx/build.py."""
import json
from pathlib import Path
import struct
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / 'converter/msx')]
import msx_player  # noqa: E402
from build import check_layout  # noqa: E402


class MSXPlayer(unittest.TestCase):
    def setUp(self):
        self.layout = json.loads((HERE / 'out/layout.json').read_text())
        header = bytearray(0x80)
        header[:4] = b'Vgm '
        header[0x34] = 0x80 - 0x34
        vgm = bytes(header) + b'\xa0\x08\x09\x51\x20\x03' + b'\x62' * 60 + b'\x66'
        self.tracks = [dict(song=k, display=f't{k}', data=vgm, seconds=1, ends=bool(k % 2))
                       for k in range(self.layout['count'])]

    def test_names_stream_and_ends(self):
        rom = msx_player.build(self.tracks)
        self.assertEqual(rom[:4], b'AB\x18\x40')
        self.assertEqual(rom[16:24], b'ASCII16X')
        self.assertEqual(len(rom) % 0x4000, 0)
        for k, track in enumerate(self.tracks):
            at = self.layout['table'] + 8 * k
            bank, offset, frames, ends, title = struct.unpack_from('<BHHBH', rom, at)
            self.assertEqual((bank, frames, ends), (1, 60, k % 2))
            self.assertEqual(rom[title - 0x4000:].split(b'\0', 1)[0], track['display'].upper().encode())
            if k == 0:
                self.assertEqual(offset, 0)
                self.assertEqual(rom[0x4000:0x4006], b'\x48\x09\x20\x03\xbc\xff')

    def test_prebuilt_catalog_matches_current_album(self):
        check_layout(self.layout)
        for key in ('count', 'title_bytes'):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'player/msx/build.py'):
                check_layout({**self.layout, key: self.layout[key] - 1})

    def test_table_bounds(self):
        with self.assertRaisesRegex(ValueError, 'tracks'):
            msx_player.build(self.tracks[:-1])
        with self.assertRaisesRegex(ValueError, 'titles'):
            msx_player.build([dict(track, display='A' * 31) for track in self.tracks])


if __name__ == '__main__':
    unittest.main()
