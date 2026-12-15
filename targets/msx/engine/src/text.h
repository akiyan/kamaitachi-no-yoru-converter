/* The route's text (text.c, docs/msx.md). */
#ifndef TEXT_H
#define TEXT_H

extern volatile unsigned int text_waits;
extern volatile unsigned char text_done;
/* The frame of the press that ended the last wait or choice. */
extern unsigned int text_input_at;
/* 1 once there was such a press (profile.c's "start" counts): a fade is held to the source's frame from it
   only then (a text resumed from a bookmark would wait for frames measured from another press). */
extern unsigned char text_input_known;
/* The rows above it may have text (page 2 and the shown page); 0 after a clear. */
extern unsigned char text_bottom;
/* The first row that may have text (0 but for the staff roll's page). */
extern unsigned char text_top;

/* The hero's and the heroine's names in story font indices, 0xFFFF after the last (names.c sets them). */
extern unsigned int text_names[2][7];

void text_run(void);
/* Wait for the next frame and step the picture's fade (scene.c). */
void text_frame(void);
void text_frame_far(void) __banked;    /* for the second code bank */
/* Space or joystick 1 button A held (BIOS GTTRIG; crt0.s). */
unsigned char msx_trigger(void);
/* The cursor keys' direction, else joystick 1's (BIOS GTSTCK; crt0.s). */
unsigned char msx_stick(void);

#endif
