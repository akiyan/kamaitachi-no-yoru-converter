"""Patch kamaitachi_charmap_full.json (char -> "0xCODE") with the manually
verified charmap corrections.

charmap_by_code.json (code -> char) is NOT a clean bijection: the OCR gave some
*unused duplicate* glyphs the same label as a real char, so naively inverting it
picks wrong representatives (e.g. い -> ぃ, ル -> 斗, は -> 陸). The correct
representative per char is the one the game actually uses, which the original
charmap pipeline already resolved. So kamaitachi_charmap_full.json is treated as
a committed source (the pipeline's good representatives) and we only OVERLAY the
verified per-glyph corrections from fix_charmap_typos (ベ, ？, 。, 、, 』, 聞, 劣 …).

Re-runnable and idempotent: overlaying the fixed entries repeatedly is a no-op.
(Do not regenerate this file from charmap_by_code.json alone -- the duplicate
labels would corrupt common glyphs.)
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
FULL = TOOLS.parent / "out/gfx/font/charmap/kamaitachi_charmap_full.json"


def _corrections():
    spec = importlib.util.spec_from_file_location("fct", TOOLS / "fix_charmap_typos.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.CORRECTIONS  # {code: (old_char, new_char, note)}


def main():
    full = json.loads(FULL.read_text())
    before = dict(full)
    for code, (_old_char, new_char, _note) in sorted(_corrections().items()):
        full[new_char] = "0x%04X" % code  # corrected char -> its verified glyph code
    # Note: we only OVERLAY (never delete). A reassigned char like 関 is re-set by
    # its own correction (0x0020). Phantom labels (謗/葛) left pointing at a now-
    # different glyph are harmless -- the game text uses the corrected char, not them.
    FULL.write_text(json.dumps(full, ensure_ascii=False, indent=0) + "\n")
    changed = {k: full.get(k) for k in set(before) | set(full) if before.get(k) != full.get(k)}
    print("patched %s : %d chars (%d changed: %s)"
          % (FULL.name, len(full), len(changed),
             ", ".join("%s=%s" % (k, v) for k, v in list(changed.items())[:12])))


if __name__ == "__main__":
    main()
