#include <genesis.h>
#include "novel.h"
#include "textfb.h"

// 内部状態
//   ST_PARA = 段落の表示完了・次段落待ち（次段落の開始位置に点滅カーソル）
//   ST_WAIT = ページ全体の表示完了・次ページ待ち（右下に ▼）
//   ST_MIDWAIT = 行の途中の [KEYWAIT] で停止・ボタンで続行（現在のペン位置に ▶ 点滅）
enum { ST_IDLE, ST_TYPING, ST_PARA, ST_WAIT, ST_DONE, ST_MIDWAIT };

// revealOne() の戻り値（RV_WAIT=既定の小ウェイト, RV_WAITN=時間指定ウェイト, RV_KEYWAIT=[KEYWAIT]）
enum { RV_GLYPH, RV_PARA, RV_END, RV_WAIT, RV_WAITN, RV_KEYWAIT, RV_PAGE };

// 本文中の制御バイト（gennovel.py が変換）:
//   { }=太字トグル / |=既定の小ウェイト([WAIT]) / [WAIT n]=時間指定（0x05 + フレーム数バイト）
#define NVL_BOLD_ON   0x02
#define NVL_BOLD_OFF  0x03
#define NVL_WAIT      0x04
#define NVL_WAITN     0x05
#define NVL_SPD_SLOW  0x06   // [SLOW]  ここから中速
#define NVL_SPD_NORM  0x07   // [/SLOW] [/VERYSLOW] 通常（高速）へ戻す
#define NVL_SPD_VSLOW 0x08   // [VERYSLOW] ここから最低速（強調）
#define NVL_CENTER    0x09   // [CENTER] このページの本文開始 Y を縦中央(4行目)へ。ページ先頭に置く
// 0x0A は '\n'（段落区切り）なので制御バイトには使わない。
#define NVL_KEYWAIT   0x0B   // [KEYWAIT] 行の途中で停止し ▶ 点滅・ボタンで続行
#define NVL_BGMFADE   0x0C   // [BGMFADE] 直後バイト=速度。BGM フェードアウト（行末用、フックで実行）
#define NVL_FADEOUT   0x0D   // [FADEOUT] 直後バイト=速度。画面フェードアウト（行末用、フックで実行）
#define NVL_NAME_0    0x0E   // 原典 $101B: 主人公の名前を実行時に差し込む
#define NVL_NAME_1    0x0F   // 原典 $101C: ヒロインの名前を実行時に差し込む
#define NVL_PAGEWAIT  0x10   // 原典 $1025 の入力待ち。📄 を本文の後ろに出す（port_route.py）
#define NVL_CHOICEWAIT 0x11  // 選択肢の直前の行送り待ち。改行して x=16 に ▶ を出す（port_route.py）
#define NVL_CHOICE_LABEL_X 16 // 原典の選択肢の記号の x（$00:A5D5）
#define NVL_GLYPH_DELAY 0x12  // 直後バイト＝1字のフレーム数。原典の表示遅延 $15EF（ページをまたいで続く）
#define NVL_PEN_X     0x13    // 原典 $1019: 直後2バイト（0x40 + 上位4ビット、0x40 + 下位4ビット）＝その行でのペンの x
#define NVL_NAME_2    0x14   // 原典 $101D: 犯人の名前の判定（リスト0）が残した名前
#define NVL_NAME_3    0x15   // 原典 $101E: 同（リスト1）
#define NVL_NAME_4    0x16   // 原典 $101F: 同（リスト2）

// カーソルアイコン（フォント未収録のため独自ビットマップ。bit11=左端, 12x12）
//   段落カーソル = ▶ / ページ送りカーソル = 📄
static const u16 ICON_ARROW[12] = {
    0x000, 0x100, 0x180, 0x1C0, 0x1E0, 0x1F0, 0x1F0, 0x1E0, 0x1C0, 0x180, 0x100, 0x000
};
static const u16 ICON_PAGE[12] = {
    // 紙の枠（中の横線なし, 9x12）。右下の角が内側へ折れたドッグイア。
    //   折り目（フラップ）は小さめの 4x4。塗りの中央に 1 ドット空きを置いて「折れ感」を出す
    0xFF8,  // #########
    0x808,  // #.......#
    0x808,  // #.......#
    0x808,  // #.......#
    0x808,  // #.......#
    0x808,  // #.......#
    0x808,  // #.......#
    0x808,  // #.......#
    0x878,  // #....####  ← 折り目（フラップ上辺）
    0x850,  // #....#.#.  ← フラップ中央に空きドット
    0x860,  // #....##..
    0xFC0,  // ######...  ← 底辺は角の分だけ短い
};

#define BLINK_FRAMES NVL_CURSOR_BLINK   // 段落カーソル ▶ の点滅周期（共通定数）
#define PAGE_BLINK   NVL_CURSOR_BLINK   // ページ送りカーソル 📄 の点滅周期（共通定数）

// 句読点での読み「ため」（フレーム数）。
//   「。」= 必ず間を置く。「？」「、」= 自動では置かず、本文中の手動ウェイト | で指定する。
#define KUTEN_CODE    0x8142   // 。
#define PAUSE_COMMA   8       // 手動ウェイト | の小休止
#define PAUSE_PERIOD 16       // 。 の休止

static const char *nvlPage;   // 現在表示中の 1 ページ（呼び出し側が NVL_showPage で指定）
static void (*nvlFastForwardYield)(void);
static u8 nvlFastForwardFrameBudget = 4;
static void (*nvlBgmFadeHook)(u8 speed);   // [BGMFADE] 到達時に main.c が登録したフックを呼ぶ
static void (*nvlFadeOutHook)(u8 speed);   // [FADEOUT] 到達時に main.c が登録したフックを呼ぶ

