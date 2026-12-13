"""build_rom.missing_tools and sgdk_problems: the engine build's tools are checked before a conversion starts."""
import json
import os
import random
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'converter/md'))
import build_rom  # noqa: E402


def program(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\n')
    os.chmod(path, 0o755)


class MissingToolsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def env(self, **more):
        return dict(PATH=str(self.bin), HOME=str(self.tmp / 'home'), **more)

    def test_names_every_missing_program(self):
        missing = build_rom.missing_tools(self.env())
        self.assertEqual([m.split()[0] for m in missing], ['m68k-elf-gcc', 'java', 'make', 'ffmpeg'])

    def test_finds_the_compiler_where_build_sh_looks(self):
        for tool in ('java', 'make', 'ffmpeg'):
            program(self.bin / tool)
        program(self.tmp / 'home/toolchains/mars/m68k-elf/bin/m68k-elf-gcc')   # the default MARSDEV
        self.assertEqual(build_rom.missing_tools(self.env()), [])
        program(self.tmp / 'mars/m68k-elf/bin/m68k-elf-gcc')
        shutil.rmtree(self.tmp / 'home')
        self.assertEqual(build_rom.missing_tools(self.env(MARSDEV=str(self.tmp / 'mars'))), [])

    def sgdk(self):
        """A git checkout with SGDK's makefile, pinned (by a table of its own) to its one commit."""
        sgdk = self.tmp / 'sgdk'
        sgdk.mkdir()
        (sgdk / 'makefile.gen').write_text('')
        git = lambda *a: subprocess.run(['git', '-C', str(sgdk), *a], check=True, capture_output=True, text=True)
        git('init', '-q')
        git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'pin')
        pin = self.tmp / 'sgdk.json'
        pin.write_text(json.dumps(dict(revision=git('rev-parse', 'HEAD').stdout.strip())))
        return sgdk, pin, git

    def test_sgdk_not_set_up(self):
        self.assertIn('setup-sgdk-linux.sh', build_rom.sgdk_problems(self.tmp / 'sgdk')[0])
        sgdk, pin, _git = self.sgdk()
        self.assertEqual(len(build_rom.sgdk_problems(sgdk, pin)), 1)       # library and tools not built
        (sgdk / 'lib').mkdir()
        (sgdk / 'lib/libmd.a').write_text('')
        for tool in build_rom.SGDK_TOOLS:
            program(sgdk / 'bin' / tool)
        self.assertEqual(build_rom.sgdk_problems(sgdk, pin), [])

    def test_sgdk_at_another_revision(self):
        sgdk, pin, git = self.sgdk()
        (sgdk / 'lib').mkdir()
        (sgdk / 'lib/libmd.a').write_text('')
        for tool in build_rom.SGDK_TOOLS:
            program(sgdk / 'bin' / tool)
        git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'moved on')
        problems = build_rom.sgdk_problems(sgdk, pin)
        self.assertEqual(len(problems), 1)
        self.assertIn(git('rev-parse', '--short=7', 'HEAD').stdout.strip(), problems[0])
        shutil.rmtree(sgdk / '.git')
        self.assertIn('not a git checkout', build_rom.sgdk_problems(sgdk, pin)[0])

    def test_the_pin_is_a_whole_commit(self):
        pin = json.loads(build_rom.SGDK_PIN.read_text())
        self.assertRegex(pin['revision'], '^[0-9a-f]{40}$')
        self.assertTrue(pin['repository'].startswith('https://'))



class SongSamplesTests(unittest.TestCase):
    """build_rom.check_song_samples: a song's PCM samples go into the ROM as its XGM2 file has them
    (rescomp's xgm2tool flipped their sign before akiyan/SGDK 6e2b0c5)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / 'bgm').mkdir()
        self.samples = random.Random(1).randbytes(256)          # no stretch of it equals its own sign flip
        head = b'XGM2' + bytes([0x10, 0]) + (1).to_bytes(2, 'little') + (1).to_bytes(2, 'little') + bytes(2)
        (self.tmp / 'bgm/300.xgm').write_bytes(head + b'\xff' * 248 + self.samples + b'\xff' * 256)
        (self.tmp / 'audio.json').write_text(json.dumps({'bgm_files': {'0': {'file': '300.xgm'}}}))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_samples_as_written_pass(self):
        build_rom.check_song_samples(b'\x00' * 100 + self.samples + b'\x00' * 100, self.tmp)

    def test_sign_flipped_samples_stop_the_build_and_say_so(self):
        flipped = bytes(b ^ 0x80 for b in self.samples)
        with self.assertRaisesRegex(ValueError, 'sign-flipped'):
            build_rom.check_song_samples(b'\x00' * 100 + flipped, self.tmp)

if __name__ == '__main__':
    unittest.main()
