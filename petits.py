# -*- coding: utf-8 -*-
"""Petits outils de Moby : OCR, rangement auto, capture d'écran, pipette, enregistrement d'écran,
dossiers surveillés, et action à la fin des tâches (veille, arrêt)."""
import os
import re
import io
import time
import shutil
import asyncio
import threading
import subprocess

import outils as O
from outils import IS_WIN, IS_MAC, log_error, ffmpeg_exe
import tools as T
from tools import tool, F, ToolError

try:
    from PIL import Image, ImageGrab
except Exception:
    Image = ImageGrab = None


# ==========================================================================
# OCR (celui de Windows ou de macOS : rien à télécharger)
# ==========================================================================
def ocr_words(img, lang="fr"):
    """→ (texte, [(mot, x, y, w, h)])"""
    img = img.convert("RGBA")
    if max(img.size) > 9000:
        img.thumbnail((9000, 9000))
    if IS_WIN:
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
        from winrt.windows.storage.streams import DataWriter
        from winrt.windows.globalization import Language

        async def go():
            eng = None
            tag = {"fr": "fr-FR", "en": "en-US"}.get(lang, lang)
            try:
                eng = OcrEngine.try_create_from_language(Language(tag))
            except Exception:
                eng = None
            eng = eng or OcrEngine.try_create_from_user_profile_languages()
            if eng is None:
                raise ToolError("Aucune langue de reconnaissance installée dans Windows.")
            w = DataWriter()
            w.write_bytes(img.tobytes())
            sb = SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(), BitmapPixelFormat.RGBA8, img.width, img.height,
                                                        BitmapAlphaMode.PREMULTIPLIED)
            r = await eng.recognize_async(sb)
            lines, words = [], []
            for ln in r.lines:
                lines.append(ln.text)
                for wd in ln.words:
                    b = wd.bounding_rect
                    words.append((wd.text, b.x, b.y, b.width, b.height))
            return "\n".join(lines), words
        return asyncio.run(go())
    if IS_MAC:
        try:
            import Vision
            import Quartz
            from Foundation import NSData
        except Exception:
            raise ToolError("La reconnaissance de texte de macOS n'est pas disponible dans cette version.")
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "PNG")
        data = NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
        src = Quartz.CGImageSourceCreateWithData(data, None)
        cg = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(0)
        req.setRecognitionLanguages_(["fr-FR", "en-US"] if lang == "fr" else ["en-US", "fr-FR"])
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None)
        handler.performRequests_error_([req], None)
        lines, words = [], []
        for obs in req.results() or []:
            cand = obs.topCandidates_(1)[0]
            lines.append(str(cand.string()))
            bb = obs.boundingBox()
            x, y, w, h = bb.origin.x * img.width, (1 - bb.origin.y - bb.size.height) * img.height, bb.size.width * img.width, bb.size.height * img.height
            words.append((str(cand.string()), x, y, w, h))
        return "\n".join(lines), words
    raise ToolError("La reconnaissance de texte n'est pas disponible sur ce système.")


@tool("ocr", "Texte d'une image", "image", "Copie le texte d'une photo, d'une capture ou d'un document scanné (OCR).",
      accept=("image", "pdf"), button="Lire le texte",
      fields=[F("lang", "Langue du texte", "seg", "fr", options=[["fr", "Français"], ["en", "Anglais"]]),
              F("txt", "Créer aussi un fichier .txt", "toggle", False)],
      note="Utilise la reconnaissance de texte intégrée à Windows / macOS : rien à télécharger.")
def t_ocr(ctx, f, o):
    pages = []
    if T.kind_of(f) == "pdf":
        r = T._reader(f)
        for k, pg in enumerate(r.pages[:200]):
            for img in pg.images:
                try:
                    pages.append(img.image)
                except Exception:
                    pass
        if not pages:
            raise ToolError("Ce PDF ne contient pas d'image scannée (son texte est peut-être déjà sélectionnable).")
    else:
        pages = [T._open_img(f)]
    texts = []
    for k, im in enumerate(pages):
        ctx.step(100 * k / len(pages), f"Lecture… page {k + 1}/{len(pages)}" if len(pages) > 1 else "Lecture…")
        if min(im.size) < 900:
            im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
        texts.append(ocr_words(im, o["lang"])[0])
    text = "\n\n".join(t for t in texts if t.strip())
    if not text.strip():
        raise ToolError("Aucun texte trouvé.")
    if o["txt"]:
        out = ctx.out(f, "_texte", ".txt")
        open(out, "w", encoding="utf-8").write(text)
        ctx.add(out)
    ctx.job.report["text"] = (ctx.job.report.get("text", "") + ("\n\n" if ctx.job.report.get("text") else "") + text)[:200000]
    ctx.say(f"{len(text.split())} mots trouvés.")


