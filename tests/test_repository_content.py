"""The tracked tree must stay free of ROM-derived and borrowed media."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {'.smc', '.sfc', '.srm', '.sram', '.state', '.bin', '.mid', '.midi', '.vgm', '.lzh', '.wav', '.mp3',
             '.mp4', '.m4a', '.apng', '.png', '.bmp', '.spc', '.bdf'}
# A borrowed or ROM-derived file is kept out by its size as well as its suffix, but the route
# definition is plain data this project's own tools write (`add_branches.py`: node names, cursors and
# option numbers, no text or art of the source), and it grows with every way added - it passed
# 512 KiB when the last of the scenario's 547 nodes came in (2026-12-10). So the cap on text is the
# looser one, and anything that is not text keeps the tight one.
LIMIT = 512 * 1024
TEXT_LIMIT = 4 * 1024 * 1024


def is_text(path):
    try:
        path.read_text(encoding='utf-8')
    except (UnicodeDecodeError, OSError):
        return False
    return True


def tracked():
    result = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '-co', '--exclude-standard'],
                            capture_output=True, text=True)
    return [line for line in result.stdout.splitlines() if line] if result.returncode == 0 else None


class RepositoryContent(unittest.TestCase):
    def test_no_media_or_large_files(self):
        files = tracked()
        if files is None:
            self.skipTest('not a git checkout')
        media = [f for f in files if Path(f).suffix.lower() in FORBIDDEN]
        self.assertEqual(media, [])
        large = [f for f in files if (ROOT / f).is_file()
                 and (ROOT / f).stat().st_size > (TEXT_LIMIT if is_text(ROOT / f) else LIMIT)]
        self.assertEqual(large, [])


if __name__ == '__main__':
    unittest.main()
