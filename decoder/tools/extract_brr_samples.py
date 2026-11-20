#!/usr/bin/env python3
"""Deduplicate runtime-captured BRR streams and decode them to reference WAV."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
import shutil
import struct
import wave


def decode_brr(data: bytes) -> list[int]:
    """Decode like Snes9x/bsnes SPC_DSP before Gaussian interpolation."""
    if len(data) % 9:
        raise ValueError("BRR length must be a multiple of 9 bytes")
    output: list[int] = []
    p1 = 0
    p2_full = 0
    for offset in range(0, len(data), 9):
        header = data[offset]
        shift = header >> 4
        filter_bits = header & 0x0C
        for packed in data[offset + 1:offset + 9]:
            for raw_nibble in (packed >> 4, packed & 0x0F):
                nibble = raw_nibble - 16 if raw_nibble >= 8 else raw_nibble
                sample = (nibble << shift) >> 1
                if shift >= 0x0D:
                    sample = -0x800 if nibble < 0 else 0
                p2 = p2_full >> 1
                if filter_bits >= 8:
                    sample += p1
                    sample -= p2
                    if filter_bits == 8:
                        sample += p2 >> 4
                        sample += (-3 * p1) >> 6
                    else:
                        sample += (-13 * p1) >> 7
                        sample += (3 * p2) >> 4
                elif filter_bits:
                    sample += p1 >> 1
                    sample += (-p1) >> 5
                sample = max(-32768, min(32767, sample))
                stored = ((sample * 2 + 32768) & 0xFFFF) - 32768
                output.append(stored)
                p2_full, p1 = p1, stored
    return output


def write_wav(path: Path, samples: list[int], rate: int = 32000) -> None:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(struct.pack("<" + "h" * len(samples), *samples))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--capture-root", type=Path,
                    default=Path("out/audio/brr_runtime_v000"))
    ap.add_argument("--out-dir", type=Path,
                    default=Path("out/audio/brr_samples_v000"))
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/audio/brr_sample_manifest_v000.json"))
    args = ap.parse_args()
    groups: dict[str, list[dict]] = defaultdict(list)
    source_paths: dict[str, Path] = {}
    for csv_path in sorted(args.capture_root.glob("record_*/samples.csv")):
        with csv_path.open(newline="", encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                path = csv_path.parent / row["brr_file"]
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                source_paths[digest] = path
                start = int(row["start_address"])
                loop = int(row["loop_address"])
                loop_offset = ((loop - start) & 0xFFFF) if row["loop_flag"] == "1" else None
                groups[digest].append({
                    "sequence_record_id": int(row["sequence_id"]),
                    "sequence_record_id_hex": f"${int(row['sequence_id']):02X}",
                    "frame": int(row["frame"]),
                    "voice": int(row["voice"]),
                    "srcn": int(row["srcn"]),
                    "dir_page": int(row["dir_page"]),
                    "start_address": start,
                    "loop_address": loop,
                    "loop_byte_offset": loop_offset,
                })

    args.out_dir.mkdir(parents=True, exist_ok=True)
    samples = []
    for sample_id, digest in enumerate(sorted(groups)):
        source = source_paths[digest]
        data = source.read_bytes()
        brr_path = args.out_dir / f"sample_{sample_id:03d}.brr"
        wav_path = args.out_dir / f"sample_{sample_id:03d}.wav"
        shutil.copyfile(source, brr_path)
        pcm = decode_brr(data)
        write_wav(wav_path, pcm)
        aliases = groups[digest]
        loop_offsets = sorted({alias["loop_byte_offset"] for alias in aliases
                               if alias["loop_byte_offset"] is not None})
        samples.append({
            "sample_id": sample_id,
            "sample_id_hex": f"${sample_id:03X}",
            "sha256": digest,
            "brr": str(brr_path),
            "wav": str(wav_path),
            "brr_bytes": len(data),
            "brr_blocks": len(data) // 9,
            "pcm_samples": len(pcm),
            "decoded_seconds_at_32000hz": round(len(pcm) / 32000, 6),
            "end_flag": bool(data[-9] & 1),
            "loop_flag": bool(data[-9] & 2),
            "loop_byte_offsets": loop_offsets,
            "loop_pcm_sample_offsets": [offset // 9 * 16 for offset in loop_offsets],
            "reference_count": len(aliases),
            "sequence_record_ids": sorted({alias["sequence_record_id"]
                                           for alias in aliases}),
            "runtime_aliases": aliases,
        })

    manifest = {
        "format": "kamaitachi-sfc-brr-sample-manifest",
        "version": 0,
        "source": {
            "method": "captured from ARAM when original driver wrote DSP SRCN",
            "decode": "Snes9x/bsnes SPC_DSP BRR integer filter order, before Gaussian interpolation",
            "wav_rate_note": "32000 Hz is the DSP output clock reference; actual note pitch is set separately by DSP PITCH",
        },
        "statistics": {
            "runtime_reference_count": sum(len(rows) for rows in groups.values()),
            "unique_sample_count": len(samples),
            "looping_sample_count": sum(row["loop_flag"] for row in samples),
            "nonlooping_sample_count": sum(not row["loop_flag"] for row in samples),
        },
        "samples": samples,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    print(json.dumps(manifest["statistics"], ensure_ascii=False, indent=2))
    print(args.manifest)


if __name__ == "__main__":
    main()
