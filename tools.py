# -*- coding: utf-8 -*-
"""
Outils de Moby (sans IA) : chaque outil déclare ses fichiers acceptés et ses réglages ;
l'interface se construit toute seule à partir de cette description.
Toutes les tâches passent par ToolRunner : file d'attente, progression, temps restant,
pause, « reprendre plus tard » (les fichiers déjà faits ne sont pas refaits), annulation.
"""
import os
import re
import io
import json
import time
import math
import shutil
import hashlib
import tarfile
import tempfile
import queue
import threading
import subprocess

import outils as O
from outils import (ffmpeg_exe, video_enc_args, popen, kill_tree, suspend_tree, log_error,
                    human_size, IS_WIN, IS_MAC)

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
except Exception:
    Image = None


class Stop(Exception):
    pass


class Later(Exception):
    pass


class ToolError(Exception):
    pass


# --------------------------------------------------------------------------
# Familles de fichiers
# --------------------------------------------------------------------------
EXT = {
    "video": O.VIDEO_EXT,
    "audio": O.AUDIO_EXT,
    "image": tuple(e for e in O.IMAGE_EXT if e != ".gif") + (".heic",),
    "gif": (".gif",),
    "pdf": (".pdf",),
    "sub": (".srt", ".vtt", ".ass", ".ssa"),
    "font": (".ttf", ".otf", ".woff", ".woff2"),
    "archive": (".zip", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz"),
    "3d": (".stl", ".obj", ".ply", ".glb", ".gltf", ".3mf", ".off"),
    "office": (".doc", ".docx", ".odt", ".rtf", ".txt", ".htm", ".html", ".wpd", ".xls", ".xlsx", ".ods", ".csv",
               ".ppt", ".pptx", ".odp", ".pps", ".ppsx"),
    "any": (),
}
FAMILY_LABEL = {"video": "Vidéos", "audio": "Sons", "image": "Images", "gif": "GIF", "pdf": "PDF", "sub": "Sous-titres",
                "font": "Polices", "archive": "Archives", "3d": "Modèles 3D", "office": "Documents", "any": "Tous les fichiers"}


def kind_of(path):
    e = os.path.splitext(path)[1].lower()
    if path.lower().endswith((".tar.gz", ".tar.bz2", ".tar.xz")):
        return "archive"
    for k, exts in EXT.items():
        if e in exts:
            return k
    return ""


# ---- infos rapides d'un fichier (taille, définition, durée…), affichées dès qu'on l'ajoute
_INFO = {}
_CODEC = {"h264": "H.264", "hevc": "H.265", "av1": "AV1", "vp9": "VP9", "vp8": "VP8", "prores": "ProRes",
          "mpeg4": "MPEG-4", "mpeg2video": "MPEG-2", "aac": "AAC", "mp3": "MP3", "opus": "Opus", "flac": "FLAC",
          "vorbis": "Vorbis", "ac3": "AC-3", "eac3": "E-AC-3", "dnxhd": "DNxHD", "mjpeg": "MJPEG"}


def _fps_txt(r):
    try:
        a, _, b = (r or "").partition("/")
        f = float(a) / float(b or 1)
        return (f"{f:.2f}".rstrip("0").rstrip(".") + " i/s").replace(".", ",") if f > 0 else ""
    except Exception:
        return ""


def _dur_txt(sec):
    sec = int(round(sec or 0))
    if sec <= 0:
        return ""
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h} h {m:02d}" if h else (f"{m} min {s:02d} s" if m else f"{s} s")


def _media_info(path, size):
    k = kind_of(path)
    bits = []
    if k in ("video", "audio", "gif"):
        d = probe(path)
        st = d.get("streams", [])
        v = next((x for x in st if x.get("codec_type") == "video" and x.get("width")), None)
        a = next((x for x in st if x.get("codec_type") == "audio"), None)
        dur = float(d.get("format", {}).get("duration") or 0)
        if v and k != "audio":
            bits += [f"{v['width']} × {v['height']}", _fps_txt(v.get("r_frame_rate"))]
        bits.append(_dur_txt(dur))
        if v and k != "audio":
            bits.append(_CODEC.get(v.get("codec_name"), (v.get("codec_name") or "").upper()))
        elif a:
            br = int(d.get("format", {}).get("bit_rate") or 0)
            bits += [_CODEC.get(a.get("codec_name"), (a.get("codec_name") or "").upper()),
                     f"{round(br / 1000)} kb/s" if br else ""]
        if k == "video" and not a:
            bits.append("sans son")
    elif k == "image":
        with Image.open(path) as im:
            w, h = im.size
            if im.getexif().get(0x0112) in (5, 6, 7, 8):
                w, h = h, w
        bits += [f"{w} × {h}", f"{w * h / 1e6:.1f} Mpx".replace(".", ",")]
    elif k == "pdf":
        from pypdf import PdfReader
        n = len(PdfReader(path).pages)
        bits.append(f"{n} page{'s' if n > 1 else ''}")
    bits.append(O.human_size(size))
    return " · ".join(b for b in bits if b)


def media_info(path):
    """Une ligne courte : « 1920 × 1080 · 25 i/s · 2 min 13 s · H.264 · 48,2 Mo ». Gardée en mémoire."""
    try:
        st = os.stat(path)
    except OSError:
        return ""
    if os.path.isdir(path):
        return ""
    key = (os.path.normcase(path), st.st_mtime, st.st_size)
    if key not in _INFO:
        try:
            _INFO[key] = _media_info(path, st.st_size)
        except Exception:
            _INFO[key] = O.human_size(st.st_size)
    return _INFO[key]


def media_info_cached(path):
    """Comme media_info, sans attendre : renvoie "" si pas encore lu (la lecture se fait à côté)."""
    try:
        st = os.stat(path)
        key = (os.path.normcase(path), st.st_mtime, st.st_size)
    except OSError:
        return ""
    if key in _INFO:
        return _INFO[key]
    if key not in _INFO_WAIT:
        _INFO_WAIT.add(key)
        _INFO_Q.put(path)
        if not _INFO_WORKERS:
            for _ in range(2):          # deux lectures à la fois : rapide sans saturer le disque
                t = threading.Thread(target=_info_worker, daemon=True)
                _INFO_WORKERS.append(t)
                t.start()
    return ""


def _info_worker():
    while True:
        media_info(_INFO_Q.get())


_INFO_WAIT = set()
_INFO_WORKERS = []
_INFO_Q = queue.Queue()


def accepts(tool, path):
    acc = tool["accept"]
    return "any" in acc or kind_of(path) in acc


# --------------------------------------------------------------------------
# Déclaration des outils
# --------------------------------------------------------------------------
TOOLS = {}


def tool(tid, name, family, desc, accept=("any",), multi=True, fields=(), kind="files", per_file=True,
         note="", min_files=1, inspect=None, preview=None, button="Lancer"):
    def deco(fn):
        TOOLS[tid] = dict(id=tid, name=name, family=family, desc=desc, accept=list(accept), multi=multi,
                          fields=list(fields), kind=kind, per_file=per_file, note=note, min_files=min_files,
                          run=fn, inspect=inspect, preview=preview, button=button)
        return fn
    return deco


def F(key, label, type, default=None, **kw):
    d = dict(key=key, label=label, type=type, default=default)
    d.update(kw)
    return d


def public_specs():
    out = []
    for t in TOOLS.values():
        out.append({k: v for k, v in t.items() if k not in ("run", "inspect", "preview")} |
                   {"has_inspect": bool(t["inspect"]), "has_preview": bool(t["preview"]),
                    "accept_label": ", ".join(FAMILY_LABEL[a] for a in t["accept"]),
                    "exts": [e for a in t["accept"] for e in EXT.get(a, ())]})
    return out


def clean_opts(t, opts):
    """Ne garde que des valeurs valides pour les réglages déclarés (rien d'autre ne passe)."""
    opts = opts if isinstance(opts, dict) else {}
    out = {}
    for f in t["fields"]:
        k, typ, v = f["key"], f["type"], opts.get(f["key"], f.get("default"))
        try:
            if typ in ("seg", "select"):
                allowed = [str(o[0]) for o in f["options"]]
                v = str(v) if str(v) in allowed else str(f.get("default", allowed[0]))
            elif typ == "number":
                v = float(str(v).replace(",", "."))
                v = max(f.get("min", -1e12), min(f.get("max", 1e12), v))
            elif typ == "toggle":
                v = bool(v)
            elif typ == "color":
                v = v if re.fullmatch(r"#[0-9a-fA-F]{6}", str(v or "")) else f.get("default", "#ffffff")
            elif typ in ("file", "dir"):
                v = str(v or "")
            else:
                v = str(v if v is not None else "")[:2000]
        except Exception:
            v = f.get("default")
        out[k] = v
    return out


# --------------------------------------------------------------------------
# Tâche d'outil et contexte d'exécution
# --------------------------------------------------------------------------
class ToolJob:
    _n = 0

    def __init__(self, tid, files, opts):
        ToolJob._n += 1
        self.id = f"{int(time.time() * 1000) % 10 ** 9}{ToolJob._n}"
        self.tid = tid
        self.files = list(files)
        self.opts = dict(opts)
        self.state = "queued"
        self.progress = 0.0
        self.status = "En attente"
        self.outputs = []
        self.report = {"summary": "", "tables": []}
        self.error = ""
        self.proc = None
        self.paused = False
        self.cancel = False
        self.keep = False
        self.done = []          # index des fichiers déjà traités (reprise)

    def to_dict(self):
        return {"id": self.id, "tid": self.tid, "files": self.files, "opts": {k: v for k, v in self.opts.items() if not isinstance(v, bytes)},
                "done": self.done,
                "outputs": self.outputs}

    @classmethod
    def from_dict(cls, d):
        j = cls(d["tid"], d.get("files") or [], d.get("opts") or {})
        j.id = str(d.get("id") or j.id)
        j.done = [int(i) for i in d.get("done") or []]
        j.outputs = [p for p in d.get("outputs") or [] if os.path.exists(p)]
        j.state, j.status = "stopped", "Mis de côté — reprends quand tu veux"
        j.progress = 100.0 * len(j.done) / max(1, len(j.files))
        return j


class Ctx:
    def __init__(self, job, runner):
        self.job = job
        self.runner = runner
        self.i = 0
        self.n = 1

    # -- contrôle
    def check(self):
        j = self.job
        while j.paused and not j.cancel:
            time.sleep(0.2)
        if j.cancel:
            raise Later() if j.keep else Stop()

    def step(self, p, status=None):
        """p = avancement (0-100) du fichier en cours."""
        j = self.job
        j.progress = max(0.0, min(99.5, (self.i + max(0.0, min(100.0, p)) / 100.0) / max(1, self.n) * 100))
        if status:
            j.status = status
        self.check()

    def out(self, src, suffix="", ext=None, folder=None):
        base, e = os.path.splitext(os.path.basename(src))
        if src.lower().endswith((".tar.gz", ".tar.bz2", ".tar.xz")):
            base = base.rsplit(".", 1)[0]
        d = folder or self.job.opts.get("_dir") or os.path.dirname(src)
        os.makedirs(d, exist_ok=True)
        ext = ext if ext is not None else e
        p = os.path.join(d, f"{base}{suffix}{ext}")
        k = 2
        while os.path.exists(p) or p in self.job.outputs:
            p = os.path.join(d, f"{base}{suffix} ({k}){ext}")
            k += 1
        return p

    def out_dir(self, src, suffix):
        base = os.path.splitext(os.path.basename(src))[0]
        d = os.path.join(os.path.dirname(src), base + suffix)
        k = 2
        while os.path.exists(d):
            d = os.path.join(os.path.dirname(src), f"{base}{suffix} ({k})")
            k += 1
        return d

    def add(self, path):
        if path and path not in self.job.outputs:
            self.job.outputs.append(path)
        return path

    def table(self, title, head, rows):
        self.job.report["tables"].append({"title": title, "head": head, "rows": [[str(c) for c in r] for r in rows]})

    def say(self, text):
        self.job.report["summary"] = text

    # -- processus externes (ffmpeg…) : suivis pour la pause, l'annulation et les ressources
    def proc(self, cmd, cwd=None, parse=None):
        self.check()
        p = popen(cmd, cwd=cwd)
        self.job.proc = p
        tail = []
        try:
            for line in p.stdout:
                line = line.rstrip()
                if parse:
                    parse(line)
                if line and "=" not in line[:20]:
                    tail.append(line)
                    tail = tail[-25:]
                if self.job.cancel:
                    kill_tree(p)
                    break
            p.wait()
        except BaseException:
            kill_tree(p)
            raise
        finally:
            self.job.proc = None
        self.check()
        return p.returncode, tail

    def ffmpeg(self, args, dur=0.0, label=None, span=(0, 100), cwd=None):
        ff = ffmpeg_exe()
        if not ff:
            raise ToolError("FFmpeg est absent : il s'installe tout seul au premier lancement de Moby.")
        a, b = span

        def parse(line):
            if line.startswith("out_time_us=") and dur > 0:
                try:
                    t = int(line.split("=", 1)[1]) / 1e6
                    self.step(a + (b - a) * min(1.0, t / dur), label)
                except (ValueError, Later, Stop):
                    if self.job.cancel:
                        raise
        cmd = [ff, "-y", "-hide_banner", "-nostats", "-progress", "pipe:1"] + args
        rc, tail = self.proc(cmd, cwd=cwd, parse=parse)
        if rc != 0:
            msg = next((l for l in reversed(tail) if "rror" in l or "nvalid" in l or "No such" in l), tail[-1] if tail else "")
            raise ToolError("FFmpeg a échoué : " + msg[:300])
        return tail


