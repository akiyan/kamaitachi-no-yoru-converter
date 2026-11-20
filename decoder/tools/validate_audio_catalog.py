#!/usr/bin/env python3
"""Validate the canonical audio catalog and all core extraction artifacts."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import wave


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", type=Path, default=Path(
        "docs/scenario/disasm/audio_catalog_v000.json"))
    ap.add_argument("--report", type=Path, default=Path(
        "docs/scenario/disasm/audio_validation_v000.json"))
    args = ap.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    records = catalog["records"]
    errors: list[str] = []
    warnings: list[str] = []

    if [row["sequence_record_id"] for row in records] != list(range(195)):
        errors.append("sequence record IDs are not the exact range $00-$C2")
    logical_ids = []
    for row in records:
        record_id = row["sequence_record_id"]
        raw_path = Path(row["raw_sequence_path"])
        if not raw_path.is_file():
            errors.append(f"${record_id:02X}: missing raw sequence")
        elif raw_path.stat().st_size != row["sequence_bytes"]:
            errors.append(f"${record_id:02X}: raw sequence byte count mismatch")
        wav_path = Path("out/audio", row["recorded_wav"]["path"])
        if not wav_path.is_file():
            errors.append(f"${record_id:02X}: missing recorded WAV")
        else:
            with wave.open(str(wav_path), "rb") as source:
                if source.getnchannels() != row["recorded_wav"]["channels"]:
                    errors.append(f"${record_id:02X}: WAV channel mismatch")
                if source.getframerate() != row["recorded_wav"]["sample_rate"]:
                    errors.append(f"${record_id:02X}: WAV sample-rate mismatch")
        render = row["musical_render"]
        if render["available"]:
            if not Path(render["vgm"]).is_file() or not Path(render["mp3"]).is_file():
                errors.append(f"${record_id:02X}: musical render marked available but missing")
        logical_ids.extend(int(alias["logical_id"][1:], 16)
                           for alias in row["logical_sound_aliases"])

    if logical_ids != list(range(248)):
        errors.append("logical sound aliases are not the exact range $00-$F7")
    if any(not 0 <= int(program["control_id"][1:], 16) < 0x80
           for program in catalog["control_programs"]):
        errors.append("control program ID outside 7-bit range")
    rendered_sustained = sum(
        row["musical_render"]["available"] and row["playback_class"] == "sustained"
        for row in records)
    sustained_wavs_checked = 0
    for row in records:
        sustained = row["sustained_original_wav"]
        if row["playback_class"] == "sustained" and sustained is None:
            errors.append(f"{row['sequence_record_id_hex']}: missing sustained original WAV")
            continue
        if sustained is None:
            continue
        path = Path(sustained["wav"])
        if not path.is_file():
            errors.append(f"{row['sequence_record_id_hex']}: missing sustained WAV file")
            continue
        sustained_wavs_checked += 1
        with wave.open(str(path), "rb") as source:
            seconds = source.getnframes() / source.getframerate()
            if seconds < catalog["source"]["runtime_observation_limit_seconds"]:
                errors.append(f"{row['sequence_record_id_hex']}: sustained WAV too short")
    missing_sustained_renders = [row["sequence_record_id_hex"] for row in records
                                 if row["playback_class"] == "sustained"
                                 and not row["musical_render"]["available"]]
    if missing_sustained_renders:
        warnings.append(
            "sustained records without VGM/MP3 musical render: " +
            ", ".join(missing_sustained_renders))

    brr_count = 0
    if not catalog.get("brr_sample_manifest"):
        errors.append("missing BRR sample manifest reference")
    else:
        brr_manifest = json.loads(Path(catalog["brr_sample_manifest"]).read_text(
            encoding="utf-8"))
        for sample in brr_manifest["samples"]:
            brr_path = Path(sample["brr"])
            wav_path = Path(sample["wav"])
            if not brr_path.is_file() or not wav_path.is_file():
                errors.append(f"{sample['sample_id_hex']}: missing BRR or decoded WAV")
                continue
            data = brr_path.read_bytes()
            if hashlib.sha256(data).hexdigest() != sample["sha256"]:
                errors.append(f"{sample['sample_id_hex']}: BRR SHA-256 mismatch")
            if len(data) % 9 or not (data[-9] & 1):
                errors.append(f"{sample['sample_id_hex']}: invalid BRR block termination")
            for offset in sample["loop_byte_offsets"]:
                if offset % 9 or not 0 <= offset < len(data):
                    errors.append(f"{sample['sample_id_hex']}: invalid loop offset")
            with wave.open(str(wav_path), "rb") as source:
                if source.getnchannels() != 1 or source.getframerate() != 32000:
                    errors.append(f"{sample['sample_id_hex']}: invalid decoded WAV format")
                if source.getnframes() != sample["pcm_samples"]:
                    errors.append(f"{sample['sample_id_hex']}: decoded sample count mismatch")
            brr_count += 1
        if any(not row["brr_sample_ids"] for row in records):
            errors.append("one or more sequence records have no captured BRR dependency")

    report = {
        "format": "kamaitachi-sfc-audio-validation",
        "version": 0,
        "valid": not errors,
        "counts": {
            "sequence_records": len(records),
            "logical_sound_aliases": len(logical_ids),
            "raw_sequences_checked": sum(Path(row["raw_sequence_path"]).is_file()
                                         for row in records),
            "recorded_wavs_checked": sum(Path("out/audio", row["recorded_wav"]["path"]).is_file()
                                         for row in records),
            "musical_renders_checked": sum(row["musical_render"]["available"]
                                           for row in records),
            "sustained_records_with_musical_render": rendered_sustained,
            "sustained_original_wavs_checked": sustained_wavs_checked,
            "unique_brr_samples_checked": brr_count,
        },
        "errors": errors,
        "warnings": warnings,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
