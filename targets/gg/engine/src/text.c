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
 * Every window cell has its own VRAM tile. Glyphs are drawn into a 1-bit RAM
 * bitmap; changed cells are composed with the shadow and uploaded in VBlank.
 * A page clear points the window's name table at the blank tile 0.
 */
#include "layout.h"
#include "text.h"

__sfr __at 0xBF vdp_control;
__sfr __at 0xBE vdp_data;
__sfr __at 0xDC pad_port;
__sfr __at 0x00 start_port;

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

enum { OP_END, OP_LF, OP_PARA, OP_WAIT, OP_CLEAR, OP_SYNC, OP_NAME, OP_NEXT_BANK };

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

/* Frames and input ------------------------------------------------------------------ */
static void compose(unsigned int cell, unsigned char *out)
{
    unsigned char r = cell / COLUMNS, c = cell % COLUMNS, j;
    for (j = 0; j < 8; j++) {
        unsigned char y = r * 8 + j;
        unsigned char i = ink[y][c];
        unsigned char left = c ? ink[y][c - 1] : 0;
        unsigned char up = y ? ink[y - 1][c] : 0;
        unsigned char upleft = (y && c) ? ink[y - 1][c - 1] : 0;
        unsigned char shadow = (unsigned char)((i >> 1) | (left << 7) | up | (up >> 1) | (upleft << 7)) & ~i;
        unsigned char both = i | shadow;
        *out++ = i;                             /* ink: color 15, shadow: color 14 */
        *out++ = both;
        *out++ = both;
        *out++ = both;
    }
}

static void frame(void);

static void mark(unsigned char r0, unsigned char r1, unsigned char c0, unsigned char c1)
{
    unsigned char r, c, k;
    for (r = r0; r <= r1 && r < ROWS; r++)
        for (c = c0; c <= c1 && c < COLUMNS; c++) {
            unsigned int cell = r * COLUMNS + c;
            for (k = 0; k < dirty_count && dirty[k] != cell; k++) {}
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
    unsigned char k, j;
    for (k = 0; k < queued; k++) {
        unsigned int cell = queue_cell[k];
        unsigned int slot = FIRST_SLOT + cell;
        unsigned int address = slot << 5;
        const unsigned char *p = queue_tile[k];
        vdp_control = address & 0xFF;
        vdp_control = 0x40 | (address >> 8);
        for (j = 0; j < 32; j++) vdp_data = *p++;
        address = 0x3800 + (((WINDOW_ROW + cell / COLUMNS) << 5) + WINDOW_COLUMN + cell % COLUMNS) * 2;
        vdp_control = address & 0xFF;
        vdp_control = 0x40 | (address >> 8);
        vdp_data = slot & 0xFF;
        vdp_data = slot >> 8;
    }
    queued = 0;
    while (clear_rows) {
        unsigned char row = ROWS - clear_rows;
        unsigned int address = 0x3800 + (((WINDOW_ROW + row) << 5) + WINDOW_COLUMN) * 2;
        vdp_control = address & 0xFF;
        vdp_control = 0x40 | (address >> 8);
        for (j = 0; j < 2 * COLUMNS; j++) vdp_data = 0;
        clear_rows--;
        if (clear_rows == ROWS / 2) break;      /* half the rows per frame */
    }
}

static void frame(void)
{
    unsigned char now;
    queue_dirty();
    wait_vblank();
    __asm__("di");
    upload();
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
    unsigned char *p = &ink[0][0];
    unsigned int n;
    for (n = 0; n < sizeof(ink); n++) *p++ = 0;
    pen_x = X0;
    line = 0;
    edge = 0;
    pending = 0;
    dirty_count = 0;
    queued = 0;
    clear_rows = ROWS;
    frame();
    frame();
}

static void newline(void)
{
    line++;
    pen_x = X0;
    edge = 0;
}

static void draw(unsigned int index)
{
    const unsigned char *g = glyph_record(index) + 2;
    unsigned char y = Y0 + line * PITCH, xb = pen_x >> 3, sh = pen_x & 7, k;
    for (k = 0; k < 14; k++, g += 2) {
        unsigned int row = (g[0] << 8) | g[1];
        unsigned char *p = &ink[y + k][xb];
        if (!row) continue;
        p[0] |= row >> (8 + sh);
        if (xb + 1 < COLUMNS) p[1] |= (unsigned char)(row >> sh);
        if (xb + 2 < COLUMNS) p[2] |= (unsigned char)(row << (8 - sh));
    }
    mark(y >> 3, (y + 14) >> 3, xb, xb + 2);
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
    /* Palette 0: black background, black shadow (14), white text (15). */
    __asm__("di");
    vdp_control = 0x00;
    vdp_control = 0xC0;
    for (k = 0; k < 64; k++) vdp_data = k == 30 ? 0xFF : k == 31 ? 0x0F : 0x00;
    __asm__("ei");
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
