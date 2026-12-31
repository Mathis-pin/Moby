# -*- coding: utf-8 -*-
"""
Moteur de la boîte à outils : téléchargement, conversion, upscaling, installation des moteurs IA,
mises à jour. Aucune interface ici : voir interface.py.

- File d'attente avec téléchargements simultanés
- Historique consultable
- Upscaling vidéo IA (Real-ESRGAN + modèles Nomos, UltraSharp…, ou SeedVR2 via ComfyUI), mélange de deux
  modèles, aperçu sur 3 images avec finition réglable en direct (force de l'IA, couleurs d'origine,
  protection des flous, grain…), sortie H.264 / H.265 10 bits / ProRes
- Mises à jour automatiques de yt-dlp et ffmpeg, vérifiées (SHA-256) et testées
  avant installation, avec sauvegarde et retour arrière possible.
"""
import os
import sys
import re
import glob
import json
import socket
import time
import uuid
import random
import shutil
import hashlib
import tempfile
import zipfile
import contextlib
import threading
import collections
import subprocess
import urllib.request
import ssl
from datetime import datetime, timezone

import urllib.parse

try:
    from PIL import Image
    HAS_PIL = True
except Exception:
    HAS_PIL = False

APP_NAME = "Moby"
APP_VERSION = "1.12.0"

# --------------------------------------------------------------------------
# Chemins
# --------------------------------------------------------------------------
IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
EXE = ".exe" if IS_WIN else ""


def _in_store_package():
    """Vrai quand Moby tourne en version Microsoft Store (paquet MSIX) : c'est alors le Store qui gère les mises à jour."""
    if not IS_WIN:
        return False
    try:
        import ctypes
        n = ctypes.c_uint32(0)
        # 15700 = APPMODEL_ERROR_NO_PACKAGE ; 122 = tampon trop petit, donc il y a bien un paquet
        return ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), None) == 122
    except Exception:
        return False


IS_STORE = _in_store_package()


def _store_data_dir():
    """Dossier de données propre au paquet Store (…\\Packages\\<famille>\\LocalCache\\Moby).
    On l'utilise directement : l'Explorateur et les autres programmes le voient tel quel, sans la redirection
    que Windows applique aux applis empaquetées qui écrivent dans %LOCALAPPDATA%."""
    try:
        import ctypes
        n = ctypes.c_uint32(256)
        buf = ctypes.create_unicode_buffer(256)
        if ctypes.windll.kernel32.GetCurrentPackageFamilyName(ctypes.byref(n), buf) == 0 and buf.value:
            return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Packages", buf.value, "LocalCache", "Moby")
    except Exception:
        pass
    return ""

if getattr(sys, "frozen", False):
    ROOT_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", ROOT_DIR)
else:
    ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
    RES_DIR = ROOT_DIR

# Sur Mac, l'appli (.app) n'écrit rien dans son propre paquet : outils, modèles et réglages vont dans
# ~/Library/Application Support/Moby, les téléchargements dans ~/Downloads/Moby.
# Sous Windows, l'appli compilée garde tout dans %LOCALAPPDATA%\Moby : même si l'exe est copié ou retéléchargé
# ailleurs, il retrouve les mêmes réglages, outils et modèles (rien n'est installé en double).
if IS_MAC and getattr(sys, "frozen", False):
    DATA_DIR = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Moby")
    DOWNLOAD_DEFAULT = os.path.join(os.path.expanduser("~"), "Downloads", "Moby")
elif IS_STORE and _store_data_dir():
    DATA_DIR = _store_data_dir()                          # version Microsoft Store
    DOWNLOAD_DEFAULT = os.path.join(os.path.expanduser("~"), "Downloads", "Moby")
elif IS_WIN and getattr(sys, "frozen", False):
    DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Moby")
    DOWNLOAD_DEFAULT = os.path.join(os.path.expanduser("~"), "Downloads", "Moby")
    _old = os.path.join(ROOT_DIR, "Dependances")          # anciennes versions : données à côté de l'exe
    if os.path.isdir(_old) and not os.path.isdir(os.path.join(DATA_DIR, "Dependances")):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            shutil.move(_old, os.path.join(DATA_DIR, "Dependances"))
        except Exception:
            pass
else:
    DATA_DIR = ROOT_DIR
    DOWNLOAD_DEFAULT = os.path.join(ROOT_DIR, "Téléchargement")

DEP_DIR = os.path.join(DATA_DIR, "Dependances")

# Les gros modèles d'IA (plusieurs Go) peuvent être rangés sur un autre disque : Paramètres → Dossier des modèles.
PLACE_PATH = os.path.join(DEP_DIR, "emplacement.json")
HEAVY = ("ia", "seedvr2")                       # dossiers concernés
MODELS_LOST = ""                                # disque choisi mais débranché


def _models_dir():
    global MODELS_LOST
    try:
        with open(PLACE_PATH, encoding="utf-8") as f:
            d = json.load(f).get("models") or ""
    except (OSError, ValueError, AttributeError):
        return DEP_DIR
    if d and os.path.isdir(d):
        return d
    MODELS_LOST = d
    return DEP_DIR


MODELS_DIR = _models_dir()
CONFIG_PATH = os.path.join(DEP_DIR, "config.json")
HISTORY_PATH = os.path.join(DEP_DIR, "historique.json")
UPDATE_LOG_PATH = os.path.join(DEP_DIR, "mises_a_jour.json")
ERROR_LOG_PATH = os.path.join(DEP_DIR, "erreurs.log")
LEGACY_LOG = os.path.join(DEP_DIR, "downloads.log")
YTDLP = os.path.join(DEP_DIR, "yt-dlp" + EXE)
YTDLP_ASSET = "yt-dlp.exe" if IS_WIN else ("yt-dlp_macos" if IS_MAC else "yt-dlp")
FFMPEG_DIR = os.path.join(DEP_DIR, "ffmpeg")
FFMPEG = os.path.join(FFMPEG_DIR, "ffmpeg" + EXE)
FFPROBE = os.path.join(FFMPEG_DIR, "ffprobe" + EXE)
ESRGAN_DIR = os.path.join(DEP_DIR, "realesrgan-ncnn-vulkan-20220424-" + ("macos" if IS_MAC else "windows"))
ESRGAN = os.path.join(ESRGAN_DIR, "realesrgan-ncnn-vulkan" + EXE)
ESRGAN_MODELS_DIR = os.path.join(ESRGAN_DIR, "models")
ICON_PATH = os.path.join(RES_DIR, "moby.ico")

YTDLP_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
FFMPEG_VERSION_URL = "https://www.gyan.dev/ffmpeg/builds/release-version"
FFMPEG_ZIP_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
# Mac : versions officielles signées de martin-riedl.de (le lien « latest » redirige vers la version du jour)
FFMPEG_MAC_URL = "https://ffmpeg.martin-riedl.de/redirect/latest/macos/{arch}/release/{name}.zip"

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CHILD_ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v")

# --------------------------------------------------------------------------
# Couleurs / polices
# --------------------------------------------------------------------------


KIND_LABELS = {"video": "Vidéo", "audio": "Audio", "film": "Film"}
KIND_KEYS = {v: k for k, v in KIND_LABELS.items()}
AUDIO_FORMATS = ["MP3", "M4A", "WAV", "FLAC"]
VIDEO_FORMATS = ["MP4", "MKV", "WebM"]
QUALITY_LABELS = {
    "max": "Maximale", "2160": "2160p (4K)", "1440": "1440p",
    "1080": "1080p", "720": "720p", "480": "480p",
}
QUALITY_KEYS = {v: k for k, v in QUALITY_LABELS.items()}
BROWSERS = ["Aucun", "Firefox", "Chrome", "Edge", "Brave", "Opera", "Vivaldi", "Chromium"]
INTERVALS = {"Toutes les heures": 1, "Toutes les 6 heures": 6, "Une fois par jour": 24}
DELAYS = {"Installer dès la sortie": 0, "Attendre 24 h après la sortie": 24,
          "Attendre 72 h après la sortie": 72}


# --------------------------------------------------------------------------
# Upscaling : modèles IA (format NCNN, lus par realesrgan-ncnn-vulkan)
# --------------------------------------------------------------------------
# Les modèles de la communauté (Nomos, UltraSharp…) sont hébergés par le projet
# Upscayl. Chaque fichier téléchargé est vérifié (taille + SHA-256).
UPSCAYL_CUSTOM = "https://raw.githubusercontent.com/upscayl/custom-models/main/models/"
UPSCAYL_MAIN = "https://raw.githubusercontent.com/upscayl/upscayl/main/resources/models/"
SPEED_LABELS = {1: "rapide", 2: "lent", 3: "très lent"}


def _mf(name, size_bin, sha_bin, size_par, sha_par):
    return {f"{name}.bin": (size_bin, sha_bin), f"{name}.param": (size_par, sha_par)}


_RRDB_PARAM = (108039, "4576ed5c2fc5fa250d3c3d585ef02248f26abdfc1867088078f501fe71e5d61e")
_MIX_PARAM = (140295, "859ecba5b3592ecf3e76c93bed65e9f627b5236dd696aae5a84ecf8c93ab65ce")
_ANIME_BIN = (1247368, "548a36f9c3f4ab8da56cd3b13badf23968bee207b396dad14d04b830e5f2ab2d")

UPSCALE_MODELS = [
    # ---- prise de vue réelle
    {"key": "4xNomos8kSC", "label": "Nomos 8k SC", "short": "Nomos", "kind": "real", "speed": 2,
     "reco": True, "src": UPSCAYL_CUSTOM,
     "desc": "Vidéo et photo réelles : très net, textures naturelles. Le meilleur choix par défaut.",
     "files": _mf("4xNomos8kSC", 33424520,
                  "da16e3880d87b177b7c6b659bbd880f8a101b868eb9ebc08d69eaa6d3edc4517", *_RRDB_PARAM)},
    {"key": "seedvr2", "label": "SeedVR2", "short": "SeedVR2", "kind": "real", "speed": 3, "engine": "comfy",
     "src": "https://huggingface.co/Comfy-Org/SeedVR2/resolve/main/",
     "desc": "Le plus réaliste : recrée du détail crédible (visages, cheveux, tissus) et reste stable d'une image "
             "à l'autre. Environ 2 fois plus lent que Nomos, et il peut réinventer un visage ou un petit détail. "
             "Tourne avec le moteur intégré à Moby : à installer une fois depuis la Bibliothèque.",
     "files": {"diffusion_models/seedvr2_3b_int8_convrot.safetensors":
               (3458259704, "c3dec8bcc5916843a8a858572970597462e1f2dc598d6dfd818f6cd40f53a157"),
               "vae/seedvr2_ema_vae_fp16.safetensors":
               (501324814, "20678548f420d98d26f11442d3528f8b8c94e57ee046ef93dbb7633da8612ca1")}},
    {"key": "ultrasharp-4x", "label": "UltraSharp", "short": "UltraSharp", "kind": "real", "speed": 2,
     "src": UPSCAYL_MAIN,
     "desc": "Netteté maximale, contours très francs. Peut durcir un peu les visages.",
     "files": _mf("ultrasharp-4x", 33424520,
                  "fb3e279d40d4cddb44db4e684d59e68d0aa39852c8cc14dc3f23ccc7e6eee9c1", 116029,
                  "0136ca83686809a8f17f7111f11b951e8db93610e24b7f4137c9ffe4dbc4a806")},
    {"key": "4xLSDIRplusC", "label": "LSDIR+ C (vidéos compressées)", "short": "LSDIRplusC", "kind": "real",
     "speed": 2, "src": UPSCAYL_CUSTOM,
     "desc": "Pour les vidéos YouTube, téléphone ou réseaux : nettoie les blocs de compression et le flou.",
     "files": _mf("4xLSDIRplusC", 33424520,
                  "6df18c714bb7d4ac63ca8a1fb1f1b2712fe3ef5a4b36f09bfa9b827da167ae81", *_RRDB_PARAM)},
    {"key": "4x_NMKD-Siax_200k", "label": "NMKD Siax", "short": "Siax", "kind": "real", "speed": 2,
     "src": UPSCAYL_CUSTOM,
     "desc": "Détails fins et textures (peau, tissus, feuillage), rendu très réaliste.",
     "files": _mf("4x_NMKD-Siax_200k", 66793352,
                  "b2abdffa30fb15be752ac681e0c0edf8b543745c33a989aadc9d7d3394dd3110", 108037,
                  "519bffb4912e295155d3cb5d6a29639d217ccca55f80962d8f677ef777a65b7a")},
    {"key": "remacri-4x", "label": "Remacri", "short": "Remacri", "kind": "real", "speed": 2,
     "src": UPSCAYL_MAIN,
     "desc": "Rendu doux et naturel, très peu d'artefacts. Bien pour les visages.",
     "files": _mf("remacri-4x", 33424520,
                  "a43be595c0d743314c30b50fe7ef188be0c61cc55c46ce81adb79ba4b3c3fb7a", *_MIX_PARAM)},
    {"key": "ultramix-balanced-4x", "label": "UltraMix Balanced", "short": "UltraMix", "kind": "real",
     "speed": 2, "src": UPSCAYL_MAIN,
     "desc": "Compromis entre la netteté d'UltraSharp et la douceur de Remacri.",
     "files": _mf("ultramix-balanced-4x", 33424520,
                  "171cae5968485d366b4fb575d232f98d117d94b766b15f22849cfccde40d2050", *_MIX_PARAM)},
    {"key": "realesrgan-x4plus", "label": "Real-ESRGAN x4plus", "short": "x4plus", "kind": "real",
     "speed": 2, "src": None,
     "desc": "Le modèle d'origine : polyvalent, mais lisse un peu les détails.",
     "files": _mf("realesrgan-x4plus", 33424520,
                  "713ee713b0353afaa27976f0563a64a5043bd70b9bd8936c2e26e25ebcdbcddf", 116029,
                  "35330ececcea33b6c397a72548e788d5d53becee4734c50b7fada36e89f10a86")},
    {"key": "4xLSDIRCompactC3", "label": "LSDIR Compact", "short": "LSDIRCompact", "kind": "real",
     "speed": 1, "src": UPSCAYL_CUSTOM,
     "desc": "Réaliste et beaucoup plus rapide : idéal pour les longues vidéos.",
     "files": _mf("4xLSDIRCompactC3", 1247368,
                  "692aa5e70c86522ce2d72b94f372751339a2fee65f515d06da5d496d8cf93667", 2767,
                  "6e3795fb5b6c68b2c39822e78bf83b575c918f96e9db6c36934a79e7d491d5e1")},
    {"key": "RealESRGAN_General_x4_v3", "label": "Real-ESRGAN General v3", "short": "General",
     "kind": "real", "speed": 1, "src": UPSCAYL_CUSTOM,
     "desc": "Rapide, rendu naturel avec un léger débruitage.",
     "files": _mf("RealESRGAN_General_x4_v3", 2435272,
                  "85ee266b632a765a725425ba6a5620c088c8aa2939a03063b2d83b3462724cc1", 5019,
                  "22174924330297357434ad21ed0af7f4b820008d2a502b492754d130d4142714")},
    # ---- animation
    {"key": "realesr-animevideov3", "label": "AnimeVideo v3", "short": "AnimeVideo", "kind": "anime",
     "speed": 1, "reco": True, "src": None, "native": (2, 3, 4),
     "desc": "Animation et dessin animé : rapide et stable d'une image à l'autre.",
     "files": {"realesr-animevideov3-x2.bin": _ANIME_BIN, "realesr-animevideov3-x3.bin": _ANIME_BIN,
               "realesr-animevideov3-x4.bin": _ANIME_BIN,
               "realesr-animevideov3-x2.param": (3173, "b88ff4f00ebf019a7fdac17fdd45a7fd3665d37509efc5baf2e4da2e24420a04"),
               "realesr-animevideov3-x3.param": (3173, "d1a5755008791d09b57e3425fc9dd0bd26b00fdf79c606210bc0e693f8230881"),
               "realesr-animevideov3-x4.param": (3077, "850a248e7c14c27e5bd8cf7265113a9441036a7db63963bb8aa5169d788a435e")}},
    {"key": "4xHFA2k", "label": "HFA2k", "short": "HFA2k", "kind": "anime", "speed": 2,
     "src": UPSCAYL_CUSTOM,
     "desc": "Animation haute fidélité : trait très propre, aplats nets.",
     "files": _mf("4xHFA2k", 33424520,
                  "8a135402b4f39286121b76abb47601a6b7b7e8d4f3e999a5aaa45ed277824fb4", *_RRDB_PARAM)},
    {"key": "realesrgan-x4plus-anime", "label": "Real-ESRGAN Anime", "short": "x4plusAnime", "kind": "anime",
     "speed": 2, "src": None,
     "desc": "Dessin et illustration : trait net, peut aplatir les dégradés.",
     "files": _mf("realesrgan-x4plus-anime", 8943500,
                  "fe01c269cfd10cdef8e018ab66ebe750cf79c7af4d1f9c16c737e1295229bacc", 30290,
                  "2b8fb6e0ae4d2d85704ca08c119a2f5ea40add4f2ecd512eb7f4cd44b6127ed4")},
]

UP_MODES = {"real": "Réaliste (vlog, prise de vue, film)", "anime": "Animation / dessin animé"}
UP_MODE_KEYS = {v: k for k, v in UP_MODES.items()}
# Finition appliquée après l'IA, réglable en direct dans l'aperçu : (clé, libellé, min, max).
FX_SPECS = [
    ("ai", "Force de l'IA", 0, 100),
    ("detail", "Couleurs d'origine", 0, 100),
    ("protect", "Protéger les flous", 0, 100),
    ("mixb", "Part du modèle B", 0, 100),
    ("sharp", "Netteté", 0, 100),
    ("denoise", "Débruitage", 0, 100),
    ("contrast", "Contraste", -50, 50),
    ("saturation", "Saturation", -50, 50),
    ("grain", "Grain", 0, 100),
    ("gsize", "Taille du grain", 0, 100),
]
FX_GROUPS = [("IA", ["ai", "detail", "protect", "mixb"]),
             ("Image", ["sharp", "denoise", "contrast", "saturation"]),
             ("Grain", ["grain", "gsize"])]
FX_HELP = {
    "ai": "Dose le résultat de l'IA par rapport à l'image d'origine simplement agrandie.",
    "detail": "Garde les couleurs et la lumière de la vidéo d'origine : l'IA n'apporte que le détail fin. "
              "Évite les teintes qui dérivent.",
    "protect": "Laisse l'image d'origine dans les zones floues ou lisses (flou de mouvement, arrière-plan, "
               "aplats) : l'IA n'agit que là où l'image est nette. Réduit l'effet « bave ».",
    "mixb": "Part du second modèle dans le mélange : 0 = modèle A seul, 100 = modèle B seul.",
    "sharp": "Accentue les contours.",
    "denoise": "Lisse le bruit qui reste après l'IA.",
    "grain": "Ajoute un grain façon pellicule, plus présent dans les tons moyens : redonne de la matière.",
    "gsize": "Grosseur du grain (elle suit aussi la résolution de sortie).",
}
FX_DEFAULT = {"ai": 100, "detail": 100, "protect": 40, "mixb": 50, "sharp": 30, "denoise": 0,
              "contrast": 0, "saturation": 0, "grain": 0, "gsize": 40}
# Réglages internes de la finition (mis au point à l'œil sur de vraies vidéos).
FX_TUNE = {"detail_sigma": 2.0, "mask_t0": 12, "mask_gain": 7.0, "mask_blur": 1.6,
           "grain_amp": 0.10, "grain_floor": 0.3}
NO_MODEL_B = "Aucun"
# SeedVR2 (via ComfyUI) : noms des fichiers et réglages pour une carte graphique de 8 Go
SEEDVR_UNET = "seedvr2_3b_int8_convrot.safetensors"
SEEDVR_VAE = "seedvr2_ema_vae_fp16.safetensors"
SEEDVR_TUNE = {"tile": 256, "overlap": 64, "tsize": 8, "tover": 4, "s_per_mp": 2.3, "budget": 46, "fast": None}
# Options de conversion RVB <-> YUV exactes : sans elles, chaque aller-retour assombrit l'image d'un niveau.
SWS_EXACT = "accurate_rnd+full_chroma_int"
# Nettoyage appliqué avant l'IA (bruit, blocs de compression).
CLEANUP = {"Aucun": "", "Léger (compression)": "hqdn3d=1.2:1.2:3:3",
           "Fort (vieille vidéo)": "hqdn3d=3:2.5:6:5"}
OUTPUT_QUALITY = {
    "std": {"label": "Standard — H.264 (.mp4)", "ext": ".mp4", "pix": "yuv420p"},
    "high": {"label": "Haute — H.264, débit élevé (.mp4)", "ext": ".mp4", "pix": "yuv420p"},
    "max": {"label": "Maximale — H.265 10 bits (.mp4)", "ext": ".mp4", "pix": "yuv420p10le"},
    "prores": {"label": "Montage — ProRes 422 HQ (.mov, très lourd)", "ext": ".mov", "pix": "yuv422p10le"},
}
OUTPUT_QUALITY_KEYS = {v["label"]: k for k, v in OUTPUT_QUALITY.items()}


# --------------------------------------------------------------------------
# Utilitaires
# --------------------------------------------------------------------------
def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log_error(msg):
    try:
        os.makedirs(DEP_DIR, exist_ok=True)
        with open(ERROR_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{now_str()} | {msg}\n")
    except Exception:
        pass


def read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def run(cmd, timeout=60, cwd=None):
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=NO_WINDOW, env=CHILD_ENV, cwd=cwd,
    )


def popen(cmd, cwd=None, stdout=subprocess.PIPE, stderr=subprocess.STDOUT):
    return subprocess.Popen(
        cmd, stdout=stdout, stderr=stderr, stdin=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        creationflags=NO_WINDOW, env=CHILD_ENV, cwd=cwd,
    )


_JOB = [None]


