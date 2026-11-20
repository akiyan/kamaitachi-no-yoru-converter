# 背景GFX形式・抽出仕様 v000

## 結論

ROMの背景GFXポインタ表 `$25:8000`（file `$128000`）にある **130レコード
（ID `$00–$81`）を全件展開し、256×224 RGB PNG 131枚として合成できた**。ID `$66`
だけは同じタイルセットに対してtilemapが2面ある。シナリオ正規IRに存在するBG切替
1,316箇所は107 IDを参照し、抽出資源に対する未解決参照は0件である。

正本:

- ROM直読展開物: `out/backgrounds/rom_decompressed_v000/`
- PNG: `out/backgrounds/png_rom_v000/`
- 全131面一覧: `out/backgrounds/background_contact_sheet_v000.png`
- 全ポインタ・ハッシュ・使用tile/palette: `out/backgrounds/background_manifest_rom_v000.json`
- シナリオ参照との結合: `docs/scenario/disasm/background_scenario_usage_v000.json`
- 自動検証結果: `docs/scenario/disasm/background_validation_v000.json`

## ポインタ表

1レコードは9 byteで、24-bit little-endian LoROM pointerが3本並ぶ。

| +offset | 内容 |
|---:|---|
| `$00` | palette payload |
| `$03` | compressed tilemap |
| `$06` | compressed 4bpp tileset |

tilemap pointerはlow wordのbit15が省略されるレコードがあるため、CPUアドレスへ直す前に
`pointer | $008000` とする。ID `$66`には表の主pointer `$46:C0AF`に加えて、直後の
`$46:C1B8`にも第2 tilemapがある。

## パレットpayload

先頭1 byteはCGRAM palette row maskである。bit7から順にpalette row 0、1、…、7を
表す。セットされたbitを上位側から走査し、各rowについて続く15個のlittle-endian
BGR15色をcolor 1–15へ置く。color 0はpayloadに含まれず暗黙値である。

```text
mask bit:  7  6  5  4  3  2  1  0
CGRAM row: 0  1  2  3  4  5  6  7
payload:   set bit 1個につき 15 × uint16_le BGR15
```

全130レコードで、maskのpopcountから算出した長さとpalette pointerからtileset pointer
直前までのpayload長が一致した。未ロードのrowは黒で初期化する。ID `$3B`および
`$58–$81`の多くはtilemapがrow 0も使うが、各レコードはrow 0を供給しない。これは単体背景
ではなく、既存CGRAMを継承して合成するoverlay、sprite、UI、animation frameを含むためである。

## 展開後データ

- tileset: SNES planar 4bpp、8×8 pixel、1 tile = 32 byte
- tilemap: 32×28 entry、1 entry = 16-bit little-endian、合計1,792 byte
- entry bit `$0000–03FF`: tile ID
- entry bit `$1C00`: palette row
- entry bit `$4000`: X flip
- entry bit `$8000`: Y flip
- 出力: 32×8 by 28×8 = **256×224 pixel**

全tilemapについて最大tile IDが対応tileset内に収まることを確認した。全PNGはRGB、
256×224、単色画像なし。検査結果は `background_validation_v000.json` の `valid=true`。

## シナリオ命令との対応

背景IDを持つ命令は次の2つだけである。

| token | 引数 | 意味 |
|---|---|---|
| `$1027` | `(step, bg_id)` | 新BGロード＋黒からのpalette fade-in＋完了待ち |
| `$1029` | `(step, bg_id)` | `$1027`派生。handler内でstepを+1 |

`$1028/$102A`は現在BGを黒へfade-outする1引数命令で、引数はstep値でありBG IDではない。
このABIで正規IR全570 blockを走査した結果は以下。

- `$1027`: 1,284 site
- `$1029`: 32 site
- 合計: 1,316 site
- 参照される背景ID: 107種
- 表に存在しない背景ID参照: 0

未参照23 ID（`$3B,$4F,$58–$67,$70,$7C,$7E–$80`の一部）は、到達可能シナリオVMの
BG切替命令から直接選ばれない補助資源である。タイトル/UI/overlay/animationなど、別の描画
serviceから使われるものを同じGFX表が収容しているため、「130件すべてが静止背景」という意味
ではない。

## 再生成

```sh
.venv/bin/python tools/decompress_backgrounds.py
PYTHONPATH=tools .venv/bin/python tools/render_backgrounds.py --all \
  --out-dir out/backgrounds/png_rom_v000 \
  --manifest out/backgrounds/background_manifest_rom_v000.json
.venv/bin/python tools/analyze_scenario_background_usage.py
.venv/bin/python tools/validate_backgrounds.py
```

`decompress_backgrounds.py`は`original.smc`からtilemap/tilesetを直接展開するPython実装で、
実行時に技術参照repoの生成済みbinを必要としない。移植の照合として参照repoの261中間fileと
byte単位で比較し、261/261一致した。さらに生成PNG 131枚も旧系統と全てbyte一致した。

## 背景表とは別のシルエット系

人物シルエットは別系統で、control input `$000–$2F5`、frame ID `$000–$3AB`、2bpp
sprite graphics、OAM配置、16×16 grid、construction/animation列からなる。940 frameの透過
PNG、26 animation GIF、シナリオ上の背景対応771組、背景付きanimation 29組まで抽出済み。
形式と出力は`docs/silhouette_format_v000.md`を参照。
