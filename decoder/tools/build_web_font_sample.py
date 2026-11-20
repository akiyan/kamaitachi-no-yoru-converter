"""Build a web-font encoding sample from the extracted ROM bitmap font.

The full ROM font has no recovered Unicode cmap yet.  This tool creates a
browser-usable outline font whose shapes are pixel rectangles from the ROM font.
Every ROM glyph is mapped to Private Use Area U+E000+code, and a small verified
sample text also gets normal Unicode mappings so encoding can be checked.
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from dump_huffman_tokens import parse_lorom
from render_clean_script import collect_text_tokens
from render_huffman_preview import Font, MAX_DIMEN
from romlib import load_rom


UNITS_PER_EM = 1024
PIXEL = UNITS_PER_EM // MAX_DIMEN
ASCENT = UNITS_PER_EM
DESCENT = 0
PUA_BASE = 0xE000
SAMPLE_TEXT = "ようやく覚えたボーゲンで\nなんとか麓のレストハウスまで\nたどり着き"


def sample_mapping(font: Font) -> dict[str, int]:
    linear = SAMPLE_TEXT.replace("\n", "")
    tokens = [
        token
        for token in collect_text_tokens(parse_lorom("$05:FE79"), 7, len(linear), 20000, 0)
        if isinstance(token, int) and token < 0x1000
    ]
    if len(tokens) != len(linear):
        raise RuntimeError(f"sample/token mismatch: {len(linear)} chars vs {len(tokens)} tokens")

    mapping: dict[str, int] = {}
    for char, code in zip(linear, tokens):
        old = mapping.setdefault(char, code)
        if old != code:
            raise RuntimeError(f"conflicting mapping for {char}: {old:04X} vs {code:04X}")
        font.glyph(code)
    mapping[" "] = 0
    return mapping


def rect(pen: TTGlyphPen, x: int, y: int, size: int) -> None:
    pen.moveTo((x, y))
    pen.lineTo((x + size, y))
    pen.lineTo((x + size, y + size))
    pen.lineTo((x, y + size))
    pen.closePath()


def glyph_from_rows(rows: list[int]) -> object:
    pen = TTGlyphPen(None)
    for row, bits in enumerate(rows):
        y = (MAX_DIMEN - row - 1) * PIXEL
        for col in range(MAX_DIMEN):
            if bits & (0x8000 >> col):
                rect(pen, col * PIXEL, y, PIXEL)
    return pen.glyph()


def build_font(out_ttf: Path, out_woff: Path, mapping: dict[str, int]) -> None:
    rom_font = Font(load_rom())
    glyph_order = [".notdef", "space"]
    glyphs = {".notdef": glyph_from_rows([0] * MAX_DIMEN), "space": glyph_from_rows([0] * MAX_DIMEN)}
    metrics = {".notdef": (PIXEL * 8, 0), "space": (PIXEL * 4, 0)}
    cmap = {ord(" "): "space"}

    for code in range(1, rom_font.num_chars + 1):
        rows, width = rom_font.glyph(code)
        name = f"rom{code:04X}"
        glyph_order.append(name)
        glyphs[name] = glyph_from_rows(rows)
        metrics[name] = (max(1, width) * PIXEL, 0)
        cmap[PUA_BASE + code] = name

    for char, code in mapping.items():
        if code == 0:
            cmap[ord(char)] = "space"
        else:
            cmap[ord(char)] = f"rom{code:04X}"

    fb = FontBuilder(UNITS_PER_EM, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=ASCENT, descent=DESCENT)
    fb.setupOS2(
        sTypoAscender=ASCENT,
        sTypoDescender=DESCENT,
        usWinAscent=ASCENT,
        usWinDescent=DESCENT,
    )
    fb.setupNameTable(
        {
            "familyName": "Kamaitachi ROM Web Check",
            "styleName": "Regular",
            "uniqueFontIdentifier": "Kamaitachi ROM Web Check",
            "fullName": "Kamaitachi ROM Web Check Regular",
            "psName": "KamaitachiROMWebCheck-Regular",
            "version": "Version 1.000",
        }
    )
    fb.setupPost()
    fb.save(out_ttf)

    font = fb.font
    font.flavor = "woff"
    font.save(out_woff)


def write_html(path: Path, woff_path: Path, mapping: dict[str, int]) -> None:
    woff_b64 = base64.b64encode(woff_path.read_bytes()).decode("ascii")
    rows = "\n".join(
        f"<tr><td>{char}</td><td>U+{ord(char):04X}</td><td>0x{code:04X}</td></tr>"
        for char, code in sorted(mapping.items(), key=lambda item: ord(item[0]))
        if char != " "
    )
    path.write_text(
        f"""<!doctype html>
