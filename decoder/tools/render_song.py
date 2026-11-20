"""Render a decoded Kamaitachi song to Genesis VGM + 3 mp3 variants
(full / backing / percussion-only). All notes come from the ROM sequence decode
via the real driver interpreter (play_song_multi, slave links honoured).

Melody/accompaniment -> YM2612 FM (broad-category patches).
Percussion          -> YM2612 DAC PCM, timbre from FluidR3 GM soundfont.
Tempo               -> ROM-derived: spt = 44100/(0.8*headerTempo).
Octave              -> calibrated to the reference VGM melody (reference only).
"""
from __future__ import annotations
import os, struct, subprocess, sys
from pathlib import Path
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from play_song_multi import play_song
from vgmlib import VGM, fm_program, fm_keyon, fm_keyoff, fm_set_freq, write_vgm
from seq_to_vgm import PATCH_LEAD, PATCH_STRINGS, PATCH_EPIANO, PATCH_BASS
from drums import get_drum, DAC_RATE
from vgm_notes import parse_vgm_fm, channel_pitch_series

VGM_RATE = 44100


def categorize(channels):
    """channels: list of note lists [(tick,num,dur,gate,kind)]. Return role map.
    Percussion = busy channel with few distinct pitches and a very steady rhythm
    (one duration dominates) — drum kit at fixed sample pitches (kick/snare/hat)."""
    from collections import Counter
    stats = []
    for ci, notes in enumerate(channels):
        nn = [n for n in notes if n[4] == "note" and n[1] > 0]
        nums = [n[1] for n in nn]; durs = [n[2] for n in nn]
        if not nums:
            stats.append((ci, 0, 0, 0, 0, 0, 0.0)); continue
        distinct = len(set(nums))
        domdur = Counter(durs).most_common(1)[0][1] / len(durs)
        stats.append((ci, len(nums), min(nums), max(nums), sum(nums)/len(nums), distinct, domdur))
    roles = {}
    used = set()
    for ci, n, lo, hi, avg, distinct, domdur in stats:
        is_perc = n >= 24 and distinct <= 6 and (hi - lo) <= 16 and (domdur >= 0.6 or (hi - lo) <= 3)
        if is_perc:
            roles.setdefault("perc", []).append(ci); used.add(ci)
    stats = [(ci, n, lo, hi, avg) for ci, n, lo, hi, avg, _, _ in stats]
    # melodic remaining
    rem = [(ci, n, lo, hi, avg) for ci, n, lo, hi, avg in stats if ci not in used and n > 0]
    if rem:
        # bass = lowest average
        bass = min(rem, key=lambda r: r[4]); roles["bass"] = bass[0]; used.add(bass[0])
        rem = [r for r in rem if r[0] != bass[0]]
    if rem:
        # melody = widest range
        mel = max(rem, key=lambda r: r[3] - r[2]); roles["melody"] = mel[0]; used.add(mel[0])
        rem = [r for r in rem if r[0] != mel[0]]
    roles["accomp"] = [r[0] for r in rem]
    return roles


def ref_melody_median(ref_vgm):
    ev, _ = parse_vgm_fm(ref_vgm)
    from collections import Counter
    cnt = Counter(c for _, c, _ in ev)
    if not cnt:
        return None
    ch = cnt.most_common(1)[0][0]
    ser = channel_pitch_series(ev, ch)
    return float(np.median(ser)) if ser else None


