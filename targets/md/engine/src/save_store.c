#include "save_store.h"

#define MAGIC 0x4B4D5356UL /* KMSV */
#define COMMIT 0x434F4D54UL /* COMT */
#define FORMAT_VERSION 5   /* format 4 is the MSX2's record */
#define SCENE_VERSION 1
/* Format 1: 64-byte records of the single save, at the offsets of bookmark 0. */
#define V1_RECORD_SIZE 64
#define CRC_AT (SAVE_RECORD_SIZE - 8)
#define COMMIT_AT (SAVE_RECORD_SIZE - 4)
#define NAMES_AT 44
#define FLAGS_AT 72   /* persistent flags, then those this play has set */
#define WORK_AT 88    /* the working flags this play has set (format 3 on) */
#define CHOICES_CRC_AT 92   /* the CRC of the slot's choice log (format 5) */
#define V2_RECORD_SIZE 96
#define V3_RECORD_SIZE 100
#define CHUNK 80      /* bytes of a choice log read or written at once: each SRAM access holds the Z80 */

static uint32_t read32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

static uint16_t read16(const uint8_t *p) { return (uint16_t)((p[0] << 8) | p[1]); }

static void write32(uint8_t *p, uint32_t value)
{
    p[0] = value >> 24; p[1] = value >> 16; p[2] = value >> 8; p[3] = value;
}

static void write16(uint8_t *p, uint16_t value) { p[0] = value >> 8; p[1] = (uint8_t)value; }

