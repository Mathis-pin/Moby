# -*- coding: utf-8 -*-
"""
Outils d'IA de Moby. Les modèles (souvent plusieurs centaines de Mo) ne sont pas dans l'appli :
ils se téléchargent depuis la Bibliothèque, ou en un clic depuis l'outil qui en a besoin.
Les calculs tournent sur la carte graphique quand c'est possible (DirectML sous Windows, CoreML sur Mac).
"""
import os
import io
import re
import json
import math
import time
import shutil
import hashlib
import zipfile
import tempfile
import threading
import subprocess

import outils as O
from outils import DEP_DIR, IS_WIN, IS_MAC, log_error, human_size, ffmpeg_exe, video_enc_args
import tools as T
from tools import tool, F, ToolError, vinfo, fmt_t

try:
    from PIL import Image, ImageFilter, ImageOps
except Exception:
    Image = None

IA_DIR = os.path.join(O.MODELS_DIR, "ia")
HAS_NVIDIA = bool(shutil.which("nvidia-smi")) if IS_WIN else False

# --------------------------------------------------------------------------
# Modèles téléchargeables
# --------------------------------------------------------------------------
WHISPER_REL = "https://github.com/ggml-org/whisper.cpp/releases/download/b5454/"
NLLB = "https://huggingface.co/JustFrederik/nllb-200-distilled-"
SA3 = "https://huggingface.co/moonbox-dev/stable-audio-3-small-sfx-ONNX/resolve/main/fp16/"
CLIP = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/"
NLLB_FILES = ["model.bin", "config.json", "shared_vocabulary.txt", "sentencepiece.bpe.model"]
ASSETS = {
    "whisper": {"label": "Moteur de transcription (whisper.cpp)", "size": 290 if HAS_NVIDIA else 3 if IS_MAC else 22,
                "desc": "Fait tourner Whisper" + (" sur ta carte NVIDIA." if HAS_NVIDIA else " sur la puce Apple (Metal)." if IS_MAC
                                                  else " sur le processeur."),
                "zip": (WHISPER_REL + ("whisper-bin-win-cuda-11.8.0-x64.zip" if HAS_NVIDIA else "whisper-blas-bin-x64.zip")) if IS_WIN
                else "https://github.com/Mathis-pin/Moby/releases/latest/download/whisper-mac.zip",
                "extra": [("https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin", "silero-vad.bin")],
                "check": "whisper-cli" + (".exe" if IS_WIN else ""), "os": ["win", "mac"]},
    "whisper_gpu": {"label": "Moteur de transcription NVIDIA (whisper.cpp)", "size": 701,
                    "desc": "Fait tourner Whisper sur ta carte NVIDIA : dictée immédiate, transcriptions bien plus rapides.",
                    "zip": "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-win-cuda-12.4.0-x64.zip",
                    "extra": [("https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin", "silero-vad.bin")],
                    "check": "whisper-cli.exe", "os": ["win"] if HAS_NVIDIA else ["aucun"]},
    "reformat": {"label": "Reformatage du texte dicté (Qwen3.5 4B)", "size": 2772, "group": "Transcription",
                 "desc": "Remet au propre ce que tu dictes : hésitations, répétitions, phrases reprises. Tout se passe sur ton PC.",
                 "zip": "https://github.com/ggml-org/llama.cpp/releases/download/b13435/llama-b13435-bin-win-vulkan-x64.zip",
                 "files": [("https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/Qwen3.5-4B-Q4_K_M.gguf", "modele.gguf")],
                 "sha": {"paquet.zip": "3944d9c22ea564b768eff65086dd701686912b9d4c4f88306dff6fe9c35fffc4",
                         "modele.gguf": "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"},
                 "check": "llama-server.exe", "os": ["win"]},
    "whisper_turbo": {"label": "Whisper large-v3 turbo", "size": 874, "group": "Transcription",
                      "desc": "Transcription très précise et rapide (conseillé).",
                      "files": [("https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q8_0.bin", "ggml-large-v3-turbo-q8_0.bin")],
                      "os": ["win", "mac"]},
    "whisper_large": {"label": "Whisper large-v3", "size": 3100, "group": "Transcription",
                      "desc": "La plus précise, environ 3 fois plus lente.",
                      "files": [("https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3.bin", "ggml-large-v3.bin")],
                      "os": ["win", "mac"]},
    "birefnet": {"label": "BiRefNet (détourage)", "size": 973, "group": "Image",
                 "desc": "Le meilleur détourage : cheveux, poils, objets fins.",
                 "files": [("https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-epoch_244.onnx", "birefnet.onnx")]},
    "birefnet_lite": {"label": "BiRefNet léger (détourage)", "size": 224, "group": "Image",
                      "desc": "Détourage plus rapide et plus léger, un peu moins fin.",
                      "files": [("https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx", "birefnet_lite.onnx")]},
    "lama": {"label": "LaMa (gomme magique)", "size": 208, "group": "Image",
             "desc": "Efface un objet ou une personne et reconstruit le fond.",
             "files": [("https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx", "lama.onnx")]},
    "mdx_voc": {"label": "MDX-Net Kim Vocal 2 (séparation)", "size": 67, "group": "Audio",
                "desc": "Sépare la voix de la musique (karaoké, sample, remix).",
                "files": [("https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/Kim_Vocal_2.onnx", "Kim_Vocal_2.onnx")]},
    "demucs6": {"label": "HT-Demucs 6 pistes (découper une prod)", "size": 258, "group": "Audio",
                "desc": "Découpe une prod en batterie, basse, guitare, piano, autres instruments et voix, pour les mixer séparément.",
                "files": [("https://huggingface.co/adowu/htdemucs-6s-onnx/resolve/main/htdemucs_6s.onnx", "htdemucs_6s.onnx")]},
    "sfx3": {"label": "Stable Audio 3 SFX (sound design)", "size": 1630, "group": "Audio",
             "desc": "Invente des ambiances et des bruitages réalistes pour tes vidéos, sur ton ordinateur. Powered by Stability AI "
                     "(licence Stability AI Community : libre pour un usage perso et pour les entreprises de moins d'un million de dollars "
                     "de chiffre d'affaires par an).",
             "files": [(SA3 + n, n) for n in ("config.json", "tokenizer.json", "text_encoder.onnx", "decoder.onnx", "dit.onnx")],
             "check": "dit.onnx"},
    "clip": {"label": "CLIP (comprendre une image)", "size": 150, "group": "Vidéo",
             "desc": "Reconnaît ce qu'il y a dans une image (lieu, objets, actions) : sert au sound design des vidéos.",
             "files": [(CLIP + "onnx/vision_model_quantized.onnx", "clip_v.onnx"), (CLIP + "onnx/text_model_quantized.onnx", "clip_t.onnx"),
                       (CLIP + "tokenizer.json", "clip_tok.json")]},
    "rnnoise": {"label": "RNNoise (débruitage de la voix)", "size": 1, "group": "Audio",
                "desc": "Retire le souffle, le vent et les bruits de fond derrière une voix.",
                "files": [("https://raw.githubusercontent.com/GregorR/rnnoise-models/master/somnolent-hogwash-2018-09-01/sh.rnnn", "sh.rnnn")]},
    "rife": {"label": "RIFE (images intermédiaires)", "size": 430, "group": "Vidéo",
             "desc": "Rend une vidéo fluide en 60 images par seconde.",
             "zip": "https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-"
                    + ("windows" if IS_WIN else "macos" if IS_MAC else "ubuntu") + ".zip",
             "keep": ["rife-v4.6"], "check": "rife-ncnn-vulkan" + (".exe" if IS_WIN else "")},
    "nllb": {"label": "NLLB-200 (traduction)", "size": 630, "group": "Texte",
             "desc": "Traduit des sous-titres dans 200 langues, sur ton ordinateur.",
             "files": [(NLLB + "600M-ct2-int8/resolve/main/" + n, n) for n in NLLB_FILES], "check": "model.bin"},
    "nllb_big": {"label": "NLLB-200 1,3 milliard (traduction précise)", "size": 1390, "group": "Texte",
                 "desc": "Traduction plus naturelle, environ deux fois plus lente.",
                 "files": [(NLLB + "1.3B-ct2-int8/resolve/main/" + n, n) for n in NLLB_FILES], "check": "model.bin"},
    "libreoffice": {"label": "LibreOffice (documents)", "size": 380, "group": "Documents",
                    "desc": "Convertit Word, Excel, PowerPoint et PDF. Rangé dans Moby, rien n'est installé sur ton système (1,5 Go une fois décompressé).",
                    "custom": lambda inst, tmp: _install_lo(inst, tmp), "check": "soffice.com" if IS_WIN else "soffice", "os": ["win", "mac"]},
    "gfpgan": {"label": "GFPGAN 1.4 (visages)", "size": 340, "group": "Image",
               "desc": "Redonne de la netteté aux visages flous, anciens ou compressés.",
               "files": [("https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/gfpgan_1.4.onnx", "gfpgan.onnx")]},
    "yunet": {"label": "YuNet (détection des visages)", "size": 1, "group": "Vidéo",
              "desc": "Repère les visages (recadrage vertical, restauration).",
              "files": [("https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx", "yunet.onnx")]},
}


def asset_ok(key):
    a = ASSETS[key]
    if a.get("os") and ("win" if IS_WIN else "mac" if IS_MAC else "linux") not in a["os"]:
        return False
    d = os.path.join(IA_DIR, key)
    if "check" in a:
        return bool(find(d, a["check"]))
    return all(os.path.isfile(os.path.join(d, n)) and os.path.getsize(os.path.join(d, n)) > 1000 or n.endswith(".rnnn")
               and os.path.isfile(os.path.join(d, n)) for _, n in a.get("files", []))


def asset_broken(key):
    """Dossier du modèle présent et rempli, mais fichier principal absent : installé puis retiré
    (le plus souvent l'antivirus qui met un .exe en quarantaine juste après l'installation)."""
    d = os.path.join(IA_DIR, key)
    try:
        return os.path.isdir(d) and any(os.scandir(d)) and not asset_ok(key)
    except OSError:
        return False


