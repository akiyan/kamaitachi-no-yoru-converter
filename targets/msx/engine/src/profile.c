/* MSX runtime: the bookmark and name screens between the title and the story
 * (converter/msx/msx_profile.py; docs/msx.md, docs/profile.md), on the source's frames
 * (gg_profile.FRAMES, measured on the source: PROFILE_*).
 *
 * The three bookmark pictures go to pages 1-3 and the selected one shows, the source's switch and
 * decision sounds with it. The choice starts the name screens' song and cuts to black; the pension
 * (page 0) fades in, then a screen of text shows: its picture in page 1 (shown) and page 3 (kept as
 * it is). An item is selected by writing its pink strip over page 1, and its cursor, which blinks
 * every PROFILE_BLINK_FRAMES, the same way; both go back by copying from page 3 (HMMM). "Start" on a
 * bookmark with a record asks where to read from; "erase the bookmark" asks first, then the bookmark
 * screen comes again. "Change the names" opens the name entry (names.c), then the check again. The names are
 * the bookmark's record's (the defaults without one); names.c draws them on the check screens. The text
 * goes, the pension and the song fade out and the story begins (profile_resume: from the bookmark's
 * page). The screens go on only by the buttons; profile_waits counts the times one begins to wait
 * for them, for the scripts that press them in runs and recordings. */
#include "layout.h"
#include "bank.h"
#include "music.h"
#include "profile.h"
#include "save.h"
#include "scene.h"
#include "text.h"
#include "vdp.h"
#include "culprit.h"
#include "names.h"

unsigned char profile_resume;
unsigned char profile_waits;
unsigned char culprit_called;
unsigned char culprit_answer;
unsigned int culprit_names[3][CULPRIT_NAME_MAX + 1];

#if PROFILE

#define DATA_WINDOW 0x8000U
#define BANK_BYTES 0x4000U
#define PICTURE_BYTES (128U * VDP_LINES)
#define PAGE_ROWS 256U
#define SHOWN 1                         /* the screen of text, written over */
#define KEPT 3                          /* ... as it was */
#define DECIDE PROFILE_DECIDE
#define BACK PROFILE_BACK
#define UP PROFILE_UP
#define DOWN PROFILE_DOWN
#define LEFT PROFILE_LEFT
#define RIGHT PROFILE_RIGHT
#define FINISH PROFILE_FINISH           /* RETURN: the source's Start (the name entries) */

enum { BOOKMARK_0, BOOKMARK_1, BOOKMARK_2, PENSION, CHECK, CHECK_ERASE, WHERE, ERASE };
enum { KIND_CHECK, KIND_CHECK_ERASE, KIND_WHERE, KIND_ERASE };

static const unsigned int item_tables[] = PROFILE_ITEMS;
static const unsigned char item_counts[] = PROFILE_ITEM_COUNTS;

extern volatile unsigned int frames;
unsigned char msx_cancel(void);

/* RETURN held (BIOS SNSMAT row 7 bit 7). */
static unsigned char return_held(void) __naked
{
    __asm
        di
        ld      a, #7
        call    0x0141
        ei
        cpl
        and     #0x80
        ld      l, a
        ret
    __endasm;
}

static unsigned char held;

static unsigned int now(void)
{
    unsigned int n;
    __asm__("di");
    n = frames;
    __asm__("ei");
    return n;
}

static void until(unsigned int t)
{
    while ((int)(now() - t) < 0)
        __asm__("halt");
}

static void tick(void)
{
    until(now() + 1);
}

/* A direction held repeats as the source's name entries do (MesenCE): a move when it goes down, the next REPEAT_FIRST
   frames after, then one every REPEAT_NEXT frames. */
#define REPEAT_FIRST 10
#define REPEAT_NEXT 5
#define DIRECTIONS (UP | DOWN | LEFT | RIGHT)
static unsigned int repeat_at;
static unsigned char repeat_count, repeat_keys;

