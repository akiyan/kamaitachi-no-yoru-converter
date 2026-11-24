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
 * from there over page 0 with LMMM and TIMP; page 1 holds the picture behind the text, so a
 * page clear is one HMMM (and page 2 filled with 0), a cursor goes away with an LMMM of its
 * box, and a new picture (scene.c) gets the text laid over it again from page 2. One glyph per frame (more after DELAY).
 * A button wait shows the source's cursor, on for 16 frames and then blinking every 15:
 * the page glyph after the last glyph (on the next line from the right edge) when the
 * page is cleared next, otherwise the arrow at the pen (at the label's column before a
 * choice). A choice shows every alternative, one glyph a frame and OPTION_GAP frames
 * apart, then the fixed route's in the selected colour with the arrow at CURSOR_X; once it is
 * made the page is cleared, as the source does.
 * text_waits counts the waits (and choices) once their screen is complete. */
#include "layout.h"
#include "bank.h"
#include "music.h"
#include "profile.h"
#include "save.h"
#include "scene.h"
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
#define RECORD 32
#define NO_GLYPH 0xFFFF

enum { END, NEXT_BANK, LF, WAIT, CLEAR, TOP, SYNC, DELAY, NAME, CHOICE, OPTION, CHOOSE, PICTURE, FADE_OUT, MUSIC,
       MUSIC_FADE, PAGE, SOUND, SOUND_STOP, SOUND_SWITCH, WAIT_FRAMES };
#define TEXT_PAGE_Y 512             /* page 2: the text alone, colour 0 elsewhere */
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

volatile unsigned int text_waits;   /* waits and choices with their screen complete */
volatile unsigned char text_done;
volatile unsigned char text_resumed;    /* 1 when the text went on from a bookmark */

static const unsigned int names[2][TEXT_NAME_MAX] = TEXT_NAMES;

static unsigned char bank;          /* the program's bank in page 2 */
static const unsigned char *pc;

static unsigned int pen_x, pen_y, end_x, end_y, indent;
static unsigned char edge;
static unsigned int pending;
static unsigned char ink = INK;
static unsigned char delay;
static unsigned char drawing = 1;   /* 0 while the selected alternative is laid out again */

static unsigned char glyph_width;
static unsigned char glyph_class;

void text_frame(void)
{
    unsigned char now = (unsigned char)frames;     /* one byte: read in one go */
    while ((unsigned char)frames == now)
        __asm__("halt");
    scene_frame();
}

#define frame text_frame

static void wait_frames(unsigned int n)
{
    while (n--)
        frame();
}

