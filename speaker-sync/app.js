/* SpeakerSync — движок воспроизведения на N выходов и интерфейс. Математика — в core.js. */
(function () {
  'use strict';
  const S = window.SyncCore;
  const $ = (sel, el) => (el || document).querySelector(sel);
  const STORE = 'speakersync.v1';
  const CAL_REPEATS = 3;
  const MIN_PLAY_AHEAD = 0.7;          // запас перед стартом, сек

  const state = {
    voices: [],
    mode: 'files',                      // files | live | click
    files: [],                          // {name, buffer}
    cur: -1,
    buffer: null,
    playing: false,
    masterPos: 0,                       // позиция трека (сек) в момент perf0
    perf0: 0,                           // момент страницы (сек), когда masterPos «прозвучит»
    live: null,                         // {stream}
    master: 0.8,
    micId: '',
    devices: { out: [], in: [] },
    calBusy: false,
    last: null,                         // результат последней калибровки
  };

  /* ---------------- утилиты ---------------- */

  const nowSec = () => performance.now() / 1000;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const fmt = (t) => { t = Math.max(0, Math.floor(t || 0)); return Math.floor(t / 60) + ':' + String(t % 60).padStart(2, '0'); };
  const ms1 = (sec) => (sec * 1000).toFixed(1).replace('-0.0', '0.0');

  let toastTimer;
  function toast(msg, long) {
    const el = $('#toast'); el.textContent = msg; el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, long ? 7000 : 3500);
  }

  function save() {
    try {
      localStorage.setItem(STORE, JSON.stringify({
        master: state.master, micId: state.micId, mode: state.mode,
        voices: state.voices.map((v) => ({
          id: v.id, name: v.name, deviceId: v.deviceId, label: v.label,
          delayMs: v.delayMs, gain: v.gain, chan: v.chan,
        })),
      }));
    } catch (e) { /* приватный режим — не страшно */ }
  }
  function load() {
    try {
      const d = JSON.parse(localStorage.getItem(STORE) || 'null');
      if (!d) return;
      state.master = d.master ?? state.master; state.micId = d.micId || ''; state.mode = d.mode || 'files';
      if (state.mode === 'live') state.mode = 'files';
      (d.voices || []).forEach((c) => state.voices.push(new Voice(c)));
    } catch (e) { /* битые данные игнорируем */ }
  }

  /* ---------------- одна колонка ---------------- */

  const CHAN = {                         // матрица: откуда→куда
    stereo: { LL: 1, LR: 0, RL: 0, RR: 1 },
    mono:   { LL: 0.5, LR: 0.5, RL: 0.5, RR: 0.5 },
    left:   { LL: 1, LR: 1, RL: 0, RR: 0 },
    right:  { LL: 0, LR: 0, RL: 1, RR: 1 },
  };
  let idSeq = 0;

  class Voice {
    constructor(cfg) {
      cfg = cfg || {};
      this.id = cfg.id || 'v' + Date.now().toString(36) + (idSeq++);
      this.name = cfg.name || 'Колонка';
      this.deviceId = cfg.deviceId || '';
      this.label = cfg.label || '';
      this.delayMs = cfg.delayMs || 0;
      this.gain = cfg.gain == null ? 1 : cfg.gain;
      this.chan = cfg.chan || 'stereo';
      this.muted = false;
      this.ctx = null;
      this.clock = new S.ClockMap();
      this.src = null; this.tl = null; this.rateNow = 1;
      this.liveSrc = null; this.delayNode = null;
      this.err = null; this.error = '';
    }

    async ensure() {
      if (this.ctx && this.ctx.state !== 'closed') {
        if (this.ctx.state === 'suspended') await this.ctx.resume();
        return;
      }
      if (!('sinkId' in AudioContext.prototype)) throw new Error('Браузер не поддерживает выбор устройства вывода');
      if (!this.deviceId) throw new Error('Не выбрано устройство');
      const ctx = new AudioContext({ latencyHint: 'playback', sinkId: this.deviceId });
      try { if (ctx.sinkId !== this.deviceId) await ctx.setSinkId(this.deviceId); }
      catch (e) { ctx.close(); throw new Error('Устройство недоступно: ' + (this.label || this.deviceId)); }
      this.ctx = ctx;
      this._build();
      await ctx.resume();
      this.clock = new S.ClockMap();
      this._clockTimer = setInterval(() => this._sampleClock(), 100);
      ctx.addEventListener('statechange', () => { if (ctx.state === 'closed') this._drop(); });
    }

    _build() {
      const ctx = this.ctx;
      const pre = ctx.createGain();      // всегда стерео на входе матрицы
      pre.channelCount = 2; pre.channelCountMode = 'explicit'; pre.channelInterpretation = 'speakers';
      const split = ctx.createChannelSplitter(2), merge = ctx.createChannelMerger(2);
      this.mx = {};
      [['LL', 0, 0], ['LR', 0, 1], ['RL', 1, 0], ['RR', 1, 1]].forEach(([k, from, to]) => {
        const g = ctx.createGain(); split.connect(g, from); g.connect(merge, 0, to); this.mx[k] = g;
      });
      this.vol = ctx.createGain();
      pre.connect(split); merge.connect(this.vol); this.vol.connect(ctx.destination);
      this.pre = pre;
      this.applyChan(); this.applyGain();
    }

    _sampleClock() {
      const c = this.ctx;
      if (!c || c.state !== 'running') return;
      const t = c.getOutputTimestamp();
      if (t && t.performanceTime > 0 && t.contextTime > 0) this.clock.add(t.performanceTime / 1000, t.contextTime);
    }

    _drop() {
      clearInterval(this._clockTimer); this.src = null; this.tl = null; this.ctx = null;
    }

    // Момент контекста, в который звук будет *слышен* в момент страницы perfSec.
    ctxAt(perfSec) {
      if (this.clock.ready) return this.clock.ctxAt(perfSec);
      const c = this.ctx;
      return c.currentTime - (c.outputLatency || c.baseLatency || 0) + (perfSec - nowSec());
    }

    applyChan() {
      if (!this.mx) return;
      const m = CHAN[this.chan] || CHAN.stereo, t = this.ctx.currentTime;
      Object.keys(m).forEach((k) => this.mx[k].gain.setTargetAtTime(m[k], t, 0.01));
    }
    applyGain() {
      if (!this.vol) return;
      this.vol.gain.setTargetAtTime(this.muted ? 0 : this.gain * state.master, this.ctx.currentTime, 0.02);
    }
    setDelay(ms) {
      this.delayMs = Math.max(0, Math.min(2000, Math.round(ms * 10) / 10));
      if (this.delayNode) this.delayNode.delayTime.setTargetAtTime(this.delayMs / 1000, this.ctx.currentTime, 0.05);
    }

    // --- файловый режим: планируем старт по общему времени ---
    startAt(buffer, masterPos, perfStart) {
      this.stopSrc();
      const D = this.delayMs / 1000;
      let pos = masterPos - D, when = this.ctxAt(perfStart);
      if (pos < 0) { when += -pos; pos = 0; }               // начало трека: колонка просто стартует позже
      const earliest = this.ctx.currentTime + 0.05;
      if (when < earliest) { pos += earliest - when; when = earliest; }
      if (pos >= buffer.duration - 0.02) return;
      const src = this.ctx.createBufferSource();
      src.buffer = buffer; src.connect(this.pre); src.start(when, pos);
      this.src = src; this.tl = new S.Timeline(when, pos, 1); this.rateNow = 1;
    }

    stopSrc() {
      if (this.src) { try { this.src.stop(); } catch (e) { /* уже остановлен */ } this.src.disconnect(); }
      this.src = null; this.tl = null; this.err = null;
    }

    // Раз в секунду: насколько колонка ушла от общего времени; подправляем скорость.
    control(perfNow, masterPosNow, buffer) {
      if (!this.src || !this.tl || !this.clock.ready) return;
      const c = this.ctxAt(perfNow);
      if (c < this.tl.ctxT) { this.err = null; return; }     // ещё не стартовала
      const e = this.tl.at(c) - (masterPosNow - this.delayMs / 1000);
      this.err = e;
      const r = S.controlRate(e, this.clock.b);
      if (r.resync) { this.startAt(buffer, masterPosNow, perfNow + 0.2); return; }
      if (Math.abs(r.rate - this.rateNow) > 1e-6) {
        const at = this.ctx.currentTime + 0.03;
        this.tl.setRate(at, r.rate);
        this.src.playbackRate.setValueAtTime(r.rate, at);
        this.rateNow = r.rate;
      }
    }

    // --- живой режим: поток вкладки → задержка → вывод ---
    connectLive(stream) {
      this.disconnectLive();
      this.liveSrc = this.ctx.createMediaStreamSource(stream);
      this.delayNode = this.ctx.createDelay(2.5);
      this.delayNode.delayTime.value = this.delayMs / 1000;
      this.liveSrc.connect(this.delayNode); this.delayNode.connect(this.pre);
    }
    disconnectLive() {
      if (this.liveSrc) { this.liveSrc.disconnect(); this.delayNode.disconnect(); }
      this.liveSrc = null; this.delayNode = null;
    }

    // --- служебное: пробный сигнал и «кто это?» ---
    scheduleBuffer(buf, perfSec, extraSec) {
      const src = this.ctx.createBufferSource();
      src.buffer = buf; src.connect(this.pre);
      src.start(Math.max(this.ctx.currentTime + 0.05, this.ctxAt(perfSec) + (extraSec || 0)));
      return src;
    }
    async beep() {
      await this.ensure();
      const t = this.ctx.currentTime + 0.05, o = this.ctx.createOscillator(), g = this.ctx.createGain();
      o.frequency.value = 660; g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(0.5, t + 0.03); g.gain.linearRampToValueAtTime(0, t + 0.6);
      o.connect(g); g.connect(this.pre); o.start(t); o.stop(t + 0.65);
    }
    close() {
      this.stopSrc(); this.disconnectLive(); clearInterval(this._clockTimer);
      if (this.ctx) { const c = this.ctx; this._drop(); c.close().catch(() => {}); }
    }
  }

  /* ---------------- устройства ---------------- */

  async function refreshDevices() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
    const all = await navigator.mediaDevices.enumerateDevices();
    state.devices.out = all.filter((d) => d.kind === 'audiooutput');
    state.devices.in = all.filter((d) => d.kind === 'audioinput');
    renderMic(); renderSpeakers();
  }

  async function grantDevices() {
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      s.getTracks().forEach((t) => t.stop());
    } catch (e) { toast('Нет доступа к микрофону — названия устройств будут скрыты, калибровка недоступна.', true); }
    await refreshDevices();
  }

  function devName(d, i) {
    return (d.label || ('Устройство ' + (i + 1))).replace(/^(Default|По умолчанию) - /, '');
  }

  /* ---------------- рендер колонок ---------------- */

  function renderSpeakers() {
    const box = $('#speakers');
    box.textContent = '';
    if (!state.voices.length) {
      const p = document.createElement('p'); p.className = 'empty';
      p.textContent = 'Пока нет колонок. Подключите их по Bluetooth и нажмите «Добавить колонку».';
      box.appendChild(p);
    }
    state.voices.forEach((v) => box.appendChild(speakerCard(v)));
  }

  function speakerCard(v) {
    const el = document.createElement('div');
    el.className = 'spk' + (v.muted ? ' off' : '');
    el.dataset.id = v.id;

    const head = document.createElement('div'); head.className = 'head';
    const name = document.createElement('input'); name.type = 'text'; name.value = v.name; name.setAttribute('aria-label', 'Название колонки');
    name.addEventListener('input', () => { v.name = name.value; save(); });
    const test = btn('Это она? 🔔', 'small', async () => {
      try { await v.beep(); } catch (e) { toast(e.message, true); }
    });
    const mute = btn(v.muted ? 'Включить' : 'Выкл.', 'small', () => { v.muted = !v.muted; v.applyGain(); renderSpeakers(); });
    const del = btn('✕', 'small ghost', () => {
      v.close(); state.voices = state.voices.filter((x) => x !== v); save(); renderSpeakers();
    });
    del.setAttribute('aria-label', 'Удалить колонку');
    head.append(name, test, mute, del);

    const grid = document.createElement('div'); grid.className = 'grid';

    const devSel = document.createElement('select'); devSel.setAttribute('aria-label', 'Устройство вывода');
    const outs = state.devices.out;
    const known = outs.some((d) => d.deviceId === v.deviceId);
    if (!v.deviceId) devSel.appendChild(new Option('— выберите устройство —', ''));
    if (v.deviceId && !known) devSel.appendChild(new Option((v.label || v.deviceId) + ' (не найдено)', v.deviceId));
    outs.forEach((d, i) => devSel.appendChild(new Option(devName(d, i), d.deviceId)));
    devSel.value = v.deviceId;
    devSel.addEventListener('change', async () => {
      v.close(); v.deviceId = devSel.value;
      const d = outs.find((x) => x.deviceId === v.deviceId); v.label = d ? d.label : '';
      if (d && /^(колонка|headphones|наушники)/i.test(v.name)) {   // Windows: «Headphones (JBL Flip 6 Stereo)»
        const m = devName(d, 0).match(/\((.+)\)\s*$/);
        v.name = (m ? m[1] : devName(d, 0)).replace(/\s*(Stereo|Стерео)$/i, ''); name.value = v.name; renderSpeakers();
      }
      save();
    });
    grid.appendChild(field('Устройство', devSel));

    const chanSel = document.createElement('select');
    [['stereo', 'Стерео'], ['mono', 'Моно (L+R)'], ['left', 'Только левый канал'], ['right', 'Только правый канал']]
      .forEach(([k, t]) => chanSel.appendChild(new Option(t, k)));
    chanSel.value = v.chan;
    chanSel.addEventListener('change', () => { v.chan = chanSel.value; v.applyChan(); save(); });
    grid.appendChild(field('Канал', chanSel));

    const gain = document.createElement('input'); gain.type = 'range'; gain.min = 0; gain.max = 100;
    gain.value = Math.round(v.gain * 100); gain.setAttribute('aria-label', 'Громкость колонки');
    gain.addEventListener('input', () => { v.gain = gain.value / 100; v.applyGain(); save(); });
    grid.appendChild(field('Громкость', gain));

    const dl = document.createElement('div'); dl.className = 'delay';
    const out = document.createElement('output'); out.textContent = v.delayMs.toFixed(1) + ' мс';
    const nudge = (d) => () => { v.setDelay(v.delayMs + d); out.textContent = v.delayMs.toFixed(1) + ' мс'; save(); };
    dl.append(btn('−10', 'small', nudge(-10)), btn('−1', 'small', nudge(-1)), out, btn('+1', 'small', nudge(1)), btn('+10', 'small', nudge(10)));
    grid.appendChild(field('Задержка', dl));

    const err = document.createElement('div'); err.className = 'err'; err.dataset.err = v.id; err.textContent = v.error;
    el.append(head, grid, err);
    return el;
  }

  function btn(text, cls, fn) {
    const b = document.createElement('button'); b.className = 'btn ' + cls; b.textContent = text; b.type = 'button';
    b.addEventListener('click', fn); return b;
  }
  function field(label, control) {
    const l = document.createElement('label'); l.className = 'field'; l.append(label, control); return l;
  }

  function renderMic() {
    const sel = $('#mic'); sel.textContent = '';
    sel.appendChild(new Option('по умолчанию', ''));
    state.devices.in.forEach((d, i) => sel.appendChild(new Option(devName(d, i), d.deviceId)));
    sel.value = state.devices.in.some((d) => d.deviceId === state.micId) ? state.micId : '';
  }

  /* ---------------- транспорт ---------------- */

  function masterNow() {
    if (!state.playing || state.mode === 'live') return state.masterPos;
    return Math.max(state.masterPos, state.masterPos + (nowSec() - state.perf0));
  }

  async function ensureAll() {
    const active = state.voices.filter((v) => !v.muted);
    for (const v of active) {
      try { await v.ensure(); v.error = ''; } catch (e) { v.error = e.message; throw e; }
    }
    const t0 = nowSec();
    while (active.some((v) => !v.clock.ready) && nowSec() - t0 < 3) await sleep(100);
  }

  async function play() {
    if (state.playing) return;
    const active = state.voices.filter((v) => !v.muted);
    if (!active.length) return toast('Добавьте хотя бы одну колонку');
    try { await ensureAll(); } catch (e) { return toast(e.message, true); }

    if (state.mode === 'live') {
      if (!state.live) return toast('Сначала захватите звук вкладки');
      active.forEach((v) => v.connectLive(state.live.stream));
      state.playing = true; return syncUI();
    }
    const buf = state.mode === 'click' ? clickBuffer() : state.buffer;
    if (!buf) return toast('Выберите аудиофайл');
    state.buffer = buf;
    state.perf0 = nowSec() + MIN_PLAY_AHEAD;
    active.forEach((v) => v.startAt(buf, state.masterPos, state.perf0));
    state.playing = true; syncUI();
  }

  function pause() {
    if (!state.playing) return;
    state.masterPos = Math.min(masterNow(), state.buffer ? state.buffer.duration : Infinity);
    state.playing = false;
    state.voices.forEach((v) => { v.stopSrc(); v.disconnectLive(); });
    syncUI();
  }

  async function seek(t) {
    const was = state.playing;
    if (was) pause();
    state.masterPos = Math.max(0, t);
    if (was) await play(); else syncUI();
  }

  let clickBuf = null;
  function clickBuffer() {
    if (clickBuf) return clickBuf;
    const sr = 44100, data = S.clickTrack(sr, 120, 1);
    const ctx = new AudioContext();               // только чтобы создать буфер
    clickBuf = ctx.createBuffer(1, data.length, sr); clickBuf.copyToChannel(data, 0);
    ctx.close();
    return clickBuf;
  }

  let decoder;
  async function decodeFile(file) {
    decoder = decoder || new AudioContext();
    return decoder.decodeAudioData(await file.arrayBuffer());
  }

  async function selectTrack(i, autoplay) {
    if (state.playing) pause();
    state.cur = i; state.masterPos = 0;
    state.buffer = state.files[i] ? state.files[i].buffer : null;
    renderPlaylist(); syncUI();
    if (autoplay) await play();
  }

  function renderPlaylist() {
    const ol = $('#playlist'); ol.textContent = '';
    state.files.forEach((f, i) => {
      const li = document.createElement('li'); li.tabIndex = 0; li.className = i === state.cur ? 'cur' : '';
      li.textContent = (i === state.cur ? '▶ ' : '') + f.name + ' · ' + fmt(f.buffer.duration);
      li.addEventListener('click', () => selectTrack(i, true));
      li.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectTrack(i, true); } });
      ol.appendChild(li);
    });
  }

  async function startLive() {
    if (!navigator.mediaDevices.getDisplayMedia) return toast('Браузер не умеет захват звука вкладки', true);
    let stream;
    try {
      stream = await navigator.mediaDevices.getDisplayMedia({
        video: { frameRate: 1 },
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, suppressLocalAudioPlayback: true },
        systemAudio: 'exclude', preferCurrentTab: false,
      });
    } catch (e) { return toast('Захват отменён', false); }
    if (!stream.getAudioTracks().length) {
      stream.getTracks().forEach((t) => t.stop());
      return toast('Звука нет: в окне выбора нужно выбрать вкладку и включить «Поделиться звуком вкладки».', true);
    }
    stopLive();
    state.live = { stream };
    stream.getAudioTracks()[0].addEventListener('ended', stopLive);
    $('#live-state').textContent = 'Захвачено. Нажмите ▶.';
    syncUI();
  }
  function stopLive() {
    if (state.live) state.live.stream.getTracks().forEach((t) => t.stop());
    state.live = null;
    if (state.mode === 'live' && state.playing) pause();
    $('#live-state').textContent = '';
    syncUI();
  }

  function setMode(mode) {
    if (state.playing) pause();
    state.mode = mode;
    document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('on', t.dataset.mode === mode));
    document.querySelectorAll('.panel').forEach((p) => { p.hidden = p.dataset.panel !== mode; });
    if (mode === 'click') { state.buffer = clickBuffer(); state.masterPos = 0; }
    else if (mode === 'files') { state.buffer = state.files[state.cur] ? state.files[state.cur].buffer : null; state.masterPos = 0; }
    save(); syncUI();
  }

  function syncUI() {
    const b = $('#btn-play');
    b.textContent = state.playing ? '⏸' : '▶';
    b.setAttribute('aria-label', state.playing ? 'Пауза' : 'Играть');
    const live = state.mode === 'live';
    $('#seek').disabled = live; $('#seek').style.opacity = live ? 0.4 : 1;
    const dur = !live && state.buffer ? state.buffer.duration : 0;
    $('#t-dur').textContent = live ? 'live' : fmt(dur);
    const pos = Math.min(masterNow(), dur || Infinity);
    $('#t-cur').textContent = live ? '' : fmt(pos);
    if (!seeking) $('#seek').value = dur ? Math.round(pos / dur * 1000) : 0;
  }

  // Раз в 250 мс — интерфейс; раз в секунду — регулятор дрейфа.
  let tick = 0, seeking = false;
  setInterval(() => {
    tick++;
    if (state.playing && state.mode !== 'live' && state.buffer) {
      const pos = masterNow();
      if (pos >= state.buffer.duration - 0.05) {
        const next = state.mode === 'files' && state.cur + 1 < state.files.length ? state.cur + 1 : -1;
        if (next >= 0) selectTrack(next, true); else { pause(); state.masterPos = 0; syncUI(); }
        return;
      }
      if (tick % 4 === 0) {
        const t = nowSec();
        state.voices.forEach((v) => { if (!v.muted) v.control(t, pos, state.buffer); });
      }
    }
    if (tick % 2 === 0) { syncUI(); showErrors(); }
  }, 250);

  function showErrors() {
    state.voices.forEach((v) => {
      const el = document.querySelector('[data-err="' + v.id + '"]'); if (!el) return;
      if (v.error) { el.className = 'err bad'; el.textContent = v.error; return; }
      if (state.playing && v.err != null) {
        const a = Math.abs(v.err) * 1000;
        el.className = 'err ' + (a < 5 ? 'good' : a < 20 ? 'warn' : 'bad');
        el.textContent = 'Рассинхрон с общим временем: ' + (v.err >= 0 ? '+' : '') + ms1(v.err) + ' мс' + (a < 5 ? ' ✓' : ' — подтягиваю');
      } else { el.className = 'err'; el.textContent = ''; }
    });
  }

  /* ---------------- калибровка ---------------- */

  async function calibrate(verify) {
    if (state.calBusy) return;
    const voices = state.voices.filter((v) => !v.muted);
    if (voices.length < 2) return toast('Для калибровки нужно минимум две колонки');
    state.calBusy = true; setCalUI(true, 0, 'Подготовка…');
    let stream, mctx;
    try {
      if (state.playing) pause();
      await ensureAll();
      const audio = { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 };
      if (state.micId) audio.deviceId = { exact: state.micId };
      try { stream = await navigator.mediaDevices.getUserMedia({ audio }); }
      catch (e) { throw new Error('Нет доступа к микрофону. Разрешите его в адресной строке браузера.'); }
      refreshDevices();

      mctx = new AudioContext({ latencyHint: 'interactive' });
      await mctx.resume();
      const sr = mctx.sampleRate, chunks = [];
      const msrc = mctx.createMediaStreamSource(stream);
      const proc = mctx.createScriptProcessor(4096, 1, 1);
      proc.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
      msrc.connect(proc); proc.connect(mctx.destination);   // выход процессора беззвучный

      const t0 = nowSec();
      while (!chunks.length && nowSec() - t0 < 3) await sleep(20);
      if (!chunks.length) throw new Error('Микрофон не выдаёт звук.');
      const recStart = nowSec() - 4096 / sr;                 // начало записи (с точностью до буфера)
      const perfBase = nowSec() + 1.0;
      const plan = S.planCalibration(voices.length, CAL_REPEATS, { lead: perfBase - recStart });

      voices.forEach((v) => { v._probe = chirpBuffer(v.ctx); });
      plan.slots.forEach((slot, s) => {
        const v = voices[slot.speaker];
        v.scheduleBuffer(v._probe, perfBase + s * plan.gap, verify ? v.delayMs / 1000 : 0);
      });

      const total = plan.duration + 0.6;
      const end = recStart + total;
      while (nowSec() < end) {
        const frac = Math.min(1, (nowSec() - recStart) / total);
        const idx = Math.min(plan.slots.length - 1, Math.max(0, Math.floor((nowSec() - perfBase) / plan.gap)));
        setCalUI(true, frac, 'Слушаю колонку «' + voices[plan.slots[idx].speaker].name + '»… ' + (idx + 1) + '/' + plan.slots.length);
        await sleep(150);
      }
      proc.disconnect(); msrc.disconnect();

      const rec = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
      let o = 0; chunks.forEach((c) => { rec.set(c, o); o += c.length; });
      const est = S.estimateLags(rec, sr, S.makeChirp(sr), plan, voices.length);
      const lags = est.map((e) => e.lag);
      const cur = voices.map((v) => v.delayMs / 1000);
      const delays = S.solveDelays(lags, verify ? cur : null);
      state.last = { verify, voices, est, delays, before: cur };
      if (!verify) applyDelays();
      renderResults();
      const heard = est.filter((e) => Number.isFinite(e.lag)).length;
      $('#cal-msg').textContent = heard < voices.length
        ? 'Услышано колонок: ' + heard + ' из ' + voices.length + '. Подвиньте микрофон ближе, прибавьте громкость и повторите.'
        : verify ? 'Проверка завершена.' : 'Готово: задержки выставлены.';
    } catch (e) {
      $('#cal-msg').textContent = e.message || String(e);
      toast(e.message || String(e), true);
    } finally {
      if (stream) stream.getTracks().forEach((t) => t.stop());
      if (mctx) mctx.close().catch(() => {});
      state.calBusy = false; setCalUI(false);
    }
  }

  function chirpBuffer(ctx) {
    const data = S.makeChirp(ctx.sampleRate), b = ctx.createBuffer(1, data.length, ctx.sampleRate);
    for (let i = 0; i < data.length; i++) data[i] *= 0.8;
    b.copyToChannel(data, 0); return b;
  }

  function applyDelays() {
    const L = state.last; if (!L) return;
    L.voices.forEach((v, i) => { if (Number.isFinite(L.delays[i])) v.setDelay(L.delays[i] * 1000); });
    save(); renderSpeakers();
  }

  function renderResults() {
    const L = state.last, box = $('#results'); box.textContent = '';
    if (!L) return;
    const lags = L.est.map((e) => e.lag).filter(Number.isFinite);
    const spread = lags.length > 1 ? Math.max.apply(null, lags) - Math.min.apply(null, lags) : 0;
    const tbl = document.createElement('table'); tbl.className = 'res';
    tbl.innerHTML = '<thead><tr><th>Колонка</th><th>' + (L.verify ? 'Остаток' : 'Отстаёт от самой быстрой') +
      '</th><th>Разброс замеров</th><th>Задержка</th><th>Качество</th></tr></thead>';
    const tb = document.createElement('tbody');
    const minLag = Math.min.apply(null, lags);
    L.voices.forEach((v, i) => {
      const e = L.est[i], tr = document.createElement('tr'), ok = Number.isFinite(e.lag);
      const q = !ok ? ['bad', 'не слышно'] : e.snr >= 20 && e.hits >= CAL_REPEATS - 1 ? ['good', 'хорошо'] : ['warn', 'шумно'];
      [v.name,
        ok ? ms1(L.verify ? e.lag - (lags.reduce((a, b) => a + b, 0) / lags.length) : e.lag - minLag) + ' мс' : '—',
        ok ? '±' + ms1(e.jitter / 2) + ' мс' : '—',
        v.delayMs.toFixed(1) + ' мс',
      ].forEach((t, k) => { const td = document.createElement('td'); td.textContent = t; if (k) td.className = 'num'; tr.appendChild(td); });
      const td = document.createElement('td'); const tag = document.createElement('span');
      tag.className = 'tag ' + q[0]; tag.textContent = q[1]; td.appendChild(tag); tr.appendChild(td);
      tb.appendChild(tr);
    });
    tbl.appendChild(tb); box.appendChild(tbl);
    if (L.verify && lags.length > 1) {
      const p = document.createElement('p'); p.className = 'muted';
      p.textContent = 'Разброс между колонками после выравнивания: ' + ms1(spread) + ' мс' +
        (spread < 0.01 ? ' — отлично (на слух ≈ одна точка).' : spread < 0.02 ? ' — приемлемо.' : ' — заметно, можно подправить.');
      box.appendChild(p);
      if (spread >= 0.004) {
        const b = btn('Применить поправку', 'small', () => { applyDelays(); toast('Поправка применена'); }); box.appendChild(b);
      }
    }
  }

  function setCalUI(busy, frac, msg) {
    ['#btn-cal', '#btn-verify', '#btn-reset'].forEach((s) => { $(s).disabled = busy; });
    $('#progress').hidden = !busy;
    if (busy) { $('#progress > div').style.width = Math.round((frac || 0) * 100) + '%'; $('#cal-msg').textContent = msg || ''; }
  }

  /* ---------------- старт ---------------- */

  function init() {
    if (!('sinkId' in AudioContext.prototype)) $('#unsupported').hidden = false;
    const n = Math.max(2, state.voices.length);
    $('#cal-sec').textContent = String(Math.round(1 + n * CAL_REPEATS * 1.6 + 1));
    load();
    $('#master').value = Math.round(state.master * 100);

    $('#btn-add').addEventListener('click', async () => {
      if (!state.devices.out.length || !state.devices.out[0].label) await grantDevices(); else await refreshDevices();
      state.voices.push(new Voice({ name: 'Колонка' })); save(); renderSpeakers();
    });
    $('#btn-perm').addEventListener('click', grantDevices);
    $('#btn-play').addEventListener('click', () => (state.playing ? pause() : play()));
    $('#btn-live').addEventListener('click', startLive);
    $('#btn-cal').addEventListener('click', () => calibrate(false));
    $('#btn-verify').addEventListener('click', () => calibrate(true));
    $('#btn-reset').addEventListener('click', () => {
      state.voices.forEach((v) => v.setDelay(0)); save(); renderSpeakers(); toast('Задержки сброшены');
    });
    $('#mic').addEventListener('change', (e) => { state.micId = e.target.value; save(); });
    document.querySelectorAll('.tab').forEach((t) => t.addEventListener('click', () => setMode(t.dataset.mode)));

    $('#file-input').addEventListener('change', async (e) => {
      const files = Array.from(e.target.files || []);
      for (const f of files) {
        try { state.files.push({ name: f.name, buffer: await decodeFile(f) }); }
        catch (err) { toast('Не удалось прочитать «' + f.name + '»', true); }
      }
      e.target.value = '';
      if (state.cur < 0 && state.files.length) await selectTrack(0, false); else renderPlaylist();
    });

    const seekEl = $('#seek');
    seekEl.addEventListener('input', () => { seeking = true; if (state.buffer) $('#t-cur').textContent = fmt(seekEl.value / 1000 * state.buffer.duration); });
    seekEl.addEventListener('change', async () => {
      seeking = false; if (state.buffer) await seek(seekEl.value / 1000 * state.buffer.duration);
    });
    $('#master').addEventListener('input', (e) => {
      state.master = e.target.value / 100; state.voices.forEach((v) => v.applyGain()); save();
    });

    if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
      navigator.mediaDevices.addEventListener('devicechange', refreshDevices);
    }
    document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('on', t.dataset.mode === state.mode));
    document.querySelectorAll('.panel').forEach((p) => { p.hidden = p.dataset.panel !== state.mode; });
    renderSpeakers(); renderMic(); syncUI();
    refreshDevices().catch(() => {});
  }

  // для отладки и автотестов
  window.__ss = { state, Voice, calibrate, play, pause, ensureAll, refreshDevices, renderSpeakers };

  document.addEventListener('DOMContentLoaded', init);
})();
