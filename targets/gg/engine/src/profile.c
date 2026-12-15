/* Game Gear runtime: the bookmark, name check and name entry screens (docs/gg.md).
 *
 * converter/gg/gg_profile.py packs the screens: a tile pool, 360 cells per
 * screen (pool index, bit 15 = palette 1), every CRAM the screens use and the
 * name entry's data. Every window cell has its own VRAM tile (1-360, as in
 * text.c). A screen change lists the cells that differ (upload.s find_changes,
 * about half a frame) and uploads them until the display nears its end, at a
 * rate the VDP accepts during the display. A change made after a frame's tick()
 * starts uploading in the next one.
 *
 * The name check and the name entry compose their cells as they upload them
 * (gg_names.py): the screen's tile from the pack, then the strips around the
 * names (name check) or the boxes of the labels, places and cursors (name
 * entry), then the glyphs of the ink bitmap (text.c's, free before the text) with
 * the text's shadow (draw.s compose_cell): the names in slot 13 on the name
 * check, white on the name entry. A change of those marks the cells it reaches
 * as not shown, so the next scan uploads them.
 *
 * This file is code and constants in bank 2, which main.c maps into slot 1
 * (gg_rom.PROFILE_SOURCES): it reads its data through slot 2 only and calls
 * nothing that maps slot 1.
 *
 * The screens follow the source's frames after the title's black frame (layout.h:
 * PROFILE_* from gg_profile.FRAMES): bookmarks; a choice cuts to black, the pension
 * fades in, the text appears; "start" clears the text, the pension fades out and the
 * story follows; "change the names" clears the text, shows the name entry for both
 * people, then the name check again. A bookmark that holds a save (save.c) brings its
 * names, and "start" asks where to read from: "go on" fades the pension out and the
 * story goes on at the saved page, "from the beginning" goes on as "start".
 *
 * The story's culprit entry (profile_culprit, called by text.c with bank 2 mapped into slot 1) is the
 * name entry with the hiragana table only, drawn while the colors are black and shown on the source's
 * frame; "end" returns the source's answer and stored name (culprit.c, shared with the Mega Drive)
 * for the story to branch on and print. It leaves the screen black, the ink
 * clear and the window's name table on the cells' own tiles, as text.c had them.
 */
#include "layout.h"
#include "text.h"
#include "profile.h"
#include "sound.h"
#include "culprit.h"
#include "save.h"
#include <string.h>

__sfr __at 0xBF vdp_control;
__sfr __at 0xBE vdp_data;
__sfr __at 0xDC pad_port;
__sfr __at 0x00 start_port;
__sfr __at 0x7E vcount_port;

#define CELLS 360
#define COLUMNS 20
#define WINDOW_ROW 3
#define WINDOW_COLUMN 6
#define FIRST_SLOT 1
#define STEP_STOP 0x98                  /* step() starts no cell from this display line (VBlank at $C0) */
#define ARROW_TILE 443                  /* VRAM tiles 443-446: the arrows' sprite patterns (from $2000) */
#define BARE_TILE 401                   /* VRAM tiles 401-404: the culprit's name place without its box */

enum { BOOKMARK_0, BOOKMARK_1, BOOKMARK_2, PENSION, START_ON, START_OFF, RENAME_ON, RENAME_OFF,
       ENTRY_HERO, ENTRY_HEROINE, PROMPT_HERO, PROMPT_HEROINE, NAMED,         /* NAMED: START_ON.. with the default names */
       ENTRY_CULPRIT = NAMED + 4, CONTINUE_ON, CONTINUE_OFF, RESTART_ON, RESTART_OFF };
enum { HERO, HEROINE, CULPRIT };                /* whose name is entered */
enum { PLAIN, CHECK, ENTRY };          /* how the cells are composed */
enum { GREEN = 12, GRAY = 13, DARK = 14, WHITE = 15 };
enum { UP = 0x01, DOWN = 0x02, LEFT = 0x04, RIGHT = 0x08, ONE = 0x10, TWO = 0x20, START = 0x80 };
#define MODES 0xFF                      /* the cursor's column on the tables' labels */
#define BUTTONS 10                      /* ... and on the buttons */
#define END 0xFFFF
#define NAME_MAX 6

extern volatile unsigned int vblank_count;
extern unsigned int text_input_at;              /* text.c: the input the text's fades are timed from */

/* draw.s */
extern const unsigned char *draw_src, *cp_bg;
extern unsigned char *draw_dst, *cp_ink, *cp_out;
extern unsigned char draw_shift, draw_bytes, cp_flags, cp_select;
void draw_rows(void);
void compose_cell(void);

unsigned int profile_shown[CELLS];              /* pool index | palette << 15 of every cell; 0xFFFF unknown */
unsigned int profile_changes[CELLS];            /* cells that differ from the target, in screen order */
unsigned int profile_pending;                   /* cells of the last change still to upload (verification) */
unsigned char profile_screen;                   /* screen shown or being shown (verification) */
unsigned int profile_culprit_frame;             /* the frame the culprit's entry was called on (verification) */
unsigned char profile_pressed;                  /* buttons newly pressed in the last frame */
static const unsigned int *target;              /* the target screen's cells in slot 2 */
static unsigned char target_bank;
static unsigned int change_count, change_next;
static const unsigned char row_of[CELLS] = PROFILE_CELL_ROWS;
static const unsigned char screen_banks[] = PROFILE_SCREEN_BANKS;
static const unsigned int screen_addresses[] = PROFILE_SCREEN_ADDRESSES;
static unsigned char pad_before, pressed_since;
/* A direction held in a name entry repeats as the source's (MesenCE): a move as it goes down, the next REPEAT_FIRST
   frames after, then one every REPEAT_NEXT frames. poll() counts the moves due (also during long work: the table's
   scrolling), tick() hands them all out at once (profile_repeats of repeat_keys, before the frame's new presses);
   repeat_on only in the entries (the menus do not repeat). */
#define REPEAT_FIRST 10
#define REPEAT_NEXT 5
#define DIRECTIONS (UP | DOWN | LEFT | RIGHT)
static unsigned char repeat_on, repeat_count, repeat_keys, profile_repeats;
static unsigned int repeat_at;
/* The name is still the one the entry began with: the source's first glyph typed replaces all of it and "back" keeps
   it ("真理" and a glyph give that glyph alone; MesenCE). */
static unsigned char fresh;
static unsigned char compose_mode;
static unsigned char blank;                     /* the display is off: step() uploads everything at once */
static unsigned char composed[32];

/* ---- Data through slot 2 ---------------------------------------------------- */

static void map(unsigned char bank)
{
    *(volatile unsigned char *)0xFFFF = bank;
}

static const unsigned char *data(unsigned int offset)
{
    map(PROFILE_BANK + PROFILE_DATA_BANK);
    return (const unsigned char *)(PROFILE_DATA + offset);
}

static const unsigned char *font_record(unsigned int index)
{
    map(FONT_BANK + (index >> 9));
    return (const unsigned char *)(0x8000 + ((index & 511) << 5));
}

static unsigned char font_width(unsigned int index)
{
    return font_record(index)[0] & 0x3F;
}

static unsigned int power_on_frame(void)
{
    return vblank_count + BOOT_FRAME_OFFSET;
}

