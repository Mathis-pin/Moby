# -*- coding: utf-8 -*-
"""
Moby — boîte à outils (téléchargement, conversion, upscaling IA…).

Interface : une page HTML/CSS/JS affichée dans une fenêtre native (pywebview : WebView2 sous Windows,
WebKit sous macOS). Sécurité :
- aucune page web n'est servie : le HTML est chargé en mémoire, sans serveur ni accès réseau
  (Content-Security-Policy stricte, polices et images embarquées) ;
- la page ne voit que les fonctions listées dans API (window.expose), jamais les objets Python ;
- chaque appel est vérifié : liens http(s) seulement, fichiers ouverts uniquement s'ils viennent
  de l'appli (téléchargés, convertis, choisis par l'utilisateur dans une boîte de dialogue).
"""
import os
import sys
import io
import re
import json
import time
import math
import base64
import threading
import subprocess
import webbrowser
import urllib.parse

import outils as O
import tools as TL
import ia as IA
import petits as PT
import plus  # noqa: F401  (outils ajoutés : proxys, synchro son, palette, icônes, Wi-Fi)
import pdf_plus  # noqa: F401  (outils PDF : préflight, imposition, comparaison, scan cherchable)
import coffre  # noqa: F401  (coffre-fort de fichiers chiffré)
import obf  # noqa: F401  (protection / obfuscation de code Lua, Python, JavaScript)
import qr as QR  # (QR codes stylés, Wi-Fi de ce PC)
import son as SON  # (mastering, mixage)
import studio as STU  # (Studio : mix et master réglables à l'oreille, en direct)
import sounddesign as SD  # (sound design d'une vidéo par l'IA)
import clips as CL  # (clips TikTok : meilleurs moments d'une longue vidéo, bibliothèque, calendrier)
import texte as TX  # (outils d'écriture : corriger, reformuler, humaniser, résumer, détecter l'IA)
import dictee as DIC  # (dictée partout)
import voix as VX  # (voix off IA, clonage, voix → voix)

TL.load_recipes()
from outils import (APP_NAME, APP_VERSION, DEP_DIR, IS_WIN, IS_MAC, PLAT, Config, History, ToolGate, Updater,
                    DownloadManager, Upscaler, Converter, EngineInstaller, Job, log_error, read_json,
                    write_json, human_size, human_duration, open_path, reveal_in_folder, find_comfyui,
                    model_by_key, model_installed, model_size, model_root, is_comfy,
                    fx_defaults, clean_fx, fx_summary, fx_is_identity, ffmpeg_fx_image, http_get, run,
                    UPSCALE_MODELS, SPEED_LABELS, FX_SPECS, FX_GROUPS, FX_HELP, UP_MODES, CLEANUP,
                    OUTPUT_QUALITY, CONV_FORMATS, CONV_GROUPS, CONV_QUALITY, CONV_SIZES, VIDEO_EXT, AUDIO_EXT,
                    IMAGE_EXT, VIDEO_EXTS, AUDIO_FORMATS, VIDEO_FORMATS, KIND_LABELS, QUALITY_LABELS, BROWSERS,
                    INTERVALS, DELAYS, SEARCH_COUNT, CHANNEL_BATCH, CHANNEL_RE, yt_json, norm_entry,
                    channel_tab_url, human_count, conv_possible, WORK_DIR, YTDLP, FFMPEG, FFPROBE,
                    ESRGAN, ESRGAN_DIR, SEEDVR_DIR, dir_size, ffmpeg_exe, _COMFY_CACHE, COMFY_CFG)

try:
    from PIL import Image
except Exception:       # Pillow est embarqué dans l'appli ; sans lui, pas d'aperçu
    Image = None

RES_DIR = O.RES_DIR
UI_DIR = os.path.join(RES_DIR, "ui")
TASKS_PATH = os.path.join(DEP_DIR, "taches.json")


# --------------------------------------------------------------------------
# Catalogue des outils (affiché sur l'accueil) : famille → outils
# page = écran de l'appli ; None = prévu dans une prochaine étape
# --------------------------------------------------------------------------
CATALOG = [
    {"id": "download", "name": "Télécharger", "color": "#6a45f5", "tools": [
        ("Liens", "YouTube, Instagram, TikTok… en qualité max", "download"),
        ("Rechercher", "vidéos, chaînes, playlists", "search"),
        ("Historique", "tout ce que tu as téléchargé", "history")]},
    {"id": "convert", "name": "Convertir", "color": "#6a45f5", "tools": [
        ("Convertisseur", "vidéo, audio, image, PDF", "convert"),
        ("Vectoriser", "PNG, JPG → SVG pour la découpe", "tool:vectorize"),
        ("Documents", "Word, Excel, PowerPoint, PDF, EPUB", "tool:doc_convert"),
        ("Sous-titres", "SRT, VTT, ASS, décalage", "tool:sub_convert"),
        ("Polices", "TTF, OTF, WOFF, WOFF2", "tool:fonts"),
        ("3D", "STL, OBJ, 3MF, GLB, PLY", "tool:mesh_convert")]},
    {"id": "video", "name": "Vidéo", "color": "#6a45f5", "tools": [
        ("Upscaling IA", "Nomos, SeedVR2… jusqu'en 4K", "upscale"),
        ("Clips TikTok", "les meilleurs moments d'une longue vidéo, sous-titrés", "clips"),
        ("Couper et assembler", "sans perte de qualité", "tool:video_cut"),
        ("Compresser", "à une taille précise (8 Mo, 25 Mo…)", "tool:video_compress"),
        ("Sous-titres", "intégrer (VLC), styliser, incruster", "tool:video_subs"),
        ("Transcription", "sous-titres automatiques très précis", "tool:transcribe"),
        ("Éditeur de sous-titres", "texte et temps, vidéo à côté", "tool:sub_editor"),
        ("Traduire des sous-titres", "dans 18 langues, hors ligne", "tool:sub_translate"),
        ("Extraire des images", "miniatures, photos d'une vidéo", "tool:video_frames"),
        ("Recadrage vertical", "suit le visage, pour TikTok", "tool:vertical"),
        ("Fluidifier en 60 i/s", "interpolation IA (RIFE)", "tool:interpolate"),
        ("Ralenti IA", "×2, ×4, ×8, fluide", "tool:slowmo"),
        ("Synchro son et image", "cale le son de l'enregistreur", "tool:av_sync"),
        ("Proxys de montage", "monter en 4K sans ramer", "tool:proxy"),
        ("Stabiliser", "vidéo tremblée", "tool:stabilize"),
        ("Enregistrer l'écran", "avec ou sans micro", "record")]},
    {"id": "audio", "name": "Audio", "color": "#ff5c7a", "tools": [
        ("Voix off IA", "lit ton texte avec une vraie voix", "voice"),
        ("Voix → voix", "change de voix, garde les intonations", "tool:voice_convert"),
        ("Mes voix", "créer, cloner, gérer", "voices"),
        ("Dictée partout", "tiens une touche, parle, c'est écrit", "dictation"),
        ("Studio", "mix et master : prod, voix, pistes ou morceau fini", "studio"),
        ("Sound design IA", "ambiances, bruitages, impacts pour une vidéo", "sounddesign"),
        ("Apprendre un son", "tes titres préférés → un style de mastering", "tool:cible"),
        ("Séparer voix et musique", "karaoké, sample, remix", "tool:separate"),
        ("Débruiter", "vent, souffle, ventilateur", "tool:denoise"),
        ("Transcrire", "texte et sous-titres", "tool:transcribe"),
        ("Normaliser le volume", "standard YouTube et TikTok", "tool:audio_normalize"),
        ("Couper les silences", "voix off, podcast, mémo", "tool:audio_silence"),
        ("BPM et tonalité", "tempo, tonalité, Camelot", "tool:audio_bpm"),
        ("Tags et pochette", "titre, artiste, image du MP3", "tool:audio_tags")]},
    {"id": "image", "name": "Image", "color": "#3fc1d6", "tools": [
        ("Détourage", "fond transparent, couleur, flou, ombre", "tool:remove_bg"),
        ("Gomme magique", "effacer un objet, une personne", "tool:erase"),
        ("Photo produit", "détourer, fond propre, formats", "tool:product_photo"),
        ("Agrandir", "upscale IA des photos", "tool:upscale_image"),
        ("Restaurer les visages", "photos floues ou anciennes", "tool:face_restore"),
        ("Compression", "même rendu, bien plus léger", "tool:image_compress"),
        ("Texte d'une image", "OCR : copier le texte", "tool:ocr"),
        ("Traitement par lots", "redimensionner, renommer, filigrane", "tool:image_batch"),
        ("Métadonnées", "voir, supprimer le GPS", "tool:image_meta"),
        ("Palette de couleurs", "HEX, RVB, nuancier Adobe", "tool:palette"),
        ("Pack d'icônes", "Windows, Mac, web, iPhone, Android", "tool:icons")]},
    {"id": "pdf", "name": "Documents et PDF", "color": "#f5a524", "tools": [
        ("Fusionner et diviser", "assembler, séparer, tourner", "tool:pdf_pages"),
        ("Compresser un PDF", "pour l'envoyer par mail", "tool:pdf_compress"),
        ("Lire un scan", "texte d'un PDF scanné (OCR)", "tool:ocr"),
        ("Protéger", "mot de passe, déverrouiller", "tool:pdf_protect"),
        ("PDF vers Word", "modifiable", "tool:pdf_word"),
        ("Bureautique vers PDF", "Word, Excel, PowerPoint", "tool:office_pdf"),
        ("Contrôle avant impression", "couleurs, polices, résolution, fonds perdus", "tool:preflight"),
        ("Imposition", "livret, planches, repères de coupe", "tool:impose"),
        ("Comparer deux PDF", "différences surlignées (BAT)", "tool:pdf_compare"),
        ("Scan → PDF cherchable", "texte reconnu par-dessus le scan", "tool:pdf_ocr")]},
    {"id": "text", "name": "Texte", "color": "#e0569b", "tools": [
        ("Correcteur", "orthographe, grammaire, accords", "text:correct"),
        ("Reformuler", "plus clair, plus court, plus pro…", "text:rephrase"),
        ("Humaniser", "un texte d'IA qui sonne naturel", "text:humanize"),
        ("Détecteur d'IA", "écrit par une IA ou par une personne ?", "text:detect"),
        ("Traduire", "dans 18 langues, sur ton ordinateur", "text:translate"),
        ("Résumer", "l'essentiel d'un long texte", "text:summary"),
        ("Écrire un mail", "à partir de notes en vrac, ou répondre", "text:mail"),
        ("Points clés", "décisions et tâches d'une réunion", "text:points"),
        ("Nettoyer un texte de PDF", "retours à la ligne, mots coupés", "text:clean"),
        ("Casse et compteur", "MAJUSCULES, minuscules, mots, temps de lecture", "text:case")]},
    {"id": "files", "name": "Fichiers", "color": "#2eb87e", "tools": [
        ("Archives", "ZIP, 7z, créer, extraire, mot de passe", "tool:archive"),
        ("Polices", "aperçu, installer, alléger", "tool:fonts"),
        ("Doublons", "fichiers et photos en double", "tool:duplicates"),
        ("Rangement auto", "par type, par date, par extension", "tool:tidy"),
        ("Renommer en lot", "numéros, dates, modèles", "tool:rename"),
        ("Vérifier un fichier", "empreinte SHA-256", "tool:hash"),
        ("Coffre-fort", "chiffrer fichiers et dossiers (mot de passe)", "tool:coffre"),
        ("Protéger du code", "Lua, Python, JS : illisible mais fonctionnel", "tool:code_protect")]},
    {"id": "3d", "name": "3D", "color": "#8b7cff", "tools": [
        ("Convertir", "STL, OBJ, 3MF, GLB", "tool:mesh_convert"),
        ("Réparer", "trous, faces inversées", "tool:mesh_repair"),
        ("Simplifier", "moins de polygones", "tool:mesh_simplify"),
        ("Mesures", "volume, poids, filament", "tool:mesh_measure")]},
    {"id": "utils", "name": "Utilitaires", "color": "#64748b", "tools": [
        ("QR codes", "stylés, avec logo, lien ou Wi-Fi", "tool:qr"),
        ("Mots de passe", "coffre à mots de passe (code principal)", "vault"),
        ("Mots de passe Wi-Fi", "ceux enregistrés sur ce PC", "tool:wifi_keys"),
        ("Capture d'écran", "annotations, flou automatique", "capture"),
        ("Pipette", "une couleur n'importe où à l'écran", "picker"),
        ("Recettes", "enchaîner plusieurs outils", "recipes"),
        ("Dossier surveillé", "traite tout ce qui y arrive", "watch"),
        ("Éteindre à la fin", "veille ou arrêt quand tout est fini", "tasks")]},
]


# --------------------------------------------------------------------------
# Presse-papiers (sans Tk)
# --------------------------------------------------------------------------
def clipboard_get():
    try:
        if IS_WIN:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=10,
                               creationflags=O.NO_WINDOW)
            return r.stdout
        if IS_MAC:
            return subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=10).stdout
    except Exception as e:
        log_error(f"presse-papiers: {e}")
    return ""


def clipboard_set(text):
    try:
        if IS_WIN:
            subprocess.run(["clip"], input=text.encode("utf-16-le"), timeout=10, creationflags=O.NO_WINDOW)
        elif IS_MAC:
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), timeout=10)
        return True
    except Exception as e:
        log_error(f"presse-papiers: {e}")
        return False


# --------------------------------------------------------------------------
# Temps restant : vitesse de progression mesurée sur les 30 dernières secondes
# --------------------------------------------------------------------------
class Eta:
    def __init__(self):
        self.s = {}

    def feed(self, key, p, running=True):
        now = time.time()
        pts = self.s.setdefault(key, [])
        if not running:
            pts.clear()
            return
        if pts and p + 0.5 < pts[-1][1]:     # la progression est repartie de zéro (étape suivante)
            pts.clear()
        pts.append((now, p))
        while pts and now - pts[0][0] > 40:
            pts.pop(0)

    def get(self, key):
        pts = self.s.get(key) or []
        if len(pts) < 3 or pts[-1][0] - pts[0][0] < 4:
            return None
        (t0, p0), (t1, p1) = pts[0], pts[-1]
        rate = (p1 - p0) / max(0.001, t1 - t0)
        if rate <= 0.0005:
            return None
        return (100.0 - p1) / rate


def fmt_left(sec):
    if sec is None:
        return ""
    sec = int(max(0, sec))
    if sec < 60:
        return f"{max(1, sec)} s"
    if sec < 3600:
        m, s = divmod(sec, 60)
        return f"{m} min {s:02d} s" if m < 10 else f"{m} min"
    h, m = divmod(sec // 60, 60)
    return f"{h} h {m:02d} min"


def parse_speed(txt):
    """« 2.31MiB/s » → octets par seconde."""
    m = re.match(r"\s*([\d.,]+)\s*([KMG]?i?B)/s", txt or "")
    if not m:
        return 0.0
    n = float(m.group(1).replace(",", "."))
    mult = {"B": 1, "KiB": 1024, "KB": 1000, "MiB": 1024 ** 2, "MB": 1e6, "GiB": 1024 ** 3, "GB": 1e9}
    return n * mult.get(m.group(2), 1)


def fmt_speed(bps):
    if bps <= 0:
        return "0 Mo/s"
    mo = bps / 1024 ** 2
    return f"{mo:.1f} Mo/s".replace(".", ",") if mo < 100 else f"{mo:.0f} Mo/s"


# --------------------------------------------------------------------------
# Cœur de l'appli : remplace l'ancienne fenêtre Tk pour le moteur
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# Mise à jour de Moby lui-même : au démarrage, puis toutes les 3 heures.
# Les versions sont publiées sur GitHub (dépôt public, onglet Releases).
# Chaque fichier est vérifié avec son empreinte SHA-256 (fichier SHA256SUMS.txt de la version).
# --------------------------------------------------------------------------
APP_REPO = "Mathis-pin/Moby"      # dépôt public (l'ancien nom ViDio-plus redirige ici)
APP_CHECK_EVERY = 3 * 3600
APP_ASSET = "Moby-Setup.exe" if IS_WIN else "Moby-mac.zip"
APP_GUID = "{6F1B2C3D-8A4E-4F5B-9C7D-1E2F3A4B5C6D}"


def install_dir():
    """Dossier où l'installateur a mis Moby (choisi par l'utilisateur), lu dans le registre de Windows."""
    if not IS_WIN:
        return ""
    import winreg
    key = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_GUID}_is1"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as k:
                    loc = winreg.QueryValueEx(k, "InstallLocation")[0]
                    if loc and os.path.isfile(os.path.join(loc, "Moby.exe")):
                        return os.path.normpath(loc)
            except OSError:
                continue
    return ""


def installed_exe():
    d = install_dir()
    return os.path.join(d, "Moby.exe") if d else ""


def is_installed_copy():
    if O.IS_STORE:
        return True
    d = install_dir()
    return bool(IS_WIN and d and os.path.normcase(os.path.dirname(os.path.abspath(sys.executable))) == os.path.normcase(d))


def _ver(t):
    return tuple(int(x) for x in re.findall(r"\d+", t or "")[:3]) or (0,)


