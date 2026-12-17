"""Moby — outils PDF pour l'impression : contrôle avant impression (préflight), imposition, comparaison de deux PDF,
PDF scanné rendu cherchable (OCR). Pensé pour un imprimeur : précis, et chaque constat dit pourquoi.

Rien n'est inventé : on lit la vraie structure du PDF (polices, espaces colorimétriques, images, zones de page,
intention de sortie) avec pypdf, et on rend les pages avec pypdfium2 pour comparer ou lire un scan."""
import os
import io
import math

import outils as O
from outils import log_error
import tools as T
from tools import tool, F, ToolError

try:
    from PIL import Image, ImageChops, ImageDraw
except Exception:       # pragma: no cover
    Image = None

PT_PER_MM = 72.0 / 25.4


def _mm(pts):
    return pts / PT_PER_MM


def _fmt_mm(pts):
    return f"{_mm(pts):.1f} mm".replace(".", ",")


# ==========================================================================
# Lecture bas niveau de la structure (polices, couleurs, images)
# ==========================================================================
def _resolve(obj):
    try:
        return obj.get_object()
    except Exception:
        return obj


def _walk_fonts(res, out):
    """Polices d'une ressource /Font : nom, type, incorporée ou non."""
    fonts = _resolve(res.get("/Font")) if res else None
    if not fonts:
        return
    for key in list(fonts.keys()):
        f = _resolve(fonts[key])
        try:
            sub = str(f.get("/Subtype", ""))
            base = str(f.get("/BaseFont", key)).lstrip("/")
            desc = _resolve(f.get("/FontDescriptor"))
            embedded = False
            descs = [desc]
            if sub == "/Type0":
                for df in _resolve(f.get("/DescendantFonts")) or []:
                    descs.append(_resolve(_resolve(df).get("/FontDescriptor")))
            for d in descs:
                if d and any(k in d for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                    embedded = True
            # une police standard (Helvetica, Times…) n'a pas besoin d'être incorporée
            std = base.split("+")[-1] in _STD14
            out[base] = out.get(base, (sub, embedded, std))
        except Exception:
            continue


_STD14 = {"Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique", "Courier", "Courier-Bold",
          "Courier-Oblique", "Courier-BoldOblique", "Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic",
          "Symbol", "ZapfDingbats", "Arial", "Arial-Bold", "Arial-Italic"}


def _colorspace_name(cs, depth=0):
    """Nom lisible d'un espace colorimétrique, en suivant les renvois (ICCBased, Indexed, Separation…)."""
    cs = _resolve(cs)
    if depth > 6 or cs is None:
        return set()
    if isinstance(cs, (str,)) or hasattr(cs, "startswith"):
        s = str(cs)
        if "RGB" in s:
            return {"rvb"}
        if "CMYK" in s:
            return {"cmjn"}
        if "Gray" in s:
            return {"gris"}
        return set()
    try:
        arr = list(cs)
    except Exception:
        return set()
    if not arr:
        return set()
    head = str(_resolve(arr[0]))
    if "ICCBased" in head and len(arr) > 1:
        stream = _resolve(arr[1])
        n = int(stream.get("/N", 0)) if stream else 0
        alt = stream.get("/Alternate") if stream else None
        if alt is not None:
            return _colorspace_name(alt, depth + 1)
        return {"gris" if n == 1 else "rvb" if n == 3 else "cmjn" if n == 4 else "icc"}
    if "Separation" in head or "DeviceN" in head:
        # tons directs (Pantone, vernis, découpe…)
        names = []
        if "Separation" in head and len(arr) > 1:
            names = [str(_resolve(arr[1])).lstrip("/")]
        elif len(arr) > 1:
            try:
                names = [str(_resolve(x)).lstrip("/") for x in _resolve(arr[1])]
            except Exception:
                names = []
        return {("ton direct:" + n) for n in names} or {"ton direct"}
    if "Indexed" in head and len(arr) > 1:
        return _colorspace_name(arr[1], depth + 1)
    return _colorspace_name(arr[0], depth + 1) if len(arr) == 1 else set()


def _image_placements(page):
    """Liste des images d'une page avec leur taille réelle à l'écran (via la matrice du flux), pour calculer le DPI.
    Renvoie [(nom, pixels_l, pixels_h, largeur_pt, hauteur_pt, espace_couleur_set, bits)]."""
    from pypdf.generic import ContentStream, NameObject
    res = _resolve(page.get("/Resources")) or {}
    xobjs = _resolve(res.get("/XObject")) or {}
    out = []
    try:
        content = ContentStream(page.get_contents(), page.pdf)
    except Exception:
        return out
    # on suit la pile de matrices (q/Q) et la matrice courante (cm) pour connaître la taille posée de chaque image
    ctm = [1, 0, 0, 1, 0, 0]
    stack = []

    def mul(m, n):
        a, b, c, d, e, f = m
        a2, b2, c2, d2, e2, f2 = n
        return [a * a2 + b * c2, a * b2 + b * d2, c * a2 + d * c2, c * b2 + d * d2,
                e * a2 + f * c2 + e2, e * b2 + f * d2 + f2]

    for operands, op in content.operations:
        o = op.decode() if isinstance(op, bytes) else str(op)
        if o == "q":
            stack.append(list(ctm))
        elif o == "Q":
            ctm = stack.pop() if stack else [1, 0, 0, 1, 0, 0]
        elif o == "cm" and len(operands) == 6:
            try:
                ctm = mul([float(x) for x in operands], ctm)
            except Exception:
                pass
        elif o == "Do" and operands:
            name = str(operands[0])
            xo = _resolve(xobjs.get(name))
            if xo is None:
                continue
            st = str(xo.get("/Subtype", ""))
            if st == "/Image":
                w = int(xo.get("/Width", 0))
                h = int(xo.get("/Height", 0))
                a, b, c, d = ctm[0], ctm[1], ctm[2], ctm[3]
                wpt = math.hypot(a, b)       # 1 unité de l'image = la largeur posée
                hpt = math.hypot(c, d)
                cs = _colorspace_name(xo.get("/ColorSpace")) if not xo.get("/ImageMask") else {"masque"}
                bits = int(xo.get("/BitsPerComponent", 8))
                out.append((name.lstrip("/"), w, h, wpt, hpt, cs, bits))
    return out


def _box(page, name):
    try:
        b = getattr(page, name)
        return [float(b.left), float(b.bottom), float(b.right), float(b.top)]
    except Exception:
        return None


# ==========================================================================
# CONTRÔLE AVANT IMPRESSION (préflight)
# ==========================================================================
@tool("preflight", "Contrôle avant impression", "pdf",
      "Vérifie un PDF avant de l'envoyer à l'imprimeur : couleurs, polices, résolution des images, fonds perdus.",
      accept=("pdf",), per_file=True, button="Contrôler",
      fields=[F("intent", "Destination", "seg", "offset", options=[["offset", "Offset / pro (CMJN)"],
                                                                    ["numerique", "Numérique / bureau"],
                                                                    ["ecran", "Écran / web (RVB)"]]),
              F("bleed", "Fond perdu attendu", "seg", "3", options=[["0", "Aucun"], ["3", "3 mm"], ["5", "5 mm"]]),
              F("dpi", "Résolution mini des images", "seg", "300", options=[["150", "150 dpi"], ["250", "250 dpi"],
                                                                            ["300", "300 dpi"], ["600", "600 dpi"]])],
      note="Moby lit la vraie structure du fichier : rien n'est deviné. Chaque alerte dit quoi corriger. "
           "Le contrôle ne modifie pas ton PDF.")
def t_preflight(ctx, f, o):
    r = T._reader(f)
    npages = len(r.pages)
    min_dpi = int(o["dpi"])
    want_bleed = float(o["bleed"]) * PT_PER_MM
    intent = o["intent"]
    ok, warn, bad = [], [], []       # constats : bon / à vérifier / bloquant

    # --- intention de sortie (profil ICC du PDF, ex. PDF/X)
    try:
        oi = _resolve(r.trailer["/Root"].get("/OutputIntents"))
        has_oi = bool(oi)
        oi_name = ""
        if has_oi:
            first = _resolve(oi[0])
            oi_name = str(first.get("/OutputConditionIdentifier", "")).strip() or str(first.get("/Info", "")).strip()
    except Exception:
        has_oi, oi_name = False, ""

    # --- polices
    fonts = {}
    for p in r.pages:
        res = _resolve(p.get("/Resources"))
        if res:
            _walk_fonts(res, fonts)
            xo = _resolve(res.get("/XObject")) or {}
            for k in list(xo.keys()):
                sub = _resolve(xo[k])
                if sub and str(sub.get("/Subtype", "")) == "/Form":
                    _walk_fonts(_resolve(sub.get("/Resources")) or {}, fonts)
    not_emb = [name for name, (sub, emb, std) in fonts.items() if not emb and not std]

    # --- couleurs et images
    colors = set()
    spot = set()
    imgs = []
    for i, p in enumerate(r.pages):
        res = _resolve(p.get("/Resources")) or {}
        for cs in list((_resolve(res.get("/ColorSpace")) or {}).values()):
            for c in _colorspace_name(cs):
                if c.startswith("ton direct:"):
                    spot.add(c.split(":", 1)[1])
                elif c.startswith("ton direct"):
                    spot.add("sans nom")
                else:
                    colors.add(c)
        for nm, w, h, wpt, hpt, cset, bits in _image_placements(p):
            for c in cset:
                if c.startswith("ton direct:"):
                    spot.add(c.split(":", 1)[1])
                elif not c.startswith("ton direct"):
                    colors.add(c)
            if wpt > 1 and hpt > 1 and "masque" not in cset:
                dpi_w = w / (wpt / 72.0)
                dpi_h = h / (hpt / 72.0)
                imgs.append((i + 1, nm, min(dpi_w, dpi_h), cset))
        ctx.step(70 * (i + 1) / npages, f"Analyse page {i + 1}/{npages}…")

    rvb = "rvb" in colors
    cmjn = "cmjn" in colors

    # --- tailles de page et fonds perdus
    sizes = []
    bleed_ok = 0
    for p in r.pages:
        media = _box(p, "mediabox")
        trim = _box(p, "trimbox") or _box(p, "cropbox")
        if media:
            sizes.append((round(media[2] - media[0]), round(media[3] - media[1])))
        if want_bleed > 0 and trim and media:
            m = min(trim[0] - media[0], media[2] - trim[2], trim[1] - media[1], media[3] - trim[3])
            if m >= want_bleed - 1:
                bleed_ok += 1
    uniq = sorted(set(sizes))

    # ---------- constats
    # couleurs
    if intent == "offset":
        if rvb and not cmjn:
            bad.append(["Couleurs en RVB", "Ton fichier est en RVB. L'offset imprime en CMJN : les couleurs vont changer. "
                                           "Convertis-le en CMJN (outil « Convertir en CMJN ») avec le bon profil."])
        elif rvb and cmjn:
            warn.append(["Mélange RVB et CMJN", "Des éléments sont encore en RVB. Convertis tout en CMJN pour éviter les surprises."])
        elif cmjn:
            ok.append(["Couleurs en CMJN", "Bon : le fichier est en CMJN, prêt pour l'offset."])
        if not has_oi:
            warn.append(["Pas de profil de sortie", "Le PDF n'a pas d'intention de sortie (profil ICC, ex. Fogra). "
                                                    "L'imprimeur saura quand même, mais un PDF/X est plus sûr."])
        else:
            ok.append(["Profil de sortie présent", f"Intention de sortie : {oi_name or 'profil ICC intégré'}."])
    elif intent == "ecran":
        if cmjn and not rvb:
            warn.append(["Couleurs en CMJN", "Pour un écran, le RVB est préférable (couleurs plus vives)."])
        else:
            ok.append(["Couleurs en RVB", "Adapté à l'écran."])
    else:
        ok.append(["Couleurs", "CMJN" if cmjn else ("RVB" if rvb else "niveaux de gris")])
    if spot:
        warn.append([f"Ton{'s' if len(spot) > 1 else ''} direct{'s' if len(spot) > 1 else ''} : {', '.join(sorted(spot))}",
                     "Encres spéciales (Pantone, vernis, découpe…). Normal si c'est voulu ; sinon l'imprimeur facturera "
                     "une passe en plus. Vérifie que c'est intentionnel."])

    # polices
    if not_emb:
        bad.append([f"{len(not_emb)} police{'s' if len(not_emb) > 1 else ''} non incorporée{'s' if len(not_emb) > 1 else ''}",
                    "Les polices ne sont pas dans le fichier : " + ", ".join(sorted(not_emb)[:6]) +
                    (f" (+{len(not_emb) - 6})" if len(not_emb) > 6 else "") +
                    ". Le texte risque de changer à l'impression. Réexporte en incorporant toutes les polices, "
                    "ou vectorise le texte."])
    elif fonts:
        ok.append(["Polices", "Toutes les polices sont incorporées (ou standard)."])

    # images
    low = [im for im in imgs if im[2] < min_dpi - 5]
    if low:
        worst = min(low, key=lambda x: x[2])
        bad.append([f"{len(low)} image{'s' if len(low) > 1 else ''} sous {min_dpi} dpi",
                    f"La plus faible est à {worst[2]:.0f} dpi (page {worst[0]}). En dessous de {min_dpi} dpi, "
                    "ça sera flou ou pixelisé à l'impression. Utilise des images plus grandes, ou agrandis-les "
                    "(outil « Agrandir »)."])
    elif imgs:
        ok.append([f"{len(imgs)} image{'s' if len(imgs) > 1 else ''}", f"Toutes au-dessus de {min_dpi} dpi. Net à l'impression."])

    # fonds perdus
    if want_bleed > 0:
        if bleed_ok == npages:
            ok.append([f"Fonds perdus {o['bleed']} mm", "Présents sur toutes les pages."])
        elif bleed_ok == 0:
            bad.append([f"Pas de fond perdu", f"Aucune page n'a {o['bleed']} mm de fond perdu. Si des éléments touchent le bord, "
                                              "un filet blanc peut apparaître après la coupe. Rajoute le débord à l'export."])
        else:
            warn.append([f"Fonds perdus incomplets", f"{bleed_ok} page{'s' if bleed_ok > 1 else ''} sur {npages} ont le "
                         f"fond perdu de {o['bleed']} mm. Vérifie les autres."])

    # tailles
    if len(uniq) == 1:
        w, h = uniq[0]
        ok.append(["Format", f"{_fmt_mm(w)} × {_fmt_mm(h)}" + _format_nom(w, h) + f" · {npages} page{'s' if npages > 1 else ''}"])
    else:
        warn.append(["Pages de tailles différentes", "Le fichier mélange " + ", ".join(f"{_fmt_mm(w)}×{_fmt_mm(h)}" for w, h in uniq[:4]) +
                     ". Normal pour une couverture + intérieur ; sinon, uniformise."])

    # --- rapport : bloquant d'abord, puis à vérifier, puis bon
    rows = []
    for icon, items in (("🛑", bad), ("⚠️", warn), ("✅", ok)):
        for title, detail in items:
            rows.append([icon, title, detail])
    ctx.step(100, "Contrôle terminé.")
    ctx.table(f"Contrôle · {os.path.basename(f)}", ["", "Point", "Détail"], rows)
    if bad:
        ctx.say(f"{len(bad)} problème{'s' if len(bad) > 1 else ''} à corriger avant d'imprimer"
                + (f" · {len(warn)} à vérifier" if warn else "") + ".")
    elif warn:
        ctx.say(f"Rien de bloquant · {len(warn)} point{'s' if len(warn) > 1 else ''} à vérifier.")
    else:
        ctx.say("Tout est bon : le fichier est prêt pour l'impression. ✅")


_FORMATS = {(595, 842): " (A4)", (842, 595): " (A4 paysage)", (842, 1191): " (A3)", (1191, 842): " (A3 paysage)",
            (420, 595): " (A5)", (595, 420): " (A5 paysage)", (709, 1001): " (B4)", (612, 792): " (Lettre US)",
            (2384, 3370): " (A0)", (1684, 2384): " (A1)", (1191, 1684): " (A2)"}


def _format_nom(w, h):
    for (fw, fh), nom in _FORMATS.items():
        if abs(w - fw) <= 3 and abs(h - fh) <= 3:
            return nom
    return ""


# ==========================================================================
# IMPOSITION (livret, planches, repères de coupe)
# ==========================================================================
@tool("impose", "Imposition", "pdf",
      "Prépare un PDF pour l'impression : livret plié, plusieurs pages par feuille, ou répéter une carte avec repères de coupe.",
      accept=("pdf",), per_file=True, button="Imposer",
      fields=[F("mode", "Type", "seg", "booklet", options=[["booklet", "Livret (pliage)"], ["nup", "Plusieurs par feuille"],
                                                           ["repeat", "Répéter (cartes de visite…)"]]),
              F("sheet", "Feuille", "seg", "a4", options=[["a4", "A4"], ["a3", "A3"], ["letter", "Lettre US"]]),
              F("orient", "Sens", "seg", "auto", options=[["auto", "Auto"], ["portrait", "Portrait"], ["paysage", "Paysage"]]),
              F("grid", "Disposition", "seg", "2x2", options=[["2x1", "2"], ["2x2", "4"], ["3x3", "9"], ["4x4", "16"]],
                show={"mode": ["nup", "repeat"]}),
              F("marks", "Repères de coupe", "toggle", True),
              F("gap", "Espace entre (mm)", "number", 0, min=0, max=30, step=1, unit="mm", show={"mode": ["nup", "repeat"]})])
def t_impose(ctx, f, o):
    from pypdf import PdfReader, PdfWriter, Transformation, PageObject
    from pypdf.generic import RectangleObject
    r = T._reader(f)
    src = r.pages
    n = len(src)
    sheets = {"a4": (595.28, 841.89), "a3": (841.89, 1190.55), "letter": (612, 792)}
    sw, sh = sheets[o["sheet"]]
    first = src[0]
    pw = float(first.mediabox.width)
    ph = float(first.mediabox.height)
    land = pw > ph
    if o["orient"] == "paysage" or (o["orient"] == "auto" and o["mode"] == "booklet" and not land):
        sw, sh = sh, sw       # livret : la feuille tourne pour deux pages côte à côte
    if o["orient"] == "portrait":
        sw, sh = (min(sw, sh), max(sw, sh))
    elif o["orient"] == "paysage":
        sw, sh = (max(sw, sh), min(sw, sh))
    w = PdfWriter()
    mark = 8 if o["marks"] else 0        # longueur des traits de coupe
    gap = float(o["gap"]) * PT_PER_MM if o["mode"] != "booklet" else 0

    def place(sheet, page, x, y, bw, bh):
        s = float(page.mediabox.width)
        t = float(page.mediabox.height)
        scale = min(bw / s, bh / t)
        tx = x + (bw - s * scale) / 2
        ty = y + (bh - t * scale) / 2
        sheet.merge_transformed_page(page, Transformation().scale(scale).translate(tx, ty))
        return scale, tx, ty, s * scale, t * scale

    def cutmarks(sheet, boxes):
        if not mark:
            return
        # traits de coupe fins (noir CMJN pur), tirés vers l'extérieur à chaque coin de chaque bloc
        lines = ["0 0 0 1 K", "0.3 w"]
        for (x, y, bw, bh) in boxes:
            for cx in (x, x + bw):
                lines.append(f"{cx:.2f} {max(0, y - mark):.2f} m {cx:.2f} {max(0, y - 1):.2f} l S")
                lines.append(f"{cx:.2f} {min(sh, y + bh + 1):.2f} m {cx:.2f} {min(sh, y + bh + mark):.2f} l S")
            for cy in (y, y + bh):
                lines.append(f"{max(0, x - mark):.2f} {cy:.2f} m {max(0, x - 1):.2f} {cy:.2f} l S")
                lines.append(f"{min(sw, x + bw + 1):.2f} {cy:.2f} m {min(sw, x + bw + mark):.2f} {cy:.2f} l S")
        _append_ops(sheet, "\n".join(lines))

    if o["mode"] == "booklet":
        # ordre d'imposition d'un livret : (n,1)(2,n-1)… sur des feuilles pliées en deux
        total = math.ceil(n / 4) * 4
        order = []
        a, b = total, 1
        for _ in range(total // 2):
            order.append(b if _ % 2 == 0 else a)
            order.append(a if _ % 2 == 0 else b)
            if _ % 2 == 0:
                a -= 1
            else:
                b += 1
        # chaque feuille = deux pages côte à côte (pli au centre)
        half = sw / 2
        i = 0
        sheet = None
        while i < len(order):
            if i % 2 == 0:
                sheet = PageObject.create_blank_page(width=sw, height=sh)
            for col in range(2):
                idx = order[i] - 1
                x = col * half
                if 0 <= idx < n:
                    place(sheet, src[idx], x, 0, half, sh)
                i += 1
            if i % 2 == 0:
                if mark:
                    cutmarks(sheet, [(0, 0, sw, sh)])        # repères au bord de la feuille
                w.add_page(sheet)
        ctx.say(f"Livret de {n} pages imposé sur {w.get_num_pages()} feuilles {o['sheet'].upper()} "
                "(imprime en recto-verso bord court, plie au centre).")
    else:
        cols, rows_ = (int(x) for x in o["grid"].split("x"))
        per = cols * rows_
        bw = (sw - (cols - 1) * gap) / cols
        bh = (sh - (rows_ - 1) * gap) / rows_
        pages = src if o["mode"] == "nup" else [first] * per
        total_sheets = 1 if o["mode"] == "repeat" else math.ceil(n / per)
        for sdx in range(total_sheets):
            sheet = PageObject.create_blank_page(width=sw, height=sh)
            boxes = []
            for k in range(per):
                gi = sdx * per + k if o["mode"] == "nup" else k
                page = pages[gi] if gi < len(pages) else None
                if page is None:
                    continue
                c = k % cols
                rr = k // cols
                x = c * (bw + gap)
                y = sh - (rr + 1) * bh - rr * gap
                place(sheet, page, x, y, bw, bh)
                boxes.append((x, y, bw, bh))
            if mark:
                cutmarks(sheet, boxes)
            w.add_page(sheet)
        if o["mode"] == "repeat":
            ctx.say(f"{per} exemplaires de la première page sur une feuille {o['sheet'].upper()}, avec repères de coupe.")
        else:
            ctx.say(f"{n} pages à {per} par feuille → {w.get_num_pages()} feuilles {o['sheet'].upper()}.")
    out = ctx.out(f, "_imposition", ".pdf")
    with open(out, "wb") as fh:
        w.write(fh)
    ctx.add(out)


def _append_ops(page, ops_str):
    """Ajoute des opérateurs de dessin par-dessus une page."""
    from pypdf.generic import DecodedStreamObject, NameObject, ArrayObject
    from pypdf.generic import ContentStream
    stream = DecodedStreamObject()
    stream.set_data(ops_str.encode("latin-1"))
    contents = page.get("/Contents")
    arr = ArrayObject()
    if contents is not None:
        c = contents.get_object()
        if isinstance(c, ArrayObject):
            arr.extend(c)
        else:
            arr.append(contents)
    ref = page.pdf._add_object(stream) if hasattr(page, "pdf") and page.pdf else None
    if ref is not None:
        arr.append(ref)
        page[NameObject("/Contents")] = arr


# ==========================================================================
# COMPARER DEUX PDF
# ==========================================================================
@tool("pdf_compare", "Comparer deux PDF", "pdf",
      "Montre tout ce qui change entre deux versions d'un PDF (un BAT corrigé, deux épreuves) : différences surlignées.",
      accept=("pdf",), per_file=False, min_files=2, button="Comparer",
      fields=[F("dpi", "Finesse", "seg", "150", options=[["100", "Rapide"], ["150", "Normale"], ["250", "Fine"]])],
      note="Ajoute les deux PDF : l'ancien d'abord, le nouveau ensuite. Moby crée un PDF où chaque différence est "
           "entourée en rouge, page par page.")
def t_pdf_compare(ctx, files, o):
    import pypdfium2 as pdfium
    import numpy as np
    if len(files) < 2:
        raise ToolError("Ajoute deux PDF à comparer.")
    a, b = files[0], files[1]
    dpi = int(o["dpi"])
    scale = dpi / 72.0
    da = pdfium.PdfDocument(a)
    db = pdfium.PdfDocument(b)
    na, nb = len(da), len(db)
    pages = max(na, nb)
    out_imgs = []
    changed = 0
    for i in range(pages):
        ctx.step(90 * i / pages, f"Comparaison page {i + 1}/{pages}…")
        ia = _render(da, i, scale) if i < na else None
        ib = _render(db, i, scale) if i < nb else None
        if ia is None:
            out_imgs.append(_label(ib, "Page ajoutée", (0, 150, 0)))
            changed += 1
            continue
        if ib is None:
            out_imgs.append(_label(ia, "Page supprimée", (200, 0, 0)))
            changed += 1
            continue
        if ia.size != ib.size:
            ib = ib.resize(ia.size)
        arr_a = np.asarray(ia.convert("L"), dtype=np.int16)
        arr_b = np.asarray(ib.convert("L"), dtype=np.int16)
        diff = np.abs(arr_a - arr_b) > 28
        comp = ib.convert("RGB")
        if diff.any():
            changed += 1
            comp = _mark_diff(comp, diff)
        out_imgs.append(comp)
    if not out_imgs:
        raise ToolError("Rien à comparer.")
    out = ctx.out(b, "_comparaison", ".pdf")
    out_imgs[0].save(out, save_all=True, append_images=out_imgs[1:], resolution=dpi)
    ctx.add(out)
    ctx.step(100)
    if changed:
        ctx.say(f"{changed} page{'s' if changed > 1 else ''} sur {pages} présente{'nt' if changed > 1 else ''} des "
                "différences (entourées en rouge).")
    else:
        ctx.say("Les deux PDF sont identiques à l'image près. ✅")


def _render(doc, i, scale):
    page = doc[i]
    bmp = page.render(scale=scale)
    return bmp.to_pil().convert("RGB")


def _label(img, text, color):
    im = img.convert("RGB")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, im.width - 1, im.height - 1], outline=color, width=6)
    d.rectangle([0, 0, 320, 44], fill=color)
    d.text((12, 12), text, fill="white")
    return im


