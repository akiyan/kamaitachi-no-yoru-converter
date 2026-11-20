import Phaser from "phaser";
import { PLAYER_DATA } from "../.generated/scenario-data.js";

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const hex = (value, width = 2) => `$${Number(value).toString(16).toUpperCase().padStart(width, "0")}`;

class StageScene extends Phaser.Scene {
  constructor() { super("stage"); }

  preload() {
    Object.entries(PLAYER_DATA.assets.backgrounds).forEach(([id, row]) => this.load.image(`bg-${id}`, row.dataUri || row.path));
    Object.entries(PLAYER_DATA.assets.silhouettes).forEach(([id, row]) => this.load.image(`silh-${id}`, row.dataUri || row.path));
  }

  create() {
    this.background = null;
    this.silhouettes = new Map();
    this.flash = this.add.rectangle(0, 0, 10, 10, 0xffffff, 0).setOrigin(0).setDepth(50);
    this.cameras.main.setBackgroundColor("#020506");
    this.scale.on("resize", () => this.layout());
    this.layout();
    window.dispatchEvent(new Event("kamai-stage-ready"));
  }

  layout() {
    if (!this.sys.isActive()) return;
    const width = this.scale.width;
    const height = this.scale.height;
    this.flash.setSize(width, height);
    const scale = Math.min(width / 256, height / 224);
    const x = (width - 256 * scale) / 2;
    const y = (height - 224 * scale) / 2;
    if (this.background) this.background.setOrigin(0).setPosition(x, y).setScale(scale);
    this.silhouettes.forEach((sprite) => sprite.setOrigin(0).setPosition(x, y).setScale(scale));
  }

  setBackground(id, instant = false) {
    const key = String(id);
    if (!PLAYER_DATA.assets.backgrounds[key]) return;
    const next = this.add.image(0, 0, `bg-${key}`).setDepth(0).setAlpha(instant ? 1 : 0);
    const previous = this.background;
    this.background = next;
    this.layout();
    if (instant) {
      previous?.destroy();
    } else {
      this.tweens.add({ targets: next, alpha: 1, duration: 720, ease: "Sine.easeInOut" });
      if (previous) this.tweens.add({ targets: previous, alpha: 0, duration: 720, onComplete: () => previous.destroy() });
    }
  }

  loadGfx(id) {
    const key = String(id);
    if (!PLAYER_DATA.assets.silhouettes[key] || this.silhouettes.has(key)) return;
    const sprite = this.add.image(0, 0, `silh-${key}`).setDepth(10 + this.silhouettes.size).setAlpha(0);
    sprite.setBlendMode(Phaser.BlendModes.MULTIPLY);
    this.silhouettes.set(key, sprite);
    this.layout();
    this.tweens.add({ targets: sprite, alpha: .88, duration: 260 });
  }

  freeGfx(id) {
    const key = String(id);
    const sprite = this.silhouettes.get(key);
    if (!sprite) return;
    this.silhouettes.delete(key);
    this.tweens.add({ targets: sprite, alpha: 0, duration: 180, onComplete: () => sprite.destroy() });
  }

  clearGfx() {
    this.silhouettes.forEach((sprite) => sprite.destroy());
    this.silhouettes.clear();
  }

  restore(bg, gfx) {
    if (bg !== null) this.setBackground(bg, true);
    else if (this.background) { this.background.destroy(); this.background = null; }
    this.silhouettes.forEach((sprite) => sprite.destroy());
    this.silhouettes.clear();
    gfx.forEach((id) => this.loadGfx(id));
  }

  effect(name) {
    if (name.includes("FLASH") || name.includes("PAL_MORPH")) {
      this.flash.setFillStyle(name.includes("RED") ? 0xff443f : 0xffffff).setAlpha(.75);
      this.tweens.add({ targets: this.flash, alpha: 0, duration: 420 });
    }
  }
}

class AudioBus {
  constructor() {
    this.active = new Map();
    this.sfx = [];
    this.volume = .72;
    this.muted = false;
  }

  play(id) {
    const row = PLAYER_DATA.assets.audio[String(id)];
    if (!row) return;
    if (row.playbackClass === "sustained") {
      const continuing = this.findActiveSequence(row.sequenceId);
      if (continuing) return continuing;
    }
    const audio = new Audio(row.path);
    audio.preload = "auto";
    audio.volume = this.muted ? 0 : this.volume;
    if (row.playbackClass === "sustained") {
      audio.loop = true;
      this.active.set(String(id), audio);
    } else {
      this.sfx.push(audio);
      audio.addEventListener("ended", () => { this.sfx = this.sfx.filter((item) => item !== audio); });
    }
    audio.play().catch(() => {});
    return audio;
  }

