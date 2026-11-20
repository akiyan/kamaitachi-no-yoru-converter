# シナリオ演出・音声制御 移植仕様 v000

> **2026-08 実行観測追補:** picture-effect 83/83の実ROM自動実行・画面命名・PPU時系列は
> `docs/scenario_presentation_runtime_v000.md` と
> `docs/scenario/disasm/presentation_observations_v000.json` を正本とする。

> **2026-08 音声実行観測追補:** 無改変ROMのCPU→SPC→DSP時系列と、番号付き部分範囲の
> 制御実験は`docs/scenario_audio_runtime_v000.md`、
> `docs/scenario/disasm/audio_runtime_observations_v000.json`を正本とする。

> 現在のROMの65816/SPC700実コードだけを根拠に再構成した仕様。弟切草の制御番号は転用しない。  
> 全トークン・全効果IDの正本: `docs/scenario/disasm/scenario_effects_v000.json`  
> 全195音源レコードの分岐一覧: `docs/scenario/disasm/audio_sequence_flow_v000.json`
> 描画キュー・フェード・PPUレイヤABI: `docs/scenario/disasm/visual_effect_queue_v000.json`
> シナリオ→CPU→SPC音声ABI: `docs/scenario/disasm/audio_command_abi_v000.json`
> 全到達音声命令: `docs/scenario/disasm/audio_scenario_usage_v000.json`
> palette override・32補間mode: `docs/scenario/disasm/palette_effects_v000.json`

## 1. 到達点と重要な訂正

- `$01:A901` の98トークンと、効果ID `$03–$45` の67ハンドラを全件対応付けた。
- 旧表の `$1027=SFX fade-out`、`$1034=SFX play`、`$1035=SFX fade-in`、
  `$1036=SFX stop` は誤り。4つとも画像／背景リソース系である。
- `$1042` もBG命令ではなく、CPU音声コマンド `$09` を発行する。
- 画面演出の「表示同期」は見た目のフェード種別ではなく、descriptor byte1 bit7で決まる。
- 音源の部分反復は、シーケンス範囲の分岐とBRR波形ループの二層に分かれる。

## 2. 演出ディスパッチABI

シナリオ側は `$00:A2C2` から `JSR ($B490 + effect_id*2)` を行う。

| 項目 | 形式 |
|---|---|
| token | `$1000–$1061` |
| descriptor | `$01:A901 + (token-$1000)*4` |
| byte0 | effect ID、またはchoice/flow用特殊値 `$00/$01/$63` |
| byte1 bits 0–1 | 引数数（0–3） |
| byte1 bits 2–4 | 各引数の型。0=Huffman値、1=埋込ポインタ |
| byte1 bit7 | 表示同期境界。実行後に先読みを止めてページを確定 |
| handler table | 論理基底 `$00:B490`、実エントリID `$03–$45` |

このため移植版では「命令名」だけでなく、descriptor 4バイト、引数列、bit7境界をそのまま保持する。

## 3. BG・画像リソース操作

### 3.1 背景画像の実体

- 背景レコード表は `$25:8000`。1件9バイトでpalette/tilemap/tilesetの24bitポインタ3本。
- `$02:8D47` が `id*9` でこの表を読む。
- `$02:80A6` は別のgraphics-resource表 `$4B:8000` を使うローダであり、
  `$25:8000` の背景レコード表と同一ではない。
- 現在画像の所有maskは `$1684`。`$00:B0C4` はmaskを外し、`$02:8259`でリソースを解放する。

### 3.2 単一IDのload/free系列

| token | handler | 実resource ID | 下位処理 | 確定した構造 |
|---|---|---:|---|---|
| `$1031` | `$B098` | arg | `$02:8C64` | 現在画像解放→argをload |
| `$1032` | `$B095` | arg+`$0100` | `$02:8C64` | 上位ID page 1をload |
| `$1033` | `$B092` | arg+`$0200` | `$02:8C64` | 上位ID page 2をload |
| `$1034` | `$B0A6` | arg | `$02:8C84` | argの既存resource slotをfree予約 |
| `$1035` | `$B0A3` | arg+`$0100` | `$02:8C84` | 上位ID page 1をfree予約 |
| `$1036` | `$B0A0` | arg+`$0200` | `$02:8C84` | 上位ID page 2をfree予約 |

