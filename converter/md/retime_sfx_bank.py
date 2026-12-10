#!/usr/bin/env python3
"""Rebuild tuned PCM entries in an existing bank from unchanged source WAVs."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

from build_route_sfx import append_fade_releases, convert_pcm, pack_silences, selector_timing


def retime(assets, source_wavs, settings, output):
    bank = json.loads((assets / 'audio.json').read_text())
    config = json.loads(settings.read_text())['sounds']
    rules = {entry['logical_id']: entry for entry in config}
    aliases = {target: entry['md_id'] for entry in bank['sfx']
               for control, target in entry.get('controls', {}).items()
               if target != entry['md_id'] and
               rules.get(entry['logical_id'], {}).get('controls', {}).get(control, {}).get('continue_base')}
    bank['sfx'] = [entry for entry in bank['sfx']
                   if 'release_parent' not in entry and entry['md_id'] not in aliases]
    reindex = {entry['md_id']: i for i, entry in enumerate(bank['sfx'])}
    for entry in bank['sfx']:
        entry['md_id'] = reindex[entry['md_id']]
        if 'controls' in entry:
            entry['controls'] = {control: None if target is None else reindex[aliases.get(target, target)]
                                 for control, target in entry['controls'].items()}
    loop_rules = {}
    finite_rules = {}
    for key, rule in rules.items():
        if rule.get('loop') and 'loop_window' in rule:
            loop_rules[key] = rule
        for control, variant in rule.get('controls', {}).items():
            if variant.get('loop') and 'loop_window' in variant:
                loop_rules[65536 + key * 256 + int(control)] = variant
            if variant.get('trim_start_samples'):
                finite_rules[65536 + key * 256 + int(control)] = variant
    wanted = {entry['logical_id'] for entry in bank['sfx'] if entry['loop']}
    if wanted != loop_rules.keys():
        raise ValueError(f'Loop coverage mismatch: missing {sorted(wanted - loop_rules.keys())}, '
                         f'extra {sorted(loop_rules.keys() - wanted)}')
    # Preflight all input identities so a tuning for a different recording
    # cannot be silently applied, even when the frame numbers are in range.
    inputs = {}
    selectors = {variant: control for entry in bank['sfx']
                 for control, variant in entry.get('controls', {}).items()
                 if variant != entry['md_id']}
    for entry in bank['sfx']:
        if not entry['loop'] and entry['logical_id'] not in finite_rules:
            continue
        if entry.get('transition'):
            control = selectors[entry['md_id']]
            source = assets / 'control_wav' / f"{entry['sequence_id']}-{control}.wav"
        else:
            source = source_wavs / f"sfx_seq_{entry['sequence_id']:03d}-control-{entry['initial_control_id']:02d}.wav"
        if hashlib.sha256(source.read_bytes()).hexdigest() != entry['source_sha256']:
            raise ValueError(f'WAV fingerprint differs from the input bank: {source}')
        inputs[entry['logical_id']] = source
    shutil.copytree(assets, output)
    report = []
    for entry in bank['sfx']:
        key = entry['logical_id']
        if key in finite_rules:
            rule = finite_rules[key]
            target = output / 'pcm' / f"trimmed-{entry['md_id']:03}.pcm"
            converted = convert_pcm(inputs[key], target, entry['half'],
                                    trim_start_samples=rule['trim_start_samples'])
            entry.pop('timeline_bytes', None)
            entry.pop('segments', None)
            entry.update(converted, marker_min_frames=rule.get('marker_min_frames', 0),
                         **selector_timing(rule))
            continue
        if key not in wanted:
            continue
        rule = loop_rules[key]
        target = output / 'pcm' / f"loop-{entry['md_id']:03}.pcm"
        converted = convert_pcm(inputs[key], target, entry['half'], loop_window=rule['loop_window'])
        report.append(dict(logical_id=key, md_id=entry['md_id'], before_bytes=entry['bytes'],
                           **converted['loop_window']))
        entry.pop('timeline_bytes', None)
        entry.pop('segments', None)
        entry.update(converted, ambience_layer=rule.get('ambience_layer', False),
                     **selector_timing(rule))
    append_fade_releases(bank['sfx'], rules, output / 'pcm')
    menu = set(bank.get('menu_sfx', {}).values())
    pack_silences(bank['sfx'], output / 'pcm',
                  keep={int(logical) for logical in bank.get('jingles', {})}
                  | {entry['logical_id'] for entry in bank['sfx'] if entry['md_id'] in menu})
    for entry in report:
        entry['after_bytes'] = bank['sfx'][entry['md_id']]['bytes']
    bank['sfx_limitations'] = [
        'Loop windows are tuned for the existing WAVs. Some ambience cycles are perceptual approximations.',
        'An explicitly layered ambience can use the music PCM slot while music is stopped.',
        'Selector delays may depend on the original playback phase.',
    ]
    (output / 'audio.json').write_text(json.dumps(bank, indent=2) + '\n')
    (output / 'loop-report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f"{len(report)} loops, PCM delta {sum(x['after_bytes']-x['before_bytes'] for x in report):+} bytes")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('assets', type=Path)
    parser.add_argument('source_wavs', type=Path)
    parser.add_argument('settings', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    retime(**vars(args))
