"""Test the worker adapter without a ROM, Pyodide or the SDCC binaries."""
from pathlib import Path
import runpy
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class LinkerTest(unittest.TestCase):
    def test_worker_tools_are_local_to_the_two_builders(self):
        gg, msx = SimpleNamespace(), SimpleNamespace()
        worker = Mock()
        native = subprocess.run
        with patch.dict(sys.modules, {'gg_rom': gg, 'msx_rom': msx, 'sdcc_js': worker,
                                      'pyodide.ffi': SimpleNamespace(to_js=tuple)}):
            adapter = runpy.run_path(Path(__file__).with_name('linker.py'))
            adapter['install']()
            self.assertIs(subprocess.run, native)
            for builder, tool in ((gg, 'sdasz80'), (msx, 'sdcc')):
                builder.subprocess.run([builder.tool(tool), '-o', 'test.rel'], check=True)
                worker.run.assert_called_with((tool, '-o', 'test.rel'))
            with self.assertRaises(ValueError):
                gg.tool('other')
            worker.run.side_effect = RuntimeError('link failed')
            with self.assertRaisesRegex(RuntimeError, 'link failed'):
                msx.subprocess.run(['sdcc'], check=True)
