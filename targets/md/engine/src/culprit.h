#ifndef _CULPRIT_H_
#define _CULPRIT_H_

/* The source's check of the culprit's name ($04:9629, docs/profile.md), on source glyph
 * codes. Plain C so the unit tests (and other targets) can build it. */

#define CULPRIT_NAME_MAX 6
#define CULPRIT_END 0xFFFFu

typedef struct {
    const unsigned short *drop;       /* codes removed from the name; a negative word ends them */
    const unsigned short *suffixes;   /* honorifics, each ending with $FFFF; another $FFFF ends them */
    const unsigned short *names;      /* names ending with $FFFF; separator starts the next person;
                                         a negative word in place of a name ends them */
    unsigned short separator;
    const unsigned char *results;     /* the list's branch for no match, then one per person */
} CulpritCheck;

/* The branch the source takes for a typed name (CULPRIT_END padded). */
unsigned short culprit_branch(const CulpritCheck *check, const unsigned short name[CULPRIT_NAME_MAX]);

#endif
