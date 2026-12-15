/* The MSX2 music player: the songs on MSX-MUSIC (YM2413) and the PSG, shown as MGSP shows them.
 *
 * The MSX's counterpart of the Mega Drive's XGM player and the Game Gear's own.
 * Each song is the runtime's own stream of register writes
 * (converter/msx/msx_music.py: a group a frame, a wait between the groups, 0xFE for the next bank and
 * 0xFF for the loop), played from the frame interrupt exactly as the game's music.c plays it, so what
 * is heard is what the game will play. What is shown is read back from the writes themselves: the
 * YM2413's f-number and block ($10-$18, $20-$28) give the note, its $30-$38 the instrument and the
 * volume; the PSG's tone period (0-5), mixer (7) and volumes (8-10) do the same for its three channels.
 * A song in rhythm mode ($0E bit 5) plays the chip's five drums on its channels 7 to 9: its hits are $0E's
 * own bits (BD $10, SD $08, TOM $04, CYM $02, HH $01) and its volume $36 (BD), $37 (SD low, HH high) and
 * $38 (CYM low, TOM high). The BD takes channel 7's f-number, the SD and the HH channel 8's, the TOM and
 * the CYM channel 9's, so a tuned drum shows the note it is tuned to (2026-11-29).
 *
 * SCREEN 5 (256 x 212 dots), with an MGSP-style browser: two small keyboards and the channel meters
 * above, a now-playing strip, and a scrollable ten-row song list. The cursor and the playing song are
 * independent. UP/DOWN moves the cursor, LEFT/RIGHT pages, RETURN/SPACE plays it, ESC stops.
 */
#include "songs.h"                 /* build.py computes the sizes from the catalogue */
#define ALBUM 1

__sfr __at 0xA0 PSG_ADDRESS;
__sfr __at 0xA1 PSG_DATA;

#define DATA_WINDOW ((const unsigned char *)0x8000)
#define PSG_MARK 0x40
#define WAIT 0x80
#define REPEAT 0xFD              /* the group at the offset that follows, then on from here */
#define NEXT_BANK 0xFE
#define LOOP 0xFF
#define FM_CHANNELS 9
#define PSG_CHANNELS 3
#define DRUMS 5                  /* the chip's own five, on its channels 7 to 9 in rhythm mode */
#define MELODIC 6                /* the channels left for a melody while rhythm mode plays them */
#define CHANNELS (FM_CHANNELS + PSG_CHANNELS + DRUMS)
#define FIRST_DRUM (FM_CHANNELS + PSG_CHANNELS)
#define LOWEST 24                /* the lowest note the PSG's search knows (C1) */
#define DELAY 30                 /* frames before a song starts */
#define NO_SONG 0xFF              /* also the recording marker before the first song */
#define WIDTH 128                /* bytes a line: SCREEN 5 holds two dots in each */
#define LINES 212
#define OCTAVES 8                /* the keyboards: C1 to B8 */
#define KEYS_X 14
#define KEYS_Y_FM 25
#define KEYS_Y_PSG 43
#define KEY_STEP 2
#define KEY_WIDTH (OCTAVES * 7 * KEY_STEP)
#define KEY_H 12
#define BLACK_H 7
#define METERS 17                /* FM 1-9, the five drums, PSG 1-3 */
#define METER_X 132
#define METER_W 5
#define METER_STEP 7
#define METER_TOP 28
#define SEG 2                    /* one lit dot and one gap per step */
#define BOX_Y (METER_TOP + 15 * SEG + 1)
#define BOX_H 5
#define LABEL_Y (BOX_Y + BOX_H)
#define LIST_Y 90
#define LIST_ROWS 10
#define ROW_H 10
#define LIST_H (LIST_ROWS * ROW_H)
#define ROW_X 6
#define ROW_W 240
#define TITLE_CHARS 31
/* The colours (palette_set): dark page, violet/cyan rails, warm selection. */
#define C_PAGE 1
#define C_WHITE 2
#define C_BLACK 3
#define C_FM 4
#define C_DRUM 5
#define C_PSG 6
#define C_ON 7
#define C_OFF 8
#define C_BAR 9
#define C_TEXT 10
#define C_DIM 11
#define C_TITLE 12
#define C_SELECT 13
#define C_RAIL 14
#define C_EDGE 15

/* player.s */
unsigned char fm_find(void);
void opll_write(void);
void bank_apply(void);
void vdp_screen5(void);
void vram_write(void);
void vdp_rect(void);
void vdp_copy(void);
void font_copy(void);
void palette_set(void);
unsigned char keys_read(void);
extern unsigned char fm_kind, opll_reg, opll_value, bank_want, vram_page, keys_row;
extern unsigned int vram_at;
extern unsigned char vram_len;
extern const unsigned char *vram_src;
extern unsigned int rect_x, rect_y, rect_w, rect_h, copy_sx, copy_sy;
extern unsigned char rect_colour, rect_command, copy_dir, copy_command, font[];
extern const unsigned char *palette_src;

/* Expose both table addresses in the linker's symbols for msx_player.py.
   The song table is eight bytes per entry; SDCC's int and pointer are 16 bits. */
struct song {
    unsigned char bank;
    unsigned int at, frames;
    unsigned char ends;
    const char *name;
};
_Static_assert(sizeof(struct song) == 8, "See SONG in msx_player.py");
const struct song songs[SONG_COUNT] = {{0}};

