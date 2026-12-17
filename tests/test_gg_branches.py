"""Ways through the route on the Game Gear: branches with an ending of their own and branches that rejoin the
route. Synthetic data only."""
from pathlib import Path
import sys
import unittest
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'converter/common'), str(ROOT / 'converter/gg')]
import extract_route  # noqa: E402
import gg_music  # noqa: E402
import gg_picture  # noqa: E402
import gg_scene  # noqa: E402
import gg_sfx  # noqa: E402
import gg_text  # noqa: E402
import gg_video as video  # noqa: E402
import route_text  # noqa: E402

PUNCT = {token: 0x6E0 + token - 0x1058 for token in range(0x1058, 0x1062)}


def text(*codes):
    return dict(event=dict(op='text', glyph_codes=list(codes)))


def control(token, *values):
    return dict(event=dict(op='control', token=token, arguments=[dict(type='value', value=v) for v in values]))


def choice(selected, count=2):
    options = [dict(option_index=k, preview=[dict(op='text', glyph_codes=[5 + k])]) for k in range(count)]
    return dict(event=dict(op='choice', token=0x1054, options=options, selected_option=selected))


def branch(index, option, events, parent=None, merge=None):
    return dict(choice=dict(index=index), option=option, events=events, parent=parent, merge=merge)


def font():
    widths = {gg_text.CURSOR_ARROW: 6, gg_text.CURSOR_PAGE: 9, gg_text.ELLIPSIS: 12,
              **{c: 10 for c in range(1, 10)}, **{c: 10 for c in route_text.CHOICE_LABELS}}
    rows = {c: (w, [0, 0, 0x8000] + [0] * 13) for c, w in widths.items()}
    return gg_text.Font(rows, set(widths))


