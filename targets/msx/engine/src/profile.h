/* The bookmark and name screens (profile.c, docs/msx.md). */
#ifndef PROFILE_H
#define PROFILE_H

/* From the title's end to the story's start; save_bookmark is the chosen bookmark. */
void profile_run(void) __banked;
/* 1 when the story goes on from the bookmark's page, 0 from its start. */
extern unsigned char profile_resume;
/* Counts the screens' waits for a button (the bookmarks, every menu, each name's entry after its prompt). */
extern unsigned char profile_waits;
/* The buttons that went down since the last call (profile.c's keys, for names.c) and a fresh start (held ones
   do not count). */
#define PROFILE_DECIDE 1
#define PROFILE_BACK 2
#define PROFILE_UP 4
#define PROFILE_DOWN 8
#define PROFILE_LEFT 16
#define PROFILE_RIGHT 32
#define PROFILE_FINISH 64               /* RETURN: the source's Start */
unsigned char profile_input(void) __banked;
void profile_input_hold(void) __banked;
/* The directions to move again for being held (the source's repeat: 10 frames, then every 5), and in count how many
   moves are due since the last call; none at other times. */
unsigned char profile_repeat(unsigned char *count) __banked;
/* The culprit's name entry in the story (text.c's CULPRIT). At return text_input_at is the end key's
   frame; culprit_answer is the source's zero-based result. $101D-$101F read the three stored names in
   story font indices, 0xFFFF terminated even after six glyphs. */
void profile_culprit(unsigned char list) __banked;
extern unsigned char culprit_answer;
extern unsigned int culprit_names[3][7];
/* Counts the culprit's entries as each is called (for the scripts that type the name). */
extern unsigned char culprit_called;

#endif
