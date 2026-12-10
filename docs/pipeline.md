# 変換の流れ

`convert.py ROM OUTPUT` は利用者のSFC ROMを入力にし、早期解決ルートのメガドライブ用ROMを
`OUTPUT/build/` に生成します。音楽も含めて、すべてその場でROMから取り出します（2026-11-29に
ファンメイドMIDIを全機種で廃止したので、変換は外部から何も取得しません）。
事前に抽出したデータ、録音、エミュレーターの実行には依存しません。

```sh
python3 convert.py /path/to/original.smc out/conversion-001 --trace-cache out/cache
```

`--trace-cache` はROMのトレースを run をまたいで使い回すためのものです。

## 入力の確認

ROMは3 MiB、SHA-1 `4c8f357bd86f9ed909d6a89afb0dbe74913fb333` の版に対応します。
512 byteのコピーヘッダは取り除いて扱います。未対応のROMは出力ディレクトリを作る前に拒否します。
既存の出力ディレクトリは上書きしません。

## 段階

| 段階 | 処理 | 主なコード |
|---|---|---|
| 1. 解析 | `decoder/` のツールを `OUTPUT/source/` へ写し、シナリオIR、フォント、背景、人物をROMから取り出す。固定ルートの選択を照合し、通過するイベントと起動時のシナリオノードを並べる | `converter/common/prepare_source.py`、`converter/common/extract_route.py` |
| 2. 音楽 | ROMの曲データをドライバ上でトレースし、mml2vgmのMMLを書いてXGM2へ変換する（全曲。`md_parts` のない曲が道に出たらビルドを止める） | `converter/md/md_music.py`、`converter/common/rom_mml.py` |
| 3. しおりと名前 | 既定の名前、名前入力の文字表、メニューの文字の帯、しおりとペンションの絵をROMから取り出す | `converter/md/build_profile.py` |
| 4. スタッフロール | 行の並び、文字列、24×24の字をbank `$5E` から取り出し、8×8の1bppタイルにする | `converter/common/staff_roll.py` |
| 5. 背景 | 39背景、著作権表示、名前の画面のペンションをMDのタイル・パレットへ変換する（[backgrounds.md](backgrounds.md)） | `converter/md/build_route_backgrounds.py` |
| 6. タイトル | 血文字演出のタイルと段階ごとのパレットを作る。起動時のロゴは、ROMのロゴの処理をPythonの65816で実行して作る（[boot-sequence.md](boot-sequence.md)） | `converter/md/build_title.py`、`converter/common/boot_logo.py`、`converter/md/build_logo.py` |
| 7. 人物 | OAMのシルエットをMDのマスクへ変換する | `converter/md/build_route_silhouettes.py` |
| 8. 効果音 | ROMのサウンドドライバをPythonのSPC700/S-DSPで動かして合成し、MDのPCMへ変換する | `converter/common/render_route_sfx.py`、`converter/md/build_route_sfx.py` |
| 9. フォント | 原典の字形をそのまま使い、UI用の字形を加える | `targets/md/engine/scripts/port_font.py` |
| 10. ビルド | ルートIRをランタイムのデータへ変換し、背景と人物をマッパーのページに詰め、SGDKでROMを作る（[rom-layout.md](rom-layout.md)） | `converter/md/build_rom.py`、`targets/md/engine/build.sh`、`targets/md/engine/scripts/rom_banks.py` |

段階1の後に音楽を作るのは、曲の不備（`md_parts` のない曲、mml2vgmの失敗）を時間のかかる変換より先に
見つけるためです。段階8の合成結果は `OUTPUT/source/out/audio/route-renders.json` に
レンダラーのハッシュ付きで記録し、同じ出力ディレクトリ内では再利用します。

## 手作業のデータ

`data/` にはROMから自動では決められない選択と調整だけを置きます。ROM由来の本文や素材は置きません。

| ファイル | 内容 |
|---|---|
| `data/routes/early-solution.json` | 固定ルートの選択（原典のcursor、選択番号、target、終点） |
| `data/routes/ui-glyphs.json` | UIで使う字形の文字コード |
| `data/audio/early-solution-music.json` | 曲の対応表：ROMの曲データの長さ・周回・声部とチャンネルの割り当て（`rom_songs`、`rom_samples`）と、どの音をどこで鳴らすか（`bgm`、`jingles`、`selections`、`sections`、`screens`） |
| `data/audio/gg-sfx.json` | ゲームギア版の効果音で和音に使う矩形の数と音量の調整 |
| `data/audio/early-solution-sfx.json` | 効果音のループ位置、選択音の切り替え時刻 |
| `data/audio/pcm-levels.json` | 効果音とBGMの音量の釣り合い |
| `data/config/` | 背景の量子化とフェード時間の調整値 |

## 出力

| パス | 内容 |
|---|---|
| `source/` | ROMの複製、解析ツールの複製、抽出した中間データ、ルートIR |
| `songs/` | ROMの曲データから作ったMML・XGM2・PCM、`manifest.json` |
| `assets/` | MD用の背景・人物・タイトル・効果音・フォント |
| `build/` | 生成ROMとビルド記録（ROMのサイズ、固定の部分の残り、ページ数、使用したソースの状態） |
| `conversion.json` | 段階の成否、対象機種、エラー |

生成物はROM由来の内容を含むため、公開物に含めないでください。

## ゲームギア

`--target gg` は段階1の後に、ROMの曲データをmml2vgmでPSGの曲にし（`converter/gg/gg_music.py`）、
原典の音源ドライバを動かして効果音をPSGの列にし（`converter/gg/gg_sfx.py`）、
スタッフロールをページにし（`converter/gg/gg_credits.py`）、
起動時のロゴ、著作権表示、タイトルをGGのVDPへの書き込み列にし（`converter/gg/gg_boot.py`）、
本文（選択肢と犯人の名前入力を含む）と名前の入力の字形と本文の命令を作り（`converter/gg/gg_text.py`）、しおり・名前の確認・
名前の入力（犯人の名前入力を含む）の画面とデータをパックにし（`converter/gg/gg_profile.py`、名前の配置と入力の画面は
`converter/gg/gg_names.py`）、
背景と人物の状態の絵を作り（`converter/gg/gg_scene.py`）、
降雪のパターンとスプライトの表を手続き的に作り（`converter/gg/gg_snow.py`）、
SDCCでランタイムをビルドしてROMにします（`converter/gg/gg_rom.py`）。段階3〜10は行いません。
出力は `assets/music/`（PSGのVGM、曲の列と記録）、`assets/sfx/`（効果音の列と記録）、`assets/credits/`（ページの切り替えのセルと記録）、`assets/boot/`（書き込み列と記録）、
`assets/text/`（字形、本文の命令、記録）、`assets/profile/`（画面のパックと記録）、
`assets/scene/`（状態の記録、タイル、確認用の絵）、`assets/snow/`（降雪の表、パターン、記録）と
`build/`（`rom.gg`、`symbols.txt`、`build.json`）。
詳しくは [gg.md](gg.md) を参照してください。

## 機種の追加

機種に依存しない処理は `converter/common/` にあります。ゲームギアなど次の対象では、
`converter/<target>/` に素材変換、`targets/<target>/` にランタイムを置き、`convert.py` の
`TARGETS` に加えます。
