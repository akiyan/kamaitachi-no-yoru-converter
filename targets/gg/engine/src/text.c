/* Game Gear runtime: the route's text (docs/gg.md).
 *
 * The converter's text program (converter/gg/gg_text.py) holds the glyphs, line
 * feeds, waits and page clears of the fixed route; the font holds every glyph
 * used as 14 rows of 16 bits with its width and layout class. This file lays
 * the text out like the source ($00:A0E7-$A271) on a 160x144 screen, 8 lines 18
 * pixels apart, and breaks pages only at the source's waits: after a wait, when
 * the text up to the next wait does not fit in the lines left, it clears first.
 * Text too long for a screen waits where it fills it, or, when the source held it
 * there for a sound (OP_HELD), goes on to the next screen by itself.
 * gg_text.Layout is the same algorithm in Python; keep the two in step.
 * A button wait shows the source's cursor, blinking every 15 frames: when the screen
 * is cleared next the page glyph after the last glyph (on the next line after
 * hanging punctuation), otherwise the arrow at the pen. A choice shows
 * every alternative (label at LABEL_X, text from OPTION_X) or, when they do not fit
 * a screen, the one under the cursor in full and the others cut to a line with an
 * ellipsis; the cursor's in the selected color (slot 13) with the arrow left of it.
 * The cursor starts on the fixed route's, moves with up and down (in a cut choice
 * hidden until the alternatives are drawn), and only the fixed route's goes on.
 *
 * Every window cell has its own VRAM tile: the cell of the picture behind the
 * text (converter/gg/gg_scene.py) with the text and its shadow drawn over it.
 * Glyphs are drawn into a 1-bit RAM bitmap; changed cells are composed and
 * uploaded in VBlank. A new picture or a page clear over a picture marks cells
 * stale; refresh() writes them during the display, from the top, until the VDP's
 * line counter nears VBlank. A page clear over black points the window's name
 * table at the blank tile 0 instead.
 * The background colors fade like the source's (CRAM computed every frame); the
 * text's colors (slots 13-15 of both palettes) never fade. The blades ($1E, $14)
 * turn cells to the pool's tile of the shadow's black, or back to the picture.
 * The culprit's name entry (OP_CULPRIT) runs in profile.c from bank 2, mapped into slot 1 for it.
 */
#include "layout.h"
#include "text.h"
#include "save.h"
#include "sound.h"
#include "profile.h"
#include "text_shared.h"
#include <string.h>

__sfr __at 0xBF vdp_control;
__sfr __at 0xBE vdp_data;
__sfr __at 0xDC pad_port;
__sfr __at 0x00 start_port;
__sfr __at 0x7E vcount_port;

#define X0 4
#define Y0 1
#define PITCH 18
#define LINES 8
#define HARD 148
#define SOFT (HARD - 17)
#define HANG (HARD + 2)
#define WINDOW_ROW 3
#define WINDOW_COLUMN 6
#define FIRST_SLOT 1
#define QUEUE 16
#define REFRESH_STOP 0xB0                       /* refresh() stops at this display line (VBlank at $C0) */

enum { OP_END, OP_LF, OP_PARA, OP_WAIT, OP_CLEAR, OP_SYNC, OP_NAME, OP_NEXT_BANK, OP_PICTURE, OP_FADE_OUT, OP_SHOW,
       OP_FLASH, OP_GRAY, OP_DARKEN, OP_CURTAINS, OP_SNOW, OP_STILL, OP_CHOICE, OP_OPTION, OP_CHOOSE, OP_MUSIC,
       OP_MUSIC_FADE, OP_SOUND, OP_SOUND_STOP, OP_SOUND_WAIT, OP_CREDITS, OP_CULPRIT, OP_HELD,
       OP_BRANCH, OP_DELAY, OP_LINE, OP_BLADES, OP_JUMP, OP_TOP, OP_STRETCH, OP_INPUT_DELAY, OP_MORPH, OP_WAVE,
       OP_SOUND_SWITCH, OP_MUSIC_SECTION, OP_ROLL_AT, OP_SAVE, OP_ANSWER, OP_WORKING, OP_GATE, OP_DISSOLVE };
#define CURSOR_X 0
#define LABEL_X 8
#define OPTION_X 20
#define OPTIONS 5                               /* alternatives at most (A-E) */
enum { UP = 0x01, DOWN = 0x02, GO = 0xB0 };     /* buttons: up, down; 1, 2 and Start go on */
#define CHOICE_GAP 30                           /* frames between the alternatives, as the source */
#define GLYPH_ROWS 14

extern volatile unsigned int vblank_count;

/* draw.s */
extern const unsigned char *draw_src, *cp_bg;
extern unsigned char *draw_dst, *cp_ink, *cp_out;
extern unsigned char draw_shift, draw_bytes, cp_flags, cp_select;
void draw_rows(void);
void compose_cell(void);
void write_cell(unsigned int cell, const unsigned char *tile);
void write_picture_cell(unsigned int cell);
void refresh_cell(unsigned int cell);           /* draw.s: compose() and write_cell() in one, faster */
void unpack_cells(const unsigned int *runs);
void mark_changes(const unsigned int *cells);
void name_shared(unsigned int cell);            /* draw.s: the cell's name entry pointing at shared_tile */
void upload_tile(const unsigned char *tile);    /* upload.s: 32 bytes at the VDP's pace */
void stretch_run(unsigned char index);          /* stretch.c (bank 1: map it into slot 1 first) */
extern unsigned char wave_on;                   /* wave.c (bank 1 too): $2A */
void wave_start(void);
void wave_stop(void);
void wave_tick(void);
void clear_stale(void);                         /* draw.s: every stale cell from the picture, back to back */
extern unsigned char write_names;               /* draw.s: 0 leaves the cells' name table entries */

unsigned char ink[HEIGHT][COLUMNS];            /* the text's ink (profile.c draws in it before the text) */
const unsigned int text_default_names[2][7] = TEXT_NAMES;
unsigned int text_names[2][7];                  /* glyph indices, 0xFFFF ends; profile.c sets them */

static unsigned char pen_x, line, edge, measuring, overflow;
static unsigned char indent = X0;               /* where a new line starts (OPTION_X in a choice) */
static unsigned char end_x = X0, end_line;      /* the pen after the last glyph drawn */
unsigned char select_top, select_bottom;        /* display rows of the selected alternative (0, 0: none; draw.s) */
static unsigned char cursor_x, cursor_line, cursor_save[GLYPH_ROWS * 3];
static unsigned int cursor_glyph;
static unsigned char cursor_on;                 /* the wait's cursor is drawn into the ink */
unsigned char text_cursor;                      /* cursor_on as last sent to VRAM (verification) */
static unsigned int pending;                    /* glyph index + 1; 0: none */
static unsigned char held;                      /* the source held the text for a sound after the last glyph */
#define LINE_PAUSE 100                          /* frames before OP_LINE's clear (gg_text LINE_PAUSE) */
static unsigned char glyph_delay;               /* frames more after each glyph (OP_DELAY) */

static unsigned char text_bank;
static const unsigned char *text_ptr;
/* Where the program starts. A check can start the text later (at a culprit's entry: scripts/
 * verify_gg_culprit.py writes these before the text runs). */
unsigned char text_start_bank = TEXT_BANK;
const unsigned char *text_start_ptr = (const unsigned char *)0x8000;

static unsigned char dirty_count;
static unsigned int dirty[QUEUE];
static unsigned char queued;
static unsigned int queue_cell[QUEUE];
static unsigned char queue_tile[QUEUE][32];
static unsigned char clear_rows;                /* name table rows still to blank (2 frames) */
static unsigned char buttons;
extern volatile unsigned char pad_now;          /* crt0.s: the buttons the frame interrupt last read */
extern volatile unsigned char pad_pressed;      /* ... and those newly pressed since this was cleared */

/* The buttons newly pressed since the last look, taken from the frame interrupt's latch. A press can be
 * shorter than a frame() of a busy stretch (a picture's cells, the snow), and reading the pad only in
 * frame() lost it: the Game Gear then stood at a wait the source had already left (2026-12-13). */
static unsigned char taken_presses(void)
{
    unsigned char pressed;
    __asm__("di");
    pressed = pad_pressed;
    pad_pressed = 0;
    __asm__("ei");
    return pressed;
}