static const unsigned char *pos;
static const unsigned char *resume;      /* where a REPEAT came from: the group after it */
static unsigned char bank, wait_frames, number;
static volatile unsigned char loops, tick, playing;
static unsigned char volume[CHANNELS];           /* 0-15, 15 the loudest */
static unsigned char note[CHANNELS];             /* the MIDI key, 0 for none */
static unsigned char instrument[FM_CHANNELS];
static unsigned char fnum_low[FM_CHANNELS], fnum_high[FM_CHANNELS];
static unsigned char psg_fine[PSG_CHANNELS], psg_coarse[PSG_CHANNELS], psg_mixer = 0xFF;
static unsigned char shown_note[CHANNELS];
static unsigned char rhythm, drum_keys;          /* rhythm mode, and which drums are sounding ($0E) */
static unsigned char drum_level[DRUMS];          /* 0-15 from $36-$38: a drum's own volume */
static unsigned char drum_show[DRUMS];           /* the meter, which falls after the hit as the drum does */
#define DRUM_FALL 2                              /* steps a frame: a hit of the chip's drums lasts 3 to 7.
                                                    Three a frame left a quiet hit (301's snare on the SD,
                                                    12 dB under its TOM) on the screen for two frames. */
static unsigned char shown_rhythm = 0xFF;        /* the layout on the screen, redrawn when it changes */
volatile unsigned int frames;
static unsigned char line[WIDTH];
static unsigned char level[CHANNELS];           /* the meter: a melody's falls once its key is up */
static unsigned char shown_level[CHANNELS];
static unsigned int shown_seconds = 0xFFFF;
static unsigned char shown_loops = 0xFF;
static unsigned char selected, first_row;
static unsigned char shown_selection = NO_SONG, shown_first = NO_SONG, shown_playing = NO_SONG;
#define KEY_FALL 1

/* The chip's five drums in the order of $0E's bits, each with that bit and the channel whose f-number
   tunes it (the BD its own, the SD and the HH channel 8's, the TOM and the CYM channel 9's). */
static const unsigned char DRUM_BIT[DRUMS] = {0x10, 0x08, 0x04, 0x02, 0x01};
static const unsigned char DRUM_TUNE[DRUMS] = {6, 7, 8, 8, 7};
/* A drum shows a note only where what is heard follows the one it is given: the BD sounds that note and
   the TOM five times it (28 semitones up). The SD, the CYM and the HH are noise of their own band, and
   the f-number they share says nothing about them. */
#define NO_PITCH 0xFF
static const unsigned char DRUM_LIFT[DRUMS] = {0, NO_PITCH, 28, NO_PITCH, NO_PITCH};
const char titles[TITLE_BYTES] = {0};  /* space formerly occupied by the title literals */

/* How far the fade at the end of a track has come, in volume steps (0 while the track plays). The album
   run (the user, 2026-11-29: let each song come round into its loop a little, fade it out, then a second
   of silence before the next) takes every volume the stream writes down by this much, so the fade is the
   chips' own and the meters show it. The YM2413 counts its volume the other way (0 is loudest), so the
   step is added there and taken off the AY's amplitude. */
static unsigned char fade;

static unsigned char quieter(unsigned char volume)      /* the YM2413's 0-15, 0 the loudest */
{
    unsigned int down = (unsigned int)volume + fade;
    return (unsigned char)(down > 15 ? 15 : down);
}

static unsigned char softer(unsigned char amplitude)    /* the AY's 0-15, 15 the loudest */
{
    return (unsigned char)(amplitude > fade ? amplitude - fade : 0);
}

static void opll(unsigned char reg, unsigned char value)
{
    if (fade && reg >= 0x30 && reg <= 0x38) {
        /* $36-$38 are two drum volumes each while rhythm mode plays them, and an instrument with its
           volume otherwise. */
        if (rhythm && reg >= 0x36)
            value = (unsigned char)((quieter((unsigned char)(value >> 4)) << 4)
                                    | quieter((unsigned char)(value & 0x0F)));
        else
            value = (unsigned char)((value & 0xF0) | quieter((unsigned char)(value & 0x0F)));
    }
    opll_reg = reg;
    opll_value = value;
    opll_write();
}

static void psg(unsigned char reg, unsigned char value)
{
    if (fade && reg >= 8 && reg <= 10)
        value = (unsigned char)((value & 0xF0) | softer((unsigned char)(value & 0x0F)));
    if (reg == 7)
        value = (unsigned char)((value & 0x3F) | 0x80); /* MSX's joystick input/output port directions */
    PSG_ADDRESS = reg;
    PSG_DATA = value;
}

/* ---- the screen ---- */

/* The colours, as the V9938 takes them (0RRR0BBB, 00000GGG): 0 the backdrop, then C_PAGE... */
static const unsigned char PALETTE[32] = {
    0x00, 0x00,  0x00, 0x00,  0x66, 0x07,  0x12, 0x01,  0x71, 0x04,  0x71, 0x06,  0x27, 0x06,  0x47, 0x03,
    0x24, 0x01,  0x13, 0x01,  0x66, 0x06,  0x35, 0x04,  0x77, 0x07,  0x73, 0x05,  0x37, 0x02,  0x47, 0x06};
