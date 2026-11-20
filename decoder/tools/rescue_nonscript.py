"""Identify glyphs that never appear in the script stream and try to read them
individually (single-glyph manga-ocr + shape match). Writes results into the
mocr OCR cache as single-code segments so charmap_pipeline.analyze picks them up.
"""
from __future__ import annotations

import json
from pathlib import Path
import torch

from romlib import load_rom
from render_huffman_preview import Font
from charmap_ocr import render_line
from charmap_pipeline import OUT, _key, _cache_path

torch.set_num_threads(2)


def main():
    rom = load_rom(); font = Font(rom)
    freq = {int(k, 16) for k in json.loads((OUT / "freq.json").read_text())}
    nonscript = [c for c in range(1, font.num_chars + 1) if c not in freq]
    print(f"non-script glyphs: {len(nonscript)}")

    from manga_ocr.ocr import MangaOcr, post_process
    m = MangaOcr()

    cache = json.loads(_cache_path("mocr").read_text()) if _cache_path("mocr").exists() else {}
    # also a dedicated record for transparency
    rec = {}
    extra_segs = []
    for i, c in enumerate(nonscript):
        # render the single glyph a bit larger for OCR
        img = render_line(font, [c], scale=10).convert("L").convert("RGB")
        with torch.no_grad():
            x = m._preprocess(img)
            out = m.model.generate(x[None], max_length=16)[0]
        txt = post_process(m.tokenizer.decode(out, skip_special_tokens=True))
        txt = "".join(ch for ch in txt if not ch.isspace())
        key = _key([c])
        cache[key] = txt
        extra_segs.append([c])
        rec[f"0x{c:04X}"] = txt
        if (i + 1) % 25 == 0:
            _cache_path("mocr").write_text(json.dumps(cache, ensure_ascii=False))
            print(f"  {i+1}/{len(nonscript)}")
    _cache_path("mocr").write_text(json.dumps(cache, ensure_ascii=False))
    (OUT / "nonscript_segments.json").write_text(json.dumps(extra_segs))
    (OUT / "nonscript_ocr.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    print(f"done; wrote {len(rec)} single-glyph OCR reads")


if __name__ == "__main__":
    main()