def bind_child(proc):
    """Windows : rattache un programme lancé par Moby (dictée, moteur de voix, ComfyUI…) à Moby. Si Moby se ferme ou plante,
    Windows l'arrête aussitôt : plus de serveur oublié qui garde la carte graphique et la mémoire."""
    if os.name != "nt" or proc is None:
        return
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        if _JOB[0] is None:
            class _Basic(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                            ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                            ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class _Ext(ctypes.Structure):
                _fields_ = [("Basic", _Basic), ("Io", ctypes.c_ulonglong * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
            k.CreateJobObjectW.restype = wintypes.HANDLE
            h = k.CreateJobObjectW(None, None)
            if not h:
                return
            info = _Ext()
            info.Basic.LimitFlags = 0x2000                       # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k.SetInformationJobObject(wintypes.HANDLE(h), 9, ctypes.byref(info), ctypes.sizeof(info)):
                return
            _JOB[0] = h
        k.AssignProcessToJobObject(wintypes.HANDLE(_JOB[0]), wintypes.HANDLE(int(proc._handle)))
    except Exception as e:
        log_error(f"rattachement du processus : {e}")


def kill_tree(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, creationflags=NO_WINDOW, timeout=15)
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def human_size(n):
    try:
        n = float(n)
    except Exception:
        return ""
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if n < 1024 or unit == "To":
            return f"{n:.0f} {unit}" if unit in ("o", "Ko") else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return ""


def human_duration(sec):
    try:
        sec = int(sec)
    except Exception:
        return ""
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", s or ""))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def ssl_ctx():
    """Contexte HTTPS. Sur Mac, le Python embarqué dans l'appli ne trouve pas les certificats du système : sans la liste
    de certifi, tous les téléchargements (modèles, outils, mises à jour) échouaient avec CERTIFICATE_VERIFY_FAILED."""
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except Exception:
        pass
    return ctx


if IS_MAC:          # les programmes lancés par Moby (installations, moteurs IA) en profitent aussi
    try:
        import certifi as _certifi
        os.environ.setdefault("SSL_CERT_FILE", _certifi.where())
        os.environ.setdefault("REQUESTS_CA_BUNDLE", _certifi.where())
    except Exception:
        pass


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={
        "User-Agent": f"{APP_NAME}/{APP_VERSION}",
        "Accept": "application/vnd.github+json, */*",
    })
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx()) as r:
        return r.read()


def http_download(url, dest, progress=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx()) as r, \
            open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)


try:
    import psutil
    HAS_PSUTIL = True
except Exception:
    HAS_PSUTIL = False


def suspend_tree(proc, suspend=True):
    """Met en pause (ou relance) un processus et tous ses enfants. Sans effet si psutil manque."""
    if not HAS_PSUTIL or proc is None:
        return False
    pid = proc.pid if hasattr(proc, "pid") else int(proc)
    try:
        root = psutil.Process(pid)
        procs = [root] + root.children(recursive=True)
    except Exception:
        return False
    for p in procs:
        try:
            p.suspend() if suspend else p.resume()
        except Exception:
            pass
    return True


WORK_DIR = os.path.join(DEP_DIR, "travail")      # tâches mises de côté, reprises un autre jour


class ModelsMover:
    """Déplace les modèles vers un autre disque : copie, contrôle, puis bascule. L'ancien dossier n'est effacé
    qu'au lancement suivant, une fois le nouveau bien en place : une coupure ne fait rien perdre."""

    def __init__(self):
        self.running, self.progress, self.status, self.error, self.done, self.cancel = False, 0.0, "", "", False, False

    def state(self):
        return {"running": self.running, "progress": round(self.progress, 1), "status": self.status, "error": self.error,
                "done": self.done, "dir": MODELS_DIR, "lost": MODELS_LOST, "default": MODELS_DIR == DEP_DIR}

    def size(self):
        return sum(dir_size(os.path.join(MODELS_DIR, h)) for h in HEAVY)

    def start(self, parent):
        if self.running or self.done:
            return "Un déplacement est déjà en cours." if self.running else "Redémarre d'abord Moby."
        parent = os.path.normpath(parent)
        dest = DEP_DIR if parent == os.path.normpath(DEP_DIR) else \
            parent if os.path.basename(parent).lower() in ("moby-modeles",) else os.path.join(parent, "Moby-modeles")
        src = os.path.normpath(MODELS_DIR)
        if os.path.normcase(dest) == os.path.normcase(src):
            return "Les modèles sont déjà dans ce dossier."
        if (os.path.normcase(dest) + os.sep).startswith(os.path.normcase(src) + os.sep) and src != os.path.normpath(DEP_DIR):
            return "Choisis un dossier en dehors de l'emplacement actuel."
        self.running, self.error, self.cancel, self.progress, self.status = True, "", False, 0.0, "Calcul de la place…"
        threading.Thread(target=self._run, args=(src, dest), daemon=True).start()
        return ""

    def _run(self, src, dest):
        made = []
        try:
            os.makedirs(dest, exist_ok=True)
            files, seen, total = [], {}, 0
            for h in HEAVY:
                for root, ds, fs in os.walk(os.path.join(src, h)):
                    ds[:] = [d for d in ds if not os.path.islink(os.path.join(root, d))
                             and not getattr(os.path, "isjunction", lambda x: False)(os.path.join(root, d)) and not d.endswith(".part")]
                    for f in fs:
                        p = os.path.join(root, f)
                        st = os.stat(p)
                        key = (st.st_dev, st.st_ino) if st.st_nlink > 1 else None
                        twin = seen.get(key) if key else None
                        if key and not twin:
                            seen[key] = p
                        if not twin:
                            total += st.st_size
                        files.append((p, twin, st.st_size))
            free = shutil.disk_usage(dest).free
            if total + 2 * 1024 ** 3 > free:
                raise RuntimeError(f"il faut {human_size(total + 2 * 1024 ** 3)} de libre sur ce disque (il reste {human_size(free)})")
            done = 0
            to = lambda p: os.path.join(dest, os.path.relpath(p, src))
            for p, twin, size in files:
                if self.cancel:
                    raise RuntimeError("annulé")
                q = to(p)
                if os.path.isfile(q) and os.path.getsize(q) == size and not os.path.samefile(p, q) and self._same(p, q, size):
                    done += 0 if twin else size
                    continue
                os.makedirs(os.path.dirname(q), exist_ok=True)
                if twin:                                # même fichier partagé par deux moteurs : on garde le partage
                    try:
                        if os.path.exists(q):
                            os.remove(q)
                        os.link(to(twin), q)
                        continue
                    except OSError:
                        pass
                ha, hb = hashlib.sha256(), hashlib.sha256()
                with open(p, "rb") as a, open(q, "wb") as b:
                    for chunk in iter(lambda: a.read(8 * 1024 * 1024), b""):
                        if self.cancel:
                            raise RuntimeError("annulé")
                        ha.update(chunk)
                        b.write(chunk)
                        done += len(chunk)
                        self.progress = 97.0 * done / max(1, total)
                        self.status = f"Copie… {human_size(done)} / {human_size(total)}"
                with open(q, "rb") as b:
                    for chunk in iter(lambda: b.read(8 * 1024 * 1024), b""):
                        hb.update(chunk)
                if ha.digest() != hb.digest():
                    raise RuntimeError(f"la copie de « {os.path.basename(p)} » est abîmée")
                shutil.copystat(p, q)
            write_json(PLACE_PATH, {"models": "" if dest == os.path.normpath(DEP_DIR) else dest, "old": src})
            self.progress, self.done = 100.0, True
            self.status = "Terminé. Redémarre Moby : l'ancien emplacement sera vidé au prochain lancement."
        except Exception as e:
            self.error = "" if self.cancel else f"Déplacement impossible : {e}."
            self.status = "Déplacement annulé : rien n'a changé." if self.cancel else ""
            if not self.cancel:
                log_error(f"déplacement des modèles: {e}")
        finally:
            self.running = False

    @staticmethod
    def _same(p, q, size):
        return sha256_file(p) == sha256_file(q)

    def clean_old(self):
        """Au lancement : efface l'ancien emplacement, seulement si le nouveau est bien là et utilisé."""
        d = read_json(PLACE_PATH, {})
        old = d.get("old") or ""
        if not old or MODELS_LOST or os.path.normcase(old) == os.path.normcase(MODELS_DIR):
            return
        if any(os.path.isdir(os.path.join(old, h)) and not os.path.isdir(os.path.join(MODELS_DIR, h)) for h in HEAVY):
            return
        for h in HEAVY:
            shutil.rmtree(os.path.join(old, h), ignore_errors=True)
        if os.path.basename(old).lower() == "moby-modeles":
            try:
                os.rmdir(old)
            except OSError:
                pass
        write_json(PLACE_PATH, {"models": d.get("models") or ""})


MOVER = ModelsMover()


def open_path(path):
    try:
        if os.name == "nt":
            os.startfile(path)
        else:
            subprocess.Popen(["open" if IS_MAC else "xdg-open", path])
    except Exception as e:
        log_error(f"ouvrir {path}: {e}")


def reveal_in_folder(path):
    if path and os.path.exists(path):
        if os.name == "nt":
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        elif IS_MAC:
            subprocess.Popen(["open", "-R", path])
        else:
            open_path(os.path.dirname(path))
    elif path and os.path.isdir(os.path.dirname(path)):
        open_path(os.path.dirname(path))


def media_codecs(path):
    """(codec vidéo, codec audio, durée en s) d'un fichier, ou des valeurs vides."""
    probe = FFPROBE if os.path.exists(FFPROBE) else shutil.which("ffprobe")
    if not probe:
        return "", "", 0.0
    try:
        out = run([probe, "-v", "error", "-show_entries", "stream=codec_type,codec_name:format=duration",
                   "-of", "json", path], timeout=60).stdout
        d = json.loads(out or "{}")
        v = next((x.get("codec_name", "") for x in d.get("streams", []) if x.get("codec_type") == "video"), "")
        a = next((x.get("codec_name", "") for x in d.get("streams", []) if x.get("codec_type") == "audio"), "")
        return v, a, float(d.get("format", {}).get("duration") or 0)
    except Exception:
        return "", "", 0.0


def ffmpeg_exe():
    if os.path.exists(FFMPEG):
        return FFMPEG
    return shutil.which("ffmpeg")


def unique_path(path):
    base, ext = os.path.splitext(path)
    out, n = path, 2
    while os.path.exists(out):
        out = f"{base} ({n}){ext}"
        n += 1
    return out


def link_or_copy(src, dst):
    """Copie instantanée (lien sur le même disque), sinon vraie copie."""
    if os.path.exists(dst):
        return
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def png_complete(path):
    """Une image PNG entièrement écrite se termine par le bloc IEND (sinon : coupée en pleine écriture)."""
    try:
        size = os.path.getsize(path)
        if size < 60:
            return False
        with open(path, "rb") as f:
            f.seek(size - 12)
            return f.read(12)[4:8] == b"IEND"
    except OSError:
        return False


def clear_dir(path):
    for name in os.listdir(path):
        try:
            os.remove(os.path.join(path, name))
        except Exception:
            pass