static u8   nvlState;
static u16  nvlFrame;
static u16  nvlSpeed;         // 現在の 1 文字あたりフレーム数（[SLOW]/[/SLOW] で変化）
static u32  nvlInputAt;       // the frame the last input wait ended; fades are timed from it
static u16  nvlBlink;
static bool nvlMarkOn;        // カーソル/▼ の点滅状態
static bool nvlAdvanceBlocked;// SFX 再生中など、送り入力/アイコンを一時停止

static const char *nvlPos;    // 現在ページ内の読み取り位置
static const u16 *nvlShortCodes;  // NVL_setShortCodes: 1バイトの字の転送コード
static const u16 *nvlTokens;      // NVL_setTokens: 字の並びの表（転送の枠ごとの位置、0なら字）
static u16 nvlTokenFirstCode, nvlTokenFirst, nvlTokenLast;
static const char *nvlNameReturn; // 名前の展開中なら本文へ戻る位置
static char nvlNames[NVL_NAMES][NVL_NAME_BYTES + 1];
static u16  nvlPause;         // 句読点の小休止カウント（>0 の間は描画を進めない）
static u16  nvlWaitFrames;    // [WAIT n] のフレーム数（RV_WAITN 受領時にセット）
static u16  nvlLastCode;      // 直前に描画した全角コード（句読点判定用）
static s16  nvlLineY;         // 現在行の上端 Y（px）
static s16  nvlPenX;          // 現在のペン X（px, 可変幅）。行頭は NVL_X0
static bool nvlHung;          // 行末にぶら下げ済み（行頭禁則）か
static bool nvlBold;          // 現在の太字状態
#ifdef PORT_SOURCE_GLYPHS
volatile u16 port_text_clipped = 0;
volatile u16 port_text_max_y = 0;
static bool sourceRightEdge;
static u16 sourcePending;
static s16 sourceTextEndX, sourceTextEndY;
#endif
static bool nvlChoiceIndent;
static bool nvlSourceSegment;
static bool nvlEndAsPara;     // ページ末を行送りカーソルで待ち、送られたら ST_DONE にする
static bool nvlParaAtEnd;     // ST_PARA がページ終端待ちか
static s16  nvlCurX, nvlCurY; // 段落カーソル位置（px）

// 行頭禁則（行のあたまに置けない）: 。、，．・：；？！ ー―… 」』） 小書き仮名
#ifndef PORT_SOURCE_GLYPHS
static bool isHeadKinsoku(u16 code)
{
    switch (code)
    {
        case 0x8142: case 0x8141: case 0x8143: case 0x8144:
        case 0x8145: case 0x8146: case 0x8147:
        case 0x8148: case 0x8149:
        case 0x815B: case 0x815C: case 0x8163:
        case 0x8176: case 0x8178: case 0x8170:
        case 0x82C1: case 0x82E1: case 0x82E3: case 0x82E5:
        case 0x829F: case 0x82A1: case 0x82A3: case 0x82A5: case 0x82A7:
            return TRUE;
        default:
            return FALSE;
    }
}

// 行末禁則（行のおわりに置けない）: 「『（
static bool isTailKinsoku(u16 code)
{
    switch (code)
    {
        case 0x8175: case 0x8177: case 0x8169:
            return TRUE;
        default:
            return FALSE;
    }
}

#endif

// 可変幅: 全角 1 文字の送り幅（px）。グリフ幅 + 字間。未収録字は既定送り NVL_ADV。
static u16 glyphAdvance(u8 lead, u8 trail)
{
    u8 w = TFB_glyphWidth(lead, trail);
    return w ? (u16)(w + NVL_CHAR_GAP) : NVL_ADV;
}

static void showMark(const u16 *icon, s16 px, s16 py, bool on)
{
#ifdef PORT_SOURCE_GLYPHS
    // Native cursor glyphs are 16x16, including their shadow. Their source
    // rendering baseline is one pixel below the normal glyph transport box.
    if (py + 16 > 224 && sourceTextEndX + 16 <= 256) {
        // SFC $AC9E restores the pre-newline pen for a bottom-row page
        // wait. Clamping the next-line arrow to y208 overlaps row nine.
        px = sourceTextEndX;
        py = sourceTextEndY + 1;
        icon = ICON_PAGE;
    }
    if (px + 16 > 256 || py + 16 > 224) {
        px = NVL_X0;
        py = py + NVL_LINE_PITCH <= 208 ? py + NVL_LINE_PITCH : 208;
    }
    TFB_cursorGlyph(icon == ICON_PAGE ? 0x85FC : 0x85FB, px, py, on);
#else
    if (on)
        TFB_blitMono(icon, 12, px, py, FALSE);
    else
        // シャドウの残り防止に少し広めに消す。
        TFB_clearRect(px - 1, py - 1, NVL_ADV + 3, NVL_ADV + 3);
#endif
    nvlMarkOn = on;
}

// 📄 は左に本文があるときだけ少し離す。行頭に出すときは左端を保つ。1px 下げる。
#ifdef PORT_SOURCE_GLYPHS
static void showArrow(bool on)  { showMark(ICON_PAGE, nvlCurX, nvlCurY + 1, on); }
static void showCursor(bool on) { showMark(ICON_ARROW, nvlCurX, nvlCurY + 1, on); }
#else
static void showArrow(bool on)  { showMark(ICON_PAGE, nvlCurX + ((nvlCurX > NVL_X0) ? 2 : 0), nvlCurY + 1, on); }
static void showCursor(bool on) { showMark(ICON_ARROW, nvlCurX - 2, nvlCurY, on); }
#endif

