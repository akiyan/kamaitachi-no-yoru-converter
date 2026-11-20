"""オープニング血しぶき(background 00)の生データとパレット状態を out/title へ出力する。

出力物:
  out/title/blood_opening.json            … メタ + 各段階パレット + 生インデックス(行hex)
  out/title/blood_opening_indices.4bpp.bin … 1ドット4bitの生インデックス(2px/byte, 左=上位nibble)
  out/title/blood_opening_stage{0,1,2}.png … 各段階の参考描画

## データの根拠（実ROM検証）
- 画像: gfx_id 00 / tileset 00 / tilemap `00 $25D255`。512x448, 4bpp, 全タイル BG palette番号=1。
  各ドットは色インデックス 0..15（0=透明/backdrop, 1..15=パレット色）。
- 第0段階(隠し)パレット: ROMに完全な形で存在。
    file 0x128492(bg00描画用, 先頭1byteはmeta) / file 0x14A9(bank$00, color0込み16色)。
    15色 = 5色グレーランプ(165,156,148,140,132)×3。3グループ同一色のため血が紙と同化＝不可視。
- 第1/第2段階パレット: 正確な紙グレーランプを保持した赤パレットはROM内に静的には存在しない
    （ROM全域検索で 165,156,148,140,132 ランプは全グレー版2箇所のみ）。
    → 実機はオープニングのコードでCGRAMを段階的に書き換えて生成している。
    インデックス帯→段階の対応は実機フレーム(0:12 / 0:13)との一致で確定:
      idx 1-5 (group0) = 第1段階で赤化（上中央のコンパクトな塊＋細い飛沫）
      idx 6-10(group1) = 第2段階で赤化（広く拡散する本体）
      idx 11-15(group2)= 紙（最後まで灰色）
    血の赤ランプ実値は ROM file 0x14E9 付近に存在する赤ランプ
      BGR15 000E,000C,000A,0008,0006 = RGB (115,99,82,66,49) を採用（shade 0..4）。
  ※ stage1/stage2 の各色は「ROM由来の赤ランプ実値 × 確定済みインデックス帯構造」で構成した
    正確な再構成。色そのものはコード生成のため、ROMの単一連続バイト列としては保存されていない。
"""
from __future__ import annotations

import json
from pathlib import Path

from romlib import load_rom, lorom_to_file
import render_backgrounds as RB

GFX_ID = 0x00
REFS = Path("refs/kamaitachi-sfc-english")
OUT = Path("out/title")

# 画面は 32x28 タイル = 256x224。
PAPER_BGR15 = [0x5294, 0x4E73, 0x4A52, 0x4631, 0x4210]      # 165,156,148,140,132
BLOOD_BGR15 = [0x000E, 0x000C, 0x000A, 0x0008, 0x0006]      # 115,99,82,66,49 (ROM 0x14E9)


def decode_indices(tileset: bytes, tilemap: bytes) -> list[list[int]]:
    Wt, Ht = RB.WIDTH_TILES, RB.HEIGHT_TILES
    img = [[0] * (Wt * 8) for _ in range(Ht * 8)]
    for ty in range(Ht):
        for tx in range(Wt):
            o = (ty * Wt + tx) * 2
            e = tilemap[o] | (tilemap[o + 1] << 8)
            tid = e & 0x3FF
            xf = bool(e & 0x4000)
            yf = bool(e & 0x8000)
            for py in range(8):
                sy = 7 - py if yf else py
                for px in range(8):
                    sx = 7 - px if xf else px
                    img[ty * 8 + py][tx * 8 + px] = RB.decode_tile_pixel(tileset, tid, sx, sy)
    return img


def color_entry(index: int, bgr15: int) -> dict:
    r, g, b = RB.bgr15_to_rgb(bgr15 & 0x7FFF)
    return {"index": index, "bgr15": f"0x{bgr15 & 0x7FFF:04X}", "rgb": [r, g, b]}


def build_palette(groups_red: set[int]) -> list[dict]:
    """idx0=透明(black) + idx1..15。group=(idx-1)//5, shade=(idx-1)%5。"""
    cols = [color_entry(0, 0x0000)]
    for idx in range(1, 16):
        group, shade = (idx - 1) // 5, (idx - 1) % 5
        bgr = BLOOD_BGR15[shade] if group in groups_red else PAPER_BGR15[shade]
        cols.append(color_entry(idx, bgr))
    return cols


