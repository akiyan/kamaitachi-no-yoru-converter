#!/usr/bin/env python3
"""The fixed route's text as a target-independent token stream.

The route (route.json, extract_route.py) lists the source's scenario events in
order. tokens() keeps what the text shows and when it waits, with the same
meaning as the Mega Drive compiler (targets/md/engine/scripts/port_route.py,
docs/runtime.md):

- ('glyph', code): a ROM glyph. Punctuation tokens $1058-$1061 become their
  glyphs (data/routes/ui-glyphs.json).
- ('name', 0 | 1): the protagonist's or the heroine's name ($101B / $101C).
- ('lf',): new line without waiting ($100E).
- ('para',): new line and wait for a button: 。 outside quotes, and 」！？
  closing a quote level 0 ($1058, $1059, $105C, $105D).
- ('wait',): wait without a new line ($100D, 。 inside quotes, 』 outside). When the next event
  (past jumps) is $100E, the source breaks the line first and then waits ($00:A29F, $A1C7; the Mega
  Drive's port_route): ('para',), and that $100E is left out.
- A punctuation token's own wait (and new line) is left to a $100D that comes straight after it: the
  source's look-ahead returns at once for a $100D ($00:A197 -> $A1C2 for 。」！？, $00:A272 -> $A29E for
  。 inside quotes and 』), so only the $100D waits, without a new line. The look-ahead reads the page
  buffer, past jumps, $1002 and the markers $1015 / $1016 (`following`, as the Mega Drive's port_route).
- ('clear',): page clear ($1025). When glyphs were drawn since the last wait (their
  punctuation kept from waiting by $1002 / $1003), the source waits first: ('wait',)
  comes before it (observed in MesenCE, 4 places on the route), unless engine service
  $103B $07 came since the last clear: it sets $15F2.0, which skips that wait (the Mega
  Drive's port_route; the endings before the staff roll fade to black, $103A $45, and go on
  without a key).
- ('top', y): the next page's first line starts at the source's y ($101A, once; the low 3 bits dropped, as
  the Mega Drive's docs/runtime.md). The route has it on the pages of one scene, written below the picture.
- ('sync', n): n x 10 frames ($1000 SYNCWAIT); $1001 n waits n frames ($00:AC51), to the nearest 10 here.
- ('delay', n): frames more after each glyph from here ($1004-$1007, the display delays 1-4 of their
  effects 14-17; $1002 and $1003 set 0). Only changes are given.
- ('bg', picture, selector, sync, cursor): load background `picture` and fade it
  in ($1027 waits for the fade, $1029 does not and adds 1 to the speed). cursor
  is the source position ('$05:FE80'), for timings measured per command.
- ('bg_out', selector, sync, cursor): fade the background out ($1028 waits, $102A does not); cursor as 'bg'.
- ('figure', number, load): load or free figure (silhouette) `number`
  ($102B-$1036; number = argument + 256 x bank, as the Mega Drive's
  build_route_silhouettes.control).
- ('tint', bgr15, given): the next figure loaded is subtracted in its own color with the components
  in `given` (a BGR15 mask) taken from bgr15 ($103C blue, $103D green, $103E red set the override
  $1613, as the Mega Drive's build_route_backgrounds.figures_on reads them). It comes just before that
  figure's load, as the three come in any order: the bathroom's blood on the stabbing way is red 6, then
  blue and green 10, and taken at the red it kept the blue 31 and green 0 of the stock before it, so
  that a red stain came out green (2026-12-13).
- ('effect', n): picture effect n ($103A; decoder docs/scenario_presentation_runtime_v000.md).
- ('morph', n): the pictures loaded after it fade in to step n of 31 of their colors ($103F, the
  source's morph $01:D1A5 from black; 30 from the start of the story).
- ('audio', token, arguments): a sound command $1040-$1048 (play, stop, fades, waits and volume
  controls of songs and sound effects; $1048 plays with the control named first) with its argument
  values; the logical sound ID is the last.
- ('credits',): engine service $01 ($103B $01) starts the staff roll, which runs beside the
  scenario's ending pictures (docs/staff-roll.md).
- ('culprit', list, branch): engine service $04 ($103B $04) opens the culprit's name entry; a later
  service $20-$22 checks the name with list 0-2 ($04:9629) and the next choice (no previews)
  branches on the result. branch is the fixed route's (docs/profile.md).
- ('choice', selected, options): a text choice. options are (label, tokens) for every
  alternative: the source's A-E glyph ($01:AC41) and the preview the source shows
  ($0097DE: the target up to its $1015 marker, extract_route.choice_preview) as glyphs,
  names and line feeds; punctuation there neither waits nor breaks the line. selected is
  the fixed route's option. The name-entry dispatch ($103B/33, no previews) is left out.

Hidden blocks ($1024 up to the next $1025: chapter titles the source keeps for
the bookmarks) are left out, and so is the chosen option shown again from a choice's
target when the target starts with $1016 (through the next $1015; the source's readers
$00:A7B7, $A855, $A8A7 skip it, as the Mega Drive's port_route). A $1002 / $1003 before a punctuation token keeps
that token from waiting.

ways() gives the route's tokens and those of each way that leaves it for an ending of its own
(route.json's branches with an endpoint), from power-on.
"""
import bisect
import hashlib
import json
from pathlib import Path
from typing import NamedTuple, Optional

