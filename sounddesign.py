# -*- coding: utf-8 -*-
"""
Sound design d'une vidéo par l'IA, sur l'ordinateur.

1. Analyse : changements de plan, moments de mouvement, et ce qu'il y a à l'image (CLIP).
2. Proposition : pour chaque plan, une ambiance et des bruitages (modifiables), plus transitions, impacts et basses.
3. Création : Stable Audio 3 SFX invente chaque son (Powered by Stability AI) ; Moby les place sur l'image,
   calcule les basses (sub propres), nettoie et équilibre chaque piste.
4. Résultat : la vidéo avec son nouveau son, et des pistes séparées à régler dans le Studio.
"""
import os
import re
import json
import math
import time
import uuid
import base64
import shutil
import threading
import subprocess

import numpy as np

import outils as O
import son as S
import ia
from tools import ToolError, vinfo

SR = 48000                    # comme le Studio
GEN_SR = 44100                # sortie du modèle
WORK = os.path.join(O.WORK_DIR, "sounddesign")
CREDIT = "Sons créés avec Stable Audio 3 SFX · Powered by Stability AI"

# --------------------------------------------------------------------------
# Ce que l'IA sait reconnaître : (nom affiché, ce que CLIP cherche à l'image, le son demandé à Stable Audio)
# --------------------------------------------------------------------------
_CLEAN = ", clean field recording, no music"
AMB = [
    ("Forêt", "a forest with trees", "forest ambience, birds chirping, leaves rustling in a light wind"),
    ("Plage, mer", "a beach with ocean waves", "ocean waves on a sandy beach, distant seagulls"),
    ("Ville, rue", "a busy city street", "city street ambience, distant traffic, people passing by"),
    ("Ville la nuit", "a city street at night", "quiet city at night, distant cars, faint urban hum"),
    ("Pièce calme", "a quiet room interior", "quiet indoor room tone, very subtle air hum"),
    ("Maison, salon", "a living room in a house", "cozy living room ambience, clock ticking softly, quiet house"),
    ("Cuisine", "a kitchen", "kitchen ambience, fridge hum, light utensil clinks"),
    ("Bureau", "an office with computers", "office ambience, keyboards typing, air conditioning, quiet murmur"),
    ("Café, restaurant", "a cafe or restaurant", "busy cafe ambience, murmuring crowd, cups and plates clinking"),
    ("Bar, soirée", "a party or a bar at night", "bar ambience, crowd talking and laughing, glasses clinking"),
    ("Pluie", "rain falling", "steady rain falling on pavement and roofs"),
    ("Orage", "a storm with dark clouds and lightning", "thunderstorm, heavy rain and rolling thunder"),
    ("Neige, hiver", "snow and winter landscape", "cold winter wind, soft snow ambience"),
    ("Montagne", "mountains and valleys", "open mountain air, wind blowing over rocks, distant birds"),
    ("Désert", "a desert with sand dunes", "dry desert wind, blowing sand"),
    ("Rivière, lac", "a river, a lake or a stream", "gentle river stream flowing, water lapping on stones"),
    ("Campagne, champ", "a field in the countryside", "countryside ambience, crickets, birds, light breeze in the grass"),
    ("Nuit dehors", "outdoors at night", "night ambience, crickets chirping, calm and dark"),
    ("Foule, concert", "a large crowd of people", "large crowd ambience, cheering and murmuring"),
    ("Dans une voiture", "inside a car while driving", "car interior while driving, engine hum and road noise"),
    ("Route, autoroute", "a road with cars driving", "cars passing by on a road, traffic whooshes"),
    ("Gare, métro", "a train station or a subway", "train station ambience, echoing hall, distant announcements"),
    ("Usine, atelier", "a factory or a workshop with machines", "industrial workshop ambience, machines humming, metal clanks"),
    ("Imprimerie", "a printing press in a print shop", "printing press machine running rhythmically, paper sheets moving"),
    ("Salle de sport", "a gym with weights", "gym ambience, weights clanking, sneakers squeaking"),
    ("Magasin", "a shop or a store", "store ambience, soft murmur, footsteps on tiles"),
    ("Feu de cheminée", "a fire burning", "crackling fire, wood burning"),
    ("Sous l'eau", "underwater scene", "underwater ambience, muffled bubbles"),
    ("Grotte, lieu sombre", "a dark cave or a dark place", "dark cave ambience, water drips echoing, low air"),
    ("Espace, futuriste", "outer space or a futuristic scene", "deep space ambience, low sci-fi hum"),
    ("Studio, plateau", "a photo or film studio", "quiet studio room tone, soft electrical hum"),
    ("Port, bateau", "a harbor with boats", "harbor ambience, water against boats, ropes creaking, gulls"),
]
FX = [
    ("Pas", "a person walking", "footsteps walking on a hard floor"),
    ("Pas dehors", "a person walking outside on a path", "footsteps on gravel and dirt path"),
    ("Course", "a person running", "fast running footsteps"),
    ("Vêtements", "a person moving, clothes close up", "cloth rustling, fabric movement foley"),
    ("Porte", "a door", "door opening and closing"),
    ("Voiture qui passe", "a car on the road", "car driving past, engine passing by"),
    ("Moteur, moto", "a motorcycle", "motorcycle engine revving and driving by"),
    ("Vélo", "a bicycle", "bicycle riding, chain and wheels clicking"),
    ("Skate", "a skateboard", "skateboard rolling on concrete, wheels and a pop"),
    ("Train", "a train on the tracks", "train passing on the tracks, rumbling"),
    ("Avion", "an airplane in the sky", "airplane flying overhead"),
    ("Clavier", "hands typing on a keyboard", "typing on a computer keyboard"),
    ("Téléphone", "a smartphone in a hand", "finger tapping on a smartphone screen"),
    ("Verre, boisson", "a glass with a drink", "pouring a drink into a glass, ice clinking"),
    ("Café", "a cup of coffee", "coffee machine brewing, cup placed on a saucer"),
    ("Cuisine, poêle", "food cooking in a pan", "sizzling pan, cooking foley"),
    ("Eau qui coule", "running water from a tap", "water pouring and splashing"),
    ("Papier", "paper sheets or a book", "paper rustling, pages turning"),
    ("Machine", "a machine working", "mechanical machine whirring and clicking"),
    ("Horloge", "a clock", "clock ticking"),
    ("Chien", "a dog", "dog barking"),
    ("Chat", "a cat", "cat meowing"),
    ("Oiseaux", "birds", "birds chirping and flapping wings"),
    ("Cheval", "a horse", "horse galloping"),
    ("Vagues", "waves breaking", "waves crashing"),
    ("Vent", "wind blowing hair or trees", "strong wind gusts"),
    ("Basket", "a basketball game", "basketball bouncing on a court, sneakers squeaking"),
    ("Foot", "a soccer ball", "soccer ball kick, players running on grass"),
    ("Combat", "people fighting", "punches and body hits, fighting foley"),
    ("Applaudissements", "people clapping", "applause"),
    ("Voix au loin", "people talking together", "people talking in the background, indistinct chatter"),
    ("Feu d'artifice", "fireworks in the sky", "fireworks exploding"),
    ("Bijou, montre", "a wristwatch or jewelry close up", "metal jewelry clinking, watch ticking close up"),
    ("Spray, peinture", "spray painting", "spray can shaking and spraying"),
]
WHOOSH = "fast cinematic whoosh swoosh transition, air movement" + _CLEAN
IMPACT = "deep cinematic impact boom hit, punchy and short, sub bass" + _CLEAN
RISER = "cinematic riser building tension, rising swell" + _CLEAN
DRONE = "dark cinematic low drone atmosphere, sustained, no melody" + _CLEAN

