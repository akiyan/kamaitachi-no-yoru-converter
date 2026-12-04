#!/usr/bin/env python3
"""Every choice and every ending a play can reach, from the scenario IR.

The main scenario is what a first play reaches: no ending has been seen, so every persistent flag is
clear and the ways a loop flag opens are shut - the cipher story behind flag 52 at `$06:BAD2`, flag 51's
extra choices, flag 53's way at `$0D:C05C`. `--persistent 51` (and so on) surveys a later play
instead, the one that holds those flags, so the ways they open are in the report too. The flags a
play sets with `$1020` are not these: the source tests the carried-over copy (`$70:0018...`) and
adds this play's at the ending, so they only matter to the next play.
This walks the IR from the route profile's root like the source does (`extract_route._walk`'s rules for flags, conditions and jumps), taking *every* option of
*every* choice, as deep as the story goes, and reports:

  choices  each choice it reaches, in the order it first reaches them: its node and cursor, the route
           field it writes, what each option leads to (another choice, an ending, the fixed route again,
           an earlier scene), and the endings reachable through it;
  endings  each ending (engine service $24, numbered by the persistent flag the source sets just before
           it) with the shortest line of choices that reaches it;
  gates    the conditional jumps on persistent flags it meets, which a first play only ever sees from
           one side - the other side belongs to a later play.

`branch_survey.py` answers a narrower question (the fixed route's own choices, three levels deep, with
the flags each way touches); this one is the whole first play, for planning which branches and endings a
port still has to carry.

usage: scenario_survey.py SCENARIO_IR ROUTE_PROFILE [--json OUT]
"""
import argparse
from collections import deque
import json
from pathlib import Path

from extract_route import _policies, _walk, cursor_key

ENDING_SERVICE = 36             # $103B $24
SET_PERSISTENT, CLEAR_PERSISTENT = 0x1020, 0x1021
SET_WORKING, CLEAR_WORKING = 0x1022, 0x1023
LIMIT = 20000


def label(node, cursor):
    """How the docs name a choice: its source address and its node."""
    return f'${cursor[0]:02X}:{cursor[1]:04X} {node}'


def step(nodes, fallthrough, node_id, first, working, gates, persistent=frozenset()):
    """Walk from (node_id, first) as the source would until something stops it.

    Returns (what, trail of nodes): ('choice', node, index, event), ('ending', number, node),
    ('nowhere', node) where the IR falls off, or ('loop',) where it returns to where it has been.
    `working` is updated in place; a persistent condition is recorded in `gates` and decided by
    `persistent`, the flags this play carries (none on a first play, so it always takes the same
    side)."""
    trail, seen = [], set()
    for _ in range(LIMIT):
        if node_id is None:
            return ('nowhere', trail[-1] if trail else None), trail
        if (node_id, tuple(sorted(working))) in seen:
            return ('loop', node_id), trail
        seen.add((node_id, tuple(sorted(working))))
        trail.append(node_id)
        node, next_node, last_set = nodes[node_id], None, None
        for index, event in enumerate(node['events']):
            if index < first:
                continue
            cursor = cursor_key(event['source_ready_cursor'])
            op = event['op']
            if op == 'control':
                token = event['token']
                value = event['arguments'][0]['value'] if event['arguments'] else None
                if token == SET_PERSISTENT:
                    last_set = value
                elif token in (SET_WORKING, CLEAR_WORKING):
                    (working.add if token == SET_WORKING else working.discard)(value)
                elif token == 0x103B and value == ENDING_SERVICE:
                    return ('ending', last_set, node_id), trail
            elif op == 'conditional_jump':
                token, flag = event['token'], event['condition_value']
                if token in (0x1010, 0x1011):
                    gates.setdefault((node_id, cursor, flag), token == 0x1010)
                    taken = (flag in persistent) == (token == 0x1010)
                else:
                    taken = (flag in working) == (token == 0x1012)
                if taken:
                    next_node = event['true_target']['target_node_id']
                    break
            elif op == 'choice':
                return ('choice', node_id, index, event), trail
            elif op == 'jump':
                next_node = event['target']['target_node_id']
                break
        first = 0
        node_id = next_node or fallthrough.get(node_id)
    raise ValueError('Step limit exceeded')


