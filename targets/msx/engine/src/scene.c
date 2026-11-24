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
#include "snow.h"
#include "credits.h"
#include "text.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define BANK_BYTES 0x4000U
#define PICTURE_BYTES (128U * VDP_LINES)
#define LEVELS 13
#define BLACK_LOSS (32U << 10)
#define BURN_AT (LEVELS * 3 + 1)     /* in the record's second bank, after the levels and their largest */
#define INKS_AT (BURN_AT + 16)       /* the first of the figures' inks (LEVELS: none) */
#define MASK_INDEX 3U                /* bytes of a change's entry in the index */
#define BLIND_STEP_FRAMES 3
#define TEXT_PAGE_Y 512

static const unsigned char five_to_three[32] = FIVE_TO_THREE;
static const unsigned char start_palette[16 * 3] = PALETTE;   /* the text's entries 13-15 */
static unsigned char levels[LEVELS * 3];
static unsigned char maximum;
static unsigned int shown_loss = BLACK_LOSS;  /* the picture's palette now (picture_palette) */
static unsigned char dark;                    /* a blackout: picture and text black until the next picture */
static unsigned char inks_from = LEVELS;      /* the picture's first figure ink (LEVELS: none) */
static unsigned char blades_opening, blades_pending;   /* $14 (scene_blades_open) */
static unsigned int blades_start, blades_next;

static unsigned char flash_frame(void);

extern volatile unsigned int frames;

static unsigned int frame_now(void)
{
    unsigned int n;
    __asm__("di");
    n = frames;
    __asm__("ei");
    return n;
}

static unsigned char fade_active, fade_in;
static unsigned int fade_delta, fade_max, fade_step, fade_count;

/* figure.s */
extern unsigned char fig_map[16], fig_page0, fig_bank, fig_picture, fig_phase, fig_budget;
extern unsigned int fig_left;
void fig_continue(void);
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
    unsigned char whole, eighths, red, green;
    shown_loss = loss;
    if (dark)
        loss = BLACK_LOSS;
    snow_hidden = loss >= BLACK_LOSS;   /* the snow's sprites over a black screen would darken the text */
    whole = loss >> 10;
    eighths = (loss >> 7) & 7;
    red = whole + (eighths >= 2);
    green = whole + (eighths >= 5);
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

static void curtain_frame(void);
static void blades_frame(void);

