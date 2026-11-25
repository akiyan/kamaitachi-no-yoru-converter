#!/usr/bin/env python3
"""MSX music: the mapped fan-made MIDI songs on MSX-MUSIC (YM2413, OPLL) and the PSG (AY-3-8910)
(docs/msx.md).

The songs are the Mega Drive's and the Game Gear's (data/audio/early-solution-music.json;
converter/md/prepare_music.py fetches and checks the archives). midi2vgm's genopll.py turns each
into a VGM for the OPLL (rhythm mode with FM drums when the song has drums) and the PSG, with the
options of data/audio/msx-opll.json. The silence before the first sound (the MIDI's setup bars) is
taken out, so a song sounds when the route starts it and loops without a gap. The VGM's writes are
grouped by MSX frame (59.92 Hz) and a write that leaves its register as it was is left out. Stream
(music.c plays one group a frame):

  0x00-0x3F v    write v to OPLL register r
  0x40-0x4F v    write v to PSG register r - 0x40
  0x80 | n       end of the group; the next group plays n frames later (1-125)
  0xFE           continue at the start of the next bank
  0xFF           end of the song: play it again from its start

The song commands of the route (start, fade, volume, stop) are the Game Gear's
(gg_music.commands, the same table and the ROM's volume controls). The runtime lowers every
volume register by MUSIC_ATTEN[level] plus the song's own steps of 3 dB (the OPLL's and the PSG's
step; MUSIC_SONGS): data/audio/msx-opll.json's headroom_steps, so the songs stay below the chips'
loudest for effects and PCM to sound over them, less the song's `levels` steps, which bring each song
to the source's loudness against the others (measured in openMSX with ops scripts/msx_song_levels.py,
for the pinned midi2vgm: `levels_measured`).
"""
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/md'), str(ROOT / 'converter/gg'), str(ROOT / 'converter/common')]
import build_route_sfx  # noqa: E402
import midi2vgm  # noqa: E402
import gg_music  # noqa: E402
import prepare_music  # noqa: E402

MAPPING = ROOT / 'data/audio/early-solution-music.json'
OPTIONS = ROOT / 'data/audio/msx-opll.json'
FPS = 3579545 / (228 * 262)         # MSX (NTSC) frames a second
VGM_RATE = 44100
BANK = 0x4000
PSG = 0x40
WAIT, WAIT_MAX, NEXT_BANK, LOOP = 0x80, 125, 0xFE, 0xFF


def vgm_writes(vgm):
    """[(sample, chip, register, value)] of a VGM's YM2413 ('opll') and AY8910 ('psg') writes, and the
    sample at its end."""
    if vgm[:4] != b'Vgm ':
        raise ValueError('Not a VGM file')
    offset = 0x34 + int.from_bytes(vgm[0x34:0x38], 'little')
    time, out = 0, []
    while True:
        command = vgm[offset]
        if command == 0x51:
            out.append((time, 'opll', vgm[offset + 1], vgm[offset + 2]))
            offset += 3
        elif command == 0xA0:
            if vgm[offset + 1] & 0x80:
                raise ValueError('A second AY8910 is not supported')
            out.append((time, 'psg', vgm[offset + 1], vgm[offset + 2]))
            offset += 3
        elif command == 0x61:
            time += int.from_bytes(vgm[offset + 1:offset + 3], 'little')
            offset += 3
        elif command == 0x62:
            time, offset = time + 735, offset + 1
        elif command == 0x63:
            time, offset = time + 882, offset + 1
        elif 0x70 <= command <= 0x7F:
            time, offset = time + (command & 15) + 1, offset + 1
        elif command == 0x66:
            return out, time
        else:
            raise ValueError(f'Unsupported VGM command {command:#04x}')


def sounds(chip, register, value):
    """The write makes a sound: an OPLL key-on ($20-$28 bit 4), a drum hit ($0E in rhythm mode with a
    drum's bit) or a PSG channel's volume or envelope (8-10)."""
    if chip == 'opll':
        return bool(0x20 <= register <= 0x28 and value & 0x10 or register == 0x0E and value & 0x20 and value & 0x1F)
    return 8 <= register <= 10 and bool(value & 0x1F)


def lead_in(writes, end_sample):
    """The writes and the end with the silence before the first sound taken out: the fan-made MIDIs
    give their setup (reset, programs, controllers) a bar or two before the first note (1.4-2.9 s in
    the songs of 2026-11-25), which the source's songs do not wait. The writes before it stay first,
    at the start. Returns (writes, end, samples taken out)."""
    first = next((sample for sample, *write in writes if sounds(*write)), 0)
    return [(max(0, sample - first), *write) for sample, *write in writes], end_sample - first, first


def frame_of(sample, fps=FPS):
    return int(sample * fps / VGM_RATE + 0.5)


