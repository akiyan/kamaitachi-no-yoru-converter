/* MSX runtime: the route's text (docs/msx.md, stage M3).
 *
 * The converter's program (converter/msx/msx_text.py) holds the glyphs, line feeds,
 * waits, page clears and choices of the fixed route; the font holds every glyph used
 * as 14 rows of 16 bits with its width and layout class. The text is laid out like the
 * source ($00:A0E7-$A271), in the source's own coordinates: SCREEN5 is as wide, and
 * shows the source's lines from CROP_TOP down. msx_text.Layout is the same algorithm
 * in Python; keep the two in step.
 *
 * Glyphs go into VRAM page 2 (the text alone, ink 15 or 13, shadow 14, 0 elsewhere) and
 * from there over the shown page (0 or 3, scene.c) with LMMM and TIMP; page 1 holds the picture behind the
 * text, so a cursor (laid over the shown page alone, draw_cursor) goes away with an LMMM of its box and the
 * text's over it, a page clear shows the back page (the picture
 * alone, scene_clear) and fills page 2's text rows with 0, and a new picture (scene.c) gets the text laid
 * over it from page 2. One glyph per frame (more after DELAY).
 * A button wait shows the source's cursor, on for 16 frames and then blinking every 15:
 * the page glyph after the last glyph (on the next line from the right edge) when the
 * page is cleared next, otherwise the arrow at the pen (at the label's column before a
 * choice). A choice shows every alternative, one glyph a frame and OPTION_GAP frames
 * apart, then the cursor on the first, as the source's: that alternative in the selected colour
 * and the arrow at CURSOR_X. Up and down move it (the alternatives recoloured in place);
 * the button takes any displayed alternative. BRANCH also follows automatic decisions
 * (a name check or a working flag). JUMP shares a tail with another way.
 * Once it is made the page is cleared, as the source does.
 * text_waits counts the waits (and choices) once their screen is complete. */
#include <string.h>
#include "layout.h"
#include "bank.h"
#include "music.h"
#include "profile.h"
#include "save.h"
#include "scene.h"
#include "shutter.h"
#include "snow.h"
#include "credits.h"
#include "text.h"
#include "vdp.h"

#define DATA_WINDOW 0x8000U
#define BANK_BYTES 0x4000U
#define X0 13
#define Y0 13
#define PITCH 23
#define SOFT 227
#define HARD 244
#define HANG 246
#define BOTTOM 216
#define GAP 2
#define CURSOR_X 7
#define LABEL_X 16
#define OPTION_X 32
#define INK 15
#define SHADOW 14
#define SELECTED 13
#define ROWS 14
#define CELL_W 16
#define CELL_H 15
#define RECORD 128               /* msx_text.RECORD: width | class, 0, the codes for an even x, for an odd */
#define CODES_PARITY 62
#define NO_GLYPH 0xFFFF

enum { END, NEXT_BANK, LF, WAIT, CLEAR, TOP, SYNC, DELAY, NAME, CHOICE, OPTION, CHOOSE, PICTURE, FADE_OUT, MUSIC,
       MUSIC_FADE, PAGE, SOUND, SOUND_STOP, SOUND_SWITCH, WAIT_FRAMES, SHOW, SHOW_BLIND, FLASH, GRAY, DARKEN,
       SNOW, SNOW_STOP, CURTAINS, CURTAINS_STOP, STRETCH, BLADES_CLOSE, BLADES_OPEN, CREDITS, SOUND_WAIT,
       SOUND_FADE_IN, SOUND_FADE_OUT, INPUT_DELAY, BRANCH, JUMP, IRIS_CLOSE, IRIS_OPEN, SHUTTER, MORPH, WAVE, MUSIC_WAIT,
       CULPRIT, ANSWER, WORKING, GATE, MUSIC_SECTION };
#define TEXT_PAGE_Y 512             /* page 2: the text alone, colour 0 elsewhere */
#define CURSOR_ROW 240              /* a row of page 2 below the screen's: a wait's cursor is made there */
#define GLYPH 0x80
#define WAIT_LINE 1
#define WAIT_PAGE 2
#define WAIT_CHOICE 4

extern volatile unsigned int frames;

/* blit.s */
extern unsigned int blit_addr;
extern unsigned char blit_n, blit_ink, blit_page;
extern const unsigned char *blit_src;
void glyph_blit(void);
extern unsigned char blit_rows;
void band_recolor(void);
void recolor_table(void);

