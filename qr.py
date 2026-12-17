# -*- coding: utf-8 -*-
"""Moby — QR codes : styles prêts à l'emploi, logo, texte, Wi-Fi de ce PC rempli tout seul.

Le même dessin sort en PNG et en SVG. Chaque code est relu avant d'être enregistré : s'il ne se scanne pas,
Moby simplifie le dessin (logo plus petit) ou prévient, au lieu de laisser imprimer un code illisible.
"""
import os
import re
import io
import base64
import shutil
import tempfile
import subprocess

import outils as O
from outils import IS_WIN, IS_MAC, log_error
import tools as T
from tools import tool, F, ToolError

try:
    from PIL import Image, ImageDraw, ImageFont, ImageFilter
except Exception:       # pragma: no cover
    Image = None

QUIET = 4               # marge claire obligatoire autour du code, en modules

# modules, yeux (les 3 repères), dégradé, cadre, couleurs proposées
STYLES = {
    "classic": {"name": "Classique", "mod": "square", "eye": "square"},
    "round": {"name": "Arrondi", "mod": "fluid", "eye": "round"},
    "dots": {"name": "Points", "mod": "dot", "eye": "circle"},
    "bubble": {"name": "Bulles", "mod": "soft", "eye": "leaf"},
    "bars": {"name": "Barres", "mod": "bars", "eye": "round"},
    "diamond": {"name": "Losanges", "mod": "diamond", "eye": "square"},
}
FRAMES = [["none", "Aucun"], ["line", "Trait"], ["band", "Bandeau"]]
PALETTES = [["ink", "Encre"], ["violet", "Violet"], ["ocean", "Océan"], ["sunset", "Coucher de soleil"], ["forest", "Forêt"],
            ["cherry", "Cerise"], ["custom", "Mes couleurs"]]
COLORS = {"ink": ("#14113a", "#14113a"), "violet": ("#6a45f5", "#3a1fb0"), "ocean": ("#0b6fa8", "#0a3d62"),
          "sunset": ("#c2410c", "#9d174d"), "forest": ("#166534", "#14532d"), "cherry": ("#be123c", "#5b0a24")}


# --------------------------------------------------------------------------
# Géométrie : une liste de formes (en modules), dessinée ensuite en PNG ou en SVG
# --------------------------------------------------------------------------
def matrix(data, high):
    import qrcode
    from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_M
    q = qrcode.QRCode(error_correction=ERROR_CORRECT_H if high else ERROR_CORRECT_M, border=0, box_size=1)
    q.add_data(data)
    try:
        q.make(fit=True)
    except Exception:
        raise ToolError("Trop de texte pour un QR code" + (" avec un logo au milieu" if high else "") + " : raccourcis-le.")
    if high and q.version < 3:          # un peu plus de cases : le logo en cache une plus petite part
        q = qrcode.QRCode(version=3, error_correction=ERROR_CORRECT_H, border=0, box_size=1)
        q.add_data(data)
        q.make(fit=True)
    return [[bool(v) for v in row] for row in q.get_matrix()]


