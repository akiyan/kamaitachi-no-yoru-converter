"""Picture effects $1B and $1C ($03:AF80 and $03:AF06): the picture closes to a horizontal line in
the middle of the screen, and opens from it (docs/runtime.md).

Both handlers walk a table of words, one word a frame, and hand each to `$03:B052`, which builds the
HDMA table of window 1 for that frame: `n` lines hidden at the top, `224 - 2n` shown in the middle
and `n` hidden at the bottom. (The builder writes a count and the window's two edges for each run -
`$FF, $00` for a hidden one, `$00, $FF` for a shown one - and the two whole-screen tables at
`$03:B09D` and `$03:B0A4` are the same two edges for `$70 + $70` lines. `$03:B0AB` masks BG1 and
BG2 with the window and leaves BG3 alone (`$0379` = `$13`), so the picture and its people go behind
it and the text stays.)

- `$1C` closes: the hidden lines a side go 0, 8, 16 ... 112, 23 frames.
- `$1B` opens: 112 down to 12, 20 frames. Its cleanup (`$03:AFEE`) then takes the window off, so the
  picture is whole on the frame after the last one, not after a 24th step.

The steps are eased - eight dots a frame where the band is open, two where it is nearly shut - so
the runtime is given the table itself rather than a rate, as the vertical slit ($18, $2E) is.
"""

CLOSE = 0x03AFF8                # the close's hidden lines a side, a frame ($03:AF43)
OPEN = 0x03B028                 # the open's ($03:AFCB)
HALF = 0x70                     # lines a half of the screen, hidden at `$70` ($03:B052)
LIMIT = 64                      # a table longer than this is not one of these two


def steps(rom, address):
    """The table's words up to the negative one that ends it (`BMI` at $03:AF47 and $03:AFCF)."""
    out = []
    while True:
        at = (address >> 16) * 0x8000 + (address & 0x7FFF)
        word = rom[at] | rom[at + 1] << 8
        if word & 0x8000:
            return out
        if word > HALF:
            raise ValueError(f'${address:06X}: {word} lines hidden a side is more than the screen')
        if len(out) >= LIMIT:
            raise ValueError(f'${address:06X}: no end within {LIMIT} steps')
        out.append(word)
        address += 2


def extract(rom):
    """What the runtime draws: the hidden lines a side, a frame, for the close and for the open."""
    close, open_ = steps(rom, CLOSE), steps(rom, OPEN)
    if close[0] != 0 or close[-1] != HALF:
        raise ValueError('The close does not run from the whole picture to none of it')
    if open_[0] != HALF or open_[-1] >= close[-1]:
        raise ValueError('The open does not run from none of the picture towards the whole of it')
    return dict(close=close, open=open_, half=HALF)
