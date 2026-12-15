import type {PyodideInterface} from 'pyodide';
// Load the .NET entry at module startup, before the first message event.
import {initMml} from '../runtime/mml/bridge.js';

async function bytes(url: string) {
  const response = await fetch(url);
  if (!response.ok) throw Error(`Missing runtime (${response.status})`);
  return new Uint8Array(await response.arrayBuffer());
}

export async function engine(base: string, notify: (phase: string, done: number, total: number) => void,
                             detail: (label: string, done: number, total: number, unit: string) => void) {
  const load = (name: string) => import(/* @vite-ignore */ base + name);
  const [{loadPyodide}, {resample}, archive, stamp] = await Promise.all([
    load('python/pyodide.mjs'), load('pcm/pcm.mjs'),
    bytes(base + 'conversion.zip'), bytes(base + 'mml/REVISION'),
  ]);
  notify('音楽コンパイラの初期化', 0, 1);
  const compile = await initMml();
  notify('変換プログラムの初期化', 0, 1);
  const py: PyodideInterface = await loadPyodide({indexURL: base + 'python/', stdout() {}, stderr() {}});
  notify('画像変換の初期化', 0, 1);
  await py.loadPackage(['numpy', 'pillow'], {messageCallback() {}});
  py.unpackArchive(archive, 'zip');
  py.FS.writeFile('REVISION', stamp);
  notify('コンパイラの照合', 0, 1);
  py.registerJsModule('pcm_js', {resample});
  py.registerJsModule('web_js', {notify, detail, compile});
  py.runPython('import browser; browser.install()');
  const spc = await load('spc/index.js');
  return {py, enableSound(rom: Uint8Array) {
    py.registerJsModule('spc_js', {
      trace: (id: number, seconds: number, clock: string, control: number, controls: string) =>
        JSON.stringify(spc.trace(rom, id, seconds, clock, control ?? null, JSON.parse(controls),
          (elapsed: number) => detail('音源を解析中', elapsed, seconds, '秒'))),
      echo: (id: number, control: number, seconds: number) => JSON.stringify(spc.echoOf(rom, id, control ?? null, seconds)),
      sample: (id: number, pitch: number, a: number, b: number, gain: number, duration: number, echo: string) =>
        spc.renderSample(rom, id, pitch, a, b, gain, duration, JSON.parse(echo)),
    });
    // Modules imported before the job's temporary workspace exists resolve
    // romlib's default path relative to the bundled decoder/tools directory.
    py.FS.writeFile('decoder/original.smc', rom);
    py.runPython('browser.source()');
  }, async prepareStory(target: string, rom: Uint8Array) {
    const {effects} = await load('pcm/effects.mjs');
    py.registerJsModule('effects_js', effects(spc, rom));
    py.runPython('from pcm import effects; effects.install()');
    if (target === 'md') {
      py.registerJsModule('m68k_js', await (await load('megadrive/bridge.mjs')).init(py.FS));
    } else {
      const run = await (await load('sdcc/index.js')).loadSdcc(base + 'sdcc/');
      py.registerJsModule('sdcc_js', {run: (argv: string[]) => run(argv, py.FS)});
      py.runPython('from z80 import linker; linker.install()');
    }
  }};
}
