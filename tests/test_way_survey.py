import sys
import unittest
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'converter/common')]
import extract_route
from add_branches import add, asked_for
from way_survey import (CHOICE_FIELDS, choice_items, condition_ways, coverage, endpoint_of, frontier, option_ways,
                        verdict, ways, with_carried_flags)


def event(op, index, **kwargs):
    return dict(op=op, source_ready_cursor=dict(bank=1, address=index, bit_buffer=1), **kwargs)


def control(index, token, *args):
    return event('control', index, token=token, arguments=[dict(value=value) for value in args])


def nested_fixture(side_background=None):
    """A route with one branch, and inside it a choice whose other option is not taken.

    The option walks a node of the parent branch on its way back, so the first node the profile
    carries is not where the fixed route goes on - the merge `extract_route` wants."""
    ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[],
              nodes=[
        dict(id='start', events=[
            event('choice', 1, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='away')),
                                                           dict(option_index=1, target=dict(target_node_id='on'))])]),
        dict(id='away', events=[control(2, 0x1027, 122, 46), event('choice', 3, header_values=[10], options=[
            dict(option_index=0, target=dict(target_node_id='back')),
            dict(option_index=1, target=dict(target_node_id='side'))])]),
        dict(id='back', events=[event('jump', 4, target=dict(target_node_id='later'))]),
        dict(id='side', events=[*([control(5, 0x1027, 122, side_background)] if side_background else []),
                                event('jump', 6, target=dict(target_node_id='back'))]),
        dict(id='on', events=[event('jump', 7, target=dict(target_node_id='later'))]),
        dict(id='later', events=[control(8, 0x1025)]),
        dict(id='launch', events=[control(9, 0x1027, 122, 125)]),
    ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
    profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
        names={}, initial_persistent_flags=[], initial_working_flags=[],
        choices=[dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1), option=1, target='on')],
        branches=[dict(choice=dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1)), option=0,
                       target='away', merge='later',
                       choices=[dict(node='away', cursor=dict(bank=1, address=3, bit_buffer=1), option=0,
                                     target='back')],
                       expected_nodes=['away', 'back'])],
        endpoint=dict(node='later', cursor=dict(bank=1, address=8, bit_buffer=1), token=0x1025),
        expected_nodes=['start', 'on', 'later'])
    return ir, profile


