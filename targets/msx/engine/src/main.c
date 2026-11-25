/* MSX2 runtime (docs/msx.md): SCREEN5 with the text's palette entries, then the
   route's text (text.c) over its pictures (scene.c). Pages 0 and 3 take turns to be shown (the other
   is made ready behind it), page 1 holds the picture, page 2 the text; all start black. */
#include <string.h>
#include "layout.h"
#include "bank.h"
#include "credits.h"
#include "front.h"
#include "music.h"
#include "snow.h"
#include "profile.h"
#include "save.h"
#include "scene.h"
#include "text.h"
#include "vdp.h"

volatile unsigned int frames;       /* frame interrupts since main() started */
volatile unsigned char ready;       /* 1 once the screen is set up (read by the checks) */

const unsigned char start_palette[16 * 3] = PALETTE;    /* the text's entries 13-15 (scene.c too) */

volatile unsigned int data_bank_now;
volatile unsigned char flip_to;     /* 0x80 | a page: the frame interrupt shows it (scene.c) */

__sfr __at 0x99 VDP_CTRL;

void vblank(void)
{
    if (flip_to) {                  /* R#2 at the start of the blanking: no line shows half of each page */
        VDP_CTRL = 0x1F | (flip_to << 5);
        VDP_CTRL = 0x80 | 2;
        flip_to = 0;
    }
    frames++;
    if (roll_on)                    /* the staff roll's sprites move (before the table goes to VRAM) */
        credits_vblank();
    snow_vblank();
    if (wave_on) {
        /* the sway's first band (wave.s); its line interrupts come while the songs' frame runs (interrupts
           on from here: nothing below writes to the VDP. With them off, the first came 10 to 15 lines late,
           after the line asked for next, and the bands below it kept the first's shift) */
        wave_vblank();
        __asm__("ei");
    }
    music_frame();
}

void main(void)
{
    unsigned char k;
    /* the code linked to RAM (msx_rom: vdp.c, the bookmarks, far.s's calls between the code banks and its
       data_bank...), before anything of it is called and before the first ei (the frame interrupt's hook) */
    *(volatile unsigned char *)(0x7000 | (RAMCODE_BANK & 0x0F00)) = (unsigned char)RAMCODE_BANK;
    memcpy((void *)RAM_CODE, (const void *)0x8000, RAM_CODE_BYTES);
    data_bank(RAMCODE_BANK);
    vdp_screen5();
    for (k = 0; k < 16; k++)
        vdp_palette_entry(k, 0, 0); /* black */
    vdp_hmmv(0, 0, 256, 512, 0);    /* pages 0-3 */
    vdp_hmmv(0, 512, 256, 512, 0);
    vdp_wait();
    vdp_display(1);
    music_init();
    ready = 1;
#if FRONT
    front_play();                   /* the logo, the copyright and the title (front.c) */
#endif
#if PROFILE
    profile_run();                  /* the bookmarks and the name screens (profile.c) */
#else
    profile_resume = 1;             /* bookmark 1's page when it has one */
#endif
#if FRONT || PROFILE
    vdp_show_page(0);
    vdp_hmmv(0, 0, 256, 768, 0);    /* pages 0, 1 and 2 for the story, and page 3 */
    vdp_hmmv(0, 768, 256, VDP_LINES, 0);
    vdp_wait();
#endif
    vdp_palette(start_palette, 16);
    text_run();
    for (;;)
        text_frame();               /* the staff roll and the last fades go on */
}
