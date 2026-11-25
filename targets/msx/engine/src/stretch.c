/* MSX runtime: the picture stretched down ($103A $06) or closed from the bottom in blinds ($07), then black
 * (docs/msx.md). In the second code bank (msx_rom.BANK1_C_SOURCES): no library routine here.
 *
 * $06 (the source's $03:A5E2 and its line table $03:A667, as gg_scene.stretch_rows): from the 6th frame the
 * boundary falls from source line 223 to -63, 2 lines a frame; above it the picture's own lines, below it
 * runs of 1, 2, 3... lines of the picture's lines from it (a negative boundary -n: n(n + 1) / 2 black lines
 * first, then runs of n, n + 1... from line 0). At frame 151 the screen is black.
 * $07 (the source's $03:A6E4, its table $03:A75D, as gg_scene.shutter_rows): for s from 223 down to -128, a
 * frame each from the 6th, the lines above s as they are and below it black, but line s + 1 + k(k + 1)/2
 * shows row s + 1 + k (k = 1, 2...): the rows fall apart downwards. Then the screen is black.
 * The lines whose picture line changed are written from the picture's record into the shown page (clear of
 * text then), as the frame count allows. The source's lines are the MSX's + CROP_TOP. */
#include "layout.h"
#include "bank.h"
#include "scene.h"
#include "text.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define BANK_BYTES 0x4000U
#define LEAD 5                      /* the first table on the source's 6th frame */
#define STRETCH_FRAMES 151
#define STRETCH_FIRST 223
#define STRETCH_LAST (-63)
#define SHUTTER_FIRST 223
#define SHUTTER_LAST (-128)
#define SHUTTER_FRAMES (LEAD + (SHUTTER_FIRST - SHUTTER_LAST + 1) + 1)
#define SOURCE_LINES 224
#define BLACK 0xFF

extern volatile unsigned int frames;

static unsigned char shown[VDP_LINES], want[VDP_LINES], black[128];

/* A source row as the picture line a display line shows (BLACK outside the source's screen; the rows the MSX
   does not show as its first or last line). */
static unsigned char line_of(int row)
{
    if (row < 0 || row >= SOURCE_LINES)
        return BLACK;
    if (row < CROP_TOP)
        return 0;
    if (row >= CROP_TOP + VDP_LINES)
        return VDP_LINES - 1;
    return (unsigned char)(row - CROP_TOP);
}

/* $06: the picture line every display line shows for boundary b. */
static void stretch_lines(int b)
{
    int row, run, left, line, k;
    unsigned char y;
    if (b >= 0) {
        line = b;
        row = b;
        run = 1;
    } else {
        run = -b;
        line = 0;
        if (run != 1)
            for (k = 1; k <= run; k++)      /* run (run + 1) / 2 */
                line += k;
        row = 0;
    }
    left = run;
    for (y = 0; y < VDP_LINES; y++) {
        int source = y + CROP_TOP, at;
        if (b >= 0 && source < b)
            at = source;
        else if (source < line)
            at = -1;
        else {
            while (line < source) {         /* the runs up to this line */
                line++;
                if (!--left) {
                    row++;
                    left = ++run;
                }
            }
            at = row;
        }
        want[y] = line_of(at);
    }
}

/* $07: the picture line every display line shows for s (the source's 16-bit sums: its ADC takes the carry
   of the CMP before it while the line is negative). */
static void shutter_lines(int s)
{
    unsigned int line = (unsigned int)s, row = (unsigned int)s, k = 0;
    unsigned char y, carry = 1;
    for (y = 0; y < VDP_LINES; y++)
        want[y] = (int)(y + CROP_TOP) < s ? y : BLACK;
    for (;;) {
        k++;
        line += k + carry;
        row++;
        if (!(row & 0x8000) && line < SOURCE_LINES && line >= CROP_TOP && line < CROP_TOP + VDP_LINES)
            want[line - CROP_TOP] = line_of((int)(row + 1));
        carry = line >= 0xE0;
        if (!((line - 0xE0) & 0x8000))
            break;
    }
}

static unsigned int now(void)
{
    unsigned int n;
    __asm__("di");
    n = frames;
    __asm__("ei");
    return n;
}

/* Run the effect on the shown picture (record `record`) to its last frame; shutter: $07, else $06. */
void stretch_run(unsigned char record, unsigned char shutter) __banked
{
    unsigned int start, total = shutter ? SHUTTER_FRAMES : STRETCH_FRAMES;
    unsigned char y;
    for (y = 0; y < VDP_LINES; y++)
        shown[y] = y;
    for (y = 0; y < 128; y++)
        black[y] = 0xEE;                    /* entry 14: black that does not fade */
    start = now();
    for (;;) {
        unsigned int elapsed = now() - start;
        int b;
        if (elapsed >= total)
            break;
        if (elapsed < LEAD) {
            text_frame_far();
            continue;
        }
        if (shutter) {
            b = SHUTTER_FIRST - (int)(elapsed - LEAD);
            shutter_lines(b < SHUTTER_LAST ? SHUTTER_LAST : b);
        } else {
            b = STRETCH_FIRST - 2 * (int)(elapsed - LEAD);
            stretch_lines(b < STRETCH_LAST ? STRETCH_LAST : b);
        }
        for (y = 0; y < VDP_LINES; y++)
            if (want[y] != shown[y]) {
                unsigned char row = want[y];
                unsigned long line = (shown_page ? 0x18000UL : 0UL) + ((unsigned int)y << 7);
                shown[y] = row;
                if (row == BLACK)
                    vdp_fast_write(line, black, 128);
                else {
                    unsigned int at = (unsigned int)row << 7;
                    data_bank(PICTURES_BANK + 2 * record + (at >= BANK_BYTES));
                    vdp_fast_write(line, (const unsigned char *)(DATA_WINDOW + (at & (BANK_BYTES - 1))), 128);
                }
            }
        text_frame_far();
    }
}