def doomed_fixture():
    """A route with one branch that ends at an ending, and a choice inside it with another option.

    Nothing inside such a branch comes back to the route, so the other option is a branch with an
    endpoint of its own - and it stops at a choice first, so the way to that ending is searched."""
    ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[],
              nodes=[
        dict(id='start', events=[
            event('choice', 1, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='away')),
                                                           dict(option_index=1, target=dict(target_node_id='on'))])]),
        dict(id='away', events=[event('choice', 2, header_values=[10], options=[
            dict(option_index=0, target=dict(target_node_id='doom')),
            dict(option_index=1, target=dict(target_node_id='other'))])]),
        dict(id='other', events=[control(6, 0x1027, 122, 46), event('choice', 7, header_values=[11], options=[
            dict(option_index=0, target=dict(target_node_id='doom')),
            dict(option_index=1, target=dict(target_node_id='doom'))])]),
        # An ending: its own text through the $1015 that ends an option's preview (so the choices
        # that lead here are ones the Mega Drive can draw), the flag that numbers the ending, the
        # service, and the $1018 a branch stops at.
        dict(id='doom', events=[event('text', 12, text='x', glyph_codes=[1]), control(13, 0x1015),
                                control(3, 0x1020, 7), control(4, 0x103B, 36), control(9, 0x1018)]),
        # The route shows the same picture, so nothing the other option walks is new to the build.
        dict(id='on', events=[control(11, 0x1027, 122, 46), control(8, 0x1025)]),
        dict(id='launch', events=[control(10, 0x1027, 122, 125)]),
    ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
    profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
        names={}, initial_persistent_flags=[], initial_working_flags=[],
        choices=[dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1), option=1, target='on')],
        branches=[dict(choice=dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1)), option=0,
                       target='away',
                       endpoint=dict(node='doom', cursor=dict(bank=1, address=9, bit_buffer=1), token=0x1018),
                       choices=[dict(node='away', cursor=dict(bank=1, address=2, bit_buffer=1), option=0,
                                     target='doom')],
                       expected_nodes=['away', 'doom'])],
        endpoint=dict(node='on', cursor=dict(bank=1, address=8, bit_buffer=1), token=0x1025),
        expected_nodes=['start', 'on'])
    return ir, profile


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


    def test_an_option_inside_a_branch_merges_where_the_route_goes_on(self):
        """A branch nested in another walks its parent's nodes again, so the first node it reaches
        that the profile carries is no merge: `extract_route` takes one on the fixed route only."""
        ir, profile = nested_fixture()
        row = option_ways(ir, profile, back=True)[0]
        self.assertEqual((row['choice'], row['option'], row['target']), ('away', 1, 'side'))
        # 'back' is a node of the parent branch; the route goes on at 'later'.
        self.assertEqual(row['trail'], ['side', 'back', 'later'])
        self.assertEqual((row['merge'], row['endpoint']), ('later', None))
        self.assertEqual(row['path'], ['side', 'back'])

    def test_an_option_inside_a_branch_that_never_comes_back_gets_an_endpoint(self):
        """The ways of the stabbing route end at an ending, so an option inside one ends at one too."""
        ir, profile = doomed_fixture()
        row = option_ways(ir, profile, back=True)[0]
        self.assertEqual((row['choice'], row['option'], row['merge']), ('away', 1, None))
        self.assertEqual(row['endpoint'], dict(node='doom', cursor=[1, 9, 1], token=0x1018))
        self.assertEqual([[at, option] for at, _cursor, option in row['inner']], [['other', 0]])
        self.assertEqual(row['path'], ['other', 'doom'])

    def test_a_choice_whose_options_have_no_text_is_reported(self):
        """The Mega Drive draws a choice from its options' previews; without them it has no code."""
        ir, profile = doomed_fixture()
        doom = next(node for node in ir['nodes'] if node['id'] == 'doom')
        doom['events'] = doom['events'][2:]         # no $1015, so the options have no text
        row = option_ways(ir, profile, back=True)[0]
        self.assertEqual(row['blank_choices'], [['other', [1, 7, 1]]])
        added, left = add(ir, option_ways(ir, profile, back=True), profile)
        self.assertEqual((added, sorted({why for _row, why in left})),
                         ([], ['needs code for the choice $01:0007, whose options have no text']))

    def test_the_endpoint_is_the_wait_after_the_ending_service(self):
        """Usually the node's last event, but a node is only as long as the decoder's block: the
        ending of bank `$0B`'s way carries six more events after the wait (2026-12-08)."""
        ir, _profile = doomed_fixture()
        node = next(n for n in ir['nodes'] if n['id'] == 'doom')
        self.assertEqual(endpoint_of(node), dict(node='doom', cursor=[1, 9, 1], token=0x1018))
        node['events'] = [*node['events'], control(14, 0x1033, 86), event('jump', 15, target=dict(
            target_node_id='launch'))]
        self.assertEqual(endpoint_of(node), dict(node='doom', cursor=[1, 9, 1], token=0x1018))
        node['events'] = [event for event in node['events'] if event.get('token') != 0x1018]
        with self.assertRaises(ValueError):
            endpoint_of(node)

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


