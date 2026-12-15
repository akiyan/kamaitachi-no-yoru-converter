/* MSX runtime: the hero's and the heroine's names, their entry and their place on the name check
 * (converter/msx/msx_names.py, msx_profile.py; docs/msx.md, docs/profile.md#名前入力). In the third code bank.
 *
 * A name is kept twice: in the source's codes for the bookmark (name_codes, save.c) and in the story font's
 * indices for the text (text.c's text_names). The stream's sorted (code, index) pairs turn one into the other.
 *
 * The entry: its screen (the pension, the frames, the labels and the buttons as they are first) goes into the
 * kept page (KEPT) and the shown one (SHOWN) while the bare pension (page 0) shows. A cell of the table or a place
 * of the name is drawn over the shown page as the kept page's rectangle (LMMM), a box (LMMV: the cursor's, or a
 * reading head's gray one), then its glyph from the story font (blit.s, plain: no shadow). The other parts
 * change by whole rectangles the converter drew over the screen (the labels' and the buttons' states, the
 * arrows, the person's label, the prompt). The source's steps (the Mega Drive's editName): the prompt over the
 * table for PROFILE_PROMPT frames, the hero then the heroine, each first as it was; a full name moves the
 * cursor to "end" silently, an empty one is the default's. The cursors' entry is gray for NAMES_PULSE_DELAY
 * frames, then the source's pulse (gg_names.PULSE). */
#include "layout.h"
#include "bank.h"
#include "music.h"
#include "names.h"
#include "profile.h"
#include "save.h"
#include "text.h"
#include "vdp.h"

#if PROFILE

#define DATA_WINDOW 0x8000U
#define BANK_BYTES 0x4000U
#define PICTURE_BYTES (128U * VDP_LINES)
#define SHOWN 1
#define KEPT 3
#define SHOWN_Y 256U
#define KEPT_Y 768U
#define STRIP_Y 512U                    /* page 2: the strips after the names, before TIMP */
#define BAND_Y 544U                     /* page 2: two bands for the table rows' glyph layers */
#define END 0xFFFF
#define PLACES 6
#define COLUMNS 10
#define RECORD 128                      /* msx_text.RECORD */
#define CODES_PARITY 62                 /* msx_text.CODES_PARITY */
#if GLYPHS_PER_BANK != 128
#error "names.c finds a glyph's record with shifts (no division in a code bank)"
#endif

enum { H_PALETTE, H_PULSE, H_KANJI, H_HIRAGANA, H_KATAKANA, H_READINGS, H_CODES, H_INDEX_CODES, H_RECTS };   /* HEADER_FIELDS */
enum { B_SPACE, B_BACK, B_CLEAR, B_END };

/* blit.s */
extern unsigned int blit_addr;
extern unsigned char blit_n, blit_ink, blit_page;
extern unsigned char blit_code_masks[48];   /* per code: keep, ink mask, shadow (entry 14) */
extern const unsigned char *blit_src;
void glyph_blit(void);
extern volatile unsigned int frames;

unsigned int name_codes[2][6];

static const unsigned int defaults[2][PLACES] = NAMES_DEFAULTS;
static const unsigned char button_grid_row[] = NAMES_BUTTON_GRID_ROW;
static const unsigned char button_for_row[] = NAMES_BUTTON_FOR_ROW;
static const unsigned char prompt_rows[] = NAMES_PROMPT_ROWS;
static const unsigned int name_pens[] = PROFILE_NAME_PENS;
static const unsigned char name_rows[] = PROFILE_NAME_ROWS;
static const unsigned char suffix_rows[] = PROFILE_SUFFIX_ROWS;
static const unsigned int suffixes[] = PROFILE_SUFFIXES;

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

static const unsigned int *header(void)
{
    data_bank(NAMES_BANK);
    return (const unsigned int *)DATA_WINDOW;
}

/* ---- Codes and indices -------------------------------------------------------------------------------------- */