class AppUpdater:
    def __init__(self, core):
        self.core = core
        self.latest = ""
        self.notes = ""
        self.url = ""
        self.sums_url = ""
        self.size = 0
        self.state = "idle"      # idle / checking / uptodate / available / downloading / ready / error
        self.progress = 0.0
        self.error = ""
        self.last = 0.0
        self.file = ""

    def frozen(self):
        return bool(getattr(sys, "frozen", False))

    def check(self, manual=False):
        if O.IS_STORE:              # version Microsoft Store : le Store installe lui-même les mises à jour
            self.state = "store"
            return
        if self.state in ("checking", "downloading"):
            return
        self.state, self.error = "checking", ""
        try:
            d = json.loads(http_get(f"https://api.github.com/repos/{APP_REPO}/releases/latest", timeout=20))
            tag = d.get("tag_name") or ""
            assets = {a.get("name"): a for a in d.get("assets") or []}
            a, sums = assets.get(APP_ASSET), assets.get("SHA256SUMS.txt")
            self.last = time.time()
            portable = IS_WIN and self.frozen() and not is_installed_copy()
            if (_ver(tag) > _ver(APP_VERSION) or (portable and _ver(tag) >= _ver(APP_VERSION))) and a and sums:
                url = a.get("browser_download_url") or ""
                if not url.lower().startswith(f"https://github.com/{APP_REPO}/releases/download/".lower()):
                    raise ValueError("adresse de téléchargement inattendue")
                self.latest, self.notes = tag.lstrip("v"), (d.get("body") or "")[:3000]
                self.url, self.sums_url, self.size = url, sums.get("browser_download_url") or "", int(a.get("size") or 0)
                self.state = "available"
            else:
                self.state = "uptodate"
        except Exception as e:
            self.last = time.time()
            self.state = "error" if manual else "idle"
            self.error = "Impossible de vérifier les mises à jour de Moby." if manual else ""
            log_error(f"maj Moby: {e}")

    def install(self):
        if O.IS_STORE or self.state != "available" or not self.frozen():
            return False
        threading.Thread(target=self._download, daemon=True).start()
        return True

    def _download(self):
        self.state, self.progress, self.error = "downloading", 0.0, ""
        try:
            folder = os.path.join(DEP_DIR, "maj")
            O.shutil.rmtree(folder, ignore_errors=True)
            os.makedirs(folder, exist_ok=True)
            sums = http_get(self.sums_url, timeout=30).decode("utf-8", "replace")
            want = ""
            for line in sums.splitlines():
                parts = line.strip().split()
                if len(parts) == 2 and parts[1].lstrip("*") == APP_ASSET:
                    want = parts[0].lower()
            if not re.fullmatch(r"[0-9a-f]{64}", want):
                raise ValueError("empreinte absente de la version")
            dest = os.path.join(folder, APP_ASSET)

            def prog(done, total):
                self.progress = 100.0 * done / max(1, total or self.size)
            O.http_download(self.url, dest, prog, timeout=120)
            if O.sha256_file(dest) != want:
                raise ValueError("le fichier téléchargé ne correspond pas à son empreinte")
            self.file = dest
            self.state = "ready"
        except Exception as e:
            self.state, self.error = "available", f"Mise à jour impossible : {e}"
            log_error(f"maj Moby: {e}")

    def restart(self):
        """Remplace l'appli par la nouvelle version, puis la relance (après la fermeture propre de celle-ci)."""
        if self.state != "ready" or not self.file:
            return False
        pid = os.getpid()
        if IS_WIN:
            # PowerShell caché : attend la fermeture de Moby, lance l'installateur en silencieux ; l'installateur rouvre Moby.
            # (pas de fichier .cmd : ses fenêtres de console s'affichaient et la boucle d'attente se bloquait)
            # Avant l'installateur : les programmes de Moby encore ouverts (dictée, moteurs IA) sont fermés, sinon l'installation
            # silencieuse s'annule ; si elle échoue quand même, l'ancienne version est rouverte (jamais rester sans Moby).
            setup = self.file.replace("'", "''")
            dep = os.path.normpath(DEP_DIR).replace("'", "''")
            app = (install_dir() or os.path.dirname(os.path.abspath(sys.executable))).replace("'", "''")
            exe = (installed_exe() or os.path.abspath(sys.executable)).replace("'", "''")
            ps = (f"$ErrorActionPreference='SilentlyContinue'; Wait-Process -Id {pid} -Timeout 60; Start-Sleep -Milliseconds 500; "
                  f"Get-Process | Where-Object {{ $_.Id -ne $PID -and $_.Path -and ($_.Path -like '{dep}\\*' -or $_.Path -like '{app}\\*') }} | "
                  f"Stop-Process -Force; Start-Sleep -Milliseconds 800; "
                  f"$p = Start-Process -FilePath '{setup}' -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/CLOSEAPPLICATIONS' -PassThru -Wait; "
                  f"if ($p -and $p.ExitCode -ne 0) {{ Start-Process -FilePath '{exe}' }}")
            subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
                              "-Command", ps], creationflags=O.NO_WINDOW | 0x00000200, close_fds=True)
        else:
            app = os.path.abspath(os.path.join(os.path.dirname(sys.executable), "..", ".."))
            if not app.endswith(".app"):
                return False
            folder = os.path.dirname(self.file)
            script = os.path.join(folder, "maj.sh")
            with open(script, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n"
                        f"while kill -0 {pid} 2>/dev/null; do sleep 1; done\n"
                        f"cd \"{folder}\" && /usr/bin/ditto -x -k \"{self.file}\" nouveau || exit 1\n"
                        f"NEW=$(ls -d nouveau/*.app | head -n 1)\n"
                        f"rm -rf \"{app}.ancien\"; mv \"{app}\" \"{app}.ancien\" && mv \"$NEW\" \"{app}\" "
                        f"|| mv \"{app}.ancien\" \"{app}\"\n"
                        f"xattr -dr com.apple.quarantine \"{app}\" 2>/dev/null\n"
                        f"open \"{app}\"\n")
            os.chmod(script, 0o755)
            subprocess.Popen(["/bin/sh", script], start_new_session=True, close_fds=True)
        return True

    def snapshot(self):
        return {"state": self.state, "latest": self.latest, "current": APP_VERSION, "notes": self.notes,
                "installed": is_installed_copy() if IS_WIN else True,
                "progress": round(self.progress, 1), "error": self.error, "frozen": self.frozen(),
                "size": human_size(self.size) if self.size else "", "store": O.IS_STORE}


# --------------------------------------------------------------------------
# Ressources utilisées par chaque tâche (processeur, mémoire, disque, carte graphique)
# --------------------------------------------------------------------------
try:
    import psutil
except Exception:
    psutil = None


def _fmt_bytes(n):
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.1f} Go".replace(".", ",")
    return f"{n / 1024 ** 2:.0f} Mo"