def fmt_eta(sec):
    sec = int(max(0, sec))
    if sec < 60:
        return "moins d'une minute"
    h, m = divmod(round(sec / 60), 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


# ---- modèles d'upscaling
def model_by_key(key):
    for m in UPSCALE_MODELS:
        if m["key"] == key:
            return m
    return UPSCALE_MODELS[0]


def is_comfy(m):
    return bool(m) and m.get("engine") == "comfy"


def model_scale(m, factor):
    if is_comfy(m):          # SeedVR2 travaille directement à la taille finale
        return factor
    native = m.get("native")
    if native:
        return factor if factor in native else native[-1]
    return 4


def model_size(m):
    return sum(size for size, _ in m["files"].values())


def model_root(m):
    """Dossier où sont rangés les fichiers du modèle (None si ComfyUI est introuvable)."""
    if is_comfy(m):
        c = find_comfyui()
        return os.path.join(c["base"], "models") if c else None
    return ESRGAN_MODELS_DIR


def model_installed(m):
    root = model_root(m)
    if not root:
        return False
    for name, (size, _) in m["files"].items():
        try:
            if os.path.getsize(os.path.join(root, *name.split("/"))) != size:
                return False
        except OSError:
            return False
    return True


def install_model(m, progress=None):
    """Télécharge les fichiers manquants d'un modèle et vérifie leur empreinte SHA-256."""
    root = model_root(m)
    if not root:
        raise RuntimeError(f"Le moteur de {m['label']} n'est pas installé : installe-le depuis la Bibliothèque.")
    if model_installed(m):
        return
    if not m.get("src"):
        raise RuntimeError(f"Le modèle {m['label']} est introuvable : réinstalle le dossier "
                           "Real-ESRGAN dans Dependances.")
    total, done = model_size(m), 0
    for name, (size, sha) in m["files"].items():
        dest = os.path.join(root, *name.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            ok = os.path.getsize(dest) == size
        except OSError:
            ok = False
        if not ok:
            tmp = dest + ".part"
            cb = (lambda d, t, b=done: progress(b + d, total)) if progress else None
            try:
                http_download(m["src"] + name, tmp, cb, timeout=60)
                if os.path.getsize(tmp) != size or sha256_file(tmp) != sha:
                    raise RuntimeError(f"Le modèle {m['label']} téléchargé est corrompu. Réessaie plus tard.")
                os.replace(tmp, dest)
            finally:
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except Exception:
                        pass
        done += size


# ---- ComfyUI (moteur de SeedVR2)
COMFY_CFG = {}          # chemins forcés dans config.json (comfy_python, comfy_main, comfy_base), sinon détection
_COMFY_CACHE = [0.0, None]


PLAT = "win" if IS_WIN else ("mac" if sys.platform == "darwin" else "linux")
GB = 1024 ** 3
# Moteur SeedVR2 intégré : Python autonome + PyTorch + ComfyUI + modèle, tout dans Dependances/seedvr2.
# Aucun chemin absolu n'y est enregistré : le dossier de Moby peut être déplacé ou copié sur un autre PC.
SEEDVR_DIR = os.path.join(MODELS_DIR, "seedvr2")
SEEDVR_MARK = os.path.join(SEEDVR_DIR, "installation.json")
COMFY_TAG = "v0.37.0"
COMFY_ZIP = f"https://github.com/Comfy-Org/ComfyUI/archive/refs/tags/{COMFY_TAG}.zip"
UV_URL = {"win": "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip",
          "mac": "https://github.com/astral-sh/uv/releases/latest/download/uv-aarch64-apple-darwin.tar.gz"}
# PyTorch en CUDA 13 : ComfyUI n'active ses calculs optimisés (int8 du modèle SeedVR2) qu'à partir de cu130 ;
# en cu128, SeedVR2 tourne 3 à 4 fois moins vite. Il faut un pilote NVIDIA 580 ou plus récent.
TORCH_INDEX = {"win": "https://download.pytorch.org/whl/cu130", "mac": ""}     # Mac : PyTorch standard (Metal)
TORCH_PINS = ["torch==2.10.0", "torchvision==0.25.0", "torchaudio==2.10.0"]     # version éprouvée avec ComfyUI 0.37
NVIDIA_MIN_DRIVER = 580
ESRGAN_URL = {"win": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
                     "realesrgan-ncnn-vulkan-20220424-windows.zip",
              "mac": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
                     "realesrgan-ncnn-vulkan-20220424-macos.zip"}
SEEDVR_SPACE = 13 * GB          # place à prévoir pendant l'installation (≈ 8 Go une fois terminé)


def bundled_python():
    """Python du moteur intégré (installé par uv dans Dependances/seedvr2/python), ou ''."""
    exe = "python.exe" if IS_WIN else os.path.join("bin", "python3")
    hits = sorted(glob.glob(os.path.join(SEEDVR_DIR, "python", "cpython-3.12*", exe)))
    return hits[-1] if hits else ""


def py_env(**extra):
    """Environnement propre pour lancer un autre Python (sans les variables de l'exe Moby)."""
    env = {k: v for k, v in CHILD_ENV.items()
           if not k.upper().startswith(("_PYI", "_MEI", "TCL_", "TK_", "PYTHONHOME", "PYTHONPATH"))}
    env.update(extra)
    return env


def other_comfyuis():
    """Installations ComfyUI de ce PC (chemins forcés dans config.json, puis ComfyUI Desktop) :
    liste de (python, main.py, dossier de base qui contient « models »)."""
    cands = []
    if COMFY_CFG.get("comfy_python") and COMFY_CFG.get("comfy_main"):
        cands.append((COMFY_CFG["comfy_python"], COMFY_CFG["comfy_main"],
                      COMFY_CFG.get("comfy_base") or os.path.dirname(COMFY_CFG["comfy_main"])))
    base_cfg = ""
    try:
        base_cfg = read_json(os.path.join(os.environ.get("APPDATA", ""), "ComfyUI", "config.json"), {}).get("basePath") or ""
    except Exception:
        pass
    # ComfyUI Desktop : ~/ComfyUI-Installs/<nom>/ComfyUI ; le journal donne le Python et le dossier des modèles
    mains = glob.glob(os.path.join(os.path.expanduser("~"), "ComfyUI-Installs", "*", "ComfyUI", "main.py"))
    for main in sorted(mains, key=os.path.getmtime, reverse=True):
        py = base = ""
        try:
            log = os.path.join(os.path.dirname(os.path.dirname(main)), "logs", "comfyui.log")
            with open(log, "r", encoding="utf-8", errors="replace") as f:
                txt = f.read(300000)
            m = re.search(r"Python executable: (.+)", txt)
            py = m.group(1).strip() if m else ""
            m = re.search(r"Adding extra search path diffusion_models (.+?)[\\/]models[\\/]diffusion_models", txt)
            base = m.group(1).strip() if m else ""
        except Exception:
            pass
        base = base or base_cfg or os.path.dirname(main)
        exe = os.path.join("Scripts", "python.exe") if IS_WIN else os.path.join("bin", "python")
        cands.append((py or os.path.join(base, ".venv", exe), main, base))
    return cands


def find_comfyui():
    """Moteur SeedVR2 intégré à Moby (Dependances/seedvr2) : {'python', 'main', 'base', 'bundled'} ou None.
    Moby n'utilise jamais un ComfyUI installé à part : tout tourne avec l'appli. Résultat gardé 20 s."""
    if time.time() - _COMFY_CACHE[0] < 20:
        return _COMFY_CACHE[1]
    found = None
    py, main = bundled_python(), os.path.join(SEEDVR_DIR, "ComfyUI", "main.py")
    if (os.path.isfile(SEEDVR_MARK) and py and os.path.isfile(py) and os.path.isfile(main)
            and os.path.isfile(os.path.join(os.path.dirname(main), "comfy_extras", "nodes_seedvr.py"))):
        found = {"python": py, "main": main, "base": SEEDVR_DIR, "bundled": True}
    _COMFY_CACHE[0], _COMFY_CACHE[1] = time.time(), found
    return found


def dir_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


SEEDVR_SHRINK = [1.0]       # divisé par deux après chaque manque de mémoire (gardé jusqu'à la fermeture de Moby)


class SeedOOM(RuntimeError):
    """SeedVR2 a manqué de mémoire (carte graphique, ou mémoire partagée d'un Mac)."""


def _ram_gb():
    try:
        import psutil
        return psutil.virtual_memory().total / 2 ** 30
    except Exception:
        return 16.0


def seedvr_budget():
    """Mégapixels traités d'un seul tenant. Réglé pour une carte de 8 Go ; sur Mac, la mémoire est partagée avec le
    système et le modèle : le budget suit la mémoire de l'ordinateur (16 Go : petits groupes, 64 Go : comme un PC)."""
    b = SEEDVR_TUNE["budget"]
    if IS_MAC:
        b = min(b, max(3.0, (_ram_gb() - 14) * 2))
    return b * SEEDVR_SHRINK[0]


def seedvr_group(mp):
    """Nombre d'images que SeedVR2 traite d'un seul tenant (4n+1), selon la taille de sortie en mégapixels.
    Plus le groupe est grand, plus le rendu est propre et stable ; la limite vient de la mémoire."""
    n = int(seedvr_budget() / max(0.05, mp))
    lo = 1 if IS_MAC or SEEDVR_SHRINK[0] < 1 else 5
    return max(lo, min(49, (n - 1) // 4 * 4 + 1))


def seedvr_prompt(source, factor, is_video):
    """Tâche ComfyUI : SeedVR2 (un seul pas de diffusion) sur une vidéo ou une image du dossier d'entrée,
    résultat en PNG dans le dossier temporaire. Tuiles du VAE réglées pour une carte 8 Go. Toutes les images de la vidéo
    sont traitées ensemble (pas de découpage « auto » : il retombe à une image à la fois)."""
    t = SEEDVR_TUNE
    vae_opts = {"tile_size": t["tile"], "overlap": t["overlap"], "temporal_size": t["tsize"],
                "temporal_overlap": t["tover"]}
    p = {
        "3": {"class_type": "ResizeImageMaskNode",
              "inputs": {"input": ["2", 0] if is_video else ["1", 0], "resize_type": "scale by multiplier",
                         "resize_type.multiplier": factor, "scale_method": "lanczos"}},
        "4": {"class_type": "SeedVR2Preprocess", "inputs": {"resized_images": ["3", 0]}},
        "5": {"class_type": "VAELoader", "inputs": {"vae_name": SEEDVR_VAE}},
        "6": {"class_type": "VAEEncodeTiled", "inputs": dict({"pixels": ["4", 0], "vae": ["5", 0]}, **vae_opts)},
        "7": {"class_type": "UNETLoader", "inputs": {"unet_name": SEEDVR_UNET, "weight_dtype": "default"}},
        "8": {"class_type": "SeedVR2Conditioning", "inputs": {"model": ["7", 0], "vae_conditioning": ["6", 0]}},
        "9": {"class_type": "KSampler",
              "inputs": {"model": ["7", 0], "positive": ["8", 0], "negative": ["8", 1], "latent_image": ["6", 0],
                         "seed": 959948902156062, "steps": 1, "cfg": 1, "sampler_name": "euler",
                         "scheduler": "simple", "denoise": 1}},
        "10": {"class_type": "VAEDecodeTiled", "inputs": dict({"samples": ["9", 0], "vae": ["5", 0]}, **vae_opts)},
        "11": {"class_type": "SeedVR2PostProcessing",
               "inputs": {"images": ["10", 0], "original_resized_images": ["3", 0],
                          "color_correction_method": "lab"}},
        # PreviewImage écrit des PNG peu compressés (niveau 1) dans le dossier temporaire de Moby :
        # bien plus rapide que SaveImage (niveau 4), surtout en 1080p et 4K.
        "12": {"class_type": "PreviewImage", "inputs": {"images": ["11", 0]}},
    }
    if is_video:
        p["1"] = {"class_type": "LoadVideo", "inputs": {"file": source}}
        p["2"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}}
    else:
        p["1"] = {"class_type": "LoadImage", "inputs": {"image": source}}
    return p


class ComfyServer:
    """ComfyUI lancé en arrière-plan, sans fenêtre, sur un port local libre, avec ses propres dossiers
    d'entrée et de sortie (rien n'est écrit dans ceux de l'utilisateur)."""
    PID_FILE = os.path.join(DEP_DIR, "comfyui_vidio.pid")

    def __init__(self, info):
        self.info = info
        self.proc = None
        self.log = None
        self.port = 0
        self.work = ""
        self.last_used = time.time()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    @property
    def inp(self):
        return os.path.join(self.work, "input")

    @property
    def out(self):
        return os.path.join(self.work, "output")

    @property
    def tmp(self):      # ComfyUI ajoute lui-même « temp » au dossier temporaire qu'on lui donne
        return os.path.join(self.work, "temp", "temp")

    def _kill_orphan(self):
        """Arrête un ComfyUI resté ouvert après une fermeture brutale de Moby."""
        try:
            with open(self.PID_FILE, "r", encoding="utf-8") as f:
                pid, work = (f.read().split("\n") + [""])[:2]
            if IS_WIN:
                if "python" in run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"],
                                   timeout=15).stdout.lower():
                    subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True,
                                   creationflags=NO_WINDOW, timeout=15)
            elif "python" in run(["ps", "-p", str(int(pid)), "-o", "comm="], timeout=15).stdout.lower():
                import signal
                os.kill(int(pid), signal.SIGTERM)
            if os.path.basename(work).startswith("vidio_comfy_"):
                shutil.rmtree(work, ignore_errors=True)
            os.remove(self.PID_FILE)
        except Exception:
            pass
        try:    # vieux dossiers de travail oubliés
            tmp = tempfile.gettempdir()
            for n in os.listdir(tmp):
                if n.startswith("vidio_comfy_"):
                    p = os.path.join(tmp, n)
                    log = os.path.join(p, "comfyui.log")
                    if not os.path.exists(log) or time.time() - os.path.getmtime(log) > 900:
                        shutil.rmtree(p, ignore_errors=True)
        except Exception:
            pass

    def start(self, cancelled=None):
        self._kill_orphan()
        self.work = tempfile.mkdtemp(prefix="vidio_comfy_")
        for d in ("input", "output", "temp", "user"):
            os.makedirs(os.path.join(self.work, d))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        i = self.info
        cmd = [i["python"], i["main"], "--port", str(self.port), "--listen", "127.0.0.1",
               "--base-directory", i["base"], "--user-directory", os.path.join(self.work, "user"),
               "--input-directory", self.inp, "--output-directory", self.out,
               "--temp-directory", os.path.join(self.work, "temp"),
               "--disable-all-custom-nodes", "--disable-auto-launch"]
        if SEEDVR_TUNE.get("fast") is not None:     # options --fast de ComfyUI ([] = toutes)
            cmd += ["--fast"] + list(SEEDVR_TUNE["fast"])
        env = py_env()
        self.log = open(os.path.join(self.work, "comfyui.log"), "w", encoding="utf-8", errors="replace")
        frozen_dll = getattr(sys, "frozen", False) and os.name == "nt"
        if frozen_dll:   # l'exe ne doit pas imposer ses propres DLL au Python de ComfyUI
            import ctypes
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:
            self.proc = subprocess.Popen(cmd, cwd=os.path.dirname(i["main"]), stdout=self.log, stderr=self.log,
                                         stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, env=env)
            bind_child(self.proc)
        finally:
            if frozen_dll:
                ctypes.windll.kernel32.SetDllDirectoryW(getattr(sys, "_MEIPASS", None))
        try:
            with open(self.PID_FILE, "w", encoding="utf-8") as f:
                f.write(f"{self.proc.pid}\n{self.work}")
        except Exception:
            pass
        t0 = time.time()
        while time.time() - t0 < 240:
            if cancelled and cancelled():
                self.stop()
                return False
            if self.proc.poll() is not None:
                tail = self.log_tail()
                self.stop()
                raise RuntimeError("Le moteur SeedVR2 ne démarre pas : " + tail)
            try:
                self.api("/system_stats", timeout=3)
                return True
            except Exception:
                time.sleep(1)
        self.stop()
        raise RuntimeError("Le moteur SeedVR2 met trop de temps à démarrer.")

    def api(self, path, data=None, timeout=30):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                     data=json.dumps(data).encode("utf-8") if data is not None else None,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            return {"error": e.read().decode("utf-8", "replace")[:600]}
        return json.loads(body) if body.strip() else {}

    def submit(self, prompt):
        """Met une tâche dans la file de ComfyUI (sans attendre) ; renvoie son identifiant."""
        r = self.api("/prompt", {"prompt": prompt})
        pid = r.get("prompt_id")
        if not pid:
            raise RuntimeError("Le moteur SeedVR2 a refusé la tâche : " + json.dumps(r, ensure_ascii=False)[:300])
        return pid

    def cancel_all(self):
        """Vide la file d'attente et interrompt la tâche en cours."""
        for path, data in (("/queue", {"clear": True}), ("/interrupt", {})):
            try:
                self.api(path, data, timeout=10)
            except Exception:
                pass

    def wait(self, pid, cancelled=None, tick=None, started=None, timeout=6 * 3600):
        """Attend la fin d'une tâche. Renvoie la liste des images produites (chemins, dans l'ordre),
        ou None si l'utilisateur a annulé. tick(secondes depuis le début du calcul de cette tâche)."""
        t0 = time.time()
        while True:
            if cancelled and cancelled():
                self.cancel_all()
                return None
            if not self.alive():
                raise RuntimeError("Le moteur SeedVR2 s'est arrêté pendant le calcul : " + self.log_tail())
            time.sleep(0.25)
            if tick:
                tick(time.time() - (started or t0))
            try:
                h = self.api("/history/" + pid, timeout=10)
            except Exception:
                h = {}
            if pid in h:
                st = h[pid].get("status", {})
                self.last_used = time.time()
                if st.get("status_str") == "success":
                    out = []
                    for node in h[pid].get("outputs", {}).values():
                        for im in node.get("images", []):
                            if im.get("type") not in ("temp", "output"):     # ex. aperçu de la vidéo chargée
                                continue
                            base = self.tmp if im.get("type") == "temp" else self.out
                            out.append(os.path.join(base, im.get("subfolder") or "", im["filename"]))
                    return out
                msg = ""
                for item in st.get("messages", []):
                    if item and item[0] == "execution_error":
                        msg = f"{item[1].get('node_type')} : {item[1].get('exception_message')}"
                if "out of memory" in msg.lower() or "outofmemory" in msg.lower().replace(" ", ""):
                    SEEDVR_SHRINK[0] = max(0.02, SEEDVR_SHRINK[0] / 2)     # le prochain essai prend des groupes plus petits
                    raise SeedOOM("SeedVR2 : pas assez de mémoire" + (" sur ce Mac" if IS_MAC else " sur la carte graphique")
                                  + ". Relance : Moby prend maintenant des groupes d'images plus petits. Si ça recommence, "
                                  "choisis un agrandissement plus petit (×2 au lieu de ×3) et ferme les autres applis.")
                raise RuntimeError("SeedVR2 : " + (msg or "calcul interrompu").strip()[:300])
            if time.time() - t0 > timeout:
                self.cancel_all()
                raise RuntimeError("SeedVR2 : calcul trop long, interrompu.")

    def run(self, prompt, cancelled=None, tick=None, timeout=6 * 3600):
        """Exécute une tâche et attend sa fin. Renvoie False si elle a été annulée."""
        return self.wait(self.submit(prompt), cancelled, tick, timeout=timeout) is not None

    def free(self):
        """Libère la mémoire (carte graphique et RAM) sans arrêter le serveur."""
        try:
            self.api("/free", {"unload_models": True, "free_memory": True}, timeout=20)
        except Exception:
            pass

    def log_tail(self, n=4):
        try:
            if self.log:
                self.log.flush()
            with open(os.path.join(self.work, "comfyui.log"), "r", encoding="utf-8", errors="replace") as f:
                lines = [x.strip() for x in f.read().splitlines() if x.strip()]
            return " | ".join(lines[-n:])[:400]
        except Exception:
            return ""

    def stop(self):
        proc, self.proc = self.proc, None
        kill_tree(proc)
        if proc is not None:
            try:
                proc.wait(timeout=15)
            except Exception:
                pass
        try:
            if self.log:
                self.log.close()
        except Exception:
            pass
        self.log = None
        for _ in range(12):         # les fichiers restent verrouillés un court instant après l'arrêt
            if not self.work or not os.path.exists(self.work):
                break
            shutil.rmtree(self.work, ignore_errors=True)
            time.sleep(0.5)
        try:
            os.remove(self.PID_FILE)
        except Exception:
            pass


def model_choices(kind):
    out = {}
    for m in UPSCALE_MODELS:
        if m["kind"] == kind:
            txt = f"{m['label']}  ·  {SPEED_LABELS[m['speed']]}" + ("  ·  recommandé" if m.get("reco") else "")
            out[txt] = m["key"]
    return out


def fx_defaults(mode="real", model=None):
    d = dict(FX_DEFAULT)
    # aplats de dessin animé, ou SeedVR2 qui refait aussi les zones floues : on laisse l'IA agir partout
    if mode == "anime" or is_comfy(model):
        d["protect"] = 0
    return d


def clean_fx(fx):
    out = dict(FX_DEFAULT)
    if isinstance(fx, dict):
        for key, _, lo, hi in FX_SPECS:
            try:
                out[key] = int(min(hi, max(lo, round(float(fx.get(key, out[key]))))))
            except Exception:
                pass
    return out


def fx_needs_source(fx):
    """Vrai si la finition a besoin de l'image d'origine agrandie en plus de la sortie IA."""
    fx = clean_fx(fx)
    return fx["ai"] < 100 or fx["detail"] > 0 or fx["protect"] > 0


def fx_is_identity(fx, has_b=False):
    """Vrai si la finition laisse la sortie IA telle quelle (rien à calculer)."""
    fx = clean_fx(fx)
    return not has_b and fx["ai"] == 100 and not any(
        fx[k] for k in ("detail", "protect", "sharp", "denoise", "grain", "contrast", "saturation"))


def fx_summary(fx, has_b=False):
    fx = clean_fx(fx)
    parts = [f"IA {fx['ai']} %"]
    if has_b:
        parts.append(f"modèle B {fx['mixb']} %")
    for key, label in (("detail", "couleurs d'origine"), ("protect", "flous protégés"), ("sharp", "netteté"),
                       ("denoise", "débruitage"), ("grain", "grain")):
        if fx[key]:
            parts.append(f"{label} {fx[key]}")
    for key, label in (("contrast", "contraste"), ("saturation", "saturation")):
        if fx[key]:
            parts.append(f"{label} {fx[key]:+d}")
    return "  ·  ".join(parts)


def fx_graph(fx, W, H, factor, a, s=None, b=None, out="v", pix="yuv420p", tail=""):
    """Finition après l'IA, sous forme de filter_complex ffmpeg. La même chaîne sert à l'aperçu
    en direct et à la vidéo finale.
    a = sortie IA, s = image d'origine agrandie, b = sortie du second modèle : étiquettes
    d'entrées déjà en yuv444p, à la taille finale W×H. La sortie porte l'étiquette [out]."""
    t = FX_TUNE
    fx = clean_fx(fx)
    parts, n = [], [0]

    def new():
        n[0] += 1
        return f"f{n[0]}"

    def add(inputs, chain):
        o = new()
        parts.append("".join(f"[{i}]" for i in inputs) + chain + f"[{o}]")
        return o

    def split(lbl, k):
        if k <= 1:
            return [lbl]
        outs = [new() for _ in range(k)]
        parts.append(f"[{lbl}]split={k}" + "".join(f"[{o}]" for o in outs))
        return outs

    cur = a
    if b:   # mélange des deux modèles
        cur = add([cur, b], f"blend=all_mode=normal:all_opacity={1 - fx['mixb'] / 100:.3f}")
    if s:
        k, ai, p = fx["detail"] / 100, fx["ai"] / 100, fx["protect"] / 100
        ss = split(s, (1 if k else 0) + (2 if p else (1 if ai < 1 else 0)))
        if k:   # couleurs d'origine : couleurs et lumière de la source, détail fin de l'IA
            sig = t["detail_sigma"] * factor
            x1, x2 = split(cur, 2)
            xl = add([x2], f"gblur=sigma={sig:.2f}")
            sl = add([ss.pop()], f"gblur=sigma={sig:.2f}")
            d = add([sl, xl], "blend=all_mode=grainextract")
            cur = add([x1, d], f"blend=all_mode=grainmerge:all_opacity={k:.3f}")
        if p:   # masque de netteté de la source : l'IA agit là où la source est nette
            expr = (f"{ai:.3f}*(255*{1 - p:.3f}+{p:.3f}*clip((val-{t['mask_t0']})*{t['mask_gain']},0,255))")
            m = add([ss.pop()],
                    f"scale=w=iw/{factor}:h=ih/{factor}:flags=area,sobel=planes=1,"
                    f"gblur=sigma={t['mask_blur']}:planes=1,lutyuv=y='{expr}',"
                    f"scale={W}:{H}:flags=bilinear,format=yuv444p,mergeplanes=0x000000:yuv444p")
            cur = add([ss.pop(), cur, m], "maskedmerge")
        elif ai < 1:
            cur = add([cur, ss.pop()], f"blend=all_mode=normal:all_opacity={ai:.3f}")
    chain = []
    if fx["denoise"]:
        v = 6.0 * fx["denoise"] / 100
        chain.append(f"hqdn3d={v:.2f}:{v * 0.75:.2f}:{v * 1.5:.2f}:{v * 1.1:.2f}")
    if fx["contrast"] or fx["saturation"]:
        chain.append(f"eq=contrast={1 + fx['contrast'] / 200:.3f}:saturation={1 + fx['saturation'] / 100:.3f}")
    if fx["sharp"]:
        chain.append(f"cas=strength={fx['sharp'] / 100:.2f}:planes=1")
    if chain:
        cur = add([cur], ",".join(chain))
    if fx["grain"]:   # grain : taille réglable, plus présent dans les tons moyens
        cell = (H / 1080) * (1 + 2.0 * fx["gsize"] / 100)
        coarse = cell >= 1.4
        gw, gh = (max(2, round(W / cell)), max(2, round(H / cell))) if coarse else (W, H)
        amp = fx["grain"] * t["grain_amp"] * (1.45 if coarse else 1.0)
        q1, q2, q3, q4 = split(cur, 4)
        g = add([q2], f"scale={gw}:{gh}:flags=fast_bilinear,lutyuv=y=128:u=128:v=128,"
                      f"noise=c0s={amp:.1f}:c0f=t:c0_seed=7,scale={W}:{H}:flags=bicubic,format=yuv444p")
        gr = add([q1, g], "blend=c0_mode=grainmerge")
        f0 = t["grain_floor"]
        w = add([q3], f"lutyuv=y='255*({f0}+{1 - f0:.2f}*4*((val-16)/219)*(1-(val-16)/219))'")
        cur = add([q4, gr, w], "maskedmerge=planes=1")
    parts.append(f"[{cur}]format={pix}{',' + tail if tail else ''}[{out}]")
    return ";".join(parts)


def ffmpeg_fx_image(ai, src, ai_b, fx, factor, matrix="bt709"):
    """Applique la finition à des images PIL de même taille (aperçu en direct) : les images sont
    empilées dans une seule trame envoyée à ffmpeg, qui renvoie le résultat."""
    ff = ffmpeg_exe()
    if not ff:
        raise RuntimeError("ffmpeg introuvable")
    w, h = ai.size
    layers, names = [ai], ["A"]
    s_lbl = b_lbl = None
    if src is not None and fx_needs_source(fx):
        layers.append(src)
        names.append("S")
        s_lbl = "S"
    if ai_b is not None:
        layers.append(ai_b)
        names.append("B")
        b_lbl = "B"
    k = len(layers)
    head = f"[0:v]scale=out_color_matrix={matrix}:out_range=tv:flags={SWS_EXACT},format=yuv444p"
    if k > 1:
        head += f",split={k}" + "".join(f"[r{i}]" for i in range(k)) + ";" + ";".join(
            f"[r{i}]crop={w}:{h}:0:{i * h}[{names[i]}]" for i in range(k))
    else:
        head += "[A]"
    graph = (head + ";" + fx_graph(fx, w, h, factor, "A", s_lbl, b_lbl, out="o", pix="yuv444p")
             + f";[o]scale=in_color_matrix={matrix}:in_range=tv:flags={SWS_EXACT},format=rgb24[v]")
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{w}x{h * k}", "-i", "-", "-filter_complex", graph, "-map", "[v]", "-frames:v", "1",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    r = subprocess.run(cmd, input=b"".join(im.tobytes() for im in layers), capture_output=True,
                       timeout=120, creationflags=NO_WINDOW)
    n = w * h * 3
    if r.returncode != 0 or len(r.stdout) < n:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[:300] or "filtre ffmpeg en échec")
    return Image.frombytes("RGB", (w, h), r.stdout[:n])


def color_plan(path, h, H):
    """Couleurs : matrice YUV de la source (sa balise, sinon selon sa taille), matrice de la sortie,
    et balises à écrire dans le fichier final. Sans ça, une vidéo HD ressort avec des teintes décalées."""
    tags = {}
    if os.path.exists(FFPROBE):
        try:
            txt = run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                       "stream=color_space,color_transfer,color_primaries", "-of", "default=nw=1", path],
                      timeout=30).stdout
            for line in txt.splitlines():
                key, _, val = line.partition("=")
                if val.strip() not in ("", "unknown", "N/A"):
                    tags[key.strip()] = val.strip()
        except Exception:
            pass
    names = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601", "bt2020nc": "bt2020", "bt2020c": "bt2020"}
    src = names.get(tags.get("color_space"), "bt709" if h > 576 else "bt601")
    if src == "bt2020" or tags.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        # HDR / gamut large : on garde les balises de la source d'un bout à l'autre
        out = src
        params = {"colorspace": tags.get("color_space", "bt2020nc"),
                  "color_primaries": tags.get("color_primaries", "bt2020"),
                  "color_trc": tags.get("color_transfer", "bt709")}
    elif H > 576:
        out, params = "bt709", {"colorspace": "bt709", "color_primaries": "bt709", "color_trc": "bt709"}
    else:
        out, params = "bt601", {"colorspace": "smpte170m", "color_primaries": "smpte170m",
                                "color_trc": "smpte170m"}
    return {"src": src, "out": out,
            "setparams": "setparams=range=tv:" + ":".join(f"{k}={v}" for k, v in params.items()),
            "args": ["-colorspace", params["colorspace"], "-color_primaries", params["color_primaries"],
                     "-color_trc", params["color_trc"], "-color_range", "tv"]}