static void cram(unsigned char index)
{
    const unsigned char *p;
    unsigned char k;
    map(PROFILE_BANK);
    p = (const unsigned char *)0x8000 + (index << 6);
    __asm__("di");
    vdp_control = 0x00;
    vdp_control = 0xC0;
    for (k = 0; k < 64; k++) vdp_data = *p++;
    __asm__("ei");
}

static void display(unsigned char on)
{
    __asm__("di");
    vdp_control = on ? 0xE0 : 0xA0;
    vdp_control = 0x81;
    __asm__("ei");
}

/* ---- Screens and their upload ------------------------------------------------- */

static void show(unsigned char screen)
{
    target_bank = PROFILE_BANK + screen_banks[screen];
    target = (const unsigned int *)screen_addresses[screen];
    map(target_bank);
    change_next = 0;
    change_count = find_changes(target);
    profile_pending = change_count;
    profile_screen = screen;
}

/* Scan the target screen again (after cells were marked as not shown). */
static void rescan(void)
{
    show(profile_screen);
}

/* Cells reaching the pixels x0-x1, y0-y1 and the shadow right and below them are shown again. */
static void dirty(unsigned char x0, unsigned char y0, unsigned char x1, unsigned char y1)
{
    unsigned char r, c, c0 = x0 >> 3, c1 = (x1 < 159 ? x1 + 1 : x1) >> 3, r1 = (y1 < 143 ? y1 + 1 : y1) >> 3;
    for (r = y0 >> 3; r <= r1; r++)
        for (c = c0; c <= c1; c++) profile_shown[(r << 4) + (r << 2) + c] = 0xFFFF;
}

/* Boxes (name entry): white top and left edges, dark bottom and right ones, a fill or none. */
struct box { unsigned char x0, y0, x1, y1, fill; };
#define MAX_BOXES 18
static struct box boxes[MAX_BOXES];
static unsigned char box_count;
static unsigned char boxed[CELLS / 8];          /* the cells the boxes reach */
static const unsigned char bit_of[8] = {0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01};

/* overlay.s */
extern unsigned char ov_masks[24];
extern const unsigned char *sc_text;
extern unsigned int sc_shadow;
extern unsigned char sc_stride, sc_first, sc_rows, sc_c, sc_cy;
void overlay_cell(void);
void strip_apply(void);
void strips_cell(void);
unsigned char ink_near(void);
extern unsigned int uc_cell, uc_want;
extern unsigned char uc_pool_bank, uc_data_bank;
void upload_cell(void);
void check_cell(void);
void name_row(unsigned int address, unsigned int slot);
void ink_tiles(unsigned int slot, const unsigned char *ink);
extern unsigned char ink_count;
extern unsigned int ov_slot;
void ov_tile(void);
void upload_ink_tile(const unsigned char *ink);

/* The boxes are 16 x 16 on tile columns (the name's place, the reading heads, the table's cursor): the masks
 * of their 4 tiles (gg_names.quadrant_masks, green then gray), the last box over the cell covering. */
static const unsigned char quadrants[192] = ENTRY_QUADRANTS;

static unsigned char box_masks(unsigned char cx, unsigned char cy)
{
    const struct box *b = boxes + box_count;
    unsigned char k;
    for (k = box_count; k; k--) {
        b--;
        if (cx >= b->x0 && cx <= b->x1 && cy >= b->y0 && cy <= b->y1) {
            unsigned char q = (cy > b->y0 ? 2 : 0) + (cx > b->x0 ? 1 : 0);
            memcpy(ov_masks, quadrants + (b->fill == GRAY ? 96 : 0) + 24 * q, 24);
            return 1;
        }
    }
    return 0;
}

/* Strips around the names (name check): the source's 2bpp strips, text white and outline dark, stored
 * from a tile column (gg_profile.strip_planes): the strips before the names, then the ones after them. */
struct strip {
    unsigned char column, end, y, tiles;        /* tile columns column..end - 1, lines y..y + 15 */
    const unsigned char *text;                  /* its first text byte in slot 2 (PROFILE_DATA_BANK) */
    unsigned int shadow;                        /* from a text byte to its outline byte */
};
struct strip strips[4];                         /* overlay.s strips_cell reads them */
static const unsigned char strip_tiles[4] = CHECK_STRIP_TILES;
static const unsigned char strip_widths[4] = CHECK_STRIP_WIDTHS;
static const unsigned char strip_ink[4] = CHECK_STRIP_INK;
static const unsigned int strip_data[4] = {PROFILE_DATA_GUEST, PROFILE_DATA_GUEST_SUFFIX, PROFILE_DATA_COMPANION,
                                           PROFILE_DATA_COMPANION_SUFFIX};

/* Whether the ink or its shadow reaches the cell (r, c) (overlay.s ink_near). */
static unsigned char inked(unsigned char r, unsigned char c)
{
    cp_ink = &ink[r << 3][c];
    cp_flags = (c ? 1 : 0) | (r ? 2 : 0);
    return ink_near();
}

static unsigned char popup;             /* the prompt shows over the table: nothing is drawn on its frame */
static unsigned char overlaid[CELLS / 8];       /* name check: the cells the strips and the names reach */

/* Mark the cells of tile rows r0-r1, columns c0-c1 as reached by the name check's strips or names and not
 * shown. */
static void overlay_cells(unsigned char r0, unsigned char r1, unsigned char c0, unsigned char c1)
{
    unsigned char r, c;
    if (c1 >= COLUMNS) c1 = COLUMNS - 1;
    if (r1 >= CELLS / COLUMNS) r1 = CELLS / COLUMNS - 1;
    for (r = r0; r <= r1; r++)
        for (c = c0; c <= c1; c++) {
            unsigned int cell = (r << 4) + (r << 2) + c;
            overlaid[cell >> 3] |= bit_of[cell & 7];
            profile_shown[cell] = 0xFFFF;
        }
}

static unsigned char in_popup(unsigned char r, unsigned char c)
{
    return popup && r >= ENTRY_POPUP_TOP && r <= ENTRY_POPUP_BOTTOM && c >= ENTRY_POPUP_LEFT && c <= ENTRY_POPUP_RIGHT;
}

/* The name entry's table (tile rows 4-15) is drawn by the table's own code (below), not by step(). */
#define TABLE_FIRST_ROW (ENTRY_TABLE_Y / 8)
#define TABLE_TILE_ROWS (2 * ENTRY_ROWS_SHOWN)
static unsigned char table_row_of(unsigned char r)
{
    return r >= TABLE_FIRST_ROW && r < TABLE_FIRST_ROW + TABLE_TILE_ROWS;
}

/* Write the tile of cell (r, c) into VRAM tile `slot`, interrupts off: the screen's tile `want` from the pool,
 * with the strips or boxes and the ink over it (name check, name entry). On the name entry the screen is
 * black where there is ink, so a cell with ink and no box is the ink alone (upload_ink_tile). */
