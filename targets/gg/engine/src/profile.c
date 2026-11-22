/* Game Gear runtime: the bookmark and name check screens (docs/gg.md).
 *
 * converter/gg/gg_profile.py packs the screens: a tile pool, 360 cells per
 * screen (pool index, bit 15 = palette 1) and every CRAM the screens use. Every
 * window cell has its own VRAM tile (1-360, as in text.c). A screen change
 * lists the cells that differ (upload.s find_changes, about half a frame) and
 * uploads up to PROFILE_CELLS_PER_FRAME of them a frame at a rate the VDP accepts
 * during the display. A change made after a frame's tick() starts uploading in
 * the next one, so a cursor blink scheduled two frames ahead shows on its frame.
 *
 * This file is code and constants in bank 1, which main.c maps into slot 1
 * (gg_rom.BANKED_SOURCES): it reads its data through slot 2 only and calls
 * nothing that maps slot 1.
 *
 * The screens follow the source's frames after the title's black frame (layout.h:
 * PROFILE_* from gg_profile.FRAMES): bookmarks; a choice cuts to black, the pension
 * fades in, the text appears; "start" clears the text, the pension fades out and the
 * story follows. The fades are CRAM tables made by the converter.
 * "Change the names" does nothing yet (the name entry comes later).
 */
#include "layout.h"
#include "text.h"
#include "profile.h"
#include "sound.h"
#include <string.h>

__sfr __at 0xBF vdp_control;
__sfr __at 0xBE vdp_data;
__sfr __at 0xDC pad_port;
__sfr __at 0x00 start_port;

#define CELLS 360
#define COLUMNS 20
#define WINDOW_ROW 3
#define WINDOW_COLUMN 6
#define FIRST_SLOT 1

enum { BOOKMARK_0, BOOKMARK_1, BOOKMARK_2, PENSION, START_ON, START_OFF, RENAME_ON, RENAME_OFF };

extern volatile unsigned int vblank_count;

unsigned int profile_shown[CELLS];              /* pool index | palette << 15 of every cell; 0xFFFF unknown */
unsigned int profile_changes[CELLS];            /* cells that differ from the target, in screen order */
static const unsigned int *target;              /* the target screen's cells (PROFILE_BANK in slot 2) */
static unsigned int change_count, change_next;
static const unsigned char row_of[CELLS] = PROFILE_CELL_ROWS;
static unsigned char pad_before;
unsigned char profile_screen;                   /* screen shown or being shown (verification) */
unsigned char profile_pressed;                  /* buttons newly pressed in the last frame */

static const unsigned int *pack_words(void)
{
    *(volatile unsigned char *)0xFFFF = PROFILE_BANK;
    return (const unsigned int *)0x8000;
}

static unsigned int power_on_frame(void)
{
    return vblank_count + BOOT_FRAME_OFFSET;
}

