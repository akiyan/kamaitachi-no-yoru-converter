#!/usr/bin/env python3
"""Fetch the mapped fan-made MIDI archives and convert them to Mega Drive VGM.

The song table in data/audio/early-solution-music.json names, for every BGM
control number, every jingle and every selection, the archive on the MIDI site, the member file
and SHA-256 values. Archives and MIDI files are verified and kept only in the output
directory; they are never added to the repository or the generated ROM alone.
PCM drums are rendered from the original percussion samples in the SFC ROM.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'decoder/tools')]
import lha  # noqa: E402
import midi2vgm  # noqa: E402
import rom_song  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from midi_start import start_at  # noqa: E402

MAPPING = ROOT / 'data/audio/early-solution-music.json'
DEFAULT_CONVERTER = None             # midi2vgm's genvgm.py at the pinned revision (midi2vgm.py)
LIMIT = 4 * 1024 * 1024


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def fetch(url, cache):
    """Return archive bytes, downloading once into the cache directory."""
    target = cache / Path(url).name
    if target.is_file():
        return target.read_bytes()
    request = urllib.request.Request(url, headers={'User-Agent': 'kamaitachi-no-yoru-converter'})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError(f'Archive is unexpectedly large: {url}')
    cache.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return data


def edited(midi, entry):
    """The table's corrections of a MIDI file's bytes and the tick it starts at, which its SHA-256 pins."""
    if not entry.get('edits') and not entry.get('start_tick'):
        return midi
    data = bytearray(midi)
    for edit in entry.get('edits', []):
        if data[edit['offset']] != edit['from']:
            raise ValueError(f'MIDI edit does not fit {entry["member"]} at byte {edit["offset"]}')
        data[edit['offset']] = edit['to']
    if entry.get('start_tick'):
        data = start_at(bytes(data), entry['start_tick'])
    if sha256(data) != entry['edited_sha256']:
        raise ValueError(f'Unexpected result of the MIDI edits: {entry["member"]}')
    return bytes(data)


def extra_songs(table):
    """The table's songs beside "songs": jingles, songs started at a selector, and the parts of the
    songs that the source plays in parts ("sections")."""
    parts = [section[part] for section in table.get('sections', []) for part in ('intro', 'theme')]
    return [*table.get('jingles', {}).values(), *table.get('selections', []), *parts]


def render_drums(rom, drums, directory):
    """Write <GM note>.wav for each mapped drum from the ROM's sample table."""
    from render_sample import render_sample, write_wave
    for note, spec in drums.items():
        samples = render_sample(rom, spec['sample'], spec['pitch'], spec.get('adsr1'), spec.get('adsr2'),
                                spec.get('gain'))
        if not any(samples):
            raise ValueError(f'Drum sample {spec["sample"]} rendered silence')
        write_wave(directory / f'{int(note)}.wav', samples)
    return directory


