#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "save_store.h"

static unsigned char storage[SAVE_STORAGE_BYTES];
static unsigned writes, limit;
static void read_block(uint16_t offset, uint8_t *bytes, uint16_t length) {
    assert(offset + length <= sizeof(storage));
    memcpy(bytes, storage + offset, length);
}
static void write_block(uint16_t offset, const uint8_t *bytes, uint16_t length) {
    assert(offset + length <= sizeof(storage));
    for (uint16_t i = 0; i < length; i++)
        if (writes++ < limit) storage[offset + i] = bytes[i];
}
static SaveIO io = {read_block, write_block};
static const ResumeKey first = {1, 5, 0xFE86, 0x36};
static const ResumeKey second = {1, 5, 0xFEB4, 0x0B};
static const uint32_t title = 0x4B414D41UL, route = 0x54414E41UL;

static void writable(void) { writes = 0; limit = 100000; }

static SaveRecord make(const ResumeKey *key, uint32_t flags, uint16_t glyph) {
    SaveRecord record;
    memset(&record, 0, sizeof(record));
    record.key = *key;
    record.flags = flags;
    for (int n = 0; n < 2; n++)
        for (int i = 0; i < SAVE_NAME_MAX; i++) record.names[n][i] = i <= n ? (uint16_t)(glyph + n + i) : SAVE_NAME_END;
    record.clears = 2;
    record.chapter = 3;
    record.persistent[6] = 0x18;   /* flags 51 and 52 */
    record.pending[0] = 0x40;      /* flag 6 */
    record.working[2] = 0x01;      /* working flag 16 */
    return record;
}

static void put32(unsigned char *p, uint32_t v) { p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v; }
static uint32_t crc(const unsigned char *p, unsigned n) {
    uint32_t c = 0xFFFFFFFFUL;
    while (n--) { c ^= *p++; for (int b = 0; b < 8; b++) c = (c >> 1) ^ ((c & 1) ? 0xEDB88320UL : 0); }
    return ~c;
}

/* A committed record of format 2, as a build before the working flags wrote it. */
static void write_v2(unsigned offset, const ResumeKey *key, uint32_t sequence, uint32_t flags) {
    unsigned char *p = storage + offset;
    const unsigned size = 96;
    memset(p, 0, SAVE_SLOT_SIZE);
    put32(p, 0x4B4D5356UL); p[5] = 2; p[7] = (unsigned char)size;
    put32(p + 8, title); put32(p + 12, route); put32(p + 16, sequence);
    put32(p + 20, key->context); put32(p + 24, key->bank); put32(p + 28, key->address); put32(p + 32, key->bit_buffer);
    put32(p + 36, flags); put32(p + 40, 1);
    for (int i = 0; i < 2 * SAVE_NAME_MAX; i++) { p[44 + 2 * i] = 0xFF; p[45 + 2 * i] = 0xFF; }
    p[72 + 6] = 0x18;              /* persistent flags 51 and 52 */
    p[72 + SAVE_FLAG_BYTES] = 0x40;
    put32(p + size - 8, crc(p, size - 8)); put32(p + size - 4, 0x434F4D54UL);
}

/* A committed record of format 3, as a build before the choice log wrote it. */
static void write_v3(unsigned offset, const ResumeKey *key, uint32_t sequence, uint32_t flags) {
    unsigned char *p = storage + offset;
    const unsigned size = 100;
    write_v2(offset, key, sequence, flags);
    p[7] = (unsigned char)size; p[5] = 3;
    memset(p + 88, 0, 12);         /* format 2's CRC and marker */
    p[88 + 2] = 0x01;              /* working flag 16 */
    put32(p + size - 8, crc(p, size - 8)); put32(p + size - 4, 0x434F4D54UL);
}

static unsigned log_at(unsigned book, unsigned slot) { return SAVE_CHOICES_AT + (2 * book + slot) * SAVE_CHOICE_FIELDS; }

/* Whether the bookmark's choice log, edits applied, has every item of every field. */
static int full(uint16_t book, const SaveChoiceEdits *edits) { return save_store_choices_full(&io, book, title, route, edits); }

/* A committed record of the single-save format 1, as older builds wrote it. */
static void write_v1(unsigned offset, const ResumeKey *key, uint32_t sequence, uint32_t flags) {
    unsigned char *p = storage + offset;
    memset(p, 0, SAVE_SLOT_SIZE);
    put32(p, 0x4B4D5356UL); p[5] = 1; p[7] = 64;
    put32(p + 8, title); put32(p + 12, route); put32(p + 16, sequence);
    put32(p + 20, key->context); put32(p + 24, key->bank); put32(p + 28, key->address); put32(p + 32, key->bit_buffer);
    put32(p + 36, flags); put32(p + 40, 1);
    put32(p + 56, crc(p, 56)); put32(p + 60, 0x434F4D54UL);
}

#define FORMAT_AHEAD 9   /* a format later than this build's */

