"""The runtime's two PCM mapper windows, with a fake Z80 that holds a page while it sounds.

The same sound-effect code as tests/test_sfx_markers.py, compiled with the windows defined
(docs/rom-layout.md): pages 5-6 are the scene ambiences' window, 7-8 the one-shots'. Either window
is switched only after the slot sounding in it has been stopped and the Z80 has let the page go:
an ambience sounds on until another replaces it, and a one-shot can outlast the sound that follows
it where the packing had to cut the chain of sounds that follow one another (scripts/pcm_banks.py).

A whole run waits a few times (`port_pcm_quiesce` was 2 over the way of the television of Otogirisou
on 2026-12-08; 11 over the early-solution route once the packing took fewer pages on 2026-12-09), so
this is what says the wait works.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_sfx_markers import HARNESS, build_and_run, effects_code  # noqa: E402

BANKS = r'''
#define PORT_AMB_BANK_FIRST 5
#define PORT_AMB_BANK_PAGES 2
#define PORT_AMB_BANK_REGISTER 0xA130FB
#define PORT_PCM_BANK_FIRST 7
#define PORT_PCM_BANK_PAGES 2
#define PORT_PCM_BANK_REGISTER 0xA130FD
typedef volatile u16 vu16;
// The channels the Z80 still reads a sample for; the test says when it lets go.
static u16 soundingMask;
bool XGM2_isPlayingPCM(u16 mask) { return (soundingMask & mask) != 0; }
'''

# The page registers are not memory here, so the test counts the writes instead of making them.
COUNT_WRITES = r'''
static unsigned pageWrites[2]; static u8 pageWritten[2];
#define PORT_PCM_WINDOW(reg) ((reg) == PORT_AMB_BANK_REGISTER ? 0 : 1)
#define PORT_PCM_WRITE(reg, page) (pageWrites[PORT_PCM_WINDOW(reg)]++, \
                                   pageWritten[PORT_PCM_WINDOW(reg)] = (u8)(page))
'''

WINDOWS = BANKS + COUNT_WRITES

MAIN = r'''
#define AMB portSfxChannel[1]
#define ONE portSfxChannel[0]

int main(void) {
 vtimer = 100;
 // No window holds a page it knows of at boot (pcmForgetPages), so the first ambience writes.
 portPlaySfxNow(1, false);
 assert(portSfxPlaying[1] == 1 && pageWrites[0] == 1 && pageWritten[0] == 5 && port_pcm_switch == 1);
 soundingMask = 1 << AMB;

 // Another sound of the same page: no switch, no wait, whatever is sounding.
 portPlaySfxNow(2, false);
 assert(portSfxPlaying[1] == 2 && pageWrites[0] == 1 && port_pcm_quiesce == 0);

 // One from the other page while the Z80 still reads this one: the slot is stopped and the play
 // comes back a frame later, leaving the window alone until the Z80 has let the page go.
 unsigned stops = pcmStops;
 portPlaySfxNow(3, false);
 assert(portSfxPlaying[1] == 2 && portSfxDeferId[1] == 3);
 assert(port_pcm_quiesce == 1 && pcmStops == stops + 1 && pageWrites[0] == 1);
 vtimer++; portServiceSfx();
 assert(portSfxPlaying[1] == 2 && port_pcm_quiesce == 2);     // still sounding: wait again
 soundingMask = 0;
 vtimer++; portServiceSfx();
 assert(portSfxPlaying[1] == 3 && pageWrites[0] == 2 && pageWritten[0] == 6);
 assert(port_pcm_switch == 2 && port_pcm_cut == 0);

 // It does not wait for ever: after four frames it gives up, plays, and counts the page it cut.
 soundingMask = 1 << AMB;
 unsigned quiesced = port_pcm_quiesce;
 portPlaySfxNow(1, false);
 for (unsigned i = 0; i < 4; i++) { assert(portSfxPlaying[1] == 3); vtimer++; portServiceSfx(); }
 assert(portSfxPlaying[1] == 1 && port_pcm_quiesce == quiesced + 5);
 assert(pageWritten[0] == 5 && port_pcm_cut == 1);

 // A sound of the fixed area holds no page: it takes its channel out of the windows, so the next
 // switch does not think that channel still reads one of their pages.
 soundingMask = 1 << AMB;
 unsigned writes = pageWrites[0], cut = port_pcm_cut;
 portPlaySfxNow(5, false);
 assert(portSfxPlaying[1] == 5 && pageWrites[0] == writes && port_pcm_quiesce == quiesced + 5);
 portPlaySfxNow(3, false);                    // page 6 again, with nothing of that window sounding
 assert(portSfxPlaying[1] == 3 && pageWrites[0] == writes + 1 && pageWritten[0] == 6);
 assert(port_pcm_cut == cut && port_pcm_quiesce == quiesced + 5);

 // The one-shots' window waits in the same way. It holds no page it knows of either, so its
 // first play writes as well.
 soundingMask = 0;
 quiesced = port_pcm_quiesce;
 portPlaySfxNow(0, false);
 assert(portSfxPlaying[0] == 0 && pageWrites[1] == 1 && pageWritten[1] == 7);
 soundingMask = 1 << ONE;
 curBgmId = 1;                                // so that the next one plays its PCM, not a jingle
 cut = port_pcm_cut;
 stops = pcmStops;
 portPlaySfxNow(6, false);                    // the other page, while the Z80 still reads this one
 assert(portSfxPlaying[0] == 0 && portSfxDeferId[0] == 6);
 assert(port_pcm_quiesce == quiesced + 1 && pcmStops == stops + 1 && pageWrites[1] == 1);
 soundingMask = 0;
 vtimer++; portServiceSfx();
 assert(portSfxPlaying[0] == 6 && pageWrites[1] == 2 && pageWritten[1] == 8);
 assert(port_pcm_cut == cut);                 // nothing was cut (pcm_banks.close_plays)
 assert(pageWrites[0] == writes + 1);         // and the other window was left alone
 return 0;
}
'''

# A console soft reset keeps the table and the cartridge's registers as they are, so the page a
# window remembers can stop being the page it holds (the Extended-SSF build writes the identity
# mapping over the registers at every boot). main() forgets them; this is that.
FORGET = r"""
#define AMB portSfxChannel[1]

