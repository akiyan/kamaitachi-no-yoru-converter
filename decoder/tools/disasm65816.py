"""Small 65816 disassembler for local ROM analysis.

This is intentionally lightweight: it decodes enough opcodes and operand
formats to inspect suspected routines. It linearly tracks REP/SEP changes to
M/X flags, which is good enough when starting at a real routine entry.
"""
from __future__ import annotations

import sys
from romlib import file_to_lorom, load_rom, lorom_to_file


OP = {
    0x00: ("BRK", "imm8"), 0x01: ("ORA", "dp_xind"), 0x02: ("COP", "imm8"),
    0x03: ("ORA", "sr"), 0x04: ("TSB", "dp"), 0x05: ("ORA", "dp"),
    0x06: ("ASL", "dp"), 0x07: ("ORA", "dp_indl"), 0x08: ("PHP", "imp"),
    0x09: ("ORA", "imm16"), 0x0A: ("ASL", "acc"), 0x0B: ("PHD", "imp"),
    0x0C: ("TSB", "abs"), 0x0D: ("ORA", "abs"), 0x0E: ("ASL", "abs"),
    0x0F: ("ORA", "long"), 0x10: ("BPL", "rel8"), 0x11: ("ORA", "dp_indy"),
    0x12: ("ORA", "dp_ind"), 0x13: ("ORA", "sr_indy"), 0x14: ("TRB", "dp"),
    0x15: ("ORA", "dpx"), 0x16: ("ASL", "dpx"), 0x17: ("ORA", "dp_indly"),
    0x18: ("CLC", "imp"), 0x19: ("ORA", "absy"), 0x1A: ("INC", "acc"),
    0x1B: ("TCS", "imp"), 0x1C: ("TRB", "abs"), 0x1D: ("ORA", "absx"),
    0x1E: ("ASL", "absx"), 0x1F: ("ORA", "longx"), 0x20: ("JSR", "abs"),
    0x21: ("AND", "dp_xind"), 0x22: ("JSL", "long"), 0x23: ("AND", "sr"),
    0x24: ("BIT", "dp"), 0x25: ("AND", "dp"), 0x26: ("ROL", "dp"),
    0x27: ("AND", "dp_indl"), 0x28: ("PLP", "imp"), 0x29: ("AND", "imm16"),
    0x2A: ("ROL", "acc"), 0x2B: ("PLD", "imp"), 0x2C: ("BIT", "abs"),
    0x2D: ("AND", "abs"), 0x2E: ("ROL", "abs"), 0x2F: ("AND", "long"),
    0x30: ("BMI", "rel8"), 0x31: ("AND", "dp_indy"), 0x32: ("AND", "dp_ind"),
    0x34: ("BIT", "dpx"), 0x35: ("AND", "dpx"), 0x36: ("ROL", "dpx"),
    0x38: ("SEC", "imp"), 0x39: ("AND", "absy"), 0x3A: ("DEC", "acc"),
    0x3B: ("TSC", "imp"), 0x3C: ("BIT", "absx"), 0x3D: ("AND", "absx"),
    0x3E: ("ROL", "absx"), 0x3F: ("AND", "longx"), 0x40: ("RTI", "imp"),
    0x42: ("WDM", "imm8"), 0x43: ("EOR", "sr"), 0x44: ("MVP", "move"),
    0x45: ("EOR", "dp"), 0x46: ("LSR", "dp"), 0x47: ("EOR", "dp_indl"),
    0x48: ("PHA", "imp"), 0x49: ("EOR", "imm16"), 0x4A: ("LSR", "acc"),
    0x4B: ("PHK", "imp"), 0x4C: ("JMP", "abs"), 0x4D: ("EOR", "abs"),
    0x4E: ("LSR", "abs"), 0x4F: ("EOR", "long"), 0x50: ("BVC", "rel8"),
    0x51: ("EOR", "dp_indy"), 0x52: ("EOR", "dp_ind"), 0x54: ("MVN", "move"),
    0x55: ("EOR", "dpx"), 0x56: ("LSR", "dpx"), 0x58: ("CLI", "imp"),
    0x59: ("EOR", "absy"), 0x5A: ("PHY", "imp"), 0x5B: ("TCD", "imp"),
    0x5C: ("JML", "long"), 0x5D: ("EOR", "absx"), 0x5E: ("LSR", "absx"),
    0x5F: ("EOR", "longx"), 0x60: ("RTS", "imp"), 0x62: ("PER", "rel16"),
    0x64: ("STZ", "dp"), 0x65: ("ADC", "dp"), 0x66: ("ROR", "dp"),
    0x68: ("PLA", "imp"), 0x69: ("ADC", "imm16"), 0x6A: ("ROR", "acc"),
    0x6B: ("RTL", "imp"), 0x6C: ("JMP", "abs_ind"), 0x6D: ("ADC", "abs"),
    0x6E: ("ROR", "abs"), 0x70: ("BVS", "rel8"), 0x72: ("ADC", "dp_ind"),
    0x74: ("STZ", "dpx"), 0x75: ("ADC", "dpx"), 0x76: ("ROR", "dpx"),
    0x78: ("SEI", "imp"), 0x79: ("ADC", "absy"), 0x7A: ("PLY", "imp"),
    0x7B: ("TDC", "imp"), 0x7C: ("JMP", "absx_ind"), 0x7D: ("ADC", "absx"),
    0x7E: ("ROR", "absx"), 0x80: ("BRA", "rel8"), 0x81: ("STA", "dp_xind"),
    0x82: ("BRL", "rel16"), 0x83: ("STA", "sr"), 0x84: ("STY", "dp"),
    0x85: ("STA", "dp"), 0x86: ("STX", "dp"), 0x87: ("STA", "dp_indl"),
    0x88: ("DEY", "imp"), 0x89: ("BIT", "imm16"), 0x8A: ("TXA", "imp"),
    0x8B: ("PHB", "imp"), 0x8C: ("STY", "abs"), 0x8D: ("STA", "abs"),
    0x8E: ("STX", "abs"), 0x8F: ("STA", "long"), 0x90: ("BCC", "rel8"),
    0x91: ("STA", "dp_indy"), 0x92: ("STA", "dp_ind"), 0x94: ("STY", "dpx"),
    0x95: ("STA", "dpx"), 0x96: ("STX", "dpy"), 0x97: ("STA", "dp_indly"),
    0x98: ("TYA", "imp"), 0x99: ("STA", "absy"), 0x9A: ("TXS", "imp"),
    0x9B: ("TXY", "imp"), 0x9C: ("STZ", "abs"), 0x9D: ("STA", "absx"),
    0x9E: ("STZ", "absx"), 0x9F: ("STA", "longx"), 0xA0: ("LDY", "imm16"),
    0xA1: ("LDA", "dp_xind"), 0xA2: ("LDX", "imm16"), 0xA3: ("LDA", "sr"),
    0xA4: ("LDY", "dp"), 0xA5: ("LDA", "dp"), 0xA6: ("LDX", "dp"),
    0xA7: ("LDA", "dp_indl"), 0xA8: ("TAY", "imp"), 0xA9: ("LDA", "imm16"),
    0xAA: ("TAX", "imp"), 0xAB: ("PLB", "imp"), 0xAC: ("LDY", "abs"),
    0xAD: ("LDA", "abs"), 0xAE: ("LDX", "abs"), 0xAF: ("LDA", "long"),
    0xB0: ("BCS", "rel8"), 0xB1: ("LDA", "dp_indy"), 0xB2: ("LDA", "dp_ind"),
    0xB3: ("LDA", "sr_indy"), 0xB4: ("LDY", "dpx"), 0xB5: ("LDA", "dpx"),
    0xB6: ("LDX", "dpy"), 0xB7: ("LDA", "dp_indly"), 0xB8: ("CLV", "imp"),
    0xB9: ("LDA", "absy"), 0xBA: ("TSX", "imp"), 0xBB: ("TYX", "imp"),
    0xBC: ("LDY", "absx"), 0xBD: ("LDA", "absx"), 0xBE: ("LDX", "absy"),
    0xBF: ("LDA", "longx"), 0xC0: ("CPY", "imm16"), 0xC1: ("CMP", "dp_xind"),
    0xC2: ("REP", "imm8"), 0xC3: ("CMP", "sr"), 0xC4: ("CPY", "dp"),
    0xC5: ("CMP", "dp"), 0xC6: ("DEC", "dp"), 0xC8: ("INY", "imp"),
    0xC9: ("CMP", "imm16"), 0xCA: ("DEX", "imp"), 0xCB: ("WAI", "imp"),
    0xCC: ("CPY", "abs"), 0xCD: ("CMP", "abs"), 0xCE: ("DEC", "abs"),
    0xCF: ("CMP", "long"), 0xD0: ("BNE", "rel8"), 0xD2: ("CMP", "dp_ind"),
    0xD4: ("PEI", "dp"), 0xD5: ("CMP", "dpx"), 0xD6: ("DEC", "dpx"),
    0xD8: ("CLD", "imp"), 0xD9: ("CMP", "absy"), 0xDA: ("PHX", "imp"),
    0xDB: ("STP", "imp"), 0xDC: ("JML", "abs_indl"), 0xDD: ("CMP", "absx"),
    0xDE: ("DEC", "absx"), 0xDF: ("CMP", "longx"), 0xE0: ("CPX", "imm16"),
    0xE1: ("SBC", "dp_xind"), 0xE2: ("SEP", "imm8"), 0xE3: ("SBC", "sr"),
    0xE4: ("CPX", "dp"), 0xE5: ("SBC", "dp"), 0xE6: ("INC", "dp"),
    0xE8: ("INX", "imp"), 0xE9: ("SBC", "imm16"), 0xEA: ("NOP", "imp"),
    0xEB: ("XBA", "imp"), 0xEC: ("CPX", "abs"), 0xED: ("SBC", "abs"),
    0xEE: ("INC", "abs"), 0xEF: ("SBC", "long"), 0xF0: ("BEQ", "rel8"),
    0xF2: ("SBC", "dp_ind"), 0xF4: ("PEA", "abs"), 0xF5: ("SBC", "dpx"),
    0xF6: ("INC", "dpx"), 0xF8: ("SED", "imp"), 0xF9: ("SBC", "absy"),
    0xFA: ("PLX", "imp"), 0xFB: ("XCE", "imp"), 0xFC: ("JSR", "absx_ind"),
    0xFD: ("SBC", "absx"), 0xFE: ("INC", "absx"), 0xFF: ("SBC", "longx"),
}

