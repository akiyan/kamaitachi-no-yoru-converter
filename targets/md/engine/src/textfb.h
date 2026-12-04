#ifndef _TEXTFB_H_
#define _TEXTFB_H_

#include <genesis.h>

// ---------------------------------------------------------------------------
//  タイル・フレームバッファ式テキスト描画（12x12 東雲フォント用）
//
//  VDP は 8x8 タイル単位だが、12px フォントは 8px 格子に乗らない。そこで本文域ぶんの
//  8x8 タイルを VRAM に固定確保し、そこへ glyph を「任意ピクセル位置」で CPU 合成
//  （ソフト blit）し、変化したタイルだけ VRAM 転送する。これにより 12px・任意位置・
//  影/太字つきの描画ができる。VRAM 消費は領域のタイル数で固定（文字数に依存しない）。
//
//  グリフ素材: res/font12_4bpp.bin（東雲 12dot, scripts/genfont12_4bpp.py 生成, パブリックドメイン）。
// ---------------------------------------------------------------------------

// テキスト領域（画面タイル座標, H32 = 32x28 タイル）。背景写真の上に重ねる。
//   先頭行 NVL_Y0=16(y16=タイル行2) に領域上端を一致させる。旧構成は y8 から確保し
//   先頭タイル行(y8..15)が常に空だった＝29 tile のデッドスペース。これを除去して詰めた。
//   通常連続領域は 20 行ぶん使い、追加 4 行は 32x32 plane 配置の空き(0xD000)へ逃がす。
#ifdef PORT_SOURCE_GLYPHS
// SFC cursor starts at (13,13); ninth row starts at y197.
// 31x26 cells cover x8..255/y8..215, including hanging punctuation.
#ifdef TFB_SPRITE
#error "Source layout uses the BG text plane"
#endif
#define TFB_RX 1
#define TFB_RY 1
#define TFB_WT 31
#define TFB_MAIN_HT 20
#define TFB_EXT_HT 4
#define TFB_TAIL_HT 3
#define TFB_TAIL_TILE_BASE 1920 // 0xF000, above SAT and scroll tables
#else
#define TFB_RX   2    // 領域左上 X（タイル）= x16
#define TFB_RY   2    // 領域左上 Y（タイル）= y16（先頭行 NVL_Y0 に一致。旧 y8 の空行を除去）
#define TFB_WT  29    // 領域の幅（タイル）= 232px（x16..247）
#define TFB_MAIN_HT 20 // 通常連続 VRAM 領域の高さ（行2..21）
#define TFB_EXT_HT  4  // 0xD000 空き領域へ置く追加行（9 行目表示のため 2→4）
#define TFB_TAIL_HT 0
#endif
#define TFB_HT (TFB_MAIN_HT + TFB_EXT_HT + TFB_TAIL_HT)
#define TFB_MAIN_TILES (TFB_WT * TFB_MAIN_HT)
#define TFB_EXT_TILES (TFB_WT * TFB_EXT_HT)
#define TFB_TAIL_TILES (TFB_WT * TFB_TAIL_HT)
#define TFB_TILES (TFB_WT * TFB_HT)
#define TFB_EXT_TILE_BASE 1664

#ifdef TFB_SPRITE
// スプライト格子描画（実験）: 領域(29x24 tile)を 8列×6行=48 スプライトで覆う。
//   列0..6 = 32px(4tile)幅 / 列7 = 8px(1tile)幅、各行 32px(4tile)高（29=7*4+1, 24=6*4）。
//   VRAM はバンド(4tile高)単位。バンド0..4 は連続領域(tfbBase)、バンド5 は 0xD000(EXT)へ。
//   タイルはスプライトブロック順（列優先, 高さ4）で並べ、合成側は行優先ミラーから写像アップロード。
#define TFB_SPR_COLS  8
#define TFB_SPR_ROWS  (TFB_HT / 4)                   // 6
#define TFB_SPR_BASE  0                              // 雪未使用時。SAT エントリ 0..47 を使う
#define TFB_SPR_COUNT (TFB_SPR_COLS * TFB_SPR_ROWS)  // 48
#endif

// パレット index（main.c で色を設定すること）
#define TFB_GLYPH_PAL_IDX  15   // グリフ色（白）
#define TFB_SHADOW_PAL_IDX 14   // 影色（黒）
#define TFB_CHOICE_PAL_IDX 13   // 選んだ選択肢の色（ピンク）。背景は PAL0 の 1..12 だけを使う

/** 初期化。plane の領域タイルマップを固定割り当てし、VRAM をクリアする。 */
void TFB_init(VDPPlane plane, u16 pal, u16 baseTile);

/** 領域全体を透明（index0）にする。RAMミラーの描いた範囲だけをすぐ消し、VRAMは TFB_service が数フレームに分けて送る。
 *  まだ送れない行は最初の TFB_service でネームテーブルをタイル0へ向けるので、画面からは1フレームで消える。 */
