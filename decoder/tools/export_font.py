"""Export Kamaitachi no Yoru's original bitmap font as BDF/PCF files."""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from render_huffman_preview import Font, MAX_DIMEN
from romlib import load_rom, lorom_to_file


@dataclass
class Glyph:
    code: int
    group: int
    index_in_group: int
    width: int
    height: int
    data_lorom: int
    bit_offset: int
    rows: list[int]


def iter_glyphs(font: Font) -> list[Glyph]:
    glyphs: list[Glyph] = []
    code = 1
    for group, count in enumerate(font.counts):
        width = font.wh[group] & 0x0F
        height = font.wh[group] >> 4
        bank, addr = font.ptrs[group]
        data_lorom = (bank << 16) | addr
        for index in range(count):
            rows, _glyph_w = font.glyph(code)
            glyphs.append(
                Glyph(
                    code=code,
                    group=group,
                    index_in_group=index,
                    width=width,
                    height=height,
                    data_lorom=data_lorom,
                    bit_offset=index * width * height,
                    rows=rows,
                )
            )
            code += 1
    return glyphs


def row_hex(bits: int) -> str:
    return f"{bits & 0xFFFF:04X}"


def write_bdf(path: Path, glyphs: list[Glyph]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="ascii", newline="\n") as f:
        f.write("STARTFONT 2.1\n")
        f.write('FONT -Kamaitachi-Kamaitachi_ROM-Medium-R-Normal--16-160-75-75-C-160-Kamaitachi\n')
        f.write("SIZE 16 75 75\n")
        f.write("FONTBOUNDINGBOX 16 16 0 0\n")
        f.write("STARTPROPERTIES 5\n")
        f.write("FONT_ASCENT 16\n")
        f.write("FONT_DESCENT 0\n")
        f.write("DEFAULT_CHAR 1\n")
        f.write('FAMILY_NAME "Kamaitachi ROM"\n')
        f.write('COPYRIGHT "Extracted from user-provided Kamaitachi no Yoru SFC ROM for analysis"\n')
        f.write('COMMENT "Encoding is the original ROM glyph code, not Unicode."\n')
        f.write("ENDPROPERTIES\n")
        f.write(f"CHARS {len(glyphs)}\n")

        for glyph in glyphs:
            f.write(f"STARTCHAR kamaitachi_{glyph.code:04X}\n")
            f.write(f"ENCODING {glyph.code}\n")
            f.write("SWIDTH 500 0\n")
            f.write(f"DWIDTH {glyph.width} 0\n")
            f.write("BBX 16 16 0 0\n")
            f.write(
                f"COMMENT group={glyph.group} index={glyph.index_in_group} "
                f"width={glyph.width} height={glyph.height} "
                f"data_lorom=${glyph.data_lorom >> 16:02X}:{glyph.data_lorom & 0xFFFF:04X} "
                f"bit_offset={glyph.bit_offset}\n"
            )
            f.write("BITMAP\n")
            for row in glyph.rows:
                f.write(row_hex(row) + "\n")
            f.write("ENDCHAR\n")
        f.write("ENDFONT\n")


def write_metadata(out_dir: Path, glyphs: list[Glyph]) -> None:
    rows = []
    for glyph in glyphs:
        rows.append(
            {
                "code": glyph.code,
                "code_hex": f"0x{glyph.code:04X}",
                "group": glyph.group,
                "index_in_group": glyph.index_in_group,
                "width": glyph.width,
                "height": glyph.height,
                "data_lorom": f"${glyph.data_lorom >> 16:02X}:{glyph.data_lorom & 0xFFFF:04X}",
                "data_file_offset": lorom_to_file(glyph.data_lorom),
                "bit_offset": glyph.bit_offset,
            }
        )
    (out_dir / "kamaitachi_font_metadata.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with (out_dir / "kamaitachi_font_metadata.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def maybe_write_pcf(bdf_path: Path, pcf_path: Path) -> bool:
    bdftopcf = shutil.which("bdftopcf")
    if not bdftopcf:
        return False
    with pcf_path.open("wb") as f:
        subprocess.run([bdftopcf, str(bdf_path)], stdout=f, check=True)
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=Path("out/gfx/font"))
    parser.add_argument("--name", default="kamaitachi_rom_font")
    args = parser.parse_args()

    font = Font(load_rom())
    glyphs = iter_glyphs(font)
    if len(glyphs) != font.num_chars:
        raise RuntimeError(f"expected {font.num_chars} glyphs, got {len(glyphs)}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    bdf_path = args.out_dir / f"{args.name}.bdf"
    pcf_path = args.out_dir / f"{args.name}.pcf"
    write_bdf(bdf_path, glyphs)
    write_metadata(args.out_dir, glyphs)
    wrote_pcf = maybe_write_pcf(bdf_path, pcf_path)

    print(f"wrote {len(glyphs)} glyphs")
    print(bdf_path)
    if wrote_pcf:
        print(pcf_path)
    print(args.out_dir / "kamaitachi_font_metadata.json")
    print(args.out_dir / "kamaitachi_font_metadata.csv")


if __name__ == "__main__":
    main()