/* Buttons that went down since the last call. */
static unsigned char input(void)
{
    unsigned char b = 0, stick = msx_stick(), pressed;
    if (msx_trigger())
        b |= DECIDE;
    if (msx_cancel())
        b |= BACK;
    if (stick == 1 || stick == 2 || stick == 8)
        b |= UP;
    if (stick >= 4 && stick <= 6)
        b |= DOWN;
    if (stick >= 6)
        b |= LEFT;
    if (stick >= 2 && stick <= 4)
        b |= RIGHT;
    if (return_held())
        b |= FINISH;
    pressed = b & ~held;
    held = b;
    if (pressed & DIRECTIONS) {
        repeat_at = now() + REPEAT_FIRST;
        repeat_count = 0;
        repeat_keys = b & DIRECTIONS;
    } else if (b & DIRECTIONS) {        /* the moves due while it is held, kept when it goes up before they are taken */
        unsigned int t = now();
        while ((int)(t - repeat_at) >= 0 && repeat_count < 16) {
            repeat_count++;
            repeat_at += REPEAT_NEXT;
        }
        repeat_keys = b & DIRECTIONS;
    }
    return pressed;
}

/* The directions held long enough to move again, and in repeat_count how many times (since the last call: a caller
   slower than a frame catches up, the name entry's table taking frames to draw). input() counts them. */
static unsigned char repeated(void)
{
    return repeat_count ? repeat_keys : 0;
}

unsigned char profile_input(void) __banked
{
    return input();
}

unsigned char profile_repeat(unsigned char *count) __banked
{
    unsigned char d = repeated();
    *count = repeat_count;
    repeat_count = 0;
    return d;
}

void profile_input_hold(void) __banked
{
    held = 0xFF;
    input();
    repeat_at = now() + REPEAT_FIRST;   /* a direction held from before moves after the first delay */
    repeat_count = 0;
}

static void load(unsigned char picture, unsigned char page)
{
    unsigned long at = (unsigned long)page << 15;
    data_bank(PROFILE_BANK + 2 * picture);
    vdp_fast_write(at, (const unsigned char *)DATA_WINDOW, BANK_BYTES);
    data_bank(PROFILE_BANK + 2 * picture + 1);
    vdp_fast_write(at + BANK_BYTES, (const unsigned char *)DATA_WINDOW, PICTURE_BYTES - BANK_BYTES);
}

static void palette(unsigned int offset)
{
    const unsigned char *p;
    unsigned char e;
    data_bank((unsigned char)(PROFILE_BANK + PROFILE_TABLES));
    p = (const unsigned char *)(DATA_WINDOW + offset);
    for (e = 0; e < 16; e++, p += 2)
        vdp_palette_entry(e, p[0], p[1]);
}

static void black(void)
{
    unsigned char e;
    for (e = 0; e < 16; e++)
        vdp_palette_entry(e, 0, 0);
}

/* The rectangle of a screen's item (cursor 0: its strip, 1: its cursor): x/2, y (2), bytes, rows, data. */
static const unsigned char *rect(unsigned char kind, unsigned char item, unsigned char cursor)
{
    const unsigned char *p;
    unsigned char k = 2 * item + cursor;
    data_bank((unsigned char)(PROFILE_BANK + PROFILE_TABLES));
    p = (const unsigned char *)(DATA_WINDOW + item_tables[kind]);
    while (k--)
        p += 5 + p[3] * p[4];
    return p;
}

/* Write the item's pink strip (or cursor) over the shown page, or (off) copy it back from KEPT. */
static void item_part(unsigned char kind, unsigned char item, unsigned char cursor, unsigned char on)
{
    const unsigned char *p = rect(kind, item, cursor);
    unsigned int x = 2U * p[0], y = p[1] | p[2] << 8;
    unsigned char nbytes = p[3], rows = p[4];
    if (on) {
        unsigned long at = (unsigned long)(PAGE_ROWS * SHOWN + y) * 128 + p[0];
        p += 5;
        vdp_wait();
        while (rows--) {
            vdp_fast_write(at, p, nbytes);
            p += nbytes;
            at += 128;
        }
    } else {
        vdp_hmmm(x, PAGE_ROWS * KEPT + y, x, PAGE_ROWS * SHOWN + y, 2U * nbytes, rows);
        vdp_wait();
    }
}

