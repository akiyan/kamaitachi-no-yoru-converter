#!/usr/bin/env python3
"""SFC の背景（256×224）→ MD の背景（8×8 のセルごとに 4 本のパレットのどれか 1 本、各 15 色）。

`process()` が 1 枚を変換する（呼び出しは converter/md/build_route_backgrounds.py）。考え方は
docs/backgrounds.md の「変換の考え方」。要点:

- 色は実機の DAC が出す値（0, 49, 87, 119, 146, 174, 206, 255）で扱う。
- ディザを離れて見た色は、光の量（線形の RGB）で混ざる。2 色の差の見え方は知覚の空間（OKLab）で測る。
  黒の近くは画面の映り込みの分（FLARE）を足して、知覚の差を大きく見積もりすぎないようにする。
- 各画素は、そのセルのパレットの「2 色の混ぜ合わせ」のうち、混ぜた色が原典に最も近く、
  ディザの粒が最も目立たない組（`Mixer`）で描く。混ぜる割合は全画面で続く閾値で打つ。
  パレットが違うセルでも平均の色は原典に合うので、セルの境目に段（ブロック）が出ない。
- パレットの色は MD の 512 色の上で、この誤差を直接小さくする局所探索で選ぶ（`optimise_palette`）。
  k-means の重心を丸めないので、同じ色に潰れたパレットはできない。
"""
import numpy as np
from PIL import Image

W, H = 256, 224
TW, TH = W // 8, H // 8
NPAL = 4
PAL0_BG_COLS = 12
PAL_BG_COLS = 15
TEXT_SHADOW_VDP = 0x0000
TEXT_WHITE_VDP = 0x0EEE
CHOICE_VDP = 0x086C          # 選んだ選択肢のピンク（SFC (222,123,156)、PAL0 index13）
MD_LEVELS = np.array([round(i * 255 / 7) for i in range(8)], dtype=np.int32)
# 3bit/ch の段が実機の DAC で出る値（BlastEM vdp.c levels[2*v]）。暗い段ほど等間隔より明るい。
DAC_LEVELS = np.array([0, 49, 87, 119, 146, 174, 206, 255], dtype=np.float32)
# 色を選ぶ段。"dac" は実機が出す値、"linear" は等間隔。
DEFAULT_LEVELS = "dac"

# シルエット予約色（少し紫よりの青。明度差は小さめ＝明るい方を暗い方へ寄せた）。dark→light の順。
SIL_PAL2 = [(40, 24, 140), (64, 44, 168)]                  # 2 色タイプ
SIL_PAL3 = [(0, 0, 73), (36, 36, 73), (73, 73, 109)]   # 3 色タイプ（MD 0-0-2, 1-1-2, 2-2-3）


def md_color(rgb):
    r, g, b = (int(rgb[0]) >> 5), (int(rgb[1]) >> 5), (int(rgb[2]) >> 5)
    return (b << 9) | (g << 5) | (r << 1)


def snap_md_rgb(rgb):
    """RGB を MD 3bit/chan の段（等間隔の表し方）へ丸める。"""
    q = np.rint(np.asarray(rgb, dtype=np.float64) * 7.0 / 255.0).clip(0, 7).astype(np.int32)
    return MD_LEVELS[q]


# --- タイトルの自作画像用（gentitle.py の --art-dir）。背景の変換は使わない ---
SPAR = 0.16                            # 少数派比率がこの値以下なら乱数寄せ
DITHER_SEED = 12345                    # 再現ビルドのため固定


def _bayer(n):
    if n == 0:
        return np.array([[0]], np.float64)
    m = _bayer(n - 1)
    return np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])


BAYER32 = (_bayer(5) + 0.5) / 1024.0   # 32x32, 1024 段のしきい値（0..1）


def unique_rows(a):
    if len(a) == 0:
        return a.reshape(0, 3)
    return np.unique(a.astype(np.int32), axis=0)


