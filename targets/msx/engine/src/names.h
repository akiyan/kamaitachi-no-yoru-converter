/* The hero's and the heroine's names and their entry (names.c, docs/msx.md). */
#ifndef NAMES_H
#define NAMES_H

/* The names in the source's codes, 0xFFFF after the last (the bookmark's record, save.c). */
extern unsigned int name_codes[2][6];
/* The names from the source's codes (a record's, 0xFFFF after the last); a name the entry cannot type, an empty
   one or codes 0 are the default's. Sets name_codes and text.c's text_names. */
void names_set(const unsigned int codes[2][6]) __banked;
/* The names of the bookmark's newest record (save_record, after save_resume_page found it: saved) or the defaults. */
void names_from_record(unsigned char saved) __banked;
/* The entry of both names from "change the names" pressed at frame `pressed`, while page 0 (the bare pension)
   shows; returns the frame of the heroine's end, page 0 shown again (the name screens' palette is the caller's). */
unsigned int names_entry(unsigned int pressed) __banked;
/* The names and the strips after them on a name check's screen in `page` (profile.c). */
void names_check(unsigned char page) __banked;

#endif