BROKEN_TXT = ("Installé, mais un fichier a disparu juste après : souvent l'antivirus (Windows Sécurité) qui l'a mis en quarantaine. "
              "Autorise-le dans Windows Sécurité → Protection contre les virus → Historique de protection, puis réinstalle.")


def asset_available(key):
    a = ASSETS[key]
    return not a.get("os") or ("win" if IS_WIN else "mac" if IS_MAC else "linux") in a["os"]


def path_of(key, name=None):
    a = ASSETS[key]
    d = os.path.join(IA_DIR, key)
    if name:
        return os.path.join(d, name)
    if "check" in a:
        return find(d, a["check"])
    return os.path.join(d, a["files"][0][1])


def find(d, name):
    for root, _, fs in os.walk(d):
        if name in fs:
            return os.path.join(root, name)
    return ""


def whisper_key():
    """Moteur de transcription à utiliser. L'ancien paquet NVIDIA était livré sans une partie de ses fichiers : il tournait
    en réalité sur le processeur. Il reste utilisable, mais le nouveau passe devant dès qu'il est installé."""
    if HAS_NVIDIA and (asset_ok("whisper_gpu") or not asset_ok("whisper")):
        return "whisper_gpu"
    return "whisper"


def assets_state():
    out = []
    for k, a in ASSETS.items():
        if not asset_available(k) or (k == "whisper" and HAS_NVIDIA and not asset_ok(k)):
            continue
        d = os.path.join(IA_DIR, k)
        out.append({"key": k, "label": a["label"], "desc": a["desc"], "size": f"{a['size']} Mo" if a["size"] < 1000 else f"{a['size'] / 1000:.1f} Go".replace(".", ","),
                    "group": a.get("group", "Moteurs"), "installed": asset_ok(k), "broken": asset_broken(k),
                    "disk": human_size(O.dir_size(d)) if os.path.isdir(d) else ""})
    return out


class AssetInstaller:
    """Télécharge les modèles un par un (file d'attente), avec progression, vitesse et annulation."""

    def __init__(self):
        self.queue = []
        self.current = ""
        self.progress = 0.0
        self.status = ""
        self.error = ""
        self.speed = ""
        self.cancel = False
        self.lock = threading.Lock()
        self.t = None

    def add(self, keys):
        with self.lock:
            for k in keys:
                if k in ASSETS and asset_available(k) and not asset_ok(k) and k not in self.queue and k != self.current:
                    self.queue.append(k)
        if not (self.t and self.t.is_alive()):
            self.t = threading.Thread(target=self._loop, daemon=True)
            self.t.start()

    def stop(self, key=None):
        with self.lock:
            if key and key != self.current:
                self.queue = [k for k in self.queue if k != key]
                return
            self.queue = [] if not key else self.queue
        self.cancel = True

    def _loop(self):
        while True:
            with self.lock:
                if not self.queue:
                    self.current = ""
                    return
                self.current = self.queue.pop(0)
            self.cancel, self.error, self.progress = False, "", 0.0
            try:
                self._install(self.current)
            except Exception as e:
                if not self.cancel:
                    self.error = f"{ASSETS[self.current]['label']} : {e}"
                    log_error(f"ia install {self.current}: {e}")
                shutil.rmtree(os.path.join(IA_DIR, self.current + ".part"), ignore_errors=True)

    def _get(self, url, dest, span):
        a, b = span
        last = [0.0, 0]

        def prog(done, total):
            if self.cancel:
                raise RuntimeError("annulé")
            now = time.time()
            if now - last[0] > 0.5:
                self.speed = f"{(done - last[1]) / max(0.01, now - last[0]) / 1024 ** 2:.1f} Mo/s".replace(".", ",")
                last[0], last[1] = now, done
            self.progress = a + (b - a) * (done / total if total else 0)
            self.status = f"{human_size(done)} / {human_size(total)}" if total else human_size(done)
        O.http_download(url, dest, prog, timeout=120)

    def _check(self, a, path):
        """Fichier intact et identique à celui qui a été testé (quand son empreinte est connue)."""
        want = a.get("sha", {}).get(os.path.basename(path))
        if want:
            self.status = "Vérification…"
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for b in iter(lambda: f.read(1 << 20), b""):
                    h.update(b)
            if h.hexdigest() != want:
                raise RuntimeError("Le fichier reçu est abîmé. Relance l'installation.")

    def _install(self, key):
        a = ASSETS[key]
        final = os.path.join(IA_DIR, key)
        tmp = final + ".part"
        if a.get("inplace"):                    # gros moteur : installé directement à sa place, une coupure ne fait rien perdre
            a["custom"](self, final)
            self._verify(key)
            self.progress, self.status, self.speed = 100.0, "Installé", ""
            return
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        if "custom" in a:
            a["custom"](self, tmp)
            shutil.rmtree(final, ignore_errors=True)
            os.replace(tmp, final)
            self._verify(key)
            self.progress, self.status, self.speed = 100.0, "Installé", ""
            return
        steps = (1 if "zip" in a else 0) + len(a.get("files", [])) + len(a.get("extra", []))
        k = 0
        if "zip" in a:
            z = os.path.join(tmp, "paquet.zip")
            self._get(a["zip"], z, (0, 90 / steps))
            self._check(a, z)
            self.status = "Décompression…"
            with zipfile.ZipFile(z) as zf:
                for info in zf.infolist():
                    name = info.filename
                    if T._safe_target(tmp, name) is None:
                        continue
                    if a.get("keep") and "/" in name.strip("/"):
                        parts = name.strip("/").split("/")
                        if len(parts) > 2 and parts[1].startswith("rife") and parts[1] not in a["keep"]:
                            continue
                    zf.extract(info, tmp)
            os.remove(z)
            if not IS_WIN:
                for root, _, fs in os.walk(tmp):
                    for x in fs:
                        if x == a.get("check"):
                            os.chmod(os.path.join(root, x), 0o755)
            k += 1
        for url, name in a.get("files", []) + a.get("extra", []):
            self._get(url, os.path.join(tmp, name), (90 * k / steps, 90 * (k + 1) / steps))
            self._check(a, os.path.join(tmp, name))
            k += 1
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
        self._verify(key)
        self.progress, self.status, self.speed = 100.0, "Installé", ""

    def _verify(self, key):
        """Après l'installation, le modèle doit être reconnu ; sinon on le dit (et on note ce qu'il y a dans le dossier)."""
        if asset_ok(key):
            return
        d = os.path.join(IA_DIR, key)
        found = []
        for root, _, fs in os.walk(d):
            found += [os.path.relpath(os.path.join(root, x), d) for x in fs]
        log_error(f"ia install {key}: pas reconnu après l'installation ; dossier {d} : {found[:40]}")
        raise RuntimeError(BROKEN_TXT if found else "l'installation n'a rien laissé dans le dossier des modèles ("
                           + d + "). Vérifie qu'il reste de la place et que l'antivirus ne bloque pas Moby.")

    def snapshot(self):
        return {"current": self.current, "label": ASSETS[self.current]["label"] if self.current else "",
                "queue": list(self.queue), "progress": round(self.progress, 1), "status": self.status, "speed": self.speed,
                "error": self.error}


INSTALLER = AssetInstaller()


def remove_asset(key):
    if key in ASSETS and key != INSTALLER.current:
        shutil.rmtree(os.path.join(IA_DIR, key), ignore_errors=True)
        _SESS.pop(key, None)
        return True
    return False


# --------------------------------------------------------------------------
# ONNX Runtime (carte graphique si possible)
# --------------------------------------------------------------------------
_SESS = {}
_GPU_KO = [False]                      # la carte a lâché pendant cette session : tout passe au processeur
CPU_ONLY = {"birefnet", "birefnet_lite"} if IS_WIN else set()   # trop lourds pour DirectML (Windows coupe la carte)


def session(key, name=None, cpu=False):
    import onnxruntime as ort
    p = path_of(key, name)
    if key not in _SESS:
        avail = ort.get_available_providers()
        gpu = [] if (cpu or _GPU_KO[0] or key in CPU_ONLY) else \
            [x for x in ("DmlExecutionProvider", "CUDAExecutionProvider", "CoreMLExecutionProvider") if x in avail]
        so = ort.SessionOptions()
        so.log_severity_level = 3
        try:
            _SESS[key] = ort.InferenceSession(p, so, providers=gpu + ["CPUExecutionProvider"])
        except Exception:
            _SESS[key] = ort.InferenceSession(p, so, providers=["CPUExecutionProvider"])
    return _SESS[key]


def run_model(key, feeds):
    """Calcul sur la carte graphique ; si elle échoue, on refait le calcul sur le processeur."""
    s = session(key)
    try:
        return s.run(None, feeds)
    except Exception as e:
        if s.get_providers()[0] == "CPUExecutionProvider":
            raise ToolError(f"Le modèle a échoué : {e!r}"[:300])
        log_error(f"carte graphique abandonnée pour {key}: {e!r}"[:400])
        _GPU_KO[0] = True
        _SESS.clear()
        return session(key, cpu=True).run(None, feeds)


def need(*keys):
    """Lève une erreur claire si un modèle manque (l'interface propose alors de l'installer)."""
    for k in keys:
        if not asset_available(k):
            raise ToolError("Cet outil n'est pas encore disponible sur ce système.")
        if not asset_ok(k):
            raise ToolError(f"Il faut d'abord installer « {ASSETS[k]['label']} » ({ASSETS[k]['size']} Mo) : bouton Installer en haut.")


# ==========================================================================
# Transcription (Whisper)
# ==========================================================================
LANGS = [["auto", "Détection auto"], ["fr", "Français"], ["en", "Anglais"], ["es", "Espagnol"], ["de", "Allemand"],
         ["it", "Italien"], ["pt", "Portugais"], ["ja", "Japonais"], ["ar", "Arabe"]]