/* The story font's index of a source code the entry offers, or END: a binary search of the sorted pairs. */
static unsigned int index_of(unsigned int code)
{
    const unsigned int *pairs = (const unsigned int *)header()[H_CODES];
    unsigned int lo = 0, hi = NAMES_CODES, mid;
    while (lo < hi) {
        mid = (lo + hi) >> 1;
        if (pairs[2 * mid] == code)
            return pairs[2 * mid + 1];
        if (pairs[2 * mid] < code)
            lo = mid + 1;
        else
            hi = mid;
    }
    return END;
}

/* The source code of a story font index (one the entry offers). */
static unsigned int code_of(unsigned int index)
{
    return ((const unsigned int *)header()[H_INDEX_CODES])[index];
}

/* One name from codes (END after the last); 0 when it is empty or has a code the entry does not offer. */
static unsigned char set_name(unsigned char who, const unsigned int *codes)
{
    unsigned char k, n = 0;
    unsigned int index;
    for (k = 0; k < PLACES && codes[k] != END; k++) {
        index = index_of(codes[k]);
        if (index == END)
            return 0;
        text_names[who][k] = index;
        name_codes[who][k] = codes[k];
        n++;
    }
    for (k = n; k < PLACES; k++)
        name_codes[who][k] = END;
    text_names[who][n] = END;
    return n;
}

void names_set(const unsigned int codes[2][6]) __banked
{
    unsigned char who;
    for (who = 0; who < 2; who++)
        if (!codes || !set_name(who, codes[who]))
            set_name(who, defaults[who]);
}

void names_from_record(unsigned char saved) __banked
{
    unsigned int codes[2][6];
    unsigned char who, k;
    const unsigned char *p = save_record + 44;
    for (who = 0; who < 2; who++)
        for (k = 0; k < PLACES; k++, p += 2)
            codes[who][k] = (unsigned int)p[0] << 8 | p[1];
    names_set(saved ? codes : 0);
}

/* ---- Drawing ------------------------------------------------------------------------------------------------- */

static unsigned char glyph_width(unsigned int index)
{
    data_bank(FONT_BANK + (index >> 7));
    return *(const unsigned char *)(DATA_WINDOW + ((index & 127) << 7)) & 0x3F;
}

/* The entry's glyphs have no shadow: while it runs, blit.s's masks keep the shadow's nibbles (0x0E | 0x07: 0x0F)
   and add nothing there. */
static unsigned char masks[48];

static void plain(unsigned char on)
{
    unsigned char k, v;
    for (k = 0; k < 48; k += 3) {
        if (on) {
            masks[k] = blit_code_masks[k];
            masks[k + 2] = v = blit_code_masks[k + 2];
            blit_code_masks[k] |= v | (v >> 1);
            blit_code_masks[k + 2] = 0;
        } else {
            blit_code_masks[k] = masks[k];
            blit_code_masks[k + 2] = masks[k + 2];
        }
    }
}

/* The glyph at x, VRAM row `row` of `page`: glyph_blit with the ink (and its shadow but in the entry). */
static void blit(unsigned int index, unsigned int x, unsigned char row, unsigned char page, unsigned char ink)
{
    unsigned char n = (x & 1) ? 9 : 8;
    if ((x >> 1) + n > 128)
        n = 128 - (x >> 1);
    vdp_wait();
    data_bank(FONT_BANK + (index >> 7));
    blit_src = (const unsigned char *)(DATA_WINDOW + ((index & 127) << 7) + 2 + ((x & 1) ? CODES_PARITY : 0));
    blit_addr = ((unsigned int)row << 7) + (x >> 1);
    blit_n = n;
    blit_ink = ink;
    blit_page = page << 1;
    glyph_blit();
}

/* A glyph centred in the cell whose box (16 x 16, a pixel left of and above the cell) starts at (x, y). */
static void cell_glyph(unsigned int index, unsigned int x, unsigned int y)
{
    int left = ((int)15 - glyph_width(index)) >> 1;
    blit(index, x + 1 + left, (unsigned char)(y + 1 - NAMES_GLYPH_TOP), SHOWN, NAMES_INK);
}

