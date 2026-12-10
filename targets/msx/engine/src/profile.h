/* The bookmark and name screens (profile.c, docs/msx.md). */
#ifndef PROFILE_H
#define PROFILE_H

/* From the title's end to the story's start; save_bookmark is the chosen bookmark. */
void profile_run(void) __banked;
/* 1 when the story goes on from the bookmark's page, 0 from its start. */
extern unsigned char profile_resume;
/* Counts the screens' waits for a button (the bookmarks, every menu). */
extern unsigned char profile_waits;
/* The culprit's name entry in the story (text.c's CULPRIT): the check's list and the branch the route takes;
   it returns when the source's story goes on, text_input_at at its end key. */
void profile_culprit(unsigned char list, unsigned char route) __banked;
/* Counts the culprit's entries as each is called (for the scripts that type the name). */
extern unsigned char culprit_called;

#endif