def weighted_palette(pix, ncol, seed=None):
    """画素集合から MD 表示色 ncol 色を選ぶ。平均色へ寄せず、実在色から貪欲に代表色を取る。"""
    if len(pix) == 0:
        return np.zeros((ncol, 3), np.int32)
    vals, weights = np.unique(snap_md_rgb(pix), axis=0, return_counts=True)
    vals = vals.astype(np.int32)
    weights = weights.astype(np.float64)
    if len(vals) <= ncol:
        pal = vals
    else:
        centers = []
        if seed is not None and len(seed):
            for c in unique_rows(snap_md_rgb(seed)):
                if any((vals == c).all(1)):
                    centers.append(c)
                if len(centers) == ncol:
                    break
        if not centers:
            centers.append(vals[np.argmax(weights)])
        cur_d = ((vals - centers[0]) ** 2).sum(1).astype(np.float64)
        for c in centers[1:]:
            cur_d = np.minimum(cur_d, ((vals - c) ** 2).sum(1))
        while len(centers) < ncol:
            score = cur_d * np.sqrt(weights)
            for c in centers:
                score[(vals == c).all(1)] = -1
            pick = vals[np.argmax(score)]
            centers.append(pick)
            cur_d = np.minimum(cur_d, ((vals - pick) ** 2).sum(1))
        pal = unique_rows(np.array(centers, np.int32))
    while len(pal) < ncol:
        d = ((vals[:, None, :] - pal[None, :, :]) ** 2).sum(2).min(1)
        cand = vals[np.argmax(d * weights)]
        if any(np.array_equal(cand, p) for p in pal):
            unused = [v for v in vals if not any(np.array_equal(v, p) for p in pal)]
            cand = unused[0] if unused else pal[-1]
        pal = np.vstack([pal, cand])
    pal = pal[:ncol].astype(np.int32)
    return pal[np.argsort(pal.mean(1))]


# --- 色の見え方 ---------------------------------------------------------------------------

GAMMA = 2.2          # 画面の出す光の量 = (値/255)^2.2
# 画面の黒にも映り込みの光がある。OKLab の立方根は黒の近くの差を大きく見積もるので、光の量に
# この分を足してから測る（CIELAB が黒の近くを直線にするのと同じ役目）。これがないと、ほぼ黒の
# (8,16,8) を MD の最も暗い緑の点で描こうとして、暗部に点の格子が出る。
FLARE = 0.005


def light(rgb8):
    """8bit の値 → 光の量（線形の RGB）。ディザはこの空間で混ざる。"""
    return (np.asarray(rgb8, np.float64) / 255.0) ** GAMMA


def oklab(lin):
    """光の量 → OKLab（Björn Ottosson）。映り込みの FLARE を足して測る。"""
    lms = (np.asarray(lin, np.float64) + FLARE) @ np.array([[0.4122214708, 0.2119034982, 0.0883024619],
                                                           [0.5363325363, 0.6806995451, 0.2817188376],
                                                           [0.0514459929, 0.1073969566, 0.6299787005]])
    return np.cbrt(np.maximum(lms, 0)) @ np.array([[0.2104542553, 1.9779984951, 0.0259040371],
                                                   [0.7936177850, -2.4285922050, 0.7827717662],
                                                   [-0.0040720468, 0.4505937099, -0.8086757660]])


def md_colours(levels=DEFAULT_LEVELS):
    """MD の 512 色: (各チャンネルの段 (512,3), 画面に出る 8bit の値 (512,3))。"""
    steps = np.array([(r, g, b) for r in range(8) for g in range(8) for b in range(8)])
    scale = DAC_LEVELS.astype(np.float64) if levels == "dac" else MD_LEVELS.astype(np.float64)
    return steps, scale[steps]


def _neighbours(steps):
    """各色の、どのチャンネルも 1 段以内で違う色（局所探索の候補）。"""
    index = {tuple(s): i for i, s in enumerate(steps)}
    out = []
    for s in steps:
        out.append([index[(s[0] + a, s[1] + b, s[2] + c)]
                    for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1)
                    if (a, b, c) != (0, 0, 0) and all(0 <= v < 8 for v in (s[0] + a, s[1] + b, s[2] + c))])
    return out


