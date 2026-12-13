#!/usr/bin/env python3
"""Resolve an explicit route profile against canonical SFC IR; write local derived data."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


def cursor_key(cursor):
    return tuple(cursor[k] for k in ('bank', 'address', 'bit_buffer'))


def choice_preview(nodes, fallthrough, target, persistent, working):
    """Original $0097DE/$009820 scans each target through its $1015 marker.

    Visual/audio commands are not executed while displaying alternatives.
    Keep glyph/control events, including names and punctuation, for lowering.

    The prepass that lays the text out runs over an option's preview as over the body
    ($00:9917-$9995), so what it reads belongs in the preview too: $1002/$1003 set $04 and keep the
    next punctuation from breaking the line ($00:99FD), and $100E is a line break of its own
    ($00:AC02). Without them an option's lines are not the source's: $06:8EF8's A reads
    `「きれいだ」……外国映画の男優のように、スマートに決めた。` on two lines, not three.
    """
    result, hidden, seen = [], False, set()
    while target not in seen:
        seen.add(target)
        following = fallthrough.get(target)
        for event in nodes[target]['events']:
            op, token = event['op'], event.get('token')
            if token == 0x1015:
                return result
            if token == 0x1024: hidden = True; continue
            if token == 0x1025:
                if not hidden: return result
                hidden = False; continue
            if hidden: continue
            if op == 'jump':
                following = event['target']['target_node_id']; break
            if op == 'conditional_jump':
                flags = persistent if token in (0x1010, 0x1011) else working
                if (event['condition_value'] in flags) == (token in (0x1010, 0x1012)):
                    following = event['true_target']['target_node_id']; break
            elif op == 'choice':
                raise ValueError(f'Nested choice before preview terminator: {target} {len(result)}')
            elif (op == 'text' or token in (0x101B, 0x101C, 0x1001, 0x1002, 0x1003, 0x100E, 0x1019, 0x101A)
                  or token in range(0x1058, 0x1062)):
                result.append(event)
        if following is None: break
        target = following
    raise ValueError('Choice preview has no $1015 terminator')


# The scenario root that runs at power-on after the Chunsoft logo: the copyright
# picture with its fades, then engine service $02 starts the title.
BOOT_ROOT = 'launcher_path_0'


def boot_events(ir, nodes):
    root = next((r for r in ir.get('roots', []) if r.get('role') == BOOT_ROOT), None)
    if root is None or root['node_id'] not in nodes:
        raise ValueError('Scenario IR has no power-on launcher root')
    return dict(node=root['node_id'], events=nodes[root['node_id']]['events'])


def all_events(route):
    """The route's events and those of its branches (route['branches']), for collecting assets."""
    return list(route['events']) + [item for branch in route.get('branches', []) for item in branch['events']]


def branch_prefix(route, branch):
    """The events before a branch's own: the route (and the parent branches) up to its choice."""
    parent = branch.get('parent')
    if parent is None:
        return route['events'][:branch['choice']['index'] + 1]
    up = route['branches'][parent]
    return branch_prefix(route, up) + up['events'][:branch['choice']['index'] + 1]


def branch_context(route, branch):
    """The resume context of a branch's pages (docs/save-format.md), from the source choices and options that
    lead to it only: the SHA-256 of their cursors and options, its first 4 bytes with the top bit set (the
    Mega Drive's port_route.branch_context)."""
    import hashlib
    way = []
    while True:
        way.append(f"{','.join(map(str, branch['choice']['cursor']))}:{way_step(branch)}")
        if branch.get('parent') is None:
            break
        branch = route['branches'][branch['parent']]
    return 0x80000000 | int.from_bytes(hashlib.sha256('/'.join(reversed(way)).encode()).digest()[:4], 'big')


def way_step(branch):
    """What a branch takes where it leaves its parent: the option of a choice, or 'p<flag>' for the other
    side of a condition on a persistent flag (a later play)."""
    return f"p{branch['condition']['flag']}" if branch.get('condition') else branch['option']


