"""Exercise the actual runtime barrier with a virtual VBlank/PCM clock."""
import subprocess
import tempfile
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]

def effects_code():
    """The sound effects' part of main.c, to compile against a harness (tests/test_pcm_windows.py too)."""
    source=(ROOT/'targets/md/engine/src/main.c').read_text()
    begin=source.index('volatile u16 port_sfx_started')
    # The effects' code ends at the #endif of their own block, after any nested ones.
    code,depth=[],0
    for line in source[begin:].splitlines(True):
        if line.startswith('#endif'):
            if not depth:break
            depth-=1
        elif line.startswith('#if'):
            depth+=1
        code.append(line)
    return ''.join(code)


def build_and_run(harness, code, main):
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);(p/'test.c').write_text(harness+code+main)
        subprocess.run(['cc','-std=c99','-O2',str(p/'test.c'),'-o',str(p/'test')],check=True)
        subprocess.run([str(p/'test')],check=True)


HARNESS=r'''
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <stddef.h>
typedef uint8_t u8; typedef volatile u8 vu8; typedef uint16_t u16;
typedef uint32_t u32; typedef unsigned SoundPCMChannel;
#define TRUE true
#define FALSE false
#define PORT_SFX_COUNT 9
#define PORT_JINGLE_CASES case 6: *frames = 125; return 203;
#define SOUND_PCM_CH1 0
#define SOUND_PCM_CH2 1
#define SOUND_PCM_CH3 2
#define XGM2_PCM_START_ALIGN 64
static u8 zram[8192];
#define Z80_RAM ((uintptr_t)zram)
#define Z80_DRV_COMMAND (Z80_RAM+0x100)
#define Z80_DRV_STATUS (Z80_RAM+0x102)
#define GET_VCOUNTER 230
static bool isPal;
#define IS_PAL_SYSTEM isPal
static const u16 markers[]={143,195,248,300,353,405,458,510};
static const u16 points[]={160,320};
static const u16 firstSwitchPoint[]={320};
static const unsigned long releasePhases[]={0,220};
static const unsigned long sparseReleasePhases[]={2048,4608};
static const u16 sparseMarkers[]={13,35};
static const u8 pcm[3072];
#define PORT_PCM_NO_PAGE 0xFFFF
typedef struct { unsigned long start,offset,size; } PortSfxSegment;
static const PortSfxSegment sparseSegments[]={ {256,0,512}, {3072,512,512}, {5120,1024,512} };
typedef struct { const u8 *data; unsigned long size,loop_offset; u16 half,loop,ambience,transition,marker_min_frames,marker_count,switch_delay,switch_period,switch_count,switch_first; const u16 *markers,*switch_points; u16 release_parent,release_count,release_bytes; const unsigned long *release_phases; unsigned long timeline_size; u16 segment_count; const PortSfxSegment *segments; u16 page, vq; } PortSfx;
// .page is ignored unless the windows are defined (tests/test_pcm_windows.py defines them): pages 5
// and 6 are the ambiences' window, 7 and 8 the one-shots', PORT_PCM_NO_PAGE the fixed area.
static const PortSfx PORT_SFX[]={
  {.data=pcm,.size=256,.marker_count=8,.markers=markers,.page=7},
  {.data=pcm,.size=256,.half=1,.loop=1,.ambience=1,.page=5},
  {.data=pcm,.size=256,.half=1,.ambience=1,.transition=1,.page=5},
  {.data=pcm,.size=3072,.loop_offset=512,.half=1,.loop=1,.ambience=1,.transition=1,
    .switch_period=768,.switch_count=2,.switch_points=points,.page=6},
  {.data=pcm,.size=768,.half=1,.transition=1,.page=5,
    .release_parent=1,.release_count=2,.release_bytes=512,.release_phases=releasePhases},
  {.data=pcm,.size=256,.half=1,.ambience=1,.transition=1,.marker_min_frames=61,.page=PORT_PCM_NO_PAGE,
    .switch_period=120,.switch_count=1,.switch_first=85,.switch_points=firstSwitchPoint},
  {.data=pcm,.size=256,.half=1,.page=8},
  {.data=pcm,.size=1536,.loop_offset=2048,.half=1,.loop=1,.ambience=1,.page=6,
    .timeline_size=8192,.segment_count=3,.segments=sparseSegments,.marker_count=2,.markers=sparseMarkers},
  {.data=pcm,.size=1024,.half=1,.transition=1,.page=6,
    .release_parent=7,.release_count=2,.release_bytes=512,.release_phases=sparseReleasePhases},
};
static u16 curBgmId=0xFFFF, port_bgm_fade_active;
static unsigned songPlays,lastSong,musicStops,pcmPlays;
static void playBgm(u16 song) { songPlays++;lastSong=song;curBgmId=song; }
void XGM2_stop(void) { musicStops++; }
static u32 vtimer,pcmEnd,pcmCommandAt; static bool blocked, serviceDuringWait;
static unsigned lastChannel,pcmStops,lastStopChannel; static bool lastLoop;
static const void *lastData;
static unsigned long lastSize;
void NVL_setAdvanceBlocked(bool b) { blocked=b; }
void bgFadeTick(void) {} void snowTick(bool x) {}
static void portServiceSfx(void);
void doVBlankFrame(void) {
 assert(blocked);
 vtimer++;
 if (!pcmCommandAt || vtimer >= pcmCommandAt) {
  zram[0x100]=0;
  zram[0x160]=pcmCommandAt && vtimer == pcmCommandAt;
  zram[0x102]=!zram[0x160] && vtimer<pcmEnd ? 1<<lastChannel : 0;
 }
 if (serviceDuringWait) portServiceSfx();
}
bool XGM2_playPCMEx(const void *p,unsigned long size,unsigned c,unsigned pr,bool h,bool l) {
 pcmPlays++;lastChannel=c;lastLoop=l;lastData=p;lastSize=size;zram[0x100]|=1<<c;return true;
}
static bool lastPacked;
bool XGM2_playPackedPCMEx(const void *p,unsigned long size,unsigned c,unsigned pr,bool h,bool l) {
 lastPacked=true;return XGM2_playPCMEx(p,size,c,pr,h,l);
}
void XGM2_stopPCM(unsigned c) { pcmStops++; lastStopChannel=c; }
bool Z80_isBusTaken(void) { return false; }
bool Z80_getAndRequestBus(bool wait) { return false; }
void Z80_releaseBus(void) {}
void SYS_disableInts(void) {}
void SYS_enableInts(void) {}
'''

