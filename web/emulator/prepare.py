"""Stage only the pinned Rust sources needed by the two cartridge cores."""
from pathlib import Path
import io
import subprocess
import tarfile

REV = '523370067fb84caa08d020b5e91abaff1e7bef39'
URL = 'https://github.com/jsgroth/jgenesis.git'
ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'target/jgenesis'
REPO = ROOT / 'target/upstream'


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
    paths = ['Cargo.toml', 'LICENSE', 'common', 'config/genesis-config', 'config/smsgg-config',
             'cpu/m68000-emu', 'cpu/z80-emu', 'cpu/sh2-emu']
    paths += ['backend/' + name for name in ('genesis-core', 'genesis-components', 'segacd-core',
              's32x-core', 'smsgg-core', 'ti-sn76489', 'ym-opll')]
    archive = subprocess.check_output([*git, 'archive', REV, '--', *paths, ':!*.bin'])
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(SOURCE, filter='data')
    # 2026-12-15: no frontend/RTC, no native C zstd, no 32X firmware. The
    # standalone MD API still depends on the 32X crate even with no add-on.
    replace('Cargo.toml', '    "frontend/*",\n', '')
    replace('Cargo.toml', 'default-members = ["frontend/jgenesis-gui"]', '')
    replace('common/jgenesis-common/src/lib.rs', 'pub mod timeutils;', '')
    replace('common/jgenesis-common/Cargo.toml', 'js-sys = { workspace = true }', '')
    replace('common/cdrom/Cargo.toml', '"fast_zstd", ', '')
    for name, size in [('sh2_master_boot_rom', 2048), ('sh2_slave_boot_rom', 1024), ('m68k_vectors', 256)]:
        replace('backend/s32x-core/src/bootrom.rs', f'include_bytes!("{name}.bin")', f'&[0; {size}]')


if __name__ == '__main__':
    prepare()