# --- 2 色の混ぜ合わせ --------------------------------------------------------------------

# ディザの粒の目立ち方の重み。粒は 2 色の差（明るさ＋色み）と、少ない側の点の割合で決まる。
# 割合は sqrt(t(1-t)) で効かせる: 分散の t(1-t) では、黒地に 1% だけ明るい点を撒く組がほとんど
# 罰されず、孤立した明るい点になる。
NOISE = 0.1
CHROMA_NOISE = 1.0   # 粒の色みの差の重み（明るさの差に対して）


class Mixer:
    """原典の色の集まりに対し、パレットの 2 色の混ぜ合わせのうち最も良いものを求める。"""

    def __init__(self, colours, md_light, md_lab, noise=NOISE, chroma_noise=CHROMA_NOISE):
        self.light = light(colours)
        self.lab = oklab(self.light)
        self.md_light, self.md_lab = md_light, md_lab
        self.noise, self.chroma_noise = noise, chroma_noise

    def subset(self, keep):
        other = object.__new__(Mixer)
        other.__dict__.update(self.__dict__)
        other.light, other.lab = self.light[keep], self.lab[keep]
        return other

    def pair_cost(self, a, b):
        """a, b: MD の色番号の列 (P,) → (誤差 (U,P), 2 色目の割合 t (U,P))。"""
        ca, cb = self.md_light[a], self.md_light[b]
        step = cb - ca
        length = (step * step).sum(1)
        t = ((self.light[:, None, :] - ca[None]) * step[None]).sum(2) / np.maximum(length, 1e-12)
        t = np.where(length[None] > 0, t.clip(0, 1), 0.0)
        mixed = ca[None] + t[..., None] * step[None]
        error = ((oklab(mixed) - self.lab[:, None, :]) ** 2).sum(2)
        gap = (self.md_lab[a] - self.md_lab[b]) ** 2
        grain = gap[:, 0] + self.chroma_noise * (gap[:, 1] + gap[:, 2])
        return error + self.noise * np.sqrt(t * (1 - t)) * grain[None], t

    def best(self, palette, singles=False):
        """各色の (誤差, 1 色目の位置, 2 色目の位置, t)。位置はパレットの中の番号。"""
        palette = np.asarray(palette)
        if singles:
            i = j = np.arange(len(palette))
        else:
            i, j = np.triu_indices(len(palette))
        cost, t = self.pair_cost(palette[i], palette[j])
        k = cost.argmin(1)
        rows = np.arange(len(k))
        return cost[rows, k], i[k], j[k], t[rows, k]


def optimise_palette(mixer, weights, palette, fixed=0, neighbours=None, pool=(), passes=4):
    """MD の 512 色の上の局所探索。1 枠ずつ、重みつきの誤差を最も下げる色に替える。
    候補は今の色の隣（各チャンネル 1 段以内）と pool（原典のよく出る色に最も近い MD の色）。
    末尾の fixed 枠（全パレット共通のランプ）は動かさない。"""
    palette = list(palette)
    use = weights > 0
    if not use.any():
        return palette
    sub, weights = mixer.subset(use), weights[use]
    current = float((sub.best(palette)[0] * weights).sum())
    for _ in range(passes):
        improved = False
        for slot in range(len(palette) - fixed):
            others = palette[:slot] + palette[slot + 1:]
            i, j = np.triu_indices(len(others))
            rest = np.asarray(others)
            without = sub.pair_cost(rest[i], rest[j])[0].min(1)   # この枠を使わない組の誤差
            choice, value = palette[slot], current
            for cand in sorted((set(neighbours[palette[slot]]) | set(pool)) - set(palette)):
                with_it = sub.pair_cost(np.full(len(others) + 1, cand), np.asarray(others + [cand]))[0].min(1)
                total = float((np.minimum(without, with_it) * weights).sum())
                if total < value - 1e-12:
                    choice, value = cand, total
            if choice != palette[slot]:
                palette[slot], current, improved = choice, value, True
        if not improved:
            break
    return palette