# Opcodes that were absent from the original investigation-only table.  Keep
# this separate so the mapping above remains easy to compare with old output;
# together the two mappings cover all 256 W65C816 opcodes.
OP.update({
    0x33: ("AND", "sr_indy"), 0x37: ("AND", "dp_indly"),
    0x41: ("EOR", "dp_xind"), 0x53: ("EOR", "sr_indy"),
    0x57: ("EOR", "dp_indly"), 0x61: ("ADC", "dp_xind"),
    0x63: ("ADC", "sr"), 0x67: ("ADC", "dp_indl"),
    0x6F: ("ADC", "long"), 0x71: ("ADC", "dp_indy"),
    0x73: ("ADC", "sr_indy"), 0x77: ("ADC", "dp_indly"),
    0x7F: ("ADC", "longx"), 0x93: ("STA", "sr_indy"),
    0xC7: ("CMP", "dp_indl"), 0xD1: ("CMP", "dp_indy"),
    0xD3: ("CMP", "sr_indy"), 0xD7: ("CMP", "dp_indly"),
    0xE7: ("SBC", "dp_indl"), 0xF1: ("SBC", "dp_indy"),
    0xF3: ("SBC", "sr_indy"), 0xF7: ("SBC", "dp_indly"),
})


SIZES = {
    "imp": 1, "acc": 1, "imm8": 2, "dp": 2, "dpx": 2, "dpy": 2,
    "dp_xind": 2, "dp_indy": 2, "dp_ind": 2, "dp_indl": 2, "dp_indly": 2,
    "sr": 2, "sr_indy": 2, "abs": 3, "absx": 3, "absy": 3, "abs_ind": 3,
    "absx_ind": 3, "abs_indl": 3, "imm16": 3, "rel8": 2, "rel16": 3,
    "long": 4, "longx": 4, "move": 3,
}