class AddBranchesTests(unittest.TestCase):
    """The surveyed options written into the route profile as branches."""

    def test_a_spec_goes_inside_the_branch_that_walks_its_choice(self):
        ir, profile = nested_fixture()
        added, left = add(ir, option_ways(ir, profile, back=True), profile)
        self.assertEqual(([(row['choice'], row['option']) for row in added], left), ([('away', 1)], []))
        # The choice is not on the fixed route, so the spec is nested in the branch that walks it.
        self.assertEqual(len(profile['branches']), 1)
        spec = profile['branches'][0]['branches'][0]
        self.assertEqual((spec['choice']['node'], spec['option'], spec['target'], spec['merge']),
                         ('away', 1, 'side', 'later'))
        self.assertEqual(spec['expected_nodes'], ['side', 'back'])
        self.assertNotIn('choices', spec)
        route = extract_route.resolve(ir, profile)
        self.assertEqual([branch['parent'] for branch in route['branches']], [None, 0])

    def test_an_option_with_inner_choices_keeps_their_targets(self):
        ir, profile = doomed_fixture()
        added, _left = add(ir, option_ways(ir, profile, back=True), profile)
        self.assertEqual([(row['choice'], row['option']) for row in added], [('away', 1)])
        spec = profile['branches'][0]['branches'][0]
        self.assertEqual(spec['choices'], [dict(node='other', cursor=dict(bank=1, address=7, bit_buffer=1),
                                                option=0, target='doom')])
        self.assertEqual(spec['endpoint'], dict(node='doom', cursor=dict(bank=1, address=9, bit_buffer=1),
                                                token=0x1018))
        extract_route.resolve(ir, profile)

    def test_an_option_the_profile_does_not_reach_yet_is_left(self):
        """It sits at a choice only another option opens, so it waits for a later round."""
        ir, profile = nested_fixture()
        rows = option_ways(ir, profile, back=True)
        profile['branches'] = []
        added, left = add(ir, rows, profile)
        self.assertEqual((added, [why for _row, why in left]),
                         ([], ['no way of the profile reaches the choice yet']))

    def test_an_option_that_brings_a_new_picture_waits_unless_it_is_asked_for(self):
        ir, profile = nested_fixture(side_background=48)
        added, left = add(ir, option_ways(ir, profile, back=True), profile)
        self.assertEqual((added, [why for _row, why in left]), ([], ['brings new backgrounds: [48]']))
        ir, profile = nested_fixture(side_background=48)
        added, _left = add(ir, option_ways(ir, profile, back=True), profile, new_assets=True)
        self.assertEqual(len(added), 1)


if __name__ == '__main__':
    unittest.main()


def gated_fixture():
    """A route with a way a loop flag opens, and inside it a choice only a second flag reaches.

    The bookmark scene of a later play (2026-12-08): flag 51 opens the way, and with flag 52 as well
    the way falls through into a choice of its own, whose other option walks a node the ways already
    carry before reaching the ending."""
    def gate(index, flag, target):
        return event('conditional_jump', index, token=0x1011, condition_value=flag,
                     true_target=dict(target_node_id=target))
    ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'),
              edges=[dict(**{'from': 'start', 'to': 'gate2', 'type': 'fallthrough'})],
              nodes=[
        # The route jumps over the whole scene; with flag 51 it walks on into it.
        dict(id='start', events=[gate(1, 51, 'on')]),
        dict(id='on', events=[control(2, 0x1025)]),
        # With flag 52 the jump here does not happen either, and the choice is what is left.
        dict(id='gate2', events=[gate(3, 52, 'other'), event('choice', 4, header_values=[10], options=[
            dict(option_index=0, target=dict(target_node_id='other')),
            dict(option_index=1, target=dict(target_node_id='side'))])]),
        dict(id='other', events=[event('jump', 5, target=dict(target_node_id='doom'))]),
        dict(id='side', events=[event('jump', 6, target=dict(target_node_id='other'))]),
        dict(id='doom', events=[event('text', 7, text='x', glyph_codes=[1]), control(8, 0x1015),
                                control(9, 0x1020, 7), control(10, 0x103B, 36), control(11, 0x1018)]),
        dict(id='launch', events=[control(12, 0x1027, 122, 125)]),
    ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
    ending = dict(node='doom', cursor=dict(bank=1, address=11, bit_buffer=1), token=0x1018)
    profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
        names={}, initial_persistent_flags=[], initial_working_flags=[], choices=[],
        branches=[dict(condition=dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1)),
                       persistent=[51], endpoint=dict(ending), expected_nodes=['start', 'gate2', 'other', 'doom'],
                       branches=[dict(condition=dict(node='gate2', cursor=dict(bank=1, address=3, bit_buffer=1)),
                                      persistent=[52], endpoint=dict(ending),
                                      choices=[dict(node='gate2', cursor=dict(bank=1, address=4, bit_buffer=1),
                                                    option=0, target='other')],
                                      expected_nodes=['gate2', 'other', 'doom'])])],
        endpoint=dict(node='on', cursor=dict(bank=1, address=2, bit_buffer=1), token=0x1025),
        expected_nodes=['start', 'on'])
    return ir, profile