def shapes(m, style, hole=0):
    """[(calque, x, y, l, h, rayons (hg, hd, bd, bg))] ; calque : mod, eye, eye-hole. Losange : calque « dia »."""
    n = len(m)
    st = STYLES[style]
    c0 = (n - hole) / 2
    in_hole = lambda r, c: hole and c0 - 0.01 <= r < c0 + hole - 0.01 and c0 - 0.01 <= c < c0 + hole - 0.01
    in_eye = lambda r, c: (r < 7 and (c < 7 or c >= n - 7)) or (r >= n - 7 and c < 7)
    on = lambda r, c: 0 <= r < n and 0 <= c < n and m[r][c] and not in_eye(r, c) and not in_hole(r, c)
    out = []
    for r in range(n):
        for c in range(n):
            if not on(r, c):
                continue
            k = st["mod"]
            if k == "square":
                out.append(("mod", c, r, 1, 1, (0, 0, 0, 0)))
            elif k == "dot":
                out.append(("mod", c + 0.06, r + 0.06, 0.88, 0.88, (0.44,) * 4))
            elif k == "soft":
                out.append(("mod", c + 0.04, r + 0.04, 0.92, 0.92, (0.3,) * 4))
            elif k == "diamond":
                out.append(("dia", c - 0.08, r - 0.08, 1.16, 1.16, (0,) * 4))
            elif k == "bars":
                if on(r - 1, c):
                    continue
                e = r
                while on(e + 1, c):
                    e += 1
                out.append(("mod", c + 0.1, r + 0.04, 0.8, e - r + 0.92, (0.4,) * 4))
            else:       # fluid : arrondi seulement là où il n'y a pas de voisin
                u, d, g, w = on(r - 1, c), on(r + 1, c), on(r, c - 1), on(r, c + 1)
                q = 0.5
                out.append(("mod", c, r, 1, 1, (0 if u or g else q, 0 if u or w else q, 0 if d or w else q, 0 if d or g else q)))
    for ex, ey, k in ((0, 0, 0), (n - 7, 0, 1), (0, n - 7, 3)):
        e = st["eye"]
        if e == "square":
            a, b, c = (0,) * 4, (0,) * 4, (0,) * 4
        elif e == "round":
            a, b, c = (2.1,) * 4, (1.2,) * 4, (0.9,) * 4
        elif e == "circle":
            a, b, c = (3.5,) * 4, (2.5,) * 4, (1.5,) * 4
        else:           # feuille : le coin tourné vers le centre reste droit
            inner = {0: 2, 1: 3, 3: 1}[k]
            a, b, c = ([r if i != inner else 0.3 for i in range(4)] for r in (2.8, 1.9, 1.2))
        out += [("eye", ex, ey, 7, 7, tuple(a)), ("eye-hole", ex + 1, ey + 1, 5, 5, tuple(b)), ("eye", ex + 2, ey + 2, 3, 3, tuple(c))]
    return out


# --------------------------------------------------------------------------
# Polices
# --------------------------------------------------------------------------
_FONT = {}
_SYS = {"serif": (["georgiab.ttf", "timesbd.ttf"], ["Georgia Bold.ttf", "Times New Roman Bold.ttf"]),
        "hand": (["segoeprb.ttf", "Inkfree.ttf"], ["Bradley Hand Bold.ttf", "Noteworthy.ttc"]),
        "mono": (["consolab.ttf", "courbd.ttf"], ["Courier New Bold.ttf"])}


def font_path(kind="sans"):
    """Fichier TTF de la police : Inter (celle de Moby) ou une police du système."""
    if kind in _FONT and os.path.isfile(_FONT[kind]):
        return _FONT[kind]
    for n in _SYS.get(kind, ([], []))[0 if IS_WIN else 1]:
        for d in ((os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),) if IS_WIN
                  else ("/System/Library/Fonts/Supplemental", "/System/Library/Fonts", "/Library/Fonts")):
            p = os.path.join(d, n)
            if os.path.isfile(p):
                _FONT[kind] = p
                return p
    dst = os.path.join(O.DEP_DIR, "polices", "inter-700.ttf")
    if not os.path.isfile(dst):
        from fontTools.ttLib import TTFont
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        f = TTFont(os.path.join(O.RES_DIR, "ui", "inter.woff2"))
        if "fvar" in f:
            from fontTools.varLib import instancer
            lim = {a.axisTag: (700 if a.axisTag == "wght" else a.defaultValue) for a in f["fvar"].axes}
            f = instancer.instantiateVariableFont(f, lim)
        f.flavor = None
        f.save(dst + ".tmp")
        os.replace(dst + ".tmp", dst)
    _FONT[kind] = dst
    return dst