static void enterWait(void)
{
    nvlState = ST_WAIT;
    nvlBlink = 0;
    // ページ送りアイコンは本文の末尾（最後の文字の直後）に置く。
    // 行があふれている（折り返し位置／ぶら下げ済み）なら次行頭へ。下端を超えるなら右余白へ。
    if (nvlPenX + NVL_ADV > NVL_RIGHT || nvlHung)
    {
        if (nvlLineY + NVL_LINE_PITCH + 13 <= NVL_BOTTOM)
        {
            nvlCurX = NVL_X0;
            nvlCurY = nvlLineY + NVL_LINE_PITCH;
        }
        else
        {
            nvlCurX = (nvlPenX > NVL_RIGHT) ? NVL_RIGHT : nvlPenX;
            nvlCurY = nvlLineY;
        }
    }
    else
    {
        nvlCurX = nvlPenX;
        nvlCurY = nvlLineY;
    }
    if (!nvlAdvanceBlocked)
        showArrow(TRUE);
}

static void enterPara(void)
{
    nvlParaAtEnd = FALSE;
    nvlState = ST_PARA;
    nvlBlink = 0;
    nvlCurX = nvlPenX;         // 段落区切り直後なので行頭（NVL_X0）
    nvlCurY = nvlLineY;
    if (!nvlAdvanceBlocked)
        showCursor(TRUE);
}

// 行の途中の [KEYWAIT]: 現在のペン位置に ▶ を点滅させ、ボタンで続きを表示。
static void enterMidWait(void)
{
    nvlState = ST_MIDWAIT;
    nvlBlink = 0;
    nvlCurX = nvlPenX;            // 停止位置（現在のペン）に ▶
    nvlCurY = nvlLineY;
    if (!nvlAdvanceBlocked)
        showCursor(TRUE);
}

static void resumeMidWait(void)
{
    nvlInputAt = vtimer;
    showCursor(FALSE);
    nvlFrame = 0;
    nvlPause = 0;
    nvlState = ST_TYPING;        // そのままペン位置から行の続きを表示
}

static void enterEndPara(void)
{
    nvlParaAtEnd = TRUE;
    nvlState = ST_PARA;
    nvlBlink = 0;
    // 継続ページの末尾。続きは TEXTCONT が次の行（段落送り）から始まるので、▶ も次行頭へ置く
    // （通常の段落区切りと同じ見た目。本文末尾の位置には出さない）。下端に収まらない時だけ末尾へ。
    if (nvlLineY + NVL_PARA_PITCH + 13 <= NVL_BOTTOM)
    {
        nvlCurX = NVL_X0;
        nvlCurY = nvlLineY + NVL_PARA_PITCH;
    }
    else
    {
        nvlCurX = (nvlPenX > NVL_RIGHT) ? NVL_RIGHT : nvlPenX;
        nvlCurY = nvlLineY;
    }
    if (!nvlAdvanceBlocked)
        showCursor(TRUE);
}

#ifdef PORT_SOURCE_GLYPHS
// The source page clear $00:AC7F waits with the page cursor at the pen, after
// the last glyph. A pen at or past x=0xF4 first moves to the next line
// ($00:AC02), which stays on the bottom row.
static void enterPageWait(void)
{
    nvlState = ST_WAIT;
    nvlBlink = 0;
    nvlCurX = nvlPenX;
    nvlCurY = nvlLineY;
    if (nvlCurX >= 0xF4)
    {
        nvlCurX = nvlChoiceIndent ? 32 : NVL_X0;
        if (nvlCurY + NVL_LINE_PITCH < 0xD0) nvlCurY += NVL_LINE_PITCH;
    }
    if (!nvlAdvanceBlocked)
        showArrow(TRUE);
}
#else
static void enterPageWait(void) { enterWait(); }
#endif

// 現在のペン位置 (nvlPenX, Y) にグリフを描く。本文域の下端を超えるなら描かない。
static void putGlyph(u8 lead, u8 trail)
{
#ifdef PORT_SOURCE_GLYPHS
    if (nvlLineY > port_text_max_y) port_text_max_y = nvlLineY;
    if (nvlLineY + 16 > NVL_BOTTOM) { port_text_clipped++; return; }
#else
    if (nvlLineY + 13 > NVL_BOTTOM) return;
#endif
    TFB_blitGlyph(lead, trail, nvlPenX, nvlLineY, nvlBold);
}

// 次の行へ。paragraph=TRUE は段落区切り（広い行間）、FALSE は折り返し。
static void newLine(bool paragraph)
{
    nvlLineY += paragraph ? NVL_PARA_PITCH : NVL_LINE_PITCH;
    nvlPenX = nvlChoiceIndent ? 32 : NVL_X0;
    nvlHung = FALSE;
#ifdef PORT_SOURCE_GLYPHS
    sourceRightEdge = FALSE;
#endif
}

#ifdef PORT_SOURCE_GLYPHS
// Mirror the source's normal/right-edge/deferred-opening layout states.
static void sourceDraw(u16 code)
{
    putGlyph(code >> 8, code & 255);
    nvlPenX += glyphAdvance(code >> 8, code & 255);
    sourceTextEndX = nvlPenX;
    sourceTextEndY = nvlLineY;
}

static void sourceGlyph(u16 code)
{
    u16 width = TFB_glyphWidth(code >> 8, code & 255);
    if (sourcePending) {
        u16 pw = TFB_glyphWidth(sourcePending >> 8, sourcePending & 255);
        sourceRightEdge = TRUE;
        if (nvlPenX + pw + width >= 244) newLine(FALSE);
        sourceDraw(sourcePending);
        sourcePending = 0;
        sourceDraw(code);
    } else if (!sourceRightEdge) {
        sourceRightEdge = nvlPenX + width >= 227;
        sourceDraw(code);
    } else {
        u8 category = TFB_glyphLayoutClass(code >> 8, code & 255);
        if (category == 1) sourcePending = code;
        else if (category == 0) { sourceDraw(code); nvlPenX = 246; }
        else {
            if (nvlPenX + width >= 244) newLine(FALSE);
            sourceDraw(code);
        }
    }
}
#endif

