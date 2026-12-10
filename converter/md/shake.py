"""The screen shakes (picture effects $21, $34, $3F and $4F): the source's own tables.

The handler of each shake walks a table of 16-bit pairs one frame apart and writes the pair to the
scroll of BG1 and BG2 - the picture and the people - so the text on BG3 stands still. `$3F` (the
earthquake, the one the fifth later-play way uses) is the plainest of them: `$03:8A0A` reads the
pair at `$03:8D12,X`, puts the first word into BG1's and BG2's horizontal scroll and the second into
their vertical, waits a frame and steps X by four; a pair whose first word is exactly `$8000` sends
X back to 0, so the table repeats until `$103A 0` cancels the effect. `$34` ($03:8A82) walks that
same table once and ends at the sentinel instead (`repeats` is false), which is a single tremor of
41 frames that nothing has to cancel.

The scroll shadows the handler writes are the direct page the VBlank writer reads ($00:82FA, with
the direct page at $0300): $035D/$035E to BG1HOFS, $035F/$0360 to BG1VOFS, $0361/$0362 to BG2HOFS
and $0363/$0364 to BG2VOFS.

Nothing here is a measurement: the table, its stride, its sentinel and the four shadows all come out
of the ROM, and the reader stops if the handler is not the code it expects. The Mega Drive has one
plane for the picture (the people are burned into it), so it scrolls plane B by the same pair and
leaves plane A - the text - alone (main.c, PORT_SHAKE).
"""
# The handlers, and where each one reads its pair: the `LDA long,X` that fetches the first word.
# `writes` names the scroll shadows the handler stores into, in the order its code does: the
# earthquake moves the picture and the people together, while the car moves only BG1 and the fine
# shake only BG2. `long_at` marks a table that has a second part (the car's long runs), with the
# `CPX #offset` that tells the two apart, the first count of short passes before a long run and the
# mask and addend of the random count after it.
EFFECTS = {
    0x21: dict(table_at=(0x03, 0x8B2C), second_at=(0x03, 0x8B5E), sentinel_at=(0x03, 0x8B30),
               repeats=True, writes=('BG1_H', 'BG1_V'),
               shadows=((0x03, 0x8B5B), (0x03, 0x8B62)),
               long_at=(0x03, 0x8B35), passes_at=(0x03, 0x8B1C),
               mask_at=(0x03, 0x8B43), add_at=(0x03, 0x8B46),
               wind_at=(0x03, 0x8B09)),
    # $34 ($03:8A82) walks the earthquake's own table ($03:8D12), the picture alone and **once**:
    # its sentinel ends the effect ($03:8AED cleans up) instead of sending X back to 0, so the
    # source shakes for the table's 41 frames and stops. The handler registers a worker and returns,
    # so the text goes on while it shakes and no $103A 0 is needed (the lab's observation: 2 frames
    # of the mailbox, no VRAM or CGRAM of its own; decoder/docs/scenario_presentation_runtime_v000.md).
    0x34: dict(table_at=(0x03, 0x8AA7), second_at=(0x03, 0x8AB3), sentinel_at=(0x03, 0x8AAB),
               repeats=False, writes=('BG1_H', 'BG1_V'),
               shadows=((0x03, 0x8AB0), (0x03, 0x8AB7))),
    0x3F: dict(table_at=(0x03, 0x8A2F), second_at=(0x03, 0x8A45), sentinel_at=(0x03, 0x8A33),
               repeats=True, writes=('BG1_H', 'BG2_H', 'BG1_V', 'BG2_V'),
               shadows=((0x03, 0x8A3F), (0x03, 0x8A42), (0x03, 0x8A49), (0x03, 0x8A4C))),
    0x4F: dict(table_at=(0x03, 0x8C52), second_at=(0x03, 0x8C68), sentinel_at=(0x03, 0x8C56),
               repeats=True, writes=('BG2_H', 'BG2_V'),
               shadows=((0x03, 0x8C65), (0x03, 0x8C6C)),
               wind_at=(0x03, 0x8BFF), wind_clear_at=(0x03, 0x8CB0)),
}
# `wind_at` is the `LDA #number` of a handler that turns the snow while it shakes (the number goes
# into $5D42, snow_wind), and `wind_clear_at` the `STZ $5D42` of one whose end turns it back.
# $33 ($03:8BA3) is the tail of the car's own handler: it raises the flag ($24AA) that the loop of
# $21 and of $4F reads every pass, so the shake stops at the end of its next frame.
STOP = 0x33
STRIDE = 4                      # two 16-bit words a frame ($03:8A4F-$03:8A52: four INX)
SENTINEL = 0x8000               # a first word of exactly this sends the table back to its start
LIMIT = 256                     # entries to read before the table is taken to be broken
RANGE = 64                      # a shake this far from the middle is not a shake
# The scroll shadows, as the VBlank writer at $00:82FA reads them (direct page $0300).
BG1_H, BG1_V, BG2_H, BG2_V = 0x035D, 0x035F, 0x0361, 0x0363
WIND = 0x5D42                   # which table the snow's wind follows (converter/common/snow_wind.py)
SHADOWS = dict(BG1_H=BG1_H, BG1_V=BG1_V, BG2_H=BG2_H, BG2_V=BG2_V)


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
    # The scroll shadows the pair goes to, the picture and the people, across and down: which of
    # them this shake moves is the handler's own, so the names the entry carries are what is checked.
    shadows = tuple(word_operand(rom, at, 0x8D) for at in spec['shadows'])   # STA abs
    wanted = tuple(SHADOWS[name] for name in spec['writes'])
    if shadows != wanted:
        raise ValueError(f'Picture effect ${effect:02X} writes other scrolls than '
                         + ', '.join(spec['writes']) + ': '
                         + ', '.join(f'${s:04X}' for s in shadows))
    at = lorom(address >> 16, address & 0xFFFF)

    def part(offset):
        """The pairs from this byte offset up to the word $8000 that ends them."""
        pairs, cursor = [], at + offset
        while True:
            if len(pairs) == LIMIT:
                raise ValueError(f'The table of picture effect ${effect:02X} does not end')
            across = rom[cursor] | rom[cursor + 1] << 8
            if across == SENTINEL:
                break
            down = rom[cursor + 2] | rom[cursor + 3] << 8
            across, down = signed(across), signed(down)
            if not -RANGE <= across <= RANGE or not -RANGE <= down <= RANGE:
                raise ValueError(f'Picture effect ${effect:02X} shakes by ({across}, {down})')
            pairs.append((across, down))
            cursor += STRIDE
        if not pairs:
            raise ValueError(f'Picture effect ${effect:02X} has no step at {offset}')
        return [list(pair) for pair in pairs]

    steps = part(0)
    out = dict(address=f'${address >> 16:02X}:{address & 0xFFFF:04X}',
               repeats=spec['repeats'], steps=steps)
    if 'wind_at' in spec:
        # The shake writes the snow's wind too ($5D42, snow_wind.py): the number it chooses while it
        # shakes, and the one its end leaves, which is the forest's own where its exit clears it.
        out['wind'] = word_operand(rom, spec['wind_at'], 0xA9)            # LDA #number
        if 'wind_clear_at' in spec:
            at = lorom(*spec['wind_clear_at'])
            if rom[at] != 0x9C or (rom[at + 1] | rom[at + 2] << 8) != WIND:
                raise ValueError(f'The end of picture effect ${effect:02X} does not clear the wind')
            out['wind_after'] = 0
    if 'long_at' in spec:
        # The car's table holds a short shake and a long one. The sentinel of the short part sends
        # the handler back to its start, and every `passes + 1`th time to the long part instead
        # ($03:8B35-$03:8B4F): the count is 4 at the start and (random & mask) + add after each long
        # run, which is how the long runs come at no fixed interval. The long part's own sentinel
        # always goes back to the short one, since its offset is past the one the CPX names.
        offset = word_operand(rom, spec['long_at'], 0xE0)                     # CPX #offset
        if offset != STRIDE * len(steps) + 2:
            raise ValueError(f'Picture effect ${effect:02X} does not keep its long shake right after '
                             f'the short one: {offset} after {STRIDE * len(steps) + 2}')
        out.update(long_steps=part(offset),
                   passes=word_operand(rom, spec['passes_at'], 0xA9),         # LDA #passes
                   interval_mask=word_operand(rom, spec['mask_at'], 0x29),    # AND #mask
                   interval_add=word_operand(rom, spec['add_at'], 0x69))      # ADC #add
    return out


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
