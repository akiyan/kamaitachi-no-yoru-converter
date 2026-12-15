import {formats, machines, type Job} from './jobs';
import './stage.css';

type Actions = {
  back(): void;
  save(): void;
  pause(): void;
  reset(): void;
  volume(value: number): void;
};

const paths = {
  back: 'M20 12H4m7-7-7 7 7 7',
  save: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  play: 'M5 3L21 12 5 21Z',
  pause: 'M6 4h4v16H6zM14 4h4v16h-4z',
  reset: 'M3 4v6h6M3.4 10a9 9 0 1 1 .8 6',
  mute: 'M3 9h4l5-5v16l-5-5H3zM16 8q4 4 0 8m3-11q7 7 0 14',
  silent: 'M3 9h4l5-5v16l-5-5H3zM16 9l6 6m0-6-6 6',
  expand: 'M3 9V3h6M15 3h6v6M3 15v6h6M15 21h6v-6',
  shrink: 'M9 3v6H3M15 3v6h6M9 21v-6H3M15 21v-6h6',
  keys: 'M2 5h20v14H2zM5 9h.1M8.5 9h.1M12 9h.1M15.5 9h.1M19 9h.1M5 12h.1M8.5 12h.1M12 12h.1M15.5 12h.1M19 12h.1M8 15.5h8',
};

function icon(name: keyof typeof paths) {
  const fill = name === 'play' || name === 'pause' ? 'currentColor' : 'none';
  return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name]}" fill="${fill}"/></svg>`;
}

const bits: Record<string, number> = {
  ArrowUp: 1, ArrowDown: 2, ArrowLeft: 4, ArrowRight: 8, z: 16, x: 32, Enter: 64, c: 128,
};