/* CRC-32/ISO-HDLC, one table step per byte: saves run between pages. */
static const uint32_t crc_table[256] = {
    0x00000000UL, 0x77073096UL, 0xEE0E612CUL, 0x990951BAUL,
    0x076DC419UL, 0x706AF48FUL, 0xE963A535UL, 0x9E6495A3UL,
    0x0EDB8832UL, 0x79DCB8A4UL, 0xE0D5E91EUL, 0x97D2D988UL,
    0x09B64C2BUL, 0x7EB17CBDUL, 0xE7B82D07UL, 0x90BF1D91UL,
    0x1DB71064UL, 0x6AB020F2UL, 0xF3B97148UL, 0x84BE41DEUL,
    0x1ADAD47DUL, 0x6DDDE4EBUL, 0xF4D4B551UL, 0x83D385C7UL,
    0x136C9856UL, 0x646BA8C0UL, 0xFD62F97AUL, 0x8A65C9ECUL,
    0x14015C4FUL, 0x63066CD9UL, 0xFA0F3D63UL, 0x8D080DF5UL,
    0x3B6E20C8UL, 0x4C69105EUL, 0xD56041E4UL, 0xA2677172UL,
    0x3C03E4D1UL, 0x4B04D447UL, 0xD20D85FDUL, 0xA50AB56BUL,
    0x35B5A8FAUL, 0x42B2986CUL, 0xDBBBC9D6UL, 0xACBCF940UL,
    0x32D86CE3UL, 0x45DF5C75UL, 0xDCD60DCFUL, 0xABD13D59UL,
    0x26D930ACUL, 0x51DE003AUL, 0xC8D75180UL, 0xBFD06116UL,
    0x21B4F4B5UL, 0x56B3C423UL, 0xCFBA9599UL, 0xB8BDA50FUL,
    0x2802B89EUL, 0x5F058808UL, 0xC60CD9B2UL, 0xB10BE924UL,
    0x2F6F7C87UL, 0x58684C11UL, 0xC1611DABUL, 0xB6662D3DUL,
    0x76DC4190UL, 0x01DB7106UL, 0x98D220BCUL, 0xEFD5102AUL,
    0x71B18589UL, 0x06B6B51FUL, 0x9FBFE4A5UL, 0xE8B8D433UL,
    0x7807C9A2UL, 0x0F00F934UL, 0x9609A88EUL, 0xE10E9818UL,
    0x7F6A0DBBUL, 0x086D3D2DUL, 0x91646C97UL, 0xE6635C01UL,
    0x6B6B51F4UL, 0x1C6C6162UL, 0x856530D8UL, 0xF262004EUL,
    0x6C0695EDUL, 0x1B01A57BUL, 0x8208F4C1UL, 0xF50FC457UL,
    0x65B0D9C6UL, 0x12B7E950UL, 0x8BBEB8EAUL, 0xFCB9887CUL,
    0x62DD1DDFUL, 0x15DA2D49UL, 0x8CD37CF3UL, 0xFBD44C65UL,
    0x4DB26158UL, 0x3AB551CEUL, 0xA3BC0074UL, 0xD4BB30E2UL,
    0x4ADFA541UL, 0x3DD895D7UL, 0xA4D1C46DUL, 0xD3D6F4FBUL,
    0x4369E96AUL, 0x346ED9FCUL, 0xAD678846UL, 0xDA60B8D0UL,
    0x44042D73UL, 0x33031DE5UL, 0xAA0A4C5FUL, 0xDD0D7CC9UL,
    0x5005713CUL, 0x270241AAUL, 0xBE0B1010UL, 0xC90C2086UL,
    0x5768B525UL, 0x206F85B3UL, 0xB966D409UL, 0xCE61E49FUL,
    0x5EDEF90EUL, 0x29D9C998UL, 0xB0D09822UL, 0xC7D7A8B4UL,
    0x59B33D17UL, 0x2EB40D81UL, 0xB7BD5C3BUL, 0xC0BA6CADUL,
    0xEDB88320UL, 0x9ABFB3B6UL, 0x03B6E20CUL, 0x74B1D29AUL,
    0xEAD54739UL, 0x9DD277AFUL, 0x04DB2615UL, 0x73DC1683UL,
    0xE3630B12UL, 0x94643B84UL, 0x0D6D6A3EUL, 0x7A6A5AA8UL,
    0xE40ECF0BUL, 0x9309FF9DUL, 0x0A00AE27UL, 0x7D079EB1UL,
    0xF00F9344UL, 0x8708A3D2UL, 0x1E01F268UL, 0x6906C2FEUL,
    0xF762575DUL, 0x806567CBUL, 0x196C3671UL, 0x6E6B06E7UL,
    0xFED41B76UL, 0x89D32BE0UL, 0x10DA7A5AUL, 0x67DD4ACCUL,
    0xF9B9DF6FUL, 0x8EBEEFF9UL, 0x17B7BE43UL, 0x60B08ED5UL,
    0xD6D6A3E8UL, 0xA1D1937EUL, 0x38D8C2C4UL, 0x4FDFF252UL,
    0xD1BB67F1UL, 0xA6BC5767UL, 0x3FB506DDUL, 0x48B2364BUL,
    0xD80D2BDAUL, 0xAF0A1B4CUL, 0x36034AF6UL, 0x41047A60UL,
    0xDF60EFC3UL, 0xA867DF55UL, 0x316E8EEFUL, 0x4669BE79UL,
    0xCB61B38CUL, 0xBC66831AUL, 0x256FD2A0UL, 0x5268E236UL,
    0xCC0C7795UL, 0xBB0B4703UL, 0x220216B9UL, 0x5505262FUL,
    0xC5BA3BBEUL, 0xB2BD0B28UL, 0x2BB45A92UL, 0x5CB36A04UL,
    0xC2D7FFA7UL, 0xB5D0CF31UL, 0x2CD99E8BUL, 0x5BDEAE1DUL,
    0x9B64C2B0UL, 0xEC63F226UL, 0x756AA39CUL, 0x026D930AUL,
    0x9C0906A9UL, 0xEB0E363FUL, 0x72076785UL, 0x05005713UL,
    0x95BF4A82UL, 0xE2B87A14UL, 0x7BB12BAEUL, 0x0CB61B38UL,
    0x92D28E9BUL, 0xE5D5BE0DUL, 0x7CDCEFB7UL, 0x0BDBDF21UL,
    0x86D3D2D4UL, 0xF1D4E242UL, 0x68DDB3F8UL, 0x1FDA836EUL,
    0x81BE16CDUL, 0xF6B9265BUL, 0x6FB077E1UL, 0x18B74777UL,
    0x88085AE6UL, 0xFF0F6A70UL, 0x66063BCAUL, 0x11010B5CUL,
    0x8F659EFFUL, 0xF862AE69UL, 0x616BFFD3UL, 0x166CCF45UL,
    0xA00AE278UL, 0xD70DD2EEUL, 0x4E048354UL, 0x3903B3C2UL,
    0xA7672661UL, 0xD06016F7UL, 0x4969474DUL, 0x3E6E77DBUL,
    0xAED16A4AUL, 0xD9D65ADCUL, 0x40DF0B66UL, 0x37D83BF0UL,
    0xA9BCAE53UL, 0xDEBB9EC5UL, 0x47B2CF7FUL, 0x30B5FFE9UL,
    0xBDBDF21CUL, 0xCABAC28AUL, 0x53B39330UL, 0x24B4A3A6UL,
    0xBAD03605UL, 0xCDD70693UL, 0x54DE5729UL, 0x23D967BFUL,
    0xB3667A2EUL, 0xC4614AB8UL, 0x5D681B02UL, 0x2A6F2B94UL,
    0xB40BBE37UL, 0xC30C8EA1UL, 0x5A05DF1BUL, 0x2D02EF8DUL
};

