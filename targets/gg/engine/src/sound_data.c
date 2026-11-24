/* The effect table lives in bank 1, and so does sound_switch (slot 0 is nearly full). Sound frame
 * interrupts use the live layer state in RAM. */
#include "layout.h"
#include "sound.h"

const Effect sound_effects[SFX_COUNT] = SFX_SOUNDS;

#define LAYER 21
#define L_WAIT 0
#define L_ELAPSED 19
extern unsigned char sound_layers[], layer_effect[3], switch_loop, switch_ending;
extern unsigned int switch_at;

/* OP_SOUND_SWITCH's loop, ending, then period, point and first (2 bytes each, gg_sfx.switch_turns):
 * the ending (a one-shot) replaces the loop where the source's driver switches, at the loop's next turn,
 * the first of point + k x period (1/16 frames of the loop's elapsed frames) not before now; when the
 * loop has not reached point yet and first is given, at frame first. sound_switch_frame (sound.c) does
 * it then. period 0, or a loop that no longer plays: at once. */
void sound_switch(const unsigned char *args)
{
    unsigned char loop = args[0], ending = args[1], which = layer_effect[1] == loop ? 1 : 2, frac, step;
    unsigned int period = args[2] << 8 | args[3], point = args[4] << 8 | args[5], first = args[6] << 8 | args[7];
    const unsigned char *layer = sound_layers + which * LAYER;
    unsigned int elapsed, at;
    __asm__("di");
    elapsed = layer_effect[which] == loop && layer[L_WAIT] ? *(const unsigned int *)(layer + L_ELAPSED) : 0xFFFF;
    __asm__("ei");
    if (elapsed == 0xFFFF || !period) {
        sound_stop(loop);
        sound_play(ending);
        return;
    }
    at = point >> 4;
    frac = point & 15;
    step = period & 15;
    if (elapsed <= at && first) at = first;
    else
        while (at < elapsed) {                  /* the first turn at the loop's frame or after it */
            frac += step;
            at += (period >> 4) + (frac >> 4);
            frac &= 15;
        }
    switch_at = at + (frac != 0);
    switch_ending = ending;
    switch_loop = loop;
}
