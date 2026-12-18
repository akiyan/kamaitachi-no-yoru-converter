import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {existsSync} from 'node:fs';
import {testPage, select} from './serve.mjs';
import {filename, plan, verify} from '../src/jobs.ts';
import {probe} from './probe.mjs';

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

test('Link previews name the published page and a 1200x630 card that the build carries', async () => {
  const html = await readFile('dist/index.html', 'utf8');
  const meta = key => html.match(new RegExp(`<meta (?:property|name)="${key}" content="([^"]*)"`))?.[1];
  const page = html.match(/<link rel="canonical" href="([^"]*)"/)[1];
  assert.equal(meta('og:url'), page);
  assert.equal(meta('og:title'), html.match(/<title>(.*?)<\/title>/)[1]);
  assert.equal(meta('og:description'), meta('description'));
  assert.equal(meta('twitter:card'), 'summary_large_image');
  const image = new URL(meta('og:image'));
  assert.equal(image.origin + '/', page);
  const png = await readFile('dist' + image.pathname);
  assert.equal(png.toString('latin1', 1, 4), 'PNG');
  assert.deepEqual([png.readUInt32BE(16), png.readUInt32BE(20)], [+meta('og:image:width'), +meta('og:image:height')]);
  assert.deepEqual([+meta('og:image:width'), +meta('og:image:height')], [1200, 630]);
});