def parse_time(s):
    """« 1:20 », « 01:02:03.5 », « 80 », « 1m20 » → secondes (None si vide)."""
    s = str(s or "").strip().replace(",", ".")
    if not s:
        return None
    m = re.fullmatch(r"(?:(\d+)h)?\s*(?:(\d+)m(?:in)?)?\s*(?:(\d+(?:\.\d+)?)s?)?", s)
    if m and any(m.groups()) and not re.fullmatch(r"\d+(\.\d+)?", s):
        return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3) or 0)
    parts = s.split(":")
    try:
        v = 0.0
        for p in parts:
            v = v * 60 + float(p)
        return v
    except ValueError:
        raise ToolError(f"Temps illisible : « {s} » (exemples : 1:20, 01:02:03, 80).")


def fmt_t(sec):
    sec = max(0.0, sec)
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def size_txt(p):
    try:
        return human_size(os.path.getsize(p))
    except OSError:
        return ""


def probe(path):
    ff = O.FFPROBE if os.path.exists(O.FFPROBE) else shutil.which("ffprobe")
    if not ff:
        return {}
    try:
        out = O.run([ff, "-v", "error", "-show_entries",
                     "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels:format=duration,bit_rate",
                     "-of", "json", path], timeout=60).stdout
        return json.loads(out or "{}")
    except Exception:
        return {}


def vinfo(path):
    d = probe(path)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), {})
    return {"w": int(v.get("width") or 0), "h": int(v.get("height") or 0), "vcodec": v.get("codec_name", ""),
            "acodec": a.get("codec_name", ""), "dur": float(d.get("format", {}).get("duration") or 0),
            "has_audio": bool(a), "has_video": bool(v)}


AUDIO_OUT = {".mp3": ["-c:a", "libmp3lame", "-b:a", "320k"], ".m4a": ["-c:a", "aac", "-b:a", "256k"],
             ".aac": ["-c:a", "aac", "-b:a", "256k"], ".wav": ["-c:a", "pcm_s16le"], ".flac": ["-c:a", "flac"],
             ".ogg": ["-c:a", "libvorbis", "-q:a", "6"], ".opus": ["-c:a", "libopus", "-b:a", "160k"],
             ".aiff": ["-c:a", "pcm_s16be"], ".aif": ["-c:a", "pcm_s16be"]}


def audio_args_for(path):
    e = os.path.splitext(path)[1].lower()
    if e in AUDIO_OUT:
        return e, AUDIO_OUT[e]
    return ".m4a", AUDIO_OUT[".m4a"]


# ==========================================================================
# VIDÉO
# ==========================================================================
@tool("video_cut", "Couper et assembler", "video", "Garde un passage, ou colle plusieurs vidéos bout à bout.",
      accept=("video", "audio"), per_file=False,
      fields=[F("mode", "Que faire ?", "seg", "cut", options=[["cut", "Couper un passage"], ["join", "Assembler"]]),
              F("start", "Début", "time", "0:00", placeholder="0:00", show={"mode": "cut"}),
              F("end", "Fin", "time", "", placeholder="fin de la vidéo", show={"mode": "cut"}),
              F("precise", "Coupe à l'image près (réencode, un peu plus lent)", "toggle", False, show={"mode": "cut"})],
      note="Pour assembler, mets les vidéos dans l'ordre voulu avec les flèches.")
def t_video_cut(ctx, files, o):
    if o["mode"] == "cut":
        ctx.n = len(files)
        for i, f in enumerate(files):
            if i in ctx.job.done:
                continue
            ctx.i = i
            inf = vinfo(f)
            a = parse_time(o["start"]) or 0.0
            b = parse_time(o["end"]) or inf["dur"]
            if inf["dur"] and b > inf["dur"]:
                b = inf["dur"]
            if b <= a:
                raise ToolError("La fin doit être après le début.")
            out = ctx.out(f, f"_{fmt_t(a).replace(':', 'm', 1).replace(':', 's')}-{fmt_t(b).replace(':', 'm', 1).replace(':', 's')}")
            if o["precise"]:
                args = ["-ss", f"{a:.3f}", "-i", f, "-t", f"{b - a:.3f}", "-map", "0:v?", "-map", "0:a?"]
                if inf["has_video"]:
                    args += video_enc_args("h264", 0)
                args += ["-c:a", "aac", "-b:a", "256k"] if inf["has_audio"] else []
                if not inf["has_video"]:
                    e, aa = audio_args_for(f)
                    out = os.path.splitext(out)[0] + e
                    args = ["-ss", f"{a:.3f}", "-i", f, "-t", f"{b - a:.3f}", "-vn"] + aa
            else:
                args = ["-ss", f"{a:.3f}", "-i", f, "-t", f"{b - a:.3f}", "-map", "0", "-c", "copy",
                        "-avoid_negative_ts", "make_zero"]
            ctx.ffmpeg(args + [out], b - a, "Découpe…")
            ctx.add(out)
            ctx.job.done.append(i)
        ctx.say(f"{len(files)} passage{'s' if len(files) > 1 else ''} gardé{'s' if len(files) > 1 else ''}.")
        return
    if len(files) < 2:
        raise ToolError("Ajoute au moins deux fichiers pour les assembler.")
    infos = [vinfo(f) for f in files]
    total = sum(i["dur"] for i in infos)
    video = any(i["has_video"] for i in infos)
    same = (len({os.path.splitext(f)[1].lower() for f in files}) == 1 and len({(i["vcodec"], i["acodec"], i["w"], i["h"])
                                                                                  for i in infos}) == 1)
    first = files[0]
    if same:
        lst = os.path.join(tempfile.mkdtemp(prefix="moby_"), "liste.txt")
        with open(lst, "w", encoding="utf-8") as fh:
            for f in files:
                fh.write("file '" + f.replace("'", "'\\''") + "'\n")
        out = ctx.out(first, "_assemblé")
        ctx.ffmpeg(["-f", "concat", "-safe", "0", "-i", lst, "-map", "0", "-c", "copy", out], total, "Assemblage (sans perte)…")
    elif video:
        W = max(i["w"] for i in infos) or 1920
        H = max(i["h"] for i in infos) or 1080
        W, H = W - W % 2, H - H % 2
        args, chains, pads = [], [], ""
        for k, (f, inf) in enumerate(zip(files, infos)):
            args += ["-i", f]
        n = len(files)
        for k, inf in enumerate(infos):
            if inf["has_video"]:
                chains.append(f"[{k}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,"
                              f"setsar=1,fps=30,format=yuv420p[v{k}]")
            else:
                chains.append(f"color=c=black:s={W}x{H}:r=30:d={inf['dur']:.3f},format=yuv420p[v{k}]")
            if inf["has_audio"]:
                chains.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo[a{k}]")
            else:
                chains.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{max(0.05, inf['dur']):.3f}[a{k}]")
            pads += f"[v{k}][a{k}]"
        chains.append(f"{pads}concat=n={n}:v=1:a=1[v][a]")
        out = ctx.out(first, "_assemblé", ".mp4")
        ctx.ffmpeg(args + ["-filter_complex", ";".join(chains), "-map", "[v]", "-map", "[a]"] + video_enc_args("h264", 0)
                   + ["-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", out], total, "Assemblage…")
    else:
        args = []
        for f in files:
            args += ["-i", f]
        e, aa = audio_args_for(first)
        out = ctx.out(first, "_assemblé", e)
        flt = "".join(f"[{k}:a]" for k in range(len(files))) + f"concat=n={len(files)}:v=0:a=1[a]"
        ctx.ffmpeg(args + ["-filter_complex", flt, "-map", "[a]"] + aa + [out], total, "Assemblage…")
    ctx.add(out)
    ctx.say(f"{len(files)} fichiers assemblés ({fmt_t(total)}).")


@tool("video_compress", "Compresser", "video", "Réduit une vidéo à une taille précise (Discord, mail, WhatsApp…).",
      accept=("video",),
      fields=[F("target", "Taille visée", "seg", "25", options=[["8", "8 Mo"], ["10", "10 Mo"], ["25", "25 Mo"],
                                                                 ["50", "50 Mo"], ["100", "100 Mo"], ["custom", "Autre"]]),
              F("custom", "Taille (Mo)", "number", 40, min=1, max=20000, step=1, unit="Mo", show={"target": "custom"}),
              F("audio", "Garder le son", "toggle", True)])
def t_video_compress(ctx, f, o):
    inf = vinfo(f)
    if not inf["dur"]:
        raise ToolError("Durée de la vidéo introuvable.")
    mb = float(o["custom"]) if o["target"] == "custom" else float(o["target"])
    a_br = 96_000 if o["audio"] and inf["has_audio"] else 0
    budget = mb * 1024 * 1024 * 8 * 0.96 / inf["dur"]
    v_br = int(budget - a_br)
    if v_br < 60_000:
        raise ToolError(f"{mb:g} Mo, c'est trop peu pour {fmt_t(inf['dur'])} de vidéo. Coupe-la ou vise plus gros.")
    h = inf["h"]
    target_h = h
    for lim, hh in ((350_000, 480), (900_000, 720), (2_500_000, 1080)):
        if v_br < lim and h > hh:
            target_h = hh
            break
    vf = ["-vf", f"scale=-2:{target_h}:flags=lanczos"] if target_h != h else []
    out = ctx.out(f, f"_{mb:g}Mo", ".mp4")
    aud = ["-c:a", "aac", "-b:a", str(a_br)] if a_br else ["-an"]
    if IS_WIN and O.encoder_ok("h264_nvenc"):
        args = ["-i", f] + vf + ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-multipass", "fullres", "-rc", "vbr",
                                 "-b:v", str(v_br), "-maxrate", str(int(v_br * 1.25)), "-bufsize", str(v_br * 2),
                                 "-pix_fmt", "yuv420p"] + aud + ["-movflags", "+faststart", out]
        ctx.ffmpeg(args, inf["dur"], "Compression…")
    else:
        log = os.path.join(tempfile.mkdtemp(prefix="moby_"), "passe")
        base = ["-i", f] + vf + ["-c:v", "libx264", "-preset", "medium", "-b:v", str(v_br), "-pix_fmt", "yuv420p",
                                 "-passlogfile", log]
        ctx.ffmpeg(base + ["-pass", "1", "-an", "-f", "null", os.devnull], inf["dur"], "Analyse (1/2)…", (0, 45))
        ctx.ffmpeg(base + ["-pass", "2"] + aud + ["-movflags", "+faststart", out], inf["dur"], "Compression (2/2)…", (45, 100))
    if os.path.getsize(out) >= os.path.getsize(f):
        os.remove(out)
        ctx.table("Résultat", ["Fichier", "Avant", "Après"], [[os.path.basename(f), size_txt(f), "déjà plus légère que la cible"]])
        return
    ctx.add(out)
    ctx.table("Résultat", ["Fichier", "Avant", "Après"], [[os.path.basename(f), size_txt(f), size_txt(out)]])


def _ass_color(hexc):
    r, g, b = int(hexc[1:3], 16), int(hexc[3:5], 16), int(hexc[5:7], 16)
    return f"&H00{b:02X}{g:02X}{r:02X}"