def render_png(indices, palette_cols, path: Path) -> None:
    try:
        from PIL import Image
    except ModuleNotFoundError:
        return
    lut = [tuple(c["rgb"]) for c in palette_cols]
    im = Image.new("RGB", (len(indices[0]), len(indices)))
    im.putdata([lut[ci] for row in indices for ci in row])
    im.resize((im.width * 2, im.height * 2), Image.NEAREST).save(path)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rom = load_rom()
    tileset = (REFS / "decompressed tilesets from JP game" / f"decompressed tileset {GFX_ID:02X}.bin").read_bytes()
    tilemap = RB.find_tilemap(REFS, GFX_ID).read_bytes()
    indices = decode_indices(tileset, tilemap)
    height, width = len(indices), len(indices[0])

    # --- 生インデックス: 4bpp packed bin (2px/byte, 左=上位nibble) ---
    packed = bytearray()
    for row in indices:
        for x in range(0, width, 2):
            hi = row[x] & 0xF
            lo = row[x + 1] & 0xF if x + 1 < width else 0
            packed.append((hi << 4) | lo)
    (OUT / "blood_opening_indices.4bpp.bin").write_bytes(packed)

    # --- 生インデックス: 1px=1hex の行文字列（JSON自己完結・無損失） ---
    rows_hex = ["".join(f"{ci & 0xF:X}" for ci in row) for row in indices]

    pal_ptr, map_ptr, tile_ptr = RB.read_gfx_ptrs(rom, GFX_ID)
    stage0 = build_palette(set())       # 全グレー（隠し）
    stage1 = build_palette({0})         # idx1-5 赤
    stage2 = build_palette({0, 1})      # idx1-10 赤

    data = {
        "description": "かまいたちの夜 オープニング血しぶき: 生4bppインデックスと2段階パレットアニメの各段階パレット",
        "source": {
            "gfx_id": "0x00",
            "tileset": "refs decompressed tileset 00.bin",
            "tilemap": "refs 00 $25D255 combined tilemap.bin",
            "rom_palette_payload_file": f"0x{lorom_to_file(pal_ptr):06X}",
            "rom_palette_lorom": f"0x{pal_ptr:06X}",
            "rom_hidden_palette_copy_file": "0x0014A9 (bank $00, color0込み16色)",
            "tilemap_palette_number": 1,
        },
        "image": {
            "width": width,
            "height": height,
            "bpp": 4,
            "note": "各値=色インデックス0..15。0=透明/backdrop。全タイルBGパレット番号=1。",
            "raw_index_packed_file": "blood_opening_indices.4bpp.bin",
            "raw_index_packed_format": "row-major, 2px/byte, 左ピクセル=上位nibble",
            "raw_index_rows_hex": rows_hex,
        },
        "index_groups": {
            "note": "idx1..15を group=(idx-1)//5, shade=(idx-1)%5 に分解。group=血のアニメ段階, shade=紙テクスチャ濃淡。",
            "group0_idx_1_5": "第1段階で赤化（実機0:12: 上中央の塊＋細い飛沫）",
            "group1_idx_6_10": "第2段階で赤化（実機0:13: 広く拡散する本体）",
            "group2_idx_11_15": "紙。最後まで灰色（外周＋島状に残る）",
        },
        "palette_stages": {
            "stage0_hidden": {
                "desc": "隠し状態。3グループ同一グレー＝血が紙と同化して不可視。ROMに完全な形で存在(exact)。",
                "exact_from_rom": True,
                "rom_file_offset": "0x0014A9 / 0x128493",
                "colors": stage0,
            },
            "stage1": {
                "desc": "第1段階。idx1-5(group0)を血赤へ。idx6-15は紙グレーのまま。",
                "exact_from_rom": False,
                "reconstruction": "ROM由来の赤ランプ(0x14E9: 115,99,82,66,49)×確定済みインデックス帯。色はコードがCGRAM書換で生成。",
                "colors": stage1,
            },
            "stage2": {
                "desc": "第2段階。idx1-10(group0+1)を血赤へ。idx11-15(group2)は紙グレー。",
                "exact_from_rom": False,
                "reconstruction": "同上。最大血量。",
                "colors": stage2,
            },
        },
        "blood_ramp_bgr15_from_rom": [f"0x{w:04X}" for w in BLOOD_BGR15],
        "paper_ramp_bgr15_from_rom": [f"0x{w:04X}" for w in PAPER_BGR15],
    }
    (OUT / "blood_opening.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )

    render_png(indices, stage0, OUT / "blood_opening_stage0.png")
    render_png(indices, stage1, OUT / "blood_opening_stage1.png")
    render_png(indices, stage2, OUT / "blood_opening_stage2.png")

    print(f"wrote {OUT}/blood_opening.json ({width}x{height}, {len(packed)} bytes packed indices)")


if __name__ == "__main__":
    main()
