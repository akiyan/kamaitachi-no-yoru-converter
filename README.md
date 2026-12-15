# kamaitachi-no-yoru-converter

利用者が所有するスーパーファミコン版『かまいたちの夜』のROMから、他機種向けの
ROMを生成する変換環境です。メガドライブ、[ゲームギア](docs/gg.md)、[MSX2](docs/msx.md) に対応します。
[ブラウザ版](web/README.md) では機種と、本編ROM・音楽を聴くためのプレイリストROMを
複数選んで書き出せます。以下は主にコマンドライン版の手順です。

このリポジトリにはROM、ROMから取り出した本文・画像・音声、生成したROMを含めません。
変換は毎回、利用者のROMだけから行います（ネットワークは要りません）。

## 生成するもの

メガドライブ版は、早期に犯人を見破る解決エンドのほか、後の周回に開く道を含めて
[全シナリオの分岐と結末](docs/branches.md) を収録します。
本文、背景、人物、効果音、フェードなどの演出はSFC ROMから変換します。BGMもSFC ROMの曲データを
FM音源（YM2612）へ変換したもので、ドラムはSFC ROMの打楽器サンプルをPCMとノイズで鳴らします
（2026-11-28にファンメイドMIDIからの変換を廃止しました。[docs/music.md](docs/music.md)）。起動時は原典と同じフレームでチュンソフトのロゴと
著作権表示を出し、タイトルへ進みます。原典と同じくタイトルの後に
しおり（3つ）を選び、名前を確かめたり入力したりしてから始めます。進行はしおりごとにメガドライブのSRAMへ保存し、
変換し直したROMでも同じ場面から再開できます。

## 必要なもの

- SFC版ROM（3 MiB、SHA-1 `4c8f357bd86f9ed909d6a89afb0dbe74913fb333`）。
  512 byteのコピーヘッダ付きも受け付けます。