volatile unsigned int text_waits;   /* waits and choices with their screen complete */
unsigned char text_bottom;          /* the rows above it may have text (page 2); 0 after a clear */
unsigned char text_top;             /* and from this one (0; the staff roll's page: its first row) */
unsigned char text_right[VDP_LINES]; /* per row the SCREEN5 byte after its text (0: none), for figure.s: a figure's
                                        change needs the text laid over it only left of that */
unsigned int text_input_at;         /* the frame of the press that ended the last wait or choice */
unsigned char text_input_known;     /* 1 once there was one (the story's "start" counts; a resume has none yet) */
volatile unsigned char text_done;
volatile unsigned char text_resumed;    /* 1 when the text went on from a bookmark */

unsigned int text_names[2][7];    /* the hero's and the heroine's names (names.c), story font indices */

unsigned char text_bank;          /* the program's bank in page 2 */
const unsigned char *text_pc;
#define bank text_bank
#define pc text_pc
static unsigned char remaining;    /* name result left after the preceding automatic choice */

static unsigned int pen_x, pen_y, end_x, end_y, indent;
static unsigned char edge;
static unsigned int pending;
static unsigned char delay;

static unsigned char glyph_width;
static unsigned char glyph_class;

static unsigned char frame_done;             /* frames' low byte when scene_frame last ran */

/* The scenes' frame (scene_frame) once a frame: at once when a frame has begun since the last ran (the
   caller was late, such as a glyph drawn while a fade or the snow takes much of the frame), else at the next
   frame's start. (2026-11-25: it always waited for the next frame, so such a glyph took 2 frames: on the
   fade-in of wait 35, 36 of its 52 glyphs, 35 frames behind the source at the wait.) While the camera flash
   has rings to draw, they go first: the frames go on (the flash's palette steps) and the text waits (it
   catches up after; with a glyph between rings, which takes a third of a frame, the rings fell behind). */
void text_frame(void)
{
    do {
        while ((unsigned char)frames == frame_done) /* one byte: read in one go */
            shutter_idle();                         /* halt, or the flash's rings */
        frame_done = (unsigned char)frames;
        scene_frame();
    } while (shutter_queued());
}

void text_frame_far(void) __banked
{
    text_frame();
}

#define frame text_frame

/* The program's own time, the source's: the frame its SYNC and WAIT_FRAMES run to. It starts at every press
   and goes on by what the source takes (a glyph's frames, a blind's, a fade's, a picture's loading as the
   source's), not by what the MSX takes over it (its loading beyond that, a glyph drawn late under the snow,
   a slow figure), so that time is made up at the next SYNC or WAIT_FRAMES rather than adding up (the staff
   roll's run of 15 pictures). */
static unsigned int due;

static unsigned int now(void)
{
    unsigned int n;
    __asm__("di");
    n = frames;
    __asm__("ei");
    return n;
}

static void wait_frames(unsigned int n)
{
    due += n;
    while (n--)
        frame();
}

static void wait_due(unsigned int n)
{
    due += n;
    while ((int)(now() - due) < 0)
        frame();
}

static unsigned char byte(void)
{
    unsigned char v = *pc++;
    return v;
}

static unsigned int word(void)
{
    unsigned int high = byte() << 8;
    return high | byte();
}

/* The next instruction's op, moving to the next bank at NEXT_BANK (no instruction crosses one). */
static unsigned char op_peek(void)
{
    while (*pc == NEXT_BANK) {
        data_bank(++bank);
        pc = (const unsigned char *)DATA_WINDOW;
    }
    return *pc;
}

/* Go on at bank (from the program's first), address (2 bytes) read from `at`. */
static void jump(const unsigned char *at)
{
    unsigned char to = TEXT_BANK + at[0];
    pc = (const unsigned char *)(at[1] | at[2] << 8);
    bank = to;
    data_bank(bank);
}

/* Read glyph `index`'s width and layout class from the font banks into glyph_*. */
static void load_glyph(unsigned int index)
{
    const unsigned char *record;
    data_bank(FONT_BANK + index / GLYPHS_PER_BANK);
    record = (const unsigned char *)(DATA_WINDOW + (index % GLYPHS_PER_BANK) * RECORD);
    glyph_width = record[0] & 0x3F;
    glyph_class = record[0] >> 6;
    data_bank(bank);
}