def route_paths(route):
    """Each way through the route as one event list: the route, then for each branch the route (and
    its parent branches) up to its choice, the branch and, unless it has an ending of its own, the
    route from the merge. Scans that keep
    state (the picture shown, hidden blocks) see a branch's events after the state at its choice."""
    events = route['events']
    yield events
    for branch in route.get('branches', []):
        tail = events[branch['merge']['index']:] if branch['merge'] else []
        yield branch_prefix(route, branch) + branch['events'] + tail


def picture_ids(route):
    """Background pictures that BGTRANS loads on the route, its branches and the power-on launcher."""
    events = [e['event'] for e in all_events(route)] + list(route.get('boot', {}).get('events', []))
    return sorted({e['arguments'][1]['value'] for e in events if e.get('token') in (0x1027, 0x1029)})


def overlay_ids(route):
    """Pictures OVERLAY ($1037, source $03:B240) puts on BG2 over the picture that follows.

    They are source material for the picture that follows, not pictures of their own: picture
    effect $2C shows and hides that layer every frame (converter/md/build_route_backgrounds.py)."""
    events = [e['event'] for e in all_events(route)]
    return sorted({e['arguments'][0]['value'] for e in events if e.get('token') == 0x1037})


def _walk(nodes, fallthrough, node_id, persistent, working, fields, choices, stop, endpoint=None, first=0):
    """Evaluate the IR from node_id (from its event `first`) like the source: flags, conditions, jumps and
    the chosen options.

    Ends before the stop node (a branch's merge) or at the endpoint's token. Returns the path,
    the events, the decisions, the choice events by (node, cursor) with their flags, and whether
    the endpoint was reached. Updates persistent, working and fields in place."""
    visited, used = set(), set()
    events, decisions, path, at_choice = [], [], [], {}
    for _ in range(10000):
        if node_id == stop:
            return path, events, decisions, at_choice, used, False
        state = (node_id, tuple(sorted(working)), tuple(sorted(persistent)), tuple(sorted(fields.items())))
        if state in visited:
            raise ValueError(f'Route loop at {node_id}')
        visited.add(state)
        path.append(node_id)
        node = nodes[node_id]
        next_node = None
        skip, first = first, 0
        for index, event in enumerate(node['events']):
            if index < skip:
                continue
            cursor = cursor_key(event['source_ready_cursor'])
            events.append(dict(node=node_id, event_index=index, event=event))
            if endpoint and node_id == endpoint['node'] and cursor == cursor_key(endpoint['cursor']):
                if event.get('token') != endpoint['token']:
                    raise ValueError('Endpoint token mismatch')
                return path, events, decisions, at_choice, used, True
            op = event['op']
            if op == 'control':
                token = event['token']
                if token in (0x1022, 0x1023):
                    value = event['arguments'][0]['value']
                    (working.add if token == 0x1022 else working.discard)(value)
                    decisions.append(dict(node=node_id, cursor=cursor, kind='working_flag', flag=value, value=token == 0x1022))
                elif token == 0x103B and event['arguments'][0]['value'] == 36 and node_id != (endpoint or {}).get('node'):
                    # Do not treat the decoder's physical fallthrough past an ending as gameplay.
                    raise ValueError(f'Unexpected ending service at {node_id}')
            elif op == 'conditional_jump':
                token, flag = event['token'], event['condition_value']
                if token not in (0x1010, 0x1011, 0x1012, 0x1013):
                    raise ValueError(f'Unknown condition: {token}')
                space = persistent if token in (0x1010, 0x1011) else working
                taken = (flag in space) == (token in (0x1010, 0x1012))
                # The other side is a way of its own: a later play takes it where the flag is
                # persistent, and a way that brings a working flag into this code where it is
                # working (a branch with a 'condition', docs/branches.md).
                at_choice[(node_id, cursor)] = dict(index=len(events) - 1, persistent=set(persistent),
                                                    working=set(working), fields=dict(fields), taken=taken)
                decisions.append(dict(node=node_id, cursor=cursor, kind='condition', flag=flag,
                                      space='persistent' if space is persistent else 'working', taken=taken))
                if taken:
                    next_node = event['true_target']['target_node_id']
                    break
            elif op == 'choice':
                key = (node_id, cursor)
                policy = choices.get(key)
                if policy is None:
                    raise ValueError(f'Missing choice policy: {key}')
                matches = [o for o in event['options'] if o['option_index'] == policy['option']]
                if len(matches) != 1 or matches[0]['target']['target_node_id'] != policy['target']:
                    raise ValueError(f'Choice target mismatch: {key}')
                used.add(key)
                at_choice[key] = dict(index=len(events) - 1, persistent=set(persistent), working=set(working),
                                      fields=dict(fields))
                event = dict(event, selected_option=policy['option'], options=[
                    dict(o, preview=choice_preview(nodes, fallthrough, o['target']['target_node_id'], persistent, working))
                    for o in event['options']]) if event.get('token') else dict(event, selected_option=policy['option'])
                events[-1] = dict(events[-1], event=event)
                # BRK $1C/$1F stores choice index+1 in the low three bits.
                fields[event['header_values'][0]] = policy['option'] + 1
                decisions.append(dict(node=node_id, cursor=cursor, kind='choice', option=policy['option'],
                                      field=event['header_values'][0], target=policy['target']))
                next_node = policy['target']
                break
            elif op == 'jump':
                next_node = event['target']['target_node_id']
                break
            elif op != 'text':
                raise ValueError(f'Unknown event: {op}')
        node_id = next_node or fallthrough.get(node_id)
        if node_id is None:
            raise ValueError('Route ended before explicit endpoint' if endpoint else 'Branch ended before its merge')
    raise ValueError('Route step limit exceeded')