static uint32_t crc_step(uint32_t crc, const uint8_t *p, uint16_t length)
{
    while (length--) crc = (crc >> 8) ^ crc_table[(uint8_t)(crc ^ *p++)];
    return crc;
}

static uint32_t checksum(const uint8_t *p, uint16_t length)
{
    return ~crc_step(0xFFFFFFFFUL, p, length);
}

static uint16_t slot_offset(uint16_t book, uint16_t slot)
{
    return (uint16_t)(book * SAVE_BOOK_SIZE + slot * SAVE_SLOT_SIZE);
}

static uint16_t log_offset(uint16_t book, uint16_t slot)
{
    return (uint16_t)(SAVE_CHOICES_AT + (2 * book + slot) * SAVE_CHOICE_FIELDS);
}

/* The CRC of a slot's choice log as the save memory holds it. */
static uint32_t log_checksum(const SaveIO *io, uint16_t offset)
{
    uint8_t bytes[CHUNK];
    uint32_t crc = 0xFFFFFFFFUL;
    uint16_t at;
    for (at = 0; at < SAVE_CHOICE_FIELDS; at += CHUNK) {
        io->read(offset + at, bytes, CHUNK);
        crc = crc_step(crc, bytes, CHUNK);
    }
    return ~crc;
}

/* has_log: the record has a choice log of its own (format 5), checked against its CRC. */
static enum SaveStatus read_slot(const SaveIO *io, uint16_t book, uint16_t slot, uint32_t title,
                                 uint32_t route, SaveRecord *record, int *has_log)
{
    uint8_t bytes[SAVE_SLOT_SIZE];
    uint16_t i, size, version;
    int all_zero = 1, all_ff = 1;
    *has_log = 0;
    io->read(slot_offset(book, slot), bytes, SAVE_RECORD_SIZE);
    for (i = 0; i < V1_RECORD_SIZE; i++) {
        if (bytes[i]) all_zero = 0;
        if (bytes[i] != 0xFF) all_ff = 0;
    }
    if (all_zero || all_ff) return SAVE_EMPTY;
    if (read32(bytes) != MAGIC) return SAVE_DAMAGED;
    version = read16(bytes + 4);
    size = read16(bytes + 6);
    /* Every committed record ends with its marker; an unfinished write is damage. */
    if (size < 64 || size > SAVE_SLOT_SIZE) return SAVE_DAMAGED;
    /* Records longer than this format's are read in full only to check their marker. */
    if (size > SAVE_RECORD_SIZE)
        io->read(slot_offset(book, slot) + SAVE_RECORD_SIZE, bytes + SAVE_RECORD_SIZE, size - SAVE_RECORD_SIZE);
    if (read32(bytes + size - 4) != COMMIT) return SAVE_DAMAGED;
    /* Only bookmark 0 can hold a format 1 record. A format 2 record has no working flags; it
       resumes with them clear, which is what every way of a build before them had. A record of
       format 3 or older has no choice log: it reads as one with no choice taken. */
    if (!(version == FORMAT_VERSION && size == SAVE_RECORD_SIZE) &&
        !(version == 3 && size == V3_RECORD_SIZE) &&
        !(version == 2 && size == V2_RECORD_SIZE) &&
        !(version == 1 && size == V1_RECORD_SIZE && book == 0))
        return SAVE_INCOMPATIBLE;
    if (read32(bytes + size - 8) != checksum(bytes, size - 8)) return SAVE_DAMAGED;
    if (read32(bytes + 8) != title || read32(bytes + 12) != route || read32(bytes + 40) != SCENE_VERSION)
        return SAVE_INCOMPATIBLE;
    if (version == FORMAT_VERSION) {
        if (read32(bytes + CHOICES_CRC_AT) != log_checksum(io, log_offset(book, slot))) return SAVE_DAMAGED;
        *has_log = 1;
    }
    record->sequence = read32(bytes + 16);
    record->key.context = read32(bytes + 20);
    record->key.bank = read32(bytes + 24);
    record->key.address = read32(bytes + 28);
    record->key.bit_buffer = read32(bytes + 32);
    record->flags = read32(bytes + 36);
    for (i = 0; i < 2 * SAVE_NAME_MAX; i++)
        record->names[i / SAVE_NAME_MAX][i % SAVE_NAME_MAX] =
            version == 1 ? SAVE_NAME_END : read16(bytes + NAMES_AT + 2 * i);
    record->clears = version == 1 ? 0 : read16(bytes + 68);
    record->chapter = version == 1 ? 0 : read16(bytes + 70);
    for (i = 0; i < SAVE_FLAG_BYTES; i++) {
        record->persistent[i] = version == 1 ? 0 : bytes[FLAGS_AT + i];
        record->pending[i] = version == 1 ? 0 : bytes[FLAGS_AT + SAVE_FLAG_BYTES + i];
    }
    for (i = 0; i < SAVE_WORK_BYTES; i++)
        record->working[i] = version < 3 ? 0 : bytes[WORK_AT + i];
    return SAVE_VALID;
}

