# シナリオ音声演出・実行観測 v000

シナリオ音声ABIの静的逆アセンブルを、MesenCE 2.2.1上の実SPC700／DSP実行で照合した。
結論として、BGM・SEの再生、停止、フェード、音量・パン、marker、番号付き部分範囲の構造は
移植に必要な粒度まで確定した。可聴内容に由来する曲名・SE名は別途命名対象である。

機械可読な観測結果は
`docs/scenario/disasm/audio_runtime_observations_v000.json`、全到達シナリオ命令は
`docs/scenario/disasm/audio_scenario_usage_v000.json`を正本とする。

## 1. 検証方法

- 無改変ROMを自動進行し、シナリオ音声ハンドラ、SPC mailboxハンドラ、E0/EA、note trigger、
  DSP register writeを同一frame軸で採取した。
- 制御対象だけを変える試験では、ゲーム本来のSPC初期化完了直後に一時ハーネスへ移り、
  CPU command `$04`で音源を再生、CPU command `$08`でcontrol programを適用した。
- 音源ドライバ、SPC RAM、DSP処理は改変していない。一時ROMは成果物に含めず、再現時だけ生成する。

再現器:

```sh
.venv/bin/python tools/run_audio_probe.py
PYTHONPATH=tools .venv/bin/python tools/run_audio_control_lab.py \
  0x89 0x02,0x03,0x08 --prefix-control 0x01 \
  --between-iterations 13 --delay-passes 1 --delay-iterations 2 --stop-frame 900 \
  --output out/audio_runtime/control_lab_v005
PYTHONPATH=tools .venv/bin/python tools/analyze_audio_runtime_observations.py
```

## 2. 無改変ROMで確認した通常経路

12,000 frameの自動進行で、シナリオ側から以下を捕捉した。

| シナリオ命令 | 実行回数 | 確認したSPC側経路 |
|---|---:|---|
| `$1041` 標準再生 | 5 | APU `$0C` → `$0E4E` |
| `$1042` 即時停止 | 1 | APU `$02` → `$0D0A` |
| `$1043` フェードイン | 2 | APU `$03` → `$0D1E` |
| `$1044` フェードアウト後停止 | 2 | APU `$04` → `$0D9E` |

同じ区間でnote trigger 2,244回、E0 selector branch 274回、EA jump 284回を捕捉した。
これにより、65816側のシナリオ命令からCPU queue、APU mailbox、SPCシーケンス実行、DSP発音までが
一続きの経路であることを確認した。APUハンドラは内部loopでも入口を再通過するため、入口回数は
シナリオ命令回数と一対一ではない。

## 3. 番号付き部分範囲の確定動作

### 3.1 control program

ARAM `$0931`は39本のcontrol-program pointer表である。ID `$00–$14`はすべて次の3byteだけを持つ。

```text
$05, selector($00–$14), $FF
```

SPC `$2404`がselector byteを読み、`$2407`の `MOV $03F7+Y,A` が対象音源groupへ書く。
MesenCEの実書込みでも、control `$01/$02/$03/$08`がそれぞれ値
`$01/$02/$03/$08`を`$03F7`へ書くことを確認した。

### 3.2 E0 branch

`$E0 rel16,selector`の実処理 `$195F` は次の通り。

1. `rel16`を読む。
2. channel slot `$02A3+X`から音源groupを得る。
3. `$03F7+group & $7F`と、E0のselector引数を比較する。
4. 一致時だけchannel pointerへ`rel16`を加える。
5. selectorへbit7を立て、tick後処理 `$1769–$1775` がbit7付き値を0へ戻す。

よってE0は回数カウンタではなく、シナリオがその時点で選んだ番号付き区間への条件分岐である。

### 3.3 レコード `$89` の実行比較

論理音源 `$A2`は`$01:BBCB`によりシーケンスレコード`$89`へ対応する。このレコードへ
control `$01`を適用し、次の分岐時点用に `$02/$03/$08`のいずれかを適用した。

| frame | control | channel slot `$12`の分岐後ptr | slot `$10`の分岐後ptr |
|---:|---:|---:|---:|
| 58/182 | `$01` | `$2FBC` | `$3079` |
| 185/390 | `$02` | `$300A` | `$30DD` |
| 185/390 | `$03` | 最終`$303D` | 最終`$3107` |
| 185/390 | `$08` | 最終`$3052` | 最終`$3134` |

