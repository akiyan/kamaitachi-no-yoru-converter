import { build } from "esbuild";
import { copyFile, mkdir } from "node:fs/promises";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "../..");
const player = resolve(root, "player");
const out = resolve(root, "out/scenario_player_v000");

await mkdir(out, { recursive: true });
await build({
  entryPoints: [resolve(player, "src/main.js")],
  outfile: resolve(out, "app.js"),
  bundle: true,
  format: "iife",
  platform: "browser",
  target: ["chrome100", "firefox100", "safari15"],
  minify: false,
  sourcemap: false,
  legalComments: "none",
});
await Promise.all([
  copyFile(resolve(player, "src/index.html"), resolve(out, "index.html")),
  copyFile(resolve(player, "src/styles.css"), resolve(out, "styles.css")),
]);
console.log(`built ${out}/index.html`);
