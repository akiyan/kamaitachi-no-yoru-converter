#!/usr/bin/env python3
"""What a way the route profile does not carry yet would ask a port for.

Adding an ending means asking the ports for whatever its way names that the ways already in the
profile do not: commands (the Mega Drive's compiler stops on one it has no code for that
`port_route.LEFT_OUT` does not excuse), background pictures, silhouettes, sounds and picture
effects. This reads the scenario IR and the route profile and reports that per ending, so the list
is known before the branch is added and not from a recording afterwards (AGENTS.md, 2026-11-26:
道を足したら…その道で初めて出る命令・曲・背景の一覧を先に確かめる).

The way it measures is the *cheapest* one, not the shortest: a uniform-cost search over the first
play (`scenario_survey.step`'s rules) where a node the profile already carries costs nothing. An
ending behind a branch the profile has keeps that branch and pays only for its own nodes, which is
what adding it to the build actually costs.

A command is "new" when no way in the profile has it: the build is strict, so everything on those
ways either has code or a reason in LEFT_OUT. A command whose token the ways already have needs
nothing of the build - its new arguments only name another picture or sound, which the report lists
on its own - unless the token's first argument is what chooses its behaviour (BY_ARGUMENT).

`--persistent 51` asks the same of a later play: the ways the loop flags open are walked too (and
the profile's own ways of a later play count as carried, as the Mega Drive build has them).

`--coverage` counts every way of the profile, those of later plays too, as the Mega Drive build
carries them all, and the choice fields whose every item a way takes (all 160 make the gold bookmark).

usage: way_survey.py SCENARIO_IR ROUTE_PROFILE [--ending N] [--persistent FLAG] [--json OUT]
"""
import argparse
from collections import Counter
import heapq
import json
from pathlib import Path
import sys

import extract_route
from extract_route import cursor_key
from scenario_survey import ENDING_SERVICE, step

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'targets/md/engine/scripts'))

BG_TRANSITION = (0x1027, 0x1029)            # (rate, picture)
GFX_TWO = (0x102B, 0x102D, 0x102F)          # (control, silhouette), + 0/256/512
GFX_ONE = (0x1031, 0x1032, 0x1033)          # (silhouette), + 0/256/512
SOUND_ONE = (0x1041, 0x1042, 0x1045)        # (sound)
SOUND_RATE = (0x1043, 0x1044)               # (rate, sound)
EFFECT = 0x103A
# Commands whose first argument chooses what they do, so an argument new to the build is new
# behaviour and not just another picture or sound: the picture effects, the engine services and the
# sound markers $1046 waits for.
BY_ARGUMENT = (0x103A, 0x103B, 0x1046)
END_WAIT = 0x1018               # the event every ending node ends with, where a branch stops
ENDING_FLAG = 0x1020            # the set of the ending's own number, just before its service
OPTION_NAMES = 'ABCDE'

# What a later play carries along with a loop flag. The source's ending service ($103B $24,
# $04:9AD2) sets 52 only once every ending of 1-20 and 43 is set, and endings 1-4 are what set 51,
# so a play that carries 52 carries 51 as well; 53 is set by ending 24, which only the cipher story
# behind 52 reaches, and 54 by clearing every option, so both carry 51 and 52 too (docs/branches.md,
# the loop flags). Asking for 52 alone measures a state no bookmark can hold, and it hid a whole
# flow of the story: with 51 as well the search walks 476 nodes instead of 264 and reports 113
# options left instead of none (2026-12-08). So the flags a survey is asked for are closed over this
# before anything is measured, and the report says which ones that added.
LOOP_FLAG_CARRIES = {52: (51,), 53: (51, 52), 54: (51, 52)}
# The flags a later play is opened by: a way the profile holds behind one of them is that play's.
LOOP_FLAGS = frozenset(LOOP_FLAG_CARRIES) | {flag for one in LOOP_FLAG_CARRIES.values() for flag in one}


def with_carried_flags(flags):
    """The flags a play carries once it carries these (LOOP_FLAG_CARRIES), as a sorted tuple."""
    out = set(flags or ())
    while True:
        more = out | {flag for one in out for flag in LOOP_FLAG_CARRIES.get(one, ())}
        if more == out:
            return tuple(sorted(out))
        out = more


def key_of(event):
    """A command as the report counts it: its token and every argument."""
    return event['token'], tuple(a['value'] for a in event.get('arguments', []))


def commanded(event):
    """Whether the event is a command the build needs code for.

    A choice is one too: its token says how the source draws the options, and the Mega Drive's
    compiler has code per token (`port_route.text_choice`). The build stopped on `$1050`, the
    question with no text of its own, which no way carried yet and this did not report (2026-12-07).
    """
    return event['op'] in ('control', 'choice') and bool(event.get('token'))


def assets(events):
    """The pictures, silhouettes, sounds and picture effects the events name."""
    out = dict(backgrounds=set(), silhouettes=set(), sounds=set(), effects=set())
    for event in events:
        if event['op'] != 'control' or not event.get('token'):
            continue        # only a control names a picture, a silhouette or a sound
        token, args = event['token'], [a['value'] for a in event.get('arguments', [])]
        if token in BG_TRANSITION:
            out['backgrounds'].add(args[1])
        elif token in GFX_TWO:
            out['silhouettes'].add(args[1] + GFX_TWO.index(token) * 256)
        elif token in GFX_ONE:
            out['silhouettes'].add(args[0] + GFX_ONE.index(token) * 256)
        elif token in SOUND_ONE:
            out['sounds'].add(args[0])
        elif token in SOUND_RATE:
            out['sounds'].add(args[1])
        elif token == EFFECT:
            out['effects'].add(args[0])
    return out


def excuse(token, args):
    """What port_route.LEFT_OUT says about a command, or None if it says nothing."""
    import port_route
    known = port_route.LEFT_OUT.get(token)
    if isinstance(known, dict):
        return known.get(args[0]) if args else None
    return known


def verdict(token, args, token_is_new):
    """What the build needs for a command new to it."""
    import port_route
    why = excuse(token, args)
    if why:
        return f'left out: {why}'
    if token_is_new or token in BY_ARGUMENT:
        return 'NEEDS CODE OR A REASON'
    refusal = port_route.argument_refusal(token, args)
    if refusal:
        # The command is one the ways carry, but these arguments are not: the compiler would stop.
        return f'NEEDS CODE OR A REASON: {refusal}'
    return 'the build has code for this command'


def taken_options(profile):
    """The (choice node, option) pairs the profile's ways already take."""
    out = {(choice['node'], choice['option']) for choice in profile['choices']}

    def walk(branches):
        for branch in branches:
            if 'choice' in branch:
                out.add((branch['choice']['node'], branch['option']))
            out.update((choice['node'], choice['option']) for choice in branch.get('choices', ()))
            walk(branch.get('branches', ()))

    walk(profile.get('branches', ()))
    return out


