"""Preserve ROM glyph identity while using the existing two-byte renderer transport."""
from collections import Counter
import json
import struct
from pathlib import Path

PUNCTUATION = '　。、，．・：；？！ー―…」』）「『（っゃゅょぁぃぅぇぉ'
SLOTS = 60 * 188
# A byte from SHORT_FIRST up is one of the glyphs the story uses most (SourceFont.short_codes), which
# the renderer looks up in the build's table (novel.c NVL_setShortCodes); every other glyph keeps its
# two bytes. The transport codes' leads stop at 0x9F, and novel.c reads no byte above them otherwise.
SHORT_FIRST = 0xA0
SHORT_COUNT = 0x100 - SHORT_FIRST
# Fixed transport slots consumed by TFB_cursorGlyph; raw ROM identities.
CURSOR_GLYPHS = {0x85FB: 0x06F4, 0x85FC: 0x06E4}

# Layout classes from revision 1.0, DBR=$01 table $BBB3 ($00:A33C).
# 1: opening punctuation deferred at right edge; 0: hanging punctuation.
SOURCE_OPEN = {0x6EB, 0x6DB, 0x6ED, 0x6EF}
SOURCE_CLOSE = {0x6E0, 0x6DF, 0x6EC, 0x6DC, 0x6EE, 0x6F0}

def layout_width(raw, width):
    category = 1 if raw in SOURCE_OPEN else 0 if raw in SOURCE_CLOSE else 2
    return width | (category << 6)



def index(code):
    lead, trail = code >> 8, code & 255
    li = lead - 0x81 if lead <= 0x9F else 31 + lead - 0xE0
    ti = trail - 0x40 if trail <= 0x7E else 63 + trail - 0x80
    if not (0 <= li < 60 and 0 <= ti < 188 and trail != 0x7F):
        raise ValueError('Invalid renderer transport code')
    return li * 188 + ti


def transport(slot):
    li, ti = divmod(slot, 188)
    lead = 0x81 + li if li < 31 else 0xE0 + li - 31
    return (lead << 8) | (0x40 + ti if ti < 63 else 0x80 + ti - 63)


def bdf_rows(path):
    glyphs, code, rows = {}, None, None
    for line in path.read_text().splitlines():
        if line.startswith('ENCODING '): code = int(line.split()[1])
        elif line == 'BITMAP': rows = []
        elif line == 'ENDCHAR':
            if len(rows) != 16: raise ValueError('Expected 16 BDF rows')
            glyphs[code] = rows
            rows = None
        elif rows is not None: rows.append(int(line, 16))
    return glyphs


INK_ROWS = 14


def ink_rows(rows):
    """The glyph's ink as the ROM keeps it: rows 0..13, 16 bits each, bit 15 the left pixel.

    The runtime (textfb.c glyphFrag) makes the shadow and the bold from these, as `render` does."""
    # BDF is bottom-aligned. Move the full maximum 14-row glyph to rows 0..13.
    if any(rows[:2]): raise ValueError('Glyph exceeds the supported 14-row source box')
    if any(row & 3 for row in rows[2:]): raise ValueError('Glyph exceeds the bold and shadow box')
    return rows[2:]


def render(rows, bold):
    """The glyph's 4bpp fragment, 16x16: 15 the ink, 14 its shadow one pixel right, down and down-right."""
    ink_rows(rows)
    ink = set()
    for y, row in enumerate(rows[2:]):
        for x in range(16):
            if row & (1 << (15-x)):
                ink.add((x, y))
                if bold: ink.add((x+1, y))
    shadow = {(x+dx, y+dy) for x, y in ink for dx, dy in ((1, 0), (0, 1), (1, 1))}
    pixels = [15 if (x, y) in ink else 14 if (x, y) in shadow else 0 for y in range(16) for x in range(16)]
    return bytes((pixels[i] << 4) | pixels[i+1] for i in range(0, 256, 2))


