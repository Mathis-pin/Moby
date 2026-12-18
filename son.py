# -*- coding: utf-8 -*-
"""Moby — mastering d'après un morceau de référence, et mixage automatique de pistes.

Tout est calculé ici, avec numpy (aucun modèle à télécharger). Les mesures suivent les normes de la diffusion :
volume ITU-R BS.1770 (LUFS), étendue EBU 3342 (LRA), crêtes vraies suréchantillonnées ×4 (dBTP).

La chaîne de mastering, dans l'ordre :
1. équilibre des fréquences : on compare les spectres des passages forts, à volume égal, et on corrige l'écart
   avec une courbe large et douce (jamais de correction étroite, jamais plus que la limite choisie) ;
2. stéréo : largeur ajustée par zone de fréquences, graves recentrés ;
3. dynamique : compression en 4 bandes, dosée pour rapprocher les variations de celles de la référence ;
4. volume : limiteur à crêtes vraies, poussé jusqu'au niveau visé mais arrêté avant d'écraser le morceau.
"""
import os
import re
import json
import math
import time
import shutil
import subprocess

import outils as O
from outils import ffmpeg_exe, log_error
import tools as T
from tools import tool, F, ToolError, fmt_t

try:
    import numpy as np
except Exception:       # pragma: no cover
    np = None

EPS = 1e-12
SOUND = ("audio", "video")


