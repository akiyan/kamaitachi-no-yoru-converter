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
- MD版とGG版のBGMは、SFC ROMの曲データからmml2vgmで作る（2026-11-27から。[docs/music.md](docs/music.md)、
  [docs/gg.md](docs/gg.md)）。MDの曲は `converter/md/`、GGの曲は `converter/gg/gg_mml.py` と機種ごとにコードを分ける。
  **2026-11-28にMD版のファンメイドMIDIを廃止した**（ユーザー指示）。MD版・GG版の変換は外部から何も取得せず、
  曲の `md_parts`／`gg_parts` がない音が道に出たらビルドを止める。
  mml2vgmのコンソール版（`mvcx64`）のrevisionも対応表の `mml2vgm.revision` に固定する（2026-11-29のユーザー指示。
  `./setup-mml2vgm-linux.sh` がビルドし、`converter/common/mml2vgm.py` が `REVISION` を読んで違えば止める）。
  固定を動かしたら曲の音量を測り直す。以下のファンメイドMIDIの決まりはMSX版だけに当てる
  （MSX版もROMの曲データへ移す予定）。
- ファンメイドMIDIの曲は `data/audio/early-solution-music.json` の対応表に従い、
  [かまいたちの夜MIDIの部屋](https://kamamidi.otogirisou.com/) のアーカイブを取得して
  SHA-256で照合する。表にないMIDIを探して使う処理を加えない。
- 効果音の命令で鳴る曲のうち配布元に合う曲がないものは、ROMのシーケンスをMIDIに変換してmidi2vgmで鳴らす
  （2026-11-24のユーザー指示。対応表の `rom_songs`、[docs/music.md](docs/music.md)）。楽器の割り当ては対応表に用意する。
- MIDIのドラムはROMの打楽器サンプルから作り、midi2vgmの `--drum-samples` で渡す。
  midi2vgmは、対応表の `converter.revision` に固定したrevisionを使う（2026-11-24のユーザー指示。
  `converter/common/midi2vgm.py` が `vendor/midi2vgm` の履歴から `vendor/midi2vgm-pinned/<revision>/` に取り出す）。
  曲の音量などはそのrevisionの出力に合わせて調整してあるので、revisionを動かしたら測り直して調整し直す。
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
