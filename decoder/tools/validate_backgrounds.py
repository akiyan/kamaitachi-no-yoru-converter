#!/usr/bin/env python3
"""Validate the complete background render and its scenario-ID join."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image


EXPECTED_IDS = list(range(0x82))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/backgrounds/background_manifest_rom_v000.json"))
    ap.add_argument("--usage", type=Path, default=Path(
        "docs/scenario/disasm/background_scenario_usage_v000.json"))
    ap.add_argument("--report", type=Path, default=Path(
        "docs/scenario/disasm/background_validation_v000.json"))
    args = ap.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    usage = json.loads(args.usage.read_text(encoding="utf-8"))
    errors: list[str] = []
    warnings: list[str] = []
    resources = manifest["resources"]
    ids = [row["gfx_id"] for row in resources]
    if ids != EXPECTED_IDS:
        errors.append("resource IDs are not the exact contiguous range $00-$81")

    variant_count = 0
    png_count = 0
    for row in resources:
        gfx_id = row["gfx_id"]
        expected_variants = 2 if gfx_id == 0x66 else 1
        if len(row["variants"]) != expected_variants:
            errors.append(f"${gfx_id:02X}: expected {expected_variants} variant(s)")
        if row["tileset_bytes"] % 32:
            errors.append(f"${gfx_id:02X}: tileset size is not a multiple of 32")
        variant_count += len(row["variants"])
        for variant in row["variants"]:
            if variant["used_tile_id_max"] >= row["tile_count"]:
                errors.append(f"${gfx_id:02X}: tilemap references missing tile")
            missing_rows = variant["palette_rows_not_loaded_by_record"]
            if any(palette != 0 for palette in missing_rows):
                errors.append(f"${gfx_id:02X}: nonzero palette row missing: {missing_rows}")
            if missing_rows == [0]:
                warnings.append(
                    f"${gfx_id:02X}: palette row 0 is inherited/state-dependent")
            for output in variant["output"]:
                path = Path(output)
                if path.suffix.lower() != ".png":
                    continue
                png_count += 1
                if not path.is_file():
                    errors.append(f"missing image: {path}")
                    continue
                with Image.open(path) as image:
                    if image.size != (256, 224):
                        errors.append(f"{path}: size is {image.size}, expected 256x224")
                    if image.mode != "RGB":
                        errors.append(f"{path}: mode is {image.mode}, expected RGB")
                if variant["unique_rgb_colors"] < 2:
                    errors.append(f"{path}: image is a single flat color")

    missing_scenario_ids = usage["statistics"]["missing_extracted_ids"]
    if missing_scenario_ids:
        errors.append(f"scenario references missing resources: {missing_scenario_ids}")
    if usage["statistics"]["referenced_gfx_id_count"] != 0x82:
        warnings.append("not every extracted GFX ID is referenced by reachable scenario IR")

    report = {
        "format": "kamaitachi-sfc-background-validation",
        "version": 0,
        "valid": not errors,
        "counts": {
            "resource_records": len(resources),
            "rendered_variants": variant_count,
            "png_files_checked": png_count,
            "scenario_transition_sites": usage["statistics"]["transition_site_count"],
            "scenario_referenced_gfx_ids": usage["statistics"]["referenced_gfx_id_count"],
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