class GatedWayTests(unittest.TestCase):
    """An option inside a way a loop flag opens (the bookmark scene, 2026-12-08)."""

    def test_the_option_ends_at_its_ending_and_not_at_another_way_s_node(self):
        """`extract_route` takes a merge on the fixed route only, so nothing else may be reported.

        The way walks `other`, which the ways of the profile carry: before 2026-12-08 that was
        reported as the merge, and the resolver refused the spec."""
        ir, profile = gated_fixture()
        rows = option_ways(ir, profile, back=True, persistent=(51, 52))
        self.assertEqual([(row['choice'], row['option']) for row in rows], [('gate2', 1)])
        self.assertEqual(rows[0]['merge'], None)
        self.assertEqual(rows[0]['endpoint'], dict(node='doom', cursor=[1, 11, 1], token=0x1018))
        self.assertEqual(rows[0]['path'], ['side', 'other', 'doom'])

    def test_the_spec_goes_in_the_way_that_makes_the_choice(self):
        """Two ways hold `gate2`; only the one with flag 52 makes its choice."""
        ir, profile = gated_fixture()
        rows = option_ways(ir, profile, back=True, persistent=(51, 52))
        added, left = add(ir, rows, profile)
        self.assertEqual(([(row['choice'], row['option']) for row in added], left), ([('gate2', 1)], []))
        inner = profile['branches'][0]['branches'][0]
        self.assertEqual([spec['option'] for spec in inner['branches']], [1])
        self.assertEqual(inner['branches'][0]['expected_nodes'], ['side', 'other', 'doom'])
def host_flags_fixture():
    """A way flag 51 opens, with a choice whose other option goes two ways: one for 51, one for 52.

    `other` jumps past `plain` when the play carries 52, so what the option adds depends on the
    flags it is walked with - and a branch written there is resolved with its host's, which are the
    51 way's."""
    def gate(index, flag, target):
        return event('conditional_jump', index, token=0x1011, condition_value=flag,
                     true_target=dict(target_node_id=target))
    ending = dict(node='doom', cursor=dict(bank=1, address=12, bit_buffer=1), token=0x1018)
    ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'),
              edges=[dict(**{'from': 'start', 'to': 'scene', 'type': 'fallthrough'}),
                     dict(**{'from': 'other', 'to': 'fifty_two', 'type': 'fallthrough'})],
              nodes=[
        dict(id='start', events=[gate(1, 51, 'on')]),
        dict(id='on', events=[control(2, 0x1025)]),
        dict(id='scene', events=[event('choice', 3, header_values=[10], options=[
            dict(option_index=0, target=dict(target_node_id='picked')),
            dict(option_index=1, target=dict(target_node_id='other'))])]),
        # A play without 52 jumps to `plain`; one that carries it walks on into `fifty_two`.
        dict(id='other', events=[gate(4, 52, 'plain')]),
        dict(id='plain', events=[event('jump', 5, target=dict(target_node_id='doom'))]),
        dict(id='fifty_two', events=[event('jump', 6, target=dict(target_node_id='doom'))]),
        dict(id='picked', events=[event('jump', 7, target=dict(target_node_id='doom'))]),
        dict(id='doom', events=[event('text', 8, text='x', glyph_codes=[1]), control(9, 0x1015),
                                control(10, 0x1020, 7), control(11, 0x103B, 36), control(12, 0x1018)]),
        dict(id='launch', events=[control(13, 0x1027, 122, 125)]),
    ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
    profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
        names={}, initial_persistent_flags=[], initial_working_flags=[], choices=[],
        branches=[dict(condition=dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1)),
                       persistent=[51], endpoint=dict(ending),
                       choices=[dict(node='scene', cursor=dict(bank=1, address=3, bit_buffer=1),
                                     option=0, target='picked')],
                       expected_nodes=['start', 'scene', 'picked', 'doom'])],
        endpoint=dict(node='on', cursor=dict(bank=1, address=2, bit_buffer=1), token=0x1025),
        expected_nodes=['start', 'on'])
    return ir, profile