# ==========================================================================
# Rangement automatique d'un dossier
# ==========================================================================
SORT_DIRS = {"image": "Images", "gif": "Images", "video": "Vidéos", "audio": "Musiques", "pdf": "Documents", "sub": "Sous-titres",
             "font": "Polices", "archive": "Archives", "3d": "3D"}
DOC_EXT = (".doc", ".docx", ".odt", ".rtf", ".txt", ".md", ".xls", ".xlsx", ".ods", ".csv", ".ppt", ".pptx", ".odp", ".epub")
APP_EXT = (".exe", ".msi", ".dmg", ".pkg", ".apk", ".appimage")
MOIS = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre"]


def _tidy_plan(folder, o):
    plan = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return plan
    for n in names:
        p = os.path.join(folder, n)
        if not os.path.isfile(p) or n.startswith(".") or n.lower() in ("desktop.ini", "thumbs.db") or n.endswith((".part", ".crdownload", ".tmp")):
            continue
        e = os.path.splitext(n)[1].lower()
        if o["mode"] == "type":
            k = T.kind_of(p)
            sub = SORT_DIRS.get(k) or ("Documents" if e in DOC_EXT else "Programmes" if e in APP_EXT else "Autres")
        elif o["mode"] == "date":
            t = time.localtime(os.path.getmtime(p))
            sub = os.path.join(str(t.tm_year), f"{t.tm_mon:02d} - {MOIS[t.tm_mon - 1]}")
        else:
            sub = (e[1:].upper() if e else "Sans extension")
        dst = os.path.join(folder, sub, n)
        k = 2
        while os.path.exists(dst):
            b, x = os.path.splitext(n)
            dst = os.path.join(folder, sub, f"{b} ({k}){x}")
            k += 1
        plan.append((p, dst))
    return plan


def p_tidy(files, o):
    if not files:
        return None
    plan = _tidy_plan(files[0], o)
    return {"head": ["Fichier", "Va dans"], "rows": [[os.path.basename(a), os.path.relpath(os.path.dirname(b), files[0])] for a, b in plan[:400]]}


@tool("tidy", "Rangement auto", "files", "Range un dossier en désordre (Téléchargements, Bureau…) par type, par date ou par extension.",
      kind="folder", per_file=False, preview=p_tidy, button="Ranger",
      fields=[F("mode", "Ranger par", "seg", "type", options=[["type", "Type (Images, Vidéos, Documents…)"], ["date", "Date (année / mois)"],
                                                              ["ext", "Extension (PDF, JPG…)"]])],
      note="Seuls les fichiers à la racine du dossier sont rangés ; les sous-dossiers ne bougent pas. Rien n'est supprimé.")
def t_tidy(ctx, files, o):
    plan = _tidy_plan(files[0], o)
    log = []
    for k, (a, b) in enumerate(plan):
        ctx.step(100 * k / max(1, len(plan)), "Rangement…")
        os.makedirs(os.path.dirname(b), exist_ok=True)
        try:
            shutil.move(a, b)
            log.append([os.path.basename(a), os.path.relpath(os.path.dirname(b), files[0])])
        except OSError as e:
            log.append([os.path.basename(a), f"non déplacé ({e.strerror})"])
    ctx.table("Rangés", ["Fichier", "Dossier"], log[:3000])
    ctx.say(f"{len(log)} fichier{'s' if len(log) > 1 else ''} rangé{'s' if len(log) > 1 else ''}.")
    ctx.add(files[0])


# ==========================================================================
# Capture d'écran et pipette
# ==========================================================================
CAPTURE = {"img": None}


def grab_screen(window=None):
    if ImageGrab is None:
        raise ToolError("Capture impossible sur ce système.")
    try:
        if window:
            window.minimize()
            time.sleep(0.45)
        img = ImageGrab.grab(all_screens=True)
    finally:
        if window:
            try:
                window.restore()
            except Exception:
                pass
    CAPTURE["img"] = img.convert("RGB")
    return CAPTURE["img"]