static unsigned char width_of(unsigned int index)
{
    load_glyph(index);
    return glyph_width;
}

/* Draw glyph `index` at source (x, y): ink where its bits are, the shadow right, down and right-down of
   them where there is no ink; every other pixel stays as it is. blit.s draws it in VRAM page 2 from its
   font record's codes for x's parity (msx_text.glyph_codes), then the box (`width` columns from x) goes over
   the shown page with LMMM and TIMP (and the back page during the camera flash: shutter_glyph). */
static void blit_glyph(unsigned int index, unsigned int x, unsigned int row, unsigned char colour)
{
    unsigned char n = (x & 1) ? 9 : 8;
    if ((x >> 1) + n > 128)
        n = 128 - (x >> 1);
    data_bank(FONT_BANK + index / GLYPHS_PER_BANK);
    blit_src = (const unsigned char *)(DATA_WINDOW + (index % GLYPHS_PER_BANK) * RECORD + 2
                                       + ((x & 1) ? CODES_PARITY : 0));
    blit_addr = row * 128U + (x >> 1);
    blit_n = n;
    blit_ink = colour;
    blit_page = 4;                  /* page 2 */
    glyph_blit();
    data_bank(bank);
}

static void draw_glyph(unsigned int index, unsigned int x, unsigned int y, unsigned char colour)
{
    unsigned int width = CELL_W;
    if (y + 16 > BOTTOM || x >= 256)
        return;
    if (y - CROP_TOP + CELL_H + 1 > text_bottom)
        text_bottom = y - CROP_TOP + CELL_H + 1;
    {
        unsigned char *row = text_right + (y - CROP_TOP), k;
        unsigned char right = x + CELL_W >= 256 ? 128 : (unsigned char)((x + CELL_W + 1) >> 1);
        for (k = CELL_H + 1; k; k--, row++)
            if (*row < right)
                *row = right;
    }
    blit_glyph(index, x, y - CROP_TOP, colour);
    if (x + width > 256)
        width = 256 - x;
    vdp_lmmm_op(x, TEXT_PAGE_Y + y - CROP_TOP, x, SHOWN_Y + y - CROP_TOP, width, CELL_H, VDP_TIMP);
    shutter_glyph(x, y - CROP_TOP, width);
}

/* A wait's cursor (the loaded glyph `index`) at (x, y): made in page 2 below the screen's rows (CURSOR_ROW) and
   laid over the shown page alone, its width and the shadow's column only. Page 2's rows keep the text
   alone, so erase() puts back what the cursor covered: the picture and the text (2026-11-25: the cursor
   went into the text's rows and was cleared from them, which took the right half of a full stop hanging at
   the right edge with the arrow over it, and the left of a choice's label). */
static void draw_cursor(unsigned int index, unsigned int x, unsigned int y)
{
    unsigned int nx = glyph_width + 1;
    if (y + 16 > BOTTOM || x >= 256)
        return;
    if (x + nx > 256)
        nx = 256 - x;
    vdp_lmmv(x, TEXT_PAGE_Y + CURSOR_ROW, nx, CELL_H, 0);
    vdp_wait();
    blit_glyph(index, x, CURSOR_ROW, INK);
    vdp_lmmm_op(x, TEXT_PAGE_Y + CURSOR_ROW, x, SHOWN_Y + y - CROP_TOP, nx, CELL_H, VDP_TIMP);
}

/* Put back what is behind the loaded cursor drawn at (x, y): the picture, then the text of its box. */
static void erase(unsigned int x, unsigned int y)
{
    unsigned int nx = glyph_width + 1;
    if (y + 16 > BOTTOM || x >= 256)
        return;
    if (x + nx > 256)
        nx = 256 - x;
    vdp_lmmm(x, 256 + y - CROP_TOP, x, SHOWN_Y + y - CROP_TOP, nx, CELL_H);
    vdp_lmmm_op(x, TEXT_PAGE_Y + y - CROP_TOP, x, SHOWN_Y + y - CROP_TOP, nx, CELL_H, VDP_TIMP);
    vdp_wait();
}

static void put(unsigned int index)
{
    load_glyph(index);
    draw_glyph(index, pen_x, pen_y, INK);
    pen_x += glyph_width + GAP;
    end_x = pen_x;
    end_y = pen_y;
}

