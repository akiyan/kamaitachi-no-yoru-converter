#!/usr/bin/env python3
"""Cross-check ROM-direct graphics, scenario pairing, animation, and DSP output."""
from __future__ import annotations

import json
from pathlib import Path
import wave

from snes_dsp import GAUSS, gaussian_sample


def load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main() -> None:
    bg_raw = load("out/backgrounds/rom_decompressed_v000/background_decompression_manifest_v000.json")
    bg = load("out/backgrounds/background_manifest_rom_v000.json")
    sil_raw = load("out/silhouettes/rom_decompressed_v000/silhouette_rom_manifest_v000.json")
    sil = load("out/silhouettes/silhouette_manifest_oam_v000.json")
    animations = load("out/silhouettes/silhouette_animation_manifest_oam_v000.json")
    paired_animations = load("out/silhouettes/silhouette_composite_animation_manifest_v000.json")
    pairs = load("docs/scenario/disasm/background_silhouette_pairs_v000.json")
    dsp = load("out/audio/brr_dsp_manifest_v000.json")
    errors: list[str] = []

    checks = {
        "background_reference_files_identical": bg_raw["reference_validation"]["valid"],
        "background_resource_count_130": len(bg["resources"]) == 130,
        "background_variant_count_131": sum(len(r["variants"]) for r in bg["resources"]) == 131,
        "silhouette_reference_files_identical": sil_raw["reference_validation"]["valid"],
        "silhouette_control_count_758": sil["statistics"]["control_set_count"] == 758,
        "silhouette_frame_count_940": sil["statistics"]["frame_image_count"] == 940,
        "animation_control_count_26": animations["statistics"]["animation_count"] == 26,
        "background_animation_pair_count_29": paired_animations["statistics"]["background_animation_pair_count"] == 29,
        "background_silhouette_unresolved_zero": not pairs["statistics"]["unresolved_loads"],
        "background_silhouette_pair_count_771": pairs["statistics"]["pair_count"] == 771,
        "dsp_render_count_150": dsp["statistics"]["rendered_sample_count"] == 150,
        "dsp_gaussian_table_512": len(GAUSS) == 512 and GAUSS[-1] == 1305,
        "dsp_gaussian_integer_vector": (
            gaussian_sample(-12000, 4000, 16000, -8000, 0x6D) == 8298
        ),
    }
    for name, valid in checks.items():
        if not valid:
            errors.append(name)

    wav_count = 0
    for row in dsp["samples"]:
        path = Path(row["wav"])
        if not path.is_file():
            errors.append(f"missing DSP WAV: {path}")
            continue
        with wave.open(str(path), "rb") as stream:
            signature = (stream.getnchannels(), stream.getsampwidth(),
                         stream.getframerate(), stream.getnframes())
        if signature != (2, 2, 32000, row["output_samples"]):
            errors.append(f"invalid DSP WAV header: {path}: {signature}")
        wav_count += 1

    dry_path = Path("out/audio/brr_dsp_v000/sample_000_dsp.wav")
    echo_path = Path("out/audio/brr_dsp_echo_test_v000/sample_000_dsp.wav")
    with wave.open(str(dry_path), "rb") as stream:
        dry = stream.readframes(stream.getnframes())
    with wave.open(str(echo_path), "rb") as stream:
        echoed = stream.readframes(stream.getnframes())
    echo_changes_output = dry != echoed
    checks["dsp_echo_path_changes_output"] = echo_changes_output
    if not echo_changes_output:
        errors.append("dsp_echo_path_changes_output")

    report = {
        "format": "kamaitachi-sfc-portability-validation",
        "version": 0,
        "valid": not errors,
        "checks": checks,
        "counts": {
            "background_resources": len(bg["resources"]),
            "background_variants": sum(len(r["variants"]) for r in bg["resources"]),
            "silhouette_controls": sil["statistics"]["control_set_count"],
            "silhouette_frames": sil["statistics"]["frame_image_count"],
            "silhouette_animations": animations["statistics"]["animation_count"],
            "background_silhouette_pairs": pairs["statistics"]["pair_count"],
            "background_animation_pairs": paired_animations["statistics"]["background_animation_pair_count"],
            "dsp_wavs_checked": wav_count,
        },
        "errors": errors,
    }
    path = Path("docs/scenario/disasm/portability_validation_v000.json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
