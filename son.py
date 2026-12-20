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
import functools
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
    x = np.nan_to_num(np.asarray(x, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)   # une valeur invalide fait planter l'encodeur MP3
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


def _goal_curve(ref, info):
    if ref:
        return {"label": "Référence", "v": _curve(ref["mid"])}
    if info.get("learned"):
        import cibles
        return {"label": f"Cible ({info['learned']['name']})", "v": _curve(cibles.curve(info["learned"]))}
    return {"label": f"Visé ({MSTYLES[info['style_used']][0]})", "v": _curve(style_curve(info["style_used"]))}


def style_options():
    """Styles du mastering : Auto, cibles apprises (livrées puis les tiennes), styles écrits à la main."""
    import cibles
    opts, sets = [["auto", "Auto (Moby reconnaît le style)"]], dict(MSTYLE_SETS)
    for k, t in cibles.targets():
        opts.append([k, f"{t['name']} · appris sur {t['n']} titres"])
        sets[k] = {"eq": 80, "dyn": 60, "stereo": 55, "power": "loud" if t["lufs"]["50"] > -10.5 else "normal"}
    return opts + [[k, v[0]] for k, v in MSTYLES.items()], sets


def refresh_styles():
    f = next(f for f in T.TOOLS["mastering"]["fields"] if f["key"] == "style")
    f["options"], f["sets"] = style_options()
    if "mixage" in T.TOOLS:
        import cibles
        g = next(f for f in T.TOOLS["mixage"]["fields"] if f["key"] == "sound")
        g["options"] = [["auto", "Neutre"]] + [[k, f"{t['name']} · appris sur {t['n']} titres"] for k, t in cibles.targets()]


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


def _top(lv, q):
    """Percentile q du niveau, compté seulement sur les passages où il se passe quelque chose (à moins de 45 dB du plus fort).
    Une piste qui ne joue que 5 secondes sur 4 minutes est ainsi jugée sur ces 5 secondes, pas sur son silence."""
    live = lv[lv > max(float(lv.max()) - 45, -100)]
    return float(np.percentile(live if len(live) > 10 else lv, q))


def _spread(lv):
    """Variations de niveau des passages actifs d'une bande (dB)."""
    top = _top(lv, 95)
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
        act = lv[lv > _top(lv, 95) - 25]
        thr = np.percentile(act, 55)
        over = lv - thr
        gr = np.where(over > knee / 2, over, np.where(over > -knee / 2, (over + knee / 2) ** 2 / (2 * knee), 0.0)) * (1 - 1 / ratio)
        usual = float(np.percentile(gr[lv > thr], 75)) if (lv > thr).any() else 0.0
        gr = _follow(gr * min(1.0, 2.0 / max(usual, 0.01)), att, rel, hop / sr)      # au mastering, 2 dB suffisent : au-delà, ça tasse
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


def _clip_curve(u, T, knee):
    s = np.abs(u) / T
    out = np.where(s <= knee, s, knee + (1 - knee) * np.tanh((s - knee) / (1 - knee)))
    return np.sign(u) * out * T


def soft_clip(x, sr, shave_db, knee=0.75):
    """Écrêteur doux, avant le limiteur : rabote de `shave_db` les pointes les plus hautes (coups de caisse claire, attaques).
    Une pointe très courte rabotée s'entend beaucoup moins qu'un limiteur qui baisse tout le son pendant des millisecondes :
    le limiteur a moins à faire et les attaques restent franches. Calcul suréchantillonné ×4, seulement autour des pointes
    (pas de repliement, et rapide). Renvoie (son, réduction des plus hautes crêtes en dB)."""
    if shave_db <= 0.05:
        return x, 0.0
    pk = np.abs(x).max(axis=1)
    hop = max(64, sr // 100)
    n = len(pk) // hop * hop
    blocks = pk[:n].reshape(-1, hop).max(axis=1)
    if not len(blocks):
        return x, 0.0
    top = float(np.percentile(blocks, 99.5))
    T = top * 10 ** (-shave_db / 20)
    hot = np.flatnonzero(pk > knee * T * 0.85)
    if not len(hot):
        return x, 0.0
    y = x.copy()
    cuts = np.flatnonzero(np.diff(hot) > 512)
    starts, ends = np.r_[hot[0], hot[cuts + 1]], np.r_[hot[cuts], hot[-1]]
    pad = 256
    for a, b in zip(starts, ends):
        a, b = max(0, a - pad), min(len(x), b + pad + 1)
        L = b - a
        if L < 8:
            continue
        S = np.fft.rfft(x[a:b].astype(np.float64), axis=0)
        U = np.zeros((2 * L + 1, x.shape[1]), dtype=complex)
        U[:len(S)] = S * 4
        u = np.fft.irfft(U, 4 * L, axis=0)
        D = np.fft.rfft(_clip_curve(u, T, knee) - u, axis=0)[:len(S)] / 4
        y[a:b] += np.fft.irfft(D, L, axis=0).astype(np.float32)
    return y, float(20 * np.log10(max(top, EPS) / max(float(np.abs(y).max()), EPS)))


# ==========================================================================
# Chaîne complète
# ==========================================================================
LIMIT_GR = {"soft": 2.0, "normal": 4.0, "loud": 7.0}
CLIP_DB = {"soft": 0.0, "normal": 2.5, "loud": 4.0}


def polish(y, sr, amount, heat=None):
    """Ce qui fait qu'un master « sonne tout de suite » : un peu de brillance recréée tout en haut (excitateur),
    une saturation de bande très légère sur le bas et le milieu (densité, chaleur), et rien qui change le volume."""
    l0 = loudness(y, sr)["I"]
    lo = conv(y, low_fir(6000, sr, 1025), 512)
    hi = y - lo
    b = split_bands(y, sr, (3000.0, 8000.0))[1]
    pk = float(np.percentile(np.abs(b), 99.5)) + EPS
    h = np.tanh(b * (2.0 / pk)) * (pk / 2.0) - b * 0.7
    h = h - conv(h, low_fir(9000, sr, 1025), 512)
    heat = amount if heat is None else heat
    out = (warm(lo, 2.0 * heat) if heat > 0 else lo) + hi + h * (0.6 * amount)
    return (out * 10 ** ((l0 - loudness(out, sr)["I"]) / 20)).astype(np.float32)             # part des crêtes rabotée par l'écrêteur avant le limiteur


def master(x, sr, ref=None, eq=0.75, eq_max=6.0, stereo=0.6, dyn=0.6, target=None, ceil=-1.0, power="normal", say=None, style=None,
           plan=None, extra=None):
    """Renvoie (son, détail du travail). ref : analyse de la référence (ou None : équilibre du style, neutre par défaut).
    plan : analyse du morceau entier (info["plan"] d'un premier passage) pour masteriser un extrait exactement comme le morceau.
    extra : réglages avancés du Studio — clip (dB de crêtes rabotées), polish (brillance et chaleur), low / high (dB de grave et
    d'air en plus ou en moins)."""
    say = say or (lambda p, t: None)
    extra = extra or {}
    say(5, "Écoute du morceau…")
    x = x - x.mean(axis=0)                                        # décalage continu
    here = loudness(x, sr)["I"]
    a = plan["src"] if plan else analyse(x, sr)
    if here <= -69:
        raise ToolError("Ce fichier est presque silencieux.")
    offset = here - a["I"] if plan else 0.0                      # extrait plus fort ou plus calme que le morceau entier
    x = x * 10 ** ((-20 - a["I"] - offset) / 20)                 # niveau de travail fixe
    info = {"src": a}
    memo, mkey = extra.get("memo"), extra.get("memo_key")         # Studio : l'égalisation et la compression déjà faites
    if memo is not None and mkey is not None and memo.get("key") == mkey:
        y, saved = memo["y"], memo["info"]
        info.update(saved)
        learned, style = saved.get("learned"), saved.get("_style")
        return _master_end(y, sr, info, ref, learned, style, target, ceil, power, extra, offset, say)

    say(20, "Équilibre des fréquences…")
    learned = None
    if not ref and isinstance(style, str) and style[:2] in ("b:", "u:"):
        import cibles
        learned = cibles.get(style)
        if learned is None:
            raise ToolError("Cette cible n'existe plus. Choisis un autre style.")
        info["learned"] = learned
    if not ref and style == "auto":
        style = detect_style(a, x, sr)
        info["style"] = style
    info["style_used"] = None if ref or learned else (style if style in MSTYLES else "neutre")
    if learned:
        cur = cibles.correction(a["mid"], learned, eq, eq_max)
    else:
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
        elif learned:                                             # largeur des morceaux appris, au-dessus de 200 Hz
            d = _smooth(cibles.curve(learned, "wid") - (a["side"] - a["mid"]), 1.0)
            d = np.where(GRID < 200, 0, d)
            side = side + 3 * np.tanh(stereo * d / 3)
    tilt = np.zeros_like(GRID)
    if extra.get("low"):
        tilt = tilt + _shelf_low(90.0, float(extra["low"]))
    if extra.get("high"):
        tilt = tilt + _shelf(9000.0, float(extra["high"]))
    y = apply_eq(x, sr, cur + low + tilt, None if side is None else side + tilt, lowmono=110 if stereo > 0 else 0)
    info["eq"] = cur + tilt

    say(40, "Dynamique…")
    own = plan["spreads"] if plan else band_spreads(y, sr)
    info["plan"] = {"src": a, "spreads": own}
    if extra.get("plan_only"):
        return None, info
    if learned:
        sp = learned["plr"]["50"] / 10.0                              # densité des morceaux appris (10 dB = référence)
        goal = [g * sp for g in (5.5, 5.5, 6.0, 7.0)]
    else:
        goal = ref["spreads"] if ref else [g * MSTYLES.get(style, MSTYLES["neutre"])[1].get("spread", 1.0) for g in (5.5, 5.5, 6.0, 7.0)]
    ratios = []
    for s, g in zip(own, goal):
        r = s / g if g > 0.5 else 1.0
        ratios.append(min(1 + dyn, 1 + (max(1.0, r) - 1) * dyn + 0.12 * dyn))       # jamais plus de 2:1
    y, work = multiband(y, sr, ratios)
    info["ratios"], info["comp"] = ratios, work
    pol = float(extra["polish"]) if "polish" in extra else (0.0 if power == "soft" else 1.0 if power == "loud" else 0.7)
    heat = float(extra["warmth"]) if "warmth" in extra else pol
    if pol > 0 or heat > 0:
        say(58, "Finition : brillance et chaleur…")
        y = polish(y, sr, pol, heat)

    if memo is not None and mkey is not None:
        memo.clear()
        memo.update(key=mkey, y=y, info={k: v for k, v in info.items() if k != "src"} | {"_style": style})
    return _master_end(y, sr, info, ref, learned, style, target, ceil, power, extra, offset, say)


def _master_end(y, sr, info, ref, learned, style, target, ceil, power, extra, offset, say):
    """Fin du mastering : écrêtage doux, limiteur, test AAC, mesures."""
    say(65, "Volume final…")
    if target is None:
        # cible apprise : le bas de la plage des morceaux (un peu moins fort que la médiane, beaucoup plus de punch)
        target = ref["I"] if ref else learned["lufs"]["25"] if learned else MSTYLES.get(style, MSTYLES["neutre"])[1]["lufs"]
    info["target_full"] = target
    target = target + offset                                      # un extrait se pousse comme il le serait dans le morceau
    say(72, "Écrêtage doux des pointes…")
    pre, info["clip"] = soft_clip(y, sr, float(extra["clip"]) if "clip" in extra else CLIP_DB.get(power, 0.0))
    y, got, gr, capped = limiter(pre, sr, target, ceil, LIMIT_GR[power])
    say(82, "Test après compression des plateformes (AAC)…")
    try:
        tp = None if extra.get("fast") else codec_peak(y, sr)      # écoute en direct : on saute ce test (fait à l'export)
    except Exception:                                             # pas de ffmpeg : on garde le plafond demandé
        tp = None
    info["codec_tp"] = tp
    if tp is not None and tp > -0.3:                              # le streaming ferait grésiller les crêtes : on descend le plafond d'autant
        low = ceil - (tp + 0.3) - 0.1
        y, got, gr, capped = limiter(pre, sr, target, low, LIMIT_GR[power])
        info["codec_fix"] = (tp, low)
        info["codec_tp"] = tp = codec_peak(y, sr)
    info.update(target=target, gr=gr, capped=capped)
    say(88, "Contrôle du résultat…")
    info["out"] = {"I": loudness(y, sr)["I"]} if extra.get("fast") else analyse(y, sr)
    return y, info


def codec_peak(y, sr):
    """Crête vraie après un passage en AAC 256 kb/s (Apple Music, YouTube, Spotify en AAC) : au-dessus de 0, ça grésille chez l'auditeur,
    même si le fichier envoyé respectait son plafond."""
    import subprocess
    import tempfile
    d = tempfile.mkdtemp()
    try:
        w, m4 = os.path.join(d, "a.wav"), os.path.join(d, "a.m4a")
        save(w, y, sr, ENC["wav24"][1])
        subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-i", w, "-c:a", "aac", "-b:a", "256k", m4], check=True,
                       creationflags=O.NO_WINDOW)
        return float(db(peaks4(load(m4, sr)).max()))
    finally:
        shutil.rmtree(d, ignore_errors=True)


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
    lt = info.get("learned")
    if lt:
        tips.insert(0, f"Cible apprise : {lt['name']} ({lt['n']} morceaux). Seul ce qui sort de la plage de ces morceaux a été corrigé ; "
                       f"volume visé {_n(info['target'])} LUFS.")
    if not ref and st:
        tips.insert(0, (f"Style reconnu : {MSTYLES[st][0]}" if info.get("style") else f"Style : {MSTYLES[st][0]}") +
                    f" (équilibre visé et volume {_n(info['target'])} LUFS). Si ce n'est pas le bon, choisis-le dans « Style ».")
    if info.get("codec_fix"):
        tp, low = info["codec_fix"]
        tips.insert(0, f"Après compression AAC (YouTube, Apple Music), les crêtes seraient montées à {_n(tp)} dBTP et auraient grésillé : "
                       f"plafond descendu à {_n(low)} dBTP. Testé ensuite : {_n(info['codec_tp'])} dBTP.")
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
              _goal_curve(ref, info)]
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


