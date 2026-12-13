/* The pictures and their fades (scene.c, docs/msx.md). */
#ifndef SCENE_H
#define SCENE_H

#define SCENE_NO_MASK 0xFFFFU

/* Load picture `record` with the figures of `change` (msx_figures, from none; SCENE_NO_MASK none) and
   fade it in; speed: the source's 0-127, bit 7 waits for the end. */
void scene_picture(unsigned char record, unsigned char speed, unsigned int change);
/* Make a change of the figures over the picture (msx_figures). */
void scene_show(unsigned int change);
/* The same as the source's blind: its first step at frame `at`. */
void scene_show_blind(unsigned int change, unsigned int at);
/* Fade the picture out; speed as scene_picture's. */
void scene_fade_out(unsigned char speed);
/* The next fade (scene_picture's, scene_fade_out's) starts no earlier than this many frames after the
   last input (text_input_at): the source's, measured. scene_fade_held: the last fade waited for it. */
#define SCENE_NO_DELAY 0xFFFFU
/* $2A: the picture (the whole screen) sways until scene_wave_stop ($00). wave_on: for the frame interrupt. */
void scene_wave(void);
void scene_wave_stop(void);
extern unsigned char wave_on;
void wave_vblank(void);
extern unsigned int scene_input_delay;
/* MORPH's argument for the next picture loaded (msx_text: a map of $103F + 1, | 0x80 its snow's entry kept); 0 none. */
extern unsigned char scene_morph;
extern unsigned char scene_fade_held;
/* The frames the last picture took to load over the source's (its own loading: SOURCE_LOAD_FRAMES). */
extern unsigned int scene_load_frames;
/* $11: a camera flash; $01: the picture in the source's sepia tones until the next one; $22 / $45: the screen, text too,
   to black over `frames`, from `after` frames after the last input, until the next picture. */
void scene_flash(void);
void scene_gray(void);
void scene_darken(unsigned char frames, unsigned int after);
/* $30: the curtains move (the source's script) until scene_curtains_stop: $00 after them, which blanks
   the picture `after` frames after the last input. */
void scene_curtains(void);
void scene_curtains_stop(unsigned int after);
/* $06: the picture stretched down and drained away to black (151 frames). */
void scene_stretch(unsigned char shutter);   /* 0: $06, 1: $07 (the blinds) */
/* $1E: the blades close the picture, from `after` frames after the last input (holds the text); $14: the
   next picture opens with them. */
void scene_blades_close(unsigned int after, unsigned char table);  /* table 0: the blades, 1: the iris */
void scene_blades_open(unsigned char iris);
/* One frame of the running fade (called once a frame by text_frame). */
void scene_frame(void);

/* The page shown (0 or 3; the other is the back page, made ready behind it) and its y for the VDP's
   commands. */
extern unsigned char shown_page;
#define SHOWN_Y ((unsigned int)shown_page << 8)
#define BACK_Y ((unsigned int)(shown_page ^ 3) << 8)
/* The text's glyphs go into both pages (shutter_glyph: the flash, its circle in one page, the other kept). */
extern unsigned char scene_text_both;
/* The page is cleared (text.c): the back page, the picture alone, shows from the next frame; the page
   left behind gets its text rows (top to bottom) copied over from the picture again. */
void scene_clear(unsigned char top, unsigned char bottom);

#endif