// 1 文字表示。RV_GLYPH=描画 / RV_PARA=段落区切り / RV_END=ページ終端。
static u8 revealOne(void)
{
    for (;;)
    {
        u8 c = (u8)*nvlPos;

        // Names are glyph runs in RAM; the page continues after the name's NUL.
        if (c == 0 && nvlNameReturn) { nvlPos = nvlNameReturn; nvlNameReturn = 0; continue; }
        if (c == NVL_NAME_0 || c == NVL_NAME_1 || (c >= NVL_NAME_2 && c <= NVL_NAME_4))
        {
            nvlNameReturn = nvlPos + 1;
            nvlPos = nvlNames[c <= NVL_NAME_1 ? c - NVL_NAME_0 : 2 + (c - NVL_NAME_2)];
            continue;
        }

#ifdef PORT_SOURCE_GLYPHS
        if (sourcePending && (c == 0 || c == 1 || c == '\n' || c == NVL_KEYWAIT || c == NVL_PAGEWAIT || c == NVL_CHOICEWAIT || c == NVL_PEN_X)) {
            if (c == 0 || c == NVL_KEYWAIT || c == NVL_PAGEWAIT) newLine(FALSE);
            sourceDraw(sourcePending);
            sourcePending = 0;
        }
#endif
        if (c == 0)
            return RV_END;

#ifdef PORT_SOURCE_GLYPHS
        // Source CR+LF has no input wait; 0x0B is input without CR+LF.
        if (c == 1) { nvlPos++; newLine(FALSE); continue; }
        if (c == NVL_PAGEWAIT) { nvlPos++; return RV_PAGE; }
        // The source yields $15EF frames after each glyph ($00:A373), across pages.
        if (c == NVL_GLYPH_DELAY) { nvlSpeed = (u8)nvlPos[1]; nvlPos += 2; continue; }
        // $1019: the pen moves on its line ($15E6); the right-edge state starts over there.
        if (c == NVL_PEN_X)
        {
            nvlPenX = (s16)((((u8)nvlPos[1] - 0x40) << 4) | ((u8)nvlPos[2] - 0x40));
            sourceRightEdge = FALSE;
            nvlPos += 3;
            continue;
        }
        // Before a choice the source waits with its pen at the choice label x ($00:A5D5).
        if (c == NVL_CHOICEWAIT) { nvlPos++; newLine(TRUE); nvlPenX = NVL_CHOICE_LABEL_X; return RV_KEYWAIT; }
#endif
        if (c == '\n')                    // 段落区切り → 停止（次段落の先頭へ）
        {
            nvlPos++;
            newLine(TRUE);
            return RV_PARA;
        }

        if (c == NVL_BOLD_ON)  { nvlBold = TRUE;  nvlPos++; continue; }
        if (c == NVL_BOLD_OFF) { nvlBold = FALSE; nvlPos++; continue; }
        if (c == NVL_SPD_SLOW) { nvlSpeed = NVL_SPEED_SLOW;     nvlPos++; continue; }
        if (c == NVL_SPD_NORM) { nvlSpeed = NVL_SPEED;          nvlPos++; continue; }
        if (c == NVL_SPD_VSLOW){ nvlSpeed = NVL_SPEED_VERYSLOW; nvlPos++; continue; }
        if (c == NVL_CENTER)                                  // [CENTER] 開始 Y を縦中央へ
        {
            if (nvlPenX == NVL_X0)        // 行頭でのみ有効（ページ先頭で開始位置を下げる）
            {
                nvlLineY = NVL_CENTER_Y;
                nvlCurY = nvlLineY;
            }
            nvlPos++;
            continue;
        }
        if (c == NVL_WAIT)     { nvlPos++; return RV_WAIT; }   // 既定の小ウェイト [WAIT] / |
        if (c == NVL_WAITN)                                   // 時間指定ウェイト [WAIT n]
        {
            nvlWaitFrames = (u8)nvlPos[1];                    // 直後のバイト = フレーム数
            nvlPos += 2;
            return RV_WAITN;
        }
        if (c == NVL_KEYWAIT)  { nvlPos++; return RV_KEYWAIT; }   // 行の途中で停止（▶ 点滅）
        if (c == NVL_BGMFADE)                                  // BGM フェード（行末用）
        {
            u8 sp = (u8)nvlPos[1]; nvlPos += 2;
            if (nvlBgmFadeHook) nvlBgmFadeHook(sp);
            continue;
        }
        if (c == NVL_FADEOUT)                                  // 画面フェード（行末用）
        {
            u8 sp = (u8)nvlPos[1]; nvlPos += 2;
            if (nvlFadeOutHook) nvlFadeOutHook(sp);
            continue;
        }

        // 全角先頭バイトと次のバイト、または表の1字を指す1バイト（NVL_setShortCodes）
        u8 size = c >= NVL_SHORT_FIRST && nvlShortCodes ? 1 : c >= 0x81 && c <= 0x9F ? 2 : 0;
        if (size)
        {
            u16 code = size == 1 ? nvlShortCodes[c - NVL_SHORT_FIRST] : ((u16)c << 8) | (u8)nvlPos[1];
            u8 lead = code >> 8, trail = code & 0xFF;

            // A run of glyphs (NVL_setTokens): read its glyphs in the table, then come back after it.
            if (nvlTokens && code >= nvlTokenFirstCode && !nvlNameReturn)
            {
                u16 slot = (u16)(lead - 0x81) * 188 + trail - (trail < 0x80 ? 0x40 : 0x41);
                u16 at = slot <= nvlTokenLast ? nvlTokens[slot - nvlTokenFirst] : 0;
                if (at)
                {
                    nvlNameReturn = nvlPos + size;
                    nvlPos = (const char *)nvlTokens + at;
                    continue;
                }
            }

#ifdef PORT_SOURCE_GLYPHS
            (void)lead;
            (void)trail;
            sourceGlyph(code);
            nvlPos += size;
            nvlLastCode = code;
            return RV_GLYPH;
#else
            u16 adv = glyphAdvance(lead, trail);
            if (nvlPenX + adv > NVL_RIGHT)
            {
                // 行に収まらない。行頭禁則文字は右余白へぶら下げ（1 行 1 回）。
                if (isHeadKinsoku(code) && !nvlHung)
                {
                    putGlyph(lead, trail);
                    nvlHung = TRUE;
                    nvlPenX += adv;
                    nvlPos += size;
                    nvlLastCode = code;
                    return RV_GLYPH;
                }
                newLine(FALSE);           // 折り返し
            }
            else if (isTailKinsoku(code) && nvlPenX + adv + NVL_ADV > NVL_RIGHT)
            {
                newLine(FALSE);           // 開き括弧を行末に残さず次行へ送る
            }

            // 行頭の全角スペースは描かない（禁則）。源文のインデントや折り返し・改行で
            // 行頭（nvlPenX==NVL_X0）に来た 　(0x8140) を無視し、ペンも進めない。
            if (code == 0x8140 && nvlPenX == NVL_X0)
            {
                nvlPos += size;
                continue;
            }

            putGlyph(lead, trail);
            nvlPenX += adv;
            nvlPos += size;
            nvlLastCode = code;
            return RV_GLYPH;
#endif
        }

        nvlPos++;                         // 想定外バイトはスキップ
    }
}

