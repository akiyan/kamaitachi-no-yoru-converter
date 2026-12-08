#!/usr/bin/env python3
"""Pack the story's text into Sega mapper pages.

The fixed part of the cartridge is 2 MB ($000000-$1FFFFF) and this 512 KB window,
$200000-$27FFFF, is switched through $A130F9. The story's text is what grows with the story:
about 17 bytes of every event is the page's own text, so leaving it in the fixed part is what
fills the cartridge up (docs/rom-layout.md). Everything else the window holds — the one-shots
($300000), the ambiences ($280000), the pictures ($380000) — is bounded by the ROM's own assets.

A **block** is one story page's text together with the text of the choice it carries (its
question and its options). A block is placed whole in one page, so the runtime selects the
window once for the page it shows and nothing it reads afterwards is on another page. The
renderer holds its place in the text across frames (novel.c nvlPos), so the window must not
change under it: main.c re-selects the story page every frame (portStoryKeep) and only the
story owns this window.

The window is also where SRAM appears while a save runs, like the fixed part above $200000 was
before: the save code holds interrupts and the Z80 and reads nothing of the story in between,
and the cartridge gives the window back when SRAM is closed.
"""

WINDOW = 0x200000
PAGE_BYTES = 0x80000
FIRST_BANK = WINDOW // PAGE_BYTES   # the page the cartridge maps into the window at reset
MAX_BANK = 63                       # the page registers have six bits
ALIGN = 2                           # the 68000 reads a word at an even address


def aligned(size):
    return (size + ALIGN - 1) // ALIGN * ALIGN


def pack(blocks, first_bank=FIRST_BANK):
    """Place every block in a page and say where each of its items landed.

    ``blocks`` is one list of byte strings per story page: its text first, then its choice's
    question and options where it has one. Each item is stored NUL terminated, as the renderer
    reads it. Returns ``(pages, places)`` where ``places[i]`` is ``(bank, [address, ...])`` with
    the addresses the runtime reads through the window.
    """
    pages, places = [bytearray()], []
    for block in blocks:
        need = sum(aligned(len(item) + 1) for item in block)
        if need > PAGE_BYTES:
            raise ValueError(f'A story page needs {need} bytes, more than one mapper page')
        if len(pages[-1]) + need > PAGE_BYTES:
            pages.append(bytearray())
        page = pages[-1]
        bank = first_bank + len(pages) - 1
        if bank > MAX_BANK:
            raise ValueError('The story needs more pages than the mapper can select')
        addresses = []
        for item in block:
            addresses.append(WINDOW + len(page))
            page.extend(item)
            page.extend(b'\0' * (aligned(len(item) + 1) - len(item)))
        places.append((bank, addresses))
    return pages, places


def page_bytes(pages):
    """The pages as one block, each padded to its full size, to follow the linked image."""
    return b''.join(bytes(page) + b'\xff' * (PAGE_BYTES - len(page)) for page in pages)


def report(pages, first_bank=FIRST_BANK):
    return dict(window=f'0x{WINDOW:06X}', register='0xA130F9', first_bank=first_bank,
                pages=[dict(bank=first_bank + i, bytes=len(page)) for i, page in enumerate(pages)])


def place(pages, size, first_bank=FIRST_BANK, align=4):
    """Reserve ``size`` bytes for a table that is read by index, and say where it went.

    A table stays whole in one page, because the runtime adds the index to one address and must
    never walk out of the window's page (main.c portResume, portChoice, portResumeScene). The
    build stops when one no longer fits in a page instead of letting an index wander. Returns
    ``(bank, address, where)``: the page to select, the address to read through the window, and the
    handle ``write_at`` fills in once the table's bytes are known.
    """
    if size > PAGE_BYTES:
        raise ValueError(f'A story table of {size} bytes does not fit in one mapper page')
    start = (len(pages[-1]) + align - 1) // align * align
    if start + size > PAGE_BYTES:
        pages.append(bytearray())
        start = 0
    page = pages[-1]
    page.extend(b'\0' * (start - len(page) + size))
    bank = first_bank + len(pages) - 1
    if bank > MAX_BANK:
        raise ValueError('The story needs more pages than the mapper can select')
    return bank, WINDOW + start, (len(pages) - 1, start, size)


def write_at(pages, where, blob):
    """Write a table's bytes into the room ``place`` reserved for it."""
    index, start, size = where
    if len(blob) > size:
        raise ValueError(f'A story table holds {len(blob)} bytes, more than the {size} reserved')
    pages[index][start:start + len(blob)] = blob
