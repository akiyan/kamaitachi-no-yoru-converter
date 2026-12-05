"""The white flashes (picture effect $40): the source's own numbers.

`$03:8F9B` waits a random while, whitens the screen for a single frame, puts the colours back and
waits again, until `$103A 0` cancels it. Everything the port needs is in that handler: the source's
random ($03:BAB1) masked and offset, the colour it writes, and the run of colours it writes it over
(`$03:BCB2` fills a byte count, so the count here is half of it) - which is the same run the
whiteouts take, leaving the text's colours alone.

Nothing here is a measurement: the reader checks the handler is the code it expects and stops if it
is not, so a flash somewhere else in the story is read from the same place (main.c, PORT_FLASHES).
"""
EFFECTS = {
    0x40: dict(random_at=(0x03, 0x8FB0), mask_at=(0x03, 0x8FB4), add_at=(0x03, 0x8FB8),
               colour_at=(0x03, 0x8FDA), first_at=(0x03, 0x8FD4), bytes_at=(0x03, 0x8FD7),
               fill_at=(0x03, 0x8FE0), wait_at=(0x03, 0x8FCA)),
}
RANDOM = 0x03BAB1               # the source's random ($03:BAB1), which the wait is drawn from
FILL = 0x03BCB2                 # fills Y bytes of the palette shadow with A
WAIT_FRAME = 0x03BE7C           # waits one frame: the flash is on the screen for just the one
PALETTE = 0x0100                # the palette shadow the VBlank writer sends to CGRAM
LIMIT = 0x100                   # colours: a fill longer than the palette is not this handler


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def operand(rom, at, opcode, size):
    """The operand of the instruction at `at`, which must have this opcode."""
    offset = lorom(*at)
    if rom[offset] != opcode:
        raise ValueError(f'The flashes\' code at ${at[0]:02X}:{at[1]:04X} is not ${opcode:02X}')
    return sum(rom[offset + 1 + i] << (8 * i) for i in range(size))


def numbers(rom, effect):
    """The wait, the colour and the run of colours of one flashing effect."""
    spec = EFFECTS[effect]
    if operand(rom, spec['random_at'], 0x22, 3) != RANDOM:          # JSL the source's random
        raise ValueError(f'Picture effect ${effect:02X} does not draw its wait from $03:BAB1')
    if operand(rom, spec['fill_at'], 0x22, 3) != FILL:              # JSL the palette fill
        raise ValueError(f'Picture effect ${effect:02X} does not fill the palette with $03:BCB2')
    if operand(rom, spec['wait_at'], 0x22, 3) != WAIT_FRAME:        # JSL wait one frame
        raise ValueError(f'Picture effect ${effect:02X} does not hold its flash for one frame')
    mask = operand(rom, spec['mask_at'], 0x29, 2)                   # AND #$003F
    add = operand(rom, spec['add_at'], 0x69, 2)                     # ADC #$0008
    colour = operand(rom, spec['colour_at'], 0xA9, 2)               # LDA #$7FFF
    first = operand(rom, spec['first_at'], 0xA2, 2)                 # LDX #$0110
    count = operand(rom, spec['bytes_at'], 0xA0, 2)                 # LDY #$00F0, a byte count
    if first < PALETTE or (first - PALETTE) & 1:
        raise ValueError(f'Picture effect ${effect:02X} fills ${first:04X}, not a colour of the palette')
    first = (first - PALETTE) // 2
    if count & 1 or not 0 < count // 2 <= LIMIT - first:
        raise ValueError(f'Picture effect ${effect:02X} fills {count} bytes from colour {first}')
    return dict(mask=mask, add=add, colour=colour, first=first, colours=count // 2)


def used(events):
    """The flashing effects a route's events run, in the order they first appear."""
    out = []
    for event in (item['event'] for item in events):
        if (event.get('token') == 0x103A and event.get('arguments')
                and event['arguments'][0]['value'] in EFFECTS
                and event['arguments'][0]['value'] not in out):
            out.append(event['arguments'][0]['value'])
    return out


def extract(rom, effects):
    """The numbers of these flashing effects, by effect id."""
    return {str(effect): numbers(rom, effect) for effect in sorted(effects)}