static const unsigned char WHITE_OF[12] = {0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6};
static const unsigned char SHARP[12] = {0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0};
static const char SLOT_LABEL[] = "123456789BSTCH123";

static void fill(unsigned int x, unsigned int y, unsigned int w, unsigned int h, unsigned char colour)
{
    rect_x = x;
    rect_y = y;
    rect_w = w;
    rect_h = h;
    if ((x | w) & 1) {
        rect_colour = colour;
        rect_command = 0x80;             /* LMMV: dots */
    } else {
        rect_colour = (unsigned char)((colour << 4) | colour);
        rect_command = 0xC0;             /* HMMV: aligned pairs of dots */
    }
    vdp_rect();
}

/* Six dots per BIOS character (the ASCII glyphs in SCREEN 0 use six dots). Pack a scanline first
   to avoid a VDP address write for every glyph's row. Interrupts can run between bursts; x is even. */
static void text6(unsigned int x, unsigned char y, const char *s, unsigned char fg, unsigned char bg)
{
    unsigned char r, pairs[4];
    unsigned int at = (unsigned int)y * WIDTH + (x >> 1);
    pairs[0] = (unsigned char)((bg << 4) | bg);
    pairs[1] = (unsigned char)((bg << 4) | fg);
    pairs[2] = (unsigned char)((fg << 4) | bg);
    pairs[3] = (unsigned char)((fg << 4) | fg);
    for (r = 0; r < 8; r++, at += WIDTH) {
        const char *ch = s;
        const unsigned char *pixels = font + r;
        unsigned char *out = line;
        while (*ch) {
            unsigned char bits = pixels[(unsigned int)(unsigned char)*ch++ << 3];
            *out++ = pairs[bits >> 6];
            *out++ = pairs[(bits >> 4) & 3];
            *out++ = pairs[(bits >> 2) & 3];
        }
        if (out == line)
            break;
        vram_at = at;
        vram_src = line;
        vram_len = (unsigned char)(out - line);
        vram_write();
    }
}

static void digits2(char *out, unsigned int value)
{
    out[0] = (char)('0' + (value / 10) % 10);
    out[1] = (char)('0' + value % 10);
}

/* A channel's meter: FM 1-9, then the drums, then the PSG. */
static unsigned char slot_of(unsigned char channel)
{
    if (channel < FM_CHANNELS)
        return channel;
    if (channel < FIRST_DRUM)
        return (unsigned char)(FM_CHANNELS + DRUMS + channel - FM_CHANNELS);
    return (unsigned char)(FM_CHANNELS + channel - FIRST_DRUM);
}

static unsigned char kind_colour(unsigned char channel)
{
    if (channel < FM_CHANNELS)
        return C_FM;
    return channel < FIRST_DRUM ? C_PSG : C_DRUM;
}

static unsigned int key_x(unsigned char key)
{
    unsigned char step = (unsigned char)((key - LOWEST) % 12), octave = (unsigned char)((key - LOWEST) / 12);
    return KEYS_X + ((unsigned int)octave * 7 + WHITE_OF[step]) * KEY_STEP + SHARP[step];
}

static unsigned char white_width(unsigned char step)
{
    /* Leave a dark division at E-F and B-C, where no black key divides the whites. */
    return (unsigned char)(step == 4 || step == 11 ? 1 : KEY_STEP);
}

/* The colour a key shows now on its keyboard: the first channel holding it, or its own. */
static unsigned char key_colour(unsigned char key, unsigned char psg_side)
{
    unsigned char k;
    for (k = 0; k < CHANNELS; k++)
        if (note[k] == key && (k >= FM_CHANNELS && k < FIRST_DRUM) == psg_side)
            return kind_colour(k);
    return SHARP[(key - LOWEST) % 12] ? C_BLACK : C_WHITE;
}

static void draw_key(unsigned char key, unsigned char psg_side)
{
    unsigned char step, colour;
    unsigned int x, y = psg_side ? KEYS_Y_PSG : KEYS_Y_FM;
    if (key < LOWEST || key >= LOWEST + 12 * OCTAVES)
        return;
    step = (unsigned char)((key - LOWEST) % 12);
    x = key_x(key);
    colour = key_colour(key, psg_side);
    if (SHARP[step]) {
        fill(x, y, 1, BLACK_H, colour);
    } else {
        fill(x, y, white_width(step), KEY_H, colour);
        /* the black keys over this white one keep their own colour */
        if (step > 0 && SHARP[step - 1])
            draw_key((unsigned char)(key - 1), psg_side);
        if (step < 11 && SHARP[step + 1])
            draw_key((unsigned char)(key + 1), psg_side);
    }
}

/* A meter's columns, drawn once in page 1 (not shown): all its steps lit, and all of them out. */
#define COLUMN_Y 300              /* page 1, below the song's number at its first byte (msx_music_player.SONG_MARK) */
#define COLUMN_ON_X 0
#define COLUMN_OFF_X 8

static void copy(unsigned int sx, unsigned int sy, unsigned int x, unsigned int y, unsigned int w, unsigned int h)
{
    copy_sx = sx;
    copy_sy = sy;
    rect_x = x;
    rect_y = y;
    rect_w = w;
    rect_h = h;
    copy_dir = 0;
    copy_command = ((sx | x | w) & 1) ? 0x90 : 0xD0;
    vdp_copy();
}

