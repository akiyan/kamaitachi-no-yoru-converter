/* $06, the picture stretched down (gg_scene's stretch_rows / stretch_lines, docs/gg.md), and $07, closed
 * from the bottom in venetian blinds (gg_scene.shutter_rows), in bank 1
 * (gg_rom BANKED_SOURCES): text.c maps it into slot 1 to call it.
 *
 * The source scrolls every display line to another row of the picture. The Game Gear's vertical
 * scroll holds for a whole frame, so here the window's tiles change instead: every display line whose
 * picture line differs from the one it shows has its 20 cells' tile rows written again from the
 * picture.s lines in ROM (stretch_line.s, through slot 2). The tables go by with the frames as the source's
 * (from SCENE_STRETCH_LEAD on, one a frame); the runtime writes the one due whenever it finished the
 * one before. Then the picture's own tiles are marked to be written again (behind the black screen). */
#include "layout.h"

extern volatile unsigned int vblank_count;
extern unsigned char stale[45];
extern unsigned int text_stale;
void clear_stale(void);                         /* draw.s */
void stretch_line(void);                        /* stretch_line.s */
extern unsigned char st_y, st_p, st_bank;

static const unsigned char source_of[144] = SCENE_STRETCH_SOURCE;
static const unsigned char display_of[225] = SCENE_STRETCH_DISPLAY;
static unsigned char shown[144];                /* the picture line every display line shows */
static unsigned char want[144];                 /* the shutter's: the line every display line is to show */
unsigned int stretch_table = 0xFFFF;            /* the table written last (0xFFFF: none; verification) */
unsigned char stretch_writing;                  /* a table is being written (verification) */

/* The display lines of table k: lines above the boundary as they are; below it runs of 1, 2, ... lines
 * of the rows from it; a negative boundary -n: n(n + 1)/2 black lines (none for -1), then runs of n,
 * n + 1, ... lines of the rows from 0. */
static void table(unsigned char k)
{
    int boundary = SCENE_STRETCH_FIRST - SCENE_STRETCH_STEP * (int)k;
    unsigned int first, start;                  /* the first source line of the runs, of this run */
    unsigned char y, row, run;
    if (boundary >= 0) {
        first = boundary;
        row = boundary;
        run = 1;
    } else {
        run = -boundary;
        first = run == 1 ? 0 : (unsigned int)run * (run + 1) / 2;
        if (first > 224) first = 224;
        row = 0;
    }
    start = first;
    for (y = 0; y < 144; y++) {
        unsigned int s = source_of[y];
        unsigned char line;
        if (s < first) {
            line = boundary >= 0 ? display_of[s] : 0xFF;
        } else {
            while (s >= start + run) {
                start += run;
                row++;
                run++;
            }
            line = display_of[row];
        }
        if (line != shown[y]) {
            st_y = y;
            st_p = line;
            stretch_line();
            shown[y] = line;
        }
    }
}

/* The shutter's table k (s = SCENE_SHUTTER_FIRST - k): the lines above s as they are, below it black but
 * line s + 1 + k(k + 1)/2, which shows row s + 1 + k, with the source's 16-bit sums (gg_scene.shutter_rows). */
static void shutter(unsigned int k)
{
    int s = SCENE_SHUTTER_FIRST - (int)k;
    unsigned int carry = 1, step = 0, line = (unsigned int)s, row = (unsigned int)s;
    unsigned char y;
    for (y = 0; y < 144; y++) want[y] = (int)source_of[y] < s ? display_of[source_of[y]] : 0xFF;
    for (;;) {
        step++;
        line += step + carry;
        row++;
        if (!(row & 0x8000) && line < 224) {
            y = display_of[line];
            if (source_of[y] == line) want[y] = row + 1 < 224 ? display_of[row + 1] : 0xFF;
        }
        carry = line >= 0xE0;
        if (!((line - 0xE0) & 0x8000)) break;
    }
    for (y = 0; y < 144; y++) {
        if (want[y] != shown[y]) {
            st_y = y;
            st_p = want[y];
            stretch_line();
            shown[y] = want[y];
        }
    }
}

/* arg: the picture's index in the stretch stream, | 0x80 for the shutter. */
void stretch_run(unsigned char arg)
{
    unsigned char saved = *(volatile unsigned char *)0xFFFF, y, blinds = arg & 0x80;
    unsigned int begun, tables = blinds ? SCENE_SHUTTER_TABLES : SCENE_STRETCH_TABLES;
    clear_stale();                              /* the page cleared before: the picture's own cells */
    for (y = 0; y < 144; y++) shown[y] = y;
    st_bank = STRETCH_BANK + 2 * (arg & 0x7F);  /* (its lines for cells of palette 0; palette 1's the next) */
    begun = vblank_count;
    for (;;) {
        unsigned int elapsed = vblank_count - begun, due;
        if (elapsed < SCENE_STRETCH_LEAD) continue;
        if (elapsed >= SCENE_STRETCH_LEAD + tables) break;
        due = elapsed - SCENE_STRETCH_LEAD;
        if (due == stretch_table) continue;
        stretch_writing = 1;
        if (blinds) shutter(due);
        else table(due);
        stretch_table = due;
        stretch_writing = 0;
    }
    while (vblank_count - begun < (blinds ? SCENE_SHUTTER_END : SCENE_STRETCH_END)) {}
    for (y = 0; y < 45; y++) stale[y] = 0xFF;   /* the picture's tiles again, behind the black */
    text_stale = 360;
    stretch_table = 0xFFFF;
    *(volatile unsigned char *)0xFFFF = saved;
}
