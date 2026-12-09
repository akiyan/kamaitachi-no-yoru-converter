"""The runtime's glyphs from their ink rows: textfb.c glyphFrag against port_font.render, and
blitGlyph (a tile row at a time) against drawing that fragment pixel by pixel.

The ROM keeps each glyph's ink alone (14 rows of 16 bits); the runtime makes the shadow and, for
bold, the wider ink. Synthetic glyphs only."""
import random
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
from port_font import render  # noqa: E402

GENESIS = r'''#pragma once
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef int16_t s16; typedef int32_t s32; typedef int VDPPlane;
#define TRUE true
#define FALSE false
#define DMA_QUEUE 0
#define DMA_VRAM 0
#define TILE_ATTR_FULL(a,b,c,d,e) (0x8000 | (e))
#define DMA 1
#define PAL0 0
#define SPRITE_SIZE(w,h) (((w) - 1) << 2 | ((h) - 1))
void VDP_setSpriteFull(u16 i, s16 x, s16 y, u8 s, u16 a, u8 l) {}
void VDP_updateSprites(u16 n, int mode) {}
static int loadedTiles, loadCalls, mapCalls;
static u16 nameTable[32 * 32];          /* one 32x32 plane; queued writes land at once */
static bool zeroTile[2048];             /* what each VRAM pattern last received */
void VDP_fillTileData() {}
void VDP_fillTileMapRectInc(VDPPlane plane, u16 base, u16 x, u16 y, u16 w, u16 h) {
 for (u16 j = 0; j < h; j++) for (u16 i = 0; i < w; i++) nameTable[(y + j) * 32 + x + i] = base + j * w + i; }
u16 VDP_getPlaneAddress(VDPPlane plane, u16 x, u16 y) { return (y * 32 + x) * 2; }
bool DMA_queueDma(u8 location, void *from, u16 to, u16 len, u16 step) { memcpy(&nameTable[to / 2], from, len * 2); mapCalls++; return true; }
void VDP_loadTileData(const u32 *d, u16 index, u16 n, int mode) {
 loadedTiles += n; loadCalls++;
 for (u16 t = 0; t < n; t++) { zeroTile[index + t] = true; for (int k = 0; k < 8; k++) if (d[t * 8 + k]) zeroTile[index + t] = false; } }
void memsetU32(u32 *to, u32 value, u32 len) { while (len--) *to++ = value; }
'''


def bold_fragment(fragment):
    """The bold the runtime drew before: the 4bpp fragment over itself one pixel to the right."""
    out = bytearray()
    for y in range(16):
        previous = 0
        for pair in fragment[y * 8:y * 8 + 8]:
            out.append(pair | (previous << 4) | (pair >> 4))
            previous = pair & 15
    return bytes(out)


def glyphs():
    rng = random.Random(7)
    yield [0] * 16                                   # the space
    yield [0, 0] + [0xFFFC] * 14                     # every pixel the box allows
    yield [0, 0, 0x8000] + [0] * 12 + [0x0004]       # corners, and empty rows between
    yield [0, 0] + [0] * 6 + [0x3C00, 0, 0x3C00] + [0] * 5   # two strokes with a gap (like 二)
    for _ in range(300):
        density = rng.choice((0.1, 0.3, 0.6))
        rows = [0, 0]
        for _ in range(14):
            rows.append(sum(1 << (15 - x) for x in range(14) if rng.random() < density))
        yield rows


class GlyphFrag(unittest.TestCase):
    def test_glyphs_match_the_4bpp_fragment(self):
        cases = list(glyphs())
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / 'genesis.h').write_text(GENESIS)
            (p / 'resources.h').write_text('const u8 font12_1bpp[512]={0},font12_w[11280]={0},font12_idx[22560]={0};\n')
            ink = ','.join('{' + ','.join(str(r) for r in rows[2:]) + '}' for rows in cases)
            (p / 'test.c').write_text('''#include <stdio.h>
#include <string.h>
#include "textfb.c"
static const u16 ink[][14] = {%s};
int main(void) {
 static u8 a[sizeof(tfbFb)];
 for (unsigned g = 0; g < sizeof(ink) / sizeof(ink[0]); g++)
  for (int bold = 0; bold < 2; bold++) {
   u32 frag[32] = {0}; u16 top, end = glyphFrag(ink[g], bold, frag, &top);
   for (int i = 0; i < 128; i++) printf("%%02x", ((u8 *)frag)[i]);
   printf(" %%u %%u\\n", top, end);
   // The blit by tile rows against the fragment pixel by pixel (blendPix), on a page with other
   // text under it (shadows go only where it is empty), at every x within a tile and across a tile
   // row, with and without shadows, in another ink.
   for (int shadow = 0; shadow < 2; shadow++) {
    TFB_setShadow(shadow);
    TFB_setInk(shadow ? TFB_GLYPH_PAL_IDX : 9);
    s16 px = TFB_RX * 8 + 8 * (g %% 9) + g %% 8, py = TFB_RY * 8 + 3 + 8 * (g %% 4) + g %% 5;
    for (unsigned i = 0; i < sizeof(tfbFb); i++) ((u8 *)tfbFb)[i] = (i * 37 + g) %% 7 ? 0 : 0xF1 + (i & 0x0E);
    for (u16 y = top; y < end; y++)
     for (u16 x = 0; x < 16; x++) {
      u8 c = ((u8 *)frag)[y * 8 + x / 2]; c = x & 1 ? c & 15 : c >> 4;
      if (c) blendPix(px - TFB_RX * 8 + x, py - TFB_RY * 8 + y, c);
     }
    memcpy(a, tfbFb, sizeof a);
    for (unsigned i = 0; i < sizeof(tfbFb); i++) ((u8 *)tfbFb)[i] = (i * 37 + g) %% 7 ? 0 : 0xF1 + (i & 0x0E);
    blitGlyph(ink[g], bold, px, py);
    if (memcmp(a, tfbFb, sizeof a)) { printf("blit %%u %%d %%d\\n", g, bold, shadow); return 1; }
   }
  }
 return 0;
}
''' % ink)
            subprocess.run(['cc', '-std=gnu11', '-O2', '-DPORT_SOURCE_GLYPHS', '-I', str(p), '-I', str(ROOT / 'targets/md/engine/src'),
                            str(p / 'test.c'), '-o', str(p / 'test')], check=True)
            lines = subprocess.run([str(p / 'test')], check=True, capture_output=True, text=True).stdout.split('\n')
        for i, rows in enumerate(cases):
            plain = render(rows, False)
            self.assertEqual(bold_fragment(plain), render(rows, True))
            for bold, expected in enumerate((plain, render(rows, True))):
                fragment, top, end = lines[2 * i + bold].split()
                self.assertEqual(bytes.fromhex(fragment), expected, (i, bold))
                drawn = [y for y in range(16) if any(expected[y * 8:y * 8 + 8])]
                self.assertEqual((int(top), int(end)), (drawn[0], drawn[-1] + 1) if drawn else (16, 0), (i, bold))


if __name__ == '__main__':
    unittest.main()
