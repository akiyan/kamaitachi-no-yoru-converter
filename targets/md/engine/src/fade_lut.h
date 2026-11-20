#ifndef _FADE_LUT_H_
#define _FADE_LUT_H_
#include <genesis.h>

// scripts/genfadelut.py 生成。フェード用の事前計算ランプ（案C＋A）。
// fade_lut[L][idx] = レベル L（0=黒, 15=全表示）での減光後 MD 色。
// idx = r | (g<<3) | (b<<6)（各チャンネル 0..7）。背景非依存の定数。
#define FADE_LUT_LEVELS 16

extern const u16 fade_lut[FADE_LUT_LEVELS][512];
#endif
