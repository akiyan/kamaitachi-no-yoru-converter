#!/usr/bin/env python3
"""The Chunsoft logo that the SFC shows after power-on, from the ROM's own code.

The logo is a self-contained engine in bank $02 (entry $02:D7ED, NMI part
$02:DF63). This module runs it in the Python 65816 core (cpu65816.py) on a
minimal SFC bus (sfc_bus.py) and records what the PPU holds after every
frame: BG1 (mode 3, 256 colors) in VRAM, CGRAM, OAM, INIDISP and the HDMA
table that slides the lettering. No emulator runs; see docs/boot-sequence.md.

Display timing, checked frame by frame against the source: CGRAM, OAM and
brightness become visible one frame after they are recorded (the NMI uploads
them), while the HDMA table is rewritten during the frame that shows it.
Screen row y shows BG1 row y + 1 (VOFS 0) and uses HDMA line y.
"""
from cpu65816 import CPU, Stop, M, X, _rtl
from sfc_bus import Bus

ENTRY = 0x02D7ED
NMI = 0x02DF63
FRAME_YIELD = 0x008144          # JSL target: BRK #$00 hands one frame to the scheduler
RETURN_ENTRY = 0xFF0000
RETURN_NMI = 0xFE0000
HDMA_CHANNEL = 4
LINES = 224
# Measured on the source (MesenCE, no input): the first recorded logo frame
# becomes visible at power-on frame 47, and the logo routine returns after
# the last recorded frame.
FIRST_DISPLAY_FRAME = 47
# Measured on the source as well (power-on frames; SFC loading times, not ROM data):
LAUNCHER_FRAME = 400            # the power-on launcher's first command (the copyright picture)
TITLE_FRAME = 691               # first visible title frame (brightness 1) without input
LOGO_SKIP_FADE = 3              # a button in the logo's last hold: first darker frame after the press
LOGO_SKIP_SCREEN = 67           # ... and the bookmark screen after the first black frame
LAUNCHER_SKIP_CUT = 7           # a button while the copyright is held: forced blank after the press
LAUNCHER_SKIP_SCREEN = 107      # ... and the bookmark screen after the press


# Immediates of the logo's last hold, checked against their instructions.
HOLD = (0x02D87E, 0xA2, b'\x20\x90\xD8')    # LDX #n / JSR $D890: hold n frames; a button ends it
FADE = (0x02E140, 0xA0, b'\x20\x09\xE1')    # LDY #n / JSR $E109: n brightness steps, one per frame


def _immediate(rom, spec):
    address, opcode, after = spec
    bus = Bus(rom)
    code = bytes(bus.read(address + i) for i in range(2 + len(after)))
    if code[0] != opcode or code[2:] != after:
        raise ValueError(f'Unexpected boot logo code at ${address:06X}')
    return code[1]


def hold_frames(rom):
    return _immediate(rom, HOLD)


def fade_steps(rom):
    return _immediate(rom, FADE)


def fade_out_start(frames):
    """Index of the first displayed frame of the closing fade (after the last full-bright frame)."""
    last = max(i for i, f in enumerate(frames) if f['brightness'] == 15)
    return last + 1


def _check_code(rom):
    # LDA #$1800 / TCD at the entry and NMI routines: the engine this module expects.
    bus = Bus(rom)
    entry = bytes(bus.read(ENTRY + 8 + i) for i in range(4))
    nmi = bytes(bus.read(NMI + i) for i in range(4))
    if entry != b'\xa9\x00\x18\x5b' or nmi != b'\xa9\x00\x18\x5b':
        raise ValueError('Unexpected boot logo code')