class SourceFont:
    def __init__(self, root, synthetic):
        assets = root / 'assets/font'
        self.rows = bdf_rows(assets / 'kamaitachi_rom_font.bdf')
        self.meta = {g['code']: g for g in json.loads((assets / 'kamaitachi_font_metadata.json').read_text())}
        self.rows[0] = [0] * 16
        self.meta[0] = dict(width=8)
        cm = {c: int(v, 16) for c, v in json.loads((assets / 'charmap/kamaitachi_charmap_full.json').read_text()).items()}
        cm['　'] = 0
        synthetic = set(synthetic.replace('\n', '')) | {c for c in PUNCTUATION if c in cm}
        missing = synthetic - set(cm)
        if missing: raise ValueError(f'Missing source UI glyph mapping: {sorted(missing)}')
        self.ui = {int.from_bytes(c.encode('shift_jis'), 'big'): cm[c] for c in synthetic}
        self.ui.update({code: raw for code, raw in CURSOR_GLYPHS.items() if raw in self.rows})
        self.reserved = set(self.ui)
        self.mapping = {0: 0x8140}
        # Keep the punctuation/small-kana transport codes recognized by novel.c.
        for char in PUNCTUATION:
            if char in cm:
                self.mapping[cm[char]] = int.from_bytes(char.encode('shift_jis'), 'big')
        slot = 7 * 188
        for raw in sorted(self.rows):
            if raw in self.mapping: continue
            while transport(slot) in self.reserved: slot += 1
            if slot >= 31 * 188: raise ValueError('Transport space exhausted')
            self.mapping[raw] = transport(slot)
            slot += 1
        self.used = set()
        self.root = root

    def codes(self, runs):
        """What the renderer reads for these runs, unit by unit: a control byte or its argument (below
        0x80) or a glyph's two-byte code."""
        for run in runs:
            if isinstance(run, str):
                for char in run:
                    data = char.encode('shift_jis')
                    if len(data) == 1 and data[0] >= 0x80:
                        raise ValueError(f'{char!r} is a byte the renderer would read as a glyph')
                    yield data[0] if len(data) == 1 else int.from_bytes(data, 'big')
            else:
                for raw in run:
                    if raw not in self.mapping: raise ValueError(f'Missing original glyph {raw}')
                    self.used.add(raw)
                    yield self.mapping[raw]

    def short_codes(self, texts):
        """{code: byte}: the SHORT_COUNT glyphs these texts (lists of runs) use most, as one byte each.

        Most of the story's text is a few kana and marks (in the 2026-12-09 build the 96 most used
        glyphs were 82% of 293,000), so a byte for those takes about 40% off the story's text."""
        counts = Counter(code for runs in texts for code in self.codes(runs) if code > 0xFF)
        ranked = sorted(counts, key=lambda code: (-counts[code], code))[:SHORT_COUNT]
        return {code: SHORT_FIRST + i for i, code in enumerate(sorted(ranked))}

    def runs_bytes(self, runs, short=None):
        """The bytes the renderer reads for these runs, without the C literal around them.

        The story's text is no longer a C array: it goes to a mapper page (scripts/story_banks.py),
        so the bytes themselves are what the packer needs. `encode_runs` writes the same bytes as a
        literal, for the tables that are still compiled in. short: {code: byte} of the glyphs written
        as one byte (short_codes), for the text the renderer reads with that table."""
        result = bytearray()
        for code in self.codes(runs):
            if code <= 0xFF: result.append(code)
            elif short and code in short: result.append(short[code])
            else: result.extend(code.to_bytes(2, 'big'))
        return bytes(result)

    def encode_runs(self, runs):
        return '"' + ''.join(f'\\x{b:02x}' for b in self.runs_bytes(runs)) + '"'

    def write(self, output):
        glyphs, widths = {}, bytearray(SLOTS)
        for code, raw in sorted(self.ui.items()):
            idx = index(code)
            glyphs[idx] = self.rows[raw]
            widths[idx] = layout_width(raw, self.meta[raw]['width'])
        for raw in sorted(self.used):
            idx = index(self.mapping[raw])
            glyphs[idx] = self.rows[raw]
            widths[idx] = layout_width(raw, self.meta[raw]['width'])
        blob = bytearray()
        # Omit the unused tail. Keep gaps between the assigned transport slots.
        slots = max(glyphs) + 1
        indices = [0xFFFF] * slots
        for slot, (idx, rows) in enumerate(sorted(glyphs.items())):
            indices[idx] = slot
            blob.extend(struct.pack(f'>{INK_ROWS}H', *ink_rows(rows)))
        (output / 'font12_1bpp.bin').write_bytes(blob)
        (output / 'font12_idx.bin').write_bytes(struct.pack(f'>{slots}H', *indices))
        (output / 'font12_w.bin').write_bytes(widths[:slots])
        return dict(original_glyphs=len(self.used), font_bytes=len(blob), transport='renderer-two-byte-slots',
                    original_to_transport={str(g):self.mapping[g] for g in sorted(self.used)})
