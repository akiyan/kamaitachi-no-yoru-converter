#!/usr/bin/env python3
"""Add the options a survey found to the route profile as branches.

`way_survey.py --options --back` says, per option the profile does not take, where a branch that
takes it rejoins the fixed route (or which ending it stops at), which inner choices it has to take
on the way and the nodes it walks - `path`, which is a branch's `expected_nodes`. That is everything
a branch spec holds, so this writes them instead of hand-editing `data/routes/early-solution.json`
once per option (2026-12-07: 66 options of the first play were left, and all but two of them sit at
a choice inside another branch).

A spec goes where the choice it starts at is: at the top of the profile for a choice on the fixed
route, and inside the branch that walks it otherwise - the first one, since where several branches
walk the same choice their code is one and the same (`port_route` jumps into the code already there
once both ways hold the same state). An option whose choice no way of the profile reaches yet is
left for a later round, after the branch that opens it is in.

Nothing here is reviewed by hand, so everything that can check a spec does: `extract_route` resolves
the profile again after every spec and refuses a path, merge, endpoint or flag state that differs
from the walk, so a spec it does not accept is dropped and reported; the Mega Drive's compiler stops
on a command it has no code for (`port_route.LEFT_OUT`); and the branches are played against the
source afterwards (`docs/branches.md`).

`way_survey.py --conditions` says the same of the ways behind the conditions on a working flag the
build keeps at runtime (`extract_route._runtime_working`), which have no option of their own: those
specs name the condition and the flags the way carries instead of a choice and an option.

usage: add_branches.py SCENARIO_IR SURVEY_JSON PROFILE [--only NODE[:OPTION|:FLAG]] [--limit N]
                       [--new-commands] [--new-assets] [--later-plays] [--dry-run]
"""
import argparse
import json
from pathlib import Path

import extract_route
from extract_route import cursor_key
from way_survey import OPTION_NAMES

CURSOR_FIELDS = ('bank', 'address', 'bit_buffer')
ASSETS = ('backgrounds', 'silhouettes', 'sounds', 'effects')


def cursor(values):
    """A cursor as the profile holds one, from the survey's list."""
    return dict(zip(CURSOR_FIELDS, values))


def specs_in_order(profile, later_plays=False):
    """The profile's branch specs in the order `extract_route` resolves them into `route['branches']`."""
    out = []

    def walk(specs):
        for spec in specs:
            if not later_plays and 'condition' in spec:
                continue
            out.append(spec)
            walk(spec.get('branches', []))

    walk(profile.get('branches', []))
    return out


def choice_event(nodes, node, at):
    """The choice event of `node` at cursor `at`."""
    for event in nodes[node]['events']:
        if event['op'] == 'choice' and cursor_key(event['source_ready_cursor']) == tuple(at):
            return event
    raise ValueError(f'No choice at {node} {at}')


def option_target(nodes, node, at, option):
    """What an option of that choice leads to, which a choice policy of the profile names."""
    event = choice_event(nodes, node, at)
    matches = [o for o in event['options'] if o['option_index'] == option]
    if len(matches) != 1:
        raise ValueError(f'No option {option} at {node}')
    return matches[0]['target']['target_node_id']


def spec_of(nodes, row):
    """The branch spec for a surveyed option, or for the way behind a condition on a working flag
    the build keeps at runtime (`way_survey.py --conditions`), which has no option of its own."""
    if row.get('flag') is None:
        spec = dict(choice=dict(node=row['choice'], cursor=cursor(row['cursor'])), option=row['option'],
                    target=row['target'])
    elif row.get('persistent'):
        # A way of a later play behind a condition on a persistent flag: the play's own flags, as a
        # gate's spec names them (`extract_route._condition`), and not a working flag of its own.
        spec = dict(condition=dict(node=row['choice'], cursor=cursor(row['cursor'])),
                    persistent=list(row['persistent']))
    else:
        spec = dict(condition=dict(node=row['choice'], cursor=cursor(row['cursor'])),
                    working=list(row['working']))
    if row.get('merge'):
        spec['merge'] = row['merge']
    elif row.get('endpoint'):
        spec['endpoint'] = dict(node=row['endpoint']['node'], cursor=cursor(row['endpoint']['cursor']),
                                token=row['endpoint']['token'])
    else:
        raise ValueError('The option has neither a merge nor an endpoint')
    if row['inner']:
        spec['choices'] = [dict(node=node, cursor=cursor(at), option=option,
                                target=option_target(nodes, node, at, option))
                           for node, at, option in row['inner']]
    spec['expected_nodes'] = list(row['path'])
    return spec


def makes_choice(events, node, at):
    """Whether a way's own walk makes that choice: a branch may only start at one that it passes.

    A node is not enough: the bookmark scene's node `n_0d_97ce_4f74` is on the way flag 51 opens, but
    its choice `$0D:9998` is only reached with flag 52 as well, so the way that makes it is the
    flag-52 branch inside that one (2026-12-08). Before this, the first way holding the node was
    taken as the host and `extract_route` refused the spec ("Branch from a choice the route does not
    make")."""
    return any(item['node'] == node and item['event']['op'] == 'choice'
               and cursor_key(item['event']['source_ready_cursor']) == tuple(at) for item in events)


def reads_condition(events, node, at):
    """Whether a way's own walk passes that condition, which is where a branch behind it starts."""
    return any(item['node'] == node and item['event']['op'] == 'conditional_jump'
               and cursor_key(item['event']['source_ready_cursor']) == tuple(at) for item in events)