def word(b: bytes, off: int) -> int:
    return b[off] | (b[off + 1] << 8)


def longv(b: bytes, off: int) -> int:
    return b[off] | (b[off + 1] << 8) | (b[off + 2] << 16)


def fmt_operand(mode: str, rom: bytes, off: int, size: int) -> str:
    if mode in ("imp", "acc"):
        return "A" if mode == "acc" else ""
    if mode == "imm8":
        return f"#$%02X" % rom[off + 1]
    if mode == "imm16":
        return f"#$%04X" % word(rom, off + 1)
    if mode == "dp":
        return f"${rom[off+1]:02X}"
    if mode == "dpx":
        return f"${rom[off+1]:02X},X"
    if mode == "dpy":
        return f"${rom[off+1]:02X},Y"
    if mode == "dp_xind":
        return f"(${rom[off+1]:02X},X)"
    if mode == "dp_indy":
        return f"(${rom[off+1]:02X}),Y"
    if mode == "dp_ind":
        return f"(${rom[off+1]:02X})"
    if mode == "dp_indl":
        return f"[${rom[off+1]:02X}]"
    if mode == "dp_indly":
        return f"[${rom[off+1]:02X}],Y"
    if mode == "sr":
        return f"${rom[off+1]:02X},S"
    if mode == "sr_indy":
        return f"(${rom[off+1]:02X},S),Y"
    if mode == "abs":
        return f"${word(rom, off+1):04X}"
    if mode == "absx":
        return f"${word(rom, off+1):04X},X"
    if mode == "absy":
        return f"${word(rom, off+1):04X},Y"
    if mode == "abs_ind":
        return f"(${word(rom, off+1):04X})"
    if mode == "absx_ind":
        return f"(${word(rom, off+1):04X},X)"
    if mode == "abs_indl":
        return f"[${word(rom, off+1):04X}]"
    if mode == "long":
        return f"${longv(rom, off+1):06X}"
    if mode == "longx":
        return f"${longv(rom, off+1):06X},X"
    if mode == "move":
        return f"#$%02X,#$%02X" % (rom[off + 1], rom[off + 2])
    if mode == "rel8":
        rel = rom[off + 1]
        if rel >= 0x80:
            rel -= 0x100
        target = off + 2 + rel
        a = file_to_lorom(target)
        return f"${a>>16:02X}:{a&0xFFFF:04X}"
    if mode == "rel16":
        rel = word(rom, off + 1)
        if rel >= 0x8000:
            rel -= 0x10000
        target = off + 3 + rel
        a = file_to_lorom(target)
        return f"${a>>16:02X}:{a&0xFFFF:04X}"
    return ""


