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


LORA = dict(enable_lm=True, enable_dit=True, enable_proj=False, r=32, alpha=32, dropout=0.0)     # même réglage à l'entraînement et à la lecture
CUR_LORA = [None]


def _safe_load():
    """Sous Windows, la lecture du modèle « en mémoire projetée » plante parfois (violation d'accès au chargement) :
    on lit le fichier d'un bloc, ce qui ne plante jamais."""
    import voxcpm.model.voxcpm2 as M
    if getattr(M, "_moby_safe", False) or not hasattr(M, "load_file"):
        return
    from safetensors import safe_open

    def load_file(path, device="cpu"):
        # tenseur par tenseur, par la lecture de safetensors elle-même (pas celle de torch, qui plante parfois sous Windows)
        out = {}
        with safe_open(path, framework="pt", device="cpu") as f:
            for k in f.keys():
                out[k] = f.get_tensor(k)
        return {k: v.to(device) for k, v in out.items()} if device != "cpu" else out
    M.load_file = load_file
    M._moby_safe = True


def _lora_cfg():
    from voxcpm.model.voxcpm2 import LoRAConfig
    return LoRAConfig(**LORA)


def tts():
    global TTS
    if TTS is None:
        free(vc=True)
        say(ev="load", what="tts")
        from voxcpm import VoxCPM
        _safe_load()
        try:        # couches d'apprentissage prêtes (vides = sans effet) : une voix apprise se charge en une seconde
            TTS = VoxCPM.from_pretrained(os.path.join(BASE, "modeles", "voxcpm2"), load_denoiser=False, optimize=False, device=DEV,
                                         lora_config=_lora_cfg())
        except TypeError:
            TTS = VoxCPM.from_pretrained(os.path.join(BASE, "modeles", "voxcpm2"), load_denoiser=False, optimize=False, device=DEV)
        CUR_LORA[0] = None
    return TTS


def use_lora(m, path):
    """Branche la voix apprise (ou la débranche) ; rien à recharger d'une réplique à l'autre."""
    if not getattr(m, "lora_enabled", False):
        return
    path = path if path and os.path.isfile(os.path.join(path, "lora_weights.safetensors")) else None
    if path != CUR_LORA[0]:
        if path:
            m.load_lora(path)
        else:
            m.unload_lora()
        CUR_LORA[0] = path
    m.set_lora_enabled(bool(path))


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
    use_lora(m, r.get("lora"))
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


def op_convert_many(r):
    """Remet la voix d'origine sur plusieurs répliques (mêmes intonations, même émotion, timbre de la voix choisie)."""
    c = vc()
    for i, it in enumerate(r["items"]):
        y, sr = c(it["src"], it.get("ref") or r["ref"], steps=int(r.get("steps", 25)), auto=bool(r.get("auto", False)), semitones=0.0)
        sf.write(it["out"], y, sr, subtype="PCM_24")
        say(ev="part", i=i, out=it["out"], dur=round(len(y) / sr, 3))
        clean()