static void select_item(unsigned char kind, unsigned char item, unsigned char on)
{
    item_part(kind, item, 0, on);
    item_part(kind, item, 1, on);
}

/* A screen of text's menu from `item`: the item chosen (pressed_at: its frame) or 0xFF for BACK. */
static unsigned char menu(unsigned char kind, unsigned char item, unsigned int *pressed_at)
{
    unsigned char on = 1, p;
    unsigned int next = now() + PROFILE_BLINK_FRAMES;
    select_item(kind, item, 1);
    profile_waits++;
    for (;;) {
        tick();
        if ((int)(now() - next) >= 0) {
            next += PROFILE_BLINK_FRAMES;
            on = !on;
            item_part(kind, item, 1, on);
        }
        p = input();
        if (p & DECIDE) {
            *pressed_at = now();
            return item;
        }
        if (p & BACK) {
            select_item(kind, item, 0);
            return 0xFF;
        }
        if (((p & UP) && item) || ((p & DOWN) && item + 1 < item_counts[kind])) {
            select_item(kind, item, 0);
            item += (p & DOWN) ? 1 : 0xFF;
            select_item(kind, item, 1);
            on = 1;
            next = now() + PROFILE_BLINK_FRAMES;
        }
    }
}

/* A screen of text's picture in page KEPT, the names on the name check's (names.c), and the same in page SHOWN
   (HMMM): one load from the ROM (2026-12-15: two loads and the names drawn twice took the menu past the source's
   frames for its first press). */
static void prepare(unsigned char picture)
{
    load(picture, KEPT);
    if (picture == CHECK || picture == CHECK_ERASE)
        names_check(KEPT);
    vdp_hmmm(0, PAGE_ROWS * KEPT, 0, PAGE_ROWS * SHOWN, 256, VDP_LINES);
    vdp_wait();
}

/* Make a screen of text while the bare pension (page 0) shows (unless it is made already) and show it at `at`. */
static void screen(unsigned char picture, unsigned int at, unsigned char made)
{
    if (!made) {
        vdp_show_page(0);
        prepare(picture);
    }
    until(at);
    vdp_show_page(SHOWN);
}

/* The bookmark screen until one is chosen: the frame it was. */
static unsigned int bookmarks(unsigned int show_at)
{
    unsigned char selected = 0, p;
    load(BOOKMARK_0, 1);
    load(BOOKMARK_1, 2);
    load(BOOKMARK_2, 3);
    until(show_at);
    vdp_show_page(1);
    palette(PROFILE_PALETTE_BOOKMARKS);
    profile_waits++;
    for (;;) {
        tick();
        p = input();
        if (p & DECIDE) {
            sound_play(SFX_MENU_DECIDE);
            save_bookmark = selected;
            return now();
        }
        if (((p & UP) && selected) || ((p & DOWN) && selected < 2)) {
            sound_play(SFX_MENU_SWITCH);
            selected += (p & DOWN) ? 1 : 0xFF;
            vdp_show_page(1 + selected);
        }
    }
}

