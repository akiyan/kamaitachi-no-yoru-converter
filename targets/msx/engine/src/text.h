/* The route's text (text.c, docs/msx.md). */
#ifndef TEXT_H
#define TEXT_H

extern volatile unsigned int text_waits;
extern volatile unsigned char text_done;

void text_run(void);
/* Wait for the next frame and step the picture's fade (scene.c). */
void text_frame(void);
/* Space or joystick 1 button A held (BIOS GTTRIG; crt0.s). */
unsigned char msx_trigger(void);
/* The cursor keys' direction, else joystick 1's (BIOS GTSTCK; crt0.s). */
unsigned char msx_stick(void);

#endif
