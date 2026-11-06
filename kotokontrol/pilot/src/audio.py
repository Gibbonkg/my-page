# Музыка и звуки пилота «Посылка». Всё синтезировано здесь, без сторонних сэмплов.
# python3 audio.py out.wav
import sys
import numpy as np
from scipy.signal import butter, sosfilt

SR = 48000
DUR = 15.0
N = int(SR * DUR)
rng = np.random.default_rng(7)
L = np.zeros(N)
R = np.zeros(N)

def midi(m):
    return 440.0 * 2 ** ((m - 69) / 12)

def env_ad(n, a, d):
    t = np.arange(n) / SR
    e = np.minimum(1, t / max(a, 1e-4)) * np.exp(-t / d)
    return e

def add(sig, t0, gain=1.0, pan=0.0):
    i0 = int(round(t0 * SR))
    if i0 >= N:
        return
    if i0 < 0:
        sig = sig[-i0:]
        i0 = 0
    n = min(len(sig), N - i0)
    gl = gain * np.cos((pan + 1) * np.pi / 4)
    gr = gain * np.sin((pan + 1) * np.pi / 4)
    L[i0:i0 + n] += sig[:n] * gl
    R[i0:i0 + n] += sig[:n] * gr

def filt(x, kind, f, order=2):
    if kind == 'bp':
        sos = butter(order, [f[0] / (SR / 2), f[1] / (SR / 2)], btype='band', output='sos')
    else:
        sos = butter(order, f / (SR / 2), btype=kind, output='sos')
    return sosfilt(sos, x)

def noise(dur):
    return rng.standard_normal(int(dur * SR))

def tsec(dur):
    return np.arange(int(dur * SR)) / SR

# ---------------- instruments ----------------
def marimba(m, dur=0.6, vel=1.0):
    t = tsec(dur); f = midi(m)
    s = np.sin(2 * np.pi * f * t) * np.exp(-t / 0.32)
    s += 0.35 * np.sin(2 * np.pi * f * 3.93 * t) * np.exp(-t / 0.06)
    s += 0.12 * np.sin(2 * np.pi * f * 9.2 * t) * np.exp(-t / 0.02)
    s *= np.minimum(1, t / 0.002)
    return s * vel

def bell(m, dur=1.6, vel=1.0):
    t = tsec(dur); f = midi(m)
    mod = np.sin(2 * np.pi * f * 3.5 * t) * 2.2 * np.exp(-t / 0.4)
    s = np.sin(2 * np.pi * f * t + mod) * np.exp(-t / 0.7)
    s *= np.minimum(1, t / 0.003)
    return s * vel

def pluck(m, dur=0.35, vel=1.0, bright=0.5):
    # Karplus-Strong pizzicato
    f = midi(m); p = int(SR / f); n = int(dur * SR)
    buf = rng.uniform(-1, 1, p)
    out = np.zeros(n)
    for i in range(n):
        v = buf[i % p]
        out[i] = v
        buf[i % p] = 0.5 * (v + buf[(i + 1) % p]) * (0.985 + 0.01 * bright)
    out *= np.exp(-tsec(dur) / 0.12)
    return filt(out, 'lp', 3500) * vel

def bass(m, dur=0.4, vel=1.0):
    t = tsec(dur); f = midi(m)
    saw = 2 * ((f * t) % 1) - 1
    s = filt(saw, 'lp', 600) + 0.6 * np.sin(2 * np.pi * f * t)
    s *= np.minimum(1, t / 0.004) * np.exp(-t / 0.22)
    rel = int(0.02 * SR); s[-rel:] *= np.linspace(1, 0, rel)
    return s * vel

def pad(ms, dur, vel=1.0):
    t = tsec(dur); s = np.zeros_like(t)
    for m in ms:
        for det in (-0.08, 0.08):
            f = midi(m) * 2 ** (det / 12)
            s += 2 * ((f * t + rng.uniform()) % 1) - 1
    s = filt(s, 'lp', 1400)
    a = int(0.25 * SR); r = int(0.4 * SR)
    e = np.ones_like(t); e[:a] = np.linspace(0, 1, a); e[-r:] = np.linspace(1, 0, r)
    return s * e * vel / (len(ms) * 2)

def kick(vel=1.0):
    t = tsec(0.35)
    f = 45 + 110 * np.exp(-t / 0.04)
    ph = 2 * np.pi * np.cumsum(f) / SR
    s = np.sin(ph) * np.exp(-t / 0.13)
    s += 0.3 * filt(noise(0.35), 'lp', 2000) * np.exp(-t / 0.006)
    return s * vel

