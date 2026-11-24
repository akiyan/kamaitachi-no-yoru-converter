"""Picture effect $0E ($03:948F): blood runs down the black screen and turns it red (docs/runtime.md).

The source shows a tiled picture of blood on BG1 (4 bits per pixel, palette 0) and plays it in
three parts:

* 14 tilemaps (pointers at `$03:961C`, three bytes each; the compression of picture effect $30)
  grow the blood one tile row at a time. Each is shown for four frames with the vertical offset
  5, 3, 1 and -1, so the new row slides in from above.
* the tilemap of the last one is then stretched downwards by the line table of `$03:A667` (as the
  stretch effect), from line 112 up to line 32, one line every 2 frames;
* meanwhile the colours go from the blood's ramp (8 BGR15 words at `$5F:A33C` into colours 8-15,
  colour 0 black) to one red (`$03:9569`, `LDA #$0018`) in 32 steps of the table at `$5F:E19A`.

The tiles are the graphics resource 3 that the handler waits for ($03:A8F1): the pointer table of
$03:A8BA at `$03:A8DA` (three bytes per resource) gives `$5F:8000`, in the same compression; the
handler sends 0x4000 bytes to BG2's characters. The Mega Drive needs from the ROM: the tiles, the 14
tilemaps (each repeats every 14 columns), the ramp, the table and the red.
"""
import sys

EFFECT = 14
RESOURCES = (0x03, 0xA8DA)     # three-byte pointers of the effect graphics resources
RESOURCE = 3
TILEMAPS = (0x03, 0x961C)
TILEMAP_COUNT = 14
TILEMAP_BYTES = 0x700          # 32x28 words, DMA'd each time
PERIOD = 14                    # columns
RAMP = (0x5F, 0xA33C)
RAMP_COLORS = 8                # into colours 8-15
LERP = (0x5F, 0xE19A)          # 32 steps x 64 differences (-32..31) of one 5-bit component
RED = (0x03, 0x956A)           # the operand of LDA #$0018 at $03:9569


def lorom(bank, address):
    return (bank & 0x7F) * 0x8000 + address - 0x8000


def words(rom, at, count):
    offset = lorom(*at)
    return [int.from_bytes(rom[offset + 2 * i:offset + 2 * i + 2], 'little') for i in range(count)]


def decompressor(decode):
    if str(decode / 'tools') not in sys.path: sys.path.insert(0, str(decode / 'tools'))
    from picture_effect_30 import decompress
    return decompress


def tiles(rom, decode):
    """The resource's 4bpp SNES tiles, from tile 0."""
    at = lorom(*RESOURCES) + 3 * RESOURCE
    return decompressor(decode)(rom, rom[at] | rom[at + 1] << 8 | rom[at + 2] << 16)


def tilemaps(rom, decode):
    """The 14 tilemaps as rows of PERIOD tile numbers (only the rows that are not empty)."""
    decompress = decompressor(decode)
    table = lorom(*TILEMAPS)
    maps = []
    for k in range(TILEMAP_COUNT):
        entry = rom[table + 3 * k:table + 3 * k + 3]
        data = decompress(rom, entry[0] | entry[1] << 8 | entry[2] << 16)[:TILEMAP_BYTES]
        cells = [int.from_bytes(data[i:i + 2], 'little') for i in range(0, TILEMAP_BYTES, 2)]
        rows = [cells[32 * r:32 * r + 32] for r in range(28)]
        for r, row in enumerate(rows):
            if any(row[c] != row[c % PERIOD] for c in range(32)):
                raise ValueError(f'Blood tilemap {k} row {r} does not repeat every {PERIOD} columns')
            if any(word & 0xDC00 for word in row):
                raise ValueError(f'Blood tilemap {k} row {r} has flips or palettes')
        while rows and not any(rows[-1]): rows.pop()
        maps.append([[word & 0x3FF for word in row[:PERIOD]] for row in rows])
    return maps


def lerp(rom):
    """The 2048 bytes of the colour steps: entry (step << 6) | (difference + 32), signed."""
    offset = lorom(*LERP)
    return rom[offset:offset + 2048]


def step_color(table, start, end, step):
    """One colour of the source's step (0 = start, 31 = end), BGR15 ($03:C9A8)."""
    out = 0
    for shift in (0, 5, 10):
        a, b = start >> shift & 31, end >> shift & 31
        delta = table[step << 6 | (b - a + 32)]
        out |= ((a + (delta - 256 if delta >= 128 else delta)) & 31) << shift
    return out


def steps(rom):
    """The colours of the 32 steps, BGR15: [colour 0, colours 8-15] each."""
    table, red = lerp(rom), words(rom, RED, 1)[0]
    ramp = [0] + words(rom, RAMP, RAMP_COLORS)
    return [[step_color(table, color, red, step) for color in ramp] for step in range(32)]


def extract(rom, decode):
    """The ROM data of the effect, for the manifest (unheadered ROM)."""
    maps = tilemaps(rom, decode)
    count = 1 + max(t for rows in maps for row in rows for t in row)
    data = tiles(rom, decode)
    if len(data) < 32 * count:
        raise ValueError('The blood tilemaps name tiles past the resource')
    return dict(tiles=data[:32 * count].hex(), maps=maps, steps=steps(rom))


def used(events):
    """Whether a route's events run the effect."""
    return any(e.get('token') == 0x103A and e['arguments'][0]['value'] == EFFECT
               for e in (item['event'] for item in events))
