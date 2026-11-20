"""Tiny Genesis (YM2612 + SN76489) VGM writer."""
from __future__ import annotations
import struct

VGM_RATE = 44100
YM_CLOCK = 7670453
SN_CLOCK = 3579545


class VGM:
    def __init__(self):
        self.data = bytearray()
        self.loop_pos = None

    def ym0(self, reg, val): self.data += bytes([0x52, reg & 0xFF, val & 0xFF])
    def ym1(self, reg, val): self.data += bytes([0x53, reg & 0xFF, val & 0xFF])
    def psg(self, val): self.data += bytes([0x50, val & 0xFF])

    def wait(self, samples):
        s = int(round(samples))
        while s > 0:
            n = min(s, 65535)
            self.data += bytes([0x61, n & 0xFF, (n >> 8) & 0xFF])
            s -= n

    def mark_loop(self): self.loop_pos = len(self.data)
    def end(self): self.data += b"\x66"


# --- YM2612 FM helpers ---
# Simple 2-op-ish patches via operator TL/MUL/AR/DR/SR/RR. We use ALG7 (all
# carriers) for organ-ish, ALG4/ALG5 for richer. Keep it simple & audible.

def fm_keyoff(v, ch):
    port = 0 if ch < 3 else 1
    code = (ch % 3) | (0x04 if ch >= 3 else 0)
    v.ym0(0x28, code)

def fm_keyon(v, ch):
    code = (ch % 3) | (0x04 if ch >= 3 else 0)
    v.ym0(0x28, 0xF0 | code)


# note -> fnum/block (YM2612)
import math
def fm_set_freq(v, ch, midi):
    f = 440.0 * 2 ** ((midi - 69) / 12.0)
    # choose block so fnum in range
    block = 4
    while True:
        fnum = int(round(f * (144 * (2 ** (20 - block))) / YM_CLOCK))
        if fnum < 1024:
            if fnum >= 1 or block <= 0:
                break
            block -= 1
        else:
            block += 1
            if block > 7:
                fnum = 1023; break
    port = 0 if ch < 3 else 1
    c = ch % 3
    hi = ((block & 7) << 3) | ((fnum >> 8) & 7)
    lo = fnum & 0xFF
    if port == 0:
        v.ym0(0xA4 + c, hi); v.ym0(0xA0 + c, lo)
    else:
        v.ym1(0xA4 + c, hi); v.ym1(0xA0 + c, lo)


# carrier operators (0-indexed) per YM2612 algorithm — only carriers set volume
CARRIERS = {0: [3], 1: [3], 2: [3], 3: [3], 4: [1, 3], 5: [1, 2, 3], 6: [1, 2, 3], 7: [0, 1, 2, 3]}


# generic patch: 4 operators. params: list of 4 dicts with dt,mul,tl,rs,ar,dr,sr,rr,sl
# tl_add: attenuation (0..127) added to CARRIER operators only -> lowers volume.
def fm_program(v, ch, patch, tl_add=0):
    port = 0 if ch < 3 else 1
    c = ch % 3
    ymr = v.ym0 if port == 0 else v.ym1
    carriers = CARRIERS[patch.get("alg", 4) & 7]
    for opi, op in enumerate(patch["ops"]):
        # operator order offset: 0,1,2,3 -> regs +0x00,+0x08,+0x04,+0x0C
        oo = [0x00, 0x08, 0x04, 0x0C][opi]
        tl = op.get("tl", 0)
        if opi in carriers:
            tl = min(127, tl + tl_add)
        ymr(0x30 + oo + c, ((op.get("dt",0) & 7) << 4) | (op.get("mul",1) & 0xF))
        ymr(0x40 + oo + c, tl & 0x7F)
        ymr(0x50 + oo + c, ((op.get("rs",0) & 3) << 6) | (op.get("ar",31) & 0x1F))
        ymr(0x60 + oo + c, op.get("dr",0) & 0x1F)
        ymr(0x70 + oo + c, op.get("sr",0) & 0x1F)
        ymr(0x80 + oo + c, ((op.get("sl",0) & 0xF) << 4) | (op.get("rr",15) & 0xF))
        ymr(0x90 + oo + c, 0)
    ymr(0xB0 + c, ((patch.get("fb",0) & 7) << 3) | (patch.get("alg",4) & 7))
    ymr(0xB4 + c, 0xC0)   # L+R on


def write_vgm(path, v, total_samples, gd3_title="", gd3_game=""):
    body = bytes(v.data)
    header = bytearray(0x100)
    header[0:4] = b"Vgm "
    struct.pack_into("<I", header, 0x08, 0x00000150)
    struct.pack_into("<I", header, 0x0C, SN_CLOCK)
    struct.pack_into("<I", header, 0x18, total_samples)
    if v.loop_pos is not None:
        struct.pack_into("<I", header, 0x1C, (0x100 + v.loop_pos) - 0x1C)
        struct.pack_into("<I", header, 0x20, total_samples)
    struct.pack_into("<H", header, 0x28, 0x0009)        # SN feedback
    header[0x2A] = 0x10                                  # SN shift width
    struct.pack_into("<I", header, 0x2C, YM_CLOCK)
    struct.pack_into("<I", header, 0x34, 0x100 - 0x34)  # data offset

    def utf16(s): return s.encode("utf-16-le") + b"\x00\x00"
    fields = [gd3_title, "", gd3_game, "", "", "", "", "", "", "", "Kamaitachi ROM"]
    g = b"".join(utf16(x) for x in fields)
    gd3 = b"Gd3 " + struct.pack("<I", 0x100) + struct.pack("<I", len(g)) + g

    gd3_offset = len(header) + len(body)
    full = bytearray(bytes(header) + body + gd3)
    struct.pack_into("<I", full, 0x14, gd3_offset - 0x14)   # GD3 rel offset
    struct.pack_into("<I", full, 0x04, len(full) - 4)       # EOF rel offset
    open(path, "wb").write(full)
