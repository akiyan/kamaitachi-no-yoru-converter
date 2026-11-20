# AGENTS.md — かまいたちの夜 (SFC) ROM 解析プロジェクト 引き継ぎ書

> このファイルは作業を引き継ぐエージェント（codex 等）向けの自己完結ハンドオフです。
> まずこれを読めば、現状・確定事項・未解決点・次の一手が分かります。

## 0-. セットアップ

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd tools && ../.venv/bin/python <ツール名>.py ...
```

Python 3.13 以降は標準ライブラリの `audioop` が削除されているため、`requirements.txt` の
`audioop-lts` が必要（効果音系ツールが使う）。OCR 再実行に要る torch / manga-ocr は任意で、
`requirements.txt` 末尾のコメントに導入コマンドを書いてある。

## 0. ゴール
`original.smc`（SFC「かまいたちの夜」ROM）を解析し、以下4種を取り出す:
1. **シナリオデータ（テキスト）** ← ★最優先（ユーザー指定）
2. 背景データ（画像）
3. 曲
4. 効果音

## ユーザーの方針（確認済み）
- 着手順: **シナリオ最優先**（共通基盤→圧縮解析を先にやってからテキスト）。
- 検証用に **GUIエミュ（Mesen等）を用意して使ってよい**。ただし当環境はヘッドレス
  （`DISPLAY`無し・エミュ未導入）なので、SPC吸出し等が要る段で `Xvfb` 上に導入する想定。
- **既存のROMハック解析資料を Web 参照してよい**（実際に活用、下記 refs）。
- **ディレクトリ名・ファイル名に `final` など後で破綻しやすく、ソートしづらい名前を使わない**。
  成果物や退避先、試行版には `YYYYMMDDHHMMSS` 形式のタイムスタンプ、または `v000`, `v001` のような
  ゼロ埋め連番/バージョン番号を使う。例: `out/audio/rom_mml_v000/`,
  `07_pension_shupuru_rom_mml_20260613140530.mp3`。
- **repositoryへ変更を加えた作業は、完了ごとに関連差分をcommitし、現在branchを`origin`へpushする**。
  commit前に差分と検証結果を確認し、ROM、秘密情報、個人環境設定、無関係なユーザー変更は含めない。

---

## 1. ROM 基本情報（確定）
| 項目 | 値 |
|---|---|
| ファイル | `original.smc` 3,145,728 byte (3MB/24Mbit, **unheadered**) |
| マッピング | **LoROM** / SlowROM（内部ヘッダ map byte `0x20`） |
| 内部タイトル | `KAMAITACHI NO YORU` |
| SRAM | 8KB + バッテリ |
| MD5 | `efe8a1e8fbd0c05d1f515e2227e48d11` |
| SHA-1 | `4c8f357bd86f9ed909d6a89afb0dbe74913fb333` |
| No-Intro CRC32 | `71c631aa` |

LoROM 変換: `file = bank*0x8000 + (addr&0x7FFF)`（addr は $8000–$FFFF）。
実装は `tools/romlib.py`（`lorom_to_file` / `file_to_lorom`）。

## 2. バンク別エントロピー推定マップ（`tools` の初期調査より）
| 領域(file) | バンク | エントロピー | 推定内容 |
|---|---|---|---|
| 0x000000–0x02FFFF | $00–$05 | 4.7–6.9 | プログラムコード(65816)+テーブル |
| 0x030000–0x06FFFF | $06–$0D | 7.97 | 圧縮グラフィック（背景画像本体） |
| 0x070000–0x23FFFF | $0E–$47 | 7.0–7.6 | 圧縮スクリプト＋グラフィック混在 |
| 0x240000–0x2EFFFF | $48–$5D | 5.1–6.0 | 音声（BRRサンプル）らしい一様分布 |
| 0x2F0000–末尾 | $5E– | — | 0x2000刻みのポインタ/ディレクトリ表＋パディング |

注意の罠: `0x14316($02:C316)` 付近は `AAAA/FFFF` の**グラフィックデータ**であり Huffman 木ではない（後述の誤検出元）。

---

## 3. データ形式の知見（**前作・弟切草 Otogirisou = 同エンジン**の解析資料より）
チュンソフトのサウンドノベルで、かまいたちは弟切草(1992)の次作(1994)。内部構造を多く共有。
弟切草の**完全な解析ツール＋形式ノート＋逆アセンブル**が公開されており、`refs/`(git管理外)に clone 済み。

### 3.1 テキスト = Huffman 圧縮スクリプト
- 左右2本の木（各エントリ2byte LE）をビット列で辿る。
  - **葉ノード**: `value & 0x8000 != 0`、文字コード = `value & 0x7FFF`。
  - **内部ノード**: `value & 0x8000 == 0`、値=次に見るインデックス。
  - 弟切草では root=最終エントリ、右木と左木が隣接、探索中インデックスは単調減少。
- スクリプト本文中に**選択肢/JMP用の埋め込みポインタ**が混在
  （21bit CPUオフセット + 3bit「バイト内ビット位置」）。
- new game 用の**開始点ポインタ3本**（弟切草では `$02:A627`）。
- 制御コード約71種（音声/視覚効果/選択肢/ジャンプ/フラグ）。引数表は弟切草で `$00:F41E`。
- 詳細: `refs/otogirisou-tools/notes/decompression - huffman code.txt`,
  `... - script pointers.txt`, `control code notes.txt`。

### 3.2 フォント = 1bpp 可変幅高 ビットパッキング
- メタ表（弟切草: 5byte構造 `[R_lo][W:4|R_hi:4][off_lo][off_hi][00 H 00]` ×58、`$00:74AC`）。
- 本体は1バンクに収まる（弟切草: bank $1F、コード内に `LDA #$1F`）。
- 幅ビットマスク表 `8000,C000,…,FFFE,FFFF`（`FFFF<<(16-w)`）。
- 詳細: `refs/otogirisou-tools/notes/decompression - font.txt`。

