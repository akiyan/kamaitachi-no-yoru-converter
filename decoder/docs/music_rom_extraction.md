# かまいたちの夜 (SFC) BGM 抽出 — ROMシーケンス採譜 → VGM 化

ROM (`original.smc`) の **サウンドシーケンスデータを直接デコード**し（波形/DSP採譜では
なく、ドライバが解釈するMML的演奏データを解読）、Mega Drive 音源の **VGM** に再構成して
mp3（全/伴奏/パーカッションのみ）を作るまでの完全手順。すべて ROM 実データから導出。

> 用語: 「MML的データ」= 各チャンネルの `音程・音長・コマンド` バイト列。ドライバ
> (SPC700) がこれを1音ずつ解釈して演奏する。これを Python で同じ規則で解釈して採譜する。

---

## 0. パイプライン全体

```
original.smc
  │  ① 起動時のSPC700ドライバ・アップロードを再現 → ARAMイメージ復元
  ▼
out/audio/rom_music/aram_driver_boot.bin        (tools/spc_upload_sim.py)
  │  ② ARAM内ドライバを SPC700逆アセンブル → シーケンス解釈器の仕様を解読
  ▼
シーケンス・フォーマット仕様 (tools/disasm_spc700.py, decode_seq.py のコメント)
  │  ③ 曲表 $23:82EC から曲レコードを取得し、実ドライバ規則でソフト解釈
  ▼
チャンネル別の音符列 (tools/play_song_multi.py — SPC700エミュ tools/spc700_cpu.py)
  │  ④ テンポ厳密導出 + 楽器大分類割当 + パーカッションPCM化
  ▼
VGM + mp3 ×3 + MML採譜テキスト                  (tools/render_song.py)
```

---

## 1. SPC700 ドライバとARAMの復元 (`tools/spc_upload_sim.py`)

- SFC は起動時に SPC700 へドライバを転送する。転送ルーチンは `$00:B9C8`、
  ソースポインタ(DP `$0D`)に `$00:BA3F`(file 0x3A3F)が設定される（`$00:B74F` 付近）。
- 転送ストリーム形式（65816逆アセンブルから判明）:
  `[size:2 LE][dest:2 LE][size バイトのデータ]` を繰り返し、`size==0` で終端
  （その `dest` がSPC700の実行開始アドレス）。
- これを忠実にシミュレートして 64KB の ARAM を復元する。
  - 実行開始 = `0x0200`（中身は `JMP $0B97`）
  - `0x0880` に本体ドライバ（バナー `"winter SN2 version $Revision: 3.32 $"`）
  - `0x2C44` に補助テーブル（サンプル/ボイス管理。`$2C48`=ボイス上限0x47）

```sh
python3 tools/spc_upload_sim.py        # -> out/audio/rom_music/aram_driver_boot.bin
```

---

## 2. シーケンス解釈器の解読 (`tools/disasm_spc700.py`)

自作の SPC700 逆アセンブラで ARAM を解析。要点:

- メインループ `$0B97`: 初期化 `$1310` → ループ {ホスト受信 `$11C6`, コマンド `$0BD9`}。
- 音楽tick = `$12FD`（`$FD` = **Timer0出力**を読む）→ `$1702` をその回数呼ぶ。
- **シーケンス解釈本体**: イベント読取 `$17FB` → フェッチ/分岐ループ `$1809`。
  - バイトフェッチ `$1C83`: `MOV A,($00+X); INCW $00+X`。**chポインタ = DP `$00+X/$01+X`**（X=ch×2）。

### バイト意味（採譜の核心）

| バイト | 意味 |
|---|---|
| `0x00–0x4F` | 音符。音程index = byte。**直前の音長で発音**（追加バイトなし）。index0=休符, 0x4F=タイ |
| `0x50–0x9F` | 音符。index = byte−0x50。**直後1バイト=音長**（以後の既定音長 `$0203+X`） |
| `0xA0–0xB5` | ゲート/クオンタイズ設定 `$0204+X = table@$1A8B[byte−0xA0]`（時間進めない・引数なし） |
| `0xB6–0xDA` | 無効(no-op) |
| `0xFF` | チャンネル終端（コールスタック空時）/ リターン |
| `0xDB–0xFE` | コマンド。ハンドラ表 `$08C5[(cmd−0xDB)*2]`。引数バイト数は下記 |

- **音程→ピッチ** (`$1E39`): 絶対音番号 n に対し octave=(n−1)//12, semitone=(n−1)%12,
  ピッチ表 `$0915`。絶対音番号 = index + 移調 `$02A4+X`。
