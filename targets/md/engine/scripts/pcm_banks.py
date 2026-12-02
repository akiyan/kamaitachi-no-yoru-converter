#!/usr/bin/env python3
"""Pack the one-shot PCM of the sound effects into Sega mapper pages.

The cartridge keeps $000000-$2FFFFF fixed. Two 512 KB windows switch: $300000
holds the pages made here ($A130FD), $380000 the background pages
(rom_banks.py, $A130FF).

The Z80 reads a sample straight from the ROM for as long as it sounds, so a
page may only be switched when nothing in the window is sounding. The runtime
plays a sound on one of three slots (main.c portPlaySfxNow): slot 0 the one-shots,
slot 1 the scene's ambience and slot 2 a layered ambience. An ambience sounds
through a whole scene while the one-shots fire, so the ambiences stay in the
fixed area; of the sounds placed here only one can sound at a time, and the
window can always be set as one starts.

Starting a one-shot while the slot's last one still sounds cuts it, as it
would anyway on the same channel, and until the Z80 reads the new sample it
reads the new page at the old address. So the pages follow the order the route
plays the sounds in (next fit), which keeps the sounds of a scene together, and
the runtime counts every switch made while the window still sounded
(main.c port_pcm_cut, checked by the whole-run check).

See docs/rom-layout.md.
"""

WINDOW = 0x300000
PAGE_BYTES = 0x80000
FIRST_BANK = WINDOW // PAGE_BYTES   # the page the cartridge maps into the window at reset
REGISTER = 0xA130FD                 # the page register of this window
MAX_BANK = 63                       # the page registers have six bits
NO_PAGE = 0xFFFF                    # a sample in the fixed area
# XGM2 starts a sample on a 256-byte boundary and the converter's samples are whole blocks.
ALIGN = 256


def aligned(size):
    return (size + ALIGN - 1) // ALIGN * ALIGN


def plays(program, ops):
    """(ids in the order the runtime first plays them, ids played as a layer).

    Follows the program like the runtime: GOTO jumps, PORT_ON_CHOICE may skip the next
    command (a branch), END stops.
    """
    play, layer = ops['PORT_SFX_PLAY'], set()
    order, seen, work = [], set(), [0]
    while work:
        pc = work.pop()
        while 0 <= pc < len(program) - 1 and pc not in seen:
            seen.add(pc)
            op, arg = program[pc], program[pc + 1]
            if op == play:
                if arg & 0x8000:
                    layer.add(arg & 0x7FFF)
                elif (arg & 0x7FFF) not in order:
                    order.append(arg & 0x7FFF)
            elif op == ops['GOTO']:
                pc = arg
                continue
            elif op == ops.get('PORT_ON_CHOICE'):
                work.append(pc + 4)
            elif op == ops.get('END'):
                break
            pc += 2
    return order, layer


def pack(samples, order, first_bank=FIRST_BANK):
    """Lay the samples out in pages, next fit in ``order``, and return (pages, places).

    samples: {name: bytes} to put in the window. order: the names the route plays first
    at the front; the rest follow in name order. places: {name: (page, window address)}.
    Next fit, not first fit: a page is closed for good when a sample does not fit, so the
    sounds the route plays one after another stay in one page.
    """
    names = [name for name in order if name in samples]
    names += sorted(name for name in samples if name not in names)
    pages, places = [], {}
    for name in names:
        data = samples[name]
        if len(data) > PAGE_BYTES:
            raise ValueError(f'PCM sample {name} exceeds one mapper page')
        if not pages or aligned(len(pages[-1])) + len(data) > PAGE_BYTES:
            pages.append(bytearray())
        page = pages[-1]
        page.extend(bytes(aligned(len(page)) - len(page)))
        bank = first_bank + len(pages) - 1
        if bank > MAX_BANK:
            raise ValueError('Mapper pages exceed the six-bit page registers')
        places[name] = (bank, WINDOW + len(page))
        page.extend(data)
    return pages, places


def page_bytes(pages):
    """The pages padded to their full size, as the ROM carries them."""
    return b''.join(bytes(page) + b'\xff' * (PAGE_BYTES - len(page)) for page in pages)


def report(pages, places, order, first_bank=FIRST_BANK):
    """The record of the packing, with the places where the route crosses a page."""
    crossings = []
    for before, after in zip(order, order[1:]):
        if before in places and after in places and places[before][0] != places[after][0]:
            crossings.append([before, after])
    return dict(window=WINDOW, page_bytes=PAGE_BYTES, register=REGISTER,
                pages=[dict(bank=first_bank + i, bytes=len(page)) for i, page in enumerate(pages)],
                sounds=len(places), bytes=sum(len(page) for page in pages),
                play_order_crossings=crossings)
