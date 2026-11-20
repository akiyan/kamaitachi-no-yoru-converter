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
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef int16_t s16; typedef int32_t s32; typedef int VDPPlane;
#define TRUE true
#define FALSE false
#define DMA_QUEUE 0
#define TILE_ATTR_FULL(a,b,c,d,e) 0
static int loadedTiles, loadCalls;
void VDP_fillTileData() {} void VDP_fillTileMapRectInc() {}
void VDP_loadTileData(const u32 *d, u16 index, u16 n, int mode) { loadedTiles += n; loadCalls++; }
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
 return 0;
}
''')
            subprocess.run(['cc','-std=c99','-O2','-DPORT_SOURCE_GLYPHS','-I',str(p),'-I',str(ROOT/'targets/md/engine/src'),str(p/'test.c'),'-o',str(p/'test')],check=True)
            subprocess.run([str(p/'test')],check=True)