test('Offline UI, ownership, rejection, cancel, targets and documentation', () => testPage(async (page, requests, errors) => {
  const count = requests.length;
  const disabled = id => page.isDisabled('#' + id);
  assert.ok(await disabled('go'));
  assert.equal(await page.locator('[name=target]:checked').count(), 0);
  assert.equal(await page.locator('[name=kind]:checked').count(), 2);
  assert.equal(await page.innerText('.credit a'), 'akiyan.com');
  assert.deepEqual(await page.locator('footer nav a').evaluateAll(nodes => nodes.map(a => a.href)), [
    'https://www.akiyan.com/blog/archives/2026/12/kamaitachi-no-yoru-converter.html',
    'https://www.akiyan.com/blog/archives/2026/12/kamaitachi-no-yoru-converter.html',
    'https://x.com/akiyan/status/2133779605567971354',
    'https://github.com/akiyan/kamaitachi-no-yoru-converter',
    'https://www.youtube.com/playlist?list=PLGbniKXroyqA',
  ]);
  assert.deepEqual(await page.locator('aside iframe[data-video]').evaluateAll(nodes => nodes.map(el => [el.dataset.video, el.src])), [
    ['md', 'https://www.youtube-nocookie.com/embed/6roX-d8pgVI?rel=0'],
    ['md-bgm', 'https://www.youtube-nocookie.com/embed/t_b8wDnSQQ4?rel=0'],
    ['gg', 'https://www.youtube-nocookie.com/embed/w7l3mVpWIxA?rel=0'],
    ['gg-bgm', 'https://www.youtube-nocookie.com/embed/H-2ifboKXzg?rel=0'],
    ['msx', 'https://www.youtube-nocookie.com/embed/FA0VRiWBoc0?rel=0'],
    ['msx-bgm', 'https://www.youtube-nocookie.com/embed/ImrmZF0YWOs?rel=0'],
  ]);
  assert.deepEqual(await page.locator('.machine .coverage').allInnerTexts(), [
    '全シナリオ\n全27結末', 'メインシナリオ\n全13結末', 'メインシナリオ\n全13結末',
  ]);
  for (const [width, height] of [[320, 800], [390, 800], [768, 800], [850, 390], [1360, 650], [1280, 1024], [1920, 1080]]) {
    await page.setViewportSize({width, height});
    // Phones: each machine's name, then its play-through and BGM album one under another at the page's width.
    // PC: a row per machine right of the vertical title, the title ending above the middle (the cabin's lights
    // below it), both videos of a row at one height; up to 1030 px wide, the rows below the title across the top. The machine's name is above its row, in full on one line.
    assert.ok(await page.locator('aside [data-video]').evaluateAll(nodes => {
      const masthead = ['.title', '.product'].map(s => document.querySelector(s).getBoundingClientRect());
      const aside = nodes[0].closest('aside').getBoundingClientRect();
      const phone = innerWidth <= 740;
      return nodes.every((el, i) => {
        const box = el.getBoundingClientRect();
        const before = i ? nodes[i - 1].getBoundingClientRect() : null;
        const caption = el.closest('figure').querySelector('figcaption');
        const name = caption.getBoundingClientRect();
        const bgm = el.dataset.video.endsWith('-bgm');
        const clear = phone ? name.top > Math.max(...masthead.map(b => b.bottom)) && box.width >= aside.width - 41 &&
            (!before || box.top > before.bottom)
          : (innerWidth <= 1030 ? name.top > Math.max(...masthead.map(b => b.bottom))
            : box.left > Math.max(...masthead.map(b => b.right)) && masthead[0].bottom < aside.top + aside.height * .55) &&
            (!bgm || (Math.abs(box.top - before.top) < .5 && Math.abs(box.height - before.height) < .5 && box.left > before.right));
        return clear && name.height > 0 && name.bottom <= box.top && caption.scrollWidth <= caption.clientWidth &&
          name.left >= aside.left && name.right <= aside.right && box.top >= aside.top && box.bottom <= aside.bottom &&
          box.left >= aside.left && box.right <= aside.right && Math.abs(box.width / box.height - (bgm ? 4 / 3 : 16 / 9)) < 0.01;
      });
    }), `video slots at ${width}x${height}`);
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
  // Without a verified SFC ROM the later steps stay inactive.
  assert.equal(await page.locator('input[name=target]:disabled, input[name=kind]:disabled').count(), 5);
  assert.ok(await page.isDisabled('#go'));
  assert.match(await page.textContent('#go'), /まず元のSFC版ROM/);
  assert.match(await page.textContent('.step'), /元のSFC版ROM/);
  for (const id of ['help', 'scope', 'licenses']) {
    await page.click('#' + id);
    assert.ok(await page.isVisible('#details'));
    if (id === 'scope') assert.match(await page.innerText('#details-body'), /全27結末[\s\S]*メインシナリオの全選択肢と全13結末/);
    if (id === 'licenses') {
      assert.equal(await page.locator('#details a[href^="emulator/"]').count(), 4);
      assert.deepEqual(await page.locator('#details h3').allInnerTexts(),
        ['コンバーター', '書き出すROMに組み込まれるもの', 'ブラウザ内の変換', 'プレイヤー', 'このページ']);
      // Every notice is a file of the build.
      for (const href of await page.locator('#details a').evaluateAll(nodes => nodes.map(a => a.getAttribute('href')))) {
        assert.ok(existsSync('dist/' + href), href);
      }
    }
    await page.click('#details-close');
  }
  assert.equal(requests.length, count);
  assert.deepEqual(errors, []);
  assert.ok(requests.every(([method]) => method === 'GET'));
}));

async function prepareQueue(page) {
  // Only this page uses a synthetic digest and a controllable worker. No real
  // input, compiler or conversion is needed to exercise the queue lifecycle.
  await page.evaluate(probes => {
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
        const data = new Uint8Array(probes[this.job.target] ?? 131072);
        this.onmessage({data: {type: 'output', job: this.job, data}});
        this.onmessage({data: {type: 'done'}});
      }
      terminate() { this.stopped = true; }
    };
  }, {md: probe('md'), gg: probe('gg'), msx: probe('msx')});
  const buffer = Buffer.alloc(0x300200);
  buffer[512] = 42;
  await select(page, {name: 'sample.smc', mimeType: 'application/octet-stream', buffer});
  await page.locator('#info').filter({hasText: '照合済み'}).waitFor();
  assert.ok(await page.isDisabled('#go'));
  for (const value of ['md', 'gg', 'msx']) await page.click(`label:has(input[value=${value}])`);
  await page.click('#go');
}

async function queueLock(page, expected) {
  await page.waitForFunction(async expected => {
    const {held} = await navigator.locks.query();
    return held.filter(lock => lock.name === 'kamaitachi:conversion' && lock.mode === 'shared').length === expected;
  }, expected, {timeout: 5000});
}

