"""The tracked tree must stay free of ROM-derived and borrowed media."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {'.smc', '.sfc', '.srm', '.sram', '.state', '.bin', '.mid', '.midi', '.vgm', '.lzh', '.wav', '.mp3',
             '.mp4', '.m4a', '.apng', '.png', '.bmp', '.spc', '.bdf'}
LIMIT = 512 * 1024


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
        large = [f for f in files if (ROOT / f).is_file() and (ROOT / f).stat().st_size > LIMIT]
        self.assertEqual(large, [])


if __name__ == '__main__':
    unittest.main()
