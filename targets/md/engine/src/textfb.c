#include <genesis.h>
#include "textfb.h"
#include "resources.h"     // const u8 font12_1bpp[]: the story's glyphs, ink only (scripts/port_font.py)

// グリフ blob のインデックス方式（scripts/genfont12_4bpp.py と一致）
//   lead 0x81..0x9F -> 0..30, 0xE0..0xFC -> 31..59
//   trail 0x40-0x7E -> 0..62, 0x80-0xFC -> 63..187
//   index = leadIdx*188 + trailIdx
//   ただし ROM に載る font12_1bpp[] は本シナリオが使う字だけを詰めた blob
//   上記 index → 詰めた位置の変換は font12_idx[]（u16）が持つ。
#define FONT12_STRIDE         188
#ifndef PORT_SOURCE_GLYPHS
#error "The font is the source's glyphs as ink rows (scripts/port_font.py): build with PORT_SOURCE_GLYPHS"
#endif
const u32 port_compiled_font_bytes = sizeof(font12_1bpp);
// The blit draws a 16x16 fragment of 4bpp pairs: 15 the ink, 14 its shadow, 0 nothing.
#define FONT12_FRAG_W         16
#define FONT12_FRAG_H         16
#define FONT12_FRAG_ROW_BYTES 8
// The ROM keeps only the ink, 14 rows of 16 bits with bit 15 the left pixel: 28 bytes a glyph
// where the fragment is 128. glyphFrag makes the fragment from them.
#define FONT12_INK_ROWS       14
#define FONT12_GLYPH_BYTES    (FONT12_INK_ROWS * 2)
#define FONT12_FRAG_BYTES     (FONT12_FRAG_ROW_BYTES * FONT12_FRAG_H)
#define FONT12_SLOT_ABSENT    0xFFFF   // font12_idx[] の「未収録」（subsetfont.py と一致）
#define TFB_PX_W              (TFB_WT * 8)
#define TFB_PX_H              (TFB_HT * 8)

#ifndef TFB_SPRITE
static VDPPlane tfbPlane;
#endif
static u16 tfbBase;                       // 領域先頭 VRAM タイル
static u8  tfbFb[TFB_TILES][32];          // 4bpp タイルの RAM ミラー（行優先: cell = row*TFB_WT + col）

static u8 cursorUnder[16][3][4];       // At most three tile rows across the 16px cursor.
static s16 cursorX, cursorY;
static bool cursorSaved;

#define NIB_END 0xFF
static const u8 nibbleBits[16][5] = {
    { NIB_END },
    { 3, NIB_END },
    { 2, NIB_END },
    { 2, 3, NIB_END },
    { 1, NIB_END },
    { 1, 3, NIB_END },
    { 1, 2, NIB_END },
    { 1, 2, 3, NIB_END },
    { 0, NIB_END },
    { 0, 3, NIB_END },
    { 0, 2, NIB_END },
    { 0, 2, 3, NIB_END },
    { 0, 1, NIB_END },
    { 0, 1, 3, NIB_END },
    { 0, 1, 2, NIB_END },
    { 0, 1, 2, 3, NIB_END },
};

static inline s16 fontLeadIdx(u8 lead)
{
    if (lead >= 0x81 && lead <= 0x9F)
        return lead - 0x81;
    if (lead >= 0xE0 && lead <= 0xFC)
        return 31 + (lead - 0xE0);
    return -1;
}

static inline s16 fontTrailIdx(u8 trail)
{
    if (trail >= 0x40 && trail <= 0x7E)
        return trail - 0x40;
    if (trail >= 0x80 && trail <= 0xFC)
        return (trail - 0x80) + 63;
    return -1;
}

#ifdef TFB_SPRITE
// 行優先ミラーの cell(=row*TFB_WT+col) を、スプライトブロック順 VRAM タイルへ写像。
//   バンド sr=row/4（0..4=連続領域 tfbBase, 5=0xD000 EXT）。バンド内 = sc*16（列7のみ 4tile 幅）。
//   スプライト内タイル = lc*4 + lr（列優先・高さ4）。
static inline u16 tileIndexForCell(u16 cell)
{
    u16 col = cell % TFB_WT, row = cell / TFB_WT;
    u16 sr = row >> 2, lr = row & 3;
    u16 sc = col >> 2, lc = col & 3;
    u16 mainBands = TFB_MAIN_HT >> 2;                 // 5
    u16 bandBase = (sr < mainBands)
                       ? (u16)(tfbBase + sr * (TFB_WT * 4))
                       : (u16)(TFB_EXT_TILE_BASE + (sr - mainBands) * (TFB_WT * 4));
    return bandBase + sc * 16 + lc * 4 + lr;
}
#else
static inline u16 tileIndexForCell(u16 cell)
{
    if (cell < TFB_MAIN_TILES)
        return tfbBase + cell;
#if TFB_TAIL_TILES
    if (cell >= TFB_MAIN_TILES + TFB_EXT_TILES)
        return TFB_TAIL_TILE_BASE + cell - TFB_MAIN_TILES - TFB_EXT_TILES;
#endif
    return TFB_EXT_TILE_BASE + (cell - TFB_MAIN_TILES);
}
#endif

// SJIS 全角 → glyph のインクの行（範囲外/未収録は NULL）
//   font12_1bpp[] は本シナリオが使う字だけを詰めた blob（scripts/port_font.py が生成）なので、
//   密インデックスをそのまま掛け算せず font12_idx[] で「詰めた位置」へ引き直してから参照する。
static const u16 *glyphPtr(u8 lead, u8 trail)
{
    s16 li = fontLeadIdx(lead);
    s16 ti = fontTrailIdx(trail);
    if (li < 0 || ti < 0)
        return NULL;
    u32 idx = (u32)li * FONT12_STRIDE + (u16)ti;
    if (idx >= sizeof(font12_idx) / 2)
        return NULL;
    u16 slot = ((const u16 *)font12_idx)[idx];
    if (slot == FONT12_SLOT_ABSENT)
        return NULL;
    u32 base = (u32)slot * FONT12_GLYPH_BYTES;
    if (base + FONT12_GLYPH_BYTES > sizeof(font12_1bpp))
        return NULL;
    return (const u16 *)&font12_1bpp[base];
}

