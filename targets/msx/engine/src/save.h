/* Bookmarks in the FM-PAC's SRAM (save.c, docs/msx.md, docs/save-format.md). */
#ifndef SAVE_H
#define SAVE_H

#define SAVE_NONE 0xFFFF

/* The bookmark read and written (0-2; 0 until the bookmark screen chooses). */
extern unsigned char save_bookmark;
/* The page of the bookmark's newest record, or SAVE_NONE (no FM-PAC, no record, a key not in this ROM). */
unsigned int save_resume_page(void);
/* The record read or written: after save_resume_page found one, the newest (names at 44-67, big-endian codes). */
extern unsigned char save_record[120];
extern unsigned char working;
void save_restore_story(void);
void story_store(unsigned char *p) __banked;
void story_load(const unsigned char *p) __banked;
/* Save page n's key into the bookmark. */
void save_page(unsigned int n);
/* Clear both of the bookmark's slots ("erase the bookmark"). */
void save_erase(void);
/* Page n's record (msx_save.RECORD bytes) copied into out; the data window is left on its bank. */
void save_page_record(unsigned int n, unsigned char *out);

extern volatile unsigned int save_count;        /* records written (read by the checks) */

#endif
