"""Package the sources and notices of msx.wasm (the bridge and the pinned msx-rust core)."""
import hashlib
import importlib.util
from pathlib import Path
import subprocess
import tarfile
import tempfile

from prepare import PATHS, REPO as UPSTREAM, REV, ROOT, SOURCE, URL

# The same review rules and archive layout as player.wasm's sources. (Its own
# `from prepare import ...` resolves to this directory's prepare; it is not used.)
_spec = importlib.util.spec_from_file_location('sega_sources', ROOT.parent / 'emulator/sources.py')
_sega = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sega)
add, check_source = _sega.add, _sega.check_source

REPO = ROOT.parents[1]
PUBLIC = ROOT.parent / 'public/emulator'
BRIDGE = ('Cargo.toml', 'Cargo.lock', 'src/lib.rs', 'prepare.py', 'build.sh', 'sources.py', 'README.md')
# The bundled C-BIOS 0.29a ROMs are binary; they are checked against the pinned commit's blobs.
CBIOS = {'firmware/cbios/cbios_main_msx1.rom', 'firmware/cbios/cbios_main_msx2.rom', 'firmware/cbios/cbios_sub.rom'}


def bridge(tar):
    for name in BRIDGE:
        path = ROOT / name
        if path.resolve() != path:
            raise ValueError(path)
        data = path.read_bytes()
        check_source(name, data)
        add(tar, 'web/msx-emulator/' + name, data, name == 'build.sh')


def core(tar):
    # Only the staged, pinned files (and the one workspace change). Never recurse through other targets.
    tree = subprocess.check_output(['git', 'ls-tree', '-r', REV, '--', *PATHS], cwd=UPSTREAM, text=True)
    blobs = {line.split('\t')[1]: line.split()[2] for line in tree.splitlines()}
    staged = {path.relative_to(SOURCE).as_posix(): path for path in SOURCE.rglob('*') if not path.is_dir()}
    if set(staged) != set(blobs):
        raise ValueError(f'staged msx-rust differs from {REV}: {sorted(set(staged) ^ set(blobs))}')
    for name, path in sorted(staged.items()):
        if path.resolve() != path:
            raise ValueError(path)
        data = path.read_bytes()
        pristine = hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest() == blobs[name]
        if name in CBIOS:
            if not pristine:
                raise ValueError(f'C-BIOS differs from the pinned commit: {name}')
        elif not pristine or path.suffix not in ('.rs', '.toml', '.txt', '.asm') and name != 'LICENSE':
            check_source(name, data)
        add(tar, path.relative_to(REPO).as_posix(), data)


def main():
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip()
    rust = subprocess.check_output(['rustc', '--version'], text=True).strip()
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as directory:
        archive = Path(directory) / 'msx-sources.tar.gz'
        with tarfile.open(archive, 'w:gz', compresslevel=6) as tar:
            bridge(tar)
            core(tar)
            notice = f"""Converter (akiyan) {commit}: msx-player bridge, GPL-3.0-only, without warranty.
Corresponding Source: ./msx-sources.tar.gz (see converter/web/msx-emulator/README.md);
the rest of the converter is in ./sources.tar.gz.
msx.wasm: {rust}, wasm32-unknown-unknown

msx-rust by takahirox, with akiyan's changes (ASCII16-X mapper, mix gains,
a one-byte fix of C-BIOS's ENASLT in the embedded firmware; see CBIOS-PROVENANCE.txt):
{URL} @ {REV}, MIT License (below). Only the core crate is built.
It embeds C-BIOS 0.29a (BSD 2-Clause, below) and an adaptation of emu2413
(MIT, below). The FM-PAC ROM is an empty 64 KiB image with the "PAC2OPLL" ID,
made by the bridge. No games, commercial BIOS or FM-PAC firmware supplied.

==== msx-rust LICENSE ====
{(SOURCE / 'LICENSE').read_text()}
==== C-BIOS: firmware/cbios/CBIOS-LICENSE.txt ====
{(SOURCE / 'firmware/cbios/CBIOS-LICENSE.txt').read_text()}
==== C-BIOS provenance: firmware/cbios/CBIOS-PROVENANCE.txt ====
{(SOURCE / 'firmware/cbios/CBIOS-PROVENANCE.txt').read_text()}
==== emu2413: third-party/emu2413-LICENSE.txt ====
{(SOURCE / 'third-party/emu2413-LICENSE.txt').read_text()}"""
            add(tar, 'web/msx-emulator/NOTICE.txt', notice.encode())
        PUBLIC.mkdir(parents=True, exist_ok=True)
        archive.replace(PUBLIC / archive.name)
        (PUBLIC / 'msx-NOTICE.txt').write_text(notice)


if __name__ == '__main__':
    main()