OPTIONS = {"keep_orig": True, "transitions": True, "impacts": True, "sub": True, "drone": False, "amount": 0.7}

# pistes séparées : (clé, nom, rôle dans le Studio)
STEMS = [("orig", "Son d'origine", "beat"), ("amb", "Ambiances", "fx"), ("fx", "Bruitages", "inst"),
         ("trans", "Transitions", "drums"), ("imp", "Impacts", "drums"), ("sub", "Basses", "bass"), ("drone", "Nappe", "fx")]
# niveau de chaque piste dans le mix de départ (LUFS), réglable ensuite dans le Studio
LEVEL = {"orig": -20.0, "amb": -27.0, "fx": -24.0, "trans": -27.0, "imp": -25.0, "drone": -33.0}


# --------------------------------------------------------------------------
# Modèles (ONNX Runtime, carte graphique si possible)
# --------------------------------------------------------------------------
_M = {}
_LOCK = threading.Lock()


def _providers(cpu=False):
    import onnxruntime as ort
    avail = ort.get_available_providers()
    gpu = [] if cpu or ia._GPU_KO[0] else [x for x in ("DmlExecutionProvider", "CUDAExecutionProvider", "CoreMLExecutionProvider") if x in avail]
    return gpu + ["CPUExecutionProvider"]


def _sess(path, cpu=False):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.log_severity_level = 3
    try:
        # cette fusion casse le transformeur en demi-précision : désactivée pour tous les graphes
        return ort.InferenceSession(path, so, providers=_providers(cpu), disabled_optimizers=["SimplifiedLayerNormFusion"])
    except Exception:
        if cpu:
            raise
        return ort.InferenceSession(path, so, providers=["CPUExecutionProvider"], disabled_optimizers=["SimplifiedLayerNormFusion"])


def _pad(ids, length, pad_id):
    """Coupe ou complète une suite de jetons à `length` (le masque marque les vrais jetons)."""
    ids = list(ids)[:length]
    mask = [1] * len(ids) + [0] * (length - len(ids))
    return np.array(ids + [pad_id] * (length - len(ids)), np.int64), np.array(mask, np.int64)