int main(void) {
 vtimer = 100;
 portPlaySfxNow(1, false);                    // page 5
 assert(pageWrites[0] == 1 && pageWritten[0] == 5);
 portPlaySfxNow(3, false);                    // page 6
 assert(pageWrites[0] == 2 && pageWritten[0] == 6);
 portPlaySfxNow(7, false);                    // page 6 again: the window holds it, nothing to write
 assert(portSfxPlaying[1] == 7 && pageWrites[0] == 2);

 soundingMask = 1 << AMB;                     // a stale bit too: the reset stops the Z80
 pcmForgetPages();
 portPlaySfxNow(3, false);                    // the same page as before the reset: writes again
 assert(portSfxPlaying[1] == 3 && pageWrites[0] == 3 && pageWritten[0] == 6);
 assert(port_pcm_quiesce == 0 && port_pcm_cut == 0);   // and it neither waits nor cuts
 return 0;
}
"""


# A one-shot held back for its window, and the scene's ambience starting in the same frame (the
# early-solution route does this once the one-shots take three pages, 2026-12-09). The ambience
# used to clear the place the held one-shot waited in, and the one-shot never sounded.
HELD_ACROSS_AN_AMBIENCE = r"""
#define AMB portSfxChannel[1]
#define ONE portSfxChannel[0]

int main(void) {
 vtimer = 100;
 curBgmId = 1;                                // so that 6 plays its PCM, not a jingle
 portPlaySfxNow(0, false);                    // a one-shot of page 7
 soundingMask = 1 << ONE;
 portPlaySfxNow(6, false);                    // one of page 8 while 0 sounds: held back a frame
 assert(portSfxPlaying[0] == 0 && portSfxDeferId[0] == 6 && port_pcm_quiesce == 1);
 portPlaySfxNow(1, false);                    // the scene's ambience, in the same frame
 assert(portSfxPlaying[1] == 1 && portSfxDeferId[0] == 6);
 soundingMask = 1 << AMB;                     // the Z80 has let the one-shot's page go
 vtimer++; portServiceSfx();
 assert(portSfxPlaying[0] == 6 && portSfxPlaying[1] == 1 && pageWritten[1] == 8);
 assert(port_pcm_cut == 0 && portSfxDeferId[0] == 0xFFFF);
 return 0;
}
"""


class PcmWindows(unittest.TestCase):
    def test_both_windows_wait_for_the_z80_before_they_switch(self):
        build_and_run(HARNESS + WINDOWS, effects_code(), MAIN)

    def test_a_held_one_shot_sounds_though_an_ambience_starts_in_its_frame(self):
        build_and_run(HARNESS + WINDOWS, effects_code(), HELD_ACROSS_AN_AMBIENCE)

    def test_a_boot_forgets_the_page_each_window_holds(self):
        build_and_run(HARNESS + WINDOWS, effects_code(), FORGET)

    def test_the_rom_s_own_register_write_compiles(self):
        # Without COUNT_WRITES the code takes main.c's own PORT_PCM_WRITE, the one the ROM has.
        # Nothing runs it here (the registers are not memory), but it is compiled.
        build_and_run(HARNESS + BANKS, effects_code(), 'int main(void) { return 0; }\n')


if __name__ == '__main__':
    unittest.main()
