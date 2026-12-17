"""Moby — outils ajoutés en décembre 2026 : proxys de montage, synchro son/image, palette de couleurs,
pack d'icônes, mots de passe Wi-Fi."""
import os
import re
import json
import shutil
import struct
import tempfile
import subprocess

import outils as O
from outils import IS_WIN, IS_MAC, log_error, ffmpeg_exe
import tools as T
from tools import tool, F, ToolError, vinfo, probe

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:       # pragma: no cover
    Image = None


# ==========================================================================
# PROXYS DE MONTAGE
# ==========================================================================
_PROXY_CODEC = {
    "prores": (["-c:v", "prores_ks", "-profile:v", "0", "-vendor", "apl0", "-pix_fmt", "yuv422p10le"], ".mov"),
    "dnxhr": (["-c:v", "dnxhd", "-profile:v", "dnxhr_lb", "-pix_fmt", "yuv422p"], ".mov"),
    "h264": (None, ".mov"),
}


def _proxy_h264():
    if IS_WIN and O.encoder_ok("h264_nvenc"):
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "24", "-b:v", "0", "-g", "12",
                "-bf", "0", "-pix_fmt", "yuv420p"]
    if IS_MAC and O.encoder_ok("h264_videotoolbox"):
        return ["-c:v", "h264_videotoolbox", "-q:v", "55", "-g", "12", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-g", "12", "-bf", "0", "-pix_fmt", "yuv420p"]


def _timecode(path):
    """Timecode de départ d'un rush (caméras pro, enregistreurs), pour que le proxy tombe au même endroit."""
    ffp = O.FFPROBE if os.path.exists(O.FFPROBE) else shutil.which("ffprobe")
    if not ffp:
        return ""
    try:
        d = json.loads(O.run([ffp, "-v", "error", "-show_entries", "format_tags=timecode:stream_tags=timecode",
                              "-of", "json", path], timeout=30).stdout or "{}")
        for src in [d.get("format", {})] + d.get("streams", []):
            tc = (src.get("tags") or {}).get("timecode")
            if tc and re.fullmatch(r"\d\d:\d\d:\d\d[:;]\d\d", tc):
                return tc
    except Exception:
        pass
    return ""


@tool("proxy", "Proxys de montage", "video",
      "Des copies légères de tes rushes pour monter en 4K sans ramer (DaVinci, Premiere, Final Cut).",
      accept=("video",),
      fields=[F("codec", "Format", "seg", "prores", options=[["prores", "ProRes Proxy (le plus fluide)"],
                                                              ["dnxhr", "DNxHR LB"], ["h264", "H.264 (le plus léger)"]]),
              F("size", "Taille", "seg", "half", options=[["half", "Moitié"], ["quarter", "Quart"], ["1080", "1080p"],
                                                          ["720", "720p"]])],
      note="Les proxys gardent le même nom que les rushes, dans un dossier « Proxy » à côté d'eux : DaVinci Resolve les "
           "retrouve tout seul (clic droit sur les médias → « Lier les médias proxy », puis choisir le dossier Proxy). "
           "Le son, le minutage et les métadonnées sont gardés.")
def t_proxy(ctx, f, o):
    inf = vinfo(f)
    if not inf["has_video"] or not inf["w"]:
        raise ToolError("Pas d'image dans ce fichier.")
    w, h = inf["w"], inf["h"]
    if o["size"] == "half":
        vf = "scale=trunc(iw/4)*2:trunc(ih/4)*2"
    elif o["size"] == "quarter":
        vf = "scale=trunc(iw/8)*2:trunc(ih/8)*2"
    else:
        short = int(o["size"])
        vf = (f"scale=-2:{short}" if w >= h else f"scale={short}:-2") if min(w, h) > short else "null"
    args, ext = _PROXY_CODEC[o["codec"]]
    if args is None:
        args = _proxy_h264()
    folder = os.path.join(os.path.dirname(f), "Proxy")
    os.makedirs(folder, exist_ok=True)
    base = os.path.splitext(os.path.basename(f))[0]
    out = os.path.join(folder, base + ext)      # même nom que le rush (sinon le logiciel de montage ne le relie pas) :
                                                # un ancien proxy du même rush est remplacé
    # toutes les pistes son, en PCM (lecture instantanée au montage) ; minutage (timecode) et métadonnées recopiés
    tc = _timecode(f)
    cmd = ["-i", f, "-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0", "-vf", vf + ",setsar=1"] + args + \
          ["-c:a", "pcm_s16le"] + (["-timecode", tc] if tc else []) + [out]
    ctx.ffmpeg(cmd, inf["dur"], f"Proxy : {os.path.basename(f)}")
    ctx.add(out)
    pi = T.vinfo(out)
    pw, ph = pi["w"], pi["h"]
    ctx.job.report.setdefault("_rows", []).append([os.path.basename(f), f"{w} × {h}", f"{pw} × {ph}", T.size_txt(f), T.size_txt(out)])
    ctx.job.report["tables"] = [{"title": "Proxys créés (dossier « Proxy »)", "head": ["Rush", "Original", "Proxy", "Poids", "Proxy"],
                                 "rows": ctx.job.report["_rows"]}]


# ==========================================================================
# SYNCHRO SON / IMAGE (forme d'onde)
# ==========================================================================
def _pcm(path, rate, start=0.0, dur=None):
    """Son d'un fichier en mono, flottant 32 bits, à la fréquence voulue."""
    ff = ffmpeg_exe()
    cmd = [ff, "-v", "error", "-nostdin"] + (["-ss", f"{start:.3f}"] if start > 0 else []) + ["-i", path] + \
          (["-t", f"{dur:.3f}"] if dur else []) + ["-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"]
    r = subprocess.run(cmd, capture_output=True, creationflags=O.NO_WINDOW, timeout=3600)
    import numpy as np
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def _envelope(x, rate, hop):
    """Énergie du son par tranche de `hop` échantillons, en log, centrée : insensible au niveau et au micro."""
    import numpy as np
    n = len(x) // hop
    if n < 8:
        return np.zeros(0, dtype=np.float32)
    e = np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(axis=1) + 1e-10)
    e = np.log(e)
    # on garde surtout les attaques (claps, syllabes, chocs) : ce sont elles qui s'alignent sans ambiguïté
    d = np.diff(e, prepend=e[0])
    d = np.maximum(d, 0)
    d -= d.mean()
    s = d.std()
    return (d / s).astype(np.float32) if s > 0 else d.astype(np.float32)


