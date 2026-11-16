/*
 * SpeakerSync — чистое ядро без обращения к Web Audio.
 * Всё, что можно проверить тестами в Node, лежит здесь:
 *   - генерация пробного сигнала (чирп) и щелчков;
 *   - БПФ и согласованный фильтр (взаимная корреляция) для измерения задержки;
 *   - расчёт компенсирующих задержек;
 *   - линейная регрессия «время контекста ↔ время страницы» (учёт дрейфа часов);
 *   - регулятор скорости воспроизведения, который подтягивает колонку к общему времени.
 *
 * Подключается и как <script> (window.SyncCore), и как require() в Node.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.SyncCore = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  /* ---------- мелочи ---------- */

  function median(arr) {
    const a = Array.from(arr).filter(Number.isFinite).sort((x, y) => x - y);
    if (!a.length) return NaN;
    const m = a.length >> 1;
    return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
  }

  function clamp(x, lo, hi) { return x < lo ? lo : x > hi ? hi : x; }

  function nextPow2(n) { let p = 1; while (p < n) p <<= 1; return p; }

  /* ---------- сигналы ---------- */

  // Линейный чирп с плавными краями (Tukey). Длинный широкополосный сигнал
  // даёт острый пик корреляции даже в шумной комнате.
  function makeChirp(sr, opts) {
    opts = opts || {};
    const f0 = opts.f0 || 400, f1 = opts.f1 || 8000, dur = opts.dur || 0.3;
    const n = Math.round(sr * dur), out = new Float32Array(n);
    const k = (f1 - f0) / dur, edge = Math.floor(n * 0.1);
    for (let i = 0; i < n; i++) {
      const t = i / sr;
      let w = 1;
      if (i < edge) w = 0.5 - 0.5 * Math.cos(Math.PI * i / edge);
      else if (i >= n - edge) w = 0.5 - 0.5 * Math.cos(Math.PI * (n - 1 - i) / edge);
      out[i] = w * Math.sin(2 * Math.PI * (f0 * t + 0.5 * k * t * t));
    }
    return out;
  }

  // Дорожка щелчков для ручной подстройки «на слух».
  function clickTrack(sr, seconds, period) {
    period = period || 1;
    const n = Math.round(sr * seconds), out = new Float32Array(n);
    const len = Math.round(sr * 0.012);
    for (let c = 0; c * period < seconds; c++) {
      const start = Math.round(c * period * sr);
      const strong = c % 4 === 0;
      const f = strong ? 1800 : 1200, amp = strong ? 0.9 : 0.6;
      for (let i = 0; i < len && start + i < n; i++) {
        out[start + i] = amp * Math.sin(2 * Math.PI * f * i / sr) * Math.exp(-i / (len * 0.35));
      }
    }
    return out;
  }

  /* ---------- БПФ и корреляция ---------- */

  // In-place radix-2 БПФ на Float64Array.
  function fft(re, im, inverse) {
    const n = re.length;
    for (let i = 1, j = 0; i < n; i++) {
      let bit = n >> 1;
      for (; j & bit; bit >>= 1) j ^= bit;
      j ^= bit;
      if (i < j) {
        let t = re[i]; re[i] = re[j]; re[j] = t;
        t = im[i]; im[i] = im[j]; im[j] = t;
      }
    }
    for (let len = 2; len <= n; len <<= 1) {
      const ang = 2 * Math.PI / len * (inverse ? 1 : -1);
      const wr = Math.cos(ang), wi = Math.sin(ang), half = len >> 1;
      for (let i = 0; i < n; i += len) {
        let cr = 1, ci = 0;
        for (let j = 0; j < half; j++) {
          const a = i + j, b = a + half;
          const vr = re[b] * cr - im[b] * ci;
          const vi = re[b] * ci + im[b] * cr;
          re[b] = re[a] - vr; im[b] = im[a] - vi;
          re[a] += vr; im[a] += vi;
          const ncr = cr * wr - ci * wi;
          ci = cr * wi + ci * wr; cr = ncr;
        }
      }
    }
    if (inverse) for (let i = 0; i < n; i++) { re[i] /= n; im[i] /= n; }
  }

  // Огибающая взаимной корреляции x с шаблоном t: env[k] ~ |sum x[n+k] t[n]|.
  // Огибающая берётся через аналитический сигнал, поэтому пик гладкий и без
  // «ряби» несущей — его можно точно интерполировать.
  function correlationEnvelope(x, t) {
    const N = nextPow2(x.length + t.length);
    const xr = new Float64Array(N), xi = new Float64Array(N);
    const tr = new Float64Array(N), ti = new Float64Array(N);
    xr.set(x); tr.set(t);
    fft(xr, xi, false); fft(tr, ti, false);
    for (let i = 0; i < N; i++) {            // X * conj(T)
      const a = xr[i], b = xi[i], c = tr[i], d = -ti[i];
      xr[i] = a * c - b * d; xi[i] = a * d + b * c;
    }
    // аналитический сигнал: удвоить положительные частоты, обнулить отрицательные
    for (let i = 1; i < N / 2; i++) { xr[i] *= 2; xi[i] *= 2; }
    for (let i = N / 2 + 1; i < N; i++) { xr[i] = 0; xi[i] = 0; }
    fft(xr, xi, true);
    const env = new Float64Array(x.length);
    for (let i = 0; i < x.length; i++) env[i] = Math.hypot(xr[i], xi[i]);
    return env;
  }

  // Ищет пробный сигнал в окне записи.
  // Возвращает {time, snr}: время прихода (сек от начала окна) и отношение пик/шум.
  // Берём *самый ранний* заметный пик, а не самый высокий: отражения от стен
  // приходят позже прямого звука и не должны сбивать измерение.
  function detectProbe(x, tmpl, sr, opts) {
    opts = opts || {};
    const valid = x.length - tmpl.length;
    if (valid < 8) return { time: NaN, snr: 0 };
    const env = correlationEnvelope(x, tmpl);
    let max = 0;
    for (let k = 0; k <= valid; k++) if (env[k] > max) max = env[k];
    const sample = [];
    const step = Math.max(1, Math.floor(valid / 4000));
    for (let k = 0; k <= valid; k += step) sample.push(env[k]);
    const floor = median(sample) || 1e-12;
    const thr = (opts.firstPeakRatio || 0.5) * max;
    const guard = Math.max(2, Math.round(sr * 0.0004));
    let peak = -1;
    for (let k = guard; k < valid - guard; k++) {
      if (env[k] < thr) continue;
      let isMax = true;
      for (let j = -guard; j <= guard; j++) if (env[k + j] > env[k]) { isMax = false; break; }
      if (isMax) { peak = k; break; }
    }
    if (peak < 0) return { time: NaN, snr: 0 };
    const a = env[peak - 1], b = env[peak], c = env[peak + 1];
    const den = a - 2 * b + c;
    const delta = den !== 0 ? clamp(0.5 * (a - c) / den, -1, 1) : 0;
    return { time: (peak + delta) / sr, snr: env[peak] / floor };
  }

  /* ---------- калибровка ---------- */

  // План: слоты по очереди, колонка = slot % n, повторы — это круги по слотам.
  // Слот s должен «прозвучать» в момент lead + s*gap от начала записи.
  function planCalibration(n, repeats, opts) {
    opts = opts || {};
    const gap = opts.gap || 1.6, lead = opts.lead || 1.0;
    const slots = [];
    for (let s = 0; s < n * repeats; s++) slots.push({ speaker: s % n, nominal: lead + s * gap });
    return { gap, lead, slots, duration: lead + n * repeats * gap + 0.8 };
  }

  // По записи микрофона находит, насколько позже заявленного момента пришёл
  // каждый пробный сигнал. Общая для всех ошибка (старт микрофона и т.п.)
  // не важна: важны только различия между колонками.
  function estimateLags(rec, sr, probe, plan, n, opts) {
    opts = opts || {};
    const minSnr = opts.minSnr || 8;
    const before = 0.3;                          // сколько секунд до номинала допускаем
    const per = Array.from({ length: n }, () => []);
    const snrs = Array.from({ length: n }, () => []);
    for (const slot of plan.slots) {
      const from = Math.max(0, Math.round((slot.nominal - before) * sr));
      const to = Math.min(rec.length, from + Math.round(plan.gap * sr));
      if (to - from < probe.length + 16) continue;
      const r = detectProbe(rec.subarray(from, to), probe, sr);
      snrs[slot.speaker].push(r.snr);
      if (Number.isFinite(r.time) && r.snr >= minSnr) {
        per[slot.speaker].push(from / sr + r.time - slot.nominal);
      }
    }
    return per.map((arr, i) => ({
      lag: arr.length ? median(arr) : NaN,
      hits: arr.length,
      jitter: arr.length > 1 ? Math.max.apply(null, arr) - Math.min.apply(null, arr) : 0,
      snr: snrs[i].length ? median(snrs[i]) : 0,
    }));
  }

  // Самая «медленная» колонка не трогается, остальные задерживаются до неё.
  // Возвращает добавочные задержки в секундах (>= 0) или NaN, если колонку не услышали.
  function solveDelays(lags, currentDelays) {
    const finite = lags.filter(Number.isFinite);
    if (!finite.length) return lags.map(() => NaN);
    const slowest = Math.max.apply(null, finite);
    return lags.map((l, i) => Number.isFinite(l) ? (currentDelays ? currentDelays[i] || 0 : 0) + (slowest - l) : NaN);
  }

  /* ---------- часы ---------- */

  // Отображение «время страницы (сек) -> время аудиоконтекста (сек)».
  // Браузер отдаёт пары через AudioContext.getOutputTimestamp(); каждая пара
  // шумит на миллисекунды, поэтому берём линейную регрессию по окну:
  // наклон b — это дрейф часов устройства относительно часов страницы.
  class ClockMap {
    constructor(maxPoints) {
      this.max = maxPoints || 50;
      this.pts = [];
      this.xm = 0; this.ym = 0; this.b = 1;
    }
    add(perfSec, ctxSec) {
      const last = this.pts[this.pts.length - 1];
      if (last && last[0] === perfSec) return;
      this.pts.push([perfSec, ctxSec]);
      if (this.pts.length > this.max) this.pts.shift();
      this._fit();
    }
    get ready() { return this.pts.length >= 8; }
    _fit() {
      const n = this.pts.length;
      let sx = 0, sy = 0;
      for (const p of this.pts) { sx += p[0]; sy += p[1]; }
      this.xm = sx / n; this.ym = sy / n;
      if (n < 8) { this.b = 1; return; }
      let sxx = 0, sxy = 0;
      for (const p of this.pts) { const dx = p[0] - this.xm; sxx += dx * dx; sxy += dx * (p[1] - this.ym); }
      // слишком короткое окно даёт ненадёжный наклон — считаем часы идеальными
      this.b = sxx > 0.25 ? clamp(sxy / sxx, 0.99, 1.01) : 1;
    }
    ctxAt(perfSec) { return this.ym + this.b * (perfSec - this.xm); }
  }

  // Положение в треке как кусочно-линейная функция времени контекста.
  class Timeline {
    constructor(ctxTime, pos, rate) { this.ctxT = ctxTime; this.pos = pos; this.rate = rate || 1; }
    at(ctxTime) { return this.pos + this.rate * (ctxTime - this.ctxT); }
    setRate(ctxTime, rate) { this.pos = this.at(ctxTime); this.ctxT = ctxTime; this.rate = rate; }
  }

  // Регулятор. e — на сколько секунд колонка опережает цель (+ — убежала вперёд).
  // b — наклон часов устройства. Возвращает {rate} или {resync:true}.
  function controlRate(e, b) {
    const ff = 1 / (b || 1);                       // компенсация дрейфа часов
    const abs = Math.abs(e);
    if (abs > 0.12) return { resync: true };
    const dead = 0.0015;
    const eff = abs < dead ? 0 : e - Math.sign(e) * dead;
    const maxSlew = abs > 0.01 ? 0.004 : 0.0008;  // до ±0.4%: ~7 цент, на слух незаметно
    return { rate: ff * (1 - clamp(0.5 * eff, -maxSlew, maxSlew)) };
  }

  return {
    median, clamp, nextPow2,
    makeChirp, clickTrack,
    fft, correlationEnvelope, detectProbe,
    planCalibration, estimateLags, solveDelays,
    ClockMap, Timeline, controlRate,
  };
});
