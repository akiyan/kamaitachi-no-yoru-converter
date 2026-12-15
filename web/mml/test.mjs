// Synthetic input only. Serve the published module to a real browser, without a server.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { chromium } from 'playwright';

const runtime = resolve(import.meta.dirname, '../public/runtime/mml');
const cli = resolve(process.env.MML2VGM || join(import.meta.dirname, '../../vendor/mml2vgm-bin/mvcx64'));
assert.equal(readFileSync(join(runtime, 'REVISION'), 'utf8'), readFileSync(join(dirname(cli), 'REVISION'), 'utf8'));

// One unsigned 8-bit mono drum at the XGM2 driver's 13.3 kHz rate.
const wav = Buffer.alloc(44 + 512);
wav.write('RIFF');
wav.writeUInt32LE(wav.length - 8, 4);
wav.write('WAVEfmt ', 8);
wav.writeUInt32LE(16, 16);
wav.writeUInt16LE(1, 20);
wav.writeUInt16LE(1, 22);
wav.writeUInt32LE(13300, 24);
wav.writeUInt32LE(13300, 28);
wav.writeUInt16LE(1, 32);
wav.writeUInt16LE(8, 34);
wav.write('data', 36);
wav.writeUInt32LE(wav.length - 44, 40);
for (let i = 44; i < wav.length; ++i) wav[i] = i % 256;

const vgm = `'{
 TitleName =test
 Format =VGM
 ClockCount =192
}
'Cn1 T250 r4 L r2
`;
const gg = vgm + "'S1 T250 q0 o4 v12 c4d4e4\n'S4 T250 q0 w4 v7 c8r8c8r8c8r8\n";
const msx = vgm + "'L01 T250 q0 @I3 o4 v11 c4e4g4\n'A1 T250 q0 o3 v8 g4e4c4\n";
const md = `'{
 TitleName =test
 Format =XGM2
 XGMBaseFrame =NTSC
 ClockCount =192
}
'@ F 1
${"'@ 031,000,000,008,000,018,000,001,000\n".repeat(4)}'@ 007,000
'@ P 1,"test.wav",13300,100,OPN2X2
'Cn1 T250 r4 L r2
'E01 T250 q0 @1 o4 v100 c4g4e4
'E06 T250 m1 o4 w0@1c8r8c8r8c8r8
`;

function reference(gwi, ext, force = true) {
  const cwd = mkdtempSync(join(tmpdir(), 'mml-test-'));
  try {
    writeFileSync(join(cwd, 'song.gwi'), '\ufeff' + gwi);
    if (ext === '.xgm') writeFileSync(join(cwd, 'test.wav'), wav);
    const report = execFileSync(cli, force && ext === '.xgm' ? ['-p+', 'song.gwi'] : ['song.gwi'], {
      cwd, env: { ...process.env, LANG: 'C', LC_ALL: 'C' }, encoding: 'utf8',
    });
    assert.match(report, / Errors : 0/);
    return readFileSync(join(cwd, 'song' + ext));
  } finally {
    assert.equal(dirname(cwd), resolve(tmpdir()));
    rmSync(cwd, { recursive: true });
  }
}

const expected = [reference(gg, '.vgm'), reference(msx, '.vgm'), reference(md, '.xgm')];
assert.ok(!expected[2].equals(reference(md, '.xgm', false)), 'MD fixture must exercise -p+');
const worker = `
import { initMml } from '/runtime/mml/bridge.js';
self.onmessage = async ({ data: { gg, msx, md, wav } }) => {
  try {
    const compile = await initMml();
    if (compile !== await initMml()) throw new Error('runtime initialized twice');
    const drum = { 'test.wav': Uint8Array.from(wav) };
    const result = [compile(gg), compile(msx), compile(md, drum)];
    let rejected = false;
    try { compile(md); } catch (err) { rejected = true; }
    if (!rejected) throw new Error('missing WAV was accepted or previous files leaked');
    result.push(compile('\\ufeff' + gg));
    self.postMessage({ result });
  } catch (err) { self.postMessage({ error: String(err) + '\\n' + err.stack }); }
};`;

const browser = await chromium.launch();
try {
  const context = await browser.newContext();
  const origin = 'https://mml.test';
  const blocked = [];
  await context.route('**/*', route => {
    const { origin: host, pathname } = new URL(route.request().url());
    if (host === origin) {
      if (pathname === '/') return route.fulfill({ contentType: 'text/html', body: '<!doctype html>' });
      if (pathname === '/worker.js') return route.fulfill({
        contentType: 'text/javascript', body: worker,
        headers: { 'Content-Security-Policy': "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'" },
      });
      if (/^\/runtime\/mml\/(?:bridge\.js|_framework\/[\w.-]+)$/.test(pathname)) {
        return route.fulfill({ path: join(runtime, pathname.slice('/runtime/mml/'.length)) });
      }
    }
    blocked.push(route.request().url());
    return route.abort();
  });
  const page = await context.newPage();
  page.on('console', msg => console.log('browser:', msg.text()));
  await page.goto(origin);
  const outputs = await page.evaluate(input => new Promise((resolve, reject) => {
    const worker = new Worker('/worker.js', { type: 'module' });
    const timer = setTimeout(() => reject(new Error('Worker timed out')), 30000);
    worker.onerror = e => reject(new Error(e.message));
    worker.onmessage = ({ data }) => {
      clearTimeout(timer);
      if (data.error) return reject(new Error(data.error));
      resolve(data.result.map(({ data, ext, report }) => ({ bytes: [...data], ext, report })));
    };
    worker.postMessage(input);
  }), { gg, msx, md, wav: [...wav] });
  assert.deepEqual(blocked, []);
  assert.equal(outputs.length, 4);
  for (const [i, { ext, bytes, report }] of outputs.entries()) {
    assert.equal(ext, i === 2 ? '.xgm' : '.vgm');
    assert.match(report, / Errors : 0/);
    assert.deepEqual(Buffer.from(bytes), expected[i % 3]);
    console.log(`${['GG', 'MSX', 'MD + PCM', 'GG after error'][i]}: ${bytes.length} bytes, exact ${ext} match`);
  }
} finally {
  await browser.close();
}
