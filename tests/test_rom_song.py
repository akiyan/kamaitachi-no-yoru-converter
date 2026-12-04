"""A song read from the ROM's sequence (converter/common/rom_song.py), on synthetic driver traces."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md')]
import rom_song  # noqa: E402

R = rom_song.DSP_RATE


def note(start, end, voice, sample, pitch, volume=100, power=16384.0 ** 2):
    return [(start, 'level', voice, 0.0), (start, 'on', voice, sample, pitch, volume),
            (end, 'level', voice, power), (end, 'off', voice)]


SONG = dict(logical=1, seconds=2.0, parts={
    '1': dict(program=52, reference=[1000, 60]),
    '2': dict(program=89, reference=[500, 40], chord=[0, 4, 7]),
    '3': dict(drums={'700': 80, '1000': 81})})


class RomSongTest(unittest.TestCase):
    def test_pitch_ratio_gives_semitones_from_the_reference(self):
        part = SONG['parts']['1']
        self.assertEqual(rom_song.note_of(part, 1000), 60)
        self.assertEqual(rom_song.note_of(part, 2000), 72)
        self.assertEqual(rom_song.note_of(part, 1498), 67)     # a fifth: 2^(7/12) = 1.498

    def test_notes_take_their_level_and_are_cut_at_the_turn(self):
        # The trace stops at the turn: the second note has no key-off, nor a level.
        events = note(0, R, 0, 1, 1000) + [(R, 'level', 0, 0.0), (R, 'on', 0, 1, 1000, 100)]
        played = rom_song.notes(events, 2.0)
        self.assertEqual([(n[0], n[1]) for n in played], [(0, R), (R, 2 * R)])
        self.assertAlmostEqual(played[0][5], 20 * __import__('math').log10(0.5 * 100 / 128), places=3)
        self.assertEqual(played[1][5], -120.0)               # the cut note has no level of its own

    def test_the_table_maps_rom_songs_and_their_drums(self):
        table = json.loads((ROOT / 'data/audio/early-solution-music.json').read_text())
        for logical, song in table.get('rom_bgm', {}).items():
            self.assertIn(str(song), table['rom_songs'])
            # A sound may be in `bgm` as well (the sounds the story plays as BGM): every one of them
            # comes from the ROM's own sequences since 2026-11-29. Its tempo is not in the table: every
            # port reads it from the ROM's sequence header (rom_song.tempo_of, 2026-12-04).
            self.assertNotIn('tempo', table)
            # A song converted from the ROM's sequence takes its parts from `rom_samples`.
            entry = rom_song.with_samples(table, table['rom_songs'][str(song)])
            for part in entry['parts'].values():
                # Its drums name the notes the ports' own writers place (no GM drum table any more).
                self.assertTrue(all(str(pitch).isdigit() for pitch in part.get('drums', {})))


if __name__ == '__main__':
    unittest.main()