static u16 nvlNextTextY = 0xFFFF;
void NVL_setNextTextY(u16 y)
{
    nvlNextTextY = y < NVL_Y0 ? NVL_Y0 : y > NVL_BOTTOM - 16 ? NVL_BOTTOM - 16 : y;
}

static void startPage(bool clear)
{
    nvlChoiceIndent = FALSE;
    nvlSourceSegment = FALSE;
    nvlPos = nvlPage;
    nvlNameReturn = 0;
    nvlLineY = nvlNextTextY == 0xFFFF ? NVL_Y0 : nvlNextTextY;
    nvlNextTextY = 0xFFFF;
    nvlPenX = NVL_X0;
    nvlHung = FALSE;
#ifdef PORT_SOURCE_GLYPHS
    sourceRightEdge = FALSE;
    sourcePending = 0;
    sourceTextEndX = nvlPenX;
    sourceTextEndY = nvlLineY;
#endif
    nvlBold = FALSE;
    nvlEndAsPara = FALSE;
    nvlParaAtEnd = FALSE;
    if (clear) TFB_clear();
    nvlMarkOn = FALSE;
    nvlFrame = 0;
#ifndef PORT_SOURCE_GLYPHS
    nvlSpeed = NVL_SPEED;        // ページ開始時は通常速度（[SLOW] で低速へ）
#endif
    nvlPause = 0;
    nvlLastCode = 0;
    nvlState = ST_TYPING;
}

static void startPageToBeContinued(void)
{
    startPage(TRUE);
    nvlEndAsPara = TRUE;
}

static void continuePage(void)
{
    nvlSourceSegment = FALSE;
    nvlPos = nvlPage;
    nvlNameReturn = 0;
    if (nvlNextTextY != 0xFFFF)
    {
        nvlLineY = nvlNextTextY;
        nvlNextTextY = 0xFFFF;
        nvlPenX = NVL_X0;
        nvlHung = FALSE;
    }
    else if (nvlLineY < NVL_Y0)
    {
        nvlLineY = NVL_Y0;
        nvlPenX = NVL_X0;
        nvlHung = FALSE;
    }
#ifndef PORT_SOURCE_GLYPHS
    else
        newLine(TRUE);
#endif
    nvlBold = FALSE;
    nvlEndAsPara = FALSE;
    nvlParaAtEnd = FALSE;
    nvlMarkOn = FALSE;
    nvlFrame = 0;
#ifndef PORT_SOURCE_GLYPHS
    nvlSpeed = NVL_SPEED;
#endif
    nvlPause = 0;
    nvlLastCode = 0;
    nvlState = ST_TYPING;
}

void NVL_setName(u16 which, const char *transport)
{
    char *name = nvlNames[which < NVL_NAMES ? which : 0];
    u16 i = 0;
    // Whole two-byte glyphs only; the stored name never contains control bytes.
    while (i + 1 < NVL_NAME_BYTES + 1 && (u8)transport[i] >= 0x81 && transport[i + 1])
    {
        name[i] = transport[i];
        name[i + 1] = transport[i + 1];
        i += 2;
    }
    name[i] = 0;
}

const char *NVL_name(u16 which) { return nvlNames[which < NVL_NAMES ? which : 0]; }

void NVL_setShortCodes(const u16 *codes) { nvlShortCodes = codes; }

void NVL_setTokens(const u16 *table, u16 firstCode, u16 first, u16 last)
{
    nvlTokens = table;
    nvlTokenFirstCode = firstCode;
    nvlTokenFirst = first;
    nvlTokenLast = last;
}

void NVL_init(VDPPlane plane, u16 pal, u16 baseTile)
{
    TFB_init(plane, pal, baseTile);
    nvlState = ST_IDLE;
    nvlSpeed = NVL_SPEED;
}

// 指定した 1 ページの表示（タイプライタ）を開始する。スクリプトインタプリタ（main.c）が
// 命令列を解釈し、TEXT 命令ごとにこれを呼ぶ。
void NVL_showPage(const char *page)
{
    nvlPage = page;
    startPage(TRUE);
}

void NVL_showPageToBeContinued(const char *page)
{
    nvlPage = page;
    startPageToBeContinued();
}