def video_codec_args(quality, mode, fx=None):
    if quality == "high":
        tune = "animation" if mode == "anime" else ("grain" if clean_fx(fx)["grain"] else "film")
        return ["-c:v", "libx264", "-preset", "slow", "-crf", "12", "-tune", tune, "-pix_fmt", "yuv420p"]
    if quality == "max":
        return ["-c:v", "libx265", "-preset", "slow", "-crf", "12", "-pix_fmt", "yuv420p10le",
                "-x265-params", "log-level=error"]
    if quality == "prores":
        return ["-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0", "-pix_fmt", "yuv422p10le"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p"]


def audio_codec_args(quality):
    if quality == "prores":
        return ["-c:a", "pcm_s16le"]
    return ["-c:a", "aac", "-b:a", "192k" if quality == "std" else "320k"]


def container_args(quality):
    args = ["-movflags", "+faststart"]
    if quality == "max":
        args += ["-tag:v", "hvc1"]
    return args


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
DEFAULTS = {
    "conv_fmt": "mp4",
    "conv_quality": "Maximale",
    "conv_size": "Taille d'origine",
    "conv_dir": "",
    "conv_pdf_one": True,
    "browser": "firefox",
    "download_dir": DOWNLOAD_DEFAULT,
    "max_parallel": 2,
    "open_folder": False,
    "allow_playlist": False,
    "compat_editing": True,
    "auto_update": True,
    "update_interval_h": 6,
    "update_delay_h": 0,
    "last_update_check": "",
    "ffmpeg_last_check": "",
    "ffmpeg_version": "",
    "last_kind": "video",
    "last_audio_fmt": "MP3",
    "last_video_fmt": "MP4",
    "last_quality": "max",
    "up_mode": "real",
    "up_model_real": "4xNomos8kSC",
    "up_model_anime": "realesr-animevideov3",
    "up_model_b_real": "",
    "up_model_b_anime": "",
    "up_factor": 2,
    "up_fx": dict(FX_DEFAULT),
    "up_clean": "Aucun",
    "up_quality": "high",
    "theme": "auto",
    "watch": [],
    "comfy_python": "",
    "comfy_main": "",
    "comfy_base": "",
}


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        data = read_json(CONFIG_PATH, {})
        if isinstance(data, dict):
            self.update({k: v for k, v in data.items() if k in DEFAULTS})
        self._lock = threading.Lock()

    def save(self):
        with self._lock:
            try:
                write_json(CONFIG_PATH, dict(self))
            except Exception as e:
                log_error(f"config: {e}")

    def dirs(self):
        base = self["download_dir"]
        return {
            "audio": os.path.join(base, "Musiques"),
            "video": os.path.join(base, "Vidéos"),
            "film": os.path.join(base, "Films"),
        }


# --------------------------------------------------------------------------
# Historique
# --------------------------------------------------------------------------
class History:
    def __init__(self):
        self._lock = threading.Lock()
        items = read_json(HISTORY_PATH, None)
        if not isinstance(items, list):
            items = self._import_legacy()
            self.items = items
            self.save()
        else:
            self.items = items

    def _import_legacy(self):
        items = []
        if not os.path.exists(LEGACY_LOG):
            return items
        try:
            with open(LEGACY_LOG, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except Exception:
            return items
        for line in lines:
            parts = [p.strip() for p in line.split(" | ")]
            if len(parts) < 6:
                continue
            date = parts[0][-19:]
            mode, fmt, link, path = parts[1], parts[2], parts[4], " | ".join(parts[5:])
            kind = "audio" if mode == "audio" else ("film" if os.sep + "Films" + os.sep in path else "video")
            ext = os.path.splitext(path)[1].lstrip(".").upper()
            size = os.path.getsize(path) if os.path.exists(path) else 0
            items.append({
                "id": uuid.uuid4().hex[:10], "date": date,
                "title": os.path.splitext(os.path.basename(path))[0],
                "url": link, "kind": kind, "fmt": ext or fmt.upper(),
                "quality": "max", "path": path, "size": size,
                "status": "Terminé", "error": "",
            })
        items.reverse()
        return items

    def save(self):
        with self._lock:
            try:
                write_json(HISTORY_PATH, self.items)
            except Exception as e:
                log_error(f"historique: {e}")

    def add(self, entry):
        with self._lock:
            self.items.insert(0, entry)
            del self.items[2000:]
        self.save()

    def remove(self, ids):
        ids = set(ids)
        with self._lock:
            self.items = [i for i in self.items if i.get("id") not in ids]
        self.save()

    def clear(self):
        with self._lock:
            self.items = []
        self.save()

    def get(self, iid):
        for i in self.items:
            if i.get("id") == iid:
                return i
        return None


# --------------------------------------------------------------------------
# Verrou outils : empêche de remplacer yt-dlp / ffmpeg pendant qu'ils tournent
# --------------------------------------------------------------------------
class ToolGate:
    def __init__(self):
        self._cond = threading.Condition()
        self._users = 0
        self._updating = False

    def acquire(self):
        with self._cond:
            while self._updating:
                self._cond.wait()
            self._users += 1

    def release(self):
        with self._cond:
            self._users -= 1
            self._cond.notify_all()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *a):
        self.release()

    def begin_exclusive(self):
        with self._cond:
            self._updating = True
            while self._users > 0:
                self._cond.wait()

    def end_exclusive(self):
        with self._cond:
            self._updating = False
            self._cond.notify_all()


# --------------------------------------------------------------------------
# Mises à jour (yt-dlp + ffmpeg)
# --------------------------------------------------------------------------
class Updater:
    def __init__(self, app):
        self.app = app
        self.lock = threading.Lock()
        log = read_json(UPDATE_LOG_PATH, [])
        self.log = log if isinstance(log, list) else []

    def add_log(self, comp, action, detail):
        self.log.insert(0, {"date": now_str(), "comp": comp, "action": action, "detail": detail})
        del self.log[300:]
        try:
            write_json(UPDATE_LOG_PATH, self.log)
        except Exception as e:
            log_error(f"journal maj: {e}")
        self.app.post(self.app.refresh_update_log)

    # ---- versions installées
    @staticmethod
    def ytdlp_version(path=YTDLP):
        if not os.path.exists(path):
            return ""
        try:
            return run([path, "--version"], timeout=30).stdout.strip().splitlines()[0]
        except Exception:
            return ""

    @staticmethod
    def ffmpeg_version(path=None):
        path = path or ffmpeg_exe()
        if not path or not os.path.exists(path):
            return ""
        try:
            first = run([path, "-version"], timeout=20).stdout.splitlines()[0]
            m = re.search(r"version\s+(\S+)", first)
            v = m.group(1) if m else ""
            m2 = re.match(r"(\d+(?:\.\d+)*)", v)
            return m2.group(1) if m2 else v
        except Exception:
            return ""

    # ---- point d'entrée
    def check_all(self, manual=False, blocking=False):
        if not self.lock.acquire(blocking=blocking):
            return False
        try:
            self.app.post(self.app.on_update_state, True)
            try:
                self._update_ytdlp(manual)
            except Exception as e:
                log_error(f"maj yt-dlp: {e}")
                self.add_log("yt-dlp", "Échec", f"Erreur inattendue : {e}")
            try:
                self._update_ffmpeg(manual)
            except Exception as e:
                log_error(f"maj ffmpeg: {e}")
                self.add_log("ffmpeg", "Échec", f"Erreur inattendue : {e}")
            self.app.cfg["last_update_check"] = now_str()
            self.app.cfg.save()
        finally:
            self.lock.release()
            self.app.post(self.app.on_update_state, False)
            self.app.refresh_env_async()
        return True

    def _progress(self, label):
        def cb(done, total):
            if total:
                self.app.set_status(f"{label} {done * 100 // total} %")
        return cb

    # ---- yt-dlp
    def _update_ytdlp(self, manual):
        self.app.set_status("Recherche de mises à jour de yt-dlp…")
        try:
            rel = json.loads(http_get(YTDLP_API).decode("utf-8"))
        except Exception as e:
            if manual or not os.path.exists(YTDLP):
                self.add_log("yt-dlp", "Échec", f"Impossible de joindre GitHub ({e})")
            return
        if rel.get("draft") or rel.get("prerelease"):
            return
        tag = rel.get("tag_name", "")
        cur = self.ytdlp_version()
        if cur and parse_ver(tag) <= parse_ver(cur):
            if manual:
                self.add_log("yt-dlp", "À jour", f"Version {cur}")
            return

        delay = int(self.app.cfg.get("update_delay_h", 0) or 0)
        if cur and delay:
            try:
                pub = datetime.fromisoformat(rel["published_at"].replace("Z", "+00:00"))
                age_h = (datetime.now(timezone.utc) - pub).total_seconds() / 3600
                if age_h < delay:
                    self.add_log("yt-dlp", "En attente",
                                 f"{tag} sortie il y a {age_h:.0f} h — installation après {delay} h")
                    return
            except Exception:
                pass

        assets = {a.get("name"): a.get("browser_download_url") for a in rel.get("assets", [])}
        exe_url, sums_url = assets.get(YTDLP_ASSET), assets.get("SHA2-256SUMS")
        if not exe_url or not sums_url:
            self.add_log("yt-dlp", "Refusée", f"{tag} : fichiers officiels incomplets")
            return
        if not exe_url.startswith("https://github.com/yt-dlp/yt-dlp/"):
            self.add_log("yt-dlp", "Refusée", f"{tag} : origine du fichier inattendue")
            return

        expected = None
        for line in http_get(sums_url).decode("utf-8", "replace").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].lstrip("*") == YTDLP_ASSET:
                expected = parts[0].lower()
        if not expected:
            self.add_log("yt-dlp", "Refusée", f"{tag} : empreinte SHA-256 introuvable")
            return

        os.makedirs(DEP_DIR, exist_ok=True)
        tmp = YTDLP + ".new"
        http_download(exe_url, tmp, self._progress(f"Téléchargement de yt-dlp {tag}…"))
        if not IS_WIN:
            os.chmod(tmp, 0o755)
        if sha256_file(tmp) != expected:
            self._silent_remove(tmp)
            self.add_log("yt-dlp", "Refusée (sécurité)",
                         f"{tag} : empreinte SHA-256 différente de l'officielle — fichier rejeté")
            return
        new_ver = self.ytdlp_version(tmp)
        if not new_ver:
            self._silent_remove(tmp)
            self.add_log("yt-dlp", "Refusée", f"{tag} : le nouveau fichier ne démarre pas")
            return

        self.app.set_status("Installation de yt-dlp (en attente de la fin des téléchargements)…")
        self.app.gate.begin_exclusive()
        try:
            if os.path.exists(YTDLP):
                shutil.copy2(YTDLP, YTDLP + ".bak")
            os.replace(tmp, YTDLP)
        finally:
            self.app.gate.end_exclusive()
        self.add_log("yt-dlp", "Installé" if not cur else "Mis à jour",
                     f"{cur or '—'} → {new_ver} (SHA-256 vérifié, testé)")

    # ---- ffmpeg
    def _update_ffmpeg(self, manual):
        cfg = self.app.cfg
        have = bool(ffmpeg_exe())
        if have and not manual and cfg.get("ffmpeg_last_check"):
            try:
                last = datetime.fromisoformat(cfg["ffmpeg_last_check"])
                if (datetime.now() - last).total_seconds() < 24 * 3600:
                    return
            except Exception:
                pass
        if not IS_WIN:
            if IS_MAC:
                return self._update_ffmpeg_mac(manual, have)
            return      # Linux : ffmpeg du système
        self.app.set_status("Recherche de mises à jour de ffmpeg…")
        try:
            latest = http_get(FFMPEG_VERSION_URL).decode("utf-8", "replace").strip()
        except Exception as e:
            if manual or not have:
                self.add_log("ffmpeg", "Échec", f"Impossible de joindre gyan.dev ({e})")
            return
        cfg["ffmpeg_last_check"] = datetime.now().isoformat(timespec="seconds")
        if not re.fullmatch(r"[\d.]+", latest):
            return
        cur = self.ffmpeg_version(FFMPEG) if os.path.exists(FFMPEG) else ""
        complete = os.path.exists(FFMPEG) and os.path.exists(FFPROBE)
        if cur and complete and parse_ver(latest) <= parse_ver(cur):
            if manual:
                self.add_log("ffmpeg", "À jour", f"Version {cur}")
            return

        expected = http_get(FFMPEG_ZIP_URL + ".sha256").decode("utf-8", "replace").split()
        expected = expected[0].lower() if expected else ""
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            self.add_log("ffmpeg", "Refusée", f"{latest} : empreinte SHA-256 introuvable")
            return

        with tempfile.TemporaryDirectory(prefix="vidio_ff_") as tmpdir:
            zpath = os.path.join(tmpdir, "ffmpeg.zip")
            http_download(FFMPEG_ZIP_URL, zpath, self._progress(f"Téléchargement de ffmpeg {latest}…"),
                          timeout=120)
            if sha256_file(zpath) != expected:
                self.add_log("ffmpeg", "Refusée (sécurité)",
                             f"{latest} : empreinte SHA-256 différente de l'officielle — fichier rejeté")
                return
            new_ff = os.path.join(tmpdir, "ffmpeg.exe")
            new_fp = os.path.join(tmpdir, "ffprobe.exe")
            with zipfile.ZipFile(zpath) as zf:
                for name in zf.namelist():
                    low = name.lower().replace("\\", "/")
                    if low.endswith("/bin/ffmpeg.exe"):
                        with zf.open(name) as src, open(new_ff, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                    elif low.endswith("/bin/ffprobe.exe"):
                        with zf.open(name) as src, open(new_fp, "wb") as dst:
                            shutil.copyfileobj(src, dst)
            if not os.path.exists(new_ff) or not self.ffmpeg_version(new_ff):
                self.add_log("ffmpeg", "Refusée", f"{latest} : le nouveau ffmpeg ne démarre pas")
                return
            os.makedirs(FFMPEG_DIR, exist_ok=True)
            self.app.set_status("Installation de ffmpeg (en attente de la fin des traitements)…")
            self.app.gate.begin_exclusive()
            try:
                for src, dst in ((new_ff, FFMPEG), (new_fp, FFPROBE)):
                    if not os.path.exists(src):
                        continue
                    if os.path.exists(dst):
                        shutil.copy2(dst, dst + ".bak")
                    shutil.copy2(src, dst + ".new")
                    os.replace(dst + ".new", dst)
            finally:
                self.app.gate.end_exclusive()
        cfg["ffmpeg_version"] = latest
        self.add_log("ffmpeg", "Installé" if not cur else "Mis à jour",
                     f"{cur or '—'} → {latest} (SHA-256 vérifié, testé)")

    def _update_ffmpeg_mac(self, manual, have):
        """Mac : ffmpeg et ffprobe officiels de martin-riedl.de (puce Apple ou Intel), SHA-256 vérifié."""
        import platform
        cfg = self.app.cfg
        arch = "arm64" if platform.machine() == "arm64" else "amd64"
        self.app.set_status("Recherche de mises à jour de ffmpeg…")
        urls = {}
        try:
            for name in ("ffmpeg", "ffprobe"):
                req = urllib.request.Request(FFMPEG_MAC_URL.format(arch=arch, name=name),
                                             headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
                with urllib.request.urlopen(req, timeout=30, context=ssl_ctx()) as r:
                    urls[name] = r.geturl()     # adresse finale, qui contient le numéro de version
        except Exception as e:
            if manual or not have:
                self.add_log("ffmpeg", "Échec", f"Impossible de joindre martin-riedl.de ({e})")
            return
        cfg["ffmpeg_last_check"] = datetime.now().isoformat(timespec="seconds")
        m = re.search(r"_([\d.]+)/ffmpeg\.zip$", urls["ffmpeg"])
        latest = m.group(1) if m else ""
        if not latest or not all(u.startswith("https://ffmpeg.martin-riedl.de/") for u in urls.values()):
            self.add_log("ffmpeg", "Refusée", "origine ou version du fichier inattendue")
            return
        cur = self.ffmpeg_version(FFMPEG) if os.path.exists(FFMPEG) else ""
        if cur and os.path.exists(FFPROBE) and parse_ver(latest) <= parse_ver(cur):
            if manual:
                self.add_log("ffmpeg", "À jour", f"Version {cur}")
            return
        with tempfile.TemporaryDirectory(prefix="vidio_ff_") as tmpdir:
            new = {}
            for name, url in urls.items():
                expected = http_get(url + ".sha256").decode("utf-8", "replace").split()
                expected = expected[0].lower() if expected else ""
                if not re.fullmatch(r"[0-9a-f]{64}", expected):
                    self.add_log("ffmpeg", "Refusée", f"{latest} : empreinte SHA-256 introuvable")
                    return
                zpath = os.path.join(tmpdir, name + ".zip")
                http_download(url, zpath, self._progress(f"Téléchargement de {name} {latest}…"), timeout=120)
                if sha256_file(zpath) != expected:
                    self.add_log("ffmpeg", "Refusée (sécurité)",
                                 f"{latest} : empreinte SHA-256 différente de l'officielle — fichier rejeté")
                    return
                with zipfile.ZipFile(zpath) as zf:
                    member = next((n for n in zf.namelist() if n.rstrip("/").split("/")[-1] == name), None)
                    if not member:
                        self.add_log("ffmpeg", "Refusée", f"{latest} : {name} absent de l'archive")
                        return
                    new[name] = os.path.join(tmpdir, name)
                    with zf.open(member) as src, open(new[name], "wb") as dst:
                        shutil.copyfileobj(src, dst)
                os.chmod(new[name], 0o755)
            if not self.ffmpeg_version(new["ffmpeg"]):
                self.add_log("ffmpeg", "Refusée", f"{latest} : le nouveau ffmpeg ne démarre pas")
                return
            os.makedirs(FFMPEG_DIR, exist_ok=True)
            self.app.set_status("Installation de ffmpeg (en attente de la fin des traitements)…")
            self.app.gate.begin_exclusive()
            try:
                for src, dst in ((new["ffmpeg"], FFMPEG), (new["ffprobe"], FFPROBE)):
                    if os.path.exists(dst):
                        shutil.copy2(dst, dst + ".bak")
                    shutil.copy2(src, dst + ".new")
                    os.replace(dst + ".new", dst)
            finally:
                self.app.gate.end_exclusive()
        cfg["ffmpeg_version"] = latest
        self.add_log("ffmpeg", "Installé" if not cur else "Mis à jour",
                     f"{cur or '—'} → {latest} (SHA-256 vérifié, testé)")

    # ---- retour arrière
    def rollback(self):
        restored = []
        if not self.lock.acquire(blocking=False):
            return None
        try:
            self.app.gate.begin_exclusive()
            try:
                for path, name in ((YTDLP, "yt-dlp"), (FFMPEG, "ffmpeg"), (FFPROBE, "ffprobe")):
                    bak = path + ".bak"
                    if os.path.exists(bak):
                        swap = path + ".swap"
                        if os.path.exists(path):
                            os.replace(path, swap)
                        os.replace(bak, path)
                        if os.path.exists(swap):
                            os.replace(swap, bak)
                        restored.append(name)
            finally:
                self.app.gate.end_exclusive()
        finally:
            self.lock.release()
        if restored:
            self.add_log(", ".join(restored), "Restauré", "Retour à la version précédente")
        self.app.refresh_env_async()
        return restored

    @staticmethod
    def _silent_remove(p):
        try:
            os.remove(p)
        except Exception:
            pass


# --------------------------------------------------------------------------
# Téléchargements
# --------------------------------------------------------------------------
FRIENDLY_ERRORS = [
    ("sign in to confirm", "YouTube demande une connexion : choisis ton navigateur dans Paramètres "
                           "et vérifie que tu es connecté à YouTube dedans."),
    ("could not copy", "Impossible de lire les cookies du navigateur : ferme-le ou choisis-en un autre "
                       "dans Paramètres."),
    ("cookie database", "Impossible de lire les cookies du navigateur : ferme-le ou choisis-en un autre "
                        "dans Paramètres."),
    ("failed to decrypt", "Cookies du navigateur illisibles : essaie Firefox ou « Aucun » dans Paramètres."),
    ("unsupported url", "Ce lien n'est pas pris en charge."),
    ("video unavailable", "Vidéo indisponible (supprimée, privée ou bloquée)."),
    ("private video", "Vidéo privée."),
    ("http error 403", "Accès refusé par le site (403)."),
    ("http error 404", "Introuvable (404)."),
    ("no space left", "Disque plein."),
]

# --------------------------------------------------------------------------
# Convertisseur (vidéo, audio, image, PDF)
# --------------------------------------------------------------------------
VIDEO_EXT = (".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".mpg", ".mpeg", ".ts", ".mts",
             ".m2ts", ".3gp", ".ogv")
AUDIO_EXT = (".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".wma", ".aiff", ".aif", ".alac", ".amr",
             ".ac3", ".mka")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".ico", ".jfif", ".tga")

# format de sortie -> (famille, extension, libellé)
CONV_FORMATS = {
    "mp4":   ("video", ".mp4", "MP4 · H.264 (compatible partout)"),
    "mp4h5": ("video", ".mp4", "MP4 · H.265 (plus léger)"),
    "mov":   ("video", ".mov", "MOV · ProRes 422 HQ (montage)"),
    "mkv":   ("video", ".mkv", "MKV · H.264"),
    "webm":  ("video", ".webm", "WebM · VP9 (web)"),
    "gif":   ("gif", ".gif", "GIF animé"),
    "mp3":   ("audio", ".mp3", "MP3"),
    "m4a":   ("audio", ".m4a", "M4A · AAC"),
    "wav":   ("audio", ".wav", "WAV (sans perte)"),
    "flac":  ("audio", ".flac", "FLAC (sans perte, compressé)"),
    "ogg":   ("audio", ".ogg", "OGG · Vorbis"),
    "opus":  ("audio", ".opus", "OPUS"),
    "jpg":   ("image", ".jpg", "JPG"),
    "png":   ("image", ".png", "PNG (sans perte)"),
    "webp":  ("image", ".webp", "WebP"),
    "tiff":  ("image", ".tif", "TIFF (sans perte)"),
    "bmp":   ("image", ".bmp", "BMP"),
    "ico":   ("image", ".ico", "ICO (icône)"),
    "pdf":   ("pdf", ".pdf", "PDF (à partir d'images)"),
}
CONV_GROUPS = (("Vidéo", ("mp4", "mp4h5", "mov", "mkv", "webm", "gif")),
               ("Audio", ("mp3", "m4a", "wav", "flac", "ogg", "opus")),
               ("Image", ("jpg", "png", "webp", "tiff", "bmp", "ico", "pdf")))
CONV_QUALITY = {"Maximale": 0, "Équilibrée": 1, "Légère": 2}
CONV_SIZES = {"Taille d'origine": None, "4K (2160p)": (2160, 3840), "1440p": (1440, 2560),
              "1080p": (1080, 1920), "720p": (720, 1280), "480p": (480, 854)}


def file_family(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".gif":
        return "gif"
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    return ""


def conv_possible(family, fmt):
    out = CONV_FORMATS[fmt][0]
    return {"video": family in ("video", "gif"), "gif": family in ("video", "gif"),
            "audio": family in ("video", "audio"), "image": family in ("image", "gif"),
            "pdf": family in ("image", "gif")}[out]


_ENC_OK = {}


def encoder_ok(enc):
    """L'encodeur matériel (NVIDIA, puce Apple) marche-t-il vraiment sur ce PC ? Testé une seule fois."""
    if enc not in _ENC_OK:
        try:
            r = run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                     "color=c=black:s=1280x720:d=0.2", "-c:v", enc, "-f", "null", "-"], timeout=30)
            _ENC_OK[enc] = r.returncode == 0
        except Exception:
            _ENC_OK[enc] = False
    return _ENC_OK[enc]


def video_enc_args(codec, q):
    """Encodage vidéo : q = 0 (maximale), 1 (équilibrée), 2 (légère)."""
    if codec == "h264":
        if IS_WIN and encoder_ok("h264_nvenc"):
            return ["-c:v", "h264_nvenc", "-preset", "p6", "-tune", "hq", "-rc", "vbr", "-cq", str((17, 22, 27)[q]),
                    "-b:v", "0", "-profile:v", "high", "-pix_fmt", "yuv420p"]
        if IS_MAC and encoder_ok("h264_videotoolbox"):
            return ["-c:v", "h264_videotoolbox", "-q:v", str((72, 60, 48)[q]), "-profile:v", "high",
                    "-pix_fmt", "yuv420p"]
        return ["-c:v", "libx264", "-preset", "medium", "-crf", str((16, 21, 26)[q]), "-profile:v", "high",
                "-pix_fmt", "yuv420p"]
    if codec == "h265":
        if IS_WIN and encoder_ok("hevc_nvenc"):
            return ["-c:v", "hevc_nvenc", "-preset", "p6", "-tune", "hq", "-rc", "vbr", "-cq", str((19, 24, 29)[q]),
                    "-b:v", "0", "-pix_fmt", "yuv420p", "-tag:v", "hvc1"]
        if IS_MAC and encoder_ok("hevc_videotoolbox"):
            return ["-c:v", "hevc_videotoolbox", "-q:v", str((70, 58, 46)[q]), "-pix_fmt", "yuv420p", "-tag:v", "hvc1"]
        return ["-c:v", "libx265", "-preset", "medium", "-crf", str((18, 23, 28)[q]), "-pix_fmt", "yuv420p",
                "-tag:v", "hvc1"]
    if codec == "prores":
        return ["-c:v", "prores_ks", "-profile:v", str((3, 2, 1)[q]), "-pix_fmt", "yuv422p10le"]
    if codec == "vp9":
        return ["-c:v", "libvpx-vp9", "-crf", str((24, 31, 38)[q]), "-b:v", "0", "-row-mt", "1", "-deadline", "good",
                "-cpu-used", "2", "-pix_fmt", "yuv420p"]
    raise ValueError(codec)