static void columns(void)
{
    unsigned char k;
    fill(0, COLUMN_Y, 16, 15 * SEG, C_PAGE);
    for (k = 0; k < 15; k++) {
        fill(COLUMN_ON_X, COLUMN_Y + (unsigned int)k * SEG, METER_W, SEG - 1, k < 4 ? C_EDGE : C_ON);
        fill(COLUMN_OFF_X, COLUMN_Y + (unsigned int)k * SEG, METER_W, SEG - 1, C_OFF);
    }
}

/* The keyboard, drawn once in page 1 (KEYBOARD_Y) and copied to its place: a redraw is one copy, where
   drawing it is about a hundred fills. */
#define KEYBOARD_Y 400

static void keyboard_template(void)
{
    unsigned char k;
    fill(KEYS_X, KEYBOARD_Y, KEY_WIDTH, KEY_H, C_PAGE);
    for (k = 0; k < 12 * OCTAVES; k++)
        if (!SHARP[k % 12])
            fill(key_x((unsigned char)(LOWEST + k)), KEYBOARD_Y, white_width(k % 12), KEY_H, C_WHITE);
    for (k = 0; k < 12 * OCTAVES; k++)
        if (SHARP[k % 12])
            fill(key_x((unsigned char)(LOWEST + k)), KEYBOARD_Y, 1, BLACK_H, C_BLACK);
}

static void keyboard(unsigned int y)
{
    copy(KEYS_X, KEYBOARD_Y, KEYS_X, y, KEY_WIDTH, KEY_H);
}

/* Whether a channel plays in the song's mode: rhythm mode takes FM 7-9 for the chip's drums. */
static unsigned char visible(unsigned char channel)
{
    if (channel < FM_CHANNELS)
        return (unsigned char)(rhythm ? channel < MELODIC : 1);
    return (unsigned char)(channel < FIRST_DRUM ? 1 : rhythm);
}

static unsigned char idle(unsigned char slot)
{
    /* rhythm mode takes FM 7-9 for its drums; without it the drums are silent */
    return (unsigned char)(rhythm ? (slot >= MELODIC && slot < FM_CHANNELS)
                                  : (slot >= FM_CHANNELS && slot < FM_CHANNELS + DRUMS));
}

/* The steps between what the meter shows and `loud` (one copy of the lit or the dark column), and its box. */
static void meter(unsigned char channel)
{
    unsigned char slot = slot_of(channel), loud = level[channel], was = shown_level[slot];
    unsigned int x = METER_X + (unsigned int)slot * METER_STEP;
    unsigned char from = was < loud ? was : loud, to = was < loud ? loud : was;
    if (from < to) {
        /* steps from..to - 1 are the rows from the top 15 - to .. 15 - from */
        unsigned int top = (unsigned int)(15 - to) * SEG;
        copy(loud > was ? COLUMN_ON_X : COLUMN_OFF_X, COLUMN_Y + top, x, METER_TOP + top, METER_W,
             (unsigned int)(to - from) * SEG);
    }
    if ((was == 0) != (loud == 0))
        fill(x + 1, BOX_Y + 1, METER_W - 2, BOX_H - 2, loud ? kind_colour(channel) : C_PAGE);
    shown_level[slot] = loud;
}

static void meters(void)
{
    unsigned char s, previous = shown_rhythm;
    shown_rhythm = rhythm;
    for (s = 0; s < METERS; s++) {
        unsigned int x = METER_X + (unsigned int)s * METER_STEP;
        char label[2];
        if (previous != 0xFF && (s < MELODIC || s >= FM_CHANNELS + DRUMS))
            continue;                       /* only FM 7-9 and the five drums change with the mode */
        if (idle(s))
            fill(x, METER_TOP, METER_W, 15 * SEG, C_PAGE);
        else
            copy(COLUMN_OFF_X, COLUMN_Y, x, METER_TOP, METER_W, 15 * SEG);
        fill(x, BOX_Y, METER_W, BOX_H, idle(s) ? C_PAGE : C_OFF);
        fill(x + 1, BOX_Y + 1, METER_W - 2, BOX_H - 2, C_PAGE);
        label[0] = SLOT_LABEL[s];
        label[1] = 0;
        text6(x & ~1u, LABEL_Y, label, idle(s) ? C_DIM : C_TEXT, C_PAGE);
        shown_level[s] = 0;
    }
}

/* What a PSG channel is playing, from the mixer: its tone, its noise, or both. */
static unsigned char psg_kind(unsigned char which)
{
    return (unsigned char)((((psg_mixer >> which) & 1) ? 0 : 1)
                           | (((psg_mixer >> (3 + which)) & 1) ? 0 : 2));
}

static void song_row(unsigned char row, unsigned int which, unsigned char active)
{
    unsigned char y = (unsigned char)(LIST_Y + row * ROW_H);
    unsigned char bg = which == selected ? C_SELECT : C_PAGE;
    char label[6 + TITLE_CHARS + 1];
    const char *name;
    unsigned char k = 0;
    fill(ROW_X, y, ROW_W, ROW_H, bg);
    if (which >= SONG_COUNT)
        return;
    label[0] = (which == active) ? '>' : ' ';
    label[1] = ' ';
#if SONG_COUNT >= 100
    label[2] = (which >= 99) ? (char)('0' + (which + 1) / 100) : ' ';
#else
    label[2] = ' ';
#endif
    digits2(label + 3, which + 1);
    label[5] = ' ';
    name = songs[which].name;
    while (k < TITLE_CHARS && name[k]) {
        label[6 + k] = name[k];
        k++;
    }
    label[6 + k] = 0;
    text6(ROW_X, y + 1, label, which == selected ? C_PAGE : (which == active ? C_EDGE : C_TEXT), bg);
}