void profile_run(void) __banked
{
    unsigned int show_at = now() + PROFILE_BOOKMARKS_AFTER_BLACK, chosen, start;
    unsigned char k, saved, item, made;
    culprit_names[0][0] = culprit_names[1][0] = culprit_names[2][0] = CULPRIT_END;
    for (;;) {
        chosen = bookmarks(show_at);
        saved = save_resume_page() != SAVE_NONE;
        names_from_record(saved);       /* the record's names, or (none) the defaults */
        music_play(MUSIC_PROFILE, 0);
        until(chosen + PROFILE_CUT);
        black();
        vdp_show_page(0);
        load(PENSION, 0);
        prepare(saved ? CHECK_ERASE : CHECK);   /* behind the black and the fade-in: shown at PROFILE_TEXT */
        made = 1;
        for (k = 0; k < PROFILE_FADE_IN_STEPS; k++) {
            until(chosen + PROFILE_FADE_IN + k);
            palette(PROFILE_FADE_IN_TABLE + 32U * k);
        }
        until(chosen + PROFILE_TEXT);
        palette(PROFILE_PALETTE_NAMES);
        start = now();
        for (;;) {
            unsigned char kind = saved ? KIND_CHECK_ERASE : KIND_CHECK;
            screen(saved ? CHECK_ERASE : CHECK, start, made);
            made = 0;
            item = menu(kind, 0, &start);
            if (item == 0xFF) {
                start = now();
                continue;
            }
            if (item == 1) {                    /* "change the names": the text goes at once, the entry from */
                vdp_show_page(0);               /* PROFILE_ENTRY (names.c), the check again PROFILE_CHECK_AGAIN after */
                start = names_entry(start) + PROFILE_CHECK_AGAIN;
                palette(PROFILE_PALETTE_NAMES);
                continue;
            }
            if (item == 0) {
                if (!saved) {
                    profile_resume = 0;
                    goto begin;
                }
                screen(WHERE, now(), 0);
                item = menu(KIND_WHERE, 0, &start);
                if (item == 0xFF) {
                    start = now();
                    continue;
                }
                profile_resume = item == 0;
                goto begin;
            }
            screen(ERASE, now(), 0);
            item = menu(KIND_ERASE, 1, &start);
            if (item == 0) {
                save_erase();
                break;                          /* the bookmarks again */
            }
            start = now();
        }
        black();
        show_at = now() + PROFILE_CUT;
    }
begin:
    /* The text goes, the pension and the song fade out, then the story: from the frame the source's script
       starts after "start" (PROFILE_SCRIPT, msx_text.script_start; until 2026-11-25 the MSX began it at
       PROFILE_STORY, the source's first text, and so its song, picture and text came 100 frames late), the
       press the first fades are timed from (text.c). A resumed text has no such press yet. */
    if (!profile_resume) {
        text_input_at = start;
        text_input_known = 1;
    }
    until(start + PROFILE_CLEAR - 1);
    vdp_show_page(0);
    for (k = 0; k < PROFILE_FADE_OUT_STEPS; k++) {
        until(start + PROFILE_FADE_OUT + k);
        palette(PROFILE_FADE_OUT_TABLE + 32U * k);
        if (!k)
            music_fade(0, PROFILE_FADE_OUT_STEPS, 1);
    }
    until(start + PROFILE_SCRIPT);
}

/* ---- The culprit's name entry in the story (converter/msx/msx_culprit.py) ---------------------------------
 * The stream's screen (no cursors, the places empty) goes into the page shown and into the back page, which
 * keeps it; the entry draws over the shown page. A cursor is its colour or the reading head's box (LMMV),
 * then the kept page's rectangle laid over it with TIMP (its background, entry 0, left out), so the glyphs
 * show over it as the source's BG3 over its sprites; without it the rectangle is the kept page's again. A
 * typed glyph is its table cell's rectangle laid over its place, black first. The cursors' entry is gray
 * for CULPRIT_PULSE_GRAY frames from the screen's showing, then goes through the source's pulse. "End"
 * keeps the answer and name from culprit.c (the source's $04:9629), including a name with no match.
 * Then the shown and the back page are page 1's again (the picture, faded out:
 * the screen stays black until the story's next picture, as the source's). */

enum { H_PALETTE, H_AFTER, H_PULSE, H_PULSE_STEPS, H_HIRAGANA, H_DROP, H_SUFFIXES, H_NAMES, H_SEPARATOR,
       H_RESULTS, H_LISTS, H_PEOPLE, H_SPACE, H_SCREEN };      /* msx_culprit.HEADER_FIELDS */
enum { B_SPACE, B_BACK, B_CLEAR, B_END };
#define NO_CELL 0xFF
#define C_SIDE CULPRIT_COLUMNS          /* c_column there: the buttons */
#define C_HIDDEN 0xFF

static const unsigned char button_y[] = CULPRIT_BUTTON_Y;
static const unsigned char button_h[] = CULPRIT_BUTTON_H;
static const unsigned char button_grid_row[] = CULPRIT_BUTTON_GRID_ROW;
static const unsigned char button_for_row[] = CULPRIT_BUTTON_FOR_ROW;