def srt_time(ms):
    ms = max(0, int(round(ms)))
    h, r = divmod(ms, 3600000)
    m, r = divmod(r, 60000)
    s, ms = divmod(r, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(path, segs):
    with open(path, "w", encoding="utf-8") as f:
        for i, s in enumerate(segs, 1):
            f.write(f"{i}\n{srt_time(s['start'])} --> {srt_time(s['end'])}\n{s['text'].strip()}\n\n")


def write_vtt(path, segs):
    with open(path, "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n")
        for s in segs:
            f.write(f"{srt_time(s['start']).replace(',', '.')} --> {srt_time(s['end']).replace(',', '.')}\n{s['text'].strip()}\n\n")


def read_subs(path):
    """SRT ou VTT → [{start, end (ms), text}]"""
    txt = open(path, encoding="utf-8-sig", errors="replace").read().replace("\r", "")
    segs = []
    for m in re.finditer(r"(\d+):(\d\d):(\d\d)[,.](\d{3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{3})[^\n]*\n(.*?)(?:\n\n|\Z)", txt, re.S):
        g = [int(x) for x in m.groups()[:8]]
        a = ((g[0] * 60 + g[1]) * 60 + g[2]) * 1000 + g[3]
        b = ((g[4] * 60 + g[5]) * 60 + g[6]) * 1000 + g[7]
        segs.append({"start": a, "end": b, "text": re.sub(r"<[^>]+>", "", m.group(9)).strip()})
    return segs


@tool("transcribe", "Transcription", "video", "Sous-titres automatiques très précis (Whisper), puis éditeur avec la vidéo à côté.",
      accept=("video", "audio"),
      fields=[F("model", "Précision", "seg", "turbo", options=[["turbo", "Très précise (rapide)"], ["large", "Maximale (lente)"]]),
              F("lang", "Langue parlée", "select", "fr", options=LANGS),
              F("maxlen", "Longueur des lignes", "seg", "42", options=[["0", "Phrases entières"], ["42", "Sous-titres (42 car.)"],
                                                                        ["20", "Courtes (TikTok)"]]),
              F("translate", "Traduire en anglais", "toggle", False)],
      note="Le fichier SRT est créé à côté de la vidéo. Ouvre-le ensuite dans l'éditeur pour corriger le texte et les temps.")
def t_transcribe(ctx, f, o):
    model = "whisper_large" if o["model"] == "large" else "whisper_turbo"
    wk = whisper_key()
    need(wk, model)
    exe = path_of(wk)
    inf = vinfo(f)
    tmp = tempfile.mkdtemp(prefix="moby_")
    wav = os.path.join(tmp, "son.wav")
    ctx.ffmpeg(["-i", f, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav], inf["dur"], "Préparation du son…", (0, 6))
    base = os.path.join(tmp, "sortie")
    cmd = [exe, "-m", path_of(model), "-f", wav, "-l", o["lang"], "-oj", "-of", base, "-pp", "-bs", "5", "-bo", "5",
           "-t", str(max(2, (os.cpu_count() or 4) - 1))]
    vad = path_of(wk, "silero-vad.bin")
    if os.path.isfile(vad):
        cmd += ["--vad", "-vm", vad]
    if o["maxlen"] != "0":
        cmd += ["-ml", o["maxlen"], "-sow"]
    if o["translate"]:
        cmd += ["-tr"]

    def parse(line):
        m = re.search(r"progress\s*=\s*(\d+)%", line)
        if m:
            ctx.step(6 + 92 * int(m.group(1)) / 100, f"Transcription… {m.group(1)} %")
    ctx.step(6, "Chargement du modèle…")
    rc, tail = ctx.proc(cmd, cwd=os.path.dirname(exe), parse=parse)
    if rc != 0 or not os.path.isfile(base + ".json"):
        raise ToolError("Whisper a échoué : " + (tail[-1] if tail else f"code {rc}"))
    data = json.load(open(base + ".json", encoding="utf-8", errors="replace"))
    segs = []
    for s in data.get("transcription", []):
        txt = (s.get("text") or "").strip()
        if txt and not re.fullmatch(r"\[.*\]|\(.*\)", txt):
            segs.append({"start": s["offsets"]["from"], "end": s["offsets"]["to"], "text": txt})
    if not segs:
        raise ToolError("Aucune parole détectée.")
    out = ctx.out(f, "", ".srt")
    write_srt(out, segs)
    ctx.add(out)
    shutil.rmtree(tmp, ignore_errors=True)
    ctx.job.report["edit"] = {"media": f, "subs": out}
    tip = " Pour aller bien plus vite, installe le moteur NVIDIA dans la Bibliothèque." if HAS_NVIDIA and wk == "whisper" else ""
    ctx.say(f"{len(segs)} sous-titres · {fmt_t(inf['dur'])} de parole. Ouvre l'éditeur pour les relire." + tip)


@tool("sub_editor", "Éditeur de sous-titres", "video", "Ouvre une vidéo et ses sous-titres pour corriger le texte et les temps.",
      accept=("video", "audio", "sub"), per_file=False, button="Ouvrir l'éditeur",
      note="Ajoute la vidéo (ou le son) et son fichier SRT / VTT. Sans fichier de sous-titres, tu pars d'une page blanche.")
def t_sub_editor(ctx, files, o):
    media = next((x for x in files if T.kind_of(x) in ("video", "audio")), "")
    subs = next((x for x in files if T.kind_of(x) == "sub"), "")
    if not media:
        raise ToolError("Ajoute la vidéo ou le son à sous-titrer.")
    ctx.job.report["edit"] = {"media": media, "subs": subs}
    ctx.say("Éditeur ouvert.")


# ==========================================================================
# Image : détourage, photo produit, gomme magique, agrandir
# ==========================================================================
def _pick_birefnet(q):
    if q == "max" and asset_ok("birefnet"):
        return "birefnet"
    if asset_ok("birefnet_lite"):
        return "birefnet_lite"
    if asset_ok("birefnet"):
        return "birefnet"
    need("birefnet" if q == "max" else "birefnet_lite")


def alpha_mask(img, key):
    import numpy as np
    s = session(key)
    inp = s.get_inputs()[0]
    size = 1024
    x = img.convert("RGB").resize((size, size), Image.BICUBIC)
    a = (np.asarray(x, dtype=np.float32) / 255.0 - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([0.229, 0.224, 0.225], dtype=np.float32)
    a = a.transpose(2, 0, 1)[None].astype(np.float32)
    out = run_model(key, {inp.name: a})[0]
    m = out[0, 0] if out.ndim == 4 else out[0]
    m = 1 / (1 + np.exp(-m)) if (m.min() < 0 or m.max() > 1) else m
    m = (np.clip(m, 0, 1) * 255).astype(np.uint8)
    return Image.fromarray(m).resize(img.size, Image.LANCZOS)


def _refine(mask, edge):
    if edge == "soft":
        return mask.filter(ImageFilter.GaussianBlur(1.2))
    if edge == "hard":
        return mask.point(lambda v: 255 if v > 128 else 0)
    return mask


@tool("remove_bg", "Détourage", "image", "Retire le fond d'une photo, au cheveu près : transparent, couleur, flou ou ombre.",
      accept=("image",),
      fields=[F("quality", "Qualité", "seg", "max", options=[["max", "Maximale"], ["fast", "Rapide"]]),
              F("bg", "Nouveau fond", "seg", "none", options=[["none", "Transparent (PNG)"], ["color", "Couleur"],
                                                              ["blur", "Fond flouté"], ["image", "Une image"]]),
              F("color", "Couleur du fond", "color", "#ffffff", show={"bg": "color"}),
              F("bgimg", "Image de fond", "file", "", accept=["image"], show={"bg": "image"}),
              F("edge", "Bords", "seg", "normal", options=[["soft", "Doux"], ["normal", "Naturels"], ["hard", "Nets (logo)"]]),
              F("shadow", "Ombre portée", "toggle", False),
              F("crop", "Recadrer au plus près du sujet", "toggle", False)])
def t_remove_bg(ctx, f, o):
    key = _pick_birefnet(o["quality"])
    img = T._open_img(f).convert("RGBA")
    ctx.step(15, "Détourage…")
    mask = _refine(alpha_mask(img, key), o["edge"])
    ctx.step(75, "Finition…")
    out_img = _compose(img, mask, o)
    if o["crop"]:
        bb = mask.point(lambda v: 255 if v > 20 else 0).getbbox()
        if bb:
            m = int(max(img.size) * 0.02)
            out_img = out_img.crop((max(0, bb[0] - m), max(0, bb[1] - m), min(img.width, bb[2] + m), min(img.height, bb[3] + m)))
    if o["bg"] == "none":
        out = ctx.out(f, "_détouré", ".png")
        out_img.save(out, optimize=False)
    else:
        out = ctx.out(f, "_nouveau_fond", ".png" if o["bg"] == "none" else ".jpg")
        out_img.convert("RGB").save(out, quality=95)
    ctx.add(out)


def _shadow(mask, size):
    sh = Image.new("L", size, 0)
    m = mask.point(lambda v: int(v * 0.45))
    dy = int(size[1] * 0.015)
    sh.paste(m, (int(size[0] * 0.01), dy))
    return sh.filter(ImageFilter.GaussianBlur(max(4, size[0] // 90)))


def _compose(img, mask, o):
    rgba = img.copy()
    rgba.putalpha(mask)
    if o["bg"] == "none" and not o.get("shadow"):
        return rgba
    if o["bg"] == "color":
        base = Image.new("RGBA", img.size, o["color"])
    elif o["bg"] == "blur":
        base = img.convert("RGBA").filter(ImageFilter.GaussianBlur(max(8, img.width // 60)))
    elif o["bg"] == "image" and o.get("bgimg") and os.path.isfile(o["bgimg"]):
        base = ImageOps.fit(T._open_img(o["bgimg"]).convert("RGBA"), img.size, Image.LANCZOS)
    else:
        base = Image.new("RGBA", img.size, (0, 0, 0, 0))
    if o.get("shadow"):
        sh = _shadow(mask, img.size)
        dark = Image.new("RGBA", img.size, (0, 0, 0, 255))
        dark.putalpha(sh)
        base = Image.alpha_composite(base, dark)
    return Image.alpha_composite(base, rgba)


@tool("product_photo", "Photo produit", "image", "Détoure, centre et pose le produit sur un fond propre, aux formats des boutiques.",
      accept=("image",),
      fields=[F("fmt", "Format", "seg", "square", options=[["square", "Carré 2000 px (Etsy, Shopify)"], ["portrait", "Portrait 4:5 (Instagram)"],
                                                           ["wide", "Paysage 16:9"]]),
              F("bg", "Fond", "seg", "white", options=[["white", "Blanc"], ["light", "Gris clair"], ["color", "Couleur"], ["none", "Transparent"]]),
              F("color", "Couleur", "color", "#f3f2f9", show={"bg": "color"}),
              F("margin", "Marge autour du produit (%)", "number", 10, min=0, max=40, step=1),
              F("shadow", "Ombre douce sous le produit", "toggle", True)])
def t_product_photo(ctx, f, o):
    key = _pick_birefnet("max")
    img = T._open_img(f).convert("RGBA")
    ctx.step(15, "Détourage…")
    mask = alpha_mask(img, key)
    bb = mask.point(lambda v: 255 if v > 24 else 0).getbbox()
    if not bb:
        raise ToolError("Aucun produit trouvé sur la photo.")
    ctx.step(75, "Mise en page…")
    item = img.copy()
    item.putalpha(mask)
    item, m = item.crop(bb), mask.crop(bb)
    W, H = {"square": (2000, 2000), "portrait": (1600, 2000), "wide": (2400, 1350)}[o["fmt"]]
    k = (1 - 2 * float(o["margin"]) / 100)
    r = min(W * k / item.width, H * k / item.height)
    item = item.resize((max(1, int(item.width * r)), max(1, int(item.height * r))), Image.LANCZOS)
    m = m.resize(item.size, Image.LANCZOS)
    bgc = {"white": "#ffffff", "light": "#f2f2f2", "color": o["color"], "none": (0, 0, 0, 0)}[o["bg"]]
    canvas = Image.new("RGBA", (W, H), bgc)
    x, y = (W - item.width) // 2, (H - item.height) // 2
    if o["shadow"]:
        sh = Image.new("L", (W, H), 0)
        ell = Image.new("L", (item.width, max(8, item.height // 12)), 0)
        from PIL import ImageDraw
        ImageDraw.Draw(ell).ellipse((0, 0, ell.width - 1, ell.height - 1), fill=90)
        sh.paste(ell, (x, y + item.height - ell.height // 2))
        sh = sh.filter(ImageFilter.GaussianBlur(max(6, W // 120)))
        dark = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        dark.putalpha(sh)
        canvas = Image.alpha_composite(canvas, dark)
    canvas.alpha_composite(item, (x, y))
    out = ctx.out(f, "_produit", ".png" if o["bg"] == "none" else ".jpg")
    (canvas if o["bg"] == "none" else canvas.convert("RGB")).save(out, quality=95)
    ctx.add(out)


def inpaint(img, mask):
    """Gomme magique (LaMa) : travaille sur la zone autour du masque, à 512 px, puis recolle proprement."""
    import numpy as np
    s = session("lama")
    bb = mask.point(lambda v: 255 if v > 10 else 0).getbbox()
    if not bb:
        raise ToolError("Peins d'abord ce qu'il faut effacer.")
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    side = int(max(w, h) * 1.9) + 32
    side = max(side, 256)
    cx, cy = (bb[0] + bb[2]) // 2, (bb[1] + bb[3]) // 2
    x0 = max(0, min(img.width - side, cx - side // 2)) if img.width > side else 0
    y0 = max(0, min(img.height - side, cy - side // 2)) if img.height > side else 0
    box = (x0, y0, min(img.width, x0 + side), min(img.height, y0 + side))
    crop = img.convert("RGB").crop(box)
    mcrop = mask.crop(box).filter(ImageFilter.MaxFilter(9))
    a = np.asarray(crop.resize((512, 512), Image.LANCZOS), dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    mm = (np.asarray(mcrop.resize((512, 512), Image.NEAREST), dtype=np.float32) > 127).astype(np.float32)[None, None]
    names = [i.name for i in s.get_inputs()]
    feed = {names[0]: a.astype(np.float32), names[1]: mm} if "image" in names[0] else {names[1]: a.astype(np.float32), names[0]: mm}
    res = run_model("lama", feed)[0][0]
    res = res.transpose(1, 2, 0)
    if res.max() <= 1.5:
        res = res * 255
    patch = Image.fromarray(np.clip(res, 0, 255).astype(np.uint8)).resize(crop.size, Image.LANCZOS)
    soft = mcrop.filter(ImageFilter.GaussianBlur(3))
    merged = Image.composite(patch, crop, soft)
    out = img.convert("RGB").copy()
    out.paste(merged, box[:2])
    return out


@tool("erase", "Gomme magique", "image", "Efface un objet, un texte ou une personne : peins dessus, l'IA reconstruit le fond.",
      accept=("image",), multi=False, kind="erase")
def t_erase(ctx, f, o):
    need("lama")
    mask_png = ctx.job.opts.get("_mask")
    if not mask_png:
        raise ToolError("Peins d'abord ce qu'il faut effacer.")
    img = T._open_img(f).convert("RGB")
    mask = Image.open(io.BytesIO(mask_png)).convert("L").resize(img.size, Image.NEAREST)
    ctx.step(20, "Reconstruction du fond…")
    out_img = inpaint(img, mask)
    out = ctx.out(f, "_gommé", ".png" if f.lower().endswith(".png") else ".jpg")
    out_img.save(out, quality=96)
    ctx.add(out)


@tool("upscale_image", "Agrandir", "image", "Agrandit une photo ×2 ou ×4 avec l'IA (Real-ESRGAN), sans flou.",
      accept=("image",), preview=lambda files, o: T.size_rows(files, int(o.get("factor") or 4)),
      fields=[F("factor", "Agrandir", "seg", "4", options=[["2", "× 2"], ["4", "× 4"]]),
              F("model", "Type d'image", "seg", "real", options=[["real", "Photo"], ["anime", "Dessin, illustration"]])],
      note="Utilise le moteur Real-ESRGAN de la Bibliothèque.")
def t_upscale_image(ctx, f, o):
    if not os.path.exists(O.ESRGAN):
        raise ToolError("Installe d'abord Real-ESRGAN depuis la Bibliothèque (45 Mo).")
    tmp = tempfile.mkdtemp(prefix="moby_")
    src = os.path.join(tmp, "in.png")
    T._open_img(f).convert("RGB").save(src)
    dst = os.path.join(tmp, "out.png")
    model = "realesrgan-x4plus-anime" if o["model"] == "anime" else "realesrgan-x4plus"
    ctx.step(10, "Agrandissement…")

    def parse(line):
        m = re.match(r"\s*(\d+(?:[.,]\d+)?)%", line)
        if m:
            ctx.step(10 + 85 * float(m.group(1).replace(",", ".")) / 100)
    rc, tail = ctx.proc([O.ESRGAN, "-i", src, "-o", dst, "-n", model, "-s", "4", "-f", "png"], cwd=O.ESRGAN_DIR, parse=parse)
    if rc != 0 or not os.path.isfile(dst):
        raise ToolError("Real-ESRGAN a échoué : " + (tail[-1] if tail else ""))
    im = Image.open(dst)
    if o["factor"] == "2":
        im = im.resize((im.width // 2, im.height // 2), Image.LANCZOS)
    out = ctx.out(f, f"_x{o['factor']}", ".png")
    im.save(out)
    ctx.add(out)
    shutil.rmtree(tmp, ignore_errors=True)


# ==========================================================================
# Audio : séparer voix / musique, débruiter
# ==========================================================================
def _stft(x, n_fft, hop, win):
    import numpy as np
    pad = n_fft // 2
    x = np.pad(x, (pad, pad), mode="reflect")
    n = 1 + (x.size - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n)[:, None]
    return np.fft.rfft(x[idx] * win, axis=1).T          # (bins, frames)


def _istft(S, n_fft, hop, win, length):
    import numpy as np
    frames = np.fft.irfft(S.T, n=n_fft, axis=1) * win
    n = frames.shape[0]
    out = np.zeros(n_fft + hop * (n - 1))
    wsum = np.zeros_like(out)
    for i in range(n):
        out[i * hop:i * hop + n_fft] += frames[i]
        wsum[i * hop:i * hop + n_fft] += win ** 2
    out /= np.maximum(wsum, 1e-8)
    pad = n_fft // 2
    return out[pad:pad + length]


def separate(ctx, mix):
    """MDX-Net : mix (2, n) à 44,1 kHz → voix (2, n)."""
    import numpy as np
    s = session("mdx_voc")
    n_fft, hop, dim_f, dim_t = 7680, 1024, 3072, 256
    chunk = hop * (dim_t - 1)
    trim = n_fft // 2
    gen = chunk - 2 * trim
    n = mix.shape[1]
    pad = gen - n % gen
    mp = np.concatenate([np.zeros((2, trim)), mix, np.zeros((2, pad)), np.zeros((2, trim))], axis=1)
    win = np.hanning(n_fft + 1)[:-1]
    out = []
    steps = list(range(0, n + pad, gen))
    name_in = s.get_inputs()[0].name
    for k, i in enumerate(steps):
        ctx.step(5 + 85 * k / len(steps), f"Séparation… {int(100 * k / len(steps))} %")
        w = mp[:, i:i + chunk]
        specs = [_stft(w[c], n_fft, hop, win)[:dim_f, :dim_t] for c in range(2)]
        x = np.stack([specs[0].real, specs[0].imag, specs[1].real, specs[1].imag])[None].astype(np.float32)
        y = run_model("mdx_voc", {name_in: x})[0][0]
        full = np.zeros((n_fft // 2 + 1, dim_t), dtype=np.complex128)
        voc = []
        for c in range(2):
            full[:] = 0
            full[:dim_f] = y[2 * c] + 1j * y[2 * c + 1]
            voc.append(_istft(full, n_fft, hop, win, chunk))
        out.append(np.stack(voc)[:, trim:-trim])
    v = np.concatenate(out, axis=1)[:, :n]
    return v * 1.009


STEMS6 = ["drums", "bass", "other", "vocals", "guitar", "piano"]


def stems6(mix, say=None):
    """HT-Demucs 6 sources (Meta, licence MIT) : mix (2, n) à 44,1 kHz → {source: (2, n)}. Morceaux de 7,8 s qui se
    chevauchent d'un quart, fondus linéaires, comme l'export de référence."""
    import numpy as np
    N = 343980
    ov = N // 4
    stride = N - ov
    n = mix.shape[1]
    k = max(1, -(-n // stride))
    w = np.ones(N, dtype=np.float32)
    w[:ov] = np.linspace(0, 1, ov, dtype=np.float32)
    w[-ov:] = np.linspace(1, 0, ov, dtype=np.float32)
    out = np.zeros((6, 2, k * stride + N), dtype=np.float32)
    wt = np.zeros(k * stride + N, dtype=np.float32)
    for i in range(k):
        if say:
            say(100 * i / k, f"Découpage de la prod… {int(100 * i / k)} %")
        a = i * stride
        seg = mix[:, a:a + N].astype(np.float32)
        if seg.shape[1] < N:
            seg = np.pad(seg, ((0, 0), (0, N - seg.shape[1])))
        y = run_model("demucs6", {"mix": seg[None]})[0][0]
        out[:, :, a:a + N] += y * w
        wt[a:a + N] += w
    out = out[:, :, :n] / np.maximum(wt[:n], 1e-8)
    return dict(zip(STEMS6, out))


@tool("separate", "Séparer voix et musique", "audio", "Sort la voix d'un côté et la musique de l'autre (karaoké, sample, remix).",
      accept=("audio", "video"),
      fields=[F("keep", "Garder", "seg", "both", options=[["both", "Les deux"], ["voice", "La voix"], ["music", "La musique"]]),
              F("fmt", "Format", "seg", "wav", options=[["wav", "WAV"], ["flac", "FLAC"], ["mp3", "MP3 320k"]])])
def t_separate(ctx, f, o):
    import numpy as np
    need("mdx_voc")
    ff = ffmpeg_exe()
    ctx.step(2, "Lecture du son…")
    p = subprocess.run([ff, "-v", "error", "-i", f, "-vn", "-ac", "2", "-ar", "44100", "-f", "f32le", "-"], capture_output=True,
                       creationflags=O.NO_WINDOW, timeout=1800)
    mix = np.frombuffer(p.stdout, dtype=np.float32).reshape(-1, 2).T.astype(np.float64)
    if mix.shape[1] < 44100:
        raise ToolError("Son trop court.")
    voc = separate(ctx, mix)
    inst = mix - voc
    ctx.step(92, "Écriture…")
    outs = []
    for kind, data, suf in (("voice", voc, "_voix"), ("music", inst, "_musique")):
        if o["keep"] not in ("both", kind):
            continue
        out = ctx.out(f, suf, "." + o["fmt"])
        raw = np.clip(data.T, -1, 1).astype(np.float32).tobytes()
        enc = {"wav": ["-c:a", "pcm_s24le"], "flac": ["-c:a", "flac"], "mp3": ["-c:a", "libmp3lame", "-b:a", "320k"]}[o["fmt"]]
        q = subprocess.run([ff, "-v", "error", "-y", "-f", "f32le", "-ar", "44100", "-ac", "2", "-i", "-"] + enc + [out], input=raw,
                           capture_output=True, creationflags=O.NO_WINDOW, timeout=1800)
        if q.returncode != 0:
            raise ToolError("Écriture impossible : " + q.stderr.decode(errors="replace")[-200:])
        outs.append(ctx.add(out))


@tool("denoise", "Débruiter", "audio", "Retire le souffle, le vent et les bruits de fond derrière une voix.",
      accept=("audio", "video"),
      fields=[F("strength", "Force", "seg", "normal", options=[["light", "Légère"], ["normal", "Normale"], ["strong", "Forte"]])])
def t_denoise(ctx, f, o):
    need("rnnoise")
    inf = vinfo(f)
    tmp = tempfile.mkdtemp(prefix="moby_")
    shutil.copyfile(path_of("rnnoise"), os.path.join(tmp, "m.rnnn"))
    mix = {"light": 0.6, "normal": 0.85, "strong": 1.0}[o["strength"]]
    # le réseau de débruitage sort parfois des valeurs invalides (NaN) sur des passages de silence numérique : l'encodeur MP3 plante
    # dessus (« el >= 0, psymodel.c »). On les remplace par du silence et on borne le niveau avant l'encodage.
    clean = "aeval=exprs='if(isnan(val(ch))+isinf(val(ch)),0,clip(val(ch),-1,1))':c=same"
    flt = f"arnndn=m=m.rnnn:mix={mix}" + (",afftdn=nf=-25" if o["strength"] == "strong" else "") + ",highpass=f=70," + clean
    if inf["has_video"]:
        out = ctx.out(f, "_débruité")
        args = ["-i", os.path.abspath(f), "-map", "0:v?", "-map", "0:a", "-c:v", "copy", "-af", flt, "-c:a", "aac", "-b:a", "256k", os.path.abspath(out)]
    else:
        e, aa = T.audio_args_for(f)
        out = ctx.out(f, "_débruité", e)
        args = ["-i", os.path.abspath(f), "-vn", "-af", flt] + aa + [os.path.abspath(out)]
    ctx.ffmpeg(args, inf["dur"], "Débruitage…", cwd=tmp)
    ctx.add(out)


# ==========================================================================
# Vidéo : 60 i/s, stabiliser, recadrage vertical
# ==========================================================================
@tool("interpolate", "Fluidifier en 60 i/s", "video", "Crée les images manquantes avec l'IA (RIFE) : mouvements bien plus fluides.",
      accept=("video",),
      fields=[F("fps", "Images par seconde", "seg", "60", options=[["50", "50"], ["60", "60"], ["120", "120 (ralenti possible)"]])],
      note="Utilise beaucoup d'espace disque le temps du calcul (les images sont extraites).")
def t_interpolate(ctx, f, o):
    need("rife")
    exe = path_of("rife")
    inf = vinfo(f)
    if not inf["dur"]:
        raise ToolError("Durée introuvable.")
    tmp = tempfile.mkdtemp(prefix="moby_rife_", dir=O.WORK_DIR if os.path.isdir(O.WORK_DIR) else None)
    a, b = os.path.join(tmp, "in"), os.path.join(tmp, "out")
    os.makedirs(a)
    os.makedirs(b)
    try:
        ctx.ffmpeg(["-i", f, "-fps_mode", "passthrough", os.path.join(a, "%08d.png")], inf["dur"], "Extraction des images…", (0, 15))
        target = int(math.ceil(inf["dur"] * int(o["fps"])))
        model = find(os.path.dirname(exe), "flownet.param")
        mdir = os.path.dirname(model) if model else "rife-v4.6"
        ctx.step(15, "Création des images intermédiaires…")
        stop = [False]

        def watch():
            while not stop[0]:
                n = len(os.listdir(b))
                ctx.job.progress = 15 + 70 * n / max(1, target) / max(1, ctx.n) + 100 * ctx.i / max(1, ctx.n)
                ctx.job.status = f"Images créées : {n} / {target}"
                time.sleep(1)
        w = threading.Thread(target=watch, daemon=True)
        w.start()
        try:
            rc, tail = ctx.proc([exe, "-i", a, "-o", b, "-m", mdir, "-n", str(target), "-f", "%08d.png"], cwd=os.path.dirname(exe))
        finally:
            stop[0] = True
        if rc != 0 or not os.listdir(b):
            raise ToolError("RIFE a échoué : " + (tail[-1] if tail else ""))
        out = ctx.out(f, f"_{o['fps']}ips", ".mp4")
        args = ["-framerate", f"{target / inf['dur']:.6f}", "-i", os.path.join(b, "%08d.png"), "-i", f, "-map", "0:v", "-map", "1:a?",
                "-r", o["fps"]] + video_enc_args("h264", 0) + ["-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", out]
        ctx.ffmpeg(args, inf["dur"], "Encodage…", (85, 100))
        ctx.add(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@tool("slowmo", "Ralenti IA", "video", "Ralenti fluide ×2, ×4 ou ×8 : l'IA (RIFE) invente les images entre les vraies.",
      accept=("video",),
      fields=[F("factor", "Ralentir", "seg", "4", options=[["2", "× 2"], ["4", "× 4"], ["8", "× 8"]]),
              F("audio", "Son", "seg", "none", options=[["none", "Sans son"], ["slow", "Son ralenti (même hauteur)"],
                                                        ["deep", "Son ralenti grave (effet cinéma)"]]),
              F("start", "Début (facultatif)", "time", "", placeholder="0:00"),
              F("end", "Fin (facultatif)", "time", "", placeholder="fin")],
      note="Le mieux : une vidéo filmée à 50 ou 60 i/s, un mouvement net. Choisis un passage court : chaque seconde ralentie ×8 "
           "en crée huit. Utilise beaucoup d'espace disque le temps du calcul.")
def t_slowmo(ctx, f, o):
    need("rife")
    exe = path_of("rife")
    d = T.probe(f)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        raise ToolError("Pas d'image dans ce fichier.")
    a_, _, b_ = (v.get("r_frame_rate") or "25/1").partition("/")
    fps = float(a_) / float(b_ or 1)
    total = float(d.get("format", {}).get("duration") or 0)
    t0 = T.parse_time(o.get("start")) or 0.0
    t1 = T.parse_time(o.get("end")) or total
    if total and (t0 >= total or t1 <= t0):
        raise ToolError("Le début et la fin ne vont pas : vérifie les temps.")
    dur = max(0.04, t1 - t0)
    k = int(o["factor"])
    tmp = tempfile.mkdtemp(prefix="moby_rife_", dir=O.WORK_DIR if os.path.isdir(O.WORK_DIR) else None)
    a, b = os.path.join(tmp, "in"), os.path.join(tmp, "out")
    os.makedirs(a)
    os.makedirs(b)
    try:
        ctx.ffmpeg(["-ss", f"{t0:.3f}", "-i", f, "-t", f"{dur:.3f}", "-fps_mode", "passthrough", os.path.join(a, "%08d.png")],
                   dur, "Extraction des images…", (0, 12))
        n_in = len(os.listdir(a))
        if n_in < 2:
            raise ToolError("Passage trop court.")
        target = n_in * k
        model = find(os.path.dirname(exe), "flownet.param")
        mdir = os.path.dirname(model) if model else "rife-v4.6"
        stop = [False]

        def watch():
            while not stop[0]:
                n = len(os.listdir(b))
                ctx.job.progress = 12 + 76 * n / max(1, target) / max(1, ctx.n) + 100 * ctx.i / max(1, ctx.n)
                ctx.job.status = f"Images inventées : {n} / {target}"
                time.sleep(1)
        w = threading.Thread(target=watch, daemon=True)
        w.start()
        try:
            rc, tail = ctx.proc([exe, "-i", a, "-o", b, "-m", mdir, "-n", str(target), "-f", "%08d.png"], cwd=os.path.dirname(exe))
        finally:
            stop[0] = True
        if rc != 0 or not os.listdir(b):
            raise ToolError("RIFE a échoué : " + (tail[-1] if tail else ""))
        out = ctx.out(f, f"_ralenti_x{k}", ".mp4")
        # même cadence que l'original : la vidéo dure k fois plus longtemps
        args = ["-framerate", f"{fps:.6f}", "-i", os.path.join(b, "%08d.png")]
        if o["audio"] != "none" and any(s.get("codec_type") == "audio" for s in d.get("streams", [])):
            if o["audio"] == "slow":
                af = ",".join(["atempo=0.5"] * {2: 1, 4: 2, 8: 3}[k])
            else:       # plus grave et plus lent, comme une bande ralentie
                af = f"asetrate=48000/{k},aresample=48000"
            args += ["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", f, "-map", "0:v", "-map", "1:a", "-af", af,
                     "-c:a", "aac", "-b:a", "256k"]
        else:
            args += ["-an"]
        args += video_enc_args("h264", 0) + ["-movflags", "+faststart", out]
        ctx.ffmpeg(args, dur * k, "Encodage…", (88, 100))
        ctx.add(out)
        ctx.say(f"{fmt_t(dur)} ralenti ×{k} → {fmt_t(dur * k)}.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@tool("stabilize", "Stabiliser", "video", "Corrige une vidéo tremblée filmée à la main.",
      accept=("video",),
      fields=[F("strength", "Force", "seg", "normal", options=[["light", "Légère"], ["normal", "Normale"], ["strong", "Forte"]]),
              F("zoom", "Zoomer pour cacher les bords", "toggle", True)])
def t_stabilize(ctx, f, o):
    inf = vinfo(f)
    tmp = tempfile.mkdtemp(prefix="moby_")
    sh, sm = {"light": (4, 15), "normal": (6, 30), "strong": (9, 60)}[o["strength"]]
    ctx.ffmpeg(["-i", os.path.abspath(f), "-vf", f"vidstabdetect=shakiness={sh}:accuracy=15:result=t.trf", "-f", "null", "-"],
               inf["dur"], "Analyse des mouvements…", (0, 45), cwd=tmp)
    out = ctx.out(f, "_stable", ".mp4")
    vf = f"vidstabtransform=input=t.trf:smoothing={sm}:optzoom={1 if o['zoom'] else 0}:interpol=bicubic,unsharp=5:5:0.6:3:3:0.3"
    ctx.ffmpeg(["-i", os.path.abspath(f), "-vf", vf] + video_enc_args("h264", 0) + ["-c:a", "copy", "-movflags", "+faststart", os.path.abspath(out)],
               inf["dur"], "Stabilisation…", (45, 100), cwd=tmp)
    ctx.add(out)
    shutil.rmtree(tmp, ignore_errors=True)


@tool("vertical", "Recadrage vertical", "video", "Passe une vidéo en 9:16 pour TikTok, Reels et Shorts, en suivant le visage.",
      accept=("video",),
      fields=[F("follow", "Cadrage", "seg", "face", options=[["face", "Suivre le visage"], ["center", "Centré"]]),
              F("smooth", "Mouvement de caméra", "seg", "normal", options=[["calm", "Très calme"], ["normal", "Normal"], ["fast", "Réactif"]]),
              F("res", "Taille", "seg", "1080", options=[["1080", "1080 × 1920"], ["720", "720 × 1280"]])])
def t_vertical(ctx, f, o):
    import numpy as np
    inf = vinfo(f)
    W, H = inf["w"], inf["h"]
    if not W or not H:
        raise ToolError("Vidéo illisible.")
    cw = min(W, int(H * 9 / 16)) // 2 * 2
    ch = H if cw < W else min(H, int(W * 16 / 9)) // 2 * 2
    outw = int(o["res"])
    outh = outw * 16 // 9
    tmp = tempfile.mkdtemp(prefix="moby_")
    xs = None
    if o["follow"] == "face" and cw < W:
        need("yunet")
        import cv2
        fps_s = 4
        ff = ffmpeg_exe()
        sw = 640
        shh = int(H * sw / W) // 2 * 2
        p = subprocess.Popen([ff, "-v", "error", "-i", f, "-vf", f"fps={fps_s},scale={sw}:{shh}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                             stdout=subprocess.PIPE, creationflags=O.NO_WINDOW)
        det = cv2.FaceDetectorYN.create(path_of("yunet"), "", (sw, shh), 0.6, 0.3, 5000)
        centers = []
        k = 0
        total = max(1, int(inf["dur"] * fps_s))
        while True:
            raw = p.stdout.read(sw * shh * 3)
            if len(raw) < sw * shh * 3:
                break
            fr = np.frombuffer(raw, np.uint8).reshape(shh, sw, 3)
            _, faces = det.detect(fr)
            if faces is not None and len(faces):
                best = max(faces, key=lambda r: r[2] * r[3])
                centers.append((best[0] + best[2] / 2) * W / sw)
            else:
                centers.append(None)
            k += 1
            if k % 8 == 0:
                ctx.step(40 * k / total, "Repérage des visages…")
        p.wait()
        last = W / 2
        vals = []
        for c in centers:
            last = c if c is not None else last
            vals.append(last)
        if vals:
            a = {"calm": 0.08, "normal": 0.18, "fast": 0.35}[o["smooth"]]
            sm, cur = [], vals[0]
            for v in vals:
                if abs(v - cur) > cw * 0.08:
                    cur += a * (v - cur)
                sm.append(cur)
            for _ in range(2):
                sm = [sum(sm[max(0, i - 3):i + 4]) / len(sm[max(0, i - 3):i + 4]) for i in range(len(sm))]
            xs = [int(min(W - cw, max(0, c - cw / 2))) for c in sm]
    if xs:
        cmd = os.path.join(tmp, "c.txt")
        with open(cmd, "w") as fh:
            for i, x in enumerate(xs):
                fh.write(f"{i / 4:.3f} crop x {x};\n")
        vf = f"sendcmd=f=c.txt,crop={cw}:{ch}:{xs[0]}:{(H - ch) // 2},scale={outw}:{outh}:flags=lanczos,setsar=1"
    else:
        vf = f"crop={cw}:{ch}:{(W - cw) // 2}:{(H - ch) // 2},scale={outw}:{outh}:flags=lanczos,setsar=1"
    out = ctx.out(f, "_vertical", ".mp4")
    ctx.ffmpeg(["-i", os.path.abspath(f), "-vf", vf] + video_enc_args("h264", 0) + ["-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart",
                                                                                       os.path.abspath(out)],
               inf["dur"], "Recadrage…", (40 if xs else 0, 100), cwd=tmp)
    ctx.add(out)
    shutil.rmtree(tmp, ignore_errors=True)


# ==========================================================================
# Restauration des visages (YuNet pour trouver les visages, GFPGAN pour les refaire)
# ==========================================================================
FFHQ_5 = [[192.98138, 239.94708], [318.90277, 240.1936], [256.63416, 314.01935], [201.26117, 371.41043], [313.08905, 371.15118]]


def find_faces(bgr, min_size=24):
    """[(score, 5 points (x, y))] sur l'image entière (la détection tourne sur une copie réduite)."""
    import cv2
    import numpy as np
    h, w = bgr.shape[:2]
    sc = min(1.0, 1600 / max(h, w))
    small = cv2.resize(bgr, (max(1, int(w * sc)), max(1, int(h * sc))), interpolation=cv2.INTER_AREA) if sc < 1 else bgr
    det = cv2.FaceDetectorYN.create(path_of("yunet"), "", (small.shape[1], small.shape[0]), 0.6, 0.3, 5000)
    _, faces = det.detect(small)
    out = []
    for r in (faces if faces is not None else []):
        if min(r[2], r[3]) / sc < min_size:
            continue
        pts = np.array(r[4:14], np.float32).reshape(5, 2) / sc
        out.append((float(r[14]), pts))
    return out


def restore_face(bgr, pts, strength):
    """Aligne le visage sur 512 px, le passe dans GFPGAN, puis le recolle avec un masque doux."""
    import cv2
    import numpy as np
    M, _ = cv2.estimateAffinePartial2D(pts, np.array(FFHQ_5, np.float32), method=cv2.LMEDS)
    if M is None:
        return bgr
    crop = cv2.warpAffine(bgr, M, (512, 512), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
    x = crop[:, :, ::-1].astype(np.float32) / 255.0
    x = ((x - 0.5) / 0.5).transpose(2, 0, 1)[None]
    y = run_model("gfpgan", {session("gfpgan").get_inputs()[0].name: x})[0][0]
    y = ((np.clip(y, -1, 1) + 1) / 2 * 255).transpose(1, 2, 0)[:, :, ::-1]
    y = (strength * y + (1 - strength) * crop.astype(np.float32)).clip(0, 255).astype(np.uint8)
    h, w = bgr.shape[:2]
    Mi = cv2.invertAffineTransform(M)
    back = cv2.warpAffine(y, Mi, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    mask = np.zeros((512, 512), np.float32)
    cv2.rectangle(mask, (26, 26), (486, 486), 1.0, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), 14)
    m = cv2.warpAffine(mask, Mi, (w, h), flags=cv2.INTER_LINEAR)[:, :, None]
    return (m * back.astype(np.float32) + (1 - m) * bgr.astype(np.float32)).clip(0, 255).astype(np.uint8)


@tool("face_restore", "Restaurer les visages", "image",
      "Rend nets les visages flous, pixelisés ou abîmés (vieilles photos, captures, photos de groupe).",
      accept=("image",), preview=lambda files, o: T.size_rows(files, 2 if o.get("upscale") else 1),
      fields=[F("strength", "Intensité", "seg", "natural", options=[["light", "Légère"], ["natural", "Naturelle"], ["max", "Maximale"]]),
              F("upscale", "Agrandir la photo ×2 d'abord", "toggle", False)],
      note="Seuls les visages sont refaits : le reste de la photo ne change pas. L'agrandissement ×2 utilise Real-ESRGAN s'il est installé.")
def t_face_restore(ctx, f, o):
    import cv2
    import numpy as np
    need("yunet", "gfpgan")
    im = T._open_img(f)
    alpha = im.getchannel("A") if im.mode in ("RGBA", "LA") else None
    bgr = cv2.cvtColor(np.array(im.convert("RGB")), cv2.COLOR_RGB2BGR)
    if o["upscale"]:
        ctx.step(5, "Agrandissement ×2…")
        if os.path.exists(O.ESRGAN):
            tmp = tempfile.mkdtemp(prefix="moby_")
            cv2.imwrite(os.path.join(tmp, "in.png"), bgr)
            rc, _ = ctx.proc([O.ESRGAN, "-i", os.path.join(tmp, "in.png"), "-o", os.path.join(tmp, "out.png"), "-n", "realesrgan-x4plus",
                              "-s", "4", "-f", "png"], cwd=O.ESRGAN_DIR)
            big = cv2.imread(os.path.join(tmp, "out.png")) if rc == 0 else None
            shutil.rmtree(tmp, ignore_errors=True)
            bgr = cv2.resize(big, (bgr.shape[1] * 2, bgr.shape[0] * 2), interpolation=cv2.INTER_AREA) if big is not None else \
                cv2.resize(bgr, (bgr.shape[1] * 2, bgr.shape[0] * 2), interpolation=cv2.INTER_LANCZOS4)
        else:
            bgr = cv2.resize(bgr, (bgr.shape[1] * 2, bgr.shape[0] * 2), interpolation=cv2.INTER_LANCZOS4)
        if alpha is not None:
            alpha = alpha.resize((bgr.shape[1], bgr.shape[0]), Image.LANCZOS)
    ctx.step(30, "Recherche des visages…")
    faces = find_faces(bgr)
    if not faces:
        raise ToolError("Aucun visage trouvé sur cette image.")
    k = {"light": 0.5, "natural": 0.8, "max": 1.0}[o["strength"]]
    for i, (_, pts) in enumerate(faces):
        ctx.check()
        ctx.step(35 + 60 * i / len(faces), f"Visage {i + 1} sur {len(faces)}…")
        bgr = restore_face(bgr, pts, k)
    res = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    if alpha is not None:
        res.putalpha(alpha)
    ext = os.path.splitext(f)[1].lower()
    out = ctx.out(f, "_visages", ext if ext in (".jpg", ".jpeg", ".png", ".webp") and not (alpha is not None and ext in (".jpg", ".jpeg")) else ".png")
    if out.lower().endswith((".jpg", ".jpeg")):
        res.convert("RGB").save(out, quality=95)
    else:
        res.save(out)
    ctx.add(out)
    ctx.say(f"{len(faces)} visage{'s' if len(faces) > 1 else ''} restauré{'s' if len(faces) > 1 else ''}.")



# --------------------------------------------------------------------------
# LibreOffice (documents) : installé dans le dossier de Moby, rien n'est ajouté au système
# --------------------------------------------------------------------------
LO_ROOT = "https://download.documentfoundation.org/libreoffice/stable/"


def _lo_version():
    html = O.http_get(LO_ROOT, timeout=30).decode("utf-8", "replace")
    vers = set(re.findall(r'href="(\d+\.\d+\.\d+)/"', html))
    if not vers:
        raise RuntimeError("version de LibreOffice introuvable")
    return max(vers, key=lambda v: tuple(int(x) for x in v.split(".")))


def _dir_mb(d):
    n = 0
    for root, _, fs in os.walk(d):
        for x in fs:
            try:
                n += os.path.getsize(os.path.join(root, x))
            except OSError:
                pass
    return n / 1024 ** 2


def _install_lo(inst, tmp):
    ver = _lo_version()
    if IS_WIN:
        msi = os.path.join(tmp, "lo.msi")
        inst._get(f"{LO_ROOT}{ver}/win/x86_64/LibreOffice_{ver}_Win_x86-64.msi", msi, (0, 30))
        target = os.path.join(tmp, "lo")
        # « installation administrative » : simple extraction des fichiers, sans droits administrateur
        p = subprocess.Popen(f'msiexec /a "{msi}" /qn TARGETDIR="{target}"', creationflags=O.NO_WINDOW)
        t0 = time.time()
        while p.poll() is None:
            if inst.cancel:
                O.kill_tree(p)
                raise RuntimeError("annulé")
            time.sleep(3)
            done = max(_dir_mb(target) / 1550, (time.time() - t0) / 330)   # environ 5 minutes sur un PC récent
            inst.progress = min(97.0, 30 + 67 * done)
            inst.status, inst.speed = f"Décompression… version {ver} (quelques minutes)", ""
        if p.returncode != 0 or not find(target, "soffice.com"):
            raise RuntimeError(f"extraction impossible (code {p.returncode})")
        try:
            os.remove(os.path.join(target, "lo.msi"))
        except OSError:
            pass
        os.remove(msi)
    elif IS_MAC:
        import platform
        arch = "aarch64" if platform.machine() == "arm64" else "x86_64"
        dmg = os.path.join(tmp, "lo.dmg")
        inst._get(f"{LO_ROOT}{ver}/mac/{arch}/LibreOffice_{ver}_MacOS_{arch}.dmg", dmg, (0, 70))
        inst.status, inst.speed = "Copie de LibreOffice…", ""
        mnt = os.path.join(tmp, "mnt")
        os.makedirs(mnt, exist_ok=True)
        subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noverify", "-mountpoint", mnt, dmg], check=True,
                       capture_output=True)
        try:
            app = next((os.path.join(mnt, x) for x in os.listdir(mnt) if x.endswith(".app")), "")
            subprocess.run(["ditto", app, os.path.join(tmp, "LibreOffice.app")], check=True, capture_output=True)
        finally:
            subprocess.run(["hdiutil", "detach", mnt, "-force"], capture_output=True)
        os.remove(dmg)
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", os.path.join(tmp, "LibreOffice.app")], capture_output=True)
    else:
        raise RuntimeError("non disponible sur ce système")


WRITER = (".doc", ".docx", ".odt", ".rtf", ".txt", ".htm", ".html", ".wpd")
CALC = (".xls", ".xlsx", ".ods", ".csv")
IMPRESS = (".ppt", ".pptx", ".odp", ".pps", ".ppsx")
LO_TARGETS = {"pdf": "pdf", "docx": "docx", "xlsx": "xlsx", "pptx": "pptx", "txt": "txt:Text (encoded):UTF8",
              "epub": "epub", "csv": "csv:Text - txt - csv (StarCalc):44,34,UTF8", "odt": "odt", "ods": "ods", "odp": "odp"}


def lo_convert(ctx, src, fmt, infilter=None, span=(5, 98)):
    need("libreoffice")
    exe = path_of("libreoffice")
    from pathlib import Path
    prof = Path(IA_DIR, "libreoffice-profil").resolve().as_uri()
    out_dir = tempfile.mkdtemp(prefix="moby_")
    cmd = [exe, "--headless", "--norestore", "--nologo", "--nodefault", "--nolockcheck", f"-env:UserInstallation={prof}"]
    if infilter:
        cmd.append(f"--infilter={infilter}")
    cmd += ["--convert-to", LO_TARGETS[fmt], "--outdir", out_dir, os.path.abspath(src)]
    ctx.step(span[0], "Conversion… (le premier lancement de LibreOffice prend un peu plus de temps)")
    rc, tail = ctx.proc(cmd, cwd=os.path.dirname(exe))
    made = [os.path.join(out_dir, x) for x in os.listdir(out_dir)]
    if not made:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise ToolError("LibreOffice n'a pas pu convertir ce fichier" + (f" : {tail[-1]}" if tail else "."))
    out = ctx.out(src, "", "." + fmt)
    shutil.move(made[0], out)
    shutil.rmtree(out_dir, ignore_errors=True)
    ctx.step(span[1])
    return ctx.add(out)


def _doc_kind(f):
    e = os.path.splitext(f)[1].lower()
    return "writer" if e in WRITER else "calc" if e in CALC else "impress" if e in IMPRESS else "pdf" if e == ".pdf" else ""


@tool("doc_convert", "Documents", "convert", "Convertit Word, Excel, PowerPoint, OpenDocument et PDF entre eux (avec LibreOffice).",
      accept=("office", "pdf"),
      fields=[F("to", "Convertir en", "seg", "pdf", options=[["pdf", "PDF"], ["word", "Word"], ["excel", "Excel"], ["ppt", "PowerPoint"],
                                                              ["open", "OpenDocument"], ["txt", "Texte"], ["epub", "EPUB"]])],
      note="Word, texte et EPUB pour les documents ; Excel et CSV pour les tableurs ; PowerPoint pour les présentations. "
           "Un PDF peut devenir un document Word modifiable.")
def t_doc_convert(ctx, f, o):
    k = _doc_kind(f)
    to = o["to"]
    table = {"writer": {"pdf": "pdf", "word": "docx", "open": "odt", "txt": "txt", "epub": "epub"},
             "calc": {"pdf": "pdf", "excel": "xlsx", "open": "ods", "txt": "csv"},
             "impress": {"pdf": "pdf", "ppt": "pptx", "open": "odp"},
             "pdf": {"word": "docx", "open": "odt"}}
    fmt = table.get(k, {}).get(to)
    if not fmt:
        ok = ", ".join({"pdf": "PDF", "word": "Word", "excel": "Excel", "ppt": "PowerPoint", "open": "OpenDocument", "txt": "Texte",
                        "epub": "EPUB"}[x] for x in table.get(k, {}))
        what = {"writer": "Un document texte", "calc": "Un tableur", "impress": "Une présentation", "pdf": "Un PDF"}.get(k, "Ce fichier")
        raise ToolError(f"{what} peut devenir : {ok}.")
    if os.path.splitext(f)[1].lower() == "." + fmt:
        raise ToolError("Le fichier est déjà dans ce format.")
    lo_convert(ctx, f, fmt, infilter="writer_pdf_import" if k == "pdf" else None)


@tool("office_pdf", "Bureautique vers PDF", "pdf", "Transforme des documents Word, Excel ou PowerPoint en PDF, mise en page comprise.",
      accept=("office",), button="Convertir en PDF")
def t_office_pdf(ctx, f, o):
    lo_convert(ctx, f, "pdf")


@tool("pdf_word", "PDF vers Word", "pdf", "Rend un PDF modifiable dans Word ou LibreOffice.",
      accept=("pdf",),
      fields=[F("fmt", "Format", "seg", "docx", options=[["docx", "Word (DOCX)"], ["odt", "OpenDocument (ODT)"]])],
      note="Le texte et la mise en page sont gardés au mieux. Pour un PDF scanné (une photo de page), passe d'abord par « Lire un scan ».")
def t_pdf_word(ctx, f, o):
    lo_convert(ctx, f, o["fmt"], infilter="writer_pdf_import")


# ==========================================================================
# Traduction de sous-titres (NLLB-200, hors ligne)
# ==========================================================================
NLLB_LANGS = [["fr", "Français", "fra_Latn"], ["en", "Anglais", "eng_Latn"], ["es", "Espagnol", "spa_Latn"],
              ["de", "Allemand", "deu_Latn"], ["it", "Italien", "ita_Latn"], ["pt", "Portugais", "por_Latn"],
              ["nl", "Néerlandais", "nld_Latn"], ["pl", "Polonais", "pol_Latn"], ["ru", "Russe", "rus_Cyrl"],
              ["uk", "Ukrainien", "ukr_Cyrl"], ["tr", "Turc", "tur_Latn"], ["ar", "Arabe", "arb_Arab"],
              ["ja", "Japonais", "jpn_Jpan"], ["ko", "Coréen", "kor_Hang"], ["zh", "Chinois", "zho_Hans"],
              ["hi", "Hindi", "hin_Deva"], ["vi", "Vietnamien", "vie_Latn"], ["id", "Indonésien", "ind_Latn"]]
_NLLB_CODE = {a: c for a, _, c in NLLB_LANGS}
_TR = {}


def _translator(key):
    if key not in _TR:
        try:
            import ctranslate2
            import sentencepiece as spm
        except Exception:
            raise ToolError("Le module de traduction manque dans cette version de Moby.")
        d = os.path.dirname(path_of(key))
        tr = None
        try:
            if ctranslate2.get_cuda_device_count() > 0:
                tr = ctranslate2.Translator(d, device="cuda", compute_type="int8_float16")
        except Exception:
            tr = None
        if tr is None:
            tr = ctranslate2.Translator(d, device="cpu", compute_type="int8", intra_threads=max(2, (os.cpu_count() or 4) - 1))
        _TR.clear()
        _TR[key] = (tr, spm.SentencePieceProcessor(model_file=os.path.join(d, "sentencepiece.bpe.model")))
    return _TR[key]


def translate_lines(ctx, key, lines, src, dst, span=(5, 95)):
    """Traduit une liste de phrases, par paquets, avec progression."""
    tr, sp = _translator(key)
    s_code, d_code = _NLLB_CODE[src], _NLLB_CODE[dst]
    out = [""] * len(lines)
    todo = [i for i, t in enumerate(lines) if t.strip()]
    for k in range(0, len(todo), 16):
        ctx.check()
        idx = todo[k:k + 16]
        toks = [[s_code] + sp.encode(lines[i], out_type=str)[:400] + ["</s>"] for i in idx]
        try:
            res = tr.translate_batch(toks, target_prefix=[[d_code]] * len(toks), beam_size=4, max_decoding_length=300,
                                     repetition_penalty=1.1)
        except RuntimeError as e:
            if "cuda" not in str(e).lower() and "cublas" not in str(e).lower():
                raise
            _TR.clear()                                    # la carte refuse : on repasse sur le processeur
            import ctranslate2
            d = os.path.dirname(path_of(key))
            _TR[key] = (ctranslate2.Translator(d, device="cpu", compute_type="int8"), sp)
            tr = _TR[key][0]
            res = tr.translate_batch(toks, target_prefix=[[d_code]] * len(toks), beam_size=4, max_decoding_length=300,
                                     repetition_penalty=1.1)
        for i, r in zip(idx, res):
            hyp = [t for t in r.hypotheses[0] if t != d_code]
            out[i] = sp.decode(hyp).strip()
        a, b = span
        ctx.step(a + (b - a) * min(1, (k + 16) / max(1, len(todo))), f"Traduction… {min(len(todo), k + 16)}/{len(todo)}")
    return out


def _wrap(text, width=42):
    """Coupe une réplique en deux lignes équilibrées si elle est trop longue."""
    text = " ".join(text.split())
    if len(text) <= width or " " not in text:
        return text
    mid = len(text) // 2
    cuts = [i for i, c in enumerate(text) if c == " "]
    i = min(cuts, key=lambda c: abs(c - mid))
    return text[:i] + "\n" + text[i + 1:]


@tool("sub_translate", "Traduire des sous-titres", "video",
      "Traduit un fichier de sous-titres dans une autre langue, sur ton ordinateur (aucun envoi sur Internet).",
      accept=("sub",),
      fields=[F("src", "Langue des sous-titres", "select", "en", options=[[a, b] for a, b, _ in NLLB_LANGS]),
              F("dst", "Traduire en", "select", "fr", options=[[a, b] for a, b, _ in NLLB_LANGS]),
              F("model", "Qualité", "seg", "fast", options=[["fast", "Rapide"], ["best", "Plus naturelle"]]),
              F("fmt", "Format", "seg", "same", options=[["same", "Comme l'original"], ["srt", "SRT"], ["vtt", "VTT"]])],
      note="Le minutage est conservé à l'identique. Tu peux relire la traduction dans l'éditeur de sous-titres.")
def t_sub_translate(ctx, f, o):
    if o["src"] == o["dst"]:
        raise ToolError("Choisis une langue d'arrivée différente de celle des sous-titres.")
    key = "nllb_big" if o["model"] == "best" else "nllb"
    need(key)
    ext = os.path.splitext(f)[1].lower()
    src = f
    tmp = None
    if ext in (".ass", ".ssa"):
        tmp = tempfile.mkdtemp(prefix="moby_")
        src = os.path.join(tmp, "subs.srt")
        ctx.ffmpeg(["-i", f, src], 0, "Lecture des sous-titres…", (0, 3))
    segs = read_subs(src)
    if not segs:
        raise ToolError("Aucun sous-titre lisible dans ce fichier.")
    ctx.step(4, "Chargement du modèle de traduction…")
    lines = [" ".join(s["text"].split()) for s in segs]
    done = translate_lines(ctx, key, lines, o["src"], o["dst"], (5, 96))
    for s, t in zip(segs, done):
        s["text"] = _wrap(t or s["text"])
    fmt = o["fmt"] if o["fmt"] != "same" else ("vtt" if ext == ".vtt" else "srt")
    out = ctx.out(f, "." + o["dst"], "." + fmt)
    (write_vtt if fmt == "vtt" else write_srt)(out, segs)
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    ctx.add(out)
    ctx.say(f"{len(segs)} sous-titres traduits ({dict((a, b) for a, b, _ in NLLB_LANGS)[o['src']]} → "
            f"{dict((a, b) for a, b, _ in NLLB_LANGS)[o['dst']]}).")


_WH = ["whisper_gpu", "whisper"] if HAS_NVIDIA else ["whisper"]
NEEDS = {"transcribe": [_WH, ["whisper_turbo", "whisper_large"]], "remove_bg": [["birefnet", "birefnet_lite"]],
         "product_photo": [["birefnet", "birefnet_lite"]], "erase": [["lama"]], "separate": [["mdx_voc"]], "denoise": [["rnnoise"]],
         "interpolate": [["rife"]], "slowmo": [["rife"]], "vertical": [["yunet"]],
         "sub_translate": [["nllb", "nllb_big"]], "face_restore": [["yunet"], ["gfpgan"]],
         "doc_convert": [["libreoffice"]], "office_pdf": [["libreoffice"]], "pdf_word": [["libreoffice"]]}


def needs_for(tid):
    """[{keys, missing, label, size, available}] pour l'interface."""
    out = []
    for group in NEEDS.get(tid, []):
        ok = any(asset_ok(k) for k in group)
        k0 = group[0]
        out.append({"keys": group, "ok": ok, "install": k0, "broken": not ok and asset_broken(k0), "label": ASSETS[k0]["label"], "size": ASSETS[k0]["size"],
                    "available": asset_available(k0), "installing": k0 == INSTALLER.current or k0 in INSTALLER.queue})
    return out