/* The reading head's box (the cursor's: its colour inside, else gray): white top and left, dark bottom and right. */
static void box(unsigned int x, unsigned int y, unsigned char inside)
{
    y += SHOWN_Y;
    vdp_lmmv(x + 1, y + 1, 14, 14, inside);
    vdp_lmmv(x, y, 15, 1, NAMES_WHITE);
    vdp_lmmv(x, y + 1, 1, 15, NAMES_WHITE);
    vdp_lmmv(x + 15, y, 1, 16, NAMES_DARK);
    vdp_lmmv(x + 1, y + 15, 14, 1, NAMES_DARK);
}

/* One of msx_names.RECTS over the shown page. */
static void rect(unsigned char k)
{
    const unsigned char *d = (const unsigned char *)header()[H_RECTS] + 3 * k;
    const unsigned char *p = (const unsigned char *)(d[1] | d[2] << 8);
    unsigned long at;
    unsigned char nbytes, rows;
    data_bank(NAMES_BANK + d[0]);
    at = ((unsigned long)(SHOWN_Y + (p[1] | p[2] << 8)) << 7) + p[0];
    nbytes = p[3];
    rows = p[4];
    p += 5;
    vdp_wait();
    while (rows--) {
        vdp_fast_write(at, p, nbytes);
        p += nbytes;
        at += 128;
    }
}

static unsigned char mode, top, row, side, place, cursors, who_now;
static unsigned char fresh;             /* the name is still the one the entry began with (MesenCE, 2026-12-15) */
static signed char column;             /* -1: the tables' labels, COLUMNS: the buttons */
static unsigned int name[PLACES];      /* story font indices, END: empty */
static signed char drawn_row = -1, drawn_column;
static unsigned char drawn_place = 0xFF, drawn_button = 0xFF, drawn_label[3];

static unsigned char reading(unsigned char r, unsigned char c)
{
    unsigned char k = r + top;
    return mode == 0 && c == 0 && (((const unsigned char *)header()[H_READINGS])[k >> 3] >> (k & 7) & 1);
}

static unsigned int cell_index(unsigned char r, unsigned char c)
{
    unsigned char h = mode == 0 ? H_KANJI : mode == 1 ? H_HIRAGANA : H_KATAKANA;
    unsigned int k = r + (mode == 0 ? top : 0);
    k = (k << 3) + (k << 1) + c;        /* x 10 without SDCC's multiplication (bank 0) */
    return ((const unsigned int *)header()[h])[k];
}

static void cell(unsigned char r, unsigned char c, unsigned char lit)
{
    unsigned int x = NAMES_GRID_X - 1 + ((unsigned int)c << 4), y = NAMES_GRID_Y - 1 + ((unsigned int)r << 4);
    unsigned int index = cell_index(r, c);
    vdp_lmmm(x, KEPT_Y + y, x, SHOWN_Y + y, 16, 16);
    if (lit)
        box(x, y, NAMES_CURSOR);
    else if (reading(r, c))
        box(x, y, NAMES_GRAY);
    if (index != NAMES_SPACE)
        cell_glyph(index, x, y);
}

/* Keys pressed while the screen is being drawn go into a queue (2026-12-15: a press of 7 frames during the
   kanji table's scrolling was lost), taken one by one after. */
static unsigned char queue[8], queued, queue_head;

static void poll(void)
{
    unsigned char e = profile_input();
    if (e && queued < sizeof queue) {
        queue[(queue_head + queued) & 7] = e;
        queued++;
    }
}

static unsigned char steps;              /* how many times next_keys's keys move (a held direction's repeats) */
static unsigned char dirty;             /* the table is to be drawn again once the keys are taken */

static unsigned char next_keys(void)
{
    unsigned char e;
    poll();
    steps = 1;
    if (!queued) {
        e = profile_repeat(&steps);     /* a direction held moves again (never queued), as often as is due */
        if (!steps)
            steps = 1;
        return e;
    }
    e = queue[queue_head];
    queue_head = (queue_head + 1) & 7;
    queued--;
    return e;
}

