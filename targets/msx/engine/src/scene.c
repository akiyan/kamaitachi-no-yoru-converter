/* MSX runtime: the pictures behind the text and their fades (docs/msx.md, stage M4 in progress).
 *
 * A picture (converter/msx/msx_scene.py: bitmap, 13 levels of 5 bits, their largest) goes
 * to VRAM page 1 with its palette entries black, then to page 0, and the text layer
 * (page 2) is laid over it again with LMMM and TIMP. Its entries 0-12 then fade like the
 * source's ($01:D2D8 / $D2EC, as gg_boot.fade_color): every frame the loss grows or
 * shrinks by floor(32768 / (1 + 6 x (127 - speed))) in 1/1024 levels, each 5-bit level
 * loses its whole levels (red one more from 2/8 of a level, green from 5/8) and the
 * result goes to the 3-bit palette. The text's entries 13-15 never fade. One fade at a
 * time: a new one waits for the last to end.
 *
 * Figures (msx_figures): a figure's pixels take the entries the picture's burn map gives, the rest of
 * the picture stays. The converter lists every change of the figures the program makes: the rows and
 * columns where the masks before and after differ, with the after mask's bits; fig_apply (figure.s)
 * takes the picture's own bytes there from its record and burns them. A new picture gets its figures
 * (a change from none) in page 1 before it goes to page 0; a change while it shows goes into page 1
 * and into page 0 under page 2's text, at once or as the source's blind (8 steps of the rows
 * y % 8 == step, BLIND_STEP_FRAMES apart). */
#include "layout.h"
#include "bank.h"
#include "scene.h"
#include "text.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define BANK_BYTES 0x4000U
#define PICTURE_BYTES (128U * VDP_LINES)
#define LEVELS 13
#define BLACK_LOSS (32U << 10)
#define BURN_AT (LEVELS * 3 + 1)     /* in the record's second bank, after the levels and their largest */
#define MASK_INDEX 3U                /* bytes of a change's entry in the index */
#define BLIND_STEP_FRAMES 3

static const unsigned char five_to_three[32] = FIVE_TO_THREE;
static unsigned char levels[LEVELS * 3];
static unsigned char maximum;

static unsigned char fade_active, fade_in;
static unsigned int fade_delta, fade_max, fade_step, fade_count;

/* figure.s */
extern unsigned char fig_map[16], fig_page0, fig_bank, fig_picture, fig_phase;
extern const unsigned char *fig_at;
void fig_tables(void);
void fig_apply(void);

static unsigned char shown_record = 0xFF;

/* Make change `change` of the figures (figures.bin) over the loaded picture: page 1, and page 0 when
   `shows` (with page 2's text over them). */
static void figures_apply(unsigned int change, unsigned char shows)
{
    const unsigned char *p;
    if (change == SCENE_NO_MASK || shown_record == 0xFF)
        return;
    data_bank(FIGURES_BANK);
    p = (const unsigned char *)(DATA_WINDOW + MASK_INDEX * change);
    fig_bank = FIGURES_BANK + p[0];
    fig_at = (const unsigned char *)(p[1] | (p[2] << 8));
    fig_picture = PICTURES_BANK + 2 * shown_record;
    fig_page0 = shows;
    fig_apply();
}

void scene_show(unsigned int change)
{
    fig_phase = 0xFF;
    figures_apply(change, 1);
}

extern volatile unsigned int frames;

static unsigned int frame_now(void)
{
    unsigned int n;
    __asm__("di");
    n = frames;
    __asm__("ei");
    return n;
}

void scene_show_blind(unsigned int change, unsigned char delay)
{
    unsigned int at = frame_now() + delay;
    unsigned char step;
    for (step = 0; step < 8; step++, at += BLIND_STEP_FRAMES) {
        while ((int)(frame_now() - at) < 0)
            text_frame();
        fig_phase = step;
        figures_apply(change, 1);
    }
    fig_phase = 0xFF;
}

static unsigned char lower(unsigned char level, unsigned char loss)
{
    return level > loss ? level - loss : 0;
}

/* The picture's entries with `loss` (1/1024 levels) taken off every level. */
static void picture_palette(unsigned int loss)
{
    unsigned char out[LEVELS * 3], k;
    unsigned char whole = loss >> 10, eighths = (loss >> 7) & 7;
    unsigned char red = whole + (eighths >= 2), green = whole + (eighths >= 5);
    if (loss >= BLACK_LOSS)
        red = green = whole = 31;
    for (k = 0; k < LEVELS * 3; k += 3) {
        out[k] = five_to_three[lower(levels[k], red)];
        out[k + 1] = five_to_three[lower(levels[k + 1], green)];
        out[k + 2] = five_to_three[lower(levels[k + 2], whole)];
    }
    vdp_palette(out, LEVELS);
}

static void start_fade(unsigned char in, unsigned char speed)
{
    fade_in = in;
    fade_delta = 32768U / (1U + 6U * (127U - speed));
    if (!fade_delta)
        fade_delta = 1;
    fade_max = (unsigned int)maximum << 10;
    fade_count = in ? fade_max / fade_delta + 1 : (fade_max + fade_delta - 1) / fade_delta;
    if (!fade_count)
        fade_count = 1;
    fade_step = 0;
    fade_active = 1;
}

void scene_frame(void)
{
    unsigned int done;
    if (!fade_active)
        return;
    done = (fade_step + 1) * fade_delta;
    if (fade_in)
        picture_palette(done >= fade_max ? 0 : fade_max - done);
    else
        picture_palette(fade_step + 1 >= fade_count ? BLACK_LOSS : done);
    if (++fade_step >= fade_count)
        fade_active = 0;
}

static void wait_fade(void)
{
    while (fade_active)
        text_frame();
}

void scene_picture(unsigned char record, unsigned char speed, unsigned int change)
{
    unsigned char bank = PICTURES_BANK + 2 * record;
    const unsigned char *rest = (const unsigned char *)(DATA_WINDOW + PICTURE_BYTES - BANK_BYTES);
    unsigned char k;
    wait_fade();
    picture_palette(BLACK_LOSS);
    data_bank(bank);
    vdp_write(VDP_PAGE_BYTES, (const unsigned char *)DATA_WINDOW, BANK_BYTES);
    data_bank(bank + 1);
    vdp_write(VDP_PAGE_BYTES + BANK_BYTES, (const unsigned char *)DATA_WINDOW, PICTURE_BYTES - BANK_BYTES);
    for (k = 0; k < LEVELS * 3; k++)
        levels[k] = rest[k];
    maximum = rest[LEVELS * 3];
    for (k = 0; k < 16; k++)
        fig_map[k] = rest[BURN_AT + k];
    fig_tables();
    shown_record = record;
    fig_phase = 0xFF;
    figures_apply(change, 0);
    vdp_hmmm(0, 256, 0, 0, 256, VDP_LINES);                     /* page 1 -> page 0 */
    vdp_lmmm_op(0, 512, 0, 0, 256, VDP_LINES, VDP_TIMP);        /* the text (page 2) over it */
    vdp_wait();
    start_fade(1, speed & 0x7F);
    if (speed & 0x80)
        wait_fade();
}

void scene_fade_out(unsigned char speed)
{
    wait_fade();
    start_fade(0, speed & 0x7F);
    if (speed & 0x80)
        wait_fade();
}
