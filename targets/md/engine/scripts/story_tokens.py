"""Runs of glyphs the story repeats, each written as one code (novel.c NVL_setTokens).

The story's text is mostly a few kana and marks in the same runs ("った", "ている", the names), so
after its most used glyphs became a byte each the runs it repeats are what is left to take. Byte
pair encoding finds them: the pair of neighbouring glyphs or runs the text holds most often becomes
one run, again and again. A run's glyphs are kept once, in a table at the start of the story's
window pages (story_banks.new_page), and the text names the run by a two-byte code no glyph has
(port_font.SourceFont.token_codes): the renderer reads the run's glyphs there and comes back after
the code, as it does for a name (novel.c nvlNameReturn).

The byte codes then go to what the text uses most, glyphs and runs alike, so the number of runs is
chosen by what the whole costs: the text, the runs' glyphs and their offsets (2026-12-10: 394,912
bytes of text became 300,062 with 1,585 runs).

Only glyphs make a run: a control byte (below 0x80) and the bytes after it never go in one, so the
renderer meets them where they were. A run's own glyphs are written as glyphs, never as runs, so
reading one never nests.
"""
import heapq
from collections import Counter

from port_font import SHORT_COUNT, index      # SHORT_COUNT: the byte codes from 0xA0

OFFSET_BYTES = 2            # a run's offset in the table
TOKEN_BASE = 0x10000        # ids above every glyph code for the runs being made


def glyph_runs(items):
    """Each item (a list of units: a control byte below 0x100 or a glyph code above 0xFF) as its
    pieces: a control byte alone, or a run of glyph codes as a list. Returns (pieces, runs): pieces
    holds a control byte or the index of a run in runs."""
    pieces, runs = [], []
    for item in items:
        out, run = [], None
        for unit in item:
            if unit <= 0xFF:
                run = None
                out.append(('c', unit))
            else:
                if run is None:
                    run = []
                    out.append(('r', len(runs)))
                    runs.append(run)
                run.append(unit)
        pieces.append(out)
    return pieces, runs


class Merger:
    """Byte pair encoding over glyph runs, one merge at a time, in a fixed order: the most frequent
    pair first, the lowest ids of equal ones, positions left to right."""

    def __init__(self, runs):
        self.sym, self.nxt, self.prv, self.starts = [], [], [], []
        for run in runs:
            self.starts.append(len(self.sym))
            for k, unit in enumerate(run):
                self.sym.append(unit)
                self.prv.append(len(self.sym) - 2 if k else -1)
                self.nxt.append(len(self.sym) if k + 1 < len(run) else -1)
        self.alive = [True] * len(self.sym)
        self.counts, self.places, self.heap = Counter(), {}, []
        self.units = Counter(self.sym)
        self.parts = {}
        for i in range(len(self.sym)):
            if self.nxt[i] >= 0:
                self._add((self.sym[i], self.sym[self.nxt[i]]), i)
        for pair, count in self.counts.items():
            heapq.heappush(self.heap, (-count, pair))

    def _add(self, pair, i):
        self.counts[pair] += 1
        self.places.setdefault(pair, set()).add(i)

    def _remove(self, pair, i):
        self.counts[pair] -= 1
        self.places[pair].discard(i)

    def best(self):
        """(count, pair) of the most frequent pair, or None."""
        while self.heap:
            count, pair = self.heap[0]
            if self.counts.get(pair, 0) == -count and count:
                return -count, pair
            heapq.heappop(self.heap)
        return None

    def merge(self, pair, new):
        a, b = pair
        self.parts[new] = pair
        changed = set()
        for i in sorted(self.places.get(pair, ())):
            j = self.nxt[i]
            if not self.alive[i] or j < 0 or self.sym[i] != a or self.sym[j] != b:
                continue
            p, n = self.prv[i], self.nxt[j]
            if p >= 0:
                self._remove((self.sym[p], a), p)
                changed.add((self.sym[p], a))
            self._remove(pair, i)
            if n >= 0:
                self._remove((b, self.sym[n]), j)
                changed.add((b, self.sym[n]))
            self.sym[i] = new
            self.alive[j] = False
            self.nxt[i] = n
            if n >= 0:
                self.prv[n] = i
            self.units[a] -= 1
            self.units[b] -= 1
            self.units[new] += 1
            if p >= 0:
                self._add((self.sym[p], new), p)
                changed.add((self.sym[p], new))
            if n >= 0:
                self._add((new, self.sym[n]), i)
                changed.add((new, self.sym[n]))
        changed.add(pair)
        for c in changed:
            if self.counts.get(c, 0) > 0:
                heapq.heappush(self.heap, (-self.counts[c], c))

    def glyphs(self, unit):
        """The glyph codes a unit stands for."""
        out, stack = [], [unit]
        while stack:
            u = stack.pop()
            if u in self.parts:
                stack += reversed(self.parts[u])
            else:
                out.append(u)
        return tuple(out)

    def runs(self):
        """Every run as its units: a glyph code, or a tuple of glyph codes for a merged unit."""
        out = []
        for start in self.starts:
            run, i = [], start
            while i >= 0:
                u = self.sym[i]
                run.append(u if u < TOKEN_BASE else self.glyphs(u))
                i = self.nxt[i]
            out.append(run)
        return out