`$15D7`は独立変数ではなく、16bit第1引数`$15D6`の上位byteである。M=16の
`INC $15D7`はargへ`$0100`を加える重なり書込みになる。`$02:80A6`はこの値を3倍して
`$4B:8000`を索引するため、これはフェード／ミラーmodeではなくresource ID pageの選択である。

### 3.3 2引数のload/free系列

| token | handler | 実第2 resource ID | 下位処理 | 確定した構造 |
|---|---|---:|---|---|
| `$102B` | `$B0B1` | arg2 | `$02:8CA0` | 現在画像解放、bit14を立てて`(arg1,arg2)`をload |
| `$102D` | `$B0AE` | arg2+`$0100` | `$02:8CA0` | 上位ID page 1をload |
| `$102F` | `$B0AB` | arg2+`$0200` | `$02:8CA0` | 上位ID page 2をload |
| `$102C` | `$B0BF` | arg2 | `$02:8CCF` | arg2 resource解放→arg1を適用 |
| `$102E` | `$B0BC` | arg2+`$0100` | `$02:8CCF` | 上位ID page 1を解放→arg1を適用 |
| `$1030` | `$B0B9` | arg2+`$0200` | `$02:8CCF` | 上位ID page 2を解放→arg1を適用 |

同様に`$15D9`は16bit第2引数`$15D8`の上位byteである。

旧表の「テキスト面フェード」「雨／車／振動」という名称はコードから裏付けられないので撤回する。

### 3.4 背景遷移系列

| token | handler | 引数 | 処理 |
|---|---|---|---|
| `$1027` | `$B0D9` | 2値 | `$091C.2`待ち→現在BG解放→2引数を遷移パラメータ化→`$02:8986`→`$01:D24D`→完了待ち |
| `$1029` | `$B133` | 2値 | 上記の派生。第1引数を+1して遷移を開始 |
| `$1028` | `$B186` | 1値 | `$091C.7`を用いる別遷移。完了通知`$15F4`後に現在BGを解放 |
| `$102A` | `$B1D6` | 1値 | 第1引数bit8を立てて`$B186`へ入る |

`$1027/$1029` はdescriptor bit7が立つのでシナリオ表示も同期する。`$1028/$102A`は
ハンドラ内部で完了を待つがdescriptor bit7は立たない。この二種類の待機を移植時に混同しない。

#### フェード方向と実装

- `$1028/$102A` → 描画キューcommand `$0C` → `$01:D085` → `$01:D2D8` は
  **現在BGのフェードアウト（黒へ）**。
- `$1027/$1029` → 描画キューcommand `$0E` → `$01:CEB0` → 新BGロード →
  `$01:D2EC` は **新BGのフェードイン（黒から）**。
- 色はSNES CGRAMの15bit BGR（各5bit）。現在／目標パレット256色を退避し、各色の
  B/G/R成分から共通thresholdを引いた `max(component-threshold, 0)` を毎段階書き戻す。
  フェードアウトはthresholdを増加、フェードインは最大値から減少させる。
- したがって通常のBGフェードはPPU `$2100 INIDISP` の輝度nibbleを増減する方式ではない。
  `$7E:1810`から`$2100`へのNMI書込み自体は存在するが、シナリオBG遷移はパレット補間を使う。
- `$1028/$102A`の引数、および`$1027/$1029`の第1引数はパレット更新のstep選択値。
  `$1027/$1029`の第2引数はBG ID。`$1029`はstep値を+1、`$102A`はbit8を付ける派生である。

描画キューは`$01:D24D`が投入、`$01:CD4E`が消費する4件リングで、commandは偶数
`$00–$0E`。BG以外にもresource待機、overlay転送、renderer state反映が同じキューを使う。

### 3.5 BG表示ON/OFFとオーバーレイ

- `$7E:0377/$7E:0378`はPPU `$212C TM/$212D TS`の正確なシャドウであり、
  主画面／副画面に出すレイヤをbit単位（BG1/BG2/BG3/BG4/OBJ）で指定する。
  `$00:8370–$00:8379`が両wordをPPUへ書く。
- `$B1DE/$B1ED/$B1FC` は `$0377` bit2をset/clear/assignし、`BRK #$09`で更新を予約する。
  正確には **主画面BG3のON/OFF／BG3のみ表示** であり、「全背景のON/OFF」ではない。