def h264_args():
    return video_enc_args("h264", 0)


def audio_enc_args(fmt, q):
    return {
        "mp3": ["-c:a", "libmp3lame", "-q:a", str((0, 2, 5)[q])],
        "m4a": ["-c:a", "aac", "-b:a", ("320k", "192k", "128k")[q]],
        "wav": ["-c:a", "pcm_s24le" if q == 0 else "pcm_s16le"],
        "flac": ["-c:a", "flac", "-compression_level", "8"],
        "ogg": ["-c:a", "libvorbis", "-q:a", str((8, 5, 3)[q])],
        "opus": ["-c:a", "libopus", "-b:a", ("192k", "128k", "96k")[q]],
    }[fmt]


class ConvItem:
    def __init__(self, path):
        self.path = path
        self.family = file_family(path)
        try:
            self.size = os.path.getsize(path)
        except OSError:
            self.size = 0
        self.state = "queued"       # queued / running / done / error / skipped
        self.status = "En attente"
        self.progress = 0.0
        self.out = ""


class Converter:
    """Conversion par lots en arrière-plan (ffmpeg pour la vidéo et l'audio, Pillow pour les images)."""

    def __init__(self):
        self.items = []
        self.running = False
        self.cancel = False
        self.proc = None
        self.current = None
        self.done_count = 0
        self.summary = ""
        self.paused = False
        self.keep = False           # arrêt « reprendre plus tard » : la liste est gardée
        self.opts = {}

    def add(self, paths):
        known = {os.path.normcase(i.path) for i in self.items}
        added = 0
        for p in paths:
            if os.path.isfile(p) and os.path.normcase(p) not in known:
                self.items.append(ConvItem(p))
                known.add(os.path.normcase(p))
                added += 1
        return added

    def start(self, opts, only_pending=False):
        if self.running:
            return
        for it in self.items:
            if only_pending and it.state in ("done", "skipped"):
                continue
            if it.state != "running":
                it.state, it.status, it.progress, it.out = "queued", "En attente", 0.0, ""
        self.opts = dict(opts)
        self.running, self.cancel, self.summary, self.paused, self.keep = True, False, "", False, False
        threading.Thread(target=self._run, args=(dict(opts),), daemon=True).start()

    def stop(self, keep=False):
        if self.paused:
            self.set_paused(False)
        self.keep = keep
        self.cancel = True
        kill_tree(self.proc)

    def set_paused(self, on):
        self.paused = bool(on) and self.running
        suspend_tree(self.proc, self.paused)

    def _wait_pause(self):
        while self.paused and not self.cancel:
            time.sleep(0.2)

    def _out_path(self, it, opts, ext):
        folder = opts.get("dir") or os.path.dirname(it.path)
        os.makedirs(folder, exist_ok=True)
        return unique_path(os.path.join(folder, os.path.splitext(os.path.basename(it.path))[0] + ext))

    def _run(self, opts):
        fmt, ok, bad = opts["fmt"], 0, 0
        try:
            todo = [i for i in self.items if i.state == "queued"]
            pdf_pages = []
            for it in todo:
                self._wait_pause()
                if self.cancel:
                    break
                if not conv_possible(it.family, fmt):
                    it.state, it.status = "skipped", "Ignoré : pas convertible en " + CONV_FORMATS[fmt][2].split(" ·")[0]
                    continue
                self.current, it.state, it.status = it, "running", "Conversion…"
                try:
                    if CONV_FORMATS[fmt][0] == "pdf" and opts.get("pdf_one"):
                        pdf_pages.append(it)
                        it.status, it.progress = "Ajoutée au PDF", 100.0
                        it.state = "done"
                        continue
                    self._convert(it, opts)
                    if self.cancel:
                        if self.keep:
                            it.state, it.status, it.progress = "queued", "Mis de côté", 0.0
                        else:
                            it.state, it.status = "error", "Annulé"
                        break
                    it.state, it.status, it.progress = "done", "Terminé", 100.0
                    ok += 1
                except Exception as e:
                    it.state, it.status = "error", "Échec : " + str(e)[:160]
                    bad += 1
                    log_error(f"conversion {it.path}: {e}")
            if pdf_pages and not self.cancel:
                try:
                    out = self._pdf(pdf_pages, opts)
                    for it in pdf_pages:
                        it.out, it.status = out, "Terminé (PDF commun)"
                    ok += len(pdf_pages)
                except Exception as e:
                    for it in pdf_pages:
                        it.state, it.status = "error", "Échec : " + str(e)[:160]
                    bad += len(pdf_pages)
            if self.cancel and self.keep:
                for it in self.items:
                    if it.state == "queued":
                        it.status = "Mis de côté"
            self.summary = ("Mis de côté : reprends quand tu veux." if self.cancel and self.keep else
                            "Annulé." if self.cancel else
                            f"Terminé : {ok} fichier{'s' if ok > 1 else ''} converti{'s' if ok > 1 else ''}"
                            + (f", {bad} en échec." if bad else "."))
        finally:
            self.current, self.proc, self.running = None, None, False
            self.done_count += 1

    # ---- images
    def _open_image(self, it, opts):
        im = Image.open(it.path)
        im.load()
        size = CONV_SIZES.get(opts.get("size"))
        if size:
            long_side = size[1]
            if max(im.size) > long_side:
                r = long_side / max(im.size)
                im = im.resize((max(1, round(im.width * r)), max(1, round(im.height * r))), Image.LANCZOS)
        return im

    @staticmethod
    def _flat(im):
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            return bg
        return im.convert("RGB")

    def _pdf(self, items, opts):
        pages = [self._flat(self._open_image(i, opts)) for i in items]
        first = items[0]
        out = self._out_path(first, opts, ".pdf")
        if len(items) > 1:
            out = unique_path(os.path.join(os.path.dirname(out), "Images.pdf"))
        pages[0].save(out, "PDF", resolution=300.0, save_all=True, append_images=pages[1:])
        return out

    def _image(self, it, opts):
        if not HAS_PIL:
            raise RuntimeError("Pillow est absent.")
        fmt, q = opts["fmt"], CONV_QUALITY.get(opts.get("quality"), 0)
        im = self._open_image(it, opts)
        out = self._out_path(it, opts, CONV_FORMATS[fmt][1])
        if fmt == "jpg":
            self._flat(im).save(out, "JPEG", quality=(95, 85, 72)[q], subsampling=0 if q == 0 else 2,
                                optimize=True, progressive=True)
        elif fmt == "png":
            (im if im.mode in ("RGB", "RGBA", "L", "LA", "P") else im.convert("RGBA")).save(out, "PNG", optimize=q > 0)
        elif fmt == "webp":
            im = im if im.mode in ("RGB", "RGBA") else im.convert("RGBA")
            im.save(out, "WEBP", quality=(92, 80, 65)[q], method=6, lossless=False)
        elif fmt == "tiff":
            im.save(out, "TIFF", compression="tiff_lzw")
        elif fmt == "bmp":
            self._flat(im).save(out, "BMP")
        elif fmt == "ico":
            im = im.convert("RGBA")
            side = max(im.size)
            sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
            sq.save(out, "ICO", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256) if n <= max(256, side)])
        elif fmt == "pdf":
            self._flat(im).save(out, "PDF", resolution=300.0)
        it.out = out

    # ---- vidéo, audio, GIF
    def _convert(self, it, opts):
        fmt = opts["fmt"]
        fam = CONV_FORMATS[fmt][0]
        if fam in ("image", "pdf"):
            return self._image(it, opts)
        q = CONV_QUALITY.get(opts.get("quality"), 0)
        size = CONV_SIZES.get(opts.get("size"))
        ff = ffmpeg_exe()
        if not ff:
            raise RuntimeError("ffmpeg est absent (il s'installe au premier lancement).")
        out = self._out_path(it, opts, CONV_FORMATS[fmt][1])
        _, a_codec, dur = media_codecs(it.path)
        cmd = [ff, "-y", "-hide_banner", "-nostats", "-progress", "pipe:1", "-i", it.path]
        if fam == "audio":
            cmd += ["-map", "0:a:0", "-vn", "-map_metadata", "0"] + audio_enc_args(fmt, q)
        elif fam == "gif":
            fps, width = (15, 12, 10)[q], (size[1] if size else (720, 540, 400)[q])
            cmd += ["-filter_complex", f"[0:v]fps={fps},scale='min(iw,{width})':-2:flags=lanczos,split[a][b];"
                                       f"[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a",
                    "-loop", "0"]
        else:
            codec = {"mp4": "h264", "mkv": "h264", "mp4h5": "h265", "mov": "prores", "webm": "vp9"}[fmt]
            cmd += ["-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0"]
            if size:
                cmd += ["-vf", f"scale=-2:'min(ih,{size[0]})':flags=lanczos"]
            cmd += video_enc_args(codec, q)
            if fmt == "webm":
                cmd += ["-c:a", "libopus", "-b:a", ("192k", "160k", "96k")[q]]
            elif fmt == "mov":
                cmd += ["-c:a", "pcm_s16le"]
            elif a_codec == "aac" and q == 0:
                cmd += ["-c:a", "copy"]
            else:
                cmd += ["-c:a", "aac", "-b:a", ("320k", "192k", "128k")[q]]
            if fmt in ("mp4", "mp4h5", "mov"):
                cmd += ["-movflags", "+faststart"]
        cmd.append(out)
        tail = []
        self.proc = popen(cmd)
        for line in self.proc.stdout:
            line = line.strip()
            if line.startswith("out_time_us=") and dur:
                try:
                    it.progress = min(99.0, int(line.split("=")[1]) / 1e6 / dur * 100)
                except ValueError:
                    pass
            elif line and "=" not in line:
                tail.append(line)
                del tail[:-6]
        rc = self.proc.wait()
        self.proc = None
        if self.cancel or rc != 0:
            try:
                os.remove(out)
            except OSError:
                pass
            if not self.cancel:
                raise RuntimeError(" ".join(tail[-2:])[:200] or f"ffmpeg code {rc}")
            return
        it.out = out


# cookies du navigateur illisibles (navigateur absent, ouvert, ou Chrome qui les chiffre) : on refait sans
COOKIE_ERRORS = ("could not copy", "could not find", "failed to decrypt", "dpapi", "permission denied", "database",
                 "unsupported browser", "app-bound", "keyring")


def cookie_error(low):
    return "dpapi" in low or "app-bound" in low or "cookie" in low and any(k in low for k in COOKIE_ERRORS)

RETRY_AFTER_UPDATE = ("http error 403", "requested format is not available", "nsig",
                      "unable to extract", "signature", "player")


class Job:
    def __init__(self, url, kind, fmt, quality, compat):
        self.id = uuid.uuid4().hex[:10]
        self.url = url
        self.kind = kind
        self.fmt = fmt
        self.quality = quality
        self.compat = compat
        self.state = "queued"          # queued / running / done / error / cancelled
        self.status = "En attente"
        self.progress = 0.0
        self.part = 1
        self.speed = ""
        self.eta = ""
        self.size = ""
        self.title = url
        self.path = ""
        self.error = ""
        self.proc = None
        self.cancel = False
        self.started = 0.0
        self.updated_once = False
        self.simple_format = False
        self.no_cookies = False
        self.pausing = False

    def to_dict(self):
        return {"url": self.url, "kind": self.kind, "fmt": self.fmt, "quality": self.quality,
                "compat": self.compat, "title": self.title, "progress": self.progress, "id": self.id}

    @classmethod
    def from_dict(cls, d):
        j = cls(d["url"], d["kind"], d["fmt"], d["quality"], d.get("compat", True))
        j.id = d.get("id") or j.id
        j.title = d.get("title") or j.url
        j.progress = float(d.get("progress") or 0)
        j.state, j.status = "paused", "Mis de côté — reprise quand tu veux"
        return j


class DownloadManager:
    def __init__(self, app):
        self.app = app
        self.jobs = []
        self._lock = threading.Lock()
        threading.Thread(target=self._dispatch, daemon=True).start()

    def add(self, job):
        with self._lock:
            self.jobs.append(job)

    def running(self):
        return [j for j in self.jobs if j.state == "running"]

    def _dispatch(self):
        while True:
            try:
                limit = max(1, int(self.app.cfg.get("max_parallel", 2)))
                with self._lock:
                    active = sum(1 for j in self.jobs if j.state == "running")
                    nxt = next((j for j in self.jobs if j.state == "queued"), None)
                    if nxt and active < limit:
                        nxt.state = "running"
                        nxt.status = "Préparation"
                        threading.Thread(target=self._run_job, args=(nxt,), daemon=True).start()
                        continue
            except Exception as e:
                log_error(f"dispatch: {e}")
            time.sleep(0.3)

    def cancel(self, job):
        if job.state == "queued":
            job.state, job.status = "cancelled", "Annulé"
        elif job.state == "running":
            job.cancel = True
            job.status = "Annulation…"
            kill_tree(job.proc)

    def pause(self, job):
        """Pause d'un téléchargement : yt-dlp est arrêté, le fichier partiel (.part) est gardé et
        repris là où il en était."""
        if job.state == "queued":
            job.state, job.status = "paused", "En pause"
        elif job.state == "running":
            job.pausing = job.cancel = True
            job.status = "Mise en pause…"
            kill_tree(job.proc)

    def resume(self, job):
        if job.state in ("paused", "error"):
            job.cancel = job.pausing = False
            job.state, job.status, job.speed, job.eta = "queued", "En attente", "", ""

    def retry(self, job):
        nj = Job(job.url, job.kind, job.fmt, job.quality, job.compat)
        if job.title != job.url:
            nj.title = job.title
        self.add(nj)
        return nj

    def clear_finished(self):
        with self._lock:
            self.jobs = [j for j in self.jobs if j.state in ("queued", "running", "paused")]

    # ---- construction de la commande yt-dlp
    def build_cmd(self, job):
        cfg, env = self.app.cfg, self.app.env
        out_dir = cfg.dirs()[job.kind]
        os.makedirs(out_dir, exist_ok=True)
        has_ff = bool(ffmpeg_exe())
        cmd = [
            YTDLP, "--newline", "--progress", "--windows-filenames", "--no-mtime",
            "--progress-template",
            "download:VIDIOPROG|%(progress._percent_str)s|%(progress._speed_str)s|"
            "%(progress._eta_str)s|%(progress._total_bytes_str)s|%(progress._total_bytes_estimate_str)s",
            "-o", os.path.join(out_dir, "%(title).150B.%(ext)s"),
        ]
        if not cfg.get("allow_playlist"):
            cmd.append("--no-playlist")
        if has_ff:
            cmd += ["--ffmpeg-location", os.path.dirname(ffmpeg_exe()), "--embed-metadata"]
        browser = (cfg.get("browser") or "aucun").lower()
        if browser != "aucun" and not job.no_cookies:
            cmd += ["--cookies-from-browser", browser]
        if env.get("node") and env.get("js_flag"):
            cmd += ["--js-runtimes", "node"]

        fmt = job.fmt.lower()
        if job.kind == "audio":
            if job.simple_format:
                cmd += ["-f", "best"]
            elif fmt == "m4a":
                cmd += ["-f", "bestaudio[ext=m4a]/bestaudio/best"]
            else:
                cmd += ["-f", "bestaudio/best"]
            cmd += ["-x", "--audio-format", fmt, "--audio-quality", "0"]
        else:
            if not has_ff:
                cmd += ["-f", "best" if job.quality == "max" else f"best[height<={job.quality}]/best"]
            elif job.simple_format:     # 2e essai : n'importe quel format, mais toujours le plus haut possible
                cmd += ["-f", "bv*+ba/b", "--merge-output-format", fmt,
                        "-S", "res" if job.quality == "max" else f"res:{job.quality}"]
            elif fmt == "webm":
                sel = "bv*[ext=webm]+ba[ext=webm]/bv*+ba/b"
                cmd += ["-f", sel, "--merge-output-format", "webm"]
                if job.quality != "max":
                    cmd += ["-S", f"res:{job.quality}"]
            else:
                # D'abord la résolution (la plus haute, ou la plus proche du choix), puis les images/s ;
                # le H.264 n'est préféré qu'à résolution égale. Avant, « compatible montage » passait en
                # premier et YouTube ne propose souvent le H.264 qu'en 360p : la vidéo sortait en 360p.
                sort = ["res" if job.quality == "max" else f"res:{job.quality}", "fps"]
                if job.compat:
                    sort += ["vcodec:h264", "acodec:aac"]
                cmd += ["-f", "bv*+ba/b", "--merge-output-format", fmt, "-S", ",".join(sort)]
        cmd.append(job.url)
        return cmd, out_dir

    # ---- exécution
    def _run_job(self, job):
        job.started = time.time()
        try:
            if not os.path.exists(YTDLP):
                self.app.set_status("Installation de yt-dlp…")
                self.app.updater.check_all(blocking=True)
            ok, errors = self._exec(job)
            low = " ".join(errors).lower()
            if not ok and not job.cancel and not job.no_cookies and cookie_error(low) \
                    and (self.app.cfg.get("browser") or "aucun").lower() != "aucun":
                # cookies illisibles : la plupart des vidéos passent sans, on réessaie tout de suite
                job.no_cookies = True
                job.status = "Nouvel essai sans les cookies du navigateur…"
                job.progress, job.part = 0.0, 1
                ok, errors = self._exec(job)
                low = " ".join(errors).lower()
            if not ok and not job.cancel and not job.updated_once and \
                    any(k in low for k in RETRY_AFTER_UPDATE):
                job.updated_once = True
                job.status = "Mise à jour de yt-dlp puis nouvel essai…"
                self.app.updater.check_all(manual=False, blocking=True)
                if "requested format is not available" in low:
                    job.simple_format = True
                job.progress, job.part = 0.0, 1
                ok, errors = self._exec(job)
            if ok and job.compat and job.kind != "audio" and not job.cancel:
                ok, errors = self._make_compatible(job, errors)
            self._finish(job, ok, errors)
        except Exception as e:
            log_error(f"job {job.url}: {e}")
            self._finish(job, False, [str(e)])

    def _make_compatible(self, job, errors):
        """« Compatible montage » : la meilleure qualité est souvent en VP9 ou AV1 ; elle est alors
        convertie en H.264 / AAC haute qualité (carte graphique si possible), à la même résolution."""
        path = job.path
        if not path or not os.path.exists(path):
            return True, errors
        v, a, dur = media_codecs(path)
        if v in ("", "h264") and a in ("", "aac"):
            return True, errors
        job.status, job.progress, job.speed, job.eta = "Conversion H.264 (montage)", 0.0, "", ""
        tmp = os.path.splitext(path)[0] + ".h264tmp" + os.path.splitext(path)[1]
        cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-nostats", "-progress", "pipe:1", "-i", path,
               "-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0"]
        cmd += h264_args() if v != "h264" else ["-c:v", "copy"]
        cmd += ["-c:a", "copy"] if a in ("", "aac") else ["-c:a", "aac", "-b:a", "320k"]
        if path.lower().endswith((".mp4", ".mov")):
            cmd += ["-movflags", "+faststart"]
        cmd.append(tmp)
        self.app.gate.acquire()
        try:
            job.proc = popen(cmd)
            for line in job.proc.stdout:
                if line.startswith("out_time_us=") and dur:
                    try:
                        job.progress = min(99.0, int(line.split("=")[1]) / 1e6 / dur * 100)
                    except ValueError:
                        pass
            rc = job.proc.wait()
        finally:
            self.app.gate.release()
            job.proc = None
        if job.cancel or rc != 0 or not os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
            if job.cancel:
                return False, ["Annulé"]
            log_error(f"conversion H.264 impossible ({path}), fichier d'origine gardé")
            return True, errors
        os.replace(tmp, path)
        job.progress = 100.0
        return True, errors

    def _exec(self, job):
        cmd, out_dir = self.build_cmd(job)
        errors, tail = [], []
        last_pct = 0.0
        self.app.gate.acquire()
        try:
            job.status = "Connexion"
            job.proc = popen(cmd)
            for raw in job.proc.stdout:
                line = raw.rstrip("\r\n")
                if not line:
                    continue
                tail.append(line)
                del tail[:-40]
                if line.startswith("VIDIOPROG|"):
                    p = line.split("|")
                    try:
                        pct = float(p[1].strip().rstrip("%"))
                    except Exception:
                        pct = job.progress
                    if pct + 30 < last_pct:
                        job.part += 1
                    last_pct = pct
                    job.progress = pct
                    job.speed = "" if "N/A" in p[2] or "Unknown" in p[2] else p[2].strip()
                    job.eta = "" if "N/A" in p[3] or "Unknown" in p[3] else p[3].strip()
                    size = p[4].strip() if "N/A" not in p[4] else (p[5].strip() if len(p) > 5 else "")
                    job.size = "" if "N/A" in size else size
                    job.status = "Téléchargement" + (f" (partie {job.part})" if job.part > 1 else "")
                elif "Destination:" in line and line.startswith(("[download]", "[ExtractAudio]",
                                                                "[VideoRemuxer]", "[VideoConvertor]")):
                    dest = line.split("Destination:", 1)[1].strip()
                    if dest:
                        job.path = dest
                        if job.title == job.url:
                            job.title = re.sub(r"\.f\d+$", "", os.path.splitext(os.path.basename(dest))[0])
                    if line.startswith("[download]"):
                        job.status = "Téléchargement"
                    else:
                        job.status = "Finalisation"
                elif "Merging formats into" in line:
                    dest = line.split("Merging formats into", 1)[1].strip().strip('"')
                    if dest:
                        job.path = dest
                    job.status = "Fusion audio / vidéo"
                    job.progress = 100.0
                elif "has already been downloaded" in line:
                    m = re.search(r"\[download\]\s+(.+?)\s+has already been downloaded", line)
                    if m:
                        job.path = m.group(1).strip()
                    job.status = "Déjà téléchargé"
                    job.progress = 100.0
                elif line.startswith(("[Merger]", "[ExtractAudio]", "[VideoConvertor]", "[VideoRemuxer]",
                                      "[FixupM", "[Metadata]", "[EmbedThumbnail]")):
                    job.status = "Finalisation"
                    job.progress = 100.0
                elif line.startswith("ERROR:"):
                    errors.append(line[6:].strip())
            rc = job.proc.wait()
        finally:
            self.app.gate.release()
            job.proc = None
        if job.cancel:
            return False, ["Annulé"]
        if rc == 0:
            if not job.path or not os.path.exists(job.path):
                job.path = self._guess_output(out_dir, job.started) or job.path
            return True, errors
        if not errors:
            errors = [t for t in tail[-3:] if not t.startswith("VIDIO")] or [f"Code de sortie {rc}"]
        return False, errors

    @staticmethod
    def _guess_output(out_dir, since):
        best, best_t = None, 0
        try:
            for name in os.listdir(out_dir):
                p = os.path.join(out_dir, name)
                if name.endswith((".part", ".ytdl", ".tmp")) or not os.path.isfile(p):
                    continue
                t = os.path.getmtime(p)
                if t >= since - 5 and t > best_t:
                    best, best_t = p, t
        except Exception:
            pass
        return best

    def _finish(self, job, ok, errors):
        if job.pausing:
            job.state, job.status, job.speed, job.eta = "paused", "En pause", "", ""
            job.cancel = False
            return
        if job.cancel:
            job.state, job.status = "cancelled", "Annulé"
            return
        size = 0
        if ok and job.path and os.path.exists(job.path):
            size = os.path.getsize(job.path)
            job.title = os.path.splitext(os.path.basename(job.path))[0] if job.title == job.url else job.title
            job.state, job.status, job.progress = "done", "Terminé", 100.0
            job.size = human_size(size)
            job.speed = job.eta = ""
            if self.app.cfg.get("open_folder"):
                self.app.post(reveal_in_folder, job.path)
        elif ok:
            job.state, job.status = "done", "Terminé"
            job.progress = 100.0
        else:
            job.state = "error"
            job.error = self.friendly(errors)
            job.status = "Échec"
            job.speed = job.eta = ""
        self.app.history.add({
            "id": uuid.uuid4().hex[:10], "date": now_str(), "title": job.title,
            "url": job.url, "kind": job.kind, "fmt": job.fmt, "quality": job.quality,
            "compat": job.compat, "path": job.path, "size": size,
            "status": "Terminé" if job.state == "done" else "Échec", "error": job.error,
        })
        self.app.post(self.app.refresh_history)
        if job.state == "error":
            self.app.set_status(f"Échec : {job.error}")
        else:
            self.app.set_status(f"Terminé : {job.title}")

    @staticmethod
    def friendly(errors):
        text = " ".join(errors)
        low = text.lower()
        for key, msg in FRIENDLY_ERRORS:
            if key in low:
                return msg
        first = errors[0] if errors else "Erreur inconnue"
        first = re.sub(r"^\[[^\]]+\]\s*[\w-]+:\s*", "", first)
        return first[:300]