class HostFlagsTests(unittest.TestCase):
    """A choice inside a later play's way is walked with that way's flags (2026-12-10)."""

    def test_the_option_is_the_way_its_host_walks_not_the_play_asked_about(self):
        ir, profile = host_flags_fixture()
        rows = option_ways(ir, profile, back=True, persistent=(52,))
        self.assertEqual([(row['choice'], row['option']) for row in rows], [('scene', 1)])
        # With the flags of the survey (51 and 52) the way would walk on into `fifty_two`.
        self.assertEqual(rows[0]['path'], ['other', 'plain', 'doom'])

    def test_the_spec_of_that_option_resolves(self):
        """What the play's own flags gave did not: the resolver walks a branch with its host's."""
        ir, profile = host_flags_fixture()
        rows = option_ways(ir, profile, back=True, persistent=(52,))
        added, left = add(ir, rows, profile)
        self.assertEqual(([(row['choice'], row['option']) for row in added], left), ([('scene', 1)], []))
        self.assertEqual(profile['branches'][0]['branches'][0]['expected_nodes'], ['other', 'plain', 'doom'])


class CarriedFlagsTests(unittest.TestCase):
    """A survey of a loop flag carries the flags that one comes with (2026-12-08)."""

    def test_a_play_that_carries_52_carries_51(self):
        self.assertEqual(with_carried_flags([52]), (51, 52))
        self.assertEqual(with_carried_flags([53]), (51, 52, 53))
        self.assertEqual(with_carried_flags([54]), (51, 52, 54))
        self.assertEqual(with_carried_flags([45]), (45,))
        self.assertEqual(with_carried_flags(None), ())

    def test_asking_for_52_alone_opens_the_way_behind_51_as_well(self):
        """What hid the rest of the story: with 52 alone the walk stopped at the gate on 51.

        The option behind both gates is only reported when the survey carries 51 too, and until
        2026-12-08 asking for 52 reported nothing at all."""
        ir, profile = gated_fixture()
        rows = option_ways(ir, profile, back=True, persistent=(52,))
        self.assertEqual([(row['choice'], row['option']) for row in rows], [('gate2', 1)])