<meta charset="utf-8">
<style>
@font-face {{
  font-family: "KamaitachiCheck";
  src: url(data:font/woff;base64,{woff_b64}) format("woff");
  font-smooth: never;
  -webkit-font-smoothing: none;
}}
body {{ margin: 0; background: #f4f0e8; color: #191611; font-family: sans-serif; }}
.sample {{
  font-family: "KamaitachiCheck";
  font-size: 64px;
  line-height: 1.15;
  letter-spacing: 0;
  white-space: pre;
  padding: 32px;
  background: #fff;
}}
table {{ margin: 24px 32px; border-collapse: collapse; font-size: 16px; }}
td, th {{ border: 1px solid #999; padding: 4px 8px; }}
</style>
<div class="sample">{SAMPLE_TEXT}</div>
<table><tr><th>char</th><th>Unicode</th><th>ROM code</th></tr>{rows}</table>
""",
        encoding="utf-8",
    )


def render_reference_png(path: Path, mapping: dict[str, int], scale: int = 4) -> None:
    rom_font = Font(load_rom())
    lines = SAMPLE_TEXT.splitlines()
    margin = 8 * scale
    line_h = 18 * scale
    width = 520
    height = margin * 2 + line_h * len(lines)
    canvas = [[0 for _ in range(width)] for _ in range(height)]
    for line_no, line in enumerate(lines):
        x = margin
        y = margin + line_no * line_h
        for char in line:
            code = mapping[char]
            rows, glyph_w = rom_font.glyph(code)
            for gy, bits in enumerate(rows):
                for gx in range(MAX_DIMEN):
                    if bits & (0x8000 >> gx):
                        for sy in range(scale):
                            for sx in range(scale):
                                yy = y + gy * scale + sy
                                xx = x + gx * scale + sx
                                if 0 <= yy < height and 0 <= xx < width:
                                    canvas[yy][xx] = 1
            x += (glyph_w + 1) * scale
    pbm = path.with_suffix(".pbm")
    with pbm.open("w", encoding="ascii") as f:
        f.write(f"P1\n{width} {height}\n")
        for row in canvas:
            f.write(" ".join(map(str, row)) + "\n")
    subprocess.run(["convert", str(pbm), str(path)], check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=Path("out/gfx/font/web_check"))
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    mapping = sample_mapping(Font(load_rom()))
    ttf = args.out_dir / "kamaitachi_rom_web_check.ttf"
    woff = args.out_dir / "kamaitachi_rom_web_check.woff"
    html = args.out_dir / "kamaitachi_rom_web_check.html"
    png = args.out_dir / "kamaitachi_rom_web_check_sample.png"
    build_font(ttf, woff, mapping)
    write_html(html, woff, mapping)
    render_reference_png(png, mapping)
    (args.out_dir / "kamaitachi_rom_web_check_mapping.json").write_text(
        json.dumps({char: f"0x{code:04X}" for char, code in mapping.items()}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(ttf)
    print(woff)
    print(html)
    print(png)


if __name__ == "__main__":
    main()
