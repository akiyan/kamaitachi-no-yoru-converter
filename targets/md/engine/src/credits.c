// The source staff roll ($01:D96D). The SFC task scrolls BG3 up one pixel every
// three frames and, every 32 pixels, sends a 32x3-tile row to one of eight BG3
// slots (slot = row & 7, tile rows 4*slot .. 4*slot+2 of a 32x32 map). The MD
// does the same on one plane: the 256-line plane wraps like the SFC map, and a
// row is written while its slot is below the screen. See docs/staff-roll.md.
#include "credits.h"
#include "credits_data.h"
#include "textfb.h"

volatile u16 port_credits;
volatile u16 port_credits_pixel;

#if CRD_LINES

#define CRD_SLOTS 8
#define CRD_COLUMNS 32
#define CRD_SLOT_ROWS 4   // three rows of glyphs and an empty row

// The slots reuse the main text area, which is empty while the roll runs.
_Static_assert(CRD_SLOT_TILES * CRD_SLOTS <= TFB_MAIN_TILES, "staff roll slots exceed the text tile area");

static VDPPlane crdPlane;
static u16 crdBase, crdAttr;
static u16 crdWait, crdPixel, crdRow, crdSlow;
static u32 crdLast;   // vtimer of the previous tick
static u32 crdTiles[CRD_SLOT_TILES * 8];
static u16 crdMap[CRD_SLOT_ROWS * CRD_COLUMNS];

// Four 1bpp pixels (bit 3 = left) to four 4bpp pixels of color 15.
static const u16 crdNibbles[16] = {
    0x0000, 0x000F, 0x00F0, 0x00FF, 0x0F00, 0x0F0F, 0x0FF0, 0x0FFF,
    0xF000, 0xF00F, 0xF0F0, 0xF0FF, 0xFF00, 0xFF0F, 0xFFF0, 0xFFFF,
};

u16 CRD_tileCount(void) { return CRD_SLOT_TILES * CRD_SLOTS; }

void *CRD_scratch(u16 *bytes)
{
    *bytes = sizeof(crdTiles);
    return crdTiles;
}

bool CRD_isActive(void) { return port_credits != 0; }

static void crdSendRow(u16 row)
{
    u16 slot = row & (CRD_SLOTS - 1);
    u16 first = crdBase + slot * CRD_SLOT_TILES;
    u8 line = CRD_ROW_LINE[row];
    if (line == 0xFF)
    {
        memset(crdMap, 0, sizeof(crdMap));
    }
    else
    {
        const u8 *src = &CRD_TILES[CRD_LINE_FIRST[line] * 8];
        u16 count = CRD_LINE_TILES[line];
        for (u16 i = 0; i < count * 8; i++)
            crdTiles[i] = ((u32)crdNibbles[src[i] >> 4] << 16) | crdNibbles[src[i] & 15];
        DMA_queueDma(DMA_VRAM, crdTiles, first * 32, count * 16, 2);
        const u8 *map = CRD_LINE_MAP[line];
        for (u16 i = 0; i < 3 * CRD_COLUMNS; i++)
            crdMap[i] = map[i] ? crdAttr | (first + map[i] - 1) : 0;
        memset(&crdMap[3 * CRD_COLUMNS], 0, CRD_COLUMNS * 2);
    }
    // The plane is 32 cells wide, so the four rows of a slot are contiguous.
    u16 address = (crdPlane == BG_A ? VDP_BG_A : VDP_BG_B) + slot * CRD_SLOT_ROWS * CRD_COLUMNS * 2;
    DMA_queueDma(DMA_VRAM, crdMap, address, CRD_SLOT_ROWS * CRD_COLUMNS, 2);
}

void CRD_start(VDPPlane plane, u16 tileBase, u16 palette)
{
    crdPlane = plane;
    crdBase = tileBase;
    // The source BG3 has priority over the pictures, the people and the snow.
    crdAttr = TILE_ATTR(palette, TRUE, FALSE, FALSE);
    VDP_clearPlane(plane, TRUE);
    VDP_setVerticalScrollVSync(plane, 0);
    crdWait = CRD_START_DELAY;
    crdPixel = 0;
    crdRow = 0;
    crdSlow = 0;
    crdLast = vtimer;
    port_credits_pixel = 0;
    port_credits = 1;
}

void CRD_tick(void)
{
    if (port_credits != 1) return;
    // Count frames with vtimer so that a frame spent elsewhere (a long load) does not
    // slow the roll down against the pictures, which are timed the same way.
    u32 now = vtimer;
    u16 frames = now - crdLast > 600 ? 600 : now - crdLast;
    crdLast = now;
    bool sent = FALSE;
    while (frames--)
    {
        if (--crdWait) continue;
        bool row = crdRow < CRD_ROWS && crdPixel == CRD_FIRST_ROW_PIXELS + crdRow * (CRD_SLOT_ROWS * 8);
        if (row && sent) { crdWait = 1; break; }   // the row buffers hold one row per frame
        if (row) { crdSendRow(crdRow++); sent = TRUE; }
        port_credits_pixel = crdPixel;
        if (crdPixel == CRD_STOP_PIXELS) { port_credits = 2; break; }
        crdPixel++;
        // The source's task falls behind at some pixels (CRD_SLOW_PIXEL, measured).
        crdWait = CRD_FRAMES_PER_PIXEL;
        if (crdSlow < CRD_SLOW_COUNT && CRD_SLOW_PIXEL[crdSlow] == crdPixel) crdWait = CRD_SLOW_FRAMES[crdSlow++];
    }
    // The source shows its BG3VOFS unchanged; the MD plane uses the same value.
    VDP_setVerticalScrollVSync(crdPlane, port_credits_pixel);
}

#else

u16 CRD_tileCount(void) { return 0; }
void *CRD_scratch(u16 *bytes) { *bytes = 0; return NULL; }
bool CRD_isActive(void) { return FALSE; }
void CRD_start(VDPPlane plane, u16 tileBase, u16 palette) { (void)plane; (void)tileBase; (void)palette; }
void CRD_tick(void) {}

#endif
