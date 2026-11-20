# 音声形式・抽出仕様 v000

## 結論

ROMの音声を、論理sound ID、sequence record、実SPC録音、BRR sampleの各層に分離して
全件抽出した。

| 層 | 件数 | 成果物 |
|---|---:|---|
| シナリオ論理sound ID | 248 (`$00–$F7`) | `audio_catalog_v000.json` |
| SPC sequence record | 195 (`$00–$C2`) | raw sequence 195本 |
| 短音を含む実SPC録音 | 195 | 44.1 kHz stereo WAV |
| 30秒以上持続するrecordの長尺実SPC録音 | 84 | 各34.969秒 WAV |
| 実行時BRR参照 | 388 | 全195 recordを実ドライバで観測 |
| 固有BRR sample | 150 | `.brr` + 32 kHz mono参照WAV |
| BRR LOOPあり／なし | 53 / 97 | loop offsetをmanifestに保持 |
| DSP単独voice再演 | 150 | PITCH/Gaussian/volume/echo対応stereo WAV |
| FM移植用VGM/MP3再構成 | 38 | 原音ではなく派生レンダ |

全整合性検証は`docs/scenario/disasm/audio_validation_v000.json`の`valid=true`。

## 正本

- 統合catalog: `docs/scenario/disasm/audio_catalog_v000.json`
- 検証: `docs/scenario/disasm/audio_validation_v000.json`
- raw sequence: `out/audio/sfx_sequences/`
- 全record試聴WAV: `out/audio/wav_trimmed/`
- 持続84 record長尺原音: `out/audio/wav_sustained_v000/`
- 長尺WAV manifest: `out/audio/sustained_wav_manifest_v000.json`
- 固有BRR/WAV: `out/audio/brr_samples_v000/`
- BRR manifest: `out/audio/brr_sample_manifest_v000.json`
- DSP再演WAV/manifest: `out/audio/brr_dsp_v000/` / `out/audio/brr_dsp_manifest_v000.json`
- BRR実行観測: `out/audio/brr_runtime_v000/`
- シナリオ音声命令ABI: `docs/scenario/disasm/audio_command_abi_v000.json`
- control program: `docs/scenario/disasm/sound_control_programs_v000.json`

## IDの三層

シナリオが指定する値は直接sequence IDではない。`$01:BBCB`の16-bit wordを経由する。

```text
logical sound ID ($00-$F7)
  -> $01:BBCB[id]
     bit 0-7   = sequence record ID ($00-$C2)
     bit 8-14  = default control program ID
     bit 15    = scenario同期・追跡方針
  -> SPC driver sound slot
  -> 1..8 channels
  -> DSP SRCN
  -> ARAM sample directory
  -> BRR stream
```

248 logical IDは195 sequence recordをaliasする。正規シナリオIRでは248 IDすべてへの参照を
確認した。移植時はlogical IDをsequence IDへ潰さず、default controlと同期bitも保持する。

## sequence形式

sequence表は`$23:82EC`（file `$1182EC`）。195個の可変長recordが連続する。

```text
uint16_le length
uint8     tempo
uint8     channel_count
uint16_le channel_offset[channel_count]
byte      channel_programs[]
```

音符、既定音長、ゲート、移調、call/returnの詳細は`docs/music_rom_extraction.md`を正本とする。
フロー制御上の重要な区別:

- `EA signed_rel16`: sequence内jump。後方jumpは持続反復を作れる。
- `E0 signed_rel16, selector`: `$03F7+group`と一致した番号付き部分範囲へ分岐。
- `F8/F9`: relative call / return。
- BRR headerのLOOP flag: 波形sample内部のloop。sequence反復とは別。

全195 recordの静的CFGと実ドライバ30秒観測を結合した分類:

- `sustained`: 84（観測上限29.951秒でもsound slot/channelがactive）
- `quick_one_shot`: 110（10秒以内に自然終了）
- `finite_one_shot`: 1（自然終了するが10秒閾値外）

`sustained`はBGMだけを意味しない。環境音や鳴り続けるSEも含み、停止・fade・selector変更で
終了する場合がある。この機械的分類により「鳴り続ける系」と「すぐ鳴り止む系」を区別できる。

## 部分範囲selector

49 sequence recordがE0 selector分岐を持つ。scenario `$1040/$1047/$1048`がcontrol programを
適用し、control opcode `$05`がselector配列`$03F7+group`を設定する。シナリオで実使用された
selectorは主に`$01/$02/$03/$06/$07/$08/$09/$11`。同じrecordを別soundとして再利用したり、
長いSEの番号付き区間だけを鳴らしたりできる。