def clap(vel=1.0):
    t = tsec(0.25)
    n = filt(noise(0.25), 'bp', (900, 3500))
    e = np.exp(-t / 0.05)
    for d in (0.0, 0.011, 0.022):
        e += 0.6 * (t >= d) * np.exp(-np.maximum(0, t - d) / 0.008)
    return n * e * 0.5 * vel

def hat(vel=1.0, dur=0.05):
    t = tsec(dur)
    return filt(noise(dur), 'hp', 7000) * np.exp(-t / 0.012) * vel

# ---------------- music ----------------
BAR0 = 1.0; BEAT = 0.5; STEP = 0.25
def bar_t(b, step=0):
    return BAR0 + b * 2.0 + step * STEP

chords = {0: [60, 64, 67], 1: [57, 60, 64], 2: [53, 57, 60], 3: [60, 64, 67], 4: [57, 60, 64], 5: [53, 57, 60]}
roots = {0: 36, 1: 33, 2: 29, 3: 36, 4: 33, 5: 29}
melody = {
    0: [76, None, 79, None, 81, 79, 76, None],
    1: [72, None, 76, 74, 72, None, 69, None],
    2: [77, None, 81, None, 84, 81, 77, 81],
    3: [84, None, None, 79, 76, 79, 84, None],
}
# intro: soft pad swell before the first downbeat
add(pad([60, 64, 67], 1.1, 0.5), 0.0, 0.18)

for b in range(6):
    t0 = bar_t(b)
    # pad
    if b != 4:
        add(pad([m + 12 for m in chords[b]] if b == 2 else chords[b], 2.0, 1.0), t0, 0.16)
    # melody
    if b in melody:
        for i, m in enumerate(melody[b]):
            if m is not None:
                add(marimba(m, 0.7, 0.9 if i % 2 == 0 else 0.7), t0 + i * STEP, 0.30, pan=0.15)
    # drums & bass
    if b == 4:  # sneaky bar: pizzicato + walking bass, light drums
        for i, m in enumerate([57, None, 60, None, 64, None, 63, 62]):
            if m is not None:
                add(pluck(m + 12, 0.3, 1.0), t0 + i * STEP, 0.42, pan=-0.2)
        for i, m in enumerate([45, 44, 43, 42]):
            add(bass(m, 0.40, 1.0), t0 + i * BEAT, 0.40)
        # suspense: soft minor pad + tick-tock woodblock on every 8th
        add(pad([57, 60, 64], 2.0, 1.0), t0, 0.10)
        for i in range(8):
            tt = tsec(0.06); f = 1250 if i % 2 == 0 else 950
            add(np.sin(2 * np.pi * f * tt) * np.exp(-tt / 0.012), t0 + i * STEP, 0.16, pan=-0.25 if i % 2 == 0 else 0.25)
        for i in range(8):
            add(hat(0.6), t0 + i * STEP + 0.125, 0.10, pan=0.3)
        add(kick(0.7), t0, 0.5)
        continue
    for beat in range(4):
        tb = t0 + beat * BEAT
        if beat in (0, 2):
            add(kick(1.0), tb, 0.62)
        if beat in (1, 3):
            add(clap(1.0), tb, 0.30, pan=-0.05)
        add(hat(0.9), tb + 0.25, 0.12, pan=0.35)
        add(hat(0.5), tb, 0.06, pan=0.35)
    if b == 5:
        bl = [(0, 41), (0.75, 41), (1.0, 43), (1.5, 43), (1.75, 47)]
    else:
        r = roots[b]
        bl = [(0, r), (0.75, r), (1.0, r + 7), (1.5, r + 12), (1.75, r + 7)]
    for off, m in bl:
        add(bass(m + 12, 0.3, 1.0), t0 + off, 0.30)

# bar 6 details: leap run and tension
for i, m in enumerate([77, 79, 81, 84]):
    add(marimba(m, 0.4, 0.9), 11.0 + i * 0.0625 * 2, 0.26, pan=0.1)
for i, m in enumerate([67, 71, 74, 77, 79, 83, 86, 89]):
    add(marimba(m, 0.35, 0.8), 12.0 + i * 0.125, 0.20, pan=0.2)
add(pad([55, 59, 62, 65], 1.0, 1.0), 12.0, 0.14)

# break 13.0-13.5: snare roll + riser
t = tsec(0.5)
roll = np.zeros_like(t)
k = 0.0
while k < 0.5:
    i0 = int(k * SR)
    seg = clap(0.6)[: len(roll) - i0]
    roll[i0:i0 + len(seg)] += seg * (0.3 + 1.4 * k)
    k += 0.07 - 0.11 * k
add(roll, 13.0, 0.35)
rise = filt(noise(0.5), 'bp', (800, 6000)) * (tsec(0.5) / 0.5) ** 2
add(rise, 13.0, 0.18)