def _xcorr(a, b):
    """Corrélation de a (référence longue) avec b : renvoie (décalage de b dans a, netteté du pic)."""
    import numpy as np
    n = len(a) + len(b)
    size = 1 << (n - 1).bit_length()
    fa = np.fft.rfft(a, size)
    fb = np.fft.rfft(b, size)
    c = np.fft.irfft(fa * np.conj(fb), size)
    c = np.concatenate([c[-(len(b) - 1):], c[:len(a)]])         # décalages de -(len(b)-1) à len(a)-1
    k = int(np.argmax(c))
    peak = c[k]
    # netteté : pic principal comparé au meilleur pic ailleurs (hors voisinage)
    lo, hi = max(0, k - 50), min(len(c), k + 51)
    rest = np.concatenate([c[:lo], c[hi:]])
    second = rest.max() if len(rest) else 0
    ratio = float(peak / second) if second > 0 else 99.0
    return k - (len(b) - 1), ratio


def find_offset(video, audio):
    """Où commence la vidéo dans l'enregistrement son ? Renvoie (secondes, fiabilité 0-1).
    Positif : la vidéo commence après le début du son. Grossier sur l'énergie (1 ms), puis précis à 48 kHz."""
    import numpy as np
    hop_rate = 1000
    ra, rv = 16000, 16000
    A = _pcm(audio, ra)
    V = _pcm(video, rv)
    if len(V) < rv or len(A) < ra:
        return None, 0.0
    ea, ev = _envelope(A, ra, ra // hop_rate), _envelope(V, rv, rv // hop_rate)
    lag, ratio = _xcorr(ea, ev)
    coarse = lag / hop_rate
    # affinage : corrélation de la forme d'onde, ±15 ms autour, sur 30 s bien remplies de la vidéo
    seg_len = min(len(V), 30 * rv)
    best_start, best_e = 0, -1.0
    for s in range(0, max(1, len(V) - seg_len), rv * 5):
        e = float((V[s:s + seg_len] ** 2).mean())
        if e > best_e:
            best_start, best_e = s, e
    v = V[best_start:best_start + seg_len]
    centre = int(round(coarse * ra)) + best_start
    pad = int(0.015 * ra)
    a0 = centre - pad
    if a0 >= 0 and a0 + seg_len + 2 * pad <= len(A):
        a = A[a0:a0 + seg_len + 2 * pad]
        lag2, _ = _xcorr(a, v)
        fine = (a0 + lag2 - best_start) / ra
        if abs(fine - coarse) <= 0.02:
            coarse = fine
    conf = max(0.0, min(1.0, (ratio - 1.0) / 1.5))
    return coarse, conf


@tool("av_sync", "Synchro son et image", "video",
      "Cale le son d'un enregistreur (Zoom, micro-cravate…) sur tes vidéos en comparant les formes d'onde, comme PluralEyes.",
      accept=("video", "audio"), per_file=False, min_files=2,
      fields=[F("mode", "Le bon son", "seg", "replace", options=[["replace", "Remplace le son de la caméra"],
                                                                   ["add", "Ajouté en 2e piste (le son caméra reste)"]]),
              F("fmt", "Fichier", "seg", "mov", options=[["mov", "MOV (son PCM, pour le montage)"], ["mp4", "MP4 (son AAC)"]])],
      note="Ajoute tes vidéos et le (ou les) fichier(s) son. Chaque vidéo est calée sur le son qui lui correspond, "
           "même s'il a commencé avant ou après. L'image n'est pas réencodée : aucune perte.")
def t_av_sync(ctx, files, o):
    vids = [f for f in files if T.kind_of(f) == "video"]
    auds = [f for f in files if T.kind_of(f) == "audio"]
    if not vids or not auds:
        raise ToolError("Ajoute au moins une vidéo et un fichier son.")
    rows = []
    n = len(vids)
    for i, v in enumerate(vids):
        ctx.i, ctx.n = i, n
        ctx.step(2, f"Écoute de {os.path.basename(v)}…")
        inf = vinfo(v)
        if not inf["has_audio"]:
            rows.append([os.path.basename(v), "—", "—", "la vidéo n'a pas de son : impossible de comparer"])
            continue
        best = None
        for k, a in enumerate(auds):
            ctx.step(5 + 60 * k / len(auds), f"Comparaison avec {os.path.basename(a)}…")
            off, conf = find_offset(v, a)
            if off is not None and (best is None or conf > best[2]):
                best = (a, off, conf)
        if not best or best[2] < 0.15:
            rows.append([os.path.basename(v), "—", "—", "aucun son ne correspond (pas le même moment ?)"])
            continue
        a, off, conf = best
        ext = "." + o["fmt"]
        out = ctx.out(v, "_synchro", ext)
        acodec = ["-c:a", "pcm_s24le"] if o["fmt"] == "mov" else ["-c:a", "aac", "-b:a", "320k"]
        # le son externe est décalé pour tomber pile sous l'image (silence ajouté s'il commence après la vidéo)
        if off >= 0:
            a_in = ["-ss", f"{off:.4f}", "-i", a]
            af = "[1:a]apad,atrim=0:{d}[ext]".format(d=f"{inf['dur']:.4f}")
        else:
            a_in = ["-i", a]
            ms = int(round(-off * 1000))
            af = f"[1:a]adelay={ms}:all=1,apad,atrim=0:{inf['dur']:.4f}[ext]"
        maps = ["-map", "0:v", "-map", "[ext]"] + (["-map", "0:a"] if o["mode"] == "add" else [])
        cmd = ["-i", v] + a_in + ["-filter_complex", af] + maps + ["-c:v", "copy"] + acodec + \
              ["-map_metadata", "0", "-shortest"] + (["-movflags", "+faststart"] if o["fmt"] == "mp4" else []) + [out]
        ctx.ffmpeg(cmd, inf["dur"], f"Assemblage de {os.path.basename(v)}…", (65, 100))
        ctx.add(out)
        sign = "après" if off >= 0 else "avant"
        fia = "très sûr" if conf > 0.7 else ("sûr" if conf > 0.4 else "à vérifier à l'oreille")
        rows.append([os.path.basename(v), os.path.basename(a), f"{abs(off):.3f} s",
                     f"vidéo lancée {abs(off):.3f} s {sign} le son · {fia}"])
    ctx.table("Synchronisation", ["Vidéo", "Son utilisé", "Décalage", "Détail"], rows)


# ==========================================================================
# PALETTE DE COULEURS
# ==========================================================================
def _ase(colors, names):
    """Nuancier Adobe (.ase) : s'ouvre dans Photoshop, Illustrator, InDesign."""
    blocks = []
    for (r, g, b), name in zip(colors, names):
        nm = (name + "\0").encode("utf-16-be")
        body = struct.pack(">H", len(name) + 1) + nm + b"RGB " + struct.pack(">fff", r / 255, g / 255, b / 255) + struct.pack(">H", 2)
        blocks.append(struct.pack(">HI", 0x0001, len(body)) + body)
    return b"ASEF" + struct.pack(">HHI", 1, 0, len(blocks)) + b"".join(blocks)


@tool("palette", "Palette de couleurs", "image", "Les couleurs principales d'une image : codes HEX et RVB, nuancier pour Adobe.",
      accept=("image",),
      fields=[F("n", "Nombre de couleurs", "seg", "6", options=[["4", "4"], ["6", "6"], ["8", "8"], ["12", "12"]]),
              F("order", "Ordre", "seg", "amount", options=[["amount", "Les plus présentes d'abord"], ["light", "Du foncé au clair"]])],
      note="Crée une image de la palette (PNG) et un nuancier .ase à ouvrir dans Photoshop, Illustrator ou InDesign.")
def t_palette(ctx, f, o):
    import cv2
    import numpy as np
    im = T._open_img(f).convert("RGBA")
    im.thumbnail((400, 400))
    arr = np.asarray(im, dtype=np.uint8).reshape(-1, 4)
    px = arr[arr[:, 3] > 128][:, :3]           # les zones transparentes ne comptent pas
    if len(px) < 16:
        raise ToolError("L'image est presque entièrement transparente.")
    lab = cv2.cvtColor(px.reshape(-1, 1, 3), cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
    k = int(o["n"])
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 60, 0.2)
    _, labels, centers = cv2.kmeans(lab, k, None, crit, 6, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.ravel(), minlength=k).astype(float)
    # couleurs presque identiques fusionnées, traces infimes retirées : la palette ne montre que de vraies couleurs
    lab_n = centers * np.array([100 / 255, 1, 1], dtype=np.float32)
    for a in range(k):
        for b in range(a + 1, k):
            if counts[a] and counts[b] and np.linalg.norm(lab_n[a] - lab_n[b]) < 7:
                keep, drop = (a, b) if counts[a] >= counts[b] else (b, a)
                counts[keep] += counts[drop]
                counts[drop] = 0
    counts[counts < counts.sum() * 0.003] = 0
    rgb = cv2.cvtColor(centers.reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_LAB2RGB).reshape(-1, 3)
    # chaque couleur est remplacée par la vraie couleur la plus fréquente de son groupe (le centre d'un groupe est une
    # moyenne, faussée par les bords adoucis : un logo #6A45F5 doit ressortir #6A45F5, pas #6545F7)
    lab_px = labels.ravel()
    for i in range(k):
        grp = px[lab_px == i]
        if len(grp):
            vals, cnt = np.unique(grp, axis=0, return_counts=True)
            if cnt.max() >= max(3, 0.02 * len(grp)):
                rgb[i] = vals[int(np.argmax(cnt))]
    idx = [i for i in range(k) if counts[i] > 0]
    k = len(idx)
    idx.sort(key=(lambda i: -counts[i]) if o["order"] == "amount" else (lambda i: centers[i][0]))
    cols = [tuple(int(v) for v in rgb[i]) for i in idx]
    pct = [100 * counts[i] / counts.sum() for i in idx]
    hexes = ["#%02X%02X%02X" % c for c in cols]
    # image de la palette : bandes proportionnelles + codes
    W, H = 1200, 520
    pal = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(pal)
    try:
        font = ImageFont.truetype("segoeuib.ttf" if IS_WIN else "Arial Bold.ttf", 26)
        small = ImageFont.truetype("segoeui.ttf" if IS_WIN else "Arial.ttf", 20)
    except Exception:
        font = small = ImageFont.load_default()
    x = 0
    for c, hx in zip(cols, hexes):
        w = W // k
        d.rectangle([x, 0, x + w, 400], fill=c)
        d.text((x + 16, 418), hx, fill="#14113a", font=font)
        d.text((x + 16, 456), "%d, %d, %d" % c, fill="#6b6790", font=small)
        x += w
    out = ctx.out(f, "_palette", ".png")
    pal.save(out)
    ctx.add(out)
    ase = ctx.out(f, "_palette", ".ase")
    with open(ase, "wb") as fh:
        fh.write(_ase(cols, hexes))
    ctx.add(ase)
    ctx.table(f"Palette · {os.path.basename(f)}", ["Couleur", "HEX", "RVB", "Présence"],
              [[f"{i + 1}", hx, "%d, %d, %d" % c, f"{p:.0f} %" if p >= 1 else "moins de 1 %"] for i, (hx, c, p) in enumerate(zip(hexes, cols, pct))])


# ==========================================================================
# PACK D'ICÔNES
# ==========================================================================
_ICON_SETS = {
    "windows": [("icone.ico", "ico", [16, 20, 24, 32, 40, 48, 64, 96, 128, 256])],
    "web": [("favicon.ico", "ico", [16, 32, 48]), ("favicon-16.png", 16), ("favicon-32.png", 32),
            ("apple-touch-icon.png", 180), ("android-chrome-192.png", 192), ("android-chrome-512.png", 512)],
    "mac": [("icone.icns", "icns", None), ("icone-1024.png", 1024)],
    "ios": [("AppIcon-1024.png", 1024), ("AppIcon-180.png", 180), ("AppIcon-167.png", 167), ("AppIcon-152.png", 152),
            ("AppIcon-120.png", 120), ("AppIcon-87.png", 87), ("AppIcon-80.png", 80), ("AppIcon-60.png", 60),
            ("AppIcon-58.png", 58), ("AppIcon-40.png", 40)],
    "android": [("mipmap-mdpi/ic_launcher.png", 48), ("mipmap-hdpi/ic_launcher.png", 72),
                ("mipmap-xhdpi/ic_launcher.png", 96), ("mipmap-xxhdpi/ic_launcher.png", 144),
                ("mipmap-xxxhdpi/ic_launcher.png", 192), ("play-store-512.png", 512)],
}
_WEBMANIFEST = """{
  "name": "",
  "icons": [
    {"src": "/android-chrome-192.png", "sizes": "192x192", "type": "image/png"},
    {"src": "/android-chrome-512.png", "sizes": "512x512", "type": "image/png"}
  ],
  "display": "standalone"
}
"""


def _square(im, pad, round_, bg):
    """Image carrée 1024 px : marge, coins arrondis, fond si demandé."""
    im = im.convert("RGBA")
    side = 1024
    inner = int(side * (1 - 2 * pad / 100))
    im.thumbnail((inner, inner), Image.LANCZOS)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0) if bg == "none" else bg)
    canvas.alpha_composite(im, ((side - im.width) // 2, (side - im.height) // 2))
    if round_:
        mask = Image.new("L", (side * 4, side * 4), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, side * 4 - 1, side * 4 - 1], radius=int(side * 4 * 0.225), fill=255)
        mask = mask.resize((side, side), Image.LANCZOS)
        a = canvas.getchannel("A")
        from PIL import ImageChops
        canvas.putalpha(ImageChops.multiply(a, mask))
    return canvas


@tool("icons", "Pack d'icônes", "image", "Une image → toutes les tailles d'icônes : Windows (.ico), site web, Mac (.icns), iPhone, Android.",
      accept=("image",), multi=False,
      fields=[F("sets", "Pour", "seg", "all", options=[["all", "Tout"], ["windows", "Windows"], ["web", "Site web"],
                                                       ["mac", "Mac"], ["ios", "iPhone"], ["android", "Android"]]),
              F("pad", "Marge autour", "seg", "0", options=[["0", "Aucune"], ["6", "Petite"], ["12", "Grande"]]),
              F("round", "Coins arrondis", "toggle", False),
              F("bg", "Fond (si l'image est transparente)", "seg", "none", options=[["none", "Transparent"], ["#ffffff", "Blanc"],
                                                                                    ["#000000", "Noir"]])],
      note="Pars d'une image carrée d'au moins 512 px (idéalement 1024) pour des icônes nettes.")
def t_icons(ctx, f, o):
    src = T._open_img(f)
    base = _square(src, int(o["pad"]), bool(o["round"]), o["bg"])
    square = _square(src, int(o["pad"]), False, o["bg"]) if o["round"] else base     # iPhone : Apple arrondit lui-même
    folder = ctx.out_dir(f, "_icones")
    os.makedirs(folder)
    sets = list(_ICON_SETS) if o["sets"] == "all" else [o["sets"]]
    made = 0
    for s in sets:
        sub = os.path.join(folder, {"windows": "Windows", "web": "Site web", "mac": "Mac", "ios": "iPhone",
                                    "android": "Android"}[s])
        for item in _ICON_SETS[s]:
            name = item[0]
            p = os.path.join(sub, *name.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if item[1] == "ico":
                base.save(p, format="ICO", sizes=[(x, x) for x in item[2]])
            elif item[1] == "icns":
                base.save(p, format="ICNS")
            else:
                im = (square if s == "ios" else base).resize((item[1], item[1]), Image.LANCZOS)
                if s == "ios":      # l'App Store refuse la transparence
                    flat = Image.new("RGB", im.size, "white" if o["bg"] == "none" else o["bg"])
                    flat.paste(im, mask=im.getchannel("A"))
                    im = flat
                im.save(p, optimize=True)
            made += 1
        if s == "web":
            with open(os.path.join(sub, "site.webmanifest"), "w", encoding="utf-8") as fh:
                fh.write(_WEBMANIFEST)
            with open(os.path.join(sub, "a-coller-dans-head.html"), "w", encoding="utf-8") as fh:
                fh.write('<link rel="icon" href="/favicon.ico" sizes="48x48">\n'
                         '<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32.png">\n'
                         '<link rel="apple-touch-icon" href="/apple-touch-icon.png">\n'
                         '<link rel="manifest" href="/site.webmanifest">\n')
        ctx.step(100 * (sets.index(s) + 1) / len(sets), "Création des icônes…")
    ctx.add(folder)
    ctx.say(f"{made} icônes créées dans « {os.path.basename(folder)} ».")


# ==========================================================================
# MOTS DE PASSE WI-FI ENREGISTRÉS
# ==========================================================================
@tool("wifi_keys", "Mots de passe Wi-Fi", "utils", "Retrouve le mot de passe des Wi-Fi auxquels ce PC s'est déjà connecté.",
      accept=("any",), kind="optional", per_file=False, button="Afficher",
      fields=[],
      note="Lu directement dans Windows, rien n'est envoyé ni enregistré par Moby. Sur Mac, les mots de passe sont "
           "dans l'app « Trousseaux d'accès » (Système → mots de passe Wi-Fi).")
def t_wifi_keys(ctx, files, o):
    if not IS_WIN:
        raise ToolError("Sur Mac, ouvre « Trousseaux d'accès » : macOS demande ton mot de passe pour chaque réseau.")
    tmp = tempfile.mkdtemp(prefix="moby_wifi_")
    try:
        r = subprocess.run(["netsh", "wlan", "export", "profile", "key=clear", f"folder={tmp}"], capture_output=True,
                           creationflags=O.NO_WINDOW, timeout=60)
        rows = []
        import xml.etree.ElementTree as ET
        for name in sorted(os.listdir(tmp)):
            try:
                root = ET.parse(os.path.join(tmp, name)).getroot()
            except Exception:
                continue
            ns = {"w": root.tag.split("}")[0].strip("{")} if "}" in root.tag else {}
            q = (lambda p: root.find(p, ns)) if ns else (lambda p: root.find(p.replace("w:", "")))
            ssid = q("w:SSIDConfig/w:SSID/w:name")
            auth = q("w:MSM/w:security/w:authEncryption/w:authentication")
            key = q("w:MSM/w:security/w:sharedKey/w:keyMaterial")
            rows.append([ssid.text if ssid is not None else os.path.splitext(name)[0],
                         {"WPA2PSK": "WPA2", "WPA3SAE": "WPA3", "WPAPSK": "WPA", "open": "Ouvert"}.get(
                             auth.text if auth is not None else "", auth.text if auth is not None else ""),
                         key.text if key is not None else ("aucun (réseau ouvert)" if auth is not None and auth.text == "open"
                                                           else "non enregistré (réseau d'entreprise)")])
        if not rows:
            raise ToolError("Aucun Wi-Fi enregistré sur ce PC (ou la carte Wi-Fi est désactivée).")
        ctx.table("Wi-Fi enregistrés", ["Réseau", "Sécurité", "Mot de passe"], rows)
        ctx.say(f"{len(rows)} réseau{'x' if len(rows) > 1 else ''} trouvé{'s' if len(rows) > 1 else ''}. "
                "Pour partager un Wi-Fi d'un coup de téléphone, crée son QR code dans l'outil « QR codes ».")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)       # les fichiers exportés contiennent les mots de passe en clair
