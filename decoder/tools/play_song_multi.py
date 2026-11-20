"""Play ALL channels of a song together in one shared ARAM, driving the real
SPC700 interpreter per channel in voice order each tick. This makes the driver's
inter-channel duration/pitch links ($1F2A: slave copies master $0203/$0204) work,
and yields correct timing + full loops.

Note events are captured by trapping $1E01 (note trigger, A = note number).
"""
from __future__ import annotations
import sys
from romlib import load_rom
from spc_upload_sim import rebuild_aram
from decode_seq import read_record, parse_header
from spc700_cpu import SPC700

INTERP_EVENT = 0x17FB
NOTE_TRIGGER = 0x1E01
REC_BASE = 0x3000


def init_channel(m, X, ptr, voice):
    def w(a, v): m[a & 0xFFFF] = v & 0xFF
    w(0x00 + X, ptr & 0xFF); w(0x01 + X, (ptr >> 8) & 0xFF)
    w(0x14 + X, 1); w(0x15 + X, 0)
    w(0x0203 + X, 0); w(0x0204 + X, 0xCC)
    w(0x02A4 + X, 0)
    w(0x02A3 + X, 0x10)          # shared group id (so $1F2A slave-link can match)
    w(0x037F + X, voice)         # load-order index: slave links to voice-1
    w(0x0240 + X, 0)
    for off in (0x28, 0x29, 0x3C, 0x78, 0x8C, 0x8D):
        w(off + X, 0)
    for off in (0x0217, 0x022B, 0x0253, 0x0254, 0x0308, 0x0344, 0x0357, 0x0358,
                0x0380, 0x0394, 0x02CB, 0x02F4, 0x0307, 0x032F, 0x0343,
                0x0218):
        w(off + X, 0)
    for off in (0x03BF, 0x03C7, 0x03CF, 0x03D7, 0x03DF, 0x03E7, 0x03EF, 0x03F7, 0x03B7):
        w(off + X, 0)


def play_song(seq_id, max_ticks=200000):
    rom = load_rom()
    aram_t, _, _, _ = rebuild_aram(rom)
    rec, _ = read_record(rom, seq_id)
    tempo, count, offs = parse_header(rec)

    aram = bytearray(aram_t)
    aram[REC_BASE:REC_BASE+len(rec)] = rec
    cpu = SPC700(aram)

    nchan = len(offs)
    for ci, off in enumerate(offs):
        init_channel(aram, ci*2, REC_BASE + off, ci)

    notes = [[] for _ in range(nchan)]    # per channel: (tick, number, dur, gate)
    ended = [False]*nchan
    cur = {"ch": 0, "note": None}

    def hook(c):
        if c.PC == NOTE_TRIGGER:
            cur["note"] = c.A
    cpu.hook = hook

    # per-channel remaining ticks
    rem = [1]*nchan
    tick = 0
    # loop detection: signature = tuple of (ptr,depth) for all channels
    seen = {}
    loop_start = None
    while tick < max_ticks:
        # process channels whose timer expired, in voice order
        for ci in range(nchan):
            if ended[ci]:
                continue
            rem[ci] -= 1
            if rem[ci] > 0:
                continue
            X = ci*2
            # snapshot pointer before reading the next event
            cur["note"] = None
            cur["ch"] = ci
            cpu.X = X; cpu.SP = 0xEF; cpu.setP(0)
            try:
                cpu.run_until_ret(INTERP_EVENT)
            except Exception:
                ended[ci] = True
                continue
            if aram[0x02A3 + X] == 0xFF:
                ended[ci] = True
                continue
            dur = aram[0x14 + X] or 1
            gate = aram[0x0204 + X]
            if cur["note"] is not None:
                notes[ci].append((tick, cur["note"], dur, gate, "note"))
            else:
                notes[ci].append((tick, 0, dur, gate, "rest"))
            rem[ci] = dur
        if all(ended):
            break
        tick += 1
    return tempo, offs, notes, None, tick


if __name__ == "__main__":
    ids = [int(x, 0) for x in sys.argv[1:]] or [0x00]
    for sid in ids:
        tempo, offs, notes, lstart, tend = play_song(sid, max_ticks=80000)
        print(f"=== song 0x{sid:02X} tempo={tempo} loopstart_tick={lstart} end_tick={tend} ===")
        for ci in range(len(offs)):
            real = [n for n in notes[ci] if n[4] == "note"]
            nums = [n[1] for n in real]
            rng = f"{min(nums)}..{max(nums)}" if nums else "-"
            print(f"  ch{ci} off=0x{offs[ci]:04X}: events={len(notes[ci])} notes={len(real)} rng={rng}")
