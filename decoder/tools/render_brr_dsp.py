#!/usr/bin/env python3
"""Render captured BRR samples through an offline S-DSP voice path."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
import wave

from extract_brr_samples import decode_brr
from snes_dsp import EchoConfig, SAMPLE_RATE, mix_voice, render_pitched


def number(value: str) -> int:
    return int(value.replace("$", "0x"), 0)


def write_stereo_wav(path: Path, frames: list[tuple[int, int]]) -> None:
    flat = [sample for frame in frames for sample in frame]
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(struct.pack("<" + "h" * len(flat), *flat))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source-manifest", type=Path,
                    default=Path("out/audio/brr_sample_manifest_v000.json"))
    ap.add_argument("--out-dir", type=Path,
                    default=Path("out/audio/brr_dsp_v000"))
    ap.add_argument("--manifest", type=Path,
                    default=Path("out/audio/brr_dsp_manifest_v000.json"))
    ap.add_argument("--sample-id", type=number, action="append",
                    help="render only this sample ID; may be repeated")
    ap.add_argument("--pitch", type=number, default=0x1000)
    ap.add_argument("--loop-seconds", type=float, default=2.0)
    ap.add_argument("--voice-left", type=number, default=0x7F)
    ap.add_argument("--voice-right", type=number, default=0x7F)
    ap.add_argument("--master-left", type=number, default=0x7F)
    ap.add_argument("--master-right", type=number, default=0x7F)
    ap.add_argument("--echo-send", action="store_true")
    ap.add_argument("--evol-left", type=number, default=0)
    ap.add_argument("--evol-right", type=number, default=0)
    ap.add_argument("--feedback", type=number, default=0)
    ap.add_argument("--echo-delay", type=number, default=0)
    ap.add_argument("--fir", type=number, nargs=8,
                    default=[0, 0, 0, 0, 0, 0, 0, 0x7F])
    args = ap.parse_args()

    source = json.loads(args.source_manifest.read_text(encoding="utf-8"))
    wanted = set(args.sample_id) if args.sample_id else None
    rows = [row for row in source["samples"]
            if wanted is None or row["sample_id"] in wanted]
    if wanted is not None and {row["sample_id"] for row in rows} != wanted:
        missing = sorted(wanted - {row["sample_id"] for row in rows})
        raise SystemExit(f"sample IDs not found: {missing}")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    echo = EchoConfig(
        evol_left=args.evol_left,
        evol_right=args.evol_right,
        feedback=args.feedback,
        delay=args.echo_delay,
        fir=tuple(args.fir),
    )
    rendered = []
    for row in rows:
        pcm = decode_brr(Path(row["brr"]).read_bytes())
        loop_start = (row["loop_pcm_sample_offsets"][0]
                      if row["loop_flag"] and row["loop_pcm_sample_offsets"] else None)
        if loop_start is not None:
            count = round(args.loop_seconds * SAMPLE_RATE)
        elif args.pitch:
            count = (len(pcm) * 0x1000 + args.pitch - 1) // args.pitch + 3
        else:
            count = round(args.loop_seconds * SAMPLE_RATE)
        mono = render_pitched(pcm, pitch=args.pitch, output_samples=count,
                              loop_start=loop_start)
        stereo = mix_voice(
            mono,
            voice_left=args.voice_left,
            voice_right=args.voice_right,
            master_left=args.master_left,
            master_right=args.master_right,
            echo_send=args.echo_send,
            echo=echo,
        )
        wav_path = args.out_dir / f"sample_{row['sample_id']:03d}_dsp.wav"
        write_stereo_wav(wav_path, stereo)
        rendered.append({
            "sample_id": row["sample_id"],
            "source_brr": row["brr"],
            "wav": str(wav_path),
            "output_samples": count,
            "seconds": round(count / SAMPLE_RATE, 6),
            "loop_start_pcm_sample": loop_start,
        })

    registers = {
        "pitch": args.pitch,
        "voice_left": args.voice_left & 0xFF,
        "voice_right": args.voice_right & 0xFF,
        "master_left": args.master_left & 0xFF,
        "master_right": args.master_right & 0xFF,
        "echo_send": args.echo_send,
        "echo_volume_left": args.evol_left & 0xFF,
        "echo_volume_right": args.evol_right & 0xFF,
        "echo_feedback": args.feedback & 0xFF,
        "echo_delay": args.echo_delay & 0x0F,
        "fir": [value & 0xFF for value in args.fir],
    }
    manifest = {
        "format": "kamaitachi-sfc-isolated-dsp-voice-render",
        "version": 0,
        "scope": (
            "isolated BRR voice replay; does not execute sequence timing, ADSR/GAIN, "
            "pitch modulation, noise, or the complete multi-voice SPC mix"
        ),
        "sample_rate": SAMPLE_RATE,
        "registers": registers,
        "statistics": {"rendered_sample_count": len(rendered)},
        "samples": rendered,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    print(json.dumps(manifest["statistics"], ensure_ascii=False))
    print(args.manifest)


if __name__ == "__main__":
    main()