def host_of(profile, route, specs, row):
    """The list a spec goes in: the profile's own branches, or those of the branch that walks the
    choice (or, for the way behind a condition, that reads the condition).

    None where no way of the profile reaches it yet."""
    passes = reads_condition if row.get('flag') is not None else makes_choice
    if passes(route['events'], row['choice'], row['cursor']):
        return profile.setdefault('branches', [])
    for at, branch in enumerate(route['branches']):
        if passes(branch['events'], row['choice'], row['cursor']):
            return specs[at].setdefault('branches', [])
    return None


def wanted(row, new_commands, new_assets):
    """Whether this surveyed option is one to add now."""
    if not row.get('merge') and not row.get('endpoint'):
        return 'no merge and no endpoint'
    for item in row['commands']:
        if item['verdict'].startswith('NEEDS') and not new_commands:
            return f"needs code for ${item['token']:04X} {item['arguments']}"
    if row.get('blank_choices') and not new_commands:
        at, cursor = row['blank_choices'][0]
        return f'needs code for the choice ${cursor[0]:02X}:{cursor[1]:04X}, whose options have no text'
    if not new_assets:
        for name in ASSETS:
            if row[name]:
                return f"brings new {name}: {row[name]}"
    return None


def asked_for(row, only):
    """Whether --only names this option: the node on its own, or with the option as a letter or as
    its number ('n_0c_c2fc_2d74', 'n_0c_c2fc_2d74:B' and 'n_0c_c2fc_2d74:1' all name the same one).

    The survey and every report write the option as a letter, so taking only the number matched
    nothing without saying so: the run answered '0 branch(es) added, 0 left'.
    """
    names = {row['choice'], f"{row['choice']}:{row['option']}"}
    if row['option'] is not None and row['option'] < len(OPTION_NAMES):
        names.add(f"{row['choice']}:{OPTION_NAMES[row['option']]}")
    if row.get('flag') is not None:
        names.add(f"{row['choice']}:{row['flag']}")
    return bool(names & set(only))


def add(ir, rows, profile, only=(), limit=None, new_commands=False, new_assets=False,
        later_plays=False):
    """Append the surveyed options to the profile, keeping only the specs that resolve.

    later_plays: resolve the ways a loop flag opens too, so an option of a later play finds the
    branch that walks its choice (`way_survey.py --persistent`). Without it those branches are not
    in the route, and every option inside one is left as 'no way of the profile reaches the choice
    yet'. A spec written inside such a branch needs no flag of its own: it is reached only when its
    host is, so the host's `condition` carries it.

    Returns (added rows, [(row, why it was left out)]). The profile is changed in place."""
    nodes = {n['id']: n for n in ir['nodes']}
    route = extract_route.resolve(ir, profile, later_plays)
    specs = specs_in_order(profile, later_plays)
    added, left = [], []
    for row in rows:
        if only and not asked_for(row, only):
            continue
        if limit is not None and len(added) >= limit:
            break
        why = wanted(row, new_commands, new_assets)
        if why:
            left.append((row, why))
            continue
        host = host_of(profile, route, specs, row)
        if host is None:
            left.append((row, 'no way of the profile reaches the choice yet'))
            continue
        try:
            spec = spec_of(nodes, row)
        except ValueError as error:
            left.append((row, str(error)))
            continue
        host.append(spec)
        try:
            extract_route.resolve(ir, profile, later_plays)
        except ValueError as error:
            host.pop()
            left.append((row, f'{error}'))
            continue
        added.append(row)
    return added, left


def label(row):
    what = (f"option {OPTION_NAMES[row['option']]}" if row.get('flag') is None
            else f"{'persistent' if row.get('persistent') else 'working'} flag {row['flag']} "
                 f"{'set' if row['set'] else 'clear'}")
    return f"${row['cursor'][0]:02X}:{row['cursor'][1]:04X} {row['choice']} {what}"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('ir', type=Path)
    p.add_argument('survey', type=Path, help='way_survey.py --options --back --json')
    p.add_argument('profile', type=Path)
    p.add_argument('--only', action='append', default=[], metavar='NODE[:OPTION]',
                   help="only these options; the option is a letter or its number ('node:B')")
    p.add_argument('--limit', type=int, help='stop after this many branches')
    p.add_argument('--new-commands', action='store_true',
                   help='also options whose way has a command the build has no code for')
    p.add_argument('--new-assets', action='store_true',
                   help='also options whose way brings a picture, silhouette or sound new to the build')
    p.add_argument('--later-plays', action='store_true',
                   help='options of a later play (way_survey.py --persistent): resolve the ways a '
                        'loop flag opens, so a choice inside one is reached')
    p.add_argument('--dry-run', action='store_true', help='report without writing the profile')
    a = p.parse_args()
    ir, rows = json.loads(a.ir.read_text()), json.loads(a.survey.read_text())
    profile = json.loads(a.profile.read_text())
    added, left = add(ir, rows, profile, a.only, a.limit, a.new_commands, a.new_assets,
                      a.later_plays)
    for row in added:
        where = f"merges at {row['merge']}" if row.get('merge') else f"ends at {row['endpoint']['node']}"
        print(f"+ {label(row)}  {where}, {len(row['path'])} node(s)"
              + (f", {len(row['inner'])} inner choice(s)" if row['inner'] else ''))
    for row, why in left:
        print(f"- {label(row)}  {why}")
    print(f"{len(added)} branch(es) added, {len(left)} left")
    if added and not a.dry_run:
        a.profile.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
