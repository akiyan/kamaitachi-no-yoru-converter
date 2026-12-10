"""The steps the source's background fades take ($01:8030), for the speeds a way names past its table.

`$1026`, `$1028`, `$1029` and `$102A` name a step by its index in the table at `$01:8030`, whose 128
entries are floor(32768/(1+6*(127-index))) - the formula the runtime works the step out with
(main.c `configureSourceFade`). A way may name an index past the table: `$0C:F00C`'s B fades out
with `$1028 227` ($0C:F0A8) and `$1029 127` reads one word past it, where the source finds whatever
lies there and uses it as the step all the same (6,656 and 16,416; the table's own fastest two are
4,681 and 32,768). So the port carries those words as the source holds them, instead of a formula
that only describes the table.
"""
TABLE = (0x01, 0x8030)             # 128 words, the step each speed fades by
ENTRIES = 128
FADES = (0x1026, 0x1028, 0x1029, 0x102A)


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def word(rom, bank, address):
    at = lorom(bank, address)
    return rom[at] | rom[at + 1] << 8


def index_of(token, value):
    """The table index a fade command reads: `$1029` steps one past the speed it names."""
    return value + 1 if token == 0x1029 else value


def used(events):
    """The table indices a route's events name past the table's own 128."""
    out = set()
    for event in (item['event'] for item in events):
        if event.get('token') in FADES and event.get('arguments'):
            index = index_of(event['token'], event['arguments'][0]['value'])
            if index >= ENTRIES:
                out.add(index)
    return out


def extract(rom, indices):
    """[[index, the word the source reads there], ...], in index order."""
    return [[index, word(rom, TABLE[0], TABLE[1] + 2 * index)] for index in sorted(indices)]

