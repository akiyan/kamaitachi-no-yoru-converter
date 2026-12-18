# ブラウザ版 ROM コンバーター

ご自身のカートリッジから読み出した SFC 版の ROM を、端末内で変換します。
ファイル選択前に所有を確認し、24 Mbit の `.smc` / `.sfc` を SHA-1 で照合します。
先頭に 512 バイトのコピー機ヘッダーがある場合は除いて照合します。

1. 「ROMを選択」から入力を指定します。変更時にも所有確認が必要です。
2. 機種を 1 つ以上選びます。初期状態では機種は未選択、本編とプレイリストは両方選択済みです。
3. 書き出しを開始し、このタブを開いたままにします。完成したものから個別に保存できます。
   中止すると処理中のデータだけを破棄します。設定に戻っても「結果を見る」で一覧に戻れます。
   再度書き出すか、ページを閉じる・再読み込みすると一覧は消えます。生成した ROM を再配布しないでください。
4. 書き出しが終わると MD・GG は保存せずそのまま「起動」できます。BIOS が必要な MSX2 は保存のみです。
   方向キー、Z / X / C（MD の A / B / C、GG の 1 / 2）、Enter（START）で操作します。
   画面のタップは A / 1、スマートフォンには画面上のコントローラーもあります。

Space で一時停止・再開、Esc または「一覧に戻る」で中断します。中断できるのは同じタブで 1 本だけです。
「リセット」は確認後、同じ ROM を起動し直します。書き出した ROM と保存済みのしおりは残りますが、未保存の進行は失われます。
別の ROM を起動したり、再度書き出したりすると中断は終了します。中断とは別に、MD・GG の本編は
ゲームがしおりを書いたときに SRAM を機種別にブラウザに保存します。同じブラウザ・同じサイトで
書き出し直し、本編を起動してゲーム内で続きを選んでください。サイトデータを消すとしおりも消えます。
保存を禁止した環境やプライベートブラウズでは、しおりが残らないことがあります。複数タブで同時に遊ばないでください。

| 機種 | 拡張子 | プレイリストの操作 |
| --- | --- | --- |
| メガドライブ | `.bin` | 左右で前後の曲、A で一時停止・再開、C 長押しで早送り。B で停止後、上下で選んで A で再生 |
| ゲームギア | `.gg` | 上下で選曲、左右でページ移動、1 で再生、2 で停止 |
| MSX2（MSX-MUSIC） | `.rom` | 上下で選曲、左右でページ移動、Return / Space で再生、Esc で停止 |

プレイリストは本編と別に起動できる音楽プレイヤーです。MD は SGDK の XGM Player V3（チャンネル別メーター付き）、
GG と MSX2 はそれぞれ専用の自作版（2 段鍵盤と 8 曲一覧、FM・PSG 鍵盤と 10 曲一覧）です。収録順は [曲目表](player/album.json)、
曲データは入力 ROM から作ります。本編の分岐は CLI と同じ変換器に従います。
画面には MD は全シナリオ・全 27 結末、GG・MSX2 はメインシナリオ・全 13 結末と表示します。
GG・MSX2 の表示はメインシナリオ全選択肢への対応を前提としています。
各版の実装状況は [MD](../docs/branches.md)・[GG](../docs/gg.md)・[MSX2](../docs/msx.md) を参照してください。

## ローカルで作る

ROM を用意するのは変換時だけです。ビルドではツールと依存パッケージの取得に通信します。
Linux、Git、Python、Node.js と npm（動作確認は Node.js 26）、ネイティブ SDCC 4.5.0、
リポジトリの Python 依存パッケージに加えて、次の手順で事前にツールを用意します。

- [音楽コンパイラ](mml/README.md)：.NET 10 SDK と指定版の mml2vgm。CLI と同じ PCM パッチを適用します。
- [Z80 コンパイラ](sdcc/README.md)：emsdk 6.0.12、Boost など。PATH に `emcc` が必要です。
- [68000 コンパイラと SDK](megadrive/README.md)：MARSDEV と指定版の SGDK。`MARSDEV` は `mars` ディレクトリの絶対パスです。
- [ブラウザ再生用の jgenesis](emulator/README.md)：Rust と `wasm32-unknown-unknown` ターゲット、Cargo。変換には使いません。
- [MSX2 のブラウザ再生用の msx-rust](msx-emulator/README.md)：同じ Rust の環境。C-BIOS を同梱し、BIOS の用意は要りません。変換には使いません。

リポジトリの `web/` で実行します。プレイヤーの事前ビルドにはゲームの画像や楽曲を使いません。

```sh
npm ci
npx playwright install chromium
python3 mml/build.py
python3 sdcc/build.py
python3 megadrive/build.py
python3 player/gg/build.py
python3 player/msx/build.py
python3 player/md/build.py
npm run runtime
npm run emulator
npm run build
npm run preview
```

表示された localhost の URL を開きます。`file://` からは実行できません。
変換器、対応表、エンジンを変更したら該当する事前ビルドと `npm run runtime`、`npm run build` を再実行します。
MSX2 は曲数と曲名の領域をコンパイル時に確保します。曲目を変更したら `python3 player/msx/build.py` からやり直してください。領域の不一致は `npm run runtime` で検出します。
左の欄には MD・GG・MSX2 の段ごとに、SFC版と各機種の出力を並べた通し比較プレイ動画（16:9）と、その機種の BGM を全曲鳴らしたアルバム（4:3）を、
youtube-nocookie.com のプレイヤーで並べて埋め込んでいます（`index.html` の `iframe[data-video]`。アルバムは `data-video` が `-bgm` で終わります）。ページが外部に接続するのはこのプレイヤーだけで、オフラインでは枠が空になります。
ブラウザ試験はこのプレイヤーの読み込みに空のページを返します（`tests/serve.mjs`）。

