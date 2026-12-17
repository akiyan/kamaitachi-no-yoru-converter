#include <genesis.h>
#include "profile.h"
#include "profile_data.h"
#include "back_img.h"
#include "bank_img.h"
#include "novel.h"
#include "textfb.h"
#include "savegame.h"
#include "culprit.h"

/* ---- Names ------------------------------------------------------------ */

static u16 prfNames[2][SAVE_NAME_MAX];

static u16 nameCode(u16 raw)
{
    u16 lo = 0, hi = PRF_NAME_GLYPHS;
    while (lo < hi) {
        u16 mid = (lo + hi) >> 1;
        if (PRF_NAME_RAW[mid] == raw) return PRF_NAME_CODE[mid];
        if (PRF_NAME_RAW[mid] < raw) lo = mid + 1; else hi = mid;
    }
    return 0;
}

/* Transport text of a name; 0 when a glyph is not one the name entry offers. */
static u16 nameText(const u16 *name, char *text)
{
    u16 length = 0;
    for (u16 i = 0; i < SAVE_NAME_MAX && name[i] != SAVE_NAME_END; i++) {
        u16 code = nameCode(name[i]);
        if (!code) return 0;
        text[length++] = code >> 8;
        text[length++] = code & 0xFF;
    }
    text[length] = 0;
    return length;
}

/* A usable name in transport text, falling back to the default. */
static const u16 *validName(const u16 *name, u16 which, char *text)
{
    if (!name || name[0] == SAVE_NAME_END || !nameText(name, text)) {
        name = PRF_DEFAULT_NAMES[which];
        nameText(name, text);
    }
    return name;
}

void PRF_setNames(const u16 names[2][SAVE_NAME_MAX])
{
    for (u16 n = 0; n < 2; n++) {
        char text[NVL_NAME_BYTES + 1];
        const u16 *name = validName(names ? names[n] : NULL, n, text);
        for (u16 i = 0; i < SAVE_NAME_MAX; i++) prfNames[n][i] = name[i];
        NVL_setName(n, text);
    }
}

void PRF_names(u16 names[2][SAVE_NAME_MAX])
{
    for (u16 n = 0; n < 2; n++)
        for (u16 i = 0; i < SAVE_NAME_MAX; i++) names[n][i] = prfNames[n][i];
}

#if PRF_SCREENS

/* ---- Screen helpers --------------------------------------------------- */

/* PAL0 while these screens show: 15 text, 14 shadow, 13 the selected option
 * (pink), 1 the names; the bookmark card uses 1-14 and the name entry 1-3.
 * The pictures use PAL1-3 only. */
#define INK_TEXT     TFB_GLYPH_PAL_IDX
#define INK_SELECTED TFB_CHOICE_PAL_IDX
#define INK_NAME     1
#define NAME_COLOR   RGB24_TO_VDPCOLOR(0x84EFE7)   /* source (16,29,28) */
#define SELECTED_COLOR RGB24_TO_VDPCOLOR(0xDE7B9C)  /* as main.c CHOICE_COLOR */
#define SHADOW_COLOR   RGB24_TO_VDPCOLOR(0x000000)
#define FADE_FRAMES  16
#define BLINK_FRAMES 16                            /* cursor on, then off */
/* Starting a new story, the source ($05:FE2A) fades the name screen out with BGTRANS_PARAM 100.
 * Over the pension's palette (component 19 at most after the morph) that takes 97 frames. The
 * story's first command follows 237 frames after the deciding press (MesenCE, presses at
 * frames 2100 and 2160); the story program issues its first command 1 frame after PRF_run returns. */
#define START_FADE_FRAMES 97
#define START_STORY_FRAMES 236

/* Which screen waits for input, for the verification scripts (never saved). */
enum { SCREEN_NONE, SCREEN_BOOKMARK, SCREEN_WELCOME, SCREEN_RESUME, SCREEN_ERASE, SCREEN_NAME, SCREEN_CULPRIT };
volatile u16 port_profile_screen;
volatile u16 port_profile_selection;

static const PrfHost *host;
static u16 joyPrevious;
static u16 cardTile;
static bool cardShown;

static u16 pressed(void)
{
    u16 joy = JOY_readJoypad(JOY_1);
    u16 edge = joy & ~joyPrevious;
    joyPrevious = joy;
    return edge;
}

static void waitRelease(void)
{
    while (JOY_readJoypad(JOY_1)) host->frame();
    joyPrevious = 0;
}

static void putStrip(u16 id, s16 column, u8 ink)
{
    const PrfStrip *strip = &PRF_STRIPS[id];
    if (column < 0) column = strip->column;
    TFB_putTiles2bpp(strip->tiles, strip->count, column, strip->row, ink);
    TFB_putTiles2bpp(strip->tiles + 16 * strip->count, strip->count, column, strip->row + 1, ink);
}

static void putCursor(s16 column, s16 row, bool on)
{
    if (on) {
        TFB_putTiles2bpp(PRF_CURSOR_TILES, 2, column, row, INK_TEXT);
        TFB_putTiles2bpp(PRF_CURSOR_TILES + 32, 2, column, row + 1, INK_TEXT);
    } else {
        TFB_clearTiles(column, row, 2, 2);
    }
}

static u16 textWidth(const char *text)
{
    u16 width = 0;
    for (; text[0]; text += 2) width += TFB_glyphWidth(text[0], text[1]) + NVL_CHAR_GAP;
    return width;
}

static s16 drawText(const char *text, s16 x, s16 y)
{
    for (; text[0]; text += 2) {
        TFB_blitGlyph(text[0], text[1], x, y, FALSE);
        x += TFB_glyphWidth(text[0], text[1]) + NVL_CHAR_GAP;
    }
    return x;
}

static char *putCode(char *text, u16 code)
{
    *text++ = code >> 8;
    *text++ = code & 0xFF;
    *text = 0;
    return text;
}

/* Decimal digits of the source; 10 has its own glyph. */
static char *putNumber(char *text, u16 value)
{
    if (value == 10) return putCode(text, PRF_DIGITS[10]);
    if (value > 99) value = 99;
    if (value >= 10) text = putCode(text, PRF_DIGITS[value / 10]);
    return putCode(text, PRF_DIGITS[value % 10]);
}

/* ---- Option menus ------------------------------------------------------ */

typedef struct {
    const u16 *strips;   /* option strips, top to bottom */
    u16 count;
    u16 selected;
    const u8 *rows;      /* the options' rows where the menu places a strip elsewhere, or NULL */
} Menu;

static u16 rowOf(const Menu *menu, u16 index)
{
    return menu->rows ? menu->rows[index] : PRF_STRIPS[menu->strips[index]].row;
}

