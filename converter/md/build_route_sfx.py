#!/usr/bin/env python3
"""Convert the route's SFX, rendered from the user's ROM, to aligned XGM2 PCM."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from render_route_sfx import marker_timing, render_control, sound_descriptor  # noqa: E402
from extract_route import route_paths  # noqa: E402
import numpy as np
from pcm_loop import ALIGNMENT, convert_loop, pack_silent_loop, pack_silent_once, quantize_pcm

ROOT=Path(__file__).resolve().parents[2]


def driver_aram(rom):
    """The sound driver as the game uploads it, from the user's boot-upload stream."""
    if len(rom) % 0x8000 == 512: rom = rom[512:]
    aram = bytearray(65536); offset = 0x3A3F
    while True:
        if offset + 4 > len(rom): raise ValueError('Invalid SPC upload')
        size = int.from_bytes(rom[offset:offset+2], 'little')
        dest = int.from_bytes(rom[offset+2:offset+4], 'little'); offset += 4
        if not size: break
        if dest+size > 65536 or offset+size > len(rom): raise ValueError('Invalid SPC block')
        aram[dest:dest+size] = rom[offset:offset+size]; offset += size
    return aram


CONTROL_TABLE = 0x931       # the 39 control programs $1040/$1047/$1048 run (ARAM)
SET_SELECTOR = 0x05         # the program opcode that sets the repetition selector ($03F7)
SELECTOR_END_TICKS = 64     # a branch this short that ends the channel is the sound stopping


def control_selector(rom, control):
    """The repetition selector a control program sets, or None when it does anything else."""
    aram = driver_aram(rom)
    at = int.from_bytes(aram[CONTROL_TABLE+control*2:CONTROL_TABLE+control*2+2], 'little')
    return aram[at+1] if aram[at] == SET_SELECTOR and aram[at+2] == 0xFF else None


def marker_reads(route):
    """Every $1046 of the ways, by sound, each read as the $1047 selector it is under or None.

    A sound answers its read differently under a selector that ends it, so the measurement on the
    ROM's driver needs the way's own selector (render_route_sfx.marker_timing): the way to the
    horizontal slit starts sound 160 at $0B:B294, sends selector 8, and reads it at $0B:B2A0.
    A play, a stop or a fade on the sound puts it back out from under one.
    """
    reads = {}
    for events in route_paths(route):
        selector = {}
        for item in events:
            event = item['event']; token = event.get('token'); arguments = event.get('arguments') or []
            if token in (0x1041, 0x1042, 0x1043, 0x1044) and arguments:
                selector.pop(arguments[-1]['value'], None)
            elif token == 0x1048 and len(arguments) == 2:
                # A play that applies a selector at once ($0B:BC0A starts 162 with selector 3): a
                # read after it is a read of the sound under that selector, as after a $1047.
                selector[arguments[1]['value']] = arguments[0]['value']
            elif token == 0x1047 and len(arguments) == 2:
                selector[arguments[1]['value']] = arguments[0]['value']
            elif token == 0x1046 and arguments:
                reads.setdefault(arguments[0]['value'], []).append(selector.get(arguments[0]['value']))
    return reads


def selector_branch(decode, rom, sequence, control):
    """What a $1047 selector does to a sound, read from the ROM: 'stop', 'same' or None.

    The control program sets the repetition selector and the sequence's next $E0 takes the branch
    that matches it, once (the driver clears the selector after it; decode_seq.py). Decoding the
    channels with and without the selector says whether the branch runs to the end of the sequence
    at once - the port stops the sound - or leaves every channel as it was - the port keeps playing
    it. Anything else is a phrase of its own, which only a rendered transition can play, so the
    table has to say how to render it.
    """
    selector = control_selector(rom, control)
    if selector is None: return None
    if str(decode/'tools') not in sys.path: sys.path.insert(0, str(decode/'tools'))
    import decode_seq
    record, _ = decode_seq.read_record(rom, sequence)
    _, _, offsets = decode_seq.parse_header(record)
    plain = [decode_seq.decode_channel(record, at) for at in offsets]
    picked = [decode_seq.decode_channel(record, at, repetition_selector=selector) for at in offsets]
    keyons = lambda decoded: sum(1 for note in decoded.notes if note.number > 0)
    if all(c.end_reason == 'end' and c.total_ticks <= SELECTOR_END_TICKS and keyons(c) <= 1
           for c in picked):
        return 'stop'
    if all(a.end_reason == b.end_reason and a.total_ticks == b.total_ticks and keyons(a) == keyons(b)
           for a, b in zip(plain, picked)):
        return 'same'
    return None


