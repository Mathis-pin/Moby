# -*- coding: utf-8 -*-
"""
Accents étrangers pour la voix off IA.

Un modèle de voix lit le français avec une prononciation française, même quand on lui demande « un accent espagnol ».
La seule méthode qui marche vraiment : lui faire lire le texte français ÉCRIT COMME UN ESPAGNOL LE PRONONCERAIT,
avec l'orthographe espagnole (« Bonjour, je m'appelle » → « Bonyur, ye mapel »). Le modèle croit lire de l'espagnol,
il prend la prononciation espagnole : r roulé, pas de « u » français, « j » dit « y », voyelles nettes… c'est exactement
l'accent d'un Espagnol qui parle français.

1. Le français est converti en sons (règles de lecture du français + mots courants).
2. Les sons sont réécrits avec l'orthographe de la langue de l'accent : ce qu'un locuteur de cette langue prononcerait.

Codes : es, it, de, en (anglais), us (américain), ru, jp, ar, qc (québécois : règles du français d'ici).
"""
import re
import unicodedata

VOW = set("aeE@io0Ouy29AIN")          # voyelles (A, I, N : voyelles nasales an, in, on ; 0 = o ouvert)
NAS = set("AIN")

# --------------------------------------------------------------------------
# 1. Français → sons
# --------------------------------------------------------------------------
# a e(é) E(è) @(e muet) i o 0(o ouvert) u(ou) y(u) 2(eu) 9(eu ouvert) A(an) I(in) N(on)
# j(y) w H(ui) p b t d k g f v s z S(ch) Z(j) m n J(gn) l R G(ng)
WORDS = {
    "est": "E", "et": "e", "les": "le", "des": "de", "mes": "me", "tes": "te", "ses": "se", "ces": "se", "un": "I", "une": "yn",
    "eux": "2", "oui": "wi", "monsieur": "m@sj2", "messieurs": "mesj2", "madame": "madam", "femme": "fam", "femmes": "fam", "fils": "fis",
    "ville": "vil", "villes": "vil", "mille": "mil", "tranquille": "trAkil", "second": "s@gN", "seconde": "s@gNd", "oignon": "0JN",
    "plus": "ply", "tous": "tus", "tout": "tu", "toute": "tut", "toutes": "tut", "août": "ut", "pays": "pei", "sept": "sEt", "six": "sis",
    "dix": "dis", "huit": "Hit", "vingt": "vI", "cent": "sA", "neuf": "n9f", "œil": "9j", "yeux": "j2", "aux": "o", "au": "o",
    "y": "i", "a": "a", "à": "a", "ou": "u", "où": "u", "en": "A", "on": "N", "dans": "dA", "sans": "sA", "avec": "avEk", "pour": "puR",
    "par": "paR", "sur": "syR", "mais": "mE", "je": "Z@", "tu": "ty", "il": "il", "ils": "il", "elle": "El", "elles": "El", "nous": "nu",
    "vous": "vu", "le": "l@", "la": "la", "de": "d@", "du": "dy", "me": "m@", "te": "t@", "se": "s@", "ne": "n@", "que": "k@", "ce": "s@",
    "qui": "ki", "quoi": "kwa", "bonjour": "bNZuR", "bonsoir": "bNswaR", "aujourd": "oZuRd", "hui": "Hi", "temps": "tA", "long": "lN",
    "sang": "sA", "doigt": "dwa", "gens": "ZA", "fait": "fE", "faits": "fE", "faire": "fER", "faisons": "f@zN", "très": "trE",
    "après": "apRE", "près": "pRE", "accès": "aksE", "succès": "syksE", "mer": "mER", "fer": "fER", "hier": "jER", "cher": "SER",
    "chère": "SER", "fier": "fjER", "hiver": "ivER", "enfer": "AfER", "super": "sypER", "être": "EtR", "c": "s", "j": "Z", "l": "l",
    "d": "d", "qu": "k", "n": "n", "s": "s", "m": "m", "t": "t", "moi": "mwa", "toi": "twa", "soi": "swa", "loin": "lwI",
    "bien": "bjI", "rien": "RjI", "chien": "SjI", "mien": "mjI", "tien": "tjI", "sien": "sjI", "viens": "vjI", "vient": "vjI",
    "examen": "EgzamI", "ok": "oke", "est-ce": "Es", "parce": "paRs", "puis": "pHi", "depuis": "d@pHi", "nuit": "nHi", "lui": "lHi",
    "été": "ete", "fut": "fy", "eu": "y", "eue": "y", "ai": "e", "as": "a", "ont": "N", "sont": "sN", "font": "fN", "vont": "vN",
    "suis": "sHi", "sommes": "s0m", "êtes": "Et", "es": "E", "était": "etE", "avait": "avE", "voilà": "vwala", "merci": "mERsi",
    "beaucoup": "boku", "peut": "p2", "peu": "p2", "veut": "v2", "deux": "d2", "trois": "tRwa", "quatre": "katR", "cinq": "sIk",
    "fin": "fI", "faim": "fI", "main": "mI", "pain": "pI", "vin": "vI", "un peu": "I p2", "client": "klijA", "clients": "klijA",
    "argent": "aRZA", "souvent": "suvA", "agent": "aZA", "accent": "aksA", "content": "kNtA", "parent": "paRA", "parents": "paRA",
    "talent": "talA", "urgent": "yRZA", "patient": "pasjA", "comment": "k0mA", "moment": "m0mA", "vent": "vA", "dent": "dA",
    "lent": "lA", "présent": "pRezA", "absent": "apsA", "différent": "difeRA", "excellent": "EkselA", "violent": "vj0lA",
    "récent": "ResA", "prudent": "pRydA", "accident": "aksidA", "incident": "IsidA", "président": "pRezidA", "évident": "evidA",
    "serpent": "sERpA", "souvent": "suvA", "orient": "0RjA", "silence": "silAs", "science": "sjAs", "femme": "fam", "solennel": "s0lanEl",
    "album": "alb0m", "maximum": "maksim0m", "minimum": "minim0m", "forum": "f0R0m", "week": "wik", "end": "End", "vidéo": "video",
    "pizza": "pidza", "taxi": "taksi", "stop": "st0p", "net": "nEt", "sport": "sp0R", "film": "film", "club": "kl9b",
}
_V = "aeiouyéèêëàâäîïôöûüùœæ"


