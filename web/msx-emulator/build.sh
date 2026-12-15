#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 prepare.py
# The core has no dependencies: no registry or network access after prepare.py.
# Name sources relative to this directory, as the offline rebuild does.
CARGO_ENCODED_RUSTFLAGS="--remap-path-prefix=$(pwd -P)=." \
  cargo build --frozen --offline --target wasm32-unknown-unknown --release -j 4
mkdir -p ../public/emulator
cp target/wasm32-unknown-unknown/release/msx_player.wasm ../public/emulator/msx.wasm
node --input-type=module -e '
  import {readFileSync} from "node:fs";
  const mod = new WebAssembly.Module(readFileSync("../public/emulator/msx.wasm"));
  if (WebAssembly.Module.imports(mod).length) throw Error("Unexpected WASM imports");
  new WebAssembly.Instance(mod);
'
python3 sources.py
