# MSX2 のブラウザ用プレイヤー

[msx-rust](https://github.com/takahirox/msx-rust) の [akiyan のフォーク](https://github.com/akiyan/msx-rust/tree/akiyan)（ASCII16-X マッパーと音源ごとの音量を加え、同梱の C-BIOS の `ENASLT` の不具合を直したもの、[変更情報](https://github.com/akiyan/msx-rust-ops)）のコアを、画面・音声・入力・SRAM の受け渡しだけを行う Rust のブリッジから呼びます。ROM の変換には使いません。

- 機種は MSX2 で、msx-rust が同梱する C-BIOS 0.29a で起動します。市販機の BIOS は要りません。
  C-BIOS 0.29a の `ENASLT` は拡張スロット 2-1 を選べず、ゲームがしおりを FM-PAC の SRAM に書けませんでした。フォークは埋め込むときに 1 バイト直します（同梱のファイルは公式のまま）。
- FM-PAC（YM2413 と 8190 バイトの SRAM）を拡張スロット 2-1 に挿します。ROM はブリッジが作る 64 KiB の空のイメージで、`4018h` に識別子 `PAC2OPLL` だけを持ちます（運用側の openMSX の確認と同じ。FM-PAC の BIOS はなく、ゲームが自分で探して有効にします）。
- カートリッジは ASCII16-X として読みます（本編・プレイリストとも）。
- ボタンは MSX のキーを押します：方向キーはカーソルキー、A はスペース、B は ESC、START はリターン。
- しおりは FM-PAC の SRAM（8190 バイト）です。ブラウザが機種ごとに保存します。
- 音源の釣り合いは運用側の基準（openMSX 22、C-BIOS MSX2、FM-PAC の音量 13000）に合わせました。タイトル曲で測ると、msx-rust の既定の釣り合いより FM-PAC が PSG に対して 19 dB 大きかったため、FM の係数を 8.9 にしています（PSG は一致）。全体は、割れない範囲で 1.8 倍にしています（`src/lib.rs` の `MIX`）。係数 1 ではプレイリストの 36 曲の最初の 150 秒の最大のピークが 0.479 で、1.8 倍で 0.86 になります。openMSX の釣り合いのままなので、MD・GG より 5 dB ほど小さく聞こえます。

## 開発用 checkout からのビルド

Git、Python 3.12 以降、Node.js、Rust（確認環境は 1.100.1）と Cargo、`wasm32-unknown-unknown` ターゲットが必要です。`web/` で実行します。

```sh
sh msx-emulator/build.sh
```

`prepare.py` はフォークの固定コミットから、コアのクレートと、それが埋め込む C-BIOS、ライセンスの文書を `target/msx-rust/` に取り出します（初回だけ Git が通信します）。ワークスペースからブラウザ用のクレートを外す以外は変更しません。コアには外部のクレートがなく、ビルドは通信しません。

`build.sh` は `public/emulator/` に `msx.wasm` を置き、インポートなしで初期化できることを確かめてから、`sources.py` で `msx-sources.tar.gz` と `msx-NOTICE.txt` を作ります。3 ファイルを `player.wasm` と同じ場所で配信します。**公開用は変更をコミットしたクリーンな checkout から作り直してください。** `msx-sources.tar.gz` には、ブリッジと手順のファイルと、固定コミットの取り出したファイル（Git のオブジェクトと一致することを確かめたもの）だけを収めます。コンバーターの残りは `sources.tar.gz` にあります。

## 配布ソースから WASM をオフラインで作り直す

上記の Rust・Cargo とターゲットをあらかじめ用意します。新しいディレクトリに展開してビルドします。Git、ネットワーク、`prepare.py` の再実行は不要です。

```sh
tar -xzf msx-sources.tar.gz
cd converter/web/msx-emulator
CARGO_ENCODED_RUSTFLAGS="--remap-path-prefix=$(pwd -P)=." \
  cargo build --frozen --offline --target wasm32-unknown-unknown --release -j 4
mkdir -p ../public/emulator
cp target/wasm32-unknown-unknown/release/msx_player.wasm ../public/emulator/msx.wasm
```

`cargo clean` は取り出したコアも消すため、ビルドをやり直すときは新しく展開してください。

## ライセンス

ブリッジは GPL-3.0-only。msx-rust は MIT（原文は配布ソース内 `target/msx-rust/LICENSE`）。同梱の C-BIOS 0.29a は BSD 2-Clause（`target/msx-rust/firmware/cbios/CBIOS-LICENSE.txt`、出所は `CBIOS-PROVENANCE.txt`）、YM2413 の合成は emu2413 の改作で MIT（`target/msx-rust/third-party/emu2413-LICENSE.txt`）です。これらの全文は `msx-NOTICE.txt` にも収めます。ゲーム、市販の BIOS、FM-PAC のファームウェアは含みません。