def text_path(line, path, size, cx, base):
    """Texte → contours SVG : le fichier s'imprime pareil partout, sans la police."""
    from fontTools.ttLib import TTFont
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    f = TTFont(path, fontNumber=0)
    gs, cmap, upm = f.getGlyphSet(), f.getBestCmap(), f["head"].unitsPerEm
    k = size / upm
    names = [cmap.get(ord(ch), ".notdef") for ch in line]
    w = sum(gs[g].width for g in names) * k
    x = cx - w / 2
    pen = SVGPathPen(gs, ntos=lambda v: f"{v:.3f}".rstrip("0").rstrip("."))
    for g in names:
        gs[g].draw(TransformPen(pen, (k, 0, 0, -k, x, base)))
        x += gs[g].width * k
    return pen.getCommands()


# --------------------------------------------------------------------------
# Mise en page
# --------------------------------------------------------------------------
def layout(data, o):
    """Tout ce qu'il faut dessiner, en modules."""
    logo = o.get("logo") if o.get("logo") and os.path.isfile(o.get("logo")) else ""
    mid = bool(logo) and o.get("logo_pos", "mid") == "mid"
    m = matrix(data, mid)
    n = len(m)
    hole = 0
    if mid:
        hole = max(5, round(n * {"s": 0.2, "m": 0.25, "l": 0.29}[o.get("logo_size", "m")]))
        hole += (hole + n) % 2                        # même parité que le code : la place tombe pile sur les cases
    lines = [" ".join(x.split())[:60] for x in str(o.get("caption") or "").split("\n") if x.strip()][:3]
    frame = o.get("frame", "none")
    pad = QUIET + (2.0 if frame != "none" else 0)
    W = n + 2 * pad
    top = pad
    L = {"n": n, "shapes": shapes(m, o["style"], hole), "hole": hole, "logo": logo, "mid": mid, "lines": lines, "frame": frame, "W": W}
    if logo and not mid:
        L["logo_box"] = (pad, pad - (0 if frame != "none" else 1), n, n * 0.26)
        top = L["logo_box"][1] + n * 0.26 + 2.5
    L["ox"], L["oy"] = pad, top
    y = top + n
    size = 0.0
    if lines:
        fp = font_path(o.get("font", "sans"))
        big = ImageFont.truetype(fp, 100)
        widest = max(big.getlength(x) for x in lines) / 100
        size = min(n * 0.125, (n + (0 if frame == "band" else 2)) / max(0.1, widest))
        step = size * 1.28
        gap = 3.4 if frame == "band" else 2.2
        L.update(size=size, step=step, font=fp)
        if frame == "band":
            L["band_y"] = y + QUIET - 0.5
            y = L["band_y"] + gap * 0.5
        else:
            y += gap
        L["base"] = [y + size * 0.82 + i * step for i in range(len(lines))]
        y += step * len(lines) + (gap * 0.5 if frame == "band" else pad - 1.0)
    else:
        y += pad
    L["H"] = y
    c = COLORS.get(o.get("palette"), None) or (o["color"], o["color2"] if o.get("gradient") else o["color"])
    L["c1"], L["c2"] = c if o.get("gradient") or o.get("palette") == "custom" else (c[0], c[0])
    L["bg"] = o.get("bg") or "#ffffff"
    return L


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def contrast(a, b):
    def lum(h):
        v = [(x / 255) / 12.92 if x / 255 <= 0.03928 else ((x / 255 + 0.055) / 1.055) ** 2.4 for x in _rgb(h)]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05), lum(a) < lum(b)


def _logo_img(path, w, h):
    im = T._open_img(path).convert("RGBA")
    bb = im.getchannel("A").getbbox()
    if bb:
        im = im.crop(bb)
    k = min(w / im.width, h / im.height)
    return im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)


def _logo_place(L):
    """Boîte du logo, en modules."""
    if L["mid"]:
        s = L["hole"] - 1.0                           # une demi-case de vide tout autour
        a = (L["n"] - s) / 2
        return L["ox"] + a, L["oy"] + a, s, s
    return L["logo_box"]


