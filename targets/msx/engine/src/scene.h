/* The pictures and their fades (scene.c, docs/msx.md). */
#ifndef SCENE_H
#define SCENE_H

/* Load picture `record` and fade it in; speed: the source's 0-127, bit 7 waits for the end. */
void scene_picture(unsigned char record, unsigned char speed);
/* Fade the picture out; speed as scene_picture's. */
void scene_fade_out(unsigned char speed);
/* One frame of the running fade (called once a frame by text_frame). */
void scene_frame(void);

#endif
