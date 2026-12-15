import {test} from 'node:test';
import assert from 'node:assert/strict';
import {testPage, select} from './serve.mjs';
import {filename, plan, verify} from '../src/jobs.ts';

test('Cartesian queue, stable unique filenames and invalid input', async () => {
  const all = plan(['gg', 'md', 'gg', 'msx'], ['main', 'playlist']);
  assert.equal(all.length, 6);
  assert.equal(new Set(all.map(filename)).size, 6);
  assert.deepEqual(plan([], ['main']), []);
  assert.deepEqual(plan(['md'], []), []);
  for (const bytes of [0x300000, 0x300200]) {
    await assert.rejects(verify(new Blob([Buffer.alloc(bytes)])), /一致しません/);
  }
});

test('Offline UI, ownership, rejection, cancel, targets and documentation', () => testPage(async (page, requests, errors) => {
  const count = requests.length;
  const disabled = id => page.isDisabled('#' + id);
  assert.ok(await disabled('go'));
  assert.deepEqual(await page.locator('.machine .coverage').allInnerTexts(), [
    '全シナリオ\n全27結末', 'メインシナリオ\n全13結末', 'メインシナリオ\n全13結末',
  ]);
  for (const width of [320, 390, 768, 1360]) {
    await page.setViewportSize({width, height: 800});
    assert.ok(await page.locator('.coverage').evaluateAll(nodes => nodes.every(el =>
      el.scrollWidth <= el.clientWidth && el.clientHeight <= 2 * parseFloat(getComputedStyle(el).lineHeight) + 8)));
    await page.click('#choose');
    assert.ok(await disabled('continue'));
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.check('#owned');
    assert.ok(!await disabled('continue'));
    await page.keyboard.press('Escape');
    assert.ok(!await page.isVisible('#ownership'));
  }
  for (const [bytes, message] of [[2, '容量'], [0x300000, '一致しません']]) {
    await select(page, {name: 'sample.sfc', mimeType: 'application/octet-stream', buffer: Buffer.alloc(bytes)});
    await page.locator('#error').filter({hasText: message}).waitFor();
    assert.ok(await disabled('go'));
  }
  for (const value of ['gg', 'msx', 'playlist']) await page.click(`label:has(input[value=${value}])`);
  assert.match(await page.textContent('#go'), /6本/);
  for (const id of ['help', 'scope', 'licenses']) {
    await page.click('#' + id);
    assert.ok(await page.isVisible('#details'));
    if (id === 'scope') assert.match(await page.innerText('#details-body'), /全27結末[\s\S]*メインシナリオの全選択肢と全13結末/);
    await page.click('#details-close');
  }
  assert.equal(requests.length, count);
  assert.deepEqual(errors, []);
  assert.ok(requests.every(([method]) => method === 'GET'));
}));

test('Queue isolates each job and keeps completed links on cancellation', () => testPage(async (page, requests, errors) => {
  // Only this page uses a synthetic digest and a controllable worker. No real
  // input, compiler or conversion is needed to exercise the queue lifecycle.
  await page.evaluate(() => {
    crypto.subtle.digest = async (algorithm, input) => {
      if (algorithm !== 'SHA-1' || input.byteLength !== 0x300000 || new Uint8Array(input)[0] !== 42) throw Error();
      return new Uint8Array('4c8f357bd86f9ed909d6a89afb0dbe74913fb333'.match(/../g).map(x => parseInt(x, 16))).buffer;
    };
    window.instances = [];
    window.Worker = class {
      constructor() { window.instances.push(this); }
      postMessage({job, source}) {
        if (source.byteLength !== 0x300000) throw Error();
        this.job = job;
        this.onmessage({data: {type: 'ready'}});
      }
      complete() {
        this.onmessage({data: {type: 'output', job: this.job, data: new Uint8Array(131072)}});
        this.onmessage({data: {type: 'done'}});
      }
      terminate() { this.stopped = true; }
    };
  });
  const buffer = Buffer.alloc(0x300200);
  buffer[512] = 42;
  await select(page, {name: 'sample.smc', mimeType: 'application/octet-stream', buffer});
  await page.locator('#info').filter({hasText: '照合済み'}).waitFor();
  for (const value of ['gg', 'msx', 'playlist']) await page.click(`label:has(input[value=${value}])`);
  await page.click('#go');
  await page.evaluate(() => window.instances[0].complete());
  await page.click('#cancel-job');
  await page.evaluate(() => window.instances[1].complete()); // stale message
  assert.equal(await page.locator('#results a').count(), 1);
  assert.match(await page.innerText('#error'), /中止/);
  await page.click('#go');
  assert.equal(await page.locator('#results a').count(), 0);
  await page.evaluate(() => { for (let i = 2; i < 8; ++i) window.instances[i].complete(); });
  assert.deepEqual(await page.locator('#results a').evaluateAll(nodes => nodes.map(a => a.download)),
    plan(['md', 'gg', 'msx'], ['main', 'playlist']).map(filename));
  assert.ok(await page.evaluate(() => window.instances.length === 8 && window.instances.every(w => w.stopped)));
  assert.ok(!await page.isDisabled('#go'));
  assert.deepEqual(errors, []);
}));