static void write_tile(unsigned int slot, unsigned char r, unsigned char c, unsigned int want)
{
    unsigned int index = want & 0x7FFF, address = slot << 5, cell = (r << 4) + (r << 2) + c;
    unsigned char masks = 0, ink_only = 0, inks = 0;
    const unsigned char *tile;
    map(PROFILE_BANK + PROFILE_POOL_BANK + (index >> 9));
    tile = (const unsigned char *)(0x8000 + ((index & 511) << 5));
    if (compose_mode == ENTRY && !in_popup(r, c)) {
        /* The screen has the labels' and the name's frames; the boxes are the filled ones. */
        if (boxed[cell >> 3] & bit_of[cell & 7]) masks = box_masks(c << 3, r << 3);
        if (table_row_of(r)) {
            if (!masks) ink_only = inked(r, c);
        } else if (!masks && r < ENTRY_MODE_Y / 8 && inked(r, c)) {   /* the name over its frame */
            memset(ov_masks, 0, sizeof(ov_masks));
            masks = 1;
        }
        if (masks) {
            ov_slot = slot;
            uc_want = want;
            sc_c = c;
            sc_cy = r << 3;
            ov_tile();
            return;
        }
    } else if (compose_mode == CHECK && (overlaid[cell >> 3] & bit_of[cell & 7])) {
        memcpy(composed, tile, 32);
        cp_out = composed;
        sc_c = c;
        sc_cy = r << 3;
        map(PROFILE_BANK + PROFILE_DATA_BANK);
        strips_cell();
        inks = inked(r, c);
        if (inks) memset(ov_masks, 0, sizeof(ov_masks));
        tile = composed;
    }
    if (masks || inks) {
        map(PROFILE_BANK + PROFILE_POOL_BANK + (index >> 9));
        cp_bg = tile;
        cp_ink = &ink[r << 3][c];
        cp_out = composed;
        cp_flags = (c ? 1 : 0) | (r ? 2 : 0);
        cp_select = compose_mode == CHECK ? 0xFF : 0;
        overlay_cell();
        tile = composed;
    }
    __asm__("di");
    vdp_control = address & 0xFF;
    vdp_control = 0x40 | (address >> 8);
    if (ink_only) upload_ink_tile(&ink[r << 3][c]);
    else upload_tile(tile);
    __asm__("ei");
}

static void write_name(unsigned char r, unsigned char c, unsigned int slot, unsigned int want)
{
    unsigned int address = 0x3800 + (((WINDOW_ROW + r) << 5) + WINDOW_COLUMN + c) * 2;
    __asm__("di");
    vdp_control = address & 0xFF;
    vdp_control = 0x40 | (address >> 8);
    vdp_data = slot & 0xFF;
    vdp_data = (slot >> 8) | ((want >> 12) & 0x08);
    __asm__("ei");
}

static unsigned int label_want(unsigned char r, unsigned char c, unsigned int want);

/* Upload a cell of the target screen (composed on the name check and the name entry). */
static void upload_one(unsigned int cell)
{
    unsigned int want;
    unsigned char row, column;
    map(target_bank);
    want = target[cell];
    profile_shown[cell] = want;
    uc_cell = cell;
    uc_want = want;
    if (compose_mode == PLAIN) {
        upload_cell();
        return;
    }
    row = row_of[cell];
    column = cell - (row << 4) - (row << 2);
    if (compose_mode == ENTRY && !(boxed[cell >> 3] & bit_of[cell & 7]) && !table_row_of(row) &&
        (row >= ENTRY_MODE_Y / 8 || !inked(row, column))) {
        /* the screen's own tile or a filled label's: no box, and no name over it */
        uc_want = label_want(row, column, want);
        upload_cell();
        return;
    }
    if (compose_mode == CHECK) {
        if (overlaid[cell >> 3] & bit_of[cell & 7]) {
            sc_c = column;
            sc_cy = row << 3;
            check_cell();
        } else {
            upload_cell();
        }
        return;
    }
    if (compose_mode != ENTRY || !table_row_of(row)) {
        write_tile(FIRST_SLOT + cell, row, column, want);
        write_name(row, column, FIRST_SLOT + cell, want);
    }
}

/* Upload the cells that differ from the target screen until the display nears its end (or a composed cell
 * took the frame past it); all of them while the display is off. */
static void step(void)
{
    unsigned char frame = (unsigned char)vblank_count;
    while (change_next < change_count) {
        unsigned int cell;
        unsigned char line = vcount_port;
        if (!blank && ((line >= STEP_STOP && line < 0xC0) || (unsigned char)vblank_count != frame)) break;
        cell = profile_changes[change_next++];
        if (compose_mode != PLAIN) {
            upload_one(cell);
            continue;
        }
        /* upload_one's plain case, without the call (the bookmarks and the pension) */
        map(target_bank);
        uc_want = profile_shown[cell] = target[cell];
        uc_cell = cell;
        upload_cell();
    }
    profile_pending = change_count - change_next;
}

/* ---- Frames ------------------------------------------------------------------- */

static unsigned char pulse_on, pulse_step, pulse_wait, sprites_due;
static const unsigned int pulse_words[] = ENTRY_PULSE_WORDS;
static const unsigned char pulse_frames[] = ENTRY_PULSE_FRAMES;
static unsigned char sprite_y[5], sprite_xt[8];

/* The cursor's green (slot 12 of both palettes), in VBlank. */
static void pulse(void)
{
    unsigned int word;
    if (!pulse_on || --pulse_wait) return;
    word = pulse_words[pulse_step];
    pulse_wait = pulse_frames[pulse_step];
    if (++pulse_step == ENTRY_PULSE_STEPS) pulse_step = 0;
    vdp_control = 2 * GREEN;
    vdp_control = 0xC0;
    vdp_data = word & 0xFF;
    vdp_data = word >> 8;
    vdp_control = 32 + 2 * GREEN;
    vdp_control = 0xC0;
    vdp_data = word & 0xFF;
    vdp_data = word >> 8;
}

static void sprites(void)
{
    unsigned char k;
    if (!sprites_due) return;
    sprites_due = 0;
    vdp_control = 0x00;
    vdp_control = 0x7F;                         /* $3F00: the sprites' Y */
    for (k = 0; k < 5; k++) vdp_data = sprite_y[k];
    vdp_control = 0x80;
    vdp_control = 0x7F;                         /* $3F80: X and pattern */
    for (k = 0; k < 8; k++) vdp_data = sprite_xt[k];
}

/* Buttons newly pressed since the last tick, also read during long work (the name entry's table). */
static void poll(void)
{
    unsigned char now = (~pad_port & 0x3F) | (~start_port & 0x80), edge = now & ~pad_before;
    pressed_since |= edge;
    pad_before = now;
    if (edge & DIRECTIONS) {
        repeat_at = vblank_count + REPEAT_FIRST;
        repeat_count = 0;
        repeat_keys = now & DIRECTIONS;
    } else if (now & DIRECTIONS) {
        while ((int)(vblank_count - repeat_at) >= 0 && repeat_count < 16) {
            repeat_count++;
            repeat_at += REPEAT_NEXT;
        }
        repeat_keys = now & DIRECTIONS;
    }
}

/* One frame: wait for VBlank, the cursor's color and the arrows, upload screen changes, read the buttons. */
static void tick(void)
{
    wait_vblank();
    pulse();
    sprites();
    step();
    poll();
    profile_pressed = pressed_since;
    pressed_since = 0;
    profile_repeats = 0;
    if (repeat_on && repeat_count) {
        profile_repeats = repeat_count;     /* all the moves due, taken before the frame's new presses */
        repeat_count = 0;
    }
}

/* Run frames until changes made now become visible on power-on frame `frame` (16 bits: the frames wrap every
 * 65,536, so `frame` is compared by its distance from now, as the culprit's entry may come at any time). */
static void until(unsigned int frame)
{
    while ((int)(frame - power_on_frame() - 1) > 0) tick();
}

static void settle(void)
{
    do tick(); while (change_next < change_count);
}

static void load(unsigned char screen)
{
    memset(profile_shown, 0xFF, sizeof(profile_shown));
    show(screen);
    settle();
}