def cheapest(nodes, fallthrough, profile, have_nodes, each_option=None, persistent=frozenset(),
             states=None):
    """Per ending, the way that adds the fewest nodes the profile has not: (its nodes, line, node).

    Uniform-cost search. A way is walked (`scenario_survey.step`) as soon as it is put on the heap,
    so its key already counts every node outside `have_nodes` it has passed, and the first time an
    ending comes off the heap its way is the cheapest one. A way's cost only grows, since the nodes
    it has walked only grow.

    `states`: the state the profile's own ways have at each choice they pass (`extract_route.resolve`).
    At such a choice the search walks on from that state, not from whichever of its own equally cheap
    ways arrived first - a branch added there is resolved from the profile's state, so that is the
    only one that says what the way really does.

    At a choice inside a way of a later play (its state carries a LOOP_FLAG), that holds for the
    persistent flags as well: the way is the play its host models, so it is walked with the host's
    flags and not with the ones the survey was asked about (2026-12-10; before, `$0A:D7FC`'s A came
    out as the way a 52-carrying play walks - five more nodes, four silhouettes and seven commands
    that its 51-only host does not reach - and the spec did not resolve: 'Missing choice policy').
    Elsewhere the play's own flags stand, since they are what opens the gates the search walks
    through to reach those ways at all."""
    def advance(node_id, first, working, walked, line, carries):
        """Walk from here to the next choice or ending, and say what it cost."""
        flags = set(working)
        what, trail = step(nodes, fallthrough, node_id, first, flags, {}, carries)
        walked = walked | set(trail)
        return len(walked - have_nodes), (what, frozenset(flags), walked, line, carries), trail

    cost, item, _ = advance(profile['root'], 0, profile['initial_working_flags'], frozenset(), (), persistent)
    # each_option sees every option as it is put on the heap, cheapest ways first (option_ways).
    queue, settled, best, tie = [(cost, 0, item)], set(), {}, 0
    while queue:
        _, _, (what, flags, walked, line, carries) = heapq.heappop(queue)
        if what[0] == 'ending':
            best.setdefault(what[1], (walked, line, what[2]))
            continue
        if what[0] != 'choice':
            continue
        cursor = cursor_key(what[3]['source_ready_cursor'])
        # Where the way here is one the profile already carries, the state at the choice is the
        # profile's (2026-12-07: the search reached $0E:F24A with no working flag and so walked past
        # the $1012 on flag 2 at $07:C380, reporting a path one node short of the branch's).
        state = states.get((what[1], cursor)) if states is not None and not walked - have_nodes else None
        if state is not None:
            flags = frozenset(state['working'])
            if LOOP_FLAGS & set(state['persistent']):
                carries = frozenset(state['persistent'])
        key = (what[1], what[2], flags, carries)
        if key in settled:
            continue
        settled.add(key)
        for option in what[3]['options']:
            tie += 1
            cost, item, trail = advance(option['target']['target_node_id'], 0, flags, walked,
                                        line + ((what[1], cursor, option['option_index']),), carries)
            if each_option is not None:
                each_option(what[1], cursor, option['option_index'], cost, item, trail)
            heapq.heappush(queue, (cost, tie, item))
    return best


def carried(ir, profile, later_plays=True, out=None):
    """What the profile's ways already carry: their nodes in order, their commands, assets and states.

    later_plays: count the profile's ways behind a loop flag too. The Mega Drive's build has them all
    (`convert.py` resolves the route with later plays for MD, and the first-play-only build went away
    on 2026-12-09), so every measurement here counts them, whichever play is being surveyed: a
    command, a picture or a sound another play's way already carries is in the ROM, and reporting it
    as new sends work after something that is there (`$103B 35`, which the piano wire's way carries,
    was reported as missing code for the way behind flag 52)."""
    states = {}
    route = extract_route.resolve(ir, profile, later_plays, states)
    if out is not None:
        out['route'] = route    # the resolved route itself, for choice_items
    have_nodes = set(route['nodes']) | {n for b in route['branches'] for n in b['nodes']}
    have_events = [item['event'] for item in extract_route.all_events(route)]
    have_keys = {key_of(e) for e in have_events if commanded(e)}
    return (have_nodes, have_keys, {token for token, _ in have_keys}, assets(have_events),
            route['nodes'], states)


def ending_nodes(nodes):
    """Every node that runs an ending's service, and the number it sets: {node: number or None}.

    An ending sets its own number with `$1020 n` just before the service (`$103B $24`), so the last
    set before the service in that node is the ending's number. One node has none of its own
    (`n_0b_c4ec_0005`, whose number is set where another node jumps in), and is counted but
    unnumbered."""
    out = {}
    for name, node in nodes.items():
        number = None
        for event in node['events']:
            if event['op'] != 'control' or not event.get('token'):
                continue
            args = [a['value'] for a in event.get('arguments', ())]
            if event['token'] == ENDING_FLAG:
                number = args[0] if args else None
            elif event['token'] == 0x103B and args and args[0] == ENDING_SERVICE:
                out[name] = number
                break
    return out


CHOICE_FIELDS = 160     # $01:8B6D: the fields the gold bookmark's check reads ($04:9B4B)


def choice_items(ir, route):
    """The items of the choice log the route's ways can take: what the gold bookmark asks for.

    The ending turns the bookmark gold when every choice field 1-160 has every item in the log
    (docs/profile.md). A field's items are those of its largest choice (fields 3 and 7 add an item in
    a later play); a way takes an item where it picks that option (its own decision, or a branch from
    there), and a choice of fewer options marks the items it lacks as well. Returns
    {field: [items from 1 the ways cannot take]} for the fields not complete."""
    size = {}
    for node in ir['nodes']:
        for event in node['events']:
            if event['op'] == 'choice' and event.get('header_values') and event['header_values'][0]:
                field = event['header_values'][0]
                size[field] = max(size.get(field, 0), len(event['options']))
    taken = {}
    def take(event, option):
        field, count = event['header_values'][0], len(event['options'])
        taken.setdefault(field, set()).update({option} | set(range(count, 5)))
    by_cursor = {}
    for item in extract_route.all_events(route):
        event = item['event']
        if event['op'] == 'choice' and event.get('header_values') and event['header_values'][0]:
            cursor = event['source_ready_cursor']
            by_cursor[(cursor['bank'], cursor['address'], cursor['bit_buffer'])] = event
            if event.get('selected_option') is not None:
                take(event, event['selected_option'])
    for branch in route['branches']:
        event = by_cursor.get(tuple(branch['choice']['cursor'])) if branch.get('option') is not None else None
        if event is not None:
            take(event, branch['option'])
    out = {}
    for field in range(1, CHOICE_FIELDS + 1):
        missing = [item + 1 for item in range(size.get(field, 5)) if item not in taken.get(field, ())]
        if missing:
            out[field] = missing
    return out


