"""Parse a VGM (YM2612 + SN76489) into per-channel note-on events.
Used only as an external reference for identifying / calibrating songs.
"""
from __future__ import annotations
import struct, math


def parse_vgm_fm(path, max_samples=None):
    d = open(path, "rb").read()
    data_off = struct.unpack_from("<I", d, 0x34)[0]
    start = 0x34 + data_off if data_off else 0x40
    ym_clk = struct.unpack_from("<I", d, 0x2C)[0] or 7670453
    i = start
    t = 0
    fnum = [0]*6     # per FM channel fnum (14-bit: block<<11 | f)
    block = [0]*6
    fl = [0]*6
    events = []      # (sample_time, ch, note_number)
    keyon = [False]*6

    def note_of(ch):
        f = fnum[ch]; b = block[ch]
        if f == 0: return None
        # YM2612: freq = fnum * clock / (144 * 2^(20-block))
        freq = f * (ym_clk/144.0) / (2 ** (20 - b))
        if freq <= 0: return None
        return 69 + 12*math.log2(freq/440.0)

    n = len(d)
    while i < n:
        c = d[i]; i += 1
        if c == 0x52 or c == 0x53:        # YM2612 port0/port1
            reg = d[i]; val = d[i+1]; i += 2
            base = 0 if c == 0x52 else 3
            if reg == 0x28:
                ch = val & 0x07
                chmap = {0:0,1:1,2:2,4:3,5:4,6:5}
                if ch in chmap:
                    cc = chmap[ch]
                    on = (val & 0xF0) != 0
                    if on and not keyon[cc]:
                        nt = note_of(cc)
                        if nt is not None:
                            events.append((t, cc, nt))
                    keyon[cc] = on
            elif 0xA0 <= reg <= 0xA2:
                fl[base + (reg-0xA0)] = val
            elif 0xA4 <= reg <= 0xA6:
                ch = base + (reg-0xA4)
                block[ch] = (val >> 3) & 7
                fnum[ch] = ((val & 7) << 8) | fl[ch]
        elif c == 0x50:                    # PSG
            i += 1
        elif c == 0x61:
            t += struct.unpack_from("<H", d, i)[0]; i += 2
        elif c == 0x62:
            t += 735
        elif c == 0x63:
            t += 882
        elif 0x70 <= c <= 0x7F:
            t += (c & 0x0F) + 1
        elif 0x80 <= c <= 0x8F:
            t += (c & 0x0F)                # YM2612 DAC + wait
        elif c == 0x67:                    # data block: skip
            i += 1; typ = d[i]; i += 1
            sz = struct.unpack_from("<I", d, i)[0]; i += 4 + sz
        elif c == 0xE0:                    # seek PCM
            i += 4
        elif c == 0x66:
            break
        elif c in (0x90,):
            i += 4
        elif c == 0x91:
            i += 4
        elif c == 0x92:
            i += 5
        elif c == 0x93:
            i += 10
        elif c == 0x94:
            i += 1
        elif c == 0x95:
            i += 4
        else:
            pass
        if max_samples and t > max_samples:
            break
    return events, t


def channel_pitch_series(events, ch):
    return [round(n) for (t, c, n) in events if c == ch]


if __name__ == "__main__":
    import sys
    ev, total = parse_vgm_fm(sys.argv[1])
    print(f"total samples {total} ({total/44100:.2f}s) note-events {len(ev)}")
    from collections import Counter
    per = Counter(c for _,c,_ in ev)
    for ch in range(6):
        ser = channel_pitch_series(ev, ch)
        if ser:
            print(f" FM ch{ch}: {len(ser)} notes range {min(ser)}..{max(ser)}  first: {ser[:24]}")