void NVL_showPageContinue(const char *page)
{
    nvlPage = page;
    continuePage();
}

void NVL_showSourceSegment(const char *page, bool clear)
{
    nvlPage = page;
    if (clear) {
        startPage(TRUE);
        nvlSpeed = NVL_SPEED;
    } else continuePage();
    nvlSourceSegment = TRUE;
}

#ifdef PORT_SOURCE_GLYPHS
// Source cursor glyph and its position left of the A-E label (SFC x=7 for a label at x=16).
#define CHOICE_CURSOR_CODE 0x85FB
#define CHOICE_CURSOR_X    7
// The source draws the choice cursor at x 7, left of the MD's text area, and blinks it every 15
// frames: the MD shows it as a sprite (TFB_spriteCursor).
static bool choiceCursorOn;
void NVL_choiceCursorBlink(bool on)
{
    if (choiceCursorOn) TFB_spriteCursorBlink(on);
}

static void revealChoiceOption(const char *option, bool (*glyph)(void))
{
    nvlPenX = 16;
    nvlPos = option;
    nvlNameReturn = 0;
    revealOne(); // Native A-E label at x=16; body and wrapped rows at x=32.
    if (glyph) glyph();
    nvlPenX = 32;
    for (;;)
    {
        bool pending = sourcePending != 0;
        u8 result = revealOne();
        if (glyph && (result == RV_GLYPH || (result == RV_END && pending))) glyph();
        if (result == RV_END) break;
    }
}

static void (*choiceFrame)(bool typing);
static bool choiceTypingFrame(void)
{
    choiceFrame(TRUE);
    return TRUE;
}

// The options on screen, for moving the cursor (NVL_selectChoice).
#define CHOICE_MAX 5
static const char *const *choiceOptions;
static s16 choiceY[CHOICE_MAX], choiceBottom[CHOICE_MAX];   // each option's first line and the line after it
static u16 choiceSelected;

static void drawChoiceOption(u16 index, u16 ink)
{
    // Redraw an option in another ink: the layout repeats exactly, so only the glyph bodies
    // change; restore the pen for the page that follows.
    s16 lineY = nvlLineY, penX = nvlPenX, endX = sourceTextEndX, endY = sourceTextEndY;
    bool hung = nvlHung, rightEdge = sourceRightEdge;
    u16 lastCode = nvlLastCode;
    nvlChoiceIndent = TRUE;
    nvlLineY = choiceY[index];
    TFB_setInk(ink);
    revealChoiceOption(choiceOptions[index], 0);
    TFB_setInk(TFB_GLYPH_PAL_IDX);
    nvlLineY = lineY; nvlPenX = penX; sourceTextEndX = endX; sourceTextEndY = endY;
    nvlHung = hung; sourceRightEdge = rightEdge; nvlLastCode = lastCode;
    nvlChoiceIndent = FALSE;
}

void NVL_selectChoice(u16 index)
{
    // Recolor the two options' rows rather than draw their glyphs again (that takes about 17
    // frames); the cursor goes first so that its underlay keeps the colors it covers.
    if (index == choiceSelected || index >= CHOICE_MAX) return;
    TFB_cursor(0, 0, 0, FALSE);
    TFB_recolorRows(choiceY[choiceSelected], choiceBottom[choiceSelected] - choiceY[choiceSelected],
                    TFB_CHOICE_PAL_IDX, TFB_GLYPH_PAL_IDX);
    TFB_recolorRows(choiceY[index], choiceBottom[index] - choiceY[index], TFB_GLYPH_PAL_IDX, TFB_CHOICE_PAL_IDX);
    choiceSelected = index;
    TFB_spriteCursor(CHOICE_CURSOR_CODE, CHOICE_CURSOR_X, choiceY[index], TRUE); choiceCursorOn = TRUE;
}

void NVL_showFixedChoice(const char *const *options, const char *intro, u16 count, u16 selected,
                         bool restore, void (*nextFrame)(bool typing))
{
    if (restore || !*intro)
    {
        // The checkpoint restore or script clear has already cleared the canvas.
        nvlPage = intro;
        startPage(FALSE);
        while (revealOne() != RV_END) {}
    }
    // A choice wait leaves the pen at the label x on a fresh row.
    if (nvlPenX > NVL_CHOICE_LABEL_X) newLine(FALSE);
    nvlChoiceIndent = TRUE;
    choiceFrame = nextFrame;
    s16 selectedY = NVL_Y0;
    for (u16 i = 0; i < count; i++)
    {
        if (i && nvlLineY <= sourceTextEndY) newLine(FALSE);
        if (i == selected) selectedY = nvlLineY;
        if (i < CHOICE_MAX) choiceY[i] = nvlLineY;
        revealChoiceOption(options[i], choiceTypingFrame);
        // The line after the option's last glyph, not after the pen: an option whose text ends with
        // a break leaves the pen on the next option's line, and a band that far down turned the
        // option below it pink as well when the cursor came back up (2026-12-01, the user on
        // hardware). sourceTextEndY is where the last glyph went.
        if (i < CHOICE_MAX) choiceBottom[i] = sourceTextEndY + NVL_LINE_PITCH;
        // Source $00:986C inserts a 30-frame wait between options. The
        // input loop highlights the selected option on the third frame after the last glyph.
        u16 wait = i + 1 < count ? 30 : 2;
        while (wait--) nextFrame(FALSE);
    }
    // Like the source, draw the selected option again in its reserved color
    // and put the cursor left of its label.
    nvlChoiceIndent = FALSE;
    choiceOptions = options;
    choiceSelected = selected;
    choiceY[selected] = selectedY;
    drawChoiceOption(selected, TFB_CHOICE_PAL_IDX);
    TFB_spriteCursor(CHOICE_CURSOR_CODE, CHOICE_CURSOR_X, selectedY, TRUE); choiceCursorOn = TRUE;
    nvlState = ST_DONE;
}

