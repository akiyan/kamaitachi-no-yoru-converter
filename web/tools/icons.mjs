import {readFile, writeFile} from 'node:fs/promises';
import {chromium} from 'playwright';

const dataUrl = async (path, type) => `data:${type};base64,${(await readFile(path)).toString('base64')}`;

// The link card's machines: the same drawings and names as the page's machine choices.
async function machines() {
  const html = await readFile('index.html', 'utf8');
  const found = [...html.matchAll(/<label class="machine">[\s\S]*?(<svg[\s\S]*?<\/svg>)[\s\S]*?<strong>(.*?)<\/strong>/g)];
  if (found.length !== 3) throw Error(`Expected 3 machines in index.html, found ${found.length}`);
  return found.map(([, svg, name]) => `<figure>${svg}<figcaption>${name}</figcaption></figure>`).join('');
}

const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  for (const [name, size] of [['app-192',192], ['app-512',512], ['apple-touch-icon',180], ['maskable-512',512]]) {
    const svg = await readFile(`tools/${name.startsWith('maskable') ? 'maskable' : 'app'}.svg`, 'utf8');
    const png = await page.evaluate(async ({svg, size}) => {
      const img = new Image();
      img.src = `data:image/svg+xml,${encodeURIComponent(svg)}`;
      await img.decode();
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = size;
      canvas.getContext('2d').drawImage(img, 0, 0, size, size);
      return canvas.toDataURL().split(',')[1];
    }, {svg, size});
    await writeFile(`public/icons/${name}.png`, Buffer.from(png, 'base64'));
  }
  // og:image and twitter:image (index.html), 1200x630.
  const card = (await readFile('tools/og.html', 'utf8'))
    .replace('url(YUJI)', `url(${await dataUrl('public/art/yuji-syuku.woff2', 'font/woff2')})`)
    .replace('url(SERIF)', `url(${await dataUrl('public/art/noto-serif-jp.woff2', 'font/woff2')})`)
    .replace('url(WINTER)', `url(${await dataUrl('public/art/winter.webp', 'image/webp')})`)
    .replace('MACHINES', await machines());
  await page.setViewportSize({width: 1200, height: 630});
  await page.setContent(card, {waitUntil: 'load'});
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({path: 'public/icons/og.png'});
} finally {
  await browser.close();
}