/* A row of the table: its band from the kept page (HMMM), then its glyph layer (msx_names.table_rows: the glyphs
   and the reading head's box, 0 clear) written into one of two bands of page 2 and laid over it (TIMP). The CPU
   writes the next row's layer into the other band while the VDP lays this one. */
static unsigned char band;

/* Lines [first, first + lines) of a row's band at x (width): the kept page's, then the layer over them. */
static void lay(unsigned int x, unsigned int width, unsigned int by, unsigned int y, unsigned char first,
                unsigned char lines)
{
    vdp_hmmm(x, KEPT_Y + y + first, x, SHOWN_Y + y + first, width, lines);
    vdp_lmmm_op(x, by + first, x, SHOWN_Y + y + first, width, lines, VDP_TIMP);
}

#define BAND_RIGHT (NAMES_BAND_X + 2 * NAMES_BAND_BYTES)
#define PROMPT_WIDTH (NAMES_PROMPT_RIGHT - NAMES_PROMPT_LEFT)

/* around: only what the prompt leaves to be seen of the row: beside it, above and below it. */
static void table_row(unsigned char r, unsigned char around)
{
    unsigned int y = NAMES_GRID_Y - 1 + ((unsigned int)r << 4), by = BAND_Y + ((unsigned int)band << 4);
    unsigned int k = r + (mode == 0 ? top : mode == 1 ? NAMES_KANJI_ROWS : NAMES_KANJI_ROWS + NAMES_ROWS);
    unsigned int bank = NAMES_BANK + NAMES_ROWS_BANK;
    const unsigned char *p;
    unsigned char line;
    while (k >= NAMES_ROWS_PER_BANK) {  /* no division in a code bank */
        k -= NAMES_ROWS_PER_BANK;
        bank++;
    }
    data_bank(bank);
    for (p = (const unsigned char *)DATA_WINDOW; k; k--)
        p += 16 * NAMES_BAND_BYTES;
    for (line = 0; line < 16; line++, p += NAMES_BAND_BYTES)
        vdp_fast_write(((unsigned long)(by + line) << 7) + (NAMES_BAND_X >> 1), p, NAMES_BAND_BYTES);
    if (around) {
        lay(NAMES_BAND_X, NAMES_PROMPT_LEFT - NAMES_BAND_X, by, y, 0, 16);
        lay(NAMES_PROMPT_RIGHT, BAND_RIGHT - NAMES_PROMPT_RIGHT, by, y, 0, 16);
        if (y < NAMES_PROMPT_TOP)
            lay(NAMES_PROMPT_LEFT, PROMPT_WIDTH, by, y, 0, y + 16 <= NAMES_PROMPT_TOP ? 16 : NAMES_PROMPT_TOP - y);
        if (y + 16 > NAMES_PROMPT_BOTTOM) {
            line = y >= NAMES_PROMPT_BOTTOM ? 0 : NAMES_PROMPT_BOTTOM - y;
            lay(NAMES_PROMPT_LEFT, PROMPT_WIDTH, by, y, line, 16 - line);
        }
    } else
        lay(NAMES_BAND_X, 2 * NAMES_BAND_BYTES, by, y, 0, 16);
    band ^= 1;
    if (drawn_row == (signed char)r)
        drawn_row = -1;                 /* the cursor is drawn again */
    poll();
}

/* What the prompt does not cover: the rows above and below it, and the parts of those under it beside it. */
static void table_around_prompt(void)
{
    unsigned char r;
    for (r = 0; r < NAMES_ROWS; r++)
        table_row(r, r >= prompt_rows[0] && r <= prompt_rows[1]);
}

static void table(void)
{
    unsigned char r;
    for (r = 0; r < NAMES_ROWS; r++)
        table_row(r, 0);
}

static void place_draw(unsigned char p)
{
    unsigned int x = NAMES_NAME_X - 1 + ((unsigned int)p << 4), y = NAMES_NAME_Y - 1;
    unsigned int index = name[p] == END ? NAMES_PLACEHOLDER : name[p];
    vdp_lmmm(x, KEPT_Y + y, x, SHOWN_Y + y, 16, 16);
    if (p == drawn_place)
        vdp_lmmv(x, SHOWN_Y + y, 16, 16, NAMES_CURSOR);
    if (index != NAMES_SPACE)
        cell_glyph(index, x, y);
}

