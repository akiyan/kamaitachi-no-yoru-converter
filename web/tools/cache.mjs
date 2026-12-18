// Use the same immutable asset set online and offline. Never cache user requests.
import {createHash} from 'node:crypto';
import {readFile, readdir, stat, writeFile} from 'node:fs/promises';

const hash = createHash('sha256');
const files = [];
for (const entry of (await readdir('dist', {recursive: true, withFileTypes: true}))) {
  if (!entry.isFile()) continue;
  const path = `${entry.parentPath}/${entry.name}`.replaceAll('\\', '/').slice(5);
  if (/\.(smc|sfc|bin|gg|rom|srm|sav|vgm|xgm|mid|wav|bdf|pcm|mp4)$/i.test(path)) throw Error(`Unexpected file: ${path}`);
  // The link card is for link previews only; the sources are fetched on request.
  if (path === 'sw.js' || path === 'icons/og.png' || path.startsWith('runtime/sdcc/sources/')
    || /^emulator\/(msx-)?sources\.tar\.gz$/.test(path)) continue;
  files.push(path);
}
for (const name of ['player.wasm', 'NOTICE.txt', 'sources.tar.gz', 'msx.wasm', 'msx-NOTICE.txt', 'msx-sources.tar.gz']) {
  if (!(await stat(`dist/emulator/${name}`).catch(() => null))?.size) throw Error('Run npm run emulator before building');
}
for (const name of ['app-192.png', 'app-512.png', 'apple-touch-icon.png', 'maskable-512.png', 'og.png']) {
  if (!(await stat(`dist/icons/${name}`).catch(() => null))?.size) throw Error('Run node tools/icons.mjs (npm run runtime) before building');
}
for (const path of files.sort()) hash.update(path).update('\0').update(await readFile(`dist/${path}`));
const worker = `const root = self.registration.scope;
const prefix = 'kama:' + root + ':';
const cacheName = prefix + '${hash.digest('hex')}';
const urls = new Set(${JSON.stringify(files)}.map(path => new URL(path, root).href));
self.oninstall = event => event.waitUntil((async () => {
  const cache = await caches.open(cacheName);
  await cache.addAll([...urls].map(url => new Request(url, {cache:'reload', redirect:'error'})));
})());
self.onactivate = event => event.waitUntil((async () => {
  for (const key of await caches.keys()) if (key.startsWith(prefix) && key !== cacheName) await caches.delete(key);
  await self.clients.claim();
})());
self.onfetch = event => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = req.url === root ? root + 'index.html' : req.url;
  if (urls.has(url)) event.respondWith(caches.open(cacheName).then(async c => await c.match(url) || fetch(req)));
};`;
await writeFile('dist/sw.js', worker);
