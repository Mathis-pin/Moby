"""Clips TikTok : une longue vidéo (live, podcast, film, vlog) → ses meilleurs moments, en 9:16, sous-titrés mot par mot.

1. Whisper transcrit mot par mot (avec les temps de chaque mot).
2. Les mots deviennent des phrases ; on mesure l'énergie du son et les coupes de plans.
3. L'IA locale (Qwen, la même que la dictée) lit la transcription et choisit les moments qui tiennent seuls :
   une histoire, une blague, une réaction, une info qui surprend. Sans elle (Mac, pas installée), Moby choisit
   d'après le son, le rythme et les mots (rires, exclamations, questions).
4. Chaque moment commence au début d'une phrase et finit à la fin d'une idée ; trop long, il devient « Partie 1, 2… ».
5. Recadrage vertical (suit le visage, ou image entière sur fond flou), sous-titres animés mot par mot, son à -14 LUFS.
6. Les clips vont dans la bibliothèque, avec titre, légende et hashtags, et un calendrier de publication.
   Moby ne publie rien lui-même : il prépare, tu publies.
"""
import os
import re
import json
import math
import time
import uuid
import shutil
import base64
import tempfile
import threading
import subprocess

import outils as O
from outils import DEP_DIR, IS_WIN, log_error, ffmpeg_exe, video_enc_args, read_json, write_json
import tools as T
from tools import tool, F, ToolError, vinfo
import ia as IA

WORK = os.path.join(O.WORK_DIR, "clips")
IA.NEEDS["clips_make"] = [IA._WH, ["whisper_turbo"], ["yunet"]]       # l'IA de choix (Qwen) est conseillée, pas obligatoire
LIB_PATH = os.path.join(O.DATA_DIR, "clips.json")
THUMBS = os.path.join(O.DATA_DIR, "clips_miniatures")
_LOCK = threading.RLock()

# durées (secondes) : min, cible, max d'un clip (au-delà du max : plusieurs parties si demandé)
DURATIONS = {"auto": (20, 35, 60), "court": (10, 20, 30), "moyen": (30, 45, 60), "long": (45, 70, 90)}
LAUGH = re.compile(r"\b(?:(?:ha|hi|he){2,}|mdr+|ptdr+|xptdr|lol|rires?|\(rires?\)|\[rires?\])\b", re.I)
STRONG = re.compile(r"\b(?:incroyable|jamais|wsh|wesh|putain|grave|s[ée]rieux|attends?|regarde[zs]?|choqu[ée]|dingue|ouf|"
                    r"truc de fou|personne|secret|v[ée]rit[ée]|probl[èe]me|argent|pourquoi|comment|first|never|crazy|insane)\b", re.I)


# ==========================================================================
# 1. Transcription mot par mot
# ==========================================================================
def _words(ctx, f, lang, wav, span):
    wk = IA.whisper_key()
    model = "whisper_turbo"
    IA.need(wk, model)
    exe = IA.path_of(wk)
    tmp = os.path.dirname(wav)
    base = os.path.join(tmp, "mots")
    a, b = span
    cmd = [exe, "-m", IA.path_of(model), "-f", wav, "-l", lang, "-oj", "-of", base, "-ml", "1", "-sow",
           "-t", str(max(2, (os.cpu_count() or 4) - 1))]
    vad = IA.path_of(wk, "silero-vad.bin")
    if os.path.isfile(vad):
        cmd += ["--vad", "-vm", vad]

    def parse(line):
        m = re.search(r"progress\s*=\s*(\d+)%", line)
        if m:
            ctx.step(a + (b - a) * int(m.group(1)) / 100, f"Transcription… {m.group(1)} %")
    ctx.step(a, "Transcription : chargement du modèle…")
    rc, tail = ctx.proc(cmd, cwd=os.path.dirname(exe), parse=parse)
    if rc != 0 or not os.path.isfile(base + ".json"):
        raise ToolError("Whisper a échoué : " + (tail[-1] if tail else f"code {rc}"))
    data = json.load(open(base + ".json", encoding="utf-8", errors="replace"))
    out = []
    for s in data.get("transcription", []):
        w = (s.get("text") or "").strip()
        if not w or re.fullmatch(r"[\[\(][^\]\)]*[\]\)]|[♪♫*]+", w):
            continue
        t0, t1 = s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000
        if out and not re.match(r"[\w«\"'(¿¡-]", w):      # ponctuation seule : collée au mot d'avant
            out[-1]["w"] += w
            out[-1]["t1"] = max(out[-1]["t1"], t1)
            continue
        out.append({"w": w, "t0": t0, "t1": max(t1, t0 + 0.05)})
    return out


def sentences(words):
    """Mots → phrases : coupe sur . ? ! …, sur une pause de plus de 0,8 s, ou au-delà de 28 mots."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (nxt["t0"] - w["t1"]) if nxt else 9
        if re.search(r"[.?!…]['\"»)]*$", w["w"]) or gap > 0.8 or len(cur) >= 28 or not nxt:
            out.append({"t0": cur[0]["t0"], "t1": cur[-1]["t1"], "text": " ".join(x["w"] for x in cur), "words": cur})
            cur = []
    return out


# ==========================================================================
# 2. Signaux : énergie du son, coupes de plans
# ==========================================================================
def _energy(wav):
    """Niveau (dB) toutes les 100 ms, d'un WAV 16 kHz mono."""
    import wave
    import numpy as np
    with wave.open(wav, "rb") as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    hop = 1600
    n = len(x) // hop
    if n < 1:
        return np.zeros(1, np.float32)
    x = x[:n * hop].reshape(n, hop)
    return 10 * np.log10((x * x).mean(axis=1) + 1e-9)


