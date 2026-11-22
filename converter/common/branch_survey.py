#!/usr/bin/env python3
"""Where the other options of the route's choices go, and the progress flags they touch.

For each choice on the resolved route and each option the route does not take, follow the
scenario IR from the option's target with the route's flags at the choice (as extract_route
does). A choice inside is followed for each of its options, three levels deep. Each way ends:

  merge   it enters a node of the route after the choice (it rejoins the route)
  back    it enters a node of the route at or before the choice
  ending  engine service $24 (an ending)
  nested  a fourth choice inside (not followed)

and records the working flags it sets or clears ($1022/$1023) and the flags it tests
($1010/$1011 persistent, $1012/$1013 working). docs/branches.md keeps the result.

usage: branch_survey.py SCENARIO_IR ROUTE_PROFILE [--json OUT]
"""
import argparse
import json
from pathlib import Path

from extract_route import _policies, _walk

DEPTH = 3


def survey(ir, profile):
    nodes = {n['id']: n for n in ir['nodes']}
    fallthrough = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}
    persistent, working = set(profile['initial_persistent_flags']), set(profile['initial_working_flags'])
    _, events, decisions, at_choice, _, _ = _walk(nodes, fallthrough, profile['root'], persistent, working, {},
                                                  _policies(profile['choices']), None, profile['endpoint'])
    entry = {}
    for index, item in enumerate(events):
        if item['event_index'] == 0:
            entry.setdefault(item['node'], index)

    def follow(node_id, persistent, working, after, depth):
        trail, ops, tests, seen = [], [], [], set()
        while True:
            if node_id in entry:
                kind = 'merge' if entry[node_id] > after else 'back'
                yield dict(kind=kind, node=node_id, nodes=trail, flag_ops=ops, tests=tests, working=sorted(working))
                return
            state = (node_id, frozenset(working), frozenset(persistent))
            if state in seen:
                yield dict(kind='loop', node=node_id, nodes=trail, flag_ops=ops, tests=tests)
                return
            seen.add(state)
            trail.append(node_id)
            following = None
            for event in nodes[node_id]['events']:
                op = event['op']
                if op == 'control' and event['token'] in (0x1022, 0x1023):
                    flag = event['arguments'][0]['value']
                    (working.add if event['token'] == 0x1022 else working.discard)(flag)
                    ops.append(dict(op='set' if event['token'] == 0x1022 else 'clear', flag=flag, node=node_id))
                elif op == 'control' and event['token'] == 0x103B and event['arguments'][0]['value'] == 36:
                    yield dict(kind='ending', node=node_id, nodes=trail, flag_ops=ops, tests=tests, working=sorted(working))
                    return
                elif op == 'conditional_jump':
                    token, flag = event['token'], event['condition_value']
                    space = persistent if token in (0x1010, 0x1011) else working
                    taken = (flag in space) == (token in (0x1010, 0x1012))
                    tests.append(dict(space='persistent' if space is persistent else 'working', flag=flag, taken=taken, node=node_id))
                    if taken:
                        following = event['true_target']['target_node_id']
                        break
                elif op == 'choice':
                    if depth >= DEPTH:
                        yield dict(kind='nested', node=node_id, nodes=trail, flag_ops=ops, tests=tests)
                        return
                    for option in event['options']:
                        for way in follow(option['target']['target_node_id'], set(persistent), set(working), after, depth + 1):
                            yield dict(way, via=[[node_id, option['option_index']]] + way.get('via', []),
                                       nodes=trail + way['nodes'], flag_ops=ops + way['flag_ops'], tests=tests + way['tests'])
                    return
                elif op == 'jump':
                    following = event['target']['target_node_id']
                    break
            node_id = following or fallthrough.get(node_id)
            if node_id is None:
                yield dict(kind='dead', node=None, nodes=trail, flag_ops=ops, tests=tests)
                return

    rows, number = [], 0
    for index, item in enumerate(events):
        event = item['event']
        if event['op'] != 'choice':
            continue
        number += 1
        cursor = event['source_ready_cursor']
        state = at_choice[(item['node'], (cursor['bank'], cursor['address'], cursor['bit_buffer']))]
        for option in event['options']:
            if option['option_index'] == event['selected_option']:
                continue
            ways = list(follow(option['target']['target_node_id'], set(state['persistent']), set(state['working']), index, 1))
            rows.append(dict(number=number, choice=item['node'], lorom=cursor['lorom'], field=event['header_values'][0],
                             route_option=event['selected_option'], option=option['option_index'],
                             target=option['target']['target_node_id'], ways=ways))
    return rows


def summary(rows):
    letter = 'ABCDE'
    lines = []
    for row in rows:
        kinds = {}
        for way in row['ways']:
            kinds[way['kind']] = kinds.get(way['kind'], 0) + 1
        merges = sorted({way['node'] for way in row['ways'] if way['kind'] == 'merge'})
        sets = sorted({(o['op'], o['flag']) for way in row['ways'] for o in way['flag_ops']})
        persistent = sorted({t['flag'] for way in row['ways'] for t in way['tests'] if t['space'] == 'persistent'})
        working = sorted({t['flag'] for way in row['ways'] for t in way['tests'] if t['space'] == 'working'})
        lines.append(f"{row['number']:2} {row['lorom']} {row['choice']} field {row['field']} route {letter[row['route_option']]} "
                     f"option {letter[row['option']]} -> {row['target']}: {kinds} merge {merges} "
                     f"flags {sets} tests persistent {persistent} working {working}")
    return '\n'.join(lines)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('ir', type=Path)
    p.add_argument('profile', type=Path)
    p.add_argument('--json', type=Path)
    a = p.parse_args()
    rows = survey(json.loads(a.ir.read_text()), json.loads(a.profile.read_text()))
    if a.json:
        a.json.write_text(json.dumps(rows, indent=1) + '\n')
    print(summary(rows))
