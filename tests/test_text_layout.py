"""Run the actual C layout engine with a recording glyph backend."""
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class TextLayout(unittest.TestCase):
    def test_source_coordinates_continuations_and_right_edge(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p/'genesis.h').write_text('''#include <stdint.h>
#include <stdbool.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32;
typedef int16_t s16; typedef int32_t s32; typedef int VDPPlane;
#define TRUE true
#define FALSE false
#define BUTTON_A 1
#define BUTTON_B 2
static volatile u32 vtimer;
''')
            (p/'test.c').write_text('''#include <assert.h>
#include <string.h>
#include "novel.c"
static int count, clears, frame; static int xs[100], ys[100], drawnAt[100];
static int cx,cy; static u16 cursorCode; static u8 ink=15, inks[100];
void TFB_cursor(const u16 *r,s16 x,s16 y,bool on) { if(on) {cx=x;cy=y;} }
void TFB_cursorGlyph(u16 code,s16 x,s16 y,bool on) { if(on) {cx=x;cy=y;cursorCode=code;} }
void TFB_spriteCursor(u16 code,s16 x,s16 y,bool on) { if(on) {cx=x;cy=y;cursorCode=code;} }
void TFB_spriteCursorBlink(bool on) {}
void TFB_init(VDPPlane p,u16 pal,u16 base) {}
void TFB_clear(void) { clears++; }
bool TFB_isClearing(void) { return false; }
void TFB_clearRect(s16 x,s16 y,u16 w,u16 h) {}
void TFB_recolorRows(s16 y,u16 h,u8 from,u8 to) {}
void TFB_blitMono(const u16 *r,u8 n,s16 x,s16 y,bool b) {}
u8 TFB_glyphWidth(u8 l,u8 t) { static const u8 widths[]={11,11,11,10,9,12,11,9,9,10,12,9,9,10,8,9,10,9,8,9};
  return t>=0x50 && t<0x64 ? widths[t-0x50] : t == 0x40 ? 8 : 11; }
u8 TFB_glyphLayoutClass(u8 l,u8 t) { return t == 0x42 ? 1 : t == 0x43 ? 0 : 2; }
void TFB_setInk(u8 i) { ink=i; }
void TFB_blitGlyph(u8 l,u8 t,s16 x,s16 y,bool b) { xs[count]=x; ys[count]=y; inks[count]=ink; drawnAt[count++]=frame; }
static void nextFrame(bool typing) { frame++; }
static void drain(void) { while (revealOne()!=RV_END) {} }
int main(void) {
  NVL_showSourceSegment("\\x81\\x41",true); drain();
  NVL_showSourceSegment("\\x81\\x41",false); drain();
  assert(xs[0]==13 && ys[0]==13 && xs[1]==26 && ys[1]==13);
  NVL_showSourceSegment("\\x0b\\x81\\x41",false); drain();
  assert(xs[2]==39 && ys[2]==13);
  NVL_showSourceSegment("\\x01\\x81\\x41",false); drain();
  assert(xs[3]==13 && ys[3]==36);
  NVL_showSourceSegment("\\x81\\x40\\x81\\x41",true); drain();
  assert(xs[4]==13 && xs[5]==23); // source indentation survives
  count=0;
  NVL_showSourceSegment("",true);
  for(int i=0;i<19;i++) sourceGlyph(0x8141);
  assert(xs[16]==221 && ys[16]==13);
  assert(xs[17]==13 && ys[17]==36);
  assert(xs[18]==26 && ys[18]==36);
  count=0; NVL_showSourceSegment("",true);
  // Widths/positions observed at SFC $00:A381; no source text in fixture.
  for(int i=0;i<20;i++) sourceGlyph(0x8150+i);
  assert(xs[17]==217 && xs[18]==228 && ys[18]==13);
  assert(xs[19]==13 && ys[19]==36);
  count=0; NVL_showSourceSegment("",true);
  for(int i=0;i<17;i++) sourceGlyph(0x8141);
  sourceGlyph(0x8142); // opening punctuation held for the next character
  assert(count==17);
  sourceGlyph(0x8141);
  assert(xs[17]==13 && ys[17]==36 && xs[18]==26 && ys[18]==36);
  // The source wraps once pen + width reaches 0xF4 ($00:A15D).
  count=0; NVL_showSourceSegment("",true);
  for(int i=0;i<17;i++) sourceGlyph(0x8141);
  sourceGlyph(0x8154); // width 9: 234 + 9 stays on the row
  sourceGlyph(0x8150); // width 11 at 245: wraps
  assert(xs[17]==234 && ys[17]==13 && xs[18]==13 && ys[18]==36);
  count=0; NVL_showSourceSegment("",true);
  for(int i=0;i<17;i++) sourceGlyph(0x8141);
  sourceGlyph(0x8153); // width 10: 234 + 10 = 0xF4 wraps
  assert(xs[17]==13 && ys[17]==36);
  // The wait before a page clear shows the page cursor after the text.
  NVL_showSourceSegment("\x81\x41\x10",true);
  while(nvlState==ST_TYPING) NVL_update();
  assert(nvlState==ST_WAIT && cx==26 && cy==14 && cursorCode==0x85FC);
  NVL_onInput(BUTTON_A); assert(nvlState==ST_DONE);
  // A line wait before a choice: next row, cursor at the choice label x.
  NVL_showSourceSegment("\x81\x41\x11",true);
  while(nvlState==ST_TYPING) NVL_update();
  assert(nvlState==ST_MIDWAIT && cx==16 && cy==37 && cursorCode==0x85FB);
  NVL_onInput(BUTTON_A); while(nvlState==ST_TYPING) NVL_update();
  assert(nvlState==ST_DONE);
  count=0; frame=0;
  { const char *one[]={"\x81\x41"}; NVL_showFixedChoice(one,"\x81\x41\x11",1,0,false,nextFrame); }
  assert(xs[0]==16 && ys[0]==36); // the options start on the wait's row
  // Past 0xF4 it starts the next row ($00:AC02), but stays on the bottom row.
  NVL_showSourceSegment("",true);
  for(int i=0;i<17;i++) sourceGlyph(0x8141);
  sourceGlyph(0x8143); enterPageWait();
  assert(cx==13 && cy==37 && cursorCode==0x85FC);
  NVL_showSourceSegment("",true);
  for(int i=0;i<8;i++) newLine(false);
  for(int i=0;i<17;i++) sourceGlyph(0x8141);
  sourceGlyph(0x8143); enterPageWait();
  assert(cx==13 && cy==198 && cursorCode==0x85FC);
  NVL_showSourceSegment("",true);
  for(int i=0;i<8;i++) newLine(false);
  sourceGlyph(0x8141);
  assert(ys[count-1]==197 && port_text_clipped==0);
  assert(TFB_RX*8<=NVL_X0 && TFB_RY*8<=NVL_Y0);
  assert(TFB_RY*8+TFB_HT*8>=197+16);
  assert(16+896+TFB_MAIN_TILES<=1536);
  assert(TFB_EXT_TILE_BASE+TFB_EXT_TILES<=1792);
  assert(TFB_TAIL_TILE_BASE+TFB_TAIL_TILES<=2048);
  nvlLineY=220;
  putGlyph(0x81,0x41);
  assert(port_text_clipped==1); // audit must detect discarded text
  nvlCurX=13; nvlCurY=82; showCursor(true);
  assert(cx==13 && cy==83); // measured SFC first input wait
  nvlCurX=13; nvlCurY=220; showCursor(true);
  assert(cx==26 && cy==198 && cursorCode==0x85FC); // bottom wait follows last glyph
  showCursor(false); showCursor(true);
  assert(cx==26 && cy==198 && cursorCode==0x85FC); // blink preserves placement
  nvlCurX=246; nvlCurY=197; showCursor(true);
  assert(cx+13<=256 && cy+13<=224);
  NVL_showSourceSegment("\\x81\\x42",true); NVL_update();
  assert(nvlPause==0); // source punctuation supplies its own input/timed waits
  // A sound extends exactly one real wait, even across text segments.
  NVL_setAuto(true); NVL_doubleNextCursorWait();
  enterMidWait(); assert(nvlWaitFrames==90);
  for(int i=0;i<89;i++) NVL_update();
  assert(nvlState==ST_MIDWAIT); NVL_update(); assert(nvlState==ST_TYPING);
  enterPara(); assert(nvlWaitFrames==45);
  NVL_doubleNextCursorWait(); enterWait(); assert(nvlWaitFrames==180);
  NVL_setAdvanceBlocked(true);
  for(int i=0;i<200;i++) NVL_update();
  assert(nvlState==ST_WAIT && nvlAutoTimer==0);
  NVL_setAdvanceBlocked(false); NVL_onInput(BUTTON_A); assert(nvlState==ST_DONE);
  assert(NVL_takeCursorWaitFrames(135)==135);
  NVL_doubleNextCursorWait(); assert(NVL_takeCursorWaitFrames(135)==270);
  assert(NVL_takeCursorWaitFrames(135)==135);
  const char *options[]={"\\x81\\x41", "\\x81\\x41\\x81\\x41"};
  count=0; clears=0; frame=0;
  NVL_showFixedChoice(options,"",2,1,false,nextFrame);
  // All options appear in white, then the selected one is drawn again in its
  // reserved color and the source cursor appears left of its label.
  assert(count==5 && xs[0]==16 && xs[1]==16 && xs[2]==32 && ys[1]==36);
  assert(inks[2]==15 && xs[3]==16 && ys[3]==36 && xs[4]==32 && ys[4]==36 && inks[3]==13 && inks[4]==13 && ink==15);
  assert(cx==7 && cy==36 && cursorCode==0x85FB && NVL_isPageDone());
  assert(clears==0 && drawnAt[0]==0 && drawnAt[1]==31 && drawnAt[2]==32 && drawnAt[3]==35 && frame==35);

  count=0; clears=0; frame=0;
  const char *intro="\\x81\\x41\\x01";
  NVL_setNextTextY(64);
  NVL_showSourceSegment(intro,true); drain();
  NVL_showFixedChoice(options,intro,2,0,false,nextFrame);
  assert(clears==1 && count==5);
  assert(xs[0]==13 && ys[0]==64 && xs[1]==16 && ys[1]==87 && ys[2]==110);
  assert(ys[4]==87 && inks[4]==13 && cy==87);

  count=0; clears=0; frame=0;
  NVL_showFixedChoice(options,intro,2,0,true,nextFrame);
  assert(clears==0 && count==5 && ys[0]==13 && ys[1]==36 && cy==36);

  // Name tokens expand to the stored names and then continue the page.
  NVL_setName(0,"\\x81\\x50\\x81\\x51");
  NVL_setName(1,"\\x81\\x52\\x81\\x53\\x81\\x54\\x81\\x55\\x81\\x56\\x81\\x57\\x81\\x58");
  assert(strlen(NVL_name(1))==12); // at most six glyphs are kept
  count=0;
  NVL_showSourceSegment("\\x81\\x41\\x0e\\x81\\x41\\x0f",true); drain();
  assert(count==10 && xs[0]==13 && xs[1]==26 && xs[2]==39 && xs[3]==52 && xs[4]==65 && ys[9]==ys[0]);
  // The source's $15EF delay sets the glyph cadence until changed or the page is cleared.
  int at[4];
  count=0;
  NVL_showSourceSegment("\\x12\\x03\\x81\\x41\\x81\\x41",true);
  for(int f=1;f<=12 && count<2;f++){ int before=count; NVL_update(); if(count>before) at[before]=f; }
  assert(at[0]==1 && at[1]==4);
  count=0;
  NVL_showSourceSegment("\\x81\\x41\\x12\\x01\\x81\\x41\\x81\\x41",false);
  for(int f=1;f<=12 && count<3;f++){ int before=count; NVL_update(); if(count>before) at[before]=f; }
  assert(at[0]==3 && at[1]==6 && at[2]==7);
  count=0;
  NVL_showSourceSegment("\\x12\\x03\\x81\\x41",false); drain();
  count=0;
  NVL_showSourceSegment("\\x81\\x41\\x81\\x41",true);
  for(int f=1;f<=3 && count<2;f++){ int before=count; NVL_update(); if(count>before) at[before]=f; }
  assert(at[0]==1 && at[1]==2);
  // A wait that ends by input records the frame; the fades are timed from it.
  NVL_setAuto(false); vtimer=1234; enterWait(); NVL_onInput(BUTTON_A);
  assert(NVL_inputAt()==1234);
  vtimer=1300; enterPara(); NVL_onInput(BUTTON_A); assert(NVL_inputAt()==1300);
  return 0;
}
''')
            subprocess.run(['cc','-std=c99','-O2','-DPORT_SOURCE_GLYPHS','-I',str(p),'-I',str(ROOT/'targets/md/engine/src'), str(p/'test.c'),'-o',str(p/'test')],check=True)
            subprocess.run([str(p/'test')],check=True)
