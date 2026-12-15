#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 prepare.py
cargo fetch --locked
# MD and GG do not use the common library's random power-on RAM helper.
# Use the same diagnostic paths as the offline build, even with a local registry.
sep=$(printf '\037')
flags='--cfg=getrandom_backend="unsupported"'
for registry in "${CARGO_HOME:-$HOME/.cargo}"/registry/src/*; do
  [ -d "$registry" ] || continue
  flags="${flags}${sep}--remap-path-prefix=$(realpath "$registry")=vendor"
done
CARGO_ENCODED_RUSTFLAGS="$flags" cargo build --frozen --target wasm32-unknown-unknown --release -j 4
mkdir -p ../public/emulator
cp target/wasm32-unknown-unknown/release/sega_player.wasm ../public/emulator/player.wasm
node --input-type=module -e '
  import {readFileSync} from "node:fs";
  const mod = new WebAssembly.Module(readFileSync("../public/emulator/player.wasm"));
  if (WebAssembly.Module.imports(mod).length) throw Error("Unexpected WASM imports");
  new WebAssembly.Instance(mod);
'
python3 sources.py
