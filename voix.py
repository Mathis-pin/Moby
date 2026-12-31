# -*- coding: utf-8 -*-
"""Moby — voix off IA : voix créée d'après une description, voix clonée, voix → voix, émotions écrites dans le texte.

Le calcul se fait dans un processus séparé (dossier « moteurs »), avec son propre Python : s'il plante ou manque de
mémoire, Moby continue. Tout reste sur l'ordinateur : les voix enregistrées ne partent nulle part.
"""
import os
import re
import sys
import json
import glob
import math
import time
import queue
import shutil
import random
import tempfile
import threading
import subprocess
import urllib.request

import outils as O
from outils import IS_WIN, IS_MAC, DEP_DIR, EXE, log_error, read_json, write_json, human_size
import tools as T
from tools import tool, F, ToolError, fmt_t, vinfo
import ia as IA
import son
import accent as ACC

try:
    import numpy as np
except Exception:       # pragma: no cover
    np = None

ENGINE_DIR = os.path.join(IA.IA_DIR, "voix")
CONV_DIR = os.path.join(IA.IA_DIR, "voix_conv")
VOICES_DIR = os.path.join(DEP_DIR, "mes_voix")
WORK = os.path.join(O.WORK_DIR, "voix")
SCRIPTS = os.path.join(O.RES_DIR, "moteurs")
GB = 1024 ** 3

# --------------------------------------------------------------------------
# Installation du moteur (Python + PyTorch + modèles), reprise possible après une coupure
# --------------------------------------------------------------------------
TORCH = "2.10.0"
PINS = ("Jinja2==3.1.6 MarkupSafe==3.0.4 PyYAML==6.0.5 annotated-types==0.8.0 anyio==4.16.0 brotli==1.2.1 cffi==2.1.1 certifi==2026.11.20 "
        "charset-normalizer==3.5.3 cloudpickle==3.1.3 colorama==0.4.6 cycler==0.12.1 decorator==5.3.2 dill==0.3.8 einops==0.8.2 "
        "filelock==4.6.1 fonttools==4.69.1 fsspec==2026.9.0 h11==0.16.0 hf-xet==1.8.2 httpcore2==2.18.1 httpx2==2.18.1 "
        "huggingface_hub==2.8.0 idna==3.22 joblib==1.6.0 kernels==0.19.3 kiwisolver==1.5.1 lazy-loader==0.6 librosa==1.0.1 "
        "llvmlite==0.50.0 matplotlib==3.11.2 mpmath==1.3.0 msgpack==1.2.4 munch==4.0.0 networkx==3.7 numba==0.68.1 numpy==2.5.5 "
        "packaging==26.4 pillow==13.0.0 platformdirs==4.15.1 pooch==1.9.0 pycparser==3.12 pydantic==2.14.4 pydantic_core==2.50.5 "
        "pyparsing==3.3.4 python-dateutil==4.0.0 regex==2026.12.10 requests==2.34.2 safetensors==0.8.0 scikit-learn==1.10.0 "
        "scipy==1.18.1 sentencepiece==0.2.3 setuptools==80.9.0 six==1.17.0 soundfile==0.14.0 soxr==1.2.0 sympy==1.14.0 "
        "threadpoolctl==3.8.0 tokenizers==0.23.3 tqdm==4.70.2 transformers==5.27.1 truststore==0.10.5 typing-inspection==0.4.5 "
        "typing_extensions==4.16.0 urllib3==2.8.1 voxcpm==2.0.3 wetext==0.2.1 xxhash==4.1.0").split()
HF = "https://huggingface.co/"
VOX = [("audiovae.pth", 376951122, "94b5d51e107e0507d4acc976cfdadb64edd6fd06d1f751dadbf2fd1594274bf1"),
       ("config.json", 4336, "405f0dcd92f7feba6011ed4eac5c8d4f74cba9712f07fd5cfa3063bbdd95402c"),
       ("model.safetensors", 4580080592, "f7f964cfa9da23653baec6e6f7750719977ad944ed9f95fe52fe3a620506891d"),
       ("special_tokens_map.json", 1632, "068594063e37662c02b21acf42ebb334ef6a74fb810e68a2368f88f08351de76"),
       ("tokenization_voxcpm2.py", 2895, "84489ea32b6ee0cae22ed5480cacb6df85c46624c3119be9a2021c3649a12729"),
       ("tokenizer.json", 3676772, "f8984687e4a92a3503d521396d454b7d68e9fdaab2a0288eb3536c7c1aa4bc20"),
       ("tokenizer_config.json", 5059, "e78a3ebb48a0b9437efd1823b6b726c823da89e49dd8bcc90c02419d9baa772b")]
SEED_REV = "51383efd921027683c89e5348211d93ff12ac2a8"
CONV = [(HF + "Plachta/Seed-VC/resolve/main/DiT_seed_v2_uvit_whisper_base_f0_44k_bigvgan_pruned_ft_ema.pth", "seedvc_f0_44k.pth",
         820864573, "883d19be9fe9c4bb2dce30d545cd77e5ed2b6326c7ed1c4d9a7ce8e555b163f9"),
        (HF + "lj1995/VoiceConversionWebUI/resolve/main/rmvpe.pt", "rmvpe.pt", 181184272,
         "6d62215f4306e3ca278246188607209f09af3dc77ed4232efdd069798c4ec193"),
        (HF + "funasr/campplus/resolve/main/campplus_cn_common.bin", "campplus_cn_common.bin", 28036335,
         "3388cf5fd3493c9ac9c69851d8e7a8badcfb4f3dc631020c4961371646d5ada8"),
        (HF + "nvidia/bigvgan_v2_44khz_128band_512x/resolve/main/bigvgan_generator.pt", "bigvgan_generator.pt", 489041291,
         "d9fe7ec6bd0b44ed9d66973d5012d8181c1570b01e5c72df51973e241dccd357"),
        (HF + "nvidia/bigvgan_v2_44khz_128band_512x/resolve/main/config.json", "bigvgan_config.json", 1403,
         "65b7f487bfaf15256056a75f6667ef5f640214c981922a111927873705ea4ddb"),
        (HF + "openai/whisper-small/resolve/main/model.safetensors", "whisper-small/model.safetensors", 966995080,
         "1d7734884874f1a1513ed9aa760a4f8e97aaa02fd6d93a3a85d27b2ae9ca596b"),
        (HF + "openai/whisper-small/resolve/main/config.json", "whisper-small/config.json", 1967,
         "e6a2b489da1b5aed65a8eb8d1e7466fa867ad5643a8bc138ba708bd56b2875c4"),
        (HF + "openai/whisper-small/resolve/main/preprocessor_config.json", "whisper-small/preprocessor_config.json", 184990,
         "9b5cd03a36fbb8a627c64d98a5b5b126ead95a77720723944487311f0110b666")]


def engine_python():
    hits = sorted(glob.glob(os.path.join(ENGINE_DIR, "python", "cpython-3.12.*", "python.exe" if IS_WIN else os.path.join("bin", "python3"))))
    return hits[-1] if hits else ""


def _site(py):
    return os.path.join(os.path.dirname(py), "Lib", "site-packages") if IS_WIN else \
        (glob.glob(os.path.join(os.path.dirname(os.path.dirname(py)), "lib", "python3.*", "site-packages")) or [""])[0]


def _fetch(inst, url, dest, size, sha, span, label):
    """Télécharge un gros fichier ; après une coupure, reprend là où il en était. Empreinte vérifiée à la fin."""
    if os.path.isfile(dest) and os.path.getsize(dest) == size and (size > 50e6 or O.sha256_file(dest) == sha):
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    a, b = span
    fails, last = 0, -1
    while True:
        have = os.path.getsize(part) if os.path.isfile(part) else 0
        if have > last:                     # ça avance : les coupures précédentes ne comptent plus
            fails, last = 0, have
        if have > size:
            os.remove(part)
            have = 0
        if have == size:
            break
        try:
            req = urllib.request.Request(url, headers={"User-Agent": f"{O.APP_NAME}/{O.APP_VERSION}", **({"Range": f"bytes={have}-"} if have else {})})
            with urllib.request.urlopen(req, timeout=60, context=O.ssl_ctx()) as r:
                if have and r.status != 206:
                    have = 0
                t0, d0 = time.time(), have
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        if inst.cancel:
                            raise RuntimeError("annulé")
                        chunk = r.read(1024 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        have += len(chunk)
                        dt = time.time() - t0
                        if dt > 0.6:
                            inst.speed = f"{(have - d0) / dt / 1024 ** 2:.1f} Mo/s".replace(".", ",")
                            t0, d0 = time.time(), have
                        inst.progress = a + (b - a) * have / size
                        inst.status = f"{label} ({human_size(have)} / {human_size(size)})"
            if have == size:
                break
        except RuntimeError:
            raise
        except Exception as e:
            # connexion coupée par le serveur ou la box (fréquent sur les gros fichiers) : on reprend tout seul
            fails += 1
            if fails > 8:
                raise RuntimeError(f"téléchargement interrompu ({e}). Relance : il reprendra où il en était")
            inst.status, inst.speed = f"{label} : connexion coupée, reprise dans quelques secondes…", ""
            for _ in range(min(30, 3 * fails)):
                if inst.cancel:
                    raise RuntimeError("annulé")
                time.sleep(1)
    inst.status, inst.speed = f"Vérification : {label.lower()}…", ""
    if O.sha256_file(part) != sha:
        os.remove(part)
        raise RuntimeError("un fichier téléchargé est abîmé : relance l'installation")
    os.replace(part, dest)


def _cmd(inst, cmd, span, label, env, watch="", expect=0):
    log = os.path.join(ENGINE_DIR, "installation.log")
    with open(log, "a", encoding="utf-8", errors="replace") as lf:
        with O.clean_dll_dir():
            p = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=O.NO_WINDOW, env=env)
        t0, base = time.time(), O.dir_size(watch) if watch else 0
        inst.status, inst.speed, inst.progress = label + "…", "", span[0]
        while p.poll() is None:
            time.sleep(1.5)
            if inst.cancel:
                O.kill_tree(p)
                raise RuntimeError("annulé")
            f = (O.dir_size(watch) - base) / expect if watch and expect else (time.time() - t0) / 120
            inst.progress = span[0] + (span[1] - span[0]) * max(0.0, min(0.97, f))
    if p.returncode:
        tail = " | ".join(x.strip() for x in open(log, encoding="utf-8", errors="replace").read().splitlines()[-4:] if x.strip())
        raise RuntimeError(f"{label} : échec. {tail[:260]}")


def _share_torch(dst):
    """PyTorch est déjà là avec SeedVR2 : on le partage (liens physiques, aucune place en plus) au lieu de le retélécharger."""
    src = O.bundled_python()
    if not src or not os.path.isfile(O.SEEDVR_MARK):
        return False
    a = _site(src)
    names = [d for d in os.listdir(a) if re.match(r"(torch|torchaudio|torchgen|functorch)(-[\d.]+.*)?$", d)]
    if not any(d.startswith(f"torch-{TORCH}") for d in names):
        return False
    for d in names:
        for root, _, fs in os.walk(os.path.join(a, d)):
            if "__pycache__" in root:
                continue
            t = os.path.join(dst, os.path.relpath(root, a))
            os.makedirs(t, exist_ok=True)
            for f in fs:
                q = os.path.join(t, f)
                if not os.path.exists(q):
                    try:
                        os.link(os.path.join(root, f), q)
                    except OSError:
                        shutil.copy2(os.path.join(root, f), q)
    return True


def _need_space(folder, size):
    os.makedirs(folder, exist_ok=True)
    free = shutil.disk_usage(folder).free
    need = size - O.dir_size(folder)
    if need > free:
        raise RuntimeError(f"il faut environ {human_size(need)} de libre (il reste {human_size(free)}). Tu peux ranger les modèles sur un autre "
                           "disque : Paramètres → Dossier des modèles")


