#!/usr/bin/env python3
"""Record long original-SPC previews for all sustained sequence records."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil

from record_sfx_wavs import CORE, RA_CONFIG, patch_rom, run, wav_stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", type=Path, default=Path(
        "docs/scenario/disasm/audio_catalog_v000.json"))
    ap.add_argument("--rom", type=Path, default=Path("original.smc"))
    ap.add_argument("--frames", type=int, default=2100,
                    help="emulator frames including boot; 2100 gives about 34 seconds of audio")
    ap.add_argument("--out-dir", type=Path,
                    default=Path("out/audio/wav_sustained_v000"))
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/audio/sustained_wav_manifest_v000.json"))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if not CORE.exists() or not shutil.which("retroarch") or \
            not shutil.which("ffmpeg") or not shutil.which("xvfb-run"):
        raise SystemExit("RetroArch/Snes9x, ffmpeg, and xvfb-run are required")

    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    records = [row for row in catalog["records"] if row["playback_class"] == "sustained"]
    tmp_dir = Path("out/audio/record_tmp/sustained_v000")
    log_dir = Path("out/audio/record_logs/sustained_v000")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    config = tmp_dir / "retroarch_record.cfg"
    config.write_text(RA_CONFIG, encoding="utf-8")
    original = args.rom.read_bytes()
    env = os.environ.copy()
    env["SDL_AUDIODRIVER"] = "dummy"
    manifest_by_id = {}
    if args.manifest.exists():
        manifest_by_id = {
            row["sequence_record_id"]: row
            for row in json.loads(args.manifest.read_text(encoding="utf-8"))
        }

    for position, record in enumerate(records, 1):
        sequence_id = record["sequence_record_id"]
        wav_path = args.out_dir / f"sequence_{sequence_id:02X}_sustained.wav"
        if wav_path.is_file() and not args.force:
            seconds, peak, nonzero = wav_stats(wav_path)
            status = "existing"
        else:
            rom_path = tmp_dir / f"sequence_{sequence_id:02X}.smc"
            mkv_path = tmp_dir / f"sequence_{sequence_id:02X}.mkv"
            patch_rom(original, sequence_id, rom_path)
            run([
                "xvfb-run", "-a", "retroarch", "-c", str(config),
                "-L", str(CORE), "--max-frames", str(args.frames),
                "--record", str(mkv_path), str(rom_path),
            ], log_dir / f"retroarch_{sequence_id:02X}.log", env)
            run([
                "ffmpeg", "-y", "-i", str(mkv_path), "-vn",
                "-acodec", "pcm_s16le", str(wav_path),
            ], log_dir / f"ffmpeg_{sequence_id:02X}.log", env)
            mkv_path.unlink(missing_ok=True)
            rom_path.unlink(missing_ok=True)
            seconds, peak, nonzero = wav_stats(wav_path)
            status = "recorded"
        manifest_by_id[sequence_id] = {
            "sequence_record_id": sequence_id,
            "sequence_record_id_hex": f"${sequence_id:02X}",
            "classification": record["runtime_lifetime"]["classification"],
            "observation_limit_seconds": record["runtime_lifetime"]["observation_seconds"],
            "emulator_max_frames": args.frames,
            "wav": str(wav_path),
            "duration_seconds": round(seconds, 3),
            "peak": peak,
            "nonzero_samples": nonzero,
            "sample_rate": 44100,
            "channels": 2,
            "source": "RetroArch Snes9x running the original game SPC driver",
        }
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(json.dumps(
            [manifest_by_id[key] for key in sorted(manifest_by_id)],
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[{position:02d}/{len(records)}] ${sequence_id:02X} {status}: "
              f"{seconds:.2f}s peak={peak}", flush=True)
    print(args.manifest)


if __name__ == "__main__":
    main()