def _isv(c):
    return bool(c) and c in _V


def g2p(word):
    """Un mot français → suite de sons (une lettre par son, voir plus haut)."""
    w = word.lower().replace("œ", "oe").replace("æ", "e")
    if w in WORDS:
        return WORDS[w]
    if not w:
        return ""
    # -ent de verbe (ils parlent) : muet ; -ment : an
    if len(w) > 4 and w.endswith("ent") and not w.endswith("ment") and w not in WORDS:
        w = w[:-3] + "e"
    if len(w) > 3 and w[-1] in "sx" and w[:-1] in WORDS:
        return WORDS[w[:-1]]
    if len(w) > 3 and w[-1] in "sx" and not w.endswith(("ss", "ux")):
        w = w[:-1]                                       # pluriel muet
    if len(w) > 3 and w[-1] in "tdp" and (w[-2] in "naoeiu" or w[-3:-1] in ("an", "en", "on", "in")):
        w = w[:-1]                                       # « enfant », « grand », « trop » : muette
    if len(w) > 3 and w.endswith(("er", "ez")) and w not in WORDS:
        w = w[:-2] + "é"
    out = []
    i, n = 0, len(w)

    def at(k):
        return w[k] if 0 <= k < n else ""

    def nxt_vowel(k):
        return _isv(at(k))

    def nasal_ok(k):          # an/on/in… nasal si pas suivi d'une voyelle ni d'un autre n/m
        c = at(k)
        return c == "" or (not _isv(c) and c not in "nm")

    while i < n:
        c = w[i]
        r = w[i:]
        prev = at(i - 1)
        if r.startswith("eau"):
            out.append("o"); i += 3; continue
        if r.startswith("au"):
            out.append("o"); i += 2; continue
        if r.startswith(("aim", "ain", "ein")) and nasal_ok(i + 3):
            out.append("I"); i += 3; continue
        if r.startswith("aill"):
            out.append("aj"); i += 4
            if at(i) == "e" and i == n - 1:
                i += 1
            continue
        if r.startswith("eill"):
            out.append("Ej"); i += 4
            if at(i) == "e" and i == n - 1:
                i += 1
            continue
        if r.startswith(("ai", "ei", "aî")):
            out.append("E"); i += 2; continue
        if r.startswith("oin") and nasal_ok(i + 3):
            out.append("wI"); i += 3; continue
        if r.startswith(("oi", "oî")):
            out.append("wa"); i += 2; continue
        if r.startswith("oy") and nxt_vowel(i + 2):
            out.append("waj"); i += 2; continue
        if r.startswith(("ou", "où", "oû")):
            out.append("w" if nxt_vowel(i + 2) else "u"); i += 2; continue
        if r.startswith(("eu", "oeu", "eû")):
            k = 3 if r.startswith("oeu") else 2
            out.append("2"); i += k; continue
        if r.startswith("ien") and nasal_ok(i + 3):
            out.append("jI"); i += 3; continue
        if r.startswith(("an", "am", "en", "em")) and nasal_ok(i + 2):
            out.append("A"); i += 2; continue
        if r.startswith(("in", "im", "yn", "ym", "un", "um")) and nasal_ok(i + 2):
            out.append("I"); i += 2; continue
        if r.startswith(("on", "om")) and nasal_ok(i + 2):
            out.append("N"); i += 2; continue
        if r.startswith("ill") and i > 0:
            out.append("j" if _isv(prev) else "ij"); i += 3
            if at(i) == "e" and i == n - 1:
                i += 1
            continue
        if r.startswith("ail") and i + 3 == n:
            out.append("aj"); i += 3; continue
        if r.startswith(("eil", "eill")) and (i + 3 == n or r.startswith("eill")):
            out.append("Ej"); i += 4 if r.startswith("eill") else 3; continue
        if r.startswith("ui") or r.startswith("uî"):
            out.append("Hi" if i > 0 and at(i - 1) not in "qg" else "i"); i += 2; continue
        if r.startswith("gn"):
            out.append("J"); i += 2; continue
        if r.startswith("ch"):
            out.append("S"); i += 2; continue
        if r.startswith("ph"):
            out.append("f"); i += 2; continue
        if r.startswith("th"):
            out.append("t"); i += 2; continue
        if r.startswith("qu"):
            out.append("k"); i += 2; continue
        if r.startswith("gu") and at(i + 2) in ("e", "i", "y", "é", "è", "ê"):
            out.append("g"); i += 2; continue
        if r.startswith("ge") and at(i + 2) in ("a", "o", "u"):
            out.append("Z"); i += 2; continue
        if r.startswith("sc") and at(i + 2) in ("e", "i", "y", "é", "è"):
            out.append("s"); i += 2; continue
        if r.startswith("tion") and prev != "s":
            out.append("sjN"); i += 4; continue
        if r.startswith(("ss", "ç")):
            out.append("s"); i += 2 if r.startswith("ss") else 1; continue
        if c == "c":
            out.append("s" if at(i + 1) in ("e", "i", "y", "é", "è", "ê") else "k")
            i += 2 if at(i + 1) == "c" and at(i + 2) not in ("e", "i") else 1
            continue
        if c == "g":
            out.append("Z" if at(i + 1) in ("e", "i", "y", "é", "è", "ê") else "g"); i += 1; continue
        if c == "s":
            if i == n - 1:
                i += 1; continue                     # s final muet
            out.append("z" if _isv(prev) and nxt_vowel(i + 1) else "s"); i += 1; continue
        if c == "x":
            if i == n - 1:
                i += 1; continue
            out.append("gz" if prev == "e" and i == 1 and nxt_vowel(i + 1) else "ks"); i += 1; continue
        if c == "h":
            i += 1; continue
        if c == "y":
            out.append("j" if _isv(prev) and nxt_vowel(i + 1) else "i"); i += 1; continue
        if c == "j":
            out.append("Z"); i += 1; continue
        if c == "w":
            out.append("w"); i += 1; continue
        if c == "r":
            out.append("R"); i += 2 if at(i + 1) == "r" else 1; continue
        if c in "éë":
            out.append("e"); i += 1; continue
        if c in "èê":
            out.append("E"); i += 1; continue
        if c in "aàâä":
            out.append("a"); i += 1; continue
        if c in "iîï":
            out.append("j" if nxt_vowel(i + 1) and i > 0 else "i"); i += 1; continue
        if c in "oôö":
            out.append("o" if i == n - 1 or (i + 1 < n and all(not _isv(x) for x in w[i + 1:]) and w[-1] in "stxdp") else "0"); i += 1; continue
        if c in "uûüù":
            out.append("y"); i += 1; continue
        if c == "e":
            rest = w[i + 1:]
            if i == n - 1:
                if not out or sum(1 for x in out if x in VOW) == 0:
                    out.append("@")                  # « le », « que » : on l'entend
                i += 1; continue
            if rest in ("s", "nt") and i > 0:        # « -es » final : muet
                i += len(rest) + 1; continue
            if rest in ("t", "ts"):
                out.append("E"); i = n; continue
            if len(rest) >= 2 and not _isv(rest[0]) and not _isv(rest[1]) and not (rest[1] in "lr" and rest[0] not in "lr"):
                out.append("E"); i += 1; continue     # e + deux consonnes : è
            if rest and not _isv(rest[0]) and len(rest) == 1 and rest[0] in "lrfck":
                out.append("E"); i += 1; continue     # « sel », « fer », « bec »
            out.append("@"); i += 1; continue
        # consonnes
        if c in "bdfklmnptvz":
            if i == n - 1 and c in "dtpz" and n > 2:
                i += 1; continue                     # consonne finale muette
            if c == "t" and i == n - 1:
                i += 1; continue
            out.append(c)
            i += 2 if at(i + 1) == c else 1
            continue
        if c == "q":
            out.append("k"); i += 1; continue
        i += 1
    s = "".join(out)
    # e muet entre deux syllabes : « samedi » → samdi (garde-le après deux consonnes)
    s = re.sub(r"(?<=[aeE0oiuy2AIN][bdfgklmnpRstvzSZ])@(?=[bdfgklmnpRstvzSZ][aeE0oiuy2AIN])", "", s)
    return s