def _gpu_busy():
    """Si la carte graphique est presque pleine (un jeu, ComfyUI, DaVinci… ou une autre génération en cours), le dit clairement."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return ""
    try:
        r = subprocess.run([smi, "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True,
                           timeout=8, creationflags=O.NO_WINDOW)
        used, total = (float(v) for v in r.stdout.strip().splitlines()[0].split(","))
    except Exception:
        return ""
    if total - used < 4500:
        return (f"La carte graphique est occupée par un autre programme ({(total - used) / 1024:.1f} Go libres sur {total / 1024:.0f}) : "
                "la voix IA a besoin d'environ 5 Go. Ferme le jeu, ComfyUI, DaVinci ou l'autre génération en cours, puis clique sur « Réessayer ».")
    return ""


def install_engine(inst, _tmp):
    smi = shutil.which("nvidia-smi")
    if IS_WIN and not smi:
        raise RuntimeError("la voix off IA demande une carte graphique NVIDIA")
    shared = os.path.isfile(O.SEEDVR_MARK)
    _need_space(ENGINE_DIR, (7 if shared else 12) * GB)
    mark = os.path.join(ENGINE_DIR, "installation.json")
    if os.path.isfile(mark):
        os.remove(mark)
    cache = os.path.join(ENGINE_DIR, "_cache")
    env = O.py_env(UV_CACHE_DIR=cache, UV_PYTHON_INSTALL_DIR=os.path.join(ENGINE_DIR, "python"), UV_NO_PROGRESS="1",
                   UV_PYTHON_PREFERENCE="only-managed")
    uv = os.path.join(ENGINE_DIR, "uv", "uv" + EXE)
    if not os.path.isfile(uv):
        os.makedirs(os.path.dirname(uv), exist_ok=True)
        other = os.path.join(O.SEEDVR_DIR, "uv", "uv" + EXE)
        if os.path.isfile(other):
            shutil.copy2(other, uv)
        else:
            arch = os.path.join(ENGINE_DIR, "uv_archive" + (".zip" if IS_WIN else ".tar.gz"))
            inst._get(O.UV_URL[O.PLAT], arch, (0, 2))
            inner = O.EngineInstaller._extract(arch, os.path.join(ENGINE_DIR, "_uv"))
            os.replace(os.path.join(inner, "uv" + EXE), uv)
            shutil.rmtree(os.path.join(ENGINE_DIR, "_uv"), ignore_errors=True)
            os.remove(arch)
    if not engine_python():
        try:
            _cmd(inst, [uv, "python", "install", "3.12", "--no-bin", "--no-registry"], (2, 5), "Installation de Python", env)
        except RuntimeError as e:
            # uv a bien installé Python mais n'a pas pu créer son raccourci « 3.12 » (Windows refuse la jonction
            # dans ce dossier : « point de montage non approuvé ») : le raccourci ne sert à rien ici, on continue
            if "annulé" in str(e) or not O.python_works(engine_python()):
                raise
    py = engine_python()
    if not py:
        raise RuntimeError("Python n'a pas pu être installé")
    pip = [uv, "pip", "install", "--python", py, "--break-system-packages", "--no-deps"]
    site = _site(py)
    inst.status, inst.progress = "Préparation de PyTorch…", 5.0
    if not glob.glob(os.path.join(site, f"torch-{TORCH}*")) and not _share_torch(site):
        idx = O.TORCH_INDEX.get(O.PLAT)
        _cmd(inst, pip + [f"torch=={TORCH}", f"torchaudio=={TORCH}"] + (["--index-url", idx] if idx else []), (5, 35),
             "Téléchargement de PyTorch", env, cache, 4.2 * GB)
    _cmd(inst, pip + PINS, (35, 42), "Installation des modules", env, cache, 0.9 * GB)
    total, done = sum(s for _, s, _ in VOX), 0
    for n, size, sha in VOX:
        a = 42 + 54 * done / total
        _fetch(inst, HF + "openbmb/VoxCPM2/resolve/main/" + n, os.path.join(ENGINE_DIR, "modeles", "voxcpm2", n), size, sha,
               (a, a + 54 * size / total), "Téléchargement de la voix IA")
        done += size
    inst.status, inst.progress, inst.speed = "Vérification du moteur…", 97.0, ""
    rc, out = O.py_run([py, "-c", "import torch, torchaudio, voxcpm, soundfile; print('GPU', torch.cuda.is_available() or torch.backends.mps.is_available())"], 300)
    if "GPU" not in out:
        raise RuntimeError("le moteur ne démarre pas : " + out.strip()[-200:])
    if "GPU True" not in out:
        raise RuntimeError("la carte graphique n'est pas reconnue : mets à jour le pilote NVIDIA, puis relance")
    shutil.rmtree(cache, ignore_errors=True)
    pd = os.path.join(ENGINE_DIR, "python")
    for n in os.listdir(pd):                            # raccourci à chemin absolu laissé par uv : il casserait si on déplace le dossier
        p = os.path.join(pd, n)
        if os.path.islink(p) or getattr(os.path, "isjunction", lambda x: False)(p):
            try:
                os.unlink(p)
            except OSError:
                try:
                    os.rmdir(p)
                except OSError:
                    pass
    write_json(mark, {"date": O.now_str(), "torch": TORCH, "moby": O.APP_VERSION})


def install_conv(inst, _tmp):
    _need_space(CONV_DIR, 2.8 * GB)
    mark = os.path.join(CONV_DIR, "installation.json")
    if not os.path.isfile(os.path.join(CONV_DIR, "code", "modules", "commons.py")):
        z = os.path.join(CONV_DIR, "code.zip")
        inst._get(f"https://github.com/Plachtaa/seed-vc/archive/{SEED_REV}.zip", z, (0, 3))
        inner = O.EngineInstaller._extract(z, os.path.join(CONV_DIR, "_code"))
        shutil.rmtree(os.path.join(CONV_DIR, "code"), ignore_errors=True)
        os.makedirs(os.path.join(CONV_DIR, "code"))
        for n in ("modules", "configs", "LICENSE", "README.md"):
            shutil.move(os.path.join(inner, n), os.path.join(CONV_DIR, "code", n))
        shutil.rmtree(os.path.join(CONV_DIR, "_code"), ignore_errors=True)
        os.remove(z)
    total, done = sum(c[2] for c in CONV), 0
    for url, n, size, sha in CONV:
        a = 3 + 95 * done / total
        _fetch(inst, url, os.path.join(CONV_DIR, "modeles", *n.split("/")), size, sha, (a, a + 95 * size / total), "Téléchargement")
        done += size
    write_json(mark, {"date": O.now_str(), "seedvc": SEED_REV})


_OS = ["win"] if IA.HAS_NVIDIA or not IS_WIN else ["aucun"]
IA.ASSETS["voix"] = {"label": "Voix off IA (VoxCPM2)", "size": 5000 if os.path.isfile(O.SEEDVR_MARK) else 7600, "group": "Audio",
                     "desc": "Lit un texte avec une voix décrite ou clonée, en 30 langues. Environ 10 Go une fois installé.",
                     "custom": install_engine, "inplace": True, "check": "installation.json", "os": _OS}
IA.ASSETS["voix_conv"] = {"label": "Voix → voix (Seed-VC)", "size": 2490, "group": "Audio",
                          "desc": "Remplace une voix par une autre en gardant les intonations. Utilise le moteur de voix off.",
                          "custom": install_conv, "inplace": True, "check": "installation.json", "os": _OS}
IA.NEEDS.update(voice_over=[["voix"]], voice_design=[["voix"]], voice_clone=[["voix"], IA._WH, ["whisper_turbo", "whisper_large"]],
                voice_convert=[["voix"], ["voix_conv"]])


# --------------------------------------------------------------------------
# Le moteur (processus gardé ouvert entre deux demandes, fermé après quelques minutes)
# --------------------------------------------------------------------------
class Engine:
    def __init__(self):
        self.p = None
        self.q = queue.Queue()
        self.used = 0.0
        self.busy = False
        self.lock = threading.Lock()
        self.before = lambda: None      # libère la carte graphique (dictée) avant de démarrer

    def alive(self):
        return bool(self.p and self.p.poll() is None)

    def _start(self):
        self.before()
        os.makedirs(WORK, exist_ok=True)
        log = open(os.path.join(WORK, "moteur.log"), "w", encoding="utf-8", errors="replace")
        with O.clean_dll_dir():
            self.p = subprocess.Popen([engine_python(), "-u", os.path.join(SCRIPTS, "voix_moteur.py"), ENGINE_DIR], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=log, creationflags=O.NO_WINDOW, env=O.py_env())
        O.bind_child(self.p)
        log.close()
        self.q = queue.Queue()
        threading.Thread(target=self._read, args=(self.p, self.q), daemon=True).start()

    @staticmethod
    def _read(p, q):
        for raw in p.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("@@"):
                try:
                    q.put(json.loads(line[2:]))
                except ValueError:
                    pass
        q.put({"ev": "dead"})

    def stop(self):
        p, self.p = self.p, None
        if p and p.poll() is None:
            O.kill_tree(p)

    def idle(self):
        if self.alive() and not self.busy and time.time() - self.used > 180:
            self.stop()

    def run(self, ctx, req, on=None):
        """Envoie une demande et attend la fin. on(événement) : avancement. Annulation : le moteur est arrêté."""
        with self.lock:
            self.busy = True
            try:
                for attempt in range(2):
                    if not self.alive():
                        ctx.job.status = "Démarrage du moteur de voix… (une vingtaine de secondes la première fois)"
                        self._start()
                    ctx.job.proc = self.p
                    try:
                        self.p.stdin.write((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
                        self.p.stdin.flush()
                    except OSError:
                        self.stop()
                        if attempt:
                            raise ToolError("Le moteur de voix ne répond pas.")
                        continue
                    while True:
                        try:
                            e = self.q.get(timeout=0.25)
                        except queue.Empty:
                            ctx.check()
                            continue
                        if e["ev"] == "load":
                            ctx.job.status = "Chargement de la voix IA… (15 à 30 secondes)"
                        elif e["ev"] in ("part", "progress"):
                            if on:
                                on(e)
                            ctx.check()
                        elif e["ev"] == "done":
                            return
                        elif e["ev"] == "error":
                            if e.get("oom"):
                                raise ToolError("La carte graphique n'a plus assez de mémoire : ferme les jeux, DaVinci ou ComfyUI, puis relance.")
                            raise ToolError("Le moteur de voix a échoué : " + e["text"])
                        elif e["ev"] == "dead":
                            ctx.check()
                            busy = _gpu_busy()
                            if busy:
                                raise ToolError(busy)
                            raise ToolError("Le moteur de voix s'est arrêté. " + self._tail())
            except BaseException:
                if ctx.job.cancel:
                    self.stop()
                raise
            finally:
                ctx.job.proc = None
                self.used = time.time()
                self.busy = False

    @staticmethod
    def _tail():
        try:
            t = open(os.path.join(WORK, "moteur.log"), encoding="utf-8", errors="replace").read().strip().splitlines()
            return t[-1][:200] if t else ""
        except OSError:
            return ""


ENGINE = Engine()


# --------------------------------------------------------------------------
# Consignes de voix et d'émotion : écrites en français, données en anglais au modèle (il les suit nettement mieux)
# --------------------------------------------------------------------------
EMOTIONS = [("neutre", ""), ("sérieux", "serious, solemn, composed"), ("joyeux", "very cheerful, joyful, smiling"),
            ("triste", "very sad, on the verge of tears, slow"), ("en colère", "furious, very angry, shouting"),
            ("excité", "extremely excited, high energy, fast"), ("calme", "calm, soothing, soft, slow"),
            ("chuchoté", "whispering very softly, breathy"), ("inquiet", "worried, tense, hesitant"), ("surpris", "astonished, surprised"),
            ("tendre", "tender, warm, intimate"), ("ironique", "ironic, sarcastic, dry humor"),
            ("bande-annonce", "epic movie trailer narrator, intense, dramatic, powerful"), ("publicité", "dynamic commercial voice, bright, convincing"),
            ("documentaire", "documentary narrator, calm, captivating, measured"), ("lent", "very slow pace"), ("rapide", "fast pace")]
SOUNDS = [("rire", "[laughing]"), ("soupir", "[sigh]"), ("euh", "[Uhm]"), ("chut", "[Shh]")]
_EMO = {k: v for k, v in EMOTIONS}
_ALIAS = {"serieux": "sérieux", "sérieuse": "sérieux", "serieuse": "sérieux", "joyeuse": "joyeux", "content": "joyeux", "colère": "en colère",
          "colere": "en colère", "en colere": "en colère", "excite": "excité", "excitée": "excité", "chuchote": "chuchoté", "murmure": "chuchoté",
          "inquiète": "inquiet", "inquiete": "inquiet", "surprise": "surpris", "normal": "neutre", "pub": "publicité", "calmement": "calme",
          "lentement": "lent", "rapidement": "rapide", "tristement": "triste"}
_SND = {k: v for k, v in SOUNDS} | {"rires": "[laughing]", "rit": "[laughing]", "soupire": "[sigh]", "hum": "[Uhm]"}

TRAITS = {
    "sexe": [["", "Peu importe"], ["homme", "Homme", "man"], ["femme", "Femme", "woman"], ["garcon", "Garçon", "young boy"], ["fille", "Fille", "young girl"]],
    "age": [["", "Peu importe"], ["jeune", "Jeune (20 ans)", "in the early twenties"], ["adulte", "Adulte (35 ans)", "in the mid thirties"],
            ["mur", "Mûr (50 ans)", "in the fifties"], ["age", "Âgé (70 ans)", "elderly, in the seventies"]],
    "hauteur": [["", "Peu importe"], ["tres_grave", "Très grave", "very deep, low-pitched bass voice"], ["grave", "Grave", "deep, low-pitched voice"],
                ["moyen", "Médium", "medium-pitched voice"], ["aigu", "Aiguë", "high-pitched voice"]],
    "timbre": [["", "Peu importe"], ["chaud", "Chaud", "warm, rich timbre"], ["doux", "Doux", "soft, gentle timbre"], ["rauque", "Rauque", "raspy, gravelly timbre"],
               ["clair", "Clair", "clear, bright timbre"], ["souffle", "Soufflé", "breathy timbre"], ["radio", "Voix de radio", "magnetic broadcaster voice"]],
    "accent": [["", "Aucun"], ["fr", "Français", "native French accent"], ["de", "Allemand", "strong German accent"], ["en", "Anglais", "strong British accent"],
               ["us", "Américain", "strong American accent"], ["it", "Italien", "strong Italian accent"], ["es", "Espagnol", "strong Spanish accent"],
               ["ru", "Russe", "strong Russian accent"], ["qc", "Québécois", "strong Quebec French accent"], ["jp", "Japonais", "strong Japanese accent"],
               ["ar", "Arabe", "strong Arabic accent"], ["af", "Ouest-africain", "West African French accent"]],
    "debit": [["", "Normal"], ["pose", "Posé", "calm, measured pace"], ["lent", "Lent", "slow pace"], ["vif", "Vif", "lively, fast pace"]],
}
_GLOSS = [(r"(d'une )?cinquantaine d'années", "in the fifties"), (r"(d'une )?quarantaine d'années", "in the forties"), (r"(d'une )?trentaine d'années", "in the thirties"),
          (r"(d'une )?soixantaine d'années", "in the sixties"), (r"(de |d'environ )?(\d\d) ans", r"\2 years old"), (r"jeune homme", "young man"), (r"jeune femme", "young woman"),
          (r"vieil homme|vieux monsieur", "old man"), (r"vieille (femme|dame)", "old woman"), (r"hommes?|monsieur|masculine?", "man"), (r"femmes?|dame|féminine?", "woman"),
          (r"grave,? mais pas trop|pas trop grave", "moderately deep, not too low"), (r"très grave", "very deep"), (r"voix grave|grave", "deep, low-pitched voice"),
          (r"aigu[eë]?|aiguë", "high-pitched"), (r"accent allemand", "German accent"), (r"accent anglais", "British accent"), (r"accent américain", "American accent"),
          (r"accent italien", "Italian accent"), (r"accent espagnol", "Spanish accent"), (r"accent russe", "Russian accent"), (r"accent québécois", "Quebec French accent"),
          (r"accent du sud|accent du midi|accent marseillais", "southern French accent"), (r"accent japonais", "Japanese accent"), (r"fort|prononcé|marqué", "strong"),
          (r"léger|légère", "slight"), (r"posée?", "calm and composed"), (r"calme", "calm"), (r"douce?x?", "soft, gentle"), (r"chaude?|chaleureu(?:x|se)", "warm"),
          (r"rauque|éraillée?", "raspy"), (r"claire?", "clear"), (r"dynamique", "dynamic"), (r"souriante?", "smiling"), (r"fatiguée?", "tired"),
          (r"rapide|vite", "fast"), (r"lente?|lentement", "slow"), (r"voix de radio|animateur radio", "radio host voice"), (r"documentaire", "documentary narrator"),
          (r"mystérieu(?:x|se)", "mysterious"), (r"inquiétante?", "unsettling, creepy"), (r"sérieu(?:x|se)", "serious"), (r"enfant", "child")]
_STOP = set("peu une un de du des la le les l d et avec voix très assez plutôt qui a parle parlant ton d'un d'une au aux en mais pas trop".split())


def to_english(text):
    """Consigne libre → anglais : petit lexique de la voix d'abord, puis le traducteur de Moby s'il est installé."""
    s = " ".join(str(text or "").replace("(", " ").replace(")", " ").split())[:400]
    if not s:
        return ""
    low, rest, out = s.lower(), s.lower(), []
    for rx, en in _GLOSS:
        m = re.search(rf"(?<!\w)(?:{rx})(?!\w)", rest)
        if m:
            out.append((m.start(), m.expand(en) if "\\" in en else en))
            rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
    left = [w for w in re.findall(r"[\wà-ÿ'-]+", rest) if w not in _STOP and len(w) > 2]
    known = ", ".join(x for _, x in sorted(out))
    if not left or re.search(r"\b(the|with|voice|speaking)\b", low):
        return known if known and not re.search(r"\b(the|with|voice|speaking)\b", low) else s
    key = next((k for k in ("nllb", "nllb_big") if IA.asset_ok(k)), "")
    if key:
        try:
            import ctranslate2
            import sentencepiece as spm
            d = os.path.dirname(IA.path_of(key))
            tr = ctranslate2.Translator(d, device="cpu", compute_type="int8")        # processeur : la carte est prise par la voix
            sp = spm.SentencePieceProcessor(model_file=os.path.join(d, "sentencepiece.bpe.model"))
            r = tr.translate_batch([["fra_Latn"] + sp.encode(s, out_type=str) + ["</s>"]], target_prefix=[["eng_Latn"]], beam_size=4)
            en = sp.decode([t for t in r[0].hypotheses[0] if t != "eng_Latn"]).strip()
            return f"{known}, {en}" if known else en
        except Exception as e:
            log_error(f"traduction de la consigne: {e}")
    return f"{known}, {s}" if known else s


def describe(o):
    """Réglages + texte libre → description anglaise d'une voix."""
    bits = []
    for k in ("sexe", "age", "accent", "hauteur", "timbre", "debit"):
        hit = next((x for x in TRAITS[k] if x[0] == o.get(k) and len(x) > 2), None)
        if hit:
            bits.append(hit[2])
    free = to_english(o.get("desc"))
    return ", ".join(x for x in bits + [free] if x)