from extract_route import branch_prefix

PUNCTUATION = dict(zip(range(0x1058, 0x1062), '。」』、！？！？「『'))
SYNCWAIT, LINE_FEED, KEY_WAIT, NAME_0, NAME_1 = 0x1000, 0x100E, 0x100D, 0x101B, 0x101C
WAIT_FRAMES = 0x1001
TEXT_Y = 0x101A
HIDDEN, PAGE_CLEAR = 0x1024, 0x1025
ECHO, ECHO_END = 0x1016, 0x1015
BG_IN, BG_OUT, BG_IN_ASYNC, BG_OUT_ASYNC = 0x1027, 0x1028, 0x1029, 0x102A
FIGURE_FIRST, FIGURE_LAST = 0x102B, 0x1036
EFFECT = 0x103A
TINTS = {0x103C: 10, 0x103D: 5, 0x103E: 0}              # the shift of each override's component
MORPH = 0x103F
AUDIO_FIRST, AUDIO_LAST = 0x1040, 0x1048
SERVICE, SERVICE_CREDITS, SERVICE_CULPRIT, SERVICE_NO_CLEAR_WAIT = 0x103B, 0x01, 0x04, 0x07
NAME_CHECKS = {0x20: 0, 0x21: 1, 0x22: 2}       # services that check an entered name, and their list
SUPPRESS = (0x1002, 0x1003)
DELAYS = {0x1004: 1, 0x1005: 2, 0x1006: 3, 0x1007: 4}   # frames more a glyph
CHOICE_LABELS = (0x678, 0x68F, 0x6A0, 0x6A1, 0x690)    # Ａ-Ｅ, source table $01:AC41


def punctuation_glyphs(root):
    """ROM glyph code of every punctuation token."""
    table = {k: int(v, 16) for k, v in json.loads((root / 'data/routes/ui-glyphs.json').read_text()).items()}
    return {token: table[char] for token, char in PUNCTUATION.items()}


def default_names(rom):
    """The two default names as glyph code lists (profile_source.names)."""
    import profile_source
    return profile_source.names(rom)


def preview(events, punctuation):
    """The tokens of a choice's preview: glyphs, names and line feeds."""
    out = []
    for event in events:
        token = event.get('token')
        if event['op'] == 'text':
            out += [('glyph', code) for code in event.get('glyph_codes', [])]
        elif token in punctuation:
            out.append(('glyph', punctuation[token]))
        elif token in (NAME_0, NAME_1):
            out.append(('name', token - NAME_0))
        elif token == LINE_FEED:
            out.append(('lf',))
    return out


