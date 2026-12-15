"""Draw the browser converter's key visual, public/art/winter.webp (1200x1800), from code.

Two blue silhouettes walk up to the lit pension through falling snow; a cat sits in the attic
window. The light is the windows' and the snow's only (no street lamp or moon: neither is in the
game). The same art is the band of ops' four-console comparison page. The output is deterministic
for a given numpy, Pillow and libwebp (requirements.txt pins the first two):

  python3 tools/keyvisual.py public/art/winter.webp

Then update the asset's SHA-256 in emulator/sources.py (ASSETS).
"""
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1200, 1800


def rgb(*c):
    return np.array(c, np.float32) / 255


class Canvas:
    def __init__(self, seed):
        self.rng = np.random.default_rng(seed)
        self.px = np.zeros((H, W, 3), np.float32)

    def mask(self, draw_fn, blur=0):
        m = Image.new('L', (W, H), 0)
        draw_fn(ImageDraw.Draw(m))
        if blur:
            m = m.filter(ImageFilter.GaussianBlur(blur))
        return np.asarray(m, np.float32)[..., None] / 255

    def fill(self, mask, color, alpha=1.0):
        self.px = self.px * (1 - mask * alpha) + color * mask * alpha

    def add(self, mask, color, amount=1.0):
        self.px = self.px + color * mask * amount

    def radial(self, cx, cy, r, color, amount=1.0, power=2.0, sy=1.0):
        y, x = np.mgrid[0:H, 0:W].astype(np.float32)
        d = np.sqrt(((x - cx) / r) ** 2 + ((y - cy) / (r * sy)) ** 2)
        g = np.clip(1 - d, 0, 1) ** power
        self.px += color * g[..., None] * amount


def vertical(top, bottom, y0=0, y1=H):
    t = np.clip((np.arange(H, dtype=np.float32) - y0) / (y1 - y0), 0, 1)[:, None, None]
    return top * (1 - t) + bottom * t


def pine(draw, cx, base, height, width, rng, tiers=None, lean=0.0):
    """A fir silhouette: drooping, jagged branch tiers, a little asymmetric."""
    tiers = tiers or max(6, int(height / 55))
    top = base - height
    right, left = [], []
    for i in range(tiers):
        t0, t1 = i / tiers, (i + 1) / tiers
        y0, y1 = top + height * t0 ** 1.05, top + height * t1 ** 1.05
        hw = width / 2 * (0.12 + 0.88 * t1) * (0.88 + 0.24 * rng.random())
        sway = lean * height * (1 - t0)
        spikes = 3 + int(rng.random() * 3)
        for side, pts in ((1, right), (-1, left)):
            pts.append((cx + sway + side * hw * 0.22, y0))
            for k in range(spikes):
                f = (k + 1) / spikes
                out = hw * (0.45 + 0.55 * f) * (0.85 + 0.3 * rng.random())
                pts.append((cx + sway + side * out, y0 + (y1 - y0) * (f * 0.92 + 0.08 * rng.random()) + height * 0.012))
                pts.append((cx + sway + side * out * (0.62 + 0.12 * rng.random()), y0 + (y1 - y0) * f * 0.86))
    poly = [(cx + lean * height, top - height * 0.03)] + right + [(cx + width * 0.04, base + 6), (cx - width * 0.04, base + 6)] + left[::-1]
    draw.polygon(poly, fill=255)


def footprints(c, path, color, size=7):
    def draw(d):
        for i, (x, y, s) in enumerate(path):
            off = (-1) ** i * s * 1.6
            d.ellipse((x + off - s * 1.5, y - s * 0.55, x + off + s * 1.5, y + s * 0.55), fill=255)
    c.fill(c.mask(draw, 1.2), color, 0.85)


def trail(x0, y0, x1, y1, steps, s0, s1, bend=0.0):
    out = []
    for i in range(steps):
        t = i / (steps - 1)
        x = x0 + (x1 - x0) * t + bend * np.sin(t * np.pi)
        y = y0 + (y1 - y0) * t
        out.append((x, y, s0 + (s1 - s0) * t))
    return out