def coverage(ir, profile, later_plays=True):
    """How much of the scenario the profile's ways carry: nodes, events and endings.

    `--options` says what to add next; this says how far that has got, which is what filling the
    story in asks (2026-12-08). It counts against two totals, not one: every node the decoder found,
    and the nodes a play can reach from the profile's root at all - following every edge and
    ignoring flags, so each way counts. The difference between them is the launcher's own paths, the
    bookmark and continue screens the ports draw themselves (`docs/profile.md`), so measuring
    against the total alone could never reach everything."""
    nodes = {n['id']: n for n in ir['nodes']}
    resolved = {}
    have_nodes, _keys, _tokens, _have, _route, _states = carried(ir, profile, later_plays, resolved)
    fallthrough = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}

    def after(name):
        """Every node this one can hand on to, whatever the flags say: both sides of a condition."""
        out = [fallthrough[name]] if name in fallthrough else []
        for event in nodes[name]['events']:
            for target in ([event['true_target']] if event['op'] == 'conditional_jump' else
                           [event['target']] if event['op'] == 'jump' else
                           [option['target'] for option in event.get('options', ())]):
                if target.get('target_node_id'):
                    out.append(target['target_node_id'])
        return out

    reach, stack = {profile['root']}, [profile['root']]
    while stack:
        for nxt in after(stack.pop()):
            if nxt not in reach:
                reach.add(nxt)
                stack.append(nxt)
    events = {name: len(node['events']) for name, node in nodes.items()}
    endings = ending_nodes(nodes)
    def bank_of(name):
        """The ROM bank a node sits in, as its own cursor says (not as its id spells it)."""
        cursor = nodes[name].get('ready_cursor') or nodes[name]['events'][0]['source_ready_cursor']
        return f"${cursor['bank']:02X}"

    left = {}
    for name in reach - have_nodes:
        counts = left.setdefault(bank_of(name), [0, 0])
        counts[0] += 1
        counts[1] += events[name]
    out = dict(nodes=len(have_nodes), reachable_nodes=len(reach), total_nodes=len(nodes),
               events=sum(events[n] for n in have_nodes),
               reachable_events=sum(events[n] for n in reach),
               total_events=sum(events.values()),
               endings=len(have_nodes & set(endings)), reachable_endings=len(reach & set(endings)),
               total_endings=len(endings),
               endings_left=sorted((endings[n] if endings[n] is not None else -1)
                                   for n in (reach & set(endings)) - have_nodes),
               left_by_bank={bank: dict(nodes=count, events=count_events)
                             for bank, (count, count_events) in sorted(left.items())},
               off_the_root=sorted(set(nodes) - reach))
    # The gold bookmark: the choice fields whose every item the ways can take, and what is left.
    items_left = choice_items(ir, resolved['route'])
    out.update(choice_fields=CHOICE_FIELDS - len(items_left), total_choice_fields=CHOICE_FIELDS,
               choice_items_left={str(field): items for field, items in sorted(items_left.items())})
    return out


def frontier(ir, profile, later_plays=True):
    """Every step out of what the profile carries: the gate that holds it and what lies behind it.

    `--options` and `--conditions` offer the ways each of their searches can measure, and say
    nothing where neither sees one: a condition inside a branch is reached with that branch's state,
    a choice at a node a way only passes through is never put on the heap, and the code after an
    ending is not walked at all. This reads the scenario's own edges instead, so nothing left can go
    unreported: every edge from a node the profile carries to one it does not is a row, with the
    gate (a choice's option, a condition's flag, a jump, or the code a node falls through to) and
    the nodes, events and endings behind it. On 2026-12-10 the 62 nodes left after the working-flag
    ways stood behind five such steps, and no mode offered one of them.

    The steps are read from the events the ways themselves walk, not from the nodes they hold: a
    node is carried in part where a condition takes a way out of the middle of it, and the step is
    then that condition, not an edge further down the node which no state of the build reaches. The
    choice at $0A:D86C was reported as the step until this; what holds it is the condition six
    events above, on persistent flag 52 (2026-12-10).

    What is "behind" a step is walked without passing through the profile's own nodes, so two steps
    into the same material each report it whole, and only nodes a play can reach from the root count
    (`coverage`), which leaves the launcher's own paths out.
    """
    nodes = {n['id']: n for n in ir['nodes']}
    have_nodes, _keys, _tokens, _have, _route, _states = carried(ir, profile, later_plays)
    route = extract_route.resolve(ir, profile, later_plays)
    walked = {(item['node'], item['event_index']) for events in
              [route['events']] + [branch['events'] for branch in route['branches']]
              for item in events}
    fallthrough = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}
    endings = ending_nodes(nodes)
    reach, stack = {profile['root']}, [profile['root']]
    out_edges = {}
    for name, node in nodes.items():
        for event in node['events']:
            for target in ([event['true_target']] if event['op'] == 'conditional_jump' else
                           [event['target']] if event['op'] == 'jump' else
                           [option['target'] for option in event.get('options', ())]):
                if target.get('target_node_id'):
                    out_edges.setdefault(name, []).append(target['target_node_id'])
        if name in fallthrough:
            out_edges.setdefault(name, []).append(fallthrough[name])
    while stack:
        for nxt in out_edges.get(stack.pop(), ()):
            if nxt not in reach:
                reach.add(nxt)
                stack.append(nxt)

    def behind(start):
        """The material this step opens: the nodes it reaches without going back through the
        profile's own, which is what a way added here would have to carry."""
        seen, work = set(), [start]
        while work:
            name = work.pop()
            if name in seen or name in have_nodes or name not in reach:
                continue
            seen.add(name)
            work += out_edges.get(name, ())
        return seen

    def rest_of(name, at):
        """The material past an event of a node the ways leave: the rest of its own events, which no
        state of the build reaches, and everything they lead to."""
        own, events = set(), nodes[name]['events'][at:]
        for event in events:
            for target in ([event['true_target']] if event['op'] == 'conditional_jump' else
                           [event['target']] if event['op'] == 'jump' else
                           [option['target'] for option in event.get('options', ())]):
                if target.get('target_node_id'):
                    own |= behind(target['target_node_id'])
        if events[-1]['op'] not in ('jump', 'choice') and name in fallthrough:
            own |= behind(fallthrough[name])
        return own, len(events) + sum(len(nodes[one]['events']) for one in own)

    def row(name, event, kind, target, own, events, **fields):
        token = event.get('token')
        return dict(node=name, target=target, kind=kind, nodes=len(own), events=events,
                    cursor=list(cursor_key(event['source_ready_cursor'])), token=token,
                    endings=sorted((endings[one] if endings[one] is not None else -1)
                                   for one in own if one in endings),
                    **dict(dict(option=None, flag=None, space=None, side=None), **fields))

    def steps(name, at, event):
        """The steps out of one event of a carried node: where it leads that the ways do not go."""
        if event['op'] == 'choice':
            for option in event.get('options', ()):
                target = option['target'].get('target_node_id')
                if target and target not in have_nodes and target in reach:
                    own = behind(target)
                    yield row(name, event, 'option', target, own,
                              sum(len(nodes[one]['events']) for one in own),
                              option=option['option_index'])
            return
        if event['op'] == 'conditional_jump':
            token, space = event['token'], 'persistent' if event['token'] in (0x1010, 0x1011) else 'working'
            target = event['true_target'].get('target_node_id')
            if target and target not in have_nodes and target in reach:
                own = behind(target)
                yield row(name, event, 'condition', target, own,
                          sum(len(nodes[one]['events']) for one in own),
                          flag=event['condition_value'], space=space, side='jump')
            # The side that goes on through the node: a way that jumps away here leaves the rest of
            # it to the other state of the flag, which is the step, not an edge further down.
            if at + 1 < len(nodes[name]['events']) and (name, at + 1) not in walked:
                own, events = rest_of(name, at + 1)
                yield row(name, event, 'condition', name, own, events,
                          flag=event['condition_value'], space=space, side='on')
            return
        target = (event['target'].get('target_node_id') if event['op'] == 'jump' else None)
        if target and target not in have_nodes and target in reach:
            own = behind(target)
            yield row(name, event, 'jump', target, own,
                      sum(len(nodes[one]['events']) for one in own))

    rows = []
    for name in sorted(have_nodes):
        for at, event in enumerate(nodes[name]['events']):
            if (name, at) not in walked:
                continue
            rows += list(steps(name, at, event))
        # The node runs off its end into the next one: an ending's node falls through to whatever
        # the ROM holds after it, which nothing walks.
        last = len(nodes[name]['events']) - 1
        target = fallthrough.get(name)
        if ((name, last) in walked and target and target not in have_nodes and target in reach
                and nodes[name]['events'][last]['op'] not in ('jump', 'choice')):
            own = behind(target)
            rows.append(row(name, nodes[name]['events'][last], 'fallthrough', target, own,
                            sum(len(nodes[one]['events']) for one in own),
                            after_ending=name in endings))
    return sorted(rows, key=lambda step: (-step['nodes'], -step['events'], step['node']))