unsigned int pic_cells[CELLS];                  /* tile | palette << 15 of the picture's cells (0: none) */
unsigned char tiles_bank = TILES_BANK;          /* the picture's pool (gg_scene POOL); also for draw.s */
/* The cells of a picture that all show one tile (a flat colour, a wide band: gg_scene's shared tiles) are
 * drawn by the name table alone - the tile goes into shared_tile once and their entries point at it -
 * instead of writing those same 32 bytes into each cell's own tile (2026-12-13, the user: the red
 * ending of the stabbing route filled the screen a pattern at a time). A cell that takes ink writes
 * its own tile again, so the shared one is never composed over. */
unsigned int shared_tile = CELLS + 1;           /* the VRAM tile the next name_shared() points at */
static unsigned int pic_shared[SCENE_SHARED_TILES];     /* the values VRAM tiles CELLS + 1 on hold */
const unsigned int nt_address[CELLS] = SCENE_NT_ADDRESSES;      /* name table address of every cell */
unsigned char pic_cram[64];                     /* the picture's colors */
unsigned char pic_levels[96];                   /* their 5-bit levels (r, g, b), where the fades start */
unsigned char stale[CELLS / 8];                 /* cells to write again (draw.s mark_changes) */
unsigned char inked[CELLS / 8];                 /* cells drawn into since the last clear */
unsigned int text_stale;                        /* stale cells (verification: the screen is settled at 0) */
unsigned int stale_next;
const unsigned char row_of[CELLS] = SCENE_CELL_ROWS;      /* draw.s refresh_cell reads it */
unsigned char black = 1;                        /* the background colors are black */

static unsigned char fade_active, fade_in;
static unsigned char noise_on;
unsigned char cram_due;
unsigned char text_dark;                 /* the text's colors are black (after DARKEN, until a picture) */
static const unsigned char text_levels[9] = SCENE_TEXT_LEVELS;  /* 5-bit levels of slots 13, 14, 15 */
static unsigned char morph_next;                /* OP_MORPH for the next picture: map + 1 | snow << 7; 0: none */

/* The curtains ($30): the 9 states of their cels from curtain_first (left blank/first/second x right). */
static const unsigned char curtain_script[2 * SCENE_CURTAIN_STEPS] = SCENE_CURTAIN_SCRIPT;
extern const unsigned int blade_order[CELLS];   /* blades.c, in bank 1: cell | frame << 9 (gg_scene.blades) */
static const unsigned int *blade_table;         /* the order in use, through slot 1 from blade_table_bank: the
                                                 * blades' (bank 1) or the round iris's (IRIS_BANK, gg_scene.iris) */
static unsigned char blade_table_bank;
static unsigned char blade_iris;                /* it is the iris's: an opening one starts after the first step */
unsigned int blade_pos = CELLS;                 /* the next of blade_order (CELLS: the blades stand still) */
signed char blade_clock;                        /* frames since they began (both also for verification) */
static unsigned char blade_open, blade_next;    /* to the picture; the next picture opens (BLADES 1) */
static unsigned char blade_bank;                /* the opening picture's record: its bank and cells */
static const unsigned int *blade_cells;
static unsigned int curtain_first = 0xFFFF;
static unsigned char curtain_step, curtain_wait, curtain_left, curtain_right;

/* The snow ($08, $09): 64 8x16 sprites of specks; their patterns in VRAM tiles SNOW_TILE.. (sprite patterns
 * from $2000). The frame interrupt (draw.s snow_vblank) writes the sprite table ($3F00): the pension's from
 * gg_snow's tables, a record a frame; the forest's two layers moved by the source's wind (snow_forest). */
#define DISPLAY_ON 0xE0
#define TALL_SPRITES 0x02                       /* register 1: 8x16 sprites */
unsigned char snow_first, snow_end;             /* for the interrupt: the pension's banks of records (0: none) */
unsigned char snow_bank;                        /* ... the bank and */
unsigned int snow_at;                           /* ... the record of the frame */
unsigned char snow_wind;                        /* the forest's first bank (its wind and y0; 0: no forest) */
unsigned char wind_first, wind_end, wind_bank;  /* its banks of records, the bank and */
unsigned int wind_at;                           /* ... the record of the frame */
unsigned int wind_count;                        /* the source's $1CEC (snow_wind.py) */
unsigned char wind_near_x, wind_near_y, wind_far_x, wind_far_y;     /* the layers' offsets on the rings */
static unsigned char snow_due;
static unsigned char display_on = DISPLAY_ON;   /* register 1 while the display is on */
static unsigned int fade_ready, fade_delta, fade_maximum, fade_step, fade_count, fade_first;
/* The frame the last wait ended (a button, a choice, the culprit's entry), and the next fade's
 * first step from it on the source (OP_INPUT_DELAY; 0xFFFF: none): no fade starts earlier. */
unsigned int text_input_at;                     /* also set by profile.c (its last press) */
static unsigned int input_delay = 0xFFFF;
unsigned char cram_buffer[64];
const unsigned char nearest[32] = SCENE_NEAREST;
const unsigned char text_colors[6] = SCENE_TEXT_CRAM;           /* slots 13, 14, 15 */

unsigned int text_waits;                        /* button waits reached */
unsigned char text_waiting;
unsigned char text_done;

/* ROM access -------------------------------------------------------------------- */
static void map_text(void)
{
    *(volatile unsigned char *)0xFFFF = text_bank;
}

static unsigned char next_byte(void)
{
    return *text_ptr++;
}

static const unsigned char *glyph_record(unsigned int index)
{
    *(volatile unsigned char *)0xFFFE = FONT_BANK + (index >> 9);
    return (const unsigned char *)(0x4000 + ((index & 511) << 5));
}

static unsigned char glyph_width(unsigned int index)
{
    return glyph_record(index)[0] & 0x3F;
}

/* Pictures -------------------------------------------------------------------------- */
static const unsigned char *pool_tile(unsigned int cell)
{
    unsigned int index = pic_cells[cell] & 0x7FFF;
    *(volatile unsigned char *)0xFFFE = tiles_bank + (index >> 9);
    return (const unsigned char *)(0x4000 + ((index & 511) << 5));
}

const unsigned char bit_of[8] = {1, 2, 4, 8, 16, 32, 64, 128};      /* IS_SET (text_shared.h) */

/* The cell's tile: the picture's, with the text (color 15) and its shadow (color 14) over it
 * (draw.s compose_cell). */
static void compose(unsigned int cell, unsigned char *out)
{
    unsigned char r = row_of[cell], c = cell - (r << 4) - (r << 2);
    cp_bg = pool_tile(cell);
    cp_ink = &ink[0][0] + (unsigned int)r * (8 * COLUMNS) + c;
    cp_out = out;
    cp_flags = (c ? 1 : 0) | (r ? 2 : 0);
    cp_select = 0;
    if (select_bottom && c) {
        /* The rows of the selected alternative (right of the cursor's column) in slot 13. */
        unsigned char y = r << 3, k;
        for (k = 0; k < 8; k++, y++) {
            cp_select <<= 1;
            if (y >= select_top && y < select_bottom) cp_select |= 1;
        }
    }
    compose_cell();
}

/* Does the picture share a VRAM tile for this cell's value? Sets shared_tile to it for name_shared(). */
static unsigned char shared_of(unsigned int value)
{
    unsigned char k;
    for (k = 0; k < SCENE_SHARED_TILES; k++) {
        if (pic_shared[k] == 0xFFFF)
            return 0;
        if (pic_shared[k] == value) {
            shared_tile = CELLS + 1 + k;
            return 1;
        }
    }
    return 0;
}

/* Write stale cells (during the display: upload_tile keeps the VDP's pace), all of them or until the
 * display nears its end. */
static void refresh(unsigned char all)
{
    static unsigned int cell;
    while (text_stale) {
        if (!all) {
            unsigned char line = vcount_port;
            if (line >= REFRESH_STOP && line < 0xC0) break;
        }
        cell = stale_next;
        while (!IS_SET(stale, cell)) if (++cell == CELLS) cell = 0;
        stale[cell >> 3] &= ~bit_of[cell & 7];
        text_stale--;
        stale_next = cell;
        if (IS_SET(inked, cell)) {
            refresh_cell(cell);
        } else if (shared_of(pic_cells[cell])) {
            name_shared(cell);                  /* a tile the picture shares: the name entry alone */
        } else {
            write_picture_cell(cell);
        }
    }
}

/* CRAM with the background colors lowered by `loss` (text_bank.c, from bank 1; slot 1 kept). */
static void fade_colors(unsigned int loss)
{
    unsigned char saved = SLOT1;
    SLOT1 = 1;
    fade_colors_banked(loss);
    SLOT1 = saved;
}

