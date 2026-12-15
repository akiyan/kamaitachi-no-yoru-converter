// Compare synthetic artifacts (including a z80.lib division helper) in a real Worker.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { chromium } from 'playwright';

const engine = new URL('../../targets/gg/engine/src/', import.meta.url);
const sources = {
  // With these synthetic tables, credits_frame exercises an equal-cost tie
  // in SDCC's register allocator. Unmodified libc++ emits two extra moves.
  'src/text_bank.c': readFileSync(new URL('text_bank.c', engine), 'utf8'),
  'src/text_shared.h': readFileSync(new URL('text_shared.h', engine), 'utf8'),
  'inc/layout.h': `#define ADD 42
#define DISSOLVE_STEPS 1
#define DISSOLVE_STAY 1
#define DISSOLVE_MASKS {{0}}
#define TEXT_MORPH_COUNT 1
#define TEXT_MORPH_MAPS {{0}}
#define NOISE_BRIGHTEN 44
#define NOISE_SLOTS 12
#define NOISE_RAMP 14
#define NOISE_COLORS {{0}}
#define NOISE_OFFSETS {0}
#define SCENE_SNOW_SLOT 28
#define CREDITS_PAGES 1
#define CREDITS_TABLE {{0}}
#define CREDITS_BANK 14
`,
  'zero.s': '.module zero\n.globl _main, _mydiv\n.area _CODE\n_main::\n call _mydiv\n ret\n',
  'one.c': '#include "layout.h"\n#include <string.h>\nunsigned mydiv(unsigned a, unsigned b) { return (a + ADD) / b; }\n',
};
const commands = [
  ['sdasz80', '-plosgff', '-o', 'zero.rel', 'zero.s'],
  ['sdcc', '-mz80', '-c', '--opt-code-speed', '--codeseg', 'BANK1', '--constseg', 'BANK1',
    '-I', 'inc', '-o', 'one.rel', 'one.c'],
  ['sdcc', '-mz80', '--no-std-crt0', '--code-loc', '0x0100', '--data-loc', '0xC000',
    '-Wl-b_BANK1=0x4000', '-o', 'output.ihx', 'zero.rel', 'one.rel'],
  ['sdcc', '-mz80', '-c', '--opt-code-speed', '--codeseg', 'BANK1', '--constseg', 'BANK1',
    '-I', 'inc', '-o', 'text_bank.rel', 'src/text_bank.c'],
];
const outputs = ['zero.rel', 'one.rel', 'output.ihx', 'output.noi', 'text_bank.rel'];

// Browser-side mock of the synchronous subset of Pyodide.FS.
async function worker({ data: { sources, commands, outputs } }) {
  try {
    const { loadSdcc } = await import('/index.js');
    const run = await loadSdcc(new URL('/sdcc/', location.href));
    const files = new Map(Object.entries(sources).map(([k, v]) => [k, new TextEncoder().encode(v)]));
    const fs = {
      readFile: path => files.get(path),
      writeFile: (path, data) => files.set(path, data),
      readdir: dir => [...files.keys()].filter(k => k.startsWith(dir)).map(k => k.slice(dir.length)),
    };
    // No network access is needed once the tools have loaded.
    self.fetch = () => { throw new Error('unexpected fetch'); };
    self.XMLHttpRequest = undefined;
    let failure;
    files.set('bad.c', new TextEncoder().encode('void f(void) { unknown(); return 1 + ; }\n'));
    try { run([...commands[1].slice(0, -2), 'bad.rel', 'bad.c'], fs); } catch (e) { failure = String(e); }
    for (const argv of commands) run(argv, fs);
    self.postMessage({ failure, data: outputs.map(path => new TextDecoder().decode(files.get(path))) });
  } catch (e) { self.postMessage({ error: e.stack }); }
}

test('Web Worker compiles, assembles, links and matches SDCC 4.5.0 #15242', async t => {
  assert.match(execFileSync('sdcc', ['-v'], { encoding: 'utf8' }), /4\.5\.0 #15242/);
  const cwd = mkdtempSync(join(tmpdir(), 'sdcc-test-'));
  t.after(() => rmSync(cwd, { recursive: true }));
  mkdirSync(join(cwd, 'inc'));
  mkdirSync(join(cwd, 'src'));
  for (const [name, text] of Object.entries(sources)) writeFileSync(join(cwd, name), text);
  for (const [exe, ...args] of commands) execFileSync(exe, args, { cwd });
  const expected = outputs.map(file => readFileSync(join(cwd, file), 'utf8'));
  const browser = await chromium.launch({ args: ['--js-flags=--max-wasm-compilation-tasks=2'] });
  t.after(() => browser.close());
  const page = await browser.newPage();
  await page.route('**/*', route => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/') return route.fulfill({ contentType: 'text/html', body: '<!doctype html>' });
    if (pathname === '/worker.js') return route.fulfill({ contentType: 'text/javascript', body: `onmessage = ${worker};` });
    const base = pathname === '/index.js' ? './' : '../public/runtime/';
    const body = readFileSync(new URL(base + pathname.slice(1), import.meta.url));
    return route.fulfill({ contentType: pathname.endsWith('js') ? 'text/javascript' : 'application/octet-stream', body });
  });
  await page.goto('https://local.invalid/');
  const result = await page.evaluate(input => new Promise((resolve, reject) => {
    setTimeout(() => reject(new Error('Worker did not finish')), 15000);
    const compiler = new Worker('/worker.js', { type: 'module' });
    compiler.onmessage = event => resolve(event.data);
    compiler.onerror = event => reject(new Error(event.message));
    compiler.postMessage(input);
  }), { sources, commands, outputs });
  assert.ifError(result.error);
  assert.match(result.failure, /sdcc .*bad\.c.*\n.*(?:error|warning)/);
  assert.deepEqual(result.data, expected);
});