def blank_choices(nodes, fallthrough, own):
    """Choices on these nodes that the Mega Drive cannot draw: options with no text of their own.

    It draws a choice from its options' previews - the text each target shows through its `$1015`
    marker (`extract_route.choice_preview`) - and a choice whose options have none is the culprit's
    name entry to its compiler (`port_route.text_choice`), which has code of its own. So a new one
    asks the build for code even where its token is one the ways already carry: `$0E:F768`, whose
    two options go straight to an ending, stopped the build (2026-12-07)."""
    def preview(option):
        try:
            return extract_route.choice_preview(nodes, fallthrough, option['target']['target_node_id'],
                                                frozenset(), frozenset())
        except ValueError:
            return []       # no $1015 at all: no text for this option either

    out = []
    for name in own:
        for event in nodes[name]['events']:
            if event['op'] != 'choice' or not event.get('options'):
                continue
            if all(preview(option) for option in event['options']):
                continue
            out.append([name, list(cursor_key(event['source_ready_cursor']))])
    return out


def adds(nodes, own, have_keys, have_tokens, have, fallthrough=None):
    """What walking these nodes asks of a build that carries the profile's ways."""
    events = [e for name in own for e in nodes[name]['events']]
    new = Counter(key_of(e) for e in events if commanded(e))
    new = Counter({key: count for key, count in new.items() if key not in have_keys})
    mine = assets(events)
    return dict(
        own_nodes=len(own), own_events=len(events), nodes=own,
        blank_choices=[] if fallthrough is None else blank_choices(nodes, fallthrough, own),
        commands=[dict(token=token, arguments=list(args), count=count,
                       token_is_new=token not in have_tokens, left_out=excuse(token, args),
                       verdict=verdict(token, args, token not in have_tokens))
                  for (token, args), count in sorted(new.items())],
        **{name: sorted(mine[name] - have[name]) for name in assets([])})


def ways(ir, profile, persistent=()):
    """Per ending, what the cheapest way to it adds to what the profile carries."""
    nodes = {n['id']: n for n in ir['nodes']}
    fallthrough = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}
    carries = frozenset(profile['initial_persistent_flags']) | frozenset(with_carried_flags(persistent))
    have_nodes, have_keys, have_tokens, have, _route, states = carried(ir, profile)
    rows = []
    for number, (walked, line, node) in sorted(cheapest(nodes, fallthrough, profile, have_nodes,
                                                        persistent=carries, states=states).items(),
                                               key=lambda item: (item[0] is None, item[0])):
        rows.append(dict(ending=number, node=node,
                         choices=len(line), line=[[at, list(cursor), option] for at, cursor, option in line],
                         **adds(nodes, sorted(walked - have_nodes), have_keys, have_tokens, have,
                                fallthrough)))
    return rows


def where_back(trail, route_nodes, back_to):
    """Where a walk gets back to the fixed route: (the node a branch may end at, left the branch).

    The first node of `back_to` the walk reaches is where a branch merges. A node of the fixed route
    the walk reaches before that is not a merge the compiler would take (`extract_route` wants one
    the route walks after the way's outermost choice), and the walk has left what a branch may own,
    so there is no way back along it. Only the route's own nodes stop a walk: a branch nested in
    another walks that one's nodes again on its way back, and the compiler jumps into the code
    already there once both sides hold the same state (port_route, BRANCH_SYNC_EVENTS)."""
    merge = next((n for n in trail if n in back_to), None)
    left = next((n for n in trail if n in route_nodes and n not in back_to), None)
    if merge and left and trail.index(left) < trail.index(merge):
        return None, True
    return merge, merge is None and left is not None


