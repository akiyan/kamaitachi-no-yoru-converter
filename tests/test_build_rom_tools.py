"""build_rom.missing_tools and sgdk_problems: the engine build's tools are checked before a conversion starts."""
import os
from pathlib import Path
import shutil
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

    def test_sgdk_not_set_up(self):
        self.assertIn('setup-sgdk-linux.sh', build_rom.sgdk_problems(self.tmp / 'sgdk')[0])
        sgdk = self.tmp / 'sgdk'
        (sgdk / 'inc/snd').mkdir(parents=True)
        (sgdk / 'makefile.gen').write_text('')
        (sgdk / 'inc/snd/xgm2.h').write_text('XGM2_playPackedPCMEx XGM2_PCM_START_ALIGN')
        self.assertEqual(len(build_rom.sgdk_problems(sgdk)), 1)            # library and tools not built
        (sgdk / 'lib').mkdir()
        (sgdk / 'lib/libmd.a').write_text('')
        for tool in build_rom.SGDK_TOOLS:
            program(sgdk / 'bin' / tool)
        self.assertEqual(build_rom.sgdk_problems(sgdk), [])


if __name__ == '__main__':
    unittest.main()