- 通常のシナリオ効果表からこの3入口への直接対応はない。ページ提示 `$B3DE` も
  `$0377.2`を立てるので、このBG3はシナリオ本文／ページ合成にも使われる。
- 写真BGの切替ではcommand `$0E`がBGレコードのlayer maskを`$0377`から一旦外し、
  ロード後に再び立てる。フェードアウトcommand `$0C`完了時にも不要レイヤをTM/TSから外す。
- `$1037`→`$B240` はresource slotを待ち、tile属性へ`$2020`をORし、tilemapを転送して
  `$166E/$1670/$0377`を更新する。背景写真の切替とは別のtilemap/sprite overlay命令である。
- `$103C/$103D/$103E`は引数を`$1F`で飽和し、palette override `$1613`の
  青bits 10–14／緑bits 5–9／赤bits 0–4を個別に設定する。bit15がoverride有効flag。
- `$1015`も同じ青component handler `$B405`を呼ぶが引数を持たないため、現在の`$15D6`を
  再利用する。進行状態checkpointではない。
- `$103F`は**palette morph（現在色→目標色の補間）**。引数low 5bitで32 modeを選び、
  `$15F2.2`を立てる。worker `$01:D1A5–$D24C`は現在palette `$7E:5904`と目標palette
  `$7E:5704`の各B/G/R成分差を求め、`$5F:E19A + mode*64`のsigned delta表で
  `$7E:0100`へ次段階を生成する。対象はCGRAM entry 16–127。
- mode `$00`は変化なし、`$1F`は差分全量を加える1-step snap。その間は差分の一部を進める。
  全32×64 deltaは`palette_effects_v000.json`へ収録した。
- これは`$1027–$102A`の黒threshold式BG fadeとは別の、任意色間補間エフェクトである。

## 4. 音声コマンド経路

### 4.1 シナリオからCPU音声dispatcherまで

音声ハンドラはDP上にcommand recordを作り、`$00:E909`へ渡す。`$00:E909`は
`$01:83FE[command]`で引数準備法を選び、command `$00–$12`を19本のCPUハンドラへdispatchする。

| scenario token | 65816 handler | CPU command | 判明している形 |
|---|---|---:|---|
| `$1041` | `$AF26` | `$04`→APU `$0C` | `$BBCB[id]&$7FFF`を標準再生経路へ。`$A9F7`で追跡方針を適用 |
| `$1042` | `$AF44` | `$09`→APU `$02` | idを変換し、現在音を即時停止する解除側 |
| `$1043` | `$AF62` | `$05`→APU `$03` | `(rate, sound)`。音量0で開始し、`rate`で`$80`までフェードイン |
| `$1044` | `$AF85` | `$0A`→APU `$04` | `(rate, sound)`。負方向rampで0までフェードアウト後、音源を停止 |
| `$1049/$104A` | `$AFC0/$AFA8` | `$06`→APU `$0D` | `(volume, pan, sound)`で開始／更新。前者のみ追跡も更新 |
| `$1040` | `$AFDD` | `$08`→APU `$05` | `(control program)`。現`$15D8`の音源へ部分範囲selector等を適用 |
| `$1047` | `$AFDD` | `$08`→APU `$05` | `(control program, sound)`。明示音源へ適用 |
| `$1048` | `$B008` | `$04` | `(control program, sound)`を明示して標準再生 |
| `$1045` | `$B02B` | `$04` | 音源表値へbit15を強制 |
| `$1046` | `$B049` | `$0D` | 1音源ID |
| `$104E/$104F/$104D` | `$B062/$B07B/$B086` | `$01/$02/$03` | 単一ID／引数なし制御 |

CPU側では最終的に`$00:B950`へ入り、32件リングへcommandと最大3引数をenqueueする。

```text
commands  $7E:1E10..1E2F
arg0      $7E:1E30..1E4F
arg1      $7E:1E50..1E6F
arg2      $7E:1E70..1E8F
write/read index = $1EA6/$1EA8
```

CPU command `$04/$05/$07` は再生開始系列、`$09/$0A`は現在音の停止／遷移系列である。

### 4.2 論理音源word `$01:BBCB`

248件のwordは単なるID変換ではなく、標準再生に必要な3フィールドをpackする。

