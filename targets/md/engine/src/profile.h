#ifndef _PROFILE_H_
#define _PROFILE_H_
#include <genesis.h>
#include "save_store.h"

/* Screens before the story, after the source (docs/profile.md in the
 * conversion project): bookmark, welcome with the names, name entry, and the
 * menus to resume or erase a bookmark. */

typedef struct {
    void (*frame)(void);                  /* show one frame (VBlank, text and sound services) */
    void (*fadeIn)(u16 background, u16 frames);
    void (*fadeOut)(u16 frames);
    u16 (*background)(const char *name);  /* index of a converted picture */
    bool (*resumable)(const SaveRecord *record);  /* the saved page exists in this ROM */
    void (*music)(u16 fadeFrames);        /* 0: start the name screen music; else fade it out */
} PrfHost;

typedef struct {
    u16 book;              /* selected bookmark */
    bool resume;           /* continue from the saved page */
    enum SaveStatus status;
    SaveRecord record;     /* loaded record when status is SAVE_VALID */
} PrfResult;

/* Apply names (source glyph codes, SAVE_NAME_END padded) to the text engine.
 * NULL or an unknown glyph uses the source default for that name. */
void PRF_setNames(const u16 names[2][SAVE_NAME_MAX]);
/* The names in effect, as source glyph codes. */
void PRF_names(u16 names[2][SAVE_NAME_MAX]);

/* AUTO from power-on: each screen answers itself with A after a while
 * (the first bookmark, then "start as is"). */
void PRF_setAuto(bool on);

/* Bookmark selection through the start of the story. */
void PRF_run(const PrfHost *host, PrfResult *result);

#endif
