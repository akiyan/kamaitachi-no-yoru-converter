#!/usr/bin/env python3
"""mml2vgm's console compiler at the one revision the songs are tuned to.

Every song's levels, voices and parts are set by ear and by measurement against the output of one
build of mml2vgm's console compiler (mvcx64), so the revision is pinned in the table
(data/audio/early-solution-music.json: mml2vgm.revision). mml2vgm is a .NET program, not a set of
scripts, so the pin cannot be taken out of a checkout at build time: ./setup-mml2vgm-linux.sh builds the
pinned revision into vendor/mml2vgm-bin/ and leaves REVISION beside the binary. The build reads that file
and stops if it names another revision, and says so where there is no file to read (a compiler built by
hand). It is the only converter this repository runs on the music, since the fan-made MIDI and midi2vgm
left on 2026-11-29.

Moving the pin means measuring the songs' levels again (docs/music.md).
"""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAPPING = ROOT / 'data/audio/early-solution-music.json'
BUILT = ROOT / 'vendor/mml2vgm-bin'          # where setup-mml2vgm-linux.sh puts the pinned compiler
STAMP = 'REVISION'                           # beside the binary, written by that script


def pinned(mapping=MAPPING):
    """(repository, revision) of the pin."""
    entry = json.loads(Path(mapping).read_text())['mml2vgm']
    return entry['repository'], entry['revision']


def revision_of(compiler):
    """The revision the compiler beside `compiler` was built from, or None where nothing says."""
    stamp = Path(compiler).resolve().parent / STAMP
    if not stamp.is_file():
        return None
    return stamp.read_text().split()[0] if stamp.read_text().split() else None


def compiler(given=None, mapping=MAPPING):
    """The compiler to use: the one asked for, else $MML2VGM, else the pinned build.

    Raises where there is none to use. Pair it with `check` to have the revision reported.
    """
    path = Path(given or os.environ.get('MML2VGM', '') or BUILT / 'mvcx64')
    if not path.is_file():
        repository, revision = pinned(mapping)
        raise ValueError("mml2vgm's console compiler (mvcx64) is required for the songs: run "
                         f'./setup-mml2vgm-linux.sh to build {revision[:7]} of {repository} into '
                         f'{BUILT.relative_to(ROOT)}/, or pass --mml2vgm (or set MML2VGM) to a compiler '
                         'of that revision')
    return path


def check(path, mapping=MAPPING):
    """The revision `path` was built from, having stopped if it is not the pinned one.

    Returns (revision or None, a line for the report). A compiler whose revision nothing records is
    used and reported, not refused: the levels were measured against the pin, so a build from anywhere
    else is worth saying out loud without stopping a working checkout.
    """
    _repository, revision = pinned(mapping)
    built = revision_of(path)
    if built is None:
        return None, (f'mml2vgm: {path} does not say which revision it was built from; the songs are '
                      f'tuned to {revision[:7]} (./setup-mml2vgm-linux.sh builds it)')
    if built != revision:
        raise ValueError(f'mml2vgm: {path} was built from {built[:7]}, and the songs levels are set for '
                         f'{revision[:7]} (data/audio/early-solution-music.json: mml2vgm.revision). Build '
                         f'the pinned revision (./setup-mml2vgm-linux.sh), or move the pin and measure the '
                         f'songs levels again (docs/music.md)')
    return built, f'mml2vgm {built[:7]} (pinned)'
