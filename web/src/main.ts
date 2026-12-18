import {filename, plan, verify, type Job, type Request, type Response} from './jobs';
import {renderLibrary} from './library';
import {createPlayer} from './player';

const byId = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const button = (id: string) => byId<HTMLButtonElement>(id);
const ownership = byId<HTMLDialogElement>('ownership');
const owned = byId<HTMLInputElement>('owned');
const choices = [...document.querySelectorAll<HTMLInputElement>('input[name=target],input[name=kind]')];
const values = (name: string) => choices.filter(c => c.name === name && c.checked).map(c => c.value);
const jobs = () => plan(values('target'), values('kind'));
const bar = byId<HTMLProgressElement>('progress-bar');
const detail = byId('detail');
const detailLabel = byId('detail-label');
const detailCount = byId('detail-count');
const detailBar = byId<HTMLProgressElement>('detail-bar');
const results = byId('results');
const error = byId('error');
const outputs = new Map<string, Blob>();
let queue: Job[] = [];
let resultError = '';
const player = createPlayer(message => {
  showResults();
  if (message) error.textContent = message;
  results.querySelector<HTMLButtonElement>(`[data-filename="${player.suspended()}"]`)?.focus();
}, job => results.querySelector<HTMLAnchorElement>(`[download="${filename(job)}"]`)?.click());
let rom: ArrayBuffer | undefined;
let worker: Worker | undefined;
let startup: number | undefined;
let reading = false;
const pageTitle = document.title;
let releaseQueue: (() => void) | undefined;
let pendingDetail: Extract<Response, {type: 'detail'}> | undefined;

// A shared Web Lock can keep a busy background tab out of browser freezing
// heuristics. Never block another tab or make conversion depend on this API.
async function protectQueue() {
  const finished = new Promise<void>(resolve => { releaseQueue = resolve; });
  try {
    await navigator.locks?.request('kamaitachi:conversion', {mode: 'shared', ifAvailable: true},
      lock => lock ? finished : undefined);
  } catch { /* Storage access may be restricted. The worker can still run. */ }
}

// A suspended tab must not time out on return before its queued ready message.
function watchStartup(current?: Worker) {
  window.clearTimeout(startup);
  startup = undefined;
  if (!current) return;
  startup = window.setTimeout(() => {
    if (current !== worker || document.hidden) return;
    resultError = '変換環境の読み込みがタイムアウトしました。接続を確認して再読み込みしてください。';
    finish();
  }, 120000);
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  if (!worker) document.title = pageTitle;
  if (startup !== undefined) watchStartup(worker);
  if (pendingDetail) showDetail(pendingDetail);
  pendingDetail = undefined;
});

function update() {
  const busy = reading || !!worker;
  const count = jobs().length;
  button('choose').disabled = busy;
  // The SFC ROM comes first: the later steps stay inactive until it is verified.
  byId('settings').classList.toggle('ready', !!rom);
  byId('source-hint').textContent = rom ? 'スーパーファミコン版' : 'まずここから';
  for (const c of choices) c.disabled = busy || !rom;
  button('go').disabled = busy || !rom || !count;
  button('go').textContent = !rom ? 'まず元のSFC版ROMを選択してください'
    : count ? `ROMを${count}本書き出す`
    : values('target').length ? 'ROMの種類を選択してください' : '機種を選択してください';
  byId('progress').hidden = !worker;
  button('settings-back').hidden = !!worker;
  button('toList').hidden = !outputs.size || busy;
}

function showResults(index = -1) {
  byId('settings').hidden = true;
  byId('library').hidden = false;
  error.textContent = resultError;
  byId('status-title').textContent = index >= 0 ? '書き出し中' : '書き出したROM';
  byId('lead').textContent = index >= 0 ? 'このタブを閉じずに、別のタブに切り替えられます。完成したROMから保存できます。'
    : !outputs.size ? '設定に戻って、もう一度書き出してください。'
    : queue.some(job => outputs.has(filename(job)))
      ? '「起動」でこのままプレイできます。ROMを手元に残すには「保存」を選んでください。'
      : '「保存」でROMを端末にダウンロードできます。';
  renderLibrary(queue, outputs, index, player.suspended(), play);
}
button('settings-back').onclick = () => {
  if (worker) return;
  byId('library').hidden = true;
  byId('settings').hidden = false;
  error.textContent = '';
  document.querySelector<HTMLElement>('#settings h1')!.focus();
};
button('toList').onclick = () => { showResults(); byId('status-title').focus(); };