/* ---- Glyphs into the ink ------------------------------------------------------ */

static void ink_glyph(unsigned int index, unsigned char x, unsigned char y)
{
    unsigned char xb = x >> 3;
    draw_src = font_record(index) + 2;
    draw_dst = &ink[y][xb];
    draw_shift = x & 7;
    draw_bytes = COLUMNS - xb > 3 ? 3 : COLUMNS - xb;
    draw_rows();
}

/* Clear the ink bytes of columns x0-x1 on lines y0-y1. */
static void ink_clear(unsigned char x0, unsigned char y0, unsigned char x1, unsigned char y1)
{
    unsigned char y, b0 = x0 >> 3, n = (x1 >> 3) - b0 + 1;
    for (y = y0; y <= y1; y++) memset(&ink[y][b0], 0, n);
}

static unsigned char name_width(const unsigned int *name)
{
    unsigned char w = 0;
    for (; *name != END; name++) w += font_width(*name) + 2;
    return w ? w - 2 : 0;
}

/* ---- The name check's names ----------------------------------------------------- */

static void place_strip(unsigned char k, unsigned char column, unsigned char y)
{
    struct strip *s = &strips[k];
    unsigned char tiles = strip_tiles[k];
    s->column = column;
    s->end = column + tiles;
    s->y = y;
    s->tiles = tiles;
    s->text = (const unsigned char *)PROFILE_DATA + strip_data[k];
    s->shadow = (unsigned int)tiles * CHECK_STRIP_ROWS;
}

/* Place the strips and names between the welcome and the menu (gg_names.check_places). */
static void check_names(void)
{
    unsigned char k, lines = 0, pitch, y, same[2], name_x[2], after_x[2];
    for (k = 0; k < 2; k++) {
        unsigned char before = 2 * k, after = 2 * k + 1, w = name_width(text_names[k]);
        unsigned char x = ((CHECK_LEFT + strip_widths[before] + 7) & ~7) + 1, end = x + w + 2;
        same[k] = ((end + 7) & ~7) + strip_ink[after] <= CHECK_RIGHT;
        if (!same[k]) {
            x = CHECK_INDENT;
            end = x + w + 2;
        }
        name_x[k] = x;
        after_x[k] = (end + 7) & ~7;
        lines += same[k] ? 1 : 2;
    }
    pitch = (CHECK_BOTTOM - CHECK_TOP - CHECK_STRIP_ROWS) / (lines - 1);
    if (pitch > CHECK_PITCH) pitch = CHECK_PITCH;
    y = CHECK_TOP + (CHECK_BOTTOM - CHECK_TOP - CHECK_STRIP_ROWS - pitch * (lines - 1)) / 2;
    memset(ink, 0, sizeof(ink));
    memset(overlaid, 0, sizeof(overlaid));
    for (k = 0; k < 2; k++) {
        const unsigned int *p;
        unsigned char x = name_x[k];
        place_strip(2 * k, CHECK_LEFT >> 3, y);
        overlay_cells(y >> 3, (y + CHECK_STRIP_ROWS - 1) >> 3, CHECK_LEFT >> 3, (CHECK_LEFT >> 3) + strip_tiles[2 * k] - 1);
        if (!same[k]) y += pitch;
        for (p = text_names[k]; *p != END; p++) {
            ink_glyph(*p, x, y + 1);
            x += font_width(*p) + 2;
        }
        /* The names and their shadow (rows y + 1 to y + 15, one column past them). */
        overlay_cells((y + 1) >> 3, (y + 15) >> 3, name_x[k] >> 3, x >> 3);
        place_strip(2 * k + 1, after_x[k] >> 3, y);
        overlay_cells(y >> 3, (y + CHECK_STRIP_ROWS - 1) >> 3, after_x[k] >> 3, (after_x[k] >> 3) + strip_tiles[2 * k + 1] - 1);
        y += pitch;
    }
}

/* The name check's first screen: with the default names as the converter drew them, or without names
 * (the runtime places them). */
static unsigned char check_first = NAMED;

/* Show the name check's text with the names (from the next tick). */
static void show_check(void)
{
    if (memcmp(text_names, text_default_names, sizeof(text_names))) {
        check_first = START_ON;
        check_names();
        compose_mode = CHECK;
    } else {
        check_first = NAMED;
        compose_mode = PLAIN;
    }
    show(check_first);
}

/* The pension alone: the composed cells go too. */
static void show_pension(void)
{
    unsigned int cell;
    if (compose_mode == CHECK)
        for (cell = 0; cell < CELLS; cell++)
            if (overlaid[cell >> 3] & bit_of[cell & 7]) profile_shown[cell] = 0xFFFF;
    if (compose_mode == ENTRY) memset(profile_shown, 0xFF, sizeof(profile_shown));
    compose_mode = PLAIN;
    popup = 0;
    show(PENSION);
}

/* ---- The name entry --------------------------------------------------------------- */

static const unsigned char mode_boxes[] = ENTRY_MODES_BOXES;
static const unsigned int mode_glyphs[] = ENTRY_MODES_GLYPHS;
static const unsigned char mode_x[] = ENTRY_MODES_X;
static const unsigned char button_boxes[] = ENTRY_BUTTONS_BOXES;
static const unsigned int button_glyphs[] = ENTRY_BUTTONS_GLYPHS;
static const unsigned char button_x[] = ENTRY_BUTTONS_X;
static const unsigned int table_offsets[3] = {PROFILE_DATA_KANJI, PROFILE_DATA_HIRAGANA, PROFILE_DATA_KATAKANA};
enum { BUTTON_SPACE, BUTTON_BACK, BUTTON_CLEAR, BUTTON_END };

static unsigned short entry_name[NAME_MAX];
static unsigned char place, mode, top, row, column, side, table_row, table_column;
static unsigned char culprit;                   /* the culprit's entry: hiragana only, no tables' labels */
static unsigned char cursors;                   /* the cursors show (not after the culprit's name ended) */

static unsigned char table_rows(void)
{
    return mode ? 9 : ENTRY_KANJI_ROWS;
}

static unsigned int cell_glyph(unsigned char r, unsigned char c)
{
    return ((const unsigned int *)data(table_offsets[mode]))[(unsigned int)(top + r) * 10 + c];
}

static unsigned char reading(unsigned char r)
{
    return mode == 0 && data(PROFILE_DATA_READINGS)[top + r];
}

static void add_box(unsigned char x0, unsigned char y0, unsigned char x1, unsigned char y1, unsigned char fill)
{
    struct box *b = &boxes[box_count++];
    unsigned char r, c;
    for (r = y0 >> 3; r <= y1 >> 3; r++)
        for (c = x0 >> 3; c <= x1 >> 3; c++) {
            unsigned int cell = (r << 4) + (r << 2) + c;
            boxed[cell >> 3] |= bit_of[cell & 7];
        }
    b->x0 = x0;
    b->y0 = y0;
    b->x1 = x1;
    b->y1 = y1;
    b->fill = fill;
}

static void build_boxes(void)
{
    unsigned char k;
    box_count = 0;
    memset(boxed, 0, sizeof(boxed));
    /* The labels' fills are the converter's tiles (label_want). */
    if (cursors) add_box(ENTRY_NAME_X + 16 * place, 0, ENTRY_NAME_X + 16 * place + 15, 15, GREEN);
    for (k = 0; k < ENTRY_ROWS_SHOWN; k++)
        if (reading(k)) add_box(0, ENTRY_TABLE_Y + 16 * k, 15, ENTRY_TABLE_Y + 16 * k + 15, GRAY);
    if (cursors && column < BUTTONS)
        add_box(16 * column, ENTRY_TABLE_Y + 16 * row, 16 * column + 15, ENTRY_TABLE_Y + 16 * row + 15, GREEN);
}

