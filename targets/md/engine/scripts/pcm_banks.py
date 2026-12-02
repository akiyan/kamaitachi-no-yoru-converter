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
the sounds that can follow one another with nothing waiting in between
(close_plays) are kept in one page. The runtime counts every switch made while
the window still sounded (main.c port_pcm_cut, checked by the whole-run check).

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


def close_plays(program, ops, ids=None):
    """Pairs of sounds that one way can play one after the other with nothing waiting in between.

    The second one cuts the first on the slot's channel anyway, but the window may only be switched
    while nothing in it sounds, so such a pair belongs in one page. The walk follows the program like
    plays(); what waits long enough for a one-shot to end is the page clear, the other input waits,
    the sound and song barriers and the choices. Text is not one of them: a short line is revealed in
    fewer frames than a sound lasts (103 and 104 at the ending of the stabbing route are about 35
    frames apart and 103 lasts 37, which cut on the Mega Drive until 2026-12-02).
    """
    play, goto = ops['PORT_SFX_PLAY'], ops['GOTO']
    barriers = {ops[name] for name in ('CLEAR', 'KEYWAIT', 'PORT_SFX_WAIT', 'PORT_BGM_WAIT',
                                       'PORT_CHOICE', 'PORT_CULPRIT', 'PORT_CREDITS', 'END')
                if name in ops}
    pairs = set()
    for at in range(0, len(program) - 1, 2):
        if program[at] != play:
            continue
        first = program[at + 1] & 0x7FFF
        if ids is not None and first not in ids:
            continue
        seen, work = set(), [at + 2]
        while work:
            pc = work.pop()
            while 0 <= pc < len(program) - 1 and pc not in seen:
                seen.add(pc)
                op, arg = program[pc], program[pc + 1]
                if op in barriers:
                    break
                if op == play:
                    other = arg & 0x7FFF
                    if other != first and (ids is None or other in ids):
                        pairs.add((min(first, other), max(first, other)))
                    break
                if op == goto:
                    pc = arg
                    continue
                if op == ops.get('PORT_ON_CHOICE'):
                    work.append(pc + 4)
                pc += 2
    return pairs


def units(names, together):
    """``names`` as the groups the packing places as one: the pairs of ``together``, joined up.

    A group is placed in one page, so a page is closed between groups and never inside one (unless a
    group is larger than a page, which report's group_crossings says). Everything else is a group of
    one and the order is the one it came in.
    """
    parent = {name: name for name in names}

    def find(name):
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    for group in together:
        members = [name for name in group if name in parent]
        for other in members[1:]:
            first, second = find(members[0]), find(other)
            if first != second:
                parent[first] = second
    members = {}
    for name in names:
        members.setdefault(find(name), []).append(name)
    out, done = [], set()
    for name in names:
        root = find(name)
        if root not in done:
            done.add(root)
            out.append(members[root])
    return out


def pack(samples, order, first_bank=FIRST_BANK, together=()):
    """Lay the samples out in pages, next fit in ``order``, and return (pages, places).

    samples: {name: bytes} to put in the window. order: the names the route plays first
    at the front; the rest follow in name order. places: {name: (page, window address)}.
    Next fit, not first fit: a page is closed for good when a sample does not fit, so the
    sounds the route plays one after another stay in one page.
    """
    names = [name for name in order if name in samples]
    names += sorted(name for name in samples if name not in names)
    pages, places = [], {}

    def room(group):
        """The bytes the group takes from the page it starts in, each sample block-aligned."""
        total = 0
        for name in group:
            total = aligned(total) + len(samples[name])
        return total

    for group in units(names, together):
        for name in group:
            if len(samples[name]) > PAGE_BYTES:
                raise ValueError(f'PCM sample {name} exceeds one mapper page')
        if not pages or aligned(len(pages[-1])) + room(group) > PAGE_BYTES:
            pages.append(bytearray())
        for name in group:
            data = samples[name]
            if aligned(len(pages[-1])) + len(data) > PAGE_BYTES:
                pages.append(bytearray())      # a group larger than a page; report says where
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


def report(pages, places, order, first_bank=FIRST_BANK, together=()):
    """The record of the packing, with the places where the route crosses a page.

    group_crossings are the pairs that have to sound in one page but did not fit in one (a group
    larger than a page): the runtime would switch the window while the first one sounds.
    """
    crossings = []
    for before, after in zip(order, order[1:]):
        if before in places and after in places and places[before][0] != places[after][0]:
            crossings.append([before, after])
    groups = [[before, after] for before, after in together
              if before in places and after in places and places[before][0] != places[after][0]]
    return dict(window=WINDOW, page_bytes=PAGE_BYTES, register=REGISTER,
                pages=[dict(bank=first_bank + i, bytes=len(page)) for i, page in enumerate(pages)],
                sounds=len(places), bytes=sum(len(page) for page in pages),
                play_order_crossings=crossings, group_crossings=groups)