void scene_frame(void)
{
    unsigned int done;
    curtain_frame();
    blades_frame();
    credits_frame();
    if (flash_frame())
        return;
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
    if (dark) {
        dark = 0;
        vdp_palette(start_palette, 16);     /* the text's colours back */
    }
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
    inks_from = rest[INKS_AT];
    fig_tables();
    shown_record = record;
    fig_phase = 0xFF;
    figures_apply(change, 0);
    if (blades_pending) {
        /* $14: page 0 black with the text, the blades open the picture (blades_frame) */
        blades_pending = 0;
        vdp_hmmv(0, 0, 256, VDP_LINES, 0xEE);
        blades_opening = 1;
        blades_next = 0;
        blades_start = frame_now() + BLADE_OPEN_LEAD;
    } else
        vdp_hmmm(0, 256, 0, 0, 256, VDP_LINES);                 /* page 1 -> page 0 */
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

/* $11: the source's camera flash, as measured on it (2026-11-24, from the press before it): nothing for
   FLASH_LEAD frames, the picture to black (brightness 6, 1, 0 of 15, 2 frames each), white for 2 frames,
   grays falling (26, 24, 12, 8, 4 of 31) with the figures' inks gray less the figure's colour (violet),
   then the picture from brightness 6 and 10 back. The text keeps its colours and goes on meanwhile (each
   step in scene_frame). The source also opens the picture in a growing circle during the grays: not yet. */
#define FLASH_LEAD 18
#define GRAY_STEP 0x80
static const unsigned char flash_steps[] = {
    6, 6, 1, 1, 0, 0, GRAY_STEP | 31, GRAY_STEP | 31, GRAY_STEP | 26, GRAY_STEP | 24, GRAY_STEP | 24,
    GRAY_STEP | 24, GRAY_STEP | 24, GRAY_STEP | 12, GRAY_STEP | 12, GRAY_STEP | 8, GRAY_STEP | 8, GRAY_STEP | 4,
    GRAY_STEP | 4, 6, 6, 10
};
static unsigned char flashing;
static unsigned int flash_start;
static const unsigned char figure_ink[3] = { 7, 7, 1 };     /* $04E7 */

/* The flash's step for the frames since it began (by the frame count: the text may draw for longer
   than a frame between two calls); the palette is written when the step changes. */
static unsigned char flash_shown, shadow_changed;

static unsigned char flash_frame(void)
{
    unsigned char out[LEVELS * 3], scaled[32], shadow[3], k, step;
    unsigned int elapsed;
    if (!flashing)
        return 0;
    elapsed = frame_now() - flash_start;
    if (elapsed < FLASH_LEAD)
        return 1;
    elapsed -= FLASH_LEAD;
    if (elapsed >= sizeof flash_steps) {
        flashing = 0;
        picture_palette(shown_loss);
        if (shadow_changed) {
            shadow_changed = 0;
            vdp_palette_entry(14, (start_palette[42] << 4) | start_palette[44], start_palette[43]);
        }
        return 0;
    }
    if ((unsigned char)elapsed == flash_shown)
        return 1;
    flash_shown = (unsigned char)elapsed;
    step = flash_steps[elapsed];
    if (step & GRAY_STEP) {
        unsigned char gray = five_to_three[step & 31], c;
        for (k = 0; k < inks_from * 3; k++)
            out[k] = gray;
        for (c = 0; k < LEVELS * 3; k++, c = c == 2 ? 0 : c + 1) {
            unsigned char level = step & 31;
            out[k] = five_to_three[level > figure_ink[c] ? level - figure_ink[c] : 0];
        }
        if (inks_from < LEVELS) {
            /* the figures' black (entry 14, the text's shadow) as their inks meanwhile */
            for (c = 0; c < 3; c++)
                shadow[c] = out[inks_from * 3 + c];
            vdp_palette_entry(14, (shadow[0] << 4) | shadow[2], shadow[1]);
            shadow_changed = 1;
        }
    } else {
        unsigned char quotient = 0, rest = 0;       /* scaled[v] = v x step / 15, by running sums */
        if (shadow_changed) {
            shadow_changed = 0;
            vdp_palette_entry(14, (start_palette[42] << 4) | start_palette[44], start_palette[43]);
        }
        for (k = 0; k < 32; k++) {
            scaled[k] = five_to_three[quotient];
            rest += step;
            while (rest >= 15) {
                rest -= 15;
                quotient++;
            }
        }
        for (k = 0; k < LEVELS * 3; k++)
            out[k] = scaled[levels[k]];
    }
    vdp_palette(out, LEVELS);
    return 1;
}

void scene_flash(void)
{
    wait_fade();
    flash_start = frame_now();
    flash_shown = 0xFF;
    flashing = 1;
}

/* $01: the picture in gray, its luma, until the next picture. */
void scene_gray(void)
{
    unsigned char k;
    for (k = 0; k < LEVELS * 3; k += 3) {
        unsigned char v = (unsigned char)(((unsigned int)levels[k] * 77 + (unsigned int)levels[k + 1] * 150
                                           + (unsigned int)levels[k + 2] * 29) >> 8);
        levels[k] = levels[k + 1] = levels[k + 2] = v;
    }
    if (!fade_active)
        picture_palette(shown_loss);
}

/* $22, $45: the whole screen, the text too, to black over `frames` frames as the source's brightness
   (every colour times brightness / 15), from `after` frames after the last input on (the source's first
   step, measured); black until the next picture. Paced by the frame count. */
void scene_darken(unsigned char frames, unsigned int after)
{
    unsigned char out[16 * 3], scaled[32], text5[9], k, shown = 0xFF;
    unsigned int start, elapsed;
    wait_fade();
    for (k = 0; k < 9; k++)
        text5[k] = (unsigned char)((start_palette[LEVELS * 3 + k] * 31U + 3) / 7);
    while ((unsigned int)(frame_now() - text_input_at) < after)
        text_frame();
    start = frame_now();
    for (;;) {
        unsigned char brightness, quotient = 0, rest = 0;
        elapsed = frame_now() - start + 1;
        if (elapsed >= frames)
            break;
        brightness = 15 - (unsigned char)((15U * elapsed) / frames);
        if (brightness != shown) {
            shown = brightness;
            for (k = 0; k < 32; k++) {      /* scaled[v] = v x brightness / 15, by running sums */
                scaled[k] = five_to_three[quotient];
                rest += brightness;
                while (rest >= 15) {
                    rest -= 15;
                    quotient++;
                }
            }
            for (k = 0; k < LEVELS * 3; k++)
                out[k] = shown_loss >= BLACK_LOSS ? 0 : scaled[levels[k]];
            for (k = 0; k < 9; k++)
                out[LEVELS * 3 + k] = scaled[text5[k]];
            vdp_palette(out, 16);
        }
        text_frame();
    }
    for (k = 0; k < 16 * 3; k++)
        out[k] = 0;
    vdp_palette(out, 16);
    dark = 1;
}

/* $30: the guest room's curtains, the source's script ($03:D575: frames to wait - 1, a side's cel) by the
   frame count. A cel change of one side is a change of the figures (msx_figures: the bytes of the rows it
   alters) made CURTAIN_ROWS entries a frame, so the text goes on; while one is being made the script runs
   on and the next change goes straight to the side's cel of that moment. */
#define CURTAIN_ROWS 8
static const unsigned int curtain_changes[2 * 3 * 3] = CURTAIN_CHANGES;
static const unsigned char curtain_script[2 * CURTAIN_STEPS] = CURTAIN_SCRIPT;
static unsigned char curtains, curtain_step, curtain_shown[2], curtain_target[2];
static unsigned int curtain_at;

void scene_curtains(void)
{
    curtains = 1;
    curtain_step = 0;
    curtain_shown[0] = curtain_shown[1] = curtain_target[0] = curtain_target[1] = 0;
    curtain_at = frame_now() + curtain_script[0] + 1;
    fig_left = 0;
}

static void curtain_frame(void)
{
    unsigned char before, side;
    if (!curtains)
        return;
    while ((int)(frame_now() - curtain_at) >= 0) {
        unsigned char cel = curtain_script[2 * curtain_step + 1];
        curtain_target[cel >> 4] = cel & 15;
        if (++curtain_step >= CURTAIN_STEPS)
            curtain_step = 0;
        curtain_at += curtain_script[2 * curtain_step] + 1;
    }
    before = data_bank_now;             /* the text's program is in the window */
    fig_page0 = 1;
    fig_phase = 0xFF;
    fig_budget = CURTAIN_ROWS;
    if (fig_left)
        fig_continue();
    else
        for (side = 0; side < 2; side++)
            if (curtain_shown[side] != curtain_target[side]) {
                unsigned int change = curtain_changes[9 * side + 3 * curtain_shown[side] + curtain_target[side]];
                curtain_shown[side] = curtain_target[side];
                if (change != SCENE_NO_MASK) {
                    const unsigned char *p;
                    data_bank(FIGURES_BANK);
                    p = (const unsigned char *)(DATA_WINDOW + MASK_INDEX * change);
                    fig_bank = FIGURES_BANK + p[0];
                    fig_at = (const unsigned char *)(p[1] | (p[2] << 8));
                    fig_picture = PICTURES_BANK + 2 * shown_record;
                    fig_apply();
                }
                break;
            }
    fig_budget = 0;
    data_bank(before);
}

/* $00 after the curtains: they stop and, `after` frames after the last input (the source's), the picture
   goes black (the text stays) until the next. */
void scene_curtains_stop(unsigned int after)
{
    curtains = 0;
    fig_budget = 0;
    if (fig_left)
        fig_continue();                 /* the change being made, to its end */
    while ((unsigned int)(frame_now() - text_input_at) < after)
        text_frame();
    picture_palette(BLACK_LOSS);
}

/* $06: the picture stretched down and drained away (the source's $03:A5E2 and its line table $03:A667, as
   gg_scene.stretch_rows): from the 6th frame the boundary falls from source line 223 to -63, 2 lines a
   frame; above it the picture's own lines, below it runs of 1, 2, 3... lines of the picture's lines from
   it (a negative boundary -n: n(n + 1) / 2 black lines first, then runs of n, n + 1... from line 0). The
   lines whose picture line changed are written from the picture's record (page 0; the page is clear of
   text then), as the frame count allows; at frame 151 the screen is black and page 0 is the picture again.
   The source's lines are the MSX's + CROP_TOP. */
#define STRETCH_LEAD 5               /* the first table on the source's 6th frame */
#define STRETCH_FRAMES 151
#define STRETCH_FIRST 223
#define STRETCH_LAST (-63)
#define SOURCE_LINES 224
#define STRETCH_BLACK 0xFF

static unsigned char stretch_shown[VDP_LINES];

/* The picture line display line y shows for boundary b (STRETCH_BLACK: black). */
static void stretch_line(int b, unsigned char *out)
{
    int row, run, left, line;
    unsigned char y;
    if (b >= 0) {
        line = b;
        row = b;
        run = 1;
    } else {
        run = -b;
        line = run == 1 ? 0 : run * (run + 1) / 2;
        row = 0;
    }
    left = run;
    for (y = 0; y < VDP_LINES; y++) {
        int source = y + CROP_TOP, shown;
        if (b >= 0 && source < b)
            shown = source;
        else if (source < line)
            shown = -1;
        else {
            while (line < source) {         /* the runs up to this line */
                line++;
                if (!--left) {
                    row++;
                    left = ++run;
                }
            }
            shown = row;
        }
        if (shown < CROP_TOP || shown >= CROP_TOP + VDP_LINES)
            out[y] = shown < 0 || shown >= SOURCE_LINES ? STRETCH_BLACK
                                                       : (shown < CROP_TOP ? 0 : VDP_LINES - 1);
        else
            out[y] = (unsigned char)(shown - CROP_TOP);
    }
}

void scene_stretch(void)
{
    static unsigned char want[VDP_LINES], black[128];
    unsigned int start;
    unsigned char y;
    wait_fade();
    for (y = 0; y < VDP_LINES; y++)
        stretch_shown[y] = y;
    for (y = 0; y < 128; y++)
        black[y] = 0xEE;                    /* entry 14: black that does not fade */
    start = frame_now();
    for (;;) {
        unsigned int elapsed = frame_now() - start;
        int b;
        if (elapsed >= STRETCH_FRAMES)
            break;
        if (elapsed < STRETCH_LEAD) {
            text_frame();
            continue;
        }
        b = STRETCH_FIRST - 2 * (int)(elapsed - STRETCH_LEAD);
        if (b < STRETCH_LAST)
            b = STRETCH_LAST;
        stretch_line(b, want);
        for (y = 0; y < VDP_LINES; y++)
            if (want[y] != stretch_shown[y]) {
                unsigned char row = want[y];
                stretch_shown[y] = row;
                if (row == STRETCH_BLACK)
                    vdp_fast_write((unsigned long)y * 128, black, 128);
                else {
                    unsigned int at = (unsigned int)row * 128U;
                    data_bank(PICTURES_BANK + 2 * shown_record + (at >= BANK_BYTES));
                    vdp_fast_write((unsigned long)y * 128,
                                   (const unsigned char *)(DATA_WINDOW + (at & (BANK_BYTES - 1))), 128);
                }
            }
        text_frame();
    }
    picture_palette(BLACK_LOSS);
    vdp_hmmm(0, 256, 0, 0, 256, VDP_LINES);             /* page 1 -> page 0 behind the black */
    vdp_wait();
}

/* $1E: two blades close the picture; $14: the next picture opens with them (msx_blades: the cells of 8x8
   pixels in the order the source's blades pass them: the cell (2 bytes), the frame). A closing cell turns black
   (entry 14) on page 0, an opening cell comes from page 1; page 2's text goes over both. The closing
   starts BLADE_CLOSE_LEAD frames after the command (or the source's measure from the input) and holds the
   text until it ends; the opening starts BLADE_OPEN_LEAD frames after the picture's command and goes on
   in scene_frame while the text waits. */

/* The cells due by `frame` from entry blades_next on: closed (black) or opened (the picture). */
static void blade_cells(unsigned char frame, unsigned char open)
{
    unsigned char before = data_bank_now;
    data_bank(BLADES_BANK);
    for (; blades_next < BLADE_CELLS; blades_next++) {
        const unsigned char *p = (const unsigned char *)(DATA_WINDOW + 3U * blades_next);
        unsigned int cell = p[0] | (p[1] << 8), x, y, rows;
        if (p[2] > frame)
            break;
        x = (cell & 31) * 8;
        y = (cell >> 5) * 8;
        rows = y + 8 > VDP_LINES ? VDP_LINES - y : 8;
        if (open)
            vdp_hmmm(x, 256 + y, x, y, 8, rows);
        else
            vdp_hmmv(x, y, 8, rows, 0xEE);
        vdp_lmmm_op(x, TEXT_PAGE_Y + y, x, y, 8, rows, VDP_TIMP);
    }
    vdp_wait();
    data_bank(before);
}

void scene_blades_close(unsigned int after)
{
    unsigned int start;
    wait_fade();
    while ((unsigned int)(frame_now() - text_input_at) < after)
        text_frame();
    start = frame_now();
    blades_next = 0;
    for (;;) {
        unsigned int elapsed = frame_now() - start;
        blade_cells(elapsed > BLADE_FRAMES ? BLADE_FRAMES : (unsigned char)elapsed, 0);
        if (blades_next >= BLADE_CELLS)
            break;
        text_frame();
    }
}

void scene_blades_open(void)
{
    blades_pending = 1;
}

static void blades_frame(void)
{
    unsigned int elapsed;
    if (!blades_opening)
        return;
    elapsed = frame_now() - blades_start;
    if ((int)elapsed < 0)
        return;
    blade_cells(elapsed > BLADE_FRAMES ? BLADE_FRAMES : (unsigned char)elapsed, 1);
    if (blades_next >= BLADE_CELLS)
        blades_opening = 0;
}