/* has_log: the selected record has a choice log of its own. */
static enum SaveStatus select_record(const SaveIO *io, uint16_t book, uint32_t title, uint32_t route,
                                     SaveRecord *record, uint16_t *selected, int *has_log)
{
    SaveRecord a = {0}, b = {0};
    int log_a, log_b;
    enum SaveStatus sa = read_slot(io, book, 0, title, route, &a, &log_a);
    enum SaveStatus sb = read_slot(io, book, 1, title, route, &b, &log_b);
    *has_log = 0;
    /* Preserve an unknown format even if an older compatible slot still exists. */
    if (sa == SAVE_INCOMPATIBLE || sb == SAVE_INCOMPATIBLE) return SAVE_INCOMPATIBLE;
    if (sa == SAVE_VALID || sb == SAVE_VALID) {
        uint32_t delta = b.sequence - a.sequence;
        *selected = sa != SAVE_VALID || (sb == SAVE_VALID && delta && delta < 0x80000000UL);
        *record = *selected ? b : a;
        *has_log = *selected ? log_b : log_a;
        return SAVE_VALID;
    }
    return sa == SAVE_EMPTY && sb == SAVE_EMPTY ? SAVE_EMPTY : SAVE_DAMAGED;
}

enum SaveStatus save_store_load(const SaveIO *io, uint16_t book, uint32_t title, uint32_t route,
                                SaveRecord *record)
{
    uint16_t selected;
    int has_log;
    if (book >= SAVE_BOOKS) return SAVE_INCOMPATIBLE;
    return select_record(io, book, title, route, record, &selected, &has_log);
}

