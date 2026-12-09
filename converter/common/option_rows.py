"""Engine services $23 and $27 ($00:A5BE and $00:A640): the rows the source draws by itself, and the
choice cursor that wanders over them without ever taking an answer (docs/runtime.md).

The scenario reaches them as `$103B 35` and `$103B 39`, in the one scene where the piano wire is
round the hero's neck: the source lays out two rows that look exactly like a choice, lets the cursor
flick between them faster and faster while he panics, and then draws the third row - the answer he
never gives. Nothing is chosen; the page goes on below the rows.

Both services draw with the text engine, so the rows are glyph runs like any other text, and the
layout is the source's own: the A-E label at x=$10 ($00:A5D5), the row at x=$20 ($00:A6DD), the next
row $17 dots lower ($00:A6FA), $1E frames after each row ($00:A6F0), and the cursor at x=$07
($00:A66E), with the pen left at the left margin ($0D) on the line below the last row ($00:A628).

The cursor's path is the source's too. `$00:A6A8` counts one frame at a time down from the count the
service passes ($E3 for $23, $01 for $27) and moves the cursor when the count reaches one of the
frames in the table at `$01:83D0`, or every frame once it is at or below the table's last entry
(`$01:83F4`); a stretch of $10 counts with no move instead blinks it off, and then on again. The
table's gaps shrink from 30 frames to 1, so the cursor wavers slower than a blink at first and ends
flickering between the rows every frame - which is the scene. `steps` runs that loop here and hands
the runtime what it draws, rather than put the loop in the engine twice over.
"""

ROWS = 0x01AC77                 # the rows' glyphs, $FFFF after each ($00:A6E4)
LETTERS = 0x01AC41              # the rows' A-E labels, one word each ($00:A5DC, $00:A65A)
CURSOR = 0x01AC53               # the cursor's glyph ($00:A66E)
BEATS = 0x0183D0                # the counts the cursor moves at, as words ($00:A6C9)
BEATS_LAST = 0x0183F4           # the table's last entry; at or below it, every frame ($00:A6BD)
BEATS_COUNT = 0x26 + 1          # the bytes the lookup reads a word at ($00:A6C6: X from $26, by one)

LABEL_X = 0x10                  # the label's x ($00:A5D5)
ROW_X = 0x20                    # the row's x ($00:A6DD)
CURSOR_X = 0x07                 # the cursor's x ($00:A66E)
MARGIN_X = 0x0D                 # where the pen is left ($00:A628)
PITCH = 0x17                    # dots between rows ($00:A6FA)
ROW_WAIT = 0x1E                 # frames after each row ($00:A6F0)
BLINK = 0x0F + 2                # frames with no beat before the cursor blinks ($00:A6B4)

# The two services, in the order the runtime's table holds them: which rows they draw, from which
# byte of the rows' glyphs, and the count they give the cursor.
SERVICES = {
    35: dict(rows=(0, 1), at=0x0000, count=0x00E3),     # $00:A5BE: rows A and B, then the wavering
    39: dict(rows=(2,), at=0x0046, count=0x0001),       # $00:A640: row C, and the cursor once
}
ORDER = (35, 39)


def word(rom, address):
    bank, offset = address >> 16, address & 0xFFFF
    at = (bank & 0x7F) * 0x8000 + offset - 0x8000
    return rom[at] | rom[at + 1] << 8


def glyphs(rom, at):
    """One row's glyphs from the rows' table, and the byte the next row starts at ($00:A6DD)."""
    out = []
    while True:
        value = word(rom, ROWS + at)
        at += 2
        if value & 0x8000: return out, at
        out.append(value)


def rows(rom):
    """Every row of the two services: the label's glyph and the row's own, in the ROM's order."""
    out, at = [], 0x0000
    while len(out) < max(max(service['rows']) for service in SERVICES.values()) + 1:
        body, at = glyphs(rom, at)
        out.append((word(rom, LETTERS + 2 * len(out)), body))
    for service in SERVICES.values():
        start = service['at']
        for index in service['rows']:
            body, start = glyphs(rom, start)
            if body != out[index][1]:
                raise ValueError(f'Service row {index} is not the row at byte {service["at"]}')
    return out