@tool("video_subs", "Sous-titres", "video", "Intègre des sous-titres (lisibles dans VLC) ou incruste-les avec ton style.",
      accept=("video",), multi=False,
      fields=[F("subfile", "Fichier de sous-titres", "file", "", accept=["sub"]),
              F("mode", "Comment ?", "seg", "soft", options=[["soft", "Intégrer (activables dans VLC)"],
                                                              ["burn", "Incruster dans l'image"]]),
              F("lang", "Langue", "select", "fre", options=[["fre", "Français"], ["eng", "Anglais"], ["spa", "Espagnol"],
                                                            ["ger", "Allemand"], ["ita", "Italien"], ["por", "Portugais"],
                                                            ["jpn", "Japonais"], ["und", "Autre"]], show={"mode": "soft"}),
              F("container", "Fichier de sortie", "seg", "mkv", options=[["mkv", "MKV (garde le style)"],
                                                                        ["mp4", "MP4"]], show={"mode": "soft"}),
              F("font", "Police", "text", "Arial", show={"mode": "burn"}),
              F("size", "Taille du texte", "number", 22, min=8, max=120, step=1, show={"mode": "burn"}),
              F("color", "Couleur du texte", "color", "#ffffff", show={"mode": "burn"}),
              F("outline", "Contour", "number", 2, min=0, max=8, step=0.5, show={"mode": "burn"}),
              F("box", "Fond noir derrière le texte", "toggle", False, show={"mode": "burn"}),
              F("pos", "Position", "seg", "bottom", options=[["bottom", "En bas"], ["top", "En haut"]], show={"mode": "burn"})])
def t_video_subs(ctx, f, o):
    sub = o["subfile"]
    if not sub or not os.path.isfile(sub):
        raise ToolError("Choisis d'abord le fichier de sous-titres (.srt, .vtt, .ass).")
    inf = vinfo(f)
    sext = os.path.splitext(sub)[1].lower()
    if o["mode"] == "soft":
        if o["container"] == "mkv":
            out = ctx.out(f, "_sous-titres", ".mkv")
            codec = "ass" if sext in (".ass", ".ssa") else "srt"
        else:
            out = ctx.out(f, "_sous-titres", ".mp4")
            codec = "mov_text"
        args = ["-i", f, "-i", sub, "-map", "0:v?", "-map", "0:a?", "-map", "1:0", "-c:v", "copy", "-c:a", "copy",
                "-c:s", codec, "-metadata:s:s:0", f"language={o['lang']}", "-disposition:s:0", "default", out]
        ctx.ffmpeg(args, inf["dur"], "Intégration des sous-titres…")
    else:
        tmp = tempfile.mkdtemp(prefix="moby_")
        local = "st" + (sext if sext in (".srt", ".ass", ".ssa", ".vtt") else ".srt")
        shutil.copyfile(sub, os.path.join(tmp, local))
        style = (f"FontName={o['font'] or 'Arial'},FontSize={int(o['size'])},PrimaryColour={_ass_color(o['color'])},"
                 f"OutlineColour=&H00000000,BackColour=&H80000000,BorderStyle={3 if o['box'] else 1},"
                 f"Outline={o['outline']},Shadow=0,Alignment={8 if o['pos'] == 'top' else 2},MarginV=28")
        vf = f"subtitles={local}" + ("" if sext in (".ass", ".ssa") else f":force_style='{style}'")
        out = ctx.out(f, "_incrusté", ".mp4")
        args = ["-i", os.path.abspath(f), "-vf", vf] + video_enc_args("h264", 0) + \
               (["-c:a", "aac", "-b:a", "256k"] if inf["has_audio"] else []) + ["-movflags", "+faststart", os.path.abspath(out)]
        ctx.ffmpeg(args, inf["dur"], "Incrustation…", cwd=tmp)
    ctx.add(out)


@tool("video_frames", "Extraire des images", "video", "Sort des images d'une vidéo (miniatures, planches, photos).",
      accept=("video",),
      fields=[F("every", "Combien ?", "seg", "1", options=[["0.2", "1 toutes les 5 s"], ["1", "1 par seconde"],
                                                            ["5", "5 par seconde"], ["all", "Toutes (attention)"]]),
              F("fmt", "Format", "seg", "jpg", options=[["jpg", "JPG"], ["png", "PNG (sans perte)"]])])
def t_video_frames(ctx, f, o):
    inf = vinfo(f)
    d = ctx.out_dir(f, "_images")
    os.makedirs(d, exist_ok=True)
    vf = [] if o["every"] == "all" else ["-vf", f"fps={o['every']}"]
    q = ["-q:v", "2"] if o["fmt"] == "jpg" else []
    ctx.ffmpeg(["-i", f] + vf + q + [os.path.join(d, "image_%05d." + o["fmt"])], inf["dur"], "Extraction…")
    n = len(os.listdir(d))
    ctx.add(d)
    ctx.say(f"{n} images dans le dossier « {os.path.basename(d)} ».")


# ==========================================================================
# CONVERTIR : sous-titres, vectorisation
# ==========================================================================
@tool("sub_convert", "Sous-titres", "convert", "Convertit SRT, VTT, ASS et décale le texte s'il est en avance ou en retard.",
      accept=("sub",),
      fields=[F("fmt", "Convertir en", "seg", "srt", options=[["srt", "SRT"], ["vtt", "VTT"], ["ass", "ASS"]]),
              F("shift", "Décalage (secondes, négatif = plus tôt)", "number", 0, min=-3600, max=3600, step=0.1)])
def t_sub_convert(ctx, f, o):
    out = ctx.out(f, "" if os.path.splitext(f)[1].lower() != "." + o["fmt"] else "_décalé", "." + o["fmt"])
    shift = float(o["shift"])
    args = (["-itsoffset", f"{shift:.3f}"] if shift else []) + ["-i", f, out]
    ctx.ffmpeg(args, 0, "Conversion…")
    ctx.add(out)


@tool("vectorize", "Vectoriser", "convert", "Transforme une image (logo, dessin) en SVG, pour la découpe laser ou l'impression.",
      accept=("image",),
      fields=[F("mode", "Couleurs", "seg", "color", options=[["color", "En couleur"], ["binary", "Noir et blanc"]]),
              F("detail", "Détails", "seg", "normal", options=[["simple", "Simple (lisse)"], ["normal", "Normal"],
                                                               ["fin", "Très fin"]])],
      note="Le SVG s'ouvre dans Illustrator, Inkscape, LightBurn, Cricut Design Space…")
def t_vectorize(ctx, f, o):
    try:
        import vtracer
    except Exception:
        raise ToolError("Le module de vectorisation manque dans cette version.")
    p = {"simple": dict(filter_speckle=12, color_precision=5, layer_difference=32, corner_threshold=80, path_precision=2),
         "normal": dict(filter_speckle=4, color_precision=6, layer_difference=16, corner_threshold=60, path_precision=3),
         "fin": dict(filter_speckle=2, color_precision=8, layer_difference=8, corner_threshold=45, path_precision=4)}[o["detail"]]
    ctx.step(10, "Préparation…")
    src = f
    tmp = None
    im = Image.open(f)
    if im.format not in ("PNG", "JPEG", "BMP") or im.mode not in ("RGB", "RGBA", "L"):
        tmp = os.path.join(tempfile.mkdtemp(prefix="moby_"), "src.png")
        im.convert("RGBA").save(tmp)
        src = tmp
    out = ctx.out(f, "", ".svg")
    ctx.step(30, "Vectorisation…")
    vtracer.convert_image_to_svg_py(src, out, colormode=o["mode"], hierarchical="stacked", mode="spline",
                                    length_threshold=4.0, max_iterations=10, splice_threshold=45, **p)
    ctx.add(out)


# ==========================================================================
# AUDIO
# ==========================================================================
@tool("audio_normalize", "Normaliser le volume", "audio", "Met le son au bon niveau, comme les pros (YouTube, TikTok, podcast).",
      accept=("audio", "video"),
      fields=[F("target", "Pour", "seg", "-14", options=[["-14", "YouTube, TikTok, Spotify"], ["-16", "Podcast"],
                                                          ["-23", "Télé, cinéma"]])])
def t_audio_normalize(ctx, f, o):
    inf = vinfo(f)
    if not inf["has_audio"]:
        raise ToolError("Ce fichier n'a pas de son.")
    I = float(o["target"])
    meas = {}
    buf = []

    def grab(line):
        buf.append(line)
    ff = ffmpeg_exe()
    rc, _ = ctx.proc([ff, "-hide_banner", "-nostats", "-i", f, "-vn", "-af", f"loudnorm=I={I}:TP=-1.0:LRA=11:print_format=json",
                      "-f", "null", "-"], parse=grab)
    txt = "\n".join(buf)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", txt, re.S)
    if m:
        meas = json.loads(m.group(0))
    ctx.step(50, "Correction du volume…")
    if meas:
        flt = (f"loudnorm=I={I}:TP=-1.0:LRA=11:measured_I={meas['input_i']}:measured_TP={meas['input_tp']}:"
               f"measured_LRA={meas['input_lra']}:measured_thresh={meas['input_thresh']}:offset={meas['target_offset']}:linear=true")
    else:
        flt = f"loudnorm=I={I}:TP=-1.0:LRA=11"
    if inf["has_video"]:
        out = ctx.out(f, "_normalisé")
        args = ["-i", f, "-map", "0:v?", "-map", "0:a", "-c:v", "copy", "-af", flt, "-ar", "48000", "-c:a", "aac", "-b:a", "256k", out]
    else:
        e, aa = audio_args_for(f)
        out = ctx.out(f, "_normalisé", e)
        args = ["-i", f, "-vn", "-af", flt, "-ar", "48000"] + aa + [out]
    ctx.ffmpeg(args, inf["dur"], "Correction du volume…", (50, 100))
    ctx.add(out)
    if meas:
        ctx.table("Volume", ["Fichier", "Avant", "Après"], [[os.path.basename(f), f"{float(meas['input_i']):.1f} LUFS", f"{I:g} LUFS"]])


@tool("audio_silence", "Couper les silences", "audio", "Enlève les blancs (voix off, podcast, mémo vocal).",
      accept=("audio",),
      fields=[F("thr", "Ce qui compte comme silence", "seg", "-40", options=[["-50", "Très calme"], ["-40", "Normal"],
                                                                              ["-30", "Bruit de fond"]]),
              F("min", "Blanc minimum à couper (s)", "number", 0.6, min=0.1, max=10, step=0.1),
              F("keep", "Blanc gardé entre deux phrases (s)", "number", 0.25, min=0, max=3, step=0.05)])
def t_audio_silence(ctx, f, o):
    inf = vinfo(f)
    thr = o["thr"] + "dB"
    flt = (f"silenceremove=start_periods=1:start_threshold={thr}:start_silence={o['keep']}:"
           f"stop_periods=-1:stop_duration={o['min']}:stop_threshold={thr}:stop_silence={o['keep']}")
    e, aa = audio_args_for(f)
    out = ctx.out(f, "_sans_blancs", e)
    ctx.ffmpeg(["-i", f, "-vn", "-af", flt] + aa + [out], inf["dur"], "Suppression des blancs…")
    ctx.add(out)
    after = vinfo(out)["dur"]
    ctx.table("Durée", ["Fichier", "Avant", "Après", "Gagné"],
              [[os.path.basename(f), fmt_t(inf["dur"]), fmt_t(after), fmt_t(inf["dur"] - after)]])


KEYS = ["Do", "Do♯", "Ré", "Mi♭", "Mi", "Fa", "Fa♯", "Sol", "La♭", "La", "Si♭", "Si"]
CAMELOT_MAJ = ["8B", "3B", "10B", "5B", "12B", "7B", "2B", "9B", "4B", "11B", "6B", "1B"]
CAMELOT_MIN = ["5A", "12A", "7A", "2A", "9A", "4A", "11A", "6A", "1A", "8A", "3A", "10A"]


