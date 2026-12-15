"""Stage the pinned msx-rust core (akiyan's fork, ASCII16-X) used by the MSX2 player."""
from pathlib import Path
import io
import subprocess
import tarfile

# akiyan/msx-rust, branch akiyan: upstream takahirox/msx-rust plus one commit
# (ASCII16-X, mix gains, C-BIOS ENASLT fix). Change log: https://github.com/akiyan/msx-rust-ops
REV = 'd61f25c1d6ff4bbbf3e5fe737f9d2b4997dc932d'
URL = 'https://github.com/akiyan/msx-rust.git'
ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'target/msx-rust'
REPO = ROOT / 'target/upstream'
# The core and what it embeds or names in its notices; the browser app and tests stay out.
PATHS = ['Cargo.toml', 'LICENSE', 'crates/msx-core/Cargo.toml', 'crates/msx-core/src',
         'firmware/cbios', 'firmware/ROM-LICENSE.txt', 'third-party']


def replace(path, old, new):
    file = SOURCE / path
    text = file.read_text()
    if text.count(old) != 1:
        raise ValueError(f'unexpected source: {path}: {old}')
    file.write_text(text.replace(old, new))


def prepare():
    if not REPO.exists():
        subprocess.run(['git', 'init', '--bare', REPO], check=True)
    git = ['git', '-C', REPO]
    if subprocess.run([*git, 'cat-file', '-e', REV], stderr=subprocess.DEVNULL).returncode:
        subprocess.run([*git, 'fetch', '--depth=1', URL, REV], check=True)
    archive = subprocess.check_output([*git, 'archive', REV, '--', *PATHS])
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(SOURCE, filter='data')
    # Only the core is built; the workspace's Wasm frontend crate is not staged.
    replace('Cargo.toml', 'members = ["crates/msx-core", "crates/msx-wasm"]', 'members = ["crates/msx-core"]')


if __name__ == '__main__':
    prepare()
