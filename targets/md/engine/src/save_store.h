#ifndef KAMA_SAVE_STORE_H
#define KAMA_SAVE_STORE_H
#ifndef _TYPES_H_
#include <stdint.h>
#endif

/* Explicit byte encoding: independent of CPU ABI, ROM layout and MD build hash. */
typedef struct {
    uint32_t context;
    uint32_t bank;
    uint32_t address;
    uint32_t bit_buffer;
} ResumeKey;

typedef struct {
    void (*read)(uint16_t offset, uint8_t *bytes, uint16_t length);
    void (*write)(uint16_t offset, const uint8_t *bytes, uint16_t length);
} SaveIO;

typedef struct {
    ResumeKey key;
    uint32_t flags;
    uint32_t sequence;
} SaveRecord;

enum SaveStatus { SAVE_EMPTY, SAVE_VALID, SAVE_DAMAGED, SAVE_INCOMPATIBLE, SAVE_WRITE_FAILED };
#define SAVE_SLOT_SIZE 128
#define SAVE_RECORD_SIZE 64
#define SAVE_STORAGE_BYTES (2 * SAVE_SLOT_SIZE)

enum SaveStatus save_store_load(const SaveIO *io, uint32_t title, uint32_t route, SaveRecord *record);
/* new_game permits replacing rejected saves; only call after explicit selection. */
enum SaveStatus save_store_write(const SaveIO *io, uint32_t title, uint32_t route,
                                const ResumeKey *key, uint32_t flags, int new_game);
#endif