def draw_png(L, width, transparent=False):
    import numpy as np
    ss = 3
    k = max(4, round(width / L["W"])) * ss
    W, H = round(L["W"] * k), round(L["H"] * k)
    fg = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(fg)

    def rr(x, y, w, h, rad, v):
        box = [round((x) * k), round((y) * k), round((x + w) * k) - 1, round((y + h) * k) - 1]
        if box[2] <= box[0] or box[3] <= box[1]:
            return
        if not any(rad):
            d.rectangle(box, fill=v)
        elif len(set(rad)) == 1:
            d.rounded_rectangle(box, radius=rad[0] * k, fill=v)
        else:                                         # rayons différents : chaque coin dessiné à part
            d.rectangle(box, fill=v)
            for (cx, cy, sx, sy), r in zip(((box[0], box[1], 1, 1), (box[2], box[1], -1, 1), (box[2], box[3], -1, -1), (box[0], box[3], 1, -1)), rad):
                q = round(r * k)
                if q > 0:
                    d.rectangle(sorted((cx, cx + sx * q))[:1] + sorted((cy, cy + sy * q))[:1] + sorted((cx, cx + sx * q))[1:] +
                                sorted((cy, cy + sy * q))[1:], fill=255 - v)
                    d.pieslice([min(cx, cx + sx * 2 * q), min(cy, cy + sy * 2 * q), max(cx, cx + sx * 2 * q), max(cy, cy + sy * 2 * q)], 0, 360, fill=v)
    ox, oy = L["ox"], L["oy"]
    for kind, x, y, w, h, rad in L["shapes"]:
        if kind == "dia":
            x, y = (x + ox) * k, (y + oy) * k
            d.polygon([(x + w * k / 2, y), (x + w * k, y + h * k / 2), (x + w * k / 2, y + h * k), (x, y + h * k / 2)], fill=255)
        else:
            rr(x + ox, y + oy, w, h, rad, 0 if kind == "eye-hole" else 255)
    text = Image.new("L", (W, H), 0)
    if L["lines"]:
        td = ImageDraw.Draw(text)
        f = ImageFont.truetype(L["font"], max(6, round(L["size"] * k)))
        for s, b in zip(L["lines"], L["base"]):
            td.text((W / 2, b * k), s, font=f, fill=255, anchor="ms")
    if L["frame"] != "none":
        r, t = 2.6, 0.9
        edge = Image.new("L", (W, H), 0)
        e = ImageDraw.Draw(edge)
        e.rounded_rectangle([0, 0, W - 1, H - 1], radius=r * k, fill=255)
        e.rounded_rectangle([t * k, t * k, W - 1 - t * k, (L["band_y"] * k if L["frame"] == "band" and L["lines"] else H - 1 - t * k)],
                            radius=(r - t) * k, fill=0)
        fg = Image.fromarray(np.maximum(np.asarray(fg), np.asarray(edge)))
    band = L["frame"] == "band" and L["lines"]
    if band:
        fg = Image.fromarray(np.minimum(np.asarray(fg), 255 - np.asarray(text)))      # texte clair dans le bandeau
    else:
        fg = Image.fromarray(np.maximum(np.asarray(fg), np.asarray(text)))
    w, h = W // ss, H // ss
    a = np.asarray(fg.resize((w, h), Image.BOX), dtype=np.float32)[..., None] / 255
    t = ((np.arange(w)[None, :] / w + np.arange(h)[:, None] / h) / 2)[..., None]
    ink = np.array(_rgb(L["c1"]), np.float32) * (1 - t) + np.array(_rgb(L["c2"]), np.float32) * t
    if transparent:
        im = Image.fromarray(np.concatenate([ink, a * 255], axis=2).round().astype(np.uint8), "RGBA")
    else:
        im = Image.fromarray((ink * a + np.array(_rgb(L["bg"]), np.float32) * (1 - a)).round().astype(np.uint8), "RGB").convert("RGBA")
        if L["frame"] != "none":
            m = Image.new("L", (w * 2, h * 2), 0)
            ImageDraw.Draw(m).rounded_rectangle([0, 0, w * 2 - 1, h * 2 - 1], radius=2.6 * k / ss * 2, fill=255)
            im.putalpha(m.resize((w, h), Image.BOX))
    if L["logo"]:
        x, y, bw, bh = [v * k / ss for v in _logo_place(L)]
        lg = _logo_img(L["logo"], bw, bh)
        im.alpha_composite(lg, (round(x + (bw - lg.width) / 2), round(y + (bh - lg.height) / 2)))
    return im


