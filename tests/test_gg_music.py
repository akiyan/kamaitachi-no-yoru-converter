from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import gg_music  # noqa: E402
import gg_text  # noqa: E402
import route_text  # noqa: E402


def vgm(*commands):
    """A synthetic VGM: header with the data at 0x40, then the commands."""
    header = bytearray(0x40)
    header[:4] = b'Vgm '
    header[0x34:0x38] = (0x40 - 0x34).to_bytes(4, 'little')
    return bytes(header) + bytes(commands) + b'\x66'


def wait(samples):
    return (0x61, samples & 0xFF, samples >> 8)


FRAME = round(44100 / gg_music.FPS)     # VGM samples in a Game Gear frame


class MusicTest(unittest.TestCase):
    def test_registers(self):
        # Tone 0 period 0x1A5 (latch + data), attenuation 3; noise control; a lone data byte keeps the latch.
        self.assertEqual(gg_music.registers([0x85, 0x1A, 0x93, 0xE4]), {0: 0x1A5, 1: 3, 6: 4})
        self.assertEqual(gg_music.registers([0xA1, 0x02, 0x03]), {2: 0x031})

    def test_frames_keep_changes_and_noise(self):
        song = vgm(0x50, 0x9F, 0x50, 0xE4,             # frame 0: tone 0 off, noise
                   *wait(FRAME), 0x50, 0x9F, 0x50, 0xE4,  # frame 1: the same attenuation (dropped), noise again
                   *wait(FRAME), 0x50, 0x80, 0x50, 0x10)  # frame 2: tone 0 period 0x100
        frames = gg_music.frames(song)
        self.assertEqual(frames, [{1: 15, 6: 4}, {6: 4}, {0: 0x100}])

    def test_items_and_waits(self):
        items = gg_music.items([{1: 15}, {}, {}, {0: 0x1A5}] + [{}] * 200 + [{7: 2}])
        self.assertEqual(items, [b'\x9f', 3, b'\x85\x1a', 126, 75, b'\xf2', 1, gg_music.LOOP])

    def test_a_loop_point_is_marked_and_writes_every_register(self):
        # The song loops from frame 2: the stream goes on there with tone 0's period and attenuation again.
        items = gg_music.items([{0: 0x1A5, 1: 3}, {}, {1: 5}, {}], loop=2)
        self.assertEqual(items, [b'\x85\x1a', b'\x93', 2, None, b'\x85\x1a', b'\x95', 2, gg_music.LOOP])
        loops = []
        data, starts = gg_music.pack([[b'\x9f', 1, gg_music.LOOP], items], loops)
        self.assertEqual(loops, [(0, 0), (0, 3 + 4)])
        self.assertEqual(data[7:9], b'\x85\x1a')

    def test_pack_keeps_items_in_banks(self):
        song = [b'\x85\x1a', 1] * 6000
        data, starts = gg_music.pack([[b'\x9f', 1, gg_music.LOOP], song])
        self.assertEqual(starts, [(0, 0), (0, 3)])
        # The item that would cross $4000 moves to the next bank after the bank code.
        end = gg_music.BANK - 1
        self.assertEqual(data[end], gg_music.NEXT_BANK)
        self.assertEqual(data[gg_music.BANK:gg_music.BANK + 2], b'\x85\x1a')
        self.assertEqual(data.count(gg_music.NEXT_BANK), 1)

    def test_channels_are_the_parts_that_ever_sound(self):
        # Square 0 from the second frame; square 1 and the noise only ever written silent or their periods.
        song = [{1: 15, 2: 0x120, 3: 15, 6: 4, 7: 15}, {1: 2}, {1: 15}, {5: 0}]
        self.assertEqual(gg_music.channels(song), 0b0101)
        self.assertEqual(gg_music.channels([{0: 0x100}, {7: 14}]), 0b1000)
        # The noise at square 3's rate (a bass on the noise) takes square 3 as well, silent as it is.
        self.assertEqual(gg_music.channels([{4: 0x40, 5: 15, 6: 3, 7: 2}]), 0b1100)

    def test_fade_table(self):
        table = gg_music.fade_table()
        self.assertEqual(len(table), 129)
        self.assertEqual((table[0], table[128], table[64], table[32]), (15, 0, 3, 6))
        self.assertTrue(all(a >= b for a, b in zip(table[1:], table[2:])))

    def test_fade_frames(self):
        # docs/music.md: rate 10 at tempo 128 is 240 frames.
        self.assertEqual(gg_music.fade_frames(10, 128), 240)
        self.assertEqual(gg_music.fade_frames(127, 128), 5)

    def test_commands(self):
        report = dict(bgm={'3': 4, '45': 14}, tempo={'3': 80, '45': 108},
                      controls={'33': dict(kind='ramp', rate=-20, target=56), '28': dict(kind='level', target=36)})
        tokens = [('audio', 0x1041, [3]), ('glyph', 1), ('audio', 0x1041, [3]),      # again: no restart
                  ('audio', 0x1047, [33, 3]), ('audio', 0x1047, [28, 3]),
                  ('audio', 0x1041, [90]),                                           # a sound effect
                  ('audio', 0x1042, [45]),                                           # not playing
                  ('audio', 0x1042, [3]), ('audio', 0x1043, [15, 45]), ('audio', 0x1044, [20, 45])]
        self.assertEqual(gg_music.commands(tokens, report), [
            ('play', 4, 0), None, ('fade', 56, gg_music.fade_frames(20, 80), 0), ('fade', 36, 0, 0), None, None,
            ('fade', 0, 0, 1), ('play', 14, gg_music.fade_frames(15, 108)), ('fade', 0, gg_music.fade_frames(20, 108), 1)])

    def test_a_control_starts_its_selection(self):
        report = dict(bgm={'7': 3}, tempo={'7': 115}, controls={}, selections={'7:1': 16})
        tokens = [('audio', 0x1048, [1, 7]), ('audio', 0x1044, [20, 7]), ('audio', 0x1048, [2, 7]),
                  ('audio', 0x1048, [1, 7])]
        self.assertEqual(gg_music.commands(tokens, report),
                         [('play', 16, 0), ('fade', 0, gg_music.fade_frames(20, 115), 1), ('play', 3, 0),
                          ('play', 16, 0)])

    def test_a_song_in_parts(self):
        # 27 starts with its music box intro (song 20); control 1 goes on to the theme (21) at a pass end.
        report = dict(bgm={'27': 19}, tempo={'27': 80}, controls={'28': dict(kind='level', target=36)},
                      sections={'27': dict(intro=20, theme=21, control=1, first=34336, period=35235)})
        tokens = [('audio', 0x1041, [27]), ('audio', 0x1047, [2, 27]), ('audio', 0x1047, [1, 27]),
                  ('audio', 0x1047, [28, 27]), ('audio', 0x1044, [20, 27]), ('audio', 0x1047, [1, 27])]
        self.assertEqual(gg_music.commands(tokens, report), [
            ('play', 20, 0), None, ('section', 21, 34336, 35235), ('fade', 36, 0, 0),
            ('fade', 0, gg_music.fade_frames(20, 80), 1), None])
        font = gg_text.Font({}, set())
        self.assertEqual(gg_text.program([('audio', 0x1047, [1, 27])], font, music=[('section', 21, 34336, 35235)]),
                         bytes([gg_text.MUSIC_SECTION, 21, 34336 >> 8, 34336 & 0xFF, 35235 >> 8, 35235 & 0xFF,
                                gg_text.END]))

    def test_an_effect_played_as_a_song(self):
        # Effect 9 is BGM 62's piece: the music table maps it to 62's song, with its own sequence's tempo.
        report = dict(bgm={'62': 10, '9': 10}, tempo={'62': 60, '9': 60}, controls={})
        tokens = [('audio', 0x1040, [9]), ('audio', 0x1041, [9]), ('audio', 0x1042, [9]),
                  ('audio', 0x1041, [62]), ('audio', 0x1041, [9]),               # the same song: no restart
                  ('audio', 0x1044, [10, 9]), ('audio', 0x1041, [9]), ('audio', 0x1044, [10, 9])]
        self.assertEqual(gg_music.commands(tokens, report), [
            None, ('play', 10, 0), ('fade', 0, 0, 1), ('play', 10, 0), None, ('fade', 0, gg_music.fade_frames(10, 60), 1),
            ('play', 10, 0), ('fade', 0, gg_music.fade_frames(10, 60), 1)])

    def test_program_music_ops(self):
        font = gg_text.Font({1: (8, [0] * 16), gg_text.CURSOR_ARROW: (6, [0] * 16), gg_text.CURSOR_PAGE: (9, [0] * 16)},
                            {1, gg_text.CURSOR_ARROW, gg_text.CURSOR_PAGE})
        tokens = [('audio', 0x1041, [3]), ('glyph', 1), ('audio', 0x1044, [20, 3])]
        data = gg_text.program(tokens, font, music=[('play', 4, 300), ('fade', 0, 192, 1)])
        index = font.index[1]
        self.assertEqual(data, bytes([gg_text.MUSIC, 4, 1, 44, gg_text.GLYPH | index >> 8, index & 0xFF,
                                      gg_text.MUSIC_FADE, 0, 0, 192, 1, gg_text.END]))
        # A pause (an omitted effect's wait) is a SYNC of tens of frames.
        self.assertEqual(gg_text.program([('audio', 0x1046, [146])], font, music=[('pause', 284)]),
                         bytes([gg_text.HELD, gg_text.SYNC, 28, gg_text.END]))
        # Without the songs the audio tokens leave nothing.
        self.assertEqual(gg_text.program(tokens, font), bytes([gg_text.GLYPH | index >> 8, index & 0xFF, gg_text.END]))

    def test_the_plan_takes_the_sounds_of_bgm_and_rom_bgm(self):
        """A sound the source starts as an effect but plays as a song is named in `rom_bgm` (12 and 29).
        Reading `bgm` alone left those out of the build without a word (2026-11-29)."""
        table = dict(bgm={'1': 7}, rom_bgm={'2': 302},
                     rom_songs={'301': dict(logical=1, title='a', gg_parts={'S1': [0]}),
                                '302': dict(logical=2, title='b', gg_parts={'S1': [0]})})
        order, where = gg_music.rom_plan(table)
        self.assertEqual([key for key, _ in order], ['301', '302'])
        self.assertEqual(where['bgm'], {'1': 0, '2': 1})
        # `groups` says which sounds are one piece: the fan-made table's numbering carried it, and a sound
        # it never named is a piece of its own.
        self.assertEqual(where['groups'], {'1': 7})
        table['rom_songs']['302'].pop('gg_parts')
        with self.assertRaisesRegex(ValueError, 'has no gg_parts'):
            gg_music.rom_plan(table)

    def test_the_plan_takes_the_songs_the_ways_play_and_names_the_rest(self):
        """A song only a later play, or a way the Game Gear leaves out, reaches takes no room in its banks
        and needs no parts for the SN76489; the build says which songs those are."""
        table = dict(bgm={'1': 7, '3': 9}, rom_bgm={'2': 302, '3': 303},
                     selections=[dict(logical=3, control=4)],
                     rom_songs={'301': dict(logical=1, title='a', gg_parts={'S1': [0]}),
                                '302': dict(logical=2, title='b', gg_parts={'S1': [0]}),
                                '303': dict(logical=3, title='c'),
                                '313': dict(logical=3, title='c from 4', gg_parts={'S1': [0]},
                                            selection=dict(logical=3, control=4))})
        ways = [[('audio', 0x1041, [1]), ('glyph', 1)], [('audio', 0x1048, [0, 2])],
                [('audio', 0x1042, [3])]]
        played = route_text.songs_played(ways)
        self.assertEqual(played, {1, 2})
        left_out = []
        order, where = gg_music.rom_plan(table, played, left_out)
        # Sound 3 is only faded out here, never started, so it and the song started inside it are left out.
        self.assertEqual([key for key, _ in order], ['301', '302'])
        self.assertEqual((where['bgm'], where['selections']), ({'1': 0, '2': 1}, {}))
        self.assertEqual(left_out, [(3, 'c')])
        with self.assertRaisesRegex(ValueError, 'ROM song 303 .* has no gg_parts'):
            gg_music.rom_plan(table, played | {3})

    def test_a_screens_song_is_not_among_the_songs_left_out(self):
        """The name screen plays its song itself, so no way of the story starts it; the plan takes it all
        the same, and saying it was left out told the build its banks lacked a song they hold (2026-12-12)."""
        table = dict(bgm={'1': 7}, rom_bgm={'18': 318}, screens={'profile': 1},
                     rom_songs={'301': dict(logical=1, title='a', gg_parts={'S1': [0]}),
                                '318': dict(logical=18, title='the name screen', screen='profile',
                                            gg_parts={'S1': [0]})})
        left_out = []
        order, where = gg_music.rom_plan(table, {1}, left_out)
        self.assertEqual(left_out, [])
        self.assertEqual([key for key, _ in order], ['301', '318'])
        self.assertEqual((where['bgm'], where['screens']), ({'1': 0}, {'profile': 1}))


if __name__ == '__main__':
    unittest.main()