/* The fade's colors for this frame (written in the next VBlank). */
static void fade_frame(void)
{
    unsigned int done, loss;
    if (!fade_active || (int)(vblank_count - fade_ready) < 0) return;
    /* A picture fades in once its cells are all written (with text on screen they are written during the
     * display, slower while the text is drawn): before that, its colors would show cells not yet written. */
    if (fade_in && !fade_step && text_stale) return;
    /* A step a frame from the first: a frame that takes longer (cells written beside the staff roll's
     * pages) skips steps rather than lengthening the fade. */
    if (!fade_step) fade_first = vblank_count;
    fade_step = vblank_count - fade_first;
    if (fade_step >= fade_count) fade_step = fade_count - 1;
    done = (fade_step + 1) * fade_delta;
    if (fade_in) {
        loss = done >= fade_maximum ? 0 : fade_maximum - done;
        black = 0;
        if (noise_on) {
            SLOT1 = 1;
            noise_frame(fade_step);
        } else fade_colors(loss);
    } else if (fade_step + 1 >= fade_count) {
        black = 1;
        fade_colors(0);
    } else {
        fade_colors(done);
    }
    if (++fade_step >= fade_count) fade_active = 0;
}

static void start_fade(unsigned char in, unsigned char speed, unsigned char maximum, unsigned int delay)
{
    fade_in = in;
    fade_delta = (unsigned int)(32768UL / (1 + 6 * (127 - speed)));
    fade_maximum = (unsigned int)maximum << 10;
    /* As the source: the first step comes at once; in ends past zero, out on reaching the maximum. */
    fade_count = in ? fade_maximum / fade_delta + 1 : (fade_maximum + fade_delta - 1) / fade_delta;
    if (!fade_count) fade_count = 1;
    fade_step = 0;
    fade_ready = vblank_count + delay;
    /* The source's value is the frame its first step shows; a step here shows the frame after its own. */
    if (input_delay != 0xFFFF && (int)(text_input_at + input_delay - 1 - fade_ready) > 0)
        fade_ready = text_input_at + input_delay - 1;
    input_delay = 0xFFFF;
    fade_active = 1;
}

/* Snow ------------------------------------------------------------------------------- */
/* In the VBlank after the snow stopped: no sprites, 8x8 again. */
static void snow_clear(void)
{
    vdp_control = 0x00;
    vdp_control = 0x7F;                         /* $3F00: the list ends at the first sprite */
    vdp_data = 0xD0;
    display_on = DISPLAY_ON;
    vdp_control = display_on;
    vdp_control = 0x81;
    snow_due = 0;
}

/* start: the forest's wind counter at its start (0xFFFF: go on). */
static void snow_start(unsigned char kind, unsigned int start)
{
    const unsigned char *p = (const unsigned char *)0x8000;
    unsigned int address = SNOW_TILE * 32;
    unsigned char i, j, bank = *(volatile unsigned char *)0xFFFF;
    snow_first = snow_wind = 0;                 /* not while its patterns change */
    if (kind != 8) p += SNOW_TILES * 32;
    for (i = 0; i < SNOW_TILES; i++) {
        __asm__("di");                          /* a tile at a time: the music's interrupt must not wait long */
        *(volatile unsigned char *)0xFFFF = SNOW_BANK + SNOW_PATTERNS;
        vdp_control = address & 0xFF;
        vdp_control = 0x40 | (address >> 8);
        for (j = 0; j < 32; j++) vdp_data = *p++;
        *(volatile unsigned char *)0xFFFF = bank;
        __asm__("ei");
        address += 32;
    }
    display_on = DISPLAY_ON | TALL_SPRITES;
    __asm__("di");
    vdp_control = display_on;
    vdp_control = 0x81;
    if (kind == 8) {
        snow_bank = SNOW_BANK;
        snow_at = 0x8000;
        snow_end = SNOW_BANK + SNOW_BANKS;
        snow_first = SNOW_BANK;
    } else {
        if (start != 0xFFFF) wind_count = start;
        wind_near_x = wind_near_y = wind_far_x = wind_far_y = 0;
        wind_first = wind_bank = SNOW_BANK + SNOW_FOREST + 1;
        wind_end = wind_first + SNOW_FOREST_BANKS;
        wind_at = 0x8000;
        snow_wind = SNOW_BANK + SNOW_FOREST;
    }
    snow_due = 0;
    __asm__("ei");
}

/* Curtains ---------------------------------------------------------------------------- */
static void show(unsigned int index, unsigned char stay);

static void curtains_frame(void)
{
    unsigned char cel;
    if (curtain_first == 0xFFFF) return;
    if (curtain_wait > 1) {
        curtain_wait--;
        return;
    }
    /* A step's cells are written over a few frames, from the top. Step only when nothing is left
     * to write (the picture, a page clear, the last step), so that no half-written background shows
     * while the curtains move; the step waits for it. */
    if (text_stale) return;
    cel = curtain_script[curtain_step * 2 + 1];
    if (cel < 3) curtain_left = cel + 1;
    else curtain_right = cel - 2;
    show(curtain_first + curtain_left * 3 + curtain_right, 0);
    if (++curtain_step == SCENE_CURTAIN_STEPS) curtain_step = 0;
    curtain_wait = curtain_script[curtain_step * 2] + 1;
}

/* Staff roll ---------------------------------------------------------------------------- */
/* The staff roll's pages (credits_frame in text_bank.c, converter/gg/gg_credits.py). */
unsigned char credits_next = 0xFF;             /* the next page (0xFF: no roll; credits_frame in text_bank.c) */
unsigned int credits_begin;                     /* vblank_count at the roll's start (verification) */
unsigned char credits_page = 0xFF;              /* the last page put in the ink (verification) */

/* Frames and input ------------------------------------------------------------------ */

/* The cells the blades pass this frame: to the shadow's tile (close) or the picture's (open), written
 * at once (as stale cells they would be scattered over the screen, which refresh() searches bit by bit);
 * at most 8 a frame (up to 3,000 cycles each), the rest the next. */
static void blades_frame(void)
{
    unsigned int cell;
    unsigned char count = 8;
    if (blade_pos == CELLS) return;
    if (black) {
        /* An opening picture's colors have not come yet: the blades' time runs, the cells wait. */
        if (blade_clock < 0 && !blade_iris) blade_clock++;
        return;
    }
    while (blade_clock >= 0 && count--) {
        *(volatile unsigned char *)0xFFFE = blade_table_bank;
        cell = blade_table[blade_pos];
        if ((unsigned char)(cell >> 9) > (unsigned char)blade_clock) break;
        cell &= 511;
        if (blade_open) {
            *(volatile unsigned char *)0xFFFE = blade_bank;
            pic_cells[cell] = blade_cells[cell];
        } else {
            pic_cells[cell] = SCENE_SHADOW_CELL;
        }
        if (!IS_SET(stale, cell)) {
            if (IS_SET(inked, cell)) {
                refresh_cell(cell);
            } else {
                write_picture_cell(cell);
            }
        }
        if (++blade_pos == CELLS) return;
    }
    blade_clock++;
}

static void frame(void);

static unsigned char bulk;                      /* glyphs drawn now are marked afterwards (mark_area) */

static void mark(unsigned char r0, unsigned char r1, unsigned char c0, unsigned char c1)
{
    unsigned char r, c, k;
    for (r = r0; r <= r1 && r < ROWS; r++)
        for (c = c0; c <= c1 && c < COLUMNS; c++) {
            unsigned int cell = (r << 4) + (r << 2) + c;
            for (k = 0; k < dirty_count && dirty[k] != cell; k++) {}
            inked[cell >> 3] |= bit_of[cell & 7];
            if (k == dirty_count) {
                if (dirty_count == QUEUE) frame();      /* upload what is waiting first */
                dirty[dirty_count++] = cell;
            }
        }
}

static void queue_dirty(void)
{
    unsigned char k;
    for (k = 0; k < dirty_count; k++) {
        queue_cell[queued] = dirty[k];
        compose(dirty[k], queue_tile[queued]);
        queued++;
    }
    dirty_count = 0;
}

