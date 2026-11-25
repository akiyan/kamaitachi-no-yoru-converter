/* MSX runtime: the screens before the story (the logo, the copyright and the title) as one frame
 * stream (converter/msx/msx_front.py, msx_video.py; docs/msx.md). Each group of operations runs on
 * its frame, after the frame interrupt (palette writes first, in the blank), then the stream waits
 * for the next group's frame: a group that takes longer than its frames delays only itself. CPU
 * writes go on while the VDP copies (the encoder keeps them off the rows a copy writes).
 *
 *   0x01 n, n x (entry, rb, g)                  palette entries
 *   0x02 x/2, y (2), bytes, rows, data           rows of a rectangle (y: 256 x page + row)
 *   0x03 sx/2, sy (2), dx/2, dy (2), bytes, rows HMMM copy
 *   0x04 page                                    show the page
 *   0x05 address (3), count (2), data            bytes to VRAM from the address on
 *   0x06 song, frames (2)                        start a song
 *   0x07 level, frames (2), stop                 the song's volume to level
 *   0x80 | n                                     the next group runs n frames later
 *   0xFE                                         the next bank; 0xFF the end
 *
 * A press while the title is held (stream frames FRONT_TITLE_READY until its closing fade, FRONT_TITLE_FADE)
 * goes on to the fade, as the source's: its first step TITLE_PRESS_TO_FADE frames after the press (the
 * stream from FRONT_TITLE_FADE_ADDRESS: nothing changes in between, msx_front checks), the song's fade
 * TITLE_MUSIC_PRESS_DELAY frames after the black over TITLE_MUSIC_PRESS_FRAMES (gg_boot measured them on the
 * source), and so the bookmark screen comes as much earlier (2026-11-25: until then the MSX took no press
 * there and its title ran its whole 1,989 frames, 7 s longer than the source's in the comparisons).
 */
#include "layout.h"
#include "bank.h"
#include "front.h"
#include "music.h"
#include "text.h"
#include "vdp.h"

#if FRONT

#define DATA_WINDOW 0x8000U
#define TITLE_PRESS_TO_FADE 3
#define TITLE_MUSIC_PRESS_DELAY 22
#define TITLE_MUSIC_PRESS_FRAMES 50

extern volatile unsigned int frames;
extern unsigned int fr_y;
extern unsigned char fr_x, fr_n, fr_rows;
extern const unsigned char *fr_src;
void front_rows(void);                  /* out.s */

static const unsigned char *pos;
static unsigned char bank;

static unsigned int now(void)
{
    unsigned int n;
    __asm__("di");
    n = frames;
    __asm__("ei");
    return n;
}

static unsigned int word(void)
{
    unsigned int w = pos[0] | (pos[1] << 8);
    pos += 2;
    return w;
}

void front_play(void)
{
    unsigned int target = now(), start = target, f;
    unsigned char pressed = 0, held = msx_trigger(), down, blank = 0;
    bank = FRONT_BANK;
    data_bank(bank);
    pos = (const unsigned char *)DATA_WINDOW;
    for (;;) {
        unsigned char op = *pos++;
        if (op == 0xFF)
            break;
        if (op == 0xFE) {
            data_bank(++bank);
            pos = (const unsigned char *)DATA_WINDOW;
            continue;
        }
        if (op & 0x80) {
            target += op & 0x7F;
            blank = 0;
            while ((int)(now() - target) < 0) {
                __asm__("halt");
                blank = 1;                      /* the group starts just after the frame interrupt */
                if (pressed)
                    continue;
                down = msx_trigger();
                f = now() - start;
                if (down && !held && f >= FRONT_TITLE_READY && f + TITLE_PRESS_TO_FADE < FRONT_TITLE_FADE) {
                    pressed = 1;
                    bank = FRONT_BANK + FRONT_TITLE_FADE_BANK;
                    data_bank(bank);
                    pos = (const unsigned char *)FRONT_TITLE_FADE_ADDRESS;
                    target = now() + TITLE_PRESS_TO_FADE;
                    while ((int)(now() - target) < 0)
                        __asm__("halt");
                    break;
                }
                held = down;
            }
            continue;
        }
        switch (op) {
        case 1: {
            unsigned char n = *pos++;
            while (n--) {
                vdp_palette_entry(pos[0], pos[1], pos[2]);
                pos += 3;
            }
            break;
        }
        case 2:                             /* beside a running copy: never on its rows */
            fr_x = *pos++;
            fr_y = word();
            fr_n = *pos++;
            fr_rows = *pos++;
            fr_src = pos;
            front_rows();
            pos = fr_src;
            break;
        case 3: {
            unsigned char sx = *pos++;
            unsigned int sy = word();
            unsigned char dx = *pos++;
            unsigned int dy = word();
            unsigned char nbytes = *pos++, rows = *pos++;
            vdp_hmmm(2U * sx, sy, 2U * dx, dy, 2U * nbytes, rows);
            break;
        }
        case 4:
            /* a page made while another showed (the logo's double-buffered slide, msx_front): shown once the
               VDP has made it and at a frame's start, so that no frame shows it half made or two pictures
               (a picture that took longer than its frame shows a frame later) */
            if (vdp_command_busy() || !blank) {
                vdp_wait();
                __asm__("halt");        /* a late group (the frame before overran): the page and its colours
                                           change together in the next blank (2026-11-25: a frame interrupt
                                           between the two showed the page with the frame before's colours) */
            }
            vdp_show_page(*pos++);
            break;
        case 5: {
            unsigned long address = pos[0] | ((unsigned long)pos[1] << 8) | ((unsigned long)pos[2] << 16);
            unsigned int count;
            pos += 3;
            count = word();
            vdp_fast_write(address, pos, count);    /* a hidden page */
            pos += count;
            break;
        }
        case 6: {
            unsigned char song = *pos++;
            music_play(song, word());
            break;
        }
        case 7: {
            unsigned char level = *pos++;
            unsigned int n = word();
            if (pressed)
                music_fade_later(level, TITLE_MUSIC_PRESS_FRAMES, *pos++, TITLE_MUSIC_PRESS_DELAY);
            else
                music_fade(level, n, *pos++);
            break;
        }
        default:
            return;
        }
    }
    vdp_wait();
}

#endif
