"""Sound effects kept as codes (pcm_vq.py) and where they go in the pages (pcm_banks), on synthetic data."""
import sys
from pathlib import Path
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
import compile_port  # noqa: E402
import pcm_banks  # noqa: E402
import pcm_vq  # noqa: E402
from pcm_vq import BANK, BOOK  # noqa: E402

OPS = dict(PORT_SFX_PLAY=26, PORT_SFX_STOP=27, GOTO=18, TEXT=8, END=23, PORT_ON_CHOICE=44, PORT_IF_FLAG=63,
           CLEAR=13, KEYWAIT=21, PORT_SFX_WAIT=31, PORT_BGM_WAIT=60, PORT_CHOICE=32, PORT_CULPRIT=41,
           BGM=4, BGMSTOP=5, BGMFADE=6, BGMFADEOUT_FRAMES=25, PORT_BGM_FADE_WAIT=70)


def tone(samples, period=37.0, noise=0.0, seed=1):
    """A signed 8-bit sound: a sine with a little noise."""
    t = np.arange(samples)
    x = 90 * np.sin(2 * np.pi * t / period) + np.random.default_rng(seed).normal(0, noise, samples)
    return np.clip(np.round(x), -128, 127).astype(np.int8).tobytes()


def snr(a, b):
    x, y = (np.frombuffer(v, np.int8).astype(float) for v in (a, b))
    return 10 * np.log10(np.sum(x * x) / max(np.sum((x - y) ** 2), 1e-9))


class CodebookTests(unittest.TestCase):
    def test_few_pairs_are_kept_as_they_are(self):
        pairs = pcm_vq.pairs_of(bytes([1, 2, 3, 4, 1, 2, 255, 128]))
        book = pcm_vq.codebook(pairs)
        self.assertEqual(book[pcm_vq.encode(pairs, book)].tolist(), pairs.tolist())

    def test_the_same_pairs_make_the_same_codebook(self):
        pairs = pcm_vq.pairs_of(tone(40000, noise=6))
        self.assertTrue(np.array_equal(pcm_vq.codebook(pairs), pcm_vq.codebook(pairs.copy())))
        book = pcm_vq.codebook(pairs)
        self.assertEqual(book.shape, (256, 2))
        self.assertTrue((book >= -128).all() and (book <= 127).all())

    def test_a_sound_comes_back_close(self):
        data = tone(20000, noise=4)
        pairs = pcm_vq.pairs_of(data)
        book = pcm_vq.codebook(pairs)
        back = book[pcm_vq.encode(pairs, book)].astype(np.int8).tobytes()
        self.assertGreater(snr(data, back), 20)


class LayoutTests(unittest.TestCase):
    def test_codes_skip_the_codebook_of_each_bank_they_enter(self):
        self.assertEqual(pcm_vq.runs(BANK - 0x100, 0x300), [(BANK - 0x100, 0, 0x100),
                                                             (BANK + BOOK, 0x100, 0x200)])
        self.assertEqual(pcm_vq.code_end(0, 10), BOOK + 10)

    def test_codes_first_with_their_codebooks_then_the_plain_sounds(self):
        samples = {'plain': bytes(512), 'coded': bytes(2 * 0x8000), 'small': bytes(512)}
        end, places = pcm_banks.layout(['plain', 'coded', 'small'], samples, vq={'coded', 'small'})
        self.assertEqual(places['coded'], BOOK)                         # after the first bank's codebook
        coded_end = BOOK + 0x8000 + BOOK                                # it crosses into the second bank
        self.assertEqual(places['small'], coded_end)
        self.assertEqual(places['plain'], coded_end + 256)
        self.assertEqual(end, coded_end + 256 + 512)

    def test_a_coded_sound_in_a_page_plays_back_from_its_place(self):
        samples = {'a': tone(70000, noise=3), 'b': tone(3000, period=11), 'c': bytes(range(256)) * 2}
        pages, places = pcm_banks.pack(samples, ['a', 'b', 'c'], vq={'a', 'b'})
        self.assertEqual(len(pages), 1)
        page = pages[0]
        for name in 'ab':
            at = places[name][1] - pcm_banks.WINDOW
            self.assertEqual(at % 256, 0)
            self.assertGreater(snr(samples[name], pcm_vq.decode(page, at, len(samples[name]))), 18, name)
        at = places['c'][1] - pcm_banks.WINDOW
        self.assertEqual(bytes(page[at:at + 512]), samples['c'])
        # a's codes cross two banks: each of the three opens with a codebook that a's codes use.
        self.assertEqual(pcm_banks.room(['a', 'b', 'c'], samples, {'a', 'b'}), len(page))

    def test_codes_let_more_sounds_into_a_page(self):
        samples = {name: tone(300000, seed=i) for i, name in enumerate('ab')}
        self.assertEqual(pcm_banks.page_count(samples, ['a', 'b']), 2)
        self.assertEqual(pcm_banks.page_count(samples, ['a', 'b'], vq={'a', 'b'}), 1)