export function createStage(actions: Actions) {
  const stage = document.createElement('section');
  stage.id = 'stage';
  stage.hidden = true;
  stage.setAttribute('aria-label', 'ブラウザプレイヤー');
  stage.innerHTML = `
    <div id="theater">
      <div class="topbar">
        <button data-act="back" title="一覧に戻る">${icon('back')}一覧に戻る</button>
        <h2 id="playing"></h2>
        <button data-act="save" title="ROMを保存">${icon('save')}ROMを保存</button>
      </div>
      <div class="screen">
        <canvas id="game" width="320" height="224" tabindex="-1" aria-labelledby="playing"></canvas>
        <button id="resume" hidden data-act="pause">${icon('play')}再開する</button>
        <div id="stage-notice" role="status"></div>
      </div>
      <div class="tray">
        <button data-act="pause"></button>
        <button data-act="mute"></button>
        <input id="volume" aria-label="音量" type="range" min="0" max="100" value="60">
        <button data-act="reset" title="リセット" aria-haspopup="dialog" aria-controls="stage-reset" disabled>${icon('reset')}リセット</button>
        <button data-act="keys" title="操作方法" aria-haspopup="dialog" aria-controls="stage-guide">${icon('keys')}操作方法</button>
        <button data-act="expand"></button>
      </div>
      <div class="pad" role="group" aria-label="コントローラー">
        <div class="cross">
          <button data-key="ArrowUp" aria-label="上">▲</button>
          <button data-key="ArrowLeft" aria-label="左">◀︎</button>
          <button data-key="ArrowRight" aria-label="右">▶︎</button>
          <button data-key="ArrowDown" aria-label="下">▼</button>
        </div>
        <div class="abc">
          <button data-key="z">A</button><button data-key="x">B</button><button data-key="c">C</button>
        </div>
        <button data-key="Enter" class="start">START</button>
      </div>
    </div>
    <dialog id="stage-reset" aria-labelledby="reset-title" aria-describedby="reset-summary">
      <h2 id="reset-title">${icon('reset')}リセットしますか？</h2>
      <p id="reset-summary"></p>
      <div class="actions">
        <button autofocus>キャンセル</button>
        <button id="confirm-reset">リセットする</button>
      </div>
    </dialog>
    <dialog id="stage-guide" aria-labelledby="guide-title">
      <h2 id="guide-title" tabindex="-1" autofocus>${icon('keys')}操作方法</h2>
      <p id="guide-summary"></p>
      <dl>
        <dt><kbd>↑</kbd><kbd>↓</kbd><kbd>←</kbd><kbd>→</kbd></dt><dd>方向キー</dd>
        <dt><kbd>Z</kbd><kbd>X</kbd><kbd id="guide-c">C</kbd></dt><dd id="guide-buttons"></dd>
        <dt><kbd>Enter</kbd></dt><dd id="guide-start">START</dd>
        <dt><kbd>Space</kbd></dt><dd>一時停止・再開</dd>
        <dt><kbd>Esc</kbd></dt><dd>一覧に戻る</dd>
      </dl>
      <p>一覧に戻ると一時停止します。同じROMの「再開」で続きに戻れます。</p>
      <form method="dialog"><button>閉じる</button></form>
    </dialog>`;
  document.body.append(stage);

  const get = <T extends HTMLElement = HTMLElement>(selector: string) => stage.querySelector<T>(selector)!;
  const button = (act: string) => get<HTMLButtonElement>(`button[data-act="${act}"]:not(#resume)`);
  const canvas = get<HTMLCanvasElement>('#game');
  const guide = get<HTMLDialogElement>('#stage-guide');
  const reset = get<HTMLDialogElement>('#stage-reset');
  const volume = get<HTMLInputElement>('#volume');
  const resume = get<HTMLButtonElement>('#resume');
  const pad = [...stage.querySelectorAll<HTMLButtonElement>('[data-key]')];
  let previousVolume = volume.value;
  let lastScroll = 0;
  let origin: Element | null;
  let gg = false;
  let noC = false; // GG and MSX2 have two buttons

  // Keep a press until at least one emulated frame sees it. Releasing one
  // finger must not release a second finger or key holding the same button.
  const sources = new Map<string | number, number>();
  let held = 0;
  let taps = 0;
  function updatePad() {
    held = 0;
    for (const bit of sources.values()) held |= bit;
    for (const el of pad) el.classList.toggle('pressed', !!(held & bits[el.dataset.key!]));
  }
  function press(source: string | number, bit: number) {
    if (stage.hidden || !resume.hidden || guide.open || reset.open || (noC && bit === bits.c)) return;
    sources.set(source, bit);
    taps |= bit;
    updatePad();
  }
  function release(source: string | number) {
    if (sources.delete(source)) updatePad();
  }
  function clearInput() {
    sources.clear();
    taps = 0;
    updatePad();
  }
  function input() {
    const value = held | taps;
    taps = 0;
    return value;
  }

  for (const el of [...pad, canvas]) {
    const bit = bits[el.dataset.key ?? 'z'];
    el.onpointerdown = e => {
      if (e.button !== 0) return;
      e.preventDefault();
      el.setPointerCapture(e.pointerId);
      canvas.focus({preventScroll: true});
      press(e.pointerId, bit);
    };
    el.onpointerup = el.onpointercancel = el.onlostpointercapture = e => release(e.pointerId);
    el.oncontextmenu = e => e.preventDefault();
    el.onclick = e => {
      if (e.detail !== 0) return; // Pointer clicks were handled on pointerdown.
      press('click', bit);
      release('click');
    };
  }
  function keyName(e: KeyboardEvent) {
    return e.key.length === 1 ? e.key.toLowerCase() : e.key;
  }
  document.addEventListener('keydown', e => {
    if (stage.hidden || guide.open || reset.open || e.altKey || e.metaKey || e.ctrlKey || e.isComposing) return;
    const key = keyName(e);
    if (e.target === volume && key.startsWith('Arrow')) return;
    if (e.target instanceof HTMLButtonElement && (key === 'Enter' || key === ' ')) return;
    if (key === 'Escape' && document.fullscreenElement) return;
    if (!(key in bits) && key !== ' ' && key !== 'Escape') return;
    e.preventDefault();
    if (e.repeat) return;
    if (key === 'Escape') actions.back();
    else if (key === ' ') actions.pause();
    else press(e.code || key, bits[key]);
  });
  document.addEventListener('keyup', e => release(e.code || keyName(e)));

  function control(act: string, name: keyof typeof paths, label: string) {
    const el = button(act);
    el.innerHTML = icon(name);
    el.title = label;
    el.setAttribute('aria-label', label);
  }
  function paused(value: boolean) {
    if (value) clearInput();
    resume.hidden = !value;
    control('pause', value ? 'play' : 'pause', value ? '再開' : '一時停止');
    if (!value && !stage.hidden) canvas.focus({preventScroll: true});
  }
  function notice(text: string) {
    get('#stage-notice').textContent = text;
  }
  // Keep Enter and Space available to the game after mouse/touch toolbar use.
  // Buttons reached via Tab retain their native keyboard activation.
  stage.addEventListener('click', e => {
    if (e.detail && !stage.hidden && resume.hidden && !guide.open && e.target !== volume) {
      canvas.focus({preventScroll: true});
    }
  });
  button('back').onclick = () => actions.back();
  button('save').onclick = () => actions.save();
  resume.onclick = button('pause').onclick = () => actions.pause();
  let wasPlaying = false;
  function allowReset(value: boolean) { button('reset').disabled = !value; }
  button('reset').onclick = () => {
    wasPlaying = !!resume.hidden;
    if (wasPlaying) actions.pause();
    reset.showModal();
  };
  function cancelReset() {
    reset.close();
    if (wasPlaying && !document.hidden) actions.pause();
    else resume.focus({preventScroll: true});
  }
  get('#stage-reset button').onclick = cancelReset;
  reset.oncancel = e => { e.preventDefault(); cancelReset(); };
  get('#confirm-reset').onclick = () => {
    reset.close();
    actions.reset();
  };
  button('keys').onclick = () => {
    if (resume.hidden) actions.pause();
    guide.showModal();
  };
  guide.onclose = () => {
    if (!stage.hidden) resume.focus({preventScroll: true});
  };

  function changeVolume() {
    const audible = volume.valueAsNumber > 0;
    if (audible) previousVolume = volume.value;
    control('mute', audible ? 'mute' : 'silent', audible ? '消音' : '消音を解除');
    actions.volume(volume.valueAsNumber / 100);
  }
  control('mute', 'mute', '消音');
  volume.oninput = changeVolume;
  button('mute').onclick = () => {
    volume.value = volume.valueAsNumber ? '0' : previousVolume;
    changeVolume();
  };

  function fullscreenLabel() {
    const full = document.fullscreenElement === stage;
    control('expand', full ? 'shrink' : 'expand', full ? '全画面を終了' : '全画面');
  }
  fullscreenLabel();
  stage.onfullscreenchange = fullscreenLabel;
  button('expand').onclick = async () => {
    try {
      if (document.fullscreenElement === stage) await document.exitFullscreen();
      else await stage.requestFullscreen();
    } catch {
      const message = get('#stage-notice');
      if (message.textContent) return;
      const warning = 'この環境では全画面表示を利用できません。';
      notice(warning);
      window.setTimeout(() => { if (message.textContent === warning) notice(''); }, 3000);
    }
  };

  function show({target, kind}: Job) {
    gg = target === 'gg';
    const msx = target === 'msx';
    noC = gg || msx;
    const title = get('#playing');
    const machine = document.querySelector(`.machine input[value="${target}"] + svg`);
    const type = document.createElement('span');
    type.textContent = `${formats[kind]}ROM`;
    title.replaceChildren(machines[target], type);
    if (machine) title.prepend(machine.cloneNode(true));
    get('.abc').classList.toggle('gg', noC);
    get('[data-key="z"]').textContent = gg ? '1' : 'A';
    get('[data-key="x"]').textContent = gg ? '2' : 'B';
    get('[data-key="c"]').hidden = get('#guide-c').hidden = noC;
    // MSX2: the buttons press the MSX's SPACE, ESC and RETURN keys.
    get('#guide-buttons').textContent = gg ? '1・2 ボタン'
      : msx ? 'A・B ボタン（MSXのスペース・ESC）' : 'A・B・C ボタン';
    get('#guide-start').textContent = msx ? 'START（MSXのリターン）' : 'START';
    get('#reset-summary').textContent = kind === 'main'
      ? '同じROMを起動し直します。しおりは残りますが、保存していない進行は失われます。'
      : 'プレイリストを起動し直します。';
    const first = gg ? '1' : 'A';
    let help = `方向キーで選び、${first}で決定します。`;
    if (msx && kind === 'main') help += 'Bで取り消し、名前の入力はSTARTで確定します。';
    if (kind === 'playlist') help = gg
      ? '上下で選曲、左右でページ移動。1で再生、2で停止します。'
      : msx ? '上下で選曲、左右でページ移動。AまたはSTARTで再生、Bで停止します。'
      : '左右で前後の曲へ。Aで一時停止・再開、C長押しで早送り。Bで停止し、上下で選んでAで再生します。';
    get('#guide-summary').textContent = `${help} 画面をタップすると${first}ボタンを押せます。`;

    lastScroll = window.scrollY;
    origin = document.activeElement;
    document.body.classList.add('ingame');
    stage.hidden = false;
    window.scrollTo(0, 0);
    paused(false);
  }
  function hide() {
    if (stage.hidden) return;
    if (guide.open) guide.close();
    if (reset.open) reset.close();
    if (document.fullscreenElement === stage) void document.exitFullscreen().catch(() => {});
    clearInput();
    notice('');
    stage.hidden = true;
    document.body.classList.remove('ingame');
    window.scrollTo(0, lastScroll);
    if (origin instanceof HTMLElement) origin.focus({preventScroll: true});
  }
  return {canvas, show, hide, paused, input, notice, allowReset};
}
