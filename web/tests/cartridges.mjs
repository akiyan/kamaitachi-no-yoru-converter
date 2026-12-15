// Optional offline core check. Pass a private directory of generated cartridges.
// No page server, recording, image fixtures or saved battery dumps.
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {chromium, webkit} from 'playwright';
import {filename, plan} from '../src/jobs.ts';

// Targets: md,gg (default; both kinds of each) and/or msx (msx.wasm).
const [directory, targets = 'md,gg'] = process.argv.slice(2);
if (!directory) throw Error('Pass a private directory of generated outputs');
const browser = await (process.env.BROWSER === 'webkit' ? webkit : chromium).launch();
try {
  const page = await browser.newPage({offline: true});
  const requests = [];
  page.on('request', req => requests.push(req.url()));
  await page.setContent('<input type="file" multiple>');
  page.on('console', message => console.log(message.text()));
  for (const job of plan(targets.split(','), ['playlist', 'main'])) {
    const file = filename(job);
    console.log(file);
    const wasm = `public/emulator/${job.target === 'msx' ? 'msx' : 'player'}.wasm`;
    await page.setInputFiles('input', [wasm, resolve(directory, file)]);
    const result = await page.evaluate(async ({target, kind}) => {
      const [binary, cartridge] = document.querySelector('input').files;
      const mod = await WebAssembly.compile(await binary.arrayBuffer());
      const rom = new Uint8Array(await cartridge.arrayBuffer());
      const gg = target === 'gg', msx = target === 'msx';
      // MSX2: the FM-PAC's 8190-byte SRAM and bookmark format 4 (converter docs/save-format.md).
      const battery = msx ? 8190 : 32768, version = gg ? 2 : msx ? 4 : 3, length = gg ? 96 : msx ? 120 : 100;
      if (target === 'md' && kind === 'main') {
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
        core.boot(gg ? 1 : msx ? 2 : 0);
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
          if (view.getUint16(off + 4) !== version || size !== length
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
          if (dirty !== battery) throw Error(`unexpected battery length ${dirty}`);
          return new Uint8Array(emu.memory.buffer, emu.sram(), dirty).slice();
        }
      }
      if (kind === 'playlist') {
        // Compare with the same frames without input: animation alone is not a pass.
        const other = boot();
        let changed = false, newAudio = false;
        // MSX2 starts later: C-BIOS, then the player's own start (about 240 frames).
        const t = msx ? 120 : 0;
        for (let f = 1; f <= 540 + t; f++) {
          // XGM Player: Right. GG: Down to select, then 1 to play.
          // MSX2: Down (cursor key) to select, then A (SPACE) to play it.
          const g = f - t;
          const keys = g >= 180 && g < 186 ? (gg || msx ? 2 : 8) : (gg || msx) && g >= 210 && g < 216 ? 16 : 0;
          advance(core, keys);
          other.step(0);
          if (g > 240 && f % 30 === 0) {
            const original = screen(other), audio = pcm(other);
            changed ||= screen(core).some((v, i) => v !== original[i]);
            newAudio ||= pcm(core).some((v, i) => Math.abs(v - audio[i]) > 0.001);
          }
        }
        if (!changed || !newAudio) throw Error(`track change: screen=${changed} audio=${newAudio}`);
      } else {
        const play = msx ? (emu, resume) => {
          // C-BIOS, the logos and the title, then A every second: the bookmark screen's first
          // bookmark, the name screen and the text. Each page writes the chosen bookmark. A save
          // spans frames (markers first): after resuming, wait for the next generation.
          let initial;
          for (let f = 1; f <= 5000; f++) {
            const press = f >= 900 && f < (resume ? 1700 : 5000) && (f - 900) % 60 < 8;
            const bytes = advance(emu, press ? 16 : 0);
            const record = bytes && newest(bytes);
            if (!record) continue;
            initial ??= record.key;
            if (resume ? record.seq !== resume.seq : initial !== record.key) return {bytes, ...record};
          }
          throw Error(`no ${resume ? 'restored' : 'second'} page; initial save=${!!initial}`);
        } : (emu, resume) => {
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
        const after = play(boot(before.bytes), before);
        if (after.seq !== ((before.seq + 1) >>> 0) || before.key !== after.key || before.off === after.off) {
          throw Error('bookmark did not restore the same page in the other slot');
        }
        console.log(`SRAM: generation ${before.seq} -> ${after.seq}, same page, CRC OK`);
      }
      return {width: core.width(), height: core.height(), colors, peak, frames, ms: Math.round(performance.now() - start)};
    }, job);
    console.log(result);
    assert.ok(result.colors > 1 && result.peak > 0.001 && Number.isFinite(result.peak));
    assert.deepEqual([result.width, result.height], {gg: [160, 144], msx: [256, 212]}[job.target] ?? [job.kind === 'main' ? 256 : 320, 224]);
  }
  assert.deepEqual(requests, []);
} finally {
  await browser.close();
}