class WayTests(unittest.TestCase):
    def test_endings_and_rejoining_branches_are_ways(self):
        route = dict(events=[text(1), choice(0, 3), text(2), text(7)], branches=[
            branch(1, 1, [text(3)], merge=dict(index=3)),   # rejoins the route at text(7), after text(2)
            branch(1, 2, [text(4), choice(0), text(5)]),
            branch(1, 1, [text(6)], parent=1)])             # the second choice's other alternative
        ways = route_text.ways(route, PUNCT)
        self.assertEqual(len(ways), 4)
        self.assertEqual(ways[0].tokens, route_text.tokens(route, PUNCT))
        rejoins = ways[1]
        self.assertEqual((rejoins.parent, rejoins.start, rejoins.option, rejoins.branch), (0, 2, 1, 0))
        self.assertEqual((rejoins.merge, rejoins.rejoin), (3, 3))
        self.assertEqual(rejoins.tokens, ways[0].tokens[:2] + [('glyph', 3), ('glyph', 7)])
        self.assertEqual((ways[2].parent, ways[2].start, ways[2].option, ways[2].branch), (0, 2, 2, 1))
        # each way's tokens come from its own events (the route's before its choice, its own, the route's rest)
        self.assertEqual(route_text.way_events(route, ways[0]), route['events'])
        events, origins = route_text.way_origins(route, rejoins, PUNCT)
        self.assertEqual(events, route['events'][:2] + [text(3)] + route['events'][3:])
        self.assertEqual(len(origins), len(rejoins.tokens))
        self.assertEqual(route_text.way_events(route, ways[3]),
                         route['events'][:2] + [text(4), choice(0)] + [text(6)])
        self.assertEqual(ways[2].tokens[:2], ways[0].tokens[:2])
        self.assertEqual([t[0] for t in ways[2].tokens[2:]], ['glyph', 'choice', 'glyph'])
        self.assertIsNone(ways[2].merge)
        self.assertEqual((ways[3].parent, ways[3].start, ways[3].option, ways[3].branch), (2, 4, 1, 2))
        self.assertEqual(ways[3].tokens[4:], [('glyph', 6)])

    def test_a_way_that_brings_its_own_working_flags_back_stops_these_ports(self):
        # Only the Mega Drive keeps a working flag while playing; here the route's code after the
        # merge would run as if the way had never set it.
        route = dict(events=[text(1), choice(0, 3), text(2), text(7)], branches=[
            dict(branch(1, 1, [text(3)], merge=dict(index=3)), runtime_working=[16])])
        with self.assertRaisesRegex(ValueError, 'working flags of its own'):
            route_text.ways(route, PUNCT)

    def test_a_branch_the_culprits_name_entry_answers_is_left_out_with_those_under_it(self):
        # The name's check picks the alternative (the source draws none): these ports have no entry that
        # leads anywhere but the route's branch, so such a way is named and left out, not built wrong.
        answered = dict(event=dict(op='choice', token=0x1054, selected_option=0,
                                   options=[dict(option_index=k) for k in range(3)]))
        route = dict(events=[text(1), control(0x103B, 0x04), control(0x103B, 0x20), answered, text(2), choice(0),
                             text(3)],
                     branches=[branch(3, 1, [text(4), choice(0), text(5)]),
                               branch(1, 1, [text(6)], parent=0),
                               branch(5, 1, [text(7)])])
        left = []
        ways = route_text.ways(route, PUNCT, left)
        self.assertEqual([way.branch for way in ways], [None, 2])
        self.assertEqual(left, [(0, "answered by the culprit's name entry"), (1, 'under branch 0, left out')])
        self.assertEqual(route_text.ways(route, PUNCT), ways)

    def test_the_main_scenario_keeps_the_branches_that_come_back(self):
        # The MSX2's route.json for now (2026-12-10): the route and its detours, no other ending.
        route = dict(events=[text(1), choice(0), text(2), choice(0), text(3)],
                     branches=[dict(branch(1, 1, [text(4)], merge=dict(index=2)), choice=dict(index=1, node='a')),
                               dict(branch(1, 1, [text(5)]), choice=dict(index=1, node='b')),
                               dict(branch(3, 1, [text(6)], parent=1, merge=dict(index=4)),
                                    choice=dict(index=3, node='c')),
                               dict(branch(3, 1, [text(7), choice(0), text(8)], merge=dict(index=4)),
                                    choice=dict(index=3, node='d')),
                               dict(branch(1, 1, [text(9)], parent=3, merge=dict(index=4)),
                                    choice=dict(index=1, node='e'))])
        main, left = extract_route.main_scenario(route)
        self.assertEqual([b['choice']['node'] for b in main['branches']], ['a', 'd', 'e'])
        self.assertEqual([b['parent'] for b in main['branches']], [None, None, 1])     # e under d, renumbered
        self.assertEqual(main['events'], route['events'])
        self.assertEqual(left, [dict(branch=1, node='b', option=1, reason="ends away from the route: the main "
                                     "scenario only"),
                                dict(branch=2, node='c', option=1, reason='under branch 1, left out')])
        self.assertEqual(len(route['branches']), 5)                                     # the route given stays

    def test_the_main_scenario_keeps_the_ways_to_the_endings_asked_for(self):
        # The MSX2 since 2026-12-13: the main scenario and the ways to the ending where Toru is stabbed.
        end = dict(node='x', cursor=dict(bank=0, address=0, bit_buffer=0), token=0)
        other = dict(end, node='y')
        route = dict(events=[text(1), choice(0), text(2), choice(0), text(3)],
                     branches=[dict(branch(1, 1, [text(4)]), choice=dict(index=1, node='a'), endpoint=end),
                               dict(branch(1, 2, [text(5)]), choice=dict(index=1, node='b'), endpoint=other),
                               dict(branch(1, 1, [text(6)], parent=0), choice=dict(index=1, node='c'),
                                    endpoint=end),
                               dict(branch(1, 1, [text(7)], parent=1), choice=dict(index=1, node='d'),
                                    endpoint=end),
                               dict(branch(1, 2, [text(8)], parent=0), choice=dict(index=1, node='e'),
                                    endpoint=other)])
        main, left = extract_route.main_scenario(route, ['x'])
        self.assertEqual([b['choice']['node'] for b in main['branches']], ['a', 'c'])
        self.assertEqual([b['parent'] for b in main['branches']], [None, 0])
        self.assertEqual([(e['node'], e['reason']) for e in left],
                         [('b', 'ends away from the route: the main scenario only'),
                          ('d', 'under branch 1, left out'),
                          ('e', 'ends away from the route: the main scenario only')])
        self.assertEqual(extract_route.main_scenario(route)[0]['branches'], [])         # none asked for

    def test_ways_that_end_alike_share_the_tail_of_their_code(self):
        """A way carries the story only until it meets a way compiled before it (2026-12-12): the Game
        Gear held 83 copies of it because only a declared `merge` brought a way back."""
        route = dict(events=[text(1), choice(0, 3), text(2), text(7)], branches=[
            branch(1, 1, [text(3), text(7)]),               # its own text, then the route's ending
            branch(1, 2, [text(4), text(7)])])
        ways = route_text.ways(route, PUNCT)
        shares = route_text.shared_tails(route, ways, PUNCT)
        # Both branches reach ('glyph', 7) and jump into the route's code for it, each after its own text.
        self.assertEqual(shares, [None, (0, 3, 3), (0, 3, 3)])

    def test_a_way_shares_no_tail_before_a_choice_its_own_branches_leave_from(self):
        """A branch's BRANCH is in its parent's code, so the parent must still carry that choice."""
        route = dict(events=[text(1), choice(0, 3), text(2), choice(0), text(7)], branches=[
            branch(1, 1, [text(3), choice(0), text(7)]),        # the same ending and the same choice
            branch(1, 1, [text(8)], parent=0)])                 # leaves from the branch's own choice
        ways = route_text.ways(route, PUNCT)
        shares = route_text.shared_tails(route, ways, PUNCT)
        # Way 1 could jump at its choice (token 3), but way 2 leaves from it, so it goes on to the ending.
        self.assertEqual([s[2] if s else None for s in shares], [None, 4, None])
        self.assertEqual(shares[1][:2], (0, 4))

    def test_a_way_jumps_into_a_way_that_jumps_on_itself(self):
        """Sharing chains: way 2 takes way 1's own text, which ends by jumping into the route's."""
        route = dict(events=[text(1), choice(0, 3), text(2), text(7)], branches=[
            branch(1, 1, [text(3), text(7)]),
            branch(1, 2, [text(3), text(7)])])                  # the same text as branch 0
        ways = route_text.ways(route, PUNCT)
        shares = route_text.shared_tails(route, ways, PUNCT)
        self.assertEqual([shares[1], shares[2]], [(0, 3, 3), (1, 2, 2)])
        # A jump lands only where the partner carries code: way 1 carries its token 2, not its token 3.
        self.assertEqual(route_text.shared_tails(route, ways[:2], PUNCT)[1], (0, 3, 3))

    def test_route_without_branches_is_one_way(self):
        self.assertEqual(route_text.ways(dict(events=[text(1)]), PUNCT), [route_text.Way([('glyph', 1)])])

    def test_delays_and_waits_of_frames(self):
        events = [control(0x1002), text(1), control(0x1006), text(2), control(0x1006), control(0x1004), text(3),
                  control(0x1002), control(0x1001, 10), control(0x1001, 34), control(0x1048, 1, 7)]
        self.assertEqual(route_text.tokens(dict(events=events), PUNCT),
                         [('glyph', 1), ('delay', 3), ('glyph', 2), ('delay', 1), ('glyph', 3), ('delay', 0),
                          ('sync', 1), ('sync', 3), ('audio', 0x1048, [1, 7])])

    def test_a_key_wait_right_after_punctuation_is_the_only_wait(self):
        # The source's look-ahead returns at once for a $100D ($00:A197 -> $A1C2, $00:A272 -> $A29E): the
        # punctuation neither waits nor breaks the line, and the $100D waits (the way $06:A320=B, $08:BD02).
        quoted = [control(0x1060), text(1), control(0x1058), control(0x100D), text(2)]
        self.assertEqual(route_text.tokens(dict(events=quoted), PUNCT),
                         [('glyph', PUNCT[0x1060]), ('glyph', 1), ('glyph', PUNCT[0x1058]), ('wait',), ('glyph', 2)])
        plain = [text(1), control(0x1058), control(0x1015), control(0x100D), text(2)]
        self.assertEqual(route_text.tokens(dict(events=plain), PUNCT),
                         [('glyph', 1), ('glyph', PUNCT[0x1058]), ('wait',), ('glyph', 2)])
        # Any other command between them leaves the punctuation its own wait.
        apart = [text(1), control(0x1058), control(0x1044, 0), control(0x100D), text(2)]
        self.assertEqual(route_text.tokens(dict(events=apart), PUNCT),
                         [('glyph', 1), ('glyph', PUNCT[0x1058]), ('para',), ('audio', 0x1044, [0]), ('wait',),
                          ('glyph', 2)])