def volume_controls(rom):
    """Recover scalar controls from the user's boot-upload stream, not a ROM dump."""
    aram = driver_aram(rom)
    controls = {}
    for control in range(39):
        at = int.from_bytes(aram[0x931+control*2:0x933+control*2], 'little')
        op = aram[at]
        if op == 0 and aram[at+2] == 255:
            controls[str(control)] = dict(kind='level', target=aram[at+1])
        elif op == 1 and aram[at+3] == 255:
            rate = aram[at+1]; rate = rate if rate < 128 else rate-256
            controls[str(control)] = dict(kind='ramp', rate=rate, target=aram[at+2])
    return controls


def mono_mix_decision(data):
    """How a stereo sound is mixed down, from its samples.

    Separate from the WAV reader so the same decision can be taken on samples
    already in hand: the tool that measures a sustained sound's cycle looks for
    it in the mix the port will play (ops scripts/sfx_loop_window.py).
    """
    energy = np.mean(data * data, axis=0)
    mono_energy = np.mean(np.mean(data, axis=1) ** 2)
    reference = float(np.mean(energy))
    correlation = float(np.mean(data[:, 0] * data[:, 1]) / np.sqrt(energy.prod())) if energy.prod() else 0.0
    invert = correlation < -0.5 and mono_energy < reference * 0.25
    return dict(method='phase_corrected_average' if invert else 'average',
                correlation=correlation, stereo_rms=float(np.sqrt(reference)),
                ordinary_mono_rms=float(np.sqrt(mono_energy)),
                filter='pan=mono|c0=0.5*c0-0.5*c1' if invert else 'pan=mono|c0=0.5*c0+0.5*c1')


def mono_mix(data, policy=None):
    """The mono signal the port plays: the average, with the right channel's polarity
    flipped when the two channels would cancel."""
    policy = policy or mono_mix_decision(data)
    sign = -1 if policy['method'] == 'phase_corrected_average' else 1
    return (data[:, 0] + sign * data[:, 1]) / 2


def mono_mix_policy(source):
    """Preserve surround SFX whose stereo channels have opposite polarity.

    Do not normalize every effect: keep authored relative levels. Invert the
    right channel only when anticorrelation makes ordinary mono lose >6 dB.
    """
    with wave.open(str(source)) as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 2:
            raise ValueError('Expected stereo signed 16-bit source WAV')
        data = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(np.float64).reshape(-1, 2)
    return mono_mix_decision(data)


