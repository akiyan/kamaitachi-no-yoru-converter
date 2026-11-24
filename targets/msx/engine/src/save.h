/* Bookmarks in the FM-PAC's SRAM (save.c, docs/msx.md, docs/save-format.md). */
#ifndef SAVE_H
#define SAVE_H

#define SAVE_NONE 0xFFFF

/* The page of bookmark 1's newest record, or SAVE_NONE (no FM-PAC, no record, a key not in this ROM). */
unsigned int save_resume_page(void);
/* Save page n's key into bookmark 1. */
void save_page(unsigned int n);
/* Page n's record (msx_save.RECORD bytes) copied into out; the data window is left on its bank. */
void save_page_record(unsigned int n, unsigned char *out);

extern volatile unsigned int save_count;        /* records written (read by the checks) */

#endif
