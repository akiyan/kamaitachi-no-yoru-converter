"""Publish the pinned, patched mml2vgm console compiler for a browser worker."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DEST = HERE.parent / 'public/runtime/mml'
TABLE = ROOT / 'data/audio/early-solution-music.json'
PATCH = ROOT / 'converter/common/mml2vgm-xgm2-pcm.patch'


def build(work, source):
    revision = json.loads(TABLE.read_text())['mml2vgm']['revision']
    # Use committed blobs only, never the local working tree or build products.
    archive = work / 'upstream.tar'
    subprocess.run(['git', '-C', source, 'archive', '-o', archive, revision, 'LICENSE.txt',
                    'mml2vgm/Corex64', 'mml2vgm/mvcx64/mvc.cs', 'mml2vgm/mml2vgmIDEx64/MDSound.dll'], check=True)
    subprocess.run(['tar', '-xf', archive], cwd=work, check=True)
    subprocess.run(['git', 'init', '-q'], cwd=work, check=True)
    subprocess.run(['git', 'apply', PATCH], cwd=work, check=True)
    subprocess.run(['git', 'apply', HERE / 'browser-host.patch'], cwd=work, check=True)
    if 'Environment.Exit' in (work / 'mml2vgm/mvcx64/mvc.cs').read_text():
        raise RuntimeError('Unexpected mvc exit path')

    project = work / 'bridge'
    project.mkdir()
    for file in ('Mml.csproj', 'Mml.cs'):
        shutil.copyfile(HERE / file, project / file)
    env = dict(os.environ, DOTNET_NOLOGO='1', DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_PROCESSOR_COUNT='2')
    stage = work / 'out'
    # A PDB path in linked assemblies would leak the temporary directory and
    # change the framework fingerprints on every rebuild.
    subprocess.run(['dotnet', 'publish', 'Mml.csproj', '-c', 'Release', '-m:2', '--disable-build-servers',
                    '-p:DebugType=None', '-p:DebugSymbols=false', f'-p:PathMap={work}=/mml-src', '-o', stage],
                   env=env, cwd=project, check=True)
    public = stage / 'wwwroot'
    if not (public / '_framework/dotnet.js').is_file():
        raise RuntimeError('WebAssembly publish did not produce dotnet.js')
    shutil.copyfile(HERE / 'bridge.js', public / 'bridge.js')
    shutil.copyfile(work / 'LICENSE.txt', public / 'LICENSE-mml2vgm.txt')
    (public / 'REVISION').write_text(f'{revision}\npatch {hashlib.sha256(PATCH.read_bytes()).hexdigest()}\n')
    DEST.parent.mkdir(parents=True, exist_ok=True)
    if DEST.exists():
        if DEST.resolve() != DEST or not (DEST / 'REVISION').is_file():
            raise RuntimeError(f'Not a generated runtime: {DEST}')
        shutil.rmtree(DEST)
    shutil.copytree(public, DEST)
    print(f'mml2vgm {revision} -> {DEST}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=os.environ.get('MML2VGM_SOURCE', ROOT / 'vendor/mml2vgm'),
                        help='local mml2vgm git repository with the pinned commit (see setup-mml2vgm-linux.sh)')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='mml-wasm-') as directory:
        build(Path(directory), args.source.resolve())
