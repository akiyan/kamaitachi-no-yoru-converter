/* $06, the picture stretched down (gg_scene's stretch_rows / stretch_lines, docs/gg.md), in bank 1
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
unsigned char stretch_table = 0xFF;             /* the table written last (0xFF: none; verification) */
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

void stretch_run(unsigned char index)
{
    unsigned char saved = *(volatile unsigned char *)0xFFFF, y;
    unsigned int begun;
    clear_stale();                              /* the page cleared before: the picture's own cells */
    for (y = 0; y < 144; y++) shown[y] = y;
    st_bank = STRETCH_BANK + index;
    begun = vblank_count;
    for (;;) {
        unsigned int elapsed = vblank_count - begun;
        unsigned char due;
        if (elapsed < SCENE_STRETCH_LEAD) continue;
        if (elapsed >= SCENE_STRETCH_LEAD + SCENE_STRETCH_TABLES) break;
        due = elapsed - SCENE_STRETCH_LEAD;
        if (due == stretch_table) continue;
        stretch_writing = 1;
        table(due);
        stretch_table = due;
        stretch_writing = 0;
    }
    while (vblank_count - begun < SCENE_STRETCH_END) {}
    for (y = 0; y < 45; y++) stale[y] = 0xFF;   /* the picture's tiles again, behind the black */
    text_stale = 360;
    stretch_table = 0xFF;
    *(volatile unsigned char *)0xFFFF = saved;
}
