/* Game Gear runtime: parts of text.c that run from bank 1, as slot 0 is nearly full (2026-11-25): the
 * staff roll's pages, the text dissolve, the fades' colors and the palette morph. The caller maps bank 1
 * into slot 1; they map nothing there themselves (credits_frame reads its pages through slot 2). */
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

/* $51: SHOW has already marked the cells of the dissolving end glyph. Take the same dots from the
 * ink (gg_scene.dissolve_masks), then have refresh() rewrite the ink and shadow over the picture. */
static const unsigned char dissolve_masks[DISSOLVE_STEPS][8] = DISSOLVE_MASKS;
static unsigned int dissolve_until;

unsigned int dissolve_step(unsigned char step)
{
    const unsigned char *rows = dissolve_masks[step];
    unsigned char y, k;
    if (!step) dissolve_until = vblank_count;
    dissolve_until += DISSOLVE_STAY;            /* include the cost of each rewrite in its time */
    for (y = 0; y < HEIGHT; y++) {
        unsigned char mask = rows[y & 7], *p = ink[y];
        if (mask != 255) for (k = COLUMNS; k; k--) *p++ &= mask;
    }
    for (k = 0; k < sizeof(inked); k++) {
        unsigned char b = inked[k] & ~stale[k];
        for (; b; b &= b - 1) text_stale++;
        stale[k] |= inked[k];
        if (step == DISSOLVE_STEPS - 1) inked[k] = 0;
    }
    stale_next = 0;
    return dissolve_until;
}

/* $1D: the ground stays in slot 0. Each of slots 1-12 follows the entire source ramp,
 * starting at its own offset. Keep the full levels for a later fade from this phase. */
static const unsigned char noise_colors[NOISE_RAMP + 1][3] = NOISE_COLORS;
static const unsigned char noise_offsets[NOISE_SLOTS] = NOISE_OFFSETS;
static unsigned int noise_next;
static unsigned char noise_phase;

void noise_frame(unsigned char step)
{
    unsigned int now = vblank_count;
    unsigned char k, at, brightness, scaled[32], quotient = 0, rest = 0;
    const unsigned char *map = nearest;
    if (!step) {
        noise_next = now + 5;
        noise_phase = 0;
    } else if (step >= NOISE_BRIGHTEN && (int)(now - noise_next) < 0) return;
    while ((int)(now - noise_next) >= 0) {
        noise_next += 8;
        if (++noise_phase == NOISE_RAMP) noise_phase = 0;
    }
    if (step < NOISE_BRIGHTEN - 1) {
        brightness = (step + 2) / 3;
        for (k = 0; k < 32; k++) {
            scaled[k] = nearest[quotient];
            rest += brightness;
            if (rest >= 15) { rest -= 15; quotient++; }
        }
        map = scaled;
    }
    /* Only the first palette's picture entries change; the black and text are already set. */
    for (k = 0; k <= NOISE_SLOTS; k++) {
        const unsigned char *rgb;
        at = 0;
        if (k) {
            at = noise_phase + noise_offsets[k - 1];
            if (at >= NOISE_RAMP) at -= NOISE_RAMP;
            at++;
        }
        rgb = noise_colors[at];
        pic_levels[3*k] = rgb[0];
        pic_levels[3*k+1] = rgb[1];
        pic_levels[3*k+2] = rgb[2];
        pic_cram[2*k] = cram_buffer[2*k] = map[rgb[0]] | (map[rgb[1]] << 4);
        pic_cram[2*k+1] = cram_buffer[2*k+1] = map[rgb[2]];
    }
    cram_due = 1;
}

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