```text
bit  0..7  = SPC音源レコードID（ROM側の195シーケンスのいずれか）
bit 8..14  = 再生直後に適用するsound control program ID
bit    15  = シナリオ側の完了同期／追跡方針（$00:A9F7が使用）
```

したがってBGMとSEは別APIではなく、同じ「音源レコード＋control program」として再生される。
`$1041`は表にpack済みのcontrol IDを使い、`$1048`は第1引数でそれを明示的に置換する。
`$1040`は1引数しか消費せず、直前から保持された`$15D8`を対象音源として再利用する。
`$1047`は第2引数で対象音源も明示する。

### 4.3 フェードの正確な状態と速度

SPC側では音源slotごとに、signed rate `$03D7`、端数accumulator `$03DF`、現在音量scalar
`$03A7`（`$00–$80`）を持つ。このscalarは`$1D82–$1D91`で左右DSP voice volumeへ乗算される。

- `$1043 (rate,sound)`：scalarを0にして正rateを設定し、`$80`まで上げる。
- `$1044 (rate,sound)`：rateを二の補数で負にし、0到達時に`$25CE`で音源を停止する。
- 通常rateの1 sound-step当たり変化量は `abs(rate)/32`。全幅は約
  `4096/abs(rate)` sound-step。
- `abs(rate)==$7F`だけは16/stepの高速指定で、全幅8 step。
- sound-step周波数は音源レコードのtempo byteに依存し `0.8*tempo Hz`。
  これはSPC Timer0=`200 Hz`、累算閾値=`$FA`から得られるため、「rate=フレーム数」ではない。

### 4.4 `$1049/$104A` の音量・パン

CPUは2回のmailbox handshakeを行う。第1packetでAPU command `$0D`と音源ID、第2packetで
volumeとpanを送る。APU `$0ECA→$1162`は対象音源slotに属する全channelを更新する。

- 第1引数volume → channel DP `$29+X`。初期値`$80`で、DSP左右音量へ乗算される。
  command `$0D`では`$7F`が「変更なし」の番兵値。
- 第2引数pan → channel DP `$3C+X`。signed 8bit、0が中央で、符号に応じて片側を減衰する。
  絶対値は`$7F`で飽和し、`$80`は「変更なし」の番兵値。
- 第3引数sound → `$BBCB`経由のSPC音源レコードID。

`$1049`と`$104A`の可聴処理は同じで、前者だけがシナリオ側の音源追跡を更新する。

### 4.5 シーケンスmarker取得 `$1046`

シーケンスbyte `$E1`は引数なしで、所属音源slotの`$03EF`をmodulo `$80`でincrementする。
`$1046 (sound)`はAPU command `$09`でそのcounterを読み出して0へclearし、CPU側はmailbox完了まで待つ。
これは波形／範囲loopそのものではなく、シーケンス内の時点をCPUシナリオへ通知するmarker機構である。

### 4.6 音源ID変換と同期

`$01:BBCB`は248件のword表で、bit15が追跡方針、下位15bitが実SPC音源番号。
`$1041`は`SEC; JSL $A9F7`、`$1042`は`CLC; JSL $A9F7`を通る。
これはdescriptor byte1 bit7の「表示同期境界」とは別機構である。

## 5. 部分範囲ループ

### 5.1 シーケンス範囲

SPC700のイベント解釈器は `$17FB/$1809`、command表は`$08C5`。

| byte | handler | 正確な意味 |
|---|---|---|
| `$EA rel16` | `$1A48` | 無条件相対jump。後方なら任意範囲を反復 |
| `$E0 rel16,selector` | `$195F` | `group=$02A3+channel`を経て`selector == ($03F7[group]&$7F)`のときだけ相対branch。回数loopではない |
| `$F8 rel16` | `$1BF4` | 相対call。復帰先stackは最大6段 |
| `$F9` | `$1C36` | return |
| `$FF` | event reader | stack空ならchannel終了、stackありならreturn |

`$03F7`はAPU mailbox command `$05`のcontrol-program内opcode `$05`（`$2400–$240A`）で
設定される。E0実行後はbit7をラッチし、
tick後処理`$1769–$1775`がbit7付き値を0へ戻す。したがってE0の第3引数を「ループ回数」として
減算する実装は互換性がない。