SENSITIVE = [re.compile(p, re.I) for p in (
    r"[\w.+-]+@[\w-]+\.[\w.-]+",                                  # e-mail
    r"(?:\+33|0)[1-9](?:[\s.-]?\d{2}){4}",                        # téléphone français
    r"\+?\d[\d\s.-]{8,}\d",                                       # autre téléphone
    r"FR\d{2}(?:\s?\w{4}){5,6}",                                  # IBAN
    r"\b(?:\d[ -]?){13,19}\b",                                    # carte bancaire
    r"\b(?:mot de passe|password|mdp)\b",
)]


def sensitive_boxes(img):
    """Repère e-mails, numéros de téléphone, IBAN, cartes… pour les flouter."""
    text, words = ocr_words(img)
    boxes = []
    seq = " ".join(w[0] for w in words)
    spans = []
    pos = 0
    for w in words:
        spans.append((pos, pos + len(w[0]), w))
        pos += len(w[0]) + 1
    for rx in SENSITIVE:
        for m in rx.finditer(seq):
            hit = [w for a, b, w in spans if a < m.end() and b > m.start()]
            if not hit:
                continue
            x0 = min(w[1] for w in hit)
            y0 = min(w[2] for w in hit)
            x1 = max(w[1] + w[3] for w in hit)
            y1 = max(w[2] + w[4] for w in hit)
            b = [int(x0 - 4), int(y0 - 4), int(x1 - x0 + 8), int(y1 - y0 + 8)]
            if b not in boxes:
                boxes.append(b)
    return boxes


def color_info(rgb):
    r, g, b = rgb[:3]
    import colorsys
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    k = 1 - max(r, g, b) / 255
    c, m, y = ((1 - r / 255 - k) / (1 - k), (1 - g / 255 - k) / (1 - k), (1 - b / 255 - k) / (1 - k)) if k < 1 else (0, 0, 0)
    return {"hex": f"#{r:02X}{g:02X}{b:02X}", "rgb": f"{r}, {g}, {b}", "hsl": f"{h * 360:.0f}°, {s * 100:.0f} %, {l * 100:.0f} %",
            "cmjn": f"{c * 100:.0f}, {m * 100:.0f}, {y * 100:.0f}, {k * 100:.0f}"}


