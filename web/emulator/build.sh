#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 prepare.py
# MD and GG do not use the common library's random power-on RAM helper.
export RUSTFLAGS='--cfg getrandom_backend="unsupported"'
cargo build --locked --target wasm32-unknown-unknown --release -j 4
mkdir -p ../public/emulator
cp target/wasm32-unknown-unknown/release/sega_player.wasm ../public/emulator/player.wasm
node --input-type=module -e '
  import {readFileSync} from "node:fs";
  const mod = new WebAssembly.Module(readFileSync("../public/emulator/player.wasm"));
  if (WebAssembly.Module.imports(mod).length) throw Error("Unexpected WASM imports");
  new WebAssembly.Instance(mod);
'
python3 sources.py
