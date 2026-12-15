/* Bytes 88..109 of the MSX bookmark, covered by its CRC. Indices in the sorted
 * name alphabet, not the story font: adding a glyph to the text must not
 * change the spelling of a saved name. Zero denotes the end of a name. */
#include "layout.h"
#include "save.h"
#include "profile.h"

unsigned char working;
#if PROFILE
static const unsigned int alphabet[] = STORED_GLYPHS;
#define COUNT (sizeof(alphabet) / sizeof(alphabet[0]))
#endif

void story_store(unsigned char *p) __banked
{
#if PROFILE
    unsigned char i, j, k;
    *p = working << 2;                 /* compact flags 0 and 1 are the source's flags 2 and 3 */
    p += 4;
    for (i = 0; i < 3; ++i) {
        const unsigned int *c = culprit_names[i];
        for (j = 0; j < 6; ++j) {
            if (*c == 0xFFFF) {
                *p++ = 0;
                continue;
            }
            for (k = 1; k < COUNT && alphabet[k] != *c; ++k) ;
            ++c;
            *p++ = k < COUNT ? k : 0;
        }
    }
#else
    (void)p;
#endif
}

void story_load(const unsigned char *p) __banked
{
#if PROFILE
    unsigned char i, j, k;
    working = (*p >> 2) & 3;
    p += 4;
    for (i = 0; i < 3; ++i) {
        unsigned int *c = culprit_names[i];
        for (j = 0; j < 6; ++j) {
            k = *p++;
            *c++ = k < COUNT ? alphabet[k] : 0xFFFF;
        }
        *c = 0xFFFF;
    }
#else
    (void)p;
#endif
}
