import {filename, type Job} from './jobs';
import {createStage} from './stage';

interface Core extends WebAssembly.Exports {
  memory: WebAssembly.Memory;
  prepare(rom: number, save: number): number;
  boot(system: number): void;
  step(buttons: number): number;
  sram(): number;
  pixels(): number;
  width(): number;
  height(): number;
  audio(): number;
  samples(): number;
  rate(): number; // MSX2 only (44.1 kHz); MD/GG output 48 kHz
}

// The battery each cartridge keeps: MD/GG SRAM, or the MSX2 FM-PAC's 8190 bytes.
const batteries = {md: 32768, gg: 32768, msx: 8190};
const cores = {md: 'player', gg: 'player', msx: 'msx'};
const systems = {md: 0, gg: 1, msx: 2};
const rate = (core: Core) => 'rate' in core ? core.rate() : 48000;

// Only store the cartridge battery, never the ROM or an emulator snapshot.
// Keep the old value intact on a failed read or a write from a second tab.
function battery(job: Job, warn: (message: string) => void) {
  const key = `kamaitachi:sram:${job.target}`;
  const size = batteries[job.target];
  let previous: string | null = null;
  let latest = new Uint8Array();
  let enabled = job.kind === 'main';
  function disable() {
    enabled = false;
    warn('しおりを保存できません。サイトの保存設定や、他のタブでのプレイをご確認ください。');
  }
  if (enabled) {
    try {
      previous = localStorage.getItem(key);
      if (previous !== null) {
        const bytes = atob(previous);
        if (bytes.length !== size) throw Error();
        latest = Uint8Array.from(bytes, c => c.charCodeAt(0));
      }
    } catch { disable(); }
  }
  function write(bytes: Uint8Array) {
    // Keep this cartridge's battery across resets even when persistence is
    // blocked. Don't re-read another tab's save or keep a view into old WASM.
    if (job.kind === 'main' && bytes.length === size) latest = bytes.slice();
    if (!enabled) return;
    try {
      if (bytes.length !== size || localStorage.getItem(key) !== previous) throw Error();
      const next = btoa(String.fromCharCode(...bytes));
      localStorage.setItem(key, next);
      previous = next;
    } catch { disable(); }
  }
  return {read: () => latest, write};
}

// Schedule the actual number of samples emitted by each frame. The hardware's
// NTSC clock is not exactly 60 Hz, and the display can run at another rate.
function sound() {
  const context = new AudioContext({latencyHint: 'interactive'});
  const gain = context.createGain();
  gain.connect(context.destination);
  return {
    context, gain,
    enqueue(core: Core, time: number) {
      const count = core.samples();
      if (!count || context.state !== 'running') return;
      const samples = new Float32Array(core.memory.buffer, core.audio(), count * 2);
      const buffer = context.createBuffer(2, count, rate(core));
      for (let channel = 0; channel < 2; channel++) {
        const out = buffer.getChannelData(channel);
        for (let i = 0; i < count; i++) out[i] = samples[2 * i + channel];
      }
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(gain);
      source.start(time);
    },
  };
}

const compiled = new Map<string, WebAssembly.Module>();
async function loadModule(job: Job) {
  const name = cores[job.target];
  const cached = compiled.get(name);
  if (cached) return cached;
  const response = await fetch(`./emulator/${name}.wasm`);
  if (!response.ok) throw Error();
  const module = await WebAssembly.compile(await response.arrayBuffer());
  compiled.set(name, module);
  return module;
}

function boot(module: WebAssembly.Module, job: Job, bytes: ArrayBuffer, save: Uint8Array) {
  const core = new WebAssembly.Instance(module).exports as Core;
  const ptr = core.prepare(bytes.byteLength, save.length);
  new Uint8Array(core.memory.buffer, ptr, bytes.byteLength).set(new Uint8Array(bytes));
  new Uint8Array(core.memory.buffer, core.sram(), save.length).set(save);
  core.boot(systems[job.target]);
  return core;
}

type Session = {job: Job; core: Core; boot: () => Core; save: ReturnType<typeof battery>; warning: string};

