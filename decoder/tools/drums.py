"""Render GM drum hits from a soundfont (soft synth) into short PCM samples for
YM2612 DAC percussion. Timbre sourced from FluidR3_GM.sf2 via fluidsynth."""
from __future__ import annotations
import os, struct, subprocess, tempfile, wave
import numpy as np

SF2 = "/usr/share/sounds/sf2/FluidR3_GM.sf2"
DAC_RATE = 11025   # PCM playback rate for the DAC stream

GM_DRUMS = {"kick": 36, "snare": 38, "chat": 42, "ohat": 46, "rim": 37, "shaker": 70}


def _midi_one_drum(note, path, length_ticks=60):
    # minimal type-0 MIDI: channel 10 (idx 9), one note
    def vlq(n):
        b = [n & 0x7F]; n >>= 7
        while n: b.insert(0, (n & 0x7F) | 0x80); n >>= 7
        return bytes(b)
    trk = b""
    trk += b"\x00" + bytes([0x99, note, 110])      # note on ch10
    trk += vlq(length_ticks) + bytes([0x89, note, 0])
    trk += b"\x00\xFF\x2F\x00"
    head = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 96)
    trkc = b"MTrk" + struct.pack(">I", len(trk)) + trk
    open(path, "wb").write(head + trkc)


def render_drum(name, dac_rate=DAC_RATE, max_ms=180):
    note = GM_DRUMS[name]
    with tempfile.TemporaryDirectory() as d:
        mid = os.path.join(d, "x.mid"); wav = os.path.join(d, "x.wav")
        _midi_one_drum(note, mid)
        subprocess.run(["fluidsynth", "-ni", "-g", "0.8", "-F", wav,
                        "-r", str(dac_rate), SF2, mid],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        w = wave.open(wav, "rb")
        n = w.getnframes(); ch = w.getnchannels(); sw = w.getsampwidth()
        raw = w.readframes(n); w.close()
        a = np.frombuffer(raw, dtype="<i2").astype(np.float32)
        if ch == 2:
            a = a.reshape(-1, 2).mean(axis=1)
    a = a[:int(dac_rate * max_ms / 1000)]
    if len(a):
        a = a / (np.abs(a).max() + 1e-9)
        # trim trailing near-silence
        thr = 0.02
        nz = np.where(np.abs(a) > thr)[0]
        if len(nz):
            a = a[:nz[-1] + 1]
    return a.astype(np.float32)


def to_dac_bytes(samples_f):
    """float[-1,1] -> uint8 centered at 0x80 for YM2612 DAC."""
    x = np.clip(samples_f, -1, 1)
    return (np.round(x * 127) + 128).astype(np.uint8)


_cache = {}
def get_drum(name):
    if name not in _cache:
        _cache[name] = to_dac_bytes(render_drum(name))
    return _cache[name]


if __name__ == "__main__":
    for nm in GM_DRUMS:
        d = get_drum(nm)
        print(f"{nm}: {len(d)} samples @ {DAC_RATE}Hz ({len(d)/DAC_RATE*1000:.0f}ms)")