scenario `$1040/$1047`はこのcontrol-programを選ぶ命令である。ARAM `$0931`には39本の
program pointerがあり、control ID `$00–$14`は全てちょうど
`[opcode $05, selector $00–$14, terminator $FF]`。つまりシナリオからSE/BGM内の
番号付き部分範囲を直接選択できる。残るID `$15–$26`はecho、DSP、ramp等のprogram。
全デコードは`docs/scenario/disasm/sound_control_programs_v000.json`に収録した。

全195レコードの保守的CFG走査結果は次の通り。

| command | 到達件数 | 後方edge |
|---|---:|---:|
| EA | 426 | 423 |
| E0 | 204 | 0 |
| F8 | 1202 | 727 |
| F9 | 502 | – |

95レコードに後方EAが存在する。部分範囲の反復位置・長さ・channelはJSONに全件収録した。

### 5.2 BRR波形ループ

BRR側のloopは、sample directoryのstart/loop addressとBRR終端blockのEND/LOOP flagで決まる。
これはEA/E0/F8/F9によるシーケンス範囲制御とは独立である。移植版では次の二種類を別データにする。

```text
SequenceLoop { sequence_id, channel, command_offset, target_offset, selector? }
SampleLoop   { sample_id, start_aram, loop_aram, end_block, brr_loop_flag }
```

## 6. 汎用画面サービス `$103A/$103B`

### 6.1 `$103B`: 47本の即時engine service

`$00:8DBE`は`$15D6`を16-bit indexとして`$00:8DD3`の**47 pointer（ID `$00–$2E`）**を
直接dispatchする。従来の46本という数は末尾pointer `$902E`を表外コードと誤認したもので、
実シナリオの初期化済み4 cursorから全分岐をBFSすると`$103B $002E`への到達も確認できる。

主要な画面系serviceは次の通り。

| ID | handler | 機能 |
|---:|---|---|
| `$01` | `$00:8E84` | 描画queue command `$00`, parameter `$0003` |
| `$07` | `$00:8EFC` | presentation pending `$15F2.0`をset |
| `$11` | `$00:9080` | layer状態を退避し、PPU `TM` shadow `$0377.1`をset（BG2 main-screen ON） |
| `$12` | `$00:909B` | layer状態を復元し、`$0377.1`をclear（BG2 main-screen OFF） |
| `$23` | `$00:90EA` | 選択肢行の描画 |
| `$27` | `$00:90EF` | 選択カーソルの描画 |
| `$2C` | `$00:90BC` | BG2 tile状態退避、`$091A.2` set |
| `$2D` | `$00:90D3` | BG2 tile状態復元、`$091A.2` clear |

このため、シナリオからのBG表示ON/OFFは一種類ではない。`$B1DE/$B1ED/$B1FC`の
BG3 helperに加え、通常シナリオでは`$103B $0011/$0012`がBG2表示を切り替える。
残りにはプロフィール／名前入力、選択肢、route state、launcher切替が含まれる。
全47件のcallee、alias、到達回数は
`docs/scenario/disasm/presentation_commands_v000.json`に収録した。

### 6.2 `$103A`: 83本のpicture-effect command

`$103A value`はvalueをmailbox `$7E:1C84`へ書き、async slotを登録する。bank `$03`のdriver
`$03:BB08`は値が`$53`以上なら0へclampし、実行中bit15を立ててから、`$03:BB50`経由で
`$03:BB53`の**83 pointer（ID `$00–$52`）**へdispatchする。

実シナリオの全分岐で803命令、60種類のIDが到達した。全83件について次を機械抽出済み。

- handler addressと同一handler alias
- シナリオ到達回数
- primary CFGの直接callee
- WRAM／PPU shadow書込先
- BRK/COP inline service
- immediate parameterと構造分類

完全逆アセンブルは`presentation_commands_v000.asm`（7,378命令、17,628 byte、width conflict 0）。
画面上の俗称を推測して固定せず、移植ではID、callee、副作用を正本とする。

## 7. 残る照合作業

形式・dispatch・同期・PPU shadow・副作用は保存／再生可能な形で確定した。残るのは83個の
picture-effectについて、実画面を録画して「揺れ」「ワイプ」等の人間向け演出名を付与する作業で、
バイナリ形式や移植ABIの未解決点ではない。
