"""Calibrate OCR backends for charmap voting on the opening script."""
import sys, json, argparse
from collections import Counter, defaultdict
from pathlib import Path
from romlib import load_rom
from render_huffman_preview import Font
from charmap_ocr import (decompress_lines, render_line, ocr_image,
                         ocr_mangaocr, chunk_lines)

ap = argparse.ArgumentParser()
ap.add_argument("--backend", choices=["tess", "mocr"], default="mocr")
ap.add_argument("--chars", type=int, default=4000)
ap.add_argument("--chunk", type=int, default=10)
ap.add_argument("--scale", type=int, default=6)
args = ap.parse_args()

rom = load_rom(); font = Font(rom)
known = json.load(open(Path(__file__).parent.parent /
    "out/gfx/font/web_check/kamaitachi_rom_web_check_mapping.json"))
kbc = {int(v, 16): k for k, v in known.items() if int(v, 16) != 0}

lines = decompress_lines(rom, (0x0E, 0x8000), 0, args.chars, args.chars * 4)
segs = list(chunk_lines(lines, args.chunk))

votes = defaultdict(Counter)
matched = 0
for codes in segs:
    img = render_line(font, codes, scale=args.scale)
    txt = ocr_mangaocr(img) if args.backend == "mocr" else ocr_image(img)
    if len(txt) == len(codes):
        matched += 1
        for c, ch in zip(codes, txt):
            votes[c][ch] += 1

table = {c: cnt.most_common(1)[0][0] for c, cnt in votes.items()}
ok = bad = miss = 0
for code, ch in sorted(kbc.items()):
    got = table.get(code)
    if got == ch: ok += 1
    elif got is None: miss += 1
    else: bad += 1; print(f"  WRONG 0x{code:04X} exp {ch!r} got {got!r} votes={dict(votes[code])}")
print(f"\nbackend={args.backend} chunk={args.chunk} segs={len(segs)} matched={matched}")
print(f"distinct codes voted={len(table)}")
print(f"known-28: ok={ok} wrong={bad} miss={miss}")
