/* The effect table lives in bank 1. Sound frame interrupts use the live layer state in RAM. */
#include "layout.h"
#include "sound.h"

const Effect sound_effects[SFX_COUNT] = SFX_SOUNDS;
