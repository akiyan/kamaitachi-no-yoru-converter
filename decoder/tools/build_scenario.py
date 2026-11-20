"""Reproducibly (re)generate the scenario deliverables under docs/scenario/.

Runs the full deterministic pipeline from the ROM:
  1. fix_charmap_typos.py  — apply manually-verified charmap corrections (idempotent)
  2. export_charmap_full.py — refresh the portable character map
  3. export_scenario_ir.py  — all three real roots, portable basic-block JSON
  4. validate_scenario_ir.py — structural/lossless-field invariants
  5. script_text.py         — main-route body (control-flow following)
  6. script_graph.py        — readable opening-root branch graph

Output is deterministic given (original.smc + out/gfx/font/charmap/charmap_by_code.json
+ these scripts); only the per-run timestamp in the filename and the ChangeLog line
vary. New files are written with a `scenario_<YYYYMMDDHHMMSS>_<type>.md` name and old
versions are never deleted.

Usage:  python3 tools/build_scenario.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
STEPS = [
    ["fix_charmap_typos.py"],
    ["export_charmap_full.py"],
    ["export_scenario_ir.py"],
    ["validate_scenario_ir.py"],
    ["script_text.py", "-n", "60000"],
    ["script_graph.py", "--max-nodes", "570"],
]


def main():
    for step in STEPS:
        print("== running:", " ".join(step))
        r = subprocess.run([sys.executable, *[str(TOOLS / step[0])], *step[1:]], cwd=TOOLS)
        if r.returncode != 0:
            sys.exit("step failed: %s" % step[0])
    print("done. outputs in docs/scenario/")


if __name__ == "__main__":
    main()
