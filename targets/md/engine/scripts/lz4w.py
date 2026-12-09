"""SGDK's LZ4W format (vendor/sgdk/tools/lz4w, unpacked by lz4w_unpack in libmd's tools_a.s).

The data is a run of 16-bit words. Each segment starts with a big-endian word LLLL MMMM OOOOOOOO:
L literal words follow (0-15); then, with M > 0, M + 1 words are copied from O + 1 words back
(2-16 words, 1-256 back), and with M = 0 and O > 0 a long match follows: O + 2 words (3-257) from
((-V) & 0x7FFF) + 1 words back, V the next word. Bit 15 of V marks a source in ROM before the
data, which this packer never makes. A segment of zeros ends the data; the word after it holds a
last odd byte (0x80 and the byte) or zero. A copy may overlap the words it writes (a run).

The packer is a Python transcription of the SGDK tool's way (the best match at each word, then the
cheapest of match and literal backwards from the end), written for blocks of a few KB: it looks for
matches among the latest occurrences of a word only, and a run always tries the word before.
"""

LITERAL_MAX = 15
SHORT_MAX = 16                  # M + 1
SHORT_OFFSET_MAX = 256          # O + 1
LONG_MIN, LONG_MAX = 3, 257     # O + 2 (a long match of 2 words is never cheaper than a short one)
LONG_OFFSET_MAX = 0x4000        # ((-V) & 0x3FFF) + 1 keeps bit 14 clear; the tool's limit
CANDIDATES = 48                 # latest occurrences of a word searched for a match


def _match_at(words, i, latest):
    """(length, offset) of the best match for words[i:], or None."""
    limit = min(LONG_MAX, len(words) - i)
    best_saved, best = 0, None
    for j in reversed(latest.get(words[i], ())[-CANDIDATES:]):
        offset = i - j
        if offset > LONG_OFFSET_MAX: break
        length = 1
        while length < limit and words[j + length] == words[i + length]: length += 1
        if offset <= SHORT_OFFSET_MAX and length <= SHORT_MAX:
            saved = length - 1                     # one header word for the whole match
        elif length >= LONG_MIN:
            saved = length - 2                     # a header word and V
        else:
            continue
        if saved > best_saved:
            best_saved, best = saved, (length, offset)
            if length == limit: break               # no offset gives more
    return best


def pack(data):
    """The LZ4W stream of data (bytes)."""
    words = [data[k:k + 2] for k in range(0, len(data) - 1, 2)]
    n = len(words)
    latest, matches = {}, [None] * n
    for i in range(n):
        if i: matches[i] = _match_at(words, i, latest)
        latest.setdefault(words[i], []).append(i)
    # Backwards: the cheaper of a literal word and the match at each word (in words of output).
    cost = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        literal = cost[i + 1] + 1
        m = matches[i]
        if m is not None:
            length, offset = m
            here = (1 if offset <= SHORT_OFFSET_MAX and length <= SHORT_MAX else 2) + cost[i + length]
            if here <= literal:
                cost[i] = here
                continue
        matches[i] = None
        cost[i] = literal
    out = bytearray()
    literal = []

    def segment(match):
        nonlocal literal
        while len(literal) > LITERAL_MAX:
            out.extend((LITERAL_MAX << 4, 0))
            out.extend(b''.join(literal[:LITERAL_MAX]))
            literal = literal[LITERAL_MAX:]
        count = len(literal)
        if match is None:
            out.extend((count << 4, 0))
            out.extend(b''.join(literal))
        else:
            length, offset = match
            if offset <= SHORT_OFFSET_MAX and length <= SHORT_MAX:
                out.extend((count << 4 | (length - 1), offset - 1))
                out.extend(b''.join(literal))
            else:
                out.extend((count << 4, length - 2))
                out.extend(b''.join(literal))
                v = -(offset - 1) & 0x7FFF
                out.extend((v >> 8, v & 0xFF))
        literal = []

    i = 0
    while i < n:
        if matches[i] is not None:
            segment(matches[i])
            i += matches[i][0]
        else:
            literal.append(words[i])
            i += 1
    if literal: segment(None)
    out.extend((0, 0))                              # the end
    out.extend((0x80, data[-1]) if len(data) & 1 else (0, 0))
    return bytes(out)


def unpack(stream):
    """The data of an LZ4W stream, as lz4w_unpack writes it."""
    out = bytearray()
    at = 0
    while True:
        head, offset = stream[at], stream[at + 1]
        at += 2
        literals, length = head >> 4, head & 15
        if not literals and not length and not offset: break
        out += stream[at:at + 2 * literals]
        at += 2 * literals
        if length:
            length += 1
            offset += 1
        elif offset:
            v = stream[at] << 8 | stream[at + 1]
            at += 2
            if v & 0x8000: raise ValueError('A match from ROM before the data')
            length, offset = offset + 2, ((-v) & 0x7FFF) + 1
        for _ in range(length):
            start = len(out) - 2 * offset
            if start < 0: raise ValueError('A match before the start of the data')
            out += out[start:start + 2]
    if stream[at] & 0x80: out.append(stream[at + 1])
    return bytes(out)
