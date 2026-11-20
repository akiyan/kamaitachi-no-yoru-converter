"""Record real Kamaitachi SFX WAVs through the game's SPC driver.

This creates one temporary patched ROM per SFX ID, runs it in RetroArch with the
Snes9x libretro core, records a short MKV, and extracts the audio as WAV.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import struct
import subprocess
import wave
from pathlib import Path

from make_sfx_test_rom import CODE_FILE_OFFSET


CORE = Path("/usr/lib/x86_64-linux-gnu/libretro/snes9x_libretro.so")
RESET_HOOK_OFFSET = 0x00352A
RA_CONFIG = """\
video_driver = "gl"
audio_driver = "sdl2"
audio_enable = "true"
audio_sync = "false"
video_vsync = "false"
"""


def patch_rom(original: bytes, sfx_id: int, output: Path, wrapper: int = 0xB858) -> None:
    rom = bytearray(original)
    lo = wrapper & 0xFF
    hi = (wrapper >> 8) & 0xFF
    code = bytes([
        0xE2, 0x30,             # SEP #$30
        0xA9, sfx_id & 0xFF,    # LDA #id
        0x22, lo, hi, 0x00,     # JSL wrapper
        0xC2, 0x30,             # loop: REP #$30
        0x20, 0x77, 0xE1,       # JSR $E177
        0x80, 0xF9,             # BRA loop
    ])
    rom[CODE_FILE_OFFSET:CODE_FILE_OFFSET + len(code)] = code
    rom[RESET_HOOK_OFFSET:RESET_HOOK_OFFSET + 5] = bytes([0x5C, 0x80, 0xEB, 0x00, 0xEA])
    output.write_bytes(rom)


def wav_stats(path: Path) -> tuple[float, int, int]:
    with wave.open(str(path), "rb") as w:
        frames = w.getnframes()
        rate = w.getframerate()
        data = w.readframes(frames)
    vals = struct.unpack("<" + "h" * (len(data) // 2), data) if data else []
    peak = max((abs(v) for v in vals), default=0)
    nonzero = sum(1 for v in vals if v)
    return frames / rate if rate else 0.0, peak, nonzero


def run(cmd: list[str], log: Path, env: dict[str, str]) -> None:
    with log.open("w", encoding="utf-8") as f:
        subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, check=True, env=env)


def read_sequence_rows(audio_dir: Path) -> list[dict[str, str]]:
    with (audio_dir / "sfx_sequences.csv").open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio-dir", type=Path, default=Path("out/audio"))
    ap.add_argument("--rom", type=Path, default=Path("original.smc"))
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=194)
    ap.add_argument("--frames", type=int, default=300)
    ap.add_argument("--keep-mkv", action="store_true")
    args = ap.parse_args()

    if not CORE.exists():
        raise SystemExit(f"missing RetroArch Snes9x core: {CORE}")
    if not shutil.which("retroarch") or not shutil.which("ffmpeg") or not shutil.which("xvfb-run"):
        raise SystemExit("retroarch, ffmpeg, and xvfb-run are required")

    audio_dir = args.audio_dir
    wav_dir = audio_dir / "wav"
    tmp_dir = audio_dir / "record_tmp"
    log_dir = audio_dir / "record_logs"
    wav_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    config = tmp_dir / "retroarch_record.cfg"
    config.write_text(RA_CONFIG, encoding="utf-8")

    original = args.rom.read_bytes()
    seq_rows = {int(r["sequence_id"]): r for r in read_sequence_rows(audio_dir)}
    manifest: list[dict[str, object]] = []
    env = os.environ.copy()
    env["SDL_AUDIODRIVER"] = "dummy"

    for sfx_id in range(args.start, args.end + 1):
        rom_path = tmp_dir / f"sfx_{sfx_id:03d}.smc"
        mkv_path = tmp_dir / f"sfx_{sfx_id:03d}.mkv"
        wav_path = wav_dir / f"sfx_seq_{sfx_id:03d}.wav"
        patch_rom(original, sfx_id, rom_path)
        run(
            [
                "xvfb-run", "-a", "retroarch",
                "-c", str(config),
                "-L", str(CORE),
                "--max-frames", str(args.frames),
                "--record", str(mkv_path),
                str(rom_path),
            ],
            log_dir / f"retroarch_{sfx_id:03d}.log",
            env,
        )
        run(
            [
                "ffmpeg", "-y", "-i", str(mkv_path),
                "-vn", "-acodec", "pcm_s16le", str(wav_path),
            ],
            log_dir / f"ffmpeg_{sfx_id:03d}.log",
            env,
        )
        if not args.keep_mkv:
            mkv_path.unlink(missing_ok=True)
            rom_path.unlink(missing_ok=True)
        seconds, peak, nonzero = wav_stats(wav_path)
        seq = seq_rows.get(sfx_id, {})
        manifest.append(
            {
                "id": sfx_id,
                "name": f"SFX {sfx_id:03d}",
                "wav": f"wav/sfx_seq_{sfx_id:03d}.wav",
                "sequence_lorom": seq.get("lorom", ""),
                "sequence_bytes": int(seq.get("length", 0) or 0),
                "duration_seconds": round(seconds, 3),
                "peak": peak,
                "nonzero_samples": nonzero,
                "source": "retroarch-snes9x-game-spc-driver",
            }
        )
        print(f"{sfx_id:03d}: {seconds:.2f}s peak={peak} nonzero={nonzero}")

    manifest_path = audio_dir / "wav_manifest.json"
    existing: list[dict[str, object]] = []
    if manifest_path.exists() and args.start > 0:
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        by_id = {int(item["id"]): item for item in existing}
        for item in manifest:
            by_id[int(item["id"])] = item
        manifest = [by_id[i] for i in sorted(by_id)]
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (audio_dir / "wav_manifest.js").write_text(
        "window.SFX_MANIFEST = " + json.dumps(manifest, ensure_ascii=False, indent=2) + ";\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
