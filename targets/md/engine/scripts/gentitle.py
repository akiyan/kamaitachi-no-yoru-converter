#!/usr/bin/env python3
"""タイトルの雪面と文字を、固定タイルとCRAM差し替え用のパレット段に変換する。

--source-dir は変換パイプラインが原典から作る title.json と、色番号を保った
snow.png / logo.png を読む。パレット段は原典が書き込む値を MD の色に変換したもの。

--art-dir は自作画像を使う。bg_title.png、bg_title_stage01.png、bg_title_stage02.png が
同じ画素インデックスを持つ場合、色の変化が3段階すべてで一致するインデックスを共有する。
通常のRGB画像は、初めて変化する段階ごとに画素を分けて15色に収める。
fg_title.png を前景とし、RGBA の縁取りも保持する。

--output-dir（既定 src）へ title_img.{c,h} を出力する。
雪面は PAL1、文字は PAL2 で表示する（PAL0 は textfb が index0/14/15 を予約するため衝突回避）。
雪面の段: 0=隠れた雪、1=第1飛沫、2=第2飛沫（補間0）、3以降=補間1..31。文字の段: 補間0..31。
"""
import argparse
import json
from pathlib import Path
import re

import numpy as np
from PIL import Image
import genback as G
import title_fade

W, H = 256, 224
TW, TH = 32, 28
THR = 30.0          # |Δ| 合計がこれ超で「変化（赤くなった）」
BLEND_STEPS = 31

parser = argparse.ArgumentParser(description=__doc__)
inputs = parser.add_mutually_exclusive_group(required=True)
inputs.add_argument("--source-dir", type=Path)
inputs.add_argument("--art-dir", type=Path)
parser.add_argument("--output-dir", type=Path, default=Path("src"))
parser.add_argument("--symbol-prefix", default="", help="Prefix generated C symbols")
args = parser.parse_args()
if args.symbol_prefix and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.symbol_prefix):
    parser.error("--symbol-prefix must be a valid C identifier prefix")


def load(name):
    with Image.open(args.art_dir / f"{name}.png") as image:
        pixels = np.asarray(image) if image.mode == "P" and image.size == (W, H) else None
        rgb = np.asarray(image.convert("RGB").resize((W, H), Image.LANCZOS), np.float64)
        return rgb, pixels


def assign(pix, pal):
    d = ((pix[:, None, :] - pal[None, :, :].astype(np.float64)) ** 2).sum(2)
    return d.argmin(1)

def use_indexed_palettes(frames):
    pixels = frames[0][1]
    if pixels is None or any(not np.array_equal(pixels, other) for _, other in frames[1:]):
        return None

    used, sample = np.unique(pixels, return_index=True)
    colors = G.snap_md_rgb([rgb.reshape(-1, 3)[sample] for rgb, _ in frames])
    palettes = np.zeros((3, 16, 3), np.int32)
    remap = np.zeros(256, np.uint8)
    slots = {}
    for index, phases in zip(used, colors.transpose(1, 0, 2)):
        # Equal colors in one phase may need different entries in another phase.
        key = tuple(phases.flat)
        if key not in slots:
            if len(slots) == 15:
                return None
            slots[key] = len(slots) + 1
            palettes[:, slots[key]] = phases
        remap[index] = slots[key]
    return remap[pixels], palettes


