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

IA_DIR = os.path.join(DEP_DIR, "ia")
HAS_NVIDIA = bool(shutil.which("nvidia-smi")) if IS_WIN else False

# --------------------------------------------------------------------------
# Modèles téléchargeables
# --------------------------------------------------------------------------
WHISPER_REL = "https://github.com/ggml-org/whisper.cpp/releases/download/b5454/"
ASSETS = {
    "whisper": {"label": "Moteur de transcription (whisper.cpp)", "size": 290 if HAS_NVIDIA else 22,
                "desc": "Fait tourner Whisper" + (" sur ta carte NVIDIA." if HAS_NVIDIA else " sur le processeur."),
                "zip": WHISPER_REL + ("whisper-bin-win-cuda-11.8.0-x64.zip" if HAS_NVIDIA else "whisper-blas-bin-x64.zip"),
                "extra": [("https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin", "silero-vad.bin")],
                "check": "whisper-cli.exe", "os": ["win"]},
    "whisper_turbo": {"label": "Whisper large-v3 turbo", "size": 874, "group": "Transcription",
                      "desc": "Transcription très précise et rapide (conseillé).",
                      "files": [("https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q8_0.bin", "ggml-large-v3-turbo-q8_0.bin")],
                      "os": ["win"]},
    "whisper_large": {"label": "Whisper large-v3", "size": 3100, "group": "Transcription",
                      "desc": "La plus précise, environ 3 fois plus lente.",
                      "files": [("https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3.bin", "ggml-large-v3.bin")],
                      "os": ["win"]},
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
    "rnnoise": {"label": "RNNoise (débruitage de la voix)", "size": 1, "group": "Audio",
                "desc": "Retire le souffle, le vent et les bruits de fond derrière une voix.",
                "files": [("https://raw.githubusercontent.com/GregorR/rnnoise-models/master/somnolent-hogwash-2018-09-01/sh.rnnn", "sh.rnnn")]},
    "rife": {"label": "RIFE (images intermédiaires)", "size": 430, "group": "Vidéo",
             "desc": "Rend une vidéo fluide en 60 images par seconde.",
             "zip": "https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-"
                    + ("windows" if IS_WIN else "macos" if IS_MAC else "ubuntu") + ".zip",
             "keep": ["rife-v4.6"], "check": "rife-ncnn-vulkan" + (".exe" if IS_WIN else "")},
    "yunet": {"label": "YuNet (détection des visages)", "size": 1, "group": "Vidéo",
              "desc": "Repère les visages pour le recadrage vertical.",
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


def assets_state():
    out = []
    for k, a in ASSETS.items():
        if not asset_available(k):
            continue
        d = os.path.join(IA_DIR, k)
        out.append({"key": k, "label": a["label"], "desc": a["desc"], "size": f"{a['size']} Mo" if a["size"] < 1000 else f"{a['size'] / 1000:.1f} Go".replace(".", ","),
                    "group": a.get("group", "Moteurs"), "installed": asset_ok(k),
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

    def _install(self, key):
        a = ASSETS[key]
        final = os.path.join(IA_DIR, key)
        tmp = final + ".part"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp, exist_ok=True)
        steps = (1 if "zip" in a else 0) + len(a.get("files", [])) + len(a.get("extra", []))
        k = 0
        if "zip" in a:
            z = os.path.join(tmp, "paquet.zip")
            self._get(a["zip"], z, (0, 90 / steps))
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
            k += 1
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
        self.progress, self.status, self.speed = 100.0, "Installé", ""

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
    need("whisper", model)
    exe = path_of("whisper")
    inf = vinfo(f)
    tmp = tempfile.mkdtemp(prefix="moby_")
    wav = os.path.join(tmp, "son.wav")
    ctx.ffmpeg(["-i", f, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav], inf["dur"], "Préparation du son…", (0, 6))
    base = os.path.join(tmp, "sortie")
    cmd = [exe, "-m", path_of(model), "-f", wav, "-l", o["lang"], "-oj", "-of", base, "-pp", "-bs", "5", "-bo", "5",
           "-t", str(max(2, (os.cpu_count() or 4) - 1))]
    vad = path_of("whisper", "silero-vad.bin")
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
    ctx.say(f"{len(segs)} sous-titres · {fmt_t(inf['dur'])} de parole. Ouvre l'éditeur pour les relire.")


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
      accept=("image",),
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
    flt = f"arnndn=m=m.rnnn:mix={mix}" + (",afftdn=nf=-25" if o["strength"] == "strong" else "") + ",highpass=f=70"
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


NEEDS = {"transcribe": [["whisper"], ["whisper_turbo", "whisper_large"]], "remove_bg": [["birefnet", "birefnet_lite"]],
         "product_photo": [["birefnet", "birefnet_lite"]], "erase": [["lama"]], "separate": [["mdx_voc"]], "denoise": [["rnnoise"]],
         "interpolate": [["rife"]], "vertical": [["yunet"]]}


def needs_for(tid):
    """[{keys, missing, label, size, available}] pour l'interface."""
    out = []
    for group in NEEDS.get(tid, []):
        ok = any(asset_ok(k) for k in group)
        k0 = group[0]
        out.append({"keys": group, "ok": ok, "install": k0, "label": ASSETS[k0]["label"], "size": ASSETS[k0]["size"],
                    "available": asset_available(k0), "installing": k0 == INSTALLER.current or k0 in INSTALLER.queue})
    return out
