"""md_music.pcm_plays and check_pcm: an XGM2 song's PCM commands are read, and a song whose drums would not play as
written stops the build (akiyan/kamaitachi-ops#90)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md')]
import md_music  # noqa: E402


def xgm2(fm, samples=b''):
    """An unpacked one-track XGM2 file with this FM stream (padded to 256 bytes) and sample block."""
    fm = fm + b'\xff\xff\xff\xff'
    fm += b'\x00' * (-len(fm) % 256)
    samples += b'\x00' * (-len(samples) % 256)
    head = b'XGM2' + bytes([0x10, 0]) + (len(samples) // 256).to_bytes(2, 'little') + \
        (len(fm) // 256).to_bytes(2, 'little') + (0).to_bytes(2, 'little')
    return head + b'\xff' * 248 + samples + fm


# A register write on port 1 ($E9: two writes, b3 the port) whose data holds $1x bytes, a key, a wait, then
# PCM plays: sample 1 at full speed on channel 0, sample 2 at half speed (b2) on channel 1, and a stop.
STREAM = bytes([0xE9, 0x10, 0x11, 0x12, 0x13, 0x48, 0x00, 0x18, 0x01, 0x1D, 0x02, 0x0F, 0x20, 0x18, 0x00])
DRUMS = [(1, 7, 1000, 0.0, 'a.wav', 1.0, 13300, None), (2, 8, 1000, 0.0, 'b.wav', 1.0, 6650, None)]


class PcmPlaysTest(unittest.TestCase):
    def test_reads_the_plays_past_register_writes_on_either_port(self):
        self.assertEqual(md_music.pcm_plays(xgm2(STREAM, b'\x01' * 300)), [(0, False, 1), (1, True, 2), (0, False, 0)])

    def test_plays_as_written_pass(self):
        self.assertEqual(len(md_music.check_pcm(xgm2(STREAM), DRUMS, 13300, 's')), 2)

    def test_no_plays_for_a_song_with_drums_stops_the_build(self):
        with self.assertRaisesRegex(ValueError, 'no PCM play command'):
            md_music.check_pcm(xgm2(bytes([0x48, 0x00])), DRUMS, 13300, 's')

    def test_a_wrong_speed_or_an_unknown_sample_stops_the_build(self):
        with self.assertRaisesRegex(ValueError, 'played at full speed'):
            md_music.check_pcm(xgm2(bytes([0x18, 0x02])), DRUMS, 13300, 's')
        with self.assertRaisesRegex(ValueError, 'none of its instruments'):
            md_music.check_pcm(xgm2(bytes([0x18, 0x05])), DRUMS, 13300, 's')

    def test_a_song_without_drums_needs_no_plays(self):
        self.assertEqual(md_music.check_pcm(xgm2(bytes([0x48, 0x00])), [], 13300, 's'), [])


if __name__ == '__main__':
    unittest.main()