def draw_svg(L, transparent=False):
    u = lambda v: f"{v:.3f}".rstrip("0").rstrip(".")

    def rr(x, y, w, h, r):
        a, b, c, d = r
        s = f"M{u(x + a)} {u(y)}H{u(x + w - b)}"
        s += f"A{u(b)} {u(b)} 0 0 1 {u(x + w)} {u(y + b)}" if b else ""
        s += f"V{u(y + h - c)}" + (f"A{u(c)} {u(c)} 0 0 1 {u(x + w - c)} {u(y + h)}" if c else "")
        s += f"H{u(x + d)}" + (f"A{u(d)} {u(d)} 0 0 1 {u(x)} {u(y + h - d)}" if d else "")
        return s + f"V{u(y + a)}" + (f"A{u(a)} {u(a)} 0 0 1 {u(x + a)} {u(y)}" if a else "") + "Z"
    ox, oy, W, H = L["ox"], L["oy"], L["W"], L["H"]
    mods, eyes = [], []
    for kind, x, y, w, h, r in L["shapes"]:
        x, y = x + ox, y + oy
        if kind == "dia":
            mods.append(f"M{u(x + w / 2)} {u(y)}L{u(x + w)} {u(y + h / 2)}L{u(x + w / 2)} {u(y + h)}L{u(x)} {u(y + h / 2)}Z")
        else:
            (mods if kind == "mod" else eyes).append(rr(x, y, w, h, r))
    fill = "url(#g)" if L["c1"] != L["c2"] else L["c1"]
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {u(W)} {u(H)}" '
         f'width="{u(W * 2)}mm" height="{u(H * 2)}mm">']
    if fill != L["c1"]:
        p.append(f'<defs><linearGradient id="g" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="{u(W)}" y2="{u(H)}">'
                 f'<stop offset="0" stop-color="{L["c1"]}"/><stop offset="1" stop-color="{L["c2"]}"/></linearGradient></defs>')
    framed = L["frame"] != "none"
    if not transparent:
        p.append(f'<rect width="{u(W)}" height="{u(H)}" rx="{2.6 if framed else 0}" fill="{L["bg"]}"/>')
    band = L["frame"] == "band" and L["lines"]
    if framed:
        t = 0.9
        bottom = L["band_y"] if band else H - t
        p.append(f'<path fill="{fill}" fill-rule="evenodd" d="{rr(0, 0, W, H, (2.6,) * 4)}{rr(t, t, W - 2 * t, bottom - t, (2.6 - t,) * 4)}"/>')
    p.append(f'<path fill="{fill}" d="{"".join(mods)}"/>')
    p.append(f'<path fill="{fill}" fill-rule="evenodd" d="{"".join(eyes)}"/>')
    for s, b in zip(L["lines"], L.get("base", [])):
        p.append(f'<path fill="{L["bg"] if band else fill}" d="{text_path(s, L["font"], L["size"], W / 2, b)}"/>')
    if L["logo"]:
        x, y, w, h = _logo_place(L)
        lg = _logo_img(L["logo"], 900, 900 * h / w)
        buf = io.BytesIO()
        lg.save(buf, "PNG")
        p.append(f'<image x="{u(x)}" y="{u(y)}" width="{u(w)}" height="{u(h)}" preserveAspectRatio="xMidYMid meet" '
                 f'xlink:href="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"/>')
    return "\n".join(p) + "\n</svg>\n"