# --------------------------------------------------------------------------
# Texte → répliques
# --------------------------------------------------------------------------
_TAG = re.compile(r"\[([^\[\]\n]{1,80})\]")


def parse(text, base=""):
    """Texte balisé → [{text, style, emo, pause}]. « [joyeux] » change le ton jusqu'au prochain ton ; « [pause 2s] » ajoute un blanc ;
    « [rire] », « [soupir] » font ce bruit à cet endroit."""
    out = []
    emo, style = "", base
    first_pause = 0.0

    def push(chunk, para):
        nonlocal first_pause
        for sent in _sentences(chunk):
            if re.search(r"\w", _TAG.sub("", sent)) or "[" in sent:
                out.append({"text": sent, "style": style, "emo": emo, "pause": first_pause})
                first_pause = 0.0
        if para and out:
            out[-1]["para"] = True
    for para in re.split(r"\n\s*\n|\n", text.replace("\r", "")):
        buf = ""
        pos = 0
        for m in _TAG.finditer(para):
            buf += para[pos:m.start()]
            pos = m.end()
            w = " ".join(m.group(1).lower().split())
            w = _ALIAS.get(w, w)
            p = re.fullmatch(r"(?:pause|silence|blanc)\s*(?:de\s*)?([\d.,]+)?\s*(ms|s|sec|secondes?)?", w)
            if w in _SND:
                buf += " " + _SND[w] + " "
                continue
            push(buf, False)
            buf = ""
            if p:
                v = float((p.group(1) or "0.8").replace(",", ".")) / (1000 if p.group(2) == "ms" else 1)
                first_pause += max(0.0, min(30.0, v))
            elif w in _EMO:
                emo, style = ("" if w == "neutre" else w), ", ".join(x for x in (_EMO[w], base) if x)
            else:
                emo = re.sub(r"^ton\s*:?\s*", "", m.group(1).strip(), flags=re.I)
                style = ", ".join(x for x in (to_english(emo), base) if x)
        push(buf + para[pos:], True)
    if first_pause and out:
        out[-1]["after"] = first_pause
    return out


def _sentences(t, most=230):
    """Phrases regroupées par petits paquets : assez longs pour une intonation naturelle, assez courts pour être refaits."""
    t = " ".join(t.split())
    if not t:
        return []
    parts = re.findall(r".+?(?:[.!?…]+[»\"”)]*(?=\s|$)|$)", t)
    out = []
    for p in (x.strip() for x in parts):
        if not p:
            continue
        while len(p) > most:                            # phrase interminable : coupée sur une virgule ou un espace
            cut = max(p.rfind(c, 60, most) for c in (", ", " ; ", " : ", " – "))
            cut = cut + 1 if cut > 60 else p.rfind(" ", 60, most)
            cut = cut if cut > 0 else most
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if out and len(out[-1]) + len(p) < 110 and len(p) < 60:
            out[-1] += " " + p
        else:
            out.append(p)
    return out


_UNITS = "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split()
_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}


def number_fr(n):
    """Nombre entier en toutes lettres."""
    n = int(n)
    if n < 0:
        return "moins " + number_fr(-n)
    if n < 17:
        return _UNITS[n]
    if n < 20:
        return "dix-" + _UNITS[n - 10]
    if n < 70:
        d, u = divmod(n, 10)
        return _TENS[d] + ("" if not u else " et un" if u == 1 else "-" + _UNITS[u])
    if n < 80:
        return "soixante et onze" if n == 71 else "soixante-" + number_fr(n - 60)
    if n < 100:
        return "quatre-vingts" if n == 80 else "quatre-vingt-" + number_fr(n - 80)
    for size, name in ((10 ** 9, "milliard"), (10 ** 6, "million")):
        if n >= size:
            q, r = divmod(n, size)
            return f"{number_fr(q)} {name}{'s' if q > 1 else ''}" + (f" {number_fr(r)}" if r else "")
    if n >= 1000:
        q, r = divmod(n, 1000)
        return ("mille" if q == 1 else number_fr(q).replace("vingts", "vingt") + " mille") + (f" {number_fr(r)}" if r else "")
    q, r = divmod(n, 100)
    return ("cent" if q == 1 else _UNITS[q] + " cent" + ("s" if not r else "")) + (f" {number_fr(r)}" if r else "")