_TOKEN = re.compile(r"\[[^\]]*\]|[A-Za-zÀ-ÿœŒæÆ]+(?:-[A-Za-zÀ-ÿœŒ]+)*|'|’|[^\sA-Za-zÀ-ÿœŒæÆ'’\[]+|\s+")


_SCRIPT = False          # vrai pendant une réécriture dans une autre écriture (russe, japonais, arabe) : les noms y passent aussi


def phonemes(text):
    """Texte → liste de jetons (mot → sons, ponctuation et balises gardées). Un nom propre (majuscule en milieu de phrase) reste tel quel :
    quelqu'un avec un accent le dit à sa façon."""
    toks = []
    start = True
    for m in _TOKEN.finditer(text):
        t = m.group(0)
        if t.startswith("[") or t.isspace() or not re.search(r"[A-Za-zÀ-ÿœŒ]", t):
            toks.append(("raw", t))
            if re.search(r"[.!?…:]", t):
                start = True
            continue
        if t[0].isupper() and not start and len(t) > 1 and not _SCRIPT:
            toks.append(("name", t))
            continue
        start = False
        for k, part in enumerate(t.split("-")):
            if k:
                toks.append(("raw", " "))
            toks.append(("w", g2p(part)))
    # apostrophes : « j'ai » → un seul mot
    out = []
    for kind, v in toks:
        if kind == "raw" and v in ("'", "’") and out and out[-1][0] == "w":
            out[-1] = ("join", out[-1][1])
            continue
        if kind == "w" and out and out[-1][0] == "join":
            out[-1] = ("w", out[-1][1] + v)
            continue
        out.append((kind, v))
    return [("w", v) if k == "join" else ("raw", v) if k == "name" else (k, v) for k, v in out]


