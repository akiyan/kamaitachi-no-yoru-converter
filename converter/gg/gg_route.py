"""Link the first play's choices across the example paths of the route definition.

A path is evidence for what follows an option, not a restriction on which paths may
choose it. Working flags (unlike the persistent flags) can change during this play.
Keep their tests even when a particular example always takes the same side.
"""
from collections import defaultdict
import json

import extract_route
import route_text
import scenario_survey


def prepare(source):
    path = source / 'route/route.json'
    route = json.loads(path.read_text())
    ir = json.loads((source / 'docs/scenario/scenario_ir_v000.json').read_text())
    mark(route, {node['id']: node['events'] for node in ir['nodes']})
    path.write_text(json.dumps(route, ensure_ascii=False) + '\n')


def mark(route, nodes):
    items = extract_route.all_events(route)
    written = {e['arguments'][0]['value'] for e in (x['event'] for x in items) if e.get('token') == 0x1022}
    read = {e['condition_value'] for e in (x['event'] for x in items) if e.get('token') in (0x1012, 0x1013)}
    flags = route['working_bits'] = sorted(written & read)
    if len(flags) > 8:
        raise ValueError('More than eight working flags in the story')
    gates = defaultdict(dict)
    for number, way in enumerate([route, *route['branches']]):
        events = way['events']
        for i, item in enumerate(events):
            e = item['event']
            token = e.get('token')
            if e['op'] == 'choice' and not all(o.get('preview') for o in e['options']):
                item['automatic'] = True
            if token in (0x1022, 0x1023):
                flag = e['arguments'][0]['value']
                if flag in flags:
                    item['working_write'] = [1 << flags.index(flag), int(token == 0x1022)]
            if token in (0x1012, 0x1013) and e['condition_value'] in flags:
                taken = events[i + 1]['node'] == e['true_target']['target_node_id']
                active = int(taken == (token == 0x1012))
                item['working_gate'] = [1 << flags.index(e['condition_value']), active]
                gates[item['node'], item['event_index']][taken] = number, i, way
    for (node, index), sides in gates.items():
        if len(sides) == 2:
            continue
        # A conditional paragraph absent from every example: take the untaken
        # arm straight from the IR and rejoin the same path at its closing jump.
        if False in sides:
            raise ValueError(f'Missing jump arm at {node}:{index}')
        number, i, way = sides[True]
        items = way['events']
        other = []
        for j, event in enumerate(nodes[node][index + 1:], index + 1):
            if event['op'] not in ('control', 'text', 'jump') or event.get('token') in (0x1022, 0x1023):
                raise ValueError(f'Nonlinear working-flag arm at {node}:{j}')
            other.append(dict(node=node, event_index=j, event=event))
            if event['op'] == 'jump':
                break
        else:
            raise ValueError(f'Unterminated working-flag arm at {node}:{index}')
        destination = event['target']['target_node_id']
        join = next(k for k in range(i + 1, len(items)) if items[k]['node'] == destination)
        cursor = extract_route.cursor_key(items[i]['event']['source_ready_cursor'])
        suffix = other + items[join:]
        decisions = way['decisions']
        test = next(k for k, d in enumerate(decisions) if d['node'] == node and tuple(d['cursor']) == cursor)
        route['branches'].append(dict(parent=number - 1 if number else None,
                                      choice=dict(node=node, cursor=list(cursor), index=i),
                                      option=1 - items[i]['working_gate'][1], working_arm=True,
                                      target=node, nodes=[e['node'] for j, e in enumerate(suffix)
                                                          if not j or suffix[j - 1]['node'] != e['node']],
                                      decisions=decisions[test + 1:], runtime_working=[],
                                      events=suffix, merge=way.get('merge'), endpoint=way.get('endpoint')))


