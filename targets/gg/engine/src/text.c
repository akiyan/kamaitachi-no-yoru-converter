/* Game Gear runtime: the route's text (docs/gg.md).
 *
 * The converter's text program (converter/gg/gg_text.py) holds the glyphs, line
 * feeds, waits and page clears of the fixed route; the font holds every glyph
 * used as 14 rows of 16 bits with its width and layout class. This file lays
 * the text out like the source ($00:A0E7-$A271) on a 160x144 screen, 8 lines 18
 * pixels apart, and breaks pages only at the source's waits: after a wait, when
 * the text up to the next wait does not fit in the lines left, it clears first.
 * gg_text.Layout is the same algorithm in Python; keep the two in step.
 *
 * Every window cell has its own VRAM tile: the cell of the picture behind the
 * text (converter/gg/gg_scene.py) with the text and its shadow drawn over it.
 * Glyphs are drawn into a 1-bit RAM bitmap; changed cells are composed and
 * uploaded in VBlank. A new picture or a page clear over a picture marks cells
 * stale; refresh() writes them during the display, from the top, until the VDP's
 * line counter nears VBlank. A page clear over black points the window's name
 * table at the blank tile 0 instead.
 * The background colors fade like the source's (CRAM computed every frame); the
 * text's colors (slots 13-15 of both palettes) never fade.
 */
#include "layout.h"
#include "text.h"
#include "profile.h"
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
#define COLUMNS 20
#define ROWS 18
#define HEIGHT 144
#define WINDOW_ROW 3
#define WINDOW_COLUMN 6
#define FIRST_SLOT 1
#define QUEUE 16
#define CELLS (ROWS * COLUMNS)
#define REFRESH_STOP 0xB0                       /* refresh() stops at this display line (VBlank at $C0) */

enum { OP_END, OP_LF, OP_PARA, OP_WAIT, OP_CLEAR, OP_SYNC, OP_NAME, OP_NEXT_BANK, OP_PICTURE, OP_FADE_OUT, OP_SHOW,
       OP_FLASH, OP_GRAY, OP_DARKEN, OP_CURTAINS, OP_SNOW, OP_STILL };

extern volatile unsigned int vblank_count;

/* draw.s */
extern const unsigned char *draw_src, *cp_bg;
extern unsigned char *draw_dst, *cp_ink, *cp_out;
extern unsigned char draw_shift, draw_bytes, cp_flags;
void draw_rows(void);
void compose_cell(void);
void write_cell(unsigned int cell, const unsigned char *tile);
void write_picture_cell(unsigned int cell);
void mark_changes(const unsigned int *cells);
void snow_move(unsigned char count);

static unsigned char ink[HEIGHT][COLUMNS];
static const unsigned int names[2][7] = TEXT_NAMES;

static unsigned char pen_x, line, edge, measuring, overflow;
static unsigned int pending;                    /* glyph index + 1; 0: none */

static unsigned char text_bank;
static const unsigned char *text_ptr;

static unsigned char dirty_count;
static unsigned int dirty[QUEUE];
static unsigned char queued;
static unsigned int queue_cell[QUEUE];
static unsigned char queue_tile[QUEUE][32];
static unsigned char clear_rows;                /* name table rows still to blank (2 frames) */
static unsigned char buttons;

unsigned int pic_cells[CELLS];                  /* tile | palette << 15 of the picture's cells (0: none) */
unsigned char tiles_bank = TILES_BANK;          /* for draw.s */
const unsigned int nt_address[CELLS] = SCENE_NT_ADDRESSES;      /* name table address of every cell */
static unsigned char pic_cram[64];              /* the picture's colors */
static unsigned char pic_levels[96];            /* their 5-bit levels (r, g, b), where the fades start */
unsigned char stale[CELLS / 8];                 /* cells to write again (draw.s mark_changes) */
static unsigned char inked[CELLS / 8];          /* cells drawn into since the last clear */
unsigned int text_stale;                        /* stale cells (verification: the screen is settled at 0) */
static unsigned int stale_next;
static const unsigned char row_of[CELLS] = SCENE_CELL_ROWS;
static unsigned char black = 1;                 /* the background colors are black */

static unsigned char fade_active, fade_in, cram_due;
static unsigned char text_dark;                 /* the text's colors are black (after DARKEN, until a picture) */
static const unsigned char text_levels[9] = SCENE_TEXT_LEVELS;  /* 5-bit levels of slots 13, 14, 15 */