def beats(rom):
    """The counts the cursor moves at ($00:A6C9), and the count it moves at every frame below.

    The lookup reads a word at every byte of the table, so only the even bytes hold an entry; this
    checks that every other word it reads is past the largest count a service starts with, which is
    what keeps them out of the way.
    """
    reads = [word(rom, BEATS + at) for at in range(BEATS_COUNT)]
    end = BEATS_LAST - BEATS
    table, last = reads[:end + 1:2], reads[end]
    ceiling = max(service['count'] for service in SERVICES.values())
    if sorted(table, reverse=True) != table or table[-1] != last or not 0 < last:
        raise ValueError('The beat table does not count down to the entry the lookup compares with')
    if any(value <= ceiling for at, value in enumerate(reads) if at % 2 or at > end):
        raise ValueError('A byte of the beat table that holds no entry can still match a count')
    return set(table), last


def steps(rom, service):
    """What the cursor shows, as (frames, row, visible) - the source's loop, run here.

    `$00:A60F` draws the cursor on the row it is on and waits for `$00:A6A8`, which gives back a
    beat (move to the other row), a blink (the stretch ran out) or the end (the count reached 0).
    A beat moves the cursor at once and leaves it on, wherever it was; a blink turns it off, and the
    next blink turns it on again where it is. A blink costs one count less than the frames it takes
    ($00:A6B4 reads the count before `DEY`), so the service runs a frame longer for each of them.
    """
    table, last = beats(rom)
    count, places = SERVICES[service]['count'], len(SERVICES[service]['rows'])
    out, row, visible, blinks = [], 0, True, 0
    while True:
        for frames in range(1, BLINK + 1):
            if frames == BLINK: found = 'blink'
            elif count - frames == 0: found = 'end'
            elif count - frames <= last or count - frames in table: found = 'beat'
            else: continue
            break
        count -= BLINK - 1 if found == 'blink' else frames
        out.append((frames, row, visible))
        if found == 'end':
            if sum(step[0] for step in out) != SERVICES[service]['count'] + blinks:
                raise ValueError('The cursor does not take the frames its count asks for')
            return out
        if found == 'beat': row, visible = (row + 1) % places, True
        else: blinks, visible = blinks + 1, not visible


def extract(rom):
    """What a port needs of the two services, read from the ROM (converter/md/build_profile.py).

    Each service: the engine service the scenario asks for, its rows (the label's glyph and the
    row's own, which a port draws as text of its own), and what the cursor shows over them.
    """
    every = rows(rom)
    return dict(label_x=LABEL_X, row_x=ROW_X, cursor_x=CURSOR_X, margin_x=MARGIN_X,
                pitch=PITCH, row_wait=ROW_WAIT,
                services=[dict(service=service,
                               rows=[dict(label=every[index][0], glyphs=every[index][1])
                                     for index in SERVICES[service]['rows']],
                               steps=[[frames, row, int(visible)]
                                      for frames, row, visible in steps(rom, service)])
                          for service in ORDER])


if __name__ == '__main__':
    import sys
    from pathlib import Path
    image = Path(sys.argv[1] if len(sys.argv) > 1 else 'inputs/original.smc').read_bytes()
    if len(image) % 0x8000 == 512: image = image[512:]
    for letter, body in rows(image):
        print(f'label {letter:4}  {len(body):2} glyphs  {body}')
    print('beats:', sorted(beats(image)[0], reverse=True), 'every frame at or below', beats(image)[1])
    for service in ORDER:
        entry = steps(image, service)
        print(f'service {service}: {len(entry)} steps, {sum(step[0] for step in entry)} frames')
        print('   ', ' '.join(f'{frames}{"ABC"[row]}{"+-"[not visible]}' for frames, row, visible in entry))