## 変換とオフライン動作

配信するのは `dist/` の静的ファイルだけです。HTTPS または localhost で同一オリジンから配信し、
`.wasm` を `application/wasm`、`.mjs` を JavaScript として返してください。サブディレクトリにも配置できます。
初回に Service Worker がアプリと変換環境を保存します。保存完了後は配信を止めても再読み込み・変換できます。
ブラウザがキャッシュを消去した場合は再取得が必要です。入力、出力、所有確認は永続化しません。

変換は 1 本ずつ実行し、出力ごとに専用 Worker を終了して一時データを解放します。
書き出し中は全体の進捗の下に、処理済みの件数や解析した音源の長さを表示します。
秒数は待ち時間ではありません。分岐の探索など総数が分からない工程では、割合は表示しません。
別タブに切り替えても変換を続け、工程と完了をタブ名に表示します。対応環境では書き出し中だけ
共有 Web Lock を保持して自動休止を抑えます。ブラウザによる強制休止・タブの破棄や端末のスリープは防げません。
Pyodide 上で CLI の変換処理を呼び、
SPC700 / S-DSP と PCM 変換は JavaScript、コンパイルとリンクは WebAssembly で行います。
本編は処理に数分以上、メモリに数 GiB を要することがあります。空きメモリの多い PC を推奨します。
本編は CLI と同じ処理を使いますが、コンパイラや数値計算・画像処理の環境が異なります。
比較時には MD の実行コードや背景、GG の一部の曲の PSG レジスタ値、MSX2 の人物描画や
効果音に差がありました。ROM 全体のバイト一致は保証しません。

## 検証

```sh
npm test
npx playwright install webkit
BROWSER=webkit node --test tests/ui.test.mjs
# 実 ROM を使う任意の確認。入出力は配信ディレクトリの外に置くこと。
node tests/local.mjs /private/input.sfc /private/test-v001 md,gg,msx main,playlist
node tests/cartridges.mjs /private/test-v001
node tests/cartridges.mjs /private/test-v001 msx
```

ブラウザ試験では localhost の一時配信を停止してオフラインに切り替えてから入力を選択します。
`ui.test.mjs` は自作のテスト用プログラムで起動・中断・切替、入力、機種別の保存と復元も確認します。
実 ROM の試験は中止と再実行、通信の有無、出力本数、個別ダウンロードまでを確認します。
引数の末尾 2 つは機種と種類のカンマ区切りです。省略時は 3 機種のプレイリストです。
`cartridges.mjs` は MD・GG の本編・プレイリストの 4 本（引数 `msx` では MSX2 の 2 本）が必要です。ネットワークを切ったブラウザで
描画と音声、入力による選曲の変化、本編のしおりを別インスタンスで読み込んで同じ位置に戻れることを確かめます。

## ライセンスと配布前の確認

変換器のライセンスは原作や ROM の内容には適用されません。画面の「ライセンス」から各通知を参照できます。
フォントは Yuji Syuku と Noto Serif JP のサブセット（OFL）、アイコンの一部は Phosphor（MIT）です。
画面の「ライセンス」は、書き出すROM・ブラウザ内の変換・プレイヤー・このページに組み込んだ第三者のソフトウェアを、表記が必須でないものも含めて並べます（`src/main.ts` の `licenses`。試験は各通知がビルドにあることを確かめます）。
`public/licenses/rust-std.txt` はプレイヤーをビルドした rustc の `share/doc/rust/COPYRIGHT-library.html` から作った Rust 標準ライブラリの通知で、rustc を変えたら作り直します。
画面左の冬の絵（`public/art/winter.webp`）は `tools/keyvisual.py` がコードで描いたもので、描き直したら `emulator/sources.py` の `ASSETS` のハッシュも更新します。
リンクのプレビュー（`index.html` の `og:`・`twitter:`）のカード `icons/og.png`（1200×630）は、`tools/icons.mjs`（`npm run runtime`）がこの絵とページのサブセットの字形で `tools/og.html` を描いたものです。
URLは公開先の https://kamaitachi-no-yoru-converter.akiyan.com/ を指します。カードは初回のオフライン保存対象外です。
MD・GG の起動には jgenesis（GPLv3）、MSX2 の起動には msx-rust（MIT）のフォークと同梱の C-BIOS 0.29a（BSD 2-Clause）を
使用します。配布する版をコミットしてから `npm run emulator` と `npm run build` を実行し、`dist/emulator/` の通知と
対応ソース（`sources.tar.gz`、`msx-sources.tar.gz`）も WASM と同じ場所で配信してください。
対応ソースのアーカイブは初回のオフライン保存対象外です。
公開時は [SDCC のソース](sdcc/README.md) を含めて配信し、[mml2vgm](mml/README.md) と
[GCC・binutils](megadrive/SOURCES.txt) についても、実際に配布するバイナリに対応するソースと変更・ビルド手順を
各ライセンスに従って入手可能にしてください。`dist/` だけでは全ツールの対応ソースは揃いません。