function confirmEnd(rebuild: boolean, proceed: () => void) {
  const dialog = byId<HTMLDialogElement>('swap');
  byId('swap-title').textContent = rebuild ? '書き出し直しますか？' : '別のROMを起動しますか？';
  byId('swap-message').textContent = '中断しているプレイは終了します。' + (rebuild
    ? '今の一覧は消えます。必要なROMは先に保存してください。' : '書き出したROMは一覧に残ります。');
  const accept = button('replace');
  accept.textContent = rebuild ? '終了して書き出す' : '終了して起動';
  accept.onclick = event => {
    event.preventDefault();
    dialog.close();
    proceed();
  };
  dialog.showModal();
}
function play(job: Job) {
  const name = filename(job);
  const blob = outputs.get(name);
  if (worker || !blob) return;
  const launch = () => void player.play(job, blob);
  if (player.suspended() && player.suspended() !== name) confirmEnd(false, launch);
  else launch();
}

// A dropped file waits for the same ownership confirmation as the file picker.
let dropped: File | undefined;
const emptyInfo = byId('info').innerHTML;
function confirmOwnership(file?: File) {
  dropped = file;
  owned.checked = false;
  button('continue').disabled = true;
  button('continue').textContent = file ? 'このROMを使う' : 'ROMを選択する';
  const name = byId('ownership-file');
  name.hidden = !file;
  name.querySelector('span')!.textContent = file?.name ?? '';
  ownership.showModal();
}
async function load(file: File) {
  if (reading || worker) return;
  reading = true;
  error.textContent = '';
  byId('info').textContent = '照合中…';
  update();
  try {
    const data = await verify(file);
    rom = data;
    byId('chosen-name').textContent = file.name;
    button('choose').textContent = '変更';
  } catch (e) {
    error.textContent = (e instanceof Error && e.name === 'Error' ? e.message : 'ファイルを読み込めませんでした。')
      + (rom ? ' 変更前の選択を維持しています。' : '');
  } finally {
    reading = false;
    if (rom) byId('info').textContent = 'SFC版・24 Mbit・照合済み';
    else byId('info').innerHTML = emptyInfo;
    update();
  }
}
button('choose').onclick = () => confirmOwnership();
owned.onchange = () => { button('continue').disabled = !owned.checked; };
button('cancel').onclick = () => ownership.close();
ownership.onclose = () => { owned.checked = false; button('continue').disabled = true; };
button('continue').onclick = () => {
  if (!ownership.open || !owned.checked) return;
  const file = dropped;
  dropped = undefined;
  ownership.close();
  if (file) { void load(file); return; }
  const pick = document.createElement('input');
  pick.type = 'file';
  pick.accept = '.smc,.sfc';
  pick.onchange = () => { const chosen = pick.files?.[0]; if (chosen) void load(chosen); };
  pick.click();
};

// Accept a ROM dropped anywhere while the settings are shown. Never let the
// browser open a dropped file in place of the app.
const settings = byId('settings');
let dragDepth = 0;
const carriesFiles = (e: DragEvent) => !!e.dataTransfer && [...e.dataTransfer.types].includes('Files');
const acceptsDrop = () => !settings.hidden && !reading && !worker
  && !document.querySelector('dialog[open]') && !document.body.classList.contains('ingame');
function endDrag() {
  dragDepth = 0;
  settings.classList.remove('dragging');
}
document.addEventListener('dragenter', e => {
  if (!carriesFiles(e)) return;
  e.preventDefault();
  if (acceptsDrop() && ++dragDepth === 1) settings.classList.add('dragging');
});
document.addEventListener('dragover', e => {
  if (!carriesFiles(e)) return;
  e.preventDefault();
  e.dataTransfer!.dropEffect = acceptsDrop() ? 'copy' : 'none';
});
document.addEventListener('dragleave', e => {
  if (carriesFiles(e) && dragDepth && --dragDepth === 0) settings.classList.remove('dragging');
});
document.addEventListener('drop', e => {
  if (!carriesFiles(e)) return;
  e.preventDefault();
  endDrag();
  if (!acceptsDrop()) return;
  const files = [...e.dataTransfer!.files];
  if (files.length !== 1) {
    error.textContent = 'ROMのファイルを1つだけドロップしてください。';
    return;
  }
  confirmOwnership(files[0]);
});
for (const choice of choices) choice.onchange = update;

