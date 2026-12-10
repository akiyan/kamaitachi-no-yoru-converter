#ifndef _NOVEL_H_
#define _NOVEL_H_

#include <genesis.h>

// ---------------------------------------------------------------------------
//  サウンドノベル テキストエンジン（12x12 / タイルフレームバッファ式）
//
//  - タイプライタ表示 / 文字送り / 段落停止＋点滅カーソル / ページング
//  - 自動折り返し＋禁則処理 / 段落間隔 / 太字（{ } トグル）/ 影つき
//  描画は textfb（12px フォントをタイルへソフト合成）に委譲する。
//
//  ページは Shift-JIS の C 文字列。段落区切りは '\n'、太字は 0x02/0x03 トグル。
// ---------------------------------------------------------------------------

// レイアウト（ピクセル, H32 256x224）。textfb 領域 y8..191 の内側に置く。
#ifdef PORT_SOURCE_GLYPHS
#define NVL_X0 13
#define NVL_Y0 13
#define NVL_ADV 12
#define NVL_COLS 18
#define NVL_RIGHT 246 // SFC hanging punctuation leaves the pen at 0xF6 ($00:A16F)
#define NVL_CHAR_GAP 2
#define NVL_LINE_PITCH 23
#define NVL_PARA_PITCH 23
#define NVL_BOTTOM 216
#else
#define NVL_X0          16   // 左マージン（px）
#define NVL_Y0          16   // 先頭行の上端（px）。textfb 内の 8x8 タイル境界に合わせる
#define NVL_ADV         12   // 全角 1 文字の最大送り幅（px）＝カーソル幅・未収録字の既定送り
#define NVL_COLS        18   // 折り返し右端の基準（16 + 18*12 = 232。可変幅では実字数はこれより多い）
#define NVL_RIGHT      (NVL_X0 + NVL_COLS * NVL_ADV)  // 折り返し右端（px, =232）。超える分はぶら下げ余白
#define NVL_CHAR_GAP    2    // 可変幅描画の字間（px）。送り = グリフ幅 + これ
#define NVL_LINE_PITCH  22   // 段落内の行送り（px）= かまいたち 13 行グリフ + 行間 9
#define NVL_PARA_PITCH  22   // 段落区切りの行送りも行送りと同じ（段落間の広い空きは廃止）
#define NVL_BOTTOM     206   // 本文域の下端（px）。textfb 拡張で 9 行まで（9 行目 py192..204, textfb y207 内）
#endif
#define NVL_CENTER_Y   (NVL_Y0 + 3 * NVL_LINE_PITCH)  // CENTER 記法の開始 Y（4 行目＝縦中央付近, =82px）
#define NVL_SPEED            1   // 通常（既定）表示速度。1 文字/フレーム＝高速（小さいほど速い）
#define NVL_SPEED_SLOW       4   // [SLOW] 区間（中速）
#define NVL_SPEED_VERYSLOW   8   // [VERYSLOW] 区間（最低速＝強調用）
#define NVL_CURSOR_BLINK    15   // カーソル点滅周期（▶/📄/導入▶ 共通）

/**
 *  \brief エンジン初期化（textfb も初期化する）。
 *  \param plane     テキスト描画先プレーン（BG_A 推奨）
 *  \param pal       テキストパレット（index15=白, index14=影色 を設定しておくこと）
 *  \param baseTile  textfb 通常領域の VRAM 先頭タイル（TFB_MAIN_TILES ぶん使う）
 */
void NVL_init(VDPPlane plane, u16 pal, u16 baseTile);

/** 文字送りで複数文字を一気に描く途中に呼ばれるフック。NULL で無効。 */
void NVL_setFastForwardYield(void (*hook)(void));
// Allow at least two glyphs, including the following NVL_update during held-B.
void NVL_setFastForwardFrameBudget(u8 glyphs);

// 本文中の [BGMFADE] / [FADEOUT] に到達したとき呼ぶフック（速度 0=通常 1=SLOW 2=VSLOW 3=FAST）。
void NVL_setBgmFadeHook(void (*hook)(u8));
void NVL_setFadeOutHook(void (*hook)(u8));

/** 名前の最大字数（原典の名前入力と同じ6字）と、2バイト転送コードでのバイト数。 */
#define NVL_NAME_MAX   6
#define NVL_NAME_BYTES (NVL_NAME_MAX * 2)
/** 名前の数。原典の名前スロット（描画は $00:9F61、引数表 $01:A901 の byte0 - 5）と同じ並び：
 *  0=主人公（$101B）、1=ヒロイン（$101C）、2-4=犯人の名前の判定がリスト0-2に残した名前
 *  （$101D-$101F。$04:9629 が判定のたびに slot = リスト + 2 へ書く）。 */
