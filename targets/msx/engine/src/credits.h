/* The staff roll (credits.c, docs/msx.md). */
#ifndef CREDITS_H
#define CREDITS_H

/* The roll starts (the source's $103B $01). */
void credits_start(void);
/* A frame of the roll (scene_frame): rows in at the bottom, out at the top. */
void credits_frame(void);
/* The roll's scroll since the frame before (the frame interrupt, while roll_on: credits.c is in RAM). */
void credits_vblank(void);
/* 1 from the roll's start (flakes.s). */
extern unsigned char roll_on;

#endif