function showDetail({label, done, total, unit}: Extract<Response, {type: 'detail'}>) {
  const format = (n: number) => unit === '秒' ? n.toFixed(1) : String(n);
  if (detailLabel.textContent !== label) detailLabel.textContent = label;
  if (total > 0) {
    detailCount.textContent = `${format(done)} / ${format(total)} ${unit}`;
    detailBar.max = total;
    detailBar.value = done;
  } else {
    detailCount.textContent = unit ? `${format(done)} ${unit}` : '';
    detailBar.removeAttribute('value');
  }
  detail.hidden = false;
}

function finish() {
  releaseQueue?.();
  releaseQueue = undefined;
  pendingDetail = undefined;
  document.title = document.hidden ? `${resultError ? '書き出し停止・要確認' : '書き出し完了'}｜${pageTitle}` : pageTitle;
  detail.hidden = true;
  watchStartup();
  worker?.terminate();
  worker = undefined;
  showResults();
  update();
  byId('status-title').focus();
}
button('cancel-job').onclick = () => {
  resultError = '書き出しを中止しました。';
  finish();
};
button('go').onclick = () => {
  if (reading || worker || !rom || !jobs().length) return;
  function convert() {
    player.stop();
    outputs.clear();
    resultError = '';
    queue = jobs();
    void protectQueue();
    bar.removeAttribute('value');
    start(rom!, 0);
  }
  if (player.suspended()) confirmEnd(true, convert);
  else convert();
};

