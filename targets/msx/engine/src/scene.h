/* The pictures and their fades (scene.c, docs/msx.md). */
#ifndef SCENE_H
#define SCENE_H

#define SCENE_NO_MASK 0xFFFFU

/* Load picture `record` with the figures of `change` (msx_figures, from none; SCENE_NO_MASK none) and
   fade it in; speed: the source's 0-127, bit 7 waits for the end. */
void scene_picture(unsigned char record, unsigned char speed, unsigned int change);
/* Make a change of the figures over the picture (msx_figures). */
void scene_show(unsigned int change);
/* The same as the source's blind: its first step `delay` frames later. */
void scene_show_blind(unsigned int change, unsigned char delay);
/* Fade the picture out; speed as scene_picture's. */
void scene_fade_out(unsigned char speed);
/* The frames the last picture took to load over the source's (its own loading: SOURCE_LOAD_FRAMES). */
extern unsigned int scene_load_frames;
/* $11: a camera flash; $01: the picture in gray until the next one; $22 / $45: the screen, text too,
   to black over `frames`, from `after` frames after the last input, until the next picture. */
void scene_flash(void);
void scene_gray(void);
void scene_darken(unsigned char frames, unsigned int after);
/* $30: the curtains move (the source's script) until scene_curtains_stop: $00 after them, which blanks
   the picture `after` frames after the last input. */
void scene_curtains(void);
void scene_curtains_stop(unsigned int after);
/* $06: the picture stretched down and drained away to black (151 frames). */
void scene_stretch(void);
/* $1E: the blades close the picture, from `after` frames after the last input (holds the text); $14: the
   next picture opens with them. */
void scene_blades_close(unsigned int after);
void scene_blades_open(void);
/* One frame of the running fade (called once a frame by text_frame). */
void scene_frame(void);

/* The page shown (0 or 3; the other is the back page, made ready behind it) and its y for the VDP's
   commands. */
extern unsigned char shown_page;
#define SHOWN_Y ((unsigned int)shown_page << 8)
/* The page is cleared (text.c): the back page, the picture alone, shows from the next frame; the page
   left behind gets its text rows (top to bottom) copied over from the picture again. */
void scene_clear(unsigned char top, unsigned char bottom);
/* Page 2's rows top to bottom (the text's rows from now on) laid over the picture in the back page, which
   shows once the VDP has done (the staff roll's page: the page before stays until then); scene_composing
   is 1 meanwhile. */
void scene_compose(unsigned char top, unsigned char bottom);
unsigned char scene_composing(void);

#endif