def way_back(nodes, fallthrough, have_nodes, route_nodes, back_to, what, flags, walked, path,
             persistent=frozenset()):
    """The cheapest way on from a choice an option stopped at, back to a node of `back_to`.

    An option that stops at another choice becomes a branch with `choices` of its own: the profile
    has to say which option that inner choice takes, and the one after it, until the way walks back
    to where the branch may end. `back_to` is where that is - for a choice on the fixed route, the
    route's nodes after it, since `extract_route` takes a merge only there - and the search is the
    same uniform cost in the nodes the profile does not carry. It returns the inner choices the
    cheapest such way takes, the node it comes back at and its own nodes in walking order. A way
    that only reaches endings has no way back and returns None, which is a branch with an `endpoint`
    instead."""
    queue, settled, tie = [(len(walked - have_nodes), 0, ('choice', what, flags, walked, (), path))], set(), 0
    while queue:
        _, _, item = heapq.heappop(queue)
        if item[0] == 'merge':
            _, merge, line, own, path = item
            return dict(merge=merge, choices=[[at, list(c), o] for at, c, o in line],
                        nodes=own, path=path)
        _, what, flags, walked, line, path = item
        key = (what[1], what[2], flags)
        if key in settled:
            continue
        settled.add(key)
        cursor = cursor_key(what[3]['source_ready_cursor'])
        for option in what[3]['options']:
            tie += 1
            working = set(flags)
            got, trail = step(nodes, fallthrough, option['target']['target_node_id'], 0, working, {},
                              persistent)
            took = line + ((what[1], cursor, option['option_index']),)
            merge, left = where_back(trail, route_nodes, back_to)
            if merge:
                # The way is back where the branch may end: it owns what it walked before that node.
                own, more = walked | set(trail[:trail.index(merge)]), path + tuple(trail[:trail.index(merge)])
                heapq.heappush(queue, (len(own - have_nodes), tie, ('merge', merge, took, own, more)))
            elif not left and got[0] == 'choice':
                own = walked | set(trail)
                heapq.heappush(queue, (len(own - have_nodes), tie,
                                       ('choice', got, frozenset(working), own, took, path + tuple(trail))))
            # A way that walks into the route somewhere a branch may not end is no way back: a branch
            # cannot walk the route's own nodes, so it is dropped instead of followed further.
    return None


def leaves_route_at(line, route_options):
    """The route choice a way leaves the fixed route at, or None if it never does.

    A branch's merge has to be a route node after the outermost choice of the way that reaches it
    (`extract_route._branch`'s `after`), and that choice is the first decision of the way that takes
    another option than the route does. For an option of a choice on the route that is the choice
    itself; for one inside another branch it is the choice that branch starts at."""
    for node, cursor, option in line:
        if route_options.get((node, cursor), option) != option:
            return node
    return None


def endpoint_of(node):
    """Where a branch that ends at an ending stops: an `endpoint` as the route profile holds one.

    An ending runs its service (`$103B $24`) and then waits once: the first `$1018` after the service
    is where `extract_route._walk` stops, and where the profile's own endpoint and every endpoint of
    its ways sit (17 of 17, 2026-12-07). It is usually the node's last event, but a node is only as
    long as the decoder's block: the ending of bank `$0B`'s way (`n_0b_c4ec_0005`, ending flag 14,
    2026-12-08) carries six more events after that wait, which another jump reaches. So the wait is
    looked for after the service instead of being assumed to be the end of the node."""
    for index, event in enumerate(node['events']):
        if (event['op'] == 'control' and event.get('token') == 0x103B
                and event['arguments'] and event['arguments'][0]['value'] == ENDING_SERVICE):
            break
    else:
        raise ValueError(f"The ending node {node['id']} has no ending service")
    for event in node['events'][index + 1:]:
        if event['op'] == 'control' and event.get('token') == END_WAIT:
            return dict(node=node['id'], cursor=list(cursor_key(event['source_ready_cursor'])),
                        token=END_WAIT)
    raise ValueError(f"The ending node {node['id']} does not wait after its ending service")


def way_to_ending(nodes, fallthrough, have_nodes, route_nodes, what, flags, walked, path,
                  persistent=frozenset()):
    """The cheapest way on from a choice an option stopped at, to an ending of its own.

    A branch inside one that never comes back to the fixed route - the ways of the stabbing route,
    which end at an ending - cannot come back either, so it is a branch with an `endpoint` instead
    of a merge (`way_back` returns None for it). The search is the same uniform cost in the nodes
    the profile does not carry; a way that walks a node of the fixed route is dropped, as a branch
    may not own the route's own nodes. It returns the inner choices the cheapest such way takes,
    its endpoint and its nodes in walking order."""
    queue, settled, tie = [(len(walked - have_nodes), 0, ('choice', what, flags, walked, (), path))], set(), 0
    while queue:
        _, _, item = heapq.heappop(queue)
        if item[0] == 'ending':
            _, node, line, own, path = item
            return dict(endpoint=endpoint_of(nodes[node]), merge=None,
                        choices=[[at, list(c), o] for at, c, o in line], nodes=own, path=path)
        _, what, flags, walked, line, path = item
        key = (what[1], what[2], flags)
        if key in settled:
            continue
        settled.add(key)
        cursor = cursor_key(what[3]['source_ready_cursor'])
        for option in what[3]['options']:
            tie += 1
            working = set(flags)
            got, trail = step(nodes, fallthrough, option['target']['target_node_id'], 0, working, {},
                              persistent)
            if any(node in route_nodes for node in trail):
                continue
            took = line + ((what[1], cursor, option['option_index']),)
            own, more = walked | set(trail), path + tuple(trail)
            if got[0] == 'ending':
                heapq.heappush(queue, (len(own - have_nodes), tie, ('ending', got[2], took, own, more)))
            elif got[0] == 'choice':
                heapq.heappush(queue, (len(own - have_nodes), tie,
                                       ('choice', got, frozenset(working), own, took, more)))
    return None


def condition_states(route):
    """The state at every condition the profile's ways pass: {(node, cursor): {persistent, working}}.

    `resolve` keeps the state at each *choice* (its `states`), which is what a branch added there
    starts from. A condition has none, and one inside a branch is reached with that branch's state,
    so the ways are walked here: the route from its own first state, and each branch from the state
    its parent's walk has where the branch leaves it, with the flags of its own side (a way of a
    later play carries that play's persistent flags) and whatever its events write.
    """
    out, inside = {}, {}
    for index, branch in enumerate(route['branches']):
        inside.setdefault(branch.get('parent'), []).append((branch['choice']['index'], index))

    def walk(events, parent, persistent, working):
        for at, item in enumerate(events):
            for index, branch in ((i, route['branches'][i]) for place, i in inside.get(parent, ())
                                  if place == at):
                condition = branch.get('condition') or {}
                flags = set(condition['persistent']) if condition.get('persistent') else set(persistent)
                holds = set(working)
                if condition.get('working'):
                    (holds.add if condition.get('set') else holds.discard)(condition['flag'])
                walk(branch['events'], index, flags, holds)
            event = item['event']
            if event['op'] == 'conditional_jump':
                out.setdefault((item['node'], cursor_key(event['source_ready_cursor'])),
                               dict(persistent=sorted(persistent), working=sorted(working)))
            elif event['op'] == 'control' and event.get('token') in (0x1020, 0x1021, 0x1022, 0x1023):
                token, value = event['token'], event['arguments'][0]['value']
                where = persistent if token in (0x1020, 0x1021) else working
                (where.add if token in (0x1020, 0x1022) else where.discard)(value)

    walk(route['events'], None, set(), set())
    return out


