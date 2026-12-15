"""ROM-independent Z80 runtime sources to include in the worker's Python archive."""
import subprocess


def sources(root):
    yield root / 'web/z80/linker.py', 'z80/linker.py'
    # Include only tracked source files; layout.h is generated for each build.
    paths = [f'targets/{target}/engine/src/*.{ext}' for target in ('gg', 'msx') for ext in ('c', 'h', 's')]
    paths.extend(['targets/md/engine/src/culprit.c', 'targets/md/engine/src/culprit.h'])
    names = subprocess.check_output(['git', 'ls-files', '-z', '--', *paths], cwd=root).decode().split('\0')
    for name in sorted(filter(None, names)):
        yield root / name, name
