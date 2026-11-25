/* Game Gear runtime: the bookmarks in the cartridge's SRAM (docs/gg.md, docs/save-format.md).
 *
 * The record is the Mega Drive's format 2 (96 bytes, big-endian, CRC-32 and the COMT marker), two
 * slots of 128 bytes at SRAM offsets 256 x bookmark and 128 more; the newer valid one counts. Its key
 * names a page of converter/gg/gg_save.py's table (SAVE_BANK, SAVE_PAGES records): when the chosen
 * bookmark has one, the text starts at that page's prologue (the picture, the figures, the snow and
 * the song of the page, then its code). The runtime does not write the bookmarks yet: a record comes
 * from another port's format or from a check (scripts/port_save.py).
 *
 * The Sega mapper shows the SRAM in slot 2 while bit 3 of $FFFC is set; the frame interrupt reads its
 * data through slot 2, so the copy runs with interrupts off. In bank 2 (PROFILE_SOURCES): profile.c calls
 * save_resume once "start" is chosen. */
#include "layout.h"
#include "save.h"

#define MAPPER_CONTROL (*(volatile unsigned char *)0xFFFC)
#define SLOT2 (*(volatile unsigned char *)0xFFFF)
#define SLOT_BYTES 128
#define SIZE 96
#define PAGE_RECORD 20
#define PER_BANK (0x4000 / PAGE_RECORD)

extern unsigned char text_start_bank;
extern const unsigned char *text_start_ptr;

unsigned int save_page = SAVE_NONE;     /* the page the text resumed at (verification) */

static unsigned char record[2][SIZE];

static unsigned long be32(const unsigned char *p)
{
    return (unsigned long)p[0] << 24 | (unsigned long)p[1] << 16 | (unsigned int)p[2] << 8 | p[3];
}

/* CRC-32/ISO-HDLC (reflected 0xEDB88320), a bit at a time: once, before the story. */
static unsigned long crc32(const unsigned char *p, unsigned char n)
{
    unsigned long crc = 0xFFFFFFFFUL;
    unsigned char k;
    while (n--) {
        crc ^= *p++;
        for (k = 0; k < 8; k++)
            crc = crc & 1 ? (crc >> 1) ^ 0xEDB88320UL : crc >> 1;
    }
    return ~crc;
}

static unsigned char same(const unsigned char *p, const char *text, unsigned char n)
{
    while (n--)
        if (*p++ != (unsigned char)*text++)
            return 0;
    return 1;
}

/* A valid format 2 record of this title and route. */
static unsigned char valid(const unsigned char *r)
{
    return same(r, "KMSV", 4) && r[4] == 0 && r[5] == 2 && r[6] == 0 && r[7] == SIZE
        && same(r + 8, "KAMATANA", 8) && be32(r + 40) == 1 && same(r + 92, "COMT", 4)
        && crc32(r, 88) == be32(r + 88);
}

void save_resume(unsigned char bookmark)
{
    const unsigned char *src;
    const unsigned char *key = 0, *page;
    unsigned char slot, k, bank = SLOT2;
    unsigned long sequence = 0;
    unsigned int n;
    __asm__("di");
    MAPPER_CONTROL = 0x08;
    src = (const unsigned char *)0x8000 + ((unsigned int)bookmark << 8);
    for (slot = 0; slot < 2; slot++, src += SLOT_BYTES)
        for (k = 0; k < SIZE; k++)
            record[slot][k] = src[k];
    MAPPER_CONTROL = 0x00;
    __asm__("ei");
    for (slot = 0; slot < 2; slot++) {
        if (!valid(record[slot]))
            continue;
        if (!key || (long)(be32(record[slot] + 16) - sequence) > 0) {
            key = record[slot] + 20;
            sequence = be32(record[slot] + 16);
        }
    }
    if (!key)
        return;
    for (n = 0; n < SAVE_PAGES; n++) {
        SLOT2 = SAVE_BANK + n / PER_BANK;
        page = (const unsigned char *)0x8000 + (n % PER_BANK) * PAGE_RECORD;
        for (k = 0; k < 16 && page[k] == key[k]; k++)
            ;
        if (k == 16) {
            text_start_bank = TEXT_BANK + page[16];
            text_start_ptr = (const unsigned char *)(page[17] << 8 | page[18]);
            save_page = n;
            break;
        }
    }
    SLOT2 = bank;
}
