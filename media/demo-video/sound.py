"""Sound design for the Cleanroom demo: synthesized SFX on the cue sheet, a scored music bed, the
af_heart voice, ducking, reverb sends and a mastered stereo mix. Everything is generated here."""
import json
import numpy as np
import soundfile as sf
from scipy import signal

SR = 48000
rng = np.random.default_rng(2026)
TL = json.load(open("timeline.json"))
CUES = json.load(open("cues.json"))["cues"]
TOTAL = TL["total"] + 0.5
N = int(TOTAL * SR)


def tt(d):
    return np.arange(int(d * SR)) / SR


def env_ad(n, a, d, curve=4.0):
    """attack (s), exponential decay over the rest."""
    x = np.arange(n) / SR
    e = np.where(x < a, x / max(a, 1e-4), np.exp(-curve * (x - a) / max(d, 1e-4)))
    return e


def sos(kind, f, order=4):
    return signal.butter(order, f, btype=kind, fs=SR, output="sos")


def filt(x, kind, f, order=4):
    return signal.sosfilt(sos(kind, f, order), x)


def sweep_bp(x, f0, f1, q=1.2, blocks=96, curve=None):
    """band-pass whose centre moves f0 -> f1 (log), in blocks with carried filter state."""
    out = np.zeros_like(x)
    n = len(x)
    edges = np.linspace(0, n, blocks + 1).astype(int)
    zi = None
    for i in range(blocks):
        p = i / max(1, blocks - 1)
        if curve is not None:
            p = curve(p)
        fc = f0 * (f1 / f0) ** p
        lo, hi = fc / (1 + 1 / (2 * q)), min(fc * (1 + 1 / (2 * q)), SR / 2 - 100)
        s = signal.butter(2, [max(lo, 20), hi], btype="bandpass", fs=SR, output="sos")
        if zi is None:
            zi = np.zeros((s.shape[0], 2))
        seg, zi = signal.sosfilt(s, x[edges[i]:edges[i + 1]], zi=zi)
        out[edges[i]:edges[i + 1]] = seg
    return out


def pink(n):
    w = rng.standard_normal(n)
    b = [0.049922035, -0.095993537, 0.050612699, -0.004408786]
    a = [1, -2.494956002, 2.017265875, -0.522189400]
    p = signal.lfilter(b, a, w)
    return p / (np.abs(p).max() + 1e-9)


def norm(x, peak=1.0):
    m = np.abs(x).max()
    return x * (peak / m) if m > 0 else x


def pan(x, p):
    """mono -> stereo; p in [-1, 1], scalar or per-sample."""
    p = np.asarray(p)
    l, r = np.cos((p + 1) * np.pi / 4), np.sin((p + 1) * np.pi / 4)
    return np.stack([x * l, x * r], axis=1)


def bell(f, d, ratio=1.4, idx=3.0, decay=5.0):
    t = tt(d)
    mod = idx * np.exp(-decay * 0.8 * t) * np.sin(2 * np.pi * f * ratio * t)
    return np.sin(2 * np.pi * f * t + mod) * np.exp(-decay * t / d * 1.0) * np.minimum(1, t / 0.003)


def sub_drop(f0, f1, d, decay=3.0):
    t = tt(d)
    f = f1 + (f0 - f1) * np.exp(-t * 6 / d)
    ph = 2 * np.pi * np.cumsum(f) / SR
    return np.sin(ph) * np.exp(-decay * t / d) * np.minimum(1, t / 0.004)


def click(d=0.004, fc=3000):
    n = int(d * SR)
    return filt(rng.standard_normal(n) * np.exp(-np.arange(n) / (n / 5)), "bandpass", [fc * 0.6, min(fc * 1.6, 20000)], 2)


