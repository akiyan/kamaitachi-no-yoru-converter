/* MSX runtime: the three bookmarks in the FM-PAC's battery-backed SRAM (docs/msx.md,
 * docs/save-format.md). save_bookmark (0-2, the bookmark screen's choice) picks the one read and written.
 *
 * The record extends the Mega Drive's format 3 (120 bytes, big-endian, CRC-32 and the COMT marker), two
 * slots of 128 bytes at SRAM offsets 256 x bookmark and 128 more. A save goes to the slot that does not hold the
 * newest valid record: its markers are cleared first, then the body, then COMT, and it is read
 * back. The SRAM shows at $4000-$5FFD of the FM-PAC's slot while $5FFE/$5FFF hold $4D/$69; fm.s's
 * sram_copy lends it page 1 from RAM for each copy and closes it again. The CRC is table-driven.
 * The key of a page is converter/msx/msx_save.py's (the Mega Drive's): a rebuilt ROM resumes at the
 * same page. Only an FM-PAC (fm_kind 2) has the SRAM; without one nothing is read or written. */
#include "layout.h"
#include "bank.h"
#include "music.h"
#include "save.h"

#define DATA_WINDOW 0x8000U
#define BANK_BYTES 0x4000U
#define SRAM 0x4000U
#define SLOT_BYTES 128
#define SIZE 120
#define PAGES_PER_BANK (BANK_BYTES / PAGE_RECORD)

/* fm.s */
void sram_copy(void);
extern unsigned int copy_src, copy_dst, copy_len;

volatile unsigned int save_count;
unsigned char save_bookmark;
#include "names.h"

unsigned char save_record[SIZE];      /* the record read or written */
#define record save_record
static unsigned char newest_slot = 0xFF;
static unsigned long sequence;

static unsigned long crc_table[256];   /* made at the first use: 1 KB of RAM rather than of the code bank */
static unsigned char zeros[4];
static unsigned char check[SIZE];

/* Copy n bytes between the SRAM (offset) and RAM; to_sram picks the way (fm.s's sram_copy, which switches
   page 1's slot from the code in RAM's copy in the data window: RAMCODE_BANK there for the copy). */
static void copy(unsigned int offset, unsigned char *ram, unsigned char n, unsigned char to_sram)
{
    unsigned int window = data_bank_now;
    offset += (unsigned int)save_bookmark << 8;
    copy_src = to_sram ? (unsigned int)ram : SRAM + offset;
    copy_dst = to_sram ? SRAM + offset : (unsigned int)ram;
    copy_len = n;
    data_bank(RAMCODE_BANK);
    sram_copy();
    data_bank(window);
}

/* The CRC-32/ISO-HDLC table (reflected 0xEDB88320; msx_save.crc_table). */
static void crc_make(void)
{
    unsigned int n;
    unsigned char k;
    for (n = 0; n < 256; n++) {
        unsigned long c = n;
        for (k = 0; k < 8; k++)
            c = c & 1 ? (c >> 1) ^ 0xEDB88320UL : c >> 1;
        crc_table[n] = c;
    }
}