class ResMon:
    """Mesure toutes les 2 s, seulement quand une tâche tourne : coût négligeable."""

    def __init__(self):
        self.cache = {}         # pid -> psutil.Process (cpu_percent a besoin de deux mesures)
        self.io = {}            # id de tâche -> (temps, octets lus+écrits)
        self.data = {}          # id de tâche -> dict affiché
        self.gpu = None
        self.ncpu = (psutil.cpu_count() or 1) if psutil else 1
        self.smi = O.shutil.which("nvidia-smi")

    def _tree(self, procs):
        out = []
        for pr in procs:
            if pr is None:
                continue
            pid = getattr(pr, "pid", None)
            if not pid:
                continue
            try:
                root = self.cache.get(pid) or psutil.Process(pid)
                self.cache[pid] = root
                out.append(root)
                for c in root.children(recursive=True):
                    out.append(self.cache.setdefault(c.pid, c))
            except Exception:
                pass
        return out

    def _gpu(self):
        if not self.smi:
            return None, {}
        try:
            g = subprocess.run([self.smi, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
                               creationflags=O.NO_WINDOW).stdout.strip().splitlines()
            a = subprocess.run([self.smi, "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=4, creationflags=O.NO_WINDOW).stdout
            per = {}
            for line in a.splitlines():
                parts = [x.strip() for x in line.split(",")]
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    per[int(parts[0])] = int(parts[1]) * 1024 ** 2
            if g:
                name, util, used, total, temp = [x.strip() for x in g[0].split(",")][:5]
                return {"name": name, "util": int(util), "used": int(used) * 1024 ** 2, "total": int(total) * 1024 ** 2,
                        "temp": int(temp)}, per
        except Exception:
            pass
        return None, {}

    def sample(self, core):
        if psutil is None:
            return
        roots = {}
        for j in list(core.dl.jobs):
            if j.state == "running":
                roots["dl:" + j.id] = [j.proc]
        if core.conv.running:
            roots["conv"] = [core.conv.proc]
        up = core.up
        if up.running:
            roots["up"] = [up.proc, up.enc, getattr(up.comfy, "proc", None) if up.comfy else None]
        if core.installer.running:
            roots["inst"] = [core.installer.proc]
        for j in list(core.tools.jobs):
            if j.state == "running":
                roots["tool:" + j.id] = [j.proc]
        if not roots:
            self.data, self.io = {}, {}
            return
        heavy = "up" in roots
        gpu, per = self._gpu() if heavy or self.gpu is None else (self.gpu, {})
        if heavy:
            self.gpu = gpu
        now = time.time()
        data = {}
        alive = set()
        for tid, procs in roots.items():
            cpu = ram = iob = 0.0
            vram = 0
            for p in self._tree(procs):
                alive.add(p.pid)
                try:
                    with p.oneshot():
                        cpu += p.cpu_percent(None)
                        ram += p.memory_info().rss
                        try:
                            io = p.io_counters()
                            iob += io.read_bytes + io.write_bytes
                        except Exception:
                            pass
                    vram += per.get(p.pid, 0)
                except Exception:
                    pass
            t0, b0 = self.io.get(tid, (now, iob))
            rate = (iob - b0) / max(0.5, now - t0) if now > t0 else 0.0
            self.io[tid] = (now, iob)
            d = {"cpu": f"{min(100.0, cpu / self.ncpu):.0f} %", "ram": _fmt_bytes(ram),
                 "disk": fmt_speed(max(0.0, rate))}
            if tid in ("up",) and gpu:
                d.update(gpu=f"{gpu['util']} %", vram=_fmt_bytes(vram) if vram else
                         f"{_fmt_bytes(gpu['used'])} / {_fmt_bytes(gpu['total'])}", gpu_name=gpu["name"],
                         temp=f"{gpu['temp']} °C")
            data[tid] = d
        self.cache = {pid: p for pid, p in self.cache.items() if pid in alive}
        self.data = data

    def machine(self):
        if psutil is None:
            return {}
        vm = psutil.virtual_memory()
        return {"cpu": f"{psutil.cpu_percent(None):.0f} %", "ram": f"{_fmt_bytes(vm.used)} / {_fmt_bytes(vm.total)}"}


class Core:
    def __init__(self):
        os.makedirs(DEP_DIR, exist_ok=True)
        self.cfg = Config()
        COMFY_CFG.update({k: self.cfg.get(k) for k in ("comfy_python", "comfy_main", "comfy_base")})
        for d in self.cfg.dirs().values():
            os.makedirs(d, exist_ok=True)
        self.history = History()
        self.gate = ToolGate()
        self.env = {"node": False, "js_flag": False, "ytdlp": "", "ffmpeg": "", "esrgan": os.path.exists(ESRGAN),
                    "comfy": False}
        self.status = "Démarrage…"
        self.updating = False
        self.history_rev = 0
        self.update_rev = 0
        self.env_rev = 0
        self.drop = {"seq": 0, "paths": []}
        self.updater = Updater(self)
        self.dl = DownloadManager(self)
        self.up = Upscaler(self)
        self.conv = Converter()
        self.installer = EngineInstaller()
        self.eta = Eta()
        self.app_update = AppUpdater(self)
        self.res = ResMon()
        self.tools = TL.ToolRunner()
        self.after = None
        self.allowed = set()            # fichiers que la page a le droit de faire ouvrir
        self.conv_kept = False          # liste de conversion mise de côté (reprise possible)
        self._restore()
        self.watcher = PT.Watcher(self)
        self.after = PT.AfterAll(self)
        DIC.DICTATION.copy = clipboard_set
        DIC.ENGINE.before = DIC.EDITOR.before = lambda: None if VX.ENGINE.busy else VX.ENGINE.stop()
        VX.ENGINE.before = DIC.free
        threading.Thread(target=self._startup, daemon=True).start()
        threading.Thread(target=self._ticker, daemon=True).start()

    # ---- crochets appelés par le moteur
    def post(self, fn, *args):
        try:
            fn(*args)
        except Exception as e:
            log_error(f"post: {e}")

    def set_status(self, text):
        self.status = text

    def refresh_history(self):
        self.history_rev += 1

    def refresh_update_log(self):
        self.update_rev += 1

    def on_update_state(self, busy):
        self.updating = busy
        if not busy:
            self.status = "Prêt"

    def refresh_env_async(self):
        threading.Thread(target=self.refresh_env, daemon=True).start()

    def refresh_env(self):
        e = self.env
        e["node"] = O.shutil.which("node") is not None
        e["ytdlp"] = Updater.ytdlp_version()
        e["ffmpeg"] = Updater.ffmpeg_version()
        e["esrgan"] = os.path.exists(ESRGAN)
        _COMFY_CACHE[0] = 0.0
        e["comfy"] = bool(find_comfyui())
        if e["ytdlp"]:
            try:
                e["js_flag"] = "--js-runtimes" in run([YTDLP, "--help"], timeout=30).stdout
            except Exception:
                e["js_flag"] = False
        self.env_rev += 1

    def _startup(self):
        try:
            O.MOVER.clean_old()         # modèles déplacés sur un autre disque : l'ancien emplacement peut être vidé
        except Exception as e:
            log_error(f"ancien emplacement: {e}")
        try:
            self.status = "Vérification des composants…"
            missing = not os.path.exists(YTDLP) or not ffmpeg_exe()
            self.refresh_env()
            threading.Thread(target=self.app_update.check, daemon=True).start()
            if missing or self.cfg.get("auto_update", True):
                self.updater.check_all(blocking=True)
            self.refresh_env()
            if not self.updating:
                self.status = "Prêt"
        except Exception as e:
            log_error(f"démarrage: {e}")
            self.status = "Prêt"

    def _ticker(self):
        """Tâches de fond : vérification des mises à jour, arrêt du moteur SeedVR2 inutilisé, temps restant."""
        last_check = 0
        while True:
            try:
                self.up.comfy_idle()
                VX.ENGINE.idle()
                DIC.DICTATION.tick()
                au = self.app_update
                if au.last and time.time() - au.last > APP_CHECK_EVERY and au.state not in ("downloading", "ready"):
                    threading.Thread(target=au.check, daemon=True).start()
                if time.time() - last_check > 300:
                    last_check = time.time()
                    if self.cfg.get("auto_update", True):
                        last = self.cfg.get("last_update_check")
                        due = True
                        if last:
                            try:
                                elapsed = (O.datetime.now() - O.datetime.strptime(last, "%Y-%m-%d %H:%M:%S")).total_seconds()
                                due = elapsed >= float(self.cfg.get("update_interval_h", 6)) * 3600
                            except Exception:
                                due = True
                        if due:
                            threading.Thread(target=self.updater.check_all, daemon=True).start()
                for j in list(self.dl.jobs):
                    self.eta.feed("dl:" + j.id, j.progress, j.state == "running")
                self.eta.feed("conv", self._conv_progress(), self.conv.running and not self.conv.paused)
                self.eta.feed("up", self.up.progress, self.up.running and not self.up.paused)
                self.eta.feed("inst", self.installer.progress, bool(self.installer.running))
                for j in list(self.tools.jobs):
                    self.eta.feed("tool:" + j.id, j.progress, j.state == "running")
                self.eta.feed("ia", IA.INSTALLER.progress, bool(IA.INSTALLER.current))
                tick = getattr(self, "_tick", 0) + 1
                self._tick = tick
                if tick % 2 == 0:
                    self.res.sample(self)
                if tick % 3 == 0:
                    self.save_tasks()           # la liste sur le disque suit toujours l'état réel
            except Exception as e:
                log_error(f"ticker: {e}")
            time.sleep(1.0)

    def _conv_progress(self):
        todo = [i for i in self.conv.items if i.state != "skipped"]
        return sum(i.progress for i in todo) / max(1, len(todo))

    # ---- tâches gardées d'une session à l'autre
    def _restore(self):
        data = read_json(TASKS_PATH, {})
        for d in data.get("downloads", []):
            try:
                self.dl.add(Job.from_dict(d))
            except Exception:
                pass
        conv = data.get("convert") or {}
        paths = [p for p in conv.get("paths", []) if os.path.isfile(p)]
        if paths:
            self.conv.add(paths)
            for it in self.conv.items:
                it.status = "Mis de côté"
            self.conv.opts = conv.get("opts") or {}
            self.conv_kept = True
        for d in data.get("tools", []):
            try:
                if d.get("tid") in TL.TOOLS:
                    j = TL.ToolJob.from_dict(d)
                    j.files = [f for f in j.files if os.path.exists(f)]
                    if j.files or TL.TOOLS[j.tid]["kind"] == "optional":
                        self.tools.add(j)
                        for f in j.files:
                            _allow_core(self, f)
            except Exception as e:
                log_error(f"reprise outil: {e}")

    def save_tasks(self):
        dls = [j.to_dict() for j in self.dl.jobs if j.state in ("queued", "running", "paused")]
        conv = {}
        pending = [i.path for i in self.conv.items if i.state in ("queued", "running")]
        if pending and (self.conv.running or self.conv_kept):
            conv = {"paths": pending, "opts": self.conv.opts}
        data = {"downloads": dls, "convert": conv, "tools": self.tools.saved()}
        key = json.dumps(data, sort_keys=True, default=str)
        if key == getattr(self, "_saved_key", None):
            return
        self._saved_key = key
        try:
            write_json(TASKS_PATH, data)
        except Exception as e:
            log_error(f"taches: {e}")

    def shutdown(self):
        """Fermeture : tout ce qui tourne est mis de côté pour être repris au prochain lancement."""
        O.MOVER.cancel = True
        DIC.DICTATION.shutdown()
        VOICE_REC.stop()
        for j in self.dl.jobs:
            if j.state == "running":
                j.pausing = j.cancel = True
                O.kill_tree(j.proc)
        if self.conv.running:
            self.conv_kept = True
            self.conv.stop(keep=True)
        self.tools.shutdown()
        VX.ENGINE.stop()
        if self.up.running and self.up.kind == "full":
            self.up.stop(keep=True)
        elif self.up.running:
            self.up.stop()
        t0 = time.time()
        while (self.up.running or self.conv.running) and time.time() - t0 < 8:
            time.sleep(0.2)
        self.save_tasks()
        try:
            self.up.cleanup()
        except Exception:
            pass

    # ---- liste unifiée des tâches (panneau Tâches, accueil, pages)
    def kept_upscales(self):
        out = []
        try:
            for n in sorted(os.listdir(WORK_DIR)):
                d = os.path.join(WORK_DIR, n)
                st = read_json(os.path.join(d, "etat.json"), {})
                if not st.get("path") or (self.up.running and os.path.normcase(d) == os.path.normcase(
                        self.up.resume_dir or "")):
                    continue
                total = int(st.get("total") or 0)
                done_segs = len(st.get("segs") or [])
                done = int(st.get("done") or done_segs * int(st.get("chunk") or 120))
                for sub in ("fait0", "lot0_out0", "lot1_out0"):        # images déjà agrandies, pas encore en vidéo
                    try:
                        done += len(os.listdir(os.path.join(d, sub)))
                    except OSError:
                        pass
                out.append({"dir": d, "path": st["path"], "opts": st.get("opts") or {}, "total": total,
                            "segs": done_segs, "done": min(done, total), "name": n, "out": st.get("out") or ""})
        except FileNotFoundError:
            pass
        except Exception as e:
            log_error(f"upscales gardés: {e}")
        return out

    def tasks(self):
        items = []
        speed = 0.0
        for j in list(self.dl.jobs):
            sp = parse_speed(j.speed) if j.state == "running" else 0.0
            speed += sp
            eta = j.eta if (j.eta and j.state == "running") else fmt_left(self.eta.get("dl:" + j.id)) if j.state == "running" else ""
            acts = {"queued": ["pause", "cancel"], "running": ["pause", "cancel"], "paused": ["resume", "cancel"],
                    "error": ["retry"], "done": ["open", "folder"], "cancelled": ["retry"]}.get(j.state, [])
            if j.path:
                self.allowed.add(os.path.normcase(os.path.abspath(j.path)))
            items.append({"id": "dl:" + j.id, "family": "download", "title": j.title,
                          "sub": " · ".join(x for x in (KIND_LABELS.get(j.kind, ""), j.fmt,
                                                         QUALITY_LABELS.get(j.quality, "") if j.kind != "audio" else "",
                                                         j.size) if x),
                          "progress": round(j.progress, 1), "state": j.state, "status": j.status, "eta": eta,
                          "speed": j.speed.strip() if j.state == "running" else "", "actions": acts,
                          "error": j.error})
        cv = self.conv
        if cv.items and (cv.running or self.conv_kept or cv.summary):
            n = len(cv.items)
            prog = self._conv_progress()
            if cv.running:
                state = "paused" if cv.paused else "running"
                acts = ["resume" if cv.paused else "pause", "stop", "cancel"]
                cur = cv.current
                status = f"{'En pause' if cv.paused else 'Conversion'} : {os.path.basename(cur.path)}" if cur else "Conversion…"
            elif self.conv_kept:
                state, acts, status = "stopped", ["resume", "cancel"], "Mis de côté — reprends quand tu veux"
            else:
                state = "done"
                acts, status = ["clear"], cv.summary
            fmt = CONV_FORMATS.get((cv.opts or {}).get("fmt", ""), ("", "", ""))[2]
            items.append({"id": "conv", "family": "convert", "title": f"Conversion · {n} fichier{'s' if n > 1 else ''}",
                          "sub": f"vers {fmt}" if fmt else "", "progress": round(prog, 1), "state": state,
                          "status": status, "eta": fmt_left(self.eta.get("conv")) if state == "running" else "",
                          "speed": "", "actions": acts, "error": ""})
        up = self.up
        if up.running or (up.kind and (up.result or up.error or up.status.startswith(("Annul", "Mis de côté")))):
            name = os.path.basename(up.path or "")
            if up.running:
                state = "paused" if up.paused else "running"
                acts = ["resume" if up.paused else "pause"] + (["stop"] if up.kind == "full" else []) + ["cancel"]
            elif up.error:
                state, acts = "error", []
            elif up.result:
                state, acts = "done", ["open", "folder"]
                self.allowed.add(os.path.normcase(os.path.abspath(up.result)))
            else:
                state, acts = "cancelled", []
            if not (up.kept and state in ("cancelled",)):
                items.append({"id": "up", "family": "video",
                              "title": ("Aperçu · " if up.kind == "preview" else "Upscaling · ") + name,
                              "sub": "", "progress": round(up.progress, 1), "state": state, "status": up.status,
                              "eta": fmt_left(self.eta.get("up")) if state == "running" else "", "speed": "",
                              "actions": acts, "error": up.error,
                              "confirm": {"cancel": "Annuler l'upscaling et effacer ce qui est déjà fait ? "
                                                    "Pour le garder et continuer un autre jour, choisis plutôt "
                                                    "« Reprendre plus tard »."} if up.kind == "full" else {}})
        for k in self.kept_upscales():
            frac = k["done"] / k["total"] if k["total"] else 0
            pct = 8 + 86 * frac if k["total"] else 0
            part = _PARTIAL.get(k["name"], "")
            if part == "…":
                status = "Préparation de la partie déjà faite…"
            elif k["total"]:
                status = (f"Mis de côté — {round(100 * frac)} % fait ({k['done']} / {k['total']} images). "
                          "Reprend là où il s'était arrêté, même après un redémarrage.")
            else:
                status = "Mis de côté — reprend là où il s'était arrêté"
            items.append({"id": "upk:" + k["name"], "family": "video",
                          "title": "Upscaling · " + os.path.basename(k["path"]),
                          "sub": f"{model_by_key(k['opts'].get('model'))['label']} · × {k['opts'].get('factor', 2)}",
                          "progress": round(min(95, pct), 1), "state": "stopped", "status": status, "eta": "", "speed": "",
                          "actions": ["resume"] + (["partial"] if k["segs"] and part != "…" else []) + ["cancel"],
                          "confirm": {"cancel": f"Supprimer le travail déjà fait ({round(100 * frac)} %) ? "
                                                "Il faudra tout recommencer. Ta vidéo d'origine n'est pas touchée."},
                          "error": ""})
        acts_for = {"queued": ["stop", "cancel"], "running": ["pause", "stop", "cancel"], "paused": ["resume", "stop", "cancel"],
                    "stopped": ["resume", "cancel"], "error": ["retry", "clear"], "done": ["open", "folder", "clear"],
                    "cancelled": ["retry", "clear"]}
        for j in list(self.tools.jobs):
            t = TL.TOOLS[j.tid]
            for o in j.outputs:
                _allow_core(self, o)
            acts = list(acts_for.get(j.state, []))
            if j.state == "done" and not j.outputs:
                acts = ["see", "clear"]
            n = len(j.files)
            sub = os.path.basename(j.files[0]) + (f" + {n - 1}" if n > 1 else "") if n else ""
            items.append({"id": "tool:" + j.id, "family": t["family"], "title": t["name"] + (" · " + sub if sub else ""),
                          "sub": "", "progress": round(j.progress, 1), "state": j.state, "status": j.status,
                          "eta": fmt_left(self.eta.get("tool:" + j.id)) if j.state == "running" else "", "speed": "",
                          "actions": acts, "error": j.error, "tool": j.tid, "job": j.id})
        ai = IA.INSTALLER
        if ai.current:
            items.append({"id": "ia", "family": "library", "title": "Installation · " + IA.ASSETS[ai.current]["label"],
                          "sub": "", "progress": ai.progress, "state": "running", "status": ai.status, "speed": ai.speed,
                          "eta": fmt_left(self.eta.get("ia")), "actions": ["cancel"], "error": ""})
        inst = self.installer
        if inst.running:
            items.append({"id": "inst", "family": "library", "title": "Installation · " +
                          EngineInstaller.LABELS.get(inst.running, ""), "sub": "", "progress": round(inst.progress, 1),
                          "state": "running", "status": inst.status, "eta": fmt_left(self.eta.get("inst")),
                          "speed": "", "actions": ["cancel"], "error": ""})
        for t in items:
            r = self.res.data.get(t["id"])
            if r and t["state"] == "running":
                t["res"] = r
        return items, speed


CORE = None
WINDOW = None


def _allow_core(core, path):
    if path:
        core.allowed.add(os.path.normcase(os.path.abspath(path)))


# --------------------------------------------------------------------------
# Fonctions accessibles depuis la page (et seulement elles)
# --------------------------------------------------------------------------
def _txt(v, n=500):
    return str(v or "")[:n]


def _is_url(u):
    u = (u or "").strip()
    return u.lower().startswith(("http://", "https://")) and len(u) < 4000 and not any(c in u for c in "\r\n\t ")


def _allow(path):
    if path:
        CORE.allowed.add(os.path.normcase(os.path.abspath(path)))


def _is_allowed(path):
    if not path:
        return False
    p = os.path.normcase(os.path.abspath(path))
    if p in CORE.allowed:
        return True
    roots = [CORE.cfg["download_dir"], DEP_DIR] + [d for d in [CORE.cfg.get("conv_dir")] if d]
    return any(p == os.path.normcase(os.path.abspath(r)) or p.startswith(os.path.normcase(os.path.abspath(r)) + os.sep)
               for r in roots if r)


def boot():
    """Données fixes pour la page : textes, listes de choix, catalogue."""
    return {
        "app": APP_NAME, "version": APP_VERSION, "platform": PLAT,
        "catalog": [{"id": f["id"], "name": f["name"], "color": f["color"],
                     "tools": [{"name": t[0], "desc": t[1], "page": t[2]} for t in f["tools"]]} for f in CATALOG],
        "kinds": KIND_LABELS, "qualities": QUALITY_LABELS, "audio_formats": AUDIO_FORMATS,
        "video_formats": VIDEO_FORMATS, "browsers": BROWSERS, "intervals": list(INTERVALS.items()), "delays": list(DELAYS.items()),
        "conv_formats": {k: {"family": v[0], "ext": v[1], "label": v[2]} for k, v in CONV_FORMATS.items()},
        "conv_groups": [[g, list(ks)] for g, ks in CONV_GROUPS], "conv_quality": list(CONV_QUALITY),
        "conv_sizes": list(CONV_SIZES),
        "up_modes": UP_MODES, "cleanup": list(CLEANUP),
        "out_quality": {k: v["label"] for k, v in OUTPUT_QUALITY.items()},
        "fx_specs": [{"key": k, "label": l, "min": lo, "max": hi, "help": FX_HELP.get(k, "")} for k, l, lo, hi in FX_SPECS],
        "fx_groups": FX_GROUPS, "speed_labels": SPEED_LABELS,
        "models": [{"key": m["key"], "label": m["label"], "kind": m["kind"], "speed": m["speed"],
                    "reco": bool(m.get("reco")), "desc": m["desc"], "engine": "seedvr2" if is_comfy(m) else "esrgan",
                    "size": human_size(model_size(m))} for m in UPSCALE_MODELS],
        "settings": settings_get(),
        "tools": TL.public_specs(),
        "voice": VX.options(),
        "dictee": {"keys": [k[:2] for k in DIC.KEYS], "langs": IA.LANGS, "supported": DIC.supported()},
        "ia_needs": {k: True for k in IA.NEEDS},
        "theme": CORE.cfg.get("theme", "auto"),
        "tool_last": {k: v for k, v in (read_json(TOOL_LAST_FILE, {}) or {}).items() if k in TL.TOOLS and isinstance(v, dict)},
    }


def state():
    """Instantané léger, demandé toutes les ~0,7 s par la page."""
    try:
        vault.auto_lock_check()        # reverrouille le coffre à mots de passe après un moment d'inactivité
    except Exception:
        pass
    items, speed = CORE.tasks()
    running = sum(1 for t in items if t["state"] == "running")
    waiting = sum(1 for t in items if t["state"] == "queued")
    paused = sum(1 for t in items if t["state"] in ("paused", "stopped"))
    up = CORE.up
    cv = CORE.conv
    for i in cv.items:
        if i.out:
            _allow(i.out)
    return {
        "status": CORE.status, "updating": CORE.updating,
        "history_rev": CORE.history_rev, "update_rev": CORE.update_rev, "env_rev": CORE.env_rev,
        "tasks": items, "stats": {"running": running, "waiting": waiting, "paused": paused, "speed": fmt_speed(speed)},
        "env": {"ytdlp": CORE.env.get("ytdlp"), "ffmpeg": CORE.env.get("ffmpeg"), "node": CORE.env.get("node"),
                "esrgan": CORE.env.get("esrgan"), "seedvr2": CORE.env.get("comfy")},
        "drop": CORE.drop,
        "convert": {"running": cv.running, "paused": cv.paused, "summary": cv.summary, "kept": CORE.conv_kept,
                    "items": [{"name": os.path.basename(i.path), "family": i.family, "size": human_size(i.size),
                               "info": TL.media_info_cached(i.path),
                               "state": i.state, "status": i.status, "progress": round(i.progress, 1),
                               "out": bool(i.out)} for i in cv.items]},
        "upscale": {"running": up.running, "paused": up.paused, "kind": up.kind, "progress": round(up.progress, 1),
                    "status": up.status, "error": up.error, "result": bool(up.result),
                    "result_name": os.path.basename(up.result or ""), "preview_ready": up.preview_ready,
                    "eta": fmt_left(CORE.eta.get("up")) if up.running and not up.paused else ""},
        "app_update": CORE.app_update.snapshot(),
        "ia": IA.INSTALLER.snapshot(),
        "dictee": {"phase": DIC.DICTATION.phase, "n": len(DIC.DICTATION.last)},
        "models": O.MOVER.state(),
        "rec": PT.RECORDER.state(),
        "after": CORE.after.state(),
        "machine": CORE.res.machine() if CORE.res.data else {},
        "installer": {"running": CORE.installer.running, "progress": round(CORE.installer.progress, 1),
                      "status": CORE.installer.status, "error": CORE.installer.error, "done": CORE.installer.done},
        "vault": {"exists": vault.exists(), "locked": vault.locked()},
    }


# ---- tâches
def task_action(task_id, action):
    task_id, action = _txt(task_id, 200), _txt(action, 20)
    if task_id.startswith("dl:"):
        job = next((j for j in CORE.dl.jobs if j.id == task_id[3:]), None)
        if not job:
            return False
        if action == "pause":
            CORE.dl.pause(job)
        elif action == "resume":
            CORE.dl.resume(job)
        elif action == "cancel":
            if job.state == "paused":
                job.state, job.status = "cancelled", "Annulé"
            else:
                CORE.dl.cancel(job)
        elif action == "retry":
            CORE.dl.retry(job)
        elif action == "open" and job.path and os.path.exists(job.path):
            open_path(job.path)
        elif action == "folder" and job.path:
            reveal_in_folder(job.path)
        CORE.save_tasks()
        return True
    if task_id == "conv":
        cv = CORE.conv
        if action == "pause":
            cv.set_paused(True)
        elif action == "resume":
            if cv.running:
                cv.set_paused(False)
            elif CORE.conv_kept:
                CORE.conv_kept = False
                cv.start(cv.opts, only_pending=True)
        elif action == "stop":
            CORE.conv_kept = True
            cv.stop(keep=True)
        elif action == "cancel":
            if cv.running:
                cv.stop()
            CORE.conv_kept = False
        elif action == "clear":
            cv.summary = ""
            cv.items = [i for i in cv.items if i.state in ("queued", "running")]
        CORE.save_tasks()
        return True
    if task_id == "up":
        up = CORE.up
        if action == "pause":
            up.set_paused(True)
        elif action == "resume":
            up.set_paused(False)
        elif action == "stop":
            up.stop(keep=True)
        elif action == "cancel":
            up.stop()
        elif action == "open" and up.result:
            open_path(up.result)
        elif action == "folder" and up.result:
            reveal_in_folder(up.result)
        return True
    if task_id.startswith("upk:"):
        name = os.path.basename(task_id[4:])
        k = next((x for x in CORE.kept_upscales() if x["name"] == name), None)
        if not k:
            return False
        if action == "resume" and not CORE.up.running:
            CORE.up.start(k["path"], k["opts"], resume_dir=k["dir"])
        elif action == "cancel":
            O.shutil.rmtree(k["dir"], ignore_errors=True)
        elif action == "partial" and _PARTIAL.get(name) != "…":
            _PARTIAL[name] = "…"
            threading.Thread(target=_export_partial, args=(k,), daemon=True).start()
        return True
    if task_id.startswith("tool:"):
        j = CORE.tools.get(task_id[5:])
        if not j:
            return False
        if action in ("open", "folder"):
            out = next((o for o in j.outputs if os.path.exists(o)), "")
            if out:
                (open_path if action == "open" else reveal_in_folder)(out)
        elif action == "see":
            return True
        else:
            CORE.tools.action(j, action)
        CORE.save_tasks()
        return True
    if task_id == "ia" and action == "cancel":
        IA.INSTALLER.stop()
        return True
    if task_id == "inst" and action == "cancel":
        CORE.installer.stop()
        return True
    return False


# ---- téléchargement
def download_add(text, kind, fmt, quality, compat):
    urls = []
    for part in re.split(r"\s+", _txt(text, 100000)):
        if _is_url(part) and part not in urls:
            urls.append(part)
    kind = kind if kind in KIND_LABELS else "video"
    fmts = AUDIO_FORMATS if kind == "audio" else VIDEO_FORMATS
    fmt = fmt if fmt in fmts else fmts[0]
    quality = "max" if kind == "audio" else (quality if quality in QUALITY_LABELS else "max")
    compat = bool(compat) and kind != "audio" and fmt != "WebM"
    for u in urls:
        CORE.dl.add(Job(u, kind, fmt, quality, compat))
    c = CORE.cfg
    c["last_kind"] = kind
    c["last_audio_fmt" if kind == "audio" else "last_video_fmt"] = fmt
    if kind != "audio":
        c["last_quality"] = quality
        c["compat_editing"] = bool(compat)
    c.save()
    CORE.save_tasks()
    return len(urls)


def download_analyze(url):
    url = _txt(url, 4000).strip()
    if not _is_url(url):
        return {"ok": False, "text": "Colle d'abord un lien qui commence par http."}
    try:
        cmd = [YTDLP, "-J", "--no-playlist", "--skip-download", "--no-warnings"]
        browser = (CORE.cfg.get("browser") or "aucun").lower()
        if browser != "aucun":
            cmd += ["--cookies-from-browser", browser]
        if CORE.env.get("node") and CORE.env.get("js_flag"):
            cmd += ["--js-runtimes", "node"]
        with CORE.gate:
            res = run(cmd + ["--", url], timeout=120)
        if res.returncode != 0 and "--cookies-from-browser" in cmd and O.cookie_error(res.stderr.lower()):
            i = cmd.index("--cookies-from-browser")
            del cmd[i:i + 2]                  # cookies illisibles : on réessaie sans
            with CORE.gate:
                res = run(cmd + ["--", url], timeout=120)
        if res.returncode != 0:
            errs = [l[6:].strip() for l in res.stderr.splitlines() if l.startswith("ERROR:")]
            return {"ok": False, "text": "Analyse impossible : " + DownloadManager.friendly(errs or [res.stderr.strip()])}
        d = json.loads(res.stdout)
        heights = [f.get("height") or 0 for f in d.get("formats") or []]
        return {"ok": True, "title": d.get("title") or "Sans titre", "uploader": d.get("uploader") or "",
                "duration": human_duration(d["duration"]) if d.get("duration") else "",
                "max": f"{max(heights)}p" if heights and max(heights) else "", "site": d.get("extractor_key") or ""}
    except Exception as e:
        return {"ok": False, "text": f"Analyse impossible : {e}"}


def download_clear():
    CORE.dl.clear_finished()
    CORE.save_tasks()
    return True


def clipboard_paste():
    return clipboard_get()[:100000]


def clipboard_copy(text):
    return clipboard_set(_txt(text, 100000))


def open_download_dir():
    open_path(CORE.cfg["download_dir"])
    return True


# ---- recherche
def search(query, mode):
    q = _txt(query, 300).strip()
    if not q:
        return {"items": [], "title": ""}
    if _is_url(q):
        kind = "channel" if CHANNEL_RE.search(q) else "playlist"
        return open_list(q, kind, "videos", 1)
    if mode == "channels":
        target = ("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q) + "&sp=EgIQAg%3D%3D")
        d = yt_json(target, ["--playlist-end", "30"], CORE.env, CORE.gate)
    else:
        d = yt_json(f"ytsearch{SEARCH_COUNT}:{q}", (), CORE.env, CORE.gate)
    items = [_entry(norm_entry(e)) for e in d.get("entries") or [] if e]
    return {"items": items, "title": f"{len(items)} {'chaînes' if mode == 'channels' else 'résultats'} pour « {q} »",
            "ctx": None}


def _entry(it):
    if it["kind"] == "channel":
        meta = human_count(it["followers"], "abonnés") if it["followers"] else "Chaîne"
    elif it["kind"] == "playlist":
        meta = f"{it['count']} vidéos" if it.get("count") else "Playlist"
    else:
        meta = " · ".join(x for x in ("EN DIRECT" if it["live"] else human_duration(it["duration"]) if it["duration"] else "",
                                      human_count(it["views"], "vues") if it["views"] else "") if x)
    return {"kind": it["kind"], "url": it["url"], "title": it["title"], "channel": it["channel"],
            "channel_url": it["channel_url"], "meta": meta, "thumb": it["thumb"], "live": it["live"]}


def open_list(url, kind, tab="videos", start=1):
    url = _txt(url, 2000)
    if not _is_url(url):
        return {"items": [], "title": "Lien invalide"}
    tab = tab if tab in ("videos", "shorts", "streams", "playlists") else "videos"
    start = max(1, int(start or 1))
    if kind == "channel" and start == 1:
        url = channel_tab_url(url, tab)
    end = start + CHANNEL_BATCH - 1
    d = yt_json(url, ["--playlist-start", str(start), "--playlist-end", str(end)], CORE.env, CORE.gate, timeout=180)
    if d.get("_type") != "playlist":
        items, name, more = [norm_entry(d)], d.get("title") or url, False
    else:
        items = [norm_entry(e) for e in d.get("entries") or [] if e]
        name = d.get("channel") or d.get("uploader") or d.get("title") or url
        name = re.sub(r"\s+-\s+(Videos|Shorts|Live|Playlists)$", "", name)
        more = len(items) >= CHANNEL_BATCH
    return {"items": [_entry(i) for i in items], "title": name,
            "ctx": {"url": url, "kind": kind, "name": name, "next": end + 1, "more": more,
                    "web": d.get("webpage_url") or url}}


_THUMBS = {}


def thumbs(urls):
    """Miniatures en data: (la page n'a aucun accès réseau). https seulement, 2 Mo au plus."""
    out = {}
    for u in list(urls or [])[:60]:
        u = _txt(u, 1000)
        if not u.startswith("https://"):
            continue
        if u not in _THUMBS:
            try:
                data = http_get(u, timeout=15)
                if len(data) > 2 * 1024 * 1024 or Image is None:
                    continue
                im = Image.open(io.BytesIO(data)).convert("RGB")
                im.thumbnail((320, 180), Image.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=82)
                _THUMBS[u] = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
            except Exception:
                _THUMBS[u] = ""
        if _THUMBS.get(u):
            out[u] = _THUMBS[u]
    return out


def search_download(entries, kind, fmt, quality):
    kind = kind if kind in KIND_LABELS else "video"
    fmts = AUDIO_FORMATS if kind == "audio" else VIDEO_FORMATS
    fmt = fmt if fmt in fmts else fmts[0]
    quality = "max" if kind == "audio" else (quality if quality in QUALITY_LABELS else "max")
    compat = bool(CORE.cfg.get("compat_editing", True)) and kind != "audio" and fmt != "WebM"
    n = 0
    for e in list(entries or [])[:500]:
        if isinstance(e, dict) and e.get("kind") == "video" and _is_url(e.get("url")):
            j = Job(e["url"], kind, fmt, quality, compat)
            j.title = _txt(e.get("title"), 300) or e["url"]
            CORE.dl.add(j)
            n += 1
    CORE.save_tasks()
    return n


def open_web(url):
    if _is_url(url):
        webbrowser.open(url)
        return True
    return False


# ---- historique
def history_list(query="", flt="all"):
    q = _txt(query, 200).strip().lower()
    out = []
    for e in CORE.history.items:
        if flt == "errors" and e.get("status") != "Échec":
            continue
        if flt in KIND_LABELS and e.get("kind") != flt:
            continue
        if q and q not in (e.get("title", "") + " " + e.get("url", "")).lower():
            continue
        exists = bool(e.get("path")) and os.path.exists(e.get("path", ""))
        if exists:
            _allow(e["path"])
        out.append({"id": e.get("id"), "date": e.get("date", "")[:16], "title": e.get("title", ""),
                    "kind": KIND_LABELS.get(e.get("kind"), ""), "fmt": e.get("fmt", ""),
                    "size": human_size(e["size"]) if e.get("size") else "", "status": e.get("status", ""),
                    "error": e.get("error", ""), "exists": exists, "url": e.get("url", "")})
    out.sort(key=lambda e: e["date"], reverse=True)
    return {"items": out[:2000], "total": len(CORE.history.items)}


def history_action(ids, action):
    ids = [str(i) for i in (ids or [])][:2000]
    sel = [e for e in (CORE.history.get(i) for i in ids) if e]
    if action == "open":
        for e in sel[:1]:
            if e.get("path") and os.path.exists(e["path"]):
                open_path(e["path"])
                return True
        return False
    if action == "folder":
        for e in sel[:1]:
            reveal_in_folder(e.get("path", ""))
        return True
    if action == "copy":
        return clipboard_set("\n".join(e.get("url", "") for e in sel if e.get("url")))
    if action == "redownload":
        for e in sel:
            if not _is_url(e.get("url")):
                continue
            fmt = (e.get("fmt") or ("MP3" if e.get("kind") == "audio" else "MP4"))
            fmt = {"WEBM": "WebM"}.get(fmt.upper(), fmt.upper())
            j = Job(e["url"], e.get("kind", "video"), fmt, e.get("quality", "max"), e.get("compat", True))
            j.title = e.get("title") or e["url"]
            CORE.dl.add(j)
        return True
    if action == "remove":
        CORE.history.remove([e["id"] for e in sel])
        CORE.history_rev += 1
        return True
    return False


def history_clear():
    CORE.history.clear()
    CORE.history_rev += 1
    return True


# ---- boîtes de dialogue natives
def _filter(t):
    """pywebview n'accepte que « Nom (motif) », avec un nom fait de lettres, chiffres et espaces."""
    m = re.match(r"^\s*(.*?)\s*\((.*)\)\s*$", t)
    desc, pat = (m.group(1), m.group(2)) if m else ("", t)
    parts = [x.strip() for x in desc.split(",") if x.strip()]
    desc = " ".join(parts[:-1]) + " et " + parts[-1] if len(parts) > 1 else desc
    desc = " ".join(re.sub(r"[^\w ]+", " ", desc).split()) or "Fichiers"
    pat = ";".join(p for p in (x.strip() for x in pat.split(";")) if re.fullmatch(r"\*(\.\w+)+|\*\.\*", p)) or "*.*"
    return f"{desc} ({pat})"


def _dialog_open(multiple, types):
    import webview
    types = tuple(_filter(t) for t in types)
    try:
        res = WINDOW.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=multiple, file_types=types)
    except Exception as e:
        log_error(f"dialogue: {e}")
        try:                                       # la boîte s'ouvre quand même, sans filtre
            res = WINDOW.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=multiple)
        except Exception as e2:
            log_error(f"dialogue sans filtre: {e2}")
            res = None
    paths = [os.path.normpath(p) for p in (res or []) if p]
    for p in paths:
        _allow(p)
    return paths


_SKIP_DIRS = {"__pycache__", "node_modules", "$recycle.bin", "system volume information", ".git", ".svn"}
WALK_MAX = 5000


def walk_files(folder, keep=None, limit=WALK_MAX):
    """Tous les fichiers d'un dossier et de ses sous-dossiers, dans l'ordre (dossier par dossier, noms triés comme dans
    l'Explorateur). Les fichiers et dossiers cachés ou système sont ignorés. Chaque fichier gardé devient utilisable par la page."""
    out = []
    key = lambda n: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", n)]
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted((d for d in dirs if not d.startswith((".", "$")) and d.lower() not in _SKIP_DIRS), key=key)
        for n in sorted(files, key=key):
            if n.startswith((".", "~$")) or n.lower() in ("desktop.ini", "thumbs.db"):
                continue
            p = os.path.join(root, n)
            if keep is None or keep(p):
                out.append(p)
                _allow(p)
                if len(out) >= limit:
                    return out
    return out


def _dialog_folder():
    import webview
    try:
        res = WINDOW.create_file_dialog(webview.FileDialog.FOLDER)
    except Exception as e:
        log_error(f"dialogue: {e}")
        res = None
    return os.path.normpath(res[0]) if res else ""


def _pattern(exts):
    return ";".join("*" + e for e in exts)


# ---- conversion
def convert_pick():
    paths = _dialog_open(True, (f"Vidéo, audio, image ({_pattern(VIDEO_EXT + AUDIO_EXT + IMAGE_EXT)})",
                                "Tous les fichiers (*.*)"))
    return _conv_add(paths, True)


CONV_EXTS = tuple(sorted(set(VIDEO_EXT + AUDIO_EXT + IMAGE_EXT + (".pdf",))))


def convert_pick_dir():
    d = _dialog_folder()
    if not d:
        return 0
    _allow(d)
    return _conv_add([d], True)


def convert_add_paths(paths):
    """Fichiers déposés sur la fenêtre : seulement ceux que Python a vus passer (dépôt, dialogue, appli)."""
    return _conv_add(paths, False)


def _conv_add(paths, trusted):
    ok = []
    for p in list(paths or [])[:2000]:
        p = os.path.normpath(_txt(p, 2000))
        if trusted or _is_allowed(p):
            if os.path.isfile(p):
                ok.append(p)
            elif os.path.isdir(p):
                ok += walk_files(p, lambda q: q.lower().endswith(CONV_EXTS), 2000 - len(ok))
        if len(ok) >= 2000:
            break
    if CORE.conv.running:
        return 0
    CORE.conv_kept = False
    return CORE.conv.add(ok)


def convert_remove(indexes):
    if CORE.conv.running:
        return False
    idx = {int(i) for i in (indexes or []) if str(i).isdigit()}
    CORE.conv.items = [it for n, it in enumerate(CORE.conv.items) if n not in idx]
    return True


def convert_clear():
    if not CORE.conv.running:
        CORE.conv.items, CORE.conv.summary, CORE.conv_kept = [], "", False
        CORE.save_tasks()
    return True


def convert_remember(opts):
    """Garde le format, la qualité et la taille choisis, même sans lancer de conversion."""
    opts = opts if isinstance(opts, dict) else {}
    c = CORE.cfg
    c.update(conv_fmt=opts.get("fmt") if opts.get("fmt") in CONV_FORMATS else c.get("conv_fmt", "mp4"),
             conv_quality=opts.get("quality") if opts.get("quality") in CONV_QUALITY else c.get("conv_quality", "Maximale"),
             conv_size=opts.get("size") if opts.get("size") in CONV_SIZES else c.get("conv_size", "Taille d'origine"),
             conv_pdf_one=bool(opts.get("pdf_one", True)))
    c.save()
    return True


def convert_start(opts):
    opts = opts if isinstance(opts, dict) else {}
    fmt = opts.get("fmt") if opts.get("fmt") in CONV_FORMATS else "mp4"
    o = {"fmt": fmt, "quality": opts.get("quality") if opts.get("quality") in CONV_QUALITY else "Maximale",
         "size": opts.get("size") if opts.get("size") in CONV_SIZES else "Taille d'origine",
         "dir": CORE.cfg.get("conv_dir") or "", "pdf_one": bool(opts.get("pdf_one", True))}
    if not CORE.conv.items:
        return {"ok": False, "text": "Ajoute d'abord des fichiers."}
    if not any(conv_possible(i.family, fmt) for i in CORE.conv.items):
        return {"ok": False, "text": f"Aucun fichier de la liste ne peut devenir du {CONV_FORMATS[fmt][2]}."}
    CORE.cfg.update(conv_fmt=fmt, conv_quality=o["quality"], conv_size=o["size"], conv_pdf_one=o["pdf_one"])
    CORE.cfg.save()
    CORE.conv_kept = False
    CORE.conv.start(o)
    return {"ok": True}


def convert_choose_dir():
    d = _dialog_folder()
    if d:
        CORE.cfg["conv_dir"] = d
        CORE.cfg.save()
    return CORE.cfg.get("conv_dir") or ""


def convert_reset_dir():
    CORE.cfg["conv_dir"] = ""
    CORE.cfg.save()
    return ""


def convert_open(index=None):
    items = CORE.conv.items
    if index is not None and str(index).isdigit() and int(index) < len(items) and items[int(index)].out:
        reveal_in_folder(items[int(index)].out)
        return True
    outs = [i.out for i in items if i.out and os.path.exists(i.out)]
    if outs:
        reveal_in_folder(outs[-1])
        return True
    if CORE.cfg.get("conv_dir"):
        open_path(CORE.cfg["conv_dir"])
    return True


# ---- upscaling
def upscale_videos():
    files = []
    for key, d in CORE.cfg.dirs().items():
        if key == "audio":
            continue
        try:
            for name in os.listdir(d):
                p = os.path.join(d, name)
                if name.lower().endswith(VIDEO_EXTS) and os.path.isfile(p):
                    files.append(p)
        except Exception:
            pass
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    out = []
    for p in files[:200]:
        _allow(p)
        out.append({"path": p, "name": os.path.basename(p), "size": human_size(os.path.getsize(p))})
    return out


def upscale_pick():
    paths = _dialog_open(False, (f"Vidéos ({_pattern(VIDEO_EXTS)})", "Tous les fichiers (*.*)"))
    if not paths:
        return None
    p = paths[0]
    return {"path": p, "name": os.path.basename(p), "size": human_size(os.path.getsize(p))}


def upscale_model_info(mode, key):
    m = model_by_key(key)
    need = ""
    if is_comfy(m) and not find_comfyui():
        need = "seedvr2"
        extra = "SeedVR2 n'est pas installé : installe-le depuis la Bibliothèque (≈ 7 Go)."
    elif not is_comfy(m) and not os.path.exists(ESRGAN):
        need = "esrgan"
        extra = "Real-ESRGAN est absent : installe-le (45 Mo), sinon l'agrandissement se fera sans IA."
    elif not model_installed(m):
        extra = f"Téléchargé automatiquement au premier usage ({human_size(model_size(m))})."
    else:
        extra = ""
    return {"desc": m["desc"], "extra": extra, "need": need,
            "fx_default": fx_defaults("anime" if mode == "anime" else "real", m)}


def upscale_settings():
    c = CORE.cfg
    mode = c.get("up_mode") if c.get("up_mode") in UP_MODES else "real"
    return {"mode": mode, "model_real": c.get("up_model_real"), "model_anime": c.get("up_model_anime"),
            "model_b_real": c.get("up_model_b_real") or "", "model_b_anime": c.get("up_model_b_anime") or "",
            "factor": c.get("up_factor") if c.get("up_factor") in (2, 3, 4) else 2,
            "clean": c.get("up_clean") if c.get("up_clean") in CLEANUP else "Aucun",
            "quality": c.get("up_quality") if c.get("up_quality") in OUTPUT_QUALITY else "high",
            "fx": clean_fx(c.get("up_fx"))}


def _up_opts(o):
    o = o if isinstance(o, dict) else {}
    mode = o.get("mode") if o.get("mode") in UP_MODES else "real"
    m = model_by_key(o.get("model"))
    mb = model_by_key(o.get("model_b")) if o.get("model_b") else None
    opts = {"mode": mode, "model": m["key"], "model_b": mb["key"] if mb and mb["key"] != m["key"] else "",
            "factor": int(o.get("factor")) if str(o.get("factor")) in ("2", "3", "4") else 2,
            "clean": o.get("clean") if o.get("clean") in CLEANUP else "Aucun",
            "quality": o.get("quality") if o.get("quality") in OUTPUT_QUALITY else "high",
            "fx": clean_fx(o.get("fx"))}
    if isinstance(o.get("times"), list):
        opts["times"] = [float(t) for t in o["times"][:3]]
    c = CORE.cfg
    c["up_mode"] = mode
    c["up_model_" + mode] = opts["model"]
    c["up_model_b_" + mode] = opts["model_b"]
    c["up_factor"], c["up_clean"], c["up_quality"], c["up_fx"] = (opts["factor"], opts["clean"], opts["quality"],
                                                                 opts["fx"])
    c.save()
    return opts


def upscale_preview(path, opts):
    path = _txt(path, 2000)
    if CORE.up.running or not _is_allowed(path) or not os.path.isfile(path):
        return False
    _PV.clear()
    CORE.up.preview(path, _up_opts(opts))
    return True


def upscale_start(path, opts):
    path = _txt(path, 2000)
    if CORE.up.running or not _is_allowed(path) or not os.path.isfile(path):
        return False
    o = _up_opts(opts)
    o.pop("times", None)
    CORE.up.start(path, o)
    return True


# ---- préréglages : réglages enregistrés sous un nom, par outil (upscaling, conversion, chaque outil)
PRESETS_FILE = os.path.join(DEP_DIR, "prereglages.json")
_SCOPE_RE = re.compile(r"^(up|convert|tool:[a-z0-9_]{1,40})$")


def _presets_all():
    d = read_json(PRESETS_FILE, {})
    return d if isinstance(d, dict) else {}


TOOL_LAST_FILE = os.path.join(DEP_DIR, "outils_reglages.json")


def _tool_keep(t, opts):
    """Réglages d'un outil qu'on peut garder d'une fois sur l'autre (pas de chemins ni de mots de passe)."""
    keys = {f["key"] for f in t["fields"] if f["type"] not in ("file", "dir", "password")}
    return {k: v for k, v in (opts or {}).items() if k in keys}


def tool_remember(tid, opts):
    """Garde les derniers réglages de chaque outil : on les retrouve au prochain lancement de Moby."""
    t = TL.TOOLS.get(tid) if isinstance(tid, str) else None
    if not t or not isinstance(opts, dict) or t.get("recipe"):
        return False
    keep = _tool_keep(t, opts)
    if len(json.dumps(keep)) > 20000:
        return False
    d = read_json(TOOL_LAST_FILE, {})
    d = d if isinstance(d, dict) else {}
    if d.get(tid) != keep:
        d[tid] = keep
        write_json(TOOL_LAST_FILE, d)
    return True


def preset_list(scope):
    if not isinstance(scope, str) or not _SCOPE_RE.match(scope):
        return []
    return [p for p in _presets_all().get(scope, []) if isinstance(p, dict) and p.get("name")]


def preset_save(scope, name, opts):
    """Enregistre (ou remplace, si le nom existe déjà) un préréglage. Les chemins et mots de passe ne sont pas gardés."""
    name = _txt(name, 60).strip()
    if not isinstance(scope, str) or not _SCOPE_RE.match(scope) or not name or not isinstance(opts, dict):
        return None
    if scope.startswith("tool:"):
        t = TL.TOOLS.get(scope[5:])
        if not t:
            return None
        skip = {f["key"] for f in t["fields"] if f["type"] in ("file", "dir", "password")}
        opts = {k: v for k, v in opts.items() if k not in skip and any(f["key"] == k for f in t["fields"])}
    elif scope == "up":
        opts = {k: v for k, v in _up_opts(dict(opts)).items() if k != "times"}
    else:
        opts = {k: opts[k] for k in ("fmt", "quality", "size", "pdf_one") if k in opts}
    if len(json.dumps(opts)) > 20000:
        return None
    d = _presets_all()
    lst = [p for p in d.get(scope, []) if p.get("name", "").lower() != name.lower()]
    lst.append({"name": name, "opts": opts})
    d[scope] = sorted(lst, key=lambda p: p["name"].lower())[:60]
    write_json(PRESETS_FILE, d)
    return d[scope]


def preset_delete(scope, name):
    if not isinstance(scope, str) or not _SCOPE_RE.match(scope):
        return []
    d = _presets_all()
    d[scope] = [p for p in d.get(scope, []) if p.get("name") != name]
    write_json(PRESETS_FILE, d)
    return d[scope]


def upscale_use_preset(opts):
    """Applique un préréglage d'upscaling : il devient le réglage courant de la page."""
    _up_opts(opts if isinstance(opts, dict) else {})
    return True


# ---- gestionnaire de mots de passe (voir vault.py)
import vault  # noqa: E402

_CLIP_CLEAR = {"val": None}


def vault_status():
    return {"exists": vault.exists(), "locked": vault.locked(), "count": vault.count()}


def vault_create(master):
    if vault.exists():
        return {"ok": False, "error": "Un coffre existe déjà."}
    if len((master or "").strip()) < 6:
        return {"ok": False, "error": "Choisis un code principal d'au moins 6 caractères (une phrase, c'est l'idéal)."}
    vault.create(master)
    return {"ok": True}


def vault_unlock(master):
    try:
        ok = vault.unlock(master or "")
    except Exception as e:
        return {"ok": False, "error": str(e)}
    return {"ok": ok, "error": "" if ok else "Code principal incorrect."}


def vault_lock():
    vault.lock()
    return True


def vault_list(query=""):
    try:
        return {"ok": True, "entries": vault.list_entries(_txt(query, 200))}
    except Exception:
        return {"ok": False, "entries": []}       # verrouillé


def vault_get(eid):
    try:
        return vault.get_entry(_txt(eid, 40))
    except Exception:
        return None


def vault_save(entry):
    try:
        if not isinstance(entry, dict):
            return {"ok": False, "error": "entrée invalide"}
        eid = vault.save_entry(entry)
        return {"ok": True, "id": eid}
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def vault_delete(eid):
    try:
        vault.delete_entry(_txt(eid, 40))
        return True
    except Exception:
        return False


def vault_change(old, new):
    try:
        if vault.change_master(old or "", new or ""):
            return {"ok": True}
        return {"ok": False, "error": "Ancien code incorrect."}
    except ValueError as e:
        return {"ok": False, "error": str(e)}


def vault_generate(length=20, upper=True, digits=True, symbols=True):
    try:
        return vault.generate(int(length), bool(upper), bool(digits), bool(symbols))
    except Exception:
        return vault.generate()


def vault_strength(pw):
    return vault.strength(_txt(pw, 500))


def vault_copy(eid):
    """Copie le mot de passe d'une entrée, et l'efface du presse-papiers au bout de 30 s (s'il n'a pas changé)."""
    e = None
    try:
        e = vault.get_entry(_txt(eid, 40))
    except Exception:
        return False
    if not e:
        return False
    pw = e.get("password", "")
    if not clipboard_set(pw):
        return False
    _CLIP_CLEAR["val"] = pw

    def clear():
        try:
            if _CLIP_CLEAR["val"] == pw and clipboard_get() == pw:
                clipboard_set("")
                _CLIP_CLEAR["val"] = None
        except Exception:
            pass
    threading.Timer(30.0, clear).start()
    return True


def vault_pick_import():
    paths = _dialog_open(False, ("Export de mots de passe (*.csv)", "Tous les fichiers (*.*)"))
    return paths[0] if paths else ""


def vault_import(path):
    try:
        p = _txt(path, 2000)
        if not os.path.isfile(p):
            return {"ok": False, "error": "Fichier introuvable."}
        n = vault.import_csv(p)
        return {"ok": True, "added": n}
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def file_info(paths):
    """Infos courtes de chaque fichier ajouté (taille, définition, durée…), pour toutes les pages."""
    out = {}
    for p in (paths or [])[:300]:
        p = _txt(p, 2000)
        if not _is_allowed(p):
            continue
        if os.path.isfile(p):
            out[p] = TL.media_info(p)
        elif os.path.isdir(p):
            try:
                n = 0
                for _r, _d, _fs in os.walk(p):
                    n += len(_fs)
                    if n > 5000:
                        break
                out[p] = f"Dossier \u00b7 {n} fichier{'s' if n != 1 else ''}" + ("+" if n > 5000 else "")
            except Exception:
                out[p] = "Dossier"
    return out


_PARTIAL = {}       # upscaling mis de côté → « … » pendant l'export de la partie déjà faite


def _export_partial(k):
    """Assemble les segments déjà finis d'un upscaling mis de côté en une vidéo « _partiel » à côté de la
    vidéo d'origine (copie sans réencodage : quelques secondes). Le travail mis de côté n'est pas touché."""
    name = k["name"]
    try:
        st = read_json(os.path.join(k["dir"], "etat.json"), {})
        segs = [os.path.join(k["dir"], n) for n in st.get("segs") or [] if os.path.exists(os.path.join(k["dir"], n))]
        ff = ffmpeg_exe()
        if not segs or not ff:
            raise RuntimeError("rien à assembler")
        q = (k["opts"] or {}).get("quality", "std")
        base, ext = os.path.splitext(k["out"] or os.path.splitext(k["path"])[0] + "_upscale.mp4")
        out = O.unique_path(base + "_partiel" + ext)
        lst = os.path.join(k["dir"], "partiel.txt")
        with open(lst, "w", encoding="utf-8") as f:
            for sg in segs:
                f.write(f"file '{os.path.basename(sg)}'\n")
        cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-i", k["path"],
               "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy", "-shortest"] + O.audio_codec_args(q) + O.container_args(q) + [out]
        r = O.run(cmd, timeout=3600)
        if r.returncode != 0 or not os.path.exists(out):
            raise RuntimeError((r.stderr or "").strip()[-200:])
        CORE.allowed.add(os.path.normcase(os.path.abspath(out)))
        reveal_in_folder(out)
        CORE.set_status("Partie déjà faite : " + os.path.basename(out))
    except Exception as e:
        log_error(f"upscale partiel: {e}")
        CORE.set_status("Impossible d'assembler la partie déjà faite.")
    finally:
        _PARTIAL.pop(name, None)


_PROBE = {}


def upscale_probe(path):
    """Définition de la vidéo choisie, pour montrer la taille finale selon × 2, × 3 ou × 4."""
    path = _txt(path, 2000)
    if not _is_allowed(path) or not os.path.isfile(path):
        return None
    key = (os.path.normcase(path), os.path.getmtime(path))
    if key not in _PROBE:
        ff = ffmpeg_exe()
        if not ff:
            return None
        dur, w, h, fps, _ = CORE.up._probe(ff, path)
        _PROBE[key] = {"w": w, "h": h, "dur": dur} if w else None
    r = _PROBE[key]
    return dict(r, info=TL.media_info(path)) if r else None


def upscale_result(action):
    r = CORE.up.result
    if r and os.path.exists(r):
        (open_path if action == "open" else reveal_in_folder)(r)
        return True
    return False


# ---- aperçu de l'upscaling : avant / après, finition en direct
_PV = {}


def preview_meta():
    d = CORE.up.preview_data
    CORE.up.preview_ready = False
    if not d:
        return None
    o = d["opts"]
    return {"model": d["model"], "w": d["w"], "h": d["h"], "W": d["W"], "H": d["H"], "ai": d["ai"],
            "has_b": d.get("has_b"), "ai_failed": d.get("ai_failed"), "b_failed": d.get("b_failed"),
            "per_frame": d["per_frame"], "frames": d["frames"], "path": d["path"],
            "times": [it["time"] for it in d["items"]],
            "time_labels": [human_duration(it["time"]) for it in d["items"]],
            "opts": {k: o.get(k) for k in ("mode", "model", "model_b", "factor", "clean", "quality", "fx")}}


def _pv_base(k):
    d = CORE.up.preview_data
    if not d or Image is None:
        return None
    key = (id(d), k)
    if _PV.get("key") != key:
        it = d["items"][k]
        before = Image.open(it["before"]).convert("RGB")
        src = before if it["src"] == it["before"] else Image.open(it["src"]).convert("RGB")
        ai = Image.open(it["ai"]).convert("RGB")
        ai_b = Image.open(it["ai_b"]).convert("RGB") if it.get("ai_b") else None
        _PV.clear()
        _PV.update(key=key, base=(before, src, ai, ai_b))
    return _PV["base"]


def _jpeg(im, q=90):
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=q)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def preview_view(k, zoom, cx, cy, vw, vh, fx):
    """Rend la zone visible : avant (agrandissement simple) et après (IA + finition), à la taille de l'écran."""
    try:
        k = max(0, min(2, int(k)))
        zoom = max(0, min(2, int(zoom)))
        cx, cy = min(1.0, max(0.0, float(cx))), min(1.0, max(0.0, float(cy)))
        vw, vh = max(40, min(3000, int(vw))), max(40, min(3000, int(vh)))
        base = _pv_base(k)
        if not base:
            return None
        d = CORE.up.preview_data
        before, src, ai, ai_b = base
        fx = clean_fx(fx)

        def box(im):
            bw, bh = min(im.width, vw / zoom), min(im.height, vh / zoom)
            x0 = min(max(0.0, cx * im.width - bw / 2), im.width - bw)
            y0 = min(max(0.0, cy * im.height - bh / 2), im.height - bh)
            return int(x0), int(y0), int(x0 + bw), int(y0 + bh)

        if zoom == 0:
            r = min(vw / before.width, vh / before.height)
            size = (max(1, int(before.width * r)), max(1, int(before.height * r)))
            b_img = before.resize(size, Image.LANCZOS)
            bx = (0, 0, ai.width, ai.height)
        else:
            b_img = before.crop(box(before))
            if zoom == 2:
                b_img = b_img.resize((b_img.width * 2, b_img.height * 2), Image.NEAREST)
            bx = box(ai)
        factor = d["opts"]["factor"]
        m = 8 * factor + 16
        big = (max(0, bx[0] - m), max(0, bx[1] - m), min(ai.width, bx[2] + m), min(ai.height, bx[3] + m))
        img = ai.crop(big)
        b = ai_b.crop(big) if (ai_b is not None and d["ai"]) else None
        if not d["ai"]:
            img = ffmpeg_fx_image(img, None, None, fx, factor, d.get("matrix", "bt709"))
        elif not fx_is_identity(fx, b is not None):
            img = ffmpeg_fx_image(img, src.crop(big), b, fx, factor, d.get("matrix", "bt709"))
        img = img.crop((bx[0] - big[0], bx[1] - big[1], bx[2] - big[0], bx[3] - big[1]))
        if zoom == 0:
            r = min(vw / img.width, vh / img.height)
            img = img.resize((max(1, int(img.width * r)), max(1, int(img.height * r))), Image.LANCZOS)
        elif zoom == 2:
            img = img.resize((img.width * 2, img.height * 2), Image.NEAREST)
        return {"before": _jpeg(b_img), "after": _jpeg(img)}
    except Exception as e:
        log_error(f"aperçu direct: {e}")
        return {"error": str(e)}