#define NVL_NAMES 5
/** 本文の NVL_SHORT_FIRST 以上の1バイトは、表 codes[byte - NVL_SHORT_FIRST] の字か字の並び（2バイトの転送コード）。
 *  よく出るものを1バイトにして本文を小さくする（scripts/story_tokens.py encode）。NULL なら使わない。 */
#define NVL_SHORT_FIRST 0xA0
void NVL_setShortCodes(const u16 *codes);
/** 本文で繰り返す字の並びは、字のない転送コード1つで書く（scripts/story_tokens.py）。table は転送の枠
 *  first..last ごとに並びの位置（表の先頭からのバイト数、0なら字）を持ち、その後ろに並びの字（NUL終端）。
 *  firstCode は first の転送コード。描画はその字を読み、名前と同じくコードの後へ戻る。 */
void NVL_setTokens(const u16 *table, u16 firstCode, u16 first, u16 last);
/** 本文の名前を転送コードの字列で設定する。NUL終端。 */
void NVL_setName(u16 which, const char *transport);
const char *NVL_name(u16 which);

/** 指定した 1 ページの表示（タイプライタ）を開始する。 */
void NVL_showPage(const char *page);
void NVL_showSourceSegment(const char *page, bool clear);
void NVL_setNextTextY(u16 y);
void NVL_showFixedChoice(const char *const *options, const char *intro, u16 count, u16 selected,
                         bool restore, void (*nextFrame)(bool typing));
void NVL_hideChoiceCursor(void);
/** 原典のengineサービス $23/$27：原典が自分で持っている行を本文の中に出し、答えを取らずに
 *  選択カーソルを往復させる（`NVL_selectChoice` で動かし、`NVL_choiceCursorBlink` で点滅）。
 *  この2つは `PORT_OPTION_ROWS` で囲まない：その定義は生成される `script.h` にあり、
 *  それを読むのは `main.c` だけなので、`novel.c` 側で囲むとリンクで消える。呼ばない道では
 *  リンカが落とす。 */
void NVL_showSourceOptionRows(const char *const *rows, u16 count, u16 wait,
                              void (*nextFrame)(bool typing));
void NVL_endSourceOptionRows(u16 count);
void NVL_choiceCursorBlink(bool on);
/* Move the choice cursor to another option: it is drawn in the choice color, the last one in white. */
void NVL_selectChoice(u16 index);

/** ページ末をページ送りではなく行送り待ちにして、送られたら次のスクリプトへ進める。 */
void NVL_showPageToBeContinued(const char *page);

/** 現在の textfb を消さず、次の本文を追記表示する。 */
void NVL_showPageContinue(const char *page);

/** 毎フレーム呼ぶ（タイプライタ進行・カーソル/▼点滅）。 */
void NVL_update(void);

/** そのフレームで新たに押されたボタン（エッジ）を渡す。 */
void NVL_onInput(u16 pressed);

/** B 押しっぱなしの高速送り。毎フレーム呼ぶ。1 フレームあたり数グリフずつ進めるので
 *  まとめ描画による DMA あふれ（文字の取りこぼし）を起こさない。 */
void NVL_fastForward(void);

/** TRUE の間、本文/段落/ページ送りと送りアイコン表示を止める。 */
void NVL_setAdvanceBlocked(bool blocked);

/** 現在ページの表示が完了し、ページ末で送られたら TRUE。 */
bool NVL_isPageDone(void);

/** 現在ページのテキストを表示しきった（ページ末待ち ST_WAIT）状態なら TRUE。 */
bool NVL_isFullyTyped(void);

/** 現在の本文セグメントを表示しきった瞬間なら TRUE（ページ末 ST_WAIT、または継続ページの
 *  末尾段落）。":" 連結の末尾コマンド（本文:命令）を「その本文の末尾到達時点」で発火させるのに使う。 */
bool NVL_isTextRevealed(void);

/* The frame the last input wait ended; main.c marks choices and key waits. */
void NVL_markInput(void);
void NVL_markInputAt(u32 frame);   // an input taken outside the text (the culprit's name entry)
u32 NVL_inputAt(void);

#endif // _NOVEL_H_