def _cuts(ctx, f, dur, span):
    """Instants des changements de plan (image réduite, 4 images par seconde)."""
    ff = ffmpeg_exe()
    cuts = []
    a, b = span

    def parse(line):
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            cuts.append(float(m.group(1)))
        m = re.search(r"out_time_us=(\d+)", line)
        if m and dur > 0:
            ctx.step(a + (b - a) * min(1.0, int(m.group(1)) / 1e6 / dur), "Repérage des changements de plan…")
    cmd = [ff, "-hide_banner", "-nostats", "-progress", "pipe:1", "-skip_frame", "nokey", "-i", f, "-an",
           "-vf", "fps=4,scale=256:-2,select='gt(scene\\,0.32)',showinfo", "-f", "null", "-"]
    try:
        ctx.proc(cmd, parse=parse)
    except (T.Stop, T.Later):
        raise
    except Exception as e:
        log_error(f"clips coupes: {e!r}")
    return sorted(set(round(c, 2) for c in cuts))


def _score_sentences(sents, energy):
    """Note « intérêt » de chaque phrase, sans IA : son plus fort que d'habitude, exclamations, rires, mots forts."""
    import numpy as np
    med = float(np.median(energy)) if len(energy) else -40
    sd = float(np.std(energy)) or 1.0
    for s in sents:
        a, b = int(s["t0"] * 10), max(int(s["t0"] * 10) + 1, int(s["t1"] * 10))
        seg = energy[a:b]
        loud = (float(np.percentile(seg, 90)) - med) / sd if len(seg) else 0
        dur = max(0.5, s["t1"] - s["t0"])
        rate = len(s["words"]) / dur
        t = s["text"]
        s["score"] = (0.9 * max(-1.0, min(3.0, loud)) + 0.6 * t.count("!") + 0.35 * t.count("?") + 1.2 * len(LAUGH.findall(t))
                      + 0.5 * len(STRONG.findall(t)) + 0.15 * max(0.0, rate - 2.5))
    return sents


# ==========================================================================
# 3. Choix des moments (IA locale, ou règles)
# ==========================================================================
SYS_PICK = ("Tu es monteur vidéo pour TikTok. On te donne la transcription d'un extrait de vidéo, phrase par phrase, avec son numéro "
            "et l'heure. Repère les meilleurs moments à publier en clip : une histoire complète, une blague qui fait rire, une réaction "
            "forte, une info qui surprend, un clash, une phrase choc, un conseil utile. Chaque moment doit se comprendre seul, sans "
            "contexte : il commence par une phrase qui accroche (jamais au milieu d'une idée) et finit quand l'idée est finie (une "
            "chute, une réponse, une conclusion). Ignore les passages creux (bonjour, technique, silences, pubs). "
            "Réponds uniquement en JSON : une liste d'objets {\"debut\": numéro de la première phrase, \"fin\": numéro de la dernière, "
            "\"score\": de 1 à 10, \"titre\": titre court et accrocheur (5 à 8 mots), \"description\": légende TikTok d'une ou deux "
            "phrases qui donne envie de regarder, sans hashtag, \"hashtags\": 3 à 5 hashtags pertinents}. Ne garde que les vrais bons "
            "moments (score 7 ou plus). S'il n'y en a aucun, réponds [].")


def _llm_ready(timeout=150):
    """Démarre le petit modèle de texte local (celui de la dictée) ; None s'il n'est pas installé ou ne démarre pas."""
    try:
        import dictee as DIC
    except Exception:
        return None
    ed = DIC.EDITOR
    if ed.missing():
        return None
    ed.start()
    t0 = time.time()
    while not ed.ready.wait(0.5):
        if ed.error or not ed.alive() or time.time() - t0 > timeout:
            return None
    return ed


def _ask_llm(ed, msgs, max_tokens=900):
    ed.used = time.time()
    d = ed._http(ed.port, "/v1/chat/completions", {"messages": msgs, "temperature": 0.3, "max_tokens": max_tokens,
                                                   "chat_template_kwargs": {"enable_thinking": False}}, 240)
    ed.used = time.time()
    return d["choices"][0]["message"]["content"] or ""


def _parse_json_list(txt):
    txt = re.sub(r"```(?:json)?", "", txt)
    a, b = txt.find("["), txt.rfind("]")
    if a >= 0 and b > a:
        try:
            v = json.loads(txt[a:b + 1])
            return [x for x in v if isinstance(x, dict)]
        except ValueError:
            pass
    out = []
    for m in re.finditer(r"\{[^{}]*\}", txt):
        try:
            out.append(json.loads(m.group(0)))
        except ValueError:
            pass
    return out


def _mmss(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60:02d}:{t % 60:02d}"


def _llm_moments(ctx, ed, sents, dmin, dmax, span):
    """Fait lire la transcription à l'IA par morceaux d'environ 5000 caractères (avec un recouvrement)."""
    a, b = span
    chunks, cur, size = [], [], 0
    for i, s in enumerate(sents):
        line = f"[{i}] ({_mmss(s['t0'])}) {s['text']}"
        cur.append(line)
        size += len(line)
        if size > 5000:
            chunks.append(cur)
            cur = cur[-6:]                  # recouvrement : une histoire à cheval n'est pas coupée
            size = sum(len(x) for x in cur)
    if cur and (not chunks or len(cur) > 6):
        chunks.append(cur)
    found = []
    for k, ch in enumerate(chunks):
        ctx.step(a + (b - a) * k / max(1, len(chunks)), f"L'IA cherche les bons moments… ({k + 1}/{len(chunks)})")
        user = (f"Durée visée pour un clip : entre {dmin} et {dmax} secondes (les longues histoires peuvent aller au-delà, elles seront "
                "découpées en plusieurs parties).\n\nTranscription :\n" + "\n".join(ch))
        try:
            got = _parse_json_list(_ask_llm(ed, [{"role": "system", "content": SYS_PICK}, {"role": "user", "content": user}]))
        except Exception as e:
            log_error(f"clips IA: {e!r}")
            continue
        for g in got:
            try:
                i0, i1 = int(g.get("debut")), int(g.get("fin"))
            except (TypeError, ValueError):
                continue
            if not (0 <= i0 <= i1 < len(sents)):
                continue
            tags = g.get("hashtags") or []
            if isinstance(tags, str):
                tags = re.findall(r"#?\w+", tags)
            found.append({"i0": i0, "i1": i1, "score": float(g.get("score") or 7), "title": str(g.get("titre") or "").strip()[:90],
                          "desc": str(g.get("description") or "").strip()[:600],
                          "tags": ["#" + t.lstrip("#") for t in tags if str(t).strip("# ")][:6], "ia": True})
    return found


