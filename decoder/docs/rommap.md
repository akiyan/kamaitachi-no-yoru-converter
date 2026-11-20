# かまいたちの夜 (SFC) ROM 解析メモ

## ROM 基本情報（確定）
| 項目 | 値 |
|---|---|
| ファイル | `original.smc` 3,145,728 byte (3MB / 24Mbit, unheadered) |
| マッピング | LoROM / SlowROM (内部ヘッダ map byte `0x20`) |
| 内部タイトル | `KAMAITACHI NO YORU` |
| SRAM | 8KB + バッテリ |
| MD5 | `efe8a1e8fbd0c05d1f515e2227e48d11` |
| SHA-1 | `4c8f357bd86f9ed909d6a89afb0dbe74913fb333` |
| No-Intro CRC32 | `71c631aa` |

LoROM 変換: `file = bank*0x8000 + (addr&0x7FFF)`（`tools/romlib.py`）。

## バンク別エントロピー推定マップ
| 領域(file) | バンク | エントロピー | 推定内容 |
|---|---|---|---|
| 0x000000–0x02FFFF | $00–$05 | 4.7–6.9 | プログラムコード(65816)+テーブル |
| 0x030000–0x06FFFF | $06–$0D | 7.97 | 圧縮グラフィック(背景画像本体) |
| 0x070000–0x23FFFF | $0E–$47 | 7.0–7.6 | 圧縮スクリプト＋グラフィック混在 |
| 0x240000–0x2EFFFF | $48–$5D | 5.1–6.0 | 音声(BRRサンプル)らしい一様分布 |
| 0x2F0000–末尾 | $5E– | — | 0x2000刻みのポインタ/ディレクトリ表＋パディング |

※「全葉パターン」誤検出した 0x14316($02:C316) 付近は `AAAA/FFFF` のグラフィックデータ。

## データ形式（前作・弟切草=同エンジンの解析より判明、refs/ 参照）
- **テキスト = Huffman圧縮スクリプト**（エンジン全容は `docs/scenario_engine.md` / `docs/scenario_control_codes.md`）
  - 左右2配列の木をビット列で辿る（葉=MSB1で文字コード, 内部=次オフセット）。木は `$01:8B6E`/`$01:9952`、root byte offset `$0DE2`。ビット列はLSB-first。
  - **制御コード**は token `>= 0x1000`、`idx = token & 0xFFF`、引数表 **`$01:A901`**（4byte/エントリ: byte0=効果id/選択肢判定, byte1=引数構造 count=byte1&3＋型ビット, byte3=テキストフロー実行のジャンプ表index）。
  - 分岐: 無条件JMP=`0x100F` / 条件JMP=`0x1010–13` / 選択肢=`0x1050–57`。**埋め込みポインタは実ROMルーチン `$00:9BBE`/`$9C18`/`$9A4A` を65816エミュ(`tools/cpu65816.py`)で解決**。
  - 名前変数: `0x101B`=主人公(WRAM `$15B7`) / `0x101C`=ヒロイン(`$15C3`)、描画 `$00:9F63`、作業buf `$1656`。
  - 句読点コード `0x1058–0x1061`(。」』、！？「『) は `$00:9F3F` が `$01:83BC`→`$01:AC11` でグリフ展開。音声ID追跡方針は **`$01:BBCB[id]` 最上位ビット**（`$00:A9F7`）。
  - 冒頭本文アンカー = **`$05:FE79` bit7**。実開始packed cursor 3本は
    `$2F:E708` / `$2F:E80D` / `$2F:F189`（展開後 `$05:FCE2` / `$05:FD02` / `$05:FE32`）。
    全分岐の移植用IRは`docs/scenario/scenario_ir_v000.json`。
  - 抽出: `tools/script_parser.py`(`parse_flow`でフロー追従)・`script_text.py`(本文)・`script_graph.py`(分岐グラフ) → `docs/scenario/`。