def fx_text(fx, has_b):
    return fx_summary(clean_fx(fx), bool(has_b))


# ---- bibliothèque
def library_state():
    rows = []
    for m in UPSCALE_MODELS:
        if is_comfy(m):
            continue
        rows.append({"key": m["key"], "label": m["label"], "kind": m["kind"], "speed": SPEED_LABELS[m["speed"]],
                     "size": human_size(model_size(m)), "installed": model_installed(m), "reco": bool(m.get("reco")),
                     "desc": m["desc"]})
    return {"models": rows, "esrgan": os.path.exists(ESRGAN), "seedvr2": bool(find_comfyui()),
            "installer": {"running": CORE.installer.running, "status": CORE.installer.status,
                          "progress": CORE.installer.progress}}


def library_install(what):
    if what in ("esrgan", "seedvr2") and not CORE.installer.running:
        CORE.installer.start(what)
        return True
    return False


def library_download(keys):
    keys = [k for k in (keys or []) if model_by_key(k)["key"] == k and not is_comfy(model_by_key(k))]
    keys = [k for k in keys if not model_installed(model_by_key(k))]
    if keys and not CORE.installer.running:
        CORE.installer.start("models", keys)
        return True
    return False


def library_delete(keys):
    if CORE.up.running or CORE.installer.running:
        return False
    for k in keys or []:
        m = model_by_key(k)
        if m["key"] != k or is_comfy(m):
            continue
        for name in m["files"]:
            try:
                os.remove(os.path.join(model_root(m), *name.split("/")))
            except OSError:
                pass
    return True


