# GG / MSX2 用 SDCC (Web Worker)

`web/` で `python3 sdcc/build.py` を実行する。64 bit Linux、Python 3.10 以降、
`build-essential`、`dpkg`、`patch`、`flex`、`bison`、`gperf`、`libboost-dev`、
`zlib1g-dev` と、PATH に [emsdk](https://github.com/emscripten-core/emsdk) 6.0.12
の `emcc`、`em++` などが必要。Boost は 1.90.0 で確認した。

ビルド時だけ Debian の [SDCC](https://deb.debian.org/debian/pool/main/s/sdcc/) と
[mcpp](https://deb.debian.org/debian/pool/main/m/mcpp/) を取得し、`build.py` の
`FILES` の SHA-256 と照合する。手元に全ファイル（配布時の `sources/` にある
アーカイブ4個と `sdcc-libraries_4.5.0+dfsg-4_all.deb`）があれば、そのディレクトリを
`--archives` で指定できる。出力先は `public/runtime/sdcc/`（`--output` で変更可）。
ソースや生成物にゲーム用のデータは含まれない。

`npm ci` と `npx playwright install chromium`、ネイティブ版の SDCC 4.5.0 #15242 と
標準ライブラリを用意し、`web/` で `node --test sdcc/sdcc.test.mjs` を実行する。
合成データを使い、Chromium の Worker がエラーを通知し、次のコンパイルから復帰でき、
手書きアセンブラと C の `.rel`、バンクを指定したリンクの `.ihx`、`.noi` が
ネイティブ実行と一致することを確認する。レジスタ割当の回帰確認では、チェックアウトの
GG エンジン `text_bank.c` を合成した `layout.h` と組み合わせる。

SDCC 4.5.0 #15242 (Debian 4.5.0+dfsg-4) の Z80 コンパイラ、sdasz80、sdldz80
を使う。標準ヘッダーは `string.h`、標準ライブラリは `z80.lib` に限り、同じ版の
`sdcc-libraries` を展開する。プリプロセッサは GCC ベースの sdcpp でなく
mcpp 2.7.2-5.3。汎用の SDCC 環境ではなく、`gg_rom.build` と `msx_rom.build` の
オプション、検索パス、定義だけに対応する。

`index.js` の `await loadSdcc(baseURL)` は同一サイトのモジュールとヘッダー、
ライブラリを先に読み込み、同期関数 `run(argv, pyodide.FS)` を返す。変換中の通信は不要。
毎回独立した MEMFS でコンパイラを起動し、プリプロセス済みのファイルを読ませて
`-S` で止め、アセンブラとリンカを別々に起動する。リンカのスクリプトは SDCC が作る。
`build.py` が Debian パッチの後に施す変更は wasm32 の型・機能の指定、
`SDCCmain.c` の子プロセスの置き換え、レジスタ割当候補の選択、生成 JS の同期起動と
コンパイル済み `WebAssembly.Module` の再利用（2026-12-15）。レジスタ割当では
`std::nth_element` が同コストの候補のうちどれを残すかによって生成コードが変わる。
`selection.hpp` で Debian の libstdc++ と同じピボットと分割順を使う。

公開時は `LICENSES.txt` と `sources/` を **Wasm と一緒に** 配布する。
SDCC は主に GPL-2.0-or-later、アセンブラ系は GPL-3.0-or-later、標準ライブラリは
ファイル別の条件（リンク例外を含む）、mcpp は BSD。正確な条件は同梱の通知・各ソースを参照。
`sources/` には Debian の元ソースとパッチ、ビルド手順、Worker 用の変更を含む。
公開サイトでは、この説明の URL の末尾 `README.md` を以下のファイル名に置き換えて取得できる。

* `sdcc_4.5.0+dfsg.orig.tar.xz`、`sdcc_4.5.0+dfsg-4.debian.tar.xz`
* `mcpp_2.7.2.orig.tar.gz`、`mcpp_2.7.2-5.3.debian.tar.xz`
* `build.py`、`selection.hpp`、`index.js`、`index.d.ts`、`sdcc.test.mjs`