def run(program, options):
    """The bytes' ops as the runtime takes them, choosing options[n] at the nth choice: glyph indices and ops."""
    at, taken, out, chosen = 0, None, [], iter(options)
    while True:
        op = program[at]
        if op >= gg_text.SHORT_GLYPH:
            out.append(op - gg_text.SHORT_GLYPH)
            at += 1
        elif op & 0x80:
            out.append((op & 0x7F) << 8 | program[at + 1])
            at += 2
        elif op == gg_text.END:
            return out
        elif op == gg_text.NEXT_BANK:
            at += -at % gg_text.BANK or gg_text.BANK
        elif op == gg_text.CHOICE:
            count, second = program[at + 1], program[at + 2]
            selected, left = second & 7, second >> gg_text.SELECTED_BITS
            taken = next(chosen, selected)
            if taken != selected and not left >> taken & 1:
                raise AssertionError('the runtime does not let this alternative go')
            while program[at] != gg_text.CHOOSE:        # no bank boundary in these tests' choices
                at += 1
            at += 1
            out.append(('choice', count, taken))
        elif op == gg_text.BRANCH:
            option, bank, high, low = program[at + 1:at + 5]
            at = bank * gg_text.BANK + (high << 8 | low) - 0x8000 if option == taken else at + 5
        elif op == gg_text.JUMP:
            bank, high, low = program[at + 1:at + 4]
            at = bank * gg_text.BANK + (high << 8 | low) - 0x8000
        elif op == gg_text.DELAY:
            out.append(('delay', program[at + 1]))
            at += 2
        else:
            raise AssertionError(f'op {op}')


