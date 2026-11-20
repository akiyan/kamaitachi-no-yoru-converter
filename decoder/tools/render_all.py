"""Batch-render every BGM track (ids 0x00-0x3C) to a full-mix VGM + mp3, plus a
catalog. Lets you browse the whole soundtrack and identify songs by ear.

Each song: standalone-decode to find the melody channel + its loop length, then
multi-channel decode (slave links) for one loop, categorize, render full mix.
Octave auto-centred (no per-song reference). Run with the venv python.
"""
from __future__ import annotations
import os, sys, struct, traceback
from pathlib import Path
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from romlib import load_rom
from spc_upload_sim import rebuild_aram
from decode_seq import read_record, parse_header
from play_channel import play_channel
from play_song_multi import play_song
from render_song import categorize, build, to_mp3
from vgmlib import write_vgm

VGM_RATE = 44100
OUT = Path("../out/audio/rom_music/all")
MUSIC_IDS = list(range(0x00, 0x3D))


def melody_and_loop(aram_t, rec, offs):
    """Pick melody channel (widest-range master) and its loop length, standalone."""
    best = None
    for ci, off in enumerate(offs):
        try:
            notes, ls, le, loop = play_channel(aram_t, rec, off, ci, max_events=5000)
        except Exception:
            continue
        nums = [n[1] for n in notes if n[4] == "note" and n[1] > 0]
        if len(nums) < 6:
            continue
        rng = max(nums) - min(nums)
        if rng <= 3 or loop < 8:          # percussion-like or no real loop -> skip
            continue
        score = rng
        if best is None or score > best[0]:
            best = (score, ci, loop, float(np.median(nums)))
    return best   # (range, ci, loop_ticks, median) or None


def render_track(sid, rom, aram_t, full_only=True):
    rec, _ = read_record(rom, sid)
    tempo, count, offs = parse_header(rec)
    info = melody_and_loop(aram_t, rec, offs)
    if not info or not tempo:
        return None
    _, mel_ci, loop_ticks, mel_med = info
    if loop_ticks < 8:
        return None
    spt = VGM_RATE / (0.8 * tempo)
    notes = play_song(sid, max_ticks=loop_ticks + 400)[2]
    roles = categorize(notes)
    base = int(round(72 - mel_med))       # centre melody around ~C5
    OUT.mkdir(parents=True, exist_ok=True)
    variants = ("full",) if full_only else ("full", "backing", "perc")
    paths = {}
    for variant in variants:
        v, total = build(notes, roles, loop_ticks, spt, base, variant)
        vp = OUT / f"song_{sid:02X}_{variant}.vgm"
        write_vgm(str(vp), v, total, f"Kamaitachi BGM 0x{sid:02X}", "Kamaitachi no Yoru")
        paths[variant] = to_mp3(vp)
    return {"id": sid, "tempo": tempo, "loop_s": loop_ticks*spt/VGM_RATE,
            "roles": roles, "paths": paths}


def main():
    rom = load_rom()
    aram_t, _, _, _ = rebuild_aram(rom)
    ids = [int(x, 0) for x in sys.argv[1:]] or MUSIC_IDS
    catalog = []
    for sid in ids:
        try:
            r = render_track(sid, rom, aram_t)
        except Exception:
            print(f"id 0x{sid:02X}: ERROR\n{traceback.format_exc().splitlines()[-1]}")
            continue
        if not r:
            print(f"id 0x{sid:02X}: skipped (no melodic loop)")
            continue
        catalog.append(r)
        nch = len(r["roles"].get("accomp", [])) + sum(1 for k in ("melody","bass") if k in r["roles"])
        perc = "perc" if "perc" in r["roles"] else "-"
        print(f"id 0x{sid:02X}: {r['loop_s']:5.1f}s tempo={r['tempo']:3d} "
              f"roles(mel={r['roles'].get('melody')},bass={r['roles'].get('bass')},"
              f"acc={r['roles'].get('accomp')},{perc}) -> {Path(r['paths']['full']).name}")
    # write a simple catalog
    lines = ["# Kamaitachi BGM catalog (full-mix renders from ROM sequence)",
             "# id   loop_s  tempo  melody bass accomp perc  file"]
    for r in catalog:
        lines.append(f"0x{r['id']:02X}  {r['loop_s']:6.1f}  {r['tempo']:5d}  "
                     f"{r['roles'].get('melody')!s:>4} {r['roles'].get('bass')!s:>4} "
                     f"{r['roles'].get('accomp')!s:>8} {'Y' if 'perc' in r['roles'] else '-':>4}  "
                     f"{Path(r['paths']['full']).name}")
    (OUT / "catalog.txt").write_text("\n".join(lines) + "\n")
    print(f"\nwrote {OUT}/catalog.txt  ({len(catalog)} tracks)")


if __name__ == "__main__":
    main()