def analyse_audio(ctx, f):
    import numpy as np
    sr = 22050
    ff = ffmpeg_exe()
    inf = vinfo(f)
    start = 30.0 if inf["dur"] > 120 else 0.0
    p = subprocess.run([ff, "-v", "error", "-ss", str(start), "-t", "150", "-i", f, "-vn", "-ac", "1", "-ar", str(sr),
                        "-f", "f32le", "-"], capture_output=True, creationflags=O.NO_WINDOW, timeout=300)
    y = np.frombuffer(p.stdout, dtype=np.float32)
    if y.size < sr * 5:
        raise ToolError("Morceau trop court pour l'analyse.")
    ctx.step(40, "Analyse du rythme…")
    n, hop = 2048, 512
    frames = 1 + (y.size - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(frames)[:, None]
    win = np.hanning(n).astype(np.float32)
    spec = np.abs(np.fft.rfft(y[idx] * win, axis=1))
    logs = np.log1p(spec * 10)
    flux = np.maximum(0, np.diff(logs, axis=0)).sum(axis=1)
    flux = flux - np.convolve(flux, np.ones(16) / 16, mode="same")
    flux = np.maximum(flux, 0)
    fps = sr / hop
    ac = np.correlate(flux, flux, mode="full")[flux.size - 1:]
    lags = np.arange(ac.size)
    bpm_of = lambda lag: 60.0 * fps / lag
    lo, hi = int(fps * 60 / 200), int(fps * 60 / 60)
    cand = lags[lo:hi]
    w = np.exp(-0.5 * (np.log2(bpm_of(cand) / 120.0) / 0.9) ** 2)
    best = cand[np.argmax(ac[lo:hi] * w)]
    # affinage autour du pic
    seg_ = ac[best - 1:best + 2]
    off = 0.0
    if seg_.size == 3 and (seg_[0] - 2 * seg_[1] + seg_[2]) != 0:
        off = 0.5 * (seg_[0] - seg_[2]) / (seg_[0] - 2 * seg_[1] + seg_[2])
    bpm = bpm_of(best + off)
    ctx.step(70, "Analyse de la tonalité…")
    freqs = np.fft.rfftfreq(n, 1 / sr)
    mask = (freqs > 55) & (freqs < 2000)
    pc = np.round(12 * np.log2(freqs[mask] / 261.6256)).astype(int) % 12
    energy = (spec[:, mask] ** 2).sum(axis=0)
    chroma = np.bincount(pc, weights=energy, minlength=12)
    chroma = chroma / (chroma.max() or 1)
    maj = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    mnr = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    best_k = max(((np.corrcoef(chroma, np.roll(prof, k))[0, 1], k, m) for k in range(12)
                  for m, prof in (("majeur", maj), ("mineur", mnr))))
    _, k, mode = best_k
    cam = CAMELOT_MAJ[k] if mode == "majeur" else CAMELOT_MIN[k]
    return round(bpm, 1), f"{KEYS[k]} {mode}", cam


@tool("audio_bpm", "BPM et tonalité", "audio", "Trouve le tempo et la tonalité d'un morceau (avec le code Camelot pour les DJ).",
      accept=("audio", "video"), button="Analyser")
def t_audio_bpm(ctx, f, o):
    bpm, key, cam = analyse_audio(ctx, f)
    ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), f"{bpm:g}", key, cam])
    ctx.job.report["tables"] = [{"title": "Analyse", "head": ["Morceau", "BPM", "Tonalité", "Camelot"],
                                 "rows": ctx.job.report["_rows"]}]


TAG_FIELDS = [("title", "Titre"), ("artist", "Artiste"), ("album", "Album"), ("date", "Année"), ("genre", "Genre"),
              ("tracknumber", "N° de piste")]


def _tags_read(path):
    try:
        import mutagen
        mf = mutagen.File(path, easy=True)
        if mf is None:
            return {}
        return {k: (mf.get(k) or [""])[0] for k, _ in TAG_FIELDS if mf.get(k)}
    except Exception:
        return {}


def i_audio_tags(path):
    tags = _tags_read(path)
    return {"values": tags, "info": "Tags actuels chargés." if tags else "Aucun tag pour l'instant."}


@tool("audio_tags", "Tags et pochette", "audio", "Titre, artiste, album, image de pochette… d'un MP3, M4A ou FLAC.",
      accept=("audio",), multi=False, inspect=i_audio_tags, button="Enregistrer",
      fields=[F(k, l, "text", "") for k, l in TAG_FIELDS] +
             [F("cover", "Pochette (image)", "file", "", accept=["image"]),
              F("nocover", "Retirer la pochette actuelle", "toggle", False)])
def t_audio_tags(ctx, f, o):
    import mutagen
    ext = os.path.splitext(f)[1].lower()
    out = ctx.out(f, "_tags")
    shutil.copyfile(f, out)
    mf = mutagen.File(out, easy=True)
    if mf is None:
        raise ToolError("Format non pris en charge pour les tags.")
    if mf.tags is None:
        mf.add_tags()
    for k, _ in TAG_FIELDS:
        v = (o.get(k) or "").strip()
        if v:
            mf[k] = [v]
        elif k in mf:
            del mf[k]
    mf.save()
    cover = o.get("cover")
    data = None
    if cover and os.path.isfile(cover):
        im = Image.open(cover).convert("RGB")
        im.thumbnail((1400, 1400))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=90)
        data = b.getvalue()
    if data or o.get("nocover"):
        if ext == ".mp3":
            from mutagen.id3 import ID3, APIC
            t = ID3(out)
            t.delall("APIC")
            if data:
                t.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=data))
            t.save(out)
        elif ext in (".m4a", ".mp4", ".aac"):
            from mutagen.mp4 import MP4, MP4Cover
            m = MP4(out)
            if data:
                m["covr"] = [MP4Cover(data, imageformat=MP4Cover.FORMAT_JPEG)]
            elif "covr" in m:
                del m["covr"]
            m.save()
        elif ext == ".flac":
            from mutagen.flac import FLAC, Picture
            m = FLAC(out)
            m.clear_pictures()
            if data:
                pic = Picture()
                pic.type, pic.mime, pic.data = 3, "image/jpeg", data
                m.add_picture(pic)
            m.save()
        else:
            raise ToolError("La pochette n'est possible que pour MP3, M4A et FLAC.")
    ctx.add(out)
    ctx.say("Tags enregistrés dans une copie du fichier (l'original n'est pas modifié).")


# ==========================================================================
# IMAGE
# ==========================================================================
def _save_img(im, path, fmt, quality=90, keep_meta=None):
    fmt = fmt.upper()
    kw = {}
    for k in ("icc_profile", "exif"):
        if keep_meta and keep_meta.get(k) and not (k == "exif" and fmt == "PNG"):
            kw[k] = keep_meta[k]
    if fmt in ("JPEG", "JPG"):
        if im.mode not in ("RGB", "L"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
            im = bg
        im.save(path, "JPEG", quality=quality, optimize=True, progressive=True, subsampling=0 if quality >= 90 else 2, **kw)
    elif fmt == "WEBP":
        im.save(path, "WEBP", quality=quality, method=6, **kw)
    elif fmt == "PNG":
        im.save(path, "PNG", optimize=True, **kw)
    else:
        im.save(path, fmt, **kw)


def _open_img(path):
    if path.lower().endswith(".heic"):
        raise ToolError("Le HEIC n'est pas encore lu par cette version : convertis-le d'abord avec ton téléphone.")
    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    return im


def res_text(w, h):
    """Taille d'une photo : pixels et mégapixels (plus parlant que 1080p pour une image)."""
    mp = w * h / 1e6
    return f"{w} × {h} ({mp:.1f} Mpx)".replace(".", ",") if mp >= 0.1 else f"{w} × {h}"


def size_rows(files, factor):
    """Lignes « fichier · départ · final » pour les outils qui agrandissent une image."""
    rows = []
    for f in files[:200]:
        try:
            with Image.open(f) as im:
                w, h = im.size
                if im.getexif().get(0x0112) in (5, 6, 7, 8):      # photo tournée par l'appareil
                    w, h = h, w
            rows.append([os.path.basename(f), res_text(w, h), res_text(w * factor, h * factor) if factor > 1 else "inchangée"])
        except Exception:
            rows.append([os.path.basename(f), "illisible", "—"])
    return {"head": ["Fichier", "Départ", "Final"], "rows": rows}


@tool("image_compress", "Compression", "image", "Même rendu à l'œil, fichier bien plus léger (site web, mail).",
      accept=("image",),
      fields=[F("level", "Compression", "seg", "light", options=[["light", "Douce (invisible)"], ["strong", "Forte"]]),
              F("fmt", "Format", "seg", "keep", options=[["keep", "Garder le format"], ["webp", "WebP (le plus léger)"],
                                                         ["jpg", "JPG"]]),
              F("meta", "Garder les infos de la photo (date, appareil)", "toggle", False)])
def t_image_compress(ctx, f, o):
    im = _open_img(f)
    src_fmt = (im.format or os.path.splitext(f)[1][1:]).upper()
    fmt = {"keep": src_fmt, "webp": "WEBP", "jpg": "JPEG"}[o["fmt"]]
    if fmt in ("JPG",):
        fmt = "JPEG"
    q = {"JPEG": (84, 70), "WEBP": (82, 66)}.get(fmt, (0, 0))[0 if o["level"] == "light" else 1]
    ext = {"JPEG": ".jpg", "WEBP": ".webp", "PNG": ".png"}.get(fmt, os.path.splitext(f)[1])
    out = ctx.out(f, "_léger", ext)
    ctx.step(30, "Compression…")
    meta = {"icc_profile": im.info.get("icc_profile")}
    if o["meta"]:
        try:
            ex = Image.open(f).getexif()
            ex[0x0112] = 1          # l'image est déjà remise droite
            meta["exif"] = ex.tobytes()
        except Exception:
            pass
    if fmt == "PNG" and o["level"] == "strong" and im.mode in ("RGB", "RGBA"):
        im = im.quantize(colors=256, method=Image.Quantize.FASTOCTREE if im.mode == "RGBA" else Image.Quantize.MEDIANCUT,
                         dither=Image.Dither.FLOYDSTEINBERG)
    _save_img(im, out, fmt, q, meta)
    a, b = os.path.getsize(f), os.path.getsize(out)
    if b >= a and fmt == src_fmt:
        os.remove(out)
        ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), human_size(a), "déjà optimisée", "0 %"])
    else:
        ctx.add(out)
        ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), human_size(a), human_size(b),
                                                       f"-{max(0, 100 - 100 * b / a):.0f} %"])
    ctx.job.report["tables"] = [{"title": "Résultat", "head": ["Image", "Avant", "Après", "Gain"], "rows": ctx.job.report["_rows"]}]


@tool("image_batch", "Traitement par lots", "image", "Redimensionne, change le format, ajoute un filigrane et renomme d'un coup.",
      accept=("image",),
      fields=[F("size", "Taille (plus grand côté)", "seg", "keep", options=[["keep", "Garder"], ["3840", "3840"], ["1920", "1920"],
                                                                            ["1280", "1280"], ["800", "800"], ["400", "400"]]),
              F("fmt", "Format", "seg", "keep", options=[["keep", "Garder"], ["jpg", "JPG"], ["png", "PNG"], ["webp", "WebP"]]),
              F("wm", "Filigrane (texte)", "text", "", placeholder="© Volyma"),
              F("wmpos", "Position du filigrane", "seg", "br", options=[["br", "En bas à droite"], ["c", "Au centre"],
                                                                         ["tile", "En mosaïque"]]),
              F("wmop", "Opacité du filigrane (%)", "number", 45, min=5, max=100, step=5),
              F("name", "Nouveau nom (vide = garder)", "text", "", placeholder="photo_{n}  ({n} = numéro)"),
              F("_dir", "Dossier de sortie", "dir", "")],
      note="Les originaux ne sont jamais modifiés : les images traitées vont dans un dossier « Moby_lot ».")