# --------------------------------------------------------------------------
# Upscaling
# --------------------------------------------------------------------------
@contextlib.contextmanager
def clean_dll_dir():
    """Dans l'exe, Moby impose ses propres DLL : un autre programme (Python du moteur, uv) ne doit pas en
    hériter. Les processus lancés dans ce bloc démarrent avec la recherche de DLL normale."""
    frozen = getattr(sys, "frozen", False) and IS_WIN
    if frozen:
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        yield
    finally:
        if frozen:
            ctypes.windll.kernel32.SetDllDirectoryW(getattr(sys, "_MEIPASS", None))


def python_works(py):
    """Le Python installé par uv démarre-t-il ?"""
    if not py or not os.path.isfile(py):
        return False
    try:
        rc, out = py_run([py, "-c", "print('ok')"], 60)
        return rc == 0 and "ok" in out
    except Exception:
        return False


def py_run(cmd, timeout=600):
    """Lance un autre Python (ou uv) et renvoie (code de retour, sortie)."""
    with clean_dll_dir():
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, env=py_env())
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p)
        return 1, ""
    return p.returncode, out


class EngineInstaller:
    """Installe Real-ESRGAN ou le moteur SeedVR2 dans Dependances, en arrière-plan, un composant à la fois.
    Une installation interrompue reprend là où elle s'était arrêtée."""
    LABELS = {"esrgan": "Real-ESRGAN", "seedvr2": "SeedVR2", "models": "Modèles"}

    def __init__(self):
        self.running = ""           # composant en cours d'installation
        self.progress = 0.0
        self.status = ""
        self.error = ""
        self.cancel = False
        self.proc = None
        self.done = 0               # augmente à chaque fin d'installation (l'interface se met à jour)
        self.keys = []              # modèles à télécharger (what == "models")

    def start(self, what, keys=None):
        if self.running:
            return
        self.keys = list(keys or [])
        self.running, self.cancel, self.error, self.progress = what, False, "", 0.0
        self.status = "Préparation…"
        threading.Thread(target=self._run, args=(what,), daemon=True).start()

    def stop(self):
        self.cancel = True
        self.status = "Annulation…"
        kill_tree(self.proc)

    def _run(self, what):
        try:
            {"esrgan": self._esrgan, "seedvr2": self._seedvr2, "models": self._models}[what]()
            self.progress = 100.0
            self.status = "Modèles téléchargés." if what == "models" else f"{self.LABELS[what]} est installé."
        except Exception as e:
            if self.cancel:
                self.status = "Installation annulée : elle reprendra là où elle s'est arrêtée."
            else:
                self.error = str(e)
                self.status = "Échec de l'installation : " + str(e)
                log_error(f"installation {what}: {e}")
        finally:
            _COMFY_CACHE[0] = 0.0
            self.proc = None
            self.running = ""
            self.done += 1

    # ---- outils
    def _check(self):
        if self.cancel:
            raise RuntimeError("annulé")

    def _step(self, lo, hi, text):
        self.status, self.progress = text, float(lo)
        return lambda f: setattr(self, "progress", lo + (hi - lo) * max(0.0, min(1.0, f)))

    def _download(self, url, dest, lo, hi, text):
        set_p = self._step(lo, hi, text)
        tmp = dest + ".part"

        def cb(done, total):
            self._check()
            if total:
                set_p(done / total)
                self.status = f"{text} ({human_size(done)} / {human_size(total)})"

        try:
            http_download(url, tmp, cb, timeout=60)
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    @staticmethod
    def _extract(archive, dest):
        """Décompresse une archive (zip ou tar.gz) et renvoie le dossier qui contient vraiment les fichiers."""
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest)
        if archive.lower().endswith(".zip") or zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(dest)
        else:
            import tarfile
            with tarfile.open(archive) as tf:
                tf.extractall(dest)
        inner = dest
        while True:
            items = os.listdir(inner)
            if len(items) == 1 and os.path.isdir(os.path.join(inner, items[0])):
                inner = os.path.join(inner, items[0])
            else:
                return inner

    def _run_cmd(self, cmd, lo, hi, text, env, expect=0, watch=None, timeout=4 * 3600):
        """Lance une commande d'installation ; la progression suit le volume téléchargé dans « watch »."""
        set_p = self._step(lo, hi, text)
        logp = os.path.join(SEEDVR_DIR, "installation.log")
        with open(logp, "a", encoding="utf-8", errors="replace") as lf:
            lf.write(f"\n[{now_str()}] {' '.join(cmd)}\n")
            lf.flush()
            with clean_dll_dir():
                self.proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                             creationflags=NO_WINDOW, env=env)
            t0 = last = time.time()
            base = dir_size(watch) if expect and watch else 0     # déjà présent avant cette étape
            while self.proc.poll() is None:
                time.sleep(0.5)
                if self.cancel:
                    kill_tree(self.proc)
                    raise RuntimeError("annulé")
                if time.time() - t0 > timeout:
                    kill_tree(self.proc)
                    raise RuntimeError(f"{text} : beaucoup trop long, interrompu.")
                if time.time() - last > 2:
                    last = time.time()
                    got = max(0, dir_size(watch) - base) if expect and watch else 0
                    set_p(min(0.97, got / expect if expect else (time.time() - t0) / 300))
                    if expect:
                        self.status = f"{text} ({human_size(got)} / ≈ {human_size(expect)})"
            rc = self.proc.returncode
        self.proc = None
        if rc != 0:
            try:
                with open(logp, "r", encoding="utf-8", errors="replace") as f:
                    tail = " | ".join(x.strip() for x in f.read().splitlines()[-4:] if x.strip())
            except Exception:
                tail = ""
            raise RuntimeError(f"{text} a échoué. {tail[:300]}")

    # ---- modèles Real-ESRGAN choisis dans la Bibliothèque
    def _models(self):
        todo = [m for m in (model_by_key(k) for k in self.keys) if m and not is_comfy(m) and not model_installed(m)]
        total = sum(model_size(m) for m in todo) or 1
        done = 0
        for i, m in enumerate(todo):
            if self.cancel:
                raise RuntimeError("annulé")
            self.status = f"Téléchargement de {m['label']} ({i + 1} / {len(todo)})…"
            install_model(m, lambda d, _t, b=done: setattr(self, "progress", 100.0 * (b + d) / total))
            done += model_size(m)

    # ---- Real-ESRGAN
    def _esrgan(self):
        url = ESRGAN_URL.get(PLAT)
        if not url:
            raise RuntimeError("Real-ESRGAN n'existe pas pour ce système.")
        os.makedirs(DEP_DIR, exist_ok=True)
        arch = os.path.join(DEP_DIR, "realesrgan.zip")
        self._download(url, arch, 0, 90, "Téléchargement de Real-ESRGAN")
        self.status = "Décompression de Real-ESRGAN…"
        tmp = ESRGAN_DIR + "_tmp"
        try:
            inner = self._extract(arch, tmp)
            os.makedirs(ESRGAN_DIR, exist_ok=True)
            for n in os.listdir(inner):     # fusion : les modèles déjà téléchargés sont gardés
                a, b = os.path.join(inner, n), os.path.join(ESRGAN_DIR, n)
                if os.path.isdir(a):
                    os.makedirs(b, exist_ok=True)
                    for f in os.listdir(a):
                        if not os.path.exists(os.path.join(b, f)):
                            shutil.move(os.path.join(a, f), os.path.join(b, f))
                else:
                    os.replace(a, b)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                os.remove(arch)
            except OSError:
                pass
        if not IS_WIN and os.path.exists(ESRGAN):
            os.chmod(ESRGAN, 0o755)
        if not os.path.exists(ESRGAN):
            raise RuntimeError("l'archive de Real-ESRGAN ne contient pas le programme attendu.")

    # ---- SeedVR2
    def _seedvr2(self):
        if PLAT not in UV_URL:
            raise RuntimeError("le moteur SeedVR2 intégré n'existe pas encore pour ce système.")
        if IS_WIN:
            smi = shutil.which("nvidia-smi")
            if not smi:
                raise RuntimeError("SeedVR2 demande une carte graphique NVIDIA (avec un pilote à jour).")
            out = run([smi, "--query-gpu=driver_version", "--format=csv,noheader"], timeout=30).stdout
            drv = parse_ver(out.splitlines()[0] if out.strip() else "")
            if drv and drv[0] < NVIDIA_MIN_DRIVER:
                raise RuntimeError(f"le pilote NVIDIA est trop ancien ({out.strip()}) : installe la version "
                                   f"{NVIDIA_MIN_DRIVER} ou plus récente (nvidia.com/drivers), puis relance.")
        os.makedirs(SEEDVR_DIR, exist_ok=True)
        need = SEEDVR_SPACE - dir_size(SEEDVR_DIR)
        free = shutil.disk_usage(SEEDVR_DIR).free
        if need > free:
            raise RuntimeError(f"il faut environ {human_size(need)} de libre sur ce disque "
                               f"(il reste {human_size(free)}).")
        try:
            os.remove(SEEDVR_MARK)          # le moteur n'est utilisé qu'une fois l'installation terminée
        except OSError:
            pass
        cache = os.path.join(SEEDVR_DIR, "_cache")
        env = py_env(UV_CACHE_DIR=cache, UV_PYTHON_INSTALL_DIR=os.path.join(SEEDVR_DIR, "python"),
                     UV_NO_PROGRESS="1", UV_PYTHON_PREFERENCE="only-managed")

        # 1. uv : installe Python et les modules, très vite
        uv = os.path.join(SEEDVR_DIR, "uv", "uv.exe" if IS_WIN else "uv")
        if not os.path.isfile(uv):
            arch = os.path.join(SEEDVR_DIR, "uv_archive" + (".zip" if IS_WIN else ".tar.gz"))
            self._download(UV_URL[PLAT], arch, 0, 2, "Téléchargement de l'installateur")
            tmp = os.path.join(SEEDVR_DIR, "_uv_tmp")
            inner = self._extract(arch, tmp)
            os.makedirs(os.path.dirname(uv), exist_ok=True)
            os.replace(os.path.join(inner, os.path.basename(uv)), uv)
            shutil.rmtree(tmp, ignore_errors=True)
            os.remove(arch)
            if not IS_WIN:
                os.chmod(uv, 0o755)
        self._check()

        # 2. Python 3.12 autonome, dans le dossier (pas de venv : le dossier reste déplaçable)
        py = bundled_python()
        if not py:
            try:
                self._run_cmd([uv, "python", "install", "3.12", "--no-bin", "--no-registry"], 2, 5,
                              "Installation de Python", env)
            except RuntimeError:
                # Python est bien là, seul son raccourci « 3.12 » n'a pas pu être créé (dossier où Windows refuse
                # les jonctions) : on s'en passe
                if self.cancel or not python_works(bundled_python()):
                    raise
            py = bundled_python()
            if not py:
                raise RuntimeError("Python n'a pas pu être installé.")
        pip = [uv, "pip", "install", "--python", py, "--break-system-packages"]

        # 3. PyTorch (le plus gros morceau)
        rc, out = py_run([py, "-c", "import torch, torchvision, torchaudio; print('V', torch.__version__)"])
        if rc != 0 or "V " + TORCH_PINS[0].split("==")[1] not in out or (IS_WIN and "+cu130" not in out):
            idx = TORCH_INDEX.get(PLAT)
            self._run_cmd(pip + TORCH_PINS + (["--index-url", idx] if idx else []),
                          5, 60, "Téléchargement de PyTorch", env, expect=4.4 * GB, watch=cache)
        self._check()

        # 4. ComfyUI, version fixe (celle qui a servi aux réglages de Moby)
        cdir = os.path.join(SEEDVR_DIR, "ComfyUI")
        if not os.path.isfile(os.path.join(cdir, "comfy_extras", "nodes_seedvr.py")):
            arch = os.path.join(SEEDVR_DIR, "comfyui.zip")
            self._download(COMFY_ZIP, arch, 60, 62, "Téléchargement du moteur SeedVR2")
            tmp = os.path.join(SEEDVR_DIR, "_comfy_tmp")
            inner = self._extract(arch, tmp)
            shutil.rmtree(cdir, ignore_errors=True)
            os.replace(inner, cdir)
            shutil.rmtree(tmp, ignore_errors=True)
            os.remove(arch)
        self._check()

        # 5. modules de ComfyUI (PyTorch déjà installé n'est pas remplacé)
        ok_deps = os.path.join(SEEDVR_DIR, "_modules_ok")
        if read_json(ok_deps, {}).get("tag") != COMFY_TAG:
            with open(os.path.join(cdir, "requirements.txt"), "r", encoding="utf-8") as f:
                reqs = [x.strip() for x in f.read().splitlines()]
            reqs = [x for x in reqs if x and not x.startswith("#")
                    and not re.match(r"^(torch|torchvision|torchaudio)\b", x)]
            rc, out = py_run([py, "-c", "import importlib.metadata as m\nfor p in ('torch','torchvision','torchaudio'):"
                                       " print(p + '==' + m.version(p))"], timeout=300)
            if rc != 0:
                raise RuntimeError("PyTorch est mal installé : relance l'installation.")
            req_f, cons_f = os.path.join(SEEDVR_DIR, "_req.txt"), os.path.join(SEEDVR_DIR, "_cons.txt")
            with open(req_f, "w", encoding="utf-8") as f:
                f.write("\n".join(reqs) + "\n")
            with open(cons_f, "w", encoding="utf-8") as f:
                f.write(out)
            self._run_cmd(pip + ["-r", req_f, "-c", cons_f], 62, 72, "Installation des modules du moteur",
                          env, expect=1.1 * GB, watch=cache)
            write_json(ok_deps, {"tag": COMFY_TAG})
            for f in (req_f, cons_f):
                os.remove(f)
        self._check()

        # 6. le modèle : copié depuis un ComfyUI de ce PC s'il l'a déjà, sinon téléchargé
        self._seedvr_model(72, 96)

        # 7. la carte graphique est-elle vue ?
        self.status, self.progress = "Vérification de la carte graphique…", 96.0
        rc, out = py_run([py, "-c", "import torch; print('GPU', torch.cuda.is_available() or "
                                    "torch.backends.mps.is_available(), torch.__version__)"])
        if "GPU True" not in out:
            raise RuntimeError("PyTorch ne voit pas de carte graphique compatible : mets à jour le pilote "
                               "NVIDIA puis relance l'installation.")
        shutil.rmtree(cache, ignore_errors=True)
        # uv laisse un raccourci « cpython-3.12-… » vers la version installée, avec un chemin absolu :
        # il casserait (ou serait copié en double) si le dossier de Moby est déplacé. Il ne sert pas ici.
        pydir = os.path.join(SEEDVR_DIR, "python")
        for n in os.listdir(pydir):
            p = os.path.join(pydir, n)
            if os.path.islink(p) or getattr(os.path, "isjunction", lambda x: False)(p):
                try:
                    os.unlink(p)
                except OSError:
                    try:
                        os.rmdir(p)
                    except OSError:
                        pass
        write_json(SEEDVR_MARK, {"date": now_str(), "comfyui": COMFY_TAG, "torch": out.strip().split()[-1],
                                 "vidio": APP_VERSION})
        _COMFY_CACHE[0] = 0.0

        # 8. premier démarrage, pour être sûr que tout fonctionne
        self.status, self.progress = "Premier démarrage du moteur SeedVR2…", 98.0
        info = find_comfyui()
        if not info or not info.get("bundled"):
            raise RuntimeError("le moteur installé n'est pas reconnu.")
        srv = ComfyServer(info)
        try:
            if not srv.start(cancelled=lambda: self.cancel):
                raise RuntimeError("annulé")
            if not srv.api("/object_info/SeedVR2Conditioning").get("SeedVR2Conditioning"):
                raise RuntimeError("Le moteur a démarré, mais sans les fonctions SeedVR2.")
        except Exception:
            try:
                os.remove(SEEDVR_MARK)
            except OSError:
                pass
            raise
        finally:
            srv.stop()

    def _seedvr_model(self, lo, hi):
        m = model_by_key("seedvr2")
        root = os.path.join(SEEDVR_DIR, "models")
        bases = [b for _, _, b in other_comfyuis()]
        total, done = model_size(m), 0
        for name, (size, sha) in m["files"].items():
            dest = os.path.join(root, *name.split("/"))
            try:
                if os.path.getsize(dest) == size:
                    done += size
                    continue
            except OSError:
                pass
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".part"
            local = next((p for p in (os.path.join(b, "models", *name.split("/")) for b in bases)
                          if os.path.isfile(p) and os.path.getsize(p) == size), "")
            try:
                if local:
                    text = "Copie du modèle SeedVR2 déjà présent sur ce PC"
                    set_p = self._step(lo, hi, text)
                    with open(local, "rb") as a, open(tmp, "wb") as b:
                        n = 0
                        for chunk in iter(lambda: a.read(16 * 1024 * 1024), b""):
                            self._check()
                            b.write(chunk)
                            n += len(chunk)
                            set_p((done + n) / total)
                else:
                    text = "Téléchargement du modèle SeedVR2"
                    set_p = self._step(lo, hi, text)

                    def cb(d, t, base=done):
                        self._check()
                        set_p((base + d) / total)
                        self.status = f"{text} ({human_size(base + d)} / {human_size(total)})"

                    http_download(m["src"] + name, tmp, cb, timeout=60)
                self.status = "Vérification du modèle…"
                if os.path.getsize(tmp) != size or sha256_file(tmp) != sha:
                    raise RuntimeError("le modèle SeedVR2 obtenu est corrompu. Relance l'installation.")
                os.replace(tmp, dest)
            finally:
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
            done += size