  findActiveSequence(sequenceId) {
    for (const [logicalId, audio] of this.active.entries()) {
      const activeRow = PLAYER_DATA.assets.audio[logicalId];
      if (activeRow?.sequenceId === sequenceId && !audio.paused && !audio.ended) return audio;
    }
    return null;
  }

  stop(id) {
    const key = String(id);
    const audio = this.active.get(key);
    if (audio) { audio.pause(); this.active.delete(key); }
  }

  fade(id, fadeIn, rawStep) {
    const key = String(id);
    const row = PLAYER_DATA.assets.audio[key];
    if (!row) return;
    let audio = this.active.get(key);
    if (fadeIn && !audio) {
      audio = new Audio(row.path); audio.loop = row.playbackClass === "sustained"; audio.volume = 0;
      this.active.set(key, audio); audio.play().catch(() => {});
    }
    if (!audio) return;
    const target = fadeIn ? (this.muted ? 0 : this.volume) : 0;
    const start = audio.volume;
    const duration = Math.max(350, Number(rawStep || 16) * 22);
    const began = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - began) / duration);
      audio.volume = Math.max(0, Math.min(1, start + (target - start) * t));
      if (t < 1) requestAnimationFrame(tick);
      else if (!fadeIn) this.stop(id);
    };
    requestAnimationFrame(tick);
  }

  setVolume(value) {
    this.volume = Number(value);
    [...this.active.values(), ...this.sfx].forEach((audio) => { audio.volume = this.muted ? 0 : this.volume; });
  }

  toggleMute(force) {
    this.muted = force ?? !this.muted;
    this.setVolume(this.volume);
    return this.muted;
  }

  stopAll() {
    [...this.active.values(), ...this.sfx].forEach((audio) => audio.pause());
    this.active.clear(); this.sfx = [];
  }
}

class ScenarioPlayer {
  constructor(stage) {
    this.stage = stage;
    this.audio = new AudioBus();
    this.nodes = PLAYER_DATA.nodes;
    this.speed = 4;
    this.auto = false;
    this.runToken = 0;
    this.history = [];
    this.log = [];
    this.resetState();
    this.bindUi();
    this.renderAllState();
  }

  resetState() {
    this.nodeId = PLAYER_DATA.startNode;
    this.eventIndex = 0;
    this.pageText = "";
    this.waiting = true;
    this.waitMode = "page";
    this.waitReason = "START";
    // Scenario prepass locals: $04 suppresses punctuation synthesis and $06
    // tracks the two Japanese quote types as independent bits.
    this.punctuationPrepassSuppressed = false;
    this.quoteFlags = 0;
    this.punctuationExpansion = "—";
    this.suppressTextUntilClear = false;
    this.typing = false;
    this.skipTyping = false;
    this.ended = false;
    this.routeHistory = ["opening"];
    this.state = { bg: null, bgFile: "—", gfx: [], pendingGfx: null, bgm: null, bgmSeq: "—", sfx: null, sfxSeq: "—", selector: null, present: null };
  }

  bindUi() {
    const advance = () => this.advance();
    $("#text-window").addEventListener("click", advance);
    $("#text-window").addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") advance(); });
    $("#next-button").addEventListener("click", advance);
    $("#restart-button").addEventListener("click", () => this.restart());
    $("#end-restart").addEventListener("click", () => this.restart());
    $("#back-button").addEventListener("click", () => this.goBack());
    $("#auto-toggle").addEventListener("change", (e) => { this.auto = e.target.checked; if (this.auto && this.waiting) this.scheduleAuto(); });
    $("#speed-select").addEventListener("change", (e) => { this.speed = Number(e.target.value); });
    $("#volume").addEventListener("input", (e) => this.audio.setVolume(e.target.value));
    $("#mute-button").addEventListener("click", () => this.setMuted(this.audio.toggleMute()));
    $("#clear-log").addEventListener("click", () => { this.log = []; this.renderLog(); });
    $$(".tab").forEach((tab) => tab.addEventListener("click", () => this.selectTab(tab.dataset.tab)));
  }