export function createPlayer(onBack: (error?: string) => void, download: (job: Job) => void) {
  let session: Session | undefined;
  let generation = 0;
  let active = false;
  let paused = false;
  let frame = 0;
  let next = 0;
  let volume = 0.6;
  let audio: ReturnType<typeof sound> | undefined;
  const stage = createStage({
    back, reset, save() { if (current) download(current); },
    pause() { paused ? resume() : pause(); },
    volume(value) {
      volume = value;
      if (audio) audio.gain.gain.value = value;
    },
  });
  let current: Job | undefined;
  const {canvas} = stage;
  const screen = canvas.getContext('2d', {alpha: false});

  function tick() {
    if (!session || !active || paused) return;
    const {core, save} = session;
    try {
      const audible = audio?.context.state === 'running';
      const now = audible ? audio!.context.currentTime : performance.now() / 1000;
      // Re-sync after an underrun or a switch of clocks. Don't fast-forward
      // through seconds of gameplay after a long stall on a slow device.
      if (next < now || next > now + 0.1) next = now + 0.008;
      let changed = false;
      for (let i = 0; i < 4 && next < now + 0.05; i++) {
        const dirty = core.step(stage.input());
        if (dirty) save.write(new Uint8Array(core.memory.buffer, core.sram(), dirty));
        audio?.enqueue(core, next);
        next += core.samples() / rate(core) || 1 / 60;
        changed = true;
      }
      if (changed) {
        const w = core.width(), h = core.height();
        if (canvas.width !== w) canvas.width = w;
        if (canvas.height !== h) canvas.height = h;
        const rgba = new Uint8ClampedArray(core.memory.buffer, core.pixels(), w * h * 4);
        screen!.putImageData(new ImageData(rgba, w, h), 0, 0);
      }
      frame = requestAnimationFrame(tick);
    } catch { failed(); }
  }

  function unlock() {
    const token = generation;
    const warn = () => {
      if (active && generation === token) stage.notice('音声を開始できませんでした。');
    };
    try {
      audio ??= sound();
      audio.gain.gain.value = volume;
      void audio.context.resume().catch(warn);
    } catch { warn(); }
  }
  function resume() {
    if (!active) return;
    paused = false;
    unlock();
    stage.paused(false);
    if (session?.warning) stage.notice(session.warning);
    if (session) frame = requestAnimationFrame(tick);
  }
  function pause() {
    if (!active || paused) return;
    paused = true;
    cancelAnimationFrame(frame);
    frame = 0;
    stage.paused(true);
    void audio?.context.suspend().catch(() => {});
  }
  function clearPlayback() {
    generation++;
    pause();
    void audio?.context.close().catch(() => {});
    audio = undefined;
    next = 0;
    screen?.clearRect(0, 0, canvas.width, canvas.height);
  }
  function reset() {
    if (!active || !session) return;
    clearPlayback(); // discard queued sound and held inputs, not the cartridge
    try {
      session.core = session.boot();
      stage.notice(session.warning);
      resume();
    } catch { failed(); }
  }
  function stop() {
    clearPlayback();
    stage.allowReset(false);
    current = undefined;
    session = undefined;
  }
  function back(message?: string) {
    if (!active) return;
    if (!session || message) stop();
    else pause();
    active = false;
    stage.hide();
    onBack(message);
  }
  function failed() {
    back('ブラウザで再生できませんでした。ROMは一覧から保存できます。');
  }
  async function play(job: Job, blob: Blob) {
    if (active) return;
    if (session && filename(session.job) !== filename(job)) stop();
    active = true;
    current = job;
    stage.show(job);
    if (session) { resume(); return; }
    stage.notice('起動中…');
    const token = ++generation;
    resume(); // unlock audio in the user's click handler before awaiting WASM
    let warning = '';
    const save = battery(job, text => {
      warning = text;
      if (session) session.warning = text;
      stage.notice(text);
    });
    try {
      const [module, bytes] = await Promise.all([loadModule(job), blob.arrayBuffer()]);
      if (token !== generation) return;
      const powerOn = () => boot(module, job, bytes, save.read());
      session = {job, core: powerOn(), boot: powerOn, save, warning};
      stage.allowReset(true);
      stage.notice(warning || (audio ? '' : 'このブラウザでは音声を再生できません。'));
      if (document.hidden) pause();
      if (!paused) frame = requestAnimationFrame(tick);
    } catch { if (token === generation) failed(); }
  }
  window.addEventListener('blur', pause);
  window.addEventListener('pagehide', pause);
  document.addEventListener('visibilitychange', () => { if (document.hidden) pause(); });
  return {play, stop, suspended: () => session && filename(session.job)};
}
