"""The screen shakes (picture effects $21, $34, $3F and $4F): the source's own tables.

The handler of each shake walks a table of 16-bit pairs one frame apart and writes the pair to the
scroll of BG1 and BG2 - the picture and the people - so the text on BG3 stands still. `$3F` (the
earthquake, the one the fifth later-play way uses) is the plainest of them: `$03:8A0A` reads the
pair at `$03:8D12,X`, puts the first word into BG1's and BG2's horizontal scroll and the second into
their vertical, waits a frame and steps X by four; a pair whose first word is exactly `$8000` sends
X back to 0, so the table repeats until `$103A 0` cancels the effect.

The scroll shadows the handler writes are the direct page the VBlank writer reads ($00:82FA, with
the direct page at $0300): $035D/$035E to BG1HOFS, $035F/$0360 to BG1VOFS, $0361/$0362 to BG2HOFS
and $0363/$0364 to BG2VOFS.

Nothing here is a measurement: the table, its stride, its sentinel and the four shadows all come out
of the ROM, and the reader stops if the handler is not the code it expects. The Mega Drive has one
plane for the picture (the people are burned into it), so it scrolls plane B by the same pair and
leaves plane A - the text - alone (main.c, PORT_SHAKE).
"""
# The handlers, and where each one reads its pair: the `LDA long,X` that fetches the first word.
EFFECTS = {
    0x3F: dict(table_at=(0x03, 0x8A2F), second_at=(0x03, 0x8A45), sentinel_at=(0x03, 0x8A33),
               repeats=True,
               shadows=((0x03, 0x8A3F), (0x03, 0x8A42), (0x03, 0x8A49), (0x03, 0x8A4C))),
}
STRIDE = 4                      # two 16-bit words a frame ($03:8A4F-$03:8A52: four INX)
SENTINEL = 0x8000               # a first word of exactly this sends the table back to its start
LIMIT = 256                     # entries to read before the table is taken to be broken
RANGE = 64                      # a shake this far from the middle is not a shake
# The scroll shadows, as the VBlank writer at $00:82FA reads them (direct page $0300).
BG1_H, BG1_V, BG2_H, BG2_V = 0x035D, 0x035F, 0x0361, 0x0363


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def long_operand(rom, at, opcode):
    """The 24-bit operand of the instruction at `at`, which must have this opcode."""
    offset = lorom(*at)
    if rom[offset] != opcode:
        raise ValueError(f'The shake\'s code at ${at[0]:02X}:{at[1]:04X} is not ${opcode:02X}')
    return rom[offset + 1] | rom[offset + 2] << 8 | rom[offset + 3] << 16


def word_operand(rom, at, opcode):
    """The 16-bit operand of the instruction at `at`, which must have this opcode."""
    offset = lorom(*at)
    if rom[offset] != opcode:
        raise ValueError(f'The shake\'s code at ${at[0]:02X}:{at[1]:04X} is not ${opcode:02X}')
    return rom[offset + 1] | rom[offset + 2] << 8


def signed(word):
    return word - 0x10000 if word > 0x7FFF else word


def table(rom, effect):
    """The shake's pairs, in the order the source walks them."""
    spec = EFFECTS[effect]
    address = long_operand(rom, spec['table_at'], 0xBF)          # LDA long,X
    if long_operand(rom, spec['second_at'], 0xBF) != address + 2:
        raise ValueError(f'Picture effect ${effect:02X} does not take its second word from the pair')
    if word_operand(rom, spec['sentinel_at'], 0xC9) != SENTINEL:  # CMP #$8000
        raise ValueError(f'Picture effect ${effect:02X} does not end its table with ${SENTINEL:04X}')
    # The four scroll shadows the pair goes to: the picture and the people, across and down.
    shadows = tuple(word_operand(rom, at, 0x8D) for at in spec['shadows'])   # STA abs
    if shadows != (BG1_H, BG2_H, BG1_V, BG2_V):
        raise ValueError(f'Picture effect ${effect:02X} writes other scrolls than BG1 and BG2: '
                         + ', '.join(f'${s:04X}' for s in shadows))
    at = lorom(address >> 16, address & 0xFFFF)
    pairs = []
    while True:
        if len(pairs) == LIMIT:
            raise ValueError(f'The table of picture effect ${effect:02X} does not end')
        across = rom[at] | rom[at + 1] << 8
        if across == SENTINEL:
            break
        down = rom[at + 2] | rom[at + 3] << 8
        across, down = signed(across), signed(down)
        if not -RANGE <= across <= RANGE or not -RANGE <= down <= RANGE:
            raise ValueError(f'Picture effect ${effect:02X} shakes by ({across}, {down})')
        pairs.append((across, down))
        at += STRIDE
    if not pairs:
        raise ValueError(f'Picture effect ${effect:02X} has no step')
    return dict(address=f'${address >> 16:02X}:{address & 0xFFFF:04X}',
                repeats=spec['repeats'], steps=[list(pair) for pair in pairs])


def used(events):
    """The shakes a route's events run, in the order they first appear."""
    out = []
    for event in (item['event'] for item in events):
        if (event.get('token') == 0x103A and event.get('arguments')
                and event['arguments'][0]['value'] in EFFECTS
                and event['arguments'][0]['value'] not in out):
            out.append(event['arguments'][0]['value'])
    return out


def extract(rom, effects):
    """The tables of these picture effects, by effect id."""
    return {str(effect): table(rom, effect) for effect in sorted(effects)}