class ProgramTests(unittest.TestCase):
    def setUp(self):
        self.font = font()
        self.glyph = lambda code: self.font.index[code]
        label = route_text.CHOICE_LABELS
        first = ('choice', 0, [(label[k], [('glyph', 5 + k)]) for k in range(3)])
        second = ('choice', 1, [(label[k], [('glyph', 5 + k)]) for k in range(2)])
        self.route = [('glyph', 1), first, ('glyph', 2)]
        self.one = route_text.Way([('glyph', 1), first, ('delay', 3), ('glyph', 3), second, ('glyph', 4)], 0, 2, 2)
        self.two = route_text.Way(self.one.tokens[:5] + [('glyph', 8)], 1, 5, 0)

    def test_each_way_runs_its_own_tokens(self):
        data = gg_text.program(self.route, self.font, branches=[(self.one, [], []), (self.two, [], [])])
        g = self.glyph
        self.assertEqual(run(data, [0]), [g(1), ('choice', 3, 0), g(2)])
        self.assertEqual(run(data, [2, 1]), [g(1), ('choice', 3, 2), ('delay', 3), g(3), ('choice', 2, 1), g(4)])
        self.assertEqual(run(data, [2, 0]), [g(1), ('choice', 3, 2), ('delay', 3), g(3), ('choice', 2, 0), g(8)])
        with self.assertRaises(AssertionError):
            run(data, [1])                      # an alternative without a branch

    def test_a_way_that_rejoins_the_route_jumps_back(self):
        route = self.route + [('glyph', 4), ('glyph', 6)]
        back = route_text.Way(route[:2] + [('glyph', 3), ('glyph', 6)], 0, 2, 1, merge=3, rejoin=4)
        long = [('glyph', 9)] * (gg_text.BANK + 100)  # the route's rest past a bank
        data = gg_text.program(route + long, self.font,
                               branches=[(back._replace(tokens=back.tokens + long), [], [])])
        g = self.glyph
        self.assertEqual(run(data, [0])[:5], [g(1), ('choice', 3, 0), g(2), g(4), g(6)])
        self.assertEqual(run(data, [1])[:4], [g(1), ('choice', 3, 1), g(3), g(6)])
        self.assertEqual(len(run(data, [1])), 4 + len(long))

    def test_a_way_jumps_into_a_sibling_that_shares_its_tail(self):
        """`shares` is not only the route (route_text.shared_tails): a way's code ends by jumping into
        any way compiled before it, and the story goes on in the partner's code."""
        route = self.route + [('glyph', 6)]
        one = route_text.Way(route[:2] + [('glyph', 3), ('glyph', 6)], 0, 2, 2)
        two = route_text.Way(route[:2] + [('glyph', 4), ('glyph', 3), ('glyph', 6)], 0, 2, 1)
        data = gg_text.program(route, self.font, branches=[(one, [], []), (two, [], [])],
                               shares=[None, (0, 3, 3), (1, 2, 3)])
        g = self.glyph
        self.assertEqual(run(data, [0]), [g(1), ('choice', 3, 0), g(2), g(6)])
        self.assertEqual(run(data, [2]), [g(1), ('choice', 3, 2), g(3), g(6)])
        self.assertEqual(run(data, [1]), [g(1), ('choice', 3, 1), g(4), g(3), g(6)])
        # Each way carries only its own: one glyph for way 2, and the shared ending once.
        self.assertEqual(data.count(gg_text.SHORT_GLYPH + g(6)), 2)  # the choice and the ending

    def test_choice_names_the_alternatives_that_leave(self):
        data = gg_text.program(self.route, self.font, branches=[(self.one, [], [])])
        self.assertEqual(list(data[1:4]), [gg_text.CHOICE, 3, 0 | 1 << (gg_text.SELECTED_BITS + 2)])

    def test_ways_in_later_banks(self):
        long = [('glyph', 1)] * (gg_text.BANK + 100)
        data = gg_text.program(self.route + long, self.font, branches=[(self.one, [], [])])
        g = self.glyph
        self.assertGreater(len(data), gg_text.BANK)
        self.assertEqual(run(data, [2])[-1], g(4))
        self.assertEqual(run(data, [0])[2:4], [g(2), g(1)])

    def test_commands_of_the_way_before_it_are_passed_over(self):
        tokens = [('audio', 0x1041, [5]), self.route[1], ('audio', 0x1041, [6])]
        way = route_text.Way(tokens[:2] + [('audio', 0x1041, [7])], 0, 2, 2)
        data = gg_text.program(tokens, self.font, music=[('sound', 10), ('sound', 11)],
                               branches=[(way, [], [('sound', 10), ('sound', 12)])])
        self.assertEqual(data[-3:], bytes([gg_text.SOUND, 12, gg_text.END]))
        self.assertEqual(data.count(bytes([gg_text.SOUND, 10])), 1)

    def test_the_red_screens_lines_page_between_sentences(self):
        sentence = [('glyph', 1)] * 30 + [('lf',)]
        red = [('effect', gg_scene.EFFECT_BLOOD)]
        tokens = red + sentence * 6 + [('wait',)]
        shots, report = gg_text.layout(tokens, self.font, [[1], [1]])
        self.assertEqual((report['waits'], report['added_waits']), (1, 0))
        self.assertEqual(gg_text.program(red + [('lf',)], self.font)[-2], gg_text.LINE)
        self.assertEqual(gg_text.program([('lf',)], self.font)[0], gg_text.LF)

    def test_layout_numbers_the_choices_waits(self):
        line = [('glyph', 1), ('para',)]
        tokens = line + [self.route[1]] + line + line + [self.route[1]]
        self.assertEqual(gg_text.layout(tokens, self.font, [[1], [1]])[1]['choice_waits'], [2, 5])


