"""Lower a resolved route to text/background commands; retain unsupported effects explicitly."""
from copy import deepcopy
import hashlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blades  # noqa: E402
import iris_tables  # noqa: E402


# The md_parts names of a song's PCM lines (converter/common/rom_mml.py PCM_PARTS): the YM2612's
# sixth channel is the DAC and "F7" the XGM2 driver's second PCM line.
PCM_PARTS = ('F6', 'F7')
# Starting wind phases measured during the two outdoor blizzard scenes.
SNOW_WIND_PHASES = {(6, 0xC080): 6, (6, 0xC6DA): 36}
# Control bytes for the source name tokens $101B-$101F; novel.c expands them. $101D-$101F are the
# names the culprit's check leaves in the slots of lists 0-2 ($04:9752, profile.c).
NAME_MARKERS = {0x101B: "\x0e", 0x101C: "\x0f", 0x101D: "\x14", 0x101E: "\x15", 0x101F: "\x16"}
CHECK_NAMES = {0x101D: 0, 0x101E: 1, 0x101F: 2}   # name token -> the list whose check wrote it
# The page clear $1025 waits for input with the page cursor after the text
# ($00:AC7F) when text appeared since the last wait. A punctuation wait right
# before it is skipped ($00:A197/$A272); novel.c NVL_PAGEWAIT.
PAGE_WAIT = "\x10"
# The reader comes back from a page clear that waits this many frames after the input that ended the
# wait (CLEAR's argument with CLEAR_FROM_INPUT; main.c holds the next command until then): the input
# in the frame it comes, the page cursor down ($00:AD5D) in 2 frames, and the clear itself ($00:ACFC:
# the text buffer in WRAM $7F:0000-$37FF, then its transfer) in 7. Measured on the source (MesenCE,
# 2026-12-09, a probe at $00:ACBA/$ACC4/$ACE4 over the first 30,000 frames of the fixed route): 65 of
# the 68 clears that waited came back 9 frames after the input (3, whose clear started late in its
# frame, 11). The text after a clear waited about as long on the MD already (it is drawn once the MD's
# own clear is done, about 8 frames for a full page), but the other commands ran at once - a picture
# effect after a clear came 8 frames early (the iris of $0D:D0BA and $0D:DC9E), and so did the sounds.
# A clear that does not wait comes back 7 frames after the reader reached it, but the MD shares no
# frame with the source there to count from (it reaches the clear on its own time): it is not held.
# Held 7 frames from where the MD reached it, the two at the start of the story made the first wait
# 22 frames late instead of 9; counted from the MD's arrival instead of the input, the waited ones came
# a few frames late, as the MD takes the input a few frames before its command loop gets to the clear.
CLEAR_WAIT_FRAMES = 9
CLEAR_FROM_INPUT = 0x8000
NAME_CHECKS = {0x20: 0, 0x21: 1, 0x22: 2}   # $103B services that check an entered name, list
# A choice command holds its option count in the low two bits ($00:9AAB: (byte1 & 3) + 2).
# $1050-$1053 and $1054-$1057 differ only in what the engine does with the page afterwards
# ($3F at $00:9E01/$9F0C); whether the options are drawn is decided by the pending answer.
CHOICE_COUNT = {token: (token & 3) + 2 for token in range(0x1050, 0x1058)}
# What may stand between two choices one answer decides: the option's own text marker (choice_ahead).
CHAIN_MARKERS = (0x1015, 0x1016)
GLYPH_DELAY = "\x12"   # then the number of frames per glyph
# The source yields $15EF times after a glyph ($00:A373). At zero it can draw within
# the same frame; our renderer draws at most one glyph each frame. Effect 14 ($00:AED0)
# yields 2 only in the source's title attract demo ($03D9), so use 1 in gameplay.
# $1003-$100C set the display delay $15EF to 0, 1, 2, 3, 4, 12, 24, 36, 48 and 60 ($00:AEC6-$00:AF11).
GLYPH_FRAMES = {13: 1, 14: 1, 15: 2, 16: 3, 17: 4, 18: 12, 19: 24, 20: 36, 21: 48, 22: 60}
# $1019 x puts the pen at x on its line (the source's dots; a line starts at 13): novel.c NVL_PEN_X,
# then x as two bytes of four bits each above 0x40.
PEN_X = "\x13"
# A line wait right before a text choice: the source has the pen at x=16 there
# (its choice labels start at x=16, $00:A5D5); novel.c NVL_CHOICEWAIT.
CHOICE_WAIT = "\x11"


def music_fade_frames(rate, tempo):
    if not 1 <= rate <= 127 or tempo <= 0: raise ValueError("Invalid source fade rate/tempo")
    steps = 8 if rate == 127 else 4096 / rate
    return max(2, min(65535, round(steps * 60 / (0.8 * tempo))))



# A fade whose speed is past the source's table: the step is PORT_FADE_PAST's entry `selector`
# instead of what the table's formula gives (fade_steps.py, main.c configureSourceFade).
FADE_PAST_TABLE = 0x2000
# The working flags a bookmark holds (SAVE_WORK_BYTES, docs/save-format.md), as the source's own
# save block does.
WORKING_FLAGS = 32


def background_fade_arg(token, selector, maximum, past=None):
    # Source $01:8030 table equals floor(32768/(1+6*(127-selector))).
    # $1029 increments the selector and returns before completion; $102A
    # keeps the selector and requests the asynchronous fade-out variant.
    if token == 0x1029:
        selector += 1
    if not 0 <= selector or not 0 <= maximum <= 31:
        raise ValueError('Invalid source background fade parameter')
    if selector > 127:
        # Past its table the source reads the word that lies there and fades by it all the same
        # ($1029 127 one past it, $1028 227 on the way $0C:F00C B): the conversion carries those
        # words (fade_steps.py) and the command names one by its place among them.
        slot = (past or {}).get(selector)
        if slot is None:
            raise ValueError(f'No step for the fade speed {selector}, which is past the source table')
        selector = FADE_PAST_TABLE | slot
    return 0x4000 | (0x8000 if token in (0x1029, 0x102A) else 0) | maximum << 7 | selector


# The commands whose own arguments can ask for something the build has no code for, even where the
# ways already carry the command. A fade speed was one until 2026-12-10: the runtime worked the step
# out with the table's formula, which only holds for an index in the table, so a way that named one
# past it (`$1028 227` at $0C:F0A8, on the way `$0C:F00C` B of the cipher story) stopped a build the
# survey had called ready. The conversion now carries the word the source reads there (fade_steps.py),
# so any index the source can read is one the port shows.
BACKGROUND_FADES = (0x1026, 0x1028, 0x1029, 0x102A)


def argument_refusal(token, args):
    """Why the compiler would refuse these arguments, or None if it would take them.

    `way_survey` asks this of every command a way names, so that what stops a build is reported
    before the build instead of by it."""
    return None


RED_DELAY = 22      # picture effect $0E: frames from the input to its first red (MesenCE, 2026-11-24)
NO_TINT = 0xFFFF    # PORT_SIL_COLOR: the default inks; else the BGR15 color that $103C-$103E subtract
# Picture effects that subtract the flashback vignette, and their overlay variant
# (converter/md/build_route_backgrounds.py VIGNETTE_EFFECTS).
VIGNETTE_EFFECTS = {11: 0, 55: 1}
# $1E closes the picture with two blades, $14 opens the next one with them (scripts/blades.py).
BLADES_CLOSE, BLADES_OPEN = 30, 20
# $18 closes the picture from both sides to a vertical line in the middle, 8 dots a side a frame
# ($03:B168: window 1 from n to 255 - n, n = 0, 8, ... 120; the text stays); $17 opens the next
# picture the other way ($03:B117). 16 frames each. PORT_SLIT: SLIT_OPENS | the frames from the
# background command to the first opening frame (58 puts it on the source's frame in the cipher
# story, side by side 2026-11-26), else the frames from the command to the first closing frame.
# $2E ($03:B163) is the same routine as $18 with three dots a side a frame instead of eight, so it
# closes in 43 frames instead of 16. PORT_SLIT carries the dots in bits 8-14 (main.c gSlitStep).
SLIT_CLOSE, SLIT_OPEN, SLIT_CLOSE_SLOW = 24, 23, 46
SLIT_DOTS = {SLIT_CLOSE: 8, SLIT_CLOSE_SLOW: 3}
# $2D ($03:B112) is $17's own routine entered three dots a frame instead of eight: it loads #$0003
# and branches over the #$0008 at $03:B117 ($2E and $18 are the same pair for the close). So the
# dots of an open come from the command, as the close's do, and PORT_SLIT carries them.
SLIT_OPEN_SLOW = 45
SLIT_OPEN_DOTS = {SLIT_OPEN: 8, SLIT_OPEN_SLOW: 3}
SLIT_OPENS, SLIT_OPEN_DELAY, SLIT_CLOSE_DELAY = 0x8000, 58, 6
# $1C closes the picture to a horizontal line in the middle and $1B opens the next one from it
# ($03:AF06 and $03:AF80, converter/common/slit_band.py). The source's window hides the lines of its
# eased table at the top and at the bottom; the runtime reads the table itself (PORT_BAND_CLOSE,
# PORT_BAND_OPEN) and hides whole cell rows. PORT_BAND: BAND_OPENS | the frames from the command.
BAND_CLOSE, BAND_OPEN = 28, 27
BAND_OPENS, BAND_OPEN_DELAY, BAND_CLOSE_DELAY = 0x8000, SLIT_OPEN_DELAY, SLIT_CLOSE_DELAY
# $05 ($03:A3EE): the picture squeezes to the middle line, two frames a step, and ends black.
SQUEEZE = 5
# $2C ($03:9051): the picture and the overlay $1037 put on BG2 alternate every frame until $103A 0
# (converter/md/build_route_backgrounds.py overlay_pairs; PORT_BLINK 1 / 0).
BLINK = 44
# $35 ($03:8FF0): the same two layers, but for a fixed stutter of its own. The handler turns BG2 off,
# then runs 21 passes (LDX #0 ... CPX #$0015) of "wait a frame, then show the overlay if X & 4" - so
# four frames of the picture, four of the overlay - and its tail ($03:9044) leaves BG2 on. Nothing
# cancels it. PORT_BLINK carries the two numbers the ROM's code holds: the frames in bits 8 and up
# and the mask below them, which is 0 for the blink that runs until $103A 0.
BLINK_ONCE, BLINK_ONCE_FRAMES, BLINK_ONCE_MASK = 53, 21, 4
# Engine services $11 ($00:9080) and $12 ($00:909B): BG2 on and off, which shows and hides the
# overlay $1037 put there, over this picture and the ones that load until $12 (PORT_OVERLAY 1 / 0).
OVERLAY_ON, OVERLAY_OFF = 17, 18
# Engine services $2C ($00:90BC) and $2D ($00:90D3): BG2 comes on at every background transition
# from now on ($091A bit 2, read by the fade in at $01:D18F) until $2D. The Mega Drive's
# PORT_OVERLAY keeps the overlay over the pictures that load as well, so these are the same op as
# $11 and $12 - a way that uses both ($11 to turn BG2 on now and $2C to keep it on) emits it twice.
OVERLAY_KEEP, OVERLAY_DROP = 44, 45
# $2F ($03:A46F): the television goes off - the picture squeezes to a line and closes to a point
# between the window's edges, brightening as it goes, and the screen ends black with BG1 off
# (converter/md/television.py; PORT_TV_OFF).
TV_OFF = 47
# $0F ($03:A135): the static between the television's channels. The handler fills BG1's map with
# sixteen noise tiles it builds in WRAM, turns BG1 on and then flips bits of those tiles and shuffles
# their colours every frame until $103A 0 cancels it (converter/md/television.py; PORT_STATIC 1 / 0).
# It is not the picture coming back: the picture returns with the next transition.
STATIC = 15
# $0C closes the picture with the round iris, $0D opens the next one with it (scripts/iris_tables.py):
# PORT_IRIS 0 or OPEN. The runtime makes the frames from the picture and people on the screen.
IRIS_CLOSE, IRIS_OPEN = 12, 13
# $103F n: the pictures loaded after it fade in to step n of 31 of their colors, from black (the
# source's morph $01:D1A5). 30 is the usual step, from the start of the story: the MD shows it as
# its full colors and darkens only below it (PORT_MORPH, the step).
MORPH_FULL = 30
# $2A: the picture waves sideways line by line until $103A 0 (PORT_WAVE 1 / 0).
WAVE = 42
# $1D: a dark red texture that random walkers draw, with the loaded people on it as black, until
# $103A 0 (PORT_NOISE: the scene's number, then PORT_NOISE_SIL for each person; 0 stops it).
# Measured on the source: the texture starts to fade in 119-140 frames after the input.
NOISE = 29
NOISE_DELAY = 121
# $4C moves the people to BG2 (nothing shows) and $4E sinks them out at the bottom: the MD slides them
# down as sprites (collapse.py; PORT_COLLAPSE n shows the n-th, then the people go, then 0 runs it).
COLLAPSE_PREPARE, COLLAPSE = 76, 78
# $16 ($03:C14E): the picture washes out to near white and comes back, the figures left on the white
# (the source fills only the first 120 of its 256 colours with the target). PORT_WHITEOUT in main.c.
WHITEOUT = 22
# $12 ($03:C6FF): the people on the screen take a gold tint and keep it. The source adds a fixed
# colour to them through its colour window (measured on its own run of the command: the figure's
# black goes to (82,74,8) and its brightest pixels to (181,173,115), so about (+100,+90,+10) of 255).
# The Mega Drive gives its figures a colour through their reserved inks, so the effect is that
# colour: $7C00 subtracts all of the blue, which leaves red and green leading and the inks a gold
# ramp (main.c silInk: 73, 109 and 146 of 255 in red and green, none in blue).
SIL_GOLD, GOLD_TINT = 18, 0x7C00
# $3A ($03:B6AC): red bands sweep out from the middle of the screen, fill it and go out black
# (PORT_RED_WIPE in main.c). The screen is black under it on the ways so far.
RED_WIPE = 58
# $3F ($03:8A0A): the earthquake. The handler puts the next pair of the ROM's table into BG1's and
# BG2's scroll every frame - the picture and the people, not BG3's text - and goes back to the first
# pair after the one whose first word is $8000, so the table repeats until $103A 0. A window masks
# the strip the scroll uncovers (converter/md/shake.py; PORT_SHAKE 1 / 0).
SHAKE = 0x3F
# $21 ($03:8AF5) the car's shake and $4F ($03:8BEB) a fine tremble: the same walk of a table of
# pairs, each into the scroll of the planes its own handler writes ($21 only BG1, $4F only BG2, the
# earthquake both). The car's table holds a short shake and a long one it reaches at no fixed
# interval (converter/md/shake.py). $33 ($03:8BA3) raises the flag their loops read every pass, so
# it stops them where no $103A 0 comes.
# $34 ($03:8A82) is the earthquake's table walked once: a single tremor beside the text, which ends
# itself and is over by the next page, so it is no part of the scene a page resumes with.
ONE_SHOT_SHAKE = 0x34
SHAKES = (0x21, ONE_SHOT_SHAKE, SHAKE, 0x4F)
SHAKE_STOP = 0x33
# $40 ($03:8F9B): the screen flashes white at random intervals until $103A 0. The handler waits
# (rand & $3F) + 8 frames ($03:BAB1 is the source's random), writes white ($7FFF) over the backdrop
# and over 120 colours from colour 8 ($03:BCB2 fills $F0 bytes from $0110) for a single frame, puts
# them back ($03:C04C) and waits again. The colours above its 120 it leaves alone, as the whiteouts
# do - the text's among them - which is why the text stays readable through the flashes
# (PORT_FLASHES 1 / 0: the MD whitens every colour but the text's inks, as the whiteout does).
FLASHES = 0x40
# $31 ($03:8EFF): the screen strobes between the dark the handler fills and that white, to a table of
# frame counts the ROM holds, until $103A 0 (converter/md/flashes.py, main.c's PORT_FLASHES_STROBE).
STROBE, STROBE_MODE = 0x31, 2
# $15 ($03:C108): the same whiteout as $16 taken slowly and held. Both run the source's two ramps
# ($03:C7DC towards the target and $03:C883 back, an accumulator that takes a step a frame until it
# carries or borrows), but $15 steps $0800 out, waits 180 frames at the full white ($03:BEBC) and
# steps $0400 back, where $16 steps $4000 and $6000 - 32, 180 and 64 frames against 4 and 2. That is
# too long to hold the page: the way shows two pages of text over it and ends it with $103A 0, so the
# MD runs it frame by frame (PORT_WHITEOUT 1) instead of in the command, and
# $16 keeps the command it is done inside (PORT_WHITEOUT 0). It ends by itself after its ramps and
# hold, as the source's task does, so the $103A 0 further along the way has nothing of it left to
# stop and the page's scene does not carry it. converter/md/whiteout.py reads the three numbers of
# each from the ROM.
WHITEOUT_SLOW = 0x15
# $3B ($03:D8C3): the picture is drawn into the middle of the screen. The handler scatters 128 dots
# over it, each one the colour of the picture's own pixel under it, and every frame moves each dot a
# sixteenth of its distance towards a point that wobbles around the middle of the screen, and as far
# again at a right angle, so the dots spiral in rather than fall straight. A dot that arrives is
# scattered again near an edge of the screen for the first 120 frames and retired after that, so the
# effect ends by itself once the last one has arrived (about three seconds) and the text goes on
# under it. converter/md/swirl.py reads the motion, the wobble and the dots themselves from the ROM
# (PORT_SWIRL 1; the $103A 0 later on the way stops one still running).
SWIRL = 0x3B
# $30 ($03:D2D3): the guest room's curtains flap and the snow blows in through the window until
# $103A 0. The handler swaps the tiles of the curtains' cells from its table ($03:D575) and moves
# 88 grains with the ROM's motion lists ($03:D5C4, $03:D84A), drawing the right curtain over them
# again ($03:D49C). The MD swaps the cells' own VRAM tiles and shows 60 of the grains as sprites
# (main.c curtainTick; PORT_CURTAIN 1 / 0). The picture whose cells flap is PORT_CURTAIN_BG
# (build_route_backgrounds.curtain_backgrounds), and loading it is not what runs the effect: the way
# behind the fifth later-play gate shows that room in the earthquake with its curtains still.
CURTAIN = 0x30
# $38 ($03:DBB4) and $39 ($03:DBAC): the storm. $38 runs the forest's snow ($09) on the black screen
# the fade-out before it made, with brighter palettes of its own ($03:E191 over the grains' $03:E181
# and $03:E1C1 over the flakes' $03:E1A1) that it fades up from black over $FFFF/$0600 = 43 frames
# ($03:C828), and holds the page in a loop of its own until $39 raises $5D40. $39 is that one word:
# the snow's own teardown ($03:DC92) then takes it down and frees the people. Measured on the source
# (the way at $0C:CC22 taking $0C:CC04's B, from the bookmark of that page): the picture faded out
# over 20 frames, the screen stood black for 26, the snow came up over 42 and fell for 239, and the
# $103A 0 after the $39 at $0C:CC72 took it down in a single frame, before the next picture.
SNOW_STORM, SNOW_STORM_END = 0x38, 0x39
END_GLYPH = 75             # picture effect $4B: 「終」 (end_glyph_tables.py)
# Picture effects $50 ($03:85FD) and $51 ($03:8602) are the same routine with a different buffer
# length: the text layer's WRAM buffer is masked two pixels of every 8x8 tile at a time (32 steps,
# end_glyph_tables.py), over $2C00 bytes for $50 and $3800 for $51. The buffer holds 2bpp tiles of
# 16 bytes, so that is 704 tiles (rows 0-21, where the text is) against 896 (rows 0-27, the whole
# plane, so the 「終」 glyph of rows 22-25 goes with the text). The Mega Drive's glyph is a sprite,
# which the argument tells PORT_TEXT_DISSOLVE to take along.
TEXT_DISSOLVE, TEXT_DISSOLVE_ALL = 80, 81
# Picture effects that ask the source to free every person ($03:AA3B sets $1684): the squeeze, the
# stretch, the shutter, the scanline waves and $4C. The source frees them ($00:B0C4, $02:8259) just
# before the next person's load ($102B-$1033) or background transition ($1027, $1029), not at a
# fade-out ($1028, $102A). The person loaded after the shutter then finds its graphics blocks free.
RESET_PEOPLE_EFFECTS = {0x04, 0x05, 0x06, 0x07, 0x13, 0x26, 0x29, 0x2A, 0x2B, 0x4C, SNOW_STORM}