def spoken_fr(t):
    """Écrit comme on le dit : prix, heures, pourcentages, unités, numéros. Évite que l'IA bute sur les chiffres."""
    t = t.replace("\u202f", " ").replace("\u00a0", " ")
    t = re.sub(r"(?<=\d) (?=\d{3}\b)", "", t)
    num = lambda s: number_fr(int(s)) if len(s) < 13 else " ".join(_UNITS[int(c)] for c in s)

    def dec(a, b):
        z = len(b) - len(b.lstrip("0"))
        return num(a) + " virgule " + " ".join(["zéro"] * z + ([num(b.lstrip("0"))] if b.lstrip("0") else []))
    phone = lambda m: ", ".join(("zéro " + _UNITS[int(x)] if x[0] == "0" and x != "00" else "zéro zéro" if x == "00" else num(x)) for x in re.findall(r"\d\d", m.group(0)))
    t = re.sub(r"(?<!\d)0\d(?:[ .]?\d\d){4}(?!\d)", phone, t)
    hour = lambda h: "une heure" if int(h) == 1 else f"{num(h)} heures"
    t = re.sub(r"\b(\d{1,2}) ?h ?(\d{2})\b", lambda m: hour(m.group(1)) + ("" if m.group(2) == "00" else " " + num(m.group(2))), t)
    t = re.sub(r"\b(\d{1,2}) ?h\b", lambda m: hour(m.group(1)), t)
    t = re.sub(r"(\d+)[,.](\d{2}) ?(?:€|euros?)", lambda m: f"{num(m.group(1))} euro{'s' if int(m.group(1)) > 1 else ''}" +
               (f" {num(m.group(2))}" if m.group(2) != "00" else ""), t)
    units = [("€", "euro", 1), (r"\$", "dollar", 1), ("%", "pour cent", 0), ("km/h", "kilomètre-heure", 0), ("km", "kilomètre", 1), ("cm", "centimètre", 1),
             ("mm", "millimètre", 1), ("kg", "kilo", 1), ("g", "gramme", 1), ("m²", "mètre carré", 0), ("m", "mètre", 1), ("Go", "giga", 0), ("Mo", "méga", 0),
             ("min", "minute", 1), ("°C", "degré", 1), ("°", "degré", 1)]
    for u, w, plural in units:
        end = r"(?![\w²/])" if re.match(r"\w", u) else ""
        t = re.sub(rf"(\d+)(?:[,.](\d+))? ?{u}{end}", lambda m: (dec(m.group(1), m.group(2)) if m.group(2) else num(m.group(1))) + " " + w +
                   ("s" if plural and int(m.group(1)) > 1 else ""), t)
    t = re.sub(r"\b1er\b", "premier", t)
    t = re.sub(r"\b1(?:re|ère)\b", "première", t)
    t = re.sub(r"\bn°\s*", "numéro ", t, flags=re.I)
    t = re.sub(r"\b(\d+)[,.](\d+)\b", lambda m: dec(m.group(1), m.group(2)), t)
    t = re.sub(r"\d+", lambda m: num(m.group(0)), t)
    return re.sub(r"\s*&\s*", " et ", t)


def looks_french(t):
    w = re.findall(r"[a-zà-ÿœ']+", t.lower())
    hit = sum(x in {"le", "la", "les", "de", "des", "du", "un", "une", "et", "est", "que", "qui", "dans", "pour", "pas", "je", "tu", "il", "nous", "vous",
                    "ce", "ça", "sur", "avec", "au", "en", "à", "ne", "se", "son", "mon", "ton", "plus"} for x in w)
    return bool(re.search(r"[éèêàçùœ]", t.lower())) or hit >= max(1, len(w) * 0.15)


# --------------------------------------------------------------------------
# Mes voix
# --------------------------------------------------------------------------
def voices():
    out = []
    try:
        ids = os.listdir(VOICES_DIR)
    except OSError:
        return out
    for i in ids:
        d = read_json(os.path.join(VOICES_DIR, i, "voix.json"), None)
        if isinstance(d, dict) and os.path.isfile(os.path.join(VOICES_DIR, i, "voix.wav")):
            out.append({"id": i, "name": d.get("name") or "Voix", "kind": d.get("kind") or "design", "desc": d.get("desc") or "",
                        "created": d.get("created") or 0, "text": d.get("text") or "", "info": d.get("info") or "", "accent": bool(d.get("accent")),
                        # anciennes voix : l'accent se retrouve dans la description
                        "accent_code": d.get("accent_code") or ACC.code_of(d.get("desc") or "", loose=bool(d.get("accent"))),
                        "accent_force": d.get("accent_force") or "fort",
                        "learned": os.path.isfile(os.path.join(VOICES_DIR, i, LEARNED, "lora_weights.safetensors")),
                        "learn_secs": float((d.get("learn") or {}).get("secs") or 0), "source_secs": float(d.get("source_secs") or 0)})
    return sorted(out, key=lambda v: -v["created"])


def voice(vid):
    v = next((x for x in voices() if x["id"] == vid), None)
    if not v:
        raise ToolError("Choisis d'abord une voix (ou crées-en une dans « Mes voix »).")
    v["wav"] = os.path.join(VOICES_DIR, vid, "voix.wav")
    d = read_json(os.path.join(VOICES_DIR, vid, "voix.json"), {}) or {}
    v["moods"] = {k: {"wav": os.path.join(VOICES_DIR, vid, f"voix_{k}.wav"), "text": t} for k, t in (d.get("moods") or {}).items()
                  if os.path.isfile(os.path.join(VOICES_DIR, vid, f"voix_{k}.wav"))}
    v["lora"] = os.path.join(VOICES_DIR, vid, LEARNED) if v.get("learned") else ""
    return v


MOOD = {"fort": ("en colère", "excité", "joyeux", "bande-annonce", "publicité", "surpris", "rapide"),
        "doux": ("chuchoté", "calme", "tendre", "triste", "lent", "inquiet")}


def ref_for(v, style):
    """Le passage de ta voix qui ressemble le plus à l'émotion demandée (fort, doux ou posé)."""
    key = next((k for k, e in EMOTIONS if e and e == style), "")
    for m, keys in MOOD.items():
        if key in keys and m in (v.get("moods") or {}):
            return v["moods"][m]["wav"], v["moods"][m]["text"]
    return v["wav"], v["text"]


def voice_path(vid):
    return os.path.join(VOICES_DIR, re.sub(r"[^a-z0-9]", "", str(vid))[:20], "voix.wav")


LEARNED = "apprise"         # dossier de la voix apprise (couches LoRA)


def save_voice(wav, name, kind, desc="", text="", info="", preview="", accent="", moods=None, force="fort", source=""):
    """wav : l'enregistrement que le modèle prolonge (pour un accent : la voix dans sa langue) ; preview : ce que tu entends dans la liste."""
    vid = format(int(time.time() * 1000), "x")
    d = os.path.join(VOICES_DIR, vid)
    os.makedirs(d, exist_ok=True)
    shutil.copyfile(wav, os.path.join(d, "voix.wav"))
    if preview and os.path.isfile(preview):
        shutil.copyfile(preview, os.path.join(d, "apercu.wav"))
    name = " ".join(str(name or "").split())[:40] or ("Ma voix" if kind == "clone" else "Nouvelle voix")
    kept = {}
    for k, m in (moods or {}).items():
        shutil.copyfile(m["wav"], os.path.join(d, f"voix_{k}.wav"))
        kept[k] = m["text"][:2000]
    secs = 0.0
    if source and os.path.isfile(source):     # tout l'enregistrement est gardé : la voix pourra l'apprendre
        os.makedirs(os.path.join(d, "sources"), exist_ok=True)
        shutil.copyfile(source, os.path.join(d, "sources", "0.wav"))
        secs = speech_secs(_read(source))
    write_json(os.path.join(d, "voix.json"), {"name": name, "kind": kind, "desc": desc[:400], "text": text[:2000], "info": info, "created": time.time(),
                                             "accent": bool(preview), "accent_code": accent if ACC.supported(accent) else "", "moods": kept,
                                             "accent_force": force, "source_secs": round(secs, 1)})
    return vid


def preview_path(vid):
    p = voice_path(vid)
    q = os.path.join(os.path.dirname(p), "apercu.wav")
    return q if os.path.isfile(q) else p


def rename_voice(vid, name):
    p = os.path.join(os.path.dirname(voice_path(vid)), "voix.json")
    d = read_json(p, None)
    name = " ".join(str(name or "").split())[:40]
    if not isinstance(d, dict) or not name:
        return False
    d["name"] = name
    write_json(p, d)
    return True


def delete_voice(vid):
    d = os.path.dirname(voice_path(vid))
    if os.path.normpath(os.path.dirname(d)) != os.path.normpath(VOICES_DIR) or not os.path.isfile(os.path.join(d, "voix.json")):
        return False
    shutil.rmtree(d, ignore_errors=True)
    return True