def groups(writes, end_sample, fps=FPS):
    """The song's stream items: per frame with writes, its writes and the wait to the next group (the
    last group waits for the song's end). A write that leaves its register's value is left out."""
    by_frame, state = {}, {}
    for sample, chip, register, value in writes:
        key = (chip, register)
        if state.get(key) == value:
            continue
        state[key] = value
        by_frame.setdefault(frame_of(sample, fps), []).append((chip, register, value))
    frames = sorted(by_frame) or [0]
    end = max(frame_of(end_sample, fps), frames[-1] + 1)
    items = []
    for k, frame in enumerate(frames):
        group = bytearray()
        for chip, register, value in by_frame.get(frame, []):
            if chip == 'opll':
                if register >= PSG:
                    raise ValueError(f'OPLL register {register:#x} out of range')
                group += bytes([register, value])
            else:
                group += bytes([PSG | register, value])
        wait = (frames[k + 1] if k + 1 < len(frames) else end) - frame
        while wait > WAIT_MAX:
            group.append(WAIT | WAIT_MAX)
            items.append(bytes(group))
            group, wait = bytearray(), wait - WAIT_MAX
        group.append(WAIT | wait)
        items.append(bytes(group))
    return items


def pack(songs):
    """All songs in one run of banks; no group crosses a bank. Returns the bytes and each start."""
    data, starts = bytearray(), []
    for song in songs:
        starts.append(divmod(len(data), BANK))
        for item in song + [bytes([LOOP])]:
            if len(item) + 1 > BANK:
                raise ValueError('A frame group does not fit a bank')
            if len(data) % BANK + len(item) + 1 > BANK:
                data.append(NEXT_BANK)
                data += bytes(-len(data) % BANK)
            data += item
    return bytes(data), starts


def attenuation_table():
    """3 dB steps taken off at each of the source's volume levels 0-128 (0: silent)."""
    return [15] + [min(15, round(-20 * math.log10(level / 128) / 3)) for level in range(1, 129)]


def song_attenuation(song, options):
    """(steps of 3 dB the runtime lowers the song by, steps of its level that do not fit): headroom_steps
    less the song's level, at least 0."""
    steps = options.get('headroom_steps', 0) - options.get('levels', {}).get(str(song), 0)
    return min(15, max(0, steps)), max(0, -steps)


def check_levels(options, revision):
    """The levels were measured with the pinned midi2vgm (another one may make the songs louder or
    softer)."""
    measured = options.get('levels_measured', {}).get('revision')
    if options.get('levels') and measured != revision:
        raise ValueError(f'data/audio/msx-opll.json levels were measured with midi2vgm {measured}, the pin is '
                         f'{revision}: measure them again (ops scripts/msx_song_levels.py --apply)')


def build(output, rom, cache=None, genopll=None):
    """Fetch the songs into output/midi, convert them and write music.bin and music.json."""
    table = json.loads(MAPPING.read_text())
    options = json.loads(OPTIONS.read_text())
    check_levels(options, table['converter']['revision'])
    genopll = genopll or midi2vgm.script('genopll.py')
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
        args = options['songs'].get(song, [])
        vgm = output / f'{int(song):02d}.vgm'
        log = subprocess.run([sys.executable, str(genopll), str(midi / f'{int(song):02d}.mid'), str(vgm), *args],
                             check=True, capture_output=True, text=True).stdout
        writes, end, silent = lead_in(*vgm_writes(vgm.read_bytes()))
        items = groups(writes, end)
        songs.append(items)
        attenuation, short = song_attenuation(song, options)
        report.append(dict(song=int(song), title=titles[song], options=args, frames=frame_of(end),
                           lead_in_frames=frame_of(silent),
                           bytes=sum(len(i) for i in items), parts=log.strip().splitlines()[1:],
                           level_steps=options.get('levels', {}).get(song, 0), attenuation=attenuation,
                           **(dict(level_short_steps=short) if short else {}),
                           vgm_sha256=hashlib.sha256(vgm.read_bytes()).hexdigest()))
    data, starts = pack(songs)
    for row, (bank, offset) in zip(report, starts):
        row.update(bank=bank, offset=offset)
    (output / 'music.bin').write_bytes(data)
    result = dict(format='kamaitachi-msx-music', version=1, songs=report, bytes=len(data),
                  genopll_revision=midi2vgm.revision_of(genopll), expected_revision=table['converter']['revision'],
                  bgm={k: order.index(str(v)) for k, v in table['bgm'].items()},
                  screens={k: order.index(str(v)) for k, v in table['screens'].items()}, selections=selected,
                  tempo=table['tempo'], controls=build_route_sfx.volume_controls(rom))
    (output / 'music.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    if result['genopll_revision'] != result['expected_revision']:
        print(f'warning: midi2vgm {result["genopll_revision"]} differs from the tested {result["expected_revision"]}',
              file=sys.stderr)
    return result


def commands(tokens, report):
    """One entry per 'audio' token: gg_music.commands' ('play', song, fade-in frames), ('fade', level,
    frames, stop) or None."""
    return gg_music.commands(tokens, report)


def defines(report):
    """layout.h values: each song's bank (from MUSIC_BANK), address and steps of attenuation, and the
    volume table."""
    songs = ','.join(f'{{{s["bank"]},{0x8000 + s["offset"]},{s.get("attenuation", 0)}}}' for s in report['songs'])
    return dict(MUSIC_SONGS='{' + songs + '}', MUSIC_COUNT=len(report['songs']),
                MUSIC_ATTEN='{' + ','.join(str(a) for a in attenuation_table()) + '}')