static void newline(void)
{
    pen_y += PITCH;
    pen_x = indent;
    edge = 0;
}

static void home(void)
{
    pen_x = X0;
    pen_y = Y0;
    end_x = X0;
    end_y = Y0;
    edge = 0;
    pending = NO_GLYPH;
}

/* The source's layout of one glyph (msx_text.Layout.glyph). */
static void glyph(unsigned int index)
{
    unsigned char width = width_of(index);
    if (pending != NO_GLYPH) {
        unsigned int held = pending;
        pending = NO_GLYPH;
        edge = 1;
        if (pen_x + width_of(held) + width >= HARD)
            newline();
        put(held);
        put(index);
    } else if (!edge) {
        edge = pen_x + width >= SOFT;
        put(index);
    } else if (glyph_class == 1) {
        pending = index;
        return;
    } else if (glyph_class == 0) {
        put(index);
        pen_x = HANG;
        end_x = HANG;
    } else {
        if (pen_x + width >= HARD)
            newline();
        put(index);
    }
    wait_frames(delay ? delay : 1);
}

static void flush(unsigned char new_line_first)
{
    if (pending != NO_GLYPH) {
        unsigned int held = pending;
        pending = NO_GLYPH;
        if (new_line_first)
            newline();
        put(held);
    }
}

static void clear_page(void)
{
    unsigned char top = text_top, bottom = text_bottom;
    unsigned int started = now();
    scene_clear(top, bottom);
    if (top < bottom) {
        vdp_hmmv(0, TEXT_PAGE_Y + top, 256, bottom - top, 0);
        memset(text_right + top, 0, bottom - top);
    }
    vdp_wait();
    text_top = text_bottom = 0;
    home();
    due += now() - started;         /* the source's clear takes as long (a SYNC after it is not to make it up) */
}

static void name(unsigned char n)
{
    const unsigned int *c = n < 2 ? text_names[n] : culprit_names[n - 2];
    while (*c != NO_GLYPH)
        glyph(*c++);
}

/* Wait for a button (pressed after it was up) with the cursor glyph at source (x, y). */
static void wait_button(unsigned int cursor, unsigned int x, unsigned int y)
{
    unsigned char on = 1, blink = 16, before = 1;
    load_glyph(cursor);
    draw_cursor(cursor, x, y);
    vdp_wait();
    text_waits++;
    for (;;) {
        frame();
        if (!--blink) {
            load_glyph(cursor);
            if (on)
                erase(x, y);
            else
                draw_cursor(cursor, x, y);
            on = !on;
            blink = TEXT_BLINK;
        }
        if (msx_trigger()) {
            if (!before) {
                text_input_at = due = now();
                text_input_known = 1;
                break;
            }
        } else
            before = 0;
    }
    if (on) {
        load_glyph(cursor);
        erase(x, y);
    }
}

static void wait_op(unsigned char flags)
{
    unsigned int x, y;
    flush(!(flags & WAIT_LINE));
    if (flags & WAIT_LINE)
        newline();
    if (flags & WAIT_PAGE) {
        x = end_x;
        y = end_y;
        if (x >= HARD && y + PITCH + 16 <= BOTTOM) {
            x = X0;
            y += PITCH;
        }
        wait_button(TEXT_CURSOR_PAGE, x, y);
    } else {
        x = (flags & WAIT_CHOICE) && pen_x == X0 ? LABEL_X : pen_x;
        wait_button(TEXT_CURSOR_ARROW, x, pen_y);
    }
}

/* One alternative from its OPTION: label at LABEL_X, text from OPTION_X; ends on the next line. */
static void option(void)
{
    unsigned int label = byte() << 8;
    label |= byte();
    pen_x = LABEL_X;
    edge = 0;
    put(label);
    frame();
    pen_x = OPTION_X;
    indent = OPTION_X;
    for (;;) {
        unsigned char op = op_peek();
        if (op & GLYPH) {
            unsigned int index = (byte() & 0x7F) << 8;
            index |= byte();
            glyph(index);
        } else if (op == NAME) {
            byte();
            name(byte());
        } else if (op == LF) {
            byte();
            flush(0);
            newline();
        } else
            break;
    }
    flush(0);
    newline();
    indent = X0;
}

