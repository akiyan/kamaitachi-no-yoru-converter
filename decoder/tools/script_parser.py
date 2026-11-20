"""Structured parser for Kamaitachi no Yoru scenario script.

Faithfully consumes the single Huffman bitstream the way the game engine does
($00:9A06 main loop): body glyph tokens, control codes, their Huffman value
arguments, and the raw 24-bit embedded pointers used by JMP/CHOICE codes.

Stream-consumption rules are pinned to the ROM:
- Control arg table at $01:A901 (file 0xA901), 4 bytes/entry, indexed by
  idx = token & 0x0FFF. See docs/scenario_engine.md.
- byte1: count = byte1 & 3; arg i type = bit(2+i): 0 = Huffman value, 1 = pointer.
- byte0 in {0,1}: CHOICE handler ($9AA6): N = (byte1&3)+2 options ->
  reads (N+1) Huffman values then N embedded pointers.
- Embedded pointer: 24 bits LSB-first -> ptr = V>>3, target_bit = V&7.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from typing import Optional

from dump_huffman_tokens import HuffmanReader
from romlib import load_rom, lorom_to_file, file_to_lorom
from cpu65816 import CPU


def _resolve_pointer(rom, pre_bank, pre_addr, pre_bitbuf):
    """Run the real ROM routines to resolve an embedded pointer's target.

    $9BBE(+$9C18) reads the pointer from a snapshot of the stream; $9A4A then
    unpacks it into a ready-to-decode bit-reader state. Returns
    (target_bank, target_addr, target_bit, target_bitbuf, packed).
    """
    cpu = CPU(rom)
    cpu.ram[0x08] = pre_addr & 0xFF
    cpu.ram[0x09] = (pre_addr >> 8) & 0xFF
    cpu.ram[0x0A] = pre_bank & 0xFF
    cpu.w16(0, 0x0B, pre_bitbuf)
    cpu.w16(0, 0x0E, 0)
    cpu.run(0x9BBE, 0x00)
    D = cpu.r16(0, 0x0D)
    F = cpu.r16(0, 0x0F)
    packed = D | (F << 16)
    # unpack via $9A4A on a fresh CPU
    c2 = CPU(rom)
    c2.ram[0x08] = D & 0xFF
    c2.ram[0x09] = (D >> 8) & 0xFF
    c2.ram[0x0A] = F & 0xFF
    c2.w16(0, 0x0B, 0)
    c2.run(0x9A4A, 0x00)
    tgt_bank = c2.ram.get(0x0A, 0)
    tgt_addr = c2.r16(0, 0x08)
    tgt_bitbuf = c2.r16(0, 0x0B)
    tgt_bit = packed & 7
    return tgt_bank, tgt_addr, tgt_bit, tgt_bitbuf, packed


ARG_TABLE_FILE = 0xA901          # $01:A901 (file offset coincides)
SCRIPT_LOW = 0xE708              # $9C18: ADC #$E708 (confirmed)
DEFAULT_SCRIPT_BANK = 0x05       # calibrated separately

LINE = 0x1000
CLEAR = 0x1025


def arg_entry(rom: bytes, idx: int) -> tuple[int, int, int, int]:
    off = ARG_TABLE_FILE + idx * 4
    return rom[off], rom[off + 1], rom[off + 2], rom[off + 3]


@dataclass
class Pointer:
    raw: int                # 24-bit value
    ptr: int                # raw >> 3 (bytes-from-script-start field, pre-bank math)
    target_file: int        # resolved ROM file offset
    target_bit: int         # bit position within target byte/word
    target_lorom: int
    target_bitbuf: int = 0  # post-$9A4A bitbuf, ready to decode from target

    def as_dict(self) -> dict:
        return {
            "raw": self.raw,
            "target_file": self.target_file,
            "target_bit": self.target_bit,
            "target_lorom": f"${self.target_lorom>>16:02X}:{self.target_lorom&0xFFFF:04X}",
        }


class ScriptReader(HuffmanReader):
    def __init__(self, rom, bank, addr, bit_offset=0, script_bank=DEFAULT_SCRIPT_BANK):
        super().__init__(rom, bank, addr)
        self.script_bank = script_bank
        # absolute-position tracking: origin word file offset + bits consumed
        self.origin_file = lorom_to_file((bank << 16) | addr)
        self.gbit0 = bit_offset
        self.nb = 0
        if bit_offset:
            self._init_bit_offset(bit_offset)

    def next_bit(self):
        self.nb += 1
        return super().next_bit()

    def current_pos(self):
        """Return (file_byte, bit) of the next unread Huffman bit."""
        g = self.gbit0 + self.nb
        word_index = g // 16
        within = g % 16
        file_byte = self.origin_file + word_index * 2 + (within // 8)
        return file_byte, within % 8

    def _init_bit_offset(self, bit_offset: int) -> None:
        word = self.rd16_lorom(self.bank, self.addr)
        self.inc_script_ptr_word()
        self.bitbuf = (word >> bit_offset) | (1 << (16 - bit_offset))

    def read_raw_bits(self, n: int) -> int:
        """Read n bits LSB-first from the same stream (for embedded pointers)."""
        v = 0
        for i in range(n):
            v |= self.next_bit() << i
        return v

    def read_pointer(self) -> Pointer:
        # Resolve the TARGET exactly as the game does, by running the real ROM
        # routines $9BBE (+$9C18) and $9A4A on a snapshot of the current stream
        # state. The parser's own stream is then advanced 24 bits via the
        # bit reader, which leaves (addr, bitbuf) identical to the game's post-
        # pointer state (verified), so the main stream stays in sync.
        pre_bank, pre_addr, pre_bitbuf = self.bank, self.addr, self.bitbuf
        tgt_bank, tgt_addr, tgt_bit, tgt_bitbuf, raw = _resolve_pointer(
            self.rom, pre_bank, pre_addr, pre_bitbuf)
        # advance our own stream by reading the 24 raw pointer bits
        v = self.read_raw_bits(24)
        num = (tgt_bank << 16) | tgt_addr
        try:
            tf = lorom_to_file(num)
        except Exception:
            tf = -1
        return Pointer(raw=v, ptr=v >> 3, target_file=tf,
                       target_bit=tgt_bit, target_lorom=num,
                       target_bitbuf=tgt_bitbuf)


# ---- record model ----------------------------------------------------------

@dataclass
class Event:
    kind: str                      # 'text' | 'ctrl'
    # text:
    text_codes: list = field(default_factory=list)
    # ctrl:
    token: int = 0
    idx: int = 0
    values: list = field(default_factory=list)
    pointers: list = field(default_factory=list)
    pos_file: int = 0
    pos_bit: int = 0


def parse(rom, start_bank, start_addr, bit_offset, max_tokens=200000,
          script_bank=DEFAULT_SCRIPT_BANK, stop_on_self_jmp=False, bitbuf=None):
    # When an explicit bitbuf (post-$9A4A jump-target state) is given, the
    # (addr, bitbuf) pair is already the ready-to-read state -- do NOT run
    # _init_bit_offset (it would consume a word and advance addr).
    r = ScriptReader(rom, start_bank, start_addr,
                     0 if bitbuf is not None else bit_offset, script_bank)
    if bitbuf is not None:
        r.bitbuf = bitbuf
    events: list[Event] = []
    cur_text: list[int] = []
    n = 0
    warnings = []

    def flush_text():
        nonlocal cur_text
        if cur_text:
            events.append(Event(kind="text", text_codes=cur_text))
            cur_text = []

    while n < max_tokens:
        # remember stream position (approx) before token
        pos_b, pos_a, pos_bit = r.bank, r.addr, r.bitbuf
        token, _bits = r.read_token()
        n += 1
        if token < 0x1000:
            cur_text.append(token)
            continue
        # control code
        flush_text()
        idx = token & 0x0FFF
        ev = Event(kind="ctrl", token=token, idx=idx,
                   pos_file=lorom_to_file((pos_b << 16) | pos_a), pos_bit=0)
        if idx > 0x61:
            warnings.append((n, f"idx>0x61 ({idx:#x}) token={token:#06x}"))
        b0, b1, b2, b3 = arg_entry(rom, idx)
        if b0 in (0, 1):
            # CHOICE
            N = (b1 & 3) + 2
            for _ in range(N + 1):
                v, _ = r.read_token()
                ev.values.append(v)
            for _ in range(N):
                ev.pointers.append(r.read_pointer())
            ev.values.insert(0, ("CHOICE_N", N, "variant", b0))
        else:
            count = b1 & 3
            for i in range(count):
                is_ptr = (b1 >> (2 + i)) & 1
                if is_ptr:
                    ev.pointers.append(r.read_pointer())
                else:
                    v, _ = r.read_token()
                    ev.values.append(v)
        events.append(ev)
        if stop_on_self_jmp and idx == 0x0F and ev.pointers:
            p = ev.pointers[0]
            if abs(p.target_file - ev.pos_file) < 4:
                break

    return events, warnings


def parse_flow(rom, start_bank, start_addr, bit_offset, max_tokens=200000,
               choice=0, follow_cond=False):
    """Decode following the game's actual control flow instead of linearly:
    unconditional JMP (0x100F) and choices jump to their target (choice=N picks
    option N, default 0); conditional JMP (0x1010-13) falls through unless
    follow_cond. Loop-protected by tracking visited jump targets. Returns the
    same (events, warnings) shape as parse()."""
    r = ScriptReader(rom, start_bank, start_addr, bit_offset)
    events: list[Event] = []
    cur_text: list[int] = []
    warnings = []
    visited = set()
    n = 0

    def flush_text():
        nonlocal cur_text
        if cur_text:
            events.append(Event(kind="text", text_codes=cur_text))
            cur_text = []

    def jump_to(p):
        r.bank = p.target_lorom >> 16
        r.addr = p.target_lorom & 0xFFFF
        r.bitbuf = p.target_bitbuf

    while n < max_tokens:
        token, _ = r.read_token()
        n += 1
        if token < 0x1000:
            cur_text.append(token)
            continue
        flush_text()
        idx = token & 0x0FFF
        b0, b1, b2, b3 = arg_entry(rom, idx)
        if 0x1050 <= token <= 0x1057 or b0 in (0, 1):
            N = (b1 & 3) + 2
            vals = [r.read_token()[0] for _ in range(N + 1)]
            ptrs = [r.read_pointer() for _ in range(N)]
            ev = Event(kind="ctrl", token=token, idx=idx, pointers=ptrs)
            ev.values = [("CHOICE_N", N)] + vals
            events.append(ev)
            pick = ptrs[choice] if choice < len(ptrs) else ptrs[0]
            key = (pick.target_file, pick.target_bit)
            if key in visited:
                break
            visited.add(key)
            jump_to(pick)
            continue
        if token == 0x100F:                      # unconditional JMP
            p = r.read_pointer()
            events.append(Event(kind="ctrl", token=token, idx=idx, pointers=[p]))
            key = (p.target_file, p.target_bit)
            if key in visited:
                break
            visited.add(key)
            jump_to(p)
            continue
        if 0x1010 <= token <= 0x1013:            # conditional JMP
            v, _ = r.read_token()
            p = r.read_pointer()
            ev = Event(kind="ctrl", token=token, idx=idx, values=[v], pointers=[p])
            events.append(ev)
            if follow_cond:
                key = (p.target_file, p.target_bit)
                if key in visited:
                    break
                visited.add(key)
                jump_to(p)
            continue
        # generic control
        ev = Event(kind="ctrl", token=token, idx=idx)
        cnt = b1 & 3
        for i in range(cnt):
            if (b1 >> (2 + i)) & 1:
                ev.pointers.append(r.read_pointer())
            else:
                ev.values.append(r.read_token()[0])
        events.append(ev)
    flush_text()
    return events, warnings


def event_summary(rom, ev: Event) -> str:
    if ev.kind == "text":
        return "TEXT[%d]" % len(ev.text_codes)
    parts = [f"{ev.token:04X}"]
    if ev.values:
        parts.append("vals=" + ",".join(
            (str(v) if not isinstance(v, tuple) else f"N{v[1]}/var{v[3]}") for v in ev.values))
    if ev.pointers:
        parts.append("ptrs=" + ",".join(
            f"{p.target_lorom>>16:02X}:{p.target_lorom&0xFFFF:04X}.{p.target_bit}" for p in ev.pointers))
    return " ".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", type=lambda x: int(x, 16), default=0x05)
    ap.add_argument("--addr", type=lambda x: int(x, 16), default=0xFE79)
    ap.add_argument("--bit", type=int, default=7)
    ap.add_argument("--script-bank", type=lambda x: int(x, 0), default=DEFAULT_SCRIPT_BANK)
    ap.add_argument("-n", "--max-tokens", type=int, default=2000)
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args()

    rom = load_rom()
    events, warnings = parse(rom, args.bank, args.addr, args.bit,
                             max_tokens=args.max_tokens, script_bank=args.script_bank)
    n_text = sum(1 for e in events if e.kind == "text")
    n_ctrl = sum(1 for e in events if e.kind == "ctrl")
    n_chars = sum(len(e.text_codes) for e in events if e.kind == "text")
    from collections import Counter
    ctrl_counts = Counter(e.token for e in events if e.kind == "ctrl")
    print(f"events={len(events)} text_runs={n_text} chars={n_chars} ctrl={n_ctrl} warnings={len(warnings)}")
    print("control token freq:")
    for tok, c in sorted(ctrl_counts.items()):
        print(f"  {tok:04X}: {c}")
    if warnings[:10]:
        print("warnings:", warnings[:10])
    if args.summary:
        for e in events[:200]:
            print(event_summary(rom, e))


if __name__ == "__main__":
    main()