# --------------------------------------------------------------------------
# 2. Sons → orthographe de la langue de l'accent
# --------------------------------------------------------------------------
def _syl(s):
    """Découpe en (consonnes, voyelle) : « bNZuR » → [("b","N"),("Z","u"),("R","")]."""
    out, cons = [], ""
    for ch in s:
        if ch in VOW:
            out.append((cons, ch))
            cons = ""
        else:
            cons += ch
    if cons:
        out.append((cons, ""))
    return out


ES_V = {"a": "a", "e": "e", "E": "e", "@": "e", "i": "i", "o": "o", "0": "o", "u": "u", "y": "u", "2": "e", "9": "e", "A": "an", "I": "en", "N": "on"}
ES_C = {"p": "p", "b": "b", "t": "t", "d": "d", "f": "f", "v": "b", "s": "s", "z": "s", "S": "ch", "Z": "y", "m": "m", "n": "n", "J": "ñ",
        "l": "l", "R": "r", "G": "ng", "j": "y", "w": "u", "H": "u"}


def _es(s):
    r = ""
    for cons, v in _syl(s):
        for k, c in enumerate(cons):
            nv = cons[k + 1] if k + 1 < len(cons) else v
            front = nv in ("e", "E", "@", "i", "2", "9", "I") or (nv == "j")
            if c == "k":
                r += "qu" if front else "c"
            elif c == "g":
                r += "gu" if front else "g"
            elif c == "j":
                r += "y" if v else "i"
            else:
                r += ES_C.get(c, c)
        r += ES_V.get(v, "")
    return r


