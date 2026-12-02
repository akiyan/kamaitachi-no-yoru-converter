"""$103F (the palette morph) and the snow's palette: compiled from synthetic routes."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'targets/md/engine/scripts'), str(ROOT / 'converter/common'), str(ROOT / 'converter/md')]
import compile_port  # noqa: E402
from port_route import extract, morph_lut  # noqa: E402


def route(*steps):
    events = []
    for step in steps:
        if step == 'text':
            events.append(dict(node='t', event=dict(op='text', text='x', glyph_codes=[1],
                                                    source_ready_cursor=dict(bank=1, address=0x8000 + 2 * len(events), bit_buffer=1))))
        else:
            token, *args = step
            events.append(dict(node='t', event=dict(op='control', token=token, arguments=[dict(value=v) for v in args],
                                                    source_ready_cursor=dict(bank=1, address=0x8000 + 2 * len(events), bit_buffer=1))))
    return events


class MorphTest(unittest.TestCase):
    def compile(self, *steps):
        backgrounds = dict(resources=[dict(sfc_id=5, md_id=0), dict(sfc_id=6, md_id=1), dict(sfc_id=7, md_id=2)])
        pages, deferred, program, _, *_ = extract(dict(names={}, events=route(*steps)), backgrounds, compile_port.OPS,
                                                 compile_port.PUNCT, compile_port.key)
        return list(zip(program[::2], program[1::2])), pages, deferred

    def test_the_step_rides_on_the_loads_after_it(self):
        ops = compile_port.OPS
        pairs, pages, deferred = self.compile((0x103F, 30), (0x1027, 127, 5), 'text', (0x1028, 127), (0x103F, 12),
                                              (0x1027, 127, 6), 'text', (0x1028, 127), (0x1027, 127, 7), 'text',
                                              (0x1028, 127), (0x103F, 30), (0x1027, 127, 5), 'text')
        loads = [i for i, (op, _) in enumerate(pairs) if op == ops['BG']]
        after = [pairs[i + 1] if pairs[i + 1][0] == ops['PORT_MORPH'] else None for i in loads]
        # 30 is the usual step (the MD's full colors); 12 stays until the next $103F. (The first BG is
        # the program's opening picture.)
        self.assertEqual(after[-4:], [None, (ops['PORT_MORPH'], 12), (ops['PORT_MORPH'], 12), None])
        self.assertEqual([p['scene']['morph'] for p in pages][-4:], [0, 12, 12, 0])
        self.assertNotIn(0x103F, [d['token'] for d in deferred])

    def test_the_lut_darkens_and_keeps_black(self):
        self.assertEqual(morph_lut(31), list(range(8)))
        dark = morph_lut(12)
        self.assertEqual(dark[0], 0)
        self.assertEqual(dark, sorted(dark))
        self.assertLess(dark[7], 4)


class SnowPaletteTest(unittest.TestCase):
    def test_pictures_on_screen_while_snow_falls(self):
        import build_route_backgrounds as backgrounds
        events = route((0x1027, 127, 5), 'text', (0x1028, 127), (0x103A, 9), (0x1027, 127, 6), 'text',
                       (0x103A, 0), (0x1027, 127, 7), (0x103A, 8), 'text', (0x103A, 0))
        self.assertEqual(backgrounds.snow_backgrounds(dict(events=events)), {6, 7})


if __name__ == '__main__':
    unittest.main()


class LineEffectsTest(unittest.TestCase):
    def test_blinds_and_the_wave(self):
        ops = compile_port.OPS
        backgrounds = dict(resources=[dict(sfc_id=5, md_id=0)])
        events = route((0x1027, 127, 5), 'text', (0x103A, 42), 'text', (0x1025,), 'text', (0x1028, 127), (0x103A, 0),
                       (0x1027, 127, 5), 'text', (0x103A, 7), (0x1027, 127, 5), 'text')
        pages, deferred, program, _, *_ = extract(dict(names={}, events=events), backgrounds, ops, compile_port.PUNCT,
                                                 compile_port.key)
        pairs = list(zip(program[::2], program[1::2]))
        self.assertEqual([arg for op, arg in pairs if op == ops['PORT_WAVE']], [1, 0])
        self.assertEqual(sum(op == ops['PORT_SHUTTER'] for op, _ in pairs), 1)
        self.assertEqual([p['scene']['wave'] for p in pages][-4:], [1, 1, 0, 0])
        self.assertFalse({0x103A} & {d['token'] for d in deferred})