# hit at 13.5 + outro
add(kick(1.3), 13.5, 0.8)
crash = filt(noise(1.6), 'hp', 3000) * np.exp(-tsec(1.6) / 0.45)
add(crash, 13.5, 0.16, pan=0.2)
for m in [72, 76, 79, 84]:
    add(bell(m, 1.5, 1.0), 13.5, 0.12)
add(pad([48, 60, 64, 67, 72], 1.5, 1.0), 13.5, 0.24)
add(bass(36, 1.0, 1.0), 13.5, 0.45)
for tt, m in [(14.0, 79), (14.25, 76), (14.5, 72)]:
    add(marimba(m, 0.8, 0.8), tt, 0.26, pan=0.1)

# ---------------- sound design ----------------
def knock():
    t = tsec(0.12)
    s = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.03) + 0.6 * np.sin(2 * np.pi * 430 * t) * np.exp(-t / 0.015)
    s += 0.5 * filt(noise(0.12), 'bp', (300, 2500)) * np.exp(-t / 0.01)
    return s
add(knock(), 0.0, 0.9, pan=0.2)
add(knock(), 0.23, 0.9, pan=0.25)

# falling whistle 0.55-1.0
t = tsec(0.45)
f = 1700 * (500 / 1700) ** (t / 0.45) * (1 + 0.01 * np.sin(2 * np.pi * 9 * t))
add(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.minimum(1, t / 0.05), 0.55, 0.10)

# thud at 1.0
t = tsec(0.6)
f = 40 + 70 * np.exp(-t / 0.05)
th = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.18)
th += 0.5 * filt(noise(0.6), 'lp', 900) * np.exp(-t / 0.06)
add(th, 1.0, 0.95)
add(filt(noise(0.8), 'lp', 700) * np.exp(-tsec(0.8) / 0.25), 1.02, 0.12)  # dust puff

# letter landings 1.22.. (tiny ticks)
for i in range(8):
    add(filt(noise(0.03), 'bp', (2000, 6000)) * np.exp(-tsec(0.03) / 0.006), 1.22 + i * 0.045, 0.10, pan=-0.6 + i * 0.17)

# Vesta entrance boing 2.5
t = tsec(0.4)
f = 330 + 220 * np.sin(2 * np.pi * 7 * t) * np.exp(-t / 0.15) + 200 * t
add(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.15), 2.52, 0.16, pan=0.5)
add(kick(0.4), 3.0, 0.25, pan=0.4)

# tape rip 3.05-4.15 + scissor snips
t = tsec(1.1)
crack = (rng.uniform(size=len(t)) < 0.02).astype(float)
crack = filt(crack, 'lp', 3000)
tape = filt(noise(1.1), 'bp', (1500, 7000)) * (0.5 + 0.5 * np.abs(np.sin(2 * np.pi * 23 * t))) + 3 * crack
tape *= np.minimum(1, t / 0.03) * np.minimum(1, (1.1 - t) / 0.05)
add(tape, 3.05, 0.14, pan=-0.1)
snip_t = 3.05
while snip_t < 4.15:
    tt = tsec(0.03)
    add(filt(noise(0.03), 'hp', 4000) * np.exp(-tt / 0.004) + 0.3 * np.sin(2 * np.pi * 3200 * tt) * np.exp(-tt / 0.008), snip_t, 0.20, pan=0.1)
    snip_t += 2 * np.pi / 40

# route card pop 3.2
add(marimba(88, 0.3, 1.0), 3.1, 0.12, pan=-0.3)

# flaps open 5.0: cardboard fwump + magic chime
t = tsec(0.35)
add(filt(noise(0.35), 'lp', 800) * np.exp(-t / 0.08), 5.0, 0.4)
for i, m in enumerate([84, 88, 91, 96]):
    add(bell(m, 1.2, 1.0), 5.0 + i * 0.06, 0.07, pan=-0.3 + i * 0.2)
shim = filt(noise(1.6), 'bp', (5000, 11000)) * np.exp(-tsec(1.6) / 0.6) * (0.5 + 0.5 * np.sin(2 * np.pi * 13 * tsec(1.6)))
add(shim, 5.0, 0.05)

# item rise whoosh 5.8-6.9
t = tsec(1.1)
fc = 300 + 2500 * (t / 1.1)
wh = noise(1.1)
out = np.zeros_like(wh)
for a in range(0, len(t), 4800):
    b = min(len(t), a + 4800)
    out[a:b] = filt(wh[a:b], 'bp', (max(100, fc[a] * 0.6), fc[a] * 1.6))
add(out * np.sin(np.pi * t / 1.1) ** 2, 5.8, 0.06)

# ta-da 6.95
for i, m in enumerate([72, 76, 79, 84]):
    add(bell(m, 1.0, 1.0), 6.95 + i * 0.05, 0.08, pan=0.3)