static void scrollbar(void)
{
    fill(246, LIST_Y, 6, LIST_H, C_BAR);
#if SONG_COUNT > LIST_ROWS
    {
        const unsigned int span = (LIST_H * LIST_ROWS / SONG_COUNT < 7) ? 7 : LIST_H * LIST_ROWS / SONG_COUNT;
        unsigned int y = (LIST_H - span) * first_row / (SONG_COUNT - LIST_ROWS);
        fill(248, LIST_Y + y, 3, span, C_EDGE);
    }
#endif
}

/* Move overlapping rows with a byte-aligned VDP copy. Going down through the list moves pixels up;
   the reverse copies from the bottom first so it doesn't overwrite its source. */
static void scroll_rows(int offset)
{
    unsigned int distance = (unsigned int)(offset < 0 ? -offset : offset) * ROW_H;
    copy_sx = rect_x = ROW_X;
    rect_w = ROW_W;
    rect_h = LIST_H - distance;
    copy_command = 0xD0;                 /* HMMM: faster than dot copies for the aligned list area */
    if (offset > 0) {
        copy_dir = 0;
        copy_sy = LIST_Y + distance;
        rect_y = LIST_Y;
    } else {
        copy_dir = 8;
        copy_sy = LIST_Y + LIST_H - distance - 1;
        rect_y = LIST_Y + LIST_H - 1;
    }
    vdp_copy();
}

static void browser(void)
{
    unsigned char active = playing ? number : NO_SONG;
    unsigned char moved = (unsigned char)(shown_selection != selected);
    unsigned char changed = (unsigned char)(shown_playing != active);
    unsigned char scroll = (unsigned char)(shown_first != first_row);
    int offset = (int)first_row - (int)shown_first;
    unsigned char reuse = shown_first != NO_SONG && offset > -LIST_ROWS && offset < LIST_ROWS;
    unsigned char row;
    if (!moved && !changed && !scroll)
        return;
    if (scroll) {
        if (reuse)
            scroll_rows(offset);
        scrollbar();
    }
    if (changed || shown_first == NO_SONG) {
        fill(4, 74, 248, 12, C_BAR);
        text6(8, 76, active == NO_SONG ? "STOP" : "PLAY", active == NO_SONG ? C_DIM : C_EDGE, C_BAR);
        text6(40, 76, active == NO_SONG ? "SELECT A TRACK" : songs[active].name, C_TITLE, C_BAR);
    }
    for (row = 0; row < LIST_ROWS; row++) {
        unsigned int which = (unsigned int)first_row + row;
        if (!reuse || which < shown_first || which >= (unsigned int)shown_first + LIST_ROWS
                   || (moved && (which == selected || which == shown_selection))
                   || (changed && (which == active || which == shown_playing)))
            song_row(row, which, active);
    }
    shown_first = first_row;
    shown_selection = selected;
    shown_playing = active;
}

static void rail(unsigned int y)
{
    fill(4, y, 248, 3, C_RAIL);
    fill(4, y, 248, 1, C_EDGE);
}

static void screen(void)
{
    fill(0, 0, 256, LINES, C_PAGE);
    text6(8, 4, "MSX2 MUSIC PLAYER", C_TITLE, C_PAGE);
    text6(172, 4, "MSX-MUSIC+PSG", C_DIM, C_PAGE);
    rail(15);
    text6(4, KEYS_Y_FM + 2, "F", C_FM, C_PAGE);
    text6(4, KEYS_Y_PSG + 2, "P", C_PSG, C_PAGE);
    fill(128, 21, 1, 49, C_BAR);
    text6(154, 20, "FM", C_FM, C_PAGE);
    text6(202, 20, "RHY", C_DRUM, C_PAGE);
    text6(232, 20, "PSG", C_PSG, C_PAGE);
    keyboard(KEYS_Y_FM);
    keyboard(KEYS_Y_PSG);
    meters();
    rail(LIST_Y - 3);
    fill(4, LIST_Y, 1, LIST_H, C_RAIL);
    rail(LIST_Y + LIST_H);
    fill(4, 196, 248, 12, C_BAR);
    text6(8, 198, "UP/DN MOVE  </> PAGE  ENT PLAY  ESC STOP", C_TEXT, C_BAR);
}

/* ---- the song ---- */

static void silence(void)
{
    unsigned char k;
    for (k = 0; k < FM_CHANNELS; k++) {
        opll(0x20 + k, 0);
        opll(0x30 + k, 0x0F);
        fnum_high[k] = instrument[k] = 0;
        volume[k] = 0;
        note[k] = 0;
    }
    for (k = 0; k < DRUMS; k++) {
        drum_level[k] = drum_show[k] = 0;
        volume[FIRST_DRUM + k] = 0;
        note[FIRST_DRUM + k] = 0;
    }
    rhythm = drum_keys = 0;
    opll(0x0E, 0);
    for (k = 0; k < PSG_CHANNELS; k++) {
        psg(8 + k, 0);
        volume[FM_CHANNELS + k] = 0;
        note[FM_CHANNELS + k] = 0;
    }
    psg(7, 0xFF);
    psg_mixer = 0xFF;
}

