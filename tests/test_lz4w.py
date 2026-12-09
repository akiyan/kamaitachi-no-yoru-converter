from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
import lz4w

# Synthetic data and the stream SGDK's own packer (vendor/sgdk/bin/lz4w.jar) makes of it: runs,
# repeats near and far, long literals and an odd last byte.
SAMPLE = (bytes([0, 0] * 20) + bytes(range(40)) + bytes(range(40)) + bytes([0x12, 0x34] * 30)
          + bytes(range(200, 250)) + bytes(range(40)) * 3 + b'\x07')
SGDK_STREAM = bytes.fromhex(
    '101100000000f000000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d50121e1f2021222324'
    '2526277fed101b12340000f000c8c9cacbcccdcecfd0d1d2d3d4d5d6d7d8d9dadbdcdddedfe0e1e2e3e4e5a026e6e7'
    'e8e9eaebecedeeeff0f1f2f3f4f5f6f7f8f97fa200127fed00008007')


class Lz4wTests(unittest.TestCase):
    def test_unpacks_the_sgdk_packers_stream(self):
        self.assertEqual(lz4w.unpack(SGDK_STREAM), SAMPLE)

    def test_packs_what_it_unpacks(self):
        rng = random.Random(7)
        tile_like = bytes(rng.choice((0x00, 0x11, 0x12, 0x21, 0x22)) for _ in range(1024))
        cases = [SAMPLE, b'', b'\x01', b'\x01\x02', bytes(1024), bytes(range(256)) * 4, tile_like,
                 bytes(rng.randrange(256) for _ in range(1024)), bytes(range(64)) * 70]
        for data in cases:
            with self.subTest(size=len(data)):
                stream = lz4w.pack(data)
                self.assertEqual(lz4w.unpack(stream), data)
                self.assertEqual(len(stream) % 2, 0)

    def test_runs_and_repeats_shrink(self):
        self.assertLess(len(lz4w.pack(bytes(1024))), 16)
        self.assertLess(len(lz4w.pack(bytes(range(32)) * 32)), 64)
        self.assertLessEqual(len(lz4w.pack(SAMPLE)), len(SGDK_STREAM))

    def test_far_and_overlapping_copies(self):
        # A long match back over a whole block, and a run that copies the word it just wrote.
        block = bytes(range(256)) * 2
        data = block + bytes(100) + block
        stream = lz4w.pack(data)
        self.assertEqual(lz4w.unpack(stream), data)
        self.assertLess(len(stream), len(block) + 40)

    def test_rejects_a_match_from_before_the_data(self):
        with self.assertRaises(ValueError):
            lz4w.unpack(bytes([0x01, 0x00, 0, 0, 0, 0]))


if __name__ == '__main__':
    unittest.main()
