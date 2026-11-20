"""Dump Kamaitachi no Yoru Huffman script tokens.

Current scope is structural dumping: values are printed as 16-bit token IDs.
Character-to-Unicode mapping is intentionally separate because Kamaitachi's font
table still needs to be recovered from the font renderer/data.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass

from romlib import load_rom, lorom_to_file


TREE_BANK = 0x01
RIGHT_TREE_ADDR = 0x8B6E
LEFT_TREE_ADDR = 0x9952
ROOT_OFFSET = 0x0DE2

CONTROL_NAMES = {
    0x1000: "PARAGRAPH_SYNC",
    0x1001: "NOP01",
    0x1002: "NOP02",
    0x100F: "JMP",
    0x1010: "JMP.cc0", 0x1011: "JMP.cc1", 0x1012: "JMP.cc2", 0x1013: "JMP.cc3",
    0x1015: "PALETTE_BLUE_REUSE",
    0x1016: "NOP16",
    0x1019: "CURSOR_X",
    0x101A: "CURSOR_Y",
    0x1024: "CODE24",
    0x1025: "CLEAR",
    0x1027: "BACKGROUND_TRANSITION",
    0x1031: "GFX_LOAD", 0x1032: "GFX_LOAD_PLUS_100", 0x1033: "GFX_LOAD_PLUS_200",
    0x1034: "GFX_FREE", 0x1035: "GFX_FREE_PLUS_100", 0x1036: "GFX_FREE_PLUS_200",
    0x103C: "PALETTE_BLUE", 0x103D: "PALETTE_GREEN", 0x103E: "PALETTE_RED",
    0x103F: "PALETTE_MORPH",
    0x1040: "SOUND_CONTROL", 0x1041: "SOUND_PLAY", 0x1042: "SOUND_STOP",
    0x1043: "SOUND_FADE_IN", 0x1044: "SOUND_FADE_OUT_STOP",
    0x1047: "SOUND_CONTROL", 0x1048: "SOUND_PLAY_CONTROL",
    0x1049: "SOUND_VOLUME_PAN_TRACK", 0x104A: "SOUND_VOLUME_PAN",
    0x1058: "CTRL58",
    0x1059: "CTRL59",
    0x105B: "CTRL5B",
    0x1060: "CTRL60",
}


@dataclass
class HuffmanReader:
    rom: bytes
    bank: int
    addr: int
    bitbuf: int = 0

    def __post_init__(self) -> None:
        self.right_base = lorom_to_file((TREE_BANK << 16) | RIGHT_TREE_ADDR)
        self.left_base = lorom_to_file((TREE_BANK << 16) | LEFT_TREE_ADDR)

    def rd16_file(self, off: int) -> int:
        return self.rom[off] | (self.rom[off + 1] << 8)

    def rd16_lorom(self, bank: int, addr: int) -> int:
        return self.rd16_file(lorom_to_file((bank << 16) | addr))

    def inc_script_ptr_word(self) -> None:
        self.addr = (self.addr + 2) & 0xFFFF
        if self.addr < 0x8000:
            self.addr = 0x8000
            self.bank = (self.bank + 1) & 0xFF

    def next_bit(self) -> int:
        carry = self.bitbuf & 1
        self.bitbuf >>= 1
        if self.bitbuf == 0:
            word = self.rd16_lorom(self.bank, self.addr)
            self.inc_script_ptr_word()
            carry = word & 1
            # The game rotates in a sentinel bit so zero means "reload".
            self.bitbuf = (word >> 1) | 0x8000
        return carry

    def read_token(self) -> tuple[int, int]:
        node_offset = ROOT_OFFSET
        bit_count = 0
        while True:
            bit = self.next_bit()
            base = self.right_base if bit else self.left_base
            value = self.rd16_file(base + node_offset)
            bit_count += 1
            if value & 0x8000:
                return value & 0x7FFF, bit_count
            node_offset = value
            if bit_count > 64:
                raise RuntimeError("Huffman traversal exceeded 64 bits")


def parse_lorom(s: str) -> tuple[int, int]:
    s = s.strip().replace("$", "")
    if ":" not in s:
        raise argparse.ArgumentTypeError("address must be LoROM form $BB:AAAA")
    bank_s, addr_s = s.split(":", 1)
    bank = int(bank_s, 16)
    addr = int(addr_s, 16)
    if addr < 0x8000:
        raise argparse.ArgumentTypeError("LoROM address low word must be >= $8000")
    return bank, addr


def fmt_token(value: int) -> str:
    name = CONTROL_NAMES.get(value)
    if name:
        return f"{value:04X}<{name}>"
    if value >= 0x1000:
        return f"{value:04X}<CTRL?>"
    return f"{value:04X}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("start", type=parse_lorom, help="LoROM script start, e.g. $0E:8000")
    ap.add_argument("-n", "--count", type=int, default=256)
    ap.add_argument("--bitbuf", type=lambda x: int(x, 0), default=0)
    args = ap.parse_args()

    bank, addr = args.start
    reader = HuffmanReader(load_rom(), bank, addr, args.bitbuf)
    for i in range(args.count):
        value, bits = reader.read_token()
        print(
            f"{i:04d} {fmt_token(value):28} bits={bits:02d} "
            f"next=${reader.bank:02X}:{reader.addr:04X} bitbuf={reader.bitbuf:04X}"
        )


if __name__ == "__main__":
    main()
