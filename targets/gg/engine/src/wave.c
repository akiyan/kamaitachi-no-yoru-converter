/* $2A, the picture swayed sideways line by line until $00 (gg_scene.wave_data, docs/gg.md), in bank 1 (gg_rom
 * BANKED_SOURCES): text.c maps it into slot 1 to call it.
 *
 * Every frame each display line's horizontal scroll comes from the amplitude's page of scroll values at the
 * line's phase plus the frame (the pages through slot 2 from WAVE_BANK; wave_line.s); the line interrupt
 * (crt0.s), every other line, writes the next line's from line_scroll. The whole screen sways, the text too (the Game Gear has one plane). Tile 0,
 * which the name table shows outside the window, is black meanwhile, as the source's uncovered strip. */
#include "layout.h"

__sfr __at 0xBF wave_control;
__sfr __at 0xBE wave_data;
extern unsigned char line_scroll[194];
extern unsigned char wave_at, wave_page;        /* wave_line.s */
extern const unsigned char *wave_phase;
void wave_lines(void);
unsigned char wave_on;
static unsigned int wave_frame;

static void wave_registers(unsigned char line_interrupt)
{
    __asm__("di");
    wave_control = line_interrupt ? 0x16 : 0x06;        /* register 0: mode 4, the line interrupt on or off */
    wave_control = 0x80;
    wave_control = line_interrupt ? 0x01 : 0xFF;        /* register 10: every other line */
    wave_control = 0x8A;
    __asm__("ei");
}

/* Tile 0 in slot 14 (planes 0, $FF, $FF, $FF: black) or blank. */
static void wave_tile(unsigned char black)
{
    unsigned char k;
    for (k = 0; k < 32; k++) {
        __asm__("di");
        wave_control = k;
        wave_control = 0x40;
        wave_data = black && (k & 3) ? 0xFF : 0x00;
        __asm__("ei");
    }
}

void wave_start(void)
{
    wave_frame = 0;
    wave_phase = (const unsigned char *)0x8000 + SCENE_WAVE_TABLES * 256;
    wave_tile(1);
    wave_on = 1;
    wave_registers(1);
}

void wave_stop(void)
{
    unsigned char y;
    wave_on = 0;
    wave_registers(0);
    for (y = 0; y < 194; y++) line_scroll[y] = 0;
    wave_tile(0);
}

/* The lines' scroll for the next frame. */
void wave_tick(void)
{
    unsigned char saved = *(volatile unsigned char *)0xFFFF;
    unsigned char amplitude = wave_frame >> 4 < SCENE_WAVE_TABLES - 1 ? wave_frame >> 4 : SCENE_WAVE_TABLES - 1;
    *(volatile unsigned char *)0xFFFF = WAVE_BANK;
    wave_page = 0x80 + amplitude;
    wave_at = (unsigned char)wave_frame;
    wave_lines();
    *(volatile unsigned char *)0xFFFF = saved;
    wave_frame++;
}