class Upscaler:
    # Volume d'images agrandies gardées sur le disque en même temps (par lot).
    CHUNK_BYTES = 3 * 1024 ** 3

    def __init__(self, app):
        self.app = app
        self.proc = None
        self.enc = None
        self.cancel = False
        self.running = False
        self.progress = 0.0
        self.status = "Prêt"
        self.result = ""
        self.error = ""
        self.preview_data = None
        self.preview_ready = False
        self._preview_dir = None
        self.comfy = None           # serveur ComfyUI (SeedVR2), gardé d'un aperçu à l'autre
        self._seed_rate = None      # secondes par image mesurées sur le dernier lot SeedVR2
        self._seed_times = []
        self.paused = False
        self.keep = False           # arrêt « reprendre plus tard » : le dossier de travail est gardé
        self.resume_dir = None      # dossier d'une tâche mise de côté à reprendre
        self.path = ""
        self.opts = {}
        self.kept = None            # après un arrêt « reprendre plus tard » : (dossier, vidéo, réglages)
        self.kind = ""              # "full" (vidéo complète) ou "preview" (aperçu sur 3 images)

    def start(self, path, opts, resume_dir=None):
        self.kind = "full"
        self.dup_note = ""
        self.resume_dir = resume_dir
        self.path, self.opts = path, dict(opts)
        self._launch(self._run, path, opts, reset_result=True)

    def preview(self, path, opts):
        self.kind = "preview"
        self.path = path
        self._launch(self._run_preview, path, opts)

    def _launch(self, target, path, opts, reset_result=False):
        if self.running:
            return
        self.running, self.cancel, self.paused, self.keep = True, False, False, False
        self.progress, self.status, self.error = 0.0, "Analyse de la vidéo…", ""
        if reset_result:
            self.result = ""
        threading.Thread(target=target, args=(path, dict(opts)), daemon=True).start()

    def stop(self, keep=False):
        if self.paused:
            self.set_paused(False)
        self.keep = keep
        self.cancel = True
        self.status = "Mise de côté…" if keep else "Annulation…"
        kill_tree(self.proc)
        kill_tree(self.enc)

    def set_paused(self, on):
        """Pause : les programmes en cours (IA, ffmpeg, moteur SeedVR2) sont suspendus sur place."""
        self.paused = bool(on) and self.running
        for p in (self.proc, self.enc, self.comfy.proc if self.comfy else None):
            suspend_tree(p, self.paused)

    def _wait_pause(self):
        while self.paused and not self.cancel:
            time.sleep(0.2)

    def _drop_preview(self):
        if self._preview_dir:
            shutil.rmtree(self._preview_dir, ignore_errors=True)
            self._preview_dir = None

    def cleanup(self):
        self._drop_preview()
        self.comfy_stop()

    # ---------------- SeedVR2 (ComfyUI)
    def _comfy_start(self):
        """Démarre ComfyUI si besoin. Renvoie None si l'utilisateur annule pendant le démarrage."""
        if self.comfy and self.comfy.alive():
            return self.comfy
        self.comfy_stop()
        info = find_comfyui()
        if not info:
            raise RuntimeError("SeedVR2 n'est pas installé : clique sur « Installer SeedVR2 » "
                               "(page Upscaling ou Paramètres > Composants).")
        self.status = "Démarrage du moteur SeedVR2…"
        srv = ComfyServer(info)
        try:
            ok = srv.start(cancelled=lambda: self.cancel)
        except RuntimeError as e:      # un démarrage raté arrive parfois (mémoire occupée) : on réessaie une fois
            log_error(f"ComfyUI, 1er démarrage raté : {e}")
            srv = ComfyServer(info)
            ok = srv.start(cancelled=lambda: self.cancel)
        if not ok:
            return None
        self.comfy = srv
        return srv

    def comfy_stop(self):
        srv, self.comfy = self.comfy, None
        if srv:
            srv.stop()

    def comfy_idle(self, limit=600):
        """Arrête ComfyUI s'il n'a pas servi depuis 10 minutes (appelé régulièrement par l'interface)."""
        srv = self.comfy
        if srv and not self.running and time.time() - srv.last_used > limit:
            self.comfy = None
            threading.Thread(target=srv.stop, daemon=True).start()

    def _seedvr(self, src, dst, factor, tick=None):
        """Comme _seedvr_once ; si la mémoire manque, on recommence avec des groupes d'images plus petits (le moteur
        est relancé pour repartir d'une mémoire vide), jusqu'à une image à la fois."""
        for attempt in range(6):
            try:
                return self._seedvr_once(src, dst, factor, tick)
            except SeedOOM:
                names = [n for n in os.listdir(src) if n.lower().endswith(".png")]
                w, h = png_size(os.path.join(src, sorted(names)[0])) if names else (1, 1)
                mp = max(0.05, w * h * factor * factor / 1e6)
                if attempt == 5 or (seedvr_group(mp) <= 1 and SEEDVR_SHRINK[0] < 0.03):
                    raise RuntimeError(f"Pas assez de mémoire sur cet ordinateur pour agrandir en {round(w * factor)}×"
                                       f"{round(h * factor)} avec SeedVR2. Choisis ×2 au lieu de ×3 (ou ×4), "
                                       "et ferme les autres applis.")
                log_error(f"SeedVR2 : manque de mémoire, nouvel essai par groupes de {seedvr_group(mp)} image(s)")
                srv, self.comfy = self.comfy, None
                if srv:
                    srv.stop()
                self.status = f"Mémoire pleine : nouvel essai par groupes de {seedvr_group(mp)} image(s)…"
        return True

    def _seedvr_once(self, src, dst, factor, tick=None):
        """SeedVR2 sur les PNG (numérotés à la suite) du dossier src → PNG de mêmes noms dans dst, à la taille
        finale. Les images passent par groupes traités d'un seul tenant (c'est ce qui donne un rendu propre
        et stable) ; deux groupes voisins se recouvrent de quelques images, fondues entre elles.
        Le groupe suivant est préparé et mis dans la file de ComfyUI pendant que le groupe en cours est
        calculé : la carte graphique enchaîne sans temps mort.
        Lève une erreur en cas d'échec ; renvoie True sinon (y compris si l'utilisateur annule)."""
        label = self.status
        srv = self._comfy_start()
        if srv is None:
            return True
        self.status = label
        names = sorted(n for n in os.listdir(src) if n.lower().endswith(".png"))
        if not names:
            return True
        w, h = png_size(os.path.join(src, names[0]))
        mp = max(0.05, w * h * factor * factor / 1e6)
        size, total = seedvr_group(mp), len(names)
        ov = 4 if size >= 13 else 1 if size > 1 else 0      # une image à la fois : pas de recouvrement (sinon on n'avance plus)
        m = re.match(r"^(.*?)(\d+)(\.png)$", names[0], re.I)
        pattern, first = f"{m.group(1)}%0{len(m.group(2))}d{m.group(3)}", int(m.group(2))
        plan, start, end = [], 0, 0           # (début, fin, images déjà définitives avant ce groupe)
        while end < total:
            if end:                     # groupe suivant : recouvre la fin du précédent
                start = end - ov
                if total - end < 5:     # fin de vidéo : un groupe court, mais avec assez d'images voisines
                    start = min(start, max(0, total - min(size, 17)))     # jamais au-delà : aucune image sautée
            stop = min(total, start + size)
            plan.append((start, stop, end))
            end = stop

        def submit(k):
            start, stop, _ = plan[k]
            sub = names[start:stop]
            tag = uuid.uuid4().hex[:10]
            if len(sub) == 1:
                source = f"img_{tag}.png"
                shutil.copyfile(os.path.join(src, sub[0]), os.path.join(srv.inp, source))
            else:   # le groupe est passé à ComfyUI sous forme de vidéo sans perte (PNG, en RVB)
                source = f"lot_{tag}.mkv"
                r = run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-framerate", "25",
                         "-start_number", str(first + start), "-i", os.path.join(src, pattern),
                         "-frames:v", str(len(sub)), "-c:v", "png", "-compression_level", "1", "-an",
                         os.path.join(srv.inp, source)], timeout=3600)
                if r.returncode != 0:
                    raise RuntimeError("Préparation des images pour SeedVR2 impossible.")
            return srv.submit(seedvr_prompt(source, factor, len(sub) > 1)), os.path.join(srv.inp, source)

        self._seed_times = []
        jobs = {}
        try:
            jobs[0] = submit(0)
            started = time.time()
            for k, (start, stop, end) in enumerate(plan):
                if k + 1 < len(plan):
                    jobs[k + 1] = submit(k + 1)
                pid, source = jobs.pop(k)
                n = stop - start
                rate = self._seed_rate or SEEDVR_TUNE["s_per_mp"] * mp

                def on_tick(elapsed, base=end, new=stop - end, n=n, rate=rate):
                    if tick:
                        tick(base + new * min(0.97, elapsed / (rate * n)))

                files = srv.wait(pid, cancelled=lambda: self.cancel, tick=on_tick, started=started)
                if files is None:
                    return True
                done_at = time.time()
                if len(files) != n:
                    raise RuntimeError("SeedVR2 n'a pas rendu toutes les images.")
                fade = min(ov, end - start)             # images fondues avec le groupe précédent
                for i, (f, name) in enumerate(zip(files, names[start:stop])):
                    pos, old = start + i, os.path.join(dst, name)
                    if pos >= end:
                        shutil.move(f, old)
                    else:
                        if pos >= end - fade and HAS_PIL:
                            weight = (pos - (end - fade) + 1) / (fade + 1)
                            a, b = Image.open(old).convert("RGB"), Image.open(f).convert("RGB")
                            Image.blend(a, b, weight).save(old, compress_level=1)
                        os.remove(f)
                try:
                    os.remove(source)
                except OSError:
                    pass
                self._seed_times.append((done_at - started) / n)
                if n > 1:
                    self._seed_rate = self._seed_times[-1]
                started = done_at       # le groupe suivant était déjà dans la file : il a démarré à cet instant
                if tick:
                    tick(stop)
        except Exception:
            srv.cancel_all()
            raise
        finally:
            for _, source in jobs.values():
                try:
                    os.remove(source)
                except OSError:
                    pass
        return True

    def _ff_progress(self, cmd, duration, lo, hi):
        self.proc = popen(cmd, stderr=subprocess.DEVNULL)
        for line in self.proc.stdout:
            m = re.match(r"out_time_(?:us|ms)=(\d+)", line.strip())
            if m and duration:
                frac = min(1.0, int(m.group(1)) / 1e6 / duration)
                self.progress = lo + (hi - lo) * frac
        rc = self.proc.wait()
        self.proc = None
        return rc

    def _probe(self, ff, path):
        info = run([ff, "-hide_banner", "-i", path], timeout=60).stderr
        dur = 0.0
        m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", info)
        if m:
            dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", info)
        w, h = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        fps = ""
        if os.path.exists(FFPROBE):
            try:
                out = run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=r_frame_rate", "-of", "default=nk=1:nw=1", path], timeout=30).stdout.strip()
                if re.fullmatch(r"\d+(/\d+)?", out):
                    fps = out
            except Exception:
                pass
        if not fps:
            m = re.search(r"(\d+(?:\.\d+)?)\s*fps", info)
            fps = m.group(1) if m else "25"
        return dur, w, h, fps, ("Audio:" in info)

    @staticmethod
    def _fps_value(fps):
        try:
            a, _, b = fps.partition("/")
            return float(a) / float(b or 1)
        except Exception:
            return 25.0

    @staticmethod
    def _models(opts):
        """Modèle principal et, s'il y en a un, second modèle à mélanger avec lui."""
        m = model_by_key(opts["model"])
        kb = opts.get("model_b") or ""
        mb = next((x for x in UPSCALE_MODELS if x["key"] == kb and kb != m["key"]), None)
        return m, mb

    def _ensure_model(self, m):
        if model_installed(m):
            return

        def prog(done, total):
            if total:
                self.status = f"Téléchargement du modèle {m['label']} : {done * 100 // total} %"

        self.status = f"Téléchargement du modèle {m['label']}…"
        install_model(m, prog)

    def _esrgan(self, src, dst, m, scale, logf, tick=None, extra=()):
        cmd = [ESRGAN, "-i", src, "-o", dst, "-n", m["key"], "-s", str(scale), "-f", "png",
               "-m", ESRGAN_MODELS_DIR] + list(extra)
        self.proc = popen(cmd, cwd=ESRGAN_DIR, stdout=logf, stderr=logf)
        while self.proc.poll() is None:
            if tick:
                tick()
            time.sleep(0.1)
        rc = self.proc.returncode
        self.proc = None
        if tick:
            tick()
        return rc

    def _esrgan_safe(self, src, dst, m, scale, logf, tick, count, extra=()):
        """Lance l'IA ; si elle plante (souvent : mémoire de la carte graphique saturée), refait un essai
        avec des tuiles plus petites et un seul fil. Renvoie True si toutes les images sont sorties."""
        rc = None
        if self.comfy:
            self.comfy.free()           # ComfyUI rend la carte graphique à Real-ESRGAN
        for attempt, more in enumerate(([], ["-t", "100", "-j", "1:1:1"])):
            if attempt:
                log_error(f"esrgan rc={rc} modele={m['key']} : nouvel essai avec des tuiles plus petites")
                self.status = "L'IA a planté : nouvel essai avec moins de mémoire…"
                for n in os.listdir(src):       # on ne refait que les images de ce passage
                    if os.path.exists(os.path.join(dst, n)):
                        os.remove(os.path.join(dst, n))
            rc = self._esrgan(src, dst, m, scale, logf, tick, list(extra) + more)
            if self.cancel:
                return True
            if rc == 0 and len(os.listdir(dst)) >= count:
                return True
        log_error(f"esrgan rc={rc} modele={m['key']}")
        return False

    # ---------------- vidéo complète
    def _run(self, path, opts):
        tmpdir = None
        out = ""
        W = H = 0
        no_ai = ""
        try:
            ff = ffmpeg_exe()
            if not ff:
                raise RuntimeError("ffmpeg est introuvable (il sera installé à la prochaine mise à jour).")
            m, mb = self._models(opts)
            mode, factor, q = opts["mode"], opts["factor"], opts["quality"]
            have_esrgan = os.path.exists(ESRGAN)
            if mb and not is_comfy(mb) and not have_esrgan:
                mb = None
            use_ai = is_comfy(m) or have_esrgan
            if use_ai:
                for mm in (m, mb):
                    if mm:
                        self._ensure_model(mm)
                if self.cancel:
                    return
            with self.app.gate:
                self.status = "Analyse de la vidéo…"
                dur, w, h, fps, has_audio = self._probe(ff, path)
                if not w:
                    raise RuntimeError("Impossible de lire cette vidéo.")
                W, H = (w * factor) // 2 * 2, (h * factor) // 2 * 2
                spec = OUTPUT_QUALITY.get(q, OUTPUT_QUALITY["std"])
                fx = clean_fx(opts.get("fx"))
                col = color_plan(path, h, H)
                venc = video_codec_args(q, mode, fx) + col["args"]
                aenc, cont = audio_codec_args(q), container_args(q)
                base = os.path.splitext(path)[0]

                if use_ai:
                    state = {}
                    if self.resume_dir and os.path.isfile(os.path.join(self.resume_dir, "etat.json")):
                        tmpdir = self.resume_dir
                        state = read_json(os.path.join(tmpdir, "etat.json"), {})
                    else:
                        os.makedirs(WORK_DIR, exist_ok=True)
                        tmpdir = tempfile.mkdtemp(prefix="up_", dir=WORK_DIR)
                        self.resume_dir = tmpdir     # c'est la tâche en cours : pas une tâche « mise de côté » de plus
                    tag = m["short"] + (f"-{mb['short']}" if mb else "")
                    out = state.get("out") or unique_path(f"{base}_upscale_x{factor}_{tag}{spec['ext']}")
                    state.update(path=path, opts=opts, out=out)
                    write_json(os.path.join(tmpdir, "etat.json"), state)
                    ok = self._ai_pipeline(ff, path, out, tmpdir, m, mb, opts, dur, w, h, W, H, fps,
                                           fx, spec["pix"], col, venc, aenc, cont)
                    if self.cancel:
                        return
                    if not ok:
                        no_ai = " sans IA (l'IA a planté : carte graphique saturée ou non compatible ?)"
                        self.status = "IA indisponible (carte graphique ?) — passage en mode ffmpeg…"
                        shutil.rmtree(tmpdir, ignore_errors=True)
                        tmpdir = None
                        if os.path.exists(out):
                            os.remove(out)
                        use_ai = False
                if not use_ai:
                    out = unique_path(f"{base}_upscale_x{factor}{spec['ext']}")
                    clean = CLEANUP.get(opts.get("clean"), "")
                    if col["src"] == col["out"]:
                        sc = f"scale={W}:{H}:flags=lanczos:out_range=tv,format=yuv444p"
                    else:
                        sc = (f"scale=in_color_matrix={col['src']}:flags={SWS_EXACT},format=gbrp,"
                              f"scale={W}:{H}:flags=lanczos+{SWS_EXACT}:"
                              f"out_color_matrix={col['out']}:out_range=tv,format=yuv444p")
                    graph = (f"[0:v]{clean + ',' if clean else ''}{sc}[A];"
                             + fx_graph(fx, W, H, factor, "A", out="v", pix=spec["pix"], tail=col["setparams"]))
                    self.status = "Agrandissement (ffmpeg Lanczos)…"
                    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
                           "-i", path, "-filter_complex", graph, "-map", "[v]", "-map", "0:a?"] + \
                          venc + aenc + cont + [out]
                    rc = self._ff_progress(cmd, dur, self.progress, 100)
                    if rc != 0 and not self.cancel:
                        raise RuntimeError("Échec de l'agrandissement ffmpeg.")
            if self.cancel:
                return
            self.progress, self.result = 100.0, out
            self.status = f"Terminé{no_ai} — {W}×{H}{getattr(self, 'dup_note', '') if not no_ai else ''}"
            self.app.set_status(f"Upscaling terminé{' sans IA' if no_ai else ''} : {os.path.basename(out)}")
        except Exception as e:
            self.error = str(e)
            self.status = f"Échec : {e}"
            log_error(f"upscale: {e}")
        finally:
            kill_tree(self.enc)
            self.enc = None
            if self.cancel and not self.keep:
                self.status = "Annulé"
                if out and os.path.exists(out):
                    try:
                        os.remove(out)
                    except Exception:
                        pass
            if tmpdir and self.cancel and self.keep:
                self.kept = (tmpdir, path, dict(opts))
                self.status = "Mis de côté : reprends quand tu veux"
            elif tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)
            self.comfy_stop()           # la vidéo est finie : on rend la carte graphique
            self.paused = False
            self.running = False

    def _ai_pipeline(self, ff, path, out, tmpdir, m, mb, opts, dur, w, h, W, H, fps,
                     fx, pix, col, venc, aenc, cont):
        """Extraction → IA par lots → encodage des lots en parallèle → assemblage.
        Les images agrandies sont supprimées au fur et à mesure : l'espace disque reste limité.
        Renvoie False si l'IA échoue (on repasse alors en mode ffmpeg)."""
        factor = opts["factor"]
        models = [m] + ([mb] if mb else [])
        clean = CLEANUP.get(opts.get("clean"), "")
        need_src = fx_needs_source(fx)
        est_frames = max(1, int(dur * self._fps_value(fps)))
        per_in = w * h * 1.6
        per_out = sum(w * h * model_scale(x, factor) ** 2 * 1.6 for x in models)
        chunk = int(max(24, min(600, self.CHUNK_BYTES // max(1, per_out))))
        per_enc = W * H * (0.5 if opts["quality"] == "prores" else 0.15)
        need = est_frames * per_in + 2 * chunk * per_out + 2 * est_frames * per_enc
        free = shutil.disk_usage(tmpdir).free
        st_path = os.path.join(tmpdir, "etat.json")
        state = read_json(st_path, {})
        resuming = bool(state.get("extracted"))
        if need > free and not resuming:
            raise RuntimeError(
                f"Pas assez d'espace disque temporaire : environ {human_size(need)} nécessaires, "
                f"{human_size(free)} libres. Essaie une vidéo plus courte.")

        d_in = os.path.join(tmpdir, "in")
        bufs = [(os.path.join(tmpdir, f"lot{i}_in"),
                 [os.path.join(tmpdir, f"lot{i}_out{j}") for j in range(len(models))]) for i in (0, 1)]
        for d in [d_in] + [b[0] for b in bufs] + [p for b in bufs for p in b[1]]:
            os.makedirs(d, exist_ok=True)

        # images déjà agrandies d'un lot interrompu : gardées ici, l'IA ne les refait pas à la reprise
        stash = [os.path.join(tmpdir, f"fait{j}") for j in range(len(models))]
        for d in stash:
            os.makedirs(d, exist_ok=True)
        segs = []
        dups = state.get("dups") or {}       # image identique → image dont elle reprend le résultat
        if resuming:
            # reprise : les images du lot interrompu retournent dans la file, celles déjà agrandies sont gardées,
            # les segments vidéo finis aussi
            for c_in, c_outs in bufs:
                for extra in (c_in + "_ia",) + tuple(d + "_ia" for d in c_outs):
                    if os.path.isdir(extra):        # images en cours de passage dans l'IA lors de l'arrêt
                        shutil.rmtree(extra, ignore_errors=True)
                for j, d in enumerate(c_outs):
                    for n in os.listdir(d):
                        p = os.path.join(d, n)
                        if n not in dups and png_complete(p):
                            os.replace(p, os.path.join(stash[j], n))
                    clear_dir(d)
                for n in os.listdir(c_in):
                    if n in dups:
                        os.remove(os.path.join(c_in, n))
                    else:
                        os.replace(os.path.join(c_in, n), os.path.join(d_in, n))
            segs = [os.path.join(tmpdir, n) for n in state.get("segs", [])
                    if os.path.exists(os.path.join(tmpdir, n))]
            for n in os.listdir(tmpdir):
                if n.startswith("seg_") and os.path.join(tmpdir, n) not in segs:
                    os.remove(os.path.join(tmpdir, n))
            total = int(state.get("total") or 0)
            self.status = "Reprise là où tu t'étais arrêté…"
        else:
            self.status = "Extraction des images…"
            vf = (clean + "," if clean else "") + f"scale=in_color_matrix={col['src']}:flags={SWS_EXACT},format=rgb24"
            cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
                   "-i", path, "-fps_mode", "passthrough", "-vf", vf, os.path.join(d_in, "f_%07d.png")]
            rc = self._ff_progress(cmd, dur, 0, 8)
            if self.cancel:
                return True
            frames = len(os.listdir(d_in))
            if rc != 0 or not frames:
                raise RuntimeError("Échec de l'extraction des images.")
            dups = self._find_dups(d_in)
            if dups is None:            # arrêt pendant la recherche : on la refera
                return True
            for n in dups:
                os.remove(os.path.join(d_in, n))
            total = frames - len(dups)
            state.update(extracted=True, total=total, frames=frames, dups=dups, segs=[], done=0)
            write_json(st_path, state)
        state["chunk"] = chunk
        names = sorted(os.listdir(d_in))
        frames = int(state.get("frames") or total)
        self.dup_note = (f" · {len(dups)} images identiques traitées une seule fois "
                         f"({round(100 * len(dups) / frames)} % de temps gagné)") if dups and frames else ""
        num = lambda n: int(re.search(r"(\d+)", n).group(1))

        # chaque entrée (PNG en RVB) est mise à la taille finale, avec la bonne matrice de couleur
        sc = (f"scale={W}:{H}:flags=lanczos+{SWS_EXACT}:out_color_matrix={col['out']}:out_range=tv,"
              f"format=yuv444p")
        done, pending = total - len(names), None
        n0 = len(segs)

        def finish(pend):
            ok = self._finish_segment(pend)
            if ok:
                state["segs"] = state.get("segs", []) + [os.path.basename(pend[2])]
                state["done"] = int(state.get("done") or 0) + pend[3]
                write_json(st_path, state)
                for d in pend[1]:       # le segment est écrit et noté : ses images ne servent plus
                    clear_dir(d)
            return ok

        with open(os.path.join(tmpdir, "journal.log"), "a", encoding="utf-8", errors="replace") as lf:
            for n_lot, i in enumerate(range(0, len(names), chunk), start=n0):
                self._wait_pause()
                if self.cancel:
                    return True
                part = names[i:i + chunk]
                c_in, c_outs = bufs[n_lot % 2]
                for n in part:
                    os.replace(os.path.join(d_in, n), os.path.join(c_in, n))

                for j, mm in enumerate(models):
                    # images de ce lot déjà agrandies avant une interruption : on les reprend telles quelles
                    for n in part:
                        if os.path.exists(os.path.join(stash[j], n)):
                            os.replace(os.path.join(stash[j], n), os.path.join(c_outs[j], n))
                    miss = [k for k, n in enumerate(part) if not os.path.exists(os.path.join(c_outs[j], n))]
                    if not miss:
                        continue
                    # on reprend à la première image manquante ; l'IA reçoit les images numérotées à la suite
                    # (SeedVR2 les lit comme une vidéo, et les images identiques sautées laissent des trous)
                    todo = part[miss[0]:]
                    pre = len(part) - len(todo)
                    for n in todo:
                        if os.path.exists(os.path.join(c_outs[j], n)):
                            os.remove(os.path.join(c_outs[j], n))
                    src, dst = c_in + "_ia", c_outs[j] + "_ia"
                    for d in (src, dst):
                        os.makedirs(d, exist_ok=True)
                        clear_dir(d)
                    for k, n in enumerate(todo):
                        os.replace(os.path.join(c_in, n), os.path.join(src, f"f_{k + 1:07d}.png"))

                    def tick(k=None, base=done, d=dst, j=j, mm=mm, size=len(part), pre=pre):
                        k = min(size, pre + (len(os.listdir(d)) if k is None else k))
                        self.progress = 8 + 86 * (base + (j * size + k) / len(models)) / total
                        self.status = f"Amélioration IA ({mm['label']}) : {int(base + k)} / {total} images"

                    try:
                        if is_comfy(mm):
                            ok = self._seedvr(src, dst, factor, tick)
                            if len(models) > 1 and self.comfy:
                                self.comfy.free()       # rend la carte graphique à Real-ESRGAN
                        else:
                            ok = self._esrgan_safe(src, dst, mm, model_scale(mm, factor), lf, tick, len(todo))
                    finally:
                        for k, n in enumerate(todo):
                            tmp = f"f_{k + 1:07d}.png"
                            if os.path.exists(os.path.join(src, tmp)):
                                os.replace(os.path.join(src, tmp), os.path.join(c_in, n))
                            o = os.path.join(dst, tmp)
                            if os.path.exists(o):
                                if png_complete(o):
                                    os.replace(o, os.path.join(c_outs[j], n))
                                else:
                                    os.remove(o)
                    if self.cancel:
                        return True
                    if not ok:
                        kill_tree(self.enc)
                        return False
                done += len(part)
                if pending and not finish(pending):
                    if self.cancel:
                        return True
                    raise RuntimeError("Échec de l'encodage d'un segment vidéo.")
                seg = os.path.join(tmpdir, f"seg_{n_lot:05d}.mov")
                first = num(part[0])
                last = num(names[i + chunk]) - 1 if i + chunk < len(names) else frames
                for f_no in range(first, last + 1):
                    n = f"f_{f_no:07d}.png"
                    if n in dups:
                        for d in c_outs + ([c_in] if need_src else []):
                            link_or_copy(os.path.join(d, dups[n]), os.path.join(d, n))
                seq = ["-framerate", fps, "-start_number", str(first), "-i"]
                inputs = seq + [os.path.join(c_outs[0], "f_%07d.png")]
                graph, idx, s_lbl, b_lbl = f"[0:v]{sc}[A];", 1, None, None
                if need_src:      # image d'origine : force de l'IA, couleurs d'origine, zones floues
                    inputs += seq + [os.path.join(c_in, "f_%07d.png")]
                    graph += f"[{idx}:v]{sc}[S];"
                    s_lbl, idx = "S", idx + 1
                if mb:            # sortie du second modèle
                    inputs += seq + [os.path.join(c_outs[1], "f_%07d.png")]
                    graph += f"[{idx}:v]{sc}[B];"
                    b_lbl = "B"
                graph += fx_graph(fx, W, H, factor, "A", s_lbl, b_lbl, out="v", pix=pix, tail=col["setparams"])
                cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-nostats"] + inputs + \
                      ["-filter_complex", graph, "-map", "[v]", "-frames:v", str(last - first + 1)] + venc + ["-an", seg]
                self.enc = popen(cmd, stdout=subprocess.DEVNULL, stderr=lf)
                pending = (self.enc, [c_in] + c_outs, seg, len(part))
                segs.append(seg)
            self.status = "Encodage de la fin de la vidéo…"
            if pending and not finish(pending):
                if self.cancel:
                    return True
                raise RuntimeError("Échec de l'encodage d'un segment vidéo.")
        if self.cancel:
            return True

        self.status = "Assemblage de la vidéo finale…"
        lst = os.path.join(tmpdir, "segments.txt")
        with open(lst, "w", encoding="utf-8") as f:
            for s in segs:
                f.write(f"file '{os.path.basename(s)}'\n")
        cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
               "-f", "concat", "-safe", "0", "-i", lst, "-i", path,
               "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy"] + aenc + cont + [out]
        rc = self._ff_progress(cmd, dur, 95, 100)
        if rc != 0 and not self.cancel:
            raise RuntimeError("Échec de l'assemblage final.")
        return True

    # Seuils (sur 255) : au-dessous, deux images sont la même image (seul le bruit de compression change).
    # Très stricts exprès : un mouvement lent, un fondu ou le grain d'une caméra ne passent jamais.
    DUP_BLOCK = 3.0             # écart moyen maximal sur chaque bloc de 16 × 16 pixels
    DUP_MEAN = 0.8              # écart moyen maximal sur toute l'image

    def _find_dups(self, d_in):
        """Repère les images identiques à la précédente (plans fixes, dessins animés tenus sur 2 ou 3 images).
        Chacune est rattachée à la première image de sa série : l'IA ne la traite qu'une fois, puis son résultat
        est recopié. Renvoie {image identique: image de référence}, ou None si l'utilisateur arrête."""
        try:
            import cv2
            import numpy as np
        except Exception:
            return {}
        from concurrent.futures import ThreadPoolExecutor
        names = sorted(os.listdir(d_in))
        dups, ref, ref_name = {}, None, None
        self.status = "Recherche des images identiques…"

        def load(n):        # lue à demi-taille : assez pour comparer, deux fois plus rapide
            return cv2.imread(os.path.join(d_in, n), cv2.IMREAD_REDUCED_COLOR_2)

        def images(pool):       # lecture en avance de quelques images seulement (mémoire limitée)
            ahead = collections.deque()
            for n in names:
                ahead.append((n, pool.submit(load, n)))
                if len(ahead) >= 8:
                    m, fut = ahead.popleft()
                    yield m, fut.result()
            while ahead:
                m, fut = ahead.popleft()
                yield m, fut.result()

        with ThreadPoolExecutor(max_workers=4) as pool:
            for k, (n, img) in enumerate(images(pool)):
                if self.cancel:
                    return None
                if k % 50 == 0:
                    self.status = f"Recherche des images identiques… {k} / {len(names)}"
                if img is None:
                    ref = None
                    continue
                img = img.astype(np.int16)
                if ref is not None and ref.shape == img.shape:
                    diff = np.abs(img - ref).mean(axis=2)
                    h, w = diff.shape[0] // 8 * 8, diff.shape[1] // 8 * 8
                    blocks = diff[:h, :w].reshape(h // 8, 8, w // 8, 8).mean(axis=(1, 3))
                    if diff.mean() <= self.DUP_MEAN and blocks.max() <= self.DUP_BLOCK:
                        dups[n] = ref_name
                        continue
                ref, ref_name = img, n
        return dups

    def _finish_segment(self, pending):
        """Attend l'encodage d'un segment. Ses images ne sont effacées qu'une fois le segment noté comme fini :
        un arrêt à ce moment-là ne perd donc rien (à la reprise, le lot est simplement réencodé)."""
        proc, dirs, seg = pending[:3]
        rc = proc.wait()
        self.enc = None
        ok = rc == 0 and os.path.exists(seg) and os.path.getsize(seg) > 0
        if not ok and os.path.exists(seg):
            try:
                os.remove(seg)
            except Exception:
                pass
        return ok

    # ---------------- aperçu sur 3 images prises au hasard
    def _run_preview(self, path, opts):
        try:
            ff = ffmpeg_exe()
            if not ff:
                raise RuntimeError("ffmpeg est introuvable (il sera installé à la prochaine mise à jour).")
            m, mb = self._models(opts)
            factor = opts["factor"]
            have_esrgan = os.path.exists(ESRGAN)
            if mb and not is_comfy(mb) and not have_esrgan:
                mb = None
            use_ai = is_comfy(m) or have_esrgan
            if use_ai:
                for mm in (m, mb):
                    if mm:
                        self._ensure_model(mm)
                if self.cancel:
                    return
            with self.app.gate:
                self.status = "Analyse de la vidéo…"
                dur, w, h, fps, _ = self._probe(ff, path)
                if not w:
                    raise RuntimeError("Impossible de lire cette vidéo.")
                W, H = (w * factor) // 2 * 2, (h * factor) // 2 * 2
                col = color_plan(path, h, H)
                self._drop_preview()
                pdir = tempfile.mkdtemp(prefix="vidio_apercu_")
                self._preview_dir = pdir
                d_raw, d_in, d_up, d_up_b, d_av, d_src, d_ia, d_ia_b = [os.path.join(pdir, x) for x in (
                    "source", "ia_entree", "ia_sortie", "ia_sortie_b", "avant", "source_nettoyee", "ia", "ia_b")]
                for d in (d_raw, d_in, d_up, d_up_b, d_av, d_src, d_ia, d_ia_b):
                    os.makedirs(d)

                # 3 instants au hasard : un dans chaque tiers de la vidéo (hors tout début / toute fin)
                lo, hi = dur * 0.05, dur * 0.95
                given = opts.get("times")
                if isinstance(given, list) and len(given) == 3 and all(
                        isinstance(t, (int, float)) and 0 <= t <= dur for t in given):
                    times = [float(t) for t in given]
                elif hi - lo < 0.3:
                    times = [dur / 2] * 3
                else:
                    third = (hi - lo) / 3
                    times = [random.uniform(lo + k * third, lo + (k + 1) * third) for k in range(3)]
                clean = CLEANUP.get(opts.get("clean"), "")
                q = ["-y", "-hide_banner", "-loglevel", "error"]
                to_rgb = f"scale=in_color_matrix={col['src']}:flags={SWS_EXACT},format=rgb24"
                up = f"scale={W}:{H}:flags=lanczos,format=rgb24"
                for k in range(3):
                    name = f"image_{k + 1}.png"
                    self.status = f"Extraction de l'image {k + 1} / 3…"
                    raw = os.path.join(d_raw, name)
                    for t in (times[k], dur / 2, 0.0):
                        run([ff] + q + ["-ss", f"{t:.3f}", "-i", path, "-frames:v", "1", "-vf", to_rgb, raw],
                            timeout=120)
                        if os.path.exists(raw):
                            times[k] = t
                            break
                    if not os.path.exists(raw):
                        raise RuntimeError("Impossible d'extraire des images de cette vidéo.")
                    run([ff] + q + ["-i", raw, "-vf", up, os.path.join(d_av, name)], timeout=120)
                    src = os.path.join(d_in, name)
                    if clean:
                        run([ff] + q + ["-ss", f"{times[k]:.3f}", "-i", path, "-frames:v", "1",
                                        "-vf", f"{clean},{to_rgb}", src], timeout=120)
                    if clean and os.path.exists(src):
                        run([ff] + q + ["-i", src, "-vf", up, os.path.join(d_src, name)], timeout=120)
                    else:
                        shutil.copyfile(raw, src)
                    self.progress = 4 + 6 * (k + 1)
                    if self.cancel:
                        return

                groups = []
                if use_ai and any(is_comfy(x) for x in (m, mb)):
                    fps_v = self._fps_value(fps)
                    n_ctx = min(17, seedvr_group(W * H / 1e6))
                    for k in range(3):
                        name = f"image_{k + 1}.png"
                        self.status = f"Extraction des images voisines {k + 1} / 3…"
                        gdir = os.path.join(pdir, f"groupe_{k + 1}")
                        os.makedirs(gdir)
                        t_start = max(0.0, times[k] - (n_ctx // 2) / fps_v)
                        run([ff] + q + ["-ss", f"{t_start:.3f}", "-i", path, "-frames:v", str(n_ctx),
                                        "-fps_mode", "passthrough", "-vf", (clean + "," if clean else "") + to_rgb,
                                        os.path.join(gdir, "f_%07d.png")], timeout=600)
                        got = sorted(os.listdir(gdir))
                        if not got:
                            raise RuntimeError("Impossible d'extraire des images de cette vidéo.")
                        mid = min(len(got) - 1, max(0, round((times[k] - t_start) * fps_v)))
                        groups.append((gdir, got, mid))
                        # l'image comparée est exactement celle du milieu du groupe
                        shutil.copyfile(os.path.join(gdir, got[mid]), os.path.join(d_in, name))
                        if clean:
                            run([ff] + q + ["-i", os.path.join(d_in, name), "-vf", up,
                                            os.path.join(d_src, name)], timeout=120)
                        else:
                            run([ff] + q + ["-i", os.path.join(d_in, name), "-vf", up,
                                            os.path.join(d_av, name)], timeout=120)
                        if self.cancel:
                            return

                ai_ok = b_ok = False
                per_frame = 0.0
                if use_ai:
                    passes = [(m, d_up)] + ([(mb, d_up_b)] if mb else [])
                    with open(os.path.join(pdir, "journal.log"), "w", encoding="utf-8",
                              errors="replace") as lf:
                        for j, (mm, d_out) in enumerate(passes):
                            self.status = f"Amélioration IA ({mm['label']}) sur 3 images…"
                            t0, seen = time.time(), {}

                            def tick(d=d_out, j=j, t0=t0, seen=seen):
                                n = len(os.listdir(d))
                                if n and n not in seen:
                                    seen[n] = time.time() - t0
                                self.progress = 22 + 58 * (j + min(n, 3) / 3) / len(passes)

                            # une image à la fois : l'écart entre deux images donne le temps réel par image
                            if is_comfy(mm):
                                rates, ok = [], True
                                for k, (gdir, got, mid) in enumerate(groups):
                                    odir = os.path.join(pdir, f"groupe_{k + 1}_ia{j}")
                                    os.makedirs(odir)
                                    self.status = (f"Amélioration IA ({mm['label']}) : groupe d'images "
                                                   f"{k + 1} / 3…")
                                    self._seedvr(gdir, odir, factor, tick=lambda f, k=k, j=j, n=len(got): setattr(
                                        self, "progress", 22 + 58 * (j + (k + min(f, n) / n) / 3) / len(passes)))
                                    if self.cancel:
                                        return
                                    shutil.copyfile(os.path.join(odir, got[mid]),
                                                    os.path.join(d_out, f"image_{k + 1}.png"))
                                    rates += self._seed_times
                                per_frame += min(rates) if rates else 5.0
                                if self.comfy and len(passes) > 1:
                                    self.comfy.free()
                                if j == 0:
                                    ai_ok = ok
                                else:
                                    b_ok = ok
                                continue
                            ok = self._esrgan_safe(d_in, d_out, mm, model_scale(mm, factor), lf, tick, 3,
                                                   ["-j", "1:1:1"])
                            elapsed = time.time() - t0
                            if self.cancel:
                                return
                            if ok and 1 in seen and 3 in seen and seen[3] > seen[1]:
                                per_frame += (seen[3] - seen[1]) / 2
                            elif ok:
                                per_frame += max(0.05, (elapsed - 2.0) / 3)
                            if j == 0:
                                ai_ok = ok
                                if not ok:
                                    break
                            else:
                                b_ok = ok

                self.status = "Mise à la taille finale…"
                items = []
                for k in range(3):
                    name = f"image_{k + 1}.png"
                    jobs = [(os.path.join(d_up if ai_ok else d_in, name), os.path.join(d_ia, name))]
                    if b_ok:
                        jobs.append((os.path.join(d_up_b, name), os.path.join(d_ia_b, name)))
                    for src, dst in jobs:
                        run([ff] + q + ["-i", src, "-vf", up, dst], timeout=300)
                        if not os.path.exists(dst):
                            raise RuntimeError("Échec de la mise à la taille finale.")
                    before = os.path.join(d_av, name)
                    cleaned = os.path.join(d_src, name)
                    items.append({"before": before, "src": cleaned if os.path.exists(cleaned) else before,
                                  "ai": jobs[0][1], "ai_b": jobs[1][1] if b_ok else None, "time": times[k]})
                    self.progress = 80 + 6 * (k + 1)
                    if self.cancel:
                        return

                label = m["label"] + (f" + {mb['label']}" if b_ok else "")
                self.preview_data = {
                    "dir": pdir, "items": items, "W": W, "H": H, "w": w, "h": h, "dur": dur,
                    "frames": max(1, int(dur * self._fps_value(fps))), "per_frame": per_frame,
                    "model": label if ai_ok else "ffmpeg (sans IA)", "ai": ai_ok, "has_b": b_ok,
                    "ai_failed": use_ai and not ai_ok, "b_failed": bool(mb) and ai_ok and not b_ok,
                    "matrix": col["out"], "opts": dict(opts, times=times), "path": path,
                }
            self.progress = 100.0
            self.status = "Aperçu prêt."
            self.preview_ready = True
        except Exception as e:
            self.error = str(e)
            self.status = f"Échec de l'aperçu : {e}"
            log_error(f"apercu: {e}")
        finally:
            if self.cancel:
                self.status = "Annulé"
            self.running = False


# --------------------------------------------------------------------------
# Recherche YouTube (via yt-dlp, sans navigateur)
# --------------------------------------------------------------------------
SEARCH_COUNT = 40
CHANNEL_BATCH = 60
CHANNEL_RE = re.compile(r"youtube\.com/(channel/|@|c/|user/)", re.I)


def yt_json(target, extra=(), env=None, gate=None, timeout=120):
    cmd = [YTDLP, "-J", "--flat-playlist", "--no-warnings"] + list(extra)
    if env and env.get("node") and env.get("js_flag"):
        cmd += ["--js-runtimes", "node"]
    if gate:
        gate.acquire()
    try:
        res = run(cmd + [target], timeout=timeout)
    finally:
        if gate:
            gate.release()
    if res.returncode != 0 or not res.stdout.strip():
        errs = [l[6:].strip() for l in res.stderr.splitlines() if l.startswith("ERROR:")]
        raise RuntimeError(DownloadManager.friendly(errs or [res.stderr.strip()[-300:] or "Aucun résultat."]))
    return json.loads(res.stdout)


def norm_entry(e):
    url = e.get("url") or e.get("webpage_url") or e.get("original_url") or ""
    ie = e.get("ie_key") or e.get("extractor_key") or ""
    vid = str(e.get("id") or "")
    if url and not url.startswith("http") and re.fullmatch(r"[\w-]{11}", url):
        url = f"https://www.youtube.com/watch?v={url}"
    if ie == "YoutubeTab" or e.get("_type") == "playlist":
        kind = "channel" if CHANNEL_RE.search(url) else "playlist"
    else:
        kind = "video"
    thumb = ""
    if kind == "video" and re.fullmatch(r"[\w-]{11}", vid):
        thumb = f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
    else:
        ths = [t for t in (e.get("thumbnails") or []) if t.get("url")]
        if ths:
            best = min(ths, key=lambda t: abs((t.get("width") or 0) - 176))
            thumb = best["url"]
            if thumb.startswith("//"):
                thumb = "https:" + thumb
    return {
        "kind": kind, "url": url, "id": vid,
        "title": e.get("title") or e.get("channel") or url,
        "channel": e.get("channel") or e.get("uploader") or "",
        "channel_url": e.get("channel_url") or e.get("uploader_url") or "",
        "duration": e.get("duration"), "views": e.get("view_count"),
        "followers": e.get("channel_follower_count"),
        "count": e.get("playlist_count"),
        "live": e.get("live_status") == "is_live",
        "thumb": thumb,
    }


def channel_tab_url(url, tab="videos"):
    u = url.split("?")[0].rstrip("/")
    u = re.sub(r"/(videos|shorts|streams|playlists|featured|community|about)$", "", u)
    return f"{u}/{tab}" if CHANNEL_RE.search(u) else url


def human_count(n, unit):
    try:
        n = float(n)
    except Exception:
        return ""
    for div, suf in ((1e9, " Md"), (1e6, " M"), (1e3, " k")):
        if n >= div:
            return f"{n / div:.1f}".rstrip("0").rstrip(".").replace(".", ",") + f"{suf} {unit}"
    return f"{int(n)} {unit}"


# --------------------------------------------------------------------------
# Interface
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# Fenêtre d'aperçu : avant / après sur 3 images, finition réglable en direct
# --------------------------------------------------------------------------
def diag_comfy():
    """Moby.exe --diag-comfy : lance ComfyUI en arrière-plan, l'interroge, l'arrête, et écrit le résultat
    dans Dependances\\diag_comfy.json."""
    res = {"quand": now_str(), "trouve": find_comfyui()}
    try:
        if res["trouve"]:
            srv = ComfyServer(res["trouve"])
            t0 = time.time()
            srv.start()
            st = srv.api("/system_stats")
            res.update(ok=True, demarrage_s=round(time.time() - t0, 1),
                       version=st.get("system", {}).get("comfyui_version"),
                       seedvr=bool(srv.api("/object_info/SeedVR2Conditioning").get("SeedVR2Conditioning")))
            srv.stop()
    except Exception as e:
        res.update(ok=False, erreur=str(e))
    os.makedirs(DEP_DIR, exist_ok=True)
    write_json(os.path.join(DEP_DIR, "diag_comfy.json"), res)


def install_cli(what):
    """Moby.exe --installer seedvr2 (ou esrgan) : installe sans ouvrir la fenêtre et écrit le résultat dans
    Dependances\\installation_resultat.json (pratique pour préparer un PC à distance)."""
    os.makedirs(DEP_DIR, exist_ok=True)
    inst = EngineInstaller()
    t0 = time.time()
    inst.start(what)
    while inst.running:
        time.sleep(1)
    write_json(os.path.join(DEP_DIR, "installation_resultat.json"),
               {"quand": now_str(), "composant": what, "ok": not inst.error, "statut": inst.status,
                "duree_s": round(time.time() - t0), "moteur": find_comfyui()})


