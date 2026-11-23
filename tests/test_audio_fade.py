"""Exercise the actual runtime fade with virtual VBlank time, including 512+."""
import subprocess
import tempfile
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]

class AudioFade(unittest.TestCase):
    def test_long_fades_are_monotonic_and_finish_on_time(self):
        source=(ROOT/'targets/md/engine/src/main.c').read_text()
        begin=source.index('// Source scalar is')
        tick=source.index('static void portBgmFadeTick(void)',begin)
        end=source.index('\n}\n',tick)+3
        code=source[begin:end]
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'test.c').write_text('''#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
typedef uint16_t u16; typedef uint32_t u32;
#define GET_VCOUNTER 16
#define PORT_SFX_COUNT 1
static bool Z80_isBusTaken(void) { return false; }
static u32 vtimer; static unsigned volume,stops,restarts;
void XGM2_setFMVolume(u16 n) { assert(n<=100); volume=n; }
void XGM2_setPSGVolume(u16 n) { assert(n==volume); }
void XGM2_stop(void) { stops++; }
static void portRestartLayer(void) { assert(stops==restarts+1); restarts++; }
'''+code+'''
int main(void) {
 const u16 lengths[]={24,158,240,511,512,1024,65535};
 for(unsigned n=0;n<7;n++) {
  unsigned len=lengths[n]; portBgmSetLevel(128); unsigned stopped=stops;
  vtimer=0xfffffff0; portBgmFade(len,false);
  for(unsigned i=1;i<=len;i++) {
   unsigned previous=volume;vtimer++;portBgmFadeTick();
   assert(volume<=previous);assert(port_bgm_fade_elapsed==i);
   assert(port_bgm_fade_active==(i<len));
   assert(stops==stopped+(i==len));
  }
  assert(volume==0);
  portBgmFade(len,true);
  for(unsigned i=1;i<=len;i++) {
   unsigned previous=volume;vtimer++;portBgmFadeTick();assert(volume>=previous);
  }
  assert(volume==100 && !port_bgm_fade_active && stops==stopped+1);
 }
 portBgmSetLevel(128); portBgmRamp(192,56,false);
 for(unsigned i=0;i<108;i++){vtimer++;portBgmFadeTick();}
 assert(portBgmLevel==56 && !port_bgm_fade_active);
 unsigned stopped=stops; portBgmFade(38,false);
 assert(port_bgm_fade_frames==17);
 for(unsigned i=0;i<17;i++){vtimer++;portBgmFadeTick();}
 assert(portBgmLevel==0 && stops==stopped+1);
 portBgmFade(192,true);
 for(unsigned i=0;i<96;i++){vtimer++;portBgmFadeTick();}
 assert(portBgmLevel==64);
 portBgmFade(192,false);assert(port_bgm_fade_frames==96);
 assert(restarts==stops);
 return 0;
}
''')
            subprocess.run(['cc','-std=c99','-O2',str(p/'test.c'),'-o',str(p/'test')],check=True)
            subprocess.run([str(p/'test')],check=True)