static void upload(void)
{
    unsigned char k;
    if (cram_due) {
        const unsigned char *p = cram_buffer;
        vdp_control = 0x00;
        vdp_control = 0xC0;
        for (k = 0; k < 64; k++) vdp_data = *p++;
        cram_due = 0;
    }
    if (snow_due) snow_clear();
    for (k = 0; k < queued; k++) write_cell(queue_cell[k], queue_tile[k]);
    queued = 0;
    while (clear_rows) {
        unsigned char row = ROWS - clear_rows;
        unsigned int address = 0x3800 + (((WINDOW_ROW + row) << 5) + WINDOW_COLUMN) * 2;
        vdp_control = address & 0xFF;
        vdp_control = 0x40 | (address >> 8);
        for (k = 0; k < 2 * COLUMNS; k++) vdp_data = 0;
        clear_rows--;
        if (clear_rows == ROWS / 2) break;      /* half the rows per frame */
    }
}

static void frame(void)
{
    unsigned char now, cursor = cursor_on;     /* the cursor's cells are queued below */
    curtains_frame();
    if (credits_next != 0xFF) {
        SLOT1 = 1;
        credits_frame();
    }
    blades_frame();
    if ((switch_loop & section_song) != 0xFF) {
        *(volatile unsigned char *)0xFFFE = 1;
        sound_tasks();
    }
    queue_dirty();
    fade_frame();
    if (noise_on && !black && !cram_due && !fade_active) {
        SLOT1 = 1;
        noise_frame(NOISE_BRIGHTEN);
    }
    refresh(0);
    wait_vblank();
    __asm__("di");
    upload();
    __asm__("ei");
    if (wave_on) {
        *(volatile unsigned char *)0xFFFE = 1;
        wave_tick();
    }
    text_cursor = cursor;
    buttons = now = pad_now;            /* the frame interrupt reads the pad every frame (crt0.s) */
}

static void draw_at(unsigned int index, unsigned char x, unsigned char row);

/* The wait's cursor: drawn over the ink (saved first), and the ink put back. */
static void cursor_draw(void)
{
    unsigned char y = Y0 + cursor_line * PITCH, xb = cursor_x >> 3, k;
    unsigned char *p = &ink[y][xb], *saved = cursor_save;
    for (k = 0; k < GLYPH_ROWS; k++, p += COLUMNS, saved += 3) {
        saved[0] = p[0];
        if (xb + 1 < COLUMNS) saved[1] = p[1];
        if (xb + 2 < COLUMNS) saved[2] = p[2];
    }
    draw_at(cursor_glyph, cursor_x, cursor_line);
    cursor_on = 1;
}

static void cursor_hide(void)
{
    unsigned char y = Y0 + cursor_line * PITCH, xb = cursor_x >> 3, k;
    unsigned char *p = &ink[y][xb];
    const unsigned char *saved = cursor_save;
    if (!cursor_on) return;
    for (k = 0; k < GLYPH_ROWS; k++, p += COLUMNS, saved += 3) {
        p[0] = saved[0];
        if (xb + 1 < COLUMNS) p[1] = saved[1];
        if (xb + 2 < COLUMNS) p[2] = saved[2];
    }
    mark(y >> 3, (y + GLYPH_ROWS) >> 3, xb, (cursor_x + glyph_width(cursor_glyph)) >> 3);
    cursor_on = 0;
}

/* Wait for a button with the cursor `glyph` at (x, row): shown for 16 frames, then hidden and shown
 * for 15 each, as the source's. The caller hides it (cursor_hide). */
static void wait_button(unsigned int glyph, unsigned char x, unsigned char row)
{
    unsigned char blink = 16;
    cursor_glyph = glyph;
    cursor_x = x;
    cursor_line = row;
    cursor_draw();
    frame();
    text_waits++;
    text_waiting = 1;
    taken_presses();                    /* a button still held from the last wait does not count */
    for (;;) {
        if (!--blink) {
            if (cursor_on) cursor_hide();
            else cursor_draw();
            blink = 15;
        }
        frame();
        if (taken_presses() & GO) break;
    }
    text_input_at = vblank_count;
    text_waiting = 0;
}

/* A wait of the text (gg_text.Layout.cursor): the page cursor after the last glyph, or the arrow at the
 * pen (at the label's column before a choice). `next`: the next op that changes the text. */
static void wait_here(unsigned char page, unsigned char next)
{
    unsigned char x = pen_x, row = line;
    if (page || line >= LINES) {
        x = end_x;
        row = end_line;
        if (x == (unsigned char)HANG && row + 1 < LINES) {
            x = X0;
            row++;
        }
    } else if (next == OP_CHOICE && x == X0) {
        x = LABEL_X;
    }
    wait_button(page ? TEXT_CURSOR_PAGE : TEXT_CURSOR_ARROW, x, row);
    cursor_hide();
}

/* Layout ------------------------------------------------------------------------------- */
static void clear_screen(void)
{
    unsigned char k, names;
    memset(ink, 0, sizeof(ink));
    pen_x = X0;
    line = 0;
    edge = 0;
    pending = 0;
    end_x = X0;
    end_line = 0;
    dirty_count = 0;
    queued = 0;
    if (black && !fade_active) {
        /* Nothing behind the text shows: blank the window's name table (2 frames). */
        memset(inked, 0, sizeof(inked));
        clear_rows = ROWS;
        frame();
        frame();
        return;
    }
    /* Write the cells with text again from the picture, from the top, before the next text. With no
     * other cell pending (a picture's or a figure's), their name table entries are right already. */
    names = text_stale != 0;
    for (k = 0; k < sizeof(inked); k++) {
        unsigned char add = inked[k] & ~stale[k], b;
        for (b = add; b; b &= b - 1) text_stale++;
        stale[k] |= inked[k];
        inked[k] = 0;
    }
    stale_next = 0;
    frame();                                    /* what is queued (the cursor) first */
    write_names = names;
    clear_stale();                              /* then every cell, back to back (draw.s) */
    write_names = 1;
}

/* Background commands ---------------------------------------------------------------------- */
static void finish_fade(void)
{
    while (fade_active || blade_pos != CELLS) frame();
}

/* gg_scene.ENTRY: slot 1 addresses, banks relative to SCENE_BANK. The shared tiles precede the cells. */
struct scene {
    const unsigned int *map;
    unsigned char bank, runs;
    const unsigned char *colors;
    unsigned char color_bank;
};
#define SCENES ((const struct scene *)0x4000)

/* Load a picture (its colors black) and fade it in after `load` frames, as the source. */
static void picture(unsigned int index, unsigned char load, unsigned char speed, unsigned char arg)
{
    struct scene entry;
    const unsigned int *cells;
    unsigned int issued, elapsed;
    unsigned char k, any = 0, opening = blade_next;
    finish_fade();
    issued = vblank_count;
    black = 1;
    text_dark = 0;
    curtain_first = 0xFFFF;
    fade_colors(0);
    SLOT1 = SCENE_BANK;
    memcpy(&entry, &SCENES[index], sizeof(entry));
    SLOT1 = SCENE_BANK + entry.color_bank;
    memcpy(pic_cram, entry.colors, sizeof(pic_cram));
    memcpy(pic_levels, entry.colors + 64, sizeof(pic_levels));
    tiles_bank = TILES_BANK + entry.colors[SCENE_POOL];
    noise_on = entry.colors[NOISE_FLAG];
    SLOT1 = SCENE_BANK + entry.bank;
    memcpy(pic_shared, entry.map, sizeof(pic_shared));
    cells = entry.map + SCENE_SHARED_TILES;
    if (entry.runs) unpack_cells(cells);
    else if (!opening) memcpy(pic_cells, cells, sizeof(pic_cells));
    for (k = 0; k < SCENE_SHARED_TILES; k++) {
        /* The tiles this picture's cells share, each into its own place in VRAM once, so that those
         * cells are drawn by their name table entry alone. */
        unsigned int value = pic_shared[k];
        if (value != 0xFFFF) {
            unsigned int address = (CELLS + 1 + k) << 5;
            const unsigned char *tile;
            SLOT1 = tiles_bank + ((value & 0x7FFF) >> 9);
            tile = (const unsigned char *)(0x4000 + ((value & 511) << 5));
            /* The line and frame interrupts write to the VDP too. Keep the address through all 32 bytes. */
            __asm__("di");
            vdp_control = address & 0xFF;
            vdp_control = 0x40 | (address >> 8);
            upload_tile(tile);
            __asm__("ei");
        }
    }
    if (morph_next) {
        SLOT1 = 1;                              /* text_bank.c */
        morph_colors(morph_next);
        morph_next = 0;
    }
    if (blade_next) {
        /* The blades open it from SCENE_BLADE_OPEN_LEAD frames on (once its colors came): every cell
         * black until they pass it (blades_frame). */
        unsigned int cell;
        blade_bank = SCENE_BANK + entry.bank;
        blade_cells = cells;                     /* always uncompressed (gg_scene.direct_states) */
        for (cell = 0; cell < CELLS; cell++) pic_cells[cell] = SCENE_SHADOW_CELL;
        blade_next = 0;
        blade_open = 1;
    }
    memset(stale, 0xFF, sizeof(stale));
    text_stale = CELLS;
    stale_next = 0;
    for (k = 0; k < sizeof(inked); k++) any |= inked[k];
    if (!any) {
        /* No text on screen: write every cell at once with the display off. */
        frame();                                /* the black colors first */
        __asm__("di");
        vdp_control = 0xA0;
        vdp_control = 0x81;
        __asm__("ei");
        refresh(1);
        __asm__("di");
        vdp_control = display_on;
        vdp_control = 0x81;
        __asm__("ei");
    }
    elapsed = vblank_count - issued;
    if (opening) {
        blade_pos = 0;
        blade_clock = blade_iris ? -1 : elapsed >= SCENE_BLADE_OPEN_LEAD ? 0 : (signed char)elapsed - SCENE_BLADE_OPEN_LEAD;
    }
    start_fade(1, speed, arg & 0x7F, elapsed >= load ? 0 : load - elapsed);
    if (noise_on) fade_count = NOISE_BRIGHTEN;
    if (arg & 0x80) while (fade_active) frame();        /* not the blades: they go on with the text */
}

