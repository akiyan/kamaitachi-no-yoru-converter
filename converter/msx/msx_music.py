#!/usr/bin/env python3
"""MSX music: the mapped fan-made MIDI songs on MSX-MUSIC (YM2413, OPLL) and the PSG (AY-3-8910)
(docs/msx.md).

The songs are the Mega Drive's and the Game Gear's (data/audio/early-solution-music.json;
converter/md/prepare_music.py fetches and checks the archives). midi2vgm's genopll.py turns each
into a VGM for the OPLL (rhythm mode with FM drums when the song has drums) and the PSG, with the
options of data/audio/msx-opll.json; like genvgm.py and genpsg.py it leaves out the silence before a
song's first event (the MIDI's setup bars, 1.4-2.9 s; midi2vgm c532ebf), so a song sounds when the route
starts it and loops without a gap. The VGM's writes are grouped by MSX frame (59.92 Hz) and a write that
leaves its register as it was is left out. Stream (music.c plays one group a frame):

  0x00-0x3F v    write v to OPLL register r
  0x40-0x4F v    write v to PSG register r - 0x40
  0x80 | n       end of the group; the next group plays n frames later (1-125)
  0xFE           continue at the start of the next bank
  0xFF           end of the song: play it again from its start

A sound the source starts as an effect that no fan-made MIDI matches plays as a song too, converted from the
ROM's own sequence (the table's rom_songs and rom_bgm, rom_song.py: the Mega Drive's; 2026-11-25, sound 12
was a PSG effect before). A $1046 on a song with measured markers (the table's bgm_markers) waits until the
song has played to the next one (('wait', frames), as the Mega Drive's PORT_BGM_WAIT).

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
import rom_song  # noqa: E402

MAPPING = ROOT / 'data/audio/early-solution-music.json'
OPTIONS = ROOT / 'data/audio/msx-opll.json'
FPS = 3579545 / (228 * 262)         # MSX (NTSC) frames a second
VGM_RATE = 44100
BANK = 0x4000
PSG = 0x40
WAIT, WAIT_MAX, REPEAT, NEXT_BANK, LOOP = 0x80, 124, 0xFD, 0xFE, 0xFF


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
    """All songs in one run of banks; no group crosses a bank. Returns the bytes and each start.

    A group whose bytes are already in this bank is written as a reference to them (REPEAT and the
    offset in the bank, three bytes), since a song repeats its figures: of 305 悪夢's 2,801 groups only
    875 are different, and the references take it from 20.1 KB to 15.8, inside one 16 KB bank, which the
    user asked for (2026-11-29). The runtime plays the group it points at and comes back (music.c).
    Groups of three bytes or fewer are written out, since a reference would not be shorter.
    """
    data, starts = bytearray(), []
    seen = {}
    for song in songs:
        starts.append(divmod(len(data), BANK))
        for item in song + [bytes([LOOP])]:
            if len(item) + 1 > BANK:
                raise ValueError('A frame group does not fit a bank')
            bank, at = seen.get(item, (None, None))
            piece = bytes([REPEAT, at & 0xFF, at >> 8]) if bank == len(data) // BANK else item
            if len(data) % BANK + len(piece) + 1 > BANK:
                data.append(NEXT_BANK)
                data += bytes(-len(data) % BANK)
                piece = item                        # the bank it was in is behind us now
            if piece is item and len(item) > 3:
                seen[item] = divmod(len(data), BANK)
            data += piece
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
    # the songs converted from the ROM's sequences, after the others: the ones with a MIDI instrument table
    # (`parts`; 12 and 29). The Mega Drive's and Game Gear's songs from the ROM (mml2vgm, md_parts and gg_parts,
    # 2026-11-27) are not the MSX's yet: it keeps the fan-made MIDI until it moves to them too.
    rom_songs = {k: v for k, v in table.get('rom_songs', {}).items() if 'parts' in v}
    for song, entry in sorted(rom_songs.items(), key=lambda item: int(item[0])):
        # The table's own samples stand behind a song's parts here as they do for the other consoles
        # (with_samples): a song plays whatever samples its sequence names, and 29 names four more than
        # its entry did once its length was measured over the whole song instead of its drum intro
        # (2026-11-28). Without them the conversion stops, which is how the missing samples were found.
        (midi / f'{int(song):02d}.mid').write_bytes(rom_song.convert(rom, rom_song.with_samples(table, entry)))
        order.append(song)
        titles[song] = entry['title']
    songs, report = [], []
    for song in order:
        args = options['songs'].get(song, [])
        vgm = output / f'{int(song):02d}.vgm'
        log = subprocess.run([sys.executable, str(genopll), str(midi / f'{int(song):02d}.mid'), str(vgm), *args],
                             check=True, capture_output=True, text=True).stdout
        writes, end = vgm_writes(vgm.read_bytes())
        items = groups(writes, end)
        songs.append(items)
        attenuation, short = song_attenuation(song, options)
        report.append(dict(song=int(song), title=titles[song], options=args, frames=frame_of(end),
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
                  bgm={k: order.index(str(v)) for k, v in {**table['bgm'], **{k: v for k, v in table.get('rom_bgm', {}).items()
                                                                     if str(v) in rom_songs}}.items()},
                  markers=table.get('bgm_markers', {}),
                  screens={k: order.index(str(v)) for k, v in table['screens'].items()}, selections=selected,
                  tempo=table['tempo'], controls=build_route_sfx.volume_controls(rom))
    (output / 'music.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    if result['genopll_revision'] != result['expected_revision']:
        print(f'warning: midi2vgm {result["genopll_revision"]} differs from the tested {result["expected_revision"]}',
              file=sys.stderr)
    return result


def commands(tokens, report):
    """One entry per 'audio' token: gg_music.commands' ('play', song, fade-in frames), ('fade', level,
    frames, stop) or None; and ('wait', frames) for a $1046 on the song that plays when it has a marker left
    (the report's markers: by logical sound, the frames from the song's start to each): wait until the song
    has played that long, the n-th $1046 since it started for the n-th marker."""
    out = gg_music.commands(tokens, report)
    markers = {int(k): v for k, v in report.get('markers', {}).items()}
    music = {int(k): v for k, v in report['bgm'].items()}
    active, reads = None, 0
    for n, token in enumerate(t for t in tokens if t[0] == 'audio'):
        logical = token[2][-1] if token[2] else None
        if out[n] and out[n][0] == 'play':
            active, reads = logical, 0
        elif out[n] and out[n][0] == 'fade' and out[n][3]:
            active = None
        elif token[1] in (0x1041, 0x1043, 0x1048) and logical in music:
            active = logical                    # the same song under another logical: it goes on
        elif token[1] == 0x1046 and logical == active and reads < len(markers.get(logical, [])):
            frames = markers[logical][reads]
            if not 0 < frames < 0x10000:
                raise ValueError('Invalid song marker frames')
            out[n], reads = ('wait', frames), reads + 1
    return out


def defines(report):
    """layout.h values: each song's bank (from MUSIC_BANK), address and steps of attenuation, and the
    volume table."""
    songs = ','.join(f'{{{s["bank"]},{0x8000 + s["offset"]},{s.get("attenuation", 0)}}}' for s in report['songs'])
    return dict(MUSIC_SONGS='{' + songs + '}', MUSIC_COUNT=len(report['songs']),
                MUSIC_ATTEN='{' + ','.join(str(a) for a in attenuation_table()) + '}')