表の左側frameはselector書込み、右側frameは対応E0の分岐完了である。同一レコード、同一初期状態でも
分岐後pointerが明確に異なる。900 frame内のnote trigger数も `$02=38`、`$03=40`、`$08=8`と
異なり、番号が可聴区間を実際に切り替えることまで確認できた。

## 4. シナリオ全体で使われる音声命令

4本の初期cursorから全JMP・条件JMP・全選択肢をBFS走査し、572ノードをエラー0件で解析した。

| token | 異なる引数組 | 到達使用数 | 意味 |
|---|---:|---:|---|
| `$1040` | 8 | 29 | 保持中音源へcontrol適用 |
| `$1041` | 227 | 2,316 | BGM/SE共通の標準再生 |
| `$1042` | 74 | 724 | 即時停止・追跡解除 |
| `$1043` | 99 | 453 | フェードイン |
| `$1044` | 184 | 574 | フェードアウト後停止 |
| `$1046` | 71 | 368 | E1 marker counter取得・clear |
| `$1047` | 33 | 148 | 明示音源へcontrol適用 |
| `$1048` | 3 | 11 | controlを明示して再生 |

実際に部分範囲selectorとして使われる値は
`$01,$02,$03,$06,$07,$08,$09,$11`の8種類である。control `$15–$26`は番号付き範囲ではなく、
DSP、echo、ramp等を操作する別programである。

## 5. 三種類の「ループ」を分離する

- `$E0`: シナリオ指定selectorによる番号付き区間分岐。全195レコードで到達204件。
- `$EA rel16`: 無条件シーケンスjump。426件中423件が後方edgeで、通常の曲・SE反復を作る。
- BRR LOOP flag: 1サンプル波形内の反復。sample directoryのloop addressとBRR終端flagで決まる。

これらは別階層であり、移植形式でも別フィールドとして保持する必要がある。

## 6. 移植時の命令名

レンダラ上の曖昧な`SFX`／`SNDCMD08`名は、構造に合わせて以下へ改名した。

| token | 移植向け名称 |
|---|---|
| `$1040` | `SOUND_RANGE_SELECT_CURRENT` |
| `$1041` | `SOUND_PLAY` |
| `$1045` | `SOUND_PLAY_FORCE_SYNC` |
| `$1046` | `SOUND_MARKER_READ_CLEAR` |
| `$1047` | `SOUND_CONTROL_APPLY` |
| `$1048` | `SOUND_PLAY_CONTROL` |

`$1047`のcontrol `$00–$14`は部分範囲selectorだが、`$15–$26`には別操作もあるため、命令全体は
`RANGE_SELECT`ではなく`CONTROL_APPLY`とした。

## 7. 再生寿命（自然停止 / 持続再生）

波形録音の末尾や無音量ではなく、SPCドライバ自身の所有状態で全195シーケンスを実行分類した。
チャンネル終了処理`$18E2–$1950`は対象channelの`$02A3+X`を`$FF`へ変え、同じsound slotを
所有するchannelが残っていなければ`$1919–$191F`で`$03BF+slot=0`にする。このslot解放frameを
自然終了時刻とした。

- 生シーケンス: 自然終了111件、29.951秒の観測上限まで持続84件。
- `$01:BBCB`の通常再生248 profile（初期control込み）: 自然終了155件、上限まで持続93件。
- 自然終了時刻の実測範囲は0.116–12.030秒。
- `SUSTAINED>=30s`は無限の断定ではなく、停止・fade-out・selector操作まで鳴り続ける音源として扱う安全な分類。

selectorで寿命が変わることも実測した。record `$87`は標準では30秒以上持続するが、再生後control
`$08`で約0.033秒後に終了する。record `$74`も標準では持続し、control `$09`で約1.714秒後に終了する。
逆にrecord `$89`へのcontrol `$01/$02/$03`は可聴区間を変えるが、いずれも30秒時点ではactiveである。

正本は`docs/scenario_audio_lifetime_v000.md`と
`docs/scenario/disasm/audio_lifetime_manifest_v000.json`。再現器は
`tools/run_audio_lifetime_lab.py`、集約は`tools/analyze_audio_lifetimes.py`である。