// A byte of pixels as four bytes of 4bpp pairs, 15 for each pixel that is set (glyph_a.s reads it).
#define SPREAD4(b) (((b) & 8 ? 0xF000u : 0) | ((b) & 4 ? 0x0F00u : 0) | ((b) & 2 ? 0x00F0u : 0) | ((b) & 1 ? 0x000Fu : 0))
#define SPREAD1(b) (((u32)SPREAD4((b) >> 4) << 16) | SPREAD4((b) & 15))
#define SPREAD4X(b) SPREAD1(b), SPREAD1((b) + 1), SPREAD1((b) + 2), SPREAD1((b) + 3)
#define SPREAD16(b) SPREAD4X(b), SPREAD4X((b) + 4), SPREAD4X((b) + 8), SPREAD4X((b) + 12)
const u32 tfbSpreadPixels[256] = {
    SPREAD16(0x00), SPREAD16(0x10), SPREAD16(0x20), SPREAD16(0x30), SPREAD16(0x40), SPREAD16(0x50), SPREAD16(0x60), SPREAD16(0x70),
    SPREAD16(0x80), SPREAD16(0x90), SPREAD16(0xA0), SPREAD16(0xB0), SPREAD16(0xC0), SPREAD16(0xD0), SPREAD16(0xE0), SPREAD16(0xF0),
};

// Longs of pixels are in the 68000's order; a host test (little-endian) swaps them to match.
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
#define BE32(v) __builtin_bswap32(v)
#else
#define BE32(v) (v)
#endif

// The glyph's 4bpp fragment from its ink rows: 15 the ink, 14 its shadow one pixel right, down and
// down-right (port_font.render). Bold, as the source draws it, is the glyph over a copy one pixel
// to the right; ORing the 4bpp pairs that way gives the same as widening the ink and shading that.
// The fragment's rows [*top, return) hold anything; rows 0..14 are written, row 15 is left as it was.
static u16 glyphFrag(const u16 *ink, bool bold, u32 frag[FONT12_FRAG_H * 2], u16 *top)
{
    u16 above = 0, first = FONT12_FRAG_H, end = 0;
    for (u16 y = 0; y <= FONT12_INK_ROWS; y++)    // the last row is the shadow of the ink's last
    {
        u16 row = y < FONT12_INK_ROWS ? ink[y] : 0;
        if (bold) row |= row >> 1;
        u16 shade = (row >> 1) | above | (above >> 1);
        above = row;
        if (!(row | shade)) { frag[2 * y] = frag[2 * y + 1] = 0; continue; }
        // Ink wins where both are set: 15 | 14 is 15.
        frag[2 * y] = BE32(tfbSpreadPixels[row >> 8] | (tfbSpreadPixels[shade >> 8] & 0xEEEEEEEE));
        frag[2 * y + 1] = BE32(tfbSpreadPixels[row & 0xFF] | (tfbSpreadPixels[shade & 0xFF] & 0xEEEEEEEE));
        if (first == FONT12_FRAG_H) first = y;
        end = y + 1;
    }
    *top = first;
    return end;
}

// Glyph body pixels (15 in the font) are written with this index.
static u8 tfbInk = TFB_GLYPH_PAL_IDX;
#define TFB_INK(c) ((c) == TFB_GLYPH_PAL_IDX ? tfbInk : (c))
// Glyph shadow pixels are drawn unless switched off (source bookmark text has none).
static bool tfbShadow = TRUE;
#define TFB_DRAWN(c) ((c) == TFB_GLYPH_PAL_IDX || tfbShadow)

void TFB_setInk(u8 index)
{
    tfbInk = index;
}

void TFB_setShadow(bool on)
{
    tfbShadow = on;
}

// 領域相対ピクセル (rx,ry) に色 index を打つ（範囲外はクリップ）
static inline void setPix(s16 rx, s16 ry, u8 color)
{
    if (rx < 0 || ry < 0 || rx >= TFB_PX_W || ry >= TFB_PX_H)
        return;
    u8 *t = tfbFb[(ry >> 3) * TFB_WT + (rx >> 3)];
    u8 *b = &t[(ry & 7) * 4 + ((rx & 7) >> 1)];
    if (rx & 1) *b = (*b & 0xF0) | color;
    else        *b = (*b & 0x0F) | (color << 4);
}

static inline void setPixFast(u16 cellRow, u8 rowOff, s16 rx, u8 color)
{
    u8 *b = &tfbFb[cellRow + (rx >> 3)][rowOff + ((rx & 7) >> 1)];
    if (rx & 1) *b = (*b & 0xF0) | color;
    else        *b = (*b & 0x0F) | (color << 4);
}

// 空き画素（index0）のときだけ色を打つ。縁取りが既存グリフ（白）や既存縁を上書きしないため。
static inline void setPixIfEmpty(s16 rx, s16 ry, u8 color)
{
    if (rx < 0 || ry < 0 || rx >= TFB_PX_W || ry >= TFB_PX_H)
        return;
    u8 *t = tfbFb[(ry >> 3) * TFB_WT + (rx >> 3)];
    u8 *b = &t[(ry & 7) * 4 + ((rx & 7) >> 1)];
    if (rx & 1) { if ((*b & 0x0F) == 0) *b = (*b & 0xF0) | color; }
    else        { if ((*b & 0xF0) == 0) *b = (*b & 0x0F) | (color << 4); }
}

static inline void setPixIfEmptyFast(u16 cellRow, u8 rowOff, s16 rx, u8 color)
{
    u8 *b = &tfbFb[cellRow + (rx >> 3)][rowOff + ((rx & 7) >> 1)];
    if (rx & 1) { if ((*b & 0x0F) == 0) *b = (*b & 0xF0) | color; }
    else        { if ((*b & 0xF0) == 0) *b = (*b & 0x0F) | (color << 4); }
}

static inline void blendPix(s16 rx, s16 ry, u8 color)
{
    if (rx < 0 || ry < 0 || rx >= TFB_PX_W || ry >= TFB_PX_H || !TFB_DRAWN(color))
        return;
    u8 *t = tfbFb[(ry >> 3) * TFB_WT + (rx >> 3)];
    u8 *b = &t[(ry & 7) * 4 + ((rx & 7) >> 1)];
    if (rx & 1)
    {
        u8 old = *b & 0x0F;
        if (color == TFB_GLYPH_PAL_IDX || old == 0)
            *b = (*b & 0xF0) | TFB_INK(color);
    }
    else
    {
        u8 old = *b & 0xF0;
        if (color == TFB_GLYPH_PAL_IDX || old == 0)
            *b = (*b & 0x0F) | (TFB_INK(color) << 4);
    }
}

// TRUE until something is drawn after the last full clear.
static bool tfbBlank = TRUE;

