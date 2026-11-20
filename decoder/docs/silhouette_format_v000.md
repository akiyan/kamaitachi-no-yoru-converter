# シルエット形式・抽出仕様 v000

## 抽出結果

人物シルエット系をエミュレータなしで全件展開した。

- control input: **758件**、`$000–$2F5`
- frame ID: **940件**、`$000–$3AB`
- raw OAM透過PNG: **940枚**（旧版はplane選択欠落。修正版で再生成が必要）、256×256 RGBA
- 複数stepのconstruction animation: **26本**（確認用GIF）
- シナリオ上の背景↔シルエット: **771組**、未解決load 0
- 背景subtract合成animation: **29組**（24 animation control）
- シナリオのload/free命令: **1,541 site、682 control input、欠落0**
- 自動検証: `valid=true`（frame `$384`だけが意図的な完全透明配置）

正本:

- ROM直読展開物: `out/silhouettes/rom_decompressed_v000/`
- PNG: `out/silhouettes/png_oam_v000/`
- GIF: `out/silhouettes/animations_oam_v000/`
- frame/control manifest: `out/silhouettes/silhouette_manifest_oam_v000.json`
- animation manifest: `out/silhouettes/silhouette_animation_manifest_oam_v000.json`
- 背景↔シルエット表: `docs/scenario/background_silhouette_pairs_v000.md`
- 同・機械可読正本: `docs/scenario/disasm/background_silhouette_pairs_v000.json`
- 背景subtract静止合成: `out/silhouettes/composited_v000/`
- 背景subtract animation: `out/silhouettes/composited_animations_v000/`
- シナリオ参照: `docs/scenario/disasm/silhouette_scenario_usage_v000.json`
- 検証: `docs/scenario/disasm/silhouette_validation_v000.json`

## ROM内テーブル

| file | LoROM | 内容 |
|---:|---:|---|
| `$258000` | `$4B:8000` | control input→construction pointer、758×3 byte |
| `$2588E2–259CFD` |  | construction data |
| `$259CFE` | `$4B:9CFE` | frame ID→X/Y grid pointer、940×3 byte |
| `$25A802` | `$4B:A802` | frame ID→OAM attribute pointer、940×3 byte |
| `$25B306` | `$4B:B306` | frame ID→control input、940×2 byte |
| `$25BA5E` | `$4B:BA5E` | control input→compressed 2bpp graphics pointer、758×3 byte |
| `$25C340` | `$4B:C340` | control input→展開サイズ、758×2 byte |
| 主に`$260000–2EC40E` |  | compressed 2bpp graphics |

OAM/grid本体は複数bankへ分散する。全アドレス範囲は参照ノート
`refs/kamaitachi-sfc-english/silhouettes/kamaitachi silhouette decompression.txt`に整理されている。

## 2bpp graphics圧縮

展開buffer上限は`$2000` byte。command byteの上位2 bitで方式、下位6 bitで長さを表す。

| command | 動作 |
|---|---|
| `$00` | 終端 |
| `$01–3F` | `$00`をcommand値個出力 |
| `$40` | 入力pointerを次LoROM bankの`$8000`へ進める |
| `$41–7F` | `$FF`を`command & $3F`個出力 |
| `$80–BF` | 後続のraw byteを`(command & $3F)+1`個コピー |
| `$C0–FF` | 次の1 byteを`(command & $3F)+1`個repeat |

展開後はSNES planar 2bpp、8×8 pixel、1 tile = 16 byte。実データの展開サイズは
`$0200`刻みで`$0200–$2000`、最大512 tile。

## frame配置

X/Y gridは最初の16-bit wordで使用Y行をMSB側から示し、set bitごとに続く16-bit wordで
使用X列を示す。座標単位は16 pixel。setされた各位置に対応してOAM dataからtile ID・属性を
読む。

construction先頭word:

- bit15: group先頭
- bit14: `$091A` flagの扱い
- bit13: sprite size（0=16×16、1=32×32）
- bit12–0: base frame ID

後続word:

- `$0000–1FFF`: high byte=baseからのframe offset、low byte=表示frame数
- `$2000–3FFF`: graphicsを供給するframe ID
- `$6000–7FFF`: 次wordをBGR15 silhouette colorとして設定
- 次のbit15付きwordで当groupが終了