def survey(ir, profile, persistent=()):
    """{'choices': [...], 'endings': {...}, 'gates': [...], 'nodes': how many the play reaches}.

    `persistent`: the flags a later play carries on top of the profile's, which open the ways behind
    the loop flags. The fixed route itself is resolved as the profile says, so the report still tells
    where an option rejoins the route the ports carry."""
    nodes = {n['id']: n for n in ir['nodes']}
    fallthrough = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}
    # The fixed route the Mega Drive already carries, to say where an option rejoins it.
    route_path, route_events, _, _, _, _ = _walk(
        nodes, fallthrough, profile['root'], set(profile['initial_persistent_flags']),
        set(profile['initial_working_flags']), {}, _policies(profile['choices']), None, profile['endpoint'])
    order = {}
    for item in route_events:
        if item['event_index'] == 0:
            order.setdefault(item['node'], len(order))
    taken = {(c['node'], cursor_key(c['cursor'])): c['option'] for c in profile['choices']}
    choices, endings, gates, reached = {}, {}, {}, set()
    carries = frozenset(profile['initial_persistent_flags']) | frozenset(persistent)

    def outcome(target, working, from_order):
        """What an option leads to, as the table reads it: the fixed route again, another choice, an
        ending, or nowhere the walk can follow."""
        flags, where = set(working), order.get(target)
        if where is not None:
            return dict(kind='route' if where > from_order else 'route-back', node=target)
        what, _ = step(nodes, fallthrough, target, 0, flags, {}, carries)
        if what[0] == 'choice':
            cursor = cursor_key(what[3]['source_ready_cursor'])
            return dict(kind='choice', node=what[1], at=f'{cursor[0]:02X}:{cursor[1]:04X}')
        if what[0] == 'ending':
            return dict(kind='ending', ending=what[1], node=what[2])
        return dict(kind=what[0], node=what[1] if len(what) > 1 else None)

    # Breadth first, so the line of choices recorded for an ending is the shortest one that reaches it.
    queue = deque([(profile['root'], 0, frozenset(profile['initial_working_flags']), (), frozenset())])
    done = set()
    while queue:
        node_id, first, working, line, walked = queue.popleft()
        if (node_id, first, working) in done:
            continue
        done.add((node_id, first, working))
        flags = set(working)
        what, trail = step(nodes, fallthrough, node_id, first, flags, gates, carries)
        reached.update(trail)
        walked = walked | set(trail)
        if what[0] == 'choice':
            _, at, index, event = what
            cursor = cursor_key(event['source_ready_cursor'])
            key = f'{at}@{cursor[0]:02X}:{cursor[1]:04X}'
            row = choices.setdefault(key, dict(
                node=at, cursor=list(cursor), label=label(at, cursor), field=event['header_values'][0],
                options=len(event['options']), route_option=taken.get((at, cursor)), line=list(line),
                outcome={}, order=len(choices)))
            for option in event['options']:
                target = option['target']['target_node_id']
                number = option['option_index']
                if str(number) not in row['outcome']:
                    row['outcome'][str(number)] = outcome(target, flags, order.get(at, -1))
                queue.append((target, 0, frozenset(flags), line + ((key, number),), walked))
        elif what[0] == 'ending':
            _, number, at = what
            row = endings.setdefault(str(number), dict(number=number, node=at, lines=[], own_nodes=None,
                                                        own_events=None))
            if len(row['lines']) < 3:
                row['lines'].append([list(item) for item in line])
            if row['own_nodes'] is None:
                # What this ending asks a port for: the nodes of its way that the fixed route has not,
                # and the events in them (the measure route.md uses for a branch).
                own = sorted(walked - set(route_path))
                row.update(own_nodes=len(own),
                           own_events=sum(len(nodes[node]['events']) for node in own))
    return dict(nodes=len(reached), route_nodes=len(route_path), persistent=sorted(carries),
                choices=sorted(choices.values(), key=lambda row: row['order']),
                endings=dict(sorted(endings.items(), key=lambda item: (item[1]['number'] is None,
                                                                      item[1]['number'] or 0))),
                gates=[dict(node=node, cursor=list(cursor), flag=flag, jump_when_set=when)
                       for (node, cursor, flag), when in sorted(gates.items())])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('ir', type=Path)
    p.add_argument('profile', type=Path)
    p.add_argument('--persistent', type=int, action='append', metavar='FLAG',
                   help='survey a later play that carries this persistent flag (51, 52, 53, 45, ...)')
    p.add_argument('--json', type=Path)
    a = p.parse_args()
    result = survey(json.loads(a.ir.read_text()), json.loads(a.profile.read_text()), a.persistent or ())
    if a.json:
        a.json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    play = ('a first play' if not result['persistent']
            else 'a play with flag(s) ' + ', '.join(map(str, result['persistent'])))
    print(f'{result["nodes"]} nodes on {play} ({result["route_nodes"]} on the fixed route), '
          f'{len(result["choices"])} choices, {len(result["endings"])} endings, '
          f'{len(result["gates"])} persistent-flag gates')
    def said(way):
        return {'route': 'route', 'route-back': 'back', 'choice': f'choice ${way.get("at")}',
                'ending': f'ENDING {way.get("ending")}'}.get(way['kind'], way['kind'])
    for row in result['choices']:
        ways = '  '.join(f'{"ABCDE"[int(k)]}: {said(v)}' for k, v in sorted(row['outcome'].items()))
        print(f'  {row["label"]}  field {row["field"]:>3}  route '
              f'{"ABCDE"[row["route_option"]] if row["route_option"] is not None else "-"}  {ways}')
    for key, row in result['endings'].items():
        line = row['lines'][0] if row['lines'] else []
        last = f'{line[-1][0].split("@")[1]}:{"ABCDE"[line[-1][1]]}' if line else '-'
        print(f'  ending {key:>4} at {row["node"]}: {len(line)} choices deep, decided at {last}, '
              f'{row["own_nodes"]} nodes / {row["own_events"]:,} events off the fixed route')
    for gate in result['gates']:
        print(f'  gate: flag {gate["flag"]:>3} at ${gate["cursor"][0]:02X}:{gate["cursor"][1]:04X} '
              f'{gate["node"]} (jumps when {"set" if gate["jump_when_set"] else "clear"})')


if __name__ == '__main__':
    main()