### 3.3 背景/シルエット = タイルセット/タイルマップ圧縮 + LZSS
- かまいたち固有のデコンプ実装が **`refs/kamaitachi-sfc-english/`** に存在（Java）:
  - `silhouettes/KamaitachiSilhouetteDecomp.java` ＋ `kamaitachi silhouette decompression.txt`
  - `src/tilesets/decompression/KamaitachiTileDumper.java` ＋ `constants/TileCompConstants.java`
    （4bpp、ビットプレーン単位のRLE/フィル等、命令0x00–0x25の多数のオペコード）
  - `src/tilemaps/decompression/KamaitachiTilemapDumper.java` ＋ `TilemapCompConstants.java`
- 背景は「ほぼ写真のデジタイズ画像＋一部ドット絵」、シルエットは一部アニメ。

### 3.4 音声 = SPC700 ドライバ + BRR サンプル + シーケンス
- 弟切草では `$08D39B–$15E400` が連続サウンドブロックで単一ポインタ（`$009081`で構築）管理。
- かまいたちでは file `0x240000–0x2EFFFF`($48–$5D) が BRR らしい領域、
  `0x2F0000` 以降に `0x2000` 刻みのディレクトリ/ポインタ表らしき構造。

---

## 4. かまいたち本ROMで確定したアドレス
| 内容 | file | LoROM | 根拠 |
|---|---|---|---|
| フォント幅ビットマスク表 | `0x85C3` | `$01:85C3` | `8000,C000,…,FFFF` 完全一致（弟切草は$00:A5F1） |
| フォント関連テーブル群 | `0x8580–0x86xx` | `$01:8580–` | 上記表の前後にW/Hや累積オフセット表 |

→ **かまいたちのテキスト/フォント処理はバンク $01**（弟切草はバンク$00）。コード全体が後方にずれている。

