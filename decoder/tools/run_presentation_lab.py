"""Run one or more real-ROM presentation commands in MesenCE headlessly."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import shutil
import subprocess
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MESEN = ROOT / "refs" / "mesence_v2.2.1" / "Mesen"
LUA = ROOT / "tools" / "mesen_presentation_lab.lua"


def parse_ids(text: str) -> list[int]:
    result: list[int] = []
    for part in text.split(","):
        if "-" in part:
            lo, hi = (int(value, 0) for value in part.split("-", 1))
            result.extend(range(lo, hi + 1))
        else:
            result.append(int(part, 0))
    if any(not 0 <= value <= 0x52 for value in result):
        raise argparse.ArgumentTypeError("presentation IDs must be in $00-$52")
    return sorted(set(result))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def changed_bytes(before: Path, after: Path) -> int:
    a = before.read_bytes()
    b = after.read_bytes()
    return sum(x != y for x, y in zip(a, b)) + abs(len(a) - len(b))


def deduplicate_frames(folder: Path) -> dict[str, object]:
    def relative_frame(path: Path) -> int:
        match = re.fullmatch(r"frame_([+-]\d+)", path.stem)
        if not match:
            raise ValueError(f"unexpected frame name: {path.name}")
        return int(match.group(1))

    frames = sorted(folder.glob("frame_*.png"), key=relative_frame)
    groups: list[dict[str, object]] = []
    last_hash = None
    for path in frames:
        digest = sha256(path)
        if digest == last_hash:
            groups[-1]["last"] = path.name
            groups[-1]["count"] = int(groups[-1]["count"]) + 1
        else:
            groups.append({"first": path.name, "last": path.name, "count": 1,
                           "sha256": digest})
            last_hash = digest
    return {"captured_frames": len(frames), "visual_runs": groups}


def run_one(args: argparse.Namespace, command_id: int) -> dict[str, object]:
    folder = args.output / f"command_{command_id:02X}"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "KAMAI_PRESENTATION_ID": str(command_id),
        "KAMAI_PRESENTATION_OUT": str(folder.resolve()),
        "KAMAI_PRESENTATION_POST_FRAMES": str(args.post_frames),
        "KAMAI_PRESENTATION_TRIGGER_MIN": str(args.trigger_min_frame),
        "KAMAI_PRESENTATION_INPUT_END": str(args.input_end),
    })
    command = [
        "xvfb-run", "-a", str(args.mesen), "--testRunner",
        f"--timeout={args.timeout}", str(LUA), str(args.rom),
    ]
    log = folder / "mesen.log"
    with log.open("w", encoding="utf-8") as stream:
        subprocess.run(command, cwd=ROOT, env=env, stdout=stream,
                       stderr=subprocess.STDOUT, check=True)
    result: dict[str, object] = {
        "id": f"${command_id:02X}",
        "post_frames": args.post_frames,
        "rom_sha256": sha256(args.rom),
        "memory_changed_bytes": {
            kind: changed_bytes(folder / f"before_{kind}.bin",
                                folder / f"after_{kind}.bin")
            for kind in ("wram", "vram", "cgram", "oam")
        },
    }
    result.update(deduplicate_frames(folder))
    (folder / "manifest.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("ids", type=parse_ids,
                        help="comma list/range, e.g. 0x11 or 0x00-0x52")
    parser.add_argument("--rom", type=Path, default=ROOT / "original.smc")
    parser.add_argument("--mesen", type=Path, default=DEFAULT_MESEN)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "out" / "presentation_lab" / "runs_v000")
    parser.add_argument("--trigger-min-frame", type=int, default=9000)
    parser.add_argument("--input-end", type=int, default=9500)
    parser.add_argument("--post-frames", type=int, default=180)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    if not args.mesen.exists() or not os.access(args.mesen, os.X_OK):
        raise SystemExit(f"MesenCE executable missing: {args.mesen}")
    if not shutil.which("xvfb-run"):
        raise SystemExit("xvfb-run is required")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.jobs < 1:
        raise SystemExit("--jobs must be at least 1")
    summary: list[dict[str, object]] = []
    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        futures = {executor.submit(run_one, args, command_id): command_id
                   for command_id in args.ids}
        for future in as_completed(futures):
            item = future.result()
            summary.append(item)
            print(item["id"], item["memory_changed_bytes"],
                  f"visual_runs={len(item['visual_runs'])}", flush=True)
    summary.sort(key=lambda item: int(str(item["id"])[1:], 16))
    (args.output / "manifest.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