static void drawOption(const Menu *menu, u16 index, bool selected)
{
    const PrfStrip *strip = &PRF_STRIPS[menu->strips[index]];
    u16 row = rowOf(menu, index);
    u8 ink = selected ? INK_SELECTED : INK_TEXT;
    TFB_putTiles2bpp(strip->tiles, strip->count, strip->column, row, ink);
    TFB_putTiles2bpp(strip->tiles + 16 * strip->count, strip->count, strip->column, row + 1, ink);
}

static void cursorAt(const Menu *menu, bool on)
{
    putCursor(PRF_STRIPS[menu->strips[menu->selected]].column - 2, rowOf(menu, menu->selected), on);
}

/* Up/down choose, A/C/Start decide; B returns 0xFFFF when cancel is allowed. */
static u16 runMenu(Menu *menu, bool cancel)
{
    for (u16 i = 0; i < menu->count; i++) drawOption(menu, i, i == menu->selected);
    u16 blink = 0;
    cursorAt(menu, TRUE);
    while (TRUE) {
        port_profile_selection = menu->selected;
        host->frame();
        u16 edge = pressed();
        u16 previous = menu->selected;
        if ((edge & BUTTON_UP) && menu->selected > 0) menu->selected--;
        if ((edge & BUTTON_DOWN) && menu->selected + 1 < menu->count) menu->selected++;
        if (menu->selected != previous) {
            cursorAt(&(Menu){menu->strips, menu->count, previous, menu->rows}, FALSE);
            drawOption(menu, previous, FALSE);
            drawOption(menu, menu->selected, TRUE);
            blink = 0;
            cursorAt(menu, TRUE);
            continue;
        }
        if (edge & (BUTTON_A | BUTTON_C | BUTTON_START)) {
            cursorAt(menu, TRUE);
            waitRelease();
            return menu->selected;
        }
        if (cancel && (edge & BUTTON_B)) {
            waitRelease();
            return 0xFFFF;
        }
        if (++blink == BLINK_FRAMES) cursorAt(menu, FALSE);
        else if (blink == 2 * BLINK_FRAMES) { blink = 0; cursorAt(menu, TRUE); }
    }
}

/* ---- Bookmarks --------------------------------------------------------- */

static void showCard(u16 book)
{
    if (!cardTile) return;
    s16 x = PRF_CARD_OFFSETS[book][0], y = PRF_CARD_TOP + PRF_CARD_OFFSETS[book][1];
    for (u16 i = 0; i < PRF_CARD_SPRITES; i++) {
        const PrfSprite *sprite = &PRF_CARD_SPRITE[i];
        VDP_setSpriteFull(i, x + sprite->x, y + sprite->y, SPRITE_SIZE(sprite->width, sprite->height),
                          TILE_ATTR_FULL(PAL0, FALSE, FALSE, FALSE, cardTile + sprite->tile),
                          i + 1 < PRF_CARD_SPRITES ? i + 1 : 0);
    }
    VDP_updateSprites(PRF_CARD_SPRITES, DMA_QUEUE);
    cardShown = TRUE;
}

static void hideCard(void)
{
    if (!cardShown) return;
    for (u16 i = 0; i < PRF_CARD_SPRITES; i++)
        VDP_setSpriteFull(i, 0, -32, SPRITE_SIZE(1, 1), 0, i + 1 < PRF_CARD_SPRITES ? i + 1 : 0);
    VDP_updateSprites(PRF_CARD_SPRITES, DMA_QUEUE);
    cardShown = FALSE;
}

/* Text of a saved bookmark: names, endings, chapter and its title (no shadow). */
static void drawCardText(u16 book, const SaveRecord *record)
{
    char line[2 * (2 * SAVE_NAME_MAX + 4) + 1], name[NVL_NAME_BYTES + 1];
    s16 ox = 8 * book, oy = 56 * book;
    TFB_setShadow(FALSE);
    TFB_setInk(INK_TEXT);
    char *end = line;
    *end = 0;
    validName(record->names[0], 0, name);
    for (char *c = name; *c; c += 2) end = putCode(end, (u8)c[0] << 8 | (u8)c[1]);
    end = putCode(end, PRF_GLYPH_TO);
    validName(record->names[1], 1, name);
    for (char *c = name; *c; c += 2) end = putCode(end, (u8)c[0] << 8 | (u8)c[1]);
    drawText(line, ox + 132 - textWidth(line) / 2, oy + 17);
    end = putNumber(line, record->clears);
    putCode(end, PRF_GLYPH_TIMES);
    drawText(line, ox + 223 - textWidth(line), oy + 33);
    if (record->chapter && record->chapter <= PRF_CHAPTERS) {
        end = putCode(line, PRF_GLYPH_ORDINAL);
        end = putNumber(end, PRF_CHAPTER_NUMBERS[record->chapter - 1]);
        putCode(end, PRF_GLYPH_CHAPTER);
        drawText(line, ox + 132 - textWidth(line) / 2, oy + 56);
        const char *title = PRF_CHAPTER_TITLES[record->chapter - 1];
        drawText(title, ox + 132 - textWidth(title) / 2, oy + 73);
    }
    TFB_setShadow(TRUE);
}

/* The stack is a plane of its own source tiles (not a converted picture); the
 * bright card follows it in the background tile area. */
#define STACK_TILE TILE_USER_INDEX
#define CARD_TILE  (TILE_USER_INDEX + PRF_STACK_TILE_COUNT)
#if PRF_STACK_TILE_COUNT + PRF_CARD_TILE_COUNT > BACK_MAXTILES
#error "Bookmark tiles exceed the background tile area"
#endif

/* A bookmark's colour, as the source's (SRAM +$05): gold with every item of every choice taken
 * (persistent flag 54), pink with the endings 1-20 and 43 seen (flag 52), else plain. */
enum { BOOK_PLAIN, BOOK_PINK, BOOK_GOLD };
static u8 bookColour[SAVE_BOOKS];

static u8 colourOf(enum SaveStatus status, const SaveRecord *record)
{
    if (status != SAVE_VALID) return BOOK_PLAIN;
    if (record->persistent[54 >> 3] & (1 << (54 & 7))) return BOOK_GOLD;
    if (record->persistent[52 >> 3] & (1 << (52 & 7))) return BOOK_PINK;
    return BOOK_PLAIN;
}

/* The card edges next to the card above use the darker colors for some selections; an edge has its
 * bookmark's colour (PAL2: the first bookmark's, PAL3: the second's). */
static const u16 *edgeColors(u16 book, u16 edge)
{
    return PRF_STACK_PALS[bookColour[edge]][(PRF_EDGE_SHADOW[book] >> edge) & 1];
}

static void setEdges(u16 book)
{
    PAL_setColors(32, edgeColors(book, 0), 16, DMA_QUEUE);
    PAL_setColors(48, edgeColors(book, 1), 16, DMA_QUEUE);
}