---

## 5. 構築済みツール（`tools/`）
| ファイル | 役割 |
|---|---|
| `romlib.py` | ROM読込・LoROM変換・rd8/16/24。`python3 romlib.py` で自己テスト |
| `find_structures.py` | シグネチャ探索（幅マスク表/フォントメタ表候補） |
| `huff_find.py` | Huffman木の構造検出（被覆条件）。**弟切草モデル前提**。引数 `lo hi` で範囲指定 |
| `huff_validate.py` | (right_base, ENTRIES) で木の完全性検証。`validate()` を他から import 可 |
| `find_huff_routine.py` | `BD`(LDA abs,X)オペランドから隣接2テーブル=木を逆引き |

出力先 `out/`、参照 `refs/` はいずれも **`.gitignore` 済み**。

---

## 6. 現在のブロッカー（最重要）
**かまいたちの Huffman 木のレイアウトは弟切草と異なり、公開資料にも未掲載。**
弟切草モデル（隣接2配列・単調インデックス・root=最終・被覆={0..E-2}）での
構造検出は **ROM全域で0件**（`huff_find.py`／`find_huff_routine.py` 共に空振り）。
→ 盲目的な構造探索ではなく、**実コードの逆アセンブルで確定**する必要がある。

考えられる差異: ノードが (左,右) ペアの単一配列／子が生indexでなく×2オフセット／
ポインタ方式／フラグbitの位置違い、等。**実データではなく実コードで確かめること。**

---

## 7. 次の一手（推奨手順／シナリオ最優先）
1. **65816 ディスアセンブラを用意**（自作 or 既存）。
   - バンク `$00`,`$01` を逆アセンブルし、テキスト処理ルーチンを追う。
   - 起点候補: フォント描画ルーチン（`$01:85C3` の幅マスク表を `LDA $85C3,X` 等で参照する箇所）。
     その近傍にテキスト展開（Huffman読み）ルーチンがあるはず。
   - 弟切草の逆アセンブル（`refs/otogirisou-tools/asm/otogirisou diztinguish project 99.93% done.dizraw`、
     DiztinGUIsh XML。コメントはアドレスキー付き。`grep -i huffman` で該当箇所が出る）で
     **アルゴリズムと命令並びのテンプレ**を学び、かまいたちの相同ルーチンを同定。
2. Huffman 木の **right_base/left_base/ENTRIES**、**スクリプト空間先頭**、
   **開始点ポインタ3本**を確定 → Python で **デコンプレッサ実装**。
   - 検証: 開始点0から展開→トークン列が破綻なく END/JMP まで流れること。
3. スクリプトを **トークン列（文字コード＋制御コード＋ポインタ）** へ展開し構造化（JSON等）。
4. フォントを抽出し、**各文字コードを実グリフで描画** → シナリオを
   **画像（確実・表不要）** で可読化。さらに OCR で **コード→Unicode表**を作り UTF-8 化。
   - ※出力形式（画像/テキスト/両方）はユーザー未確定。`AskUserQuestion` が拒否されたため、
     画像優先で進めつつ確認するのが無難。
5. （以降）背景PNG（`refs` のかまいたちデコンプ実装を Python 移植）→ 曲・効果音
   （SPC吸出しは Xvfb 上にエミュ導入、または静的にドライバ+BRR+シーケンス特定）。

---

## 8. 重要な注意・制約
- **`refs/` の著者(ButThouMust)はLLM不使用を明言**。`kamaitachi-sfc-english` の README にも明記。
  → **翻訳スクリプト等の成果物は流用しない**。あくまで**ROMフォーマットの技術文書/実装参考**としてのみ使う。
  ユーザー自身のROMからのデータ抽出は正当な目的。
