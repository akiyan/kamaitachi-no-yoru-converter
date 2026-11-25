/* Game Gear runtime: the bookmarks in the cartridge's SRAM (save.c, bank 2). */
#ifndef SAVE_H
#define SAVE_H

#define SAVE_NONE 0xFFFF

extern unsigned int save_page;
/* Bookmark 0-2: when it holds a record of a known page, the text starts at that page. */
void save_resume(unsigned char bookmark);

#endif
