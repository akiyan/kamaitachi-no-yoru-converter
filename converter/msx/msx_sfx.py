#!/usr/bin/env python3
"""MSX sound effects: the Game Gear's PSG effects (gg_sfx) on the MSX's AY-3-8910 (docs/msx.md).

gg_sfx traces the ROM's effects on the source's sound driver and turns them into SN76489 register
changes a frame (squares 0-2: period and attenuation; the noise: its control and attenuation). This
module reads those streams back and writes them for the AY:

- a square's period is the same number (both chips divide 3579545 / 32 = 1789773 / 16);
- the SN's 2 dB attenuation steps become AY volumes of about 3 dB a step (15 - round(a x 2/3); 15 is off),
  lowered by data/audio/msx-sfx.json's level_steps (and the noise by noise_steps more), per effect when
  its `sounds` names it (the logical sound ID);
- the noise goes on one channel the effect does not use for a square (B, A, then C), white, at the AY
  noise period nearest the SN's shift rate (rates 0-2: 16, 31, 31; following square 2: its period, up
  to 31), and the mixer (register 7) turns on that channel's noise and the squares' tones.

The effects that gg_sfx plays as PCM (the screams) are not played yet: their waits keep their length.

Stream (music.c plays it beside the song, a group a frame):
  0x40 | r, v    write v to AY register r (0-10; in 7 only the effect's channels' bits count)
  0x80 | n       end of the group; the next group plays n frames later (1-125)
  0xFD           a looping effect goes on from its loop point (SFX_SOUNDS)
  0xFE           continue at the start of the next bank
  0xFF           a one-shot effect ends
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / 'data/audio/msx-sfx.json'
sys.path[:0] = [str(ROOT / 'converter/gg')]
import gg_sfx  # noqa: E402

BANK = 0x4000
PSG = 0x40
WAIT, WAIT_MAX, LOOP, NEXT_BANK, END = 0x80, 125, 0xFD, 0xFE, 0xFF
NOISE_PERIODS = {0: 16, 1: 31, 2: 31}
GG_WAIT_MAX, GG_LOOP, GG_NEXT_BANK = 0x7E, 0x00, 0x7F


def gg_frames(data, start, loop=None):
    """An effect's SN register changes a frame from gg_sfx's stream at `start` (an offset in sfx.bin),
    and the frame its loop point (offset `loop`) falls on, or None."""
    frames, current, pos, loop_frame = [], {}, start, None
    while True:
        if pos == loop and loop_frame is None:
            loop_frame = len(frames)
        b = data[pos]
        if b == GG_LOOP:
            if current:
                frames.append(current)
            return frames, loop_frame
        if b == GG_NEXT_BANK:
            pos = (pos // BANK + 1) * BANK
            continue
        if b <= GG_WAIT_MAX:
            frames.append(current)
            frames += [{}] * (b - 1)
            current, pos = {}, pos + 1
            continue
        register = (b >> 4) & 7
        if register in (0, 2, 4):
            current[register] = (b & 15) | data[pos + 1] << 4
            pos += 2
        else:
            current[register] = b & 15
            pos += 1


def volume(attenuation, lower=0):
    """An SN attenuation (2 dB steps, 15 off) as an AY volume (about 3 dB steps), `lower` steps lower."""
    return 0 if attenuation >= 15 else max(0, 15 - round(attenuation * 2 / 3) - lower)


def ay_frames(frames, level_steps=0, noise_steps=0):
    """[{AY register: value}] for the SN changes, and the mask of the AY channels the effect uses.
    level_steps lowers every channel, noise_steps the noise more (data/audio/msx-sfx.json)."""
    state = {}
    tones = {c for f in frames for c in range(3) if 2 * c in f or (2 * c + 1 in f and f[2 * c + 1] < 15)}
    noisy = any(7 in f and f[7] < 15 for f in frames)
    noise_channel = next((c for c in (1, 0, 2) if c not in tones), 0) if noisy else None
    used = tones | ({noise_channel} if noisy else set())
    out, written = [], {}
    for f in frames:
        state.update(f)
        regs = {}
        for c in tones:
            if 2 * c in state:
                regs[2 * c] = state[2 * c] & 0xFF
                regs[2 * c + 1] = state[2 * c] >> 8
        level = {c: volume(state.get(2 * c + 1, 15), level_steps) for c in tones}
        mixer = 0
        if noisy:
            control = state.get(6, 0)
            rate = control & 3
            regs[6] = NOISE_PERIODS[rate] if rate < 3 else max(1, min(31, state.get(4, 31)))
            noise_level = volume(state.get(7, 15), level_steps + noise_steps)
            level[noise_channel] = max(level.get(noise_channel, 0), noise_level)
            if noise_level:
                mixer |= 1 << (3 + noise_channel)
        for c in tones:
            if level.get(c):
                mixer |= 1 << c
        regs[7] = 0x3F & ~mixer                # AY: a bit clear turns that tone or noise on
        for c in used:
            regs[8 + c] = level.get(c, 0)
        changed = {r: v for r, v in regs.items() if written.get(r) != v}
        written.update(changed)
        out.append(changed)
    return out, sum(1 << c for c in used)


def items(changes, loop_frame):
    """Stream items of an effect; None marks its loop point (pack() records it)."""
    out, group, wait = [], bytearray(), 0
    for k, changed in enumerate(changes):
        if k == loop_frame:
            if group or wait:
                out.append(bytes(group) + split_wait(max(1, wait)))
                group, wait = bytearray(), 0
            out.append(None)
        if changed:
            if wait:
                out.append(bytes(group) + split_wait(wait))
                group = bytearray()
            for r, v in sorted(changed.items()):
                group += bytes([PSG | r, v])
            wait = 0
        wait += 1
    if loop_frame is None:
        silence = bytes([PSG | 7, 0x3F]) + b''.join(bytes([PSG | 8 + c, 0]) for c in range(3))
        out.append(bytes(group) + split_wait(max(1, wait)) + silence + bytes([END]))
    else:
        out.append(bytes(group) + split_wait(max(1, wait)) + bytes([LOOP]))
    return out


def split_wait(wait):
    out = bytearray()
    while wait > WAIT_MAX:
        out += bytes([WAIT | WAIT_MAX])
        wait -= WAIT_MAX
    return bytes(out + bytes([WAIT | wait]))


def pack(streams):
    """All effects in one run of banks: (bank, offset) of each start and of its loop (or None)."""
    data, starts = bytearray(), []
    for stream in streams:
        start, loop = divmod(len(data), BANK), None
        for item in stream:
            if item is None:
                loop = divmod(len(data), BANK)
                continue
            if len(data) % BANK + len(item) + 1 > BANK:
                data.append(NEXT_BANK)          # a start or loop recorded here reads on into the next bank
                data += bytes(-len(data) % BANK)
            data += item
        starts.append((start, loop))
    return bytes(data), starts


def build(source, output, tokens):
    """gg_sfx's effects of the route as AY streams: write sfx.bin and sfx.json; returns the report (gg_sfx's,
    with each effect's MSX place and channel mask)."""
    settings = json.loads(SETTINGS.read_text())
    gg = gg_sfx.build(source, output / 'gg', tokens)
    data = (output / 'gg/sfx.bin').read_bytes()
    streams, rows = [], []
    for sound in gg['sounds']:
        if 'pcm_samples' in sound:
            streams.append([bytes([WAIT | 1, END])])
            rows.append(dict(sound, msx_channels=0, pcm_skipped=True))
            continue
        start = sound['bank'] * BANK + sound['offset']
        loop = sound['loop_bank'] * BANK + sound['loop_offset'] if sound['loop'] is not None else None
        frames, loop_frame = gg_frames(data, start, loop)
        own = settings.get('sounds', {}).get(str(sound['logical']), {})
        changes, mask = ay_frames(frames, own.get('level_steps', settings['level_steps']),
                                  own.get('noise_steps', settings['noise_steps']))
        streams.append(items(changes, loop_frame if sound['loop'] is not None else None))
        rows.append(dict(sound, msx_channels=mask))
    packed, starts = pack(streams)
    for row, (start, loop) in zip(rows, starts):
        row.update(msx_bank=start[0], msx_offset=start[1], msx_loop=loop)
    (output / 'sfx.bin').write_bytes(packed)
    report = dict(gg, sounds=rows, bytes=len(packed), format='kamaitachi-msx-sfx', version=1, settings=settings)
    (output / 'sfx.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def commands(tokens, report):
    """gg_sfx.commands(): ('sound', k), ('sound_stop', k), ('sound_switch', loop, ending),
    ('sound_wait', k, frames), ('pause', frames) or None, one per 'audio' token."""
    return gg_sfx.commands(tokens, report)


def defines(report):
    """layout.h: per effect its bank (from SFX_BANK), address, loop bank + 1 (0: none), loop address and
    channel mask."""
    rows = []
    for s in report['sounds']:
        loop = s['msx_loop']
        rows.append(f'{{{s["msx_bank"]},{0x8000 + s["msx_offset"]},{loop[0] + 1 if loop else 0},'
                    f'{0x8000 + loop[1] if loop else 0},{s["msx_channels"]}}}')
    return dict(SFX_SOUNDS='{' + ','.join(rows) + '}', SFX_COUNT=len(rows))
