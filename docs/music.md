# 音楽

BGMはファンメイドMIDIをメガドライブのFM/PSGへ変換したVGMを使います。ドラムだけは
SFC ROMの打楽器サンプルから作ります。

## 配布元と利用条件

MIDIは [かまいたちの夜MIDIの部屋](https://kamamidi.otogirisou.com/) の配布物を使います。
配布元は次の条件を示しています（2026-11-20確認）。

- MIDIデータのみの二次配布は禁止
- MIDIデータを使用した場合は、事後でよいのでBBSやメールで報告してほしい
- 使用目的に合わせたデータの改編等は自由

このリポジトリはMIDIを同梱しません。変換時に配布元から取得し、利用者の出力ディレクトリに
だけ保存します。使用の報告は利用者が行ってください。変換ツールは配布元へ連絡しません。

## 対応表

[data/audio/early-solution-music.json](../data/audio/early-solution-music.json) が、変換を確実に
再現するための対応表です。

- `songs`: 配布元の曲番号ごとに、アーカイブのURLとSHA-256、収録ファイル名とSHA-256
- `bgm`: 原典のBGM制御番号（論理ID）から曲番号への対応
- `tempo`: 原典の場面に合わせるテンポの補正
- `converter`: midi2vgmのリポジトリ、検証したrevision、変換オプション
- `drums`: GMドラムのノート番号ごとの、ROMのサンプル番号と音程

取得したアーカイブや収録ファイルのハッシュが表と異なる場合、変換は停止します。
配布元でデータが更新された場合は、内容を確認してから表を更新してください。
アーカイブはLHA（-lh5-）形式で、`converter/common/lha.py` が外部ツールなしで展開します。

```sh
python3 converter/md/prepare_music.py out/music --rom /path/to/original.smc --cache out/midi-cache
```

`convert.py` は `--music` を省くとこの処理を自動で行います。

## midi2vgm

[akiyan/midi2vgm](https://github.com/akiyan/midi2vgm) を `vendor/midi2vgm` にcheckoutして使います。
対応表の `converter.revision` と異なるrevisionでは警告を出します。`music/manifest.json` に、
使ったrevision、各曲のMIDIとVGMのSHA-256、変換オプションを記録します。

## ドラム

対応表のMIDIは、チャンネル10で次のGMドラムを使います。各ノートは、原典のBGMでその役割を
持つワンショットのサンプルを、原典の音程とサンプル自身のエンベロープで鳴らした波形に置き換えます。

| ノート | 役割 | ROMのサンプル | 音程（S-DSP PITCH） | 根拠 |
|---:|---|---:|---:|---|
| 35 | バスドラム | 3 | 1995 | 原典BGMのキック |
| 37 | サイドスティック | 35 | 4115 | 該当曲の原典に対応する音がないため、シーケンス29の短い打楽器 |
| 40 | スネア | 6 | 4115 | 原典BGMのスネア |
| 41, 43, 45, 47, 48 | タム | 4 | 1075〜1611 | 原典はタムを半音単位で調律する。ノート45を1355とし、半音ごとに音程を変える |
| 42 | クローズドハイハット | 5 | 4115 | 原典BGMのハイハット |
| 46 | オープンハイハット | 14 | 4115 | 原典BGMのハイハット |
| 54 | タンバリン | 17 | 4139 | タイトル曲（論理ID 48）の打楽器 |
| 75 | クラベス | 33 | 4115 | 該当曲の原典に対応する音がないため、シーケンス24/25の短い打楽器 |

波形は `decoder/tools/render_sample.py` がROMのサンプル表（`$10:8000`）からBRRを読み、
S-DSPの1 voiceとして32,040 Hzで合成します。`music/drums/<ノート>.wav` に書き出し、
midi2vgmへ `--drum-samples=DIR` で渡します。ベロシティ、同時打音の合成、音量の揃え方は
midi2vgmの通常のPCMドラムと同じ処理です。FluidSynthやSoundFontは使いません。

ドラムのないFM/PSGの部分は、SoundFontでドラムを作っていた以前の変換とコマンド列が一致します。

## BGMの切り替え

ランタイムは原典の論理IDでBGMを指定します。`bgm` の対応にない論理IDは無音として扱います。
曲の開始・停止・フェードは原典のシナリオ命令の時刻に合わせます。
