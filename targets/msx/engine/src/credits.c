/* MSX runtime: the staff roll as magnified sprites that scroll as the source's
 * (converter/msx/msx_credits.py; docs/msx.md). From the program's CREDITS on, the roll's scroll follows
 * the source's frames: CREDITS_DELAY, then a pixel every CREDITS_FRAMES_PER_PIXEL frames, more at the
 * source's slower pixels (credits.bin's table, copied to RAM). The row sent k-th has its top at
 * y CREDITS_OFFSET + 32 k - the scroll. The roll's sprites are the first of the sprite table (flakes.s's
 * _sprite_attributes, which the frame interrupt writes to VRAM), the snow's after them.
 *
 * The frame interrupt moves them (credits_vblank: the scroll's pixels since the last frame off every
 * sprite's y), so they go on moving while the main program loads a picture (2026-11-25: moved by the main
 * program, they stood 16-26 frames at every picture of the ending and then jumped 5-8 pixels). The main
 * program (credits_frame) brings a row in as it reaches the bottom (its patterns into a ring of CREDITS_RING
 * after the snow's) and drops one past the top, and then writes the table again with interrupts off.
 * The roll stops at CREDITS_STOP, where the source's does, and its last lines stay. Linked to RAM (msx_rom);
 * main.c calls credits_vblank only while roll_on. */
#include <string.h>
#include "layout.h"
#include "bank.h"
#include "credits.h"
#include "snow.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define PATTERNS_VRAM 0x7800UL       /* R#6, as the snow's */
#define COLOURS_VRAM 0x7400UL
#define INK 15                       /* the text's */
#define LINES 212
#define GLYPH_ROWS 24
#define NONE 0xFF
#define SPRITES 32
#define GONE_FROM 211                /* a sprite's y from here to GONE_TO: past the top (a shown one's y */
#define GONE_TO 231                  /* is -24 to 210); it stays at HIDDEN (216 would end the table) */
#define HIDDEN 217
#define ROW_SLOTS 16                 /* rows on the screen at once: 8 at most */

extern volatile unsigned int frames;
extern unsigned char sprite_attributes[], sprites_first;  /* flakes.s */

static volatile unsigned int pixel;     /* the scroll the table shows */
volatile unsigned char credits_rate = CREDITS_FRAMES_PER_PIXEL;
static volatile unsigned char moving;
static unsigned int start, due;
static unsigned char slow[CREDITS_SLOW_BYTES];
static const unsigned char *slow_next;
static unsigned int slow_at;            /* the next slow pixel */
static unsigned char rolling, next_row, first_row, ring_at;
static unsigned char base[ROW_SLOTS];   /* row k's first pattern in the ring at k % ROW_SLOTS (NONE: blank) */

/* Frames from the pixel before to pixel p, p after the last asked. */
static unsigned char frames_to(unsigned int p)
{
    unsigned char f;
    if (p != slow_at)
        return CREDITS_FRAMES_PER_PIXEL;
    f = slow_next[1];
    slow_next += 2;
    slow_at = slow_next[0] ? slow_at + slow_next[0] : 0xFFFF;
    return f;
}

void credits_vblank(void) __banked
{
    unsigned char d = 0, k, y, *a;
    if (!moving)
        return;
    while (frames - start >= due) {
        pixel++;
        d++;
        if (pixel >= CREDITS_STOP) {
            moving = 0;
            credits_rate = CREDITS_FRAMES_PER_PIXEL;
            break;
        }
        credits_rate = frames_to(pixel + 1);
        due += credits_rate;
    }
    if (!d)
        return;
    for (k = sprites_first, a = sprite_attributes; k; k--, a += 4) {
        y = *a;
        if (y >= GONE_FROM && y <= GONE_TO)
            continue;
        y -= d;
        if (y >= GONE_FROM && y <= GONE_TO)
            y = HIDDEN;
        *a = y;
    }
}

/* The line of row k (the data window on CREDITS_BANK). */
static const unsigned char *line_of(unsigned char k)
{
    unsigned char line = *(const unsigned char *)(DATA_WINDOW + k);
    return (const unsigned char *)(DATA_WINDOW + ((const unsigned int *)(DATA_WINDOW + CREDITS_LINES_AT))[line]);
}