def _merge_index(events, node, start, what):
    """The route index a branch rejoins at: the route's entry into `node`, at its first event.

    The route's first entry after `start` where there is one. A way may also go back to a scene the
    route has already passed, and ask again: `$09:9838`'s A and B play one more scene and jump to the
    choice's own node ($09:9848 and $09:9AD0 end with `$100F` to it), so the player is asked the same
    three options again. A node the route only enters before the branch point is that entry, and the
    rest of the route from there is what the branch goes on with - the scene, the choice and, once
    the player takes the route's option, the story.

    Several entries before the branch point would leave the continuation undecided, so that stops
    rather than picking one (AGENTS.md, 2026-11-26)."""
    at = [i for i, item in enumerate(events) if item['node'] == node and item['event_index'] == 0]
    ahead = [i for i in at if i > start]
    if ahead:
        return ahead[0]
    if len(at) == 1:
        return at[0]
    if at:
        raise ValueError(f'Branch merge node is on the route {len(at)} times, all before the {what}, '
                         f'so which way it goes on from there is not decided: {node}')
    raise ValueError(f'Branch merge node is not on the route: {node}')


def _policies(choices):
    result = {(c['node'], cursor_key(c['cursor'])): c for c in choices}
    if len(result) != len(choices):
        raise ValueError('Duplicate choice policy')
    return result


def main_scenario(route, endings=()):
    """The route with only the branches that come back to it (`merge`) or end at one of `endings` (end
    nodes), each where the branch it leaves from is kept too: the story to the route's own ending with
    the detours that return to it and the ways to the endings asked for, and no other ending. (that
    route, [dict(branch, node, option, reason)] of the branches it leaves out; `branch` is the number in
    the route given.) A kept branch's `parent` is renumbered to the branches kept.

    The MSX2 carries this for now (2026-12-10, the user: "MSXはいったんメインシナリオだけでいい"), with
    the ways to the ending where Toru is stabbed back in since 2026-12-13 (the user: "刺されるルート再開");
    prepare_source writes it as route.json, which the build and every check of it read."""
    endings = set(endings)
    kept, left, numbers = [], [], {None: None}
    for number, branch in enumerate(route.get('branches', [])):
        parent = branch.get('parent')
        if parent not in numbers:
            reason = f'under branch {parent}, left out'
        elif not branch.get('merge') and (branch.get('endpoint') or {}).get('node') not in endings:
            reason = "ends away from the route: the main scenario only"
        else:
            numbers[number] = len(kept)
            kept.append(dict(branch, parent=numbers[parent]))
            continue
        left.append(dict(branch=number, node=branch['choice']['node'], option=branch['option'], reason=reason))
    return dict(route, branches=kept), left