def library_remove_engine(what):
    if CORE.up.running or CORE.installer.running or what not in ("esrgan", "seedvr2"):
        return False
    if what == "seedvr2":
        CORE.up.comfy_stop()
    O.shutil.rmtree(SEEDVR_DIR if what == "seedvr2" else ESRGAN_DIR, ignore_errors=True)
    _COMFY_CACHE[0] = 0.0
    CORE.refresh_env_async()
    return True


def library_engine_size(what):
    return human_size(dir_size(SEEDVR_DIR if what == "seedvr2" else ESRGAN_DIR))


# ---- paramètres
SETTING_KEYS = {"browser": str, "max_parallel": int, "open_folder": bool, "allow_playlist": bool,
                "auto_update": bool, "update_interval_h": int, "update_delay_h": int, "compat_editing": bool}


def settings_get():
    c = CORE.cfg
    return {"browser": c.get("browser", "aucun"), "download_dir": c["download_dir"],
            "max_parallel": c.get("max_parallel", 2), "open_folder": bool(c.get("open_folder")),
            "allow_playlist": bool(c.get("allow_playlist")), "auto_update": bool(c.get("auto_update", True)),
            "update_interval_h": c.get("update_interval_h", 6), "update_delay_h": c.get("update_delay_h", 0),
            "last_update_check": c.get("last_update_check") or "", "compat_editing": bool(c.get("compat_editing", True)),
            "last_kind": c.get("last_kind", "video"), "last_audio_fmt": c.get("last_audio_fmt", "MP3"),
            "last_video_fmt": c.get("last_video_fmt", "MP4"), "last_quality": c.get("last_quality", "max"),
            "conv_fmt": c.get("conv_fmt", "mp4"), "conv_quality": c.get("conv_quality", "Maximale"),
            "conv_size": c.get("conv_size", "Taille d'origine"), "conv_dir": c.get("conv_dir") or "",
            "conv_pdf_one": bool(c.get("conv_pdf_one", True))}


