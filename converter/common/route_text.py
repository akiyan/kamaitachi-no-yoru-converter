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
- ('wait',): wait without a new line ($100D, 。 inside quotes, 』 outside).
- ('clear',): page clear ($1025). It does not wait by itself.
- ('sync', n): n x 10 frames ($1000 SYNCWAIT).

Hidden blocks ($1024 up to the next $1025: chapter titles the source keeps for
the bookmarks) are left out. A $1002 / $1003 before a punctuation token keeps
that token from waiting.
"""
import json
from pathlib import Path

PUNCTUATION = dict(zip(range(0x1058, 0x1062), '。」』、！？！？「『'))
SYNCWAIT, LINE_FEED, KEY_WAIT, NAME_0, NAME_1 = 0x1000, 0x100E, 0x100D, 0x101B, 0x101C
HIDDEN, PAGE_CLEAR = 0x1024, 0x1025
SUPPRESS = (0x1002, 0x1003)
DEFAULT_NAMES = 0x01AC6D            # protagonist, $FFFF, heroine, $FFFF ($01:DD3C copies them)


def punctuation_glyphs(root):
    """ROM glyph code of every punctuation token."""
    table = {k: int(v, 16) for k, v in json.loads((root / 'data/routes/ui-glyphs.json').read_text()).items()}
    return {token: table[char] for token, char in PUNCTUATION.items()}


def default_names(rom):
    """The two default names as glyph code lists."""
    offset = (DEFAULT_NAMES >> 16 & 0x7F) * 0x8000 + (DEFAULT_NAMES & 0x7FFF)
    names, current = [], []
    while len(names) < 2:
        value = int.from_bytes(rom[offset:offset + 2], 'little')
        offset += 2
        if value == 0xFFFF:
            names.append(current)
            current = []
        else:
            current.append(value)
    if not all(1 <= len(n) <= 6 for n in names):
        raise ValueError('Unexpected default names')
    return names


def tokens(route, punctuation):
    """The route's text tokens in order (see the module docstring)."""
    out, quote, suppress, hidden = [], 0, False, False
    for item in route['events']:
        event = item['event']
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
            hidden = False
            out.append(('clear',))
            continue
        if hidden:
            continue
        if token in (NAME_0, NAME_1):
            out.append(('name', token - NAME_0))
        elif token in punctuation:
            if token == 0x1059: quote &= ~1
            if token == 0x105A: quote &= ~2
            if token == 0x1060: quote |= 1
            if token == 0x1061: quote |= 2
            out.append(('glyph', punctuation[token]))
            if not suppress:
                if token == 0x1058:
                    out.append(('para',) if not quote else ('wait',))
                elif not quote and token in (0x1059, 0x105C, 0x105D):
                    out.append(('para',))
                elif not quote and token == 0x105A:
                    out.append(('wait',))
            if token not in (0x105E, 0x105F):
                suppress = False
        elif token == LINE_FEED:
            out.append(('lf',))
        elif token == KEY_WAIT:
            out.append(('wait',))
        elif token in SUPPRESS:
            suppress = True
        elif token == SYNCWAIT:
            out.append(('sync', event['arguments'][0]['value']))
    return out


def load(source, root):
    """tokens() of a prepared source directory."""
    route = json.loads((source / 'route/route.json').read_text())
    return tokens(route, punctuation_glyphs(root))