def whisper_text(ctx, wav, lang="auto"):
    """Ce qui est dit dans un court extrait (sert au clonage et à la relecture)."""
    import dictee as DIC
    if DIC.supported() and not DIC.ENGINE.missing():    # moteur de la dictée : chargé une seule fois pour toutes les répliques
        try:
            x = son.load(wav, 16000).mean(axis=1)
            t = DIC.ENGINE.transcribe(DIC.wav_bytes(np.clip(x * 32767, -32768, 32767).astype(np.int16), 16000), lang, "")
            ctx.check()
            return " ".join(t.split())
        except (RuntimeError, OSError) as e:
            log_error(f"relecture: {e}")
    model = "whisper_turbo" if IA.asset_ok("whisper_turbo") else "whisper_large"
    exe = IA.path_of(IA.whisper_key())
    tmp = tempfile.mkdtemp(prefix="moby_")
    try:
        w16 = os.path.join(tmp, "a.wav")
        ctx.ffmpeg(["-i", wav, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", w16], 0)
        rc, _ = ctx.proc([exe, "-m", IA.path_of(model), "-f", w16, "-l", lang, "-nt", "-np", "-oj", "-of", os.path.join(tmp, "a")], cwd=os.path.dirname(exe))
        d = json.load(open(os.path.join(tmp, "a.json"), encoding="utf-8", errors="replace"))
        return " ".join((s.get("text") or "").strip() for s in d.get("transcription", [])).strip()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------
# Créer une voix d'après une description : trois propositions à écouter
# --------------------------------------------------------------------------
SAMPLE = ("Bonjour, je suis ravi de faire ta connaissance. Installe-toi, prends ton temps, et laisse-moi te raconter une histoire. "
          "Tu verras, elle est un peu étrange, mais elle finit plutôt bien !")


@tool("voice_design", "Nouvelle voix", "audio", "Crée une voix à partir d'une description.", accept=("any",), kind="custom", per_file=False, multi=False,
      fields=[F(k, k, "seg", "", options=[x[:2] for x in v]) for k, v in TRAITS.items()] +
             [F("accent_force", "Force de l'accent", "seg", "fort", options=[["fort", "Marqué"], ["leger", "Léger"]])] +
             [F("desc", "Description", "textarea", ""), F("sample", "Phrase d'essai", "textarea", SAMPLE)])
def t_voice_design(ctx, files, o):
    IA.need("voix")
    en = describe(o)
    if not en:
        raise ToolError("Décris la voix : homme ou femme, âge, accent, grave ou aiguë… ou écris-le avec tes mots.")
    d = _project()
    text = " ".join((o["sample"] or SAMPLE).split())[:400]
    said = spoken_fr(text) if looks_french(text) else text
    # l'accent choisi avec les boutons, sinon celui écrit dans la description (« accent espagnol », « un Russe »…)
    code = o.get("accent") or ACC.code_of(o.get("desc") or "", loose=True)
    if code and not o.get("accent"):
        o = dict(o, accent=code)
        en = describe(o)
    strong = o.get("accent_force", "fort") != "leger"
    native = NATIVE.get(code)
    seeds = [random.randrange(1, 10 ** 6) for _ in range(3)]
    takes = {"desc": _desc_fr(o), "text": said, "en": en, "accent": code if ACC.supported(code) else "",
             "accent_force": "fort" if strong else "leger"}
    if native:
        # un accent étranger : la voix parle d'abord sa langue (elle prend sa voix et sa façon de parler), puis elle lit le français
        # ÉCRIT COMME LE PRONONCE QUELQU'UN DE CETTE LANGUE (« je m'appelle » → « ye mapel ») : c'est ce qui donne vraiment l'accent
        lang, sentence = native
        base = describe(dict(o, accent=""))
        style = ", ".join(x for x in (base, f"native {lang} speaker, speaking {lang}") if x)
        refs = [{"text": sentence, "style": style, "seed": s, "out": os.path.join(d, f"natif_{i}.wav")} for i, s in enumerate(seeds)]
        heard = ACC.respell(said, code) if strong else said      # léger : la voix prolonge sa langue, sans texte réécrit
        parts = [{"text": heard, "ref": r["out"], "ref_text": sentence, "seed": s, "out": os.path.join(d, f"essai_{i}.wav")}
                 for i, (r, s) in enumerate(zip(refs, seeds))]
        msg = ["La voix apprend sa langue…"] * 3 + [f"Proposition {k} sur 3…" for k in (1, 2, 3)]

        def on(e):
            if e["ev"] == "part":
                k = e["i"] + 1 + (3 if e.get("second") else 0)
                ctx.step(8 + 88 * k / 6, msg[min(5, k)] if k < 6 else "Presque fini…")
        ctx.step(5, "La voix apprend sa langue…")
        ENGINE.run(ctx, {"op": "tts", "parts": refs, "cfg": 2.0, "steps": 30}, on)
        ENGINE.run(ctx, {"op": "tts", "parts": parts, "cfg": 2.0, "steps": 30}, lambda e: on(dict(e, second=True)))
        takes.update(refs=[r["out"] for r in refs], ref_text=sentence)
    else:
        heard = ACC.respell(said, code) if code == "qc" and strong else said
        parts = [{"text": heard, "style": en, "seed": s, "out": os.path.join(d, f"essai_{i}.wav")} for i, s in enumerate(seeds)]

        def on(e):
            if e["ev"] == "part":
                ctx.step(10 + 88 * (e["i"] + 1) / 3, f"Proposition {min(3, e['i'] + 2)} sur 3…" if e["i"] < 2 else "Presque fini…")
        ctx.step(5, "Préparation…")
        ENGINE.run(ctx, {"op": "tts", "parts": parts, "cfg": 2.0, "steps": 30}, on)
    for p in parts:
        try:
            _write(p["out"], finish(_read(p["out"]), -20)[:, 0])
        except Exception as e:
            log_error(f"finition voix: {e!r}")
            _level(p["out"], -20)
    takes["paths"] = [p["out"] for p in parts]
    ctx.job.report["takes"] = takes
    ctx.say("Trois propositions à écouter. Garde celle qui te plaît, ou relance pour en avoir d'autres.")


# accents étrangers : phrase dite d'abord dans la langue (la méthode qui garde vraiment l'accent)
NATIVE = {
    "de": ("German", "Guten Tag, ich freue mich sehr, Sie kennenzulernen. Setzen Sie sich, nehmen Sie sich Zeit, und lassen Sie mich Ihnen eine Geschichte erzählen."),
    "en": ("British English", "Hello, it's a real pleasure to meet you. Have a seat, take your time, and let me tell you a story that's a little bit strange."),
    "us": ("American English", "Hey, it's really great to meet you. Have a seat, take your time, and let me tell you a story that's a little bit strange."),
    "it": ("Italian", "Buongiorno, è un vero piacere conoscerla. Si sieda, si prenda il suo tempo, e mi lasci raccontare una storia un po' strana."),
    "es": ("Spanish", "Buenos días, es un verdadero placer conocerle. Siéntese, tómese su tiempo, y déjeme contarle una historia un poco extraña."),
    "ru": ("Russian", "Добрый день, очень приятно с вами познакомиться. Присаживайтесь, не торопитесь, и позвольте мне рассказать вам одну странную историю."),
    "jp": ("Japanese", "こんにちは、お会いできてとても嬉しいです。どうぞお座りください。少し不思議なお話をさせてください。"),
    "ar": ("Arabic", "مرحبا، يسعدني جدا أن أتعرف عليك. تفضل بالجلوس، وخذ وقتك، ودعني أحكي لك قصة غريبة بعض الشيء."),
}


def _desc_fr(o):
    bits = [next((x[1] for x in TRAITS[k] if x[0] == o.get(k) and x[0]), "") for k in ("sexe", "age", "hauteur", "timbre", "debit")]
    acc = next((x[1].lower() for x in TRAITS["accent"] if x[0] == o.get("accent") and x[0]), "")
    return " · ".join(x for x in bits + ([f"accent {acc}"] if acc else []) + [" ".join(str(o.get("desc") or "").split())] if x)


def _project():
    """Dossier de travail d'une génération ; les plus anciens sont effacés."""
    os.makedirs(WORK, exist_ok=True)
    ds = sorted((os.path.join(WORK, x) for x in os.listdir(WORK) if os.path.isdir(os.path.join(WORK, x))), key=os.path.getmtime, reverse=True)
    for x in ds[12:]:
        shutil.rmtree(x, ignore_errors=True)
    d = os.path.join(WORK, format(int(time.time() * 1000), "x"))
    os.makedirs(d)
    return d


def _read(path):
    x = son.load(path, 48000)
    return x[:, :1]


def _write(path, x, args=("-c:a", "pcm_s24le"), tags=()):
    x = np.ascontiguousarray(x, dtype=np.float32).reshape(-1)
    r = subprocess.run([O.ffmpeg_exe(), "-v", "error", "-y", "-f", "f32le", "-ar", "48000", "-ac", "1", "-i", "-"] + list(args) + list(tags) + [path],
                       input=x.tobytes(), capture_output=True, creationflags=O.NO_WINDOW, timeout=1800)
    if r.returncode:
        raise ToolError("Écriture impossible : " + r.stderr.decode(errors="replace")[-200:])


def finish(x, lufs):
    """Finition studio d'une voix générée : souffle retiré, fréquences remises d'aplomb (aigus étouffés par le clonage), « s » adoucis."""
    y, _ = son.voice_chain(np.repeat(x, 2, axis=1) if x.ndim == 2 and x.shape[1] == 1 else x, 48000, "ia", 0.6, 0.85, 0.4, 0.8, 0.0, lufs, max_gr=8.0)
    return y


def _level(path, lufs):
    x = _read(path)
    L = son.loudness(x, 48000)["I"]
    if L > -60:
        x = x * 10 ** ((lufs - L) / 20)
        pk = float(np.abs(x).max())
        _write(path, x * (0.89 / pk) if pk > 0.89 else x)


# --------------------------------------------------------------------------
# Cloner une voix
# --------------------------------------------------------------------------
READ_ME = ("Bon, je vais te dire la vérité : je ne m'attendais vraiment pas à ça ! Ce matin, il faisait froid, la rue était vide, et d'un coup, "
           "j'ai entendu quelqu'un m'appeler. Tu imagines ma surprise ? Je me suis retourné, doucement… et il n'y avait personne. "
           "Enfin, c'est ce que je croyais. Alors j'ai souri, j'ai haussé les épaules, et j'ai continué ma route.")
# texte long (3 à 4 minutes) pour qu'une voix apprenne la façon de parler : des tons différents, comme dans la vraie vie
READ_LONG = (READ_ME + "\n\n"
             "(Posé) Je vais t'expliquer comment ça marche. D'abord, on prépare tout ce qu'il faut sur la table. Ensuite, on prend son temps, "
             "on vérifie chaque étape, et seulement à la fin, on regarde le résultat. Ce n'est pas compliqué, il faut juste être patient.\n\n"
             "(Énervé) Non mais attends, c'est une blague ? Je t'ai demandé une seule chose, une seule ! Et tu n'as même pas été capable de la faire. "
             "Franchement, j'en ai marre de répéter toujours la même chose.\n\n"
             "(Joyeux) Ah, c'est génial ! Je suis trop content, sérieusement ! On a réussi, on l'a fait ! Viens, on va fêter ça, c'est moi qui invite !\n\n"
             "(À voix basse) Chut… parle moins fort. Tu entends ce bruit, là, derrière la porte ? Je crois qu'il y a quelqu'un. Ne bouge pas.\n\n"
             "(Triste) Je ne sais pas trop comment te le dire. Ça fait longtemps que je n'étais pas revenu ici. Tout a changé. "
             "Même la maison me paraît plus petite qu'avant.\n\n"
             "(Comme une pub) Vous cherchez la qualité au meilleur prix ? Ne cherchez plus ! Cette semaine seulement, profitez d'offres exceptionnelles. "
             "Rendez-vous en magasin, ou directement sur notre site.\n\n"
             "(Raconte) Il était une fois, dans un petit village au bord de la mer, un vieux pêcheur qui partait tous les matins avant le lever du soleil. "
             "Un jour, il remonta dans son filet quelque chose d'étrange : une boîte en métal, fermée à clé, couverte de coquillages.\n\n"
             "(Comme tu parles d'habitude) Et maintenant, parle librement une minute ou deux : raconte ta journée, un souvenir, un film que tu as aimé… "
             "C'est là qu'on entend le mieux ta vraie façon de parler.")


def _segments_of(x, sr, lo=8.0, hi=18.0):
    """Tous les passages de lo à hi secondes coupés dans des silences, sans se chevaucher, avec leur part de voix."""
    hop = sr // 50
    e = 10 * np.log10(son._blocks((x ** 2).mean(axis=1), hop) + 1e-12)
    noise, loud = np.percentile(e, 8), np.percentile(e, 95)
    on = e > max(noise + 8, loud - 32)
    n = len(on)
    quiet = np.flatnonzero(~on)
    starts = [0] + [int(i) + 1 for i in quiet if i + 1 < n and on[i + 1]]
    ends = [int(i) for i in quiet if i > 0 and on[i - 1]] + [n]
    out, s0 = [], 0
    for s in starts:
        if s < s0:
            continue
        good = [q for q in ends if lo <= (q - s) * 0.02 <= hi]
        if not good:
            continue
        q = max(good, key=lambda q: on[s:q].mean() + 0.01 * (q - s) * 0.02)
        if on[s:q].mean() > 0.55:
            out.append((s * hop, q * hop, e[s:q][on[s:q]]))
            s0 = q
    return out


def mood_passages(x, sr, main):
    """En plus du passage principal (posé), cherche dans l'enregistrement un passage plus fort (colère, joie, énergie)
    et un plus doux (calme, chuchoté, tendre). Le modèle s'en sert comme modèle de voix pour les émotions qui vont avec :
    la voix reste la tienne au lieu de « deviner » comment tu cries ou chuchotes."""
    segs = _segments_of(x, sr, 6.0, 12.0)          # des passages plus courts : une seule humeur par passage
    if len(segs) < 2:
        return {}
    feats = []
    for a, b, act in segs:
        y = x[a:b]
        f0, cl, _ = son.pitch_track(y.mean(axis=1) if y.ndim > 1 else y, sr)
        v = f0[(f0 > 0) & (cl > 0.5)]
        feats.append((a, b, float(np.median(act)), float(np.median(v)) if len(v) > 20 else 0.0))
    ref_l = float(np.median([f[2] for f in feats]))
    ref_p = float(np.median([f[3] for f in feats if f[3] > 0] or [0]))

    def energy(f):          # plus fort et plus aigu que d'habitude = plus d'énergie
        return (f[2] - ref_l) + (12 * np.log2(f[3] / ref_p) if f[3] > 0 and ref_p > 0 else 0) * 0.6
    out = {}
    hi = max(feats, key=energy)
    lo = min(feats, key=energy)
    if energy(hi) >= 3.0:
        out["fort"] = (hi[0], hi[1])
    if energy(lo) <= -3.5:
        out["doux"] = (lo[0], lo[1])
    return out


def best_passage(x, sr, lo=8.0, hi=18.0, span=False):
    """Le passage le plus parlant de l'enregistrement, coupé dans les silences (span : renvoie aussi début et fin)."""
    hop = sr // 50
    e = 10 * np.log10(son._blocks((x ** 2).mean(axis=1), hop) + 1e-12)
    noise, loud = np.percentile(e, 8), np.percentile(e, 95)
    thr = max(noise + 8, loud - 32)
    on = e > thr
    n = len(on)
    snr = float(loud - noise)
    if n * 0.02 <= hi:
        idx = np.flatnonzero(on)
        a, b = (max(0, idx[0] - 5), min(n, idx[-1] + 10)) if len(idx) else (0, n)
        return (x[a * hop:b * hop], snr, (a * hop, b * hop)) if span else (x[a * hop:b * hop], snr)
    quiet = np.flatnonzero(~on)
    starts = [0] + [int(i) + 1 for i in quiet if i + 1 < n and on[i + 1]]
    ends = [int(i) for i in quiet if i > 0 and on[i - 1]] + [n]
    c = np.concatenate([[0], np.cumsum(on)])
    best = (-1.0, 0, min(n, int(hi * 50)))
    for s in starts:
        for q in ends:
            d = (q - s) * 0.02
            if lo <= d <= hi:
                score = (c[q] - c[s]) / (q - s) + 0.02 * min(d, 15)
                if score > best[0]:
                    best = (score, s, q)
    _, s, q = best
    a, b = max(0, s - 3) * hop, min(n, q + 6) * hop
    return (x[a:b], snr, (a, b)) if span else (x[a:b], snr)


@tool("voice_clone", "Cloner une voix", "audio", "Enregistre une voix à partir d'un court extrait.", accept=("audio", "video"), kind="custom", per_file=False, multi=False,
      fields=[F("name", "Nom", "text", ""), F("clean", "Nettoyer le bruit", "toggle", False), F("consent", "Accord", "toggle", False),
              F("learn", "Apprendre sa façon de parler", "toggle", True)])
def t_voice_clone(ctx, files, o):
    IA.need("voix", IA.whisper_key())
    if not o["consent"]:
        raise ToolError("Coche la case : c'est ta voix, ou la personne est d'accord.")
    if not files:
        raise ToolError("Enregistre ta voix ou choisis un fichier.")
    ENGINE.before()
    ctx.step(10, "Écoute de l'enregistrement…")
    x = son.load(files[0], 48000)
    x = x.mean(axis=1, keepdims=True)
    if len(x) < 48000 * 4:
        raise ToolError("Trop court : il faut au moins 5 secondes de voix, l'idéal est de 10 à 20 secondes.")
    clip = float((np.abs(x) > 0.985).mean())
    d = _project()
    if o["clean"] and IA.asset_ok("rnnoise"):
        raw, cl = os.path.join(d, "brut.wav"), os.path.join(d, "propre.wav")
        _write(raw, x)
        shutil.copyfile(IA.path_of("rnnoise"), os.path.join(d, "m.rnnn"))
        ctx.ffmpeg(["-i", raw, "-af", "arnndn=m=m.rnnn:mix=0.9", "-c:a", "pcm_s24le", cl], 0, "Nettoyage…", cwd=d)
        x = _read(cl)
    x = son.conv(x, son.min_phase(son.GRID, son._hp(70, 18), 48000, 4096))
    ctx.step(35, "Choix des meilleurs passages…")
    full = x
    x, snr, span = best_passage(full, 48000, span=True)
    moods = mood_passages(full, 48000, span)
    secs = len(x) / 48000
    if secs < 3:
        raise ToolError("Je n'ai pas trouvé assez de voix dans ce fichier.")
    wav = os.path.join(d, "voix.wav")
    _write(wav, x)
    _level(wav, -20)
    ENGINE.stop()                       # laisse la carte graphique à Whisper
    ctx.step(60, "Lecture de ce qui est dit…")
    text = whisper_text(ctx, wav)
    if not text:
        raise ToolError("Aucune parole reconnue dans cet enregistrement.")
    tips = []
    if snr < 22:
        tips.append("du bruit de fond s'entend : la voix clonée en gardera une trace")
    if clip > 0.0005:
        tips.append("le son sature par moments : parle un peu plus loin du micro")
    if secs < 8:
        tips.append("extrait court : avec 10 à 20 secondes, la ressemblance sera meilleure")
    extra = {}
    for k, (a, b) in moods.items():
        ctx.step(75 + 10 * len(extra), "Passage " + ("plus fort" if k == "fort" else "plus doux") + "…")
        p = os.path.join(d, f"voix_{k}.wav")
        _write(p, full[a:b])
        _level(p, -20)
        t = whisper_text(ctx, p)
        if t:
            extra[k] = {"wav": p, "text": t}
    src = os.path.join(d, "complet.wav")
    _write(src, full)
    _level(src, -20)
    vid = save_voice(wav, o["name"], "clone", text=text, info=f"{secs:.0f} s de voix" + (" + passages " + " et ".join(
        "énergique" if k == "fort" else "doux" for k in extra) if extra else ""), moods=extra, source=src)
    ctx.job.report["voice"] = vid
    talk = speech_secs(full)
    if o.get("learn", True) and talk >= LEARN_MIN:
        learn_voice(ctx, vid, [], 88, 99)
        ctx.say("Voix enregistrée et apprise : elle garde ta façon de parler (" + _mins(talk) + " de parole).")
        return
    if talk < LEARN_MIN:
        tips.append(f"pour qu'elle apprenne aussi ta façon de parler, il faut au moins {LEARN_MIN // 60} minute de parole (idéal : 3 à 10 minutes) ; "
                    "tu pourras en ajouter plus tard avec « Ajouter des enregistrements »")
    if extra:
        tips.insert(0, "j'ai gardé aussi " + " et ".join("un passage plus énergique" if k == "fort" else "un passage plus doux" for k in extra)
                    + " de ton enregistrement, pour les émotions")
    ctx.say("Voix enregistrée." + (" À savoir : " + " ; ".join(tips) + "." if tips else " L'enregistrement est de bonne qualité."))


# --------------------------------------------------------------------------
# Apprendre une voix : plusieurs minutes de parole, découpées en phrases, et le modèle s'entraîne dessus (LoRA)
# --------------------------------------------------------------------------
LEARN_MIN = 60


def _mins(s):
    return f"{s / 60:.1f} min".replace(".0 ", " ").replace(".", ",") if s >= 60 else f"{s:.0f} s"


def _voiced(x, sr):
    hop = sr // 50
    e = 10 * np.log10(son._blocks((x ** 2).mean(axis=1), hop) + 1e-12)
    noise, loud = np.percentile(e, 8), np.percentile(e, 95)
    return e, e > max(noise + 8, loud - 32), hop


def speech_secs(x, sr=48000):
    """Durée de parole dans un enregistrement (sans les silences)."""
    if len(x) < sr:
        return 0.0
    _, on, _ = _voiced(x, sr)
    return float(on.sum()) * 0.02


def split_speech(x, sr=48000, lo=2.0, hi=12.0):
    """Découpe un long enregistrement en phrases de lo à hi secondes, coupées dans les respirations."""
    e, on, hop = _voiced(x, sr)
    n = len(on)
    # les pauses : au moins 0,22 s sans voix
    runs, i = [], 0
    while i < n:
        if not on[i]:
            j = i
            while j < n and not on[j]:
                j += 1
            if j - i >= 11 or i == 0 or j == n:
                runs.append((i, j))
            i = j
        else:
            i += 1
    words = []          # morceaux de parole entre deux pauses
    prev = 0
    for a, b in runs:
        if a > prev:
            words.append((prev, a))
        prev = b
    if prev < n:
        words.append((prev, n))
    out, cur = [], None
    for a, b in words:
        if cur and (b - cur[0]) * 0.02 <= hi:
            cur = (cur[0], b)
            continue
        if cur:
            out.append(cur)
        cur = (a, b)
    if cur:
        out.append(cur)
    res = []
    for a, b in out:
        while (b - a) * 0.02 > hi:          # une phrase sans respiration : coupée au moment le plus calme
            m = a + int(hi * 0.5 / 0.02) + int(np.argmin(e[a + int(hi * 0.5 / 0.02):a + int(hi / 0.02)]))
            res.append((a, m))
            a = m
        res.append((a, b))
    return [(max(0, a - 4) * hop, min(n, b + 6) * hop) for a, b in res if (b - a) * 0.02 >= lo]


def learn_voice(ctx, vid, new_files, p0=5, p1=99):
    """Ajoute des enregistrements à la voix puis l'entraîne sur tout ce qu'elle a (les phrases déjà lues ne sont pas relues)."""
    d = os.path.join(VOICES_DIR, re.sub(r"[^a-z0-9]", "", str(vid))[:20])
    meta = read_json(os.path.join(d, "voix.json"), None)
    if not isinstance(meta, dict):
        raise ToolError("Voix introuvable.")
    src_dir, clip_dir = os.path.join(d, "sources"), os.path.join(d, "apprentissage")
    os.makedirs(src_dir, exist_ok=True)
    os.makedirs(clip_dir, exist_ok=True)
    for f in new_files:
        ctx.step(p0, "Ajout de « " + os.path.basename(f) + " »…")
        x = son.load(f, 48000).mean(axis=1, keepdims=True)
        x = son.conv(x, son.min_phase(son.GRID, son._hp(70, 18), 48000, 4096))
        p = os.path.join(src_dir, format(int(time.time() * 1000), "x") + ".wav")
        _write(p, x)
        _level(p, -20)
    index_p = os.path.join(clip_dir, "phrases.json")
    index = read_json(index_p, {}) or {}
    srcs = sorted(glob.glob(os.path.join(src_dir, "*.wav")))
    todo = [s for s in srcs if os.path.basename(s) not in index]
    if todo:
        ENGINE.stop()                   # la carte graphique pour Whisper
    for si, s in enumerate(todo):
        x = _read(s)
        spans = split_speech(x)
        got = []
        for k, (a, b) in enumerate(spans):
            ctx.step(p0 + (p1 - p0) * 0.25 * (si + k / max(1, len(spans))) / len(todo),
                     f"Lecture de tes phrases… {k + 1} sur {len(spans)}" + (f" (enregistrement {si + 1} sur {len(todo)})" if len(todo) > 1 else ""))
            w = os.path.join(clip_dir, f"{os.path.splitext(os.path.basename(s))[0]}_{k:04d}.wav")
            _write(w, x[a:b])
            t = whisper_text(ctx, w)
            words = len(_norm(t))
            secs = (b - a) / 48000
            if words < 2 or words / secs > 7.5 or "sous-titr" in t.lower():     # rien compris, ou texte inventé par Whisper
                os.remove(w)
                continue
            got.append({"wav": os.path.basename(w), "text": t, "secs": round(secs, 2)})
        index[os.path.basename(s)] = got
        write_json(index_p, index)
    clips = [dict(c, wav=os.path.join(clip_dir, c["wav"])) for s in srcs for c in index.get(os.path.basename(s), [])
             if os.path.isfile(os.path.join(clip_dir, c["wav"]))]
    total = sum(c["secs"] for c in clips)
    if total < LEARN_MIN:
        raise ToolError(f"Il n'y a que {_mins(total)} de parole utilisable : il en faut au moins {LEARN_MIN // 60} minute pour apprendre ta façon "
                        "de parler (l'idéal : 3 à 10 minutes, en changeant de ton). Ajoute des enregistrements.")
    items = len(clips) * 2
    steps = int(min(1000, max(300, 25 * items / 4)))
    out = os.path.join(d, LEARNED + "_nouvelle")
    shutil.rmtree(out, ignore_errors=True)
    a0 = p0 + (p1 - p0) * 0.28
    ctx.step(a0, f"Apprentissage de la voix sur {_mins(total)} de parole… (quelques minutes, la carte graphique est occupée)")

    def on(e):
        if e["ev"] == "progress":
            left = e.get("left")
            msg = "Préparation des phrases…" if e.get("stage") == "prep" else "La voix apprend ta façon de parler…" + (
                f" encore environ {max(1, round(left / 60))} min" if left and left > 50 else " presque fini" if left is not None else "")
            ctx.step(a0 + (p1 - a0) * float(e.get("p") or 0), msg)
    ENGINE.run(ctx, {"op": "train", "clips": [{"wav": c["wav"], "text": c["text"]} for c in clips], "out": out, "steps": steps, "accum": 4, "lr": 1e-4}, on)
    if not os.path.isfile(os.path.join(out, "lora_weights.safetensors")):
        raise ToolError("L'apprentissage n'a rien produit.")
    final = os.path.join(d, LEARNED)
    shutil.rmtree(final, ignore_errors=True)
    os.replace(out, final)
    meta["learn"] = {"secs": round(total, 1), "phrases": len(clips), "steps": steps, "date": time.time()}
    meta["source_secs"] = round(total, 1)
    write_json(os.path.join(d, "voix.json"), meta)
    ctx.job.report["voice"] = vid
    return total


@tool("voice_train", "Apprendre une voix", "audio", "Entraîne une voix clonée sur plusieurs minutes de parole.", accept=("audio", "video"), kind="custom",
      per_file=False, multi=True, fields=[F("voice", "Voix", "text", "")])
def t_voice_train(ctx, files, o):
    IA.need("voix", IA.whisper_key())
    v = voice(o["voice"])
    if v["kind"] != "clone":
        raise ToolError("Seules les voix clonées (enregistrées) peuvent apprendre une façon de parler.")
    total = learn_voice(ctx, v["id"], files, 5, 99)
    ctx.say(f"« {v['name']} » a appris ta façon de parler sur {_mins(total)} de parole. Elle sera utilisée automatiquement.")


# --------------------------------------------------------------------------
# Voix off
# --------------------------------------------------------------------------
QUALITY = {"fast": 10, "normal": 25, "best": 50}        # passes du modèle : en dessous de 25, le son perd en finesse
FMT = {"wav": (".wav", ["-c:a", "pcm_s24le"]), "mp3": (".mp3", ["-c:a", "libmp3lame", "-b:a", "256k"]), "m4a": (".m4a", ["-c:a", "aac", "-b:a", "256k"])}
AI_TAG = ("-metadata", "comment=Voix générée par IA (Moby)")


def _norm(s):
    import unicodedata
    s = unicodedata.normalize("NFD", re.sub(r"\*[^*]*\*|\([^)]*\)|\[[^\]]*\]", " ", s.lower()))
    noise = {"ha", "ah", "hi", "he", "eh", "oh", "ho", "hmm", "hm", "hum", "euh", "pff", "chut", "shh", "rires", "soupir"}     # rires, soupirs
    return [w for w in re.findall(r"[a-z0-9]+", "".join(c for c in s if unicodedata.category(c) != "Mn")) if w not in noise]


def _distance(a, b):
    """Part de mots différents entre le texte demandé et le texte entendu (0 = identique)."""
    a, b = _norm(a), _norm(b)
    if not a:
        return 0.0
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1] / len(a)


def assemble(pr, out):
    """Recolle les répliques avec de vraies respirations, au même volume, et renvoie les temps de chacune."""
    xs, t, times = [], 0.0, []
    levels = {}
    for s in pr["parts"]:
        x = _read(s["out"])
        levels[s["out"]] = (x, son.loudness(x, 48000)["I"])
    ref = float(np.median([v[1] for v in levels.values()]))
    for i, s in enumerate(pr["parts"]):
        x, L = levels[s["out"]]
        # volumes rapprochés, sans effacer un chuchotement ou un cri voulu
        gain = (ref - L) * (0.55 if s.get("emo") else 0.9)
        x = x * 10 ** (max(-9.0, min(9.0, gain)) / 20)
        gap = s.get("pause", 0.0)
        if i:
            gap += pr["gap"] * (2.0 if pr["parts"][i - 1].get("para") else 1.0)
        if gap > 0:
            xs.append(np.zeros((int(gap * 48000), 1), np.float32))
            t += int(gap * 48000) / 48000
        xs.append(x)
        times.append([round(t, 3), round(t + len(x) / 48000, 3)])
        t += len(x) / 48000
        if s.get("after"):
            xs.append(np.zeros((int(s["after"] * 48000), 1), np.float32))
    x = np.concatenate(xs).astype(np.float32)
    # le fichier est en mono : on vise le volume mesuré sur une seule voie (+3 dB par rapport aux deux voies identiques)
    if pr.get("finish", True) and len(x) > 48000:
        y = finish(x, pr["lufs"] + 3.01)
    else:
        y, _, _, _ = son.limiter(np.repeat(x, 2, axis=1), 48000, pr["lufs"] + 3.01, -1.5, 6.0)
    ext, args = FMT[pr["fmt"]]
    _write(out, y[:, 0], args, AI_TAG)
    pr["times"] = times
    if pr.get("srt"):
        srt = os.path.splitext(out)[0] + ".srt"
        IA.write_srt(srt, [{"start": a * 1000, "end": b * 1000, "text": IA._wrap(_TAG.sub("", s["raw"]).strip() or "…")} for (a, b), s in zip(times, pr["parts"])])
    return len(x) / 48000


def _segments(pr):
    return [{"text": s["raw"], "emo": s.get("emo") or "", "start": a, "end": b, "warn": s.get("warn") or ""}
            for s, (a, b) in zip(pr["parts"], pr["times"])]


@tool("voice_over", "Voix off IA", "audio", "Lit ton texte avec la voix de ton choix, émotions comprises.", accept=("any",), kind="custom", per_file=False, multi=False,
      button="Générer",
      fields=[F("text", "Texte", "textarea", ""), F("voice", "Voix", "text", ""),
              F("tone", "Ton général", "select", "", options=[["", "Naturel"]] + [[k, k.capitalize()] for k, _ in EMOTIONS if k != "neutre"]),
              F("force", "Force des émotions", "seg", "normal", options=[["light", "Légère"], ["normal", "Normale"], ["strong", "Forte"]]),
              F("lock", "Garder exactement la même voix sur toutes les émotions", "toggle", True),
              F("quality", "Qualité", "seg", "normal", options=[["fast", "Rapide"], ["normal", "Normale"], ["best", "Maximale"]]),
              F("gap", "Pause entre les phrases (s)", "number", 0.35, min=0, max=3, step=0.05),
              F("lufs", "Volume", "seg", "-16", options=[["-16", "Voix off, podcast"], ["-14", "YouTube, TikTok"], ["-23", "Télé"]]),
              F("check", "Relire chaque phrase et refaire les ratées", "toggle", True),
              F("finish", "Finition studio (souffle, fréquences, « s »)", "toggle", True),
              F("srt", "Créer aussi les sous-titres (SRT)", "toggle", False),
              F("fmt", "Fichier", "seg", "wav", options=[["wav", "WAV"], ["mp3", "MP3"], ["m4a", "M4A"]]),
              F("name", "Nom du fichier", "text", ""), F("_dir", "Dossier", "dir", "")])
def t_voice_over(ctx, files, o):
    IA.need("voix")
    v = voice(o["voice"])
    text = str(ctx.job.opts.get("text") or "").strip()
    if not text:
        raise ToolError("Écris le texte à lire.")
    base = _EMO.get(o["tone"], "")
    parts = parse(text, base)
    if not parts:
        raise ToolError("Il n'y a rien à lire dans ce texte.")
    d = _project()
    fr = looks_french(text)
    pr = {"dir": d, "voice": v["id"], "cfg": {"light": 1.8, "normal": 2.0, "strong": 2.6}[o["force"]], "steps": QUALITY[o["quality"]],
          "gap": float(o["gap"]), "lufs": float(o["lufs"]), "fmt": o["fmt"], "srt": bool(o["srt"]), "finish": bool(o.get("finish", True)), "parts": [],
          "fr": fr, "lock": bool(o.get("lock", True))}
    for i, s in enumerate(parts):
        snd = _TAG.findall(s["text"])
        clean = s["text"]
        for k, en in SOUNDS:                            # texte affiché : balises en français
            clean = clean.replace(en, f"[{k}]")
        say = re.sub(r"\[[^\]]+\]|[^\[]+", lambda m: m.group(0) if m.group(0)[0] == "[" else (spoken_fr(m.group(0)) if fr else m.group(0)), s["text"])
        pr["parts"].append({**s, "raw": clean, "text": say, "seed": random.randrange(1, 10 ** 6), "out": os.path.join(d, f"{i:04d}.wav"), "snd": bool(snd)})
    _generate(ctx, pr, v, list(range(len(parts))), (4, 80 if o["check"] else 94))
    if o["check"] and IA.asset_ok(IA.whisper_key()) and (IA.asset_ok("whisper_turbo") or IA.asset_ok("whisper_large")):
        _proofread(ctx, pr, v)
    ctx.step(95, "Assemblage…")
    name = re.sub(r'[<>:"/\\|?*\n]', "", o["name"]).strip()[:60] or "Voix off - " + " ".join(re.sub(r"[^\w\s'-]", "", _TAG.sub("", text)).split()[:5])
    folder = o.get("_dir") or os.path.join(O.Config().get("download_dir") or os.path.expanduser("~"), "Voix off")
    out = ctx.out(os.path.join(folder, name + FMT[o["fmt"]][0]), folder=folder)
    secs = assemble(pr, out)
    pr["file"] = out
    write_json(os.path.join(d, "projet.json"), pr)
    ctx.add(out)
    if pr["srt"]:
        ctx.add(os.path.splitext(out)[0] + ".srt")
    _finish_report(ctx, pr, secs)


def _finish_report(ctx, pr, secs):
    ctx.job.report["speech"] = {"project": os.path.basename(pr["dir"]), "path": pr["file"], "parts": _segments(pr)}
    n = len(pr["parts"])
    bad = sum(1 for s in pr["parts"] if s.get("warn"))
    ctx.say(f"{fmt_t(secs)} de voix, {n} réplique{'s' if n > 1 else ''}." + (f" {bad} à réécouter (signalée{'s' if bad > 1 else ''} en orange)." if bad else "")
            + (" Pour que la voix reste exactement la même sur les émotions, installe « Voix → voix » (Paramètres, Modèles IA)." if pr.get("lock_missing") else ""))


def _generate(ctx, pr, v, idx, span):
    a, b = span
    t0 = [time.time(), 0]
    chars = [max(8, len(pr["parts"][i]["text"])) for i in idx]
    tot = sum(chars)

    def on(e):
        if e["ev"] == "part":
            done = sum(chars[:e["i"] + 1])
            k = e["i"] + 2
            ctx.step(a + (b - a) * done / tot, f"Réplique {min(k, len(idx))} sur {len(idx)}…")
    ctx.step(a, f"Réplique 1 sur {len(idx)}…" if len(idx) > 1 else "Génération…")
    code = v.get("accent_code") or ""
    say = (lambda t: ACC.respell(t, code)) if code and pr.get("fr", True) and v.get("accent_force", "fort") != "leger" else (lambda t: t)
    refs = {i: ref_for(v, pr["parts"][i]["style"]) for i in idx}
    req = [{"text": say(pr["parts"][i]["text"]), "style": pr["parts"][i]["style"], "seed": pr["parts"][i]["seed"], "out": pr["parts"][i]["out"],
            "ref": refs[i][0], "ref_text": refs[i][1], "keep": v.get("accent")} for i in idx]
    # avec une émotion, le modèle ne peut pas prolonger l'enregistrement de la voix : il s'en inspire seulement, et le timbre dérive
    # (une colère, un chuchotement… ne sonnent plus tout à fait comme toi). On remet donc la voix d'origine sur ces répliques :
    # la conversion garde exactement les intonations et l'émotion, et ne change que le timbre.
    emo = [i for i in idx if pr["parts"][i].get("style")] if pr.get("lock", True) and v.get("wav") else []
    if emo and not IA.asset_ok("voix_conv"):
        pr["lock_missing"] = True
        emo = []
    mid = b - (b - a) * (0.25 if emo else 0)
    if emo:
        chars = [max(8, len(pr["parts"][i]["text"])) for i in idx]
        tot = sum(chars)

        def on(e, b=mid):
            if e["ev"] == "part":
                done = sum(chars[:e["i"] + 1])
                ctx.step(a + (b - a) * done / tot, f"Réplique {min(e['i'] + 2, len(idx))} sur {len(idx)}…")
    ENGINE.run(ctx, {"op": "tts", "parts": req, "cfg": pr["cfg"], "steps": pr["steps"], "lora": v.get("lora") or ""}, on)
    if emo:
        ctx.step(mid, "Ta voix gardée sur les passages en émotion…")

        def on2(e):
            if e["ev"] == "part":
                ctx.step(mid + (b - mid) * (e["i"] + 1) / len(emo), f"Voix gardée : {e['i'] + 1} sur {len(emo)}…")
        ENGINE.run(ctx, {"op": "convert_many", "ref": v["wav"], "steps": 25, "auto": False,
                         "items": [{"src": pr["parts"][i]["out"], "out": pr["parts"][i]["out"], "ref": refs[i][0]} for i in emo]}, on2)
    del t0


def _proofread(ctx, pr, v):
    """Réécoute chaque réplique avec Whisper ; celles où des mots manquent sont refaites une fois avec un autre tirage."""
    for turn in range(2):
        idx = list(range(len(pr["parts"]))) if turn == 0 else bad
        ENGINE.stop()                                   # Whisper et la voix ne tiennent pas ensemble sur une carte de 8 Go
        bad = []
        for k, i in enumerate(idx):
            s = pr["parts"][i]
            ctx.step((80 if turn == 0 else 92) + (6 if turn == 0 else 2) * k / len(idx), f"Relecture {k + 1} sur {len(idx)}…")
            want = _TAG.sub("", s["text"])
            if len(_norm(want)) < 3:
                continue
            heard = whisper_text(ctx, s["out"], "fr" if looks_french(want) else "auto")
            s["gap_words"] = _distance(want, spoken_fr(heard) if looks_french(want) else heard)
            s["warn"] = ""
            if s["gap_words"] > (0.5 if v.get("accent_code") else 0.25):     # avec un accent fort, Whisper comprend moins bien : plus de tolérance
                bad.append(i)
                s["warn"] = f"Entendu : « {heard[:160]} »"
        if not bad or turn:
            return
        for i in bad:
            pr["parts"][i]["seed"] = random.randrange(1, 10 ** 6)
        _generate(ctx, pr, v, bad, (86, 92))


@tool("voice_redo", "Voix off IA · réplique refaite", "audio", "Refait une réplique.", accept=("any",), kind="custom", per_file=False, multi=False,
      fields=[F("project", "Projet", "text", ""), F("i", "Réplique", "number", 0, min=0, max=100000, step=1), F("text", "Texte", "textarea", ""),
              F("emo", "Ton", "text", "")])
def t_voice_redo(ctx, files, o):
    IA.need("voix")
    d = os.path.join(WORK, re.sub(r"[^a-z0-9]", "", o["project"]))
    pr = read_json(os.path.join(d, "projet.json"), None)
    i = int(o["i"])
    if not pr or i >= len(pr["parts"]):
        raise ToolError("Cette voix off est trop ancienne pour être retouchée : relance la génération.")
    s = pr["parts"][i]
    new = parse(o["text"].strip() or s["raw"], "")
    if not new:
        raise ToolError("La réplique est vide.")
    raw = o["text"].strip() or s["raw"]
    body = " ".join(x["text"] for x in new)
    s["raw"] = raw
    s["text"] = re.sub(r"\[[^\]]+\]|[^\[]+", lambda m: m.group(0) if m.group(0)[0] == "[" else (spoken_fr(m.group(0)) if looks_french(body) else m.group(0)), body)
    emo = " ".join(o["emo"].lower().split())
    emo = _ALIAS.get(emo, emo)
    if emo != (s.get("emo") or ""):
        s["emo"] = "" if emo == "neutre" else emo
        s["style"] = _EMO.get(emo) if emo in _EMO else to_english(emo)
    s["seed"], s["warn"] = random.randrange(1, 10 ** 6), ""
    _generate(ctx, pr, voice(pr["voice"]), [i], (5, 90))
    ctx.step(94, "Assemblage…")
    secs = assemble(pr, pr["file"])
    write_json(os.path.join(d, "projet.json"), pr)
    ctx.add(pr["file"])
    _finish_report(ctx, pr, secs)


def part_path(project, i):
    p = os.path.join(WORK, re.sub(r"[^a-z0-9]", "", str(project)), f"{int(i):04d}.wav")
    return p if os.path.isfile(p) else ""


# --------------------------------------------------------------------------
# Voix → voix
# --------------------------------------------------------------------------
@tool("voice_convert", "Voix → voix", "audio", "Remplace une voix par une autre en gardant les mots, le rythme et les intonations.",
      accept=("audio", "video"),
      fields=[F("voice", "Nouvelle voix", "voice", ""),
              F("music", "Il y a de la musique ou une ambiance derrière", "toggle", False),
              F("pitch", "Hauteur", "seg", "auto", options=[["auto", "Celle de la nouvelle voix"], ["keep", "Garder la mienne"], ["custom", "Régler"]]),
              F("semi", "Décalage (demi-tons)", "number", 0, min=-12, max=12, step=1, show={"pitch": "custom"}),
              F("quality", "Qualité", "seg", "normal", options=[["fast", "Rapide"], ["normal", "Normale"], ["best", "Maximale"]]),
              F("consent", "C'est ma voix, ou la personne est d'accord", "toggle", False)],
      note="Parle comme un acteur : la nouvelle voix reprend ta mélodie, tes pauses et tes respirations. Un enregistrement propre, "
           "une seule personne à la fois. Avec une vidéo, l'image est gardée et seul le son change.")
def t_voice_convert(ctx, f, o):
    IA.need("voix", "voix_conv")
    if not o["consent"]:
        raise ToolError("Coche la case : c'est ta voix, ou la personne est d'accord.")
    v = voice(o["voice"])
    inf = vinfo(f)
    if not inf["has_audio"]:
        raise ToolError("Ce fichier n'a pas de son.")
    d = _project()
    ctx.step(2, "Lecture du son…")
    back = None
    if o["music"]:
        IA.need("mdx_voc")
        ENGINE.stop()
        mix_ = son.load(f, 44100).T.astype(np.float64)
        sub = _Span(ctx, 2, 40)
        voc = IA.separate(sub, mix_)
        back = (mix_ - voc).T.astype(np.float32)
        x = voc.mean(axis=0, keepdims=True).T.astype(np.float32)
        IA._SESS.pop("mdx_voc", None)
        x = son.conv(x, son.min_phase(son.GRID, son._hp(70, 18), 44100, 4096))
    else:
        x = son.load(f, 44100).mean(axis=1, keepdims=True)
    L = son.loudness(x, 44100)["I"]
    if L < -60:
        raise ToolError("Je n'entends aucune voix dans ce fichier.")
    src, res = os.path.join(d, "source.wav"), os.path.join(d, "resultat.wav")
    r = subprocess.run([O.ffmpeg_exe(), "-v", "error", "-y", "-f", "f32le", "-ar", "44100", "-ac", "1", "-i", "-", "-c:a", "pcm_s24le", src],
                       input=np.ascontiguousarray(x * 10 ** ((-20 - L) / 20), dtype=np.float32).tobytes(), capture_output=True, creationflags=O.NO_WINDOW)
    if r.returncode:
        raise ToolError("Lecture du son impossible.")
    a = 42 if back is not None else 5
    ctx.step(a, "Changement de voix…")
    ENGINE.run(ctx, {"op": "convert", "src": src, "ref": v["wav"], "out": res, "steps": {"fast": 15, "normal": 30, "best": 50}[o["quality"]],
                     "auto": o["pitch"] != "keep", "semitones": float(o["semi"]) if o["pitch"] == "custom" else 0},
               lambda e: ctx.step(a + (90 - a) * e.get("p", 1), "Changement de voix…"))
    y = son.load(res, 44100)
    y = y * 10 ** ((L - son.loudness(y, 44100)["I"]) / 20)
    if back is not None:
        n = min(len(y), len(back))
        y = y[:n] + back[:n]
    pk = float(son.peaks4(y).max())
    if pk > 0.89:
        y = y * (0.89 / pk)
    ctx.step(94, "Écriture…")
    wav = os.path.join(d, "final.wav")
    son.save(wav, y, 44100, ["-c:a", "pcm_s24le"])
    suf = "_" + (re.sub(r"[^\w-]+", "_", v["name"]).strip("_") or "voix")
    if inf["has_video"]:
        out = ctx.out(f, suf)
        ctx.ffmpeg(["-i", f, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-map_metadata", "0", *AI_TAG, out], inf["dur"])
    else:
        e, aa = T.audio_args_for(f)
        if e == ".wav":
            aa = ["-c:a", "pcm_s24le"]
        out = ctx.out(f, suf, e)
        ctx.ffmpeg(["-i", wav] + aa + [*AI_TAG, out], 0)
    ctx.add(out)
    ctx.say(f"Voix remplacée par « {v['name']} ».")


class _Span:
    """Avancement d'une étape ramené sur une partie de la barre."""

    def __init__(self, ctx, a, b):
        self.c, self.a, self.b = ctx, a, b

    def step(self, p, status=None):
        self.c.step(self.a + (self.b - self.a) * p / 100, status)

    def check(self):
        self.c.check()


def options():
    """Ce dont la page a besoin pour construire l'écran « Voix off »."""
    return {"traits": {k: [x[:2] for x in v] for k, v in TRAITS.items()}, "emotions": [k for k, _ in EMOTIONS], "sounds": [k for k, _ in SOUNDS],
            "read": READ_ME, "read_long": READ_LONG, "learn_min": LEARN_MIN, "sample": SAMPLE}