class CrowdedTests(unittest.TestCase):
    SLOTS = {1: 0, 2: 0, 5: 1, 6: 1, 9: 2}       # 1 and 2 one-shots, 5 and 6 ambiences, 9 a layer's
    LOOPS = {5, 6, 9}

    def crowded(self, program):
        return pcm_banks.crowded(program, OPS, self.SLOTS, self.LOOPS)

    def test_a_one_shot_over_an_ambience_with_the_music(self):
        program = [OPS['BGM'], 3, OPS['PORT_SFX_PLAY'], 5, OPS['TEXT'], 0, OPS['PORT_SFX_PLAY'], 1]
        self.assertEqual(self.crowded(program), {1, 5})

    def test_without_the_music_two_sounds_are_fine(self):
        program = [OPS['PORT_SFX_PLAY'], 5, OPS['PORT_SFX_PLAY'], 1, OPS['BGM'], 3]
        self.assertEqual(self.crowded(program), {1, 5})       # the music starts while 1 still sounds
        program = [OPS['PORT_SFX_PLAY'], 5, OPS['PORT_SFX_PLAY'], 1, OPS['KEYWAIT'], 0, OPS['BGM'], 3]
        self.assertEqual(self.crowded(program), set())        # 1 has ended at the input wait

    def test_a_stopped_or_replaced_sound_is_gone(self):
        program = [OPS['BGM'], 3, OPS['PORT_SFX_PLAY'], 5, OPS['PORT_SFX_STOP'], 5, OPS['PORT_SFX_PLAY'], 1,
                   OPS['KEYWAIT'], 0, OPS['PORT_SFX_PLAY'], 1]
        self.assertEqual(self.crowded(program), set())
        program = [OPS['PORT_SFX_PLAY'], 1, OPS['PORT_SFX_PLAY'], 2, OPS['BGM'], 3]
        self.assertEqual(self.crowded(program), set())         # 2 replaces 1 on the one-shots' slot

    def test_a_fade_goes_on_until_its_wait_or_a_barrier(self):
        start = [OPS['BGM'], 3, OPS['PORT_SFX_PLAY'], 5, OPS['BGMFADE'], 1]
        self.assertEqual(self.crowded(start + [OPS['PORT_SFX_PLAY'], 1]), {1, 5})
        self.assertEqual(self.crowded(start + [OPS['PORT_BGM_FADE_WAIT'], 0, OPS['PORT_SFX_PLAY'], 1]), set())
        self.assertEqual(self.crowded(start + [OPS['CLEAR'], 0, OPS['PORT_SFX_PLAY'], 1]), set())
        self.assertEqual(self.crowded([OPS['BGM'], 3, OPS['PORT_SFX_PLAY'], 5, OPS['BGMSTOP'], 0,
                                       OPS['PORT_SFX_PLAY'], 1]), set())

    def test_a_layer_and_three_sounds(self):
        program = [OPS['PORT_SFX_PLAY'], 0x8000 | 9, OPS['PORT_SFX_PLAY'], 6, OPS['PORT_SFX_PLAY'], 2]
        self.assertEqual(self.crowded(program), {2, 6, 9})     # three at once, even without the music

    def test_both_ways_of_a_choice_and_a_flag(self):
        for skip in ('PORT_ON_CHOICE', 'PORT_IF_FLAG'):
            # the skipped command stops the music; the way that skips it plays 1 over 5 with the music
            program = [OPS['BGM'], 3, OPS['PORT_SFX_PLAY'], 5, OPS[skip], 0, OPS['BGMSTOP'], 0,
                       OPS['PORT_SFX_PLAY'], 1]
            self.assertEqual(self.crowded(program), {1, 5}, skip)


