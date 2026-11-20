"""Rank Kamaitachi silhouette frames against a screenshot mask.

This is intended for cases where a game screenshot in sources/ is the ground
truth and the matching silhouette control input/frame needs to be found from
the decompressed ROM data under refs/kamaitachi-sfc-english/silhouettes/output.
"""
from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

from render_silhouettes import KEY, render_oam, small_sprites_from_info


WIDTH = 256
HEIGHT = 224


def load_source_mask(path: Path) -> set[tuple[int, int]]:
    ppm = subprocess.run(
        ["convert", str(path), "-resize", f"{WIDTH}x{HEIGHT}!", "ppm:-"],
        check=True,
        stdout=subprocess.PIPE,
    ).stdout
    tokens: list[bytes] = []
    pos = 0
    while len(tokens) < 4:
        while ppm[pos:pos + 1].isspace():
            pos += 1
        if ppm[pos:pos + 1] == b"#":
            pos = ppm.index(b"\n", pos) + 1
            continue
        end = pos
        while end < len(ppm) and not ppm[end:end + 1].isspace():
            end += 1
        tokens.append(ppm[pos:end])
        pos = end
    while ppm[pos:pos + 1].isspace():
        pos += 1
    if tokens[:4] != [b"P6", str(WIDTH).encode("ascii"), str(HEIGHT).encode("ascii"), b"255"]:
        raise ValueError(f"unexpected PPM header from {path!s}: {tokens[:4]}")
    pixels = ppm[pos:]

    mask = set()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            i = (y * WIDTH + x) * 3
            r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
            if b > r * 1.12 and b > g * 1.07 and r < 105 and g < 100:
                if 70 <= x <= 190 and 70 <= y <= 175:
                    mask.add((x, y))
    return mask


def image_mask(image: list[list[tuple[int, int, int]]]) -> set[tuple[int, int]]:
    return {
        (x, y)
        for y, row in enumerate(image)
        for x, pixel in enumerate(row)
        if pixel != KEY
    }


def bbox(mask: set[tuple[int, int]]) -> tuple[int, int, int, int]:
    xs = [x for x, _ in mask]
    ys = [y for _, y in mask]
    min_x = min(xs)
    min_y = min(ys)
    return min_x, min_y, max(xs) + 1 - min_x, max(ys) + 1 - min_y


def score_mask(candidate: set[tuple[int, int]], target: set[tuple[int, int]]) -> tuple[float, int, int]:
    hit = len(candidate & target)
    union = len(candidate | target)
    iou = hit / union if union else 0.0
    return iou, hit, union


def rank(root: Path, target: set[tuple[int, int]]) -> list[tuple[float, str]]:
    target_x, target_y, target_w, target_h = bbox(target)
    rows = []

    for folder in root.glob("0x* silh code input"):
        gfx_matches = sorted(folder.glob("silh code input 0x* gfx data.2bpp"))
        if not gfx_matches:
            continue
        gfx = gfx_matches[0].read_bytes()
        small = small_sprites_from_info(folder)

        for oam in folder.glob("silh frame 0x* raw OAM data.bin"):
            match = re.search(r"0x([0-9A-Fa-f]{3})", oam.name)
            if not match:
                continue
            frame = match.group(1).upper()
            xy = folder / f"silh frame 0x{frame} X Y data.bin"
            if not xy.exists():
                continue

            image = render_oam(gfx, xy.read_bytes(), oam.read_bytes(), small)
            mask = image_mask(image)
            if not mask:
                continue
            x, y, w, h = bbox(mask)
            if not (40 <= w <= 140 and 40 <= h <= 120 and 500 <= len(mask) <= 6000):
                continue

            iou, hit, union = score_mask(mask, target)
            bbox_score = (
                abs(w - target_w)
                + abs(h - target_h)
                + 0.5 * abs(x - target_x)
                + 0.5 * abs(y - target_y)
                + abs(len(mask) - len(target)) / 80
            )
            score = bbox_score - (iou * 100)
            line = (
                f"folder={folder.name.split()[0]} frame=0x{frame} "
                f"bbox={w}x{h}+{x}+{y} pix={len(mask)} "
                f"iou={iou:.4f} hit={hit} union={union}"
            )
            rows.append((score, line))

    return sorted(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("refs/kamaitachi-sfc-english/silhouettes/output"),
    )
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()

    target = load_source_mask(args.source)
    tx, ty, tw, th = bbox(target)
    print(f"target bbox={tw}x{th}+{tx}+{ty} pix={len(target)}")
    for score, line in rank(args.root, target)[: args.limit]:
        print(f"score={score:7.2f} {line}")


if __name__ == "__main__":
    main()
