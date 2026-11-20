"""Extract Kamaitachi no Yoru sound-effect sequence data.

The game does not store effects as standalone WAV files. Script SFX commands
queue an effect ID, the main CPU resolves that ID through the table at $00:DE16,
then streams variable-length sequence records from $23:82EC to the SPC driver.

This tool dumps those sequence records and the ID table exactly as referenced by
the ROM. The larger BRR/sample data block is also copied as raw source data.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from romlib import file_to_lorom, load_rom, lorom_to_file


SFX_ID_TABLE = lorom_to_file(0x00DE16)
SFX_SEQUENCE_BASE_LOROM = 0x2382EC
SFX_SEQUENCE_BASE = lorom_to_file(SFX_SEQUENCE_BASE_LOROM)
SFX_ID_COUNT = 195
SOUND_BLOCK_START = 0x240000
SOUND_BLOCK_END = 0x2F0000
SOUND_DIRECTORY_START = 0x2F0000


def fmt_lorom(file_off: int) -> str:
    addr = file_to_lorom(file_off)
    return f"${addr >> 16:02X}:{addr & 0xFFFF:04X}"


def parse_id_table(rom: bytes) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    rel = 0
    for effect_id in range(SFX_ID_COUNT):
        off = SFX_ID_TABLE + rel
        length = rom[off + 2]
        total = length + 2
        data = rom[off:off + total]
        if length < 1 or total < 3:
            raise ValueError(f"invalid SFX ID table entry {effect_id} at {off:06X}")
        rows.append(
            {
                "effect_id": effect_id,
                "file_offset": off,
                "lorom": fmt_lorom(off),
                "relative_offset": rel,
                "length_byte": length,
                "total_bytes": total,
                "raw_hex": data.hex(" "),
            }
        )
        rel += total
    return rows


def parse_sequences(rom: bytes) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    off = SFX_SEQUENCE_BASE
    seq_id = 0
    while True:
        length = rom[off] | (rom[off + 1] << 8)
        if length == 0xFFFF:
            break
        if length == 0 or length > 0x4000:
            raise ValueError(f"unexpected SFX sequence length {length:04X} at {off:06X}")
        data_start = off + 2
        data_end = data_start + length
        if data_end > len(rom):
            raise ValueError(f"SFX sequence {seq_id} runs past EOF")
        rows.append(
            {
                "sequence_id": seq_id,
                "file_offset": off,
                "lorom": fmt_lorom(off),
                "length": length,
                "data_start": data_start,
                "data_end": data_end,
                "head_hex": rom[data_start:data_start + min(32, length)].hex(" "),
            }
        )
        off = data_end
        seq_id += 1
    return rows


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--output", type=Path, default=Path("out/audio"))
    args = ap.parse_args()

    rom = load_rom()
    out = args.output
    seq_dir = out / "sfx_sequences"
    out.mkdir(parents=True, exist_ok=True)
    seq_dir.mkdir(parents=True, exist_ok=True)

    id_rows = parse_id_table(rom)
    seq_rows = parse_sequences(rom)

    for row in seq_rows:
        seq_id = int(row["sequence_id"])
        start = int(row["data_start"])
        end = int(row["data_end"])
        (seq_dir / f"sfx_seq_{seq_id:03d}.bin").write_bytes(rom[start:end])

    write_csv(out / "sfx_id_table.csv", id_rows)
    write_csv(out / "sfx_sequences.csv", seq_rows)
    (out / "sfx_id_table.json").write_text(
        json.dumps(id_rows, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out / "sfx_sequences.json").write_text(
        json.dumps(seq_rows, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    (out / "sound_data_240000_2EFFFF.bin").write_bytes(
        rom[SOUND_BLOCK_START:SOUND_BLOCK_END]
    )
    (out / "sound_directory_2F0000.bin").write_bytes(
        rom[SOUND_DIRECTORY_START:]
    )

    summary = {
        "sfx_id_table_start_file": f"0x{SFX_ID_TABLE:06X}",
        "sfx_id_table_start_lorom": fmt_lorom(SFX_ID_TABLE),
        "sfx_id_count": len(id_rows),
        "sfx_sequence_base_file": f"0x{SFX_SEQUENCE_BASE:06X}",
        "sfx_sequence_base_lorom": fmt_lorom(SFX_SEQUENCE_BASE),
        "sfx_sequence_count": len(seq_rows),
        "sfx_sequence_end_file": f"0x{int(seq_rows[-1]['data_end']):06X}",
        "sfx_sequence_end_lorom": fmt_lorom(int(seq_rows[-1]["data_end"])),
        "sound_data_block_file_range": "0x240000-0x2EFFFF",
        "sound_data_block_bytes": SOUND_BLOCK_END - SOUND_BLOCK_START,
        "sound_directory_file_start": "0x2F0000",
        "note": "Sequence files are SPC-driver command data, not decoded PCM audio.",
    }
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"wrote {len(seq_rows)} SFX sequences to {seq_dir}")
    print(f"wrote {len(id_rows)} SFX ID table entries")
    print(f"copied raw sound block 0x240000-0x2EFFFF to {out}")


if __name__ == "__main__":
    main()
