#ifndef PARTICLES_H
#define PARTICLES_H

/* The snow the curtains blow in (particles.c): start, a frame, stop. */
void particles_start(void) __banked;
void particles_frame(void) __banked;
void particles_stop(void) __banked;

#endif
