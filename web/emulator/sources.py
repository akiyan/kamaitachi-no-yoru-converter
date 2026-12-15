"""Package the committed converter and the sources used to build player.wasm."""
import hashlib
import io
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import tomllib

from prepare import REPO as UPSTREAM, REV, ROOT, SOURCE, URL

REPO = ROOT.parents[1]
PUBLIC = ROOT.parent / 'public/emulator'
BRIDGE = ('Cargo.toml', 'Cargo.lock', 'src/lib.rs', 'prepare.py', 'build.sh', 'sources.py', 'README.md')
TEXT = set('.c .cs .csproj .css .h .hpp .html .js .json .lua .md .mjs .mts .patch .py .res '
           '.s .sh .svg .ts .txt .webmanifest .yaml .rs .toml .lock'.split())
# Only these reviewed UI assets are binary. Changes require a fresh review.
ASSETS = {
    'web/public/art/noto-serif-jp.woff2': '4e394599b5689e7beac85e6227161eb6b3f092b88d393fa53d7e941f45ee5f24',
    'web/public/art/yuji-syuku.woff2': 'c5625f3513b5f9a4707476d992d7e8a0d0109f9e9418780fadbd65a5b28b434c',
    'web/public/art/winter.webp': '8613ab147a2106a756371cdbc70f065b446b421d39afe92f23c122b1904c6871',  # tools/keyvisual.py
    'web/public/icons/favicon.ico': 'c44a22ce277b741c6f5d82f29647f5f1e817bc20ad13d17fe22d4e47bcbd6182',
}
SENSITIVE = re.compile(
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[a-z0-9]{30}|github_pat_[a-z0-9_]{40}|AKIA[A-Z0-9]{16}'
    r'|https?://[^\s/:]+:[^\s/]+@|(?:token|secret|password|api_key)\s*[:=]\s*["\']?[a-z0-9_+/=-]{15,}'
    r'|[a-z0-9_+/-]{500,}|(?:0x[\da-f]{2},\s*){150,}', re.I)


def check_source(name, data):
    if name in ASSETS and hashlib.sha256(data).hexdigest() == ASSETS[name]:
        return
    path = Path(name)
    if (not re.fullmatch(r'[A-Za-z0-9._/+\-]+', name) or path.is_absolute()
            or any(p.startswith('.') and p != '.gitignore' for p in path.parts)
            or {'out', 'inputs', 'dist', 'node_modules', 'vendor', 'target', 'assets', 'build'} & set(path.parts)
            or re.search(r'(?i)(secret|credential|password|private[-_]?key|\.env\b)', name)
            or (path.suffix not in TEXT and path.name not in ('.gitignore', 'LICENSE', 'makefile'))
            or len(data) > 2**20 or b'\0' in data or SENSITIVE.search(data.decode('utf-8'))):
        raise ValueError(f'Review before distributing: {name}')


def add(tar, name, data, executable=False):
    entry = tarfile.TarInfo('converter/' + name)
    entry.size = len(data)
    entry.mode = 0o755 if executable else 0o644
    tar.addfile(entry, io.BytesIO(data))


def converter(tar, commit):
    # Never walk the checkout: it may contain user ROMs, local credentials and build outputs.
    snapshot = subprocess.check_output(['git', 'archive', commit, '--', '.', ':!web/emulator'], cwd=REPO)
    with tarfile.open(fileobj=io.BytesIO(snapshot)) as archive:
        for member in archive:
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError(member.name)
            data = archive.extractfile(member).read()
            check_source(member.name, data)
            add(tar, member.name, data, member.mode & 0o111)


def player(tar):
    # Include the exact bridge and patched sources. Never recurse through target/.
    for name in BRIDGE:
        path = ROOT / name
        if path.resolve() != path:
            raise ValueError(path)
        data = path.read_bytes()
        check_source(name, data)
        add(tar, 'web/emulator/' + name, data, name == 'build.sh')

    tree = subprocess.check_output(['git', 'ls-tree', '-r', REV], cwd=UPSTREAM, text=True)
    blobs = {line.split('\t')[1]: line.split()[2] for line in tree.splitlines()}
    for path in sorted(SOURCE.rglob('*')):
        name = path.relative_to(SOURCE).as_posix()
        if path.resolve() != path:
            raise ValueError(path)
        if path.is_dir():
            continue
        if name not in blobs or (path.suffix not in ('.rs', '.toml', '.md') and name != 'LICENSE'):
            raise ValueError(path)
        data = path.read_bytes()
        # The upstream VDP tests contain long byte arrays; only scan local changes.
        if hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest() != blobs[name]:
            check_source(name, data)
        add(tar, path.relative_to(REPO).as_posix(), data)


def dependencies(tar, tmp):
    # Relative vendor path keeps Cargo's config relocatable. Start with an empty directory.
    config = subprocess.check_output(['cargo', 'vendor', '--locked', '--versioned-dirs',
                                      '--manifest-path', ROOT / 'Cargo.toml', 'vendor'], cwd=tmp)
    if tomllib.loads(config.decode())['source']['vendored-sources']['directory'] != 'vendor':
        raise ValueError('unexpected cargo vendor config')
    add(tar, 'web/emulator/.cargo/config.toml', config)
    licenses = []
    for crate in sorted((tmp / 'vendor').iterdir()):
        package = tomllib.loads((crate / 'Cargo.toml').read_text())['package']
        licenses.append(f"{crate.name}: {package['license']}")
        for path in sorted(crate.rglob('*')):
            if path.is_symlink():
                raise ValueError(path)
            if path.is_file():
                add(tar, 'web/emulator/' + path.relative_to(tmp).as_posix(), path.read_bytes(),
                    path.stat().st_mode & 0o111)
    return '\n'.join(licenses)


def main():
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip()
    rust = subprocess.check_output(['rustc', '--version'], text=True).strip()
    with tempfile.TemporaryDirectory(dir=ROOT / 'target') as directory:
        tmp = Path(directory)
        archive = tmp / 'sources.tar.gz'
        with tarfile.open(archive, 'w:gz', compresslevel=6) as tar:
            converter(tar, commit)
            player(tar)
            licenses = dependencies(tar, tmp)
            notice = f"""Converter (akiyan) {commit} and sega-player: GPL-3.0-only, without warranty.
Corresponding Source: ./sources.tar.gz (see converter/web/emulator/README.md).
player.wasm: {rust}, wasm32-unknown-unknown
jgenesis by jsgroth and contributors: {URL} @ {REV}, GNU GPL v3.
Modified 2026-12-15: cartridge-only workspace; removed frontend, timeutils,
js-sys and fast_zstd dependencies; replaced 32X firmware with zeroes.
Added the MD/GG WebAssembly bridge. No games or firmware supplied.

Rust dependencies (including build and target-specific dependencies):
Sources and notices: converter/web/emulator/vendor/<crate-version>/.
See also the chd BSD notice in converter/web/emulator/README.md.
{licenses}

{(SOURCE / 'LICENSE').read_text()}"""
            add(tar, 'web/emulator/NOTICE.txt', notice.encode())
        PUBLIC.mkdir(parents=True, exist_ok=True)
        archive.replace(PUBLIC / archive.name)
        (PUBLIC / 'NOTICE.txt').write_text(notice)


if __name__ == '__main__':
    main()
