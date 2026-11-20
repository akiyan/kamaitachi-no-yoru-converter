"""Condense MesenCE audio-lab traces into a checked-in evidence JSON."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NATURAL = ROOT / "out" / "audio_runtime" / "probe_v000" / "events.csv"
CONTROL = ROOT / "out" / "audio_runtime" / "control_lab_v005" / "manifest.json"
OUT = ROOT / "docs" / "scenario" / "disasm" / "audio_runtime_observations_v000.json"


def natural_summary(path: Path) -> dict:
    counts: Counter[str] = Counter()
    scenario = []
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            counts[f"{row['domain']}:{row['event']}"] += 1
            if row["domain"] == "SCPU" and row["event"].startswith("scenario_"):
                scenario.append({
                    "frame": int(row["frame"]), "event": row["event"],
                    "handler": f"$00:{row['pc']}",
                    "wram_15d6": f"${row['arg0']}",
                    "wram_15d8": f"${row['arg1']}",
                    "wram_15da": f"${row['arg2']}",
                })
    return {
        "trace": str(path.relative_to(ROOT)),
        "scenario_handler_entries": scenario,
        "selected_event_counts": {
            key: counts[key] for key in sorted(counts)
            if key.startswith("SCPU:scenario_") or key in {
                "SPC:apu_02_stop", "SPC:apu_03_fade_in",
                "SPC:apu_04_fade_out_stop", "SPC:apu_05_control_program",
                "SPC:apu_0C_play", "SPC:sequence_E0_selector_branch",
                "SPC:sequence_EA_jump", "SPC:note_trigger",
            }
        },
    }


def control_summary(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    tests = []
    for item in raw:
        target = int(item["control_program_id"][1:], 16)
        prefix = item.get("prefix_control_program_id")
        selectors = {0x80 | target}
        if prefix is not None:
            selectors.add(0x80 | int(prefix[1:], 16))
        matches = []
        for result in item["E0_handler_results"]:
            state = result["state"]
            selector = int(state.split("selector=")[1].split(";")[0], 16)
            if selector in selectors:
                matches.append(result)
        tests.append({
            "sequence_record_id": item["sequence_record_id"],
            "prefix_control_program_id": prefix,
            "target_control_program_id": item["control_program_id"],
            "selector_writes": item["selector_writes_from_real_control_opcode_05"],
            "matching_E0_results": matches,
            "note_trigger_count_900_frames": item["note_trigger_count"],
            "dsp_nonzero_key_on_write_count_900_frames": (
                item["dsp_nonzero_key_on_write_count"]
            ),
        })
    return {"trace": str(path.relative_to(ROOT)), "tests": tests}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--natural", type=Path, default=NATURAL)
    parser.add_argument("--control", type=Path, default=CONTROL)
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    result = {
        "method": (
            "MesenCE 2.2.1 --testRunner; unmodified ROM for natural trace; "
            "temporary post-sound-init harness for controlled sequence tests"
        ),
        "natural_opening": natural_summary(args.natural),
        "controlled_partial_ranges": control_summary(args.control),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(args.output)


if __name__ == "__main__":
    main()