- 環境はヘッドレス Ubuntu 24.04（`apt/snap/pip3/wget` 利用可、`DISPLAY`無し、`Xvfb`未導入）。
- `refs/` には以下を clone 済み（再取得は `git clone --depth 1 https://github.com/ButThouMust/<repo>`）:
  `kamaitachi-sfc-english`, `otogirisou-tools`, `otogirisou-english`, `dq6-sfc`。
- 既知の落とし穴: 高エントロピー（全葉=MSB1）のグラフィック領域は Huffman 検出器を誤発火させる。
- TCRF に「未使用フォントが `0x2FEC1C`」との記載あり（要確認情報）。
- 詳細マップは `docs/rommap.md`。

## 9. 現在のタスク状態
- [x] フェーズ0: 解析基盤の整備（romlib/各種探索器/rommap/refs）
- [x] フェーズ1: 圧縮方式の特定とデコンプレッサ実装
  - Huffman木 確定: TREE_BANK=$01, RIGHT=$8B6E, LEFT=$9952, root=0x0DE2（`tools/dump_huffman_tokens.py`）。
  - `$0E:8000` から連続1本のストリームを展開すると `~$60:8000` まで途切れず流れ、約253万字を取得。
    トークン<0x1000=グリフコード（テキストコード=グリフコード）、0x1000=LINE、0x1025=CLEAR。