def condition_ways(ir, profile, persistent=(), kinds=('condition',)):
    """Per condition on a working flag the build keeps at runtime, the way behind it.

    A way that brings a working flag into code it shares with the route turns every condition on
    that flag into a question the runtime asks (`extract_route._runtime_working`): the side the
    shared code does not follow is a way of its own, and the Mega Drive's compiler stops until the
    profile carries it as a branch with that `condition`. A row says the same things an option row
    does - where the way rejoins the route or which ending it stops at, the inner choices it takes
    and the nodes it walks (`expected_nodes`) - plus the flag and the flags the way carries.

    `working` is what the ways that flip the flag agree on, since one piece of code serves them all;
    a way that walks on reading a flag they disagree about would need a copy per state, which the
    compiler does not make for a condition, so the walk here would be another way's.

    The route's own events are walked for the flags the build keeps at runtime, which is where a way
    that merges straight back (no node of its own) is found - `frontier` cannot see one, since
    nothing is left behind it. Everything the frontier does see is then offered as well, wherever it
    stands: a condition inside a branch is walked from the state the profile's own way has there
    (`resolve`'s `states`), and a condition on a persistent flag is walked as the play that carries
    it (2026-12-10: the 58 nodes and both missing endings behind flag 53 at $0D:C05C, and the three
    "once only" working flags at $0D:86DC, $0D:8EA8 and $0D:9146, which are read a second time where
    a play comes back to the same node).
    """
    nodes = {n['id']: n for n in ir['nodes']}
    fallthrough = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}
    carries = frozenset(profile['initial_persistent_flags']) | frozenset(with_carried_flags(persistent))
    route = extract_route.resolve(ir, profile, True)
    runtime = set(route['runtime_working'])
    have_nodes, have_keys, have_tokens, have, walked_route, states = carried(ir, profile)
    route_nodes = set(walked_route)
    after = {node: set(walked_route[index + 1:]) for index, node in enumerate(walked_route)}
    carried_conditions = {(b['choice']['node'], tuple(b['choice']['cursor']))
                          for b in route['branches'] if b.get('condition')}
    # What each way that brings working flags in differs by, to agree on the flags of a shared way.
    brought = [frozenset(b['runtime_working']) for b in route['branches'] if b.get('runtime_working')]
    def measure(key, event, flags, carries, is_set, jumps, start, brings, play_flags, option=None):
        """The row for a step the profile's ways do not take, walked from `flags`.

        `brings` is the working flags the way carries that the code it merges into does not (what
        the build has to keep at runtime), and `play_flags` the persistent flags of the play the way
        belongs to, which a spec row of a later play names. `option` is the option's index where the
        step is a choice's option instead of a side of a condition, which makes the row an option's
        (`add_branches.spec_of` reads the flag to tell them apart).
        """
        what, trail = step(nodes, fallthrough, start[0], start[1], flags, {}, carries)
        own, path = set(trail), tuple(trail)
        back_to = after.get(key[0], route_nodes)
        merge, left = where_back(path, route_nodes, back_to)
        inner, endpoint = [], None
        if merge:
            path = tuple(path[:path.index(merge)])
            own = set(path)
        elif not left and what[0] == 'choice':
            found = (way_back(nodes, fallthrough, have_nodes, route_nodes, back_to, what,
                              frozenset(flags), own, path, carries)
                     or way_to_ending(nodes, fallthrough, have_nodes, route_nodes, what,
                                      frozenset(flags), own, path, carries))
            if found:
                merge, inner, own, path = (found['merge'], found['choices'], set(found['nodes']),
                                           tuple(found['path']))
                endpoint = found.get('endpoint')
        elif what[0] == 'ending':
            endpoint = endpoint_of(nodes[what[2]])
        return dict(choice=key[0], cursor=list(key[1]), option=option,
                    flag=event.get('condition_value'),
                    token=event['token'], working=brings, persistent=play_flags, set=is_set,
                    jumps=jumps, ends=what[0], ending=what[1] if what[0] == 'ending' else None,
                    target=start[0] if (jumps or option is not None) else key[0],
                    merge=merge, endpoint=endpoint, trail=list(trail), inner=inner,
                    path=list(path), choices=len(inner), line=[],
                    **adds(nodes, sorted(own - have_nodes), have_keys, have_tokens, have,
                           fallthrough))

    rows = []
    at_conditions = condition_states(route)
    # Every condition on a flag the build keeps at runtime, wherever the ways pass it: the compiler
    # turns each of them into a gate and refuses one with nothing behind it, so each needs the way
    # of its other side even where that way merges straight back and leaves nothing of its own
    # (2026-12-10: carrying working 2 for $07:C380 made $06:F156's condition on it a gate too, and
    # nothing offered it - it sits inside a branch, and the frontier sees nothing behind it).
    for key, state in sorted(at_conditions.items()):
        at, event = next((n, e) for n, e in enumerate(nodes[key[0]]['events'])
                         if e['op'] == 'conditional_jump'
                         and cursor_key(e['source_ready_cursor']) == key[1])
        if event['token'] not in (0x1012, 0x1013):
            continue
        flag = event['condition_value']
        if flag not in runtime or key in carried_conditions:
            continue
        flips = [diff for diff in brought if flag in diff]
        if not flips:
            continue
        # What the ways that bring the flag here differ by: the way of the other side holds the same
        # flags, so that it is in the state this code is compiled in.
        difference = frozenset.intersection(*flips)
        flags = set(state['working']) ^ set(difference)
        # The side the shared code does not follow: the jump where the flag takes it, the events
        # after the condition where it does not. `step` walks the flags on from here, so what this
        # side holds at the condition is read before it.
        is_set = flag in flags
        jumps = is_set == (event['token'] == 0x1012)
        start = ((event['true_target']['target_node_id'], 0) if jumps else (key[0], at + 1))
        rows.append(measure(key, event, flags, frozenset(state['persistent']) | carries, is_set,
                            jumps, start, sorted(difference), []))
    offered = {(row['choice'], tuple(row['cursor']), row['option']) for row in rows}
    taken = taken_options(profile)
    for step_out in frontier(ir, profile, True):
        if step_out['kind'] not in kinds:
            continue
        key = (step_out['node'], tuple(step_out['cursor']))
        if (key[0], key[1], step_out['option']) in offered:
            continue
        if step_out['kind'] == 'option':
            # A choice's option the cheapest-way search cannot see. That search walks from the root,
            # and at a choice its ways already carry it takes the profile's state (`cheapest`), the
            # persistent flags of the host way among them: once it is inside a way of the second
            # play it holds that play's flags, so a condition further on that asks for a third
            # play's flag (`$0D:C05C`, persistent 53) sends it the other way and everything behind
            # that gate stays unseen. The frontier reads the edges themselves, so the step is there;
            # the way behind it is walked from the state the profile has at the choice, which is the
            # host branch's own and so carries the flag that opened it.
            if (key[0], step_out['option']) in taken:
                continue
            state = states.get(key)
            if state is None:
                continue        # no way of the profile makes the choice: the report says it is left
            at, event = next((n, e) for n, e in enumerate(nodes[key[0]]['events'])
                             if e['op'] == 'choice'
                             and cursor_key(e['source_ready_cursor']) == key[1])
            play = frozenset(state['persistent']) | carries
            rows.append(measure(key, event, set(state['working']), play, None, False,
                                (step_out['target'], 0), [], sorted(play - carries),
                                option=step_out['option']))
            continue
        if key in carried_conditions:
            continue
        state = at_conditions.get(key)
        if state is None:
            # No way of the profile passes it, so there is no state to walk from: the step is still
            # in the frontier report, which is what says it is left.
            continue
        at, event = next((n, e) for n, e in enumerate(nodes[key[0]]['events'])
                         if e['op'] == 'conditional_jump'
                         and cursor_key(e['source_ready_cursor']) == key[1])
        # Which side the profile's ways leave (the frontier's `side`): the jump, which asks for the
        # flag set where the token is even and clear where it is odd, or the rest of the node, which
        # asks for the other state of it.
        jumps = step_out['side'] == 'jump'
        is_set = (event['token'] in (0x1010, 0x1012)) == jumps
        flags = set(state['working'])
        play = frozenset(state['persistent']) | carries
        if step_out['space'] == 'working':
            (flags.add if is_set else flags.discard)(step_out['flag'])
            brings = sorted({step_out['flag']})
        else:
            play = (play | {step_out['flag']}) if is_set else (play - {step_out['flag']})
            brings = []
        start = (event['true_target']['target_node_id'], 0) if jumps else (key[0], at + 1)
        rows.append(measure(key, event, flags, play, is_set, jumps, start, brings,
                            sorted(play - carries if step_out['space'] == 'persistent' else ())))
    return rows