/* The three cards of the stack share PAL1, each in a band of lines of its own. With bookmarks of
 * different colours, colors 6-15 change between the bands, 5 in each of the two lines before a
 * band (in their horizontal blanking), and go back to the first card's after the last line. */
#define BAND_FIRST 6
#define BAND_COLORS 10
static bool bandsOn;

static void bandWrite(u16 book, u16 from)
{
    const u16 *colors = PRF_STACK_PALS[bookColour[book]][0] + BAND_FIRST + from;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    *(vu32 *)VDP_CTRL_PORT = VDP_WRITE_CRAM_ADDR((u32)(16 + BAND_FIRST + from) * 2);
    for (u16 i = 0; i < BAND_COLORS / 2; i++) *data = colors[i];
}

static HINTERRUPT_CALLBACK bandHInt(void)
{
    u8 line = GET_VCOUNTER;
    if (line == PRF_STACK_BANDS[0] - 2) bandWrite(1, 0);
    else if (line == PRF_STACK_BANDS[0] - 1) bandWrite(1, BAND_COLORS / 2);
    else if (line == PRF_STACK_BANDS[1] - 2) bandWrite(2, 0);
    else if (line == PRF_STACK_BANDS[1] - 1) bandWrite(2, BAND_COLORS / 2);
    else if (line == 222) bandWrite(0, 0);
    else if (line == 223) bandWrite(0, BAND_COLORS / 2);
}

static void setBands(bool on)
{
    on = on && (bookColour[1] != bookColour[0] || bookColour[2] != bookColour[0]);
    if (on == bandsOn) return;
    bandsOn = on;
    if (on) {
        SYS_setHIntCallback(bandHInt);
        VDP_setHIntCounter(0);
        VDP_setHInterrupt(TRUE);
    } else {
        VDP_setHInterrupt(FALSE);
        SYS_setHIntCallback(NULL);
        PAL_setColors(16 + BAND_FIRST, PRF_STACK_PALS[bookColour[0]][0] + BAND_FIRST, BAND_COLORS, DMA_QUEUE);
    }
}

static void loadBookmarkScreen(u16 book)
{
    u16 black[48] = {0}, target[48];
    PAL_setColors(16, black, 48, DMA);
    VDP_setVerticalScroll(BG_B, -1);   /* source BG2VOFS: the stack one line down */
    VDP_loadTileData((const u32 *)PRF_STACK_TILES, STACK_TILE, PRF_STACK_TILE_COUNT, DMA);
    VDP_setTileMapDataRectEx(BG_B, PRF_STACK_MAP, STACK_TILE, 0, 0, 32, 28, 32, DMA);
    VDP_loadTileData((const u32 *)PRF_CARD_TILES, CARD_TILE, PRF_CARD_TILE_COUNT, DMA);
    cardTile = CARD_TILE;
    for (u16 i = 0; i < 16; i++) {
        target[i] = PRF_STACK_PALS[bookColour[0]][0][i];
        target[16 + i] = edgeColors(book, 0)[i];
        target[32 + i] = edgeColors(book, 1)[i];
    }
    /* The cards below the first take their own colours when the fade is over. */
    PAL_fadeIn(16, 63, target, FADE_FRAMES, FALSE);
    setBands(TRUE);
}

static u16 chooseBookmark(u16 book, enum SaveStatus status[SAVE_BOOKS], SaveRecord record[SAVE_BOOKS])
{
    for (u16 b = 0; b < SAVE_BOOKS; b++) bookColour[b] = colourOf(status[b], &record[b]);
    loadBookmarkScreen(book);
    while (TRUE) {
        TFB_clear();
        while (TFB_isClearing()) host->frame();
        setEdges(book);
        PAL_setColors(1, PRF_CARD_PALS[bookColour[book]], PRF_CARD_COLORS, DMA_QUEUE);
        showCard(book);
        if (status[book] == SAVE_VALID) drawCardText(book, &record[book]);
        u16 previous = book;
        port_profile_screen = SCREEN_BOOKMARK;
        port_profile_selection = book;
        while (book == previous) {
            host->frame();
            u16 edge = pressed();
            /* A move plays the switch at once, as the source; one past the end plays nothing. */
            u16 before = book;
            if ((edge & BUTTON_UP) && book > 0) book--;
            else if ((edge & BUTTON_DOWN) && book + 1 < SAVE_BOOKS) book++;
            else if (edge & (BUTTON_A | BUTTON_C | BUTTON_START)) {
                if (host->sound) host->sound(PRF_SOUND_DECIDE);
                waitRelease();
                TFB_clear();
                hideCard();
                /* The card used the selected-option and shadow colors too. */
                PAL_setColor(TFB_CHOICE_PAL_IDX, SELECTED_COLOR);
                PAL_setColor(TFB_SHADOW_PAL_IDX, SHADOW_COLOR);
                setBands(FALSE);
                PAL_fadeOut(16, 63, FADE_FRAMES, FALSE);
                VDP_clearPlane(BG_B, TRUE);
                VDP_setVerticalScroll(BG_B, 0);
                return book;
            }
            if (book != before && host->sound) host->sound(PRF_SOUND_SWITCH);
        }
    }
}

/* ---- Welcome ----------------------------------------------------------- */

/* The menu under the names: start and rename for a bookmark without a save, erase too with one, and
 * start and erase alone - the names stay - once its persistent flags have 52 or 54, the pink or the gold
 * bookmark's ($05:FD4E: $103A $52 in place of $41; profile_source.welcome_menus). */
static Menu welcomeMenu(enum SaveStatus status, const SaveRecord *record)
{
    u16 menu = PRF_MENU_FRESH;
    if (status == SAVE_VALID) {
        menu = PRF_MENU_SAVED;
        for (u16 i = 0; i < sizeof(PRF_LOOPED_MENU_FLAGS); i++) {
            u16 flag = PRF_LOOPED_MENU_FLAGS[i];
            if (record->persistent[flag >> 3] & (1 << (flag & 7))) menu = PRF_MENU_LOOPED;
        }
    }
    return (Menu){PRF_WELCOME_STRIPS[menu], PRF_WELCOME_COUNT[menu], 0, PRF_WELCOME_ROWS[menu]};
}

static void drawWelcome(void)
{
    char name[NVL_NAME_BYTES + 1];
    TFB_clear();
    while (TFB_isClearing()) host->frame();
    putStrip(PRF_WELCOME, -1, INK_TEXT);
    const u16 rows[2][2] = {{PRF_GUEST, PRF_GUEST_SUFFIX}, {PRF_COMPANION, PRF_COMPANION_SUFFIX}};
    for (u16 n = 0; n < 2; n++) {
        const PrfStrip *lead = &PRF_STRIPS[rows[n][0]];
        putStrip(rows[n][0], -1, INK_TEXT);
        validName(prfNames[n], n, name);
        TFB_setInk(INK_NAME);
        s16 end = drawText(name, (lead->column + lead->count) * 8 + 1, lead->row * 8 + 1);
        TFB_setInk(INK_TEXT);
        /* The rest of the sentence starts at the next tile after the name. */
        putStrip(rows[n][1], (end + 7) >> 3, INK_TEXT);
    }
}

