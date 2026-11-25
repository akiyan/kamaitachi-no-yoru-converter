/* Game Gear runtime: the bookmarks in the cartridge's SRAM (docs/gg.md, docs/save-format.md).
 *
 * The record is the Mega Drive's format 2 (96 bytes, big-endian, CRC-32 and the COMT marker), two
 * slots of 128 bytes at SRAM offsets 256 x bookmark and 128 more; the newer valid one counts. Its key
 * names a page of converter/gg/gg_save.py's table (SAVE_BANK, SAVE_PAGES records), and its names are the
 * source's glyph codes (SAVE_CODES_BANK: the code of every font index, then (code, index) by code).
 *
 * save_find reads the bookmark chosen on the bookmark screen: its names go into text_names and a known
 * page makes profile.c ask where to read from; save_go_on starts the text at that page's prologue (the
 * picture, the figures, the snow and the song of the page, then its code). save_at, the text's SAVE after
 * every page's clear, writes the page into the bookmark: into the slot that does not hold the newest
 * valid record, its markers cleared first, then the record, then COMT, and read back.
 *
 * The Sega mapper shows the SRAM in slot 2 while bit 3 of $FFFC is set; the frame interrupt reads its
 * data through slot 2, so the SRAM is open with interrupts off, from a display line far enough from
 * VBlank that the interrupt is not held past it. The code is in bank 2 (PROFILE_SOURCES): text.c maps it
 * into slot 1 for SAVE. */
#include <string.h>
#include "layout.h"
#include "text.h"
#include "save.h"

#define MAPPER_CONTROL (*(volatile unsigned char *)0xFFFC)
#define SLOT2 (*(volatile unsigned char *)0xFFFF)
#define SRAM ((unsigned char *)0x8000)
#define SLOT_BYTES 128
#define SIZE 96
#define PAGE_RECORD 20
#define PER_BANK (0x4000 / PAGE_RECORD)
#define SAFE_LINE 0x80                  /* the SRAM opens on display lines up to this (VBlank at $C0) */
#define NAME_LENGTH 6

__sfr __at 0x7E save_vcount;

extern unsigned char text_start_bank;
extern const unsigned char *text_start_ptr;

unsigned int save_resumed = SAVE_NONE;  /* the page the text resumed at (verification) */
unsigned int save_count;                /* pages saved (verification) */
unsigned char save_status;              /* 1: the last save read back right, 2: it did not (verification) */

static unsigned char bookmark, newest = 0xFF;
static unsigned long sequence;
static unsigned int found = SAVE_NONE;
static unsigned char record[SIZE], other[SIZE];
static const unsigned long crc_table[256] = SAVE_CRC_TABLE;

static unsigned long crc32(const unsigned char *p, unsigned char n)
{
    unsigned long crc = 0xFFFFFFFFUL;
    while (n--)
        crc = crc_table[(unsigned char)crc ^ *p++] ^ (crc >> 8);
    return ~crc;
}

static unsigned long be32(const unsigned char *p)
{
    return (unsigned long)p[0] << 24 | (unsigned long)p[1] << 16 | (unsigned int)p[2] << 8 | p[3];
}

static void put32(unsigned char *p, unsigned long v)
{
    p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v;
}

static void sram_open(void)
{
    while (save_vcount > SAFE_LINE)
        ;
    __asm__("di");
    MAPPER_CONTROL = 0x08;
}

static void sram_close(void)
{
    MAPPER_CONTROL = 0x00;
    __asm__("ei");
}

/* A valid format 2 record of this title and route. */
static unsigned char valid(const unsigned char *r)
{
    return !memcmp(r, "KMSV", 4) && r[4] == 0 && r[5] == 2 && r[6] == 0 && r[7] == SIZE
        && !memcmp(r + 8, "KAMATANA", 8) && be32(r + 40) == 1 && !memcmp(r + 92, "COMT", 4)
        && crc32(r, 88) == be32(r + 88);
}

static const unsigned char *page_record(unsigned int n)
{
    SLOT2 = SAVE_BANK + n / PER_BANK;
    return (const unsigned char *)0x8000 + (n % PER_BANK) * PAGE_RECORD;
}

/* The font index of a source glyph code (0xFFFF: the font has none). */
static unsigned int index_of(unsigned int code)
{
    const unsigned int *pairs = (const unsigned int *)0x8000 + SAVE_CODES;
    unsigned int low = 0, high = SAVE_CODES;
    SLOT2 = SAVE_CODES_BANK;
    while (low < high) {
        unsigned int middle = (low + high) >> 1;
        if (pairs[middle * 2] < code)
            low = middle + 1;
        else
            high = middle;
    }
    return low < SAVE_CODES && pairs[low * 2] == code ? pairs[low * 2 + 1] : 0xFFFF;
}