def resolve(ir, profile, later_plays=False, states=None):
    """later_plays: also resolve the branches with a 'condition' (the other side of a condition on a
    persistent flag, as in a play after some endings). Without it they and the branches inside them
    are left out, and the result is the first play only.

    states: a dict to fill with the state (persistent, working, fields) at every choice the profile's
    ways pass, keyed by (node, cursor). A branch added at one of them starts from that state, so
    anything that measures a way before it is a branch (`way_survey`) has to walk it from there and
    not from a way of its own. Where several ways pass the same choice the first keeps it, as
    `add_branches.host_of` puts the spec in the first branch that walks it."""
    if ir.get('format') != 'kamaitachi-sfc-scenario-ir' or ir.get('version') != 0:
        raise ValueError('Unsupported scenario IR')
    if profile.get('format') != 'kamaitachi-fixed-route' or profile.get('version') != 1:
        raise ValueError('Unsupported route profile')
    if ir['source']['rom_sha1'] != profile['source_sha1']:
        raise ValueError('Source ROM revision mismatch')
    nodes = {n['id']: n for n in ir['nodes']}
    fallthrough = {}
    for edge in ir['edges']:
        if edge['type'] == 'fallthrough':
            if edge['from'] in fallthrough:
                raise ValueError('Ambiguous fallthrough')
            fallthrough[edge['from']] = edge['to']
    choices = _policies(profile['choices'])
    persistent = set(profile['initial_persistent_flags'])
    working = set(profile['initial_working_flags'])
    fields = {}
    path, events, decisions, at_choice, used, reached = _walk(
        nodes, fallthrough, profile['root'], persistent, working, fields, choices, None, profile['endpoint'])
    if not reached:
        raise ValueError('Route step limit exceeded')
    if used != set(choices):
        raise ValueError('Unused choice policies')
    if path != profile['expected_nodes']:
        raise ValueError('Resolved path differs from reviewed path')
    _states(states, at_choice)
    route_flags, p_, w_ = [], set(profile['initial_persistent_flags']), set(profile['initial_working_flags'])
    for item in events:
        route_flags.append((frozenset(p_), frozenset(w_)))
        event = item['event']
        if event['op'] == 'control' and event['token'] in (0x1022, 0x1023):
            (w_.add if event['token'] == 0x1022 else w_.discard)(event['arguments'][0]['value'])
    branches = []
    _branches(nodes, fallthrough, profile.get('branches', []), None, events, at_choice, None, events,
              route_flags, branches, later_plays=later_plays, states=states)
    runtime = {flag for branch in branches for flag in branch.get('runtime_working', [])}
    for branch in branches:
        condition = branch.get('condition') or {}
        if condition.get('working') and condition['flag'] not in runtime:
            # The build takes this condition while playing, which it can only do for a flag it
            # carries: one a way brings into code it shares (_runtime_working) or one the way itself
            # writes after the gate (_revisit_flag). Any other side of a working condition is
            # another path, not another state, and is carried by a way from a choice instead.
            raise ValueError(
                f'The other side of the condition on working {condition["flag"]} at '
                f'{branch["choice"]["node"]} is another path, not another state: the build does not '
                'carry that flag at runtime, so the way behind it is one from a choice that leaves '
                'the flag as this side has it (docs/branches.md)')
    return dict(format='kamaitachi-resolved-route', version=1, route=profile['id'],
                source_sha1=profile['source_sha1'], names=profile['names'], nodes=path,
                decisions=decisions, events=events, branches=branches, endpoint=profile['endpoint'],
                # The working flags the build keeps at runtime: those a way brings into code it shares
                # with the route. Every condition on one is taken while playing (port_route.py).
                runtime_working=sorted(runtime),
                boot=boot_events(ir, nodes),
                final_state=dict(persistent=sorted(persistent), working=sorted(working), route_fields=fields))


