/* Game Gear runtime: the bookmark, name check and name entry screens (profile.c). */
#ifndef PROFILE_H
#define PROFILE_H

void profile_run(unsigned int bookmarks);
/* The culprit's name entry (bank 1: map it into slot 1 first). */
void profile_culprit(unsigned char list, unsigned char branch, const unsigned char *keys, unsigned char count);
void upload_tile(const unsigned char *tile);   /* upload.s: 32 bytes to the VDP data port */
unsigned int find_changes(const unsigned int *target);  /* upload.s: cells of target that differ from profile_shown */

extern unsigned int profile_shown[360], profile_changes[360];

extern unsigned char profile_screen;

#endif
