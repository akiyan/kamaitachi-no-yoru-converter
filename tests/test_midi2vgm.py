import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common')]
import midi2vgm  # noqa: E402


def git(*args, cwd):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class PinTest(unittest.TestCase):
    def test_script_runs_at_the_pinned_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            upstream = root / 'upstream'
            (upstream / 'scripts').mkdir(parents=True)
            git('init', '-q', cwd=upstream)
            (upstream / 'scripts/gen.py').write_text('first\n')
            git('add', '.', cwd=upstream)
            git('-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'one', cwd=upstream)
            pinned = git('rev-parse', 'HEAD', cwd=upstream)
            (upstream / 'scripts/gen.py').write_text('second\n')
            git('-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qam', 'two', cwd=upstream)
            mapping = root / 'music.json'
            mapping.write_text(json.dumps(dict(converter=dict(repository=str(upstream), revision=pinned))))
            with mock.patch.object(midi2vgm, 'CHECKOUT', root / 'vendor/midi2vgm'), \
                    mock.patch.object(midi2vgm, 'PINNED', root / 'vendor/midi2vgm-pinned'):
                path = midi2vgm.script('gen.py', mapping)         # clones, then copies the pinned commit
                self.assertEqual(path.read_text(), 'first\n')
                self.assertEqual(midi2vgm.revision_of(path), pinned)
                self.assertEqual(midi2vgm.revision_of(root / 'vendor/midi2vgm/scripts/gen.py'),
                                 git('rev-parse', 'HEAD', cwd=upstream))
                with self.assertRaises(ValueError):
                    midi2vgm.script('missing.py', mapping)


if __name__ == '__main__':
    unittest.main()
