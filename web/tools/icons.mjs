import {readFile, writeFile} from 'node:fs/promises';
import {chromium} from 'playwright';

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
} finally {
  await browser.close();
}