def prepare(output, converter=DEFAULT_CONVERTER, mapping=MAPPING, cache=None, fetch_only=False, rom=None):
    table = json.loads(mapping.read_text())
    flags = list(table['converter']['flags'])
    output.mkdir(parents=True, exist_ok=True)
    if table.get('drums') and not fetch_only:
        if rom is None:
            raise ValueError('The SFC ROM is required to render the PCM drums')
        drums = render_drums(rom, table['drums'], output / 'drums')
        flags.append(f'{table["converter"]["drum_option"]}={drums.resolve()}')
    cache = cache or output / 'downloads'
    if not fetch_only and converter is None:
        converter = midi2vgm.script('genvgm.py', mapping)
    if not fetch_only and not Path(converter).is_file():
        raise ValueError(f'midi2vgm is missing: {converter} (git clone {table["converter"]["repository"]})')
    tracks = []
    songs = dict(table['songs'])
    for extra in extra_songs(table):
        if str(extra['song']) in songs:
            raise ValueError(f'Song number {extra["song"]} is mapped twice')
        songs[str(extra['song'])] = extra
    for song in table.get('rom_songs', {}):
        if song in songs:
            raise ValueError(f'Song number {song} is mapped twice')
    rom_songs = {song: rom_song.with_samples(table, entry) for song, entry in table.get('rom_songs', {}).items()}
    traced = {}
    if rom_songs and not fetch_only:
        if rom is None:
            raise ValueError('The SFC ROM is required to convert the songs of rom_songs')
        traced = rom_song.traces(rom, rom_songs.values(), cache, jobs=os.cpu_count() or 1)
    for song, entry in sorted(rom_songs.items(), key=lambda item: int(item[0])):
        # A song converted from the ROM's own sequence (rom_song.py).
        if fetch_only:
            continue
        identity = f'{int(song):02d}'
        source = output / f'{identity}.mid'
        lines = {}
        source.write_bytes(rom_song.convert(rom, entry, lines, traced[entry['logical'], entry['seconds']]))
        options = flags + entry.get('flags', [])
        if entry.get('timing') == 'exact':
            # The song's turn to the sample: MIDI time from 0, and the loop from where the source's repeats.
            options.append(f'--length={entry["seconds"]}')
            if entry.get('loop_from'):
                options.append(f'--loop-start={entry["loop_from"]}')
        held = [str(channel + 1) for line, channel in sorted(lines.items(), key=lambda item: item[1])
                if not line.startswith('voice/') and entry['parts'][line.split('/')[0]].get('hold')]
        voices = [str(channel + 1) for line, channel in sorted(lines.items(), key=lambda item: item[1])
                  if line.startswith('voice/')]
        if voices:
            # The driver's voices that carry the melody: an FM channel each, its voice following the sample.
            options.append(f'--fm-voice={",".join(voices)}')
        if held:
            options.append(f'--fm-hold={",".join(held)}')
        if entry.get('psg'):
            # The lines (a sample, or 'sample/voice' of voices apart) that play on the PSG's square waves.
            options.append('--psg=' + ','.join(str(lines[line] + 1) for line in entry['psg']))
        # A part's FM voice by name (`fm`), from midi2vgm's own or the table's fm_voices. A "voice/N" line is
        # one of the driver's voices carrying whatever samples it plays, so it has no single sample to take
        # the name from, as the held lines above (2026-11-27: it was looked up as a part and stopped the
        # Mega Drive's conversion with KeyError 'voice').
        named = [f'{channel + 1}:{entry["parts"][line.split("/")[0]]["fm"]}'
                 for line, channel in sorted(lines.items())
                 if not line.startswith('voice/') and 'fm' in entry['parts'][line.split('/')[0]]]
        if named:
            voices = output / 'fm-voices.json'
            voices.write_text(json.dumps(table.get('fm_voices', {})))
            options += [f'--fm-patches={voices.resolve()}', f'--fm-patch={",".join(named)}']
        vgm = output / f'{identity}.vgm'
        subprocess.run([sys.executable, str(Path(converter).resolve()), str(source.resolve()), str(vgm.resolve()),
                        *options], check=True, stdout=subprocess.DEVNULL)
        if not vgm.read_bytes().startswith(b'Vgm '):
            raise ValueError(f'midi2vgm did not produce VGM for ROM song {song}')
        tracks.append(dict(id=identity, title=entry['title'], rom_logical=entry['logical'],
                           midi_sha256=sha256(source.read_bytes()), vgm_sha256=sha256(vgm.read_bytes()),
                           flags=[flag.split('=')[0] if flag.startswith('--drum-samples') else flag for flag in options]))
    for song, entry in sorted(songs.items(), key=lambda item: int(item[0])):
        archive = fetch(entry['archive'], cache)
        if sha256(archive) != entry['archive_sha256']:
            raise ValueError(f'Archive changed on the MIDI site: {entry["archive"]}')
        midi = lha.extract_bytes(archive).get(entry['member'])
        if midi is None or sha256(midi) != entry['midi_sha256'] or not midi.startswith(b'MThd'):
            raise ValueError(f'Unexpected MIDI member for song {song}: {entry["member"]}')
        identity = f'{int(song):02d}'
        source = output / f'{identity}.mid'
        source.write_bytes(edited(midi, entry))
        options = flags + entry.get('flags', [])
        row = dict(id=identity, title=entry['title'], midi_sha256=entry['midi_sha256'],
                   flags=[flag.split('=')[0] if flag.startswith('--drum-samples') else flag for flag in options])
        if entry.get('edits') or entry.get('start_tick'):
            row['edited_sha256'] = entry['edited_sha256']
        if not fetch_only:
            vgm = output / f'{identity}.vgm'
            subprocess.run([sys.executable, str(converter.resolve()), str(source.resolve()), str(vgm.resolve()),
                            *options], check=True, stdout=subprocess.DEVNULL)
            if not vgm.read_bytes().startswith(b'Vgm '):
                raise ValueError(f'midi2vgm did not produce VGM for song {song}')
            row['vgm_sha256'] = sha256(vgm.read_bytes())
        tracks.append(row)
    revision = None if fetch_only else midi2vgm.revision_of(converter)
    manifest = dict(version=1, source=table['source']['url'], converter_revision=revision,
                    expected_converter_revision=table['converter']['revision'], tracks=tracks)
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    if revision and revision != table['converter']['revision']:
        print(f'warning: midi2vgm {revision} differs from the tested {table["converter"]["revision"]}',
              file=sys.stderr)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--converter', type=Path, default=DEFAULT_CONVERTER,
                        help='midi2vgm scripts/genvgm.py (default: the pinned revision)')
    parser.add_argument('--cache', type=Path, help='directory for downloaded archives')
    parser.add_argument('--fetch-only', action='store_true')
    parser.add_argument('--rom', type=Path, help='SFC ROM for the original percussion samples')
    args = parser.parse_args()
    rom = None
    if args.rom:
        rom = args.rom.read_bytes()
        rom = rom[512:] if len(rom) % 0x8000 == 512 else rom
    result = prepare(args.output, args.converter, cache=args.cache, fetch_only=args.fetch_only, rom=rom)
    print(f'{len(result["tracks"])} songs prepared in {args.output}')