def _states(states, at_choice):
    """Keep the state at each choice of a walk (resolve's `states`), the first way that passes it."""
    if states is None:
        return
    for key, state in at_choice.items():
        if 'taken' not in state:                # a condition, not a choice
            states.setdefault(key, state)


def _branches(nodes, fallthrough, specs, parent, parent_events, parent_at_choice, after, events, route_flags, out,
              later=False, later_plays=True, states=None):
    """Resolve branch specs from choices in parent_events (the route, or the branch `parent` in out).
    Nested specs ('branches' of a branch) are other options of choices inside it. later: the parent is
    of a later play (inside a branch with a 'condition').

    later_plays: without it, a spec with a 'condition' is left out wherever it sits, with the branches
    inside it. A nested one used to be kept (only the outermost were filtered), so a first play's route
    carried a way only a later play opens - which the ports that take every branch cannot place, since
    it starts at a condition and not at a choice of its parent (2026-12-07)."""
    for spec in specs:
        if not later_plays and 'condition' in spec:
            continue
        branch, at_choice = _branch(nodes, fallthrough, spec, parent_events, parent_at_choice, after, events,
                                    route_flags, later)
        branch['parent'] = parent
        out.append(branch)
        _states(states, at_choice)
        _branches(nodes, fallthrough, spec.get('branches', []), len(out) - 1, branch['events'], at_choice,
                  branch['choice']['index'] if after is None else after, events, route_flags, out,
                  later or 'condition' in spec, later_plays, states)


def _revisit_flag(event, on_working, parent_events, state):
    """The working flag of a condition whose other side the same way reaches again, which the build
    has to carry at runtime ({flag}), or nothing.

    A condition on a working flag can part two states of one path or two paths. It parts two states
    where the way the condition stands in **writes the flag after the gate**: the play comes back to
    this code with it set and goes the other way, which no compiled state can tell apart - the
    source's "once only" flags, set right after the condition that reads them ($0D:914C sets working
    14, two events past the $0D:9146 that reads it). The build then keeps the flag at runtime and
    asks the condition while playing (port_route.py runtime_working).

    Where the flag is written before the gate, or nowhere on this way, the other side belongs to
    another path - one that never passed the write - and a condition branch is the wrong shape for
    it: working 2 is set in one place ($06:D9EC) and read in three, so the side its readers do not
    take is reached by a way from a choice that never goes there, and the compiled state of such a
    way already answers the condition (2026-12-10).
    """
    if not on_working:
        return set()
    flag = event['condition_value']
    return {flag} if any(index > state['index']
                         and item['event'].get('token') in (0x1022, 0x1023)
                         and item['event']['arguments'][0]['value'] == flag
                         for index, item in enumerate(parent_events)) else set()


def _path_difference(walked, reviewed):
    """Where a walk and the path a spec was reviewed with part, for the error that refuses it."""
    for n, (got, want) in enumerate(zip(walked, reviewed)):
        if got != want:
            return f'node {n} is {got}, not {want}'
    if len(walked) == len(reviewed):
        return 'the same nodes in another order'
    longer, which = ((walked, 'walks on to') if len(walked) > len(reviewed) else (reviewed, 'stops before'))
    return f'{len(reviewed)} of {len(walked)} nodes: the walk {which} ' + ', '.join(longer[min(len(walked), len(reviewed)):][:4])


def _runtime_working(branch, merge, persistent, working, route_flags, later):
    """The working flags a way carries into the route's code that the route does not have there.

    Such a flag cannot be resolved while compiling, because the same code runs with it either way:
    the build keeps it at runtime and takes the conditions that read it there (port_route.py
    runtime_working, docs/branches.md). The persistent flags must still be the route's, except for a
    way of a later play, which carries its own (the route's conditions on them stay the first play's).
    """
    if merge is None:
        return []
    route_persistent, route_working = (set(flags) for flags in route_flags[merge])
    if not later and persistent != route_persistent:
        raise ValueError('Branch reaches its merge with other persistent flags than the route: '
                         f'{branch["merge"]}')
    return sorted(working ^ route_working)