def _shelf_low(fc, gain):
    return gain / (1 + (GRID / fc) ** 2)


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
    act = lv[lv > _top(lv, 97) - 30]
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
    ok = full > _top(full, 95) - 25
    d = hi - full
    thr = np.percentile(d[ok], 80) if ok.any() else 0
    gr = np.where(ok, np.clip((d - thr) * amount, 0, 8 * amount), 0)
    gr = _follow(gr, 0.001, 0.05, hop / sr)
    g = 10 ** (-_expand(gr, hop, len(x)) / 20)[:, None]
    return bands[0] + bands[1] * g + bands[2], float(np.percentile(gr, 98))


@functools.lru_cache(maxsize=16)
def room(sr, seconds, seed=3, predelay=0.02, size=1.0):
    """Réverbération naturelle, construite comme dans une vraie pièce : pré-délai (la voix reste devant), premières réflexions
    espacées au hasard et adoucies (elles disent la taille du lieu), puis une queue diffuse qui se densifie et dont les aigus
    meurent plus vite que les médiums (l'air absorbe les aigus). Pas de boucles de retard : pas de son métallique.
    Gauche et droite sont différentes (largeur), le grave est retiré (pas de boue)."""
    rng = np.random.default_rng(seed)
    n = int(sr * (predelay + min(4.0, seconds * 1.4)))
    t = np.arange(n) / sr
    out = []
    for c in range(2):
        h = np.zeros(n)
        # premières réflexions : 14 échos entre 3 et 45 ms (× taille) après le pré-délai, de plus en plus faibles
        dl = np.sort(rng.uniform(0.003, 0.045 * size, 14))
        for k, d in enumerate(dl):
            p = int(sr * (predelay + d))
            if p < n:
                h[p] += (0.75 ** (k * 0.5)) * rng.choice((-1.0, 1.0)) * 0.6
        h = conv(h, low_fir(7000, sr, 129), 64)
        # queue : bruit en trois zones, chacune avec sa durée (grave 0,8×, médium 1×, aigu 0,5×)
        w = rng.standard_normal(n)
        lp1, lp2 = conv(w, low_fir(500, sr, 513), 256), conv(w, low_fir(4000, sr, 257), 128)
        bands = ((lp1, 0.8), (lp2 - lp1, 1.0), (w - lp2, 0.5))
        start = predelay + 0.008
        env = np.clip((t - start) / (0.035 * size), 0, 1) ** 2                 # la densité monte en quelques dizaines de ms
        tail = sum(b * 10 ** (-3 * np.maximum(t - start, 0) / (seconds * k)) for b, k in bands) * env
        h = h + tail * 0.12
        out.append(conv(h, min_phase(GRID, _hp(220, 12) + _shelf(10000, -5), sr, 1024)))
    m = min(map(len, out))
    h = np.stack([o[:m] for o in out], axis=1)
    return (h / math.sqrt((h ** 2).sum() / 2)).astype(np.float32)


def tempo(x, sr):
    """Tempo (BPM) d'après les attaques de la batterie ou du morceau, entre 70 et 170 ; None si rien de net."""
    hop = sr // 100
    m = (x[:, 0] + x[:, 1]) / 2 if x.ndim == 2 else x
    m = m[: sr * 90]
    m = m - conv(m, low_fir(150, sr, 1025), 512) * 0.5
    lv = _level(m, hop)
    on = np.maximum(np.diff(lv), 0)
    on = on - on.mean()
    if len(on) < 400:
        return None
    ac = np.correlate(on, on, mode="full")[len(on) - 1:]
    lags = np.arange(len(ac))
    ok = (lags >= 6000 / 170) & (lags <= 6000 / 70)
    if not ok.any():
        return None
    k = lags[ok][np.argmax(ac[ok])]
    if ac[k] < 0.15 * ac[0]:
        return None
    return 6000.0 / k


