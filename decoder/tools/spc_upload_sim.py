"""Reconstruct the SPC700 ARAM image by faithfully simulating the boot
APU block-uploader found at $00:B9C8 (source pointer $00:BA3F).

Block stream format (derived from the 65816 disassembly):
  repeated: [size:2 LE][dest:2 LE][size bytes of data]
  a block with size==0 terminates; its dest is the SPC700 entry (exec) addr.

This is pure ROM-derived: no memory/branch assumptions.
"""
from __future__ import annotations

import sys
from romlib import load_rom

STREAM_FILE_OFF = 0x3A3F  # = $00:BA3F, value loaded into DP $0D by $00:B74F


def rebuild_aram(rom: bytes, stream_off: int = STREAM_FILE_OFF):
    aram = bytearray(0x10000)
    blocks = []
    off = stream_off
    entry = None
    while True:
        size = rom[off] | (rom[off + 1] << 8)
        dest = rom[off + 2] | (rom[off + 3] << 8)
        off += 4
        if size == 0:
            entry = dest
            break
        aram[dest:dest + size] = rom[off:off + size]
        blocks.append((dest, size))
        off += size
        if off > len(rom):
            raise RuntimeError("ran off end of ROM; bad block stream")
    return aram, entry, blocks, off


if __name__ == "__main__":
    rom = load_rom()
    aram, entry, blocks, end = rebuild_aram(rom)
    print(f"stream 0x{STREAM_FILE_OFF:06X}..0x{end:06X}  ({end-STREAM_FILE_OFF} bytes)")
    print(f"entry (exec) = ARAM 0x{entry:04X}")
    for dest, size in blocks:
        tail = bytes(aram[dest:dest+16])
        printable = "".join(chr(c) if 32 <= c < 127 else "." for c in tail)
        print(f"  block -> ARAM 0x{dest:04X}  size=0x{size:04X} ({size:5})  [{printable}]")
    out = "out/audio/rom_music"
    import os
    os.makedirs(out, exist_ok=True)
    with open(f"{out}/aram_driver_boot.bin", "wb") as f:
        f.write(aram)
    print(f"wrote {out}/aram_driver_boot.bin (0x10000)")