// A fresh worker releases the wasm32 heap and Python module caches between
// outputs. Keep only the input and completed download links in the page.
function start(input: ArrayBuffer, index: number) {
  pendingDetail = undefined;
  detail.hidden = true;
  const job = queue[index];
  showResults(index);
  const prefix = queue.length > 1 ? `${index + 1}/${queue.length} ` : '';
  document.title = `${prefix}準備中｜${pageTitle}`;
  byId('progress-label').textContent = prefix + '変換環境を読み込んでいます…';
  try {
    const current = new Worker(new URL('./worker.ts', import.meta.url), {type: 'module'});
    worker = current;
    watchStartup(current);
    current.onmessage = ({data: msg}: MessageEvent<Response>) => {
      if (current !== worker) return;
      switch (msg.type) {
        case 'ready': watchStartup(); break;
        case 'progress':
          pendingDetail = undefined;
          detail.hidden = true;
          byId('progress-label').textContent = prefix + msg.label;
          document.title = `${prefix}${msg.label}｜${pageTitle}`;
          bar.value = (index + msg.fraction) / queue.length;
          break;
        case 'detail':
          if (document.hidden) pendingDetail = msg;
          else showDetail(msg);
          break;
        case 'output': {
          outputs.set(filename(msg.job), new Blob([msg.data], {type: 'application/octet-stream'}));
          showResults(index);
          break;
        }
        case 'error': resultError += `${msg.message}\n`; break;
        case 'done':
          if (index + 1 === queue.length) finish();
          else {
            current.terminate();
            start(input, index + 1);
          }
          break;
      }
    };
    current.onerror = current.onmessageerror = () => {
      if (worker !== current) return;
      resultError = '変換処理が停止しました。ブラウザの空きメモリと接続を確認してください。';
      finish();
    };
    const source = input.slice(0);
    current.postMessage({base: new URL('runtime/', document.baseURI).href, job, source} satisfies Request, [source]);
    update();
    if (!index) button('cancel-job').focus();
  } catch {
    resultError += '変換用のワーカーを起動できません。';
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
    // An entry without a file is the heading of the entries after it.
    for (const [label, href] of Object.entries(links)) {
      if (!href) {
        const h = document.createElement('h3');
        h.textContent = label;
        body.append(h);
        continue;
      }
      const a = document.createElement('a');
      a.href = href; a.textContent = label; a.target = '_blank'; a.rel = 'noopener noreferrer';
      body.append(a, document.createElement('br'));
    }
    details.showModal();
  };
}
explain('help', '使い方', [
  'ご自身のカートリッジから読み出したSFC版のROM（.smc / .sfc）を選択します。512バイトのヘッダーにも対応します。',
  '機種と種類を選んで書き出し、完成したROMを1本ずつ保存できます。別のタブに切り替えても、タブ名で工程と完了を確認できます。',
  '変換中はこのタブを閉じたり、再読み込みしたりしないでください。端末のスリープやブラウザの省電力設定で処理が休止する場合があります。',
  '保存しなくても「起動」で遊べます。「一覧に戻る」で1本だけ中断でき、タブを閉じると中断は終了します。MSX2は同梱のC-BIOSと、FM-PACの識別子だけを持つ空のROMで動かすため、BIOSの用意は要りません。',
  '本編のしおり（MSX2はFM-PACのSRAM）は機種別にこのブラウザに保存します。同じサイトで再び書き出して起動し、ゲーム内で続きを選んでください。サイトデータを消すとしおりも消えます。',
  '選択したROMと変換結果はサーバーに送信せず、ページを閉じると破棄します。保存したファイルは再配布しないでください。',
]);
explain('scope', '変換対応範囲', [
  'MD版：全シナリオ・全27結末に対応します。',
  'GG版・MSX2版：メインシナリオの全選択肢と全13結末に対応します。',
  'MD はメガドライブ（.bin）、GG はゲームギア（.gg）、MSX2 は MSX-MUSIC 対応環境（.rom）向けです。',
  'プレイリストROMは各機種向けに変換した曲を聴くための単体の音楽プレイヤーです。',
]);
explain('licenses', 'ライセンス', [
  'コンバーターのライセンスは原作やROMのデータには適用されません。',
  '書き出すROM、ブラウザ内の変換、プレイヤー、このページに組み込んだ第三者のソフトウェアを、表記が必須でないものも含めて掲載します。',
], {
  'コンバーター': '',
  'Converter ・ GPL-3.0-only': 'licenses/converter-GPL-3.0-only.txt',
  'コンバーターとプレイヤーの対応ソース（オンライン・tar.gz）': 'emulator/sources.tar.gz',
  '書き出すROMに組み込まれるもの': '',
  'SGDK ・ MIT（MD：起動処理・ライブラリ・XGM2サウンドドライバ）': 'runtime/megadrive/SGDK-LICENSE.txt',
  'libgcc ・ GCC Runtime Library Exception（MD）': 'runtime/megadrive/COPYING.RUNTIME',
  'SDCC の Z80 ライブラリ ・ GPL とリンク例外（GG・MSX2、リンクされた場合）': 'runtime/sdcc/LICENSES.txt',
  'ブラウザ内の変換': '',
  'Pyodide ・ MPL-2.0': 'runtime/python/pyodide-LICENSE.txt',
  'CPython ・ PSF-2.0': 'runtime/python/cpython-LICENSE.txt',
  'Pyodide ・ Python ・ NumPy ・ Pillow と同梱ライブラリ': 'runtime/python/LICENSES.txt',
  'Emscripten ・ MIT / NCSA': 'runtime/python/emscripten-LICENSE.txt',
  'mml2vgm ・ GPL-3.0': 'runtime/mml/LICENSE-mml2vgm.txt',
  'MDSound ・ GPL-3.0、musicDriverInterface ・ MIT': 'licenses/mml2vgm-libraries.txt',
  '.NET ・ MIT': 'runtime/mml/LICENSE.TXT', '.NET の第三者通知': 'runtime/mml/THIRD-PARTY-NOTICES.TXT',
  'GCC ・ binutils ・ GPL-3.0': 'runtime/megadrive/COPYING',
  'GCC ・ binutils の対応ソースと Emscripten ・ musl の通知': 'runtime/megadrive/SOURCES.txt',
  'SDCC ・ mcpp': 'runtime/sdcc/LICENSES.txt', 'SDCC ・ mcpp ソース': 'runtime/sdcc/sources/README.md',
  'プレイヤー': '',
  'jgenesis ・ GPLv3 と依存ライセンス': 'emulator/NOTICE.txt',
  'msx-rust ・ MIT、C-BIOS ・ BSD-2-Clause、emu2413 ・ MIT': 'emulator/msx-NOTICE.txt',
  'MSX2プレイヤーの対応ソース（オンライン・tar.gz）': 'emulator/msx-sources.tar.gz',
  'Rust 標準ライブラリ ・ MIT / Apache-2.0': 'licenses/rust-std.txt',
  'このページ': '',
  'Yuji Syuku ・ OFL': 'licenses/yuji-syuku-OFL.txt', 'Noto Serif JP ・ OFL': 'licenses/noto-serif-jp-OFL.txt',
  'Phosphor Icons ・ MIT': 'licenses/phosphor-MIT.txt',
  'Vite ・ MIT': 'licenses/vite-MIT.txt',
});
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