def dither_snow(rgb, pal):
    mh, mw = G.BAYER32.shape
    bthr = np.tile(G.BAYER32, (H // mh + 1, W // mw + 1))[:H, :W].ravel()
    random = np.random.RandomState(G.DITHER_SEED).rand(H * W)
    px = rgb.reshape(-1, 3)
    palf = pal.astype(np.float64)
    distance = ((px[:, None, :] - palf[None, :, :]) ** 2).sum(2)
    nearest, second = np.argsort(distance, axis=1)[:, :2].T
    start = palf[nearest]
    direction = palf[second] - start
    strength = (((px - start) * direction).sum(1) / ((direction * direction).sum(1) + 1e-6)).clip(0, 1)
    sparse = np.minimum(strength, 1 - strength)
    noise_weight = np.clip(1 - sparse / G.SPAR, 0, 1)
    threshold = (1 - noise_weight) * bthr + noise_weight * random
    return np.where(strength > threshold, second, nearest).reshape(H, W)


def quantize_rgb_phases(frames):
    base, stage1, stage2 = [rgb for rgb, _ in frames]
    first = np.abs(stage1 - base).sum(2) > THR
    second = (np.abs(stage2 - base).sum(2) > THR) & ~first
    snow = G.weighted_palette(base.reshape(-1, 3).astype(np.uint8), 5)
    indices = 1 + dither_snow(base, snow)
    indices[first] += 5
    indices[second] += 10

    # Use the same neutral colors in all three bands to hide the effect masks.
    palettes = np.zeros((3, 16, 3), np.int32)
    palettes[:, 1:] = np.tile(snow, (3, 1))
    for phase, start, image in ((1, 6, stage1), (2, 6, stage2), (2, 11, stage2)):
        for index in range(start, start + 5):
            pixels = image[indices == index]
            if len(pixels):
                palettes[phase, index] = G.snap_md_rgb(pixels.mean(0))
    return indices, palettes


def md_palette(colors):
    return [G.md_color(color) for color in colors]


def art_logo_steps(colors):
    """Start gray outlines in the splash red and restore them over the blend."""
    steps = []
    for t in range(BLEND_STEPS + 1):
        row = []
        for color in colors:
            r, g, b = (color >> 1) & 7, (color >> 5) & 7, (color >> 9) & 7
            if r == g == b:
                dark_red = 1 + (r * 2) // 3
                red = (dark_red * (BLEND_STEPS - t) + r * t + BLEND_STEPS // 2) // BLEND_STEPS
                neutral = 0 if not g or not t else 1 + (g - 1) * (t - 1) // (BLEND_STEPS - 1)
                color = (red << 1) | (neutral << 5) | (neutral << 9)
            row.append(color)
        steps.append(row)
    return steps


def from_art():
    frames = [load(name) for name in ("bg_title", "bg_title_stage01", "bg_title_stage02")]
    indexed = use_indexed_palettes(frames)
    idx, rgb_palettes = indexed if indexed is not None else quantize_rgb_phases(frames)
    # 赤→雪の補間は、フルRGBで補間してから MD の色に丸めて段差を抑える。
    base_rgb, stage2_rgb = rgb_palettes[[0, 2]]
    snow_steps = [md_palette(p) for p in rgb_palettes]
    snow_steps += [md_palette(G.snap_md_rgb(stage2_rgb + (base_rgb - stage2_rgb) * t / BLEND_STEPS))
                   for t in range(1, BLEND_STEPS + 1)]

    # Foreground uses the alpha channel for transparency and reserves palette index 0.
    with Image.open(args.art_dir / "fg_title.png") as image:
        foreground = np.asarray(image.convert("RGBA").resize((W, H), Image.NEAREST))
    fg_opaque = foreground[:, :, 3] >= 128
    fg_idx = np.zeros((H, W), dtype=np.uint8)
    fg_pal = [0] * 16
    if fg_opaque.any():
        fg_pixels = G.snap_md_rgb(foreground[fg_opaque, :3])
        fg_colors = np.unique(fg_pixels, axis=0)
        if len(fg_colors) > 15:
            # Keep each representable grey, including thin outlines with few pixels.
            grey = fg_colors[np.ptp(fg_colors, axis=1) == 0]
            fg_colors = G.weighted_palette(fg_pixels, 15, seed=grey)
        fg_idx[fg_opaque] = assign(fg_pixels, fg_colors) + 1
        for i, color in enumerate(fg_colors, start=1):
            fg_pal[i] = G.md_color(color)
    kind = "indexed" if indexed is not None else "dithered"
    return idx, snow_steps, fg_idx, art_logo_steps(fg_pal), kind


def from_source():
    manifest = json.loads((args.source_dir / "title.json").read_text())
    if manifest.get("format") != "kamaitachi-md-title" or manifest.get("version") != 1:
        raise ValueError("Unsupported title manifest")
    images = []
    for name in ("snow", "logo"):
        if Path(manifest[name]).name != manifest[name]:
            raise ValueError("Title images must be plain file names")
        with Image.open(args.source_dir / manifest[name]) as image:
            if image.mode != "P" or image.size != (W, H):
                raise ValueError(f"{name} must be a {W}x{H} indexed image")
            images.append(np.asarray(image))
    snow_steps, logo_steps = manifest["snow_steps"], manifest["logo_steps"]
    if (manifest["blend_steps"] != BLEND_STEPS or len(snow_steps) != BLEND_STEPS + 3
            or len(logo_steps) != BLEND_STEPS + 1
            or any(len(row) != 16 or any(v & ~0x0EEE for v in row) for row in snow_steps + logo_steps)):
        raise ValueError("Unexpected title palette steps")
    if images[0].max() > 15 or images[1].max() > 15 or not images[0].all():
        raise ValueError("Title images must use indices 1-15 for snow and 0-15 for lettering")
    return images[0], snow_steps, images[1], logo_steps, "source"


def tile_rows(block):
    rows = []
    for r in range(8):
        v = 0
        for px in range(8):
            v |= int(block[r, px]) << (28 - px * 4)
        rows.append(v)
    return tuple(rows)


def tilemap(idx, attributes, tiles):
    """Deduplicate 8x8 cells. tiles may start with the blank local tile 0."""
    seen = {rows: i for i, rows in enumerate(tiles)}
    tmap = np.zeros(TW * TH, np.uint16)
    for ty in range(TH):
        for tx in range(TW):
            key = tile_rows(idx[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8])
            li = seen.get(key)
            if li is None:
                li = len(tiles); seen[key] = li; tiles.append(key)
            tmap[ty * TW + tx] = attributes | li
    return tmap


idx, snow_steps, fg_idx, logo_steps, kind = from_source() if args.source_dir else from_art()
tiles = []
tmap = tilemap(idx, 1 << 13, tiles)                 # PAL1 属性を焼き込む（back_map と同形式）
fg_tiles = [(0,) * 8]                               # local 0 = ブランク（全透過）
# PAL2, low priority like the snow: shadow mode darkens only cells where neither plane has priority,
# and the brightness fade uses it on both planes (title_fade.py).
fg_map = tilemap(fg_idx, 2 << 13, fg_tiles)
ntiles, fg_n = len(tiles), len(fg_tiles)
# The brightness fade's levels (title_fade.py), weighted by the screen at the end of the blend: how
# many components of the pixels (the lettering's where it is drawn, else the snow's) are at each level.
final = np.where(fg_idx > 0, np.asarray(logo_steps[-1])[fg_idx], np.asarray(snow_steps[-1])[idx])
fade_weights = np.bincount(np.concatenate([(final >> shift & 7).ravel() for shift in (1, 5, 9)]), minlength=8)
fade_levels, fade_shadow = title_fade.tables(fade_weights)


def rows_c(rows, fmt):
    return "".join("    {" + ", ".join(fmt % v for v in row) + "},\n" for row in rows)


args.output_dir.mkdir(parents=True, exist_ok=True)
with (args.output_dir / "title_img.h").open("w") as h:
    guard = f"_{args.symbol_prefix.upper()}TITLE_IMG_H_"
    h.write(f"#ifndef {guard}\n#define {guard}\n#include <genesis.h>\n\n")
    if args.symbol_prefix:
        for symbol in ("title_tiles", "title_map", "title_snow_steps", "title_logo_steps",
                       "fg_title_tiles", "fg_title_map", "title_fade"):
            h.write(f"#define {symbol} {args.symbol_prefix}{symbol}\n")
        h.write("\n")
    h.write(f"#define TITLE_W {TW}\n#define TITLE_H {TH}\n#define TITLE_NUMTILES {ntiles}\n")
    h.write(f"#define TITLE_BLEND_STEPS {BLEND_STEPS}\n#define TITLE_SNOW_STEPS {len(snow_steps)}\n")
    h.write(f"#define TITLE_LOGO_STEPS {len(logo_steps)}\n\n")
    h.write("// The brightness fade (scripts/title_fade.py): [brightness 0-15][level] -> the CRAM level, in shadow\n"
            "// mode at the brightnesses of TITLE_FADE_SHADOW (bit b).\n")
    h.write(f"#define TITLE_FADE_SHADOW 0x{fade_shadow:04X}\n")
    h.write("extern const u8 title_fade[16][8];\n\n")
    h.write("extern const u32 title_tiles[TITLE_NUMTILES * 8];\n")
    h.write("extern const u16 title_map[TITLE_W * TITLE_H];\n")
    h.write("extern const u16 title_snow_steps[TITLE_SNOW_STEPS][16];   // 隠れた雪/第1飛沫/第2飛沫/補間1..31\n")
    h.write("extern const u16 title_logo_steps[TITLE_LOGO_STEPS][16];   // 文字の補間0..31\n\n")
    h.write(f"#define FG_NUMTILES {fg_n}\n")
    h.write("extern const u32 fg_title_tiles[FG_NUMTILES * 8];   // BG_A 前景ロゴ（local0=ブランク）\n")
    h.write("extern const u16 fg_title_map[TITLE_W * TITLE_H];   // PAL2・優先・local index（要 +FG base）\n")
    h.write("#endif\n")

with (args.output_dir / "title_img.c").open("w") as c:
    c.write('#include "title_img.h"\n\n')
    c.write("// scripts/gentitle.py 生成（タイトル演出: 固定タイルとCRAM差し替え用のパレット段）\n")
    c.write("const u16 title_snow_steps[TITLE_SNOW_STEPS][16] = {\n" + rows_c(snow_steps, "0x%04X") + "};\n\n")
    c.write("const u16 title_logo_steps[TITLE_LOGO_STEPS][16] = {\n" + rows_c(logo_steps, "0x%04X") + "};\n\n")
    c.write("const u8 title_fade[16][8] = {\n" + rows_c(fade_levels, "%d") + "};\n\n")
    c.write("const u16 title_map[TITLE_W * TITLE_H] = {\n")
    for y in range(TH):
        c.write("    " + ", ".join(str(tmap[y * TW + x]) for x in range(TW)) + ",\n")
    c.write("};\n\n")
    c.write("const u32 title_tiles[TITLE_NUMTILES * 8] = {\n")
    for rows in tiles:
        c.write("    " + ", ".join("0x%08X" % v for v in rows) + ",\n")
    c.write("};\n\n")
    c.write("const u16 fg_title_map[TITLE_W * TITLE_H] = {\n")
    for y in range(TH):
        c.write("    " + ", ".join("0x%04X" % fg_map[y * TW + x] for x in range(TW)) + ",\n")
    c.write("};\n\n")
    c.write("const u32 fg_title_tiles[FG_NUMTILES * 8] = {\n")
    for rows in fg_tiles:
        c.write("    " + ", ".join("0x%08X" % v for v in rows) + ",\n")
    c.write("};\n")

print(f"title: {kind} background, {ntiles} tiles, {fg_n} lettering tiles")
for name, row in (("snow hidden", snow_steps[0]), ("snow spray 1", snow_steps[1]), ("snow spray 2", snow_steps[2]),
                  ("lettering final", logo_steps[-1])):
    print(f"{name:16}:", ["%04X" % v for v in row])