def convert_pcm(source, target, half, duration=None, *, loop_window=None, trim_start_samples=0):
    """Apply measured DAC compensation before 8-bit quantization.

    A constant gain preserves each sound's envelope. A per-file peak ceiling
    reduces that gain only when required; never hard-clip or normalize quiet
    sounds up to the ceiling. Leave durations and loop/marker positions intact.
    """
    policy = json.loads((ROOT / 'data/audio/pcm-levels.json').read_text())
    mix = mono_mix_policy(source)
    timing = {}
    if loop_window is not None:
        if duration is not None or trim_start_samples:
            raise ValueError('Specify a loop window or a finite trim')
        result = convert_loop(
            source, target, half=half, **loop_window,
            gain_db=policy['gain_db'], peak_ceiling=policy['peak_ceiling'],
            invert_right=mix['method'] == 'phase_corrected_average')
        level = result['level']
        timing['loop_window'] = result['loop_window']
        timing['loop_offset_bytes'] = result['loop_window']['loop_offset_bytes']
        data = target.read_bytes()
    else:
        rate = 6650 if half else 13300
        limit = ['-t', str(duration)] if duration is not None else []
        filters = mix['filter']
        if trim_start_samples:
            with wave.open(str(source)) as wav:
                if not 0 < trim_start_samples < wav.getnframes():
                    raise ValueError('Finite trim start falls outside the WAV')
            filters = f'atrim=start_sample={trim_start_samples},asetpts=PTS-STARTPTS,{filters}'
            timing['trim_start_samples'] = trim_start_samples
        raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(source),
            *limit, '-af', filters, '-ac', '1', '-ar', str(rate), '-f', 'f32le', '-'])
        samples = np.frombuffer(raw, '<f4').astype(np.float64)
        data, level = quantize_pcm(samples, policy['gain_db'], policy['peak_ceiling'])
        data += bytes(-len(data) % 256)
        target.write_bytes(data)
    return dict(mono_mix=mix, file=target.name, bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(), source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        level=level, **timing)