# --------------------------------------------------------------------------
# Relecture
# --------------------------------------------------------------------------
def scans(im, data):
    """Le code est-il lu, net, petit (téléphone loin) et un peu flou ? Renvoie le nombre de lectures réussies sur 3."""
    import zxingcpp
    flat = Image.new("RGB", im.size, "white")
    flat.paste(im, mask=im.getchannel("A") if im.mode == "RGBA" else None)
    ok = 0
    for w, blur in ((700, 0), (260, 0), (420, 1.6)):
        t = flat.resize((w, max(1, round(flat.height * w / flat.width))), Image.LANCZOS)
        t = t.filter(ImageFilter.GaussianBlur(blur)) if blur else t
        ok += any(r.text == data for r in zxingcpp.read_barcodes(t))
    return ok


def content(o):
    """(texte codé, nom de fichier, légende)"""
    cap = str(o.get("caption") or "").strip()
    if o["kind"] == "wifi":
        if not o["ssid"]:
            raise ToolError("Indique le nom du Wi-Fi.")
        esc = lambda s: re.sub(r'([\\;,:"])', r"\\\1", s)
        if o.get("wifi_text"):
            cap = "\n".join(x for x in (cap, f"Wi-Fi : {o['ssid']}", f"Code : {o['wpw']}" if o["wpw"] else "") if x)
        return (f"WIFI:T:{'WPA' if o['wpw'] else 'nopass'};S:{esc(o['ssid'])};P:{esc(o['wpw'])};;",
                "QR_wifi_" + re.sub(r"\W+", "_", o["ssid"])[:30], cap)
    data = o["text"].strip()
    if not data:
        raise ToolError("Écris le lien ou le texte à mettre dans le QR code.")
    return data, "QR_" + (re.sub(r"\W+", "_", re.sub(r"^https?://(www\.)?", "", data))[:40].strip("_") or "code"), cap


def build(o, width):
    """Dessine et relit. Renvoie (plan, image, message, fiable ?)."""
    data, base, cap = content(o)
    o = dict(o, caption=cap)
    note = ""
    sizes = {"l": "lms", "m": "ms", "s": "s"}[o.get("logo_size", "m")]
    for i, s in enumerate(sizes):
        L = layout(data, dict(o, logo_size=s))
        im = draw_png(L, width)
        got = scans(im, data)
        if got == 3 or not L["mid"]:
            break
        note = "Logo réduit pour que le code reste lisible. "
    ratio, dark_on_light = min(contrast(L["c1"], L["bg"]), contrast(L["c2"], L["bg"]))
    if not dark_on_light:
        return L, im, "Le code doit être plus foncé que le fond : beaucoup de téléphones ne lisent pas l'inverse.", False, base, data
    if got == 0 or ratio < 3:
        return L, im, "Ce code ne se scanne pas bien : choisis une couleur plus foncée ou un fond plus clair.", False, base, data
    if got < 3:
        return L, im, note + "Lisible de près, moins bien de loin : évite de l'imprimer tout petit.", True, base, data
    return L, im, note + "Vérifié : il se scanne bien, même petit ou un peu flou.", True, base, data


