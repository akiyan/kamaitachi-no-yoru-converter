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

The last page can be kept in the fixed part instead, where what the link leaves over has room for it
(converter/md/build_rom.py): ``fixed`` is ``(index, address)``, its items are read at that address,
and its bank is FIXED_PAGE, which the runtime does not select (main.c storySelect). The ROM is then a
page shorter.
"""

WINDOW = 0x200000
PAGE_BYTES = 0x80000
FIRST_BANK = WINDOW // PAGE_BYTES   # the page the cartridge maps into the window at reset
MAX_BANK = 63                       # the page registers have six bits
FIXED_PAGE = 0x40                   # the page kept in the fixed part: nothing to select (main.c)
FIXED_END = WINDOW                  # the fixed part ends where the window begins
ALIGN = 2                           # the 68000 reads a word at an even address


def aligned(size):
    return (size + ALIGN - 1) // ALIGN * ALIGN


def locate(pages, first_bank=FIRST_BANK, fixed=None):
    """The bank of the last page and the address its first byte is read at."""
    index = len(pages) - 1
    if fixed is not None and index >= fixed[0]:
        if index > fixed[0]:
            raise ValueError('The story page kept in the fixed part is not its last')
        return FIXED_PAGE, fixed[1]
    if first_bank + index > MAX_BANK:
        raise ValueError('The story needs more pages than the mapper can select')
    return first_bank + index, WINDOW


def new_page(pages, head, fixed=None):
    """A page more, starting with ``head`` unless it is the page the fixed part keeps: what every
    window page of the story holds at its start (the runs' table, compile_port), so the window has it
    whichever page is selected, and the fixed part's page reads it there too."""
    pages.append(bytearray(b'' if fixed is not None and len(pages) == fixed[0] else head))


def pack(blocks, first_bank=FIRST_BANK, fixed=None, pages=None, head=b''):
    """Place every block in a page and say where each of its items landed.

    ``blocks`` is one list of byte strings per story page: its text first, then its choice's
    question and options where it has one. Each item is stored NUL terminated, as the renderer
    reads it. ``pages`` goes on after what is already in them (the tables ``place`` reserved), and
    each page this adds starts with ``head`` (new_page). Returns ``(pages, places)`` where ``places[i]`` is ``(bank, [address, ...])`` with the
    addresses the runtime reads through the window.
    """
    pages, places = pages if pages is not None else [bytearray()], []
    for block in blocks:
        need = sum(aligned(len(item) + 1) for item in block)
        if need + len(head) > PAGE_BYTES:
            raise ValueError(f'A story page needs {need} bytes, more than one mapper page holds')
        if len(pages[-1]) + need > PAGE_BYTES:
            new_page(pages, head, fixed)
        page = pages[-1]
        bank, base = locate(pages, first_bank, fixed)
        addresses = []
        for item in block:
            addresses.append(base + len(page))
            page.extend(item)
            page.extend(b'\0' * (aligned(len(item) + 1) - len(item)))
        places.append((bank, addresses))
    return pages, places


def page_offsets(addresses, shift, unit, limit):
    """Split a page index into group starts and offsets, only if smaller and lossless.

    A group crossing mapper pages can go backwards, and a page with long choices can exceed
    the offset range. In either case leave this level out, never truncate an address.
    """
    starts = addresses[::1 << shift]
    offsets = [address - starts[i >> shift] for i, address in enumerate(addresses)]
    if any(n < 0 or n % unit or n // unit > limit for n in offsets):
        return addresses, []
    width = 1 if limit <= 0xFF else 2
    if 4 * len(starts) + width * len(offsets) >= 4 * len(addresses):
        return addresses, []
    return starts, [n // unit for n in offsets]


def page_header(places):
    """A page's mapper bank and address without a pointer per page (main.c portPageText).

    Four adjacent pages usually fit within 255 words, and 256 such groups within 65535
    bytes. Neither level needs a search or data from any earlier page at runtime.
    """
    banks = [bank for bank, _ in places]
    if len(set(banks)) == 1:
        lines = [f'#define PORT_PAGE_BANK(page) {banks[0]}']
    else:
        lines = ['static const unsigned char port_page_banks[] = {' + ','.join(map(str, banks)) + '};',
                 '#define PORT_PAGE_BANK(page) port_page_banks[page]']
    addresses = [items[0] for _, items in places]
    addresses, near = page_offsets(addresses, 2, 2, 0xFF)
    addresses, far = page_offsets(addresses, 8, 1, 0xFFFF)
    if near:
        lines += ['#define PORT_PAGE_NEAR_SHIFT 2',
                  'static const unsigned char port_page_near[] = {' + ','.join(map(str, near)) + '};']
    if far:
        lines += ['#define PORT_PAGE_FAR_SHIFT 8',
                  'static const unsigned short port_page_far[] = {' + ','.join(map(str, far)) + '};']
    lines.append('static const unsigned long NVL_PAGES[] = {' + ','.join(f'0x{a:06X}UL' for a in addresses) + '};')
    return lines


def window_pages(pages, fixed=None):
    """The pages that go to the window: all but the one kept in the fixed part."""
    if fixed is None:
        return pages
    index, address = fixed
    if index != len(pages) - 1:
        raise ValueError('The story page kept in the fixed part is not its last')
    if address + len(pages[index]) > FIXED_END:
        raise ValueError(f'The story page kept in the fixed part runs past ${FIXED_END:06X}')
    return pages[:index]


def page_bytes(pages, fixed=None):
    """The window's pages as one block, each padded to its full size, to follow the linked image."""
    return b''.join(bytes(page) + b'\xff' * (PAGE_BYTES - len(page)) for page in window_pages(pages, fixed))


def fixed_bytes(pages, fixed=None):
    """The bytes of the page kept in the fixed part, b'' when there is none."""
    window_pages(pages, fixed)
    return b'' if fixed is None else bytes(pages[fixed[0]])


def report(pages, first_bank=FIRST_BANK, fixed=None, head=b''):
    """The pages' sizes. ``head`` says what each page after the first starts with (new_page), which
    the last one leaves out when the fixed part keeps it (converter/md/build_rom.fixed_page_choices)."""
    result = dict(window=f'0x{WINDOW:06X}', register='0xA130F9', first_bank=first_bank, head=len(head),
                  pages=[dict(bank=first_bank + i, bytes=len(page))
                         for i, page in enumerate(window_pages(pages, fixed))])
    if fixed is not None:
        result['fixed'] = dict(address=fixed[1], bytes=len(pages[fixed[0]]))
    return result


def place(pages, size, first_bank=FIRST_BANK, align=4, fixed=None, head=b''):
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
        new_page(pages, head, fixed)
        start = (len(pages[-1]) + align - 1) // align * align
    page = pages[-1]
    page.extend(b'\0' * (start - len(page) + size))
    bank, base = locate(pages, first_bank, fixed)
    return bank, base + start, (len(pages) - 1, start, size)


def write_at(pages, where, blob):
    """Write a table's bytes into the room ``place`` reserved for it."""
    index, start, size = where
    if len(blob) > size:
        raise ValueError(f'A story table holds {len(blob)} bytes, more than the {size} reserved')
    pages[index][start:start + len(blob)] = blob