def build(channels, roles, loop_ticks, spt, base, variant, perc_name="chat"):
    """variant: 'full' | 'backing' | 'perc'. Returns (VGM, total_samples)."""
    v = VGM()
    has_perc = "perc" in roles
    # FM channels: melody=0, bass=1, accomp=2.. ; if percussion, ch5(=YM ch6) is DAC.
    max_acc = 3 if has_perc else 4
    fm_assign = {}; patches = {}; tladd = {}
    # per-part volume balance (carrier TL attenuation; bigger = quieter)
    VOL = {"melody": 2, "bass": 10, "accomp": 24}
    if "melody" in roles:
        fm_assign[roles["melody"]] = 0; patches[0] = PATCH_LEAD; tladd[0] = VOL["melody"]
    if "bass" in roles:
        fm_assign[roles["bass"]] = 1; patches[1] = PATCH_BASS; tladd[1] = VOL["bass"]
    acc_patches = [PATCH_EPIANO, PATCH_STRINGS, PATCH_EPIANO, PATCH_STRINGS]
    for k, ci in enumerate(roles.get("accomp", [])[:max_acc]):
        f = 2 + k
        fm_assign[ci] = f; patches[f] = acc_patches[k]; tladd[f] = VOL["accomp"]

    active_fm = set()
    if variant == "full":
        active_fm = set(fm_assign)
    elif variant == "backing":
        active_fm = {ci for ci in fm_assign if ci != roles.get("melody")}
    elif variant == "perc":
        active_fm = set()

    for ci in active_fm:
        f = fm_assign[ci]
        fm_program(v, f, patches[f], tl_add=tladd.get(f, 0))
    use_perc = variant in ("full", "backing", "perc") and has_perc
    if use_perc:
        v.ym0(0x2B, 0x80)   # DAC enable (FM ch6 -> DAC)

    # ---- gather timed events in VGM samples ----
    fm_events = []   # (sample, kind 0/1, fmch, midi)
    for ci in active_fm:
        f = fm_assign[ci]
        for (tk, num, dur, gate, kind) in channels[ci]:
            if kind != "note" or num <= 0 or tk >= loop_ticks:
                continue
            midi = max(20, min(100, num + base))
            on = int(tk * spt)
            off = int((tk + max(1, dur * gate // 255)) * spt)
            fm_events.append((on, 1, f, midi))
            fm_events.append((off, 0, f, midi))

    # percussion DAC track: {vgm_sample: dac_byte}
    dac = {}
    if use_perc:
        for ci in roles["perc"]:
            drum = get_drum(perc_name)
            step = VGM_RATE / DAC_RATE
            hits = [n for n in channels[ci] if n[4] == "note" and n[1] > 0 and n[0] < loop_ticks]
            for i, (tk, num, dur, gate, kind) in enumerate(hits):
                t0 = int(tk * spt)
                nxt = int(hits[i+1][0] * spt) if i+1 < len(hits) else t0 + len(drum)*step + 9
                for k, s in enumerate(drum):
                    t = t0 + int(k * step)
                    if t >= nxt: break
                    dac[t] = max(0, min(255, int(128 + (int(s) - 128) * 0.6)))
                end = min(t0 + int(len(drum)*step), int(nxt)-1)
                dac[end] = 0x80

    # merge
    events = [(t, 2 if False else 1, f, m) for (t, k, f, m) in fm_events]
    events = []
    for (t, k, f, m) in fm_events:
        events.append((t, 1 if k == 1 else 0, f, m))
    dac_events = sorted(dac.items())
    # unified timeline
    merged = []
    for (t, k, f, m) in events:
        merged.append((t, 1, (k, f, m)))
    for (t, b) in dac_events:
        merged.append((t, 0, b))    # dac first at same time
    merged.sort(key=lambda e: (e[0], e[1]))

    cur = 0
    for item in merged:
        t = item[0]
        if t > cur:
            v.wait(t - cur); cur = t
        if item[1] == 0:
            v.ym0(0x2A, item[2])               # DAC sample
        else:
            k, f, m = item[2]
            if k == 1:
                fm_keyoff(v, f); fm_set_freq(v, f, m); fm_keyon(v, f)
            else:
                fm_keyoff(v, f)
    tail = int(spt * 16)
    v.wait(tail); cur += tail
    v.end()
    return v, int(cur)


def to_mp3(vgm_path, fade=True):
    d = open(vgm_path, "rb").read()
    secs = struct.unpack_from("<I", d, 0x18)[0] / 44100.0
    mp3 = str(vgm_path).replace(".vgm", ".mp3")
    wav = str(vgm_path).replace(".vgm", ".tmp.wav")
    subprocess.run(["ffmpeg","-y","-loglevel","error","-t",f"{secs:.2f}","-i",str(vgm_path),wav], check=True)
    af = ["-af", f"afade=t=out:st={max(0,secs-2):.2f}:d=2"] if fade else []
    subprocess.run(["ffmpeg","-y","-loglevel","error","-i",wav]+af+["-codec:a","libmp3lame","-q:a","4",mp3], check=True)
    os.remove(wav)
    return mp3


def main():
    sid = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0x2B
    ref = sys.argv[2] if len(sys.argv) > 2 else "../refs/genesis-novel-vgm/07_pension_shupuru.vgm"
    out = Path("../out/audio/rom_music/pension"); out.mkdir(parents=True, exist_ok=True)

    tempo, offs, notes, _, tend = play_song(sid, max_ticks=8400)
    spt = VGM_RATE / (0.8 * tempo)
    roles = categorize(notes)
    # song loop = melody channel's own loop length (ROM-derived, via standalone play)
    from play_channel import play_channel
    from spc_upload_sim import rebuild_aram
    from decode_seq import read_record
    from romlib import load_rom
    _rom = load_rom(); _aram,_,_,_ = rebuild_aram(_rom); _rec,_ = read_record(_rom, sid)
    # song loop = longest master-channel loop (slaves give loop=0 standalone)
    loop_ticks = 0
    for _ci, _off in enumerate(offs):
        try:
            _n2, _l1, _l2, _lp = play_channel(_aram, _rec, _off, _ci, max_events=6000)
        except Exception:
            continue
        if _lp and _lp >= 8:
            loop_ticks = max(loop_ticks, _lp)
    if loop_ticks < 8:
        loop_ticks = max((n[0] for ci in range(len(offs)) for n in notes[ci] if n[4]=="note"), default=1)
    # octave calibration to reference melody
    rmed = ref_melody_median(ref) if ref and os.path.exists(ref) else None
    if "melody" in roles and rmed:
        mel_nums = [n[1] for n in notes[roles["melody"]] if n[4]=="note" and n[1]>0]
        base = int(round(rmed - np.median(mel_nums)))
    else:
        base = 36
    print(f"id 0x{sid:02X} tempo={tempo} spt={spt:.0f} loop_ticks={loop_ticks} "
          f"loop={loop_ticks*spt/VGM_RATE:.1f}s base={base}")
    print("roles:", roles)

    title = f"Kamaitachi 0x{sid:02X} pension shupuru"
    results = {}
    for variant in ("full", "backing", "perc"):
        v, total = build(notes, roles, loop_ticks, spt, base, variant)
        vp = out / f"07_pension_shupuru_{variant}.vgm"
        write_vgm(str(vp), v, total, f"{title} [{variant}]", "Kamaitachi no Yoru")
        mp3 = to_mp3(vp)
        results[variant] = mp3
        print(f"  {variant}: {vp.name} -> {Path(mp3).name} ({total/VGM_RATE:.1f}s)")
    return results


if __name__ == "__main__":
    main()
