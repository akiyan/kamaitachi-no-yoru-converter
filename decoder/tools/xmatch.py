"""Cross-match all 4 available reference VGMs against all ROM songs (fast
standalone per-channel contours) to triangulate identities. Reference is used
only for identification (per policy)."""
from __future__ import annotations
import glob, json, os
from romlib import load_rom
from spc_upload_sim import rebuild_aram
from decode_seq import read_record, parse_header
from play_channel import play_channel
from vgm_notes import parse_vgm_fm, channel_pitch_series


def iv(s): return [s[i+1]-s[i] for i in range(len(s)-1)]


def loop_period(pit, lo=8, hi=400):
    def auto(p):
        n = len(pit) - p
        return sum(1 for i in range(n) if pit[i] == pit[i+p]) / n if n >= 8 else -1
    if len(pit) < 2*lo: return len(pit)
    return max(range(lo, min(hi, len(pit)//2)), key=auto)


def best_run(q, t):
    if len(t) < 6 or len(q) < 6: return 0.0
    best = 0.0
    for o in range(max(1, len(t)-6)):
        m = c = 0
        for k in range(min(len(q), len(t)-o)):
            c += 1
            if abs(q[k]-t[o+k]) <= 1: m += 1
        if c >= 8: best = max(best, m/c)
    return best


def build_rom_cache(path="/tmp/rom_contours.json"):
    if os.path.exists(path):
        return json.load(open(path))
    rom = load_rom(); aram_t,_,_,_ = rebuild_aram(rom)
    cache = {}
    for sid in range(0xC3):
        try:
            rec,_ = read_record(rom, sid)
            tempo,cnt,offs = parse_header(rec)
        except Exception:
            continue
        chans = []
        for ci,off in enumerate(offs):
            try:
                notes,ls,le,total = play_channel(aram_t, rec, off, ci, max_events=4000)
            except Exception:
                notes = []
            ser = [n[1] for n in notes if n[4]=='note']
            chans.append(ser)
        cache[str(sid)] = {"tempo": tempo, "chans": chans}
    json.dump(cache, open(path,"w"))
    return cache


def main():
    cache = build_rom_cache()
    refs = {}
    for f in sorted(glob.glob("../refs/genesis-novel-vgm/*.vgm")):
        if "_FM6" in f: continue
        name = os.path.basename(f)
        ev,_ = parse_vgm_fm(f)
        from collections import Counter
        cnt = Counter(c for _,c,_ in ev)
        if not cnt: continue
        # use all FM channels as queries
        qs = []
        for ch,_n in cnt.most_common():
            ser = channel_pitch_series(ev, ch)
            P = loop_period(ser)
            qs.append(iv(ser[:P]))
        refs[name] = qs

    for name, qs in refs.items():
        scored = []
        for sid, d in cache.items():
            best = 0.0; bch = -1
            for ci, ser in enumerate(d["chans"]):
                t = iv(ser)
                s = max((best_run(q, t) for q in qs), default=0.0)
                if s > best: best = s; bch = ci
            scored.append((best, int(sid), bch))
        scored.sort(reverse=True)
        print(f"\n### {name}")
        for s, sid, ch in scored[:8]:
            print(f"   id 0x{sid:02X} ch{ch} score={s:.3f}")


if __name__ == "__main__":
    main()