class SFX:
    """Stable Audio 3 small SFX : texte → son stéréo 44,1 kHz (8 pas d'échantillonnage « ping-pong », sans guidage)."""

    def __init__(self, cpu=False):
        from tokenizers import Tokenizer
        d = os.path.dirname(ia.path_of("sfx3", "dit.onnx"))
        self.cpu = cpu
        self.cfg = json.load(open(os.path.join(d, "config.json"), encoding="utf-8"))
        self.text = _sess(os.path.join(d, "text_encoder.onnx"), cpu)
        self.dit = _sess(os.path.join(d, "dit.onnx"), cpu)
        self.dec = _sess(os.path.join(d, "decoder.onnx"), cpu)
        self.tok = Tokenizer.from_file(os.path.join(d, "tokenizer.json"))

    def device(self):
        return "processeur" if self.dit.get_providers()[0] == "CPUExecutionProvider" else "carte graphique"

    def _frames(self, seconds):
        c = self.cfg
        ds = c["downsampling_ratio"]
        n = int((seconds + c["headroom_seconds"]) * c["sample_rate"])
        align = ds * c["latent_align"]
        n = -(-n // align) * align
        return min(n, c["sample_size"]) // ds

    def _schedule(self, steps):
        c = self.cfg["schedule"]
        t = np.linspace(1.0, 0.0, steps + 1)
        logsnr = c["logsnr_end"] - t * (c["logsnr_end"] - c["anchor_logsnr"])
        out = 1.0 / (1.0 + np.exp(logsnr))
        out[0], out[-1] = 1.0, 0.0
        return out.astype(np.float32)

    def generate(self, prompt, seconds, seed=0, steps=8, stop=None):
        c = self.cfg
        rng = np.random.default_rng(seed)
        noise = lambda shape: rng.standard_normal(shape, dtype=np.float32)
        seconds = float(min(max(seconds, 0.5), c["max_seconds"] - 0.1))
        n = self._frames(seconds)
        x = noise((1, c["latent_dim"], n))
        ids, mask = _pad(self.tok.encode(prompt).ids, c["max_tokens"], c["pad_id"])
        cross, glob = self.text.run(None, {"input_ids": ids[None], "attention_mask": mask[None],
                                           "seconds": np.array([seconds], np.float32)})
        sr, ds = c["sample_rate"], c["downsampling_ratio"]
        eff = math.ceil(int(seconds * sr) / ds)
        valid = min(eff + int(c["headroom_seconds"] * sr / ds), n)
        pad = (np.arange(n) < valid)[None]
        local = np.zeros((1, c["latent_dim"] + 1, n), np.float32)
        ts = self._schedule(steps)
        for i in range(steps):
            if stop and stop():
                raise _Stop()
            t, tn = ts[i], ts[i + 1]
            v = self.dit.run(None, {"x": x, "t": np.array([t], np.float32), "cross_attn_cond": cross, "global_cond": glob,
                                    "local_add_cond": local, "padding_mask": pad})[0]
            x = ((1 - tn) * (x - t * v) + tn * noise(x.shape)).astype(np.float32)
        a = self._decode(x, noise)
        a[..., valid * ds:] = 0.0
        return np.ascontiguousarray(np.clip(a, -1, 1)[0, :, :int(seconds * sr)].T)

    def _decode(self, z, noise):
        c = self.cfg
        size, ov, ds = c["decode_chunk"], c["decode_overlap"], c["downsampling_ratio"]

        def one(w):
            b, _, n = w.shape
            return self.dec.run(None, {"latents": w.astype(np.float32), "noise_latents": noise(w.shape) * np.float32(1.0),
                                       "noise_tokens": noise((b * n, c["stride"], c["decoder_dim"]))})[0]
        total = z.shape[-1]
        if total < size:
            return one(z)
        hop = size - ov
        starts = list(range(0, total - size + 1, hop))
        if starts[-1] != total - size:
            starts.append(total - size)
        parts = [one(z[..., s:s + size]) for s in starts]
        out = np.zeros(parts[0].shape[:-1] + (total * ds,), np.float32)
        cs, half = size * ds, (ov // 2) * ds
        for i, (s, ch) in enumerate(zip(starts, parts)):
            last = i == len(starts) - 1
            o = total * ds - cs if last else s * ds
            left = 0 if i == 0 else half
            right = cs if last else cs - half
            out[..., o + left:o + right] = ch[..., left:right]
        return out


class Clip:
    """CLIP ViT-B/32 : rapproche une image de descriptions en anglais."""

    def __init__(self):
        from tokenizers import Tokenizer
        self.v = _sess(ia.path_of("clip", "clip_v.onnx"), cpu=True)     # modèle quantifié : DirectML plante dessus
        self.t = _sess(ia.path_of("clip", "clip_t.onnx"), cpu=True)
        self.tok = Tokenizer.from_file(ia.path_of("clip", "clip_tok.json"))
        self._cache = {}

    @staticmethod
    def _out(sess, outs, want):
        names = [o.name for o in sess.get_outputs()]
        return outs[names.index(want)] if want in names else outs[0]

    def images(self, rgb):
        """rgb : (n, 224, 224, 3) uint8 → vecteurs normalisés."""
        m = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
        s = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)
        out = []
        for k in range(0, len(rgb), 16):
            x = ((rgb[k:k + 16].astype(np.float32) / 255 - m) / s).transpose(0, 3, 1, 2)
            r = self.v.run(None, {self.v.get_inputs()[0].name: np.ascontiguousarray(x)})
            out.append(self._out(self.v, r, "image_embeds"))
        e = np.concatenate(out).astype(np.float32)
        return e / np.linalg.norm(e, axis=1, keepdims=True)

    def texts(self, texts):
        key = tuple(texts)
        if key not in self._cache:
            enc = [_pad(self.tok.encode("a photo of " + t).ids, 77, 49407) for t in texts]
            feeds = {"input_ids": np.stack([e[0] for e in enc])}
            if "attention_mask" in [i.name for i in self.t.get_inputs()]:
                feeds["attention_mask"] = np.stack([e[1] for e in enc])
            e = self._out(self.t, self.t.run(None, feeds), "text_embeds").astype(np.float32)
            self._cache[key] = e / np.linalg.norm(e, axis=1, keepdims=True)
        return self._cache[key]


def _model(name):
    with _LOCK:
        if name not in _M:
            _M[name] = SFX() if name == "sfx" else Clip()
        return _M[name]


def free_models():
    with _LOCK:
        _M.clear()


class _Stop(Exception):
    pass


# --------------------------------------------------------------------------
# Analyse de la vidéo
# --------------------------------------------------------------------------
def _read_frames(path, fps):
    r = subprocess.run([O.ffmpeg_exe(), "-v", "error", "-nostdin", "-i", path, "-an", "-vf",
                        f"fps={fps},scale=224:224:force_original_aspect_ratio=increase,crop=224:224",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, creationflags=O.NO_WINDOW, timeout=3600)
    x = np.frombuffer(r.stdout, np.uint8)
    n = x.size // (224 * 224 * 3)
    if n < 2:
        raise ToolError("Impossible de lire les images de cette vidéo.")
    return x[:n * 224 * 224 * 3].reshape(n, 224, 224, 3)


def _thumb(rgb):
    from PIL import Image
    import io
    b = io.BytesIO()
    Image.fromarray(rgb).save(b, "JPEG", quality=70)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def analyse(path, say=lambda p, t: None):
    inf = vinfo(path)
    dur = float(inf.get("dur") or 0)
    if dur <= 0.5:
        raise ToolError("Vidéo trop courte ou illisible.")
    if dur > 30 * 60:
        raise ToolError("30 minutes de vidéo au plus.")
    fps = 4 if dur <= 240 else 2 if dur <= 900 else 1
    say(3, "Lecture des images…")
    fr = _read_frames(path, fps)
    n = len(fr)
    say(25, "Repérage des plans et des mouvements…")
    sm = fr[:, ::4, ::4].astype(np.int32)
    q = (sm[..., 0] // 32) * 64 + (sm[..., 1] // 32) * 8 + sm[..., 2] // 32
    hist = np.stack([np.bincount(z.ravel(), minlength=512) for z in q]).astype(np.float32)
    hist /= hist.sum(axis=1, keepdims=True)
    gray = sm.mean(axis=3)
    d = np.zeros(n, np.float32)
    pix = np.zeros(n, np.float32)
    d[1:] = 0.5 * np.abs(np.diff(hist, axis=0)).sum(axis=1)
    pix[1:] = np.abs(np.diff(gray, axis=0)).mean(axis=(1, 2)) / 255
    med = np.median(d[1:]) if n > 2 else 0
    cuts, last = [], 0
    for i in range(1, n):
        lo, hi = max(1, i - 6), min(n, i + 7)
        local = np.median(d[lo:hi])
        if d[i] > max(0.32, 3.0 * local, 3.0 * med) and pix[i] > 0.05 and (i - last) / fps >= 0.8:
            cuts.append((i / fps - 0.5 / fps, float(min(1.0, d[i]))))
            last = i
    bounds = [0.0] + [c[0] for c in cuts] + [dur]
    # mouvement : pics francs, à part des coupes
    mot = pix.copy()
    for i in range(1, n):
        if any(abs(i / fps - c[0]) < 0.6 for c in cuts):
            mot[i] = 0
    mot = np.convolve(mot, np.ones(3) / 3, mode="same")
    base = np.median(mot)
    spread = np.median(np.abs(mot - base)) + 1e-4
    peaks = [i for i in range(1, n - 1) if mot[i] >= mot[i - 1] and mot[i] > mot[i + 1] and mot[i] > max(0.025, base + 3 * spread)]
    events = []
    for i in sorted(peaks, key=lambda i: -mot[i]):
        t = i / fps
        if all(abs(t - e) >= 1.2 for e in events):
            events.append(t)
    events.sort()
    say(40, "Reconnaissance de ce qu'il y a à l'image…")
    clip = _model("clip")
    ta, tf = clip.texts([a[1] for a in AMB]), clip.texts([f[1] for f in FX])
    scenes = []
    for k in range(len(bounds) - 1):
        a, b = bounds[k], bounds[k + 1]
        if b - a < 0.05:
            continue
        i0, i1 = int(a * fps), max(int(a * fps) + 1, min(n, int(b * fps)))
        idx = np.unique(np.linspace(i0, i1 - 1, min(6, i1 - i0)).astype(int))
        em = clip.images(fr[idx]).mean(axis=0)
        em /= np.linalg.norm(em)
        pa, pf = _soft(ta @ em), _soft(tf @ em)
        oa, of = np.argsort(-pa), np.argsort(-pf)
        ev = [round(e, 2) for e in events if a + 0.2 <= e < b - 0.2]
        snd = []
        for r, j in enumerate(oa[:3]):
            on = r == 0 or (r == 1 and pa[j] > 0.28)
            snd.append(_item("amb", j, float(pa[j]), on))
        for r, j in enumerate(of[:4]):
            on = r < 2 and pf[j] > (0.2 if r == 0 else 0.3) and (ev or b - a >= 3)
            snd.append(_item("fx", j, float(pf[j]), bool(on)))
        scenes.append({"i": len(scenes), "a": round(a, 2), "b": round(b, 2), "thumb": _thumb(fr[(i0 + i1 - 1) // 2]),
                       "events": ev, "sounds": snd})
        say(40 + 55 * (k + 1) / (len(bounds) - 1), f"Plan {k + 1} sur {len(bounds) - 1}…")
    has_audio = inf.get("has_audio")
    return {"dur": round(dur, 3), "scenes": scenes, "cuts": [[round(t, 2), round(s, 2)] for t, s in cuts],
            "has_audio": bool(has_audio), "options": dict(OPTIONS, keep_orig=bool(has_audio))}


def _soft(sim):
    z = np.exp((sim - sim.max()) * 100)
    return z / z.sum()


def _item(kind, j, score, on):
    lab, _, prompt = (AMB if kind == "amb" else FX)[j]
    return {"id": f"{kind}:{j}", "kind": kind, "label": lab, "prompt": prompt + _CLEAN, "score": round(score, 3), "on": bool(on), "seed": 1}


def vocabulary():
    return {"amb": [{"id": f"amb:{j}", "label": a[0], "prompt": a[2] + _CLEAN} for j, a in enumerate(AMB)],
            "fx": [{"id": f"fx:{j}", "label": f[0], "prompt": f[2] + _CLEAN} for j, f in enumerate(FX)]}


# --------------------------------------------------------------------------
# Traitement du son
# --------------------------------------------------------------------------
def _to48(x):
    """44,1 → 48 kHz (dans le domaine fréquentiel, sans repli)."""
    n = len(x)
    m = int(round(n * SR / GEN_SR))
    pad = 2048
    y = np.pad(x, ((pad, pad), (0, 0)))
    X = np.fft.rfft(y, axis=0)
    nm = int(round(len(y) * SR / GEN_SR))
    Y = np.zeros((nm // 2 + 1, x.shape[1]), complex)
    k = min(len(X), len(Y))
    Y[:k] = X[:k]
    taper = np.ones(k)
    t0 = int(k * 0.97)
    taper[t0:] = 0.5 + 0.5 * np.cos(np.pi * np.arange(k - t0) / max(1, k - t0))
    Y[:k] *= taper[:, None]
    z = np.fft.irfft(Y, nm, axis=0) * (nm / len(y))
    p = int(round(pad * SR / GEN_SR))
    return z[p:p + m].astype(np.float32)


def _env(x, sr, ms=20):
    m = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    h = max(1, int(sr * ms / 1000))
    k = len(m) // h
    return m[:k * h].reshape(k, h).max(axis=1), h


def _onset(x, sr):
    e, h = _env(x, sr, 10)
    if not len(e) or e.max() <= 0:
        return 0
    i = int(np.argmax(e > 0.3 * e.max()))
    return max(0, i * h - int(0.005 * sr))


def _peak(x, sr):
    e, h = _env(x, sr, 10)
    return int(np.argmax(e)) * h if len(e) else 0


def _fade(x, a, b):
    y = x.copy()
    n = len(y)
    a, b = min(a, n // 2), min(b, n // 2)
    if a > 0:
        y[:a] *= np.sin(np.linspace(0, np.pi / 2, a))[:, None] ** 2
    if b > 0:
        y[n - b:] *= np.cos(np.linspace(0, np.pi / 2, b))[:, None] ** 2
    return y


def _loop(x, n, xf):
    """Allonge un son en boucle, raccords en fondu à puissance constante."""
    if len(x) >= n:
        return x[:n].copy()
    xf = max(1, min(xf, len(x) // 3))
    fin = np.sin(np.linspace(0, np.pi / 2, xf))[:, None].astype(np.float32)
    fout = np.cos(np.linspace(0, np.pi / 2, xf))[:, None].astype(np.float32)
    parts, size = [x[:-xf].copy()], len(x) - xf
    tail = x[-xf:]
    while size < n:
        head = x[:xf] * fin + tail * fout
        parts += [head, x[xf:-xf]]
        size += len(x) - xf
    return np.concatenate(parts)[:n]


def _add(dst, src, at):
    if at >= len(dst) or at + len(src) <= 0:
        return
    s0 = max(0, -at)
    a = max(0, at)
    k = min(len(dst) - a, len(src) - s0)
    if k > 0:
        dst[a:a + k] += src[s0:s0 + k]


def sub_hit(sr, f0=56.0, f1=33.0, dur=1.7, seed=0):
    """Sub grave propre : sinus qui descend, attaque sans clic, légère saturation pour qu'il s'entende aussi sur un téléphone."""
    t = np.arange(int(dur * sr)) / sr
    f = f1 + (f0 - f1) * np.exp(-t * 5.0)
    ph = 2 * np.pi * np.cumsum(f) / sr
    env = (1 - np.exp(-t * 350)) * np.exp(-t * 2.4)
    y = np.sin(ph) * env
    y = np.tanh(1.6 * y) / np.tanh(1.6)          # harmoniques 2 et 3 : la basse reste audible sur les petits haut-parleurs
    y *= 0.5 * (1 + np.cos(np.pi * np.clip((t - dur + 0.15) / 0.15, 0, 1)))
    return np.stack([y, y], axis=1).astype(np.float32)


def whoosh(sr, dur=1.5, seed=0, at=0.72, bright=1.0):
    """Whoosh de transition : souffle filtré qui monte jusqu'à la coupe (à `at` de sa durée) puis retombe vite,
    en traversant l'image de gauche à droite. Calculé, donc toujours net (pas de grondement, pas de musique)."""
    rng = np.random.default_rng(1000 + seed)
    n, N, hop = int(dur * sr), 2048, 512
    frames = n // hop + 4
    f = np.fft.rfftfreq(N, 1 / sr)
    lf = np.log2(np.maximum(f, 20))
    win = np.hanning(N).astype(np.float32)
    out = np.zeros((frames * hop + N, 2), np.float32)
    tp = at * dur
    for k in range(frames):
        t = k * hop / sr
        u = min(1.0, t / tp) if t <= tp else max(0.0, 1 - (t - tp) / (dur - tp))
        c = np.log2(350) + (np.log2(4200 * bright) - np.log2(350)) * (u ** 1.6 if t <= tp else 0.55 + 0.45 * u)
        g = np.exp(-0.5 * ((lf - c) / 0.9) ** 2) + 0.18 * np.exp(-0.5 * ((lf - c - 1.6) / 1.2) ** 2)
        env = (t / tp) ** 3 if t <= tp else math.exp(-(t - tp) * 7.0)
        pan = -0.65 + 1.3 * min(1.0, t / dur)
        for ch, side in ((0, -1), (1, 1)):
            spec = g * (rng.standard_normal(len(f)) + 1j * rng.standard_normal(len(f)))
            y = np.fft.irfft(spec, N).astype(np.float32) * win
            out[k * hop:k * hop + N, ch] += y * env * math.sqrt(0.5 * (1 + side * pan))
    y = out[N // 2:N // 2 + n]
    pk = np.abs(y).max()
    return (y / pk * 0.8).astype(np.float32) if pk > 0 else y


def _clean(x, kind):
    if not np.any(x):
        return x
    curve = {"amb": S._hp(70), "fx": S._hp(60) + S._bell(250, -1.0, 1.2), "trans": S._hp(35), "imp": S._hp(28),
             "drone": S._hp(28) + S._lp(9000, 12), "orig": np.zeros_like(S.GRID)}.get(kind)
    if curve is None:
        return x
    return S.apply_eq(x, SR, curve, curve).astype(np.float32)


def _level(x, lufs):
    if not np.any(np.abs(x) > 1e-6):
        return x
    L = S.loudness(x, SR)["I"]
    if not np.isfinite(L) or L < -90:
        return x
    return (x * 10 ** ((lufs - L) / 20)).astype(np.float32)


# --------------------------------------------------------------------------
# Session : analyse → plan modifiable → création → enregistrement
# --------------------------------------------------------------------------
SESSIONS = {}


class Session:
    def __init__(self, video):
        self.id = uuid.uuid4().hex[:10]
        self.video = video
        self.dir = os.path.join(WORK, self.id)
        os.makedirs(self.dir, exist_ok=True)
        self.phase, self.pct, self.text, self.error = "analyse", 0.0, "Analyse de la vidéo…", ""
        self.plan = None
        self.cache = {}                  # (prompt, durée, graine) → son 48 kHz
        self.result = None               # {"preview": mp4, "mix": wav, "stems": {clé: wav}}
        self.saved = None
        self.device = ""
        self.cancel = False
        self.gen = 0
        threading.Thread(target=self._analyse, daemon=True).start()

    def _say(self, p, t):
        self.pct, self.text = round(p, 1), t

    def _analyse(self):
        try:
            self.plan = analyse(self.video, self._say)
            self.plan0 = json.loads(json.dumps(self.plan))      # les propositions de départ, pour « Recommencer à zéro »
            self.phase, self.text = "plan", ""
        except Exception as e:
            O.log_error(f"Sound design, analyse : {e!r}")
            self.phase, self.error = "error", str(e) if isinstance(e, ToolError) else "L'analyse de la vidéo a échoué."

    def set_plan(self, plan):
        """Le plan modifié dans l'interface (sons cochés, ajoutés, options)."""
        if self.phase == "generate" or not self.plan or not isinstance(plan, dict):
            return
        sc = {s["i"]: s for s in self.plan["scenes"]}
        for s in plan.get("scenes", []):
            if not isinstance(s, dict) or s.get("i") not in sc:
                continue
            out = []
            for it in (s.get("sounds") or [])[:12]:
                if not isinstance(it, dict):
                    continue
                prompt = re.sub(r"\s+", " ", str(it.get("prompt") or "")).strip()[:300]
                if not prompt:
                    continue
                out.append({"id": str(it.get("id") or "")[:40], "kind": "amb" if it.get("kind") == "amb" else "fx",
                            "label": str(it.get("label") or prompt)[:60], "prompt": prompt, "score": float(it.get("score") or 0),
                            "on": bool(it.get("on")), "seed": int(it.get("seed") or 1) % 100000})
            sc[s["i"]]["sounds"] = out
        o = plan.get("options") or {}
        for k, v in OPTIONS.items():
            if k in o:
                self.plan["options"][k] = float(o[k]) if isinstance(v, float) else bool(o[k])

    def reset(self):
        """Revient aux propositions de l'analyse ; le son créé est oublié (les sons déjà inventés restent en mémoire)."""
        if self.phase == "generate" or not getattr(self, "plan0", None):
            return
        self.plan = json.loads(json.dumps(self.plan0))
        self.result, self.saved, self.phase, self.error, self.text = None, None, "plan", "", ""

    def start(self):
        if self.phase in ("generate", "analyse") or not self.plan:
            return
        self.phase, self.error, self.cancel = "generate", "", False
        self.gen += 1
        threading.Thread(target=self._generate, daemon=True).start()

    def stop(self):
        self.cancel = True

    # -- création
    def _sound(self, prompt, secs, seed, step):
        key = (prompt, round(secs, 1), seed)
        if key not in self.cache:
            m = _model("sfx")
            self.device = m.device()
            self._say(*step)
            try:
                a = m.generate(prompt, secs, seed=seed, stop=lambda: self.cancel)
            except _Stop:
                raise
            except Exception as e:
                if m.device() == "processeur":
                    raise
                O.log_error(f"Sound design : carte graphique abandonnée ({e!r})"[:400])
                ia._GPU_KO[0] = True
                free_models()
                m = _model("sfx")
                self.device = m.device()
                a = m.generate(prompt, secs, seed=seed, stop=lambda: self.cancel)
            self.cache[key] = _to48(a)
        return self.cache[key]

    def _jobs(self):
        """Tous les sons à créer (prompt, durée, graine) : pour la barre de progression."""
        P, o = self.plan, self.plan["options"]
        jobs = []
        amb = {}
        for s in P["scenes"]:
            for it in s["sounds"]:
                if not it["on"]:
                    continue
                if it["kind"] == "amb":
                    k = (it["prompt"], it["seed"])
                    amb[k] = max(amb.get(k, 0), min(45.0, s["b"] - s["a"] + 1.0))
                else:
                    n = max(1, min(3, len(s["events"])))
                    for v in range(min(2, n)):
                        jobs.append((it["prompt"], 5.0, it["seed"] + v))
        jobs = [(p, max(6.0, d), sd) for (p, sd), d in amb.items()] + jobs
        cuts = [c for c in P["cuts"]]
        if o["impacts"] and cuts:
            jobs += [(IMPACT, 3.0, 21), (IMPACT, 3.0, 22)][:len(cuts)]
        if o["drone"]:
            jobs.append((DRONE, min(30.0, P["dur"] + 1), 31))
        return jobs

    def _generate(self):
        t0 = time.time()
        try:
            P, o = self.plan, self.plan["options"]
            n = int(P["dur"] * SR)
            jobs = self._jobs()
            todo = [j for j in jobs if (j[0], round(j[1], 1), j[2]) not in self.cache]
            total = sum(j[1] for j in todo) + 1e-6
            done = [0.0]

            def get(prompt, secs, seed):
                k = (prompt, round(secs, 1), seed)
                if k not in self.cache:
                    lab = next((it["label"] for s in P["scenes"] for it in s["sounds"] if it["prompt"] == prompt),
                               {WHOOSH: "Transition", IMPACT: "Impact", DRONE: "Nappe grave", RISER: "Montée"}.get(prompt, "Son"))
                    self._say(3 + 82 * done[0] / total, f"Création : {lab}…")
                    self._sound(prompt, secs, seed, (3 + 82 * done[0] / total, f"Création : {lab}…"))
                    done[0] += secs
                return self.cache[k]

            if not todo:
                self._say(85, "Placement des sons…")
            else:
                self._say(2, "Chargement de l'IA du son (la première fois, ça prend quelques secondes)…")
                _model("sfx")
            st = {k: np.zeros((n, 2), np.float32) for k, _, _ in STEMS if k != "orig"}
            fade = int(0.12 * SR)
            # ambiances : une par plan, raccordées aux coupes
            for s in P["scenes"]:
                a, b = int(s["a"] * SR), int(s["b"] * SR)
                ambs = [it for it in s["sounds"] if it["on"] and it["kind"] == "amb"]
                for r, it in enumerate(ambs):
                    need = max(6.0, min(45.0, s["b"] - s["a"] + 1.0))
                    x = get(it["prompt"], need, it["seed"])
                    seg = _loop(x, b - a + fade, int(1.5 * SR))
                    seg = _fade(seg, fade if s["a"] > 0 else int(0.6 * SR), fade if s["b"] < P["dur"] else int(1.0 * SR))
                    _add(st["amb"], seg * (10 ** (-4 / 20) if r else 1.0), a - fade // 2 if s["a"] > 0 else a)
            # bruitages : calés sur les mouvements du plan, sinon au début du plan
            for s in P["scenes"]:
                a, b = int(s["a"] * SR), int(s["b"] * SR)
                fxs = [it for it in s["sounds"] if it["on"] and it["kind"] == "fx"]
                for r, it in enumerate(fxs):
                    times = s["events"][:3] or [s["a"] + 0.25]
                    for v, t in enumerate(times):
                        x = get(it["prompt"], 5.0, it["seed"] + (v % 2))
                        on = _onset(x, SR)
                        at = int(t * SR) - on
                        seg = x[:max(0, b - at)] if at < b else x[:0]
                        if len(seg) < int(0.1 * SR):
                            continue
                        seg = _fade(seg, int(0.004 * SR), int(0.3 * SR))
                        _add(st["fx"], seg * (10 ** (-3 / 20) if r else 1.0), at)
            # transitions et impacts sur les coupes
            cuts = P["cuts"]
            last_w, last_i = -9.0, -9.0
            for k, (t, strength) in enumerate(cuts):
                if o["transitions"] and t - last_w >= 1.5:
                    dur = 1.2 + 0.6 * strength
                    x = whoosh(SR, dur, seed=k, bright=0.8 + 0.4 * strength)
                    _add(st["trans"], x * (0.5 + 0.5 * strength), int(t * SR) - _peak(x, SR))
                    last_w = t
                strong = strength >= 0.55 or len(cuts) <= 4
                if (o["impacts"] or o["sub"]) and strong and t - last_i >= 3.5:
                    if o["impacts"]:
                        x = get(IMPACT, 3.0, 21 + k % 2)
                        _add(st["imp"], _fade(x, 32, int(0.4 * SR)), int(t * SR) - _onset(x, SR))
                    if o["sub"]:
                        _add(st["sub"], sub_hit(SR, seed=k) * 0.5, int(t * SR))
                    last_i = t
            if o["drone"]:
                x = get(DRONE, min(30.0, P["dur"] + 1), 31)
                st["drone"] = _fade(_loop(x, n, int(3 * SR)), int(2 * SR), int(2 * SR))
            self._say(86, "Nettoyage et équilibre des pistes…")
            amount = float(o["amount"])
            out = {}
            for k, _, _ in STEMS:
                if k == "orig":
                    if not (o["keep_orig"] and P.get("has_audio")):
                        continue
                    try:
                        x = S._fit(S.load(self.video, SR), n)
                    except Exception:
                        continue
                else:
                    x = st[k]
                if not np.any(np.abs(x) > 1e-5):
                    continue
                x = _clean(x, k)
                if k == "sub":
                    pk = np.abs(x).max()
                    x = x * (10 ** (-8 / 20) / pk) if pk > 0 else x
                elif k in LEVEL:
                    x = _level(x, LEVEL[k] + (0 if k == "orig" else 6 * (amount - 0.7)))
                out[k] = x.astype(np.float32)
            if not out:
                raise ToolError("Aucun son à créer : coche au moins un son ou une option.")
            self._say(92, "Mix de départ et vidéo d'aperçu…")
            mix = sum(out.values())
            mix, _, _, _ = S.limiter(mix, SR, -16.0, -1.0, 6.0)
            files = {}
            for k, x in out.items():
                p = os.path.join(self.dir, f"{k}-{self.gen}.wav")
                S.save(p, x, SR, S.ENC["wav24"][1])
                files[k] = p
            pm = os.path.join(self.dir, f"mix-{self.gen}.wav")
            S.save(pm, mix, SR, S.ENC["wav24"][1])
            pv = os.path.join(self.dir, f"apercu-{self.gen}.mp4")
            _mux(self.video, pm, pv)
            self.result = {"preview": pv, "mix": pm, "stems": files, "secs": round(time.time() - t0, 1)}
            self.phase, self.text, self.pct = "done", "", 100
        except _Stop:
            self.phase, self.text = "plan", "Création arrêtée."
        except Exception as e:
            O.log_error(f"Sound design : {e!r}")
            self.phase, self.error = "plan", str(e) if isinstance(e, ToolError) else "La création du son a échoué (détails dans le journal d'erreurs)."

    # -- enregistrement à côté de la vidéo
    def save(self, video=True, stems=True):
        if not self.result:
            raise ToolError("Crée d'abord le son.")
        d = os.path.dirname(self.video)
        base = os.path.splitext(os.path.basename(self.video))[0]
        paths = []
        if video:
            ext = ".mp4"
            p = _free(os.path.join(d, f"{base} - sound design{ext}"))
            shutil.copyfile(self.result["preview"], p)
            paths.append(p)
        stem_paths = {}
        if stems:
            sd = os.path.join(d, f"{base} - sound design (pistes)")
            os.makedirs(sd, exist_ok=True)
            names = {k: lab for k, lab, _ in STEMS}
            for k, src in self.result["stems"].items():
                p = os.path.join(sd, f"{list(names).index(k) + 1:02d} {names[k]}.wav")
                shutil.copyfile(src, p)
                stem_paths[k] = p
            with open(os.path.join(sd, "LISEZMOI.txt"), "w", encoding="utf-8") as f:
                f.write(f"Pistes du sound design de « {os.path.basename(self.video)} », créées par Moby.\n{CREDIT}\n")
            paths.append(sd)
        self.saved = {"paths": paths, "stems": stem_paths}
        return self.saved

    def studio_files(self):
        """Pistes enregistrées et leur rôle dans le Studio (les enregistre d'abord si besoin)."""
        if not (self.saved and self.saved.get("stems")):
            self.save(video=False, stems=True)
        roles = {k: r for k, _, r in STEMS}
        if "orig" in self.saved["stems"]:
            try:
                roles["orig"] = "lead" if S.sounds_like_voice(self.video) else "beat"
            except Exception:
                pass
        return [(p, roles[k]) for k, p in self.saved["stems"].items()]

    def state(self):
        d = {"id": self.id, "phase": self.phase, "pct": self.pct, "text": self.text, "error": self.error, "device": self.device,
             "video": self.video, "name": os.path.basename(self.video), "credit": CREDIT}
        if self.plan:
            d["plan"] = self.plan
            d["jobs"] = len(self._jobs())
            d["todo"] = sum(1 for j in self._jobs() if (j[0], round(j[1], 1), j[2]) not in self.cache)
        if self.result:
            d["result"] = {"secs": self.result["secs"], "stems": [{"key": k, "name": lab} for k, lab, _ in STEMS if k in self.result["stems"]]}
        if self.saved:
            d["saved"] = self.saved["paths"]
        return d

    def close(self):
        self.cancel = True
        shutil.rmtree(self.dir, ignore_errors=True)


def _mux(video, wav, out):
    base = [O.ffmpeg_exe(), "-v", "error", "-y", "-nostdin", "-i", video, "-i", wav, "-map", "0:v:0", "-map", "1:a:0"]
    tail = ["-c:a", "aac", "-b:a", "320k", "-shortest", "-movflags", "+faststart", out]
    r = subprocess.run(base + ["-c:v", "copy"] + tail, capture_output=True, creationflags=O.NO_WINDOW, timeout=3600)
    if r.returncode != 0:
        r = subprocess.run(base + O.video_enc_args("h264", 0) + tail, capture_output=True, creationflags=O.NO_WINDOW, timeout=7200)
        if r.returncode != 0:
            raise ToolError("Assemblage de la vidéo impossible : " + r.stderr.decode(errors="replace")[-200:])


def _free(p):
    k, (b, e) = 2, os.path.splitext(p)
    while os.path.exists(p):
        p = f"{b} ({k}){e}"
        k += 1
    return p


def open_session(video):
    for s in list(SESSIONS.values()):
        s.close()
    SESSIONS.clear()
    s = Session(video)
    SESSIONS[s.id] = s
    return s


def get(sid):
    return SESSIONS.get(sid)


def preview_path(s):
    return s.result["preview"] if s and s.result else None


def close_all():
    for s in list(SESSIONS.values()):
        s.close()
    SESSIONS.clear()
    free_models()
