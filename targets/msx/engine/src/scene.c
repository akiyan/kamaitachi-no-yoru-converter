/* MSX runtime: the pictures behind the text and their fades (docs/msx.md, stage M4 in progress).
 *
 * Pages: 0 and 3 take turns to be shown (shown_page); page 1 holds the picture alone, page 2 the text
 * alone (0 elsewhere). The page not shown, the back page, is kept as page 1 (back_step copies the rows
 * that differ, CLEAN_ROWS at a time when the VDP is free), so that a change of the whole screen is made
 * there and shown at once from a frame's start (flip): a page clear shows it as it is, a new picture is
 * written into it (then copied to page 1), a change of the figures over text is made in it over a copy of
 * the shown page's text rows. The text's glyphs go into the shown page only.
 *
 * A picture (converter/msx/msx_scene.py: bitmap, 13 levels of 5 bits, their largest) goes
 * to the back page with its palette entries black, the text layer (page 2) is laid over its text rows
 * with LMMM and TIMP, and it shows. Its entries 0-12 then fade like the
 * source's ($01:D2D8 / $D2EC, as gg_boot.fade_color): every frame the loss grows or
 * shrinks by floor(32768 / (1 + 6 x (127 - speed))) in 1/1024 levels, each 5-bit level
 * loses its whole levels (red one more from 2/8 of a level, green from 5/8) and the
 * result goes to the 3-bit palette. The text's entries 13-15 never fade. One fade at a
 * time: a new one waits for the last to end.
 *
 * Figures (msx_figures): a figure's pixels take the entries the picture's burn map gives, the rest of
 * the picture stays. The converter lists every change of the figures the program makes: the runs of
 * columns of each row where the pictures before and after differ, with the after picture's bytes (a change
 * over a bank in parts); fig_apply (figure.s) writes them and the VDP copies them. A new picture gets its figures
 * (a change from none) in the back page before it shows; a change while it shows goes into page 1 and,
 * under page 2's text, into the back page (shown at once) or into the shown page as the source's blind
 * (8 steps of the rows y % 8 == step, BLIND_STEP_FRAMES apart). */
#include "layout.h"
#include "bank.h"
#include "scene.h"
#include "snow.h"
#include "credits.h"
#include "particles.h"
#include "text.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define BANK_BYTES 0x4000U
#define PICTURE_BYTES (128U * VDP_LINES)
#define LEVELS 13
#define BLACK_LOSS (32U << 10)
#define FADE_LEAD 1                           /* from the source's first step to the frame the MSX takes it */
#define BURN_AT (LEVELS * 3 + 1)     /* in the record's second bank, after the levels and their largest (the
                                        converter's: the changes carry the burned bytes) */
#define INKS_AT (BURN_AT + 16)       /* the first of the figures' inks (LEVELS: none) */
#define FITTED_AT (INKS_AT + 1)      /* the largest of the picture's levels */
#define MASK_INDEX 3U                /* bytes of a change's entry in the index */
#define CONTINUED 0x40               /* in its address's high byte: the change goes on in the next (msx_figures) */
#define BLIND_STEP_FRAMES 3
#define TEXT_PAGE_Y 512
#define PICTURE_Y 256
#define CLEAN_ROWS 16                /* back page rows a step of its copy (about half a frame of the VDP) */

