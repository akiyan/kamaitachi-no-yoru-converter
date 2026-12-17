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
    void (*sound)(u16 sound);             /* a PRF_SOUND_* effect, or NULL */
} PrfHost;

/* The source's sounds on these screens, the bookmark's and the name entry's (logical sounds $48
 * and $47). The other menus and the story's choices play none. */
enum { PRF_SOUND_SWITCH, PRF_SOUND_DECIDE };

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

/* The culprit's name entry ($103B service 4, docs/profile.md) over a black screen: it shows
 * SHOWFRAMES after the call and returns when the name leads to a branch the build has of the
 * source's check with LIST - ACCEPT has a bit per branch ($1053 takes up to five) - and puts that
 * branch in TAKEN. Other names are cleared for another try. The check also leaves its name in the
 * list's name slot, which the text reads back as $101D-$101F.
 * TILES: free VRAM for the cursor patterns. */
/* Returns the frame of the end key that closed the entry: the input the next fade is timed from. */
u32 PRF_culprit(const PrfHost *host, u16 tiles, u16 list, u16 accept, u16 showFrames, u16 *taken);

/* main.c: show a mapper page in the $380000 window (the kanji table is in one). */
void PRF_selectBank(u8 bank);

/* The source's choice log (docs/profile.md): the edit state service $1F ($04:9D22) makes for OPTION
 * (from 0) taken at a choice of COUNT options in FIELD - the option + 1, its item's bit and the bits of the
 * items a choice of COUNT options lacks. A build without the source's tables makes an edit of nothing. */
void PRF_choiceEdit(SaveChoiceEdit *edit, u16 field, u16 option, u16 count);
/* At an ending, after the play's flags have joined PERSISTENT: the edits that take back an item only a
 * scene seen before adds, for a scene the flags say was not ($04:9AD2). */
void PRF_unseenEdits(SaveChoiceEdits *edits, const u8 persistent[SAVE_FLAG_BYTES]);

/* Bookmark selection through the start of the story. */
void PRF_run(const PrfHost *host, PrfResult *result);

#endif