static void enterWelcome(void)
{
    host->fadeIn(host->background("PROFILE_PENSION"), 2 * FADE_FRAMES);
    PAL_setColor(INK_NAME, NAME_COLOR);
}

static bool confirmErase(void)
{
    static const u16 options[] = {PRF_YES, PRF_NO};
    TFB_clear();
    while (TFB_isClearing()) host->frame();
    putStrip(PRF_ERASE_NOTICE, -1, INK_TEXT);
    putStrip(PRF_ERASE_CONFIRM, -1, INK_TEXT);
    port_profile_screen = SCREEN_ERASE;
    Menu menu = {options, 2, 1};
    return runMenu(&menu, TRUE) == 0;
}

/* 0: continue, 1: from the beginning, 0xFFFF: back. */
static u16 chooseResume(void)
{
    static const u16 options[] = {PRF_CONTINUE, PRF_RESTART};
    TFB_clear();
    while (TFB_isClearing()) host->frame();
    putStrip(PRF_WHERE, -1, INK_TEXT);
    port_profile_screen = SCREEN_RESUME;
    Menu menu = {options, 2, 0};
    return runMenu(&menu, TRUE);
}

/* ---- Name entry -------------------------------------------------------- */

/* Source BG2 layout (tile numbers of PRF_UI_TILES, screen tile coordinates). */
enum {
    T_TL = 0x0A4, T_TOP = 0x0A5, T_TR = 0x0A7, T_LEFT = 0x0A6, T_RIGHT = 0x0A9,
    T_BL = 0x0A8, T_BOTTOM = 0x0AA, T_BR = 0x0AB, T_UP = 0x0AC, T_DOWN = 0x0AE, T_HEAD = 0x08E,
    T_HERO = 0x0B0, T_HEROINE = 0x0B6, T_CULPRIT = 0x0BA, T_OF = 0x0BE, T_OF_REST = 0x0D0, T_DECIDE = 0x0D5,
};
#define UI_ROW 0x10                       /* the tile below in the source sheet */
#define GRID_COLUMNS 10
#define GRID_ROWS 9
#define GRID_X 48                         /* top-left 16x16 cell */
#define GRID_Y 56
#define NAME_X 80
#define NAME_Y 24
#define POPUP_FRAMES 120
/* PAL0 on this screen: 1-3 frame colors and the green of the cursor. */
#define UI_DARK  1
#define UI_GRAY  2
#define UI_GREEN 3
static const u8 UI_GREEN_MAP[4] = {0, UI_DARK, UI_GREEN, INK_TEXT};

typedef struct { u16 normal, current, row, rows; } Label;
static const Label MODES[3] = {{0x068, 0x002, 6, 4}, {0x040, 0x00C, 10, 7}, {0x042, 0x00E, 17, 7}};
enum { BUTTON_SPACE, BUTTON_BACK, BUTTON_CLEAR, BUTTON_END };
static const Label BUTTONS[4] = {{0x046, 0x046, 6, 6}, {0x044, 0x044, 12, 6}, {0x06A, 0x06A, 18, 4}, {0x000, 0x000, 23, 4}};
/* Left from a button goes to this grid row (MesenCE, the culprit's entry). */
static const u8 BUTTON_GRID_ROW[4] = {0, 3, 6, 8};
#define MODE_COLUMN 2
#define BUTTON_COLUMN 28

static u16 spriteTile;                    /* green sprite patterns after the picture */
static u16 neMode, neTop, neName[SAVE_NAME_MAX], nePos;
/* The name is still the one the entry began with: the source's first glyph typed replaces all of it and "back" keeps
 * it ("真理" and a glyph give that glyph alone; MesenCE). */
static bool neFresh;
static u16 culpritStored[SAVE_NAME_MAX];   /* the name the check left in the list's slot */
static s16 neRow, neColumn;               /* column -1: modes, GRID_COLUMNS: buttons */
static u16 neSide;

static void uiRun(u16 first, u16 count, s16 column, s16 row)
{
    TFB_putTiles((const u32 *)PRF_UI4 + 8 * first, count, column, row);   /* UI_MAP colors */
}

static void uiLabel(u16 first, u16 width, u16 rows, s16 column, s16 row)
{
    for (u16 r = 0; r < rows; r++) uiRun(first + r * UI_ROW, width, column, row + r);
}

static void uiFrame(s16 c0, s16 r0, s16 c1, s16 r1)
{
    uiRun(T_TL, 1, c0, r0);
    for (s16 c = c0 + 1; c < c1; c++) { uiRun(T_TOP, 1, c, r0); uiRun(T_BOTTOM, 1, c, r1); }
    uiRun(T_TR, 1, c1, r0);
    for (s16 r = r0 + 1; r < r1; r++) { uiRun(T_LEFT, 1, c0, r); uiRun(T_RIGHT, 1, c1, r); }
    uiRun(T_BL, 1, c0, r1);
    uiRun(T_BR, 1, c1, r1);
}

/* A 2bpp UI tile in the green cursor colors, as an MD pattern. */
static void greenPattern(u16 source, u16 tile, bool solid)
{
    u32 data[8];
    const u8 *p = PRF_UI_TILES + 16 * source;
    for (u16 y = 0; y < 8; y++) {
        u32 row = 0;
        for (u16 x = 0; x < 8; x++) {
            u8 v = solid ? 2 : ((p[2 * y] >> (7 - x)) & 1) | (((p[2 * y + 1] >> (7 - x)) & 1) << 1);
            row = (row << 4) | UI_GREEN_MAP[v];
        }
        data[y] = row;
    }
    VDP_loadTileData(data, tile, 1, DMA);
}

enum { SPR_NAME, SPR_COUNT };
#define PAT_NAME (spriteTile)

static void hideSprite(u16 i) { VDP_setSpriteFull(i, 0, -32, SPRITE_SIZE(1, 1), 0, i + 1 < SPR_COUNT ? i + 1 : 0); }

static void loadGreenPatterns(void)
{
    for (u16 i = 0; i < 4; i++) greenPattern(0, PAT_NAME + i, TRUE);
}

static u16 cellCode(u16 row, u16 column)
{
    const u16 *table = neMode == 0 ? PRF_KANJI : neMode == 1 ? PRF_HIRAGANA : PRF_KATAKANA;
    return table[(row + (neMode == 0 ? neTop : 0)) * GRID_COLUMNS + column];
}

