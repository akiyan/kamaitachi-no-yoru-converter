/* The staff roll (credits.c, docs/msx.md). */
#ifndef CREDITS_H
#define CREDITS_H

/* The roll starts (the source's $103B $01). */
void credits_start(void) __banked;
/* A frame of the roll (scene_frame): rows in at the bottom, out at the top. */
void credits_frame(void) __banked;
/* The roll's scroll since the frame before (the frame interrupt, while roll_on). */
void credits_vblank(void) __banked;
/* 1 from the roll's start (flakes.s). */
extern unsigned char roll_on;
/* The frames the roll's pixel now takes on the source (CREDITS_FRAMES_PER_PIXEL, more where its picture
   loads and its last scene's snow hold its frames up): the source's fades go as slowly there. */
extern volatile unsigned char credits_rate;

#endif