test('Queue isolates each job and keeps completed links on cancellation', () => testPage(async (page, requests, errors) => {
  await prepareQueue(page);
  await queueLock(page, 1);
  await page.setViewportSize({width: 320, height: 800});
  const send = data => page.evaluate(data => window.instances.at(-1).onmessage({data}), data);
  const progress = {type: 'progress', label: 'GG 本編：楽曲を変換中', fraction: 0.6};
  await send(progress);
  const overall = await page.getAttribute('#progress-bar', 'value');
  for (const done of [1.2, 1.3]) {
    await send({type: 'detail', label: '音源を解析中', done, total: 120, unit: '秒'});
    assert.equal(await page.innerText('#detail-count'), `${done} / 120.0 秒`);
    assert.equal(await page.locator('#detail-bar').evaluate(el => el.position), done / 120);
    assert.equal(await page.getAttribute('#progress-bar', 'value'), overall);
  }
  await send(progress);
  assert.ok(await page.isHidden('#detail'));
  await send({type: 'detail', label: '分岐を探索中', done: 300, total: 0, unit: '件'});
  assert.equal(await page.innerText('#detail-count'), '300 件');
  assert.equal(await page.getAttribute('#detail-bar', 'value'), null);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.evaluate(() => window.instances[0].complete());
  await queueLock(page, 1);
  assert.ok(await page.isHidden('#detail'));
  await send({type: 'detail', label: '背景を展開中', done: 42, total: 130, unit: '枚'});
  assert.equal(await page.innerText('#detail-count'), '42 / 130 枚');
  assert.ok(await page.isDisabled('#results .launch'));
  assert.ok(await page.isVisible('#results a'));
  await page.click('#cancel-job');
  await queueLock(page, 0);
  assert.ok(await page.isHidden('#detail'));
  await page.evaluate(() => window.instances[1].complete()); // stale message
  assert.equal(await page.locator('#results a').count(), 1);
  assert.match(await page.innerText('#error'), /中止/);
  assert.ok(!await page.isDisabled('#results .launch'));
  await page.click('#settings-back');
  await page.click('#toList');
  assert.equal(await page.locator('#results a').count(), 1);
  await page.click('#settings-back');
  await page.click('#go');
  assert.equal(await page.locator('#results a').count(), 0);
  await page.evaluate(() => { for (let i = 2; i < 8; ++i) window.instances[i].complete(); });
  await queueLock(page, 0);
  assert.deepEqual(await page.locator('#results a').evaluateAll(nodes => nodes.map(a => a.download)),
    plan(['md', 'gg', 'msx'], ['main', 'playlist']).map(filename));
  assert.ok(await page.evaluate(() => window.instances.length === 8 && window.instances.every(w => w.stopped)));
  assert.ok(!await page.isDisabled('#go'));
  assert.equal(await page.locator('#results .launch').count(), 6); // MD, GG and MSX2 boot in the browser
  assert.equal(await page.locator('.bios').count(), 0);
  for (const width of [320, 390, 768, 1360]) {
    await page.setViewportSize({width, height: 800});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
  assert.deepEqual(errors, []);
}));

test('A dropped ROM asks for ownership first, then unlocks the steps; the PC footer stays put', () => testPage(async (page, requests, errors) => {
  const count = requests.length;
  await page.setViewportSize({width: 1280, height: 900});
  await page.evaluate(() => {
    crypto.subtle.digest = async (algorithm, input) => {
      if (algorithm !== 'SHA-1' || input.byteLength !== 0x300000 || new Uint8Array(input)[0] !== 42) throw Error();
      return new Uint8Array('4c8f357bd86f9ed909d6a89afb0dbe74913fb333'.match(/../g).map(x => parseInt(x, 16))).buffer;
    };
    window.Worker = class { postMessage() {} terminate() {} };
  });
  const footer = async () => (await page.locator('footer').boundingBox()).y;
  const top = await footer();
  const drop = async names => {
    const data = await page.evaluateHandle(names => {
      const transfer = new DataTransfer();
      for (const name of names) {
        const bytes = new Uint8Array(0x300200);
        bytes[512] = 42;
        transfer.items.add(new File([bytes], name));
      }
      return transfer;
    }, names);
    await page.dispatchEvent('main', 'dragenter', {dataTransfer: data});
    await page.dispatchEvent('main', 'dragover', {dataTransfer: data});
    assert.ok(await page.locator('#settings.dragging').count());
    await page.dispatchEvent('main', 'drop', {dataTransfer: data});
    assert.ok(!await page.locator('#settings.dragging').count());
  };
  await drop(['a.sfc', 'b.sfc']);
  await page.locator('#error').filter({hasText: '1つだけ'}).waitFor();
  assert.ok(!await page.isVisible('#ownership'));
  await drop(['sample.smc']);
  assert.ok(await page.isVisible('#ownership'));
  assert.match(await page.innerText('#ownership-file'), /sample\.smc/);
  assert.equal(await page.textContent('#continue'), 'このROMを使う');
  assert.ok(await page.isDisabled('#continue'));
  await page.click('#cancel'); // canceling forgets the dropped file
  assert.ok(await page.isDisabled('input[name=target]'));
  await drop(['sample.smc']);
  await page.check('#owned');
  await page.click('#continue');
  await page.locator('#info').filter({hasText: '照合済み'}).waitFor();
  assert.equal(await page.textContent('#chosen-name'), 'sample.smc');
  for (const value of ['md', 'gg', 'msx']) await page.click(`label:has(input[value=${value}])`);
  assert.match(await page.textContent('#go'), /6本/);
  assert.equal(await footer(), top);
  await page.click('#go');
  await page.locator('#library').waitFor();
  assert.equal(await footer(), top); // the results view does not move it either
  assert.equal(requests.length, count);
  assert.deepEqual(errors, []);
}));

test('Hidden queue advances, reports completion and tolerates unavailable locks', () => testPage(async (page, requests, errors) => {
  const title = await page.title();
  await prepareQueue(page);
  await queueLock(page, 1);
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', {value: true, configurable: true});
    document.dispatchEvent(new Event('visibilitychange'));
    window.instances[0].complete();
    window.instances[1].onmessage({data: {type: 'detail', label: '音源を解析中', done: 4, total: 10, unit: '秒'}});
  });
  assert.match(await page.title(), /2\/6/);
  assert.ok(await page.isHidden('#detail'));
  await page.evaluate(() => { for (let i = 1; i < 6; i++) window.instances[i].complete(); });
  assert.match(await page.title(), /書き出し完了/);
  await queueLock(page, 0);
  await page.evaluate(() => { delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); });
  assert.equal(await page.title(), title);
  assert.ok(await page.isHidden('#detail'));
  for (const mode of ['normal', 'denied', 'absent']) {
    if (mode !== 'normal') await page.evaluate(mode => {
      Object.defineProperty(navigator, 'locks', {
        configurable: true, value: mode === 'absent' ? undefined : {request: async () => { throw Error('denied'); }}
      });
    }, mode);
    await page.click('#settings-back');
    await page.click('#go');
    if (mode === 'normal') await queueLock(page, 1);
    await page.evaluate(() => window.instances.at(-1).onerror());
    assert.match(await page.innerText('#error'), /停止/);
    if (mode === 'normal') await queueLock(page, 0);
  }
  assert.deepEqual(errors, []);
}));

