/* MSX turbo R runtime, stage M0 (docs/msx.md): SCREEN5, the palette, one picture and a
   line of glyphs, to check the build and the openMSX tooling end to end.

   The picture goes to VRAM page 1 through the CPU, then to page 0 with HMMM (as the
   scenes will keep a clean copy of the picture off screen); the glyphs go onto page 0
   with LMMC and TIMP, so their colour 0 leaves the picture visible. */
#include "layout.h"
#include "vdp.h"

#define DATA_WINDOW ((const unsigned char *)0x8000)
#define BANK_BYTES 0x4000U

volatile unsigned int frames;       /* frame interrupts since main() started */
volatile unsigned char ready;       /* 1 once the screen is complete (read by the tests) */

static const unsigned char palette[16 * 3] = PALETTE;

static void data_bank(unsigned char bank)
{
    *(volatile unsigned char *)0x7000 = bank;   /* ASCII16: page 2 */
}

void vblank(void)
{
    frames++;
}

static void picture_to_vram(unsigned long address)
{
    unsigned char bank = PICTURE_BANK;
    unsigned int left = PICTURE_BYTES;
    while (left) {
        unsigned int part = left > BANK_BYTES ? BANK_BYTES : left;
        data_bank(bank++);
        vdp_write(address, DATA_WINDOW, part);
        address += part;
        left -= part;
    }
}

static void glyphs(void)
{
    const unsigned char *record = DATA_WINDOW;
    unsigned char n;
    data_bank(GLYPHS_BANK);
    for (n = 0; n < GLYPH_COUNT; n++) {
        unsigned int x = record[0] | record[1] << 8;
        unsigned int y = record[2];
        vdp_lmmc_timp(x, y, GLYPH_W, GLYPH_H, record + 4);
        record += GLYPH_RECORD;
    }
    vdp_wait();
}

void main(void)
{
    vdp_screen5();
    vdp_palette(palette, 16);
    picture_to_vram(VDP_PAGE_BYTES);                    /* page 1 */
    vdp_hmmm(0, 256, 0, 0, 256, VDP_LINES);             /* page 1 -> page 0 */
    glyphs();
    vdp_display(1);
    ready = 1;
    for (;;)
        __asm__("halt");
}