class SceneTests(unittest.TestCase):
    def test_ways_share_the_states(self):
        route, _, _ = gg_scene.scenes([('bg', 1), ('bg', 2)], {}, {})
        states, steps, _ = gg_scene.scenes([('bg', 2), ('bg', 3)], {}, {}, list(route))
        self.assertEqual(states, route + [(3, (), None)])
        self.assertEqual(steps, [[(1, 0)], [(2, 0)]])

    def test_red_noise_shows_the_figures_loaded_in_the_black(self):
        tokens = [('bg', 1), ('bg_out',), ('figure', 4, True), ('effect', gg_scene.EFFECT_RED_NOISE)]
        states, steps, _ = gg_scene.scenes(tokens, {4: [(9, 1)]}, {4: 1})
        self.assertEqual(states[-1], (gg_scene.RED_NOISE, ((4, 9),), None))
        self.assertEqual(steps[-1], [(len(states) - 1, 0)])

    def test_red_noise_keeps_the_trail_phases_even_when_their_colors_match(self):
        numbers = np.tile(np.arange(16, dtype=np.uint8).repeat(16), (224, 1))
        colors = [(7, 1, 4)] + [(1, 0, 0)] * 14
        fitted = gg_scene.fit_noise(numbers, colors)
        cram, levels, slots, palette = fitted
        self.assertEqual(slots.shape, (144, 160))
        self.assertFalse(palette.any())
        self.assertEqual(slots[0, ::10].tolist(), [14, 0, 1, 2, 3, 4, 4, 5, 6, 7, 8, 9, 9, 10, 11, 12])
        self.assertEqual(tuple(levels[0]), colors[0])
        self.assertEqual(len(set(cram[1:13])), 1)
        for s, rgb in gg_scene.TEXT_COLORS.items():
            self.assertEqual(tuple(levels[s]), rgb)
            self.assertEqual(tuple(levels[16 + s]), rgb)
        records, _, _ = gg_scene.pack([fitted, fitted], [gg_scene.RED_NOISE, 1])
        self.assertEqual([colors[gg_scene.NOISE_FLAG] for colors, _, _ in records], [1, 0])

    def test_red_noise_waits_from_input_and_blocks_until_bright(self):
        command = dict(steps=[(300, 0)], maximum=14, load=0)
        code = gg_text.program([('effect', gg_scene.EFFECT_RED_NOISE)], font(), scene=[command])
        self.assertEqual(code[:9], bytes([gg_text.INPUT_DELAY, 0, 121, gg_text.PICTURE, 1, 44, 0, 122, 0x8E]))

    def test_blood_runs_down_to_flat_red(self):
        states, steps, _ = gg_scene.scenes([('bg', 1), ('bg_out',), ('effect', gg_scene.EFFECT_BLOOD),
                                            ('effect', gg_scene.EFFECT_END_GLYPH)], {}, {})
        self.assertEqual(len(steps[1]), len(gg_scene.BLOOD_STAYS))
        covered = [gg_scene.blood(stage).any(axis=2) for stage in range(len(gg_scene.BLOOD_STAYS))]
        self.assertFalse(covered[0].any())
        for before, after in zip(covered, covered[1:]):
            self.assertTrue((after | ~before).all())    # it only grows
        self.assertTrue((gg_scene.blood(len(gg_scene.BLOOD_STAYS) - 1) == gg_scene.BLOOD_RED).all())
        # The end's glyph then stands on the red.
        self.assertEqual([dict(states[state][1]) for state, _ in steps[2]],
                         [{gg_scene.BLOOD_STAGE: len(gg_scene.BLOOD_STAYS) - 1, gg_scene.END_GLYPH: step}
                          for step in range(len(gg_scene.END_GLYPH_STEPS))])

    def test_end_glyph_comes_in_sparkles(self):
        rom = bytearray(gg_scene.END_GLYPH_DATA + 256)
        rom[gg_scene.END_GLYPH_DATA:] = bytes([0xFF, 0] * 8) + bytes(240)       # one tile of it
        last = len(gg_scene.END_GLYPH_STEPS) - 1
        shown = [gg_scene.end_glyph(bytes(rom), step) for step in range(last + 1)]
        self.assertTrue(shown[last][:8, :8].all())
        self.assertEqual(int(shown[last].sum()), 64)
        for before, after in zip(shown, shown[1:]):
            self.assertTrue((after | ~before).all())

    def test_tint_colors_the_next_figure(self):
        tint = (31 << 10 | 31, 0x7FFF)
        self.assertEqual(route_text.tokens(dict(events=[control(0x103C, 31), control(0x103D, 0), control(0x103E, 31),
                                                        control(0x1033, 21), control(0x1033, 22)]), PUNCT),
                         [('tint', *tint), ('figure', 533, True), ('figure', 534, True)])   # the next figure only
        # the stabbing way's bathroom: red first, then blue and green (2026-12-13; taken at the red it kept the
        # blue and green of the tint before and the red stain came out green)
        self.assertEqual(route_text.tokens(dict(events=[control(0x103E, 6), control(0x103C, 10), control(0x103D, 10),
                                                        control(0x1031, 162)]), PUNCT),
                         [('tint', 10 << 10 | 10 << 5 | 6, 0x7FFF), ('figure', 162, True)])
        self.assertEqual(route_text.tokens(dict(events=[control(0x103C, 3), control(0x1031, 1)]), PUNCT),
                         [('tint', 3 << 10, 31 << 10), ('figure', 1, True)])                # one component
        tokens = [('bg', 1), ('bg_out',), ('tint', *tint), ('figure', 4, True), ('bg', 2), ('figure', 5, True),
                  ('figure', 4, False)]
        states, _, _ = gg_scene.scenes(tokens, {4: [(9, 1)], 5: [(3, 1)]}, {4: 1, 5: 1})
        self.assertEqual(states[1][1], ((4, 9), (gg_scene.TINT | 4, tint)))
        self.assertEqual(states[2][1], ((4, 9), (5, 3), (gg_scene.TINT | 4, tint)))
        self.assertEqual(states[3][1], ((5, 3),))

    def test_pools(self):
        def fitted(*colors):
            slots = np.zeros((video.HEIGHT, video.WIDTH), dtype=np.int64)
            for k, color in enumerate(colors):
                slots[:8, 8 * k + 8:8 * k + 16] = color
            return (list(range(32)), np.zeros((32, 3), dtype=np.int64), slots, np.zeros((18, 20), dtype=np.int64))
        pictures = [fitted(1, 2), fitted(3, 4), fitted(2, 5), fitted(6)]
        with mock.patch.object(gg_scene, 'POOL_TILES', 5):
            records, tiles, count = gg_scene.pack(pictures, [7, 8, 7, 9])
        pools = [colors[gg_scene.POOL] for colors, _, _ in records]
        self.assertEqual(pools, [0, 1, 0, 1])           # a background's states share a pool
        self.assertEqual(count, 5 + 5)                  # each pool has the blank and the shadow's tiles
        for k, picture in enumerate(pictures):
            _, _, cells = records[k]
            cell = cells[1] & 0x7FFF
            at = pools[k] * 0x4000 + cell * 32
            self.assertEqual(tiles[at:at + 32], video.ring_tiles(picture[2])[0, 1].tobytes())

    def test_other_ways_keep_the_routes_palettes(self):
        rng = np.random.default_rng(1)
        own = [rng.integers(0, 256, (video.HEIGHT, video.WIDTH, 3)).astype(np.float64)]
        more = [np.full((video.HEIGHT, video.WIDTH, 3), 40.0)]
        words, fitted = gg_picture.fit(own, rounds=1)
        kept, shown = gg_picture.fit(more, rounds=1, words=words)
        self.assertEqual(kept, words)
        colors = {tuple(c) for row in words for c in video.word_rgb(np.array(row))}
        self.assertTrue({tuple(c) for c in gg_picture.render(kept, *shown[0]).reshape(-1, 3)} <= colors)