/* The MIDI key of an OPLL channel: its f-number and block (the chip's f = fnum * clock /
   (72 * 2 ** (19 - block)), so block 4 holds the octave of C4 at f-number 172). The table is one
   octave of block 4, as mml2vgm's bin/fnum/FNUM_YM2413.txt gives it. */
static const unsigned int FNUM[12] = {0x0AC, 0x0B5, 0x0C0, 0x0CC, 0x0D8, 0x0E5,
                                      0x0F2, 0x101, 0x110, 0x120, 0x131, 0x143};

static unsigned char opll_key(unsigned char channel)
{
    unsigned int f = ((unsigned int)(fnum_high[channel] & 1) << 8) | fnum_low[channel];
    unsigned char block = (fnum_high[channel] >> 1) & 7;
    unsigned char k;
    if (!f)
        return 0;
    for (k = 0; k < 11; k++)
        if (f < FNUM[k] + (FNUM[k + 1] - FNUM[k]) / 2)
            break;
    return (unsigned char)(60 + ((int)block - 4) * 12 + k);
}

static unsigned char opll_note(unsigned char channel)
{
    if (!(fnum_high[channel] & 0x10))
        return 0;                                 /* the key is up */
    return opll_key(channel);
}

/* The PSG's note from its tone period (f = 1789772 / (16 * period)). PERIOD holds MIDI 96 to 107,
   and an octave down doubles it. Stop the search as soon as the descending periods bracket it. */
static const unsigned int PERIOD[12] = {53, 50, 48, 45, 42, 40, 38, 36, 34, 32, 30, 28};

static unsigned char psg_note(unsigned char channel)
{
    unsigned int period = ((unsigned int)(psg_coarse[channel] & 0x0F) << 8) | psg_fine[channel];
    unsigned char octave, k, key = LOWEST;
    unsigned int before = 0;
    if (!period || ((psg_mixer >> channel) & 1))
        return 0;                                 /* no tone: a noise hit has no pitch of its own */
    for (octave = LOWEST / 12; octave < LOWEST / 12 + OCTAVES; octave++) {
        for (k = 0; k < 12; k++, key++) {
            unsigned int want = octave > 8 ? PERIOD[k] >> 1 : PERIOD[k] << (8 - octave);
            if (want <= period)
                return (key == LOWEST || period - want < before - period) ? key : (unsigned char)(key - 1);
            before = want;
        }
    }
    return (unsigned char)(key - 1);
}

static void play_group(void)
{
    for (;;) {
        unsigned char b = *pos++;
        if (b < PSG_MARK) {
            unsigned char v = *pos++;
            if (b == 0x0E) {
                /* Rhythm mode and the drums that are sounding: the chip's own five on channels 7 to 9. */
                rhythm = (unsigned char)((v & 0x20) ? 1 : 0);
                drum_keys = (unsigned char)(v & 0x1F);
            } else if (b >= 0x30 && b <= 0x38) {
                unsigned char loud = (unsigned char)(15 - (v & 0x0F));
                volume[b - 0x30] = loud;
                instrument[b - 0x30] = v >> 4;
                /* These are also the drums' levels, not instead of FM 7-9's in melody mode. */
                if (b == 0x36) {
                    drum_level[0] = loud;
                } else if (b == 0x37) {
                    drum_level[1] = loud;
                    drum_level[4] = (unsigned char)(15 - (v >> 4));
                } else if (b == 0x38) {
                    drum_level[3] = loud;
                    drum_level[2] = (unsigned char)(15 - (v >> 4));
                }
            } else if (b >= 0x20 && b <= 0x28) {
                fnum_high[b - 0x20] = v;
            } else if (b >= 0x10 && b <= 0x18) {
                fnum_low[b - 0x10] = v;
            }
            opll(b, v);
        } else if (b < WAIT) {
            unsigned char v = *pos++;
            b -= PSG_MARK;
            if (b >= 8 && b <= 10)
                volume[FM_CHANNELS + b - 8] = v & 0x0F;
            else if (b == 7)
                psg_mixer = v;
            else if (b < 6) {
                if (b & 1)
                    psg_coarse[b >> 1] = v;
                else
                    psg_fine[b >> 1] = v;
            }
            psg(b, v);
        } else if (b == REPEAT) {
            /* The same writes as a group already in this bank (msx_music.pack): play those and come
               back here. A referenced group is never itself a reference, so one pointer is enough. */
            resume = pos + 2;
            pos = DATA_WINDOW + ((unsigned int)pos[0] | ((unsigned int)pos[1] << 8));
        } else if (b == NEXT_BANK) {
            bank_want = ++bank;
            bank_apply();
            pos = DATA_WINDOW;
        } else if (b == LOOP) {
            loops++;
            bank = bank_want = songs[number].bank;
            bank_apply();
            pos = DATA_WINDOW + songs[number].at;
            resume = 0;
        } else {
            wait_frames = b - WAIT;
            if (resume) {
                pos = resume;
                resume = 0;
            }
            return;
        }
    }
}