- [~] フェーズ2: シナリオ抽出（★最優先）
  - **グリフコード→Unicode 対応表 完成**（全1870グリフ）: `out/gfx/font/charmap/`
    （`charmap_by_code.json` が正本）。手法: 全展開→被覆選択→manga-ocr/tesseract多数決→
    字形類似度(Noto)裁定→重複解決。既知28字 28/28、469字チェックリスト 448/469、字形類似度中央値0.77。
    パイプライン: `tools/charmap_pipeline.py` 他。詳細は `out/gfx/font/charmap/README.md`。
  - **スクリプトエンジン完全解析**（実コード逆アセンブル）: `docs/scenario_engine.md` /
    `docs/scenario_control_codes.md`。制御コード引数表 `$01:A901`(4byte/エントリ)、
    Huffman+埋込ポインタの stream 消費規則、名前変数(0x101B=主人公/0x101C=ヒロイン, WRAM `$15B7`/`$15C3`)、
    句読点コード(0x1058=。/1059=」/105B=、/1060=「/1061=『/105A=』/105C=！/105D=？)、
    分岐(JMP=0x100F / 条件JMP=0x1010-13 / 選択肢=0x1050-57)、SFX/BG/フェードの同期非同期 を確定。
  - **構造化パーサ完成**: `tools/script_parser.py`（Huffman+引数+埋込ポインタを忠実消費）。
    検証: 冒頭`$05:FE79`bit7から線形デコードで冒頭文完全一致、前方クロスバンク分岐先も完全な日本語に解決。
  - **可読本文出力**: `tools/script_text.py` → `docs/scenario/scenario_<TS>_main_route.md`。
    `script_parser.parse_flow()` で**実制御フロー追従**（JMPは飛び先へ、選択肢は選択0、条件JMPは
    フォールスルー）。※線形デコードはJMP非追従で局所的に化けるため不可（ISSUES DONE参照）。
  - **charmap誤同定の手動補正**: `tools/fix_charmap_typos.py`（冪等）→ `manual_corrections.json`。
    9件修正済（聞/関/閑/移/敢/誇/劣/カ/暮）。一見誤字でもデコードずれを先に疑うこと。
  - **共通レンダラ** `tools/scenario_render.py`: セリフ(「)・段落(LINE)・場面(CLEAR)で改行（折り返しなし）、
    制御コードは半角 `[NAME 引数…]`（SFX id/音量/ポインタ等の引数を識別用に保持）、`[SP]`=グリフ0x0000。
    出力は全て `docs/scenario/` に **`scenario_<YYYYMMDDHHMMSS>_<種類>.md`**（種類=main_route/graph）で版管理。**旧版は削除せず全て残す**。
  - **分岐グラフ**: `tools/script_graph.py` → `docs/scenario/scenario_<TS>_graph.md`
    （各ノードに「流入元」=どの分岐から来たかを付記、選択肢テキストと本文を分離表示）。
  - **ポインタ解決を65816エミュで根治**: `tools/cpu65816.py`（最小65816コア）で実ROMルーチン
    `$9BBE`/`$9C18`/`$9A4A` を実行し全埋込ポインタを解決（`script_parser._resolve_pointer`）。
    `$9B06`トークン読みはPythonパーサと40/40一致を検証。線形式で化けていた選択肢opt0が
    `$05:FF2C`「どうせぼくは滑るより…」に正解。グラフ可読不能ノードが大幅減。
  - **picture-effect全83本を実ROM自動実行**: MesenCE 2.2.1 test runner＋Lua自動入力で
    実シナリオ背景まで進め、自然なworker `$03:BB08` のmailbox IDだけを差し替えて `$00–$52`を
    83/83 handler到達確認。各120 frame、WRAM/VRAM/CGRAM/OAM前後差分、PPU shadow時系列を保存。
    正本は `docs/scenario_presentation_runtime_v000.md` / `docs/scenario/disasm/presentation_observations_v000.json`。
    `$22`は旧推定と逆でINIDISP 15→0の44-frame高速暗転と実測訂正。28 IDへ実画面名を付与。
    再現器: `tools/run_presentation_lab.py`、集約: `tools/analyze_presentation_observations.py`。
  - **音声演出を実SPC/DSPで実行検証**: 無改変ROM 12,000 frameからシナリオ→CPU→APU→
    note/DSPを採取。全分岐572ノードの音声命令699引数組を抽出し、実使用selectorは
    `$01/$02/$03/$06/$07/$08/$09/$11`。レコード`$89`へ`$01→$02/$03/$08`を投入し、
    `$03F7`書込み、E0分岐後pointer、発音数の相違まで実測した。正本は
    `docs/scenario_audio_runtime_v000.md` / `docs/scenario/disasm/audio_runtime_observations_v000.json`。
    再現器: `tools/run_audio_probe.py` / `tools/run_audio_control_lab.py`。
  - 残・既知課題:
    1) 旧版で疑った先頭bitずれは、全3 rootの正規IR QAで再現せず解消扱い。
       低可読性23ノードは短文・英字・特殊ルート/charmap由来（`docs/scenario_ir_qa_v000.md`）。
    2) 開始packed cursor 3本は特定済み。3本から全到達570 basic blockを
       `docs/scenario/scenario_ir_v000.json`へ正規化済み（846辺、欠落target/復号error/重複state=0）。
    3) charmap稀な誤同定の微修正と、可読性ヒューリスティックで疑わしいノードの人手確認。
- [x] フェーズ3: 背景GFX表データ抽出（PNG）
  - `$25:8000`の全130 IDを131枚の256x224 PNGへ展開。ID `$66`のみ2 tilemap。
    `out/backgrounds/png_rom_v000/` / `background_manifest_rom_v000.json` / `background_contact_sheet_v000.png`。
  - 正規シナリオIRのBG遷移1,316 siteを対応付け（107 ID、欠落0）。
    `docs/scenario/disasm/background_scenario_usage_v000.json`。
  - 自動検証valid（130 resource/131 PNG）。仕様は`docs/background_format_v000.md`。
  - 別系統の2bpp/OAMシルエットも全758 control input / 940 frameを透過PNG化、26 animationをGIF化。
    scenario resource命令1,541 site（682 ID、欠落0）と対応済み。`docs/silhouette_format_v000.md`。
  - 背景・シルエットともPythonでROM直読化。参照中間物とのbyte一致は背景261/261、
    シルエット1,698/1,698。raw OAM描画でsprite重なりも保持。
  - BG↔シルエット対応表は771組、load 1,246 site未解決0。26 animationのうち24 controlを
    背景付き29 GIFへsubtract合成（未使用 `$102/$127` は背景なしGIFあり）。
    `docs/scenario/background_silhouette_pairs_v000.md` / `out/silhouettes/composited_animations_v000/`。