/* Figures changed: another state of the same background (same colors). The cells that differ are
 * written from the next frame on; then `stay` frames pass (an animation's frame). */
static void show(unsigned int index, unsigned char stay)
{
    const unsigned int *map;
    SLOT1 = SCENE_BANK;
    map = SCENES[index].map;
    SLOT1 = SCENE_BANK + SCENES[index].bank;
    mark_changes(map + SCENE_SHARED_TILES);
    stale_next = 0;
    while (stay--) frame();
}

/* $11: a camera flash, from white back to the picture in 16 steps (the text keeps its colors). */
static void flash(void)
{
    unsigned char k, s;
    finish_fade();
    for (k = 16; k; k--) {
        const unsigned char *level = pic_levels;
        unsigned char *out = cram_buffer;
        for (s = 0; s < 32; s++, level += 3, out += 2) {
            unsigned char r, g, b;
            if ((s & 15) >= 13) {
                out[0] = text_colors[((s & 15) - 13) * 2];
                out[1] = text_colors[((s & 15) - 13) * 2 + 1];
                continue;
            }
            r = nearest[level[0] + (((31 - level[0]) * k) >> 4)];
            g = nearest[level[1] + (((31 - level[1]) * k) >> 4)];
            b = nearest[level[2] + (((31 - level[2]) * k) >> 4)];
            out[0] = r | (g << 4);
            out[1] = b;
        }
        cram_due = 1;
        frame();
    }
    fade_colors(0);
}

static const unsigned char sepia_tones[32][3] = SEPIA_TONES;

/* $01: the picture in the source's old-photograph tones until the next picture, as its $03:C2F6 does: each
 * colour's entry (5R + 10G + 2B) >> 4 in its tone table ($5F:E9DC, converter/common/luma_tone.py), warm browns,
 * not a grey. Entry 32 (near white only) is taken as 31, as the MD and the MSX2 take it. */
static void gray(void)
{
    unsigned char s, *level = pic_levels;
    for (s = 0; s < 32; s++, level += 3) {
        unsigned int e;
        const unsigned char *tone;
        if ((s & 15) >= 13) continue;
        e = ((unsigned int)level[0] * 5 + (unsigned int)level[1] * 10 + (unsigned int)level[2] * 2) >> 4;
        tone = sepia_tones[e > 31 ? 31 : e];
        level[0] = tone[0];
        level[1] = tone[1];
        level[2] = tone[2];
        pic_cram[s * 2] = nearest[tone[0]] | (nearest[tone[1]] << 4);
        pic_cram[s * 2 + 1] = nearest[tone[2]];
    }
    if (!black && !fade_active) fade_colors(0);
}

/* Effects that end black ($1E, $22, $45, $06): the whole screen, text too, darkens over `frames` like
 * the source's master brightness (every color scaled by brightness / 15). */
static void darken(unsigned char frames)
{
    static unsigned char scaled[32];
    unsigned char i, s;
    finish_fade();
    for (i = 1; i <= frames; i++) {
        unsigned char brightness = 15 - (unsigned char)((15 * (unsigned int)i) / frames);
        const unsigned char *level = pic_levels;
        unsigned char *out = cram_buffer;
        {
            /* scaled[v] = nearest[v * brightness / 15], the quotient kept as a running sum */
            unsigned char quotient = 0, rest = 0;
            for (s = 0; s < 32; s++) {
                scaled[s] = nearest[quotient];
                rest += brightness;
                while (rest >= 15) {
                    rest -= 15;
                    quotient++;
                }
            }
        }
        for (s = 0; s < 32; s++, level += 3, out += 2) {
            const unsigned char *l = (s & 15) >= 13 ? text_levels + ((s & 15) - 13) * 3 : level;
            if (((s & 15) < 13 && black) || text_dark) {
                out[0] = out[1] = 0;
                continue;
            }
            out[0] = scaled[l[0]] | (scaled[l[1]] << 4);
            out[1] = scaled[l[2]];
        }
        cram_due = 1;
        frame();
    }
    black = 1;
    text_dark = 1;
    fade_colors(0);
}

/* $1E (0): two blades close the picture as the source's, cells to black as they pass (the text stays);
 * $14 (1): the next picture opens with them (picture()). | 2: the round iris's ($0C, $0D), which opens
 * from the frame after the picture's first step. */
static void blades(unsigned char arg)
{
    blade_iris = arg >> 1;
    blade_table_bank = blade_iris ? IRIS_BANK : 1;
    blade_table = blade_iris ? (const unsigned int *)0x4000 + (arg & 1) * CELLS : blade_order;
    if (arg & 1) {
        blade_next = 1;
        return;
    }
    finish_fade();
    if (black) return;
    blade_open = 0;
    blade_pos = 0;
    blade_clock = blade_iris ? -SCENE_IRIS_LEAD : -SCENE_BLADE_CLOSE_LEAD;
    while (blade_pos != CELLS || text_stale) frame();
    black = 1;
    fade_colors(0);
}

/* $00: the snow stops; after the curtains the source blanks the picture (the text stays). */
static void still(void)
{
    noise_on = 0;
    if (wave_on) {
        *(volatile unsigned char *)0xFFFE = 1;
        wave_stop();
    }
    if (snow_first | snow_wind) {
        snow_first = snow_wind = 0;
        snow_due = 1;
    }
    if (curtain_first != 0xFFFF) {
        curtain_first = 0xFFFF;
        finish_fade();
        black = 1;
        fade_colors(0);
    }
    frame();
}

static void fade_out(unsigned char speed, unsigned char arg)
{
    finish_fade();
    if (black) {
        input_delay = 0xFFFF;
        return;
    }
    start_fade(0, speed, arg & 0x7F, SCENE_FADE_OUT_DELAY);
    if (arg & 0x80) finish_fade();
}

static void newline(void)
{
    line++;
    pen_x = indent;
    edge = 0;
}

static void draw_at(unsigned int index, unsigned char x, unsigned char row)
{
    unsigned char y = Y0 + row * PITCH, xb = x >> 3;
    const unsigned char *record = glyph_record(index);
    /* The cells the glyph and its shadow (1 pixel right and down) reach. */
    unsigned char last = (x + (record[0] & 0x3F)) >> 3;
    draw_src = record + 2;
    draw_dst = &ink[y][xb];
    draw_shift = x & 7;
    draw_bytes = COLUMNS - xb > 3 ? 3 : COLUMNS - xb;
    draw_rows();
    if (!bulk) mark(y >> 3, (y + 14) >> 3, xb, last);
}

static void put(unsigned int index)
{
    if (line >= LINES) {
        /* The text up to the next wait does not fit even a fresh screen: wait here, unless the source held
         * it for a sound, then clear. */
        overflow = 1;
        if (!measuring) {
            if (!held) wait_here(1, OP_END);
            clear_screen();
        }
    }
    if (!measuring) draw_at(index, pen_x, line);
    pen_x += glyph_width(index) + 2;
    if (!measuring) {
        end_x = pen_x;
        end_line = line;
        held = 0;
    }
}

