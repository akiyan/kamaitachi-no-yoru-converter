#!/usr/bin/env python3
"""Sound effects kept as codes: a byte names a pair of samples in the codebook of its 32 KB bank.

The XGM2 driver of the SGDK fork (akiyan/SGDK, XGM2_playPackedPCMEx) plays a sample stored as codes.
Each byte names a pair of 8-bit samples in the 512-byte codebook that opens the 32 KB ROM bank the code
is in: the first samples of the 256 pairs at bank offset $000, the second ones at $100. The codes skip
that codebook, so a sound that crosses into the next bank goes on 512 bytes into it. A sound takes half
its bytes, and each bank its codes are in 512 more (pcm_banks.layout lays the pages out).

A bank's codebook is made from the pairs of the codes in it, by k-means in whole numbers so that the
build makes the same bytes on every machine. Which sounds are kept as codes is pcm_banks.crowded's
and compile_port.py's to say: the Z80 takes longer over a code than over a sample, which is too much
when two sounds play beside the music (docs/rom-layout.md).
"""
import numpy as np

BANK = 0x8000                       # what the Z80 sees of the ROM at a time
BOOK = 0x200                        # the codebook that opens a bank with codes
ENTRIES = 256
ROUNDS = 16


def pairs_of(data):
    """The samples of ``data`` (signed bytes, an even count) as pairs: shape (n, 2), int64."""
    if len(data) % 2:
        raise ValueError('A sound kept as codes needs an even number of samples')
    return np.frombuffer(bytes(data), np.int8).astype(np.int64).reshape(-1, 2)


def nearest(values, book):
    """The index of the entry of ``book`` nearest to each pair of ``values`` (the first one on a tie)."""
    out = np.empty(len(values), np.int64)
    norms = (book * book).sum(1)
    for start in range(0, len(values), 4096):
        chunk = values[start:start + 4096]
        distance = (chunk * chunk).sum(1)[:, None] - 2 * chunk @ book.T + norms[None, :]
        out[start:start + 4096] = distance.argmin(1)
    return out


def centroids(values, counts, group, book):
    """Each group's weighted mean, rounded to the nearest whole number. A group left empty takes the
    pair that its entry fits worst (the heaviest error first), so every entry stays in use."""
    weight = np.bincount(group, counts, ENTRIES).astype(np.int64)
    out = np.zeros((ENTRIES, 2), np.int64)
    for axis in range(2):
        total = np.bincount(group, counts * values[:, axis], ENTRIES).astype(np.int64)
        used = weight > 0
        out[used, axis] = (2 * total[used] + weight[used]) // (2 * weight[used])
    empty = np.flatnonzero(weight == 0)
    if len(empty):
        fit = book if book is not None else out
        error = counts * ((values - fit[group]) ** 2).sum(1)
        worst = np.argsort(-error, kind='stable')
        out[empty] = values[worst[:len(empty)]]
    return out


def codebook(pairs):
    """The 256 pairs (int64, shape (256, 2)) that stand for ``pairs`` best.

    k-means on the distinct pairs weighted by their counts. It starts from the pairs in the order of
    their sum (two samples in a row lie near the diagonal) cut into 256 runs of the same weight.
    """
    values, counts = np.unique(pairs, axis=0, return_counts=True)
    if len(values) <= ENTRIES:
        book = np.zeros((ENTRIES, 2), np.int64)
        book[:len(values)] = values
        return book
    order = np.lexsort((values[:, 1], values[:, 0], values.sum(1)))
    values, counts = values[order], counts[order]
    cumulative = np.cumsum(counts)
    group = np.minimum((cumulative - 1) * ENTRIES // cumulative[-1], ENTRIES - 1)
    book = centroids(values, counts, group, None)
    for _ in range(ROUNDS):
        better = centroids(values, counts, nearest(values, book), book)
        if np.array_equal(better, book):
            break
        book = better
    return book


def encode(pairs, book):
    """The codes of ``pairs`` against ``book`` (uint8)."""
    values, inverse = np.unique(pairs, axis=0, return_inverse=True)
    return nearest(values, book)[inverse.reshape(-1)].astype(np.uint8)


def runs(at, codes):
    """The pieces the codes of a sound laid from page offset ``at`` fall in: (offset, first code, count),
    one per bank, a codebook opening each bank they enter."""
    out, first = [], 0
    while first < codes:
        if at % BANK == 0:
            at += BOOK
        count = min(codes - first, BANK - at % BANK)
        out.append((at, first, count))
        at += count
        first += count
    return out


def code_end(at, codes):
    """Where ``codes`` codes laid from page offset ``at`` end."""
    pieces = runs(at, codes)
    return pieces[-1][0] + pieces[-1][2] if pieces else at


def write(page, sounds):
    """Write the sounds ``{name: (offset, samples)}`` into ``page`` as codes, with a codebook at the start
    of each bank they are in. Returns {bank index in the page: pairs in it}."""
    banks = {}
    for name in sorted(sounds):
        at, data = sounds[name]
        pairs = pairs_of(data)
        for offset, first, count in runs(at, len(pairs)):
            banks.setdefault(offset // BANK, []).append((offset, pairs[first:first + count]))
    for bank, pieces in sorted(banks.items()):
        book = codebook(np.concatenate([piece for _, piece in pieces]))
        start = bank * BANK
        page[start:start + ENTRIES] = book[:, 0].astype(np.int8).tobytes()
        page[start + ENTRIES:start + BOOK] = book[:, 1].astype(np.int8).tobytes()
        for offset, piece in pieces:
            page[offset:offset + len(piece)] = encode(piece, book).tobytes()
    return {bank: sum(len(piece) for _, piece in pieces) for bank, pieces in banks.items()}


def decode(page, at, samples):
    """The ``samples`` samples of the sound whose codes start at page offset ``at`` (signed bytes), as the
    driver plays them."""
    out = bytearray()
    for offset, _, count in runs(at, samples // 2):
        bank = offset // BANK * BANK
        first = np.frombuffer(bytes(page[bank:bank + ENTRIES]), np.int8)
        second = np.frombuffer(bytes(page[bank + ENTRIES:bank + BOOK]), np.int8)
        codes = np.frombuffer(bytes(page[offset:offset + count]), np.uint8)
        out += np.stack([first[codes], second[codes]], 1).astype(np.int8).tobytes()
    return bytes(out)