#ifndef TFB_SPRITE
// A page clear empties the RAM mirror at once but leaves VRAM to
// TFB_service(), which uploads the zeroed rows a few per frame. Waiting for a
// 26 KB VRAM fill during active display stopped the game loop (and the snow)
// for about six frames. Rows record the columns that VRAM may still show
// (dirty) and the columns that still need the cleared mirror (pending).
#define TFB_CLEAR_TILES_PER_FRAME 96
// The dissolve ($50) has to put the whole area up inside its step of six frames, where a clear may
// take as long as it likes: 160 tiles is 5 KB a frame, which VBlank's DMA has room for, and takes the
// area's 744 tiles in five - so the step's own six frames are what sets the pace, as the source's do.
#define TFB_DISSOLVE_TILES_PER_FRAME 160
static s16 tfbDirtyLo[TFB_HT], tfbDirtyHi[TFB_HT], tfbPendLo[TFB_HT], tfbPendHi[TFB_HT];
static bool tfbClearing;
static u16  tfbBudget = TFB_CLEAR_TILES_PER_FRAME;   // tiles a frame TFB_service may send

// Zeroing row by row showed the clear as a wipe from the top. The first
// service after a clear therefore points the rows it cannot zero yet at tile 0
// (transparent), so the old page vanishes in one frame. Hidden rows get their
// own tiles back in the frame that has zeroed every pending row above them,
// or when something is drawn there first. Hidden rows that were not pending
// already hold zeroed tiles.
//
// Both maps keep the plane's row stride, so a run of rows is a single
// transfer: one queue entry per frame instead of one per row, which pushed the
// clearing frame past its VBlank. The cells between rows lie outside the area
// and stay tile 0, as the plane has them.
#define TFB_PLANE_W 32                       // VDP_setPlaneSize(32, 32) in main.c
typedef char tfbAreaFitsPlane[TFB_RX + TFB_WT <= TFB_PLANE_W ? 1 : -1];
static u16 tfbMap[TFB_HT * TFB_PLANE_W];     // the area's name table: each cell's own tile
static const u16 tfbBlankMap[TFB_HT * TFB_PLANE_W] = {0};
static bool tfbHidden[TFB_HT];
static bool tfbHideDue;

// Zero n mirror tiles from the end, one 32-byte movem per tile: 82 cycles a
// tile against 106 with memsetU32. The page clear zeroes up to 26 KB here in
// one frame, and that frame also queues the hide, so it must not get slower.
static void zeroTiles(u8 (*tile)[32], u16 n)
{
    if (!n) return;
#ifdef __m68k__
    u8 (*end)[32] = tile + n;
    n--;
    __asm__ volatile (
        "moveq #0,%%d1\n\t"
        "moveq #0,%%d2\n\t"
        "moveq #0,%%d3\n\t"
        "moveq #0,%%d4\n\t"
        "moveq #0,%%d5\n\t"
        "moveq #0,%%d6\n\t"
        "moveq #0,%%d7\n\t"
        "movea.l %%d1,%%a1\n"
        "1:\n\t"
        "movem.l %%d1-%%d7/%%a1,-(%0)\n\t"
        "dbra %1,1b"
        : "+a"(end), "+d"(n)
        :
        : "d1", "d2", "d3", "d4", "d5", "d6", "d7", "a1", "memory");
#else
    memsetU32((u32 *)tile, 0, (u32)n * 8);
#endif
}

// Rows r0..r1 of the area take their entries from map.
static void queueRows(u16 r0, u16 r1, const u16 *map)
{
    DMA_queueDma(DMA_VRAM, (void *)&map[r0 * TFB_PLANE_W + TFB_RX], VDP_getPlaneAddress(tfbPlane, TFB_RX, TFB_RY + r0),
                 (r1 - r0) * TFB_PLANE_W + TFB_WT, 2);
}
#endif

bool TFB_isBlank(void)
{
    return tfbBlank;
}

// While batching, drawing only grows this rectangle; TFB_endBatch uploads it once.
static bool tfbBatch;
static s16 batchC0, batchR0, batchC1, batchR1;

// 領域相対のタイル矩形 [tc0..tc1] x [tr0..tr1] を VRAM へ転送（行ごとに連続転送）
static void uploadTiles(s16 tc0, s16 tr0, s16 tc1, s16 tr1)
{
    tfbBlank = FALSE;
    if (tc0 < 0) tc0 = 0;
    if (tr0 < 0) tr0 = 0;
    if (tc1 > TFB_WT - 1) tc1 = TFB_WT - 1;
    if (tr1 > TFB_HT - 1) tr1 = TFB_HT - 1;
    if (tc1 < tc0 || tr1 < tr0)
        return;
    if (tfbBatch)
    {
        if (tc0 < batchC0) batchC0 = tc0;
        if (tr0 < batchR0) batchR0 = tr0;
        if (tc1 > batchC1) batchC1 = tc1;
        if (tr1 > batchR1) batchR1 = tr1;
        return;
    }
#ifdef TFB_SPRITE
    // スプライトブロック順 VRAM は行方向に連続しないので 1 タイルずつ転送（触れた矩形は小さい）。
    for (s16 tr = tr0; tr <= tr1; tr++)
        for (s16 tc = tc0; tc <= tc1; tc++)
        {
            u16 cell = tr * TFB_WT + tc;
            VDP_loadTileData((const u32 *)tfbFb[cell], tileIndexForCell(cell), 1, DMA_QUEUE);
        }
#else
    for (s16 tr = tr0; tr <= tr1; tr++)
    {
        // A row still waiting for its clear is uploaded whole from the mirror.
        s16 lo = tc0, hi = tc1;
        if (tfbPendLo[tr] <= tfbPendHi[tr])
        {
            if (tfbPendLo[tr] < lo) lo = tfbPendLo[tr];
            if (tfbPendHi[tr] > hi) hi = tfbPendHi[tr];
            tfbPendLo[tr] = TFB_WT; tfbPendHi[tr] = -1;
        }
        if (lo < tfbDirtyLo[tr]) tfbDirtyLo[tr] = lo;
        if (hi > tfbDirtyHi[tr]) tfbDirtyHi[tr] = hi;
        u16 cell = tr * TFB_WT + lo;
        VDP_loadTileData((const u32 *)tfbFb[cell], tileIndexForCell(cell), hi - lo + 1, DMA_QUEUE);
        if (tfbHidden[tr])
        {
            queueRows(tr, tr, tfbMap);
            tfbHidden[tr] = FALSE;
        }
    }
#endif
}

#ifndef TFB_SPRITE
bool TFB_isClearing(void)
{
    return tfbClearing;
}

