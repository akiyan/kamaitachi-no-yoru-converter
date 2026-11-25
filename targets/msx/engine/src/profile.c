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
 * screen comes again. "Change the names" does nothing yet (the name entry is left out). The text
 * goes, the pension and the song fade out and the story begins (profile_resume: from the bookmark's
 * page). The screens go on only by the buttons; profile_waits counts the times one begins to wait
 * for them, for the scripts that press them in runs and recordings. */
#include "layout.h"
#include "bank.h"
#include "music.h"
#include "profile.h"
#include "save.h"
#include "text.h"
#include "vdp.h"

unsigned char profile_resume;
unsigned char profile_waits;

#if PROFILE

#define DATA_WINDOW 0x8000U
#define BANK_BYTES 0x4000U
#define PICTURE_BYTES (128U * VDP_LINES)
#define PAGE_ROWS 256U
#define SHOWN 1                         /* the screen of text, written over */
#define KEPT 3                          /* ... as it was */
#define DECIDE 1
#define BACK 2
#define UP 4
#define DOWN 8

enum { BOOKMARK_0, BOOKMARK_1, BOOKMARK_2, PENSION, CHECK, CHECK_ERASE, WHERE, ERASE };
enum { KIND_CHECK, KIND_CHECK_ERASE, KIND_WHERE, KIND_ERASE };

static const unsigned int item_tables[] = PROFILE_ITEMS;
static const unsigned char item_counts[] = PROFILE_ITEM_COUNTS;

extern volatile unsigned int frames;
unsigned char msx_cancel(void);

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
    pressed = b & ~held;
    held = b;
    return pressed;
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

/* Put a screen of text's picture into pages SHOWN and KEPT while the bare pension (page 0) shows. */
static void screen(unsigned char picture)
{
    vdp_show_page(0);
    load(picture, KEPT);
    load(picture, SHOWN);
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
    unsigned char k, saved, item;
    for (;;) {
        chosen = bookmarks(show_at);
        saved = save_resume_page() != SAVE_NONE;
        music_play(MUSIC_PROFILE, 0);
        until(chosen + PROFILE_CUT);
        black();
        vdp_show_page(0);
        load(PENSION, 0);
        for (k = 0; k < PROFILE_FADE_IN_STEPS; k++) {
            until(chosen + PROFILE_FADE_IN + k);
            palette(PROFILE_FADE_IN_TABLE + 32U * k);
        }
        until(chosen + PROFILE_TEXT);
        palette(PROFILE_PALETTE_NAMES);
        for (;;) {
            unsigned char kind = saved ? KIND_CHECK_ERASE : KIND_CHECK;
            screen(saved ? CHECK_ERASE : CHECK);
            item = menu(kind, 0, &start);
            if (item == 0xFF || item == 1)
                continue;                       /* "change the names": not yet */
            if (item == 0) {
                if (!saved) {
                    profile_resume = 0;
                    goto begin;
                }
                screen(WHERE);
                item = menu(KIND_WHERE, 0, &start);
                if (item == 0xFF)
                    continue;
                profile_resume = item == 0;
                goto begin;
            }
            screen(ERASE);
            item = menu(KIND_ERASE, 1, &start);
            if (item == 0) {
                save_erase();
                break;                          /* the bookmarks again */
            }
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

#endif