def branch_gate_fixture():
    """A route with one branch, and inside it a condition on a persistent flag a later play carries.

    Neither search offers the way behind it: `--options` has no option to walk and `--conditions`
    walked only the route's own events, which do not reach a condition inside a branch. It is a step
    out of what the profile carries, so the frontier reports it (2026-12-10, $0D:C05C's flag 53)."""
    ir = dict(format='kamaitachi-sfc-scenario-ir', version=0, source=dict(rom_sha1='fixture'), edges=[],
              nodes=[
        dict(id='start', events=[
            event('choice', 1, header_values=[9], options=[dict(option_index=0, target=dict(target_node_id='away')),
                                                           dict(option_index=1, target=dict(target_node_id='on'))])]),
        dict(id='away', events=[
            event('conditional_jump', 2, token=0x1010, condition_value=53,
                  arguments=[dict(value=53)], true_target=dict(target_node_id='secret')),
            event('jump', 3, target=dict(target_node_id='later'))]),
        dict(id='secret', events=[event('text', 5, text='x', glyph_codes=[1]),
                                  event('jump', 6, target=dict(target_node_id='deeper'))]),
        dict(id='deeper', events=[event('text', 7, text='y', glyph_codes=[2]),
                                  event('jump', 8, target=dict(target_node_id='later'))]),
        dict(id='on', events=[event('jump', 9, target=dict(target_node_id='later'))]),
        dict(id='later', events=[control(10, 0x1025)]),
        dict(id='launch', events=[control(11, 0x1027, 122, 125)]),
    ], roots=[dict(role='launcher_path_0', node_id='launch'), dict(role='new_game_story', node_id='start')])
    profile = dict(format='kamaitachi-fixed-route', version=1, id='test', source_sha1='fixture', root='start',
        names={}, initial_persistent_flags=[], initial_working_flags=[],
        choices=[dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1), option=1, target='on')],
        branches=[dict(choice=dict(node='start', cursor=dict(bank=1, address=1, bit_buffer=1)), option=0,
                       target='away', merge='later', expected_nodes=['away'])],
        endpoint=dict(node='later', cursor=dict(bank=1, address=10, bit_buffer=1), token=0x1025),
        expected_nodes=['start', 'on', 'later'])
    return ir, profile


class FrontierTests(unittest.TestCase):
    """way_survey.frontier: every step out of what the profile carries, read from the IR's edges."""

    def test_an_option_the_profile_does_not_take_is_a_step(self):
        ir, profile = nested_fixture()
        rows = [row for row in frontier(ir, profile) if row['target'] == 'side']
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['node'], rows[0]['kind'], rows[0]['option']), ('away', 'option', 1))
        self.assertEqual(rows[0]['nodes'], 1)

    def test_a_condition_inside_a_branch_is_a_step_with_what_is_behind_it(self):
        ir, profile = branch_gate_fixture()
        rows = frontier(ir, profile)
        self.assertEqual([(row['node'], row['target']) for row in rows], [('away', 'secret')])
        self.assertEqual((rows[0]['kind'], rows[0]['flag'], rows[0]['space']), ('condition', 53, 'persistent'))
        # Both nodes behind it and all of their events, which is what a way added here would carry.
        self.assertEqual((rows[0]['nodes'], rows[0]['events']), (2, 4))

    def test_the_launcher_s_own_paths_are_not_steps(self):
        # Nothing a play can reach leads to the launcher's node, so it is not material left behind.
        ir, profile = branch_gate_fixture()
        self.assertNotIn('launch', [row['target'] for row in frontier(ir, profile)])

    def test_the_way_behind_such_a_condition_is_offered_and_added(self):
        ir, profile = branch_gate_fixture()
        rows = condition_ways(ir, profile)
        self.assertEqual([(row['choice'], row['flag'], row['persistent'], row['merge']) for row in rows],
                         [('away', 53, [53], 'later')])
        added, left = add(ir, rows, profile, new_assets=True)
        self.assertEqual(([row['choice'] for row in added], left), (['away'], []))
        spec = profile['branches'][0]['branches'][0]
        self.assertEqual((spec['persistent'], spec['merge'], spec['expected_nodes']),
                         ([53], 'later', ['secret', 'deeper']))