/* The curtains ($30): the 9 states of their cels from curtain_first (left blank/first/second x right). */
static const unsigned char curtain_script[2 * SCENE_CURTAIN_STEPS] = SCENE_CURTAIN_SCRIPT;
static unsigned int curtain_first = 0xFFFF;
static unsigned char curtain_step, curtain_wait, curtain_left, curtain_right;

/* The snow ($08, $09): FLAKES sprites of 3 patterns in the snow's slot of palette 1. */
#define FLAKES 36
#define SNOW_TILE 440                           /* VRAM tiles 440-442 (sprite patterns from $2000) */
struct flake { unsigned int x, y; int dx, dy; };   /* 8.8 fixed, VDP coordinates (draw.s snow_move) */
struct flake flakes[FLAKES];
int snow_dx;                                    /* the forest's wind */
static unsigned char flake_tile[FLAKES], sat_y[FLAKES + 1], sat_xt[2 * FLAKES];
static unsigned char snow_kind, snow_due;
static unsigned int snow_random = 0xACE1;
static signed char snow_sway = 1;
static unsigned int fade_ready, fade_delta, fade_maximum, fade_step, fade_count;
static unsigned char cram_buffer[64];
static const unsigned char nearest[32] = SCENE_NEAREST;
static const unsigned char text_colors[6] = SCENE_TEXT_CRAM;    /* slots 13, 14, 15 */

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
    *(volatile unsigned char *)0xFFFE = TILES_BANK + (index >> 9);
    return (const unsigned char *)(0x4000 + ((index & 511) << 5));
}

static const unsigned char bit_of[8] = {1, 2, 4, 8, 16, 32, 64, 128};
#define IS_SET(bits, cell) ((bits)[(cell) >> 3] & bit_of[(cell) & 7])

/* The cell's tile: the picture's, with the text (color 15) and its shadow (color 14) over it
 * (draw.s compose_cell). */
static void compose(unsigned int cell, unsigned char *out)
{
    unsigned char r = row_of[cell], c = cell - (r << 4) - (r << 2);
    cp_bg = pool_tile(cell);
    cp_ink = &ink[0][0] + (unsigned int)r * (8 * COLUMNS) + c;
    cp_out = out;
    cp_flags = (c ? 1 : 0) | (r ? 2 : 0);
    compose_cell();
}

/* Write stale cells (during the display: upload_tile keeps the VDP's pace), all of them or until the
 * display nears its end. */
static void refresh(unsigned char all)
{
    static unsigned char tile[32];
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
            compose(cell, tile);
            write_cell(cell, tile);
        } else {
            write_picture_cell(cell);
        }
    }
}

/* CRAM with the background colors lowered by `loss` (1/1024 levels, gg_boot.fade_color); the text's
 * slots keep their colors. */
static void fade_colors(unsigned int loss)
{
    unsigned char whole = loss >> 10, eighths = (loss >> 7) & 7, k;
    unsigned char red = whole + (eighths >= 2), green = whole + (eighths >= 5);
    const unsigned char *level = pic_levels;
    unsigned char *out = cram_buffer;
    for (k = 0; k < 32; k++, level += 3, out += 2) {
        unsigned char slot = k & 15;
        if (slot >= 13) {
            if (text_dark) {
                out[0] = out[1] = 0;
            } else {
                out[0] = text_colors[(slot - 13) * 2];
                out[1] = text_colors[(slot - 13) * 2 + 1];
            }
        } else if (black) {
            out[0] = out[1] = 0;
        } else if (!loss) {
            out[0] = pic_cram[k * 2];
            out[1] = pic_cram[k * 2 + 1];
        } else {
            unsigned char r = level[0] > red ? nearest[level[0] - red] : 0;
            unsigned char g = level[1] > green ? nearest[level[1] - green] : 0;
            unsigned char b = level[2] > whole ? nearest[level[2] - whole] : 0;
            out[0] = r | (g << 4);
            out[1] = b;
        }
    }
    cram_due = 1;
}

