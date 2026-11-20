"""ROM sequence -> Standard MIDI File -> mp3 (via fluidsynth + GM soundfont).

Inserts a MIDI intermediate between the ROM decode and the audio. Notes/timing
come 100% from the ROM sequence (play_song_multi, slave links honoured); GM
programs are assigned by broad instrument category; octave calibrated to the
reference VGM. Per-part balance via velocity + CC7 channel volume.
"""
from __future__ import annotations
import os, sys, subprocess
from pathlib import Path
import numpy as np
import mido

sys.path.insert(0, os.path.dirname(__file__))
from play_song_multi import play_song
from play_channel import play_channel
from spc_upload_sim import rebuild_aram
from decode_seq import read_record, parse_header
from romlib import load_rom
from render_song import categorize, ref_melody_median

SF2 = "/usr/share/sounds/sf2/FluidR3_GM.sf2"
PPQ = 480
TICKS_PER_SEC = PPQ            # with 60 BPM (1 beat = 1 s), 1 MIDI tick = 1/PPQ s

# broad-category GM programs (0-based)
GM = {"melody": 73,           # Flute
      "bass": 32,             # Acoustic Bass
      "accomp": [48, 89, 48, 89],  # Strings / Warm Pad
      "perc": 0}
VEL = {"melody": 102, "bass": 90, "accomp": 66}
CC7 = {"melody": 118, "bass": 102, "accomp": 74}
GM_DRUM_NOTE = {"kick": 36, "snare": 38, "chat": 42}


def song_loop_ticks(aram, rec, offs):
    loop = 0
    for ci, off in enumerate(offs):
        try:
            _, _, _, lp = play_channel(aram, rec, off, ci, max_events=6000)
        except Exception:
            continue
        if lp and lp >= 8:
            loop = max(loop, lp)
    return loop