static void glyph(unsigned int index)
{
    unsigned char width = glyph_width(index);
    if (pending) {
        unsigned int before = pending - 1;
        pending = 0;
        edge = 1;
        if (pen_x + glyph_width(before) + width - 2 >= HARD) newline();
        put(before);
        put(index);
    } else if (!edge) {
        edge = pen_x + width - 1 >= SOFT;
        put(index);
    } else {
        unsigned char kind = glyph_record(index)[0] >> 6;
        if (kind == 1) pending = index + 1;
        else if (kind == 0) {
            put(index);
            pen_x = (unsigned char)HANG;
            if (!measuring) end_x = (unsigned char)HANG;
        } else {
            if (pen_x + width - 1 >= HARD) newline();
            put(index);
        }
    }
}

static void flush(unsigned char new_line_first)
{
    if (pending) {
        unsigned int before = pending - 1;
        pending = 0;
        if (new_line_first) newline();
        put(before);
    }
}

static void name(unsigned char which, unsigned char typing)
{
    const unsigned int *p;
    for (p = which < 2 ? text_names[which] : culprit_names[which - 2]; *p != 0xFFFF; p++) {
        glyph(*p);
        if (typing) {
            unsigned char k;
            frame();
            for (k = glyph_delay; k; k--) frame();
        }
    }
}

/* A glyph op, already read. The most frequent glyphs come first in the font, so the
 * short form needs neither another byte nor a table. OP_OPTION's label stays a word. */
static unsigned int glyph_index(unsigned char op)
{
    if (op >= TEXT_SHORT_GLYPH) return op - TEXT_SHORT_GLYPH;
    return ((op & 0x7F) << 8) | next_byte();
}

/* OP_JUMP's bytes: a way that rejoins the route goes on at the route's code (bank from TEXT_BANK, address). */
static void jump(void)
{
    unsigned char bank = next_byte();
    unsigned int to = next_byte() << 8;
    to |= next_byte();
    text_bank = TEXT_BANK + bank;
    map_text();
    text_ptr = (const unsigned char *)to;
}

/* The next op, past a bank's end or a jump. */
static unsigned char peek(void)
{
    for (;;) {
        if (*text_ptr == OP_NEXT_BANK) {
            text_bank++;
            map_text();
            text_ptr = (const unsigned char *)0x8000;
        } else if (*text_ptr == OP_JUMP) {
            text_ptr++;
            jump();
        } else {
            return *text_ptr;
        }
    }
}

/* The bytes of the ops that change no layout, with the op, by op up to OP_DISSOLVE (0: an op that
 * changes the text, or a glyph). A table: slot 0 is nearly full. */
static const unsigned char skip_sizes[] = {
    0, 0, 0, 0, 0, 2, 0, 0, 6, 3,       /* END LF PARA WAIT CLEAR SYNC NAME NEXT_BANK PICTURE FADE_OUT */
    4, 1, 1, 2, 3, 4, 1, 0, 0, 0,       /* SHOW FLASH GRAY DARKEN CURTAINS SNOW STILL CHOICE OPTION CHOOSE */
    4, 5, 2, 2, 4, 1, 3, 1, 5, 2,       /* MUSIC MUSIC_FADE SOUND SOUND_STOP SOUND_WAIT CREDITS CULPRIT HELD BRANCH DELAY */
    0, 2, 0, 2, 2, 3, 2, 1, 9, 6,       /* LINE BLADES JUMP TOP STRETCH INPUT_DELAY MORPH WAVE SOUND_SWITCH MUSIC_SECTION */
    3, 3, 2, 3, 2, 2                    /* ROLL_AT SAVE ANSWER WORKING GATE DISSOLVE */
};

static unsigned char skip_size(unsigned char op)
{
    return op <= OP_DISSOLVE ? skip_sizes[op] : 0;
}

/* An alternative (text_ptr past its OP_OPTION): the label at LABEL_X, the text from OPTION_X up to the
 * next OP_OPTION or OP_CHOOSE (not read); ends on the line after it. */
static void option(unsigned char typing)
{
    unsigned int label = next_byte() << 8;
    label |= next_byte();
    pen_x = LABEL_X;
    edge = 0;
    put(label);
    if (typing) frame();
    pen_x = indent = OPTION_X;
    for (;;) {
        unsigned char op = peek();
        if (op & 0x80) {
            text_ptr++;
            glyph(glyph_index(op));
            if (typing) frame();
        } else if (op == OP_NAME) {
            text_ptr++;
            name(next_byte(), typing);
        } else if (op == OP_LF) {
            text_ptr++;
            flush(0);
            newline();
        } else break;
    }
    flush(0);
    newline();
}

/* The pen and the program's position, for measuring ahead. */
static struct {
    unsigned char bank, x, line, edge, indent, end_x, end_line, measuring;
    const unsigned char *ptr;
    unsigned int pending;
} saved;

static void save(void)
{
    saved.bank = text_bank;
    saved.ptr = text_ptr;
    saved.x = pen_x;
    saved.line = line;
    saved.edge = edge;
    saved.pending = pending;
    saved.indent = indent;
    saved.end_x = end_x;
    saved.end_line = end_line;
    saved.measuring = measuring;
    measuring = 1;
    overflow = 0;
}

static void restore(void)
{
    text_bank = saved.bank;
    map_text();
    text_ptr = saved.ptr;
    pen_x = saved.x;
    line = saved.line;
    edge = saved.edge;
    pending = saved.pending;
    indent = saved.indent;
    end_x = saved.end_x;
    end_line = saved.end_line;
    measuring = saved.measuring;
    overflow = 0;
}

static void start_choice(void)
{
    flush(0);
    if (pen_x != X0) newline();
}

/* Whether the text from here to the next wait or clear (a choice's alternatives included) stays within
 * the lines. */
/* to_line_feed: only up to the next line feed (OP_LINE). */
static unsigned char fits(unsigned char to_line_feed)
{
    unsigned char result;
    save();
    for (;;) {
        unsigned char op = next_byte();
        if (op & 0x80) {
            glyph(glyph_index(op));
            continue;
        }
        if (op == OP_NAME) name(next_byte(), 0);
        else if (op == OP_LF || op == OP_LINE) {
            flush(0);
            if (to_line_feed) break;
            newline();
        }
        else if (skip_size(op)) text_ptr += skip_size(op) - 1;
        else if (op == OP_NEXT_BANK) { text_bank++; map_text(); text_ptr = (const unsigned char *)0x8000; }
        else if (op == OP_JUMP) jump();
        else {
            if (op == OP_PARA || op == OP_WAIT) flush(op == OP_WAIT);
            if (op == OP_CHOICE) {
                unsigned char before = overflow, top, total = 0, longest = 0, count = 0;
                text_ptr += 2;
                start_choice();
                top = line;
                while (peek() == OP_OPTION) {
                    unsigned char first = line;
                    text_ptr++;
                    option(0);
                    total += line - first;
                    if (line - first > longest) longest = line - first;
                    count++;
                }
                if (total > LINES) overflow = before || top + count - 1 + longest > LINES;   /* cut but one */
            }
            break;
        }
    }
    result = !overflow;
    restore();
    return result;
}

/* The next op that changes the text. */
static unsigned char following(void)
{
    unsigned char bank = text_bank, op;
    const unsigned char *ptr = text_ptr;
    for (;;) {
        op = peek();
        if (!skip_size(op)) break;
        text_ptr += skip_size(op);
    }
    text_bank = bank;
    map_text();
    text_ptr = ptr;
    return op;
}

/* A button wait of the text; the screen is cleared after it when the text up to the next wait does
 * not fit. */
static void text_wait(void)
{
    unsigned char fit = fits(0), next = following();
    wait_here(!fit || next == OP_CLEAR || next == OP_END, next);
    if (!fit) clear_screen();
}

/* A wait before the screen is cleared within a choice. */
static void choice_page(void)
{
    wait_here(1, OP_END);
    clear_screen();
}

/* The choice shown: where every alternative's text starts and the lines it takes in full, whether the ones
 * not under the cursor are cut to a line, its first line and the cursor. */
static unsigned char option_bank[OPTIONS], option_lines[OPTIONS];
static const unsigned char *option_ptr[OPTIONS];
static unsigned char choice_count, choice_short, choice_top, choice_cursor;
static unsigned char working, remaining;        /* first-play flags and the rest of a name's answer */
static unsigned char cursor_due;                /* a cut choice's arrow: choose() shows it when all is drawn */