/* The alternatives of the choice shown: each one's top, its lines and where its last line's text ends. */
static unsigned int option_top[8], option_end[8];
static unsigned char option_lines[8];

/* Alternative k's ink to `colour` on page 0, in place: the boxes of its lines from the label's column (the
   last only as far as its text) go through band_recolor. Page 2 keeps the colour they were drawn in until
   the page is cleared (draw_arrow copies only the arrow's columns from it). */
static void recolor_option(unsigned char k, unsigned char colour)
{
    unsigned char line;
    unsigned int y = option_top[k], right;
    blit_ink = colour;
    recolor_table();
    blit_page = shown_page << 1;
    blit_rows = CELL_H;
    for (line = 0; line < option_lines[k] && y + 16 <= BOTTOM; line++, y += PITCH) {
        right = line + 1 == option_lines[k] ? option_end[k] + CELL_W : 256;
        if (right > 256)
            right = 256;
        blit_addr = (y - CROP_TOP) * 128U + LABEL_X / 2;
        blit_n = (unsigned char)((right + 1) / 2 - LABEL_X / 2);
        band_recolor();
    }
}

/* The arrow at an alternative (draw_cursor: only its own columns go over the shown page). */
static void draw_arrow(unsigned int y)
{
    load_glyph(TEXT_CURSOR_ARROW);
    draw_cursor(TEXT_CURSOR_ARROW, CURSOR_X, y);
}

#define STICK_UP 1
#define STICK_DOWN 2

static unsigned char stick(void)
{
    unsigned char s = msx_stick();
    if (s == 1 || s == 2 || s == 8)
        return STICK_UP;
    if (s >= 4 && s <= 6)
        return STICK_DOWN;
    return 0;
}

/* The choice's wait: the arrow left of the cursor's label, blinking as wait_button's. Up and down (when they
   go down) move the cursor: the arrow goes, the alternative it leaves is drawn white and the new one in the
   selected colour, then the arrow shows at it. All displayed choices are linked at build time. */
static unsigned char choose(unsigned char count)
{
    unsigned char cursor = 0, on = 1, blink = 16, before = 1, held = stick(), d;
    draw_arrow(option_top[0]);
    vdp_wait();
    text_waits++;
    for (;;) {
        frame();
        if (!--blink) {
            if (on) {
                load_glyph(TEXT_CURSOR_ARROW);
                erase(CURSOR_X, option_top[cursor]);
            } else
                draw_arrow(option_top[cursor]);
            on = !on;
            blink = TEXT_BLINK;
        }
        if (msx_trigger()) {
            if (!before) {
                text_input_at = due = now();
                text_input_known = 1;
                break;
            }
            before = 1;
        } else
            before = 0;
        d = stick();
        if (d != held) {
            held = d;
            if ((d == STICK_UP && cursor) || (d == STICK_DOWN && cursor + 1 < count)) {
                load_glyph(TEXT_CURSOR_ARROW);
                if (on)
                    erase(CURSOR_X, option_top[cursor]);
                recolor_option(cursor, INK);
                cursor += d == STICK_DOWN ? 1 : 0xFF;
                recolor_option(cursor, SELECTED);
                draw_arrow(option_top[cursor]);
                vdp_wait();
                on = 1;
                blink = 16;
            }
        }
    }
    if (on) {
        load_glyph(TEXT_CURSOR_ARROW);
        erase(CURSOR_X, option_top[cursor]);
    }
    return cursor;
}

static void branch(unsigned char k);

static void choice(void)
{
    unsigned char count = byte(), k;
    byte();                         /* the route's example and its other options */
    flush(0);
    if (pen_x != X0)
        newline();
    for (k = 0; k < count; k++) {
        if (k)
            wait_frames(TEXT_OPTION_GAP);
        op_peek();
        byte();                     /* OPTION */
        option_top[k] = pen_y;
        option();
        option_lines[k] = (unsigned char)((pen_y - option_top[k]) / PITCH);
        option_end[k] = end_x;
    }
    op_peek();
    byte();                         /* CHOOSE */
    recolor_option(0, SELECTED);    /* the source's cursor starts on the first */
    k = choose(count);
    clear_page();                   /* the source clears the page once a choice is made */
    branch(k);
}

