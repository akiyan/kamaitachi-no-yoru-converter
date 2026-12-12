"""build_rom.copy_engine: the engine is copied into the workspace as rsync -a with EXCLUDES did, without rsync."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/md'))
import build_rom  # noqa: E402

# Each kind of pattern in EXCLUDES, with a near miss beside it.
TREE = [
    'build.sh', 'src/main.c', 'src/script.h', 'src/back_img.c', 'src/back_img.h', 'src/deep/script.h',
    'res/resources.res', 'res/font.bin', 'res/keep/font.bin', 'res/sfx.res', 'res/port_bgm/a.xgc',
    'out/rom.bin', 'build/x.o', 'vendor/sgdk/makefile.gen', 'scripts/.git/HEAD', 'scripts/tool.py',
]
KEPT = {'build.sh', 'src/main.c', 'src/deep/script.h', 'res/resources.res', 'res/keep/font.bin', 'scripts/tool.py'}


def listing(root):
    return {p.relative_to(root).as_posix() for p in Path(root).rglob('*') if p.is_file() or p.is_symlink()}


class CopyEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.source = self.tmp / 'engine'
        for rel in TREE:
            path = self.source / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(rel)
        os.chmod(self.source / 'build.sh', 0o755)
        # A link named like a directory pattern is not a directory to rsync, so it is kept.
        (self.source / 'res/out').symlink_to('../out')
        (self.source / 'src/link.c').symlink_to('main.c')

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def copy(self, name):
        target = self.tmp / name
        build_rom.copy_engine(self.source, target)
        return target

    def test_leaves_out_the_excluded_paths(self):
        target = self.copy('work')
        self.assertEqual(listing(target), KEPT | {'res/out', 'src/link.c'})

    def test_keeps_links_and_modes(self):
        target = self.copy('work')
        self.assertEqual(os.readlink(target / 'src/link.c'), 'main.c')
        self.assertEqual(os.readlink(target / 'res/out'), '../out')
        self.assertTrue(os.access(target / 'build.sh', os.X_OK))

    @unittest.skipUnless(shutil.which('rsync'), 'rsync is not installed')
    def test_matches_rsync(self):
        work = self.tmp / 'rsync'
        subprocess.run(['rsync', '-a', *[f'--exclude={p}' for p in build_rom.EXCLUDES],
                        f'{self.source}/', f'{work}/'], check=True)
        self.assertEqual(listing(self.copy('work')), listing(work))


if __name__ == '__main__':
    unittest.main()