def _seed_palette(lab, weights, k, md_lab, rng, avoid=()):
    """重みつき k-means++（OKLab）の重心に最も近い、互いに違う MD の色 k 色。"""
    chosen = []
    if len(lab):
        centres = [lab[np.argmax(weights)]]
        for _ in range(1, k):
            d = np.min([((lab - c) ** 2).sum(1) for c in centres], 0) * weights
            if d.sum() <= 0:
                break
            centres.append(lab[rng.choice(len(lab), p=d / d.sum())])
        centres = np.array(centres)
        for _ in range(10):
            label = ((lab[:, None] - centres[None]) ** 2).sum(2).argmin(1)
            for c in range(len(centres)):
                m = label == c
                if m.any():
                    centres[c] = (lab[m] * weights[m, None]).sum(0) / weights[m].sum()
        for c in centres:
            for o in ((md_lab - c) ** 2).sum(1).argsort():
                if o not in chosen and o not in avoid:
                    chosen.append(int(o))
                    break
    # 色が枠より少ない絵: 残りは彩度の低い色で埋める（局所探索が置き換える）。
    for o in np.argsort(np.abs(md_lab[:, 1]) + np.abs(md_lab[:, 2]) + rng.rand(len(md_lab)) * 0.01):
        if len(chosen) >= k:
            break
        if o not in chosen and o not in avoid:
            chosen.append(int(o))
    return chosen[:k]


# --- ディザの閾値 ------------------------------------------------------------------------

def bayer(n):
    m = np.array([[0]])
    while m.shape[0] < n:
        m = np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])
    return (m + 0.5) / m.size


