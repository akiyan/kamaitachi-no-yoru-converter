# シナリオプログラム構造・移植仕様 v000

> 対応ROM: MD5 `efe8a1e8fbd0c05d1f515e2227e48d11`。  
> 命令単位の一次資料: `docs/scenario/disasm/scenario_engine_v000.asm`  
> 機械可読マップ: `docs/scenario/disasm/scenario_engine_map_v000.json`

## 1. 対象範囲

シナリオ固有の自己完結した中心部は bank `$00` の **`$9533–$B51B`**（8169 byte）。
次の `$B51C` からはサウンドドライバ初期化へ移る。中心部には以下が含まれる。

1. シナリオビットストリームのHuffmanデコード
2. 制御コード引数と埋め込みポインタの読み取り
3. ページ単位の先読みバッファ構築
4. 5パスのテキストフロー処理
5. 選択肢の構築・入力・分岐
6. 文字幅計測・改行・名前・句読点展開
7. 背景・効果音・画面効果のディスパッチ
8. ページ履歴と非同期効果の追跡

ゲーム全体のサービス呼出しは `BRK #sig` / `COP #sig` という独自ABIを使う。これらの実体は
中心部の外（BRK表 `$01:82DF`、共通ハンドラ `$00:8185`、エンジンサブコマンド
`$04:9828` → `$01:8AB5`）にある。BRK表の値は `RTL` 用の「入口-1」であり、
たとえば表値 `$04:9827` の実入口は `$04:9828`。逆アセンブルでは通常命令と区別して
`BRKCALL` / `COPCALL` と表記する。

`COP #n` は直後の `n+1` byteをスタックへ複写するため、命令を含むレコード総長は `n+3` byte。
`BRK #$1C` は直後1 byteをサブコマンド番号として消費する。`BRK #$00/#$01/#$02` は
共通コルーチン・スケジューラへ入り、後続レコードに応じて復帰PCを変更する可変長ABIである。
同じbyte列へ別入口から分岐する重なりコードもあるため、移植版ではこれらを通常の65816命令列へ
平坦化せず、`yield/schedule` イベントとして扱う。

## 2. 実行パイプライン

```mermaid
flowchart TD
  S["script pointer $08/$0A + bitbuf $0B"] --> H["$9B06 read_huffman_token"]
  H --> B["$9B46 append to $0500 ring buffer"]
  B --> C{"token >= $1000?"}
  C -- no --> H
  C -- yes --> A["$9A81 read arguments"]
  A --> F["$9CED five-pass flow dispatch"]
  F --> W{"arg byte1 bit7 boundary?"}
  W -- no --> H
  W -- yes --> P["page/display batch complete"]
  P --> R["$9559 prepass and render/effect handlers"]
  R --> S
```

移植時には、ROMの65816制御フローをそのまま模倣する必要はない。次の6モジュールへ分ければよい。

| 移植モジュール | ROM実装 | 入出力 |
|---|---|---|
| `BitReader` | `$9A4A`, `$9B06` | `(bank,addr,bitbuf)` → token |
| `ArgumentDecoder` | `$9A81–$9C46` | token → 値引数/分岐先 |
| `BatchDecoder` | `$9A06` | stream → `$0500`相当のevent列 |
| `FlowVM` | `$9CED–$9F99` | event列 + game state → 次PC/描画event |
| `LayoutRenderer` | `$A033–$AECE` | glyph/event → 行・ページ・選択肢UI |
| `EffectAdapter` | `$A2B8`, `$A9BF–$B495` | effect id/args → host側 audio/visual API |

## 3. スクリプト形式

### 3.1 トークン

- `< 0x1000`: グリフコード。文字コードとフォントコードは同一。
- `0x1000–0x1061`: 制御コード。`idx = token & 0x0FFF`。
- Huffman木: bank `$01`、right=`$8B6E`、left=`$9952`、root byte offset=`$0DE2`。
- ビット順: LSB-first。

### 3.2 制御コード記述子

`$01:A901 + idx*4` の4 byte。

| byte | 意味 |
|---|---|
| 0 | 効果ハンドラID。0/1は選択肢特殊形式 |
| 1 | bit0–1=引数数、bit2+i=引数型（0: Huffman値、1: 生ポインタ）、bit7=表示同期境界 |
| 2 | レイアウト/測定パス用属性 |
| 3 | 5本のテキストフロー表のindex |

通常制御は `count = byte1 & 3` 個を読む。選択肢は `N=(byte1&3)+2` とし、
`N+1` 個のHuffman値の後に `N` 本の埋め込みポインタを読む。

### 3.3 埋め込みポインタ

