"""Render rough audition WAVs for extracted Kamaitachi SFX sequences.

These WAVs are previews for browsing and identifying effects. They synthesize
the SPC sequence command streams with simple waveforms; they are not bit-accurate
SNES/SPC output.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import struct
import wave
from pathlib import Path


SAMPLE_RATE = 16_000
MAX_SECONDS = 4.0
NOTE_MIN = 0x80
NOTE_MAX = 0xC7
REST = 0xC8

PARAM_COUNTS = {
    0xD0: 1, 0xD1: 1, 0xD2: 1, 0xD3: 1, 0xD4: 1, 0xD5: 1, 0xD6: 1, 0xD7: 1,
    0xD8: 1, 0xD9: 1, 0xDA: 1, 0xDB: 1, 0xDC: 1, 0xDD: 1, 0xDE: 2, 0xDF: 1,
    0xE0: 1, 0xE1: 1, 0xE2: 2, 0xE3: 3, 0xE4: 2, 0xE5: 1, 0xE6: 1, 0xE7: 1,
    0xE8: 1, 0xE9: 1, 0xEA: 1, 0xEB: 3, 0xEC: 1, 0xED: 1, 0xEE: 1, 0xEF: 3,
    0xF0: 1, 0xF1: 3, 0xF2: 3, 0xF3: 1, 0xF4: 1, 0xF5: 1, 0xF6: 0, 0xF7: 1,
    0xF8: 2, 0xF9: 3, 0xFA: 1, 0xFB: 1, 0xFC: 0, 0xFD: 0, 0xFE: 1,
}


def read_sequences_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def split_tracks(data: bytes) -> tuple[int, list[bytes]]:
    if len(data) < 4:
        return 96, [data]
    tempo = max(24, data[0])
    count = data[1]
    header_len = 2 + count * 2
    if count == 0 or count > 8 or header_len > len(data):
        return tempo, [data]
    offsets = [data[2 + i * 2] | (data[3 + i * 2] << 8) for i in range(count)]
    valid = [o for o in offsets if header_len <= o < len(data)]
    if not valid:
        return tempo, [data[header_len:]]
    bounds = sorted(set(valid + [len(data)]))
    tracks: list[bytes] = []
    for start in valid:
        stop = next((b for b in bounds if b > start), len(data))
        tracks.append(data[start:stop])
    return tempo, tracks


def duration_seconds(length_byte: int, tempo: int) -> float:
    # The real driver timing is SPC-specific. This gives stable, browseable
    # previews while preserving relative short/long gestures.
    sec = (length_byte / 96.0) * (96.0 / tempo) * 0.42
    return max(0.035, min(0.75, sec))


def note_frequency(cmd: int, channel: int) -> float:
    note = cmd - NOTE_MIN
    midi = 36 + note
    return 440.0 * (2.0 ** ((midi - 69) / 12.0)) * (1.0 + channel * 0.003)


def add_tone(buf: list[float], start: int, dur: int, freq: float, amp: float, wave_id: int) -> None:
    end = min(len(buf), start + dur)
    if end <= start:
        return
    attack = max(1, int(0.006 * SAMPLE_RATE))
    release = max(1, int(0.025 * SAMPLE_RATE))
    phase_step = freq / SAMPLE_RATE
    phase = 0.0
    for i in range(start, end):
        if wave_id % 3 == 0:
            sample = 1.0 if phase < 0.5 else -1.0
        elif wave_id % 3 == 1:
            sample = 2.0 * phase - 1.0
        else:
            sample = 1.0 - 4.0 * abs(phase - 0.5)
        pos = i - start
        remaining = end - i
        env = min(1.0, pos / attack, remaining / release)
        buf[i] += sample * amp * env
        phase += phase_step
        if phase >= 1.0:
            phase -= int(phase)


def synth_sequence(data: bytes) -> list[int]:
    tempo, tracks = split_tracks(data)
    max_samples = int(MAX_SECONDS * SAMPLE_RATE)
    mix = [0.0] * max_samples
    for ch, track in enumerate(tracks):
        pos = 0
        current_len = 0x18
        instrument = ch
        i = 0
        while i < len(track) and pos < max_samples:
            b = track[i]
            i += 1
            if b == 0xFF:
                break
            if 0x01 <= b <= 0x7F:
                current_len = b
                continue
            dur_sec = duration_seconds(current_len, tempo)
            dur = int(dur_sec * SAMPLE_RATE)
            if NOTE_MIN <= b <= NOTE_MAX:
                freq = note_frequency(b, ch)
                amp = 0.09 / max(1, len(tracks) ** 0.5)
                add_tone(mix, pos, dur, freq, amp, instrument)
                pos += dur
                continue
            if b == REST or b == 0xC9:
                pos += dur
                continue
            if b == 0xE0 and i < len(track):
                instrument = track[i]
            skip = PARAM_COUNTS.get(b, 0)
            i += skip
    peak = max((abs(v) for v in mix), default=0.0)
    if peak < 1e-6:
        return [0] * int(0.25 * SAMPLE_RATE)
    trim = min(len(mix), max(i for i, v in enumerate(mix) if abs(v) > 1e-5) + int(0.1 * SAMPLE_RATE))
    scale = 0.85 * 32767 / peak
    return [max(-32768, min(32767, int(v * scale))) for v in mix[:trim]]


def write_wav(path: Path, samples: list[int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        frames = b"".join(struct.pack("<h", s) for s in samples)
        w.writeframes(frames)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio-dir", type=Path, default=Path("out/audio"))
    args = ap.parse_args()

    audio_dir = args.audio_dir
    seq_dir = audio_dir / "sfx_sequences"
    wav_dir = audio_dir / "wav"
    rows = read_sequences_csv(audio_dir / "sfx_sequences.csv")
    manifest: list[dict[str, object]] = []

    for row in rows:
        seq_id = int(row["sequence_id"])
        data = (seq_dir / f"sfx_seq_{seq_id:03d}.bin").read_bytes()
        samples = synth_sequence(data)
        wav_name = f"sfx_seq_{seq_id:03d}.wav"
        write_wav(wav_dir / wav_name, samples)
        manifest.append(
            {
                "id": seq_id,
                "name": f"SFX {seq_id:03d}",
                "wav": f"wav/{wav_name}",
                "sequence_lorom": row["lorom"],
                "sequence_bytes": int(row["length"]),
                "duration_seconds": round(len(samples) / SAMPLE_RATE, 3),
            }
        )

    (audio_dir / "wav_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(manifest)} WAV previews to {wav_dir}")


if __name__ == "__main__":
    main()
