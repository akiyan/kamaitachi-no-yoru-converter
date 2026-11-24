#!/usr/bin/env python3
"""Attach user-prepared VGM tracks to a route asset bundle, retaining hashes only."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def link(assets,music):
    config=json.loads((assets/'audio.json').read_text())
    prepared={int(e['id']):e for e in json.loads((music/'manifest.json').read_text())['tracks']}
    destination=assets/'bgm';destination.mkdir(exist_ok=True);entries={}
    # Route music by logical ID, the songs of screens outside the route (name screens), the jingles
    # the songs that start at a selector and the parts of the songs played in parts.
    others = {entry['song'] for entry in [*config.get('jingles', {}).values(), *config.get('selections', []),
              *(section[part] for section in config.get('sections', []) for part in ('intro', 'theme'))]}
    for track in sorted(set(config['bgm'].values()) | set(config.get('screens', {}).values()) | others):
        row=prepared[track];name=f'{track:02d}.vgm';source=music/f"{row['id']}.vgm"
        digest=hashlib.sha256(source.read_bytes()).hexdigest()
        if digest!=row['vgm_sha256']:raise ValueError(f'Prepared VGM changed: track {track}')
        shutil.copy2(source,destination/name)
        entries[str(track)]=dict(file=name,sha256=digest,midi_sha256=row['midi_sha256'],flags=row['flags'])
    config['bgm_files']=entries
    (assets/'audio.json').write_text(json.dumps(config,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('assets',type=Path);p.add_argument('music',type=Path)
    a=p.parse_args();link(a.assets.resolve(),a.music.resolve())
