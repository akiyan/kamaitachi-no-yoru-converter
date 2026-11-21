#include <genesis.h>
#include "savegame.h"

/* Pause the Z80 only while SRAM overlays ROM-backed PCM and music data. */
static bool begin_transfer(void)
{
    SYS_disableInts();
    DMA_waitCompletion();
    bool held = Z80_isBusTaken();
    if (!held) Z80_requestBus(TRUE);
    return held;
}

static void end_transfer(bool held)
{
    SRAM_disable();
    if (!held) Z80_releaseBus();
    SYS_enableInts();
}

static void read_block(uint16_t offset, uint8_t *bytes, uint16_t length)
{
    const vu8 *sram = (const vu8 *)(SRAM_BASE + 2UL * offset);
    bool held = begin_transfer();
    SRAM_enableRO();
    for (uint16_t i = 0; i < length; i++) bytes[i] = sram[2UL * i];
    end_transfer(held);
}

static void write_block(uint16_t offset, const uint8_t *bytes, uint16_t length)
{
    vu8 *sram = (vu8 *)(SRAM_BASE + 2UL * offset);
    bool held = begin_transfer();
    SRAM_enable();
    for (uint16_t i = 0; i < length; i++) sram[2UL * i] = bytes[i];
    end_transfer(held);
}

static const SaveIO io = {read_block, write_block};
static bool disabled;

void savegame_disable(void)
{
    disabled = TRUE;
}

enum SaveStatus savegame_load(uint16_t book, SaveRecord *record)
{
    if (disabled) return SAVE_EMPTY;
    return save_store_load(&io, book, SAVE_TITLE_ID, SAVE_ROUTE_ID, record);
}

enum SaveStatus savegame_write(uint16_t book, const SaveRecord *record, int new_game)
{
    if (disabled) return SAVE_DISABLED;
    return save_store_write(&io, book, SAVE_TITLE_ID, SAVE_ROUTE_ID, record, new_game);
}

void savegame_erase(uint16_t book)
{
    if (disabled) return;
    save_store_erase(&io, book);
}