#ifdef ALBUM
/* The album run (the user, 2026-11-29): each song plays its own length, comes round into its loop for a
   moment so that the turn is heard, fades out, and leaves a second of silence before the next one. A song
   that ends instead of looping (its `ends` in the table) goes straight from its end to the fade. The next
   song is started by main(), not here: `start` turns the interrupts off and on, which must not happen
   inside this handler. */
#define TAIL_FRAMES 90                   /* 1.5 s of the loop */
#define FADE_FRAMES 120                  /* 2 s of fading */
#define GAP_FRAMES 60                    /* 1 s of silence */
static unsigned int tail;
static unsigned char phase;              /* 0 the song, 1 its loop's tail, 2 the fade, 3 the gap */
static volatile unsigned char want_next;

static void fade_apply(void)
{
    /* The stream writes a volume only where its curve moves, so a note that holds its level would not
       fade with it: every channel's volume is written again each frame of the fade (opll and psg take
       `fade` off what they send). */
    unsigned char k, melodic = (unsigned char)(rhythm ? MELODIC : FM_CHANNELS);
    for (k = 0; k < melodic; k++)
        opll((unsigned char)(0x30 + k), (unsigned char)((instrument[k] << 4) | (15 - volume[k])));
    if (rhythm) {
        opll(0x36, (unsigned char)(15 - drum_level[0]));
        opll(0x37, (unsigned char)(((15 - drum_level[4]) << 4) | (15 - drum_level[1])));
        opll(0x38, (unsigned char)(((15 - drum_level[2]) << 4) | (15 - drum_level[3])));
    }
    for (k = 0; k < PSG_CHANNELS; k++)
        psg((unsigned char)(8 + k), volume[FM_CHANNELS + k]);
}
#endif

void music_frame(void)
{
    tick++;
    if (!playing)
        return;                          /* idle UI still gets a tick; don't read a stream before start */
    frames++;
#ifdef ALBUM
    if (phase == 3) {
        if (++tail >= GAP_FRAMES) {
            if (number + 1 < SONG_COUNT)
                want_next = 1;           /* main() starts the next song */
            else
                playing = 0;
        }
        return;
    }
#else
    if (songs[number].ends && frames > songs[number].frames + DELAY) {
        silence();
        playing = 0;
        return;
    }
#endif
    if (!wait_frames)
        play_group();
    wait_frames--;
#ifdef ALBUM
    if (phase == 0) {
        if (frames >= songs[number].frames + DELAY) {
            /* A song that ends has nothing to fade: its own last notes are released by the music, and
               the stream would otherwise come round to its opening (every song's stream loops). One
               that loops goes on into its turn for a moment and then fades. */
            if (songs[number].ends) {
                silence();
                phase = 3;
            } else {
                phase = 1;
            }
            tail = 0;
        }
    } else if (phase == 1) {
        if (++tail >= TAIL_FRAMES) {
            phase = 2;
            tail = 0;
        }
    } else if (phase == 2) {
        tail++;
        fade = (unsigned char)(tail * 16 / FADE_FRAMES);
        if (fade > 15)
            fade = 15;
        fade_apply();
        if (tail >= FADE_FRAMES) {
            silence();
            phase = 3;
            tail = 0;
        }
    }
#endif
}

static void mark(unsigned char which)
{
    /* VRAM $8000 marks the last track started, not the cursor. */
    line[0] = which;
    vram_page = 1;
    vram_at = 0;
    vram_src = line;
    vram_len = 1;
    vram_write();
    vram_page = 0;
}

static void start(unsigned char which)
{
    __asm__("di");
    number = which;
    fade = 0;
#ifdef ALBUM
    phase = 0;
    tail = 0;
    want_next = 0;
#endif
    silence();
    bank = bank_want = songs[number].bank;
    bank_apply();
    pos = DATA_WINDOW + songs[number].at;
    resume = 0;
    wait_frames = DELAY;
    frames = 0;
    loops = 0;
    playing = 1;
    __asm__("ei");
    mark(which);
}

static void stop(void)
{
    __asm__("di");
    if (playing)
        silence();
    playing = 0;
#ifdef ALBUM
    want_next = 0;
#endif
    __asm__("ei");
}

static void time_display(void)
{
    unsigned int seconds;
    unsigned char passes;
    if (playing) {
        __asm__("di");
        seconds = frames;
        passes = loops;
        __asm__("ei");
        seconds /= 60;
        if (seconds != shown_seconds || passes != shown_loops) {
            char stamp[] = "00:00  LOOP 00";
            digits2(stamp, seconds / 60);
            digits2(stamp + 3, seconds % 60);
            digits2(stamp + 12, passes);
            text6(8, 64, stamp, C_TEXT, C_PAGE);
        }
    } else {
        seconds = 0xFFFF;
        passes = 0;
        if (seconds != shown_seconds || passes != shown_loops)
            text6(8, 64, "--:--  LOOP --", C_DIM, C_PAGE);
    }
    shown_seconds = seconds;
    shown_loops = passes;
}

