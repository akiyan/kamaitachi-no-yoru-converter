import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import {probe} from './probe.mjs';

const mod = await WebAssembly.compile(await readFile('dist/emulator/player.wasm'));
assert.deepEqual(WebAssembly.Module.imports(mod), []);

for (const target of ['md', 'gg']) test(`${target}: standalone WASM and battery round trip`, () => {
  const data = probe(target);
  let save = new Uint8Array();
  for (const expected of [1, 2]) {
    const core = new WebAssembly.Instance(mod).exports;
    const ptr = core.prepare(data.length, save.length);
    new Uint8Array(core.memory.buffer, ptr, data.length).set(data);
    new Uint8Array(core.memory.buffer, core.sram(), save.length).set(save);
    core.boot(target === 'gg');
    assert.equal(core.step(0), 32768);
    save = new Uint8Array(core.memory.buffer, core.sram(), 32768).slice();
    assert.equal(save[0], expected);
    assert.equal(core.step(0), 0);
    assert.ok(core.width() >= 160 && core.height() >= 144);
    const rgba = new Uint8Array(core.memory.buffer, core.pixels(), core.width() * core.height() * 4);
    assert.ok(rgba.every((value, i) => i % 4 !== 3 || value === 255), 'ImageData must be opaque');
    assert.ok(core.samples() > 750 && core.samples() < 850);
    if (target === 'gg') {
      assert.equal(save[1], 63);
      assert.equal(core.step(16), 32768);
      assert.equal(new Uint8Array(core.memory.buffer, core.sram(), 2)[1], 47);
    }
  }
});

const msx = await WebAssembly.compile(await readFile('dist/emulator/msx.wasm'));
assert.deepEqual(WebAssembly.Module.imports(msx), []);

test('msx: C-BIOS, ASCII16-X, FM-PAC SRAM round trip and keys', () => {
  const data = probe('msx');
  let save = new Uint8Array();
  for (const expected of [0, 1]) { // the fresh SRAM is FFh
    const core = new WebAssembly.Instance(msx).exports;
    const ptr = core.prepare(data.length, save.length);
    new Uint8Array(core.memory.buffer, ptr, data.length).set(data);
    new Uint8Array(core.memory.buffer, core.sram(), save.length).set(save);
    core.boot(2);
    let dirty = 0;
    for (let i = 0; i < 300 && !dirty; i++) dirty = core.step(0);
    assert.equal(dirty, 8190);
    save = new Uint8Array(core.memory.buffer, core.sram(), 8190).slice();
    assert.deepEqual([...save.subarray(0, 2)], [expected, 0xff]);
    assert.equal(core.step(0), 0);
    assert.equal(core.rate(), 44100);
    assert.ok(core.samples() > 700 && core.samples() < 780);
    assert.ok(core.width() >= 256 && core.height() >= 192);
    const rgba = new Uint8Array(core.memory.buffer, core.pixels(), core.width() * core.height() * 4);
    assert.ok(rgba.every((value, i) => i % 4 !== 3 || value === 255), 'ImageData must be opaque');
    // Up, A (SPACE) and START (RETURN, row 7): row 8 sees up and SPACE only.
    assert.equal(core.step(1 | 16 | 64), 8190);
    assert.equal(new Uint8Array(core.memory.buffer, core.sram(), 2)[1], 0xff & ~0x20 & ~0x01);
    assert.equal(core.step(0), 8190);
    assert.equal(new Uint8Array(core.memory.buffer, core.sram(), 2)[1], 0xff);
  }
});