def _mark_diff(img, diff):
    import numpy as np
    import cv2
    # on regroupe les pixels qui changent et qui se touchent, et on entoure chaque zone
    mask = diff.astype(np.uint8)
    mask = cv2.dilate(mask, np.ones((7, 7), np.uint8), iterations=1)      # relie les lettres d'un même mot
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    d = ImageDraw.Draw(img)
    for k in range(1, n):
        x, y, bw, bh, area = stats[k]
        if area < 8:
            continue
        d.rectangle([x - 4, y - 4, x + bw + 4, y + bh + 4], outline=(230, 0, 0), width=3)
    return img


# ==========================================================================
# PDF SCANNÉ → CHERCHABLE (OCR par-dessus l'image)
# ==========================================================================
@tool("pdf_ocr", "Scan → PDF cherchable", "pdf",
      "Rend un PDF scanné sélectionnable et cherchable : le texte est reconnu et posé, invisible, par-dessus l'image.",
      accept=("pdf",), per_file=True, button="Rendre cherchable",
      fields=[F("lang", "Langue", "seg", "fr", options=[["fr", "Français"], ["en", "Anglais"]])],
      note="L'image de ton scan n'est pas touchée : on ajoute juste le texte reconnu par-dessus, de façon invisible. "
           "Utilise la reconnaissance intégrée à Windows / macOS.")
