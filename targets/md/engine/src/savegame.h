#ifndef KAMA_SAVEGAME_H
#define KAMA_SAVEGAME_H
#include "save_store.h"
#define SAVE_TITLE_ID 0x4B414D41UL
#define SAVE_ROUTE_ID 0x54414E41UL
enum SaveStatus savegame_load(SaveRecord *record);
enum SaveStatus savegame_write(const ResumeKey *key, uint32_t flags, int new_game);
#endif