  begin(muted) {
    this.audio.toggleMute(muted);
    this.setMuted(muted);
    $("#start-gate").classList.add("hidden");
    this.waiting = false;
    this.process();
  }

  advance() {
    if ($("#start-gate") && !$("#start-gate").classList.contains("hidden")) return;
    if (this.ended) return;
    if (this.typing) { this.skipTyping = true; return; }
    if (!this.waiting) return;
    if (!$("#choice-panel").classList.contains("hidden")) return;
    this.waiting = false;
    if (this.waitMode === "page") this.pageText = "";
    this.waitMode = null;
    this.waitReason = "—";
    this.renderText();
    this.renderAllState();
    $("#advance-indicator").classList.remove("ready");
    this.process();
  }

  async process() {
    const token = ++this.runToken;
    $("#scan-pulse").classList.add("live");
    while (!this.waiting && !this.ended && token === this.runToken) {
      const node = this.nodes[this.nodeId];
      if (!node) return this.finish();
      this.activateRoute(this.nodeId);
      if (this.eventIndex >= node.events.length) {
        if (PLAYER_DATA.endNodes.includes(this.nodeId)) return this.finish();
        const next = PLAYER_DATA.flow[this.nodeId];
        if (!next) return this.finish();
        this.nodeId = next;
        this.eventIndex = 0;
        continue;
      }
      const event = node.events[this.eventIndex++];
      this.scan(event, node);
      this.addLog(event);
      if (event.op === "text") await this.typeText(event.text, token);
      else if (event.op === "control") {
        const waitMode = await this.applyControl(event);
        if (waitMode) { this.pauseForInput(waitMode, event); break; }
      } else if (event.op === "choice") {
        if (PLAYER_DATA.endNodes.includes(this.nodeId)) return this.finish();
        this.showChoice(event); break;
      }
      if (this.speed < 999 && event.op !== "text") await wait(Math.max(8, 55 / this.speed));
    }
    if (token === this.runToken) $("#scan-pulse").classList.remove("live");
  }

  async typeText(text, token) {
    if (this.suppressTextUntilClear) return;
    this.typing = true;
    for (const char of text) {
      if (token !== this.runToken) break;
      this.pageText += char;
      this.renderText();
      if (!this.skipTyping && this.speed < 999) await wait(Math.max(2, 28 / this.speed));
    }
    this.typing = false;
    this.skipTyping = false;
  }

