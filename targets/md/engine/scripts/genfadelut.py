#!/usr/bin/env python3
"""フェード用 LUT を生成 → src/fade_lut.{c,h}（背景非依存の定数。コミットする）。

案C（事前計算した知覚均等ランプ）＋案A（色相を保つ最近傍）を offline で焼く。

- レベル L=0..N-1（0=黒, N-1=全表示）。各レベルの「値スケール」f_L は MD の DAC が概ね
  線形光なので、知覚を均等にするため f_L = (L/(N-1))**GAMMA とする（暗端を時間的に細かく刻む）。
- 各入力色 (r,g,b)（MD 3bit/ch）を f_L で減光した目標 (r*f, g*f, b*f) に対し、MD 512 色から
  「色差（YCbCr, クロマ重め）」で最も近い色を選ぶ＝低輝度でも色相を保つ（案A）。各チャンネル
  独立の丸めと違い、暗くなっても色味が灰へ崩れにくい。
- 出力 fade_lut[N][512]（u16 MD カラーワード）。idx = r | (g<<3) | (b<<6)。
  エンジンは fadeColorFromBlack で L を求めて LUT 参照するだけ（CPU 軽・ちらつき無し・VRAM 0）。

実行: python3 scripts/genfadelut.py  （numpy 等不要。生成物はコミットする）
"""
import os

N = 16            # フェード段数（0=黒 .. 15=全表示）
GAMMA = 2.2       # 値スケールのガンマ（>1 で暗端を細かく＝知覚均等寄り）
KCHROMA = 1.5     # 最近傍の色差でクロマ（色相）を重視する係数（>1 で色相保持を優先）


def ycc(r, g, b):
    y = 0.299 * r + 0.587 * g + 0.114 * b
    return y, b - y, r - y   # Y, Cb, Cr（値単位 0..7）


# 候補色 512 個の YCbCr を事前計算
CAND = []
for b in range(8):
    for g in range(8):
        for r in range(8):
            CAND.append((r, g, b, *ycc(r, g, b)))


def md_word(r, g, b):
    return (b << 9) | (g << 5) | (r << 1)


def nearest(tr, tg, tb):
    """目標 (tr,tg,tb) に色差（クロマ重め）で最も近い MD 色を返す。"""
    ty, tcb, tcr = ycc(tr, tg, tb)
    best = None
    bestd = None
    for r, g, b, y, cb, cr in CAND:
        d = (y - ty) ** 2 + KCHROMA * ((cb - tcb) ** 2 + (cr - tcr) ** 2)
        if bestd is None or d < bestd:
            bestd = d
            best = (r, g, b)
    return md_word(*best)


def main():
    lut = [[0] * 512 for _ in range(N)]
    for L in range(N):
        f = (L / (N - 1)) ** GAMMA
        for idx in range(512):
            r = idx & 7
            g = (idx >> 3) & 7
            b = (idx >> 6) & 7
            lut[L][idx] = nearest(r * f, g * f, b * f)

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "src/fade_lut.h"), "w") as f:
        f.write("#ifndef _FADE_LUT_H_\n#define _FADE_LUT_H_\n#include <genesis.h>\n\n")
        f.write("// scripts/genfadelut.py 生成。フェード用の事前計算ランプ（案C＋A）。\n")
        f.write("// fade_lut[L][idx] = レベル L（0=黒, %d=全表示）での減光後 MD 色。\n" % (N - 1))
        f.write("// idx = r | (g<<3) | (b<<6)（各チャンネル 0..7）。背景非依存の定数。\n")
        f.write("#define FADE_LUT_LEVELS %d\n\n" % N)
        f.write("extern const u16 fade_lut[FADE_LUT_LEVELS][512];\n")
        f.write("#endif\n")

    with open(os.path.join(here, "src/fade_lut.c"), "w") as f:
        f.write('#include "fade_lut.h"\n\n')
        f.write("// scripts/genfadelut.py 生成（GAMMA=%.2f, KCHROMA=%.2f）。\n" % (GAMMA, KCHROMA))
        f.write("const u16 fade_lut[FADE_LUT_LEVELS][512] = {\n")
        for L in range(N):
            f.write("    {\n")
            row = lut[L]
            for k in range(0, 512, 16):
                f.write("        " + ", ".join("0x%04X" % v for v in row[k:k + 16]) + ",\n")
            f.write("    },\n")
        f.write("};\n")
    print("wrote src/fade_lut.c / src/fade_lut.h (N=%d, GAMMA=%.2f, KCHROMA=%.2f)" % (N, GAMMA, KCHROMA))


if __name__ == "__main__":
    main()