static void drawCentered(u16 raw, s16 x, s16 y)
{
    u16 code = nameCode(raw);
    if (!code) return;
    TFB_blitGlyph(code >> 8, code & 0xFF, x + (16 - TFB_glyphWidth(code >> 8, code & 0xFF)) / 2, y, FALSE);
}

/* The grid frame, its arrows, the reading boxes and the characters. */
static s16 cursorRow = -1, cursorColumn;   /* cell drawn with the cursor box */

/* Forget the drawn cursor cell after the grid was drawn again. */
static void gridRedrawn(void) { cursorRow = -1; }

/* Tile row half (0 top, 1 bottom) of a grid row. The kanji rows are LZ4W blocks in the window, a
 * block for each tile row (compile_port.packed_rows: the words from the start to each block, then
 * the blocks), unpacked into the caller's buffer of PRF_GRID_STRIP_LONGS / 2; the kana rows are
 * plain. TFB_putTiles copies a strip with the CPU at once, so the buffer is free again after it. */
static const u32 *gridHalf(u16 row, u16 half, u32 *buffer)
{
    if (neMode == 0) {
#ifdef BANK_KANJI_GRID
        PRF_selectBank(BANK_KANJI_GRID);
#endif
        const u16 *blocks = PRF_GRID_KANJI;
        lz4w_unpack((const u8 *)(blocks + blocks[2 * (neTop + row) + half]), (u8 *)buffer);
        return buffer;
    }
    const u32 *table = neMode == 1 ? PRF_GRID_HIRAGANA : PRF_GRID_KATAKANA;
    return table + (u32)row * PRF_GRID_STRIP_LONGS + half * (PRF_GRID_STRIP_LONGS / 2);
}

/* One cell, plain from its pre-drawn row or with the green cursor box. The
 * source cursor is a sprite between the box layer and the text; on the MD both
 * are on the text plane, so the cell is drawn again. */
static void drawCell(u16 row, u16 column, bool cursor)
{
    if (!cursor) {
        u32 buffer[PRF_GRID_STRIP_LONGS / 2];
        TFB_putTiles(gridHalf(row, 0, buffer) + 16 * column, 2, 6 + 2 * column, 7 + 2 * row);
        TFB_putTiles(gridHalf(row, 1, buffer) + 16 * column, 2, 6 + 2 * column, 8 + 2 * row);
        return;
    }
    TFB_putTiles2bppMap(PRF_UI_TILES + 16 * T_HEAD, 2, 6 + 2 * column, 7 + 2 * row, UI_GREEN_MAP);
    TFB_putTiles2bppMap(PRF_UI_TILES + 16 * (T_HEAD + UI_ROW), 2, 6 + 2 * column, 8 + 2 * row, UI_GREEN_MAP);
    drawCentered(cellCode(row, column), GRID_X + 16 * column, GRID_Y - 1 + 16 * row);
}

/* The grid frame, its arrows and the pre-drawn rows (characters, reading boxes). */
static void drawGrid(void)
{
    TFB_beginBatch();
    /* The arrows show that only the kanji table scrolls. */
    if (neMode == 0) { uiRun(T_UP, 2, 15, 6); uiRun(T_DOWN, 2, 15, 25); }
    else { uiRun(T_TOP, 1, 15, 6); uiRun(T_TOP, 1, 16, 6); uiRun(T_BOTTOM, 1, 15, 25); uiRun(T_BOTTOM, 1, 16, 25); }
    u32 buffer[PRF_GRID_STRIP_LONGS / 2];
    for (u16 r = 0; r < GRID_ROWS; r++) {
        TFB_putTiles(gridHalf(r, 0, buffer), 2 * GRID_COLUMNS, 6, 7 + 2 * r);
        TFB_putTiles(gridHalf(r, 1, buffer), 2 * GRID_COLUMNS, 6, 8 + 2 * r);
    }
    TFB_endBatch();
    gridRedrawn();
}

static void drawModes(void)
{
    for (u16 m = 0; m < 3; m++)
        uiLabel(m == neMode ? MODES[m].current : MODES[m].normal, 2, MODES[m].rows, MODE_COLUMN, MODES[m].row);
}

static void drawName(void)
{
    TFB_clearTiles(9, 3, 14, 2);
    for (u16 i = 0; i < SAVE_NAME_MAX; i++)
        drawCentered(neName[i] == SAVE_NAME_END ? PRF_PLACEHOLDER : neName[i], NAME_X + 16 * i, NAME_Y - 1);
}

/* The side label under the cursor is drawn with a green fill (source OBJ). */
static s16 hoverColumn;
static u16 hoverSide;

static void drawSideLabel(s16 column, u16 side, bool green)
{
    if (column < 0) {
        const Label *label = &MODES[side];
        u8 map[4] = {0, UI_DARK, green ? UI_GREEN : UI_GRAY, INK_TEXT};
        u16 first = green || side == neMode ? label->current : label->normal;
        for (u16 r = 0; r < label->rows; r++)
            TFB_putTiles2bppMap(PRF_UI_TILES + 16 * (first + r * UI_ROW), 2, MODE_COLUMN, label->row + r, map);
    } else if (column >= GRID_COLUMNS) {
        const Label *label = &BUTTONS[side];
        u8 map[4] = {green ? UI_GREEN : 0, UI_DARK, UI_GRAY, INK_TEXT};
        for (u16 r = 0; r < label->rows; r++)
            TFB_putTiles2bppMap(PRF_UI_TILES + 16 * (label->normal + r * UI_ROW), 2, BUTTON_COLUMN, label->row + r, map);
    }
}

static void placeCursors(void)
{
    VDP_setSpriteFull(SPR_NAME, NAME_X - 1 + 16 * nePos, NAME_Y, SPRITE_SIZE(2, 2),
                      TILE_ATTR_FULL(PAL0, FALSE, FALSE, FALSE, PAT_NAME), 0);
    VDP_updateSprites(1, DMA_QUEUE);
    bool inGrid = neColumn >= 0 && neColumn < GRID_COLUMNS;
    if (cursorRow >= 0 && (!inGrid || cursorRow != neRow || cursorColumn != neColumn)) {
        drawCell(cursorRow, cursorColumn, FALSE);
        cursorRow = -1;
    }
    if (inGrid && cursorRow < 0) {
        drawCell(neRow, neColumn, TRUE);
        cursorRow = neRow;
        cursorColumn = neColumn;
    }
    bool side = neColumn < 0 || neColumn >= GRID_COLUMNS;
    bool wasSide = hoverColumn < 0 || hoverColumn >= GRID_COLUMNS;
    if (wasSide && (!side || (hoverColumn < 0) != (neColumn < 0) || hoverSide != neSide))
        drawSideLabel(hoverColumn, hoverSide, FALSE);
    if (side) drawSideLabel(neColumn, neSide, TRUE);
    hoverColumn = neColumn;
    hoverSide = neSide;
}

