/* The bookmark and name screens (profile.c, docs/msx.md). */
#ifndef PROFILE_H
#define PROFILE_H

/* From the title's end to the story's start; save_bookmark is the chosen bookmark. */
void profile_run(void) __banked;
/* 1 when the story goes on from the bookmark's page, 0 from its start. */
extern unsigned char profile_resume;
/* Counts the screens' waits for a button (the bookmarks, every menu). */
extern unsigned char profile_waits;
/* The culprit's name entry in the story (text.c's CULPRIT). At return text_input_at is the end key's
   frame; culprit_answer is the source's zero-based result. $101D-$101F read the three stored names in
   story font indices, 0xFFFF terminated even after six glyphs. */
void profile_culprit(unsigned char list) __banked;
extern unsigned char culprit_answer;
extern unsigned int culprit_names[3][7];
/* Counts the culprit's entries as each is called (for the scripts that type the name). */
extern unsigned char culprit_called;

#endif
