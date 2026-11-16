'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const C = require('../core.js');

// детерминированный ГСЧ, чтобы тесты были повторяемы
function rng(seed) {
  let s = seed >>> 0;
  return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
}
function gauss(r) { return Math.sqrt(-2 * Math.log(r() + 1e-12)) * Math.cos(2 * Math.PI * r()); }

test('БПФ совпадает с прямым ДПФ и обратимо', () => {
  const n = 64, r = rng(1);
  const re = new Float64Array(n), im = new Float64Array(n);
  for (let i = 0; i < n; i++) re[i] = r() - 0.5;
  const re0 = Float64Array.from(re);
  const dr = new Float64Array(n), di = new Float64Array(n);
  for (let k = 0; k < n; k++) for (let t = 0; t < n; t++) {
    const a = -2 * Math.PI * k * t / n;
    dr[k] += re0[t] * Math.cos(a); di[k] += re0[t] * Math.sin(a);
  }
  C.fft(re, im, false);
  for (let k = 0; k < n; k++) {
    assert.ok(Math.abs(re[k] - dr[k]) < 1e-9 && Math.abs(im[k] - di[k]) < 1e-9);
  }
  C.fft(re, im, true);
  for (let i = 0; i < n; i++) assert.ok(Math.abs(re[i] - re0[i]) < 1e-9);
});

test('detectProbe находит чирп с субсэмпловой точностью в шуме', () => {
  const sr = 48000, r = rng(7), probe = C.makeChirp(sr);
  const x = new Float32Array(sr * 1.6);
  for (let i = 0; i < x.length; i++) x[i] = 0.4 * gauss(r);
  const at = 0.4321;                     // сек
  const off = Math.round(at * sr);
  for (let i = 0; i < probe.length; i++) x[off + i] += 0.5 * probe[i];
  const res = C.detectProbe(x, probe, sr);
  assert.ok(Math.abs(res.time - off / sr) < 1 / sr, `time=${res.time}`);
  assert.ok(res.snr > 20, `snr=${res.snr}`);
});

test('detectProbe не находит сигнал в чистом шуме (snr ниже порога)', () => {
  const sr = 48000, r = rng(3), probe = C.makeChirp(sr);
  const x = new Float32Array(sr * 1.6);
  for (let i = 0; i < x.length; i++) x[i] = 0.4 * gauss(r);
  const res = C.detectProbe(x, probe, sr);
  assert.ok(res.snr < 8, `snr=${res.snr}`);
});

test('estimateLags: три колонки, шум, эхо сильнее прямого звука, общий сдвиг', () => {
  const sr = 48000, r = rng(11), probe = C.makeChirp(sr);
  const trueLag = [0.045, 0.21, 0.13];            // сек: «новая», «старая», «средняя»
  const common = 0.07;                             // старт микрофона — общий для всех
  const amp = [0.5, 0.35, 0.6];
  const plan = C.planCalibration(3, 3);
  const rec = new Float32Array(Math.ceil(plan.duration * sr));
  for (let i = 0; i < rec.length; i++) rec[i] = 0.25 * gauss(r);
  for (const slot of plan.slots) {
    const t0 = Math.round((slot.nominal + common + trueLag[slot.speaker]) * sr);
    const a = amp[slot.speaker];
    for (let i = 0; i < probe.length; i++) {
      rec[t0 + i] += a * probe[i];                                  // прямой звук
      rec[t0 + i + Math.round(0.011 * sr)] += 1.5 * a * probe[i];    // эхо: позже и громче
      rec[t0 + i + Math.round(0.034 * sr)] += 0.7 * a * probe[i];
    }
  }
  const est = C.estimateLags(rec, sr, probe, plan, 3);
  for (let i = 0; i < 3; i++) {
    assert.equal(est[i].hits, 3);
    assert.ok(Math.abs(est[i].lag - (common + trueLag[i])) < 0.0003, `speaker ${i}: ${est[i].lag}`);
  }
  const d = C.solveDelays(est.map((e) => e.lag));
  // самая медленная (№1) не задерживается, остальные дотягиваются до неё
  assert.ok(Math.abs(d[1]) < 1e-9);
  assert.ok(Math.abs(d[0] - (0.21 - 0.045)) < 0.0004);
  assert.ok(Math.abs(d[2] - (0.21 - 0.13)) < 0.0004);
});

