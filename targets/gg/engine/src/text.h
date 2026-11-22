/* Game Gear runtime: the route's text (text.c). */
#ifndef TEXT_H
#define TEXT_H

void wait_vblank(void);
void text_run(void);

extern unsigned char ink[144][20];
extern const unsigned int text_default_names[2][7];
extern unsigned int text_names[2][7];
extern unsigned int text_waits;
extern unsigned char text_waiting;
extern unsigned char text_done;

#endif
