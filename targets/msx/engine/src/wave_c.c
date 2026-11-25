/* MSX runtime: the sway of the picture, its start, stop and amplitude (wave.s moves the display; docs/msx.md).
   In RAM (msx_rom.RAM_C_SOURCES): bank 0 has no room. */
#include "layout.h"
#include "bank.h"
#include "scene.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U

/* $2A: the picture sways until $00 (wave.s: the display adjust, a band of lines at a time; the text sways
   with it). The page of the frame's amplitude (2 + frames / 16, 23 at most: msx_wave) is kept in RAM. */
extern unsigned char wave_page[128];
extern volatile unsigned int wave_count;
void wave_line(void);
unsigned char wave_on;
static unsigned char wave_amplitude;

static void wave_load(unsigned char amplitude)
{
    unsigned int before = data_bank_now;
    const unsigned char *from = (const unsigned char *)(DATA_WINDOW + ((unsigned int)amplitude << 7));
    unsigned char k;
    wave_amplitude = amplitude;
    data_bank(WAVE_BANK);
    for (k = 0; k < 128; k++)           /* no library copy here: this is in RAM, under either code bank */
        wave_page[k] = from[k];
    data_bank(before);
}

void scene_wave(void)
{
    if (wave_on)
        return;
    __asm__("di");
    wave_count = 0;
    __asm__("ei");
    wave_load(0);
    __asm__("di");
    *(unsigned char *)0xFD9A = 0xC3;                /* H.KEYI: jp wave_line */
    *(unsigned int *)0xFD9B = (unsigned int)wave_line;
    wave_on = 1;
    __asm__("ei");
    vdp_reg(0, 0x16);                               /* GRAPHIC 4, line interrupts */
}

void scene_wave_stop(void)
{
    if (!wave_on)
        return;
    vdp_reg(0, 0x06);
    __asm__("di");
    wave_on = 0;
    *(unsigned char *)0xFD9A = 0xC9;
    __asm__("ei");
    vdp_reg(18, 0);
}

void wave_frame(void)
{
    unsigned int n;
    if (!wave_on)
        return;
    __asm__("di");
    n = wave_count;
    __asm__("ei");
    n >>= 4;
    if (n >= WAVE_AMPLITUDES)
        n = WAVE_AMPLITUDES - 1;
    if ((unsigned char)n != wave_amplitude)
        wave_load((unsigned char)n);
}

