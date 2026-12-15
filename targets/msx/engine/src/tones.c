/* MSX runtime, the second code bank (msx_rom.BANK1_C_SOURCES): the picture's colours that the source turns
 * by a table, kept out of bank 0 (it had no room left, 2026-12-13). Code here calls only RAM and its own
 * bank, and no SDCC library routine (no multiplication or division): sums, shifts and compares.
 *
 * $01 (tones_sepia): each colour's entry (5R + 10G + 2B) >> 3, halved, in the source's tone table ($5F:E9DC;
 * converter/common/luma_tone.py), as its $03:C2F6 does: an old photograph's warm browns, not a grey.
 *
 * $1D (converter/msx/msx_noise.py): the source's texture in its colour numbers. From NOISE_DELAY frames
 * after the input the screen brightens over NOISE_BRIGHTEN frames (brightness 1 + (f - 1) / 3 of 15, as the
 * source's and the Mega Drive's noiseTick), and every 8 frames from the 5th the ramp moves one place on
 * through the trail entries (entry NOISE_FIRST + k shows ramp colour (phase + NOISE_OFFSETS[k]) % NOISE_RAMP).
 * The colours go into the picture's levels, so a fade or a darkening goes on turning them. */
#include "layout.h"
#include "scene.h"
#include "tones.h"
#include "vdp.h"

#define LEVELS 13

static const unsigned char sepia_tones[32][3] = SEPIA_TONES;

void tones_sepia(unsigned char *levels) __banked
{
    unsigned char k;
    for (k = 0; k < LEVELS * 3; k += 3) {
        unsigned int r = levels[k], g = levels[k + 1], b = levels[k + 2];
        unsigned char e = (unsigned char)(((r << 2) + r + (g << 3) + (g << 1) + (b << 1)) >> 4);
        const unsigned char *tone = sepia_tones[e > 31 ? 31 : e];    /* entry 32 (near white only) as 31 */
        levels[k] = tone[0];
        levels[k + 1] = tone[1];
        levels[k + 2] = tone[2];
    }
}

static const unsigned char five_to_three[32] = FIVE_TO_THREE;
extern volatile unsigned int frames;

static unsigned int now(void)
{
    unsigned int n;
    __asm__("di");
    n = frames;
    __asm__("ei");
    return n;
}

/* $16: to the source's $739C in quarters and back in three eighths. It flashes an
   unoccupied room; the text palette stays. Use eighths and shifts, not a library call. */
void tones_white(const unsigned char *levels) __banked
{
    static const unsigned char amounts[] = {2, 4, 6, 8, 5, 2, 0};
    unsigned char out[LEVELS * 3], k, i;
    for (i = 0; i < sizeof amounts; i++) {
        unsigned char mix[32], m = amounts[i], v = (m << 5) - (m << 2);
        for (k = 0; k < 32; k++) {
            mix[k] = five_to_three[v >> 3];
            v += 8 - m;
        }
        for (k = 0; k < sizeof out; k++)
            out[k] = mix[levels[k]];
        __asm__("halt");
        vdp_palette(out, LEVELS);
    }
}

#define TEXT_Y 512

/* $3A: the source shows a single red for both the picture and figure. */
static void red(unsigned char level)
{
    unsigned char color = five_to_three[level] << 4;
    vdp_palette_entry(11, color, 0);
    vdp_palette_entry(12, color, 0);
}

/* Copy every four lines so the edges advance one dot on the left and one or
   two on the right (the source: y/4 and y/3). Then scene_show flips to full red. */
static void wipe(void)
{
    unsigned int at;
    unsigned char step, y, third;
    int x = 160, end = 160;
    /* Black palette entries still cover the old picture indices. Leave only
       the text on black before reusing two of those entries for the slit. */
    vdp_hmmm(0, TEXT_Y, 0, SHOWN_Y, 256, VDP_LINES);
    vdp_wait();
    at = now();
    red(24);
    for (step = 0; step < 3; step++) {
        int left = (x -= 6) - 2, right = (end += 4) - 2;   /* source begins six lines above SCREEN5 */
        third = 2;
        for (y = 0; y < VDP_LINES; y += 4, left--, right--) {
            if (right > left)
                vdp_lmmm_op(left, BACK_Y + y, left, SHOWN_Y + y, right - left, 4, 0);
            if (++third == 3) {
                third = 0;
                right--;
            }
        }
    }
    vdp_wait();
    while ((unsigned int)(now() - at) < 29)    /* flip takes one more frame */
        __asm__("halt");
}

void tones_red_fade(void) __banked
{
    unsigned char step;
    for (step = 14; step; step--)
        __asm__("halt");
    for (step = 24; step; step--) {
        __asm__("halt");
        red(step - 1);
    }
}

#define MASK_Y (TEXT_Y + 216)  /* 32 scratch rows beyond the displayed part of the text page */
#define VDP_AND 1
static const unsigned char dissolve_rows[] = DISSOLVE_ROWS;
static unsigned char dissolve_step;
extern unsigned char text_right[];

/* $50/$51: each SHOW erases another eighth of the ink AND shadow, on the text page
   itself. Expand an 8x8 mask with HMMM and AND it into the text with LMMM. The normal
   page composition then puts this over the new picture ($51: the end mark changes too). */
