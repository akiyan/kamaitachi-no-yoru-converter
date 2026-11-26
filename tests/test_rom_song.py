"""A song converted from the ROM's sequence (converter/common/rom_song.py), on synthetic driver traces."""
import json
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/md')]
import rom_song  # noqa: E402
from midi_start import _events  # noqa: E402

R = rom_song.DSP_RATE


def messages(data):
    """[(channel, kind, note, velocity, seconds)] of a MIDI file rom_song wrote."""
    out, at = [], 14
    ticks_per_second = rom_song.PPQ * 1_000_000 / rom_song.TEMPO
    while at < len(data):
        size = struct.unpack('>I', data[at + 4:at + 8])[0]
        for tick, event in _events(data[at + 8:at + 8 + size]):
            if event[0] >> 4 in (8, 9):
                out.append((event[0] & 15, 'on' if event[0] >> 4 == 9 and event[2] else 'off', event[1], event[2],
                            round(tick / ticks_per_second, 3)))
        at += 8 + size
    return out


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

    def test_midi_chords_drums_and_a_detuned_pair(self):
        events = sorted(note(0, R // 2, 0, 1, 1000) + note(0, R // 2, 1, 1, 1001)      # a detuned pair
                        + note(0, R, 2, 2, 500) + note(R // 4, R // 2, 3, 3, 700, volume=50),
                        key=lambda e: (e[0], e[1] != 'level'))
        played = messages(rom_song.midi(events, SONG))
        ons = [m for m in played if m[1] == 'on']
        self.assertEqual(sorted(m[2] for m in ons if m[0] == 0), [60])             # the pair plays once
        self.assertEqual(sorted(m[2] for m in ons if m[0] == 1), [40, 44, 47])     # the chord
        programs = []
        data, at = rom_song.midi(events, SONG), 14
        while at < len(data):
            size = struct.unpack('>I', data[at + 4:at + 8])[0]
            programs += [(e[0] & 15, e[1]) for _, e in _events(data[at + 8:at + 8 + size]) if e[0] >> 4 == 0xC]
            at += 8 + size
        self.assertEqual(sorted(programs), [(0, 52), (1, 89)])
        drums = [m for m in ons if m[0] == rom_song.DRUM_CHANNEL]
        self.assertEqual([m[2] for m in drums], [80])
        self.assertEqual(drums[0][4], 0.25)
        # Velocity: 40 log10 against the loudest note (the chord's and the pair's are equal: 127).
        self.assertEqual(max(m[3] for m in ons), 127)
        self.assertEqual(drums[0][3], round(127 * 10 ** (20 * __import__('math').log10(0.5) / 40)))

    def test_a_slide_bends_around_the_middle_note(self):
        # Two semitones up during the note: 1000 -> 1122 (2^(2/12) = 1.1225).
        events = [(0, 'level', 0, 0.0), (0, 'on', 0, 1, 1000, 100), (R // 2, 'pitch', 0, 1061),
                  (R, 'pitch', 0, 1122), (R, 'level', 0, 16384.0 ** 2), (R, 'off', 0)]
        data = rom_song.midi(events, dict(SONG, seconds=2.0))
        ons = [m for m in messages(data) if m[1] == 'on']
        self.assertEqual([m[2] for m in ons], [61])            # the middle of 60..62
        bends, at = [], 14
        while at < len(data):
            size = struct.unpack('>I', data[at + 4:at + 8])[0]
            bends += [(e[2] << 7 | e[1]) - 8192 for _, e in _events(data[at + 8:at + 8 + size]) if e[0] >> 4 == 0xE]
            at += 8 + size
        self.assertEqual(len(bends), 3)
        self.assertAlmostEqual(bends[0] / 8191 * rom_song.BEND_RANGE, -1.0, places=2)
        self.assertAlmostEqual(bends[-1] / 8191 * rom_song.BEND_RANGE, 1.0, places=1)

    def test_the_table_maps_rom_songs_and_their_drums(self):
        table = json.loads((ROOT / 'data/audio/early-solution-music.json').read_text())
        for logical, song in table.get('rom_bgm', {}).items():
            self.assertIn(str(song), table['rom_songs'])
            # A sound may be in `bgm` as well: the route's BGM is moving from the fan-made MIDI to the
            # ROM's own sequences (akiyan/kamaitachi-ops#88), and the builders merge rom_bgm over bgm.
            self.assertIn(logical, table['tempo'])
            # A song converted from the ROM's sequence takes its parts from `rom_samples`.
            entry = rom_song.with_samples(table, table['rom_songs'][str(song)])
            for part in entry['parts'].values():
                for drum in part.get('drums', {}).values():
                    self.assertIn(str(drum), table['drums'])


if __name__ == '__main__':
    unittest.main()