def ducked_delay(lead, sr, bpm, level=0.18):
    """Écho calé sur le tempo (une noire, en ping-pong), filtré, qui ne s'entend que dans les silences de la voix :
    la voix reste nette pendant qu'elle rappe, et les fins de phrases résonnent. Le réglage des pros en rap."""
    d = 60.0 / bpm if bpm else 0.25
    while d > 0.6:
        d /= 2
    k = int(sr * d)
    m = (lead[:, 0] + lead[:, 1]) / 2
    m = conv(m, low_fir(4500, sr, 513), 256)
    m = m - conv(m, low_fir(500, sr, 1025), 512)
    out = np.zeros((len(m), 2), dtype=np.float32)
    src = m
    for r in range(4):                                             # 4 rebonds, gauche puis droite, de plus en plus faibles
        g = 0.42 ** r
        sh = k * (r + 1)
        if sh >= len(m):
            break
        out[sh:, r % 2] += src[:len(m) - sh] * g
    hop = max(16, sr // 1000)
    act = _level(lead, hop)
    act = np.clip((act - (_top(act, 95) - 25)) / 12, 0, 1)
    duck = _follow(act, 0.005, 0.25, hop / sr)
    return out * (level * (1 - 0.85 * _expand(duck, hop, len(m))))[:, None]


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
    # le bas de la voix ne se remonte presque jamais : c'est ce qui la rend « carton » une fois dans la prod
    d = np.where(GRID < 150, np.minimum(d, 2.0), np.where(GRID < 600, np.minimum(d, 1.4), d))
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


def voice_chain(x, sr, style="auto", denoise_amt=0.5, eq_amt=0.85, ess=0.5, comp=1.0, reverb=0.0, lufs=-16.0, say=None, max_gr=5.0, airv=0.0):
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
    if airv > 0:
        y = air(y, sr, airv)
        finds.append("Air ajouté au-dessus de 7 kHz (brillance recréée)")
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
        h = room(sr, 1.2, predelay=0.05, size=0.8)
        y = _fit(y, len(y)) + np.stack([conv(y[:, c], h[:, c])[:len(y)] for c in range(2)], axis=1) * 0.3 * reverb
    say(88, "Volume final…")
    if lufs is None:                                   # pas de finition : marge de 6 dB pour la suite
        y, got = y * (10 ** (-6 / 20) / max(EPS, float(peaks4(y).max()))), None
    else:
        y, got, gr, capped = limiter(y.astype(np.float32), sr, lufs, -1.0, max_gr)
    return y, {"finds": finds, "f0": f0, "hp": hp, "src": m0, "target": voice_curve(style), "lufs": got, "steps": steps}


# --- pièces du mixeur -------------------------------------------------------
_KINDS = [("center", r"kick|kik|bd\b|snare|snr|sd\b|clap|808|rim"), ("high", r"hat|hh|shak|cymb|crash|ride|tamb|open|ohh|chh|splash"),
          ("perc", r"bongo|conga|tom|timbal|perc|cowbell|wood|tabla|djemb|cajon")]


def _centroid(x, sr):
    m, _ = spectrum(x[: sr * 60], sr)
    p = 10 ** (m / 10)
    return float(np.exp((p * np.log(GRID)).sum() / max(EPS, p.sum())))


def drum_kind(name, x, sr):
    """Grosse caisse / caisse claire (au centre), cymbales (sur les côtés), percussions (un peu écartées)."""
    s = os.path.splitext(os.path.basename(name))[0].lower()
    for k, rx in _KINDS:
        if re.search(rx, s):
            return k
    c = _centroid(x, sr)
    return "high" if c > 4500 else "center" if c < 900 else "perc"


def _stereo_already(x):
    m, s = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    return float((s ** 2).sum()) > 0.12 * float((m ** 2).sum())


def auto_pans(tracks, sr):
    """Placement gauche-droite automatique (seulement pour les pistes sans réglage manuel et pas déjà stéréo).
    Au centre : grosse caisse, caisse claire, basse, voix principale. Écartés : cymbales, percussions, instruments, effets,
    en alternant gauche et droite pour garder l'équilibre."""
    side = {"high": 1, "perc": 1, "inst": 1, "fx": 1}
    out = {}
    insts = sorted([t for t in tracks if t["role"] == "inst"], key=lambda t: -loudness(t["x"], sr)["I"])
    for k, t in enumerate(insts):
        if t["pan"] is None and not _stereo_already(t["x"]):
            if k == 0:
                out[id(t)] = 0.0                                     # l'instrument principal reste au centre
            else:
                side["inst"] *= -1
                out[id(t)] = side["inst"] * (0.3, 0.5, 0.6)[min(2, (k - 1) // 2)]
    for t in tracks:
        if t["pan"] is not None or id(t) in out or _stereo_already(t["x"]):
            continue
        if t["role"] == "drums":
            k = t.get("kind", "center")
            if k in ("high", "perc"):
                side[k] *= -1
                out[id(t)] = side[k] * (0.35 if k == "high" else 0.25)
        elif t["role"] == "fx":
            side["fx"] *= -1
            out[id(t)] = side["fx"] * 0.5
    return out


def transients(x, sr, amount):
    """Fait ressortir les attaques sans toucher au reste : le punch. Deux zones réglées à part : le corps de la grosse caisse
    sous 150 Hz (attaque plus lente) et le claquant au-dessus (attaque de quelques millisecondes)."""
    if amount <= 0:
        return x
    lo = conv(x, low_fir(150, sr, 2049), 1024)
    return _shape(lo, sr, amount, 0.003, 0.09, 0.06, 0.4) + _shape(x - lo, sr, amount, 0.0005, 0.03, 0.03, 0.25)


def _shape(x, sr, amount, fa, fr, sa, srel):
    hop = max(16, sr // 1000)
    lv = _level(x, hop)
    lv = np.maximum(lv, float(lv.max()) - 60)
    fast = _follow(lv, fa, fr, hop / sr)
    slow = _follow(lv, sa, srel, hop / sr)
    boost = np.clip(fast - slow - 2, 0, 12) * 0.5 * amount
    boost = np.minimum(boost, 4.0 * amount)
    k = np.hanning(7)
    boost = np.convolve(boost, k / k.sum(), mode="same")
    return x * 10 ** (_expand(boost, hop, len(x)) / 20)[:, None]


def warm(x, drive_db):
    """Saturation douce (harmoniques paires et impaires légères), volume rendu identique."""
    g = 10 ** (drive_db / 20)
    y = np.tanh(x * g + 0.05 * (x * g) ** 2) / g
    y = y - y.mean(axis=0)
    return y * math.sqrt(float((x ** 2).mean()) / max(EPS, float((y ** 2).mean())))


def drum_bus(b, sr, punch):
    """Bus batterie : attaques mises en avant, puis compression parallèle saturée (« New York ») mêlée dessous.
    Le volume d'ensemble ne change pas : seul le caractère change."""
    if punch <= 0:
        return b
    l0 = loudness(b, sr)["I"]
    y = transients(b, sr, punch)
    par, _ = compress(y, sr, 6.0, att=0.002, rel=0.08)
    par = warm(par - conv(par, low_fir(120, sr, 2049), 1024), 6)      # sous 120 Hz rien n'est ajouté : la grosse caisse reste sèche
    y = y + par * (0.45 * punch)
    return y * 10 ** ((l0 - loudness(y, sr)["I"]) / 20)


def air(x, sr, amount):
    """De l'air sur une voix : excitateur (harmoniques recréées au-dessus de 7 kHz à partir de 2,5-7 kHz) et étagère douce à 11 kHz.
    Contrairement à l'égalisation, l'excitateur crée de la brillance même quand la prise en manque."""
    if amount <= 0:
        return x
    b = split_bands(x, sr, (2500.0, 7000.0))[1]
    pk = float(np.percentile(np.abs(b), 99.5)) + EPS
    h = np.tanh(b * (2.5 / pk)) * (pk / 2.5) - b * 0.6              # surtout des harmoniques
    h = h - conv(h, low_fir(7000, sr, 1025), 512)                    # on ne garde que l'air
    y = x + h * (1.5 * amount)
    # compression parallèle des aigus : l'air reste constant, même sur les fins de mots
    top = x - conv(x, low_fir(5000, sr, 1025), 512)
    hp, _ = compress(top, sr, 6.0, att=0.001, rel=0.05)
    y = y + hp * (0.6 * amount)
    sh = _shelf(9000, 3.5 * amount)
    return apply_eq(y, sr, sh, sh)


def slap(x, sr, ms=(95, 130)):
    """Petit écho stéréo pour la voix (gauche et droite décalés), filtré pour rester derrière."""
    m = (x[:, 0] + x[:, 1]) / 2
    m = conv(m, low_fir(5000, sr, 513), 256)
    m = m - conv(m, low_fir(400, sr, 1025), 512)
    out = np.zeros((len(x), 2), dtype=np.float32)
    for c, d in enumerate(ms):
        k = int(sr * d / 1000)
        out[k:, c] = m[:len(x) - k]
    return out


def bus_tone(out, sr, sound, amount=0.7):
    """Sur le mix complet, comme un ingénieur qui écoute ses morceaux de référence : compare l'équilibre au son visé
    (une cible apprise, ou l'équilibre neutre) et corrige ce qui sort de la plage habituelle — grave qui manque, bas-médiums
    en trop (son « carton »), médiums durs, air qui manque. Jamais plus de 5 dB, rien n'est monté là où il n'y a pas de son."""
    a = analyse(out, sr)
    t = None
    if isinstance(sound, str) and sound[:2] in ("b:", "u:"):
        import cibles
        t = cibles.get(sound)
    if t is not None:
        import cibles
        cur = cibles.correction(a["mid"], t, amount, 5.0)
    else:
        cur = match_curve(a["mid"], neutral_curve(), amount * 0.7, 3.5)
    keep = _smooth(np.where(GRID < 30, np.minimum(cur, 0), cur), 0.33)
    if np.abs(keep).max() < 0.3:
        return out, keep
    return apply_eq(out, sr, keep, keep), keep


# --- mixeur en deux temps : préparation (lente, une fois) puis rendu (rapide, à chaque réglage) ----------
MIX_DEFAULTS = {
    # voix
    "voice_db": 0.0, "presence": 0.5, "air": 0.6, "ess": 0.5, "vcomp": 0.5, "vreverb": 0.2, "vdelay": 0.25,
    "back_db": 0.0, "back_air": 0.4, "back_presence": 0.2, "back_reverb": 0.35, "back_width": 0.7, "back_comp": 0.5,
    "integ": 0.4,
    # prod
    "rider": 0.6, "beat_db": 0.0, "punch": 0.7, "carve": 0.5, "width": 0.5, "depth": 0.2, "low_db": 0.0,
    # ensemble
    "glue": 0.5, "warmth": 0.5, "tone": 0.7, "sound": "auto",
    # préparation (changer ces trois-là refait le nettoyage des voix)
    "denoise": 0.5, "eqv": 0.85, "vstyle": "auto", "tune": 0.0, "tkey": "auto",
}
PREP_KEYS = ("denoise", "eqv", "vstyle", "tune", "tkey")


def mix_prepare(tracks, sr, P=None, say=None, old=None):
    """Le travail lent, fait une fois : niveau de travail, nettoyage et correction des voix, résonances des instruments,
    nature des pistes de batterie, placement automatique, tempo, et l'équilibre d'ensemble à viser.
    `old` : une préparation précédente, dont on reprend les pistes qui n'ont pas besoin d'être refaites."""
    P = {**MIX_DEFAULTS, **(P or {})}
    say = say or (lambda p, t: None)
    key = tuple(P[k] for k in PREP_KEYS)
    n = max(len(t["x"]) for t in tracks)
    # tonalité du morceau (pour la justesse) : donnée, sinon détectée sur la musique, sinon sur la voix
    tonality = None
    if P["tune"] > 0:
        if isinstance(P["tkey"], str) and P["tkey"] != "auto" and ":" in P["tkey"]:
            a_, b_ = P["tkey"].split(":")
            tonality = (int(a_) % 12, b_ == "maj")
        else:
            mus = [t["x"] for t in tracks if t["role"] not in ("lead", "back", "fx")]
            src = _fit_sum(mus, n) if mus else _fit_sum([t["x"] for t in tracks if t["role"] == "lead"], n)
            tt, maj, conf = detect_key(src, sr)
            tonality = (tt, maj)
    reuse = {t["name"]: t for t in (old or {}).get("tracks", [])}
    out = []
    for k, t in enumerate(tracks):
        role = t["role"]
        o = reuse.get(t["name"])
        if o and o["role"] == role and (role not in ("lead", "back") or o.get("key") == key):
            out.append({**o, "gain": t["gain"], "pan": t["pan"]})
            continue
        say(70 * k / len(tracks), f"Préparation, piste {k + 1} sur {len(tracks)} : {t['name']}")
        x = t["x"]
        a = loudness(x, sr)["I"]
        q = {"name": t["name"], "role": role, "gain": t["gain"], "pan": t["pan"], "a": a, "key": key, "notes": []}
        if a <= -65:
            q["silent"] = True
            out.append(q)
            continue
        x = (x * 10 ** ((-20 - a) / 20)).astype(np.float32)
        if role in ("lead", "back"):
            x2, nb, na = denoise(x, sr, P["denoise"])
            if nb is not None and na is not None and nb > -62 and na < nb - 1:
                x = x2
                q["notes"].append("souffle réduit")
            cur, _, _, _ = voice_eq(x, sr, P["vstyle"], P["eqv"] * (1 if role == "lead" else 0.7))
            if role == "back":
                cur = cur + _hp(150, 18) * 0.5
            x = apply_eq(x, sr, cur, cur)
            q["notes"].append("fréquences corrigées")
            if P["tune"] > 0 and tonality is not None:
                say(70 * k / len(tracks), f"Justesse : {t['name']}")
                x, msg = tune_voice(x, sr, P["tune"] * (1.0 if role == "lead" else 0.8), key=tonality)
                if msg:
                    q["notes"].append(msg.replace("Justesse : ", "justesse : "))
        else:
            m, _ = spectrum(x, sr)
            res = resonances(m) if role != "beat" else np.zeros_like(GRID)
            x = apply_eq(x, sr, ROLE_EQ[role]() + res, ROLE_EQ[role]() + res)
            nres = int((np.diff(np.sign(np.diff(np.where(res < -0.5, res, 0)))) > 0).sum())
            if nres:
                q["notes"].append(f"{nres} résonance{'s' if nres > 1 else ''} adoucie{'s' if nres > 1 else ''}")
        if role == "drums":
            q["kind"] = drum_kind(t["name"], x, sr)
        q["x"] = _fit(x.astype(np.float32), n)
        q["stereo"] = _stereo_already(x)
        out.append(q)
    live = [q for q in out if not q.get("silent")]
    if not live:
        raise ToolError("Toutes les pistes sont silencieuses.")
    prep = {"sr": sr, "n": n, "tracks": out, "key": key, "tonality": tonality}
    tmp = [{"role": q["role"], "pan": q["pan"], "x": q["x"], "kind": q.get("kind"), "name": q["name"]} for q in live]
    pans = auto_pans(tmp, sr)
    for q, t in zip(live, tmp):
        q["auto_pan"] = pans.get(id(t), 0.0)
        if "lu" not in q:
            q["lu"] = loudness(q["x"], sr)["I"]
    say(80, "Tempo…")
    beat = [q["x"] for q in live if q["role"] in ("drums", "beat", "bass")]
    prep["bpm"] = tempo(sum(beat), sr) if beat else None
    say(85, "Équilibre d'ensemble…")
    rough = sum(q["x"] * 10 ** ((ROLE_LU[q["role"]]) / 20) for q in live)
    prep["rough_mid"] = analyse(rough, sr)["mid"]
    return prep


def _fit_sum(xs, n):
    s = np.zeros((n, 2), dtype=np.float32)
    for x in xs:
        s[:len(x)] += x[:n]
    return s


def _presence(g):
    return _bell(3200.0, g, 1.1) if abs(g) > 0.05 else np.zeros_like(GRID)


def vocal_rider(x, sr, amount, rng=6.0):
    """Suiveur de voix, mot par mot (comme un ingé son qui pousse et tire le fader) : les mots trop bas remontent,
    les trop forts redescendent, avant la compression. La voix reste lisible sans être écrasée."""
    if amount <= 0 or len(x) < sr:
        return x, 0.0
    hop = sr // 100
    lv = _level(x, hop)
    act = lv > _top(lv, 95) - 24
    if act.sum() < 30:
        return x, 0.0
    k = 30                                              # 300 ms : l'échelle d'un mot
    p = np.convolve(np.where(act, 10 ** (lv / 10), 0.0), np.ones(k), "same")
    c = np.convolve(act.astype(float), np.ones(k), "same")
    sm = 10 * np.log10(p / np.maximum(c, 1) + EPS)
    target = float(np.median(sm[act]))
    g = np.clip(target - sm, -rng, rng) * amount
    g[~act] = np.nan                                    # entre les mots : on garde le dernier réglage (le souffle ne remonte pas)
    idx = np.where(~np.isnan(g), np.arange(len(g)), 0)
    np.maximum.accumulate(idx, out=idx)
    g = np.nan_to_num(g[idx], nan=0.0)
    g = np.convolve(g, np.ones(15) / 15, "same")        # 150 ms : pas de pompage
    y = x * (10 ** (_expand(g, hop, len(x)) / 20))[:, None]
    return y.astype(np.float32), float(np.mean(np.abs(g[act])))


def spectral_space(beat, lead, sr, amount, max_db=7.0):
    """La place pour la voix, fréquence par fréquence (comme Trackspacer / Soothe en sidechain) : la prod ne se creuse
    qu'aux fréquences où la voix chante vraiment, et seulement pendant qu'elle chante. Le reste de la prod garde toute
    sa force, au lieu d'un creux fixe dans les médiums."""
    if amount <= 0:
        return beat, 0.0
    N, H = 2048, 512
    n = len(beat)
    win = np.hanning(N).astype(np.float32)
    B = np.pad(beat, ((N, N + H), (0, 0)))
    L = np.pad(lead.mean(axis=1), (N, N + H))
    frames = (len(B) - N) // H
    idx = np.arange(N)[None, :] + H * np.arange(frames)[:, None]
    f = np.fft.rfftfreq(N, 1 / sr)
    edges = 150 * 2 ** (np.arange(0, 19) / 3)          # tiers d'octave de 150 Hz à 10 kHz
    nb = len(edges) - 1
    band = np.clip(np.searchsorted(edges, f) - 1, 0, nb - 1)
    inside = (f >= edges[0]) & (f < edges[-1])
    M = np.zeros((len(f), nb), np.float32)              # fréquence → bande
    M[np.flatnonzero(inside), band[inside]] = 1.0
    Xb = np.fft.rfft(B[idx] * win[None, :, None], axis=1)            # (trames, fréquences, 2)
    Xl = np.fft.rfft(L[idx] * win[None, :], axis=1)
    eb = ((np.abs(Xb) ** 2).mean(axis=2)) @ M
    el = (np.abs(Xl) ** 2) @ M
    d = 10 * np.log10(el + 1e-12) - 10 * np.log10(eb + 1e-12)
    g = np.clip((d + 6) * 0.6, 0, max_db) * amount      # la voix dépasse la prod (− 6 dB) dans la bande : on lui fait de la place
    dt = H / sr
    a, r = math.exp(-dt / 0.01), math.exp(-dt / 0.15)
    for t in range(1, frames):                          # attaque 10 ms, retour 150 ms
        up = g[t] > g[t - 1]
        g[t] = np.where(up, a * g[t - 1] + (1 - a) * g[t], r * g[t - 1] + (1 - r) * g[t])
    g = np.roll(g, 1, 1) * 0.25 + g * 0.5 + np.roll(g, -1, 1) * 0.25
    G = np.ones((frames, len(f)), np.float32)
    G[:, inside] = 10 ** (-g[:, band[inside]] / 20)
    y = np.fft.irfft(Xb * G[:, :, None], N, axis=1) * win[None, :, None]
    out = np.zeros_like(B)
    norm = np.zeros(len(B), np.float32)
    for t in range(frames):
        out[t * H:t * H + N] += y[t]
        norm[t * H:t * H + N] += win ** 2
    out = out / np.maximum(norm, 1e-3)[:, None]
    return out[N:N + n].astype(np.float32), float(np.percentile(g.max(axis=1), 95))


def mix_alerts(out, sr, lead=None, beat=None):
    """Ce qu'un ingé son te signalerait en écoutant ce passage."""
    al = []
    pk = float(peaks4(out).max()) if len(out) else 0.0
    if pk >= 0.999:
        al.append(("bad", "Ça sature : des crêtes touchent le maximum. Baisse un peu le volume des pistes ou le « Fort » du master."))
    m = out.mean(axis=1)
    s = (out[:, 0] - out[:, 1]) / 2
    em, es = float((m ** 2).mean()), float((s ** 2).mean())
    if em > 0:
        corr = float(np.corrcoef(out[::7, 0], out[::7, 1])[0, 1]) if np.std(out[:, 0]) > 0 and np.std(out[:, 1]) > 0 else 1.0
        if corr < 0.15 and es > em * 0.6:
            al.append(("warn", "Stéréo très large : sur un téléphone ou une enceinte mono, certains sons vont presque disparaître. Baisse un peu la largeur."))
        low = conv(m, low_fir(120, sr), 1024)
        ratio = 10 * np.log10(float((low ** 2).mean()) / em + EPS)
        if ratio > -2.5:
            al.append(("warn", "Beaucoup de grave : le mix risque de sonner boueux sur de petites enceintes. Baisse un peu « Basse » ou « Grave »."))
        elif ratio < -16:
            al.append(("info", "Peu de grave : le mix peut manquer de corps sur un bon système. Monte un peu « Basse »."))
    if lead is not None and beat is not None and np.abs(lead).max() > 0 and np.abs(beat).max() > 0:
        ll, lb = loudness(lead, sr)["I"], loudness(beat, sr)["I"]
        if np.isfinite(ll) and np.isfinite(lb):
            d = ll - lb
            if d < -4:
                al.append(("warn", f"La voix est {abs(d):.0f} dB sous la prod : on risque de ne pas comprendre les paroles."))
            elif d > 7:
                al.append(("info", f"La voix est {d:.0f} dB au-dessus de la prod : elle peut sembler posée « à côté » de l'instru."))
    return al


def _track_fx(q, role, P, sr, a0, b):
    """Le traitement propre à une piste (air, présence, « s », compression) sur le passage a0:b."""
    x = q["x"][a0:b]
    lu_in = loudness(x, sr)["I"]
    done = list(q["notes"])
    ds = 0.0
    if role in ("lead", "back"):
        av = P["air"] if role == "lead" else P["back_air"]
        if av > 0:
            x = air(x, sr, av)
            done.append("air ajouté")
        pg = (P["presence"] if role == "lead" else P["back_presence"]) * 5.0
        if pg > 0.05:
            pc = _presence(pg)
            x = apply_eq(x, sr, pc, pc)
            done.append(f"présence +{_n(pg)} dB")
        x, ds = deess(x, sr, P["ess"])
    if role == "lead" and P.get("rider", 0) > 0:
        x, rg = vocal_rider(x, sr, P["rider"])
        if rg > 0.3:
            done.append(f"suivi mot par mot (±{_n(rg)} dB)")
    if role == "lead":
        # deux compresseurs qui travaillent peu chacun (un rapide puis un lent), et une copie très compressée dessous
        c = P["vcomp"]
        x, g1 = compress(x, sr, 1 + 1.0 * (0.5 + c), att=0.003, rel=0.06)
        x, g2 = compress(x, sr, 1 + 0.5 * (0.5 + c), att=0.03, rel=0.3)
        gr = g1 + g2
        if c > 0:
            par, _ = compress(x, sr, 8.0, att=0.002, rel=0.08)
            x = x + par * 0.25 * c
    else:
        att = {"drums": 0.03, "bass": 0.02, "inst": 0.02}.get(role, 0.008)
        ratio = 1 + (ROLE_RATIO[role] - 1) * (0.5 + (P["back_comp"] if role == "back" else P["glue"]))
        x, gr = compress(x, sr, ratio, att=att)
    return x.astype(np.float32), gr, ds, lu_in, done, loudness(x, sr)["I"]


def mix_render(prep, P=None, a=0, b=None, say=None, pre=2.0):
    """Le rendu, à chaque réglage : de l'échantillon a à b (tout le morceau par défaut), avec quelques secondes avant
    pour que compresseurs et réverbérations soient déjà lancés. Renvoie (mix, détail par piste)."""
    P = {**MIX_DEFAULTS, **(P or {})}
    say = say or (lambda p, t: None)
    sr, N = prep["sr"], prep["n"]
    b = N if b is None else min(N, b)
    a0 = max(0, a - int(pre * sr))
    n = b - a0
    live = [q for q in prep["tracks"] if not q.get("silent")]
    groups = {r: [q for q in live if q["role"] == r] for r, _ in ROLES}
    detail, buses = [], {}
    sends = np.zeros((n, 2), dtype=np.float32)
    short = np.zeros((n, 2), dtype=np.float32)
    nback = 0
    TR = P.get("tracks") if isinstance(P.get("tracks"), dict) else {}
    solo = {nm for nm, v in TR.items() if isinstance(v, dict) and v.get("solo")}
    # traitement propre à chaque piste : gardé en mémoire (si seuls d'autres réglages changent, il n'est pas refait),
    # et les pistes à refaire sont traitées en parallèle sur les cœurs du processeur
    cache = prep.setdefault("cache", {}) if b - a0 < N else {}
    fx, todo = {}, []
    for q in live:
        tq = TR.get(q["name"]) if isinstance(TR.get(q["name"]), dict) else {}
        if tq.get("mute") or (solo and q["name"] not in solo):
            continue
        own = {"lead": ("air", "presence", "ess", "vcomp", "rider"), "back": ("back_air", "back_presence", "ess", "back_comp")}.get(q["role"], ("glue",))
        ck = (a0, b, q["role"]) + tuple(round(float(P[kk]), 4) for kk in own)
        hit = cache.get(q["name"])
        if hit and hit[0] == ck:
            fx[q["name"]] = hit[1]
        else:
            todo.append((q, ck))
    if todo:
        say(5, f"Traitement de {len(todo)} piste{'s' if len(todo) > 1 else ''}…")
        from concurrent.futures import ThreadPoolExecutor

        def one(t):
            say(5, f"Piste : {t[0]['name']}")                   # permet d'abandonner (Studio : un réglage plus récent attend)
            return _track_fx(t[0], t[0]["role"], P, sr, a0, b)
        ex = ThreadPoolExecutor(max_workers=max(1, min(6, (os.cpu_count() or 2) - 1, len(todo))))
        try:
            futs = [ex.submit(one, t) for t in todo]
            res = [f.result() for f in futs]
        finally:
            ex.shutdown(wait=True, cancel_futures=True)
        for (q, ck), r in zip(todo, res):
            r = (r[0], r[1], r[2], r[3], tuple(r[4]), r[5])
            fx[q["name"]] = r
            if b - a0 < N and (len(live) <= 24 or q["role"] in ("lead", "back")):
                cache[q["name"]] = (ck, r)
    for k, q in enumerate(prep["tracks"]):
        role = q["role"]
        tq = TR.get(q["name"]) if isinstance(TR.get(q["name"]), dict) else {}
        if tq.get("mute") or (solo and q["name"] not in solo):
            continue
        if q.get("silent"):
            detail.append([q["name"], dict(ROLES)[role], "silencieuse", "—", "ignorée"])
            continue
        say(70 * k / max(1, len(prep["tracks"])), f"Piste {k + 1} sur {len(prep['tracks'])} : {q['name']}")
        x, gr, ds, lu_in, done, lu_out = fx[q["name"]]
        done = list(done)
        if gr > 0.3:
            done.append(f"compression {_n(gr)} dB")
        if ds > 0.5:
            done.append(f"« s » adoucis ({_n(ds)} dB)")
        goal = -20 + ROLE_LU[role] - (5 * math.log10(len(groups[role])) if role in ("inst", "back", "drums", "fx") else 0)
        goal += {"lead": P["voice_db"], "back": P["voice_db"] * 0.5 + P["back_db"]}.get(role, P["beat_db"])
        if role == "bass":
            goal += P["low_db"]
        ref = q["lu"] + (lu_out - lu_in if lu_in > -60 else 0.0)
        tg = float(tq.get("gain", q["gain"]) or 0.0)
        g = goal - ref + tg
        if g > 15 + max(0.0, tg):
            g = 15 + max(0.0, tg)
            done.append("volume limité (piste trop faible après traitement, à vérifier)")
        x = x * 10 ** (g / 20)
        pan = tq.get("pan", q["pan"])
        if pan is None:
            pan = q.get("auto_pan", 0.0) * (P["width"] / 0.5)
            if role == "back" and len(groups["back"]) > 1:
                i = nback
                pan = (1 if i % 2 else -1) * P["back_width"] * (1 - 0.25 * (i // 2))
            pan = max(-1.0, min(1.0, pan))
        if role == "back":
            nback += 1
        if abs(pan) > 0.01:
            th = (pan + 1) * math.pi / 4
            x = x * np.array([math.cos(th), math.sin(th)], dtype=np.float32) * math.sqrt(2)
            done.append(f"{'gauche' if pan < 0 else 'droite'} {abs(pan) * 100:.0f} %")
        x = x.astype(np.float32)
        if role in ("lead", "back", "fx"):
            sends += x * {"lead": 1.0, "back": P["back_reverb"] / 0.35 * 0.8, "fx": 0.8}[role]
        if role == "lead" and P["integ"] > 0:                   # un peu de la même pièce que la prod : la voix est « dedans »
            short += x * 0.25 * P["integ"]
        if role == "inst" or (role == "drums" and (q.get("kind") != "center" or re.search(r"snare|snr|clap", q["name"].lower()))):
            short += x * (0.45 if role == "inst" else 0.3)
        buses[role] = buses.get(role, 0) + x
        detail.append([q["name"], dict(ROLES)[role], f"{_n(q['a'])} LUFS", f"{'+' if g + (-20 - q['a']) >= 0 else '−'}{_n(abs(g + (-20 - q['a'])))} dB",
                       ", ".join(done) or "volume seul"])
    if "drums" in buses and P["punch"] > 0:
        say(81, "Punch de la batterie…")
        buses["drums"] = drum_bus(buses["drums"], sr, P["punch"])
    if "beat" in buses and P["punch"] > 0:
        say(81, "Punch de l'instru…")
        buses["beat"] = transients(buses["beat"], sr, P["punch"] * 0.8)
    if "lead" in buses:
        regs = P.get("regions") if isinstance(P.get("regions"), list) else []
        if regs:
            say(80, "Doubles et effets…")
            buses["lead"], extra, xsend = voice_regions(buses["lead"], sr, regs, a0, prep.get("bpm"))
            if extra is not None:
                buses["back"] = buses.get("back", 0) + extra
                sends += xsend
        if P["integ"] > 0:
            beat = [buses[r] for r in ("beat", "drums", "bass", "inst") if r in buses]
            if beat:
                buses["lead"] = integrate(buses["lead"], sum(beat), sr, P["integ"])
    hop = max(16, sr // 2000)
    carve = P["carve"]
    lead_act = None
    if "lead" in buses:
        lv = _level(buses["lead"], hop)
        lead_act = np.clip((lv - (_top(lv, 95) - 22)) / 10, 0, 1)
    if lead_act is not None and carve > 0:
        say(82, "De la place pour la voix, fréquence par fréquence…")
        vox = buses["lead"] + (buses["back"] * 0.5 if "back" in buses else 0)
        cut = 0.0
        for r in ("inst", "beat", "fx", "drums"):
            if r in buses:
                buses[r], c = spectral_space(buses[r], vox, sr, carve * (0.5 if r == "drums" else 1.0))
                cut = max(cut, c)
        if cut > 0.5:
            detail.append(["Prod", "—", "—", "—", f"place pour la voix aux fréquences où elle chante (jusqu'à −{_n(cut)} dB, seulement quand elle est là)"])
    if "bass" in buses and "drums" in buses and carve > 0:
        low = conv(buses["drums"], low_fir(120, sr), 1024)
        lv = _level(low, hop)
        act = np.clip((lv - (_top(lv, 97) - 12)) / 8, 0, 1)
        duck = _expand(_follow(act * 4.0 * carve, 0.003, 0.09, hop / sr), hop, n)
        bb = split_bands(buses["bass"], sr, (150.0,))
        buses["bass"] = bb[0] * 10 ** (-duck / 20)[:, None] + bb[1]
    out = sum(buses.values())
    if P["vreverb"] > 0 and np.abs(sends).max() > 0:
        say(88, "Réverbération…")
        # plaque courte, pré-délai 80 ms, filtrée (rien sous 400 Hz ni au-dessus de 6 kHz), et qui s'efface quand la voix
        # est là : elle remplit les silences et reste derrière, au lieu de passer par-dessus
        h = vocal_plate(sr)
        wet = _fit(np.stack([conv(sends[:, c], h[:, c]) for c in range(2)], axis=1), n)
        if lead_act is not None:
            d = _expand(_follow(lead_act * 8.0, 0.01, 0.35, hop / sr), hop, n)
            wet = wet * (10 ** (-d / 20))[:, None]
        out = out + wet * 0.2 * P["vreverb"]
    if "lead" in buses and P["vdelay"] > 0:
        say(89, "Écho calé sur le tempo…")
        out = out + ducked_delay(buses["lead"], sr, prep.get("bpm"), 0.35 * P["vdelay"])
    if P["depth"] > 0 and np.abs(short).max() > 0:
        h = room(sr, 0.6, seed=5, predelay=0.01, size=0.5)
        wet = np.stack([conv(short[:, c], h[:, c]) for c in range(2)], axis=1)
        out = out + _fit(wet, n) * 0.15 * P["depth"]
    if prep.get("bpm") and P["vdelay"] > 0 and "lead" in buses:
        detail.append(["Voix principale", "—", "—", "—", f"écho calé sur le tempo ({prep['bpm']:.0f} BPM), seulement entre les phrases"])
    say(91, "Équilibre du mix complet…")
    tone = tone_curve(prep["rough_mid"], P["sound"], P["tone"])
    if np.abs(tone).max() >= 0.3:
        out = apply_eq(out, sr, tone, tone)
        z = lambda lo, hi: tone[(GRID > lo) & (GRID < hi)]
        low, mud, hard, hi = float(z(30, 120).max()), float(z(150, 900).min()), float(z(2000, 7000).min()), float(z(8000, 16000).max())
        detail.append(["Mix complet", "—", "—", "—", ", ".join(s for s in (
            f"grave +{_n(low)} dB" if low > 0.3 else "", f"bas-médiums −{_n(-mud)} dB (son carton)" if mud < -0.3 else "",
            f"médiums durs −{_n(-hard)} dB" if hard < -0.3 else "", f"air +{_n(hi)} dB" if hi > 0.3 else "") if s) or "équilibre retouché"])
    say(94, "Liant…")
    if P["glue"] > 0:
        out, _ = compress(out, sr, 1 + 0.5 * P["glue"], att=0.03, rel=0.25)
    if P["warmth"] > 0:
        out = warm(out, 3.0 * P["warmth"])
    beat_sum = sum(buses[r] for r in ("beat", "drums", "bass", "inst") if r in buses)
    prep["alerts"] = mix_alerts(out[a - a0:], sr, buses["lead"][a - a0:] if "lead" in buses else None,
                                beat_sum[a - a0:] if not isinstance(beat_sum, int) else None)
    out = out[a - a0:]
    out = out * (10 ** (-6 / 20) / max(EPS, float(peaks4(out).max())))     # marge de 6 dB : prêt pour le mastering
    return out.astype(np.float32), detail


# --- justesse : correction des notes, discrète (pas l'effet « auto-tune ») ------------------------------------------
NOTE_NAMES = ["do", "do♯", "ré", "mi♭", "mi", "fa", "fa♯", "sol", "la♭", "la", "si♭", "si"]
_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def pitch_track(x, sr, hop_s=0.005, fmin=70.0, fmax=900.0):
    """Hauteur (Hz) toutes les 5 ms par autocorrélation normalisée (méthode type YIN), 0 quand ce n'est pas une note.
    Renvoie (f0, clarté 0-1, pas en échantillons)."""
    m = (x[:, 0] + x[:, 1]) / 2 if x.ndim > 1 else x
    step = max(1, sr // 16000)
    y = conv(m, low_fir(min(3000, sr / step / 2.2), sr, 255), 127)[::step].astype(np.float32)
    fs = sr / step
    W = int(fs * 0.032)
    hop = max(1, int(fs * hop_s))
    lo, hi = int(fs / fmax), min(int(fs / fmin), W - 2)
    n = max(0, (len(y) - 2 * W) // hop)
    f0 = np.zeros(n, dtype=np.float32)
    clar = np.zeros(n, dtype=np.float32)
    if n == 0:
        return f0, clar, hop * step
    size = 1 << int(math.ceil(math.log2(2 * W)))
    idx = np.arange(n) * hop
    for s in range(0, n, 2048):
        e = min(n, s + 2048)
        fr = np.stack([y[i:i + 2 * W] for i in idx[s:e]])
        a = fr[:, :W] - fr[:, :W].mean(axis=1, keepdims=True)
        b = fr - fr.mean(axis=1, keepdims=True)
        A = np.fft.rfft(a, size, axis=1)
        B = np.fft.rfft(b, size, axis=1)
        r = np.fft.irfft(np.conj(A) * B, size, axis=1)[:, :W]          # Σ a[j]·b[j+τ]
        cs = np.concatenate([np.zeros((e - s, 1)), np.cumsum(b ** 2, axis=1)], axis=1)
        eb = cs[:, W:2 * W] - cs[:, :W]
        ea = (a ** 2).sum(axis=1, keepdims=True)
        nr = r / np.sqrt(ea * eb + 1e-9)
        q = nr[:, lo:hi]
        k = np.argmax(q, axis=1)
        best = q[np.arange(len(q)), k]
        # le premier pic proche du meilleur (évite les octaves en dessous)
        thr = best[:, None] * 0.92
        first = np.argmax(q >= thr, axis=1)
        kk = first.copy()                                          # puis on monte jusqu'au sommet de ce pic
        rows = np.arange(len(q))
        for _ in range(q.shape[1]):
            nxt = np.minimum(kk + 1, q.shape[1] - 1)
            up = q[rows, nxt] > q[rows, kk]
            if not up.any():
                break
            kk = np.where(up, nxt, kk)
        # interpolation parabolique autour du pic
        kc = np.clip(kk, 1, q.shape[1] - 2)
        y0, y1, y2 = q[np.arange(len(q)), kc - 1], q[np.arange(len(q)), kc], q[np.arange(len(q)), kc + 1]
        den = (y0 - 2 * y1 + y2)
        off = np.where(np.abs(den) > 1e-9, 0.5 * (y0 - y2) / np.where(np.abs(den) > 1e-9, den, 1), 0)
        lag = lo + kc + np.clip(off, -0.5, 0.5)
        loud = ea[:, 0] > 1e-7 * W
        ok = (best > 0.8) & loud
        f0[s:e] = np.where(ok, fs / lag, 0)
        clar[s:e] = np.where(loud, best, 0)
    return f0, clar, hop * step


def detect_key(x, sr):
    """Tonalité d'une prod ou d'une voix (profils de Krumhansl sur les 12 notes). Renvoie (tonique 0-11, majeur ?, confiance)."""
    m = (x[:, 0] + x[:, 1]) / 2 if x.ndim > 1 else x
    m = m[:: max(1, sr // 11025)][: 11025 * 120]
    fs = sr / max(1, sr // 11025)
    N = 4096
    if len(m) < N * 4:
        return 0, True, 0.0
    fr = np.stack([m[i:i + N] for i in range(0, len(m) - N, N // 2)]) * np.hanning(N)
    P = (np.abs(np.fft.rfft(fr, axis=1)) ** 2).mean(axis=0)
    f = np.fft.rfftfreq(N, 1 / fs)
    ok = (f > 60) & (f < 2000)
    pc = (np.round(12 * np.log2(f[ok] / 440.0)) + 9) % 12
    chroma = np.bincount(pc.astype(int), weights=np.sqrt(P[ok]), minlength=12)
    chroma = chroma / (chroma.sum() + 1e-12)
    best, out = -2.0, (0, True, 0.0)
    scores = []
    for t in range(12):
        for maj, prof in ((True, _MAJ), (False, _MIN)):
            c = float(np.corrcoef(np.roll(prof, t), chroma)[0, 1])
            scores.append(c)
            if c > best:
                best, out = c, (t, maj, c)
    return out


def scale_of(tonic, major):
    steps = [0, 2, 4, 5, 7, 9, 11] if major else [0, 2, 3, 5, 7, 8, 10]
    return sorted((tonic + s) % 12 for s in steps)


def tune_curve(f0, clar, hop_s, scale, amount):
    """Correction en demi-tons à appliquer à chaque instant. On ne touche qu'aux notes tenues (le rap parlé et les glissés
    ne bougent pas), on corrige le centre de la note et pas le vibrato, et on y va doucement (pas d'effet robot)."""
    n = len(f0)
    corr = np.zeros(n, dtype=np.float32)
    if amount <= 0 or n == 0:
        return corr
    v = f0 > 0
    midi = np.where(v, 69 + 12 * np.log2(np.maximum(f0, 1) / 440.0), 0)
    allowed = np.array(scale)
    i = 0
    L = max(3, int(0.08 / hop_s))            # une note tenue : au moins 80 ms stables
    while i < n:
        if not v[i]:
            i += 1
            continue
        j = i
        while j < n and v[j] and (j == i or abs(midi[j] - midi[j - 1]) < 0.6):
            j += 1
        seg = midi[i:j]
        if j - i >= L:
            # centre de la note (médiane glissante sur ~120 ms : le vibrato reste)
            w = max(3, int(0.12 / hop_s)) | 1
            pad = np.pad(seg, (w // 2, w // 2), mode="edge")
            cen = np.array([np.median(pad[k:k + w]) for k in range(len(seg))])
            spread = float(np.percentile(np.abs(np.diff(cen)), 90)) if len(cen) > 2 else 0
            if spread < 0.08:                                    # assez stable pour être une note chantée
                tgt = np.round(cen).copy()
                # note la plus proche dans la gamme
                for k in range(len(cen)):
                    d = (allowed - (cen[k] % 12) + 6) % 12 - 6
                    tgt[k] = cen[k] + d[np.argmin(np.abs(d))]
                c = (tgt - cen)
                c = np.where(np.abs(c) > 0.7, 0, c)              # trop loin : sans doute volontaire, on laisse
                # moyenne par note (une seule correction par note, appliquée en douceur)
                cm = float(np.median(c))
                ramp = np.ones(len(seg), dtype=np.float32)
                r = min(len(seg) // 3, int(0.04 / hop_s))
                if r > 1:
                    ramp[:r] = np.linspace(0, 1, r)
                    ramp[-r:] = np.linspace(1, 0, r)
                corr[i:j] = cm * amount * ramp
        i = j
    return corr


def psola_shift(x, sr, f0, hop, semis):
    """Décale la hauteur sans toucher au timbre ni à la durée (PSOLA) : chaque période de la voix est recopiée un peu plus
    serrée ou plus espacée. Seulement là où une correction est demandée ; ailleurs, le son d'origine."""
    m = (x[:, 0] + x[:, 1]) / 2 if x.ndim > 1 else x
    side = (x[:, 0] - x[:, 1]) / 2 if x.ndim > 1 else None
    n = len(m)
    t_f = (np.arange(len(f0)) * hop + hop / 2).astype(np.float64)
    act = np.abs(semis) > 0.02
    if not act.any():
        return x
    out = m.copy()
    # régions à traiter, avec 30 ms de marge pour les fondus
    edges = np.flatnonzero(np.diff(np.concatenate([[0], act.astype(np.int8), [0]])))
    for a_i, b_i in zip(edges[::2], edges[1::2]):
        a = max(0, int(t_f[a_i] - 0.03 * sr))
        b = min(n, int(t_f[min(b_i, len(t_f) - 1)] + 0.03 * sr))
        if b - a < int(0.05 * sr):
            continue
        tt = np.arange(a, b)
        fz = np.interp(tt, t_f, np.where(f0 > 0, f0, 0))
        if (fz <= 0).any():
            good = fz > 0
            if good.sum() < 10:
                continue
            fz = np.interp(tt, tt[good], fz[good])
        rz = 2 ** (np.interp(tt, t_f, semis) / 12)
        seg = m[a:b]
        # marques d'analyse : une par période, calées sur les pics
        marks = []
        p = 0.0
        while p < len(seg) - 1:
            per = sr / fz[int(p)]
            c = int(p)
            w = int(per * 0.3)
            lo_, hi_ = max(0, c - w), min(len(seg), c + w + 1)
            k = lo_ + int(np.argmax(seg[lo_:hi_])) if hi_ > lo_ else c
            marks.append(k)
            p = max(k + per * 0.7, p + per)
        marks = np.array(sorted(set(marks)))
        if len(marks) < 4:
            continue
        # marques de synthèse : espacées de la période visée
        res = np.zeros(len(seg), dtype=np.float64)
        wsum = np.zeros(len(seg), dtype=np.float64)
        s = float(marks[0])
        while s < len(seg) - 1:
            per_t = sr / (fz[int(s)] * rz[int(s)])
            k = int(np.argmin(np.abs(marks - s)))
            c = marks[k]
            per = int(sr / fz[c])
            L2 = per
            lo_, hi_ = c - L2, c + L2
            if lo_ >= 0 and hi_ <= len(seg):
                g = seg[lo_:hi_] * np.hanning(2 * L2)
                d0 = int(round(s)) - L2
                a2, b2 = max(0, d0), min(len(seg), d0 + 2 * L2)
                if b2 > a2:
                    res[a2:b2] += g[a2 - d0:b2 - d0]
                    wsum[a2:b2] += np.hanning(2 * L2)[a2 - d0:b2 - d0]
            s += per_t
        res = np.where(wsum > 1e-3, res / np.maximum(wsum, 1e-3), seg)
        # fondu de 25 ms vers le son d'origine aux bords
        f = min(int(0.025 * sr), len(seg) // 4)
        env = np.ones(len(seg))
        env[:f] = np.linspace(0, 1, f)
        env[-f:] = np.linspace(1, 0, f)
        out[a:b] = seg * (1 - env) + res * env
    if side is None:
        return out.astype(np.float32)
    return np.stack([out + side, out - side], axis=1).astype(np.float32)


def tune_voice(x, sr, amount, key=None):
    """Corrige les notes chantées d'une voix vers la gamme (tonalité donnée, sinon détectée sur la voix).
    Renvoie (voix, constat)."""
    if amount <= 0:
        return x, ""
    f0, clar, hop = pitch_track(x, sr)
    if not (f0 > 0).any():
        return x, ""
    if key is None:
        t, maj, conf = detect_key(x, sr)
    else:
        t, maj = key
    sc = scale_of(t, maj)
    semis = tune_curve(f0, clar, hop / sr, sc, amount)
    sm = int(0.03 * sr / hop) | 1                                  # passages adoucis (30 ms)
    if sm > 1:
        k = np.hanning(sm + 2)[1:-1]
        semis = np.convolve(semis, k / k.sum(), mode="same").astype(np.float32)
    notes = int((np.abs(np.diff(np.concatenate([[0], (np.abs(semis) > 0.05).astype(np.int8)]))) > 0).sum() // 2)
    if notes == 0:
        return x, f"Justesse : rien à corriger en {NOTE_NAMES[t]} {'majeur' if maj else 'mineur'}"
    y = psola_shift(x, sr, f0, hop, semis)
    return y, f"Justesse : {notes} note{'s' if notes > 1 else ''} recentrée{'s' if notes > 1 else ''} ({NOTE_NAMES[t]} {'majeur' if maj else 'mineur'})"


# --- effets de voix posés sur des passages, et deuxième voix créée depuis la prise ------------------------------
FX_KINDS = [["double", "Deuxième voix (derrière, décalée)"], ["doubles", "Doubles gauche et droite"], ["sat", "Saturation"],
            ["phone", "Téléphone"], ["radio", "Radio, lo-fi"], ["throw", "Écho de fin de phrase"], ["verb", "Grande réverbe"],
            ["open", "Filtre qui s'ouvre"], ["wide", "Voix large"]]


def _lp(fc, slope=24):
    return -np.maximum(0, np.log2(GRID / fc)) * slope


def _wobble(n, sr, seed, rate=0.8):
    """Une courbe lente et irrégulière entre −1 et 1 (comme une vraie personne qui ne refait jamais pareil)."""
    rng = np.random.default_rng(seed)
    k = max(4, int(n / sr * rate) + 4)                             # un point toutes les 1/rate secondes
    pts = rng.uniform(-1, 1, k)
    cr = 200                                                       # calcul à 200 points par seconde, puis étiré : rapide
    m = max(8, int(n / sr * cr))
    v = np.interp(np.linspace(0, k - 1, m), np.arange(k), pts)
    w = max(3, min(int(cr / rate / 3), m - 1 if m % 2 == 0 else m))   # jamais plus long que la courbe (passages courts)
    c = np.convolve(v, np.hanning(w) / np.hanning(w).sum(), mode="same")[:m]
    c = np.interp(np.linspace(0, m - 1, n), np.arange(m), c)
    return c / max(1e-9, float(np.abs(c).max()))


def _vdelay(x, d):
    """Retard variable (en échantillons, fractionnaire) : y[n] = x[n − d[n]]. Un retard qui bouge change aussi un peu la
    hauteur : c'est ce qui rend une deuxième voix crédible."""
    n = len(x)
    pos = np.arange(n) - d
    pos = np.clip(pos, 0, n - 1)
    i = np.floor(pos).astype(np.int64)
    f = (pos - i)[:, None] if x.ndim == 2 else pos - i
    j = np.minimum(i + 1, n - 1)
    return (x[i] * (1 - f) + x[j] * f).astype(np.float32)


def double_voice(x, sr, seed=1, base_ms=24.0, depth_ms=9.0):
    """Une deuxième prise imaginée à partir de la première : en retard de 15 à 35 ms, un timing qui flotte, une hauteur qui
    varie de quelques centièmes de ton, un timbre plus fin et plus sombre, plus compressée. Elle se place derrière la voix."""
    n = len(x)
    m = (x[:, 0] + x[:, 1]) / 2 if x.ndim == 2 else x
    v = (depth_ms * _wobble(n, sr, seed, 0.35) + 1.5 * _wobble(n, sr, seed + 7, 1.5)) * sr / 1000
    sl = float(np.abs(np.diff(v)).max()) if n > 1 else 0.0
    if sl > 0.005:                                                # au plus ±8 centièmes de ton : une autre prise, pas un effet
        v = v * (0.005 / sl)
    y = _vdelay(m, base_ms * sr / 1000 + v)
    amp = 10 ** (1.2 * _wobble(n, sr, seed + 3, 1.5) / 20)          # la deuxième prise ne pousse pas pareil
    y = y * amp
    eq = _hp(220, 12) + _bell(3000, -2.0, 1.5) + _shelf(9000, -2.5) + _bell(700, -1.0, 1.0)
    y2 = apply_eq(np.stack([y, y], axis=1), sr, eq, eq)
    y2, _ = compress(y2, sr, 4.0, att=0.004, rel=0.08)
    return y2.astype(np.float32)


def _env(n, a, b, fade):
    e = np.zeros(n, dtype=np.float32)
    a, b = max(0, a), min(n, b)
    if b <= a:
        return e
    e[a:b] = 1
    f = min(fade, (b - a) // 2)
    if f > 1:
        r = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, f))).astype(np.float32)
        e[a:a + f] = r
        e[b - f:b] = r[::-1]
    return e


def voice_regions(lead, sr, regs, a0, bpm):
    """Applique les passages choisis par l'utilisateur sur la voix principale. Renvoie (voix, couche en plus, envoi réverbe)."""
    n = len(lead)
    extra = np.zeros_like(lead)
    xsend = np.zeros_like(lead)
    used = False
    for k, r in enumerate(regs[:40]):
        try:
            a = int(float(r["start"]) * sr) - a0
            b = int(float(r["end"]) * sr) - a0
            kind, amt = str(r.get("type", "double")), float(r.get("amount", 0.6))
        except (KeyError, TypeError, ValueError):
            continue
        tail = int(sr * 3.0) if kind in ("throw", "verb") else 0
        if b <= 0 or a >= n or b - a < int(0.05 * sr):
            continue
        e = _env(n, a, b, int(0.03 * sr))[:, None]
        lo, hi = max(0, a - int(0.1 * sr)), min(n, b + int(0.1 * sr) + tail)
        seg = lead[lo:hi]
        eloc = e[lo:hi]
        if kind in ("double", "doubles"):
            g = 10 ** ((-14 + 8 * amt) / 20)                      # de −14 à −6 dB sous la voix
            if kind == "double":
                d = double_voice(seg, sr, seed=11 + k)
                extra[lo:hi] += d * eloc * g
                xsend[lo:hi] += d * eloc * g * 1.5
            else:
                for s, side in ((21 + k, -1), (37 + k, 1)):
                    d = double_voice(seg, sr, seed=s, base_ms=18 + 10 * (side > 0))
                    th = (side * 0.75 + 1) * math.pi / 4
                    d = d * np.array([math.cos(th), math.sin(th)], dtype=np.float32) * math.sqrt(2)
                    extra[lo:hi] += d * eloc * g * 0.8
                    xsend[lo:hi] += d * eloc * g
            used = True
            continue
        if kind in ("throw", "verb"):                              # s'ajoute après la phrase, sans toucher à la voix
            src = seg * eloc
            if kind == "throw":
                dl = (60.0 / bpm if bpm else 0.375)
                while dl > 0.6:
                    dl /= 2
                kk = int(sr * dl)
                m = (src[:, 0] + src[:, 1]) / 2
                m = conv(m, low_fir(5000, sr, 513), 256)
                m = m - conv(m, low_fir(400, sr, 1025), 512)
                out = np.zeros_like(src)
                for rep in range(6):
                    sh = kk * (rep + 1)
                    if sh >= len(m):
                        break
                    out[sh:, rep % 2] += m[:len(m) - sh] * (0.55 ** rep)
                extra[lo:hi] += out * (0.35 + 0.5 * amt)
            else:
                h = room(sr, 3.2, seed=19, predelay=0.03, size=1.6)
                f = _hp(300, 12) + _shelf(7000, -6)
                h = np.stack([conv(h[:, c], min_phase(GRID, f, sr, 1024)) for c in range(2)], axis=1)
                wet = np.stack([conv(src[:, c], h[:, c]) for c in range(2)], axis=1)
                extra[lo:hi] += wet[:hi - lo] * (0.25 + 0.45 * amt)
            used = True
            continue
        # effets qui remplacent la voix sur le passage (fondu de 30 ms à l'entrée et à la sortie)
        if kind == "sat":
            fx = warm(seg, 6 + 14 * amt)
            fx = apply_eq(fx, sr, _shelf(7000, -3 * amt), _shelf(7000, -3 * amt))
        elif kind == "phone":
            c = _hp(400, 30) + _lp(3400, 30) + _bell(1500, 3, 1.5)
            fx = warm(apply_eq(seg, sr, c, c), 6 + 6 * amt)
        elif kind == "radio":
            c = _hp(250, 24) + _lp(5500, 24) + _bell(1200, 2, 1.5)
            fx = warm(apply_eq(seg, sr, c, c), 4 + 6 * amt)
            step = max(1, int(3 * amt))                            # un peu de grain numérique
            if step > 1:
                fx = np.repeat(fx[::step], step, axis=0)[:len(fx)]
                fx = conv(fx, low_fir(7000, sr, 257), 128)
        elif kind == "open":
            L = len(seg)
            t = np.clip((np.arange(L) - (a - lo)) / max(1, b - a), 0, 1)[:, None]
            v = [conv(seg, low_fir(fc, sr, 1025), 512) for fc in (400, 1200, 3500)] + [seg]
            w = t * 3
            fx = np.zeros_like(seg)
            for i in range(4):
                fx += v[i] * np.clip(1 - np.abs(w - i), 0, 1)
        elif kind == "wide":
            l = double_voice(seg, sr, seed=51 + k, base_ms=12, depth_ms=4)
            r = double_voice(seg, sr, seed=73 + k, base_ms=16, depth_ms=4)
            fx = seg * 0.8 + np.stack([l[:, 0], r[:, 1]], axis=1) * (0.35 + 0.35 * amt)
        else:
            continue
        mix_amt = 1.0 if kind in ("phone", "radio", "open") else 0.5 + 0.5 * amt
        lead[lo:hi] = seg * (1 - eloc * mix_amt) + fx.astype(np.float32) * eloc * mix_amt
    return lead, (extra if used else None), xsend


def integrate(lead, beat, sr, amt):
    """La voix dans la prod, pas posée dessus : elle sature un peu plus quand la prod pousse (comme si elles passaient dans la
    même console), avec la même couleur."""
    hop = max(16, sr // 1000)
    lv = _level(beat, hop)
    e = np.clip((lv - (_top(lv, 90) - 12)) / 12, 0, 1)
    e = _follow(e, 0.01, 0.15, hop / sr)
    drive = _expand(e * 7.0 * amt + 1.0 * amt, hop, len(lead))[:, None]
    g = 10 ** (drive / 20)
    pk = float(np.percentile(np.abs(lead), 99.9)) + EPS
    u = lead / pk
    y = np.tanh(u * g) / g * pk
    l0 = float((lead ** 2).mean())
    return (y * math.sqrt(l0 / max(EPS, float((y ** 2).mean())))).astype(np.float32)


@functools.lru_cache(maxsize=4)
def vocal_plate(sr):
    h = room(sr, 1.0, seed=11, predelay=0.08, size=0.7)
    f = _hp(400, 12) + _shelf(6000, -9)
    return np.stack([conv(h[:, c], min_phase(GRID, f, sr, 1024)) for c in range(2)], axis=1).astype(np.float32)


def tone_curve(mid, sound, amount):
    """Correction du mix complet vers le son visé (voir bus_tone), à partir d'une analyse faite une fois."""
    if amount <= 0:
        return np.zeros_like(GRID)
    t = None
    if isinstance(sound, str) and sound[:2] in ("b:", "u:"):
        import cibles
        t = cibles.get(sound)
    if t is not None:
        import cibles
        cur = cibles.correction(mid, t, amount, 5.0)
    else:
        cur = match_curve(mid, neutral_curve(), amount * 0.7, 3.5)
    cur = np.where((GRID > 2000) & (GRID < 7000), np.maximum(cur, -1.5), cur)    # la présence de la voix vit là : on y touche peu
    return _smooth(np.where(GRID < 30, np.minimum(cur, 0), cur), 0.33)


def mix(tracks, sr, voice=0.0, carve=0.5, glue=0.5, reverb=0.25, ess=0.5, say=None, vstyle="auto", eqv=0.85, dn=0.5,
        punch=0.7, airv=0.6, sound=None, P=None):
    """tracks : [{name, x, role, gain, pan}] → (mix, détail par piste). Ancienne façon d'appeler : préparation + rendu d'un coup."""
    say = say or (lambda p, t: None)
    Q = {**MIX_DEFAULTS, "voice_db": voice, "carve": carve, "glue": glue, "vcomp": glue, "ess": ess, "vstyle": vstyle,
         "eqv": eqv, "denoise": dn, "punch": punch, "air": airv, "sound": sound or "auto",
         "vreverb": reverb * 0.8, "vdelay": reverb, "depth": reverb * 0.8, **(P or {})}
    prep = mix_prepare(tracks, sr, Q, say=lambda p, t: say(p * 0.6, t))
    return mix_render(prep, Q, say=lambda p, t: say(60 + p * 0.4, t))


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
              F("depth", "Profondeur du mix (%)", "range", 25, min=0, max=100, step=5,
                hint="Plusieurs pistes : réverbérations et écho dosés par rôle, pour que le mix ne soit pas plat et collé"),
              F("air", "Air sur la voix (%)", "range", 60, min=0, max=100, step=5,
                hint="Brillance recréée au-dessus de 7 kHz, même quand la prise en manque"),
              F("punch", "Punch de la batterie (%)", "range", 60, min=0, max=100, step=5,
                hint="Plusieurs pistes : attaques mises en avant et compression parallèle sur la batterie"),
              F("sound", "Son visé", "select", "auto", options=[["auto", "Neutre"]],
                hint="Le mix complet est comparé à ce son : grave qui manque, bas-médiums en trop (son « carton »), médiums durs, air. "
                     "Le mastering final suit aussi ce son"),
              F("voice", "Voix dans le mix", "seg", "0", options=[["-2", "En retrait"], ["0", "Équilibrée"], ["2", "En avant"]],
                hint="Seulement avec plusieurs pistes"),
              F("carve", "Place pour la voix (%)", "range", 50, min=0, max=100, step=5, hint="Plusieurs pistes : les instruments s'écartent quand la voix est là"),
              F("master", "Volume final et finition", "toggle", True),
              F("target", "Volume final (LUFS)", "seg", "auto", options=MIX_TARGETS, show={"master": "true"}),
              F("ref", "Morceau de référence (facultatif, plusieurs pistes)", "file", "", accept=["audio", "video"], show={"master": "true"})],
      note="Une seule piste de voix : elle ressort traitée à côté de l'originale (nom + « _voix »), prête à publier. Plusieurs pistes : "
           "elles doivent démarrer au même moment (export « pistes séparées ») ; vérifie le rôle de chaque piste, c'est lui qui décide du "
           "traitement. Tu peux aussi déposer un dossier entier.")
def mix_params(o):
    """Réglages de la page Mixage → réglages du mixeur (la page Studio, elle, les règle tous un par un)."""
    pc = lambda k, d: float(o.get(k, d)) / 100
    depth = pc("depth", 25)
    P = {**MIX_DEFAULTS, "voice_db": float(o.get("voice", 0)), "carve": pc("carve", 50), "glue": pc("glue", 50), "vcomp": pc("glue", 50),
         "ess": pc("ess", 50), "vstyle": o.get("vstyle", "auto"), "eqv": pc("eqv", 85), "denoise": pc("denoise", 50),
         "punch": pc("punch", 70), "air": pc("air", 60), "sound": o.get("sound", "auto") or "auto",
         "vreverb": pc("reverb", 0) or depth * 0.8, "vdelay": depth, "depth": depth * 0.8}
    adv = o.get("advanced")
    if isinstance(adv, dict):
        P.update({k: v for k, v in adv.items() if k in MIX_DEFAULTS})
    return P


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
    y, detail = mix(tracks, sr, say=lambda p, t: ctx.step(14 + p * 0.5, t), P=mix_params(o))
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
        snd = o.get("sound", "auto")
        if not ref and isinstance(snd, str) and snd[:2] in ("b:", "u:"):
            mo.update(style=snd, power="loud", stereo=0.55, eq=0.8)
            if o["target"] == "auto":
                mo["target"] = None                               # volume de la cible apprise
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
                          say=lambda p, s: ctx.step(15 + p * 0.75, s), airv=pc("air") if "air" in o else 0.0)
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


# ==========================================================================
# OUTIL : apprendre un son (cible de mastering)
# ==========================================================================
@tool("cible", "Apprendre un son", "audio",
      "Donne 10 à 30 titres que tu aimes : Moby mesure leur équilibre, leur largeur, leur punch et leur volume, "
      "et en fait un style de mastering à ton nom.",
      accept=SOUND, per_file=False, min_files=3, button="Apprendre",
      fields=[F("name", "Nom du style", "text", "", placeholder="Rap FR, mes sons préférés…")],
      note="Prends des titres finis (masterisés), du même univers, en bonne qualité. Rien n'est copié : seuls des chiffres sont gardés. "
           "Le style apparaît ensuite dans « Mastering », menu « Style ». Tu peux aussi déposer un dossier entier.")
def t_cible(ctx, files, o):
    import cibles
    name = " ".join(str(o.get("name") or "").split()) or "Mon son"
    t, skipped = cibles.build(files, name, say=lambda p, s: ctx.step(2 + p * 0.9, s))
    tid = cibles.save(t)
    refresh_styles()
    ctx.table(f"Ce que Moby a appris sur {t['n']} titres · {t['name']}", ["Mesure", "Typique", "La moitié des titres"], cibles.describe(t))
    if skipped:
        ctx.table("Titres mis de côté", ["Titre", "Raison"], [[os.path.basename(p), r] for p, r in skipped])
    ctx.job.report["target_id"] = tid
    ctx.say(f"Style « {t['name']} » appris sur {t['n']} titres. Il est dans Mastering, menu « Style ».")


try:
    refresh_styles()
except Exception as e:                                           # une cible abîmée ne doit pas empêcher Moby de démarrer
    log_error(f"Cibles de mastering : {e}")
