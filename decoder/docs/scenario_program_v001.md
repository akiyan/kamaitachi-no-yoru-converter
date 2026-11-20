# シナリオプログラム構造・移植仕様 v001

> v000の中心部仕様を継承し、開始点、外部BRKサービス、進行状態を追補・訂正する。  
> 機械可読資料: `docs/scenario/disasm/scenario_services_v001.json`

## 1. v001で確定した訂正

- `BRK #$1C` のサブコマンド表は `$04:8AB5` ではない。命令 `$04:9848 LDA $8AB5,X`
  の実行時DBRが `$01` なので、実体は **`$01:8AB5–$01:8B10`**。
- 表は128本ではなく **46本（index `$00–$2D`）**。直後の `$01:8B11` は名前レコード用の
  別テーブルであり、以後をハンドラポインタとして読むのは誤り。
- 各wordはRTSディスパッチ用の「入口-1」。例: index `$0D` の格納値 `$9A49` に対し、
  実入口は `$04:9A4A`。
- rawサブコマンドのbit7は `$03C1` による条件付き実行属性。呼出先indexは `raw & $7F`。

## 2. シナリオ開始カーソル3本

開始点は連続した9バイト表ではなく、bank `$00` の3経路が即値を `$0408/$040A` に設定する。
いずれも「圧縮シナリオ基底に対するpacked cursor」で、`$00:9A4A` を通して実読取位置になる。

| 書込元 | packed cursor | `$9A4A` 後 | 用途 |
|---|---|---|---|
| `$00:8B09` | `$2F:E708` | `$05:FCE2` | launcher path 0 |
| `$00:8AA5`（同値を`$00:8E5C`でも設定） | `$2F:E80D` | `$05:FD02` | launcher path 1 |
| `$00:8F43` | `$2F:F189` | `$05:FE32` | new game story |

3本目は最初に `0x1023 1`, `0x1023 2`, …という初期化列を実行し、既知の本文冒頭
`$05:FE79.7` へ進む。したがって本文アドレスを直接開始点として保存するのではなく、
初期化イベントを含むpacked cursorを保存することが移植互換上必要。

保存時は現在のpacked cursorを含むactive state `$70:0008–$70:000E` を、選択スロットの
`$70:02D0+X–$70:02D6+X` へ複写する（`$04:A000–$04:A020`）。読込時は逆方向に複写し、
`$04:9C02` / `$04:A0DC` が `$70:02D4+X` からシナリオカーソルを復元する。

## 3. `BRK #$00/#$01/#$02` スケジューラABI

3つのsignatureはすべて表値 `$00:81B4`、実入口 `$00:81B5` を共有する。BRK直後のレコードは
先頭byteで長さが変わる。

| 形式 | 長さ | 意味 |
|---|---:|---|
| `op_nonzero, signal` | 2 byte | `op=1`なら信号set、それ以外ならclear。`signal=(bit<<3)|slot` |
| `00, wait_mask_lo, wait_mask_hi` | 3 byte | 現コルーチンへ依存maskを登録してyield |

`slot` は0–7、`bit` は0–31。実装はDP `$0300` の `$32,$34,…,$40` をactive signal mask、
`$22,$24,…,$30` をpending dependency mask、`$12,$14,…,$20` を退避stack pointerとして使う。
待機中maskとactive maskが交差すると該当コルーチンを再開し、消費した信号をclearする。

このため、`00` で始まる形を2 byteと仮定したv000 listingの一部は命令境界が1 byteずれる。
移植版の正本は上記の可変長レコードであり、通常命令として平坦化してはならない。

## 4. 進行状態の分離

シナリオVMから見える状態は少なくとも次の3層に分かれる。

| 状態 | ROM実装 | 操作subcommand |
|---|---|---|
| persistent progress flags | SRAM `$70:0010–$70:001F`、参照側 `$70:0018…` | `$23` set, `$24` clear, `$25` test |
| working progress flags | WRAM `$0BB1…` | `$26` set, `$27` clear, `$28` test |
| 3-bit route/choice field | SRAM `$70:0208+X` low 3bit | `$1F` write, `$20/$21` read, `$22` clear |

flag番号は `$04:9DCC` で `byte_index=id>>3`, `mask=1<<(id&7)` に変換する。
条件JMPの実処理は `$25` / `$28` のcarry結果を使う。よって移植APIではpersistentとworkingを
同じboolean配列へ統合せず、保存対象の違う2空間として保持する。

## 5. 移植用の開始・保存モデル

```text
NewGame(seed):
    cursor = unpack_with_9A4A(seed)
    persistent = zeroed/default SRAM state
    working = persistent working copy

Save(slot):
    slot.cursor = pack(active cursor + bit buffer state)
    slot.persistent = persistent
    slot.route_fields = route_fields

Load(slot):
    active = slot
    cursor = unpack_with_9A4A(slot.cursor)
```

ROM互換のデコーダは3本のseed、現在byte、bank、bit bufferを区別する。ホスト側で単一の
「文字オフセット」へ丸めると、非byte境界の分岐・再開時に一致しない。

## 6. 現在の完全性

- シナリオ中心部 `$00:9533–$00:B51B`: v000でbyte被覆済み。
- 開始カーソル3本と保存・復元経路: 確定。
- `BRK #$1C`: 46入口を全列挙済み。シナリオ中心部が使うaliasとcall siteはJSONへ収録。
- persistent/working/3-bit進行状態: アドレス、bit割当、set/clear/testを確定。
- `BRK #$00/#$01/#$02`: 可変長レコードと8コルーチンスケジューラを確定。

残る意味解析は、46入口のうちシナリオ中心部から直接使われないUI・セーブ管理系の命名と、
個々のprogress flag IDに対応する物語上の名称である。フォーマット移植に必要なデータ幅・
保存領域・dispatch規則は本版までに確定した。
