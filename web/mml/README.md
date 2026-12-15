# Worker で使う mml2vgm

CLI と同じ固定 revision の `mvcx64` を .NET 10 の WebAssembly で動かす。ROM・曲・PCM は
ビルドに使わない。次はリポジトリのルートから実行する（Linux、git、tar、Python 3、
.NET 10 SDK。確認した SDK は 10.0.116。`wasm-tools` や AOT は不要）。

```sh
./setup-mml2vgm-linux.sh  # vendor/mml2vgm と比較用 CLI がまだなければ一度だけ
python3 web/mml/build.py
```

別の clone を使う場合は `--source <git リポジトリ>` または `MML2VGM_SOURCE` で指定する。
`git archive` で [対応表](../../data/audio/early-solution-music.json) の `mml2vgm.revision`
から必要なファイルだけを取り出し、一時ディレクトリで [CLI と共通の PCM パッチ](../../converter/common/mml2vgm-xgm2-pcm.patch) と
[ブラウザ用パッチ](browser-host.patch) を順に当てる。後者はファイルの配置と
`Environment.Exit` の扱いだけを変える。元の clone の状態は問わず、書き換えない。
初回の `dotnet publish` には NuGet のランタイムなどを取得するための通信が要る。

`web/public/runtime/mml/` は生成物。`REVISION` の内容は CLI と同じ revision と PCM パッチの
SHA-256。`_framework/` を含めて同一オリジンに置き、`.wasm` は `application/wasm` で返す。
Worker 用の CSP は `script-src 'self' 'wasm-unsafe-eval'` と `connect-src 'self'` で動く。

```js
// Dedicated module Worker
import { initMml } from '/runtime/mml/bridge.js';
const compileMml = await initMml();
const { ext, data, report } = compileMml(gwi, pcm);
```

`initMml()` は同じ Worker では初回だけ読み込む。以後は同期処理で通信しない。`gwi` は
変換器で書いた MML 文字列（BOM の有無は不問）。`pcm` は WAV のファイル名をキー、
`Uint8Array` を値とするオブジェクトで、省略時は空。`ext` は `.vgm` または `.xgm`、
`data` は `Uint8Array`、`report` は CLI の出力。失敗は例外。1 曲ごとに作業ファイルと
エラー・警告を消す。Worker を終了すれば .NET のファイルシステムも破棄される。

## CLI との比較

```sh
npm ci --prefix web
(cd web && npx playwright install chromium)
node web/mml/test.mjs  # 別の CLI を使うなら MML2VGM に mvcx64 のパスを指定
```

Chromium の Worker で GG の PSG、MSX の OPLL と PSG、MD の FM と合成 PCM をコンパイルし、
CLI と全バイトを比較する。MD は `-p+` を外すと出力が変わることも確かめる。PCM を省いて
意図的にエラーを起こした後、同じ Worker で最初の曲を再度比較する。実 ROM は不要。

## 配布

[mml2vgm](https://github.com/kuma4649/mml2vgm) は GPL-3.0。生成物にはそのライセンスと
.NET のライセンス・第三者の告知を含める。Web で生成物を配布する場合は、固定 revision、
両パッチ、このディレクトリのコード、ビルド手順、依存ライブラリを含む対応ソースも
入手できるようにする。生成物に対応ソース一式は含めていない。