def t_image_batch(ctx, f, o):
    im = _open_img(f)
    if o["size"] != "keep":
        s = int(o["size"])
        if max(im.size) > s:
            im.thumbnail((s, s), Image.LANCZOS)
    if o["wm"].strip():
        im = im.convert("RGBA")
        layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        fs = max(14, int(min(im.size) * (0.035 if o["wmpos"] != "c" else 0.08)))
        font = None
        for name in ("arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "arial.ttf", "Helvetica.ttc"):
            try:
                font = ImageFont.truetype(name, fs)
                break
            except Exception:
                continue
        font = font or ImageFont.load_default(size=fs)
        txt = o["wm"].strip()
        bb = d.textbbox((0, 0), txt, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        a = int(255 * float(o["wmop"]) / 100)
        m = int(fs * 0.8)
        if o["wmpos"] == "tile":
            for y in range(-th, im.height + th, th * 5):
                for x in range(-tw, im.width + tw, int(tw * 1.8)):
                    d.text((x + (y // (th * 5)) % 2 * tw * 0.9, y), txt, font=font, fill=(255, 255, 255, a))
        else:
            xy = ((im.width - tw) / 2, (im.height - th) / 2) if o["wmpos"] == "c" else (im.width - tw - m, im.height - th - m * 1.3)
            d.text((xy[0] + 2, xy[1] + 2), txt, font=font, fill=(0, 0, 0, int(a * 0.5)))
            d.text(xy, txt, font=font, fill=(255, 255, 255, a))
        im = Image.alpha_composite(im, layer)
    src_ext = os.path.splitext(f)[1].lower()
    fmt = {"keep": {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}.get(src_ext, "PNG"),
           "jpg": "JPEG", "png": "PNG", "webp": "WEBP"}[o["fmt"]]
    ext = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[fmt]
    folder = o.get("_dir") or os.path.join(os.path.dirname(f), "Moby_lot")
    if o["name"].strip():
        nm = o["name"].strip().replace("{n}", f"{ctx.i + 1:03d}").replace("{nom}", os.path.splitext(os.path.basename(f))[0])
        nm = re.sub(r'[\\/:*?"<>|]', "_", nm)
        out = ctx.out(os.path.join(os.path.dirname(f), nm + ext), "", ext, folder=folder)
    else:
        out = ctx.out(f, "", ext, folder=folder)
    _save_img(im, out, fmt, 88)
    ctx.add(out)


def _exif_rows(path):
    rows = []
    try:
        from PIL.ExifTags import TAGS, GPSTAGS
        im = Image.open(path)
        ex = im.getexif()
        named = {TAGS.get(k, k): v for k, v in ex.items()}
        for k, lab in (("Make", "Marque"), ("Model", "Appareil"), ("DateTime", "Date"), ("Software", "Logiciel"),
                       ("Artist", "Auteur")):
            if named.get(k):
                rows.append([lab, str(named[k]).strip("\x00 ")])
        gps = ex.get_ifd(0x8825)
        if gps:
            g = {GPSTAGS.get(k, k): v for k, v in gps.items()}

            def deg(v, ref):
                d = float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
                return -d if ref in ("S", "W") else d
            if "GPSLatitude" in g and "GPSLongitude" in g:
                lat = deg(g["GPSLatitude"], g.get("GPSLatitudeRef", "N"))
                lon = deg(g["GPSLongitude"], g.get("GPSLongitudeRef", "E"))
                rows.append(["Position GPS", f"{lat:.5f}, {lon:.5f}  ⚠"])
        rows.append(["Taille", f"{im.width} × {im.height}"])
    except Exception:
        pass
    return rows


def i_image_meta(path):
    rows = _exif_rows(path)
    gps = any(r[0] == "Position GPS" for r in rows)
    return {"table": {"title": os.path.basename(path), "head": ["Info", "Valeur"], "rows": rows},
            "info": "⚠ Cette photo contient l'endroit où elle a été prise." if gps else "Pas de position GPS dans cette photo."}


@tool("image_meta", "Métadonnées", "image", "Voir et supprimer les infos cachées des photos (GPS, appareil, date).",
      accept=("image",), inspect=i_image_meta, button="Supprimer les infos",
      fields=[F("icc", "Garder le profil de couleur (conseillé)", "toggle", True)])
def t_image_meta(ctx, f, o):
    rows = _exif_rows(f)
    im = Image.open(f)
    fmt = im.format or "PNG"
    icc = im.info.get("icc_profile") if o["icc"] else None
    if fmt == "JPEG" and im.getexif().get(0x0112, 1) == 1:
        out = ctx.out(f, "_sans_infos")
        im.save(out, "JPEG", quality="keep", exif=b"", **({"icc_profile": icc} if icc else {}))
        ctx.add(out)
        ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), str(len([r for r in rows if r[0] != "Taille"])),
                                                       "oui" if any(r[0] == "Position GPS" for r in rows) else "non"])
        ctx.job.report["tables"] = [{"title": "Infos retirées", "head": ["Photo", "Infos trouvées", "GPS"], "rows": ctx.job.report["_rows"]}]
        return
    im = ImageOps.exif_transpose(im)
    clean = Image.new(im.mode, im.size)
    clean.putdata(list(im.getdata())) if im.mode == "P" else clean.paste(im)
    if im.mode == "P":
        clean.putpalette(im.getpalette())
    out = ctx.out(f, "_sans_infos")
    kw = {"icc_profile": icc} if icc else {}
    if fmt == "JPEG":
        clean.save(out, "JPEG", quality=95, subsampling=0, **kw)
    else:
        clean.save(out, fmt, **kw)
    ctx.add(out)
    ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), str(len([r for r in rows if r[0] != "Taille"])),
                                                   "oui" if any(r[0] == "Position GPS" for r in rows) else "non"])
    ctx.job.report["tables"] = [{"title": "Infos retirées", "head": ["Photo", "Infos trouvées", "GPS"], "rows": ctx.job.report["_rows"]}]


# ==========================================================================
# PDF
# ==========================================================================
def _pages(spec, n):
    """« 1-3, 5, 8- » → index (0-based) ; vide = toutes."""
    spec = (spec or "").replace(" ", "")
    if not spec:
        return list(range(n))
    out = []
    for part in spec.split(","):
        if not part:
            continue
        m = re.fullmatch(r"(\d*)-(\d*)", part)
        if m:
            a = int(m.group(1) or 1)
            b = int(m.group(2) or n)
            out += list(range(a - 1, min(b, n)))
        elif part.isdigit():
            if 1 <= int(part) <= n:
                out.append(int(part) - 1)
        else:
            raise ToolError(f"Pages illisibles : « {part} » (exemple : 1-3, 5, 8-).")
    return [p for p in out if 0 <= p < n]


def _dedupe(w):
    """Fusionne les objets identiques (le nom de l'option a changé avec pypdf 7)."""
    for kw in ({"remove_duplicates": True, "remove_orphans": True}, {"remove_identicals": True, "remove_orphans": True}, {}):
        try:
            w.compress_identical_objects(**kw)
            return
        except TypeError:
            continue
        except Exception:
            return


def _reader(path, pw=""):
    from pypdf import PdfReader
    r = PdfReader(path)
    if r.is_encrypted:
        if not pw or not r.decrypt(pw):
            raise ToolError(f"« {os.path.basename(path)} » est protégé : indique son mot de passe.")
    return r


def i_pdf(path):
    try:
        r = _reader(path)
        return {"info": f"{len(r.pages)} page{'s' if len(r.pages) > 1 else ''} · {size_txt(path)}"}
    except ToolError as e:
        return {"info": str(e)}
    except Exception:
        return {"info": ""}


@tool("pdf_pages", "Fusionner et diviser", "pdf", "Assemble des PDF, sépare les pages, garde ou tourne celles que tu veux.",
      accept=("pdf", "image"), per_file=False, inspect=i_pdf,
      fields=[F("mode", "Que faire ?", "seg", "merge", options=[["merge", "Fusionner"], ["split", "Une page par fichier"],
                                                                ["extract", "Garder certaines pages"]]),
              F("pages", "Pages", "text", "", placeholder="toutes, ou 1-3, 5, 8-", show={"mode": ["split", "extract"]}),
              F("rotate", "Tourner", "seg", "0", options=[["0", "Non"], ["90", "¼ de tour"], ["180", "½ tour"],
                                                          ["270", "¼ de tour à gauche"]])],
      note="Pour fusionner, range les fichiers dans l'ordre voulu. Les images sont ajoutées comme des pages.")
def t_pdf_pages(ctx, files, o):
    from pypdf import PdfWriter
    rot = int(o["rotate"])
    if o["mode"] == "merge":
        w = PdfWriter()
        ctx.n = 1
        for k, f in enumerate(files):
            ctx.step(100 * k / len(files), f"Ajout de {os.path.basename(f)}…")
            if kind_of(f) == "image":
                im = _open_img(f).convert("RGB")
                b = io.BytesIO()
                im.save(b, "PDF", resolution=150)
                b.seek(0)
                from pypdf import PdfReader
                r = PdfReader(b)
            else:
                r = _reader(f)
            for pg in r.pages:
                w.add_page(pg)
                if rot:
                    w.pages[-1].rotate(rot)
        out = ctx.out(files[0], "_fusionné", ".pdf")
        _dedupe(w)
        with open(out, "wb") as fh:
            w.write(fh)
        ctx.add(out)
        ctx.say(f"{len(w.pages)} pages dans un seul PDF.")
        return
    ctx.n = len(files)
    for i, f in enumerate(files):
        if i in ctx.job.done or kind_of(f) != "pdf":
            continue
        ctx.i = i
        r = _reader(f)
        sel = _pages(o["pages"], len(r.pages))
        if o["mode"] == "split":
            d = ctx.out_dir(f, "_pages")
            os.makedirs(d, exist_ok=True)
            for k, p in enumerate(sel):
                ctx.step(100 * k / max(1, len(sel)), f"Page {p + 1}…")
                w = PdfWriter()
                w.add_page(r.pages[p])
                if rot:
                    w.pages[0].rotate(rot)
                with open(os.path.join(d, f"page_{p + 1:03d}.pdf"), "wb") as fh:
                    w.write(fh)
            ctx.add(d)
        else:
            w = PdfWriter()
            for p in sel:
                w.add_page(r.pages[p])
                if rot:
                    w.pages[-1].rotate(rot)
            out = ctx.out(f, "_extrait", ".pdf")
            with open(out, "wb") as fh:
                w.write(fh)
            ctx.add(out)
        ctx.job.done.append(i)


@tool("pdf_compress", "Compresser un PDF", "pdf", "Allège un PDF pour l'envoyer par mail, sans le rendre flou à l'écran.",
      accept=("pdf",), inspect=i_pdf,
      fields=[F("level", "Pour", "seg", "mail", options=[["screen", "Écran (le plus léger)"], ["mail", "Mail"],
                                                         ["print", "Impression"]])])
def t_pdf_compress(ctx, f, o):
    from pypdf import PdfWriter
    maxpx, q = {"screen": (1100, 55), "mail": (1600, 68), "print": (2600, 82)}[o["level"]]
    r = _reader(f)
    w = PdfWriter(clone_from=r)
    n = len(w.pages)
    for k, page in enumerate(w.pages):
        ctx.step(90 * k / max(1, n), f"Page {k + 1} / {n}…")
        try:
            for img in page.images:
                try:
                    pil = img.image
                    if pil is None or min(pil.size) < 64:
                        continue
                    if max(pil.size) > maxpx:
                        pil.thumbnail((maxpx, maxpx), Image.LANCZOS)
                    if pil.mode not in ("RGB", "L"):
                        pil = pil.convert("RGB")
                    img.replace(pil, quality=q)
                except Exception:
                    continue
        except Exception:
            pass
        page.compress_content_streams(level=9)
    _dedupe(w)
    out = ctx.out(f, "_léger", ".pdf")
    with open(out, "wb") as fh:
        w.write(fh)
    a, b = os.path.getsize(f), os.path.getsize(out)
    if b >= a:
        shutil.copyfile(f, out)
        b = a
    ctx.add(out)
    ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), human_size(a), human_size(b), f"-{max(0, 100 - 100 * b / a):.0f} %"])
    ctx.job.report["tables"] = [{"title": "Résultat", "head": ["PDF", "Avant", "Après", "Gain"], "rows": ctx.job.report["_rows"]}]


@tool("pdf_protect", "Protéger", "pdf", "Ajoute ou retire un mot de passe sur un PDF.",
      accept=("pdf",),
      fields=[F("mode", "Que faire ?", "seg", "lock", options=[["lock", "Ajouter un mot de passe"], ["unlock", "Retirer le mot de passe"]]),
              F("pw", "Mot de passe", "password", ""),
              F("noprint", "Interdire l'impression et la copie", "toggle", False, show={"mode": "lock"})])
def t_pdf_protect(ctx, f, o):
    from pypdf import PdfWriter
    from pypdf.constants import UserAccessPermissions as P
    if not o["pw"]:
        raise ToolError("Indique un mot de passe.")
    if o["mode"] == "lock":
        r = _reader(f)
        w = PdfWriter(clone_from=r)
        perms = P.all()
        if o["noprint"]:
            perms = P(0) | P.R1 | P.R2 | P.FILL_FORM_FIELDS
        try:
            w.encrypt(user_password=o["pw"], owner_password=None, algorithm="AES-256", permissions_flag=perms)
        except Exception as e:
            raise ToolError(f"Chiffrement impossible : {e}")
        out = ctx.out(f, "_protégé", ".pdf")
    else:
        r = _reader(f, o["pw"])
        w = PdfWriter(clone_from=r)
        out = ctx.out(f, "_sans_mot_de_passe", ".pdf")
    with open(out, "wb") as fh:
        w.write(fh)
    ctx.add(out)


