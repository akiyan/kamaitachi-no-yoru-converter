# MD・GG のブラウザ用プレイヤー

[jgenesis](https://github.com/jsgroth/jgenesis) のカートリッジ用コアを、画面・音声・入力・SRAM の受け渡しだけを行う Rust のブリッジから呼びます。ROM の変換には使いません。

## 開発用 checkout からのビルド

Git、Python 3.12 以降、Node.js、Rust（確認環境は 1.100.1）と Cargo が必要です。`web/` で実行します。

```sh
rustup target add wasm32-unknown-unknown
sh emulator/build.sh
```

初回は Git と Cargo が通信します。`prepare.py` は jgenesis の固定コミットから必要なクレートを取り出します。2026-12-15 の変更は、フロントエンドと時刻処理・js-sys・fast_zstd への依存を外し、MD の API が参照する 32X の起動用データをゼロに置き換えたことです。32X のファームウェアは取得したソースからの展開・配布対象外です。ROM や BIOS は不要です。

`build.sh` は `public/emulator/` に `player.wasm` を置き、インポートなしで初期化できることを確認してから `sources.py` で `sources.tar.gz` と `NOTICE.txt` を作ります。3 ファイルを同じ場所で配信します。**公開用は変更をコミットしたクリーンな checkout から作り直してください。** 変換器と Web UI は `git archive` で HEAD の追跡ファイルだけを収録します。ブリッジと手順はビルド時の指定ファイル、コアは変更済みの `target/jgenesis/`、外部クレートはロックファイルに従い空の一時ディレクトリに `cargo vendor` したものです。公開前にアーカイブのファイル名と内容を確認してください。他の変換ツールの配布条件は [ブラウザ版の説明](../README.md) を参照してください。

## 配布ソースから WASM をオフラインで作り直す

上記の Rust・Cargo とターゲットをあらかじめ用意します。新しいディレクトリに展開し、同梱の `.cargo/config.toml` が使われる場所でビルドします。Git、ネットワーク、`prepare.py` の再実行は不要です。

```sh
tar -xzf sources.tar.gz
cd converter/web/emulator
export CARGO_ENCODED_RUSTFLAGS="--cfg=getrandom_backend=\"unsupported\"$(printf '\037')--remap-path-prefix=$(pwd -P)/vendor=vendor"
cargo build --frozen --target wasm32-unknown-unknown --release -j 4
mkdir -p ../public/emulator
cp target/wasm32-unknown-unknown/release/sega_player.wasm ../public/emulator/player.wasm
```

`cargo clean` は同梱の変更済みソースも消すため、ビルドをやり直すときは新しく展開してください。

## ライセンス

ブリッジは GPL-3.0-only、jgenesis は GNU GPL v3（原文は配布ソース内 `target/jgenesis/LICENSE`）。依存クレートの一覧は `NOTICE.txt`、ライセンス・著作権表示は `vendor/` の各クレート内にあります。`r-efi` は `AUTHORS`、`extension-traits` と `ext-trait-proc_macros` は `ext-trait`、`lending-iterator-proc_macros` と `nougat-proc_macros` はそれぞれ `lending-iterator` と `nougat` のライセンスを参照してください。

### chd 0.3.5

crates.io のパッケージに含まれない [上流の BSD 3-Clause License](https://github.com/SnowflakePowered/chd-rs/blob/29ad1057a958d3553b4f1afb619dc557bdaf12b1/LICENSE.md) を以下に収録します。

Copyright (c) 2022 Ronny Chan

All rights reserved.

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.
3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or promote products derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