static void erase_records(const SaveIO *io, uint16_t book)
{
    uint8_t bytes[SAVE_SLOT_SIZE] = {0};
    uint16_t slot;
    for (slot = 0; slot < 2; slot++) io->write(slot_offset(book, slot), bytes, sizeof(bytes));
}

void save_store_erase(const SaveIO *io, uint16_t book)
{
    uint8_t bytes[CHUNK] = {0};
    uint16_t at;
    if (book >= SAVE_BOOKS) return;
    erase_records(io, book);
    for (at = 0; at < 2 * SAVE_CHOICE_FIELDS; at += CHUNK) io->write(log_offset(book, 0) + at, bytes, CHUNK);
}

/* Bytes FIRST.. of a choice log (FIRST + 1 is the field of bytes[0]) with the edits applied. */
static void apply_edits(const SaveChoiceEdits *edits, uint16_t first, uint8_t *bytes, uint16_t count)
{
    uint16_t i;
    if (!edits) return;
    for (i = 0; i < edits->count && i < SAVE_CHOICE_EDITS; i++) {
        const SaveChoiceEdit *edit = &edits->edit[i];
        uint16_t at = (uint16_t)(edit->field - 1);
        if (edit->field && at >= first && at < first + count)
            bytes[at - first] = (uint8_t)((bytes[at - first] & edit->keep) | edit->put);
    }
}

/* A chunk of the log the newest record of a bookmark has (from = its offset), or of zeros (from = 0). */
static void read_log(const SaveIO *io, uint16_t from, uint16_t at, uint8_t *bytes)
{
    uint16_t i;
    if (from) io->read(from + at, bytes, CHUNK);
    else for (i = 0; i < CHUNK; i++) bytes[i] = 0;
}

int save_store_choices_full(const SaveIO *io, uint16_t book, uint32_t title, uint32_t route,
                            const SaveChoiceEdits *edits)
{
    SaveRecord record;
    uint8_t bytes[CHUNK];
    uint16_t selected = 0, at, i;
    int has_log = 0;
    if (book >= SAVE_BOOKS) return 0;
    if (select_record(io, book, title, route, &record, &selected, &has_log) != SAVE_VALID) has_log = 0;
    for (at = 0; at < SAVE_CHOICE_FIELDS; at += CHUNK) {
        read_log(io, has_log ? log_offset(book, selected) : 0, at, bytes);
        apply_edits(edits, at, bytes, CHUNK);
        for (i = 0; i < CHUNK; i++)
            if ((bytes[i] | 0x07) != 0xFF) return 0;
    }
    return 1;
}

