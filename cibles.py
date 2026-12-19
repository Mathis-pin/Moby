"""Moby — cibles de son apprises sur de vrais morceaux.

Une cible décrit comment sonnent des morceaux qu'on aime : équilibre des fréquences, largeur stéréo par zone,
densité (écart crête / volume moyen), volume, punch par zone. On garde pour chaque mesure la médiane ET la plage
où se trouve la moitié des morceaux (25e à 75e percentile) : tant qu'un mix est dans cette plage, le mastering
n'y touche pas ; il corrige seulement ce qui en sort. Seuls des chiffres sont gardés, jamais le son des morceaux.
"""

import os
import re
import json
import time

import numpy as np

import outils as O
import son
from son import GRID, EPS, _norm, _smooth

TARGETS_DIR = os.path.join(O.DEP_DIR, "cibles")
BUILTIN = os.path.join(O.RES_DIR, "cibles")
BANDS = [("sub", 20, 70), ("graves", 70, 250), ("médiums", 250, 2500), ("aigus", 2500, 8000), ("air", 8000, 20000)]
STEP = 2                                     # on garde un point sur deux de la grille (1/6 d'octave) : bien assez précis


def _bandpass(x, sr, lo, hi):
    """Filtre passe-bande par FFT (morceau entier, sans déphasage)."""
    F = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / sr)
    w = np.clip((f - lo * 0.85) / (lo * 0.3), 0, 1) * np.clip((hi * 1.15 - f) / (hi * 0.3), 0, 1)
    return np.fft.irfft(F * w, len(x))


def profile(x, sr):
    """Mesures d'un morceau, comparables d'un morceau à l'autre."""
    a = son.analyse(x, sr)
    mid = _smooth(_norm(a["mid"]), 0.33)
    wid = _smooth(a["side"] - a["mid"], 1.0)
    return {"mid": mid, "wid": wid, "I": a["I"], "PLR": a["PLR"], "LRA": a.get("LRA", 0.0), "width": a["width"], "punch": punch_of(x, sr),
            "mono": a["mono"]}


def punch_of(x, sr):
    """Punch par zone : écart (dB) entre les coups forts (95e percentile de l'énergie sur 46 ms) et le niveau courant (médiane).
    Un mastering qui écrase les attaques fait baisser ce chiffre."""
    m = ((x[:, 0] + x[:, 1]) / 2)[: sr * 240].astype(np.float32)       # 4 minutes suffisent
    n = 2048 if sr <= 48000 else 4096
    hop = n // 2
    k = (len(m) - n) // hop
    if k < 40:
        return {b: 0.0 for b, _, _ in BANDS}
    win = np.hanning(n).astype(np.float32)
    f = np.fft.rfftfreq(n, 1 / sr)
    E = np.zeros((k, len(BANDS)), dtype=np.float64)
    for a in range(0, k, 2048):
        fr = np.stack([m[i * hop:i * hop + n] for i in range(a, min(k, a + 2048))]) * win
        P = np.abs(np.fft.rfft(fr, axis=1)) ** 2
        for j, (_, lo, hi) in enumerate(BANDS):
            E[a:a + len(P), j] = P[:, (f >= lo) & (f < hi)].sum(axis=1)
    out = {}
    for j, (name, _, _) in enumerate(BANDS):
        e = np.sqrt(E[:, j] + EPS)
        live = e[e > e.max() * 0.03]
        out[name] = float(20 * np.log10(np.percentile(live, 95) / np.median(live))) if len(live) > 20 else 0.0
    return out


def _pct(rows, q):
    return [round(float(v), 2) for v in np.percentile(np.array(rows), q, axis=0)]