- Linux（x86_64）。何も入っていないUbuntu 26.04で、下の手順だけで作り直せることを確かめています
  （[docs/verification.md](docs/verification.md#クリーンな環境から作り直す)）
- Python 3.12以上（`venv` を含む）と、`requirements.txt` で版を固定した `numpy`、`Pillow`（numpy 2.5.5が3.12以上を要る）
- `git`、`curl`、`xz-utils`、`ffmpeg`（効果音のリサンプリング）
- [mml2vgm](https://github.com/kuma4649/mml2vgm) のコンソール版 `mvcx64`（曲のコンパイル）。対応表で固定した
  revisionを `./setup-mml2vgm-linux.sh` がビルドして `vendor/mml2vgm-bin` に置く（.NET 10 SDKが必要。
  Ubuntuでは `dotnet-sdk-10.0`）。
  別の場所のものを使うときは `--mml2vgm` か `$MML2VGM` で渡す（[docs/music.md](docs/music.md#mml2vgm)）
- メガドライブのビルド環境:
  - m68k-elf toolchain：[marsdev](https://github.com/andwn/marsdev) の Linux x86_64 プレビルト v1.0.0-rc1（GCC 13.1.0）。
    既定で `$HOME/toolchains/mars` を見る（`MARSDEV` で変えられる）。
  - Java（SGDKのrescomp）と `make`・Cコンパイラ：無ければ `setup-sgdk-linux.sh` が `sudo apt-get` で
    `default-jre-headless` と `build-essential` を入れる。
  - SGDK 2.11のフォーク：`targets/md/engine/scripts/setup-sgdk-linux.sh` が、`targets/md/engine/sgdk.json` に固定した
    commitを `targets/md/engine/vendor/sgdk` へ取り出してビルドする。違うcommitのときはビルドが止まる

エミュレーター、録音・録画、FluidSynth、SoundFontは変換に使いません。

## 使い方

```sh
mkdir -p $HOME/toolchains
curl -sSfL https://github.com/andwn/marsdev/releases/download/v1.0.0-rc1/marsdev-v1.0.0-rc1-linux-x86_64.tar.xz | tar xJ -C $HOME/toolchains
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./setup-mml2vgm-linux.sh
MARSDEV=$HOME/toolchains/mars targets/md/engine/scripts/setup-sgdk-linux.sh
MARSDEV=$HOME/toolchains/mars .venv/bin/python convert.py /path/to/original.smc out/conversion-001
```

セットアップはネットワークから取得します（marsdev、mml2vgm、SGDKのフォーク、pipのパッケージ）。
変換（`convert.py`）は何も取得しません。

出力ディレクトリは新規である必要があります。主な生成物は次のとおりです。

| パス | 内容 |
|---|---|
| `build/` | メガドライブ用ROMとビルド記録 |
| `source/` | ROMの検証結果と、ROMから取り出した中間データ |
| `assets/` | MD用に変換した背景・人物・タイトル・効果音・フォント |
| `songs/` | ROMの曲データから作ったMML・XGM2と、ROMから作ったドラム波形 |
| `conversion.json` | 変換の成否と使ったツールの記録 |

主なオプション:

- `--trace-cache DIR`: 次回の変換と共用するキャッシュ（ROMの曲データのトレース）
- `--no-title` / `--title-art DIR`: タイトル演出を省く、または自作画像に差し替える
- `--md-mapper everdrive-ssf`: Extended-SSF 対応の Mega EverDrive 用。既定は標準セガマッパー（[ROMの配置と対応環境](docs/rom-layout.md#ヘッダーと対応環境)）
- `--target gg`: ゲームギア用ROM（`build/rom.gg`）を作る。SDCC（`sdcc`、`sdasz80`）が必要で、SGDKは使わない。曲はSFC ROMの曲データからmml2vgm（`--mml2vgm` に `mvcx64` の場所、または `$MML2VGM`）でPSGだけの曲にする
- `--target msx`: MSX2（VRAM 128 KiB、MSX-MUSIC前提）用ROM（`build/rom.rom`、ASCII16）を作る。今は起動時のロゴ、著作権表示、タイトル、しおりと名前の確認（名前の入力はまだ）の後、固定ルートの本文を原典の組版で背景とフェードの上に出し、BGMをMSX-MUSICとPSGで、効果音を原典の記録からPSG向けに組み立てて鳴らし、しおりをFM-PACのSRAMに保存するまで（MSX-MIDI版はブランチ `msx-midi`。[docs/msx.md](docs/msx.md)）

生成物はROM由来の内容を含むため、`out/` など管理外の場所に置き、公開しないでください。

## 音楽

**BGMは全機種、SFC ROMの曲データから変換します。** 原典のサウンドドライバのシーケンスをトレースし、機種ごとに
MMLを書いて [mml2vgm](https://github.com/kuma4649/mml2vgm) でVGMにします（MDはXGM2、GGはPSGだけ、MSXはMSX-MUSIC
＝YM2413とPSG）。GG版が2026-11-27、MD版が2026-11-28、MSX版が2026-11-29にこの方式になり、
**ファンメイドMIDIからの変換は廃止しました**（取得も変換も行いません）。

曲ごとの割り当て（どの声部をどのチャンネルに、どの音色で、どの音量で）は
[data/audio/early-solution-music.json](data/audio/early-solution-music.json) で管理します。
詳しくは [docs/music.md](docs/music.md)、[docs/gg.md](docs/gg.md)、[docs/msx.md](docs/msx.md) を参照してください。

## 構成

| パス | 内容 |
|---|---|
| `convert.py` | ROMから対象機種のROMまでを一括で行う入口 |
| `converter/common/` | 機種に依存しない処理（ROM検証、ルート解決、効果音合成、LHA展開） |
| `converter/md/` | メガドライブ向けの素材変換とビルド |
| `targets/md/engine/` | メガドライブ側のランタイム（SGDK） |
| `converter/gg/`、`targets/gg/engine/` | ゲームギア向けの変換とランタイム（SDCC） |
| `converter/msx/`、`targets/msx/engine/` | MSX2向けの変換とランタイム（SDCC、Z80）。作り始めの段階（[docs/msx.md](docs/msx.md)） |
| `decoder/` | SFC ROMの解析ツールと解析文書。SPC700/S-DSPの再現もここにある |
| `data/` | ルート定義、音楽対応表、効果音のループ位置などの手作業データ |
| `docs/` | 変換の仕組みと形式の説明 |
| `tests/` | ROMを使わない単体テスト |

## 動作確認

```sh
python3 -m unittest discover -s tests
```

生成したROMの実行確認には、録画・音声取得・SRAM保存の制御を追加した
[BlastEMのフォーク](https://github.com/akiyan/blastem)（`akiyan` ブランチ）を使います。
ゲームギア版は [MesenCEのフォーク](https://github.com/akiyan/MesenCE)（`akiyan` ブランチ）のヘッドレス実行で確かめます。
変換処理自体はエミュレーターに依存しません。手順は [docs/verification.md](docs/verification.md) を参照してください。

## 文書

- [変換の流れ](docs/pipeline.md)
- [音楽](docs/music.md)
- [効果音の合成](docs/sound-effects.md)
- [固定ルート](docs/route.md)
- [起動からタイトルまで（ロゴと著作権表示）](docs/boot-sequence.md)
- [タイトルの血文字演出](docs/sfc-title-sequence.md)
- [表示と演出](docs/runtime.md)
- [スタッフロール](docs/staff-roll.md)
- [進行セーブの形式](docs/save-format.md)
- [ROMの配置とマッパー](docs/rom-layout.md)
- [実行確認](docs/verification.md)
- [ゲームギア版](docs/gg.md)

## ライセンス

Copyright (c) 2026 akiyan

このコンバーターのコード（ブラウザ版・各機種のランタイムを含む）は、
[GNU General Public License バージョン3](LICENSE) のみ（`GPL-3.0-only`）で提供します。
従来のMITライセンスで提供した版は、引き続きその条件で利用できます。

原作のROMやそこから取り出したデータの権利は含みません。生成したROMの配布を許可するものではありません。
第三者のコードやフォントなどにはそれぞれのライセンスが適用されます（[第三者のライセンスと旧版の通知](THIRD_PARTY.md)）。