// Picture effect $50 (progressively_mask_wram_buffer_2c00, $03:85FD): the source takes the text away
// two of the 64 pixel positions of every 8x8 tile at a time (scripts/end_glyph_tables.py's order with
// the row one less), uploading each step as it goes. Clearing the RAM mirror and leaving the rows to
// TFB_service's budget gives the same thing: its 96 tiles a frame are what the step's six frames buy.
void TFB_dissolveStep(u8 posA, u8 posB)
{
    for (u16 k = 0; k < 2; k++)
    {
        u8 pos = k ? posB : posA;
        u16 off = (u16)(pos >> 3) * 4 + (u16)((pos & 7) >> 1);   // 4bpp: a byte holds two pixels
        u8 keep = (pos & 1) ? 0xF0 : 0x0F;                       // the left pixel is the high nibble
        for (u16 cell = 0; cell < TFB_TILES; cell++) tfbFb[cell][off] &= keep;
    }
    for (u16 r = 0; r < TFB_HT; r++)
    {
        tfbPendLo[r] = 0;
        tfbPendHi[r] = TFB_WT - 1;
    }
    tfbBudget = TFB_DISSOLVE_TILES_PER_FRAME;
    tfbClearing = TRUE;
}

void TFB_service(void)
{
    if (!tfbClearing) return;
    u16 budget = tfbBudget;
    u16 tr = 0;
    for (; tr < TFB_HT; tr++)
    {
        if (tfbPendLo[tr] > tfbPendHi[tr]) continue;
        u16 n = tfbPendHi[tr] - tfbPendLo[tr] + 1;
        if (n > budget) break;
        u16 cell = tr * TFB_WT + tfbPendLo[tr];
        VDP_loadTileData((const u32 *)tfbFb[cell], tileIndexForCell(cell), n, DMA_QUEUE);
        tfbPendLo[tr] = TFB_WT; tfbPendHi[tr] = -1;
        budget -= n;
    }
    tfbClearing = tr < TFB_HT;
    if (!tfbClearing) tfbBudget = TFB_CLEAR_TILES_PER_FRAME;

    // Every row above tr is clear now. Rewriting a shown row's own entries is harmless.
    s16 first = -1;
    for (u16 r = 0; r < tr; r++)
        if (tfbHidden[r])
        {
            if (first < 0) first = r;
            tfbHidden[r] = FALSE;
        }
    if (first >= 0) queueRows(first, tr - 1, tfbMap);

    if (tfbClearing && tfbHideDue)
    {
        u16 last = tr;
        for (u16 r = tr; r < TFB_HT; r++)
            if (tfbPendLo[r] <= tfbPendHi[r]) last = r;
        for (u16 r = tr; r <= last; r++) tfbHidden[r] = TRUE;
        queueRows(tr, last, tfbBlankMap);
    }
    tfbHideDue = FALSE;
}

// While nothing is shown, point the whole area at tile 0 (low priority) so that shadow mode
// can darken the picture under it; high-priority cells would keep it bright. Drawing gives a
// row its own tiles back, as for a hidden row. Not while a clear is still being sent.
bool TFB_quiet(bool on)
{
    if (on)
    {
        if (!tfbBlank || tfbClearing) return FALSE;
        for (u16 tr = 0; tr < TFB_HT; tr++) tfbHidden[tr] = TRUE;
        queueRows(0, TFB_HT - 1, tfbBlankMap);
        return TRUE;
    }
    // Rows still waiting for their clear stay hidden until TFB_service has zeroed them.
    s16 first = -1;
    for (u16 tr = 0; tr <= TFB_HT; tr++)
    {
        bool show = tr < TFB_HT && tfbHidden[tr] && tfbPendLo[tr] > tfbPendHi[tr];
        if (show) { tfbHidden[tr] = FALSE; if (first < 0) first = tr; }
        else if (first >= 0) { queueRows(first, tr - 1, tfbMap); first = -1; }
    }
    return TRUE;
}

// Rows r0..r1 show blank (lend: their tiles hold something else for a while) or their own again.
void TFB_lendRows(u16 r0, u16 r1, bool lend)
{
    for (u16 tr = r0; tr <= r1; tr++) queueRows(tr, tr, lend || tfbHidden[tr] ? tfbBlankMap : tfbMap);
}

void TFB_release(void)
{
    for (u16 tr = 0; tr < TFB_HT; tr++)
    {
        tfbHidden[tr] = FALSE;
        tfbDirtyLo[tr] = tfbPendLo[tr] = TFB_WT;
        tfbDirtyHi[tr] = tfbPendHi[tr] = -1;
    }
    tfbClearing = FALSE;
    tfbHideDue = FALSE;
}
#else
bool TFB_isClearing(void) { return FALSE; }
void TFB_service(void) {}
void TFB_release(void) {}
void TFB_lendRows(u16 r0, u16 r1, bool lend) { (void)r0; (void)r1; (void)lend; }
bool TFB_quiet(bool on) { return !on; }
#endif

#ifdef TFB_SPRITE
void TFB_init(VDPPlane plane, u16 pal, u16 baseTile)
{
    (void)plane;                                     // スプライト格子では BG プレーンを使わない
    tfbBase = baseTile;

    // 48 スプライトの格子を SAT へ固定配置（位置・タイル参照は不変。以後は参照タイルの中身だけ更新）。
    u16 mainBands = TFB_MAIN_HT >> 2;
    for (u16 sr = 0; sr < TFB_SPR_ROWS; sr++)
    {
        u16 bandBase = (sr < mainBands)
                           ? (u16)(tfbBase + sr * (TFB_WT * 4))
                           : (u16)(TFB_EXT_TILE_BASE + (sr - mainBands) * (TFB_WT * 4));
        for (u16 sc = 0; sc < TFB_SPR_COLS; sc++)
        {
            u16 idx  = TFB_SPR_BASE + sr * TFB_SPR_COLS + sc;
            u16 wt   = (sc < TFB_SPR_COLS - 1) ? 4 : 1;   // 最終列のみ 8px(1tile)幅
            u16 tile = bandBase + sc * 16;
            u8  link = (idx == TFB_SPR_BASE + TFB_SPR_COUNT - 1) ? 0 : (u8)(idx + 1);
            VDP_setSpriteFull(idx, (s16)(TFB_RX * 8 + sc * 32), (s16)(TFB_RY * 8 + sr * 32),
                              SPRITE_SIZE(wt, 4),
                              TILE_ATTR_FULL(pal, TRUE, FALSE, FALSE, tile), link);
        }
    }
    VDP_updateSprites(TFB_SPR_COUNT, DMA_QUEUE);
    TFB_clear();
}
#else
void TFB_init(VDPPlane plane, u16 pal, u16 baseTile)
{
    tfbPlane = plane;
    tfbBase = baseTile;

    // 領域のネームテーブルを固定割り当て（各セルが専用 VRAM タイルを指す）
    for (u16 tr = 0; tr < TFB_HT; tr++)
    {
        u16 attrBase = TILE_ATTR_FULL(pal, TRUE, FALSE, FALSE, tileIndexForCell(tr * TFB_WT));
        u16 *entry = &tfbMap[tr * TFB_PLANE_W + TFB_RX];
        for (u16 tc = 0; tc < TFB_WT; tc++) entry[tc] = attrBase + tc;   // no division per cell: init is timed
        VDP_fillTileMapRectInc(plane, attrBase, TFB_RX, TFB_RY + tr, TFB_WT, 1);
    }
    TFB_clearNow();
}
#endif

