#ifndef KAMA_SAVEGAME_H
#define KAMA_SAVEGAME_H
#include "save_store.h"
#define SAVE_TITLE_ID 0x4B414D41UL
#define SAVE_ROUTE_ID 0x54414E41UL
enum SaveStatus savegame_load(uint16_t book, SaveRecord *record);
enum SaveStatus savegame_write(uint16_t book, const SaveRecord *record, int new_game);
void savegame_erase(uint16_t book);
/* Leave SRAM alone from now on: loads report empty bookmarks, writes SAVE_DISABLED. */
void savegame_disable(void);
/* Put the story's window back after a transaction: SRAM sits at its address ($200000), and the
   Everdrive-SSF build uses the same page register for it (main.c portStoryKeep). */
void portStoryWindowBack(void);
#endif
