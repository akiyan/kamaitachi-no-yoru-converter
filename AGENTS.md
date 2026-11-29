# AGENTS.md

SFC版『かまいたちの夜』のROMから他機種向けROMを作る変換環境です。概要は
[README.md](README.md)、処理の流れは [docs/pipeline.md](docs/pipeline.md) を読んでください。
`CLAUDE.md` はこのファイルの別名です。

## 公開前提の制約

- 最終的に公開リポジトリにする。ROM、ROMから取り出した本文・画像・音声・フォント、
  生成ROM、SRAM、MIDI/VGM、録画・録音をcommitしない。`.gitignore` の除外を緩めない。
- 本文を文書・テスト・コードに書くのは、検証や説明のための短い引用に限る。
  テストは合成データで書き、ROMが必要な確認はローカルの出力で行う。
- 外部への連絡やROMの送信は、利用者が依頼した場合に限る。

## 変換の方針

- ビルドはSFC ROMだけから素材を作る。音楽以外に、事前に抽出したデータや録音を前提にしない。
- 変換パイプラインでエミュレーターを実行しない。効果音は `decoder/tools/` のSPC700/S-DSPで
  ROMのサウンドドライバを動かして合成する。録音・録画・Xvfbを依存に加えない。
- **BGMは全機種、SFC ROMの曲データからmml2vgmで作る**（[docs/music.md](docs/music.md)、[docs/gg.md](docs/gg.md)、
  [docs/msx.md](docs/msx.md)）。曲のコードは機種ごとに分ける：MDは `converter/md/` と `converter/common/rom_mml.py`、
  GGは `converter/gg/gg_mml.py`、MSXは `converter/msx/msx_mml.py`。トレース（`converter/common/rom_song.py`）は共通。
  **ファンメイドMIDIは廃止した**（2026-11-28のユーザー指示。MDが2026-11-28、GGが2026-11-27、MSXが2026-11-29に移り、
  2026-11-29に取得・変換のコードと対応表のMIDIの項目を外した）。変換は外部から何も取得せず、
  曲の `md_parts`／`gg_parts`／`msx_parts` がない音が道に出たらビルドを止める。
- mml2vgmのコンソール版（`mvcx64`）のrevisionは対応表の `mml2vgm.revision` に固定する（2026-11-29のユーザー指示。
  `./setup-mml2vgm-linux.sh` がビルドし、`converter/common/mml2vgm.py` が `REVISION` を読んで違えば止める）。
  曲の音量はそのrevisionの出力に合わせて調整してあるので、固定を動かしたら測り直して調整し直す。
- 対応表（`data/audio/early-solution-music.json`）に残るのは**道の事実**だけ：どの音をBGMとして鳴らすか（`bgm`、
  `rom_bgm`）、ジングル（`jingles`）、曲の途中から始める版（`selections`）、2部に分かれる曲（`sections`）、
  画面の曲（`screens`）、音ごとのテンポ（`tempo`）、$1046が待つ印（`bgm_markers`）、曲そのもの（`rom_songs`、
  `rom_samples`）。各項目の `song` はビルドが埋める。
- 対象は早期解決ルート（美樹本を見破り追加の犠牲者が出ない結末）を完走するROM。
  田中は犯人が使う名で、美樹本と同一人物。固定ルートから外れて戻る分岐を、ルート定義の `branches` で
  一つずつ加える（2026-11-22から、序盤の部屋の場面。[docs/route.md](docs/route.md)）。
- 機種に依存しない処理は `converter/common/`、機種固有の処理は `converter/<target>/` と
  `targets/<target>/` に置く。ゲームギアの次にMSX2（MSX-MUSIC前提、[docs/msx.md](docs/msx.md)）を作り始めた。

- 例外的な対応ではなく、汎用的な対応を目指す（2026-11-26のユーザー指示）。場面ごとの条件や定数で合わせる前に原典の仕組みを調べ、
  同じ命令がどこに出ても正しく動く形にする。コードのない命令は黙って捨てない：MDのコンパイラは、意図して省く命令を理由つきの表
  （`targets/md/engine/scripts/port_route.py` の `LEFT_OUT`）に持ち、それ以外が道に出たらビルドを止める。表に足すのは、
  原典の処理を確かめて、省いても何も失われないと言えるときだけにする。

## 実行確認

- MD版の生成ROMの実行確認は [BlastEMのフォーク](https://github.com/akiyan/blastem)（`akiyan` ブランチ）、
  GG版は [MesenCEのフォーク](https://github.com/akiyan/MesenCE)（`akiyan` ブランチ）、
  MSX版は [openMSXのフォーク](https://github.com/akiyan/openMSX)（`akiyan` ブランチ）のヘッドレス実行を前提にする。
  エミュレーター本体にタイトル固有の知識を入れない。
- 変更後は `python3 -m unittest discover -s tests` を実行する。変換やランタイムに触れた場合は
  ROMから一括変換して、ビルドが通ることと実行結果を確認する。

## 作業

- 検証できた変更は小さな単位でcommitし、pushする。無関係な変更を混ぜない。
- 出力ディレクトリやバージョン付きの試行には `v001` やタイムスタンプを使い、`final` などの名前を避ける。
- `decoder/` は解析の経緯を含む。解析の引継ぎは [decoder/AGENTS.md](decoder/AGENTS.md) を参照する。
