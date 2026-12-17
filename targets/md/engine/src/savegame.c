#include <genesis.h>
#include "savegame.h"

#ifdef PORT_EVERDRIVE_SSF
#define SSF_CTRL0 (*(vu16 *)0xA130F0)
#define SSF_CTRL4 (*(vu16 *)0xA130F8)
// Bank 31; use its upper half, which is backed by SRAM on both X-series and Pro.
// Each word holds one logical save byte, regardless of the cartridge's SRAM bus width.
#define SSF_SAVE ((vu16 *)0x240000)
#endif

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
#ifdef PORT_EVERDRIVE_SSF
    SSF_CTRL4 = 4;
    SSF_CTRL0 = 0x8000;
#else
    SRAM_disable();
#endif
    if (!held) Z80_releaseBus();
    portStoryWindowBack();      /* SRAM sat on the story's window; put the page back */
    SYS_enableInts();
}

static void read_block(uint16_t offset, uint8_t *bytes, uint16_t length)
{
    bool held = begin_transfer();
#ifdef PORT_EVERDRIVE_SSF
    SSF_CTRL4 = 31;
    for (uint16_t i = 0; i < length; i++) bytes[i] = SSF_SAVE[offset + i];
#else
    const vu8 *sram = (const vu8 *)(SRAM_BASE + 2UL * offset);
    SRAM_enableRO();
    for (uint16_t i = 0; i < length; i++) bytes[i] = sram[2UL * i];
#endif
    end_transfer(held);
}

static void write_block(uint16_t offset, const uint8_t *bytes, uint16_t length)
{
    bool held = begin_transfer();
#ifdef PORT_EVERDRIVE_SSF
    SSF_CTRL0 = 0xA000;
    SSF_CTRL4 = 31;
    for (uint16_t i = 0; i < length; i++) SSF_SAVE[offset + i] = bytes[i];
#else
    vu8 *sram = (vu8 *)(SRAM_BASE + 2UL * offset);
    SRAM_enable();
    for (uint16_t i = 0; i < length; i++) sram[2UL * i] = bytes[i];
#endif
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

enum SaveStatus savegame_write(uint16_t book, const SaveRecord *record, int new_game, const SaveChoiceEdits *edits)
{
    if (disabled) return SAVE_DISABLED;
    return save_store_write(&io, book, SAVE_TITLE_ID, SAVE_ROUTE_ID, record, new_game, edits);
}

bool savegame_choices_full(uint16_t book, const SaveChoiceEdits *edits)
{
    if (disabled) return FALSE;
    return save_store_choices_full(&io, book, SAVE_TITLE_ID, SAVE_ROUTE_ID, edits);
}

void savegame_erase(uint16_t book)
{
    if (disabled) return;
    save_store_erase(&io, book);
}