def t_pdf_ocr(ctx, f, o):
    import pypdfium2 as pdfium
    import petits as PT
    from pypdf import PdfReader, PdfWriter
    doc = pdfium.PdfDocument(f)
    n = len(doc)
    pages_imgs = []
    all_words = []
    for i in range(n):
        ctx.step(80 * i / n, f"Lecture page {i + 1}/{n}…")
        page = doc[i]
        w_pt = page.get_width()
        h_pt = page.get_height()
        bmp = page.render(scale=300 / 72.0)      # 300 dpi pour une bonne reconnaissance
        im = bmp.to_pil().convert("RGB")
        try:
            _, words = PT.ocr_words(im, o["lang"])
        except Exception as e:
            log_error(f"pdf_ocr page {i}: {e}")
            words = []
        sx = w_pt / im.width
        sy = h_pt / im.height
        all_words.append((w_pt, h_pt, im, [(t, x * sx, y * sy, ww * sx, hh * sy) for (t, x, y, ww, hh) in words]))
    # on reconstruit un PDF : image de la page + couche texte invisible
    out = ctx.out(f, "_cherchable", ".pdf")
    _write_searchable(out, all_words)
    ctx.add(out)
    total = sum(len(w[3]) for w in all_words)
    ctx.say(f"{total} mots reconnus sur {n} page{'s' if n > 1 else ''}. Tu peux maintenant chercher et copier le texte.")


