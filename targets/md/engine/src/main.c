#include <genesis.h>
#include "resources.h"
#include "back_img.h"
#include "effect_img.h"
#include "textfb.h"
#include "novel.h"
#include "script.h"
#include "silhouette_img.h"
#include "bank_img.h"
#include "fade_lut.h"
#include "profile.h"
#include "credits.h"
#ifdef PORT_LOGO
#include "logo_data.h"
#endif
#if !NVL_SKIP_TITLE && defined(PORT_TITLE)
// Only the conversion pipeline's title is played; legacy story builds skip it.
#define PORT_PLAY_TITLE 1
#include "port_title/title_img.h"
#endif
#if !NVL_SKIP_INTRO
#include "intro_img.h"
#endif

// ---------------------------------------------------------------------------
//  GenesisNovel — SGDK サウンドノベル・ベースシステム
//
//  H32（256x224）モード。背景写真の上に、12x12 東雲フォントを
//  タイルフレームバッファ（textfb）でソフト描画し、テキストエンジン（novel.c）で
//  タイプライタ・文字送り・段落停止＋点滅カーソル・ページングを行う。
//
//  操作: A / B / ↑ / ↓ / START
//    - タイプライタ中  : 残りを一気に表示（文字送り）
//    - 段落停止（■点滅）: 次の段落へ
//    - ページ末（▼点滅）: 次のページへ
// ---------------------------------------------------------------------------

#define PAL_TEXT  PAL0   // テキスト（白＝index15 / 影＝index14 / 選んだ選択肢＝index13）。背景は index1..12 だけ使う。
#define CHOICE_COLOR RGB24_TO_VDPCOLOR(0xDE7B9C)   // SFC の選択肢のピンク (222,123,156)
#define BG_PAL_COUNT 4
#define SNOW_PAL_FULL 16

static bool gSnowActive = FALSE;
static bool gSnowPlaneValid = FALSE;   // 雪の表示(BG_A敷設/スプライト)が現在有効か。GOTO 等での再適用を冪等化
// Whether the snow's own colours are up. They come up with the transition that shows the picture
// under them, and from then on they are the snow's own: the source's animation writes them every
// frame, so a fade-out that does not end the snow leaves the grains falling over the black screen
// it makes, and the picture after it does not bring them up again (measured on the source with
// scripts/mesen/sfc_palette_probe.lua in ops: entries 9-15 of the source's first palette row came
// up over 23 frames with the picture at $0B:EF4C and then held their values through the fade-out
// at $0B:EF84, the black screen after it and the picture at $0B:EFBC, 650 frames in all, until the
// fade-out at $0B:EFEE ended the snow; the same ramp with the picture at $06:C082 of the fixed
// route's blizzard, 73 frames after its own $103A 9).
static bool gSnowPalUp = FALSE;
// Shadow mode in the dark part of source fades (see sourceShadowColor).
static bool gShadowWant, gShadowOn, gShadowForbid, gSnowHigh;
static u16 gFadeMaxComp, gFadeAppliedStep;
static bool shadowSet(bool on);
static void shadowAbort(void);
static u16 fadeMaxComp(u16 bg);
static bool gScreenBlack = FALSE;
// The source's brightness fades ($103A $22 and $45) darken the whole screen (INIDISP): the text and
// 「終」 go dark with the picture. They stay at this step (of 15) until a picture or screen sets the
// text colors again (setTextReservedColors). They come back only once the page clear has reached
// VRAM (gTextRestore, doVBlankFrame): rows still on the screen would show white for a frame.
static u16 gTextBright = 15;
static bool gTextRestore;
static u16 textBrightColor(u16 color);
#ifndef PORT_SOURCE_GLYPHS
static u16 gSnowPalStep = SNOW_PAL_FULL;
// 不規則加速の状態（通常1x/高速2x をフレーム飛ばしで切替）。遠景+中粒 と 前景(大粒) で位相独立。
static u16 gSnowSpeedTimer = 300;              // 遠景+中粒
static u8  gSnowSpeed = 1;
static u32 gSnowSpeedRng = 0x9E3779B9u;
static u16 gLSnowSpeedTimer = 180;             // 前景(大粒)。初期タイマ/seed を変えて位相をずらす
static u8  gLSnowSpeed = 1;
static u32 gLSnowSpeedRng = 0x85EBCA6Bu;
// うねりの基本ベクトル: -7〜+7px を 2〜4 秒固定で不規則に切替（横殴り⇄落ち着き）。他のうねりに加算。
static s16 gBaseWindTarget = 0;                // 目標(px)
static s16 gBaseWindCur16  = 0;                // 現在値(1/16px, 目標へランプ)
static u16 gBaseWindTimer  = 0;
static u32 gBaseWindRng     = 0xC2B2AE35u;
#endif
static u8 gFrame8 = 0;

static inline u16 fadeColorFromBlack(u16 c, u16 step, u16 frames);

#ifdef PORT_SFX_COUNT
static void portRestartLayer(void);
#endif
#ifdef PORT_BGM_CASES
// Source scalar is 0..128. Durations describe a full-scale ramp; interrupted
// ramps retain their current scalar and the same rate, not a fresh full duration.
volatile u16 port_bgm_fade_active, port_bgm_fade_frames, port_bgm_fade_elapsed;
volatile u16 portBgmLevel = 128;
static volatile u16 portBgmFrom, portBgmTo;
static u16 portBgmTarget;
static volatile u32 portBgmFadeStarted;
static volatile bool portBgmStopAtEnd;
static void portBgmSetLevel(u16 level)
{
    portBgmLevel = level;
    u16 percent = ((u32)level * 100 + 64) / 128;
    XGM2_setFMVolume(percent); XGM2_setPSGVolume(percent);
}
static void portBgmRamp(u16 fullFrames, u16 target, bool stop)
{
    port_bgm_fade_active = 0;
    portBgmFrom = portBgmLevel;
    portBgmTo = target;
    portBgmStopAtEnd = stop;
    u16 distance = target > portBgmFrom ? target-portBgmFrom : portBgmFrom-target;
    port_bgm_fade_frames = ((u32)fullFrames * distance + 127) / 128;
    if (!port_bgm_fade_frames) port_bgm_fade_frames = 1;
    port_bgm_fade_elapsed = 0;
    portBgmFadeStarted = vtimer;
    port_bgm_fade_active = 1;
}
static void portBgmFade(u16 frames, bool fadeIn)
{
    port_bgm_fade_active = 0;
    if (fadeIn) portBgmSetLevel(0);
    portBgmRamp(frames, fadeIn ? 128 : 0, !fadeIn);
}
static void portBgmFadeTick(void)
{
    if (!port_bgm_fade_active || Z80_isBusTaken()) return;
    u32 elapsed = vtimer - portBgmFadeStarted;
    if (elapsed > port_bgm_fade_frames) elapsed = port_bgm_fade_frames;
    port_bgm_fade_elapsed = elapsed;
    u16 level = ((u32)portBgmFrom * (port_bgm_fade_frames - elapsed) +
                 (u32)portBgmTo * elapsed) / port_bgm_fade_frames;
    if (level != portBgmLevel) portBgmSetLevel(level);
    if (elapsed == port_bgm_fade_frames) {
        port_bgm_fade_active = 0;
        if (portBgmStopAtEnd) {
            XGM2_stop();
#ifdef PORT_SFX_COUNT
            portRestartLayer();               // the stop also silences the music's PCM channel
#endif
        }
    }
}
#endif

#ifdef PORT_SFX_COUNT
static void portServiceSfx(void);
#endif
#ifdef PORT_SOURCE_GLYPHS
static void portSnowTick(void);
// The source renderer queues its animation once in doVBlankFrame.
static inline void snowTick(bool force60) { (void)force60; }
#else
static void snowTick(bool force60);
#endif
#ifdef PORT_BGM_SECTION_COUNT
static void portBgmSectionTick(void);
#endif

#if PORT_CURTAIN_BG != 0xFFFF
// Picture effect $30 ($03:D2D3): the guest-room curtains flap by replacing the
// tiles of their cells. Like the source table at $03:D575, each entry waits
// delay + 1 frames and then shows a cel: 0/1 left, 3/4 right, 2/5 blank.
// The background is loaded with one VRAM tile per cell, so cell c is tile
// TILE_USER_INDEX + c and the swap needs no extra VRAM.
// The command runs it, as it does the other picture effects (PORT_CURTAIN 1 until $103A 0,
// and the picture's scene carries it: RESUME_CURTAIN). PORT_CURTAIN_BG is only the picture
// whose cells the tables below hold: loading it does not start the effect, because other ways
// show that room with its curtains still and no snow coming in (the user's reading of the
// recording of 2026-12-05, where the earthquake's page showed both).
static bool gCurtainActive;
static u16 gCurtainFrames, gCurtainEntry;
static u16 gCurtainRight = 1;   // the right side's state: 0 blank, 1 first cel, 2 second
static void bankSelect(u8 bank);
static u8 gBankPage;                 // the page the window holds (defined with the banking)
// The overlay also covers cells it never moves: the rail, and the snow the source draws on the
// sill and the bed with fixed sprites ($03:D470). They hold the same pixels in every cel, so one
// state carries them, and the effect draws them once when it starts.
static void curtainStill(void)
{
    for (u16 r = 0, at = 0; r < CURTAIN_STILL_RUNS; at += curtain_still_len[r], r++)
        VDP_loadTileData(&curtain_still_tiles[at * 8], TILE_USER_INDEX + curtain_still_first[r],
                         curtain_still_len[r], DMA_QUEUE);
}
// ... and the room's own patterns go back over every cell the overlay covers when it ends. The
// picture is converted without the overlay (build_route_backgrounds.curtain_sources), so they are
// the picture's own, read through its map like the load does.
static void curtainPicture(void)
{
    const u32 *src = (const u32 *)back_tile_data[PORT_CURTAIN_BG];
    const u16 *map = back_map[PORT_CURTAIN_BG];
    u8 page = gBankPage;                          // a frame of another load may hold its page
    bankSelect(back_bank[PORT_CURTAIN_BG]);
    for (u16 r = 0; r < CURTAIN_COVER_RUNS; r++)
    {
        u16 first = curtain_cover_first[r], left = curtain_cover_len[r];
        while (left)
        {
            u32 tiles[8 * 8];
            u16 count = left > 8 ? 8 : left;
            for (u16 c = 0; c < count; c++)
            {
                const u32 *pattern = src + (map[first + c] & 0x07FF) * 8;
                for (u16 row = 0; row < 8; row++) tiles[c * 8 + row] = pattern[row];
            }
            VDP_loadTileData(tiles, TILE_USER_INDEX + first, count, CPU);
            first += count; left -= count;
        }
    }
    bankSelect(page);
}
static void curtainShow(u16 side, u16 state)
{
    if (side) gCurtainRight = state;
    u16 offset = 0;
    for (u16 r = 0; r < curtain_run_count[side]; r++)
    {
        u16 first = curtain_run_first[side][r], count = curtain_run_len[side][r];
        VDP_loadTileData(&curtain_tiles[side][state][offset * 8], TILE_USER_INDEX + first, count, DMA_QUEUE);
        offset += count;
    }
}
// The same effect blows snow in through the window ($03:D5C4, $03:D84A).
// Each particle adds the next word of a ROM motion list plus $00FF to its
// (y << 8 | x) position and respawns at a free spot of the window when it
// leaves the room. The SFC moves 88 particles; MD shows SNOW_PARTICLES of
// them as sprites (64 sprites, 16 per line). Their tiles use the unused
// Window name table, which only the outdoor snow uses otherwise.
#define SNOW_PARTICLES 60
#define SNOW_PARTICLE_TILE (0xC800 / 32)
static u16 gSnowPos[SNOW_PARTICLES], gSnowStep[SNOW_PARTICLES], gSnowRandom = 0xACE1;
static u8 gSnowTile[SNOW_PARTICLES];
static u16 snowRandom(void)
{
    gSnowRandom ^= gSnowRandom << 7;
    gSnowRandom ^= gSnowRandom >> 9;
    gSnowRandom ^= gSnowRandom << 8;
    return gSnowRandom;
}
static void snowSpawn(u16 i)
{
    u16 r;
    do r = snowRandom() & 0x0FFF;
    while (r >= 0x0C00 || (snow_masks[r >> 4] & (0x8000 >> (r & 15))));
    gSnowPos[i] = ((((r >> 6) & 0x3F) + 0x70) << 8) | ((r & 0x3F) + 0x80);
    gSnowTile[i] = snow_tile_index[(vtimer & 0x0E) >> 1];
}
static void snowMove(u16 i)
{
    u16 word;
    while ((word = snow_motion[gSnowStep[i]]) == 0x8000)
        gSnowStep[i] = snow_motion_start[snowRandom() & 7];
    gSnowStep[i]++;
    u16 pos = gSnowPos[i] = gSnowPos[i] + word + 0x00FF;
    u8 x = pos & 0xFF, y = pos >> 8;
    bool respawn;
    if (x >= 0xF0) respawn = TRUE;
    else if (x < 0x40 && y + (x >> 1) + (x & 1) < 0xC0) respawn = FALSE;
    else if (x >= 0x40 && y < 0xC0) respawn = FALSE;
    else respawn = y >= 0xE0 || (snowRandom() & 0x80);
    if (respawn) snowSpawn(i);
}
// The source draws the right curtain again in front of the particles ($03:D49C); a particle
// whose middle is under it is not drawn.
static bool snowHidden(u16 x, u16 y)
{
    if (x < SNOW_HIDE_X || y < SNOW_HIDE_Y) return FALSE;
    u16 column = (x - SNOW_HIDE_X) >> 3, row = y - SNOW_HIDE_Y;
    if (column >= SNOW_HIDE_WIDTH || row >= SNOW_HIDE_HEIGHT) return FALSE;
    return (snow_hide[gCurtainRight][row][column] & (0x80 >> ((x - SNOW_HIDE_X) & 7))) != 0;
}
static void snowParticlesDraw(void)
{
    for (u16 i = 0; i < SNOW_PARTICLES; i++)
    {
        u16 x = gSnowPos[i] & 0xFF, y = (gSnowPos[i] >> 8) + 1;   // SNES sprites appear one line lower
        u16 cx = x + 1, cy = y + 1;                                // the middle of the particle
        // The SFC adds the particles to the picture: the tiles of the room's color cluster
        // under the particle, in PAL0 colors that fade with the picture.
        u16 tile = gSnowTile[i];
        if (cy < 224 && cx < 256) tile += SNOW_TILES_PER_CLASS * snow_class[cy >> 2][cx >> 2];
        if (y >= 224 || snowHidden(cx, cy)) y = 240;               // off screen
        VDP_setSpriteFull(i, x, y, SPRITE_SIZE(1, 1),
                          TILE_ATTR_FULL(PAL_TEXT, FALSE, FALSE, FALSE, SNOW_PARTICLE_TILE + tile),
                          i + 1 < SNOW_PARTICLES ? i + 1 : 0);
    }
    VDP_updateSprites(SNOW_PARTICLES, DMA_QUEUE);
}
static void curtainStart(void)
{
    gCurtainFrames = 0; gCurtainEntry = 0; gCurtainActive = TRUE; gCurtainRight = 1;
    curtainStill();                   // the overlay goes up: its still cells, then a cel each side
    curtainShow(0, 1); curtainShow(1, 1);
    VDP_loadTileData(snow_tiles[0], SNOW_PARTICLE_TILE, SNOW_PARTICLE_TILES, DMA_QUEUE);
    // Like $03:D5C4: random free spots, and a list end so the first move picks a list.
    for (u16 i = 0; i < SNOW_PARTICLES; i++) { snowSpawn(i); gSnowStep[i] = snow_motion_start[1] - 1; }
}
// The particles go, and the cells stay as they are: for the picture that is loading, which writes
// every cell itself (and whose bank is already selected).
static void curtainHide(void)
{
    if (!gCurtainActive) return;
    gCurtainActive = FALSE;
    VDP_setSpriteFull(0, 0, 240, SPRITE_SIZE(1, 1), 0, 0);
    VDP_updateSprites(1, DMA_QUEUE);
}
static void curtainStop(void)
{
    if (!gCurtainActive) return;
    curtainHide();
    curtainPicture();                 // ... and the room comes back from under the overlay
}
static void curtainTick(void)
{
    if (!gCurtainActive) return;
    for (u16 i = 0; i < SNOW_PARTICLES; i++) snowMove(i);
    snowParticlesDraw();
    if (++gCurtainFrames <= curtain_script[gCurtainEntry][0]) return;
    gCurtainFrames = 0;
    u16 cel = curtain_script[gCurtainEntry][1];
    if (++gCurtainEntry >= CURTAIN_SCRIPT_LEN) gCurtainEntry = 0;
    curtainShow(cel >= 3, cel % 3 == 2 ? 0 : cel % 3 + 1);
}
#endif

#if SIL_COUNT > 0
static void silBlindTick(void);
static void silBlindFinish(void);
// A silhouette change burns only the cells whose people changed and keeps their tiles in SGDK's DMA
// buffer, so they all go out in the next VBlank and an animation step changes at once (a step of
// more than one VBlank's worth finishes in the frame after). burnSync sends them now, before
// anything reads or replaces the picture's tiles.
static bool gBurnQueued;
static u32 gBurnSig = 0xFFFFFFFF;            // colours and step of the burns now in VRAM (none: all)
static void burnSync(void) { if (gBurnQueued) { DMA_flushQueue(); gBurnQueued = FALSE; } }
static void burnSend(const u32 *tiles, u16 tile, u16 count)
{
    if (DMA_copyAndQueueDma(DMA_VRAM, (void *)tiles, tile * 32, count * 16, 2)) { gBurnQueued = TRUE; return; }
    burnSync();                               // the buffer is full: keep the order and send it now
    VDP_loadTileData(tiles, tile, count, DMA);
}
#else
static inline void burnSync(void) {}
#endif

#ifdef NVL_OP_PORT_SLIT
static void slitTick(void);
static void slitArm(void);
#endif
#if defined(NVL_OP_PORT_BAND) && defined(PORT_BAND_CLOSE_STEPS)
static void bandTick(void);
static void bandArm(void);
#endif
#ifdef PORT_BLADES
static void bladesTick(void);
static void bladesArm(u16 picture);
#endif
#ifdef PORT_IRIS
static void irisTick(void);
static void irisArm(u16 picture);
static void irisStop(void);
#endif
#ifdef PORT_WAVES
static void waveTick(void);
static void waveStop(void);
static bool gWaveOn;
#endif
#if PORT_OVERLAYS
// OVERLAY ($1037, source $03:B240) puts a picture on BG2 under the page's picture. The source shows
// that layer two ways: picture effect $2C ($03:9051) turns BG2 off and on again every frame, so the
// two pictures alternate until $103A 0 (PORT_BLINK), and engine services $11 and $12 ($00:9080,
// $00:909B) turn it on and off until the next picture (PORT_OVERLAY, the television of the 弟切草
// way). A pair differs in runs of cells, and the background is loaded with one VRAM tile per cell
// (as for the curtain), so loading those cells' tiles shows one or the other.
static bool gBlinkActive;
static u16 gBlinkStep;               // $35: the stutter's pass, 0 while the endless blink runs
static u16 gBlinkFrames;             // its passes in all (21) and which of them show the overlay
static u16 gBlinkMask;               // (X & 4), both from the ROM's own code (port_route.BLINK_ONCE)
static u16 gOverlayPair = 0xFFFF;    // the pair of the picture on screen, 0xFFFF for a picture with none
static u16 gOverlayBg = 0xFFFF;      // and which picture that is, for an arming that shows at once
static u16 gOverlayState;            // 0: the picture under the overlay, 1: the overlay
static u16 gOverlayOn;               // service $11 until service $12: the overlay is on, this picture and the next
static u16 gOverlayLater;            // service $2C until $2D: the pictures that load come up with it
static u16 gOverlayNext;             // $1037 armed the overlay for the picture to come ($0916)
static u16 gOverlayArmed = 0xFFFF;   // which overlay that arming names (overlay_src), 0xFFFF for none
static bool gOverlayOnce;            // the overlay on screen came from that arming: one picture only
static bool gOverlayAlone;           // the picture is off the screen and the overlay's cells alone are drawn
static u16 overlayOf(u16 i)
{
    // A picture may hold more than one pair (84 takes 96 and 99), and which one it comes up with is
    // the overlay the $1037 armed. Without an arming - services $11 and $2C show "this picture's
    // overlay" - the picture's own first pair is the one, as it is its only one.
    if (gOverlayArmed != 0xFFFF)
        for (u16 p = 0; p < PORT_OVERLAYS; p++)
            if (overlay_bg[p] == i && overlay_src[p] == gOverlayArmed) return p;
    for (u16 p = 0; p < PORT_OVERLAYS; p++) if (overlay_bg[p] == i) return p;
    return 0xFFFF;
}
static void overlayShow(u16 state)
{
    if (gOverlayPair == 0xFFFF) return;
    for (u16 r = overlay_run_at[gOverlayPair]; r < overlay_run_at[gOverlayPair + 1]; r++)
    {
        u16 first = overlay_run_first[r], count = overlay_run_len[r];
        VDP_loadTileData(&overlay_tiles[(u32)overlay_run_tile[state][r] * 8], TILE_USER_INDEX + first, count, DMA_QUEUE);
    }
    gOverlayState = state;
}
static void blinkStop(bool restore)
{
    if (!gBlinkActive) return;
    gBlinkActive = FALSE;
    if (restore && gOverlayState != gOverlayOn) overlayShow(gOverlayOn);
}
static void blinkTick(void)
{
    if (!gBlinkActive) return;
    if (!gBlinkFrames) { overlayShow(gOverlayState ^ 1); return; }
    // The one-shot stutter of $35: the overlay is on for the passes whose number has the mask's bit,
    // and the effect ends with it on, which is what the source's tail leaves behind ($03:9044).
    overlayShow((gBlinkStep & gBlinkMask) ? 1 : 0);
    if (++gBlinkStep >= gBlinkFrames)
    {
        gBlinkActive = FALSE;
        gBlinkFrames = 0;
        gOverlayOn = 1;
        overlayShow(1);
    }
}
#endif
#ifdef PORT_NOISES
static void noiseTick(void);
static bool gNoiseOn;
#endif
#ifdef PORT_STATIC_TILES
static void staticTick(void);
static void staticStop(void);
#endif
#ifdef PORT_SHAKE_STEPS
static void shakeTick(void);
static void shakeStart(u16 kind);
static void shakeStop(void);
#endif
#ifdef PORT_FLASH_MASK
static void flashesTick(void);
static void flashesStart(void);
static void flashesStop(void);
#endif
#ifdef PORT_WHITEOUT_SLOW_OUT
static void whiteoutSlowTick(void);
static void whiteoutSlowStart(void);
#endif
#ifdef PORT_SWIRL_SHIFT
static void swirlTick(void);
static void swirlStart(void);
static void swirlStop(void);
#endif
// 本文と選択肢の文字は、セガのマッパーの切り替え窓（$200000〜$27FFFF、$A130F9）にページごとに置く
// （scripts/story_banks.py）。物語とともに伸びるのは本文なので、固定の2 MBには置かない。
// 1ページの本文と、そのページが持つ選択肢の文字は同じ窓のページにあるので、選ぶのは1ページにつき1回でよい。
// 本文は何フレームもかけて読む（novel.c の nvlPos）ので、窓がその間に動いてはいけない。この窓を持つのは
// 本文だけだが、セーブの間は SRAM がこの番地に出る（標準マッパー）か、Everdrive-SSF が同じ登録簿を
// 31番に使うので、毎フレーム選び直す（portStoryKeep）。
static u8 gStoryPage = PORT_STORY_NONE;   // 今、窓にあるページ
static u8 gStoryWant = PORT_STORY_NONE;   // 本文が見えていてほしいページ
// 起動のたびに、持っているページも「見えていてほしいページ」も忘れる（ソフトリセットでRAMは残るため）。
static void storyForgetPage(void) { gStoryPage = gStoryWant = PORT_STORY_NONE; }
static void storySelect(u8 page)
{
    // The last page can be in the fixed area (story_banks.py): it is read there, with no window. The
    // window then holds the first page, whose start has the runs' table the text names (NVL_setTokens).
#ifdef PORT_STORY_TOKENS
    if (page == PORT_STORY_FIXED) page = PORT_STORY_FIRST;
#else
    if (page == PORT_STORY_FIXED) return;
#endif
    if (page == gStoryPage) return;
#ifdef PORT_EVERDRIVE_SSF
    *(vu16 *)(PORT_STORY_REGISTER - 1) = page;   // CTRL4 requires a word write.
#else
    *(vu8 *)PORT_STORY_REGISTER = page;
#endif
    gStoryPage = page;
}
// セーブの前後で窓が入れ替わっても、次のフレームで必ず戻す。書き込みは1フレームに1バイトで、
// 覚えている値と比べないのは、比べても分からない入れ替わりがあるため。
static void portStoryKeep(void)
{
    if (gStoryWant == PORT_STORY_NONE) return;
    gStoryPage = PORT_STORY_NONE;
    storySelect(gStoryWant);
}
// セーブの出口から呼ぶ（savegame.c end_transfer）。SRAMはこの窓の番地に出るので、取引のあとに戻す。
void portStoryWindowBack(void) { portStoryKeep(); }
// そのページの本文を読む番地。窓をそのページに合わせてから返す。
static const char *portPageText(u16 page)
{
    gStoryWant = PORT_PAGE_BANK(page);
    storySelect(gStoryWant);
    // story_banks.page_header: offsets from the group start, in words then bytes.
    u32 offset = 0;
#ifdef PORT_PAGE_NEAR_SHIFT
    offset = 2 * port_page_near[page];
    page >>= PORT_PAGE_NEAR_SHIFT;
#endif
#ifdef PORT_PAGE_FAR_SHIFT
    offset += port_page_far[page];
    page >>= PORT_PAGE_FAR_SHIFT;
#endif
    return (const char *)(NVL_PAGES[page] + offset);
}
// ページごとの表（再開の鍵、場面、選択肢）も窓にある（scripts/story_banks.py）。表は本文とは別の
// ページにあるので、借りて1行だけRAMへ写し、すぐ本文のページへ戻す。読み終えた後に窓が動いても
// 困らないよう、呼ぶ側は必ず写しを見る。
static void portResumeRow(u16 page, PortResume *row)
{
    storySelect(PORT_RESUME_BANK);
    *row = PORT_RESUME_AT[page];
    portStoryKeep();
}
// A scene's row keeps each word in the bytes the converter gave its column (compile_port.scene_widths):
// none for a word that is 0 in every scene, one byte (0xFF standing for 0xFFFF), or two.
static void portSceneRow(u16 scene, PortResumeScene *row)
{
    _Static_assert(sizeof(PortResumeScene) == 2 * PORT_SCENE_WORDS, "PortResumeScene is the words of a scene");
    u16 *out = (u16 *)row;
    storySelect(PORT_SCENE_BANK);
    const u8 *in = PORT_SCENE_AT + (u32)scene * PORT_SCENE_BYTES;
    for (u16 k = 0; k < PORT_SCENE_WORDS; k++)
    {
        u16 value = 0;
        if (port_scene_widths[k] == 1)
        {
            value = *in++;
            if (value == 0xFF) value = 0xFFFF;
        }
        else if (port_scene_widths[k] == 2)
        {
            value = in[0] << 8 | in[1];
            in += 2;
        }
        out[k] = value;
    }
    portStoryKeep();
}
// 選択肢は、行と、その項目の番地の並びを写す。項目の文字そのものはそのページの本文と同じ窓の
// ページにあるので、写し終えて窓が戻れば、そのまま読める。行は選択肢のあるページにだけあり、
// そのページの番号の並び（昇順）から探す（compile_port.py）。
static void portChoiceRow(u16 page, PortChoice *row, const char **options)
{
    storySelect(PORT_CHOICE_BANK);
    u16 lo = 0, hi = PORT_CHOICE_COUNT;
    while (lo < hi)
    {
        u16 mid = (lo + hi) >> 1;
        if (PORT_CHOICE_PAGES[mid] < page) lo = mid + 1; else hi = mid;
    }
    if (lo == PORT_CHOICE_COUNT || PORT_CHOICE_PAGES[lo] != page) SYS_die("A choice on a page without one");
    *row = PORT_CHOICE_AT[lo];
    storySelect(PORT_OPTION_BANK);
    for (u16 i = 0; i < row->count && i < PORT_CHOICE_OPTIONS_MAX; i++) options[i] = row->options[i];
    row->options = (const char *const *)options;
    portStoryKeep();
}

static bool gBgOwnTiles;             // the loaded picture has a VRAM tile per cell (else shared patterns)
static bool gBgDisplayPaused;        // a hidden background load turned the display off
static u16 *gBgPendingPalette;       // lives in the DMA scratch buffer until the next flush

static void doVBlankFrame(void)
{
    portStoryKeep();            // 本文の窓を保つ（セーブや起動で入れ替わっても戻す）
#if PORT_CURTAIN_BG != 0xFFFF
    curtainTick();
#endif
#if PORT_OVERLAYS
    blinkTick();
#endif
#ifdef PORT_STATIC_TILES
    staticTick();
#endif
#ifdef PORT_FLASH_MASK
    flashesTick();
#endif
#ifdef PORT_WHITEOUT_SLOW_OUT
    whiteoutSlowTick();
#endif
#ifdef PORT_SWIRL_SHIFT
    swirlTick();
#endif
    TFB_service();
    if (gTextRestore && !TFB_isClearing())
    {
        static const u16 text[3] = {CHOICE_COLOR, RGB24_TO_VDPCOLOR(0x000000), RGB24_TO_VDPCOLOR(0xFFFFFF)};
        gTextRestore = FALSE;
        gTextBright = 15;
        PAL_setColors(PAL_TEXT * 16 + 13, text, 3, DMA_QUEUE);
    }
#ifdef PORT_SOURCE_GLYPHS
    portSnowTick();
#endif
    gFrame8++;
    CRD_tick();
    if (gShadowWant && !TFB_isBlank()) shadowAbort();
    if (gBgDisplayPaused)
    {
        // The VDP's blank flag stays set while the display is off. Wait for the real
        // VBlank so consecutive loads and palette changes cannot show part of a frame.
        VDP_waitVInt();
        SYS_doVBlankProcessEx(IMMEDIATELY);
        gBgPendingPalette = NULL;
    }
    else SYS_doVBlankProcess();
#if SIL_COUNT > 0
    gBurnQueued = FALSE;                      // the VBlank sent the queue
    silBlindTick();
#endif
#ifdef PORT_BLADES
    bladesTick();
#endif
#ifdef NVL_OP_PORT_SLIT
    slitTick();
#endif
#if defined(NVL_OP_PORT_BAND) && defined(PORT_BAND_CLOSE_STEPS)
    bandTick();
#endif
#ifdef PORT_IRIS
    irisTick();
#endif
#ifdef PORT_WAVES
    waveTick();
#endif
#ifdef PORT_SHAKE_STEPS
    shakeTick();
#endif
#ifdef PORT_NOISES
    noiseTick();
#endif
    if (gShadowOn != gShadowWant) { VDP_setHilightShadow(gShadowWant); gShadowOn = gShadowWant; }
    if (gBgDisplayPaused)
    {
        VDP_setEnable(TRUE);
        gBgDisplayPaused = FALSE;
    }
#ifdef PORT_BGM_CASES
    // XGM2 can wait for the Z80 to accept a command. Send audio after the video DMA
    // so that a busy driver cannot delay a CRAM write into active display.
    portBgmFadeTick();
#endif
#ifdef PORT_BGM_SECTION_COUNT
    portBgmSectionTick();
#endif
#ifdef PORT_SFX_COUNT
    portServiceSfx();
#endif
}

#ifdef PORT_SOURCE_GLYPHS
static u16 portSnowMode;
#ifdef PORT_FLAKES
// The three shades the port shows the snow in, and the storm's, brighter by what the source's own
// palettes say (snow_flake_tables.py SHADES / storm_shades).
static const u16 portSnowColors[] = {
    RGB24_TO_VDPCOLOR(PORT_SNOW_SHADE0), RGB24_TO_VDPCOLOR(PORT_SNOW_SHADE1), RGB24_TO_VDPCOLOR(PORT_SNOW_SHADE2)
};
static const u16 portSnowHeavyColors[] = {
    [0] = RGB24_TO_VDPCOLOR(PORT_SNOW_SHADE0), [2] = RGB24_TO_VDPCOLOR(PORT_SNOW_SHADE1),
    [6] = RGB24_TO_VDPCOLOR(PORT_SNOW_SHADE2)
};
static const u16 portSnowStormColors[] = {
    [0] = RGB24_TO_VDPCOLOR(PORT_SNOW_STORM_SHADE0), [2] = RGB24_TO_VDPCOLOR(PORT_SNOW_STORM_SHADE1),
    [6] = RGB24_TO_VDPCOLOR(PORT_SNOW_STORM_SHADE2)
};
#endif

// Picture effect $38 ($03:DBB4): the forest's snow on a black screen, with brighter palettes of its
// own that it fades up from black over PORT_SNOW_RISE frames ($03:C828 with $0600, so $FFFF/$0600),
// and no picture under it to bring them up. It holds the page until $39 ($03:DBAC) raises $5D40,
// which the port compiles to SNOWSTOP.
#define PORT_SNOW_STORM 56
#define PORT_SNOW_RISE 43
static u16 gSnowRise;                  // how far the storm's own palettes have come up
static bool portSnowIsStorm(void) { return (portSnowMode & 0xFF) == PORT_SNOW_STORM; }
static bool portSnowIsHeavy(void) { u16 kind = portSnowMode & 0xFF; return kind == 9 || kind == PORT_SNOW_STORM; }

static void setSnowReservedColors(void)
{
#ifdef PORT_FLAKES
    if (!gSnowActive) return;
    if (portSnowIsStorm())
    {
        // The storm brings its own colours up on the black screen, so nothing else has to. The
        // buffer is static: DMA_QUEUE keeps the pointer until the VBlank flush reads it.
        static u16 rising[sizeof(portSnowStormColors) / sizeof(portSnowStormColors[0])];
        for (u16 k = 0; k < sizeof(rising) / sizeof(rising[0]); k++)
            rising[k] = fadeColorFromBlack(portSnowStormColors[k], gSnowRise, PORT_SNOW_RISE);
        PAL_setColors(1, rising, sizeof(rising) / sizeof(rising[0]), DMA_QUEUE);
        gSnowPalUp = TRUE;
        return;
    }
    // Before the snow's colours are up, a black screen has no grains on it: they come up with the
    // picture's transition (gSnowPalUp). Once up, they stay, black screen or not.
    if (gScreenBlack && !gSnowPalUp) return;
    gSnowPalUp = TRUE;
    if (portSnowIsHeavy())
        PAL_setColors(1, portSnowHeavyColors, sizeof(portSnowHeavyColors) / sizeof(portSnowHeavyColors[0]), DMA_QUEUE);
    else
        PAL_setColors(1, portSnowColors, sizeof(portSnowColors) / sizeof(portSnowColors[0]), DMA_QUEUE);
#endif
}
#else
// 遠景雪の 3 色（PAL0 index1..3, 暗め。最大でも中）。gensnow.py の index1..3 と対応。
#define SNOW_COL1 0x404A58   // 遠景 暗
#define SNOW_COL2 0x606A78   // 遠景 中
#define SNOW_COL3 0xB0BCD0   // 遠景 中明（最大）
#define SNOW_COL4 0x96B9EB   // 中近景(MIDDLESNOW) "+"の腕
#define SNOW_COL5 0xD2E6FF   // 中近景(MIDDLESNOW) "+"の中心（明）
#define SNOW_COL6 0xE8F0FF   // 近景(大粒) の色（最明。TFB_SPRITE 時のみ使用）
static void setSnowReservedColors(void)
{
    if (!gSnowActive)
        return;
    PAL_setColor((PAL_TEXT * 16) + 1, fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL1), gSnowPalStep, SNOW_PAL_FULL));
    PAL_setColor((PAL_TEXT * 16) + 2, fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL2), gSnowPalStep, SNOW_PAL_FULL));
    PAL_setColor((PAL_TEXT * 16) + 3, fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL3), gSnowPalStep, SNOW_PAL_FULL));
    PAL_setColor((PAL_TEXT * 16) + 4, fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL4), gSnowPalStep, SNOW_PAL_FULL));
    PAL_setColor((PAL_TEXT * 16) + 5, fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL5), gSnowPalStep, SNOW_PAL_FULL));
    PAL_setColor((PAL_TEXT * 16) + 6, fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL6), gSnowPalStep, SNOW_PAL_FULL));
}
#endif

// ページごとの背景 index は script.h の NVL_PAGE_BG[] が持つ（シーン＝1 背景＝1〜2 ページ）。

// 背景はシナリオごとの BACK_W/BACK_H で上端から描く。SFC シナリオは 256x224 全面。
#define BG_MARGIN_X  0
#define BG_MARGIN_Y  0

// 背景フェードの長さ（片道のフレーム数）。NTSC 60fps で 24 ≒ 0.4 秒。
#define FADE_FRAMES 12             // 通常フェード（≒0.2秒）。以前の 24 から 2 倍速に
#define FAST_FADE_FRAMES 6         // 「速い」フェード（≒0.1秒）。FADEIN/FADEOUT FAST 用
#define SLOW_FADE_FRAMES 45        // 「少しゆっくり」フェード（≒0.75秒）。最後のゆっくり FADEOUT SLOW 用
#define VERY_SLOW_FADE_FRAMES 90   // 「とてもゆっくり」フェード（≒1.5秒）

// フェード色計算。MD は RGB 各 3bit ＝ 8 段しかなく、テンポラルディザも S/H も実機でちらつくため
// 使わない。代わりに案C＋A を offline で焼いた fade_lut（src/fade_lut.c, 背景非依存）を参照する:
//   ・案C: MD の DAC が概ね線形光なので、値スケールをガンマ（t^2.2）で配り知覚を均等化（暗端を細かく）。
//   ・案A: 各レベルで「色差（YCbCr クロマ重め）の最近傍」を選び、低輝度でも色相を保つ（灰へ崩れにくい）。
// エンジンは step/frames からレベル L を求めて LUT を引くだけ＝CPU 軽・ちらつき無し・VRAM 0。
static inline u16 fadeColorFromBlack(u16 c, u16 step, u16 frames)
{
    u16 L = (step * (FADE_LUT_LEVELS - 1) + (frames >> 1)) / frames;   // 0..N-1（四捨五入）
    u16 idx = ((c >> 1) & 7) | (((c >> 5) & 7) << 3) | (((c >> 9) & 7) << 6);
    return fade_lut[L][idx];
}

static inline u16 fadeColorToBlack(u16 c, u16 step, u16 frames)
{
    return fadeColorFromBlack(c, frames - step, frames);
}

static void setTextReservedColors(void)
{
    static const u16 text[3] = {CHOICE_COLOR, RGB24_TO_VDPCOLOR(0x000000), RGB24_TO_VDPCOLOR(0xFFFFFF)};
    if (gTextBright < 15)
    {
        // After a brightness fade: the text colors come back when the clear is done (doVBlankFrame).
        gTextRestore = TRUE;
        PAL_setColor(0, RGB24_TO_VDPCOLOR(0x000000));
#ifndef PORT_SOURCE_GLYPHS
        setSnowReservedColors();
#endif
        return;
    }
    PAL_setColor(0, RGB24_TO_VDPCOLOR(0x000000));                         // BG_A 透明/背景外
    PAL_setColor((PAL_TEXT * 16) + 13, CHOICE_COLOR);                      // 選んだ選択肢
    PAL_setColor((PAL_TEXT * 16) + 14, RGB24_TO_VDPCOLOR(0x000000));       // textfb 影
    PAL_setColor((PAL_TEXT * 16) + 15, RGB24_TO_VDPCOLOR(0xFFFFFF));       // textfb/VDP text 白
#ifndef PORT_SOURCE_GLYPHS
    setSnowReservedColors();
#endif
}

#ifdef NVL_OP_PORT_SIL_COLOR
// $103C-$103E: the BGR15 color that the people on the screen subtract, 0xFFFF for the default.
// A picture has one conversion, and only silhouettes use its reserved entries: those are replaced.
// The component subtracted least leads; the others fade as more of them is subtracted.
#define SIL_COLOR_DEFAULT 0xFFFF
#define INK_COUNT 3
// The 「終」 glyph of an ending is one sprite, and the snow owns the sprites from the first one, so
// while the glyph is up it takes the slot after the snow's and the snow's list links it on. Ending
// 11 is where this showed: its last scene snows, and the glyph went in under the snow's first
// sprite and was gone with the next rebuild (2026-12-02).
static bool gEndGlyph;
static u16 gSilColor = SIL_COLOR_DEFAULT;

static u16 silInk(u16 color, u16 k)
{
    static const u8 lead[INK_COUNT] = {73, 109, 146}, rest[INK_COUNT] = {0, 36, 73};
    u16 least = 31, result = 0;
    for (u16 c = 0; c < 3; c++)
        if (((color >> (5 * c)) & 31) < least) least = (color >> (5 * c)) & 31;
    for (u16 c = 0; c < 3; c++)
    {
        u16 s = (color >> (5 * c)) & 31;
        u16 value = s == least ? lead[k] : (u16)(rest[k] * (31 - (s > 10 ? s : 10))) / 21;
        result |= (value >> 5) << (1 + 4 * c);
    }
    return result;
}

// The picture's palette with the inks of its people. A palette of PAL0 without inks is left as it is.
// Whether the converter made the picture's inks and table for the colour (build_route_backgrounds:
// blood and the like): then the inks stay the picture's.
static bool inksMadeFor(u16 bg, u16 color)
{
    for (u16 k = back_burn_first[bg]; k < back_burn_first[bg + 1]; k++) if (back_burn_color[k] == color) return TRUE;
    return FALSE;
}
static const u16 (*bgPaletteInked(u16 bg))[16]
{
    static u16 inked[BG_PAL_COUNT][16];
    static u16 inkedBg = 0xFFFF, inkedColor;
    if (gSilColor == SIL_COLOR_DEFAULT || back_nsil[bg] != INK_COUNT || inksMadeFor(bg, gSilColor)) return back_pal[bg];
    if (inkedBg != bg || inkedColor != gSilColor)
    {
        memcpy(inked, back_pal[bg], sizeof(inked));
        for (u16 p = 0; p < BG_PAL_COUNT; p++)
        {
            u16 *entry = &inked[p][(p ? 16 : 13) - INK_COUNT];
            if (!p && !(entry[0] | entry[1] | entry[2])) continue;
            for (u16 k = 0; k < INK_COUNT; k++) entry[k] = silInk(gSilColor, k);
        }
        inkedBg = bg; inkedColor = gSilColor;
    }
    return (const u16 (*)[16])inked;
}
#else
#define bgPaletteInked(bg) back_pal[bg]
#endif

#ifdef PORT_MORPHS
// $103F: the source fades the pictures loaded after it in to a step of their colors (30 of 31
// normally, the MD's full colors; the snowy night 12 and 20). PORT_MORPH, after BG, gives the step
// of the next picture; the loader takes it, and every fade and palette of that picture uses the
// darkened colors (each component through port_morph_lut).
static u8 gMorphNext, gMorph;
static const u16 (*bgPalette(u16 bg))[16]
{
    const u16 (*base)[16] = bgPaletteInked(bg);
    if (!gMorph) return base;
    static u16 dark[BG_PAL_COUNT][16];
    static const u16 (*darkBase)[16];
    static u16 darkBg = 0xFFFF;
    static u8 darkMorph;
#ifdef NVL_OP_PORT_SIL_COLOR
    static u16 darkColor;
    if (darkColor != gSilColor) darkBg = 0xFFFF;
    darkColor = gSilColor;
#endif
    if (darkBg != bg || darkMorph != gMorph || darkBase != base)
    {
        const u8 *lut = port_morph_lut[gMorph];
        for (u16 p = 0; p < BG_PAL_COUNT; p++)
            for (u16 k = 0; k < 16; k++)
            {
                u16 c = base[p][k];
                dark[p][k] = lut[(c >> 1) & 7] << 1 | lut[(c >> 5) & 7] << 5 | lut[(c >> 9) & 7] << 9;
            }
        darkBg = bg; darkMorph = gMorph; darkBase = base;
    }
    return (const u16 (*)[16])dark;
}
#else
#define bgPalette(bg) bgPaletteInked(bg)
#endif

static bool queueHiddenBackgroundPalette(const u16 *colors)
{
    if (!gBgDisplayPaused) return FALSE;
    // CRAM writes can still leave dots with display disabled. Stage the last palette
    // requested by consecutive loads, ahead of any queued fade or effect colours.
    if (!gBgPendingPalette)
        gBgPendingPalette = DMA_allocateAndQueueDma(DMA_CRAM, 0, 64, 2);
    if (!gBgPendingPalette)
    {
        VDP_waitVInt();                // no queue space: perform the immediate write in VBlank
        return FALSE;
    }
    if (colors) memcpy(gBgPendingPalette, colors, 64 * sizeof(u16));
    else memset(gBgPendingPalette, 0, 64 * sizeof(u16));
    gBgPendingPalette[0] = 0;
    gBgPendingPalette[13] = textBrightColor(CHOICE_COLOR);
    gBgPendingPalette[14] = 0;
    gBgPendingPalette[15] = textBrightColor(RGB24_TO_VDPCOLOR(0xFFFFFF));
    if (gTextBright < 15) gTextRestore = TRUE;
    return TRUE;
}

static void setBackgroundPaletteInstant(u16 i)
{
    const u16 (*palette)[16] = bgPalette(i);
    shadowSet(FALSE);
    if (queueHiddenBackgroundPalette(palette[0]))
    {
        setSnowReservedColors();
        return;
    }
    PAL_setColors(1, &palette[0][1], 12, DMA);          // PAL0 index1..12 は背景用
    PAL_setColors(16, palette[1], 48, DMA);             // PAL1..3 は全 index を背景用
    setTextReservedColors();                            // PAL0 index0/13/14/15 は常に固定
#ifdef PORT_SOURCE_GLYPHS
    setSnowReservedColors();
#endif
}

static void setBackgroundPaletteBlack(void)
{
    shadowSet(FALSE);
    if (queueHiddenBackgroundPalette(NULL))
    {
#ifdef PORT_SOURCE_GLYPHS
        setSnowReservedColors();                 // the grains are the snow's own, not the picture's
#endif
        return;
    }
    // SGDK の palette_black は 16 色。48 色まとめて読むと PAL2/PAL3 が配列外＝ゴミ色になり、
    // タイル読み込み中（表示 ON のまま）に背景へゴミが出る。各パレット 16 色ずつ黒で埋める。
    PAL_setColors(1, palette_black, 12, DMA);    // PAL0 index1..12（0/13/14/15 は予約色）
    PAL_setColors(16, palette_black, 16, DMA);   // PAL1
    PAL_setColors(32, palette_black, 16, DMA);   // PAL2
    PAL_setColors(48, palette_black, 16, DMA);   // PAL3
    setTextReservedColors();
#ifdef PORT_SOURCE_GLYPHS
    setSnowReservedColors();                     // the grains are the snow's own, not the picture's
#endif
}

// 背景フェードはステップ駆動。非同期（":" 連結）時はテキストのタイプライタと並行して
// 1 フレームずつ進める。同期時はその場で完了まで回す。
static bool gFadeActive = FALSE;
static u16  gFadeBg = 0;                  // フェード対象の背景 index
static u16  gFadeStep = 0;                // 現在ステップ（0..gFadeFrames）
static u16  gFadeFrames = FADE_FRAMES;
static s16  gFadeDir = 1;                 // +1=黒から表示(IN) / -1=黒へ(OUT)
static bool gPortLuma = FALSE;
volatile u16 port_bgfade_events, port_bgfade_arg, port_bgfade_frames;
static bool gSourceFade = FALSE;
static u32 gSourceBgIssuedAt, gSourceFadeReadyAt;
static u16 gSourceNextLoadFrames = 0xFFFF;   // one command's load latency (PORT_BG_LATENCY)
// The source keeps the picture it is replacing on screen while it unpacks the next one and blanks
// only to write it: on the laser animation of $09:96CC B the screen went black six frames before
// each first palette step, the same for a picture of 46 tiles and one of 195 (ops
// compare_lockstep.py --probe scripts/mesen/fade_timing_trace.lua, 2026-12-04). The Mega Drive
// writes its own tiles faster, so it waits with the picture that is on screen and starts its
// transfer at that same moment. Without this, a run of background commands with nothing between
// them (an animation) showed only its last picture: every load blanked the screen at once.
#define PORT_SOURCE_BLANK_FRAMES 6
static u16 gFadeLoadWaiting = 0xFFFF;        // the picture whose transfer waits for that moment
static void loadBackgroundTilesHidden(u16 i);
static void bgFadeLoadNow(void)
{
    if (gFadeLoadWaiting == 0xFFFF) return;
    u16 i = gFadeLoadWaiting;
    gFadeLoadWaiting = 0xFFFF;
    loadBackgroundTilesHidden(i);
}
static u16 gSourceNextInputDelay = 0xFFFF;   // the next fade's first step from the last input (PORT_INPUT_DELAY)
static u16 gSourceFadeDelta, gSourceFadeMaximum;

static void configureSourceFade(u16 arg)
{
    u16 fromInput = gSourceNextInputDelay;
    gSourceNextInputDelay = 0xFFFF;
    gSourceFade = (arg & 0x4000) != 0;
    if (!gSourceFade) return;
    port_bgfade_arg = arg;
    if (gFadeDir < 0 && gScreenBlack) {
        port_bgfade_frames = 0;
        port_bgfade_events++;
        gFadeActive = FALSE;
        return;
    }
#ifdef NVL_PORT_SAVE
    u16 load = gSourceNextLoadFrames != 0xFFFF ? gSourceNextLoadFrames : PORT_BG_LOAD_FRAMES[gFadeBg];
    if (gFadeDir > 0) gSourceNextLoadFrames = 0xFFFF;
    gSourceFadeReadyAt = gFadeDir > 0 ? gSourceBgIssuedAt + load : vtimer + 4;
    // The source's script reaches the fade later than the MD after an input (page clear,
    // silhouettes, loading behind other work): no earlier than measured from the input.
    if (fromInput != 0xFFFF && (s32)(NVL_inputAt() + fromInput - gSourceFadeReadyAt) > 0)
        gSourceFadeReadyAt = NVL_inputAt() + fromInput;
#else
    gSourceFadeReadyAt = vtimer;
#endif
    // The step the source fades by: its table's own formula, or, for a speed past that table, the
    // word the source reads there, which the conversion carries (fade_steps.py, PORT_FADE_PAST).
#ifdef PORT_FADE_PAST
    gSourceFadeDelta = (arg & 0x2000) ? port_fade_past[arg & 127]
                                      : 32768UL / (1 + 6 * (127 - (arg & 127)));
#else
    gSourceFadeDelta = 32768UL / (1 + 6 * (127 - (arg & 127)));
#endif
    gSourceFadeMaximum = ((arg >> 7) & 31) << 10;
    gFadeMaxComp = fadeMaxComp(gFadeBg);
    // Source applies the first delta immediately. IN ends after crossing zero;
    // OUT ends upon reaching the maximum component of the source palette.
    u16 count = gFadeDir > 0 ? gSourceFadeMaximum / gSourceFadeDelta + 1
        : (gSourceFadeMaximum + gSourceFadeDelta - 1) / gSourceFadeDelta;
    gFadeFrames = count ? count - 1 : 0;
    port_bgfade_frames = count ? count : 1;
    port_bgfade_events++;
}

// Shadow mode (VDP register 12 bit 3) shows low-priority pixels at half brightness. In the
// dark part of a source fade, once every component of the picture is at most half of full,
// the shadow scale has twice the steps (BlastEM: 0 27 49 71 87 103 119 130 against 0 49 87
// 119), so the fade shows 2c - t, with t the source threshold in half steps, instead of
// c - t/2. The text area must be low priority for the picture under it to darken, so this
// needs a blank text area (TFB_quiet); the snow sprites go high priority meanwhile and keep
// their own fade. The register changes in the VBlank that sends the palette (doVBlankFrame).
#ifdef PORT_SOURCE_GLYPHS
static void portSnowShowSprites(void);
#endif

static u16 fadeMaxComp(u16 bg)
{
    u16 m = 0;
    for (u16 p = 0; p < BG_PAL_COUNT; p++)
        for (u16 k = 1; k < (p ? 16 : 13); k++)
        {
            u16 c = bgPalette(bg)[p][k];
            for (u16 shift = 1; shift <= 9; shift += 4)
                if (((c >> shift) & 7) > m) m = (c >> shift) & 7;
        }
    return m;
}

static bool shadowSet(bool on)
{
    if (on == gShadowWant) return on;
    if (on && !TFB_quiet(TRUE)) return FALSE;
    if (!on) TFB_quiet(FALSE);
    gShadowWant = on;
#ifdef PORT_SOURCE_GLYPHS
    gSnowHigh = on;
    if (gSnowActive && gSnowPlaneValid) portSnowShowSprites();
#endif
    return on;
}

static u16 sourceShadowColor(u16 color, u16 half)
{
    u16 result = 0;
    for (u16 shift = 1; shift <= 9; shift += 4)
    {
        s16 v = 2 * ((color >> shift) & 7) - half;
        result |= (v > 7 ? 7 : v < 0 ? 0 : v) << shift;
    }
    return result;
}

// The picture-effect fades ($103A 30, 34, 69) lower the master brightness in 15 even steps.
// Each component times brightness/15; in shadow mode (dark half) twice that, for twice the steps.
static bool gFadeBrightness = FALSE;
static u8 gBrightLevel[8];                  // component -> level at the current brightness
static u16 gBrightKey = 0xFFFF;             // brightness | shadow << 8 the table was made for
static void brightnessLevels(u16 brightness, bool shadow)
{
    u16 key = brightness | (shadow ? 0x100 : 0);
    if (key == gBrightKey) return;
    gBrightKey = key;
    for (u16 c = 0; c < 8; c++)
    {
        u16 v = (c * brightness * (shadow ? 2 : 1) + 7) / 15;
        gBrightLevel[c] = v > 7 ? 7 : v;
    }
}
static inline u16 brightnessColor(u16 color)
{
    return gBrightLevel[(color >> 1) & 7] << 1 | gBrightLevel[(color >> 5) & 7] << 5 | gBrightLevel[(color >> 9) & 7] << 9;
}
// A text color at gTextBright. The text and 「終」 have priority: shadow mode does not halve them.
static u16 textBrightColor(u16 color)
{
    if (gTextBright >= 15) return color;
    u16 result = 0;
    for (u16 shift = 1; shift <= 9; shift += 4)
        result |= ((((color >> shift) & 7) * gTextBright + 7) / 15) << shift;
    return result;
}

static u16 sourceFadeColor(u16 color)
{
    u32 elapsed = (u32)(gFadeStep + 1) * gSourceFadeDelta;
    s32 threshold = gFadeDir > 0 ? (s32)gSourceFadeMaximum - elapsed : elapsed;
    if (threshold < 0) threshold = 0;
    // Keep the tuned MD palette, but subtract the source threshold instead
    // of multiplying every channel by the same brightness ratio.
    u16 loss = ((u32)threshold * 7 + 15872) / 31744;
    u16 result = 0;
    for (u16 shift = 1; shift <= 9; shift += 4) {
        u16 component = (color >> shift) & 7;
        result |= (component > loss ? component - loss : 0) << shift;
    }
    if (gFadeDir < 0 && gFadeStep >= gFadeFrames) return 0;
    return result;
}
/* Screen-black state is declared beside the fade state above. */         // FADEOUT 完了で TRUE / 背景表示(FADEIN/CUT)で FALSE。

#ifdef NVL_OP_PORT_RED
static bool gRedScreen = FALSE;     // picture effect $0E's red screen is up until the next picture
static u16 gRedPal[BG_PAL_COUNT][16];
#define FADE_PAL(bg) (gRedScreen ? (const u16 (*)[16])gRedPal : bgPalette(bg))
#else
#define FADE_PAL(bg) bgPalette(bg)
#endif

// Picture effect $01 ($03:C2F6): a colour's tone, as on an old photograph. $03:C321 finds its entry
// in the source's table from the 5-bit components, (5R + 10G + 2B) >> 4, and $5F:E9DC gives the
// tone: warm browns, not greys (converter/common/luma_tone.py). The MD's levels stand in for the
// source's components (port_luma_levels: the console's output in 5 bits). A colour near white that
// its levels put past the table's last tone keeps that tone: the source's black past it is reached by
// none of the effect's pictures (port_route checks).
#ifdef PORT_LUMA_TONE
static u16 portLuma(u16 color)
{
    u16 entry = (5 * port_luma_levels[(color >> 1) & 7] + 10 * port_luma_levels[(color >> 5) & 7]
                 + 2 * port_luma_levels[(color >> 9) & 7]) >> 4;
    return port_luma_colors[entry > PORT_LUMA_LAST ? PORT_LUMA_LAST : entry];
}
#else
#define portLuma(color) (color)     // no page has the effect, so gPortLuma is never set
#endif
// The text's colours in PAL0: the effect leaves them, as the source leaves its first eight ($03:C305).
#define LUMA_TEXT_FIRST 13

// 現在ステップのパレットを適用（VBlank は呼び側）。
// CRAM 更新はすべて DMA_QUEUE で積み、呼び側の SYS_doVBlankProcess() が VBlank 中に転送する。
// （以前は即時 DMA／PAL_setColor をアクティブ表示の先頭で行い、画面上部の走査線に色ドットの
//   ちらつきが出ていた＝CRAM 書き込みの VBlank 違反）。static バッファは flush 時まで生存させる。
static void bgFadeApply(void)
{
    bgFadeLoadNow();                      // 待たせていた転送は、最初のステップより前に済ませる
    static u16 pal0[16];
    static u16 pal123[48];
    u16 i = gFadeBg, step = gFadeStep, fr = gFadeFrames ? gFadeFrames : 1;
    const u16 (*palette)[16] = FADE_PAL(i);
    gFadeAppliedStep = step;
    bool shadow = FALSE;
    u16 half = 0;
    if (gSourceFade)
    {
        u32 elapsed = (u32)(gFadeStep + 1) * gSourceFadeDelta;
        s32 threshold = gFadeDir > 0 ? (s32)gSourceFadeMaximum - elapsed : elapsed;
        if (threshold < 0) threshold = 0;
        half = ((u32)threshold * 14 + 15872) / 31744;
        // The last step is drawn in normal mode: full or black, the same in both.
        shadow = gFadeStep < gFadeFrames && !gShadowForbid && !gPortLuma && 2 * gFadeMaxComp <= 7 + half;
#ifdef NVL_PORT_SAVE
        if (port_credits) shadow = FALSE;
#endif
    }
    u16 bright = 15;
    if (!gSourceFade && gFadeBrightness)
    {
        bright = ((gFadeDir > 0 ? step : fr - step) * 15 + fr / 2) / fr;
        if (gFadeDir < 0) { gTextBright = bright; gTextRestore = FALSE; }
        shadow = gFadeStep < gFadeFrames && !gShadowForbid && !gPortLuma && 2 * bright <= 15;
#ifdef NVL_PORT_SAVE
        if (port_credits) shadow = FALSE;
#endif
    }
    shadow = shadowSet(shadow);
    if (!gSourceFade && gFadeBrightness)
    {
        // The palette changes only when the brightness step does (every few frames).
        u16 key = bright | (shadow ? 0x100 : 0);
        if (key == gBrightKey && gFadeStep > 0 && gFadeStep < gFadeFrames) return;
        brightnessLevels(bright, shadow);
    }
#define FADE_COLOR(c) (shadow ? sourceShadowColor((c), half) : sourceFadeColor(c))
#define OTHER_COLOR(c) (gFadeBrightness ? brightnessColor(c) : (gFadeDir > 0) \
    ? fadeColorFromBlack((c), step, fr) : fadeColorToBlack((c), step, fr))
#ifndef PORT_SOURCE_GLYPHS
    if (gSnowActive && gFadeDir < 0)
        gSnowPalStep = ((fr - step) * SNOW_PAL_FULL) / fr;
#endif
    // PAL0: 0=黒(予約) / 1..12=背景フェード / 13=選択肢 / 14=影(黒) / 15=白（固定）
    pal0[0]  = RGB24_TO_VDPCOLOR(0x000000);
    for (u16 k = 0; k < 12; k++)
        pal0[1 + k] = gSourceFade ? FADE_COLOR(palette[0][1 + k]) : OTHER_COLOR(palette[0][1 + k]);
    pal0[13] = textBrightColor(CHOICE_COLOR);
    pal0[14] = RGB24_TO_VDPCOLOR(0x000000);
    pal0[15] = textBrightColor(RGB24_TO_VDPCOLOR(0xFFFFFF));
    // 雪（PAL0 index1..5）はフェードの減光段に合わせて上書き（setSnowReservedColors と同色）。
    if (gSnowActive)
    {
#if defined(PORT_SOURCE_GLYPHS) && defined(PORT_FLAKES)
        // Up with the transition that shows the picture under them, and their own from then on:
        // the fade-out after that leaves the grains falling over the black screen (gSnowPalUp).
        // The storm's colours are its own and come up on their own (gSnowRise), so a fade here
        // does not hold them down.
        bool storm = portSnowIsStorm();
        u16 visible = storm ? (gSnowRise * fr + PORT_SNOW_RISE / 2) / PORT_SNOW_RISE
            : gSnowPalUp ? fr
            : gFadeFrames ? (gFadeDir > 0 ? step : fr - step) : (gFadeDir > 0 ? fr : 0);
        bool heavy = portSnowIsHeavy();
        for (u16 k = 0; k < sizeof(portSnowColors) / sizeof(portSnowColors[0]); k++) {
            u16 index = heavy ? (1 << (k + 1)) - 1 : k + 1;
            u16 shade = storm ? portSnowStormColors[(1 << (k + 1)) - 2] : portSnowColors[k];
            pal0[index] = fadeColorFromBlack(shade, visible, fr);
        }
#elif !defined(PORT_SOURCE_GLYPHS)
        pal0[1] = fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL1), gSnowPalStep, SNOW_PAL_FULL);
        pal0[2] = fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL2), gSnowPalStep, SNOW_PAL_FULL);
        pal0[3] = fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL3), gSnowPalStep, SNOW_PAL_FULL);
        pal0[4] = fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL4), gSnowPalStep, SNOW_PAL_FULL);
        pal0[5] = fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL5), gSnowPalStep, SNOW_PAL_FULL);
        pal0[6] = fadeColorFromBlack(RGB24_TO_VDPCOLOR(SNOW_COL6), gSnowPalStep, SNOW_PAL_FULL);
#endif
    }
    for (u16 p = 1; p < BG_PAL_COUNT; p++)
        for (u16 k = 0; k < 16; k++)
            pal123[(p - 1) * 16 + k] = gSourceFade ? FADE_COLOR(palette[p][k]) : OTHER_COLOR(palette[p][k]);
    if (gPortLuma)
    {
        for (u16 k = 0; k < LUMA_TEXT_FIRST; k++) pal0[k] = portLuma(pal0[k]);
        for (u16 k = 0; k < 48; k++) pal123[k] = portLuma(pal123[k]);
    }
    PAL_setColors(0,  pal0,   16, DMA_QUEUE);
    PAL_setColors(16, pal123, 48, DMA_QUEUE);
#undef FADE_COLOR
#undef OTHER_COLOR
}

// Leave shadow mode now: send the step last drawn again in normal mode (it reaches CRAM in
// the same VBlank as the register change). For text that appeared during the fade.
static void shadowAbort(void)
{
    if (!gShadowWant) return;
    u16 saved = gFadeStep;
    gFadeStep = gFadeAppliedStep;
    gShadowForbid = TRUE;
    bgFadeApply();
    gShadowForbid = FALSE;
    gFadeStep = saved;
}

// 進行中フェードを 1 フレーム適用。完了で gFadeActive=FALSE。
static void bgFadeTick(void)
{
    if (!gFadeActive) return;
    if (gSourceFade && vtimer < gSourceFadeReadyAt)
    {
        // Blank and write the picture where the source does, PORT_SOURCE_BLANK_FRAMES before its
        // first step; until then the picture it replaces stays on screen, as on the source.
        if (gFadeLoadWaiting != 0xFFFF && (s32)(gSourceFadeReadyAt - vtimer) <= PORT_SOURCE_BLANK_FRAMES)
            bgFadeLoadNow();
        return;
    }
#if PORT_OVERLAYS
    // Service $2C's flag ($091A.2) is read by the source's transition ($01:D18F), so the overlay
    // comes up with the picture the transition is showing - including one whose transition had
    // already started when the service ran, as on the television way (BGTRANS, then $2C).
    if (gOverlayLater && !gOverlayOn && gFadeDir > 0) { gOverlayOn = 1; overlayShow(1); }
#endif
    bgFadeApply();
    if (gFadeStep >= gFadeFrames)
    {
        gFadeActive = FALSE; gScreenBlack = (gFadeDir < 0);
#ifdef PORT_SOURCE_GLYPHS
        if (gSnowActive && gFadeDir > 0) gSnowPalUp = TRUE;   // the grains came up with the picture
#endif
        return;
    }
    gFadeStep++;
}

static void updateSfxAdvanceBlock(void);

static void novelFastForwardYield(void)
{
    if (!gSnowActive && !gFadeActive)
        return;
    updateSfxAdvanceBlock();
    bgFadeTick();
    snowTick(TRUE);
    doVBlankFrame();
}

// 同期フェード: 完了まで毎フレーム回す。
static void bgFadeRun(void)
{
    while (gFadeActive) { bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
}

// While the staff roll runs, the source keeps scrolling during a background load.
// Write a few rows per frame instead (the palette is black meanwhile).
#define BG_ROWS_PER_FRAME 4
static void loadYield(bool yield, u16 row)
{
    if (yield && (row % BG_ROWS_PER_FRAME) == BG_ROWS_PER_FRAME - 1) { snowTick(FALSE); doVBlankFrame(); }
}

// 背景のタイル・マップと、その背景に焼く人物のマスクは、セガのマッパーの切り替え窓
// （$380000〜$3FFFFF、$A130FF）に背景ごとのページとして置く（scripts/rom_banks.py）。
// 本文・音のページ末尾を使う漢字や演出の表も、この窓で CPU が読む。音の窓は替えず、窓からの DMA もしない。
// 標準マッパーでは SRAM を閉じるとカートリッジがこの窓を戻す。
// Extended-SSF では SRAM に別の窓を使うので、この窓は隠れない。
static u8 gBankPage = BANK_NONE;     // 起動のたびに忘れるので、最初の選択で必ず書く
static void bankForgetPage(void) { gBankPage = BANK_NONE; }   // 起動のたびに呼ぶ（pcmForgetPages と同じ理由）
volatile u16 port_bank_miss;          // 窓にないマスクを焼こうとした回数（検証用。0 のはず）
// いま解釈している命令の位置（圧縮前の語単位の下位16ビット）。進まなくなった実行が
// どこで止まっているかを外から読めるようにするためだけのもの（scripts/play_route.py）。
volatile u16 port_pc;
static void bankSelect(u8 bank)
{
    // A page kept in the fixed area (rom_banks.keep_fixed) is read there, with no window.
    if (bank == gBankPage || bank == BANK_FIXED) return;
#ifdef PORT_EVERDRIVE_SSF
    *(vu16 *)(BANK_REGISTER - 1) = bank; // CTRL7 requires a word write.
#else
    *(vu8 *)BANK_REGISTER = bank;
#endif
    gBankPage = bank;
}
// The blades and the iris read the picture's patterns by tile number, as do the loads that give each
// cell its own. rom_banks.compressed_pictures keeps every picture they can meet plain; stop if one is not.
static void plainTiles(u16 i)
{
    if (back_tile_chunks[i]) SYS_die("A compressed picture's tiles are read by number");
}
// 名前入力の漢字表も窓に置く（profile.c）。窓の持ち主はここだけにして、選んだページの記憶とずれないようにする。
void PRF_selectBank(u8 bank) { bankSelect(bank); }

// 背景タイル/マップを VRAM へ転送する。背景パレットを黒にしてから読み込むので、途中の状態は見えない。
// 本文も雪も出ていなければ、転送のあいだ表示をオフにして VRAM の帯域を使い切る。
// 本文や雪が出ているときは表示を保つ（オフにすると本文が一瞬消えてちらつく）。
// タイルの一括 DMA は Z80 の ROM 読み出しを妨げるため、CPU で書き込む。
// 表示をオフにした場合は出口で必ず再 ON する（背景パレットは黒のまま戻す）。
#if BACK_LENSES
// The flashback lens ($103A $0B, $37). The source subtracts an overlay from the picture; here the
// pixels of the picture's one conversion take darker colors of their own palette as they are
// loaded (converter/md/background_lens.py). Everything that reads the picture's tiles goes
// through the lens, so people are burned on, and restored to, the darkened picture. The colour
// tables are in the picture's page; the cells and masks are shared in the fixed area.
#define LENS_TABLE_BYTES (4 * 256)           // per pixel of a byte
static u16 gLensNext;                        // PORT_LENS of the next load; BG takes it off
static const u16 *gLensCells;                // the loaded picture's lens, NULL without one
static const u8 (*gLensMasks)[32];
static const u8 *gLensTables;

static void lensSelect(u16 bg)
{
    gLensCells = NULL;
    if (!gLensNext || back_lens_bg[gLensNext - 1] != bg) return;   // or a screen outside the story
    gLensTables = back_lens_data[gLensNext - 1];
    gLensCells = back_lens_cells[gLensNext - 1];
    gLensMasks = (const u8 (*)[32])(gLensCells + BACK_W * BACK_H);
}

static inline bool lensChanges(u16 cell) { return gLensCells && gLensCells[cell]; }

// A byte is two pixels and its mask byte their states, swapped: the left pixel's index is
// color << 4 | state, the right one's state << 4 | color, both without a shift.
#define LENS_BYTE()                                                         \
    {                                                                       \
        u8 m = *mask++, v = *src++;                                         \
        if (m) { u8 x = (v ^ m) & 15; v = left[(u8)(v ^ x)] | right[(u8)(m ^ x)]; } \
        *out++ = v;                                                         \
    }

static void lensBytes(const u8 *src, const u8 *mask, u16 palette, u8 *out, u16 rows)
{
    const u8 *left = gLensTables + palette * 256, *right = left + LENS_TABLE_BYTES;
    do { LENS_BYTE() LENS_BYTE() LENS_BYTE() LENS_BYTE() } while (--rows);
}
#undef LENS_BYTE

// Row r of a cell's picture tile (map word: its palette) under the lens.
static u32 lensRow(u16 cell, u16 word, u16 r, u32 pixels)
{
    if (!lensChanges(cell)) return pixels;
    u16 at = gLensCells[cell];
    if (at == LENS_CELL_BLACK) return 0;
    u32 out;
    lensBytes((const u8 *)&pixels, gLensMasks[at - 1] + 4 * r, word >> 13, (u8 *)&out, 1);
    return out;
}

static void loadYield(bool yield, u16 row);

// The picture under its lens, a VRAM tile per cell. It must be in before the source's fade
// starts (17 frames or more after the command in the lens scenes: docs/runtime.md), so it goes
// straight to the data port.
static void __attribute__((optimize("O2"))) lensLoad(u16 i, const u32 *src, bool yield)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT, *data = (vu32 *)VDP_DATA_PORT;
    const u16 *cells = gLensCells, *words = back_map[i];
    u16 map[BACK_W];
    u32 tile[8];
    VDP_setAutoInc(2);
    for (u16 y = 0; y < BACK_H; y++)
    {
        u16 first = y * BACK_W;
        *ctrl = VDP_WRITE_VRAM_ADDR((u32)(TILE_USER_INDEX + first) * 32);
        for (u16 x = 0; x < BACK_W; x++)
        {
            u16 word = *words++, at = *cells++;
            const u32 *from = src + (word & 0x07FF) * 8;
            map[x] = (word & 0xF800) | (first + x);
            if (at == LENS_CELL_BLACK)
            {
                *data = 0; *data = 0; *data = 0; *data = 0;
                *data = 0; *data = 0; *data = 0; *data = 0;
                continue;
            }
            if (at)
            {
                lensBytes((const u8 *)from, gLensMasks[at - 1], word >> 13, (u8 *)tile, 8);
                from = tile;
            }
            *data = *from++; *data = *from++; *data = *from++; *data = *from++;
            *data = *from++; *data = *from++; *data = *from++; *data = *from++;
        }
        VDP_setTileMapDataRectEx(BG_B, map, TILE_USER_INDEX,
                                 BG_MARGIN_X, BG_MARGIN_Y + y, BACK_W, 1, BACK_W, CPU);
        VDP_setAutoInc(2);
        loadYield(yield, y);
    }
}
#else
#define lensChanges(cell) FALSE
#define lensRow(cell, word, r, pixels) (pixels)
#endif
// The loops that redraw people run within a frame's time; without a lens they must not pay for it.
#if BACK_LENSES
#define LENS_OF_PICTURE gLensCells
#else
#define LENS_OF_PICTURE ((const u16 *)NULL)
#endif

static void loadBackgroundTilesHidden(u16 i)
{
    gFadeLoadWaiting = 0xFFFF;                // この転送が、待たせていたものに取って代わる
    burnSync();                               // a queued burn must not land on the next picture
#ifdef PORT_IRIS
    irisStop();                               // a new picture ends an iris
#endif
#if SIL_COUNT > 0
    gBurnSig = 0xFFFFFFFF;                    // its cells are the plain picture again
#endif
    bool yield = CRD_isActive();
    // Not while the text's clear is still being sent: the old text would show again when the
    // display comes back (after the blades close, the clear and the next picture come together).
    bool blank = TFB_isBlank() && !TFB_isClearing() && !gSnowActive && !yield;
    if (blank && VDP_isEnable())
    {
        VDP_setEnable(FALSE);   // 表示オフ＝VRAM 全帯域。以後の DMA/CPU 書き込みが最速
        gBgDisplayPaused = TRUE;
    }
    setBackgroundPaletteBlack();   // 黒で戻す（FADEIN は黒から溶明、CUT/SILHOUETTE はこの後実色へ）
#ifdef PORT_MORPHS
    gMorph = gMorphNext;           // $103F: this picture's step (screens outside the story have none)
    gMorphNext = 0;
#endif
#ifdef NVL_OP_PORT_RED
    gRedScreen = FALSE;
#endif
#ifdef PORT_NOISES
    gNoiseOn = FALSE;                 // the next picture takes the noise's tiles
#endif
    // 旧タイルマップを空タイル(0)へクリア（旧 PAL0 セルが新タイルの index15＝予約白を拾う一瞬を防ぐ）。
    // 32x32 plane 全体を戻す（Exodus の巻き戻り行対策）。
    VDP_fillTileMapRect(BG_B, 0, 0, 0, 32, 32);
    bankSelect(back_bank[i]);
    const u32 *src = (const u32 *)back_tile_data[i];
#ifdef BACK_PACKED_TILES
    bool ownTiles = back_nsil[i] != 0;
#if PORT_CURTAIN_BG != 0xFFFF
    curtainHide();
    if (i == PORT_CURTAIN_BG) ownTiles = TRUE;
#endif
#if PORT_OVERLAYS
    gBlinkActive = FALSE;             // the picture that is loading takes the cells over
    gBlinkFrames = 0;
    gOverlayBg = i;
    gOverlayPair = overlayOf(i);
    gOverlayState = 0;
    gOverlayAlone = FALSE;            // this load writes the whole map and the palette again
#endif
#ifdef PORT_STATIC_TILES
    staticStop();                     // ... and the static's tiles with it
#endif
#if PORT_OVERLAYS
    if (gOverlayPair != 0xFFFF) ownTiles = TRUE;
#endif
#if BACK_LENSES
    lensSelect(i);
    if (gLensCells) ownTiles = TRUE;
#endif
    gBgOwnTiles = ownTiles;
    if (ownTiles) plainTiles(i);
#if BACK_LENSES
    if (gLensCells) lensLoad(i, src, yield);
    else
#endif
    if (ownTiles)
    {
        // Each cell needs its own VRAM pattern for in-place silhouette or curtain writes.
        // Keep the shared source patterns in ROM and expand one row at a time.
        u32 tiles[BACK_W * 8];
        u16 map[BACK_W];
        for (u16 y = 0; y < BACK_H; y++)
        {
            u16 first = y * BACK_W;
            for (u16 x = 0; x < BACK_W; x++)
            {
                u16 word = back_map[i][first + x];
                const u32 *pattern = src + (word & 0x07FF) * 8;
                for (u16 row = 0; row < 8; row++) tiles[x * 8 + row] = pattern[row];
                map[x] = (word & 0xF800) | (first + x);
            }
            VDP_loadTileData(tiles, TILE_USER_INDEX + first, BACK_W, CPU);
            VDP_setTileMapDataRectEx(BG_B, map, TILE_USER_INDEX,
                                     BG_MARGIN_X, BG_MARGIN_Y + y, BACK_W, 1, BACK_W, CPU);
            loadYield(yield, y);
        }
    }
    else
#endif
    if (back_tile_chunks[i])
    {
        // A picture the runtime only loads keeps its patterns as LZ4W blocks of BACK_CHUNK_TILES
        // tiles (rom_banks.compress_tiles: the blocks' u16 offsets, then the blocks). Each is unpacked
        // into this buffer on the stack (the heap has no room) and sent, a row's worth at a time.
        union { u32 tiles[BACK_CHUNK_TILES * 8]; u16 map[BACK_W * BACK_H / 2]; } buf;
        const u8 *blocks = back_tile_data[i];
        for (u16 k = 0, first = 0; k < back_tile_chunks[i]; k++, first += BACK_CHUNK_TILES)
        {
            u16 count = back_numtiles[i] - first < BACK_CHUNK_TILES ? back_numtiles[i] - first : BACK_CHUNK_TILES;
            lz4w_unpack(blocks + ((const u16 *)blocks)[k], (u8 *)buf.tiles);
            VDP_loadTileData(buf.tiles, TILE_USER_INDEX + first, count, CPU);
            loadYield(yield, k);
        }
        const u16 *map = back_map[i];
        if (back_map_packed[i])
        {
            // CPU writes are synchronous. Reuse the same 1 KiB for the two map halves, in turn.
            for (u16 half = 0; half < 2; half++)
            {
                lz4w_unpack((const u8 *)map + map[half], (u8 *)buf.map);
                u16 word = 0;
                for (u16 k = 0; k < BACK_W * BACK_H / 2; k++) buf.map[k] = (word += buf.map[k]);
                VDP_setTileMapDataRectEx(BG_B, buf.map, TILE_USER_INDEX,
                                         BG_MARGIN_X, BG_MARGIN_Y + half * (BACK_H / 2), BACK_W, BACK_H / 2, BACK_W, CPU);
            }
        }
        else VDP_setTileMapDataRectEx(BG_B, map, TILE_USER_INDEX,
                                      BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H, BACK_W, CPU);
    }
    else
    {
        if (yield)
        {
            for (u16 first = 0, row = 0; first < back_numtiles[i]; first += BACK_W, row++)
            {
                u16 count = back_numtiles[i] - first < BACK_W ? back_numtiles[i] - first : BACK_W;
                VDP_loadTileData(src + first * 8, TILE_USER_INDEX + first, count, CPU);
                loadYield(TRUE, row);
            }
        }
        else VDP_loadTileData(src, TILE_USER_INDEX, back_numtiles[i], CPU);
        VDP_setTileMapDataRectEx(BG_B, back_map[i], TILE_USER_INDEX,
                                 BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H, BACK_W, CPU);
    }
#ifdef PORT_BLADES
    bladesArm(i);                     // $14: the picture stays hidden until the blades open it
#endif
#ifdef NVL_OP_PORT_SLIT
    slitArm();                        // $17: and until it opens from the middle
#endif
#if defined(NVL_OP_PORT_BAND) && defined(PORT_BAND_CLOSE_STEPS)
    bandArm();                        // $1B: and until it opens from a line across it
#endif
#ifdef PORT_IRIS
    irisArm(i);                       // $0D: and until the iris opens it
#endif
#if PORT_OVERLAYS
    // Service $11 turns BG2 on before the picture that goes under it loads, so the overlay comes
    // up with it (the source has it on screen as the picture fades in), and service $2C's flag
    // turns it on for every picture that loads from then on ($01:D18F reads $091A.2).
    // $1037 arms it for one picture only ($0916, taken and cleared at $00:AB17), so the load after
    // that one drops it, as the source's $01:CF54 takes BG2 down at every load.
    if (gOverlayOnce) { gOverlayOn = 0; gOverlayOnce = FALSE; }
    if (gOverlayNext) { gOverlayOn = 1; gOverlayOnce = TRUE; gOverlayNext = 0; gOverlayArmed = 0xFFFF; }
    if (gOverlayLater) gOverlayOn = 1;
    if (gOverlayOn) overlayShow(1);
#endif
}

// フェードイン開始（黒からタイルを隠して読み込み、溶明をステップ駆動で開始）。
// wait: 黒にするのも転送も、原典が暗転する所（PORT_SOURCE_BLANK_FRAMES 前）まで待つ。
static void bgFadeArmIn(u16 i, u16 frames, bool wait)
{
    shadowAbort();
    gSourceFade = FALSE;
    if (wait) gFadeLoadWaiting = i;
    else loadBackgroundTilesHidden(i);     // 黒のまま転送。ここから FADEIN で溶明する
    gFadeBg = i; gFadeStep = 0; gFadeFrames = frames; gFadeDir = 1; gFadeActive = TRUE;
    gFadeBrightness = FALSE;
}
static void bgFadeStartIn(u16 i, u16 frames) { bgFadeArmIn(i, frames, FALSE); }

// A picture that keeps the shared patterns is written quickly enough to wait for the source's
// blank. One that needs its own pattern in every cell (people burned into it, a lens, the curtain,
// the blink), or that writes a few rows a frame under the staff roll, takes longer than the blank,
// so it is written as soon as the command arrives, as before.
static bool bgLoadIsShort(u16 i)
{
    if (back_nsil[i] || CRD_isActive()) return FALSE;
#if PORT_CURTAIN_BG != 0xFFFF
    if (i == PORT_CURTAIN_BG) return FALSE;
#endif
#if PORT_OVERLAYS
    if (overlayOf(i) != 0xFFFF) return FALSE;
#endif
#if BACK_LENSES
    if (gLensNext) return FALSE;
#endif
    return TRUE;
}
// フェードアウト開始（現在背景を黒へ）。
static void bgFadeStartOut(u16 i, u16 frames)
{
    shadowAbort();
    gSourceFade = FALSE;
    gFadeBg = i; gFadeStep = 0; gFadeFrames = frames; gFadeDir = -1; gFadeActive = TRUE;
    gFadeBrightness = FALSE;
}

// 瞬時切替（CUT）。黒にしてタイル差し替え（見えない）→ 一気に実パレットへ。テキストは消えない。
static void setBackgroundInstant(u16 i)
{
    loadBackgroundTilesHidden(i);     // 黒のまま転送
    setBackgroundPaletteInstant(i);   // 実パレットへ＝瞬時切替
    gFadeActive = FALSE;
}

// BGM は MIDI 由来の FM+PSG 曲を XGM2 ドライバでシーンに応じてループ再生する。
//   各曲は vendor/midi2vgm/scripts/genvgm.py が MIDI→VGM(FM+PSG) 化し、rescomp(XGM2) で変換。
//   FM6/PCM ドラム等の音作りは genvgm の変換時調整（adjustments.txt）で行い、エンジンは曲 id だけ扱う。
//   XGM2 は FM/PSG の音量フェード（XGM2_fadeOut/fadeIn）に対応。ループは setLoopNumber(-1)。
//   BGM の id は MIDI ファイルの prefix 番号そのもの（gennovel.py が "BGM 07"/"BGM 名前" を
//   prefix→id に解決）。resources.res は bgmNN（NN=prefix）で定義。シナリオ間で id 体系を共有する。
static const u8 *bgmTrackById(u16 id)
{
    switch (id)
    {
#ifdef PORT_BGM_CASES
        PORT_BGM_CASES
        default: return PORT_BGM_DEFAULT;
#else
        case 1:  return bgm01;   // タイトル
        case 2:  return bgm02;   // 導入
        case 3:  return bgm03;   // 到着（ゲレンデ）
        case 4:  return bgm04;   // はしゃぐ
        case 5:  return bgm05;   // 大往生
        case 7:  return bgm07;   // 夕食・朝（ペンション）
        case 9:  return bgm09;   // 遅れてきた客
        case 10: return bgm10;   // 夜・悪夢
        case 12: return bgm12;   // 夜・変な場面
        case 14: return bgm14;   // 夜・疑心暗鬼
        case 17: return bgm17;   // ノート・ひとつの推理
        case 22: return bgm22;   // 夜・解決
        case 28: return bgm28;   // 遠い日の幻影
        case 29: return bgm29;   // 琥珀色の三日月
        default: return bgm07;   // 既定（ペンション）
#endif
    }
}

static u16 curBgmId = 0xFFFF;
static u32 portBgmStartedAt;          // vtimer when the current song started (portWaitBgm)
static void playBgm(u16 id)
{
    if (id == curBgmId)
        return;                     // 同じ曲 → 継続
#ifdef PORT_BGM_CASES
    // A replaced song must not inherit the previous fade stop action.
    port_bgm_fade_active = 0;
    portBgmLevel = 128;
#endif
    curBgmId = id;
    XGM2_setFMVolume(100);          // フェードアウトで下げた音量を最大へ戻す
    XGM2_setPSGVolume(100);
    XGM2_play(bgmTrackById(id));
    portBgmStartedAt = vtimer;
}

#ifdef PORT_BGM_SECTION_COUNT
// A song in parts (data/audio/early-solution-music.json "sections"): its intro repeats until
// $1047 [control, song], and the next part starts where the intro's pass that is playing ends.
static u16 portBgmSectionSong = 0xFFFF, portBgmSectionFrom;
static u32 portBgmSectionAt;
static void portBgmSection(u16 index)
{
    const PortBgmSection *section = &port_bgm_sections[index];
    u32 elapsed = vtimer - portBgmStartedAt, at = section->first;
    while (at <= elapsed) at += section->period;
    portBgmSectionSong = section->song;
    portBgmSectionFrom = curBgmId;
    portBgmSectionAt = portBgmStartedAt + at;
}
static void portBgmSectionTick(void)
{
    if (portBgmSectionSong == 0xFFFF) return;
    if (curBgmId != portBgmSectionFrom) { portBgmSectionSong = 0xFFFF; return; }   // stopped or replaced
    if ((s32)(vtimer - portBgmSectionAt) < 0) return;
    u16 song = portBgmSectionSong;
    portBgmSectionSong = 0xFFFF;
    playBgm(song);
}
#endif

#ifdef NVL_OP_PORT_BGM_WAIT
// $1046 on a song (data/audio/early-solution-music.json "bgm_markers"): the source waits for the
// sequence's marker while the song goes on. Wait until the song has played as long.
static void portWaitBgm(u16 frames)
{
    while (curBgmId != 0xFFFF && vtimer - portBgmStartedAt < frames)
    {
        bgFadeTick(); snowTick(FALSE); doVBlankFrame();
    }
}
#endif

#ifdef NVL_OP_PORT_BGM_FADE_WAIT
// $1046 on a song whose sequence has no marker ($E1): the source's wait ends when the sound stops,
// and what stops such a song is the $1044 fade-out before it. Wait until that fade has run out,
// however long the pages between the two commands took - the source waits for the same thing.
static void portWaitBgmFade(void)
{
    while (port_bgm_fade_active && portBgmStopAtEnd)
    {
        bgFadeTick(); snowTick(FALSE); doVBlankFrame();
    }
}
#endif

// ---- デバッグ表示（START で ON/OFF） ----
//   BG_B の最下部 2 行を PAL0 の黒地/白文字タイルへ丸ごと差し替える。
//   背景は全セル固有タイルなので、OFF 時は ROM から元タイルを戻せる。
static u16 curBg = 0;                // 現在の背景 index（デバッグ表示用）
// 現在焼き込み中のシルエット「集合」。SILHOUETTE で差し替え、SL +（ADD）で追加重ね合わせ。
//   再合成は旧集合∪新集合を 1 パスで描く（旧のみセルは元背景へ／重なりは合成。ちらつかない）。
//   背景を表示し直す（FADEIN/CUT）と焼き込みは消えるので集合を空にする。
#define SIL_MAX_ACTIVE 6
#define SIL_ADD_FLAG   0x8000        // arg ビット: 追加重ね合わせ（差し替えない）
#define SIL_DEFER_FLAG 0x4000        // arg ビット: まだ合成しない（同一指定の後続あり）。最後の 1 つで一括適用
#define SIL_ID_MASK    0x3FFF
// A mask row (bit 7 = left pixel) as the pixels' nibbles of a tile row (the people's blinds and
// band, the blades' table).
#define NIB1(b) ((((b) & 0x80) ? 0xF0000000UL : 0) | (((b) & 0x40) ? 0x0F000000UL : 0) | \
                 (((b) & 0x20) ? 0x00F00000UL : 0) | (((b) & 0x10) ? 0x000F0000UL : 0) | \
                 (((b) & 0x08) ? 0x0000F000UL : 0) | (((b) & 0x04) ? 0x00000F00UL : 0) | \
                 (((b) & 0x02) ? 0x000000F0UL : 0) | (((b) & 0x01) ? 0x0000000FUL : 0))
#define NIB4(b) NIB1(b), NIB1((b) + 1), NIB1((b) + 2), NIB1((b) + 3)
#define NIB16(b) NIB4(b), NIB4((b) + 4), NIB4((b) + 8), NIB4((b) + 12)
#define NIB64(b) NIB16(b), NIB16((b) + 16), NIB16((b) + 32), NIB16((b) + 48)
static const u32 blindNibbles[256] = { NIB64(0), NIB64(64), NIB64(128), NIB64(192) };

#if SIL_COUNT > 0
// Each walk expands a mask in order with no cell buffer (rom_banks.pack_mask). A run word
// sets the position and fills 0..31 cells. Otherwise *p names the next cell in the fixed table.
// The guard word $FFFF sets cell to 1023, beyond the picture, without a read past the mask.
typedef struct { const u16 *p; u16 cell, full; } SilCursor;
#define SIL_END 1023
static const u32 silFullRows[2] = {0xFFFFFFFFUL, 0xFFFFFFFFUL};   // the rows of a full cell
static inline void silLocate(SilCursor *sc, u16 run)
{
    sc->cell = run & 1023;
    sc->full = (run >> 10) & 31;
    if (!sc->full) sc->p++;
}
static inline void silStart(SilCursor *sc, u16 sil)
{
    sc->p = sil_cells[sil];
    silLocate(sc, *sc->p);
}
static inline const u8 *silRowsOf(const SilCursor *sc)
{
    if (sc->full) return (const u8 *)silFullRows;
    return (const u8 *)(sil_rows + (u32)*sc->p * 2);
}
static inline void silSkip(SilCursor *sc)
{
    sc->cell++;
    if (sc->full && --sc->full) return;
    u16 next = *++sc->p;
    if (next & SIL_RUN) silLocate(sc, next);
}
// A cell's rows start on a word in the shared table, so they are or-ed in two longs
// (the 68000 reads a long from any even address) instead of eight bytes; `to` is a pair of longs.
typedef u32 __attribute__((may_alias)) SilRowsL;
static inline void silOrRows(u32 *to, const u8 *rows)
{
    to[0] |= ((const SilRowsL *)rows)[0];
    to[1] |= ((const SilRowsL *)rows)[1];
}
#endif
static u16 gActiveSil[SIL_MAX_ACTIVE];
static u16 gActiveN = 0;
// 複数シルエットを 1 回の合成にまとめるための保留集合（"SL a b" や "BG bg a b" を 1 パスで適用）。
static u16 gWantSil[SIL_MAX_ACTIVE];
static u16 gWantN = 0;
static bool gWantInit = FALSE;
static bool gBgPreloaded = FALSE;    // BG 後の SILHOUETTE が次背景を「隠して読み込み＋焼き込み」済み。
                                     // 続く FADEIN/CUT はタイル再読込せずパレットだけ出す（焼き込みを保つ）。
static u16 pendingBg = 0;            // BG 命令で指定した次の背景（FADEIN/CUT で表示）。execAsyncOp も参照
static bool bgLoaded = FALSE;        // 背景タイルを VRAM に載せ済みか（同一背景の再ロード回避用）
static bool sfxAdvanceBlocked = FALSE;
static bool sfxUseCh3 = TRUE;
#define SFX_CHAIN_FLAG 0x8000
#define SFX_QUEUE_MAX 16
static u16 sfxQueue[SFX_QUEUE_MAX];
static u8 sfxQueueHead = 0;
static u8 sfxQueueCount = 0;
#ifdef PORT_SOURCE_GLYPHS
enum {
    PORT_SNOW_COLS = 8,
    PORT_SNOW_ROWS = 7,
    PORT_SNOW_PATTERN_COLS = 3,
    PORT_SNOW_WIDTH = PORT_SNOW_PATTERN_COLS * 32,
    PORT_SNOW_HEIGHT = 64,
    PORT_SNOW_BLOCK_TILES = 16,
    PORT_SNOW_FRAME_TILES = PORT_SNOW_PATTERN_COLS * 2 * PORT_SNOW_BLOCK_TILES,
    // Five of the pattern's six blocks go to the VDP, not all six: the sixteen tiles that saves
    // are the 「終」 glyph's, so an ending can snow under it (2026-12-02, the user). The cells take
    // their block from port_snow_block below instead of repeating the pattern's own order, so the
    // grains do not fall into a 96 by 64 grid.
    PORT_SNOW_BLOCKS = 5,
    PORT_SNOW_WINDOW_TILE = 0xC800 / 32,
    PORT_SNOW_WINDOW_TILES = 64,
    PORT_SNOW_TAIL_TILE = TFB_TAIL_TILE_BASE + TFB_TAIL_TILES,
    // The region stays the pattern's whole six blocks: the blades and the iris borrow it when no
    // snow falls, and their tables are made for that size. Only what the snow sends to the VDP
    // shrinks, which leaves the last sixteen tiles of the tail to the 「終」 glyph.
    PORT_SNOW_TAIL_TILES = PORT_SNOW_FRAME_TILES - PORT_SNOW_WINDOW_TILES,
    PORT_SNOW_UPLOAD_TAIL = PORT_SNOW_BLOCKS * PORT_SNOW_BLOCK_TILES - PORT_SNOW_WINDOW_TILES
};
#define END_GLYPH_SPRITE (PORT_SNOW_COLS * PORT_SNOW_ROWS)
// The choice cursor's sprite, in the slot after the 「終」 glyph's, which the snow's list links on
// while a choice is up (portSnowShowSprites). The source keeps the snow falling behind a choice,
// and the cursor used to be written over the snow's first sprite: that ended the list there and
// took every grain off the screen until something laid the list out again (2026-12-05, the way to
// ending 13, where the choices in the blizzard left the rest of the way without snow).
#define CHOICE_CURSOR_SPRITE (PORT_SNOW_COLS * PORT_SNOW_ROWS + 1)
// Which of the five blocks each cell of the screen shows. Scattered so that no cell shares a block
// with the eight around it and the five are used as evenly as 56 cells allow (11, 11, 12, 11, 11).
static const u8 port_snow_block[PORT_SNOW_ROWS][PORT_SNOW_COLS] = {
    {3, 4, 0, 2, 1, 4, 2, 1},
    {0, 1, 3, 4, 0, 3, 0, 3},
    {2, 4, 2, 1, 2, 1, 4, 2},
    {3, 0, 3, 4, 0, 3, 0, 1},
    {4, 2, 1, 2, 1, 4, 2, 3},
    {0, 3, 0, 4, 3, 0, 1, 4},
    {2, 1, 2, 1, 2, 4, 3, 0},
};
_Static_assert(PORT_SNOW_WINDOW_TILE + PORT_SNOW_WINDOW_TILES <= TFB_EXT_TILE_BASE,
               "Snow exceeds the disabled H32 Window plane");
// The 「終」 glyph's sixteen tiles are the ones the snow gave up, after its own.
#define END_GLYPH_TILE (PORT_SNOW_TAIL_TILE + PORT_SNOW_UPLOAD_TAIL)
_Static_assert(END_GLYPH_TILE + 16 <= PORT_SNOW_TAIL_TILE + PORT_SNOW_TAIL_TILES,
               "The 'end' glyph's tiles are not the ones the snow gave up");
_Static_assert(PORT_SNOW_TAIL_TILE + PORT_SNOW_TAIL_TILES <= 0x10000 / 32,
               "Snow exceeds the space after the text tiles");
_Static_assert(CHOICE_CURSOR_SPRITE < 64 && PORT_SNOW_COLS * 32 == 256,
               "Snow exceeds the H32 sprite limits");

typedef struct { u16 phase; s8 x, y; } PortSnowWind;

// Representative near-flake velocities measured in the two SFC clips.
// Interpolate the strength between observations, sampling it every 32 frames.
static const PortSnowWind portSnowWind[] = {
    {5, -5, 3}, {6, -6, 3}, {10, -7, 3}, {15, -5, 3}, {18, -2, 3}, {20, -2, 2},
    {21, 2, 1}, {23, 3, 3}, {25, 5, 4}, {29, 5, 5}, {32, 3, 4}, {36, 6, 4},
    {39, 3, 4}, {41, 5, 5}, {43, 3, 3}, {44, -2, 3}, {47, -6, 4}, {48, -6, 2},
    {50, -5, 2}, {54, -4, 3}, {56, -7, 3}, {59, -5, 3}
};

static u16 portSnowPattern, portSnowFrameCount, portSnowWindStep;
static u32 portSnowFrame;
static u32 portSnowWindAge;
static u16 portSnowNearX, portSnowNearY, portSnowFarX, portSnowFarY;
static PortSnowWind portSnowNearWind, portSnowFarWind;
static u32 portSnowTiles[PORT_SNOW_FRAME_TILES * 8];

#ifdef PORT_FLAKES
// The source's snow sprites (snow_flake_tables.py): PORT_FLAKES flakes per pattern, each of one of the
// source's four shapes (by its choice table) and wandering by its motion lists around the pattern's
// flow: the forest's near layer (its measured wind), the pension's fine grains (-1.5, +2 a frame, the
// source's mean). Positions are in sixteenths of a pixel of the 96x64 pattern.
typedef struct { s16 x, y; u16 step, end; u8 shape; } PortFlake;
static PortFlake portFlakes[PORT_FLAKES];
static u16 portFlakeRandom = 0x1D35;
#define FLAKE_W (PORT_SNOW_WIDTH * 16)
#define FLAKE_H (PORT_SNOW_HEIGHT * 16)

static u16 flakeRandom(void)
{
    portFlakeRandom ^= portFlakeRandom << 7;
    portFlakeRandom ^= portFlakeRandom >> 9;
    portFlakeRandom ^= portFlakeRandom << 8;
    return portFlakeRandom;
}

static void flakeNextList(PortFlake *f)
{
    u16 list = flakeRandom() & (PORT_FLAKE_LISTS - 1);
    f->step = port_flake_forest_at[list];
    f->end = port_flake_forest_at[list + 1];
}

static void portFlakesInit(void)
{
    for (u16 i = 0; i < PORT_FLAKES; i++)
    {
        PortFlake *f = &portFlakes[i];
        f->x = flakeRandom() % FLAKE_W;
        f->y = flakeRandom() % FLAKE_H;
        f->shape = port_flake_choice[flakeRandom() & 31];
        flakeNextList(f);
        f->step += flakeRandom() % (f->end - f->step);     // not all at the start of a list
    }
}

static s16 flakeWrap(s16 v, s16 size) { return v < 0 ? v + size : v >= size ? v - size : v; }

// One frame of every flake: its list's next wander step (and the pension's flow).
static void portFlakesAdvance(bool heavy)
{
    const s8 (*steps)[2] = heavy ? port_flake_forest : port_flake_pension;
    for (u16 i = 0; i < PORT_FLAKES; i++)
    {
        PortFlake *f = &portFlakes[i];
        if (f->step >= f->end) flakeNextList(f);
        s16 dx = steps[f->step][0], dy = steps[f->step][1];
        f->step++;
        if (!heavy) { dx -= 24; dy += 32; }
        f->x = flakeWrap(f->x + dx, FLAKE_W);
        f->y = flakeWrap(f->y + dy, FLAKE_H);
    }
}

// snow_a.s: every flake's pixels into the pattern's tiles in RAM (offX/offY: the layer's position, below
// the pattern's size). Heavy ORs the shade (1, 3, 7), light keeps the brighter of the pattern's and the flake's.
extern void portFlakesBlit(u8 *tiles, const PortFlake *flakes, u16 count, const u8 *shapes,
                           const u16 *xtab, const u16 *ytab, u16 offX, u16 offY, u16 heavy);
_Static_assert(sizeof(PortFlake) == 10 && __builtin_offsetof(PortFlake, y) == 2 &&
               __builtin_offsetof(PortFlake, shape) == 8, "snow_a.s reads PortFlake by these offsets");
_Static_assert(PORT_SNOW_WIDTH == 96 && PORT_SNOW_HEIGHT == 64, "snow_a.s wraps the centre at 96x64");
_Static_assert(PORT_FLAKE_BLOCK == 16 && sizeof(port_flake_xtab) == 2 * (PORT_SNOW_WIDTH + 2 * PORT_FLAKE_MARGIN) &&
               sizeof(port_flake_ytab) == 2 * (PORT_SNOW_HEIGHT + 2 * PORT_FLAKE_MARGIN),
               "snow_a.s: 64-byte shape blocks and tables with a margin of 2");

static void portFlakesDraw(bool heavy, u16 offX, u16 offY)
{
    portFlakesBlit((u8 *)portSnowTiles, portFlakes, PORT_FLAKES, heavy ? port_flake_forest_px : port_flake_pension_px,
                   port_flake_xtab, port_flake_ytab, offX, offY, heavy);
}
#endif

static PortSnowWind portSnowWindAt(u16 phase)
{
    const PortSnowWind *current = portSnowWind;
    if (phase <= current->phase) return *current;
    for (u16 i = 1; i < sizeof(portSnowWind) / sizeof(portSnowWind[0]); i++, current++) {
        const PortSnowWind *next = current + 1;
        if (phase < next->phase) {
            s16 offset = phase - current->phase;
            s16 length = next->phase - current->phase;
            return (PortSnowWind){ phase,
                current->x + ((next->x - current->x) * offset) / length,
                current->y + ((next->y - current->y) * offset) / length };
        }
    }
    return *current;
}

static u16 portSnowShiftX(s16 x)
{
    if (x < 0) return x + PORT_SNOW_WIDTH;
    if (x >= PORT_SNOW_WIDTH) return x - PORT_SNOW_WIDTH;
    return x;
}

#ifdef PORT_WIND_TABLES
// The winds the picture effects $47-$4A choose for the snow ($5D42, snow_wind.py): a table of its
// own, an entry every 64 frames of the counter, where the forest's takes one every 32. The fine
// grains follow the entry before the flakes', as they do in the forest. 0 is the forest's own wind,
// which the MD keeps as the velocities measured from the source's clips (portSnowWind).
static u16 portSnowWindKind;
static void portSnowWindVariant(u16 number)
{
    if (number > PORT_WIND_TABLES) return;
    portSnowWindKind = number;
    portSnowWindStep = 0xFFFF;              // the entry is read again, whichever table it comes from
}
#endif

static void portSnowAdvanceWind(u32 elapsed)
{
    portSnowWindAge += elapsed;
#ifdef PORT_WIND_TABLES
    if (portSnowWindKind)
    {
        u16 at = ((portSnowWindAge * PORT_WIND_STEP) >> 6) & (PORT_WIND_ENTRIES - 1);
        if (at != portSnowWindStep)
        {
            const signed char *x = port_wind_x[portSnowWindKind - 1];
            const signed char *y = port_wind_y[portSnowWindKind - 1];
            portSnowWindStep = at;
            portSnowNearWind = (PortSnowWind){ at, x[at + 1], y[at + 1] };
            portSnowFarWind = (PortSnowWind){ at, x[at], y[at] };
        }
        portSnowNearX = portSnowShiftX(portSnowNearX + portSnowNearWind.x);
        portSnowNearY = (portSnowNearY + portSnowNearWind.y) & (PORT_SNOW_HEIGHT - 1);
        portSnowFarX = portSnowShiftX(portSnowFarX + portSnowFarWind.x);
        portSnowFarY = (portSnowFarY + portSnowFarWind.y) & (PORT_SNOW_HEIGHT - 1);
        return;
    }
#endif
    u32 step = portSnowWindAge >> 5;
    u16 last = portSnowWind[sizeof(portSnowWind) / sizeof(portSnowWind[0]) - 1].phase + 1;
    u16 phase = step < last ? step : last;
    if (phase != portSnowWindStep) {
        portSnowWindStep = phase;
        portSnowNearWind = portSnowWindAt(phase);
        portSnowFarWind = portSnowWindAt(phase ? phase - 1 : 0);
        portSnowFarWind.x = (portSnowFarWind.x * 3) / 4;
        if (portSnowFarWind.y > 1) portSnowFarWind.y--;
    }
    portSnowNearX = portSnowShiftX(portSnowNearX + portSnowNearWind.x);
    portSnowNearY = (portSnowNearY + portSnowNearWind.y) & (PORT_SNOW_HEIGHT - 1);
    portSnowFarX = portSnowShiftX(portSnowFarX + portSnowFarWind.x);
    portSnowFarY = (portSnowFarY + portSnowFarWind.y) & (PORT_SNOW_HEIGHT - 1);
}

static inline const u8 *portSnowDrawRun(const u8 *points, const u16 *columns, const u16 *rows, u8 ink)
{
    u16 remaining = *points++;
    if (!remaining) return points;
    --remaining;
    u16 x, y, address;
    // Each ROM pair contains doubled Y and X indices. The two tables have
    // already wrapped after the layer's offset and mapped to a VRAM byte.
    // Keep offsets in 68000 word indices throughout the per-pixel loop.
    __asm__ volatile (
        "moveq #0,%[x]\n\t"
        "moveq #0,%[y]\n\t"
        "1: move.b (%[points])+,%[y]\n\t"
        "move.b (%[points])+,%[x]\n\t"
        "move.w (%[columns],%[x].w),%[address]\n\t"
        "add.w (%[rows],%[y].w),%[address]\n\t"
        "or.b %[ink],(%[tiles],%[address].w)\n\t"
        "dbra %[remaining],1b"
        : [points] "+&a" (points), [remaining] "+&d" (remaining), [x] "=&d" (x), [y] "=&d" (y), [address] "=&d" (address)
        : [columns] "a" (columns), [rows] "a" (rows), [tiles] "a" (portSnowTiles),
          [ink] "d" (ink)
        : "cc", "memory");
    return points;
}

static const u8 *portSnowDrawLayer(const u8 *points, const u16 *columns, const u16 *rows, u16 scrollX, u8 shade)
{
    // Translating by an odd number swaps the even and odd pixel nibbles.
    u8 high = shade << 4;
    bool odd = (scrollX & 1) != 0;
    points = portSnowDrawRun(points, columns, rows, odd ? shade : high);
    return portSnowDrawRun(points, columns, rows, odd ? high : shade);
}

static void portSnowLoadFrame(void)
{
    // Sprite patterns are laid out in row-major blocks of 32×32 pixels.
    // The Window is disabled, so the first four blocks can use its VRAM.
    // The frames themselves are in the mapper window (scripts/rom_banks.py): the CPU reads them
    // here and nowhere else, so the window goes back to the page the frame's work held, and the
    // light frame is copied to RAM because the DMA below is queued for the next VBlank.
    const u32 *tiles;
    const u8 page = gBankPage;
    if (portSnowIsHeavy()) {
        const u16 *columns = (const u16 *)BANK_SNOW_HEAVY_DATA;
        const u16 *rows = columns + PORT_SNOW_WIDTH * 2;
        const u8 *points = (const u8 *)(rows + PORT_SNOW_HEIGHT * 2)
            + (u32)portSnowPattern * PORT_SNOW_HEAVY_FRAME_BYTES;
        memsetU32(portSnowTiles, 0, PORT_SNOW_FRAME_TILES * 8);
        bankSelect(BANK_SNOW_HEAVY);
        // Palette indices 1, 3 and 7 preserve the brightest overlapping grain with OR.
        for (u8 shade = 1; shade <= 7; shade = (shade << 1) | 1) {
            points = portSnowDrawLayer(points, columns + portSnowFarX, rows + portSnowFarY, portSnowFarX, shade);
            points = portSnowDrawLayer(points, columns + portSnowNearX, rows + portSnowNearY, portSnowNearX, shade);
        }
        if (page != BANK_NONE) bankSelect(page);   // the title's snow runs before any page is held
#ifdef PORT_FLAKES
        portFlakesDraw(TRUE, portSnowNearX, portSnowNearY);
#endif
        // The next frame's composition runs after the previous VBlank queue has flushed.
        tiles = portSnowTiles;
    } else {
        // The bytes of the frame that are not 0 (scripts/gen_port_snow.py make_light_points): the
        // byte's place << 4, and the shades of its two pixels.
        static const u8 snowGrainBytes[16] = {0x00, 0x01, 0x02, 0x03, 0x10, 0x11, 0x12, 0x13,
                                              0x20, 0x21, 0x22, 0x23, 0x30, 0x31, 0x32, 0x33};
        const u16 *offsets = (const u16 *)BANK_SNOW_LIGHT_DATA;
        u8 *pixels = (u8 *)portSnowTiles;
        memsetU32(portSnowTiles, 0, PORT_SNOW_FRAME_TILES * 8);
        bankSelect(BANK_SNOW_LIGHT);
        for (const u16 *grain = offsets + offsets[portSnowPattern], *end = offsets + offsets[portSnowPattern + 1];
             grain < end; grain++)
        {
            u16 w = *grain;
            pixels[w >> 4] = snowGrainBytes[w & 15];
        }
        if (page != BANK_NONE) bankSelect(page);
#ifdef PORT_FLAKES
        portFlakesDraw(FALSE, 0, 0);
#endif
        tiles = portSnowTiles;
    }
    // The sixth block of the pattern stays in RAM: only the five the cells use go up.
    VDP_loadTileData(tiles, PORT_SNOW_WINDOW_TILE, PORT_SNOW_WINDOW_TILES, DMA_QUEUE);
    VDP_loadTileData(tiles + PORT_SNOW_WINDOW_TILES * 8, PORT_SNOW_TAIL_TILE, PORT_SNOW_UPLOAD_TAIL, DMA_QUEUE);
}

static void portSnowShowSprites(void)
{
    s16 cx = 0, cy = 0;
    const bool cursor = TFB_spriteCursorBox(&cx, &cy);     // a choice is up behind the snow
    for (u16 row = 0; row < PORT_SNOW_ROWS; row++)
        for (u16 col = 0; col < PORT_SNOW_COLS; col++) {
            u16 block = port_snow_block[row][col];
            u16 offset = block * PORT_SNOW_BLOCK_TILES;
            u16 tile = offset < PORT_SNOW_WINDOW_TILES ? PORT_SNOW_WINDOW_TILE + offset
                : PORT_SNOW_TAIL_TILE + offset - PORT_SNOW_WINDOW_TILES;
            u16 sprite = row * PORT_SNOW_COLS + col;
            u16 link = sprite + 1 == PORT_SNOW_COLS * PORT_SNOW_ROWS
                ? (gEndGlyph ? (u16)END_GLYPH_SPRITE : cursor ? (u16)CHOICE_CURSOR_SPRITE : 0)
                : sprite + 1;
            // The snow's sprites fill every line of the screen, which is all the pixels a line of
            // them may hold (eight of 32 dots in H32), so nothing else can be drawn over it. The
            // cells the 「終」 glyph covers go off screen while it is up: they are behind it anyway,
            // and the line has room for it again.
#ifdef PORT_END_GLYPHS
            if (gEndGlyph && (s16)(col * 32) <= PORT_END_GLYPH_X + 31 && (s16)(col * 32 + 31) >= PORT_END_GLYPH_X
                && (s16)(row * 32) <= PORT_END_GLYPH_Y + 31 && (s16)(row * 32 + 31) >= PORT_END_GLYPH_Y)
            {
                VDP_setSpriteFull(sprite, 0, 240, SPRITE_SIZE(1, 1), 0, (u8)link);
                continue;
            }
#endif
            // The choice cursor's cell goes with it, for the same reason: its eight pixels have no
            // room on those lines while every one of them is the snow's. It is 8 by 16 at the far
            // left, so this is one cell of the screen, or two where it sits across a row.
            if (cursor && (s16)(col * 32) <= cx + 7 && (s16)(col * 32 + 31) >= cx
                && (s16)(row * 32) <= cy + 15 && (s16)(row * 32 + 31) >= cy)
            {
                VDP_setSpriteFull(sprite, 0, 240, SPRITE_SIZE(1, 1), 0, (u8)link);
                continue;
            }
            VDP_setSpriteFull(sprite, col * 32, row * 32, SPRITE_SIZE(4, 4),
                TILE_ATTR_FULL(PAL_TEXT, gSnowHigh, FALSE, FALSE, tile), link);
        }
    VDP_updateSprites(PORT_SNOW_COLS * PORT_SNOW_ROWS
                      + (gEndGlyph ? 1 : cursor ? CHOICE_CURSOR_SPRITE + 1 - PORT_SNOW_COLS * PORT_SNOW_ROWS : 0),
                      DMA_QUEUE);
    gSnowPlaneValid = TRUE;
}

static void hideSnowSprites(void)
{
    VDP_setSpriteFull(0, 0, 240, SPRITE_SIZE(1, 1), 0, 0);
    VDP_updateSprites(1, DMA_QUEUE);
}

static void snowStart(u16 mode)
{
    if (gSnowActive && gSnowPlaneValid && portSnowMode == mode) return;
    gSnowActive = TRUE;
    portSnowMode = mode;
    bool heavy = portSnowIsHeavy();            // the storm is the forest's snow with its own colours
    gSnowRise = 0;
    portSnowFrameCount = heavy ? PORT_SNOW_HEAVY_FRAMES : PORT_SNOW_LIGHT_FRAMES;
    portSnowPattern = 0;
    if (heavy) {
        u16 phase = mode >> 8;
        // The original replay entered the two wind steps partway through.
        portSnowWindAge = phase * 32 + (phase == 36 ? 27 : 10);
        portSnowWindStep = 0xFFFF;
        portSnowNearX = portSnowNearY = portSnowFarX = portSnowFarY = 0;
    }
    portSnowFrame = vtimer;
    NVL_setFastForwardFrameBudget(2);
#ifdef PORT_FLAKES
    portFlakesInit();
#endif
    portSnowLoadFrame();
    // The snow's first sprite is its own again: the cursor goes after them, and the list is laid
    // out once more to link it on.
    if (TFB_spriteCursorSlot(CHOICE_CURSOR_SPRITE)) gSnowPlaneValid = FALSE;
    if (!gSnowPlaneValid) portSnowShowSprites();
    setSnowReservedColors();
}

static void snowStop(void)
{
    if (!gSnowActive) return;
    gSnowActive = gSnowPlaneValid = gSnowPalUp = FALSE;
    portSnowMode = 0;
    gSnowRise = 0;
    NVL_setFastForwardFrameBudget(4);
    hideSnowSprites();
    TFB_spriteCursorSlot(0);                      // nothing links the far slot on any more
}

static void portSnowTick(void)
{
    if (!gSnowActive || portSnowFrame == vtimer) return;
    u32 elapsed = gSnowPlaneValid ? vtimer - portSnowFrame : 1;
    portSnowFrame = vtimer;
    if (++portSnowPattern == portSnowFrameCount) portSnowPattern = 0;
    if (portSnowIsHeavy()) portSnowAdvanceWind(elapsed);
    if (portSnowIsStorm() && gSnowRise < PORT_SNOW_RISE)
    {
        gSnowRise += elapsed < PORT_SNOW_RISE - gSnowRise ? elapsed : PORT_SNOW_RISE - gSnowRise;
        setSnowReservedColors();               // the storm's own rise from black ($03:C828)
    }
#ifdef PORT_FLAKES
    for (u32 n = elapsed < 8 ? elapsed : 8; n; n--) portFlakesAdvance(portSnowIsHeavy());
#endif
    portSnowLoadFrame();
    if (!gSnowPlaneValid) portSnowShowSprites();
}
#else
// 遠景ベース雪（アクティブブロックスライド方式）。64x64 パターンを 32x32 スプライト 8x7=56 枚で
// 敷き詰め、パターン(64タイル)を毎フレーム ROM(snow_tiles) から DMA 差し替えしてアニメする。
// BG_B 背景（低優先度）より前・textfb（BG_A 高優先度）より後ろ＝低優先度スプライト、PAL0 index1..3。
// MIDDLESNOW(中近景): 追加スプライトを置くと、遠景 8x32=256px/走査線が H32 の 1 走査線スプライト
//   画素上限(256px)を使い切っているため描画されない。そこで「中粒がいる 32x32 セルの遠景スプライトの
//   参照タイルだけを パターンM(遠景+"+") へ差し替える」。全中粒は同位相(同じサブセル offset)なので M は
//   1 種(64タイル)で足り、毎フレーム遠景と M を両方 DMA する（遠景64 + M64 = 128 タイル/フレーム）。
// パターンのタイルは bg_pension 圧縮で空いた背景タイル領域の上端 128 枚を再利用（雪は pension シーン限定）。
#define SNOW_NF 128                                     // アニメコマ数（gensnow.py / res/snow_tiles.bin と一致）
#define SNOW_PAT_TILES 64                               // 1 コマ = 64 タイル（64x64=8x8）
#define SNOW_PAT_BASE (TILE_USER_INDEX + BACK_MAXTILES - SNOW_PAT_TILES)        // 遠景パターン 上端64枚
#define MID_PAT_BASE  (SNOW_PAT_BASE - SNOW_PAT_TILES)                          // パターンM その下64枚
#define SNOW_SPR_COLS 8
#define SNOW_SPR_ROWS 7
#define SNOW_SPR_COUNT (SNOW_SPR_COLS * SNOW_SPR_ROWS)  // 56 枚（追加スプライト無し＝走査線画素欠け無し）
#define MID_COUNT 8                                     // MIDDLESNOW の粒数（=同時アクティブセル数）

#if (TILE_USER_INDEX + BACK_MAXTILES + TFB_MAIN_TILES) > 1536
#error "VRAM tile budget exceeded before BG name tables"
#endif

#if (TFB_EXT_TILE_BASE + TFB_EXT_TILES) > 1792
#error "textfb extension exceeds 0xD000..0xDFFF free VRAM area"
#endif

#if (SNOW_PAT_BASE + SNOW_PAT_TILES) > (TILE_USER_INDEX + BACK_MAXTILES)
#error "snow pattern exceeds background tile region"
#endif

static u16 gSnowFrame = 0;

// f コマ目の遠景パターンと M(遠景+"+") を各 64 タイル DMA（計128＝4096B, DMA 上限7200B内）。
// 以前は TFB_SPRITE 時に M を「参照分のみ個別 DMA」して DMA を節約したが、その個別 DMA setup が
// snowUpdateActive で ~140 subtick も CPU を食っていた（DMA より CPU が律速）。DMA に余裕があるので
// full-M の 1 発 DMA に戻す方が全体は速い（docs/perf-budget.md）。
static void snowLoadFrame(u16 f)
{
    const u32 *src  = (const u32 *)(snow_tiles     + (u32)f * SNOW_PAT_TILES * 32);
    const u32 *srcm = (const u32 *)(snow_mid_tiles + (u32)f * SNOW_PAT_TILES * 32);
    VDP_loadTileData(src,  SNOW_PAT_BASE, SNOW_PAT_TILES, DMA_QUEUE);
    VDP_loadTileData(srcm, MID_PAT_BASE,  SNOW_PAT_TILES, DMA_QUEUE);
}

#ifndef TFB_SPRITE
#define END_GLYPH_SPRITE SNOW_SPR_COUNT
// 雪スプライト（遠景56）を全て画面外へ（非表示）。
static void hideSnowSprites(void)
{
    for (u16 i = 0; i < SNOW_SPR_COUNT; i++)
        VDP_setSpriteFull(i, 0, 240, SPRITE_SIZE(1, 1), 0,
                          (i == SNOW_SPR_COUNT - 1) ? 0 : (u8)(i + 1));
    VDP_updateSprites(SNOW_SPR_COUNT, DMA_QUEUE);
}
#endif

// --- MIDDLESNOW: 追加スプライト無し。中粒がいるセルの参照タイルを M(遠景+"+")へ差し替える ---
#define MID_FP 4                                            // 位置 1/16px
#define MID_VX (-24)                                        // -1.5 px/frame
#define MID_VY (40)                                         // +2.5 px/frame（遠景の左+0.5＝直下寄り）
static s16 gMidX[MID_COUNT], gMidY[MID_COUNT];
// 初期位置(px)。全て &31==16（＝同位相：全粒が同じサブセル offset）。1ブロック以上離して分散。
static const s16 MID_INIT[MID_COUNT][2] = {
    {16,16},{144,48},{80,112},{208,80},{48,176},{176,144},{112,208},{240,112}
};

static void snowMidTick(void)                               // 中粒位置更新（1/16px, 落下(-1.5,+2.5)・wrap）
{
    for (u16 i = 0; i < MID_COUNT; i++)
    {
        gMidX[i] += MID_VX; if (gMidX[i] < 0)               gMidX[i] += (256 << MID_FP);
        gMidY[i] += MID_VY; if (gMidY[i] >= (224 << MID_FP)) gMidY[i] -= (224 << MID_FP);
    }
}

#ifdef TFB_SPRITE
// ---- 雪を BG_A 面で描画（本文がスプライトへ移り BG_A が空くため）----
// BG_A のタイルマップに 64x64 パターンを敷き詰め、遠景/M のパターンtile を毎フレーム DMA でアニメ。
// 追加スプライトゼロ。レイヤ: 本文スプライト(高prio) > 雪 BG_A(低prio, A-over-B) > 背景 BG_B(低prio)。
#define SNOW_MAP_W 32
#define SNOW_MAP_H 28
#define SNOW_ACT_MAX (MID_COUNT * 4)
static u16 gSnowActCells[SNOW_ACT_MAX];   // 直近フレームで M にしたセル (row<<8 | col)＝VBlank で遠景へ戻す対象
static u16 gSnowActN = 0;
// ゲームループで算出した「今フレームの M 差替セル」（VBlank コールバックが適用）。中心1セル/粒＝最大 MID_COUNT。
static u16 gSnowNewCol[MID_COUNT], gSnowNewRow[MID_COUNT], gSnowNewTile[MID_COUNT], gSnowNewN = 0;

// BG_A の (col,row) が指す遠景/M パターンtile。8x8 tile のパターンが 4x4 に敷き詰まる。
static inline u16 snowPatTile(u16 base, u16 col, u16 row)
{
    u16 tx = col & 7, ty = row & 7;
    u16 quad = (tx >> 2) + ((ty >> 2) << 1);       // 0..3（gensnow の象限順 sc + sr*2）
    return base + quad * 16 + (tx & 3) * 4 + (ty & 3);
}

// BG_A 全面に遠景パターンtileを敷く。属性は決定的なので RAM に 1 回だけ組み、以後は 1 回の DMA で流す
// （旧: 896 回の個別 VDP_setTileMapXY＝表示中書き込みで固まっていた）。
static u16  gSnowMapBuf[SNOW_MAP_H * SNOW_MAP_W];
static bool gSnowMapBuilt = FALSE;
static void snowFillPlaneA(void)
{
    if (!gSnowMapBuilt)
    {
        for (u16 row = 0; row < SNOW_MAP_H; row++)
            for (u16 col = 0; col < SNOW_MAP_W; col++)
                gSnowMapBuf[row * SNOW_MAP_W + col] =
                    TILE_ATTR_FULL(PAL_TEXT, FALSE, FALSE, FALSE, snowPatTile(SNOW_PAT_BASE, col, row));
        gSnowMapBuilt = TRUE;
    }
    VDP_setTileMapDataRect(BG_A, gSnowMapBuf, 0, 0, SNOW_MAP_W, SNOW_MAP_H, SNOW_MAP_W, DMA);
    gSnowActN = 0;
}

// 遠景雪の横ベクトルに変化: BG_A に per-tile-row(8px) 水平スクロール表を敷く（HBLANK IRQ 不要=VDP の
// ラインスクロール表）。縦落下(DMA)はそのまま、横だけ per-row で変化させる。BG_B は常に 0（背景は歪ませない）。
// 風のうねり版: 毎フレーム「縦に進む蛇行(traveling wave)」＋「ゆっくりした全体オフセット(gust)」で更新する。
#define SNOW_HS_ROWS    28       // per-tile-row の水平スクロール表（H32 = 28 行）
#define SNOW_HS_ROWSTEP 16       // 1 行あたりの sin 位相進み(256=一周)。16 → 縦周期 16 行 = 128px
#define WEAVE_AMP       3        // 蛇行(per-row)の振幅(px)
#define GUST_AMP        5        // 風のうねり(全体オフセット)の振幅(px)
static s16  gSnowHScroll[SNOW_HS_ROWS];
static s16  gZeroHScroll[SNOW_HS_ROWS];
static s16  gSin[256];           // sinFix16 を 256 分割（一周）
static bool gSnowHScrollBuilt = FALSE;
static u16  gWindPhase = 0, gGustPhase = 0;
static void snowBuildHScroll(void)
{
    if (gSnowHScrollBuilt) return;
    for (u16 i = 0; i < 256; i++) gSin[i] = sinFix16((u16)(i * 4));   // i*4: 0..1020 ≈ 一周
    for (u16 r = 0; r < SNOW_HS_ROWS; r++) gZeroHScroll[r] = 0;
    gSnowHScrollBuilt = TRUE;
}
// 毎フレーム: 進む蛇行(traveling) + 遅い全体うねり(gust) を BG_A に適用。
static void snowWindTick(void)
{
    gWindPhase += 2;                             // 蛇行の縦移動速度
    gGustPhase += 1;                             // うねりはゆっくり（>>1 で周期 ~512f≒8.5s）
    s16 gust = (s16)(((s32)gSin[(gGustPhase >> 1) & 255] * GUST_AMP) >> FIX16_FRAC_BITS);
    gust += (s16)(gBaseWindCur16 >> 4);          // 基本ベクトル(±7px, 2〜4秒固定)を加算
    for (u16 r = 0; r < SNOW_HS_ROWS; r++)
    {
        u16 idx = (u16)((r * SNOW_HS_ROWSTEP) + gWindPhase) & 255;
        gSnowHScroll[r] = (s16)(((s32)gSin[idx] * WEAVE_AMP) >> FIX16_FRAC_BITS) + gust;
    }
    VDP_setHorizontalScrollTile(BG_A, 0, gSnowHScroll, SNOW_HS_ROWS, DMA);
}
static void snowApplyHScroll(bool on)   // 雪 OFF 時: BG_A を 0 に戻す（背景/導入を歪ませない）
{
    snowBuildHScroll();
    if (!on) VDP_setHorizontalScrollTile(BG_A, 0, gZeroHScroll, SNOW_HS_ROWS, DMA);
}

// ゲームループ側: 中粒(中心1セル/粒)の差替セルを「算出」だけする（VDP 直書きはしない）。
//   straddle は廃止（同位相の全粒が同時に straddle して 8→32 に周期スパイクしていたのを常に 8 に固定。
//   "+"が 8px 境界を跨ぐ 1 フレームだけ端が僅かに欠けるが軽微）。適用は snowVBlankApply が VBlank 中に行う。
static void snowComputeActive(void)
{
    gSnowNewN = 0;
    for (u16 i = 0; i < MID_COUNT; i++)
    {
        u16 col = (u16)((gMidX[i] >> MID_FP) >> 3) & 31;             // 中心セル (px>>3)
        u16 row = (u16)((gMidY[i] >> MID_FP) >> 3);                  // 中心セル (py>>3), 0..27
        gSnowNewCol[gSnowNewN]  = col;
        gSnowNewRow[gSnowNewN]  = row;
        gSnowNewTile[gSnowNewN] = snowPatTile(MID_PAT_BASE, col, row);
        gSnowNewN++;
    }
}

// VBlank コールバック: 前フレームのセルを遠景へ戻し、今フレームのセルを M へ。VBlank 中は VDP が空くので
//   直書きが速い（アクティブ表示中の VRAM FIFO ストールを回避＝本文タイプ時の処理落ち対策。docs/perf-budget.md）。
//   SYS_setVBlankCallback で登録され、DMA flush 等の後に呼ばれる（VDP アクセス安全）。
static void snowVBlankApply(void)
{
    if (!gSnowActive || !gSnowPlaneValid)   // menu 退避中(gSnowPlaneValid=FALSE)等は BG_A に書かない
        return;
    for (u16 k = 0; k < gSnowActN; k++)                             // 前フレームのセルを遠景へ戻す
    {
        u16 col = gSnowActCells[k] & 0xFF, row = gSnowActCells[k] >> 8;
        VDP_setTileMapXY(BG_A, TILE_ATTR_FULL(PAL_TEXT, FALSE, FALSE, FALSE,
                         snowPatTile(SNOW_PAT_BASE, col, row)), col, row);
    }
    gSnowActN = 0;
    for (u16 k = 0; k < gSnowNewN; k++)                             // 今フレームのセルを M へ（＋次回 revert 用に記録）
    {
        u16 col = gSnowNewCol[k], row = gSnowNewRow[k];
        VDP_setTileMapXY(BG_A, TILE_ATTR_FULL(PAL_TEXT, FALSE, FALSE, FALSE, gSnowNewTile[k]), col, row);
        gSnowActCells[gSnowActN++] = (u16)((row << 8) | col);
    }
}

// ---- 近景の大粒雪（8x8 スプライト 16 個。不規則落下。本文スプライト48の後ろ＝indices 48..63）----
#define LSNOW_COUNT     16
#define LSNOW_SPR_BASE  TFB_SPR_COUNT                       // 48（本文の直後）
#define LSNOW_TILE      (TFB_EXT_TILE_BASE + TFB_EXT_TILES) // 0xD000 ギャップの空き先頭(1780)
#if (LSNOW_TILE) >= 1792
#error "large-snow tile exceeds 0xD000..0xDFFF"
#endif
static s16 gLx[LSNOW_COUNT], gLy[LSNOW_COUNT];    // 位置 1/16px
static s16 gLvx[LSNOW_COUNT], gLvy[LSNOW_COUNT];  // 揺れ速度 / 落下速度(1/16px)
static s16 gLvxb[LSNOW_COUNT];                    // 基本横ドリフト(1/16px)。遠景と同角 = -0.8*vy
static u32 gLseed[LSNOW_COUNT];

static void loadLSnowTile(void)                  // 5x5 ダイヤ(◆)を 8x8 の1タイルへ
{
    // 中心からのマンハッタン距離でグラデーション: 0=index6(最明) / 1=index5 / 2=index4
    u32 t[8]; for (u16 i = 0; i < 8; i++) t[i] = 0;
    #define LPX(x,y,c) t[y] |= ((u32)(c)) << ((7 - (x)) * 4)
    LPX(4,2,4);
    LPX(3,3,4); LPX(4,3,5); LPX(5,3,4);
    LPX(2,4,4); LPX(3,4,5); LPX(4,4,6); LPX(5,4,5); LPX(6,4,4);
    LPX(3,5,4); LPX(4,5,5); LPX(5,5,4);
    LPX(4,6,4);
    #undef LPX
    VDP_loadTileData(t, LSNOW_TILE, 1, DMA);
}

static void lsnowInit(void)                      // 位置/速度/seed を疑似分散で初期化
{
    for (u16 i = 0; i < LSNOW_COUNT; i++)
    {
        gLx[i]  = (s16)(((i * 79 + 13) & 255) << MID_FP);
        gLy[i]  = (s16)(((i * 53 + 7) % 224) << MID_FP);
        gLvx[i] = 0;
        gLvy[i] = (s16)(40 + ((i * 37) & 31));   // 40..71 = 2.5..4.4 px/f（粒ごとに違う）
        gLvxb[i] = (s16)(-(gLvy[i] * 4) / 5);    // 基本横ドリフト = -0.8*vy（遠景 -2:+2.5 と同角）
        gLseed[i] = 0x1234u + i * 2654435761u;
    }
}

static void lsnowTick(void)                      // x=速度ランダムウォーク+減衰(揺れ), y=時々失速(停止感)
{
    for (u16 i = 0; i < LSNOW_COUNT; i++)
    {
        gLseed[i] = gLseed[i] * 1103515245u + 12345u;
        u32 r = gLseed[i];
        gLvx[i] += (s16)((r >> 22) & 7) - 3;     // -3..+4 の nudge
        if (gLvx[i] >  48) gLvx[i] =  48;         // ±3px 上限
        if (gLvx[i] < -48) gLvx[i] = -48;
        gLvx[i] -= gLvx[i] >> 3;                  // 平均回帰(減衰)→揺れ
        s16 vxb = gLvxb[i], vy = gLvy[i];
        if (((r >> 12) & 15) == 0) { vxb >>= 2; vy >>= 2; }   // 約1/16で一瞬失速(x,y 両方=角度保持)
        gLx[i] += vxb + gLvx[i];                  // 基本ドリフト(遠景と同角) + 揺れ
        gLy[i] += vy;
        if (gLx[i] < 0) gLx[i] += (256 << MID_FP); else if (gLx[i] >= (256 << MID_FP)) gLx[i] -= (256 << MID_FP);
        if (gLy[i] >= (224 << MID_FP)) gLy[i] -= (224 << MID_FP);
    }
}

static void lsnowSetSprites(void)                // sprites 48..63 を現在位置へ（◆中心(4,4)合わせで -4）
{
    for (u16 i = 0; i < LSNOW_COUNT; i++)
    {
        u16 s = LSNOW_SPR_BASE + i;
        u8 link = (i == LSNOW_COUNT - 1) ? 0 : (u8)(s + 1);   // 末尾→0(終端)
        VDP_setSpriteFull(s, (s16)((gLx[i] >> MID_FP) - 4), (s16)((gLy[i] >> MID_FP) - 4),
                          SPRITE_SIZE(1, 1), TILE_ATTR_FULL(PAL_TEXT, FALSE, FALSE, FALSE, LSNOW_TILE), link);
    }
}

static void lsnowHide(void)                      // sprites 48..63 を画面外へ
{
    for (u16 i = 0; i < LSNOW_COUNT; i++)
    {
        u16 s = LSNOW_SPR_BASE + i;
        u8 link = (i == LSNOW_COUNT - 1) ? 0 : (u8)(s + 1);
        VDP_setSpriteFull(s, 0, 240, SPRITE_SIZE(1, 1), 0, link);
    }
}
#else
// 遠景グリッド 56 枚を（再）構築。中粒のいる 32x32 セルだけ参照タイルを M(遠景+"+")へ差し替える。
static void snowBuildGrid(void)
{
    u8 active[SNOW_SPR_COUNT];
    for (u16 i = 0; i < SNOW_SPR_COUNT; i++) active[i] = 0;
    for (u16 i = 0; i < MID_COUNT; i++)                     // 中粒中心のセルをアクティブに
    {
        u16 col = (u16)(gMidX[i] >> (MID_FP + 5)) & 7;      // px>>5 = /32、0..7
        u16 row = (u16)(gMidY[i] >> (MID_FP + 5));          // 0..6
        if (row < SNOW_SPR_ROWS) active[row * SNOW_SPR_COLS + col] = 1;
    }
    for (u16 i = 0; i < SNOW_SPR_COUNT; i++)
    {
        u16 scol = i % SNOW_SPR_COLS, srow = i / SNOW_SPR_COLS;
        u16 quad = (scol & 1) + ((srow & 1) << 1);          // 0..3
        u16 tile = (active[i] ? MID_PAT_BASE : SNOW_PAT_BASE) + quad * 16;
        u8 link = (i == SNOW_SPR_COUNT - 1) ? (gEndGlyph ? (u8)END_GLYPH_SPRITE : 0) : (u8)(i + 1);
        VDP_setSpriteFull(i, (s16)(scol * 32), (s16)(srow * 32), SPRITE_SIZE(4, 4),
                          TILE_ATTR_FULL(PAL_TEXT, FALSE, FALSE, FALSE, tile), link);
    }
}
#endif

static void snowStart(u16 mode)
{
    (void)mode;
    // 冪等化: 既に稼働中で表示も有効（GOTO/LABEL の再適用）なら何もしない＝粒位置も維持し固まらない。
    if (gSnowActive && gSnowPlaneValid)
        return;

    bool fresh = !gSnowActive;            // 初回 or snowStop からの再開のみ粒/フレームを初期化（menu 復帰は維持）
    gSnowActive = TRUE;
    gSnowPalStep = SNOW_PAL_FULL;
    if (fresh)
    {
        gSnowFrame = 0;
        gSnowSpeed = 1; gSnowSpeedTimer = 300;   // 遠景+中粒: 通常から開始
        gLSnowSpeed = 1; gLSnowSpeedTimer = 180; // 前景(大粒): 位相をずらして開始
        gBaseWindTarget = 0; gBaseWindCur16 = 0; gBaseWindTimer = 0;   // 基本ベクトル初期化
        for (u16 i = 0; i < MID_COUNT; i++)
        {
            gMidX[i] = (s16)(MID_INIT[i][0] << MID_FP);
            gMidY[i] = (s16)(MID_INIT[i][1] << MID_FP);
        }
    }
    snowLoadFrame(gSnowFrame);
#ifdef TFB_SPRITE
    snowFillPlaneA();
    if (fresh) { gWindPhase = 0; gGustPhase = 0; }
    snowWindTick();                   // BG_A に per-row 蛇行＋うねりを適用（以後 snowTick が毎フレーム更新）
    gSnowActN = 0;
    snowComputeActive();              // 差替セルを算出（適用は VBlank コールバック）
    SYS_setVBlankCallback(snowVBlankApply);   // 中粒差替を VBlank 中に行う＝アクティブ表示中の直書きを避ける
    loadLSnowTile();
    if (fresh) lsnowInit();
    lsnowSetSprites();
    VDP_setSpriteLink(TFB_SPR_COUNT - 1, TFB_SPR_COUNT);        // 本文末尾(47)→大粒先頭(48) へ連結
    VDP_updateSprites(TFB_SPR_COUNT + LSNOW_COUNT, DMA_QUEUE);  // 本文48+大粒16=64 をアップロード
#else
    snowBuildGrid();
    VDP_updateSprites(SNOW_SPR_COUNT + (gEndGlyph ? 1 : 0), DMA_QUEUE);
#endif
    setSnowReservedColors();
    gSnowPlaneValid = TRUE;
}

static void snowStop(void)
{
    if (!gSnowActive)
        return;
    gSnowActive = FALSE;
    gSnowPlaneValid = FALSE;
#ifdef TFB_SPRITE
    SYS_setVBlankCallback(NULL);                        // 中粒差替の VBlank コールバックを解除
    VDP_fillTileMapRect(BG_A, 0, 0, 0, 32, 32);         // 雪面(BG_A)を透明クリア
    snowApplyHScroll(FALSE);                            // BG_A の蛇行を 0 へ（背景/導入を歪ませない）
    gSnowActN = 0;
    lsnowHide();
    VDP_setSpriteLink(TFB_SPR_COUNT - 1, 0);            // 本文末尾リンクを終端(0)へ戻す
    VDP_updateSprites(TFB_SPR_COUNT + LSNOW_COUNT, DMA_QUEUE);
#else
    hideSnowSprites();
#endif
    for (u16 k = 1; k <= 6; k++)                         // 雪色(index1..6)を黒へ（背景は PAL0 未使用）
        PAL_setColor((PAL_TEXT * 16) + k, 0);
    gSnowPalStep = SNOW_PAL_FULL;
}

// 不規則加速: 通常(1x)を 4〜7 秒、時々 高速(2x)を 1〜2 秒。フレーム飛ばしで落下ベクトルを速く見せる。
static void speedCycle(u8 *speed, u16 *timer, u32 *rng)
{
    if (*timer) { (*timer)--; return; }
    *rng = *rng * 1103515245u + 12345u;
    u16 r = (u16)(*rng >> 16);
    if (*speed == 1) { *speed = 2; *timer = (u16)(60  + (r % 61));  }  // 高速 1〜2秒(60〜120f)
    else             { *speed = 1; *timer = (u16)(240 + (r % 181)); }  // 通常 4〜7秒(240〜420f)
}
// うねりの基本ベクトル: 2〜4秒ごとに -7〜+7px の目標へ切替、現在値をランプで寄せる（時間中はほぼ固定）。
static void baseWindTick(void)
{
    if (gBaseWindTimer == 0)
    {
        gBaseWindRng = gBaseWindRng * 1103515245u + 12345u;
        gBaseWindTarget = (s16)(((gBaseWindRng >> 16) % 15)) - 7;      // -7..+7
        gBaseWindTimer  = (u16)(120 + ((gBaseWindRng >> 8) % 121));    // 2〜4秒(120〜240f)
    }
    gBaseWindTimer--;
    s16 tgt = (s16)(gBaseWindTarget << 4);                            // 1/16px
    if      (gBaseWindCur16 < tgt) { gBaseWindCur16 += 8; if (gBaseWindCur16 > tgt) gBaseWindCur16 = tgt; }
    else if (gBaseWindCur16 > tgt) { gBaseWindCur16 -= 8; if (gBaseWindCur16 < tgt) gBaseWindCur16 = tgt; }
}

// 毎フレーム: 遠景+M の 128 タイル DMA 差し替え＋中粒位置更新＋アクティブセル反映。
// 加速時は落下（gSnowFrame・中粒・大粒）を spd 段進めるが、DMA/描画は最後の1回だけ＝フレーム飛ばし。
static void snowTick(bool force60)
{
    (void)force60;
    if (!gSnowActive)
        return;
    speedCycle(&gSnowSpeed, &gSnowSpeedTimer, &gSnowSpeedRng);      // 遠景+中粒の加速
    u8 spdF = gSnowSpeed;
#ifdef TFB_SPRITE
    baseWindTick();
    speedCycle(&gLSnowSpeed, &gLSnowSpeedTimer, &gLSnowSpeedRng);   // 前景(大粒)の加速（位相独立）
    u8 spdN = gLSnowSpeed;
    if (gBaseWindTarget > 0) { spdF = 1; spdN = 1; }               // 右(＋=落ち着き)ベクトル中は加速しない
#endif
    for (u8 s = 0; s < spdF; s++)                                   // 遠景+中粒を spdF 段
    {
        if (++gSnowFrame >= SNOW_NF)
            gSnowFrame = 0;
        snowMidTick();
    }
#ifdef TFB_SPRITE
    for (u8 s = 0; s < spdN; s++)                                   // 前景(大粒)を spdN 段（位相独立）
        lsnowTick();
#endif
    snowLoadFrame(gSnowFrame);
#ifdef TFB_SPRITE
    snowComputeActive();          // 差替セル算出のみ（適用は VBlank コールバック snowVBlankApply）
    snowWindTick();                   // 風のうねり（per-row 水平ラスタ＋基本ベクトルを毎フレーム更新）
    lsnowSetSprites();
    VDP_updateSprites(TFB_SPR_COUNT + LSNOW_COUNT, DMA_QUEUE);
#else
    snowBuildGrid();
    VDP_updateSprites(SNOW_SPR_COUNT + (gEndGlyph ? 1 : 0), DMA_QUEUE);
#endif
}
#endif


static void resetRuntimeState(void)
{
#ifdef NVL_OP_PORT_SIL_COLOR
    gSilColor = SIL_COLOR_DEFAULT;
#endif
    gSnowActive = FALSE;
    gSnowPlaneValid = FALSE;
#ifdef PORT_SOURCE_GLYPHS
    NVL_setFastForwardFrameBudget(4);
#else
    gSnowPalStep = SNOW_PAL_FULL;
#endif
    gFrame8 = 0;
    gFadeActive = FALSE;
    gFadeBg = 0;
    gFadeStep = 0;
    gFadeFrames = FADE_FRAMES;
    gFadeDir = 1;
    gScreenBlack = FALSE;
    curBgmId = 0xFFFF;
    curBg = 0;
    pendingBg = 0;
    bgLoaded = FALSE;
    sfxAdvanceBlocked = FALSE;
    sfxUseCh3 = TRUE;
    sfxQueueHead = 0;
    sfxQueueCount = 0;
#ifndef PORT_SOURCE_GLYPHS
    gSnowFrame = 0;
#endif
}


























// シルエット焼き込み（CPU 合成）。_S 背景（各パレットに nsil 色を予約・タイル重複除去なし）の各セルの
// 背景タイルを ROM(back_tiles) から読み、マスクが立つ画素を書き換えて VRAM の同じタイルへ転送する。
// 新規タイルを確保しないので VRAM 増分はゼロ。書き換える色は、背景の色から人物の色を引いた色に
// いちばん近い、同じパレット行の色（予約色と、0番の黒も含む。burnNibbles）。
// BlastEM の DAC が 3bit 成分を出す 8 段（genback.py DAC と同じ）。色の引き算はこの段で測る。
static const u8 kDac[8] = {0, 49, 87, 119, 146, 174, 206, 255};
#if SIL_COUNT > 0
// アクティブ集合を want[] へ差し替えて 1 パス合成焼き込み。
//   走査集合 = 旧 gActive ∪ want（重複排除）。各セルをラスタ順に 1 回だけ転送する:
//     元背景タイル + （want に含まれ、そのセルを持つ全シルエットのマスク）を合成。
//   旧のみのセルは元背景へ戻り（クリア）、重なるセルは複数マスクを合成。途中で
//   「シルエット無し」を出さないのでちらつかない。完了後 gActive=want に更新する。
// 合成の本体。ページの確認は外側（applySilSet）で行い、本体のループは変えない。
// 背景タイルは 4 byte 境界に置く（rom_banks.py）。境界がずれるとタイルの複写が
// 1 byte ずつになり、1 セルが約 1 割遅くなって場面の時間がずれる。
// The source subtracts the figure's colour from the picture under it (BGR15, 5 bits a component;
// exactly, MesenCE 2026-11-23). The MD burns each picture colour to the colour of its palette line
// nearest to that result: the line's own colours, its reserved inks, or index 0 (the black
// backdrop). The converter makes the tables from the source colours (burnTableOf); a tint's table
// is made here from the MD colours (burnNibbles). A byte holds two pixels, so the
// table for the screen's main colour maps a whole byte of the picture to its burned byte; a figure of
// another colour (a stock that leaves green) uses a table of nibbles made on the stack.
static u8 burnByte[BG_PAL_COUNT][256];
static void burnNibbles(u8 *out, const u16 *row, u16 g, u16 color)
{
    s16 sub[3];
    for (u16 c = 0; c < 3; c++) sub[c] = (s16)(((color >> (5 * c)) & 31) * 255 / 31);
    u16 first = (g ? 16 : 13) - INK_COUNT;          // black and the inks only (PAL0 13-15 are the text's)
    for (u16 i = 0; i < 16; i++)
    {
        u16 from = i ? row[i] : 0;
        s16 want[3];
        for (u16 c = 0; c < 3; c++)
        {
            s16 v = (s16)kDac[(from >> (1 + 4 * c)) & 7] - sub[c];
            want[c] = v < 0 ? 0 : v;
        }
        u32 best = 0xFFFFFFFF; u8 at = 0;
        for (u16 j = 0; j < first + INK_COUNT; j = j ? j + 1 : first)
        {
            u16 to = j ? row[j] : 0;
            s32 dr = (s32)kDac[(to >> 1) & 7] - want[0], dg = (s32)kDac[(to >> 5) & 7] - want[1],
                db = (s32)kDac[(to >> 9) & 7] - want[2];
            u32 e = (u32)(dr * dr + dg * dg + db * db);
            if (e < best) { best = e; at = (u8)j; }
        }
        out[i] = at;
    }
}
// The colour the people of the screen subtract: a tint ($103C-$103E) for all, else each figure's own.
static u16 silScreenColor(void)
{
#ifdef NVL_OP_PORT_SIL_COLOR
    if (gSilColor != SIL_COLOR_DEFAULT) return gSilColor;
#endif
    return SIL_COLOR_BASE;
}
static u16 silColorOf(u16 sil)
{
#ifdef NVL_OP_PORT_SIL_COLOR
    if (gSilColor != SIL_COLOR_DEFAULT) return gSilColor;
#endif
    return sil_color[sil];
}
// The picture's table for the colour, made from the source colours by the converter
// (build_route_backgrounds.burn_tables); NULL for a colour it has none for (a tint).
static u8 burnStep(void)
{
#ifdef PORT_MORPHS
    return gMorph;
#else
    return 0;
#endif
}
static const u8 (*burnTableOf(u16 color))[16]
{
    for (u16 k = back_burn_first[curBg]; k < back_burn_first[curBg + 1]; k++)
        if (back_burn_color[k] == color && back_burn_step[k] == burnStep()) return back_burn[k];
    return NULL;
}
static void makeBurnTable(u16 color)
{
    const u16 (*palette)[16] = bgPaletteInked(curBg);
    const u8 (*made)[16] = burnTableOf(color);
    for (u16 g = 0; g < BG_PAL_COUNT; g++)
    {
        u8 nib[16];
        if (made) memcpy(nib, made[g], 16);
        else burnNibbles(nib, palette[g], g, color);
        u8 *row = burnByte[g];
        for (u16 hi = 0; hi < 16; hi++)
        {
            u8 h = (u8)(nib[hi] << 4);
            for (u16 lo = 0; lo < 16; lo++) *row++ = h | nib[lo];
        }
    }
}
// The other colour's table (16 nibbles a palette line), for figures not of the screen's colour.
static void makeNibbleTable(u8 (*nib)[16], u16 color)
{
    const u16 (*palette)[16] = bgPaletteInked(curBg);
    const u8 (*made)[16] = burnTableOf(color);
    for (u16 g = 0; g < BG_PAL_COUNT; g++)
        if (made) memcpy(nib[g], made[g], 16);
        else burnNibbles(nib[g], palette[g], g, color);
}
static inline u8 burnNibbleByte(const u8 *nib, u8 v) { return (u8)(nib[v >> 4] << 4 | nib[v & 15]); }

// The source draws or clears a person at speed 80 like a blind ($00:B0BC; MesenCE): eight
// phases a few frames apart, phase k changing the lines with y % 8 == k. Tiles are 8 lines
// high, so phase k writes row k of every changed cell (four bytes) straight to VRAM; the
// text goes on meanwhile. The picture's page stays in the window (curBg) throughout.
static u16 gSilBlindNext;                         // the next change: first phase << 8 | phase frames (0: at once)
static bool gBlindActive;
static u16 gBlindFrames, gBlindDue, gBlindPhase;
static u16 gBlindResume;                          // the script goes on from this frame
static bool gBlindHold;                           // ... while a finished blind holds it
static u16 gBlindOld[SIL_MAX_ACTIVE], gBlindOldN, gBlindWant[SIL_MAX_ACTIVE], gBlindWantN;

// A phase walks each silhouette's cells in turn instead of merging them: the removed
// ones put the picture's row back first, then the wanted ones burn their mask pixels.
// Where wanted ones overlap (or keep a cell burned before), the row is read back from
// VRAM and only this mask's pixels change, from the picture's pixels. Kept ones only
// redo cells a removed one has just restored.
#define BLIND_MAP_BYTES ((BACK_H * 32 + 7) / 8)        // cell = row * 32 + column
static u8 gBlindRestored[BLIND_MAP_BYTES], gBlindWritten[BLIND_MAP_BYTES], gBlindOldCell[BLIND_MAP_BYTES];

static inline bool blindBit(const u8 *map, u16 cell) { return (map[cell >> 3] >> (cell & 7)) & 1; }
static inline void blindSet(u8 *map, u16 cell) { map[cell >> 3] |= (u8)(1 << (cell & 7)); }

static bool blindHas(const u16 *list, u16 n, u16 sil)
{
    for (u16 i = 0; i < n; i++) if (list[i] == sil) return TRUE;
    return FALSE;
}


#if BACK_W == 32
#define BLIND_MAP(map, cell) (map)[cell]
#else
#define BLIND_MAP(map, cell) (map)[((cell) >> 5) * BACK_W + ((cell) & 31)]
#endif
#ifdef BACK_PACKED_TILES
#define BLIND_TILE(cell, li) (TILE_USER_INDEX + (cell))
#else
#define BLIND_TILE(cell, li) (TILE_USER_INDEX + (li))
#endif

// lens: the picture's lens or NULL. Each phase must fit its frames, so the phase without a lens
// is compiled apart (silBlindPhase) and costs what it did before the lens.
// On a solo entrance the unburned picture is the only input. Compile out all
// overlap tests in that hot loop so that even a large mask fits the phase.
static inline __attribute__((always_inline)) void silBlindPhaseWith(u16 p, const u16 *lens, bool solo)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT, *data = (vu32 *)VDP_DATA_PORT;
    const u16 *map = back_map[curBg];
    const u32 *rows = (const u32 *)back_tile_data[curBg] + p;   // row p of tile li: rows[li * 8]
    bool overlap = !solo && gBlindOldN && gBlindWantN;
    if (overlap)
    {
        memset(gBlindRestored, 0, sizeof(gBlindRestored));
        memset(gBlindWritten, 0, sizeof(gBlindWritten));
    }
    for (u16 i = 0; !solo && i < gBlindOldN; i++)
    {
        u16 sil = gBlindOld[i];
        if (blindHas(gBlindWant, gBlindWantN, sil)) continue;
        SilCursor sc;
        for (silStart(&sc, sil); sc.cell != SIL_END; silSkip(&sc))
        {
            u16 cell = sc.cell;
            u8 b = silRowsOf(&sc)[p];
            if (!b) continue;
            u16 word = BLIND_MAP(map, cell), li = word & 0x07FF;
            u32 plain = rows[(u32)li * 8];
            if (lens && lens[cell]) plain = lensRow(cell, word, p, plain);
            *ctrl = VDP_WRITE_VRAM_ADDR((u32)BLIND_TILE(cell, li) * 32 + p * 4);
            *data = plain;
            if (overlap) blindSet(gBlindRestored, cell);
        }
    }
    for (u16 j = 0; j < (solo ? 1 : gBlindWantN); j++)
    {
        u16 sil = gBlindWant[j];
        bool kept = !solo && blindHas(gBlindOld, gBlindOldN, sil);
        SilCursor sc;
        for (silStart(&sc, sil); sc.cell != SIL_END; silSkip(&sc))
        {
            u16 cell = sc.cell;
            u8 b = sc.full ? 0xFF : silRowsOf(&sc)[p];
            if (!b) continue;
            bool restored = overlap && blindBit(gBlindRestored, cell);
            if (kept && !restored) continue;
            u16 word = BLIND_MAP(map, cell), li = word & 0x07FF;
            u32 addr = (u32)BLIND_TILE(cell, li) * 32 + p * 4;
            const u8 *pic = (const u8 *)&rows[(u32)li * 8];
            u32 shown;
            if (lens && lens[cell]) { shown = lensRow(cell, word, p, *(const u32 *)pic); pic = (const u8 *)&shown; }
            const u8 *lut = burnByte[word >> 13];
            union { u32 l; u8 b[4]; } burned;
            burned.b[0] = lut[pic[0]]; burned.b[1] = lut[pic[1]];
            burned.b[2] = lut[pic[2]]; burned.b[3] = lut[pic[3]];
            u32 shownRow = burned.l;          // a whole row of the person replaces all eight dots
            if (b != 0xFF)
            {
                u32 cur = *(const u32 *)pic;
                if (overlap && (blindBit(gBlindWritten, cell) || (!restored && blindBit(gBlindOldCell, cell))))
                {
                    *ctrl = VDP_READ_VRAM_ADDR(addr);
                    cur = *data;
                }
                u32 m = blindNibbles[b];
                shownRow = (cur & ~m) | (burned.l & m);
            }
            *ctrl = VDP_WRITE_VRAM_ADDR(addr);
            *data = shownRow;
            if (overlap) blindSet(gBlindWritten, cell);
        }
    }
}

static void __attribute__((noinline)) silBlindPhase(u16 p)
{
    burnSync();                               // the rows it reads back must be the burned ones
    if (LENS_OF_PICTURE) silBlindPhaseWith(p, LENS_OF_PICTURE, FALSE);
    else if (!gBlindOldN && gBlindWantN == 1) silBlindPhaseWith(p, NULL, TRUE);
    else silBlindPhaseWith(p, NULL, FALSE);
}

static void silBlindDone(void)
{
    gActiveN = gBlindWantN;
    for (u16 i = 0; i < gBlindWantN; i++) gActiveSil[i] = gBlindWant[i];
    gBlindActive = FALSE;
}

// Called right after the VBlank work, so a phase is written from the top while the beam
// is still above the picture; phases follow the frame counter, not the calls.
static void silBlindTick(void)
{
    if (!gBlindActive || (s16)((u16)vtimer - gBlindDue) < 0) return;
    u8 page = gBankPage;                          // a frame of another load may hold its page
    bankSelect(back_bank[curBg]);
    silBlindPhase(gBlindPhase);
    bankSelect(page);
    if (++gBlindPhase == 8) { silBlindDone(); gBlindResume = (u16)vtimer + 2; gBlindHold = TRUE; }
    else gBlindDue += gBlindFrames;
}

// The source script waits for a blind and goes on two frames after its last phase
// (MesenCE: the next command at +2, the next glyph at +4).
static bool silBlindBusy(void)
{
    if (gBlindActive) return TRUE;
    // Only right after a blind: a 16-bit frame difference turns negative again 32768 frames on.
    if (gBlindHold && (s16)((u16)vtimer - gBlindResume) < 0) return TRUE;
    gBlindHold = FALSE;
    return FALSE;
}

static void __attribute__((noinline)) applySilSetInPage(const u16 *want, u16 wantN);
// A new change, picture or screen that cannot wait finishes a running blind at once.
static void silBlindFinish(void)
{
    if (!gBlindActive) return;
    bankSelect(back_bank[curBg]);
    gBlindActive = FALSE;
    for (u16 p = gBlindPhase; p < 8; p++) silBlindPhase(p);
    silBlindDone();
    gBlindHold = FALSE;
}

#ifdef BACK_PACKED_TILES
static u32 gBurnRun[32][8];                   // consecutive burned tiles, sent in one DMA
#endif
#ifdef PORT_BLADES
static void bladesStop(void);
static bool gBladeStarted;
#endif
// lens: the picture's lens or NULL; without one, applySilSetInPage runs the code it ran before the lens.
static inline __attribute__((always_inline)) void applySilSetWith(const u16 *want, u16 wantN, const u16 *lens)
{
    u16 nsil = back_nsil[curBg];
    if (nsil == 0)
        return;                                   // _S 背景でなければ何もしない
    if (wantN > SIL_MAX_ACTIVE) wantN = SIL_MAX_ACTIVE;
    u16 mainColor = silScreenColor(), other = mainColor;
    for (u16 j = 0; j < wantN; j++) if (silColorOf(want[j]) != mainColor) { other = silColorOf(want[j]); break; }
    makeBurnTable(mainColor);
    u8 otherNib[BG_PAL_COUNT][16];                 // a second colour's table (the stock), on the stack
    if (other != mainColor) makeNibbleTable(otherNib, other);
    // Cells whose old and new people are the same keep their tile when the colours and the step
    // are those of the burns in VRAM.
    u32 sig = (u32)mainColor << 16 ^ (u32)other << 1 ^ (u32)burnStep() << 24 ^ curBg;
    bool sameBurn = sig == gBurnSig;
    gBurnSig = sig;
    // 走査集合（旧 ∪ want）と、各要素が旧集合・want に含まれるか（want =マスクを焼く）を作る。
    u16 scan[SIL_MAX_ACTIVE * 2];
    bool inWant[SIL_MAX_ACTIVE * 2], inOld[SIL_MAX_ACTIVE * 2];
    u16 ptr[SIL_MAX_ACTIVE * 2];
    u16 sN = 0;
    for (u16 i = 0; i < gActiveN; i++) { scan[sN] = gActiveSil[i]; inWant[sN] = FALSE; inOld[sN] = TRUE; ptr[sN] = 0; sN++; }
    for (u16 j = 0; j < wantN; j++)
    {
        bool found = FALSE;
        for (u16 k = 0; k < sN; k++) if (scan[k] == want[j]) { inWant[k] = TRUE; found = TRUE; break; }
        if (!found) { scan[sN] = want[j]; inWant[sN] = TRUE; inOld[sN] = FALSE; ptr[sN] = 0; sN++; }
    }
    // Burned cells that follow each other on a row have consecutive VRAM tiles; they go
    // out in one DMA instead of one per cell.
#ifdef BACK_PACKED_TILES
    u32 (*burnRun)[8] = gBurnRun;
    u16 runStart = 0, runLen = 0;
#endif
    // セル番号でストリーミング k-way マージ（各 sil_cells は昇順前提）。at はマスクの次のセル、ptr はその番号目。
    SilCursor at[SIL_MAX_ACTIVE * 2];
    for (u16 i = 0; i < sN; i++) silStart(&at[i], scan[i]);
    for (;;)
    {
        u16 cell = SIL_END;
        for (u16 i = 0; i < sN; i++) if (at[i].cell < cell) cell = at[i].cell;
        if (cell == SIL_END) break;

        // The wanted masks of this cell: one bit per pixel and row; those of the second colour
        // go on top. Old masks only send the picture's tile again.
        u32 bitsL[2] = {0, 0}, bits2L[2] = {0, 0}, wasL[2] = {0, 0}, was2L[2] = {0, 0};
        u8 *bits = (u8 *)bitsL, *bits2 = (u8 *)bits2L;
        bool second = FALSE;
        u16 wantHere = 0;
        const u32 *preTile = NULL;  // this cell burned in ROM (rom_banks.py), for one silhouette
        u16 sil_last = 0;
        for (u16 i = 0; i < sN; i++)
        {
            SilCursor *sc = &at[i];
            if (sc->cell != cell) continue;
            const u8 *rows = silRowsOf(sc);
            if (inOld[i]) silOrRows(other != mainColor && silColorOf(scan[i]) == other ? was2L : wasL, rows);
            if (inWant[i])
            {
                if (other != mainColor && silColorOf(scan[i]) == other)
                {
                    silOrRows(bits2L, rows);
                    second = TRUE;
                }
                else silOrRows(bitsL, rows);
                wantHere++;
                if (sil_burned_on[scan[i]] == curBg)
                {
                    // A word for each of the mask's cells, right before it, numbers the cell's tile
                    // in the picture's burned tiles (rom_banks.pack).
                    u16 tile = (sil_cells[scan[i]] - sil_ncells[scan[i]])[ptr[i]];
                    preTile = back_burned[curBg] + (u32)tile * 8;
                    sil_last = scan[i];
                }
            }
            ptr[i]++;
            silSkip(sc);
        }

        if (sameBurn)
        {
            if (bitsL[0] == wasL[0] && bitsL[1] == wasL[1] && bits2L[0] == was2L[0] && bits2L[1] == was2L[1])
                continue;                         // its tile already shows these people
        }
        u16 cx = cell & 31, cy = cell >> 5;
        u16 word = back_map[curBg][cy * BACK_W + cx];
        u16 li = word & 0x07FF;
        const u8 *lut = burnByte[word >> 13];
        const u32 *src = (const u32 *)(back_tile_data[curBg] + (u32)li * 32);
#ifdef BACK_PACKED_TILES
        if (runLen && (cell != runStart + runLen || runLen == 32))
        {
            burnSend(burnRun[0], TILE_USER_INDEX + runStart, runLen);
            runLen = 0;
        }
        if (!runLen) runStart = cell;
        u32 *t32 = burnRun[runLen++];
#else
        u32 t32[8];
#endif
        bool lensed = lens && lens[cell];
#ifdef NVL_OP_PORT_SIL_COLOR
        if (gSilColor != SIL_COLOR_DEFAULT) preTile = NULL;   // burned in ROM with the figure's own colour
#endif
        if (preTile && wantHere == 1 && sil_burned_step[sil_last] != burnStep()) preTile = NULL;   // and its step
        if (wantHere == 1 && preTile && !lensed)   // burned in ROM without a lens
        {
            for (u16 r = 0; r < 8; r++) t32[r] = preTile[r];
        }
        else
        {
#if BACK_LENSES
        if (lensed)
        {
            u16 at = gLensCells[cell];
            if (at == LENS_CELL_BLACK) for (u16 r = 0; r < 8; r++) t32[r] = 0;
            else lensBytes((const u8 *)src, gLensMasks[at - 1], word >> 13, (u8 *)t32, 8);
        }
        else
#endif
        for (u16 r = 0; r < 8; r++) t32[r] = src[r];
        // A byte holds two pixels (left in the high nibble): replace the burned ones.
        u8 *t = (u8 *)t32;
        const u8 *nib = otherNib[word >> 13];
        for (u16 r = 0; r < 8; r++, t += 4)
        {
            u8 b = bits[r], b2 = second ? bits2[r] : 0;
            if (!(b | b2)) continue;
            for (u16 k = 0; k < 4; k++, b <<= 2, b2 <<= 2)
            {
                u8 v = t[k];
                u8 pair = b & 0xC0;
                if (pair)
                {
                    u8 burned = lut[v];
                    t[k] = pair == 0xC0 ? burned : pair == 0x80 ? (u8)((burned & 0xF0) | (v & 0x0F))
                                                                : (u8)((v & 0xF0) | (burned & 0x0F));
                }
                pair = b2 & 0xC0;
                if (pair)
                {
                    u8 burned = burnNibbleByte(nib, v);
                    u8 w = t[k];
                    t[k] = pair == 0xC0 ? burned : pair == 0x80 ? (u8)((burned & 0xF0) | (w & 0x0F))
                                                                : (u8)((w & 0xF0) | (burned & 0x0F));
                }
            }
        }
        }
#ifndef BACK_PACKED_TILES
        burnSend(t32, TILE_USER_INDEX + li, 1);
#endif
    }
#ifdef BACK_PACKED_TILES
    if (runLen) burnSend(burnRun[0], TILE_USER_INDEX + runStart, runLen);
#endif
    gActiveN = wantN;
    for (u16 i = 0; i < wantN; i++) gActiveSil[i] = want[i];
}

static void __attribute__((noinline)) applySilSetInPage(const u16 *want, u16 wantN)
{
    if (LENS_OF_PICTURE) applySilSetWith(want, wantN, LENS_OF_PICTURE);
    else applySilSetWith(want, wantN, NULL);
}

// 背景のページを窓へ出し、変換時の組にないマスク（この窓に無い）を除いてから焼く。
// 除いたマスクは旧集合にも残さない。
static void applySilSet(const u16 *want, u16 wantN)
{
#ifdef PORT_BLADES
    if (gBladeStarted) bladesStop();          // the blades stage their tiles in gBurnRun once they turn
#endif
    if (back_nsil[curBg] == 0)
        return;
    bankSelect(back_bank[curBg]);                 // 背景と、そこに焼くマスクは同じページ
    if (wantN > SIL_MAX_ACTIVE) wantN = SIL_MAX_ACTIVE;
    u16 kept[SIL_MAX_ACTIVE], keptN = 0;
    for (u16 j = 0; j < wantN; j++)
    {
        if (sil_bank[want[j]] == back_bank[curBg]) kept[keptN++] = want[j];
        else port_bank_miss++;
    }
    u16 blind = gSilBlindNext;
    gSilBlindNext = 0;
    if (blind && !gScreenBlack && !gBgPreloaded)
    {
        makeBurnTable(silScreenColor());          // (a figure of another colour takes this one in a blind)
        gBlindOldN = gActiveN;
        for (u16 i = 0; i < gActiveN; i++) gBlindOld[i] = gActiveSil[i];
        gBlindWantN = keptN;
        for (u16 i = 0; i < keptN; i++) gBlindWant[i] = kept[i];
        // The first phase (arg >> 8) frames after the command, then one every (arg & 0xFF).
        memset(gBlindOldCell, 0, sizeof(gBlindOldCell));
        for (u16 i = 0; i < gBlindOldN; i++)
        {
            SilCursor sc;
            for (silStart(&sc, gBlindOld[i]); sc.cell != SIL_END; silSkip(&sc)) blindSet(gBlindOldCell, sc.cell);
        }
        gBlindFrames = blind & 0xFF; gBlindPhase = 0; gBlindActive = TRUE;
        gBurnSig = 0xFFFFFFFF;                // it burns by rows; the next change burns every cell
        gBlindDue = (u16)vtimer + ((blind >> 8) ? (blind >> 8) : 2);
        return;
    }
    applySilSetInPage(kept, keptN);
}
#endif

// シルエット焼き込み。arg の最上位ビット(SIL_ADD_FLAG)が立っていれば現在の集合へ追加重ね合わせ、
// 立っていなければ差し替え（その 1 枚に置き換え）。BG 直後で未表示なら隠して読み込んでから焼く。
static void burnSilhouette(u16 arg)
{
#if SIL_COUNT == 0
    (void)arg;
    return;
#else
    silBlindFinish();
    bool add   = (arg & SIL_ADD_FLAG) != 0;
    bool defer = (arg & SIL_DEFER_FLAG) != 0;       // 後続あり＝まだ合成しない（複数指定を 1 パスへ）
    u16 n = arg & SIL_ID_MASK;
    if (n >= SIL_COUNT)
        return;
    // 保留集合の初期化（グループ先頭の 1 つ目）。ここで BG 直後の隠し読み込みも行う。
    if (!gWantInit)
    {
        if (pendingBg != curBg || !bgLoaded)
        {
            loadBackgroundTilesHidden(pendingBg);
            curBg = pendingBg;
            bgLoaded = TRUE;
            gActiveN = 0;
            gBgPreloaded = TRUE;
        }
        if (add)                                    // 追加: 現在の集合を土台にする
        {
            gWantN = 0;
            for (u16 i = 0; i < gActiveN && gWantN < SIL_MAX_ACTIVE; i++) gWantSil[gWantN++] = gActiveSil[i];
        }
        else                                        // 差し替え: 空から積む
        {
            gWantN = 0;
        }
        gWantInit = TRUE;
    }
    bool has = FALSE;
    for (u16 i = 0; i < gWantN; i++) if (gWantSil[i] == n) has = TRUE;
    if (!has && gWantN < SIL_MAX_ACTIVE) gWantSil[gWantN++] = n;
    if (!defer)                                     // グループ最後 → まとめて 1 パス適用（ちらつかない）
    {
        applySilSet(gWantSil, gWantN);
        gWantInit = FALSE;
    }
#endif
}

// シルエット 1 枚を集合から外して再合成する（そのセルは元背景へ戻り、残りは合成し直す）。
static void unburnSilhouette(u16 arg)
{
#if SIL_COUNT == 0
    (void)arg;
    return;
#else
    silBlindFinish();
    u16 n = arg & 0x7FFF;
    u16 want[SIL_MAX_ACTIVE];
    u16 wantN = 0;
    for (u16 i = 0; i < gActiveN; i++)
        if (gActiveSil[i] != n && wantN < SIL_MAX_ACTIVE) want[wantN++] = gActiveSil[i];
    applySilSet(want, wantN);
#endif
}

// フェード速度コード（0=通常 / 1=少しゆっくり / 2=とてもゆっくり / 3=速い）→ フレーム数。
static u16 fadeFrames(u16 speed)
{
    if (speed & 0x2000) return speed & 0x1FFF;   // a measured length (picture-effect fades)
    return (speed == 3) ? FAST_FADE_FRAMES
         : (speed == 2) ? VERY_SLOW_FADE_FRAMES
         : (speed == 1) ? SLOW_FADE_FRAMES
         : FADE_FRAMES;
}

#ifdef PORT_SFX_COUNT
volatile u16 port_choice_active, port_choice_selected;
static u16 gChosen;   // the option taken at the last choice (PORT_ON_CHOICE)

volatile u16 port_sfx_started, port_sfx_failed, port_sfx_last;
volatile u16 port_sfx_loop_armed, port_sfx_switch_queued, port_sfx_switch_delay;
// One counter a sound, for the checks that watch the loop descriptor being armed (tests/test_sfx_
// markers.py; no play of the story reads it). A byte each: the count is looked at for being zero or
// one, so the wrap at 256 carries nothing, and the sounds the epilogue's ways brought would have
// taken the work RAM past the DMA buffers as words (202 sounds, 2026-12-10).
volatile u8 port_sfx_armed_count[PORT_SFX_COUNT];
static const SoundPCMChannel portSfxChannel[] = {SOUND_PCM_CH2, SOUND_PCM_CH3, SOUND_PCM_CH1};
static volatile u16 portSfxPlaying[3] = {0xFFFF, 0xFFFF, 0xFFFF};
static u32 portSfxStartedAt[3];
static u32 portSfxInitialOffset[3];
static u16 portSfxMarkerRead[3];
static const PortSfx *portSfxReload[3];
static u16 portSfxPending = 0xFFFF;
static u16 portSfxPendingDelay;
static u32 portSfxPendingAt;
static bool portSfxPendingResume;
// A sound held back for a frame so that its window can change page (pcmReady), one per slot: the
// slot's next sound would replace it anyway. Its own place, not portSfxPending, which a timed
// ambience switch uses and a scene's ambience clears: sharing it lost a one-shot held back in the
// frame an ambience started. Bit 15 of the id is the layer, bit 14 a resume.
static u16 portSfxDeferId[3] = {0xFFFF, 0xFFFF, 0xFFFF};
static u16 portSfxDeferAt[3];         // the frame it was held back in (low 16 bits)
static u8 portSfxDeferCount[3];       // 窓を替えるために鳴らし直しを待った回数（続けて数える）
static volatile bool portSfxLayerRestart;

// XGM2 plays about 110.7 half-rate samples per NTSC frame in BlastEM. Scale
// by 313/262 scanlines for PAL. Keep the fraction across each loop wrap so
// the playback commands stay on the original PCM timeline.
#define SFX_SAMPLE_UNITS 224UL
typedef struct {
    u32 phase, frame;
    u16 step, next, firstLoop;
} PortSfxTimeline;
static PortSfxTimeline portSfxTimeline[3];

// 効果音の PCM は、スロットごとに別の切り替え窓のページに置く（scripts/pcm_banks.py）：
// 一発ものは $300000〜$37FFFF（$A130FD）、場面の環境音は $280000〜$2FFFFF（$A130FB）。
// 鳴っている間 Z80 がそのページを読み続けるので、窓を替えるのは次の音を鳴らす瞬間だけにする。
// 替えた瞬間に前の音がまだ鳴っていると、Z80 が新しい命令を読むまで古い番地で新しいページを読む。
// Writing a window's page register. A test takes it over to watch the writes (tests/test_pcm_windows.py).
#ifndef PORT_PCM_WRITE
#ifdef PORT_EVERDRIVE_SSF
#define PORT_PCM_WRITE(reg, page) (*(vu16 *)((reg) - 1) = (page))   // CTRL6/CTRL5 take a word write
#else
#define PORT_PCM_WRITE(reg, page) (*(vu8 *)(reg) = (u8)(page))
#endif
#endif

// Z80 は鳴っている間そのページをROMから直に読むので、窓のページは、その窓で何も鳴っていない
// ときにしか替えられない。どちらの窓でも、別のページの音を鳴らすときはそのスロットを止めて
// 1フレーム待ち（portServiceSfx が鳴らし直す）、Z80 がページを手放してから替える。
// 詰め方は、続けて鳴る音を同じページにまとめて待ちを減らすが（pcm_banks.close_plays）、
// つながり全部が1ページに収まらない所では替えが要る（一発ものは全曲ぶんで4ページあり、
// 2026-12-08に弟切草のテレビの道で2回出た）。
// 同じ音の変化（$1047 の切り替えとフェードの尾）は同じページに入るので、待ちは入らない。
#if defined(PORT_PCM_BANK_FIRST) || defined(PORT_AMB_BANK_FIRST)
#define PORT_PCM_WINDOWS
volatile u16 port_pcm_switch;         // 窓を替えた回数
volatile u16 port_pcm_quiesce;        // 替える前に鳴っている音を止めて待った回数
volatile u16 port_pcm_cut;            // 待っても止まらず替えた回数（検証用。0 のはず）

typedef struct { u32 reg; u16 channels; u8 page; } PortPcmWindow;
#define PORT_PCM_PAGE_NONE ((u8)PORT_PCM_NO_PAGE)   // どの窓も持てない番号＝「まだ分からない」
static PortPcmWindow portPcmWindows[] = {
#ifdef PORT_AMB_BANK_FIRST
    {PORT_AMB_BANK_REGISTER, 0, PORT_PCM_PAGE_NONE},
#endif
#ifdef PORT_PCM_BANK_FIRST
    {PORT_PCM_BANK_REGISTER, 0, PORT_PCM_PAGE_NONE},
#endif
};
#define PORT_PCM_WINDOW_COUNT (sizeof(portPcmWindows) / sizeof(*portPcmWindows))

// 起動のたびに呼ぶ（main）。覚えているページを捨てて、最初の音で必ずレジスタを書かせる。
// ソフトリセットでは、SGDK の `_reset_entry` が RAM も初期値付きの変数も戻さず、カートリッジの
// レジスタもそのままなので、覚えている番号と実物が食い違いうる（拡張版は起動時に恒等の割り当てを
// 書くので必ず食い違う）。これで、カートリッジがリセットでレジスタを戻すかどうかに関わらず正しくなる。
static void pcmForgetPages(void)
{
    for (u16 i = 0; i < PORT_PCM_WINDOW_COUNT; i++)
    {
        portPcmWindows[i].page = PORT_PCM_PAGE_NONE;
        portPcmWindows[i].channels = 0;   // Z80 はリセットで止まるので、読んでいるものはない
    }
}

// ページ番号はROMの中の位置そのもの（pcm_banks.first_bank_of）なので、どの窓のページかが分かる。
static PortPcmWindow *pcmWindowOf(u16 page)
{
#ifdef PORT_AMB_BANK_FIRST
    if (page < PORT_AMB_BANK_FIRST + PORT_AMB_BANK_PAGES) return &portPcmWindows[0];
#endif
    return &portPcmWindows[PORT_PCM_WINDOW_COUNT - 1];
}
#endif

// 窓を替えずに鳴らせるか。替えるのに前の音を止める必要があれば、止めて FALSE を返す
// （呼び出し側が次のフレームに鳴らし直す）。
static bool pcmReady(u16 page)
{
#ifdef PORT_PCM_WINDOWS
    if (page == PORT_PCM_NO_PAGE) return TRUE;
    PortPcmWindow *window = pcmWindowOf(page);
    if ((u8)page == window->page) return TRUE;
    u16 sounding = window->channels;      // このページを読んでいるチャンネル（替える前に止める）
    if (!sounding || !XGM2_isPlayingPCM(sounding)) return TRUE;
    for (u16 ch = 0; ch < 4; ch++)
        if (sounding & (1 << ch)) XGM2_stopPCM((SoundPCMChannel)ch);
    port_pcm_quiesce++;
    return FALSE;
#else
    (void)page;
    return TRUE;
#endif
}

static void pcmSelect(u16 page, SoundPCMChannel channel)
{
#ifdef PORT_PCM_WINDOWS
    u16 mask = 1 << channel;
    if (page == PORT_PCM_NO_PAGE)
    {
        for (u16 i = 0; i < PORT_PCM_WINDOW_COUNT; i++) portPcmWindows[i].channels &= ~mask;
        return;
    }
    PortPcmWindow *window = pcmWindowOf(page);
    for (u16 i = 0; i < PORT_PCM_WINDOW_COUNT; i++)
        if (&portPcmWindows[i] != window) portPcmWindows[i].channels &= ~mask;
    if ((u8)page != window->page)
    {
        if (window->channels && XGM2_isPlayingPCM(window->channels))
            port_pcm_cut++;               // 待っても止まらなかった（portSfxDeferPlay が4回で諦める）
        PORT_PCM_WRITE(window->reg, page);
        window->page = (u8)page;
        port_pcm_switch++;
    }
    window->channels |= mask;
#else
    (void)page;
    (void)channel;
#endif
}

// Where sample `offset` of a sound is. A sound kept as codes (PortSfx.vq, scripts/pcm_vq.py) has a
// byte for two samples, and its codes go on past their 32 KB bank 512 bytes into the next one, after
// that bank's codebook.
static u32 portSfxAddress(const PortSfx *effect, u32 offset)
{
    u32 address = (u32)effect->data;
    if (!effect->vq) return address + offset;
    u32 codes = offset >> 1, room = 0x8000UL - (address & 0x7FFF);
    if (codes < room) return address + codes;
    codes -= room;
    u16 banks = (u16)(codes / 0x7E00);
    return (address & ~0x7FFFUL) + 0x8000UL * (banks + 1) + 0x200 + (codes - banks * 0x7E00UL);
}

// 効果音の PCM を鳴らす唯一の入口。窓のページを選んでから XGM2 に渡す。
static bool portSfxPlayPCM(const PortSfx *effect, u32 offset, u32 length, SoundPCMChannel channel, u16 loop)
{
    pcmSelect(effect->page, channel);
    if (effect->vq)
    {
        // The driver starts codes on XGM2_PCM_START_ALIGN-byte boundaries, which is every 128 samples:
        // a start between two goes back to the one before (the converter's starts are all on them,
        // compile_port.vq_starts).
        u16 back = offset & (2 * XGM2_PCM_START_ALIGN - 1);
        return XGM2_playPackedPCMEx((const u8 *)portSfxAddress(effect, offset - back), length + back,
                                    channel, 15, effect->half, loop);
    }
    return XGM2_playPCMEx(effect->data + offset, length, channel, 15, effect->half, loop);
}

static u32 portSfxTimelineWrap(const PortSfx *effect, u32 phase)
{
    u32 end = effect->timeline_size * SFX_SAMPLE_UNITS;
    if (phase < end) return phase;
    u32 start = effect->loop_offset * SFX_SAMPLE_UNITS;
    return start + (phase - end) % (end - start);
}

static void portSfxResetTimeline(const PortSfx *effect, u16 slot, u32 offset)
{
    PortSfxTimeline *timeline = &portSfxTimeline[slot];
    u16 halfRate = IS_PAL_SYSTEM ? 29624 : 24797;
    timeline->step = halfRate * (effect->half ? 1 : 2);
    timeline->phase = offset * SFX_SAMPLE_UNITS + timeline->step / 2;
    timeline->frame = vtimer;
    u16 firstLoop = 0;
    while (firstLoop < effect->segment_count && effect->segments[firstLoop].start < effect->loop_offset)
        firstLoop++;
    timeline->firstLoop = firstLoop;
    timeline->next = offset ? firstLoop : 0;
}

// A sound that plays once (build_route_sfx.pack_silences) ends with its timeline, which keeps the
// sound's whole length: its phase stays at the end, and a wait for it ends there (portWaitSfx).
static bool portSfxTimelineOver(const PortSfx *effect, u16 slot)
{
    const PortSfxTimeline *timeline = &portSfxTimeline[slot];
    return !effect->loop &&
        timeline->phase + (vtimer - timeline->frame) * timeline->step >= effect->timeline_size * SFX_SAMPLE_UNITS;
}

static void portSfxServiceTimeline(const PortSfx *effect, u16 slot)
{
    PortSfxTimeline *timeline = &portSfxTimeline[slot];
    u32 now = vtimer;
    u32 phase = timeline->phase + (now - timeline->frame) * timeline->step;
    u32 end = effect->timeline_size * SFX_SAMPLE_UNITS;
    if (phase >= end && !effect->loop) phase = end;
    else if (phase >= end) {
        phase = portSfxTimelineWrap(effect, phase);
        timeline->next = timeline->firstLoop;
    }
    timeline->phase = phase;
    timeline->frame = now;

    const PortSfxSegment *segment = NULL;
    while (timeline->next < effect->segment_count &&
           effect->segments[timeline->next].start * SFX_SAMPLE_UNITS <= phase)
        segment = &effect->segments[timeline->next++];
    if (!segment) return;

    // If a frame was missed, skip expired segments, in whole blocks of 256 samples as the
    // segments are laid out.
    u32 late = phase - segment->start * SFX_SAMPLE_UNITS;
    u16 rounding = timeline->step / 2;
    u32 skip = late > rounding ? ((late - rounding) / (256 * SFX_SAMPLE_UNITS)) * 256 : 0;
    if (skip < segment->size &&
        !portSfxPlayPCM(effect, segment->offset + skip, segment->size - skip, portSfxChannel[slot], FALSE))
        port_sfx_failed++;
}

// The music's stop silenced a segmented layer (portRestartLayer): its timeline goes on, and the
// segment sounding at the stop plays again from where it has got to. Starting the timeline again
// from its loop put a tick of the lounge's clock right after the last one (2026-11-24).
static void portSfxResumeTimeline(const PortSfx *effect, u16 slot)
{
    PortSfxTimeline *timeline = &portSfxTimeline[slot];
    u32 now = vtimer;
    u32 phase = portSfxTimelineWrap(effect, timeline->phase + (now - timeline->frame) * timeline->step);
    timeline->phase = phase;
    timeline->frame = now;
    u16 first = phase >= effect->loop_offset * SFX_SAMPLE_UNITS ? timeline->firstLoop : 0;
    u16 next = first;
    while (next < effect->segment_count && effect->segments[next].start * SFX_SAMPLE_UNITS <= phase) next++;
    if (next > first) {
        const PortSfxSegment *last = &effect->segments[next - 1];
        if (phase < (last->start + last->size) * SFX_SAMPLE_UNITS) next--;   // portSfxServiceTimeline seeks into it
    }
    timeline->next = next;
}

static u16 portSfxReleasePhase(const PortSfx *effect, u16 slot)
{
    const PortSfx *base = &PORT_SFX[effect->release_parent];
    u32 size = base->segment_count ? base->timeline_size : base->size;
    u32 cycle = size - base->loop_offset;
    u32 phase;
    if (base->segment_count) {
        const PortSfxTimeline *timeline = &portSfxTimeline[slot];
        u32 elapsed = (vtimer - timeline->frame) * timeline->step;
        phase = portSfxTimelineWrap(base, timeline->phase + elapsed) / SFX_SAMPLE_UNITS;
    } else {
        phase = portSfxInitialOffset[slot] + (vtimer - portSfxStartedAt[slot]) * 110UL;
        if (phase >= size) phase = base->loop_offset + (phase - base->loop_offset) % cycle;
    }
    u32 best = 0xFFFFFFFFUL;
    u16 variant = 0;
    for (u16 i = 0; i < effect->release_count; i++) {
        u32 candidate = effect->release_phases[i];
        if (phase >= base->loop_offset && candidate < base->loop_offset) continue;
        u32 distance = phase >= candidate ? phase - candidate : candidate - phase;
        if (phase >= base->loop_offset && distance > cycle / 2) distance = cycle - distance;
        if (distance < best) {
            best = distance;
            variant = i;
        }
    }
    return variant;
}

#ifdef PORT_JINGLE_CASES
// A jingle (converter data/audio, "jingles"): a song that plays once in place of an effect's PCM.
static u16 portSfxJingleFrames[3];      // not zero while the slot's sound is a jingle

static u16 portJingleSong(u16 id, u16 *frames)
{
    switch (id)
    {
        PORT_JINGLE_CASES
    }
    return 0xFFFF;
}

static bool portPlayJingle(u16 id, u16 slot)
{
    u16 frames = 0;
    u16 song = portJingleSong(id, &frames);
    // It would cut the BGM, or the rest of its fade: the PCM plays there instead.
    if (song == 0xFFFF || curBgmId != 0xFFFF || port_bgm_fade_active) return FALSE;
    XGM2_stopPCM(portSfxChannel[slot]);     // as its PCM would replace the slot's sound
    playBgm(song);
    curBgmId = 0xFFFF;                      // not the scene's BGM: nothing to resume, stop or fade
    portSfxJingleFrames[slot] = frames;
    return TRUE;
}
#endif

// 窓のページを替えるのに前の音を止めたら、Z80 がページを手放す次のフレームに鳴らし直す。
// 待ちが続くときは諦めて鳴らす（pcmSelect が port_pcm_cut に数える）。
static bool portSfxDeferPlay(u16 id, bool resume, u16 slot)
{
    if (portSfxDeferCount[slot] >= 4) return FALSE;
    portSfxDeferCount[slot]++;
    portSfxDeferId[slot] = id | (resume ? 0x4000 : 0);
    portSfxDeferAt[slot] = (u16)vtimer;
    return TRUE;
}

static bool portSfxDeferred(u16 id)
{
    for (u16 slot = 0; slot < 3; slot++)
        if (portSfxDeferId[slot] != 0xFFFF && (portSfxDeferId[slot] & 0x3FFF) == id) return TRUE;
    return FALSE;
}

static void portPlaySfxNow(u16 id, bool resume)
{
    bool layer = (id & 0x8000) != 0;
    id &= 0x7FFF;
    const PortSfx *effect = &PORT_SFX[id];
    u16 slot = layer ? 2 : effect->ambience;
    SoundPCMChannel channel = portSfxChannel[slot];
    u32 offset = resume ? effect->loop_offset : 0;
    bool segmented = effect->segment_count != 0;
    u32 length = segmented ? 0 : effect->size - offset;
    u16 sourceSlot = slot;
    if (effect->release_count) {
        for (sourceSlot = 0; sourceSlot < 3; sourceSlot++)
            if (portSfxPlaying[sourceSlot] == effect->release_parent) break;
        if (sourceSlot == 3) return;
        u16 phase = portSfxReleasePhase(effect, sourceSlot);
        length = effect->release_bytes;
        // Two variants can share silence: the second ends at the end of the stored PCM.
        offset = effect->release_count == 2 && phase ? effect->size - length : length * phase;
    }
    bool jingle = FALSE;
#ifdef PORT_JINGLE_CASES
    if (!segmented && !resume && !effect->release_count) jingle = portPlayJingle(id, slot);
#endif
    if (!jingle && !pcmReady(effect->page)
            && portSfxDeferPlay(id | (layer ? 0x8000 : 0), resume, slot))
        return;
    portSfxDeferCount[slot] = 0;
    portSfxDeferId[slot] = 0xFFFF;            // a sound held back on the slot gives way to this one
    if (segmented || jingle || portSfxPlayPCM(effect, offset, length, channel, effect->loop))
    {
#ifdef PORT_JINGLE_CASES
        if (!jingle) portSfxJingleFrames[slot] = 0;
#endif
        if (sourceSlot != slot) {
            XGM2_stopPCM(portSfxChannel[sourceSlot]);
            portSfxPlaying[sourceSlot] = 0xFFFF;
            portSfxReload[sourceSlot] = NULL;
        }
        if (slot == 2 || sourceSlot == 2) portSfxLayerRestart = FALSE;
        if (slot == 1 || sourceSlot == 1) portSfxPending = 0xFFFF;
        portSfxReload[slot] = !segmented && effect->loop_offset && !resume ? effect : NULL;
        portSfxPlaying[slot] = id;
        portSfxStartedAt[slot] = vtimer;
        portSfxInitialOffset[slot] = offset;
        portSfxMarkerRead[slot] = 0;
        if (segmented) {
            XGM2_stopPCM(channel);
            portSfxResetTimeline(effect, slot, offset);
            portSfxServiceTimeline(effect, slot);
        }
        port_sfx_last = id;
        port_sfx_started++;
    }
    else port_sfx_failed++;
}

// A layered ambience plays on the music's PCM channel (slot 2): stopping the music silences it,
// so it starts again (the clock of the lounge, whose layer starts while the BGM before it still
// fades out). A segmented one keeps its timeline (portSfxResumeTimeline), others restart the loop.
static void portRestartLayer(void)
{
    u16 id = portSfxPlaying[2];
    if (id == 0xFFFF) return;
    const PortSfx *effect = &PORT_SFX[id];
    // Only a loop goes on after the stop. A finished sound stays named in the slot (the clock's
    // fade tail, 103): replaying it at each music stop doubled the lounge's clock (2026-11-24).
    if (!effect->loop) { portSfxPlaying[2] = 0xFFFF; return; }
    if (effect->segment_count) {
        // The BGM fade can finish inside V-Int. Let the foreground resume
        // the timeline together with all the other segment updates.
        portSfxLayerRestart = TRUE;
        return;
    }
    portSfxPlayPCM(effect, effect->loop_offset, effect->size - effect->loop_offset, portSfxChannel[2],
                   effect->loop);
}

static void portPlaySfx(u16 id)
{
    u16 index = id & 0x7FFF;
    if (index >= PORT_SFX_COUNT) return;
    const PortSfx *effect = &PORT_SFX[index];
    u16 delay = effect->switch_delay;
    // A switch times itself from the sound it replaces: the ambience's, or the layer's (id | 0x8000).
    u16 base = (id & 0x8000) ? 2 : 1;
    if (effect->switch_count && portSfxPlaying[base] != 0xFFFF) {
        u32 age = (vtimer - portSfxStartedAt[base]) * 16;
        if (effect->switch_first) age += portSfxInitialOffset[base] * 16 / 110;
        u32 next = 0xFFFFFFFFUL;
        for (u16 i = 0; i < effect->switch_count; i++) {
            u32 point = effect->switch_points[i];
            u32 wait;
            if (age <= point) wait = point - age;
            else {
                u32 phase = (age - point) % effect->switch_period;
                wait = phase ? effect->switch_period - phase : 0;
            }
            if (wait < next) next = wait;
        }
        if (effect->switch_first && age <= effect->switch_points[0])
            next = effect->switch_first * 16UL - age;
        delay = (next + 15) >> 4;
    }
    if (delay) {
        portSfxPending = id;
        portSfxPendingAt = vtimer;
        portSfxPendingDelay = delay;
        portSfxPendingResume = FALSE;
        port_sfx_switch_delay = delay;
        port_sfx_switch_queued++;
    } else portPlaySfxNow(id, FALSE);
}

static void portServiceSfx(void)
{
    for (u16 slot = 0; slot < 3; slot++) {
        u16 held = portSfxDeferId[slot];
        if (held != 0xFFFF && (u16)((u16)vtimer - portSfxDeferAt[slot]) >= 1) {
            portSfxDeferId[slot] = 0xFFFF;
            portPlaySfxNow(held & ~0x4000, (held & 0x4000) != 0);
        }
    }
    if (portSfxPending != 0xFFFF &&
            vtimer - portSfxPendingAt >= portSfxPendingDelay) {
        u16 id = portSfxPending;
        bool resume = portSfxPendingResume;
        portSfxPending = 0xFFFF;
        portSfxPendingResume = FALSE;
        portPlaySfxNow(id, resume);
    }
    if (Z80_isBusTaken()) return;
    bool restart = portSfxLayerRestart;
    if (restart) portSfxLayerRestart = FALSE;
    for (u16 slot = 0; slot < 3; slot++) {
        u16 id = portSfxPlaying[slot];
        if (id == 0xFFFF) continue;
        const PortSfx *effect = &PORT_SFX[id];
        if (!effect->segment_count) continue;
        if (slot == 2 && restart) portSfxResumeTimeline(effect, slot);
        portSfxServiceTimeline(effect, slot);
    }
    if (!portSfxReload[1] && !portSfxReload[2]) return;

    // SGDK 2.11 XGM2: once a PCM command is consumed, the current
    // address/count are private to the mixer. Only the descriptor
    // reloaded at wrap is changed. Respect the command and PCM-args locks.
    while (GET_VCOUNTER >= 224 && GET_VCOUNTER < 226) {}
    SYS_disableInts();
    bool alreadyTaken = Z80_getAndRequestBus(TRUE);
    u8 access = *(vu8 *)(Z80_RAM + 0x160);
    u8 commands = *(vu8 *)Z80_DRV_COMMAND;
    u8 status = *(vu8 *)Z80_DRV_STATUS;
    for (u16 slot = 1; slot < 3 && !(access & 3); slot++) {
        const PortSfx *effect = portSfxReload[slot];
        if (!effect) continue;
        u16 channel = portSfxChannel[slot];
        u8 bit = 1 << channel;
        if ((commands & bit) || !(status & bit)) continue;
        u32 address = portSfxAddress(effect, effect->loop_offset);
        u32 blocks = (effect->size - effect->loop_offset) >> (effect->half ? 5 : 6);
        // The three external PCM entries are at the end of the XGM2 sample ID table.
        vu8 *descriptor = (vu8 *)(Z80_RAM + 0x1C00 + 0x1F4 + 4 * channel);
        // address / 256, with address bits 6-7 in its top two bits (XGM2_PCM_START_ALIGN)
        descriptor[0] = address >> 8;
        descriptor[1] = ((address >> 16) & 0x3F) | (address & 0xC0);
        descriptor[2] = blocks;
        descriptor[3] = blocks >> 8;
        portSfxReload[slot] = NULL;
        port_sfx_loop_armed++;
        port_sfx_armed_count[portSfxPlaying[slot]]++;
    }
    if (!alreadyTaken) Z80_releaseBus();
    SYS_enableInts();
}
static bool portSfxPcmBusy(u16 mask)
{
    SYS_disableInts();
    bool alreadyTaken = Z80_getAndRequestBus(TRUE);
    u8 flags = *(vu8 *)Z80_DRV_COMMAND | *(vu8 *)Z80_DRV_STATUS;
    // XGM2 clears COMMAND before publishing STATUS, with ACCESS_CMD set.
    bool updating = (*(vu8 *)(Z80_RAM + 0x160) & 1) != 0;
    if (!alreadyTaken) Z80_releaseBus();
    SYS_enableInts();
    return (flags & mask) || updating;
}

// SFC marker barriers are not user input waits. Keep servicing the display
// while rejecting the advance until a marker or finite end.
volatile u16 port_sfx_wait_active;
static void portWaitSfx(u16 id)
{
    port_sfx_wait_active = 1;
    NVL_setAdvanceBlocked(TRUE);
    while (portSfxPending == id || portSfxDeferred(id)) {
        bgFadeTick(); snowTick(FALSE); doVBlankFrame();
    }
    // Allow the asynchronous Z80 command to become visible before querying it.
    doVBlankFrame();
    for (u16 slot = 0; slot < 3; slot++) if (portSfxPlaying[slot] == id)
    {
        const PortSfx *effect = &PORT_SFX[id];
        u16 marker = portSfxMarkerRead[slot];
        if (marker < effect->marker_count) {
            while (vtimer - portSfxStartedAt[slot] < effect->markers[marker]) {
                bgFadeTick(); snowTick(FALSE); doVBlankFrame();
            }
            // SFC reads and clears the entire pending counter. A slow reader
            // consumes all markers already produced, not one per button press.
            do { marker++; } while (marker < effect->marker_count &&
                vtimer - portSfxStartedAt[slot] >= effect->markers[marker]);
            portSfxMarkerRead[slot] = marker;
            continue; // Keep this sound tracked for subsequent marker waits.
        }
        u16 mask = 1 << portSfxChannel[slot];
        u16 least = PORT_SFX[id].marker_min_frames;
#ifdef PORT_JINGLE_CASES
        // No PCM to ask: a jingle is waited for as long as its PCM lasts.
        if (portSfxJingleFrames[slot] > least) least = portSfxJingleFrames[slot];
#endif
        // A timeline waits for its end (a loop's never comes), then for the PCM still sounding.
        while (portSfxPlaying[slot] == id &&
               ((effect->segment_count && !portSfxTimelineOver(effect, slot)) || portSfxPcmBusy(mask)
                || vtimer - portSfxStartedAt[slot] < least)) {
            bgFadeTick(); snowTick(FALSE); doVBlankFrame();
        }
        if (portSfxPlaying[slot] == id) portSfxPlaying[slot] = 0xFFFF;
    }
    NVL_setAdvanceBlocked(FALSE);
    port_sfx_wait_active = 0;
}
static void portStopSfx(u16 id)
{
    for (u16 slot = 0; slot < 3; slot++)
        if (portSfxDeferId[slot] != 0xFFFF && (portSfxDeferId[slot] & 0x3FFF) == id) portSfxDeferId[slot] = 0xFFFF;
    if (portSfxPending != 0xFFFF && (portSfxPending & 0x7FFF) == id) {
        id = portSfxPlaying[(portSfxPending & 0x8000) ? 2 : 1];
        portSfxPending = 0xFFFF;
        if (id == 0xFFFF) return;
    }
    for (u16 slot = 0; slot < 3; slot++) if (portSfxPlaying[slot] == id)
    {
        XGM2_stopPCM(portSfxChannel[slot]);
#ifdef PORT_JINGLE_CASES
        if (portSfxJingleFrames[slot] && curBgmId == 0xFFFF && !port_bgm_fade_active) XGM2_stop();
        portSfxJingleFrames[slot] = 0;
#endif
        portSfxPlaying[slot] = 0xFFFF;
        portSfxReload[slot] = NULL;
        if (slot == 2) portSfxLayerRestart = FALSE;
        if (slot == 1) portSfxPending = 0xFFFF;
    }
}
#endif

// SFX 効果音（XGM2 raw PCM）。表 NVL_SFX は script.h（gennovel 生成）が持ち、スクリプトで
// 使用された SFX だけが ROM に入る（res/sfx.res も gennovel が生成）。SFX は 13.3kHz
// フルレートで収録し、halfRate=FALSE で再生する。
// ":" 連結された SFX は arg 上位ビットを連続再生フラグに使い、ch2/ch3 が空いてから順番に鳴らす。
// XGM2_playPCM() の既定優先度6は音楽PCM(7以上)に負けるため、SFXは高優先度でch3/ch2に限定する。
static bool startSfxNow(u16 id)
{
#if NVL_SFX_COUNT == 0
    (void)id;
    return FALSE;
#else
    if (id >= NVL_SFX_COUNT)
        return FALSE;

    const NvlSfx *e = &NVL_SFX[id];
    SoundPCMChannel ch0 = sfxUseCh3 ? SOUND_PCM_CH3 : SOUND_PCM_CH2;
    SoundPCMChannel ch1 = sfxUseCh3 ? SOUND_PCM_CH2 : SOUND_PCM_CH3;
    sfxUseCh3 = !sfxUseCh3;

    bool started = XGM2_playPCMEx(e->s, e->len, ch0, 15, e->half, FALSE);
    if (!started)
        started = XGM2_playPCMEx(e->s, e->len, ch1, 15, e->half, FALSE);
    return started;
#endif
}

static bool sfxPcmBusy(void)
{
    return XGM2_isPlayingPCM(SOUND_PCM_CH2_MSK | SOUND_PCM_CH3_MSK);
}

static void enqueueSfx(u16 id)
{
    if (sfxQueueCount >= SFX_QUEUE_MAX)
        return;
    sfxQueue[(sfxQueueHead + sfxQueueCount) & (SFX_QUEUE_MAX - 1)] = id;
    sfxQueueCount++;
}

static bool startQueuedSfx(void)
{
    if (sfxQueueCount == 0)
        return FALSE;
    u16 id = sfxQueue[sfxQueueHead];
    sfxQueueHead = (sfxQueueHead + 1) & (SFX_QUEUE_MAX - 1);
    sfxQueueCount--;
    return startSfxNow(id);
}

static void updateSfxAdvanceBlock(void)
{
    if (!sfxAdvanceBlocked)
        return;
    if (sfxPcmBusy())
        return;
    while (sfxQueueCount != 0)
        if (startQueuedSfx())
            return;
    sfxAdvanceBlocked = FALSE;
    NVL_setAdvanceBlocked(FALSE);
}

static void playSfx(u16 id, bool blockAdvance)
{
    bool chained = (id & SFX_CHAIN_FLAG) != 0;
    id &= ~SFX_CHAIN_FLAG;

    if (id >= NVL_SFX_COUNT)
        return;

    bool started = FALSE;
    if (chained && (sfxAdvanceBlocked || sfxPcmBusy() || sfxQueueCount != 0))
    {
        enqueueSfx(id);
    }
    else
    {
        started = startSfxNow(id);
        if (chained && !started)
            enqueueSfx(id);
    }
    if (started)
    {
        sfxAdvanceBlocked = TRUE;
        if (blockAdvance)
            NVL_setAdvanceBlocked(TRUE);
    }
    else if (chained && sfxQueueCount != 0)
    {
        sfxAdvanceBlocked = TRUE;
        if (blockAdvance)
            NVL_setAdvanceBlocked(TRUE);
    }
}

static void playSfxSync(u16 id)
{
    playSfx(id, TRUE);
    if (sfxAdvanceBlocked || sfxQueueCount != 0)
    {
        bgFadeTick();
        snowTick(FALSE);
        doVBlankFrame();
    }
    while (sfxAdvanceBlocked || sfxPcmBusy() || sfxQueueCount != 0)
    {
        updateSfxAdvanceBlock();
        bgFadeTick();
        snowTick(FALSE);
        doVBlankFrame();
    }
}

#ifdef NVL_PORT_SAVE
volatile u16 port_flash_active, port_flash_count;

static void readBackgroundPalette(u16 *colors)
{
    if (gBgPendingPalette) memcpy(colors, gBgPendingPalette, 64 * sizeof(u16));
    else PAL_getColors(0, colors, 64);
}

// One pair of palettes for the effects that recolour the whole screen from the picture's own
// colours: the kept one and the one written to CRAM. portApplyLuma, portFlash and portTvOff each
// run to their end before the story goes on - the frames they spend are their own - so they never
// hold a palette at the same time, and a pair of 64 is all the RAM they need between them. (The
// whiteouts keep their own, because the slow one runs beside the story.)
static u16 gPalKept[64], gPalWork[64];

static void portApplyLuma(void)
{
    u16 *palette = gPalWork;
    if (gShadowWant) { shadowAbort(); doVBlankFrame(); }   // read back the normal palette
    readBackgroundPalette(palette);
    for (u16 i = 0; i < 64; i++)
        if (i < LUMA_TEXT_FIRST || i >= 16) palette[i] = portLuma(palette[i]);
    PAL_setColors(0, palette, 64, DMA_QUEUE);
    doVBlankFrame();
    gPortLuma = TRUE;
}
/* Source $03:A667: progressively repeat each row 1, 2, 3... times.
 * Double-buffer the offsets so H-int never sees a partially built frame.
 * Source row 224 is the black, unused bottom tilemap row (no extra tiles).
 */
volatile u16 port_stretch_active, port_stretch_frames;
static s16 portStretchOffsets[2][224];
static const s16 *volatile portStretchRows;
static HINTERRUPT_CALLBACK portStretchHInt(void)
{
    u16 y = GET_VCOUNTER + 1;
    if (y < 224) {
        *(volatile u32 *)VDP_CTRL_PORT = VDP_WRITE_VSRAM_ADDR(2);
        *(volatile u16 *)VDP_DATA_PORT = portStretchRows[y];
    }
}
static void portStretchTable(s16 *rows, s16 boundary)
{
    u16 y = 0, run = 1;
    s16 offset = 0;
    if (boundary < 0) {
        run = -boundary;
        // The first ADC wraps $FFFF+1 and carries into the second ADC.
        u16 blank = run == 1 ? 0 : run * (run + 1) / 2;
        if (blank > 224) blank = 224;
        while (y < blank) { rows[y] = 224 - y; y++; }
        offset = -blank;
    } else {
        while (y < boundary) rows[y++] = 0;
    }
    while (y < 224) {
        for (u16 n = 0; n < run && y < 224; n++) rows[y++] = offset--;
        offset++; run++;
    }
}
#ifdef NVL_OP_PORT_SHUTTER
/* Source $03:A75D (picture effect $07, venetian blinds closing from the bottom): the table for
 * s = 223 down to -128. Lines 0..s-1 show their own rows; below, every line is black except
 * line s + 1 + k(k + 1)/2, which shows row s + 1 + k (k = 1, 2...): the rows fall apart
 * downwards. While the line is negative the source's ADC takes the carry of the CMP before it.
 */
static void portShutterTable(s16 *rows, s16 s)
{
    u16 y = 0;
    if (s >= 0) do rows[y++] = 0; while (y < (u16)s);
    for (; y < 224; y++) rows[y] = 225 - y;          // row 225: the black rows under the picture
    u16 carry = 1, k = 0, line = (u16)s, row = (u16)s;
    for (;;)
    {
        k++;
        line += k + carry;
        row++;
        if (!(row & 0x8000) && line < 224) rows[line] = (s16)(row - line) + 1;
        carry = line >= 0xE0;
        if (!((u16)(line - 0xE0) & 0x8000)) break;
    }
}
#endif
#if defined(NVL_OP_PORT_SQUEEZE) || defined(NVL_OP_PORT_TV_OFF)
/* The source's line table builder $03:A82B, which the squeeze (picture effect $05) and the
 * television ($2F) share: every line is black but those of the band from `top` to `bottom`, which
 * show the whole picture spread over them - the top one shows row 0 and each line after it advances
 * by one row plus the source's Bresenham share of the 223 - span rows that do not fit.
 */
static void portBandTable(s16 *rows, u16 top, u16 bottom)
{
    for (u16 y = 0; y < 224; y++) rows[y] = (s16)(224 - y);   // row 224: the black rows under the picture
    if (bottom <= top) return;
    u16 span = bottom - top, rest = 223 - span, acc = rest >> 1;
    s16 offset = -(s16)top;
    rows[top] = offset;
    for (u16 y = top + 1; y < bottom; y++)
    {
        acc += rest;
        offset += (s16)(acc / span);
        acc %= span;
        rows[y] = offset;
    }
}
#endif
#ifdef NVL_OP_PORT_SQUEEZE
/* Source $03:A3EE (picture effect $05, the picture squeezed to the middle): the band's top line is
 * s = 0, 2 ... 110 and its bottom 223 - s (`boundary` here). Two frames a step, so 112 frames.
 */
static void portSqueezeTable(s16 *rows, s16 boundary)
{
    portBandTable(rows, (u16)(223 - boundary), (u16)boundary);
}
#endif
// Picture effects that remap the picture's lines by a per-line vertical scroll of plane B, one
// table every `hold` frames from first down to last by step, then a black screen (the source's HDMA
// on BG1VOFS/BG2VOFS; people are burned into the picture and move with it, the text stays).
static void portLineEffect(void (*table)(s16 *, s16), s16 step, s16 last, u16 hold)
{
#ifdef PORT_BLADES
    bladesStop();                             // the blades stage their tiles in portStretchOffsets
#endif
#ifdef PORT_WAVES
    waveStop();                               // and so does the wave
#endif
    static const u16 blackScreen[64] = {[15]=RGB24_TO_VDPCOLOR(0xFFFFFF)};
    if (gFadeActive) bgFadeRun();
    /* The original clears these off-screen rows before enabling HDMA. */
    VDP_fillTileMapRect(BG_B, 0, 0, 28, 32, 4);
    port_stretch_active = 1; port_stretch_frames = 0;
    /* Measured source setup / HDMA presentation latency. */
    for (u16 frame = 0; frame < 5; frame++) doVBlankFrame();
    u16 buffer = 0;
    for (s16 boundary = 223; boundary >= last; boundary -= step) {
        table(portStretchOffsets[buffer], boundary);
        doVBlankFrame();
        portStretchRows = portStretchOffsets[buffer];
        VDP_setVerticalScroll(BG_B, portStretchRows[0]);
        SYS_setHIntCallback(portStretchHInt);
        VDP_setHIntCounter(0);
        VDP_setHInterrupt(TRUE);
        port_stretch_frames++;
        for (u16 held = 1; held < hold; held++) { doVBlankFrame(); port_stretch_frames++; }
        buffer ^= 1;
    }
    doVBlankFrame();
    VDP_setHInterrupt(FALSE);
    SYS_setHIntCallback(NULL);
    PAL_setColors(0, blackScreen, 64, CPU);
    VDP_setVerticalScroll(BG_B, 0);
    gScreenBlack = TRUE;
    doVBlankFrame();
    port_stretch_active = 0;
}
static void portStretch(void) { portLineEffect(portStretchTable, 2, -63, 1); }
#ifndef PORT_CAMERA_FLASH_STEPS
// Without the iris's tables (a route with no flash), a white flash fading back (the old approximation).
static void portFlash(void)
{
    u16 *original = gPalKept, *palette = gPalWork;
    if (gFadeActive) bgFadeRun();
    readBackgroundPalette(original);
    port_flash_active = 1; port_flash_count++;
    for (u16 step = 0; step <= 16; step++)
    {
        for (u16 i = 0; i < 64; i++)
        {
            u16 color = 0;
            for (u16 shift = 1; shift <= 9; shift += 4)
            {
                u16 c = (original[i] >> shift) & 7;
                color |= (7 - ((7 - c) * step / 16)) << shift;
            }
            palette[i] = color;
        }
        PAL_setColors(0, palette, 64, DMA_QUEUE);
        doVBlankFrame();
    }
    port_flash_active = 0;
}
#else
static void portFlash(void);
#endif

#ifdef PORT_SHAKE_STEPS
// The shakes of the picture: $3F ($03:8A0A) the earthquake, $21 ($03:8AF5) the car and $4F
// ($03:8BEB) the fine tremble; $33 ($03:8BA3) stops the last two, as $103A 0 stops any of them.
// $34 ($03:8A82) is the earthquake's table walked once (`once`): a single tremor of its 41 frames
// which ends itself at the sentinel, as the source's handler does by cleaning up there.
// Each one walks its own table of pairs one frame apart - each pair into the scroll of the planes
// its handler writes, the picture and the people, never BG3's text - and starts the table again at
// its end. The MD scrolls plane B by the same pair (the people are burned into it) and leaves plane
// A, the text, alone; the compiler negates the across of each pair, since the MD's horizontal
// scroll runs the other way round (as the wave's does).
// The car's table holds two shakes: a short one it repeats and a long one it reaches every
// passes + 1 passes, the count being (random & mask) + add after each long run, which is how the
// long runs come at no fixed interval ($03:8B35-$03:8B4F, converter/md/shake.py).
// The source masks the strip the scroll uncovers with a window. The MD has no window to spare (it
// would take the text's plane), so the strip shows the other edge of the picture, as the wave's
// does: the tables move 3 to 9 dots across and 15 down at most, and the rows below the picture are
// blank, which is the black the source's window leaves.
static bool gShakeOn;
static u16 gShakeKind;          // which shake, as PORT_SHAKE's argument names it less one
static u16 gShakeAt;            // the step inside the part now walking
static bool gShakeLong;         // the long part of this table, not the short one
static u16 gShakePasses;        // short passes still to come before the next long run
#ifdef TFB_SPRITE
static s16 gShakeHScroll[SNOW_HS_ROWS];
#endif
static void shakeScroll(s16 across, s16 down)
{
#ifdef TFB_SPRITE
    for (u16 r = 0; r < SNOW_HS_ROWS; r++) gShakeHScroll[r] = across;
    VDP_setHorizontalScrollTile(BG_B, 0, gShakeHScroll, SNOW_HS_ROWS, DMA_QUEUE);
#else
    VDP_setHorizontalScroll(BG_B, across);
#endif
    VDP_setVerticalScroll(BG_B, down);
}
static void shakeStart(u16 kind)
{
    if (!kind || kind > PORT_SHAKE_KINDS) return;
    kind--;
    if (gShakeOn && gShakeKind == kind) return;
    gShakeOn = TRUE; gShakeKind = kind; gShakeAt = 0; gShakeLong = FALSE;
    gShakePasses = port_shake_kinds[kind].passes;
}
static void shakeStop(void)
{
    if (!gShakeOn) return;
    gShakeOn = FALSE;
    shakeScroll(0, 0);
}
static void shakeTick(void)
{
    if (!gShakeOn) return;
    const PortShakeKind *kind = &port_shake_kinds[gShakeKind];
    u16 at = (gShakeLong ? kind->longAt : kind->at) + gShakeAt;
    shakeScroll(port_shake_across[at], port_shake_down[at]);
    if (++gShakeAt < (gShakeLong ? kind->longLen : kind->len)) return;
    gShakeAt = 0;
    if (kind->once) { shakeStop(); return; }          // $34: its sentinel ends the shake
    if (gShakeLong) { gShakeLong = FALSE; return; }   // a long run always goes back to the short shake
    if (!kind->longLen) return;                       // one part only: the table just repeats
    if (gShakePasses) { gShakePasses--; return; }
    gShakePasses = (random() & kind->mask) + kind->add;
    gShakeLong = TRUE;
}
#endif

// Picture effects $15 ($03:C108) and $16 ($03:C14E): the picture washes out to near white and comes
// back. Both run the source's two ramps ($03:C7DC towards the target and $03:C883 back): an
// accumulator takes a step of $10000 every frame until it carries or borrows, and the colours stand
// that far towards the target the source fills 120 of its 256 colours with. The colours above its
// 120 it leaves alone - the text's and the ones the people subtract - but what the people show is
// the picture under them less what they subtract, so they go flat and pale with the picture rather
// than stay (portSilOnWhite). converter/md/whiteout.py reads the target and both steps
// from the ROM, and the compiler turns the steps into 64ths of the way there (every step the ROM
// holds is a whole number of them), so these numbers are the source's own:
//  - $16 steps $4000 out and $6000 back and holds nothing: four frames out and two back, and the
//    command holds the page for them, as the source's does.
//  - $15 steps $0800 out, holds 180 frames at the full white and steps $0400 back: 32, 180 and 63
//    frames. That is too long to hold a page, and the source runs it as a task beside the story, so
//    the pages over it are read on the white (whiteoutSlowTick, PORT_WHITEOUT 1).
static u16 gWhiteKept[64], gWhitePalette[64];

// What the people show where the picture is filled with the source's five-bit `white`. The source's
// colour maths shows the picture's colour less the one they subtract, so over a picture of a single
// colour they are a single colour too - its own figure goes flat on the white. The MD's reserved
// inks carry that difference already (build_route_backgrounds.people_inks makes them from the
// picture's colours under the people less the same colour), so this is where they end.
// A figure given a colour of its own ($103C-$103E) subtracts that one instead. Where a picture also
// keeps an ink for another figure's colour (blood and the like), that ink takes the people's target,
// which is the nearest the three entries can say.
static u16 portSilOnWhite(u16 white)
{
#if SIL_COUNT > 0
    u16 subtract = SIL_COLOR_BASE, out = 0;
#ifdef NVL_OP_PORT_SIL_COLOR
    if (gSilColor != SIL_COLOR_DEFAULT) subtract = gSilColor;
#endif
    for (u16 c = 0; c < 3; c++)
    {
        s16 left = (s16)white - (s16)((subtract >> (5 * c)) & 31);
        s16 want = left <= 0 ? 0 : (s16)(left * 255 / 31);
        u16 best = 0;
        s16 error = 256;
        for (u16 d = 0; d < 8; d++)
        {
            s16 e = (s16)kDac[d] - want;
            if (e < 0) e = -e;
            if (e < error) { error = e; best = d; }
        }
        out |= best << (1 + 4 * c);
    }
    return out;
#else
    (void)white;
    return 0;
#endif
}

// One frame of a whiteout: `step` 64ths of the way from the picture's colours to `level`, and from
// the people's inks to `ink` (portSilOnWhite). PAL0's 13-15 are the text's and stay, as the source
// leaves the colours above its 120 alone. How many of a line's last colours are the people's is the
// picture's own (back_nsil): a picture without people keeps the picture's colours there, and those
// wash like the rest.
static void whiteoutStep(u16 level, u16 ink, u16 step)
{
    u16 inks = bgLoaded ? back_nsil[curBg] : 0;
    for (u16 i = 0; i < 64; i++)
    {
        u16 top = (i >> 4) ? 16 : 13, slot = i & 15, color = gWhiteKept[i];
        if (slot < top)
        {
            // The reserved inks wash to the people's colour, and index 0 with them: the picture's
            // own pixels never take it (genback puts the picture's colours at 1..n, so no tile
            // byte of a picture holds a 0), and the burn writes it for the people's blackest
            // pixels, which the screen behind the picture shows through. Washing it with the
            // picture left holes of white in the people (the user's reading of the recording of
            // 2026-12-05). The screen around the picture takes it too, which the source has
            // nothing of: its picture fills the screen.
            u16 mine = inks && (i == 0 || slot + inks >= top);
            u16 target = mine ? ink : (u16)(level << 1 | level << 5 | level << 9);
            color = 0;
            for (u16 shift = 1; shift <= 9; shift += 4)
            {
                s16 c = (gWhiteKept[i] >> shift) & 7, to = (s16)((target >> shift) & 7);
                color |= (u16)(c + (to - c) * (s16)step / 64) << shift;
            }
        }
        gWhitePalette[i] = color;
    }
    PAL_setColors(0, gWhitePalette, 64, DMA_QUEUE);
}

#ifdef PORT_WHITEOUT_FAST_OUT
static void portWhiteout(void)
{
    if (gFadeActive) bgFadeRun();
    readBackgroundPalette(gWhiteKept);
    u16 ink = portSilOnWhite(PORT_WHITEOUT_FAST_WHITE5);
    for (u16 step = PORT_WHITEOUT_FAST_OUT; ; step += PORT_WHITEOUT_FAST_OUT)
    {
        if (step > 64) step = 64;
        whiteoutStep(PORT_WHITEOUT_FAST_LEVEL, ink, step);
        doVBlankFrame();
        if (step >= 64) break;
    }
    for (u16 frame = 0; frame < PORT_WHITEOUT_FAST_HOLD; frame++) doVBlankFrame();
    for (s16 step = 64 - PORT_WHITEOUT_FAST_BACK; step > 0; step -= PORT_WHITEOUT_FAST_BACK)
    {
        whiteoutStep(PORT_WHITEOUT_FAST_LEVEL, ink, (u16)step);
        doVBlankFrame();
    }
    PAL_setColors(0, gWhiteKept, 64, DMA_QUEUE);
    doVBlankFrame();
}
#endif

#ifdef PORT_WHITEOUT_SLOW_OUT
// The slow whiteout, a frame at a time beside the story. The source's task ends by itself after its
// ramps and hold, and the $103A 0 later on the way cancels a task already finished, so nothing here
// is kept in the page's bookmark: the page that starts it starts it again on a resume.
static u16 gWhiteSlowPhase;              // 0 none, 1 out, 2 held at the white, 3 back
static u16 gWhiteSlowStep, gWhiteSlowHeld, gWhiteSlowInk;
static void whiteoutSlowStart(void)
{
    if (gFadeActive) bgFadeRun();
    readBackgroundPalette(gWhiteKept);
    gWhiteSlowInk = portSilOnWhite(PORT_WHITEOUT_SLOW_WHITE5);
    gWhiteSlowPhase = 1; gWhiteSlowStep = 0; gWhiteSlowHeld = 0;
}
static void whiteoutSlowStop(void)
{
    if (!gWhiteSlowPhase) return;
    gWhiteSlowPhase = 0;
    PAL_setColors(0, gWhiteKept, 64, DMA_QUEUE);
}
static void whiteoutSlowTick(void)
{
    if (!gWhiteSlowPhase) return;
    if (gWhiteSlowPhase == 1)
    {
        gWhiteSlowStep += PORT_WHITEOUT_SLOW_OUT;
        if (gWhiteSlowStep >= 64) { gWhiteSlowStep = 64; gWhiteSlowPhase = 2; }
    }
    else if (gWhiteSlowPhase == 2)
    {
        if (++gWhiteSlowHeld >= PORT_WHITEOUT_SLOW_HOLD) gWhiteSlowPhase = 3;
    }
    else if (gWhiteSlowStep <= PORT_WHITEOUT_SLOW_BACK) { whiteoutSlowStop(); return; }
    else gWhiteSlowStep -= PORT_WHITEOUT_SLOW_BACK;
    whiteoutStep(PORT_WHITEOUT_SLOW_LEVEL, gWhiteSlowInk, gWhiteSlowStep);
}
#endif

#ifdef PORT_FLASH_LEVEL
// Picture effect $40 ($03:8F9B): the screen flashes white at random intervals until $103A 0. The
// source waits (random & $3F) + 8 frames, writes its white over the backdrop and 120 of its colours
// for a single frame, puts them back and waits again - the colours above those 120 it leaves alone,
// the text's among them, so the text stays readable through the flashes. converter/md/flashes.py
// reads the mask, the offset and the colour from the handler.
// The MD takes the picture's colours to that white and the people's inks to that white less what
// they subtract, as the whiteouts do, and reads the palette again for every flash instead of once
// at the start: the source's own snapshot
// would put back the colours of the page the effect began on, and here the people change under it.
// Picture effect $31 ($03:8EFF) strobes instead of waiting at random: it fills the same run of
// colours with its dark colour and keeps that as what it puts back ($03:C02E saves the shadow it has
// just filled), then walks a table of frame counts - the dark for one count, the white for the next -
// restarting the table at its zero, until $103A 0. The counts are the ROM's (PORT_FLASH_STEPS) and
// the dark is read with them, so the MD only has to hold each state for as many frames. The cancel
// puts back what the source kept, which is the dark, not the picture.
#define PORT_FLASHES_STROBE 2   // PORT_FLASHES: 1 the random flashes of $40, 2 the strobe of $31
static bool gFlashesOn;
static u16 gFlashesWait;
#ifdef PORT_FLASH_STEPS
static bool gFlashesTable;           // the strobe of $31, not the random flashes of $40
static u16 gFlashesStep;             // the pair of counts it is on
static bool gFlashesWhite;           // the white is up, so the count running is its own
static void flashesDark(void)
{
    if (gFadeActive) bgFadeRun();
    readBackgroundPalette(gWhiteKept);
    whiteoutStep(PORT_FLASH_DARK_LEVEL, portSilOnWhite(PORT_FLASH_DARK5), 64);
}
#endif
static void flashesWhite(void)
{
    if (gFadeActive) bgFadeRun();
    readBackgroundPalette(gWhiteKept);
    whiteoutStep(PORT_FLASH_LEVEL, portSilOnWhite(PORT_FLASH_WHITE5), 64);
}
static void flashesWait(void)
{
#ifdef PORT_FLASH_MASK
    gFlashesWait = (random() & PORT_FLASH_MASK) + PORT_FLASH_ADD;
#else
    gFlashesWait = 1;
#endif
}
static void flashesStart(void)
{
    if (gFlashesOn) return;
    gFlashesOn = TRUE;
#ifdef PORT_FLASH_STEPS
    gFlashesTable = FALSE;
#endif
    flashesWait();
}
#ifdef PORT_FLASH_STEPS
static void flashesStrobe(void)
{
    if (gFlashesOn) return;
    gFlashesOn = gFlashesTable = TRUE;
    gFlashesStep = 0; gFlashesWhite = FALSE;
    gFlashesWait = port_flash_dark[0];
    flashesDark();
}
#endif
static void flashesStop(void)
{
    if (!gFlashesOn) return;
    gFlashesOn = FALSE;
#ifdef PORT_FLASH_STEPS
    if (gFlashesTable) { gFlashesTable = FALSE; flashesDark(); return; }
#endif
    // The source's cancel puts the colours back ($03:8FEB runs $03:C04C), which matters only where
    // the cancel lands on the one frame the white is up.
    if (!gFlashesWait) PAL_setColors(0, gWhiteKept, 64, DMA_QUEUE);
}
static void flashesTick(void)
{
    if (!gFlashesOn) return;
#ifdef PORT_FLASH_STEPS
    if (gFlashesTable)
    {
        if (--gFlashesWait) return;
        if (gFlashesWhite)
        {
            gFlashesStep++;
            if (gFlashesStep >= PORT_FLASH_STEPS) gFlashesStep = 0;   // the table's zero starts it again
            gFlashesWhite = FALSE;
            gFlashesWait = port_flash_dark[gFlashesStep];
            flashesDark();
        }
        else
        {
            gFlashesWhite = TRUE;
            gFlashesWait = port_flash_white[gFlashesStep];
            flashesWhite();
        }
        return;
    }
#endif
    if (gFlashesWait)
    {
        if (--gFlashesWait == 0) flashesWhite();                      // the one frame of white
        return;
    }
    PAL_setColors(0, gWhiteKept, 64, DMA_QUEUE);       // and the picture's colours back
    flashesWait();
}
#endif

#ifdef PORT_SWIRL_SHIFT
#ifndef PORT_SOURCE_GLYPHS
#error "The dots borrow the tiles of the snow's pool, which the source layout lays out"
#endif
// Picture effect $3B ($03:D8C3): the picture is drawn into the middle of the screen. The source
// scatters PORT_SWIRL_PARTICLES dots over it, each the colour of the picture's own pixel under it,
// and every frame moves each dot a sixteenth of its distance towards a point that wobbles around
// the middle (port_swirl_centre, a turn every two frames), and as far again at a right angle, so
// the dots spiral in rather than fall straight. A dot that arrives is scattered again near an edge
// of the screen for the first PORT_SWIRL_SEED_FRAMES frames and retired after that, so the effect
// ends by itself once the last one has arrived - about three seconds - while the text goes on under
// it. converter/md/swirl.py reads every number here, and the dots themselves, from the ROM.
// The SFC moves PORT_SWIRL_PARTICLES dots; the MD shows SWIRL_DOTS of them as sprites (64 sprites,
// 16 per line in H32), as the snow does with its own. They keep the source's arithmetic, carry and
// all, so a dot takes the path the source's takes.
// A dot is the picture's own pixel, enlarged: the MD reads the pixel from the plane the picture is
// on - the cell for its palette, the tile for its colour - and draws the blob in that colour of
// that palette, as the source draws its from the picture it keeps in RAM. Reading the plane and not
// the ROM also takes in the people burned into the picture, which is where the source reads them.
// The sixteen blobs, one per colour of a palette, borrow the first tiles of the snow's pool, as the
// blades and the iris do; port_route.py stops a build where a swirl would run with snow on screen.
#define SWIRL_DOTS 64
#define SWIRL_TILE PORT_SNOW_WINDOW_TILE
_Static_assert(PORT_SWIRL_COLOURS <= PORT_SNOW_WINDOW_TILES, "The dots do not fit in the snow's pool");
static bool gSwirlOn;
static u16 gSwirlFrames, gSwirlDone;
static u8 gSwirlX[SWIRL_DOTS], gSwirlY[SWIRL_DOTS];

// A dot's spot: anywhere on the screen, or - once the dots that arrive are being put back - at an
// edge of it (the source's own bands: the rows above PORT_SWIRL_TOP and below PORT_SWIRL_BOTTOM,
// and the columns outside PORT_SWIRL_LEFT and PORT_SWIRL_RIGHT).
static void swirlDrop(u16 i, bool edge)
{
    u16 spot, x, y;
    do
    {
        spot = random();
        x = spot & 0xFF; y = spot >> 8;
    }
    while (y >= PORT_SWIRL_CEILING
           || (edge && y >= PORT_SWIRL_TOP && y < PORT_SWIRL_BOTTOM
               && x >= PORT_SWIRL_LEFT && x < PORT_SWIRL_RIGHT));
    gSwirlX[i] = (u8)x; gSwirlY[i] = (u8)y;
}

// The sprite that draws a dot at (x, y): the blob of the colour the picture has there, in the
// palette of the cell it stands on, over everything as the source's dots are (priority).
static u16 swirlPixel(u16 x, u16 y)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    *ctrl = VDP_READ_VRAM_ADDR((u32)bgb_addr + ((((u32)y >> 3) << planeWidthSft) + (x >> 3)) * 2);
    u16 word = *(vu16 *)VDP_DATA_PORT;
    u16 row = y & 7, column = x & 7;
    if (word & TILE_ATTR_VFLIP_MASK) row = 7 - row;
    if (word & TILE_ATTR_HFLIP_MASK) column = 7 - column;
    *ctrl = VDP_READ_VRAM_ADDR((u32)(word & 0x07FF) * 32 + row * 4);
    u32 pixels = *(vu32 *)VDP_DATA_PORT;
    u16 colour = (pixels >> ((7 - column) * 4)) & 15;
    return TILE_ATTR_FULL((word >> TILE_ATTR_PALETTE_SFT) & 3, TRUE, FALSE, FALSE, SWIRL_TILE + colour);
}

static void swirlDraw(void)
{
    VDP_setAutoInc(2);                                    // the reads take the words in order
    for (u16 i = 0; i < SWIRL_DOTS; i++)
    {
        u16 x = gSwirlX[i], y = gSwirlY[i];
        bool shown = y < PORT_SWIRL_CEILING;              // a dot that has arrived is off the screen
        VDP_setSpriteFull(i, x, shown ? y + 1 : 240, SPRITE_SIZE(1, 1),   // SFC sprites sit a line lower
                          shown ? swirlPixel(x, y) : 0, i + 1 < SWIRL_DOTS ? i + 1 : 0);
    }
    VDP_updateSprites(SWIRL_DOTS, DMA_QUEUE);
}

static void swirlStop(void)
{
    if (!gSwirlOn) return;
    gSwirlOn = FALSE;
    VDP_setSpriteFull(0, 0, 240, SPRITE_SIZE(1, 1), 0, 0);
    VDP_updateSprites(1, DMA_QUEUE);
}

static void swirlStart(void)
{
    if (gSwirlOn) return;
    gSwirlOn = TRUE; gSwirlFrames = 0; gSwirlDone = 0;
    VDP_loadTileData(port_swirl_tiles[0], SWIRL_TILE, PORT_SWIRL_COLOURS, DMA_QUEUE);
    for (u16 i = 0; i < SWIRL_DOTS; i++) swirlDrop(i, FALSE);
}

static void swirlTick(void)
{
    if (!gSwirlOn) return;
    const u8 *point = port_swirl_centre[(vtimer >> 1) & (PORT_SWIRL_WOBBLE - 1)];
    u8 cx = point[0], cy = point[1];
    for (u16 i = 0; i < SWIRL_DOTS; i++)
    {
        u8 x = gSwirlX[i], y = gSwirlY[i];
        if (y == PORT_SWIRL_SPENT) continue;
        // The step is the top four bits of the distance, which the source reads as a signed number
        // (so a dot that is less than sixteen dots past the point in both directions has arrived).
        u16 across = (u8)(x - cx) >> PORT_SWIRL_SHIFT, down = (u8)(y - cy) >> PORT_SWIRL_SHIFT;
        if (!across && !down)
        {
            if (gSwirlFrames < PORT_SWIRL_SEED_FRAMES) { swirlDrop(i, TRUE); continue; }
            gSwirlX[i] = 0xFF; gSwirlY[i] = PORT_SWIRL_SPENT; gSwirlDone++;
            continue;
        }
        s16 stepX = (across & 8) ? (s16)across - 16 : (s16)across;
        s16 stepY = (down & 8) ? (s16)down - 16 : (s16)down;
        // The source's own moves: towards the point by its own step, and by the other step turned a
        // quarter, carry and all (the turn is why the dots spiral).
        u16 taken = (u16)x + (u8)~(u8)stepY + 1;                   // x - stepY
        u16 moved = (taken & 0xFF) + (u8)~(u8)stepX + 1;           // and that - stepX
        gSwirlX[i] = (u8)moved;
        u16 turned = (u8)stepX + (u16)y + (moved >> 8);            // y + stepX, with that carry
        gSwirlY[i] = (u8)((turned & 0xFF) + (u8)~(u8)stepY + 1);   // and - stepY
    }
    swirlDraw();
    gSwirlFrames++;
    if (gSwirlDone >= SWIRL_DOTS) swirlStop();
}
#endif

// Picture effect $3A ($03:B6AC) - measured on the source (MesenCE on ending 8's page at $09:FE68,
// scripts/mesen/red_wipe_probe.lua): the handler fills a window table per scanline ($03:B7E4, sent by
// HDMA to WH0/WH1 - the left edge a dot left every four lines and clamped at 0, the right one a dot
// left every three and clamped at 255) and masks BG1, BG2 and OBJ out of the main screen inside it,
// which leaves the backdrop: $03:B70A sets $0100 to $18, red 24 of 31 = (198,0,0). The people stay on
// the subscreen and colour math subtracts them, so they stand out of the band 7 of 31 darker than it,
// (140,0,0) against (198,0,0) - measured on both the hold and the full screen, where the band fades.
// BG3, the text, is not masked and stays. The edges take six dots left and four right for three frames
// ($03:B71D), the band then stands still for 30 ($03:BEBC), and both take sixteen until the right
// passes 336 ($03:B746); the red goes out over the 25 frames of $0100 ($03:B770), the screen is black.
//
// The MD has no window at dot precision and no colour math, so the band is made of tiles and sprites
// (2026-12-03, for the user's 「赤の斜めの輪郭を滑らかにしたい」 and 「赤から浮き出るシルエットが再現されてない」).
// It needs the two reds at once, and PAL0 holds exactly two colours no picture uses: 13, the chosen
// choice's pink, and 14, the text's shadow (a background keeps to 1..9 of PAL0 and 0..12 of PAL1-3,
// the three inks of the people are the rest of those, and 15 is the text's white). 13 takes the band's
// red and 14 the people's, so the text's shadow is that dark red while the band is on the screen - the
// lesser of the two to borrow. The backdrop cannot stand in for either: a background's own pixels of
// index 0 show it, so colouring it turns the picture's blacks red too (measured, the first attempt).
//  - a cell the band covers whole shows one tile: all of the band's red, or all of the people's where
//    their mask fills the cell. Both are made once, so the band's inside costs a map entry a cell.
//  - a cell the people's mask only partly fills gets its own tile, the two reds by that mask.
//  - an edge falls inside a cell, so it is drawn with sprites, which the text (BG_A, priority 1) stays
//    above and the picture (BG_B, priority 0, which the converter's maps never flip) below, since they
//    are of low priority. A row's eight lines shear the left edge over one dot and the right over
//    three, so each edge is one small step shape that never changes - and a sprite stands at any dot,
//    so while the band sweeps, a row's two edges are that pair of shapes placed at the dot (wipeAt
//    gives the edges of the row's first line, and the shape carries the rest). A shape reaches up to
//    seven dots into the cells the band has already covered, so the cells the people are in are given
//    priority: their red stays above the shapes, and only the cell an edge is crossing shows the
//    band's red over someone, for the one frame of eleven it takes to cross it. Where the band stands
//    still - the three frames it grows and the thirty it holds, a third of the whole effect - its
//    edges are made cell by cell with the people cut out of them, which is exact there as well.
//  - the tiles of the frame to come are made while the frame before it is on the screen and sent by
//    its VBlank's DMA; their map entries follow right after that VBlank (wipeShow), so an edge's dots
//    and the red behind them land in the frame they belong to.
//  - the band's place comes from the frames gone by (wipeAt), not from the number of times the loop
//    has run, so the sweep keeps the source's 70 frames whatever a frame's work costs: a frame that
//    takes two moves the band twice as far, and the wipe never lags behind the source.
//  - a frame only looks at the cells that change - the two edges and what the band has just covered
//    whole - and reads the people a row at a time as bits, so the stretch of band already on the
//    screen costs nothing and a sweep over empty picture costs almost nothing.
// The sprites, their tiles and the RAM the tiles are made in are the snow's, which is stopped first
// (the source's band masks OBJ as well, so the snow would go out with it).
#define RED_WIPE_BAND 6                       // the band's red (198,0,0) in the MD's DAC: level 6 (206)
#define RED_WIPE_FIG 4                        // the people's (140,0,0), 7 of 31 below it: level 4 (146)
#define RED_WIPE_BAND_IDX 13                  // PAL0's chosen choice (CHOICE_COLOR)
#define RED_WIPE_FIG_IDX 14                   // PAL0's text shadow
#define RED_WIPE_BAND_INK 0xDDDDDDDDUL        // a row of eight pixels of index 13
#define RED_WIPE_FIG_INK 0xEEEEEEEEUL         // ... of index 14
#define RED_WIPE_SWAP 0x33333333UL            // what a pixel of one takes to be of the other
#define RED_WIPE_OVER 0x8000                  // priority: above the edges' sprites, below the text
#define RED_WIPE_START 160
#define RED_WIPE_SLOW 3
#define RED_WIPE_HOLD 30
#define RED_WIPE_END 336
#define RED_WIPE_FADE 25
// Frames of the sweep: the slow part, the hold, and the sixteens until the right edge is past the end.
#define RED_WIPE_FAST ((RED_WIPE_END - (RED_WIPE_START + 4 * RED_WIPE_SLOW) + 15) / 16)
#define RED_WIPE_FRAMES (RED_WIPE_SLOW + RED_WIPE_HOLD + RED_WIPE_FAST)

#define WIPE_POOL (PORT_SNOW_WINDOW_TILES + PORT_SNOW_TAIL_TILES)   // VRAM tiles for the band
#define WIPE_BAND_SLOT 0                      // all of the band's red
#define WIPE_FIG_SLOT 1                       // all of the people's
#define WIPE_LEFT_SLOT 2                      // the left edge's step, to stand at its dot
#define WIPE_RIGHT_SLOT 3                     // the right edge's, a pair of tiles for each third
#define WIPE_FIRST_SLOT 9                     // the tiles a frame makes follow them
#define WIPE_SPRITES 56                       // the snow's own: two a row is enough
_Static_assert(WIPE_SPRITES >= 2 * BACK_H, "the sweep gives every row two sprites");
#define WIPE_WIDE 4                           // tiles in the widest sprite
#define WIPE_REFINE 2                         // the part-cells made good in one frame of the sweep
#define WIPE_REFINE_IDLE 16                   // ... of a frame with nothing else to do
#if SIL_COUNT > 0
#define WIPE_STAGE (PORT_SNOW_FRAME_TILES + 32)   // RAM: the snow's frame buffer and the burn's runs
#define WIPE_NIB(b) blindNibbles[b]
#else
#define WIPE_STAGE PORT_SNOW_FRAME_TILES
static u32 wipeNib(u8 b)
{
    u32 v = 0;
    for (u16 i = 0; i < 8; i++) if (b & (0x80 >> i)) v |= 0xFUL << (28 - 4 * i);
    return v;
}
#define WIPE_NIB(b) wipeNib(b)
#endif

static s8 gWipeLo[BACK_H], gWipeHi[BACK_H];        // the cells each row shows whole (lo > hi: none)
static s8 gWipeToLo[BACK_H], gWipeToHi[BACK_H];    // ... in the frame whose tiles the VBlank sends
static u32 gWipeShared[BACK_H];                    // the row's cells drawn with the people's own tile
static u32 gWipePart[BACK_H];                      // ... the mask only partly fills: they need their own
static u32 gWipeDone[BACK_H];                      // ... and have it, so the entry points at the cell's
static u16 gWipeStaged, gWipeSlot, gWipeSprite;
static u16 gWipeFix[WIPE_REFINE_IDLE], gWipeFixN;  // the cells whose own tile the VBlank has sent

// A frame's tiles are made in RAM and sent by the VBlank's DMA.
static u32 *wipeStageAt(u16 i)
{
#if SIL_COUNT > 0
    if (i >= PORT_SNOW_FRAME_TILES) return gBurnRun[i - PORT_SNOW_FRAME_TILES];
#endif
    return portSnowTiles + (u32)i * 8;
}

static u16 wipePoolTile(u16 slot)
{
    return slot < PORT_SNOW_WINDOW_TILES ? (u16)(PORT_SNOW_WINDOW_TILE + slot)
                                        : (u16)(PORT_SNOW_TAIL_TILE + slot - PORT_SNOW_WINDOW_TILES);
}

static u16 wipeCount(u32 v)
{
    v = v - ((v >> 1) & 0x55555555UL);
    v = (v & 0x33333333UL) + ((v >> 2) & 0x33333333UL);
    v = (v + (v >> 4)) & 0x0F0F0F0FUL;
    v = v + (v >> 8);
    return (u16)((v + (v >> 16)) & 0x3F);
}

// The cells the people cover, taken when the band starts: the ones their mask fills show one made
// tile, the ones it only touches need their own. A row's cells are its bits, so the sweep can take
// them a row at a time.
static void wipeFindFigures(void)
{
    memset(gWipeShared, 0, sizeof(gWipeShared));
    memset(gWipePart, 0, sizeof(gWipePart));
    memset(gWipeDone, 0, sizeof(gWipeDone));
#if SIL_COUNT > 0
    for (u16 i = 0; i < gActiveN; i++)
    {
        u16 sil = gActiveSil[i];
        SilCursor sc;
        for (silStart(&sc, sil); sc.cell != SIL_END; silSkip(&sc))
        {
            const u8 *rows = silRowsOf(&sc);
            u8 all = 0xFF, any = 0;
            for (u16 k = 0; k < 8; k++) { all &= rows[k]; any |= rows[k]; }
            if (!any) continue;
            const u16 cell = sc.cell, row = (u16)(cell / BACK_W), col = (u16)(cell - row * BACK_W);
            const u32 bit = 1UL << col;
            if (all == 0xFF) { gWipeShared[row] |= bit; continue; }
            // Part of the cell: it needs a tile of its own, and until it has one it is drawn with the
            // red of whichever of the two reds takes the most of it.
            gWipePart[row] |= bit;
            if (wipeCount(*(const u32 *)&rows[0]) + wipeCount(*(const u32 *)&rows[4]) >= 32)
                gWipeShared[row] |= bit;
        }
    }
#endif
}

// The band's edges `t` frames after it appeared: six dots left and four right for three frames
// ($03:B71D), thirty standing still ($03:BEBC), then sixteen each way ($03:B746).
static void wipeAt(u16 t, s16 *l, s16 *r)
{
    u16 n = t < RED_WIPE_SLOW ? (u16)(t + 1) : RED_WIPE_SLOW;
    s16 left = (s16)(RED_WIPE_START - 6 * n), right = (s16)(RED_WIPE_START + 4 * n);
    if (t >= RED_WIPE_SLOW + RED_WIPE_HOLD)
    {
        u16 f = (u16)(t - (RED_WIPE_SLOW + RED_WIPE_HOLD) + 1);
        left = (s16)(left - 16 * f); right = (s16)(right + 16 * f);
    }
    *l = left; *r = right;
}

// One sprite for a run of cells an edge crosses, from the tiles the run took in the pool.
static void wipeRunSprite(u16 row, s16 first, u16 tiles, u16 slot)
{
    while (tiles && gWipeSprite < WIPE_SPRITES)
    {
        u16 w = tiles > WIPE_WIDE ? WIPE_WIDE : tiles;
        // A sprite reads its tiles in a row, so a run does not straddle the two halves of the pool.
        if (slot < PORT_SNOW_WINDOW_TILES && slot + w > PORT_SNOW_WINDOW_TILES)
            w = (u16)(PORT_SNOW_WINDOW_TILES - slot);
        VDP_setSpriteFull(gWipeSprite, (s16)(first * 8), (s16)(row * 8), SPRITE_SIZE(w, 1),
                          TILE_ATTR_FULL(PAL0, FALSE, FALSE, FALSE, wipePoolTile(slot)),
                          (u8)(gWipeSprite + 1));
        gWipeSprite++;
        first += w; slot += w; tiles -= w;
    }
}

// An edge's step shape, at the dot the row's first line puts the edge on: one tile for the left edge
// (its leftmost dot is the line's) and two for the right (its rightmost is), which carry the dot the
// edge takes over the row's eight lines - a quarter of one on the left, a third on the right. The
// sweep writes the whole list of them every frame, two longs a sprite straight into the cache: with
// VDP_setSpriteFull's calls the frame no longer held one of the source's sixteen-dot steps (measured).
#define WIPE_SPR_FIRST(y, size, link) (((u32)((y) + 128) << 16) | ((u32)(size) << 8) | (link))
#define WIPE_SPR_SECOND(attr, x) (((u32)(attr) << 16) | (u16)((x) + 128))
#define WIPE_SPR_HIDDEN 240

// What the band covers in the frame to come: the people's part-cells and the edges' sprite tiles go
// into the stage for the VBlank's DMA, and gWipeTo* keeps what each row will then show whole. A row is
// taken on only if all of it fits, so the band never shows a gap; a row left out catches up next frame.
static void wipeStageFrame(s16 left, s16 right)
{
#if SIL_COUNT > 0
    // Each person's next cell: sil_cells is ascending and so are the cells
    // this walks, so they only ever step forward.
    SilCursor cur[SIL_MAX_ACTIVE];
    for (u16 i = 0; i < gActiveN; i++) silStart(&cur[i], gActiveSil[i]);
#endif
    s16 q = 0, rem = 0;                           // the line's third, counted up over the lines
    gWipeStaged = 0; gWipeSlot = WIPE_FIRST_SLOT; gWipeSprite = 0;
    for (u16 row = 0; row < BACK_H; row++)
    {
        const s16 rowQ = q, rowPh = rem;      // the row's first line: its third, and where in one
        rem += 8; while (rem >= 3) { rem -= 3; q++; }                 // the next row's
        // Where the window's edges fall over the row's eight lines, from its first line's: the left
        // edge takes one dot over them (one every four lines) and the right two or three (one every
        // three), so the ends of the two ranges give the cells the band covers whole and the cells an
        // edge crosses, without walking the lines.
        const s16 L0 = (s16)(left - 2 * row), R0 = (s16)(right - rowQ);
        const s16 tmax = (s16)((rowPh + 7) / 3);
        const s16 aMax = L0 > 0 ? L0 : 0, aMin = L0 > 1 ? (s16)(L0 - 1) : 0;
        const s16 bMax = R0 < 255 ? R0 : 255, bMin = (s16)(R0 - tmax) < 255 ? (s16)(R0 - tmax) : 255;
        s16 cover0 = (s16)(aMin >> 3), cover1 = (s16)(bMax >> 3);
        s16 whole0 = (s16)((aMax + 7) >> 3), whole1 = (s16)((bMin - 7) >> 3);
        if (bMin < aMax) { whole0 = BACK_W; whole1 = -1; }    // a line of the row has nothing covered
        if (bMax < aMin) { cover0 = BACK_W; cover1 = -1; }    // the row has nothing at all
        // The cell each edge falls in on each line and that cell's covered pixels, for the edges the
        // band makes to the dot while it stands still.
        s8 lc[8], rc[8];
        u8 lm[8], rm[8];
        for (u16 k = 0; k < 8; k++)
        {
            s16 a = (s16)(L0 - (s16)(k >> 2)), b = (s16)(R0 - (s16)((rowPh + k) / 3));
            if (a < 0) a = 0;
            if (b > 255) b = 255;
            lc[k] = (s8)(a >> 3); lm[k] = (u8)(0xFF >> (a & 7));
            rc[k] = (s8)(b >> 3); rm[k] = (u8)(0xFF << (7 - (b & 7)));
        }
        s16 was0 = gWipeLo[row], was1 = gWipeHi[row];
        if (whole0 > whole1) { whole0 = was0; whole1 = was1; }        // nothing whole: keep the row
        else if (was0 <= was1)
        {
            if (was0 < whole0) whole0 = was0;
            if (was1 > whole1) whole1 = was1;
        }
        gWipeToLo[row] = (s8)whole0; gWipeToHi[row] = (s8)whole1;
        if (cover1 < cover0) continue;
        // The row's four stretches, left to right: the left edge, what the band has just covered whole
        // on that side, the same on the right, and the right edge. Between the middle two lies what the
        // row already shows, which needs nothing. With no cell whole and nothing shown yet, all of the
        // covered cells are edge.
        s16 part[4][2];
        part[0][0] = cover0; part[0][1] = cover1;
        part[1][0] = part[2][0] = part[3][0] = 0;
        part[1][1] = part[2][1] = part[3][1] = -1;
        if (whole0 <= whole1)
        {
            part[0][1] = (s16)(whole0 - 1);
            part[3][0] = (s16)(whole1 + 1); part[3][1] = cover1;
            part[1][0] = whole0; part[1][1] = whole1;
            if (was0 <= was1)
            {
                part[1][1] = (s16)(was0 - 1);
                part[2][0] = (s16)(was1 + 1); part[2][1] = whole1;
            }
        }
        // What the row needs: a tile for each cell an edge crosses, and one for each cell the people's
        // mask only partly fills that the band has just covered whole.
        const u32 partRow = gWipePart[row], figRow = gWipeShared[row] & ~partRow;
        u16 need = 0, edges = 0;
        for (u16 p = 0; p < 4; p++)
        {
            s16 a = part[p][0], b = part[p][1];
            if (b < a) continue;
            if (p == 0 || p == 3) edges = (u16)(edges + (b - a + 1));
            else if (partRow)
                need = (u16)(need + wipeCount((partRow >> a) & (0xFFFFFFFFUL >> (31 - (b - a)))));
        }
        need = (u16)(need + edges);
        if (gWipeStaged + need > WIPE_STAGE || gWipeSlot + edges > WIPE_POOL)
        {
            for (u16 r = row; r < BACK_H; r++) { gWipeToLo[r] = gWipeLo[r]; gWipeToHi[r] = gWipeHi[r]; }
            break;
        }
        for (u16 p = 0; p < 4; p++)
        {
            s16 a = part[p][0], b = part[p][1];
            if (b < a) continue;
            const bool edge = p == 0 || p == 3;
            const u16 runSlot = gWipeSlot;
            // The cells of the stretch to look at: all of an edge's, the people's part-cells of the rest
            u32 bits = edge ? (0xFFFFFFFFUL >> (31 - (b - a))) : (u32)(partRow >> a);
            u32 *dmaFrom = NULL;              // cells that follow each other go out in one DMA
            u32 dmaTo = 0;
            u16 dmaLen = 0;
            for (s16 c = a; bits && c <= b; c++, bits >>= 1)
            {
                if (!(bits & 1)) continue;
                u16 cell = (u16)(row * BACK_W + c);
                bool fig = ((figRow >> c) & 1) != 0, split = ((partRow >> c) & 1) != 0;
                u32 maskL[2];
                const u8 *mask = (const u8 *)maskL;
                if (split)                                // merge the people's mask over this cell
                {
                    maskL[0] = maskL[1] = 0;
#if SIL_COUNT > 0
                    for (u16 i = 0; i < gActiveN; i++)
                    {
                        SilCursor *sc = &cur[i];
                        while (sc->cell < cell) silSkip(sc);
                        if (sc->cell == cell) silOrRows(maskL, silRowsOf(sc));
                    }
#endif
                }
                u32 *dst = wipeStageAt(gWipeStaged++);
                u32 to = edge ? (u32)wipePoolTile(gWipeSlot) * 32 : (u32)(TILE_USER_INDEX + cell) * 32;
                if (dmaLen && (dmaTo + dmaLen * 32 != to || dmaFrom + dmaLen * 8 != dst))
                {
                    DMA_queueDmaFast(DMA_VRAM, dmaFrom, dmaTo, (u16)(dmaLen * 16), 2);
                    dmaLen = 0;
                }
                if (!dmaLen) { dmaFrom = dst; dmaTo = to; }
                dmaLen++;
                if (edge)
                {
                    // The sprite's tile: the two reds where the window covers the line, clear
                    // elsewhere, so the picture shows until the edge has passed over the cell.
                    u8 cv[8];
                    for (u16 k = 0; k < 8; k++)
                    {
                        u8 v = 0;
                        if (c >= lc[k] && c <= rc[k])
                        {
                            v = 0xFF;
                            if (c == lc[k]) v &= lm[k];
                            if (c == rc[k]) v &= rm[k];
                        }
                        cv[k] = v;
                    }
                    if (split)
                        for (u16 k = 0; k < 8; k++)
                            dst[k] = WIPE_NIB(cv[k])
                                     & (RED_WIPE_BAND_INK ^ (WIPE_NIB(mask[k]) & RED_WIPE_SWAP));
                    else
                    {
                        // One colour over the cell: the lines of an edge repeat, so each pattern is
                        // spread out once.
                        const u32 ink = fig ? RED_WIPE_FIG_INK : RED_WIPE_BAND_INK;
                        s16 was = -1;
                        u32 val = 0;
                        for (u16 k = 0; k < 8; k++)
                        {
                            if ((s16)cv[k] != was) { was = (s16)cv[k]; val = WIPE_NIB(cv[k]) & ink; }
                            dst[k] = val;
                        }
                    }
                    gWipeSlot++;
                }
                else
                {
                    // Covered whole, the people's mask over part of it: the two reds by that mask, in
                    // the cell's own tile (packed pictures give every cell one) and in PAL0.
                    for (u16 k = 0; k < 8; k++)
                        dst[k] = RED_WIPE_BAND_INK ^ (WIPE_NIB(mask[k]) & RED_WIPE_SWAP);
                    gWipeDone[row] |= 1UL << c;   // its entry points at it from the next frame on
                }
            }
            if (dmaLen) DMA_queueDmaFast(DMA_VRAM, dmaFrom, dmaTo, (u16)(dmaLen * 16), 2);
            if (edge) wipeRunSprite(row, a, (u16)(b - a + 1), runSlot);
        }
    }
    if (!gWipeSprite) VDP_setSpriteFull(0, 0, 240, SPRITE_SIZE(1, 1), 0, 0);
    else VDP_setSpriteLink((u16)(gWipeSprite - 1), 0);
    VDP_updateSprites(gWipeSprite ? gWipeSprite : 1, DMA_QUEUE);
}

// The cells the band covers whole in the frame to come, and the step shape each of the row's two edges
// stands on. A row is a handful of instructions, which is what the sweep needs: with the exact path's
// per-cell edges above it the band ran at a third of the source's sixteen dots a frame, and it has to
// keep up with them. The cells the people are in keep the red the band gave them as it passed, since
// their entries are of priority and the shapes' sprites are not.
static void wipeSweepFrame(s16 left, s16 right)
{
    s16 q = 0, rem = 0;
    u32 *sp = (u32 *)vdpSpriteCache;
    const u16 leftAttr = TILE_ATTR_FULL(PAL0, FALSE, FALSE, FALSE, wipePoolTile(WIPE_LEFT_SLOT));
    const u16 rightAttr[3] = {
        TILE_ATTR_FULL(PAL0, FALSE, FALSE, FALSE, wipePoolTile(WIPE_RIGHT_SLOT)),
        TILE_ATTR_FULL(PAL0, FALSE, FALSE, FALSE, wipePoolTile(WIPE_RIGHT_SLOT + 2)),
        TILE_ATTR_FULL(PAL0, FALSE, FALSE, FALSE, wipePoolTile(WIPE_RIGHT_SLOT + 4)),
    };
    gWipeSprite = 2 * BACK_H;
    for (u16 row = 0; row < BACK_H; row++)
    {
        const s16 rowQ = q, rowPh = rem;
        rem += 8; while (rem >= 3) { rem -= 3; q++; }
        // The row's worst line: the left edge stands furthest right on its first line, the right edge
        // furthest left on its last. A cell is covered whole when it lies inside both.
        const s16 L0 = (s16)(left - 2 * row), R0 = (s16)(right - rowQ - (rowPh + 7) / 3);
        s16 lo = L0 <= 0 ? 0 : (s16)((L0 + 7) >> 3);
        s16 hi = R0 >= 255 ? (s16)(BACK_W - 1) : (s16)((R0 - 7) >> 3);
        const s16 was0 = gWipeLo[row], was1 = gWipeHi[row];
        // The edges to the dot: the shapes bridge from the edge to the cells covered whole, which the
        // row's worst line puts at most seven dots (left) or fifteen (right) away from it. A row whose
        // edge has left the screen hides its sprite, so the list and its links never change shape.
        const u16 n = (u16)(2 * row);
        sp[0] = WIPE_SPR_FIRST(L0 > 0 ? (s16)(row * 8) : WIPE_SPR_HIDDEN, SPRITE_SIZE(1, 1), n + 1);
        sp[1] = WIPE_SPR_SECOND(leftAttr, (s16)(L0 - 1));
        sp[2] = WIPE_SPR_FIRST(R0 < 255 ? (s16)(row * 8) : WIPE_SPR_HIDDEN, SPRITE_SIZE(2, 1),
                               n + 2 < 2 * BACK_H ? n + 2 : 0);
        sp[3] = WIPE_SPR_SECOND(rightAttr[rowPh], (s16)(right - rowQ - 15));
        sp += 4;
        if (hi < lo) { gWipeToLo[row] = (s8)was0; gWipeToHi[row] = (s8)was1; continue; }
        if (was0 <= was1)
        {
            if (was0 < lo) lo = was0;
            if (was1 > hi) hi = was1;
        }
        gWipeToLo[row] = (s8)lo; gWipeToHi[row] = (s8)hi;
    }
    VDP_updateSprites(gWipeSprite, DMA_QUEUE);
}

// The entries of the cells whose own tile the VBlank has just sent: from here the cell shows the mask
// to the dot instead of the one red the band gave it when it passed.
static void wipeFixEntries(void)
{
    if (!gWipeFixN) return;
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    for (u16 i = 0; i < gWipeFixN; i++)
    {
        const u16 cell = gWipeFix[i], row = (u16)(cell / BACK_W), col = (u16)(cell - row * BACK_W);
        *ctrl = VDP_WRITE_VRAM_ADDR((u32)bgb_addr
                                    + (((u32)(BG_MARGIN_Y + row) << planeWidthSft) + BG_MARGIN_X + col) * 2);
        *data = (u16)(RED_WIPE_OVER | (TILE_USER_INDEX + cell));
    }
    gWipeFixN = 0;
}

// A few of the people's part-cells get the tile that holds their mask to the dot. Making one costs
// about a twentieth of a frame and the sweep has to keep the source's sixteen dots a frame, so the
// band leaves them in one red as it passes and they are made good over the frames that follow. The
// red stands for the whole of the fade, so all of them are exact long before it goes out.
static void wipeRefine(u16 budget)
{
#if SIL_COUNT > 0
    SilCursor cur[SIL_MAX_ACTIVE];
    for (u16 i = 0; i < gActiveN; i++) silStart(&cur[i], gActiveSil[i]);
#endif
    gWipeStaged = 0;
    for (u16 row = 0; row < BACK_H; row++)
    {
        u32 todo = gWipePart[row] & ~gWipeDone[row];
        if (!todo) continue;
        const s16 lo = gWipeLo[row], hi = gWipeHi[row];
        if (lo > hi) continue;                    // nothing of the row is covered yet
        for (s16 c = lo; c <= hi; c++)
        {
            if (!((todo >> c) & 1)) continue;
            if (gWipeFixN >= budget) return;
            const u16 cell = (u16)(row * BACK_W + c);
            u32 maskL[2] = {0, 0};
            const u8 *mask = (const u8 *)maskL;
#if SIL_COUNT > 0
            for (u16 i = 0; i < gActiveN; i++)
            {
                SilCursor *sc = &cur[i];
                while (sc->cell < cell) silSkip(sc);
                if (sc->cell == cell) silOrRows(maskL, silRowsOf(sc));
            }
#endif
            u32 *dst = wipeStageAt(gWipeStaged++);
            for (u16 k = 0; k < 8; k++)
                dst[k] = RED_WIPE_BAND_INK ^ (WIPE_NIB(mask[k]) & RED_WIPE_SWAP);
            DMA_queueDmaFast(DMA_VRAM, dst, (u32)(TILE_USER_INDEX + cell) * 32, 16, 2);
            gWipeDone[row] |= 1UL << c;
            gWipeFix[gWipeFixN++] = cell;
        }
    }
}
static void wipeShow(void)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    const u16 band = TILE_ATTR_FULL(PAL0, FALSE, FALSE, FALSE, wipePoolTile(0));
    const u16 figure = TILE_ATTR_FULL(PAL0, TRUE, FALSE, FALSE, wipePoolTile(1));
    VDP_setAutoInc(2);
    for (u16 row = 0; row < BACK_H; row++)
    {
        s16 lo = gWipeToLo[row], hi = gWipeToHi[row], was0 = gWipeLo[row], was1 = gWipeHi[row];
        if (lo > hi) continue;
        for (u16 side = 0; side < 2; side++)
        {
            s16 c0 = side ? (s16)(was1 + 1) : lo, c1 = side ? hi : (s16)(was0 - 1);
            if (was0 > was1) { if (side) continue; c1 = hi; }         // the row showed nothing yet
            if (c1 < c0) continue;
            *ctrl = VDP_WRITE_VRAM_ADDR((u32)bgb_addr
                                        + (((u32)(BG_MARGIN_Y + row) << planeWidthSft) + BG_MARGIN_X + c0) * 2);
            if (!(gWipeShared[row] | gWipeDone[row]))
                for (s16 c = c0; c <= c1; c++) *data = band;
            else
            {
                u32 shared = gWipeShared[row] >> c0, done = gWipeDone[row] >> c0;
                u16 cell = (u16)(row * BACK_W + c0);
                for (s16 c = c0; c <= c1; c++, cell++, shared >>= 1, done >>= 1)
                    *data = (done & 1) ? (u16)(RED_WIPE_OVER | (TILE_USER_INDEX + cell))
                                       : ((shared & 1) ? figure : band);
            }
        }
        gWipeLo[row] = (s8)lo; gWipeHi[row] = (s8)hi;
    }
}

static void portRedWipe(void)
{
    if (gFadeActive) bgFadeRun();
    shadowAbort();
#if SIL_COUNT > 0
    silBlindFinish();                         // its phases write the tiles the band writes
    burnSync();                               // and its run buffer is where the band's tiles are made
#endif
    if (gSnowActive) snowStop();              // the sprites, their tiles and that RAM are the snow's
    gTextRestore = FALSE;                     // the band owns 13 and 14 until it is out
    const u8 page = gBankPage;
    bankSelect(back_bank[curBg]);             // the people's masks are in the picture's page
    wipeFindFigures();
    bankSelect(page);
    for (u16 row = 0; row < BACK_H; row++)
    {
        gWipeLo[row] = gWipeToLo[row] = 1;
        gWipeHi[row] = gWipeToHi[row] = 0;
    }
    // The pool's standing tiles: the two reds, and the step shapes the sweep's edges are drawn with.
    // The left edge takes a dot over the row's eight lines and the right two or three, by where the
    // row starts in the thirds; a shape's rightmost dot (left edge: its leftmost) is its own.
    u32 *pool = wipeStageAt(0);
    for (u16 k = 0; k < 8; k++)
    {
        pool[k] = RED_WIPE_BAND_INK;                                  // the band's red
        pool[8 + k] = RED_WIPE_FIG_INK;                               // the people's
        // The shapes are of the band's red where they are set and clear elsewhere, so the picture
        // shows through until the edge has passed over the dot.
        pool[16 + k] = WIPE_NIB((u8)(k < 4 ? 0x7F : 0xFF)) & RED_WIPE_BAND_INK;   // the left edge's step
        for (u16 ph = 0; ph < 3; ph++)
        {
            pool[24 + ph * 16 + k] = RED_WIPE_BAND_INK;               // all of the right pair's left
            pool[32 + ph * 16 + k] = WIPE_NIB((u8)(0xFF << ((ph + k) / 3))) & RED_WIPE_BAND_INK;
        }
    }
    VDP_loadTileData(pool, wipePoolTile(0), WIPE_FIRST_SLOT, CPU);
    PAL_setColor(RED_WIPE_BAND_IDX, (u16)(RED_WIPE_BAND * 2));
    PAL_setColor(RED_WIPE_FIG_IDX, (u16)(RED_WIPE_FIG * 2));
    const u16 began = (u16)vtimer;
    s16 left = RED_WIPE_START, right = RED_WIPE_START, toL, toR;
    for (;;)
    {
        u16 t = (u16)((u16)vtimer - began);   // the band's place is the frame's, not the loop's
        if (t >= RED_WIPE_FRAMES) break;
        wipeAt(t, &toL, &toR);
        if (toL != left || toR != right)
        {
            left = toL; right = toR;
            bankSelect(back_bank[curBg]);     // a frame's work may have shown another page
            // While the band grows and stands still its edges are made to the dot, with the people cut
            // out of them; the sweep takes the cell path, which keeps up with the source's sixteen dots.
            if (t < RED_WIPE_SLOW + RED_WIPE_HOLD) wipeStageFrame(left, right);
            else wipeSweepFrame(left, right);
            bankSelect(page);
        }
        updateSfxAdvanceBlock();
        doVBlankFrame();
        wipeShow();                           // the entries of the tiles the VBlank has just sent
        wipeFixEntries();
        if (t >= RED_WIPE_SLOW + RED_WIPE_HOLD) wipeRefine(WIPE_REFINE);
    }
    // The sweep has to reach the end of the screen before the red goes out, even where the frames it
    // took held more than one of its steps, and a row the stage could not hold has to catch up.
    wipeAt((u16)(RED_WIPE_FRAMES - 1), &toL, &toR);
    for (;;)
    {
        bool done = TRUE;
        for (u16 row = 0; row < BACK_H; row++)
            if (gWipeLo[row] > 0 || gWipeHi[row] < (s8)(BACK_W - 1)) { done = FALSE; break; }
        if (done) break;
        bankSelect(back_bank[curBg]);
        wipeSweepFrame(toL, toR);
        bankSelect(page);
        updateSfxAdvanceBlock();
        doVBlankFrame();
        wipeShow();
        wipeFixEntries();
        wipeRefine(WIPE_REFINE);
    }
    // The red goes out: the source takes its backdrop down, and the people's red with it.
    for (;;)
    {
        u16 f = (u16)((u16)vtimer - began - RED_WIPE_FRAMES);
        if (f > RED_WIPE_FADE) break;
        u16 step = (u16)(RED_WIPE_FADE - f);
        PAL_setColor(RED_WIPE_BAND_IDX, (u16)((RED_WIPE_BAND * step / RED_WIPE_FADE) * 2));
        PAL_setColor(RED_WIPE_FIG_IDX, (u16)((RED_WIPE_FIG * step / RED_WIPE_FADE) * 2));
        updateSfxAdvanceBlock(); doVBlankFrame();
        wipeFixEntries();
        wipeRefine(WIPE_REFINE_IDLE);
    }
    // Give the picture's plane and the borrowed colours back: the plane is blank (black) from here, and
    // what comes next - the 「終」 glyph of an ending - takes the snow's pool for its own tiles.
    VDP_fillTileMapRect(BG_B, 0, BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H);
    VDP_setSpriteFull(0, 0, 240, SPRITE_SIZE(1, 1), 0, 0);
    VDP_updateSprites(1, DMA_QUEUE);
    setTextReservedColors();
    gScreenBlack = TRUE;
    bgLoaded = FALSE;
}
#endif

#ifdef NVL_OP_PORT_RED
// Picture effect $0E ($03:948F, blood_tables.py): the source's blood picture runs down the black screen.
// 14 tilemaps grow it one tile row at a time, each shown four frames as it slides down 2 lines a frame;
// then the last one is stretched downwards from line PORT_BLOOD_STRETCH_FIRST up to _LAST, a line every
// 2 frames (the stretch's line table, by H-int), while the colours go to one red in 32 steps. The
// blood's tiles take the picture's VRAM; its pixel 0 and the plane around it are colour 1 of palette 1.
// The text waits for it.
#define BLOOD_ATTR TILE_ATTR_FULL(PAL1, FALSE, FALSE, FALSE, TILE_USER_INDEX)

static void bloodColors(u16 step)
{
    memcpy(gRedPal[1], port_blood_colors[step], sizeof(gRedPal[1]));
    PAL_setColors(16, gRedPal[1], 16, DMA_QUEUE);
}

// The source's colour step after the pass of line `line` ($03:95AD): 0 down to line 0x5E, then one
// step every 2 lines. MesenCE: a step shows on the second frame of the pass two lines on.
static u16 bloodStep(s16 line)
{
    s16 v = line - 0x20;
    if (v < 0 || v >= 0x40) v = 0x3F;
    return 31 - (v >> 1);
}

static void bloodFrame(void) { updateSfxAdvanceBlock(); snowTick(FALSE); doVBlankFrame(); }

static void portRedScreen(u16 delay)
{
    burnSync();
    if (gFadeActive) bgFadeRun();
    shadowAbort();
    // The screen is black from the input on (the source's too): the blood's tiles and a plane of its
    // colour 1 go in with the display off, then the first red comes `delay` frames after the input.
    memset(gRedPal, 0, sizeof(gRedPal));
    PAL_setColors(1, &gRedPal[0][1], 12, DMA_QUEUE);
    PAL_setColors(16, gRedPal[1], 48, DMA_QUEUE);
    doVBlankFrame();
    gRedScreen = TRUE;
    gScreenBlack = FALSE;
    bgLoaded = FALSE;
    const u8 page = gBankPage;
    const u16 *table = (const u16 *)BANK_BLOOD_DATA;
    VDP_setEnable(FALSE);
    VDP_fillTileMapRect(BG_B, TILE_ATTR_FULL(PAL1, FALSE, FALSE, FALSE, TILE_SYSTEM_INDEX + PORT_BLOOD_BACKDROP),
                        0, 0, 32, 32);
    VDP_setVerticalScroll(BG_B, 0);
    bankSelect(BANK_BLOOD);
    VDP_loadTileData((const u32 *)(table + 1 + PORT_BLOOD_MAPS), TILE_USER_INDEX, table[0], DMA);
    bankSelect(page);
    VDP_setEnable(TRUE);
    bloodColors(0);
    while ((s32)(NVL_inputAt() + delay - 1 - vtimer) > 0) bloodFrame();
    // Each tilemap: its rows into a staging buffer (sent in the next VBlank with the scroll), then a
    // frame for each offset. The last offset of the last one is the stretch's first pass (the same lines).
    u16 *rows = (u16 *)portStretchOffsets;
    for (u16 k = 0; k < PORT_BLOOD_MAPS; k++)
    {
        bankSelect(BANK_BLOOD);               // a frame's work may have shown another page
        const u16 *map = table + table[1 + k];
        u16 n = *map++;
        u16 *row = rows;
        for (u16 r = 0; r < n; r++, map += PORT_BLOOD_PERIOD)
            for (u16 c = 0, m = 0; c < 32; c++, m = m + 1 == PORT_BLOOD_PERIOD ? 0 : m + 1)
                *row++ = BLOOD_ATTR + map[m];
        bankSelect(page);
        VDP_setTileMapDataRect(BG_B, rows, 0, 0, 32, n, 32, DMA_QUEUE);
        for (u16 f = 0; f < (k + 1 < PORT_BLOOD_MAPS ? 4 : 3); f++)
        {
            VDP_setVerticalScrollVSync(BG_B, port_blood_steps[f]);
            bloodFrame();
        }
    }
    // The stretch: the line table of each pass in turn (double-buffered, switched right after the
    // VBlank), its colour step on its second frame.
    u16 buffer = 0;
    for (s16 line = PORT_BLOOD_STRETCH_FIRST; line >= PORT_BLOOD_STRETCH_LAST; line--)
    {
        portStretchTable(portStretchOffsets[buffer], line);
        bloodFrame();
        portStretchRows = portStretchOffsets[buffer];
        VDP_setVerticalScroll(BG_B, portStretchRows[0]);
        SYS_setHIntCallback(portStretchHInt);
        VDP_setHIntCounter(0);
        VDP_setHInterrupt(TRUE);
        bloodColors(bloodStep(line + 2));
        for (u16 f = 1; f < PORT_BLOOD_STRETCH_FRAMES; f++) bloodFrame();
        buffer ^= 1;
    }
    bloodColors(31);                          // the source then sets the red itself ($03:C04C)
    bloodFrame();
    VDP_setHInterrupt(FALSE);
    SYS_setHIntCallback(NULL);
    VDP_setVerticalScroll(BG_B, 0);
}

// A resume on the red screen: the effect's end, one red (every colour of the last step is the same).
static void portRedRestore(void)
{
    memset(gRedPal, 0, sizeof(gRedPal));
    PAL_setColors(1, &gRedPal[0][1], 12, DMA_QUEUE);
    PAL_setColors(32, gRedPal[2], 32, DMA_QUEUE);
    gRedScreen = TRUE;
    gScreenBlack = FALSE;
    bgLoaded = FALSE;
    VDP_fillTileMapRect(BG_B, TILE_ATTR_FULL(PAL1, FALSE, FALSE, FALSE, TILE_SYSTEM_INDEX + PORT_BLOOD_BACKDROP),
                        0, 0, 32, 32);
    VDP_setVerticalScroll(BG_B, 0);
    bloodColors(31);
}
#endif

#ifdef PORT_BLADES
// Picture effects $1E (close the picture) and $14 (open the next one): two opposite blades turn
// counterclockwise from the ray up and right of the middle, half a turn in PORT_BLADE_FRAMES
// frames (scripts/blades.py, measured on the source). The text stays. A table in a mapper page
// (BANK_BLADES) lists, frame by frame, the cells whose covered pixels change: a cell the blades
// have passed shows the blank tile (closing) or its picture (opening); a cell an edge crosses
// shows its picture tile with the covered (closing) or uncovered (opening) pixels cleared, in a
// tile of its own from a pool that the snow uses when it falls.
enum { BLADE_NONE, BLADE_CLOSE, BLADE_OPEN };
#define BLADE_CELLS (BACK_W * BACK_H)
#define BLADE_NO_SLOT 0xFF                    // the cell shows what it showed before the blades
#define BLADE_DONE 0xFE                       // the blades have passed the cell
#define BLADE_STEPS 90                        // table entries applied in one frame at most
#define BLADE_STAGED 60                       // tiles sent in one frame at most (the stage's size)
_Static_assert(BACK_W == 32, "Blade cells are numbered row * 32 + column");
_Static_assert(PORT_BLADE_POOL <= PORT_SNOW_WINDOW_TILES + PORT_SNOW_TAIL_TILES && PORT_BLADE_POOL < BLADE_DONE,
               "The blades' tiles exceed the snow's");
static u8 gBladeMode;
static u32 gBladeStart;                       // vtimer of frame 0
static s16 gBladeDone;                        // the last frame shown, -1 before the first
// gBladeStarted (declared before the burn): the first frame has been worked out (the buffers are in use)
static u16 gBladeOpenNext;                    // PORT_BLADES of the next load (opening), 0 if none
static u8 gBladeFreeN, gBladeLaterN;
static u16 gBladeMapN;
// The RAM is short, and the VDP takes few bytes per line while the screen shows: a frame's tiles
// are made in RAM and sent by DMA in the next VBlank, and their cells' map entries are written in
// the frame after, when the tiles are there; a tile given up is reused only after that. Each
// cell's picture tile is read once, into the snow's frame buffer (refilled by the snow every
// frame, idle without snow). The cells' tiles, the lists and the table entries go into the staff
// roll's tile buffer (idle before the roll); the tiles being sent into the burn's run buffer and
// the stretch's line table (idle while the blades turn: people and the stretch stop them).
typedef struct
{
    u8 slot[BLADE_CELLS];
    u8 free[PORT_BLADE_POOL], later[PORT_BLADE_POOL];
    u16 mapCell[BLADE_STEPS], mapEntry[BLADE_STEPS];
    u16 cells[BLADE_STEPS];                   // this frame's entries: cell | PORT_BLADE_FULL
    u8 burned[BLADE_CELLS / 8];               // cells with people burned in: their tile is read from VRAM
    u8 seen[BLADE_CELLS / 8];                 // cells already taken from a later frame in this update
} BladeRam;
_Static_assert(PORT_BLADE_POOL * 8 <= sizeof(portSnowTiles) / 4, "The blades' tiles exceed the snow's buffer");
_Static_assert(BLADE_STAGED <= 32 + sizeof(portStretchOffsets) / 32, "The blades' stage exceeds its buffers");
static BladeRam *gBladeRam;
#define gBladeSlot (gBladeRam->slot)
#define gBladeFree (gBladeRam->free)
#define gBladeOriginal ((u32 (*)[8])portSnowTiles)

static u32 *bladeStage(u16 i)
{
    return i < 32 ? gBurnRun[i] : ((u32 (*)[8])portStretchOffsets)[i - 32];
}

// Whether the buffers are free for the blades now.
static bool bladesCanTurn(void)
{
    u16 bytes;
    gBladeRam = (BladeRam *)CRD_scratch(&bytes);
    return gBladeRam && bytes >= sizeof(BladeRam) && !gSnowActive && !CRD_isActive()
#ifdef PORT_WAVES
        && !gWaveOn
#endif
        ;
}

static u16 bladeSlotTile(u8 slot)
{
    return slot < PORT_SNOW_WINDOW_TILES ? PORT_SNOW_WINDOW_TILE + slot
                                         : PORT_SNOW_TAIL_TILE + slot - PORT_SNOW_WINDOW_TILES;
}

// The cells with people burned in, taken when the blades start (people may be burned on a picture
// that the blades are to open, before they start).
static void bladeFindBurned(void)
{
    memset(gBladeRam->burned, 0, sizeof(gBladeRam->burned));
#if SIL_COUNT > 0
    bankSelect(back_bank[curBg]);                 // the masks are in the picture's page
    for (u16 i = 0; i < gActiveN; i++)
    {
        SilCursor sc;
        for (silStart(&sc, gActiveSil[i]); sc.cell != SIL_END; silSkip(&sc))
        {
            u16 cell = sc.cell;
            gBladeRam->burned[cell >> 3] |= (u8)(1 << (cell & 7));
        }
    }
#endif
}

static void bladeReset(void)
{
    gBladeMode = BLADE_NONE;
    gBladeStarted = FALSE;
    memset(gBladeSlot, BLADE_NO_SLOT, sizeof(gBladeSlot));
    gBladeFreeN = gBladeLaterN = 0;
    gBladeMapN = 0;
    gBladeDone = -1;
    for (u16 i = PORT_BLADE_POOL; i--; ) gBladeFree[gBladeFreeN++] = (u8)i;
}

// The cell's map entry without the base TILE_USER_INDEX, as the loader writes it.
static u16 bladeEntry(u16 cell, u16 word)
{
    return (word & 0xF800) | (gBgOwnTiles ? cell : (word & 0x07FF));
}

static void bladeLaterMap(u16 cell, u16 entry)
{
    gBladeRam->mapCell[gBladeMapN] = cell;
    gBladeRam->mapEntry[gBladeMapN++] = entry;
}

// Make a table entry's tile from its covered pixels in the stage (sent in the next VBlank) and keep
// its map entry for the frame after; a cell covered whole only changes its map entry.
static void bladeApply(u16 cell, u32 *tile)
{
    u16 word = back_map[curBg][cell];
    u16 entry = bladeEntry(cell, word) + TILE_USER_INDEX;
    u8 slot = gBladeSlot[cell];
    if (!tile)
    {
        bladeLaterMap(cell, gBladeMode == BLADE_OPEN ? entry : 0);
        if (slot < BLADE_DONE) gBladeRam->later[gBladeLaterN++] = slot;
        gBladeSlot[cell] = BLADE_DONE;
        return;
    }
    if (slot >= BLADE_DONE)
    {
        if (!gBladeFreeN) return;                // never with PORT_BLADE_POOL (blades.most_partial)
        slot = gBladeFree[--gBladeFreeN];
        gBladeSlot[cell] = slot;
        u32 *original = gBladeOriginal[slot];
        // The picture's pattern from its page; a cell with people burned in (or under a lens) is
        // read back from VRAM, which is slow while the screen shows.
        if ((gBladeRam->burned[cell >> 3] >> (cell & 7)) & 1 || lensChanges(cell))
        {
            burnSync();
            vu32 *ctrl = (vu32 *)VDP_CTRL_PORT, *data = (vu32 *)VDP_DATA_PORT;
            VDP_setAutoInc(2);                // a fill before leaves a step of 1
            *ctrl = VDP_READ_VRAM_ADDR((u32)(entry & 0x07FF) * 32);
            for (u16 r = 0; r < 8; r++) original[r] = *data;
        }
        else
        {
            const u32 *pattern = (const u32 *)back_tile_data[curBg] + (u32)(word & 0x07FF) * 8;
            for (u16 r = 0; r < 8; r++) original[r] = pattern[r];
        }
    }
    const u32 *original = gBladeOriginal[slot];
    if (gBladeMode == BLADE_CLOSE)
        for (u16 r = 0; r < 8; r++) tile[r] = original[r] & ~tile[r];
    else
        for (u16 r = 0; r < 8; r++) tile[r] &= original[r];
    u16 at = bladeSlotTile(slot);
    DMA_queueDmaFast(DMA_VRAM, tile, (u32)at * 32, 16, 2);   // RAM: no 128 KB boundary in a tile
    bladeLaterMap(cell, (entry & 0xF800) | at);
}

// The map entries of the tiles sent in the last VBlank, and the tiles given up before them.
static void bladeShowSent(void)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    for (u16 i = 0; i < gBladeMapN; i++)
    {
        u16 cell = gBladeRam->mapCell[i];
        u16 x = BG_MARGIN_X + (cell & 31), y = BG_MARGIN_Y + (cell >> 5);
        *ctrl = VDP_WRITE_VRAM_ADDR((u32)bgb_addr + (((u32)y << planeWidthSft) + x) * 2);
        *data = gBladeRam->mapEntry[i];
    }
    gBladeMapN = 0;
    while (gBladeLaterN) gBladeFree[gBladeFreeN++] = gBladeRam->later[--gBladeLaterN];
}

static void bladesFinish(void)
{
    if (gBladeMode == BLADE_CLOSE)
        VDP_fillTileMapRect(BG_B, 0, BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H);
    else if (gBladeMode == BLADE_OPEN)
    {
        u16 map[BACK_W];
        for (u16 y = 0; y < BACK_H; y++)
        {
            for (u16 x = 0; x < BACK_W; x++) map[x] = bladeEntry(y * BACK_W + x, back_map[curBg][y * BACK_W + x]);
            VDP_setTileMapDataRectEx(BG_B, map, TILE_USER_INDEX, BG_MARGIN_X, BG_MARGIN_Y + y, BACK_W, 1, BACK_W, CPU);
        }
    }
    bladeReset();
}

// Show the end at once (a new picture, people, the stretch, the roll or snow need the buffers).
static void bladesStop(void)
{
    if (gBladeMode == BLADE_NONE) return;
    u8 page = gBankPage;
    bankSelect(back_bank[curBg]);
    bladesFinish();
    bankSelect(page);
}

static void bladesTick(void)
{
    if (gBladeMode == BLADE_NONE) return;
    s32 f = (s32)(vtimer - gBladeStart);
    if (f < 0) return;
    if (f >= PORT_BLADE_FRAMES - 1 || gSnowActive || CRD_isActive()) { bladesStop(); return; }
    bladeShowSent();
    // The cells that changed since the last frame shown. A cell is partly covered for some frames and
    // then passed (FULL), once. The passed cells come first, from the oldest frame on: they cost a map
    // entry each, and one left out would keep its old state to the end (with many people burned in,
    // the updates fall behind and every one reaches its limits). If they do not all fit, the rest
    // start the next update. Then the cells an edge crosses, each as the latest frame has it, read
    // from the newest back: their covered pixels are copied to the stage in the table's page, then
    // made into tiles in the picture's. Those that do not fit are left out: a later frame has
    // them again, or passes them.
    u8 page = gBankPage;
    if (!gBladeStarted) { bladeFindBurned(); gBladeStarted = TRUE; }
    const u16 *table = (const u16 *)BANK_BLADES_DATA;
    bankSelect(BANK_BLADES);
    memset(gBladeRam->seen, 0, sizeof(gBladeRam->seen));
    u16 n = 0, staged = 0;
    s16 through = (s16)f;                        // the last frame whose passed cells are all taken
    for (s16 k = gBladeDone + 1; k <= (s16)f && through == (s16)f; k++)
    {
        for (u16 at = table[k], end = table[k + 1]; at < end; )
        {
            u16 word = table[at], cell = word & ~PORT_BLADE_FULL;
            if (!(word & PORT_BLADE_FULL)) { at += 5; continue; }
            at++;
            if (gBladeSlot[cell] == BLADE_DONE) continue;
            if (n == BLADE_STEPS - BLADE_STAGED / 2) { through = k - 1; break; }
            gBladeRam->seen[cell >> 3] |= (u8)(1 << (cell & 7));
            gBladeRam->cells[n++] = word;
        }
    }
    for (s16 k = through; k > gBladeDone && staged < BLADE_STAGED && n < BLADE_STEPS; k--)
    {
        for (u16 at = table[k], end = table[k + 1]; at < end; )
        {
            u16 word = table[at], cell = word & ~PORT_BLADE_FULL;
            if (word & PORT_BLADE_FULL) { at++; continue; }
            u8 bit = (u8)(1 << (cell & 7)), *seen = &gBladeRam->seen[cell >> 3];
            if (!(*seen & bit) && gBladeSlot[cell] != BLADE_DONE)
            {
                if (staged == BLADE_STAGED || n == BLADE_STEPS) break;
                const u8 *rows = (const u8 *)(table + at + 1);       // a byte a row (scripts/blades.py)
                u32 *tile = bladeStage(staged++);
                for (u16 r = 0; r < 8; r++) tile[r] = blindNibbles[rows[r]];
                *seen |= bit;
                gBladeRam->cells[n++] = word;
            }
            at += 5;
        }
    }
    bankSelect(back_bank[curBg]);
    staged = 0;
    for (u16 k = 0; k < n; k++)
    {
        u16 cell = gBladeRam->cells[k];
        if (cell & PORT_BLADE_FULL) bladeApply(cell & ~PORT_BLADE_FULL, NULL);
        else bladeApply(cell, bladeStage(staged++));
    }
    gBladeDone = through;
    bankSelect(page);
}

// $1E: close the picture on the screen; the text waits until it is closed.
static void bladesClose(u16 delay)
{
    plainTiles(curBg);
    u32 start = vtimer + delay;
    if (gSourceNextInputDelay != 0xFFFF)
    {
        u32 at = NVL_inputAt() + gSourceNextInputDelay;
        if ((s32)(at - start) > 0) start = at;
        gSourceNextInputDelay = 0xFFFF;
    }
    if (!bgLoaded || gScreenBlack) return;
    if (!bladesCanTurn())
    {
        VDP_fillTileMapRect(BG_B, 0, BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H);
        return;
    }
    bladeReset();
    gBladeMode = BLADE_CLOSE;
    gBladeStart = start;
    while (gBladeMode != BLADE_NONE) { updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
}

// Called by the loader: a picture that $14 opens is hidden behind the blank tile until then.
static void bladesArm(u16 picture)
{
    if (!gBladeOpenNext) return;
    plainTiles(picture);
    u16 delay = gBladeOpenNext & ~PORT_BLADE_OPEN;
    gBladeOpenNext = 0;
    if (!bladesCanTurn()) return;             // shown at once
    VDP_fillTileMapRect(BG_B, 0, BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H);
    bladeReset();
    gBladeMode = BLADE_OPEN;
    gBladeStart = gSourceBgIssuedAt + delay;
    if ((s32)(vtimer - gBladeStart) > 0) gBladeStart = vtimer;
}
#endif

#if defined(NVL_OP_PORT_SLIT) || defined(NVL_OP_PORT_TV_OFF)
// A cell column of plane B: the picture's map entries again, or the blank tile. The picture effects
// whose source hides it behind a window ($18, $2E and $17 from the sides, $2F from both) close it
// here by whole columns, since the Mega Drive's window is not at dot precision.
static void portMapColumn(u16 x, bool show)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    VDP_setAutoInc((u8)(2 << planeWidthSft));     // down the column
    *ctrl = VDP_WRITE_VRAM_ADDR((u32)bgb_addr + (((u32)BG_MARGIN_Y << planeWidthSft) + BG_MARGIN_X + x) * 2);
    for (u16 cell = x; cell < BACK_W * BACK_H; cell += BACK_W)
    {
        u16 word = back_map[curBg][cell];
        *data = show ? (u16)(((word & 0xF800) | (gBgOwnTiles ? cell : (word & 0x07FF))) + TILE_USER_INDEX) : 0;
    }
    VDP_setAutoInc(2);
}
#endif
#if PORT_OVERLAYS && defined(NVL_OP_PORT_TV_OFF)
// Plane B with the overlay's cells alone, or the whole picture again. The source keeps the two on
// separate layers: the television that goes off takes BG1 (the picture) off the screen and leaves
// BG2 (its casing) on, until service $12 takes BG2 off as well or picture effect $0F puts BG1 back.
// The Mega Drive carries both in plane B, a cell being the picture or the overlay, so "the casing
// alone" is this picture's map with every cell outside the pair's runs left blank; those cells
// already hold the overlay's tiles, so nothing more has to be stored for it.
static void overlayMapAlone(bool alone)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    u16 run = overlay_run_at[gOverlayPair], runEnd = overlay_run_at[gOverlayPair + 1];
    for (u16 y = 0; y < BACK_H; y++)
    {
        *ctrl = VDP_WRITE_VRAM_ADDR((u32)bgb_addr + ((((u32)BG_MARGIN_Y + y) << planeWidthSft) + BG_MARGIN_X) * 2);
        for (u16 cell = y * BACK_W, end = cell + BACK_W; cell < end; cell++)
        {
            bool keep = TRUE;
            if (alone)
            {
                // The runs are in order, so one cursor walks them as the cells go by.
                while (run < runEnd && overlay_run_first[run] + overlay_run_len[run] <= cell) run++;
                keep = run < runEnd && overlay_run_first[run] <= cell;
            }
            u16 word = back_map[curBg][cell];
            *data = keep ? (u16)(((word & 0xF800) | (gBgOwnTiles ? cell : (word & 0x07FF))) + TILE_USER_INDEX) : 0;
        }
    }
}
#endif
#ifdef NVL_OP_PORT_SLIT
// Picture effects $18 (close the picture), $2E (close it in finer steps) and $17 (open the next
// one): the picture, with its people, closes from both sides to a vertical line in the middle and
// opens from it. The source's window moves PORT_SLIT's dots a side a frame until the two sides meet
// at dot 128 ($03:B168 and $03:B117 by 8, so 16 frames; $03:B163 by 3, so 43). The text stays.
// A step here is a column of plane B's cells on each side - the blank tile, or the picture's map
// entries again - so a finer source step shows the same columns, each held for its own frames.
#define SLIT_OPENS 0x8000
#define SLIT_DOTS 8                           // dots in a cell column
#define SLIT_FRAMES (BACK_W / 2)              // columns a side
enum { SLIT_NONE, SLIT_CLOSING, SLIT_OPENING };
static u8 gSlitMode;
static u16 gSlitStep = SLIT_DOTS;             // dots a side a frame
static u32 gSlitStart;                        // vtimer of frame 0
static s16 gSlitDone;                         // the last column shown, -1 before the first
static u16 gSlitOpenNext;                     // PORT_SLIT of the next load (opening), 0 if none

static void slitTick(void)
{
    if (gSlitMode == SLIT_NONE) return;
    s32 f = (s32)(vtimer - gSlitStart);
    if (f < 0) return;
    // The source's last frame is the one its window reaches dot 128 on; here the last column.
    s32 last = (SLIT_FRAMES * SLIT_DOTS + gSlitStep - 1) / gSlitStep - 1;
    bool done = f >= last;
    s16 column = done ? SLIT_FRAMES - 1 : (s16)(f * gSlitStep / SLIT_DOTS);
    u8 page = gBankPage;
    bankSelect(back_bank[curBg]);
    for (s16 k = gSlitDone + 1; k <= column; k++)
    {
        u16 x = gSlitMode == SLIT_CLOSING ? (u16)k : (u16)(SLIT_FRAMES - 1 - k);
        portMapColumn(x, gSlitMode == SLIT_OPENING);
        portMapColumn(BACK_W - 1 - x, gSlitMode == SLIT_OPENING);
    }
    bankSelect(page);
    gSlitDone = column;
    if (done) gSlitMode = SLIT_NONE;
}

// $18 and $2E: close the picture on the screen; the text waits until it is closed.
// PORT_SLIT: SLIT_OPENS | the source's dots a frame << 8 | the frames from the command.
static void slitClose(u16 arg)
{
    u16 delay = arg & 0xFF;
    gSlitStep = (arg >> 8) & 0x7F;
    if (!gSlitStep) gSlitStep = SLIT_DOTS;
    u32 start = vtimer + delay;
    if (gSourceNextInputDelay != 0xFFFF)
    {
        u32 at = NVL_inputAt() + gSourceNextInputDelay;
        if ((s32)(at - start) > 0) start = at;
        gSourceNextInputDelay = 0xFFFF;
    }
    if (!bgLoaded || gScreenBlack) return;
    gSlitMode = SLIT_CLOSING;
    gSlitStart = start;
    gSlitDone = -1;
    while (gSlitMode != SLIT_NONE) { updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
}

// Called by the loader: a picture that $17 opens is hidden behind the blank tile until then. A
// picture loaded while another opens shows whole.
static void slitArm(void)
{
    gSlitMode = SLIT_NONE;
    if (!gSlitOpenNext) return;
    u16 delay = gSlitOpenNext & 0xFF;
    gSlitStep = (gSlitOpenNext >> 8) & 0x7F;
    if (!gSlitStep) gSlitStep = SLIT_DOTS;
    gSlitOpenNext = 0;
    VDP_fillTileMapRect(BG_B, 0, BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H);
    gSlitMode = SLIT_OPENING;
    gSlitDone = -1;
    gSlitStart = gSourceBgIssuedAt + delay;
    if ((s32)(vtimer - gSlitStart) > 0) gSlitStart = vtimer;
}
#endif

#if defined(NVL_OP_PORT_BAND) && defined(PORT_BAND_CLOSE_STEPS)
/* Picture effects $1C (close the picture to a horizontal line in the middle) and $1B (open the next
 * one from it): the source's window hides port_band_close / port_band_open lines at the top and at
 * the bottom of the screen, one entry a frame, over BG1 and BG2 but not over BG3, so the text stays
 * ($03:AF06, $03:AF80 and the table builder $03:B052; converter/common/slit_band.py). A step here is
 * whole cell rows of plane B - the blank tile, or the picture's map entries again - as the vertical
 * slit's step is whole columns, since the Mega Drive's window is not at dot precision.
 */
#define BAND_OPENS 0x8000
#define BAND_ROWS (BACK_H / 2)                // cell rows a side, which PORT_BAND_HALF lines are
enum { BAND_NONE, BAND_CLOSING, BAND_OPENING };
static u8 gBandMode;
static u32 gBandStart;                        // vtimer of frame 0
static s16 gBandHidden;                       // rows hidden a side as the screen stands
static u16 gBandOpenNext;                     // PORT_BAND of the next load (opening), 0 if none

// A cell row of plane B, as portMapColumn is a column of it.
static void portMapRow(u16 y, bool show)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    *ctrl = VDP_WRITE_VRAM_ADDR((u32)bgb_addr + ((((u32)BG_MARGIN_Y + y) << planeWidthSft) + BG_MARGIN_X) * 2);
    for (u16 cell = y * BACK_W, end = cell + BACK_W; cell < end; cell++)
    {
        u16 word = back_map[curBg][cell];
        *data = show ? (u16)(((word & 0xF800) | (gBgOwnTiles ? cell : (word & 0x07FF))) + TILE_USER_INDEX) : 0;
    }
}

static void bandTick(void)
{
    if (gBandMode == BAND_NONE) return;
    s32 f = (s32)(vtimer - gBandStart);
    if (f < 0) return;
    bool closing = gBandMode == BAND_CLOSING;
    u16 steps = closing ? PORT_BAND_CLOSE_STEPS : PORT_BAND_OPEN_STEPS;
    // The open's table stops short of the whole picture ($0C lines a side) and the source's cleanup
    // takes the window off on the frame after its last step ($03:AFEE), so the open runs one frame
    // longer than its table and that frame is the whole picture.
    u16 frames = closing ? steps : (u16)(steps + 1);
    bool done = f >= (s32)frames - 1;
    u16 at = (u16)f < steps ? (u16)f : (u16)(steps - 1);
    // The row the source's window has reached: its lines rounded to the row they fall in, so a row
    // goes when the window has covered half of it.
    s16 rows = (s16)((u16)(closing ? port_band_close[at] : port_band_open[at]) + 4) / 8;
    if (done && !closing) rows = 0;
    u8 page = gBankPage;
    bankSelect(back_bank[curBg]);
    for (s16 k = rows; k < gBandHidden; k++) { portMapRow((u16)k, TRUE); portMapRow(BACK_H - 1 - (u16)k, TRUE); }
    for (s16 k = gBandHidden; k < rows; k++) { portMapRow((u16)k, FALSE); portMapRow(BACK_H - 1 - (u16)k, FALSE); }
    bankSelect(page);
    gBandHidden = rows;
    if (done) gBandMode = BAND_NONE;
}

// $1C: close the picture on the screen; the text waits until it is closed.
// PORT_BAND: BAND_OPENS | the frames from the command.
static void bandClose(u16 arg)
{
    u16 delay = arg & 0xFF;
    u32 start = vtimer + delay;
    if (gSourceNextInputDelay != 0xFFFF)
    {
        u32 at = NVL_inputAt() + gSourceNextInputDelay;
        if ((s32)(at - start) > 0) start = at;
        gSourceNextInputDelay = 0xFFFF;
    }
    if (!bgLoaded || gScreenBlack) return;
    gBandMode = BAND_CLOSING;
    gBandStart = start;
    gBandHidden = 0;
    while (gBandMode != BAND_NONE) { updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
}

// Called by the loader: a picture that $1B opens is hidden behind the blank tile until then.
static void bandArm(void)
{
    gBandMode = BAND_NONE;
    if (!gBandOpenNext) return;
    u16 delay = gBandOpenNext & 0xFF;
    gBandOpenNext = 0;
    VDP_fillTileMapRect(BG_B, 0, BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H);
    gBandMode = BAND_OPENING;
    gBandHidden = BAND_ROWS;
    gBandStart = gSourceBgIssuedAt + delay;
    if ((s32)(vtimer - gBandStart) > 0) gBandStart = vtimer;
}
#endif

#if defined(NVL_OP_PORT_TV_OFF) && defined(PORT_TV_STEPS)
/* Picture effect $2F ($03:A46F): the television goes off. The source walks the steps of its table
 * ($03:A546, converter/md/television.py) one frame apart, and each of them
 *  - squeezes the picture's lines into the band between its top and bottom (the line table of
 *    $03:A82B, portBandTable, sent to BG1's vertical scroll by HDMA),
 *  - hides the picture outside its window's two edges (window 1 inverted over BG1), which close by
 *    eight dots a side a step, and
 *  - adds its fixed colour to BG1 (COLDATA, white at an intensity of 0 up to 28 of 31), so the
 *    band brightens as it shrinks.
 * The source then puts the colour back to black and turns BG1 off ($03:A5A7).
 *
 * Here the band is the same line table over plane B (as the squeeze's is), the window is whole cell
 * columns of plane B's map (portMapColumn, as $18's eight dots a side a frame are), and the fixed
 * colour is added to the picture's colours and to the figures' inks, the text's three in PAL0 left
 * alone (as the whiteout leaves them). The text stays on the screen, as it does on the source.
 */
#define TV_SETUP 2            // frames from the command to the first step. The source takes 23 from
                              // the command to the $0F that follows it (MesenCE, the way of ending
                              // 20, 2026-12-04), so its own wait is four; two of those four are
                              // spent here by the loop itself, whose first band and palette reach
                              // the screen a frame after they are written. Measured with the two
                              // runs side by side: with four, every stage of the squeeze came two
                              // frames after the source's; with two they are on the same frames.
static void portTvOff(void)
{
    static const u16 blackScreen[64] = {[15]=RGB24_TO_VDPCOLOR(0xFFFFFF)};
    u16 *original = gPalKept, *palette = gPalWork;
#ifdef PORT_BLADES
    bladesStop();                             // the blades stage their tiles in portStretchOffsets
#endif
#ifdef PORT_WAVES
    waveStop();                               // and so does the wave
#endif
#ifdef PORT_STATIC_TILES
    staticStop();                             // the effect that runs takes the static's slot
#endif
    if (gFadeActive) bgFadeRun();
    // The source works on BG1: with the picture off the screen (its own BG1 off), the steps run and
    // nothing shows. The way turns the television off again while the screen is already black, so
    // spend the frames and leave it black - otherwise the step's palette would bring the picture back.
    if (gScreenBlack || !bgLoaded)
    {
        u16 left = TV_SETUP + PORT_TV_STEPS + 1;
#if PORT_OVERLAYS
        // The steps write the picture's palette to CGRAM again, so the colours the fade took away
        // come back - and with BG2 on, its casing shows on the black screen while BG1 stays off.
        // Measured 2026-12-04: the casing is there 4 frames into the effect (the two frames of the
        // run-up and the first step), and stays at one brightness to the end (the white is added
        // to BG1 alone), so the rest of the frames are just spent.
        if (bgLoaded && gOverlayOn && gOverlayPair != 0xFFFF)
        {
            for (u16 frame = 0; frame < TV_SETUP + 2; frame++) doVBlankFrame();
            left -= TV_SETUP + 2;
            u8 bank = gBankPage;
            bankSelect(back_bank[curBg]);
            overlayMapAlone(TRUE);
            bankSelect(bank);
            gOverlayAlone = TRUE;
            setBackgroundPaletteInstant(curBg);
        }
#endif
        for (u16 frame = 0; frame < left; frame++) doVBlankFrame();
        return;
    }
    readBackgroundPalette(original);
    /* The original clears these off-screen rows before enabling HDMA. */
    VDP_fillTileMapRect(BG_B, 0, 0, 28, 32, 4);
    port_stretch_active = 1; port_stretch_frames = 0;
    for (u16 frame = 0; frame < TV_SETUP; frame++) doVBlankFrame();
    u16 buffer = 0, hiddenLeft = 0, hiddenRight = 0;
    for (u16 step = 0; step < PORT_TV_STEPS; step++)
    {
        portBandTable(portStretchOffsets[buffer], port_tv_top[step], port_tv_bottom[step]);
        // The step's white, in the Mega Drive's three bits a component, added to every colour of the
        // picture and of the people on it; 13, 14 and 15 of PAL0 are the text's and stay. Colour 0
        // is the screen behind the band (the rows outside it show no tile), and the source leaves it
        // black as well: its colour maths is on BG1 alone (CGADSUB $01), not on the backdrop.
        u16 add = (port_tv_white[step] * 7 + 15) / 31;
        for (u16 i = 0; i < 64; i++)
        {
            u16 color = original[i];
            if (i && ((i >> 4) || (i & 15) < 13))
            {
                u16 lit = 0;
                for (u16 shift = 1; shift <= 9; shift += 4)
                {
                    u16 c = ((color >> shift) & 7) + add;
                    lit |= (c > 7 ? 7 : c) << shift;
                }
                color = lit;
            }
            palette[i] = color;
        }
        PAL_setColors(0, palette, 64, DMA_QUEUE);
        doVBlankFrame();
        portStretchRows = portStretchOffsets[buffer];
        VDP_setVerticalScroll(BG_B, portStretchRows[0]);
        SYS_setHIntCallback(portStretchHInt);
        VDP_setHIntCounter(0);
        VDP_setHInterrupt(TRUE);
        // The columns the window has left behind: one is hidden once all eight of its dots are
        // outside the edge, so the eight dots a step are a column a step.
        u16 left = port_tv_left[step] / 8, right = BACK_W - 1 - port_tv_right[step] / 8;
        if (left > hiddenLeft || right > hiddenRight)
        {
            u8 page = gBankPage;
            bankSelect(back_bank[curBg]);
            while (hiddenLeft < left) portMapColumn(hiddenLeft++, FALSE);
            while (hiddenRight < right) portMapColumn(BACK_W - 1 - hiddenRight++, FALSE);
            bankSelect(page);
        }
        port_stretch_frames++;
        buffer ^= 1;
    }
    doVBlankFrame();
    VDP_setHInterrupt(FALSE);
    SYS_setHIntCallback(NULL);
    PAL_setColors(0, blackScreen, 64, CPU);
    VDP_setVerticalScroll(BG_B, 0);
    gScreenBlack = TRUE;
    doVBlankFrame();
    port_stretch_active = 0;
    // The hidden columns come back now that the screen is black: the next picture is loaded over
    // them, but the same picture loaded again keeps the map it has (bgLoadIsShort).
    u8 page = gBankPage;
    bankSelect(back_bank[curBg]);
#if PORT_OVERLAYS && defined(NVL_OP_PORT_TV_OFF)
    // A television's casing over this picture stays on screen, as the source's BG2 does: write the
    // map with the overlay's cells alone (they cover every column, hidden ones included) and give
    // the picture's colours back. What goes off the screen is the picture, not the casing.
    if (gOverlayOn && gOverlayPair != 0xFFFF)
    {
        overlayMapAlone(TRUE);
        gOverlayAlone = TRUE;
        PAL_setColors(0, original, 64, CPU);
        bankSelect(page);
        return;
    }
#endif
    while (hiddenLeft) portMapColumn(--hiddenLeft, TRUE);
    while (hiddenRight) portMapColumn(BACK_W - hiddenRight--, TRUE);
    bankSelect(page);
}
#endif

#ifdef PORT_STATIC_TILES
/* Picture effect $0F ($03:A135): the static between the television's channels
 * (converter/md/television.py). The source builds PORT_STATIC_TILES noise tiles in WRAM out of a
 * seed tile of one colour, fills BG1's map with them at random, turns BG1 on, and then every frame
 * until $103A 0 cancels it flips PORT_STATIC_FLIPS random bits of those tiles - one bit of one
 * pixel, never the top one, so a pixel stays in the seed's run of eight colours - and writes those
 * eight colours with eight picks of a ramp, which makes the whole field flicker.
 *
 * Here the tiles are in VRAM, among the picture's own cell tiles: the static takes the tiles of
 * PORT_STATIC_TILES cells in a row that the casing does not use (the picture is off the screen
 * while it runs, so those cells show the noise themselves, and the next picture writes every tile
 * again). Its colours are PAL0 1-8 - the pictures the static runs on are quantized without PAL0
 * (build_route_backgrounds.static_backgrounds), as the snow's and the curtain's are - so a pixel
 * holds 1 + the source's three-bit value.
 */
_Static_assert(PORT_STATIC_TILES && !(PORT_STATIC_TILES & (PORT_STATIC_TILES - 1)),
               "The static's tiles are picked with a mask, so there must be a power of two of them");
static u16 gStaticOn;                         // the static is running (PORT_STATIC 1 until 0)
static u16 gStaticBase;                       // the first cell whose VRAM tile the noise took
static u16 gStaticAttr;                       // the map word of that first tile

// One bit of one pixel, read back and written in VRAM as the source's flips are in WRAM.
static void staticFlip(u16 tile, u16 x, u16 y, u16 bit)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    u32 at = (u32)tile * 32 + y * 4 + ((x >> 1) & 2);
    u16 shift = (3 - (x & 3)) * 4;
    *ctrl = VDP_READ_VRAM_ADDR(at);
    u16 word = *data;
    u16 value = ((((word >> shift) & 0xF) - 1) ^ (1 << bit)) & 7;
    *ctrl = VDP_WRITE_VRAM_ADDR(at);
    *data = (u16)((word & ~(0xF << shift)) | ((value + 1) << shift));
}

// The eight colours as $03:A1CE picks them: v = (5v + $17) & $0E a step from a random start, into
// PAL0 1-8 (the source writes colours 8-15, the run its seed tile starts).
static void staticColors(void)
{
    u16 colors[PORT_STATIC_COLORS], v = random() & 0x1E;
    for (u16 i = 0; i < PORT_STATIC_COLORS; i++)
    {
        v = (u16)(v * 5 + 0x17) & 0x0E;
        colors[i] = port_static_colors[v >> 1];
    }
    PAL_setColors(1, colors, PORT_STATIC_COLORS, DMA_QUEUE_COPY);   // the colours are on the stack
}

// Plane B with the static on it: the casing's cells keep the picture, every other cell takes one of
// the noise tiles at random, as the source fills BG1's map with its tiles 1-16 ($03:A1AC).
static void staticMap(void)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    VDP_setAutoInc(2);                        // a transfer before may have left another step
#if PORT_OVERLAYS
    u16 run = 0, runEnd = 0;
    if (gOverlayPair != 0xFFFF)
    {
        run = overlay_run_at[gOverlayPair];
        runEnd = overlay_run_at[gOverlayPair + 1];
    }
#endif
    for (u16 y = 0; y < BACK_H; y++)
    {
        *ctrl = VDP_WRITE_VRAM_ADDR((u32)bgb_addr + ((((u32)BG_MARGIN_Y + y) << planeWidthSft) + BG_MARGIN_X) * 2);
        for (u16 cell = y * BACK_W, end = cell + BACK_W; cell < end; cell++)
        {
            bool casing = FALSE;
#if PORT_OVERLAYS
            while (run < runEnd && overlay_run_first[run] + overlay_run_len[run] <= cell) run++;
            casing = run < runEnd && overlay_run_first[run] <= cell;
#endif
            if (casing)
            {
                u16 word = back_map[curBg][cell];
                *data = (u16)(((word & 0xF800) | (gBgOwnTiles ? cell : (word & 0x07FF))) + TILE_USER_INDEX);
            }
            else *data = (u16)(gStaticAttr + (random() & (PORT_STATIC_TILES - 1)));
        }
    }
}

// The first run of PORT_STATIC_TILES cells the casing does not cover; the converter has checked
// that the pictures the static runs on leave one (build_route_backgrounds.static_room).
static u16 staticCells(void)
{
#if PORT_OVERLAYS
    if (gOverlayPair != 0xFFFF)
    {
        u16 run = overlay_run_at[gOverlayPair], runEnd = overlay_run_at[gOverlayPair + 1], free = 0;
        for (u16 cell = 0; cell < BACK_W * BACK_H; cell++)
        {
            while (run < runEnd && overlay_run_first[run] + overlay_run_len[run] <= cell) run++;
            if (run < runEnd && overlay_run_first[run] <= cell) free = 0;
            else if (++free == PORT_STATIC_TILES) return cell + 1 - PORT_STATIC_TILES;
        }
    }
#endif
    return 0;                                 // no casing: every cell is the static's anyway
}

// The tiles the source's seed tile gives: every pixel the first colour of the run (its value 0).
static void staticSeed(void)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    VDP_setAutoInc(2);
    *ctrl = VDP_WRITE_VRAM_ADDR((u32)(TILE_USER_INDEX + gStaticBase) * 32);
    for (u16 word = 0; word < PORT_STATIC_TILES * 16; word++) *data = 0x1111;
}

static void staticTick(void)
{
    if (!gStaticOn) return;
    for (u16 k = 0; k < PORT_STATIC_FLIPS; k++)
    {
        // $03:A21B: a random byte of the tiles and a random bit of it, drawn again while the byte
        // is the top plane's (the pixel would leave the run of eight).
        u16 r, at;
        do { r = random(); at = (u16)((r >> 8) | (r << 8)) & (PORT_STATIC_TILES * 32 - 1); }
        while ((at & 0x11) == 0x11);           // XBA and AND, as $03:A225 does
        staticFlip((u16)(TILE_USER_INDEX + gStaticBase + (at >> 5)), (u16)(7 - ((r >> 1) & 7)),
                   (u16)((at >> 1) & 7), (u16)((at & 1) | ((at & 0x10) >> 3)));
    }
    staticColors();
}

// The picture that loads takes the map and every tile back (loadBackgroundTilesHidden), and the
// screen going black takes the static with it.
static void staticStop(void) { gStaticOn = 0; }

static void portStatic(u16 on)
{
    if (!on || !bgLoaded) { gStaticOn = 0; return; }
    gStaticBase = staticCells();
    gStaticAttr = TILE_ATTR_FULL(PAL0, FALSE, FALSE, FALSE, TILE_USER_INDEX + gStaticBase);
    u8 page = gBankPage;
    bankSelect(back_bank[curBg]);
    staticSeed();
    staticMap();
    bankSelect(page);
    staticColors();
    gStaticOn = 1;
    gScreenBlack = FALSE;
    gFadeActive = FALSE;
}
#endif

#ifdef PORT_IRIS
// Picture effects $0C (close the picture) and $0D (open the next one) with the round iris. The circle
// is the same whatever the picture, so the ROM keeps only what it makes of the cells
// (scripts/iris_tables.py: each frame's rows, which cells are outside, inside and on the edge, and the
// edge cells' line masks), and each frame is made here from that and the picture on the screen
// (iris_a.s portIrisRows): plane B's map, where a cell wholly inside shows the picture's tile, one
// wholly outside the blank tile 0, and one the circle crosses a tile of its own in the pool (the snow's
// tiles) holding the picture's pixels inside it. A frame holds the whole state, so the frames an update
// falls behind on are skipped. The text waits for the closing; the opening runs beside it. Until
// 2026-12-09 the converter made every frame for each scene's picture and people: 3.46 MB for the 19
// scenes of the later plays, against the 44 KB of the table.
_Static_assert(PORT_IRIS_USER_INDEX == TILE_USER_INDEX && TILE_USER_INDEX == 16, "iris_a.s adds the first user tile, 16");
_Static_assert(PORT_IRIS_WINDOW_TILE == PORT_SNOW_WINDOW_TILE && PORT_IRIS_TAIL_TILE == PORT_SNOW_TAIL_TILE
               && PORT_IRIS_TAIL_TILES == PORT_SNOW_TAIL_TILES, "The iris's slots are not the snow's tiles");
_Static_assert(BACK_W == 32 && BACK_H == 28 && BG_MARGIN_X == 0 && BG_MARGIN_Y == 0,
               "iris_a.s makes plane B's 32x28 cells from the top left");

// What portIrisRows reads and where it writes, and its place in the frame between calls (iris_a.s reads
// the fields at these offsets).
typedef struct
{
    const u16 *map;                           // the picture's map words (its page)
    const u8 *tiles;                          // its tiles (its page)
    const u8 *burned;                         // a bit a cell: its pixels are read back from VRAM
    const u16 *slotTile;                      // the pool's VRAM tiles, in slot order
    u16 *out;                                 // the frame's map
    u32 *slots;                               // the edge tiles of the slots before split
    u16 own;                                  // the picture has a tile per cell (gBgOwnTiles)
    u16 pool;                                 // the slots (iris_a.s keeps their tiles on its stack)
    const u32 *masks;                         // port_iris_masks
    u32 *slotsAfter;                          // the edge tiles of the slots from split on
    u16 split;
    u16 end;                                  // make the rows before this one
    const u8 *ranges;                         // the place: the next row's ranges,
    const u8 *stream;                         // the next edge cell's masks,
    u16 edges;                                // the edge tiles made
    u16 row;                                  // and the next row
    u16 row0, rows;                           // the frame's rows the circle crosses
} IrisMake;
_Static_assert(__builtin_offsetof(IrisMake, out) == 16 && __builtin_offsetof(IrisMake, own) == 24
               && __builtin_offsetof(IrisMake, masks) == 28 && __builtin_offsetof(IrisMake, split) == 36
               && __builtin_offsetof(IrisMake, ranges) == 40 && __builtin_offsetof(IrisMake, edges) == 48
               && __builtin_offsetof(IrisMake, rows) == 54,
               "iris_a.s reads IrisMake at other offsets");
void portIrisRows(IrisMake *make);

#define IRIS_CELLS (BACK_W * BACK_H)
static u8 gIrisOn;
static u8 gIrisOpening;                       // the iris opens (else it closes)
static u32 gIrisStart;                        // vtimer of frame 0
static s16 gIrisShown;                        // the last frame sent, -1 before the first
static bool gIrisOpenNext;                    // $0D: the next load opens with the iris
static bool gIrisAfterFade;                   // opening: start PORT_IRIS_OPEN_DELAY after the fade's first step
// The frame under way. The widest circles' frames take the 68000 more than a frame (about 250 lines at
// most; 2026-12-09, BlastEM), and a frame made in one is sent with the next VBlank and shown the frame
// after. When the last frame was done late in its frame, the next is made for the frame after (the
// source's frame then) in two halves, one a frame, and sent with the second: it shows when the old
// per-scene tables showed it, and the rest of the main loop (the text) still runs every frame. Fewer
// steps, never late. The frame lives in RAM idle while the iris runs, as for the blades: its map and
// the last slots' tiles in the staff roll's tile buffer (after the people's cells), the other slots'
// tiles in the snow's frame buffer.
static IrisMake gIris;
static bool gIrisAhead;                       // make the next frame ahead, in halves
static bool gIrisHalf;                        // the first half of gIrisMaking is made
static s16 gIrisMaking;
static u16 gIrisHalfLine;                     // the line the first half was done on
#define IRIS_LATE_LINE 160                    // done past this line: the next frame may not be done in its own
#define IRIS_EARLY_LINES 120                  // two halves done in about this: the whole fits in a frame
// The cells with people burned in, a bit each (the staff roll's tile buffer).
static u8 *gIrisBurned;
static u16 gIrisPeople;                       // the people gIrisBurned was taken for
static bool gIrisPeopleValid;

// FALSE: the RAM is not idle (the staff roll), and the picture closes or opens at once.
static bool irisScene(bool opening)
{
    u16 bytes;
    u8 *scratch = CRD_scratch(&bytes);
    u16 split = PORT_IRIS_POOL < PORT_SNOW_FRAME_TILES ? PORT_IRIS_POOL : PORT_SNOW_FRAME_TILES;
    if (!scratch || CRD_isActive() || bytes < IRIS_CELLS / 8 + IRIS_CELLS * 2 + (PORT_IRIS_POOL - split) * 32)
        return FALSE;
    gIrisBurned = scratch;
    gIris.out = (u16 *)(scratch + IRIS_CELLS / 8);
    gIris.slotsAfter = (u32 *)(scratch + IRIS_CELLS / 8 + IRIS_CELLS * 2);
    gIris.slots = portSnowTiles;
    gIris.split = split;
    gIris.slotTile = port_iris_slot;
    gIris.pool = PORT_IRIS_POOL;
    gIris.masks = port_iris_masks[0];
    gIrisOpening = opening;
    gIrisShown = -1;
    gIrisAhead = gIrisHalf = FALSE;
    gIrisPeopleValid = FALSE;
    return TRUE;
}

// The cells read back from VRAM: those the people on the screen are burned in (their tile is the
// picture's own: gBgOwnTiles). Taken again when the people change, as they may while the iris opens.
static const u8 *irisBurned(void)
{
    if (!gBgOwnTiles) return NULL;
#if SIL_COUNT > 0
    u16 key = gActiveN;
    for (u16 i = 0; i < gActiveN; i++) key = (u16)(key * 31 + gActiveSil[i] + 1);
    if (gIrisPeopleValid && key == gIrisPeople) return gIrisBurned;
    gIrisPeople = key;
    gIrisPeopleValid = TRUE;
    memset(gIrisBurned, 0, IRIS_CELLS / 8);
    for (u16 i = 0; i < gActiveN; i++)
    {
        SilCursor sc;
        for (silStart(&sc, gActiveSil[i]); sc.cell != SIL_END; silSkip(&sc))
        {
            u16 cell = sc.cell;
            gIrisBurned[cell >> 3] |= (u8)(1 << (cell & 7));
        }
    }
#else
    memset(gIrisBurned, 0, IRIS_CELLS / 8);
#endif
    return gIrisBurned;
}

static void irisSend(void *data, u16 to, u16 words)
{
    if (!DMA_queueDmaFast(DMA_VRAM, data, to, words, 2)) DMA_doDma(DMA_VRAM, data, to, words, 2);
}

// The active line now (0 in the VBlank).
static u16 irisLine(void)
{
    u16 line = GET_VCOUNTER;
    return line < BACK_H * 8 ? line : 0;
}

static void irisBegin(u16 f)
{
    const u8 *frame = port_iris_lines + port_iris_at[gIrisOpening][f];
    gIris.row0 = frame[0];
    gIris.rows = frame[1];
    gIris.ranges = frame + 2;
    gIris.stream = frame + 2 + 4 * frame[1];
    gIris.edges = gIris.row = 0;
    gIrisMaking = (s16)f;
}

// The rows of the frame under way up to end, from the picture on the screen.
static void irisRows(u16 end)
{
    u8 page = gBankPage;
    bankSelect(back_bank[curBg]);
    burnSync();                               // the people's tiles are in VRAM
    gIris.map = back_map[curBg];
    gIris.tiles = back_tile_data[curBg];
    gIris.burned = irisBurned();
    gIris.own = gBgOwnTiles;
    gIris.end = end;
    VDP_setAutoInc(2);                        // VRAM reads; a fill before leaves a step of 1
    portIrisRows(&gIris);
    bankSelect(page);
}

// Queue the frame made for the next VBlank: the map, then each run of slots (from either buffer).
static void irisSendFrame(void)
{
    irisSend(gIris.out, VDP_BG_B, IRIS_CELLS);
    u16 slot = 0;
    for (u16 r = 0; r < 3 && slot < gIris.edges; r++)
    {
        u16 k = gIris.edges - slot < port_iris_runs[r][1] ? gIris.edges - slot : port_iris_runs[r][1];
        for (u16 done = 0; done < k; )
        {
            u16 s = slot + done, m = k - done;
            u32 *from = gIris.slotsAfter + (s - gIris.split) * 8;
            if (s < gIris.split)
            {
                from = gIris.slots + s * 8;
                if (gIris.split - s < m) m = gIris.split - s;
            }
            irisSend(from, (port_iris_runs[r][0] + done) * 32, m * 16);
            done += m;
        }
        slot += k;
    }
    gIrisShown = gIrisMaking;
}

static void irisTick(void)
{
    if (!gIrisOn) return;
    if (gIrisAfterFade)                       // the fade is set up after the load that armed the iris
    {
        gIrisStart = (gSourceFade && (s32)(gSourceFadeReadyAt - vtimer) > 0 ? gSourceFadeReadyAt : vtimer)
                     + PORT_IRIS_OPEN_DELAY;
        gIrisAfterFade = FALSE;
    }
    if (gIrisHalf)                            // the second half of a frame made ahead
    {
        irisRows(BACK_H);
        irisSendFrame();
        gIrisHalf = FALSE;
        gIrisAhead = gIrisHalfLine + irisLine() >= IRIS_EARLY_LINES;
    }
    else
    {
        s32 f = (s32)(vtimer - gIrisStart);
        if (f < 0) return;
        f += gIrisAhead;
        if (f > PORT_IRIS_FRAMES - 1) f = PORT_IRIS_FRAMES - 1;
        if (f > gIrisShown)
        {
            irisBegin((u16)f);
            if (gIrisAhead)
            {
                irisRows(BACK_H / 2);
                gIrisHalf = TRUE;
                gIrisHalfLine = irisLine();
            }
            else
            {
                u32 t = vtimer;
                irisRows(BACK_H);
                irisSendFrame();
                u16 line = GET_VCOUNTER;
                gIrisAhead = vtimer != t || (line < BACK_H * 8 && line >= IRIS_LATE_LINE);
            }
        }
    }
    if (gIrisShown == PORT_IRIS_FRAMES - 1) gIrisOn = FALSE;
}

static void irisStop(void) { gIrisOn = gIrisHalf = FALSE; gIrisAfterFade = FALSE; }

// $0C: close the picture on the screen; the text waits until it is closed.
static void irisClose(void)
{
    plainTiles(curBg);
    u32 start = vtimer + PORT_IRIS_CLOSE_DELAY;
    if (gSourceNextInputDelay != 0xFFFF)
    {
        u32 at = NVL_inputAt() + gSourceNextInputDelay;
        if ((s32)(at - start) > 0) start = at;
        gSourceNextInputDelay = 0xFFFF;
    }
    if (!bgLoaded || gScreenBlack) return;
    if (gSnowActive)                          // its tiles are the snow's: closed at once
    {
        VDP_fillTileMapRect(BG_B, 0, BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H);
        return;
    }
#ifdef PORT_BLADES
    bladesStop();
#endif
    if (!irisScene(FALSE))                    // no RAM for it: closed at once
    {
        VDP_fillTileMapRect(BG_B, 0, BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H);
        return;
    }
    gIrisStart = start;
    gIrisOn = TRUE;
    while (gIrisOn) { updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
    doVBlankFrame();                          // the last frame goes out
}

#ifdef PORT_CAMERA_FLASH_STEPS
// $11, the camera's flash ($03:B82E; converter/md/iris.py flash()): after its wait, each step shows the picture
// inside the circle of the step's radius, the backdrop outside it (the iris's frames of its opening table), and
// every colour blended towards white by the step's t (port_camera_flash_steps: the MD level each of the 8 becomes, the
// voltage blended as the source blends its 5-bit components). Colour 0 is the backdrop, so the outside goes from
// black to white to a gray that darkens as the circle opens, as on the source; the people are burned into the
// picture and whiten with it (the source subtracts them from the gray, a blue-purple meanwhile). At the end the
// whole picture and the scene's palette come back. The text waits for it, as on the source. Until 2026-12-15
// the MD only flashed white and faded back in 16 frames, with no shutter.
static void flashFrames(u16 frames)
{
    for (u16 i = 0; i < frames; i++) { updateSfxAdvanceBlock(); snowTick(FALSE); doVBlankFrame(); }
}

// Wait until `frames` VBlanks have passed since `since` (vtimer), the time the step's frame went out.
static void flashUntil(u32 since, u16 frames)
{
    while ((u32)(vtimer - since) < frames) flashFrames(1);
}

// The step's colours: each of the 64 blended by the step's levels (a nibble each, by the original level).
static void flashColors(const u16 *original, u16 *palette, u32 levels)
{
    for (u16 i = 0; i < 64; i++)
    {
        u16 color = 0;
        for (u16 shift = 1; shift <= 9; shift += 4)
            color |= (u16)((levels >> (4 * ((original[i] >> shift) & 7))) & 7) << shift;
        palette[i] = color;
    }
}

static void portFlash(void)
{
    u16 *original = gPalKept, *palette = gPalWork;
    if (gFadeActive) bgFadeRun();
    readBackgroundPalette(original);
    port_flash_active = 1; port_flash_count++;
    u32 start = vtimer;
    // The circle needs the picture's tiles by number and the iris's RAM; else only the colours change.
    bool circle = bgLoaded && !gScreenBlack && !gSnowActive;
    if (circle) { plainTiles(curBg); circle = irisScene(TRUE); }
    // A wide circle's frame takes the 68000 more than a frame to make (irisRows), so each step's frame is made
    // while the step before shows, and each step lasts its frames from the VBlank that sent it: the source's
    // timing, not the time a frame takes (until 2026-12-15 the wide steps took a frame more each).
    if (circle) { irisBegin(port_camera_flash_steps[0].frame); irisRows(BACK_H); }
    flashUntil(start, PORT_CAMERA_FLASH_DELAY - 1);
    for (u16 s = 0; s <= PORT_CAMERA_FLASH_STEPS; s++)
    {
        bool last = s == PORT_CAMERA_FLASH_STEPS;               // the whole picture and the scene's colours
        if (last) memcpy(palette, original, 64 * 2);
        else flashColors(original, palette, port_camera_flash_steps[s].levels);
        PAL_setColors(0, palette, 64, DMA_QUEUE);
        if (circle) irisSendFrame();
        flashFrames(1);                                         // the step shows from this VBlank
        u32 shown = vtimer;
        if (last) break;
        if (circle)
        {
            irisBegin(s + 1 < PORT_CAMERA_FLASH_STEPS ? port_camera_flash_steps[s + 1].frame : PORT_IRIS_FRAMES - 1);
            irisRows(BACK_H);
        }
        flashUntil(shown, port_camera_flash_steps[s].frames - 1);
    }
    port_flash_active = 0;
}
#endif

// Called by the loader: a picture that $0D opens is hidden behind the blank tile until then.
static void irisArm(u16 picture)
{
    if (!gIrisOpenNext) return;
    plainTiles(picture);
    gIrisOpenNext = FALSE;
    if (gSnowActive) return;                  // its tiles are the snow's: shown at once
    if (!irisScene(TRUE)) return;             // no RAM for it: shown at once
    VDP_fillTileMapRect(BG_B, 0, BG_MARGIN_X, BG_MARGIN_Y, BACK_W, BACK_H);
    gIrisAfterFade = TRUE;
    gIrisOn = TRUE;
}
#endif

// The frames a script wait has waited since at (vtimer before the frame's work, turning: the blades
// were turning then). A frame of the blades can take two, and the second counts too: the source
// turns its blades for free. Else 1, as the waits counted before the blades.
#ifdef PORT_BLADES
#define BLADES_TURNING() (gBladeMode != BLADE_NONE)
#else
#define BLADES_TURNING() FALSE
#endif
static u16 waitedFrames(u32 at, bool turning)
{
    u32 n = vtimer - at;
    return (turning || BLADES_TURNING()) && n > 1 && n < 8 ? (u16)n : 1;
}

#ifdef PORT_WAVES
// Picture effect $2A ($03:913D): each line of the picture is shifted sideways by a sine wave whose
// amplitude grows from 2 to 23 pixels (one more every 16 frames) and which moves up a third of a
// line per frame, until $103A 0. The source scrolls BG1 and BG2 (the people) per line by HDMA and
// blacks the uncovered strip with a window; the MD scrolls plane B per line (the people are burned
// into it), and the strip shows the other edge of the picture. The text (plane A) stays.
// The RAM is short: the tables use the stretch's line table (the stretch, the blinds and the blades
// stop the wave or wait for it).
static u16 gWaveFrame, gWaveAmp;
#define gWaveLines (portStretchOffsets[0])  // plane B's scroll per line, sent in the next VBlank
#define gWaveTab ((s8 *)portStretchOffsets[1])
static void waveScrollMode(bool lines)
{
    memset(gWaveLines, 0, sizeof(portStretchOffsets[0]));   // also what a transfer still queued sends
    if (lines)
    {
        VDP_setHorizontalScrollLine(BG_A, 0, gWaveLines, 224, CPU);
        VDP_setHorizontalScrollLine(BG_B, 0, gWaveLines, 224, CPU);
        VDP_setScrollingMode(HSCROLL_LINE, VSCROLL_PLANE);
        return;
    }
#ifdef TFB_SPRITE
    VDP_setScrollingMode(HSCROLL_TILE, VSCROLL_PLANE);
    VDP_setHorizontalScrollTile(BG_A, 0, gZeroHScroll, SNOW_HS_ROWS, CPU);
    VDP_setHorizontalScrollTile(BG_B, 0, gZeroHScroll, SNOW_HS_ROWS, CPU);
#else
    VDP_setScrollingMode(HSCROLL_PLANE, VSCROLL_PLANE);
    VDP_setHorizontalScroll(BG_A, 0);
    VDP_setHorizontalScroll(BG_B, 0);
#endif
}
static void waveStart(void)
{
    if (gWaveOn) return;
#ifdef PORT_BLADES
    bladesStop();                             // they stage their tiles in the same table
#endif
    waveScrollMode(TRUE);
    gWaveOn = TRUE; gWaveFrame = 0; gWaveAmp = 0;
}
static void waveStop(void)
{
    if (!gWaveOn) return;
    gWaveOn = FALSE;
    waveScrollMode(FALSE);
}
static void waveTick(void)
{
    if (!gWaveOn) return;
    u16 amp = 2 + (gWaveFrame >> 4);
    if (amp > 23) amp = 23;
    if (amp != gWaveAmp)
    {
        gWaveAmp = amp;
        for (u16 i = 0; i < 128; i++) gWaveTab[i] = (s8)(((s32)port_wave_sine[i] * amp) >> 16);   // floor
    }
    u16 at = gWaveFrame;
    for (u16 y = 0; y < 224; y++, at += 3) gWaveLines[y] = -gWaveTab[at & 127];   // MD: + moves right
    VDP_setHorizontalScrollLine(BG_B, 0, gWaveLines, 224, DMA_QUEUE);
    gWaveFrame++;
}
#endif

#ifdef PORT_NOISES
// Picture effect $1D ($03:98DA, scripts/noise_tables.py): eight walkers draw trails of a turning
// colour into a 128x128 bitmap that a tilemap mirrors four ways; a 14-colour ramp turns through
// the palette every 8 frames. The bitmap stays in VRAM (the picture's tiles) and each pixel is
// written there; the people are black: whole cells show tile 0, edge cells a private copy of
// their bitmap tile without the people's pixels. Palette line 1 holds the colours, in gRedPal so
// that the fades darken them (FADE_PAL), as for the red screen of $0E.
_Static_assert(256 + PORT_NOISE_EDGES <= BACK_MAXTILES, "The red noise's tiles exceed the picture's");
static u16 gNoiseScene;                       // the scene's offset in the table (words)
static u32 gNoiseF0;                          // vtimer when the brightness starts to rise
static u8 gNoiseColor, gNoiseWX[8], gNoiseWY[8], gNoiseWD[8];
static u8 gNoiseLevel, gNoisePhase;           // brightness (0-15) and ramp phase last sent
static const s8 noiseDX[8] = {1, 1, 0, -1, -1, -1, 0, 1}, noiseDY[8] = {0, 1, 1, 1, 0, -1, -1, -1};
#define NOISE_TILE(t) (TILE_USER_INDEX + (t))
#define NOISE_PRIVATE(slot) (TILE_USER_INDEX + 256 + (slot))

static void noisePixel(u16 tile, u16 x, u16 y, u16 color)
{
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT;
    vu16 *data = (vu16 *)VDP_DATA_PORT;
    u32 at = (u32)tile * 32 + y * 4 + ((x >> 1) & 2);
    u16 shift = (3 - (x & 3)) * 4;
    *ctrl = VDP_READ_VRAM_ADDR(at);
    u16 word = *data;
    *ctrl = VDP_WRITE_VRAM_ADDR(at);
    *data = (word & ~(0xF << shift)) | (color << shift);
}

// One pixel of the bitmap, and of the private copies of its tile where no person covers it (the
// table's page is selected).
static void noisePlot(u16 x, u16 y, u16 color)
{
    x &= 127; y &= 127;
    u16 tile = (y >> 3) * 16 + (x >> 3), px = x & 7, py = y & 7;
    noisePixel(NOISE_TILE(tile), px, py, color);
    const u16 *t = (const u16 *)BANK_NOISE_DATA + gNoiseScene;
    u16 full = t[0];
    const u16 *edges = t + 2 + full;
    const u16 *index = edges + 5 * t[1 + full];
    for (u16 i = index[tile], end = index[tile + 1]; i < end; i++)
    {
        u16 slot = t[i];
        const u8 *mask = (const u8 *)(edges + 5 * slot + 1);
        if (!(mask[py] & (0x80 >> px))) noisePixel(NOISE_PRIVATE(slot), px, py, color);
    }
}

static void noiseStep(void)
{
    for (u16 w = 0; w < 8; w++)
    {
        u16 d = gNoiseWD[w] & 7;
        gNoiseWX[w] += noiseDX[d]; gNoiseWY[w] += noiseDY[d];
        u16 r = random();
        if (!(r & 0x8000)) gNoiseWD[w] += (r & 0x4000) ? 1 : -1;
        noisePlot(gNoiseWX[w], gNoiseWY[w], gNoiseColor);
        noisePlot(gNoiseWY[w], gNoiseWX[w], gNoiseColor);
    }
    if (++gNoiseColor > 15) gNoiseColor = 2;
}

// The colours at the brightness and phase into palette line 1 (and gRedPal, at full brightness,
// for the fades).
static void noiseColors(u16 level, u16 phase)
{
    static u16 shown[16];                     // sent in the next VBlank
    for (u16 k = 1; k < 16; k++)
    {
        u16 at = k == 1 ? 0 : 1 + (phase + k - 2) % PORT_NOISE_RAMP;
        gRedPal[1][k] = port_noise_colors[15][at];
        shown[k] = port_noise_colors[level][at];
    }
    PAL_setColors(17, &shown[1], 15, DMA_QUEUE);
}

static void noiseTick(void)
{
    if (!gNoiseOn) return;
    u8 page = gBankPage;
    bankSelect(BANK_NOISE);
    noiseStep();
    bankSelect(page);
    s32 f = (s32)(vtimer - gNoiseF0);
    u16 level = f <= 0 ? 0 : f >= 43 ? 15 : 1 + (f - 1) / 3;
    u16 phase = f < 5 ? 0 : (1 + (f - 5) / 8) % PORT_NOISE_RAMP;
    if ((level != gNoiseLevel || phase != gNoisePhase) && !gFadeActive && !gScreenBlack)
        { noiseColors(level, phase); gNoiseLevel = level; gNoisePhase = phase; }
}

// $1D: the scene's texture, its people, then the fade-in from PORT_NOISE_DELAY frames after the
// input (at once when resuming); the text waits for the fade-in.
static void noiseStart(u16 scene, bool resume)
{
    burnSync();
    if (gFadeActive) bgFadeRun();
    shadowAbort();
    memset(gRedPal, 0, sizeof(gRedPal));
    PAL_setColors(1, &gRedPal[0][1], 12, DMA_QUEUE);
    PAL_setColors(16, gRedPal[1], 48, DMA_QUEUE);
    doVBlankFrame();
    gRedScreen = TRUE;                        // the fades take the colours from gRedPal
    bgLoaded = FALSE;
    VDP_fillTileMapRect(BG_B, 0, 0, 0, 32, 32);
    VDP_fillTileData(0x11, NOISE_TILE(0), 256, TRUE);        // the ground, colour 1
    u8 page = gBankPage;
    bankSelect(BANK_NOISE);
    const u16 *table = (const u16 *)BANK_NOISE_DATA;
    gNoiseScene = table[scene];
    const u16 *base = table + 1 + table[0], *t = table + gNoiseScene;
    u16 full = t[0], edgeN = t[1 + full];
    const u16 *edges = t + 2 + full;
    vu32 *ctrl = (vu32 *)VDP_CTRL_PORT, *data = (vu32 *)VDP_DATA_PORT;
    VDP_setAutoInc(2);                        // a transfer before may have left another step
    for (u16 slot = 0; slot < edgeN; slot++)
    {
        const u8 *mask = (const u8 *)(edges + 5 * slot + 1);
        *ctrl = VDP_WRITE_VRAM_ADDR((u32)NOISE_PRIVATE(slot) * 32);
        for (u16 r = 0; r < 8; r++)
        {
            u32 keep = 0;
            for (u16 p = 0; p < 8; p++) if (!(mask[r] & (0x80 >> p))) keep |= 0xFUL << (28 - 4 * p);
            *data = 0x11111111UL & keep;
        }
    }
    static u16 row[BACK_W];
    for (u16 y = 0; y < BACK_H; y++)
    {
        for (u16 x = 0; x < BACK_W; x++) row[x] = base[y * BACK_W + x] + TILE_USER_INDEX;
        for (u16 i = 0; i < full; i++)
            if (t[1 + i] >> 5 == y) row[t[1 + i] & 31] = 0;
        for (u16 slot = 0; slot < edgeN; slot++)
        {
            u16 cell = edges[5 * slot];
            if (cell >> 5 == y) row[cell & 31] = (row[cell & 31] & 0xF800) | NOISE_PRIVATE(slot);
        }
        VDP_setTileMapDataRectEx(BG_B, row, 0, BG_MARGIN_X, BG_MARGIN_Y + y, BACK_W, 1, BACK_W, CPU);
    }
    for (u16 w = 0; w < 8; w++) { gNoiseWX[w] = gNoiseWY[w] = 7; gNoiseWD[w] = 1; }
    gNoiseColor = 2;
    // The source runs 512 steps before anything shows: here 32 a frame while the screen is black.
    u32 f0 = resume ? vtimer + 16 : NVL_inputAt() + PORT_NOISE_DELAY;
    for (u16 steps = 0; steps < 512 || (s32)(f0 - vtimer) > 0; )
    {
        for (u16 n = 0; n < 32 && steps < 512; n++, steps++) noiseStep();
        bankSelect(page);
        updateSfxAdvanceBlock(); doVBlankFrame();
        bankSelect(BANK_NOISE);
    }
    bankSelect(page);
    gNoiseF0 = resume ? vtimer - 43 : vtimer;
    gNoiseLevel = gNoisePhase = 0xFF;
    gScreenBlack = FALSE;
    gNoiseOn = TRUE;
    while ((s32)(vtimer - gNoiseF0) < 44) { updateSfxAdvanceBlock(); doVBlankFrame(); }
}

static void noiseStop(void)
{
    if (!gNoiseOn) return;
    gNoiseOn = FALSE;
    VDP_fillTileMapRect(BG_B, 0, 0, 0, 32, 32);     // tile 0 shows the black backdrop
    memset(gRedPal, 0, sizeof(gRedPal));
    PAL_setColors(16, gRedPal[1], 16, DMA_QUEUE);
    gScreenBlack = TRUE;
}
#endif

#if defined(PORT_COLLAPSES) && defined(PORT_SOURCE_GLYPHS)
// Picture effect $4E (scripts/collapse.py): the person sinks out at the bottom. PORT_COLLAPSE n puts
// person n as black sprites over the burned person (whose picture the people's sync then restores
// under them); PORT_COLLAPSE 0 slides them down by port_collapse_drop and takes them away. Their
// tiles go to the snow's tiles (no snow then) and the text's 9th line (hidden on such a page),
// which is cleared again afterwards.
static u8 gCollapseFirst, gCollapseEnd;          // the shown person's sprites (the RAM is short)
static void collapseShow(u16 n)
{
    static const u16 base[3] = {PORT_SNOW_WINDOW_TILE, PORT_SNOW_TAIL_TILE, TFB_EXT_TILE_BASE};
    u16 free[3] = {PORT_SNOW_WINDOW_TILES, PORT_SNOW_TAIL_TILES, TFB_EXT_TILES};
    u16 gCollapseTile[64];
    TFB_lendRows(TFB_MAIN_HT, TFB_MAIN_HT + TFB_EXT_HT - 1, TRUE);   // the 9th line's tiles are lent
    doVBlankFrame();
    gCollapseFirst = port_collapse_first[n - 1]; gCollapseEnd = port_collapse_first[n];
    u16 filledAt[17] = {0};                           // the filled block of each size, shared
    for (u16 i = gCollapseFirst; i < gCollapseEnd; i++)
    {
        const PortCollapseSprite *sp = &port_collapse_sprites[i];
        u16 size = sp->w * sp->h, k = 0;
        if (sp->tile < 0 && filledAt[size]) { gCollapseTile[i - gCollapseFirst] = filledAt[size]; continue; }
        while (k < 3 && free[k] < size) k++;
        if (k == 3) { gCollapseEnd = i; break; }      // collapse.place checks the fit at build time
        u16 tile = base[k] + (u16)((k == 0 ? PORT_SNOW_WINDOW_TILES : k == 1 ? PORT_SNOW_TAIL_TILES : TFB_EXT_TILES) - free[k]);
        free[k] -= size;
        gCollapseTile[i - gCollapseFirst] = tile;
        if (sp->tile < 0) { VDP_fillTileData(PORT_COLLAPSE_COLOR * 0x11, tile, size, TRUE); filledAt[size] = tile; }
        else VDP_loadTileData((const u32 *)&port_collapse_tiles[(u32)sp->tile * 8], tile, size, DMA);
    }
    for (u16 i = gCollapseFirst; i < gCollapseEnd; i++)
    {
        const PortCollapseSprite *sp = &port_collapse_sprites[i];
        u16 s = i - gCollapseFirst;
        VDP_setSpriteFull(s, sp->x, sp->y, SPRITE_SIZE(sp->w, sp->h),
                          TILE_ATTR_FULL(PAL_TEXT, FALSE, FALSE, FALSE, gCollapseTile[s]),
                          i + 1 < gCollapseEnd ? s + 1 : 0);
    }
    VDP_updateSprites(gCollapseEnd - gCollapseFirst, DMA_QUEUE);
    doVBlankFrame();                                  // the sprites cover the person before it goes
}
static void collapseRun(void)
{
    for (u16 n = 1; n <= PORT_COLLAPSE_FRAMES; n++)
    {
        for (u16 i = gCollapseFirst; i < gCollapseEnd; i++)
        {
            const PortCollapseSprite *sp = &port_collapse_sprites[i];
            u16 s = i - gCollapseFirst;
            s16 y = n >= PORT_COLLAPSE_HIDDEN ? 240 : sp->y + port_collapse_drop[n - 1];
            if (y > 240) y = 240;
            VDP_setSpritePosition(s, sp->x, y);
        }
        VDP_updateSprites(gCollapseEnd - gCollapseFirst, DMA_QUEUE);
        updateSfxAdvanceBlock(); doVBlankFrame();
    }
    VDP_setSpriteFull(0, 0, 240, SPRITE_SIZE(1, 1), 0, 0);
    VDP_updateSprites(1, DMA_QUEUE);
    doVBlankFrame();
    VDP_fillTileData(0, TFB_EXT_TILE_BASE, TFB_EXT_TILES, TRUE);   // the text's 9th line is blank again
    TFB_lendRows(TFB_MAIN_HT, TFB_MAIN_HT + TFB_EXT_HT - 1, FALSE);
    gCollapseFirst = gCollapseEnd = 0;
}
#endif

#if defined(PORT_END_GLYPHS) && defined(PORT_SOURCE_GLYPHS)
// Picture effect $4B (scripts/end_glyph_tables.py): 「終」 lets more of itself through every 2 frames,
// the same pixel of every tile at a time, as the source's 8x8 pattern grows ($03:84FA). The glyph is
// one 32x32 sprite of the sixteen tiles the snow gave up, in the slot after the snow's sprites,
// which the snow's list links on while the glyph is up (gEndGlyph). The snow goes on falling under
// it, as the source's does: at ending 11, whose last scene snows, the glyph used to take the snow's
// first sprite and its tiles and came out as snow itself (2026-12-02).
// The slot the glyph takes: after the snow's sprites while it falls (the snow rewrites its own
// every frame), else the first one.
static u16 endGlyphSlot(void)
{
#ifdef TFB_SPRITE
    return 0;
#else
    return gSnowActive ? (u16)END_GLYPH_SPRITE : 0;
#endif
}

static void endGlyphHide(void)
{
    if (!gEndGlyph) return;
    u16 slot = endGlyphSlot();
    gEndGlyph = FALSE;
    gSnowPlaneValid = FALSE;                 // the snow's list ends at its own sprites again
    VDP_setSpriteFull(slot, 0, 240, SPRITE_SIZE(1, 1), 0, 0);
    VDP_updateSprites(slot + 1, DMA_QUEUE);
}
static void endGlyphRun(void)
{
#ifdef BACK_PACKED_TILES
    u32 (*tiles)[8] = gBurnRun;                       // the people's burn buffer, idle here
#else
    u32 tiles[16][8];
#endif
    u8 mask[8] = {0};
    VDP_fillTileData(0, END_GLYPH_TILE, 16, TRUE);
    u16 slot = endGlyphSlot();
    gEndGlyph = TRUE;                        // the snow links the slot on from here
    gSnowPlaneValid = FALSE;                 // and lays its list out again to do it
    VDP_setSpriteFull(slot, PORT_END_GLYPH_X, PORT_END_GLYPH_Y, SPRITE_SIZE(4, 4),
                      TILE_ATTR_FULL(PAL_TEXT, TRUE, FALSE, FALSE, END_GLYPH_TILE), 0);
    VDP_updateSprites(slot + 1, DMA_QUEUE);
    for (u16 n = 0; n < 64; n++)
    {
        u8 at = port_end_glyph_order[n];
        mask[at >> 3] |= (u8)(0x80 >> (at & 7));
        for (u16 f = 0; f < PORT_END_GLYPH_STEP; f++) { updateSfxAdvanceBlock(); doVBlankFrame(); }
        u32 rows[8];
        for (u16 r = 0; r < 8; r++)
        {
            u32 m = 0;
            for (u16 p = 0; p < 8; p++) if (mask[r] & (0x80 >> p)) m |= 0xFUL << (28 - 4 * p);
            rows[r] = m;
        }
        for (u16 i = 0; i < 16; i++)
            for (u16 r = 0; r < 8; r++) tiles[i][r] = port_end_glyph_tiles[i * 8 + r] & rows[r];
        VDP_loadTileData(tiles[0], END_GLYPH_TILE, 16, DMA_QUEUE);
    }
    for (u16 f = 0; f < PORT_END_GLYPH_END; f++) { updateSfxAdvanceBlock(); doVBlankFrame(); }
}
#endif

#ifdef PORT_TEXT_DISSOLVE_STEPS
// Picture effects $50 ($03:85FD) and $51 ($03:8602): the text goes away two pixels of every 8x8 tile
// at a time, 32 steps six frames apart, in the order scripts/end_glyph_tables.py takes from the
// 「終」 glyph's own sequence with the row one less (measured on the source at ending 12: 64
// positions, 32 steps, 6 frames each). TFB_service sends the tiles at its own budget, which is what
// fills those six frames.
// The two commands are the same routine over a different length of the source's text buffer: $50
// masks the 704 tiles the text sits in, $51 all 896 of the plane, which takes the 「終」 glyph of
// rows 22-25 with it (ending 10). The glyph here is a sprite, so the same pattern is taken out of
// its tiles step by step, which leaves it empty - and so invisible - at the last step.
static void textDissolveRun(u16 withGlyph)
{
#if defined(PORT_END_GLYPHS) && defined(PORT_SOURCE_GLYPHS)
#ifdef BACK_PACKED_TILES
    u32 (*tiles)[8] = gBurnRun;                       // the people's burn buffer, idle here
#else
    u32 tiles[16][8];
#endif
    u8 gone[8] = {0};
#else
    (void)withGlyph;
#endif
    for (u16 step = 0; step < PORT_TEXT_DISSOLVE_STEPS; step++)
    {
        TFB_dissolveStep(port_text_dissolve_order[2 * step], port_text_dissolve_order[2 * step + 1]);
#if defined(PORT_END_GLYPHS) && defined(PORT_SOURCE_GLYPHS)
        if (withGlyph && gEndGlyph)
        {
            u32 rows[8];
            for (u16 k = 0; k < 2; k++)
            {
                u8 at = port_text_dissolve_order[2 * step + k];
                gone[at >> 3] |= (u8)(0x80 >> (at & 7));
            }
            for (u16 r = 0; r < 8; r++)
            {
                u32 m = 0;
                for (u16 p = 0; p < 8; p++) if (!(gone[r] & (0x80 >> p))) m |= 0xFUL << (28 - 4 * p);
                rows[r] = m;
            }
            for (u16 i = 0; i < 16; i++)
                for (u16 r = 0; r < 8; r++) tiles[i][r] = port_end_glyph_tiles[i * 8 + r] & rows[r];
            VDP_loadTileData(tiles[0], END_GLYPH_TILE, 16, DMA_QUEUE);
        }
#endif
        for (u16 f = 0; f < PORT_TEXT_DISSOLVE_STEP || TFB_isClearing(); f++)
        {
            updateSfxAdvanceBlock();
            doVBlankFrame();
        }
    }
}
#endif

// 背景/BGM 系の命令を 1 つ実行する。インタプリタ本体と、本文「表示しきり」時の ONTYPED 発火の
// 両方から呼ぶ（TEXT/WAIT/LABEL/RESTART/ONTYPED は pc/表示状態に関わるので本体側で処理）。
// arg 最上位ビット(0x8000)＝非同期（フェードを開始だけして戻る。tick は呼び側のループが進める）。
#ifdef NVL_OP_PORT_SIL_COLOR
static void portSetSilColor(u16 color)
{
    if (color == gSilColor) return;
    gSilColor = color;
    if (gScreenBlack || gFadeActive || !bgLoaded || back_nsil[curBg] != INK_COUNT) return;  // a fade takes it up
    if (color != SIL_COLOR_DEFAULT && inksMadeFor(curBg, color)) return;   // the picture's own inks
#ifdef NVL_OP_PORT_RED
    if (gRedScreen) return;
#endif
    static u16 inks[BG_PAL_COUNT][INK_COUNT];
    const u16 (*palette)[16] = bgPalette(curBg);
    for (u16 p = 0; p < BG_PAL_COUNT; p++)
    {
        u16 at = (p ? 16 : 13) - INK_COUNT;
        if (!p && !(palette[0][at] | palette[0][at + 1] | palette[0][at + 2])) continue;
        for (u16 k = 0; k < INK_COUNT; k++)
            inks[p][k] = gPortLuma ? portLuma(palette[p][at + k]) : palette[p][at + k];
        PAL_setColors(p * 16 + at, inks[p], INK_COUNT, DMA_QUEUE);
    }
}
#endif

static void execAsyncOp(u16 op, u16 arg)
{
    switch (op)
    {
        case NVL_OP_BG:
#if SIL_COUNT > 0
            silBlindFinish();
#endif
#if defined(PORT_END_GLYPHS) && defined(PORT_SOURCE_GLYPHS)
            endGlyphHide();
#endif
            // 直前に FADEOUT（非同期含む）が進行中なら、暗転しきってから背景を切り替える。
            // 例: 本文:FADEOUT SLOW の直後に BG が来る場面（DINING 前）で、フェード途中の
            // preburn/FADEIN により切り替えが見えてしまうのを防ぐ。
            if (gFadeActive) bgFadeRun();
            gFadeLoadWaiting = 0xFFFF;         // 次の命令が来たら、待たせていた転送は捨てる
            gSourceBgIssuedAt = vtimer;
#if BACK_LENSES
            gLensNext = 0;
#endif
#ifdef PORT_BLADES
            gBladeOpenNext = 0;
            bladesStop();
#endif
#ifdef PORT_MORPHS
            gMorphNext = 0;
#endif
#ifdef NVL_PORT_SAVE
            gPortLuma = FALSE;
            bgLoaded = FALSE;  // Source BG command redraws even when the ID is unchanged.
#endif
            pendingBg = arg; break;
        case NVL_OP_FADEIN:
            if (gBgPreloaded && pendingBg == curBg)
            {
                // BG 後の SILHOUETTE で隠して読み込み＋焼き込み済み。パレットだけ溶明する
                gFadeBg = curBg; gFadeStep = 0; gFadeFrames = fadeFrames(arg & 0x7FFF);
                gFadeDir = 1; gFadeActive = TRUE;
            }
            else
            {
                bgFadeArmIn(pendingBg, fadeFrames(arg & 0x7FFF), bgLoadIsShort(pendingBg));
                curBg = pendingBg; bgLoaded = TRUE; gActiveN = 0;   // 背景再表示で焼き込みは消える
            }
            gBgPreloaded = FALSE;
            configureSourceFade(arg);
            if (!(arg & 0x8000)) bgFadeRun();
            break;
        case NVL_OP_CUT:
            if (gBgPreloaded && pendingBg == curBg)
                { setBackgroundPaletteInstant(curBg); gFadeActive = FALSE; }   // 焼き込み済みを即表示
            else if (!(bgLoaded && pendingBg == curBg))
                { setBackgroundInstant(pendingBg); curBg = pendingBg; bgLoaded = TRUE; gActiveN = 0; }
            gBgPreloaded = FALSE;
            gScreenBlack = FALSE;
            break;
        case NVL_OP_FADEOUT:
            if (gFadeActive) bgFadeRun();
#ifdef NVL_PORT_SAVE
            // A fade the MD runs at once (not timed by the source fade rules) still starts no
            // earlier after the input than on the source.
            if (!(arg & 0x4000) && gSourceNextInputDelay != 0xFFFF)
            {
                while ((s32)(NVL_inputAt() + gSourceNextInputDelay - 1 - vtimer) > 0)
                    { updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
                gSourceNextInputDelay = 0xFFFF;
            }
#endif
            bgFadeStartOut(curBg, fadeFrames(arg & 0x7FFF));
            gFadeBrightness = (arg & 0x6000) == 0x2000;
            gBrightKey = 0xFFFF;
            configureSourceFade(arg);
            if (!(arg & 0x8000)) bgFadeRun();
            break;
#ifdef NVL_PORT_SAVE
        case NVL_OP_PORT_CURY: NVL_setNextTextY(arg); break;
        case NVL_OP_PORT_FLASH: portFlash(); break;
        case NVL_OP_PORT_WHITEOUT:
#ifdef PORT_WHITEOUT_SLOW_OUT
            // $15: the slow whiteout runs beside the story, so the pages over it are read on the
            // white. $16 holds the page in the command, as the source's does.
            if (arg) { whiteoutSlowStart(); break; }
#endif
#ifdef PORT_WHITEOUT_FAST_OUT
            portWhiteout();
#endif
            break;
        case NVL_OP_PORT_RED_WIPE: portRedWipe(); break;
        case NVL_OP_PORT_STRETCH: portStretch(); break;
#ifdef NVL_OP_PORT_SHUTTER
        case NVL_OP_PORT_SHUTTER: portLineEffect(portShutterTable, 1, -128, 1); break;
#endif
#ifdef NVL_OP_PORT_SQUEEZE
        case NVL_OP_PORT_SQUEEZE: portLineEffect(portSqueezeTable, 2, 113, 2); break;
#endif
#if defined(NVL_OP_PORT_TV_OFF) && defined(PORT_TV_STEPS)
        case NVL_OP_PORT_TV_OFF: portTvOff(); break;
#endif
#ifdef PORT_STATIC_TILES
        case NVL_OP_PORT_STATIC:
            // Picture effect $0F: the television's static comes up where the picture was, and runs
            // until $103A 0 cancels it (PORT_STATIC 0). The casing stays on the screen with it.
            portStatic(arg);
            break;
#endif
#ifdef NVL_OP_PORT_BLINK
        case NVL_OP_PORT_BLINK:
#if PORT_OVERLAYS
            // The frames in bits 8 and up make it the one-shot stutter ($35), which starts with the
            // picture - the handler turns BG2 off before its loop - and counts its own passes.
            if (arg >> 8)
            {
                gBlinkActive = TRUE;
                gBlinkFrames = arg >> 8;
                gBlinkMask = arg & 0xFF;
                gBlinkStep = 0;
                overlayShow(0);
            }
            else if (arg) { gBlinkActive = TRUE; gBlinkFrames = 0; overlayShow(1); }
            else blinkStop(TRUE);
#endif
            break;
#endif
#ifdef NVL_OP_PORT_OVERLAY
        case NVL_OP_PORT_OVERLAY:
#if PORT_OVERLAYS
            // Engine services $11/$12 (bit1 clear) show and hide BG2 now; $2C/$2D (bit1 set) only
            // say whether the pictures that load from now on come up with it, and leave what is on
            // screen alone. Bit3 is $1037 itself: it arms the picture to come, and that one only.
            if (arg & 8)
            {
                // $1037: the overlay is armed for the picture to come, and where one is already up
                // the source turns BG2 on over it there and then ($00:B318, bit0) - which is how
                // the epilogue shows its answers over the one picture.
                gOverlayNext = 1;
                gOverlayArmed = arg >> 4;
                if (arg & 1)
                {
                    gOverlayPair = overlayOf(gOverlayBg);
                    gOverlayOn = 1;
                    overlayShow(1);
                }
                break;
            }
            if (arg & 2) gOverlayLater = arg & 1;    // $2C/$2D: the pictures that load from now on
            if (arg & 1)
            {
                // $11 shows it now. $2C only arms the flag, unless the compiler's bit2 says the
                // source's transition was still running when the service ran: the Mega Drive's has
                // already finished by then, so it goes on here instead.
                if (!(arg & 2) || (arg & 4)) { gOverlayOn = 1; overlayShow(1); }
            }
            else
            {
                // $12 clears the TM bit and $2D restores BG2's tiles: either way the overlay goes
                // off the screen. With the casing alone on it, nothing is left to see.
                if (gOverlayAlone
#ifdef PORT_STATIC_TILES
                    || gStaticOn
#endif
                    )
                {
                    setBackgroundPaletteBlack();
                    VDP_fillTileMapRect(BG_B, 0, 0, 0, 32, 32);
                    gOverlayAlone = FALSE;
#ifdef PORT_STATIC_TILES
                    staticStop();
#endif
                }
                gOverlayOn = 0;
                gOverlayOnce = FALSE;
                overlayShow(0);
            }
#endif
            break;
#endif
        case NVL_OP_PORT_LUMA: portApplyLuma(); break;
#ifdef NVL_OP_PORT_SIL_COLOR
        case NVL_OP_PORT_SIL_COLOR: portSetSilColor(arg); break;
#endif
#ifdef NVL_OP_PORT_LENS
        case NVL_OP_PORT_LENS:
#if BACK_LENSES
            gLensNext = arg;
#endif
            break;
#endif
#ifdef NVL_OP_PORT_SLIT
        case NVL_OP_PORT_SLIT:
            if (arg & SLIT_OPENS) gSlitOpenNext = arg;
            else slitClose(arg);
            break;
#endif
#if defined(NVL_OP_PORT_BAND) && defined(PORT_BAND_CLOSE_STEPS)
        case NVL_OP_PORT_BAND:
            if (arg & BAND_OPENS) gBandOpenNext = arg;
            else bandClose(arg);
            break;
#endif
#ifdef PORT_BLADES
        case NVL_OP_PORT_BLADES:
            if (arg & PORT_BLADE_OPEN) gBladeOpenNext = arg;
            else bladesClose(arg);
            break;
#endif
#ifdef PORT_IRIS
        case NVL_OP_PORT_IRIS:
            if (arg & PORT_IRIS_OPEN) gIrisOpenNext = TRUE;
            else irisClose();
            break;
#endif
#ifdef PORT_MORPHS
        case NVL_OP_PORT_MORPH: gMorphNext = (u8)arg; break;
#endif
#ifdef PORT_WAVES
        case NVL_OP_PORT_WAVE: if (arg) waveStart(); else waveStop(); break;
#endif
#ifdef PORT_SHAKE_STEPS
        case NVL_OP_PORT_SHAKE: if (arg) shakeStart(arg); else shakeStop(); break;
#endif
#ifdef PORT_WIND_TABLES
        case NVL_OP_PORT_WIND: portSnowWindVariant(arg); break;
#endif
#ifdef PORT_FLASH_MASK
        case NVL_OP_PORT_FLASHES:
#ifdef PORT_FLASH_STEPS
            if (arg == PORT_FLASHES_STROBE) flashesStrobe(); else
#endif
            if (arg) flashesStart(); else flashesStop();
            break;
#endif
#ifdef PORT_SWIRL_SHIFT
        case NVL_OP_PORT_SWIRL: if (arg) swirlStart(); else swirlStop(); break;
#endif
#if PORT_CURTAIN_BG != 0xFFFF
        case NVL_OP_PORT_CURTAIN: if (arg) curtainStart(); else curtainStop(); break;
#endif
#if defined(PORT_END_GLYPHS) && defined(PORT_SOURCE_GLYPHS)
        case NVL_OP_PORT_END_GLYPH: endGlyphRun(); break;
#endif
#ifdef PORT_TEXT_DISSOLVE_STEPS
        case NVL_OP_PORT_TEXT_DISSOLVE: textDissolveRun(arg); break;
#endif
#if defined(PORT_COLLAPSES) && defined(PORT_SOURCE_GLYPHS)
        case NVL_OP_PORT_COLLAPSE: if (arg) collapseShow(arg); else collapseRun(); break;
        case NVL_OP_PORT_COLLAPSE_SIL: break;     // the sprites are in the table
#endif
#ifdef PORT_NOISES
        case NVL_OP_PORT_NOISE: if (arg) noiseStart(arg, FALSE); else noiseStop(); break;
        case NVL_OP_PORT_NOISE_SIL: break;           // the people are in the scene's table
#endif
#ifdef NVL_OP_PORT_RED
        case NVL_OP_PORT_RED: portRedScreen(arg); break;
#endif
        case NVL_OP_PORT_BG_LATENCY: gSourceNextLoadFrames = arg; break;
        case NVL_OP_PORT_INPUT_DELAY: gSourceNextInputDelay = arg; break;
#if SIL_COUNT > 0
        case NVL_OP_PORT_SIL_BLIND: gSilBlindNext = arg; break;
#endif
        case NVL_OP_PORT_BLANK:
        {
            static const u16 blackScreen[64] = {[15] = RGB24_TO_VDPCOLOR(0xFFFFFF)};
            if (gFadeActive) bgFadeRun();
            // Ending picture effect $30 the source blanks the screen this long after the input.
            if (gSourceNextInputDelay != 0xFFFF)
            {
                while ((s32)(NVL_inputAt() + gSourceNextInputDelay - 1 - vtimer) > 0)
                    { updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
                gSourceNextInputDelay = 0xFFFF;
            }
            PAL_setColors(0, blackScreen, 64, DMA_QUEUE);
            doVBlankFrame();
            gScreenBlack = TRUE;
            break;
        }
#endif
        case NVL_OP_CLEAR:        TFB_clear(); break;
        case NVL_OP_BGM:          playBgm(arg); break;
#ifdef PORT_BGM_CASES
        case NVL_OP_PORT_BGM_LEVEL: port_bgm_fade_active = 0; portBgmSetLevel(arg); break;
        case NVL_OP_PORT_BGM_TARGET: portBgmTarget = arg; break;
        case NVL_OP_PORT_BGM_RAMP: portBgmRamp(arg, portBgmTarget, FALSE); break;
        case NVL_OP_BGMFADEIN_FRAMES: portBgmFade(arg, TRUE); break;
        case NVL_OP_BGMFADEOUT_FRAMES: portBgmFade(arg, FALSE); curBgmId = 0xFFFF; break;
#endif
        case NVL_OP_BGMSTOP:
#ifdef PORT_BGM_CASES
            port_bgm_fade_active = 0;
#endif
            XGM2_stop(); curBgmId = 0xFFFF;
#ifdef PORT_SFX_COUNT
            portRestartLayer();
#endif
            break;
        case NVL_OP_BGMFADE:      XGM2_fadeOutAndStop(fadeFrames(arg)); curBgmId = 0xFFFF; break;
        case NVL_OP_SILHOUETTE:   burnSilhouette(arg); break;
        case NVL_OP_UNSILHOUETTE: unburnSilhouette(arg); break;
        case NVL_OP_SNOWSTART:
#ifdef PORT_BLADES
            bladesStop();                        // the snow takes the blades' tiles and buffer
#endif
            snowStart(arg ? arg : 1); break;
        case NVL_OP_SNOWSTOP:     snowStop(); break;
#ifdef PORT_SFX_COUNT
        case NVL_OP_PORT_SFX_PLAY: portPlaySfx(arg); break;
        case NVL_OP_PORT_SFX_STOP: portStopSfx(arg); break;
        case NVL_OP_PORT_SFX_WAIT: portWaitSfx(arg); break;
#endif
#ifdef NVL_OP_PORT_BGM_WAIT
        case NVL_OP_PORT_BGM_WAIT: portWaitBgm(arg); break;
#endif
#ifdef NVL_OP_PORT_BGM_FADE_WAIT
        case NVL_OP_PORT_BGM_FADE_WAIT: (void)arg; portWaitBgmFade(); break;
#endif
#ifdef PORT_BGM_SECTION_COUNT
        case NVL_OP_PORT_BGM_SECTION: portBgmSection(arg); break;
#endif
        case NVL_OP_SFX:          playSfx(arg, FALSE); break;
        case NVL_OP_SFX_SYNC:     playSfxSync(arg); break;
        default: break;
    }
}

// 本文中の [BGMFADE] / [FADEOUT]（行末用）。novel.c の reveal から到達時に呼ばれる。
// FADEOUT は非同期（0x8000）で開始し、ページ表示ループの bgFadeTick が進める。
static void novelBgmFadeHook(u8 speed) { XGM2_fadeOutAndStop(fadeFrames(speed)); curBgmId = 0xFFFF; }
static void novelFadeOutHook(u8 speed) { execAsyncOp(NVL_OP_FADEOUT, (u16)speed | 0x8000); }

// The logical pc still counts pairs of words, not bytes in the packed program. A table lookup
// restores both the opcode (upper word) and argument (lower word) at any pc, including a jump
// or a bookmark. A small program can already hold both in one long (story_program.py).
static inline u32 portInstruction(u32 pc)
{
#ifdef NVL_PROG_BITS
    u16 code = NVL_PROG[pc >> 1];
    return NVL_PROG_PREFIX[code >> NVL_PROG_BITS] | (code & ((1U << NVL_PROG_BITS) - 1));
#else
    return NVL_PROG[pc >> 1];
#endif
}

#ifdef NVL_PORT_SAVE
static inline bool portNextChoice(u32 pc)
{
    return pc < NVL_PROG_LEN && (portInstruction(pc) >> 16) == NVL_OP_PORT_CHOICE;
}
#endif

static bool nextTextIsContinuation(u32 pc)
{
    while (pc + 1 < NVL_PROG_LEN)
    {
        u32 instruction = portInstruction(pc);
        u16 op = instruction >> 16;
        if (op == NVL_OP_TEXTCONT)
            return TRUE;
        if (op == NVL_OP_TEXT || op == NVL_OP_RESTART || op == NVL_OP_GOTO || op == NVL_OP_LABEL)
            return FALSE;
        if (op == NVL_OP_ONTYPED)
        {
            pc += 2 + 2 * (u16)instruction;
            continue;
        }
        pc += 2;
    }
    return FALSE;
}

#ifdef PORT_PLAY_TITLE
// Source title $00:91B2 (docs/sfc-title-sequence.md in the conversion project).
// Frames count from the first visible brightness step. The source changes
// only palettes: two sprays, then 31 blend steps three frames apart.
enum {
    TITLE_BRIGHTNESS = 15, TITLE_BRIGHTNESS_FRAMES = 4, TITLE_LOGO_MAP = 0xA000,
    TITLE_LEAD_IN = 28,           // black frames before the fade-in
    TITLE_MUSIC_AT = 6,           // first source note after the first brightness step
    TITLE_SPRAY_1 = 120, TITLE_SPRAY_2 = 122,
    TITLE_BLEND_AT = 142, TITLE_BLEND_FRAMES = 3,
    TITLE_MUSIC_FADE = 49,        // full-scale source volume ramp
    TITLE_MUSIC_AFTER_PRESS = 22, // after the black frame
    TITLE_NEXT_SCREEN = 46,       // source menu at black + 51, minus about 5 frames of menu setup
};
enum { TITLE_OPENING = 1, TITLE_SNOW, TITLE_SPLASH_1, TITLE_SPLASH_2,
       TITLE_BLEND, TITLE_HOLD_PHASE, TITLE_LEAVING };
volatile u16 port_title_phase;
static u16 gTitlePrevJoy;
static bool gTitleMusic;

#ifdef PORT_LOGO
// Frames are counted from power-on like the source's. vtimer starts after the console
// setup and stops while the sound driver loads with interrupts off:
// power-on frame = vtimer + BOOT_POWER_ON_LAG, measured in BlastEM. A change to the
// start-up code needs a new measurement (kamaitachi-ops scripts/verify_boot_sequence.py).
enum { BOOT_POWER_ON_LAG = 35 };
static u32 bootFrame(void)
{
    return vtimer + BOOT_POWER_ON_LAG;
}
#endif

static u16 titleScaleChannel(u16 value, u16 step, u16 steps)   // the power-on logo's fade
{
    if (!value || !step) return 0;
    // Preserve the first visible and full-bright frames on the 3-bit DAC.
    return 1 + (value - 1) * (step - 1) / (steps - 1);
}

// The brightness fade (fade-in and the fade-out after a press): each 3-bit level takes the level of
// the generated table at that brightness (scripts/title_fade.py: the source's floor(c * b / 15),
// matched by lightness). Both planes are low priority, so the brightnesses of TITLE_FADE_SHADOW
// use shadow mode, whose levels are twice as fine in the dark half. The register changes right
// after the VBlank that sends the palette (titleFrame), as the lettering's plane address does. Not
// through shadowSet: that waits for a blank text area, and the title shows no text plane at all.
static bool gTitleShadowWant, gTitleShadowOn;
static void titleFrame(void)
{
    doVBlankFrame();
    if (gTitleShadowOn != gTitleShadowWant)
    {
        VDP_setHilightShadow(gTitleShadowWant);
        gTitleShadowOn = gTitleShadowWant;
    }
}

static u16 titleFadeColor(u16 color, const u8 *levels)
{
    return (levels[(color >> 1) & 7] << 1) | (levels[(color >> 5) & 7] << 5) | (levels[(color >> 9) & 7] << 9);
}

static void titleSetColors(u16 snow, u16 logo, u16 brightness)
{
    u16 colors[32];
    for (u16 k = 0; k < 16; k++)
    {
        colors[k] = titleFadeColor(title_snow_steps[snow][k], title_fade[brightness]);
        colors[16 + k] = titleFadeColor(title_logo_steps[logo][k], title_fade[brightness]);
    }
    PAL_setColors(PAL1 * 16, colors, 32, DMA_QUEUE_COPY);
    gTitleShadowWant = (TITLE_FADE_SHADOW >> brightness) & 1;
}

static bool titleStep(void)              // 1 フレーム進め、A/B/C/START の立ち上がりで TRUE（上下左右は無反応）
{
    titleFrame();
    u16 joy = JOY_readJoypad(JOY_1);
    bool pressed = ((joy & ~gTitlePrevJoy) & (BUTTON_A | BUTTON_B | BUTTON_C | BUTTON_START)) != 0;
    gTitlePrevJoy = joy;
    return pressed;
}
static void titleStartMusic(void)
{
#ifdef PORT_TITLE_BGM
    XGM2_playTrack(0);
    curBgmId = PORT_TITLE_BGM;
    gTitleMusic = TRUE;
#endif
}

static void titleSequence(void)
{
    _Static_assert(TILE_USER_INDEX + TITLE_NUMTILES + FG_NUMTILES <= TITLE_LOGO_MAP / 32,
                   "Title tiles overlap the foreground name table");
    const u16 textMap = VDP_getBGAAddress();
    u16 brightness = 0, snow = 0, logo = 0, frame;

    // Preload both maps on black. Switching the foreground address during
    // the second spray enables the lettering without a live tile-map upload.
    VDP_setEnable(FALSE);
    VDP_fillTileMapRect(BG_B, 0, 0, 0, 32, 32);
    VDP_fillTileMapRect(BG_A, 0, 0, 0, 32, 32);
    VDP_loadTileData(title_tiles, TILE_USER_INDEX, TITLE_NUMTILES, DMA);
    VDP_setTileMapDataRectEx(BG_B, title_map, TILE_USER_INDEX, 0, 0, TITLE_W, TITLE_H, TITLE_W, CPU);
    const u16 fgBase = TILE_USER_INDEX + TITLE_NUMTILES;
    VDP_loadTileData(fg_title_tiles, fgBase, FG_NUMTILES, DMA);
    VDP_setTileMapDataEx(TITLE_LOGO_MAP, fg_title_map, fgBase, 0, TITLE_W * TITLE_H, 2);
    VDP_setEnable(TRUE);
    gTitlePrevJoy = JOY_readJoypad(JOY_1);
    gTitleMusic = FALSE;
    gTitleShadowWant = gTitleShadowOn = FALSE;

#ifdef PORT_TITLE_BGM
#ifdef PORT_BGM_CASES
    port_bgm_fade_active = 0;
    portBgmLevel = 128;
#endif
    XGM2_setFMVolume(100);
    XGM2_setPSGVolume(100);
    XGM2_load(bgmTrackById(PORT_TITLE_BGM));
#endif
    port_title_phase = TITLE_OPENING;
#ifdef PORT_LOGO
    // After the power-on logo and copyright, the first step shows on the source's frame
    // (queued two frames ahead, as the logo frames).
    while (bootFrame() + 2 < BOOT_TITLE_FRAME)
        if (titleStep()) goto leave;
#else
    for (u16 i = 0; i < TITLE_LEAD_IN; i++) if (titleStep()) goto leave;
#endif

    // Each change is queued before the frame on which it becomes visible.
    port_title_phase = TITLE_SNOW;
    for (frame = 0; frame <= TITLE_BLEND_AT + (TITLE_BLEND_STEPS - 1) * TITLE_BLEND_FRAMES; frame++)
    {
        bool changed = FALSE, showLogo = FALSE;
        if (frame < (TITLE_BRIGHTNESS - 1) * TITLE_BRIGHTNESS_FRAMES + 1 && frame % TITLE_BRIGHTNESS_FRAMES == 0)
        {
            brightness = frame / TITLE_BRIGHTNESS_FRAMES + 1;
            changed = TRUE;
        }
        if (frame == TITLE_MUSIC_AT) titleStartMusic();
        if (frame == TITLE_SPRAY_1)
        {
            port_title_phase = TITLE_SPLASH_1;
            snow = 1;
            changed = TRUE;
        }
        if (frame == TITLE_SPRAY_2)
        {
            port_title_phase = TITLE_SPLASH_2;
            snow = 2;
            changed = showLogo = TRUE;
        }
        if (frame >= TITLE_BLEND_AT && (frame - TITLE_BLEND_AT) % TITLE_BLEND_FRAMES == 0)
        {
            port_title_phase = TITLE_BLEND;
            logo = (frame - TITLE_BLEND_AT) / TITLE_BLEND_FRAMES + 1;
            snow = 2 + logo;
            changed = TRUE;
        }
        if (changed) titleSetColors(snow, logo, brightness);
        bool pressed = titleStep();
        // The queued palettes have just reached CRAM. Only change the VDP
        // register here: the SGDK setter would reload its font on this frame.
        if (showLogo) *(volatile u16 *)VDP_CTRL_PORT = 0x8200 | (TITLE_LOGO_MAP >> 10);
        if (pressed) goto leave;
    }

    port_title_phase = TITLE_HOLD_PHASE;
    // The source times out into a demo, not into bookmarks. With no demo on MD,
    // hold the logo and keep playing the title music until the player presses a button.
    while (!titleStep()) {}

leave:
    port_title_phase = TITLE_LEAVING;
    while (brightness)
    {
        titleSetColors(snow, logo, --brightness);
        titleFrame();                    // visible from this frame
        if (brightness) for (u16 i = 1; i < TITLE_BRIGHTNESS_FRAMES; i++) titleFrame();
    }
    if (!gTitleMusic) XGM2_stop();
    // The next screen appears while the music is still fading.
    for (u16 i = 0; i < TITLE_NEXT_SCREEN; i++)
    {
        if (gTitleMusic && i == TITLE_MUSIC_AFTER_PRESS)
        {
#ifdef PORT_BGM_CASES
            portBgmFade(TITLE_MUSIC_FADE, FALSE);
#else
            XGM2_fadeOutAndStop(TITLE_MUSIC_FADE);
#endif
            curBgmId = 0xFFFF;
        }
        doVBlankFrame();
    }
    VDP_setEnable(FALSE);
    VDP_setBGAAddress(textMap);
    VDP_fillTileMapRect(BG_B, 0, 0, 0, 32, 32);
    TFB_init(BG_A, PAL_TEXT, TILE_USER_INDEX + BACK_MAXTILES);
    VDP_setEnable(TRUE);
    port_title_phase = 0;
}

#ifdef PORT_LOGO
// Power-on sequence before the title (docs/boot-sequence.md in the conversion project):
// the Chunsoft logo from the ROM's own logo engine, the copyright picture of the
// power-on launcher, then the title at the source's frame. A button in the logo's
// last hold or during the copyright goes to the bookmark screen instead.
volatile u16 port_boot_phase;          // 1 logo, 2 copyright
volatile u16 port_logo_frame;          // logo frame queued last (verification)
volatile u16 port_logo_dropped;        // frames skipped to stay on the source's clock
enum { BOOT_PROFILE_SETUP = 8 };       // PRF_run shows the bookmark screen 8 frames after its call (BlastEM)

static void bootWaitFrame(u32 frame)
{
    while (bootFrame() < frame) doVBlankFrame();
}

static bool bootPressed(u16 *previous)
{
    u16 joy = JOY_readJoypad(JOY_1);
    bool pressed = ((joy & ~*previous) & (BUTTON_A | BUTTON_B | BUTTON_C | BUTTON_START)) != 0;
    *previous = joy;
    return pressed;
}

// Same brightness steps as the title, from a table: 64 colors with three divisions
// each do not fit a frame next to the other per-frame work.
static u8 logoScale[TITLE_BRIGHTNESS + 1][8];

static void logoSetColors(u16 palette, u16 brightness)
{
    const u16 *source = logo_palettes[palette];
    if (brightness >= TITLE_BRIGHTNESS)
    {
        PAL_setColors(0, source, 64, DMA_QUEUE);
        return;
    }
    const u8 *scale = logoScale[brightness];
    u16 colors[64];
    for (u16 k = 0; k < 64; k++)
    {
        u16 c = source[k];
        colors[k] = (scale[(c >> 1) & 7] << 1) | (scale[(c >> 5) & 7] << 5) | (scale[(c >> 9) & 7] << 9);
    }
    PAL_setColors(0, colors, 64, DMA_QUEUE_COPY);
}

// A scroll table of the logo from its runs of one value (converter/md/build_logo.py scroll_runs).
static void logoScrollLines(u16 table, u16 *lines)
{
    const u8 *run = logo_scroll_runs + logo_scroll_at[table];
    const u16 *values = logo_scroll_values[table];
    for (u16 y = 0; y < 224; run++)
    {
        u16 value = values[*run >> 6];
        for (u16 n = (*run & 63) + 1; n; n--) lines[y++] = value;
    }
}

// Returns TRUE when a button ended the last hold (the source then skips the copyright).
static bool logoPlay(u32 *blackFrame)
{
    const u16 markBase = TILE_USER_INDEX;
    const u16 spriteTile = markBase + LOGO_MARK_W * LOGO_MARK_H;
    const u16 pictureBase = spriteTile + 1;
    u16 shown[LOGO_MARK_W * LOGO_MARK_H], want[LOGO_MARK_W * LOGO_MARK_H];
    u16 lines[224];
    const u8 *change = logo_mark_changes;
    u16 newTile = 0;
    u16 palette = 0xFFFF, brightness = 0xFFFF, scroll = 0xFFFF, sprites = 0xFFFF;
    bool skipped = FALSE;

    port_boot_phase = 1;
    for (u16 b = 0; b <= TITLE_BRIGHTNESS; b++)
        for (u16 v = 0; v < 8; v++) logoScale[b][v] = titleScaleChannel(v, b, TITLE_BRIGHTNESS);
    VDP_setEnable(FALSE);
    PAL_setColors(0, palette_black, 64, CPU);
    VDP_setPlaneSize(LOGO_PICTURE_W, 32, TRUE);          // BG1 is 512 pixels wide
    VDP_setScrollingMode(HSCROLL_LINE, VSCROLL_PLANE);
    VDP_clearPlane(BG_A, TRUE);
    VDP_clearPlane(BG_B, TRUE);
    logoScrollLines(0, lines);
    VDP_setHorizontalScrollLine(BG_A, 0, (s16 *)lines, 224, CPU);
    VDP_setHorizontalScrollLine(BG_B, 0, (s16 *)lines, 224, CPU);
    VDP_setVerticalScroll(BG_A, 0);
    VDP_setVerticalScroll(BG_B, 0);
    VDP_loadTileData((const u32 *)logo_picture_tiles, pictureBase, LOGO_PICTURE_TILES, DMA);
#if LOGO_HAS_SPRITE
    VDP_loadTileData(logo_sprite_tile, spriteTile, 1, DMA);
#endif
    // The fixed picture goes in now: its palettes stay black until the split.
    VDP_setTileMapDataRectEx(BG_B, &logo_picture_map[0][0], pictureBase, 0, 0,
                             LOGO_PICTURE_W, LOGO_PICTURE_H, LOGO_PICTURE_W, CPU);
    for (u16 k = 0; k < LOGO_MARK_W * LOGO_MARK_H; k++)
    {
        shown[k] = 0xFFFF;
        VDP_setTileMapXY(BG_B, TILE_ATTR_FULL(PAL1, 0, 0, 0, markBase + k),
                         LOGO_MARK_X + k % LOGO_MARK_W, LOGO_MARK_Y + k / LOGO_MARK_W);
    }
    VDP_setEnable(TRUE);

    u16 previous = JOY_readJoypad(JOY_1);
    for (u16 i = 0; i < LOGO_FRAMES; i++)
    {
        // Queued two frames ahead of its source frame: with one frame the sliding letters
        // showed one frame late in BlastEM screenshots compared with the source's.
        bootWaitFrame(LOGO_FIRST_FRAME + i - 2);
        // The mark's cells change frame by frame (build_logo.mark_changes): a tile not shown
        // before is the next one.
        if (i < LOGO_SPLIT)
            for (u16 n = *change++; n; n--)
            {
                u16 cell = *change++;
                if (cell & 0x80)
                {
                    want[cell & 0x7F] = change[0] << 8 | change[1];
                    change += 2;
                }
                else want[cell] = newTile++;
            }
        // A frame that is already due is dropped; the next one carries its changes
        // (mark tiles are compared with what is shown, the rest is set per frame).
        if (i != LOGO_SPLIT && i + 1 < LOGO_FRAMES && bootFrame() >= (u32)LOGO_FIRST_FRAME + i - 1)
        {
            port_logo_dropped++;
            continue;
        }
        port_logo_frame = i;
        if (i < LOGO_SPLIT)
        {
            for (u16 k = 0; k < LOGO_MARK_W * LOGO_MARK_H; k++)
            {
                u16 tile = want[k];
                if (tile == shown[k]) continue;
                shown[k] = tile;
                VDP_loadTileData(logo_mark_tiles[tile], markBase + k, 1, DMA_QUEUE);
            }
        }
        else if (i == LOGO_SPLIT)
        {
            // The source rewrites its tile map here; the fixed picture replaces the mark cells.
            VDP_setTileMapDataRectEx(BG_B, &logo_picture_map[LOGO_MARK_Y][LOGO_MARK_X], pictureBase,
                                     LOGO_MARK_X, LOGO_MARK_Y, LOGO_MARK_W, LOGO_MARK_H, LOGO_PICTURE_W, DMA_QUEUE);
            VDP_setVerticalScrollVSync(BG_B, 1);         // screen row y shows BG1 row y + 1
        }
        if (logo_scroll_of[i] != scroll)
        {
            scroll = logo_scroll_of[i];
            logoScrollLines(scroll, lines);
            VDP_setHorizontalScrollLine(BG_B, 0, (s16 *)lines, 224, DMA_QUEUE_COPY);
        }
        if (logo_sprite_of[i] != sprites)
        {
            sprites = logo_sprite_of[i];
            for (u16 k = 0; k < LOGO_SPRITES_MAX; k++)
            {
                bool on = k < logo_sprite_count[sprites];
                VDP_setSpriteFull(k, on ? logo_sprites[sprites][k][0] : 0, on ? logo_sprites[sprites][k][1] : 240,
                                  SPRITE_SIZE(1, 1), TILE_ATTR_FULL(PAL1, 1, 0, 0, spriteTile),
                                  k + 1 < LOGO_SPRITES_MAX ? k + 1 : 0);
            }
            VDP_updateSprites(LOGO_SPRITES_MAX, DMA_QUEUE_COPY);
        }
        if (logo_palette_of[i] != palette || logo_brightness[i] != brightness)
        {
            palette = logo_palette_of[i];
            brightness = logo_brightness[i];
            logoSetColors(palette, brightness);
        }
        doVBlankFrame();
        // The source's last hold ($02:D890) ends early on a button; the closing fade follows.
        if (bootPressed(&previous) && i + 1 >= LOGO_FADE_START - LOGO_HOLD_FRAMES && i + 1 < LOGO_FADE_START)
        {
            skipped = TRUE;
            u32 fadeAt = bootFrame() + BOOT_LOGO_SKIP_FADE;
            for (u16 f = LOGO_FADE_START; f < LOGO_FRAMES; f++)
            {
                bootWaitFrame(fadeAt + (f - LOGO_FADE_START) - 2);
                if (logo_palette_of[f] != palette || logo_brightness[f] != brightness)
                {
                    palette = logo_palette_of[f];
                    brightness = logo_brightness[f];
                    logoSetColors(palette, brightness);
                }
                doVBlankFrame();
            }
            break;
        }
    }
    *blackFrame = bootFrame();
    PAL_setColors(0, palette_black, 64, DMA_QUEUE);
    doVBlankFrame();
    VDP_setEnable(FALSE);
    // Move the sprite table back first: a hide queued for the logo's table at 0xF400 would land
    // in the text frame buffer's tail tiles after TFB_init cleared them.
    VDP_setPlaneSize(32, 32, TRUE);
    hideSnowSprites();
    VDP_setWindowOff();
    VDP_setScrollingMode(HSCROLL_PLANE, VSCROLL_PLANE);
    VDP_setHorizontalScroll(BG_A, 0);
    VDP_setHorizontalScroll(BG_B, 0);
    VDP_setVerticalScroll(BG_A, 0);
    VDP_setVerticalScroll(BG_B, 0);
    VDP_clearPlane(BG_A, TRUE);
    VDP_clearPlane(BG_B, TRUE);
    // The logo cleared the text plane: set the text frame buffer up again, as the title's end does.
    TFB_init(BG_A, PAL_TEXT, TILE_USER_INDEX + BACK_MAXTILES);
    setTextReservedColors();
    VDP_setEnable(TRUE);
    return skipped;
}

#ifdef PORT_BOOT
// The power-on launcher before the title: the copyright picture (PORT_BOOT_PROG).
// Returns TRUE when a button during its hold went to the bookmark screen.
static bool bootCopyright(void)
{
    port_boot_phase = 2;
    bootWaitFrame(BOOT_LAUNCHER_FRAME);
    u16 previous = JOY_readJoypad(JOY_1);
    for (u16 pc = 0; pc < PORT_BOOT_PROG_LEN; pc += 2)
    {
        u16 op = PORT_BOOT_PROG[pc], arg = PORT_BOOT_PROG[pc + 1];
        if (op != NVL_OP_WAIT) { execAsyncOp(op, arg); continue; }
        for (u16 i = 0; i < arg; i++)
        {
            bgFadeTick();
            doVBlankFrame();
            if (!bootPressed(&previous)) continue;
            // The source cuts to black a few frames later and loads the bookmark screen.
            u32 pressedAt = bootFrame();
            bootWaitFrame(pressedAt + BOOT_LAUNCHER_SKIP_CUT);
            VDP_setEnable(FALSE);
            bgLoaded = FALSE;
            gActiveN = 0;
            bootWaitFrame(pressedAt + BOOT_LAUNCHER_SKIP_SCREEN - BOOT_PROFILE_SETUP);
            VDP_fillTileMapRect(BG_B, 0, 0, 0, 32, 32);
            VDP_setEnable(TRUE);
            return TRUE;
        }
    }
    bgLoaded = FALSE;
    gActiveN = 0;
    return FALSE;
}
#endif

// Returns TRUE when a button skipped the title and the bookmark screen comes next.
static bool bootSequence(void)
{
    u32 black;
    if (logoPlay(&black))
    {
        bootWaitFrame(black + BOOT_LOGO_SKIP_SCREEN - BOOT_PROFILE_SETUP);
        port_boot_phase = 0;
        return TRUE;
    }
#ifdef PORT_BOOT
    if (bootCopyright()) { port_boot_phase = 0; return TRUE; }
#endif
    port_boot_phase = 0;
    return FALSE;
}
#endif // PORT_LOGO

#endif // PORT_PLAY_TITLE

static u16 findBgIndex(const char *name)
{
    for (u16 i = 0; i < BACK_IMAGES; i++)
    {
        const char *a = back_name[i], *b = name;
        while (*a && *a == *b) { a++; b++; }
        if (*a == 0 && *b == 0) return i;
    }
    return 0;
}

// ===== 導入画面（タイトルの後・本編の前）=====
//   bg_pension FADEIN → 完了後 1b → BGM02 → テキスト＋点滅▶ → ボタンで FADEOUT SLOW →
//   フェードアウト後 BGMFADE → 本編。テキストは BG_A/PAL0（縁取り＋白/水色/ピンク）。名前変更は不可。
#ifndef NVL_SKIP_INTRO
static void introSequence(void)
{
    const u16 ITB = TILE_USER_INDEX + BACK_MAXTILES;   // intro タイル領域（= textfb 領域）
    u16 bp = findBgIndex("bg_pension");

    // bg_pension を FADEIN（PAL1-3 を使用。PAL0 は未使用なのでテキスト用に空く）。
    bgFadeStartIn(bp, FADE_FRAMES);
    curBg = bp; bgLoaded = TRUE; gActiveN = 0;
    bgFadeRun();
    gScreenBlack = FALSE;

    // FADEIN 完了後 1b(30f) 待って BGM02 開始。
    for (u16 i = 0; i < 30; i++) doVBlankFrame();
    XGM2_setFMVolume(100); XGM2_setPSGVolume(100);
    XGM2_play(bgm02); curBgmId = 2;

    // テキストレイヤーを BG_A に表示（PAL0: 1=水色, 2=ピンク。0/14/15 は textfb と同じ）。
    VDP_loadTileData(intro_tiles, ITB, INTRO_NUMTILES, DMA);
    PAL_setColor(PAL0 * 16 + 1, intro_pal[1]);
    PAL_setColor(PAL0 * 16 + 2, intro_pal[2]);
    setTextReservedColors();
    VDP_setTileMapDataRectEx(BG_A, intro_map, ITB, 0, 0, INTRO_W, INTRO_H, INTRO_W, CPU);

    // 点滅▶ はスプライトで表示（BG_A には描かない）。タイルは intro 領域の直後へ。
    const u16 CURT = ITB + INTRO_NUMTILES;
    VDP_loadTileData(intro_cursor_tile, CURT, 4, DMA);
    const u16 curAttr = TILE_ATTR_FULL(PAL0, TRUE, FALSE, FALSE, CURT);
    VDP_setSpriteFull(0, INTRO_CUR_PX, INTRO_CUR_PY, SPRITE_SIZE(2, 2), curAttr, 0);
    VDP_updateSprites(1, DMA_QUEUE);

    // 入力待ち（上下左右は無反応。A/B/C/START で進む。名前変更は不可）。▶ は 30f 周期で点滅。
    u16 prevJoy = JOY_readJoypad(JOY_1);
    u16 blink = 0; bool curOn = TRUE;
    while (TRUE)
    {
        doVBlankFrame();
        u16 joy = JOY_readJoypad(JOY_1);
        u16 pressed = joy & ~prevJoy; prevJoy = joy;
        if (pressed & (BUTTON_A | BUTTON_B | BUTTON_C | BUTTON_START)) break;
        if (++blink >= NVL_CURSOR_BLINK)
        {
            blink = 0; curOn = !curOn;
            if (curOn) VDP_setSpriteFull(0, INTRO_CUR_PX, INTRO_CUR_PY, SPRITE_SIZE(2, 2), curAttr, 0);
            else       VDP_setSpriteFull(0, 0, 240, SPRITE_SIZE(2, 2), 0, 0);
            VDP_updateSprites(1, DMA_QUEUE);
        }
    }
    VDP_setSpriteFull(0, 0, 240, SPRITE_SIZE(2, 2), 0, 0);   // ▶ を消す
    VDP_updateSprites(1, DMA_QUEUE);

    // ボタンで FADEOUT SLOW（bg=PAL1-3 ＋ テキスト=PAL0 を黒へ）。
    for (u16 s = 0; s <= SLOW_FADE_FRAMES; s++)
    {
        for (u16 g = 1; g < BG_PAL_COUNT; g++)
            for (u16 k = 0; k < 16; k++)
                PAL_setColor(g * 16 + k, fadeColorToBlack(back_pal[bp][g][k], s, SLOW_FADE_FRAMES));
        PAL_setColor(PAL0 * 16 + 1,  fadeColorToBlack(intro_pal[1],  s, SLOW_FADE_FRAMES));
        PAL_setColor(PAL0 * 16 + 2,  fadeColorToBlack(intro_pal[2],  s, SLOW_FADE_FRAMES));
        PAL_setColor(PAL0 * 16 + 15, fadeColorToBlack(intro_pal[15], s, SLOW_FADE_FRAMES));
        doVBlankFrame();
    }
    gScreenBlack = TRUE; gFadeActive = FALSE;

    // フェードアウト終了後に BGMFADE。
    XGM2_fadeOutAndStop(fadeFrames(1)); curBgmId = 0xFFFF;
    // BGMFADE が完了する（曲が停止する）まで待つ。フェード処理中に本編の XGM2_play を
    // 呼ぶと無視されて本編最初の BGM が鳴らないため。
    while (XGM2_isProcessingFade()) { snowTick(FALSE); doVBlankFrame(); }

    // textfb を復元（BG_A/BG_B クリア＋ネームテーブル再設定）。
    VDP_fillTileMapRect(BG_A, 0, 0, 0, 32, 32);
    VDP_fillTileMapRect(BG_B, 0, 0, 0, 32, 32);
    TFB_init(BG_A, PAL_TEXT, ITB);
    // フェードアウト終了後 1b 待ってから本編開始。
    for (u16 i = 0; i < 30; i++) doVBlankFrame();
}

#endif // NVL_SKIP_INTRO

#ifdef NVL_PORT_SAVE
/* Observable test markers; these addresses are never persisted in SRAM. */
volatile u16 port_boot_state;
volatile u16 port_finished;
volatile u32 port_font_bytes;
extern const u32 port_compiled_font_bytes;
#define PORT_DMA_QUEUE 640
// The heap bytes main() allocates (SGDK's MEM_alloc adds a 2-byte header to each block); read by
// converter/md/build_rom.py, which checks it against the space between _bend and SGDK's stack.
const u32 port_heap_need = (PORT_DMA_QUEUE * sizeof(DMAOpInfo) + 2) + (DMA_BUFFER_SIZE_NTSC + 2);
volatile u16 port_resume_page;
volatile u16 port_display_page;
volatile u16 port_save_status;
volatile ResumeKey port_debug_resume_key;
__attribute__((noinline)) void port_frame_checkpoint(void) { __asm__ volatile ("nop"); }
__attribute__((noinline)) void port_save_checkpoint(void) { __asm__ volatile ("nop"); }
__attribute__((noinline)) void port_menu_checkpoint(void) { __asm__ volatile ("nop"); }
static u32 port_flags;
static bool port_force_new;
static u16 port_book;                          // selected bookmark (SRAM book)
static u16 portClears;                         // endings completed in this bookmark
// The chapter title last shown ($1024, PORT_CHAPTER). The bookmark names it, so it is runtime state:
// a branch that shows a title of its own goes on through the route's pages with its own chapter.
static u16 portChapter;
// The source's persistent flags 0-63 (SRAM +$18: the endings reached, with the bookmark across plays)
// and the flags this play has set (+$10). An ending adds the latter to the former (portCountEnding).
static u8 portPersistent[SAVE_FLAG_BYTES], portPending[SAVE_FLAG_BYTES];
// The source's working flags ($1022 n / $1023 n), kept where the ways of this build disagree about
// one at code they share, so the condition that reads it ($1012 / $1013) is taken here and not while
// compiling (port_route.py runtime_working, docs/branches.md). A bookmark carries them.
static u8 portWorking[SAVE_WORK_BYTES];
static bool portFlag(const u8 *flags, u16 n) { return (flags[n >> 3] >> (n & 7)) & 1; }
// $1020 n / $1021 n: flags 64-127 are the persistent flags 0-63 themselves ($04:9D6E writes
// SRAM $70:0010 + n / 8, and the persistent ones follow at $70:0018).
static void portSetFlag(u16 n, bool on)
{
    u8 *flags = n < 64 ? portPending : portPersistent;
    n &= 63;
    if (on) flags[n >> 3] |= 1 << (n & 7); else flags[n >> 3] &= ~(1 << (n & 7));
}

static void portSetWorking(u16 n, bool on)
{
    if (n >= 8 * SAVE_WORK_BYTES) return;
    if (on) portWorking[n >> 3] |= 1 << (n & 7); else portWorking[n >> 3] &= ~(1 << (n & 7));
}

// A flag the record cannot hold reads as clear; the compiler refuses one (port_route.py).
static bool portWorkingFlag(u16 n)
{
    return n < 8 * SAVE_WORK_BYTES && portFlag(portWorking, n);
}

// A page's start, as the save writes it. The table holds it as words (compile_port.py): the save's
// own encoding is four longs, which the fixed ROM area has no room for once a way has thousands of
// pages.
static void portResumeKey(u16 page, ResumeKey *key)
{
    PortResume row;
    portResumeRow(page, &row);
    const PortResume *resume = &row;
    key->context = PORT_CONTEXTS[resume->context];
    key->bank = resume->bank;
    key->address = resume->address;
    key->bit_buffer = resume->bit_buffer;
}

static s16 portFindResume(const ResumeKey *key)
{
    // The table names a context by its index in PORT_CONTEXTS: one no page has is no page's.
    u16 context = 0;
    while (context < PORT_CONTEXT_COUNT && PORT_CONTEXTS[context] != key->context) context++;
    if (context == PORT_CONTEXT_COUNT) return -1;
    // The whole table is read here, so the window is borrowed once and given back at the end.
    storySelect(PORT_RESUME_BANK);
    s16 found = -1;
    for (u16 i = 0; i < NVL_PAGE_COUNT; i++) {
        const PortResume *candidate = &PORT_RESUME_AT[i];
        if (candidate->context == context &&
            candidate->bank == key->bank && candidate->address == key->address &&
            candidate->bit_buffer == key->bit_buffer) { found = (s16)i; break; }
    }
    portStoryKeep();
    return found;
}

// What a page's resume word says about the screen (compile_port.py writes it packed: the fixed ROM
// area is full, so the three bits share one word).
#define RESUME_BLACK 1          // the page's text is on a black screen
#define RESUME_OVERLAY 2        // BG2 is on ($0377.1, services $11/$12)
#define RESUME_OVERLAY_LATER 4  // and the pictures that load come up with it ($091A.2, $2C/$2D)
#define RESUME_RED 8            // the page is on the red screen (PORT_RED)
#define RESUME_ALONE 16         // and on the screen the television leaves: BG1 off, BG2 on
#define RESUME_OVERLAY_ONCE 32  // BG2 belongs to this picture alone: the next load drops it ($0916)
#define RESUME_OVERLAY_NEXT 64  // $1037 has armed it for the picture still to come
#define RESUME_SHAKE 128        // a shake is moving the picture ($21, $3F or $4F until $103A 0)
#define RESUME_FLASHES 256      // the screen is flashing white at random ($40 until $103A 0)
#define RESUME_CURTAIN 512      // the curtains flap and the snow blows in ($30 until $103A 0)
#define RESUME_FLASH_TABLE 1024 // the screen strobes to the ROM's own table ($31 until $103A 0)
#define RESUME_SHAKE_KIND 0x1800 // which shake it is: PORT_SHAKE's argument less one, in bits 11-12
#define RESUME_WIND 0x6000      // which wind the snow follows ($5D42, PORT_WIND) in bits 13-14

static void portRestoreScene(u16 page)
{
    PortResume row;
    PortResumeScene sceneRow;
    portResumeRow(page, &row);
    portSceneRow(row.scene, &sceneRow);
    const PortResumeScene *resume = &sceneRow;
    snowStop();
    XGM2_stop();
    gFadeActive = FALSE;
    gActiveN = 0;
    gWantN = 0;
    gWantInit = FALSE;
    gBgPreloaded = FALSE;
    pendingBg = curBg = resume->bg;
    bool black = (resume->screen & RESUME_BLACK) != 0;
#if PORT_OVERLAYS
    // The source's save keeps the TM shadow and $091A, so a page under an overlay comes back with
    // it; the picture loaded below shows it ($0377.1 and $091A.2, PORT_OVERLAY).
    gOverlayOn = (resume->screen & RESUME_OVERLAY) != 0;
    gOverlayLater = (resume->screen & RESUME_OVERLAY_LATER) != 0;
    gOverlayOnce = (resume->screen & RESUME_OVERLAY_ONCE) != 0;
    gOverlayNext = (resume->screen & RESUME_OVERLAY_NEXT) != 0;
    // Which overlay is on or armed is in the record, so a picture that takes more than one pair
    // (the epilogue's 85 takes eleven) comes back with the one the page had; 0xFFFF leaves the
    // picture's own first pair, which is its only one.
    gOverlayArmed = resume->overlay;
    gOverlayAlone = FALSE;
#endif
#ifdef NVL_OP_PORT_SIL_COLOR
    gSilColor = resume->sil_color;
#endif
#if BACK_LENSES
    gLensNext = resume->lens;
#endif
#ifdef PORT_BLADES
    gBladeOpenNext = 0;
    gBladeMode = BLADE_NONE;
#endif
#ifdef PORT_MORPHS
    gMorphNext = (u8)resume->morph;
#endif
#ifdef NVL_OP_PORT_RED
    if (resume->screen & RESUME_RED) { portRedRestore(); gPortLuma = FALSE; }
    else
#endif
    {
        if (black)
        {
            // The page's text is on black (a fade-out, a blank or a closing effect before it): the
            // picture waits under black for the next picture command, as when playing through.
            loadBackgroundTilesHidden(resume->bg);
            gFadeActive = FALSE;
            if (!gBgDisplayPaused) setTextReservedColors();
#if PORT_OVERLAYS && defined(NVL_OP_PORT_TV_OFF)
            // The television left its casing on screen on this page: the picture stays off and the
            // overlay's cells alone are drawn, as at the end of portTvOff.
            if ((resume->screen & RESUME_ALONE) && gOverlayOn && gOverlayPair != 0xFFFF)
            {
                u8 bank = gBankPage;
                bankSelect(back_bank[resume->bg]);
                overlayMapAlone(TRUE);
                bankSelect(bank);
                gOverlayAlone = TRUE;
                setBackgroundPaletteInstant(resume->bg);
            }
#endif
        }
        else setBackgroundInstant(resume->bg);
        bgLoaded = TRUE;
        gScreenBlack = black;
        for (u16 i = 0; i < resume->sil_count; i++)
            burnSilhouette(resume->sil[i] | (i ? SIL_ADD_FLAG : 0));
        if (resume->palette_mode && !black) portApplyLuma(); else gPortLuma = resume->palette_mode != 0;
    }
    if (resume->text_y != 0xFFFF) NVL_setNextTextY(resume->text_y);
    if (resume->snow) snowStart(resume->snow);
#ifdef PORT_WAVES
    if (resume->wave) waveStart(); else waveStop();
#endif
#ifdef PORT_NOISES
    gNoiseOn = FALSE;
    if (resume->noise) noiseStart(resume->noise, TRUE);
#endif
#ifdef PORT_SHAKE_STEPS
    if (resume->screen & RESUME_SHAKE)
        shakeStart(((resume->screen & RESUME_SHAKE_KIND) >> 11) + 1);
    else shakeStop();
#endif
#ifdef PORT_WIND_TABLES
    portSnowWindVariant((resume->screen & RESUME_WIND) >> 13);
#endif
#ifdef PORT_FLASH_MASK
#ifdef PORT_FLASH_STEPS
    if (resume->screen & RESUME_FLASH_TABLE) flashesStrobe(); else
#endif
    if (resume->screen & RESUME_FLASHES) flashesStart(); else flashesStop();
#endif
#if PORT_CURTAIN_BG != 0xFFFF
    if (resume->screen & RESUME_CURTAIN) curtainStart(); else curtainStop();
#endif
    curBgmId = 0xFFFF;
#ifdef PORT_BGM_CASES
    port_bgm_fade_active = 0;
#endif
#ifdef PORT_BGM_SECTION_COUNT
    portBgmSectionSong = 0xFFFF;
#endif
    if (resume->bgm != 0xFFFF) {
        playBgm(resume->bgm);
#ifdef PORT_BGM_CASES
        portBgmSetLevel(resume->bgm_level);
#endif
    }
#ifdef PORT_SFX_COUNT
    portSfxPending = 0xFFFF;
    portSfxLayerRestart = FALSE;
    for (u16 slot = 0; slot < 3; slot++) {
        portSfxDeferId[slot] = 0xFFFF;
        portSfxDeferCount[slot] = 0;
        portSfxPlaying[slot] = 0xFFFF;
        portSfxReload[slot] = NULL;
#ifdef PORT_JINGLE_CASES
        portSfxJingleFrames[slot] = 0;
#endif
    }
    if (resume->ambience < PORT_SFX_COUNT) portPlaySfxNow(resume->ambience, TRUE);
    if (resume->ambience_layer < PORT_SFX_COUNT) portPlaySfxNow(resume->ambience_layer | 0x8000, TRUE);
#endif
    TFB_clear();
}

static void portProfileFrame(void) { port_menu_checkpoint(); doVBlankFrame(); }
static void portProfileFadeIn(u16 bg, u16 frames) { bgFadeStartIn(bg, frames); curBg = bg; bgFadeRun(); gScreenBlack = FALSE; }
static void portProfileFadeOut(u16 frames) { bgFadeStartOut(curBg, frames); bgFadeRun(); gScreenBlack = TRUE; }
static bool portResumable(const SaveRecord *record) { return portFindResume(&record->key) >= 0; }
// The name screens play their own song (data/audio/early-solution-music.json "screens");
// it fades out with the last profile screen before the story starts its music.
static void portProfileMusic(u16 fadeFrames)
{
#if defined(PORT_PROFILE_BGM) && defined(PORT_BGM_CASES)
    if (!fadeFrames) { playBgm(PORT_PROFILE_BGM); return; }
    if (curBgmId == PORT_PROFILE_BGM) { portBgmFade(fadeFrames, FALSE); curBgmId = 0xFFFF; }
#else
    (void)fadeFrames;
#endif
}

// The bookmark screen's sounds (profile.h PRF_SOUND_*): the source's logical sounds $48 (a move)
// and $47 (the choice), rendered with the route's (data/audio/early-solution-sfx.json "menu").
static void portProfileSound(u16 sound)
{
#if defined(PORT_SFX_BOOKMARK_SWITCH) && defined(PORT_SFX_BOOKMARK_DECIDE)
    portPlaySfxNow(sound == PRF_SOUND_SWITCH ? PORT_SFX_BOOKMARK_SWITCH : PORT_SFX_BOOKMARK_DECIDE, FALSE);
#else
    (void)sound;
#endif
}

#ifdef NVL_OP_PORT_CULPRIT
// Engine service $04 opens the culprit's name entry over the black screen. The source shows
// it 41 frames after the service (MesenCE: service at frame 103,307, the entry at 103,348).
#define CULPRIT_SHOW_FRAMES 41
static void portCulpritFrame(void) { updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
static void portCulprit(u16 arg)
{
    static const PrfHost host = {portCulpritFrame, NULL, NULL, NULL, NULL, NULL, portProfileSound};
    if (gFadeActive) bgFadeRun();
    shadowAbort();
    // The entry's colors take PAL0 1-3, which the pictures use too: the picture goes, and
    // its tiles hold the entry's cursor patterns. The next picture command loads again.
#if SIL_COUNT > 0
    silBlindFinish();
#endif
    VDP_clearPlane(BG_B, TRUE);
    bgLoaded = FALSE; gBgPreloaded = FALSE; gActiveN = 0; gFadeLoadWaiting = 0xFFFF;
    if (gTextBright < 15)
    {
        // After the brightness fade ($22): the entry takes its ink from CRAM and hides it at once.
        gTextBright = 15; gTextRestore = FALSE;
        PAL_setColor(PAL_TEXT * 16 + 13, CHOICE_COLOR);
        PAL_setColor(PAL_TEXT * 16 + 15, RGB24_TO_VDPCOLOR(0xFFFFFF));
    }
    // The next fade is timed from the end key (the source: its first step 53 frames later). The
    // argument is the check's list and a bit per branch the build has; the branch the typed name
    // led to becomes the choice the following PORT_ON_CHOICE reads ($1053 on the source).
    u16 taken = 0;
    NVL_markInputAt(PRF_culprit(&host, TILE_USER_INDEX, arg >> 8, arg & 0xFF, CULPRIT_SHOW_FRAMES, &taken));
    gChosen = taken;
}
#endif

// A reset turns a staff roll the player cut short into the other ending of the way it belongs to.
// The source's boot does it in its service $00 ($04:985C): it tests persistent flag 62 of the work
// area the battery keeps - the staff roll sets it ($1020 126, $0E:9514) and clears it where the
// credits end ($0E:95E4), so only a reset or a power-off in between leaves it there - and with it
// set runs state service $2C ($04:9E32), which sets persistent flag 63 and clears 62. The way then
// reads 63 at its own condition ($1010 63, $0E:951A) and goes to that ending instead of the roll.
// The service runs on a reset only: it first tests $03DF, which the reset code writes from its own
// check that the signature it left in RAM is still there ($00:8022 compares $03E1 with the ROM's
// $01:829E, $00:8059 stores the result), so a power-on finds 0 there and converts nothing. The
// Mega Drive's boot tells the two apart the same way, by what the hardware kept: SGDK's startup
// reads the controller ports' direction registers, which only a power-on clears, and calls main
// with hardReset false after a reset (vendor/sgdk/src/boot/sega.s).
static void portBootFlags(void)
{
    for (u16 book = 0; book < SAVE_BOOKS; book++) {
        SaveRecord record;
        if (savegame_load(book, &record) != SAVE_VALID) continue;
        if (!(record.persistent[62 >> 3] & (1 << (62 & 7)))) continue;
        record.persistent[62 >> 3] &= ~(1 << (62 & 7));
        record.persistent[63 >> 3] |= 1 << (63 & 7);
        savegame_write(book, &record, FALSE, NULL);
    }
}

// 戻り値は命令列の語の番号。命令は2語ずつなので、表やGOTOは命令の番号で持つ（port_route.py）。
static u32 portBoot(void)
{
    static const PrfHost host = {portProfileFrame, portProfileFadeIn, portProfileFadeOut, findBgIndex, portResumable,
                                 portProfileMusic, portProfileSound};
    PrfResult chosen;
#ifdef PORT_PLAY_TITLE
    // The bookmark and name screens come after the title.
    port_boot_state = 1;
    PRF_run(&host, &chosen);
#else
    {
        port_boot_state = 1;
        PRF_run(&host, &chosen);
    }
#endif
    bool resume = chosen.resume && chosen.status == SAVE_VALID;
    s16 page = resume ? portFindResume(&chosen.record.key) : -1;
    if (page < 0) resume = FALSE;
    port_book = chosen.book;
    port_save_status = chosen.status;
    port_force_new = !resume;
    port_flags = resume ? chosen.record.flags : 0;
    portClears = chosen.status == SAVE_VALID ? chosen.record.clears : 0;
    // A new story on a bookmark keeps its persistent flags and drops those of the old play ($04:9A7D).
    for (u16 i = 0; i < SAVE_FLAG_BYTES; i++) {
        portPersistent[i] = chosen.status == SAVE_VALID ? chosen.record.persistent[i] : 0;
        portPending[i] = resume ? chosen.record.pending[i] : 0;
    }
    // A new story works with every working flag clear, as the source's own start does.
    for (u16 i = 0; i < SAVE_WORK_BYTES; i++) portWorking[i] = resume ? chosen.record.working[i] : 0;
    port_boot_state = 2;
    portChapter = resume ? chosen.record.chapter : 0;
    if (resume) {
        PortResume row;
        portRestoreScene(page);
        portResumeRow(page, &row);
        // The waits timed from the source's last input (PORT_INPUT_DELAY, a page clear's hold, the
        // blood) count from an input this play never took: the bookmark can be anywhere after it,
        // in a stretch of pages that go on by themselves too (the way to ending 21 runs about 90
        // seconds without one, and its fades come up to 5,542 frames after the input). The source
        // goes on with the page's own commands after a load as well, so until the player's next
        // input nothing waits for one (all of them are under 0x8000 frames).
        NVL_markInputAt(vtimer - 0x8000);
        return (u32)row.pc * 2;
    }
    /* The profile screens used background tiles without changing runtime scene state. */
    bgLoaded = FALSE;
    return 0;
}

// EDITS (or NULL): changes to the bookmark's choice log the record goes on with (save_store.h).
static void portSaveEdits(u16 page, const SaveChoiceEdits *edits)
{
    ResumeKey key;
    portResumeKey(page, &key);
    SaveRecord record;
    port_resume_page = page;
    port_debug_resume_key = key;
    record.key = key;
    record.flags = port_flags;
    record.sequence = 0;
    PRF_names(record.names);
    record.clears = portClears;
    memcpy(record.persistent, portPersistent, SAVE_FLAG_BYTES);
    memcpy(record.pending, portPending, SAVE_FLAG_BYTES);
    memcpy(record.working, portWorking, SAVE_WORK_BYTES);
    record.chapter = portChapter;
    port_save_status = savegame_write(port_book, &record, port_force_new, edits);
    if (port_save_status == SAVE_VALID) port_force_new = FALSE;
    port_save_checkpoint();
}

static void portSavePage(u16 page) { portSaveEdits(page, NULL); }

// Every choice writes the option taken into the bookmark's choice log at once, as the source's state
// service $1F writes it into the work area the battery keeps ($00:A49F, $04:9D22; docs/profile.md).
// ARG: the field, the count of options << 8 and, for a choice a name check's answer decides, bit 15
// and the answer the choices before it in its chain took << 11: its option is the rest of the answer,
// the last option taking all that is left ($00:A414). A drawn choice took gChosen itself.
static void portLogChoice(u16 arg)
{
    u16 count = (arg >> 8) & 7, option = gChosen;
    if (arg & 0x8000) {
        u16 before = (arg >> 11) & 15;
        option = gChosen > before ? gChosen - before : 0;
        if (option > count - 1) option = count - 1;
    }
    SaveChoiceEdits edits = {1, {{0}}};
    PRF_choiceEdit(&edits.edit[0], arg & 0xFF, option, count);
    portSaveEdits(port_resume_page, &edits);
}

// $1020 n and $1021 n with n of 64 and up write a persistent flag, and the source writes it into the
// work area the battery keeps ($04:9D6E stores SRAM $70:0010 + n / 8), so it is in the save as soon
// as the command runs - even where no page is saved after it, which is what portBootFlags relies on.
// The port keeps its flags in RAM and writes them with a page, so a persistent flag writes the
// bookmark here. The play's own flags (n under 64) go with the next page as before; nothing reads
// them until the ending, which saves.
static void portWroteFlag(u16 n)
{
    if (n >= 64) portSavePage(port_resume_page);
}

// The bookmark counts completed endings ("N回"). The source counts and saves with engine
// service $24 near the ending's end (PORT_COUNT_ENDING); an ending without it counts at its end.
static bool portEndingCounted;
static void portCountEnding(void)
{
    if (portEndingCounted) return;
    portEndingCounted = TRUE;
    portClears++;
    // State service $18 ($04:9AD2): the play's flags join the persistent ones; an ending of 1-4 gives
    // 51, ending 24 gives 53, and endings 1-20 with 43 give 52 (the pink bookmark).
    for (u16 i = 0; i < SAVE_FLAG_BYTES; i++) portPersistent[i] |= portPending[i];
    if (portPersistent[0] & 0x1E) portSetFlag(64 + 51, TRUE);
    if (portFlag(portPersistent, 24)) portSetFlag(64 + 53, TRUE);
    if ((portPersistent[0] & 0xFE) == 0xFE && portPersistent[1] == 0xFF && (portPersistent[2] & 0x1F) == 0x1F &&
        portFlag(portPersistent, 43))
        portSetFlag(64 + 52, TRUE);
    // It then takes back from the choice log an item only a scene seen before adds, and $04:9B4B gives
    // 54 (the gold bookmark) when the log has every item of every choice (docs/profile.md).
    SaveChoiceEdits edits;
    PRF_unseenEdits(&edits, portPersistent);
    if (savegame_choices_full(port_book, &edits)) portSetFlag(64 + 54, TRUE);
    portSaveEdits(port_resume_page, &edits);
}

// The story is over: at its END, or when the staff roll starts.
static void portFinishStory(void)
{
    portCountEnding();
    port_finished = 1;
}

// An ending waits on its last screen, and a button then goes back to the bookmark screen, where a
// bookmark can be taken up again or a new story started (2026-12-01, the user: every ending, the
// staff roll's included - the source leaves that one on its last picture until the console is
// reset). What the way left behind goes first - its song and sound, the snow, the 「終」 glyph's
// sprite and the shadow - and resetRuntimeState() puts the engine back as it is at power-on. The
// bookmark screen loads its own tiles and palette and clears the text itself.
static u32 portEndingReturn(void)
{
    u16 previous = JOY_readJoypad(JOY_1);
    while (TRUE)
    {
        updateSfxAdvanceBlock();
        bgFadeTick();
        snowTick(FALSE);
        doVBlankFrame();
        u16 joy = JOY_readJoypad(JOY_1);
        u16 pressed = (joy & ~previous) & (BUTTON_A | BUTTON_B | BUTTON_C | BUTTON_START);
        previous = joy;
        if (pressed) break;
    }
    snowStop();
    XGM2_stop();
#if defined(PORT_END_GLYPHS) && defined(PORT_SOURCE_GLYPHS)
    endGlyphHide();
#endif
    shadowAbort();
    resetRuntimeState();
    port_finished = 0;
    return portBoot();
}

static void portChoiceRevealFrame(bool typing)
{
    updateSfxAdvanceBlock();
    bgFadeTick();
    snowTick(typing);
    doVBlankFrame();
    port_frame_checkpoint();
}
#endif

int main(bool hardReset)
{
    // Only a reset carries a cut-short staff roll over to the other ending (portBootFlags).
    if (!hardReset) portBootFlags();
#ifdef PORT_SOURCE_GLYPHS
    port_font_bytes = port_compiled_font_bytes;
#endif

    VDP_setEnable(FALSE);
    resetRuntimeState();
#ifdef PORT_EVERDRIVE_SSF
    // Select the identity mapping even when returning from a console soft reset.
    volatile u16 *const ctrl = (vu16 *)0xA130F0;
    for (u16 i = 0; i < 8; i++) ctrl[i] = i ? i : 0x8000;   // 窓は8枚
#endif
    // 窓のページは覚えているだけなので、起動のたびに忘れる（上の恒等の割り当てを書いた後）。
    bankForgetPage();
    storyForgetPage();
#ifdef PORT_PCM_WINDOWS
    pcmForgetPages();
#endif

    JOY_init();
    // A の「段落一気表示」は 1 フレームで段落全グリフを per-glyph に DMA_QUEUE するため、
    // 既定 80 エントリでは溢れてタイル転送が捨てられ、本文がブランクになることがあった
    // （SGDK は満杯時に転送を無視する）。長い段落でも取りこぼさないようキューを広げる。
    // The queue and the data buffer are made again together: resizing only the queue left the
    // default one's 1.3 KB as a hole before the buffer, and the heap after it was too small once
    // the RAM variables grew (the queue was NULL and the VBlank sent ROM as DMA commands).
    // build_rom.py checks the heap against port_heap_need.
    DMA_initEx(PORT_DMA_QUEUE, -1, 0);
    if (!dmaQueues || !dmaDataBuffer) SYS_die("DMA buffers do not fit in the heap");
    (void)*(volatile const u32 *)&port_heap_need;     // keeps the build's witness linked
    VDP_setScreenWidth256();        // H32: 256x224 = 32x28 タイル
    VDP_setPlaneSize(32, 32, TRUE); // 32x32 plane。0xD000..0xDFFF を追加 textfb 行に使う
#ifdef PORT_SOURCE_GLYPHS
    VDP_setWindowOff();            // C800..CFFF holds snow patterns in the source renderer.
#endif
#ifdef TFB_SPRITE
    VDP_setScrollingMode(HSCROLL_TILE, VSCROLL_PLANE);   // 雪(BG_A)を per-tile-row 蛇行/うねりさせるため
    snowBuildHScroll();
    VDP_setHorizontalScrollTile(BG_A, 0, gZeroHScroll, SNOW_HS_ROWS, CPU);   // 雪 OFF 時は歪ませない
    VDP_setHorizontalScrollTile(BG_B, 0, gZeroHScroll, SNOW_HS_ROWS, CPU);   // 背景は常に 0
#else
    VDP_setScrollingMode(HSCROLL_PLANE, VSCROLL_PLANE);
    VDP_setHorizontalScroll(BG_A, 0);
    VDP_setHorizontalScroll(BG_B, 0);
#endif
    VDP_setVerticalScroll(BG_A, 0);
    VDP_setVerticalScroll(BG_B, 0);

    // 画面外周（背景の外）の色 = 黒
    PAL_setColors(0,  palette_black, 16, CPU);
    PAL_setColors(16, palette_black, 16, CPU);
    PAL_setColors(32, palette_black, 16, CPU);
    PAL_setColors(48, palette_black, 16, CPU);
    VDP_setBackgroundColor(0);

    VDP_clearPlane(BG_A, TRUE);
    VDP_clearPlane(BG_B, TRUE);
    VDP_resetSprites();
    setTextReservedColors();

    // 背景は最大タイル数ぶん（BACK_MAXTILES）を TILE_USER_INDEX 直後に予約し、シーンごとに
    // 載せ替える。その後ろを textfb 通常領域（TFB_MAIN_TILES ぶん）に割り当てる。
    // 追加 textfb 行は 32x32 plane 配置の空き 0xD000..0xDFFF（tile 1664..1791）へ固定配置。
    u16 base = TILE_USER_INDEX + BACK_MAXTILES;

    NVL_init(BG_A, PAL_TEXT, base);
#ifdef PORT_SHORT_FIRST
#if PORT_SHORT_FIRST != NVL_SHORT_FIRST
#error "The story's one-byte glyphs start where novel.c does not read them"
#endif
    NVL_setShortCodes(port_short_codes);   // the story's text has its most used glyphs as a byte
#endif
#ifdef PORT_STORY_TOKENS
    NVL_setTokens(PORT_STORY_TOKENS, PORT_TOKEN_FIRST_CODE, PORT_TOKEN_FIRST, PORT_TOKEN_LAST);
#endif
    NVL_setFastForwardYield(novelFastForwardYield);
    NVL_setBgmFadeHook(novelBgmFadeHook);
    NVL_setFadeOutHook(novelFadeOutHook);
#ifndef TFB_SPRITE
    hideSnowSprites();       // TFB_SPRITE 時は text がスプライト 0..47 を使うので潰さない（雪未併用）
#endif
    SYS_doVBlankProcess();
    VDP_setEnable(TRUE);

    // XGM2 ドライバを準備（無限ループ）。
    // Through Z80_loadDriver so SGDK records the driver; XGM2_setFMVolume() would otherwise
    // load it again with interrupts off for about ten frames at the title.
    Z80_loadDriver(Z80_DRIVER_XGM2, TRUE);
    XGM2_setLoopNumber(-1);
#ifdef PORT_BG_GALLERY
    // A check build (build_rom.py --gallery FRAMES): every background in turn, by the runtime's own
    // load, each from power-on frame PORT_BG_GALLERY_START + i * PORT_BG_GALLERY on, so a recording
    // finds picture i by its frame (ops scripts/compose_background_gallery.py). No story runs.
    for (u16 i = 0; i < BACK_IMAGES; i++)
    {
        while (vtimer < PORT_BG_GALLERY_START + (u32)i * PORT_BG_GALLERY) doVBlankFrame();
        setBackgroundInstant(i);
        curBg = i;
        doVBlankFrame();
    }
    while (TRUE) doVBlankFrame();
#endif
#ifdef PORT_PLAY_TITLE
#ifdef PORT_LOGO
    if (!bootSequence())     // 起動ロゴと著作権表示。ボタンで飛ばすとタイトルを出さずにしおり選択へ
#endif
    titleSequence();         // 原典タイトル（雪→血飛沫→文字のパレット演出とタイトル曲）
#endif
#if !NVL_SKIP_INTRO
    introSequence();         // 導入画面（bg_pension・BGM02・テキスト＋点滅▶・ボタンで本編へ）
#endif
    // OPT no_title / no_intro / no_opening（script.txt ヘッダ）でスキップ可。両スキップ時は本編から開始。

    // 独自スクリプト（script.h の NVL_PROG[]）を順に解釈する小さなインタプリタ。
    //   背景/フェード/BGM/ウェイトの各命令を実行し、TEXT 命令で 1 ページ表示して入力待ち。
    u32 pc = 0;
#ifdef NVL_PORT_SAVE
    pc = portBoot();
    bool restoreChoice = portNextChoice(pc);
#endif
    u16 prevJoy = 0;
    bool silRun = FALSE;   // the previous commands drew silhouette frames
    u32 silAt = 0;
    while (TRUE)
    {
        // --- コマンド列を解釈。TEXT に当たったらページ表示へ抜ける ---
        bool showing = FALSE;
        while (!showing)
        {
#if SIL_COUNT > 0
            while (silBlindBusy()) { updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
#endif
            if (pc >= NVL_PROG_LEN) pc = 0;          // 末尾は先頭へ（通常は RESTART で戻る）
            port_pc = (u16)pc;                       // どの命令にいるか（検証用。play_route が読む）
            u32 instruction = portInstruction(pc);
            u16 op = instruction >> 16;
            u16 arg = (u16)instruction;
            pc += 2;
            bool afterSil = silRun;
            if (op == NVL_OP_SILHOUETTE || op == NVL_OP_UNSILHOUETTE) { if (!silRun) silAt = vtimer; silRun = TRUE; }
            else silRun = FALSE;
            switch (op)
            {
                case NVL_OP_CLEAR:
                    execAsyncOp(op, arg);
#ifdef NVL_PORT_SAVE
                    // SFC page-clear DMA leaves 14 blank frames before an adjacent choice.
                    // The MD clear and first glyph upload already account for about four.
                    if (portNextChoice(pc))
                        for (u16 i = 0; i < 10; i++) portChoiceRevealFrame(FALSE);
                    // Otherwise the source's reader comes back from a page clear $1025 that waited
                    // arg frames after the input (bit 15; port_route.CLEAR_WAIT_FRAMES), and nothing
                    // after it runs earlier: a picture effect or a sound after a clear came 8 frames
                    // early. A clear that did not wait has 0.
                    else if (arg & 0x8000)
                        for (u32 until = NVL_inputAt() + (arg & 0x7FFF); (s32)(until - vtimer) > 0; )
                            { updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
#endif
                    break;
                // 本文の流れに関わらない命令（背景・BGM・効果音・演出）は execAsyncOp に集約する
                // （ONTYPED 発火と同じ処理を使う）。BG/FADEIN/FADEOUT/CUT は本文を自動で消さない
                // （消すのは CLEAR）。arg 最上位ビット(0x8000)＝非同期。
                // ここを既定にしてあるのは、命令を足したときに execAsyncOp だけに書いて、この一覧へ
                // 足し忘れた命令が黙って捨てられるのを防ぐため（PORT_OVERLAY/PORT_TV_OFF/PORT_SHOW で
                // 起きた）。どの命令にも手がないことは compile_port.py がビルド時に見る。
                default:
                    execAsyncOp(op, arg); break;
                case NVL_OP_PORT_CHAPTER:
                    // The chapter title just shown; the bookmark saves it with the page.
                    portChapter = arg;
                    break;
                case NVL_OP_PORT_SIL_WAIT:
                    // A silhouette animation step. The source shows each step on time; during the
                    // staff roll, count the frames spent drawing the step against its duration.
                    if (afterSil && CRD_isActive()) arg = vtimer - silAt >= arg ? 0 : arg - (u16)(vtimer - silAt);
                    // fall through
                case NVL_OP_WAIT:
                    for (u16 i = 0; i < arg; )
                    {
                        u32 at = vtimer;
                        bool turning = BLADES_TURNING();
                        updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame();
                        i += waitedFrames(at, turning);
                    }
                    break;
#ifdef NVL_PORT_SAVE
                case NVL_OP_PORT_CHOICE:
                {
                    // その選択肢の文字は、その番号のページと同じ窓のページにある（story_banks.pack）。
                    // 本文のないページの選択肢もあるので、ここで必ずそのページへ合わせる。
                    gStoryWant = PORT_PAGE_BANK(arg);
                    storySelect(gStoryWant);
                    PortChoice choiceRow;
                    const char *choiceOptionsRam[PORT_CHOICE_OPTIONS_MAX];
                    portChoiceRow(arg, &choiceRow, choiceOptionsRam);
                    const PortChoice *choice = &choiceRow;
                    portSavePage(arg);
                    port_display_page = arg;
                    // The cursor starts on the first option, as on the source, and moves over all of
                    // them; only the options the MD can play (the route's and those with a branch)
                    // take the press.
                    u16 initial = 0;
                    NVL_showFixedChoice(choice->options, choice->intro, choice->count, initial,
                                        restoreChoice, portChoiceRevealFrame);
                    restoreChoice = FALSE;
#ifdef PORT_SOURCE_GLYPHS
                    gSnowPlaneValid = FALSE;   // the snow lays its list out with the cursor's cell out
#endif
                    port_choice_active = 1;
                    port_choice_selected = initial;
                    u16 pj = JOY_readJoypad(JOY_1);
                    u16 blink = 0; bool cursorOn = TRUE;   // the source blinks the cursor every 15 frames
                    while (TRUE)
                    {
                        updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE);
                        doVBlankFrame();
                        if (++blink >= NVL_CURSOR_BLINK) { blink = 0; cursorOn = !cursorOn; NVL_choiceCursorBlink(cursorOn); }
                        u16 j = JOY_readJoypad(JOY_1), pressed = j & ~pj;
                        pj = j;
                        if ((pressed & (BUTTON_A | BUTTON_B | BUTTON_C | BUTTON_START))
                            && (choice->movable & (1 << port_choice_selected))) break;
                        if (pressed & (BUTTON_UP | BUTTON_DOWN))
                        {
                            s16 k = (s16)port_choice_selected + ((pressed & BUTTON_UP) ? -1 : 1);
                            if (k >= 0 && k < (s16)choice->count)
                            {
                                NVL_selectChoice(k); port_choice_selected = k; blink = 0; cursorOn = TRUE;
#ifdef PORT_SOURCE_GLYPHS
                                gSnowPlaneValid = FALSE;   // the cursor is over another cell now
#endif
                            }
                        }
                    }
                    NVL_hideChoiceCursor();
#ifdef PORT_SOURCE_GLYPHS
                    gSnowPlaneValid = FALSE;   // and the cell it covered snows again
#endif
                    NVL_markInput();
                    gChosen = port_choice_selected;
                    port_choice_active = 0;
                    prevJoy = pj;
                    break;
                }
#endif
#ifdef PORT_OPTION_ROWS
                case NVL_OP_PORT_OPTION_ROWS:
                {
                    // Engine services $23/$27 (scripts/option_rows.py): the source draws rows of its
                    // own that look like a choice, and the cursor wavers over them faster and faster
                    // while the hero panics. Nothing is chosen - the page's text goes on below them.
                    u16 first = port_option_first[arg], count = port_option_count[arg];
                    const char *rows[PORT_OPTION_COUNT_MAX];
                    for (u16 i = 0; i < count; i++) rows[i] = port_option_rows[first + i];
                    NVL_showSourceOptionRows(rows, count, PORT_OPTION_ROW_WAIT, portChoiceRevealFrame);
#ifdef PORT_SOURCE_GLYPHS
                    gSnowPlaneValid = FALSE;   // the snow lays its list out with the cursor's cell out
#endif
                    u16 row = 0; bool on = TRUE;
                    for (u16 step = 0; step < port_option_steps_count[arg]; step++)
                    {
                        u16 want = port_option_steps[arg][step][1];
                        if ((want & 0x7F) != row)
                        {
                            row = want & 0x7F;
                            NVL_selectChoice(row);
                            on = TRUE;
#ifdef PORT_SOURCE_GLYPHS
                            gSnowPlaneValid = FALSE;   // the cursor is over another cell now
#endif
                        }
                        if ((want >> 7) != (u16)on) { on = !on; NVL_choiceCursorBlink(on); }
                        for (u16 f = port_option_steps[arg][step][0]; f--; )
                            portChoiceRevealFrame(FALSE);
                    }
                    NVL_endSourceOptionRows(count);
#ifdef PORT_SOURCE_GLYPHS
                    gSnowPlaneValid = FALSE;   // and the cell it covered snows again
#endif
                    break;
                }
#endif
                case NVL_OP_KEYWAIT:
                {
                    // ボタン（A/B/C/START）の立ち上がりまで進まない。
                    u16 pj = JOY_readJoypad(JOY_1);
                    while (TRUE)
                    {
                        updateSfxAdvanceBlock(); bgFadeTick(); snowTick(FALSE); doVBlankFrame();
                        u16 j = JOY_readJoypad(JOY_1);
                        u16 pr = (j & ~pj) & (BUTTON_A | BUTTON_B | BUTTON_C | BUTTON_START);
                        pj = j;
                        if (pr) break;
                    }
                    NVL_markInput();
                    break;
                }
                case NVL_OP_TEXT:
#ifdef NVL_PORT_SAVE
                    portSavePage(arg);
                    port_display_page = arg;
#endif
#ifdef NVL_PORT_SAVE
                    NVL_showSourceSegment(portPageText(arg), TRUE);
#else
                    if (nextTextIsContinuation(pc))
                        NVL_showPageToBeContinued(portPageText(arg));
                    else
                        NVL_showPage(portPageText(arg));
#endif
                    showing = TRUE;
                    break;
                case NVL_OP_TEXTCONT:
#ifdef NVL_PORT_SAVE
                    port_display_page = arg;
#endif
#ifdef NVL_PORT_SAVE
                    NVL_showSourceSegment(portPageText(arg), FALSE);
#else
                    NVL_showPageContinue(portPageText(arg));
#endif
                    showing = TRUE;
                    break;
                case NVL_OP_LABEL: break;
                case NVL_OP_ONTYPED: pc += 2 * arg; break;   // 通常は TEXT 後に処理。単独到達時はスキップ
                case NVL_OP_GOTO: pc = (u32)arg * 2; break;
#ifdef NVL_OP_PORT_ON_CHOICE
                // A branch: the GOTO after this runs only when this option was chosen.
                case NVL_OP_PORT_ON_CHOICE: if (gChosen != arg) pc += 2; break;
#endif
#ifdef NVL_OP_END
                case NVL_OP_END:
                    // The ending stays on its last picture, and a button goes back to the bookmark
                    // screen; the story starts again from whatever is taken up there.
                    if (!port_finished) portFinishStory();
#ifdef NVL_PORT_SAVE
                    pc = portEndingReturn();
                    restoreChoice = portNextChoice(pc);
                    prevJoy = JOY_readJoypad(JOY_1);
                    silRun = FALSE;
                    continue;
#else
                    while (TRUE) { bgFadeTick(); snowTick(FALSE); doVBlankFrame(); }
                    break;
#endif
#ifdef NVL_OP_PORT_CULPRIT
                case NVL_OP_PORT_CULPRIT: portCulprit(arg); break;
#endif
#ifdef NVL_OP_PORT_IF_FLAG
                // A way of a later play follows (GOTO) only with the persistent flag set.
                case NVL_OP_PORT_IF_FLAG: if (!portFlag(portPersistent, arg)) pc += 2; break;
                case NVL_OP_PORT_SET_FLAG: portSetFlag(arg, TRUE); portWroteFlag(arg); break;
                case NVL_OP_PORT_CLEAR_FLAG: portSetFlag(arg, FALSE); portWroteFlag(arg); break;
#endif
#ifdef NVL_OP_PORT_CHOICE_LOG
                case NVL_OP_PORT_CHOICE_LOG: portLogChoice(arg); break;
#endif
#ifdef NVL_OP_PORT_IF_WORK
                // $1012 n / $1013 n: the jump the source takes on a working flag. The instruction
                // after it is the GOTO to the code of the side this one does not fall through to.
                case NVL_OP_PORT_IF_WORK: if (!portWorkingFlag(arg)) pc += 2; break;
                case NVL_OP_PORT_IF_NOT_WORK: if (portWorkingFlag(arg)) pc += 2; break;
                case NVL_OP_PORT_SET_WORK: portSetWorking(arg, TRUE); break;
                case NVL_OP_PORT_CLEAR_WORK: portSetWorking(arg, FALSE); break;
#endif
#ifdef NVL_OP_PORT_COUNT_ENDING
                case NVL_OP_PORT_COUNT_ENDING:
                    // Engine service $24: the ending counts on the bookmark from here on.
                    portCountEnding();
                    break;
#endif
                case NVL_OP_PORT_CREDITS:
                    // Engine service $01: the story is over; the staff roll runs beside the
                    // ending pictures that follow in the program.
                    portFinishStory();
                    shadowAbort();
#if SIL_COUNT > 0
                    silBlindFinish();
#endif
                    TFB_release();         // the roll clears BG_A and reuses the text tiles
                    if (gTextBright < 15) setTextReservedColors();   // the roll's text, after $45
#ifdef PORT_BLADES
                    bladesStop();          // the roll's tile buffer holds the blades' state
#endif
                    CRD_start(BG_A, TILE_USER_INDEX + BACK_MAXTILES, PAL_TEXT);
                    break;
#endif
                case NVL_OP_RESTART:
                    pc = 0; break;
            }
        }

        // TEXT の直後に ONTYPED があれば、その本文を「表示しきった瞬間」に発火する命令群（"本文:命令"）。
        // ここで範囲を控え、pc を進めて本体ループでは実行しない（発火はページ表示ループ内で行う）。
        u32 onTypedPc = 0;
        u16 onTypedN = 0;
        bool onTypedFired = TRUE;
        if (pc < NVL_PROG_LEN)
        {
            u32 next = portInstruction(pc);
            if ((next >> 16) == NVL_OP_ONTYPED)
            {
                onTypedN = (u16)next;
                onTypedPc = pc + 2;
                pc = onTypedPc + 2 * onTypedN;   // マーカー＋命令群を飛ばす（発火は表示しきり時）
                onTypedFired = FALSE;
            }
        }

        // --- ページ表示: タイプライタ＋入力。ページ末で送られたら次の命令へ ---
        prevJoy = JOY_readJoypad(JOY_1);    // ページ送りで押された分を持ち越さない
        while (!NVL_isPageDone())
        {
            u16 joy = JOY_readJoypad(JOY_1);
            u16 pressed = joy & ~prevJoy;   // 立ち上がりエッジのみ
            prevJoy = joy;
            updateSfxAdvanceBlock();
            bool typingBeforeUpdate = !NVL_isFullyTyped();
            bgFadeTick();           // 非同期フェード（":" 連結）をタイプライタと並行して進める

            // B 押しっぱなし＝高速送り（毎フレーム数グリフずつ。一括描画で DMA があふれて
            // 文字が取りこぼされるのを防ぎ、速度も抑える）。それ以外は通常のエッジ入力で 1 回ずつ。
            if (joy & BUTTON_B)
                NVL_fastForward();
            else
                NVL_onInput(pressed);
            NVL_update();
            // "本文:命令"（ONTYPED）: その本文の末尾到達時点で末尾命令を発火（BGM/フェード/焼き込み等）。
            // ページ末だけでなく継続ページの末尾段落でも発火するので、文の途中でも即実行される。
            if (!onTypedFired && NVL_isTextRevealed())
            {
                for (u16 k = 0; k < onTypedN; k++)
                {
                    u32 instruction = portInstruction(onTypedPc + 2 * k);
                    execAsyncOp(instruction >> 16, (u16)instruction);
                }
                onTypedFired = TRUE;
            }
#ifdef NVL_PORT_SAVE
            // The choice renderer can use this frame for its first glyph.
            if (NVL_isPageDone() && portNextChoice(pc))
                break;
#endif
            // 本文描画の DMA より後に雪 SAT 転送を積み、タイプ中でも雪を止めない。
            snowTick(typingBeforeUpdate);
            doVBlankFrame();
#ifdef NVL_PORT_SAVE
            port_frame_checkpoint();
#endif
        }
    }
    return 0;
}
