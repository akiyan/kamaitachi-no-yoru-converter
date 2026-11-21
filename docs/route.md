# 固定ルート

変換するのは、早期に犯人を見破り、追加の犠牲者が出ない解決エンドです。主人公がトリックを
指摘する経路を選び、救助後の真理との会話で終わります。犯人が使う「田中」という名と
美樹本は同一人物です。

## ルート定義

[data/routes/early-solution.json](../data/routes/early-solution.json) は本文を持たず、
原典のcursor、選択番号、target、終点だけを持ちます。本文の名前は表示時に差し込み、
既定はROMの透／真理、名前入力で変えられます（[profile.md](profile.md)）。
クリア歴のない状態として、persistent/working flagを空で始め、初期化ノードも省略しません。

`converter/common/extract_route.py` がシナリオIRを先頭から評価します。

- 条件jumpは番号からpersistent/working flagを選び、set/clearを判定する。
  原典 `$00:9E0E` / `$9E1B` のC22/C23はworking flagのset/clear。
  表示を抑制する区間でも評価する。
- 各選択はcursorとtargetの両方で照合し、未指定・未使用・不一致なら生成を停止する。
  探索や「常に選択0」のような代用はしない。
- 終点は `n_0a_b19a_018e` の `$0A:B6DE`（bit buffer `$0001`）のPAGEBRKまで。
  最後の会話、フェードアウト、スタッフロールの開始（`$0A:B626` のengine service `$01`）と、
  ロールの下で映す場面を含む（[staff-roll.md](staff-roll.md)）。このノードの続き（`n_0a_b6e0_000d`）は
  別の選択肢から入る場面で、ROM上の並びが続いているだけなので含めない。
- 対象以外でengine service `$24` に出会った場合は、意図しない結末として停止する。

出力の `source/route/route.json` は原典のglyphとイベントを持つ中間データ、
`inventory.json` は命令・背景・音声の引数の一覧です。どちらもROM由来なので公開しません。

## 規模

| 項目 | 数 |
|---|---:|
| ノード | 48 |
| 選択 | 23 |
| 通過イベント | 6,632 |
| 背景 | 39 |

## 進行の保存

ランタイムは原典ページの境界ごとに、原典のcursorを再開キーとしてSRAMに保存します。
形式は [save-format.md](save-format.md) を参照してください。