/* Row k comes in: its patterns into the ring. */
static void row_in(unsigned char k)
{
    const unsigned char *line;
    unsigned char j;
    if (*(const unsigned char *)(DATA_WINDOW + k) == NONE) {
        base[k % ROW_SLOTS] = NONE;
        return;
    }
    line = line_of(k);
    base[k % ROW_SLOTS] = ring_at;
    for (j = 0; j < line[0]; j++) {
        vdp_write(PATTERNS_VRAM + 32U * (CREDITS_RING_FIRST + ring_at), line + 1 + line[0] + 32U * j, 32);
        if (++ring_at == CREDITS_RING)
            ring_at = 0;
    }
}

/* The sprites from `from` to `to` (either way) change hands: the roll's in the text's ink, the snow's in
   its colour. */
static void colours(unsigned char from, unsigned char to)
{
    unsigned char k, c[16];
    if (from > to) {
        k = from;
        from = to;
        to = k;
    }
    for (k = from; k < to; k++) {
        memset(c, k < sprites_first ? INK : SNOW_ENTRY, 16);
        vdp_write(COLOURS_VRAM + 16U * k, c, 16);
    }
}

/* The rows first_row to next_row as the table's first sprites, at the scroll now (interrupts off). */
static void place(void)
{
    const unsigned char *line;
    unsigned char k, j, e, n = 0, before, *a = sprite_attributes;
    unsigned char y;
    __asm__("di");
    for (k = first_row; k < next_row; k++) {
        e = base[k % ROW_SLOTS];
        if (e == NONE)
            continue;
        line = line_of(k);
        y = (unsigned char)(CREDITS_OFFSET + CREDITS_ROW_PIXELS * k - pixel - 1);  /* it shows from y + 1 */
        if (y >= GONE_FROM && y <= GONE_TO)
            y = HIDDEN;
        for (j = 0; j < line[0]; j++) {
            *a++ = y;
            *a++ = line[1 + j];
            *a++ = (CREDITS_RING_FIRST + e) << 2;
            *a++ = 0;
            if (++e == CREDITS_RING)
                e = 0;
            n++;
        }
    }
    before = sprites_first;
    sprites_first = n;
    __asm__("ei");
    if (n != before)
        colours(before, n);
}

void credits_start(void) __banked
{
    unsigned int before = data_bank_now;
    data_bank(CREDITS_BANK);
    memcpy(slow, (const unsigned char *)(DATA_WINDOW + CREDITS_SLOW_AT), CREDITS_SLOW_BYTES);
    data_bank(before);
    slow_next = slow;
    slow_at = slow[0] ? slow[0] : 0xFFFF;
    next_row = first_row = ring_at = 0;
    rolling = 1;
    __asm__("di");
    start = frames;
    pixel = 0;
    due = CREDITS_DELAY + frames_to(1);
    credits_rate = CREDITS_FRAMES_PER_PIXEL;
    sprites_first = 0;                  /* none yet: the table ends there unless the snow is on */
    roll_on = 1;
    moving = 1;
    __asm__("ei");
    vdp_reg(1, 0x63);                   /* display, frame interrupt, 16x16 sprites magnified */
    vdp_reg(8, 0x08);                   /* sprites on */
}

void credits_frame(void) __banked
{
    unsigned int before, p;
    unsigned char changed = 0;
    if (!rolling)
        return;
    __asm__("di");
    p = pixel;
    __asm__("ei");
    if (next_row < CREDITS_ROWS && (int)(CREDITS_OFFSET + CREDITS_ROW_PIXELS * next_row - p) < LINES)
        changed = 1;
    if (first_row < next_row && CREDITS_OFFSET + CREDITS_ROW_PIXELS * first_row + GLYPH_ROWS <= p)
        changed = 1;
    if (!changed)
        return;
    before = data_bank_now;
    data_bank(CREDITS_BANK);
    while (next_row < CREDITS_ROWS && (int)(CREDITS_OFFSET + CREDITS_ROW_PIXELS * next_row - p) < LINES)
        row_in(next_row++);
    while (first_row < next_row && CREDITS_OFFSET + CREDITS_ROW_PIXELS * first_row + GLYPH_ROWS <= p)
        first_row++;
    place();
    data_bank(before);
}
