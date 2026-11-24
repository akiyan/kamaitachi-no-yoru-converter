/* MSX runtime: the staff roll, a page of the source's lines at a time over the ending pictures
 * (converter/msx/msx_credits.py; docs/msx.md). From the program's CREDITS on, each page shows at the
 * frame its first line would reach the middle of the source's screen: its change of the text layer is
 * written into page 2 at once (figure.s, _fig_layer), its rows (CREDITS_BOX) are laid over the picture in
 * the back page and that shows when the VDP has done (scene_compose), so the page before stays whole until
 * then and the figures and pictures of the ending meanwhile take the page's rows as the text's (text_top,
 * text_bottom). The last page stays. Linked to RAM (msx_rom). */
#include "layout.h"
#include "bank.h"
#include "credits.h"
#include "scene.h"
#include "text.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U

extern volatile unsigned int frames;
extern unsigned char fig_shown, fig_bank, fig_phase, fig_budget, fig_layer;
extern const unsigned char *fig_at;
void fig_apply(void);

static const unsigned int page_frames[CREDITS_PAGES] = CREDITS_FRAMES;
static const unsigned char page_rows[2 * CREDITS_PAGES] = CREDITS_BOX;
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
}

void credits_frame(void)
{
    unsigned char before;
    const unsigned char *p;
    if (!rolling)
        return;
    if (page >= CREDITS_PAGES) {
        rolling = 0;
        return;
    }
    if (now() - start < page_frames[page] || scene_composing())
        return;
    before = data_bank_now;
    data_bank(CREDITS_BANK);
    p = (const unsigned char *)(DATA_WINDOW + 3U * page);
    fig_bank = CREDITS_BANK + p[0];
    fig_at = (const unsigned char *)(p[1] | (p[2] << 8));
    fig_layer = 1;
    fig_shown = 0xFF;                   /* page 2 only */
    fig_phase = 0xFF;
    fig_budget = 0;
    fig_apply();
    fig_layer = 0;
    data_bank(before);
    scene_compose(page_rows[2 * page], page_rows[2 * page + 1]);
    page++;
}
