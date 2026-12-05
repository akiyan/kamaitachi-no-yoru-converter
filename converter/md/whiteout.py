"""The whiteouts (picture effects $15 and $16): the source's own numbers, read from its handlers.

Both wash the picture out towards one colour and bring it back through the same pair of ramps.
`$03:C7DC` starts an accumulator at 0 and adds its step every frame, blending that far of $10000
towards the colour, until the add carries - and then commits the full colour; `$03:C883` starts the
accumulator at $FFFF and takes its step away every frame until the subtract borrows. `$16`
($03:C14E) steps $4000 out and $6000 back, which is four frames out and two back; `$15` ($03:C108)
steps $0800, waits 180 frames on the white ($03:BEBC waits A frames) and steps $0400 back, which is
32, 180 and 64. Both fill the first 120 of the 256 colours with $739C (28, 28, 28 of 31) - the fill
takes a byte count, $F0 - so the figures and the text, whose colours are above those, are left on
the white.

Nothing here is a measurement: every number is the immediate of the `LDA` before the `JSL` that uses
it, and the reader stops if a handler does not call the routines it expects in the order it expects.
"""
# The handlers, and the routines whose immediate argument each number is.
EFFECTS = {0x15: (0x03, 0xC108), 0x16: (0x03, 0xC14E)}
RAMP_OUT, RAMP_BACK = (0x03, 0xC7DC), (0x03, 0xC883)
WAIT_FRAMES, FILL_COLORS = (0x03, 0xBEBC), (0x03, 0xBCB2)
DONE = (0x03, 0xBEA6)           # the call every picture effect ends with: the handler stops there
LIMIT = 0x80                    # bytes of a handler to read: both are under 0x50
FRAMES = 0x10000                # what the accumulator carries at: the blend's whole


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def calls(rom, at):
    """Every `JSL` of the handler at `at` with the immediate it is given, as (target, value) in order.

    The value is the `LDA #$iiii` before it, which the fill's `LDX`/`LDY` can stand between: the walk
    steps back over whole `LDA`/`LDX`/`LDY` immediates (three bytes each, the handlers run in 16-bit
    mode throughout) and takes the `LDA` it reaches.
    """
    offset = lorom(*at)
    out = []
    for i in range(offset, offset + LIMIT):
        if rom[i] != 0x22:
            continue
        target = (rom[i + 3], rom[i + 1] | rom[i + 2] << 8)
        if target == DONE:
            return out                                               # the handler ends here
        value, back = None, i
        while back - 3 >= offset and rom[back - 3] in (0xA9, 0xA2, 0xA0):     # LDA / LDX / LDY #$iiii
            back -= 3
            if rom[back] == 0xA9:
                value = rom[back + 1] | rom[back + 2] << 8
                break
        out.append((target, value))
    raise ValueError(f'The handler at ${at[0]:02X}:{at[1]:04X} does not end within {LIMIT} bytes')


def numbers(rom, effect):
    """The whiteout's steps, hold and colour, in the order the handler runs them."""
    found = calls(rom, EFFECTS[effect])
    order = [target for target, _ in found if target in (RAMP_OUT, RAMP_BACK, WAIT_FRAMES)]
    if order[:1] != [RAMP_OUT] or order[-1:] != [RAMP_BACK] or order[1:-1] not in ([], [WAIT_FRAMES]):
        raise ValueError(f'Picture effect ${effect:02X} is not a whiteout: it runs '
                         + ', '.join(f'${b:02X}:{a:04X}' for b, a in order))
    by_target = dict(found)
    color = by_target.get(FILL_COLORS)
    if color is None:
        raise ValueError(f'Picture effect ${effect:02X} fills no colours with a colour of its own')
    out, back = by_target[RAMP_OUT], by_target[RAMP_BACK]
    if not 0 < out <= FRAMES // 2 or not 0 < back <= FRAMES // 2:
        raise ValueError(f'Picture effect ${effect:02X} ramps by {out} and {back}, which is not a ramp')
    return dict(out=out, back=back, hold=by_target.get(WAIT_FRAMES, 0), color=color,
                frames_out=(FRAMES + out - 1) // out, frames_back=(FRAMES - 1) // back)


def used(events):
    """The whiteouts a route's events run, in the order they first appear."""
    out = []
    for event in (item['event'] for item in events):
        if (event.get('token') == 0x103A and event.get('arguments')
                and event['arguments'][0]['value'] in EFFECTS
                and event['arguments'][0]['value'] not in out):
            out.append(event['arguments'][0]['value'])
    return out


def extract(rom, effects):
    """The numbers of these whiteouts, by effect id."""
    return {str(effect): numbers(rom, effect) for effect in sorted(effects)}
