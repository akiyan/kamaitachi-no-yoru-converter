/* MSX runtime: the snow ($103A $08 the pension, $09 the forest; $00 stops it) as 32 magnified sprites
 * (converter/msx/msx_snow.py, flakes.s; docs/msx.md). snow_start copies the patterns and every sprite's
 * colour (the picture's SNOW_ENTRY, so the snow fades with it) to VRAM and the sprites' places, sway and
 * the scene's wind to RAM, then shows the sprites; the frame interrupt moves them (flakes.s), and in the
 * forest snow_frame steps the wind by the source's table, the near half by the wind now and the far half
 * by the wind before (msx_snow, snow_wind). The sprites are stored spread out, so the staff roll, which
 * takes the snow's last sprites, thins it evenly (msx_snow.order). During the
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
extern volatile unsigned int frames;

/* The forest's wind (snow_wind: the source's table, an entry every 32 frames): its counter at the start
   and the frame it was, the entry shown. */
static unsigned char table_wind, wind_entry;
static unsigned int wind_counter, wind_started;

void snow_frame(void)
{
    unsigned int before, now;
    unsigned char e;
    const signed char *t;
    if (!snow_on || !table_wind)
        return;
    __asm__("di");
    now = frames;
    __asm__("ei");
    e = (unsigned char)((wind_counter + SNOW_STEP * (now - wind_started)) >> 6) & (SNOW_ENTRIES - 1);
    if (e == wind_entry)
        return;
    wind_entry = e;
    before = data_bank_now;
    data_bank(SNOW_BANK);
    t = (const signed char *)(DATA_WINDOW + SNOW_TABLE_AT + 2 * e);
    __asm__("di");
    ((int *)snow_wind)[0] = (int)t[2] << 8;     /* the near half: the wind now (item e + 1), x and y */
    ((int *)snow_wind)[1] = (int)t[3] << 8;
    ((int *)snow_wind)[2] = (int)t[0] << 8;     /* the far half: the wind before (item e) */
    ((int *)snow_wind)[3] = (int)t[1] << 8;
    __asm__("ei");
    data_bank(before);
}

void snow_start(unsigned char forest, unsigned int counter)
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
    for (k = 0; k < 8; k++)
        snow_base[k] = 0;
    for (k = 0; k < 2 * SNOW_SWAY; k++)
        snow_sway[k] = data[SNOW_SWAY_AT + k];
    for (k = 0; k < 4; k++)
        snow_wind[k] = snow_wind[4 + k] = data[SNOW_WIND_AT + 4 * forest + k];
    table_wind = forest;                /* the forest's from its table (snow_frame) */
    wind_counter = counter;
    __asm__("di");
    wind_started = frames;
    __asm__("ei");
    wind_entry = 0xFF;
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
