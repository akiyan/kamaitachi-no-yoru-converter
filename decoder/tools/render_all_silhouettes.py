"""Render every decompressed Kamaitachi silhouette frame to purple-alpha PNGs."""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path

from render_silhouettes import KEY, render_oam, small_sprites_from_info, write_ppm


PURPLE = (111, 99, 154)
ALPHA = 0.72
WIDTH = 256
HEIGHT = 224


def parse_pointer_table(path: Path) -> dict[int, dict[str, str]]:
    rows: dict[int, dict[str, str]] = {}
    line_re = re.compile(
        r"^\s*([0-9A-F]+)\s+\|\s+([0-9A-F-]+)\s+\|\s+([0-9A-F$-]+)\s+\|"
        r"\s+([0-9A-F$-]+)\s+\|\s+([0-9A-F$-]+)\s+\|\s+([0-9A-F$-]+)\s+\|"
        r"\s+([0-9A-F-]+)"
    )
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = line_re.match(line)
        if not match:
            continue
        frame_s, input_s, construct, oam, gfx, grid, size = match.groups()
        rows[int(frame_s, 16)] = {
            "table_input": input_s,
            "construct": clean_meta(construct),
            "oam": clean_meta(oam),
            "gfx": clean_meta(gfx),
            "grid": clean_meta(grid),
            "size": size,
        }
    return rows


def clean_meta(value: str) -> str:
    return value.replace("$", "").replace("-", "na")


def recolor(image: list[list[tuple[int, int, int]]]) -> list[list[tuple[int, int, int]]]:
    return [[KEY if pixel == KEY else PURPLE for pixel in row] for row in image]


def transparent_png(ppm: Path, png: Path, alpha: float) -> None:
    subprocess.run(
        [
            "convert",
            str(ppm),
            "-alpha",
            "set",
            "-transparent",
            "#ff00ff",
            "-channel",
            "A",
            "-evaluate",
            "multiply",
            f"{alpha:.4f}",
            "+channel",
            f"png32:{png}",
        ],
        check=True,
    )


def frame_id_from_oam(path: Path) -> int:
    match = re.search(r"silh frame 0x([0-9A-Fa-f]+)", path.name)
    if not match:
        raise ValueError(f"cannot parse frame id from {path}")
    return int(match.group(1), 16)


def input_id_from_folder(path: Path) -> int:
    match = re.match(r"0x([0-9A-Fa-f]+) silh code input", path.name)
    if not match:
        raise ValueError(f"cannot parse input id from {path}")
    return int(match.group(1), 16)


def bbox(image: list[list[tuple[int, int, int]]]) -> tuple[int, int, int, int] | None:
    points = [
        (x, y)
        for y, row in enumerate(image)
        for x, pixel in enumerate(row)
        if pixel != KEY
    ]
    if not points:
        return None
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    min_x = min(xs)
    min_y = min(ys)
    return min_x, min_y, max(xs) + 1 - min_x, max(ys) + 1 - min_y


def output_name(index: int, input_id: int, frame_id: int, meta: dict[str, str], image_bbox: tuple[int, int, int, int] | None) -> str:
    if image_bbox is None:
        bbox_s = "empty"
    else:
        x, y, w, h = image_bbox
        bbox_s = f"bbox-{w}x{h}+{x}+{y}"
    table_input = meta.get("table_input", "na")
    return (
        f"{index:04d}_input-0x{input_id:03X}_frame-0x{frame_id:03X}"
        f"_tableinput-{table_input}_oam-{meta.get('oam', 'na')}"
        f"_gfx-{meta.get('gfx', 'na')}_grid-{meta.get('grid', 'na')}_{bbox_s}_purple_alpha.png"
    )


def render_all(root: Path, pointer_table: Path, out_dir: Path, clean: bool) -> int:
    if clean and out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    table = parse_pointer_table(pointer_table)

    rendered = 0
    folders = sorted(root.glob("0x* silh code input"), key=input_id_from_folder)
    for folder in folders:
        input_id = input_id_from_folder(folder)
        gfx_matches = sorted(folder.glob("silh code input 0x* gfx data.2bpp"))
        if not gfx_matches:
            continue
        gfx = gfx_matches[0].read_bytes()
        small = small_sprites_from_info(folder)
        frame_paths = sorted(folder.glob("silh frame 0x* raw OAM data.bin"), key=frame_id_from_oam)
        for oam_path in frame_paths:
            frame_id = frame_id_from_oam(oam_path)
            xy_path = folder / f"silh frame 0x{frame_id:03X} X Y data.bin"
            if not xy_path.exists():
                raise FileNotFoundError(xy_path)
            image = recolor(
                render_oam(
                    gfx,
                    xy_path.read_bytes(),
                    oam_path.read_bytes(),
                    small,
                    width=WIDTH,
                    height=HEIGHT,
                )
            )
            rendered += 1
            name = output_name(rendered, input_id, frame_id, table.get(frame_id, {}), bbox(image))
            ppm = out_dir / f".{name}.ppm"
            png = out_dir / name
            write_ppm(ppm, image)
            transparent_png(ppm, png, ALPHA)
            ppm.unlink()
            if rendered % 100 == 0:
                print(f"rendered {rendered}")
    return rendered


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("refs/kamaitachi-sfc-english/silhouettes/output"),
    )
    parser.add_argument(
        "--pointer-table",
        type=Path,
        default=Path("refs/kamaitachi-sfc-english/silhouettes/silhouette pointer table.txt"),
    )
    parser.add_argument("--out-dir", type=Path, default=Path("out/silhouette"))
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args()

    count = render_all(args.root, args.pointer_table, args.out_dir, args.clean)
    print(f"wrote {count} PNGs to {args.out_dir}")


if __name__ == "__main__":
    main()
