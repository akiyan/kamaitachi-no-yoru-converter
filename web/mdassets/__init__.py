"""Run the CLI's Mega Drive placement loop inside one Pyodide worker."""
from contextlib import contextmanager
from functools import cache
import json
from pathlib import Path
import runpy
import shutil
import sys
from types import SimpleNamespace

from .resources import pack


@contextmanager
def _replace(module, **bindings):
    """Scope adapters to the relevant module, never replace subprocess.run globally."""
    previous = {key: getattr(module, key) for key in bindings}
    try:
        vars(module).update(bindings)
        yield
    finally:
        vars(module).update(previous)


def _title(argv, *, check):
    if not check or argv[0] != sys.executable or Path(argv[1]).name != 'gentitle.py':
        raise ValueError('Unexpected compiler command')
    with _replace(sys, argv=argv[1:]):
        runpy.run_path(argv[1], run_name='__main__')


def _compile(work, route, assets, title_art, title, room, kept):
    """The input staging and compile_port invocation in targets/md/engine/build.sh."""
    import compile_port
    from build_rom import ENGINE
    from megadrive.engine import main_source

    src = work / 'src'
    out = work / 'out'
    src.mkdir(parents=True)
    out.mkdir()
    (work / 'res').mkdir()
    # check_op_handlers reads the same source the toolchain will compile.
    (src / 'main.c').write_bytes(main_source())
    shutil.copyfile(ENGINE / 'res/resources.res', work / 'res/resources.res')
    font = work / 'assets/font'
    (font / 'charmap').mkdir(parents=True)
    for name in ('kamaitachi_rom_font.bdf', 'kamaitachi_font_metadata.json'):
        shutil.copyfile(assets / 'font' / name, font / name)
    shutil.copyfile(assets / 'font/ui-glyphs.json', font / 'charmap/kamaitachi_charmap_full.json')
    for stem in ('back_img', 'effect_img', 'silhouette_img'):
        for ext in ('.c', '.h'):
            shutil.copyfile(assets / (stem + ext), src / (stem + ext))
    env = dict(PORT_FIXED_ROOM=str(room), PORT_FIXED_PAGES=json.dumps(kept or {}))
    with _replace(compile_port, os=SimpleNamespace(environ=env), subprocess=SimpleNamespace(run=_title)):
        compile_port.compile_ir(
            route, src / 'script.h', out / 'used_glyphs.txt',
            backgrounds=assets / 'manifest.json', silhouettes=assets / 'silhouettes.json',
            audio=assets / 'audio.json', profile=assets / 'profile/profile.json',
            credits=assets / 'credits/staff-roll.json', title_art=title_art,
            title_source=assets / 'title' if title and (assets / 'title/title.json').is_file() else None,
            logo=assets / 'logo' if title and (assets / 'logo/logo_data.h').is_file() else None)


def build(run, route, assets, jobs=2, title_art=None, title=True, mapper='sega', gallery=None):
    """Supply the worker's engine builder to the same placement loop as the CLI."""
    import build_rom
    from megadrive.engine import link
    from xgm2.xgc import pack_xgm2

    if mapper not in build_rom.MD_MAPPERS:
        raise ValueError(f'Unsupported Mega Drive mapper: {mapper!r}')
    if gallery:
        raise ValueError('Gallery mode requires the CLI')
    work = run / 'workspace'
    if work.exists():
        raise FileExistsError('Use a new MD workspace')
    # A new page layout doesn't change XGM2. Drop this cache after assembly.
    compress = cache(pack_xgm2)

    def engine(room, mode, kept=None):
        if work.exists():
            shutil.rmtree(work)
        _compile(work, route, assets, title_art, title, room, kept)
        link(work, mapper, pack(work / 'res', compress))

    with _replace(sys, path=[str(build_rom.ENGINE / 'scripts'), *sys.path]):
        return build_rom.assemble(run, route, assets, title, mapper, engine, lambda: dict(head=None, status=''))