- **フロー制御はポインタ相対**（`ptr += signed16`）なので、レコードのバイト列だけで
  完結して解釈できる（ARAMの配置ベース不要）:
  - `0xF8`=コール(push, スタック深さ `$0240+X`, 最大6段), `0xF9`=リターン,
    `0xEA`=無条件ジャンプ（後方なら範囲ループ）, `0xFA`=移調。
  - **訂正:** `0xE0` は回数ループではない。`E0 rel16,selector` は
    `group=$02A3+channel`を求め、`selector == ($03F7+group & 0x7F)`のときだけ分岐し、
    その後bit7をラッチする番号付き反復分岐。
    `$03F7`はAPU mailbox command `$05`が実行するcontrol-program内opcode `$05`で設定され、
    tick後処理でbit7付き値が0へ戻る。
    実コード: handler `$195F`、host writer `$2400–$240A`、cleanup `$1769–$1775`。
- コマンド引数バイト数（CFG解析で確定。`tools/decode_seq.py` の `ARG`）:
  `DB2 DC2 DD1 DE3 DF1 E03 E10 E21 E30 E40 E52 E62 E71 E82 E91 EA2 EB1 EC1 ED1 EE1
   EF2 F01 F10 F20 F30 F42 F53 F61 F70 F82 F90 FA1 FB2 FC0 FD0 FE1`

```sh
python3 tools/disasm_spc700.py out/audio/rom_music/aram_driver_boot.bin 0x17FB 95
```

---

## 3. 曲表とデコード (`tools/decode_seq.py`, `play_channel.py`, `play_song_multi.py`)

- **曲表 = `$23:82EC`(file 0x1182EC)**。可変長レコード `[len:2][data]` を id で索引、計195件。
  - ヘッダ = `[tempoByte][chCount][chCount×u16 各ch開始オフセット][各ch本体]`
  - id 0x00–0x3C ≈ 音楽（多ch・長尺・`0xEA`でループ）、0x3D 以降は主に効果音。
- `tools/decode_seq.py` … 静的デコーダ（上記仕様の素直な実装、検証/閲覧用）。
- `tools/spc700_cpu.py` … 自作 SPC700 CPU エミュレータ（実ドライバのコードを実行）。
- `tools/play_channel.py` … 1chを実解釈器(`$17FB`)で再生し音符を採取（`$1E01`をトラップ）。
- `tools/play_song_multi.py` … **全chを1つの共有ARAMで同時実行**。これが重要:

### スレーブ(伴奏連動)チャンネル

伴奏/パーカッションchは自前の音程だけ持ち、**音長をマスターchから借りる**（`$1F2A`）:
フラグ `$02CB.0`（コマンド `0xF1/0xF2` で立つ）を持つchは、`$037F` が自分−1で同じ
`$02A3` グループのchから `$0203/$0204`（音長/ゲート）をコピーする。
→ 単独再生では音長0で破綻するため、`play_song_multi` では各chに
`$037F=ロード順index`, `$02A3=共有値` を設定し、ボイス順に処理して連動を成立させる。

```sh
python3 tools/play_song_multi.py 0x2B    # 全ch採譜のサンプル表示
```

---

## 4. テンポ（厳密・ROM由来）

- Timer0 の分周 `T0DIV=0x28`(40) を `$13CC` で設定 → 8000/40 = **200 Hz**。
- 各 `$1702` 呼出でchの累算器に `tempoByte` を加算、0xFA超で1ステップ進む。
  → ステップ/秒 = `0.8 × tempoByte`、音長D秒 = `D / (0.8×tempoByte)`。
- **ループ秒 = loop_ticks / (0.8 × tempoByte)**、VGMのsamples/tick = `44100/(0.8×tempo)`。

---

## 5. 曲の同定 (`tools/identify_song.py`)

ファン採譜(`refs/genesis-novel-vgm/*.vgm`, 03/04/05/07のみ)は音そのものが
ROMと大きく異なり、旋律輪郭・音程クラス分布での照合は不発（相関〜0.4止まり）。
一方 **絶対ループ長は信頼でき**、検証として ref04→id0x2E(47.4s)・ref05→id0x03(84.0s) が
ピタリ一致した。`identify_song.py` はリファレンスのループ秒に近いROM曲を順位付けする。

```sh
python3 tools/identify_song.py refs/genesis-novel-vgm/07_pension_shupuru.vgm
```

⚠️ 同じループ長の曲が複数あり得るため、**最終確定は必ず試聴で確認**すること
（リファレンスはあくまで絞り込み用）。

---

## 6. VGM/mp3/MML 生成 (`tools/render_song.py`)

`tools/render_song.py <id>` が以下を行う:

1. `play_song_multi` で全ch採譜（スレーブ連動込み）。
2. **チャンネル大分類**: パーカッション(音域幅≤3で多音)/ベース(最低平均音)/
   メロディ(音域最広)/伴奏(残り)。
3. **テンポ**を §4 で算出（`spt=44100/(0.8×tempo)`）。ループ長はメロディchの実ループ。
4. **オクターブ校正**: リファレンス旋律の中央値に合わせ全chへ一律移調（音程の相対関係は保持）。
5. **楽器割当(大分類)**: メロディ=リード, ベース=ベース, 伴奏=EP/ストリングス（YM2612 FM）。
6. **パーカッション = PCM**: FluidR3 GM サウンドフォントから drum 音色をレンダ
   (`tools/drums.py`, fluidsynth)、YM2612 DAC でインライン発音（XGM2のPCM前提）。
