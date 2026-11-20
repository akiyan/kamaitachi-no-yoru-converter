"""Quick eval: known-28 accuracy + 469-char checklist coverage from current map."""
import json
from pathlib import Path
from verify_charmap import CHECKLIST

OUT = Path(__file__).resolve().parent.parent / "out/gfx/font/charmap"
by_code = json.load(open(OUT / "charmap_by_code.json"))
known = json.load(open(Path(__file__).resolve().parent.parent /
    "out/gfx/font/web_check/kamaitachi_rom_web_check_mapping.json"))

ok = bad = miss = 0; wrong = []
for ch, hx in known.items():
    if int(hx, 16) == 0:
        continue
    got = by_code.get(hx.upper()) or by_code.get(hx)
    if got == ch: ok += 1
    elif got is None: miss += 1
    else: bad += 1; wrong.append((hx, ch, got))

mapped_chars = set(by_code.values())
cl = list(dict.fromkeys(CHECKLIST))
clmiss = [c for c in cl if c not in mapped_chars]
print(f"KNOWN-28: ok={ok} wrong={bad} miss={miss}  " +
      " ".join(f"{hx}:{ch}->{got}" for hx, ch, got in wrong))
print(f"CHECKLIST: {len(cl)-len(clmiss)}/{len(cl)} present; missing({len(clmiss)}): "
      f"{''.join(clmiss)}")
