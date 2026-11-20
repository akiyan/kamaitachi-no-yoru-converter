"""Update the SFX WAV player manifest with labels, BGM overrides, and waveforms."""
from __future__ import annotations

import argparse
import json
import wave
from pathlib import Path

import audioop

from romlib import load_rom, lorom_to_file


BGM_IDS = {0, 11}
BBCB_LOROM = 0x01BBCB
BBCB_SCRIPT_ID_LIMIT = 0x0200


def wav_info(path: Path) -> tuple[int, int, int]:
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
    peaks: list[int] = []
    peak_all = 1
    for i in range(bins):
        start = (frame_count * i) // bins
        end = (frame_count * (i + 1)) // bins
        chunk = frames[start * frame_bytes:end * frame_bytes]
        peak = audioop.max(chunk, sample_width) if chunk else 0
        peaks.append(peak)
        peak_all = max(peak_all, peak)
    return [round((peak / peak_all) * 255) for peak in peaks]


def build_scenario_id_map() -> dict[int, list[int]]:
    """Map recorded/player IDs back to script-side SFX IDs.

    Scenario output preserves the script argument. Playback goes through the
    $01:BBCB conversion table before the sound queue sees the effective ID.
    Keep the direct player ID as an alias too because older notes used it.
    """
    rom = load_rom()
    base = lorom_to_file(BBCB_LOROM)
    reverse: dict[int, list[int]] = {}
    for script_id in range(BBCB_SCRIPT_ID_LIMIT):
        off = base + script_id * 2
        if off + 1 >= len(rom):
            break
        target = (rom[off] | (rom[off + 1] << 8)) & 0x7FFF
        reverse.setdefault(target, []).append(script_id)
    return reverse


def fmt4(value: int) -> str:
    return f"{value:04X}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio-dir", type=Path, default=Path("out/audio"))
    ap.add_argument("--manifest", type=Path, default=Path("out/audio/wav_trimmed_manifest.json"))
    ap.add_argument("--bgm-manifest", type=Path, default=Path("out/audio/sfx_bgm_full_manifest.json"))
    ap.add_argument("--lifetime-manifest", type=Path,
                    default=Path("docs/scenario/disasm/audio_lifetime_manifest_v000.json"))
    args = ap.parse_args()

    audio_dir = args.audio_dir
    items = json.loads(args.manifest.read_text(encoding="utf-8"))
    bgm_rows = {}
    if args.bgm_manifest.exists():
        bgm_rows = {int(row["id"]): row for row in json.loads(args.bgm_manifest.read_text(encoding="utf-8"))}
    scenario_id_map = build_scenario_id_map()
    lifetime_rows = {}
    if args.lifetime_manifest.exists():
        lifetime_data = json.loads(args.lifetime_manifest.read_text(encoding="utf-8"))
        lifetime_rows = {
            int(row["sequence_record_id"][1:], 16): row
            for row in lifetime_data["sequence_records"]
        }

    for item in items:
        sid = int(item["id"])
        if sid in BGM_IDS:
            aliases = {sid}
            display_sid = sid
        else:
            aliases = {sid}
            mapped = [value for value in scenario_id_map.get(sid, []) if value < 0x10000]
            aliases.update(mapped)
            # Empirical scenario/player cross-checks in the extracted text use
            # the next displayed script ID for converted high-range car/phone
            # effects (for example scenario [SFX 0095] is the player row
            # recorded as 0x7E). Keep the table value as an alias, but prefer
            # the scenario-facing label.
            if mapped and sid not in mapped:
                aliases.update(value + 1 for value in mapped if value + 1 < 0x10000)
                display_sid = min(value + 1 for value in mapped if value + 1 < 0x10000)
            else:
                display_sid = sid

        scenario_labels = sorted(fmt4(value) for value in aliases)
        item["scenario_id"] = display_sid
        item["scenario_label"] = fmt4(display_sid)
        item["scenario_aliases"] = scenario_labels
        item["internal_hex_label"] = f"{sid:03X}"
        item["internal_decimal_label"] = f"{sid:03d}"
        item["decimal_label"] = f"{display_sid:03d}"
        item["hex_label"] = fmt4(display_sid)
        item["name"] = f"SFX {fmt4(display_sid)}"
        item["decimal_name"] = f"SFX {sid:03d}"
        item["kind"] = "SFX"
        item["annotation"] = ""
        if sid in lifetime_rows:
            lifetime = lifetime_rows[sid]
            item["playback_lifetime"] = {
                "classification": lifetime["classification"],
                "naturally_ended": lifetime["naturally_ended"],
                "lifetime_seconds": lifetime["lifetime_seconds"],
                "quick_natural_end": lifetime["quick_natural_end"],
                "description_ja": lifetime["description_ja"],
                "observation_seconds": lifetime["observation_seconds"],
            }

        if sid in BGM_IDS and sid in bgm_rows:
            row = bgm_rows[sid]
            wav_path = audio_dir / row["wav"]
            rate, channels, frames = wav_info(wav_path)
            seconds = frames / rate if rate else 0.0
            item["kind"] = "BGM"
            item["annotation"] = "BGM / looping, one-loop full WAV"
            item["bgm"] = {
                "loop_ticks": row["loop_ticks"],
                "tempo": row["tempo"],
                "loop_seconds": row["loop_seconds"],
                "source_capture": row.get("source_capture", ""),
            }
            item["wav"] = row["wav"]
            item["duration_seconds"] = round(seconds, 3)
            item["sample_rate"] = rate
            item["channels"] = channels
            item["waveform"] = {
                "thumb": waveform(wav_path, 96),
                "detail": waveform(wav_path, 768),
            }
            item["modes"] = {
                "13k3": {
                    "label": "13.3kHz",
                    "wav": row["wav_13k3"],
                    "sample_rate": 13300,
                },
                "original": {
                    "label": "44.1kHz",
                    "wav": row["wav"],
                    "sample_rate": rate,
                },
            }
            item["default_mode"] = "13k3"

    args.manifest.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (audio_dir / "wav_manifest.js").write_text(
        "window.SFX_MANIFEST = " + json.dumps(items, ensure_ascii=False, indent=2) + ";\n",
        encoding="utf-8",
    )
    print(f"updated {len(items)} manifest rows")


if __name__ == "__main__":
    main()