正本rendererはROMのraw OAMを直接描画し、低いOAM indexを前面としてsprite重なりと透明部を
保持する。比較用の32×32 tilemapも出力するが、重なるspriteを平面化するため正本画像には使わない。
construction列に同じframeが複数回現れる場合も順序とdurationを保持する。GIFのdurationは
`round(SNES frames × 1000 / 60 / 10) × 10` ms（GIFの10 ms単位）へ量子化する。連続する
同一画像はencoderが1 frameへ結合してdurationを合算することがある。GIFは観察用に無限loop
するが、runtimeでのgroup反復を断定するものではない。

26 animation controlのうち24件が正規シナリオIRの背景に対応し、背景差分合成は背景との組合せ
29 GIFとなった。残るcontrol `$102/$127`も背景なしOAM GIFとして保持している。各stepの順序と
durationはconstruction wordそのもので、静止代表フレームだけへ潰していない。

## シナリオABI

`$102B–$1036`はpage `$000/$100/$200`に分かれたgraphics resource load/free系列である。
single命令は第1引数、pair命令は第2引数へpage値を加えたものがcontrol inputになる。

- load: 931 site
- free: 12 site
- pair load: 315 site
- pair free: 283 site

正規IR全570 blockの有効IDは682種で、全て`$000–$2F5`の抽出済みcontrol setへ解決した。

## 色と背景subtract

2026-11-17訂正: raw 2bppの2つのplaneは独立した1bppパターンを格納する。
raw OAM属性のpalette値0はplane 0、値1はplane 1を選択する。全940 frameのraw属性は
この2値だけを使う。従来の「index 1–3をすべてmaskにする」解釈は誤りで、別spriteの
頭・脚が混入していた。control `$040` / frame `$06F` の集合人物で顕著に再現する。

実コード `$02:890C/$02:8933` は `$01:84DA` のpointer表で指定されたCGRAM位置だけに
construction colorを書き込む。最初のlist `$01:84E2` はbyte offset
`$02,$06,…,$1E`（palette 0のodd index）と `$28,$2A,$2C,$2E,$38,$3A,$3C,$3E`
（palette 1でbit 2が立つindex）を選ぶ。`$02:87E2–8830` のOAM補正と
`$02:85C0–863A` のgraphics配置を経て、rawデータでの選択は上述のplane対応になる。
rendererではpaletteを失う前にこの選択を適用する。
実機は背景の各BGR15成分からsilhouette色を飽和減算する。default `$04E7`のほか
`$001F/$7C1F/$4204/$7FE0`もconstructionで指定する。

`render_background_silhouette_composites.py`はこの5-bit成分減算を行い、771対応組を静止PNG化する。
`render_background_silhouette_animations.py`は同じ演算をconstructionの全stepへ適用する。これは
シナリオ命令の近傍BG遷移を使った移植用合成であり、同時に走るpicture effectや継承CGRAMまで
含むcycle/scanline単位の実画面保証ではない。raw OAM属性、2bpp index、BGR15色、背景IDは別々に
manifestへ保持しているので、移植先でPPU相当合成へ差し替えられる。

## 再生成

```sh
.venv/bin/python tools/decompress_silhouettes.py
PYTHONPATH=tools .venv/bin/python tools/render_silhouettes.py \
  --input-root out/silhouettes/rom_decompressed_v000 \
  --out-dir out/silhouettes/png_oam_v000 \
  --manifest out/silhouettes/silhouette_manifest_oam_v000.json
PYTHONPATH=tools .venv/bin/python tools/render_silhouette_animations.py
.venv/bin/python tools/analyze_scenario_silhouette_usage.py
.venv/bin/python tools/analyze_background_silhouette_pairs.py
.venv/bin/python tools/render_background_silhouette_composites.py
.venv/bin/python tools/render_background_silhouette_animations.py
.venv/bin/python tools/validate_silhouettes.py
```

`decompress_silhouettes.py`は`original.smc`からRLE、construction、grid、raw OAMを直接読む。
技術参照repoの758 graphics＋940 tilemap、計1,698 fileとのbyte比較は全件一致した。
