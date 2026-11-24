#!/usr/bin/env python3
"""midi2vgm at the one revision the songs are tuned to.

The songs' parts, voices and levels (data/audio/msx-opll.json's levels, gg-psg.json, the effects'
music_balance) are set by ear and by measurement for one revision of midi2vgm; another revision may
change what they were set for. So the build runs midi2vgm's scripts from a copy of exactly the pinned
revision (data/audio/early-solution-music.json: converter.revision), whatever the vendor checkout's
own HEAD is: `git archive` of that commit from vendor/midi2vgm's history (fetched from
converter.repository when it lacks the commit, cloned when the checkout is missing) into
vendor/midi2vgm-pinned/<revision>/. Moving the pin means measuring and setting the levels again
(docs/msx.md).
"""
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
MAPPING = ROOT / 'data/audio/early-solution-music.json'
CHECKOUT = ROOT / 'vendor/midi2vgm'
PINNED = ROOT / 'vendor/midi2vgm-pinned'


def pinned(mapping=MAPPING):
    """(repository, revision) of the pin."""
    converter = json.loads(Path(mapping).read_text())['converter']
    return converter['repository'], converter['revision']


def _git(*args, cwd=None):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def _has(revision):
    return subprocess.run(['git', '-C', str(CHECKOUT), 'cat-file', '-e', f'{revision}^{{commit}}'],
                          capture_output=True).returncode == 0


def script(name, mapping=MAPPING):
    """scripts/<name> in the copy of midi2vgm at the pinned revision (made the first time)."""
    repository, revision = pinned(mapping)
    target = PINNED / revision
    path = target / 'scripts' / name
    if not target.is_dir():
        _copy(repository, revision, target)
    if not path.is_file():
        raise ValueError(f'midi2vgm {revision} has no scripts/{name}')
    return path


def _copy(repository, revision, target):
    if not (CHECKOUT / '.git').exists():
        CHECKOUT.parent.mkdir(parents=True, exist_ok=True)
        _git('clone', repository, str(CHECKOUT))
    if not _has(revision):
        _git('-C', str(CHECKOUT), 'fetch', 'origin')
        if not _has(revision):
            raise ValueError(f'midi2vgm {revision} is not in {repository}')
    partial = PINNED / f'{revision}.partial'
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    archive = subprocess.run(['git', '-C', str(CHECKOUT), 'archive', revision], check=True, capture_output=True).stdout
    subprocess.run(['tar', '-x', '-C', str(partial)], input=archive, check=True)
    partial.rename(target)


def revision_of(path):
    """The revision a script runs at: the pin's for the pinned copy, else its checkout's HEAD (a script
    given by hand, for trying another midi2vgm)."""
    path = Path(path).resolve()
    if PINNED.resolve() in path.parents:
        return path.relative_to(PINNED.resolve()).parts[0]
    result = subprocess.run(['git', '-C', str(path.parent), 'rev-parse', 'HEAD'], capture_output=True, text=True)
    return result.stdout.strip() or None