- **フォント = 1bpp 可変幅高 ビットパッキング**
  - 幅ビットマスク表 `8000,C000,…,FFFE,FFFF` を **`$01:85C3`(file 0x85C3)** に確認 → フォント描画ルーチンはバンク$01。
  - 文字グループ数は53、合計 **1870字（コード 0x0001–0x074E）**。`$01:A736`=グループ文字数、`$01:A7A0`=幅/高さ（下位4bit=幅,上位4bit=高さ）、`$01:A80A`=24bit LoROMフォントデータポインタ×53。
  - **グリフ画素本体（ビットマップ）は bank $05 = file `0x28000`–`0x2FCD4`（`$05:8000`–`$05:FCD4`）** に53グループ連続配置（例 group0=$05:8000 11×12×101字 / group2=$05:87BB 11×13×1465字）。読取は `tools/render_huffman_preview.py` の `Font`。
  - テキストコード＝グリフコード（Huffman葉の値）。`code-1` を53グループの文字数で割り当て。コード→Unicode表は `out/gfx/font/charmap/charmap_by_code.json`（正本）、手動補正は `tools/fix_charmap_typos.py`。
  - **エクスポート/受け渡し（→ `~/genesis-novel` 等）**: `tools/export_font.py` で全1870字を
    `out/gfx/font/kamaitachi_rom_font.bdf`(ENCODING=グリフコード)・`.pcf`・`kamaitachi_font_metadata.json`・`kamaitachi_font_raw.bin` 化。
    文字→コード表 `out/gfx/font/charmap/kamaitachi_charmap_full.json` は `tools/export_charmap_full.py` で
    `charmap_by_code.json` から再生成（補正反映、1688字）。genesis-novel はこの **BDF＋full.json＋metadata** の3点を使う。
- **背景/シルエット = 独自タイルセット/タイルマップ圧縮 + LZSS**
  - かまいたち固有のデコンプ実装が refs/kamaitachi-sfc-english に存在（4bpp, ビットプレーンRLE等。`TileCompConstants.java`）。
  - 背景ポインタ表は file `0x128000`。**130エントリ（ID `$00–$81`）**、1エントリ9byteで、順に palette / tilemap / tileset の24bit LoROMポインタ。
  - palette先頭1byteはrow mask（bit7→CGRAM row 0、…、bit0→row 7）。set bitごとに15色のBGR15列が続き、色0は暗黙。全130件でmaskとpayload長が一致。
  - `tools/decompress_backgrounds.py`でROM直読し、`render_backgrounds.py --all`で全件を256x224 PNG化。ID `$66`のみtilemapが2面あり、**130資源・131画像**。manifestは`out/backgrounds/background_manifest_rom_v000.json`。
  - シナリオIRの`$1027/$1029` 1,316箇所を背景IDへ結合し、107 IDを参照、欠落0。`docs/scenario/disasm/background_scenario_usage_v000.json`。
  - 完全仕様・検証は`docs/background_format_v000.md`。背景表とは別に2bpp/OAMのシルエット系がある。
  - シルエットはROM直読で全758 control input / 940 raw OAM frameを透過PNG化し、複数step 26本をGIF化。シナリオgraphics命令1,541 site・682 IDとの対応も欠落0。`docs/silhouette_format_v000.md`。
  - BG↔シルエットは771組（load 1,246、未解決0）。animation 24 controlを背景付き29 GIFへsubtract合成。`docs/scenario/background_silhouette_pairs_v000.md`。
- **音声 = SPC700ドライバ + 効果音シーケンス + BRRサンプル領域**
  - 効果音ID表は `$00:DE16`(file `0x005E16`) から195件。
  - 効果音シーケンス本体は `$23:82EC`(file `0x1182EC`) から可変長195件、終端は `$24:F2C8`(file `0x1272C8`)。
  - file `0x240000–0x2EFFFF` はBRRサンプルを含む生サウンドブロック。file `0x2F0000` 以降はサウンドディレクトリ/チャンク表らしい。
  - `tools/extract_sfx.py` で `out/audio/sfx_sequences/*.bin` とmanifest、サウンドブロック原本を抽出できる。
  - 全195 sequence / 248 logical sound / 実SPC WAV / 寿命 / selector / BRRを
    `docs/scenario/disasm/audio_catalog_v000.json`へ統合。持続84件は各34.969秒の原音WAVあり。
  - 全recordのDSP SRCNを実行観測し388参照→150固有BRR（LOOP 53）を個別`.brr`/WAV化。
  - 150 BRRを14-bit PITCH・実機Gaussian・signed volume・8-tap FIR echo対応の単独DSP voice経路でstereo WAV化。
    完全仕様は`docs/audio_format_v000.md`。