def morph_lut(step):
    """MD component level (0-7) -> its level at the morph step: the displayed value (BlastEM's
    DAC levels) times step/31, to the nearest level."""
    levels = (0, 49, 87, 119, 146, 174, 206, 255)
    return [min(range(8), key=lambda d: abs(levels[d] - levels[c] * step / 31)) for c in range(8)]


# A blind (speed 80) on the source, measured on the route's 44 blinds (MesenCE, 2026-11-22):
# eight phases three frames apart, phase k the lines with y % 8 == k. The first comes two
# frames after a free, and after a load once the graphics are unpacked: 9, 16-18, 22-26
# and 30-33 frames for one to four graphics blocks. The script waits for the blind and
# goes on two frames after its last phase (main.c silBlindBusy).
BLIND_PHASE_FRAMES = 3

# How far past its merge a branch may run on in the route's events before its state (text on the
# page, picture, people, sounds) is the route's, so that it can jump into the route's code.
BRANCH_SYNC_EVENTS = 4000


SWAP_PASS_FRAMES = 13


def blind_arg(load_slots=None):
    """PORT_SIL_BLIND: frames to the first phase << 8 | frames between phases."""
    start = 2 if load_slots is None else round(1.5 + 7.6 * load_slots)
    return start << 8 | BLIND_PHASE_FRAMES


def branch_context(route, branch, copy=0):
    """The resume context of a branch, from the source choices and options that lead to it only.

    `copy`: which copy of the branch's code this is. A choice that several ways walk in states of
    their own has the branch compiled once per state (2026-12-07), and the pages of those copies are
    different pages at the same source cursor, so each copy needs a context of its own."""
    way = []
    while True:
        # 'p<flag>': the other side of a condition on a persistent flag (extract_route.way_step)
        step = f"p{branch['condition']['flag']}" if branch.get('condition') else branch['option']
        way.append(f"{','.join(map(str, branch['choice']['cursor']))}:{step}")
        if branch.get('parent') is None:
            break
        branch = route['branches'][branch['parent']]
    text = '/'.join(reversed(way)) + (f'#{copy}' if copy else '')
    return 0x80000000 | int.from_bytes(hashlib.sha256(text.encode()).digest()[:4], 'big')


def fade_past_slots(backgrounds):
    """{the source table index a way names past the table: its place in PORT_FADE_PAST}."""
    return {index: slot for slot, (index, _) in enumerate(backgrounds.get('fade_steps') or [])}


def boot_program(boot, backgrounds, ops):
    """Ops for the power-on launcher (route['boot']) up to engine service $02, the title.

    The source shows the copyright picture here: BGTRANS fades it in, the CPU
    sound command $01 n holds it for n frames, BGTRANS_PARAM fades it out and
    SYNCWAIT n waits n x 10 frames. Sound selections and the other engine
    services change nothing on screen. See docs/boot-sequence.md.
    """
    mapping = {e['sfc_id']: e['md_id'] for e in backgrounds['resources'] if 'sfc_id' in e}
    fade_max = {e['md_id']: e.get('source_fade_max', 31) for e in backgrounds['resources']}
    past = fade_past_slots(backgrounds)
    program, picture = [], None
    for event in boot['events']:
        token = event.get('token')
        args = [a['value'] for a in event.get('arguments', [])]
        if token == 0x1027:
            picture = mapping[args[1]]
            program += [ops['BG'], picture, ops['FADEIN'],
                        background_fade_arg(token, args[0], fade_max[picture], past)]
        elif token == 0x1028:
            if picture is None:
                raise ValueError('Launcher fades out before a picture')
            program += [ops['FADEOUT'], background_fade_arg(token, args[0], max(0, fade_max[picture] - 1), past)]
        elif token == 0x104E:
            program += [ops['WAIT'], args[0]]
        elif token == 0x1000:
            program += [ops['WAIT'], 10 * args[0]]
        elif token == 0x103B and args and args[0] == 2:
            return program
    raise ValueError('The power-on launcher does not reach the title')


# Commands the compiler leaves out on purpose, by token and, where it matters, first argument:
# why nothing is lost. With `strict`, any other command it has no code for stops the build, so a
# command new to a way is seen when the way is added and not in a recording afterwards.
LEFT_OUT = {
    0x1015: 'puts the last argument into the palette override\'s blue again ($00:B405): no change on the ways so far',
    0x1017: 'keeps the state for the restart from a chapter (state service $29); there is no such restart here',
    0x1018: 'the page break a way ends at',
    0x103A: {0: 'ends an effect; the effects here end by themselves'},
    0x103B: {7: 'waits for the pending effect; the effects here are done when their command returns',
             # Every name check is read by name_check and carried in PORT_CULPRIT's argument, so the
             # table is built from NAME_CHECKS and cannot fall behind it (ending 4 asks with $20
             # where the fixed route asks with $21).
             **{service: f'checks the culprit\'s name with list {index} '
                         '(name_check puts it in PORT_CULPRIT)'
                for service, index in NAME_CHECKS.items()},
             38: 'cleans up after an effect',
             # $28 ($00:8EB0) runs state service $2B ($04:9E20) and $29 ($00:8EB4) state service
             # $2A ($04:9E19): the pair sets and clears bit 3 of the byte the source keeps through a
             # reset ($70:0005), and $2B also marks $70:000F's bit 7, the source's own bookmark
             # housekeeping. Nothing in the ROM reads bit 3 - no engine service reaches the state
             # service that reads the byte ($1C) - and the port keeps its own bookmarks
             # (docs/save-format.md), so neither changes anything here.
             40: 'clears bit 3 of the save byte the source keeps, and marks its bookmark byte',
             41: 'sets that bit 3: the pair marks the source\'s own save, not the screen'},
    0x1040: 'chooses the sound slots of the next commands; no sound of its own',
    0x1041: {22: 'sound 22 is silent on the source'},
    # A song that is sounding and does have markers: the source's wait ends at the next marker or at
    # the fade-out running over it, whichever comes first, so it has no measured length (docs/music.md).
    # A marker of a song that is not sounding at all needs no entry here: `extract` answers it from the
    # way's own state, since $1046 on a stopped sound returns at once.
    0x1046: {45: 'the marker of a song that is fading out; the source\'s wait ends at the fade',
             68: 'as 45',
             # The way of $0B:C4EC starts the ambience 145, sends it selector 9 and reads it at
             # $0B:C97E. Its sequence (124) raises no marker at all, so the read can only end where
             # the driver finds no slot playing it, and on the source it ends at once: the engine
             # enters the handler and returns in the same frame (frame 4215 of a run from the
             # bookmark of the page before, measured with scripts/mesen/sfc_audio_commands.lua).
             # The ROM's driver, asked the same thing with the sound alone, keeps answering zero
             # for 90 s, so the measurement on the driver cannot stand in for this read.
             145: 'its sequence raises no marker and the source\'s read answers in the frame it '
                  'enters: the driver has no slot playing it any more'},
    0x104D: 'keeps sound data resident: no sound (docs/branches.md)',
    0x104E: 'keeps sound data resident: no sound (docs/branches.md)',
    0x104F: 'frees resident sound data: no sound (docs/branches.md)',
}


def instruction_of(pc, program):
    """A word index as a program counter: the number of the instruction that starts at that word.

    A program counter counts **instructions**, not words. Every instruction is an (op, arg) pair, so
    every counter is even and halving one loses nothing - and a jump's argument is a single word, so
    counting instructions is what lets it reach the whole program instead of its first 65,536 words
    (docs/rom-layout.md). The compiler and everything that follows the program afterwards
    (`rom_banks`, `pcm_banks`) work in words; this and `by_instruction` are where they turn, on the
    way into the ROM. The runtime shifts one back (`main.c`: `NVL_OP_GOTO`, `portBoot`).
    """
    if pc % 2 or pc > len(program):
        raise ValueError(f'The word {pc} is no instruction of a {len(program)}-word program')
    return pc // 2


def by_instruction(program, ops):
    """The program with every jump's argument turned from a word index into an instruction number."""
    out = list(program)
    for at in range(0, len(out), 2):
        if out[at] == ops['GOTO']:
            out[at + 1] = instruction_of(out[at + 1], program)
    return out


def not_left_out(deferred):
    """The commands without code that LEFT_OUT does not list."""
    out = []
    for item in deferred:
        known = LEFT_OUT.get(item['token'])
        first = item['arguments'][0].get('value') if item.get('arguments') else None
        if known is None or isinstance(known, dict) and first not in known:
            out.append(item)
    return out