class StartTests(unittest.TestCase):
    def test_sounds_started_off_a_code_boundary_stay_plain(self):
        effects = [dict(file='loop', loop=True, loop_offset_bytes=768, bytes=2048),
                   dict(file='tail', release_bytes=512, release_phases=[0, 99], bytes=1024),
                   dict(file='sparse', segments=[dict(offset_bytes=0), dict(offset_bytes=256)], bytes=512),
                   dict(file='odd', loop=True, loop_offset_bytes=64, bytes=1024),
                   dict(file='odd tail', release_bytes=320, release_phases=[0, 99], bytes=640)]
        names = {effect['file'] for effect in effects}
        self.assertEqual(compile_port.vq_starts(effects, names), {'loop', 'tail', 'sparse'})
        self.assertEqual(compile_port.vq_starts(effects, {'loop', 'odd'}), {'loop'})

    def test_a_sound_looped_from_two_places_is_coded_when_both_are_on_boundaries(self):
        effects = [dict(file='a', loop=True, loop_offset_bytes=256, bytes=2048),
                   dict(file='a', loop=True, loop_offset_bytes=640, bytes=2048)]
        self.assertEqual(compile_port.vq_starts(effects, {'a'}), {'a'})
        effects[1]['loop_offset_bytes'] = 600
        self.assertEqual(compile_port.vq_starts(effects, {'a'}), set())


class RuntimeTests(unittest.TestCase):
    """main.c's portSfxAddress and portSfxPlayPCM against the harness of tests/test_sfx_markers.py."""
    MAIN = r'''
int main(void) {
  // codes from 0x307E00: 0x200 of them before the bank ends, then 0x7E00 a bank after each codebook
  PortSfx e = {.data=(const u8 *)(uintptr_t)0x307E00, .size=0x20000, .vq=1, .page=7};
  assert(portSfxAddress(&e, 0) == 0x307E00);
  assert(portSfxAddress(&e, 0x3FE) == 0x307E00 + 0x1FF);
  assert(portSfxAddress(&e, 0x400) == 0x308200);
  assert(portSfxAddress(&e, 0x400 + 2 * 0x7E00 + 6) == 0x310203);
  // codes start every 128 samples; a start between two goes back to the one before, and plays that much longer
  assert(portSfxPlayPCM(&e, 0x380, 0x1000, SOUND_PCM_CH2, false));
  assert(lastPacked && (uintptr_t)lastData == 0x307FC0 && lastSize == 0x1000);
  assert(portSfxPlayPCM(&e, 0x3C0, 0x1000, SOUND_PCM_CH2, false));
  assert(lastPacked && (uintptr_t)lastData == 0x307FC0 && lastSize == 0x1040);
  e.vq = 0; lastPacked = false;
  assert(portSfxAddress(&e, 0x10) == 0x307E10);
  assert(portSfxPlayPCM(&e, 0x300, 0x1000, SOUND_PCM_CH2, false));
  assert(!lastPacked && (uintptr_t)lastData == 0x308100 && lastSize == 0x1000);
  // a loop goes back to code 0xC0: the descriptor holds the address / 256 with its bits 6-7 on top
  PortSfx l = {.data=(const u8 *)(uintptr_t)0x307E00, .size=0x2000, .loop_offset=0x180, .half=1, .loop=1,
               .ambience=1, .vq=1, .page=5};
  portSfxPlaying[0] = portSfxPlaying[2] = 0xffff;
  portSfxPlaying[1] = 1;
  portSfxReload[1] = &l;
  zram[0x100] = 0; zram[0x102] = 1 << SOUND_PCM_CH3; zram[0x160] = 0;
  portServiceSfx();
  const u8 *descriptor = zram + 0x1C00 + 0x1F4 + 4 * SOUND_PCM_CH3;
  assert(!portSfxReload[1] && descriptor[0] == 0x7E && descriptor[1] == (0x30 | 0xC0));
  assert(descriptor[2] == (0x2000 - 0x180) / 32 && descriptor[3] == 0);
  return 0;
}
'''

    def test_the_address_of_a_sample_of_a_coded_sound(self):
        from test_sfx_markers import HARNESS, build_and_run, effects_code
        build_and_run(HARNESS, effects_code(), self.MAIN)


if __name__ == '__main__':
    unittest.main()
