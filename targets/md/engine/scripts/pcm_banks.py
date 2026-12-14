#!/usr/bin/env python3
"""Pack the PCM of the sound effects into Sega mapper pages.

The cartridge keeps $000000-$27FFFF fixed. Three 512 KB windows switch: $280000
holds the scene ambiences ($A130FB), $300000 the one-shots ($A130FD) and
$380000 the background pages (rom_banks.py, $A130FF).

The Z80 reads a sample straight from the ROM for as long as it sounds, so a
page may only be switched when nothing in the window is sounding. The runtime
plays a sound on one of three slots (main.c portPlaySfxNow): slot 0 the one-shots,
slot 1 the scene's ambience and slot 2 a layered ambience. An ambience sounds
through a whole scene while the one-shots fire, which is why the ambiences have
a window of their own: of the sounds in each window only one slot can sound at
a time. In both windows the runtime stops what sounds in the window and waits a
frame for the Z80 to let go of the page before it switches, and plays the sound
then (main.c pcmReady, portSfxDeferPlay): an ambience that is being replaced
never ends by itself, and a one-shot that another one interrupts would be cut on
its channel anyway, while until the Z80 reads the new sample it reads the new
page at the old address. A sound a way plays as a layer (slot 2, which is the
music's PCM channel) can sound beside the scene's ambience, so those stay in the
fixed area, laid out like a page at its top (layers).

The packing is what keeps that wait rare, not what makes the switch safe. The
sounds that can follow one another with nothing waiting in between (close_plays)
are kept in one page, and the pages take the fewest of three ways of filling them
(pack): in the order the route plays the sounds (next fit), which keeps the sounds
of a scene together and is kept where it costs no page, or filling the room an
earlier page left (first fit, in that order or the largest groups first). Those pairs chain
into groups, and the one-shots' chain is far larger than a page (114 sounds,
1.3 MB, 4 pages on 2026-12-08), so the pages are cut inside it: report's
group_crossings are the pairs that fell apart, and the runtime waits a frame at
them. It counts every switch it had to make while the window still sounded
anyway (main.c port_pcm_cut, checked by the whole-run check).

What the fixed area has left over takes sounds out of the windows when that saves a page (spare):
the fixed area is always there, so a sound in it needs no page (NO_PAGE) and plays like a layer.
How much is left is known once the engine is linked, so converter/md/build_rom.py links again with
that room when the first link says a page can be saved (2026-12-09: the ambiences were 32,000 bytes
over two pages with 142,698 bytes left in the fixed area).

The sounds that never play beside another one while the music plays (crowded) are kept as codes,
half their size, with a codebook at the start of each 32 KB bank their codes are in (layout,
pcm_vq.py).

See docs/rom-layout.md.
"""
from collections import Counter
from itertools import combinations

import pcm_vq

PAGE_BYTES = 0x80000
WINDOW = 0x300000                   # the one-shots' window
REGISTER = 0xA130FD                 # the page register of that window
AMBIENCE_WINDOW = 0x280000          # the scene ambiences' window
AMBIENCE_REGISTER = 0xA130FB        # the page register of that window
FIXED_BYTES = 0x200000              # what stays fixed, below the story's window (story_banks.py)
# A window's page kept in the fixed area (keep_fixed) starts on a 32 KB bank, as it does in the ROM,
# so the codebooks of its codes stay at the start of theirs (pcm_vq.py).
FIXED_ALIGN = 0x8000
MAX_BANK = 63                       # the page registers have six bits
NO_PAGE = 0xFFFF                    # a sample in the fixed area
# XGM2 starts a sample on a 256-byte boundary and the converter's samples are whole blocks.
ALIGN = 256


def first_bank_of(window):
    """The page the cartridge maps into a window at reset, which is also the page's file offset."""
    return window // PAGE_BYTES


FIRST_BANK = first_bank_of(WINDOW)


def aligned(size):
    return (size + ALIGN - 1) // ALIGN * ALIGN