/* The fade's colors for this frame (written in the next VBlank). */
static void fade_frame(void)
{
    unsigned int done, loss;
    if (!fade_active || (int)(vblank_count - fade_ready) < 0) return;
    done = (fade_step + 1) * fade_delta;
    if (fade_in) {
        loss = done >= fade_maximum ? 0 : fade_maximum - done;
        black = 0;
        fade_colors(loss);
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
    fade_active = 1;
}

/* Snow ------------------------------------------------------------------------------- */
/* 16-bit xorshift (7, 9, 8), as the Mega Drive's snow. */
static unsigned char random8(void)
{
    snow_random ^= snow_random << 7;
    snow_random ^= snow_random >> 9;
    snow_random ^= snow_random << 8;
    return (unsigned char)(snow_random ^ (snow_random >> 8));
}

/* A flake at the top (or anywhere, at the start), with its own speed. */
static void flake_spawn(struct flake *f, unsigned char anywhere)
{
    f->x = (unsigned int)(48 + random8() % 200) << 8;
    f->y = (unsigned int)(anywhere ? 16 + random8() % 152 : 16 + (random8() & 7)) << 8;
    /* Steps of two frames (snow_frame moves the flakes every other frame). */
    if (snow_kind == 8) {
        f->dy = 2 * (160 + (random8() & 127));  /* the pension: 0.6-1.1 pixels a frame, to the lower left */
        f->dx = -2 * (32 + (random8() & 63));
    } else {
        f->dy = 2 * (96 + (random8() & 127));   /* the forest: 0.4-0.9, the wind sways them */
        f->dx = 2 * ((random8() & 31) - 16);
    }
}

static void snow_frame(void)
{
    unsigned char i, *y = sat_y, *xt = sat_xt;
    struct flake *f = flakes;
    if (!snow_kind || (vblank_count & 1)) return;     /* every other frame: half the work */
    if (snow_kind == 9 && !(random8() & 7)) {
        /* The forest: the wind swings between left and right. */
        snow_dx += 2 * snow_sway;
        if (snow_dx == 128 || snow_dx == -128) snow_sway = -snow_sway;
    }
    snow_move(FLAKES);
    for (i = 0; i < FLAKES; i++, f++) {
        unsigned char fy = f->y >> 8, fx = f->x >> 8;
        if (fy >= 168 || fx < 40 || fx >= 248) {
            flake_spawn(f, 0);
            fy = f->y >> 8;
            fx = f->x >> 8;
        }
        *y++ = fy - 1;                          /* sprites show one line below their Y */
        *xt++ = fx;
        *xt++ = (SNOW_TILE - 256) + flake_tile[i];
    }
    *y = 0xD0;                                  /* the list ends */
    snow_due = 1;
}

static void snow_upload(void)
{
    unsigned char i;
    const unsigned char *p;
    if (!snow_due) return;
    vdp_control = 0x00;
    vdp_control = 0x7F;                         /* $3F00: the sprites' Y */
    if (!snow_kind) {
        vdp_data = 0xD0;
    } else {
        for (i = FLAKES + 1, p = sat_y; i; i--) vdp_data = *p++;
        vdp_control = 0x80;
        vdp_control = 0x7F;                     /* $3F80: X and pattern */
        for (i = 2 * FLAKES, p = sat_xt; i; i--) vdp_data = *p++;
    }
    snow_due = 0;
}

static void snow_start(unsigned char kind)
{
    static const unsigned char patterns[3][8] = {
        {0, 0, 0, 0x10, 0, 0, 0, 0},            /* a dot */
        {0, 0, 0x20, 0, 0, 0x04, 0, 0},         /* two dots */
        {0, 0, 0x10, 0x38, 0x10, 0, 0, 0},      /* a small cross */
    };
    unsigned char i, j;
    __asm__("di");
    vdp_control = (SNOW_TILE * 32) & 0xFF;
    vdp_control = 0x40 | ((SNOW_TILE * 32) >> 8);
    for (i = 0; i < 3; i++)
        for (j = 0; j < 8; j++) {
            /* color SCENE_SNOW_SLOT (12 = planes 2 and 3) */
            vdp_data = (SCENE_SNOW_SLOT & 1) ? patterns[i][j] : 0;
            vdp_data = (SCENE_SNOW_SLOT & 2) ? patterns[i][j] : 0;
            vdp_data = (SCENE_SNOW_SLOT & 4) ? patterns[i][j] : 0;
            vdp_data = (SCENE_SNOW_SLOT & 8) ? patterns[i][j] : 0;
        }
    __asm__("ei");
    snow_kind = kind;
    snow_dx = 0;
    for (i = 0; i < FLAKES; i++) {
        flake_spawn(&flakes[i], 1);
        flake_tile[i] = random8() % 3;
    }
}

/* Curtains ---------------------------------------------------------------------------- */
static void show(unsigned int index, unsigned char stay);

static void curtains_frame(void)
{
    unsigned char cel;
    if (curtain_first == 0xFFFF || --curtain_wait) return;
    cel = curtain_script[curtain_step * 2 + 1];
    if (cel < 3) curtain_left = cel + 1;
    else curtain_right = cel - 2;
    show(curtain_first + curtain_left * 3 + curtain_right, 0);
    if (++curtain_step == SCENE_CURTAIN_STEPS) curtain_step = 0;
    curtain_wait = curtain_script[curtain_step * 2] + 1;
}

/* Frames and input ------------------------------------------------------------------ */

static void frame(void);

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
    unsigned char now;
    curtains_frame();
    snow_frame();
    queue_dirty();
    fade_frame();
    refresh(0);
    wait_vblank();
    __asm__("di");
    upload();
    snow_upload();
    __asm__("ei");
    now = (~pad_port & 0x30) | (~start_port & 0x80);
    buttons = now;
}

