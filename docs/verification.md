# 実行確認

変換はエミュレーターを使いません。生成したROMの動作確認には、
[akiyan/blastem](https://github.com/akiyan/blastem) の `akiyan` ブランチを使います。
このフォークはBlastEMに、ヘッドレス実行、フレーム単位の停止・実行、録画・録音、
SRAMの保存先指定、MCPサーバー（`mcp/`）を加えたものです。機能の説明は
[akiyan/blastem-ops](https://github.com/akiyan/blastem-ops) にあります。
エミュレーター本体とMCPには、このタイトル固有の知識を入れていません。

## ヘッドレス録画

画面サーバー、音声デバイス、外部エンコーダーなしで、APNGとWAVを出力します。

```sh
blastem/blastem --record out/check/run 2400 out/conversion-001/build/rom.bin
```

`run.json` の `complete` が `true` であることを確認してから使います。
保存先を普段のプレイと分けるには、`XDG_DATA_HOME` と `XDG_CONFIG_HOME` を専用の
ディレクトリにします。

## MCPでの確認

`blastem_start` に `headless: true` と、絶対パスの `save_dir` を渡します。
`save_dir` の `save.sram` はROMを変換し直しても同じものを使うので、
[進行セーブ](save-format.md) の記録を置いて任意の場面から再開できます。

- `frame_pause` の後、`frame_advance` と `button_down` / `button_up` で進める。
- `ram_read` に `build/symbols.txt` のシンボル（例: `curBgmId`）のアドレスを渡し、状態を確かめる。
- `audio_capture` と `paused_screenshot` で音と画面を取り出す。
- 終了時は `blastem_stop` で保存を書き出す。

起動直後はタイトル演出があるため、再開するにはボタンでタイトルを抜け、
しおりを選んで「そのまま始める」、続けて「続きから」を選びます（[profile.md](profile.md)）。
シンボル `port_profile_screen`（1 しおり、2 名前の確認、3 続きから／はじめから、4 消す確認、5 名前入力）と
`port_profile_selection` で、入力を待っている画面と選択位置を確かめられます。

## 確認の記録

録画・録音・SRAMはROM由来の内容を含むため、出力ディレクトリに置き、commitしません。

## クリーンな環境から作り直す

READMEの手順だけで、何も入っていない環境から利用者のROMを変換できるかを確かめる。
コンテナは公式の最小ルートファイルシステム（`ubuntu-base-26.04.1-base-amd64.tar.gz`）を
`systemd-nspawn` で動かした（`--timezone=off`。既定では `/etc/localtime` を差し込むので、tzdataの設定が失敗する）。
コンテナの中ではREADMEの「必要なもの」のaptパッケージだけを入れ（`python3 python3-venv ffmpeg git ca-certificates
curl xz-utils sudo dotnet-sdk-10.0`）、READMEの「使い方」をそのまま実行した。Javaと `build-essential` は
`setup-sgdk-linux.sh` が入れる。converterはこのリポジトリのcloneを使い、ROMは読み出し専用で渡した。

2026-12-12（converter e0885e8）の結果：

- 変換は通り、32分（`--jobs 4`、`nice -n 15`）。ROMは64 Mbit、SHA-256 `89c7b830…ab043`。
- 開発機で同じcommitを変換したROMと**バイト単位で一致**した。`songs/` と `assets/` も一致し、違ったのはビルドログの中のパスだけ。
  開発機はトレースのキャッシュを使い、Javaは21（コンテナは25）、marsdevは別の場所に展開したもの。
  numpy 2.5.5、Pillow 13.0.0、ffmpeg 8.0.1、m68k-elf-gcc 13.1.0、SGDKのフォーク 77a495b、mml2vgm 6ea4f62は両方で同じ。
- テストは812件で、開発機と同じく `test_msx` の1件だけが落ちる（前からある失敗）。スキップは、rsyncとの突き合わせ、
  SDCCの要るMSXのビルド、手元の原典フォントの3件。

途中で見つかって直したもの：

- `setup-sgdk-linux.sh` と `build.sh` がgitで実行属性を持たず、READMEどおりに呼ぶと止まった（6811379）。
- ビルドの段がエンジンを `rsync` で写していて、rsyncの無い環境では変換の最後で止まった。Pythonで同じ除外の規則で写す
  （`build_rom.copy_engine`、e0885e8）。
- コンパイラやJavaが無いことが、30分ほど変換した後のビルドの段で初めて分かった。変換の最初に確かめて、
  出力ディレクトリを作る前に止まる（`build_rom.missing_tools`・`sgdk_problems`、a9a5712）。
- READMEに無かった、marsdevの入手先と版、`./setup-mml2vgm-linux.sh` の手順、.NET 10 SDK、`git`・`curl`・`xz-utils` を書いた。

同日、残っていた2つの固定を入れた：SGDKのフォークは `targets/md/engine/sgdk.json` のcommitを取り出し
（それまでは `akiyan` ブランチの先端）、ビルドはそのcommitでなければ止まる。numpyとPillowは `requirements.txt` で版を固定した。

残っていること：

- mml2vgmは、`~/.config` の無い環境では出力の `songs/KumaApp/` に自分のログ（12 KB）を置く。
- ゲームギア版とMSX版（SDCC）は、この確認に入れていない。