IT_V = {"a": "a", "e": "e", "E": "è", "@": "e", "i": "i", "o": "o", "0": "o", "u": "u", "y": "iu", "2": "e", "9": "e", "A": "an", "I": "en", "N": "on"}
IT_C = {"p": "p", "b": "b", "t": "t", "d": "d", "f": "f", "v": "v", "s": "s", "z": "s", "m": "m", "n": "n", "J": "gn", "l": "l", "R": "r",
        "G": "ng", "w": "u", "H": "u"}


def _it(s):
    r = ""
    syl = _syl(s)
    for si, (cons, v) in enumerate(syl):
        for k, c in enumerate(cons):
            nv = cons[k + 1] if k + 1 < len(cons) else v
            front = nv in ("e", "E", "@", "i", "2", "9", "I")
            if c == "k":
                r += "ch" if front else "c"
            elif c == "g":
                r += "gh" if front else "g"
            elif c == "S":
                r += "sc" if front else "sci"
            elif c == "Z":
                r += "g" if front else "gi"
            elif c == "j":
                r += "i"
            else:
                r += IT_C.get(c, c)
        r += IT_V.get(v, "")
    return r


DE_V = {"a": "a", "e": "e", "E": "ä", "@": "e", "i": "i", "o": "o", "0": "o", "u": "u", "y": "ü", "2": "ö", "9": "ö", "A": "ang", "I": "äng", "N": "ong"}
DE_C = {"p": "p", "b": "b", "t": "t", "d": "d", "k": "k", "g": "g", "f": "f", "v": "w", "s": "ss", "z": "s", "S": "sch", "Z": "sch", "m": "m",
        "n": "n", "J": "nj", "l": "l", "R": "r", "G": "ng", "j": "j", "w": "u", "H": "ü"}


