import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {extname, resolve, sep} from 'node:path';
import {chromium, firefox, webkit} from 'playwright';

export async function testPage(fn) {
  const dist = resolve('dist');
  const mime = {'.mjs': 'text/javascript', '.js': 'text/javascript', '.wasm': 'application/wasm',
    '.html': 'text/html', '.css': 'text/css', '.webmanifest': 'application/manifest+json', '.json': 'application/json',
    '.woff2': 'font/woff2', '.webp': 'image/webp', '.svg': 'image/svg+xml'};
  // Serve the actual build under a nested path, without upload routes.
  const requests = [];
  const server = createServer(async (req, res) => {
    const path = resolve(dist, decodeURIComponent(req.url.slice('/tools/kama/'.length)) || 'index.html');
    requests.push([req.method, req.url]);
    try {
      if (!req.url.startsWith('/tools/kama/') || !path.startsWith(dist + sep) || req.method !== 'GET') throw Error();
      const data = await readFile(path);
      res.writeHead(200, {'Content-Type': mime[extname(path)] || 'application/octet-stream', 'Cache-Control':'no-store'});
      res.end(data);
    } catch {
      res.writeHead(404); res.end();
    }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browserType = {chromium, firefox, webkit}[process.env.BROWSER || 'chromium'];
  let browser;
  try {
    browser = await browserType.launch();
    const page = await browser.newPage();
    const origin = `http://127.0.0.1:${server.address().port}`;
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    // The masthead's YouTube players are the page's only outside requests; the tests answer them with a blank page.
    const player = /^https:\/\/www\.youtube-nocookie\.com\/embed\/[\w-]{11}\?rel=0$/;
    await page.route(player, route => route.fulfill({contentType: 'text/html', body: ''}));
    page.on('request', req => {
      if (!req.url().startsWith(origin + '/') && /^https?:/.test(req.url()) && !player.test(req.url())) errors.push('External URL');
    });
    await page.goto(origin + '/tools/kama/');
    await page.waitForFunction(() => navigator.serviceWorker.controller !== null);
    // Chromium may check sw.js for updates independently of the page's offline
    // emulation. Make the server genuinely unreachable for the entire run.
    server.close();
    server.closeAllConnections();
    await page.context().setOffline(true);
    await page.reload();
    await fn(page, requests, errors);
  } finally {
    await browser?.close();
    if (server.listening) server.close();
  }
}

export async function select(page, input) {
  await page.click('#choose');
  await page.check('#owned');
  const event = page.waitForEvent('filechooser');
  await page.click('#continue');
  await (await event).setFiles(input);
}
