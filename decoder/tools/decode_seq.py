"""Decode Kamaitachi (winter SN2 v3.32) sound sequences directly from ROM.

Format recovered by disassembling the uploaded SPC700 driver (see
tools/spc_upload_sim.py + tools/disasm_spc700.py). Interpreter entry ARAM
$1809; per-channel pointer in DP $00+X/$01+X (post-increment fetch $1C83).

Sequence byte semantics (per channel):
  0x00-0x4F : note, index = byte, using the *running* duration (no dur byte)
  0x50-0x9F : note, index = byte-0x50, followed by 1 duration byte (sets running dur)
              index 0   = rest, index 0x4F = tie/hold (extend previous)
              note number = index + transpose($02A4+X); octave=(n-1)//12 semitone=(n-1)%12
  0xA0-0xB5 : set gate/quantize ($0204+X = table $1A8B[byte-0xA0]); no time, no arg byte
  0xB6-0xDA : ignored (no-op), no arg
  0xDB-0xFE : command, fixed arg-byte counts (CFG-verified, see ARG)
  0xFF      : channel end (call-stack empty) / return (else)

Flow control is POINTER-RELATIVE (ptr += signed16):
  0xF8 = call (push ptr), 0xF9 = return (pop), 0xEA = jump(rel)
  0xE0 = conditional branch (rel16, repetition selector).  It compares the
         third argument with $03F7[group]&0x7f, where group comes from
         $02A3[channel].  This is not a loop counter.
So every channel decodes from its record bytes alone -- no ARAM base needed.
"""
from __future__ import annotations
from dataclasses import dataclass, field

SEQ_TABLE_FILE = 0x1182EC  # $23:82EC  (verified: 195 clean variable-length records)

# command -> fixed arg byte count (CFG-verified single-valued)
ARG = {0xDB:2,0xDC:2,0xDD:1,0xDE:3,0xDF:1,0xE0:3,0xE1:0,0xE2:1,0xE3:0,0xE4:0,
       0xE5:2,0xE6:2,0xE7:1,0xE8:2,0xE9:1,0xEA:2,0xEB:1,0xEC:1,0xED:1,0xEE:1,
       0xEF:2,0xF0:1,0xF1:0,0xF2:0,0xF3:0,0xF4:2,0xF5:3,0xF6:1,0xF7:0,0xF8:2,
       0xF9:0,0xFA:1,0xFB:2,0xFC:0,0xFD:0,0xFE:1}

# gate/quantize table at ARAM $1A8B (indexed by byte-0xA0), 22 entries
GATE_TABLE = [0x0D,0x1A,0x26,0x33,0x40,0x4D,0x5A,0x66,0x73,0x80,0x8C,
              0x99,0xA6,0xB3,0xBF,0xCC,0xD9,0xE6,0xF2,0xFE,0xFF,0x00]


@dataclass
class Note:
    tick: int
    number: int      # note number = index + transpose (1..0x4E typically)
    dur: int         # duration in ticks
    gate: int        # gate/quantize (0..0xFF), note-off = tick + dur*gate/0xFF


@dataclass
class ChannelDecode:
    notes: list = field(default_factory=list)
    total_ticks: int = 0
    instrument: int | None = None   # last 0xDF/0xDE sample/program seen at start
    volume: int | None = None
    pan: int | None = None
    end_reason: str = ""
    cmd_hist: dict = field(default_factory=dict)


def s16(v):
    return v - 0x10000 if v >= 0x8000 else v


