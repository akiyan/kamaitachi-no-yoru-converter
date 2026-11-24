/* MSX runtime: the staff roll, a page of the source's lines at a time over the ending pictures
 * (converter/msx/msx_credits.py; docs/msx.md). From the program's CREDITS on, each page shows at the
 * frame its first line would reach the middle of the source's screen: its change of the text layer is
 * written into page 2 and, over the picture of page 1, into the shown page (figure.s, _fig_layer),
 * CREDITS_ROWS entries a frame while the ending's pictures go on; the last page stays. The text's rows
 * are the whole page meanwhile (text_bottom), so a new picture gets the roll over it. Linked to RAM
 * (msx_rom). */
#include "layout.h"
#include "bank.h"
#include "credits.h"
#include "scene.h"
#include "text.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define CREDITS_ROWS 8

extern volatile unsigned int frames;
extern unsigned char fig_shown, fig_bank, fig_phase, fig_budget, fig_layer;
extern const unsigned char *fig_at;
extern unsigned int fig_left;
void fig_apply(void);
void fig_continue(void);

static const unsigned int page_frames[CREDITS_PAGES] = CREDITS_FRAMES;
static unsigned char rolling, page;
static unsigned int start;

static unsigned int now(void)
{
    unsigned int n;
    __asm__("di");
    n = frames;
    __asm__("ei");
    return n;
}

void credits_start(void)
{
    rolling = 1;
    page = 0;
    start = now();
    text_bottom = VDP_LINES;
}

void credits_frame(void)
{
    unsigned char before;
    if (!rolling)
        return;
    before = data_bank_now;
    fig_layer = 1;
    fig_shown = shown_page;
    fig_phase = 0xFF;
    fig_budget = CREDITS_ROWS;
    if (fig_left)
        fig_continue();
    else if (page < CREDITS_PAGES && now() - start >= page_frames[page]) {
        const unsigned char *p;
        data_bank(CREDITS_BANK);
        p = (const unsigned char *)(DATA_WINDOW + 3U * page);
        fig_bank = CREDITS_BANK + p[0];
        fig_at = (const unsigned char *)(p[1] | (p[2] << 8));
        page++;
        fig_apply();
    } else if (page >= CREDITS_PAGES)
        rolling = 0;
    fig_layer = 0;
    fig_budget = 0;
    data_bank(before);
}
