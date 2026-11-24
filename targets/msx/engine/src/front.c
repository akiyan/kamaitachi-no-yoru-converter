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
 */
#include "layout.h"
#include "bank.h"
#include "front.h"
#include "music.h"
#include "vdp.h"

#if FRONT

#define DATA_WINDOW 0x8000U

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
    unsigned int target = now();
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
            while ((int)(now() - target) < 0)
                __asm__("halt");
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
