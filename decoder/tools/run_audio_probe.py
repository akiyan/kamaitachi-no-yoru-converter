"""Run the unmodified-ROM audio trace in MesenCE headlessly."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LUA = ROOT / "tools" / "mesen_audio_probe.lua"
DEFAULT_MESEN = ROOT / "refs" / "mesence_v2.2.1" / "Mesen"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rom", type=Path, default=ROOT / "original.smc")
    parser.add_argument("--mesen", type=Path, default=DEFAULT_MESEN)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "out" / "audio_runtime" / "probe_v000")
    parser.add_argument("--stop-frame", type=int, default=12000)
    parser.add_argument("--input-start", type=int, default=1500)
    parser.add_argument("--input-end", type=int, default=11000)
    parser.add_argument("--timeout", type=int, default=45)
    args = parser.parse_args()
    if not args.mesen.is_file() or not os.access(args.mesen, os.X_OK):
        raise SystemExit(f"MesenCE executable missing: {args.mesen}")
    if not shutil.which("xvfb-run"):
        raise SystemExit("xvfb-run is required")
    args.output.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "KAMAI_AUDIO_PROBE_OUT": str(args.output.resolve()),
        "KAMAI_AUDIO_PROBE_STOP": str(args.stop_frame),
        "KAMAI_AUDIO_PROBE_INPUT_START": str(args.input_start),
        "KAMAI_AUDIO_PROBE_INPUT_END": str(args.input_end),
    })
    command = [
        "xvfb-run", "-a", str(args.mesen), "--testRunner",
        f"--timeout={args.timeout}", str(LUA), str(args.rom),
    ]
    with (args.output / "mesen.log").open("w", encoding="utf-8") as log:
        subprocess.run(command, cwd=ROOT, env=env, stdout=log,
                       stderr=subprocess.STDOUT, check=True)
    print(args.output / "events.csv")


if __name__ == "__main__":
    main()
