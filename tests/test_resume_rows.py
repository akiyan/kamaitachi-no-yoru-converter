"""The resume and scene rows in the story window (compile_port: resume_row, scene_widths, pack_scene,
read by main.c portResumeKey, portFindResume and portSceneRow). Synthetic rows."""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'targets/md/engine/scripts')]
spec = importlib.util.spec_from_file_location('compile_port', ROOT / 'targets/md/engine/scripts/compile_port.py')
compile_port = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compile_port)


class SceneRowTests(unittest.TestCase):
    def test_each_word_takes_the_bytes_its_column_needs(self):
        rows = [(3, 0xFFFF, 300, 0, 0xFFFF), (96, 212, 9225, 0, 5), (0, 427, 0, 0, 0xFE)]
        widths = compile_port.scene_widths(rows)
        self.assertEqual(widths, [1, 2, 2, 0, 1])
        for row in rows:
            packed = compile_port.pack_scene(row, widths)
            self.assertEqual(len(packed), 6)
            self.assertEqual(compile_port.unpack_scene(packed, widths), list(row))

    def test_a_byte_cannot_stand_for_0xff_itself(self):
        self.assertEqual(compile_port.scene_widths([(0xFF,), (1,)]), [2])


class ResumeRowTests(unittest.TestCase):
    def test_a_row_is_ten_bytes(self):
        self.assertEqual(compile_port.resume_row(65, 14, 0x8004, 0xFFF4, 31237, 1589),
                         bytes([65, 14, 0x80, 0x04, 0xFF, 0xF4, 0x7A, 0x05, 0x06, 0x35]))

    def test_a_key_the_row_cannot_hold_stops_the_build(self):
        for args in ((256, 5, 0, 0, 0, 0), (0, 256, 0, 0, 0, 0), (0, 5, 0, 0, 0x10000, 0)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                compile_port.resume_row(*args)


if __name__ == '__main__':
    unittest.main()