void NVL_hideChoiceCursor(void)
{
    TFB_cursor(0, 0, 0, FALSE);
    if (choiceCursorOn) { TFB_spriteCursor(0, 0, 0, FALSE); choiceCursorOn = FALSE; }
}

// Engine services $23 and $27 ($00:A5BE and $00:A640): the source draws rows of its own that look
// exactly like a choice into the text already on the page - the label at x=16 and the row at x=32,
// `wait` frames after each one ($00:A6F0) - and then wanders the choice cursor over them without
// ever taking an answer. The rows are the ROM's (scripts/option_rows.py); only the pen moves here,
// so the page's text goes on below them (NVL_endSourceOptionRows).
void NVL_showSourceOptionRows(const char *const *rows, u16 count, u16 wait,
                              void (*nextFrame)(bool typing))
{
    nvlChoiceIndent = TRUE;
    choiceFrame = nextFrame;
    for (u16 i = 0; i < count; i++)
    {
        if (i) newLine(FALSE);
        if (i < CHOICE_MAX) choiceY[i] = nvlLineY;
        revealChoiceOption(rows[i], choiceTypingFrame);
        if (i < CHOICE_MAX) choiceBottom[i] = sourceTextEndY + NVL_LINE_PITCH;
        for (u16 f = 0; f < wait; f++) nextFrame(FALSE);
    }
    nvlChoiceIndent = FALSE;
    // The rows are not redrawn (only recoloured), so choiceOptions is left alone: the caller's array
    // is gone by the time a real choice reads it.
    // The first row is read like a chosen option from here on: $00:A540 turns its rows to the other
    // colour before every move of the cursor, and $00:A66E draws the cursor left of its label.
    choiceSelected = 0;
    TFB_recolorRows(choiceY[0], choiceBottom[0] - choiceY[0], TFB_GLYPH_PAL_IDX, TFB_CHOICE_PAL_IDX);
    TFB_spriteCursor(CHOICE_CURSOR_CODE, CHOICE_CURSOR_X, choiceY[0], TRUE); choiceCursorOn = TRUE;
}

void NVL_endSourceOptionRows(u16 count)
{
    NVL_hideChoiceCursor();
    TFB_recolorRows(choiceY[choiceSelected], choiceBottom[choiceSelected] - choiceY[choiceSelected],
                    TFB_CHOICE_PAL_IDX, TFB_GLYPH_PAL_IDX);
    // $00:A628 leaves the pen at the left margin on the line below the last row.
    nvlLineY = choiceY[count - 1] + NVL_LINE_PITCH;
    nvlPenX = NVL_X0;
    nvlCurX = nvlPenX;
    nvlCurY = nvlLineY;
    nvlHung = FALSE;
    sourceRightEdge = FALSE;
    sourceTextEndX = nvlPenX;
    sourceTextEndY = nvlLineY;
}
#endif

void NVL_setFastForwardYield(void (*hook)(void))
{
    nvlFastForwardYield = hook;
}

void NVL_setFastForwardFrameBudget(u8 glyphs)
{
    nvlFastForwardFrameBudget = glyphs;
}

void NVL_setBgmFadeHook(void (*hook)(u8))  { nvlBgmFadeHook = hook; }
void NVL_setFadeOutHook(void (*hook)(u8))  { nvlFadeOutHook = hook; }

static void advancePara(void);   // 後方定義（NVL_onInput の手前）
static void advancePage(void);

void NVL_update(void)
{
    switch (nvlState)
    {
        case ST_TYPING:
            if (TFB_isClearing()) break;  // 前のページを消し終えてから描く
            if (nvlPause > 0)             // 句読点の小休止中
            {
                nvlPause--;
                break;
            }
            if (++nvlFrame >= nvlSpeed)
            {
                nvlFrame = 0;
                u8 r = revealOne();
                if (r == RV_PARA)      enterPara();
                else if (r == RV_PAGE) enterPageWait();
                else if (r == RV_END)
                {
                    if (nvlSourceSegment) nvlState = ST_DONE;
                    else if (nvlEndAsPara) enterEndPara();
                    else              enterWait();
                }
                else if (r == RV_KEYWAIT) enterMidWait();                     // [KEYWAIT] 行途中で停止
                else if (r == RV_WAIT)  nvlPause = PAUSE_COMMA;                // [WAIT] / |
                else if (r == RV_WAITN) nvlPause = nvlWaitFrames;              // [WAIT n]
#ifndef PORT_SOURCE_GLYPHS
                else if (nvlLastCode == KUTEN_CODE)
                    nvlPause = PAUSE_PERIOD;   // 。は必ず 1 拍（？ は止めない）
#endif
            }
            break;

        case ST_MIDWAIT:
            if (nvlAdvanceBlocked)
            {
                if (nvlMarkOn)
                    showCursor(FALSE);
                nvlBlink = 0;
                break;
            }
            if (++nvlBlink >= BLINK_FRAMES)
            {
                nvlBlink = 0;
                showCursor(!nvlMarkOn);
            }
            break;

        case ST_PARA:
            if (nvlAdvanceBlocked)
            {
                if (nvlMarkOn)
                    showCursor(FALSE);
                nvlBlink = 0;
                break;
            }
            if (++nvlBlink >= BLINK_FRAMES)
            {
                nvlBlink = 0;
                showCursor(!nvlMarkOn);
            }
            break;

        case ST_WAIT:
            if (nvlAdvanceBlocked)
            {
                if (nvlMarkOn)
                    showArrow(FALSE);
                nvlBlink = 0;
                break;
            }
            if (++nvlBlink >= PAGE_BLINK)        // 控えめ＝ゆっくり点滅
            {
                nvlBlink = 0;
                showArrow(!nvlMarkOn);
            }
            break;

        default:
            break;
    }
}