def preview(files, o):
    if o["mode"] != "create":
        return None
    try:
        _, im, msg, ok, _, _ = build(o, 460)
    except ToolError as e:
        return {"hint": str(e)}
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return {"image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(), "caption": msg, "bad": not ok}


# --------------------------------------------------------------------------
# Wi-Fi de ce PC
# --------------------------------------------------------------------------
def _run(cmd, timeout=15):
    r = subprocess.run(cmd, capture_output=True, creationflags=O.NO_WINDOW, timeout=timeout)
    for enc in ("utf-8", "oem" if IS_WIN else "latin-1"):
        try:
            return r.stdout.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return r.stdout.decode("latin-1")


def _wifi_profiles():
    """{nom du réseau: mot de passe} des Wi-Fi enregistrés dans Windows."""
    import xml.etree.ElementTree as ET
    tmp = tempfile.mkdtemp(prefix="moby_wifi_")
    out = {}
    try:
        subprocess.run(["netsh", "wlan", "export", "profile", "key=clear", f"folder={tmp}"], capture_output=True,
                       creationflags=O.NO_WINDOW, timeout=30)
        for n in sorted(os.listdir(tmp)):
            try:
                txt = {e.tag.split("}")[-1]: (e.text or "") for e in ET.parse(os.path.join(tmp, n)).getroot().iter()
                       if e.tag.split("}")[-1] in ("keyMaterial", "authentication", "protected")}
                root = ET.parse(os.path.join(tmp, n)).getroot()
                name = next((e.text for s in root.iter() if s.tag.endswith("}SSID") for e in s if e.tag.endswith("}name")), "")
                if name:
                    out[name] = "" if txt.get("protected") == "true" else txt.get("keyMaterial", "")
            except Exception:
                continue
    finally:
        shutil.rmtree(tmp, ignore_errors=True)        # ces fichiers contiennent les mots de passe en clair
    return out


def wifi_here(name=""):
    """Wi-Fi auquel l'ordinateur est connecté (ou celui demandé), avec son mot de passe, et la liste des réseaux connus."""
    out = {"ssid": "", "password": "", "known": [], "text": ""}
    try:
        if IS_WIN:
            known = _wifi_profiles()
            out["known"] = sorted(known)
            cur = name
            if not cur:
                for line in _run(["netsh", "wlan", "show", "interfaces"]).splitlines():
                    m = re.match(r"\s*(?:SSID|Profile?)\s*:\s*(.+?)\s*$", line)
                    if m and m.group(1) in known:
                        cur = m.group(1)
                        break
            if not cur:         # Windows 11 cache parfois le nom du réseau : on le retrouve par le profil de connexion
                names = _run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                              "Get-NetAdapter -Physical | Where-Object {$_.Status -eq 'Up' -and $_.PhysicalMediaType -match '802.11'} | "
                              "Get-NetConnectionProfile | ForEach-Object {$_.Name}"], 20).splitlines()
                for x in names:
                    x = x.strip()
                    cur = cur or (x if x in known else re.sub(r" \d+$", "", x) if re.sub(r" \d+$", "", x) in known else "")
            if cur in known:
                out.update(ssid=cur, password=known[cur])
            elif known:
                out["text"] = "Ce PC n'est pas connecté en Wi-Fi : choisis un réseau déjà enregistré, ou écris-le."
            else:
                out["text"] = "Aucun Wi-Fi enregistré sur ce PC : écris le nom et le mot de passe."
        elif IS_MAC:
            m = re.search(r"\bSSID : (.+)", _run(["ipconfig", "getsummary", "en0"]))
            cur = name or (m.group(1).strip() if m and "redacted" not in m.group(1) else "")
            if cur:
                out["ssid"] = cur
                out["password"] = _run(["security", "find-generic-password", "-wa", cur], 60).strip()
            else:
                out["text"] = "macOS ne donne pas le nom du réseau aux applications : écris-le ici."
    except Exception as e:
        log_error(f"wifi: {e}")
        out["text"] = "Impossible de lire le Wi-Fi de cet ordinateur : écris-le à la main."
    return out


# --------------------------------------------------------------------------
# Outil
# --------------------------------------------------------------------------
_C = {"mode": "create"}