def op_train(r):
    """Apprend une voix sur plusieurs minutes d'enregistrement (petites couches LoRA ajoutées au modèle, le reste ne bouge pas).
    Elle garde alors sa façon de parler (rythme, intonations, articulation), plus seulement son timbre."""
    global TTS
    import math
    import random
    import librosa
    from safetensors.torch import save_file
    from voxcpm.model.voxcpm2 import VoxCPM2Model
    import importlib.util
    import voxcpm
    # le module d'entraînement importe des paquets inutiles ici (argbind, datasets) : on prend seulement le fichier qui prépare les exemples
    spec = importlib.util.spec_from_file_location("voxcpm_packers", os.path.join(os.path.dirname(voxcpm.__file__), "training", "packers.py"))
    packers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packers)
    AudioFeatureProcessingPacker = packers.AudioFeatureProcessingPacker
    _safe_load()
    free(tts=True, vc=True)
    say(ev="load", what="train")
    bf = torch.bfloat16 if DEV == "cuda" else torch.float32
    old = torch.get_default_dtype()
    torch.set_default_dtype(bf)         # construit directement en demi-précision : en pleine précision il prendrait 9 Go de mémoire vive en plus
    try:
        model = VoxCPM2Model.from_local(os.path.join(BASE, "modeles", "voxcpm2"), optimize=False, training=True, device=DEV, lora_config=_lora_cfg())
    finally:
        torch.set_default_dtype(old)
    model = model.to(bf)                                    # le modèle de base en demi-précision : il tient dans 8 Go
    model.audio_vae = model.audio_vae.to(torch.float32)
    for n, p in model.named_parameters():
        if "lora_" in n:
            p.data = p.data.float()
            p.requires_grad = True
        else:
            p.requires_grad = False
    model = model.to(DEV)
    model.train()
    vae = model.audio_vae
    vae.eval()
    pk = AudioFeatureProcessingPacker(dataset_cnt=1, max_len=model.config.max_length, patch_size=model.config.patch_size,
                                      feat_dim=model.config.feat_dim, audio_vae=vae)
    sr_in = vae.sample_rate
    clips = []
    for it in r["clips"]:
        try:
            a, _ = librosa.load(it["wav"], sr=sr_in, mono=True)
            clips.append((torch.from_numpy(a).float(), it["text"]))
        except Exception:
            pass
    items = []
    keys = ("text_tokens", "text_mask", "audio_feats", "audio_mask", "loss_mask", "position_ids", "labels")
    one, zero = torch.ones(1, dtype=torch.int32, device=DEV), torch.zeros(1, dtype=torch.int32, device=DEV)
    rnd = random.Random(1234)
    with torch.no_grad():
        for i, (a, text) in enumerate(clips):           # chaque extrait passe une seule fois dans l'encodeur audio
            ids = torch.tensor(model.text_tokenizer(text), dtype=torch.int32, device=DEV).unsqueeze(0)
            au = a.to(DEV).unsqueeze(0)
            b = pk(audio_tokens=au, text_tokens=ids, task_ids=one, dataset_ids=zero, is_prompts=[False])
            items.append({k: b[k].cpu() for k in keys})
            if len(clips) > 1:      # la même phrase avec un autre extrait de la voix en référence : c'est ainsi que Moby s'en sert ensuite
                ref = clips[(i + rnd.randrange(1, len(clips))) % len(clips)][0][: sr_in * 12]
                b = pk(audio_tokens=au, text_tokens=ids, task_ids=one, dataset_ids=zero, is_prompts=[False], ref_audio_tokens=ref.to(DEV).unsqueeze(0))
                items.append({k: b[k].cpu() for k in keys})
            say(ev="progress", p=round(0.08 * (i + 1) / len(clips), 3), stage="prep")
    if not items:
        raise RuntimeError("aucun extrait utilisable")
    model.audio_vae = model.audio_vae.cpu()
    clean()
    params = [p for p in model.parameters() if p.requires_grad]
    steps, acc = int(r.get("steps", 600)), int(r.get("accum", 4))
    lr, warm = float(r.get("lr", 1e-4)), max(10, int(r.get("steps", 600)) // 20)
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.01, betas=(0.9, 0.99))
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / warm) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1.0, s / steps)))))
    order = []
    t0, avg = time.time(), None
    for s in range(steps):
        opt.zero_grad(set_to_none=True)
        tot = 0.0
        for _ in range(acc):
            if not order:
                order = list(range(len(items)))
                rnd.shuffle(order)
            b = items[order.pop()]
            with torch.autocast(device_type="cuda" if DEV == "cuda" else "cpu", dtype=bf, enabled=DEV == "cuda"):
                out = model(**{k: v.to(DEV) for k, v in b.items()}, progress=s / steps)
                loss = (out["loss/diff"] + out["loss/stop"]) / acc
            loss.backward()
            tot += float(loss.detach())
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        sched.step()
        avg = tot if avg is None else 0.95 * avg + 0.05 * tot
        if s % 5 == 0 or s == steps - 1:
            left = (time.time() - t0) / (s + 1) * (steps - s - 1)
            say(ev="progress", p=round(0.08 + 0.9 * (s + 1) / steps, 3), stage="train", loss=round(avg, 4), left=round(left))
    os.makedirs(r["out"], exist_ok=True)
    save_file({k: v.detach().float().cpu().contiguous() for k, v in model.get_lora_state_dict().items()},
              os.path.join(r["out"], "lora_weights.safetensors"))
    with open(os.path.join(r["out"], "lora_config.json"), "w", encoding="utf-8") as f:
        json.dump(dict(LORA, steps=steps, clips=len(items), loss=avg), f)
    del model, opt, items, params
    TTS = None
    clean()
    say(ev="part", i=0, out=r["out"], dur=0)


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
        {"tts": op_tts, "convert": op_convert, "convert_many": op_convert_many, "train": op_train, "free": lambda q: free()}[r["op"]](r)
        say(ev="done", id=r.get("id"))
    except Exception as e:
        traceback.print_exc()
        oom = "out of memory" in str(e).lower()
        free()
        say(ev="error", id=r.get("id"), oom=oom, text=f"{type(e).__name__}: {e}"[:400])
