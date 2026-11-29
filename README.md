# kamaitachi-no-yoru-converter

利用者が所有するスーパーファミコン版『かまいたちの夜』のROMから、他機種向けの
ROMを生成する変換環境です。現在の対象はメガドライブで、ゲームギア版を作り始めています
（今は起動時のロゴ、著作権表示、タイトル、しおりと名前の確認・名前の入力、本文と背景・人物・画面演出、犯人の名前入力、BGMと効果音（PSG）、スタッフロール、結末で終わる分岐（透が刺される結末）まで。しおりへの保存はまだ。[docs/gg.md](docs/gg.md)）。

このリポジトリにはROM、ROMから取り出した本文・画像・音声、生成したROM、MIDIデータを
含めません。変換は毎回、利用者のROMから行います（MSX版だけは、下記のファンメイドMIDIの配布元からも取得します）。

## 生成するもの

早期に犯人を見破り、追加の犠牲者が出ない解決エンドまでの固定ルートを最後まで再生する
メガドライブ用ROMです。選択肢は固定ルートの項目で進み、分岐を入れた選択肢（序盤の部屋の場面）では
別の項目を選んで、その場面から固定ルートへ戻れます。結末の後は原典と同じスタッフロールを流します。
本文、背景、人物、効果音、フェードなどの演出はSFC ROMから変換します。BGMもSFC ROMの曲データを
FM音源（YM2612）へ変換したもので、ドラムはSFC ROMの打楽器サンプルをPCMとノイズで鳴らします
（2026-11-28にファンメイドMIDIからの変換を廃止しました。[docs/music.md](docs/music.md)）。起動時は原典と同じフレームでチュンソフトのロゴと
著作権表示を出し、タイトルへ進みます。原典と同じくタイトルの後に
しおり（3つ）を選び、名前を確かめたり入力したりしてから始めます。進行はしおりごとにメガドライブのSRAMへ保存し、
変換し直したROMでも同じ場面から再開できます。

## 必要なもの

- SFC版ROM（3 MiB、SHA-1 `4c8f357bd86f9ed909d6a89afb0dbe74913fb333`）。
  512 byteのコピーヘッダ付きも受け付けます。
- Python 3.10以上と `numpy`、`Pillow`
- `ffmpeg`（効果音のリサンプリング）
- [mml2vgm](https://github.com/kuma4649/mml2vgm) のコンソール版 `mvcx64`（曲のコンパイル）。対応表で固定した
  revisionを `./setup-mml2vgm-linux.sh` がビルドして `vendor/mml2vgm-bin` に置く（.NET SDKが必要）。
  別の場所のものを使うときは `--mml2vgm` か `$MML2VGM` で渡す（[docs/music.md](docs/music.md#mml2vgm)）
- MSX版のみ: [midi2vgm](https://github.com/akiyan/midi2vgm) のcheckout（`vendor/midi2vgm`。対応表で固定したrevisionをその履歴から取り出して使う。[docs/music.md](docs/music.md#midi2vgm)）
- メガドライブのビルド環境: m68k-elf toolchain（marsdev）、Java（SGDKのrescomp）、
  SGDK 2.11（`targets/md/engine/scripts/setup-sgdk-linux.sh` が `targets/md/engine/vendor/sgdk` へ用意）
- MSX版のみ: MIDIを取得するためのネットワーク接続（取得したアーカイブは再利用できます）。MD版・GG版の変換に
  ネットワークは要りません

エミュレーター、録音・録画、FluidSynth、SoundFontは変換に使いません。

## 使い方

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
git clone https://github.com/akiyan/midi2vgm vendor/midi2vgm
MARSDEV=$HOME/toolchains/mars targets/md/engine/scripts/setup-sgdk-linux.sh
MARSDEV=$HOME/toolchains/mars .venv/bin/python convert.py /path/to/original.smc out/conversion-001
```

出力ディレクトリは新規である必要があります。主な生成物は次のとおりです。

| パス | 内容 |
|---|---|
| `build/` | メガドライブ用ROMとビルド記録 |
| `source/` | ROMの検証結果と、ROMから取り出した中間データ |
| `assets/` | MD用に変換した背景・人物・タイトル・効果音・フォント |
| `songs/` | ROMの曲データから作ったMML・XGM2と、ROMから作ったドラム波形 |
| `conversion.json` | 変換の成否と使ったツールの記録 |

主なオプション:

- `--download-cache DIR`: 次回の変換と共用するキャッシュ（ROMの曲データのトレース。MSX版ではMIDIアーカイブも）
- `--no-title` / `--title-art DIR`: タイトル演出を省く、または自作画像に差し替える
- `--target gg`: ゲームギア用ROM（`build/rom.gg`）を作る。SDCC（`sdcc`、`sdasz80`）が必要で、SGDKは使わない。曲はSFC ROMの曲データからmml2vgm（`--mml2vgm` に `mvcx64` の場所、または `$MML2VGM`）でPSGだけの曲にする
- `--target msx`: MSX2（VRAM 128 KiB、MSX-MUSIC前提）用ROM（`build/rom.rom`、ASCII16）を作る。今は起動時のロゴ、著作権表示、タイトル、しおりと名前の確認（名前の入力はまだ）の後、固定ルートの本文を原典の組版で背景とフェードの上に出し、BGMをMSX-MUSICとPSGで、効果音を原典の記録からPSG向けに組み立てて鳴らし、しおりをFM-PACのSRAMに保存するまで（MSX-MIDI版はブランチ `msx-midi`。[docs/msx.md](docs/msx.md)）

生成物はROM由来の内容を含むため、`out/` など管理外の場所に置き、公開しないでください。

## 音楽

MD版とGG版のBGMは、SFC ROMの曲データから変換します（[mml2vgm](https://github.com/kuma4649/mml2vgm) でVGMにし、
MDはXGM2、GGはPSGだけで鳴らす）。MD版は2026-11-28に全曲がこの方式になり、ファンメイドMIDIからの変換を廃止しました。
MSX版のBGMは、[かまいたちの夜MIDIの部屋](https://kamamidi.otogirisou.com/) で配布されている
ファンメイドMIDIを使います（こちらもROMの曲データへ移す予定）。原典のBGM制御番号と、配布アーカイブのURL・収録ファイル・
SHA-256の対応表を [data/audio/early-solution-music.json](data/audio/early-solution-music.json)
で管理し、変換時に取得したデータが表と一致することを確認します。

配布元は利用条件として、MIDIデータのみの二次配布の禁止、使用時の事後報告（BBSやメール）の
お願い、使用目的に合わせた改編の自由を示しています。このリポジトリはMIDIを同梱せず、
取得したMIDIは利用者の出力ディレクトリにだけ置きます。生成物を配布・公開する場合は
配布元の条件に従ってください。詳しくは [docs/music.md](docs/music.md) を参照してください。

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

このリポジトリのコードはMITライセンスです（[LICENSE](LICENSE)）。ゲームROM、ROMから
取り出したデータ、生成物、MIDIデータには適用されません。同梱・利用する外部ソフトウェアは
[THIRD_PARTY.md](THIRD_PARTY.md) を参照してください。
