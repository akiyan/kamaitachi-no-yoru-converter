#include "culprit.h"

/* $9726: the matched group's first name, copied as the source copies it into $1656 (through the
 * name's end mark, or six places). Without a match FIRST is null, and the source puts the name as
 * typed in the slot instead ($976A restores the copy $9639 kept). */
static void stored_name(const unsigned short typed[CULPRIT_NAME_MAX], const unsigned short *first,
                        unsigned short stored[CULPRIT_NAME_MAX])
{
    int i;
    for (i = 0; i < CULPRIT_NAME_MAX; i++) stored[i] = first ? CULPRIT_END : typed[i];
    if (!first) return;
    for (i = 0; i < CULPRIT_NAME_MAX; i++) {
        stored[i] = first[i];
        if (first[i] >= 0x8000) break;
    }
}

/* Step by step as $04:9629 does it; the comments name the source routines. */
unsigned short culprit_check(const CulpritCheck *check, const unsigned short typed[CULPRIT_NAME_MAX],
                             unsigned short stored[CULPRIT_NAME_MAX])
{
    unsigned short n[CULPRIT_NAME_MAX];
    for (int i = 0; i < CULPRIT_NAME_MAX; i++) n[i] = typed[i];

    /* $965B: remove each listed code, from the last place to the first; the last place
     * then takes the list's first code. */
    for (const unsigned short *d = check->drop; *d < 0x8000; d++)
        for (int x = CULPRIT_NAME_MAX - 1; x >= 0; x--)
            if (n[x] == *d) {
                for (int i = x; i + 1 < CULPRIT_NAME_MAX; i++) n[i] = n[i + 1];
                n[CULPRIT_NAME_MAX - 1] = check->drop[0];
            }

    /* $9691: the first honorific (in list order) found from the second place on ends the
     * name there; one that would run past the sixth place does not count. */
    int cut = 0;
    for (const unsigned short *s = check->suffixes; !cut && *s < 0x8000; ) {
        for (int x = 1; !cut && x < CULPRIT_NAME_MAX; x++) {
            int k = 0;
            while (s[k] < 0x8000 && x + k < CULPRIT_NAME_MAX && n[x + k] == s[k]) k++;
            if (s[k] >= 0x8000) { n[x] = s[k]; cut = 1; }
        }
        while (*s < 0x8000) s++;
        s++;
    }

    /* $96DF/$9708: a listed name matches through its end mark, or through six places. FIRST follows
     * the group's first name, which $9726 reads for the name slot. */
    int person = 0, found = -1;
    const unsigned short *first = check->names, *matched = 0;
    for (const unsigned short *p = check->names; *p < 0x8000; ) {
        if (*p == check->separator) { person++; p++; first = p; continue; }
        for (int k = 0; p[k] == n[k]; ) {
            if (p[k] == CULPRIT_END || ++k == CULPRIT_NAME_MAX) { matched = first; found = person; break; }
        }
        if (matched) break;
        while (*p < 0x8000) p++;
        p++;
    }
    if (stored) stored_name(typed, matched, stored);
    /* $9778: no match reads the byte before the first person's. */
    return found < 0 ? check->results[0] : check->results[found + 1];
}

unsigned short culprit_branch(const CulpritCheck *check, const unsigned short typed[CULPRIT_NAME_MAX])
{
    return culprit_check(check, typed, 0);
}
