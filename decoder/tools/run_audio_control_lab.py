"""Compare control-program selectors using the real ROM driver in MesenCE."""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
from pathlib import Path

from make_audio_control_test_rom import patch_rom


ROOT = Path(__file__).resolve().parents[1]
LUA = ROOT / "tools" / "mesen_audio_probe.lua"
DEFAULT_MESEN = ROOT / "refs" / "mesence_v2.2.1" / "Mesen"


def parse_ids(text: str) -> list[int]:
    return sorted({int(part, 0) for part in text.split(",")})


def summarize(events_path: Path, sequence_id: int, control_id: int,
              prefix_control_id: int | None) -> dict:
    with events_path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    selector_writes = [
        {"frame": int(row["frame"]), "address": f"${row['arg0']}",
         "value": f"${row['arg1']}"}
        for row in rows
        if row["event"] == "selector_write" and row["pc"] == "240A"
    ]
    branches = [
        {"frame": int(row["frame"]), "x": f"${row['x']}",
         "a": f"${row['a']}", "y": f"${row['y']}",
         "state": row["detail"]}
        for row in rows if row["event"] == "sequence_E0_selector_branch"
    ]
    branch_results = [
        {"frame": int(row["frame"]), "x": f"${row['x']}",
         "state": row["detail"]}
        for row in rows if row["event"] == "sequence_E0_result"
    ]
    dsp_key_on = [row for row in rows
                  if row["domain"] == "DSP" and row["arg0"] == "4C"
                  and row["arg1"] != "00"]
    notes = [row for row in rows if row["event"] == "note_trigger"]
    return {
        "sequence_record_id": f"${sequence_id:02X}",
        "control_program_id": f"${control_id:02X}",
        "prefix_control_program_id": (
            None if prefix_control_id is None else f"${prefix_control_id:02X}"
        ),
        "selector_writes_from_real_control_opcode_05": selector_writes,
        "E0_handler_entries": branches,
        "E0_handler_results": branch_results,
        "note_trigger_count": len(notes),
        "dsp_nonzero_key_on_write_count": len(dsp_key_on),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("sequence_id", type=lambda value: int(value, 0))
    parser.add_argument("controls", type=parse_ids,
                        help="comma list, e.g. 0x01,0x02,0x03,0x08")
    parser.add_argument("--rom", type=Path, default=ROOT / "original.smc")
    parser.add_argument("--mesen", type=Path, default=DEFAULT_MESEN)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "out" / "audio_runtime" / "control_lab_v005")
    parser.add_argument("--delay-passes", type=int, default=1)
    parser.add_argument("--delay-iterations", type=int, default=2)
    parser.add_argument("--prefix-control", type=lambda value: int(value, 0))
    parser.add_argument("--between-iterations", type=int, default=13)
    parser.add_argument("--stop-frame", type=int, default=500)
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args()
    if not shutil.which("xvfb-run"):
        raise SystemExit("xvfb-run is required")
    args.output.mkdir(parents=True, exist_ok=True)
    original = args.rom.read_bytes()
    results = []
    for control_id in args.controls:
        folder = args.output / f"sequence_{args.sequence_id:02X}_control_{control_id:02X}"
        folder.mkdir(parents=True, exist_ok=True)
        test_rom = folder / "test.smc"
        test_rom.write_bytes(patch_rom(
            original, args.sequence_id, control_id, args.delay_passes,
            args.delay_iterations, args.prefix_control, args.between_iterations
        ))
        env = os.environ.copy()
        env.update({
            "KAMAI_AUDIO_PROBE_OUT": str(folder.resolve()),
            "KAMAI_AUDIO_PROBE_STOP": str(args.stop_frame),
            "KAMAI_AUDIO_PROBE_INPUT_START": str(args.stop_frame + 1),
            "KAMAI_AUDIO_PROBE_INPUT_END": str(args.stop_frame + 1),
        })
        command = [
            "xvfb-run", "-a", str(args.mesen), "--testRunner",
            f"--timeout={args.timeout}", str(LUA), str(test_rom),
        ]
        with (folder / "mesen.log").open("w", encoding="utf-8") as log:
            subprocess.run(command, cwd=ROOT, env=env, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        result = summarize(folder / "events.csv", args.sequence_id, control_id,
                           args.prefix_control)
        results.append(result)
        test_rom.unlink(missing_ok=True)
        print(f"control ${control_id:02X}: selector writes="
              f"{len(result['selector_writes_from_real_control_opcode_05'])} "
              f"E0={len(result['E0_handler_entries'])} "
              f"notes={result['note_trigger_count']}")
    (args.output / "manifest.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