enum SaveStatus save_store_write(const SaveIO *io, uint16_t book, uint32_t title, uint32_t route,
                                 const SaveRecord *record, int new_game, const SaveChoiceEdits *edits)
{
    SaveRecord previous, check;
    uint16_t selected = 0, slot, offset, from, at, i;
    uint8_t bytes[SAVE_RECORD_SIZE] = {0};
    uint8_t chunk[CHUNK];
    const uint8_t invalid_commit[4] = {0};
    /* Where a record of each format ends, all cleared before a slot is written: a write cut short in
       its header must not leave an older record's marker at the length it now holds. */
    static const uint8_t commit_ends[] = {V1_RECORD_SIZE, V2_RECORD_SIZE, V3_RECORD_SIZE, SAVE_RECORD_SIZE};
    enum SaveStatus status;
    uint32_t sequence = 1, log_crc = 0xFFFFFFFFUL;
    int has_log = 0;
    if (book >= SAVE_BOOKS) return SAVE_INCOMPATIBLE;
    status = select_record(io, book, title, route, &previous, &selected, &has_log);
    if (!new_game && status != SAVE_EMPTY && status != SAVE_VALID) return status;
    /* The log the new record goes on from: the bookmark's, even on a new game (a record that is not
       this build's to read starts a new one). */
    from = status == SAVE_VALID && has_log ? log_offset(book, selected) : 0;
    slot = 0;
    if (!new_game && status == SAVE_VALID) { slot = 1 - selected; sequence = previous.sequence + 1; }
    /* Explicitly discard both old records, including a newer incompatible one. A new game writes
       slot 0's log in place when that is the one it goes on from. */
    if (new_game) erase_records(io, book);
    offset = slot_offset(book, slot);
    for (i = 0; i < sizeof(commit_ends); i++) io->write(offset + commit_ends[i] - 4, invalid_commit, sizeof(invalid_commit));
    for (at = 0; at < SAVE_CHOICE_FIELDS; at += CHUNK) {
        read_log(io, from, at, chunk);
        apply_edits(edits, at, chunk, CHUNK);
        io->write(log_offset(book, slot) + at, chunk, CHUNK);
        log_crc = crc_step(log_crc, chunk, CHUNK);
    }
    write32(bytes, MAGIC);
    write16(bytes + 4, FORMAT_VERSION);
    write16(bytes + 6, SAVE_RECORD_SIZE);
    write32(bytes + 8, title); write32(bytes + 12, route);
    write32(bytes + 16, sequence);
    write32(bytes + 20, record->key.context); write32(bytes + 24, record->key.bank);
    write32(bytes + 28, record->key.address); write32(bytes + 32, record->key.bit_buffer);
    write32(bytes + 36, record->flags); write32(bytes + 40, SCENE_VERSION);
    for (i = 0; i < 2 * SAVE_NAME_MAX; i++)
        write16(bytes + NAMES_AT + 2 * i, record->names[i / SAVE_NAME_MAX][i % SAVE_NAME_MAX]);
    write16(bytes + 68, record->clears);
    write16(bytes + 70, record->chapter);
    for (i = 0; i < SAVE_FLAG_BYTES; i++) {
        bytes[FLAGS_AT + i] = record->persistent[i];
        bytes[FLAGS_AT + SAVE_FLAG_BYTES + i] = record->pending[i];
    }
    for (i = 0; i < SAVE_WORK_BYTES; i++) bytes[WORK_AT + i] = record->working[i];
    write32(bytes + CHOICES_CRC_AT, ~log_crc);
    write32(bytes + CRC_AT, checksum(bytes, CRC_AT)); write32(bytes + COMMIT_AT, COMMIT);
    io->write(offset, bytes, sizeof(bytes));
    if (read_slot(io, book, slot, title, route, &check, &has_log) != SAVE_VALID || !has_log ||
        check.sequence != sequence ||
        check.key.context != record->key.context || check.key.bank != record->key.bank ||
        check.key.address != record->key.address || check.key.bit_buffer != record->key.bit_buffer ||
        check.flags != record->flags || check.clears != record->clears || check.chapter != record->chapter)
        return SAVE_WRITE_FAILED;
    for (i = 0; i < 2 * SAVE_NAME_MAX; i++)
        if (check.names[i / SAVE_NAME_MAX][i % SAVE_NAME_MAX] != record->names[i / SAVE_NAME_MAX][i % SAVE_NAME_MAX])
            return SAVE_WRITE_FAILED;
    for (i = 0; i < SAVE_FLAG_BYTES; i++)
        if (check.persistent[i] != record->persistent[i] || check.pending[i] != record->pending[i])
            return SAVE_WRITE_FAILED;
    for (i = 0; i < SAVE_WORK_BYTES; i++)
        if (check.working[i] != record->working[i]) return SAVE_WRITE_FAILED;
    return SAVE_VALID;
}
