"""Picture effects $1E/$14: the blades' geometry and their compilation, on synthetic data."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'targets/md/engine/scripts'))
import blades  # noqa: E402
import compile_port  # noqa: E402
from port_route import extract  # noqa: E402


class Geometry(unittest.TestCase):
    def test_the_blades_turn_counterclockwise_from_up_and_right(self):
        import numpy as np
        m = blades.masks(np)
        self.assertEqual(m.shape, (blades.FRAMES - 1, 224, 256))
        # Just after the ray up and right of the middle, and the opposite ray down and left.
        self.assertTrue(m[5][112 - 40, 128 + 30] and m[5][112 + 40, 128 - 30])
        # Just short of the start ray (a little under it) is the last to go.
        self.assertFalse(m[60][112 - 20, 128 + 40])
        self.assertTrue(m[blades.FRAMES - 2][112 - 20, 128 + 40])
        # Covered pixels only grow.
        self.assertTrue((m[1:] >= m[:-1]).all())

    def test_the_runtime_test_matches(self):
        import numpy as np
        m = blades.masks(np)
        for f in (0, 20, 83):
            for x, y in ((0, 0), (255, 223), (128, 112), (200, 30), (17, 150)):
                self.assertEqual(bool(m[f][y, x]), blades.covered(x, y, blades.LINES[f]))

    def test_the_tiles_of_the_edges_fit_the_pool(self):
        import numpy as np
        self.assertLessEqual(blades.most_partial(np), blades.POOL)


class Compile(unittest.TestCase):
    def test_close_then_open_the_next_picture(self):
        events = []
        def cmd(token, *args):
            events.append(dict(node='t', event=dict(op='control', token=token, arguments=[dict(value=v) for v in args],
                                                    source_ready_cursor=dict(bank=1, address=0x8000 + 2 * len(events), bit_buffer=1))))
        def text():
            events.append(dict(node='t', event=dict(op='text', text='x', glyph_codes=[1],
                                                    source_ready_cursor=dict(bank=1, address=0x8000 + 2 * len(events), bit_buffer=1))))
        cmd(0x1027, 127, 5); text(); cmd(0x103A, 30); cmd(0x1028, 127); text(); cmd(0x103A, 20); cmd(0x1027, 127, 6); text()
        backgrounds = dict(resources=[dict(sfc_id=5, md_id=0), dict(sfc_id=6, md_id=1)])
        pages, deferred, program, _, *_ = extract(dict(names={}, events=events), backgrounds, compile_port.OPS,
                                                 compile_port.PUNCT, compile_port.key)
        ops = compile_port.OPS
        pairs = list(zip(program[::2], program[1::2]))
        found = [arg for op, arg in pairs if op == ops['PORT_BLADES']]
        self.assertEqual(found, [blades.CLOSE_DELAY, blades.OPEN | blades.OPEN_DELAY])
        opening = pairs.index((ops['PORT_BLADES'], blades.OPEN | blades.OPEN_DELAY))
        self.assertEqual(pairs[opening - 1], (ops['BG'], 1))            # armed before the load
        self.assertNotIn(0x103A, [d['token'] for d in deferred])
        self.assertIn('#define PORT_BLADES 1', blades.header_lines())

    def test_the_table_replays_every_frame(self):
        import numpy as np
        t, m = blades.table(), blades.masks(np)
        offsets = [2 * int.from_bytes(t[2 * i:2 * i + 2], 'big') for i in range(blades.FRAMES)]
        state = np.zeros((224, 256), bool)
        for f in range(blades.FRAMES - 1):
            at = offsets[f]
            while at < offsets[f + 1]:
                word = int.from_bytes(t[at:at + 2], 'big'); cy, cx = divmod(word & 0x7FFF, 32)
                if word & blades.FULL:
                    state[cy * 8:cy * 8 + 8, cx * 8:cx * 8 + 8] = True; at += 2
                    continue
                for r in range(8):
                    row = int.from_bytes(t[at + 2 + 4 * r:at + 6 + 4 * r], 'big')
                    state[cy * 8 + r, cx * 8:cx * 8 + 8] = [(row >> (4 * (7 - i))) & 0xF == 0xF for i in range(8)]
                at += 34
            self.assertTrue((state == m[f]).all(), f)

    def test_flipped_cells_are_refused(self):
        blades.check_unflipped(bytes(4))
        with self.assertRaisesRegex(ValueError, 'flipped'):
            blades.check_unflipped(bytes(2) + (0x0800).to_bytes(2, 'big'))


if __name__ == '__main__':
    unittest.main()
