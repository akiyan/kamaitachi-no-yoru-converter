// Manual local integration: inputs and downloads never enter the served directory.
import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {resolve, sep} from 'node:path';
import {select, testPage} from './serve.mjs';

const [source, destination, targets = 'md,gg,msx', kinds = 'playlist'] = process.argv.slice(2);
const out = resolve(destination);
if ((out + sep).startsWith(process.cwd() + sep)) throw Error('Use a private output directory outside web');
await mkdir(out, {recursive:true});
await testPage(async (page, requests, errors) => {
  page.on('console', msg => console.error(msg.type(), msg.text().slice(-5000)));
  page.on('pageerror', e => console.error(e.message));
  page.on('requestfailed', req => console.error(req.url(), req.failure()));
  if (process.env.DEBUG_WEB) {
    page.on('response', r => console.log(r.status(), r.url()));
    page.on('request', req => console.log('get', req.url()));
  }
  const before = requests.length;
  await select(page, source);
  await page.locator('#info').filter({hasText:'照合済み'}).waitFor();
  await page.click('#choose');
  assert.ok(await page.isDisabled('#continue'));
  await page.click('#cancel');
  const options = [...targets.split(','), ...kinds.split(',')];
  for (const value of ['md','gg','msx','main','playlist']) {
    if (await page.isChecked(`input[value=${value}]`) !== options.includes(value)) await page.click(`label:has(input[value=${value}])`);
  }
  await page.click('#go');
  await page.click('#cancel-job');
  await page.click('#settings-back');
  await page.exposeFunction('report', value => console.log(new Date().toISOString(), value));
  await page.evaluate(() => {
    window.updates = {};
    new MutationObserver(() => {
      const label = document.getElementById('detail-label').textContent;
      window.updates[label] = (window.updates[label] ?? 0) + 1;
    }).observe(document.getElementById('detail-count'), {childList:true});
    for (const id of ['progress-label','error']) {
      const el = document.getElementById(id);
      new MutationObserver(() => window.report(el.textContent)).observe(el, {childList:true});
    }
  });
  await page.click('#go');
  await page.locator('#progress-label').filter({hasText:/MD|GG|MSX2/}).or(page.locator('#error:not(:empty)')).first().waitFor({state:'attached', timeout:30000});
  await page.locator('#progress').waitFor({state:'hidden', timeout:0});
  assert.equal(requests.length, before);
  assert.deepEqual(errors, []);
  for (const a of await page.locator('#results a').all()) {
    const pending = page.waitForEvent('download');
    await a.click();
    const file = await pending;
    await file.saveAs(resolve(out, file.suggestedFilename()));
    console.log(file.suggestedFilename(), await a.locator('..').locator('.item small').innerText());
  }
  assert.equal(await page.textContent('#error'), '');
  const updates = await page.evaluate(() => window.updates);
  console.log('Detail updates:', updates);
  assert.ok(updates['音源を解析中'] > 100);
  assert.equal(await page.locator('#results a').count(), targets.split(',').length * kinds.split(',').length);
});