CONNECT = re.compile(r"^(?:et|mais|donc|bref|alors|du coup|parce que?|puis|ensuite|enfin|ouais|hahaha|haha|mdr|ptdr|and|but|so)\b", re.I)
HOOK = re.compile(r"(?:\?|^(?:attends?|écoute[zs]?|regarde[zs]?|je vais vous|il faut que je|vous savez|imagine[zs]?|le pire|la vérité|"
                  r"personne|pourquoi|comment|c'est quoi|est-ce que|tu sais))", re.I)


def _rule_moments(sents, dmin, dtarget, dmax):
    """Sans IA : fenêtres de phrases notées sur leur intérêt. Une bonne fenêtre commence par une accroche après une pause
    (jamais par « et », « bref » ou un rire), garde son moment fort au milieu ou à la fin, et finit sur une chute."""
    out = []
    n = len(sents)
    for i in range(n):
        first = sents[i]["text"].strip()
        gap = sents[i]["t0"] - sents[i - 1]["t1"] if i else 9
        start_ok = (0.7 if HOOK.search(first) else 0) + (0.4 if gap > 0.6 else 0) - (1.6 if CONNECT.search(first) else 0)
        tot, peak, peak_at, j = 0.0, -9.0, i, i
        while j < n and sents[j]["t1"] - sents[i]["t0"] <= dmax * 1.6:
            tot += sents[j]["score"]
            if sents[j]["score"] > peak:
                peak, peak_at = sents[j]["score"], j
            d = sents[j]["t1"] - sents[i]["t0"]
            if d >= dmin:
                closing = 0.6 if re.search(r"[!?.…]['\"»)]*$", sents[j]["text"]) else -0.4
                after = 0.5 if (peak_at - i) >= (j - i) * 0.3 else -0.3      # le moment fort n'est pas tout au début
                mean = tot / (j - i + 1)
                out.append({"i0": i, "i1": j, "score": 5 + mean * 1.2 + 0.35 * peak + closing + start_ok + after
                            - 0.4 * abs(d - dtarget) / dtarget, "ia": False})
            j += 1
    return out


def _quiet_moments(cuts, energy, dur, dmin, dmax):
    """Peu de paroles (film muet, musique, gameplay) : des plans entre deux coupes, notés sur l'énergie et le rythme."""
    import numpy as np
    pts = [0.0] + [c for c in cuts if 0 < c < dur] + [dur]
    out = []
    for i in range(len(pts) - 1):
        for j in range(i + 1, len(pts)):
            d = pts[j] - pts[i]
            if d > dmax:
                break
            if d < max(6, dmin * 0.6):
                continue
            seg = energy[int(pts[i] * 10):int(pts[j] * 10)]
            if not len(seg):
                continue
            score = 5 + (float(np.percentile(seg, 90)) - float(np.median(energy))) / (float(np.std(energy)) or 1) + 0.25 * (j - i)
            out.append({"t0": pts[i], "t1": pts[j], "score": score, "ia": False})
    return out


def _split_parts(sents, i0, i1, dmax, dmin):
    """Une longue histoire → parties de durée proche, coupées entre deux phrases (jamais au milieu d'une phrase)."""
    total = sents[i1]["t1"] - sents[i0]["t0"]
    n = max(1, math.ceil(total / dmax))
    while n > 1 and total / n < dmin:
        n -= 1
    if n == 1:
        return [(i0, i1)]
    parts, start = [], i0
    for k in range(1, n):
        goal = sents[i0]["t0"] + total * k / n
        best = min(range(start, i1), key=lambda j: abs(sents[j]["t1"] - goal) - (0.8 if re.search(r"[.?!…]$", sents[j]["text"]) else 0))
        parts.append((start, best))
        start = best + 1
    parts.append((start, i1))
    return [p for p in parts if p[0] <= p[1]]


def _merge_close(sents, found, dmax, gap=20.0):
    """Deux moments voisins sur le même sujet (moins de 20 s d'écart) → une seule histoire, découpée ensuite en parties."""
    found = sorted(found, key=lambda m: m["i0"])
    out = []
    for m in found:
        p = out[-1] if out else None
        if p and m["i0"] <= p["i1"] + 1 or p and sents[m["i0"]]["t0"] - sents[p["i1"]]["t1"] < gap \
                and sents[max(m["i1"], p["i1"])]["t1"] - sents[p["i0"]]["t0"] < dmax * 4:
            best = p if p["score"] >= m["score"] else m
            out[-1] = dict(best, i0=min(p["i0"], m["i0"]), i1=max(p["i1"], m["i1"]), score=max(p["score"], m["score"]) + 1.5,
                           tags=list(dict.fromkeys(best.get("tags", []) + p.get("tags", []) + m.get("tags", [])))[:6])
        else:
            out.append(dict(m))
    return out