  async applyControl(event) {
    const values = event.arguments.filter((arg) => arg.type === "value").map((arg) => arg.value);
    const id = values.at(-1);
    const token = event.token;
    if (token === 0x1024) {
      this.suppressTextUntilClear = true;
      this.waitReason = "TEXT SKIP / $1024→$1025";
    }
    const textVisible = !this.suppressTextUntilClear;
    if (textVisible && (token === 0x1002 || token === 0x1003)) {
      // Both descriptors use byte0=$0D -> prepass handler $0099FD.
      this.punctuationPrepassSuppressed = true;
    }
    if (textVisible && PLAYER_DATA.visibleControls[String(token)]) {
      this.pageText += PLAYER_DATA.visibleControls[String(token)];
      this.renderText();
    }
    let inputWait = null;
    if (textVisible && token >= 0x1058 && token <= 0x1061) {
      const glyphs = {
        0x1058: "。", 0x1059: "」", 0x105a: "』", 0x105b: "、",
        0x105c: "！", 0x105d: "？", 0x105e: "！", 0x105f: "？",
        0x1060: "「", 0x1061: "『",
      };
      const suppressed = this.punctuationPrepassSuppressed;
      const synthesized = [];

      // Closing handlers clear their bit before testing $06; opening handlers
      // set it before later punctuation is examined.
      if (token === 0x1059) this.quoteFlags &= ~0x01;
      if (token === 0x105a) this.quoteFlags &= ~0x02;
      if (token === 0x1060) this.quoteFlags |= 0x01;
      if (token === 0x1061) this.quoteFlags |= 0x02;

      this.pageText += glyphs[token];
      this.renderText();

      if (!suppressed) {
        if (token === 0x1058) {
          // $0099B0 gates newline on $06, while $0099D4 gates input only on $04.
          if (this.quoteFlags === 0) {
            this.appendNewline();
            synthesized.push("$100E");
          }
          inputWait = "input";
          synthesized.push("$100D");
        } else if ([0x1059, 0x105c, 0x105d].includes(token) && this.quoteFlags === 0) {
          this.appendNewline();
          synthesized.push("$100E", "$100D");
          inputWait = "input";
        } else if (token === 0x105a && this.quoteFlags === 0) {
          synthesized.push("$100D");
          inputWait = "input";
        } else if (token === 0x105b) {
          synthesized.push("$1001($0000)");
        }
      }
      this.punctuationExpansion = `${hex(token, 4)} → glyph${synthesized.length ? ` + ${synthesized.join(" + ")}` : " only"}${suppressed ? " ($04 suppressed)" : ""}`;

      // $105E/$105F are the only punctuation handlers that do not clear $04.
      if (token !== 0x105e && token !== 0x105f) this.punctuationPrepassSuppressed = false;
    } else if (token === 0x1000) {
      await this.syncDelay(values[0] || 0);
    } else if (textVisible && token === 0x100d) {
      inputWait = "input";
    } else if (textVisible && token === 0x100e) {
      this.appendNewline();
    } else if (token === 0x1025 && this.suppressTextUntilClear) {
      this.suppressTextUntilClear = false;
      this.waitReason = "—";
    } else if (token === 0x1025 && this.pageText.trim()) {
      inputWait = "page";
    }
    if (inputWait === "input") {
      const nextEvent = this.nodes[this.nodeId]?.events[this.eventIndex];
      if (nextEvent?.op === "control" && nextEvent.token === 0x1025) {
        // The synthesized $100D and immediately following raw CLEAR form one
        // page-end interaction. Advance clears the text, then $1025 falls
        // through without creating a second input stop.
        inputWait = "page";
      }
    }
    if (token === 0x1028 || token === 0x102a) {
      // The ROM stages the next scene's graphics between a parameterized transition and BGTRANS.
      this.state.pendingGfx = [];
    } else if (token === 0x1027 || token === 0x1029) {
      const nextGfx = this.state.pendingGfx || [];
      this.state.gfx = [];
      this.stage.clearGfx();
      this.state.bg = id; this.state.bgFile = PLAYER_DATA.assets.backgrounds[String(id)]?.path ?? "missing";
      this.stage.setBackground(id); $("#stage-caption").textContent = `BG ${hex(id)} · ${this.state.bgFile}`;
      this.state.pendingGfx = null;
      nextGfx.forEach((gfxId) => this.loadGfx(gfxId));
    } else if ([0x1031, 0x1032, 0x1033].includes(token)) {
      const page = token - 0x1031; this.loadGfx(id + page * 0x100);
    } else if ([0x102b, 0x102d, 0x102f].includes(token)) {
      const page = (token - 0x102b) / 2; this.loadGfx(id + page * 0x100);
    } else if ([0x1034, 0x1035, 0x1036].includes(token)) {
      const page = token - 0x1034; this.freeGfx(id + page * 0x100);
    } else if ([0x102c, 0x102e, 0x1030].includes(token)) {
      const page = (token - 0x102c) / 2; this.freeGfx(id + page * 0x100);
    } else if (token === 0x1041 || token === 0x1045) {
      this.audio.play(id); this.updateSoundState(id);
    } else if (token === 0x1042) {
      this.audio.stop(id); if (this.state.bgm === id) this.state.bgm = null;
    } else if (token === 0x1043) {
      this.audio.fade(id, true, values[0]); this.updateSoundState(id);
    } else if (token === 0x1044) {
      this.audio.fade(id, false, values[0]);
    } else if (token === 0x1040) {
      this.state.selector = id;
    } else if (token === 0x103a || event.name.startsWith("PRESENT_")) {
      this.state.present = event.name; this.stage.effect(event.name);
    } else if ([0x103c, 0x103d, 0x103e, 0x103f].includes(token)) {
      this.state.present = event.name; this.stage.effect(event.name);
    }
    this.renderAllState();
    return inputWait;
  }

  appendNewline() {
    if (!this.pageText.endsWith("\n")) this.pageText += "\n";
    this.renderText();
  }

  async syncDelay(rawUnits) {
    if (!rawUnits || this.speed >= 999) return;
    const frames = rawUnits * 10;
    this.waitReason = `SYNC / $1000 ${hex(rawUnits, 4)} · ${frames} frames`;
    this.renderAllState();
    await wait((frames * 1000 / 60) / Math.sqrt(this.speed));
    this.waitReason = "—";
    this.renderAllState();
  }