def _condition_branch(nodes, fallthrough, branch, parent_events, at_choice, after, events, route_flags):
    """The other side of a condition on a flag, with the flags that take it: 'persistent' names the
    flags a later play has more than its parent, 'working' those a way brings into this code (one the
    build keeps at runtime, _runtime_working). It leaves the parent at the condition; the name
    'choice' in the result is that place. It ends at its own ending, or, with a 'merge', walks back
    into the route like any other branch (a way that returns to the story)."""
    key = (branch['condition']['node'], cursor_key(branch['condition']['cursor']))
    state = at_choice.get(key)
    if state is None or 'taken' not in state:
        raise ValueError(f'Branch from a condition the route does not pass: {key}')
    item = parent_events[state['index']]
    event = item['event']
    on_working = event['token'] in (0x1012, 0x1013)
    if ('working' in branch) != on_working or ('persistent' in branch) == on_working:
        raise ValueError('A branch from a condition names the flags of the space the condition reads: '
                         f'{key}')
    persistent = set(state['persistent']) | set(branch.get('persistent', ()))
    working = set(state['working']) ^ set(branch.get('working', ()))
    space = working if on_working else persistent
    # What this side holds at the condition, read before the walk below carries the flags on.
    is_set = event['condition_value'] in space
    taken = is_set == (event['token'] in (0x1010, 0x1012))
    if taken == state['taken']:
        raise ValueError(f'The flags of the branch do not change the condition: {key}')
    endpoint = branch.get('endpoint')
    if (endpoint is None) == (branch.get('merge') is None):
        raise ValueError(f'A branch from a condition needs either a merge or an endpoint: {key}')
    merge = None
    if endpoint is None:
        merge = _merge_index(events, branch['merge'], state['index'] if after is None else after,
                             'condition')
    fields = dict(state['fields'])
    policies = _policies(branch.get('choices', []))
    start = (event['true_target']['target_node_id'], 0) if taken else (item['node'], item['event_index'] + 1)
    branch_path, branch_events, decisions, branch_at_choice, used, _ = _walk(
        nodes, fallthrough, start[0], persistent, working, fields, policies, branch.get('merge'), endpoint,
        start[1])
    if used != set(policies):
        raise ValueError('Unused branch choice policies')
    if branch_path != branch['expected_nodes']:
        raise ValueError('Resolved branch path differs from reviewed path: '
                         + _path_difference(branch_path, branch['expected_nodes']))
    return dict(choice=dict(node=key[0], cursor=list(key[1]), index=state['index']), option=None,
                condition=dict(flag=event['condition_value'],
                               persistent=sorted(branch.get('persistent', ())),
                               # A condition on a working flag: the flags the way carries, and
                               # whether its side is the one with this flag set (port_route.py emits
                               # PORT_IF_WORK for it, PORT_IF_NOT_WORK for the other).
                               **(dict(working=sorted(branch['working']), set=is_set)
                                  if on_working else {})),
                target=start[0], nodes=branch_path, decisions=decisions, events=branch_events,
                merge=None if merge is None else dict(node=branch['merge'], index=merge),
                runtime_working=sorted(set(_runtime_working(branch, merge, persistent, working,
                                                            route_flags, True))
                                       | _revisit_flag(event, on_working, parent_events, state)),
                endpoint=endpoint), branch_at_choice