def _clean_text(c):
    """Légende sans hashtags (ils sont à part), hashtags en minuscules et sans doublon."""
    c["desc"] = re.sub(r"\s*#[\w\u00C0-\u017F]+", "", c.get("desc") or "").strip()
    tags = []
    for t in c.get("tags") or []:
        t = "#" + re.sub(r"[^\w\u00C0-\u017F]", "", str(t).lower())
        if len(t) > 2 and t not in tags:
            tags.append(t)
    c["tags"] = tags[:6]


def choose(sents, cuts, energy, dur, llm_found, opts):
    """Les moments retenus : [{t0, t1, score, title, desc, tags, part, parts, series}], du meilleur au moins bon."""
    dmin, dtarget, dmax = DURATIONS.get(opts.get("length"), DURATIONS["auto"])
    talk = sum(s["t1"] - s["t0"] for s in sents)
    cands = []
    if sents and talk > dur * 0.15:
        found = llm_found or []
        # l'IA a choisi : on garde ses moments, renforcés par les signaux ; ailleurs, les règles comblent
        for m in found:
            m["score"] = m["score"] * 10 + min(15.0, sum(s["score"] for s in sents[m["i0"]:m["i1"] + 1]) / (m["i1"] - m["i0"] + 1) * 4)
        found = _merge_close(sents, found, dmax)
        cands = found + ([m for m in _rule_moments(sents, dmin, dtarget, dmax) if m["score"] > 6.2] if not found else [])
        if not found:
            for m in cands:
                m["score"] *= 10
    else:
        cands = [dict(m, score=m["score"] * 10) for m in _quiet_moments(cuts, energy, dur, dmin, dmax)]
    cands.sort(key=lambda m: -m["score"])
    want = opts.get("count", "auto")
    limit = 200 if want == "max" else max(3, min(40, round(dur / 150))) if want == "auto" else int(want)
    taken, out, series = [], [], 0
    for m in cands:
        if want == "max" and m["score"] < (65 if m.get("ia") else 62):
            continue
        if "i0" in m:
            i0, i1 = m["i0"], m["i1"]
            # trop court : on ajoute les phrases suivantes (ou, à défaut, celles d'avant) ;
            # trop long sans parties : on coupe à la fin d'une phrase
            while sents[i1]["t1"] - sents[i0]["t0"] < dmin:
                if i1 + 1 < len(sents) and sents[i1 + 1]["t0"] - sents[i1]["t1"] < 2.5:
                    i1 += 1
                elif i0 > 0 and sents[i0]["t0"] - sents[i0 - 1]["t1"] < 2.5:
                    i0 -= 1
                else:
                    break
            if sents[i1]["t1"] - sents[i0]["t0"] > dmax and not opts.get("parts", True):
                while i1 > i0 and sents[i1]["t1"] - sents[i0]["t0"] > dmax:
                    i1 -= 1
            t0, t1 = sents[i0]["t0"], sents[i1]["t1"]
            if any(t0 < b - 1 and t1 > a + 1 for a, b in taken):
                continue
            taken.append((t0, t1))
            pieces = _split_parts(sents, i0, i1, dmax, dmin) if opts.get("parts", True) else [(i0, i1)]
            series += 1
            for k, (a, b) in enumerate(pieces):
                nxt = sents[b + 1]["t0"] if b + 1 < len(sents) else dur
                out.append({"t0": max(0.0, sents[a]["t0"] - 0.12), "t1": min(dur, sents[b]["t1"] + 0.35, nxt - 0.05),
                            "score": m["score"], "title": m.get("title", ""), "desc": m.get("desc", ""), "tags": m.get("tags", []),
                            "part": k + 1, "parts": len(pieces), "series": series, "i0": a, "i1": b})
        else:
            t0, t1 = m["t0"], m["t1"]
            if any(t0 < b - 1 and t1 > a + 1 for a, b in taken):
                continue
            taken.append((t0, t1))
            series += 1
            out.append({"t0": t0, "t1": t1, "score": m["score"], "title": "", "desc": "", "tags": [], "part": 1, "parts": 1,
                        "series": series})
        if len({c["series"] for c in out}) >= limit:
            break
    return out


def _fallback_text(c, sents):
    """Titre et légende sans IA : la phrase la plus forte du moment."""
    if c.get("title"):
        return
    if "i0" in c:
        ss = sents[c["i0"]:c["i1"] + 1]
        best = max(ss, key=lambda s: s["score"]) if ss else None
        txt = best["text"] if best else ""
    else:
        txt = ""
    words = txt.split()
    c["title"] = (" ".join(words[:9]) + ("…" if len(words) > 9 else "")) if words else "Moment fort"
    c["desc"] = c.get("desc") or (txt[:150] if txt else "")
    c["tags"] = c.get("tags") or ["#fyp", "#pourtoi"]


# ==========================================================================
# 4. Rendu : recadrage 9:16, sous-titres mot par mot, partie x/y
# ==========================================================================
STYLES = {
    # nom : (couleur du texte, couleur du mot dit, contour, taille, majuscules)
    "tiktok": ("&H00FFFFFF", "&H0000E5FF", 9, 92, True),      # blanc, mot en jaune
    "vert": ("&H00FFFFFF", "&H0045F25B", 9, 92, True),        # blanc, mot en vert
    "simple": ("&H00FFFFFF", "&H00FFFFFF", 7, 80, False),     # blanc, sans surlignage
    "karaoke": ("&H00B0B0B0", "&H00FFFFFF", 8, 88, True),     # gris, le mot dit s'allume en blanc
}


