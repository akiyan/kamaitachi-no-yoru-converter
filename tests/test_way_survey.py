import sys
import unittest
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common')]
from way_survey import option_ways, ways


def event(op, index, **kwargs):
    return dict(op=op, source_ready_cursor=dict(bank=1, address=index, bit_buffer=1), **kwargs)


def control(index, token, *args):
    return event('control', index, token=token, arguments=[dict(value=value) for value in args])


class WaySurveyTests(unittest.TestCase):
    """What an ending the route profile does not carry would ask the ports for."""

    def setUp(self):
        self.ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[],
                       nodes=[
            dict(id='start', events=[control(1, 0x1027, 122, 12),
                event('choice', 2, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='good')),
                                                               dict(option_index=1, target=dict(target_node_id='bad'))])]),
            dict(id='good', events=[control(3, 0x1025)]),
            # The way to the ending: the flag that numbers it, another picture, an effect with no code,
            # the page break and the ending service.
            dict(id='bad', events=[control(4, 0x1020, 7), control(5, 0x1027, 122, 46), control(6, 0x103A, 58),
                                   control(7, 0x1018), control(8, 0x103B, 36)]),
            dict(id='launch', events=[control(9, 0x1027, 122, 125)]),
        ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
        self.profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
            names={}, initial_persistent_flags=[], initial_working_flags=[],
            choices=[dict(node='start', cursor=dict(bank=1, address=2, bit_buffer=1), option=0, target='good')],
            endpoint=dict(node='good', cursor=dict(bank=1, address=3, bit_buffer=1), token=0x1025),
            expected_nodes=['start', 'good'])

    def test_the_way_reports_its_nodes_assets_and_what_the_build_needs(self):
        rows = ways(self.ir, self.profile)
        self.assertEqual([row['ending'] for row in rows], [7])
        row = rows[0]
        self.assertEqual((row['node'], row['own_nodes'], row['own_events'], row['choices']), ('bad', 1, 5, 1))
        self.assertEqual(row['nodes'], ['bad'])
        # The picture the fixed route shows is not new; the one only this way shows is.
        self.assertEqual(row['backgrounds'], [46])
        self.assertEqual(row['effects'], [58])
        self.assertEqual(row['silhouettes'], [])
        self.assertEqual(row['sounds'], [])
        verdicts = {(item['token'], tuple(item['arguments'])): item['verdict'] for item in row['commands']}
        self.assertEqual(verdicts[(0x103A, (58,))], 'NEEDS CODE OR A REASON')       # the first argument chooses
        self.assertEqual(verdicts[(0x103B, (36,))], 'NEEDS CODE OR A REASON')       # the token is new
        self.assertEqual(verdicts[(0x1020, (7,))], 'NEEDS CODE OR A REASON')
        self.assertEqual(verdicts[(0x1027, (122, 46))], 'the build has code for this command')
        self.assertTrue(verdicts[(0x1018, ())].startswith('left out: '))

    def test_an_ending_the_profile_reaches_adds_nothing(self):
        # Make the fixed route end at the ending itself: nothing of its way is new.
        self.profile['choices'][0].update(option=1, target='bad')
        self.profile['endpoint'] = dict(node='bad', cursor=dict(bank=1, address=7, bit_buffer=1), token=0x1018)
        self.profile['expected_nodes'] = ['start', 'bad']
        row = ways(self.ir, self.profile)[0]
        self.assertEqual((row['ending'], row['own_nodes'], row['own_events']), (7, 0, 0))
        self.assertEqual((row['commands'], row['backgrounds'], row['effects']), ([], [], []))


    def test_the_options_the_profile_does_not_take_are_reported(self):
        """Once the endings are in, what is left to carry is asked of each option in turn."""
        rows = option_ways(self.ir, self.profile)
        self.assertEqual([(row['choice'], row['option'], row['ends'], row['ending']) for row in rows],
                         [('start', 1, 'ending', 7)])
        row = rows[0]
        # The option ends at the ending, so it goes back to no node of the route.
        self.assertEqual((row['target'], row['merge'], row['own_nodes'], row['own_events']), ('bad', None, 1, 5))
        self.assertEqual((row['backgrounds'], row['effects']), ([46], [58]))

    def test_an_option_that_goes_back_to_the_route_says_where(self):
        """The option's own nodes, and the first node of the route it walks into: a branch's merge."""
        ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[],
                  nodes=[
            dict(id='start', events=[
                event('choice', 1, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='away')),
                                                               dict(option_index=1, target=dict(target_node_id='on'))])]),
            dict(id='away', events=[control(2, 0x1027, 122, 46), event('jump', 3, target=dict(target_node_id='on'))]),
            dict(id='on', events=[control(4, 0x1025)]),
            dict(id='launch', events=[control(5, 0x1027, 122, 125)]),
        ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
        profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
            names={}, initial_persistent_flags=[], initial_working_flags=[],
            choices=[dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1), option=1, target='on')],
            endpoint=dict(node='on', cursor=dict(bank=1, address=4, bit_buffer=1), token=0x1025),
            expected_nodes=['start', 'on'])
        row = option_ways(ir, profile)[0]
        self.assertEqual((row['choice'], row['option'], row['target'], row['merge']), ('start', 0, 'away', 'on'))
        self.assertEqual((row['own_nodes'], row['nodes'], row['backgrounds']), (1, ['away'], [46]))

    def test_an_option_that_stops_at_a_choice_is_walked_back(self):
        """A branch with choices of its own: --back says which inner option brings it back."""
        ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[],
                  nodes=[
            dict(id='start', events=[
                event('choice', 1, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='away')),
                                                               dict(option_index=1, target=dict(target_node_id='on'))])]),
            # The option the profile does not take reaches a choice of its own.
            dict(id='away', events=[control(2, 0x1027, 122, 46), event('choice', 3, header_values=[10], options=[
                dict(option_index=0, target=dict(target_node_id='long')),
                dict(option_index=1, target=dict(target_node_id='short'))])]),
            dict(id='long', events=[control(4, 0x1027, 122, 47), event('jump', 5, target=dict(target_node_id='short'))]),
            dict(id='short', events=[event('jump', 6, target=dict(target_node_id='on'))]),
            dict(id='on', events=[control(7, 0x1025)]),
            dict(id='launch', events=[control(8, 0x1027, 122, 125)]),
        ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
        profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
            names={}, initial_persistent_flags=[], initial_working_flags=[],
            choices=[dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1), option=1, target='on')],
            endpoint=dict(node='on', cursor=dict(bank=1, address=7, bit_buffer=1), token=0x1025),
            expected_nodes=['start', 'on'])
        row = option_ways(ir, profile)[0]
        # Without --back the way stops at the inner choice and has no merge to go back at.
        self.assertEqual((row['ends'], row['merge'], row['inner'], row['nodes']), ('choice', None, [], ['away']))
        row = option_ways(ir, profile, back=True)[0]
        self.assertEqual(row['merge'], 'on')
        # The cheaper inner option is the one that adds no node of its own.
        self.assertEqual([[at, option] for at, _cursor, option in row['inner']], [['away', 1]])
        self.assertEqual((row['nodes'], row['backgrounds']), (['away', 'short'], [46]))
        # The path is the branch's own nodes in walking order: a branch's expected_nodes.
        self.assertEqual(row['path'], ['away', 'short'])


    def test_a_way_that_goes_back_before_the_choice_is_no_way_back(self):
        """extract_route takes a merge only after the choice, so walking into the route before it
        is not a way back and the branch is left for a compiler that can go backwards."""
        ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[],
                  nodes=[
            dict(id='early', events=[event('jump', 1, target=dict(target_node_id='pick'))]),
            dict(id='pick', events=[
                event('choice', 2, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='away')),
                                                               dict(option_index=1, target=dict(target_node_id='late'))])]),
            # The option the profile does not take walks back to where the route was before the choice.
            dict(id='away', events=[control(3, 0x1027, 122, 46), event('jump', 4, target=dict(target_node_id='early'))]),
            dict(id='late', events=[control(5, 0x1025)]),
            dict(id='launch', events=[control(6, 0x1027, 122, 125)]),
        ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='early')])
        profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='early',
            names={}, initial_persistent_flags=[], initial_working_flags=[],
            choices=[dict(node='pick', cursor=dict(bank=1, address=2, bit_buffer=1), option=1, target='late')],
            endpoint=dict(node='late', cursor=dict(bank=1, address=5, bit_buffer=1), token=0x1025),
            expected_nodes=['early', 'pick', 'late'])
        # The way does walk into the route, so without --back the report names where.
        self.assertEqual(option_ways(ir, profile)[0]['merge'], 'early')
        row = option_ways(ir, profile, back=True)[0]
        self.assertEqual((row['merge'], row['inner']), (None, []))


    def test_the_cheapest_way_wins_over_the_one_found_first(self):
        """Two ways meet at one choice: the measure is the way that adds nothing, not the first seen."""
        ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[],
                  nodes=[
            dict(id='start', events=[
                event('choice', 1, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='extra')),
                                                               dict(option_index=1, target=dict(target_node_id='direct'))])]),
            # The option the profile does not take reaches the same choice through a node of its own.
            dict(id='extra', events=[event('jump', 2, target=dict(target_node_id='mid'))]),
            dict(id='direct', events=[event('jump', 3, target=dict(target_node_id='mid'))]),
            dict(id='mid', events=[
                event('choice', 4, header_values=[10], options=[dict(option_index=0, target=dict(target_node_id='bad')),
                                                                dict(option_index=1, target=dict(target_node_id='bad'))])]),
            dict(id='bad', events=[control(5, 0x1020, 7), control(6, 0x1018), control(7, 0x103B, 36)]),
            dict(id='launch', events=[control(8, 0x1027, 122, 125)]),
        ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
        profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
            names={}, initial_persistent_flags=[], initial_working_flags=[],
            choices=[dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1), option=1, target='direct'),
                     dict(node='mid', cursor=dict(bank=1, address=4, bit_buffer=1), option=0, target='bad')],
            endpoint=dict(node='bad', cursor=dict(bank=1, address=6, bit_buffer=1), token=0x1018),
            expected_nodes=['start', 'direct', 'mid', 'bad'])
        row = ways(ir, profile)[0]
        self.assertEqual((row['ending'], row['own_nodes'], row['own_events']), (7, 0, 0))


if __name__ == '__main__':
    unittest.main()
