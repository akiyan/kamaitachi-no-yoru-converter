"""Run the real SPC700 sequence interpreter to extract one loop of notes per
channel, using the authoritative driver code (no hand model of loop/volta).

Approach: load the boot ARAM (driver), place a song record at a free ARAM base,
init per-channel state like the driver's song-init, then repeatedly CALL the
event reader $17FB. $1E01 (note trigger) is trapped to capture note numbers.
Loop boundary = first revisit of (channel pointer, call-stack depth).
"""
from __future__ import annotations
import sys
from romlib import load_rom
from spc_upload_sim import rebuild_aram
from decode_seq import read_record, parse_header

INTERP_EVENT = 0x17FB     # reads commands until one note/rest, sets $14+X, RETs
NOTE_TRIGGER = 0x1E01     # called with A = absolute note number on note-on
REC_BASE = 0x3000         # free ARAM region to host the song record

# DSP/pitch table live in the driver image already (e.g. $0915). Good.


def setup(aram, record: bytes, base: int):
    aram[base:base+len(record)] = record


def init_channel(cpu, X, ptr, voice):
    m = cpu.m
    def w(a, v): m[a & 0xFFFF] = v & 0xFF
    w(0x00 + X, ptr & 0xFF); w(0x01 + X, (ptr >> 8) & 0xFF)   # channel pointer
    w(0x14 + X, 1)                                            # dur countdown
    w(0x15 + X, 0)
    w(0x0203 + X, 0)                                          # running dur
    w(0x0204 + X, 0xCC)                                       # gate ($14F0)
    w(0x02A4 + X, 0)                                          # transpose
    w(0x02A3 + X, voice)                                      # DSP voice index
    w(0x0240 + X, 0)                                          # call-stack depth
    for off in (0x28,0x29,0x3C,0x78,0x8C,0x8D):
        w(off + X, 0)
    for off in (0x0217,0x022B,0x0253,0x0254,0x0308,0x0344,0x0357,0x0358,
                0x0380,0x0394,0x02CB,0x02F4,0x037F,0x0307,0x032F,0x0343):
        w(off + X, 0)
    for off in (0x03BF,0x03C7,0x03CF,0x03D7,0x03DF,0x03E7,0x03EF,0x03F7,0x03B7):
        w(off + X, 0)


def play_channel(aram_template, record, ch_offset, voice, base=REC_BASE,
                 max_events=20000):
    from spc700_cpu import SPC700
    aram = bytearray(aram_template)
    setup(aram, record, base)
    cpu = SPC700(aram)
    X = voice * 2                  # per-channel arrays are spaced by 2
    ptr = base + ch_offset
    init_channel(cpu, X, ptr, voice)
    cpu.X = X
    cpu.setP(0)

    notes = []                     # (tick, number, dur, gate)
    state = {"note": None}

    def hook(c):
        if c.PC == NOTE_TRIGGER:
            state["note"] = c.A     # absolute note number on note-on
    cpu.hook = hook

    tick = 0
    seen = {}
    loop_start_idx = None
    loop_end_tick = None
    for _ in range(max_events):
        X = voice * 2
        cur = aram[0x00 + X] | (aram[0x01 + X] << 8)
        depth = aram[0x0240 + X]
        key = (cur, depth)
        if key in seen:
            loop_start_idx = seen[key]
            loop_end_tick = tick
            break
        seen[key] = len(notes)
        state["note"] = None
        cpu.X = X
        cpu.SP = 0xEF
        cpu.setP(0)
        cpu.run_until_ret(INTERP_EVENT)
        # channel ended?
        if aram[0x02A3 + X] == 0xFF:
            break
        dur = aram[0x14 + X]
        gate = aram[0x0204 + X]
        if state["note"] is not None:
            notes.append((tick, state["note"], dur, gate, "note"))
        else:
            notes.append((tick, 0, dur, gate, "rest"))
        tick += dur
    return notes, loop_start_idx, loop_end_tick, tick


def play_song(seq_id, max_events=20000):
    rom = load_rom()
    aram_t, _, _, _ = rebuild_aram(rom)
    rec, _ = read_record(rom, seq_id)
    tempo, count, offs = parse_header(rec)
    result = []
    for ci, off in enumerate(offs):
        notes, ls, le, total = play_channel(aram_t, rec, off, ci, max_events=max_events)
        result.append((off, notes, ls, le, total))
    return tempo, result


if __name__ == "__main__":
    ids = [int(x, 0) for x in sys.argv[1:]] or [0x00]
    for sid in ids:
        tempo, chans = play_song(sid)
        print(f"=== song 0x{sid:02X} tempo={tempo} ===")
        for ci, (off, notes, ls, le, total) in enumerate(chans):
            real = [n for n in notes if n[4] == "note"]
            nums = [n[1] for n in real]
            rng = f"{min(nums)}..{max(nums)}" if nums else "-"
            loopinfo = f"loop@{ls}..{len(notes)} ({le}t)" if ls is not None else "noloop"
            print(f"  ch{ci} off=0x{off:04X}: events={len(notes)} notes={len(real)} "
                  f"rng={rng} looplen={total}t {loopinfo}")