/* The table: its 6 rows show VRAM tiles of 7 row slots (the 6 rows' own and 40 after the screen's), screen
 * row r the slot (ring + r) % 7. Scrolling writes the new row into the spare slot, then the name table:
 * the other rows' tiles stay. */
#define RING 7
static unsigned char ring;

static unsigned char slot_of_row(unsigned char r)
{
    unsigned char k = ring + r;
    return k >= RING ? k - RING : k;
}

static unsigned int ring_tile(unsigned char k)
{
    return k < 6 ? FIRST_SLOT + TABLE_FIRST_ROW * COLUMNS + 40 * k : FIRST_SLOT + CELLS;
}

static unsigned int want_of(unsigned char tr, unsigned char c)
{
    map(target_bank);
    return target[(tr << 4) + (tr << 2) + c];
}

static void poll(void);

/* Screen row r's 2 x 20 tiles into row slot k. The table is black: a cell without a box is its ink alone
 * (overlay.s ink_tiles); the boxes and the prompt go through write_tile. */
static void write_table_row(unsigned char r, unsigned char k)
{
    unsigned char h, c, tr = TABLE_FIRST_ROW + 2 * r;
    unsigned int slot = ring_tile(k);
    for (h = 0; h < 2; h++, tr++, slot += COLUMNS) {
        unsigned int cell = (tr << 4) + (tr << 2);
        if (in_popup(tr, ENTRY_POPUP_LEFT)) {
            /* The prompt's lines (while it shows the ring is as the screen's own tiles): the ink beside it,
             * the screen's tiles under it. */
            ink_count = ENTRY_POPUP_LEFT;
            ink_tiles(slot, ink[tr << 3]);
            ink_count = COLUMNS - 1 - ENTRY_POPUP_RIGHT;
            ink_tiles(slot + ENTRY_POPUP_RIGHT + 1, ink[tr << 3] + ENTRY_POPUP_RIGHT + 1);
            for (c = ENTRY_POPUP_LEFT; c <= ENTRY_POPUP_RIGHT; c++) {
                map(target_bank);                       /* upload_cell maps the pool */
                uc_cell = cell + c;
                uc_want = target[cell + c];
                upload_cell();
            }
        } else {
            ink_count = COLUMNS;
            ink_tiles(slot, ink[tr << 3]);
        }
        for (c = 0; c < COLUMNS; c++, cell++)
            if ((boxed[cell >> 3] & bit_of[cell & 7]) && !in_popup(tr, c)) write_tile(slot + c, tr, c, want_of(tr, c));
        poll();
    }
}

/* The 2 x 2 tiles of the table's cell (r, tc). */
static void write_table_cell(unsigned char r, unsigned char tc)
{
    unsigned char h, i, tr = TABLE_FIRST_ROW + 2 * r;
    unsigned int slot = ring_tile(slot_of_row(r)) + 2 * tc;
    for (h = 0; h < 2; h++, tr++, slot += COLUMNS)
        for (i = 0; i < 2; i++) write_tile(slot + i, tr, 2 * tc + i, want_of(tr, 2 * tc + i));
}

static void write_table(void)
{
    unsigned char r;
    for (r = 0; r < ENTRY_ROWS_SHOWN; r++) write_table_row(r, slot_of_row(r));
}

/* The name table of the table's rows for the ring. */
static void table_names(void)
{
    unsigned char r, h;
    for (r = 0; r < ENTRY_ROWS_SHOWN; r++) {
        unsigned int slot = ring_tile(slot_of_row(r));
        for (h = 0; h < 2; h++, slot += COLUMNS)
            name_row(0x3800 + (((WINDOW_ROW + TABLE_FIRST_ROW + 2 * r + h) << 5) + WINDOW_COLUMN) * 2, slot);
    }
}

static void draw_place(unsigned char k)
{
    unsigned int glyph = entry_name[k] == END ? ENTRY_PLACEHOLDER : entry_name[k];
    unsigned char x = ENTRY_NAME_X + 16 * k;
    ink_clear(x, 1, x + 15, 14);
    ink_glyph(glyph, x + ((16 - font_width(glyph)) >> 1), 1);
    dirty(x, 0, x + 15, 15);
}

static void draw_labels(void)
{
    unsigned char k;
    if (!culprit)
        for (k = 0; k < sizeof(mode_glyphs) / 2; k++) ink_glyph(mode_glyphs[k], mode_x[k], ENTRY_MODE_Y + 1);
    for (k = 0; k < sizeof(button_glyphs) / 2; k++) ink_glyph(button_glyphs[k], button_x[k], (unsigned char)(ENTRY_BUTTON_Y + 1));
}

/* The arrows (2 sprites each, the arrow in columns 3-11) show when the table has rows above or below. */
static void arrows(void)
{
    unsigned char up = top > 0, down = top + ENTRY_ROWS_SHOWN < table_rows(), k;
    /* VDP coordinates: the window starts at (48, 24); sprites show one line below their Y. */
    for (k = 0; k < 2; k++) {
        sprite_y[k] = up ? 24 + ENTRY_ARROW_UP_Y - 1 : 0xE0;
        sprite_y[2 + k] = down ? 24 + ENTRY_ARROW_DOWN_Y - 1 : 0xE0;
        sprite_xt[2 * k] = sprite_xt[4 + 2 * k] = 48 + ENTRY_ARROW_X - 3 + 8 * k;
        sprite_xt[2 * k + 1] = ARROW_TILE - 256 + k;
        sprite_xt[4 + 2 * k + 1] = ARROW_TILE - 256 + 2 + k;
    }
    sprite_y[4] = 0xD0;
    sprites_due = 1;
}

/* The ink of the table's screen row r. */
static void row_ink(unsigned char r)
{
    unsigned char c, y = ENTRY_TABLE_Y + 16 * r;
    unsigned int cells[10];
    ink_clear(0, y, 159, y + 15);
    memcpy(cells, data(table_offsets[mode]) + (unsigned int)(top + r) * 20, sizeof(cells));
    for (c = 0; c < 10; c++)
        if (cells[c] != ENTRY_SPACE) ink_glyph(cells[c], 16 * c + ((16 - font_width(cells[c])) >> 1), y + 1);
}

static void table_ink(void)
{
    unsigned char r;
    for (r = 0; r < ENTRY_ROWS_SHOWN; r++) row_ink(r);
}

/* One row down (d 1) or up (d -1): the rows that stay keep their tiles, the new one goes into the spare slot. */
static void scroll(signed char d)
{
    unsigned char spare = slot_of_row(ENTRY_ROWS_SHOWN), r = d > 0 ? ENTRY_ROWS_SHOWN - 1 : 0;
    if (d > 0) memmove(ink[ENTRY_TABLE_Y], ink[ENTRY_TABLE_Y + 16], 16 * (ENTRY_ROWS_SHOWN - 1) * COLUMNS);
    else memmove(ink[ENTRY_TABLE_Y + 16], ink[ENTRY_TABLE_Y], 16 * (ENTRY_ROWS_SHOWN - 1) * COLUMNS);
    top += d;
    row_ink(r);
    build_boxes();
    write_table_row(r, spare);
    ring = d > 0 ? slot_of_row(1) : spare;
    write_table_cell(d > 0 ? r - 1 : 1, column);    /* the cursor's old cell, now beside it, without the box */
    table_names();
    arrows();
}

