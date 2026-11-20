"""Dump raw positional OCR votes (per glyph code) to JSON for offline tuning."""
import sys, json, argparse
from collections import Counter, defaultdict
from pathlib import Path
from romlib import load_rom
from render_huffman_preview import Font
from charmap_ocr import decompress_lines, render_line, ocr_image, ocr_mangaocr, chunk_lines

ap = argparse.ArgumentParser()
ap.add_argument("--backend", choices=["tess", "mocr"], default="tess")
ap.add_argument("--chars", type=int, default=12000)
ap.add_argument("--chunk", type=int, default=6)
ap.add_argument("--scale", type=int, default=6)
ap.add_argument("--out", default="votes_tess.json")
args = ap.parse_args()

rom = load_rom(); font = Font(rom)
lines = decompress_lines(rom, (0x0E, 0x8000), 0, args.chars, args.chars * 4)
segs = list(chunk_lines(lines, args.chunk))
votes = defaultdict(Counter)
matched = 0
for s in segs:
    img = render_line(font, s, scale=args.scale)
    txt = ocr_mangaocr(img) if args.backend == "mocr" else ocr_image(img)
    txt = "".join(c for c in txt if not c.isspace())
    if len(txt) == len(s) and txt:
        matched += 1
        for c, ch in zip(s, txt):
            votes[c][ch] += 1
out = {f"0x{c:04X}": dict(cnt) for c, cnt in votes.items()}
Path(args.out).write_text(json.dumps(out, ensure_ascii=False))
print(f"backend={args.backend} segs={len(segs)} matched={matched} codes={len(votes)} -> {args.out}")