static void cram(unsigned char index)
{
    const unsigned int *header = pack_words();
    const unsigned char *p = (const unsigned char *)0x8000 + header[2] + (index << 6);
    unsigned char k;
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

static void show(unsigned char screen)
{
    const unsigned int *header = pack_words();
    target = (const unsigned int *)(0x8000 + header[3]) + screen * CELLS;
    profile_screen = screen;
    change_next = 0;
    change_count = find_changes(target);
}

/* Upload up to PROFILE_CELLS_PER_FRAME of the cells that differ from the target screen. */
static void step(void)
{
    unsigned char count = 0;
    unsigned int pool = pack_words()[4];
    while (change_next < change_count && count < PROFILE_CELLS_PER_FRAME) {
        unsigned int cell = profile_changes[change_next++];
        unsigned int want, offset, slot, address;
        unsigned char row, column;
        *(volatile unsigned char *)0xFFFF = PROFILE_BANK;
        want = target[cell];
        offset = pool + ((want & 0x7FFF) << 5);                 /* tiles never cross a bank */
        slot = FIRST_SLOT + cell;
        address = slot << 5;
        row = row_of[cell];
        column = cell - (row << 4) - (row << 2);
        *(volatile unsigned char *)0xFFFF = PROFILE_BANK + (offset >> 14);
        __asm__("di");
        vdp_control = address & 0xFF;
        vdp_control = 0x40 | (address >> 8);
        upload_tile((const unsigned char *)(0x8000 + (offset & 0x3FFF)));
        address = 0x3800 + (((WINDOW_ROW + row) << 5) + WINDOW_COLUMN + column) * 2;
        vdp_control = address & 0xFF;
        vdp_control = 0x40 | (address >> 8);
        vdp_data = slot & 0xFF;
        vdp_data = (slot >> 8) | ((want >> 12) & 0x08);
        __asm__("ei");
        profile_shown[cell] = want;
        count++;
    }
}

/* One frame: wait for VBlank, upload screen changes, read the buttons. */
static void tick(void)
{
    unsigned char now;
    wait_vblank();
    step();
    now = (~pad_port & 0x30) | (~start_port & 0x80);
    profile_pressed = now & ~pad_before;
    pad_before = now;
}

/* Run frames until changes made now become visible on power-on frame `frame`. */
static void until(unsigned int frame)
{
    while (power_on_frame() + 1 < frame) tick();
}

static void load(unsigned char screen)
{
    unsigned int cell;
    memset(profile_shown, 0xFF, sizeof(profile_shown));
    show(screen);
    for (cell = 0; cell < (CELLS + PROFILE_CELLS_PER_FRAME - 1) / PROFILE_CELLS_PER_FRAME; cell++) tick();
}

void profile_run(void)
{
    unsigned int next, chosen, start;
    unsigned char selected = 0, item = 0, k, on = 1;

    /* Bookmarks: loaded with the display off, shown on the source's frame. */
    display(0);
    load(BOOKMARK_0);
    until(PROFILE_BOOKMARKS);
    cram(PROFILE_CRAM_BOOKMARKS);
    display(1);
    tick();
    for (;;) {
#if TEXT_AUTO
        if (power_on_frame() + 1 >= PROFILE_BOOKMARKS + PROFILE_AUTO_FRAMES) {
            chosen = power_on_frame() + 1;
            break;
        }
#else
        /* Button 1, button 2 or Start. Like the source, the frame the button went down counts. */
        if (profile_pressed & 0xB0) {
            chosen = power_on_frame();
            break;
        }
        {
            unsigned char direction = (~pad_port) & 0x03;   /* up 1, down 2 */
            static unsigned char held;
            if (direction && !held) {
                if ((direction & 1) && selected) selected--;
                else if ((direction & 2) && selected < 2) selected++;
                show(BOOKMARK_0 + selected);
            }
            held = direction;
        }
#endif
        tick();
    }

    /* The choice starts the name screens' song, cuts the screen; the pension fades in,
     * then the text appears. */
    music_play(MUSIC_PROFILE, 0);
    until(chosen + PROFILE_CUT);
    cram(PROFILE_CRAM_BLACK);
    display(0);
    load(PENSION);
    for (k = 0; k < PROFILE_FADE_IN_STEPS; k++) {
        until(chosen + PROFILE_FADE_IN + k);
        cram(PROFILE_CRAM_FADE_IN + k);
        if (!k) display(1);
    }
    until(chosen + PROFILE_TEXT);
    cram(PROFILE_CRAM_CHECK);
    show(START_ON);
    next = chosen + PROFILE_TEXT + PROFILE_BLINK_FRAMES;
    for (;;) {
        /* A change made now shows two frames on (see the top). */
        if ((int)(power_on_frame() + 2 - next) >= 0) {
            next += PROFILE_BLINK_FRAMES;
            on = !on;
            show(item ? (on ? RENAME_ON : RENAME_OFF) : (on ? START_ON : START_OFF));
        }
        tick();
#if TEXT_AUTO
        if (power_on_frame() + 1 >= chosen + PROFILE_TEXT + PROFILE_AUTO_FRAMES) {
            start = power_on_frame() + 1;
            break;
        }
#else
        if (profile_pressed & 0xB0) {
            if (!item) {
                start = power_on_frame();
                break;
            }
            /* "Change the names": the name entry comes later; the default names stay. */
        }
        {
            unsigned char direction = (~pad_port) & 0x03;
            static unsigned char held_menu;
            if (direction && !held_menu) {
                item = (direction & 2) ? 1 : 0;
                on = 1;
                next = power_on_frame() + 2 + PROFILE_BLINK_FRAMES;
                show(item ? RENAME_ON : START_ON);
            }
            held_menu = direction;
        }
#endif
    }

    /* "Start": the text goes (from start + PROFILE_CLEAR, a change shows two frames on),
     * the pension fades out, then the story. */
    until(start + PROFILE_CLEAR - 1);
    show(PENSION);
    for (k = 0; k < PROFILE_FADE_OUT_STEPS; k++) {
        until(start + PROFILE_FADE_OUT + k);
        cram(PROFILE_CRAM_FADE_OUT + k);
        if (!k) music_fade(0, PROFILE_FADE_OUT_STEPS, 1);   /* the song fades with the pension */
    }
    until(start + PROFILE_STORY);
    profile_screen = 0xFF;
}