## 確認済みアドレス（かまいたち本ROM）
| 内容 | file | LoROM |
|---|---|---|
| フォント幅ビットマスク表 | 0x85C3 | $01:85C3 |
| フォント関連テーブル群 | 0x8580–0x86xx | $01:8580– |
| Huffman right tree | 0x8B6E | $01:8B6E |
| Huffman left tree | 0x9952 | $01:9952 |
| Huffman root byte offset | — | $0DE2 |
| Huffman 1トークン読取 | 0x1B06 | $00:9B06 |
| メインデコードループ | 0x1A06 | $00:9A06 |
| 引数読取ディスパッチ | 0x1A81 | $00:9A81 |
| 汎用/選択肢 引数読取 | 0x1ADE / 0x1AA6 | $00:9ADE / $00:9AA6 |
| 埋込ポインタ読取/確定 | 0x1BBE / 0x1C18 | $00:9BBE / $00:9C18 |
| ビットリーダ初期化(開始点展開) | 0x1A4A | $00:9A4A |
| 名前描画ハンドラ | 0x1F63 | $00:9F63 |
| 句読点グリフ展開ハンドラ | 0x1F3F | $00:9F3F |
| 制御コード引数表 | 0xA901 | $01:A901 |
| 効果コマンドハンドラ表 | 0x3490 | $00:B490 |
| 句読点展開 索引/グリフ表 | 0x83BC / 0xAC11 | $01:83BC / $01:AC11 |
| SFX同期フラグ/音源id表 | 0xBBCB | $01:BBCB |
| フォント group count table | 0xA736 | $01:A736 |
| フォント width/height table | 0xA7A0 | $01:A7A0 |
| フォント data pointer table | 0xA80A | $01:A80A |
| フォント グリフ画素本体 | 0x28000–0x2FCD4 | $05:8000–$05:FCD4 |
| シナリオ冒頭 開始点 | 0x2FE79 (bit7) | $05:FE79.7 |
| 背景 graphics pointer table | 0x128000 | $25:8000 |
| 効果音 ID table | 0x005E16 | $00:DE16 |
| 効果音 sequence data | 0x1182EC–0x1272C7 | $23:82EC–$24:F2C7 |
| サウンド raw block | 0x240000–0x2EFFFF | $48:8000–$5D:FFFF |
| サウンド directory/table | 0x2F0000– | $5E:8000– |

## ツール（tools/）
- `romlib.py` … ROM読込・LoROM変換
- `disasm65816.py` … 調査用の簡易65816逆アセンブラ（M/X即値幅を線形追跡）
- `dump_huffman_tokens.py` … 本作のHuffman木でトークン列をダンプ
- `render_huffman_preview.py` … Unicode表なしで、ROM内フォントを使ってHuffman本文を画像化
- `export_font.py` … ROM内フォント全グリフをBDF/PCFとメタデータに出力（→ genesis-novel受け渡し用）
- `export_charmap_full.py` … `charmap_by_code.json`(コード→字)から `kamaitachi_charmap_full.json`(字→コード)を再生成
- `fix_charmap_typos.py` … 実グリフ確認済みのcharmap誤同定を補正（冪等, ログ=manual_corrections.json）
- **シナリオ抽出**: `cpu65816.py`(最小65816エミュ, ポインタ実機解決) / `script_parser.py`(忠実消費・`parse_flow`フロー追従) /
  `scenario_render.py`(共通整形) / `script_text.py`(本文) / `script_graph.py`(分岐グラフ) / `build_scenario.py`(一括再生成)
