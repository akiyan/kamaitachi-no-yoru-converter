// Optional offline core check. Pass a private directory of generated cartridges.
// No page server, recording, image fixtures or saved battery dumps.
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {chromium, webkit} from 'playwright';
import {filename, plan} from '../src/jobs.ts';

const [directory, wasm = 'public/emulator/player.wasm'] = process.argv.slice(2);
if (!directory) throw Error('Pass a private directory of MD/GG outputs');
const browser = await (process.env.BROWSER === 'webkit' ? webkit : chromium).launch();
try {
  const page = await browser.newPage({offline: true});
  const requests = [];
  page.on('request', req => requests.push(req.url()));
  await page.setContent('<input type="file" multiple>');
  page.on('console', message => console.log(message.text()));
  for (const job of plan(['md', 'gg'], ['playlist', 'main'])) {
    const file = filename(job);
    console.log(file);
    await page.setInputFiles('input', [wasm, resolve(directory, file)]);
    const result = await page.evaluate(async ({target, kind}) => {
      const [binary, cartridge] = document.querySelector('input').files;
      const mod = await WebAssembly.compile(await binary.arrayBuffer());
      const rom = new Uint8Array(await cartridge.arrayBuffer());
      const gg = target === 'gg';
      if (!gg && kind === 'main') {
        const header = new DataView(rom.buffer);
        if (rom.length <= 0x400000 || header.getUint32(0x1a0) || header.getUint32(0x1a4) !== 0x3fffff) {
          throw Error('expected a bank-switched MD cartridge');
        }
      }
      function boot(save = new Uint8Array()) {
        const core = new WebAssembly.Instance(mod).exports;
        const ptr = core.prepare(rom.length, save.length);
        new Uint8Array(core.memory.buffer, ptr, rom.length).set(rom);
        new Uint8Array(core.memory.buffer, core.sram(), save.length).set(save);
        core.boot(gg);
        return core;
      }
      function screen(core) {
        return new Uint32Array(core.memory.buffer, core.pixels(), core.width() * core.height()).slice();
      }
      function pcm(core) {
        return new Float32Array(core.memory.buffer, core.audio(), core.samples() * 2);
      }
      // Validate both alternating records of bookmark 1, including its commit marker.
      function newest(bytes) {
        const view = new DataView(bytes.buffer);
        const valid = [];
        for (const off of [0, 128]) {
          if (view.getUint32(off) !== 0x4b4d5356) continue;
          const size = view.getUint16(off + 6);
          if (view.getUint16(off + 4) !== (gg ? 2 : 3) || size !== (gg ? 96 : 100)
            || view.getUint32(off + size - 4) !== 0x434f4d54) continue;
          let crc = -1;
          for (const value of bytes.subarray(off, off + size - 8)) {
            crc ^= value;
            for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
          }
          if (view.getUint32(off + size - 8) === (~crc >>> 0)) {
            const key = [20, 24, 28, 32].map(i => view.getUint32(off + i)).join(',');
            valid.push({off, seq: view.getUint32(off + 16), key});
          }
        }
        const [a, b] = valid;
        const delta = b ? (b.seq - a.seq) >>> 0 : 0;
        return delta && delta < 0x80000000 ? b : a;
      }
      const start = performance.now();
      const core = boot();
      let peak = 0, colors = 0, frames = 0;
      function advance(emu, keys) {
        const dirty = emu.step(keys);
        frames++;
        const audio = pcm(emu);
        for (let i = 0; i < audio.length; i++) peak = Math.max(peak, Math.abs(audio[i]));
        if (frames % 100 === 0) colors = Math.max(colors, new Set(screen(emu)).size);
        if (dirty) {
          if (dirty !== 32768) throw Error(`unexpected battery length ${dirty}`);
          return new Uint8Array(emu.memory.buffer, emu.sram(), dirty).slice();
        }
      }
      if (kind === 'playlist') {
        // Compare with the same frames without input: animation alone is not a pass.
        const other = boot();
        let changed = false, newAudio = false;
        for (let f = 1; f <= 540; f++) {
          // XGM Player: Right. GG: Down to select, then 1 to play.
          const keys = f >= 180 && f < 186 ? (gg ? 2 : 8) : gg && f >= 210 && f < 216 ? 16 : 0;
          advance(core, keys);
          other.step(0);
          if (f > 240 && f % 30 === 0) {
            const original = screen(other), audio = pcm(other);
            changed ||= screen(core).some((v, i) => v !== original[i]);
            newAudio ||= pcm(core).some((v, i) => Math.abs(v - audio[i]) > 0.001);
          }
        }
        if (!changed || !newAudio) throw Error(`track change: screen=${changed} audio=${newAudio}`);
      } else {
        const play = (emu, resume) => {
          const presses = [1000, 1150, 1254];
          if (resume) presses.push(1319);
          let initial;
          const hold = gg ? 4 : 2;
          for (let f = 1; f <= 4000; f++) {
            const next = !resume && f >= 1900 && (f - 1900) % 100 < hold;
            const bytes = advance(emu, next || presses.some(p => f >= p && f < p + hold) ? 16 : 0);
            if (!bytes) continue;
            const record = newest(bytes);
            if (!record) continue;
            initial ??= record.key;
            if (resume || (initial !== record.key && record.key !== '1,5,65158,54')) return {bytes, ...record};
          }
          throw Error(`no ${resume ? 'restored' : 'second'} page; initial save=${!!initial}`);
        };
        const before = play(core, false);
        const after = play(boot(before.bytes), true);
        if (after.seq !== ((before.seq + 1) >>> 0) || before.key !== after.key || before.off === after.off) {
          throw Error('bookmark did not restore the same page in the other slot');
        }
        console.log(`SRAM: generation ${before.seq} -> ${after.seq}, same page, CRC OK`);
      }
      return {width: core.width(), height: core.height(), colors, peak, frames, ms: Math.round(performance.now() - start)};
    }, job);
    console.log(result);
    assert.ok(result.colors > 1 && result.peak > 0.001 && Number.isFinite(result.peak));
    assert.deepEqual([result.width, result.height], job.target === 'gg' ? [160, 144] : [job.kind === 'main' ? 256 : 320, 224]);
  }
  assert.deepEqual(requests, []);
} finally {
  await browser.close();
}