catalogは各recordについてE0 selector値、test済みcontrol variant、logical alias、scenario
命令回数を保持する。単にWAVを1本再生する移植ではこの分岐を失うため、sequence VMとして
実装するか、selector別に事前レンダした音声を用意する必要がある。

## 実SPC録音

`tools/record_sfx_wavs.py`は一時ROMから本作のCPU queueとSPC driverを起動し、全195 recordを
RetroArch/Snes9xで録音する。短音は前後無音をtrim済み。持続84件は
`tools/record_sustained_wavs.py`で各2,100 emulator frame、34.969秒を別途録音した。

長尺84件は全件非無音で、最小peakは1,230。FM音源への置換ではなく、本作のBRR・DSP・echoを
通した原音である。したがって移植の音比較にはこちらを基準にする。

## BRRの動的抽出

ROM file `$240000–$2EFFFF`には音声blockがあるが、BRRは単純な固定sample一覧ではない。
CPU/SPC loaderがrecordごとに必要なdataをARAMへ配置し、DSP `DIR` registerがsample directory
page、各voiceの`SRCN`がentryを選ぶ。

`tools/run_brr_probe.py`は全195 recordをMesenCE上の本物のdriverで30秒実行する。
DSPがSRCNを書いた瞬間に次を保存する。

- DIR page
- SRCNとvoice
- directory内start/loop address
- startからEND headerまでの9-byte BRR block列
- sequence recordとの対応

結果は388参照。SHA-256で150 sampleへ重複排除した。全388参照がEND flagで終わり、LOOP
flag付き222参照はloop addressがsample内部の9-byte block境界に100%一致した。

## BRR blockと参照WAV

1 blockはheader 1 byte + data 8 byteで、signed 4-bit sample 16個を生成する。

```text
header bit 7-4: range
header bit 3-2: IIR filter 0..3
header bit 1:   LOOP
header bit 0:   END
```

`tools/extract_brr_samples.py`はSnes9x/bsnes `SPC_DSP`と同じ整数演算順序、丸め、16-bit飽和で
復号する。出力WAVは32 kHz monoで、Gaussian interpolation前の参照波形である。実際の音程は
DSP PITCH、最終音はGaussian interpolation・volume/pan・echo等でも変わるため、BRR WAV単体を
ゲーム中の完成音とはみなさない。

loop pointはWAVへ埋め込まず、manifestの`loop_pcm_sample_offsets`へ保持する。同一BRR byte列が
複数record・SRCN・ARAM addressで再利用される関係も`runtime_aliases`に残してある。

## DSP単独voice再演

`tools/snes_dsp.py`は移植用の決定的なoffline DSP経路で、14-bit `PITCH`（`$1000`=等速）、
実機512係数Gaussian補間、signed `VOLL/VOLR`・`MVOLL/MVOLR`、`EON/EVOL/EFB/EDL`、8本の
signed FIR係数を実装する。Gaussianの最初3項のsigned 16-bit wrap、最終項のclamp、LSB clear、
FIRのFFC0–6 wrapとFFC7 clampも保持する。150固有sampleを32 kHz stereoへ再演済み。

これはBRR単独voiceのregister再演であり、SPC sequence VM、ADSR/GAIN時間変化、noise、pitch
modulation、8 voice同時mixを置き換えるものではない。ゲーム中の完成音の正本は実SPC録音、
instrument移植時の波形・loop・pitch・echo検証にはこのDSP再演を使い分ける。

## 再生成

```sh
.venv/bin/python tools/extract_sfx.py
.venv/bin/python tools/build_audio_catalog.py
.venv/bin/python tools/record_sustained_wavs.py
.venv/bin/python tools/run_brr_probe.py
.venv/bin/python tools/extract_brr_samples.py
.venv/bin/python tools/render_brr_dsp.py
.venv/bin/python tools/build_audio_catalog.py
.venv/bin/python tools/validate_audio_catalog.py
.venv/bin/python tools/validate_portability.py
```

`record_sustained_wavs.py`と`run_brr_probe.py`は成果を逐次保存する。BRR probeはrecord単位の
`completed_v000.json`を持ち、中断後は完了済みを再利用して続行する。

## 残課題

- 曲名・場面名の人間向け命名。技術IDと音声抽出は完了しているが、全曲の意味名は試聴が必要。
- 38本のFM VGM/MP3は移植実験で、全84 sustained recordを覆わない。ただし原音長尺WAVは
  84/84揃っている。
- DSP単独voice再演は完成。残る完全な内製audio rendererはADSR/GAIN・sequence VM・8 voice
  mixまでを結合する工程だが、全recordには実SPC driver録音が既に存在する。
