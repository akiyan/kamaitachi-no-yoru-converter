/* Game Gear runtime: the bookmark, name check and name entry screens (profile.c). */
#ifndef PROFILE_H
#define PROFILE_H

void profile_run(unsigned int bookmarks);
/* profile_run and the culprit's name entry are in bank 2 (PROFILE_CODE_BANK: map it into slot 1 first). */
void profile_culprit(unsigned char list);
extern unsigned char culprit_answer;           /* zero-based result of the last name check */
extern unsigned short culprit_names[3][7];     /* one name per list: font indices, 0xFFFF ends */
void upload_tile(const unsigned char *tile);   /* upload.s: 32 bytes to the VDP data port */
unsigned int find_changes(const unsigned int *target);  /* upload.s: cells of target that differ from profile_shown */

extern unsigned int profile_shown[360], profile_changes[360];

extern unsigned char profile_screen;

#endif
