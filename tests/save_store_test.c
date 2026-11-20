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

int main(void) {
    SaveRecord loaded;
    unsigned char checkpoint[sizeof(storage)];
    memset(storage, 0xFF, sizeof(storage));
    assert(save_store_load(&io, title, route, &loaded) == SAVE_EMPTY);
    writable();
    assert(save_store_write(&io, title, route, &first, 7, 0) == SAVE_VALID);
    memcpy(checkpoint, storage, sizeof(storage));
    /* Interrupt every individual byte write, including commit marker writes. */
    for (unsigned cut = 0; cut <= 68; cut++) {
        memcpy(storage, checkpoint, sizeof(storage));
        writes = 0; limit = cut;
        enum SaveStatus result = save_store_write(&io, title, route, &second, 9, 0);
        assert(result == (cut == 68 ? SAVE_VALID : SAVE_WRITE_FAILED));
        assert(save_store_load(&io, title, route, &loaded) == SAVE_VALID);
        assert(loaded.key.address == (cut == 68 ? second.address : first.address));
        assert(loaded.flags == (cut == 68 ? 9 : 7));
    }
    /* Corrupt the latest slot and fall back to the older intact record. */
    storage[SAVE_SLOT_SIZE + 32] ^= 1;
    assert(save_store_load(&io, title, route, &loaded) == SAVE_VALID);
    assert(loaded.key.address == first.address);
    /* Mismatched route/title must never trigger automatic replacement. */
    memcpy(checkpoint, storage, sizeof(storage));
    writable();
    assert(save_store_write(&io, title + 1, route, &second, 0, 0) == SAVE_INCOMPATIBLE);
    assert(!memcmp(storage, checkpoint, sizeof(storage)));
    assert(save_store_load(&io, title, route + 1, &loaded) == SAVE_INCOMPATIBLE);
    /* Unknown committed format is preserved, even with a compatible other slot. */
    storage[5] = 2;
    memcpy(checkpoint, storage, sizeof(storage));
    assert(save_store_write(&io, title, route, &second, 0, 0) == SAVE_INCOMPATIBLE);
    assert(!memcmp(storage, checkpoint, sizeof(storage)));
    writable();
    assert(save_store_write(&io, title, route, &second, 0, 1) == SAVE_VALID);
    assert(save_store_load(&io, title, route, &loaded) == SAVE_VALID);
    assert(loaded.key.address == second.address);
    assert(loaded.sequence == 1);
    puts("save store: all 69 interruption positions, corruption and compatibility passed");
    return 0;
}