static unsigned short c_name[CULPRIT_NAME_MAX];  /* story font indices; CULPRIT_END: empty */
static unsigned char c_cell[CULPRIT_NAME_MAX]; /* the table cell each came from, row << 4 | column */
static unsigned char c_place, c_row, c_column, c_side, c_cursors;
static unsigned char drawn_row = C_HIDDEN, drawn_column, drawn_side = C_HIDDEN;
static unsigned int c_shown, c_kept;           /* the pages' y less CULPRIT_TOP: a source row's */

static const unsigned int *c_header(void)
{
    data_bank(CULPRIT_BANK);
    return (const unsigned int *)DATA_WINDOW;
}

static void c_palette(unsigned int offset)
{
    const unsigned char *p = (const unsigned char *)c_header()[offset];
    unsigned char e;
    for (e = 0; e < 16; e++, p += 2)
        vdp_palette_entry(e, p[0], p[1]);
}

static void c_fill(unsigned int x, unsigned int y, unsigned int w, unsigned int h, unsigned char colour)
{
    vdp_lmmv(x, c_shown + y, w, h, colour);
}

/* The kept page's rectangle back (sx, sy: the same), or laid over (x, y) with its background left out. */
static void c_back(unsigned int x, unsigned int y)
{
    vdp_lmmm(x, c_kept + y, x, c_shown + y, 16, 16);
}

static void c_lay(unsigned int sx, unsigned int sy, unsigned int x, unsigned int y)
{
    vdp_lmmm_op(sx, c_kept + sy, x, c_shown + y, 16, 16, VDP_TIMP);
}

static unsigned int cell_x(unsigned char column) { return CULPRIT_GRID_X - 1 + ((unsigned int)column << 4); }
static unsigned int cell_y(unsigned char row) { return CULPRIT_GRID_Y - 1 + ((unsigned int)row << 4); }

static void draw_cell(unsigned char row, unsigned char column, unsigned char lit)
{
    unsigned int x = cell_x(column), y = cell_y(row);
    if (!lit) {
        c_back(x, y);
        return;
    }
    c_fill(x + 1, y + 1, 14, 14, CULPRIT_CURSOR);
    c_fill(x, y, 15, 1, CULPRIT_WHITE);
    c_fill(x, y + 1, 1, 15, CULPRIT_WHITE);
    c_fill(x + 15, y, 1, 16, CULPRIT_DARK);
    c_fill(x + 1, y + 15, 14, 1, CULPRIT_DARK);
    c_lay(x, y, x, y);
}

static void draw_button(unsigned char b, unsigned char lit)
{
    unsigned int y = button_y[b];
    if (lit) {
        vdp_hmmv(CULPRIT_BUTTON_X, c_shown + y, 16, button_h[b], CULPRIT_CURSOR);
        vdp_lmmm_op(CULPRIT_BUTTON_X, c_kept + y, CULPRIT_BUTTON_X, c_shown + y, 16, button_h[b], VDP_TIMP);
    } else
        vdp_hmmm(CULPRIT_BUTTON_X, c_kept + y, CULPRIT_BUTTON_X, c_shown + y, 16, button_h[b]);
}

static void draw_place(unsigned char p)
{
    unsigned int x = CULPRIT_NAME_X - 1 + ((unsigned int)p << 4), y = CULPRIT_NAME_Y - 1;
    unsigned char lit = c_cursors && p == c_place, cell = c_cell[p];
    if (c_name[p] == CULPRIT_END) {
        if (!lit) {
            c_back(x, y);               /* the placeholder */
            return;
        }
        c_fill(x, y, 16, 16, CULPRIT_CURSOR);
        c_lay(x, y, x, y);
        return;
    }
    c_fill(x, y, 16, 16, lit ? CULPRIT_CURSOR : 0);
    if (cell != NO_CELL)
        c_lay(cell_x(cell & 15), cell_y(cell >> 4), x, y);
}

