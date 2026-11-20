"""Add compact waveform peak data to the SFX player manifest."""
from __future__ import annotations

import argparse
import audioop
import json
import wave
from pathlib import Path


def wav_frame_count(path: Path) -> tuple[int, int, int]:
    with wave.open(str(path), "rb") as w:
        return w.getframerate(), w.getnchannels(), w.getnframes()


def waveform(path: Path, bins: int) -> list[int]:
    with wave.open(str(path), "rb") as w:
        channels = w.getnchannels()
        sample_width = w.getsampwidth()
        frame_count = w.getnframes()
        frames = w.readframes(frame_count)
    if sample_width != 2:
        raise ValueError(f"{path} must be 16-bit PCM")

    frame_bytes = channels * sample_width
    if frame_count == 0:
        return [0] * bins
    peaks: list[int] = []
    peak_all = 1
    for i in range(bins):
        start = (frame_count * i) // bins
        end = (frame_count * (i + 1)) // bins
        if end <= start:
            peaks.append(0)
            continue
        chunk = frames[start * frame_bytes:end * frame_bytes]
        peak = audioop.max(chunk, sample_width)
        peaks.append(peak)
        if peak > peak_all:
            peak_all = peak
    return [round((p / peak_all) * 255) for p in peaks]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio-dir", type=Path, default=Path("out/audio"))
    ap.add_argument("--source", type=Path, default=Path("out/audio/wav_trimmed_manifest.json"))
    args = ap.parse_args()

    items = json.loads(args.source.read_text(encoding="utf-8"))
    for item in items:
        wav_path = args.audio_dir / item["wav"]
        rate, channels, frames = wav_frame_count(wav_path)
        item["sample_rate"] = rate
        item["channels"] = channels
        item["waveform"] = {
            "thumb": waveform(wav_path, 96),
            "detail": waveform(wav_path, 768),
        }
    args.source.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.audio_dir / "wav_manifest.js").write_text(
        "window.SFX_MANIFEST = " + json.dumps(items, ensure_ascii=False, indent=2) + ";\n",
        encoding="utf-8",
    )
    print(f"updated waveform data for {len(items)} WAVs")


if __name__ == "__main__":
    main()