static void hideCursors(void)
{
    for (u16 i = 0; i < SPR_COUNT; i++) hideSprite(i);
    VDP_updateSprites(SPR_COUNT, DMA_QUEUE);
    if (cursorRow >= 0) drawCell(cursorRow, cursorColumn, FALSE);
    cursorRow = -1;
    if (hoverColumn < 0 || hoverColumn >= GRID_COLUMNS) drawSideLabel(hoverColumn, hoverSide, FALSE);
    hoverColumn = 0;
}

/* "<who> の名前を 決めて下さい" over the grid, as the source shows it first. */
static void prompt(u16 who)
{
    hideCursors();
    TFB_clearTiles(1, 2, 7, 2);                                /* the label moves into the box */
    TFB_clearTiles(8, 11, 16, 7);
    uiFrame(8, 11, 23, 17);
    if (who == 0) uiLabel(T_HERO, 6, 2, 9, 12); else uiLabel(T_HEROINE, 4, 2, 10, 12);
    uiRun(T_OF, 2, 15, 12); uiRun(T_OF_REST, 5, 17, 12);
    uiRun(T_OF + UI_ROW, 2, 15, 13); uiRun(T_OF_REST + UI_ROW, 5, 17, 13);
    uiLabel(T_DECIDE, 10, 2, 12, 15);
    for (u16 i = 0; i < POPUP_FRAMES; i++) host->frame();
    if (who == 0) uiLabel(T_HERO, 6, 2, 1, 2); else uiLabel(T_HEROINE, 4, 2, 2, 2);
    drawGrid();
}

static void sound(u16 which) { if (host->sound) host->sound(which); }

/* Types a glyph, with the source's decision sound (the sixth too). A full name takes no more:
 * returns FALSE, and the source then only moves the cursor to "end", silently. */
static bool putCharacter(u16 raw)
{
    if (neFresh) {
        neFresh = FALSE;
        for (u16 i = 1; i < SAVE_NAME_MAX; i++) neName[i] = SAVE_NAME_END;
    }
    if (neName[SAVE_NAME_MAX - 1] != SAVE_NAME_END) return FALSE;
    neName[nePos] = raw;
    if (nePos + 1 < SAVE_NAME_MAX) nePos++;
    drawName();
    sound(PRF_SOUND_DECIDE);
    return TRUE;
}

/* Removes a glyph, with the source's switch sound; nothing to remove is silent. */
static void backspace(void)
{
    if (neFresh) return;
    if (neName[nePos] == SAVE_NAME_END && nePos > 0) nePos--;
    if (neName[nePos] == SAVE_NAME_END) return;
    neName[nePos] = SAVE_NAME_END;
    drawName();
    sound(PRF_SOUND_SWITCH);
}

static bool nameEmpty(void) { return neName[0] == SAVE_NAME_END; }

static void setMode(u16 mode)
{
    if (mode == neMode) return;
    neMode = mode;
    neTop = 0;
    drawModes();
    drawGrid();
}

/* The side button nearest to a grid row. */
static u16 buttonForRow(s16 row)
{
    for (u16 b = 0; b < 4; b++)
        if (GRID_Y / 8 + 2 * row < BUTTONS[b].row + BUTTONS[b].rows) return b;
    return BUTTON_END;
}

/* A direction held repeats as the source's name entries do (MesenCE): a move as it goes down, the next REPEAT_FIRST
 * frames after, then one every REPEAT_NEXT frames. The moves due are counted while it is held and handed out one a
 * frame, the last ones after it goes up (a slow frame, the grid drawn again, catches up). */
#define REPEAT_FIRST 10
#define REPEAT_NEXT 5
#define DIRECTIONS (BUTTON_UP | BUTTON_DOWN | BUTTON_LEFT | BUTTON_RIGHT)
static u32 repeatAt;
static u16 repeatKeys, repeatPending;

static u16 repeated(u16 edge)
{
    u16 held = joyPrevious & DIRECTIONS;
    if (edge & DIRECTIONS) {
        repeatAt = vtimer + REPEAT_FIRST;
        repeatPending = 0;
        repeatKeys = held;
        return 0;
    }
    if (held) {
        while ((s32)(vtimer - repeatAt) >= 0 && repeatPending < 16) {
            repeatPending++;
            repeatAt += REPEAT_NEXT;
        }
        repeatKeys = held;
    }
    if (!repeatPending) return 0;
    repeatPending--;
    return repeatKeys;
}

enum { WHO_HERO, WHO_HEROINE, WHO_CULPRIT };
static const CulpritCheck *culpritCheck;
static u16 culpritAccept;                 /* a bit per branch of the name check the build has */
static u16 culpritList;                   /* the check's list: its name slot is 2 + list */
static u16 culpritTaken;                  /* the branch the name that closed the entry leads to */
static void (*culpritShow)(void);         /* shows the culprit entry once it is drawn */

static void clearName(void)
{
    neFresh = FALSE;
    for (u16 i = 0; i < SAVE_NAME_MAX; i++) neName[i] = SAVE_NAME_END;
    nePos = 0;
    drawName();
}

/* Edit one name. Returns when "end" is chosen; the culprit's name also has to lead to a branch
 * the build has, and any other is cleared for another try. */
/* The frame the end key was taken (the source times the next fade from it). */
static u32 neEndAt;