# ==========================================================================
# FICHIERS
# ==========================================================================
def _safe_target(dest, name):
    name = name.replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or any(p == ".." for p in name.split("/")):
        return None
    t = os.path.realpath(os.path.join(dest, name))
    return t if t == os.path.realpath(dest) or t.startswith(os.path.realpath(dest) + os.sep) else None


@tool("archive", "Archives", "files", "Crée ou ouvre des archives ZIP et 7z, avec ou sans mot de passe.",
      accept=("any",), per_file=False,
      fields=[F("mode", "Que faire ?", "seg", "create", options=[["create", "Créer une archive"], ["extract", "Extraire"]]),
              F("fmt", "Format", "seg", "zip", options=[["zip", "ZIP"], ["7z", "7z (plus petit)"]], show={"mode": "create"}),
              F("name", "Nom de l'archive", "text", "Archive", show={"mode": "create"}),
              F("pw", "Mot de passe (facultatif)", "password", ""),
              F("level", "Compression", "seg", "normal", options=[["fast", "Rapide"], ["normal", "Normale"], ["max", "Maximale"]],
                show={"mode": "create"})],
      note="Un ZIP avec mot de passe utilise le chiffrement AES : il s'ouvre avec Moby, 7-Zip ou WinRAR "
           "(l'explorateur Windows ne sait pas l'ouvrir).")
def t_archive(ctx, files, o):
    if o["mode"] == "create":
        name = re.sub(r'[\\/:*?"<>|]', "_", o["name"].strip() or "Archive")
        out = ctx.out(os.path.join(os.path.dirname(files[0]), name + "." + o["fmt"]), "", "." + o["fmt"])
        items = []
        for f in files:
            if os.path.isdir(f):
                for root, _, fs in os.walk(f):
                    for x in fs:
                        p = os.path.join(root, x)
                        items.append((p, os.path.relpath(p, os.path.dirname(f))))
            else:
                items.append((f, os.path.basename(f)))
        total = sum(os.path.getsize(p) for p, _ in items) or 1
        done = 0
        if o["fmt"] == "zip":
            import pyzipper
            lvl = {"fast": 1, "normal": 6, "max": 9}[o["level"]]
            kw = dict(compression=pyzipper.ZIP_DEFLATED, compresslevel=lvl)
            Z = pyzipper.AESZipFile if o["pw"] else pyzipper.ZipFile
            if o["pw"]:
                kw["encryption"] = pyzipper.WZ_AES
            with Z(out, "w", **kw) as z:
                if o["pw"]:
                    z.setpassword(o["pw"].encode("utf-8"))
                for p, arc in items:
                    ctx.step(100 * done / total, f"Ajout de {os.path.basename(p)}…")
                    z.write(p, arc)
                    done += os.path.getsize(p)
        else:
            import py7zr
            filters = [{"id": py7zr.FILTER_LZMA2, "preset": {"fast": 1, "normal": 5, "max": 9}[o["level"]]}]
            if o["pw"]:
                filters.append({"id": py7zr.FILTER_CRYPTO_AES256_SHA256})
            with py7zr.SevenZipFile(out, "w", password=o["pw"] or None, filters=filters, header_encryption=bool(o["pw"])) as z:
                for p, arc in items:
                    ctx.step(100 * done / total, f"Ajout de {os.path.basename(p)}…")
                    z.write(p, arc)
                    done += os.path.getsize(p)
        ctx.add(out)
        ctx.table("Archive", ["Fichiers", "Avant", "Après"], [[str(len(items)), human_size(total), size_txt(out)]])
        return
    ctx.n = len(files)
    for i, f in enumerate(files):
        if i in ctx.job.done:
            continue
        ctx.i = i
        dest = ctx.out_dir(f if not f.lower().endswith((".tar.gz", ".tar.bz2", ".tar.xz")) else f.rsplit(".", 1)[0], "")
        os.makedirs(dest, exist_ok=True)
        low = f.lower()
        n = 0
        try:
            if low.endswith(".zip"):
                import pyzipper
                with pyzipper.AESZipFile(f) as z:
                    if o["pw"]:
                        z.setpassword(o["pw"].encode("utf-8"))
                    names = z.infolist()
                    for k, info in enumerate(names):
                        ctx.step(100 * k / max(1, len(names)), "Extraction…")
                        t = _safe_target(dest, info.filename)
                        if not t:
                            continue
                        if info.is_dir():
                            os.makedirs(t, exist_ok=True)
                            continue
                        os.makedirs(os.path.dirname(t), exist_ok=True)
                        with z.open(info) as src, open(t, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        n += 1
            elif low.endswith(".7z"):
                import py7zr
                with py7zr.SevenZipFile(f, "r", password=o["pw"] or None) as z:
                    names = [x for x in z.getnames() if _safe_target(dest, x)]
                    ctx.step(10, "Extraction…")
                    z.extract(path=dest, targets=names)
                    n = len(names)
            else:
                with tarfile.open(f) as t:
                    members = [m for m in t.getmembers() if _safe_target(dest, m.name) and (m.isfile() or m.isdir())]
                    t.extractall(dest, members=members, filter="data")
                    n = len(members)
        except RuntimeError as e:
            if "password" in str(e).lower() or "encrypted" in str(e).lower():
                raise ToolError("Cette archive a un mot de passe : indique-le, puis relance.")
            raise
        except Exception as e:
            if "password" in str(e).lower():
                raise ToolError("Mot de passe manquant ou incorrect.")
            raise
        ctx.add(dest)
        ctx.job.done.append(i)
        ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), str(n), os.path.basename(dest)])
        ctx.job.report["tables"] = [{"title": "Extraction", "head": ["Archive", "Fichiers", "Dossier"], "rows": ctx.job.report["_rows"]}]


def _font_name(path):
    try:
        from fontTools.ttLib import TTFont
        f = TTFont(path, lazy=True)
        return f["name"].getDebugName(4) or os.path.splitext(os.path.basename(path))[0]
    except Exception:
        return os.path.splitext(os.path.basename(path))[0]


def i_font(path):
    try:
        from fontTools.ttLib import TTFont
        f = TTFont(path, lazy=True)
        nm = f["name"]
        rows = [["Nom", nm.getDebugName(4) or ""], ["Famille", nm.getDebugName(1) or ""], ["Style", nm.getDebugName(2) or ""],
                ["Version", (nm.getDebugName(5) or "").replace("Version ", "")], ["Glyphes", str(f["maxp"].numGlyphs)],
                ["Taille", size_txt(path)]]
        return {"table": {"title": os.path.basename(path), "head": ["Info", "Valeur"], "rows": [r for r in rows if r[1]]}}
    except Exception as e:
        return {"info": f"Police illisible : {e}"}


@tool("fonts", "Polices", "files", "Convertit (TTF, OTF, WOFF, WOFF2), allège pour le web, ou installe une police.",
      accept=("font",), inspect=i_font,
      fields=[F("mode", "Que faire ?", "seg", "convert", options=[["convert", "Convertir"], ["subset", "Alléger (latin)"],
                                                                  ["install", "Installer sur ce PC"]]),
              F("fmt", "Format", "seg", "woff2", options=[["woff2", "WOFF2 (web)"], ["woff", "WOFF"], ["ttf", "TTF / OTF"]],
                show={"mode": ["convert", "subset"]})])
def t_fonts(ctx, f, o):
    from fontTools.ttLib import TTFont
    if o["mode"] == "install":
        name = _font_name(f)
        if IS_WIN:
            d = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")
        elif IS_MAC:
            d = os.path.expanduser("~/Library/Fonts")
        else:
            d = os.path.expanduser("~/.local/share/fonts")
        os.makedirs(d, exist_ok=True)
        src = f
        if f.lower().endswith((".woff", ".woff2")):
            ft = TTFont(f)
            ft.flavor = None
            src = os.path.join(tempfile.mkdtemp(prefix="moby_"), os.path.splitext(os.path.basename(f))[0] +
                               (".otf" if "CFF " in ft else ".ttf"))
            ft.save(src)
        dst = os.path.join(d, os.path.basename(src))
        shutil.copyfile(src, dst)
        if IS_WIN:
            import winreg
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows NT\CurrentVersion\Fonts") as k:
                winreg.SetValueEx(k, f"{name} ({'OpenType' if dst.lower().endswith('.otf') else 'TrueType'})", 0,
                                  winreg.REG_SZ, dst)
            try:
                import ctypes
                ctypes.windll.gdi32.AddFontResourceW(dst)
                ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001D, 0, 0, 0, 1000, None)
            except Exception:
                pass
        ctx.job.report.setdefault("_rows", []).append([name, "installée"])
        ctx.job.report["tables"] = [{"title": "Installation", "head": ["Police", ""], "rows": ctx.job.report["_rows"]}]
        ctx.say("Les logiciels déjà ouverts verront la police après redémarrage.")
        return
    ft = TTFont(f)
    if o["mode"] == "subset":
        from fontTools import subset
        opts = subset.Options()
        opts.layout_features = ["*"]
        opts.name_IDs = ["*"]
        opts.notdef_outline = True
        sub = subset.Subsetter(opts)
        uni = list(range(0x20, 0x7F)) + list(range(0xA0, 0x250)) + list(range(0x2000, 0x2070)) + [0x20AC, 0x2122, 0x2212]
        sub.populate(unicodes=uni)
        ctx.step(30, "Allègement…")
        sub.subset(ft)
    flavor = None if o["fmt"] == "ttf" else o["fmt"]
    ft.flavor = flavor
    ext = "." + o["fmt"] if flavor else (".otf" if "CFF " in ft else ".ttf")
    out = ctx.out(f, "_latin" if o["mode"] == "subset" else "", ext)
    ft.save(out)
    ctx.add(out)
    ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), size_txt(f), os.path.basename(out), size_txt(out)])
    ctx.job.report["tables"] = [{"title": "Résultat", "head": ["Police", "Avant", "Fichier", "Après"], "rows": ctx.job.report["_rows"]}]


def _dhash(path):
    im = Image.open(path)
    im.draft("L", (64, 64))
    im = im.convert("L").resize((9, 8), Image.LANCZOS)
    px = list(im.getdata())
    v = 0
    for r in range(8):
        for c in range(8):
            v = (v << 1) | (px[r * 9 + c] > px[r * 9 + c + 1])
    return v


@tool("duplicates", "Doublons", "files", "Trouve les fichiers en double (et les photos presque identiques) dans un dossier.",
      kind="folder", per_file=False, button="Chercher",
      fields=[F("similar", "Repérer aussi les photos presque identiques", "toggle", True),
              F("action", "Ensuite", "seg", "report", options=[["report", "Juste me montrer"],
                                                               ["move", "Déplacer les doublons dans « _doublons »"]])],
      note="Rien n'est jamais supprimé : au pire, les doublons sont déplacés dans un dossier « _doublons ».")
