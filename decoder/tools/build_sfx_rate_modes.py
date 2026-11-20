"""Build 13.3kHz SFX WAVs and update the player manifest with rate modes."""
from __future__ import annotations

import argparse
import json
import subprocess
import wave
from pathlib import Path


TARGET_RATE = 13_300


def wav_rate(path: Path) -> int:
    with wave.open(str(path), "rb") as w:
        return w.getframerate()


def rate_label(rate: int) -> str:
    khz = rate / 1000
    return f"{khz:.1f}kHz"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio-dir", type=Path, default=Path("out/audio"))
    ap.add_argument("--manifest", type=Path, default=Path("out/audio/wav_trimmed_manifest.json"))
    args = ap.parse_args()

    audio_dir = args.audio_dir
    items = json.loads(args.manifest.read_text(encoding="utf-8"))
    source_paths = [audio_dir / item["wav"] for item in items]
    original_rates = sorted({wav_rate(path) for path in source_paths})
    original_label = rate_label(original_rates[0]) if len(original_rates) == 1 else "オリジナル"
    target_label = rate_label(TARGET_RATE)

    out_dir = audio_dir / "wav_13k3"
    out_dir.mkdir(parents=True, exist_ok=True)

    for item, src in zip(items, source_paths):
        dst = out_dir / Path(item["wav"]).name
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(src),
                "-ar", str(TARGET_RATE),
                "-acodec", "pcm_s16le",
                str(dst),
            ],
            check=True,
        )
        original_rate = wav_rate(src)
        target_rate = wav_rate(dst)
        item["modes"] = {
            "13k3": {
                "label": target_label,
                "wav": f"wav_13k3/{dst.name}",
                "sample_rate": target_rate,
            },
            "original": {
                "label": original_label if len(original_rates) == 1 else "オリジナル",
                "wav": item["wav"],
                "sample_rate": original_rate,
            },
        }
        item["default_mode"] = "13k3"

    args.manifest.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (audio_dir / "wav_manifest.js").write_text(
        "window.SFX_MANIFEST = " + json.dumps(items, ensure_ascii=False, indent=2) + ";\n",
        encoding="utf-8",
    )
    print(f"wrote {len(items)} WAVs to {out_dir}")
    print(f"modes: {target_label}, {original_label if len(original_rates) == 1 else 'オリジナル'}")


if __name__ == "__main__":
    main()