static void dissolve(unsigned char top, unsigned char bottom)
{
    const unsigned char *src = dissolve_rows + ((unsigned int)dissolve_step << 5);
    unsigned int size;
    unsigned char y;
    dissolve_step = (dissolve_step + 1) & 7;
    if (top >= bottom)
        return;
    for (y = 0; y < 8; y++, src += 4)
        vdp_write((unsigned long)(MASK_Y + y) << 7, src, 4);
    for (size = 8; size < 256; size <<= 1)
        vdp_hmmm(0, MASK_Y, size, MASK_Y, size, 8);
    vdp_hmmm(0, MASK_Y, 0, MASK_Y + 8, 256, 8);
    vdp_hmmm(0, MASK_Y, 0, MASK_Y + 16, 256, 16);
    /* Two full-page logical copies take longer than a 32-frame step. Only touch
       occupied spans, including their shadow. Keep the mask aligned to the page. */
    for (y = top; y < bottom;) {
        unsigned char start = y, right = text_right[y++];
        while (y < bottom && text_right[y] == right && y - start < 24)
            ++y;
        if (right) {
            size = (unsigned int)right << 1;
            vdp_lmmm_op(0, MASK_Y + (start & 7), 0, TEXT_Y + start, size, y - start, VDP_AND);
            vdp_lmmm_op(0, TEXT_Y + start, 0, BACK_Y + start, size, y - start, VDP_TIMP);
        }
    }
}

/* Compose the text over the clean picture, taking rows outside the figure change
   directly from the shown page. The dissolve always changes the entire text. */
extern unsigned char fig_top, fig_end;
void tones_compose(unsigned char top, unsigned char bottom, unsigned char effect) __banked
{
    if (effect == 1)
        dissolve(top, bottom);
    else if (top < bottom) {
        unsigned char from = top, to = bottom;
        if (fig_top < fig_end) {
            if (from < fig_top)
                from = fig_top;
            if (to > fig_end)
                to = fig_end;
        }
        if (from < to) {
            if (top < from)
                vdp_hmmm(0, SHOWN_Y + top, 0, BACK_Y + top, 256, from - top);
            if (to < bottom)
                vdp_hmmm(0, SHOWN_Y + to, 0, BACK_Y + to, 256, bottom - to);
            vdp_lmmm_op(0, TEXT_Y + from, 0, BACK_Y + from, 256, to - from, VDP_TIMP);
        } else
            vdp_hmmm(0, SHOWN_Y + top, 0, BACK_Y + top, 256, bottom - top);
    }
    vdp_wait();
    if (effect == 2)
        wipe();
}

#ifdef NOISE_RECORD
static const unsigned char noise_colors[NOISE_RAMP + 1][3] = NOISE_COLORS;   /* the ground, then the ramp */
static const unsigned char noise_offsets[NOISE_SLOTS] = NOISE_OFFSETS;
unsigned char noise_darkening;
static unsigned char noise_on, noise_level, noise_phase;
static unsigned int noise_f0, noise_next;
static unsigned char *noise_levels;

static void put_ramp(void)
{
    unsigned char k, j, at;
    for (j = 0; j < 3; j++)
        noise_levels[NOISE_GROUND * 3 + j] = noise_colors[0][j];
    for (k = 0; k < NOISE_SLOTS; k++) {
        at = noise_phase + noise_offsets[k];
        if (at >= NOISE_RAMP)
            at -= NOISE_RAMP;
        for (j = 0; j < 3; j++)
            noise_levels[(NOISE_FIRST + k) * 3 + j] = noise_colors[1 + at][j];
    }
}

/* The picture's entries at brightness `level` of 15: v x level / 15 by running sums. */
static void push(unsigned char level)
{
    unsigned char scaled[32], out[LEVELS * 3], k, quotient = 0, rest = 0;
    for (k = 0; k < 32; k++) {
        scaled[k] = five_to_three[quotient];
        rest += level;
        while (rest >= 15) {
            rest -= 15;
            quotient++;
        }
    }
    for (k = 0; k < LEVELS * 3; k++)
        out[k] = scaled[noise_levels[k]];
    vdp_palette(out, LEVELS);
}

void noise_start(unsigned char *levels, unsigned char input_known, unsigned int input_at) __banked
{
    unsigned int t = now();
    noise_levels = levels;
    noise_on = 1;
    noise_level = noise_phase = 0;
    put_ramp();
    noise_f0 = t;
    if (input_known && (int)(input_at + NOISE_DELAY - 1 - t) > 0)
        noise_f0 = input_at + NOISE_DELAY - 1;          /* a step shows from the frame after it */
    noise_next = noise_f0 + 5;                          /* the ramp's first move, then every 8 */
}

void noise_stop(void) __banked
{
    noise_on = 0;
}

unsigned char noise_rising(void) __banked
{
    return noise_on && noise_level < 15;
}

unsigned char noise_frame(unsigned char quiet, unsigned char fading, unsigned char black) __banked
{
    unsigned int t;
    int f;
    unsigned char level = 1, turned = 0;
    if (!noise_on)
        return 0;
    t = now();
    while ((int)(t - noise_next) >= 0) {
        noise_next += 8;
        if (++noise_phase >= NOISE_RAMP)
            noise_phase = 0;
        turned = 1;
    }
    if (turned)
        put_ramp();
    if (quiet || noise_darkening)
        return 0;
    f = (int)(t - noise_f0);
    if (f <= 0)
        level = 0;
    else if (f >= NOISE_BRIGHTEN - 1)
        level = 15;
    else
        for (f -= 1; f >= 3; f -= 3)
            level++;
    if (noise_level < 15) {
        if (level != noise_level || turned)
            push(level);
        noise_level = level;
        return level == 15 ? NOISE_BRIGHT : 0;
    }
    if (black && !fading) {
        noise_on = 0;                                   /* faded out: the next picture comes */
        return 0;
    }
    return turned && !fading ? NOISE_REPAINT : 0;
}
#endif