def option_ways(ir, profile, back=False, persistent=()):
    """Per choice option the profile does not take, what the cheapest way that takes it adds.

    Once every ending is in the build, what is left to carry are the options that lead back into the
    story, so the same question is asked of each of them. The way is walked to the option's own next
    stop (another choice, or an ending), which is where a branch of the profile either rejoins the
    fixed route or ends; `ends` says which, and `merge` the first node of the profile's ways the
    option walks into, which is where a merging branch goes back.

    `back` walks on through the choices an option stops at until it comes back to a node the
    compiler would take as a merge (`way_back`), so the row counts the whole branch: `merge` is that
    node or None where no way comes back, `inner` the choices the branch has to take on the way and
    `path` its own nodes in walking order, which is a branch's `expected_nodes`.
    """
    nodes = {n['id']: n for n in ir['nodes']}
    fallthrough = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}
    carries = frozenset(profile['initial_persistent_flags']) | frozenset(with_carried_flags(persistent))
    have_nodes, have_keys, have_tokens, have, route, states = carried(ir, profile)
    route_nodes = set(route)
    route_options = {(c['node'], cursor_key(c['cursor'])): c['option'] for c in profile['choices']}
    taken, best = taken_options(profile), {}

    def keep(node, cursor, option, cost, item, trail):
        key = (node, option)
        if key in taken or (key in best and best[key][0] <= cost):
            return
        best[key] = (cost, cursor, item, trail)

    cheapest(nodes, fallthrough, profile, have_nodes, keep, carries, states)
    # Where a branch at a choice may end: `extract_route` takes a merge only at a node the route
    # walks after the outermost choice of the way, so every option is measured against the route
    # after the choice the way leaves the route at - the choice itself when it is on the route, and
    # the one the branch it sits in starts at when it is not (2026-12-07; before, an option inside a
    # branch was measured against every node the profile carries, and the first one it walked into
    # was reported as its merge, which `extract_route` refuses unless it is the route's).
    after = {node: set(route[index + 1:]) for index, node in enumerate(route)}
    rows = []
    for (node, option), (_, cursor, (what, flags, walked, line, way_carries), trail) in sorted(
            best.items(), key=lambda item: (item[1][0], item[0])):
        merge, inner, path = next((n for n in trail if n in have_nodes), None), [], list(trail)
        endpoint = None
        if back:
            # A way of a later play leaves the fixed route at its gate, which is not a choice and so
            # not in the decision line (`leaves_route_at` finds none), and its own choice is not a
            # route node either: the route's own nodes are then the candidates, since `extract_route`
            # takes a merge only there. Before (2026-12-08) the fallback was everything the profile
            # carries, so an option of the bookmark scene's flag-52 way was reported as merging at
            # another way's node (`$0D:9998` B at `n_0c_ea20_000a`, which the resolver refuses).
            back_to = after.get(leaves_route_at(line, route_options) or node, route_nodes)
            merge, left = where_back(trail, route_nodes, back_to)
            if merge:
                path = list(trail[:trail.index(merge)])
            elif not left and what[0] == 'choice':
                # The way's own persistent flags, which are its host's where the profile has a
                # state at the choice (cheapest), not the whole play's.
                found = way_back(nodes, fallthrough, have_nodes, route_nodes, back_to, what, flags,
                                 walked, tuple(trail), way_carries)
                found = found or way_to_ending(nodes, fallthrough, have_nodes, route_nodes, what,
                                               flags, walked, tuple(trail), way_carries)
                if found:
                    merge, inner, walked, path = (found['merge'], found['choices'],
                                                  set(found['nodes']), list(found['path']))
                    endpoint = found.get('endpoint')
            if merge is None and endpoint is None and what[0] == 'ending':
                endpoint = endpoint_of(nodes[what[2]])
        rows.append(dict(choice=node, cursor=list(cursor), option=option, ends=what[0],
                         ending=what[1] if what[0] == 'ending' else None,
                         target=trail[0] if trail else None,
                         merge=merge, endpoint=endpoint, trail=trail, inner=inner, path=path,
                         choices=len(line), line=[[at, list(c), o] for at, c, o in line],
                         **adds(nodes, sorted(walked - have_nodes), have_keys, have_tokens, have,
                                fallthrough)))
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('ir', type=Path)
    p.add_argument('profile', type=Path)
    p.add_argument('--ending', type=int, action='append', help='only these endings')
    p.add_argument('--options', action='store_true',
                   help='the choice options the profile does not take, instead of the endings')
    p.add_argument('--back', action='store_true',
                   help='with --options: walk on through the choices an option stops at until it '
                        'comes back to the route, and report the inner choices a branch has to take')
    p.add_argument('--conditions', action='store_true',
                   help='the ways behind the conditions on a working flag the build keeps at '
                        'runtime, which a way that brings such a flag in needs')
    p.add_argument('--persistent', type=int, action='append', metavar='FLAG',
                   help='a later play that carries this persistent flag (51, 52, 53, 45, ...); the '
                        'flags it carries with it are added (LOOP_FLAG_CARRIES)')
    p.add_argument('--coverage', action='store_true',
                   help='how much of the scenario the profile carries, instead of what to add')
    p.add_argument('--frontier', action='store_true',
                   help='every step out of what the profile carries, read from the scenario\'s own '
                        'edges: the gate and the material behind it, whichever mode could offer it')
    p.add_argument('--line', action='store_true', help='also print the way: every choice and option')
    p.add_argument('--json', type=Path)
    a = p.parse_args()
    ir, profile = json.loads(a.ir.read_text()), json.loads(a.profile.read_text())
    if a.frontier:
        rows = frontier(ir, profile)
        for row in rows:
            jumps = row['token'] in (0x1010, 0x1012)
            where = (f"option {OPTION_NAMES[row['option']]}" if row['kind'] == 'option' else
                     f"{row['space']} flag {row['flag']} "
                     f"{'set' if jumps == (row['side'] == 'jump') else 'clear'}"
                     if row['kind'] == 'condition' else
                     'the code after an ending' if row.get('after_ending') else row['kind'])
            ends = ', '.join('(unnumbered)' if n < 0 else str(n) for n in row['endings'])
            goes = ('the rest of ' if row['side'] == 'on' else '') + row['target']
            print(f"${row['cursor'][0]:02X}:{row['cursor'][1]:04X} {row['node']}  {where}  -> "
                  f"{goes}: {row['nodes']} node(s), {row['events']} event(s)"
                  + (f', endings {ends}' if ends else ''))
        if not rows:
            print('nothing is left outside the profile')
        if a.json:
            a.json.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + '\n')
        return
    if a.coverage:
        got = coverage(ir, profile)
        print(f"nodes {got['nodes']}/{got['reachable_nodes']} reachable ({got['total_nodes']} in all), "
              f"events {got['events']}/{got['reachable_events']} ({got['total_events']} in all), "
              f"endings {got['endings']}/{got['reachable_endings']} ({got['total_endings']} in all)")
        if got['endings_left']:
            print('endings not carried: '
                  + ', '.join('(unnumbered)' if n < 0 else str(n) for n in got['endings_left']))
        for bank, counts in got['left_by_bank'].items():
            print(f"  {bank}: {counts['nodes']} node(s), {counts['events']} event(s) left")
        print(f"off the root (the launcher's own paths): {len(got['off_the_root'])} node(s)")
        print(f"choice fields with every item (the gold bookmark): {got['choice_fields']}/{got['total_choice_fields']}")
        if got['choice_items_left']:
            print('items no way takes: ' + ', '.join(f"field {field} item {'/'.join(map(str, items))}"
                                                    for field, items in got['choice_items_left'].items()))
        if a.json:
            a.json.write_text(json.dumps(got, indent=2, ensure_ascii=False) + '\n')
        return
    flags = with_carried_flags(a.persistent)
    if set(flags) - set(a.persistent or ()):
        print('a play that carries ' + ', '.join(map(str, a.persistent))
              + ' carries ' + ', '.join(map(str, flags)) + ' (LOOP_FLAG_CARRIES)')
    if a.conditions:
        rows = condition_ways(ir, profile, a.persistent or ())
    elif a.options:
        rows = option_ways(ir, profile, a.back, a.persistent or ())
        # The options the search from the root cannot reach are measured from the frontier's own
        # steps, walked from the state the profile has at the choice (`condition_ways`), so every
        # step the frontier reports can be written as a branch.
        taken = {(row['choice'], tuple(row['cursor']), row['option']) for row in rows}
        rows += [row for row in condition_ways(ir, profile, a.persistent or (), kinds=('option',))
                 if (row['choice'], tuple(row['cursor']), row['option']) not in taken]
    else:
        rows = ways(ir, profile, a.persistent or ())
    if a.ending:
        rows = [row for row in rows if row['ending'] in a.ending]
    for row in rows:
        if a.conditions:
            ends = f"ending {row['ending']}" if row['ends'] == 'ending' else row['ends']
            space = 'persistent' if row.get('persistent') else 'working'
            holds = row['persistent'] if space == 'persistent' else row['working']
            print(f"${row['cursor'][0]:02X}:{row['cursor'][1]:04X} {row['choice']}  {space} flag "
                  f"{row['flag']} {'set' if row['set'] else 'clear'} (carries "
                  f"{', '.join(map(str, holds))})  -> {ends}"
                  + (f", merges at {row['merge']}" if row['merge'] else '')
                  + (f", ends at {row['endpoint']['node']}" if row.get('endpoint') else '')
                  + f"  adds {row['own_nodes']} node(s) and {row['own_events']} event(s)")
            for at, cursor, option in row['inner']:
                print(f"    inner ${cursor[0]:02X}:{cursor[1]:04X} {at}  option {OPTION_NAMES[option]}")
        elif a.options:
            ends = f"ending {row['ending']}" if row['ends'] == 'ending' else row['ends']
            print(f"${row['cursor'][0]:02X}:{row['cursor'][1]:04X} {row['choice']}  "
                  f"option {OPTION_NAMES[row['option']]}  -> {ends}"
                  + (f", merges at {row['merge']}" if row['merge'] else '')
                  + (f", ends at {row['endpoint']['node']}" if row.get('endpoint') else '')
                  + f"  adds {row['own_nodes']} node(s) and {row['own_events']} event(s)")
            for at, cursor, option in row['inner']:
                print(f"    inner ${cursor[0]:02X}:{cursor[1]:04X} {at}  option {OPTION_NAMES[option]}")
        else:
            print(f"ending {row['ending']}  {row['node']}  {row['choices']} choices, "
                  f"adds {row['own_nodes']} node(s) and {row['own_events']} event(s)"
                  + ('  (the profile reaches it already)' if not row['own_nodes'] else ''))
        if a.line:
            for at, cursor, option in row['line']:
                print(f"    ${cursor[0]:02X}:{cursor[1]:04X} {at}  option {option}")
        for name in ('backgrounds', 'silhouettes', 'sounds', 'effects'):
            if row[name]:
                print(f"  new {name}: {', '.join(map(str, row[name]))}")
        for at, cursor in row.get('blank_choices', []):
            print(f"  a choice the build cannot draw (its options have no text): "
                  f"${cursor[0]:02X}:{cursor[1]:04X} {at}")
        for item in row['commands']:
            print(f"  ${item['token']:04X} {item['arguments']} x{item['count']}  ({item['verdict']})")
        print()
    if a.json:
        a.json.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