def low_bandwidth(source):
    """Use half rate only when >=99.5% of source energy lies below 3 kHz."""
    with wave.open(str(source)) as wav:
        rate=wav.getframerate()
        data=np.frombuffer(wav.readframes(wav.getnframes()),'<i2').astype(float).reshape(-1,2)
    if len(data)<8192:return False
    data=data[:len(data)//8192*8192].reshape(-1,8192,2)
    data-=data.mean(axis=1,keepdims=True)
    power=(abs(np.fft.rfft(data*np.hanning(8192)[None,:,None],axis=1))**2).sum(axis=(0,2))
    total=power.sum()
    return bool(total and power[np.fft.rfftfreq(8192,1/rate)>3000].sum()/total < .005)


def append_fade_releases(entries, timing, pcm):
    """Render finite fade tails from the same samples the MD loop plays."""
    for base in list(entries):
        raw_id = base['logical_id']
        rule = timing.get(raw_id, {})
        if 'layer_start_cursor' in rule:
            base['layer_start_cursor'] = rule['layer_start_cursor']
        spec = rule.get('fade_release')
        if spec is None:
            continue
        if not base['loop'] or not base['half'] or base.get('transition'):
            raise ValueError('Fade release requires a half-rate base loop')
        samples = np.frombuffer((pcm / base['file']).read_bytes(), dtype='i1')
        loop_offset = base['loop_offset_bytes']
        cycle = len(samples) - loop_offset
        # Measured on stock XGM2 in NTSC playback. The same constant is used
        # by the runtime when selecting a phase from the player's input timing.
        length = spec['frames'] * 110
        phases = [frame * 110 for frame in spec['phase_frames']]
        phases = sorted({phase if phase < len(samples) else
                         loop_offset + (phase - loop_offset) % cycle for phase in phases})
        if length <= 0 or not phases or phases[0] < 0:
            raise ValueError('Invalid PCM fade release profile')
        offsets = np.arange(length)
        # Limit a phase jump to a short onset taper, about 4 ms.
        envelope = np.minimum(1, offsets / 24) * (1 - offsets / length)
        tails = []
        for phase in phases:
            positions = phase + offsets
            positions = np.where(positions < len(samples), positions,
                                 loop_offset + (positions - loop_offset) % cycle)
            tails.append(np.rint(samples[positions] * envelope).astype('i1').tobytes()
                         + bytes(-length % ALIGNMENT))
        data = b''.join(tails)
        target = pcm / f'fade-release-{raw_id}.pcm'
        target.write_bytes(data)
        md_id = len(entries)
        base['fade_release'] = dict(cursor=spec['cursor'], md_id=md_id)
        entries.append(dict(
            logical_id=131072 + raw_id, sequence_id=base['sequence_id'],
            initial_control_id=base['initial_control_id'], md_id=md_id,
            loop=False, half=True, ambience=True, transition=True,
            release_slot=spec.get('slot', 2 if base.get('layer_start_cursor') else 1),
            marker_min_frames=0, marker_frames=[], file=target.name, bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(), source_sha256=base['source_sha256'],
            release_parent=base['md_id'], release_frames=spec['frames'],
            release_phases=phases, release_bytes=len(tails[0])))


def pack_silences(entries, pcm, keep=()):
    """Drop silent PCM after fade tails have been rendered from the full timeline.

    A loop leaves out the silences of its intro and cycle (pcm_loop.pack_silent_loop), a sound that
    plays once those at its start, inside it and at its end (pack_silent_once); both play from a
    timeline of segments (main.c portSfxServiceTimeline). A file packs only when every sound that
    plays it is of one kind. Sounds that play their PCM some other way keep it whole: the variants
    of a fade tail (cut at fixed lengths), an ambience's selector variants (one goes on into the
    next), and ``keep``, the logical ids of a jingle's sound (a song in place of the PCM) and of
    the menus' sounds (played outside the story's program)."""
    users = {}
    for entry in entries:
        users.setdefault(entry['file'], []).append(entry)
    for name, group in users.items():
        loop_offsets = {entry.get('loop_offset_bytes', 0) for entry in group}
        if all(entry['loop'] for entry in group) and len(loop_offsets) == 1:
            once = False
        elif not any(entry['loop'] or entry.get('release_phases') or entry.get('transition')
                     or entry['logical_id'] in keep for entry in group):
            once = True
        else:
            continue
        path = pcm / name
        data = path.read_bytes()
        packed = pack_silent_once(data) if once else pack_silent_loop(data, loop_offsets.pop())
        if packed is None:
            continue
        samples, segments = packed
        path.write_bytes(samples)
        for entry in group:
            entry.update(bytes=len(samples), sha256=hashlib.sha256(samples).hexdigest(),
                         timeline_bytes=len(data), segments=segments)


def build(route_path,music_path,decode,output,menu=None):
    """menu: {logical ID: name} of the sounds the screens before the story play (the bookmark's
    switch and decision); None takes those marked "menu" in data/audio/early-solution-sfx.json."""
    route=json.loads(route_path.read_text());music=json.loads(music_path.read_text())
    # The Mega Drive plays the songs converted from the ROM's own sequences (converter/md/md_music.py):
    # the sound's BGM, the name screens' song, a song started inside and a song's next part all point at
    # those, and a sound without `md_parts` stops the build (there is no fan-made MIDI to fall back to
    # since 2026-11-28).
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import md_music
    _order, where = md_music.plan(music)
    music['bgm']={**music['bgm'],**music.get('rom_bgm',{}),**{k:v for k,v in where['bgm'].items()}}
    music['screens']={**music.get('screens',{}),**where['screens']}
    # A jingle plays in place of a one-shot's PCM: the song is the one converted from that sound's own
    # sequence (58 疑問音, 2026-11-28). Since the fan-made MIDI left on 2026-11-29 there is nothing to fall
    # back to, so a jingle, selection or section the plan has no song for stops the build here.
    for logical,entry in music.get('jingles',{}).items():
        song=where['jingles'].get(str(logical))
        if song is None:
            raise ValueError(f'No song for jingle {logical}: give that sound its `md_parts` in '
                             'data/audio/early-solution-music.json')
        entry['song']=song
    for selection in music.get('selections',[]):
        song=where['selections'].get(f"{selection['logical']}:{selection['control']}")
        if song is None:
            raise ValueError(f"No song for sound {selection['logical']} started with control "
                             f"{selection['control']}: give that entry its `md_parts`")
        selection['song']=song
    for section in music.get('sections',[]):
        found=where['sections'].get(str(section['logical']))
        if found is None:
            raise ValueError(f"No songs for sound {section['logical']}'s parts: give both entries their "
                             '`md_parts`')
        if found:
            section['intro']={**section['intro'],'song':found['intro']}
            section['theme']={**section['theme'],'song':found['theme']}
            # The ROM's own pass is not the fan-made MIDI's: the engine waits for the intro's pass to end
            # before the next part, so it takes the traced seconds (27: 36.119 against the MIDI's 35.8125).
            if found.get('first_seconds'):section['first_seconds']=found['first_seconds']
            if found.get('period_seconds'):section['period_seconds']=found['period_seconds']
    catalog=json.loads((decode/'docs/scenario/disasm/audio_catalog_v000.json').read_text())
    aliases={int(a['logical_id'][1:],16):r for r in catalog['records'] for a in r['logical_sound_aliases']}
    timing={e['logical_id']: e for e in json.loads((ROOT/'data/audio/early-solution-sfx.json').read_text())['sounds']}
    ids=set()
    for events in route_paths(route):
        hidden=False
        for item in events:
            e=item['event'];token=e.get('token')
            if token==0x1024:hidden=True
            if token==0x1025:hidden=False
            if not hidden and token in (0x1041,0x1043):
                raw=e['arguments'][-1]['value']
                if str(raw) not in music['bgm'] and not timing.get(raw,{}).get('silent'):ids.add(raw)
    if menu is None: menu={raw:s['menu'] for raw,s in timing.items() if s.get('menu')}
    ids|=set(menu)
    output.mkdir(parents=True,exist_ok=True);pcm=output/'pcm';pcm.mkdir(exist_ok=True)
    rom=(decode/'original.smc').read_bytes()
    # The sounds played as songs whose own sequence has no marker ($E1) at all. A $1046 on one of them
    # cannot be waiting for a point inside the sequence, so it waits for the sound itself to end
    # (docs/music.md), which for a looping song is where the $1044 fade-out before it runs out. The way
    # then waits for that fade and needs no measured frame count (port_route's PORT_BGM_FADE_WAIT).
    # `marker_bytes` is an upper bound, so only its zero is used.
    import rom_song
    music['markerless_songs']=sorted(int(logical) for logical in music['bgm']
                                     if not rom_song.marker_bytes(rom,int(logical),decode/'tools'))
    # The tempo each port turns a fade rate into frames with, read from the ROM's own sequence header
    # (rom_song.tempo_of) instead of a hand-written table: a song on a new way needs no entry.
    music['tempo']={str(logical):rom_song.tempo_of(rom,int(logical),decode/'tools')
                    for logical in music['bgm']}
    # What each $1046 on a sound effect waits for, taken from the ROM's own driver instead of a
    # measurement made by hand on an emulator (render_route_sfx.marker_timing): the frames the
    # sequence takes to reach its marker, or to end where it raises none. A sound on a new way needs
    # no measurement. A sequence that answers neither way within the render leaves the entry without
    # a wait, and the compiler stops there unless that read is one it leaves out on purpose
    # (port_route.LEFT_OUT): the port must not be left waiting only for its PCM, which is shorter
    # than the source's sequence.
    reads = marker_reads(route)
    marker_timings = {}
    for raw in sorted(set(reads) & ids):
        # Whether this sound's sequence raises a marker at all ($E1), and the tempo its own header
        # names, both read from the ROM rather than from a render: a $1046 on a sound that raises
        # none ends when the sound stops (docs/music.md), so where the way fades it out first the
        # compiler waits that fade's frames instead (port_route, music_fade_frames). Only a sound a
        # $1046 reads needs them, and only its own sequence is decoded for them.
        about = dict(markerless=not rom_song.marker_bytes(rom, sound_descriptor(rom, raw)[0],
                                                          decode/'tools'),
                     tempo=rom_song.tempo_of(rom, sound_descriptor(rom, raw)[0], decode/'tools'))
        settings = timing.get(raw, {})
        if 'marker_frames' in settings or 'marker_min_frames' in settings:
            marker_timings[raw] = dict(about, marker_source='table')  # measured on the source; see the table
            continue
        under = set(reads[raw])
        if len(under) > 1:
            raise ValueError(f'Sound {raw} is read both under a $1047 selector and without one '
                             f'({sorted(c for c in under if c is not None)}): one measurement cannot '
                             'answer for both reads, so give the entry its own marker_min_frames')
        release = under.pop()
        found = marker_timing(decode/'tools', rom, raw, len(reads[raw]), release=release)
        marker_timings[raw] = dict(about, marker_frames=[round(f) for f in found['markers']],
                                   marker_min_frames=round(found['end'] or 0),
                                   # How far the measurement looked: a sound that answered nothing
                                   # in it can still be waited for where the way ends it sooner
                                   # (a $1044 fade), and the compiler checks the fade against this.
                                   marker_limit=round(found['limit']),
                                   marker_source=('rom_driver' if release is None else f'rom_driver after selector {release}')
                                   if found['markers'] or found['end']
                                   else f'unanswered in {found["limit"]:.0f} frames')
    converted={};entries=[]
    for raw in sorted(ids):
        if raw not in aliases:
            # The source package renders the sounds data/audio/early-solution-sfx.json lists
            # (render_route_sfx.record), so a sound a new way plays has to be listed there first.
            raise ValueError(f'Logical sound {raw} is on the way but not in the sound table: give it an '
                             f'entry in data/audio/early-solution-sfx.json so it is rendered')
        record=aliases[raw];sid=record['sequence_record_id']
        sid=int(sid[1:],16) if isinstance(sid,str) else sid
        expected_sid,control=sound_descriptor(rom,raw)
        if sid != expected_sid or record.get('initial_control_id',0) != control:
            raise ValueError(f'Logical sound {raw}: initial control was not rendered; regenerate source SFX')
        settings = timing.get(raw, {})
        loop = settings.get('loop', record['playback_class'] == 'sustained')
        recording = record['rendered_wav']
        source = decode/'out/audio'/recording['path']
        half=loop or low_bandwidth(source)
        loop_window = settings.get('loop_window', recording.get('loop_window')) if loop else None
        duration = settings.get('loop_seconds', 3.5) if loop and loop_window is None else None
        variant = json.dumps([duration, loop_window], sort_keys=True) if loop else ''
        key=(sid,control,half,loop,variant)
        if key not in converted:
            suffix = '-' + hashlib.sha256(variant.encode()).hexdigest()[:12] if loop else ''
            target=pcm/f'seq-{sid:03d}-control-{control:02d}-{int(half)}-{int(loop)}{suffix}.pcm'
            converted[key]=convert_pcm(source,target,half,duration,loop_window=loop_window)
        derived = marker_timings.get(raw, {})
        entries.append(dict(logical_id=raw,sequence_id=sid,initial_control_id=control,md_id=len(entries),loop=loop,half=half,marker_min_frames=settings.get('marker_min_frames',derived.get('marker_min_frames',0)),marker_frames=settings.get('marker_frames',derived.get('marker_frames',[])),ambience_layer=settings.get('ambience_layer',False),**{key:derived[key] for key in ('marker_source','markerless','tempo','marker_limit') if key in derived},**converted[key]))
    # The selectors the way sends to each sound ($1047 control, sound).
    selectors={}
    scalars=volume_controls(rom)
    for events in route_paths(route):
        for item in events:
            e=item['event']
            if e.get('token')==0x1047 and len(e.get('arguments',[]))==2:
                selectors.setdefault(e['arguments'][1]['value'],set()).add(e['arguments'][0]['value'])
    # Selector renders include the finite release phrase, not just a stop.
    for base in list(entries):
        transitions=timing.get(base['logical_id'],{}).get('controls',{})
        base['controls']={}
        # A selector the table says nothing about is read from the ROM instead: the branch it picks
        # either ends the sound or changes nothing, and anything else stops the build here rather
        # than reaching the port as a command with no code.
        for control in sorted(selectors.get(base['logical_id'],())):
            if str(control) in transitions: continue
            branch=selector_branch(decode,rom,base['sequence_id'],control)
            if branch is None:
                # Say which kind of control it is: the same command carries the driver's volume
                # programs too, and those the port cannot follow on a sound effect at all (XGM2
                # plays PCM at one level), so their rule renders the sound again at the new level.
                scalar = scalars.get(str(control))
                if scalar:
                    rate = f" at {scalar['rate']} a frame" if 'rate' in scalar else ''
                    what = (f"is a volume {scalar['kind']} to level {scalar['target']}{rate}, which "
                            'the port cannot play on an effect')
                else:
                    what = 'plays a phrase of its own'
                raise ValueError(f"Sound {base['logical_id']}'s control {control} {what}: give "
                                 f"sequence {base['sequence_id']} a `controls` rule in "
                                 'data/audio/early-solution-sfx.json that says how to render it')
            base['controls'][str(control)]=None if branch=='stop' else base['md_id']
        for control,rule in transitions.items():
            if rule.get('stop'):
                base['controls'][control] = None    # the selector ends the sound: the port stops it
                continue
            if rule.get('continue_base'):
                base['controls'][control] = base['md_id']
                continue
            source=output/'control_wav'/f"{base['sequence_id']}-{control}.wav"
            evidence=render_control(decode/'tools',rom,base['sequence_id'],base['initial_control_id'],int(control),source,
                                    rule['render_delay_cycles'],rule.get('render_deferred_cycles',0))
            loop=rule['loop'];half=True
            target=pcm/f"selector-{base['sequence_id']}-{control}.pcm"
            loop_window = rule.get('loop_window') if loop else None
            converted_control = convert_pcm(source, target, half,
                                            3.5 if loop and loop_window is None else None,
                                            loop_window=loop_window,
                                            trim_start_samples=rule.get('trim_start_samples', 0))
            md_id=len(entries);base['controls'][control]=md_id
            entries.append(dict(logical_id=65536+base['logical_id']*256+int(control),
                sequence_id=base['sequence_id'],initial_control_id=base['initial_control_id'],
                md_id=md_id,loop=loop,half=half,ambience=True,transition=True,
                marker_min_frames=rule.get('marker_min_frames', 0),marker_frames=[],
                selector_render=evidence, **selector_timing(rule), **converted_control))
    append_fade_releases(entries, timing, pcm)
    pack_silences(entries, pcm, keep={int(logical) for logical in music.get('jingles', {})} | set(menu))
    music['sfx']=entries
    # The menus' sounds by name, for the runtime (compile_port.py: PORT_SFX_<NAME>).
    music['menu_sfx']={menu[e['logical_id']]:e['md_id'] for e in entries if e['logical_id'] in menu}
    music['pcm_levels']=json.loads((ROOT/'data/audio/pcm-levels.json').read_text())
    music['volume_controls']=volume_controls(rom)
    music['sfx_limitations']=['Sustained renders without loop points may use a fixed-length excerpt',
        'One ambience and one transient PCM slot; later ambience replaces earlier ambience',
        'Mapped PCM fades use finite release tails with sampled phases; other fades may stop immediately',
        'Unmapped selectors remain deferred; musical sound 68 retains a complete 384-tick phrase']
    (output/'audio.json').write_text(json.dumps(music,indent=2)+'\n')
    print(f'{len(ids)} logical SFX, {len(entries)} playback entries, {sum({e["file"]:e["bytes"] for e in entries}.values())} PCM bytes')


def selector_timing(rule):
    return {key: rule[key] for key in ('switch_delay_frames', 'switch_period_16', 'switch_points_16',
                                      'switch_first_frames')
            if key in rule}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('route',type=Path);p.add_argument('music',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--decode',type=Path,default=ROOT/'decoder');a=p.parse_args();build(a.route,a.music,a.decode,a.output)