# ---- SFX library -----------------------------------------------------------------------------
def sfx(kind, dur=None):
    """returns (stereo array, reverb send 0..1)"""
    if kind in ("whoosh", "whoosh_fast", "swoosh_small"):
        d = {"whoosh": 1.0, "whoosh_fast": 0.55, "swoosh_small": 0.38}[kind]
        n = int(d * SR)
        x = pink(n) * 0.6 + rng.standard_normal(n) * 0.4
        f0, f1 = {"whoosh": (260, 2600), "whoosh_fast": (500, 5200), "swoosh_small": (1500, 7000)}[kind]
        x = sweep_bp(x, f0, f1, q=0.9, curve=lambda p: np.sin(p * np.pi / 2) ** 1.3)
        e = np.sin(np.linspace(0, np.pi, n)) ** 2.2
        e = e * np.linspace(0.6, 1.0, n)
        x = norm(x * e)
        g = {"whoosh": 0.55, "whoosh_fast": 0.5, "swoosh_small": 0.28}[kind]
        return pan(x * g, np.linspace(-0.7, 0.7, n)), 0.35
    if kind in ("riser", "riser_soft"):
        d = dur or 1.2
        t = tt(d)
        n = len(t)
        p = (t / d) ** 2
        f = 140 * (8 ** p)
        tone = np.zeros(n)
        for det in (-0.006, 0, 0.007):
            ph = 2 * np.pi * np.cumsum(f * (1 + det)) / SR
            tone += signal.sawtooth(ph) * 0.33
        tone = sweep_bp(tone, 300, 4500, q=0.7)
        nz = sweep_bp(rng.standard_normal(n), 400, 9000, q=0.8)
        e = (t / d) ** 2.4
        if kind == "riser_soft":
            sh = sum(np.sin(2 * np.pi * fr * t * (1 + 0.5 * p)) for fr in (880, 1320, 1760)) / 3
            x = norm(sh * e * 0.6 + nz * e * 0.5) * 0.25
            return pan(x, 0), 0.6
        x = norm(tone * 0.6 + nz * 0.7) * e
        x[-int(0.008 * SR):] *= np.linspace(1, 0, int(0.008 * SR))
        return pan(x * 0.42, np.sin(t * 9) * 0.25), 0.4
    if kind in ("impact", "impact_big"):
        big = kind == "impact_big"
        d = 2.6 if big else 1.4
        n = int(d * SR)
        sub = sub_drop(95 if big else 110, 34, d, 2.6 if big else 3.4)
        body = filt(rng.standard_normal(n), "lowpass", 900) * env_ad(n, 0.002, 0.18, 5)
        tr = np.zeros(n)
        c = click(0.006, 2500)
        tr[:len(c)] = c * 2.5
        metal = np.zeros(n)
        if big:
            t = tt(d)
            for fr, a in ((211, .5), (347, .35), (589, .25), (1033, .15)):
                metal += a * np.sin(2 * np.pi * fr * t) * np.exp(-t * 3.2)
        x = norm(sub * 1.0 + norm(body) * 0.55 + tr + metal * 0.35)
        return pan(x * (0.95 if big else 0.8), 0), 0.55 if big else 0.4
    if kind == "shimmer":
        d = 3.0
        t = tt(d)
        x = np.zeros(len(t))
        for i, fr in enumerate((1318.5, 1567.98, 1975.5, 2637.0, 3135.96)):
            x += np.sin(2 * np.pi * fr * (1 + rng.uniform(-.002, .002)) * t) * np.exp(-t * (1.4 + i * .25)) * (0.5 + 0.5 * np.sin(2 * np.pi * (5 + i) * t))
        x = norm(x) * np.minimum(1, t / 0.05)
        return np.stack([x * 0.16, np.roll(x, 300) * 0.16], 1), 0.8
    if kind == "swell_soft":
        d = 2.2
        t = tt(d)
        x = sum(np.sin(2 * np.pi * fr * t) for fr in (220, 277.18, 329.63, 440)) / 4
        e = np.sin(np.pi * np.minimum(1, t / d)) ** 2
        return pan(x * e * 0.12, 0), 0.7
    if kind in ("tick", "pop", "ui_in", "ui_out"):
        if kind == "tick":
            t = tt(0.03)
            x = np.sin(2 * np.pi * 2600 * t) * np.exp(-t * 260)
            c = click(0.003, 6000)
            x[:len(c)] += c * 0.6
            return pan(norm(x) * 0.18, rng.uniform(-.3, .3)), 0.15
        if kind == "pop":
            t = tt(0.09)
            f = 520 + 520 * (t / 0.09)
            x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 55)
            return pan(norm(x) * 0.26, rng.uniform(-.2, .2)), 0.25
        t = tt(0.05)
        a, b = (660, 990) if kind == "ui_in" else (990, 620)
        x = np.concatenate([np.sin(2 * np.pi * a * t) * np.exp(-t * 70), np.sin(2 * np.pi * b * t) * np.exp(-t * 55)])
        w, _ = sfx("swoosh_small")
        out = w * 0.45
        out[:len(x)] += pan(x * 0.2, 0)
        return out, 0.3
    if kind == "slab":
        d = 0.5
        t = tt(d)
        x = np.sin(2 * np.pi * 165 * t) * np.exp(-t * 14) + 0.5 * np.sin(2 * np.pi * 330 * t) * np.exp(-t * 20)
        x += filt(rng.standard_normal(len(t)), "bandpass", [800, 4000]) * np.exp(-t * 60) * 0.5
        h = np.sin(2 * np.pi * 2093 * t) * np.exp(-t * 30) * 0.25
        return pan(norm(x + h) * 0.4, 0), 0.35
    if kind in ("type", "count"):
        d = dur or 1.0
        n = int(d * SR)
        out = np.zeros(n + SR // 10)
        pos = 0.0
        k = 0
        while pos < d:
            i = int(pos * SR)
            c = click(0.007, rng.uniform(2200, 4200)) * rng.uniform(.6, 1.0)
            th = np.sin(2 * np.pi * rng.uniform(110, 150) * tt(0.012)) * np.exp(-tt(0.012) * 300) * 0.5
            out[i:i + len(c)] += c
            out[i:i + len(th)] += th
            if kind == "count":
                pos += max(0.025, 0.09 * (1 - pos / d) ** 1.5)
            else:
                pos += rng.uniform(0.045, 0.11) * (2.2 if rng.random() < 0.08 else 1)
            k += 1
        x = norm(out) * (0.22 if kind == "type" else 0.18)
        return pan(x, rng.uniform(-.15, .15)), 0.12
    if kind in ("glitch", "glitch_small"):
        d = 0.5 if kind == "glitch" else 0.22
        n = int(d * SR)
        x = np.zeros(n)
        i = 0
        while i < n:
            L = min(int(rng.uniform(0.012, 0.05) * SR), n - i)
            mode = rng.integers(0, 3)
            seg = np.arange(L) / SR
            if mode == 0:
                s = signal.square(2 * np.pi * rng.uniform(80, 900) * seg)
            elif mode == 1:
                s = rng.standard_normal(L)
                hold = int(rng.uniform(4, 30))
                s = np.repeat(s[::hold], hold)[:L]
                s = np.pad(s, (0, L - len(s)))
            else:
                s = np.sin(2 * np.pi * rng.uniform(1000, 4000) * seg) * (rng.random() < 0.7)
            x[i:i + L] = s * rng.uniform(.4, 1)
            i += L
        x = np.round(x * 6) / 6
        x = filt(x, "highpass", 120) * np.linspace(1, .4, n)
        return pan(norm(x) * (0.32 if kind == "glitch" else 0.22), np.sign(np.sin(np.arange(n) / 900)) * 0.5), 0.2
    if kind == "error":
        d = 0.42
        t = tt(d)
        f = np.where(t < 0.18, 330, 233)
        x = signal.sawtooth(2 * np.pi * np.cumsum(f) / SR) * 0.6 + signal.square(2 * np.pi * np.cumsum(f * 0.5) / SR) * 0.4
        x = filt(x, "lowpass", 1800) * np.minimum(1, (d - t) / 0.05) * np.minimum(1, t / 0.004)
        return pan(norm(x) * 0.26, 0), 0.25
    if kind in ("chime", "chime_small", "chime_big"):
        if kind == "chime_small":
            x = bell(1046.5, 1.6, 2.0, 2.0, 4.5)
        elif kind == "chime":
            a = bell(880, 1.9, 1.4, 2.6, 4.0)
            b = bell(1318.5, 1.8, 1.4, 2.4, 4.0)
            x = np.zeros(len(a) + int(0.09 * SR))
            x[:len(a)] += a
            x[int(0.09 * SR):int(0.09 * SR) + len(b)] += b
        else:
            notes = (523.25, 659.25, 783.99, 1046.5, 1318.5)
            x = np.zeros(int(2.8 * SR))
            for k, fr in enumerate(notes):
                bl = bell(fr, 2.2, 2.0, 2.2, 3.6)
                o = int(k * 0.065 * SR)
                x[o:o + len(bl)] += bl * (1 - k * 0.08)
        return pan(norm(x) * (0.2 if kind == "chime_small" else 0.27), 0), 0.6
    if kind == "stamp":
        d = 0.6
        t = tt(d)
        x = np.sin(2 * np.pi * 85 * t) * np.exp(-t * 16) + filt(rng.standard_normal(len(t)), "bandpass", [300, 3000]) * np.exp(-t * 45) * 0.8
        c = click(0.005, 1800)
        x[:len(c)] += c * 2
        return pan(norm(x) * 0.62, 0), 0.3
    if kind == "lock":
        x = np.zeros(int(0.5 * SR))
        for o, fc in ((0, 3500), (0.035, 5200)):
            c = click(0.006, fc)
            i = int(o * SR)
            x[i:i + len(c)] += c
        t = tt(0.5)
        x += np.sin(2 * np.pi * 120 * t) * np.exp(-t * 30) * 0.4 + np.sin(2 * np.pi * 2350 * t) * np.exp(-t * 18) * 0.12
        return pan(norm(x) * 0.36, 0), 0.4
    if kind == "drop":
        t = tt(0.3)
        f = 1300 * np.exp(-t * 7) + 250
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)
        return pan(norm(x) * 0.2, 0), 0.3
    if kind == "zap":
        t = tt(0.32)
        x = signal.sawtooth(2 * np.pi * np.cumsum(900 + 600 * np.sin(2 * np.pi * 37 * t)) / SR)
        x = filt(x + rng.standard_normal(len(t)) * (rng.random(len(t)) < .05) * 3, "highpass", 600) * np.exp(-t * 11)
        return pan(norm(x) * 0.22, 0.25), 0.3
    if kind == "scan":
        d = dur or 2.0
        n = int(d * SR)
        out = np.zeros(n + SR // 10)
        pos = 0.0
        while pos < d:
            i = int(pos * SR)
            b = np.sin(2 * np.pi * rng.uniform(1600, 3600) * tt(0.02)) * np.exp(-tt(0.02) * 120)
            out[i:i + len(b)] += b * rng.uniform(.3, 1)
            pos += rng.uniform(0.035, 0.07)
        bed = filt(rng.standard_normal(len(out)), "bandpass", [2000, 6000]) * 0.15 * (0.6 + 0.4 * np.sin(2 * np.pi * 7 * np.arange(len(out)) / SR))
        fade = np.minimum(1, np.minimum(np.arange(len(out)) / (0.2 * SR), (len(out) - np.arange(len(out))) / (0.3 * SR)))
        x = norm(out + bed) * fade * 0.11
        return pan(x, np.sin(np.arange(len(x)) / SR * 3) * 0.5), 0.25
    if kind == "vault":
        d = 1.6
        t = tt(d)
        x = np.sin(2 * np.pi * 70 * t) * np.exp(-t * 6)
        for fr, a in ((420, .3), (690, .22), (1150, .14)):
            x += a * np.sin(2 * np.pi * fr * t) * np.exp(-t * 4)
        x += sweep_bp(rng.standard_normal(len(t)), 2000, 400, q=0.8) * np.exp(-t * 2.5) * 0.5
        c = click(0.008, 1500)
        x[:len(c)] += c * 2
        return pan(norm(x) * 0.5, 0), 0.5
    if kind == "sub_end":
        x = sub_drop(60, 26, 4.0, 2.2)
        return pan(norm(x) * 0.7, 0), 0.6
    raise ValueError(kind)


# ---- music bed ------------------------------------------------------------------------------------
BPM = 92.0
BEAT = 60 / BPM
BAR = 4 * BEAT
# A minor: Am9, Fmaj7, Cmaj7(add9), G6sus
CHORDS = [[57, 60, 64, 67, 71], [53, 57, 60, 64, 67], [48, 55, 60, 64, 62 + 12], [55, 59, 62, 64, 69]]
mtof = lambda m: 440 * 2 ** ((m - 69) / 12)


def scene_at(t):
    for s in TL["scenes"]:
        if s["start"] <= t < s["end"]:
            return s["name"]
    return TL["scenes"][-1]["name"]


# intensity per scene: (pad, sub, hats, kick, arp)
LEVEL = {"open": (.7, .3, 0, 0, 0), "problem": (.8, .7, 0, 0, .25), "band": (.85, .8, .5, 0, .35), "wall": (.85, .85, .6, .7, .45),
         "ticket": (.8, 1, .8, .9, .7), "sealed": (.85, .8, .5, .4, .6), "room": (.95, 1, .9, 1, .85), "audit": (.8, 1, .8, .9, .7),
         "proof": (.85, .9, .7, .7, .6), "close": (1, .8, .3, .2, .4)}


def level_curve(idx):
    """per-sample level of one layer with 1.2s crossfades at scene changes."""
    v = np.zeros(N)
    for s in TL["scenes"]:
        a, b = int(s["start"] * SR), int(s["end"] * SR)
        v[a:b] = LEVEL[s["name"]][idx]
    v[int(TL["scenes"][-1]["end"] * SR):] = 0
    k = int(1.2 * SR)
    return np.convolve(v, np.ones(k) / k, mode="same")


def music():
    t = np.arange(N) / SR
    out = np.zeros((N, 2))
    bars = int(TOTAL / BAR) + 2
    # pad: detuned saws per chord, crossfaded bar to bar (2 bars per chord)
    pad = np.zeros((N, 2))
    for b in range(0, bars, 2):
        ch = CHORDS[(b // 2) % 4]
        a0 = int(b * BAR * SR)
        L = int(2 * BAR * SR + 1.5 * SR)
        if a0 >= N:
            break
        L = min(L, N - a0)
        tl = np.arange(L) / SR
        e = np.minimum(1, tl / 1.1) * np.minimum(1, (L / SR - tl) / 1.5)
        for j, m in enumerate(ch):
            f = mtof(m)
            for det, pn in ((-0.008, -0.6), (0.0, 0.0), (0.009, 0.6)):
                ph = rng.uniform(0, 6.28)
                w = signal.sawtooth(2 * np.pi * f * (1 + det) * tl + ph) * e * 0.08
                pad[a0:a0 + L] += pan(w, pn * 0.8)
    lfo = 900 + 500 * np.sin(2 * np.pi * t / 11)
    for c in range(2):   # slow filter movement via blocks
        y = np.zeros(N)
        blk = SR // 4
        zi = None
        for i in range(0, N, blk):
            s = signal.butter(2, lfo[i], btype="lowpass", fs=SR, output="sos")
            if zi is None:
                zi = np.zeros((s.shape[0], 2))
            y[i:i + blk], zi = signal.sosfilt(s, pad[i:i + blk, c], zi=zi)
        pad[:, c] = y
    out += pad * level_curve(0)[:, None] * 0.9
    # sub bass: chord root, long notes
    sub = np.zeros(N)
    for b in range(bars):
        a0 = int(b * BAR * SR)
        if a0 >= N:
            break
        L = min(int(BAR * SR), N - a0)
        tl = np.arange(L) / SR
        f = mtof(CHORDS[(b // 2) % 4][0] - 12)
        sub[a0:a0 + L] += np.sin(2 * np.pi * f * tl) * np.minimum(1, tl / .08) * np.exp(-tl * .35) * 0.35
    out += pan(sub, 0) * level_curve(1)[:, None]
    # drums
    kick = np.zeros(N)
    hats = np.zeros(N)
    nb = int(TOTAL / BEAT) + 1
    kk = sub_drop(150, 48, 0.45, 5.0) * 0.6
    hh = filt(rng.standard_normal(int(0.05 * SR)), "highpass", 7000) * np.exp(-np.arange(int(0.05 * SR)) / (0.008 * SR)) * 0.18
    for k in range(nb):
        i = int(k * BEAT * SR)
        if k % 2 == 0 and i + len(kk) < N:
            kick[i:i + len(kk)] += kk
        for half in (0.5,):
            j = int((k + half) * BEAT * SR)
            if j + len(hh) < N:
                hats[j:j + len(hh)] += hh * (1.0 if k % 2 else 0.7)
    out += pan(kick, 0) * level_curve(3)[:, None]
    out += np.stack([hats * 0.8, np.roll(hats, 220)], 1) * level_curve(2)[:, None]
    # arp: 16ths over chord tones, plucky
    arp = np.zeros((N, 2))
    step = BEAT / 4
    ns = int(TOTAL / step)
    pl = int(0.22 * SR)
    tl = np.arange(pl) / SR
    pattern = [0, 2, 4, 2, 1, 3, 4, 3]
    for k in range(ns):
        i = int(k * step * SR)
        if i + pl >= N:
            break
        ch = CHORDS[(int(k * step / BAR) // 2) % 4]
        m = ch[pattern[k % 8] % len(ch)] + 12
        f = mtof(m)
        w = (np.sin(2 * np.pi * f * tl) * 0.7 + signal.sawtooth(2 * np.pi * f * tl) * 0.15) * np.exp(-tl * 22) * 0.09
        arp[i:i + pl] += pan(w, 0.45 if k % 2 else -0.45)
    out += arp * level_curve(4)[:, None]
    # master fade at the very end
    endt = TL["scenes"][-1]["end"]
    fade = np.clip((endt - t) / 3.0, 0, 1)
    fadein = np.clip(t / 1.5, 0, 1)
    return out * (fade * fadein)[:, None]


# ---- voice ---------------------------------------------------------------------------------------
def voice():
    v = np.zeros(N)
    for ln in TL["lines"]:
        x, sr = sf.read(f"vo/{ln['id']}.wav")
        x = signal.resample_poly(x, SR, sr)
        i = int(ln["start"] * SR)
        v[i:i + len(x)] += x[:max(0, N - i)]
    v = filt(v, "highpass", 75, 2)
    # gentle presence lift (2.5-6 kHz) and warmth
    v = v + 0.18 * filt(v, "bandpass", [2500, 6000], 2) + 0.08 * filt(v, "bandpass", [150, 400], 2)
    # RMS compressor (2.5:1 over -20 dBFS)
    rms = np.sqrt(np.convolve(v ** 2, np.ones(480) / 480, mode="same") + 1e-12)
    db = 20 * np.log10(rms)
    over = np.maximum(0, db + 20)
    gain = 10 ** (-(over * (1 - 1 / 2.5)) / 20)
    gain = signal.sosfilt(sos("lowpass", 30, 1), gain)
    v = v * gain
    return v


def reverb_ir(d=2.4, pre=0.02):
    n = int(d * SR)
    t = np.arange(n) / SR
    ir = np.zeros((n, 2))
    for c in range(2):
        x = rng.standard_normal(n) * np.exp(-t * 3.2 / d * 2.3)
        x = filt(x, "lowpass", 6500, 2)
        ir[:, c] = x
    ir[: int(pre * SR)] = 0
    return ir / np.sqrt((ir ** 2).sum(0)).max()


def main():
    sfx_bus = np.zeros((N, 2))
    send = np.zeros((N, 2))
    for c in CUES:
        x, s = sfx(c["type"], c.get("dur"))
        x = x * c.get("gain", 1.0)
        i = int(c["t"] * SR)
        if i >= N:
            continue
        L = min(len(x), N - i)
        sfx_bus[i:i + L] += x[:L]
        send[i:i + L] += x[:L] * s
    ir = reverb_ir()
    wet = np.stack([signal.fftconvolve(send[:, c], ir[:, c])[:N] for c in range(2)], 1)
    sfx_bus = sfx_bus + wet * 0.45
    mus = music()
    v = voice()
    vwet = np.stack([signal.fftconvolve(v, reverb_ir(0.6, 0.008)[:, c])[:N] for c in range(2)], 1)
    vst = np.stack([v, v], 1) + vwet * 0.06
    # duck music (and lightly the SFX) under the voice
    venv = np.sqrt(np.convolve(v ** 2, np.ones(2400) / 2400, mode="same"))
    key = np.clip(venv / (np.percentile(venv[venv > 1e-4], 60) + 1e-9), 0, 1)
    att = signal.sosfilt(sos("lowpass", 3, 1), key)
    duck = 1 - 0.72 * np.clip(np.maximum(key, att), 0, 1)
    duck = signal.sosfilt(sos("lowpass", 2.5, 1), duck)
    mix = vst * 1.0 + mus * 0.46 * duck[:, None] + sfx_bus * 0.8 * (0.75 + 0.25 * duck)[:, None]
    sp = np.zeros(N, bool)
    for ln in TL["lines"]:
        sp[int(ln["start"] * SR):int((ln["start"] + ln["dur"]) * SR)] = True
    hp = lambda x: np.stack([filt(x[:, c], "highpass", 250, 2) for c in range(2)], 1)
    rd = lambda x: 20 * np.log10(np.sqrt((hp(x)[sp] ** 2).mean()) + 1e-12)
    mpart, fpart = mus * 0.46 * duck[:, None], sfx_bus * 0.8 * (0.75 + 0.25 * duck)[:, None]
    print("during speech (>250 Hz): voice %.1f  music %.1f  sfx %.1f dB" % (rd(vst), rd(mpart), rd(fpart)))
    # loudness to -14 LUFS, then a soft limiter at -1 dBTP
    import pyloudnorm as pyln
    meter = pyln.Meter(SR)
    lufs = meter.integrated_loudness(mix)
    mix = mix * 10 ** ((-14.0 - lufs) / 20)
    ceil = 10 ** (-1.2 / 20)
    mix = np.where(np.abs(mix) > ceil * 0.8, np.sign(mix) * (ceil * 0.8 + (ceil * 0.2) * np.tanh((np.abs(mix) - ceil * 0.8) / (ceil * 0.2))), mix)
    print("pre-LUFS", round(lufs, 1), "post-LUFS", round(meter.integrated_loudness(mix), 1), "peak", round(20 * np.log10(np.abs(mix).max()), 2))
    sf.write("mix.wav", mix.astype(np.float32), SR, subtype="PCM_24")
    sf.write("stems_voice.wav", vst.astype(np.float32), SR)
    sf.write("stems_music.wav", (mus * 0.55).astype(np.float32), SR)
    sf.write("stems_sfx.wav", (sfx_bus * 0.8).astype(np.float32), SR)


if __name__ == "__main__":
    main()