def run(rom, max_steps=20_000_000):
    """Return the recorded states, one per frame the logo hands to the scheduler."""
    _check_code(rom)
    bus = Bus(rom)
    cpu = CPU(bus)
    frames = []

    def stop(_):
        raise Stop

    def nmi():
        saved = (cpu.a, cpu.x, cpu.y, cpu.p, cpu.d, cpu.dbr, cpu.pbr, cpu.pc, cpu.s)
        cpu.p &= ~(M | X) & 0xFF
        cpu.push(RETURN_NMI >> 16)
        cpu.push16(0xFFFF)
        cpu.pbr, cpu.pc = NMI >> 16, NMI & 0xFFFF
        cpu.run(cpu.steps + max_steps)
        cpu.a, cpu.x, cpu.y, cpu.p, cpu.d, cpu.dbr, cpu.pbr, cpu.pc, cpu.s = saved

    def frame(c):
        if bus.cpu_regs[0] & 0x80:
            nmi()
        lines = bus.hdma_lines(HDMA_CHANNEL, LINES)
        frames.append(dict(
            inidisp=bus.ppu.get(0x2100, 0x80),
            main_layers=bus.ppu.get(0x212C, 0),
            cgram=bytes(bus.cgram),
            oam=bytes(bus.oam),
            vram=bytes(bus.vram),
            hdma_enabled=lines is not None,
            hdma_table=_hdma_table(bus),
        ))
        _rtl(c)

    cpu.hooks[RETURN_ENTRY] = stop
    cpu.hooks[RETURN_NMI] = stop
    cpu.hooks[FRAME_YIELD] = frame
    cpu.s = 0x1FFF
    cpu.p = 0x30
    cpu.push(RETURN_ENTRY >> 16)
    cpu.push16(0xFFFF)
    cpu.pbr, cpu.pc = ENTRY >> 16, ENTRY & 0xFFFF
    cpu.run(max_steps)
    # Share identical VRAM images between frames.
    previous = None
    for f in frames:
        if previous is not None and f['vram'] == previous:
            f['vram'] = previous
        previous = f['vram']
    return frames


def _hdma_table(bus):
    """HOFS per line from the channel's table, whether or not HDMA is enabled."""
    regs = bus.dma[HDMA_CHANNEL * 16:HDMA_CHANNEL * 16 + 2]
    if regs[0] & 0x47 != 0x02 or regs[1] != 0x0D:
        return None                 # not (yet) BG1HOFS written twice per line from a direct table
    enabled = bus.cpu_regs[0x0C]
    bus.cpu_regs[0x0C] = enabled | 1 << HDMA_CHANNEL
    try:
        lines = bus.hdma_lines(HDMA_CHANNEL, LINES)
    finally:
        bus.cpu_regs[0x0C] = enabled
    if not lines or not all(lines):
        return None
    return [(lo | hi << 8) & 0x3FF for lo, hi in lines]


def display(frames):
    """Per displayed frame: the state the screen shows (see the module docstring)."""
    result = []
    for n in range(1, len(frames) + 1):
        shown = frames[n - 1]
        table = frames[min(n, len(frames) - 1)]['hdma_table']
        result.append(dict(
            frame=FIRST_DISPLAY_FRAME + n - 1,
            brightness=0 if shown['inidisp'] & 0x80 else shown['inidisp'] & 0x0F,
            main_layers=shown['main_layers'],
            cgram=shown['cgram'],
            oam=shown['oam'],
            vram=shown['vram'],
            hofs=table if shown['hdma_enabled'] and table else None,
        ))
    return result


# Rendering ---------------------------------------------------------------------
BG1_MAP = 0x0000        # 64x64 entries (four 32x32 screens), $2107 = $03
BG1_CHR = 0x2000        # 8bpp tiles, $210B = $11
OBJ_BASE = 0xC000       # $2101 = $03: 8x8 and 16x16 sprites
OBJ_SECOND = 0x2000