class CoverageTests(unittest.TestCase):
    """How much of the scenario the profile's ways carry (2026-12-08)."""

    def test_the_counts_are_against_what_a_play_can_reach(self):
        """Every way of the profile counts, those a loop flag opens too: the build carries them all."""
        ir, profile = gated_fixture()
        got = coverage(ir, profile)
        # The ways carry everything but `side`; `launch` is the launcher's own path, off the root.
        self.assertEqual((got['nodes'], got['reachable_nodes'], got['total_nodes']), (5, 6, 7))
        self.assertEqual(got['off_the_root'], ['launch'])
        self.assertEqual(got['left_by_bank'], {'$01': dict(nodes=1, events=1)})
        self.assertEqual((got['endings'], got['reachable_endings'], got['total_endings']), (1, 1, 1))
        self.assertEqual(got['endings_left'], [])

    def test_a_first_play_carries_neither_the_gated_way_nor_its_ending(self):
        ir, profile = gated_fixture()
        got = coverage(ir, profile, later_plays=False)
        self.assertEqual((got['nodes'], got['endings']), (2, 0))
        self.assertEqual(got['endings_left'], [7])

class ArgumentRefusalTests(unittest.TestCase):
    """Arguments the compiler refuses, of a command the ways already carry (2026-12-08).

    A fade speed was one until 2026-12-10, when the port took the step from the word the source
    reads (fade_steps.py) instead of the table's formula: any speed the source can read is one the
    build has code for, and `$1028 227` (`$0C:F00C` のB) is no longer refused."""

    def test_a_fade_speed_past_the_sources_table_is_carried(self):
        for args in ((99,), (227,)):
            self.assertEqual(verdict(0x1028, args, False), 'the build has code for this command')
        self.assertEqual(verdict(0x1029, (127,), False), 'the build has code for this command')

    def test_a_command_with_no_code_is_still_reported(self):
        self.assertTrue(verdict(0x10FF, (1,), True).startswith('NEEDS CODE'))
        self.assertTrue(verdict(0x103A, (99,), False).startswith('NEEDS CODE'))


class OnlyNamesTests(unittest.TestCase):
    """--only takes the option as a letter, as every report writes it, or as its number."""

    def row(self):
        return dict(choice='n_0c_c2fc_2d74', option=1)

    def test_letter_number_and_bare_node_all_name_the_option(self):
        for name in ('n_0c_c2fc_2d74', 'n_0c_c2fc_2d74:B', 'n_0c_c2fc_2d74:1'):
            self.assertTrue(asked_for(self.row(), [name]), name)

    def test_another_option_of_the_same_node_is_not_named(self):
        self.assertFalse(asked_for(self.row(), ['n_0c_c2fc_2d74:A']))
        self.assertFalse(asked_for(self.row(), ['n_0c_c2fc_2d74:0']))
        self.assertFalse(asked_for(self.row(), ['n_0d_c960_5d0f']))


class ChoiceItems(unittest.TestCase):
    """What the gold bookmark asks of the ways: every item of every choice field (docs/profile.md)."""

    def test_items_a_way_takes_and_those_a_smaller_choice_marks(self):
        def choice(index, field, count, selected=None):
            options = [dict(option_index=i, target=dict(target_node_id='x')) for i in range(count)]
            return dict(node='n', event=event('choice', index, header_values=[field], options=options,
                                              **({} if selected is None else dict(selected_option=selected))))
        # Field 3 has a choice of two and, in a later play, one of three; field 5 one of five.
        ir = dict(nodes=[dict(id='n', events=[choice(1, 3, 2)['event'], choice(2, 3, 3)['event'],
                                              choice(3, 5, 5)['event'], choice(4, 0, 2)['event']])])
        route = dict(events=[choice(1, 3, 2, 0), choice(3, 5, 5, 1)], branches=[
            dict(choice=dict(cursor=[1, 1, 1]), option=1, events=[]),
            dict(choice=dict(cursor=[1, 3, 1]), option=4, events=[choice(2, 3, 3, 2)])])
        left = choice_items(ir, route)
        # The choice of two marks items 3-5; the later play's choice of three takes item 3 itself.
        self.assertNotIn(3, left)
        self.assertEqual([1, 3, 4], left[5])
        self.assertEqual([1, 2, 3, 4, 5], left[1])     # a field with no choice at all is not complete
        self.assertEqual(CHOICE_FIELDS - 1, len(left))  # all but field 3; field 0 (the launcher) is not counted
