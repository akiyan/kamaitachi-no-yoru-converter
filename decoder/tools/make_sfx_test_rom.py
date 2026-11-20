"""Create a temporary ROM that boots straight into one Kamaitachi SFX ID."""
from __future__ import annotations

import argparse
from pathlib import Path


CODE_FILE_OFFSET = 0x006B80  # $00:EB80, inside a long FF-filled area.
RESET_VECTOR_FILE_OFFSET = 0x007FFC


def build_code(sfx_id: int, wrapper: int) -> bytes:
    if not 0 <= sfx_id <= 0xFF:
        raise ValueError("sfx_id must fit in one byte")
    if wrapper == 0xB590:
        play = bytes([
            0xE2, 0x30,             # SEP #$30
            0xA9, sfx_id,           # LDA #id
            0x85, 0x00,             # STA $00
            0xA9, 0x80,             # LDA #$80 (nonblocking flag used by wrapper)
            0x85, 0x01,             # STA $01
            0x22, 0x90, 0xB5, 0x00, # JSL $00B590
        ])
    else:
        lo = wrapper & 0xFF
        hi = (wrapper >> 8) & 0xFF
        play = bytes([
            0xE2, 0x30,             # SEP #$30
            0xA9, sfx_id,           # LDA #id
            0x22, lo, hi, 0x00,     # JSL wrapper
        ])

    return bytes([
        0x18,                       # CLC
        0xFB,                       # XCE
        0x78,                       # SEI
        0xC2, 0x30,                 # REP #$30
        0xA9, 0xA8, 0x0C,           # LDA #$0CA8
        0x1B,                       # TCS
        0xA9, 0x00, 0x00,           # LDA #$0000
        0x5B,                       # TCD
        0xE2, 0x20,                 # SEP #$20
        0xA9, 0x8F,                 # LDA #$8F
        0x8D, 0x00, 0x21,           # STA $2100
        0x9C, 0x00, 0x42,           # STZ $4200
        0x9C, 0x0C, 0x42,           # STZ $420C
        0x22, 0x34, 0xB7, 0x00,     # JSL $00B734, init/load SPC driver
    ]) + play + bytes([
        0xC2, 0x30,                 # loop: REP #$30
        0x20, 0x77, 0xE1,           # JSR $E177, process sound queue
        0x80, 0xF9,                 # BRA loop
    ])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sfx_id", type=lambda s: int(s, 0))
    ap.add_argument("output", type=Path)
    ap.add_argument("--wrapper", type=lambda s: int(s, 0), default=0xB858)
    ap.add_argument(
        "--hook-after-game-init",
        action="store_true",
        help="let the original reset path run, then hook after $00:B526 sound init",
    )
    ap.add_argument("--rom", type=Path, default=Path("original.smc"))
    args = ap.parse_args()

    rom = bytearray(args.rom.read_bytes())
    if args.hook_after_game_init:
        lo = args.wrapper & 0xFF
        hi = (args.wrapper >> 8) & 0xFF
        code = bytes([
            0xE2, 0x30,             # SEP #$30
            0xA9, args.sfx_id,      # LDA #id
            0x22, lo, hi, 0x00,     # JSL wrapper
            0xC2, 0x30,             # loop: REP #$30
            0x20, 0x77, 0xE1,       # JSR $E177
            0x80, 0xF9,             # BRA loop
        ])
        rom[CODE_FILE_OFFSET:CODE_FILE_OFFSET + len(code)] = code
        # $00:B52A is immediately after the original JSL $00B734 sound init.
        rom[0x00352A:0x00352F] = bytes([0x5C, 0x80, 0xEB, 0x00, 0xEA])
    else:
        code = build_code(args.sfx_id, args.wrapper)
        rom[CODE_FILE_OFFSET:CODE_FILE_OFFSET + len(code)] = code
        rom[RESET_VECTOR_FILE_OFFSET:RESET_VECTOR_FILE_OFFSET + 2] = bytes([0x80, 0xEB])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(rom)
    print(f"wrote {args.output} with SFX {args.sfx_id} wrapper ${args.wrapper:04X}")


if __name__ == "__main__":
    main()