static void clearMirror(void)
{
    cursorSaved = FALSE;
    tfbBlank = TRUE;
    memsetU32((u32 *)tfbFb, 0, (u32)TFB_TILES * 8);
}

void TFB_clearNow(void)
{
    clearMirror();
    VDP_fillTileData(0, tfbBase, TFB_MAIN_TILES, TRUE);
    VDP_fillTileData(0, TFB_EXT_TILE_BASE, TFB_EXT_TILES, TRUE);
#if TFB_TAIL_TILES
    VDP_fillTileData(0, TFB_TAIL_TILE_BASE, TFB_TAIL_TILES, TRUE);
#endif
#ifndef TFB_SPRITE
    // A hide queued in this frame would land after a map written by the CPU.
    bool hidden = FALSE;
    for (u16 tr = 0; tr < TFB_HT; tr++)
    {
        hidden |= tfbHidden[tr];
        tfbHidden[tr] = FALSE;
        tfbDirtyLo[tr] = tfbPendLo[tr] = TFB_WT;
        tfbDirtyHi[tr] = tfbPendHi[tr] = -1;
    }
    if (hidden) queueRows(0, TFB_HT - 1, tfbMap);
    tfbClearing = FALSE;
    tfbHideDue = FALSE;
#endif
}

void TFB_clear(void)
{
#ifdef TFB_SPRITE
    TFB_clearNow();
#else
    cursorSaved = FALSE;
    tfbBlank = TRUE;
    for (u16 tr = 0; tr < TFB_HT; tr++)
    {
        // Everything drawn since the last clear now waits for the zeroed mirror.
        // Only those columns hold pixels, so only they are zeroed in RAM.
        if (tfbDirtyLo[tr] <= tfbDirtyHi[tr])
        {
            zeroTiles(&tfbFb[tr * TFB_WT + tfbDirtyLo[tr]], tfbDirtyHi[tr] - tfbDirtyLo[tr] + 1);
            if (tfbDirtyLo[tr] < tfbPendLo[tr]) tfbPendLo[tr] = tfbDirtyLo[tr];
            if (tfbDirtyHi[tr] > tfbPendHi[tr]) tfbPendHi[tr] = tfbDirtyHi[tr];
            tfbClearing = TRUE;
            tfbHideDue = TRUE;
        }
        tfbDirtyLo[tr] = TFB_WT; tfbDirtyHi[tr] = -1;
    }
#endif
}

// 12bit 幅・n 行の 1bpp ビットマップ（bit11=左端）を右下寄りシャドウつきで合成描画する。
static void blitRows(const u16 *rows, u8 n, s16 px, s16 py, bool bold)
{
    s16 ox = px - TFB_RX * 8;
    s16 oy = py - TFB_RY * 8;
    bool fast = (ox >= 0 && oy >= 0 && ox + 13 < TFB_PX_W && oy + n < TFB_PX_H);

    // 右・下・右下の黒シャドウを打ってから白を置く。空行と0ビットは走査しない。
    if (fast)
    {
        for (u8 gy = 0; gy < n; gy++)
        {
            u16 row = rows[gy];
            if (!row)
                continue;

            s16 y0 = oy + gy;
            s16 y1 = y0 + 1;
            u16 cellRow0 = (y0 >> 3) * TFB_WT;
            u16 cellRow1 = (y1 >> 3) * TFB_WT;
            u8 rowOff0 = (y0 & 7) * 4;
            u8 rowOff1 = (y1 & 7) * 4;

            for (u8 chunk = 0; chunk < 3; chunk++)
            {
                u8 nib = (row >> (8 - (chunk << 2))) & 0x0F;
                if (!nib)
                    continue;

                const u8 *bits = nibbleBits[nib];
                u8 base = chunk << 2;
                u8 bit;
                while ((bit = *bits++) != NIB_END)
                {
                    s16 x = ox + base + bit;
                    setPixIfEmptyFast(cellRow0, rowOff0, x + 1, TFB_SHADOW_PAL_IDX);
                    setPixIfEmptyFast(cellRow1, rowOff1, x,     TFB_SHADOW_PAL_IDX);
                    setPixIfEmptyFast(cellRow1, rowOff1, x + 1, TFB_SHADOW_PAL_IDX);
                    if (bold)
                    {
                        setPixIfEmptyFast(cellRow0, rowOff0, x + 2, TFB_SHADOW_PAL_IDX);
                        setPixIfEmptyFast(cellRow1, rowOff1, x + 1, TFB_SHADOW_PAL_IDX);
                        setPixIfEmptyFast(cellRow1, rowOff1, x + 2, TFB_SHADOW_PAL_IDX);
                    }
                    setPixFast(cellRow0, rowOff0, x, TFB_GLYPH_PAL_IDX);
                    if (bold) setPixFast(cellRow0, rowOff0, x + 1, TFB_GLYPH_PAL_IDX);
                }
            }
        }
    }
    else
    {
        for (u8 gy = 0; gy < n; gy++)
        {
            u16 row = rows[gy];
            if (!row)
                continue;

            for (u8 chunk = 0; chunk < 3; chunk++)
            {
                u8 nib = (row >> (8 - (chunk << 2))) & 0x0F;
                if (!nib)
                    continue;

                const u8 *bits = nibbleBits[nib];
                u8 base = chunk << 2;
                u8 bit;
                while ((bit = *bits++) != NIB_END)
                {
                    s16 gx = base + bit;
                    setPixIfEmpty(ox + gx + 1, oy + gy,     TFB_SHADOW_PAL_IDX);
                    setPixIfEmpty(ox + gx,     oy + gy + 1, TFB_SHADOW_PAL_IDX);
                    setPixIfEmpty(ox + gx + 1, oy + gy + 1, TFB_SHADOW_PAL_IDX);
                    if (bold)
                    {
                        setPixIfEmpty(ox + gx + 2, oy + gy,     TFB_SHADOW_PAL_IDX);
                        setPixIfEmpty(ox + gx + 1, oy + gy + 1, TFB_SHADOW_PAL_IDX);
                        setPixIfEmpty(ox + gx + 2, oy + gy + 1, TFB_SHADOW_PAL_IDX);
                    }
                    setPix(ox + gx, oy + gy, TFB_GLYPH_PAL_IDX);
                    if (bold) setPix(ox + gx + 1, oy + gy, TFB_GLYPH_PAL_IDX);
                }
            }
        }
    }

    // シャドウは右下へ1px広がる。
    uploadTiles(ox >> 3, oy >> 3, (ox + 13) >> 3, (oy + n + 1) >> 3);
}

