/* The effect table lives in bank 1, and so does sound_switch (slot 0 is nearly full). Sound frame
 * interrupts use the live layer state in RAM. */
#include "layout.h"
#include "sound.h"

const Effect sound_effects[SFX_COUNT] = SFX_SOUNDS;

#define LAYER 21
#define L_WAIT 0
#define L_LOOP_BANK 4
#define L_LOOP_PTR 5
#define L_ELAPSED 19
extern unsigned char sound_layers[], layer_effect[3], switch_loop, switch_ending, section_song, music_end;
extern unsigned int switch_at;
static unsigned int section_at, section_from;   /* the frame (the song's elapsed) and the song's start */
static unsigned char section_bank;

/* The first frame at or after elapsed that is at or after a turn point + k x period (1/16 frames). */
static unsigned int next_turn(unsigned int elapsed, unsigned int point, unsigned int period)
{
    unsigned int at = point >> 4;
    unsigned char frac = point & 15, step = period & 15;
    while (at < elapsed) {
        frac += step;
        at += (period >> 4) + (frac >> 4);
        frac &= 15;
    }
    return at + (frac != 0);
}

/* OP_SOUND_SWITCH's loop, ending, then period, point and first (2 bytes each, gg_sfx.switch_turns):
 * the ending (a one-shot) replaces the loop where the source's driver switches, at the loop's next turn,
 * the first of point + k x period (1/16 frames of the loop's elapsed frames) not before now; when the
 * loop has not reached point yet and first is given, at frame first. sound_tasks does
 * it then. period 0, or a loop that no longer plays: at once. */
void sound_switch(const unsigned char *args)
{
    unsigned char loop = args[0], ending = args[1], which = layer_effect[1] == loop ? 1 : 2;
    unsigned int period = args[2] << 8 | args[3], point = args[4] << 8 | args[5], first = args[6] << 8 | args[7];
    const unsigned char *layer = sound_layers + which * LAYER;
    unsigned int elapsed;
    __asm__("di");
    elapsed = layer_effect[which] == loop && layer[L_WAIT] ? *(const unsigned int *)(layer + L_ELAPSED) : 0xFFFF;
    __asm__("ei");
    if (elapsed == 0xFFFF || !period) {
        sound_stop(loop);
        sound_play(ending);
        return;
    }
    switch_at = elapsed <= point >> 4 && first ? first : next_turn(elapsed, point, period);
    switch_ending = ending;
    switch_loop = loop;
}

/* OP_MUSIC_SECTION's song, then first and period (2 bytes each, gg_music.commands): the song that plays
 * (a song's intro) goes on to song (its next part) where its pass ends, at the first of first + k x period
 * (1/16 frames of the song's elapsed frames) not before now. sound_tasks does it then; a stop,
 * another song or a fade-out to the end first cancels it. */
void music_section(const unsigned char *args)
{
    unsigned int elapsed;
    __asm__("di");
    elapsed = *(const unsigned int *)(sound_layers + L_ELAPSED);
    section_bank = sound_layers[L_LOOP_BANK];
    section_from = *(const unsigned int *)(sound_layers + L_LOOP_PTR);
    section_song = sound_layers[L_WAIT] ? args[0] : 0xFF;
    __asm__("ei");
    section_at = next_turn(elapsed, args[1] << 8 | args[2], args[3] << 8 | args[4]);
}

/* The switch sound_switch set, once its loop has reached the turn (or stopped). */
static void switch_frame(void)
{
    if (switch_loop == 0xFF || sound_playing(switch_loop, switch_at)) return;
    sound_stop(switch_loop);
    switch_loop = 0xFF;
    sound_play(switch_ending);
}

/* The section music_section set, once the song has reached the pass's end. */
static void section_frame(void)
{
    unsigned char same;
    unsigned int elapsed;
    __asm__("di");
    same = sound_layers[L_WAIT] && !music_end && sound_layers[L_LOOP_BANK] == section_bank
           && *(const unsigned int *)(sound_layers + L_LOOP_PTR) == section_from;
    elapsed = *(const unsigned int *)(sound_layers + L_ELAPSED);
    __asm__("ei");
    if (same && elapsed < section_at) return;
    if (same) music_play(section_song, 0);
    section_song = 0xFF;
}

/* From the text's frame while a switch or a section waits. */
void sound_tasks(void)
{
    switch_frame();
    if (section_song != 0xFF) section_frame();
}