  loadGfx(id) {
    if (this.state.pendingGfx !== null) {
      if (!this.state.pendingGfx.includes(id)) this.state.pendingGfx.push(id);
      return;
    }
    if (!this.state.gfx.includes(id)) this.state.gfx.push(id);
    this.stage.loadGfx(id);
  }

  freeGfx(id) {
    if (this.state.pendingGfx !== null) {
      this.state.pendingGfx = this.state.pendingGfx.filter((item) => item !== id);
    }
    this.state.gfx = this.state.gfx.filter((item) => item !== id);
    this.stage.freeGfx(id);
  }

  updateSoundState(id) {
    const row = PLAYER_DATA.assets.audio[String(id)];
    if (!row) return;
    if (row.playbackClass === "sustained") {
      const loop = row.loop ? `${row.loop.mode} ${row.loop.endSeconds.toFixed(2)}s` : "whole-file loop";
      this.state.bgm = id; this.state.bgmSeq = `${hex(row.sequenceId)} · ${row.playbackClass} · ${loop}`;
    } else {
      this.state.sfx = id; this.state.sfxSeq = `${hex(row.sequenceId)} · ${row.playbackClass}`;
    }
  }

  pauseForInput(mode, event) {
    this.waiting = true;
    this.waitMode = mode;
    let source = hex(event.token, 4);
    if ([0x1058, 0x1059, 0x105c, 0x105d].includes(event.token)) {
      const includesNewline = event.token !== 0x1058 || this.quoteFlags === 0;
      source = `${includesNewline ? "$100E + " : ""}$100D synthesized by ${hex(event.token, 4)}`;
    } else if (event.token === 0x105a) {
      source = `$100D synthesized by ${hex(event.token, 4)}`;
    }
    this.waitReason = `${mode === "page" ? "PAGE INPUT" : "INPUT"} / ${source}`;
    $("#advance-indicator").textContent = mode === "page" ? "NEXT PAGE" : "NEXT";
    $("#advance-indicator").classList.add("ready");
    this.renderAllState();
    this.saveSnapshot();
    if (this.auto) this.scheduleAuto();
  }

  scheduleAuto() {
    const token = this.runToken;
    setTimeout(() => { if (this.auto && this.waiting && token === this.runToken && $("#choice-panel").classList.contains("hidden")) this.advance(); }, 1350);
  }

  showChoice(event) {
    this.waiting = true;
    this.waitMode = "choice";
    this.waitReason = "CHOICE INPUT";
    const config = PLAYER_DATA.choices[this.nodeId];
    const panel = $("#choice-panel");
    panel.innerHTML = "";
    event.options.forEach((option) => {
      const spec = config.options[String(option.optionIndex)];
      const button = document.createElement("button");
      button.className = "choice-button";
      button.disabled = spec.disabled;
      button.innerHTML = `<span class="choice-index">${String.fromCharCode(65 + option.optionIndex)}</span><b>${spec.label}</b><code class="choice-target">${option.targetCursor}</code>${spec.note ? `<span class="choice-note">${spec.note}</span>` : ""}`;
      button.addEventListener("click", () => this.choose(spec.target, spec.route));
      panel.append(button);
    });
    panel.classList.remove("hidden");
    this.renderAllState();
    this.saveSnapshot();
  }

  choose(target, route) {
    $("#choice-panel").classList.add("hidden");
    this.routeHistory.push(route);
    this.nodeId = target;
    this.eventIndex = 0;
    this.pageText = "";
    this.waitMode = null;
    this.waitReason = "—";
    this.suppressTextUntilClear = false;
    this.renderText();
    this.waiting = false;
    this.process();
  }

  saveSnapshot() {
    const snapshot = {
      nodeId: this.nodeId, eventIndex: this.eventIndex, pageText: this.pageText,
      waitMode: this.waitMode, waitReason: this.waitReason,
      punctuationPrepassSuppressed: this.punctuationPrepassSuppressed,
      quoteFlags: this.quoteFlags,
      punctuationExpansion: this.punctuationExpansion,
      suppressTextUntilClear: this.suppressTextUntilClear,
      state: JSON.parse(JSON.stringify(this.state)), routeHistory: [...this.routeHistory],
    };
    const previous = this.history.at(-1);
    if (!previous || previous.nodeId !== snapshot.nodeId || previous.eventIndex !== snapshot.eventIndex) this.history.push(snapshot);
    if (this.history.length > 80) this.history.shift();
  }