// From each pixel row's long in the mirror to the next row's, for the glyph's first row at each
// place in its tile: the next long in the tile, or past its last row the first of the tile below.
#define ROW_STEP(p, y) (((p) + (y) + 1) & 7 ? 4 : TFB_WT * 32 - 28)
#define ROW_STEPS(p) { ROW_STEP(p, 0), ROW_STEP(p, 1), ROW_STEP(p, 2), ROW_STEP(p, 3), ROW_STEP(p, 4), \
    ROW_STEP(p, 5), ROW_STEP(p, 6), ROW_STEP(p, 7), ROW_STEP(p, 8), ROW_STEP(p, 9), ROW_STEP(p, 10), \
    ROW_STEP(p, 11), ROW_STEP(p, 12), ROW_STEP(p, 13) }
static const s16 glyphRowSteps[8][FONT12_INK_ROWS] = {
    ROW_STEPS(0), ROW_STEPS(1), ROW_STEPS(2), ROW_STEPS(3), ROW_STEPS(4), ROW_STEPS(5), ROW_STEPS(6), ROW_STEPS(7),
};

// The glyph's 15 rows into the mirror, a tile row (8 pixels, a long) at a time: the 14 rows of ink
// (bit 15 the left pixel, bold already widened), then the shadow of the last. line: the long of the
// first row in the tile of the left pixel; shift: the left pixel's place in that tile (ox & 7);
// shadows: 0xFFFF draws shadows, 0 none; inkColor: the ink's index in every nibble; steps: from
// glyphRowSteps. The ink goes over anything; the shadow (one pixel right, down and down-right of
// the ink, not on it) gives 14 where the area is still empty (0). glyph_a.s on the 68000; this is
// its reference for the host tests (tests/test_glyph_frag.py).
#ifdef __m68k__
void portGlyphRows(const u16 *ink, u32 *line, u16 shift, u16 shadows, u32 inkColor, const s16 *steps);
#else
static void portGlyphRows(const u16 *ink, u32 *line, u16 shift, u16 shadows, u32 inkColor, const s16 *steps)
{
    u16 above = 0;
    for (u16 y = 0; y <= FONT12_INK_ROWS; y++)
    {
        u16 row = y < FONT12_INK_ROWS ? ink[y] : 0;
        u16 shade = ((row >> 1) | above | (above >> 1)) & ~row & shadows;
        above = row;
        u32 rowBits = (u32)row << (16 - shift), shadeBits = (u32)shade << (16 - shift);
        for (u16 tile = 0; tile < 3; tile++)
        {
            u8 inkByte = rowBits >> 24, shadeByte = shadeBits >> 24;
            rowBits <<= 8;
            shadeBits <<= 8;
            if (!(inkByte | shadeByte)) continue;
            u32 inkMask = tfbSpreadPixels[inkByte], shadeMask = tfbSpreadPixels[shadeByte] & 0xEEEEEEEE;
            u32 pixels = BE32(line[tile * 8]);
            // The drawn nibbles: a bit for each, spread to its four.
            u32 used = pixels | (pixels >> 1);
            used = (used | (used >> 2)) & 0x11111111;
            pixels |= shadeMask & ~((used << 4) - used);
            line[tile * 8] = BE32((pixels & ~inkMask) | (inkColor & inkMask));
        }
        if (y < FONT12_INK_ROWS) line = (u32 *)((u8 *)line + steps[y]);
    }
}
#endif

// A glyph at (px, py): ink pixels take the ink (tfbInk), shadow pixels 14 where the area is still
// empty there and shadows are on.
//
// The ink rows are masks, so the glyph goes in a tile row (8 pixels, a long) at a time
// (portGlyphRows). Drawing pixel by pixel from a 4bpp fragment took about 25,000 cycles a glyph,
// a fifth of a frame, and a choice's options some 17 frames to come up. Glyphs the area clips go
// pixel by pixel.
static void blitGlyph(const u16 *ink, bool bold, s16 px, s16 py)
{
    s16 ox = px - TFB_RX * 8;
    s16 oy = py - TFB_RY * 8;
    if (ox < 0 || oy < 0 || ox + FONT12_FRAG_W > TFB_PX_W || oy + FONT12_FRAG_H > TFB_PX_H)
    {
        u32 frag[FONT12_FRAG_H * 2];
        u16 top, end = glyphFrag(ink, bold, frag, &top);
        const u8 *bytes = (const u8 *)frag;
        for (u16 gy = top; gy < end; gy++)
            for (u16 gx = 0; gx < FONT12_FRAG_W; gx++)
            {
                u8 pair = bytes[gy * FONT12_FRAG_ROW_BYTES + (gx >> 1)];
                u8 c = gx & 1 ? pair & 0x0F : pair >> 4;
                if (c) blendPix(ox + gx, oy + gy, c);
            }
    }
    else
    {
        u16 wide[FONT12_INK_ROWS];
        if (bold)
        {
            for (u16 y = 0; y < FONT12_INK_ROWS; y++) wide[y] = ink[y] | (ink[y] >> 1);
            ink = wide;
        }
        u32 inkColor = tfbInk;
        inkColor |= inkColor << 4;
        inkColor |= inkColor << 8;
        inkColor |= inkColor << 16;
        portGlyphRows(ink, (u32 *)tfbFb[(oy >> 3) * TFB_WT + (ox >> 3)] + (oy & 7), ox & 7,
                      tfbShadow ? 0xFFFF : 0, inkColor, glyphRowSteps[oy & 7]);
    }
    uploadTiles(ox >> 3, oy >> 3,
                (ox + FONT12_FRAG_W - 1) >> 3,
                (oy + FONT12_FRAG_H - 1) >> 3);
}

void TFB_putTiles(const u32 *tiles, u16 count, s16 col, s16 row)
{
    s16 tc = col - TFB_RX, tr = row - TFB_RY;
    if (tr < 0 || tr >= TFB_HT || tc < 0 || tc + count > TFB_WT) return;
    memcpy(tfbFb[tr * TFB_WT + tc], tiles, (u32)count * 32);
    uploadTiles(tc, tr, tc + count - 1, tr);
}

void TFB_putTiles2bpp(const u8 *tiles, u16 count, s16 col, s16 row, u8 ink)
{
    const u8 map[4] = {0, ink, TFB_SHADOW_PAL_IDX, ink};
    TFB_putTiles2bppMap(tiles, count, col, row, map);
}

