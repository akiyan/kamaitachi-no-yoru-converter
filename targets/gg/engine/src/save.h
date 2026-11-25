/* Game Gear runtime: the bookmarks in the cartridge's SRAM (save.c, bank 2). */
#ifndef SAVE_H
#define SAVE_H

#define SAVE_NONE 0xFFFF

extern unsigned int save_resumed, save_count;
extern unsigned char save_status;
/* Bookmark 0-2 chosen: its names into text_names; 1 when it holds a record of a known page. */
unsigned char save_find(unsigned char bookmark);
/* Start the text at the found page (its prologue). */
void save_go_on(void);
/* Save page n (gg_save's table) into the chosen bookmark. */
void save_at(unsigned int n);

#endif