test('Offline play, keyboard and touch, one suspended ROM and per-machine battery', () => testPage(async (page, requests, errors) => {
  const count = requests.length;
  const launch = target => page.click(`[data-filename="kamaitachi-${target}"]`);
  const button = act => page.click(`#stage [data-act=${act}]:not(#resume)`);
  const saved = (target, offset, value) => page.waitForFunction(([id, i, byte]) =>
    atob(localStorage.getItem('kamaitachi:sram:' + id) ?? '').charCodeAt(i) === byte,
    [target, offset, value], {timeout: 5000});
  await prepareQueue(page);
  await page.evaluate(() => { for (let i = 0; i < 6; i++) window.instances[i].complete(); });
  await launch('md.bin');
  await saved('md', 0, 1);
  if (await page.evaluate(() => document.fullscreenEnabled)) {
    await button('expand');
    await page.waitForFunction(() => document.fullscreenElement?.id === 'stage');
    await button('expand');
    await page.waitForFunction(() => !document.fullscreenElement);
  }
  await button('keys');
  assert.ok(await page.isVisible('#stage-guide'));
  await page.click('#stage-guide button');
  await page.click('#resume');
  await button('mute');
  assert.equal(await page.inputValue('#volume'), '0');
  await button('mute');
  assert.equal(await page.inputValue('#volume'), '60');
  const download = page.waitForEvent('download');
  await button('save');
  assert.equal((await download).suggestedFilename(), 'kamaitachi-md.bin');
  await button('back');
  assert.match(await page.locator('.launch').first().innerText(), /再開/);
  await launch('gg.gg');
  await page.keyboard.press('Escape');
  await launch('md.bin');
  await page.keyboard.press('Space');
  await page.locator('#resume').waitFor();
  await saved('md', 0, 1);
  await button('back');
  await launch('gg.gg');
  await page.click('#replace');
  await saved('gg', 0, 1);
  await page.keyboard.down('z');
  await saved('gg', 1, 47);
  await page.keyboard.up('z');
  await saved('gg', 1, 63);
  for (const [width, height] of [[390, 844], [844, 390], [320, 568]]) {
    await page.setViewportSize({width, height});
    const pad = page.locator('#stage [data-key=x]');
    const rect = await pad.boundingBox();
    assert.ok(rect && rect.x > 0 && rect.y > 0 && rect.x + rect.width <= width && rect.y + rect.height <= height, JSON.stringify({width, height, rect}));
    await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2);
    await page.mouse.down();
    await saved('gg', 1, 31);
    await page.mouse.up();
    await saved('gg', 1, 63);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
  await button('back');
  await launch('gg-playlist.gg');
  await page.click('#replace');
  await page.waitForFunction(() => document.querySelector('#game').width === 160 && !document.querySelector('#stage-notice').textContent);
  await saved('gg', 0, 1);
  await button('back');
  await launch('gg.gg');
  await page.click('#replace');
  await saved('gg', 0, 2);
  await saved('md', 0, 1);
  await page.evaluate(() => window.dispatchEvent(new Event('blur')));
  await page.click('#resume');
  // Simulate a second tab writing to the same cartridge while we play.
  await page.evaluate(() => localStorage.setItem('kamaitachi:sram:gg', 'other'));
  await page.keyboard.down('x');
  await page.locator('#stage-notice').filter({hasText:'保存できません'}).waitFor();
  await page.keyboard.up('x');
  assert.equal(await page.evaluate(() => localStorage.getItem('kamaitachi:sram:gg')), 'other');
  await button('back');
  // MSX2: C-BIOS boots the cartridge, A presses SPACE, and the FM-PAC's SRAM is kept per machine.
  await launch('msx2.rom');
  await page.click('#replace');
  await saved('msx', 0, 0);
  assert.ok(await page.isHidden('#stage [data-key=c]'));
  assert.match(await page.textContent('#guide-buttons'), /スペース・ESC/);
  await page.keyboard.down('z');
  await saved('msx', 1, 0xfe);
  await page.keyboard.up('z');
  await saved('msx', 1, 0xff);
  assert.equal(await page.evaluate(() => atob(localStorage.getItem('kamaitachi:sram:msx')).length), 8190);
  await button('back');
  await launch('msx2.rom');
  await saved('msx', 0, 0); // resumed, not powered on again
  await button('back');
  await page.click('#settings-back');
  await page.click('#go');
  await page.click('#swap button:first-child');
  assert.ok(await page.isVisible('#toList'));
  await page.click('#go');
  await page.click('#replace');
  assert.equal(await page.locator('#results a').count(), 0);
  await page.click('#cancel-job');
  assert.equal(requests.length, count);
  assert.deepEqual(errors, []);
}));

