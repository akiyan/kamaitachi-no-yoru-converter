import {filename, formats, machines, plan, verify, type Request, type Response} from './jobs';

const byId = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const button = (id: string) => byId<HTMLButtonElement>(id);
const ownership = byId<HTMLDialogElement>('ownership');
const owned = byId<HTMLInputElement>('owned');
const choices = [...document.querySelectorAll<HTMLInputElement>('input[name=target],input[name=kind]')];
const values = (name: string) => choices.filter(c => c.name === name && c.checked).map(c => c.value);
const jobs = () => plan(values('target'), values('kind'));
const bar = byId<HTMLProgressElement>('progress-bar');
const results = byId('results');
const error = byId('error');
const urls: string[] = [];
let rom: ArrayBuffer | undefined;
let worker: Worker | undefined;
let startup: number | undefined;
let reading = false;

function update() {
  const busy = reading || !!worker;
  const count = jobs().length;
  button('choose').disabled = busy;
  for (const c of choices) c.disabled = busy;
  button('go').disabled = busy || !rom || !count;
  button('go').textContent = worker ? '書き出し中…' : count ? `ROMを${count}本書き出す` : '機種と種類を選択してください';
  byId('progress').hidden = !worker;
}

function clearResults() {
  for (const url of urls.splice(0)) URL.revokeObjectURL(url);
  results.replaceChildren();
}

button('choose').onclick = () => {
  owned.checked = false;
  button('continue').disabled = true;
  ownership.showModal();
};
owned.onchange = () => { button('continue').disabled = !owned.checked; };
button('cancel').onclick = () => ownership.close();
ownership.onclose = () => { owned.checked = false; button('continue').disabled = true; };
button('continue').onclick = () => {
  if (!ownership.open || !owned.checked) return;
  ownership.close();
  const pick = document.createElement('input');
  pick.type = 'file';
  pick.accept = '.smc,.sfc';
  pick.onchange = async () => {
    const file = pick.files?.[0];
    if (!file || reading || worker) return;
    reading = true;
    error.textContent = '';
    byId('info').textContent = '照合中…';
    update();
    try {
      const data = await verify(file);
      clearResults();
      rom = data;
      byId('chosen-name').textContent = file.name;
      button('choose').textContent = '変更';
    } catch (e) {
      error.textContent = (e instanceof Error && e.name === 'Error' ? e.message : 'ファイルを読み込めませんでした。')
        + (rom ? ' 変更前の選択を維持しています。' : '');
    } finally {
      reading = false;
      byId('info').textContent = rom ? 'SFC版・24 Mbit・照合済み' : '.smc / .sfc';
      update();
    }
  };
  pick.click();
};
for (const choice of choices) choice.onchange = update;

function finish() {
  window.clearTimeout(startup);
  worker?.terminate();
  worker = undefined;
  update();
  (results.querySelector('a') ?? button('go')).focus();
}
button('cancel-job').onclick = () => {
  error.textContent = '書き出しを中止しました。';
  finish();
};
button('go').onclick = () => {
  const queue = jobs();
  if (reading || worker || !rom || !queue.length) return;
  clearResults();
  error.textContent = '';
  bar.removeAttribute('value');
  start(rom, queue, 0);
};

// A fresh worker releases the wasm32 heap and Python module caches between
// outputs. Keep only the input and completed download links in the page.
function start(input: ArrayBuffer, queue: Request['job'][], index: number) {
  const job = queue[index];
  const prefix = queue.length > 1 ? `${index + 1}/${queue.length} ` : '';
  byId('progress-label').textContent = prefix + '変換環境を読み込んでいます…';
  try {
    const current = new Worker(new URL('./worker.ts', import.meta.url), {type: 'module'});
    worker = current;
    startup = window.setTimeout(() => {
      if (current !== worker) return;
      error.textContent = '変換環境の読み込みがタイムアウトしました。接続を確認して再読み込みしてください。';
      finish();
    }, 120000);
    current.onmessage = ({data: msg}: MessageEvent<Response>) => {
      if (current !== worker) return;
      switch (msg.type) {
        case 'ready': window.clearTimeout(startup); break;
        case 'progress':
          byId('progress-label').textContent = prefix + msg.label;
          bar.value = (index + msg.fraction) / queue.length;
          break;
        case 'output': {
          const a = document.createElement('a');
          a.download = filename(msg.job);
          a.href = URL.createObjectURL(new Blob([msg.data], {type: 'application/octet-stream'}));
          urls.push(a.href);
          a.textContent = `${machines[msg.job.target]} ${formats[msg.job.kind]}・${msg.data.byteLength / 131072} Mbit（保存）`;
          const item = document.createElement('li');
          item.append(a);
          results.append(item);
          break;
        }
        case 'error': error.textContent += `${msg.message}\n`; break;
        case 'done':
          if (index + 1 === queue.length) finish();
          else {
            window.clearTimeout(startup);
            current.terminate();
            start(input, queue, index + 1);
          }
          break;
      }
    };
    current.onerror = current.onmessageerror = () => {
      if (worker !== current) return;
      error.textContent = '変換処理が停止しました。ブラウザの空きメモリと接続を確認してください。';
      finish();
    };
    const source = input.slice(0);
    current.postMessage({base: new URL('runtime/', document.baseURI).href, job, source} satisfies Request, [source]);
    update();
    if (!index) button('cancel-job').focus();
  } catch {
    error.textContent += '変換用のワーカーを起動できません。';
    finish();
  }
}

