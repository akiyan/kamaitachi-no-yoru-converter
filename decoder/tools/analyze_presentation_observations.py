"""Aggregate headless MesenCE presentation runs into portable evidence."""
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUN = ROOT / "out" / "presentation_lab" / "runs_v021"
DEFAULT_OUT = (ROOT / "docs" / "scenario" / "disasm" /
               "presentation_observations_v000.json")


def mean_luma(image: Image.Image) -> float:
    gray = image.convert("L")
    return sum(value * count for value, count in enumerate(gray.histogram())) / (gray.width * gray.height)


def rle(rows: list[dict[str, str]], field: str) -> list[dict[str, object]]:
    runs: list[dict[str, object]] = []
    for row in rows:
        relative = int(row["relative"])
        value = row[field]
        if runs and runs[-1]["value"] == value:
            runs[-1]["end"] = relative
        else:
            runs.append({"start": relative, "end": relative, "value": value})
    return runs


def parse_execution(path: Path) -> dict[str, object]:
    values: dict[str, object] = {}
    text = path.read_text(encoding="utf-8")
    for key in ("trigger_frame", "original_command", "injected_command"):
        match = re.search(rf"^{key}=(.+)$", text, re.MULTILINE)
        if match:
            values[key] = match.group(1)
    match = re.search(r"handler=(\$[0-9A-F:]+).*exec_count=(\d+)", text)
    if match:
        values["handler"] = match.group(1)
        values["handler_exec_count"] = int(match.group(2))
    match = re.search(r"driver_file_offset=.*exec_count=(\d+)", text)
    if match:
        values["driver_exec_count"] = int(match.group(1))
    return values


def image_metrics(folder: Path, window_end: int) -> dict[str, object]:
    baseline = Image.open(folder / "frame_-0002.png").convert("RGB")
    baseline_luma = mean_luma(baseline)
    maximum_mean = -1.0
    maximum_frame = ""
    first_changed = None
    last_changed = None
    luma_min = baseline_luma
    luma_max = baseline_luma
    hashes: list[bytes] = []
    for path in sorted(folder.glob("frame_+*.png")):
        relative = int(path.stem.split("_", 1)[1])
        if relative > window_end:
            continue
        image = Image.open(path).convert("RGB")
        hashes.append(image.tobytes())
        diff = ImageChops.difference(baseline, image).convert("L")
        mean = mean_luma(diff)
        if mean > 0.01:
            first_changed = relative if first_changed is None else first_changed
            last_changed = relative
        if mean > maximum_mean:
            maximum_mean = mean
            maximum_frame = path.name
        luma = mean_luma(image)
        luma_min = min(luma_min, luma)
        luma_max = max(luma_max, luma)
    return {
        "baseline_mean_luma": round(baseline_luma, 3),
        "minimum_mean_luma": round(luma_min, 3),
        "maximum_mean_luma": round(luma_max, 3),
        "maximum_mean_pixel_difference": round(maximum_mean, 3),
        "maximum_difference_frame": maximum_frame,
        "first_changed_frame": first_changed,
        "last_changed_frame": last_changed,
        "distinct_frames": len(set(hashes)),
        "window_end": window_end,
    }


def make_gallery(entries: list[dict[str, object]], run_dir: Path, gallery_dir: Path) -> None:
    gallery_dir.mkdir(parents=True, exist_ok=True)
    thumb_size = (128, 112)
    cell_width, cell_height = 128 * 3 + 16, 150
    for page_index in range(0, len(entries), 12):
        page = entries[page_index:page_index + 12]
        canvas = Image.new("RGB", (cell_width * 3, cell_height * 4), "#dddddd")
        draw = ImageDraw.Draw(canvas)
        for position, entry in enumerate(page):
            x = (position % 3) * cell_width
            y = (position // 3) * cell_height
            command = str(entry["id"])[1:]
            folder = run_dir / f"command_{command}"
            window_end = int(entry["effect_window_end"])
            candidates = [folder / "frame_-0002.png"]
            candidates.extend(folder / f"frame_{value:+05d}.png"
                              for value in (window_end // 2, window_end))
            for image_index, path in enumerate(candidates[:3]):
                image = Image.open(path).convert("RGB").resize(thumb_size)
                canvas.paste(image, (x + image_index * 128, y + 18))
            metrics = entry["image_metrics"]
            draw.text((x + 2, y + 2),
                      f"{entry['id']} frames={metrics['distinct_frames']} "
                      f"diff={metrics['maximum_mean_pixel_difference']}", fill="black")
        canvas.save(gallery_dir / f"page_{page_index // 12:02d}.png")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, default=DEFAULT_RUN)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--gallery", type=Path,
                        default=DEFAULT_RUN / "observation_gallery_v000")
    args = parser.parse_args()
    entries: list[dict[str, object]] = []
    register_fields = ["inidisp", "bgmode", "mosaic", "tm", "ts", "cgwsel",
                       "cgadsub", "renderer_dirty", "renderer_state",
                       "animation_mode", "motion_variant"]
    for command_id in range(0x53):
        folder = args.run / f"command_{command_id:02X}"
        manifest = json.loads((folder / "manifest.json").read_text())
        with (folder / "trace.csv").open(newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        mailbox_runs = rle(rows, "mailbox")
        active_rows = [row for row in rows
                       if int(row["mailbox"], 16) & 0x8000
                       and int(row["mailbox"], 16) != 0x8000]
        effect_window_end = (int(active_rows[-1]["relative"])
                             if active_rows else 0)
        effect_rows = [row for row in rows
                       if int(row["relative"]) <= effect_window_end]
        changed_registers = {
            field: runs for field in register_fields
            if len(runs := rle(effect_rows, field)) > 1
        }
        entry: dict[str, object] = {
            "id": f"${command_id:02X}",
            **parse_execution(folder / "execution.txt"),
            "observation_frames": len(rows),
            "active_frame_count": len(active_rows),
            "effect_window_end": effect_window_end,
            "mailbox_runs": mailbox_runs,
            "changed_register_runs": changed_registers,
            "memory_changed_bytes": manifest["memory_changed_bytes"],
            "image_metrics": image_metrics(folder, effect_window_end),
            "evidence_dir": str(folder.relative_to(ROOT)),
        }
        entries.append(entry)
    result = {
        "schema": "kamaitachi-presentation-observation-v000",
        "method": {
            "emulator": "MesenCE 2.2.1 --testRunner",
            "rom_mutated": False,
            "manual_input": False,
            "trigger": "replace $7E:1C84 at natural $03:BB08 worker entry, before LDA",
            "baseline_original_command": "$45",
            "post_frames": 120,
        },
        "commands": entries,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    make_gallery(entries, args.run, args.gallery)
    print(f"wrote {args.output}")
    print(f"gallery {args.gallery}")


if __name__ == "__main__":
    main()
