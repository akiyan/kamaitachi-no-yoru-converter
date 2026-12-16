/* MSX runtime, the third code bank (msx_rom.BANK2_C_SOURCES): the blades ($1E closes, $14 opens) and the round
 * iris ($0C, $0D), drawn by the tables of msx_blades. Code here calls only RAM (vdp.c, far.s, the variables) and
 * its own bank, and no SDCC library routine (no multiplication or division).
 *
 * SCREEN5 is a bitmap: no cells. A table is steps in the order of their frames, each the rectangles of
 * BLADE_BAND lines by whole bytes that go then. The finished screen is made once on the back page when the
 * effect starts (black, or the picture already loaded there, with page 2's text over it; a closing holds the
 * text, and text written during an opening goes there too: scene.c, scene_text_both), and each rectangle is one
 * byte copy from there to the shown page (HMMM): a fill and a pixel copy of the text for each take about twice
 * the source's frames. Steps that fall behind are drawn together, so the effect keeps the source's frames.
 * After an opening scene.c puts the picture back into the back page (back_dirty); after a closing nothing shows
 * the back page until the next picture is loaded over it (scene_clear and the figures keep the closed page). */
#include "layout.h"
#include "bank.h"
#include "blades.h"
#include "scene.h"
#include "text.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define TEXT_PAGE_Y 512
#define PICTURE_Y 256

static const unsigned char blade_frames[3] = {BLADE_FRAMES, IRIS_FRAMES, IRIS_FRAMES};
static const unsigned int blade_tables[3] = BLADE_TABLES;
static const unsigned char *blade_at;       /* the next step, in the window */
static unsigned char blade_last;            /* the table's frames */
static unsigned char blade_done;            /* its end reached */

extern unsigned char text_right[];          /* text.c: per row the byte after its text (0: none) */

/* Page 2's text over the back page's rows from..to, row runs of the same right edge as wide as their text only. */
static void text_over_back(unsigned char from, unsigned char to)
{
    unsigned char y = from < text_top ? text_top : from;
    if (to > text_bottom)
        to = text_bottom;
    while (y < to) {
        unsigned char start = y, right = text_right[y++];
        while (y < to && text_right[y] == right)
            y++;
        if (right)
            vdp_lmmm_op(0, TEXT_PAGE_Y + start, 0, BACK_Y + start, (unsigned int)right << 1, y - start, VDP_TIMP);
    }
}

/* The table to draw (0 the blades', 1 the iris's closing, 2 its opening) and the finished screen on the back
   page: black to close, the picture loaded there to open, with the text over it. */
void blade_use(unsigned char table, unsigned char open) __banked
{
    blade_at = (const unsigned char *)(DATA_WINDOW + blade_tables[table]);
    blade_last = blade_frames[table];
    blade_done = 0;
    if (!open)
        vdp_hmmv(0, BACK_Y, 256, VDP_LINES, 0xEE);
    text_over_back(0, VDP_LINES);
    vdp_wait();
}

/* The figures changed rows from..to of page 1 while the blades open: the same rows of the back page from it, with
   the text over them, for the rectangles still to come. */
void blade_rows(unsigned char from, unsigned char to) __banked
{
    if (from >= to)
        return;
    vdp_hmmm(0, PICTURE_Y + from, 0, BACK_Y + from, 256, to - from);
    text_over_back(from, to);
    vdp_wait();
}

/* The steps due by `frame`: their rectangles copied from the back page. 1 once the table has ended. */
unsigned char blade_steps(unsigned int frame) __banked
{
    unsigned int before = data_bank_now;
    if (frame > blade_last)
        frame = blade_last;
    data_bank(BLADES_BANK);
    while (!blade_done) {
        const unsigned char *p = blade_at;
        unsigned char n;
        if (p[0] == 0xFF) {
            blade_done = 1;
            break;
        }
        if (p[0] > frame)
            break;
        n = p[1];
        for (p += 2; n; n--, p += 3) {
            unsigned int y = (unsigned int)p[0] << BLADE_BAND_SHIFT, x = (unsigned int)p[1] << 1;
            unsigned char rows = y + BLADE_BAND > VDP_LINES ? (unsigned char)(VDP_LINES - y) : BLADE_BAND;
            vdp_hmmm(x, BACK_Y + y, x, SHOWN_Y + y, (unsigned int)p[2] << 1, rows);
        }
        blade_at = p;
    }
    vdp_wait();
    data_bank(before);
    return blade_done;
}