# ==========================================================================
# Enregistrement de l'écran
# ==========================================================================
class Recorder:
    def __init__(self):
        self.proc = None
        self.out = ""
        self.t0 = 0.0
        self.error = ""

    def mics(self):
        ff = ffmpeg_exe()
        if not ff:
            return []
        try:
            if IS_WIN:
                r = subprocess.run([ff, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"], capture_output=True,
                                   text=True, encoding="utf-8", errors="replace", creationflags=O.NO_WINDOW, timeout=20)
                return re.findall(r'"([^"]+)"\s*\(audio\)', r.stderr)
            if IS_MAC:
                r = subprocess.run([ff, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""], capture_output=True,
                                   text=True, timeout=20)
                part = r.stderr.split("audio devices:")[-1]
                return re.findall(r"\[\d+\]\s+(.+)", part)
        except Exception as e:
            log_error(f"micros: {e}")
        return []

    def start(self, fps=30, mic="", folder=""):
        if self.proc and self.proc.poll() is None:
            return False
        ff = ffmpeg_exe()
        if not ff:
            raise ToolError("FFmpeg est absent.")
        folder = folder or os.path.join(os.path.expanduser("~"), "Videos" if IS_WIN else "Movies", "Moby")
        os.makedirs(folder, exist_ok=True)
        self.out = os.path.join(folder, time.strftime("Écran %Y-%m-%d %H.%M.%S.mp4"))
        enc = O.video_enc_args("h264", 1)
        if IS_WIN:
            cmd = [ff, "-y", "-hide_banner", "-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "1", "-i", "desktop"]
            if mic:
                cmd += ["-f", "dshow", "-i", f"audio={mic}"]
        elif IS_MAC:
            cmd = [ff, "-y", "-hide_banner", "-f", "avfoundation", "-framerate", str(fps), "-capture_cursor", "1",
                   "-i", f"Capture screen 0:{mic or 'none'}"]
        else:
            raise ToolError("Enregistrement non disponible sur ce système.")
        cmd += ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"] + enc + (["-c:a", "aac", "-b:a", "192k"] if mic else []) + \
               ["-movflags", "+faststart", self.out]
        self.error = ""
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                     creationflags=O.NO_WINDOW)
        self.t0 = time.time()
        threading.Thread(target=self._watch, daemon=True).start()
        return True

    def _watch(self):
        p = self.proc
        err = p.stderr.read().decode("utf-8", "replace") if p and p.stderr else ""
        p.wait()
        if p.returncode not in (0, 255) and not (os.path.exists(self.out) and os.path.getsize(self.out) > 0):
            self.error = (err.strip().splitlines() or ["erreur inconnue"])[-1][:300]

    def stop(self):
        p = self.proc
        if not p or p.poll() is not None:
            return self.out
        try:
            p.stdin.write(b"q")
            p.stdin.flush()
        except Exception:
            pass
        try:
            p.wait(timeout=15)
        except Exception:
            O.kill_tree(p)
        return self.out

    def state(self):
        on = bool(self.proc and self.proc.poll() is None)
        return {"on": on, "secs": int(time.time() - self.t0) if on else 0, "out": os.path.basename(self.out) if self.out else "",
                "error": self.error}


RECORDER = Recorder()


# ==========================================================================
# Dossiers surveillés
# ==========================================================================
class Watcher:
    """Chaque nouveau fichier qui arrive dans le dossier passe dans l'outil choisi (résultats dans « Moby »)."""

    def __init__(self, core):
        self.core = core
        self.seen = {}
        threading.Thread(target=self._loop, daemon=True).start()

    def items(self):
        return list(self.core.cfg.get("watch") or [])

    def add(self, folder, tid, opts):
        w = self.items()
        w = [x for x in w if not (x["folder"] == folder and x["tool"] == tid)]
        w.append({"folder": folder, "tool": tid, "opts": opts, "since": time.time()})
        self.core.cfg["watch"] = w
        self.core.cfg.save()

    def remove(self, i):
        w = self.items()
        if 0 <= i < len(w):
            w.pop(i)
            self.core.cfg["watch"] = w
            self.core.cfg.save()

    def _loop(self):
        while True:
            time.sleep(4)
            try:
                for wch in self.items():
                    self._scan(wch)
            except Exception as e:
                log_error(f"dossier surveillé: {e}")

    def _scan(self, w):
        folder, t = w["folder"], T.TOOLS.get(w["tool"])
        if not t or not os.path.isdir(folder):
            return
        key = folder + "|" + w["tool"]
        known = self.seen.setdefault(key, {})
        for n in os.listdir(folder):
            p = os.path.join(folder, n)
            if not os.path.isfile(p) or n.startswith(".") or not T.accepts(t, p):
                continue
            try:
                st = os.stat(p)
            except OSError:
                continue
            if st.st_mtime < w.get("since", 0) - 1:
                continue
            sig = (st.st_size, st.st_mtime)
            prev = known.get(p)
            if prev == "done":
                continue
            if prev != sig:
                known[p] = sig                    # attend que le fichier ne bouge plus (copie terminée)
                continue
            known[p] = "done"
            opts = dict(w["opts"])
            opts["_dir"] = os.path.join(folder, "Moby")
            self.core.allowed.add(os.path.normcase(os.path.abspath(p)))
            self.core.tools.add(T.ToolJob(w["tool"], [p], opts))


# ==========================================================================
# À la fin de toutes les tâches : veille ou arrêt
# ==========================================================================
class AfterAll:
    def __init__(self, core):
        self.core = core
        self.mode = "none"          # none / sleep / shutdown
        self.count = -1
        self.armed = False
        threading.Thread(target=self._loop, daemon=True).start()

    def busy(self):
        items, _ = self.core.tasks()
        return any(t["state"] in ("running", "queued") for t in items) or RECORDER.state()["on"]

    def _loop(self):
        while True:
            time.sleep(1)
            if self.mode == "none":
                self.count, self.armed = -1, False
                continue
            b = self.busy()
            if b:
                self.armed, self.count = True, -1
                continue
            if not self.armed:
                continue
            if self.count < 0:
                self.count = 60
            else:
                self.count -= 1
            if self.count == 0:
                mode = self.mode
                self.mode, self.armed, self.count = "none", False, -1
                self._do(mode)

    def _do(self, mode):
        try:
            self.core.shutdown()
            if IS_WIN:
                if mode == "shutdown":
                    subprocess.run(["shutdown", "/s", "/t", "0"], creationflags=O.NO_WINDOW)
                else:
                    subprocess.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], creationflags=O.NO_WINDOW)
            elif IS_MAC:
                subprocess.run(["osascript", "-e", 'tell app "System Events" to shut down'] if mode == "shutdown" else ["pmset", "sleepnow"])
        except Exception as e:
            log_error(f"fin des tâches: {e}")

    def state(self):
        return {"mode": self.mode, "count": self.count, "armed": self.armed}