def _font():
    """Inter Black (dérivée de la police de Moby), rangée dans les dépendances. (dossier, nom de famille)"""
    d = os.path.join(DEP_DIR, "polices", "clips")
    p = os.path.join(d, "inter-900.ttf")
    if not os.path.isfile(p):
        try:
            from fontTools.ttLib import TTFont
            os.makedirs(d, exist_ok=True)
            f = TTFont(os.path.join(O.RES_DIR, "ui", "inter.woff2"))
            if "fvar" in f:
                from fontTools.varLib import instancer
                lim = {a.axisTag: (900 if a.axisTag == "wght" else a.defaultValue) for a in f["fvar"].axes}
                f = instancer.instantiateVariableFont(f, lim)
            for rec in f["name"].names:             # un seul nom simple, que libass retrouve
                if rec.nameID in (1, 4, 16):
                    rec.string = "Moby Clips"
                elif rec.nameID in (2, 17):
                    rec.string = "Regular"
                elif rec.nameID == 6:
                    rec.string = "MobyClips-Regular"
            f.flavor = None
            f.save(p + ".tmp")
            os.replace(p + ".tmp", p)
        except Exception as e:
            log_error(f"clips police: {e!r}")
            return "", "Arial Black" if IS_WIN else "Arial"
    return d, "Moby Clips"


