"""Compare synthetic single-track XGM2 files with the pinned rescomp tool."""
import json
import os
from pathlib import Path
from random import Random
from struct import pack
import subprocess
from tempfile import TemporaryDirectory
import unittest

from .xgc import pack_xgm2


def _page(block):
    return block + bytes(-len(block) % 256)


def _track(fm=b'\x00', psg=b'\x00', *, loops=(0xFFFFFF, 0xFFFFFF), pal=False,
           samples=(), tag=False):
    offsets = [0]
    for sample in samples:
        offsets.append(offsets[-1] + len(sample) // 256)
    fm = _page(fm + b'\xff' + loops[0].to_bytes(3, 'little'))
    psg = _page(psg + b'\x0f' + loops[1].to_bytes(3, 'little'))
    flags = int(pal) | (4 if tag else 0)
    header = pack('<4sBB3H', b'XGM2', 16, flags, offsets[-1], len(fm) // 256, len(psg) // 256)
    table = b''.join(pack('<H', i) for i in offsets).ljust(248, b'\xff')
    result = header + table + b''.join(samples) + fm + psg
    if tag:
        text = ('Test\0テスト\0Game\0\0System\0\0Composer\0\0Date\0Author\0Note\0').encode('utf-16-le')
        result += pack('<4sII', b'Gd3 ', 256, len(text)) + text
    return result


def _cases():
    yield 'end', _track()
    yield 'loop at zero', _track(loops=(0, 0), tag=True)
    yield 'PCM, PAL, long waits and midstream loop', _track(
        b'\x10\x01\x0f\xf0\x10\x02\x02', b'\x0e\xc0\x80\x0a', loops=(4, 2),
        samples=(bytes(range(256)), bytes(reversed(range(256))) * 2), pal=True, tag=True)
    rng = Random(785)
    fm = b''.join(b'\x20' + rng.randbytes(30) + b'\xf0\xe1' + rng.randbytes(4)
                  + b'\x80\xff\x00\xb1\x33\xd1\x44' for _ in range(300))
    psg = b''.join(b'\x11\x00\x48\x58\x68\xc8\xfa\x32' + rng.randbytes(1) for _ in range(500))
    yield 'page splits and implicit waits', _track(fm, psg, loops=(44 * 15, 9 * 42), tag=True)
    yield 'overlap and runs', _track((bytes(80) + b'\x01' + bytes(43) + b'\x02') * 20,
                                    (b'\x88' * 60 + b'\x00') * 30)


class XgcTest(unittest.TestCase):
    def test_invalid(self):
        valid = _track()
        for data in (b'XGM2', valid[:-1], valid[:5] + b'\x08' + valid[6:],
                     valid[:5] + b'\x02' + valid[6:], _track(b'\x10\x01', loops=(1, 0))):
            with self.assertRaises(ValueError):
                pack_xgm2(data)

    def test_sgdk(self):
        engine = Path(__file__).resolve().parents[2] / 'targets/md/engine'
        sgdk = engine / 'vendor/sgdk'
        revision = json.loads((engine / 'sgdk.json').read_text())['revision']
        self.assertEqual(subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=sgdk,
                                                 text=True).strip(), revision)
        jar = sgdk / 'bin/xgm2tool.jar'
        for description, data in _cases():
            with self.subTest(description), TemporaryDirectory() as root:
                src = Path(root) / 'synthetic.xgm'
                dst = src.with_suffix('.xgc')
                src.write_bytes(data)
                subprocess.run([os.environ.get('JAVA', 'java'), '-XX:ActiveProcessorCount=2',
                                '-Djava.awt.headless=true', '-jar', jar, src, dst, '-s'],
                               cwd=root, check=True)
                self.assertEqual(pack_xgm2(data), dst.read_bytes())


if __name__ == '__main__':
    unittest.main()