void TFB_putTiles2bppMap(const u8 *tiles, u16 count, s16 col, s16 row, const u8 *map)
{
    s16 tc = col - TFB_RX, tr = row - TFB_RY;
    if (tr < 0 || tr >= TFB_HT) return;
    for (u16 i = 0; i < count; i++, tiles += 16)
    {
        if (tc + (s16)i < 0 || tc + (s16)i >= TFB_WT) continue;
        u8 *cell = tfbFb[tr * TFB_WT + tc + i];
        for (u16 y = 0; y < 8; y++)
        {
            u8 p0 = tiles[2 * y], p1 = tiles[2 * y + 1];
            for (u16 x = 0; x < 8; x += 2)
            {
                u8 a = ((p0 >> (7 - x)) & 1) | (((p1 >> (7 - x)) & 1) << 1);
                u8 b = ((p0 >> (6 - x)) & 1) | (((p1 >> (6 - x)) & 1) << 1);
                cell[y * 4 + (x >> 1)] = (map[a] << 4) | map[b];
            }
        }
    }
    uploadTiles(tc, tr, tc + count - 1, tr);
}

void TFB_blitGlyph(u8 lead, u8 trail, s16 px, s16 py, bool bold)
{
    const u16 *g = glyphPtr(lead, trail);
    if (!g)
        return;                              // 未収録は空白（呼び出し側が桁送り）
    blitGlyph(g, bold, px, py);
}

// 可変幅: グリフのインク幅（px）。font12_w[] は genfont_kamaitachi.py が出力（1 byte/index）。
u8 TFB_glyphWidth(u8 lead, u8 trail)
{
    s16 li = fontLeadIdx(lead);
    s16 ti = fontTrailIdx(trail);
    if (li < 0 || ti < 0)
        return 0;
    u32 idx = (u32)li * FONT12_STRIDE + (u16)ti;
    if (idx >= sizeof(font12_w))
        return 0;
#ifdef PORT_SOURCE_GLYPHS
    return font12_w[idx] & 0x3F;
#else
    return font12_w[idx];
#endif
}

void TFB_blitMono(const u16 *rows, u8 n, s16 px, s16 py, bool bold)
{
    blitRows(rows, n, px, py, bold);
}

u8 TFB_glyphLayoutClass(u8 lead, u8 trail)
{
#ifdef PORT_SOURCE_GLYPHS
    s16 li = fontLeadIdx(lead), ti = fontTrailIdx(trail);
    if (li >= 0 && ti >= 0) {
        u16 idx = (u16)li * FONT12_STRIDE + (u16)ti;
        return idx < sizeof(font12_w) ? font12_w[idx] >> 6 : 0;
    }
#endif
    return 2;
}

void TFB_beginBatch(void)
{
    tfbBatch = TRUE;
    batchC0 = batchR0 = 0x7FFF;
    batchC1 = batchR1 = -1;
}

void TFB_endBatch(void)
{
    tfbBatch = FALSE;
    if (batchC1 >= batchC0) uploadTiles(batchC0, batchR0, batchC1, batchR1);
}

void TFB_clearTiles(s16 col, s16 row, u16 w, u16 h)
{
    s16 tc = col - TFB_RX, tr = row - TFB_RY;
    for (s16 r = tr; r < tr + (s16)h; r++)
    {
        if (r < 0 || r >= TFB_HT) continue;
        s16 c0 = tc < 0 ? 0 : tc, c1 = tc + (s16)w > TFB_WT ? TFB_WT : tc + (s16)w;
        if (c1 > c0) memsetU32((u32 *)tfbFb[r * TFB_WT + c0], 0, (u32)(c1 - c0) * 8);
    }
    uploadTiles(tc, tr, tc + w - 1, tr + h - 1);
}

// Change one color to another in the screen rows py..py+h-1 across the area (a chosen option's ink).
// Eight pixels at a time: a nibble equal to `from` is found as a zero nibble of the XOR and gets
// from ^ to XORed in (a byte table took about seven frames for three lines of two options).
void TFB_recolorRows(s16 py, u16 h, u8 from, u8 to)
{
    s16 top = py - TFB_RY * 8, bottom = top + (s16)h;
    if (top < 0) top = 0;
    if (bottom > TFB_HT * 8) bottom = TFB_HT * 8;
    if (top >= bottom) return;
    const u32 ones = 0x11111111, match = ones * from;
    u8 change = from ^ to;
    for (s16 row = top; row < bottom; row++)
    {
        u32 *pixels = (u32 *)(tfbFb[(row >> 3) * TFB_WT] + (row & 7) * 4);
        for (u16 col = 0; col < TFB_WT; col++, pixels += 8)
        {
            u32 w = *pixels;
            if (!w) continue;
            u32 x = w ^ match;
            u32 equal = ~(x | x >> 1 | x >> 2 | x >> 3) & ones;
            if (!equal) continue;
            u32 flip = 0;
            if (change & 1) flip |= equal;
            if (change & 2) flip |= equal << 1;
            if (change & 4) flip |= equal << 2;
            if (change & 8) flip |= equal << 3;
            *pixels = w ^ flip;
        }
    }
    uploadTiles(0, top >> 3, TFB_WT - 1, (bottom - 1) >> 3);
}

void TFB_clearRect(s16 px, s16 py, u16 w, u16 h)
{
    s16 ox = px - TFB_RX * 8;
    s16 oy = py - TFB_RY * 8;
    for (u16 j = 0; j < h; j++)
        for (u16 i = 0; i < w; i++)
            setPix(ox + i, oy + j, 0);
    uploadTiles(ox >> 3, oy >> 3, (ox + w) >> 3, (oy + h) >> 3);
}

static void cursorCopyUnderlay(bool restore)
{
    s16 left = cursorX < 0 ? 0 : cursorX;
    s16 top = cursorY < 0 ? 0 : cursorY;
    s16 right = cursorX + 16 > TFB_PX_W ? TFB_PX_W : cursorX + 16;
    s16 bottom = cursorY + 16 > TFB_PX_H ? TFB_PX_H : cursorY + 16;
    if (left >= right || top >= bottom) return;

    u16 firstTile = left >> 3;
    u16 tileCount = ((right - 1) >> 3) - firstTile + 1;
    u8 mask[3][4] = {{0}};
    if (restore)
        for (u16 px = left - firstTile * 8; px < right - firstTile * 8; px++)
            mask[px >> 3][(px & 7) >> 1] |= (px & 1) ? 0x0F : 0xF0;

    for (u16 row = top; row < bottom; row++)
    {
        u16 firstCell = (row >> 3) * TFB_WT + firstTile;
        u16 rowOffset = (row & 7) * 4;
        for (u16 tile = 0; tile < tileCount; tile++)
        {
            u8 *pixels = tfbFb[firstCell + tile] + rowOffset;
            u8 *saved = cursorUnder[row - top][tile];
            if (restore)
            {
                for (u16 byte = 0; byte < 4; byte++)
                {
                    u8 covered = mask[tile][byte];
                    pixels[byte] = (pixels[byte] & ~covered) | (saved[byte] & covered);
                }
            }
            else
                for (u16 byte = 0; byte < 4; byte++) saved[byte] = pixels[byte];
        }
    }
}

