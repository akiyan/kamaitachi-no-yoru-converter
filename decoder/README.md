# decoder

kamaitachi-no-yoru-converter の解析部分です。変換の入口と全体の説明はリポジトリ直下の
[README.md](../README.md) を参照してください。取り込みの経緯は [IMPORT.md](IMPORT.md) にあります。

SFC版『かまいたちの夜』のROMを解析し、シナリオプログラム、背景、人物シルエット、
画面演出、BGM・効果音を移植可能な形へ分解するプロジェクトです。

解析対象ROMそのものや、ROMから生成した画像・音声はリポジトリへ含めません。
利用者が所有する日本版・ヘッダなしROMを`original.smc`として配置して再生成します。

## 現在の到達点

| 領域 | 状態 | 主な成果 |
|---|---|---|
| シナリオ形式 | 完了 | Huffman、制御コード、引数、埋込pointer、分岐・選択肢を解析 |
| シナリオ構造 | 完了 | 3開始点、570 basic block、846 edge、欠落target 0の正規IR |
| 文字コード | 完了 | ROM内1870 glyphのコード表とUnicode対応表 |
| 背景 | 完了 | ROM直読で130 resource・131面を展開、scenario参照欠落0 |
| シルエット | 完了 | 758 control、940 raw OAM frame、26 animationを展開 |
| 背景との対応 | 完了 | 背景↔シルエット771組、背景付きanimation 29組 |
| 画面演出 | 解析済み | picture-effect `$00–$52`の83 handlerを実ROMで到達確認 |
| 音声 | 抽出・分類済み | 195 sequence、248 logical sound、150固有BRR、全record実SPC WAV |
| 音声の寿命 | 完了 | 持続84、短いone-shot 110、有限長one-shot 1 |
| DSP単独voice | 実装済み | PITCH、Gaussian補間、volume、8-tap FIR echo再演 |
| SPCドライバ実行 | 実装済み | SPC700・S-DSPをPythonで再現し、ROMのドライバで効果音を合成（`tools/spc_core.py`、`tools/sdsp.py`、`tools/spc_host.py`） |
| HTML player | v000完成 | 冒頭→談話室/部屋分岐→収束をGFX・音声・VM scan付きで再生 |

技術IDと構造を先に確定する方針のため、曲名・場面名などの人間向け意味名は最後の工程として
残しています。解析の詳しい確定事項と引き継ぎ情報は[AGENTS.md](AGENTS.md)、ROM address mapは
[docs/rommap.md](docs/rommap.md)を参照してください。

## 対象ROM

| 項目 | 値 |
|---|---|
| サイズ | 3,145,728 byte（3 MB、unheadered） |
| mapping | LoROM / SlowROM |
| 内部title | `KAMAITACHI NO YORU` |
| MD5 | `efe8a1e8fbd0c05d1f515e2227e48d11` |
| SHA-1 | `4c8f357bd86f9ed909d6a89afb0dbe74913fb333` |
| CRC32 | `71c631aa` |

## セットアップ

