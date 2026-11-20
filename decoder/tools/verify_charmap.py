"""Verify a recovered charmap: checklist coverage, glyph widths, and a visual
contact sheet (ROM glyph vs reference-font char) for human spot-checking.
"""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageFont, ImageDraw

from romlib import load_rom
from render_huffman_preview import Font, MAX_DIMEN
from shape_verify import glyph_bitmap, verify_code, REF_FONT_PATHS

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out/gfx/font/charmap"

CHECKLIST = ("…、。々「」あいうえおかがきぎくけげこごさざしじすずせそぞ"
    "ただちっつづてでとどなにぬねのはばひびふぶぷへべほぼぽまみむめも"
    "ゃやょよらりるれろわをんァアイウェエォオカガキギクグケゲコゴシジ"
    "スズソタダチッテデトドナネハバパヒビピフブプベペボマメャュョラリ"
    "ルレロンー一七三上下不両中乗事二五亜京人今介他代任会似体何使便係"
    "信借入全八内冷出分切初判別到前力劣助動勢北十半厚反叔取受口古可台"
    "合同向吹告味員啓喜営嘘四回囲国執基堂報増壁声変夕外多夜大太夫奈奥"
    "女好妻始姿婦嫌嬌子学安客室宿寄射小少屋山崎州差己希帰帳平年座弁引"
    "弾当形彩彼待後微心応念怒思性怪恥息悪悲情意愛感態慌戻所手払承押拗"
    "拝持指据撮撲数料断新方日早映昨時暮書替月朝期村来東林格案様止正歳"
    "死残段気河泊注浮混添済渡満滑瀬然父物特状猛玄理用男白的目直相眉真"
    "眼着瞬知社神秋移積空窓立笑答篠粉素紹組経続緒線置美聞肥肩背胸脇腕"
    "腰自臭色苦茶荷菓落行表装裏見視覚観解言計訓記訳詞話誇誌誘誰調談負"
    "質赤足車転軽込迎近返迷連遅運過達違遠郎部配里重野鏡長間関阪降陽階"
    "隠隣雑離難雪雰雲面音頃頭顔風食香高髪魅鮮鳩麓黒黙")


def coverage_report():
    cm = json.loads((OUT / "kamaitachi_charmap_full.json").read_text())
    mapped_chars = set(cm)
    miss = [c for c in dict.fromkeys(CHECKLIST) if c not in mapped_chars]
    print(f"checklist: {len(set(CHECKLIST))-len(miss)}/{len(set(CHECKLIST))} present")
    if miss:
        print("MISSING:", "".join(miss))
    return cm, miss


def width_check():
    rom = load_rom(); font = Font(rom)
    cm = json.loads((OUT / "kamaitachi_charmap_full.json").read_text())
    bad = []
    for ch, hx in cm.items():
        c = int(hx, 16)
        _rows, w = font.glyph(c)
        if w != 11:
            bad.append((ch, hx, w))
    print(f"width: {len(cm)-len(bad)}/{len(cm)} are width 11; {len(bad)} differ")
    return bad


def contact_sheet(out_png, only_chars=None, cell=40, cols=24, sort="sim"):
    rom = load_rom(); font = Font(rom)
    cm = json.loads((OUT / "kamaitachi_charmap_full.json").read_text())
    items = [(ch, int(hx, 16)) for ch, hx in cm.items()]
    if only_chars is not None:
        oc = set(only_chars)
        items = [it for it in items if it[0] in oc]
    sims = {ch: verify_code(font, c, ch) for ch, c in items}
    if sort == "sim":
        items.sort(key=lambda it: sims[it[0]])
    ref = ImageFont.truetype(REF_FONT_PATHS[0], cell - 14)
    rows = (len(items) + cols - 1) // cols
    W = cols * cell * 2 + cols
    H = rows * cell + rows
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    for i, (ch, c) in enumerate(items):
        r, cc = divmod(i, cols)
        x0 = cc * (cell * 2 + 1); y0 = r * (cell + 1)
        # ROM glyph (left)
        grows, gw = font.glyph(c)
        sc = (cell - 4) / MAX_DIMEN
        for gy, bits in enumerate(grows):
            for gx in range(MAX_DIMEN):
                if bits & (0x8000 >> gx):
                    d.rectangle([x0 + 2 + gx*sc, y0 + 2 + gy*sc,
                                 x0 + 2 + (gx+1)*sc, y0 + 2 + (gy+1)*sc], fill=(0,0,0))
        # reference char (right), colored by similarity
        s = sims[ch]
        col = (200,0,0) if s < 0.5 else (180,120,0) if s < 0.62 else (0,120,0)
        d.text((x0 + cell + 4, y0 + 4), ch, fill=col, font=ref)
    img.save(out_png)
    print(f"contact sheet -> {out_png} ({len(items)} cells)")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--low-only", action="store_true",
                    help="contact sheet only for low shape-sim glyphs")
    args = ap.parse_args()
    cm, miss = coverage_report()
    width_check()
    if args.sheet:
        contact_sheet(str(OUT / "contact_sheet.png"))