/* An alternative cut to one line (text_ptr past its OP_OPTION): its label, its glyphs while they and the
 * ellipsis end before HARD, up to its first line feed, then the ellipsis; ends on the line after it
 * (gg_text.Layout.short). */
static void option_short(unsigned char typing)
{
    unsigned int label = next_byte() << 8, one[2];
    unsigned char room = 1, ellipsis = glyph_width(TEXT_ELLIPSIS) + 2;
    label |= next_byte();
    pen_x = LABEL_X;
    edge = 0;
    put(label);
    if (typing) frame();
    pen_x = indent = OPTION_X;
    one[1] = 0xFFFF;
    while (room) {
        unsigned char op = peek();
        const unsigned int *p;
        if (op & 0x80) {
            text_ptr++;
            one[0] = glyph_index(op);
            p = one;
        } else if (op == OP_NAME) {
            text_ptr++;
            p = text_names[next_byte()];
        } else {
            break;                              /* a line feed, the next alternative or the choice's end */
        }
        for (; *p != 0xFFFF; p++) {
            if (pen_x + glyph_width(*p) + ellipsis > HARD) {
                room = 0;
                break;
            }
            put(*p);
            if (typing) frame();
        }
    }
    put(TEXT_ELLIPSIS);
    if (typing) frame();
    newline();
}

/* The first line of alternative k as the choice shows it now. */
static unsigned char option_line(unsigned char k)
{
    unsigned char j, l = choice_top;
    for (j = 0; j < k; j++) l += choice_short && j != choice_cursor ? 1 : option_lines[j];
    return l;
}

/* Alternative k from the pen's line (typing: a glyph a frame), cut unless it is under the cursor. */
static void option_at(unsigned char k, unsigned char typing)
{
    text_bank = option_bank[k];
    map_text();
    text_ptr = option_ptr[k];
    if (choice_short && k != choice_cursor && option_lines[k] > 1) option_short(typing);
    else option(typing);
}

/* The text pixels of display rows y0 to y1 - 1, right of the cursor's column, in the selected color (slot 13:
 * plane 1 off) or the text's (15), changed in VRAM: the tiles compose_cell would give, without composing them
 * again (8 bytes a cell). Cells still to be written are left to refresh(), which uses select_top/bottom. */
static void recolor(unsigned char y0, unsigned char y1, unsigned char selected)
{
    unsigned char r, c, k, y, bits, b;
    for (r = y0 >> 3; r <= (unsigned char)(y1 - 1) >> 3; r++)
        for (c = 1; c < COLUMNS; c++) {
            unsigned int cell = (r << 4) + (r << 2) + c, address = ((FIRST_SLOT + cell) << 5) + 1;
            if (!IS_SET(inked, cell) || IS_SET(stale, cell)) continue;
            for (k = 0, y = r << 3; k < 8; k++, y++, address += 4) {
                if (y < y0 || y >= y1 || !(bits = ink[y][c])) continue;
                __asm__("di");
                vdp_control = address & 0xFF;
                vdp_control = (address >> 8) & 0x3F;    /* read plane 1 of the row */
                __asm__("ex (sp), hl\n ex (sp), hl");  /* 38 cycles for the VDP to fetch it */
                b = vdp_data;
                __asm__("ex (sp), hl\n ex (sp), hl");  /* and the next one it fetches after a read */
                vdp_control = address & 0xFF;
                vdp_control = 0x40 | (address >> 8);
                vdp_data = selected ? b & ~bits : b | bits;
                __asm__("ei");
            }
        }
}

/* After drawing in bulk from cell row r0 down: the cells that had ink or have it now (or its shadow) are
 * written again by refresh(), from the picture when they have none left. */
static void mark_area(unsigned char r0)
{
    unsigned char r, c, any, bit;
    unsigned int cell = (r0 << 4) + (r0 << 2);
    unsigned char *in = inked + (cell >> 3), *st = stale + (cell >> 3);
    const unsigned char *p = ink[r0 << 3];
    bit = bit_of[cell & 7];
    for (r = r0; r < ROWS; r++, p += 7 * COLUMNS)
        for (c = 0; c < COLUMNS; c++, p++) {
            /* the cell's 8 rows, the row above, and the last pixel of the cells to the left (the shadow) */
            any = p[0] | p[20] | p[40] | p[60] | p[80] | p[100] | p[120] | p[140];
            if (r) any |= p[-20];
            if (c) any |= (p[-1] | p[19] | p[39] | p[59] | p[79] | p[99] | p[119] | p[139] | (r ? p[-21] : 0)) & 1;
            if (any || (*in & bit)) {
                if (any) *in |= bit;
                else *in &= ~bit;
                if (!(*st & bit)) {
                    *st |= bit;
                    text_stale++;
                }
            }
            bit <<= 1;
            if (!bit) {
                bit = 1;
                in++;
                st++;
            }
        }
    stale_next = 0;
}

/* The rows of the cursor's alternative. */
static void cursor_rows(void)
{
    unsigned char first = option_line(choice_cursor);
    select_top = Y0 + first * PITCH;
    select_bottom = Y0 + (first + option_lines[choice_cursor] - 1) * PITCH + GLYPH_ROWS;
}

/* The cursor to alternative `to` (the one above or below). In a cut choice the arrow goes, choose() shows it
 * again when the drawing has ended, and the alternatives are laid out again from the first that changes (its
 * cells written over the next frames, in the colors of the new cursor); otherwise only the color moves. */
static void move_cursor(unsigned char to)
{
    unsigned char k, from = to < choice_cursor ? to : choice_cursor, bank = text_bank;
    const unsigned char *ptr = text_ptr;
    cursor_hide();
    if (choice_short) {
        unsigned char y;
        frame();                                /* the arrow off the screen before anything is drawn */
        choice_cursor = to;
        line = option_line(from);                       /* the same before and after: the ones above are cut */
        y = Y0 + line * PITCH;
        memset(ink[y], 0, (unsigned int)(HEIGHT - y) * COLUMNS);
        cursor_rows();
        bulk = 1;
        for (k = from; k < choice_count; k++) option_at(k, 0);
        bulk = 0;
        mark_area(y >> 3);
        indent = pen_x = X0;
        text_bank = bank;
        map_text();
        text_ptr = ptr;
    } else {
        recolor(select_top, select_bottom, 0);
        choice_cursor = to;
        cursor_rows();
        recolor(select_top, select_bottom, 1);
    }
    cursor_line = option_line(to);
    if (choice_short) cursor_due = 1;
    else cursor_draw();
}

/* The choice's wait: the arrow left of the cursor's label, blinking as wait_button's (after a move in a cut
 * choice hidden until refresh() has written the last cell, the buttons read meanwhile); up and down move the
 * cursor, and 1, 2 or Start go on from the fixed route's alternative or one with a branch. */
static void choose(void)
{
    unsigned char blink = 16;
    cursor_glyph = TEXT_CURSOR_ARROW;
    cursor_x = CURSOR_X;
    cursor_line = option_line(choice_cursor);
    cursor_due = 0;
    cursor_draw();
    frame();
    text_waits++;
    text_waiting = 1;
    taken_presses();                    /* as in wait_button: ignore presses from before the choice opened */
    for (;;) {
        if (cursor_due) {
            if (!text_stale) {
                cursor_due = 0;
                cursor_draw();
                blink = 16;
            }
        } else if (!--blink) {
            if (cursor_on) cursor_hide();
            else cursor_draw();
            blink = 15;
        }
        frame();
        {
            unsigned char pressed = taken_presses();
            if (pressed & GO) break;             /* the compiler requires every option */
            if ((pressed & UP) && choice_cursor > 0) {
                move_cursor(choice_cursor - 1);
                blink = 16;
            } else if ((pressed & DOWN) && choice_cursor + 1 < choice_count) {
                move_cursor(choice_cursor + 1);
                blink = 16;
            }
        }
    }
    text_input_at = vblank_count;
    text_waiting = 0;
}

/* A choice (text_ptr past OP_CHOICE): every alternative (cut when they do not fit a screen), the first
 * under the cursor in the selected color with the arrow left of its label, the wait, and a clear. */