@tool("qr", "QR codes", "utils", "Crée un beau QR code (lien, texte, Wi-Fi) avec ton logo et ton texte, ou lis ceux d'une image.",
      accept=("image",), kind="optional", per_file=False, preview=preview, button="Créer le QR code",
      fields=[F("mode", "Que faire ?", "seg", "create", options=[["create", "Créer"], ["read", "Lire une image"]]),
              F("kind", "Contenu", "seg", "text", options=[["text", "Lien ou texte"], ["wifi", "Wi-Fi"]], show=_C),
              F("text", "Lien ou texte", "textarea", "", placeholder="https://volyma.fr", show={**_C, "kind": "text"}),
              F("ssid", "Nom du Wi-Fi", "text", "", show={**_C, "kind": "wifi"}, fill="wifi"),
              F("wpw", "Mot de passe du Wi-Fi", "password", "", show={**_C, "kind": "wifi"}),
              F("style", "Style", "seg", "round", options=[[k, v["name"]] for k, v in STYLES.items()], show=_C),
              F("palette", "Couleurs", "seg", "ink", options=PALETTES, show=_C),
              F("color", "Couleur", "color", "#14113a", show={**_C, "palette": "custom"}),
              F("color2", "Deuxième couleur (dégradé)", "color", "#6a45f5", show={**_C, "palette": "custom"}),
              F("gradient", "Dégradé", "toggle", False, show=_C),
              F("bg", "Fond", "color", "#ffffff", show={**_C, "palette": "custom"}),
              F("logo", "Logo (facultatif)", "file", "", accept=["image"], show=_C),
              F("logo_pos", "Place du logo", "seg", "mid", options=[["mid", "Au milieu"], ["top", "Au-dessus"]], show={**_C, "logo": "*"}),
              F("logo_size", "Taille du logo au milieu", "seg", "m", options=[["s", "Petit"], ["m", "Moyen"], ["l", "Grand"]],
                show={**_C, "logo": "*", "logo_pos": "mid"}),
              F("caption", "Texte en dessous (facultatif)", "textarea", "", placeholder="Scanne-moi !", show=_C),
              F("wifi_text", "Écrire aussi le nom et le code du Wi-Fi dessous", "toggle", False, show={**_C, "kind": "wifi"}),
              F("font", "Police du texte", "seg", "sans", options=[["sans", "Moderne"], ["serif", "Classique"], ["hand", "Manuscrite"],
                                                                   ["mono", "Machine"]], show=_C),
              F("frame", "Cadre", "seg", "none", options=FRAMES, show=_C),
              F("fmt", "Format", "seg", "png", options=[["png", "PNG"], ["png_t", "PNG sans fond"], ["svg", "SVG (impression)"]], show=_C),
              F("_dir", "Dossier de sortie", "dir", "", show=_C, empty="Dossier « QR codes » dans tes téléchargements")])
def t_qr(ctx, files, o):
    if o["mode"] == "read":
        if not files:
            raise ToolError("Ajoute une image contenant un QR code.")
        import zxingcpp
        rows = []
        for f in files:
            res = zxingcpp.read_barcodes(T._open_img(f).convert("RGB"))
            for r in res:
                rows.append([os.path.basename(f), r.format.name if hasattr(r.format, "name") else str(r.format), r.text])
            if not res:
                rows.append([os.path.basename(f), "", "aucun code trouvé"])
        ctx.table("Codes lus", ["Image", "Type", "Contenu"], rows)
        return
    ctx.step(20, "Dessin du code…")
    L, im, msg, ok, base, data = build(o, 1600)
    if not ok:
        raise ToolError(msg)
    folder = o.get("_dir") or os.path.join(O.Config().get("download_dir") or os.path.expanduser("~"), "QR codes")
    os.makedirs(folder, exist_ok=True)
    ext = ".svg" if o["fmt"] == "svg" else ".png"
    out = ctx.out(os.path.join(folder, base + ext), "", ext, folder=folder)
    if o["fmt"] == "svg":
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(draw_svg(L))
    else:
        (draw_png(L, 1600, transparent=True) if o["fmt"] == "png_t" else im).save(out, dpi=(600, 600))
    ctx.add(out)
    if o["fmt"] == "png_t":
        msg += " Pose-le sur un fond clair et uni."
    ctx.say(msg)