def share_fades(samples, effects, plain):
    """Overlap whole silent blocks at the join of two plain PCM fade tails.

    The first variant starts at the beginning and the second ends at the end (main.c
    portPlaySfxNow). Each still plays release_bytes samples, even an entirely silent one.
    Leave files with another user alone: it might need the full, unshared layout.
    """
    users = Counter(effect['file'] for effect in effects)
    packed = samples.copy()
    for effect in effects:
        name = effect['file']
        if name not in plain or users[name] != 1 or len(effect.get('release_phases', ())) != 2:
            continue
        size = effect['release_bytes']
        data = samples[name]
        if size <= 0 or size % ALIGN or len(data) != 2 * size:
            raise ValueError('Invalid PCM fade-release bank')
        first, second = data[:size], data[size:]
        silence = min(size - len(first.rstrip(b'\0')), size - len(second.lstrip(b'\0')))
        overlap = silence // ALIGN * ALIGN
        if overlap:
            packed[name] = first + second[overlap:]
    return packed


def skip_ops(ops):
    """The commands that may skip the next one, so a walk has to follow both sides: a choice's
    option and the gates of a way (a later play's persistent flag, a working flag the runtime
    carries). Missing one leaves the code past it unwalked."""
    return {ops[name] for name in ('PORT_ON_CHOICE', 'PORT_IF_FLAG', 'PORT_IF_WORK', 'PORT_IF_NOT_WORK')
            if name in ops}


def plays(program, ops):
    """(ids in the order the runtime first plays them, ids played as a layer).

    Follows the program like the runtime: GOTO jumps, a choice's option or a gate may skip the next
    command (both sides are walked, skip_ops), END stops.
    """
    skips = skip_ops(ops)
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
            elif op in skips:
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
    play, goto, skips = ops['PORT_SFX_PLAY'], ops['GOTO'], skip_ops(ops)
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
                if op in skips:
                    work.append(pc + 4)
                pc += 2
    return pairs


def crowded(program, ops, slots, loops):
    """The sounds one way can play beside another while the music plays, or beside two others.

    The Z80 mixes the music's frames and every sounding PCM channel in turn, and a sound kept as
    codes (pcm_vq.py) takes it longer than a plain one: with the music, one sound at a time keeps up
    either way, but two at once delay the music's frames, several times more with codes (akiyan/SGDK
    XGM2_playPackedPCMEx: 3.6 s of two sounds over a song delayed 7-13 frames plain, 45-67 as codes).
    Those sounds stay plain.

    slots: {id: the slot it plays on (sfx_slot)}; a layer (bit 15 of the id) plays on slot 2. loops:
    the ids that loop. The walk follows the program like plays(), with what sounds on each slot and
    whether the music plays: BGM starts it, BGMSTOP stops it, a fade goes on until the fade's wait or
    the next barrier (close_plays'); a sound plays until it is stopped or replaced on its slot, and one
    that does not loop also ends at a barrier.
    """
    play, stop, goto = ops['PORT_SFX_PLAY'], ops['PORT_SFX_STOP'], ops['GOTO']
    barriers = {ops[name] for name in ('CLEAR', 'KEYWAIT', 'PORT_SFX_WAIT', 'PORT_BGM_WAIT',
                                       'PORT_CHOICE', 'PORT_CULPRIT', 'PORT_CREDITS')
                if name in ops}
    fades = {ops[name] for name in ('BGMFADE', 'BGMFADEOUT_FRAMES') if name in ops}
    # a choice's option and a flag may skip the next command: both ways are walked
    skips = skip_ops(ops)
    out, seen = set(), set()
    work = [(0, 0, (None, None, None))]     # pc, music (0 off, 1 on, 2 fading), the slots' sounds
    while work:
        pc, music, sounding = work.pop()
        while 0 <= pc < len(program) - 1 and (pc, music, sounding) not in seen:
            seen.add((pc, music, sounding))
            op, arg = program[pc], program[pc + 1]
            if op == ops['END']:
                break
            if op == ops['BGM']:
                music = 1
            elif op == ops['BGMSTOP'] or op == ops.get('PORT_BGM_FADE_WAIT'):
                music = 0
            elif op in fades:
                music = 2 if music else 0
            elif op == play:
                sound = arg & 0x7FFF
                slot = 2 if arg & 0x8000 else slots[sound]
                sounding = tuple(sound if i == slot else other for i, other in enumerate(sounding))
            elif op == stop:
                sounding = tuple(None if other == arg else other for other in sounding)
            elif op in barriers:
                sounding = tuple(other if other in loops else None for other in sounding)
                music = 1 if music == 1 else 0
            playing = [sound for sound in sounding if sound is not None]
            if len(playing) >= 3 or (music and len(playing) >= 2):
                out.update(playing)
            if op == goto:
                pc = arg
                continue
            if op in skips:
                work.append((pc + 4, music, sounding))
            pc += 2
    return out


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


