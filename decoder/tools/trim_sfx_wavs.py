"""Trim leading/trailing silence from recorded Kamaitachi SFX WAVs."""
from __future__ import annotations

import argparse
import audioop
import json
import wave
from pathlib import Path


def read_wav(path: Path) -> tuple[int, int, bytes]:
    with wave.open(str(path), "rb") as w:
        channels = w.getnchannels()
        sample_width = w.getsampwidth()
        rate = w.getframerate()
        frames = w.readframes(w.getnframes())
    if channels != 2 or sample_width != 2:
        raise ValueError(f"{path} must be 16-bit stereo WAV")
    return rate, channels, frames


def write_wav(path: Path, rate: int, channels: int, frames: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def trim_frames(frames: bytes, rate: int, channels: int, threshold: int, pad_ms: int) -> tuple[bytes, dict[str, float | int | bool]]:
    frame_bytes = channels * 2
    frame_count = len(frames) // frame_bytes
    chunk_frames = max(1, int(rate * 0.005))
    chunk_bytes = chunk_frames * frame_bytes
    first_active: int | None = None
    last_active: int | None = None
    peak = 0
    for start_byte in range(0, len(frames), chunk_bytes):
        chunk = frames[start_byte:start_byte + chunk_bytes]
        chunk_peak = audioop.max(chunk, 2) if chunk else 0
        if chunk_peak > peak:
            peak = chunk_peak
        if chunk_peak > threshold:
            start_frame = start_byte // frame_bytes
            end_frame = min(frame_count, start_frame + (len(chunk) // frame_bytes))
            if first_active is None:
                first_active = start_frame
            last_active = end_frame - 1

    original_seconds = frame_count / rate if rate else 0.0
    if first_active is None or last_active is None:
        keep_frames = max(1, int(rate * 0.15))
        empty = b"\x00" * keep_frames * channels * 2
        return empty, {
            "trimmed": False,
            "silent": True,
            "start_frame": 0,
            "end_frame": keep_frames,
            "original_seconds": round(original_seconds, 3),
            "trimmed_seconds": round(keep_frames / rate, 3) if rate else 0.0,
            "peak": 0,
        }

    pad = int(rate * pad_ms / 1000)
    start = max(0, first_active - pad)
    end = min(frame_count, last_active + pad + 1)
    start_byte = start * channels * 2
    end_byte = end * channels * 2
    return frames[start_byte:end_byte], {
        "trimmed": start > 0 or end < frame_count,
        "silent": False,
        "start_frame": start,
        "end_frame": end,
        "original_seconds": round(original_seconds, 3),
        "trimmed_seconds": round((end - start) / rate, 3) if rate else 0.0,
        "peak": peak,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio-dir", type=Path, default=Path("out/audio"))
    ap.add_argument("--threshold", type=int, default=96)
    ap.add_argument("--pad-ms", type=int, default=35)
    args = ap.parse_args()

    audio_dir = args.audio_dir
    source_manifest = json.loads((audio_dir / "wav_manifest.json").read_text(encoding="utf-8"))
    out_dir = audio_dir / "wav_trimmed"
    trimmed_manifest: list[dict[str, object]] = []

    for item in source_manifest:
        src = audio_dir / str(item["wav"])
        rate, channels, frames = read_wav(src)
        trimmed, stats = trim_frames(frames, rate, channels, args.threshold, args.pad_ms)
        out_name = f"sfx_seq_{int(item['id']):03d}.wav"
        write_wav(out_dir / out_name, rate, channels, trimmed)
        new_item = dict(item)
        new_item["wav"] = f"wav_trimmed/{out_name}"
        new_item["duration_seconds"] = stats["trimmed_seconds"]
        new_item["trim"] = stats
        trimmed_manifest.append(new_item)

    (audio_dir / "wav_trimmed_manifest.json").write_text(
        json.dumps(trimmed_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (audio_dir / "wav_manifest.js").write_text(
        "window.SFX_MANIFEST = " + json.dumps(trimmed_manifest, ensure_ascii=False, indent=2) + ";\n",
        encoding="utf-8",
    )
    print(f"wrote {len(trimmed_manifest)} trimmed WAVs to {out_dir}")


if __name__ == "__main__":
    main()