test('Reset power-cycles the same offline cartridge, keeping its battery and player settings', () => testPage(async (page, requests, errors) => {
  const count = requests.length;
  const button = act => page.click(`#stage [data-act=${act}]:not(#resume)`);
  const boots = (target, expected) => page.waitForFunction(([id, n]) =>
    atob(localStorage.getItem('kamaitachi:sram:' + id) ?? '').charCodeAt(0) === n,
    [target, expected], {timeout: 5000});
  await prepareQueue(page);
  await page.evaluate(() => { for (let i = 0; i < 6; ++i) window.instances[i].complete(); });
  await page.click('[data-filename="kamaitachi-md.bin"]');
  await boots('md', 1);
  await button('reset');
  assert.match(await page.innerText('#stage-reset'), /しおり/);
  await page.keyboard.press('Escape');
  assert.ok(await page.isHidden('#resume'));
  assert.ok(await page.isVisible('#game'));
  await button('pause');
  await button('reset');
  await page.click('#stage-reset button:first-child');
  assert.ok(await page.isVisible('#resume'));
  await boots('md', 1);

  await button('mute');
  const full = await page.evaluate(() => document.fullscreenEnabled);
  if (full) {
    await button('expand');
    await page.waitForFunction(() => document.fullscreenElement?.id === 'stage');
  }
  await button('reset');
  await page.click('#confirm-reset');
  await boots('md', 2);
  assert.ok(await page.isHidden('#resume'));
  assert.equal(await page.inputValue('#volume'), '0');
  if (full) {
    assert.equal(await page.evaluate(() => document.fullscreenElement?.id), 'stage');
    await button('expand');
    await page.waitForFunction(() => !document.fullscreenElement);
  }
  await button('back');
  await page.click('[data-filename="kamaitachi-gg.gg"]');
  await page.click('#replace');
  await boots('gg', 1);
  for (const [width, height, expected] of [[568, 320, 2], [320, 568, 3]]) {
    await page.setViewportSize({width, height});
    assert.ok(await page.locator('#stage .tray').evaluate(el => {
      const rect = el.getBoundingClientRect();
      return rect.left >= -1 && rect.right <= innerWidth + 1 && el.scrollWidth <= el.clientWidth + 1;
    }));
    await button('reset');
    await page.click('#confirm-reset');
    await boots('gg', expected);
    await boots('md', 2);
  }
  await button('back');
  await page.click('[data-filename="kamaitachi-gg-playlist.gg"]');
  await page.click('#replace');
  await button('reset');
  assert.match(await page.innerText('#stage-reset'), /プレイリスト/);
  await page.click('#confirm-reset');
  await page.waitForFunction(() => document.querySelector('#game').width === 160);
  await boots('gg', 3);
  await button('back');
  assert.equal(await page.locator('a.save').count(), 6);
  assert.equal(requests.length, count);
  assert.deepEqual(errors, []);
}));

test('Leaving during boot, player failure and retry do not lose downloads', () => testPage(async (page, requests, errors) => {
  const count = requests.length;
  await prepareQueue(page);
  await page.evaluate(() => {
    for (let i = 0; i < 6; i++) window.instances[i].complete();
    const fetch = window.fetch;
    let calls = 0;
    window.fetch = (...args) => {
      if (calls++ === 0) return new Promise(resolve => { window.finishOldLoad = () => resolve(new Response('', {status: 503})); });
      if (calls === 2) return Promise.resolve(new Response('', {status: 404}));
      return fetch(...args);
    };
  });
  const start = page.locator('.launch').first();
  await start.click();
  assert.ok(await page.isDisabled('#stage [data-act=reset]'));
  await page.click('#stage [data-act=back]');
  await start.click();
  await page.locator('#error').filter({hasText: '再生できません'}).waitFor();
  assert.equal(await page.locator('a.save').count(), 6);
  await start.click();
  await page.waitForFunction(() => localStorage.getItem('kamaitachi:sram:md'));
  await page.evaluate(() => window.finishOldLoad());
  await page.click('#stage [data-act=back]');
  assert.match(await start.innerText(), /再開/);
  assert.equal(requests.length, count);
  assert.deepEqual(errors, []);
}));