def t_duplicates(ctx, files, o):
    root = files[0]
    if not os.path.isdir(root):
        raise ToolError("Choisis un dossier.")
    ctx.step(1, "Inventaire du dossier…")
    allf = []
    for r, ds, fs in os.walk(root):
        ds[:] = [d for d in ds if d not in ("_doublons",) and not d.startswith(".")]
        for x in fs:
            p = os.path.join(r, x)
            try:
                allf.append((p, os.path.getsize(p)))
            except OSError:
                pass
        if len(allf) > 200_000:
            break
    by_size = {}
    for p, s in allf:
        if s > 0:
            by_size.setdefault(s, []).append(p)
    cands = [ps for ps in by_size.values() if len(ps) > 1]
    groups = []
    total = sum(len(ps) for ps in cands) or 1
    k = 0
    for ps in cands:
        by_h = {}
        for p in ps:
            k += 1
            if k % 20 == 0:
                ctx.step(5 + 60 * k / total, f"Comparaison… ({k}/{total})")
            try:
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                        h.update(chunk)
                by_h.setdefault(h.hexdigest(), []).append(p)
            except OSError:
                pass
        groups += [("identiques", g) for g in by_h.values() if len(g) > 1]
    if o["similar"]:
        exact = {p for _, g in groups for p in g[1:]}
        imgs = [p for p, s in allf if kind_of(p) == "image" and p not in exact and s > 10_000][:20000]
        hashes = []
        for j, p in enumerate(imgs):
            if j % 25 == 0:
                ctx.step(65 + 30 * j / max(1, len(imgs)), f"Photos semblables… ({j}/{len(imgs)})")
            try:
                hashes.append((p, _dhash(p)))
            except Exception:
                pass
        used = set()
        for a in range(len(hashes)):
            if hashes[a][0] in used:
                continue
            grp = [hashes[a][0]]
            for b in range(a + 1, len(hashes)):
                if hashes[b][0] not in used and bin(hashes[a][1] ^ hashes[b][1]).count("1") <= 4:
                    grp.append(hashes[b][0])
                    used.add(hashes[b][0])
            if len(grp) > 1:
                used.add(hashes[a][0])
                groups.append(("semblables", grp))
    rows, moved, gain = [], 0, 0
    for n_, (typ, g) in enumerate(groups, 1):
        g.sort(key=lambda p: (os.path.getmtime(p), len(p)))
        for j, p in enumerate(g):
            rows.append([str(n_), typ, os.path.relpath(p, root), size_txt(p), "garde" if j == 0 else "doublon"])
            if j:
                gain += os.path.getsize(p)
        if o["action"] == "move":
            for p in g[1:]:
                dst = os.path.join(root, "_doublons", os.path.relpath(p, root))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if not os.path.exists(dst):
                    shutil.move(p, dst)
                    moved += 1
    ctx.table(f"{len(groups)} groupe{'s' if len(groups) > 1 else ''}", ["Groupe", "Type", "Fichier", "Taille", ""], rows[:3000])
    ctx.say(f"{len(allf)} fichiers examinés · {len(groups)} groupes de doublons · {human_size(gain)} récupérables"
            + (f" · {moved} déplacés dans « _doublons »" if moved else ""))
    if moved:
        ctx.add(os.path.join(root, "_doublons"))


def _rename_plan(files, o):
    plan, seen = [], set()
    for i, f in enumerate(files):
        d, base = os.path.split(f)
        name, ext = os.path.splitext(base)
        pat = o["pattern"].strip() or "{nom}"
        n = int(o["start"]) + i
        try:
            date = time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(f)))
        except OSError:
            date = ""
        new = pat.replace("{nom}", name).replace("{n}", str(n).zfill(int(o["digits"]))).replace("{date}", date)
        if o["find"]:
            new = new.replace(o["find"], o["repl"])
        new = {"lower": new.lower(), "upper": new.upper()}.get(o["case"], new)
        new = re.sub(r'[\\/:*?"<>|]', "_", new).strip() or name
        target = os.path.join(d, new + ext.lower() if o["case"] == "lower" else new + ext)
        k = 2
        while (os.path.exists(target) and os.path.normcase(target) != os.path.normcase(f)) or os.path.normcase(target) in seen:
            target = os.path.join(d, f"{new} ({k}){ext}")
            k += 1
        seen.add(os.path.normcase(target))
        plan.append((f, target))
    return plan


def p_rename(files, o):
    return {"head": ["Avant", "Après"], "rows": [[os.path.basename(a), os.path.basename(b)] for a, b in _rename_plan(files, o)[:500]]}


@tool("rename", "Renommer en lot", "files", "Renomme plein de fichiers d'un coup : numéros, dates, rechercher-remplacer.",
      accept=("any",), per_file=False, preview=p_rename, button="Renommer",
      fields=[F("pattern", "Modèle de nom", "text", "{nom}", placeholder="{nom}  {n}  {date}"),
              F("start", "Premier numéro", "number", 1, min=0, max=999999, step=1),
              F("digits", "Chiffres", "number", 3, min=1, max=8, step=1),
              F("find", "Rechercher", "text", ""),
              F("repl", "Remplacer par", "text", ""),
              F("case", "Majuscules", "seg", "keep", options=[["keep", "Garder"], ["lower", "minuscules"], ["upper", "MAJUSCULES"]])],
      note="{nom} = nom actuel · {n} = numéro · {date} = date du fichier. L'aperçu se met à jour en direct.")
def t_rename(ctx, files, o):
    plan = _rename_plan(files, o)
    log = []
    for k, (a, b) in enumerate(plan):
        ctx.step(100 * k / len(plan), "Renommage…")
        if os.path.normcase(a) != os.path.normcase(b) or a != b:
            os.replace(a, b) if os.path.normcase(a) == os.path.normcase(b) else os.rename(a, b)
            log.append([os.path.basename(a), os.path.basename(b)])
            ctx.add(b)
    ctx.table("Renommés", ["Avant", "Après"], log[:3000])
    ctx.say(f"{len(log)} fichier{'s' if len(log) > 1 else ''} renommé{'s' if len(log) > 1 else ''}.")
    ctx.job.files = [b for _, b in plan]


@tool("hash", "Vérifier un fichier", "files", "Calcule l'empreinte (SHA-256, MD5) pour vérifier qu'un fichier est intact.",
      accept=("any",), button="Calculer",
      fields=[F("algo", "Empreinte", "seg", "sha256", options=[["sha256", "SHA-256"], ["sha1", "SHA-1"], ["md5", "MD5"]]),
              F("expect", "Empreinte attendue (facultatif)", "text", "", placeholder="colle-la ici pour comparer")])
def t_hash(ctx, f, o):
    h = hashlib.new(o["algo"])
    size = os.path.getsize(f) or 1
    done = 0
    with open(f, "rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            h.update(chunk)
            done += len(chunk)
            ctx.step(100 * done / size, "Calcul…")
    hx = h.hexdigest()
    exp = re.sub(r"\s", "", o["expect"]).lower()
    verdict = "" if not exp else ("✓ identique" if exp == hx else "✗ différent")
    ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), hx, verdict])
    ctx.job.report["tables"] = [{"title": o["algo"].upper(), "head": ["Fichier", "Empreinte", "Comparaison"], "rows": ctx.job.report["_rows"]}]


# ==========================================================================
# 3D
# ==========================================================================
def _mesh(path):
    import trimesh
    m = trimesh.load(path, force="mesh", process=True)
    if m is None or getattr(m, "faces", None) is None or len(m.faces) == 0:
        raise ToolError("Aucun maillage lisible dans ce fichier.")
    return m


@tool("mesh_convert", "Convertir", "3d", "STL, OBJ, PLY, GLB, 3MF : passe d'un format 3D à l'autre.",
      accept=("3d",),
      fields=[F("fmt", "Convertir en", "seg", "stl", options=[["stl", "STL"], ["3mf", "3MF"], ["obj", "OBJ"],
                                                              ["ply", "PLY"], ["glb", "GLB"]])])
def t_mesh_convert(ctx, f, o):
    ctx.step(20, "Lecture…")
    m = _mesh(f)
    out = ctx.out(f, "" if not f.lower().endswith("." + o["fmt"]) else "_converti", "." + o["fmt"])
    ctx.step(60, "Écriture…")
    m.export(out)
    ctx.add(out)


@tool("mesh_repair", "Réparer", "3d", "Bouche les trous, remet les faces dans le bon sens, nettoie le maillage.",
      accept=("3d",))
def t_mesh_repair(ctx, f, o):
    import trimesh
    ctx.step(10, "Lecture…")
    m = _mesh(f)
    before = (m.is_watertight, len(m.faces))
    ctx.step(40, "Réparation…")
    m.merge_vertices()
    m.update_faces(m.nondegenerate_faces())
    m.update_faces(m.unique_faces())
    m.remove_unreferenced_vertices()
    trimesh.repair.fix_normals(m)
    trimesh.repair.fill_holes(m)
    trimesh.repair.fix_winding(m)
    out = ctx.out(f, "_réparé")
    m.export(out)
    ctx.add(out)
    ok = lambda b: "oui" if b else "non"
    ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), ok(before[0]), ok(m.is_watertight), f"{before[1]} → {len(m.faces)}"])
    ctx.job.report["tables"] = [{"title": "Réparation", "head": ["Fichier", "Étanche avant", "Étanche après", "Faces"],
                                 "rows": ctx.job.report["_rows"]}]


@tool("mesh_simplify", "Simplifier", "3d", "Réduit le nombre de polygones (fichier plus léger, logiciel plus fluide).",
      accept=("3d",),
      fields=[F("keep", "Garder", "seg", "50", options=[["75", "75 %"], ["50", "50 %"], ["25", "25 %"], ["10", "10 %"]])])
def t_mesh_simplify(ctx, f, o):
    ctx.step(10, "Lecture…")
    m = _mesh(f)
    n0 = len(m.faces)
    ctx.step(40, "Simplification…")
    target = max(4, int(n0 * int(o["keep"]) / 100))
    try:
        s = m.simplify_quadric_decimation(face_count=target)
    except Exception as e:
        raise ToolError(f"Simplification impossible : {e}")
    out = ctx.out(f, f"_{o['keep']}pc")
    s.export(out)
    ctx.add(out)
    ctx.table("Résultat", ["Fichier", "Faces avant", "Faces après"], [[os.path.basename(f), str(n0), str(len(s.faces))]])


DENS = {"pla": 1.24, "petg": 1.27, "abs": 1.04, "asa": 1.07, "tpu": 1.21, "resin": 1.15}


@tool("mesh_measure", "Mesures", "3d", "Dimensions, volume, poids et longueur de filament estimés pour l'impression.",
      accept=("3d",), button="Mesurer",
      fields=[F("mat", "Matière", "seg", "pla", options=[["pla", "PLA"], ["petg", "PETG"], ["abs", "ABS"], ["asa", "ASA"],
                                                         ["tpu", "TPU"], ["resin", "Résine"]]),
              F("infill", "Remplissage (%)", "number", 15, min=0, max=100, step=5),
              F("walls", "Épaisseur des parois (mm)", "number", 1.2, min=0.4, max=5, step=0.1)],
      note="Les unités du fichier sont lues comme des millimètres (normal pour STL et 3MF).")
def t_mesh_measure(ctx, f, o):
    m = _mesh(f)
    ext = m.extents
    vol = abs(m.volume) / 1000.0 if m.is_watertight else None
    area = m.area / 100.0
    rows = [["Dimensions", f"{ext[0]:.1f} × {ext[1]:.1f} × {ext[2]:.1f} mm"], ["Surface", f"{area:.1f} cm²"],
            ["Faces", f"{len(m.faces):,}".replace(",", " ")], ["Étanche", "oui" if m.is_watertight else "non (volume approximatif)"]]
    if vol is None:
        vol = abs(m.convex_hull.volume) / 1000.0 * 0.6
    rows.insert(1, ["Volume", f"{vol:.1f} cm³"])
    shell = min(vol, area * float(o["walls"]) / 10.0)
    printed = shell + max(0.0, vol - shell) * float(o["infill"]) / 100.0
    d = DENS[o["mat"]]
    g = printed * d
    rows.append(["Poids estimé", f"{g:.0f} g ({o['mat'].upper()}, {o['infill']:g} % de remplissage)"])
    if o["mat"] != "resin":
        meters = printed / (math.pi * 0.0875 ** 2) / 100.0
        rows.append(["Filament 1,75 mm", f"{meters:.1f} m"])
    ctx.table(os.path.basename(f), ["Mesure", "Valeur"], rows)


# ==========================================================================
# UTILITAIRES
# ==========================================================================
@tool("qr", "QR codes", "utils", "Crée un QR code (lien, texte, Wi-Fi) ou lis ceux d'une image.",
      accept=("image",), kind="optional", per_file=False,
      fields=[F("mode", "Que faire ?", "seg", "create", options=[["create", "Créer"], ["read", "Lire une image"]]),
              F("kind", "Contenu", "seg", "text", options=[["text", "Lien ou texte"], ["wifi", "Wi-Fi"]], show={"mode": "create"}),
              F("text", "Lien ou texte", "textarea", "", placeholder="https://volyma.fr", show={"mode": "create", "kind": "text"}),
              F("ssid", "Nom du Wi-Fi", "text", "", show={"mode": "create", "kind": "wifi"}),
              F("wpw", "Mot de passe du Wi-Fi", "password", "", show={"mode": "create", "kind": "wifi"}),
              F("fmt", "Format", "seg", "png", options=[["png", "PNG"], ["svg", "SVG (vectoriel, pour l'impression)"]],
                show={"mode": "create"}),
              F("color", "Couleur", "color", "#14113a", show={"mode": "create"}),
              F("_dir", "Dossier de sortie", "dir", "", show={"mode": "create"})])
