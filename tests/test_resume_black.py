"""The resume table's black and red screens: text after a fade-out, and after picture effect $0E."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'targets/md/engine/scripts'), str(ROOT / 'converter/md')]
import compile_port  # noqa: E402
from port_route import extract  # noqa: E402


class ResumeBlackTest(unittest.TestCase):
    def test_black_and_red_pages(self):
        events = []
        def cmd(token, *args):
            events.append(dict(node='t', event=dict(op='control', token=token, arguments=[dict(value=v) for v in args],
                                                    source_ready_cursor=dict(bank=1, address=0x8000 + 2 * len(events), bit_buffer=1))))
        def text():
            events.append(dict(node='t', event=dict(op='text', text='x', glyph_codes=[1],
                                                    source_ready_cursor=dict(bank=1, address=0x8000 + 2 * len(events), bit_buffer=1))))
        # A picture, an asynchronous fade-out in the text, a synchronous one, the red screen, its
        # fade-out, and the next picture.
        cmd(0x1027, 127, 5); text(); cmd(0x102A, 110); text(); cmd(0x1028, 127); text(); cmd(0x103A, 14); text()
        cmd(0x1028, 127); text(); cmd(0x1027, 127, 5); text()
        pages, _, program, pcs, *_ = extract(dict(names={}, events=events), dict(resources=[dict(sfc_id=5, md_id=0)]),
                                            compile_port.OPS, compile_port.PUNCT, compile_port.key)
        ops = compile_port.OPS
        # The text under the asynchronous fade resumes on the picture and runs the fade again.
        self.assertEqual([p['scene']['black'] for p in pages], [0, 0, 1, 0, 1, 0])
        self.assertEqual([p['scene']['red'] for p in pages], [0, 0, 0, 1, 0, 0])
        self.assertEqual(program[pcs[1]], ops['FADEOUT'])
        self.assertEqual(program[pcs[1] + 2], ops['TEXTCONT'])
        self.assertEqual({program[pc] for pc in pcs[2:]}, {ops['TEXTCONT']})
        self.assertIn(ops['PORT_RED'], program[::2])

if __name__ == '__main__':
    unittest.main()
