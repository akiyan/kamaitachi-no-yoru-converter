"""Classify all SPC sequence records by real-driver playback lifetime.

The test ROM enters the game's normal CPU/APU sound path.  Mesen then watches
the SPC driver's sound-slot ownership.  A record naturally ends only when the
driver releases its slot after its last channel ends.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from make_audio_control_test_rom import patch_rom


ROOT = Path(__file__).resolve().parents[1]
LUA = ROOT / "tools" / "mesen_audio_lifetime.lua"
DEFAULT_MESEN = ROOT / "refs" / "mesence_v2.2.1" / "Mesen"
FLOW = ROOT / "docs" / "scenario" / "disasm" / "audio_sequence_flow_v000.json"
OUT = ROOT / "docs" / "scenario" / "disasm" / "audio_lifetime_observations_v000.json"
RECORD_COUNT = 195
SNES_FPS = 60.0988


def parse_ids(text: str) -> list[int]:
    result: set[int] = set()
    for part in text.split(","):
        if "-" in part:
            lo, hi = (int(value, 0) for value in part.split("-", 1))
            result.update(range(lo, hi + 1))
        else:
            result.add(int(part, 0))
    if not result or min(result) < 0 or max(result) >= RECORD_COUNT:
        raise argparse.ArgumentTypeError("IDs must be in 0..194")
    return sorted(result)


def static_flow_by_id() -> dict[int, dict]:
    data = json.loads(FLOW.read_text(encoding="utf-8"))
    result = {}
    for record in data["records"]:
        commands = [event for channel in record["channels"]
                    for event in channel["flow_commands"]]
        result[int(record["sequence_id"][1:], 16)] = {
            "tempo": record["tempo"],
            "channel_count": record["channel_count"],
            "has_backward_EA": any(
                event["command"] == "$EA" and event.get("backward")
                for event in commands
            ),
            "has_selector_E0": any(event["command"] == "$E0"
                                    for event in commands),
            "all_channels_have_end_path": all(
                "end" in channel["terminals"] for channel in record["channels"]
            ),
        }
    return result


def run_one(sequence_id: int, original: bytes, mesen: Path, work: Path,
            stop_frame: int, timeout: int, initial_control: int,
            post_control: int | None, delay_passes: int,
            delay_iterations: int) -> dict:
    suffix = (f"initial_{initial_control:02X}" if post_control is None else
              f"initial_{initial_control:02X}_post_{post_control:02X}")
    folder = work / f"record_{sequence_id:02X}_{suffix}"
    folder.mkdir(parents=True, exist_ok=True)
    rom_path = folder / "test.smc"
    csv_path = folder / "lifetime.csv"
    # With no post-control, the enormous nested delay keeps the later dummy
    # command unreachable while still servicing the real sound queue.
    actual_delay_passes = 0xFFFF if post_control is None else delay_passes
    actual_delay_iterations = 0xFFFF if post_control is None else delay_iterations
    rom_path.write_bytes(patch_rom(
        original, sequence_id, post_control or 0,
        actual_delay_passes, actual_delay_iterations,
        initial_control_id=initial_control,
        clear_tracked_sound=True,
    ))
    env = os.environ.copy()
    env.update({
        "KAMAI_AUDIO_LIFETIME_OUT": str(csv_path.resolve()),
        "KAMAI_AUDIO_LIFETIME_STOP": str(stop_frame),
        "KAMAI_AUDIO_LIFETIME_SEQUENCE": str(sequence_id),
    })
    command = [
        "xvfb-run", "-a", str(mesen), "--testRunner",
        f"--timeout={timeout}", str(LUA), str(rom_path),
    ]
    with (folder / "mesen.log").open("w", encoding="utf-8") as log:
        completed = subprocess.run(command, cwd=ROOT, env=env, stdout=log,
                                   stderr=subprocess.STDOUT)
    rom_path.unlink(missing_ok=True)
    if completed.returncode != 0 or not csv_path.exists():
        raise RuntimeError(
            f"record ${sequence_id:02X}: Mesen failed ({completed.returncode}); "
            f"see {folder / 'mesen.log'}"
        )
    with csv_path.open(newline="", encoding="utf-8") as stream:
        row = next(csv.DictReader(stream))
    first = int(row["first_active_frame"]) if row["first_active_frame"] else None
    ended = int(row["natural_end_frame"]) if row["natural_end_frame"] else None
    lifetime_frames = ended - first if first is not None and ended is not None else None
    if first is None:
        classification = "did_not_start"
    elif ended is not None:
        classification = "natural_end"
    else:
        classification = "sustained_at_observation_limit"
    return {
        "sequence_record_id": f"${sequence_id:02X}",
        "initial_control_program_id": f"${initial_control:02X}",
        "post_start_control_program_id": (
            None if post_control is None else f"${post_control:02X}"
        ),
        "classification": classification,
        "naturally_ended": ended is not None,
        "still_active_at_limit": row["still_active"] == "1",
        "first_active_frame": first,
        "natural_end_frame": ended,
        "lifetime_frames": lifetime_frames,
        "lifetime_seconds": (None if lifetime_frames is None
                             else round(lifetime_frames / SNES_FPS, 3)),
        "note_trigger_count": int(row["note_count"]),
        "runtime_EA_jump_count": int(row["ea_jump_count"]),
        "runtime_E0_handler_count": int(row["e0_branch_count"]),
        "observation_frames": stop_frame,
        "observation_seconds": round(stop_frame / SNES_FPS, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids", type=parse_ids,
                        default=list(range(RECORD_COUNT)))
    parser.add_argument("--initial-control", type=lambda value: int(value, 0),
                        default=0)
    parser.add_argument("--post-control", type=lambda value: int(value, 0))
    parser.add_argument("--delay-passes", type=int, default=1)
    parser.add_argument("--delay-iterations", type=int, default=2)
    parser.add_argument("--rom", type=Path, default=ROOT / "original.smc")
    parser.add_argument("--mesen", type=Path, default=DEFAULT_MESEN)
    parser.add_argument("--work", type=Path,
                        default=ROOT / "out" / "audio_runtime" / "lifetime_v000")
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--stop-frame", type=int, default=1800,
                        help="emulated frames; 1800 is about 30 seconds")
    parser.add_argument("--quick-seconds", type=float, default=10.0)
    parser.add_argument("--timeout", type=int, default=45,
                        help="wall-clock timeout passed to Mesen")
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if not shutil.which("xvfb-run"):
        raise SystemExit("xvfb-run is required")
    if not 0 <= args.initial_control <= 0x7F:
        raise SystemExit("--initial-control must be 0..127")
    if args.post_control is not None and not 0 <= args.post_control <= 0xFF:
        raise SystemExit("--post-control must be 0..255")
    args.work.mkdir(parents=True, exist_ok=True)
    original = args.rom.read_bytes()
    static = static_flow_by_id()
    observations = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {
            pool.submit(run_one, sequence_id, original, args.mesen, args.work,
                        args.stop_frame, args.timeout, args.initial_control,
                        args.post_control, args.delay_passes,
                        args.delay_iterations): sequence_id
            for sequence_id in args.ids
        }
        for future in as_completed(futures):
            result = future.result()
            sequence_id = int(result["sequence_record_id"][1:], 16)
            result["quick_natural_end"] = (
                result["lifetime_seconds"] is not None and
                result["lifetime_seconds"] <= args.quick_seconds
            )
            result["static_sequence_flow"] = static[sequence_id]
            observations.append(result)
            print(f"{result['sequence_record_id']}: {result['classification']} "
                  f"{result['lifetime_seconds']}", flush=True)
    observations.sort(key=lambda row: int(row["sequence_record_id"][1:], 16))
    counts = {}
    for row in observations:
        counts[row["classification"]] = counts.get(row["classification"], 0) + 1
    result = {
        "method": {
            "runtime": "MesenCE running the unmodified SPC driver and sequence data",
            "natural_end_signal": "$03BF[sound slot] becomes zero after the last $02A3 channel owner is released",
            "observation_limit_frames": args.stop_frame,
            "observation_limit_seconds": round(args.stop_frame / SNES_FPS, 3),
            "quick_threshold_seconds": args.quick_seconds,
            "initial_control_program_id": f"${args.initial_control:02X}",
            "post_start_control_program_id": (
                None if args.post_control is None else f"${args.post_control:02X}"
            ),
            "caveat": "sustained_at_observation_limit means proven active through the limit, not a mathematical proof of infinite duration",
        },
        "counts": counts,
        "records": observations,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(args.output)
    print(json.dumps(counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