static const unsigned char five_to_three[32] = FIVE_TO_THREE;
static const unsigned char start_palette[16 * 3] = PALETTE;   /* the text's entries 13-15 */
static unsigned char levels[LEVELS * 3];
static unsigned char maximum;                 /* the source palette's largest level: the fades run over it */
static unsigned int scale = 256;              /* the picture's largest over it (8.8): a fade's loss for the picture */
unsigned int scene_load_frames;               /* the frames the last picture took to load over the source's */
#define SOURCE_LOAD_FRAMES 24                 /* the source's loading of a picture: measured over the staff roll's
                                                 15 pictures (2026-11-25; the story's pictures agree) */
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
static unsigned int fade_ready;               /* the frame of the fade's first step (scene_input_delay) */
static unsigned char fade_beat;               /* during the staff roll: the source's frames to the next step */
/* The source's first step of the next fade from the last input (INPUT_DELAY; SCENE_NO_DELAY: none): no
   fade starts earlier, as the GG's and the Mega Drive's (the ending's 15 pictures went ever earlier than
   the source's, the last 3.8 s, 2026-11-25: the MSX's loading is quicker than the source's). */
unsigned int scene_input_delay = SCENE_NO_DELAY;
unsigned char scene_fade_held;

/* figure.s */
extern unsigned char fig_shown, fig_clean, fig_back, fig_bank, fig_phase, fig_budget, fig_top, fig_end;
extern unsigned int fig_left;
void fig_continue(void);
extern const unsigned char *fig_at;
void fig_apply(void);

static unsigned char shown_record = 0xFF;

unsigned char shown_page;
extern volatile unsigned char flip_to;      /* main.c: the frame interrupt shows that page */
static unsigned char dirty_from, dirty_to;  /* the back page's rows to copy from page 1 again */
static unsigned char closed;                /* the blades closed the shown page (black) */

#define BACK_Y ((unsigned int)(shown_page ^ 3) << 8)

static void back_dirty(unsigned char from, unsigned char to)
{
    if (from >= to)
        return;
    if (dirty_from >= dirty_to) {
        dirty_from = from;
        dirty_to = to;
        return;
    }
    if (from < dirty_from)
        dirty_from = from;
    if (to > dirty_to)
        dirty_to = to;
}

/* A step of the back page's copy, when the VDP is free (scene_frame). */
static void back_step(void)
{
    unsigned char n;
    if (dirty_from >= dirty_to || vdp_command_busy())
        return;
    n = dirty_to - dirty_from;
    if (n > CLEAN_ROWS)
        n = CLEAN_ROWS;
    vdp_hmmm(0, PICTURE_Y + dirty_from, 0, BACK_Y + dirty_from, 256, n);
    dirty_from += n;
}

/* The back page as page 1, now. */
static void back_clean(void)
{
    if (dirty_from < dirty_to)
        vdp_hmmm(0, PICTURE_Y + dirty_from, 0, BACK_Y + dirty_from, 256, dirty_to - dirty_from);
    dirty_from = dirty_to = 0;
    vdp_wait();
}

/* The back page shows from the next frame's start. */
static void flip(void)
{
    shown_page ^= 3;
    flip_to = 0x80 | shown_page;
    while (flip_to)
        __asm__("halt");
}

/* Make change `change` of the figures (figures.bin) over the loaded picture, into the pages fig_clean and
   fig_shown name (its rows with text laid in the back page first); fig_top and fig_end from it. */
static void figures_apply(unsigned int change)
{
    const unsigned char *p;
    unsigned char more;
    fig_top = 0xFF;
    fig_end = 0;
    fig_back = shown_page ^ 3;
    if (change == SCENE_NO_MASK || shown_record == 0xFF)
        return;
    do {                                /* a change over a bank goes on in the next entry's part */
        data_bank(FIGURES_BANK);
        p = (const unsigned char *)(DATA_WINDOW + MASK_INDEX * change++);
        more = p[2] & CONTINUED;
        fig_bank = FIGURES_BANK + p[0];
        fig_at = (const unsigned char *)(p[1] | ((p[2] & ~CONTINUED) << 8));
        fig_apply();
    } while (more);
}

void scene_show(unsigned int change)
{
    unsigned char top, bottom;
    top = text_top;
    bottom = text_bottom;
    fig_phase = 0xFF;
    fig_clean = 1;
    if (closed || blades_opening) {
        /* the blades show: in place (page 1 and the shown page) */
        fig_shown = shown_page;
        figures_apply(change);
        back_dirty(fig_top, fig_end);
        return;
    }
    /* the change into page 1 alone, then page 1 into the back page by one copy of its rows and the last
       change's (2026-11-25: a copy a run and the last change's rows first took the cat's leap twice as long),
       and the text over it: its rows as they show outside the change, page 2's laid in it */
    fig_shown = 0xFF;
    figures_apply(change);
    back_dirty(fig_top, fig_end);
    back_clean();
    if (top < bottom) {
        unsigned char from = top, to = bottom;
        if (fig_top < fig_end) {
            if (from < fig_top)
                from = fig_top;
            if (to > fig_end)
                to = fig_end;
        }
        if (from < to) {
            if (top < from)
                vdp_hmmm(0, SHOWN_Y + top, 0, BACK_Y + top, 256, from - top);
            if (to < bottom)
                vdp_hmmm(0, SHOWN_Y + to, 0, BACK_Y + to, 256, bottom - to);
            vdp_lmmm_op(0, TEXT_PAGE_Y + from, 0, BACK_Y + from, 256, to - from, VDP_TIMP);
        } else
            vdp_hmmm(0, SHOWN_Y + top, 0, BACK_Y + top, 256, bottom - top);
    }
    vdp_wait();
    if (fig_end)
        flip();
    /* the page behind: the text rows copied (or shown), the change's rows */
    if (top < bottom)
        back_dirty(top, bottom);
    back_dirty(fig_top, fig_end);
}

/* The source's blind, in the shown page: its 8 steps add to it. */
void scene_show_blind(unsigned int change, unsigned char delay)
{
    unsigned int at = frame_now() + delay;
    unsigned char step, top = 0xFF, end = 0;
    for (step = 0; step < 8; step++, at += BLIND_STEP_FRAMES) {
        while ((int)(frame_now() - at) < 0)
            text_frame();
        fig_phase = step;
        fig_clean = 1;
        fig_shown = shown_page;
        figures_apply(change);
        if (fig_top < top)
            top = fig_top;
        if (fig_end > end)
            end = fig_end;
    }
    fig_phase = 0xFF;
    back_dirty(top, end);
}

void scene_clear(unsigned char top, unsigned char bottom)
{
    if (closed || blades_opening) {
        top = 0;                    /* the page left behind is the blades' */
        bottom = VDP_LINES;
        closed = 0;
    }
    if (top >= bottom)
        return;                     /* the shown page is the picture alone */
    back_clean();
    flip();
    back_dirty(top, bottom);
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
    if (loss < BLACK_LOSS)
        loss = (loss >> 8) * scale;     /* the source's fade over the picture's own levels */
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
    /* a step here shows from the frame after its own */
    fade_ready = frame_now();
    scene_fade_held = 0;
    if (scene_input_delay != SCENE_NO_DELAY && (int)(text_input_at + scene_input_delay - FADE_LEAD - fade_ready) > 0) {
        fade_ready = text_input_at + scene_input_delay - FADE_LEAD;
        scene_fade_held = 1;
    }
    scene_input_delay = SCENE_NO_DELAY;
    fade_beat = 0;
    fade_active = 1;
}

static void curtain_frame(void);
static void blades_frame(void);

void scene_frame(void)
{
    unsigned int done;
    back_step();
    curtain_frame();
    blades_frame();
    credits_frame();
    if (flash_frame())
        return;
    if (!fade_active || (int)(frame_now() - fade_ready) < 0)
        return;
    if (roll_on) {
        /* the source steps its fades at its own frames: half as often while its last scene's snow starts
           (its roll's 6 frames a pixel; the snowy night came up in 220 frames, the MSX's in 110) */
        fade_beat += CREDITS_FRAMES_PER_PIXEL;
        if (fade_beat < credits_rate)
            return;
        fade_beat -= credits_rate;
    }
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
    unsigned int bank = PICTURES_BANK + 2U * record;
    unsigned char top, bottom;
    const unsigned char *rest = (const unsigned char *)(DATA_WINDOW + PICTURE_BYTES - BANK_BYTES);
    unsigned long back;
    unsigned char k;
    wait_fade();
    top = text_top;
    bottom = text_bottom;
    if (dark) {
        dark = 0;
        vdp_palette(start_palette, 16);     /* the text's colours back */
    }
    picture_palette(BLACK_LOSS);
    scene_load_frames = frame_now();
    vdp_wait();                             /* the back page's copy stops: the picture goes there */
    dirty_from = dirty_to = 0;
    back = (unsigned long)(shown_page ^ 3) << 15;
    data_bank(bank);
    vdp_fast_write(back, (const unsigned char *)DATA_WINDOW, BANK_BYTES);
    data_bank(bank + 1);
    vdp_fast_write(back + BANK_BYTES, (const unsigned char *)DATA_WINDOW, PICTURE_BYTES - BANK_BYTES);
    for (k = 0; k < LEVELS * 3; k++)
        levels[k] = rest[k];
    maximum = rest[LEVELS * 3];
    scale = maximum ? ((unsigned int)rest[FITTED_AT] << 8) / maximum : 256;
    inks_from = rest[INKS_AT];
    shown_record = record;
    fig_phase = 0xFF;
    fig_clean = shown_page ^ 3;
    fig_shown = 0xFF;
    figures_apply(change);
    vdp_hmmm(0, BACK_Y, 0, PICTURE_Y, 256, VDP_LINES);          /* the picture alone into page 1 */
    if (blades_pending) {
        /* $14: the shown page black with the text, the blades open the picture (blades_frame) */
        blades_pending = 0;
        closed = 0;
        vdp_hmmv(0, SHOWN_Y, 256, VDP_LINES, 0xEE);
        if (top < bottom)
            vdp_lmmm_op(0, TEXT_PAGE_Y + top, 0, SHOWN_Y + top, 256, bottom - top, VDP_TIMP);
        blades_opening = 1;
        blades_next = 0;
        blades_start = frame_now() + BLADE_OPEN_LEAD;
        vdp_wait();
    } else {
        if (top < bottom) {
            vdp_lmmm_op(0, TEXT_PAGE_Y + top, 0, BACK_Y + top, 256, bottom - top, VDP_TIMP);   /* the text over it */
            vdp_wait();
        }
        flip();                                 /* page 1's copy goes on meanwhile */
        back_dirty(0, VDP_LINES);
    }
    scene_load_frames = frame_now() - scene_load_frames;
    scene_load_frames = scene_load_frames > SOURCE_LOAD_FRAMES ? scene_load_frames - SOURCE_LOAD_FRAMES : 0;
    start_fade(1, speed & 0x7F);
    if (speed & 0x80)
        wait_fade();
}

void scene_fade_out(unsigned char speed)
{
    wait_fade();
    if (dark || shown_loss >= BLACK_LOSS)
        scene_input_delay = SCENE_NO_DELAY; /* black already: the source has no step there to measure */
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
    particles_start();
}

static void curtain_frame(void)
{
    unsigned int before;
    unsigned char side;
    if (!curtains)
        return;
    particles_frame();
    while ((int)(frame_now() - curtain_at) >= 0) {
        unsigned char cel = curtain_script[2 * curtain_step + 1];
        curtain_target[cel >> 4] = cel & 15;
        if (++curtain_step >= CURTAIN_STEPS)
            curtain_step = 0;
        curtain_at += curtain_script[2 * curtain_step] + 1;
    }
    before = data_bank_now;             /* the text's program is in the window */
    fig_clean = 1;
    fig_shown = shown_page;             /* in place: the curtains move */
    fig_back = shown_page ^ 3;
    fig_phase = 0xFF;
    fig_budget = CURTAIN_ROWS;
    fig_top = 0xFF;
    fig_end = 0;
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
                    fig_at = (const unsigned char *)(p[1] | (p[2] << 8));     /* one part (a cel's side) */
                    fig_apply();
                }
                break;
            }
    fig_budget = 0;
    back_dirty(fig_top, fig_end);
    data_bank(before);
}