def cost(units, glyphs, short_count=SHORT_COUNT):
    """The bytes the text and the runs' table take for these unit counts ({unit: count}, a unit a
    glyph code or a run id) and the glyphs of each run id ({id: tuple})."""
    ranked = sorted((u for u, n in units.items() if n > 0), key=lambda u: (-units[u], u))
    short = set(ranked[:short_count])
    text = sum(n * (1 if u in short else 2) for u, n in units.items() if n > 0)
    table = sum(sum(1 if g in short else 2 for g in glyphs[u]) + 1 + OFFSET_BYTES
                for u, n in units.items() if n > 0 and u >= TOKEN_BASE)
    return text + table


def tokenize(items, token_count, short_count=SHORT_COUNT, step=50):
    """items as pieces with the runs merged (glyph_runs' pieces, and the runs with each unit a glyph
    code or a tuple of glyphs), at the number of merges that costs least while the runs in use fit
    the token_count codes there are. Returns (pieces, runs)."""
    pieces, runs = glyph_runs(items)

    def merged(rounds):
        merger, made = Merger(runs), 0
        best = (cost(merger.units, {}, short_count), 0)
        while made < rounds:
            found = merger.best()
            if found is None or found[0] < 2:
                break
            merger.merge(found[1], TOKEN_BASE + made)
            made += 1
            if rounds == LIMIT and made % step == 0:
                used = [u for u, n in merger.units.items() if n > 0 and u >= TOKEN_BASE]
                if len({merger.glyphs(u) for u in used}) > token_count:
                    break
                glyphs = {u: merger.glyphs(u) for u in used}
                best = min(best, (cost(merger.units, glyphs, short_count), made))
        return merger, best

    LIMIT = 1 << 30
    _, (_, rounds) = merged(LIMIT)
    merger, _ = merged(rounds)
    return pieces, merger.runs()


def encode(items, token_codes, short_count=SHORT_COUNT, short_first=0xA0):
    """The story's text with its repeated runs as codes.

    items: each a list of units (font.codes: a control byte below 0x80 or a glyph code above 0xFF).
    token_codes: the two-byte codes free for runs, in order (font.token_codes). Returns a dict:
    ``items`` the bytes of each item; ``short`` the code each byte from short_first stands for (a
    glyph's or a run's); ``table`` the runs' table: a big-endian u16 for every transport slot from
    ``first`` to ``last`` (port_font.index), the place of that slot's run in the table or 0 where no
    run is (a glyph the font reserved there), then each run's glyphs, NUL terminated; and ``runs``
    their number."""
    pieces, runs = tokenize(items, len(token_codes), short_count)
    counts = Counter(u for run in runs for u in run)

    def order(u):
        return (1, u) if isinstance(u, tuple) else (0, (u,))
    short = sorted(sorted(counts, key=lambda u: (-counts[u], order(u)))[:short_count], key=order)
    tokens = sorted((u for u in counts if isinstance(u, tuple)), key=lambda t: (-counts[t], t))
    if len(tokens) > len(token_codes):
        raise ValueError('More runs than free codes')
    code_of = {t: token_codes[n] for n, t in enumerate(tokens)}
    byte_of = {u: short_first + i for i, u in enumerate(short)}

    def unit_bytes(u):
        if u in byte_of:
            return bytes([byte_of[u]])
        return (code_of[u] if isinstance(u, tuple) else u).to_bytes(2, 'big')

    out = []
    for item in pieces:
        data = bytearray()
        for kind, value in item:
            if kind == 'c':
                data.append(value)
            else:
                for u in runs[value]:
                    data += unit_bytes(u)
        out.append(bytes(data))
    table, first, last = bytearray(), None, None
    if tokens:
        first, last = index(token_codes[0]), index(code_of[tokens[-1]])
        table = bytearray(2 * (last - first + 1))
        for t in tokens:
            at, slot = len(table), index(code_of[t]) - first
            if at > 0xFFFF:
                raise ValueError("The runs' table exceeds the u16 offsets")
            table[2 * slot:2 * slot + 2] = at.to_bytes(2, 'big')
            for g in t:
                table += bytes([byte_of[g]]) if g in byte_of else g.to_bytes(2, 'big')
            table.append(0)
    return dict(items=out, short=[code_of[u] if isinstance(u, tuple) else u for u in short],
                table=bytes(table), first=first, last=last, runs=len(tokens))