static void name_draw(void)
{
    unsigned char p;
    for (p = 0; p < PLACES; p++) {
        place_draw(p);
        poll();
    }
}

static void arrows(void)
{
    rect(mode ? NAMES_RECT_ARROWS_KANA_UP : NAMES_RECT_ARROWS_KANJI_UP);
    rect(mode ? NAMES_RECT_ARROWS_KANA_DOWN : NAMES_RECT_ARROWS_KANJI_DOWN);
}

/* The cursors and the states of the labels and the buttons where they are now (none without `cursors`). */
static void cursor_update(void)
{
    unsigned char on_table = cursors && column >= 0 && column < COLUMNS, m, state, b, p;
    if (drawn_row >= 0 && (!on_table || drawn_row != (signed char)row || drawn_column != column)) {
        cell(drawn_row, drawn_column, 0);
        drawn_row = -1;
    }
    if (on_table && drawn_row < 0) {
        cell(row, column, 1);
        drawn_row = row;
        drawn_column = column;
    }
    p = cursors ? place : 0xFF;
    if (p != drawn_place) {
        b = drawn_place;
        drawn_place = p;
        if (b != 0xFF)
            place_draw(b);
        if (p != 0xFF)
            place_draw(p);
    }
    for (m = 0; m < 3; m++) {
        state = m != mode ? 0 : cursors && column < 0 ? 2 : 1;
        if (state != drawn_label[m]) {
            rect(NAMES_RECT_MODE_NORMAL_0 + 3 * m + state);
            drawn_label[m] = state;
        }
    }
    b = cursors && column == COLUMNS ? side : 0xFF;
    if (b != drawn_button) {
        if (drawn_button != 0xFF)
            rect(NAMES_RECT_BUTTON_NORMAL_0 + 2 * drawn_button);
        if (b != 0xFF)
            rect(NAMES_RECT_BUTTON_NORMAL_0 + 2 * b + 1);
        drawn_button = b;
    }
}

/* ---- The entry ----------------------------------------------------------------------------------------------- */

/* Types a glyph with the source's decision sound; a full name takes no more (0). The first glyph typed over the name
   the entry began with replaces all of it (the source: "真理" and a glyph give that glyph alone). */
static unsigned char put(unsigned int index)
{
    unsigned char k;
    if (fresh) {
        fresh = 0;
        for (k = 1; k < PLACES; k++)
            if (name[k] != END) {
                name[k] = END;
                place_draw(k);
            }
    }
    if (name[PLACES - 1] != END)
        return 0;
    name[place] = index;
    place_draw(place);
    if (place + 1 < PLACES)
        place++;
    sound_play(SFX_MENU_DECIDE);
    return 1;
}

/* Removes a glyph with the source's switch sound; nothing to remove is silent, and so is the name the entry began
   with (the source keeps it). */
static void back(void)
{
    if (fresh)
        return;
    if (name[place] == END && place)
        place--;
    if (name[place] == END)
        return;
    name[place] = END;
    place_draw(place);
    sound_play(SFX_MENU_SWITCH);
}

static void set_mode(unsigned char m)
{
    unsigned char old = mode;
    /* stored first: SDCC 4.5 compiled "if (m == mode) return; mode = m;" into a compare that left m - mode in A and
       stored that (hiragana to katakana gave hiragana again, 2026-12-15) */
    mode = m;
    if (old == m)
        return;
    top = 0;
    cursor_update();                    /* the labels */
    arrows();
    dirty = 1;
}

static void palette(void)
{
    const unsigned char *p = (const unsigned char *)header()[H_PALETTE];
    unsigned char e;
    for (e = 0; e < 16; e++, p += 2)
        vdp_palette_entry(e, p[0], p[1]);
}