def cat(draw, x, y, s):
    """A sitting cat seen from behind against a window: (x, y) is where it sits."""
    draw.ellipse((x - 0.55 * s, y - 1.25 * s, x + 0.55 * s, y), fill=255)            # body
    draw.ellipse((x - 0.36 * s, y - 1.85 * s, x + 0.36 * s, y - 1.15 * s), fill=255)  # head
    draw.polygon([(x - 0.34 * s, y - 1.62 * s), (x - 0.30 * s, y - 2.12 * s), (x - 0.06 * s, y - 1.80 * s)], fill=255)
    draw.polygon([(x + 0.34 * s, y - 1.62 * s), (x + 0.30 * s, y - 2.12 * s), (x + 0.06 * s, y - 1.80 * s)], fill=255)
    draw.line([(x + 0.45 * s, y - 0.1 * s), (x + 0.95 * s, y - 0.25 * s), (x + 1.05 * s, y - 0.75 * s)], fill=255, width=max(2, int(0.16 * s)))


def low_noise(rng, scale, blur):
    small = rng.random((H // scale + 2, W // scale + 2)).astype(np.float32)
    img = Image.fromarray((small * 255).astype(np.uint8)).resize((W + 2 * scale, H + 2 * scale), Image.BICUBIC)
    img = img.filter(ImageFilter.GaussianBlur(blur))
    return np.asarray(img, np.float32)[scale:scale + H, scale:scale + W] / 255


def ridge(c, y, amp, color, alpha, seed, blur):
    rng = np.random.default_rng(seed)
    xs = np.linspace(-50, W + 50, 9)
    ys = y + rng.uniform(-amp, amp, xs.size)
    def draw(d):
        pts = []
        for x in range(-50, W + 51, 8):
            pts.append((x, float(np.interp(x, xs, ys)) + 8 * np.sin(x / 37.0)))
        d.polygon(pts + [(W + 50, H), (-50, H)], fill=255)
    c.fill(c.mask(draw, blur), color, alpha)


def trees(c, specs, color, blur=0, snow=0.0, seed=0):
    rng = np.random.default_rng(seed)
    def draw(d):
        for cx, base, h, w in specs:
            pine(d, cx, base, h, w, rng)
    m = c.mask(draw, blur)
    c.fill(m, color)
    if snow:
        # snow resting on the upper faces of the branches
        edge = np.clip(m - np.roll(m, 4, axis=0), 0, 1) * (low_noise(rng, 6, 1.2)[..., None] > 0.45)
        c.fill(edge, rgb(150, 166, 210), snow)


def band(rng, n, y, hmin, hmax, x0=0, x1=W):
    return [(rng.uniform(x0, x1), y + rng.uniform(-8, 8), h, h * rng.uniform(0.32, 0.42))
            for h in rng.uniform(hmin, hmax, n)]


def pension(c, x, base, w, h, warm):
    """Main house (gable, two floors and an attic) and a lower wing to the right."""
    roof_h = h * 0.56
    body = (x, base - h, x + w, base)
    wing = (x + w * 0.62, base - h * 0.6, x + w * 1.5, base)
    chimney = (x + w * 0.72, base - h - roof_h * 0.62, x + w * 0.8, base - h - roof_h * 0.12)
    def walls(d):
        d.rectangle(chimney, fill=255)
        d.rectangle(wing, fill=255)
        d.polygon([(wing[0], wing[1]), (wing[0], wing[1] - h * 0.18), (wing[2] - w * 0.04, wing[1] - h * 0.06), (wing[2], wing[1])], fill=255)
        d.rectangle(body, fill=255)
        d.polygon([(x - w * 0.09, base - h), (x + w / 2, base - h - roof_h), (x + w * 1.09, base - h)], fill=255)
    c.fill(c.mask(walls), rgb(19, 19, 31))
    def roof(d):
        # thick snow caps with a slight overhang
        d.polygon([(x - w * 0.12, base - h + 6), (x + w / 2, base - h - roof_h - 8), (x + w * 1.12, base - h + 6),
                   (x + w * 1.08, base - h + 14), (x + w / 2, base - h - roof_h + 10), (x - w * 0.08, base - h + 14)], fill=255)
        d.polygon([(wing[0], wing[1] - h * 0.2), (wing[2] - w * 0.04, wing[1] - h * 0.07), (wing[2] + w * 0.08, wing[1] + 6),
                   (wing[2] + w * 0.04, wing[1] + 12), (wing[0], wing[1] - h * 0.08)], fill=255)
        d.rectangle((chimney[0] - 4, chimney[1] - 8, chimney[2] + 4, chimney[1] + 2), fill=255)
    c.fill(c.mask(roof, 1.2), rgb(132, 146, 190))
    # windows: attic (with the cat), two floors, the wing
    ww, wh = w * 0.11, h * 0.19
    centers = [(x + w * 0.5, base - h - roof_h * 0.36),
               (x + w * 0.22, base - h * 0.64), (x + w * 0.5, base - h * 0.64),
               (x + w * 0.22, base - h * 0.27),
               (x + w * 1.08, base - h * 0.3), (x + w * 1.3, base - h * 0.3)]
    windows = [(cx - ww / 2, cy - wh / 2, cx + ww / 2, cy + wh / 2) for cx, cy in centers]
    door = (x + w * 0.44, base - h * 0.4, x + w * 0.58, base)
    def lights(d):
        for r in windows:
            d.rectangle(r, fill=255)
        d.rectangle(door, fill=200)
    m = c.mask(lights)
    c.fill(m, warm)
    c.add(c.mask(lights, 10), warm, 0.6)
    c.add(c.mask(lights, 34), warm, 0.42)
    c.add(c.mask(lights, 90), warm, 0.22)
    def bars(d):
        for l, t, r, b in windows:
            d.line([((l + r) / 2, t), ((l + r) / 2, b)], fill=255, width=2)
            d.line([(l, (t + b) / 2), (r, (t + b) / 2)], fill=255, width=2)
    c.fill(c.mask(bars), rgb(34, 24, 18), 0.85)
    l, t, r, b = windows[0]
    c.fill(c.mask(lambda d: cat(d, (l + r) / 2 - (r - l) * 0.1, b - 1, (b - t) * 0.44)), rgb(12, 9, 10))
    # light falling out onto the snow in front of the ground-floor openings
    def spill(d):
        for l, t, r, b in windows[3:] + [door]:
            d.polygon([(l, base + 2), (r, base + 2), (r + (r - l) * 1.6, base + h * 0.42), (l - (r - l) * 1.6, base + h * 0.42)], fill=255)
    c.add(c.mask(spill, 22), warm, 0.3)
    return chimney


def smoke(c, x, y):
    rng = np.random.default_rng(7)
    def draw(d):
        for i in range(16):
            t = i / 15
            r = 8 + 44 * t
            cx, cy = x + 70 * t ** 1.3 + rng.uniform(-6, 6), y - 280 * t
            d.ellipse((cx - r, cy - r * 0.6, cx + r, cy + r * 0.6), fill=int(160 * (1 - t) ** 1.2))
    c.add(c.mask(draw, 14), rgb(120, 132, 176), 0.2)


def walker(d, x, y, s, step, kind):
    """Seen from behind. kind 'm': short jacket and trousers; 'f': long coat, hair over the collar."""
    head = 0.09 * s
    d.ellipse((x - head, y - s, x + head, y - s + 2 * head), fill=255)
    if kind == 'f':
        d.polygon([(x - head * 1.15, y - s + head), (x + head * 1.15, y - s + head), (x + head * 1.3, y - 0.72 * s), (x - head * 1.3, y - 0.72 * s)], fill=255)
    hem = 0.2 if kind == 'f' else 0.42
    d.polygon([(x - 0.08 * s, y - 0.84 * s), (x + 0.08 * s, y - 0.84 * s), (x + 0.19 * s, y - 0.77 * s), (x + 0.21 * s, y - 0.6 * s),
               (x + (0.23 if kind == 'f' else 0.2) * s, y - hem * s), (x - (0.23 if kind == 'f' else 0.2) * s, y - hem * s),
               (x - 0.21 * s, y - 0.6 * s), (x - 0.19 * s, y - 0.77 * s)], fill=255)
    # arms close to the body, one swinging
    d.polygon([(x - 0.2 * s, y - 0.76 * s), (x - 0.25 * s - step * s, y - 0.47 * s), (x - 0.2 * s - step * s, y - 0.45 * s), (x - 0.15 * s, y - 0.7 * s)], fill=255)
    d.polygon([(x + 0.2 * s, y - 0.76 * s), (x + 0.25 * s + step * s, y - 0.47 * s), (x + 0.2 * s + step * s, y - 0.45 * s), (x + 0.15 * s, y - 0.7 * s)], fill=255)
    top = y - (hem + 0.02) * s
    d.polygon([(x - 0.12 * s, top), (x - 0.01 * s, top), (x - 0.04 * s + step * s, y), (x - 0.13 * s + step * s, y)], fill=255)
    d.polygon([(x + 0.01 * s, top), (x + 0.12 * s, top), (x + 0.13 * s - step * s, y), (x + 0.04 * s - step * s, y)], fill=255)


def scene(path):
    c = Canvas(41)
    rng = np.random.default_rng(41)
    horizon = 1010
    c.px[:] = vertical(rgb(4, 6, 16), rgb(48, 60, 110), 0, horizon + 40)
    c.px *= (0.9 + 0.2 * low_noise(rng, 60, 30))[..., None]          # soft clouds
    c.radial(330, 980, 760, rgb(60, 72, 124), 0.32, 1.4)              # snow light
    ridge(c, 905, 40, rgb(58, 70, 118), 0.55, 1, 6)                   # far slopes
    ridge(c, 950, 30, rgb(46, 56, 98), 0.6, 2, 4)
    trees(c, band(rng, 120, horizon + 4, 60, 150), rgb(36, 44, 82), blur=2.5, seed=1)
    trees(c, band(rng, 40, horizon + 18, 130, 260, 520, 1060), rgb(24, 30, 58), blur=1.2, seed=2)
    def snowfield(d):
        pts = [(x, horizon + 10 + 12 * np.sin(x / 140) + 6 * np.cos(x / 53)) for x in range(-10, W + 11, 10)]
        d.polygon(pts + [(W + 10, H), (-10, H)], fill=255)
    m = c.mask(snowfield, 3)
    c.px = c.px * (1 - m) + vertical(rgb(70, 82, 128), rgb(10, 12, 24), horizon, H) * m
    def drifts(d):
        for _ in range(26):
            x, y, w = rng.uniform(-100, W), rng.uniform(horizon + 80, H - 100), rng.uniform(200, 520)
            d.ellipse((x, y, x + w, y + w * 0.16), fill=int(rng.uniform(60, 160)))
    c.add(c.mask(drifts, 26), rgb(70, 80, 120), 0.25)
    warm = rgb(255, 198, 116)
    c.radial(270, 1060, 360, rgb(255, 168, 88), 0.32, 1.8, sy=0.42)
    trees(c, band(rng, 4, 1046, 230, 360, 20, 90), rgb(13, 16, 32), snow=0.35, seed=3)
    chimney = pension(c, 100, 1050, 270, 180, warm)
    smoke(c, (chimney[0] + chimney[2]) / 2, chimney[1] - 6)
    trees(c, band(rng, 3, 1052, 260, 400, 520, 600), rgb(13, 16, 32), snow=0.35, seed=4)
    # the two walkers, their shadows and the tracks behind them
    fx, fy = 345, 1275
    footprints(c, trail(fx + 210, 1730, fx + 6, fy + 14, 22, 12, 4.5, bend=60), rgb(18, 20, 42))
    pair = lambda d: (walker(d, fx - 34, fy, 168, 0.035, 'm'), walker(d, fx + 34, fy - 6, 150, -0.03, 'f'))
    c.fill(c.mask(lambda d: d.ellipse((fx - 120, fy - 10, fx + 110, fy + 22), fill=255), 10), rgb(14, 18, 40), 0.55)
    blue = rgb(52, 104, 236)
    c.add(c.mask(pair, 14), blue, 0.16)
    c.fill(c.mask(pair, 0.6), blue)
    # framing firs, snow on their branches
    trees(c, [(-20, 1250, 1050, 420), (90, 1320, 720, 300)], rgb(4, 5, 11), snow=0.5, seed=5)
    trees(c, [(1150, 1300, 1350, 520), (1010, 1350, 860, 360)], rgb(4, 5, 11), snow=0.5, seed=6)
    # snow: far, near, and out-of-focus flakes
    def flakes(n, smin, smax, seed, region=lambda x, y: True):
        r = np.random.default_rng(seed)
        def draw(d):
            for _ in range(n):
                x, y, s = r.uniform(0, W), r.uniform(0, H), r.uniform(smin, smax)
                if region(x, y):
                    d.ellipse((x - s, y - s, x + s, y + s), fill=int(255 * r.uniform(0.45, 1)))
        return draw
    c.add(c.mask(flakes(2600, 0.6, 1.4, 11)), rgb(220, 228, 255), 0.6)
    c.add(c.mask(flakes(900, 1.3, 2.4, 12)), rgb(235, 240, 255), 0.85)
    c.add(c.mask(flakes(110, 4, 10, 13), 4), rgb(235, 240, 255), 0.45)
    # vignette and grain
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    v = 1 - 0.6 * np.clip(np.sqrt(((x - W * 0.42) / (W * 0.8)) ** 2 + ((y - H * 0.5) / (H * 0.72)) ** 2), 0, 1) ** 2.3
    c.px *= v[..., None]
    img = np.clip(c.px + c.rng.normal(0, 0.007, c.px.shape).astype(np.float32), 0, 1)
    Image.fromarray((img * 255).astype(np.uint8)).save(path, quality=90)


if __name__ == '__main__':
    scene(sys.argv[1])
