/* Game Gear runtime: starting, fading and stopping the songs (the player is music.s).
 *
 * The song table (MUSIC_SONGS: bank from MUSIC_BANK and address in slot 2) and
 * the fade table (MUSIC_FADE: PSG attenuation at each of the source's volume
 * levels 0-128) come from converter/gg/gg_music.py. See docs/gg.md.
 */
#include "layout.h"
#include "sound.h"

const unsigned char music_fade_table[129] = MUSIC_FADE;
static const unsigned int songs[MUSIC_COUNT][2] = MUSIC_SONGS;

extern unsigned char music_bank, music_start_bank;
extern unsigned char *music_ptr, *music_start_ptr;
extern int music_step;
extern unsigned int music_ramp;
void music_volumes(void);
void music_silence(void);
extern unsigned char music_target, music_end;
extern unsigned int music_level;

/* Moves the level to target (0-128) in frames frames (at least 1); stop: stop the song then. */
static void ramp(unsigned char target, unsigned int frames, unsigned char stop)
{
    if (!frames) frames = 1;
    music_target = target;
    music_end = stop;
    music_step = (int)((((long)target << 8) - (long)music_level) / (long)frames);
    music_ramp = frames;
}

/* Starts song from its beginning in the next frame; fade_in: frames from silence to the full level (0: at once). */
void music_play(unsigned char song, unsigned int fade_in)
{
    __asm__("di");
    music_start_bank = music_bank = MUSIC_BANK + songs[song][0];
    music_start_ptr = music_ptr = (unsigned char *)songs[song][1];
    music_wait = 1;
    music_ramp = 0;
    music_end = 0;
    music_level = fade_in ? 0 : 128 << 8;
    music_volumes();
    if (fade_in) ramp(128, fade_in, 0);
    __asm__("ei");
}

/* Moves the song's level to target (0-128) in frames frames; stop: stop the song at the end. */
void music_fade(unsigned char target, unsigned int frames, unsigned char stop)
{
    __asm__("di");
    if (music_wait) ramp(target, frames, stop);
    __asm__("ei");
}

/* Stops the song at once and silences its channels. */
void music_stop(void)
{
    __asm__("di");
    music_silence();
    __asm__("ei");
}
