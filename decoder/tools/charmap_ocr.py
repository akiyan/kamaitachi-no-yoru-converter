"""Charmap recovery via known-glyph-stream + per-line OCR voting.

Approach (self-contained, no external plaintext):
1. Huffman-decompress script blocks into a stream of glyph codes, broken into
   render lines on LINE (0x1000) / CLEAR (0x1025) controls.
2. Render each line as a clean black-on-white strip with the original ROM font.
3. OCR each strip with tesseract (-l jpn --psm 7).
4. When the OCR character count matches the glyph count, zip them 1:1 and cast
   a vote glyph_code -> unicode_char. Aggregate across the whole corpus and take
   the majority per code.

This module is import-friendly; `run()` returns the vote tables.
"""
from __future__ import annotations

import argparse
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

from romlib import load_rom
from dump_huffman_tokens import HuffmanReader
from render_clean_script import ctrl_arg_count
from render_huffman_preview import Font, MAX_DIMEN

LINE = 0x1000
CLEAR = 0x1025


def decompress_lines(rom, start, bit_offset, max_chars, max_tokens):
    """Return list of render-lines; each line is a list of glyph codes."""
    reader = HuffmanReader(rom, start[0], start[1])
    if bit_offset:
        word = reader.rd16_lorom(reader.bank, reader.addr)
        reader.inc_script_ptr_word()
        reader.bitbuf = (word >> bit_offset) | (1 << (16 - bit_offset))
    lines = [[]]
    chars = 0
    tokens = 0
    while chars < max_chars and tokens < max_tokens:
        token, _bits = reader.read_token()
        tokens += 1
        if token in (LINE, CLEAR):
            if lines[-1]:
                lines.append([])
            continue
        if token >= 0x1000:
            for _ in range(ctrl_arg_count(rom, token)):
                reader.read_token()
                tokens += 1
            continue
        lines[-1].append(token)
        chars += 1
    if lines and not lines[-1]:
        lines.pop()
    return lines


def render_line(font, codes, scale=8, pad=12, gap=2):
    """Render a list of glyph codes to a black-on-white PIL image."""
    glyphs = [font.glyph(c) for c in codes]
    total_w = sum((w + gap) for _, w in glyphs) + gap
    h = MAX_DIMEN
    W = total_w * scale + 2 * pad
    H = h * scale + 2 * pad
    img = Image.new("L", (W, H), 255)
    px = img.load()
    x = pad + gap * scale
    for rows, w in glyphs:
        for gy, bits in enumerate(rows):
            for gx in range(MAX_DIMEN):
                if bits & (0x8000 >> gx):
                    for sy in range(scale):
                        for sx in range(scale):
                            xx = x + gx * scale + sx
                            yy = pad + gy * scale + sy
                            if 0 <= xx < W and 0 <= yy < H:
                                px[xx, yy] = 0
        x += (w + gap) * scale
    return img


_MOCR = None


def get_mocr():
    global _MOCR
    if _MOCR is None:
        import os
        os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
        from manga_ocr import MangaOcr
        _MOCR = MangaOcr()
    return _MOCR


def ocr_mangaocr(img):
    txt = get_mocr()(img)
    return "".join(ch for ch in txt if not ch.isspace())


def chunk_lines(lines, chunk):
    """Split each render-line into <=chunk-glyph pieces (keeps order)."""
    for codes in lines:
        for i in range(0, len(codes), chunk):
            yield codes[i:i + chunk]


def ocr_image(img, psm=7):
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        path = f.name
    img.save(path)
    try:
        out = subprocess.run(
            ["tesseract", path, "-", "-l", "jpn", "--psm", str(psm),
             "-c", "preserve_interword_spaces=1"],
            capture_output=True, text=True,
        )
        text = out.stdout
    finally:
        Path(path).unlink(missing_ok=True)
    # strip whitespace characters; keep CJK and punctuation glyphs
    return "".join(ch for ch in text if not ch.isspace())


def run(starts, scale=8, max_chars=4000, max_tokens=20000, verbose=False):
    rom = load_rom()
    font = Font(rom)
    votes = defaultdict(Counter)
    matched_lines = 0
    total_lines = 0
    for start, bit_offset in starts:
        lines = decompress_lines(rom, start, bit_offset, max_chars, max_tokens)
        for codes in lines:
            if not codes:
                continue
            total_lines += 1
            img = render_line(font, codes, scale=scale)
            ocr = ocr_image(img)
            if len(ocr) == len(codes):
                matched_lines += 1
                for code, ch in zip(codes, ocr):
                    votes[code][ch] += 1
            if verbose and total_lines <= 20:
                print(f"  [{len(codes):2d}/{len(ocr):2d}] "
                      f"{'OK ' if len(ocr)==len(codes) else 'skip'} {ocr}")
    return votes, matched_lines, total_lines


def majority(votes):
    return {code: c.most_common(1)[0][0] for code, c in votes.items() if c}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=int, default=8)
    ap.add_argument("--chars", type=int, default=2000)
    args = ap.parse_args()

    import json
    root = Path(__file__).resolve().parent.parent
    known = json.loads((root /
        "out/gfx/font/web_check/kamaitachi_rom_web_check_mapping.json").read_text())
    known_by_code = {int(v, 16): k for k, v in known.items()}

    votes, m, t = run([((0x0E, 0x8000), 0)], scale=args.scale,
                      max_chars=args.chars, verbose=True)
    table = majority(votes)
    print(f"\nlines matched {m}/{t}; distinct codes voted {len(table)}")

    ok = bad = 0
    for code, ch in sorted(known_by_code.items()):
        if code == 0:
            continue
        got = table.get(code)
        mark = "?" if got is None else ("OK" if got == ch else "X")
        if got == ch:
            ok += 1
        elif got is not None:
            bad += 1
        print(f"  0x{code:04X} expect {ch!r} got {got!r} {mark}")
    print(f"\nknown-char accuracy: {ok} correct, {bad} wrong, "
          f"{len(known_by_code)-1-ok-bad} missing")
