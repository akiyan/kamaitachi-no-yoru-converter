/* Play the power-on VDP stream from bank 1. Return the bookmark screen's frame. */
#include "layout.h"
#include "text.h"
#include "sound.h"

extern volatile unsigned int vblank_count;
extern unsigned char player_bank;
extern unsigned char *player_ptr;
extern unsigned int boot_played, boot_frame;

void player_frame(void);

#if !TEXT_AUTO
__sfr __at 0xDC pad_port;
__sfr __at 0x00 start_port;
#endif

/* The source starts lowering brightness three frames after the press. Its audio
 * fade then starts 23 frames after black instead of immediately after black. */
#define TITLE_PRESS_TO_FADE 3
#define TITLE_MUSIC_PRESS_DELAY 22
#define TITLE_MUSIC_PRESS_FRAMES 50

unsigned int boot_run(void)
{
    unsigned int advance = 0, music_fade_at;
    unsigned char title_music = 0;
#if !TEXT_AUTO
    unsigned char previous = 0;
#endif

    while (boot_played < BOOT_FRAMES) {
        wait_vblank();
        boot_frame = vblank_count + BOOT_FRAME_OFFSET;
        /* Music started now plays its first frame in the next VBlank. */
        if (!title_music && boot_frame + 1 >= MUSIC_TITLE_START) {
            music_play(MUSIC_TITLE, 0);
            title_music = 1;
        }
#if !TEXT_AUTO
        {
            unsigned char now = (~pad_port & 0x30) | (~start_port & 0x80);
            if ((now & ~previous) && !advance && boot_frame >= BOOT_TITLE_READY
                && boot_frame + TITLE_PRESS_TO_FADE < BOOT_TITLE_FADE_FRAME) {
                /* The picture is already the final title: only the following
                 * palette writes are needed to play its original fade. */
                advance = BOOT_TITLE_FADE_FRAME - boot_frame - TITLE_PRESS_TO_FADE;
                boot_played = BOOT_TITLE_FADE_FRAME - BOOT_FIRST_FRAME;
                player_bank = BOOT_BANK + BOOT_TITLE_FADE_BANK;
                player_ptr = (unsigned char *)BOOT_TITLE_FADE_ADDRESS;
            }
            previous = now;
        }
#endif
        /* The commands played now are visible on the next frame. */
        if (boot_frame + 1 + advance >= BOOT_FIRST_FRAME + boot_played) {
            __asm__("di");
            player_frame();
            __asm__("ei");
            boot_played++;
        }
    }
    music_fade_at = MUSIC_TITLE_FADE - advance;
    if (advance) music_fade_at += TITLE_MUSIC_PRESS_DELAY;
    while (vblank_count + BOOT_FRAME_OFFSET + 1 < music_fade_at) wait_vblank();
    music_fade(0, advance ? TITLE_MUSIC_PRESS_FRAMES : MUSIC_TITLE_FADE_FRAMES, 1);
    return PROFILE_BOOKMARKS - advance;
}
