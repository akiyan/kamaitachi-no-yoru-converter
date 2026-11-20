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
