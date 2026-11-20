# シナリオプログラム構造・移植仕様 v002

> v001の開始cursor・保存状態・BRKサービス仕様を継承し、シナリオから呼ばれる二段の
> 画面演出dispatcherを追加する。機械可読正本は
> `docs/scenario/disasm/presentation_commands_v000.json`。

## 1. 重要な訂正

- `BRK #$01`のinline payloadは1 byteのsignalであり、16-bitではない。encoded recordは
  `[00,01,signal]`の3 byte。`tools/disasm_scenario.py`を修正し、中心部を再生成した結果、
  `$00:9533–$00:B51B`は8,169/8,169 byte、width conflict 0を維持した。
- `$103B`の`$00:8DD3`表は46本ではなく**47本**。末尾ID `$2E` → handler `$00:902E`も
  実シナリオから到達する。
- これはv001で記述した`BRK #$1C`の別表 `$01:8AB5`（46本）とは異なる。

## 2. シナリオから画面までの二段dispatch

```text
$103B service_id
  -> $00:B23B -> $00:8DBE
  -> $00:8DD3[service_id], valid $00-$2E

$103A presentation_id
  -> $00:B20D -> $7E:1C84 + async slot
  -> bank-$03 picture-effect driver $03:BB08
  -> clamp id >= $53 to zero; set active bit15
  -> $03:BB50 -> $03:BB53[presentation_id], valid $00-$52
```

`$103B`は即時のengine/UI/layer service、`$103A`は非同期picture effectである。移植版では
両方を一つの「effect number」へ統合してはならない。

## 3. BG表示制御の訂正版

PPU main-screen designationのshadowは`$7E:0377`で、SNESのbit割当どおり
bit0=BG1、bit1=BG2、bit2=BG3、bit4=OBJ。

- `$00:B1DE/$B1ED/$B1FC`: BG3 bit2をset/clear/単独assignする低位helper。
- `$103B $0011`: `$00:9080`。layer状態を退避し、bit1をsetしてBG2をmain screenへ表示。
- `$103B $0012`: `$00:909B`。状態を復元し、bit1をclearしてBG2を非表示。
- `$103B $002C/$002D`: BG2 tile状態と`$0916/$0918`を退避・復元し、`$091A.2`を
  set/clearする対命令。

したがって「BG表示ON/OFF」はBG画像遷移`$1027–$102A`とは別のlayer serviceであり、
BG2とBG3にも別経路が存在する。

## 4. picture-effect command群

`$03:BB53`は83 pointer、80 unique handler（aliasは`$0A=$27`, `$13=$2A`,
`$32=$3E`）。初期化済み4 cursorからJMP・条件JMP・全選択肢をBFSした結果は572 node、
decode error 0で、次を確認した。

- `$103A`: 803回、60/83 IDに到達
- `$103B`: 220回、29/47 IDに到達

全83 handlerについてprimary CFG、直接callee、WRAM/PPU書込、BRK/COP service、即値をJSONへ、
bank `$03`の到達コードをwidth-aware assemblyへ出力した。assemblyは7,378命令、17,628 byte、
width conflict 0。

## 5. 移植用データ型

```text
EngineService {
    id: u16,                 // $00-$2E
    synchronous: true,
    handler: cpu_address,
}

PresentationCommand {
    id: u16,                 // $00-$52; ROMは範囲外を0へclamp
    mailbox_active_bit: 15,
    asynchronous: true,
    handler: cpu_address,
    writes: [wram_or_ppu_shadow],
    callees: [cpu_address],
}
```

シナリオrendererは`$103A`を`[PRESENT id]`、`$103B`を
`[ENGINE_<structural-name> id]`として出力する。IDを表示から消さないため、将来の実機照合で
人間向け名称を変更してもデータ互換性は維持される。

## 6. 成果物

- `docs/scenario/disasm/presentation_commands_v000.json`: 両dispatch表、到達頻度、全副作用fingerprint
- `docs/scenario/disasm/presentation_commands_v000.asm`: bank `$03` picture-effect完全到達逆アセンブル
- `tools/analyze_presentation_commands.py`: 上記の再現可能な生成器
- `docs/scenario/disasm/scenario_engine_v000.asm`: BRK payload修正版の中心部逆アセンブル

## 7. 実画面なしで確定した表示名

静的命名は、PPU shadow・palette・VRAM転送・ループ回数から再現できる動作に限定した。
素材内容を見ないと分からない「雪」「雷」などの俗称は含めない。

| ID | 静的表示名 | 根拠となる処理 |
|---:|---|---|
| `$00` | effect終了／cancel | active slot終了＋完了通知 |
| `$01/$1F` | 輝度lookup palette変換／開始 | RGB→輝度lookup、target CGRAM生成 |
| `$02/$20` | RGB最大component palette変換／開始 | 各色の最大componentからtarget生成 |
| `$03` | RGB反転＋色空間palette変換 | `$7FFF` XORとROM lookupによる変換 |
| `$0F/$10` | `$4E:0C` graphics upload（BG1 ONあり／なし） | 転送元 `$4E:0C`、`TM/TS` BG1 bit |
| `$11` | camera white flash | target CGRAMを`$7FFF`でfill |
| `$22` | master brightness 0→15 | INIDISP shadow `$0353`へ44 frame単調表 |
| `$24/$25` | overlay animation OFF／mode 1 | `$1CF2`とrenderer maskのclear/set |
| `$2C` | BG2 1-frame blink loop | BG2 bitを毎frame clear/set、cancelまで反復 |
| `$31` | table式white palette flash | black/white fillと固定delay列 |
| `$32/$3E` | no effect | 完了通知だけを行う同一handler |
| `$35` | BG2 21-frame blink | 4-frame周期でBG2を点滅、最後はON |
| `$40` | random間隔white palette flash loop | 8–71 frame待機とwhite fillを反復 |
| `$45` | master brightness 15→0 | INIDISP brightnessを各8 tickで減少 |
| `$47–$4A` | motion table selector 2/3/1/0 | `$5D42`への定数代入 |
| `$50/$51` | WRAM buffer progressive mask `$2C00/$3800` | 擬似random bit maskを段階適用してupload |

このほか、`$08/$09`、`$0A/$27`、`$0B/$37`、`$2A`は画面内容ではなく
「overlay animation」「graphics transfer」「variant selector」という構造名まで確定した。
全名称・英語説明・確度はJSONの`name`、`static_semantics`、`semantic_confidence`を正本とする。

形式上の残件はない。画面上の俗称（例: 特定IDがどの方向のワイプか）は、移植ABIとは分離した
表示名メタデータとして将来追加できる。