static void editName(u16 who)
{
    bool culprit = who == WHO_CULPRIT;
    if (culprit) for (u16 i = 0; i < SAVE_NAME_MAX; i++) neName[i] = SAVE_NAME_END;
    else for (u16 i = 0; i < SAVE_NAME_MAX; i++) neName[i] = prfNames[who][i];
    nePos = 0;
    neMode = culprit ? 1 : 0; neTop = 0; neRow = 0; neColumn = 0; neSide = 0;   /* the culprit: hiragana only */
    hoverColumn = 0;
    TFB_clear();
    while (TFB_isClearing()) host->frame();
    uiFrame(8, 2, 23, 5);
    uiFrame(5, 6, 26, 25);
    if (culprit) uiLabel(T_CULPRIT, 4, 2, 2, 2); else drawModes();
    for (u16 b = 0; b < 4; b++) uiLabel(BUTTONS[b].normal, 2, BUTTONS[b].rows, BUTTON_COLUMN, BUTTONS[b].row);
    drawName();
    drawGrid();
    if (culprit) culpritShow(); else prompt(who);
    placeCursors();
    joyPrevious = JOY_readJoypad(JOY_1);
    neFresh = TRUE;
    repeatAt = vtimer + REPEAT_FIRST;
    repeatPending = 0;
    port_profile_screen = culprit ? SCREEN_CULPRIT : SCREEN_NAME;
    while (TRUE) {
        host->frame();
        u16 edge = pressed();
        edge |= repeated(edge);
        bool moved = FALSE, end = (edge & BUTTON_START) != 0;
        if (!end && (edge & BUTTON_B)) backspace();
        if (end) {
        } else if (neColumn < 0) {                            /* mode labels */
            if ((edge & BUTTON_UP) && neSide > 0) { neSide--; setMode(neSide); moved = TRUE; }
            if ((edge & BUTTON_DOWN) && neSide < 2) { neSide++; setMode(neSide); moved = TRUE; }
            if (edge & (BUTTON_RIGHT | BUTTON_A | BUTTON_C)) { neColumn = 0; moved = TRUE; }
        } else if (neColumn >= GRID_COLUMNS) {                /* buttons */
            if ((edge & BUTTON_UP) && neSide > 0) { neSide--; moved = TRUE; }
            if ((edge & BUTTON_DOWN) && neSide < 3) { neSide++; moved = TRUE; }
            if (edge & BUTTON_LEFT) { neColumn = GRID_COLUMNS - 1; neRow = BUTTON_GRID_ROW[neSide]; moved = TRUE; }
            if (edge & (BUTTON_A | BUTTON_C)) {
                if (neSide == BUTTON_SPACE) { if (!putCharacter(0)) neSide = BUTTON_END; }
                else if (neSide == BUTTON_BACK) backspace();
                else if (neSide == BUTTON_CLEAR) {
                    /* The source plays the switch sound, even for an empty name, and returns the
                     * cursor to the table's first cell. */
                    neFresh = FALSE;
                    for (u16 i = 0; i < SAVE_NAME_MAX; i++) neName[i] = SAVE_NAME_END;
                    nePos = 0;
                    drawName();
                    sound(PRF_SOUND_SWITCH);
                    neColumn = 0; neRow = 0;
                    if (neTop) { neTop = 0; drawGrid(); }
                } else end = TRUE;
                moved = TRUE;
            }
        } else {                                              /* grid */
            if (edge & BUTTON_UP) {
                if (neRow > 0) neRow--;
                else if (neMode == 0 && neTop > 0) { neTop--; drawGrid(); }
                moved = TRUE;
            }
            if (edge & BUTTON_DOWN) {
                if (neRow + 1 < GRID_ROWS) neRow++;
                else if (neMode == 0 && neTop + GRID_ROWS < PRF_KANJI_ROWS) { neTop++; drawGrid(); }
                moved = TRUE;
            }
            if (edge & BUTTON_LEFT) {
                if (neColumn > 0) neColumn--; else if (!culprit) { neColumn = -1; neSide = neMode; }
                moved = TRUE;
            }
            if (edge & BUTTON_RIGHT) {
                if (neColumn + 1 < GRID_COLUMNS) neColumn++;
                else { neColumn = GRID_COLUMNS; neSide = buttonForRow(neRow); }
                moved = TRUE;
            }
            if (edge & (BUTTON_A | BUTTON_C)) {
                /* An empty cell types a space, as the button does (the source). With a full
                 * name the source moves the cursor to "end" instead. */
                if (!putCharacter(cellCode(neRow, neColumn))) { neColumn = GRID_COLUMNS; neSide = BUTTON_END; }
                moved = TRUE;
            }
        }
        if (end) {
            neEndAt = vtimer;
            /* The source plays the decision for a name that is not empty. */
            if (!nameEmpty()) sound(PRF_SOUND_DECIDE);
            if (!culprit) break;
            /* $04:9629 with the check's list, which also says what the text prints for the name. */
            u16 branch = culprit_check(culpritCheck, neName, culpritStored);
            if (branch < 16 && (culpritAccept >> branch) & 1) { culpritTaken = branch; break; }
            clearName();
            moved = TRUE;
        }
        if (moved || (edge & BUTTON_B)) placeCursors();
    }
    waitRelease();
    hideCursors();
    if (culprit) {
        /* $9752 saves the checked name in the list's slot; the text reads it as $101D-$101F. */
        char text[NVL_NAME_BYTES + 1];
        if (nameText(culpritStored, text)) NVL_setName(2 + culpritList, text);
        return;
    }
    /* Keep the characters in order; an empty name falls back to the default. */
    u16 n = 0;
    for (u16 i = 0; i < SAVE_NAME_MAX; i++) if (neName[i] != SAVE_NAME_END) prfNames[who][n++] = neName[i];
    for (; n < SAVE_NAME_MAX; n++) prfNames[who][n] = SAVE_NAME_END;
    PRF_setNames((const u16 (*)[SAVE_NAME_MAX])prfNames);
}

static void nameEntry(void)
{
    TFB_clear();
    host->fadeOut(FADE_FRAMES);
    u16 background = host->background("PROFILE_PENSION");
    host->fadeIn(background, FADE_FRAMES);
    spriteTile = TILE_USER_INDEX + back_numtiles[background];
    PAL_setColor(UI_DARK, RGB24_TO_VDPCOLOR(0x424242));    /* source (8,8,8) */
    PAL_setColor(UI_GRAY, RGB24_TO_VDPCOLOR(0x7B7B7B));    /* (15,15,15) */
    PAL_setColor(UI_GREEN, RGB24_TO_VDPCOLOR(0x00A500));   /* (0,20,0) */
    loadGreenPatterns();
    editName(0);
    editName(1);
    TFB_clear();
    while (TFB_isClearing()) host->frame();
    PAL_setColor(INK_NAME, NAME_COLOR);
}

/* ---- The culprit's name ----------------------------------------------- */

static u32 culpritStart;
static u16 culpritShowFrames, culpritInk, culpritShadow;


static void setCulpritColors(bool on)
{
    PAL_setColor(UI_DARK, on ? RGB24_TO_VDPCOLOR(0x424242) : 0);
    PAL_setColor(UI_GRAY, on ? RGB24_TO_VDPCOLOR(0x7B7B7B) : 0);
    PAL_setColor(UI_GREEN, on ? RGB24_TO_VDPCOLOR(0x00A500) : 0);
    PAL_setColor(INK_TEXT, on ? culpritInk : 0);
    PAL_setColor(TFB_SHADOW_PAL_IDX, on ? culpritShadow : 0);
}

/* The entry is drawn in black and appears at once, when the source shows it. */
static void showCulprit(void)
{
    host->frame();
    while (vtimer - culpritStart < culpritShowFrames) host->frame();
    setCulpritColors(TRUE);
}

