"""Create a temporary ROM that plays a sequence then applies a control ID."""
from __future__ import annotations

import argparse
from pathlib import Path


CODE_FILE_OFFSET = 0x006B80          # $00:EB80, FF-filled free area
POST_SOUND_INIT_HOOK = 0x00352A      # immediately after JSL $00:B734


def build_code(sequence_id: int, control_id: int, delay_passes: int,
               delay_iterations: int = 2, prefix_control_id: int | None = None,
               between_iterations: int = 13,
               initial_control_id: int = 0,
               clear_tracked_sound: bool = False) -> bytes:
    if not 0 <= sequence_id <= 0xFF or not 0 <= control_id <= 0xFF:
        raise ValueError("sequence and control IDs must fit in one byte")
    if not 1 <= delay_passes <= 0xFFFF:
        raise ValueError("delay_passes must be 1..65535")
    if not 1 <= delay_iterations <= 0xFFFF:
        raise ValueError("delay_iterations must be 1..65535")
    if prefix_control_id is not None and not 0 <= prefix_control_id <= 0xFF:
        raise ValueError("prefix control ID must fit in one byte")
    if not 0 <= initial_control_id <= 0x7F:
        raise ValueError("initial control ID must fit in seven bits")
    if not 1 <= between_iterations <= 0xFFFF:
        raise ValueError("between_iterations must be 1..65535")
    delay_lo, delay_hi = delay_passes & 0xFF, delay_passes >> 8
    iter_lo, iter_hi = delay_iterations & 0xFF, delay_iterations >> 8
    code = bytearray([
        0xE2, 0x30,                         # SEP #$30
    ])
    if clear_tracked_sound:
        code.extend([
            0xA9, 0xFF,                     # avoid record $00 being mistaken for
            0x8F, 0xAC, 0x1E, 0x00,         # the initially tracked CPU sound
        ])
    code.extend([
        0xA9, sequence_id, 0x85, 0x00,      # DP $00 = sequence record
        0xA9, 0x80 | initial_control_id, 0x85, 0x01,
                                               # DP $01 = nonblocking | initial control
        0x22, 0x90, 0xB5, 0x00,             # JSL $00:B590 (CPU command $04)
        0xC2, 0x30,                         # REP #$30
        0xA0, delay_lo, delay_hi,            # LDY #delay_passes
        # delay_outer:
        0xA2, iter_lo, iter_hi,             # LDX #delay_iterations
        # delay_inner: process the real sound queue while time passes
        0xDA,                               # PHX (consumer clobbers X/Y)
        0x5A,                               # PHY
        0x20, 0x77, 0xE1,                   # JSR $E177
        0x7A,                               # PLY
        0xFA,                               # PLX
        0xCA,                               # DEX
        0xD0, 0xF6,                         # BNE delay_inner
        0x88,                               # DEY
        0xD0, 0xF0,                         # BNE delay_outer
    ])
    def append_control(value: int) -> None:
        code.extend([
            0xE2, 0x30,                     # SEP #$30
            0xA9, sequence_id, 0x85, 0x00,
            0xA9, value, 0x85, 0x02,
            0x22, 0x4E, 0xB6, 0x00,         # JSL $00:B64E
        ])

    if prefix_control_id is not None:
        append_control(prefix_control_id)
        gap_lo, gap_hi = between_iterations & 0xFF, between_iterations >> 8
        code.extend([
            0xC2, 0x30,
            0x20, 0x77, 0xE1,               # deliver prefix command
            0xA0, gap_lo, gap_hi,           # LDY #spin passes
            0xA2, 0xFF, 0xFF,               # spin_outer: LDX #$FFFF
            0xCA, 0xD0, 0xFD,               # spin_inner: DEX; BNE
            0x88, 0xD0, 0xF7,               # DEY; BNE spin_outer
        ])
    append_control(control_id)
    code.extend([
        0xC2, 0x30,                         # REP #$30
        0x20, 0x77, 0xE1,                   # service_forever: JSR $E177
        0x80, 0xFB,                         # BRA service_forever
    ])
    return bytes(code)


def patch_rom(original: bytes, sequence_id: int, control_id: int,
              delay_passes: int, delay_iterations: int = 2,
              prefix_control_id: int | None = None,
              between_iterations: int = 13,
              initial_control_id: int = 0,
              clear_tracked_sound: bool = False) -> bytes:
    rom = bytearray(original)
    code = build_code(sequence_id, control_id, delay_passes, delay_iterations,
                      prefix_control_id, between_iterations, initial_control_id,
                      clear_tracked_sound)
    rom[CODE_FILE_OFFSET:CODE_FILE_OFFSET + len(code)] = code
    rom[POST_SOUND_INIT_HOOK:POST_SOUND_INIT_HOOK + 5] = bytes(
        [0x5C, 0x80, 0xEB, 0x00, 0xEA]      # JML $00:EB80; NOP
    )
    return bytes(rom)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("sequence_id", type=lambda value: int(value, 0))
    parser.add_argument("control_id", type=lambda value: int(value, 0))
    parser.add_argument("output", type=Path)
    parser.add_argument("--delay-passes", type=int, default=1)
    parser.add_argument("--delay-iterations", type=int, default=2)
    parser.add_argument("--prefix-control", type=lambda value: int(value, 0))
    parser.add_argument("--between-iterations", type=int, default=13)
    parser.add_argument("--initial-control", type=lambda value: int(value, 0),
                        default=0)
    parser.add_argument("--rom", type=Path, default=Path("original.smc"))
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(patch_rom(
        args.rom.read_bytes(), args.sequence_id, args.control_id,
        args.delay_passes, args.delay_iterations, args.prefix_control,
        args.between_iterations, args.initial_control
    ))
    print(args.output)


if __name__ == "__main__":
    main()