test('estimateLags: колонку, которой не слышно, помечает NaN', () => {
  const sr = 48000, r = rng(5), probe = C.makeChirp(sr), plan = C.planCalibration(2, 2);
  const rec = new Float32Array(Math.ceil(plan.duration * sr));
  for (let i = 0; i < rec.length; i++) rec[i] = 0.1 * gauss(r);
  for (const slot of plan.slots) if (slot.speaker === 0) {
    const t0 = Math.round((slot.nominal + 0.1) * sr);
    for (let i = 0; i < probe.length; i++) rec[t0 + i] += 0.5 * probe[i];
  }
  const est = C.estimateLags(rec, sr, probe, plan, 2);
  assert.ok(Number.isFinite(est[0].lag));
  assert.ok(Number.isNaN(est[1].lag));
  assert.ok(Number.isNaN(C.solveDelays(est.map((e) => e.lag))[1]));
});

test('solveDelays накапливает уже применённые задержки', () => {
  // колонка 0 уже стоит с 100 мс; замер показал, что она теперь на 20 мс отстаёт от колонки 1
  const d = C.solveDelays([0.02, 0.0], [0.1, 0.0]);
  assert.ok(Math.abs(d[0] - 0.1) < 1e-12);
  assert.ok(Math.abs(d[1] - 0.02) < 1e-12);
});

test('ClockMap оценивает дрейф 120 ppm сквозь шум 3 мс', () => {
  const r = rng(21), m = new C.ClockMap(60);
  const drift = 1 + 120e-6;
  for (let i = 0; i < 60; i++) {
    const perf = 100 + i * 0.1;
    m.add(perf, 5 + (perf - 100) * drift + 0.003 * gauss(r));
  }
  assert.ok(m.ready);
  assert.ok(Math.abs(m.b - drift) < 150e-6, `b=${m.b}`);
  const predicted = m.ctxAt(106);
  const truth = 5 + 6 * drift;
  assert.ok(Math.abs(predicted - truth) < 0.002, `err=${predicted - truth}`);
});

test('controlRate: мёртвая зона, ограничение скорости и ресинхронизация', () => {
  assert.equal(C.controlRate(0.0005, 1).rate, 1);
  assert.ok(C.controlRate(0.005, 1).rate < 1);       // убежала вперёд — замедляем
  assert.ok(C.controlRate(-0.005, 1).rate > 1);      // отстала — ускоряем
  assert.ok(Math.abs(C.controlRate(0.05, 1).rate - 1) <= 0.004 + 1e-12);
  assert.ok(Math.abs(C.controlRate(0.008, 1).rate - 1) <= 0.0008 + 1e-12);
  assert.equal(C.controlRate(0.5, 1).resync, true);
  // прямая связь компенсирует дрейф
  assert.ok(Math.abs(C.controlRate(0, 1.0001).rate - 1 / 1.0001) < 1e-12);
});

test('замкнутый контур: две колонки с дрейфом ±150 ppm и стартовым сдвигом 40 мс сходятся', () => {
  // Имитация: «настоящее» время идёт по часам страницы; у каждой колонки свои часы.
  const r = rng(99);
  const devs = [
    { b: 1 + 150e-6, tl: new C.Timeline(0, 0, 1), clock: new C.ClockMap(50) },
    { b: 1 - 150e-6, tl: new C.Timeline(0, 0.040, 1), clock: new C.ClockMap(50) }, // сразу на 40 мс впереди
  ];
  const dt = 0.1, ticks = 1500;                    // 150 секунд
  const errs = [[], []];
  for (let k = 0; k <= ticks; k++) {
    const perf = 10 + k * dt;
    devs.forEach((d, i) => {
      const ctxNow = (perf - 10) * d.b;
      d.clock.add(perf, ctxNow + 0.002 * gauss(r));          // шум замера 2 мс
      if (k % 10 === 0 && d.clock.ready) {                    // регулятор раз в секунду
        const heard = d.tl.at(d.clock.ctxAt(perf));
        const e = heard - (perf - 10);
        errs[i].push(e);
        const c = C.controlRate(e, d.clock.b);
        if (!c.resync) d.tl.setRate(ctxNow, c.rate);
      }
    });
  }
  for (let i = 0; i < 2; i++) {
    const tail = errs[i].slice(-30).map(Math.abs);
    const worst = Math.max.apply(null, tail);
    assert.ok(worst < 0.004, `колонка ${i}: хвост ошибки ${worst}`);
  }
});

test('clickTrack: щелчки в нужные моменты', () => {
  const sr = 44100, t = C.clickTrack(sr, 5, 1);
  for (let c = 0; c < 5; c++) {
    let peak = 0;
    for (let i = 0; i < sr * 0.012; i++) peak = Math.max(peak, Math.abs(t[c * sr + i]));
    assert.ok(peak > 0.3);
  }
  let mid = 0;
  for (let i = Math.round(sr * 0.2); i < Math.round(sr * 0.9); i++) mid = Math.max(mid, Math.abs(t[i]));
  assert.equal(mid, 0);
});