def drawn(out):
    """Whether glyphs were drawn since the last wait, clear or choice."""
    for token in reversed(out):
        if token[0] in ('glyph', 'name'):
            return True
        if token[0] in ('para', 'wait', 'clear', 'choice'):
            return False
    return False


def culprit(events):
    """('culprit', list, branch) of a name entry: the check's list and the branch of the choice after it."""
    check = None
    for item in events:
        event = item['event']
        if event.get('token') == SERVICE and event['arguments'] and event['arguments'][0]['value'] in NAME_CHECKS:
            check = NAME_CHECKS[event['arguments'][0]['value']]
        elif event['op'] == 'choice':
            if check is None or all(o.get('preview') for o in event.get('options', [])):
                raise ValueError('The name entry is not followed by its check and branch')
            return ('culprit', check, event['selected_option'])
    raise ValueError('The name entry is not followed by its branch')


class _Traced(list):
    """A token list that keeps, in `origins`, the index of the route event each token came from."""
    def __init__(self):
        super().__init__()
        self.origins, self.at = [], None

    def append(self, item):
        super().append(item)
        self.origins.append(self.at)

    def __iadd__(self, items):
        items = list(items)
        super().__iadd__(items)
        self.origins += [self.at] * len(items)
        return self


def tokens(route, punctuation, origins=None):
    """The route's text tokens in order (see the module docstring). origins: a list that gets, per
    token, the index in route['events'] of the event it came from."""
    out, quote, suppress, hidden, echo, delay = _Traced(), 0, False, False, False, 0
    tint, skip_line_feed, skip_clear_wait = {}, False, False
    events = route['events']

    def following(index):
        """The event the source's look-ahead reads after `index`: past jumps, $1002 and the markers."""
        for item in events[index + 1:]:
            event = item['event']
            if event['op'] in ('jump', 'conditional_jump') or event.get('token') in (0x1002, ECHO, ECHO_END):
                continue
            return event
        return {}

    def wait(index):
        """A wait without a new line, or ('para',) before a $100E (which is then left out)."""
        nonlocal skip_line_feed
        following = next((e['event'] for e in events[index + 1:]
                          if e['event']['op'] not in ('jump', 'conditional_jump')), {})
        if following.get('op') == 'control' and following.get('token') == LINE_FEED:
            skip_line_feed = True
            return ('para',)
        return ('wait',)
    for index, item in enumerate(route['events']):
        event = item['event']
        out.at = index
        if echo or event.get('token') == ECHO:
            echo = event.get('token') != ECHO_END
            continue
        if 'working_write' in item:
            out.append(('working', *item['working_write']))
        if 'working_gate' in item:
            flag, selected = item['working_gate']
            out.append(('gate', selected, 2, flag))
        if event['op'] == 'choice':
            options = event.get('options', [])
            if options and all(o.get('preview') for o in options) and not hidden:
                out.append(('choice', event['selected_option'],
                            [(CHOICE_LABELS[o['option_index']], preview(o['preview'], punctuation)) for o in options]))
            elif item.get('automatic'):
                out.append(('answer', event['selected_option'], len(options)))
            continue
        if event['op'] == 'text':
            if not hidden:
                out += [('glyph', code) for code in event.get('glyph_codes', [])]
            continue
        if event['op'] != 'control':
            continue
        token = event['token']
        if token == HIDDEN:
            hidden = True
            continue
        if token == PAGE_CLEAR:
            if drawn(out) and not skip_clear_wait:
                out.append(('wait',))
            hidden = skip_clear_wait = False
            out.append(('clear',))
            continue
        if hidden:
            continue
        if NAME_0 <= token <= NAME_1 + 3:
            out.append(('name', token - NAME_0))
        elif token in punctuation:
            if token == 0x1059: quote &= ~1
            if token == 0x105A: quote &= ~2
            if token == 0x1060: quote |= 1
            if token == 0x1061: quote |= 2
            out.append(('glyph', punctuation[token]))
            ahead = following(index)
            if not suppress and not (ahead.get('op') == 'control' and ahead.get('token') == KEY_WAIT):
                if token == 0x1058:
                    out.append(('para',) if not quote else wait(index))
                elif not quote and token in (0x1059, 0x105C, 0x105D):
                    out.append(('para',))
                elif not quote and token == 0x105A:
                    out.append(wait(index))
            if token not in (0x105E, 0x105F):
                suppress = False
        elif token == LINE_FEED:
            if not skip_line_feed:
                out.append(('lf',))
            skip_line_feed = False
        elif token == KEY_WAIT:
            out.append(wait(index))
        elif token in SUPPRESS or token in DELAYS:
            suppress = suppress or token in SUPPRESS
            if DELAYS.get(token, 0) != delay:
                delay = DELAYS.get(token, 0)
                out.append(('delay', delay))
        elif token == TEXT_Y:
            out.append(('top', event['arguments'][0]['value'] & ~7))
        elif token == SYNCWAIT:
            out.append(('sync', event['arguments'][0]['value']))
        elif token == WAIT_FRAMES:
            out.append(('sync', max(1, round(event['arguments'][0]['value'] / 10))))
        elif token in (BG_IN, BG_IN_ASYNC):
            selector, picture = (a['value'] for a in event['arguments'][:2])
            out.append(('bg', picture, selector + (token == BG_IN_ASYNC), token == BG_IN,
                        event['source_ready_cursor']['lorom']))
        elif token in (BG_OUT, BG_OUT_ASYNC):
            out.append(('bg_out', event['arguments'][0]['value'], token == BG_OUT,
                        event['source_ready_cursor']['lorom']))
        elif token in TINTS:
            tint[TINTS[token]] = min(event['arguments'][0]['value'], 31)
        elif token == EFFECT:
            out.append(('effect', event['arguments'][0]['value']))
        elif token == MORPH:
            out.append(('morph', event['arguments'][0]['value'] & 31))
        elif AUDIO_FIRST <= token <= AUDIO_LAST:
            out.append(('audio', token, [a['value'] for a in event['arguments']]))
        elif token == SERVICE and event['arguments'] and event['arguments'][0]['value'] == SERVICE_NO_CLEAR_WAIT:
            skip_clear_wait = True
        elif token == SERVICE and event['arguments'] and event['arguments'][0]['value'] == SERVICE_CREDITS:
            out.append(('credits',))
        elif token == SERVICE and event['arguments'] and event['arguments'][0]['value'] == SERVICE_CULPRIT:
            out.append(culprit(route['events'][index + 1:]))
        elif FIGURE_FIRST <= token <= FIGURE_LAST:
            args = [a['value'] for a in event['arguments']]
            if tint and (token <= 0x1033 if token >= 0x1031 else token % 2 == 1):
                out.append(('tint', sum(v << k for k, v in tint.items()), sum(31 << k for k in tint)))
                tint = {}
            if token >= 0x1031:
                out.append(('figure', args[0] + (token - 0x1031) % 3 * 256, token <= 0x1033))
            else:
                out.append(('figure', args[1] + (token - 0x102B) // 2 * 256, token % 2 == 1))
    if origins is not None:
        origins[:] = out.origins
    return list(out)


class Way(NamedTuple):
    """One way through the route: its tokens from power-on. Its own begin at tokens[start]; before
    them it is ways()[parent], whose choice tokens[start - 1] it answers with alternative `option`
    (route.json's branches[branch]). A way that rejoins the route ends its own at tokens[merge]: from
    there its tokens are the route's (ways()[0]) from tokens[rejoin] on."""
    tokens: list
    parent: Optional[int] = None
    start: int = 0
    option: Optional[int] = None
    branch: Optional[int] = None
    merge: Optional[int] = None
    rejoin: Optional[int] = None


def ways(route, punctuation, left_out=None):
    """[Way]: the route, then every branch whose parent is one of them: those with an ending of their
    own, and those that rejoin the route (route.json's `merge`: the route's event they go on from).

    A branch at a choice the culprit's name entry answers (the source draws no alternatives there: the
    name's check picks one, and may go on to pick the next choices too; docs/branches.md) is left out with
    the branches under it unless prepared as an automatic choice (gg_route). Each is named in `left_out`,
    when a list is given, as (branch number, reason), so that a build can report what it does not carry."""
    out, numbers = [Way(tokens(route, punctuation))], {None: 0}
    for number, branch in enumerate(route.get('branches', [])):
        parent = branch.get('parent')
        if parent not in numbers:
            if left_out is not None:
                left_out.append((number, f'under branch {parent}, left out'))
            continue
        if branch.get('runtime_working'):
            # The MD-specific merge recipe is not a GG working_gate or an MSX instruction.
            raise ValueError('A branch rejoins the route with working flags of its own: '
                             f'{branch["choice"]}')
        before = branch_prefix(route, branch)
        head = tokens(dict(events=before), punctuation)
        whole = tokens(dict(events=before + branch['events']), punctuation)
        up = out[numbers[parent]]
        kinds = [token[0] for token in head]
        drawn = max((k for k, kind in enumerate(kinds) if kind == 'choice'), default=-1)
        if kinds[-1:] not in (['choice'], ['answer'], ['gate']) and 'culprit' in kinds[drawn + 1:]:
            if left_out is not None:
                left_out.append((number, "answered by the culprit's name entry"))
            continue
        if (not head or head[-1][0] not in ('choice', 'answer', 'gate') or len(head) <= up.start
                or whole[:len(head)] != head or up.tokens[:len(head)] != head):
            raise ValueError(f'A branch does not start at a text choice of its way: {branch["choice"]}')
        option = (branch['option'] if head[-1][0] == 'gate' else
                  [o['option_index'] for o in before[-1]['event']['options']].index(branch['option']))
        merge = rejoin = None
        if branch.get('merge'):
            # Its own tokens, then the route's from the merge: the tokens of both runs must agree there.
            rest = route['events'][branch['merge']['index']:]
            merge, rejoin = len(whole), len(tokens(dict(events=route['events'][:branch['merge']['index']]), punctuation))
            joined = tokens(dict(events=before + branch['events'] + rest), punctuation)
            if joined[:merge] != whole or joined[merge:] != out[0].tokens[rejoin:]:
                raise ValueError(f'A branch does not rejoin the route at a token: {branch["merge"]}')
            whole = joined
        out.append(Way(whole, numbers[parent], len(head), option, number, merge, rejoin))
        numbers[number] = len(out) - 1
    return out


def way_events(route, way):
    """The events a way's tokens come from: tokens(dict(events=...)) gives way.tokens, and their origins
    index these (the route's own for the route)."""
    if way.branch is None:
        return route['events']
    branch = route['branches'][way.branch]
    events = branch_prefix(route, branch) + branch['events']
    if branch.get('merge'):
        events = events + route['events'][branch['merge']['index']:]
    return events


def way_origins(route, way, punctuation):
    """(way_events(), the event each of the way's tokens comes from)."""
    events, origins = way_events(route, way), []
    if tokens(dict(events=events), punctuation, origins) != way.tokens:
        raise ValueError('A way\'s tokens and its events do not line up')
    return events, origins


SONG_STARTS = (0x1041, 0x1043, 0x1048)     # the audio tokens that start a song (gg_music.commands)


def songs_played(token_lists):
    """The logical sounds these ways start as songs (SONG_STARTS): the songs a port's build can reach.

    A plan narrowed by this (gg_music.rom_plan, msx_music.rom_plan) leaves out the songs that only a later
    play, or a way the port does not carry, would play: they would take room in its banks and need parts
    for its chip without ever sounding. The sounds the source starts as an effect but plays as a song (the
    table's `rom_bgm`: 12 and 29) are not among these, since nothing here reads the effects, so a plan
    keeps those whatever the ways play."""
    return {token[2][-1] for tokens in token_lists for token in tokens
            if token[0] == 'audio' and token[1] in SONG_STARTS and token[2]}


def load_ways(source, root, left_out=None):
    """ways() of a prepared source directory."""
    return ways(json.loads((source / 'route/route.json').read_text()), punctuation_glyphs(root), left_out)


def load(source, root):
    """tokens() of a prepared source directory."""
    route = json.loads((source / 'route/route.json').read_text())
    return tokens(route, punctuation_glyphs(root))


def shared_tails(route, ways, punctuation, token_lists=None):
    """[None or (partner, the partner's token, this way's token)] a way: where its code can jump into a
    way compiled before it instead of carrying the rest of the story again. From those two tokens on,
    both ways' tokens and the events they come from are the same, so the partner's code is the code this
    way needs; before them it keeps its own.

    The ports compiled the story once a way (2026-12-12): the Game Gear's text held 83 near-identical
    copies of it (1,272 KB), because only route.json's `merge` brought a way back into the route's code
    and 44 of its 82 ways have none - a way with an ending of its own still shares everything from where
    it meets a way that ends there too. The tails are the same whenever the events are, and the events
    give the pictures, the songs and the effects as well as the text, so what the partner carries from
    its token on is right for both.

    A way jumps no earlier than its own beginning, no earlier than the choices its own branches leave
    from (their BRANCH is in its code) and only into the part of the partner that the partner itself
    carries, so that the jump lands on compiled code. token_lists: the tokens to compare instead of the
    ways' own, for a caller that changed them after ways() (the Game Gear's with_tops); their origins
    are the ways' all the same, so each must be as long as its way's."""
    hashes, origins, spans, floor = [], [], [], {}
    carried = token_lists or [way.tokens for way in ways]
    if len(carried) != len(ways) or any(len(t) != len(w.tokens) for t, w in zip(carried, ways)):
        raise ValueError('The tokens to compare are not the ways\' own tokens, one for one')
    for way in ways:
        events, where = way_origins(route, way, punctuation)
        hashes.append([hashlib.blake2b(json.dumps(event, sort_keys=True).encode(),
                                       digest_size=8).digest() for event in events])
        origins.append(where)
    for number, way in enumerate(ways):
        if way.parent is not None:
            floor[way.parent] = max(floor.get(way.parent, 0), way.start)

    def token_of(number, event):
        """The way's first token of event `event` (its tokens' origins rise), or all of them."""
        where = origins[number]
        index = bisect.bisect_left(where, event)
        return index if index < len(where) else len(ways[number].tokens)

    out = []
    for number, way in enumerate(ways):
        end = way.merge if way.merge is not None else len(way.tokens)
        least = max(way.start, floor.get(number, 0))
        candidates = []
        if way.merge is not None:
            candidates.append((way.merge, 0, way.rejoin))
        for partner in range(number):
            mine, theirs = hashes[number], hashes[partner]
            shared = 0
            while (shared < min(len(mine), len(theirs))
                   and mine[len(mine) - 1 - shared] == theirs[len(theirs) - 1 - shared]):
                shared += 1
            # The first event of the shared tail that both ways can jump at: a later one when this way
            # must still carry the choice a branch of its own leaves from, or when the partner does not
            # carry that far itself.
            for event in range(len(mine) - shared, len(mine)):
                at, theirs_at = token_of(number, event), token_of(partner, event + len(theirs) - len(mine))
                if at >= end:
                    break
                if at >= least and spans[partner][0] <= theirs_at < spans[partner][1]:
                    candidates.append((at, partner, theirs_at))
                    break
        pick = None
        for at, partner, theirs_at in sorted(candidates):
            if carried[number][at:] == carried[partner][theirs_at:]:
                pick = (partner, theirs_at, at)
                break
        spans.append((way.start, pick[2] if pick else end))
        out.append(pick)
    return out
