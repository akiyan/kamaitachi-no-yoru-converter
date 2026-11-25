/* MSX runtime: the snow ($103A $08 the pension, $09 the forest; $00 stops it) as 32 magnified sprites
 * (converter/msx/msx_snow.py, flakes.s; docs/msx.md). snow_start copies the patterns and every sprite's
 * colour (the picture's SNOW_ENTRY, so the snow fades with it) to VRAM and the sprites' places, sway and
 * the scene's wind to RAM, then shows the sprites; the frame interrupt moves them (flakes.s). During the
 * staff roll the snow takes the sprites after the roll's (credits.c, flakes.s). */
#include "layout.h"
#include "bank.h"
#include "snow.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define PATTERNS_VRAM 0x7800UL       /* R#6 */
#define COLOURS_VRAM 0x7400UL        /* the attributes' (R#5, $7600) less 512 */

extern unsigned char snow_on, snow_hidden, snow_state[], snow_sway[], snow_wind[], snow_base[];
extern unsigned char sprites_first, roll_on;

void snow_start(unsigned char forest)
{
    const unsigned char *data = (const unsigned char *)DATA_WINDOW;
    unsigned char k, colours[16];
    snow_on = 0;
    data_bank(SNOW_BANK);
    vdp_write(PATTERNS_VRAM, data, SNOW_PATTERN_BYTES);
    for (k = 0; k < 16; k++)
        colours[k] = SNOW_ENTRY;
    for (k = sprites_first; k < SNOW_SPRITES; k++)     /* after the staff roll's (credits.c) */
        vdp_write(COLOURS_VRAM + 16U * k, colours, 16);
    for (k = 0; k < SNOW_SPRITES; k++) {
        const unsigned char *init = data + SNOW_INIT + 4 * k;
        unsigned char *state = snow_state + 4 * k;
        state[0] = init[3];             /* phase */
        state[1] = init[0];             /* x, y */
        state[2] = init[1];
        state[3] = init[2];             /* pattern */
    }
    for (k = 0; k < 4; k++)
        snow_base[k] = 0;
    for (k = 0; k < 2 * SNOW_SWAY; k++)
        snow_sway[k] = data[SNOW_SWAY_AT + k];
    for (k = 0; k < 4; k++)
        snow_wind[k] = data[SNOW_WIND_AT + 4 * forest + k];
    vdp_reg(1, 0x63);                   /* display, frame interrupt, 16x16 sprites magnified */
    vdp_reg(8, 0x08);                   /* sprites on */
    snow_on = 1;
}

void snow_stop(void)
{
    if (!snow_on)
        return;
    snow_on = 0;
    if (roll_on)                        /* the staff roll's stay (its table ends after them) */
        return;
    vdp_reg(8, 0x0A);                   /* sprites off */
    vdp_reg(1, 0x62);
}
