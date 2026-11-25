/* The bookmark and name screens (profile.c, docs/msx.md). */
#ifndef PROFILE_H
#define PROFILE_H

/* From the title's end to the story's start; save_bookmark is the chosen bookmark. */
void profile_run(void) __banked;
/* 1 when the story goes on from the bookmark's page, 0 from its start. */
extern unsigned char profile_resume;
/* Counts the screens' waits for a button (the bookmarks, every menu). */
extern unsigned char profile_waits;

#endif