def build(paths, name, say=None):
    """Apprend une cible sur une liste de morceaux. Renvoie (cible, morceaux mis de côté avec la raison)."""
    say = say or (lambda p, t: None)
    profs, skipped = [], []
    for k, p in enumerate(paths):
        say(100 * k / max(1, len(paths)), f"Écoute de {os.path.basename(p)}…")
        try:
            x = son.load(p, 44100)
        except Exception as e:
            skipped.append((p, f"illisible ({e})"))
            continue
        if len(x) < 44100 * 20:
            skipped.append((p, "moins de 20 secondes"))
            continue
        pr = profile(x, 44100)
        if pr["mono"]:
            skipped.append((p, "en mono"))
            continue
        profs.append(pr)
    if len(profs) < 3:
        raise son.ToolError("Il faut au moins 3 morceaux utilisables pour apprendre une cible (de préférence 10 à 30).")
    g = GRID[::STEP]
    mids = [p["mid"][::STEP] for p in profs]
    wids = [p["wid"][::STEP] for p in profs]
    sc = lambda k: [p[k] for p in profs]
    t = {"name": " ".join(str(name).split())[:40] or "Ma cible", "n": len(profs), "created": time.time(),
         "grid": [round(float(v), 1) for v in g],
         "mid": {"p25": _pct(mids, 25), "p50": _pct(mids, 50), "p75": _pct(mids, 75)},
         "wid": {"p25": _pct(wids, 25), "p50": _pct(wids, 50), "p75": _pct(wids, 75)},
         "lufs": {q: round(float(np.percentile(sc("I"), q)), 1) for q in (25, 50, 75)},
         "plr": {q: round(float(np.percentile(sc("PLR"), q)), 1) for q in (25, 50, 75)},
         "lra": {q: round(float(np.percentile(sc("LRA"), q)), 1) for q in (25, 50, 75)},
         "width": {q: round(float(np.percentile(sc("width"), q)), 1) for q in (25, 50, 75)},
         "punch": {b: {q: round(float(np.percentile([p["punch"][b] for p in profs], q)), 1) for q in (25, 50, 75)} for b, _, _ in BANDS}}
    t["lufs"] = {str(k): v for k, v in t["lufs"].items()}
    for k in ("plr", "lra", "width"):
        t[k] = {str(q): v for q, v in t[k].items()}
    t["punch"] = {b: {str(q): v for q, v in d.items()} for b, d in t["punch"].items()}
    return t, skipped


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower().encode("ascii", "ignore").decode()).strip("-")
    return s[:30] or "cible"


def save(t):
    os.makedirs(TARGETS_DIR, exist_ok=True)
    base = slug(t["name"])
    p = os.path.join(TARGETS_DIR, base + ".json")
    k = 2
    while os.path.exists(p):
        p = os.path.join(TARGETS_DIR, f"{base}-{k}.json")
        k += 1
    O.write_json(p, t)
    return "u:" + os.path.splitext(os.path.basename(p))[0]


def targets():
    """Cibles livrées avec Moby (b:…) puis celles de l'utilisateur (u:…)."""
    out = []
    for pre, d in (("b:", BUILTIN), ("u:", TARGETS_DIR)):
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                if f.endswith(".json"):
                    try:
                        t = json.load(open(os.path.join(d, f), encoding="utf-8"))
                        out.append((pre + f[:-5], t))
                    except Exception:
                        pass
    return out


def get(tid):
    return next((t for k, t in targets() if k == tid), None)


def delete(tid):
    if tid.startswith("u:"):
        p = os.path.join(TARGETS_DIR, tid[2:] + ".json")
        if os.path.isfile(p):
            os.remove(p)
            return True
    return False


def curve(t, key="mid", q="p50"):
    """Une courbe de la cible remise sur la grille complète."""
    return np.interp(np.log(GRID), np.log(np.array(t["grid"])), np.array(t[key][q]))


def correction(src_mid, t, amount, limit):
    """Correction d'égalisation vers la cible : rien tant que le morceau est dans la plage des morceaux de référence,
    puis on le ramène vers la médiane ce qui en sort (dosé par amount, plafonné à ±limit dB)."""
    s = _smooth(_norm(src_mid), 0.33)
    lo, mid, hi = (curve(t, "mid", q) for q in ("p25", "p50", "p75"))      # déjà à la même échelle que _norm
    d = np.where(s < lo, mid - s, np.where(s > hi, mid - s, 0.0))
    # hors de la plage : on corrige l'écart à la médiane, mais seulement la partie qui dépasse la plage, plus un peu
    over = np.where(s < lo, lo - s, np.where(s > hi, s - hi, 0.0))
    d = np.sign(d) * np.minimum(np.abs(d), over + 1.0)
    d = np.where((s < -45) & (d > 0), 0, d)                  # on ne remonte pas ce qui n'existe pas
    d = np.where((GRID < 28) & (d > 0), 0, d)
    d = _smooth(d, 0.5)
    return _smooth(limit * np.tanh(amount * d / limit), 0.33)


def describe(t):
    """Résumé en mots, pour la page."""
    n = son._n
    rng = lambda label, d: [label, n(d["50"]), f"{n(d['25'])} à {n(d['75'])}"]
    return [rng("Volume (LUFS)", t["lufs"]), rng("Densité, crête / volume (dB)", t["plr"]), rng("Largeur stéréo (%)", t["width"]),
            rng("Punch des graves (dB)", t["punch"]["graves"]), rng("Punch des médiums (dB)", t["punch"]["médiums"]),
            rng("Punch des aigus (dB)", t["punch"]["aigus"])]
