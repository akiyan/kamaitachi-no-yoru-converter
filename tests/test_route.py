import copy
import sys
import unittest
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common'), str(Path(__file__).resolve().parents[1] / 'converter/md')]
from extract_route import resolve


def event(op, index, **kwargs):
    return dict(op=op, source_ready_cursor=dict(bank=1, address=index, bit_buffer=1), **kwargs)


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[], nodes=[
            dict(id='start', events=[event('control', 1, token=0x1022, arguments=[dict(value=4)]),
                event('conditional_jump', 2, token=0x1012, condition_value=4, true_target=dict(target_node_id='choice')),
                event('jump', 3, target=dict(target_node_id='bad'))]),
            dict(id='choice', events=[event('conditional_jump', 4, token=0x1010, condition_value=4,
                                         true_target=dict(target_node_id='bad')),
                event('choice', 5, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='bad')),
                                                              dict(option_index=1, target=dict(target_node_id='end'))])]),
            dict(id='end', events=[event('control', 6, token=0x1025, arguments=[]),
                                   event('jump', 7, target=dict(target_node_id='bad'))]),
            dict(id='bad', events=[]),
            dict(id='launch', events=[event('control', 8, token=0x1027, arguments=[dict(value=122), dict(value=125)])]),
        ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
        self.profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
            names={}, initial_persistent_flags=[], initial_working_flags=[],
            choices=[dict(node='choice', cursor=dict(bank=1, address=5, bit_buffer=1), option=1, target='end')],
            endpoint=dict(node='end', cursor=dict(bank=1, address=6, bit_buffer=1), token=0x1025),
            expected_nodes=['start', 'choice', 'end'])

    def test_flag_spaces_condition_fallthrough_and_endpoint(self):
        result = resolve(self.ir, self.profile)
        self.assertEqual(result['nodes'], ['start', 'choice', 'end'])
        self.assertEqual([e['event']['source_ready_cursor']['address'] for e in result['events']], [1, 2, 4, 5, 6])
        self.assertEqual(result['final_state']['route_fields'], {9: 2})
        self.assertEqual(result['final_state']['persistent'], [])
        self.assertEqual(result['final_state']['working'], [4])
        # The power-on launcher (copyright picture, then the title) travels with the route.
        self.assertEqual(result['boot']['node'], 'launch')
        self.assertEqual([e['token'] for e in result['boot']['events']], [0x1027])

    def test_choice_preview_keeps_glyphs_and_skips_hidden_effects(self):
        from extract_route import choice_preview
        nodes={'a':dict(events=[event('control',1,token=0x1041),
            event('control',2,token=0x1024),event('text',3,text='hidden',glyph_codes=[99]),
            event('control',4,token=0x1025),event('text',5,text='shown',glyph_codes=[7,8]),
            event('control',6,token=0x101B),event('control',7,token=0x1058),
            event('control',8,token=0x1015),event('text',9,text='later',glyph_codes=[9])])}
        preview=choice_preview(nodes,{},'a',set(),set())
        self.assertEqual([e.get('token') for e in preview],[None,0x101B,0x1058])
        self.assertEqual(preview[0]['glyph_codes'],[7,8])

    def test_choice_preview_keeps_what_lays_the_text_out(self):
        # The prepass reads $1002 (no break at the next punctuation) and $100E (a line break) in an
        # option's preview as in the body text, so the scan keeps them; a sound command it drops.
        from extract_route import choice_preview
        nodes={'a':dict(events=[event('control',1,token=0x1002),event('control',2,token=0x1059),
            event('control',3,token=0x1041),event('control',4,token=0x100E),
            event('text',5,text='on',glyph_codes=[7]),event('control',6,token=0x1015)])}
        preview=choice_preview(nodes,{},'a',set(),set())
        self.assertEqual([e.get('token') for e in preview],[0x1002,0x1059,0x100E,None])

    def test_missing_and_stale_policy_rejected(self):
        for mutation in ('remove', 'target', 'endpoint', 'revision', 'path'):
            p = copy.deepcopy(self.profile)
            if mutation == 'remove': p['choices'] = []
            elif mutation == 'target': p['choices'][0]['target'] = 'bad'
            elif mutation == 'endpoint': p['endpoint']['token'] = 0
            elif mutation == 'revision': p['source_sha1'] = 'other'
            else: p['expected_nodes'] = []
            with self.subTest(mutation=mutation), self.assertRaises(ValueError): resolve(self.ir, p)

    def test_loop_rejected(self):
        self.ir['nodes'][2]['events'] = [event('jump', 7, target=dict(target_node_id='choice'))]
        with self.assertRaisesRegex(ValueError, 'loop'):
            resolve(self.ir, self.profile)

    def test_clear_and_inverted_condition(self):
        self.ir['nodes'][0]['events'][0]['token'] = 0x1023
        self.ir['nodes'][0]['events'][1]['token'] = 0x1013
        self.profile['initial_working_flags'] = [4]
        result = resolve(self.ir, self.profile)
        self.assertEqual(result['final_state']['working'], [])

    def test_unexpected_ending_rejected(self):
        self.ir['nodes'][0]['events'][0] = event('control', 1, token=0x103B, arguments=[dict(value=36)])
        with self.assertRaisesRegex(ValueError, 'Unexpected ending'):
            resolve(self.ir, self.profile)

    def branch_fixture(self, side_events):
        self.ir['nodes'].append(dict(id='side', events=side_events))
        self.ir['nodes'][1]['events'][1]['options'][0]['target']['target_node_id'] = 'side'
        self.profile['branches'] = [dict(choice=dict(node='choice', cursor=dict(bank=1, address=5, bit_buffer=1)),
                                         option=0, target='side', merge='end', expected_nodes=['side'])]

    def test_branch_runs_from_its_option_to_the_merge(self):
        self.branch_fixture([event('text', 10, text='s', glyph_codes=[1]),
                             event('jump', 11, target=dict(target_node_id='end'))])
        result = resolve(self.ir, self.profile)
        self.assertEqual(result['nodes'], ['start', 'choice', 'end'])
        branch, = result['branches']
        self.assertEqual(branch['nodes'], ['side'])
        self.assertEqual([e['event']['source_ready_cursor']['address'] for e in branch['events']], [10, 11])
        # The choice and the merge are positions in the route's events.
        self.assertEqual(branch['choice']['index'], 3)
        self.assertEqual(branch['merge'], dict(node='end', index=4))
        from extract_route import route_paths
        paths = [[e['event']['source_ready_cursor']['address'] for e in path] for path in route_paths(result)]
        self.assertEqual(paths, [[1, 2, 4, 5, 6], [1, 2, 4, 5, 10, 11, 6]])

    def ending_node(self):
        """`bad` as an ending: the $1015 that ends an option's preview, the flag that numbers it, the
        service and the $1018 a branch stops at."""
        self.ir['nodes'][3]['events'] = [event('text', 20, text='x', glyph_codes=[1]),
                                         event('control', 21, token=0x1015, arguments=[]),
                                         event('control', 22, token=0x1020, arguments=[dict(value=7)]),
                                         event('control', 23, token=0x103B, arguments=[dict(value=36)]),
                                         event('control', 24, token=0x1018, arguments=[])]
        return dict(node='bad', cursor=dict(bank=1, address=24, bit_buffer=1), token=0x1018)

    def test_a_working_condition_the_way_itself_sets_is_answered_at_runtime(self):
        # The way reads the flag and sets it two events on, so coming back here takes the other side
        # - a state no compiled path can tell apart, which the build has to answer while playing
        # even though this way merges nowhere ($0D:9146 reads working 14, $0D:914C sets it).
        endpoint = self.ending_node()
        self.ir['nodes'][0]['events'] = [
            event('conditional_jump', 1, token=0x1012, condition_value=4, true_target=dict(target_node_id='bad')),
            event('control', 2, token=0x1022, arguments=[dict(value=4)]),
            event('jump', 3, target=dict(target_node_id='choice'))]
        self.profile['branches'] = [dict(
            condition=dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1)),
            working=[4], expected_nodes=['bad'], endpoint=endpoint)]
        result = resolve(self.ir, self.profile, later_plays=True)
        way, = result['branches']
        self.assertEqual(way['condition'], dict(flag=4, persistent=[], working=[4], set=True))
        self.assertIsNone(way['merge'])
        self.assertEqual(([4], [4]), (way['runtime_working'], result['runtime_working']))

    def test_a_working_condition_whose_other_side_is_another_path_is_refused(self):
        # The flag is set before the gate, so the side the way does not take is reached by a path
        # that never passed that write - a way from a choice, whose own compiled state answers the
        # condition. A branch from the condition would ask the build to carry a flag at runtime that
        # nothing tells it to (working 2 is set in one place and read in three, 2026-12-10).
        endpoint = self.ending_node()
        self.profile['branches'] = [dict(
            condition=dict(node='start', cursor=dict(bank=1, address=2, bit_buffer=1)),
            working=[4], expected_nodes=['start', 'bad'], endpoint=endpoint)]
        with self.assertRaisesRegex(ValueError, 'another path, not another state'):
            resolve(self.ir, self.profile, later_plays=True)

    def test_a_branch_that_brings_a_working_flag_into_the_route_keeps_it_at_runtime(self):
        # The same code runs with the flag either way, so the build cannot take the conditions on it
        # while compiling: it says which flag the runtime has to carry (docs/branches.md).
        self.branch_fixture([event('control', 10, token=0x1022, arguments=[dict(value=7)]),
                             event('jump', 11, target=dict(target_node_id='end'))])
        result = resolve(self.ir, self.profile)
        branch, = result['branches']
        self.assertEqual([7], branch['runtime_working'])
        self.assertEqual([7], result['runtime_working'])
        # A way that leaves the route's flags alone needs nothing of the runtime.
        self.ir['nodes'][-1]['events'] = [event('jump', 11, target=dict(target_node_id='end'))]
        plain = resolve(self.ir, self.profile)
        self.assertEqual([], plain['branches'][0]['runtime_working'])
        self.assertEqual([], plain['runtime_working'])
        for mutation in ('option', 'path', 'merge'):
            p = copy.deepcopy(self.profile)
            if mutation == 'option': p['branches'][0]['option'] = 1
            elif mutation == 'path': p['branches'][0]['expected_nodes'] = []
            else: p['branches'][0]['merge'] = 'start'
            with self.subTest(mutation=mutation), self.assertRaises(ValueError): resolve(self.ir, p)

    def test_branch_inside_a_branch(self):
        # The side branch has a choice of its own: option 0 is its way, option 1 a nested branch.
        self.branch_fixture([event('choice', 10, header_values=[8], options=[
            dict(option_index=0, target=dict(target_node_id='way')),
            dict(option_index=1, target=dict(target_node_id='other'))])])
        self.ir['nodes'] += [dict(id='way', events=[event('jump', 12, target=dict(target_node_id='end'))]),
                             dict(id='other', events=[event('text', 13, text='o', glyph_codes=[2]),
                                                      event('jump', 14, target=dict(target_node_id='end'))])]
        spec = self.profile['branches'][0]
        spec.update(expected_nodes=['side', 'way'],
                    choices=[dict(node='side', cursor=dict(bank=1, address=10, bit_buffer=1), option=0, target='way')],
                    branches=[dict(choice=dict(node='side', cursor=dict(bank=1, address=10, bit_buffer=1)), option=1,
                                   target='other', merge='end', expected_nodes=['other'])])
        result = resolve(self.ir, self.profile)
        outer, inner = result['branches']
        self.assertEqual((outer['parent'], inner['parent']), (None, 0))
        self.assertEqual(inner['choice']['index'], 0)
        self.assertEqual(inner['merge'], dict(node='end', index=4))
        from extract_route import route_paths
        paths = [[e['event']['source_ready_cursor']['address'] for e in path] for path in route_paths(result)]
        self.assertEqual(paths[2], [1, 2, 4, 5, 10, 13, 14, 6])

    def test_branch_that_goes_back_and_asks_the_choice_again(self):
        # $09:9838's A and B play one more scene and jump to the choice's own node, so the player is
        # asked the same options again. The merge is then the route's entry into that node, which
        # comes before the choice, and the branch goes on with the route from there.
        self.branch_fixture([event('text', 10, text='s', glyph_codes=[1]),
                             event('jump', 11, target=dict(target_node_id='choice'))])
        self.profile['branches'][0]['merge'] = 'choice'
        result = resolve(self.ir, self.profile)
        branch, = result['branches']
        self.assertEqual(branch['choice']['index'], 3)
        self.assertEqual(branch['merge'], dict(node='choice', index=2))
        from extract_route import route_paths
        paths = [[e['event']['source_ready_cursor']['address'] for e in path] for path in route_paths(result)]
        self.assertEqual(paths[1], [1, 2, 4, 5, 10, 11, 4, 5, 6])

    def test_a_merge_node_the_route_enters_twice_before_the_choice_is_refused(self):
        # Which of the two continuations such a way takes is not decided, so the build stops instead
        # of picking one (AGENTS.md, 2026-11-26).
        self.ir['nodes'][0]['events'][1:] = [event('jump', 2, target=dict(target_node_id='again'))]
        self.ir['nodes'] += [
            dict(id='again', events=[event('conditional_jump', 20, token=0x1012, condition_value=4,
                                           true_target=dict(target_node_id='mid')),
                                     event('jump', 21, target=dict(target_node_id='choice'))]),
            dict(id='mid', events=[event('control', 22, token=0x1023, arguments=[dict(value=4)]),
                                   event('jump', 23, target=dict(target_node_id='again'))])]
        self.profile['expected_nodes'] = ['start', 'again', 'mid', 'again', 'choice', 'end']
        self.branch_fixture([event('jump', 11, target=dict(target_node_id='again'))])
        self.profile['expected_nodes'] = ['start', 'again', 'mid', 'again', 'choice', 'end']
        self.profile['branches'][0]['merge'] = 'again'
        with self.assertRaisesRegex(ValueError, 'not decided'):
            resolve(self.ir, self.profile)

    def test_branch_to_its_own_ending(self):
        # An ending branch may leave the route's flags: nothing of the route runs after it.
        self.branch_fixture([event('control', 10, token=0x1022, arguments=[dict(value=2)]),
                             event('control', 11, token=0x103B, arguments=[dict(value=36)]),
                             event('control', 12, token=0x1018, arguments=[]),
                             event('text', 13, text='x', glyph_codes=[1])])
        spec = self.profile['branches'][0]
        del spec['merge']
        spec['endpoint'] = dict(node='side', cursor=dict(bank=1, address=12, bit_buffer=1), token=0x1018)
        result = resolve(self.ir, self.profile)
        branch, = result['branches']
        self.assertEqual([e['event']['source_ready_cursor']['address'] for e in branch['events']], [10, 11, 12])
        self.assertIsNone(branch['merge'])
        from extract_route import route_paths
        paths = [[e['event']['source_ready_cursor']['address'] for e in path] for path in route_paths(result)]
        self.assertEqual(paths[1], [1, 2, 4, 5, 10, 11, 12])
        for mutation in ('both', 'neither', 'token'):
            p = copy.deepcopy(self.profile)
            if mutation == 'both': p['branches'][0]['merge'] = 'end'
            elif mutation == 'neither': del p['branches'][0]['endpoint']
            else: p['branches'][0]['endpoint']['token'] = 0
            with self.subTest(mutation=mutation), self.assertRaises(ValueError): resolve(self.ir, p)

    def test_later_play_takes_the_other_side_of_a_persistent_condition(self):
        # The first play jumps over a choice (not flag 7); a later play has the flag and the choice.
        cur = lambda n: dict(bank=1, address=n, bit_buffer=1)
        ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[], nodes=[
            dict(id='a', events=[event('text', 1, text='x', glyph_codes=[1]),
                event('conditional_jump', 2, token=0x1011, condition_value=7, true_target=dict(target_node_id='main')),
                event('choice', 3, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='main')),
                                                              dict(option_index=1, target=dict(target_node_id='later'))])]),
            dict(id='main', events=[event('control', 6, token=0x1025, arguments=[])]),
            dict(id='later', events=[event('control', 9, token=0x1018, arguments=[])]),
            dict(id='launch', events=[]),
        ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='a')])
        profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='a',
            names={}, initial_persistent_flags=[], initial_working_flags=[], choices=[],
            endpoint=dict(node='main', cursor=cur(6), token=0x1025), expected_nodes=['a', 'main'],
            branches=[dict(condition=dict(node='a', cursor=cur(2)), persistent=[7],
                           choices=[dict(node='a', cursor=cur(3), option=1, target='later')],
                           endpoint=dict(node='later', cursor=cur(9), token=0x1018), expected_nodes=['a', 'later'],
                           branches=[dict(choice=dict(node='a', cursor=cur(3)), option=0, target='main', merge='main',
                                          expected_nodes=[])])])
        self.assertEqual(resolve(ir, profile)['branches'], [])      # the first play only
        later, back = resolve(ir, profile, later_plays=True)['branches']
        self.assertEqual(later['condition'], dict(flag=7, persistent=[7]))
        self.assertEqual((later['choice']['index'], later['option'], later['parent']), (1, None, None))
        self.assertEqual([e['event']['source_ready_cursor']['address'] for e in later['events']], [3, 9])
        self.assertEqual((back['parent'], back['option'], back['events'], back['merge']), (0, 0, [], dict(node='main', index=2)))
        from extract_route import branch_context, way_step
        self.assertEqual(way_step(later), 'p7')
        self.assertNotEqual(branch_context(dict(branches=[later, back]), later), branch_context(dict(branches=[later, back]), back))
        p = copy.deepcopy(profile); p['branches'][0]['persistent'] = [8]
        with self.assertRaises(ValueError): resolve(ir, p, later_plays=True)

    def test_a_later_plays_way_inside_a_branch_is_left_out_of_a_first_play(self):
        # A 'condition' nested in a branch is a way of a later play like any other: without
        # later_plays it is left out, or a first play's route would carry a way it never opens
        # (2026-12-07: only the outermost were filtered, and the ports that take every branch
        # stopped on one that starts at a condition instead of a choice of its parent).
        cur = lambda n: dict(bank=1, address=n, bit_buffer=1)
        ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[], nodes=[
            dict(id='a', events=[event('text', 1, text='x', glyph_codes=[1]),
                event('choice', 3, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='main')),
                                                               dict(option_index=1, target=dict(target_node_id='side'))])]),
            dict(id='side', events=[event('text', 10, text='y', glyph_codes=[2]),
                event('conditional_jump', 11, token=0x1010, condition_value=7, true_target=dict(target_node_id='extra')),
                event('text', 12, text='z', glyph_codes=[3]), event('jump', 13, target=dict(target_node_id='main'))]),
            dict(id='extra', events=[event('text', 20, text='w', glyph_codes=[4]),
                                     event('jump', 21, target=dict(target_node_id='main'))]),
            dict(id='main', events=[event('control', 6, token=0x1025, arguments=[])]),
            dict(id='launch', events=[]),
        ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='a')])
        profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='a',
            names={}, initial_persistent_flags=[], initial_working_flags=[],
            choices=[dict(node='a', cursor=cur(3), option=0, target='main')],
            endpoint=dict(node='main', cursor=cur(6), token=0x1025), expected_nodes=['a', 'main'],
            branches=[dict(choice=dict(node='a', cursor=cur(3)), option=1, target='side', merge='main',
                           expected_nodes=['side'],
                           branches=[dict(condition=dict(node='side', cursor=cur(11)), persistent=[7],
                                          merge='main', expected_nodes=['extra'])])])
        first = resolve(ir, profile)['branches']
        self.assertEqual([(b['option'], b['nodes']) for b in first], [(1, ['side'])])
        both = resolve(ir, profile, later_plays=True)['branches']
        self.assertEqual([b['nodes'] for b in both], [['side'], ['extra']])
        self.assertEqual((both[1]['parent'], both[1]['condition']), (0, dict(flag=7, persistent=[7])))

    def test_a_later_plays_way_walks_back_into_the_route(self):
        # The way a loop flag opens need not end at an ending: it may rejoin the route (2026-12-05).
        cur = lambda n: dict(bank=1, address=n, bit_buffer=1)
        ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[], nodes=[
            dict(id='a', events=[event('text', 1, text='x', glyph_codes=[1]),
                event('conditional_jump', 2, token=0x1011, condition_value=7, true_target=dict(target_node_id='main')),
                event('choice', 3, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='main')),
                                                              dict(option_index=1, target=dict(target_node_id='side'))])]),
            dict(id='main', events=[event('control', 6, token=0x1025, arguments=[]),
                                    event('jump', 7, target=dict(target_node_id='tail'))]),
            dict(id='side', events=[event('control', 9, token=0x1018, arguments=[]),
                                    event('jump', 10, target=dict(target_node_id='tail'))]),
            dict(id='tail', events=[event('control', 11, token=0x1025, arguments=[])]),
            dict(id='launch', events=[]),
        ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='a')])
        profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='a',
            names={}, initial_persistent_flags=[], initial_working_flags=[], choices=[],
            endpoint=dict(node='tail', cursor=cur(11), token=0x1025), expected_nodes=['a', 'main', 'tail'],
            branches=[dict(condition=dict(node='a', cursor=cur(2)), persistent=[7],
                           choices=[dict(node='a', cursor=cur(3), option=1, target='side')],
                           merge='tail', expected_nodes=['a', 'side'],
                           branches=[dict(choice=dict(node='a', cursor=cur(3)), option=0, target='main', merge='main',
                                          expected_nodes=[])])])
        way, back = resolve(ir, profile, later_plays=True)['branches']
        self.assertEqual(way['condition'], dict(flag=7, persistent=[7]))
        self.assertIsNone(way['endpoint'])
        self.assertEqual(way['merge'], dict(node='tail', index=4))          # the route's own entry into it
        self.assertEqual([e['event']['source_ready_cursor']['address'] for e in way['events']], [3, 9, 10])
        self.assertEqual((back['parent'], back['merge']), (0, dict(node='main', index=2)))
        # A working flag the way brings into the route's code is the runtime's to carry.
        p = copy.deepcopy(profile)
        p['branches'][0]['expected_nodes'] = ['a', 'side']
        ir2 = copy.deepcopy(ir)
        ir2['nodes'][2]['events'].insert(0, event('control', 8, token=0x1022, arguments=[dict(value=3)]))
        with_flag = resolve(ir2, p, later_plays=True)
        self.assertEqual([3], with_flag['runtime_working'])
        self.assertEqual([3], with_flag['branches'][0]['runtime_working'])
        # And it needs one of the two ends, not both and not neither.
        for mutation in ('both', 'neither'):
            q = copy.deepcopy(profile)
            if mutation == 'both': q['branches'][0]['endpoint'] = dict(node='side', cursor=cur(9), token=0x1018)
            else: del q['branches'][0]['merge']
            with self.subTest(mutation=mutation), self.assertRaises(ValueError): resolve(ir2, q, later_plays=True)

