import test from 'node:test';
import assert from 'node:assert/strict';
import { SPC700 } from '../spc/core.js';
import { DSP } from '../spc/dsp.js';
import { Host, renderSample, soundDescriptor, trace } from '../spc/index.js';

// All inputs here are synthetic. The expected samples and event rows were
// computed with the CLI's Python core on the same generated data.
function machine(program) {
  const ram = new Uint8Array(65536);
  ram.set(program, 0x200);
  return new SPC700(ram, new DSP());
}

test('SPC700 DIV overflow, word store and increment', () => {
  const cpu = machine([0xe8, 0x34, 0x8d, 0x12, 0xcd, 0x10, 0x9e, 0xda, 0x20, 0x3a, 0x20]);
  for (let i = 0; i < 6; i++) cpu.run(1);
  assert.deepEqual([cpu.a, cpu.y], [0x23, 4]);
  assert.ok(cpu.psw & 0x40);
  assert.equal(cpu.readWord(0x20), 0x424);
});

test('SPC700 timer counts full ticks and clears on read', () => {
  const cpu = machine([0x8f, 2, 0xfa, 0x8f, 1, 0xf1, 0x2f, 0xfe]);
  cpu.run(128 * 2 * 5 + 40);
  assert.equal(cpu.read(0xfd), 5);
  assert.equal(cpu.read(0xfd), 0);
});

// One upload block at $0200. Reply to boot, then play noise on voice 0
// when the first command arrives. This requires no sample data in ARAM.
function driverRom() {
  const rom = new Uint8Array(65536);
  rom.set([1, 1, 42], 0x5e18); // sample list: SRCN 0 maps to sample ID 42
  const code = [];
  const mov = (address, value) => code.push(0x8f, value, address);
  for (const [i, byte] of [...'SOFT'].entries()) mov(0xf4 + i, byte.charCodeAt(0));
  code.push(0xe4, 0xf4, 0xd0, 0xfc); // wait until port 0 clears
  mov(0xf4, 0);
  code.push(0xe4, 0xf4, 0xf0, 0xfc); // wait for the command strobe
  for (const [reg, value] of [
    [0, 128], [1, 64], [2, 0x13], [3, 0x43], [7, 127],
    [0x3d, 1], [0x6c, 0x3f], [0x0c, 127], [0x1c, 127], [0x4c, 1],
  ]) {
    mov(0xf2, reg);
    mov(0xf3, value);
  }
  mov(0xf4, 0xe0); // acknowledge play
  code.push(0x2f, 0xfe);
  rom.set([code.length, 0, 0, 2, ...code, 0, 0, 0, 2], 0x3a3f);
  return rom;
}

test('host protocol, signed stereo PCM and per-render metering', () => {
  const rom = driverRom();
  rom.set([0, 0x83], 0xbbcb);
  assert.deepEqual(soundDescriptor(rom, 0), [0, 3]);
  assert.throws(() => soundDescriptor(rom, 256), RangeError);
  const host = new Host(rom);
  host.boot();
  assert.equal(host.play(...soundDescriptor(rom, 0)), 0xe0);
  assert.equal(host.started, 261);
  assert.deepEqual([...host.render(16)], [
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, -126, 62, -62, 30, -30, 14,
    -14, 6, -6, 2, -2, 0, 32258, -16129, 16129, -8065, -24194, 12096, -12097, 6048, -6049, 3024,
  ]);
  assert.equal(host.keyed, 0); // key-on was inside play(), not render()
  assert.ok(host.level[0] > 0);
  host.render(0);
  assert.equal(host.level[0], 0);
});

test('DSP stamps count command time, and a sustained note gets its final level', () => {
  const rom = driverRom();
  assert.deepEqual(trace(rom, 0, 0.001, 'dsp'), [
    [0, 'vol', 0, 64], [0, 'vol', 0, 96], [1, 'pitch', 0, 787], [1, 'env', 0, 0, 0, 127, 0],
    [3, 'level', 0, 0], [3, 'head', 0, 0], [3, 'loud', 0, 0, 0], [3, 'on', 0, 42, 787, 96],
    [36, 'level', 0, 169558247.7037037], [36, 'head', 0, 169558247.7037037],
    [36, 'loud', 0, 95376514.33333333, 95376514.33333333],
  ]);
  const rendered = trace(rom, 0, 0.001);
  assert.deepEqual(rendered[7], [0, 'on', 0, 42, 787, 96]);
  assert.deepEqual(rendered.at(-1), [64, 'loud', 0, 94875576.97881356, 94875576.97881356]);
  rom[0x5e18] = 0;
  assert.throws(() => trace(rom, 0, 0.001), /not loaded/);
});

test('trace reports elapsed source time without changing the events on either clock', () => {
  const rom = driverRom();
  for (const clock of ['dsp', 'render']) {
    const times = [];
    const events = trace(rom, 0, 0.35, clock, null, [], elapsed => times.push(elapsed));
    assert.deepEqual(times, [0, 0.1, 0.2, 0.3, 0.35]);
    assert.deepEqual(events, trace(rom, 0, 0.35, clock));
  }
});

test('one-shot BRR sample and its echo tail (tests/test_spc_render.py drum_rom)', () => {
  const rom = new Uint8Array(0x80100);
  rom.set([25, 0, 0, 0, 0xff, 0xe0, 0x7f, 0, 0x10,
           0xc0, 0x77, 0x77, 0x77, 0x77, 0x99, 0x99, 0x99, 0x99, 0xc1], 0x80000);
  assert.deepEqual([...renderSample(rom, 0, 0x1000)], [
    0, 0, 0, 0, 0, 0, 0, 14117, 28223, 28223, 28223, 28223, 28223,
  ]);
  assert.deepEqual([...renderSample(rom, 0, 0x2000)], [0, 0, 0, 0, 0, 0, 0, 14117, 28223, 28223, 17919]);
  const echo = { edl: 1, efb: 90, evol: 90, fir: [0, 0, 0, 0, 0, 0, 0, 127] };
  const wet = renderSample(rom, 0, 0x1000, null, null, null, 0.04, echo);
  assert.equal(wet.length, 1037);
  assert.deepEqual([...wet.slice(519, 525)], [9925, 19843, 19843, 19843, 19843, 19843]);
  assert.deepEqual([...wet.slice(-6)], [6922, 13841, 13841, 13841, 13841, 13841]);
});
