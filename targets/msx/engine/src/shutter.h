/* The camera flash's shutter (shutter.c, docs/msx.md). */
#ifndef SHUTTER_H
#define SHUTTER_H

/* The flash's first frame: `lead` frames before its first step, from the press when that came less than
   `lead` frames ago, else from now. */
unsigned int shutter_start(unsigned char lead);
/* Before the flash shows: the shown page `shown` is kept as it is, the other gets its text rows and the first
   ring (msx_shutter.RINGS) and shows at the flash's first step. */
void shutter_begin(unsigned char shown);
/* The rings of the flash's steps after `done` up to `to` queued, to be drawn in turn in the page shown
   meanwhile: the closing circle's filled with entry 13 and the text put back over them, the opening
   circle's copied back from the page kept (shown again after the last step). */
void shutter_steps(unsigned char done, unsigned char to);
/* Rings are queued (text_frame: they go before the text). */
unsigned char shutter_queued(void);
/* The wait for the next frame (text_frame): the rings queued drawn until it begins, else halt. */
void shutter_idle(void);
/* The rings not drawn yet are left (the page kept shows). */
void shutter_end(void);
/* A glyph's box (`width` columns from x, row y) from page 2 over the back page too while the flash runs
   (text.c: the text goes on meanwhile, in both pages). */
void shutter_glyph(unsigned int x, unsigned int y, unsigned int width);

#endif