static void set_mode(unsigned char m)
{
    if (m == mode) return;
    dirty(mode_boxes[2 * mode], ENTRY_MODE_Y, mode_boxes[2 * mode + 1], ENTRY_MODE_Y + 15);
    mode = m;
    top = 0;
    table_ink();
    build_boxes();
    write_table();
    arrows();
}

/* The source's menu sounds: the decision (SFX_MENU_DECIDE) for a glyph typed and for a name that is not
 * empty ending, the switch (SFX_MENU_SWITCH) for a glyph taken back and for "clear" (always). Moving the
 * cursor is silent. */
static unsigned char name_empty(void)
{
    unsigned char k;
    for (k = 0; k < NAME_MAX; k++)
        if (entry_name[k] != END) return 0;
    return 1;
}

static void put_glyph(unsigned int glyph)
{
    if (fresh) {
        unsigned char k;
        fresh = 0;
        for (k = 1; k < NAME_MAX; k++)
            if (entry_name[k] != END) {
                entry_name[k] = END;
                draw_place(k);
            }
    }
    sound_play(SFX_MENU_DECIDE);
    entry_name[place] = glyph;
    draw_place(place);
    if (place + 1 < NAME_MAX) place++;
}

static void backspace(void)
{
    if (fresh) return;
    if (entry_name[place] != END || place > 0) sound_play(SFX_MENU_SWITCH);
    if (entry_name[place] == END && place > 0) place--;
    entry_name[place] = END;
    draw_place(place);
}

/* The converter's tiles of a label row's cell when a label over it is filled: the table shown gray, the label
 * under the cursor green (gg_profile: 7 labels x gray, green x 2 tile rows x 20 cells). */
static unsigned int label_want(unsigned char r, unsigned char c, unsigned int want)
{
    const unsigned char *x;
    unsigned char k, n, first, h, fill;
    if ((r == ENTRY_MODE_Y / 8 || r == ENTRY_MODE_Y / 8 + 1) && !culprit) {
        x = mode_boxes;
        n = 3;
        first = 0;
        h = r - ENTRY_MODE_Y / 8;
    } else if (r == ENTRY_BUTTON_Y / 8 || r == ENTRY_BUTTON_Y / 8 + 1) {
        x = button_boxes;
        n = 4;
        first = 3;
        h = r - ENTRY_BUTTON_Y / 8;
    } else {
        return want;
    }
    for (k = 0; k < n; k++, x += 2) {
        if (c < (x[0] >> 3) || c > (x[1] >> 3)) continue;
        fill = cursors && column == (first ? BUTTONS : MODES) && side == k ? 2 : !first && k == mode ? 1 : 0;
        if (fill)
            return ((const unsigned int *)data(PROFILE_DATA_LABELS))[(((first + k) * 2 + fill - 1) * 2 + h) * 20 + c];
    }
    return want;
}

/* The cells reaching the pixels x0-x1, y0-y1 (and their shadow), but the table's, written now. */
static void redraw(unsigned char x0, unsigned char y0, unsigned char x1, unsigned char y1)
{
    unsigned char r, c, c1 = (x1 < 159 ? x1 + 1 : x1) >> 3, r1 = (y1 < 143 ? y1 + 1 : y1) >> 3;
    for (r = y0 >> 3; r <= r1; r++)
        if (!table_row_of(r))
            for (c = x0 >> 3; c <= c1; c++) upload_one((r << 4) + (r << 2) + c);
}

/* The culprit's entry keeps the 4 tiles of the name's place without its box in BARE_TILE.. (made while it
 * waits for a button), so that "end" takes the cursor away within a VBlank. */
static unsigned char bare_place = 0xFF;

static unsigned char bare_column(unsigned char i)
{
    return (ENTRY_NAME_X >> 3) + 2 * bare_place + i;
}

static void bare_tiles(void)
{
    unsigned char h, i;
    bare_place = place;
    cursors = 0;
    build_boxes();
    for (h = 0; h < 2; h++)
        for (i = 0; i < 2; i++) write_tile(BARE_TILE + 2 * h + i, h, bare_column(i), want_of(h, bare_column(i)));
    cursors = 1;
    build_boxes();
}

/* The cells of the name's place and of the label under the cursor go through step() again. */
static void mark_cursors(void)
{
    dirty(ENTRY_NAME_X + 16 * place, 0, ENTRY_NAME_X + 16 * place + 15, 15);
    if (column == MODES) dirty(mode_boxes[2 * side], ENTRY_MODE_Y, mode_boxes[2 * side + 1], ENTRY_MODE_Y + 15);
    else if (column == BUTTONS)
        dirty(button_boxes[2 * side], (unsigned char)ENTRY_BUTTON_Y, button_boxes[2 * side + 1], (unsigned char)(ENTRY_BUTTON_Y + 15));
}

static void start_pulse(void)
{
    pulse_on = 1;
    pulse_step = 0;
    pulse_wait = ENTRY_PULSE_DELAY + 1;
}

/* The prompt's screen, then the person's: the source shows the prompt over the table for PROFILE_PROMPT
 * frames; the cursor's green starts ENTRY_PULSE_DELAY frames after the screen. The culprit's has no
 * prompt: it is drawn with the colors black and they come on frame `shown`. */
static void open_entry(unsigned char who, unsigned int shown)
{
    unsigned char k;
    const unsigned int *p = text_names[who == CULPRIT ? 0 : who];
    culprit = who == CULPRIT;
    cursors = 1;
    for (k = 0; k < NAME_MAX; k++) entry_name[k] = !culprit && *p != END ? *p++ : END;
    place = top = row = column = side = ring = 0;
    mode = culprit ? 1 : 0;
    memset(ink, 0, sizeof(ink));
    draw_labels();
    for (k = 0; k < NAME_MAX; k++) draw_place(k);
    table_ink();
    build_boxes();
    if (culprit) {
        /* Black: drawn with the display off, uploading without the display's pace. */
        compose_mode = ENTRY;
        popup = 0;
        memset(profile_shown, 0xFF, sizeof(profile_shown));
        show(ENTRY_CULPRIT);
        write_table();
        table_names();
        arrows();
        step();
        blank = 0;
        until(shown);
        cram(PROFILE_CRAM_ENTRY);
        display(1);
        start_pulse();
        return;
    }
    until(shown - 1);
    compose_mode = ENTRY;
    popup = 1;
    cram(PROFILE_CRAM_ENTRY);
    start_pulse();
    memset(profile_shown, 0xFF, sizeof(profile_shown));
    show(who ? PROMPT_HEROINE : PROMPT_HERO);
    write_table();
    table_names();
    arrows();
    until(shown + PROFILE_PROMPT - 1);
    show(who ? ENTRY_HEROINE : ENTRY_HERO);
    popup = 0;
    for (k = (ENTRY_POPUP_TOP - TABLE_FIRST_ROW) / 2; k <= (ENTRY_POPUP_BOTTOM - TABLE_FIRST_ROW) / 2; k++)
        write_table_row(k, slot_of_row(k));
}

/* The check stores the matched group's first name or, without a match, the typed name. The text's
 * name reader also needs a terminator after a full six places. */