static unsigned long crc32(const unsigned char *p, unsigned char n)
{
    unsigned long crc = 0xFFFFFFFFUL;
    if (!crc_table[1])
        crc_make();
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

static unsigned char same(const unsigned char *p, const char *text, unsigned char n)
{
    while (n--)
        if (*p++ != (unsigned char)*text++)
            return 0;
    return 1;
}

/* Keep reading old format 2 bookmarks. They have no working flags or entered names. */
static unsigned char load_slot(unsigned char slot)
{
    unsigned char size;
    copy(slot * SLOT_BYTES, record, SIZE, 0);
    size = record[5] == 2 ? 96 : SIZE;
    return same(record, "KMSV", 4) && record[4] == 0 && (record[5] == 2 || record[5] == 4)
        && record[6] == 0 && record[7] == size && same(record + 8, "KAMATANA", 8)
        && be32(record + 40) == 1 && same(record + (size - 4), "COMT", 4)
        && crc32(record, size - 8) == be32(record + (size - 8));
}

void save_page_record(unsigned int n, unsigned char *out)
{
    const unsigned char *p;
    unsigned char k;
    unsigned int bank = PAGES_BANK;
    while (n >= PAGES_PER_BANK) {   /* no division: SDCC's is in bank 0, and the second code bank calls this */
        n -= PAGES_PER_BANK;
        bank++;
    }
    data_bank(bank);
    p = (const unsigned char *)(DATA_WINDOW + n * PAGE_RECORD);
    for (k = 0; k < PAGE_RECORD; k++)
        out[k] = p[k];
}

unsigned int save_resume_page(void)
{
    unsigned char slot, best = 0xFF, k;
    unsigned long best_sequence = 0;
    unsigned char key[16];
    unsigned int n;
    if (fm_kind != 2)
        return SAVE_NONE;
    for (slot = 0; slot < 2; slot++) {
        if (!load_slot(slot))
            continue;
        if (best == 0xFF || (long)(be32(record + 16) - best_sequence) > 0) {
            best = slot;
            best_sequence = be32(record + 16);
            for (k = 0; k < 16; k++)
                key[k] = record[20 + k];
        }
    }
    newest_slot = best;
    sequence = best_sequence;
    if (best == 0xFF)
        return SAVE_NONE;
    load_slot(best);                    /* the newest in save_record (its names: names.c) */
    {
        /* the table's keys in the window, from their last byte (the first ones are the same for most pages) */
        unsigned int bank = PAGES_BANK, left = PAGES_PER_BANK;
        const unsigned char *p = (const unsigned char *)DATA_WINDOW;
        data_bank(bank);
        for (n = 0; n < PAGE_COUNT; n++) {
            for (k = 16; k && p[k - 1] == key[k - 1]; k--)
                ;
            if (!k)
                return n;
            p += PAGE_RECORD;
            if (!--left) {
                data_bank(++bank);
                p = (const unsigned char *)DATA_WINDOW;
                left = PAGES_PER_BANK;
            }
        }
    }
    return SAVE_NONE;
}

void save_restore_story(void)
{
    if (load_slot(newest_slot) && record[5] == 4)
        story_load(record + 88);
}

void save_page(unsigned int n)
{
    unsigned char page[PAGE_RECORD], slot, k, name;
    unsigned int base;
    if (fm_kind != 2)
        return;
    save_page_record(n, page);
    for (k = 0; k < SIZE; k++)
        record[k] = 0;
    for (k = 0; k < 4; k++) {
        record[k] = "KMSV"[k];
        record[8 + k] = "KAMA"[k];
        record[12 + k] = "TANA"[k];
    }
    record[5] = 4;
    record[7] = SIZE;
    put32(record + 16, sequence + 1);
    for (k = 0; k < 16; k++)
        record[20 + k] = page[k];
    put32(record + 40, 1);
    for (name = 0; name < 2; name++)
        for (k = 0; k < 6; k++) {
            record[44 + name * 12 + k * 2] = name_codes[name][k] >> 8;     /* names.c's, the source's codes */
            record[45 + name * 12 + k * 2] = name_codes[name][k];
        }
    story_store(record + 88);
    put32(record + SIZE - 8, crc32(record, SIZE - 8));
    for (k = 0; k < 4; k++)
        record[SIZE - 4 + k] = "COMT"[k];
    slot = newest_slot == 0 ? 1 : 0;
    base = slot * SLOT_BYTES;
    copy(base + SIZE - 4, zeros, 4, 1);         /* invalidate first: this slot's markers */
    copy(base + 92, zeros, 4, 1);
    copy(base + 60, zeros, 4, 1);
    copy(base, record, SIZE - 4, 1);
    copy(base + SIZE - 4, record + SIZE - 4, 4, 1);
    copy(base, check, SIZE, 0);
    for (k = 0; k < SIZE && check[k] == record[k]; k++)
        ;
    if (k == SIZE) {
        newest_slot = slot;
        sequence++;
        save_count++;
    }
}

void save_erase(void)
{
    unsigned char k, slot;
    if (fm_kind != 2)
        return;
    for (k = 0; k < SIZE; k++)
        check[k] = 0;
    for (slot = 0; slot < 2; slot++)
        copy(slot * SLOT_BYTES, check, SIZE, 1);
    newest_slot = 0xFF;
    sequence = 0;
}