def _branch(nodes, fallthrough, branch, parent_events, at_choice, after, events, route_flags, later=False):
    """Another option of a choice, evaluated up to where it rejoins the route or to its own ending.

    A branch with a 'condition' instead of a choice is _condition_branch's.
    The branch starts with the flags at the choice. With a 'merge' it must reach that node with the
    same flags as the route, so that the rest of the route runs the same; with an 'endpoint' (as the
    profile's) it ends there and its flags are its own. `after`: the route index of the
    outermost choice (None for a choice on the route); the merge is the route's entry into the merge
    node after it, or, for a way that goes back to an earlier scene, that node's only entry
    (_merge_index)."""
    if 'condition' in branch:
        return _condition_branch(nodes, fallthrough, branch, parent_events, at_choice, after, events,
                                 route_flags)
    key = (branch['choice']['node'], cursor_key(branch['choice']['cursor']))
    state = at_choice.get(key)
    if state is None or 'taken' in state:
        raise ValueError(f'Branch from a choice the route does not make: {key}')
    choice = parent_events[state['index']]['event']
    if branch['option'] == choice['selected_option']:
        raise ValueError(f'Branch option is the route option: {key}')
    matches = [o for o in choice['options'] if o['option_index'] == branch['option']]
    if len(matches) != 1 or matches[0]['target']['target_node_id'] != branch['target']:
        raise ValueError(f'Branch target mismatch: {key}')
    endpoint = branch.get('endpoint')
    if (endpoint is None) == (branch.get('merge') is None):
        raise ValueError(f'A branch needs either a merge or an endpoint: {key}')
    merge = None
    if endpoint is None:
        merge = _merge_index(events, branch['merge'], state['index'] if after is None else after, 'choice')
    persistent, working, fields = set(state['persistent']), set(state['working']), dict(state['fields'])
    fields[choice['header_values'][0]] = branch['option'] + 1
    policies = _policies(branch.get('choices', []))
    branch_path, branch_events, decisions, branch_at_choice, used, _ = _walk(
        nodes, fallthrough, branch['target'], persistent, working, fields, policies, branch.get('merge'), endpoint)
    if used != set(policies):
        raise ValueError('Unused branch choice policies')
    if branch_path != branch['expected_nodes']:
        raise ValueError('Resolved branch path differs from reviewed path: '
                         + _path_difference(branch_path, branch['expected_nodes']))
    return dict(choice=dict(node=key[0], cursor=list(key[1]), index=state['index']), option=branch['option'],
                target=branch['target'], nodes=branch_path, decisions=decisions, events=branch_events,
                merge=None if merge is None else dict(node=branch['merge'], index=merge),
                runtime_working=_runtime_working(branch, merge, persistent, working, route_flags, later),
                endpoint=endpoint), branch_at_choice


def inventory(route):
    events = [entry['event'] for entry in all_events(route)]
    control = [e for e in events if e['op'] == 'control']
    glyphs = [g for e in events for g in e.get('glyph_codes', [])]
    return dict(nodes=len(route['nodes']), branches=len(route.get('branches', [])), choices=sum(d['kind'] == 'choice' for d in route['decisions']),
                events=len(events), glyph_occurrences=len(glyphs), glyph_ids=sorted(set(glyphs)),
                page_boundaries=sum(e['token'] == 0x1025 for e in control),
                controls=dict(sorted(Counter(f"{e['token']:04x}" for e in control).items())),
                backgrounds=sorted({e['arguments'][1]['value'] for e in control if e['token'] in (0x1027, 0x1029)}),
                graphics_arguments=[dict(token=e['token'], arguments=e['arguments'], cursor=e['source_ready_cursor'])
                                    for e in control if 0x102B <= e['token'] <= 0x1039],
                audio_arguments=[dict(token=e['token'], arguments=e['arguments'], cursor=e['source_ready_cursor'])
                                 for e in control if 0x1040 <= e['token'] <= 0x104F])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ir', type=Path)
    parser.add_argument('profile', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    route = resolve(json.loads(args.ir.read_text()), json.loads(args.profile.read_text()))
    route['input_sha256'] = hashlib.sha256(args.ir.read_bytes()).hexdigest()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'route.json').write_text(json.dumps(route, ensure_ascii=False, indent=2) + '\n')
    (args.output / 'inventory.json').write_text(json.dumps(inventory(route), indent=2) + '\n')
    print(f"Resolved {len(route['nodes'])} nodes / {len(route['events'])} events to explicit endpoint")


if __name__ == '__main__':
    main()