def _write_searchable(out, pages):
    """Écrit un PDF : chaque page = l'image scannée + le texte reconnu posé invisible (mode de rendu 3)."""
    import struct
    from pypdf import PdfWriter
    from pypdf.generic import (DecodedStreamObject, NameObject, DictionaryObject, ArrayObject, FloatObject,
                               NumberObject, TextStringObject, StreamObject)
    import zlib
    buf = io.BytesIO()
    # on passe par une écriture PDF manuelle simple et robuste (reportlab n'est pas garanti présent)
    objects = []

    def add(obj):
        objects.append(obj)
        return len(objects)

    def esc(s):
        # la couche texte invisible est écrite en WinAnsi (cp1252) : couvre tout le français (é, œ, €…) ;
        # un caractère hors de cette table (rare dans un scan fr/en) devient « ? », sans gêner la recherche
        s = s.encode("cp1252", "replace").decode("cp1252")
        return s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

    pages_refs = []
    font_ref = None
    for (w_pt, h_pt, im, words) in pages:
        # image en JPEG
        ib = io.BytesIO()
        im.save(ib, "JPEG", quality=85)
        data = ib.getvalue()
        img_obj = f"<< /Type /XObject /Subtype /Image /Width {im.width} /Height {im.height} /ColorSpace /DeviceRGB " \
                  f"/BitsPerComponent 8 /Filter /DCTDecode /Length {len(data)} >>\nstream\n".encode("latin-1") + data + b"\nendstream"
        img_i = add(img_obj)
        # flux de contenu : image à la taille de la page + texte invisible
        parts = [f"q {w_pt:.2f} 0 0 {h_pt:.2f} 0 0 cm /Im Do Q".encode("cp1252")]
        if words:
            parts.append(b"BT 3 Tr /F1 10 Tf")
            for (t, x, y, ww, hh) in words:
                if not t.strip() or hh <= 0:
                    continue
                size = max(1.0, hh * 0.8)
                ty = h_pt - y - hh      # repère PDF : origine en bas
                sz = size
                # texte invisible (mode de rendu 3) posé à l'emplacement du mot : sélection et recherche justes
                parts.append(f"{sz:.2f} Tf 1 0 0 1 {x:.2f} {ty:.2f} Tm ({esc(t)}) Tj".encode("cp1252", "replace"))
            parts.append(b"ET")
        content = b"\n".join(parts)
        cs = zlib.compress(content)
        c_obj = f"<< /Length {len(cs)} /Filter /FlateDecode >>\nstream\n".encode("latin-1") + cs + b"\nendstream"
        c_i = add(c_obj)
        pages_refs.append((w_pt, h_pt, img_i, c_i))
    # police avec encodage WinAnsi (cp1252) : le texte invisible couvre tout le français
    font_ref = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    # pages
    kids = []
    pages_node_i = len(objects) + len(pages_refs) + 1
    page_obj_is = []
    for (w_pt, h_pt, img_i, c_i) in pages_refs:
        po = (f"<< /Type /Page /Parent {pages_node_i} 0 R /MediaBox [0 0 {w_pt:.2f} {h_pt:.2f}] "
              f"/Resources << /XObject << /Im {img_i} 0 R >> /Font << /F1 {font_ref} 0 R >> >> "
              f"/Contents {c_i} 0 R >>").encode("latin-1")
        page_obj_is.append(add(po))
    kids_str = " ".join(f"{i} 0 R" for i in page_obj_is)
    pages_node = f"<< /Type /Pages /Count {len(page_obj_is)} /Kids [{kids_str}] >>".encode("latin-1")
    pages_node_actual = add(pages_node)
    root_i = add(f"<< /Type /Catalog /Pages {pages_node_actual} 0 R >>".encode("latin-1"))
    # écriture avec table xref
    out_b = io.BytesIO()
    out_b.write(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(out_b.tell())
        out_b.write(f"{i} 0 obj\n".encode("latin-1"))
        out_b.write(obj if isinstance(obj, bytes) else str(obj).encode("latin-1"))
        out_b.write(b"\nendobj\n")
    xref_pos = out_b.tell()
    out_b.write(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    out_b.write(b"0000000000 65535 f \n")
    for off in offsets:
        out_b.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    out_b.write(f"trailer\n<< /Size {len(objects) + 1} /Root {root_i} 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode("latin-1"))
    with open(out, "wb") as fh:
        fh.write(out_b.getvalue())
