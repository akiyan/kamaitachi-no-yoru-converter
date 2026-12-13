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

#ifdef NOISE_RECORD
static const unsigned char noise_colors[NOISE_RAMP + 1][3] = NOISE_COLORS;   /* the ground, then the ramp */
static const unsigned char noise_offsets[NOISE_SLOTS] = NOISE_OFFSETS;
static const unsigned char five_to_three[32] = FIVE_TO_THREE;
extern volatile unsigned int frames;

unsigned char noise_darkening;
static unsigned char noise_on, noise_level, noise_phase;
static unsigned int noise_f0, noise_next;
static unsigned char *noise_levels;

static unsigned int now(void)
{
    unsigned int n;
    __asm__("di");
    n = frames;
    __asm__("ei");
    return n;
}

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