# ==========================================================================
# Lecture, écriture, filtres
# ==========================================================================
def load(path, sr):
    """Son d'un fichier en stéréo, flottant 32 bits : tableau (n, 2)."""
    r = subprocess.run([ffmpeg_exe(), "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-vn", "-ac", "2", "-af",
                        "aresample=resampler=swr:filter_size=64:cutoff=0.97", "-ar", str(sr), "-f", "f32le", "-"],
                       capture_output=True, creationflags=O.NO_WINDOW, timeout=3600)
    x = np.frombuffer(r.stdout, dtype=np.float32)
    if x.size < 2:
        raise ToolError(f"Aucun son lisible dans « {os.path.basename(path)} ».")
    return np.nan_to_num(x[:x.size // 2 * 2].reshape(-1, 2).copy())


def rate_of(path):
    """Fréquence d'échantillonnage de travail : celle du fichier si elle est courante, sinon 48 kHz."""
    a = next((s for s in T.probe(path).get("streams", []) if s.get("codec_type") == "audio"), {})
    sr = int(a.get("sample_rate") or 0)
    return sr if sr in (44100, 48000, 88200, 96000) else 48000


ENC = {"wav24": (".wav", ["-c:a", "pcm_s24le"]), "wav16": (".wav", ["-c:a", "pcm_s16le"]),
       "flac": (".flac", ["-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"]),
       "mp3": (".mp3", ["-c:a", "libmp3lame", "-b:a", "320k"])}


def save(path, x, sr, args, out_sr=None):
    """Écrit le son ; en 16 bits, un bruit de dispersion (dither) évite la distorsion des passages très doux."""
    if "pcm_s16le" in args:
        rng = np.random.default_rng(7)
        x = x + (rng.random(x.shape, dtype=np.float32) - rng.random(x.shape, dtype=np.float32)) / 32768.0
    cmd = [ffmpeg_exe(), "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "-"] + args + \
          (["-ar", str(out_sr)] if out_sr and out_sr != sr else []) + [path]
    r = subprocess.run(cmd, input=np.ascontiguousarray(x, dtype=np.float32).tobytes(), capture_output=True,
                       creationflags=O.NO_WINDOW, timeout=3600)
    if r.returncode != 0:
        raise ToolError("Écriture impossible : " + r.stderr.decode(errors="replace")[-200:])


def conv(x, h, delay=0):
    """Filtre x (n,) ou (n, c) par la réponse h (par blocs, en fréquence), même longueur ; delay : retard à rattraper."""
    one = x.ndim == 1
    if one:
        x = x[:, None]
    m, n = len(h), x.shape[0]
    size = max(4096, 1 << int(math.ceil(math.log2(4 * m))))
    step = size - m + 1
    H = np.fft.rfft(h, size)[:, None]
    out = np.zeros((n + m + size, x.shape[1]), dtype=np.float32)
    for i in range(0, n, step):
        y = np.fft.irfft(np.fft.rfft(x[i:i + step], size, axis=0) * H, size, axis=0)
        out[i:i + size] += y.astype(np.float32)
    out = out[delay:delay + n]
    return out[:, 0] if one else out


def min_phase(freqs, db, sr, taps=8192):
    """Filtre à phase minimale (aucun pré-écho sur les attaques) qui suit la courbe db(freqs)."""
    N = taps * 4
    f = np.fft.rfftfreq(N, 1 / sr)
    curve = np.interp(np.log(np.maximum(f, 1.0)), np.log(freqs), db)
    logm = curve * math.log(10) / 20
    cep = np.fft.irfft(logm, N)
    fold = np.zeros(N)
    fold[0], fold[N // 2] = cep[0], cep[N // 2]
    fold[1:N // 2] = 2 * cep[1:N // 2]
    h = np.fft.irfft(np.exp(np.fft.rfft(fold)), N)[:taps]
    fade = taps // 4
    h[-fade:] *= 0.5 + 0.5 * np.cos(np.pi * np.arange(fade) / fade)
    return h


def low_fir(fc, sr, taps=2049):
    """Passe-bas à phase linéaire (retard (taps-1)/2) : les bandes obtenues par différence se recollent à l'identique."""
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * fc / sr * n) * np.blackman(taps)
    return h / h.sum()


def _biquad_ir(b, a, sr, n=16384):
    w = np.exp(-2j * np.pi * np.fft.rfftfreq(n, 1.0))
    return np.fft.irfft((b[0] + b[1] * w + b[2] * w ** 2) / (a[0] + a[1] * w + a[2] * w ** 2), n)


_KW = {}


def k_filter(sr):
    """Pondération K de la norme BS.1770 (recalculée pour chaque fréquence d'échantillonnage)."""
    if sr not in _KW:
        f0, g, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
        k = math.tan(math.pi * f0 / sr)
        vh = 10 ** (g / 20)
        vb = vh ** 0.4996667741545416
        a0 = 1 + k / q + k * k
        b1 = [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0]
        a1 = [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
        f0, q = 38.13547087602444, 0.5003270373238773
        k = math.tan(math.pi * f0 / sr)
        a0 = 1 + k / q + k * k
        n = 32768
        h = np.fft.irfft(np.fft.rfft(_biquad_ir(b1, a1, sr, n)) *
                         np.fft.rfft(_biquad_ir([1, -2, 1], [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0], sr, n)), n)
        _KW[sr] = h[:16384]
    return _KW[sr]


def db(v):
    return 20 * np.log10(np.maximum(np.abs(v), EPS))


# ==========================================================================
# Mesures
# ==========================================================================
def _gate(e100):
    """Volume intégré (LUFS) depuis l'énergie pondérée par tranches de 100 ms."""
    if len(e100) < 4:
        z = np.array([e100.mean()]) if len(e100) else np.array([EPS])
    else:
        c = np.concatenate([[0], np.cumsum(e100)])
        z = (c[4:] - c[:-4]) / 4
    L = -0.691 + 10 * np.log10(z + EPS)
    keep = z[L > -70]
    if not len(keep):
        return -70.0
    thr = -0.691 + 10 * math.log10(keep.mean() + EPS) - 10
    keep = z[(L > -70) & (L > thr)]
    return float(-0.691 + 10 * math.log10(keep.mean() + EPS)) if len(keep) else -70.0


def k_energy(x, sr):
    """Énergie pondérée K, somme des deux canaux, par échantillon."""
    y = conv(x, k_filter(sr))
    return (y ** 2).sum(axis=1)


def _blocks(v, hop):
    n = len(v) // hop
    return v[:n * hop].reshape(n, hop).mean(axis=1) if n else np.array([float(v.mean()) if len(v) else 0.0])


def loudness(x, sr, e=None):
    """Volume intégré, volume court terme maximal, étendue (LRA)."""
    e = k_energy(x, sr) if e is None else e
    e100 = _blocks(e, sr // 10)
    I = _gate(e100)
    if len(e100) < 30:
        return {"I": I, "S": I, "LRA": 0.0}
    c = np.concatenate([[0], np.cumsum(e100)])
    st = -0.691 + 10 * np.log10((c[30:] - c[:-30]) / 30 + EPS)
    g = st[(st > -70)]
    lra = 0.0
    if len(g):
        thr = 10 * math.log10(np.mean(10 ** (g / 10))) - 20
        g = g[g > thr]
        lra = float(np.percentile(g, 95) - np.percentile(g, 10)) if len(g) > 2 else 0.0
    return {"I": I, "S": float(st.max()), "LRA": lra}


_OS = None


def peaks4(x):
    """Crête vraie (suréchantillonnée ×4) autour de chaque échantillon, le plus fort des deux canaux."""
    global _OS
    if _OS is None:
        n = np.arange(-24, 24)
        _OS = []
        for p in (0.25, 0.5, 0.75):
            h = np.sinc(n + p) * (0.5 + 0.5 * np.cos(np.pi * (n + p) / 24.5))
            _OS.append((h / h.sum()).astype(np.float32))
    pk = np.abs(x).max(axis=1)
    for c in range(x.shape[1]):
        for h in _OS:
            y = np.abs(np.convolve(x[:, c], h)[23:23 + len(x)])
            np.maximum(pk, y, out=pk)
            np.maximum(pk[:-1], y[1:], out=pk[:-1])     # une crête entre deux échantillons compte pour les deux
            np.maximum(pk[1:], y[:-1], out=pk[1:])
    return pk


GRID = 20.0 * 2 ** (np.arange(0, 121) / 12) if np is not None else None     # 20 Hz → 20 kHz, par douzièmes d'octave


def _smooth(v, width):
    """Lissage d'une courbe de la grille (largeur en octaves)."""
    s = width * 12 / 2.355
    k = np.arange(-int(4 * s) - 1, int(4 * s) + 2)
    w = np.exp(-0.5 * (k / s) ** 2)
    w /= w.sum()
    r = len(k) // 2
    return np.convolve(np.pad(v, r, mode="edge"), w, mode="valid")


def spectrum(x, sr, size=16384):
    """Spectres moyens (milieu, côtés) des passages forts, en dB sur la grille de fréquences."""
    hop = size // 2
    n = 1 + (len(x) - size) // hop if len(x) >= size else 0
    if n < 1:
        x = np.pad(x, ((0, size - len(x)), (0, 0)))
        n = 1
    mid, side = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    lv = np.array([np.mean(x[i * hop:i * hop + size] ** 2) for i in range(n)])
    keep = np.flatnonzero(lv > max(EPS, np.mean(lv[lv > EPS]) * 0.25 if (lv > EPS).any() else 0))     # passages forts
    if len(keep) > 1500:
        keep = keep[np.linspace(0, len(keep) - 1, 1500).astype(int)]
    win = np.hanning(size).astype(np.float32)
    out = []
    f = np.fft.rfftfreq(size, 1 / sr)
    edges = np.concatenate([GRID / 2 ** (1 / 24), [GRID[-1] * 2 ** (1 / 24)]])
    for s in (mid, side):
        p = np.zeros(size // 2 + 1)
        for a in range(0, len(keep), 64):
            fr = np.stack([s[i * hop:i * hop + size] for i in keep[a:a + 64]]) * win
            p += (np.abs(np.fft.rfft(fr, axis=1)) ** 2).sum(axis=0)
        p /= max(1, len(keep)) * (win ** 2).sum() * sr / 2
        c = np.concatenate([[0], np.cumsum(p)]) * (f[1] - f[0])
        at = np.interp(edges, f, c[:-1])
        out.append(10 * np.log10(np.maximum(np.diff(at), 1e-16)))     # puissance par douzième d'octave
    return out


BANDS = [("Graves", 20, 120), ("Bas-médiums", 120, 500), ("Médiums", 500, 2500), ("Présence", 2500, 8000), ("Aigus", 8000, 20000)]


def band_levels(sp):
    p = 10 ** (sp / 10)
    tot = p.sum()
    return [10 * math.log10(p[(GRID >= a) & (GRID < b)].sum() / tot + EPS) for _, a, b in BANDS]


def analyse(x, sr):
    """Carte d'identité sonore d'un morceau."""
    L = loudness(x, sr)
    tp = float(db(peaks4(x).max()))
    m, s = spectrum(x, sr)
    pm, ps = (10 ** (m / 10)).sum(), (10 ** (s / 10)).sum()
    lo = GRID < 120
    sl = float((10 ** (s[lo] / 10)).sum() / max(EPS, (10 ** (m[lo] / 10)).sum()))
    a = np.abs(x).max(axis=1)
    top = a.max()
    flat = 0
    if top > 0.5:       # échantillons consécutifs collés au maximum : mixage déjà écrêté
        hit = a >= top * 0.9995
        flat = int((hit[2:] & hit[1:-1] & hit[:-2]).sum())
    mono = ps < pm * 1e-6
    corr = 1.0 if mono else float(np.mean(x[:, 0] * x[:, 1]) / max(EPS, math.sqrt(np.mean(x[:, 0] ** 2) * np.mean(x[:, 1] ** 2))))
    return {**L, "TP": tp, "PLR": tp - L["I"], "mid": m, "side": s, "width": 0.0 if mono else 100 * 10 ** (float((s - m)[(GRID > 200) & (GRID < 10000)].mean()) / 20), "mono": mono,
            "corr": corr, "low_side": sl, "clip": flat, "dur": len(x) / sr, "bands": band_levels(m)}


# ==========================================================================
# 1-2. Équilibre des fréquences et stéréo
# ==========================================================================
# équilibre « neutre » sans référence : pente moyenne des masters récents (par douzième d'octave)
_NEUTRAL = [(20, -13), (32, -5), (50, 0), (80, 0.5), (120, -1), (250, -4.5), (500, -7), (1000, -9.5), (2000, -12), (4000, -14.5),
            (8000, -18.5), (12000, -22.5), (16000, -28), (20000, -37)]


def neutral_curve():
    f, v = zip(*_NEUTRAL)
    return np.interp(np.log(GRID), np.log(f), v)


def _pts(points):
    """Écarts au neutre (fréquence, dB) → courbe douce."""
    if not points:
        return np.zeros_like(GRID)
    f, v = zip(*([(16, points[0][1])] + points + [(22000, points[-1][1])]))
    return _smooth(np.interp(np.log(GRID), np.log(f), v), 0.5)


# styles de mastering : équilibre visé (écarts au neutre), volume, réglages conseillés, densité typique (PLR, dB)
MSTYLES = {
    "neutre": ("Neutre", {"pts": [], "lufs": -14, "plr": 10, "sets": {"eq": 75, "dyn": 60, "stereo": 60, "power": "normal"}}),
    "pop": ("Pop, variété", {"pts": [(40, 0.5), (80, 1), (250, -0.5), (1000, 0), (3000, 1), (10000, 1.5), (16000, 1)], "lufs": -11, "plr": 9,
                             "sets": {"eq": 75, "dyn": 60, "stereo": 65, "power": "normal"}}),
    "rap": ("Rap, trap, drill", {"pts": [(30, 2.5), (50, 3), (80, 2), (250, -1.5), (500, -1), (1000, 0), (3000, 1), (8000, 1.5), (14000, 1.5)],
                                 "lufs": -9, "plr": 8, "spread": 0.9, "sets": {"eq": 80, "dyn": 70, "stereo": 55, "power": "loud"}}),
    "rock": ("Rock, métal", {"pts": [(60, 0.5), (100, 1), (250, 0.5), (1000, 0), (2000, 1.5), (4000, 1), (12000, 0.5)], "lufs": -10, "plr": 9,
                             "sets": {"eq": 70, "dyn": 65, "stereo": 60, "power": "loud"}}),
    "electro": ("Électro, club", {"pts": [(40, 2.5), (60, 2), (300, -1), (1000, 0), (8000, 1), (14000, 2)], "lufs": -8, "plr": 7.5, "spread": 0.85,
                                  "sets": {"eq": 80, "dyn": 70, "stereo": 70, "power": "loud"}}),
    "acoustique": ("Acoustique, folk", {"pts": [(60, -1), (200, 0.5), (1000, 0), (3000, 0.5), (12000, 1)], "lufs": -14, "plr": 12, "spread": 1.2,
                                        "sets": {"eq": 60, "dyn": 40, "stereo": 50, "power": "soft"}}),
    "lofi": ("Lo-fi, chill", {"pts": [(60, 1), (300, 1), (1000, 0), (4000, -1.5), (10000, -3), (16000, -5)], "lufs": -13, "plr": 11,
                              "sets": {"eq": 65, "dyn": 50, "stereo": 50, "power": "soft"}}),
    "classique": ("Classique, jazz", {"pts": [(40, -1)], "lufs": -18, "plr": 16, "spread": 1.5,
                                      "sets": {"eq": 40, "dyn": 20, "stereo": 40, "power": "soft"}}),
    "cinema": ("Bande-son, cinéma", {"pts": [(30, 1), (1000, 0), (12000, 0.5)], "lufs": -16, "plr": 14, "spread": 1.3,
                                     "sets": {"eq": 55, "dyn": 30, "stereo": 70, "power": "soft"}}),
    "podcast": ("Podcast, voix", {"pts": [(50, -8), (100, -3), (200, -1), (1000, 0), (3000, 1.5), (10000, 0.5)], "lufs": -16, "plr": 11,
                                  "sets": {"eq": 70, "dyn": 60, "stereo": 0, "power": "normal"}}),
}


def style_curve(style):
    return neutral_curve() + _pts(MSTYLES.get(style or "neutre", MSTYLES["neutre"])[1]["pts"])


def detect_style(a, x=None, sr=48000):
    """Style le plus probable (mode « Auto »), d'après des indices simples et prudents : poids des graves et des
    sous-graves, brillance, largeur, densité, présence d'une voix parlée. Dans le doute : « Pop, variété », le plus passe-partout."""
    own = _smooth(_norm(a["mid"]), 1.0)
    at = lambda lo, hi: float(own[(GRID >= lo) & (GRID < hi)].mean())
    sub, bass, hi = at(35, 60), at(70, 120), at(8000, 12000)
    narrow = a["mono"] or a["width"] < 12
    if narrow and sub < -10 and x is not None and f0_median(x, sr):
        return "podcast"
    if sub < -12 and bass < 0:
        return "classique" if a["PLR"] > 13 and not narrow and a["width"] > 25 else "acoustique"
    if sub > 5 or bass > 10:
        return "lofi" if hi < -12 else "electro" if hi > -9 else "rap"
    if hi < -14:
        return "lofi"
    if sub < 2 and a["PLR"] > 12:
        return "acoustique"
    return "pop"


def _norm(sp):
    """Centre une courbe sur la zone la plus audible, pour comparer deux équilibres sans tenir compte du volume."""
    z = (GRID > 150) & (GRID < 6000)
    return sp - sp[z].mean()


def match_curve(src, ref, amount, limit):
    """Correction (dB) à appliquer à src pour aller vers l'équilibre de ref."""
    d = _smooth(_norm(ref) - _norm(src), 0.75)
    # extrêmes : on ne remonte pas ce qui n'existe pas (infra-graves, aigus coupés par un MP3)
    s = _norm(src)
    d = np.where((s < -45) & (d > 0), 0, d)
    r = _norm(ref)
    d = np.where((r < -50) & (GRID > 12000), np.maximum(d, -1.0), d)
    d = np.where((GRID < 32) & (d > 0), 0, d)
    d = amount * d
    d = limit * np.tanh(d / limit)              # on s'approche de la limite sans jamais la dépasser
    return _smooth(d, 0.33)


def apply_eq(x, sr, mid_db, side_db=None, lowmono=0):
    m, s = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    m = conv(m, min_phase(GRID, mid_db, sr))
    if side_db is not None and np.abs(s).max() > 1e-5:
        s = conv(s, min_phase(GRID, side_db, sr))
        if lowmono:
            h = low_fir(lowmono, sr, 4097)
            s = s - conv(s, h, 2048)
    elif side_db is not None:
        s = np.zeros_like(m)
    return np.stack([m + s, m - s], axis=1)


# ==========================================================================
# 3. Compression par bandes
# ==========================================================================
XO = (120.0, 900.0, 5000.0)
TIMES = ((0.030, 0.260), (0.020, 0.180), (0.010, 0.120), (0.005, 0.080))      # attaque, retour


def split_bands(x, sr, xo=XO):
    taps = 2049 if sr <= 48000 else 4097
    lows = [conv(x, low_fir(f, sr, taps), taps // 2) for f in xo]
    out = [lows[0]]
    for a, b in zip(lows[:-1], lows[1:]):
        out.append(b - a)
    out.append(x - lows[-1])
    return out


def _level(b, hop):
    """Niveau (dB) par tranche, canaux liés."""
    e = (b ** 2).mean(axis=1) if b.ndim == 2 else b ** 2
    return 10 * np.log10(_blocks(e, hop) + EPS)


def _follow(gr, att, rel, dt):
    """Lisse une réduction de gain (dB, positive) avec un temps d'attaque et un temps de retour."""
    a, r = math.exp(-dt / att), math.exp(-dt / rel)
    out, cur = [], 0.0
    for v in gr.tolist():
        k = a if v > cur else r
        cur = k * cur + (1 - k) * v
        out.append(cur)
    return np.array(out)


def _expand(v, hop, n):
    """Courbe par tranche → courbe par échantillon (interpolée)."""
    t = (np.arange(len(v)) + 0.5) * hop
    return np.interp(np.arange(n), t, v).astype(np.float32)


def _spread(lv):
    """Variations de niveau des passages actifs d'une bande (dB)."""
    top = np.percentile(lv, 95)
    act = lv[lv > top - 25]
    return float(np.percentile(act, 95) - np.percentile(act, 40)) if len(act) > 20 else 0.0


def band_spreads(x, sr):
    hop = int(sr * 0.05)
    return [_spread(_level(b, hop)) for b in split_bands(x, sr)]


def multiband(x, sr, ratios, knee=6.0):
    """Compression par bandes, canaux liés ; chaque bande garde son volume moyen (l'équilibre ne bouge pas)."""
    hop = max(16, sr // 2000)
    out = np.zeros_like(x)
    work = []
    for b, ratio, (att, rel) in zip(split_bands(x, sr), ratios, TIMES):
        if ratio <= 1.02:
            out += b
            work.append(0.0)
            continue
        lv = _level(b, hop)
        lv = 10 * np.log10(np.convolve(10 ** (lv / 10), np.ones(10) / 10, mode="same") + EPS)       # 5 ms
        act = lv[lv > np.percentile(lv, 95) - 25]
        thr = np.percentile(act, 55)
        over = lv - thr
        gr = np.where(over > knee / 2, over, np.where(over > -knee / 2, (over + knee / 2) ** 2 / (2 * knee), 0.0)) * (1 - 1 / ratio)
        usual = float(np.percentile(gr[lv > thr], 75)) if (lv > thr).any() else 0.0
        gr = _follow(gr * min(1.0, 3.0 / max(usual, 0.01)), att, rel, hop / sr)      # au mastering, 3 dB suffisent
        g = 10 ** (-_expand(gr, hop, len(b)) / 20)
        y = b * g[:, None]
        e0, e1 = float((b ** 2).mean()), float((y ** 2).mean())
        out += y * math.sqrt(e0 / max(EPS, e1))
        work.append(float(np.percentile(gr[lv > thr], 75)) if (lv > thr).any() else 0.0)
    return out, work


# ==========================================================================
# 4. Limiteur à crêtes vraies
# ==========================================================================
LIM_HOP = 16


def _limiter_gain(pk, drive, ceil):
    """Gain (par tranche de 16 échantillons) qui garde chaque crête sous le plafond, avec anticipation (≈ 2 ms).
    Deux vitesses de retour : rapide pour les percussions, lente pour les passages denses (pas de pompage)."""
    need = np.maximum(0.0, 20 * np.log10(np.maximum(pk * drive, EPS) / ceil))           # réduction utile, en dB
    look = 6
    p = np.pad(need, (look, look), mode="edge")
    ahead = np.lib.stride_tricks.sliding_window_view(p, 2 * look + 1).max(axis=1)       # maximum autour de chaque tranche
    out = []
    slow = fast = 0.0
    dt = LIM_HOP
    a_s, r_s, r_f = math.exp(-dt / 4800), math.exp(-dt / 24000), math.exp(-dt / 2900)
    for v in ahead.tolist():
        t = 0.55 * v
        k = a_s if t > slow else r_s
        slow = k * slow + (1 - k) * t
        rest = v - slow
        fast = rest if rest > fast else fast * r_f
        out.append(slow + fast if slow + fast > v else v)
    w = np.hanning(look * 2 + 3)[1:-1]
    g = np.convolve(np.pad(np.array(out), (look, look), mode="edge"), w / w.sum(), mode="valid")
    return np.maximum(g, need)


def limiter(x, sr, target, ceil_db, max_gr):
    """Monte le son vers `target` LUFS. S'arrête avant si le limiteur devait travailler plus que `max_gr` dB
    sur les passages forts. Renvoie (son, volume atteint, réduction typique, limité ?)."""
    ceil = 10 ** (ceil_db / 20)
    n = len(x) // LIM_HOP * LIM_HOP
    pad = len(x) - n
    pk_s = peaks4(x)
    pk = pk_s[:n].reshape(-1, LIM_HOP).max(axis=1)
    if pad:
        pk = np.append(pk, pk_s[n:].max())
    e = k_energy(x, sr)
    eb = np.add.reduceat(e, np.arange(0, len(e), LIM_HOP))
    per = sr // 10

    def run(drive_db):
        g_db = _limiter_gain(pk, 10 ** (drive_db / 20), ceil)
        ev = np.repeat(eb * 10 ** ((2 * drive_db - 2 * g_db) / 20) / LIM_HOP, 1)
        t = (np.arange(len(ev)) * LIM_HOP) // per
        e100 = np.bincount(t, weights=ev * LIM_HOP) / per
        return g_db, _gate(e100)

    def work(g_db):
        loud = eb > np.percentile(eb, 50)
        return float(np.percentile(g_db[loud], 90)) if loud.any() else 0.0
    lo, hi = -40.0, 40.0
    drive = target - _gate(_blocks(e, per))
    capped = False
    g_db, got = run(drive)
    for _ in range(7):
        if abs(got - target) < 0.05:
            break
        if got < target:
            lo = drive
        else:
            hi = drive
        nxt = drive + (target - got) * 1.15
        drive = nxt if lo < nxt < hi else (max(lo, drive - 6) + min(hi, drive + 6)) / 2
        g_db, got = run(drive)
        if work(g_db) > max_gr * 2.5:
            break
    if work(g_db) > max_gr:
        capped = True
        a, b = drive - 24, drive
        for _ in range(9):
            mid = (a + b) / 2
            g_db, got = run(mid)
            if work(g_db) > max_gr:
                b = mid
            else:
                a = mid
        drive = a
        g_db, got = run(drive)
    g = np.repeat(g_db, LIM_HOP)[:len(x)].astype(np.float32)
    # passage d'une tranche à l'autre adouci, sans jamais laisser passer plus que prévu
    k = np.hanning(LIM_HOP + 2)[1:-1]
    g = np.maximum(np.convolve(g, k / k.sum(), mode="same").astype(np.float32), 0)
    y = x * (10 ** ((drive - g) / 20))[:, None].astype(np.float32)
    top = float(peaks4(y).max())
    if top > ceil:                              # dernier filet : quelques centièmes de dB au plus
        y *= ceil / top
    return y.astype(np.float32), got, work(g_db), capped and got < target - 0.3


# ==========================================================================
# Chaîne complète
# ==========================================================================
LIMIT_GR = {"soft": 2.0, "normal": 4.0, "loud": 7.0}


def master(x, sr, ref=None, eq=0.75, eq_max=6.0, stereo=0.6, dyn=0.6, target=None, ceil=-1.0, power="normal", say=None, style=None):
    """Renvoie (son, détail du travail). ref : analyse de la référence (ou None : équilibre du style, neutre par défaut)."""
    say = say or (lambda p, t: None)
    say(5, "Écoute du morceau…")
    x = x - x.mean(axis=0)                                        # décalage continu
    a = analyse(x, sr)
    if a["I"] <= -69:
        raise ToolError("Ce fichier est presque silencieux.")
    x = x * 10 ** ((-20 - a["I"]) / 20)                          # niveau de travail fixe
    info = {"src": a}

    say(20, "Équilibre des fréquences…")
    if not ref and style == "auto":
        style = detect_style(a, x, sr)
        info["style"] = style
    info["style_used"] = None if ref else (style if style in MSTYLES else "neutre")
    ref_mid = ref["mid"] if ref else style_curve(style)
    cur = match_curve(a["mid"], ref_mid, eq, eq_max if ref else min(eq_max, 4.5 if style not in (None, "neutre") else 3.5))
    low = np.interp(GRID, [20, 28], [-9, 0])                     # infra inaudible qui mange le volume
    side = None
    if not a["mono"]:
        side = cur.copy()
        if ref and not ref["mono"]:
            d = _smooth((ref["side"] - ref["mid"]) - (a["side"] - a["mid"]), 1.0)
            d = np.where(GRID < 150, 0, d)
            side = side + 4 * np.tanh(stereo * d / 4)
    y = apply_eq(x, sr, cur + low, side, lowmono=110 if stereo > 0 else 0)
    info["eq"] = cur

    say(40, "Dynamique…")
    own = band_spreads(y, sr)
    goal = ref["spreads"] if ref else [g * MSTYLES.get(style, MSTYLES["neutre"])[1].get("spread", 1.0) for g in (5.5, 5.5, 6.0, 7.0)]
    ratios = []
    for s, g in zip(own, goal):
        r = s / g if g > 0.5 else 1.0
        ratios.append(min(1 + dyn, 1 + (max(1.0, r) - 1) * dyn + 0.12 * dyn))       # jamais plus de 2:1
    y, work = multiband(y, sr, ratios)
    info["ratios"], info["comp"] = ratios, work

    say(65, "Volume final…")
    if target is None:
        target = ref["I"] if ref else MSTYLES.get(style, MSTYLES["neutre"])[1]["lufs"]
    y, got, gr, capped = limiter(y, sr, target, ceil, LIMIT_GR[power])
    info.update(target=target, gr=gr, capped=capped)
    say(88, "Contrôle du résultat…")
    info["out"] = analyse(y, sr)
    return y, info


# ==========================================================================
# Écoute avant / après (volume égal) et rapport
# ==========================================================================
LISTEN_DIR = os.path.join(O.WORK_DIR, "ecoute")


def listen_clean(keep=8):
    """Les extraits d'écoute sont des copies légères : on ne garde que les derniers."""
    try:
        ds = sorted((os.path.join(LISTEN_DIR, d) for d in os.listdir(LISTEN_DIR)), key=os.path.getmtime, reverse=True)
        for d in ds[keep:]:
            shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


def listen_files(items, sr):
    """[(nom, son, LUFS)] → copies AAC ramenées au même volume : on compare le rendu, pas qui joue le plus fort."""
    listen_clean()
    d = os.path.join(LISTEN_DIR, f"{int(time.time() * 1000)}")
    os.makedirs(d, exist_ok=True)
    goal = min(-14.0, min(lufs for _, _, lufs in items))
    out = []
    for k, (label, x, lufs) in enumerate(items):
        p = os.path.join(d, f"{k}.m4a")
        save(p, np.clip(x * 10 ** ((goal - lufs) / 20), -1, 1), sr, ["-c:a", "aac", "-b:a", "256k"], 48000 if sr > 48000 else None)
        out.append({"label": label, "path": p})
    return out


def _n(v, d=1):
    return f"{v:.{d}f}".replace(".", ",").replace("-", "−")


def _curve(sp):
    v = _smooth(_norm(sp), 0.33)
    return [round(float(q), 1) for q in v[::2]]


def advice(a):
    """Ce qu'un ingénieur signalerait avant de masteriser : des points à corriger dans le mixage, pas ici."""
    out = []
    if a["clip"] > 20:
        out.append("Le mix est déjà écrêté (crêtes coupées à plat). Réexporte-le plus bas, sans limiteur sur la sortie.")
    elif a["PLR"] < 8:
        out.append("Le mix est déjà très compressé. Réexporte-le sans limiteur sur la sortie : le master respirera mieux.")
    if a["TP"] > 0.1 and a["clip"] <= 20:
        out.append(f"Les crêtes dépassent 0 dB ({_n(a['TP'])} dBTP) : baisse la sortie du mix de quelques dB à l'export.")
    if not a["mono"] and a["corr"] < 0.1:
        out.append("La stéréo est en partie en opposition de phase : des sons vont disparaître sur un téléphone ou en club.")
    if not a["mono"] and a["low_side"] > 0.25:
        out.append("Les graves sont larges : mets la basse et la grosse caisse au centre dans le mix.")
    if a["mono"]:
        out.append("Le morceau est en mono : la largeur stéréo n'a pas été touchée.")
    return out


def report_master(ctx, name, info, ref, ref_name):
    a, b = info["src"], info["out"]
    cols = ["", "Avant", "Après"] + (["Référence"] if ref else [])

    def row(label, key, unit, d=1):
        return [f"{label} ({unit})", _n(a[key], d), _n(b[key], d)] + ([_n(ref[key], d)] if ref else [])
    rows = [row("Volume", "I", "LUFS"), row("Crête vraie", "TP", "dBTP"), row("Dynamique", "PLR", "dB"),
            row("Écart doux / fort", "LRA", "LU"), row("Largeur stéréo", "width", "%", 0)]
    for i, (n, _, _) in enumerate(BANDS):
        rows.append([f"{n} (dB)", _n(a["bands"][i]), _n(b["bands"][i])] + ([_n(ref["bands"][i])] if ref else []))
    ctx.table(f"Mesures · {name}", cols, rows)
    tips = advice(a)
    st = info.get("style_used")
    if not ref and st:
        tips.insert(0, (f"Style reconnu : {MSTYLES[st][0]}" if info.get("style") else f"Style : {MSTYLES[st][0]}") +
                    f" (équilibre visé et volume {_n(info['target'])} LUFS). Si ce n'est pas le bon, choisis-le dans « Style ».")
    if info["capped"]:
        tips.insert(0, f"Volume arrêté à {_n(b['I'])} LUFS au lieu de {_n(info['target'])} : plus fort, le limiteur aurait écrasé le morceau. "
                       "Pour forcer, choisis « Puissant » dans le limiteur.")
    if tips:
        ctx.table("À savoir", [], [[t] for t in tips])


# ==========================================================================
# OUTIL : mastering
# ==========================================================================
TARGETS = [["style", "Selon le style"], ["ref", "Comme la référence"], ["-14", "Spotify, YouTube (−14)"], ["-16", "Apple Music, podcast (−16)"],
           ["-11", "Fort (−11)"], ["-9", "Très fort (−9)"], ["-8", "Club (−8)"], ["custom", "Autre"]]
MSTYLE_OPTS = [["auto", "Auto (Moby reconnaît le style)"]] + [[k, v[0]] for k, v in MSTYLES.items()]
MSTYLE_SETS = {"auto": {"eq": 75, "dyn": 60, "stereo": 60, "power": "normal"}} | {k: v[1]["sets"] for k, v in MSTYLES.items()}
_REF = {}


def ref_analysis(path, sr):
    key = (os.path.normcase(path), os.path.getmtime(path), sr)
    if key not in _REF:
        x = load(path, sr)
        if len(x) < sr * 5:
            raise ToolError("La référence est trop courte : prends un morceau entier, ou au moins 5 secondes.")
        r = analyse(x, sr)
        r["spreads"] = band_spreads(x, sr)
        _REF.clear()
        _REF[key] = r
    return _REF[key]


def master_opts(o, ref):
    t = o["target"]
    target = (None if ref else -14.0) if t == "ref" else None if t == "style" else float(o["custom"]) if t == "custom" else float(t)
    return {"eq": float(o["eq"]) / 100, "eq_max": float(o["eq_max"]), "stereo": float(o["stereo"]) / 100, "dyn": float(o["dyn"]) / 100,
            "target": target, "ceil": float(o["ceil"]), "power": o["power"], "style": o.get("style", "auto")}


MASTER_FIELDS = [
    F("eq", "Équilibre des fréquences (%)", "range", 75, min=0, max=100, step=5, hint="0 = ne touche pas aux fréquences, 100 = colle à la référence"),
    F("eq_max", "Correction maximale (dB)", "range", 6, min=1, max=10, step=0.5, hint="Aucune zone ne sera montée ou baissée de plus que ça"),
    F("stereo", "Largeur stéréo (%)", "range", 60, min=0, max=100, step=5, hint="Suit la largeur de la référence, graves recentrés"),
    F("dyn", "Compression (%)", "range", 60, min=0, max=100, step=5, hint="0 = aucune, 100 = aussi dense que la référence"),
    F("power", "Limiteur", "seg", "normal", options=[["soft", "Doux"], ["normal", "Normal"], ["loud", "Puissant"]],
      hint="Jusqu'où le volume peut monter avant que Moby s'arrête"),
    F("ceil", "Plafond des crêtes (dBTP)", "seg", "-1", options=[["-1", "−1 (streaming)"], ["-2", "−2 (très sûr)"], ["-0.3", "−0,3 (CD)"]])]


@tool("mastering", "Mastering", "audio",
      "Donne à ton morceau le son d'un titre que tu aimes : équilibre, largeur, densité et volume, mesurés puis ajustés.",
      accept=SOUND,
      fields=[F("style", "Style", "select", "auto", options=MSTYLE_OPTS, sets=MSTYLE_SETS,
                hint="Règle d'un coup l'équilibre visé, le volume et les curseurs. En « Auto », Moby reconnaît le style du morceau."),
              F("ref", "Morceau de référence (facultatif)", "file", "", accept=["audio", "video"],
                hint="Un titre du même style, en bonne qualité : il remplace l'équilibre du style."),
              F("target", "Volume final (LUFS)", "seg", "style", options=TARGETS),
              F("custom", "Volume (LUFS)", "number", -12, min=-24, max=-6, step=0.5, show={"target": "custom"})] + MASTER_FIELDS +
             [F("fmt", "Fichier", "seg", "wav24", options=[["wav24", "WAV 24 bits"], ["wav16", "WAV 16 bits"], ["flac", "FLAC"], ["mp3", "MP3 320k"]])],
      note="Avant : exporte ton mix en WAV, sans limiteur sur la sortie, avec des crêtes vers −6 dB. "
           "Après : le master est créé à côté du mix (nom + « _master »), et tu compares avant, après et référence au même volume.")
def t_mastering(ctx, f, o):
    sr = rate_of(f)
    ctx.step(1, "Lecture du son…")
    x = load(f, sr)
    if len(x) < sr * 3:
        raise ToolError("Morceau trop court (moins de 3 secondes).")
    ref = None
    ref_name = ""
    if o["ref"]:
        if not os.path.isfile(o["ref"]):
            raise ToolError("Le morceau de référence est introuvable.")
        ctx.step(4, "Écoute de la référence…")
        ref, ref_name = ref_analysis(o["ref"], sr), os.path.basename(o["ref"])
    y, info = master(x, sr, ref, say=lambda p, t: ctx.step(8 + p * 0.8, t), **master_opts(o, ref))
    ext, args = ENC[o["fmt"]]
    out = ctx.out(f, "_master", ext)
    ctx.step(90, "Écriture…")
    save(out, y, sr, args)
    ctx.add(out)
    report_master(ctx, os.path.basename(f), info, ref, ref_name)
    ctx.step(94, "Préparation de l'écoute…")
    items = [("Avant", x, info["src"]["I"]), ("Après", y, info["out"]["I"])]
    if ref:
        items.append(("Référence", load(o["ref"], sr)[:sr * 360], ref["I"]))
    curves = [{"label": "Avant", "v": _curve(info["src"]["mid"])}, {"label": "Après", "v": _curve(info["out"]["mid"])},
              {"label": "Référence" if ref else f"Visé ({MSTYLES[info['style_used']][0]})", "v": _curve(ref["mid"] if ref else style_curve(info["style_used"]))}]
    ctx.job.report["listen"] = {"name": os.path.basename(out), "tracks": listen_files(items, sr), "sync": 2,
                                "freqs": [round(float(q), 1) for q in GRID[::2]], "curves": curves}
    b = info["out"]
    ctx.say(f"Master prêt : {_n(b['I'])} LUFS, crête {_n(b['TP'])} dBTP.")


# ==========================================================================
# OUTIL : mixage automatique
# ==========================================================================
ROLES = [["lead", "Voix principale"], ["back", "Chœurs, doubles"], ["drums", "Batterie"], ["bass", "Basse"],
         ["inst", "Instrument"], ["beat", "Instru complète"], ["fx", "Ambiance, effets"]]
# volume de chaque rôle par rapport à la voix principale (LU)
ROLE_LU = {"lead": 0.0, "back": -8.0, "drums": -2.5, "bass": -4.5, "inst": -6.5, "beat": -1.0, "fx": -12.0}
_HINTS = [("back", r"ch(oe|œ)ur|back|dbl|double|harmo|adlib|ad-lib|choir"), ("lead", r"vo[ixc]|vocal|lead.?vo|chant|acapella|a.?capella|rap|topline"),
          ("drums", r"drum|batt|kick|snare|hat|perc|clap|tom|808.?kit"), ("bass", r"bass|basse|808|sub"),
          ("beat", r"instru(mental)?\b|beat|prod|backing.?track|playback"), ("fx", r"fx|ambi|riser|noise|effet|sfx"),
          ("inst", r"guit|piano|key|synth|pad|string|corde|violon|brass|cuivre|organ|lead|pluck")]


def guess_role(name):
    s = os.path.splitext(os.path.basename(name))[0].lower()
    for role, rx in _HINTS:
        if re.search(rx, s):
            return role
    return "inst"


def sounds_like_voice(path):
    """Écoute 40 secondes : une voix seule (parole ou chant a cappella) a une hauteur nette, peu de graves profonds et peu de largeur."""
    try:
        sr = 16000
        r = subprocess.run([ffmpeg_exe(), "-v", "error", "-nostdin", "-t", "40", "-i", path, "-map", "0:a:0", "-vn", "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"],
                           capture_output=True, creationflags=O.NO_WINDOW, timeout=60)
        x = np.frombuffer(r.stdout, dtype=np.float32)
        x = x[:x.size // 2 * 2].reshape(-1, 2)
        if len(x) < sr * 2:
            return False
        side = float(np.mean((x[:, 0] - x[:, 1]) ** 2)) / max(EPS, float(np.mean((x[:, 0] + x[:, 1]) ** 2)))
        m, _ = spectrum(x, sr, 4096)
        low = float(_norm(m)[(GRID >= 35) & (GRID < 70)].mean())
        mono, hop = x.mean(axis=1), 160
        e = np.sqrt(np.convolve(mono ** 2, np.ones(400) / 400, "same")[::hop] + EPS)
        pauses = float(np.mean(20 * np.log10(e) < 20 * math.log10(e.max()) - 35))     # respirations, fins de phrases
        env = e - e.mean()
        F = np.abs(np.fft.rfft(env * np.hanning(len(env)))) ** 2
        f = np.fft.rfftfreq(len(env), hop / sr)
        syll = F[(f > 2) & (f < 8)].sum() / max(EPS, F[(f > 0.3) & (f < 30)].sum())  # rythme des syllabes
        if not (side < 0.05 and 0.05 <= pauses <= 0.35 and syll >= 0.35 and -35 < low):
            return False
        return 60 < f0_median(x, sr) < 400
    except Exception:
        return False


def mix_inspect_roles(paths):
    """Rôle proposé pour chaque piste, d'après son nom (toujours modifiable)."""
    out = {p: guess_role(p) for p in paths}
    if len(paths) <= 3:                                # peu de pistes et un nom muet : on écoute
        for p in paths:
            if out[p] == "inst" and sounds_like_voice(p):
                out[p] = "lead"
    if len(paths) == 2 and list(out.values()).count("lead") == 1:
        for p, r in out.items():
            if r == "inst":
                out[p] = "beat"
    return out


def _bell(f0, gain, width):
    return gain * np.exp(-0.5 * (np.log2(GRID / f0) / (width / 2.355)) ** 2)


def _hp(fc, slope=18):
    return -np.maximum(0, np.log2(fc / GRID)) * slope


def _shelf(fc, gain):
    return gain / (1 + (fc / GRID) ** 2)


ROLE_EQ = {"lead": lambda: _hp(85) + _bell(300, -1.5, 1.2) + _bell(3500, 1.5, 1.5) + _shelf(11000, 1.5),
           "back": lambda: _hp(150) + _bell(350, -2, 1.2) + _shelf(10000, 1.5),
           "drums": lambda: _hp(28) + _bell(380, -1.5, 1.2) + _shelf(9000, 1.0),
           "bass": lambda: _hp(30) + _bell(250, -1.5, 1.0),
           "inst": lambda: _hp(90) + _bell(300, -1, 1.2),
           "beat": lambda: _hp(26), "fx": lambda: _hp(160)}
ROLE_RATIO = {"lead": 3.0, "back": 2.5, "drums": 1.6, "bass": 2.5, "inst": 1.5, "beat": 1.0, "fx": 1.0}


def resonances(sp, most=3):
    """Fréquences qui dépassent nettement leur voisinage : petites baisses ciblées (4 dB au plus)."""
    bump = _smooth(sp, 0.12) - _smooth(sp, 1.0)
    cur = np.zeros_like(sp)
    z = (GRID > 180) & (GRID < 9000)
    for _ in range(most):
        i = int(np.argmax(np.where(z, bump, -99)))
        if bump[i] < 4.5:
            break
        cur += _bell(GRID[i], -min(4.0, (bump[i] - 3) * 0.7), 0.3)
        z &= np.abs(np.log2(GRID / GRID[i])) > 0.4
    return cur


def compress(x, sr, ratio, att=0.008, rel=0.12, knee=6.0):
    """Compresseur simple (canaux liés) ; seuil posé sur le niveau habituel de la piste, volume moyen conservé."""
    if ratio <= 1.02:
        return x, 0.0
    hop = max(16, sr // 2000)
    lv = _level(x, hop)
    lv = 10 * np.log10(np.convolve(10 ** (lv / 10), np.ones(12) / 12, mode="same") + EPS)
    act = lv[lv > np.percentile(lv, 97) - 30]
    thr = np.percentile(act, 50)
    over = lv - thr
    gr = np.where(over > knee / 2, over, np.where(over > -knee / 2, (over + knee / 2) ** 2 / (2 * knee), 0.0)) * (1 - 1 / ratio)
    usual = float(np.percentile(gr[lv > thr], 75))
    gr = _follow(gr * min(1.0, 1.7 * ratio / max(usual, 0.01)), att, rel, hop / sr)       # une voix à 3:1 : 5 à 6 dB au plus
    return x * 10 ** (-_expand(gr, hop, len(x)) / 20)[:, None], float(np.percentile(gr[lv > thr], 75))


def deess(x, sr, amount):
    """Adoucit les « s » : seule la zone 5,5-11 kHz baisse, et seulement quand elle dépasse le reste de la voix."""
    if amount <= 0:
        return x, 0.0
    bands = split_bands(x, sr, (5500.0, 11000.0))
    hop = max(16, sr // 2000)
    hi, full = _level(bands[1], hop), _level(x, hop)
    ok = full > np.percentile(full, 95) - 25
    d = hi - full
    thr = np.percentile(d[ok], 80) if ok.any() else 0
    gr = np.where(ok, np.clip((d - thr) * amount, 0, 8 * amount), 0)
    gr = _follow(gr, 0.001, 0.05, hop / sr)
    g = 10 ** (-_expand(gr, hop, len(x)) / 20)[:, None]
    return bands[0] + bands[1] * g + bands[2], float(np.percentile(gr, 98))


def room(sr, seconds, seed=3):
    """Réverbération douce : bruit stéréo décroissant, aigus plus courts, 18 ms de retard."""
    n = int(sr * min(4.0, seconds * 1.3))
    rng = np.random.default_rng(seed)
    t = np.arange(n) / sr
    out = []
    for c in range(2):
        w = rng.standard_normal(n)
        lo = conv(w, low_fir(2500, sr, 257), 128) * 10 ** (-3 * t / seconds)
        hi = (w - conv(w, low_fir(2500, sr, 257), 128)) * 10 ** (-3 * t / (seconds * 0.45)) * 0.6
        h = np.concatenate([np.zeros(int(sr * 0.018) + c * 37), lo + hi])
        out.append(conv(h, min_phase(GRID, _hp(250, 12) + _shelf(9000, -6), sr, 1024)))
    m = min(map(len, out))
    h = np.stack([o[:m] for o in out], axis=1)
    h[:int(sr * 0.004) + int(sr * 0.018)] *= np.linspace(0, 1, int(sr * 0.004) + int(sr * 0.018))[:, None]
    return h / math.sqrt((h ** 2).sum() / 2)


def _fit(x, n):
    return x[:n] if len(x) >= n else np.pad(x, ((0, n - len(x)), (0, 0)))


# ==========================================================================
# Voix : détecteur (fréquences, souffle, sifflantes), réduction du bruit, styles
# ==========================================================================
def f0_median(x, sr):
    """Hauteur moyenne de la voix (Hz), 0 si on n'entend pas de voix. Sert à placer le coupe-bas sous la voix."""
    m = (x[:, 0] + x[:, 1]) / 2 if x.ndim > 1 else x
    step = max(1, sr // 8000)
    m = conv(m, low_fir(1000, sr, 513), 256)[::step][:8000 * 120]
    fs = sr / step
    n, hop, lo, hi = int(fs * 0.04), int(fs * 0.01), int(fs / 400), int(fs / 60)
    if len(m) < n + hi:
        return 0.0
    starts = np.arange(0, len(m) - n - hi, hop)
    if len(starts) > 3000:
        starts = starts[np.linspace(0, len(starts) - 1, 3000).astype(int)]
    e = np.array([np.mean(m[s:s + n] ** 2) for s in starts])
    out = []
    for s, en in zip(starts, e):
        if en < e.max() * 0.02:
            continue
        a = m[s:s + n] - m[s:s + n].mean()
        seg = m[s:s + n + hi] - m[s:s + n + hi].mean()
        c = np.correlate(seg, a, "valid")
        cs = np.concatenate([[0], np.cumsum(seg ** 2)])
        r = c / np.sqrt(np.dot(a, a) * (cs[n:n + hi + 1] - cs[:hi + 1]) + EPS)
        q = r[lo:hi]
        k = int(np.argmax(q))
        if q[k] > 0.75:
            pk = [j for j in range(1, len(q) - 1) if q[j] >= q[j - 1] and q[j] >= q[j + 1] and q[j] > 0.9 * q[k]]
            out.append(fs / ((pk[0] if pk else k) + lo))
    return float(np.median(out)) if len(out) > 20 else 0.0


def _stft_frames(n_sr):
    n = 1 << int(round(math.log2(n_sr * 0.043)))
    return n, n // 4


def denoise(x, sr, amount):
    """Réduction du souffle et du bruit de fond (soustraction spectrale douce, gains lissés pour éviter les « bulles »).
    Le profil du bruit est pris dans les passages les plus calmes. Renvoie (son, bruit avant, bruit après) en dB sous la voix."""
    if amount <= 0:
        return x, None, None
    n, hop = _stft_frames(sr)
    win = np.sqrt(np.hanning(n + 1)[:-1]).astype(np.float32)
    mid = (x[:, 0] + x[:, 1]) / 2
    pad = np.pad(mid, (n, n + hop))
    nf = (len(pad) - n) // hop
    idx = np.arange(nf) if nf <= 4000 else np.linspace(0, nf - 1, 4000).astype(int)
    P = np.empty((len(idx), n // 2 + 1), dtype=np.float32)
    for a in range(0, len(idx), 512):
        fr = np.stack([pad[i * hop:i * hop + n] for i in idx[a:a + 512]]) * win
        P[a:a + 512] = np.abs(np.fft.rfft(fr, axis=1)) ** 2
    tot = P[:, 2:].sum(axis=1)
    live = tot > tot.max() * 1e-9
    if live.sum() < 20:
        return x, None, None
    q = np.percentile(tot[live], [12, 90])
    quiet = live & (tot <= q[0])
    noise = np.minimum(P[quiet].mean(axis=0), np.percentile(P[live], 20, axis=0))
    noise = np.convolve(noise, np.ones(5) / 5, mode="same")
    snr = 10 * math.log10(q[1] / max(EPS, noise[2:].sum()))
    if snr > 62:                                       # déjà propre : on ne touche à rien
        return x, -snr, -snr
    k = 1.0 + 1.6 * amount
    floor = 10 ** (-(6 + 16 * amount) / 20)
    y = np.zeros((len(pad), 2), dtype=np.float32)
    wsum = np.zeros(len(pad), dtype=np.float32)
    chans = [np.pad(x[:, c], (n, n + hop)) for c in range(2)]
    prev = np.ones(n // 2 + 1, dtype=np.float32)
    after = []
    w2 = win * win
    for a in range(0, nf, 512):
        ids = range(a, min(nf, a + 512))
        Fm = np.fft.rfft(np.stack([pad[i * hop:i * hop + n] for i in ids]) * win, axis=1)
        Pm = np.abs(Fm) ** 2
        G = np.maximum(floor, 1 - k * noise / np.maximum(Pm, EPS))
        G = np.apply_along_axis(lambda g: np.convolve(g, np.ones(5) / 5, mode="same"), 1, G).astype(np.float32)
        for j in range(len(G)):                      # monte vite, redescend doucement
            G[j] = np.maximum(G[j], prev * 0.55)
            prev = G[j]
        Fc = [np.fft.rfft(np.stack([ch[i * hop:i * hop + n] for i in ids]) * win, axis=1) * G for ch in chans]
        for c in range(2):
            fr = np.fft.irfft(Fc[c], n, axis=1).astype(np.float32) * win
            for j, i in enumerate(ids):
                y[i * hop:i * hop + n, c] += fr[j]
        for i in ids:
            wsum[i * hop:i * hop + n] += w2
        tq = (Pm[:, 2:].sum(axis=1))
        after.append((tq, (Pm * G[:, :] ** 2)[:, 2:].sum(axis=1)))
    y = (y / np.maximum(wsum, 1e-3)[:, None])[n:n + len(x)]
    t_all = np.concatenate([a for a, _ in after])
    g_all = np.concatenate([b for _, b in after])
    sel = t_all <= np.percentile(t_all[t_all > 0], 12) if (t_all > 0).any() else t_all >= 0
    after_db = 10 * math.log10(max(EPS, g_all[sel].mean()) / q[1])
    return y.astype(np.float32), -snr, after_db


# voix « studio » : moyenne de voix bien enregistrées, puissance par douzième d'octave (centrée comme _norm)
_VOICE = [(20, -40), (60, -22), (100, -8), (160, 3), (250, 5), (400, 5), (630, 3.5), (1000, 0), (1600, -2.5), (2500, -5),
          (4000, -8.5), (6300, -9.5), (8000, -10.5), (10000, -12), (12500, -15), (16000, -21), (20000, -35)]


def _tilt(points):
    v = np.zeros_like(GRID)
    for f, g in points:
        v += _shelf(f, g) if f >= 9000 else _bell(f, g, 1.6)
    return v


def voice_curve(style="auto"):
    f, v = zip(*_VOICE)
    return np.interp(np.log(GRID), np.log(f), v) + _tilt(VOICE_STYLES.get(style, VOICE_STYLES["auto"])[1]["tilt"])


VOICE_STYLES = {
    "auto": ("Naturelle", {"tilt": [], "comp": 2.5, "ess": 50, "reverb": 0, "lufs": -16, "denoise": 50}),
    "podcast": ("Podcast, voix off", {"tilt": [(160, 1.0), (3000, 1.5), (10000, 1.0)], "comp": 3.0, "ess": 50, "reverb": 0, "lufs": -16, "denoise": 60}),
    "video": ("Vidéo (YouTube, TikTok)", {"tilt": [(250, -1.0), (3500, 2.5), (12000, 2.5)], "comp": 4.0, "ess": 60, "reverb": 0, "lufs": -14, "denoise": 60}),
    "radio": ("Radio, grave et proche", {"tilt": [(120, 3.0), (300, -1.0), (3000, 2.0), (10000, 1.0)], "comp": 4.5, "ess": 60, "reverb": 0, "lufs": -14, "denoise": 50}),
    "chant": ("Chant", {"tilt": [(300, -1.0), (4000, 1.0), (12000, 2.5)], "comp": 3.0, "ess": 60, "reverb": 30, "lufs": -14, "denoise": 30}),
    "rap": ("Rap", {"tilt": [(250, -1.5), (3500, 2.5), (10000, 2.0)], "comp": 4.0, "ess": 60, "reverb": 12, "lufs": -14, "denoise": 40}),
    "doux": ("Douce, narration calme", {"tilt": [(200, 1.5), (3500, -1.0), (8000, -1.5)], "comp": 2.0, "ess": 70, "reverb": 0, "lufs": -18, "denoise": 60}),
    "ia": ("Voix IA (finition)", {"tilt": [(3000, 1.0), (12000, 1.5)], "comp": 2.0, "ess": 40, "reverb": 0, "lufs": -18, "denoise": 60}),
}
_ZONES = [("grondement", 20, 80), ("graves qui résonnent", 80, 200), ("son boueux", 200, 500), ("son « carton »", 500, 1000),
          ("son nasal", 1000, 2000), ("clarté", 2000, 5000), ("sifflantes", 5000, 9000), ("air", 9000, 16000)]


def _hz(f):
    return f"{f / 1000:.1f} kHz".replace(".", ",") if f >= 1000 else f"{f:.0f} Hz"


def voice_eq(x, sr, style="auto", amount=0.85, limit=6.0, f0=None):
    """Détecteur : compare la voix à une voix studio du style choisi. Renvoie (courbe à appliquer, constats, coupe-bas)."""
    m, _ = spectrum(x, sr)
    f0 = f0_median(x, sr) if f0 is None else f0
    hp = float(np.clip(0.7 * f0, 60, 110)) if f0 else 75.0
    target = voice_curve(style)
    raw = _smooth(_norm(target) - _norm(m), 0.9)
    raw = np.sign(raw) * np.maximum(0, np.abs(raw) - 1.5)          # une voix déjà juste n'est pas retouchée (± 2 dB tolérés)
    raw = np.where((_norm(m) < -45) & (raw > 0), 0, raw)            # on ne remonte pas ce qui n'existe pas
    raw = np.where((GRID > 5000) & (GRID < 10000), np.maximum(raw, -1.5), raw)   # les « s » : c'est le dé-esseur qui s'en occupe
    d = _smooth(limit * np.tanh(amount * raw / limit), 0.33)
    d = np.where(GRID < hp * 1.4, 0, d)
    d += resonances(m, 2)
    cut = _hp(hp, 18)
    finds = []
    s = _norm(m)
    rumble = float(10 * np.log10((10 ** (s[GRID < hp] / 10)).sum() / max(EPS, (10 ** (s[(GRID >= 150) & (GRID < 6000)] / 10)).sum()) + EPS))
    if rumble > -25:
        finds.append(f"Grondement sous {_hp_txt(hp)} (souffle de clim, manipulation du micro) : coupé")
    for name, a, b in _ZONES[1:]:
        z = (GRID >= a) & (GRID < b)
        if not z.any() or (s[z] < -45).all():
            continue
        v = d[z]
        i = int(np.argmax(np.abs(v)))
        if abs(v[i]) >= 1.5:
            f = GRID[z][i]
            if v[i] < 0:
                finds.append(f"{_de('Trop', name)} vers {_hz(f)} : baissé de {_n(-v[i])} dB")
            else:
                finds.append(f"{_de('Manque', name)} vers {_hz(f)} : remonté de {_n(v[i])} dB")
    if (s[GRID > 9000] < -45).all():
        finds.append("Pas d'aigus au-dessus de 9 kHz (enregistrement compressé ou téléphone) : rien n'a été inventé")
    return d + cut, finds, hp, m


def _de(word, name):
    return f"{word} d'{name}" if name[0] in "aeiouéèh" else f"{word} de {name}"


def _hp_txt(hp):
    return f"{hp:.0f} Hz"


def voice_chain(x, sr, style="auto", denoise_amt=0.5, eq_amt=0.85, ess=0.5, comp=1.0, reverb=0.0, lufs=-16.0, say=None, max_gr=5.0):
    """Traitement complet d'une voix seule. comp : 0 = aucune compression, 1 = celle du style, 1,5 = plus dense."""
    say = say or (lambda p, t: None)
    st = VOICE_STYLES.get(style, VOICE_STYLES["auto"])[1]
    x = x - x.mean(axis=0)
    a = loudness(x, sr)["I"]
    if a <= -65:
        raise ToolError("Ce fichier est presque silencieux.")
    x = (x * 10 ** ((-20 - a) / 20)).astype(np.float32)
    steps, finds = [], []
    say(5, "Écoute de la voix…")
    f0 = f0_median(x, sr)
    if f0:
        finds.append(f"Voix {'grave' if f0 < 140 else 'médium' if f0 < 190 else 'aiguë'}, autour de {f0:.0f} Hz")
    say(15, "Réduction du souffle…")
    y, nb, na = denoise(x, sr, denoise_amt)
    if nb is not None and na is not None and nb > -62 and na < nb - 1:
        finds.append(f"Bruit de fond à {_n(nb, 0)} dB sous la voix : descendu à {_n(na, 0)} dB")
    elif nb is not None and nb <= -62:
        finds.append("Pas de souffle audible : rien à nettoyer")
    say(45, "Égalisation…")
    cur, f2, hp, m0 = voice_eq(y, sr, style, eq_amt, f0=f0)
    finds += f2
    y = apply_eq(y, sr, cur, cur)
    say(60, "Sifflantes…")
    y, ds = deess(y, sr, ess)
    if ds > 0.5:
        finds.append(f"« s » trop forts : adoucis de {_n(ds)} dB au plus")
    say(70, "Compression…")
    gr1 = gr2 = 0.0
    if comp > 0:
        y, gr1 = compress(y, sr, 1 + 0.5 * comp, att=0.03, rel=0.4)               # nivelle les phrases
        y, gr2 = compress(y, sr, 1 + (st["comp"] - 1) * 0.8 * comp, att=0.006, rel=0.1)   # tient les syllabes
        if gr1 + gr2 > 0.5:
            steps.append(f"compression {_n(gr1 + gr2)} dB")
    if reverb > 0:
        say(80, "Réverbération…")
        h = room(sr, 1.2)
        y = _fit(y, len(y)) + np.stack([conv(y[:, c], h[:, c])[:len(y)] for c in range(2)], axis=1) * 0.3 * reverb
    say(88, "Volume final…")
    if lufs is None:                                   # pas de finition : marge de 6 dB pour la suite
        y, got = y * (10 ** (-6 / 20) / max(EPS, float(peaks4(y).max()))), None
    else:
        y, got, gr, capped = limiter(y.astype(np.float32), sr, lufs, -1.0, max_gr)
    return y, {"finds": finds, "f0": f0, "hp": hp, "src": m0, "target": voice_curve(style), "lufs": got, "steps": steps}


def mix(tracks, sr, voice=0.0, carve=0.5, glue=0.5, reverb=0.25, ess=0.5, say=None, vstyle="auto", eqv=0.85, dn=0.5):
    """tracks : [{name, x, role, gain, pan}] → (mix, détail par piste). voice : voix en avant (+) ou en retrait (−), en dB."""
    say = say or (lambda p, t: None)
    n = max(len(t["x"]) for t in tracks)
    groups = {r: [t for t in tracks if t["role"] == r] for r, _ in ROLES}
    detail = []
    buses = {}
    sends = np.zeros((n, 2), dtype=np.float32)
    for k, t in enumerate(tracks):
        say(80 * k / len(tracks), f"Piste {k + 1} sur {len(tracks)} : {t['name']}")
        x, role = t["x"], t["role"]
        a = loudness(x, sr)["I"]
        if a <= -65:
            detail.append([t["name"], dict(ROLES)[role], "silencieuse", "—", "ignorée"])
            continue
        x = x * 10 ** ((-20 - a) / 20)
        done = []
        if role in ("lead", "back"):                 # les voix : même détecteur que pour une voix seule
            x2, nb, na = denoise(x, sr, dn)
            if nb is not None and na is not None and nb > -62 and na < nb - 1:
                x = x2
                done.append("souffle réduit")
            cur, _, _, _ = voice_eq(x, sr, vstyle, eqv * (1 if role == "lead" else 0.7))
            if role == "back":
                cur = cur + _hp(150, 18) * 0.5
            res = np.zeros_like(GRID)
            x = apply_eq(x, sr, cur, cur)
            done.append("fréquences corrigées")
        else:
            m, s = spectrum(x, sr)
            res = resonances(m) if role != "beat" else np.zeros_like(GRID)
            x = apply_eq(x, sr, ROLE_EQ[role]() + res, ROLE_EQ[role]() + res)
        nres = int((np.diff(np.sign(np.diff(np.where(res < -0.5, res, 0)))) > 0).sum())
        if nres:
            done.append(f"{nres} résonance{'s' if nres > 1 else ''} adoucie{'s' if nres > 1 else ''}")
        ds = 0.0
        if role in ("lead", "back"):
            x, ds = deess(x, sr, ess)
        x, gr = compress(x, sr, 1 + (ROLE_RATIO[role] - 1) * (0.5 + glue))
        if gr > 0.3:
            done.append(f"compression {_n(gr)} dB")
        if ds > 0.5:
            done.append(f"« s » adoucis ({_n(ds)} dB)")
        # volume : rôle, nombre de pistes du même rôle, équilibre voix / musique, réglage manuel
        goal = -20 + ROLE_LU[role] - (5 * math.log10(len(groups[role])) if role in ("inst", "back", "drums", "fx") else 0)
        goal += voice if role == "lead" else voice * 0.5 if role == "back" else 0
        g = goal - loudness(x, sr)["I"] + t["gain"]
        x = x * 10 ** (g / 20)
        pan = t["pan"]
        if pan is None:
            pan = 0.0
            if role == "back" and len(groups["back"]) > 1:      # doubles et chœurs répartis à gauche et à droite
                i = [id(q) for q in groups["back"]].index(id(t))
                pan = (0.7 if i % 2 else -0.7) * (1 - 0.25 * (i // 2))
        if abs(pan) > 0.01:
            th = (pan + 1) * math.pi / 4
            x = x * np.array([math.cos(th), math.sin(th)], dtype=np.float32) * math.sqrt(2)
            done.append(f"{'gauche' if pan < 0 else 'droite'} {abs(pan) * 100:.0f} %")
        x = _fit(x.astype(np.float32), n)
        if reverb > 0 and role in ("lead", "back"):
            sends += x * (1.0 if role == "lead" else 1.4)
        buses[role] = buses.get(role, 0) + x
        detail.append([t["name"], dict(ROLES)[role], f"{_n(a)} LUFS", f"{'+' if g - 0 + (-20 - a) >= 0 else '−'}{_n(abs(g + (-20 - a)))} dB",
                       ", ".join(done) or "volume seul"])
    if not buses:
        raise ToolError("Toutes les pistes sont silencieuses.")
    hop = max(16, sr // 2000)
    # place pour la voix : les instruments baissent un peu entre 1 et 5 kHz, seulement quand elle est là
    if "lead" in buses and carve > 0:
        say(82, "De la place pour la voix…")
        lv = _level(buses["lead"], hop)
        act = np.clip((lv - (np.percentile(lv, 95) - 22)) / 10, 0, 1)
        duck = _expand(_follow(act * 5.0 * carve, 0.015, 0.25, hop / sr), hop, n)
        g = 10 ** (-duck / 20)[:, None]
        for r in ("inst", "beat", "fx", "drums"):
            if r in buses:
                b = split_bands(buses[r], sr, (1000.0, 5000.0))
                buses[r] = b[0] + b[1] * (g if r != "drums" else np.sqrt(g)) + b[2]
    # la basse laisse passer la grosse caisse
    if "bass" in buses and "drums" in buses and carve > 0:
        low = conv(buses["drums"], low_fir(120, sr), 1024)
        lv = _level(low, hop)
        act = np.clip((lv - (np.percentile(lv, 97) - 12)) / 8, 0, 1)
        duck = _expand(_follow(act * 4.0 * carve, 0.003, 0.09, hop / sr), hop, n)
        b = split_bands(buses["bass"], sr, (150.0,))
        buses["bass"] = b[0] * 10 ** (-duck / 20)[:, None] + b[1]
    out = sum(buses.values())
    if reverb > 0 and np.abs(sends).max() > 0:
        say(88, "Réverbération…")
        h = room(sr, 1.6)
        wet = np.stack([conv(sends[:, c], h[:, c]) for c in range(2)], axis=1)
        out = out + wet * 0.35 * reverb
    say(94, "Liant…")
    if glue > 0:
        out, _ = compress(out, sr, 1 + 0.5 * glue, att=0.03, rel=0.25)
    pk = float(peaks4(out).max())
    out = out * (10 ** (-6 / 20) / max(EPS, pk))                    # marge de 6 dB : prêt pour le mastering
    return out.astype(np.float32), detail


VSTYLE_OPTS = [[k, v[0]] for k, v in VOICE_STYLES.items() if k != "ia"]
VSTYLE_SETS = {k: {"ess": v[1]["ess"], "reverb": v[1]["reverb"], "denoise": v[1]["denoise"]} for k, v in VOICE_STYLES.items()}
MIX_TARGETS = [["auto", "Auto (selon le style)"], ["-16", "Podcast, Apple (−16)"], ["-14", "Streaming, YouTube (−14)"], ["-11", "Fort (−11)"], ["-9", "Très fort (−9)"]]


@tool("mixage", "Mixage auto", "audio",
      "Une voix seule à rendre nickel, ou toutes tes pistes à mélanger : souffle, fréquences, « s », compression et volume, détectés puis réglés.",
      accept=("audio", "video"), per_file=False, min_files=1, button="Mixer",
      fields=[F("tracks", "Pistes", "tracks", {}, roles=ROLES),
              F("vstyle", "Style de voix", "select", "auto", options=VSTYLE_OPTS, sets=VSTYLE_SETS,
                hint="Règle d'un coup le souffle, les « s » et la réverbération ; tu peux ensuite ajuster"),
              F("eqv", "Correction automatique des fréquences (%)", "range", 85, min=0, max=100, step=5,
                hint="Moby compare la voix à une voix de studio et corrige ce qui s'en écarte (boue, son nasal, manque de clarté…)"),
              F("denoise", "Réduire le souffle (%)", "range", 50, min=0, max=100, step=5, hint="Rien n'est touché si la voix est déjà propre"),
              F("ess", "Adoucir les « s » (%)", "range", 50, min=0, max=100, step=5),
              F("glue", "Compression (%)", "range", 50, min=0, max=100, step=5, hint="Plus haut = plus dense, plus régulier"),
              F("reverb", "Réverbération de la voix (%)", "range", 0, min=0, max=100, step=5),
              F("voice", "Voix dans le mix", "seg", "0", options=[["-2", "En retrait"], ["0", "Équilibrée"], ["2", "En avant"]],
                hint="Seulement avec plusieurs pistes"),
              F("carve", "Place pour la voix (%)", "range", 50, min=0, max=100, step=5, hint="Plusieurs pistes : les instruments s'écartent quand la voix est là"),
              F("master", "Volume final et finition", "toggle", True),
              F("target", "Volume final (LUFS)", "seg", "auto", options=MIX_TARGETS, show={"master": "true"}),
              F("ref", "Morceau de référence (facultatif, plusieurs pistes)", "file", "", accept=["audio", "video"], show={"master": "true"})],
      note="Une seule piste de voix : elle ressort traitée à côté de l'originale (nom + « _voix »), prête à publier. Plusieurs pistes : "
           "elles doivent démarrer au même moment (export « pistes séparées ») ; vérifie le rôle de chaque piste, c'est lui qui décide du "
           "traitement. Tu peux aussi déposer un dossier entier.")
def t_mixage(ctx, files, o):
    per = o["tracks"] if isinstance(o["tracks"], dict) else {}
    auto = mix_inspect_roles(files)
    rates = [rate_of(f) for f in files]
    sr = max(max(set(rates), key=lambda r: (rates.count(r), r)), 44100)
    tracks = []
    for k, f in enumerate(files):
        q = per.get(f) or {}
        if q.get("mute"):
            continue
        ctx.step(2 + 12 * k / len(files), f"Lecture de {os.path.basename(f)}…")
        tracks.append({"name": os.path.basename(f), "path": f, "x": load(f, sr), "role": q.get("role") or auto[f],
                       "gain": float(q.get("gain") or 0), "pan": None if q.get("pan") in (None, "") else float(q["pan"]) / 100})
    if not tracks:
        raise ToolError("Toutes les pistes sont coupées.")
    pc = lambda k: float(o[k]) / 100
    if len(tracks) == 1 and tracks[0]["role"] in ("lead", "back"):
        return _voice_alone(ctx, tracks[0], sr, o, pc)
    raw = np.zeros((max(len(t["x"]) for t in tracks), 2), dtype=np.float32)
    for t in tracks:
        raw[:len(t["x"])] += t["x"]
    y, detail = mix(tracks, sr, float(o["voice"]), pc("carve"), pc("glue"), pc("reverb"), pc("ess"),
                    say=lambda p, t: ctx.step(14 + p * 0.5, t), vstyle=o["vstyle"], eqv=pc("eqv"), dn=pc("denoise"))
    del tracks
    folder_name = os.path.join(os.path.dirname(files[0]), "Mix.wav")
    out = ctx.out(folder_name, "", ".wav")
    save(out, y, sr, ENC["wav24"][1])
    ctx.add(out)
    ctx.table("Ce qui a été fait", ["Piste", "Rôle", "Volume d'origine", "Réglage", "Traitement"], detail)
    items = [("Pistes brutes", raw, loudness(raw, sr)["I"]), ("Mix", y, loudness(y, sr)["I"])]
    sync = 2
    if o["master"]:
        ref = ref_analysis(o["ref"], sr) if o["ref"] and os.path.isfile(o["ref"]) else None
        mo = {"eq": 0.6, "eq_max": 5.0, "stereo": 0.5, "dyn": 0.5, "ceil": -1.0, "power": "normal",
              "target": (None if ref else -14.0) if o["target"] == "auto" else float(o["target"])}
        z, info = master(y, sr, ref, say=lambda p, t: ctx.step(66 + p * 0.26, t), **mo)
        m_out = ctx.out(folder_name, "_master", ".wav")
        save(m_out, z, sr, ENC["wav24"][1])
        ctx.add(m_out)
        report_master(ctx, "Mix", info, ref, os.path.basename(o["ref"]) if ref else "")
        items.append(("Master", z, info["out"]["I"]))
        sync = 3
    ctx.step(95, "Préparation de l'écoute…")
    ctx.job.report["listen"] = {"name": os.path.basename(ctx.job.outputs[-1]), "tracks": listen_files(items, sr), "sync": sync,
                                "freqs": [], "curves": []}
    ctx.say(f"{len(detail)} piste{'s' if len(detail) > 1 else ''} mixée{'s' if len(detail) > 1 else ''} ({fmt_t(len(y) / sr)}).")


def _voice_alone(ctx, t, sr, o, pc):
    """Une seule piste de voix : chaîne complète, comme un ingénieur du son la réglerait."""
    st = o["vstyle"] if o["vstyle"] in VOICE_STYLES else "auto"
    lufs = VOICE_STYLES[st][1]["lufs"] if o["target"] == "auto" else float(o["target"])
    x = t["x"]
    y, info = voice_chain(x, sr, st, pc("denoise"), pc("eqv"), pc("ess"), 2 * pc("glue"), pc("reverb"), lufs if o["master"] else None,
                          say=lambda p, s: ctx.step(15 + p * 0.75, s))
    out = ctx.out(t["path"], "_voix", ".wav")
    save(out, y, sr, ENC["wav24"][1])
    ctx.add(out)
    rows = [[f] for f in info["finds"]] or [["Rien à corriger : la voix était déjà propre et équilibrée."]]
    ctx.table(f"Ce que Moby a entendu · {VOICE_STYLES[st][0]}", [], rows)
    a = loudness(y, sr)
    ctx.table("Résultat", ["", "Avant", "Après"], [["Volume (LUFS)", _n(loudness(x, sr)["I"]), _n(a["I"])],
                                                   ["Crête vraie (dBTP)", _n(db(peaks4(x).max())), _n(db(peaks4(y).max()))]] +
              ([["Compression", "", ", ".join(info["steps"])]] if info["steps"] else []))
    ctx.step(95, "Préparation de l'écoute…")
    m_out, _ = spectrum(y, sr)
    ctx.job.report["listen"] = {"name": os.path.basename(out), "sync": 2,
                                "tracks": listen_files([("Avant", x, loudness(x, sr)["I"]), ("Après", y, a["I"])], sr),
                                "freqs": [round(float(q), 1) for q in GRID[::2]],
                                "curves": [{"label": "Avant", "v": _curve(info["src"])}, {"label": "Après", "v": _curve(m_out)},
                                           {"label": "Voix de studio visée", "v": _curve(info["target"])}]}
    n = sum(1 for f in info["finds"] if " : " in f and "rien" not in f)
    ctx.say(f"Voix prête : {_n(a['I'])} LUFS, {n} réglage{'s' if n > 1 else ''} fait{'s' if n > 1 else ''}.")