def decode_channel(rec: bytes, start: int, max_ticks=100000, max_steps=200000,
                   repetition_selector=0) -> ChannelDecode:
    """Interpret one channel from offset `start` within the record bytes `rec`.
    Stops at channel-end (0xFF depth0), tick limit, or step limit (runaway loop)."""
    out = ChannelDecode()
    ptr = start
    tick = 0
    cur_dur = 0
    gate = 0xCC          # driver init $14F0 sets $0204+X = 0xCC
    transpose = 0
    stack = []
    # Driver variable $03F7+sound-group. APU mailbox command $05 executes a control
    # program; its inner opcode $05 can replace this selector.
    # Handler $195F sets bit7 after one matching branch; the per-tick cleanup
    # at $1769 clears a bit7-marked selector back to zero.
    branch_selector = repetition_selector & 0x7F
    steps = 0
    n = len(rec)

    def fetch():
        nonlocal ptr
        if ptr < 0 or ptr >= n:
            return None
        b = rec[ptr]; ptr += 1
        return b

    while tick < max_ticks and steps < max_steps:
        steps += 1
        if ptr < 0 or ptr >= n:
            out.end_reason = "ptr_oob"; break
        b = fetch()
        if b is None:
            out.end_reason = "eof"; break

        if b < 0xA0:
            # note (0x00-0x9F)
            if b < 0x50:
                idx = b
            else:
                idx = b - 0x50
                d = fetch()
                if d is None: out.end_reason = "eof_dur"; break
                cur_dur = d
            dur = cur_dur
            if idx == 0:
                out.notes.append(Note(tick, 0, dur, gate))          # rest
            elif idx == 0x4F:
                # tie/hold: extend previous sounding note if any
                if out.notes and out.notes[-1].number > 0:
                    out.notes[-1].dur += dur
                else:
                    out.notes.append(Note(tick, 0, dur, gate))
            else:
                out.notes.append(Note(tick, idx + transpose, dur, gate))
            tick += dur
            if branch_selector & 0x80:
                branch_selector = 0
            continue

        if b < 0xB6:
            # 0xA0-0xB5 gate set
            gate = GATE_TABLE[b - 0xA0]
            continue

        # 0xB6-0xFF command
        out.cmd_hist[b] = out.cmd_hist.get(b, 0) + 1
        if b == 0xFF:
            if stack:
                ptr = stack.pop()
                continue
            out.end_reason = "end"; break
        if b == 0xF8:      # call (relative)
            lo = fetch(); hi = fetch()
            rel = s16(lo | (hi << 8))
            stack.append(ptr)
            ptr = ptr + rel
            continue
        if b == 0xF9:      # return
            if stack:
                ptr = stack.pop()
            continue
        if b == 0xEA:      # jump (relative)
            lo = fetch(); hi = fetch()
            rel = s16(lo | (hi << 8))
            ptr = ptr + rel
            continue
        if b == 0xE0:      # conditional relative branch by repetition selector
            lo = fetch(); hi = fetch(); selector = fetch()
            rel = s16(lo | (hi << 8))
            if selector == (branch_selector & 0x7F):
                ptr = ptr + rel
            branch_selector = (branch_selector & 0x7F) | 0x80
            continue
        if b == 0xFA:      # transpose
            transpose = s16(fetch())  # signed key offset
            continue
        if b == 0xDF:      # sample/program select ($0380+X)
            v = fetch()
            if out.instrument is None: out.instrument = v
            continue
        if b == 0xF0:      # instrument-ish (1 arg)
            v = fetch()
            if out.instrument is None: out.instrument = v
            continue
        if b in (0xF6, 0xE7):  # volume-ish (1 arg)
            v = fetch()
            if out.volume is None: out.volume = v
            continue
        # generic: consume fixed args
        for _ in range(ARG.get(b, 0)):
            if fetch() is None:
                out.end_reason = "eof_arg"; break

    out.total_ticks = tick
    if not out.end_reason:
        out.end_reason = "tick_limit" if tick >= max_ticks else "step_limit"
    return out


def read_record(rom: bytes, seq_id: int):
    off = SEQ_TABLE_FILE
    for _ in range(seq_id):
        length = rom[off] | (rom[off+1] << 8)
        off += 2 + length
    length = rom[off] | (rom[off+1] << 8)
    return rom[off+2:off+2+length], off+2


def parse_header(rec: bytes):
    tempo = rec[0]
    count = rec[1]
    offs = [rec[2 + i*2] | (rec[3 + i*2] << 8) for i in range(count)]
    return tempo, count, offs


def decode_song(rom: bytes, seq_id: int):
    rec, _ = read_record(rom, seq_id)
    tempo, count, offs = parse_header(rec)
    chans = [decode_channel(rec, o) for o in offs]
    return tempo, offs, chans


if __name__ == "__main__":
    import sys
    from romlib import load_rom
    rom = load_rom()
    ids = [int(x, 0) for x in sys.argv[1:]] or [0x00]
    for sid in ids:
        tempo, offs, chans = decode_song(rom, sid)
        print(f"=== song id 0x{sid:02X}  tempo={tempo} channels={len(chans)} ===")
        for ci, ch in enumerate(chans):
            real = [nt for nt in ch.notes if nt.number > 0]
            nums = [nt.number for nt in real]
            rng = f"{min(nums)}..{max(nums)}" if nums else "-"
            print(f"  ch{ci} off=0x{offs[ci]:04X}: notes={len(real)} rng={rng} "
                  f"ticks={ch.total_ticks} end={ch.end_reason} inst={ch.instrument} "
                  f"cmds={ {hex(k):v for k,v in sorted(ch.cmd_hist.items())} }")