def links(route, ways, punctuation, shares, sites=None):
    """(way, decision token) -> {option: (way, first token after the decision)}.

    Prefer local code, then another occurrence of exactly the same source decision.
    Include only emitted instructions: a shared tail is reached through its partner.
    """
    edges, by_source, locations = defaultdict(dict), defaultdict(dict), {}
    for number, way in enumerate(ways[1:], 1):
        edges[way.parent, way.start - 1][way.option] = (number, way.start)
    for number, way in enumerate(ways):
        events, origins = route_text.way_origins(route, way, punctuation)
        if sites is not None:
            sites[number, len(way.tokens)] = events[-1]['node']
        end = shares[number][2] if shares[number] else len(way.tokens)
        for i in range(way.start, end):
            t = way.tokens[i]
            if t[0] not in ('choice', 'answer', 'gate'):
                continue
            item = events[origins[i]]
            key = item['node'], item['event_index']
            here = number, i
            locations[here] = key
            local = edges[here]
            if t[1] in local:
                raise ValueError(f'Duplicate option at {key}')
            local[t[1]] = (number, i + 1)
            for option, dest in local.items():
                by_source[key].setdefault(option, dest)
    for here, key in locations.items():
        t = ways[here[0]].tokens[here[1]]
        count = len(t[2]) if t[0] == 'choice' else t[2]
        if set(by_source[key]) != set(range(count)):
            raise ValueError(f'Incomplete {t[0]} at {key}: {sorted(by_source[key])} of {count}')
        edges[here] = {**by_source[key], **edges[here]}
    if sites is not None:
        sites.update(locations)
    return dict(edges)


def verify(ir, route, ways, shares, links, sites):
    """Walk the linked program and original IR together, including all flags at each merge."""
    def bits(flags):
        return sum(1 << i for i, flag in enumerate(route['working_bits']) if flag in flags)

    nodes = {n['id']: n for n in ir['nodes']}
    fall = {e['from']: e['to'] for e in ir['edges'] if e['type'] == 'fallthrough'}
    pending = [(route['events'][0]['node'], frozenset(), (0, 0))]
    seen, items, endings, reached, gates = set(), set(), set(), set(), set()
    while pending:
        state = pending.pop()
        if state in seen:
            continue
        seen.add(state)
        node, flags, (n, i) = state
        working = set(flags)
        stop, trail = scenario_survey.step(nodes, fall, node, 0, working, {})
        reached.update(trail)
        mask, visited = bits(flags), set()
        while True:
            share = shares[n]
            if share and i == share[2]:
                n, i = share[:2]
                continue
            if i == len(ways[n].tokens):
                if stop[0] != 'ending' or sites[n, i] != stop[2]:
                    raise ValueError(f'Unexpected end at {sites[n, i]} from {state}')
                endings.add(stop[1])
                break
            token = ways[n].tokens[i]
            if token[0] == 'working':
                mask = (mask & ~token[1]) | (token[1] * token[2])
            elif token[0] == 'gate':
                if (n, i, mask) in visited or sites[n, i][0] not in trail:
                    raise ValueError(f'Unexpected working condition at {sites[n, i]} from {state}')
                visited.add((n, i, mask))
                value = int(bool(mask & token[3]))
                gates.add((sites[n, i], value))
                n, i = links[n, i][value]
                continue
            elif token[0] in ('choice', 'answer'):
                if stop[0] != 'choice' or sites[n, i] != stop[1:3]:
                    raise ValueError(f'Unexpected choice at {sites[n, i]} from {state}, expected {stop[:3]}')
                options = stop[3]['options']
                if set(links[n, i]) != {o['option_index'] for o in options}:
                    raise ValueError(f'Options differ at {sites[n, i]}')
                for o in options:
                    option = o['option_index']
                    items.add((token[0], sites[n, i], option))
                    pending.append((o['target']['target_node_id'], frozenset(working), links[n, i][option]))
                break
            i += 1
        if mask != bits(working):
            raise ValueError(f'Working flags differ after {state}')
    return dict(nodes=len(reached), states=len(seen), choices=len({s for _, s, _ in items}),
                options=len(items), automatic=sum(k == 'answer' for k, _, _ in items),
                conditions=len(gates), endings=sorted(endings))