7. **mp3 3種**: full / backing(メロディ抜き) / perc(パーカッションのみ) と MML採譜を出力。

```sh
# 依存: numpy/mido は /home/akiyan/genesis-novel/.venv、fluidsynth, ffmpeg(libgme)
/home/akiyan/genesis-novel/.venv/bin/python tools/render_song.py 0x2B \
    refs/genesis-novel-vgm/07_pension_shupuru.vgm
# -> out/audio/rom_music/pension/07_pension_shupuru_{full,backing,perc}.{vgm,mp3}
#    + 07_pension_shupuru_rom.mml
```

注意: ffmpeg+libgme は VGM を無限ループ再生しがちなので、`-t <秒>` を**入力側**オプション
で与えてループ長に切る（`render_song.to_mp3` 参照）。

---

## 7. ツール一覧 (`tools/`)

| スクリプト | 役割 |
|---|---|
| `spc_upload_sim.py` | 起動アップロードを再現しARAM復元 |
| `disasm_spc700.py` | SPC700 逆アセンブラ（解析用） |
| `spc700_cpu.py` | SPC700 CPU エミュレータ（実ドライバ実行） |
| `decode_seq.py` | シーケンス静的デコーダ＋フォーマット仕様 |
| `play_channel.py` | 1ch を実解釈器で採譜 |
| `play_song_multi.py` | 全ch同時採譜（スレーブ連動） |
| `identify_song.py` | リファレンスとループ長で曲を絞り込み |
| `vgm_notes.py` | リファレンスVGMの音符解析（同定用） |
| `vgmlib.py` | VGM 書き出し（YM2612+SN76489） |
| `drums.py` | GMサウンドフォント由来のPCMパーカッション |
| `seq_to_vgm.py` | FM音色定義＋単曲簡易レンダ |
| `render_song.py` | **最終レンダラ（VGM + mp3×3 + MML）** |
| `match_songs.py`, `xmatch.py` | （参考）輪郭/音程クラス照合の実験（不発・記録用） |

---

## 8. 既知の限界・残課題

- **曲IDの同定はループ長ヒューリスティック**で、同長の別曲を取り違え得る。試聴確定が必要
  （例: 当初 0x2B を pension と推定したが別曲だった。パイプラインは正常に機能）。

## 9. シナリオ音声演出ABI

シナリオ命令からCPU queue、SPC mailbox、音量・パン・フェード状態までの機械可読な正本は
`docs/scenario/disasm/audio_command_abi_v000.json`。要点は次の通り。

- `$1041`はBGM/SE共通の標準再生。`$01:BBCB` wordは
  `sound record ID:8 + control program ID:7 + scenario sync bit:1`。
- `$1043 (rate,sound)`は0からのフェードイン、`$1044 (rate,sound)`は0まで下げて停止。
- `$1049/$104A (volume,pan,sound)`は音源開始後に全構成channelの音量・signed panを設定。
- `$1040 (control)`は保持中の対象音源へ、`$1047 (control,sound)`は明示音源へcontrol programを
  適用する。control `$00–$14`がシーケンス内E0条件分岐を選ぶことで、同じSE/BGMの番号付き
  部分範囲を切り替える。
- `$1046(sound)`はsequence event `$E1`のslot別marker counterを取得・clearする。

## 10. 全音声の正規catalog・原音WAV・BRR

全195 sequence record、248 logical sound ID、寿命分類、シナリオ参照、control program、
実SPC録音、BRR sampleを統合した正本は`docs/scenario/disasm/audio_catalog_v000.json`。
詳細仕様は`docs/audio_format_v000.md`。

- 短音を含む全195 recordの原音WAVあり。
- 30秒以上持続する84 recordは各34.969秒の長尺原音WAVを追加済み。
- 全195 recordを実行してDSP SRCNから388 BRR参照を採取し、150固有sampleへ重複排除。
- 150 sampleすべてを`.brr`と32 kHz参照WAVへ出力（LOOP 53、非LOOP 97）。
- `tools/validate_audio_catalog.py`でID、raw sequence、WAV、BRR END/LOOP境界、SHAを全件検証。
- EA後方jumpによるシーケンス反復と、BRR sampleのLOOP flagは別層。
- オクターブはリファレンスに合わせ高め（base≈+46）。好みで-12等に調整可。
- スレーブ連動は共有ARAM法で成立させているが、`$02A3` 共有によりループカウンタが
  衝突し得る。番号付き反復(volta)を多用する曲では実ローダ `$143F`(ボイス割当)の
  完全再現が必要になる場合がある。
- パーカッションは現状 YM2612 DAC モノ・インライン。**VGM→XGM2 変換(xgmtool)は未実施**。
- メモリ上の旧情報（「pension=0x3A」「title=0x30」「loop=14.8s」等）は**誤り**。本書が正。
