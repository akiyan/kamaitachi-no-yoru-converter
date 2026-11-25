/* The snow (snow.c, flakes.s; docs/msx.md). */
#ifndef SNOW_H
#define SNOW_H

#define SNOW_ENTRY 12                   /* the snow's colour: the picture's entry 12, so it fades with it */

/* Start the snow: forest 0 the pension's wind ($08), 1 the forest's ($09: by the source's table from its
   counter at the start, snow_wind). */
void snow_start(unsigned char forest, unsigned int counter);
/* The forest's wind by its table (scene_frame, a frame of the main program). */
void snow_frame(void);
void snow_stop(void);
/* Move the sprites (the frame interrupt). */
void snow_vblank(void);
/* 1: the picture is black, the sprites hidden. */
extern unsigned char snow_hidden;

#endif
