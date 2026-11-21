/* Game Gear runtime: the route's text (text.c). */
#ifndef TEXT_H
#define TEXT_H

void wait_vblank(void);
void text_run(void);

extern unsigned int text_waits;
extern unsigned char text_waiting;
extern unsigned char text_done;

#endif