- `build_web_font_sample.py` … ROMフォントをピクセルアウトライン化したWOFF/TTF確認用Webフォントとサンプル画像を生成
- `decompress_backgrounds.py` / `render_backgrounds.py` … ROMから全130背景GFXを展開し131 PNGとmanifest生成
- `analyze_scenario_background_usage.py` … `$1027/$1029`のBG IDを正規シナリオIRから全抽出し背景manifestへ結合
- `validate_backgrounds.py` … 全131 PNGの寸法・色・tile/palette参照・シナリオ参照整合性を検証
- `decompress_silhouettes.py` / `render_silhouettes.py` / `render_silhouette_animations.py` … ROMから全2bpp/raw OAM frameを透過PNG化しconstruction列をGIF化
- `analyze_background_silhouette_pairs.py` / `render_background_silhouette_animations.py` … BG対応表とsubtract合成animation生成
- `analyze_scenario_silhouette_usage.py` / `validate_silhouettes.py` … paged graphics命令との対応付けと全940 frame検証
- `extract_sfx.py` … 効果音ID表・効果音シーケンス・rawサウンドブロックを抽出
- `build_audio_catalog.py` / `validate_audio_catalog.py` … 全音声層の正規catalog化と整合性検証
- `record_sustained_wavs.py` … 持続84 recordを実SPC driverで長尺原音録音（中断再開可）
- `run_brr_probe.py` / `mesen_brr_probe.lua` … 全record実行時のDSP DIR/SRCNからBRRを採取
- `extract_brr_samples.py` … BRR重複排除、整数filter復号、個別BRR/WAV/loop manifest生成
- `snes_dsp.py` / `render_brr_dsp.py` … BRRをPITCH/Gaussian/volume/FIR echo付き単独DSP voiceとして再演
- `validate_portability.py` … ROM直読GFX、対応表、animation、DSP WAVを横断検証
- `render_sfx_wavs.py` … 効果音シーケンスから試聴用WAVを生成
- `record_sfx_wavs.py` … RetroArch/Snes9xで本作SPCドライバを実行し、効果音IDごとの実録音WAVを生成
- `trim_sfx_wavs.py` … 実録音WAVの前後無音を除去し、HTMLプレイヤー用manifestを更新
- `build_sfx_waveforms.py` … HTMLプレイヤー用の波形サムネイル/詳細波形データをmanifestへ追加
- `build_sfx_rate_modes.py` … 13.3kHz版WAVを生成し、プレイヤー用manifestへ再生レートモードを追加
- `find_structures.py` … 各種シグネチャ探索（幅マスク表など）
- `huff_find.py` / `huff_validate.py` … Huffman木の構造検出（弟切草モデル。かまいたちには未適合）
- `find_huff_routine.py` … BD命令オペランドから木を逆引き（同上）

背景PNG生成例:

```sh
cd refs/kamaitachi-sfc-english
mkdir -p rom
ln -sf /home/akiyan/kamaitachi-decode/original.smc 'rom/Kamaitachi no Yoru (Japan).sfc'
javac $(find src -name '*.java')
java -cp src tilesets.decompression.KamaitachiTileDumper
java -cp src tilemaps.decompression.KamaitachiTilemapDumper
cd /home/akiyan/kamaitachi-decode
PYTHONPATH=tools .venv/bin/python tools/render_backgrounds.py --all
.venv/bin/python tools/analyze_scenario_background_usage.py
.venv/bin/python tools/validate_backgrounds.py
```

## 参照資料（refs/, git管理外）
- `ButThouMust/kamaitachi-sfc-english` … 本作の解析ノート（シルエット/タイル圧縮の実装あり）
- `ButThouMust/otogirisou-tools` … 前作の完全ツール群＋逆アセンブル(DiztinGUIsh)＋形式ノート
  - `notes/decompression - huffman code.txt` ほか（Huffman/フォント/ポインタ/制御コードの詳細）
- ※著者はLLM不使用を明記。**翻訳成果物は流用せず、フォーマット文書としてのみ参照**。
