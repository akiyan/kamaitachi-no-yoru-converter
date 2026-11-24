#!/usr/bin/env python3
"""MSX music: the mapped fan-made MIDI songs, sent as they are through the turbo R GT's
MSX-MIDI to an external MIDI sound module (docs/msx.md).

The songs are the Mega Drive's and the Game Gear's (data/audio/early-solution-music.json;
converter/md/prepare_music.py fetches and checks the archives). No arrangement: the MIDI
events go out as they are, drums included (channel 10 of a GS or GM module), so the module
decides the sound. Meta events are left out; the tempo map turns every event's tick into an
MSX frame (59.92 Hz) and the events of a frame go out together.

Stream (music.c plays one song, a group a frame):
  W C byte x C   after W frames (0-253) send C MIDI bytes (C 0-255), with running status
                 within the group; every group's first event has its status.
  0xFE           continue at the start of the next bank
  0xFF           end of the song: play it again from its start
The song commands of the route (start, fade, volume, stop) are the Game Gear's
(gg_music.commands, the same table and the ROM's volume controls); the runtime fades with
the GM master volume and stops with All Sound Off on every channel.
"""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/md'), str(ROOT / 'converter/gg')]
import build_route_sfx  # noqa: E402
import gg_music  # noqa: E402
import prepare_music  # noqa: E402

MAPPING = ROOT / 'data/audio/early-solution-music.json'
FPS = 3579545 / (228 * 262)         # MSX (NTSC) frames a second
BANK = 0x4000
WAIT_MAX, NEXT_BANK, LOOP = 0xFD, 0xFE, 0xFF


def read_varlen(data, pos):
    value = 0
    while True:
        b = data[pos]
        pos += 1
        value = value << 7 | b & 0x7F
        if not b & 0x80:
            return value, pos


def smf_events(data):
    """[(tick, order, bytes)] of a Standard MIDI File's channel and SysEx events (every track,
    with explicit status), the tempo changes as (tick, order, ('tempo', us)), and the division."""
    if data[:4] != b'MThd':
        raise ValueError('Not a Standard MIDI File')
    length = int.from_bytes(data[4:8], 'big')
    tracks, division = int.from_bytes(data[10:12], 'big'), int.from_bytes(data[12:14], 'big')
    if division & 0x8000:
        raise ValueError('SMPTE time division is not supported')
    pos, events, order = 8 + length, [], 0
    for _ in range(tracks):
        if data[pos:pos + 4] != b'MTrk':
            raise ValueError('Missing MTrk')
        end = pos + 8 + int.from_bytes(data[pos + 4:pos + 8], 'big')
        pos, tick, status = pos + 8, 0, None
        while pos < end:
            delta, pos = read_varlen(data, pos)
            tick += delta
            first = data[pos]
            if first == 0xFF:
                kind = data[pos + 1]
                size, p = read_varlen(data, pos + 2)
                if kind == 0x51:
                    events.append((tick, order, ('tempo', int.from_bytes(data[p:p + 3], 'big'))))
                pos = p + size
            elif first in (0xF0, 0xF7):
                size, p = read_varlen(data, pos + 1)
                body = data[p:p + size]
                events.append((tick, order, bytes([0xF0]) + body if first == 0xF0 else body))
                pos = p + size
            else:
                if first & 0x80:
                    status, pos = first, pos + 1
                elif status is None:
                    raise ValueError('Running status without a status')
                size = 1 if 0xC0 <= status < 0xE0 else 2
                events.append((tick, order, bytes([status]) + data[pos:pos + size]))
                pos += size
            order += 1
        pos = end
    events.sort(key=lambda e: (e[0], e[1]))
    return events, division


def frame_events(data, fps=FPS):
    """[(frame, MIDI bytes)] of a song, frames counted from its start (tempo map applied)."""
    events, division = smf_events(data)
    out, tempo, tick0, seconds = [], 500000, 0, 0.0
    for tick, _, event in events:
        seconds += (tick - tick0) * tempo / 1e6 / division
        tick0 = tick
        if isinstance(event, tuple):
            tempo = event[1]
        else:
            out.append((int(seconds * fps + 0.5), event))
    return out


def groups(events):
    """The song's stream items: one group per frame with events, running status kept."""
    items, last_frame = [], 0
    by_frame = {}
    for frame, event in events:
        by_frame.setdefault(frame, []).append(event)
    for frame in sorted(by_frame):
        wait = frame - last_frame
        while wait > WAIT_MAX:
            items.append(bytes([WAIT_MAX, 0]))
            wait -= WAIT_MAX
        payload, status = bytearray(), None     # each group starts with a status: the runtime may
        for event in by_frame[frame]:           # send its own messages between groups
            if event[0] == status and event[0] < 0xF0:
                payload += event[1:]
            else:
                payload += event
                status = event[0] if event[0] < 0xF0 else None
        while len(payload) > 255:
            items.append(bytes([wait, 255]) + payload[:255])
            payload, wait = payload[255:], 0
        items.append(bytes([wait, len(payload)]) + payload)
        last_frame = frame
    return items


def pack(songs):
    """All songs in one run of banks; no group crosses a bank. Returns the bytes and each start."""
    data, starts = bytearray(), []
    for song in songs:
        starts.append(divmod(len(data), BANK))
        for item in song + [bytes([LOOP])]:
            if len(data) % BANK + len(item) + 1 > BANK:
                data.append(NEXT_BANK)
                data += bytes(-len(data) % BANK)
            data += item
    return bytes(data), starts


def build(output, rom, cache=None):
    """Fetch the songs into output/midi and write music.bin and music.json."""
    table = json.loads(MAPPING.read_text())
    midi = output / 'midi'
    prepare_music.prepare(midi, cache=cache, fetch_only=True)
    order = sorted(table['songs'], key=int)
    selected = {}
    for selection in table.get('selections', []):
        selected[f"{selection['logical']}:{selection['control']}"] = len(order) + len(selected)
        order.append(str(selection['song']))
    titles = {**{k: v['title'] for k, v in table['songs'].items()},
              **{str(s['song']): s['title'] for s in table.get('selections', [])}}
    songs, report = [], []
    for song in order:
        data = (midi / f'{int(song):02d}.mid').read_bytes()
        events = frame_events(data)
        songs.append(groups(events))
        report.append(dict(song=int(song), title=titles[song], frames=events[-1][0] if events else 0,
                           events=len(events), midi_sha256=hashlib.sha256(data).hexdigest()))
    data, starts = pack(songs)
    for row, (bank, offset) in zip(report, starts):
        row.update(bank=bank, offset=offset)
    (output / 'music.bin').write_bytes(data)
    result = dict(format='kamaitachi-msx-music', version=1, songs=report, bytes=len(data),
                  bgm={k: order.index(str(v)) for k, v in table['bgm'].items()},
                  screens={k: order.index(str(v)) for k, v in table['screens'].items()}, selections=selected,
                  tempo=table['tempo'], controls=build_route_sfx.volume_controls(rom))
    (output / 'music.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result


def commands(tokens, report):
    """One entry per 'audio' token: gg_music.commands' ('play', song, fade-in frames), ('fade', level,
    frames, stop) or None."""
    return gg_music.commands(tokens, report)


def defines(report):
    """layout.h values: each song's bank (from MUSIC_BANK) and address."""
    songs = ','.join(f'{{{s["bank"]},{0x8000 + s["offset"]}}}' for s in report['songs'])
    return dict(MUSIC_SONGS='{' + songs + '}', MUSIC_COUNT=len(report['songs']))