static void wait_button(void)
{
    unsigned char before = 0xFF, k = 0;
    frame();
    text_waits++;
    text_waiting = 1;
    for (;;) {
        frame();
#if TEXT_AUTO
        if (++k >= TEXT_AUTO_FRAMES) break;
        (void)before;
#else
        if (buttons & ~before) break;
        before = buttons;
#endif
    }
    text_waiting = 0;
}

/* Layout ------------------------------------------------------------------------------- */
static void clear_screen(void)
{
    unsigned char k;
    memset(ink, 0, sizeof(ink));
    pen_x = X0;
    line = 0;
    edge = 0;
    pending = 0;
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
    /* Write the cells with text again from the picture, from the top, before the next text. */
    for (k = 0; k < sizeof(inked); k++) {
        unsigned char add = inked[k] & ~stale[k], b;
        for (b = add; b; b &= b - 1) text_stale++;
        stale[k] |= inked[k];
        inked[k] = 0;
    }
    stale_next = 0;
    while (text_stale) {
        frame();
        refresh(0);                             /* from VBlank on, too */
    }
}

/* Background commands ---------------------------------------------------------------------- */
static void finish_fade(void)
{
    while (fade_active) frame();
}

/* Load a picture (its colors black) and fade it in after `load` frames, as the source. */
static void picture(unsigned int index, unsigned char load, unsigned char speed, unsigned char arg)
{
    const unsigned char *record;
    unsigned int issued, elapsed;
    unsigned char k, any = 0;
    finish_fade();
    issued = vblank_count;
    black = 1;
    text_dark = 0;
    curtain_first = 0xFFFF;
    fade_colors(0);
    *(volatile unsigned char *)0xFFFE = SCENE_BANK + index / SCENE_PER_BANK;
    record = (const unsigned char *)0x4000 + (index % SCENE_PER_BANK) * SCENE_RECORD;
    memcpy(pic_cram, record, sizeof(pic_cram));
    memcpy(pic_levels, record + 64, sizeof(pic_levels));
    memcpy(pic_cells, record + 160, sizeof(pic_cells));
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
        vdp_control = 0xE0;
        vdp_control = 0x81;
        __asm__("ei");
    }
    elapsed = vblank_count - issued;
    start_fade(1, speed, arg & 0x7F, elapsed >= load ? 0 : load - elapsed);
    if (arg & 0x80) finish_fade();
}

/* Figures changed: another state of the same background (same colors). The cells that differ are
 * written from the next frame on; then `stay` frames pass (an animation's frame). */