static void follow(void)
{
    unsigned char k;
    for (k = 0; k < CHANNELS; k++) {
        unsigned char key, loud, psg_side = (unsigned char)(k >= FM_CHANNELS && k < FIRST_DRUM);
        if (!visible(k)) {
            unsigned char old = shown_note[k];
            note[k] = shown_note[k] = level[k] = 0;
            if (old)
                draw_key(old, psg_side);
            continue;
        }
        if (k >= FIRST_DRUM) {
            /* A drum sounds while its bit of $0E is set; the note is the tuning of the channel whose
               f-number it takes (the BD's own and the TOM's follow the source's drum). */
            unsigned char which = (unsigned char)(k - FIRST_DRUM);
            unsigned char hit = (unsigned char)(drum_keys & DRUM_BIT[which]);
            /* The meter falls after the hit instead of vanishing with the key: the chip's drums ring
               for 3 to 7 frames, and a bar of one frame is not seen at all. */
            if (hit)
                drum_show[which] = drum_level[which];
            else
                drum_show[which] = (unsigned char)(drum_show[which] > DRUM_FALL
                                                   ? drum_show[which] - DRUM_FALL : 0);
            if (DRUM_LIFT[which] == NO_PITCH)
                key = 0;
            else if (hit)
                key = (unsigned char)(opll_key(DRUM_TUNE[which]) + DRUM_LIFT[which]);
            else
                key = drum_show[which] ? note[k] : 0;
            loud = drum_show[which];
        } else if (k < FM_CHANNELS) {
            key = opll_note(k);
            /* a melody's meter is its volume while the key is down, and falls once it is up */
            loud = key ? volume[k] : (unsigned char)(level[k] > KEY_FALL ? level[k] - KEY_FALL : 0);
        } else {
            unsigned char which = (unsigned char)(k - FM_CHANNELS);
            key = psg_note(which);
            loud = psg_kind(which) ? volume[k] : 0;
        }
        level[k] = (unsigned char)(loud > fade ? loud - fade : 0);
        if (shown_note[k] != key) {
            unsigned char old = shown_note[k];
            note[k] = key;
            shown_note[k] = key;
            if (old)
                draw_key(old, psg_side);
            if (key)
                draw_key(key, psg_side);
        }
        if (shown_level[slot_of(k)] != level[k])
            meter(k);
    }
    time_display();
}

/* Directions are the row-8 bits; SPACE and RETURN share one action. Only directions repeat. */
#define PLAY_KEY 0x01
#define STOP_KEY 0x02
#define LEFT_KEY 0x10
#define UP_KEY 0x20
#define DOWN_KEY 0x40
#define RIGHT_KEY 0x80
#define DIRECTIONS 0xF0

static unsigned char commands(void)
{
    static unsigned char held, repeat_at, repeat_delay;
    unsigned char buttons, arrows, pressed, now = tick;
    keys_row = 8;
    buttons = (unsigned char)(~keys_read() & (DIRECTIONS | PLAY_KEY));
    keys_row = 7;
    pressed = keys_read();
    if (!(pressed & 0x80))
        buttons |= PLAY_KEY;                         /* RETURN */
    if (!(pressed & 0x04))
        buttons |= STOP_KEY;                         /* ESC */
    pressed = (unsigned char)(buttons & ~held);
    arrows = (unsigned char)(buttons & DIRECTIONS);
    if (arrows != (held & DIRECTIONS)) {
        repeat_at = now;
        repeat_delay = 18;
    } else if (arrows && (unsigned char)(now - repeat_at) >= repeat_delay) {
        pressed |= arrows;
        repeat_at = now;
        repeat_delay = 5;
    }
    held = buttons;
    return pressed;
}

static void reveal(unsigned char which)
{
    selected = which;
    if (which < first_row)
        first_row = which;
    else if ((unsigned int)which >= (unsigned int)first_row + LIST_ROWS)
        first_row = (unsigned char)(which - LIST_ROWS + 1);
}

static void move(int step)
{
    int which = (int)selected + step;
    if (which < 0)
        which = 0;
    else if (which >= SONG_COUNT)
        which = SONG_COUNT - 1;
#if SONG_COUNT > LIST_ROWS
    if (step == LIST_ROWS || step == -LIST_ROWS) {
        int first = (int)first_row + step;
        if (first < 0)
            first = 0;
        else if (first > SONG_COUNT - LIST_ROWS)
            first = SONG_COUNT - LIST_ROWS;
        first_row = (unsigned char)first;
    }
#endif
    reveal((unsigned char)which);
}

void main(void)
{
    unsigned char serviced;
    fm_find();
    font_copy();
    vdp_screen5();
    vram_page = 0;
    palette_src = PALETTE;
    palette_set();
    mark(NO_SONG);
    columns();                                    /* page 1's templates, once */
    keyboard_template();
    screen();
    browser();
#if defined(ALBUM) || SONG_COUNT == 1
    start(0);
#endif
    serviced = tick;
    for (;;) {
        unsigned char pressed;
        while (tick == serviced)
            ;                                     /* the frame interrupt plays the song even while drawing */
        serviced = tick;
        pressed = commands();
        if (pressed & STOP_KEY)
            stop();
        else if (pressed & PLAY_KEY)
            start(selected);
#ifdef ALBUM
        else if (want_next) {
            unsigned char next = (unsigned char)(number + 1);
            if (selected == number)
                reveal(next);                     /* follow the album unless someone is browsing */
            start(next);
        }
#endif
        else if (pressed & UP_KEY)
            move(-1);
        else if (pressed & DOWN_KEY)
            move(1);
        else if (pressed & LEFT_KEY)
            move(-LIST_ROWS);
        else if (pressed & RIGHT_KEY)
            move(LIST_ROWS);
        browser();
        if (shown_rhythm != rhythm)
            meters();
        follow();
    }
}
