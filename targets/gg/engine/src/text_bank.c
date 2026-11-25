/* Game Gear runtime: parts of text.c that run from bank 1, as slot 0 is nearly full (2026-11-25): the
 * staff roll's pages, the fades' colors and the palette morph. The caller maps bank 1 into slot 1; they map
 * nothing there themselves (credits_frame reads its pages through slot 2). */
#include "layout.h"
#include "text_shared.h"

/* converter/gg/gg_credits.py: page by page over the ending pictures. A page shows from its frame after
 * the roll's start (CREDITS_TABLE: frame, bank from CREDITS_BANK, address in slot 2, cells); its cells
 * (2 bytes: the cell, bit 15 when ink or shadow is in it; 8 ink bytes) replace the ink, CREDITS_STEP a
 * frame, and are written again from the picture as stale cells. The last page stays. */
#define CREDITS_STEP 40
static const unsigned int credits_table[CREDITS_PAGES][4] = CREDITS_TABLE;
static unsigned int credits_left;              /* cells of that page still to put in the ink */
static const unsigned char *credits_ptr;
/* $103F below the story's step: a 5-bit level's level at each step used (gg_text.morph_maps). */
static const unsigned char morph_maps[TEXT_MORPH_COUNT][32] = TEXT_MORPH_MAPS;

/* CRAM with the background colors lowered by `loss` (1/1024 levels, gg_boot.fade_color); the text's
 * slots keep their colors. */
void fade_colors_banked(unsigned int loss)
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

void credits_frame(void)
{
    unsigned char bank, k, y, r, c;
    unsigned int cell;
    unsigned char *p;
    if (credits_next == 0xFF) return;
    if (!credits_left) {
        if (credits_next == CREDITS_PAGES || (unsigned int)(vblank_count - credits_begin) < credits_table[credits_next][0])
            return;
        credits_left = credits_table[credits_next][3];
        credits_ptr = (const unsigned char *)credits_table[credits_next][2];
        stale_next = 0;                         /* written from the top */
    }
    bank = *(volatile unsigned char *)0xFFFF;
    *(volatile unsigned char *)0xFFFF = CREDITS_BANK + credits_table[credits_next][1];
    for (k = 0; k < CREDITS_STEP && credits_left; k++, credits_left--, credits_ptr += 10) {
        cell = credits_ptr[0] | ((credits_ptr[1] & 0x7F) << 8);
        if (credits_ptr[1] & 0x80) inked[cell >> 3] |= bit_of[cell & 7];
        else inked[cell >> 3] &= ~bit_of[cell & 7];
        r = row_of[cell];
        c = cell - (r << 4) - (r << 2);
        p = &ink[r << 3][c];
        for (y = 0; y < 8; y++, p += COLUMNS) *p = credits_ptr[2 + y];
        if (!IS_SET(stale, cell)) {
            stale[cell >> 3] |= bit_of[cell & 7];
            text_stale++;
        }
    }
    *(volatile unsigned char *)0xFFFF = bank;
    if (!credits_left) credits_page = credits_next++;
}

void morph_colors(unsigned char morph)
{
    const unsigned char *map = morph_maps[(morph & 0x7F) - 1];
    unsigned char s, *level = pic_levels;
    for (s = 0; s < 32; s++, level += 3) {
        if ((s & 15) >= 13 || ((morph & 0x80) && s == SCENE_SNOW_SLOT)) continue;
        level[0] = map[level[0]];
        level[1] = map[level[1]];
        level[2] = map[level[2]];
        pic_cram[s * 2] = nearest[level[0]] | (nearest[level[1]] << 4);
        pic_cram[s * 2 + 1] = nearest[level[2]];
    }
}