def mode_size(op: int, mode: str, m8: bool, x8: bool) -> int:
    if mode != "imm16":
        return SIZES.get(mode, 1)
    if op in (0xA2, 0xA0, 0xC0, 0xE0):  # LDX/LDY/CPY/CPX
        return 2 if x8 else 3
    if op in (0x69, 0x29, 0xC9, 0xE9, 0xA9, 0x89, 0x49, 0x09):
        return 2 if m8 else 3
    return 3


def fmt_operand_state(op: int, mode: str, rom: bytes, off: int, size: int) -> str:
    if mode != "imm16" or size == 3:
        return fmt_operand(mode, rom, off, size)
    return f"#$%02X" % rom[off + 1]


def disasm(start: int, count: int) -> None:
    rom = load_rom()
    off = start
    end = min(len(rom), start + count)
    m8 = False
    x8 = False
    while off < end:
        op = rom[off]
        name, mode = OP.get(op, (f"db ${op:02X}", "imp"))
        size = mode_size(op, mode, m8, x8)
        raw = rom[off:off + size]
        addr = file_to_lorom(off)
        operand = fmt_operand_state(op, mode, rom, off, size)
        print(f"{off:06X} ${addr>>16:02X}:{addr&0xFFFF:04X}  {raw.hex(' '):11}  {name:4} {operand}")
        if op == 0xC2 and size == 2:  # REP
            flags = rom[off + 1]
            if flags & 0x20:
                m8 = False
            if flags & 0x10:
                x8 = False
        elif op == 0xE2 and size == 2:  # SEP
            flags = rom[off + 1]
            if flags & 0x20:
                m8 = True
            if flags & 0x10:
                x8 = True
        off += size


def parse_addr(s: str) -> int:
    s = s.replace("$", "")
    if ":" in s:
        b, a = s.split(":", 1)
        return lorom_to_file((int(b, 16) << 16) | int(a, 16))
    return int(s, 0)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: disasm65816.py start[file|$bb:aaaa] [count]")
        raise SystemExit(2)
    disasm(parse_addr(sys.argv[1]), int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x100)