class SoundTests(unittest.TestCase):
    def test_play_with_a_control_starts_a_song(self):
        report = dict(bgm={'7': 3}, tempo={'7': 120}, controls={})
        self.assertEqual(gg_music.commands([('audio', 0x1048, [1, 7])], report), [('play', 3, 0)])

    def test_control_that_ends_a_loop(self):
        report = dict(sounds=[dict(logical=139, logicals=[139], loop=10, stops=[9])])
        tokens = [('audio', 0x1041, [139]), ('audio', 0x1047, [8, 139]), ('audio', 0x1047, [9, 139])]
        with mock.patch.object(gg_sfx, 'plays', return_value={0: (139,)}):
            self.assertEqual(gg_sfx.commands(tokens, report), [('sound', 0), None, ('sound_stop', 0)])

    def test_silent_sound_is_not_played(self):
        table = '{"sounds": [{"logical_id": 22, "loop": false, "silent": true}, {"logical_id": 23, "loop": false}]}'
        with mock.patch.object(gg_sfx, 'SOUNDS', mock.Mock(read_text=lambda: table)):
            self.assertEqual(gg_sfx.plays([('audio', 0x1041, [22]), ('audio', 0x1041, [23])]), {1: (23,)})

    def test_loop_without_a_window(self):
        self.assertEqual(gg_sfx.loop_window(dict(loop_window=dict(start_frame=3, end_frame=9))), (3, 9))
        self.assertEqual(gg_sfx.loop_window({}), (0, round(gg_sfx.LOOP_SECONDS * gg_sfx.OUTPUT_RATE)))


if __name__ == '__main__':
    unittest.main()
