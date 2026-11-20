"""オープニングの血しぶき（background 00）の2段階パレットアニメを再現する。

## 発見した仕組み（実ROMデータで確認）
背景 gfx_id 00（tileset 00 / tilemap `00 $25D255`）は、紙テクスチャの上に
血しぶきが描かれた1枚の4bpp画像。ピクセルは色インデックス 1..15 を使う。

ROMが保持する background_00 のパレット（file `0x128492`、`render_backgrounds.palette_cgram`
が読む領域）は、15色が **5色グレーランプ×3回の繰り返し** になっている:

    idx  1- 5 : 165,156,148,140,132 (gray)   ← グループ0
    idx  6-10 : 165,156,148,140,132 (gray)   ← グループ1（idx1-5と同一）
    idx 11-15 : 165,156,148,140,132 (gray)   ← グループ2（同一）

3グループが同一グレーのため、初期状態では血しぶきが紙と完全に同化して見えない。
（同じ全グレー版が file `0x14AB`（bank $00 のコード/データ領域）にも置かれている。）

色インデックスを `group=(ci-1)//5`, `shade=(ci-1)%5` に分解すると、
shade=紙テクスチャの濃淡、group=血しぶきのアニメ段階を表す:

    グループ0 (idx 1- 5) : 第1段階の血しぶき（上中央のコンパクトな塊＋細い飛沫の筋）
    グループ1 (idx 6-10) : 第2段階の血しぶき（広く拡散する本体）
    グループ2 (idx11-15) : 紙（最後まで灰色のまま。外周＋島状に残る）

ゲームはオープニングで CGRAM を2段階に書き換える:
    第1段階: グループ0 を赤へ → 実機 0:12 の画
    第2段階: グループ1 も赤へ → 実機 0:13 の画
それぞれ実機スクリーンショットと一致することを確認済み。

## 使い方
    python3 tools/render_blood_opening.py
出力: out/backgrounds/blood_opening/ に hidden/stage1/stage2 の PNG/PPM。
"""
from __future__ import annotations

from pathlib import Path

from romlib import load_rom
import render_backgrounds as RB

GFX_ID = 0x00
REFS = Path("refs/kamaitachi-sfc-english")
OUT = Path("out/backgrounds/blood_opening")


def decode_index_image(tileset: bytes, tilemap: bytes) -> list[list[int]]:
    W, H = RB.WIDTH_TILES, RB.HEIGHT_TILES
    idx = [[0] * (W * 8) for _ in range(H * 8)]
    for ty in range(H):
        for tx in range(W):
            o = (ty * W + tx) * 2
            e = tilemap[o] | (tilemap[o + 1] << 8)
            tid = e & 0x3FF
            xf = bool(e & 0x4000)
            yf = bool(e & 0x8000)
            for py in range(8):
                sy = 7 - py if yf else py
                for px in range(8):
                    sx = 7 - px if xf else px
                    idx[ty * 8 + py][tx * 8 + px] = RB.decode_tile_pixel(tileset, tid, sx, sy)
    return idx


def paper(shade: int) -> tuple[int, int, int]:
    v = 170 - shade * 9
    return (v, v, v)


def blood(shade: int) -> tuple[int, int, int]:
    return (max(55, 150 - shade * 20), 12, 8)


def render(idx: list[list[int]], red_groups: set[int]) -> list[list[tuple[int, int, int]]]:
    img = []
    for row in idx:
        out_row = []
        for ci in row:
            if ci == 0:
                out_row.append((0, 0, 0))
                continue
            group, shade = (ci - 1) // 5, (ci - 1) % 5
            out_row.append(blood(shade) if group in red_groups else paper(shade))
        img.append(out_row)
    return img


def write_png_ppm(image, stem: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    RB.write_ppm(OUT / f"{stem}.ppm", image)
    try:
        from PIL import Image
        h, w = len(image), len(image[0])
        im = Image.new("RGB", (w, h))
        im.putdata([c for row in image for c in row])
        im.resize((w * 2, h * 2), Image.NEAREST).save(OUT / f"{stem}.png")
    except ModuleNotFoundError:
        pass
    print(OUT / stem)


def main() -> None:
    rom = load_rom()
    tileset = (REFS / "decompressed tilesets from JP game" / f"decompressed tileset {GFX_ID:02X}.bin").read_bytes()
    tilemap = RB.find_tilemap(REFS, GFX_ID).read_bytes()
    idx = decode_index_image(tileset, tilemap)
    write_png_ppm(render(idx, set()), "hidden")          # 初期: 全グレー（血が見えない）
    write_png_ppm(render(idx, {0}), "stage1")            # 第1段階: idx 1-5 を赤
    write_png_ppm(render(idx, {0, 1}), "stage2")         # 第2段階: idx 1-10 を赤


if __name__ == "__main__":
    main()