def settings_set(values):
    values = values if isinstance(values, dict) else {}
    c = CORE.cfg
    for k, typ in SETTING_KEYS.items():
        if k in values:
            try:
                v = typ(values[k])
            except Exception:
                continue
            if k == "browser" and v.lower() not in [b.lower() for b in BROWSERS]:
                continue
            if k == "max_parallel":
                v = max(1, min(5, v))
            c[k] = v.lower() if k == "browser" else v
    c.save()
    return settings_get()


def settings_choose_dir():
    d = _dialog_folder()
    if d:
        CORE.cfg["download_dir"] = d
        CORE.cfg.save()
        for p in CORE.cfg.dirs().values():
            os.makedirs(p, exist_ok=True)
    return CORE.cfg["download_dir"]


def updates_check():
    threading.Thread(target=lambda: CORE.updater.check_all(manual=True), daemon=True).start()
    return True


def updates_rollback():
    if not any(os.path.exists(p + ".bak") for p in (YTDLP, FFMPEG, FFPROBE)):
        return {"ok": False, "text": "Aucune version précédente n'est disponible."}
    res = CORE.updater.rollback()
    if res is None:
        return {"ok": False, "text": "Une mise à jour est en cours, réessaie dans un instant."}
    return {"ok": True, "text": "Version précédente restaurée."}


def updates_log():
    return [{"date": e.get("date", "")[:16], "comp": e.get("comp", ""), "action": e.get("action", ""),
             "detail": e.get("detail", "")} for e in CORE.updater.log[:150]]


def app_update_check():
    threading.Thread(target=lambda: CORE.app_update.check(manual=True), daemon=True).start()
    return True


def app_update_install():
    return CORE.app_update.install()


def js_error(msg):
    """Erreur survenue dans la page : notée dans erreurs.log pour pouvoir la retrouver."""
    O.log_error("page: " + str(msg)[:2000])
    return True


def app_update_restart():
    """Ferme Moby (les tâches en cours sont mises de côté) et laisse le script installer la nouvelle version."""
    if not CORE.app_update.restart():
        return False
    threading.Timer(0.3, lambda: WINDOW.destroy()).start()
    return True


def open_dependencies():
    open_path(DEP_DIR)
    return True


# ---- outils (sans IA)
def _tool(tid):
    t = TL.TOOLS.get(_txt(tid, 60))
    if not t:
        raise ValueError("outil inconnu")
    return t


def _paths_ok(t, paths, need_accept=True):
    out = []
    for p in list(paths or [])[:5000]:
        p = os.path.normpath(_txt(p, 2000))
        if not _is_allowed(p) or not os.path.exists(p):
            continue
        if t["kind"] == "folder":
            if os.path.isdir(p):
                out.append(p)
        elif os.path.isdir(p):
            if t["id"] in ("archive", "coffre", "code_protect"):
                out.append(p)
            else:                                   # un dossier = tous les fichiers utiles qu'il contient, sous-dossiers compris
                out += [q for q in walk_files(p, (lambda q: TL.accepts(t, q)) if need_accept else None, 5000 - len(out)) if q not in out]
        elif (not need_accept or TL.accepts(t, p)) and p not in out:
            out.append(p)
        if len(out) >= 5000:
            break
    return out


def tool_pick(tid):
    t = _tool(tid)
    if t["kind"] == "folder":
        d = _dialog_folder()
        if d:
            _allow(d)
        return [d] if d else []
    exts = [e for a in t["accept"] for e in TL.EXT.get(a, ())]
    types = ((f"{', '.join(TL.FAMILY_LABEL[a] for a in t['accept'])} ({_pattern(exts)})",) if exts else ()) + ("Tous les fichiers (*.*)",)
    return _paths_ok(t, _dialog_open(t["multi"], types))


def tool_pick_dir(tid):
    """Bouton « Choisir un dossier » : le dossier entier, sous-dossiers compris."""
    t = _tool(tid)
    d = _dialog_folder()
    if not d:
        return []
    _allow(d)
    return _paths_ok(t, [d])


def tool_pick_field(tid, key):
    t = _tool(tid)
    f = next((x for x in t["fields"] if x["key"] == key and x["type"] in ("file", "dir")), None)
    if not f:
        return ""
    if f["type"] == "dir":
        d = _dialog_folder()
        if d:
            _allow(d)
        return d
    exts = [e for a in f.get("accept", ["any"]) for e in TL.EXT.get(a, ())]
    got = _dialog_open(False, ((f"{_pattern(exts)}",) if exts else ()) + ("Tous les fichiers (*.*)",))
    return got[0] if got else ""


def tool_filter(tid, paths):
    """Fichiers déposés : garde ceux que l'outil sait traiter."""
    t = _tool(tid)
    return _paths_ok(t, paths)


def _tool_opts(t, opts):
    o = TL.clean_opts(t, opts)
    for f in t["fields"]:
        if f["type"] in ("file", "dir") and o.get(f["key"]):
            p = os.path.normpath(o[f["key"]])
            o[f["key"]] = p if _is_allowed(p) and os.path.exists(p) else ""
    return o


def tool_inspect(tid, path):
    t = _tool(tid)
    p = _paths_ok(t, [path])
    if not p or not t["inspect"]:
        return None
    try:
        return t["inspect"](p[0])
    except Exception as e:
        return {"info": f"Lecture impossible : {e}"}


def tool_preview(tid, paths, opts):
    t = _tool(tid)
    if not t["preview"]:
        return None
    try:
        return t["preview"](_paths_ok(t, paths), _tool_opts(t, opts))
    except Exception as e:
        return {"error": str(e)}


def tool_start(tid, paths, opts):
    t = _tool(tid)
    files = _paths_ok(t, paths)
    o = _tool_opts(t, opts)
    if t["kind"] not in ("optional", "custom") or o.get("mode") == "read":
        if len(files) < t["min_files"]:
            return {"ok": False, "text": "Choisis d'abord un dossier." if t["kind"] == "folder" else "Ajoute d'abord des fichiers."}
    if not t["multi"]:
        files = files[:1]
    j = CORE.tools.add(TL.ToolJob(t["id"], files, o))
    CORE.save_tasks()
    try:
        if t["kind"] != "custom" or t["id"] == "voice_over":
            tool_remember(t["id"], o)
    except Exception as e:
        log_error(f"réglages outil: {e}")
    return {"ok": True, "job": j.id}


def _listen(d):
    """Extraits à comparer (avant / après / référence) : adresses lisibles par la page."""
    if not d:
        return None
    return {"name": d["name"], "sync": d["sync"], "freqs": d["freqs"], "curves": d["curves"],
            "tracks": [{"label": t["label"], "url": MEDIA.url(t["path"])} for t in d["tracks"] if os.path.isfile(t["path"])] if MEDIA else []}


def tool_job(jid):
    j = CORE.tools.get(_txt(jid, 40))
    if not j:
        return None
    for o in j.outputs:
        _allow(o)
    return {"id": j.id, "state": j.state, "status": j.status, "error": j.error, "progress": round(j.progress, 1),
            "summary": j.report.get("summary", ""), "tables": j.report.get("tables", []), "edit": bool(j.report.get("edit")),
            "text": j.report.get("text", ""), "listen": _listen(j.report.get("listen")), "voice": j.report.get("voice", ""), "files": [os.path.basename(f) for f in j.files],
            "outputs": [{"name": os.path.basename(o.rstrip("\\/")), "dir": os.path.isdir(o)} for o in j.outputs]}


def tool_output(jid, index, action):
    j = CORE.tools.get(_txt(jid, 40))
    try:
        o = j.outputs[int(index)]
    except Exception:
        return False
    if os.path.exists(o):
        (open_path if action == "open" else reveal_in_folder)(o)
        return True
    return False


def tasks_clear():
    CORE.dl.clear_finished()
    CORE.tools.clear_finished()
    if not CORE.conv.running and not CORE.conv_kept:
        CORE.conv.summary = ""
    CORE.save_tasks()
    return True


def set_theme(theme):
    CORE.cfg["theme"] = theme if theme in ("auto", "light", "dark") else "auto"
    CORE.cfg.save()
    return CORE.cfg["theme"]


# ---- modèles d'IA
def ia_state():
    return IA.assets_state()


def ia_install(keys):
    IA.INSTALLER.add([_txt(k, 40) for k in (keys or [])][:20])
    return True


def ia_remove(key):
    return IA.remove_asset(_txt(key, 40))


def tool_needs(tid):
    return IA.needs_for(_txt(tid, 60))


# ---- gomme magique
def image_view(path, maxside=1600):
    p = os.path.normpath(_txt(path, 2000))
    if not _is_allowed(p) or not os.path.isfile(p) or Image is None:
        return None
    im = TL._open_img(p).convert("RGB")
    W, H = im.size
    im.thumbnail((int(maxside), int(maxside)), Image.LANCZOS)
    return {"src": _jpeg(im, 88), "w": W, "h": H}


def erase_start(path, mask):
    p = os.path.normpath(_txt(path, 2000))
    if not _is_allowed(p) or not os.path.isfile(p):
        return {"ok": False, "text": "Image introuvable."}
    m = re.match(r"data:image/png;base64,([A-Za-z0-9+/=]+)$", str(mask or "")[:30_000_000])
    if not m:
        return {"ok": False, "text": "Peins d'abord ce qu'il faut effacer."}
    j = CORE.tools.add(TL.ToolJob("erase", [p], {"_mask": base64.b64decode(m.group(1))}))
    return {"ok": True, "job": j.id}


def tool_output_path(jid, index=0):
    """Chemin d'un résultat (pour enchaîner : gommer encore, éditer les sous-titres…)."""
    j = CORE.tools.get(_txt(jid, 40))
    try:
        o = j.outputs[int(index)]
    except Exception:
        return ""
    _allow(o)
    return o


# ---- éditeur de sous-titres
def editor_open(jid=None, media=None, subs=None):
    if jid:
        j = CORE.tools.get(_txt(jid, 40))
        e = (j.report.get("edit") if j else None) or {}
        media, subs = e.get("media"), e.get("subs")
    media = os.path.normpath(_txt(media, 2000)) if media else ""
    subs = os.path.normpath(_txt(subs, 2000)) if subs else ""
    if not media or not _is_allowed(media) or not os.path.isfile(media):
        return {"ok": False, "text": "Vidéo introuvable."}
    segs = IA.read_subs(subs) if subs and _is_allowed(subs) and os.path.isfile(subs) else []
    inf = TL.vinfo(media)
    peaks = []
    try:
        import numpy as np
        p = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", media, "-vn", "-ac", "1", "-ar", "4000", "-f", "s16le", "-"],
                           capture_output=True, creationflags=O.NO_WINDOW, timeout=600)
        a = np.abs(np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32))
        step = 80                                     # 50 valeurs par seconde
        n = a.size // step
        if n:
            v = a[:n * step].reshape(n, step).max(axis=1)
            v = v / (np.percentile(v, 99.5) or 1)
            peaks = [int(x) for x in np.clip(v * 100, 0, 100)]
    except Exception as e:
        log_error(f"forme d'onde: {e}")
    return {"ok": True, "url": MEDIA.url(media), "media": media, "subs": subs, "name": os.path.basename(media),
            "segs": segs, "dur": inf["dur"], "video": inf["has_video"], "peaks": peaks, "pps": 50}


def editor_save(media, subs, segs, fmt):
    media = os.path.normpath(_txt(media, 2000))
    if not _is_allowed(media):
        return {"ok": False, "text": "Vidéo introuvable."}
    clean = []
    for s in list(segs or [])[:20000]:
        try:
            a, b = int(s["start"]), int(s["end"])
            t = str(s.get("text", ""))[:2000].strip()
        except Exception:
            continue
        if t and b > a >= 0:
            clean.append({"start": a, "end": b, "text": t})
    clean.sort(key=lambda s: s["start"])
    ext = ".vtt" if fmt == "vtt" else ".srt"
    subs = os.path.normpath(_txt(subs, 2000)) if subs else ""
    if subs and _is_allowed(subs) and subs.lower().endswith(ext):
        out = subs
    else:
        out = os.path.splitext(media)[0] + ext
    (IA.write_vtt if ext == ".vtt" else IA.write_srt)(out, clean)
    _allow(out)
    return {"ok": True, "path": out, "name": os.path.basename(out), "count": len(clean)}


# ---- Clips TikTok : bibliothèque et calendrier
_CLIP_KEYS = ("id", "path", "source", "t0", "t1", "dur", "title", "desc", "tags", "score", "part", "parts", "group", "created", "date",
              "posted", "posted_at", "note")


def _clip_view(c):
    _allow(c["path"])
    return {**{k: c.get(k) for k in _CLIP_KEYS}, "thumb": CL.thumb_data(c), "url": MEDIA.url(c["path"]) if MEDIA else "",
            "caption": CL.caption(c), "name": os.path.basename(c["path"]), "source_name": os.path.basename(c.get("source") or "")}


def clips_list():
    d = CL.library()
    return {"clips": [_clip_view(c) for c in d["clips"]], "plan": d.get("plan") or {}, "today": time.strftime("%Y-%m-%d")}


def clips_update(cid, fields):
    c = CL.update(_txt(cid, 40), fields if isinstance(fields, dict) else {})
    return _clip_view(c) if c else None


def clips_remove(cid, delete_file=False):
    return CL.remove(_txt(cid, 40), bool(delete_file))


def clips_plan(start, every=1, per_day=1, hour="18:00", replan=False, order="smart"):
    try:
        n = CL.plan(_txt(start, 10), int(every or 1), int(per_day or 1), _txt(hour, 5), bool(replan), "smart" if order != "chrono" else "chrono")
    except (TypeError, ValueError):
        n = 0
    return {"count": n, **clips_list()}


def clips_clear_plan():
    CL.clear_plan()
    return clips_list()


def clips_copy(cid):
    c = next((x for x in CL.library()["clips"] if x["id"] == _txt(cid, 40)), None)
    return clipboard_set(CL.caption(c)) if c else False


def text_start(mode, text, opts=None):
    return TX.JOB.start(_txt(mode, 20), text if isinstance(text, str) else "", opts if isinstance(opts, dict) else {})


def text_state():
    return TX.JOB.snapshot()


def text_mailto(subject, body):
    import urllib.parse
    q = urllib.parse.urlencode({"subject": _txt(subject, 300), "body": _txt(body, 6000)}, quote_via=urllib.parse.quote)
    webbrowser.open("mailto:?" + q)
    return True


def text_langs():
    return TX.LANGS


def text_cancel():
    TX.JOB.cancel = True
    return True


def text_copy(text):
    return clipboard_set(text if isinstance(text, str) else "")


def clips_reveal(cid):
    c = next((x for x in CL.library()["clips"] if x["id"] == _txt(cid, 40)), None)
    if c and os.path.isfile(c["path"]):
        reveal_in_folder(c["path"])
        return True
    return False


def clips_export():
    d = CL.library()
    if not d["clips"]:
        return ""
    last = max(d["clips"], key=lambda c: c.get("created", ""))
    out = os.path.join(os.path.dirname(last["path"]), "Calendrier des clips.csv")
    CL.export_csv(out)
    _allow(out)
    reveal_in_folder(out)
    return out


def reveal(path):
    p = os.path.normpath(_txt(path, 2000))
    if _is_allowed(p) and os.path.exists(p):
        reveal_in_folder(p)
        return True
    return False