unsigned char culprit_answer;
unsigned short culprit_names[3][NAME_MAX + 1];

static void check_culprit(unsigned char list)
{
    CulpritCheck check;
    unsigned short *name = culprit_names[list];
    check.drop = (const unsigned short *)data(PROFILE_DATA_CULPRIT_DROP);
    check.suffixes = (const unsigned short *)data(PROFILE_DATA_CULPRIT_SUFFIXES);
    check.names = (const unsigned short *)data(PROFILE_DATA_CULPRIT_NAMES);
    check.separator = CULPRIT_SEPARATOR;
    check.results = data(PROFILE_DATA_CULPRIT_RESULTS) + list * CULPRIT_RESULTS;
    culprit_answer = (unsigned char)culprit_check(&check, entry_name, name);
    name[NAME_MAX] = CULPRIT_END;
}

static void clear_name(void)
{
    unsigned char k;
    fresh = 0;
    for (k = 0; k < NAME_MAX; k++) {
        entry_name[k] = END;
        draw_place(k);
    }
    place = 0;
}

/* One frame's keys in the entry (a mask: a held direction's repeat, or the presses); 1 when the name ends. */
static unsigned char keys(unsigned char e)
{
    if (e & TWO) backspace();
    if (column == MODES) {
        /* The table changes as the cursor moves onto its label (the source). */
        if ((e & LEFT) && side > 0) set_mode(--side);
        else if ((e & RIGHT) && side < 2) set_mode(++side);
        else if (e & (DOWN | ONE)) {
            column = table_column;
            row = table_row;
        }
    } else if (column == BUTTONS) {
        if ((e & LEFT) && side > 0) side--;
        else if ((e & RIGHT) && side < 3) side++;
        else if (e & UP) {
            column = table_column;
            row = table_row;
        } else if (e & ONE) {
            if (side == BUTTON_SPACE) put_glyph(ENTRY_SPACE);
            else if (side == BUTTON_BACK) backspace();
            else if (side == BUTTON_CLEAR) {
                sound_play(SFX_MENU_SWITCH);         /* even on an empty name (the source) */
                clear_name();
            } else return 1;
        }
    } else {
        /* Past the table's left or top edge: the tables' labels; right or bottom: the buttons. */
        unsigned char leave = 0;
        if (e & UP) {
            if (row > 0) row--;
            else if (top > 0) scroll(-1);
            else if (!culprit) leave = MODES;
        } else if (e & DOWN) {
            if (row + 1 < ENTRY_ROWS_SHOWN) row++;
            else if (top + ENTRY_ROWS_SHOWN < table_rows()) scroll(1);
            else leave = BUTTONS;
        } else if (e & LEFT) {
            if (column > 0) column--;
            else if (!culprit) leave = MODES;
        } else if (e & RIGHT) {
            if (column + 1 < 10) column++;
            else leave = BUTTONS;
        } else if (e & ONE) {
            put_glyph(cell_glyph(row, column));     /* an empty cell types a space, as the button */
        }
        if (leave) {
            table_row = row;
            table_column = column;
            /* The source's buttons are beside the table's rows: the nearest one for the row. */
            side = leave == MODES ? mode : row * 4 / ENTRY_ROWS_SHOWN;
            column = leave;
        }
    }
    return 0;
}

/* Edit one name until "end" (Start, or the button); returns the frame the button went down. */
static unsigned int edit_name(unsigned char who, unsigned int shown)
{
    unsigned char k, n;
    open_entry(who, shown);
    fresh = 1;
    repeat_on = 1;
    repeat_count = 0;
    repeat_at = vblank_count + REPEAT_FIRST;
    for (;;) {
        unsigned char e, old_row, old_column;
        tick();
        e = profile_pressed;
        n = profile_repeats;
        if (culprit && bare_place != place && change_next == change_count) bare_tiles();
        if (!e && !n) continue;
        if (e & START) break;
        old_row = row;
        old_column = column;
        mark_cursors();
        while (n--)
            keys(repeat_keys);            /* a held direction's moves due, then the new presses */
        if (e && keys(e))
            break;
        bare_place = 0xFF;                      /* the name or its place may have changed */
        build_boxes();
        if (old_column < BUTTONS && (old_column != column || old_row != row)) write_table_cell(old_row, old_column);
        if (column < BUTTONS) write_table_cell(row, column);
        mark_cursors();
        rescan();
    }
    repeat_on = 0;
    if (!name_empty()) sound_play(SFX_MENU_DECIDE);
    if (culprit) return power_on_frame();
    /* Keep the glyphs in order; an empty name is the default again. */
    for (k = n = 0; k < NAME_MAX; k++)
        if (entry_name[k] != END) text_names[who][n++] = entry_name[k];
    if (!n) memcpy(text_names[who], text_default_names[who], sizeof(text_names[who]));
    else text_names[who][n] = END;
    return power_on_frame();
}

/* The arrows' sprite patterns, and sprite patterns from $2000 (register 6, as text.c sets it). */
static void arrow_patterns(void)
{
    const unsigned char *p = data(PROFILE_DATA_ARROWS);
    unsigned char k;
    __asm__("di");
    vdp_control = 0xFF;
    vdp_control = 0x86;
    __asm__("ei");
    for (k = 0; k < 4; k++, p += 32) {
        __asm__("di");
        vdp_control = ((ARROW_TILE + k) * 32) & 0xFF;
        vdp_control = 0x40 | (((ARROW_TILE + k) * 32) >> 8);
        upload_tile(p);
        __asm__("ei");
    }
}

static void hide_sprites(void)
{
    sprite_y[0] = 0xD0;
    sprite_xt[0] = 0;
    sprites_due = 1;
    pulse_on = 0;
}

/* "Change the names" at frame `chosen`: both people's entries, then the name check again. Returns the
 * frame from which the name check shows its text again. */
static unsigned int rename(unsigned int chosen)
{
    unsigned int ended;
    until(chosen + PROFILE_CLEAR - 1);
    show_pension();
    arrow_patterns();
    ended = edit_name(0, chosen + PROFILE_ENTRY);
    ended = edit_name(1, ended + PROFILE_NEXT_PERSON);
    until(ended + PROFILE_ENTRY_CLEAR - 1);
    hide_sprites();
    memset(ink, 0, sizeof(ink));
    show_pension();
    settle();
    cram(PROFILE_CRAM_CHECK);
    return ended + PROFILE_CHECK_AGAIN;
}

/* The story's culprit entry (text.c, engine service $04 of the source) on frame `start`: shown at
 * start + PROFILE_CULPRIT; "end" at E takes the cursors away at E +
 * PROFILE_CULPRIT_CURSORS and the screen to black at E + PROFILE_CULPRIT_BLACK; returns on frame E +
 * PROFILE_CULPRIT_RESUME, when the source goes on with the story. */
