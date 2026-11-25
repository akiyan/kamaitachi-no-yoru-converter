/* Game Gear runtime: starting, fading and stopping the songs and the sound effects (the player is psg.s).
 *
 * The song table (MUSIC_SONGS: bank from MUSIC_BANK and address in slot 2;
 * MUSIC_CHANNELS: the parts each song uses), the
 * fade table (MUSIC_FADE: PSG attenuation at each of the source's volume levels
 * 0-128) and the effect table (SFX_SOUNDS: bank from SFX_BANK, address, the loop's
 * bank (0: none) and address, the channel mask) come from converter/gg/gg_music.py
 * and gg_sfx.py. A looping effect plays on layer 1, a one-shot on layer 2; a new
 * effect replaces the one on its layer. A loop is silent while a song that uses
 * one of its parts plays; only a one-shot comes before the song. A loop tagged
 * LAYERED (the stabbing route's 36) plays on layer 2, over the ambience started
 * after it on layer 1. See docs/gg.md.
 */
#include "layout.h"
#include "sound.h"

#define LAYER 21
#define LAYERED 0x40            /* in an effect's mask (gg_sfx.LAYERED) */
#define CHANNELS 0x0F
enum { L_WAIT, L_BANK, L_PTR, L_LOOP_BANK = 4, L_LOOP_PTR, L_MASK = 7, L_TONE, L_NOISE = 14, L_ATTEN, L_ELAPSED = 19 };

const unsigned char music_fade_table[129] = MUSIC_FADE;
static const unsigned int songs[MUSIC_COUNT][2] = MUSIC_SONGS;
static const unsigned char song_channels[MUSIC_COUNT] = MUSIC_CHANNELS;
#define SLOT1 (*(volatile unsigned char *)0xFFFE)
unsigned char layer_effect[3] = {0xFF, 0xFF, 0xFF};             /* the effect on layers 1 and 2 */
unsigned char switch_loop = 0xFF, switch_ending;                /* a switch waiting for the loop's turn */
unsigned int switch_at;                                         /* the loop's frame (elapsed) to switch at */
unsigned char section_song = 0xFF;                              /* a song's next part waiting (sound_data.c) */

extern unsigned char sound_layers[3 * LAYER];
extern int music_step;
extern unsigned int music_ramp, music_level;
extern unsigned char music_target, music_end;
void music_volumes(void);
void music_silence(void);
void sound_recompute(unsigned char mask);
void pcm_play(unsigned char bank, unsigned int address, unsigned int count) __sdcccall(0);

/* Moves the level to target (0-128) in frames frames (at least 1); stop: stop the song then. */
static void ramp(unsigned char target, unsigned int frames, unsigned char stop)
{
    if (!frames) frames = 1;
    music_target = target;
    music_end = stop;
    music_step = (int)((((long)target << 8) - (long)music_level) / (long)frames);
    music_ramp = frames;
}

/* A layer plays the stream from bank, address (its loop at loop_bank, loop: 0 none) on the channels in mask. */
static void start(unsigned char *layer, unsigned char bank, unsigned int address, unsigned char loop_bank,
                  unsigned int loop, unsigned char mask)
{
    unsigned char k;
    layer[L_BANK] = bank;
    *(unsigned int *)(layer + L_PTR) = address;
    layer[L_LOOP_BANK] = loop_bank;
    *(unsigned int *)(layer + L_LOOP_PTR) = loop;
    layer[L_MASK] = mask;
    for (k = 0; k < 6; k++) layer[L_TONE + k] = 0;
    layer[L_NOISE] = 0;
    for (k = 0; k < 4; k++) layer[L_ATTEN + k] = 15;
    *(unsigned int *)(layer + L_ELAPSED) = 0;
    layer[L_WAIT] = 1;
}

/* Starts song from its beginning in the next frame; fade_in: frames from silence to the full level (0: at once). */
void music_play(unsigned char song, unsigned int fade_in)
{
    __asm__("di");
    start(sound_layers, MUSIC_BANK + songs[song][0], songs[song][1], MUSIC_BANK + songs[song][0], songs[song][1],
          song_channels[song]);
    music_ramp = 0;
    music_end = 0;
    music_level = fade_in ? 0 : 128 << 8;
    music_volumes();
    if (fade_in) ramp(128, fade_in, 0);
    if (sound_layers[LAYER + L_WAIT]) sound_recompute(sound_layers[LAYER + L_MASK]);
    __asm__("ei");
}

/* Moves the song's level to target (0-128) in frames frames; stop: stop the song at the end. */
void music_fade(unsigned char target, unsigned int frames, unsigned char stop)
{
    __asm__("di");
    if (sound_layers[L_WAIT]) ramp(target, frames, stop);
    __asm__("ei");
}

/* Stops the song at once and silences its channels. */
void music_stop(void)
{
    __asm__("di");
    music_silence();
    __asm__("ei");
}

/* Starts an effect from its beginning in the next frame, on its layer. */
void sound_play(unsigned char effect)
{
    const Effect *e = &sound_effects[effect];
    unsigned char saved = SLOT1, which, *layer, before;
    __asm__("di");
    SLOT1 = 1;
    which = e->loop_bank && !(e->mask & LAYERED) ? 1 : 2;
    layer = sound_layers + which * LAYER;
    before = layer[L_WAIT] ? layer[L_MASK] : 0;
    if (e->mask == 0x80) {
        layer[L_WAIT] = 0;
        sound_recompute(before);
        pcm_play(SFX_BANK + e->bank, e->address, e->loop);
        SLOT1 = saved;
        __asm__("ei");
        return;
    }
    start(layer, SFX_BANK + e->bank, e->address, e->loop_bank ? SFX_BANK + e->loop_bank - 1 : 0, e->loop,
          e->mask & CHANNELS);
    layer_effect[which] = effect;
    sound_recompute(before | (e->mask & CHANNELS));
    SLOT1 = saved;
    __asm__("ei");
}

/* Stops the effect if it plays; its channels go back to the layers below. */
void sound_stop(unsigned char effect)
{
    unsigned char which = layer_effect[1] == effect ? 1 : 2;
    unsigned char *layer = sound_layers + which * LAYER;
    __asm__("di");
    if (layer_effect[which] == effect && layer[L_WAIT]) {
        layer[L_WAIT] = 0;
        sound_recompute(layer[L_MASK]);
    }
    __asm__("ei");
}

/* Whether the effect still plays and has played fewer than frames frames (an ending waiting for its
 * switch plays). */
unsigned char sound_playing(unsigned char effect, unsigned int frames)
{
    unsigned char which = layer_effect[1] == effect ? 1 : 2;
    const unsigned char *layer = sound_layers + which * LAYER;
    unsigned char playing;
    if (effect == switch_ending && switch_loop != 0xFF) return 1;
    __asm__("di");
    playing = layer_effect[which] == effect && layer[L_WAIT] && *(const unsigned int *)(layer + L_ELAPSED) < frames;
    __asm__("ei");
    return playing;
}

/* The switch sound_switch (sound_data.c) set, once its loop has reached the turn (or stopped). */
void sound_switch_frame(void)
{
    if (switch_loop == 0xFF || sound_playing(switch_loop, switch_at)) return;
    sound_stop(switch_loop);
    switch_loop = 0xFF;
    sound_play(switch_ending);
}