void NVL_markInput(void) { nvlInputAt = vtimer; }
void NVL_markInputAt(u32 frame) { nvlInputAt = frame; }
u32 NVL_inputAt(void) { return nvlInputAt; }

// 段落送り: カーソルを消して次段落のタイプライタを再開。
static void advancePara(void)
{
    nvlInputAt = vtimer;
    showCursor(FALSE);
    if (nvlParaAtEnd)
    {
        nvlParaAtEnd = FALSE;
        nvlEndAsPara = FALSE;
        nvlState = ST_DONE;
        return;
    }
    nvlFrame = 0;
    nvlPause = 0;
    nvlState = ST_TYPING;
}

// ページ末送り: このページ終了（次は呼び出し側のインタプリタが決める）。
static void advancePage(void)
{
    nvlInputAt = vtimer;
    showArrow(FALSE);
    nvlState = ST_DONE;
}

void NVL_setAdvanceBlocked(bool blocked)
{
    if (nvlAdvanceBlocked == blocked)
        return;
    nvlAdvanceBlocked = blocked;
    nvlBlink = 0;
    if (blocked && nvlMarkOn)
    {
        if (nvlState == ST_PARA || nvlState == ST_MIDWAIT)
            showCursor(FALSE);
        else if (nvlState == ST_WAIT)
            showArrow(FALSE);
    }
    else if (!blocked && !nvlMarkOn)
    {
        if (nvlState == ST_PARA || nvlState == ST_MIDWAIT)
            showCursor(TRUE);
        else if (nvlState == ST_WAIT)
            showArrow(TRUE);
    }
}

void NVL_onInput(u16 pressed)
{
    if (nvlAdvanceBlocked)
        return;

    // 送りは A / B のみ。START は一時停止、上下はラベルジャンプ（呼び出し側で処理）。
    if (!(pressed & (BUTTON_A | BUTTON_B)))
        return;

    if (nvlState == ST_TYPING)
    {
        // 文字送り: 現在の段落の残りを一気に表示（ウェイトは無視）し、段落境界／ページ末尾で停止
        u8 r;
        u8 glyphs = 0;
        do
        {
            r = revealOne();
            if (r == RV_GLYPH && nvlFastForwardYield && ++glyphs >= nvlFastForwardFrameBudget)
            {
                glyphs = 0;
                nvlFastForwardYield();
            }
        }
        while (r == RV_GLYPH || r == RV_WAIT || r == RV_WAITN);
        nvlPause = 0;
        if (r == RV_PARA) enterPara();
        else if (r == RV_KEYWAIT) enterMidWait();   // 行途中の [KEYWAIT] で停止
        else if (r == RV_PAGE) enterPageWait();
        else if (nvlSourceSegment) nvlState = ST_DONE;
                    else if (nvlEndAsPara) enterEndPara();
        else              enterWait();
    }
    else if (nvlState == ST_PARA)
        advancePara();
    else if (nvlState == ST_MIDWAIT)
        resumeMidWait();
    else if (nvlState == ST_WAIT)
        advancePage();
}

// B 押しっぱなしの高速送り。1 フレームに進めるグリフ数を絞る。
//   タイプ中は数グリフだけ進めて ST_TYPING のまま返す（呼び出し側が毎フレーム呼ぶ）。
//   こうすると 1 フレームに積む glyph タイル DMA が少量に収まり、まとめて描くと
//   DMA キューがあふれて一部の文字が転送されない不具合を防げる。段落/ページ境界では
//   通常送りと同じく次へ進める。
void NVL_fastForward(void)
{
    if (nvlAdvanceBlocked)
        return;

    if (nvlState != ST_TYPING)
    {
        NVL_onInput(BUTTON_B);     // 段落/ページ境界は通常送りで次へ
        return;
    }

    if (TFB_isClearing())
        return;                    // 前のページを消し終えてから描く
    nvlPause = 0;                  // 句読点の小休止は無視して早送り
    u8 r;
    u8 n = 0;
    // The caller still runs NVL_update for cursor and timing, which can draw one more glyph.
    u8 limit = nvlFastForwardFrameBudget - 1;
    do
    {
        r = revealOne();
        if (r == RV_GLYPH)
            n++;
    }
    while ((r == RV_GLYPH || r == RV_WAIT || r == RV_WAITN) && n < limit);

    if (r == RV_PARA)
        enterPara();
    else if (r == RV_KEYWAIT)
        enterMidWait();          // 行途中の [KEYWAIT] は早送りでも停止
    else if (r == RV_PAGE)
        enterPageWait();
    else if (r == RV_END)
    {
        if (nvlSourceSegment) nvlState = ST_DONE;
                    else if (nvlEndAsPara) enterEndPara();
        else              enterWait();
    }
    // n 上限で抜けた場合は ST_TYPING のまま。次フレームで継続する。
}

// このページの表示が完了し、ユーザがページ末で送ったら TRUE。
bool NVL_isPageDone(void)
{
    return nvlState == ST_DONE;
}

bool NVL_isFullyTyped(void)
{
    return nvlState == ST_WAIT;     // ページ全体を表示しきった・次ページ待ち
}

// 現在の本文セグメントを表示しきった（タイプ完了した）瞬間か。
//   ページ末（ST_WAIT）に加え、継続ページ（ToBeContinued）の末尾段落（ST_PARA かつ paraAtEnd）も含む。
//   末尾コマンド（"本文:命令" の ONTYPED）を、その本文の末尾到達時点で発火させるのに使う。
bool NVL_isTextRevealed(void)
{
    return nvlState == ST_WAIT || (nvlState == ST_PARA && nvlParaAtEnd);
}