static void draw_name(void)
{
    unsigned char p;
    for (p = 0; p < CULPRIT_NAME_MAX; p++)
        draw_place(p);
}

/* The table's or the buttons' cursor where it is now (none without c_cursors). */
static void place_cursor(void)
{
    unsigned char on_table = c_cursors && c_column < C_SIDE, on_side = c_cursors && c_column == C_SIDE;
    if (drawn_row != C_HIDDEN && (!on_table || drawn_row != c_row || drawn_column != c_column)) {
        draw_cell(drawn_row, drawn_column, 0);
        drawn_row = C_HIDDEN;
    }
    if (drawn_side != C_HIDDEN && (!on_side || drawn_side != c_side)) {
        draw_button(drawn_side, 0);
        drawn_side = C_HIDDEN;
    }
    if (on_table && drawn_row == C_HIDDEN) {
        draw_cell(c_row, c_column, 1);
        drawn_row = c_row;
        drawn_column = c_column;
    }
    if (on_side && drawn_side == C_HIDDEN) {
        draw_button(c_side, 1);
        drawn_side = c_side;
    }
}

/* Types a code with the source's decision sound; a full name takes no more (0). */
static unsigned char put(unsigned int code, unsigned char cell)
{
    if (c_name[CULPRIT_NAME_MAX - 1] != CULPRIT_END)
        return 0;
    c_name[c_place] = code;
    c_cell[c_place] = cell;
    if (c_place + 1 < CULPRIT_NAME_MAX)
        c_place++;
    draw_name();
    sound_play(SFX_MENU_DECIDE);
    return 1;
}

/* Removes a code with the source's switch sound; nothing to remove is silent. */
static void back(void)
{
    if (c_name[c_place] == CULPRIT_END && c_place)
        c_place--;
    if (c_name[c_place] == CULPRIT_END)
        return;
    c_name[c_place] = CULPRIT_END;
    draw_name();
    sound_play(SFX_MENU_SWITCH);
}

static void clear(void)
{
    unsigned char p;
    for (p = 0; p < CULPRIT_NAME_MAX; p++)
        c_name[p] = CULPRIT_END;
    c_place = 0;
    draw_name();
}

/* The table's font index at the cursor (an empty cell types a space). */
static unsigned int table_code(void)
{
    const unsigned int *table = (const unsigned int *)c_header()[H_HIRAGANA];
    return table[((unsigned int)c_row << 3) + ((unsigned int)c_row << 1) + c_column];
}

/* Save the branch and the name (matched group's first name or the actual input) for this list. */
static void checked(unsigned char list)
{
    const unsigned int *h = c_header();
    const unsigned char *results = (const unsigned char *)h[H_RESULTS];
    unsigned int *name = culprit_names[list];
    CulpritCheck check;
    unsigned char k;
    for (k = 0; k < list; k++)
        results += h[H_PEOPLE] + 1;
    check.drop = (const unsigned short *)h[H_DROP];
    check.suffixes = (const unsigned short *)h[H_SUFFIXES];
    check.names = (const unsigned short *)h[H_NAMES];
    check.separator = h[H_SEPARATOR];
    check.results = results;
    culprit_answer = (unsigned char)culprit_check(&check, c_name, (unsigned short *)name);
    name[CULPRIT_NAME_MAX] = CULPRIT_END;
}