def _de(s):
    r = ""
    syl = _syl(s)
    for si, (cons, v) in enumerate(syl):
        last = si == len(syl) - 1
        for k, c in enumerate(cons):
            if c == "s" and (k > 0 or si == 0 or not v):
                r += "s" if v else "ss"
            elif c == "z":
                r += "s"
            elif last and not v and c in "bdgv":
                r += {"b": "p", "d": "t", "g": "k", "v": "f"}[c]     # fin de mot : les Allemands durcissent
            else:
                r += DE_C.get(c, c)
        r += DE_V.get(v, "")
    return r


EN_V = {"a": "ah", "e": "ay", "E": "eh", "@": "uh", "i": "ee", "o": "oh", "0": "aw", "u": "oo", "y": "oo", "2": "er", "9": "er",
        "A": "on", "I": "an", "N": "on"}
US_V = dict(EN_V, **{"2": "uh", "9": "uh", "0": "ah"})
EN_C = {"p": "p", "b": "b", "t": "t", "d": "d", "k": "k", "g": "g", "f": "f", "v": "v", "s": "s", "z": "z", "S": "sh", "Z": "zh", "m": "m",
        "n": "n", "J": "ny", "l": "l", "R": "r", "G": "ng", "j": "y", "w": "w", "H": "w"}


def _rebal(syl):
    """« oZuRdHi » : le « R » va à la syllabe d'avant (« oh-zhoor-dwee »), pas à la suivante."""
    out = [list(x) for x in syl]
    for k in range(1, len(out)):
        cons = out[k][0]
        if len(cons) >= 2 and out[k - 1][1]:
            keep = 2 if cons[-1] in "lRjwH" and cons[-2] in "pbtdkgfv" else 1
            if len(cons) > keep:
                out[k - 1].append(cons[:-keep])
                out[k][0] = cons[-keep:]
    return out


def _en(s, us=False):
    V = US_V if us else EN_V
    parts = []
    for x in _rebal(_syl(s)):
        cons, v = x[0], x[1]
        coda = x[2] if len(x) > 2 else ""
        parts.append("".join(EN_C.get(c, c) for c in cons) + V.get(v, "") + "".join(EN_C.get(c, c) for c in coda))
    # un trait d'union entre les syllabes : l'anglais lit chaque bout comme un mot à lui (« bon-zhoor »)
    out = []
    for p in parts:
        if out and not any(ch in VOW_EN for ch in p):
            out[-1] += p
        else:
            out.append(p)
    return "-".join(out)


VOW_EN = set("aeiouy")
RU_V = {"a": "а", "e": "е", "E": "э", "@": "е", "i": "и", "o": "о", "0": "о", "u": "у", "y": "ю", "2": "ё", "9": "ё", "A": "ан", "I": "эн", "N": "он"}
RU_J = {"a": "я", "e": "е", "E": "е", "@": "е", "i": "и", "o": "ё", "0": "ё", "u": "ю", "y": "ю", "2": "ё", "9": "ё", "A": "ян", "I": "ен", "N": "ён"}
RU_C = {"p": "п", "b": "б", "t": "т", "d": "д", "k": "к", "g": "г", "f": "ф", "v": "в", "s": "с", "z": "з", "S": "ш", "Z": "ж", "m": "м",
        "n": "н", "J": "нь", "l": "л", "R": "р", "G": "нг", "w": "у", "H": "ю"}


def _ru(s):
    r = ""
    for si, (cons, v) in enumerate(_syl(s)):
        if cons.endswith("j") and v:
            r += "".join(RU_C.get(c, c) for c in cons[:-1]) + (("ь" if cons[:-1] else "") + RU_J[v] if cons[:-1] else RU_J[v])
            continue
        r += "".join(RU_C.get(c, "й" if c == "j" else c) for c in cons)
        if v:
            r += ("э" if (v in "eE@" and not cons and si == 0) else RU_V[v])
    return r