```sh
cd decoder
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

`original.smc`をrepository rootへ置きます。Python 3.13以降では標準libraryから削除された
`audioop`の代替として`audioop-lts`が入ります。文字表のOCRを最初から再実行する場合だけ、
`requirements.txt`末尾に記載したtorchとmanga-ocrも必要です。

`refs/`、`out/`、`sources/`、`original.smc`は`.gitignore`対象です。既存の技術参照実装との
byte比較を行わない通常のROM直読展開では、`refs/`は不要です。

## 主要な再生成手順

### シナリオ

```sh
.venv/bin/python tools/build_scenario.py
```

この一括処理はcharmap補正、正規IR生成、構造検証、main route本文、分岐graphを順に生成します。
過去版は削除せず、可読出力を`scenario_<YYYYMMDDHHMMSS>_<type>.md`として追加します。

### 背景

```sh
.venv/bin/python tools/decompress_backgrounds.py
PYTHONPATH=tools .venv/bin/python tools/render_backgrounds.py --all
.venv/bin/python tools/analyze_scenario_background_usage.py
.venv/bin/python tools/validate_backgrounds.py
```

### シルエットとアニメーション

```sh
.venv/bin/python tools/decompress_silhouettes.py
PYTHONPATH=tools .venv/bin/python tools/render_silhouettes.py
PYTHONPATH=tools .venv/bin/python tools/render_silhouette_animations.py
.venv/bin/python tools/analyze_scenario_silhouette_usage.py
.venv/bin/python tools/analyze_background_silhouette_pairs.py
PYTHONPATH=tools .venv/bin/python tools/render_background_silhouette_composites.py
PYTHONPATH=tools .venv/bin/python tools/render_background_silhouette_animations.py
.venv/bin/python tools/validate_silhouettes.py
```

animation GIFはconstruction列のframe順とSNES frame単位の表示時間を保持します。背景付き画像は
constructionのBGR15色を背景へcomponent-wise subtractして生成します。

### 音声

静的なsequenceとscenario参照はROMだけから再生成できます。

```sh
.venv/bin/python tools/extract_sfx.py
.venv/bin/python tools/analyze_audio_sequence_flow.py
.venv/bin/python tools/analyze_scenario_audio_usage.py
.venv/bin/python tools/analyze_sound_control_programs.py
```

解析時の録音・寿命判定・BRR採取にはMesenCEまたはRetroArch/Snes9xを使いました。変換パイプラインは
これらを使わず、`tools/spc_host.py` でドライバを実行して合成します。解析を再現する場合の代表的な
順序は次のとおりです。各runnerの必要binaryと既定pathはtoolの`--help`および
[docs/audio_format_v000.md](docs/audio_format_v000.md)に記載しています。

```sh
.venv/bin/python tools/record_sfx_wavs.py
.venv/bin/python tools/trim_sfx_wavs.py
.venv/bin/python tools/run_audio_lifetime_lab.py
.venv/bin/python tools/analyze_audio_lifetimes.py
.venv/bin/python tools/run_brr_probe.py
.venv/bin/python tools/extract_brr_samples.py
.venv/bin/python tools/render_brr_dsp.py
.venv/bin/python tools/build_audio_catalog.py
.venv/bin/python tools/validate_audio_catalog.py
```

時間のかかるrunnerはrecord単位で結果を保存し、中断後に完了済みrecordを再利用します。

### 横断検証

```sh
.venv/bin/python tools/validate_scenario_ir.py
.venv/bin/python tools/validate_backgrounds.py
.venv/bin/python tools/validate_silhouettes.py
.venv/bin/python tools/validate_audio_catalog.py
.venv/bin/python tools/validate_portability.py
```

現在の保存済み検証結果はすべて`valid=true`です。`validate_portability.py`の参照実装との
byte一致checkは、比較用manifestを生成済みの解析workspace向けです。

### HTMLシナリオプレイヤー

```sh
.venv/bin/python tools/build_scenario_player.py
```

pnpm、Phaser、esbuildを使い、`out/scenario_player_v000/index.html`を生成します。外部CDN、
runtime `fetch()`、HTTP serverは不要で、Samba共有上のHTMLを直接開けます。操作方法と収録範囲は
[player/README.md](player/README.md)を参照してください。

## 正本となる成果物

| 成果物 | path |
|---|---|
| シナリオ正規IR | `docs/scenario/scenario_ir_v000.json` |
| IR schema | `docs/scenario/scenario_ir_v000.schema.json` |
| シナリオengine仕様 | [docs/scenario_engine.md](docs/scenario_engine.md) |
| 制御コード仕様 | [docs/scenario_control_codes.md](docs/scenario_control_codes.md) |
| シナリオprogram解析 | [docs/scenario_program_v002.md](docs/scenario_program_v002.md) |
| 正規IR仕様 | [docs/scenario_ir_v000.md](docs/scenario_ir_v000.md) |
| 画面演出仕様 | [docs/scenario_effects_v000.md](docs/scenario_effects_v000.md) |
| picture-effect実測 | [docs/scenario_presentation_runtime_v000.md](docs/scenario_presentation_runtime_v000.md) |
| 音声演出実測 | [docs/scenario_audio_runtime_v000.md](docs/scenario_audio_runtime_v000.md) |
| 音声寿命分類 | [docs/scenario_audio_lifetime_v000.md](docs/scenario_audio_lifetime_v000.md) |
| 背景形式 | [docs/background_format_v000.md](docs/background_format_v000.md) |
| シルエット形式 | [docs/silhouette_format_v000.md](docs/silhouette_format_v000.md) |
| 背景↔シルエット表 | `docs/scenario/background_silhouette_pairs_v000.md`（`tools/analyze_background_silhouette_pairs.py` がローカルに生成） |
| 音声形式 | [docs/audio_format_v000.md](docs/audio_format_v000.md) |
| ROM音楽解析 | [docs/music_rom_extraction.md](docs/music_rom_extraction.md) |
| HTML player仕様 | [player/README.md](player/README.md) |
| audio catalog | `docs/scenario/disasm/audio_catalog_v000.json` |
| charmap | `out/gfx/font/charmap/charmap_by_code.json` |
| 横断検証 | `docs/scenario/disasm/portability_validation_v000.json` |

## ディレクトリ・ファイルツリーマップ

大量のtimestamp付き本文や実行観測JSONは代表名へまとめています。

```text
kamaitachi-decode/
├── README.md                       # この概要・再生成手順・tree map
├── AGENTS.md                       # 解析状態、確定事項、残作業の引き継ぎ正本
├── ISSUES.md                       # 調査中に発生・解決したissue記録
├── requirements.txt                # 通常解析用Python依存
├── original.smc                    # 利用者が置く対象ROM（Git対象外）
│
├── docs/                            # Git管理する仕様書・正規化データ
│   ├── rommap.md                    # ROM address mapと主要routine/table
│   ├── scenario_engine.md           # Huffman streamとscenario VM
│   ├── scenario_control_codes.md    # 制御コードABI
│   ├── scenario_program_v*.md       # 逆assemblyの段階別調査記録
│   ├── scenario_effects_v000.md     # BG/SFX/picture effect総合仕様
│   ├── scenario_presentation_runtime_v000.md
│   │                                # picture-effect実ROM観測
│   ├── scenario_audio_runtime_v000.md
│   │                                # scenario→SPC/DSP実行観測
│   ├── scenario_audio_lifetime_v000.md
│   │                                # 持続音・one-shot分類
│   ├── background_format_v000.md    # 背景pointer/圧縮/palette/tilemap
│   ├── silhouette_format_v000.md    # 2bpp/OAM/construction/animation
│   ├── audio_format_v000.md         # sequence/selector/BRR/DSP
│   ├── music_rom_extraction.md      # 音符列・MML系の解析記録
│   └── scenario/
│       ├── scenario_ir_v000.json    # 3 root・570 blockの正規IR
│       ├── scenario_ir_v000.schema.json
│       ├── scenario_*_main_route.md # timestamp付き可読本文
│       ├── scenario_*_graph.md      # timestamp付き分岐graph
│       ├── background_silhouette_pairs_v000.md
│       │                            # 人間が読める数値ID対応表
│       └── disasm/
│           ├── scenario_engine_v000.asm
│           ├── presentation_commands_v000.asm
│           ├── *_usage_v000.json    # scenario命令とresourceの対応
│           ├── *_observations_v000.json
│           │                        # MesenCE runtime観測
│           ├── audio_catalog_v000.json
│           ├── background_silhouette_pairs_v000.json
│           └── *_validation_v000.json
│
├── tools/                           # ROM解析・再生成・検証program
│   ├── romlib.py                    # LoROM変換とROM read共通処理
│   ├── cpu65816.py                  # pointer解決用最小65816実行系
│   ├── disasm65816.py               # 65816逆assembler
│   ├── disasm_scenario.py           # scenario program逆assembly
│   ├── script_parser.py             # Huffman/引数/pointer/flow parser
│   ├── export_scenario_ir.py        # 正規IR生成
│   ├── scenario_render.py           # 本文・graph共通renderer
│   ├── script_text.py               # main route出力
│   ├── script_graph.py              # 分岐graph出力
│   ├── build_scenario.py            # scenario一括再生成
│   ├── decompress_backgrounds.py    # 背景をROMから直接展開
│   ├── render_backgrounds.py        # 背景PNG生成
│   ├── decompress_silhouettes.py    # 2bpp/grid/raw OAMをROMから展開
│   ├── render_silhouettes.py        # raw OAM透過PNG生成
│   ├── render_silhouette_animations.py
│   │                                # construction animation GIF
│   ├── analyze_background_silhouette_pairs.py
│   │                                # scenario上のBG↔silhouette対応
│   ├── render_background_silhouette_{composites,animations}.py
│   │                                # 背景subtract静止画・GIF
│   ├── extract_sfx.py               # ID表・sequence・sound block抽出
│   ├── decode_seq.py                # sequence event decode
│   ├── build_audio_catalog.py       # logical/record/runtime/BRR統合
│   ├── extract_brr_samples.py       # BRR抽出・復号・loop manifest
│   ├── snes_dsp.py                  # PITCH/Gaussian/volume/FIR echo
│   ├── render_brr_dsp.py            # 固有BRRの単独DSP voice WAV化
│   ├── run_*.py                     # emulator観測・録音runner
│   ├── mesen_*.lua                  # MesenCE probe/test script
│   ├── analyze_*.py                 # static/runtime観測の集約器
│   └── validate_*.py                # IR/GFX/audio/portability検証
│
├── player/                          # pnpm管理のHTML player source
│   ├── package.json                 # Phaser/esbuildとbuild command
│   ├── pnpm-lock.yaml               # 固定依存lockfile
│   ├── README.md                    # 直接開く方法と収録範囲
│   ├── scripts/build.mjs            # classic IIFE bundle生成
│   └── src/                         # UI、Phaser stage、VM inspector
│
├── out/                             # ROMからの生成物（原則Git対象外）
│   ├── gfx/font/charmap/            # 例外的に追跡する文字コード表と検証物
│   ├── backgrounds/                 # 展開bin、131 PNG、manifest
│   ├── silhouettes/                 # 940 PNG、26 GIF、背景付き合成
│   ├── audio/                       # sequence、SPC WAV、BRR、DSP WAV
│   ├── audio_runtime/               # emulator採取event・DSP register
│   └── scenario_player_v000/         # Sambaから直接開く自己完結player
│
├── refs/                            # 外部技術参考repository（Git対象外）
├── sources/                         # 一時source・取得物（Git対象外）
└── .claude/skills/                  # repository固有の補助skill
```

## 解析上の重要な区別

- 背景IDとシルエットcontrol IDは別namespaceです。
- animationは代表frameだけでなく、constructionの全stepとdurationを保持します。
- シナリオのlogical sound ID、sequence record ID、DSP `SRCN`、BRR sample IDは別namespaceです。
- `sustained`にはBGMだけでなく、環境音や鳴り続けるSEも含まれます。
- BRR内部loop、sequence後方jump、`E0 selector`による部分範囲分岐は別機構です。
- `out/audio/brr_samples_v000/*.wav`はGaussian補間前の参照波形です。完成音比較には実SPC録音、
  単独instrument移植には`brr_dsp_v000`を使います。

## References

ROM形式・圧縮方式の技術参考として、主に以下を参照しています。

- [ButThouMust/kamaitachi-sfc-english](https://github.com/ButThouMust/kamaitachi-sfc-english)
- [ButThouMust/otogirisou-tools](https://github.com/ButThouMust/otogirisou-tools)

参照先の翻訳scriptや翻訳成果物を流用するものではありません。データ形式、decompression実装、
技術noteを解析の照合にのみ利用し、成果物は利用者のROMから生成します。

## Archived Branches

- `music-extraction-v000` (`5b07eb6`): 2026-06-13時点のBGM抽出・Mega Drive VGM化の試行成果。
- `bgm-rom-decode-v000` (`ac57514`): ROM fontのglyph code→Unicode対応表作成時点の保存branch。