static unsigned char byte(void)
{
    unsigned char v = *pc++;
    return v;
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
   them where there is no ink; every other pixel stays as it is. blit.s does it in VRAM page 2 from the
   glyph's masks (msx_text.glyph_masks), then the box goes over page 0 with LMMM and TIMP. */
static void draw_glyph(unsigned int index, unsigned int x, unsigned int y, unsigned char colour)
{
    unsigned char n;
    if (y + 16 > BOTTOM || x >= 256)
        return;
    n = (x & 1) ? 9 : 8;
    if ((x >> 1) + n > 128)
        n = 128 - (x >> 1);
    data_bank(MASKS_BANK + index / MASKS_PER_BANK);
    blit_src = (const unsigned char *)(DATA_WINDOW + (index % MASKS_PER_BANK) * MASK_RECORD
                                       + ((x & 1) ? MASK_PARITY : 0));
    blit_addr = (y - CROP_TOP) * 128U + (x >> 1);
    blit_n = n;
    blit_ink = colour;
    blit_page = 4;                  /* page 2 */
    glyph_blit();
    data_bank(bank);
    vdp_lmmm_op(x, TEXT_PAGE_Y + y - CROP_TOP, x, y - CROP_TOP, x + CELL_W > 256 ? 256 - x : CELL_W, CELL_H,
                VDP_TIMP);
}

/* Put back what is behind the loaded glyph drawn at (x, y): its width and the shadow's column only,
   so the text right of it (a choice's label right of the cursor) stays. */
static void erase(unsigned int x, unsigned int y)
{
    unsigned int nx = glyph_width + 1;
    if (y + 16 > BOTTOM || x >= 256)
        return;
    if (x + nx > 256)
        nx = 256 - x;
    vdp_lmmv(x, TEXT_PAGE_Y + y - CROP_TOP, nx, CELL_H, 0);
    vdp_lmmm(x, 256 + y - CROP_TOP, x, y - CROP_TOP, nx, CELL_H);
    vdp_wait();
}

static void put(unsigned int index)
{
    load_glyph(index);
    if (drawing)
        draw_glyph(index, pen_x, pen_y, ink);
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
    if (drawing == 1)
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
    vdp_hmmm(0, 256, 0, 0, 256, VDP_LINES);
    vdp_hmmv(0, TEXT_PAGE_Y, 256, VDP_LINES, 0);
    vdp_wait();
    home();
}

static void name(unsigned char n)
{
    const unsigned int *c = names[n];
    while (*c != NO_GLYPH)
        glyph(*c++);
}

static unsigned char pressed(void)
{
#if TEXT_AUTO
    return 0;
#else
    return msx_trigger();
#endif
}

/* Wait for a button (AUTO: `auto_frames` frames) with the cursor glyph at source (x, y). */
static void wait_button(unsigned int cursor, unsigned int x, unsigned int y, unsigned int auto_frames)
{
    unsigned char on = 1, blink = 16, before = 1;
    load_glyph(cursor);
    draw_glyph(cursor, x, y, INK);
    vdp_wait();
    text_waits++;
    for (;;) {
        frame();
        if (!--blink) {
            load_glyph(cursor);
            if (on)
                erase(x, y);
            else
                draw_glyph(cursor, x, y, INK);
            on = !on;
            blink = TEXT_BLINK;
        }
#if TEXT_AUTO
        (void)before;
        if (!--auto_frames)
            break;
#else
        (void)auto_frames;
        if (pressed()) {
            if (!before)
                break;
        } else
            before = 0;
#endif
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
        wait_button(TEXT_CURSOR_PAGE, x, y, TEXT_AUTO_FRAMES);
    } else {
        x = (flags & WAIT_CHOICE) && pen_x == X0 ? LABEL_X : pen_x;
        wait_button(TEXT_CURSOR_ARROW, x, pen_y, TEXT_AUTO_FRAMES);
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
    if (drawing == 1)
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

static void choice(void)
{
    unsigned char count = byte(), selected = byte(), k;
    unsigned int tops[8];
    unsigned char at_bank = 0;
    const unsigned char *at_pc = 0;
    flush(0);
    if (pen_x != X0)
        newline();
    for (k = 0; k < count; k++) {
        if (k)
            wait_frames(TEXT_OPTION_GAP);
        op_peek();
        byte();                     /* OPTION */
        tops[k] = pen_y;
        if (k == selected) {
            at_bank = bank;
            at_pc = pc;
        }
        option();
    }
    op_peek();
    byte();                         /* CHOOSE */
    {
        unsigned char back_bank = bank;
        const unsigned char *back_pc = pc;
        bank = at_bank;
        data_bank(bank);
        pc = at_pc;
        pen_y = tops[selected];
        ink = SELECTED;
        drawing = 2;                /* draw without waiting */
        option();
        ink = INK;
        drawing = 1;
        bank = back_bank;
        data_bank(bank);
        pc = back_pc;
    }
    wait_button(TEXT_CURSOR_ARROW, CURSOR_X, tops[selected], TEXT_CHOICE_FRAMES);
    clear_page();                   /* the source clears the page once a choice is made */
}

/* Go on from the bookmark's page (save.c) when there is one: its PAGE instruction, with the picture and
   the song of that moment. */
static void resume(void)
{
    unsigned char page[PAGE_RECORD];
    unsigned int n = save_resume_page();
    if (n == SAVE_NONE)
        return;
    save_page_record(n, page);
    bank = TEXT_BANK + page[16];
    pc = (const unsigned char *)(page[17] | page[18] << 8);
    if (page[19] != 0xFF)
        scene_picture(page[19], 0x80 | 127);
    if (page[20] != 0xFF)
        music_play(page[20], 0);
    text_resumed = 1;
}

void text_run(void)
{
    bank = TEXT_BANK;
    pc = (const unsigned char *)DATA_WINDOW;
    if (profile_resume)
        resume();
    data_bank(bank);
    indent = X0;
    home();
    for (;;) {
        unsigned char op;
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
            wait_frames(byte() * 10U);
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
            unsigned char record = byte();
            scene_picture(record, byte());
            data_bank(bank);
            break;
        }
        case FADE_OUT:
            scene_fade_out(byte());
            data_bank(bank);
            break;
        case SOUND:
            sound_play(byte());
            break;
        case SOUND_STOP:
            sound_stop(byte());
            break;
        case SOUND_SWITCH: {
            unsigned char loop = byte();
            sound_stop(loop);
            sound_play(byte());
            break;
        }
        case WAIT_FRAMES: {
            unsigned int n = byte() << 8;
            n |= byte();
            wait_frames(n);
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
        case MUSIC_FADE: {
            unsigned char level = byte();
            unsigned int frames_ = byte() << 8;
            frames_ |= byte();
            music_fade(level, frames_, byte());
            break;
        }

        default:
            text_done = 2;          /* unknown op */
            return;
        }
    }
}