void TFB_clear(void);
/** 全消去を待って完了させる（初期化用）。TFB_clear は RAM だけをすぐ消し、VRAM は TFB_service で数フレームに分けて消す。 */
void TFB_clearNow(void);
/** 原典の演出 $50：8x8タイルのピクセル位置 posA・posB（row<<3|col）を全タイルから消し、
 *  その行を TFB_service の予算で VRAM へ送らせる（main.c の PORT_TEXT_DISSOLVE）。 */
void TFB_dissolveStep(u8 posA, u8 posB);
/** 毎フレーム呼ぶ。未転送の消去行を VRAM へ少しずつ送る。 */
void TFB_service(void);
/** 消去の転送が残っていれば TRUE。 */
bool TFB_isClearing(void);
/** 領域の面とタイルを他の表示へ渡す。残った消去の転送と、隠した行を戻す転送をやめる（VRAMは触らない）。 */
void TFB_release(void);
/** 行 r0..r1 を空白にする（lend: その行のタイルをしばらく他に使う）か、元に戻す。 */
void TFB_lendRows(u16 r0, u16 r1, bool lend);
/** 何も表示していない間、領域を優先度の低いタイル0へ向ける（シャドウで背景を暗くするため）。描くと行は戻る。
 *  on のとき、本文がある・消去の転送中なら何もせず FALSE。off は隠した行を戻す。 */
bool TFB_quiet(bool on);
/** 最後の全消去以降、何も描いていなければ TRUE。 */
bool TFB_isBlank(void);
void TFB_cursor(const u16 *icon, s16 px, s16 py, bool on);
void TFB_cursorGlyph(u16 code, s16 px, s16 py, bool on);
bool TFB_glyphSprite(u16 code, u32 tiles[16], s16 *dx, s16 *dy);
void TFB_spriteCursor(u16 code, s16 px, s16 py, bool on);
void TFB_spriteCursorBlink(bool on);
bool TFB_spriteCursorBox(s16 *px, s16 *py);
bool TFB_spriteCursorSlot(u16 slot);
/** 以後のグリフの本体色を palette index で指定する（影は変えない）。既定は TFB_GLYPH_PAL_IDX。
 *  既存の本体色の画素は上書きするので、同じ位置へ描き直すと色だけを変えられる。 */
void TFB_setInk(u8 index);

/** グリフの影を描くか（既定は描く）。 */
void TFB_setShadow(bool on);
/** 4bpp タイル列（PAL0 の index）を画面タイル (col,row) から横にそのまま置く。 */
void TFB_putTiles(const u32 *tiles, u16 count, s16 col, s16 row);
/** SNES 2bpp タイル列を画面タイル (col,row) から横に置く。色1/3は ink、色2は影。 */
void TFB_putTiles2bpp(const u8 *tiles, u16 count, s16 col, s16 row, u8 ink);
/** 同じく、2bpp の色 0..3 を map[] の palette index に置き換えて置く。 */
void TFB_putTiles2bppMap(const u8 *tiles, u16 count, s16 col, s16 row, const u8 *map);
/** 全角 1 文字を画面ピクセル (px,py) を左上として合成描画する（影つき）。
 *  bold=TRUE で太字。範囲外画素はクリップ。触れたタイルのみ VRAM 転送。 */
void TFB_blitGlyph(u8 lead, u8 trail, s16 px, s16 py, bool bold);

/** 可変幅描画用: グリフのインク幅（px）を返す（未収録は 0）。
 *  送り幅は呼び出し側で字間（NVL_CHAR_GAP）を足す。 */
u8 TFB_glyphWidth(u8 lead, u8 trail);
u8 TFB_glyphLayoutClass(u8 lead, u8 trail);

/** 以後の描画の VRAM 転送をためて、TFB_endBatch でまとめて送る。 */
void TFB_beginBatch(void);
void TFB_endBatch(void);
/** 画面タイル矩形を透明にする（タイル単位で速い）。 */
void TFB_clearTiles(s16 col, s16 row, u16 w, u16 h);
/** 画面ピクセル矩形を透明（index0）でクリアする（カーソル消灯などに使用）。 */
void TFB_clearRect(s16 px, s16 py, u16 w, u16 h);
// Change one color to another in screen rows py..py+h-1 of the area (no glyphs are drawn).
void TFB_recolorRows(s16 py, u16 h, u8 from, u8 to);

/** 12bit 幅・n 行の 1bpp ビットマップ（bit11=左端）を影つきで合成描画する。
 *  フォントに無い独自アイコン（カーソル等）の描画に使う。 */
void TFB_blitMono(const u16 *rows, u8 n, s16 px, s16 py, bool bold);

#endif // _TEXTFB_H_
