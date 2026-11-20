"""Identify which ROM sequence id corresponds to a reference VGM, by matching
melodic interval contours. Reference is used ONLY for identification/calibration
(per project policy); all ROM notes come from the decoded sequence.
"""
from __future__ import annotations
import sys
from romlib import load_rom
from spc_upload_sim import rebuild_aram
from decode_seq import read_record, parse_header
from play_channel import play_channel
from vgm_notes import parse_vgm_fm, channel_pitch_series


def intervals(seq):
    return [seq[i+1]-seq[i] for i in range(len(seq)-1)]


def best_match_score(query_iv, target_iv):
    """Best fraction of matching intervals (within +-1) over all alignments."""
    if len(target_iv) < 4 or len(query_iv) < 4:
        return 0.0
    L = min(len(query_iv), 64)
    q = query_iv[:L]
    best = 0.0
    for off in range(0, max(1, len(target_iv) - 4)):
        m = 0; cnt = 0
        for k in range(min(L, len(target_iv) - off)):
            cnt += 1
            if abs(q[k] - target_iv[off + k]) <= 1:
                m += 1
        if cnt >= 4:
            best = max(best, m / cnt)
    return best


def rom_song_contours(rom, aram_t, sid, max_events=6000):
    rec, _ = read_record(rom, sid)
    tempo, count, offs = parse_header(rec)
    chans = []
    for ci, off in enumerate(offs):
        try:
            notes, ls, le, total = play_channel(aram_t, rec, off, ci, max_events=max_events)
        except Exception as e:
            notes = []
        ser = [n[1] for n in notes if n[4] == "note"]
        chans.append((off, ser, total))
    return tempo, chans


def main():
    ref = sys.argv[1] if len(sys.argv) > 1 else "../refs/genesis-novel-vgm/07_pension_shupuru.vgm"
    ev, total = parse_vgm_fm(ref)
    # pick reference melody channel = FM channel with most notes
    from collections import Counter
    cnt = Counter(c for _, c, _ in ev)
    melch = cnt.most_common(1)[0][0]
    full = channel_pitch_series(ev, melch)

    def auto(s, p):
        n = len(s) - p
        if n < 8: return -1
        return sum(1 for i in range(n) if s[i] == s[i+p]) / n
    period = max(range(8, min(400, len(full)//2)), key=lambda p: auto(full, p))
    ref_ser = full[:period]
    ref_iv = intervals(ref_ser)
    print(f"reference {ref}: melody FM ch{melch}, loop={period} notes; query {len(ref_iv)} ivs")

    rom = load_rom()
    aram_t, _, _, _ = rebuild_aram(rom)
    results = []
    ids = [int(x,0) for x in sys.argv[2:]] if len(sys.argv) > 2 else range(0xC3)
    for sid in ids:
        tempo, chans = rom_song_contours(rom, aram_t, sid)
        bestc = 0.0; bestci = -1
        for ci, (off, ser, total) in enumerate(chans):
            sc = best_match_score(ref_iv, intervals(ser))
            if sc > bestc:
                bestc = sc; bestci = ci
        results.append((bestc, sid, bestci, len(chans)))
        print(f"  id 0x{sid:02X}: best ch{bestci} score={bestc:.3f}")
    results.sort(reverse=True)
    print("\n=== TOP MATCHES ===")
    for sc, sid, ci, nch in results[:10]:
        print(f"  id 0x{sid:02X} ch{ci} score={sc:.3f} ({nch} channels)")


if __name__ == "__main__":
    main()
