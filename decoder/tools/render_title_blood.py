"""タイトル「かまいたちの夜」血文字(bg67)を雪面(bg00)に重ねて描画する。

## 構造（実ROM検証）
- 背景 = bg00（雪面）。隠しグレーパレット(165,156,148,140,132 の3連ランプ)で描かれる雪。
- タイトル文字 = bg67。全絵柄はタイルマップのパレット番号2のタイルに入る
  （パレット番号0のタイルは全て透明=index0）。color index 0 = 透明。
    idx 1-5  : 赤い文字本体（透明隣接2.1% = 内部）
    idx 8-15 : 白/グレーの縁取り（透明隣接59.8% = 縁）
- bg67 のパレットペイロード(file 0x2344E1)は赤15色だけで縁取り色を含まない。
  本物のタイトルCGRAMは bank$00 の演出パレット表 file 0x001513 にある:
    idx0=透明, idx1-5=赤(115,99,82,66,49), idx6-15=グレー(156,148,140,132)。
  縁取り(idx8-15=140/132)は暗い雪部では白く、明るい雪部ではグレーに見える＝「白とグレーの縁取り」。

出力(out/title/):
  title_kamaitachi.png            … bg67 を bg00 雪面に重ねた完成画（実機と一致）
  title_kamaitachi_overlay.png    … bg67 のみ(背景透過RGBA, 重ね合わせ用)
"""
from __future__ import annotations

from pathlib import Path

from romlib import load_rom
import render_backgrounds as RB

REFS = Path("refs/kamaitachi-sfc-english")
OUT = Path("out/title")
TITLE_PAL_FILE = 0x001513   # bank$00 タイトルCGRAM: idx0透明/1-5赤/6-15灰
W, H = RB.WIDTH_TILES, RB.HEIGHT_TILES
SNOW = [(0, 0, 0)] + [(v, v, v) for _ in range(3) for v in (165, 156, 148, 140, 132)]


def indices(gfx: int) -> list[list[int]]:
    ts = (REFS / "decompressed tilesets from JP game" / f"decompressed tileset {gfx:02X}.bin").read_bytes()
    tm = RB.find_tilemap(REFS, gfx).read_bytes()
    out = [[0] * (W * 8) for _ in range(H * 8)]
    for ty in range(H):
        for tx in range(W):
            o = (ty * W + tx) * 2
            e = tm[o] | (tm[o + 1] << 8)
            tid = e & 0x3FF
            xf = bool(e & 0x4000)
            yf = bool(e & 0x8000)
            for py in range(8):
                sy = 7 - py if yf else py
                for px in range(8):
                    sx = 7 - px if xf else px
                    out[ty * 8 + py][tx * 8 + px] = RB.decode_tile_pixel(ts, tid, sx, sy)
    return out


def main() -> None:
    from PIL import Image
    OUT.mkdir(parents=True, exist_ok=True)
    rom = load_rom()
    tpal = [RB.bgr15_to_rgb((rom[TITLE_PAL_FILE + i * 2] | (rom[TITLE_PAL_FILE + i * 2 + 1] << 8)) & 0x7FFF)
            for i in range(16)]
    bg00 = indices(0x00)
    bg67 = indices(0x67)

    comp = Image.new("RGB", (W * 8, H * 8))
    over = Image.new("RGBA", (W * 8, H * 8), (0, 0, 0, 0))
    cp, op = comp.load(), over.load()
    for y in range(H * 8):
        for x in range(W * 8):
            t = bg67[y][x]
            if t:
                cp[x, y] = tpal[t]
                op[x, y] = (*tpal[t], 255)
            else:
                s = bg00[y][x]
                cp[x, y] = SNOW[s] if s else (0, 0, 0)
    comp.resize((W * 16, H * 16), Image.NEAREST).save(OUT / "title_kamaitachi.png")
    over.resize((W * 16, H * 16), Image.NEAREST).save(OUT / "title_kamaitachi_overlay.png")
    print(f"wrote {OUT}/title_kamaitachi.png and _overlay.png")
    print("title palette:", {i: tpal[i] for i in range(16)})


if __name__ == "__main__":
    main()