static void branch(unsigned char k)
{
    while (op_peek() == BRANCH) {   /* the ways that leave here: the one of the alternative taken */
        if (pc[1] == k) {
            jump(pc + 2);
            break;
        }
        pc += 5;
    }
}

/* Go on from the bookmark's page (save.c) when there is one: its PAGE instruction, with the picture and
   the song of that moment. */
static void resume(void)
{
    unsigned char page[PAGE_RECORD];
    unsigned int n = save_resume_page();
    if (n == SAVE_NONE)
        return;
    save_restore_story();
    save_page_record(n, page);
    bank = TEXT_BANK + page[16];
    pc = (const unsigned char *)(page[17] | page[18] << 8);
    scene_morph = page[24];
    if (page[19] != 0xFF)
        scene_picture(page[19], 0x80 | 127, page[21] | (page[22] << 8));
    if (page[19] != 0xFF && (page[23] & 1))
        scene_gray();
    if (page[23] & 2)
        snow_start(page[23] >> 2 & 1, 0);
    if (page[23] & 16)
        scene_wave();
    if (page[23] & 8)
        scene_curtains();
    data_bank(bank);
    if (page[20] != 0xFF)
        music_play(page[20], 0);
    text_resumed = 1;
}

void text_run(void)
{
    working = 0;
    bank = TEXT_BANK;
    pc = (const unsigned char *)DATA_WINDOW;
    if (profile_resume)
        resume();
    data_bank(bank);
    indent = X0;
    home();
    due = now();
    for (;;) {
        unsigned char op;
        unsigned int started;
        op_peek();
        op = byte();
        if (op & GLYPH) {
            unsigned int index = (op & 0x7F) << 8;
            index |= byte();
            glyph(index);
            continue;
        }
        switch (op) {
        case END:
            text_done = 1;
            return;
        case LF:
            flush(0);
            newline();
            break;
        case WAIT:
            wait_op(byte());
            break;
        case CLEAR:
            flush(1);
            clear_page();
            break;
        case TOP:
            pen_y = byte();
            break;
        case SYNC:
            wait_due(byte() * 10U);
            break;
        case DELAY:
            delay = byte();
            break;
        case NAME:
            name(byte());
            break;
        case CHOICE:
            choice();
            break;
        case PICTURE: {
            unsigned char record = byte(), speed = byte();
            unsigned int change = byte();
            change |= byte() << 8;
            started = now();
            scene_picture(record, speed, change);
            if (!(speed & 0x80))
                ;                           /* not synced: the source's script goes on at once, its picture
                                               loading meanwhile (the next SYNC or WAIT_FRAMES makes the MSX's
                                               loading up) */
            else if (scene_fade_held)
                due = now();                /* it ended when the source's did */
            else
                due += now() - started - scene_load_frames;
            data_bank(bank);
            break;
        }
        case SHOW: {
            unsigned int change = byte();
            change |= byte() << 8;
            scene_show(change);
            data_bank(bank);
            break;
        }
        case FLASH:
            scene_flash();
            break;
        case SNOW:
            {
                unsigned char forest = byte();
                unsigned int counter = byte();
                counter |= byte() << 8;
                snow_start(forest, counter);
            }
            data_bank(bank);
            break;
        case WAVE:
            scene_wave();
            data_bank(bank);
            break;
        case SNOW_STOP:
            scene_wave_stop();
            snow_stop();
            break;
        case CURTAINS:
            scene_curtains();
            break;
        case STRETCH:
        case SHUTTER:
            started = now();
            scene_stretch(op == SHUTTER);
            due += now() - started;
            data_bank(bank);
            break;
        case IRIS_CLOSE:
        case BLADES_CLOSE: {
            unsigned int after = byte() << 8;
            after |= byte();
            scene_blades_close(after, op == IRIS_CLOSE);
            due = now();                    /* from the press, as the source's */
            data_bank(bank);
            break;
        }
        case IRIS_OPEN:
        case BLADES_OPEN:
            scene_blades_open(op == IRIS_OPEN);
            break;
        case CREDITS:
            credits_start();
            break;
#if PROFILE
        case CULPRIT: {             /* the culprit's name entry (profile.c): the story goes on as the source's */
            unsigned char list = byte();
            byte();                 /* the example, not a restriction on input */
            profile_culprit(list);
            remaining = culprit_answer;
            due = now();
            data_bank(bank);
            break;
        }
#endif
        case ANSWER: {
            unsigned char last = byte() - 1;
            unsigned char option = remaining < last ? remaining : last;
            remaining -= option + 1;
            branch(option);
            break;
        }
        case WORKING: {
            unsigned char mask = byte();
            working = (working & ~mask) | byte();
            break;
        }
        case GATE:
            branch((working & byte()) != 0);
            break;
        case CURTAINS_STOP: {
            unsigned int after = byte() << 8;
            after |= byte();
            scene_curtains_stop(after);
            due = now();
            data_bank(bank);
            break;
        }
        case GRAY:
            scene_gray();
            break;
        case DARKEN: {
            unsigned char n = byte();
            unsigned int after = byte() << 8;
            after |= byte();
            scene_darken(n, after);
            due = now();
            break;
        }
        case SHOW_BLIND: {
            unsigned int change = byte();
            unsigned char delay;
            change |= byte() << 8;
            delay = byte();
            /* its first step `delay` frames after the source's script reached it (the program's time), or at
               once when the MSX is later than that (2026-11-25: from the MSX's own time, the cat's leap after
               a picture the MSX loads longer than the source started 60 frames late) */
            started = due + delay;
            if ((int)(started - now()) < 0)
                started = now();
            scene_show_blind(change, started);
            due += delay + 7 * 3;           /* the source's 8 steps, 3 frames apart */
            if ((int)(now() - due) > 0)
                due = now();                /* a blind drawn slower than the source's (a large figure): what
                                               follows keeps its time from its end, later (2026-11-25, the
                                               user's wish: the kiss's two together went at once) */
            data_bank(bank);
            break;
        }
        case FADE_OUT: {
            unsigned char speed = byte();
            started = now();
            scene_fade_out(speed);
            if (scene_fade_held && (speed & 0x80))
                due = now();
            else
                due += now() - started;
            data_bank(bank);
            break;
        }
        case INPUT_DELAY:
            scene_input_delay = byte() << 8;
            scene_input_delay |= byte();
            break;
        case SOUND:
            sound_play(byte());
            break;
        case SOUND_STOP:
            sound_stop(byte());
            break;
        case SOUND_SWITCH: {
            unsigned char loop = byte(), ending = byte();
            unsigned int period = word(), point = word();
            sound_switch(loop, ending, period, point, word());
            break;
        }
        case SOUND_FADE_IN:
        case SOUND_FADE_OUT: {
            unsigned char k = byte();
            unsigned int n = byte() << 8;
            n |= byte();
            sound_command(op == SOUND_FADE_IN ? 3 : 4, k, n);
            break;
        }
        case WAIT_FRAMES: {
            unsigned int n = byte() << 8;
            n |= byte();
            wait_due(n);
            break;
        }
        case SOUND_WAIT: {
            unsigned char k = byte();
            unsigned int n = byte() << 8;
            n |= byte();
            started = now();
            while (sound_playing(k, n))
                frame();
            due += now() - started;
            break;
        }
        case PAGE: {
            unsigned int n = byte();
            n |= byte() << 8;
            save_page(n);
            data_bank(bank);
            break;
        }
        case MUSIC: {
            unsigned char song = byte();
            unsigned int frames_ = byte() << 8;
            frames_ |= byte();
            music_play(song, frames_);
            break;
        }
        case MUSIC_SECTION: {
            unsigned char song = byte();
            unsigned int first = word();
            music_section(song, first, word());
            break;
        }
        case MUSIC_FADE: {
            unsigned char level = byte();
            unsigned int frames_ = byte() << 8;
            frames_ |= byte();
            music_fade(level, frames_, byte());
            break;
        }
        case JUMP:
            jump(pc);
            break;
        case MORPH:
            scene_morph = byte();
            break;
        case MUSIC_WAIT: {          /* $1046 on a song: until it has played to its marker */
            unsigned int n = byte() << 8, played;
            n |= byte();
            started = now();
            for (;;) {
                __asm__("di");
                played = music_elapsed;
                __asm__("ei");
                if (played >= n)
                    break;
                frame();
            }
            due += now() - started;
            break;
        }
        case BRANCH:                /* of an alternative not taken (choice() reads its own) */
            pc += 4;
            break;

        default:
            text_done = 2;          /* unknown op */
            return;
        }
    }
}