MAIN=r'''
static u32 sampleFrame(u32 samples, u32 step)
{
 return (samples*224 + step/2)/step;
}

static void checkSparseCycles(bool pal)
{
 isPal=pal;
 const u32 step=pal?29624:24797;
 const u32 start=0xfffffff0;
 vtimer=start;
 unsigned plays=pcmPlays, starts=port_sfx_started, stops=pcmStops;
 portPlaySfxNow(7, true);
 // Resume skips the intro and replaces the old slot even during initial silence.
 assert(pcmPlays==plays && pcmStops==stops+1 && lastStopChannel==SOUND_PCM_CH3);
 assert(portSfxPlaying[1]==7 && port_sfx_started==starts+1);
 u32 cycle=0, offset=1024;
 for (u32 elapsed=1; elapsed<=1600; elapsed++) {
  vtimer=start+elapsed;
  portServiceSfx();
  if (elapsed==sampleFrame(cycle+offset,step)) {
   assert(pcmPlays==++plays && lastSize==512 && !lastLoop);
   assert(lastChannel==SOUND_PCM_CH3 && lastData==pcm+(offset==1024?512:1024));
   if (offset==3072) { offset=1024; cycle+=6144; }
   else offset=3072;
  } else assert(pcmPlays==plays);
 }
 assert(port_sfx_started==starts+1);
 portStopSfx(7);
 vtimer+=100;
 portServiceSfx();
 assert(portSfxPlaying[1]==0xffff && pcmPlays==plays);
}

int main(void) {
 pcmEnd=620;portPlaySfx(0);
 for(unsigned i=0;i<8;i++) {
  portWaitSfx(0); assert(vtimer==markers[i]);
  assert(portSfxMarkerRead[0]==i+1 && portSfxPlaying[0]==0);
  assert(!blocked && !port_sfx_wait_active);
 }
 portWaitSfx(0);assert(vtimer==620 && portSfxPlaying[0]==0xffff);
 vtimer=1000;portPlaySfx(0);vtimer+=300;
 portWaitSfx(0);assert(portSfxMarkerRead[0]==4 && vtimer==1301);
 portWaitSfx(0);assert(portSfxMarkerRead[0]==5 && vtimer==1353);
 vtimer=0xfffffff0;portPlaySfx(0);u32 start=vtimer;
 portWaitSfx(0);assert(vtimer-start==143 && portSfxMarkerRead[0]==1);
 portStopSfx(0);assert(portSfxPlaying[0]==0xffff);
 portPlaySfx(1);assert(lastChannel==SOUND_PCM_CH3 && lastLoop);
 portPlaySfx(2);
 assert(lastChannel==SOUND_PCM_CH3 && !lastLoop);
 assert(portSfxPlaying[1]==2);

 vtimer=2000;portPlaySfx(1);
 vtimer=2005;portPlaySfx(3);
 assert(portSfxPlaying[1]==1 && port_sfx_switch_delay==5);
 vtimer=2009;portServiceSfx();assert(portSfxPlaying[1]==1);
 vtimer=2010;portServiceSfx();assert(portSfxPlaying[1]==3);
 assert(!port_sfx_armed_count[3]); // The play command still owns the descriptor.
 zram[0x100]=0;zram[0x102]=1<<SOUND_PCM_CH3;
 zram[0x160]=2;portServiceSfx();assert(!port_sfx_armed_count[3]);
 zram[0x160]=0;portServiceSfx();assert(port_sfx_armed_count[3]==1);
 // SGDK XGM2 reads channel 3's loop length from $1DFE.
 assert(zram[0x1dfe]==(3072-512)/32 && zram[0x1dff]==0);
 assert(zram[0x1ffe]==0);
 vtimer=3000;portPlaySfx(1);vtimer=3005;portPlaySfx(3);
 portStopSfx(3);vtimer=3020;portServiceSfx();
 assert(portSfxPlaying[1]==0xffff);
 // The two 512-byte tails share 256 bytes of silence, without shortening either play.
 portPlaySfx(1);portPlaySfx(4);
 assert(lastChannel==SOUND_PCM_CH2 && !lastLoop && lastData==pcm && lastSize==512);
 portPlaySfx(1);vtimer+=2;portPlaySfx(4);
 assert(lastChannel==SOUND_PCM_CH2 && !lastLoop && lastData==pcm+256 && lastSize==512);
 assert(portSfxPlaying[0]==4 && portSfxPlaying[1]==0xffff);
 portPlaySfx(1);
 assert(portSfxPlaying[0]==4 && portSfxPlaying[1]==1);

 vtimer=4000;portPlaySfx(1);vtimer+=12;portPlaySfx(5);
 assert(port_sfx_switch_delay==73 && portSfxPlaying[1]==1);
 serviceDuringWait=true;pcmEnd=0;portWaitSfx(5);
 assert(vtimer==4146 && portSfxPlaying[1]==0xffff && !blocked);
 vtimer=5000;portPlaySfx(1);vtimer+=31;portPlaySfx(5);
 assert(port_sfx_switch_delay==4 && portSfxPlaying[1]==1);
 // A jingle: the song where no BGM is, waited for as long as its PCM; else the PCM.
 serviceDuringWait=false;pcmEnd=0;vtimer=6000;pcmPlays=0;
 portPlaySfx(6);
 assert(songPlays==1 && lastSong==203 && !pcmPlays && curBgmId==0xffff && portSfxPlaying[0]==6);
 portWaitSfx(6);assert(vtimer==6125 && portSfxPlaying[0]==0xffff);
 curBgmId=7;portPlaySfx(6);
 assert(songPlays==1 && pcmPlays==1 && curBgmId==7);
 vtimer=6200;pcmEnd=6230;portWaitSfx(6);assert(vtimer==6230);      // the PCM's own end
 portPlaySfx(6);portStopSfx(6);assert(!musicStops && curBgmId==7); // the BGM goes on
 curBgmId=0xffff;port_bgm_fade_active=1;portPlaySfx(6);
 assert(songPlays==1 && pcmPlays==3);                              // not during a fade either
 port_bgm_fade_active=0;portPlaySfx(6);portPlaySfx(6);
 assert(songPlays==3 && pcmPlays==3);                              // again, from its start
 portStopSfx(6);assert(musicStops==1);

 portStopSfx(5);
 checkSparseCycles(false);
 checkSparseCycles(true);
 isPal=false;

 // A sparse segment missed by several frames seeks by whole PCM blocks.
 vtimer=7000;portPlaySfx(7);unsigned before=pcmPlays;
 vtimer=7005;portServiceSfx();
 assert(pcmPlays==before+1 && lastData==pcm+256 && lastSize==256);
 portServiceSfx();assert(pcmPlays==before+1);
 vtimer=7034;portServiceSfx(); // the first loop segment expired during the gap
 assert(pcmPlays==before+1);
 portPlaySfx(2);
 before=pcmPlays;vtimer=7050;portServiceSfx();
 assert(portSfxPlaying[1]==2 && pcmPlays==before);

 // Restarting the layer (the music's stop silenced it) keeps its timeline: the next segment
 // keeps its time (3072 samples: frame 28), markers stay relative to the scenario's play
 // command, and a release selects from the timeline's phase. Starting again from the loop put a
 // tick of the lounge's clock right after the last one (2026-11-24).
 vtimer=8000;portPlaySfx(7|0x8000);before=pcmPlays;
 serviceDuringWait=true;pcmEnd=0;
 portWaitSfx(7);assert(vtimer==8013 && portSfxMarkerRead[2]==1 && pcmPlays==before+1);
 portRestartLayer();portServiceSfx();
 for (;vtimer<8028;vtimer++) portServiceSfx();
 assert(pcmPlays==before+1);
 portServiceSfx();
 assert(pcmPlays==before+2 && lastChannel==SOUND_PCM_CH1 && lastData==pcm+512);
 portWaitSfx(7);assert(vtimer==8035 && portSfxMarkerRead[2]==2 && pcmPlays==before+2);
 portPlaySfx(8);
 assert(lastData==pcm+512 && lastSize==512 && lastChannel==SOUND_PCM_CH2);
 assert(portSfxPlaying[2]==0xffff && lastStopChannel==SOUND_PCM_CH1);
 before=pcmPlays;vtimer+=80;portServiceSfx();assert(pcmPlays==before);

 // A restart inside a segment plays it again from where it has got to (in whole 256-byte
 // blocks, here from its start), and the segment after it keeps its time (5120: frame 46).
 serviceDuringWait=false;
 vtimer=8200;portPlaySfx(7|0x8000);
 for (;vtimer<8230;vtimer++) portServiceSfx();          // segment 1 began at frame 28
 before=pcmPlays;
 portRestartLayer();portServiceSfx();
 assert(pcmPlays==before+1 && lastData==pcm+512 && lastSize==512 && lastChannel==SOUND_PCM_CH1);
 for (;vtimer<8246;vtimer++) portServiceSfx();
 assert(pcmPlays==before+1);
 portServiceSfx();
 assert(pcmPlays==before+2 && lastData==pcm+1024 && lastSize==512);
 portStopSfx(7);assert(portSfxPlaying[2]==0xffff);
 serviceDuringWait=true;

 // The previous channel stops while the replacement play is still pending.
 // Both the queued command and the gap before STATUS publishes count as busy.
 vtimer=9000;pcmCommandAt=9002;pcmEnd=9056;
 portPlaySfx(7);portStopSfx(7);portPlaySfx(2);portWaitSfx(2);
 assert(vtimer==9056 && portSfxPlaying[1]==0xffff && !blocked);
 return 0;
}
'''


class SoundMarkers(unittest.TestCase):
    def test_repeated_markers_slow_reader_and_restart(self):
        build_and_run(HARNESS, effects_code(), MAIN)


if __name__=='__main__':unittest.main()
