"""Link repeated decisions and recover an unrecorded arm, using only synthetic events."""
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter' / part) for part in ('common', 'gg')]
import gg_route  # noqa: E402
import route_text  # noqa: E402


def item(node, op, index=0, **fields):
    return dict(node=node, event_index=index, event=dict(op=op, **fields))


def decision(node, selected):
    return item(node, 'choice', selected_option=selected, options=[dict(option_index=i) for i in range(2)])


class FirstPlay(unittest.TestCase):
    def test_each_occurrence_can_take_both_options(self):
        route = dict(events=[decision('first', 0), decision('again', 0), item('a', 'text', glyph_codes=[1])],
                     branches=[dict(choice=dict(index=0), option=1,
                                    events=[decision('again', 1), item('b', 'text', glyph_codes=[2])])])
        gg_route.mark(route, {})
        ways = route_text.ways(route, {})
        links = gg_route.links(route, ways, {}, [None, None])
        self.assertEqual(links[0, 1], {0: (0, 2), 1: (1, 2)})
        self.assertEqual(links[1, 1], links[0, 1])
        # A different event of the same node must not supply a missing alternative.
        route['branches'][0]['events'][0]['event_index'] = 1
        with self.assertRaisesRegex(ValueError, 'Incomplete answer'):
            gg_route.links(route, ways, {}, [None, None])

    def test_missing_fallthrough_joins_after_its_own_paragraph(self):
        gate = item('test', 'conditional_jump', token=0x1012, condition_value=3,
                    true_target=dict(target_node_id='taken'),
                    source_ready_cursor=dict(bank=1, address=2, bit_buffer=0))
        route = dict(events=[item('set', 'control', token=0x1022, arguments=[dict(value=3)]), gate,
                             item('taken', 'text', glyph_codes=[7]), item('join', 'text', glyph_codes=[9])],
                     decisions=[dict(node='test', cursor=[1, 2, 0])], branches=[])
        gg_route.mark(route, {'test': [gate['event'], dict(op='text', glyph_codes=[8]),
                                      dict(op='jump', target=dict(target_node_id='join'))]})
        ways = route_text.ways(route, {})
        self.assertEqual(ways[0].tokens[:2], [('working', 1, 1), ('gate', 1, 2, 1)])
        self.assertEqual(ways[1].tokens[2:], [('glyph', 8), ('glyph', 9)])
        self.assertEqual(gg_route.links(route, ways, {}, [None, None])[0, 1], {0: (1, 2), 1: (0, 2)})