  goBack() {
    if (this.history.length < 2) return;
    this.runToken++;
    this.history.pop();
    const snapshot = this.history.at(-1);
    Object.assign(this, { nodeId: snapshot.nodeId, eventIndex: snapshot.eventIndex, pageText: snapshot.pageText,
      waitMode: snapshot.waitMode, waitReason: snapshot.waitReason,
      punctuationPrepassSuppressed: snapshot.punctuationPrepassSuppressed,
      quoteFlags: snapshot.quoteFlags,
      punctuationExpansion: snapshot.punctuationExpansion,
      suppressTextUntilClear: snapshot.suppressTextUntilClear,
      state: JSON.parse(JSON.stringify(snapshot.state)),
      routeHistory: [...snapshot.routeHistory], waiting: true, typing: false, ended: false });
    this.audio.stopAll();
    this.stage.restore(this.state.bg, this.state.gfx);
    if (this.state.bgm !== null) this.audio.play(this.state.bgm);
    $("#end-card").classList.add("hidden");
    $("#choice-panel").classList.add("hidden");
    $("#advance-indicator").textContent = this.waitMode === "page" ? "NEXT PAGE" : "NEXT";
    $("#advance-indicator").classList.add("ready");
    this.renderText(); this.renderAllState(); this.activateRoute(this.nodeId);
    const previousEvent = this.nodes[this.nodeId]?.events[this.eventIndex - 1];
    if (previousEvent?.op === "choice") this.showChoice(previousEvent);
  }

  restart() {
    this.runToken++;
    this.audio.stopAll();
    this.history = [];
    this.resetState();
    this.stage.restore(null, []);
    $("#end-card").classList.add("hidden");
    $("#choice-panel").classList.add("hidden");
    $("#advance-indicator").classList.remove("ready");
    this.renderText(); this.renderAllState(); this.resetRouteMap();
    this.waiting = false; this.process();
  }

  finish() {
    this.ended = true; this.waiting = true;
    $("#end-card").classList.remove("hidden");
    this.activateRoute("dinner");
    $("#progress-fill").style.width = "100%"; $("#progress-value").textContent = "100%";
  }

  scan(event, node) {
    const args = event.arguments?.map((arg) => arg.type === "value" ? hex(arg.value, 4) : arg.targetCursor).join(" ") || "—";
    $("#scan-node").textContent = node.id;
    $("#scan-node-cursor").textContent = `${node.readyCursor} / bitbuf ${node.bitBuffer}`;
    $("#scan-event").textContent = `${this.eventIndex - 1} / ${node.events.length - 1}`;
    $("#scan-source").textContent = event.sourceCursor || "—";
    $("#scan-op").textContent = event.token !== undefined ? `${event.op.toUpperCase()} / ${hex(event.token, 4)} ${event.name || ""}` : event.op.toUpperCase();
    $("#scan-args").textContent = args;
    $("#scan-text").textContent = event.text || "—";
    $("#page-meta").textContent = `${event.sourceCursor || node.readyCursor} · node ${node.id} · event ${this.eventIndex - 1}`;
    const progress = Math.min(99, Math.round((PLAYER_DATA.nodeOffsets[this.nodeId] + this.eventIndex) / PLAYER_DATA.totalEvents * 100));
    $("#progress-fill").style.width = `${progress}%`; $("#progress-value").textContent = `${progress}%`;
  }

  addLog(event) {
    const label = event.op === "text" ? `TEXT “${event.text.slice(0, 42)}”` : `${event.name || event.op} ${(event.arguments || []).map((a) => a.type === "value" ? hex(a.value, 4) : a.targetCursor).join(" ")}`;
    this.log.unshift({ cursor: event.sourceCursor || "—", label });
    this.log = this.log.slice(0, 160);
    this.renderLog();
  }

  renderLog() {
    $("#event-log").innerHTML = this.log.map((row) => `<li><code>${row.cursor}</code><span>${escapeHtml(row.label)}</span></li>`).join("");
  }

  renderText() {
    const story = $("#story-text");
    story.textContent = this.pageText;
    story.scrollTop = story.scrollHeight;
  }