static void choice(void)
{
    unsigned char count = next_byte(), k, total = 0, longest = 0, size, bank;
    const unsigned char *ptr;
    text_ptr++;                                 /* example choice and branch mask (verification) */
    start_choice();
    /* Every alternative's text and its lines in full (measured), then past OP_CHOOSE. */
    save();
    for (k = 0; k < count; k++) {
        unsigned char first = line;
        peek();
        text_ptr++;                             /* OP_OPTION */
        option_bank[k] = text_bank;
        option_ptr[k] = text_ptr;
        option(0);
        option_lines[k] = line - first;
        total += option_lines[k];
        if (option_lines[k] > longest) longest = option_lines[k];
    }
    peek();
    bank = text_bank;
    ptr = text_ptr + 1;
    restore();
    choice_count = count;
    choice_short = total > LINES;
    size = choice_short ? count - 1 + longest : total;
    if (line && line + size > LINES) choice_page();
    choice_top = line;
    choice_cursor = 0;                          /* the source's cursor starts on the first */
    for (k = 0; k < count; k++) {
        if (k) {
            unsigned char f;
            for (f = 0; f < CHOICE_GAP; f++) frame();
        }
        option_at(k, 1);
    }
    text_bank = bank;
    map_text();
    text_ptr = ptr;
    indent = pen_x = X0;
    /* The source polls 3 frames after the last glyph and shows the color a frame later. */
    frame();
    cursor_rows();
    recolor(select_top, select_bottom, 1);
    frame();
    choose();
    cursor_hide();
    select_top = select_bottom = 0;
    clear_screen();
}

/* The culprit's name entry (text_ptr past OP_CULPRIT: the check's list and example answer):
 * profile.c, from bank 2 (PROFILE_CODE_BANK). The screen is black before and after it. */
static void culprit(void)
{
    unsigned char list = next_byte();
    text_ptr++;
    *(volatile unsigned char *)0xFFFE = PROFILE_CODE_BANK;
    profile_culprit(list);
    remaining = culprit_answer;
    map_text();
}

void text_run(void)
{
    unsigned char k;
    /* Blank the window first (from the next VBlank): the last power-on frame is still on screen. */
    write_names = 1;
    working = 0;
    clear_screen();
    /* Black background colors, the text's colors in both palettes; sprite patterns from $2000. */
    fade_colors(0);
    __asm__("di");
    vdp_control = 0xFF;
    vdp_control = 0x86;
    __asm__("ei");
    frame();
    text_bank = text_start_bank;
    map_text();
    text_ptr = text_start_ptr;
    for (;;) {
        unsigned char op = next_byte();
        if (op & 0x80) {
            glyph(glyph_index(op));
            frame();
            for (k = glyph_delay; k; k--) frame();
            continue;
        }
        switch (op) {
        case OP_LF:
            flush(0);
            newline();
            break;
        case OP_LINE:
            /* The red screen's lines ($0E): the source does not wait between them, so neither here. */
            flush(0);
            newline();
            if (!fits(1)) {
                for (k = LINE_PAUSE; k; k--) frame();
                clear_screen();
            }
            break;
        case OP_PARA:
            flush(0);
            newline();
            text_wait();
            break;
        case OP_WAIT:
            flush(1);
            text_wait();
            break;
        case OP_CHOICE:
            choice();
            break;
        case OP_CLEAR:
            flush(1);
            clear_screen();
            break;
        case OP_SYNC: {
            /* Tens of frames, counted in VBlanks: a slow frame() does not lengthen it. */
            unsigned int until = vblank_count + next_byte() * 10;
            while ((int)(vblank_count - until) < 0) frame();
            break;
        }
        case OP_NAME:
            name(next_byte(), 1);
            break;
        case OP_PICTURE: {
            unsigned int index = next_byte() << 8;
            unsigned char load, speed;
            index |= next_byte();
            load = next_byte();
            speed = next_byte();
            picture(index, load, speed, next_byte());
            map_text();
            break;
        }
        case OP_FADE_OUT: {
            unsigned char speed = next_byte();
            fade_out(speed, next_byte());
            break;
        }
        case OP_SHOW: {
            unsigned int index = next_byte() << 8;
            index |= next_byte();
            show(index, next_byte());
            break;
        }
        case OP_FLASH:
            flash();
            break;
        case OP_GRAY:
            gray();
            break;
        case OP_DARKEN:
            darken(next_byte());
            break;
        case OP_STRETCH:
            /* $06, or $07 with SHUTTER (stretch.c, bank 1), then black as darken's end. */
            *(volatile unsigned char *)0xFFFE = 1;
            stretch_run(next_byte());
            darken(1);
            break;
        case OP_BLADES:
            blades(next_byte());
            break;
        case OP_CURTAINS: {
            unsigned int first = next_byte() << 8;
            first |= next_byte();
            curtain_first = first;
            curtain_left = curtain_right = curtain_step = 0;
            curtain_wait = curtain_script[0] + 1;
            show(first, 0);
            break;
        }
        case OP_SNOW: {
            unsigned char kind = next_byte();
            unsigned int start = next_byte() << 8;
            snow_start(kind, start | next_byte());
            break;
        }
        case OP_STILL:
            still();
            break;
        case OP_MUSIC: {
            unsigned char song = next_byte();
            unsigned int frames = next_byte() << 8;
            frames |= next_byte();
            music_play(song, frames);
            break;
        }
        case OP_MUSIC_FADE: {
            unsigned char level = next_byte();
            unsigned int frames = next_byte() << 8;
            frames |= next_byte();
            music_fade(level, frames, next_byte());
            break;
        }
        case OP_ROLL_AT: {
            /* A frame from the roll's start, in VBlanks (gg_roll: its picture changes kept off its pages' appearances). */
            unsigned int until = next_byte() << 8;
            until = credits_begin + (until | next_byte());
            while ((int)(vblank_count - until) < 0) frame();
            break;
        }
        case OP_CREDITS:
            credits_begin = vblank_count;
            credits_next = 0;
            break;
        case OP_CULPRIT:
            culprit();
            break;
        case OP_SOUND:
            sound_play(next_byte());
            break;
        case OP_SOUND_STOP:
            sound_stop(next_byte());
            break;
        case OP_MUSIC_SECTION:
            *(volatile unsigned char *)0xFFFE = 1;
            music_section(text_ptr);
            text_ptr += 5;
            break;
        case OP_SOUND_SWITCH:
            *(volatile unsigned char *)0xFFFE = 1;
            sound_switch(text_ptr);
            text_ptr += 8;
            break;
        case OP_SOUND_WAIT: {
            /* The source waits for the effect's end or its next marker. */
            unsigned char effect = next_byte();
            unsigned int frames = next_byte() << 8;
            frames |= next_byte();
            while (sound_playing(effect, frames)) frame();
            break;
        }
        case OP_HELD:
            held = 1;
            break;
        case OP_DELAY:
            glyph_delay = next_byte();
            break;
        case OP_INPUT_DELAY:
            input_delay = next_byte() << 8;
            input_delay |= next_byte();
            break;
        case OP_MORPH:
            morph_next = next_byte();
            break;
        case OP_WAVE:
            *(volatile unsigned char *)0xFFFE = 1;
            wave_start();
            break;
        case OP_TOP:
            /* A page the source writes below its picture: from this line (gg_text.tops). */
            line = end_line = next_byte();
            break;
        case OP_ANSWER:
            k = next_byte();
            choice_cursor = remaining < k ? remaining : k - 1;
            remaining -= choice_cursor + 1;      /* overflow answers the next hidden choice */
            break;
        case OP_WORKING:
            k = next_byte();
            working = (working & ~k) | next_byte();
            break;
        case OP_GATE:
            choice_cursor = !!(working & next_byte());
            break;
        case OP_DISSOLVE: {
            unsigned int until;
            SLOT1 = 1;
            until = dissolve_step(next_byte());
            while ((int)(vblank_count - until) < 0 || text_stale) frame();
            break;
        }
        case OP_BRANCH: {
            /* After a choice: the alternative taken goes on in its own code. */
            unsigned char option = next_byte(), bank = next_byte();
            unsigned int to = next_byte() << 8;
            to |= next_byte();
            if (option == choice_cursor) {
                text_bank = TEXT_BANK + bank;
                map_text();
                text_ptr = (const unsigned char *)to;
            }
            break;
        }
        case OP_JUMP:
            jump();
            break;
        case OP_NEXT_BANK:
            text_bank++;
            map_text();
            text_ptr = (const unsigned char *)0x8000;
            break;
        case OP_SAVE: {
            /* The page into the bookmark (save.c, bank 2: the next glyph maps its font bank again). */
            unsigned int page = next_byte() << 8;
            page |= next_byte();
            *(volatile unsigned char *)0xFFFE = PROFILE_CODE_BANK;
            save_at(page);
            map_text();
            break;
        }
        default:
            text_done = 1;
            for (;;) frame();
        }
    }
}
