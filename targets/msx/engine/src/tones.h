#ifndef TONES_H
#define TONES_H
/* tones.c (the second code bank): $01's sepia and $1D's turning colours. */
void tones_sepia(unsigned char *levels) __banked;
void tones_white(const unsigned char *levels) __banked;
void tones_red_fade(void) __banked;
void tones_compose(unsigned char top, unsigned char bottom, unsigned char effect) __banked;

#ifdef NOISE_RECORD
#define NOISE_REPAINT 1         /* noise_frame: write the picture's palette again at its loss */
#define NOISE_BRIGHT 2          /* noise_frame: the noise has just come up to full brightness */
extern unsigned char noise_darkening;   /* scene_darken runs: the noise only turns its levels */
void noise_start(unsigned char *levels, unsigned char input_known, unsigned int input_at) __banked;
void noise_stop(void) __banked;
unsigned char noise_rising(void) __banked;
unsigned char noise_frame(unsigned char quiet, unsigned char fading, unsigned char black) __banked;
#endif
#endif
