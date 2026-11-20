"""Tune shape-weighted scoring of OCR votes; report known-28 accuracy."""
import sys, json, argparse
from pathlib import Path
from romlib import load_rom
from render_huffman_preview import Font
from shape_verify import normalize, glyph_bitmap, similarity

ap = argparse.ArgumentParser()
ap.add_argument("--votes", default="votes_tess.json")
ap.add_argument("--mode", choices=["majority", "shapefilter", "shapeweight"], default="shapeweight")
ap.add_argument("--thr", type=float, default=0.55)
ap.add_argument("--alpha", type=float, default=2.0)
ap.add_argument("--minvotes", type=int, default=1)
args = ap.parse_args()

rom = load_rom(); font = Font(rom)
votes = {int(k, 16): v for k, v in json.loads(Path(args.votes).read_text()).items()}
known = json.load(open(Path(__file__).parent.parent /
    "out/gfx/font/web_check/kamaitachi_rom_web_check_mapping.json"))
kbc = {int(v, 16): k for k, v in known.items() if int(v, 16) != 0}

_normcache = {}
def gnorm(c):
    if c not in _normcache:
        _normcache[c] = normalize(glyph_bitmap(font, c))
    return _normcache[c]

def decide(code, cnt):
    items = list(cnt.items())
    total = sum(cnt.values())
    if args.mode == "majority":
        return max(items, key=lambda kv: kv[1])[0]
    rn = gnorm(code)
    scored = []
    for ch, v in items:
        s = similarity(rn, ch) if len(ch) == 1 else 0.0
        if args.mode == "shapefilter":
            if s >= args.thr:
                scored.append((ch, v, s))
        else:  # shapeweight
            scored.append((ch, v * (s ** args.alpha), s))
    if not scored:
        # fall back to plain majority
        return max(items, key=lambda kv: kv[1])[0]
    if args.mode == "shapefilter":
        return max(scored, key=lambda t: t[1])[0]
    return max(scored, key=lambda t: t[1])[0]

ok = bad = miss = 0
wrong = []
for code, ch in sorted(kbc.items()):
    cnt = votes.get(code)
    if not cnt:
        miss += 1; continue
    got = decide(code, cnt)
    if got == ch: ok += 1
    else: bad += 1; wrong.append((code, ch, got, cnt))
for code, ch, got, cnt in wrong:
    print(f"  WRONG 0x{code:04X} exp {ch!r} got {got!r} votes={cnt}")
print(f"mode={args.mode} thr={args.thr} alpha={args.alpha} :: ok={ok} wrong={bad} miss={miss} (of {len(kbc)})")
