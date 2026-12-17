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

/* Names hold source glyph codes, padded with SAVE_NAME_END. A first entry of
 * SAVE_NAME_END means the default name (format 1 records have no names). */
#define SAVE_NAME_MAX 6
#define SAVE_NAME_END 0xFFFFu
#define SAVE_FLAG_BYTES 8
/* The source's working flags (32, as its own save block holds them, docs/sfc-save-format.md): the
 * flags one play works with. The port carries the ones its ways disagree about at code they share
 * (port_route.py runtime_working); the rest it resolves while compiling. */
#define SAVE_WORK_BYTES 4

typedef struct {
    ResumeKey key;
    uint32_t flags;
    uint32_t sequence;
    uint16_t names[2][SAVE_NAME_MAX];
    uint16_t clears;    /* completed endings */
    uint16_t chapter;   /* source chapter number of the resume page, 0 if unknown */
    /* The source's persistent flags 0-63 (SRAM +$18): those of the endings reached, kept across plays.
     * pending: the flags this play has set ($1020 n, SRAM +$10); an ending adds them to persistent. */
    uint8_t persistent[SAVE_FLAG_BYTES];
    uint8_t pending[SAVE_FLAG_BYTES];
    /* The working flags this play has set ($1022 n / $1023 n), 0 in a record of format 2 or older. */
    uint8_t working[SAVE_WORK_BYTES];
} SaveRecord;

/* The source's choice log (SRAM +$208 + field for the fields 1-160, docs/profile.md): a byte a choice field,
 * kept across plays and read at an ending for the gold bookmark. It stays in the save memory - a block for
 * each record slot, tied to the slot's record by its CRC - and a write changes it by EDITS: each keeps
 * the bits of KEEP of its field's byte and adds PUT. A record of format 3 or older has a log of zeros. */
#define SAVE_CHOICE_FIELDS 160
#define SAVE_CHOICE_EDITS 4
typedef struct { uint8_t field, keep, put; } SaveChoiceEdit;   /* field 1-160 */
typedef struct { uint8_t count; SaveChoiceEdit edit[SAVE_CHOICE_EDITS]; } SaveChoiceEdits;

enum SaveStatus { SAVE_EMPTY, SAVE_VALID, SAVE_DAMAGED, SAVE_INCOMPATIBLE, SAVE_WRITE_FAILED, SAVE_DISABLED };
#define SAVE_BOOKS 3
#define SAVE_SLOT_SIZE 128
#define SAVE_BOOK_SIZE (2 * SAVE_SLOT_SIZE)
#define SAVE_RECORD_SIZE 104
/* Slot s of bookmark b keeps its choice log at SAVE_CHOICES_AT + (2 b + s) SAVE_CHOICE_FIELDS. */
#define SAVE_CHOICES_AT (SAVE_BOOKS * SAVE_BOOK_SIZE)
#define SAVE_STORAGE_BYTES (SAVE_CHOICES_AT + 2 * SAVE_BOOKS * SAVE_CHOICE_FIELDS)

enum SaveStatus save_store_load(const SaveIO *io, uint16_t book, uint32_t title, uint32_t route,
                                SaveRecord *record);
/* new_game permits replacing rejected saves; only call after explicit selection.
 * The record's sequence is assigned here. The new record's choice log is the one of the bookmark's
 * record (a new game keeps it, as the source's $04:9A4A does) with EDITS (or NULL) applied. */
enum SaveStatus save_store_write(const SaveIO *io, uint16_t book, uint32_t title, uint32_t route,
                                 const SaveRecord *record, int new_game, const SaveChoiceEdits *edits);
/* Whether every field of the bookmark's choice log, EDITS applied, has the five item bits (3-7). */
int save_store_choices_full(const SaveIO *io, uint16_t book, uint32_t title, uint32_t route,
                            const SaveChoiceEdits *edits);
/* Erase both records of one bookmark and their choice logs (explicit deletion). */
void save_store_erase(const SaveIO *io, uint16_t book);
#endif
