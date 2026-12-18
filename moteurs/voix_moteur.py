# -*- coding: utf-8 -*-
"""Moteur de voix de Moby : processus à part, avec son propre Python (PyTorch + VoxCPM2, licence Apache 2.0).

Moby lui parle par des lignes JSON (entrée standard) et lit ses réponses, une par ligne, préfixées de « @@ ».
    {"op": "tts", "parts": [{"text", "style", "ref", "ref_text", "seed", "out"}], "cfg", "steps"}
    {"op": "convert", "src", "ref", "out", "steps", "semitones", "auto"}
    {"op": "free"}   libère la mémoire de la carte graphique
"""
import gc
import json
import os
import sys
import time
import traceback
import warnings

warnings.filterwarnings("ignore")
os.environ.setdefault("HF_HUB_OFFLINE", "1")            # tout est déjà sur le disque : aucun accès à Internet
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
BASE = os.path.abspath(sys.argv[1])                     # dossier du moteur (modèles)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)                                           # les bavardages des bibliothèques partent dans le journal


def say(**k):
    OUT.write("@@" + json.dumps(k, ensure_ascii=False) + "\n")
    OUT.flush()


import numpy as np  # noqa: E402
import torch  # noqa: E402
import soundfile as sf  # noqa: E402

DEV = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
TTS = None
VC = None


def clean():
    gc.collect()
    if DEV == "cuda":
        torch.cuda.empty_cache()


def free(tts=True, vc=True):
    global TTS, VC
    if tts:
        TTS = None
    if vc:
        VC = None
    clean()


def tts():
    global TTS
    if TTS is None:
        free(vc=True)
        say(ev="load", what="tts")
        from voxcpm import VoxCPM
        TTS = VoxCPM.from_pretrained(os.path.join(BASE, "modeles", "voxcpm2"), load_denoiser=False, optimize=False, device=DEV)
    return TTS


def vc():
    global VC
    if VC is None:
        free(tts=True)
        say(ev="load", what="vc")
        sys.path.insert(0, os.path.join(BASE, "..", "voix_conv", "code"))
        sys.path.insert(0, HERE)
        from voix_conversion import Converter
        VC = Converter(os.path.join(BASE, "..", "voix_conv"), DEV)
    return VC


def trim(x, sr, keep=0.04):
    """Enlève les blancs du début et de la fin (les pauses sont ajoutées ensuite, à la bonne durée)."""
    hop = sr // 100
    n = len(x) // hop
    if n < 3:
        return x
    e = np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(axis=1))
    on = np.flatnonzero(e > max(0.0015, e.max() * 0.012))
    if not len(on):
        return x
    # petit claquement isolé après la fin de la phrase (défaut connu des voix IA sur les textes très courts) : on le retire
    cut = np.flatnonzero(np.diff(on) > 12)
    if len(cut) and on[-1] - on[cut[-1] + 1] < 16 and cut[-1] + 1 > 25:
        on = on[:cut[-1] + 1]
    a, b = max(0, on[0] * hop - int(keep * sr)), min(len(x), (on[-1] + 1) * hop + int(2 * keep * sr))
    x = x[a:b].copy()
    f = min(len(x) // 2, int(0.008 * sr))
    if f:
        x[:f] *= np.linspace(0, 1, f)
        x[-f:] *= np.linspace(1, 0, f)
    return x


def op_tts(r):
    m = tts()
    sr = m.tts_model.sample_rate
    for i, p in enumerate(r["parts"]):
        seed = int(p.get("seed") or 0)
        torch.manual_seed(seed)
        if DEV == "cuda":
            torch.cuda.manual_seed_all(seed)
        kw = {}
        style = (p.get("style") or "").replace("(", " ").replace(")", " ").strip()
        if p.get("ref"):
            kw["reference_wav_path"] = p["ref"]
            if p.get("ref_text") and not style:         # sans consigne de ton : on prolonge l'enregistrement, ressemblance maximale (et accent gardé)
                kw.update(prompt_wav_path=p["ref"], prompt_text=p["ref_text"])
        t = time.time()
        w = m.generate(text=(f"({style})" if style else "") + p["text"], cfg_value=float(r.get("cfg", 2.0)),
                       inference_timesteps=int(r.get("steps", 10)), **kw)
        w = trim(np.asarray(w, dtype=np.float32).squeeze(), sr)
        sf.write(p["out"], w, sr, subtype="PCM_24")
        say(ev="part", i=i, out=p["out"], dur=round(len(w) / sr, 3), took=round(time.time() - t, 2))
        clean()


def op_convert(r):
    c = vc()
    y, sr = c(r["src"], r["ref"], steps=int(r.get("steps", 30)), auto=bool(r.get("auto", True)), semitones=float(r.get("semitones", 0)),
              progress=lambda p: say(ev="progress", p=p))
    sf.write(r["out"], y, sr, subtype="PCM_24")
    say(ev="part", i=0, out=r["out"], dur=round(len(y) / sr, 3))
    clean()


say(ev="ready", dev=DEV, name=torch.cuda.get_device_name(0) if DEV == "cuda" else DEV)
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    r = {}
    try:
        r = json.loads(line)
        if r["op"] == "quit":
            break
        {"tts": op_tts, "convert": op_convert, "free": lambda q: free()}[r["op"]](r)
        say(ev="done", id=r.get("id"))
    except Exception as e:
        traceback.print_exc()
        oom = "out of memory" in str(e).lower()
        free()
        say(ev="error", id=r.get("id"), oom=oom, text=f"{type(e).__name__}: {e}"[:400])