def t_qr(ctx, files, o):
    if o["mode"] == "read":
        if not files:
            raise ToolError("Ajoute une image contenant un QR code.")
        import zxingcpp
        rows = []
        for f in files:
            res = zxingcpp.read_barcodes(_open_img(f).convert("RGB"))
            for r in res:
                rows.append([os.path.basename(f), r.format.name if hasattr(r.format, "name") else str(r.format), r.text])
            if not res:
                rows.append([os.path.basename(f), "", "aucun code trouvé"])
        ctx.table("Codes lus", ["Image", "Type", "Contenu"], rows)
        return
    import qrcode
    if o["kind"] == "wifi":
        if not o["ssid"]:
            raise ToolError("Indique le nom du Wi-Fi.")
        esc = lambda s: re.sub(r'([\\;,:"])', r"\\\1", s)
        data = f"WIFI:T:{'WPA' if o['wpw'] else 'nopass'};S:{esc(o['ssid'])};P:{esc(o['wpw'])};;"
        base = "QR_wifi_" + re.sub(r"\W+", "_", o["ssid"])[:30]
    else:
        data = o["text"].strip()
        if not data:
            raise ToolError("Écris le lien ou le texte à mettre dans le QR code.")
        base = "QR_" + re.sub(r"\W+", "_", re.sub(r"^https?://(www\.)?", "", data))[:40].strip("_")
    folder = o.get("_dir") or os.path.join(O.Config().get("download_dir") or os.path.expanduser("~"), "QR codes")
    os.makedirs(folder, exist_ok=True)
    out = ctx.out(os.path.join(folder, base + "." + o["fmt"]), "", "." + o["fmt"], folder=folder)
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4, box_size=20)
    q.add_data(data)
    q.make(fit=True)
    if o["fmt"] == "svg":
        import qrcode.image.svg
        img = q.make_image(image_factory=qrcode.image.svg.SvgPathImage)
        svg = img.to_string(encoding="unicode").replace('fill="#000000"', f'fill="{o["color"]}"')
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(svg)
    else:
        img = q.make_image(fill_color=o["color"], back_color="white").convert("RGB")
        img.save(out)
    ctx.add(out)


# ==========================================================================
# Exécution
# ==========================================================================
class ToolRunner:
    """Une tâche à la fois (les outils utilisent déjà tout le processeur), les autres attendent leur tour."""

    def __init__(self):
        self.jobs = []
        self.lock = threading.Lock()
        self.wake = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def add(self, job):
        with self.lock:
            self.jobs.append(job)
        self.wake.set()
        return job

    def get(self, jid):
        return next((j for j in self.jobs if j.id == jid), None)

    def _loop(self):
        while True:
            self.wake.wait(1.0)
            self.wake.clear()
            job = next((j for j in self.jobs if j.state == "queued"), None)
            if job and not any(j.state in ("running", "paused") for j in self.jobs):
                self._run(job)

    def _run(self, job):
        t = TOOLS[job.tid]
        job.state, job.status, job.error, job.cancel, job.keep, job.paused = "running", "Démarrage…", "", False, False, False
        ctx = Ctx(job, self)
        try:
            if t["per_file"]:
                ctx.n = len(job.files)
                for i, f in enumerate(job.files):
                    if i in job.done:
                        continue
                    ctx.i = i
                    ctx.step(0, f"{os.path.basename(f)}…" if ctx.n > 1 else "En cours…")
                    t["run"](ctx, f, job.opts)
                    job.done.append(i)
            else:
                t["run"](ctx, job.files, job.opts)
            job.state, job.progress = "done", 100.0
            nout = len(job.outputs)
            job.status = job.report.get("summary") or ("Terminé" + (f" · {nout} fichier{'s' if nout > 1 else ''} créé{'s' if nout > 1 else ''}" if nout else ""))
        except Later:
            job.state, job.status = "stopped", "Mis de côté — reprends quand tu veux"
        except Stop:
            job.state, job.status = "cancelled", "Annulé"
        except ToolError as e:
            job.state, job.error, job.status = "error", str(e), str(e)
        except Exception as e:
            log_error(f"outil {job.tid}: {e!r}")
            job.state, job.error, job.status = "error", f"Erreur : {e}", f"Erreur : {e}"
        finally:
            job.proc = None
            self.wake.set()

    def action(self, job, action):
        if action == "pause" and job.state == "running":
            job.paused = True
            job.state = "paused"
            suspend_tree(job.proc, True)
        elif action == "resume":
            if job.state == "paused":
                job.paused = False
                job.state = "running"
                suspend_tree(job.proc, False)
            elif job.state in ("stopped", "error", "cancelled"):
                if job.state != "stopped":
                    job.done, job.outputs = [], []
                    job.report = {"summary": "", "tables": []}
                job.state, job.status, job.progress = "queued", "En attente", 100.0 * len(job.done) / max(1, len(job.files))
                self.wake.set()
        elif action in ("stop", "cancel"):
            if job.state == "queued" or (job.state == "stopped" and action == "cancel"):
                job.state, job.status = ("stopped", "Mis de côté — reprends quand tu veux") if action == "stop" else ("cancelled", "Annulé")
            elif job.state in ("running", "paused"):
                job.keep = action == "stop"
                job.cancel = True
                if job.paused:
                    suspend_tree(job.proc, False)
                    job.paused = False
                kill_tree(job.proc)
        elif action == "retry":
            self.action(job, "resume")
        elif action == "clear" and job.state in ("done", "error", "cancelled"):
            self.jobs.remove(job)

    def clear_finished(self):
        with self.lock:
            self.jobs = [j for j in self.jobs if j.state not in ("done", "error", "cancelled")]

    def shutdown(self):
        for j in self.jobs:
            if j.state in ("running", "paused"):
                self.action(j, "stop")
        t0 = time.time()
        while any(j.state in ("running", "paused") for j in self.jobs) and time.time() - t0 < 6:
            time.sleep(0.2)

    def saved(self):
        return [j.to_dict() for j in self.jobs if j.state in ("queued", "running", "paused", "stopped") and j.tid not in ("erase", "sub_editor")]


# --------------------------------------------------------------------------
# Recettes : plusieurs outils enchaînés, chaque résultat passe à l'étape suivante
# --------------------------------------------------------------------------
RECIPES_FILE = os.path.join(O.DEP_DIR, "recettes.json")
RECIPES = {}
NOT_IN_RECIPES = {"sub_editor", "erase", "duplicates", "hash", "audio_bpm", "mesh_measure", "qr", "tidy", "rename", "archive",
                  "image_meta", "ocr"}


def recipe_tools():
    """Outils qu'on peut mettre dans une recette (ceux qui prennent des fichiers et en créent, sans fichier à choisir en plus)."""
    return [t["id"] for t in TOOLS.values() if t["kind"] == "files" and t["id"] not in NOT_IN_RECIPES and not t["id"].startswith("r_")
            and t["per_file"] and not any(f["type"] in ("file", "password") for f in t["fields"])]


def _accepts(t, path):
    if "any" in t["accept"]:
        return True
    e = os.path.splitext(path)[1].lower()
    return any(e in EXT.get(a, ()) for a in t["accept"])


class _StepCtx(Ctx):
    """Contexte d'une étape : l'avancement et les contrôles remontent à la tâche de la recette."""

    def __init__(self, outer, si, ns):
        super().__init__(outer.job, outer.runner)
        self.outer, self.si, self.ns = outer, si, ns

    def check(self):
        self.outer.check()

    def step(self, p, status=None):
        frac = (self.i + max(0.0, min(100.0, p)) / 100.0) / max(1, self.n)
        name = TOOLS[self.tid]["name"] if getattr(self, "tid", None) in TOOLS else ""
        self.outer.step((self.si + frac) / max(1, self.ns) * 100,
                        f"Étape {self.si + 1}/{self.ns} · {name}" + (f" · {status}" if status else ""))


def _run_recipe(rid, ctx, f, o):
    r = RECIPES.get(rid)
    if not r:
        raise ToolError("Cette recette n'existe plus.")
    steps = [s for s in r["steps"] if s.get("tid") in TOOLS]
    if not steps:
        raise ToolError("La recette est vide.")
    job = ctx.job
    current = [f]
    made = []                                   # fichiers créés aux étapes intermédiaires
    first_out = len(job.outputs)
    for si, st in enumerate(steps):
        t = TOOLS[st["tid"]]
        opts = clean_opts(t, st.get("opts"))
        if job.opts.get("_dir"):
            opts["_dir"] = job.opts["_dir"]
        inputs = [p for p in current if _accepts(t, p)]
        if not inputs:
            raise ToolError(f"Étape {si + 1} ({t['name']}) : le fichier de l'étape précédente ne lui convient pas.")
        sc = _StepCtx(ctx, si, len(steps))
        sc.tid = st["tid"]
        before = len(job.outputs)
        sc.n = len(inputs)
        job.report["summary"] = ""
        for i, p in enumerate(inputs):
            sc.i = i
            sc.step(0)
            t["run"](sc, p, opts)
        new = [p for p in job.outputs[before:] if os.path.exists(p)]
        if si < len(steps) - 1 and new:
            made += new
            current = new
        elif si == len(steps) - 1:
            current = new or current
    if not r.get("keep"):
        for p in made:
            if p not in current and os.path.isfile(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        job.outputs[first_out:] = [p for p in current if p != f]


def _register(rid, r):
    steps = [s for s in r.get("steps", []) if s.get("tid") in TOOLS]
    first = TOOLS[steps[0]["tid"]] if steps else None
    names = " → ".join(TOOLS[s["tid"]]["name"] for s in steps) or "aucune étape"
    TOOLS["r_" + rid] = dict(id="r_" + rid, name=r.get("name") or "Recette", family="utils", desc=names,
                             accept=list(first["accept"]) if first else ["any"], multi=True, fields=[], kind="files",
                             per_file=True, note="Recette : " + names + ("" if r.get("keep") else
                                                                         ". Seul le résultat final est gardé."),
                             min_files=1, run=lambda ctx, f, o, _rid=rid: _run_recipe(_rid, ctx, f, o),
                             inspect=None, preview=None, button="Lancer la recette", recipe=True)


def load_recipes():
    global RECIPES
    try:
        with open(RECIPES_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        RECIPES = {str(k)[:20]: v for k, v in data.items() if isinstance(v, dict)}
    except Exception:
        RECIPES = {}
    for k in [k for k in TOOLS if k.startswith("r_")]:
        del TOOLS[k]
    for rid, r in RECIPES.items():
        _register(rid, r)


def save_recipe(rec):
    """rec = {id?, name, keep, steps: [{tid, opts}]} venant de l'interface : tout est revérifié."""
    rec = rec if isinstance(rec, dict) else {}
    rid = re.sub(r"[^a-z0-9]", "", str(rec.get("id") or ""))[:12] or format(int(time.time() * 1000) % 36 ** 8, "x")
    allowed = set(recipe_tools())
    steps = []
    for s in (rec.get("steps") or [])[:12]:
        if isinstance(s, dict) and s.get("tid") in allowed:
            o = clean_opts(TOOLS[s["tid"]], s.get("opts"))
            for fld in TOOLS[s["tid"]]["fields"]:
                if fld["type"] in ("file", "dir", "password"):
                    o[fld["key"]] = ""                  # pas de chemin ni de mot de passe enregistré dans une recette
            steps.append({"tid": s["tid"], "opts": o})
    if not steps:
        return {"ok": False, "text": "Ajoute au moins une étape."}
    name = " ".join(str(rec.get("name") or "").split())[:60] or "Ma recette"
    RECIPES[rid] = {"name": name, "keep": bool(rec.get("keep")), "steps": steps}
    _write_recipes()
    _register(rid, RECIPES[rid])
    return {"ok": True, "id": rid}


def delete_recipe(rid):
    rid = str(rid)[:20]
    if rid in RECIPES:
        del RECIPES[rid]
        TOOLS.pop("r_" + rid, None)
        _write_recipes()
        return True
    return False


def _write_recipes():
    os.makedirs(O.DEP_DIR, exist_ok=True)
    tmp = RECIPES_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(RECIPES, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, RECIPES_FILE)
