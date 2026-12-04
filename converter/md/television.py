"""Picture effect $2F ($03:A46F): the television goes off (docs/runtime.md).

The source walks a table of steps ($03:A546, five bytes each, ended by $FFFF) one frame apart:

- `top` and `bottom`: the band the picture's lines are squeezed into, through the line table builder
  $03:A82B that the squeeze ($05) uses as well - the rows of the band show the whole picture spread
  over them, every other line the black row 224. Sent to BG1's vertical scroll by HDMA.
- `left` and `right`: window 1 ($2126/$2127), inverted over BG1 ($0379 masks it on the main screen),
  so the picture is hidden outside the two edges. They close by 8 dots a side a step, as $18's do.
- `white`: the fixed colour added to BG1 (COLDATA $2132 with CGADSUB $2131 = $01), all three planes
  and an intensity of 0 up to 28 of 31, so the shrinking band also brightens.

When the table ends the source puts the fixed colour back to black and turns BG1 off ($03:A5A7).

The Mega Drive needs the steps themselves from the ROM; main.c (PORT_TV_OFF) shows them.
"""
EFFECT = 0x2F
STEPS = (0x03, 0xA546)
STRIDE = 5
LIMIT = 64                 # steps to read before the table is taken to be broken
PLANES = 0xE0              # COLDATA: the colour goes into all three planes (white)
LINES = 224


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def extract(rom):
    """The effect's steps for the manifest (unheadered ROM), each with its band, window and white."""
    at = lorom(*STEPS)
    steps = []
    while True:
        if len(steps) == LIMIT:
            raise ValueError('The television\'s table does not end')
        top, bottom, left, right, color = rom[at:at + STRIDE]
        if top == 0xFF and bottom == 0xFF:
            break
        # A step the Mega Drive could not show as one: a band upside down, a window that closes past
        # itself, or a fixed colour that is not white.
        if not top <= bottom < LINES or not left <= right or color & PLANES != PLANES:
            raise ValueError(f'Invalid television step {len(steps)}')
        steps.append(dict(top=top, bottom=bottom, left=left, right=right, white=color & ~PLANES))
        at += STRIDE
    if not steps:
        raise ValueError('The television has no step')
    return dict(steps=steps)


def used(events):
    """Whether a route's events run the effect."""
    return any(e.get('token') == 0x103A and e['arguments'][0]['value'] == EFFECT
               for e in (item['event'] for item in events))