/* The record's names into text_names, unless one is empty or has a glyph the font lacks. */
static void load_names(const unsigned char *r)
{
    unsigned char who, k;
    unsigned int name[NAME_LENGTH + 1];
    for (who = 0; who < 2; who++, r += 2 * NAME_LENGTH) {
        for (k = 0; k < NAME_LENGTH; k++) {
            unsigned int code = r[2 * k] << 8 | r[2 * k + 1];
            if (code == 0xFFFF)
                break;
            if ((name[k] = index_of(code)) == 0xFFFF)
                break;
        }
        if (!k || (k < NAME_LENGTH && (r[2 * k] << 8 | r[2 * k + 1]) != 0xFFFF))
            continue;
        name[k] = 0xFFFF;
        memcpy(text_names[who], name, (k + 1) * 2);
    }
}

unsigned char save_find(unsigned char chosen)
{
    unsigned char slot, k, bank = SLOT2;
    unsigned char *buffers[2];
    const unsigned char *page;
    unsigned int n;
    buffers[0] = record;
    buffers[1] = other;
    bookmark = chosen;
    newest = 0xFF;
    sequence = 0;
    found = SAVE_NONE;
    for (slot = 0; slot < 2; slot++) {
        sram_open();
        memcpy(buffers[slot], SRAM + ((unsigned int)bookmark << 8) + slot * SLOT_BYTES, SIZE);
        sram_close();
    }
    for (slot = 0; slot < 2; slot++) {
        if (!valid(buffers[slot]))
            continue;
        if (newest == 0xFF || (long)(be32(buffers[slot] + 16) - sequence) > 0) {
            newest = slot;
            sequence = be32(buffers[slot] + 16);
        }
    }
    if (newest == 1)
        memcpy(record, other, SIZE);
    if (newest != 0xFF) {
        load_names(record + 44);
        /* The pages a record at a time, a bank after another; the key from its end, where keys differ most
         * (the bit buffer), so that a page that is not it costs a compare or two: this runs between the
         * bookmark's choice and its cut to black (PROFILE_CUT frames). */
        unsigned int in_bank = 0;
        SLOT2 = SAVE_BANK;
        page = (const unsigned char *)0x8000;
        for (n = 0; n < SAVE_PAGES; n++) {
            unsigned char b = 16;
            while (b && page[b - 1] == record[20 + b - 1])
                b--;
            if (!b) {
                found = n;
                break;
            }
            page += PAGE_RECORD;
            if (++in_bank == PER_BANK) {
                in_bank = 0;
                SLOT2++;
                page = (const unsigned char *)0x8000;
            }
        }
    }
    SLOT2 = bank;
    return found != SAVE_NONE;
}

void save_go_on(void)
{
    unsigned char bank = SLOT2;
    const unsigned char *page;
    if (found == SAVE_NONE)
        return;
    page = page_record(found);
    text_start_bank = TEXT_BANK + page[16];
    text_start_ptr = (const unsigned char *)(page[17] << 8 | page[18]);
    save_resumed = found;
    SLOT2 = bank;
}

void save_at(unsigned int n)
{
    unsigned char k, who, target = newest == 0 ? 1 : 0, bank = SLOT2;
    unsigned char *slot = SRAM + ((unsigned int)bookmark << 8) + target * SLOT_BYTES;
    const unsigned int *codes = (const unsigned int *)0x8000;
    memset(record, 0, SIZE);
    memcpy(record, "KMSV", 4);
    record[5] = 2;
    record[7] = SIZE;
    memcpy(record + 8, "KAMATANA", 8);
    put32(record + 16, ++sequence);
    memcpy(record + 20, page_record(n), 16);
    record[43] = 1;                             /* the scene's schema */
    SLOT2 = SAVE_CODES_BANK;
    for (who = 0; who < 2; who++) {
        unsigned char *out = record + 44 + 2 * NAME_LENGTH * who, end = 0;
        for (k = 0; k < NAME_LENGTH; k++, out += 2) {
            unsigned int index = end ? 0xFFFF : text_names[who][k], code = 0xFFFF;
            if (index == 0xFFFF)
                end = 1;
            else
                code = codes[index];
            out[0] = code >> 8;
            out[1] = code;
        }
    }
    put32(record + 88, crc32(record, 88));
    memcpy(record + 92, "COMT", 4);
    sram_open();
    memset(slot + 60, 0, 4);                    /* a format 1 record's marker */
    memset(slot + 92, 0, 4);
    memcpy(slot, record, 92);
    memcpy(slot + 92, record + 92, 4);
    k = !memcmp(slot, record, SIZE);
    sram_close();
    save_status = k ? 1 : 2;
    if (k)
        newest = target;
    save_count++;
    SLOT2 = bank;
}