現在のビット位置から24 bitをLSB-firstで読む。下位3 bitが飛び先のビット位置、残りが
スクリプト基底に対する圧縮ポインタ。実装の正本は `$9BBE/$9C18/$9A4A` であり、
Python側は `tools/cpu65816.py` でこの3ルーチンを実行して完全一致させている。

## 4. VM状態

### 4.1 direct page

| DP | 型 | 用途 |
|---|---:|---|
| `$08/$09` | u16 | 次に読むscript CPU offset |
| `$0A` | u8 | script bank |
| `$0B/$0C` | u16 | sentinel付きHuffman bit buffer |
| `$0D` | u16 | 現在token / 作業値 |
| `$0E/$0F` | u16 | ポインタ解決の上位作業値 |
| `$13–$18` | 3×u16 | フロー制御引数の一時領域 |
| `$1D` | u16 | `$0500`実行カーソル |
| `$1F` | u16 | `$0500`読取/復帰カーソル |
| `$23` | u16 | 選択肢関連の終端/数 |
| `$24` | u16 | 選択中option |
| `$30…` | 複数 | 選択肢の解決済み飛び先 |
| `$41` | u16 | ページ履歴ring位置 |
| `$43` | u16 | 選択肢/履歴状態 |

### 4.2 WRAM

| WRAM | 用途 |
|---|---|
| `$0500–$08FF` | 1 token=2 byteのring/display buffer |
| `$0700…` | script位置・bitbuf・表示状態を持つページ履歴 |
| `$15B7` / `$15C3` | 主人公名 / ヒロイン名 |
| `$15D3` | ページ/描画処理状態 |
| `$15D6,$15D8…` | 効果引数 |
| `$15E6/$15E7` | テキストカーソルX/Y |
| `$15E8` | レイアウト探索中の改行位置 |
| `$15EF` | 表示遅延 |
| `$1656` | 名前展開作業バッファ（最大12 byte） |
| `$0B94–$0B9E` | 非同期音/効果の追跡slot |

## 5. ディスパッチ表

| 表 | 要素数 | selector | 用途 |
|---|---:|---|---|
| `$958E` | 0x46 | descriptor byte0 | 先読み/前処理 |
| `$96FF` | 0x2F | glyph class | 文字種別処理 |
| `$9D39/$9D59/$9D79/$9D99/$9DB9` | 各0x10 | descriptor byte3 | 5パスのフロー実行 |
| `$A0DD` | 5 | layout state | レイアウト処理 |
| `$A905` | 4 | text state bitfield | レイアウト後処理 |
| `$B490`（論理基底） | ID 0x03–0x45 | descriptor byte0 | 効果ハンドラ。実ポインタ列は`$B496–$B51B` |

`$B490` のID 0–2相当wordは直前のコードと重なり、呼ばれない。`$A2C2` はbyte0を2倍し、
`JSR ($B490,X)` する。実際のポインタ列はID 3から始まり、使用最大IDは0x45。

## 6. ホストAPIへ切り離す境界

移植版はBRK/COPを再現せず、以下の抽象APIへ置換する。

```text
GameState.compare(flag_id, relation) -> bool
GameState.mark_page(script_position, cursor, effect_state)
GameState.commit_choice(choice_id, option)
Renderer.draw_glyph(code, x, y)
Renderer.clear_page()
Renderer.set_cursor(x, y)
Renderer.present_and_wait(policy)
Effects.background(command, args)
Effects.sound(sound_id, sync_policy)
Effects.visual(command, args)
Scheduler.wait_frames(n)
```

分岐のcarry依存は `compare()` のboolへ、`$0500` ringは可変長event vectorへ置換できる。
ただし「制御コード引数を読み終えた時点のstream位置」と「分岐先のbit位置」は保存しなければならない。

## 7. v000の完全性と残件

- ROM `$9533–$B51B` の全8169 byteはlistingに順番どおり収録され、テーブルを命令として誤読しない。
- 65816 opcodeは256種すべて定義済み。
- 命令、COP/BRKマクロ、ポインタ表、区切りデータとして全8169 byteを分類済み（100%）。
- M/X幅の競合は0件。各命令には到達時の`m8/m16`・`x8/x16`を記録した。
- BRK共通スケジューラの可変長レコードと重なりコードは、単一の直線的な命令列としては表現できない。
  listingはbyte-exactな一次台帳、JSONは入口・表・被覆検証用、移植仕様は本書を正本とする。
- new game開始点3本の表は未特定。既知冒頭 `$05:FE79.7` の単純な絶対21+3bit値
  `CF F3 2F` はROM中2箇所に現れるが、いずれも圧縮本文内の偶然一致だった。

残件は中心部の逆アセンブルではなく、外部サービスの深掘りである。`$01:8AB5` の46本の
サブコマンド意味名、開始点選択3本、SRAMフラグ割当を順次ホストAPI仕様へ落とす。