# japonais : en katakana, comme les Japonais écrivent le français (« ボンジュール »)
_KV = {"a": 0, "i": 1, "u": 2, "e": 3, "o": 4}
_KANA = {
    "": "アイウエオ", "k": "カキクケコ", "g": "ガギグゲゴ", "s": "サシスセソ", "z": "ザジズゼゾ", "t": "タティトゥテト", "d": "ダディドゥデド",
    "n": "ナニヌネノ", "h": "ハヒフヘホ", "b": "バビブベボ", "p": "パピプペポ", "m": "マミムメモ", "r": "ラリルレロ", "f": "ファフィフフェフォ",
    "S": "シャシシュシェショ", "Z": "ジャジジュジェジョ", "j": "ヤイユイェヨ", "w": "ワウィウウェウォ", "J": "ニャニニュニェニョ",
}


def _kana(c, v):
    row = _KANA.get(c)
    if row is None:
        row = _KANA[""]
    if c in ("t", "d"):
        return {"a": c == "t" and "タ" or "ダ", "i": c == "t" and "ティ" or "ディ", "u": c == "t" and "トゥ" or "ドゥ",
                "e": c == "t" and "テ" or "デ", "o": c == "t" and "ト" or "ド"}[v]
    if c in ("f", "S", "Z", "j", "w", "J"):
        k = _KV[v]
        if c == "f":
            return ["ファ", "フィ", "フ", "フェ", "フォ"][k]
        if c == "S":
            return ["シャ", "シ", "シュ", "シェ", "ショ"][k]
        if c == "Z":
            return ["ジャ", "ジ", "ジュ", "ジェ", "ジョ"][k]
        if c == "j":
            return ["ヤ", "イ", "ユ", "イェ", "ヨ"][k]
        if c == "w":
            return ["ワ", "ウィ", "ウ", "ウェ", "ウォ"][k]
        return ["ニャ", "ニ", "ニュ", "ニェ", "ニョ"][k]
    return row[_KV[v]]


JP_V = {"a": "a", "e": "e", "E": "e", "@": "u", "i": "i", "o": "o", "0": "o", "u": "u", "y": "u", "2": "u", "9": "u", "A": "aN", "I": "aN", "N": "oN"}
JP_C = {"p": "p", "b": "b", "t": "t", "d": "d", "k": "k", "g": "g", "f": "f", "v": "b", "s": "s", "z": "z", "S": "S", "Z": "Z", "m": "m",
        "n": "n", "J": "J", "l": "r", "R": "r", "G": "n", "j": "j", "w": "w", "H": "w"}


def _jp(s):
    s = s.replace("Hi", "yi")
    r = ""
    for cons, v in _syl(s):
        cs = [JP_C.get(c, c) for c in cons]
        vv = JP_V.get(v, "")
        nas = vv.endswith("N")
        vv = vv[:1]
        # consonnes seules : on ajoute « u » (« o » après t et d), comme en japonais
        for c in cs[:-1] if vv else cs:
            if c == "r" and not vv and r:
                r += "ル"
            else:
                r += _kana(c, "o" if c in ("t", "d") else "u")
        if vv:
            c = cs[-1] if cs else ""
            if v == "y" and c and c not in ("j", "w"):
                r += {"k": "キュ", "s": "シュ", "t": "テュ", "d": "デュ", "n": "ニュ", "r": "リュ", "m": "ミュ", "b": "ビュ", "p": "ピュ", "f": "フュ", "z": "ジュ"}.get(c, _kana(c, "u"))
            else:
                r += _kana(c, vv)
            if nas:
                r += "ン"
    return r


# arabe : avec les voyelles écrites (lettres longues), comme un Maghrébin lirait le français
AR_V = {"a": "ا", "e": "ي", "E": "ي", "@": "ِ", "i": "ي", "o": "و", "0": "و", "u": "و", "y": "و", "2": "و", "9": "و", "A": "ان", "I": "ين", "N": "ون"}
AR_C = {"p": "ب", "b": "ب", "t": "ت", "d": "د", "k": "ك", "g": "ق", "f": "ف", "v": "ف", "s": "س", "z": "ز", "S": "ش", "Z": "ج", "m": "م",
        "n": "ن", "J": "ني", "l": "ل", "R": "ر", "G": "نغ", "j": "ي", "w": "و", "H": "و"}