- [x] フェーズ4: 曲・効果音抽出（sequence/実SPC WAV/BRR）
  - 全195 sequence record (`$00–$C2`)と248 logical sound (`$00–$F7`)を正規catalog化。
    `docs/scenario/disasm/audio_catalog_v000.json` / `docs/audio_format_v000.md`。
  - 実SPC driver録音WAVは195/195。寿命分類は持続84、10秒以内の自然終了110、有限長1。
    持続84件は`out/audio/wav_sustained_v000/`へ各34.969秒の長尺原音を追加。
  - 全195 recordをMesenCEで実行しDSP DIR/SRCN時点のBRRを採取。388参照をSHAで150固有sampleへ
    重複排除し、個別`.brr`＋32kHz参照WAV化（LOOP 53、非LOOP 97）。
  - 全ID、raw sequence、WAV、BRR END/loop境界、SHAを自動検証しvalid。
    `docs/scenario/disasm/audio_validation_v000.json`。
  - BRR単独voiceのDSP再演器を実装。14-bit PITCH、実機Gaussian表、左右/master volume、
    8-tap FIR echo/feedback/delayを適用した150 stereo WAVを生成。
    `tools/snes_dsp.py` / `out/audio/brr_dsp_manifest_v000.json`。
  - 残: 曲・場面の人間向け意味名（ユーザー指定で技術作業の最後）。完全な内製audio rendererに
    する場合のみADSR/GAIN・sequence VM・8 voice mixの結合が残る（実SPC原音は195/195取得済み）。
- [x] フェーズ5: 抽出状況確認用HTMLシナリオplayer v000
  - pnpm 10.15.1＋Phaser 3.90.0＋esbuild。classic IIFEへbundleし、Samba上のHTMLを直接開ける。
  - `$05:FE6C`の冒頭から、談話室 `$06:84A2` / 部屋 `$08:A51A` の選択を経て
    `$06:84C8`へ収束する範囲。8 node / 548 event、BG 8、OAM 9、audio 9。
  - player pane＋VM inspector。node/event/cursor/token/引数、BG/GFX、logical sound/sequence、
    selector/presentation、event履歴、routeを表示。生成: `tools/build_scenario_player.py`、
    source: `player/`、出力: `out/scenario_player_v000/`。
  - Samba / `file://`直開きでBGが欠落しないようBG・OAM PNGをbundle内data URI化。
    会話中`$1058`は短時間waitのみ、括弧外`$1058`・閉じ括弧`$1059/$105A`・`$100E`は
    改行入力待ち、`$1025`はpage入力待ち。
    `$1000`は文中入力待ちにしない。背景/OAMは256×224全体が見えるcontain表示。
  - `$1024`はhandler `$00:B41D`が次の`$1025`まで直接消費する非表示PAGEEXECブロック。
    「ゲレンデにて」と`ペンション「シュプール」`は走査対象だが本文には描画しないようplayerを修正。
  - `$1000 SYNCWAIT`は`$00:AC39`どおり引数×10 scheduler yield。playerでも自動時間待ちを再現。
  - playerの持続音源loopは、sequence `$00`の1周期WAVへ0.1秒crossfade、他はstartup除外＋
    0.5秒crossfade済み循環WAVを使用。BGTRANS `$1027/$1029`時は旧背景のシルエットを消去。
    同じ持続sequence recordの再指定はlogical IDが異なってもno-opとし、再生位置を維持。
  - 閉じ括弧`$1059/$105A`は後続が本文・名前・句読点ならinline継続。別発話/page/選択肢/
    block終端だけ改行入力待ち。入れ子はquote stackで判定。