// Preserve the text and shadows beneath the cursor. Keep pixels outside its
// rectangle intact even when they share a tile byte with the cursor.
void TFB_cursor(const u16 *icon, s16 px, s16 py, bool on)
{
    if (cursorSaved)
    {
        cursorCopyUnderlay(TRUE);
        uploadTiles(cursorX >> 3, cursorY >> 3, (cursorX + 15) >> 3, (cursorY + 15) >> 3);
        cursorSaved = FALSE;
    }
    if (!on) return;
    cursorX = px - TFB_RX * 8;
    cursorY = py - TFB_RY * 8;
    cursorCopyUnderlay(FALSE);
    cursorSaved = TRUE;
    if (icon) TFB_blitMono(icon, 12, px, py, FALSE);
}

// A glyph as a sprite of one tile column (8 pixels) and two rows, from its first column and row with
// ink: the choice cursor, which the source draws at x 7, left of the text area (TFB_RX). The tiles
// keep the glyph's colours (15 the ink, 14 the shadow). dx, dy: where the tiles start in its cell.
bool TFB_glyphSprite(u16 code, u32 tiles[16], s16 *dx, s16 *dy)
{
    const u16 *ink = glyphPtr(code >> 8, code & 255);
    if (!ink) return FALSE;
    u32 frag[FONT12_FRAG_H * 2] = {0};
    u16 drawn;
    glyphFrag(ink, FALSE, frag, &drawn);
    const u8 *g = (const u8 *)frag;
    s16 left = FONT12_FRAG_W, top = FONT12_FRAG_H;
    for (s16 y = 0; y < FONT12_FRAG_H; y++)
        for (s16 x = 0; x < FONT12_FRAG_W; x++)
        {
            u8 v = g[y * FONT12_FRAG_ROW_BYTES + (x >> 1)];
            if ((x & 1 ? v & 15 : v >> 4) != 0) { if (x < left) left = x; if (y < top) top = y; }
        }
    if (left == FONT12_FRAG_W) return FALSE;
    for (s16 r = 0; r < 16; r++)
    {
        u32 row = 0;
        for (s16 c = 0; c < 8; c++)
        {
            s16 x = left + c, y = top + r;
            if (x >= FONT12_FRAG_W || y >= FONT12_FRAG_H) continue;
            u8 v = g[y * FONT12_FRAG_ROW_BYTES + (x >> 1)];
            row |= (u32)(x & 1 ? v & 15 : v >> 4) << (28 - 4 * c);
        }
        tiles[r] = row;                       // a 1x2 sprite: tile 0 is rows 0-7, tile 1 rows 8-15
    }
    *dx = left; *dy = top;
    return TRUE;
}

// A cursor glyph as a sprite (the choice cursor at x 7, left of the text area) on the tiles after the
// snow's (2045-2046); on FALSE takes it away. TFB_spriteCursorBlink hides or shows it in place.
// The slot it goes in is the first one by default. Whoever else owns the sprite list moves it with
// TFB_spriteCursorSlot and reads where it is with TFB_spriteCursorBox: the snow's sprites are a
// list of their own that ends at its last one, and a cursor written over the first of them would
// cut the rest off the list (main.c links the cursor's slot on instead).
#define SPRITE_CURSOR_TILE 2045
static s16 spriteCursorX, spriteCursorY;
static u16 spriteCursorSlot;            // where the cursor's sprite is written
static bool spriteCursorUp;             // the choice is up: the cursor has a place on the screen
static bool spriteCursorShown;          // and the blink has it visible just now
void TFB_spriteCursorBlink(bool on)
{
    spriteCursorShown = on;
    VDP_setSpriteFull(spriteCursorSlot, spriteCursorX, on ? spriteCursorY : 240, SPRITE_SIZE(1, 2),
                      TILE_ATTR_FULL(PAL0, TRUE, FALSE, FALSE, SPRITE_CURSOR_TILE), 0);
    VDP_updateSprites(spriteCursorSlot + 1, DMA_QUEUE);
}
void TFB_spriteCursor(u16 code, s16 px, s16 py, bool on)
{
    static u16 loaded;
    static s16 dx, dy;
    if (on && loaded != code)
    {
        u32 tiles[16];
        if (!TFB_glyphSprite(code, tiles, &dx, &dy)) return;
        VDP_loadTileData(tiles, SPRITE_CURSOR_TILE, 2, DMA);
        loaded = code;
    }
    spriteCursorX = px + dx; spriteCursorY = py + dy;
    spriteCursorUp = on;
    TFB_spriteCursorBlink(on);
}

// Where the cursor's sprite is (its top left, 8x16), for whoever shares the sprite lines with it.
bool TFB_spriteCursorBox(s16 *px, s16 *py)
{
    if (!spriteCursorUp) return FALSE;
    *px = spriteCursorX; *py = spriteCursorY;
    return TRUE;
}

// Move the cursor's sprite to another slot, leaving the one it had empty. TRUE when it moved.
bool TFB_spriteCursorSlot(u16 slot)
{
    if (slot == spriteCursorSlot) return FALSE;
    u16 last = spriteCursorSlot > slot ? spriteCursorSlot : slot;
    VDP_setSpriteFull(spriteCursorSlot, 0, 240, SPRITE_SIZE(1, 1), 0, 0);
    spriteCursorSlot = slot;
    if (spriteCursorUp)
        VDP_setSpriteFull(slot, spriteCursorX, spriteCursorShown ? spriteCursorY : 240,
                          SPRITE_SIZE(1, 2), TILE_ATTR_FULL(PAL0, TRUE, FALSE, FALSE, SPRITE_CURSOR_TILE), 0);
    VDP_updateSprites(last + 1, DMA_QUEUE);
    return TRUE;
}

// ROM glyphs include their original shape and shadow; preserve the same underlay.
void TFB_cursorGlyph(u16 code, s16 px, s16 py, bool on)
{
    TFB_cursor(0, px, py, on);
    if (on) TFB_blitGlyph(code >> 8, code & 255, px, py, FALSE);
}