def _ass_time(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _ass_esc(s):
    return s.replace("\\", "").replace("{", "(").replace("}", ")")


def make_ass(path, words, t0, t1, style, family, part, parts, title=""):
    """Sous-titres façon TikTok : 1 à 3 mots à la fois, le mot prononcé surligné et légèrement grossi."""
    col, hi, outline, size, upper = STYLES.get(style, STYLES["tiktok"])
    lines = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
             "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
             "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
             f"Style: Mots,{family},{size},{col},{col},&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,{outline},3,2,70,70,560,1",
             f"Style: Haut,{family},64,&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,0,0,0,0,100,100,1,0,1,7,2,8,80,80,250,1", "",
             "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    ws = [w for w in words if w["t1"] > t0 and w["t0"] < t1]
    # groupes : 3 mots au plus, ou 16 caractères, coupés sur la ponctuation et les pauses
    groups, cur = [], []
    for i, w in enumerate(ws):
        cur.append(w)
        nxt = ws[i + 1] if i + 1 < len(ws) else None
        text_len = sum(len(x["w"]) + 1 for x in cur)
        if (not nxt or len(cur) >= 3 or text_len >= 16 or re.search(r"[.,?!;:…]$", w["w"]) or (nxt["t0"] - w["t1"]) > 0.35):
            groups.append(cur)
            cur = []
    prev_end = -9.0
    for gi, g in enumerate(groups):
        g_end = (groups[gi + 1][0]["t0"] if gi + 1 < len(groups) else g[-1]["t1"] + 0.4)
        g_end = min(g_end, g[-1]["t1"] + 0.6)
        for k, w in enumerate(g):
            a = w["t0"] if k else max(w["t0"] - 0.05, prev_end)        # jamais deux lignes à l'écran en même temps
            b = g[k + 1]["t0"] if k + 1 < len(g) else g_end
            if b <= a:
                continue
            parts_txt = []
            for j, x in enumerate(g):
                t = _ass_esc(x["w"].upper() if upper else x["w"])
                if j == k and hi != col:
                    parts_txt.append(r"{\c" + hi + r"\fscx108\fscy108}" + t + r"{\c" + col + r"\fscx100\fscy100}")
                else:
                    parts_txt.append(t)
            pop = r"{\fscx92\fscy92\t(0,70,\fscx100\fscy100)}" if k == 0 else ""
            lines.append(f"Dialogue: 0,{_ass_time(a - t0)},{_ass_time(b - t0)},Mots,,0,0,0,,{pop}{' '.join(parts_txt)}")
            prev_end = b
    top = []
    if title:
        top.append(_ass_esc(title))
    if parts > 1:
        top.append(f"Partie {part}/{parts}")
    if top:
        lines.append(f"Dialogue: 1,{_ass_time(0)},{_ass_time(min(3.2, t1 - t0))},Haut,,0,0,0,,{{\\fad(0,250)}}{' · '.join(top)}")
    with open(path, "w", encoding="utf-8-sig") as fh:
        fh.write("\n".join(lines) + "\n")


def _faces_track(ctx, f, t0, dur, W, H):
    """Centre du visage principal, 8 fois par seconde, plan par plan, + taille du visage (part de la largeur de l'image).
    (centres, taille) ; None si peu de visages."""
    import numpy as np
    import cv2
    if not IA.asset_ok("yunet"):
        return None
    sw = 480
    shh = max(2, int(H * sw / W) // 2 * 2)
    p = subprocess.Popen([ffmpeg_exe(), "-v", "error", "-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", f, "-vf", f"fps=8,scale={sw}:{shh}",
                          "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE, creationflags=O.NO_WINDOW)
    det = cv2.FaceDetectorYN.create(IA.path_of("yunet"), "", (sw, shh), 0.6, 0.3, 5000)
    centers, widths, cut_at, prev = [], [], [0], None
    try:
        while True:
            raw = p.stdout.read(sw * shh * 3)
            if len(raw) < sw * shh * 3:
                break
            fr = np.frombuffer(raw, np.uint8).reshape(shh, sw, 3)
            small = cv2.cvtColor(cv2.resize(fr, (48, 27), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.int16)
            if prev is not None and float(np.mean(np.abs(small - prev))) > 22:
                cut_at.append(len(centers))         # changement de plan : le cadre saute tout de suite
            prev = small
            _, faces = det.detect(fr)
            if faces is not None and len(faces):
                best = max(faces, key=lambda r: r[2] * r[3] * (0.6 + r[14]))
                centers.append((best[0] + best[2] / 2) * W / sw if best[2] * W / sw > W * 0.035 else None)
                if centers[-1] is not None:
                    widths.append(best[2] / sw)
            else:
                centers.append(None)
            ctx.check()
    finally:
        p.stdout.close()
        p.wait()
    if not centers or sum(c is not None for c in centers) < len(centers) * 0.35:
        return None
    # plan par plan : le cadre se place d'emblée sur le visage du plan (pas de glissement d'un plan à l'autre),
    # puis ne bouge que si la personne se déplace vraiment ; plan sans visage → centre de l'image
    cut_at.append(len(centers))
    out = []
    for s, e in zip(cut_at, cut_at[1:]):
        seg = centers[s:e]
        found = [c for c in seg if c is not None]
        if not seg:
            continue
        if len(found) < max(1, 0.3 * len(seg)):
            out += [W / 2] * len(seg)
            continue
        # cadre fixe pendant le plan (aucun panoramique : ça saccade) ; si la personne part vraiment
        # sur le côté et y reste 1 s, le cadre saute d'un coup à la nouvelle place
        cur = float(np.median(found[:8]))
        sm, k = [cur] * len(seg), 0
        while k < len(seg):
            win = [c for c in seg[k:k + 8] if c is not None]
            if len(win) >= 6 and all(abs(c - cur) > W * 0.13 for c in win):
                cur = float(np.median(win))
                for j in range(k, len(seg)):
                    sm[j] = cur
                k += 8
            else:
                k += 1
        out += sm
    return out, float(np.median(widths)) if widths else 0.0


def render(ctx, f, inf, c, opts, folder, idx, words, span):
    """Un clip : coupe, recadrage, sous-titres, son ; renvoie le chemin du MP4."""
    a, b = span
    W, H = inf["w"], inf["h"]
    t0, t1 = c["t0"], c["t1"]
    dur = t1 - t0
    tmp = tempfile.mkdtemp(prefix="moby_clip_")
    try:
        layout = opts.get("layout", "auto")
        vertical_src = H >= W * 1.2
        cw = min(W, int(H * 9 / 16)) // 2 * 2
        track = None
        if not vertical_src and layout in ("auto", "face"):
            ctx.step(a, f"Clip {idx} : repérage du visage…")
            track = _faces_track(ctx, f, t0, dur, W, H)
        blur_bg = ("[bg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,"
                   "eq=brightness=-0.06,scale=1080:1920[bgb]")
        if vertical_src:
            vf = "scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,setsar=1"
        elif track:
            centers, face = track
            if layout == "face":
                fw = cw                                     # plein écran vertical, demandé exprès
            elif face > 0.16:
                fw = min(W, H)                              # déjà un gros plan : carré, sans agrandir l'image
            else:
                fw = min(W, int(H * 0.8)) // 2 * 2          # plan large : 4:5, à peine agrandi
            xs = [int(min(W - fw, max(0, c - fw / 2))) for c in centers]
            with open(os.path.join(tmp, "c.txt"), "w") as fh:
                last = None
                for i, x in enumerate(xs):
                    if x != last:
                        fh.write(f"{i / 8:.3f} crop@face x {x};\n")
                        last = x
            if fw == cw:
                vf = f"sendcmd=f=c.txt,crop@face={cw}:{H}:{xs[0]}:0,scale=1080:1920:flags=lanczos,setsar=1"
            else:
                vf = (f"split=2[bg][fg];{blur_bg};[fg]sendcmd=f=c.txt,crop@face={fw}:{H}:{xs[0]}:0,scale=1080:-2:flags=lanczos[fgs];"
                      "[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1")
        elif layout == "center":
            vf = f"crop={cw}:{H}:{(W - cw) // 2}:0,scale=1080:1920:flags=lanczos,setsar=1"
        else:       # image entière sur un fond flou (films, jeux, plans larges)
            vf = ("split=2[bg][fg];[bg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,"
                  "eq=brightness=-0.06,scale=1080:1920[bgb];[fg]scale=1080:-2:flags=lanczos[fgs];[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1")
        style = opts.get("subs", "tiktok")
        if style != "none" and words:
            fdir, family = _font()
            if fdir:
                for n in os.listdir(fdir):
                    shutil.copyfile(os.path.join(fdir, n), os.path.join(tmp, n))
            make_ass(os.path.join(tmp, "st.ass"), words, t0, t1, style, family, c["part"], c["parts"],
                     c["title"] if opts.get("title_top") else "")
            vf += ",ass=st.ass:fontsdir=."
        elif c["parts"] > 1 or opts.get("title_top"):
            fdir, family = _font()
            if fdir:
                for n in os.listdir(fdir):
                    shutil.copyfile(os.path.join(fdir, n), os.path.join(tmp, n))
            make_ass(os.path.join(tmp, "st.ass"), [], t0, t1, style, family, c["part"], c["parts"], c["title"] if opts.get("title_top") else "")
            vf += ",ass=st.ass:fontsdir=."
        name = f"{idx:02d} - {_safe(c['title'] or 'Clip')[:60].strip() or 'Clip'}" + (f" (partie {c['part']} sur {c['parts']})" if c["parts"] > 1 else "")
        out = os.path.join(folder, name + ".mp4")
        k = 2
        while os.path.exists(out):
            out = os.path.join(folder, f"{name} ({k}).mp4")
            k += 1
        aargs = (["-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000", "-c:a", "aac", "-b:a", "192k"] if inf["has_audio"] else ["-an"])
        # seulement l'image et le son : ni chapitres, ni sous-titres, ni infos de la vidéo d'origine
        # (une piste de chapitres d'une heure faisait croire à Windows que le clip durait une heure)
        keep = ["-map", "0:v:0"] + (["-map", "0:a:0"] if inf["has_audio"] else []) + [
            "-map_metadata", "-1", "-map_chapters", "-1", "-metadata", f"title={c['title'] or 'Clip'}"]
        ctx.ffmpeg(["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", os.path.abspath(f)] + keep + ["-vf", vf, "-r", "30"] + video_enc_args("h264", 0)
                   + aargs + ["-movflags", "+faststart", os.path.abspath(out)], dur, f"Clip {idx} : rendu…", (a + (b - a) * 0.25, b), cwd=tmp)
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _safe(name):
    """Nom de fichier sûr : lettres de toutes les langues, chiffres, espaces et . _ - seulement."""
    s = re.sub(r"[^\w .\-]+", " ", name, flags=re.U).replace("_", " ")
    return re.sub(r"\s+", " ", s).strip(" .-")


def _thumb(path, cid):
    """Miniature (petite image verticale) pour la bibliothèque."""
    os.makedirs(THUMBS, exist_ok=True)
    dst = os.path.join(THUMBS, cid + ".jpg")
    try:
        subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-ss", "1.2", "-i", path, "-frames:v", "1", "-vf", "scale=180:320", "-q:v", "6", dst],
                       creationflags=O.NO_WINDOW, timeout=60)
    except Exception as e:
        log_error(f"clips miniature: {e!r}")
    return dst if os.path.isfile(dst) else ""


# ==========================================================================
# 5. Bibliothèque et calendrier
# ==========================================================================
def load():
    with _LOCK:
        d = read_json(LIB_PATH, None)
        if not isinstance(d, dict):
            d = {"clips": [], "plan": {"every": 1, "per_day": 1, "hour": "18:00"}}
        d.setdefault("clips", [])
        d.setdefault("plan", {"every": 1, "per_day": 1, "hour": "18:00"})
        return d


def save(d):
    with _LOCK:
        write_json(LIB_PATH, d)


def add_clips(items):
    with _LOCK:
        d = load()
        d["clips"].extend(items)
        save(d)


def library():
    """Clips de la bibliothèque (les fichiers supprimés à la main disparaissent de la liste)."""
    with _LOCK:
        d = load()
        keep = [c for c in d["clips"] if os.path.isfile(c.get("path", ""))]
        if len(keep) != len(d["clips"]):
            d["clips"] = keep
            save(d)
        return d


def thumb_data(c):
    p = c.get("thumb") or ""
    try:
        with open(p, "rb") as fh:
            return "data:image/jpeg;base64," + base64.b64encode(fh.read()).decode()
    except OSError:
        return ""


def update(cid, fields):
    allowed = {"title", "desc", "tags", "date", "posted", "note"}
    with _LOCK:
        d = load()
        for c in d["clips"]:
            if c["id"] == cid:
                for k, v in (fields or {}).items():
                    if k not in allowed:
                        continue
                    if k == "tags":
                        v = ["#" + t.lstrip("#") for t in (re.findall(r"#?[\w\-]+", v) if isinstance(v, str) else v) if t.strip("#")][:15]
                    elif k == "posted":
                        c["posted_at"] = time.strftime("%Y-%m-%d %H:%M") if v else ""
                        v = bool(v)
                    elif k == "date":
                        v = str(v or "")[:16]
                    else:
                        v = str(v)[:2200]
                    c[k] = v
                save(d)
                return c
    return None


def remove(cid, delete_file=False):
    with _LOCK:
        d = load()
        for c in list(d["clips"]):
            if c["id"] == cid:
                d["clips"].remove(c)
                if delete_file:
                    for p in (c.get("path"), c.get("thumb")):
                        try:
                            if p and os.path.isfile(p):
                                os.remove(p)
                        except OSError as e:
                            log_error(f"clips suppression: {e!r}")
                save(d)
                return True
    return False


def plan(start, every=1, per_day=1, hour="18:00", replan=False, order="smart"):
    """Range les clips non publiés dans le calendrier : per_day clips tous les `every` jours, à partir de `start` (AAAA-MM-JJ).
    Les parties d'une même histoire se suivent ; ordre « smart » : meilleurs moments d'abord, parties gardées ensemble."""
    import datetime as dt
    with _LOCK:
        d = load()
        try:
            day = dt.date.fromisoformat(start)
        except (TypeError, ValueError):
            day = dt.date.today()
        hour = hour if re.fullmatch(r"\d{1,2}:\d{2}", str(hour or "")) else "18:00"
        every, per_day = max(1, int(every or 1)), max(1, min(10, int(per_day or 1)))
        todo = [c for c in d["clips"] if not c.get("posted") and (replan or not c.get("date"))]
        if order == "smart":
            groups = {}
            for c in todo:
                groups.setdefault(c.get("group") or c["id"], []).append(c)
            seq = []
            for g in sorted(groups.values(), key=lambda g: -max(x.get("score", 0) for x in g)):
                seq += sorted(g, key=lambda x: x.get("part", 1))
        else:
            seq = sorted(todo, key=lambda c: (c.get("created", ""), c.get("source", ""), c.get("t0", 0)))
        taken = {}
        for c in d["clips"]:
            if c.get("date") and c not in todo:
                taken[c["date"][:10]] = taken.get(c["date"][:10], 0) + 1
        d["plan"] = {"every": every, "per_day": per_day, "hour": hour, "order": order}
        h, m = [int(x) for x in hour.split(":")]
        k = 0
        for c in seq:
            while taken.get(day.isoformat(), 0) >= per_day:
                day += dt.timedelta(days=every)
            n = taken.get(day.isoformat(), 0)
            t = (dt.datetime.combine(day, dt.time(min(23, h), min(59, m))) + dt.timedelta(hours=3 * n))
            c["date"] = t.strftime("%Y-%m-%d %H:%M")
            taken[day.isoformat()] = n + 1
            k += 1
        save(d)
        return k


def clear_plan():
    with _LOCK:
        d = load()
        for c in d["clips"]:
            if not c.get("posted"):
                c["date"] = ""
        save(d)


def due_today():
    import datetime as dt
    today = dt.date.today().isoformat()
    return [c for c in library()["clips"] if not c.get("posted") and c.get("date", "")[:10] and c["date"][:10] <= today]


def export_csv(path):
    import csv
    d = library()
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Date prévue", "Publié", "Titre", "Légende", "Hashtags", "Fichier", "Durée (s)", "Partie", "Source"])
        for c in sorted(d["clips"], key=lambda c: c.get("date") or "9999"):
            w.writerow([c.get("date", ""), "oui" if c.get("posted") else "", c.get("title", ""), c.get("desc", ""), " ".join(c.get("tags", [])),
                        c.get("path", ""), round(c.get("dur", 0)), f"{c.get('part', 1)}/{c.get('parts', 1)}", os.path.basename(c.get("source", ""))])
    return path


def caption(c):
    """Légende prête à coller sur TikTok."""
    t = (c.get("desc") or c.get("title") or "").strip()
    if c.get("parts", 1) > 1:
        t = f"Partie {c['part']}/{c['parts']} · " + t
    tags = " ".join(c.get("tags") or [])
    return (t + ("\n\n" + tags if tags else "")).strip()


# ==========================================================================
# L'outil
# ==========================================================================
@tool("clips_make", "Clips TikTok", "video", "Repère les meilleurs moments d'une longue vidéo et en fait des clips verticaux sous-titrés.",
      accept=("video",), kind="custom",
      fields=[F("count", "Nombre de clips", "seg", "auto", options=[["auto", "Auto"], ["5", "5"], ["10", "10"], ["20", "20"], ["max", "Tous les bons"]]),
              F("length", "Durée", "seg", "auto", options=[["auto", "Auto (15-60 s)"], ["court", "Courts (10-30 s)"], ["moyen", "30-60 s"],
                                                            ["long", "Longs (45-90 s)"]]),
              F("parts", "Longues histoires en plusieurs parties", "toggle", True),
              F("layout", "Cadrage", "seg", "auto", options=[["auto", "Auto"], ["face", "Suivre le visage"], ["blur", "Image entière, fond flou"],
                                                             ["center", "Centré"]]),
              F("subs", "Sous-titres", "seg", "tiktok", options=[["tiktok", "Mot en jaune"], ["vert", "Mot en vert"], ["karaoke", "Karaoké"],
                                                                 ["simple", "Simple"], ["none", "Aucun"]]),
              F("title_top", "Titre en haut au début", "toggle", False),
              F("lang", "Langue parlée", "select", "fr", options=IA.LANGS)])
def t_clips(ctx, f, o):
    inf = vinfo(f)
    if not inf["has_video"] or not inf["w"]:
        raise ToolError("Ce fichier n'a pas d'image.")
    dur = inf["dur"]
    if dur < 20:
        raise ToolError("La vidéo est trop courte pour en tirer des clips (20 secondes au moins).")
    tmp = tempfile.mkdtemp(prefix="moby_clips_")
    try:
        wav = os.path.join(tmp, "son.wav")
        words, energy = [], None
        if inf["has_audio"]:
            ctx.ffmpeg(["-i", f, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav], dur, "Préparation du son…", (0, 4))
            energy = _energy(wav)
            words = _words(ctx, f, o.get("lang") or "fr", wav, (4, 30))
        else:
            import numpy as np
            energy = np.zeros(max(1, int(dur * 10)), np.float32)
        sents = _score_sentences(sentences(words), energy) if words else []
        cuts = _cuts(ctx, f, dur, (30, 38))
        llm_found = None
        talk = sum(s["t1"] - s["t0"] for s in sents)
        if sents and talk > dur * 0.15:
            ctx.step(38, "Démarrage de l'IA locale…")
            ed = _llm_ready()
            if ed:
                dmin, _, dmax = DURATIONS.get(o.get("length"), DURATIONS["auto"])
                llm_found = _llm_moments(ctx, ed, sents, dmin, dmax, (39, 55))
                try:
                    ed.stop()       # rend la carte graphique pour le rendu
                except Exception:
                    pass
        ctx.step(55, "Choix des moments…")
        chosen = choose(sents, cuts, energy, dur, llm_found, o)
        if not chosen:
            raise ToolError("Aucun moment assez fort n'a été trouvé dans cette vidéo.")
        for c in chosen:
            _fallback_text(c, sents)
            _clean_text(c)
        # ordre des fichiers : chronologique (les parties se suivent)
        chosen.sort(key=lambda c: c["t0"])
        folder = ctx.out_dir(f, " - Clips")
        os.makedirs(folder, exist_ok=True)
        group_ids = {}
        items = []
        n = len(chosen)
        for k, c in enumerate(chosen, 1):
            span = (56 + 43 * (k - 1) / n, 56 + 43 * k / n)
            out = render(ctx, f, inf, c, o, folder, k, words, span)
            ctx.add(out)
            gid = group_ids.setdefault(c["series"], uuid.uuid4().hex[:10])
            cid = uuid.uuid4().hex[:12]
            items.append({"id": cid, "path": out, "thumb": _thumb(out, cid), "source": f, "t0": round(c["t0"], 2), "t1": round(c["t1"], 2),
                          "dur": round(c["t1"] - c["t0"], 1), "title": c["title"], "desc": c["desc"], "tags": c["tags"],
                          "score": round(c["score"], 1), "part": c["part"], "parts": c["parts"], "group": gid,
                          "created": time.strftime("%Y-%m-%d %H:%M"), "date": "", "posted": False})
        add_clips(items)
        stories = len({c["series"] for c in chosen})
        how = "choisis par l'IA" if llm_found else "choisis d'après le son et les paroles"
        ctx.job.report["clips"] = [i["id"] for i in items]
        ctx.say(f"{len(items)} clips ({stories} moment{'s' if stories > 1 else ''}, {how}) dans « {os.path.basename(folder)} ». "
                "Ils sont aussi dans la bibliothèque des clips, avec titres, légendes et hashtags.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