  renderAllState() {
    const bg = this.state.bg;
    $("#state-bg").textContent = bg === null ? "—" : hex(bg);
    $("#state-bg-file").textContent = this.state.bgFile;
    $("#state-bgm").textContent = this.state.bgm === null ? "—" : hex(this.state.bgm);
    $("#state-bgm-seq").textContent = this.state.bgmSeq;
    $("#state-sfx").textContent = this.state.sfx === null ? "—" : hex(this.state.sfx);
    $("#state-sfx-seq").textContent = this.state.sfxSeq;
    const pendingGfx = this.state.pendingGfx || [];
    $("#state-gfx").textContent = this.state.gfx.length ? this.state.gfx.map((id) => hex(id, 3)).join(" ") : "—";
    $("#state-gfx-file").textContent = this.state.gfx.map((id) => PLAYER_DATA.assets.silhouettes[String(id)]?.path || "missing").join(" · ") || (pendingGfx.length ? `pending ${pendingGfx.map((id) => hex(id, 3)).join(" ")}` : "—");
    $("#state-selector").textContent = this.state.selector === null ? "—" : hex(this.state.selector);
    $("#state-present").textContent = this.state.present || "—";
    $("#state-wait").textContent = this.waitReason || "—";
    $("#state-punct").textContent = `$04=${this.punctuationPrepassSuppressed ? "FF" : "00"} $06=${hex(this.quoteFlags, 2).slice(1)}`;
    $("#state-punct-detail").textContent = this.punctuationExpansion;
    const rows = [];
    if (bg !== null) rows.push(["BG", `${hex(bg)} · ${this.state.bgFile}`]);
    this.state.gfx.forEach((id) => rows.push(["OAM", `${hex(id, 3)} · ${PLAYER_DATA.assets.silhouettes[String(id)]?.path || "missing"}`]));
    if (this.state.bgm !== null) rows.push(["BGM", `${hex(this.state.bgm)} · ${this.state.bgmSeq}`]);
    if (this.state.sfx !== null) rows.push(["SFX", `${hex(this.state.sfx)} · ${this.state.sfxSeq}`]);
    $("#asset-list").innerHTML = rows.length ? rows.map(([type, value]) => `<div class="asset-row"><b>${type}</b><code>${value}</code></div>`).join("") : '<div class="asset-row"><b>EMPTY</b><code>resource commandsを待っています</code></div>';
    $("#route-history").textContent = this.routeHistory.join(" → ");
  }

  activateRoute(nodeId) {
    let route = "opening";
    if (nodeId === "dinner" || PLAYER_DATA.endNodes.includes(nodeId)) route = "dinner";
    else if (nodeId === PLAYER_DATA.convergenceNode) route = "converged";
    else if (nodeId.startsWith("n_06_81e4")) route = "pension";
    else if (nodeId.startsWith("n_06_84a2")) route = "lounge";
    else if (["n_08_a51a_04e5", "n_08_a736_003a"].includes(nodeId)) route = "room";
    else if (PLAYER_DATA.nodeOffsets[nodeId] >= PLAYER_DATA.nodeOffsets["n_06_8506_0003"]) route = "lounge-talk";
    $$("[data-route-node]").forEach((node) => {
      node.classList.toggle("active", node.dataset.routeNode === route);
      if (this.routeHistory.includes(node.dataset.routeNode)) node.classList.add("visited");
    });
    $("#status-route").textContent = `MAIN / ${route.toUpperCase()}`;
  }

  resetRouteMap() { $$("[data-route-node]").forEach((node) => node.classList.remove("active", "visited")); this.activateRoute(this.nodeId); }
  setMuted(muted) { $("#mute-button").textContent = muted ? "🔇 Muted" : "🔊 Audio"; $("#status-audio").textContent = muted ? "AUDIO MUTED" : "AUDIO LIVE"; }
  selectTab(name) { $$(".tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.tab === name)); $$(".tab-panel").forEach((panel) => panel.classList.toggle("active", panel.id === `tab-${name}`)); }
}

function escapeHtml(value) {
  return value.replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}

let stageScene;
const game = new Phaser.Game({
  type: Phaser.AUTO,
  parent: "phaser-stage",
  width: 1024,
  height: 640,
  transparent: false,
  scene: StageScene,
  scale: { mode: Phaser.Scale.RESIZE, autoCenter: Phaser.Scale.CENTER_BOTH },
  render: { antialias: true, pixelArt: false },
});

window.addEventListener("kamai-stage-ready", () => {
  stageScene = game.scene.getScene("stage");
  const player = new ScenarioPlayer(stageScene);
  $("#start-button").addEventListener("click", () => player.begin(false));
  $("#start-muted-button").addEventListener("click", () => player.begin(true));
});
