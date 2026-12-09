"""The white flashes (picture effects $40 and $31): the source's own numbers.

`$03:8F9B` waits a random while, whitens the screen for a single frame, puts the colours back and
waits again, until `$103A 0` cancels it. Everything the port needs is in that handler: the source's
random ($03:BAB1) masked and offset, the colour it writes, and the run of colours it writes it over
(`$03:BCB2` fills a byte count, so the count here is half of it) - which is the same run the
whiteouts take, leaving the text's colours alone.

Nothing here is a measurement: the reader checks the handler is the code it expects and stops if it
is not, so a flash somewhere else in the story is read from the same place (main.c, PORT_FLASHES).
"""
EFFECTS = {
    0x40: dict(kind='random', random_at=(0x03, 0x8FB0), mask_at=(0x03, 0x8FB4), add_at=(0x03, 0x8FB8),
               colour_at=(0x03, 0x8FDA), first_at=(0x03, 0x8FD4), bytes_at=(0x03, 0x8FD7),
               fill_at=(0x03, 0x8FE0), wait_at=(0x03, 0x8FCA)),
    # $31 ($03:8EFF) strobes instead: it fills the same run of colours with its dark colour, keeps that
    # as what it puts back ($03:C02E saves the shadow it has just filled), and then walks a table of
    # frame counts - the picture's colours for one, the white for the next - restarting the table at
    # its zero, until $103A 0. The counts are the ROM's, so the rhythm is not a measurement either.
    0x31: dict(kind='table', dark_at=(0x03, 0x8F16), dark_fill_at=(0x03, 0x8F1C), save_at=(0x03, 0x8F26),
               table_at=(0x03, 0x8F2D), frames_at=(0x03, 0x8F38), white_at=(0x03, 0x8F3C),
               restore_at=(0x03, 0x8F4D), colour_at=(0x03, 0x8FDA), first_at=(0x03, 0x8FD4),
               bytes_at=(0x03, 0x8FD7), fill_at=(0x03, 0x8FE0)),
}
RANDOM = 0x03BAB1               # the source's random ($03:BAB1), which the wait is drawn from
FILL = 0x03BCB2                 # fills Y bytes of the palette shadow with A
WAIT_FRAME = 0x03BE7C           # waits one frame: the flash is on the screen for just the one
WAIT_FRAMES = 0x03BEBC          # waits A frames: how long $31 holds each state
SAVE = 0x03C02E                 # saves the palette shadow, which is what the restore puts back
RESTORE = 0x03C04C              # puts that back
WHITE = 0x8FD4                  # the subroutine that writes the white ($31 shares $40's)
STEPS = 128                     # a table longer than this is not this handler's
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


def table(rom, spec, effect):
    """$31's frame counts, in pairs (the picture's colours, then the white), up to the zero."""
    at = operand(rom, spec['table_at'], 0xBF, 3)                    # LDA $038F54,X
    counts = []
    while True:
        byte = rom[lorom(at >> 16, at & 0xFFFF) + len(counts)]
        if not byte:
            break
        if len(counts) >= STEPS:
            raise ValueError(f'Picture effect ${effect:02X}: no end within {STEPS} counts')
        counts.append(byte)
    if not counts or len(counts) % 2:
        raise ValueError(f'Picture effect ${effect:02X} walks {len(counts)} counts, not pairs')
    return [counts[i:i + 2] for i in range(0, len(counts), 2)]


def numbers(rom, effect):
    """The wait, the colour and the run of colours of one flashing effect."""
    spec = EFFECTS[effect]
    if spec['kind'] == 'table':
        if operand(rom, spec['dark_fill_at'], 0x22, 3) != FILL:     # JSL the palette fill
            raise ValueError(f'Picture effect ${effect:02X} does not fill the palette with $03:BCB2')
        if operand(rom, spec['save_at'], 0x22, 3) != SAVE:          # JSL save the shadow it filled
            raise ValueError(f'Picture effect ${effect:02X} does not keep the colours it filled')
        if operand(rom, spec['frames_at'], 0x22, 3) != WAIT_FRAMES:  # JSL wait A frames
            raise ValueError(f'Picture effect ${effect:02X} does not hold each state for its count')
        if operand(rom, spec['white_at'], 0x20, 2) != WHITE:        # JSR the white write
            raise ValueError(f'Picture effect ${effect:02X} does not write $40\'s white')
        if operand(rom, spec['restore_at'], 0x22, 3) != RESTORE:    # JSL put the colours back
            raise ValueError(f'Picture effect ${effect:02X} does not put the colours back')
        dark = operand(rom, spec['dark_at'], 0xA9, 2)               # LDA #$0000
        steps = table(rom, spec, effect)
    else:
        if operand(rom, spec['random_at'], 0x22, 3) != RANDOM:      # JSL the source's random
            raise ValueError(f'Picture effect ${effect:02X} does not draw its wait from $03:BAB1')
        if operand(rom, spec['wait_at'], 0x22, 3) != WAIT_FRAME:    # JSL wait one frame
            raise ValueError(f'Picture effect ${effect:02X} does not hold its flash for one frame')
        dark, steps = None, None
    if operand(rom, spec['fill_at'], 0x22, 3) != FILL:              # JSL the palette fill
        raise ValueError(f'Picture effect ${effect:02X} does not fill the palette with $03:BCB2')
    mask = operand(rom, spec['mask_at'], 0x29, 2) if spec['kind'] == 'random' else None
    add = operand(rom, spec['add_at'], 0x69, 2) if spec['kind'] == 'random' else None
    colour = operand(rom, spec['colour_at'], 0xA9, 2)               # LDA #$7FFF
    first = operand(rom, spec['first_at'], 0xA2, 2)                 # LDX #$0110
    count = operand(rom, spec['bytes_at'], 0xA0, 2)                 # LDY #$00F0, a byte count
    if first < PALETTE or (first - PALETTE) & 1:
        raise ValueError(f'Picture effect ${effect:02X} fills ${first:04X}, not a colour of the palette')
    first = (first - PALETTE) // 2
    if count & 1 or not 0 < count // 2 <= LIMIT - first:
        raise ValueError(f'Picture effect ${effect:02X} fills {count} bytes from colour {first}')
    out = dict(kind=spec['kind'], colour=colour, first=first, colours=count // 2)
    if spec['kind'] == 'table':
        return dict(out, dark=dark, steps=steps)
    return dict(out, mask=mask, add=add)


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
