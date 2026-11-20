"""Shortlist ROM song ids matching a reference VGM by ABSOLUTE loop duration.

The fan reference notes diverge too much for contour matching, but loop DURATION
is reliable (ROM tempo is exactly derivable). This produces a ranked shortlist;
final pick should be confirmed by ear (multiple BGM can share a loop length).

  loop_seconds = loop_ticks / (0.8 * headerTempoByte)     [Timer0 = 200 Hz]

Usage: python3 tools/identify_song.py refs/genesis-novel-vgm/07_pension_shupuru.vgm
"""
from __future__ import annotations
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from romlib import load_rom
from spc_upload_sim import rebuild_aram
from decode_seq import read_record, parse_header
from play_channel import play_channel
from vgm_notes import parse_vgm_fm, channel_pitch_series

MUSIC_IDS = list(range(0x00, 0x3D))   # 0x00-0x3C are multi-channel BGM; 0x3D+ mostly SFX


def reference_loop_seconds(vgm_path):
    """Measure one melodic loop length (s) of a reference VGM via autocorrelation."""
    ev, _ = parse_vgm_fm(vgm_path)
    from collections import Counter
    cnt = Counter(c for _, c, _ in ev)
    if not cnt:
        return None
    ch = cnt.most_common(1)[0][0]
    series = [(t, n) for t, c, n in ev if c == ch]
    pit = [n for _, n in series]

    def auto(p):
        m = len(pit) - p
        return sum(1 for i in range(m) if pit[i] == pit[i+p]) / m if m >= 8 else -1
    period = max(range(8, min(400, len(pit)//2)), key=auto)
    return (series[period][0] - series[0][0]) / 44100.0


def rom_song_loop_seconds(rom, aram_t, sid):
    """Loop seconds = (melody-ish channel's loop ticks) / (0.8 * tempoByte)."""
    rec, _ = read_record(rom, sid)
    tempo, count, offs = parse_header(rec)
    best = 0
    for ci, off in enumerate(offs):
        try:
            notes, ls, le, total = play_channel(aram_t, rec, off, ci, max_events=4000)
        except Exception:
            continue
        nn = sum(1 for n in notes if n[4] == "note")
        if 8 <= nn <= 800:
            best = max(best, total)
    return (best / (0.8 * tempo)) if tempo else 0, tempo, best


def main():
    ref = sys.argv[1]
    target = reference_loop_seconds(ref)
    print(f"reference {os.path.basename(ref)}: loop ≈ {target:.1f}s")
    rom = load_rom()
    aram_t, _, _, _ = rebuild_aram(rom)
    rows = []
    for sid in MUSIC_IDS:
        sec, tempo, lt = rom_song_loop_seconds(rom, aram_t, sid)
        if sec > 0:
            rows.append((abs(sec - target), sec, sid, tempo, lt))
    rows.sort()
    print(f"\n{'rank':>4} {'id':>5} {'loop_s':>7} {'Δs':>6} {'tempo':>5}")
    for i, (d, sec, sid, tempo, lt) in enumerate(rows[:12]):
        print(f"{i+1:>4} 0x{sid:02X} {sec:>6.1f}s {d:>5.1f} {tempo:>5}")
    print("\nConfirm the top candidate(s) by ear (render with tools/render_song.py <id>).")


if __name__ == "__main__":
    main()