static void load(void)
{
    unsigned char page;
    for (page = SHOWN; page <= KEPT; page += KEPT - SHOWN) {
        unsigned long at = (unsigned long)page << 15;
        data_bank(NAMES_BANK + NAMES_PICTURE);
        vdp_fast_write(at, (const unsigned char *)DATA_WINDOW, BANK_BYTES);
        data_bank(NAMES_BANK + NAMES_PICTURE + 1);
        vdp_fast_write(at + BANK_BYTES, (const unsigned char *)DATA_WINDOW, PICTURE_BYTES - BANK_BYTES);
    }
}

/* One person's entry, its prompt from `show`: returns the frame of its end. */
static unsigned int edit(unsigned char who, unsigned int show)
{
    unsigned int t, ended;
    unsigned char pulse[3 * NAMES_PULSE_STEPS], step = 0, wait, k, p, end, prompt = 1;
    const unsigned char *source = (const unsigned char *)header()[H_PULSE];
    for (k = 0; k < 3 * NAMES_PULSE_STEPS; k++)
        pulse[k] = source[k];
    who_now = who;
    for (k = 0; k < PLACES; k++)
        name[k] = END;
    for (k = 0; k < PLACES && text_names[who][k] != END; k++)
        name[k] = text_names[who][k];
    place = row = side = 0;
    column = 0;
    cursors = 1;
    fresh = 1;
    /* The table's rows under the prompt are drawn when it goes. The heroine's: her name and the cursors first, the
       prompt on its frame, then the rows around it when the hero's table was another (the source has them all by
       its prompt's third frame; the MSX's rows take two frames each). */
    k = mode || top;
    mode = top = 0;
    if (who) {
        rect(NAMES_RECT_PERSON_NONE);   /* the label goes into the prompt */
        if (k) {
            cursor_update();            /* the labels */
            arrows();
        }
    } else
        table_around_prompt();
    name_draw();
    cursor_update();
    if (who)
        until(show);
    rect(NAMES_RECT_PROMPT_0 + who);
    vdp_wait();
    if (!who) {
        until(show);
        vdp_show_page(SHOWN);
        palette();
    } else if (k) {
        table_around_prompt();
        cursor_update();
    }
    wait = NAMES_PULSE_DELAY;
    t = show;
    for (;;) {
        until(++t);                     /* a frame each, caught up after a slow one: the pulse keeps time */
        if (!--wait) {
            vdp_palette_entry(NAMES_CURSOR, pulse[3 * step], pulse[3 * step + 1]);
            wait = pulse[3 * step + 2];
            if (++step == NAMES_PULSE_STEPS)
                step = 0;
        }
        if (prompt) {
            if ((int)(t - (show + PROFILE_PROMPT - 1)) < 0)
                continue;
            prompt = 0;
            for (k = prompt_rows[0]; k <= prompt_rows[1]; k++)
                table_row(k, 0);
            rect(NAMES_RECT_PERSON_0 + who);
            cursor_update();
            profile_waits++;
            profile_input_hold();           /* a button held over the prompt does not count */
            queued = 0;
            continue;
        }
        p = next_keys();
        do {                            /* a held direction's moves due (the table drawn once after them) */
        end = (p & PROFILE_FINISH) != 0;
        if (!end && (p & PROFILE_BACK))
            back();
        if (end)
            ;
        else if (column < 0) {          /* the tables' labels */
            if ((p & PROFILE_UP) && side) {
                side--;
                set_mode(side);
            } else if ((p & PROFILE_DOWN) && side < 2) {
                side++;
                set_mode(side);
            } else if (p & (PROFILE_RIGHT | PROFILE_DECIDE))
                column = 0;
        } else if (column == COLUMNS) { /* the buttons */
            if ((p & PROFILE_UP) && side)
                side--;
            else if ((p & PROFILE_DOWN) && side < B_END)
                side++;
            else if (p & PROFILE_LEFT) {
                column = COLUMNS - 1;
                row = button_grid_row[side];
            } else if (p & PROFILE_DECIDE) {
                if (side == B_SPACE) {
                    if (!put(NAMES_SPACE))
                        side = B_END;
                } else if (side == B_BACK)
                    back();
                else if (side == B_CLEAR) {
                    fresh = 0;
                    for (k = 0; k < PLACES; k++)
                        name[k] = END;
                    place = 0;
                    name_draw();
                    sound_play(SFX_MENU_SWITCH);    /* even for an empty name (the source's) */
                    column = 0;
                    row = 0;
                    if (top) {
                        top = 0;
                        dirty = 1;
                    }
                } else
                    end = 1;
            }
        } else {                        /* the table */
            if (p & PROFILE_UP) {
                if (row)
                    row--;
                else if (mode == 0 && top) {
                    top--;
                    dirty = 1;
                }
            } else if (p & PROFILE_DOWN) {
                if (row + 1 < NAMES_ROWS)
                    row++;
                else if (mode == 0 && top + NAMES_ROWS < NAMES_KANJI_ROWS) {
                    top++;
                    dirty = 1;
                }
            } else if (p & PROFILE_LEFT) {
                if (column)
                    column--;
                else {
                    column = -1;
                    side = mode;
                }
            } else if (p & PROFILE_RIGHT) {
                if (column + 1 < COLUMNS)
                    column++;
                else {
                    column = COLUMNS;
                    side = button_for_row[row];
                }
            } else if (p & PROFILE_DECIDE) {
                if (!put(cell_index(row, column))) {
                    column = COLUMNS;   /* a full name: the source moves to "end", silently */
                    side = B_END;
                }
            }
        }
        } while (!end && --steps);
        if (dirty) {
            dirty = 0;
            table();
        }
        if (end) {
            ended = now();
            if (name[0] != END)
                sound_play(SFX_MENU_DECIDE);
            break;
        }
        cursor_update();
    }
    /* the glyphs in order: an empty name is the default's */
    {
        unsigned int codes[PLACES];
        p = 0;
        for (k = 0; k < PLACES; k++)
            if (name[k] != END)
                codes[p++] = code_of(name[k]);
        for (k = p; k < PLACES; k++)
            codes[k] = END;
        if (!p || !set_name(who, codes))
            set_name(who, defaults[who]);
    }
    return ended;
}