# ---- serveur local pour lire les vidéos dans l'éditeur (127.0.0.1, adresse secrète, fichiers choisis seulement)
class MediaServer:
    def __init__(self):
        import secrets
        import http.server
        self.token = secrets.token_urlsafe(24)
        self.files = {}
        srv = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                parts = self.path.split("?")[0].split("/")
                if len(parts) != 3 or parts[1] != srv.token or parts[2] not in srv.files:
                    self.send_error(404)
                    return
                path = srv.files[parts[2]]
                size = os.path.getsize(path)
                start, end = 0, size - 1
                rng = self.headers.get("Range")
                m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
                if m:
                    if m.group(1):
                        start = int(m.group(1))
                        end = int(m.group(2)) if m.group(2) else size - 1
                    elif m.group(2):
                        start = max(0, size - int(m.group(2)))
                    end = min(end, size - 1)
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                else:
                    self.send_response(200)
                ext = os.path.splitext(path)[1].lower()
                ctype = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
                         ".mkv": "video/x-matroska", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav",
                         ".ogg": "audio/ogg", ".flac": "audio/flac", ".opus": "audio/ogg"}.get(ext, "application/octet-stream")
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(end - start + 1))
                self.end_headers()
                try:
                    with open(path, "rb") as f:
                        f.seek(start)
                        left = end - start + 1
                        while left > 0:
                            chunk = f.read(min(1024 * 1024, left))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            left -= len(chunk)
                except (ConnectionError, OSError):
                    pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, path):
        import hashlib
        k = hashlib.sha1(path.encode("utf-8")).hexdigest()[:16]
        self.files[k] = path
        return f"http://127.0.0.1:{self.port}/{self.token}/{k}"


MEDIA = None


# ---- capture d'écran, pipette
def _cap_view(img, maxside=2400):
    v = img.copy()
    v.thumbnail((maxside, maxside), Image.LANCZOS)
    return {"src": _jpeg(v, 92), "w": img.width, "h": img.height}


def screen_capture():
    try:
        return _cap_view(PT.grab_screen(WINDOW))
    except Exception as e:
        return {"error": str(e)}


def capture_load():
    got = _dialog_open(False, (f"Images ({_pattern(TL.EXT['image'])})",))
    if not got:
        return None
    PT.CAPTURE["img"] = TL._open_img(got[0]).convert("RGB")
    return _cap_view(PT.CAPTURE["img"])


def capture_sensitive():
    img = PT.CAPTURE.get("img")
    if img is None:
        return []
    try:
        return PT.sensitive_boxes(img)
    except Exception as e:
        return {"error": str(e)}


def color_at(x, y):
    img = PT.CAPTURE.get("img")
    if img is None:
        return None
    x, y = int(max(0, min(img.width - 1, float(x)))), int(max(0, min(img.height - 1, float(y))))
    return PT.color_info(img.getpixel((x, y)))