void profile_culprit(unsigned char list) __banked
{
    unsigned int start = now(), ended, t;
    const unsigned int *h;
    unsigned char pulse[3 * CULPRIT_PULSE_MOST], steps, step = 0, wait, k, p, finish;
    culprit_called++;
    c_shown = ((unsigned int)shown_page << 8) - CULPRIT_TOP;
    c_kept = ((unsigned int)(shown_page ^ 3) << 8) - CULPRIT_TOP;
    black();
    h = c_header();
    steps = (unsigned char)h[H_PULSE_STEPS];
    for (k = 0; k < 3 * steps; k++)
        pulse[k] = ((const unsigned char *)h[H_PULSE])[k];
    vdp_wait();
    vdp_unpack_write((unsigned long)shown_page << 15, CULPRIT_BANK, (const unsigned char *)h[H_SCREEN]);
    vdp_hmmm(0, (unsigned int)shown_page << 8, 0, (unsigned int)(shown_page ^ 3) << 8, 256, VDP_LINES);
    for (p = 0; p < CULPRIT_NAME_MAX; p++)
        c_name[p] = CULPRIT_END;
    c_place = c_row = c_column = c_side = 0;
    c_cursors = 1;
    drawn_row = drawn_side = C_HIDDEN;
    draw_place(0);
    place_cursor();
    vdp_wait();
    t = start + CULPRIT_SHOW;
    until(t);
    c_palette(H_PALETTE);                   /* the cursors' entry gray */
    wait = CULPRIT_PULSE_GRAY;
    held = 0xFF;                            /* a button held from the story does not count */
    input();
    repeat_at = now() + REPEAT_FIRST;
    repeat_count = 0;
    for (;;) {
        until(++t);                         /* a frame each, caught up after a slow one: the pulse keeps time */
        if (!--wait) {
            vdp_palette_entry(CULPRIT_CURSOR, pulse[3 * step], pulse[3 * step + 1]);
            wait = pulse[3 * step + 2];
            if (++step == steps)
                step = 0;
        }
        p = input();
        if (!(p & DIRECTIONS) && repeated()) {
            p |= repeated();
            repeat_count--;
        }
        finish = (p & FINISH) != 0;
        if (finish)
            ;
        else if (c_column == C_SIDE) {
            if (p & BACK)
                back();
            if ((p & UP) && c_side)
                c_side--;
            else if ((p & DOWN) && c_side < B_END)
                c_side++;
            else if (p & LEFT) {
                c_column = CULPRIT_COLUMNS - 1;
                c_row = button_grid_row[c_side];
            } else if (p & DECIDE) {
                if (c_side == B_SPACE) {
                    if (!put(c_header()[H_SPACE], NO_CELL))
                        c_side = B_END;
                } else if (c_side == B_BACK)
                    back();
                else if (c_side == B_CLEAR) {
                    clear();
                    sound_play(SFX_MENU_SWITCH);    /* even for an empty name (the source's) */
                    c_column = c_row = 0;
                } else
                    finish = 1;
            }
        } else {
            if (p & BACK)
                back();
            if ((p & UP) && c_row)
                c_row--;
            else if ((p & DOWN) && c_row + 1 < CULPRIT_ROWS)
                c_row++;
            else if ((p & LEFT) && c_column)
                c_column--;
            else if (p & RIGHT) {
                if (c_column + 1 < CULPRIT_COLUMNS)
                    c_column++;
                else {
                    c_column = C_SIDE;
                    c_side = button_for_row[c_row];
                }
            } else if (p & DECIDE) {
                if (!put(table_code(), c_row << 4 | c_column)) {
                    c_column = C_SIDE;      /* a full name: the source moves to "end", silently */
                    c_side = B_END;
                }
            }
        }
        if (finish) {
            ended = now();
            if (c_name[0] != CULPRIT_END)
                sound_play(SFX_MENU_DECIDE);
            checked(list);
            break;
        }
        place_cursor();
    }
    /* the source: the cursors go at E + CULPRIT_CURSORS, the screen black at E + CULPRIT_BLACK */
    until(ended + CULPRIT_CURSORS);
    c_cursors = 0;
    place_cursor();
    draw_place(c_place);
    until(ended + CULPRIT_BLACK);
    c_palette(H_AFTER);                     /* the picture's entries black, the text's */
    vdp_hmmm(0, 256, 0, (unsigned int)shown_page << 8, 256, VDP_LINES);
    vdp_hmmm(0, 256, 0, (unsigned int)(shown_page ^ 3) << 8, 256, VDP_LINES);
    if (text_top < text_bottom)
        vdp_lmmm_op(0, 512 + text_top, 0, ((unsigned int)shown_page << 8) + text_top, 256, text_bottom - text_top,
                    VDP_TIMP);
    vdp_wait();
    text_input_at = ended;
    text_input_known = 1;
    until(ended + CULPRIT_RESUME);
}

#endif
