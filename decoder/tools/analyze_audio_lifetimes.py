"""Merge runtime lifetime probes into record and logical-sound manifests."""
from __future__ import annotations

import argparse
import glob
import json
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "docs/scenario/disasm/audio_lifetime_observations_v000.json"
ABI = ROOT / "docs/scenario/disasm/audio_command_abi_v000.json"
OUT = ROOT / "docs/scenario/disasm/audio_lifetime_manifest_v000.json"
DOC = ROOT / "docs/scenario_audio_lifetime_v000.md"


def hx(value: str) -> int:
    return int(value.removeprefix("$"), 16)


def description(row: dict) -> str:
    if row["classification"] == "natural_end":
        seconds = row["lifetime_seconds"]
        prefix = "短時間で自然停止" if seconds <= 10 else "自然停止"
        return f"{prefix}（約{seconds:.3f}秒）"
    if row["classification"] == "sustained_at_observation_limit":
        return "持続再生（30秒以上、停止・フェード・selector命令で終了し得る）"
    return "再生開始未検出"


def load_observation_files() -> list[dict]:
    paths = [RAW]
    for pattern in (
        "out/audio_runtime/lifetime_profiles_v000/control_*.json",
        "out/audio_runtime/lifetime_post_controls_v000/control_*.json",
        "out/audio_runtime/lifetime_explicit_play_v000/control_*.json",
    ):
        paths.extend(Path(path) for path in sorted(glob.glob(str(ROOT / pattern))))
    result = []
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        for row in data["records"]:
            item = dict(row)
            item["description_ja"] = description(item)
            item["source_file"] = str(path.relative_to(ROOT))
            result.append(item)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--document", type=Path, default=DOC)
    args = parser.parse_args()
    observations = load_observation_files()
    by_profile = {}
    variants = defaultdict(list)
    for row in observations:
        key = (hx(row["sequence_record_id"]),
               hx(row["initial_control_program_id"]),
               None if row.get("post_start_control_program_id") is None
               else hx(row["post_start_control_program_id"]))
        by_profile[key] = row
        variants[key[0]].append(row)

    raw_records = []
    for sequence_id in range(195):
        row = dict(by_profile[(sequence_id, 0, None)])
        row["tested_control_variants"] = [
            {
                key: variant[key] for key in (
                    "initial_control_program_id",
                    "classification", "lifetime_seconds", "description_ja",
                )
            } | {"post_start_control_program_id":
                 variant.get("post_start_control_program_id")}
            for variant in sorted(
                variants[sequence_id],
                key=lambda x: (hx(x["initial_control_program_id"]),
                               x.get("post_start_control_program_id") or "")
            )
        ]
        raw_records.append(row)

    abi = json.loads(ABI.read_text(encoding="utf-8"))
    logical = []
    for mapping in abi["logical_sound_mappings"]:
        sequence_id = hx(mapping["sound_record_id"])
        control = hx(mapping["control_program_id"])
        observation = by_profile[(sequence_id, control, None)]
        logical.append({
            **mapping,
            "classification": observation["classification"],
            "lifetime_seconds": observation["lifetime_seconds"],
            "quick_natural_end": observation["quick_natural_end"],
            "description_ja": observation["description_ja"],
        })

    raw_counts = Counter(row["classification"] for row in raw_records)
    logical_counts = Counter(row["classification"] for row in logical)
    result = {
        "method": {
            "natural_end": "real SPC driver releases $03BF sound slot after its final $02A3 channel owner ends",
            "observation_limit": "1800 NTSC frames = 29.951 seconds",
            "quick_threshold": "10.0 seconds",
            "meaning_of_sustained": "active for the full observation window; may later be stopped or redirected by scenario control",
        },
        "counts": {
            "raw_sequence_records": dict(raw_counts),
            "ordinary_logical_sound_profiles": dict(logical_counts),
        },
        "sequence_records": raw_records,
        "logical_sound_profiles": logical,
        "all_tested_runtime_profiles": observations,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")

    logical_by_record = defaultdict(list)
    for row in logical:
        logical_by_record[hx(row["sound_record_id"])].append(row["logical_id"])
    lines = [
        "# シナリオ音源の再生寿命（実SPCドライバ検証 v000）", "",
        "MesenCE上で実ROMのCPU→APU再生経路とSPC700ドライバを動かし、波形の無音ではなく、"
        "最後のチャンネル終了後にサウンドスロット`$03BF+slot`が解放される時刻を測定した。", "",
        f"- 生シーケンス195件: 自然終了 {raw_counts['natural_end']}件、30秒以上持続 {raw_counts['sustained_at_observation_limit']}件",
        f"- 通常再生の論理音源248件: 自然終了 {logical_counts['natural_end']}件、30秒以上持続 {logical_counts['sustained_at_observation_limit']}件",
        "- `30秒以上持続`は無限ループの数学的断定ではない。実用上は、停止・フェードアウト・selector切替の対象になる持続音として扱う。", "",
        "## 生シーケンス一覧", "",
        "|record|標準再生寿命|論理音源ID|", "|---:|---|---|",
    ]
    for row in raw_records:
        sequence_id = hx(row["sequence_record_id"])
        ids = ", ".join(logical_by_record[sequence_id])
        lines.append(f"|`{row['sequence_record_id']}`|{row['description_ja']}|{ids}|")
    lines.extend(["", "## selectorで寿命が変わった例", "",
                  "|record|再生条件|結果|", "|---:|---|---|"])
    raw_by_id = {hx(row["sequence_record_id"]): row for row in raw_records}
    changed = []
    for row in observations:
        sequence_id = hx(row["sequence_record_id"])
        raw = raw_by_id[sequence_id]
        class_changed = row["classification"] != raw["classification"]
        time_changed = (
            row["lifetime_seconds"] is not None and
            raw["lifetime_seconds"] is not None and
            abs(row["lifetime_seconds"] - raw["lifetime_seconds"]) >= 0.05
        )
        if class_changed or time_changed:
            changed.append(row)
    for row in changed:
        condition = (f"initial `{row['initial_control_program_id']}`" if
                     row.get("post_start_control_program_id") is None else
                     f"再生後 `{row['post_start_control_program_id']}`")
        lines.append(f"|`{row['sequence_record_id']}`|{condition}|{row['description_ja']}|")
    lines.extend(["", "## 判定上の重要点", "",
                  "サンプル(BRR)自身のループフラグと、シーケンスの持続時間は別物である。短いSEでも音色サンプル内部はループし得るが、ノート/チャンネル終了で止まる。逆にシーケンスが範囲ジャンプを繰り返せば、停止命令までサウンドスロットが残る。",
                  ""])
    args.document.write_text("\n".join(lines), encoding="utf-8")
    print(args.output)
    print(args.document)
    print(json.dumps(result["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
