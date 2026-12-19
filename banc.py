"""Moby — banc d'essai du son : mesures qui disent si un traitement a amélioré ou abîmé un morceau.

Chaque mesure compare l'entrée et la sortie (et, si on en a une, une cible apprise) :
- volume et crête vraie, y compris APRÈS un passage en AAC 256 kb/s comme sur les plateformes ;
- punch : les coups (kick, caisse claire, attaques) gardent-ils leur relief, zone par zone ;
- son ajouté : énergie qui apparaît là où l'entrée n'en avait pas (saturation, écrêtage, repliement) ;
- compatibilité mono : ce que perd le morceau sur un téléphone ou une enceinte mono ;
- écart à la cible : ce qui sort encore de la plage des morceaux de référence ;
- bruit de fond (pour les voix).
Sert aux essais de développement : rien ici n'est montré tel quel dans l'appli.
"""

import os
import subprocess
import tempfile

import numpy as np

import son
from son import GRID, EPS

N = 4096


def _stft_mag(m, n=N):
    hop = n // 2
    k = 1 + (len(m) - n) // hop
    if k < 4:
        return np.zeros((0, n // 2 + 1))
    idx = np.arange(k)
    if k > 1200:
        idx = np.linspace(0, k - 1, 1200).astype(int)
    win = np.hanning(n)
    return np.abs(np.fft.rfft(np.stack([m[i * hop:i * hop + n] for i in idx]) * win, axis=1))


def added_sound(x, y, sr):
    """Énergie « nouvelle » de la sortie, en dB sous le signal : ce qui apparaît dans des fréquences où l'entrée était
    presque vide au même moment (harmoniques de saturation, écrêtage, repliement). Plus c'est bas, plus c'est propre."""
    n = min(len(x), len(y))
    a, b = _stft_mag(x[:n].mean(axis=1)), _stft_mag(y[:n].mean(axis=1))
    if not len(a):
        return None
    a2, b2 = a ** 2, b ** 2
    # gain de la sortie par zone (1/3 d'octave) et par instant : l'égalisation et la compression ne sont pas du son ajouté
    f = np.fft.rfftfreq(N, 1 / sr)
    bands = np.clip(np.round(3 * np.log2(np.maximum(f, 20) / 20)).astype(int), 0, 40)
    out_new = 0.0
    tot = b2.sum()
    for k in range(bands.max() + 1):
        z = bands == k
        if not z.any():
            continue
        ga = a2[:, z].sum(axis=1)
        gb = b2[:, z].sum(axis=1)
        g = np.sqrt(gb / np.maximum(ga, EPS))
        pred = a2[:, z] * (g ** 2)[:, None]
        # case par case : la sortie dépasse de beaucoup ce que l'entrée, au même gain, y mettait
        new = np.maximum(b2[:, z] - 4 * pred, 0)
        out_new += new.sum()
    return float(10 * np.log10(max(out_new, EPS) / max(tot, EPS)))


def punch(x, sr):
    import cibles
    return cibles.punch_of(x, sr)


def after_aac(y, sr):
    return son.codec_peak(y, sr)


def mono_loss(y, sr):
    """Volume perdu en passant en mono (dB) : au-delà de 1,5 dB, des éléments s'effacent sur un téléphone."""
    st = son.loudness(y, sr)["I"]
    m = (y[:, 0] + y[:, 1]) / 2
    mo = son.loudness(np.stack([m, m], axis=1), sr)["I"]
    return float(st - mo)


def target_gap(y, sr, t):
    """Écart moyen (dB) à la plage de la cible, entre 40 Hz et 14 kHz : 0 = entièrement dans la plage des références."""
    import cibles
    a = son.analyse(y, sr)
    s = son._smooth(son._norm(a["mid"]), 0.33)
    lo, hi = cibles.curve(t, "mid", "p25"), cibles.curve(t, "mid", "p75")
    out = np.where(s < lo, lo - s, np.where(s > hi, s - hi, 0))
    z = (GRID > 40) & (GRID < 14000)
    return float(np.sqrt(np.mean(out[z] ** 2)))


def noise_floor(y, sr):
    """Niveau des passages les plus calmes par rapport aux plus forts (dB) : utile pour une voix seule."""
    m = y.mean(axis=1)
    n = int(sr * 0.05)
    e = np.sqrt(np.convolve(m ** 2, np.ones(n) / n, "valid")[::n] + EPS)
    return float(20 * np.log10(np.percentile(e, 5) / np.percentile(e, 95)))


def measure(x, y, sr, t=None, voice=False):
    """Toutes les mesures d'une version y faite à partir de x."""
    a, b = son.analyse(x, sr), son.analyse(y, sr)
    pa, pb = punch(x, sr), punch(y, sr)
    r = {"I": b["I"], "TP": b["TP"], "TP_aac": after_aac(y, sr), "PLR": b["PLR"], "LRA": b.get("LRA", 0.0), "width": b["width"],
         "mono_loss": mono_loss(y, sr), "added": added_sound(x, y, sr),
         "punch": {k: round(pb[k] - pa[k], 2) for k in pa}}
    if t:
        r["gap_in"], r["gap_out"] = target_gap(x, sr, t), target_gap(y, sr, t)
    if voice:
        r["noise_in"], r["noise_out"] = noise_floor(x, sr), noise_floor(y, sr)
    return r


def verdicts(r):
    """Les problèmes à corriger avant de garder une version."""
    bad = []
    if r["TP_aac"] > 0.0:
        bad.append(f"sature après AAC ({r['TP_aac']:+.2f} dBTP)")
    if r["added"] is not None and r["added"] > -35:
        bad.append(f"son ajouté audible ({r['added']:.0f} dB)")
    if min(r["punch"].values()) < -1.5:
        k = min(r["punch"], key=r["punch"].get)
        bad.append(f"punch perdu dans les {k} ({r['punch'][k]:+.1f} dB)")
    if r["mono_loss"] > 1.5:
        bad.append(f"perd {r['mono_loss']:.1f} dB en mono")
    if "gap_out" in r and r["gap_out"] > r["gap_in"] + 0.2:
        bad.append("s'éloigne de la cible")
    return bad


PAGE = r"""<!doctype html><html lang="fr"><meta charset="utf-8"><title>Écoute à l'aveugle · __TITLE__</title>
<style>
body{font:15px system-ui,sans-serif;background:#14121f;color:#eee;max-width:760px;margin:32px auto;padding:0 16px}
h1{font-size:20px}p{color:#aaa}.v{display:flex;gap:12px;align-items:center;background:#211d33;border-radius:10px;padding:12px;margin:8px 0}
.v.on{outline:2px solid #ff7a2f}.v button{font:600 18px system-ui;width:52px;height:44px;border-radius:8px;border:0;background:#ff7a2f;color:#fff;cursor:pointer}
input[type=range]{flex:1}.n{width:28px;text-align:right}.name{color:#ffb27a;font-weight:600;min-width:140px}
#bar{display:flex;gap:8px;align-items:center;margin:16px 0}#pos{flex:1}.b{background:#3a3456;color:#fff;border:0;border-radius:8px;padding:8px 14px;cursor:pointer}
textarea{width:100%;background:#211d33;color:#eee;border:0;border-radius:8px;padding:8px}
</style>
<h1>Écoute à l'aveugle · __TITLE__</h1>
<p>Toutes les versions sont au même volume. Clique sur une lettre pour passer à cette version au même endroit du morceau, sans coupure.
Note chaque version de 0 à 10, puis seulement à la fin clique sur « Dévoiler ».</p>
<div id="bar"><button class="b" id="pp">▶ Lecture</button><button class="b" id="back">−5 s</button><input type="range" id="pos" min="0" max="1000" value="0"><span id="t">0:00</span></div>
<div id="list"></div>
<p><textarea id="note" rows="3" placeholder="Ce que tu as entendu (facultatif)"></textarea></p>
<p><button class="b" id="reveal">Dévoiler</button> <span id="res"></span></p>
<script>
const V = __VERSIONS__;
const KEY = "aveugle-__ID__";
let cur = 0, playing = false;
const saved = JSON.parse(localStorage.getItem(KEY) || "{}");
const list = document.getElementById("list");
const auds = V.map((v, i) => { const a = new Audio(v.file); a.preload = "auto"; return a; });
V.forEach((v, i) => {
  const d = document.createElement("div"); d.className = "v"; d.innerHTML = `<button>${v.letter}</button><span class="name"></span><input type="range" min="0" max="10" step="1" value="${saved[v.letter] ?? 5}"><span class="n">${saved[v.letter] ?? 5}</span>`;
  d.querySelector("button").onclick = () => sw(i);
  const r = d.querySelector("input"); r.oninput = () => { d.querySelector(".n").textContent = r.value; saved[v.letter] = Number(r.value); localStorage.setItem(KEY, JSON.stringify(saved)); };
  list.appendChild(d);
});
function sw(i) { const t = auds[cur].currentTime; auds.forEach(a => a.pause()); cur = i; auds[i].currentTime = t; if (playing) auds[i].play(); mark(); }
function mark() { [...list.children].forEach((d, i) => d.classList.toggle("on", i === cur)); }
document.getElementById("pp").onclick = () => { playing = !playing; if (playing) auds[cur].play(); else auds[cur].pause(); document.getElementById("pp").textContent = playing ? "❚❚ Pause" : "▶ Lecture"; };
document.getElementById("back").onclick = () => { auds[cur].currentTime = Math.max(0, auds[cur].currentTime - 5); };
const pos = document.getElementById("pos");
pos.oninput = () => { const a = auds[cur]; if (a.duration) a.currentTime = a.duration * pos.value / 1000; };
setInterval(() => { const a = auds[cur]; if (a.duration) { pos.value = 1000 * a.currentTime / a.duration; const s = Math.floor(a.currentTime); document.getElementById("t").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; } }, 250);
document.addEventListener("keydown", e => { const k = Number(e.key); if (k >= 1 && k <= V.length) sw(k - 1); if (e.key === " ") { e.preventDefault(); document.getElementById("pp").click(); } });
document.getElementById("reveal").onclick = () => {
  [...list.children].forEach((d, i) => d.querySelector(".name").textContent = V[i].name);
  const rank = V.map(v => [v.name, saved[v.letter] ?? 5]).sort((a, b) => b[1] - a[1]);
  const txt = "Résultat : " + rank.map(r => `${r[0]} ${r[1]}/10`).join(" · ") + (document.getElementById("note").value ? " · " + document.getElementById("note").value : "");
  document.getElementById("res").textContent = txt; navigator.clipboard && navigator.clipboard.writeText(txt);
};
mark();
</script></html>"""


def blind_page(items, folder, title):
    """items : [(nom, son, sr)]. Écrit les versions au même volume, dans un ordre tiré au hasard, et la page d'écoute.
    Renvoie le chemin de la page (à ouvrir dans un navigateur ; les touches 1, 2, 3… changent de version)."""
    import json
    import random
    import string
    os.makedirs(folder, exist_ok=True)
    lv = [son.loudness(y, sr)["I"] for _, y, sr in items]
    goal = min(lv) - 0.5                                   # on baisse les plus fortes, jamais l'inverse : rien ne sature
    order = list(range(len(items)))
    random.shuffle(order)
    vs = []
    for k, i in enumerate(order):
        name, y, sr = items[i]
        letter = string.ascii_uppercase[k]
        f = f"version_{letter}.wav"
        son.save(os.path.join(folder, f), (y * 10 ** ((goal - lv[i]) / 20)).astype(np.float32), sr, son.ENC["wav16"][1])
        vs.append({"letter": letter, "file": f, "name": name})
    page = PAGE.replace("__TITLE__", title).replace("__ID__", format(random.getrandbits(40), "x")).replace("__VERSIONS__", json.dumps(vs, ensure_ascii=False))
    p = os.path.join(folder, "ecoute.html")
    open(p, "w", encoding="utf-8").write(page)
    return p
