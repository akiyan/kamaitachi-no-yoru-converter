/* MSX2 runtime (docs/msx.md): SCREEN5 with the text's palette entries, then the
   route's text (text.c) over its pictures (scene.c). Page 0 is shown, page 1 holds the
   picture, page 2 the text; all start black. */
#include <string.h>
#include "layout.h"
#include "bank.h"
#include "front.h"
#include "music.h"
#include "snow.h"
#include "profile.h"
#include "save.h"
#include "text.h"
#include "vdp.h"

volatile unsigned int frames;       /* frame interrupts since main() started */
volatile unsigned char ready;       /* 1 once the screen is set up (read by the checks) */

static const unsigned char palette[16 * 3] = PALETTE;

volatile unsigned char data_bank_now;

void data_bank(unsigned char bank)
{
    data_bank_now = bank;
    *(volatile unsigned char *)0x7000 = bank;
}

void vblank(void)
{
    frames++;
    music_frame();
    snow_vblank();
}

static const unsigned char black[16 * 3];

void main(void)
{
    vdp_screen5();
    vdp_palette(black, 16);
    vdp_hmmv(0, 0, 256, 512, 0);    /* pages 0-3 */
    vdp_hmmv(0, 512, 256, 512, 0);
    vdp_wait();
    vdp_display(1);
    music_init();
    data_bank(RAMCODE_BANK);        /* the code of the screens before the story, linked to RAM (msx_rom) */
    memcpy((void *)RAM_CODE, (const void *)0x8000, RAM_CODE_BYTES);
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
    vdp_hmmv(0, 0, 256, 768, 0);    /* pages 0, 1 and 2 for the story */
    vdp_wait();
#endif
    vdp_palette(palette, 16);
    text_run();
    for (;;)
        text_frame();               /* the staff roll and the last fades go on */
}
