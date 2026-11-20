# シナリオ移植用JSON IR仕様 v000

正本: `docs/scenario/scenario_ir_v000.json`  
Schema: `docs/scenario/scenario_ir_v000.schema.json`

## 目的

実ROMのHuffman列を再走査せずに、本文、制御コード、型付き引数、JMP、条件JMP、選択肢、
非byte境界cursorを別実装へ移植できる中間表現である。表示用Markdownと異なり、数値コードと
ROM互換状態を失わない。

## 起点とcursor

正規rootは実コードが設定する次の3本だけである。

|role|packed cursor|ready cursor (`bank:address`, `bitbuf`)|
|---|---|---|
|`launcher_path_0`|`$2F:E708`|`$05:FCE2`, `$01C7`|
|`launcher_path_1`|`$2F:E80D`|`$05:FD02`, `$000A`|
|`new_game_story`|`$2F:F189`|`$05:FE32`, `$0096`|

ノードIDは`bank/address/bit_buffer`の3値から作る。ROM byte位置だけでは再開状態を完全には表せない。
`ready_cursor`は実ROM `$9A4A` 実行後と同じ、次のHuffman tokenを読める状態である。

## ノードとイベント

各ノードは別ノードの入口までを表す重複のないbasic blockである。共有する後続列へ到達した場合は
`fallthrough`辺を張り、イベント列を複製しない。

イベント`op`は次の5種。

- `text`: `glyph_codes`が正本。`text`はcharmapで付加したUnicode表示。
- `control`: 数値`token`、構造名`name`、`value/pointer`型を保つ`arguments`を持つ。
- `conditional_jump`: 条件成立時の`true_target`を持ち、不成立時は同じノードの次イベントへ進む。
- `choice`: ROMに格納された`header_values`と、番号付き全選択肢targetを持つ。
- `jump`: ノード終端の無条件遷移。

名前は可読性のための注釈であり、移植実装は数値`token`と`argument_descriptor`を正本にする。
pointerは生24bit値、byte offset、bit番号、解決後ready cursorをすべて保持する。

## 状態モデル

IRの条件分岐を実行するホストは、少なくとも次を分離して持つ。

- persistent progress flags（SRAM相当）
- working progress flags（WRAM相当）
- 3-bit route/choice fields
- 現在のscenario cursor
- 非同期BG/presentation/audio worker状態

各状態のROMアドレスとset/clear/test規則は`docs/scenario_program_v001.md`を参照。

## 完全性検証

生成:

```sh
PYTHONPATH=tools .venv/bin/python tools/export_scenario_ir.py
```

検証:

```sh
PYTHONPATH=tools .venv/bin/python tools/validate_scenario_ir.py
```

validatorはroot、全辺参照、終端イベント、選択肢番号、Unicodeとグリフ列、ノードIDとcursor、
イベント開始VM状態の一意性を検査する。`glyph_codes`からUnicodeを再生成して一致することも確認する。

## v000の規模

- 実開始root: 3
- basic block: 570
- edge: 846
- 復号エラー: 0
- 欠落target: 0
- token上限到達: 0
- 重複イベント開始VM状態: 0
- 未知グリフ: 0

可読性ヒューリスティックで疑わしいノードはIRの`validation.suspect_readability_nodes`に残す。
これは構造エラーの判定ではなく、稀なcharmap誤認または分岐先bitbuf端数問題を人手確認するための
QA候補である。
