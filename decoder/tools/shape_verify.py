"""Shape verification: compare a ROM glyph bitmap against a candidate Unicode
character rendered in a reference CJK font. Used to confirm OCR-derived mappings
and to propose candidates for glyphs OCR could not read.
"""
from __future__ import annotations

from functools import lru_cache
import numpy as np
from PIL import Image, ImageFont, ImageDraw

from romlib import load_rom
from render_huffman_preview import Font, MAX_DIMEN

REF_FONT_PATHS = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
]
NORM = 32


def glyph_bitmap(font: Font, code: int) -> np.ndarray:
    rows, w = font.glyph(code)
    arr = np.zeros((MAX_DIMEN, MAX_DIMEN), dtype=np.uint8)
    for gy, bits in enumerate(rows):
        for gx in range(MAX_DIMEN):
            if bits & (0x8000 >> gx):
                arr[gy, gx] = 1
    return arr[:, :w] if w else arr


def normalize(arr: np.ndarray) -> np.ndarray:
    ys, xs = np.where(arr > 0)
    if len(xs) == 0:
        return np.zeros((NORM, NORM), dtype=np.float32)
    crop = arr[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    img = Image.fromarray((crop * 255).astype(np.uint8))
    img = img.resize((NORM, NORM), Image.BILINEAR)
    return (np.asarray(img, dtype=np.float32) / 255.0)


@lru_cache(maxsize=4)
def _ref_font(path: str, size: int):
    return ImageFont.truetype(path, size)


@lru_cache(maxsize=20000)
def ref_bitmap(ch: str, font_idx: int = 0) -> tuple:
    path = REF_FONT_PATHS[font_idx]
    fnt = _ref_font(path, 40)
    img = Image.new("L", (56, 56), 0)
    d = ImageDraw.Draw(img)
    try:
        d.text((8, 4), ch, fill=255, font=fnt)
    except Exception:
        return tuple()
    arr = np.asarray(img, dtype=np.uint8)
    arr = (arr > 64).astype(np.uint8)
    n = normalize(arr)
    return tuple(n.flatten().tolist())


def _vec(a: np.ndarray) -> np.ndarray:
    v = a.flatten()
    return v


def similarity(rom_norm: np.ndarray, ch: str) -> float:
    """Cosine-like overlap between normalized ROM glyph and reference char."""
    ref = ref_bitmap(ch)
    if not ref:
        return 0.0
    r = np.asarray(ref, dtype=np.float32)
    a = rom_norm.flatten()
    na, nr = np.linalg.norm(a), np.linalg.norm(r)
    if na == 0 or nr == 0:
        return 0.0
    return float(np.dot(a, r) / (na * nr))


def verify_code(font: Font, code: int, ch: str) -> float:
    rn = normalize(glyph_bitmap(font, code))
    return similarity(rn, ch)


if __name__ == "__main__":
    import json
    from pathlib import Path
    rom = load_rom(); font = Font(rom)
    known = json.load(open(Path(__file__).parent.parent /
        "out/gfx/font/web_check/kamaitachi_rom_web_check_mapping.json"))
    for ch, hx in known.items():
        code = int(hx, 16)
        if code == 0:
            continue
        print(f"{ch} 0x{code:04X} sim={verify_code(font, code, ch):.3f}")