def capture_save(ops, copy=False):
    """ops : rectangles à flouter / encadrer, flèches, textes, recadrage — appliqués sur l'image en pleine résolution."""
    from PIL import ImageDraw, ImageFont
    img = PT.CAPTURE.get("img")
    if img is None:
        return {"ok": False}
    im = img.copy()
    d = ImageDraw.Draw(im)
    crop = None
    for o in list(ops or [])[:500]:
        try:
            k = o.get("k")
            x, y, w, h = [int(float(o.get(c, 0))) for c in ("x", "y", "w", "h")]
            if w < 0:
                x, w = x + w, -w
            if h < 0:
                y, h = y + h, -h
            col = o.get("c") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(o.get("c", ""))) else "#ff3b5c"
            if k == "blur" and w > 2 and h > 2:
                reg = im.crop((x, y, x + w, y + h))
                f = max(6, min(w, h) // 6)
                reg = reg.resize((max(1, w // f), max(1, h // f)), Image.BILINEAR).resize((w, h), Image.NEAREST)
                im.paste(reg, (x, y))
            elif k == "box":
                d.rounded_rectangle((x, y, x + w, y + h), radius=6, outline=col, width=max(3, im.width // 500))
            elif k == "arrow":
                import math as _m
                x2, y2 = x + w, y + h
                lw = max(4, im.width // 420)
                d.line((x, y, x2, y2), fill=col, width=lw)
                a = _m.atan2(y2 - y, x2 - x)
                L = lw * 5
                d.polygon([(x2, y2), (x2 - L * _m.cos(a - 0.45), y2 - L * _m.sin(a - 0.45)), (x2 - L * _m.cos(a + 0.45), y2 - L * _m.sin(a + 0.45))], fill=col)
            elif k == "text":
                size = max(14, int(float(o.get("s", 32))))
                font = None
                for n in ("arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf"):
                    try:
                        font = ImageFont.truetype(n, size)
                        break
                    except Exception:
                        continue
                font = font or ImageFont.load_default(size=size)
                t = str(o.get("t", ""))[:300]
                d.text((x + 2, y + 2), t, font=font, fill="#000000")
                d.text((x, y), t, font=font, fill=col)
            elif k == "crop" and w > 8 and h > 8:
                crop = (x, y, x + w, y + h)
        except Exception as e:
            log_error(f"capture op: {e}")
    if crop:
        im = im.crop(crop)
    folder = os.path.join(os.path.expanduser("~"), "Pictures", "Moby")
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, time.strftime("Capture %Y-%m-%d %H.%M.%S.png"))
    im.save(out)
    _allow(out)
    copied = False
    if copy and IS_WIN:
        try:
            ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
                  f"$i=[System.Drawing.Image]::FromFile('{out.replace(chr(39), chr(39) * 2)}');"
                  "[System.Windows.Forms.Clipboard]::SetImage($i);$i.Dispose()")
            subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], creationflags=O.NO_WINDOW, timeout=20)
            copied = True
        except Exception as e:
            log_error(f"presse-papiers image: {e}")
    elif copy and IS_MAC:
        try:
            subprocess.run(["osascript", "-e", f'set the clipboard to (read (POSIX file "{out}") as «class PNGf»)'], timeout=20)
            copied = True
        except Exception:
            pass
    return {"ok": True, "path": out, "name": os.path.basename(out), "copied": copied}


# ---- enregistrement de l'écran
def rec_mics():
    return PT.RECORDER.mics()


def rec_start(fps=30, mic="", hide=True):
    mics = PT.RECORDER.mics()
    mic = mic if mic in mics else ""
    try:
        ok = PT.RECORDER.start(int(fps) if str(fps) in ("15", "30", "60") else 30, mic)
    except Exception as e:
        return {"ok": False, "text": str(e)}
    if ok and hide and WINDOW:
        threading.Timer(0.6, WINDOW.minimize).start()
    return {"ok": ok}


def rec_stop():
    out = PT.RECORDER.stop()
    if out and os.path.exists(out):
        _allow(out)
        return {"ok": True, "path": out, "name": os.path.basename(out)}
    return {"ok": False, "text": PT.RECORDER.error or "Aucun fichier enregistré."}


# ---- dossiers surveillés et fin des tâches
def watch_list():
    out = []
    for w in CORE.watcher.items():
        t = TL.TOOLS.get(w["tool"])
        out.append({"folder": w["folder"], "tool": w["tool"], "name": t["name"] if t else w["tool"],
                    "family": t["family"] if t else "utils", "exists": os.path.isdir(w["folder"])})
    return out


def watch_add(tid, opts):
    t = _tool(tid)
    if t["kind"] != "files" or not t["per_file"]:
        return {"ok": False, "text": "Cet outil ne peut pas surveiller un dossier."}
    d = _dialog_folder()
    if not d:
        return {"ok": False, "text": ""}
    o = _tool_opts(t, opts)
    o.pop("_dir", None)
    CORE.watcher.add(d, t["id"], {k: v for k, v in o.items() if not isinstance(v, bytes)})
    return {"ok": True, "folder": d}


def watch_remove(i):
    CORE.watcher.remove(int(i))
    return True


def after_set(mode):
    CORE.after.mode = mode if mode in ("none", "sleep", "shutdown") else "none"
    CORE.after.count = -1
    return CORE.after.state()



def compare_view(jid, index=0):
    """Avant / après d'un résultat d'image, pour le curseur de comparaison."""
    j = CORE.tools.get(_txt(jid, 40))
    try:
        i = int(index)
        src, out = j.files[i], j.outputs[i]
    except Exception:
        return None
    if TL.kind_of(src) != "image" or TL.kind_of(out) != "image" or not os.path.isfile(out):
        return None

    def view(p, alpha):
        im = TL._open_img(p)
        im.thumbnail((1500, 1500), Image.LANCZOS)
        if alpha and im.mode in ("RGBA", "LA", "P"):
            buf = io.BytesIO()
            im.convert("RGBA").save(buf, "PNG", compress_level=3)
            return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        return _jpeg(im.convert("RGB"), 90)
    try:
        return {"before": view(src, False), "after": view(out, True), "name": os.path.basename(out),
                "sizes": [TL.size_txt(src), TL.size_txt(out)]}
    except Exception as e:
        log_error(f"comparaison: {e}")
        return None



# --------------------------------------------------------------------------
# QR codes, mixage, dictée, voix, emplacement des modèles
# --------------------------------------------------------------------------
def wifi_here(name=""):
    return QR.wifi_here(_txt(name, 100) if name else "")


def mix_roles(paths):
    t = _tool("mixage")
    return SON.mix_inspect_roles(_paths_ok(t, paths))


def dictee_state():
    return {**DIC.DICTATION.state(), "mics": DIC.mics() if DIC.supported() else []}


def dictee_set(values):
    DIC.DICTATION.set(values if isinstance(values, dict) else {})
    return dictee_state()


# ---- Studio
def _stu_state(s):
    d = s.state()
    v = d["done"]
    d["urls"] = {k: MEDIA.url(p) + f"?v={v}" for k, p in d["files"].items() if os.path.isfile(p)} if MEDIA else {}
    d.pop("files", None)
    if d.get("export"):
        for p in d["export"].get("paths", []):
            _allow(p)
    return d


def studio_pick():
    t = _tool("mixage")
    exts = [e for a in t["accept"] for e in TL.EXT.get(a, ())]
    return _paths_ok(t, _dialog_open(True, (f"Audio et vidéo ({_pattern(exts)})", "Tous les fichiers (*.*)")))


def studio_pick_dir():
    t = _tool("mixage")
    d = _dialog_folder()
    if not d:
        return None
    return _paths_ok(t, walk_files(d, keep=lambda p: TL.kind_of(p) in t["accept"], limit=200))


def studio_open(paths, roles=None, video=None, mode=""):
    t = _tool("mixage")
    files = _paths_ok(t, paths if isinstance(paths, list) else [])
    if not files:
        return {"error": "Ajoute au moins un fichier audio."}
    if len(files) > 64:
        return {"error": "64 pistes au plus dans le Studio."}
    r = {}
    if isinstance(roles, dict):
        ok = {k for k, _ in SON.ROLES}
        r = {p: v for p, v in roles.items() if p in files and v in ok}
    auto = SON.mix_inspect_roles(files)
    v = os.path.normpath(_txt(video, 2000)) if video else None
    if v and not (_is_allowed(v) and os.path.isfile(v)):
        v = None
    s = STU.open_session(files, {**auto, **r}, v, "mix" if mode == "mix" else "")
    return {**_stu_state(s), "fields": STU.fields(s.kind)}


def studio_ref_pick(sid):
    """Choisir un morceau de référence et le préparer au même volume que le rendu."""
    s = STU.get(_txt(sid, 20))
    if not s:
        return None
    exts = [e for e in TL.EXT.get("audio", ())] + [e for e in TL.EXT.get("video", ())]
    p = _dialog_open(False, (f"Audio et vidéo ({_pattern(exts)})", "Tous les fichiers (*.*)"))
    if not p:
        return None
    try:
        r = s.set_reference(p[0])
    except Exception as e:
        log_error(f"Studio, référence : {e}")
        return {"error": "Ce morceau n'a pas pu être lu."}
    return {"name": r["name"], "db": r["db"], "url": MEDIA.url(r["path"]) if MEDIA else ""}


def studio_reset(sid):
    """Recommencer à zéro : on oublie les réglages, les zones et les découpes, et on rouvre les mêmes fichiers comme la première fois."""
    s = STU.get(_txt(sid, 20))
    if not s:
        return None
    files, video, kind = list(s.files), s.video, s.kind
    pid = s.pid
    STU.close_all()
    STU.forget_project(pid)
    return studio_open(files, None, video, "mix" if kind == "mix" and len(files) == 1 else "")


def studio_forget(pid):
    return STU.forget_project(_txt(pid, 60))


def rec_delete(path):
    """Supprime une prise faite dans Moby : prise de voix (Musique/Moby) ou enregistrement d'écran (Vidéos/Moby). Rien d'autre."""
    p = os.path.normpath(_txt(path, 2000))
    home = os.path.expanduser("~")
    ok = {os.path.normpath(os.path.join(home, "Music", "Moby")): r"Prise de voix [\d\- .]+\.wav",
          os.path.normpath(os.path.join(home, "Videos" if IS_WIN else "Movies", "Moby")): r"Écran [\d\- .]+\.mp4"}
    rx = ok.get(os.path.dirname(p))
    if not rx or not re.fullmatch(rx, os.path.basename(p)):
        return False
    try:
        os.remove(p)
        return True
    except OSError as e:
        log_error(f"suppression de la prise : {e}")
        return False


def sd_reset(sid):
    s = SD.get(_txt(sid, 20))
    if s:
        s.reset()
        return _sd_state(s)
    return None


def studio_state(sid):
    s = STU.get(_txt(sid, 20))
    return _stu_state(s) if s else None


def studio_set(sid, values):
    s = STU.get(_txt(sid, 20))
    return s.set(values if isinstance(values, dict) else {}) if s else None


def studio_peaks(sid, t0, t1, n):
    s = STU.get(_txt(sid, 20))
    try:
        return s.peaks_at(float(t0), float(t1), int(n)) if s else []
    except Exception as e:
        log_error(f"Studio, forme d'onde : {e}")
        return []


def studio_split(sid, name):
    s = STU.get(_txt(sid, 20))
    return s.split(_txt(name, 300)) if s else {"ok": False}


def studio_seek(sid, start):
    s = STU.get(_txt(sid, 20))
    if s:
        s.seek(float(start))
    return True


def studio_export(sid, extras=None):
    s = STU.get(_txt(sid, 20))
    if s:
        s.start_export([_txt(x, 20) for x in (extras or [])][:8] if isinstance(extras, list) else [])
    return True


def studio_close():
    STU.close_all()
    return True


# ---- sound design d'une vidéo
SD_MODELS = ("clip", "sfx3")


def _sd_state(s):
    d = s.state()
    if MEDIA:
        d["video_url"] = MEDIA.url(s.video)
        if s.result:
            d["preview_url"] = MEDIA.url(s.result["preview"]) + f"?v={s.gen}"
    for p in d.get("saved") or []:
        _allow(p)
    return d


def sd_models():
    return [{"key": k, "label": IA.ASSETS[k]["label"], "size": IA.ASSETS[k]["size"], "ok": IA.asset_ok(k)} for k in SD_MODELS]


def sd_pick():
    p = _dialog_open(False, (f"Vidéos ({_pattern(VIDEO_EXT)})", "Tous les fichiers (*.*)"))
    return p[0] if p else None


def sd_open(path):
    p = os.path.normpath(_txt(path, 2000))
    if not _is_allowed(p) or not os.path.isfile(p):
        return {"error": "Vidéo introuvable."}
    if os.path.splitext(p)[1].lower() not in VIDEO_EXT:
        return {"error": "Choisis une vidéo."}
    if not IA.asset_ok("clip"):
        return {"need": [m for m in sd_models() if not m["ok"]]}
    return _sd_state(SD.open_session(p))


def sd_state(sid):
    s = SD.get(_txt(sid, 20))
    return _sd_state(s) if s else None


def sd_set(sid, plan):
    s = SD.get(_txt(sid, 20))
    if s:
        s.set_plan(plan)
        return _sd_state(s)
    return None


def sd_start(sid):
    s = SD.get(_txt(sid, 20))
    if not s:
        return None
    if not IA.asset_ok("sfx3"):
        return {"need": [m for m in sd_models() if not m["ok"]]}
    s.start()
    return _sd_state(s)


def sd_stop(sid):
    s = SD.get(_txt(sid, 20))
    if s:
        s.stop()
    return True


def sd_save(sid, video=True, stems=True):
    s = SD.get(_txt(sid, 20))
    if not s:
        return None
    try:
        r = s.save(bool(video), bool(stems))
    except Exception as e:
        log_error(f"Sound design, enregistrement : {e}")
        return {"error": str(e) if isinstance(e, SON.ToolError) else "Enregistrement impossible."}
    for p in r["paths"]:
        _allow(p)
    return {"paths": r["paths"]}


def sd_studio(sid):
    s = SD.get(_txt(sid, 20))
    if not s:
        return None
    try:
        items = s.studio_files()
    except Exception as e:
        log_error(f"Sound design, Studio : {e}")
        return {"error": str(e) if isinstance(e, SON.ToolError) else "Les pistes n'ont pas pu être enregistrées."}
    for p, _ in items:
        _allow(p)
    _allow(s.video)
    return {"files": [p for p, _ in items], "roles": {p: r for p, r in items}, "video": s.video}


def sd_vocab():
    return SD.vocabulary()


def sd_close():
    SD.close_all()
    return True


def studio_recent():
    out = STU.recent_projects()
    for p in out:
        for f in p["files"]:
            _allow(f)
    return out


def studio_presets():
    return STU.presets()


def studio_preset_save(name, values):
    return STU.preset_save(_txt(name, 80), values if isinstance(values, dict) else {})


def studio_preset_delete(pid):
    STU.preset_delete(_txt(pid, 60))
    return True


def studio_preset_export(pid):
    d = _dialog_folder()
    if not d:
        return None
    pid = _txt(pid, 60)
    name = next((p["name"] for p in STU.presets() if p["id"] == pid), pid)
    out = os.path.join(d, re.sub(r'[\\/:*?"<>|]+', " ", name).strip() + " (réglage Moby Studio).json")
    STU.preset_export(pid, out)
    _allow(out)
    return out


def studio_preset_import():
    p = _dialog_open(False, ("Réglage du Studio (*.json)",))
    if not p:
        return None
    try:
        return {"id": STU.preset_import(p[0])}
    except Exception as e:
        return {"error": str(e) if isinstance(e, SON.ToolError) else "Ce fichier n'est pas un réglage du Studio."}


def voice_list():
    return [{**v, "url": MEDIA.url(VX.preview_path(v["id"])) if MEDIA else ""} for v in VX.voices()]


def voice_rename(vid, name):
    return VX.rename_voice(_txt(vid, 30), _txt(name, 60))


def voice_delete(vid):
    return VX.delete_voice(_txt(vid, 30))


def voice_takes(jid):
    """Les trois propositions d'une nouvelle voix, à écouter."""
    j = CORE.tools.get(_txt(jid, 40))
    t = (j.report.get("takes") if j else None) or {}
    return {"urls": [MEDIA.url(p) for p in t.get("paths", []) if os.path.isfile(p)], "desc": t.get("desc", "")}


def voice_keep(jid, i, name):
    j = CORE.tools.get(_txt(jid, 40))
    t = (j.report.get("takes") if j else None) or {}
    try:
        p = t["paths"][int(i)]
    except Exception:
        return ""
    if not os.path.isfile(p):
        return ""
    if t.get("refs"):                                 # voix avec accent : on garde la version dans sa langue, qui porte l'accent
        r = t["refs"][int(i)]
        return VX.save_voice(r, _txt(name, 60), "design", t["desc"], t["ref_text"], preview=p, accent=t.get("accent", ""),
                             force=t.get("accent_force", "fort")) if os.path.isfile(r) else ""
    return VX.save_voice(p, _txt(name, 60), "design", t["desc"], t["text"], accent=t.get("accent", ""), force=t.get("accent_force", "fort"))


def voice_speech(jid):
    """Résultat d'une voix off : le fichier entier et chaque réplique, pour réécouter et refaire."""
    j = CORE.tools.get(_txt(jid, 40))
    s = (j.report.get("speech") if j else None) or None
    if not s or not os.path.isfile(s["path"]):
        return None
    _allow(s["path"])
    v = int(os.path.getmtime(s["path"]) * 1000)
    parts = []
    for i, p in enumerate(s["parts"]):
        f = VX.part_path(s["project"], i)
        parts.append({**p, "url": MEDIA.url(f) + f"?v={v}" if f else ""})
    return {"project": s["project"], "name": os.path.basename(s["path"]), "path": s["path"], "url": MEDIA.url(s["path"]) + f"?v={v}", "parts": parts}


class VoiceRec:
    """Prise de voix depuis Moby (clonage, voix → voix)."""

    def __init__(self):
        self.mic = None
        self.t0 = 0.0

    def start(self, name):
        self.stop()
        m = DIC.Mic(48000)
        m.start(name)
        self.mic, self.t0 = m, time.time()

    def stop(self):
        m, self.mic = self.mic, None
        return m.stop() if m else None


VOICE_REC = VoiceRec()


def voice_mics():
    return DIC.mics()


def voice_rec(action, mic=""):
    """start, level, cancel ou stop (renvoie alors le fichier enregistré)."""
    if action == "start":
        try:
            VOICE_REC.start(_txt(mic, 200) if mic else "")
            return {"ok": True}
        except Exception as e:
            log_error(f"micro: {e}")
            return {"ok": False, "text": "Micro introuvable, ou bloqué par Windows (Paramètres → Confidentialité → Microphone)."}
    if action == "level":
        m = VOICE_REC.mic
        return {"level": min(1.0, (m.level * 7) ** 0.7) if m else 0, "secs": round(time.time() - VOICE_REC.t0, 1) if m else 0, "on": bool(m)}
    x = VOICE_REC.stop()
    if action != "stop" or x is None or not len(x):
        return {"ok": False, "text": "Rien n'a été enregistré."}
    folder = os.path.join(os.path.expanduser("~"), "Music", "Moby")
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, time.strftime("Prise de voix %Y-%m-%d %H.%M.%S.wav"))
    with open(out, "wb") as f:
        f.write(DIC.wav_bytes(x, 48000))
    _allow(out)
    return {"ok": True, "path": out, "name": os.path.basename(out), "secs": round(len(x) / 48000, 1), "url": MEDIA.url(out) if MEDIA else ""}


def models_place(action="state"):
    """Dossier des gros modèles : le voir, le changer de disque, revenir au dossier d'origine, annuler."""
    m = O.MOVER
    text = ""
    if action == "cancel":
        m.cancel = True
    elif action in ("choose", "reset"):
        if CORE.tools and any(j.state in ("running", "paused") for j in CORE.tools.jobs) or CORE.up.running or CORE.installer.running or IA.INSTALLER.current:
            text = "Attends la fin des tâches en cours avant de déplacer les modèles."
        else:
            d = DEP_DIR if action == "reset" else _dialog_folder()
            if d:
                VX.ENGINE.stop()
                DIC.free()
                text = m.start(d)
    return {**m.state(), "size": human_size(m.size()) if action == "state" else "", "text": text}


# --------------------------------------------------------------------------
# Recettes (outils enchaînés)
# --------------------------------------------------------------------------
def recipe_list():
    return {"recipes": [{"id": k, "name": r["name"], "keep": r.get("keep", False),
                         "steps": [{"tid": s["tid"], "opts": s["opts"]} for s in r["steps"] if s["tid"] in TL.TOOLS]}
                        for k, r in TL.RECIPES.items()],
            "tools": TL.recipe_tools()}


def recipe_save(rec):
    r = TL.save_recipe(rec)
    if r.get("ok"):
        r["specs"] = TL.public_specs()
    return r


def tool_spec(tid):
    """Description à jour d'un outil (ex. : le menu « Style » du mastering après « Apprendre un son »)."""
    return next((t for t in TL.public_specs() if t["id"] == tid), None)


def recipe_delete(rid):
    TL.delete_recipe(_txt(rid, 20))
    return {"specs": TL.public_specs()}


API = [boot, state, js_error, tool_spec, upscale_probe, file_info, tool_remember, convert_remember, preset_list, preset_save, preset_delete, upscale_use_preset,
       vault_status, vault_create, vault_unlock, vault_lock, vault_list, vault_get, vault_save, vault_delete, vault_change, vault_generate, vault_strength, vault_copy, vault_pick_import, vault_import,
       task_action, download_add, download_analyze, download_clear, clipboard_paste, clipboard_copy,
       open_download_dir, search, open_list, thumbs, search_download, open_web, history_list, history_action,
       history_clear, convert_pick, convert_pick_dir, convert_add_paths, convert_remove, convert_clear, convert_start, convert_choose_dir,
       convert_reset_dir, convert_open, upscale_videos, upscale_pick, upscale_model_info, upscale_settings,
       upscale_preview, upscale_start, upscale_result, preview_meta, preview_view, fx_text, library_state,
       library_install, library_download, library_delete, library_remove_engine, library_engine_size,
       settings_get, settings_set, settings_choose_dir, updates_check, updates_rollback, updates_log,
       open_dependencies, app_update_check, app_update_install, app_update_restart, tool_pick, tool_pick_dir, tool_pick_field,
       tool_filter, tool_inspect, tool_preview, tool_start, tool_job, tool_output, tasks_clear, set_theme,
       ia_state, ia_install, ia_remove, tool_needs, image_view, erase_start, tool_output_path, editor_open, editor_save,
       reveal, screen_capture, capture_load, capture_sensitive, color_at, capture_save, rec_mics, rec_start, rec_stop,
       watch_list, watch_add, watch_remove, after_set, compare_view,
       recipe_list, recipe_save, recipe_delete, wifi_here, mix_roles, dictee_state, dictee_set, voice_list, voice_rename, voice_delete,
       voice_takes, voice_keep, voice_speech, voice_mics, voice_rec, models_place,
       studio_pick, studio_pick_dir, studio_open, studio_state, studio_peaks, studio_split, studio_recent, studio_set, studio_seek, studio_export, studio_close,
       studio_presets, studio_preset_save, studio_preset_delete, studio_preset_export, studio_preset_import,
       sd_models, sd_pick, sd_open, sd_state, sd_set, sd_start, sd_stop, sd_save, sd_studio, sd_vocab, sd_close, sd_reset,
       studio_reset, studio_forget, rec_delete, studio_ref_pick,
       clips_list, clips_update, clips_remove, clips_plan, clips_clear_plan, clips_copy, clips_reveal, clips_export,
       text_start, text_state, text_cancel, text_copy, text_langs, text_mailto]


# --------------------------------------------------------------------------
# Page : un seul document HTML, styles, script, police et logo embarqués
# --------------------------------------------------------------------------
def build_html():
    def read(name, mode="r"):
        with open(os.path.join(UI_DIR, name), mode + ("" if mode == "rb" else ""),
                  **({} if mode == "rb" else {"encoding": "utf-8"})) as f:
            return f.read()
    html = read("index.html")
    css = read("style.css")
    js = read("app.js")
    try:
        font = base64.b64encode(read("inter.woff2", "rb")).decode()
        css = (f"@font-face{{font-family:'Inter';src:url(data:font/woff2;base64,{font}) format('woff2');"
               f"font-weight:100 900;font-style:normal;font-display:block}}\n") + css
    except Exception:
        pass
    try:
        logo = read("logo_paths.json")
        json.loads(logo)
    except Exception:
        logo = "{}"
    js = js.replace("/*LOGO*/{}", logo)
    port = MEDIA.port if MEDIA else 0
    html = html.replace("media-src 'none'", f"media-src http://127.0.0.1:{port}" if port else "media-src 'none'")
    if IS_MAC:
        # Sur Mac, pywebview renvoie chaque réponse du moteur à la page par un eval() (window.evaluate_js) : WebKit le bloque
        # si la page l'interdit, la page n'a alors jamais de réponse et reste blanche. Windows (WebView2) n'est pas concerné.
        html = html.replace("script-src 'unsafe-inline'", "script-src 'unsafe-inline' 'unsafe-eval'")
    return html.replace("/*STYLE*/", css).replace("/*SCRIPT*/", js)


def _on_drop(e):
    try:
        files = (e.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        paths = [os.path.normpath(p) for p in paths if os.path.isfile(p)]
        for p in paths:
            _allow(p)
        if paths:
            CORE.drop = {"seq": CORE.drop["seq"] + 1, "paths": paths}
    except Exception as ex:
        log_error(f"dépôt: {ex}")


def _on_loaded():
    try:
        from webview.dom import DOMEventHandler
        WINDOW.dom.document.events.dragenter += DOMEventHandler(lambda e: None, True, True)
        WINDOW.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True)
        WINDOW.dom.document.events.drop += DOMEventHandler(_on_drop, True, True)
    except Exception as e:
        log_error(f"glisser-déposer: {e}")


def _on_closing():
    try:
        CORE.shutdown()
    except Exception as e:
        log_error(f"fermeture: {e}")
    return True


INSTANCE_PATH = os.path.join(DEP_DIR, "instance.json")


def _other_instance():
    """Moby est-il déjà ouvert ? Si oui, on lui demande de se montrer et on s'arrête là."""
    import socket
    d = read_json(INSTANCE_PATH, {})
    if not d.get("port"):
        return False
    try:
        with socket.create_connection(("127.0.0.1", int(d["port"])), timeout=1.5) as c:
            c.sendall((d.get("token", "") + "\n").encode())
            return c.recv(16).startswith(b"ok")
    except OSError:
        return False


def _instance_server():
    import socket
    import secrets
    token = secrets.token_hex(16)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    write_json(INSTANCE_PATH, {"port": srv.getsockname()[1], "token": token, "pid": os.getpid()})

    def loop():
        while True:
            try:
                c, _ = srv.accept()
                with c:
                    c.settimeout(2)
                    if c.recv(64).decode(errors="replace").strip() == token:
                        c.sendall(b"ok")
                        if WINDOW:
                            try:
                                WINDOW.restore()
                                WINDOW.show()
                                WINDOW.on_top = True
                                WINDOW.on_top = False
                            except Exception:
                                pass
            except Exception:
                time.sleep(0.2)
    threading.Thread(target=loop, daemon=True).start()


def main():
    global CORE, WINDOW
    if "--selftest" in sys.argv:
        return selftest()
    frozen = getattr(sys, "frozen", False)
    if frozen and IS_WIN and not O.IS_STORE and not is_installed_copy() and installed_exe():
        # un exe retéléchargé ou copié ailleurs : on ouvre la copie installée (elle se met à jour toute seule)
        subprocess.Popen([installed_exe()], close_fds=True, creationflags=0x00000008)
        return
    if _other_instance():
        return
    os.makedirs(DEP_DIR, exist_ok=True)
    _instance_server()
    if "--installer" in sys.argv:
        i = sys.argv.index("--installer")
        what = sys.argv[i + 1] if i + 1 < len(sys.argv) else "seedvr2"
        return O.install_cli(what if what in EngineInstaller.LABELS else "seedvr2")
    if "--diag-comfy" in sys.argv:
        return O.diag_comfy()
    import webview
    webview.settings["ALLOW_DOWNLOADS"] = False
    webview.settings["ALLOW_FILE_URLS"] = False
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    webview.settings["SHOW_DEFAULT_MENUS"] = False
    if IS_WIN:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Moby.App")
        except Exception:
            pass
    global MEDIA
    CORE = Core()
    MEDIA = MediaServer()
    WINDOW = webview.create_window(APP_NAME, html=build_html(), width=1320, height=860, min_size=(1040, 680),
                                   background_color="#f3f2f9", text_select=True)
    WINDOW.expose(*API)
    WINDOW.events.loaded += _on_loaded
    WINDOW.events.closing += _on_closing
    icon = os.path.join(RES_DIR, "moby.ico" if IS_WIN else "moby.png")
    webview.start(debug=False, private_mode=True, icon=icon if os.path.exists(icon) else None)


def selftest():
    """Vérifie, sans fenêtre, que l'appli et sa page se chargent sur ce système."""
    res = {"version": APP_VERSION, "systeme": PLAT, "donnees": DEP_DIR}
    try:
        html = build_html()
        res["page_ko"] = len(html) // 1024
        # ce que la page reçoit au démarrage doit passer en JSON (sinon la fenêtre reste vide)
        global CORE
        CORE = Core()
        res["boot_ko"] = len(json.dumps(boot())) // 1024
        res["state_ko"] = len(json.dumps(state())) // 1024
        out = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--page-dir=")), "")
        if out:
            os.makedirs(out, exist_ok=True)
            for name, data in (("page.html", html), ("boot.json", json.dumps(boot())), ("state.json", json.dumps(state())),
                               ("api.json", json.dumps([f.__name__ for f in API]))):
                with open(os.path.join(out, name), "w", encoding="utf-8") as f:
                    f.write(data)
        res["api"] = len(API)
        res["store"] = O.IS_STORE
        res["data"] = O.DATA_DIR
        import webview  # noqa: F401
        res["pywebview"] = True
        mods = {}
        for m in ("numpy", "pypdf", "cryptography", "pyzipper", "py7zr", "fontTools.ttLib", "fontTools.subset", "brotli",
                  "vtracer", "trimesh", "networkx", "lxml", "fast_simplification", "qrcode", "onnxruntime", "cv2", "zxingcpp", "mutagen", "psutil", "ctranslate2", "sentencepiece") + (("sounddevice",) if IS_WIN or IS_MAC else ()):
            try:
                __import__(m)
                mods[m] = True
            except Exception as e:
                mods[m] = str(e)[:80]
        if IS_WIN:
            try:
                __import__("winrt.windows.media.ocr")
                mods["winrt"] = True
            except Exception as e:
                mods["winrt"] = str(e)[:80]
        res["modules"] = mods
        import trimesh
        trimesh.creation.box().export(file_type="3mf")
        res["outils"] = len(TL.TOOLS)
        for f in ("voix_moteur.py", "voix_conversion.py"):
            if not os.path.isfile(os.path.join(VX.SCRIPTS, f)):
                raise RuntimeError(f"{f} manque dans l'appli")
        _, _, _, ok_qr, _, _ = QR.build({**{f["key"]: f["default"] for f in TL.TOOLS["qr"]["fields"]}, "text": "https://volyma.fr", "caption": "Essai"}, 400)
        import numpy as np
        t = np.arange(48000 * 4) / 48000
        y, _ = SON.master(np.stack([0.1 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1).astype(np.float32), 48000)
        res["qr"], res["mastering"] = ok_qr, round(SON.loudness(y, 48000)["I"], 1)
        if not ok_qr or abs(res["mastering"] + 14) > 0.5:
            raise RuntimeError("QR code ou mastering en défaut")
        if any(v is not True for v in mods.values()):
            raise RuntimeError("module manquant")
        res["ok"] = "/*SCRIPT*/" not in html and "/*STYLE*/" not in html
    except Exception as e:
        res.update(ok=False, erreur=str(e))
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    if sys.stdout:
        print(txt)
    try:
        os.makedirs(DEP_DIR, exist_ok=True)
        with open(os.path.join(DEP_DIR, "selftest.json"), "w", encoding="utf-8") as f:
            f.write(txt)
    except Exception:
        pass
    sys.exit(0 if res.get("ok") else 1)


if __name__ == "__main__":
    main()
