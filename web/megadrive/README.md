# ブラウザー版 MD 本編のリンク

`web/` で以下を実行する。事前ビルドにもテストにも原典の ROM は不要。
CLI 同様、MARSDEV v1.0.0-rc1 の `mars` を `MARSDEV` に指定し、
`targets/md/engine/scripts/setup-sgdk-linux.sh` で固定した SGDK を導入しておく。

```sh
python3 megadrive/build.py
node --test megadrive/engine.test.mjs
```

- `build.py` は配布物を作るときだけ npm の固定 tarball を取得する。
  `M68K_WASM_TGZ` に保存済みの同じファイルを指定すれば通信しない。
  SHA-256 を照合し、cc1・as・ld の WASM と起動コードだけを取り出す。
  npm パッケージの SDK・ライブラリー・ビルド処理は使わない。
- `out/sdk.zip` は固定のエンジン、SGDK と 68000 用 libgcc で作る。
  SGDK はコミットと使用するファイルの変更有無、ライブラリーは SHA-256 を検査する。
  変換後の作業場所や `out/rom.bin` を事前ビルドの入力にしない。
- `out/runtime/` をライセンス・ソース案内を含めて `megadrive/` に配信し、
  ワーカーで `py.registerJsModule('m68k_js', await bridge.init(py.FS))` を実行する。
  Python 側には `megadrive/engine.py` と `megadrive/out/sdk.zip` を入れる。
- `mdassets` が端末内で用意した C・ヘッダー・バイナリー資源を `engine.link` が
  各回の配置でコンパイル・リンクする。条件分岐、ポインター、`sizeof` による境界、
  生成表は端末上で決まる。生成物の検査とバンク配置は CLI と同じ `build_rom` が担う。
  端末で使うコンパイラーは m68k-elf GCC 14.2.0 で、CLI の 13.1.0 と
  バイナリーの同一性は前提としない。`novel.c` は CLI と同じ 13.1.0 で事前にビルドする。
