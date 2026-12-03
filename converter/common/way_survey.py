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

usage: way_survey.py SCENARIO_IR ROUTE_PROFILE [--ending N] [--json OUT]
"""
import argparse
from collections import Counter
import heapq
import json
from pathlib import Path
import sys

import extract_route
from extract_route import cursor_key
from scenario_survey import step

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
OPTION_NAMES = 'ABCDE'


def key_of(event):
    """A command as the report counts it: its token and every argument."""
    return event['token'], tuple(a['value'] for a in event.get('arguments', []))


def assets(events):
    """The pictures, silhouettes, sounds and picture effects the events name."""
    out = dict(backgrounds=set(), silhouettes=set(), sounds=set(), effects=set())
    for event in events:
        if event['op'] != 'control' or not event.get('token'):
            continue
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
    why = excuse(token, args)
    if why:
        return f'left out: {why}'
    if token_is_new or token in BY_ARGUMENT:
        return 'NEEDS CODE OR A REASON'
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


def cheapest(nodes, fallthrough, profile, have_nodes, each_option=None):
    """Per ending, the way that adds the fewest nodes the profile has not: (its nodes, line, node).

    Uniform-cost search. A way is walked (`scenario_survey.step`) as soon as it is put on the heap,
    so its key already counts every node outside `have_nodes` it has passed, and the first time an
    ending comes off the heap its way is the cheapest one. A way's cost only grows, since the nodes
    it has walked only grow."""
    def advance(node_id, first, working, walked, line):
        """Walk from here to the next choice or ending, and say what it cost."""
        flags = set(working)
        what, trail = step(nodes, fallthrough, node_id, first, flags, {})
        walked = walked | set(trail)
        return len(walked - have_nodes), (what, frozenset(flags), walked, line), trail

    cost, item, _ = advance(profile['root'], 0, profile['initial_working_flags'], frozenset(), ())
    # each_option sees every option as it is put on the heap, cheapest ways first (option_ways).
    queue, settled, best, tie = [(cost, 0, item)], set(), {}, 0
    while queue:
        _, _, (what, flags, walked, line) = heapq.heappop(queue)
        if what[0] == 'ending':
            best.setdefault(what[1], (walked, line, what[2]))
            continue
        if what[0] != 'choice':
            continue
        key = (what[1], what[2], flags)
        if key in settled:
            continue
        settled.add(key)
        cursor = cursor_key(what[3]['source_ready_cursor'])
        for option in what[3]['options']:
            tie += 1
            cost, item, trail = advance(option['target']['target_node_id'], 0, flags, walked,
                                        line + ((what[1], cursor, option['option_index']),))
            if each_option is not None:
                each_option(what[1], cursor, option['option_index'], cost, item, trail)
            heapq.heappush(queue, (cost, tie, item))
    return best


def carried(ir, profile):
    """What the profile's ways already carry: their nodes, their commands and their assets."""
    route = extract_route.resolve(ir, profile)
    have_nodes = set(route['nodes']) | {n for b in route['branches'] for n in b['nodes']}
    have_events = [item['event'] for item in extract_route.all_events(route)]
    have_keys = {key_of(e) for e in have_events if e['op'] == 'control' and e.get('token')}
    return have_nodes, have_keys, {token for token, _ in have_keys}, assets(have_events)


def adds(nodes, own, have_keys, have_tokens, have):
    """What walking these nodes asks of a build that carries the profile's ways."""
    events = [e for name in own for e in nodes[name]['events']]
    new = Counter(key_of(e) for e in events if e['op'] == 'control' and e.get('token'))
    new = Counter({key: count for key, count in new.items() if key not in have_keys})
    mine = assets(events)
    return dict(
        own_nodes=len(own), own_events=len(events), nodes=own,
        commands=[dict(token=token, arguments=list(args), count=count,
                       token_is_new=token not in have_tokens, left_out=excuse(token, args),
                       verdict=verdict(token, args, token not in have_tokens))
                  for (token, args), count in sorted(new.items())],
        **{name: sorted(mine[name] - have[name]) for name in assets([])})


def ways(ir, profile):
    """Per ending, what the cheapest way to it adds to what the profile carries."""
    nodes = {n['id']: n for n in ir['nodes']}
    fallthrough = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}
    have_nodes, have_keys, have_tokens, have = carried(ir, profile)
    rows = []
    for number, (walked, line, node) in sorted(cheapest(nodes, fallthrough, profile, have_nodes).items(),
                                               key=lambda item: (item[0] is None, item[0])):
        rows.append(dict(ending=number, node=node,
                         choices=len(line), line=[[at, list(cursor), option] for at, cursor, option in line],
                         **adds(nodes, sorted(walked - have_nodes), have_keys, have_tokens, have)))
    return rows


def option_ways(ir, profile):
    """Per choice option the profile does not take, what the cheapest way that takes it adds.

    Once every ending is in the build, what is left to carry are the options that lead back into the
    story, so the same question is asked of each of them. The way is walked to the option's own next
    stop (another choice, or an ending), which is where a branch of the profile either rejoins the
    fixed route or ends; `ends` says which, and `merge` the first node of the profile's ways the
    option walks into, which is where a merging branch goes back.
    """
    nodes = {n['id']: n for n in ir['nodes']}
    fallthrough = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}
    have_nodes, have_keys, have_tokens, have = carried(ir, profile)
    taken, best = taken_options(profile), {}

    def keep(node, cursor, option, cost, item, trail):
        key = (node, option)
        if key in taken or (key in best and best[key][0] <= cost):
            return
        best[key] = (cost, cursor, item, trail)

    cheapest(nodes, fallthrough, profile, have_nodes, keep)
    rows = []
    for (node, option), (_, cursor, (what, _flags, walked, line), trail) in sorted(
            best.items(), key=lambda item: (item[1][0], item[0])):
        rows.append(dict(choice=node, cursor=list(cursor), option=option, ends=what[0],
                         ending=what[1] if what[0] == 'ending' else None,
                         target=trail[0] if trail else None,
                         merge=next((n for n in trail if n in have_nodes), None),
                         trail=trail,
                         choices=len(line), line=[[at, list(c), o] for at, c, o in line],
                         **adds(nodes, sorted(walked - have_nodes), have_keys, have_tokens, have)))
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('ir', type=Path)
    p.add_argument('profile', type=Path)
    p.add_argument('--ending', type=int, action='append', help='only these endings')
    p.add_argument('--options', action='store_true',
                   help='the choice options the profile does not take, instead of the endings')
    p.add_argument('--line', action='store_true', help='also print the way: every choice and option')
    p.add_argument('--json', type=Path)
    a = p.parse_args()
    ir, profile = json.loads(a.ir.read_text()), json.loads(a.profile.read_text())
    rows = option_ways(ir, profile) if a.options else ways(ir, profile)
    if a.ending:
        rows = [row for row in rows if row['ending'] in a.ending]
    for row in rows:
        if a.options:
            ends = f"ending {row['ending']}" if row['ends'] == 'ending' else row['ends']
            print(f"${row['cursor'][0]:02X}:{row['cursor'][1]:04X} {row['choice']}  "
                  f"option {OPTION_NAMES[row['option']]}  -> {ends}"
                  + (f", merges at {row['merge']}" if row['merge'] else '')
                  + f"  adds {row['own_nodes']} node(s) and {row['own_events']} event(s)")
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
        for item in row['commands']:
            print(f"  ${item['token']:04X} {item['arguments']} x{item['count']}  ({item['verdict']})")
        print()
    if a.json:
        a.json.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