def build_midi(sid, ref=None, loops=1):
    rom = load_rom(); aram, _, _, _ = rebuild_aram(rom)
    rec, _ = read_record(rom, sid); tempo, cnt, offs = parse_header(rec)
    _, _, notes, _, _ = play_song(sid, max_ticks=9000)
    roles = categorize(notes)
    loop_ticks = song_loop_ticks(aram, rec, offs) or \
        max((n[0] for ci in range(len(offs)) for n in notes[ci] if n[4] == "note"), default=1)
    sec_per_tick = 1.0 / (0.8 * tempo)        # ROM tick -> seconds (Timer0 200Hz)

    # octave calibration to reference melody
    if ref and os.path.exists(ref) and "melody" in roles:
        rmed = ref_melody_median(ref)
        mel = [n[1] for n in notes[roles["melody"]] if n[4] == "note" and n[1] > 0]
        base = int(round(rmed - np.median(mel))) if mel and rmed else 36
    else:
        base = 36

    # --- detect a melody split across voices: high-register channels that the
    #     categoriser put in "accomp" but which barely overlap the melody in time
    #     (they alternate = one line shared by 2 voices). Merge them into melody.
    def chan_notes(ci):
        return [(n[0], n[0] + n[2], n[1]) for n in notes[ci]
                if n[4] == "note" and n[1] > 0 and n[0] < loop_ticks]

    def active(iv):
        return sum(b - a for a, b, _ in iv)

    def overlap(iv1, iv2):
        return sum(max(0, min(b, d) - max(a, c)) for a, b, _ in iv1 for c, d, _ in iv2)

    melody_chs = []
    if "melody" in roles:
        m0 = roles["melody"]; melody_chs = [m0]
        m_iv = chan_notes(m0)
        m_avg = float(np.mean([p for _, _, p in m_iv])) if m_iv else 0
        for ci in list(roles.get("accomp", [])):
            iv = chan_notes(ci)
            if not iv:
                continue
            avg = float(np.mean([p for _, _, p in iv]))
            ov = overlap(m_iv, iv) / (min(active(m_iv), active(iv)) or 1)
            if abs(avg - m_avg) <= 7 and ov < 0.20:
                melody_chs.append(ci)
        roles["accomp"] = [c for c in roles.get("accomp", []) if c not in melody_chs]

    # part -> (source channels, midi channel, gm program, velocity, cc7)
    parts = []
    if melody_chs:
        parts.append((melody_chs, 0, GM["melody"], VEL["melody"], CC7["melody"]))
    if "bass" in roles:
        parts.append(([roles["bass"]], 1, GM["bass"], VEL["bass"], CC7["bass"]))
    for k, ci in enumerate(roles.get("accomp", [])[:4]):
        parts.append(([ci], 2 + k, GM["accomp"][k % len(GM["accomp"])], VEL["accomp"], CC7["accomp"]))
    perc_chs = roles.get("perc", [])

    mid = mido.MidiFile(ticks_per_beat=PPQ)
    meta = mido.MidiTrack(); mid.tracks.append(meta)
    meta.append(mido.MetaMessage("set_tempo", tempo=1_000_000, time=0))   # 60 BPM

    def s2t(sec):
        return int(round(sec * TICKS_PER_SEC))

    # one MIDI track per part; a part may merge several source channels
    for src_chs, mch, prog, vel, vol in parts:
        trk = mido.MidiTrack(); mid.tracks.append(trk)
        trk.append(mido.Message("program_change", channel=mch, program=prog, time=0))
        trk.append(mido.Message("control_change", channel=mch, control=7, value=vol, time=0))
        evs = []
        for ci in src_chs:
            for L in range(loops):
                toff = L * loop_ticks
                for (tk, num, dur, gate, kind) in notes[ci]:
                    if kind != "note" or num <= 0 or tk >= loop_ticks:
                        continue
                    on = s2t((tk + toff) * sec_per_tick)
                    off = s2t((tk + toff + max(1, dur * gate // 255)) * sec_per_tick)
                    m = max(0, min(127, num + base))
                    evs.append((on, "on", mch, m, vel))
                    evs.append((max(on + 1, off), "off", mch, m, 0))
        evs.sort(key=lambda e: (e[0], 0 if e[1] == "off" else 1))
        prev = 0
        for t, kind, mch2, m, vv in evs:
            dt = t - prev; prev = t
            if kind == "on":
                trk.append(mido.Message("note_on", channel=mch2, note=m, velocity=vv, time=dt))
            else:
                trk.append(mido.Message("note_off", channel=mch2, note=m, velocity=0, time=dt))

    # percussion -> GM channel 9 (drums). Map each ROM sample-pitch (sorted low->high)
    # to a GM drum: lowest=kick, then snare, closed-hat, open-hat, ...
    DRUM_BY_RANK = [36, 38, 42, 46, 39, 37, 49]   # kick, snare, chat, ohat, clap, rim, crash
    for ci in perc_chs:
        trk = mido.MidiTrack(); mid.tracks.append(trk)
        pitches = sorted({n[1] for n in notes[ci]
                          if n[4] == "note" and n[1] > 0 and n[0] < loop_ticks})
        pmap = {p: DRUM_BY_RANK[min(i, len(DRUM_BY_RANK)-1)] for i, p in enumerate(pitches)}
        evs = []
        for L in range(loops):
            toff = L * loop_ticks
            for (tk, num, dur, gate, kind) in notes[ci]:
                if kind != "note" or num <= 0 or tk >= loop_ticks:
                    continue
                evs.append((s2t((tk + toff) * sec_per_tick), pmap.get(num, 42)))
        evs.sort()
        prev = 0
        for t, dn in evs:
            dt = max(0, t - prev)
            trk.append(mido.Message("note_on", channel=9, note=dn, velocity=96, time=dt))
            trk.append(mido.Message("note_off", channel=9, note=dn, velocity=0, time=20))
            prev = t + 20
    return mid, roles, base, loop_ticks * sec_per_tick * loops


def render(sid, ref=None, loops=1, name="07_pension_shupuru", outdir="../out/audio/rom_music/midi"):
    mid, roles, base, dur = build_midi(sid, ref, loops)
    out = Path(outdir); out.mkdir(parents=True, exist_ok=True)
    midp = out / f"{name}.mid"
    mid.save(str(midp))
    wav = out / f"{name}.wav"; mp3 = out / f"{name}.mp3"
    subprocess.run(["fluidsynth", "-ni", "-g", "0.9", "-F", str(wav), "-r", "44100", SF2, str(midp)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav),
                    "-codec:a", "libmp3lame", "-q:a", "4", str(mp3)], check=True)
    os.remove(wav)
    print(f"id 0x{sid:02X} roles={roles} base={base} dur={dur:.1f}s")
    print(f"  -> {midp}\n  -> {mp3}")
    return midp, mp3


if __name__ == "__main__":
    sid = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0x00
    ref = sys.argv[2] if len(sys.argv) > 2 else "../refs/genesis-novel-vgm/07_pension_shupuru.vgm"
    render(sid, ref)