const details = byId<HTMLDialogElement>('details');
function explain(id: string, title: string, lines: string[], links: Record<string, string> = {}) {
  button(id).onclick = () => {
    byId('details-title').textContent = title;
    const body = byId('details-body');
    body.replaceChildren();
    for (const line of lines) {
      const p = document.createElement('p');
      p.textContent = line;
      body.append(p);
    }
    for (const [label, href] of Object.entries(links)) {
      const a = document.createElement('a');
      a.href = href; a.textContent = label; a.target = '_blank'; a.rel = 'noopener noreferrer';
      body.append(a, document.createElement('br'));
    }
    details.showModal();
  };
}
explain('help', '使い方', [
  'ご自身のカートリッジから読み出したSFC版のROM（.smc / .sfc）を選択します。512バイトのヘッダーにも対応します。',
  '機種と種類を選んで書き出し、完成したROMを1本ずつ保存してください。変換中はこのタブを開いたままにしてください。',
  '選択したROMと変換結果はサーバーに送信せず、ページを閉じると破棄します。保存したファイルは再配布しないでください。',
]);
explain('scope', '変換対応範囲', [
  'MD版：全シナリオ・全27結末に対応します。',
  'GG版・MSX2版：メインシナリオの全選択肢と全13結末に対応します。',
  'MD はメガドライブ（.bin）、GG はゲームギア（.gg）、MSX2 は MSX-MUSIC 対応環境（.rom）向けです。',
  'プレイリストROMは各機種向けに変換した曲を聴くための単体の音楽プレイヤーです。',
]);
explain('licenses', 'ライセンス', ['コンバーターのライセンスは原作やROMのデータには適用されません。'], {
  'Converter ・ GPL-3.0-only': 'licenses/converter-GPL-3.0-only.txt', 'Phosphor Icons ・ MIT': 'licenses/phosphor-MIT.txt',
  'Yuji Syuku ・ OFL': 'licenses/yuji-syuku-OFL.txt', 'Noto Serif JP ・ OFL': 'licenses/noto-serif-jp-OFL.txt',
  'Pyodide ・ Python ・ NumPy ・ Pillow': 'runtime/python/LICENSES.txt',
  'mml2vgm ・ GPL': 'runtime/mml/LICENSE-mml2vgm.txt', '.NET': 'runtime/mml/THIRD-PARTY-NOTICES.TXT',
  'SDCC ・ mcpp': 'runtime/sdcc/LICENSES.txt', 'SDCC ・ mcpp ソース': 'runtime/sdcc/sources/README.md',
  'SGDK': 'runtime/megadrive/SGDK-LICENSE.txt', 'GCC ・ binutils': 'runtime/megadrive/SOURCES.txt',
});
const playlist = import.meta.env.VITE_YOUTUBE_PLAYLIST;
if (playlist && /^https:\/\/(www\.)?youtube\.com\/playlist\?list=/.test(playlist)) byId<HTMLAnchorElement>('playlist').href = playlist;
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  const unavailable = () => {
    error.textContent += 'オフライン用の保存ができませんでした。オンラインでも変換は端末内で行います。';
  };
  navigator.serviceWorker.register('./sw.js').then(registration => {
    const installing = registration.installing;
    installing?.addEventListener('statechange', () => {
      if (installing.state === 'redundant' && !registration.active) unavailable();
    });
  }).catch(unavailable);
}
update();