int main(void) {
    SaveRecord loaded;
    SaveRecord a = make(&first, 7, 0x100), b = make(&second, 9, 0x200);
    unsigned char checkpoint[sizeof(storage)];
    memset(storage, 0xFF, sizeof(storage));
    for (uint16_t book = 0; book < SAVE_BOOKS; book++)
        assert(save_store_load(&io, book, title, route, &loaded) == SAVE_EMPTY);
    writable();
    assert(save_store_write(&io, 1, title, route, &a, 0, NULL) == SAVE_VALID);
    assert(save_store_load(&io, 0, title, route, &loaded) == SAVE_EMPTY);
    assert(save_store_load(&io, 2, title, route, &loaded) == SAVE_EMPTY);
    assert(save_store_load(&io, 1, title, route, &loaded) == SAVE_VALID);
    assert(loaded.names[1][1] == 0x102 && loaded.names[1][2] == SAVE_NAME_END && loaded.chapter == 3);
    assert(loaded.persistent[6] == 0x18 && loaded.persistent[0] == 0 && loaded.pending[0] == 0x40);
    assert(loaded.working[2] == 0x01 && loaded.working[0] == 0);
    memcpy(checkpoint, storage, sizeof(storage));
    /* Interrupt every individual byte write, including commit marker writes. */
    const unsigned total = 4 * 4 + SAVE_CHOICE_FIELDS + SAVE_RECORD_SIZE;
    for (unsigned cut = 0; cut <= total; cut++) {
        memcpy(storage, checkpoint, sizeof(storage));
        writes = 0; limit = cut;
        enum SaveStatus result = save_store_write(&io, 1, title, route, &b, 0, NULL);
        assert(result == (cut == total ? SAVE_VALID : SAVE_WRITE_FAILED));
        assert(save_store_load(&io, 1, title, route, &loaded) == SAVE_VALID);
        assert(loaded.key.address == (cut == total ? second.address : first.address));
        assert(loaded.flags == (cut == total ? 9 : 7));
        assert(loaded.names[0][0] == (cut == total ? 0x200 : 0x100));
    }
    /* Corrupt the latest slot and fall back to the older intact record. */
    storage[SAVE_BOOK_SIZE + SAVE_SLOT_SIZE + 32] ^= 1;
    assert(save_store_load(&io, 1, title, route, &loaded) == SAVE_VALID);
    assert(loaded.key.address == first.address);
    /* Mismatched route/title must never trigger automatic replacement. */
    memcpy(checkpoint, storage, sizeof(storage));
    writable();
    assert(save_store_write(&io, 1, title + 1, route, &b, 0, NULL) == SAVE_INCOMPATIBLE);
    assert(!memcmp(storage, checkpoint, sizeof(storage)));
    assert(save_store_load(&io, 1, title, route + 1, &loaded) == SAVE_INCOMPATIBLE);
    /* Unknown committed format is preserved, even with a compatible other slot. */
    storage[SAVE_BOOK_SIZE + 5] = FORMAT_AHEAD;
    memcpy(checkpoint, storage, sizeof(storage));
    assert(save_store_write(&io, 1, title, route, &b, 0, NULL) == SAVE_INCOMPATIBLE);
    assert(!memcmp(storage, checkpoint, sizeof(storage)));
    writable();
    assert(save_store_write(&io, 1, title, route, &b, 1, NULL) == SAVE_VALID);
    assert(save_store_load(&io, 1, title, route, &loaded) == SAVE_VALID);
    assert(loaded.key.address == second.address && loaded.sequence == 1);
    /* A record of format 2 still resumes; its play had no working flag set. */
    memset(storage, 0, sizeof(storage));
    write_v2(SAVE_BOOK_SIZE, &second, 8, 9);
    assert(save_store_load(&io, 1, title, route, &loaded) == SAVE_VALID);
    assert(loaded.key.address == second.address && loaded.persistent[6] == 0x18 && loaded.pending[0] == 0x40);
    for (int i = 0; i < SAVE_WORK_BYTES; i++) assert(loaded.working[i] == 0);
    /* Writing over it stores this build's format with the working flags. */
    writable();
    assert(save_store_write(&io, 1, title, route, &a, 0, NULL) == SAVE_VALID);
    assert(save_store_load(&io, 1, title, route, &loaded) == SAVE_VALID);
    assert(loaded.sequence == 9 && loaded.working[2] == 0x01);
    /* Format 1 single saves are read as bookmark 0 with default names. */
    memset(storage, 0, sizeof(storage));
    write_v1(0, &first, 4, 7);
    write_v1(SAVE_SLOT_SIZE, &second, 5, 9);
    assert(save_store_load(&io, 0, title, route, &loaded) == SAVE_VALID);
    assert(loaded.key.address == second.address && loaded.sequence == 5);
    assert(loaded.names[0][0] == SAVE_NAME_END && loaded.names[1][0] == SAVE_NAME_END && loaded.clears == 0);
    assert(loaded.persistent[6] == 0 && loaded.pending[0] == 0);   /* format 1 has no flags */
    assert(save_store_load(&io, 1, title, route, &loaded) == SAVE_EMPTY);
    /* The next save replaces the older format 1 slot and keeps the sequence. */
    writable();
    assert(save_store_write(&io, 0, title, route, &a, 0, NULL) == SAVE_VALID);
    assert(save_store_load(&io, 0, title, route, &loaded) == SAVE_VALID);
    assert(loaded.key.address == first.address && loaded.sequence == 6 && loaded.names[0][0] == 0x100);
    /* Deleting a bookmark leaves the others. */
    writable();
    assert(save_store_write(&io, 2, title, route, &b, 1, NULL) == SAVE_VALID);
    save_store_erase(&io, 0);
    assert(save_store_load(&io, 0, title, route, &loaded) == SAVE_EMPTY);
    assert(save_store_load(&io, 2, title, route, &loaded) == SAVE_VALID);
    /* The choice log: a write applies its edits to the bookmark's log and the next write carries
       it on, a new game keeps it, a format 3 record reads as an empty log, and erasing clears it. */
    {
        SaveChoiceEdits take = {2, {{3, 0xF8, 0x01 | 0x08 | 0xE0}, {160, 0xF8, 0x02 | 0x10 | 0xC0}}};
        SaveChoiceEdits again = {1, {{3, 0xF8, 0x02 | 0x10 | 0xE0}}};
        SaveChoiceEdits forget = {1, {{3, (uint8_t)~0x20, 0}}};
        SaveChoiceEdits all = {0};
        memset(storage, 0, sizeof(storage));
        writable();
        assert(save_store_write(&io, 2, title, route, &a, 1, &take) == SAVE_VALID);
        assert(storage[log_at(2, 0) + 2] == 0xE9 && storage[log_at(2, 0) + 159] == 0xD2);
        assert(save_store_write(&io, 2, title, route, &b, 0, &again) == SAVE_VALID);
        assert(storage[log_at(2, 1) + 2] == 0xFA && storage[log_at(2, 1) + 159] == 0xD2);
        assert(save_store_write(&io, 2, title, route, &a, 1, &forget) == SAVE_VALID);   /* a new game */
        assert(storage[log_at(2, 0) + 2] == 0xDA && storage[log_at(2, 0) + 159] == 0xD2);
        assert(save_store_load(&io, 2, title, route, &loaded) == SAVE_VALID && loaded.sequence == 1);
        assert(!full(2, NULL));
        for (int field = 1; field <= SAVE_CHOICE_FIELDS; field++) {
            if (field == 3 || field == 160) continue;
            all.count = 1; all.edit[0] = (SaveChoiceEdit){(uint8_t)field, 0xF8, 0xF9};
            assert(save_store_write(&io, 2, title, route, &a, 0, &all) == SAVE_VALID);
        }
        assert(!full(2, NULL));                 /* field 3's item 3, field 160's items 1 and 3 to go */
        all.count = 2; all.edit[0] = (SaveChoiceEdit){3, 0xF8, 0x23}; all.edit[1] = (SaveChoiceEdit){160, 0xF8, 0x2B};
        assert(full(2, &all) && !full(2, NULL));
        assert(save_store_write(&io, 2, title, route, &a, 0, &all) == SAVE_VALID && full(2, NULL));
        assert(!full(2, &forget) && !full(1, NULL));
        /* A damaged log is a damaged record: the store falls back to the other slot. */
        assert(save_store_load(&io, 2, title, route, &loaded) == SAVE_VALID);
        uint32_t newest = loaded.sequence;
        storage[log_at(2, newest & 1 ? 0 : 1) + 40] ^= 0x80;
        assert(save_store_load(&io, 2, title, route, &loaded) == SAVE_VALID && loaded.sequence == newest - 1);
        assert(!full(2, NULL));
        save_store_erase(&io, 2);
        assert(save_store_load(&io, 2, title, route, &loaded) == SAVE_EMPTY);
        for (unsigned i = 0; i < 2 * SAVE_CHOICE_FIELDS; i++) assert(storage[log_at(2, 0) + i] == 0);
        /* A format 3 record has no log of its own, whatever its slot's block holds. */
        memset(storage, 0xFF, sizeof(storage));
        write_v3(SAVE_BOOK_SIZE + SAVE_SLOT_SIZE, &second, 8, 9);
        assert(save_store_load(&io, 1, title, route, &loaded) == SAVE_VALID && loaded.working[2] == 0x01);
        assert(loaded.working[0] == 0 && loaded.working[1] == 0 && loaded.working[3] == 0);
        assert(!full(1, NULL));
        writable();
        assert(save_store_write(&io, 1, title, route, &a, 0, &again) == SAVE_VALID);
        assert(storage[log_at(1, 0) + 2] == 0xF2 && storage[log_at(1, 0) + 3] == 0);
        assert(save_store_load(&io, 1, title, route, &loaded) == SAVE_VALID && loaded.sequence == 9);
    }
    printf("save store: %u interruption positions, corruption, formats 1 to 3, bookmarks and the choice log passed\n", total + 1);
    return 0;
}
