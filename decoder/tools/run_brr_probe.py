#!/usr/bin/env python3
"""Run every sequence record and capture its actual DSP BRR dependencies."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import shutil
import subprocess

from make_audio_control_test_rom import patch_rom


ROOT = Path(__file__).resolve().parents[1]
LUA = ROOT / "tools" / "mesen_brr_probe.lua"
DEFAULT_MESEN = ROOT / "refs" / "mesence_v2.2.1" / "Mesen"


def run_one(sequence_id: int, original: bytes, mesen: Path, root: Path,
            stop_frame: int, timeout: int) -> dict:
    folder = root / f"record_{sequence_id:02X}"
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / "completed_v000.json"
    if marker.is_file():
        return json.loads(marker.read_text(encoding="utf-8"))
    # A terminated run can leave a header-only CSV or truncated BRR files.
    # Remove only this generated record's incomplete artifacts before retrying.
    for old_brr in folder.glob("*.brr"):
        old_brr.unlink()
    (folder / "samples.csv").unlink(missing_ok=True)
    rom_path = folder / "test.smc"
    rom_path.write_bytes(patch_rom(
        original, sequence_id, 0, 0xFFFF, 0xFFFF,
        initial_control_id=0, clear_tracked_sound=True))
    env = os.environ.copy()
    env.update({
        "KAMAI_BRR_OUT": str(folder.resolve()),
        "KAMAI_BRR_STOP": str(stop_frame),
        "KAMAI_BRR_SEQUENCE": str(sequence_id),
    })
    command = [
        "xvfb-run", "-a", str(mesen), "--testRunner", f"--timeout={timeout}",
        str(LUA), str(rom_path),
    ]
    with (folder / "mesen.log").open("w", encoding="utf-8") as log:
        completed = subprocess.run(command, cwd=ROOT, env=env, stdout=log,
                                   stderr=subprocess.STDOUT)
    rom_path.unlink(missing_ok=True)
    csv_path = folder / "samples.csv"
    if completed.returncode != 0 or not csv_path.is_file():
        raise RuntimeError(f"record ${sequence_id:02X} failed; see {folder/'mesen.log'}")
    sample_count = max(0, len(csv_path.read_text(encoding="utf-8").splitlines()) - 1)
    row = {"sequence_record_id": sequence_id, "sample_event_count": sample_count,
           "folder": str(folder)}
    marker.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", type=Path, default=ROOT / "original.smc")
    ap.add_argument("--mesen", type=Path, default=DEFAULT_MESEN)
    ap.add_argument("--out", type=Path,
                    default=ROOT / "out/audio/brr_runtime_v000")
    ap.add_argument("--stop-frame", type=int, default=1800)
    ap.add_argument("--timeout", type=int, default=45)
    ap.add_argument("--jobs", type=int, default=3)
    args = ap.parse_args()
    if not shutil.which("xvfb-run") or not args.mesen.is_file():
        raise SystemExit("xvfb-run and MesenCE are required")
    original = args.rom.read_bytes()
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(run_one, sequence_id, original, args.mesen,
                               args.out, args.stop_frame, args.timeout): sequence_id
                   for sequence_id in range(195)}
        for future in as_completed(pending):
            row = future.result()
            rows.append(row)
            print(f"${row['sequence_record_id']:02X}: "
                  f"{row['sample_event_count']} sample mapping(s)", flush=True)
    rows.sort(key=lambda row: row["sequence_record_id"])
    manifest = {
        "format": "kamaitachi-sfc-brr-runtime-capture",
        "version": 0,
        "method": "capture ARAM sample directory when original driver writes DSP SRCN",
        "stop_frame": args.stop_frame,
        "record_count": len(rows),
        "sample_mapping_event_count": sum(row["sample_event_count"] for row in rows),
        "records": rows,
    }
    output = args.out / "capture_manifest_v000.json"
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