unsigned int names_entry(unsigned int pressed) __banked
{
    unsigned int ended;
    plain(1);
    load();
    mode = top = 0;
    drawn_row = -1;
    drawn_place = drawn_button = 0xFF;
    drawn_label[0] = drawn_label[1] = drawn_label[2] = 0;   /* the screen's: normal */
    ended = edit(0, pressed + PROFILE_ENTRY);
    ended = edit(1, ended + PROFILE_NEXT_PERSON);
    plain(0);
    until(ended + PROFILE_ENTRY_CLEAR - 1);
    cursors = 0;
    vdp_show_page(0);
    return ended;
}

/* ---- The name check ------------------------------------------------------------------------------------------ */

void names_check(unsigned char page) __banked
{
    unsigned char who, k, nbytes, rows;
    unsigned int pen, index;
    const unsigned char *p;
    for (who = 0; who < 2; who++) {
        pen = name_pens[who];
        for (k = 0; k < PLACES && (index = text_names[who][k]) != END; k++) {
            blit(index, pen, name_rows[who], page, PROFILE_NAME_INK);
            pen += glyph_width(index) + 2;
        }
        /* the strip after the name, from the tile after it: into page 2, then over the page (TIMP: 0 clear) */
        data_bank((unsigned char)(PROFILE_BANK + PROFILE_TABLES));
        p = (const unsigned char *)(DATA_WINDOW + suffixes[who]);
        nbytes = p[0];
        rows = p[1];
        p += 2;
        vdp_wait();
        for (k = 0; k < rows; k++, p += nbytes)
            vdp_fast_write(((unsigned long)(STRIP_Y + 16 * who + k) << 7), p, nbytes);
        pen = (pen + 7) & ~7;
        vdp_lmmm_op(0, STRIP_Y + 16 * who, pen, ((unsigned int)page << 8) + suffix_rows[who], 2 * nbytes, rows,
                    VDP_TIMP);
    }
    vdp_wait();
}

#else

unsigned int name_codes[2][6];

#endif