# tag pop 7.05 and exit 9.3
t = tsec(0.08)
add(np.sin(2 * np.pi * (500 + 1500 * t / 0.08) * t) * np.exp(-t / 0.02), 7.05, 0.18)
add(filt(noise(0.25), 'bp', (1500, 5000)) * np.sin(np.pi * tsec(0.25) / 0.25), 9.3, 0.05)

# cat steps (soft taps)
for a, b in [(7.35, 8.4), (8.95, 9.95)]:
    st = a
    while st < b:
        tt = tsec(0.04)
        add(filt(noise(0.04), 'lp', 1200) * np.exp(-tt / 0.008), st, 0.08, pan=-0.6)
        st += 0.14
# head turn blip 8.45
t = tsec(0.12)
add(np.sin(2 * np.pi * (900 + 700 * t / 0.12) * t) * np.exp(-t / 0.04), 8.45, 0.06, pan=-0.6)
# butt wiggle rattle 10.35-11.0
t = tsec(0.65)
add(filt(noise(0.65), 'bp', (200, 900)) * (0.5 + 0.5 * np.sign(np.sin(2 * np.pi * 5.4 * t))) * np.sin(np.pi * t / 0.65), 10.35, 0.09, pan=-0.4)
# leap whoosh 11.0
t = tsec(0.5)
wh = filt(noise(0.5), 'bp', (500, 4000)) * np.sin(np.pi * t / 0.5) ** 2
add(wh, 11.0, 0.22, pan=-0.3)
# landing plop 11.5
t = tsec(0.25)
f = 120 + 380 * np.exp(-t / 0.03)
add(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.07), 11.5, 0.5)
add(filt(noise(0.2), 'lp', 600) * np.exp(-tsec(0.2) / 0.05), 11.5, 0.25)
# ears pop 11.62
t = tsec(0.1)
add(np.sin(2 * np.pi * (700 + 900 * t / 0.1) * t) * np.exp(-t / 0.03), 11.62, 0.08)
# "Эй!" sting 12.0
t = tsec(0.18)
add(np.sin(2 * np.pi * np.cumsum(500 + 900 * (t / 0.18)) / SR) * np.exp(-t / 0.08), 12.0, 0.16, pan=0.4)
# stamp raise whistle 12.95-13.42
t = tsec(0.47)
f = 400 * (1300 / 400) ** (t / 0.47)
add(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.minimum(1, t / 0.05) * 0.7, 12.95, 0.07)

# STAMP 13.5: thump + wood clack + ink splat
t = tsec(0.5)
f = 50 + 120 * np.exp(-t / 0.03)
st = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.12)
st += 0.7 * np.sin(2 * np.pi * 820 * t) * np.exp(-t / 0.012)
st += 0.6 * filt(noise(0.5), 'bp', (400, 3000)) * np.exp(-t / 0.02)
add(st, 13.5, 0.9)
splat = filt(noise(0.3), 'lp', 2500) * np.exp(-tsec(0.3) / 0.07) * (rng.uniform(size=int(0.3 * SR)) < 0.3)
add(splat, 13.505, 0.35)

# title letter ticks 13.7..
for i in range(12):
    tt = tsec(0.025)
    add(filt(noise(0.025), 'bp', (2500, 7000)) * np.exp(-tt / 0.005), 13.7 + i * 0.026 + 0.05, 0.08, pan=-0.7 + i * 0.12)

# "мррр" chirp 14.1 (synthetic, not a recording)
t = tsec(0.42)
f0 = 260 + 260 * np.sin(np.pi * np.minimum(1, t / 0.3)) ** 1.2
ph = 2 * np.pi * np.cumsum(f0) / SR
src = sum(np.sin(k * ph) / k for k in range(1, 12))
trem = 0.55 + 0.45 * np.sin(2 * np.pi * 26 * t)
v = filt(src, 'bp', (500, 1400)) + 0.6 * filt(src, 'bp', (1800, 3200))
v *= trem * np.sin(np.pi * t / 0.42) ** 0.7
add(v / np.max(np.abs(v)), 14.1, 0.22, pan=-0.1)

# ---------------- master ----------------
mix = np.stack([L, R], axis=1)
mix = filt(mix.T, 'hp', 25).T
peak = np.max(np.abs(mix))
mix = mix / peak * 0.98
mix = np.tanh(mix * 1.8) / np.tanh(1.8)
fade = int(0.12 * SR)
mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
mix *= 10 ** (-1.0 / 20) / np.max(np.abs(mix))
pcm = (mix * 32767).astype(np.int16)

import wave
with wave.open(sys.argv[1] if len(sys.argv) > 1 else 'audio.wav', 'wb') as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
print('peak dBFS', 20 * np.log10(np.max(np.abs(mix))), 'samples', len(pcm))