u32 PRF_culprit(const PrfHost *h, u16 tiles, u16 list, u16 accept, u16 showFrames, u16 *taken)
{
    host = h;
    culpritStart = vtimer;
    culpritShowFrames = showFrames;
    CulpritCheck check = {PRF_CULPRIT_DROP, PRF_CULPRIT_SUFFIXES, PRF_CULPRIT_NAMES, PRF_CULPRIT_SEPARATOR,
                          PRF_CULPRIT_RESULTS[list < PRF_CULPRIT_LISTS ? list : 0]};
    culpritCheck = &check;
    culpritAccept = accept;
    culpritList = list < PRF_CULPRIT_LISTS ? list : 0;
    culpritTaken = 0;
    culpritShow = showCulprit;
    culpritInk = PAL_getColor(INK_TEXT);
    culpritShadow = PAL_getColor(TFB_SHADOW_PAL_IDX);
    setCulpritColors(FALSE);
    spriteTile = tiles;
    loadGreenPatterns();
    VDP_setVerticalScroll(BG_A, -1);   /* source BG3VOFS, as on the name screens */
    editName(WHO_CULPRIT);
    u32 ended = neEndAt;
    /* The source drops the entry at once. */
    PAL_setColor(UI_DARK, 0); PAL_setColor(UI_GRAY, 0); PAL_setColor(UI_GREEN, 0);
    PAL_setColor(INK_TEXT, 0); PAL_setColor(TFB_SHADOW_PAL_IDX, 0);
    host->frame();
    TFB_clear();
    while (TFB_isClearing()) host->frame();
    VDP_setVerticalScroll(BG_A, 0);
    PAL_setColor(INK_TEXT, culpritInk);
    PAL_setColor(TFB_SHADOW_PAL_IDX, culpritShadow);
    port_profile_screen = SCREEN_NONE;
    if (taken) *taken = culpritTaken;
    return ended;
}

/* ---- Flow -------------------------------------------------------------- */

void PRF_run(const PrfHost *h, PrfResult *result)
{
    enum SaveStatus status[SAVE_BOOKS];
    SaveRecord record[SAVE_BOOKS];
    host = h;
    joyPrevious = JOY_readJoypad(JOY_1);
    VDP_setVerticalScroll(BG_A, -1);   /* source BG3VOFS: text one line down */
    u16 book = 0;
    u32 decided = 0;
bookmarks:
    for (u16 b = 0; b < SAVE_BOOKS; b++) {
        status[b] = savegame_load(b, &record[b]);
        if (status[b] == SAVE_VALID && !host->resumable(&record[b])) status[b] = SAVE_INCOMPATIBLE;
    }
    book = chooseBookmark(book, status, record);
    /* The source starts the name screen music as soon as a bookmark is chosen. */
    host->music(0);
    bool saved = status[book] == SAVE_VALID;
    PRF_setNames(saved ? (const u16 (*)[SAVE_NAME_MAX])record[book].names : NULL);
    enterWelcome();
    Menu menu = welcomeMenu(status[book], &record[book]);
    while (TRUE) {
        drawWelcome();
        port_profile_screen = SCREEN_WELCOME;
        u16 choice = menu.strips[runMenu(&menu, FALSE)];
        decided = vtimer;
        if (choice == PRF_RENAME) {
            nameEntry();
            menu.selected = 0;
            continue;
        }
        if (choice == PRF_ERASE) {
            if (confirmErase()) {
                savegame_erase(book);
                TFB_clear();
                host->fadeOut(FADE_FRAMES);
                goto bookmarks;
            }
            continue;
        }
        result->resume = FALSE;
        if (saved) {
            u16 where = chooseResume();
            decided = vtimer;
            if (where == 0xFFFF) continue;
            result->resume = where == 0;
        }
        break;
    }
    TFB_clear();
    while (TFB_isClearing()) host->frame();
    port_profile_screen = SCREEN_NONE;
    host->music(2 * FADE_FRAMES);
    if (result->resume) {
        host->fadeOut(2 * FADE_FRAMES);
    } else {
        host->fadeOut(START_FADE_FRAMES);
        while (vtimer - decided < START_STORY_FRAMES) host->frame();
    }
    VDP_setVerticalScroll(BG_A, 0);
    result->book = book;
    result->status = status[book];
    result->record = record[book];
}

#else

void PRF_run(const PrfHost *h, PrfResult *result)
{
    result->book = 0;
    result->status = savegame_load(0, &result->record);
    if (result->status == SAVE_VALID && !h->resumable(&result->record)) result->status = SAVE_INCOMPATIBLE;
    result->resume = result->status == SAVE_VALID;
    PRF_setNames(result->resume ? (const u16 (*)[SAVE_NAME_MAX])result->record.names : NULL);
}

u32 PRF_culprit(const PrfHost *h, u16 tiles, u16 list, u16 accept, u16 showFrames, u16 *taken)
{
    (void)h; (void)tiles; (void)list; (void)accept; (void)showFrames;
    if (taken) *taken = 0;
    return vtimer;
}

#endif

/* ---- Choice log -------------------------------------------------------- */

#if PRF_CHOICE_FIELDS && PRF_CHOICE_FIELDS != SAVE_CHOICE_FIELDS
#error "The source's choice log has another count of fields than the save keeps"
#endif
#if PRF_CHOICE_FIELDS && PRF_CHOICE_UNSEEN_COUNT > SAVE_CHOICE_EDITS
#error "An ending takes back more items than one save can edit"
#endif

void PRF_choiceEdit(SaveChoiceEdit *edit, u16 field, u16 option, u16 count)
{
#if PRF_CHOICE_FIELDS
    if (field >= 1 && field <= PRF_CHOICE_FIELDS && count >= 2 && count <= 5 && option < count) {
        edit->field = field;
        edit->keep = 0xF8;
        edit->put = (option + 1) | PRF_CHOICE_ITEM_BITS[option + 1] | PRF_CHOICE_FILL[count];
        return;
    }
#else
    (void)field; (void)option; (void)count;
#endif
    edit->field = 0; edit->keep = 0xFF; edit->put = 0;
}

void PRF_unseenEdits(SaveChoiceEdits *edits, const u8 persistent[SAVE_FLAG_BYTES])
{
    edits->count = 0;
#if PRF_CHOICE_FIELDS
    for (u16 i = 0; i < PRF_CHOICE_UNSEEN_COUNT; i++) {
        u16 flag = PRF_CHOICE_UNSEEN[i][0];
        if (persistent[flag >> 3] & (1 << (flag & 7))) continue;
        SaveChoiceEdit *edit = &edits->edit[edits->count++];
        edit->field = PRF_CHOICE_UNSEEN[i][1];
        edit->keep = (u8)~PRF_CHOICE_ITEM_BITS[PRF_CHOICE_UNSEEN[i][2]];
        edit->put = 0;
    }
#else
    (void)persistent;
#endif
}
