#include "culprit.h"

/* Step by step as $04:9629 does it; the comments name the source routines. */
unsigned short culprit_branch(const CulpritCheck *check, const unsigned short typed[CULPRIT_NAME_MAX])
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

    /* $96DF/$9708: a listed name matches through its end mark, or through six places. */
    int person = 0;
    for (const unsigned short *p = check->names; *p < 0x8000; ) {
        if (*p == check->separator) { person++; p++; continue; }
        for (int k = 0; p[k] == n[k]; ) {
            if (p[k] == CULPRIT_END || ++k == CULPRIT_NAME_MAX) return check->results[person + 1];
        }
        while (*p < 0x8000) p++;
        p++;
    }
    /* $9778: no match reads the byte before the first person's. */
    return check->results[0];
}