def _ar(s):
    r = ""
    for si, (cons, v) in enumerate(_syl(s)):
        if not cons and si == 0 and v:
            r += {"a": "آ", "A": "أن", "i": "إي", "e": "إي", "E": "إي", "I": "إين"}.get(v, "أو")
            continue
        r += "".join(AR_C.get(c, c) for c in cons)
        if v:
            r += AR_V.get(v, "")
    return r


def _qc(text):
    """Québécois : le texte reste en français, avec les sons d'ici (« tu » → « tsu », « dire » → « dzire », « moi » → « moé »)."""
    t = re.sub(r"\b(m|t|s)oi\b", r"\1oé", text, flags=re.I)
    t = re.sub(r"\b([tT])(u|i)", r"\1s\2", t)
    t = re.sub(r"\b([dD])(u|i)", r"\1z\2", t)
    t = re.sub(r"(?<=[aeiouéèê])t(i|u)", r"ts\1", t)
    t = re.sub(r"(?<=[aeiouéèê])d(i|u)", r"dz\1", t)
    t = re.sub(r"\bil y a\b", "y'a", t)
    t = re.sub(r"\bils\b", "y", t)
    t = re.sub(r"\bje suis\b", "chu", t)
    return t


CODES = {"es": _es, "it": _it, "de": _de, "en": _en, "us": lambda s: _en(s, True), "ru": _ru, "jp": _jp, "ar": _ar}
PUNCT = {"jp": {",": "、", ".": "。", "?": "？", "!": "！", ";": "、", ":": "、"}, "ar": {",": "،", "?": "؟", ";": "؛"}}


def supported(code):
    return code in CODES or code == "qc"


_LANGS = (("es", ("espagnol", "spanish", "hispan", "latino", "mexicain", "argentin")), ("it", ("italien", "italian")),
          ("de", ("allemand", "german", "autrichien")), ("us", ("américain", "americain", "american", "us ")),
          ("en", ("anglais", "british", "english", "britannique")), ("ru", ("russe", "russian", "slave")),
          ("jp", ("japonais", "japanese")), ("ar", ("arabe", "arabic", "maghreb", "marocain", "algérien", "tunisien")),
          ("qc", ("québécois", "quebecois", "québec", "quebec", "canadien")))


def code_of(label, loose=False):
    """« accent espagnol » (description d'une voix) → « es ». loose : le nom de la langue suffit (« voix d'un espagnol »)."""
    low = " " + (label or "").lower() + " "
    for k, words in _LANGS:
        for w in words:
            if ("accent " + w in low) or ("accent " in low and w in low) or (loose and w in low):
                return k
    return ""


def respell(text, code):
    """Texte français → le même texte écrit comme le prononcerait quelqu'un avec cet accent."""
    if code == "qc":
        return _qc(text)
    global _SCRIPT
    f = CODES.get(code)
    if not f:
        return text
    _SCRIPT = code in ("ru", "jp", "ar")
    out = []
    for kind, v in phonemes(text):
        if kind == "w":
            out.append(f(v) if v else "")
        else:
            p = PUNCT.get(code)
            out.append("".join(p.get(ch, ch) for ch in v) if p and not v.startswith("[") else v)
    s = "".join(out)
    if code == "jp":
        s = re.sub(r"\s+", " ", s)        # le japonais ne met pas d'espaces, mais elles aident le modèle à respirer entre les mots
    if code in ("es", "it", "de", "en", "us", "ru"):
        s = re.sub(r"(^|[.!?…]\s+)([a-zäöüñèа-яё])", lambda m: m.group(1) + m.group(2).upper(), s)
    return unicodedata.normalize("NFC", s.strip())