/* $00 after the curtains: they stop and, `after` frames after the last input (the source's), the picture
   goes black (the text stays) until the next. */
void scene_curtains_stop(unsigned int after)
{
    curtains = 0;
    particles_stop();
    fig_budget = 0;
    fig_clean = 1;
    fig_shown = shown_page;
    fig_back = shown_page ^ 3;
    fig_top = 0xFF;
    fig_end = 0;
    if (fig_left)
        fig_continue();                 /* the change being made, to its end */
    back_dirty(fig_top, fig_end);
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
                unsigned long line = ((unsigned long)shown_page << 15) + (unsigned int)y * 128U;
                if (row == STRETCH_BLACK)
                    vdp_fast_write(line, black, 128);
                else {
                    unsigned int at = (unsigned int)row * 128U;
                    data_bank(PICTURES_BANK + 2 * shown_record + (at >= BANK_BYTES));
                    vdp_fast_write(line, (const unsigned char *)(DATA_WINDOW + (at & (BANK_BYTES - 1))), 128);
                }
            }
        text_frame();
    }
    picture_palette(BLACK_LOSS);
    vdp_hmmm(0, PICTURE_Y, 0, SHOWN_Y, 256, VDP_LINES);  /* page 1 into the shown page behind the black */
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
    unsigned int before = data_bank_now;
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
            vdp_hmmm(x, PICTURE_Y + y, x, SHOWN_Y + y, 8, rows);
        else
            vdp_hmmv(x, SHOWN_Y + y, 8, rows, 0xEE);
        vdp_lmmm_op(x, TEXT_PAGE_Y + y, x, SHOWN_Y + y, 8, rows, VDP_TIMP);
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
    closed = 1;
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