def blue_noise(n=64, sigma=1.5, seed=1):
    """void-and-cluster（Ulichney）の n×n の閾値。端はつながる。"""
    rng = np.random.RandomState(seed)
    f = np.fft.fftfreq(n)
    kernel = np.exp(-2 * (np.pi * sigma) ** 2 * (f[:, None] ** 2 + f[None, :] ** 2))
    blur = lambda a: np.real(np.fft.ifft2(np.fft.fft2(a) * kernel))
    total = n * n
    pattern = np.zeros((n, n), bool)
    pattern.flat[rng.choice(total, total // 10, replace=False)] = True
    while True:
        tight = np.where(pattern, blur(pattern), -np.inf).argmax()
        pattern.flat[tight] = False
        void = np.where(~pattern, blur(pattern), np.inf).argmin()
        pattern.flat[void] = True
        if void == tight:
            break
    rank = np.zeros(total, np.int64)
    ones = int(pattern.sum())
    p = pattern.copy()
    for r in range(ones - 1, -1, -1):
        c = np.where(p, blur(p), -np.inf).argmax()
        p.flat[c] = False
        rank[c] = r
    p = pattern.copy()
    for r in range(ones, total):
        v = np.where(~p, blur(p), np.inf).argmin()
        p.flat[v] = True
        rank[v] = r
    return (rank.reshape(n, n) + 0.5) / total


_THRESHOLDS = {}


def thresholds(kind):
    """全画面の閾値（セルの境目をまたいで続く）。"""
    if kind not in _THRESHOLDS:
        if kind == "bayer8":
            m = bayer(8)
        elif kind == "blue":
            m = blue_noise()
        else:
            raise ValueError(f"Unknown dither: {kind}")
        _THRESHOLDS[kind] = np.tile(m, (H // m.shape[0] + 1, W // m.shape[1] + 1))[:H, :W]
    return _THRESHOLDS[kind]


DIFFUSION = [((0, 1), 7 / 16), ((1, -1), 3 / 16), ((1, 0), 5 / 16), ((1, 1), 1 / 16)]   # Floyd–Steinberg
# 既定のディザ。"bayer8"（8×8 の組織的ディザ）、"blue"（ブルーノイズの閾値）、"pair-diffused"
# （組の中の割合だけを誤差拡散）。比べた結果は docs/backgrounds.md。
DEFAULT_DITHER = "bayer8"


# --- 1 枚の量子化 -------------------------------------------------------------------------

def cells_of(image):
    return image.reshape(TH, 8, TW, 8, 3).transpose(0, 2, 1, 3, 4).reshape(TH * TW, 64, 3)


def _keys(image):
    px = np.asarray(image).reshape(-1, 3).astype(np.int64)
    return px[:, 0] << 16 | px[:, 1] << 8 | px[:, 2]


def _cell(t):
    ty, tx = divmod(t, TW)
    return slice(ty * 8, ty * 8 + 8), slice(tx * 8, tx * 8 + 8)


class Picture:
    """1 枚の絵（と差し替えるセルの別の状態）のパレット・セルの割当・各色の描き方。"""

    def __init__(self, image, caps, variants=(), levels=DEFAULT_LEVELS, flat=None, ramp=0,
                 rounds=5, seed=1, noise=NOISE, chroma_noise=CHROMA_NOISE):
        rng = np.random.RandomState(seed)
        self.caps = list(caps)
        self.steps, self.md_rgb = md_colours(levels)
        md_light = light(self.md_rgb)
        self.md_lab = oklab(md_light)
        neighbours = _neighbours(self.steps)

        # 色の一覧と、セルごとの色の数。差し替えるセルは別の状態の画素も足す（同じパレットで描く）。
        self.keys = np.unique(np.concatenate([_keys(image)] + [_keys(v) for v, _ in variants]))
        hist = np.zeros((TH * TW, len(self.keys)))
        for t, row in enumerate(self._colour_cells(image)):
            hist[t] = np.bincount(row, minlength=len(self.keys))
        for v, cells in variants:
            rows = self._colour_cells(v)
            for t in cells:
                hist[t] += np.bincount(rows[t], minlength=len(self.keys))
        colours = np.stack([self.keys >> 16, self.keys >> 8 & 255, self.keys & 255], 1).astype(np.float64)
        self.mixer = mixer = Mixer(colours, md_light, self.md_lab, noise, chroma_noise)
        weight = hist.sum(0)
        nearest = ((mixer.lab[:, None] - self.md_lab[None]) ** 2).sum(2).argmin(1)
        pool = list(dict.fromkeys(nearest[np.argsort(-weight, kind="stable")[:48]].tolist()))

        # 平坦なセル（雪・空）は全パレット共通のランプだけで描く（flatramp）。どのパレットのセルでも
        # 同じ色・同じ打ち方になるので、パレットの境目が原理的に見えない。
        self.flat = flat if (ramp and flat is not None and flat.any()) else None
        self.ramp = []
        if self.flat is not None:
            wf = hist[self.flat].sum(0)
            seed_ramp = _seed_palette(mixer.lab[wf > 0], wf[wf > 0], ramp, self.md_lab, rng)
            self.ramp = list(dict.fromkeys(optimise_palette(mixer, wf, seed_ramp, neighbours=neighbours, pool=pool)))
        ramp_cost = hist[self.flat] @ mixer.best(self.ramp)[0] if self.flat is not None else None

        def palettes_for(group):
            out = []
            for g, cap in enumerate(self.caps):
                w = hist[group == g].sum(0)
                k = cap - len(self.ramp)
                sel = w > 0
                seed_pal = _seed_palette(mixer.lab[sel], w[sel], k, self.md_lab, rng, avoid=self.ramp)
                out.append(optimise_palette(mixer, w, seed_pal + self.ramp, fixed=len(self.ramp),
                                            neighbours=neighbours, pool=pool))
            return out

        def assign(pals):
            cost = np.stack([hist @ mixer.best(p)[0] for p in pals], 1)
            if ramp_cost is not None:
                cost[self.flat] = ramp_cost[:, None]       # ランプはどのパレットにもある
            group = cost.argmin(1)
            return group, float(cost[np.arange(TH * TW), group].sum())

        # セルの割当の初期値を 3 通り（平均の色の k-means、明るさ、色相）から始め、最も良いものを採る。
        mean = hist @ mixer.lab / hist.sum(1, keepdims=True)
        npal = len(self.caps)
        starts = []
        centre = mean[np.linspace(0, TH * TW - 1, npal).astype(int)].copy()
        for _ in range(15):
            label = ((mean[:, None] - centre[None]) ** 2).sum(2).argmin(1)
            for g in range(npal):
                if (label == g).any():
                    centre[g] = mean[label == g].mean(0)
        starts.append(label)
        for key in (mean[:, 0], np.arctan2(mean[:, 2], mean[:, 1])):
            label = np.zeros(TH * TW, int)
            label[key.argsort(kind="stable")] = np.arange(TH * TW) * npal // (TH * TW)
            starts.append(label)
        best = None
        for group in starts:
            previous = None
            for _ in range(rounds):
                pals = palettes_for(group)
                new, total = assign(pals)
                done = previous is not None and (np.array_equal(new, group) or total >= previous * 0.999)
                group, previous = new, total
                if done:
                    break
            pals = palettes_for(group)
            group, total = assign(pals)
            if best is None or total < best[0]:
                best = (total, group, pals)
        _, self.group, self.palettes = best

        # 各色をパレットごとにどの 2 色で描くか。
        self.pairs = [self._pairs(p, 0) for p in self.palettes]
        self.ramp_pairs = [self._pairs(self.ramp, cap - len(self.ramp)) for cap in self.caps] if self.ramp else None
        self.singles = [self._pairs(p, 0, singles=True) for p in self.palettes]

    def _colour_cells(self, image):
        """画像の各画素の色の番号を、セルごと (896, 64) に並べる。"""
        return np.searchsorted(self.keys, _keys(image)).reshape(TH, 8, TW, 8).transpose(0, 2, 1, 3).reshape(TH * TW, 64)

    def _pairs(self, palette, offset, singles=False):
        """各色の (暗い側の枠, 明るい側の枠, 明るい側の割合)。暗い → 明るいの順にそろえるので、隣の画素で
        組が変わっても閾値の意味が同じになる。"""
        _, i, j, t = self.mixer.best(palette, singles=singles)
        light_i = self.md_lab[np.asarray(palette)[i], 0]
        light_j = self.md_lab[np.asarray(palette)[j], 0]
        swap = light_i > light_j
        return np.where(swap, j, i) + offset, np.where(swap, i, j) + offset, np.where(swap, 1 - t, t)

    def plan(self, image):
        """各画素の (暗い側の枠, 明るい側の枠, 明るい側の割合)。枠はパレットの中の番号（0 始まり）。"""
        u = np.searchsorted(self.keys, _keys(image)).reshape(H, W)
        lo = np.zeros((H, W), np.int64)
        hi = np.zeros((H, W), np.int64)
        share = np.zeros((H, W))
        for t in range(TH * TW):
            cell = _cell(t)
            g = self.group[t]
            pairs = self.ramp_pairs[g] if self.flat is not None and self.flat[t] else self.pairs[g]
            lo[cell], hi[cell], share[cell] = (a[u[cell]] for a in pairs)
        return lo, hi, share

    def render(self, image, dither=DEFAULT_DITHER):
        """画素ごとの枠の番号 (H, W)。"""
        if dither == "nearest":
            u = np.searchsorted(self.keys, _keys(image)).reshape(H, W)
            out = np.zeros((H, W), np.int64)
            for t in range(TH * TW):
                cell = _cell(t)
                out[cell] = self.singles[self.group[t]][0][u[cell]]
            return out
        lo, hi, share = self.plan(image)
        if dither != "pair-diffused":
            return np.where(share > thresholds(dither), hi, lo)
        # 組の中の割合だけを誤差拡散する。色は組の 2 色から出ないので、パレットの違うセルへ誤差の
        # 色がにじまない。
        err = np.zeros((H + 1, W + 2))
        out = np.zeros((H, W), np.int64)
        for y in range(H):
            forward = y % 2 == 0
            for x in (range(W) if forward else range(W - 1, -1, -1)):
                want = share[y, x] + err[y, x + 1]
                pick = want >= 0.5
                out[y, x] = hi[y, x] if pick else lo[y, x]
                e = 0.0 if lo[y, x] == hi[y, x] else want - pick
                for (dy, dx), f in DIFFUSION:
                    err[y + dy, x + 1 + (dx if forward else -dx)] += e * f
        return out

    def shown(self, slots):
        """枠の番号 → 画面に出る 8bit の RGB（プレビュー、テスト用）。"""
        out = np.zeros((H, W, 3))
        for t in range(TH * TW):
            cell = _cell(t)
            out[cell] = self.md_rgb[np.asarray(self.palettes[self.group[t]])[slots[cell]]]
        return out


# --- パレットの行 -------------------------------------------------------------------------

def palette_caps(nsil):
    """各 VDP パレットで背景に使える色数。PAL0 は本文用 index0/13/14/15 を予約する。"""
    return [PAL0_BG_COLS - nsil, PAL_BG_COLS - nsil, PAL_BG_COLS - nsil, PAL_BG_COLS - nsil]


def palette_caps_no_pal0(nsil):
    return [PAL_BG_COLS - nsil, PAL_BG_COLS - nsil, PAL_BG_COLS - nsil]


def sil_base_for_palette(g, nsil):
    if nsil == 0:
        return 0
    return (13 - nsil) if g == 0 else (16 - nsil)


def build_palrows(pals, ncols, sil_colors, pal_offset):
    """各グループのパレット（8bit の RGB）を 16 要素行へ。PAL0 は index0/13/14/15 を本文用に固定し、
    人物の乗る背景では PAL0 index(13-nsil)..12 / PAL1..3 末尾へシルエット色を固定配置する。"""
    scs = [md_color(c) for c in (sil_colors or [])]
    rows = []
    nsil = len(scs)
    for g in range(NPAL):                         # 常に 4 パレット分出力
        row = [0] * 16
        if g == 0:
            row[0] = TEXT_SHADOW_VDP
            row[13] = CHOICE_VDP
            row[14] = TEXT_SHADOW_VDP
            row[15] = TEXT_WHITE_VDP
        pg = g - pal_offset
        if 0 <= pg < len(pals):
            for i in range(ncols[pg]):
                row[1 + i] = md_color(pals[pg][i])  # index1..ncol = 背景色
        if nsil and 0 <= pg < len(pals):
            base = sil_base_for_palette(g, nsil)
            for k, v in enumerate(scs):
                row[base + k] = v
        rows.append(row)
    return rows


def bg_palette_unique(palrows, nsil, use_pal0):
    caps = palette_caps(nsil) if use_pal0 else palette_caps_no_pal0(nsil)
    pal_offset = 0 if use_pal0 else 1
    bgcols = []
    for pg, cap in enumerate(caps):
        row = palrows[pal_offset + pg]
        bgcols.extend(row[1:1 + cap])
    return len(set(bgcols)), len(bgcols)


def dedup_tiles(tb, bmap):
    """同一ピクセルのタイルを 1 枚へ重複除去する。
    tb   : タイル画素の連結バイト列（n*32B, 8x8 4bpp）。
    bmap : 各セルの TILE_ATTR（(pal<<13)|index）。低 13bit がタイルインデックス。
    返り値: (縮めた tb, 再マップした bmap)。パレット/優先 bit(上位3)は各セルで保持。"""
    n = len(tb) // 32
    tiles = [bytes(tb[i * 32:(i + 1) * 32]) for i in range(n)]
    to_new = {}
    order = []
    for t in tiles:
        if t not in to_new:
            to_new[t] = len(order)
            order.append(t)
    new_bmap = bmap.copy()
    for c in range(len(bmap)):
        v = int(bmap[c])
        new_bmap[c] = (v & 0xE000) | to_new[tiles[v & 0x1FFF]]   # 上位3bit(パレット/優先)保持
    return b"".join(order), new_bmap


def tile_bytes(slots, t):
    """枠の番号 (H, W) の 1 セル → 4bpp のタイル 32 バイト（VDP の index は枠＋1）。"""
    b = slots[_cell(t)] + 1
    return bytes((int(b[r, 2 * j]) << 4) | int(b[r, 2 * j + 1]) for r in range(8) for j in range(4))


def tile_std(cells):
    """各セル（64 画素）の RGB 標準偏差の大きさ。小さいほど平坦。"""
    tf = cells.astype(np.float64)
    return np.sqrt(((tf - tf.mean(1, keepdims=True)) ** 2).sum(2).mean(1))


def load_rgb(source, darken=1.0):
    img = Image.open(source).convert("RGB").resize((W, H), Image.LANCZOS)
    return (np.asarray(img, dtype=np.float32) * darken).clip(0, 255).astype(np.uint8)


def process(path, darken, sil_colors=None, use_pal0=True, resampling="dither", flatramp=0, flat_thr=7.0,
            variants=None, levels=DEFAULT_LEVELS, dither=DEFAULT_DITHER, picture=None):
    """1 画像 → (タイルバイト列, map[896], pals[4][16])。
    sil_colors: 人物の乗る背景では各パレットの末尾を人物のインクに予約する（背景の色数がその分減る）。
    use_pal0: PAL0（本文と共有、背景は index1..12）も背景に使うか。
    resampling: "dither"（既定）/ "nearest"（ディザなし。しおり・名前の画面などの絵）。
    flatramp: >0 で平坦なセル（標準偏差 < flat_thr）を全パレット共通の K 色のランプだけで描く。
    variants: [(画像パス, [セル番号...]), ...]。各画像の指定セルを本画像と同じパレット・割当で変換し、
              4 番目の戻り値 [{セル: タイル}, ...] として返す（タイルを差し替える重ね絵・カーテン）。
    dither: DEFAULT_DITHER を参照。
    picture: list を渡すと (Picture, 枠の番号) を足す（プレビュー・測定用）。"""
    image = load_rgb(path, darken)
    variant_images = [(load_rgb(source, darken), [int(c) for c in cells]) for source, cells in (variants or [])]
    nsil = len(sil_colors or [])
    caps = palette_caps(nsil) if use_pal0 else palette_caps_no_pal0(nsil)
    pal_offset = 0 if use_pal0 else 1
    flat = tile_std(cells_of(image)) < flat_thr if flatramp > 0 and resampling != "nearest" else None
    pic = Picture(image, caps, variants=variant_images, levels=levels, flat=flat, ramp=flatramp)
    mode = "nearest" if resampling == "nearest" else dither
    slots = pic.render(image, mode)
    bmap = np.array([((int(pic.group[t]) + pal_offset) << 13) | t for t in range(TH * TW)], np.uint16)
    tiles = b"".join(tile_bytes(slots, t) for t in range(TH * TW))
    # パレットの行は段（3bit/ch）で書く。md_color は 8bit の上 3bit を読むので、等間隔の値で渡す。
    palrows = build_palrows([MD_LEVELS[pic.steps[np.asarray(p)]] for p in pic.palettes], caps, sil_colors, pal_offset)
    if picture is not None:
        picture.append((pic, slots))
    if variants is None:
        return tiles, bmap, palrows
    variant_tiles = []
    for v, cells in variant_images:
        vs = pic.render(v, mode)
        variant_tiles.append({t: tile_bytes(vs, t) for t in cells})
    return tiles, bmap, palrows, variant_tiles
