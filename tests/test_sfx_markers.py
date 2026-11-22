"""Exercise the actual runtime barrier with a virtual VBlank/PCM clock."""
import subprocess
import tempfile
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]

class SoundMarkers(unittest.TestCase):
    def test_repeated_markers_slow_reader_and_restart(self):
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
        code=''.join(code)
        harness=r'''
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <stddef.h>
typedef uint8_t u8; typedef volatile u8 vu8; typedef uint16_t u16;
typedef uint32_t u32; typedef unsigned SoundPCMChannel;
#define TRUE true
#define FALSE false
#define PORT_SFX_COUNT 7
#define PORT_JINGLE_CASES case 6: *frames = 125; return 203;
#define SOUND_PCM_CH1 0
#define SOUND_PCM_CH2 1
#define SOUND_PCM_CH3 2
static u8 zram[8192];
#define Z80_RAM ((uintptr_t)zram)
#define Z80_DRV_COMMAND (Z80_RAM+0x100)
#define Z80_DRV_STATUS (Z80_RAM+0x102)
#define GET_VCOUNTER 230
static const u16 markers[]={143,195,248,300,353,405,458,510};
static const u16 points[]={160,320};
static const u16 firstSwitchPoint[]={320};
static const unsigned long releasePhases[]={0,220};
static const u8 pcm[3072];
typedef struct { const u8 *data; unsigned long size,loop_offset; u16 half,loop,ambience,transition,marker_min_frames,marker_count,switch_delay,switch_period,switch_count,switch_first; const u16 *markers,*switch_points; u16 release_parent,release_count,release_bytes; const unsigned long *release_phases; } PortSfx;
static const PortSfx PORT_SFX[]={
  {.data=pcm,.size=256,.marker_count=8,.markers=markers},
  {.data=pcm,.size=256,.half=1,.loop=1,.ambience=1},
  {.data=pcm,.size=256,.half=1,.ambience=1,.transition=1},
  {.data=pcm,.size=3072,.loop_offset=512,.half=1,.loop=1,.ambience=1,.transition=1,
    .switch_period=768,.switch_count=2,.switch_points=points},
  {.data=pcm,.size=1024,.half=1,.transition=1,
    .release_parent=1,.release_count=2,.release_bytes=512,.release_phases=releasePhases},
  {.data=pcm,.size=256,.half=1,.ambience=1,.transition=1,.marker_min_frames=61,
    .switch_period=120,.switch_count=1,.switch_first=85,.switch_points=firstSwitchPoint},
  {.data=pcm,.size=256,.half=1}
};
static u16 curBgmId=0xFFFF, port_bgm_fade_active;
static unsigned songPlays,lastSong,musicStops,pcmPlays;
static void playBgm(u16 song) { songPlays++;lastSong=song;curBgmId=song; }
void XGM2_stop(void) { musicStops++; }
static u32 vtimer,pcmEnd; static bool blocked, serviceDuringWait;
static unsigned doubled,lastChannel; static bool lastLoop;
static const void *lastData;
static unsigned long lastSize;
void NVL_doubleNextCursorWait(void) { doubled++; }
void NVL_setAdvanceBlocked(bool b) { blocked=b; }
void bgFadeTick(void) {} void snowTick(bool x) {}
static void portServiceSfx(void);
void doVBlankFrame(void) { assert(blocked);vtimer++;if(serviceDuringWait)portServiceSfx(); }
bool XGM2_isPlayingPCM(unsigned mask) { return vtimer<pcmEnd; }
bool XGM2_playPCMEx(const void *p,unsigned long size,unsigned c,unsigned pr,bool h,bool l) {
 pcmPlays++;lastChannel=c;lastLoop=l;lastData=p;lastSize=size;zram[0x100]|=1<<c;return true;
}
void XGM2_stopPCM(unsigned c) {}
bool Z80_isBusTaken(void) { return false; }
bool Z80_getAndRequestBus(bool wait) { return false; }
void Z80_releaseBus(void) {}
void SYS_disableInts(void) {}
void SYS_enableInts(void) {}
'''
        main=r'''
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
 unsigned before=doubled;portPlaySfx(2);
 assert(lastChannel==SOUND_PCM_CH3 && !lastLoop && doubled==before);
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
 portPlaySfx(1);vtimer+=2;portPlaySfx(4);
 assert(lastChannel==SOUND_PCM_CH2 && !lastLoop && lastData==pcm+512 && lastSize==512);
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
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'test.c').write_text(harness+code+main)
            subprocess.run(['cc','-std=c99','-O2',str(p/'test.c'),'-o',str(p/'test')],check=True)
            subprocess.run([str(p/'test')],check=True)

if __name__=='__main__':unittest.main()