static void show(unsigned int index, unsigned char stay)
{
    *(volatile unsigned char *)0xFFFE = SCENE_BANK + index / SCENE_PER_BANK;
    mark_changes((const unsigned int *)((const unsigned char *)0x4000 + (index % SCENE_PER_BANK) * SCENE_RECORD + 160));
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

/* $01: the picture in gray (its luma) until the next picture. */
static void gray(void)
{
    unsigned char s, *level = pic_levels;
    for (s = 0; s < 32; s++, level += 3) {
        unsigned char v, n;
        if ((s & 15) >= 13) continue;
        v = (unsigned char)(((unsigned int)level[0] * 77 + (unsigned int)level[1] * 150 + (unsigned int)level[2] * 29) >> 8);
        level[0] = level[1] = level[2] = v;
        n = nearest[v];
        pic_cram[s * 2] = n | (n << 4);
        pic_cram[s * 2 + 1] = n;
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

/* $00: the snow stops; after the curtains the source blanks the picture (the text stays). */
static void still(void)
{
    if (snow_kind) {
        snow_kind = 0;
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
    if (black) return;
    start_fade(0, speed, arg & 0x7F, SCENE_FADE_OUT_DELAY);
    if (arg & 0x80) finish_fade();
}

static void newline(void)
{
    line++;
    pen_x = X0;
    edge = 0;
}

static void draw(unsigned int index)
{
    unsigned char y = Y0 + line * PITCH, xb = pen_x >> 3;
    const unsigned char *record = glyph_record(index);
    /* The cells the glyph and its shadow (1 pixel right and down) reach. */
    unsigned char last = (pen_x + (record[0] & 0x3F)) >> 3;
    draw_src = record + 2;
    draw_dst = &ink[y][xb];
    draw_shift = pen_x & 7;
    draw_bytes = COLUMNS - xb > 3 ? 3 : COLUMNS - xb;
    draw_rows();
    mark(y >> 3, (y + 14) >> 3, xb, last);
}

static void put(unsigned int index)
{
    if (line >= LINES) {
        /* The text up to the next wait does not fit even a fresh screen: wait here, then clear. */
        overflow = 1;
        if (!measuring) {
            wait_button();
            clear_screen();
        }
    }
    if (!measuring) draw(index);
    pen_x += glyph_width(index) + 2;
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
    for (p = names[which]; *p != 0xFFFF; p++) {
        glyph(*p);
        if (typing) frame();
    }
}

/* Whether the text from here to the next wait or clear stays within the lines. */
static unsigned char fits(void)
{
    unsigned char saved_bank = text_bank, saved_x = pen_x, saved_line = line, saved_edge = edge, result;
    const unsigned char *saved_ptr = text_ptr;
    unsigned int saved_pending = pending;
    measuring = 1;
    overflow = 0;
    for (;;) {
        unsigned char op = next_byte();
        if (op & 0x80) {
            glyph(((op & 0x7F) << 8) | next_byte());
            continue;
        }
        if (op == OP_NAME) name(next_byte(), 0);
        else if (op == OP_LF) { flush(0); newline(); }
        else if (op == OP_SYNC) next_byte();
        else if (op == OP_PICTURE) text_ptr += 5;
        else if (op == OP_FADE_OUT) text_ptr += 2;
        else if (op == OP_SHOW) text_ptr += 3;
        else if (op == OP_DARKEN || op == OP_SNOW) text_ptr += 1;
        else if (op == OP_CURTAINS) text_ptr += 2;
        else if (op == OP_FLASH || op == OP_GRAY || op == OP_STILL) {}
        else if (op == OP_NEXT_BANK) { text_bank++; map_text(); text_ptr = (const unsigned char *)0x8000; }
        else {
            if (op == OP_PARA || op == OP_WAIT) flush(op == OP_WAIT);
            break;
        }
    }
    result = !overflow;
    text_bank = saved_bank;
    map_text();
    text_ptr = saved_ptr;
    pen_x = saved_x;
    line = saved_line;
    edge = saved_edge;
    pending = saved_pending;
    measuring = 0;
    overflow = 0;
    return result;
}

static void after_wait(void)
{
    if (!fits()) clear_screen();
}

void text_run(void)
{
    unsigned char k;
    /* Blank the window first (from the next VBlank): the last power-on frame is still on screen. */
    clear_screen();
    /* Black background colors, the text's colors in both palettes; sprite patterns from $2000. */
    fade_colors(0);
    __asm__("di");
    vdp_control = 0xFF;
    vdp_control = 0x86;
    __asm__("ei");
    frame();
    text_bank = TEXT_BANK;
    map_text();
    text_ptr = (const unsigned char *)0x8000;
    for (;;) {
        unsigned char op = next_byte();
        if (op & 0x80) {
            glyph(((op & 0x7F) << 8) | next_byte());
            frame();
            continue;
        }
        switch (op) {
        case OP_LF:
            flush(0);
            newline();
            break;
        case OP_PARA:
            flush(0);
            newline();
            wait_button();
            after_wait();
            break;
        case OP_WAIT:
            flush(1);
            wait_button();
            after_wait();
            break;
        case OP_CLEAR:
            flush(1);
            clear_screen();
            break;
        case OP_SYNC:
            for (k = next_byte(); k; k--) {
                unsigned char f;
                for (f = 0; f < 10; f++) frame();
            }
            break;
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
        case OP_CURTAINS: {
            unsigned int first = next_byte() << 8;
            first |= next_byte();
            curtain_first = first;
            curtain_left = curtain_right = curtain_step = 0;
            curtain_wait = curtain_script[0] + 1;
            show(first, 0);
            break;
        }
        case OP_SNOW:
            snow_start(next_byte());
            break;
        case OP_STILL:
            still();
            break;
        case OP_NEXT_BANK:
            text_bank++;
            map_text();
            text_ptr = (const unsigned char *)0x8000;
            break;
        default:
            text_done = 1;
            for (;;) frame();
        }
    }
}
