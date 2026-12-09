#!/usr/bin/env python3
"""Synthesize the route's sound effects from the SFC ROM, without an emulator.

The decoder's SPC700/S-DSP model runs the original sound driver uploaded from
the ROM; the host side sends the same commands and data as the game's 65816
code. Output keeps the timeline of the former recordings: 44.1 kHz stereo,
leading silence trimmed to 35 ms. Results are cached by content hash.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUTPUT_RATE = 44100
DSP_RATE = 32040          # S-DSP rate of the console's APU clock
RENDER_SECONDS = 12.0
MARKER_READ = 0x09        # the driver command the scenario's $1046 sends (dispatch table at $0BA7)
MARKER_NOT_PLAYING = 0x7F  # its reply once no slot plays the sound any more ($22C3 finds none)
PORT_FRAME_RATE = 53693175 / (3420 * 262)   # the frames a port counts: NTSC Mega Drive / Game Gear
RELEASE_DELAY_FRAMES = 2  # the frames a way spends between its play and its selector ($0B:B294)
DECODER_MODULES = ('spc_core.py', 'sdsp.py', 'spc_host.py', 'spc_upload_sim.py', 'snes_dsp.py', 'romlib.py')


def trim(data, rate):
    """Drop silence before and after the sound, keeping 35 ms of padding."""
    step = max(1, int(rate * .005))
    active = []
    for start in range(0, len(data), step):
        if np.max(np.abs(data[start:start + step].astype(np.int32)), initial=0) > 96:
            active.append((start, min(len(data), start + step)))
    if not active:
        raise ValueError('Rendered sound is silent')
    pad = int(rate * .035)
    return data[max(0, active[0][0] - pad):min(len(data), active[-1][1] + pad)]


def sound_descriptor(rom, logical_id):
    """$01:BBCB: sequence record and initial control program of a logical sound."""
    if not 0 <= logical_id <= 255:
        raise ValueError('Logical sound ID must fit in one byte')
    at = 0xBBCB + logical_id * 2
    descriptor = int.from_bytes(rom[at:at + 2], 'little')
    return descriptor & 255, (descriptor >> 8) & 127


def renderer_digest(tools):
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for name in DECODER_MODULES:
        digest.update((tools / name).read_bytes())
    return digest.hexdigest()


def resample(pcm):
    """32 040 Hz DSP output to 44.1 kHz with the same resampler as the PCM converter."""
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-f', 's16le', '-ar', str(DSP_RATE), '-ac', '2', '-i', '-',
                          '-ar', str(OUTPUT_RATE), '-f', 's16le', '-'],
                         input=np.asarray(pcm, dtype='<i2').tobytes(), capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype='<i2').reshape(-1, 2)


def write_wave(path, data, rate=OUTPUT_RATE):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))
        stream.writeframes(np.ascontiguousarray(data, dtype='<i2').tobytes())


def _host(tools, rom):
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from spc_host import Host
    host = Host(rom)
    host.boot()
    return host


def render_sound(tools, rom, sequence, control, seconds=RENDER_SECONDS):
    """Start one sound and return trimmed 44.1 kHz stereo samples."""
    host = _host(tools, rom)
    host.play(sequence, control)
    return trim(resample(host.render(round(seconds * DSP_RATE))), OUTPUT_RATE)


def marker_timing(tools, rom, logical, reads=1, seconds=RENDER_SECONDS, release=None):
    """What a sound's $1046 waits for, measured on the ROM's own driver.

    The scenario's $1046 (handler $00:B049) sends the driver's marker read once a frame until the
    reply is not zero. The driver answers with the slot's marker counter and clears it ($0E1E; the
    counter a sequence's $E1 raises at $1956), or with $7F once $22C3 finds no slot playing that
    sound, which is how a sequence's own end ends the wait. So play the sound on the driver and poll
    it the same way, instead of measuring the wait by hand on an emulator.

    ``release`` is a selector the way sends on the sound before the read ($1047), which the
    measurement sends too: a sound the selector ends answers nothing while it plays on.

    Returns the port frames from the sound's start (or from ``release``) to each of its first ``reads``
    answers: ``markers``
    for the ones the sequence raised and ``end`` for the answer that says it has stopped (None while
    it still plays). The frames are the port's, and count from the sequence, not from the source's
    play command: the source also spends the upload before the sequence starts and that time depends
    on what ARAM already holds, so it is not in the ROM to be derived. The port's PCM starts sounding
    at once, so the sequence's own timeline is the one its wait has to follow.
    """
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from spc_host import SPC_CLOCK
    sequence, control = sound_descriptor(rom, logical)
    host = _host(tools, rom)
    host.play(sequence, control)
    started, markers, end, frame = host.spc.cycles, [], None, 0.0
    if release is not None:
        # The way's own $1047 on the sound, which the source sends right after the play: the sound
        # then ends with its selector's release instead of running on, and the frames are counted
        # from the control, since the port's wait begins there too.
        host.render(RELEASE_DELAY_FRAMES * round(DSP_RATE / PORT_FRAME_RATE))
        host.control(sequence, release)
        started = host.spc.cycles
    while len(markers) < reads and end is None and frame < seconds * PORT_FRAME_RATE:
        host.render(round(DSP_RATE / PORT_FRAME_RATE))
        host.command(MARKER_READ, sequence)
        frame = (host.spc.cycles - started) / SPC_CLOCK * PORT_FRAME_RATE
        reply = host.spc.out_ports[1]
        if reply == MARKER_NOT_PLAYING:
            end = frame
        elif reply:
            markers.append(frame)
    return dict(sequence=sequence, control=control, markers=markers, end=end,
                limit=seconds * PORT_FRAME_RATE)


def render_control(tools, rom, sequence, initial, control, path, delay_cycles, deferred_delay=0,
                   seconds=RENDER_SECONDS):
    """Render a selector transition from the moment its control command is sent.

    ``delay_cycles`` is the SPC time between the start and the control command.
    The output stays at the DSP rate; the leading command-to-audio latency is
    kept and only the tail is trimmed. Selector timings use this timeline.
    """
    host = _host(tools, rom)
    host.play(sequence, initial, deferred_delay)
    host.spc.run(max(0, host.started + delay_cycles - host.spc.cycles))
    host.control(sequence, control)
    data = np.asarray(host.render(round(seconds * DSP_RATE)), dtype='<i2').reshape(-1, 2)
    step = max(1, int(DSP_RATE * .005))
    active = [i for i in range(0, len(data), step) if np.max(np.abs(data[i:i + step].astype(np.int32))) > 96]
    if not active:
        raise ValueError('Silent selector render')
    data = data[:min(len(data), active[-1] + step + int(DSP_RATE * .035))]
    write_wave(path, data, DSP_RATE)
    return dict(method='rendered', delay_cycles=delay_cycles, deferred_delay=deferred_delay, frames=len(data),
                rate=DSP_RATE, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _job(arguments):
    tools, rom_path, sequence, control, target = arguments
    data = render_sound(Path(tools), Path(rom_path).read_bytes(), sequence, control)
    write_wave(Path(target), data)
    return len(data)


def record(source, mapping, only=None, jobs=None):
    """Render each (sequence, initial control) used by the route into out/audio/wav_trimmed."""
    config = json.loads(mapping.read_text())
    rom = (source / 'original.smc').read_bytes()
    if hashlib.sha1(rom).hexdigest() != config['source_sha1']:
        raise ValueError('Unexpected source ROM')
    tools = source / 'tools'
    groups = {}
    for entry in config['sounds']:
        sequence, control = sound_descriptor(rom, entry['logical_id'])
        if sequence != entry['sequence_id']:
            raise ValueError('Source logical/sequence mapping changed')
        if entry.get('silent'):         # nothing to render; the port plays nothing
            continue
        groups.setdefault((sequence, control), []).append(entry)
    audio = source / 'out/audio'
    waves = audio / 'wav_trimmed'
    waves.mkdir(parents=True, exist_ok=True)
    manifest_path = audio / 'route-renders.json'
    renderer = renderer_digest(tools)
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    if manifest.get('renderer_sha256') != renderer or manifest.get('source_sha1') != config['source_sha1']:
        manifest = dict(version=1, source_sha1=config['source_sha1'], renderer_sha256=renderer,
                        seconds=RENDER_SECONDS, records={})
    pending = []
    for (sequence, control) in sorted(groups):
        if only is not None and sequence not in only:
            continue
        key = f'{sequence:03d}-control-{control:02d}'
        target = waves / f'sfx_seq_{key}.wav'
        previous = manifest['records'].get(key)
        if previous and target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == previous['sha256']:
            continue
        pending.append((key, (str(tools), str(source / 'original.smc'), sequence, control, str(target))))
    if pending:
        print(f'Render {len(pending)} source sound effects from the ROM', flush=True)
        with ProcessPoolExecutor(jobs or os.cpu_count()) as executor:
            for (key, arguments), frames in zip(pending, executor.map(_job, [a for _, a in pending])):
                target = Path(arguments[4])
                manifest['records'][key] = dict(sequence_id=arguments[2], initial_control_id=arguments[3],
                                                frames=frames, rate=OUTPUT_RATE,
                                                sha256=hashlib.sha256(target.read_bytes()).hexdigest())
        manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
    records = []
    for (sequence, control), aliases in sorted(groups.items()):
        if len({e['loop'] for e in aliases}) != 1:
            raise ValueError('Aliases of one sound disagree about looping')
        records.append(dict(sequence_record_id=sequence, initial_control_id=control,
                            playback_class='sustained' if aliases[0]['loop'] else 'quick_one_shot',
                            rendered_wav=dict(path=f'wav_trimmed/sfx_seq_{sequence:03d}-control-{control:02d}.wav'),
                            logical_sound_aliases=[dict(logical_id=f"${e['logical_id']:02X}") for e in aliases]))
    target = source / 'docs/scenario/disasm/audio_catalog_v000.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(dict(format='kamaitachi-route-audio-catalog', records=records), indent=2) + '\n')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='prepare_source output directory')
    parser.add_argument('--mapping', type=Path, default=ROOT / 'data/audio/early-solution-sfx.json')
    parser.add_argument('--only', type=int, nargs='*')
    parser.add_argument('--jobs', type=int)
    args = parser.parse_args()
    record(args.source, args.mapping, set(args.only) if args.only else None, args.jobs)
