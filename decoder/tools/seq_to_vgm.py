"""Render a decoded Kamaitachi song (master channels) to a Genesis VGM.

Notes come 100% from the ROM sequence decode (play_channel). Pitch/timing are
the ROM's; instruments are assigned by broad category. Slave channels that run
away when played standalone are skipped here (handled later).
"""
from __future__ import annotations
import sys, subprocess
from pathlib import Path
from romlib import load_rom
from spc_upload_sim import rebuild_aram
from decode_seq import read_record, parse_header
from play_channel import play_channel
from vgmlib import VGM, VGM_RATE, fm_program, fm_keyon, fm_keyoff, fm_set_freq, write_vgm

# broad-category FM patches (operator params kept simple but audible)
PATCH_EPIANO = {"alg":2,"fb":5,"ops":[
    {"mul":1,"tl":34,"ar":31,"dr":12,"sl":6,"sr":4,"rr":7},
    {"mul":1,"tl":10,"ar":31,"dr":10,"sl":2,"sr":3,"rr":7},
    {"mul":3,"tl":40,"ar":31,"dr":12,"sl":6,"sr":4,"rr":7},
    {"mul":1,"tl":4, "ar":31,"dr":8, "sl":2,"sr":2,"rr":7}]}
PATCH_STRINGS = {"alg":4,"fb":3,"ops":[
    {"mul":1,"tl":30,"ar":18,"dr":6,"sl":8,"sr":2,"rr":5},
    {"mul":1,"tl":12,"ar":16,"dr":4,"sl":4,"sr":1,"rr":5},
    {"mul":1,"tl":34,"ar":18,"dr":6,"sl":8,"sr":2,"rr":5},
    {"mul":1,"tl":8, "ar":16,"dr":4,"sl":4,"sr":1,"rr":5}]}
PATCH_BASS = {"alg":2,"fb":6,"ops":[
    {"mul":0,"tl":24,"ar":31,"dr":10,"sl":4,"sr":3,"rr":8},
    {"mul":1,"tl":6, "ar":31,"dr":8, "sl":2,"sr":2,"rr":8},
    {"mul":1,"tl":30,"ar":31,"dr":10,"sl":4,"sr":3,"rr":8},
    {"mul":1,"tl":2, "ar":31,"dr":6, "sl":2,"sr":2,"rr":8}]}
PATCH_LEAD = {"alg":4,"fb":4,"ops":[
    {"mul":1,"tl":28,"ar":31,"dr":8,"sl":6,"sr":2,"rr":6},
    {"mul":2,"tl":8, "ar":31,"dr":6,"sl":3,"sr":1,"rr":6},
    {"mul":1,"tl":32,"ar":31,"dr":8,"sl":6,"sr":2,"rr":6},
    {"mul":1,"tl":4, "ar":31,"dr":6,"sl":3,"sr":1,"rr":6}]}
PATCHES = [PATCH_LEAD, PATCH_STRINGS, PATCH_EPIANO, PATCH_BASS, PATCH_STRINGS, PATCH_EPIANO]


def get_channels(seq_id, max_events=4000):
    rom = load_rom()
    aram_t, _, _, _ = rebuild_aram(rom)
    rec, _ = read_record(rom, seq_id)
    tempo, count, offs = parse_header(rec)
    chans = []
    for ci, off in enumerate(offs):
        try:
            notes, ls, le, total = play_channel(aram_t, rec, off, ci, max_events=max_events)
        except Exception:
            notes, total = [], 0
        chans.append({"off": off, "notes": notes, "total": total})
    return tempo, chans


def is_master(ch):
    n = sum(1 for x in ch["notes"] if x[4] == "note")
    return 4 <= n <= 600 and ch["total"] > 0


def render(seq_id, out_dir="../out/audio/rom_music", samples_per_tick=430.0,
           note_base=23, loops=2, only_channels=None):
    tempo, chans = get_channels(seq_id)
    masters = [ci for ci, ch in enumerate(chans)
               if is_master(ch) and (only_channels is None or ci in only_channels)]
    masters = masters[:6]
    # build event list (sample, kind, bytes) by emulating VGM commands
    v = VGM()
    for i, ci in enumerate(masters):
        fm_program(v, i, PATCHES[i % len(PATCHES)])

    # gather note on/off as timed events
    loop_ticks = max((chans[ci]["total"] for ci in masters), default=0)
    events = []  # (tick, order, callable)
    for i, ci in enumerate(masters):
        for (tk, num, dur, gate, kind) in chans[ci]["notes"]:
            if kind != "note" or num <= 0 or tk >= loop_ticks:
                continue
            midi = max(24, min(96, num + note_base))
            on = tk
            off = tk + max(1, int(dur * (gate / 255.0)))
            events.append((on, 1, i, midi))
            events.append((off, 0, i, midi))
    if loops > 1:
        base = list(events)
        for L in range(1, loops):
            for (t, k, i, m) in base:
                events.append((t + L*loop_ticks, k, i, m))
    events.sort(key=lambda e: (e[0], e[1]))

    cur = 0
    loop_mark_tick = loop_ticks  # mark loop at start of 2nd iteration
    marked = False
    for (t, k, i, m) in events:
        if not marked and t >= loop_mark_tick and loops > 1:
            # flush wait up to here then mark
            dt = t*samples_per_tick - cur
            if dt > 0:
                v.wait(dt); cur += dt
            v.mark_loop(); marked = True
        target = t * samples_per_tick
        if target > cur:
            v.wait(target - cur); cur = target
        if k == 1:
            fm_keyoff(v, i); fm_set_freq(v, i, m); fm_keyon(v, i)
        else:
            fm_keyoff(v, i)
    v.wait(int(samples_per_tick*8))
    cur += int(samples_per_tick*8)
    v.end()
    total_samples = int(cur)
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    vgm_path = out / f"song_{seq_id:02X}.vgm"
    write_vgm(str(vgm_path), v, total_samples, f"Kamaitachi song 0x{seq_id:02X}", "Kamaitachi no Yoru")
    return vgm_path, masters, loop_ticks, tempo


def to_mp3(vgm_path, fade=True):
    import struct
    d = open(vgm_path, "rb").read()
    total = struct.unpack_from("<I", d, 0x18)[0]
    secs = total / 44100.0
    mp3 = str(vgm_path).replace(".vgm", ".mp3")
    wav = str(vgm_path).replace(".vgm", ".wav")
    # input-side -t caps libgme's looping; render to wav first.
    subprocess.run(["ffmpeg","-y","-loglevel","error","-t", f"{secs:.2f}",
                    "-i", str(vgm_path), wav], check=True)
    af = ["-af", f"afade=t=out:st={max(0,secs-1.5):.2f}:d=1.5"] if fade else []
    subprocess.run(["ffmpeg","-y","-loglevel","error","-i", wav] + af + [mp3], check=True)
    import os; os.remove(wav)
    return mp3


if __name__ == "__main__":
    ids = [int(x,0) for x in sys.argv[1:]] or [0x00]
    for sid in ids:
        vgm, masters, lt, tempo = render(sid)
        mp3 = to_mp3(vgm)
        print(f"id 0x{sid:02X}: masters={masters} loop_ticks={lt} tempo={tempo} -> {mp3}")