def planar(vram, base, index, bpp):
    """One 8x8 tile as rows of color indices."""
    import numpy as np
    off = (base + index * 8 * bpp) & 0xFFFF
    data = np.frombuffer(bytes(vram[off:off + 8 * bpp]), dtype=np.uint8)
    pixels = np.zeros((8, 8), dtype=np.int32)
    shifts = (7 - np.arange(8))[None, :]
    for plane in range(bpp):
        rows = data[(plane // 2) * 16 + plane % 2:(plane // 2) * 16 + 16:2]
        pixels |= ((rows[:, None] >> shifts) & 1).astype(np.int32) << plane
    return pixels


def bg1_layers(vram):
    """BG1 as a 512x512 array of CGRAM indices and a same-size tile priority mask."""
    import numpy as np
    index = np.zeros((512, 512), dtype=np.int32)
    priority = np.zeros((512, 512), dtype=bool)
    cache = {}
    for ty in range(64):
        for tx in range(64):
            off = BG1_MAP + ((tx // 32) + (ty // 32) * 2) * 0x800 + ((ty % 32) * 32 + tx % 32) * 2
            entry = vram[off] | vram[off + 1] << 8
            tile = cache.get(entry & 0x3FF)
            if tile is None:
                tile = cache[entry & 0x3FF] = planar(vram, BG1_CHR, entry & 0x3FF, 8)
            if entry & 0x4000:
                tile = tile[:, ::-1]
            if entry & 0x8000:
                tile = tile[::-1, :]
            index[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8] = tile
            priority[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8] = bool(entry & 0x2000)
    return index, priority


def sprites(oam):
    """Visible sprites, front first: dict(x, y, size, name, palette, priority, hflip, vflip)."""
    result = []
    for i in range(128):
        x, y, name, attr = oam[4 * i:4 * i + 4]
        high = (oam[512 + i // 4] >> (2 * (i % 4))) & 3
        x |= (high & 1) << 8
        if x >= 256:
            x -= 512
        size = 16 if high & 2 else 8
        if y >= 224 and y + size <= 256:
            continue
        result.append(dict(index=i, x=x, y=y, size=size, name=name | (attr & 1) << 8, palette=(attr >> 1) & 7,
                           priority=(attr >> 4) & 3, hflip=bool(attr & 0x40), vflip=bool(attr & 0x80)))
    return result


def sprite_pixels(vram, sprite):
    """The sprite's size x size color indices (0 = transparent), flips applied."""
    import numpy as np
    size, name = sprite['size'], sprite['name']
    pixels = np.zeros((size, size), dtype=np.int32)
    for cy in range(size // 8):
        for cx in range(size // 8):
            n = ((name & 0xF0) + cy * 16) | ((name + cx) & 0x0F)
            base = OBJ_BASE + (OBJ_SECOND if name & 0x100 else 0)
            pixels[cy * 8:cy * 8 + 8, cx * 8:cx * 8 + 8] = planar(vram, base, n & 0xFF, 4)
    if sprite['hflip']:
        pixels = pixels[:, ::-1]
    if sprite['vflip']:
        pixels = pixels[::-1, :]
    return pixels


def compose(state, layers=None):
    """The visible 256x224 picture as CGRAM indices (BG1 0-255, OBJ 128-255) and the BG part alone."""
    import numpy as np
    index, priority = layers if layers is not None else bg1_layers(state['vram'])
    rows = (np.arange(LINES) + 1) & 511
    hofs = np.array(state['hofs'] if state['hofs'] else [0] * LINES)
    cols = (np.arange(256)[None, :] + hofs[:, None]) & 511
    bg = index[rows[:, None], cols]
    front = priority[rows[:, None], cols] & (bg != 0)
    picture = bg.copy()
    if state['main_layers'] & 0x10:
        for s in reversed(sprites(state['oam'])):
            pixels = sprite_pixels(state['vram'], s)
            for yy in range(s['size']):
                y = (s['y'] + yy) & 255
                if y >= LINES:
                    continue
                for xx in range(s['size']):
                    x = s['x'] + xx
                    v = pixels[yy, xx]
                    if v and 0 <= x < 256 and (s['priority'] >= 2 or not front[y, x]):
                        picture[y, x] = 128 + s['palette'] * 16 + v
    if not state['main_layers'] & 0x01:
        bg[:] = 0
    return picture, bg


def colors(cgram):
    """CGRAM as an (256, 3) array of 5-bit RGB."""
    import numpy as np
    words = np.frombuffer(cgram, dtype='<u2').astype(np.int32)
    return np.stack([words & 31, (words >> 5) & 31, (words >> 10) & 31], axis=1)
