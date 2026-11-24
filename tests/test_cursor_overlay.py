import subprocess
import tempfile
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]

class CursorOverlay(unittest.TestCase):
    def test_blink_restores_last_line_pixels(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/'genesis.h').write_text('''#pragma once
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
''')
            (p/'resources.h').write_text('const u8 font12_4bpp[512]={0},font12_w[11280]={0},font12_idx[22560]={0};\n')
            (p/'test.c').write_text('''#include <assert.h>
#include <string.h>
#include "textfb.c"
int main(void) {
 static u8 original[sizeof(tfbFb)];
 static const u16 icon[12]={0,0x100,0x180,0x1c0,0x1e0,0x1f0,0x1f0,0x1e0,0x1c0,0x180,0x100,0};
 TFB_clearNow();
 for(unsigned i=0;i<sizeof(tfbFb);i++) ((u8*)tfbFb)[i]=(i*71+3)&255;
 uploadTiles(0,0,TFB_WT-1,TFB_HT-1);   // the whole mirror now holds drawn pixels
 memcpy(original,tfbFb,sizeof(tfbFb));
 TFB_cursor(icon,13,211,TRUE);
 assert(memcmp(original,tfbFb,sizeof(tfbFb))!=0);
 TFB_cursor(icon,13,211,FALSE);
 assert(memcmp(original,tfbFb,sizeof(tfbFb))==0);
 TFB_cursor(icon,238,197,TRUE); TFB_cursor(icon,13,211,TRUE); TFB_cursor(icon,13,211,FALSE);
 assert(memcmp(original,tfbFb,sizeof(tfbFb))==0);
 TFB_cursor(icon,17,16,TRUE);
 setPix(cursorX-1,cursorY,7);
 TFB_cursor(icon,17,16,FALSE);
 u16 adjacent=(cursorY>>3)*TFB_WT+((cursorX-1)>>3);
 u16 offset=(cursorY&7)*4+(((cursorX-1)&7)>>1);
 assert(tfbFb[adjacent][offset] == ((original[adjacent*32+offset]&15)|0x70));
 tfbFb[adjacent][offset]=original[adjacent*32+offset];
 assert(memcmp(original,tfbFb,sizeof(tfbFb))==0);
 TFB_cursor(icon,13,211,TRUE); TFB_clear(); TFB_cursor(icon,13,211,FALSE);
 for(unsigned i=0;i<sizeof(tfbFb);i++) assert(((u8*)tfbFb)[i]==0);
 // A page clear empties the mirror at once and sends only drawn columns, a few per frame.
 TFB_clearNow(); assert(!TFB_isClearing());
 uploadTiles(2,1,4,1); TFB_clear(); assert(TFB_isClearing());
 loadedTiles=0; TFB_service(); assert(loadedTiles==3 && !TFB_isClearing());
 loadedTiles=0; TFB_service(); assert(loadedTiles==0);
 // Drawing on a row that still waits for its clear sends the whole waiting range.
 uploadTiles(2,1,4,1); TFB_clear(); loadedTiles=0; uploadTiles(10,1,10,1);
 assert(loadedTiles==9); loadedTiles=0; TFB_service(); assert(loadedTiles==0);
 // A full screen is spread over frames within the per-frame budget.
 uploadTiles(0,0,TFB_WT-1,TFB_HT-1); TFB_clear(); int frames=0;
 while(TFB_isClearing()) { loadedTiles=0; TFB_service(); assert(loadedTiles<=TFB_CLEAR_TILES_PER_FRAME); frames++; }
 assert(frames>1 && frames<=(TFB_TILES+TFB_CLEAR_TILES_PER_FRAME-1)/TFB_WT);
 // The cleared page vanishes in the first frame: what that frame cannot zero
 // points at tile 0 until the frame that zeroes it, a run of rows per transfer.
 TFB_init(0,0,0x100);
 for(unsigned i=0;i<sizeof(tfbFb);i++) ((u8*)tfbFb)[i]=(i*71+3)|1;
 uploadTiles(0,0,TFB_WT-1,TFB_HT-1); TFB_clear();
 int hidden=0;
 for(frames=0; TFB_isClearing(); frames++) {
  mapCalls=0; TFB_service(); assert(mapCalls<=2);
  for(u16 row=0;row<32;row++) for(u16 col=0;col<32;col++)
   if(row<TFB_RY || row>=TFB_RY+TFB_HT || col<TFB_RX || col>=TFB_RX+TFB_WT) assert(nameTable[row*32+col]==0);
  for(u16 cell=0;cell<TFB_TILES;cell++) {
   u16 entry=nameTable[(TFB_RY+cell/TFB_WT)*32+TFB_RX+cell%TFB_WT];
   assert(entry==0 || (entry==(0x8000|tileIndexForCell(cell)) && zeroTile[entry&0x7FF]));
   if(frames==0 && entry==0) hidden++;
  }
 }
 assert(hidden>0 && hidden<TFB_TILES && frames>1);
 // Drawing on a hidden row, or setting the area up again, gives the row its own tiles back.
 uploadTiles(0,0,TFB_WT-1,TFB_HT-1); TFB_clear(); TFB_service();
 assert(nameTable[(TFB_RY+TFB_HT-1)*32+TFB_RX]==0);
 uploadTiles(5,TFB_HT-1,5,TFB_HT-1);
 assert(nameTable[(TFB_RY+TFB_HT-1)*32+TFB_RX]==(0x8000|tileIndexForCell((TFB_HT-1)*TFB_WT)));
 assert(nameTable[(TFB_RY+TFB_HT-2)*32+TFB_RX]==0);
 TFB_init(0,0,0x100);
 for(u16 cell=0;cell<TFB_TILES;cell++)
  assert(nameTable[(TFB_RY+cell/TFB_WT)*32+TFB_RX+cell%TFB_WT]==(0x8000|tileIndexForCell(cell)));
 // Quiet: with nothing shown the whole area points at tile 0 (low priority) for shadow mode;
 // drawing gives a row back, and leaving quiet restores the rest.
 TFB_init(0,0,0x100);
 assert(TFB_quiet(TRUE));
 for(u16 cell=0;cell<TFB_TILES;cell++) assert(nameTable[(TFB_RY+cell/TFB_WT)*32+TFB_RX+cell%TFB_WT]==0);
 uploadTiles(3,4,3,4);
 assert(nameTable[(TFB_RY+4)*32+TFB_RX]==(0x8000|tileIndexForCell(4*TFB_WT)));
 assert(nameTable[(TFB_RY+5)*32+TFB_RX]==0 && !TFB_quiet(TRUE));
 TFB_quiet(FALSE);
 for(u16 cell=0;cell<TFB_TILES;cell++)
  assert(nameTable[(TFB_RY+cell/TFB_WT)*32+TFB_RX+cell%TFB_WT]==(0x8000|tileIndexForCell(cell)));
 TFB_init(0,0,0x100);
 // Handing the plane over stops every later transfer of the clear.
 uploadTiles(0,0,TFB_WT-1,TFB_HT-1); TFB_clear(); TFB_service(); TFB_release();
 assert(!TFB_isClearing()); mapCalls=loadedTiles=0; TFB_service(); assert(mapCalls==0 && loadedTiles==0);
 return 0;
}
''')
            subprocess.run(['cc','-std=c99','-O2','-DPORT_SOURCE_GLYPHS','-I',str(p),'-I',str(ROOT/'targets/md/engine/src'),str(p/'test.c'),'-o',str(p/'test')],check=True)
            subprocess.run([str(p/'test')],check=True)