def extract(route, backgrounds, ops, punctuation, key, silhouettes=None, audio=None, strict=False,
            profile=None):
    current_effects = {}
    sfx_released = {}                   # a sound the way ended with a $1047 selector, by its control
    mapping = {e['sfc_id']: e['md_id'] for e in backgrounds['resources'] if 'sfc_id' in e}
    fade_past = fade_past_slots(backgrounds)
    # The flashback lens of a picture: its number in the lens data (converter/md/background_lens.py).
    lens_numbers = {(e['sfc_id'], e['variant']): n + 1 for n, e in enumerate(backgrounds.get('lenses', []))}
    # The shakes of the picture whose tables the data carries, in the order PORT_SHAKE names them
    # (compile_port sorts the same ids, so a shake's place here is the table the runtime walks).
    shakes = sorted(int(effect) for effect in (backgrounds.get('shake') or {}))
    shake_data = {int(effect): spec for effect, spec in (backgrounds.get('shake') or {}).items()}
    shaking = None                      # the shake running now, for the wind its own end leaves
    # Which table of the snow's wind each of $103A $47-$4A chooses (converter/common/snow_wind.py).
    winds = {int(effect): number
             for effect, number in ((backgrounds.get('snow_winds') or {}).get('effects') or {}).items()}
    vignette = None
    blades_open = False                 # $14: the next background opens with the blades
    iris_open = False                   # $0D: the next background opens with the iris
    slit_open = 0                       # $17, $2D: the dots a frame the next background opens at
    band_open = False                   # $1B: and from a horizontal one
    morph = MORPH_FULL                  # $103F: the step the next backgrounds fade in to
    noise_scenes = 0                    # PORT_NOISE scenes so far
    noise_people = []                   # raw IDs the red noise took (hidden after it; noise_end)
    collapses = 0                       # PORT_COLLAPSE people so far
    fade_max = {e['md_id']: e.get('source_fade_max', 31) for e in backgrounds['resources']}
    fade_luma_max = {e['md_id']: e.get('source_fade_luma_max', fade_max[e['md_id']]) for e in backgrounds['resources']}
    luma_black = {e['md_id'] for e in backgrounds['resources'] if e.get('source_luma_black')}
    # Load latency of individual commands that differ from the per-background value.
    command_load = backgrounds.get('command_load_frames', {})
    # Frames from the last input to each fade's first step on the source; "#n" for a command's
    # n-th run on the route (data/config/background-transition-timing.json "from_input").
    from_input = backgrounds.get('from_input_frames', {})
    effect_frames = backgrounds.get('effect_fade_frames', {})
    fade_runs = {}
    delay_misses = []                   # fades the table has no measurement for (reported below)
    delay_hits = 0

    def input_delay(event):
        nonlocal delay_hits
        lorom = event['source_ready_cursor'].get('lorom')
        if lorom is None: return
        fade_runs[lorom] = fade_runs.get(lorom, 0) + 1
        key = lorom if fade_runs[lorom] == 1 else f'{lorom}#{fade_runs[lorom]}'
        if key not in from_input:
            # Unmeasured: the fade then starts as soon as the picture is ready, which can be
            # earlier than the source's own first step. kamaitachi-ops measures a way's commands
            # with scripts/measure_fade_timing.py; a "#n" key needs a run that reaches that pass.
            delay_misses.append(key)
            return
        delay_hits += 1
        frames = from_input[key]
        # null: the fade was measured and has no palette step to wait for (the screen is black
        # already, or the cut is instant), so the MD fades where it reaches the command.
        if frames is None: return
        if not 0 <= frames < 0x8000: raise ValueError('Invalid fade timing')
        emit('PORT_INPUT_DELAY', frames)
    music = {int(k): v for k,v in (audio or {}).get('bgm', {}).items()}
    rom_songs = (audio or {}).get('rom_songs', {})

    def pcm_only_samples(song):
        """The ROM samples a song would lose while a layered ambience holds the music's PCM channel.

        A layer plays on the music's own PCM channel (slot 2) at the highest priority, so the song's
        PCM lines ("F6", the DAC, and "F7", the driver's second PCM line) go unheard while it runs.
        A sample another part of the song plays as well is still heard there (the two hi-hats of 305
        are on the PSG's noise beside the DAC, "drums_on"), so only a sample that nothing else plays
        is really lost, and the build stops for that one.
        """
        parts = (rom_songs.get(str(song)) or {}).get('md_parts') or {}
        elsewhere = {s for name, samples in parts.items() if name not in PCM_PARTS for s in samples}
        return sorted({s for name, samples in parts.items() if name in PCM_PARTS for s in samples}
                      - elsewhere)
    # $1046 on a sound: the frames from its start to each marker (music table "bgm_markers"), and how many
    # markers the way has read since the sound started. The source's marker is sequence event $E1, which
    # raises the sound slot's counter at $03EF+slot; $1046 reads that counter and clears it, so a sound
    # started again is read from its first marker again. A sequence without an $E1 (22 and 49) has one
    # entry: the wait then ends with the sound itself (docs/music.md).
    # Engine services $23/$27 (converter/common/option_rows.py): the rows the source draws by itself
    # and the cursor it wanders over them. The profile carries both, read from the ROM, so the
    # command's argument here is the entry of the runtime's tables (compile_port.py).
    # The picture-overlay pairs the conversion converted (build_route_backgrounds.overlay_pairs):
    # the $1037 names its overlay in PORT_OVERLAY's upper bits, and the page's own record carries
    # it as well (`overlay_id`), so a resume of a picture that holds more than one pair knows which.
    overlay_pairs = {entry['overlay'] for entry in (backgrounds or {}).get('overlays', ())}
    option_services = [entry['service'] for entry in (profile or {}).get('option_rows', {}).get('services', [])]
    song_markers = {int(k): v for k, v in (audio or {}).get('bgm_markers', {}).items()}
    song_marker_reads = {}
    # The songs whose sequence has no marker at all (converter/md/build_route_sfx.py, from the ROM): a
    # $1046 on one of them waits for the sound to end, which is what the $1044 before it does to it.
    markerless = set((audio or {}).get('markerless_songs', ()))
    # $1048 [control, sound] starts a song at the selector that the control sets (music table "selections").
    selections = {(e['control'], e['logical']): e['song'] for e in (audio or {}).get('selections', [])}
    # A song played in parts (music table "sections"): its intro first, then $1047 [control, logical] goes
    # on to the next part where a pass of the intro ends.
    sections = {e['logical']: (index, e) for index, e in enumerate((audio or {}).get('sections', []))}
    sound_effects = {e["logical_id"]: e for e in (audio or {}).get("sfx", [])}
    effects_by_id = {effect['md_id']: effect for effect in sound_effects.values()}
    active_ambience = None
    active_sound = None
    # The song a $1044 faded out, until another song starts: its $1046 waits for the fade's end.
    fading_song = None
    # The rate each $1044 faded a sound effect with, until the sound is played again: a $1046 on a
    # sound whose sequence raises no marker waits for that fade to reach zero (docs/music.md).
    fading_sfx = {}
    if (silhouettes or {}).get('format') == 'kamaitachi-md-silhouettes':
        if silhouettes.get('version', 0) < 2 or any('allocation_slots' not in r for r in silhouettes['resources']):
            raise ValueError('Stale silhouette allocation metadata: rebuild source assets')
    sil_map = {e['sfc_id']: e for e in (silhouettes or {}).get('resources', [])}
    pending_sil, black, active_controls = [], False, {}
    # The program position of an asynchronous fade-out ($102A) that the next text runs under: a resume
    # there shows the picture and runs the fade again, as the source still shows it fading.
    fade_resume = None
    # The program position of a later play's gate (PORT_IF_FLAG) the page's text comes after: the
    # source saves the page at its clear, before the gate, so a resume there has to read the gate
    # again and take the way where the bookmark's flag is set (2026-12-05, the way at $06:9488).
    gate_resume = None
    # The gates the page being written is to be the resume of: more than one where conditions stand
    # in a row ($08:B154's working 16 and $08:B15A's persistent 51).
    gate_cursors = []
    overlay_fade_max = 0
    picture_effect = None
    palette_full = False
    silhouette_slots = [None] * 4
    people_reset = False                # a picture effect asked to free every person (source $1684)
    # The mode the snow's own loop watches ($1CF2). $103A 8/9 put it up, $24 takes it down and
    # $25 puts it back; only a fade-out that finds it up ends the snow (see the fade-out below).
    snow_mode = 0
    # $103C-$103E: the color for the next person loaded, and those of the people loaded. The inks of
    # the picture change with them (PORT_SIL_COLOR); the picture has one conversion.
    next_tint, sil_tints = None, {}
    pages, deferred, program, pcs = [], [], [], []
    # Where each later play's gate stands, for whoever has to start a run on the way it opens
    # (kamaitachi-ops check_branches.py): cursor -> the page to resume at, which is the page the
    # gate is inside (its own resume reads the gate again, `gate_resume` below) or, when no text
    # follows it on that page, the last page before it. The same text can be walked in several
    # states and the gate is compiled once, so this says which copy of the pages leads to the way.
    gate_pages = {}
    scene = dict(overlay_id=0xFFFF, bg=mapping.get(1, 0), bgm=0xFFFF if audio else 3, snow=0, silhouettes=[], ambience=0xFFFF, ambience_layer=0xFFFF, bgm_level=128, text_y=0xFFFF, palette_mode=0, chapter=0, chapter_number=0, sil_color=NO_TINT, lens=0, morph=0, wave=0, noise=0, shake=0, wind=0, flashes=0, swirl=0, curtain=0, blink=0, static=0, black=0, red=0, overlay=0, overlay_later=0,
                 overlay_next=0, overlay_once=0, alone=0)

    # The hidden $1024 blocks hold the chapter titles that the source shows on
    # the bookmarks; pages after the n-th title belong to chapter n.
    chapters = []
    title_ids = {}   # source cursor of a title -> its place in chapters (the bookmark's chapter)
    program.extend([ops['BG'], scene['bg'], ops['CUT'], 0])
    if not audio: program.extend([ops['BGM'], 3])
    text, runs, sources = '', [], []
    screen_runs = []
    hidden, fresh, quote, suppress = False, True, 0, False
    skip_line_feed = False
    # $103B/7 sets $15F2.0, which skips the next clear's wait.
    skip_clear_wait = False

    def emit(op, arg=0):
        program.extend([ops[op], arg])

    # Pages by resume key. A branch that runs on in code compiled before shows those pages again
    # where a resume restores the same. With another scene (other people, sound) or text the page
    # has a key in the branch's context, and a resume there goes on in the branch.
    page_keys = {}
    context = 1

    def place_page(cursor, fields):
        """The resume key of a page, and the page to show instead when it is there already."""
        page_key = tuple(key(cursor))
        while seq is not events and page_key in page_keys:
            shown = page_keys[page_key]
            if all(pages[shown].get(name) == value for name, value in fields.items()):
                return page_key, shown
            if page_key[0] == context:
                raise ValueError(f'A branch shows two pages at the resume key {page_key}')
            page_key = (context, *page_key[1:])
        return page_key, None

    def stop_shake():
        """What a shake's end leaves of the snow's wind: the forest's again where its exit clears it."""
        nonlocal shaking
        after = shake_data.get(shaking, {}).get('wind_after')
        shaking = None
        if after is not None and scene['wind'] != after:
            scene['wind'] = after
            emit('PORT_WIND', after)

    def flush():
        nonlocal text, runs, sources, fresh, fade_resume, gate_resume
        if sources and runs:
            if runs:
                screen_runs.extend(deepcopy(runs))
                # Text after a fade-out ($1028/$102A, a blank or a closing effect) is on black: a
                # resume there loads the picture under black, as the next picture command expects.
                scene['black'] = int(black and not scene['red'] and fade_resume is None)
                page_key, shown = place_page(sources[0]['cursor'], dict(runs=runs, scene=scene, continuation=not fresh))
                if shown is not None:
                    emit('TEXT' if fresh else 'TEXTCONT', shown)
                else:
                    before = [at for at in (fade_resume, gate_resume) if at is not None]
                    pcs.append(min(before) if before else len(program))
                    page_keys[page_key] = len(pages)
                    pages.append(dict(key=list(page_key), text=text, runs=runs,
                                      source=sources, scene=deepcopy(scene), continuation=not fresh))
                    emit('TEXT' if fresh else 'TEXTCONT', len(pages)-1)
                for gate_at in gate_cursors:
                    # The page whose text comes after the gate resumes at it, so a run of the way
                    # starts there. Where that text is a page compiled before, it keeps its own
                    # resume and the run starts at the page before the gate (set at the gate).
                    if shown is None: gate_pages[gate_at] = len(pages) - 1
                gate_cursors.clear()
                fresh = False
                fade_resume = gate_resume = None
                scene["text_y"] = 0xFFFF
        text, runs, sources = '', [], []

    def set_sil_color(color):
        if color != scene['sil_color']:
            emit('PORT_SIL_COLOR', color)
            scene['sil_color'] = color

    def sync_silhouettes():
        # Every loaded control owns its current animation frame. Recompose the
        # complete set atomically; a new person must not erase other controls.
        frames = list(dict.fromkeys(active_controls.values()))
        if len(frames) > 6: raise ValueError('Source scene exceeds six simultaneous MD masks')
        if frames:
            # The people of one screen share the inks: the last colored one's. Cleared people keep
            # theirs while they go.
            set_sil_color(next((sil_tints[raw] for raw in reversed(active_controls) if raw in sil_tints), NO_TINT))
            for i, frame in enumerate(frames):
                emit('SILHOUETTE', frame | (0x8000 if i else 0) | (0x4000 if i + 1 < len(frames) else 0))
        else:
            for frame in scene['silhouettes']: emit('UNSILHOUETTE', frame)
        scene['silhouettes'] = frames

    def take_people_reset():
        # A picture effect asked to free every person (RESET_PEOPLE_EFFECTS): the source does it
        # now, and the people on the screen go with their graphics blocks.
        nonlocal people_reset
        if not people_reset: return
        people_reset = False
        silhouette_slots[:] = [None] * 4
        pending_sil.clear(); sil_tints.clear(); active_controls.clear()

    def reveal_people():
        # A picture effect shows the screen without the fade-in the loads above were waiting for
        # ($103A $40 and $31 on a black screen): the source's people are sprites, in VRAM since
        # their load, so what the flash lights up is the person loaded last. The MD burns people
        # into the picture, so it draws the waiting ones now, under the dark palette.
        nonlocal pending_sil
        if not pending_sil: return
        for raw in pending_sil: active_controls[raw] = sil_map[raw]['steps'][0]['md_id']
        sync_silhouettes()
        for raw in pending_sil:
            if len(sil_map[raw]['steps']) > 1: show_sil(raw)
        pending_sil = []

    def allocate_sil(raw_id):
        # Original $02:82DB rejects duplicate loads; $02:8322 requires a
        # contiguous run in four graphics blocks. A failed load keeps the old
        # display, even when a preceding free names an absent resource.
        if raw_id in silhouette_slots:
            return False
        count = sil_map[raw_id].get('allocation_slots', 1)
        if not 1 <= count <= 4:
            raise ValueError('Invalid source silhouette allocation')
        for start in range(5-count):
            if all(v is None for v in silhouette_slots[start:start+count]):
                silhouette_slots[start:start+count] = [raw_id]*count
                return True
        return False

    def unsynced():
        return not black and list(dict.fromkeys(active_controls.values())) != scene['silhouettes']

    def joins_next(index, load):
        # Loads (or frees) of people that follow each other are drawn in one pass: the MD burns
        # every person of the set again on each pass (the stabbing's poses, a person and a stock).
        # A free and the load after it stay two passes; the source shows the picture between them.
        event = following(index)
        token = event.get('token') if event.get('op') == 'control' else None
        if black or token is None or not 0x102B <= token <= 0x1036: return False
        if token < 0x1031 and event['arguments'][0]['value'] == 80: return False     # a blind
        return (token <= 0x1033 if token >= 0x1031 else token % 2 == 1) == load

    def figure(event):
        """(raw ID, load) of a person's load or free, else None."""
        token = event.get('token') if event.get('op') == 'control' else None
        if token is None or not 0x102B <= token <= 0x1036: return None
        args = [a['value'] for a in event['arguments']]
        if token >= 0x1031: return args[0] + ((token - 0x1031) % 3) * 256, token <= 0x1033
        return args[1] + ((token - 0x102B) // 2) * 256, token % 2 == 1

    def swap_gap(index):
        # A scripted swap of people (frees, then loads, with a $1001 wait before or after: the
        # stabbing's poses): the source shows the picture alone while it loads the new people,
        # 1.5 + 7.6 frames for each graphics block, as measured for the blinds (36 and 32 frames
        # between the poses on MesenCE, 2026-11-23).
        def control(event): return event.get('token') if event.get('op') == 'control' else None
        steps = [item['event'] for item in seq[:index + 1] if item['event']['op'] not in ('jump', 'conditional_jump')]
        at, slots = len(steps) - 1, 0
        while at >= 0 and (figure(steps[at]) or (0, False))[1]:
            slots += sil_map.get(figure(steps[at])[0], {}).get('allocation_slots', 1); at -= 1
        if at < 0 or not figure(steps[at]): return 0
        while at >= 0 and figure(steps[at]) and not figure(steps[at])[1]: at -= 1
        before = control(steps[at]) if at >= 0 else None
        if before != 0x1001 and control(following(index)) != 0x1001: return 0
        # The MD's own passes (clearing the old people, drawing the new: 7 and 6 frames for the
        # poses) come out of the wait, so that the new people are complete when the source's are.
        return max(0, round(1.5 + 7.6 * slots) - SWAP_PASS_FRAMES)

    def show_sil(raw_id, first_only=False):
        steps = sil_map[raw_id]['steps']
        for step in steps[:1] if first_only else steps:
            active_controls[raw_id] = step['md_id']
            sync_silhouettes()
            # The source animation driver shows each step for its duration.
            if len(steps) > 1 and not first_only: emit('PORT_SIL_WAIT', step['duration'])

    events = route['events']
    # The events being compiled: the route, or a branch followed by the route from its merge.
    seq = events
    # Whose events those are: None for the route, else the branch's place in route['branches']. A
    # condition with a way of a later play belongs to the events it stands in, so the way is wired
    # up while they are compiled - the route's, or those of the branch that carries the condition
    # (2026-12-05, the gate at $08:A724 inside the room's way).
    compiling = None
    # Choices with branches: (node, cursor) -> a copy per state a way reaches the choice in, each
    # {state, names, slots}. A branch's code goes on from the state at its choice, so a way that
    # walks the choice in another state needs its own copy of it; ways that reach it in the same
    # state share one and only add their own GOTO arguments to patch (`slots`). Before 2026-12-07
    # the build stopped at the second way through such a choice, which is what a choice inside a
    # way that ends at an ending meets: every other way into the same ending walks it again.
    def by_state(branch):
        """Whether this branch is compiled once per state a way reaches its place in.

        An option's branch is. So is a way behind a condition on a working flag the runtime carries:
        that condition is a gate wherever the code it sits in stands, because a way that converged
        into that code can be on either side of it, so every copy of the code needs the way's own
        code from its own state. A way of a later play is compiled once, in the state its gate sits
        in (branch_jumps): the persistent flags of a play are the same for every way of it."""
        return not branch.get('condition') or bool(branch['condition'].get('working'))

    branch_copies = {(b['choice']['node'], tuple(b['choice']['cursor'])): []
                     for b in route.get('branches', []) if by_state(b)}
    # Conditions with a way of a later play: (node, cursor) -> {None: the GOTO's argument index}.
    branch_jumps = {(b['choice']['node'], tuple(b['choice']['cursor'])): {}
                    for b in route.get('branches', []) if b.get('condition') and not by_state(b)}
    # The state right after each condition with a way, where that way starts.
    branch_states = {}
    # The working flags the build keeps at runtime: a way brings one into code it shares with the
    # route, so the conditions that read it ($1012/$1013) cannot be taken while compiling - the same
    # code runs with the flag either way (extract_route.py _runtime_working, docs/branches.md).
    runtime_working = set(route.get('runtime_working') or [])
    # Which lists' name checks have run on this way since the last page clear. The names stay in RAM
    # for the rest of the play, but a resume starts at a page, so a page that shows one has to be the
    # page its check is on; the slots are not in the bookmark (docs/profile.md).
    name_slots = {}
    branch_slots = {}

    def following(index):
        # What the look-ahead reads is the source's own page buffer ($0500): it reads past jumps,
        # and $1002 takes itself back out of the buffer ($00:99FD), so neither is in it. The chain
        # markers are not in it either: at $09:9ADE (the way $09:9838=B) a '」' is followed by
        # $1015 and then the page clear, and the source waits there once, with the page icon - the
        # clear's wait, the punctuation having handed its own over as it does when the clear comes
        # straight after it. Three places of the ways have a marker between the two (none of the
        # fixed route's 990 waits), and no other look-ahead here reads past one.
        for item in seq[index + 1:]:
            event = item['event']
            if event['op'] in ('jump', 'conditional_jump') or event.get('token') == 0x1002: continue
            if event['op'] == 'control' and event.get('token') in CHAIN_MARKERS: continue
            return event
        return {}

    def next_token(index):
        event = following(index)
        return event.get('token') if event.get('op') == 'control' else None

    def chained(event):
        """Whether a name check's answer decides this choice, so the source draws nothing."""
        cursor = event.get('source_ready_cursor') or {}
        return (cursor.get('bank'), cursor.get('address'), cursor.get('bit_buffer')) in answer_steps

    def text_choice(event):
        options = event.get('options', [])
        return (event.get('op') == 'choice' and options and all(o.get('preview') for o in options)
                and not chained(event))

    def option_count(event):
        """How many options the choice command holds ($00:9AAB: (byte1 & 3) + 2)."""
        count = CHOICE_COUNT.get(event['token'])
        if count is None:
            raise ValueError(f"Unknown choice command ${event['token']:04X}")
        if count != len(event['options']):
            raise ValueError(f"Choice ${event['token']:04X} has {len(event['options'])} options, not {count}")
        return count

    def choice_ahead(items, start):
        """The choice at or straight after items[start], as (index, item).

        Between two choices of one chain the source has nothing but the option's own $1015 marker
        ($0E:F698 -> $0E:F768, $0E:F24A -> $0E:F4E8): an answer that runs on lands on another choice
        at once. Anything else means the story goes on there, so an answer larger than that option
        is not one any way of the build takes - it would go on to decide a menu of the player's much
        later. $0E:E6DA's fifth option is such a place: it sends the route back to the entry, whose
        check writes $0B9A anew.
        """
        for i in range(start, len(items)):
            event = items[i]['event']
            if event.get('op') == 'choice':
                return i, items[i]
            if event.get('op') in ('jump', 'conditional_jump'):
                continue
            if event.get('op') == 'control' and event.get('token') in CHAIN_MARKERS:
                continue
            return None, None
        return None, None

    def after_option(where, option, items, at, selected):
        """The events a way runs after taking `option` at the choice items[at]."""
        if option == selected:
            return items, at + 1
        for branch in route.get('branches', []):
            if ((branch['choice']['node'], tuple(branch['choice']['cursor'])) == where
                    and branch.get('option') == option):
                tail = events[branch['merge']['index']:] if branch['merge'] else []
                return branch['events'] + tail, 0
        return None, None

    def answer_chain(service, items, start):
        """The choices one check's answer decides, in order, with what each option means.

        While $0B9A is not zero a choice takes no input: $00:A414 takes option
        min($0B9A - 1, count - 1) and $00:A493 takes that option + 1 off $0B9A again, so an answer
        too large for a choice falls through its last option into the next one, and the counts of
        the choices before it are how much it has spent (`consumed`). A path that leaves at option k
        of the choice that spent c is the check's result c + k. The last option carries every larger
        result, but only as far as the chain goes on: the result that empties $0B9A stops there, and
        the choice after it is drawn to the player instead, which is why the last option's results
        are the deeper choice's where there is one.
        """
        steps, consumed = [], 0
        while True:
            at, item = choice_ahead(items, start)
            if at is None:
                break
            event = item['event']
            count = option_count(event)
            cursor = event['source_ready_cursor']
            where = (item['node'], (cursor['bank'], cursor['address'], cursor['bit_buffer']))
            options = sorted({event['selected_option']} | {
                branch['option'] for branch in route.get('branches', [])
                if (branch['choice']['node'], tuple(branch['choice']['cursor'])) == where
                and branch.get('option') is not None})
            steps.append(dict(list=service, node=where[0], cursor=list(where[1]), count=count,
                              consumed=consumed, options=options, results={}))
            if count - 1 not in options:
                break
            items, start = after_option(where, count - 1, items, at, event['selected_option'])
            if items is None:
                break
            consumed += count
        if not steps:
            raise ValueError('The name entry is not followed by its branch')
        for i in range(len(steps) - 1, -1, -1):
            step, last = steps[i], steps[i]['count'] - 1
            deeper = sorted(r for results in steps[i + 1]['results'].values() for r in results) \
                if i + 1 < len(steps) else []
            for option in step['options']:
                step['results'][option] = ([step['consumed'] + option] if option < last
                                           else deeper or [step['consumed'] + last])
        return steps

    def name_check(index):
        # Engine service $04 opens the culprit's name entry; a later service $20-$22 checks
        # the name with list 0-2 ($04:9629) and puts the result + 1 in $0B9A, which the choices
        # after it take their options from (answer_chain). The build takes the way's path and every
        # branch of the route rooted at one of those choices, so the entry accepts any name whose
        # result leads to one of them (a bit each, up to the sixteen culprit_check can return).
        service = None
        for at, item in enumerate(seq[index + 1:], index + 1):
            event = item['event']
            if event.get('token') == 0x103B and event['arguments'][0]['value'] in NAME_CHECKS:
                service = NAME_CHECKS[event['arguments'][0]['value']]
            elif event.get('op') == 'choice':
                if service is None:
                    raise ValueError('The name entry is not followed by its check and branch')
                steps = answer_chain(service, seq, at)
                results = sorted({r for results in steps[0]['results'].values() for r in results})
                if any(result > 15 for result in results):
                    raise ValueError(f'Name check result {max(results)} does not fit the accepted bits')
                name_slots[service] = True
                for step in steps:
                    answer_steps[tuple(step['cursor'])] = step
                    # A way of its own may reach the same check (ending 4 asks where the route asks):
                    # the chain it walks is the same, so the manifest keeps one entry per choice.
                    name_checks[tuple(step['cursor'])] = step
                return service << 8 | sum(1 << result for result in results)
        raise ValueError('The name entry is not followed by its branch')

    def wait_chars(index, wait):
        # The punctuation leaves its wait to the clear only when the clear is the very next token
        # ($00:A1AB/$A286 take $1025 and $1026 straight to the clear). Any other command between
        # them is reached through the punctuation's own wait ($00:A1BA/$A295), and the clear waits
        # again. Before $100E the source breaks the line and then waits ($00:A29F, $A1C7).
        nonlocal skip_line_feed
        if next_token(index) in (0x1025, 0x1026): return ''
        if wait == '\x0b' and next_token(index) == 0x100E:
            skip_line_feed = True
            return '\n'
        if wait == '\n' and text_choice(following(index)): return CHOICE_WAIT
        return wait

    skip_echo = False
    glyph_frames = 1
    title = False   # the hidden block collects a new chapter title
    def section_start(event):
        control, raw_id = (a['value'] for a in event['arguments'])
        return raw_id in sections and sections[raw_id][1]['control'] == control

    def compile_event(index, item):
        nonlocal blades_open, iris_open, slit_open, band_open, morph, noise_scenes, noise_people, collapses, next_tint, sil_tints, vignette, active_ambience, active_sound, fading_song, sfx_released, pending_sil, black, fade_resume, gate_resume, overlay_fade_max, picture_effect, palette_full, snow_mode, text, hidden, fresh, quote, suppress, skip_line_feed, skip_clear_wait, skip_echo, glyph_frames, title, people_reset, shaking
        event = item['event']
        op = event['op']
        # After a choice the source shows the chosen option again from its target, unless the
        # target starts with $1016: the text through the next $1015 (the option's preview) is
        # then skipped, as the source's readers do ($00:A7B7, $A855, $A8A7).
        if skip_echo:
            skip_echo = event.get('token') != 0x1015
            return
        if event.get('token') == 0x1016:
            skip_echo = True
            return
        if op == 'choice':
            flush()
            options = event.get('options', [])
            # A choice a check's answer decides draws nothing at all ($00:A458/$A77A read $0B9A),
            # whether or not its options have text of their own: two of $0E:E6DA's five do, so
            # `text_choice` asks the chain first and only a choice no answer reaches is a menu.
            cursor = event['source_ready_cursor']
            decided = chained(event)
            if text_choice(event):
                choice_runs = []
                for option in options:
                    # Native A-E glyphs, source table $01:AC41.
                    rr = [[(0x678, 0x68F, 0x6A0, 0x6A1, 0x690)[option['option_index']]]]
                    option_quote, option_suppress = 0, False
                    for part in option['preview']:
                        token = part.get('token')
                        if part['op'] == 'text': rr.append(part['glyph_codes'])
                        elif token in punctuation:
                            if token == 0x1059: option_quote &= ~1
                            if token == 0x105A: option_quote &= ~2
                            if token == 0x1060: option_quote |= 1
                            if token == 0x1061: option_quote |= 2
                            value = punctuation[token]
                            if not option_suppress:
                                if token == 0x1058: value += '\n' if not option_quote else '\x0b'
                                elif not option_quote and token in (0x1059, 0x105C, 0x105D): value += '\n'
                                elif not option_quote and token == 0x105A: value += '\x0b'
                            if token not in (0x105E, 0x105F): option_suppress = False
                            rr.append(value)
                        elif token == 0x100E: rr.append('\x01')
                        # $1002/$1003 keep the next punctuation from breaking the line ($00:99FD),
                        # as in the body text. An option that ends its quote with one reads on in
                        # the same line, which is how the source lays it out.
                        elif token in (0x1002, 0x1003): option_suppress = True
                        elif token in NAME_MARKERS: rr.append(NAME_MARKERS[token])
                    choice_runs.append(rr)
                # The options the cursor takes: the way's own and those with a branch from this choice.
                # The runtime reads them from the page, so a page another way placed is shown again only
                # with the same ones; a way that takes another option at the same choice gets a page of
                # its own (one way through the room takes field 71's B where the others take A).
                here = (item['node'], (cursor['bank'], cursor['address'], cursor['bit_buffer']))
                movable = sorted({b['option'] for b in route.get('branches', ()) if not b.get('condition')
                                  and (b['choice']['node'], tuple(b['choice']['cursor'])) == here}
                                 | {event['selected_option']})
                page_key, shown = place_page(event['source_ready_cursor'], dict(
                    scene=scene, choice_options=choice_runs, choice_intro_runs=screen_runs, choice_movable=movable))
                if shown is not None:
                    # A branch running on in other code shows the choice that is already there.
                    emit('PORT_CHOICE', shown)
                else:
                    pcs.append(len(program))
                    page_keys[page_key] = len(pages)
                    pages.append(dict(key=list(page_key), text='', runs=[],
                                      source=[dict(cursor=event['source_ready_cursor'])], scene=deepcopy(scene),
                                      continuation=False, choice_options=choice_runs, choice_intro_runs=deepcopy(screen_runs),
                                      choice_selected=event['selected_option'], choice_movable=movable))
                    emit('PORT_CHOICE', len(pages)-1)
            elif options and not decided:
                # Neither a menu nor a choice an answer decides: a form the build does not know, so
                # stop rather than walk past a branch point (AGENTS.md, 2026-11-26).
                raise ValueError(f"Choice ${event['token']:04X} at {cursor.get('lorom', cursor)} has an "
                                 "option with no text of its own and no name check's answer reaches it")
            if options and event.get('header_values', [0])[0]:
                # Every choice writes the option taken into the bookmark's choice log ($00:A49F, state
                # service $1F, docs/profile.md), a drawn one and one an answer decides alike. The
                # latter's option is the answer less what the choices before it in the chain took,
                # the last option taking the rest ($00:A414): the runtime works it out from gChosen.
                field, count = event['header_values'][0], option_count(event)
                step = answer_steps.get((cursor['bank'], cursor['address'], cursor['bit_buffer']))
                if field > 0xFF or (step and step['consumed'] > 15):
                    raise ValueError(f"Choice at {cursor.get('lorom', cursor)} does not fit PORT_CHOICE_LOG")
                emit('PORT_CHOICE_LOG', field | count << 8 | (0x8000 | step['consumed'] << 11 if step else 0))
            fresh = True; screen_runs.clear(); emit('CLEAR')
            glyph_frames = 1  # the source restores its normal speed when a choice ends ($00:A4CB)
            # The options with a branch jump to its code after the route (patched below).
            cursor = event['source_ready_cursor']
            here = (item['node'], (cursor['bank'], cursor['address'], cursor['bit_buffer']))
            copies = branch_copies.get(here)
            if copies is not None:
                options = sorted(b['option'] for b in route['branches']
                                 if not b.get('condition')
                                 and (b['choice']['node'], tuple(b['choice']['cursor'])) == here)
                state = snapshot()
                at_copy = next((n for n, copy in enumerate(copies) if same(state, copy['state'])), None)
                slots = {}
                # A drawn choice leaves the option itself in gChosen; a chained one leaves the
                # check's raw result, and the last option of a choice stands for every result the
                # chain carries past it, so an option can need more than one test.
                step = answer_steps.get((cursor['bank'], cursor['address'], cursor['bit_buffer']))
                for option in options:
                    slots[option] = []
                    for value in (step['results'][option] if step else [option]):
                        emit('PORT_ON_CHOICE', value)
                        emit('GOTO', 0)
                        slots[option].append(len(program) - 1)
                if at_copy is None:
                    copies.append(dict(state=state, names=dict(name_slots), slots=[slots]))
                else:
                    copies[at_copy]['slots'].append(slots)
            return
        if op == 'conditional_jump':
            # A condition with a way behind it: a way of a later play, with the persistent flag set
            # (the bookmark's, docs/save-format.md), or a way that brings a working flag into this
            # code, which the runtime carries (runtime_working). The program goes to that way's code
            # after the route (patched below); the page's text so far is still to come, on both ways.
            cursor = event['source_ready_cursor']
            here = (item['node'], (cursor['bank'], cursor['address'], cursor['bit_buffer']))
            if event['token'] in (0x1012, 0x1013) and event['condition_value'] in runtime_working:
                # A condition on a working flag the runtime carries: the ways disagree about it
                # where they share this code, so it is asked while playing, in every copy of the
                # code. The way behind it is compiled from this copy's state (branch_copies), as an
                # option's branch is; where two copies stand in the same state they share one.
                way = [b for b in route.get('branches', []) if b.get('condition')
                       and (b['choice']['node'], tuple(b['choice']['cursor'])) == here
                       and b['condition']['flag'] == event['condition_value']]
                if not way:
                    raise ValueError(f'The working flag {event["condition_value"]} is carried while '
                                     f'playing, so the condition on it at {item["node"]} needs the way '
                                     'behind it: a branch with that condition (docs/branches.md)')
                if way[0]['condition']['flag'] >= WORKING_FLAGS:
                    # The bookmark holds 32 of them (docs/save-format.md), as the source's own block
                    # does, so a greater one would be a misread command.
                    raise ValueError(f"The working flag {way[0]['condition']['flag']} is past the "
                                     f'{WORKING_FLAGS} a bookmark holds')
                copies = branch_copies[here]
                state = snapshot()
                at_copy = next((n for n, copy in enumerate(copies) if same(state, copy['state'])), None)
                # The page whose text comes after the gate resumes at it, so a run from a bookmark
                # reads the gate again and takes the way when the flag is set - in every copy, since
                # a resume lands in the copy the way it is on walks.
                if gate_resume is None: gate_resume = len(program)
                if not copies:
                    # Which page a run of the way starts at is the first copy's, the route's own
                    # walk of this code: that is where a bookmark of the first play resumes
                    # (ops check_branches.gate_page).
                    if pages: gate_pages[here[1]] = len(pages) - 1
                    gate_cursors.append(here[1])
                emit('PORT_IF_WORK' if way[0]['condition']['set'] else 'PORT_IF_NOT_WORK',
                     way[0]['condition']['flag'])
                emit('GOTO', 0)
                slots = {None: [len(program) - 1]}
                if at_copy is None:
                    copies.append(dict(state=state, names=dict(name_slots), slots=[slots]))
                else:
                    copies[at_copy]['slots'].append(slots)
                return
            later = [b for b in route.get('branches', []) if b.get('condition')
                     and (b['choice']['node'], tuple(b['choice']['cursor'])) == here
                     and b.get('parent') == compiling]
            if later and index == later[0]['choice']['index']:
                jumps = branch_jumps[here]
                if jumps: raise ValueError('A condition with a later way is compiled twice')
                # Two conditions can stand in a row ($08:B154 reads working 16, then $08:B15A
                # persistent 51): the page resumes at the first, so that a run from it reads both.
                if gate_resume is None: gate_resume = len(program)
                if pages: gate_pages[here[1]] = len(pages) - 1   # until a page of its own resumes at it
                gate_cursors.append(here[1])
                emit('PORT_IF_FLAG', later[0]['condition']['flag'])
                emit('GOTO', 0)
                jumps[None] = len(program) - 1
                branch_states[here] = snapshot()
                branch_slots[here] = dict(name_slots)
            return
        if op == 'jump': return
        if op == 'text':
            if not hidden:
                text += event['text']
                runs.append(event['glyph_codes'])
                sources.append(dict(cursor=event['source_ready_cursor'], glyph_codes=event['glyph_codes']))
            else:
                if title: chapters[scene['chapter'] - 1].append(event['glyph_codes'])
            return
        token = event['token']
        # Starting a sound plays its sequence from the top, so the marker reads start over with it.
        if token in (0x1041, 0x1043, 0x1048) and event.get('arguments') \
                and event['arguments'][-1]['value'] in song_markers:
            song_marker_reads[event['arguments'][-1]['value']] = 0
        if token == 0x1024:
            flush(); hidden = True
            # A branch that runs on in the route's events passes the route's titles again: it keeps
            # the route's chapter numbers and does not collect the title twice.
            cursor = event['source_ready_cursor']
            at = (cursor['bank'], cursor['address'], cursor['bit_buffer'])
            title = seq is events or at not in title_ids
            if title:
                chapters.append([])
                title_ids[at] = len(chapters)
            scene['chapter'] = title_ids[at]
            scene['chapter_number'] += 1
            # The chapter a bookmark names is the runtime's, not the page's: a branch with a title
            # of its own goes on through the route's pages with its own chapter (main.c portChapter).
            emit('PORT_CHAPTER', scene['chapter'])
            return
        if token == 0x1025:
            waits = not hidden and not skip_clear_wait
            if waits:
                text += PAGE_WAIT; runs.append(PAGE_WAIT)
                sources.append(dict(cursor=event['source_ready_cursor'], control=token))
            skip_clear_wait = False
            name_slots.clear()
            flush(); hidden = title = False; fresh = True; screen_runs.clear()
            # The source saves a page at its clear, so a clear after the gate means the next page is
            # saved past it, on both sides: that page does not resume at the gate, and the page the
            # build names for the gate stays the one before it (`gate_pages`, set at the gate), which
            # is where a run of the way has to start (ops check_branches.gate_page). Leaving the
            # cursor in `gate_cursors` named the page after the clear instead, and a run from it
            # walked past the gate ($06:98CA, 2026-12-10).
            gate_resume = None
            gate_cursors.clear()
            emit('CLEAR', CLEAR_FROM_INPUT | CLEAR_WAIT_FRAMES if waits else 0)
            glyph_frames = 1  # the source restores its normal speed after the page clear ($00:ACE1)
            return
        if hidden:
            if token in punctuation and title: chapters[scene['chapter'] - 1].append(punctuation[token])
            return
        if token == 0x103A:
            effect = event['arguments'][0]['value']
            if effect in RESET_PEOPLE_EFFECTS: people_reset = True
            # $0B/$37 turn the vignette on and $00 off, all on a black screen: the next
            # transitions show their picture under the lens (PORT_LENS). Whether this $103A is the
            # one that ends the lens is read below, by this same event: it is a local, not state,
            # so two ways that merge are not told apart by the last $103A each of them passed.
            vignette_ended = effect == 0 and vignette is not None
            if effect in VIGNETTE_EFFECTS: vignette = VIGNETTE_EFFECTS[effect]
            elif effect == 0: vignette = None
            if effect == 48:
                picture_effect = effect
                palette_full = True
            elif effect == 0:
                if picture_effect == 48:
                    flush(); input_delay(event); emit('PORT_BLANK'); black = True; scene['alone'] = 0; fade_resume = None
                picture_effect = None
            # Overlay driver $03:DDF8 selects palette rows 0 and 8 as well as
            # the BG rows. The retained row-0 colors reach component 27;
            # confirmed at the $01:D2EC input in both dark-BG transitions.
            if effect in (8, 9, 37): overlay_fade_max = 27
            elif effect in (0, 36): overlay_fade_max = 0
        if token == 0x103B and event['arguments'][0]['value'] == 7: skip_clear_wait = True
        chars = None
        if token in NAME_MARKERS:
            # The runtime inserts the names (novel.c NVL_NAME_0-4).
            if token in CHECK_NAMES and not name_slots.get(CHECK_NAMES[token]):
                raise ValueError(f'${token:04X} shows the name of list {CHECK_NAMES[token]}\'s check '
                                 'on another page than the check')
            chars = NAME_MARKERS[token]
        elif token in punctuation:
            if token == 0x1059: quote &= ~1
            if token == 0x105A: quote &= ~2
            if token == 0x1060: quote |= 1
            if token == 0x1061: quote |= 2
            chars = punctuation[token]
            wait = ''
            # A $100D straight after it does the waiting: the source's look-ahead returns at once for
            # one, with neither the punctuation's wait nor its new line ($00:A197 -> $A1C2 for 。」！？,
            # $00:A272 -> $A29E for 。 inside quotes and 』). Four places of the ways have the pair (the
            # way $06:A320=B: $08:BD02, $BD12, $BD24, $BD32), which waited twice before.
            if not suppress and next_token(index) != 0x100D:
                if token == 0x1058: wait = '\n' if not quote else '\x0b'
                elif not quote and token in (0x1059, 0x105C, 0x105D): wait = '\n'
                elif not quote and token == 0x105A: wait = '\x0b'
            chars += wait_chars(index, wait) if wait else ''
            if token not in (0x105E, 0x105F): suppress = False
        elif token == 0x100E:
            chars = None if skip_line_feed else '\x01'
            skip_line_feed = False
        elif token == 0x1002:
            # The source's prepass drops this token from the text buffer ($00:99FD).
            # It suppresses the next punctuation's automatic wait and newline.
            suppress = True
        elif token == 0x1003 or token in (0x1004, 0x1005, 0x1006, 0x1007, 0x1008, 0x1009, 0x100A, 0x100B, 0x100C):
            # $1003 stays in the buffer and resets the display delay ($00:AEC6).
            # Keep the command as the page's source anchor even when the speed is unchanged.
            glyph_frames = GLYPH_FRAMES[event.get('argument_descriptor', {}).get('effect_id', 13)]
            chars = GLYPH_DELAY + chr(glyph_frames)
        elif token == 0x1019:
            x = event['arguments'][0]['value']
            if not 0 <= x < 256: raise ValueError('Pen x out of the screen')
            chars = PEN_X + chr(0x40 + (x >> 4)) + chr(0x40 + (x & 15))
        elif token in (0x1027, 0x1029):
            flush()
            take_people_reset()
            latency = command_load.get(event['source_ready_cursor'].get('lorom'))
            if latency is not None:
                if not 0 <= latency < 0x8000: raise ValueError('Invalid background load latency')
                emit('PORT_BG_LATENCY', latency)
            scene['palette_mode'] = 0
            scene['red'] = 0
            scene['lines_black'] = 0
            palette_full = False
            raw_bg = event['arguments'][1]['value']
            scene['bg'] = mapping[raw_bg]
            scene['alone'] = 0                       # the picture that loads takes the screen
            scene['static'] = 0                      # ... and its map, so the static is over
            if scene['curtain']:
                # The curtains flap by rewriting the cells' own VRAM tiles, which the picture that
                # loads takes back, so the MD's loader ends the effect (main.c curtainStop). The
                # source would go on writing the cells of the new picture; the ways so far end the
                # effect with $103A 0 first, and a way that did not would have to be looked at.
                raise ValueError('A picture loads while the curtains flap ($103A $30 with no $103A 0)')
            # Every load takes BG2 down ($01:CF54); what puts it back is the overlay $1037 armed
            # for this one picture ($0916, taken and cleared at $00:AB17) or $2C's standing flag
            # ($091A.2, read by the fade in at $01:D18F).
            if scene['overlay_once']:
                scene['overlay'] = 0
                scene['overlay_once'] = 0
                scene['overlay_id'] = 0xFFFF
            if scene['overlay_next']:
                scene['overlay'] = 1
                scene['overlay_once'] = 1
                scene['overlay_next'] = 0
            if scene['overlay_later']: scene['overlay'] = 1
            scene['lens'] = 0 if vignette is None else lens_numbers[(raw_bg, vignette)]
            emit('BG', scene['bg'])
            # BG takes the lens off; people that follow are drawn on the darkened picture.
            if scene['lens']: emit('PORT_LENS', scene['lens'])
            if blades_open:
                emit('PORT_BLADES', blades.OPEN | blades.OPEN_DELAY); blades_open = False
            if slit_open:
                emit('PORT_SLIT', SLIT_OPENS | slit_open << 8 | SLIT_OPEN_DELAY); slit_open = 0
            if band_open:
                emit('PORT_BAND', BAND_OPENS | BAND_OPEN_DELAY); band_open = False
            if iris_open:
                # The runtime reads the plain picture from its page (a picture that has a lens elsewhere
                # loads without it here: PORT_LENS follows BG only where it is on).
                if scene['lens']: raise ValueError(f"The iris cannot open picture {scene['bg']} under a lens")
                emit('PORT_IRIS', iris_tables.OPEN)
                iris_open = False
            scene['morph'] = morph if morph < MORPH_FULL else 0
            if scene['morph']: emit('PORT_MORPH', scene['morph'])
            sil_tints = {raw: color for raw, color in sil_tints.items() if raw in pending_sil}
            if not pending_sil: set_sil_color(NO_TINT)
            scene['silhouettes'] = []; active_controls.clear()
            if not pending_sil: silhouette_slots[:] = [None]*4
            for raw in pending_sil: active_controls[raw] = sil_map[raw]['steps'][0]['md_id']
            if pending_sil: sync_silhouettes()
            input_delay(event)
            emit('FADEIN', background_fade_arg(token, event['arguments'][0]['value'], max(fade_max[scene['bg']], overlay_fade_max), fade_past)); black = False; scene['alone'] = 0; fade_resume = None
            for raw in pending_sil:
                if len(sil_map[raw]['steps']) > 1: show_sil(raw)
            pending_sil = []
        elif token in (0x1028, 0x102A):
            flush(); scene['red'] = 0
            # The fade-out is what ends the snow. The snow runs in a loop of its own ($03:DCE4
            # steps the story from inside it) that leaves only once its mode ($1CF2) has reached
            # 2, and the mode goes from 1 to 2 when the animation's frame routine ($03:DDC1)
            # finds $091C bit 7, which the fade-out's two sites ($00:AAA6, $00:B1A9) set; the
            # teardown ($03:DDD8) then takes the snow's bits ($1611 $8080) down. The picture that
            # follows ($1027/$1029) does not touch it: a page that starts the snow does it between
            # the two, and the snow goes on over the picture. A fade-out that finds the mode down
            # (snow_mode: $24 took it down) leaves the snow falling, since the loop has no way
            # left to finish. Measured on the source (scripts/mesen/sfc_snow_probe.lua in ops):
            # at $06:834C the snow began 35 frames into the fade-out before it and ran on over
            # the $1027 at $06:834E; the next fade-out ($06:8444) took it down two frames in, as
            # did $0D:948E on the way to ending 13.
            if scene['snow'] and snow_mode:
                scene['snow'] = 0
                snow_mode = 0
                emit('SNOWSTOP')
            at = len(program); input_delay(event)
            emit('FADEOUT', background_fade_arg(token, event['arguments'][0]['value'], max(0, (fade_luma_max if scene['palette_mode'] else fade_max)[scene['bg']] - (0 if palette_full else 1)), fade_past))
            # The casing the television left stays: the source's fade-out works on the picture's
            # palette rows, not BG2's (measured; the MD skips a fade-out on a black screen).
            fade_resume = at if token == 0x102A and not black else None; black = True
            # The fade-out arms the free of every person: when it reaches black the source turns
            # its layers off ($01:D132, the one place in the ROM that sets $091C bit 0) and the
            # next person's load takes the bit ($02:8C53, which both load workers $02:8C64 and
            # $02:8CA0 call first) by freeing all four graphics blocks ($02:8259). This is the
            # other half of the $1684 reservation (runtime.md), and it is what makes room for a
            # person who needs more blocks than are left. Measured on the source
            # (scripts/mesen/sfc_people_probe.lua in ops, 2026-12-09): at $0B:E46C the fade-out
            # armed it three frames before the load of the next person, whose four blocks only fit
            # because the standing pair's three were freed there.
            people_reset = True
            overlay_fade_max = 0
        elif token in (0x1020, 0x1021):
            # $1020 n sets and $1021 n clears a persistent flag ($00:AF18, state services $23/$24):
            # the ending's number before its service $24, which adds it to the bookmark's flags.
            flush(); emit('PORT_SET_FLAG' if token == 0x1020 else 'PORT_CLEAR_FLAG', event['arguments'][0]['value'])
        elif token in (0x1000, 0x1001):
            # $1001 waits its argument in frames (the stabbing's poses, 10 frames each).
            flush()
            frames = event['arguments'][0]['value'] * (10 if token == 0x1000 else 1)
            if frames > 65535: raise ValueError('Delay exceeds u16 frames')
            emit('WAIT', frames)
        elif token == 0x103F:
            morph = event['arguments'][0]['value'] & 31
        elif token == 0x101A:
            flush(); scene['text_y'] = event['arguments'][0]['value'] & 0xF8
            emit('PORT_CURY', scene['text_y'])
        elif token == 0x103A and event['arguments'][0]['value'] == 6:
            flush(); emit('PORT_STRETCH'); black = True; scene['alone'] = 0; fade_resume = None; scene['lines_black'] = 1
        elif token == 0x103A and effect == SQUEEZE:
            # The picture closes to the middle line and the screen ends black ($03:A3EE).
            flush(); emit('PORT_SQUEEZE'); black = True; scene['alone'] = 0; fade_resume = None; scene['lines_black'] = 1
        elif token == 0x103A and effect == BLINK:
            # The picture and its overlay alternate every frame; the text goes on.
            flush(); emit('PORT_BLINK', 1); scene['blink'] = 1
        elif token == 0x103A and effect == BLINK_ONCE:
            # The stutter ends by itself, so the page keeps no blink of its own - and it ends with
            # the overlay on, as the handler's tail leaves BG2 ($03:9044). The source's loop holds
            # the page for its own frames (it waits one a pass, $03:BE7C), and the four ways that
            # run it have nothing on BG2 at all - they are the endings' last pages, where the
            # picture is faded out - so there it is those frames and nothing else.
            flush(); emit('PORT_BLINK', BLINK_ONCE_FRAMES << 8 | BLINK_ONCE_MASK)
            emit('WAIT', BLINK_ONCE_FRAMES); scene['overlay'] = 1
        elif token == 0x103A and effect == 0 and (scene['blink'] or scene['static']):
            # $00 finishes the effects that run until they are cancelled.
            if scene['blink']: flush(); emit('PORT_BLINK', 0); scene['blink'] = 0
            if scene['static']: flush(); emit('PORT_STATIC', 0); scene['static'] = 0
        elif token == 0x1037:
            # $00:B240 loads the picture on BG2 and arms it for the next one: it leaves the layer
            # in $0916, which $00:AB17 takes when the picture comes up (clearing it as it does), so
            # the overlay shows over that one picture and the next load drops it. The picture's
            # cells already hold the overlay (build_route_backgrounds.overlay_pairs), so the
            # runtime only needs the arming: PORT_OVERLAY bit3.
            # Which overlay it is, in bits 4 and up: a picture may take more than one on
            # different ways (the epilogue's 85 takes eleven), and the runtime picks the pair by
            # the overlay the arming names (`overlay_src`, build_route_backgrounds.overlay_pairs).
            overlay = event['arguments'][0]['value']
            if overlay_pairs and overlay not in overlay_pairs:
                raise ValueError(f'${token:04X} arms overlay {overlay}, which no pair of the '
                                 'conversion holds (build_route_backgrounds.overlay_pairs)')
            flush()
            # $00:B318: with BG1 already up, the layer goes on there and then, over the picture on
            # screen (bit0) - the epilogue shows its answers that way. The arming stands for the
            # next picture either way ($0916 is not cleared), so bit3 goes with it.
            emit('PORT_OVERLAY', (9 if not black else 8) | overlay << 4)
            scene['overlay_next'] = 1
            # The page's record carries which overlay is on or armed, so a bookmark here resumes
            # with that pair and not with the picture's first one (main.c PortResumeScene.overlay).
            scene['overlay_id'] = overlay
            if not black: scene['overlay'] = 1
        elif token == 0x103B and event['arguments'][0]['value'] in (OVERLAY_ON, OVERLAY_OFF,
                                                                    OVERLAY_KEEP, OVERLAY_DROP):
            # BG2 on and off. $11 and $12 ($00:9080, $00:909B) set and clear the TM shadow
            # ($0377.1), so they show and hide it now; $2C and $2D ($00:90BC, $00:90D3) only set and
            # clear $091A.2, which says whether the pictures that load from now on come up with it
            # (the fade-in $01:D18F reads it). PORT_OVERLAY keeps the two apart in its argument:
            # bit1 picks the standing flag, bit0 is on or off.
            service = event['arguments'][0]['value']
            later = service in (OVERLAY_KEEP, OVERLAY_DROP)
            on = service in (OVERLAY_ON, OVERLAY_KEEP)
            # The flag reaches the screen through the transition that reads it, so a $2C right
            # after the picture's transition is taken up by the transition still running. The Mega
            # Drive runs a transition to its end before the next command, so bit2 tells the runtime
            # that this one is that case and the overlay goes on at once (the television way).
            during = later and on and (seq[index - 1]['event'].get('token') if index else None) in (0x1027, 0x1029)
            flush(); emit('PORT_OVERLAY', (4 if during else 0) | (2 if later else 0) | (1 if on else 0))
            scene['overlay_later' if later else 'overlay'] = 1 if on else 0
            if during: scene['overlay'] = 1
            if not on:
                # $12 clears the TM bit and $2D restores BG2's tiles: either way the overlay goes
                # off the screen (measured 2026-12-04: the casing goes at the $2D, 6 frames later).
                scene['overlay'] = 0
                scene['alone'] = 0
                scene['overlay_id'] = 0xFFFF
        elif token == 0x103A and effect == TV_OFF:
            # The television goes off: the picture closes to a point and the screen ends black.
            # The source turns BG1 off and leaves BG2 on, so a page here is on the overlay alone.
            flush(); emit('PORT_TV_OFF'); black = True; fade_resume = None; scene['lines_black'] = 1
            scene['alone'] = scene['overlay']
        elif token == 0x103A and effect == STATIC:
            # The television's static comes up where the picture was. The source's save holds the
            # scene, not the effect, so a page here resumes with the picture: the screen is neither
            # black nor the casing alone any more.
            flush(); emit('PORT_STATIC', 1); scene['static'] = 1
            black = False; scene['alone'] = 0; scene['lines_black'] = 0
        elif token == 0x103A and event['arguments'][0]['value'] == 7:
            # Venetian blinds closing from the bottom ($03:A6E4): the screen ends black.
            flush(); emit('PORT_SHUTTER'); black = True; scene['alone'] = 0; fade_resume = None; scene['lines_black'] = 1
        elif token == 0x103A and event['arguments'][0]['value'] == 17:
            flush(); emit('PORT_FLASH')
        elif token == 0x103A and effect == WHITEOUT:
            flush(); emit('PORT_WHITEOUT')
        elif token == 0x103A and effect == SIL_GOLD:
            flush(); set_sil_color(GOLD_TINT)
        elif token == 0x103A and effect == RED_WIPE:
            flush(); emit('PORT_RED_WIPE'); black = True; scene['alone'] = 0; fade_resume = None; scene['lines_black'] = 1
        elif token == 0x103A and event['arguments'][0]['value'] == 1:
            # Picture effect $01: the picture's colours to their tones (converter/common/luma_tone.py).
            # The runtime finds an MD colour's entry from its levels, which can put a colour near
            # white past the table's last tone; the source shows black there, so a picture that has
            # such a colour would need the source's colours themselves.
            if scene['bg'] in luma_black:
                raise ValueError(f"Picture {scene['bg']} has a colour past the tone table of $103A 1")
            flush(); emit('PORT_LUMA'); scene['palette_mode'] = 1
        elif token == 0x103A and effect == 36:
            # $24 ($03:DD97) takes the mode down (STZ $1CF2, TRB $1611 #$80FF). It does NOT end
            # the snow: the loop that draws it leaves only on mode 2, so with the mode down the
            # snow falls on until $25 puts the mode back and a fade-out ends it. Measured on the
            # source: $0D:8518 took the mode down 45 frames after the snow of $0D:8512 began, and
            # the snow was still falling 6,100 frames and three fade-outs later, to the end of the
            # span recorded (the way to ending 13, 2026-12-04).
            snow_mode = 0
        elif token == 0x103A and effect == 37:
            # $25 ($03:DDA6) is 36's counterpart: it puts the mode back up ($1CF2 = 1) and the
            # snow's bits with it ($1611 |= $8080). It loads no animation of its own, so it only
            # matters where one is still running - and there it gives the fade-out after it a way
            # to end the snow again. Measured on the source: $0C:F988 put the mode back up and
            # the fade-out of the command after it ($0C:F98C) ended the snow three frames later.
            snow_mode = 1 if scene['snow'] else 0
        elif token == 0x103A and effect in (8, 9, SNOW_STORM):
            flush()
            cursor = event['source_ready_cursor']
            phase = SNOW_WIND_PHASES.get((cursor['bank'], cursor['address']), 0)
            scene['snow'] = effect | (phase << 8)
            snow_mode = 1
            emit('SNOWSTART', scene['snow'])
        elif token == 0x103A and effect == SNOW_STORM_END:
            # The word that ends the storm. The source leaves its own fade-out ($03:C8C4) to the
            # $103A 0 that follows, which cancels it, so the snow goes in a frame.
            flush()
            if scene['snow']:
                scene['snow'] = 0
                snow_mode = 0
                emit('SNOWSTOP')
        elif token == 0x103A and effect == COLLAPSE_PREPARE:
            pass
        elif token == 0x103A and effect == COLLAPSE and active_controls:
            flush()
            for raw, md_id in list(active_controls.items()):
                collapses += 1
                emit('PORT_COLLAPSE', collapses); emit('PORT_COLLAPSE_SIL', md_id)
                del active_controls[raw]
                silhouette_slots[:] = [None if v == raw else v for v in silhouette_slots]
            sync_silhouettes()                  # the picture without them, under the sprites
            emit('PORT_COLLAPSE', 0)
        elif token == 0x103A and effect == NOISE:
            flush()
            people = [sil_map[raw]['steps'][-1]['md_id'] for raw in pending_sil] if black else list(active_controls.values())
            noise_people = list(pending_sil) if black else list(active_controls)
            noise_scenes += 1
            scene['noise'] = noise_scenes
            emit('PORT_NOISE', noise_scenes)
            for md_id in people: emit('PORT_NOISE_SIL', md_id)
        elif token == 0x103A and effect == 0 and scene['noise']:
            flush(); emit('PORT_NOISE', 0); scene['noise'] = 0
            # The source's noise takes its people: they stay loaded (their graphics blocks, a later
            # free) but are not seen on the pictures after it (MesenCE, the stabbing's two noises;
            # the MD drew them on the next picture).
            for raw in noise_people:
                if raw in pending_sil: pending_sil.remove(raw)
                active_controls.pop(raw, None)
                sil_tints.pop(raw, None)
            noise_people = []
            if unsynced(): sync_silhouettes()
        elif token == 0x103A and effect == WAVE:
            # The picture waves sideways ($03:913D) until $103A 0; the text goes on.
            flush(); emit('PORT_WAVE', 1); scene['wave'] = 1
        elif token == 0x103A and effect in SHAKES:
            # A shake moves the picture until $103A 0 ($21 and $4F until $103A $33 as well); the
            # text stands still. Which of the tables the runtime walks is this shake's place among
            # the ones the route runs, which is the order the data keeps them in (compile_port).
            if effect not in shakes:
                raise ValueError(f'Picture effect ${effect:02X} shakes the picture but has no table: '
                                 'converter/md/shake.py did not take it from the ROM')
            flush()
            if effect == ONE_SHOT_SHAKE:
                # It ends at its own sentinel, so nothing has to cancel it and the page after it is
                # not shaking: the scene keeps no shake for a resume to start again.
                emit('PORT_SHAKE', shakes.index(effect) + 1)
            else:
                shaking = effect
                scene['shake'] = shakes.index(effect) + 1
                emit('PORT_SHAKE', scene['shake'])
            # The car's shake and the fine tremble turn the snow while they shake ($5D42).
            if 'wind' in shake_data[effect] and scene['wind'] != shake_data[effect]['wind']:
                scene['wind'] = shake_data[effect]['wind']
                emit('PORT_WIND', scene['wind'])
        elif token == 0x103A and effect == SHAKE_STOP:
            # $33 only raises the flag, so it ends a shake that runs and does nothing where none does.
            flush()
            if scene['shake']:
                scene['shake'] = 0
                emit('PORT_SHAKE', 0)
                stop_shake()
        elif token == 0x103A and effect in winds:
            # $47-$4A choose which of the ROM's tables the snow's wind follows and do nothing else,
            # so the snow of the picture that comes next blows that way (snow_wind.py).
            flush()
            if scene['wind'] != winds[effect]:
                scene['wind'] = winds[effect]
                emit('PORT_WIND', scene['wind'])
        elif token == 0x103A and effect == FLASHES:
            # The screen flashes white at random intervals until $103A 0; the text stays readable.
            flush(); reveal_people(); emit('PORT_FLASHES', 1); scene['flashes'] = 1
        elif token == 0x103A and effect == STROBE:
            # The same, to the ROM's own table of frame counts, against the dark it fills first.
            flush(); reveal_people(); emit('PORT_FLASHES', STROBE_MODE); scene['flashes'] = STROBE_MODE
        elif token == 0x103A and effect == CURTAIN:
            # The curtains flap and the snow blows in through the window until $103A 0.
            flush(); emit('PORT_CURTAIN', 1); scene['curtain'] = 1
        elif token == 0x103A and effect == SWIRL:
            # The picture is drawn into the middle of the screen until the last dot arrives; the
            # text goes on under it. The dots borrow the tiles the snow's pool keeps (main.c), so a
            # swirl that ran with snow on the screen would take the grains' tiles: the way so far
            # has none, and a build that found one would have to give the dots tiles of their own.
            if scene['snow']:
                raise ValueError('A swirl ($103A $3B) runs while the snow falls: '
                                 'they share the VRAM tiles of the snow\'s pool')
            flush(); emit('PORT_SWIRL', 1); scene['swirl'] = 1
        elif token == 0x103A and effect == WHITEOUT_SLOW:
            # The slow whiteout runs frame by frame beside the story, so the pages over it are read
            # on the white. It ends by itself after its ramps and hold (275 frames), which is why it
            # is not kept in the page's scene: only this page starts it, and the $103A 0 that cancels
            # the source's finished task finds nothing left to stop here either.
            flush(); emit('PORT_WHITEOUT', 1)
        elif token == 0x103A and effect == 0 and (scene['snow'] or scene['wave'] or scene['shake']
                                                  or scene['flashes'] or scene['swirl']
                                                  or scene['curtain']):
            # $103A 0 ($03:BC51) finishes or cancels every effect slot, so it ends all that run: the
            # way behind the fifth later-play gate has one $103A 0 end both the shake and the flashes.
            flush()
            if scene['wave']:
                scene['wave'] = 0
                emit('PORT_WAVE', 0)
            if scene['shake']:
                scene['shake'] = 0
                emit('PORT_SHAKE', 0)
                stop_shake()
            if scene['flashes']:
                scene['flashes'] = 0
                emit('PORT_FLASHES', 0)
            if scene['swirl']:
                scene['swirl'] = 0
                emit('PORT_SWIRL', 0)
            if scene['curtain']:
                scene['curtain'] = 0
                emit('PORT_CURTAIN', 0)
            if scene['snow']:
                scene['snow'] = 0
                snow_mode = 0
                emit('SNOWSTOP')
        elif token == 0x103A and (effect in VIGNETTE_EFFECTS or vignette_ended):
            pass
        elif token == 0x103B and event['arguments'][0]['value'] == 4:
            # The MD shows the entry and goes on only with a name that leads to the
            # route's branch (list << 8 | branch).
            flush(); emit('PORT_CULPRIT', name_check(index))
        elif token == 0x103B and event['arguments'][0]['value'] == 36:
            # Engine service $24 ($00:9047) adds the ending to the bookmark's count (state service $18:
            # SRAM $70:007A + 1) and saves it (state service $03), before the ending's last pictures.
            flush(); emit('PORT_COUNT_ENDING')
        elif token == 0x103B and event['arguments'][0]['value'] == 1:
            # Engine service $01 starts the staff roll task ($01:D96D). It runs
            # beside the scenario, which goes on with the ending pictures.
            flush(); emit('PORT_CREDITS')
        elif token == 0x103B and event['arguments'][0]['value'] in option_services:
            # Engine services $23 and $27 ($00:A5BE, $00:A640) draw rows of the source's own that
            # look like a choice and wander the cursor over them without taking an answer. The text
            # waits while they run and goes on below the rows.
            flush(); emit('PORT_OPTION_ROWS', option_services.index(event['arguments'][0]['value']))
        elif 0x103C <= token <= 0x103E:
            shift = 10 - 5 * (token - 0x103C)       # blue, green, red
            next_tint = (next_tint or 0) & ~(31 << shift) | min(event['arguments'][0]['value'], 31) << shift
        elif token == 0x103A and event['arguments'][0]['value'] == 14:
            # Picture effect $0E: red runs down the black screen and fills it, and the text waits.
            # The argument: frames from the input to the first red, measured on the source.
            flush(); emit('PORT_RED', RED_DELAY); scene['red'] = 1
        elif token == 0x103A and effect in (TEXT_DISSOLVE, TEXT_DISSOLVE_ALL):
            flush(); emit('PORT_TEXT_DISSOLVE', 1 if effect == TEXT_DISSOLVE_ALL else 0)
        elif token == 0x103A and effect == END_GLYPH:
            flush(); emit('PORT_END_GLYPH', 0)
        elif token == 0x103A and effect == BLADES_CLOSE:
            # The text waits until the blades have closed the picture; they start after the
            # command, and no earlier after the input than on the source (from_input).
            flush(); input_delay(event); emit('PORT_BLADES', blades.CLOSE_DELAY)
        elif token == 0x103A and effect in SLIT_DOTS:
            # The text waits until the picture is closed; it stays hidden until the next one.
            flush(); input_delay(event); emit('PORT_SLIT', SLIT_DOTS[effect] << 8 | SLIT_CLOSE_DELAY)
        elif token == 0x103A and effect in SLIT_OPEN_DOTS:
            slit_open = SLIT_OPEN_DOTS[effect]
        elif token == 0x103A and effect == BAND_CLOSE:
            # The text waits until the picture is closed, as it does for the vertical slit.
            flush(); input_delay(event); emit('PORT_BAND', BAND_CLOSE_DELAY)
        elif token == 0x103A and effect == BAND_OPEN:
            band_open = True
        elif token == 0x103A and effect == BLADES_OPEN:
            blades_open = True
        elif token == 0x103A and effect == IRIS_CLOSE:
            # The text waits until the iris has closed; the picture is then hidden.
            flush(); input_delay(event)
            if scene.get('lens'): raise ValueError(f"The iris cannot close picture {scene['bg']} under a lens")
            emit('PORT_IRIS', 0)
            black = True; scene['alone'] = 0; fade_resume = None
        elif token == 0x103A and effect == IRIS_OPEN:
            iris_open = True
        elif token == 0x103A and event['arguments'][0]['value'] in (22, 34, 69):
            # Brightness fades of the picture-effect driver; their measured length when known
            # (0x2000 | frames), else the fast or slow MD fade.
            value = event['arguments'][0]['value']
            frames = effect_frames.get(str(value))
            flush(); input_delay(event)
            if scene.get('lines_black'):
                # The stretch or the blinds left the screen black with the picture's colours as they
                # were: the source's fade shows nothing and only takes its time. A fade here would
                # bring the picture back first.
                if frames: emit('WAIT', frames)
            else:
                emit('FADEOUT', 0x2000 | frames if frames else 1 if value == 69 else 0)
            black = True; scene['alone'] = 0; fade_resume = None
            silhouette_slots[:] = [None]*4
        elif audio and event.get('arguments') and event['arguments'][-1]['value'] in music and (
                token in (0x1041, 0x1042, 0x1043, 0x1044) or
                token == 0x1048 and (tuple(a['value'] for a in event['arguments']) in selections or section_start(event))):
            flush()
            raw_id = event['arguments'][-1]['value']
            if token in (0x1041, 0x1043, 0x1048):
                # $1048 at a song's section control starts the song from that section (its theme).
                song = sections[raw_id][1]['theme']['song'] if token == 0x1048 and section_start(event) else \
                    selections[(event['arguments'][0]['value'], raw_id)] if token == 0x1048 else \
                    sections[raw_id][1]['intro']['song'] if raw_id in sections else music[raw_id]
                if scene['ambience_layer'] != 0xFFFF:
                    # The other way round (a layer over a song) plays both: the layer holds the
                    # music's PCM channel and the song keeps its FM and PSG lines. A song that
                    # starts while the layer plays is untried: XGM2_play reloads the driver's
                    # streams, so the layer would have to be started again (portRestartLayer, as
                    # after a stop), and no way of the story does it.
                    raise ValueError(f'A song starts while a layered ambience plays, which is not '
                                     f'implemented: sound {raw_id} (song {song}) while layer '
                                     f'{scene["ambience_layer"]} plays')
                scene['bgm'] = song; scene['bgm_level'] = 128; active_sound = raw_id
                fading_song = None
                emit('BGM', scene['bgm'])
                if token == 0x1043: emit('BGMFADEIN_FRAMES', music_fade_frames(event['arguments'][0]['value'], audio['tempo'][str(raw_id)]))
            elif active_sound == raw_id:
                emit('BGMSTOP' if token == 0x1042 else 'BGMFADEOUT_FRAMES', 0 if token == 0x1042 else music_fade_frames(event['arguments'][0]['value'], audio['tempo'][str(raw_id)]))
                scene['bgm'] = 0xFFFF; active_sound = None
                fading_song = raw_id if token == 0x1044 else None
        elif (token == 0x1047 and event['arguments'][1]['value'] in sections and active_sound == event['arguments'][1]['value']
              and event['arguments'][0]['value'] == sections[active_sound][1]['control']):
            index, section = sections[active_sound]
            flush(); emit('PORT_BGM_SECTION', index)
            scene['bgm'] = section['theme']['song']    # a resume plays the next part from its start
        elif audio and token == 0x1047 and event['arguments'][1]['value'] in music and str(event['arguments'][0]['value']) in audio.get('volume_controls', {}):
            flush()
            raw_id = event['arguments'][1]['value']
            control = audio['volume_controls'][str(event['arguments'][0]['value'])]
            if raw_id == active_sound:
                target = control['target']
                if not 0 <= target <= 128: raise ValueError('Unsupported source volume scalar')
                scene['bgm_level'] = target
                if control['kind'] == 'level': emit('PORT_BGM_LEVEL', target)
                else:
                    emit('PORT_BGM_TARGET', target)
                    emit('PORT_BGM_RAMP', music_fade_frames(abs(control['rate']), audio['tempo'][str(raw_id)]))
        elif token == 0x1047 and event['arguments'][1]['value'] in sound_effects and str(event['arguments'][0]['value']) in sound_effects[event['arguments'][1]['value']].get('controls', {}):
            flush()
            raw_id=event['arguments'][1]['value']
            layered = scene['ambience_layer'] != 0xFFFF and scene['ambience_layer'] == current_effects.get(raw_id)
            if layered:
                # A layered sound's selector (sound 36's ending): the same on the layer's channel.
                effect_id=sound_effects[raw_id]['controls'][str(event['arguments'][0]['value'])]
                if effect_id is None:
                    emit('PORT_SFX_STOP', current_effects[raw_id])
                    scene['ambience_layer'] = 0xFFFF
                    sfx_released[raw_id] = event['arguments'][0]['value']
                    return
                if effect_id == current_effects.get(raw_id):
                    return
                emit('PORT_SFX_PLAY', effect_id | 0x8000)
                current_effects[raw_id] = effect_id
                scene['ambience_layer'] = effect_id if effects_by_id[effect_id]['loop'] else 0xFFFF
            elif active_ambience == raw_id:
                effect_id=sound_effects[raw_id]['controls'][str(event['arguments'][0]['value'])]
                if effect_id is None:       # a selector that ends the sound
                    emit('PORT_SFX_STOP', current_effects.get(raw_id, sound_effects[raw_id]['md_id']))
                    scene['ambience'] = 0xFFFF; active_ambience = None
                    sfx_released[raw_id] = event['arguments'][0]['value']
                    return
                if effect_id == current_effects.get(raw_id):
                    return
                effect=effects_by_id[effect_id]
                # Same ambience channel: an ending phrase replaces the loop.
                emit('PORT_SFX_PLAY',effect_id)
                current_effects[raw_id]=effect_id
                scene['ambience']=effect_id if effect['loop'] else 0xFFFF
                if not effect['loop']:active_ambience=None
        elif token in (0x1041, 0x1042, 0x1043, 0x1044, 0x1048) and event['arguments'][-1]['value'] in sound_effects:
            flush()
            raw_id = event['arguments'][-1]['value']; effect = sound_effects[raw_id]
            cursor = event['source_ready_cursor'].get('lorom', '')
            # $1048 (SOUND_PLAY_CONTROL) starts the sound with a selector already applied - the way
            # of $0B:BAB0 starts the ambience 162 with selector 3 at $0B:BC0A - so what the port
            # plays is the variant that selector's own rule rendered (data/audio's `controls`),
            # not the sound's plain loop.
            played = (effect['controls'][str(event['arguments'][0]['value'])] if token == 0x1048
                      else effect['md_id'])
            if played is None:
                raise ValueError(f'Sound {raw_id} is started at {cursor or "an unknown cursor"} with '
                                 f'selector {event["arguments"][0]["value"]}, which ends it: the '
                                 'source plays that selector\'s own short phrase, so the rule for it '
                                 'has to render that phrase instead of saying `stop`')
            if token in (0x1041, 0x1043, 0x1048):
                layer_here = effect.get('layer_start_cursor') == cursor
                emit('PORT_SFX_PLAY', played | (0x8000 if layer_here else 0))
                current_effects[raw_id]=played;sfx_released.pop(raw_id, None)
                fading_sfx.pop(raw_id, None)
                if effect.get('ambience_layer') or layer_here:
                    if scene['bgm'] != 0xFFFF:
                        lost = pcm_only_samples(scene['bgm'])
                        if lost:
                            raise ValueError(f'A layered ambience silences a song\'s only PCM line: '
                                             f'sound {raw_id} at {cursor or "an unknown cursor"} while '
                                             f'song {scene["bgm"]} plays, so sample(s) '
                                             f'{", ".join(str(s) for s in lost)} would go unheard')
                    scene['ambience_layer'] = played
                elif effects_by_id[played]['loop']:
                    scene['ambience'] = played; active_ambience = raw_id
            else:
                release = effect.get('fade_release', {})
                if token == 0x1044 and cursor == release.get('cursor'):
                    emit('PORT_SFX_PLAY', release['md_id'])
                else:
                    emit('PORT_SFX_STOP', current_effects.get(raw_id,effect['md_id']))
                # $1042 cuts the sound; $1044 leaves the source's own fade running, which is what a
                # $1046 on a markerless sound waits for.
                if token == 0x1044: fading_sfx[raw_id] = event['arguments'][0]['value']
                else: fading_sfx.pop(raw_id, None)
                if active_ambience == raw_id:
                    scene['ambience'] = 0xFFFF; active_ambience = None
                if scene['ambience_layer'] == effect['md_id']:
                    scene['ambience_layer'] = 0xFFFF
        elif (token == 0x1046 and event['arguments'][0]['value'] == active_sound and
              song_marker_reads.get(active_sound, 0) < len(song_markers.get(active_sound, []))):
            # The source waits for the song's next marker and the song goes on: wait until the song
            # has played as long (the frames from its start, measured on the source).
            frames = song_markers[active_sound][song_marker_reads[active_sound]]
            if not 0 < frames < 0x10000: raise ValueError('Invalid song marker frames')
            song_marker_reads[active_sound] += 1
            flush(); emit('PORT_BGM_WAIT', frames)
        elif (token == 0x1046 and event['arguments'][0]['value'] in song_markers
              and event['arguments'][0]['value'] != active_sound
              and event['arguments'][0]['value'] not in sound_effects):
            # A marker of a sound the build does not play at all (22 is silent on the source, so the
            # sequence is there to be timed by): the source waits for it, so the way waits as long.
            # The $1041 that starts it is next to the wait, so the frames measured from it are the
            # frames to wait here.
            raw_id = event['arguments'][0]['value']
            read = song_marker_reads.get(raw_id, 0)
            if read >= len(song_markers[raw_id]):
                raise ValueError(f'Sound {raw_id} has no marker {read} measured since its start: give it '
                                 f'that one in the music table\'s bgm_markers')
            frames = song_markers[raw_id][read]
            if not 0 < frames < 0x10000: raise ValueError('Invalid song marker frames')
            song_marker_reads[raw_id] = read + 1
            flush(); emit('WAIT', frames)
        elif (token == 0x1046 and event['arguments'][0]['value'] == fading_song
              and fading_song in markerless):
            # The source's $1046 ends when the sound stops, and a song whose sequence has no marker
            # ($E1) is stopped by the $1044 fade-out before it (sound 8 at ending 9, $0A:836E). The
            # engine waits for the fade's remainder, so nothing has to be measured: how long the
            # pages between the two commands took does not matter, on the source either.
            # A song that does have a marker keeps its own handling: the source's wait there ends at
            # the marker or at the fade, whichever comes first (45 and 68 on the route, LEFT_OUT).
            flush(); emit('PORT_BGM_FADE_WAIT', 0)
        elif (token == 0x1046 and event['arguments'][0]['value'] in music
              and event['arguments'][0]['value'] not in (active_sound, fading_song)):
            # The marker of a song that is not sounding on this way. $1046 reads the counter of the
            # sound's slot ($03EF+slot, raised by the sequence's $E1) and, where the sequence raises
            # none, waits for the sound itself to end (docs/music.md): a song the way has already
            # stopped answers at once, so neither the source nor the port waits here. The way to the
            # piano-wire scene does it at $0A:E046 with sound 8, which its own $1042 stopped 180
            # events earlier; the opening's songs (18, 45, 68) are the same case from the other side,
            # never started on the way at all.
            flush()
        elif (token == 0x1046 and event['arguments'][0]['value'] in sfx_released
              and effects_by_id[sound_effects[event['arguments'][0]['value']]['md_id']]['marker_min_frames']):
            # The way ended the sound with a $1047 selector just before the read. The source's slot
            # stays busy while the selector's release sounds, which the ROM's own driver was asked
            # with the same selector (build_route_sfx.py reads the way's own $1047), and the port
            # stopped its PCM there, so what is left of the source's wait is time alone.
            raw_id = event['arguments'][0]['value']
            frames = effects_by_id[sound_effects[raw_id]['md_id']]['marker_min_frames']
            sfx_released.pop(raw_id)
            flush(); emit('WAIT', frames)
        elif token == 0x1046 and event['arguments'][0]['value'] in fading_sfx:
            # The source's $1046 ends when the sound stops. A sound whose sequence raises no marker
            # ($E1) stops where the $1044 fade-out before this read reaches zero: the ambiences 32
            # ($0D:C072, the way of $0D:BAEC) and 63 ($0B:B59E, the piano-wire ways) are both faded
            # at rate 30 and then waited for. The frames of that fade come from the rate the command
            # names and the tempo of the ROM's own sequence, exactly as a song's fade does
            # (music_fade_frames); the port has already stopped its PCM at the $1044, since it has no
            # fade of its own, so what is left of the source's wait is time alone. Where the sound's
            # own end was measured and is sooner, the slot frees there instead, so that is the wait.
            raw_id = event['arguments'][0]['value']
            effect = effects_by_id[current_effects.get(raw_id, sound_effects[raw_id]['md_id'])]
            frames = music_fade_frames(fading_sfx.pop(raw_id), sound_effects[raw_id]['tempo'])
            # A sound whose sequence does raise a marker is the same read, with one more end to it:
            # whichever comes first, the fade or that marker, ends the source's wait. Sound 31 of
            # the epilogue ($0E:D816 fades it at rate 20, $0E:D83A reads it) answered no marker in
            # the 719 frames the measurement looked, and its fade is 171, so the fade is the end.
            limits = [frames, *(x for x in (effect['marker_min_frames'],
                                            effect['marker_frames'][0] if effect['marker_frames'] else 0)
                                if x)]
            if (not effect['marker_frames'] and not effect.get('markerless')
                    and effect.get('marker_limit', 0) < frames):
                raise ValueError(f'Sound {raw_id} raises a marker its measurement did not reach in '
                                 f'{effect.get("marker_limit", 0)} frames, and the fade before this '
                                 f'$1046 lasts {frames}: measure it further or give the entry its '
                                 'own marker_frames in data/audio/early-solution-sfx.json')
            flush(); emit('WAIT', min(limits))
        elif token == 0x1046 and event['arguments'][0]['value'] in sound_effects:
            raw_id = event['arguments'][0]['value']
            effect_id = current_effects.get(raw_id, sound_effects[raw_id]['md_id'])
            effect = effects_by_id[effect_id]
            # A finite selector release can own the marker even when the base loops.
            # The wait also needs what the source's read waits for: the frames from the sound's start
            # to the sequence's marker, or to its end where it raises none, measured on the ROM's own
            # driver (converter/md/build_route_sfx.py). Without them the port would wait only for its
            # PCM, which is shorter than the sequence, so leave the command to LEFT_OUT instead of
            # emitting a wait that is too short to be the source's.
            if not effect['loop'] and (effect['marker_frames'] or effect['marker_min_frames']):
                flush()
                emit('PORT_SFX_WAIT', effect_id)
            else:
                deferred.append(dict(node=item['node'], cursor=event['source_ready_cursor'],
                                     token=token, name=event.get('name'), arguments=event['arguments']))
        elif sil_map and 0x102B <= token <= 0x1036:
            flush()
            args = [a['value'] for a in event['arguments']]
            if token >= 0x1031:
                raw_id = args[0] + ((token-0x1031) % 3)*256
                load = token <= 0x1033
            else:
                raw_id = args[1] + ((token-0x102B)//2)*256
                load = token % 2 == 1
            # Speed 80 draws or clears the person like a blind on the source (127 changes at once).
            blind = token < 0x1031 and args[0] == 80 and not black
            if load:
                take_people_reset()
                color, next_tint = next_tint, None
                if not allocate_sil(raw_id):
                    if unsynced(): sync_silhouettes()
                    return
                if color is None: sil_tints.pop(raw_id, None)
                else: sil_tints[raw_id] = color
                if black:
                    if raw_id not in pending_sil: pending_sil.append(raw_id)
                elif not blind and len(sil_map[raw_id]['steps']) == 1 and joins_next(index, True):
                    active_controls[raw_id] = sil_map[raw_id]['steps'][0]['md_id']
                else:
                    if blind and len(sil_map[raw_id]['steps']) == 1:
                        emit('PORT_SIL_BLIND', blind_arg(sil_map[raw_id].get('allocation_slots', 1)))
                    elif not blind:
                        gap = swap_gap(index)
                        if gap: emit('WAIT', gap)
                    show_sil(raw_id)
            else:
                silhouette_slots[:] = [None if v == raw_id else v for v in silhouette_slots]
                if raw_id in pending_sil: pending_sil.remove(raw_id)
                sil_tints.pop(raw_id, None)
                if raw_id in active_controls:
                    del active_controls[raw_id]
                    if blind: emit('PORT_SIL_BLIND', blind_arg())
                    if blind or not joins_next(index, False): sync_silhouettes()
                elif unsynced() and not joins_next(index, False):
                    sync_silhouettes()
        elif token == 0x100D:
            chars = wait_chars(index, '\x0b') or None
        elif token in (0x1022, 0x1023):
            # $1022 n sets and $1023 n clears a working flag. The build takes the conditions on them
            # while compiling, so they need no code - except for a flag its ways disagree about where
            # they share code, which the runtime carries (runtime_working). Nothing reads one within a
            # page, so the write goes where it stands without ending the page; a bookmark holds the
            # flags, so a resume past it starts with them as this play left them.
            if event['arguments'][0]['value'] in runtime_working:
                if event['arguments'][0]['value'] >= WORKING_FLAGS:
                    raise ValueError(f"The working flag {event['arguments'][0]['value']} is past the "
                                     f'{WORKING_FLAGS} a bookmark holds')
                emit('PORT_SET_WORK' if token == 0x1022 else 'PORT_CLEAR_WORK',
                     event['arguments'][0]['value'])
        elif token != 0x1016:
            deferred.append(dict(node=item['node'], cursor=event['source_ready_cursor'], token=token,
                                 name=event.get('name'), arguments=event.get('arguments', [])))
        if chars is not None:
            text += chars; runs.append(chars)
            sources.append(dict(cursor=event['source_ready_cursor'], control=token))
    STATE = ('blades_open', 'iris_open', 'slit_open', 'band_open', 'morph', 'current_effects', 'sfx_released', 'vignette', 'fade_runs', 'active_ambience', 'active_sound', 'fading_song',
             'song_marker_reads', 'pending_sil', 'black', 'active_controls', 'overlay_fade_max', 'picture_effect', 'palette_full',
             'silhouette_slots', 'scene', 'text', 'runs', 'sources', 'screen_runs', 'hidden', 'fresh', 'quote',
             'suppress', 'skip_line_feed', 'skip_clear_wait', 'skip_echo', 'glyph_frames', 'title',
             'next_tint', 'sil_tints', 'noise_people', 'people_reset')

    def snapshot():
        return deepcopy(dict(blades_open=blades_open, iris_open=iris_open, slit_open=slit_open, band_open=band_open, morph=morph, current_effects=current_effects, sfx_released=sfx_released, vignette=vignette,
                             fade_runs=fade_runs, active_ambience=active_ambience, active_sound=active_sound, fading_song=fading_song,
                             song_marker_reads=song_marker_reads, pending_sil=pending_sil, black=black, active_controls=active_controls,
                             overlay_fade_max=overlay_fade_max, picture_effect=picture_effect, palette_full=palette_full,
                             silhouette_slots=silhouette_slots, scene=scene, text=text, runs=runs, sources=sources,
                             screen_runs=screen_runs, hidden=hidden, fresh=fresh, quote=quote, suppress=suppress,
                             skip_line_feed=skip_line_feed, skip_clear_wait=skip_clear_wait,
                             skip_echo=skip_echo, glyph_frames=glyph_frames, title=title,
                             next_tint=next_tint, sil_tints=sil_tints, noise_people=noise_people,
                             people_reset=people_reset))

    def restore(state):
        nonlocal blades_open, iris_open, slit_open, band_open, morph, current_effects, sfx_released, vignette, fade_runs, active_ambience, active_sound, fading_song, song_marker_reads, pending_sil, black, \
            active_controls, overlay_fade_max, picture_effect, palette_full, silhouette_slots, scene, text, runs, \
            sources, screen_runs, hidden, fresh, quote, suppress, skip_line_feed, skip_clear_wait, \
            skip_echo, glyph_frames, title, next_tint, sil_tints, noise_people, fade_resume, gate_resume, people_reset
        state = deepcopy(state)
        fade_resume = gate_resume = None
        gate_cursors.clear()
        (blades_open, iris_open, slit_open, band_open, morph, current_effects, sfx_released, vignette, fade_runs, active_ambience, active_sound, fading_song, song_marker_reads, pending_sil, black,
         active_controls, overlay_fade_max, picture_effect, palette_full, silhouette_slots, scene, text, runs,
         sources, screen_runs, hidden, fresh, quote, suppress, skip_line_feed, skip_clear_wait,
         skip_echo, glyph_frames, title, next_tint, sil_tints, noise_people, people_reset) = (state[name] for name in STATE)

    def same(a, b):
        # The route's code after the merge must fit both ways. The run counts of the fade timing
        # are per way; one-shot sounds may differ, the current sound of a raw ID both ways may not.
        # The chapter is the runtime's (PORT_CHAPTER), so a way that passed a title of its own fits
        # the same code and keeps its own chapter until the next title.
        if any(a[name] != b[name] for name in STATE
               if name not in ('fade_runs', 'current_effects', 'song_marker_reads', 'scene')):
            return False
        if any(a['scene'][k] != b['scene'][k] for k in a['scene']
               if k not in ('chapter', 'chapter_number')) or set(a['scene']) != set(b['scene']):
            return False
        return all(a['current_effects'][k] == b['current_effects'][k]
                   for k in set(a['current_effects']) & set(b['current_effects']))

    def futures(items, tail):
        # A value for each position that stands for the events from there to the end of the route.
        result = [tail] * (len(items) + 1)
        for i in range(len(items) - 1, -1, -1):
            cursor = items[i]['event']['source_ready_cursor']
            here = (items[i]['node'], items[i].get('event_index'), cursor['bank'], cursor['address'], cursor['bit_buffer'])
            result[i] = hash((here, result[i + 1]))
        return result

    branches = route.get('branches', [])
    name_checks = {}          # the chained choices of every name check, by cursor
    answer_steps = {}         # the same, read by the choice compiler
    route_future = futures(events, 0) if branches else None
    # Code that a branch may jump into: (the events ahead, the state) -> program position. The route
    # is offered from each merge on; each compiled branch offers all of its positions.
    window = {i for b in branches if b['merge']
              for i in range(b['merge']['index'], min(len(events), b['merge']['index'] + BRANCH_SYNC_EVENTS))}
    entries = {}
    for index, item in enumerate(events):
        if index in window: entries.setdefault(route_future[index], []).append((snapshot(), len(program)))
        compile_event(index, item)
    flush()
    emit('END')
    # Each branch goes after the route: from the state after its choice through its events and the
    # route from the merge, until the events ahead and the state are those of code already compiled
    # (the route, or another branch that rejoins the same way); then it jumps there. A branch with
    # an ending of its own has only its events ahead and ends with them.
    # A branch is compiled once per copy of its choice - per state a way reaches that choice in
    # (branch_copies) - because its code goes on from that state. Compiling one may make a copy of
    # another choice, so this goes round until no copy is left to compile, and the GOTOs of every
    # way into a copy are patched afterwards, since a way may walk the choice after it was compiled.
    starts, compiled, made = {}, set(), set()
    while True:
        work = [(here, n) for here, copies in branch_copies.items() for n in range(len(copies))
                if (here, n) not in compiled]
        # A condition with a way of a later play is compiled where it sits, so its state is known
        # once the code it sits in has been compiled: on the route that is the first pass, but
        # inside a branch it is that branch's turn, which can come in this round or a later one
        # (`$09:804C`, the flag 44 gate inside a branch of a branch). Such a condition waits for the
        # state instead of being taken now, and only a condition still waiting when there is no work
        # left is one the build never reaches.
        ready = [here for here in branch_jumps if (here, None) not in compiled and here in branch_states]
        waiting = [here for here in branch_jumps if (here, None) not in compiled and here not in branch_states]
        work += [(here, None) for here in ready]
        if not work:
            if waiting:
                raise ValueError('Branch choice(s) not compiled: '
                                 + ', '.join(f'{node} {cursor}' for node, cursor in sorted(waiting)))
            break
        for here, copy in work:
            compiled.add((here, copy))
            for at, branch in enumerate(branches):
                if (branch['choice']['node'], tuple(branch['choice']['cursor'])) != here:
                    continue
                if by_state(branch) != (copy is not None):
                    continue
                if copy is None:
                    state, names = branch_states[here], branch_slots[here]
                else:
                    state, names = branch_copies[here][copy]['state'], branch_copies[here][copy]['names']
                made.add(at)
                compiling = at
                restore(state)
                name_slots.clear(); name_slots.update(names)
                context = branch_context(route, branch, copy or 0)
                starts[(here, copy, None if branch.get('condition') else branch['option'])] = len(program)
                if branch['merge']:
                    merge = branch['merge']['index']
                    seq = branch['events'] + events[merge:]
                    ahead = futures(branch['events'], route_future[merge])[:-1] + route_future[merge:]
                else:
                    seq = list(branch['events'])
                    ahead = futures(seq, 0)
                for index, item in enumerate(seq):
                    state = snapshot()
                    target = next((pc for other, pc in entries.get(ahead[index], []) if same(state, other)), None)
                    if target is not None:
                        emit('GOTO', target)
                        break
                    entries.setdefault(ahead[index], []).append((state, len(program)))
                    compile_event(index, item)
                else:
                    if branch['merge']: raise ValueError(f"Branch to {branch['target']} never reaches the route's state")
                    flush()
                    emit('END')
                seq, compiling = events, None
    if made != set(range(len(branches))):
        raise ValueError('Branches whose choice the build never walks: ' + ', '.join(
            f"{branches[at]['choice']['node']} {branches[at].get('option')}"
            for at in sorted(set(range(len(branches))) - made)))
    for here, copies in branch_copies.items():
        for n, entry in enumerate(copies):
            for group in entry['slots']:
                for option, group_slots in group.items():
                    for slot in group_slots:
                        program[slot] = starts[(here, n, option)]
    for here, group in branch_jumps.items():
        for option, slot in group.items():
            program[slot] = starts[(here, None, option)]
    ids = [tuple(p['key']) for p in pages]
    if len(ids) != len(set(ids)): raise ValueError('Duplicate route resume key')
    # The ROM holds a program counter as an instruction number (`by_instruction` below), so the
    # program may be twice as long as a word of argument could address.
    if len(program) >= 2 * 65536: raise ValueError('Program exceeds the u16 instruction PC')
    unknown = not_left_out(deferred) if strict else []
    if unknown:
        raise ValueError('Commands without code on the ways: ' + '; '.join(
            f"${u['token']:04X} {[a.get('value') for a in u.get('arguments', [])]} at {u['cursor'].get('lorom', u['cursor'])} ({u['node']})"
            for u in unknown[:20]))
    if delay_misses:
        keys = sorted(set(delay_misses))
        print(f'BG input delay: no measurement for {len(delay_misses)} of '
              f'{len(delay_misses) + delay_hits} fades: '
              + ' '.join(keys[:40]) + (' ...' if len(keys) > 40 else ''))
    return (pages, deferred, program, pcs, chapters, list(name_checks.values()),
            [dict(cursor=list(cursor), page=page) for cursor, page in sorted(gate_pages.items())])