def pieces(groups, samples, vq=frozenset()):
    """The groups as the packing places them: a group larger than a page is cut, in its order, into
    runs that each fit in one (report's group_crossings says where)."""
    out = []
    for group in groups:
        if room(group, samples, vq) <= PAGE_BYTES:
            out.append(list(group))
            continue
        run = []
        for name in group:
            if run and room(run + [name], samples, vq) > PAGE_BYTES:
                out.append(run)
                run = []
            run.append(name)
        out.append(run)
    return out


def layout(names, samples, vq=frozenset()):
    """Where ``names`` go in a page: (the bytes they take, {name: page offset}).

    The sounds kept as codes (``vq``, pcm_vq.py) come first, in their order, half their size, and a
    codebook opens each 32 KB bank their codes are in; the other sounds follow, in their order. Each
    sound starts block-aligned.
    """
    at, places = 0, {}
    for name in [name for name in names if name in vq] + [name for name in names if name not in vq]:
        at = aligned(at)
        if name in vq:
            if at % pcm_vq.BANK == 0:
                at += pcm_vq.BOOK
            places[name] = at
            at = pcm_vq.code_end(at, len(samples[name]) // 2)
        else:
            places[name] = at
            at += len(samples[name])
    return at, places


def room(names, samples, vq=frozenset()):
    """The bytes ``names`` take from the start of a page (layout)."""
    return layout(names, samples, vq)[0]


def fill(parts, samples, way, vq=frozenset()):
    """The pages (lists of names) that one way of filling them makes of ``parts``.

    next: in the order given, and a page is closed for good when a part does not fit, so the sounds
    the route plays one after another stay in one page. first: in the order given, each part into the
    first page it fits in. decreasing: the same, the largest parts first.
    """
    if way == 'decreasing':
        parts = sorted(parts, key=lambda part: -room(part, samples, vq))
    pages = []
    for part in parts:
        open_pages = pages[-1:] if way == 'next' else pages
        for page in open_pages:
            if room(page + part, samples, vq) <= PAGE_BYTES:
                page.extend(part)
                break
        else:
            pages.append(list(part))
    return pages


WAYS = ('next', 'first', 'decreasing')


def crossings(pages, order):
    """How many times the play order goes from one page to another."""
    where = {name: i for i, page in enumerate(pages) for name in page}
    names = [name for name in order if name in where]
    return sum(where[a] != where[b] for a, b in zip(names, names[1:]))


def pack(samples, order, window=WINDOW, first_bank=None, together=(), vq=frozenset(), original=None):
    """Lay the samples out in pages and return (pages, places).

    samples: {name: bytes} to put in ``window``. order: the names the route plays first
    at the front; the rest follow in name order. places: {name: (page, window address)}.
    The groups of ``together`` (units) are placed whole. Every way of filling (fill, WAYS) is tried,
    and the one with the fewest pages wins, then the one whose play order crosses pages least, then
    the earlier way: next fit, which keeps the sounds the route plays one after another in one page,
    stays where it costs no page. Next fit alone left a page half empty in each window (2026-12-09:
    the ambiences took 3 pages for 1,046,272 bytes and the one-shots 4 for 1,526,272): a page it
    closes keeps the room the next group did not fit in. The runtime switches a window only once
    what sounds in it has stopped (main.c pcmReady), so the order is not what makes it safe.

    ``first_bank`` is where this window's pages begin in the ROM file, which is the page
    number the runtime writes to the window's register. It defaults to the window's own
    offset, which is where the first window's pages start; the pages of a later window
    follow the earlier windows' (compile_port.py).

    The sounds of ``vq`` are kept as codes (layout, pcm_vq.py): a place is then where its first
    code is. Choose pages before sharing silence (``original``), so the page switches and the
    grouping of codes into banks do not change. The plain sounds follow all codes in each page.
    """
    if first_bank is None:
        first_bank = first_bank_of(window)
    names = [name for name in order if name in samples]
    names += sorted(name for name in samples if name not in names)
    for name in names:
        if len(samples[name]) > PAGE_BYTES:
            raise ValueError(f'PCM sample {name} exceeds one mapper page')
    plan = samples if original is None else original
    parts = pieces(units(names, together), plan, vq)
    layouts = [fill(parts, plan, way, vq) for way in WAYS]
    best = min(range(len(WAYS)), key=lambda i: (len(layouts[i]), crossings(layouts[i], order), i))
    pages, places = [], {}
    for i, members in enumerate(layouts[best]):
        bank = first_bank + i
        if bank > MAX_BANK:
            raise ValueError('Mapper pages exceed the six-bit page registers')
        size, offsets = layout(members, samples, vq)
        page = bytearray(size)
        for name, at in offsets.items():
            places[name] = (bank, window + at)
            if name not in vq:
                page[at:at + len(samples[name])] = samples[name]
        pcm_vq.write(page, {name: (at, samples[name]) for name, at in offsets.items() if name in vq})
        pages.append(page)
    return pages, places


def page_count(samples, order, together=(), vq=frozenset()):
    """How many pages pack lays ``samples`` out in."""
    names = [name for name in order if name in samples]
    names += sorted(name for name in samples if name not in names)
    parts = pieces(units(names, together), samples, vq)
    return min(len(fill(parts, samples, way, vq)) for way in WAYS) if parts else 0


def fixed_cost(names, samples):
    """The bytes ``names`` take from the fixed area: each is a resource aligned to ALIGN (sfx.res)."""
    return sum(len(samples[name]) + ALIGN for name in names)


def cheapest(samples, order, together=(), vq=frozenset()):
    """The sounds whose leaving takes the window a page down for the fewest bytes of the fixed area,
    and those bytes: ``(bytes, names)``, or None when the window has no page to give. A group of
    ``together`` (units) leaves whole, so the sounds that rather share a page still do; one group or
    two are tried, the cheapest first, and a set too small to free a page is not packed at all.
    A sound kept as codes in the window (``vq``) is a plain sample in the fixed area."""
    pages = page_count(samples, order, together, vq)
    if not pages:
        return None
    total = sum(len(data) // (2 if name in vq else 1) for name, data in samples.items())
    groups = units(sorted(samples), together)
    sets = [tuple(group) for group in groups] + [tuple(a + b) for a, b in combinations(groups, 2)]
    for cost, names in sorted((fixed_cost(names, samples), names) for names in sets):
        if total - sum(len(samples[name]) // (2 if name in vq else 1) for name in names) \
                > (pages - 1) * PAGE_BYTES:
            continue
        rest = {name: data for name, data in samples.items() if name not in names}
        if page_count(rest, order, together, vq) < pages:
            return cost, set(names)
    return None


def spare(windows, room):
    """Which sounds of the windows to keep in the fixed area instead, within ``room`` bytes of it.

    windows: {key: (samples, order, together, vq)}. While the room lasts, the window that can give a
    page for the fewest bytes gives it (cheapest). Returns ``(kept, used, offer)``: kept is {key: names},
    used the bytes they take, and offer the bytes the next page would take (None when no window has
    one to give), which is what build_rom compares with the room the first link leaves.
    """
    kept = {key: set() for key in windows}
    used = 0
    while True:
        offers = []
        for key, (samples, order, together, vq) in windows.items():
            rest = {name: data for name, data in samples.items() if name not in kept[key]}
            found = cheapest(rest, order, together, vq)
            if found:
                offers.append((found[0], key, found[1]))
        if not offers:
            return kept, used, None
        cost, key, names = min(offers, key=lambda offer: (offer[0], offer[1]))
        if used + cost > room:
            return kept, used, cost
        kept[key] |= names
        used += cost


def keep_fixed(pages, places, first_bank, fixed, window=WINDOW):
    """Keep page ``fixed[0]`` of a window in the fixed area at address ``fixed[1]``.

    Its sounds are then played from there without a page (NO_PAGE, main.c pcmSelect) and the pages
    after it take the numbers one lower, as the ROM leaves it out (converter/md/build_rom.py
    fixed_pages). Returns the window's pages, the places and the kept page's bytes."""
    if fixed is None:
        return pages, places, b''
    index, address = fixed
    if not 0 <= index < len(pages):
        raise ValueError(f'There is no PCM page {index} to keep in the fixed area')
    kept = bytes(pages[index])
    if address % FIXED_ALIGN or address + len(kept) > FIXED_BYTES:
        raise ValueError(f'PCM page {index} does not fit the fixed area at ${address:06X}')
    moved = {}
    for name, (bank, at) in places.items():
        number = bank - first_bank
        moved[name] = (NO_PAGE, at - window + address) if number == index else (bank - (number > index), at)
    return pages[:index] + pages[index + 1:], moved, kept


def layers(samples, vq=frozenset()):
    """The sounds played as layers as one block at the top of the fixed area: (block, address, places).

    They stay in the fixed area (a layer sounds beside the scene's ambience), and are laid out like a
    window's page (layout), so that those kept as codes (``vq``) have a codebook at the start of each
    32 KB bank: the block starts on one (FIXED_ALIGN), as high as it fits. converter/md/build_rom.py
    puts it there and keeps the linked image and the pages it keeps below it. places: {name: (NO_PAGE,
    address)}. 2026-12-10: as linked resources they were plain, 168,704 bytes."""
    if not samples:
        return b'', FIXED_BYTES, {}
    size, offsets = layout(sorted(samples), samples, vq)
    if size > PAGE_BYTES:
        raise ValueError('The sounds played as layers take more than a page')
    block = bytearray(size)
    for name, at in offsets.items():
        if name not in vq:
            block[at:at + len(samples[name])] = samples[name]
    pcm_vq.write(block, {name: (at, samples[name]) for name, at in offsets.items() if name in vq})
    address = (FIXED_BYTES - size) // FIXED_ALIGN * FIXED_ALIGN
    return bytes(block), address, {name: (NO_PAGE, address + at) for name, at in offsets.items()}


def page_bytes(pages):
    """The pages padded to their full size, as the ROM carries them."""
    return b''.join(bytes(page) + b'\xff' * (PAGE_BYTES - len(page)) for page in pages)


def report(pages, places, order, window=WINDOW, register=REGISTER, first_bank=None, together=(),
           vq=frozenset()):
    """The record of the packing, with the places where the route crosses a page.

    group_crossings are the pairs that would rather sound in one page but did not fit in one: the
    runtime stops the sound and waits a frame there before it switches the window. They come of
    the pairs chaining into groups, so the record says how many sounds the largest group holds
    (largest_group): once that chain is larger than a page, pack has to cut it.
    """
    if first_bank is None:
        first_bank = first_bank_of(window)
    # A sound in the fixed area (keep_fixed) is on no page: the window goes from the sound before it
    # to the one after it.
    fixed = {name for name, place in places.items() if place[0] == NO_PAGE}
    places = {name: place for name, place in places.items() if name not in fixed}
    order = [name for name in order if name not in fixed]
    crossings = []
    for before, after in zip(order, order[1:]):
        if before in places and after in places and places[before][0] != places[after][0]:
            crossings.append([before, after])
    groups = [[before, after] for before, after in together
              if before in places and after in places and places[before][0] != places[after][0]]
    chains = units(sorted(places), together)
    return dict(window=window, page_bytes=PAGE_BYTES, register=register,
                pages=[dict(bank=first_bank + i, bytes=len(page)) for i, page in enumerate(pages)],
                sounds=len(places), bytes=sum(len(page) for page in pages),
                vq_sounds=sorted(name for name in places if name in vq),
                largest_group=max((len(chain) for chain in chains), default=0),
                play_order_crossings=crossings, group_crossings=groups)
