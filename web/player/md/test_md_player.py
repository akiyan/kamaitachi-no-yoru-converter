"""Synthetic XGM tests. Run build.py first for the full cartridge checks."""

from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import md_player as md


TOOL = Path(__file__).resolve().parents[3] / 'targets/md/engine/vendor/sgdk/bin/xgmtool'
PSG = bytes.fromhex('12 8f 0c 94') + bytes(60) + bytes.fromhex('10 9f 00 7f')
PCM_LOOP = bytes.fromhex('00 00 50 00 50 01 51 01 00 00 00 00 00 00 7e 02 00 00')
FM = bytes.fromhex('12 019f90 42 010203 22 80772bff88f2 30 0055 00000000 7f')


def xgm(commands):
    sample = bytes(range(256)) * 2
    header = b'XGM ' + struct.pack('<HH', 0, 2) + b'\xff\xff\x01\x00' * 62 + struct.pack('<HBB', 2, 1, 0)
    return header + sample + struct.pack('<I', len(commands)) + commands


class TestXGC(unittest.TestCase):
    def test_fm_state_and_psg(self):
        compiled, duration, loop = md._xgc(xgm(FM), True)
        self.assertEqual((duration, loop), (4, 0))
        self.assertEqual(compiled[772:], bytes.fromhex(
            '01 01 01 19 309f 220190 84010203 42807788f2 600055 c444774af260ff 01 01 01 02fe'))

    def test_loop_address_and_pcm_prefetch(self):
        compiled, duration, loop = md._xgc(xgm(PCM_LOOP), False)
        self.assertEqual((duration, loop), (8, 6))
        self.assertEqual(compiled[256:768], bytes(range(256)) * 2)
        self.assertEqual(compiled[772:], bytes.fromhex(
            '01 01 05a201a001 01 01 01 01 01 01 05a001a201 01 07fafc090000fe'))

    def test_reject_incomplete_or_inconsistent_stream(self):
        for data, ends in [(b'XGM2', True), (xgm(PSG)[:-1], True), (xgm(PCM_LOOP), True),
                           (xgm(bytes.fromhex('00 50 02 7f')), True), (xgm(PSG), False),
                           (xgm(bytes.fromhex('10 80 00 7e 01 00 00')), False),
                           (xgm(bytes.fromhex('60 00 7f')), True), (xgm(b'\x20\x7f'), True)]:
            with self.subTest(tail=data[-8:], ends=ends), self.assertRaises(ValueError):
                md._xgc(data, ends)

    @unittest.skipUnless(TOOL.is_file(), 'SGDK not installed')
    def test_match_sgdk(self):
        # Include a frame large enough for the driver to need a continuation.
        large = (b'\x2f' + b'\x45\x10' * 16) * 9 + b'\x00\x7f'
        with tempfile.TemporaryDirectory() as temp:
            for commands in (PSG, FM, PCM_LOOP, large):
                data = xgm(commands)
                (Path(temp) / 'tone.xgm').write_bytes(data)
                subprocess.run([TOOL, 'tone.xgm', 'tone.bin', '-s'], cwd=temp, check=True)
                self.assertEqual(md._xgc(data, commands != PCM_LOOP)[0], (Path(temp) / 'tone.bin').read_bytes())


@unittest.skipUnless((md.OUT / 'player.dat').is_file(), 'run build.py first')
class TestPlayer(unittest.TestCase):
    def test_catalog_alignment_checksum(self):
        image = md.build([dict(song=2, display='TONE', ends=True, data=xgm(PSG), seconds=1.0),
                          dict(song=9, display='SAMPLE', ends=False, data=xgm(PCM_LOOP), seconds=0.1)])
        self.assertEqual(len(image) % md.MBIT, 0)
        self.assertEqual(image[256:272], b'SEGA MEGA DRIVE ')
        self.assertEqual(struct.unpack_from('>I', image, 0x1a4)[0], len(image) - 1)
        checksum = sum(word for word, in struct.iter_unpack('>H', image[512:])) & 0xffff
        self.assertEqual(struct.unpack_from('>H', image, 0x18e)[0], checksum)
        self.assertIn(b'Stephane Dallongeville', image)
        at = (md.OUT / 'player.dat').stat().st_size + 256
        self.assertEqual(struct.unpack_from('>H', image, at)[0], 2)
        for i, (name, content) in enumerate(((b'TONE', PSG), (b'SAMPLE', PCM_LOOP))):
            address, duration, loop, title = md.TRACK.unpack_from(image, at + 2 + i * 40)
            self.assertEqual((address % 256, title.rstrip(b'\0')), (0, name))
            expected, ticks, repeated = md._xgc(xgm(content), i == 0)
            self.assertEqual((duration, loop), (ticks, repeated))
            self.assertTrue(image.startswith(expected, address))

    def test_address_limit(self):
        track = dict(song=2, display='LARGE', ends=True, data=xgm(PSG), seconds=1)
        pages = 16384
        track['data'] = (track['data'][:256] + struct.pack('<HBB', pages, 1, 0)
                         + bytes(pages * 256) + track['data'][772:])
        with self.assertRaisesRegex(ValueError, '32 Mbit'):
            md.build([track])


if __name__ == '__main__':
    unittest.main()
