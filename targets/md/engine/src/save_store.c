#include "save_store.h"

#define MAGIC 0x4B4D5356UL /* KMSV */
#define COMMIT 0x434F4D54UL /* COMT */
#define FORMAT_VERSION 1
#define SCENE_VERSION 1

static uint32_t read32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

static void write32(uint8_t *p, uint32_t value)
{
    p[0] = value >> 24; p[1] = value >> 16; p[2] = value >> 8; p[3] = value;
}

static uint32_t checksum(const uint8_t *p, uint16_t length)
{
    uint32_t crc = 0xFFFFFFFFUL;
    while (length--) {
        uint8_t bit;
        crc ^= *p++;
        for (bit = 0; bit < 8; bit++) crc = (crc >> 1) ^ ((crc & 1) ? 0xEDB88320UL : 0);
    }
    return ~crc;
}

static enum SaveStatus read_slot(const SaveIO *io, uint16_t slot, uint32_t title,
                                 uint32_t route, SaveRecord *record)
{
    uint8_t bytes[SAVE_RECORD_SIZE];
    uint16_t i;
    int all_zero = 1, all_ff = 1;
    io->read(slot * SAVE_SLOT_SIZE, bytes, sizeof(bytes));
    for (i = 0; i < SAVE_RECORD_SIZE; i++) {
        if (bytes[i]) all_zero = 0;
        if (bytes[i] != 0xFF) all_ff = 0;
    }
    if (all_zero || all_ff) return SAVE_EMPTY;
    if (read32(bytes) != MAGIC || read32(bytes + 60) != COMMIT) return SAVE_DAMAGED;
    if (bytes[4] || bytes[5] != FORMAT_VERSION || bytes[6] || bytes[7] != SAVE_RECORD_SIZE)
        return SAVE_INCOMPATIBLE;
    if (read32(bytes + 56) != checksum(bytes, 56)) return SAVE_DAMAGED;
    if (read32(bytes + 8) != title || read32(bytes + 12) != route || read32(bytes + 40) != SCENE_VERSION)
        return SAVE_INCOMPATIBLE;
    record->sequence = read32(bytes + 16);
    record->key.context = read32(bytes + 20);
    record->key.bank = read32(bytes + 24);
    record->key.address = read32(bytes + 28);
    record->key.bit_buffer = read32(bytes + 32);
    record->flags = read32(bytes + 36);
    return SAVE_VALID;
}

static enum SaveStatus select_record(const SaveIO *io, uint32_t title, uint32_t route,
                                     SaveRecord *record, uint16_t *selected)
{
    SaveRecord a = {0}, b = {0};
    enum SaveStatus sa = read_slot(io, 0, title, route, &a);
    enum SaveStatus sb = read_slot(io, 1, title, route, &b);
    /* Preserve an unknown format even if an older compatible slot still exists. */
    if (sa == SAVE_INCOMPATIBLE || sb == SAVE_INCOMPATIBLE) return SAVE_INCOMPATIBLE;
    if (sa == SAVE_VALID || sb == SAVE_VALID) {
        uint32_t delta = b.sequence - a.sequence;
        *selected = sa != SAVE_VALID || (sb == SAVE_VALID && delta && delta < 0x80000000UL);
        *record = *selected ? b : a;
        return SAVE_VALID;
    }
    return sa == SAVE_EMPTY && sb == SAVE_EMPTY ? SAVE_EMPTY : SAVE_DAMAGED;
}

enum SaveStatus save_store_load(const SaveIO *io, uint32_t title, uint32_t route, SaveRecord *record)
{
    uint16_t selected;
    return select_record(io, title, route, record, &selected);
}

enum SaveStatus save_store_write(const SaveIO *io, uint32_t title, uint32_t route,
                                const ResumeKey *key, uint32_t flags, int new_game)
{
    SaveRecord previous, check;
    uint16_t selected = 0, slot, offset;
    uint8_t bytes[SAVE_RECORD_SIZE] = {0};
    const uint8_t invalid_commit[4] = {0};
    enum SaveStatus status = select_record(io, title, route, &previous, &selected);
    uint32_t sequence = 1;
    if (!new_game && status != SAVE_EMPTY && status != SAVE_VALID) return status;
    slot = 0;
    if (!new_game && status == SAVE_VALID) { slot = 1 - selected; sequence = previous.sequence + 1; }
    if (new_game) {
        /* Explicitly discard both old records, including a newer incompatible one. */
        for (offset = 0; offset < SAVE_STORAGE_BYTES; offset += sizeof(bytes))
            io->write(offset, bytes, sizeof(bytes));
    }
    write32(bytes, MAGIC);
    bytes[5] = FORMAT_VERSION;
    bytes[7] = SAVE_RECORD_SIZE;
    write32(bytes + 8, title); write32(bytes + 12, route);
    write32(bytes + 16, sequence);
    write32(bytes + 20, key->context); write32(bytes + 24, key->bank);
    write32(bytes + 28, key->address); write32(bytes + 32, key->bit_buffer);
    write32(bytes + 36, flags); write32(bytes + 40, SCENE_VERSION);
    write32(bytes + 56, checksum(bytes, 56)); write32(bytes + 60, COMMIT);
    offset = slot * SAVE_SLOT_SIZE;
    io->write(offset + 60, invalid_commit, sizeof(invalid_commit));
    io->write(offset, bytes, sizeof(bytes));
    if (read_slot(io, slot, title, route, &check) != SAVE_VALID || check.sequence != sequence ||
        check.key.context != key->context || check.key.bank != key->bank ||
        check.key.address != key->address || check.key.bit_buffer != key->bit_buffer || check.flags != flags)
        return SAVE_WRITE_FAILED;
    return SAVE_VALID;
}