void profile_culprit(unsigned char list)
{
    unsigned int start = power_on_frame() + 1, ended;
    unsigned char r, k;
    profile_culprit_frame = start;
    uc_pool_bank = PROFILE_BANK + PROFILE_POOL_BANK;
    uc_data_bank = PROFILE_BANK + PROFILE_DATA_BANK;
    cram(PROFILE_CRAM_BLACK);                   /* the source's screen is black: the entry is drawn unseen */
    display(0);
    blank = 1;
    pad_before = 0xFF;                          /* a button held from the story does not count */
    arrow_patterns();
    ended = edit_name(CULPRIT, start + PROFILE_CULPRIT);
    text_input_at = vblank_count - (power_on_frame() - ended);   /* the end key: the text's next fades */
    /* The cursors go in the VBlank before E + 2 (the source): the arrows, the table's cursor, the name's place
     * (its bare tiles when they are ready) and the button's fill. */
    until(ended + PROFILE_CULPRIT_CURSORS);
    cursors = 0;
    pulse_on = 0;
    sprite_y[0] = 0xD0;
    __asm__("di");
    vdp_control = 0x00;
    vdp_control = 0x7F;
    vdp_data = 0xD0;
    __asm__("ei");
    build_boxes();
    if (bare_place == place) {
        for (r = 0; r < 2; r++)
            for (k = 0; k < 2; k++) write_name(r, bare_column(k), BARE_TILE + 2 * r + k, want_of(r, bare_column(k)));
    } else {
        redraw(ENTRY_NAME_X + 16 * place, 0, ENTRY_NAME_X + 16 * place + 15, 15);
    }
    if (column < BUTTONS) write_table_cell(row, column);
    if (column == BUTTONS)
        redraw(button_boxes[2 * side], (unsigned char)ENTRY_BUTTON_Y, button_boxes[2 * side + 1],
               (unsigned char)(ENTRY_BUTTON_Y + 15));
    until(ended + PROFILE_CULPRIT_BLACK);
    cram(PROFILE_CRAM_BLACK);
    check_culprit(list);
    /* What text.c had: no ink, the window's cells on their own tiles. */
    memset(ink, 0, sizeof(ink));
    compose_mode = PLAIN;
    profile_screen = 0xFF;
    bare_place = 0xFF;
    for (r = 0; r < CELLS / COLUMNS; r++)
        name_row(0x3800 + (((WINDOW_ROW + r) << 5) + WINDOW_COLUMN) * 2, FIRST_SLOT + r * COLUMNS);
    until(ended + PROFILE_CULPRIT_RESUME);
}

/* Where to read from, after "start" at `start` with a saved bookmark: the question shows, the cursor blinks
 * on the item chosen with up and down; button 1 or Start answers (button 2 does nothing, and no sound plays,
 * as on the source). Returns 1 for "go on"; *start becomes the answer's frame. */
static unsigned char where(unsigned int *start)
{
    unsigned int next;
    unsigned char item = 0, on = 1;
    until(*start + PROFILE_CLEAR - 1);
    show_pension();
    until(*start + PROFILE_WHERE - 1);
    show(CONTINUE_OFF);
    until(*start + PROFILE_WHERE_CURSOR - 1);
    show(CONTINUE_ON);
    next = *start + PROFILE_WHERE_CURSOR + PROFILE_BLINK_FRAMES;
    for (;;) {
        if ((int)(power_on_frame() + 2 - next) >= 0) {
            next += PROFILE_BLINK_FRAMES;
            on = !on;
            show(CONTINUE_ON + (item ? 2 : 0) + (on ? 0 : 1));
        }
        tick();
        if (profile_pressed & (ONE | START)) {
            *start = power_on_frame();
            return !item;
        }
        if (profile_pressed & (UP | DOWN)) {
            item = (profile_pressed & DOWN) ? 1 : 0;
            on = 1;
            next = power_on_frame() + 2 + PROFILE_BLINK_FRAMES;
            show(CONTINUE_ON + (item ? 2 : 0));
        }
    }
}

void profile_run(unsigned int bookmarks)
{
    unsigned int next, chosen, start, text_frame;
    unsigned char selected = 0, item, k, on, saved, resume = 0;
    uc_pool_bank = PROFILE_BANK + PROFILE_POOL_BANK;
    uc_data_bank = PROFILE_BANK + PROFILE_DATA_BANK;

    memcpy(text_names, text_default_names, sizeof(text_names));
    memset(culprit_names, 0xFF, sizeof(culprit_names));
    /* Bookmarks: loaded with the display off, shown on the source's frame. */
    display(0);
    load(BOOKMARK_0);
    until(bookmarks);
    cram(PROFILE_CRAM_BOOKMARKS);
    display(1);
    tick();
    for (;;) {
        /* Button 1, button 2 or Start. Like the source, the frame the button went down counts. */
        if (profile_pressed & (ONE | TWO | START)) {
            chosen = power_on_frame();
            sound_play(SFX_MENU_DECIDE);
            break;
        }
        /* The source's switch sound as the bookmark changes (its decision as one is chosen, above). */
        if ((profile_pressed & UP) && selected) {
            sound_play(SFX_MENU_SWITCH);
            show(BOOKMARK_0 + --selected);
        } else if ((profile_pressed & DOWN) && selected < 2) {
            sound_play(SFX_MENU_SWITCH);
            show(BOOKMARK_0 + ++selected);
        }
        tick();
    }

    /* The choice starts the name screens' song, cuts the screen; the pension fades in,
     * then the text appears. */
    music_play(MUSIC_PROFILE, 0);
    saved = save_find(selected);                /* its names, and whether it holds a page (save.c) */
    until(chosen + PROFILE_CUT);
    cram(PROFILE_CRAM_BLACK);
    display(0);
    load(PENSION);
    for (k = 0; k < PROFILE_FADE_IN_STEPS; k++) {
        until(chosen + PROFILE_FADE_IN + k);
        cram(PROFILE_CRAM_FADE_IN + k);
        if (!k) display(1);
    }
    text_frame = chosen + PROFILE_TEXT;
    for (;;) {
        until(text_frame);
        cram(PROFILE_CRAM_CHECK);
        show_check();
        item = 0;
        on = 1;
        next = text_frame + PROFILE_BLINK_FRAMES;
        for (;;) {
            /* A change made now shows two frames on (see the top). */
            if ((int)(power_on_frame() + 2 - next) >= 0) {
                next += PROFILE_BLINK_FRAMES;
                on = !on;
                show(check_first + (item ? 2 : 0) + (on ? 0 : 1));
            }
            tick();
            if (profile_pressed & (ONE | TWO | START)) {
                start = power_on_frame();
                break;
            }
            if (profile_pressed & (UP | DOWN)) {
                item = (profile_pressed & DOWN) ? 1 : 0;
                on = 1;
                next = power_on_frame() + 2 + PROFILE_BLINK_FRAMES;
                show(check_first + (item ? 2 : 0));
            }
        }
        text_input_at = vblank_count;           /* the text's fades are timed from this press (text.c) */
        if (!item) break;
        text_frame = rename(start);
    }
    if (saved) {
        resume = where(&start);
        text_input_at = vblank_count;
    }

    /* "Start" (or the answer): the text goes (from start + PROFILE_CLEAR, a change shows two frames on),
     * the pension fades out (a frame later for "go on"), then the story, or its saved page. */
    until(start + PROFILE_CLEAR - 1);
    show_pension();
    for (k = 0; k < PROFILE_FADE_OUT_STEPS; k++) {
        until(start + (resume ? PROFILE_RESUME_FADE_OUT : PROFILE_FADE_OUT) + k);
        cram(PROFILE_CRAM_FADE_OUT + k);
        if (!k) music_fade(0, PROFILE_FADE_OUT_STEPS, 1);   /* the song fades with the pension */
    }
    until(start + (resume ? PROFILE_RESUME : PROFILE_STORY));
    compose_mode = PLAIN;                       /* text.c clears the ink when it blanks the window */
    profile_screen = 0xFF;
    if (resume) save_go_on();
}
