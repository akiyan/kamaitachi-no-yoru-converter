import {formats, machines, type Request, type Response} from './jobs';
import {engine} from './engine';

function send(msg: Response) {
  self.postMessage(msg, {transfer: msg.type === 'output' ? [msg.data.buffer] : []});
}

self.onmessage = async ({data: {base, job, source}}: MessageEvent<Request>) => {
  const name = `${machines[job.target]} ${formats[job.kind]}`;
  let ready = false;
  let fraction = 0;
  let previous = '', lastSent = 0;
  function detail(label: string, done: number, total: number, unit: string) {
    // Synchronous Python and SPC loops can't yield to a timer. Keep phase
    // boundaries but don't flood the page with intermediate messages.
    const now = performance.now();
    if (label === previous && done > 0 && done !== total && now - lastSent < 16) return;
    previous = label;
    lastSent = now;
    send({type: 'detail', label, done, total, unit});
  }
  try {
    const {py, enableSound, prepareStory} = await engine(base, (phase, done, total) => {
      const label = `${ready ? name : '準備'}：${phase}${total > 1 ? ` ${done + 1} / ${total}` : ''}`;
      fraction = Math.max(fraction, done / total);
      previous = '';
      send({type: 'progress', label, fraction});
    }, detail);
    const rom = new Uint8Array(source);
    enableSound(rom);
    if (job.kind === 'main') await prepareStory(job.target, rom);
    ready = true;
    send({type: 'ready'});
    send({type: 'progress', label: name, fraction: 0});
    py.globals.set('target', job.target);
    py.globals.set('kind', job.kind);
    py.runPython('browser.write(target, kind)');
    const data = new Uint8Array(py.FS.readFile('result'));
    if (!data.length) throw Error('Empty output');
    send({type: 'output', job, data});
  } catch (e) {
    if (import.meta.env.MODE === 'diagnostics') console.error(e);
    send({type: 'error', message: ready ? `${name} の変換に失敗しました。`
      : `${name} の変換環境を読み込めませんでした。接続を確認して再読み込みしてください。`});
  } finally {
    send({type: 'done'});
  }
};
