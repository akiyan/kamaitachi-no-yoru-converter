"""Stage the Python runtime at build time. No ROM or converter output is an input."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

WEB = Path(__file__).resolve().parents[1]
ROOT = WEB.parent
RUNTIME = WEB / 'public/runtime'
PY = WEB / 'node_modules/pyodide'
DECODERS = '''cpu65816 decode_seq decompress_backgrounds decompress_silhouettes dump_huffman_tokens
export_font export_scenario_ir picture_effect_0b picture_effect_30 render_backgrounds render_huffman_preview
render_sample render_silhouettes romlib scenario_render script_graph script_parser sdsp snes_dsp spc_core
spc_host spc_upload_sim'''.split()


def download(path, url, digest):
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
        return
    with urllib.request.urlopen(url, timeout=120) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'Incorrect digest: {path.name}')
    path.write_bytes(data)


def python():
    dest = RUNTIME / 'python'
    dest.mkdir(parents=True, exist_ok=True)
    version = json.loads((PY / 'package.json').read_text())['version']
    lock = json.loads((PY / 'pyodide-lock.json').read_text())
    notices = []
    for source, digest in [
        (f'pyodide/pyodide/{version}', '1f256ecad192880510e84ad60474eab7589218784b9a50bc7ceee34c2b91f1d5'),
        (f'python/cpython/v{lock["info"]["python"]}', 'b0e25a78cffb43f4d92de8b61ccfa1f1f98ecbc22330b54b5251e7b6ba010231'),
        ('emscripten-core/emscripten/5.0.3', '620a78084fc7ca97c0b5dea9abf891f3ffcadfdbf305276f099c9c4e12fc1d86'),
    ]:
        project, tag = source.rsplit('/', 1)
        path = dest / (project.split('/')[1] + '-LICENSE.txt')
        download(path, f'https://raw.githubusercontent.com/{source}/LICENSE', digest)
        notices.extend([f'Source: https://github.com/{project}/tree/{tag}', path.read_text()])
    for name in ('pyodide.mjs', 'pyodide.asm.mjs', 'pyodide.asm.wasm', 'python_stdlib.zip', 'pyodide-lock.json'):
        shutil.copyfile(PY / name, dest / name)
    for package in ('numpy', 'pillow'):
        entry = lock['packages'][package]
        if entry['depends']:
            raise ValueError(f"Check dependencies for {package}: {entry['depends']}")
        path = dest / entry['file_name']
        download(path, f'https://cdn.jsdelivr.net/pyodide/v{version}/full/{path.name}', entry['sha256'])
        with zipfile.ZipFile(path) as wheel:
            for name in sorted(wheel.namelist()):
                if '.dist-info/licenses/' in name and not name.endswith('/'):
                    notices.extend([name, wheel.read(name).decode()])
    (dest / 'LICENSES.txt').write_text('\n\n'.join(notices))


def sources():
    from z80.sources import sources as z80_sources
    # Never walk a decoder workspace, inputs, caches, engine vendor trees, etc.
    names = subprocess.check_output(['git', 'ls-files', '-z', '--', 'convert.py', 'converter/*/*.py',
                                     'data/*/*.json', 'targets/md/engine/scripts/*.py',
                                     'targets/md/engine/res/resources.res', 'targets/md/engine/sgdk.json',
                                     'converter/common/mml2vgm-xgm2-pcm.patch'],
                                    cwd=ROOT).decode().split('\0')
    for name in sorted(filter(None, names)):
        yield ROOT / name, name
    for stem in DECODERS:
        name = f'decoder/tools/{stem}.py'
        yield ROOT / name, name
    yield from z80_sources(ROOT)
    for name in ('player/album.json', 'pcm/pcm_bridge.py', 'pcm/effects.py', 'xgm2/xgc.py',
                 'megadrive/engine.py', 'megadrive/out/sdk.zip', 'mdassets/__init__.py', 'mdassets/resources.py'):
        yield WEB / name, name
    for filename in ('album.py', 'browser.py', 'story.py'):
        yield WEB / 'python' / filename, filename
    for target, files in {'gg': ['code.bin', 'art.bin', 'glyphs.json'], 'msx': ['code.bin', 'layout.json'],
                          'md': ['player.dat', 'SGDK-LICENSE.txt']}.items():
        player = WEB / 'player' / target
        module = player / f'{target}_player.py'
        yield module, str(module.relative_to(WEB))
        for filename in files:
            path = player / 'out' / filename
            yield path, str(path.relative_to(WEB))


def main():
    sys.path.insert(0, str(WEB))
    from player.msx.build import check_layout
    check_layout(json.loads((WEB / 'player/msx/out/layout.json').read_text()))
    python()
    with zipfile.ZipFile(RUNTIME / 'conversion.zip', 'w') as archive:
        for path, name in sources():
            if path.is_symlink():
                raise ValueError(path)
            archive.writestr(zipfile.ZipInfo(name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    for name, files in {'spc': ['core.js', 'dsp.js', 'host.js', 'index.js', 'tables.js'],
                        'pcm': ['pcm.mjs', 'effects.mjs'], 'sdcc': ['index.js']}.items():
        dest = RUNTIME / name
        dest.mkdir(exist_ok=True)
        for filename in files:
            shutil.copyfile(WEB / name / filename, dest / filename)
    shutil.copytree(WEB / 'megadrive/out/runtime', RUNTIME / 'megadrive', dirs_exist_ok=True)


if __name__ == '__main__':
    main()
