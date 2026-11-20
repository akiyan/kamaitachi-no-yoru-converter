"""Build the standalone SFX WAV player HTML."""
from __future__ import annotations

import argparse
from pathlib import Path


HTML = r"""<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Kamaitachi SFX WAV Player</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f5f6f2;
      --panel: #ffffff;
      --ink: #202124;
      --muted: #626973;
      --line: #cfd6dd;
      --accent: #0b6f73;
      --accent-ink: #ffffff;
      --selected: #e2f2f0;
      --bgm: #9a5a00;
      --bgm-soft: #fff3d8;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      background: var(--bg);
      color: var(--ink);
      font: 15px/1.5 system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    main {
      width: min(980px, calc(100vw - 32px));
      margin: 24px auto;
      display: grid;
      grid-template-columns: minmax(360px, 1fr) 420px;
      gap: 18px;
    }
    .toolbar, .list, .detail {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
    }
    .toolbar {
      grid-column: 1 / -1;
      padding: 14px;
      display: flex;
      gap: 10px;
      align-items: center;
      flex-wrap: wrap;
    }
    h1 {
      margin: 0;
      font-size: 18px;
      font-weight: 650;
      line-height: 1.2;
      min-width: 250px;
    }
    input {
      min-width: 220px;
      flex: 1;
      height: 36px;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 0 10px;
      font: inherit;
    }
    button, a.button {
      height: 36px;
      border: 1px solid var(--accent);
      border-radius: 6px;
      background: var(--accent);
      color: var(--accent-ink);
      padding: 0 12px;
      font: inherit;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      text-decoration: none;
      white-space: nowrap;
    }
    button.secondary, a.button.secondary {
      background: #fff;
      color: var(--accent);
    }
    .segmented {
      display: inline-flex;
      gap: 4px;
      padding: 3px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #f8fafb;
    }
    .segmented button {
      height: 28px;
      border-color: transparent;
      background: transparent;
      color: var(--muted);
      padding: 0 10px;
    }
    .segmented button.active {
      border-color: var(--accent);
      background: var(--accent);
      color: var(--accent-ink);
    }
    .list {
      min-height: 70vh;
      max-height: calc(100vh - 110px);
      overflow: auto;
    }
    .row {
      width: 100%;
      min-height: 64px;
      border: 0;
      border-bottom: 1px solid #edf0f2;
      border-radius: 0;
      background: transparent;
      color: var(--ink);
      display: grid;
      grid-template-columns: 92px minmax(0, 1fr) 92px;
      gap: 8px;
      align-items: center;
      padding: 7px 10px;
      text-align: left;
    }
    .row:hover { background: #f8fafb; }
    .row.active { background: var(--selected); }
    .row strong {
      font-size: 14px;
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
      overflow: visible;
    }
    .row span, .meta { color: var(--muted); font-size: 12px; }
    .badge {
      display: inline-flex;
      align-items: center;
      height: 20px;
      border-radius: 4px;
      padding: 0 6px;
      background: #eef2f5;
      color: #49515a;
      font-size: 12px;
      font-weight: 650;
    }
    .badge.bgm {
      background: var(--bgm-soft);
      color: var(--bgm);
    }
    .detail {
      padding: 18px;
      display: grid;
      align-content: start;
      gap: 16px;
      min-width: 0;
    }
    .current {
      display: flex;
      justify-content: space-between;
      gap: 16px;
      align-items: flex-start;
      border-bottom: 1px solid var(--line);
      padding-bottom: 14px;
    }
    .current h2 {
      margin: 0 0 4px;
      font-size: 30px;
      line-height: 1.15;
      letter-spacing: 0;
    }
    .controls {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }
    .wave-thumb {
      width: 92px;
      height: 36px;
      border: 1px solid #dde3e8;
      border-radius: 4px;
      background: #fbfcfd;
    }
    .wave-panel {
      position: relative;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fbfcfd;
      overflow: hidden;
    }
    #waveDetail {
      display: block;
      width: 100%;
      height: 160px;
    }
    #playhead {
      position: absolute;
      top: 0;
      bottom: 0;
      width: 2px;
      background: #c8322e;
      transform: translateX(-1px);
      pointer-events: none;
    }
    .reverse-panel {
      display: grid;
      gap: 10px;
      border-top: 1px solid var(--line);
      padding-top: 14px;
    }
    audio {
      width: 100%;
      height: 44px;
    }
    dl {
      display: grid;
      grid-template-columns: 150px 1fr;
      gap: 8px 14px;
      margin: 0;
      font-size: 14px;
    }
    dt { color: var(--muted); }
    dd { margin: 0; overflow-wrap: anywhere; }
    .keys {
      color: var(--muted);
      font-size: 13px;
      max-width: 260px;
      text-align: right;
    }
    a[aria-disabled="true"] {
      pointer-events: none;
      opacity: 0.45;
    }
    @media (max-width: 800px) {
      main {
        width: min(100vw - 20px, 720px);
        grid-template-columns: 1fr;
        margin: 10px auto;
      }
      .toolbar { grid-column: auto; }
      .list { min-height: 260px; max-height: 42vh; }
      .row { grid-template-columns: 92px 1fr; }
      .wave-thumb { grid-column: 1 / -1; width: 100%; }
      .current { display: grid; }
      .current h2 { font-size: 24px; }
      .keys { text-align: left; max-width: none; }
      dl { grid-template-columns: 110px 1fr; }
    }
  </style>
</head>
<body>
  <main>
    <section class="toolbar">
      <h1>Kamaitachi SFX WAV Player</h1>
      <input id="filter" type="search" placeholder="ID / 16進 / 10進 / アドレス">
      <div id="idBaseControl" class="segmented" aria-label="ID表示"></div>
      <div id="modeControl" class="segmented" aria-label="再生レート"></div>
      <button id="prev" class="secondary" type="button">前</button>
      <button id="play" type="button">再生</button>
      <button id="next" class="secondary" type="button">次</button>
    </section>

    <nav id="list" class="list" aria-label="SFX list"></nav>

    <section class="detail">
      <div class="current">
        <div>
          <h2 id="title">SFX 000</h2>
          <div id="subtitle" class="meta"></div>
        </div>
        <div class="keys">←/→ 前後移動、Space 再生/停止、Enter 頭出し</div>
      </div>
      <audio id="audio" controls preload="auto"></audio>
      <div class="wave-panel">
        <canvas id="waveDetail" width="900" height="160"></canvas>
        <div id="playhead"></div>
      </div>
      <div class="controls">
        <button id="replay" type="button">頭から再生</button>
        <button id="openFile" class="secondary" type="button">WAVを開く</button>
        <a id="downloadFile" class="button secondary" href="#" download>WAVをダウンロード</a>
      </div>
      <div class="reverse-panel">
        <div class="controls">
          <button id="reverseGenerate" type="button">逆生成</button>
          <a id="reverseDownload" class="button secondary" href="#" download aria-disabled="true">逆WAVをダウンロード</a>
        </div>
        <audio id="reverseAudio" controls preload="metadata"></audio>
      </div>
      <dl>
        <dt>Scenario IDs</dt><dd id="idText"></dd>
        <dt>Internal ID</dt><dd id="internalId"></dd>
        <dt>WAV</dt><dd id="wavPath"></dd>
        <dt>Sequence</dt><dd id="seqAddr"></dd>
        <dt>Sequence bytes</dt><dd id="seqBytes"></dd>
        <dt>Sample rate</dt><dd id="sampleRate"></dd>
        <dt>Length</dt><dd id="duration"></dd>
        <dt>Playback lifetime</dt><dd id="playbackLifetime"></dd>
        <dt>BGM note</dt><dd id="bgmNote"></dd>
      </dl>
    </section>
  </main>

  <script src="./wav_manifest.js"></script>
  <script>
    const manifest = window.SFX_MANIFEST || [];
    const list = document.getElementById('list');
    const audio = document.getElementById('audio');
    const filter = document.getElementById('filter');
    const idBaseControl = document.getElementById('idBaseControl');
    const modeControl = document.getElementById('modeControl');
    const title = document.getElementById('title');
    const subtitle = document.getElementById('subtitle');
    const idText = document.getElementById('idText');
    const wavPath = document.getElementById('wavPath');
    const seqAddr = document.getElementById('seqAddr');
    const seqBytes = document.getElementById('seqBytes');
    const sampleRate = document.getElementById('sampleRate');
    const duration = document.getElementById('duration');
    const playbackLifetime = document.getElementById('playbackLifetime');
    const bgmNote = document.getElementById('bgmNote');
    const internalId = document.getElementById('internalId');
    const downloadFile = document.getElementById('downloadFile');
    const waveDetail = document.getElementById('waveDetail');
    const playhead = document.getElementById('playhead');
    const reverseGenerate = document.getElementById('reverseGenerate');
    const reverseAudio = document.getElementById('reverseAudio');
    const reverseDownload = document.getElementById('reverseDownload');
    let index = 0;
    let visible = manifest.slice();
    let reverseUrl = '';
    const modeOrder = ['13k3', 'original'];
    const modeStorageKey = 'kamaitachi-sfx-player-mode';
    const baseStorageKey = 'kamaitachi-sfx-player-id-base';
    let playbackMode = localStorage.getItem(modeStorageKey) || '13k3';
    let idBase = localStorage.getItem(baseStorageKey) || 'hex';

    if (!manifest[0]?.modes?.[playbackMode]) playbackMode = manifest[0]?.default_mode || '13k3';
    if (!['hex', 'decimal'].includes(idBase)) idBase = 'hex';

    function idHex(item) {
      return item.scenario_label || item.hex_label || Number(item.id).toString(16).toUpperCase().padStart(4, '0');
    }

    function idDec(item) {
      return item.decimal_label || String(item.scenario_id ?? item.id).padStart(3, '0');
    }

    function internalHex(item) {
      return item.internal_hex_label || Number(item.id).toString(16).toUpperCase().padStart(3, '0');
    }

    function internalDec(item) {
      return item.internal_decimal_label || String(item.id).padStart(3, '0');
    }

    function scenarioAliases(item) {
      const aliases = item.scenario_aliases?.length ? item.scenario_aliases : [idHex(item)];
      return [...new Set(aliases)];
    }

    function primaryName(item) {
      return idBase === 'decimal' ? `SFX ${idDec(item)}` : `SFX ${idHex(item)}`;
    }

    function secondaryId(item) {
      return idBase === 'decimal' ? `hex ${idHex(item)}` : `dec ${idDec(item)}`;
    }

    function modeFor(item) {
      return item.modes?.[playbackMode] || item.modes?.[item.default_mode] || { wav: item.wav, label: 'WAV', sample_rate: item.sample_rate };
    }

    function rateText(rate) {
      return rate ? `${(rate / 1000).toFixed(1)}kHz (${rate}Hz)` : '';
    }

    function secondsText(value) {
      return Number.isFinite(value) ? `${value.toFixed(3)}s` : '';
    }

    function renderIdBaseControl() {
      idBaseControl.innerHTML = '';
      for (const [key, label] of [['hex', '16進'], ['decimal', '10進']]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label;
        button.className = key === idBase ? 'active' : '';
        button.addEventListener('click', () => {
          if (idBase === key) return;
          idBase = key;
          localStorage.setItem(baseStorageKey, idBase);
          update(false);
        });
        idBaseControl.appendChild(button);
      }
    }

    function renderModes() {
      const first = manifest[0] || {};
      modeControl.innerHTML = '';
      for (const key of modeOrder) {
        const mode = first.modes?.[key];
        if (!mode) continue;
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = mode.label;
        button.className = key === playbackMode ? 'active' : '';
        button.addEventListener('click', () => {
          if (playbackMode === key) return;
          playbackMode = key;
          localStorage.setItem(modeStorageKey, playbackMode);
          update(false);
        });
        modeControl.appendChild(button);
      }
    }

    function renderList() {
      const q = filter.value.trim().toLowerCase();
      visible = manifest.filter(item => {
        const hay = [
          item.name, item.decimal_name, item.id, idHex(item), `0x${idHex(item)}`,
          idDec(item), internalHex(item), internalDec(item), ...(item.scenario_aliases || []),
          item.kind, item.annotation, item.sequence_lorom, item.wav,
          item.playback_lifetime?.description_ja, item.playback_lifetime?.classification
        ].join(' ').toLowerCase();
        return hay.includes(q);
      });
      list.innerHTML = '';
      for (const item of visible) {
        const row = document.createElement('button');
        row.type = 'button';
        row.className = 'row' + (manifest[index] === item ? ' active' : '');
        row.dataset.id = item.id;
        const aliasText = scenarioAliases(item).join(' / ');
        const life = item.playback_lifetime?.description_ja || '';
        row.innerHTML = `<strong>${primaryName(item)}</strong><span>scenario ${aliasText} / internal ${internalHex(item)} / ${life} / WAV ${secondsText(item.duration_seconds)}</span><canvas class="wave-thumb" width="92" height="36"></canvas>`;
        row.addEventListener('click', () => selectById(item.id, true));
        list.appendChild(row);
        drawWaveform(row.querySelector('canvas'), item.waveform?.thumb || [], -1);
      }
    }

    function current() {
      return manifest[index] || manifest[0];
    }

    function selectById(id, autoplay) {
      const nextIndex = manifest.findIndex(item => item.id === id);
      if (nextIndex >= 0) {
        index = nextIndex;
        update(autoplay);
      }
    }

    function step(delta) {
      if (!visible.length) return;
      const currentItem = current();
      let visibleIndex = visible.findIndex(item => item.id === currentItem.id);
      if (visibleIndex < 0) visibleIndex = 0;
      const item = visible[(visibleIndex + delta + visible.length) % visible.length];
      selectById(item.id, true);
    }

    function update(autoplay) {
      const item = current();
      const mode = modeFor(item);
      title.textContent = primaryName(item);
      subtitle.textContent = `${item.kind || 'SFX'} / ${secondaryId(item)}${item.annotation ? ' / ' + item.annotation : ''}`;
      audio.src = mode.wav;
      downloadFile.href = mode.wav;
      downloadFile.download = mode.wav.split('/').pop() || `sfx_${idHex(item)}.wav`;
      idText.textContent = scenarioAliases(item).join(' / ');
      internalId.textContent = `hex ${internalHex(item)} / decimal ${internalDec(item)}`;
      wavPath.textContent = mode.wav;
      seqAddr.textContent = item.sequence_lorom || '';
      seqBytes.textContent = item.sequence_bytes || '';
      sampleRate.textContent = rateText(mode.sample_rate);
      duration.textContent = secondsText(item.duration_seconds);
      playbackLifetime.textContent = item.playback_lifetime?.description_ja || '';
      bgmNote.textContent = item.bgm ? `loop ${secondsText(item.bgm.loop_seconds)} (${item.bgm.loop_ticks} ticks, tempo ${item.bgm.tempo})` : '';
      resetReverse();
      renderIdBaseControl();
      renderModes();
      drawWaveform(waveDetail, item.waveform?.detail || [], audio.duration ? audio.currentTime / audio.duration : 0);
      updatePlayhead();
      renderList();
      const active = list.querySelector('.row.active');
      if (active) active.scrollIntoView({ block: 'nearest' });
      if (autoplay) {
        audio.currentTime = 0;
        audio.play().catch(() => {});
      }
    }

    function drawWaveform(canvas, peaks, progress) {
      if (!canvas) return;
      const cssWidth = canvas.clientWidth || canvas.width;
      const cssHeight = canvas.clientHeight || canvas.height;
      const ratio = window.devicePixelRatio || 1;
      const width = Math.max(1, Math.round(cssWidth * ratio));
      const height = Math.max(1, Math.round(cssHeight * ratio));
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      const ctx = canvas.getContext('2d');
      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = '#fbfcfd';
      ctx.fillRect(0, 0, width, height);
      ctx.strokeStyle = '#d8e0e5';
      ctx.beginPath();
      ctx.moveTo(0, height / 2);
      ctx.lineTo(width, height / 2);
      ctx.stroke();
      const data = peaks.length ? peaks : [0];
      const barWidth = width / data.length;
      ctx.fillStyle = '#0b6f73';
      for (let i = 0; i < data.length; i++) {
        const amp = Math.max(1, (data[i] / 255) * (height * 0.46));
        const x = Math.floor(i * barWidth);
        const w = Math.max(1, Math.ceil(barWidth));
        ctx.fillRect(x, (height / 2) - amp, w, amp * 2);
      }
      if (progress >= 0) {
        const x = Math.max(0, Math.min(width, width * progress));
        ctx.fillStyle = '#c8322e';
        ctx.fillRect(x - ratio, 0, Math.max(1, 2 * ratio), height);
      }
    }

    function updatePlayhead() {
      const item = current();
      const dur = audio.duration || item.duration_seconds || 0;
      const progress = dur ? Math.max(0, Math.min(1, audio.currentTime / dur)) : 0;
      playhead.style.left = `${progress * 100}%`;
      drawWaveform(waveDetail, item.waveform?.detail || [], progress);
    }

    function resetReverse() {
      if (reverseUrl) URL.revokeObjectURL(reverseUrl);
      reverseUrl = '';
      reverseAudio.removeAttribute('src');
      reverseAudio.load();
      reverseDownload.href = '#';
      reverseDownload.setAttribute('aria-disabled', 'true');
      reverseGenerate.disabled = false;
      reverseGenerate.textContent = '逆生成';
    }

    function findChunk(view, name) {
      let offset = 12;
      while (offset + 8 <= view.byteLength) {
        const id = String.fromCharCode(view.getUint8(offset), view.getUint8(offset + 1), view.getUint8(offset + 2), view.getUint8(offset + 3));
        const size = view.getUint32(offset + 4, true);
        if (id === name) return { offset: offset + 8, size };
        offset += 8 + size + (size % 2);
      }
      return null;
    }

    async function generateReverse() {
      const item = current();
      const mode = modeFor(item);
      reverseGenerate.disabled = true;
      reverseGenerate.textContent = '生成中';
      try {
        const source = await fetch(mode.wav).then(response => response.arrayBuffer());
        const view = new DataView(source);
        const fmt = findChunk(view, 'fmt ');
        const data = findChunk(view, 'data');
        if (!fmt || !data) throw new Error('Unsupported WAV');
        const blockAlign = view.getUint16(fmt.offset + 12, true);
        const frameCount = Math.floor(data.size / blockAlign);
        const output = new Uint8Array(source.slice(0));
        const input = new Uint8Array(source, data.offset, frameCount * blockAlign);
        const reversed = new Uint8Array(output.buffer, data.offset, frameCount * blockAlign);
        for (let i = 0; i < frameCount; i++) {
          const src = (frameCount - 1 - i) * blockAlign;
          const dst = i * blockAlign;
          for (let b = 0; b < blockAlign; b++) reversed[dst + b] = input[src + b];
        }
        if (reverseUrl) URL.revokeObjectURL(reverseUrl);
        reverseUrl = URL.createObjectURL(new Blob([output], { type: 'audio/wav' }));
        const filename = `reverse_${mode.wav.split('/').pop() || `sfx_${idHex(item)}.wav`}`;
        reverseAudio.src = reverseUrl;
        reverseDownload.href = reverseUrl;
        reverseDownload.download = filename;
        reverseDownload.setAttribute('aria-disabled', 'false');
        reverseAudio.play().catch(() => {});
      } finally {
        reverseGenerate.disabled = false;
        reverseGenerate.textContent = '逆生成';
      }
    }

    document.getElementById('prev').addEventListener('click', () => step(-1));
    document.getElementById('next').addEventListener('click', () => step(1));
    document.getElementById('play').addEventListener('click', () => audio.play());
    document.getElementById('replay').addEventListener('click', () => {
      audio.currentTime = 0;
      audio.play();
    });
    document.getElementById('openFile').addEventListener('click', () => {
      window.open(modeFor(current()).wav, '_blank');
    });
    reverseGenerate.addEventListener('click', generateReverse);
    audio.addEventListener('timeupdate', updatePlayhead);
    audio.addEventListener('loadedmetadata', updatePlayhead);
    audio.addEventListener('seeked', updatePlayhead);
    window.addEventListener('resize', () => {
      renderList();
      updatePlayhead();
    });
    filter.addEventListener('input', renderList);
    window.addEventListener('keydown', event => {
      if (['INPUT', 'BUTTON', 'A'].includes(event.target.tagName)) return;
      if (event.key === 'ArrowRight') { event.preventDefault(); step(1); }
      if (event.key === 'ArrowLeft') { event.preventDefault(); step(-1); }
      if (event.key === ' ') {
        event.preventDefault();
        if (audio.paused) audio.play(); else audio.pause();
      }
      if (event.key === 'Enter') {
        event.preventDefault();
        audio.currentTime = 0;
        audio.play();
      }
    });

    update(false);
  </script>
</body>
</html>
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", type=Path, default=Path("out/audio/sfx_wav_player.html"))
    ap.add_argument("--also-player-html", action="store_true")
    args = ap.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(HTML, encoding="utf-8")
    if args.also_player_html:
        (args.output.parent / "player.html").write_text(HTML, encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
