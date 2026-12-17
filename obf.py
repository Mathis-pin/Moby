"""Moby — obfuscation de scripts Lua (ex. ressources FiveM à vendre).

But : rendre un script illisible et pénible à recopier, tout en restant exécutable à l'identique par le serveur.
Honnête : rien n'est incassable (la machine doit exécuter le code, donc on peut toujours le « déplier »), mais ça
décourage largement la copie.

Ce qui est fait, sans jamais changer le comportement :
- les commentaires sont retirés ;
- toutes les chaînes de caractères sont chiffrées (XOR) et redécodées à l'exécution : plus aucun texte lisible ;
- le code est compacté (minifié) ;
- option « renforcée » : le tout est encodé dans un bloc unique rechargé par load() à l'exécution.

Ce qui n'est PAS touché (sinon le script casserait), donc laissé lisible : les noms globaux, les natives FiveM, les
exports, les noms d'événements, les clés de tables. On ne renomme pas les variables (trop risqué sans analyse de portée).
Les fichiers de config et fxmanifest.lua sont laissés en clair."""
import os
import re

import outils as O
import tools as T
from tools import tool, F, ToolError

KEYWORDS = {"and", "break", "do", "else", "elseif", "end", "false", "for", "function", "goto", "if", "in",
            "local", "nil", "not", "or", "repeat", "return", "then", "true", "until", "while"}


# --------------------------------------------------------------------------
# Lexer Lua (suffisant pour FiveM : chaînes, commentaires, nombres, noms, opérateurs)
# --------------------------------------------------------------------------
def _long_bracket(src, i):
    """Si src[i] ouvre un bracket long [[ ou [=*[ : renvoie (niveau, début du contenu), sinon None."""
    if src[i] != "[":
        return None
    j = i + 1
    eq = 0
    while j < len(src) and src[j] == "=":
        eq += 1
        j += 1
    if j < len(src) and src[j] == "[":
        return eq, j + 1
    return None


def _read_long(src, i):
    """Lit un bracket long ouvert en i. Renvoie (texte_brut_complet, contenu, fin)."""
    res = _long_bracket(src, i)
    eq, start = res
    close = "]" + "=" * eq + "]"
    end = src.find(close, start)
    if end == -1:
        end = len(src)
        content = src[start:end]
        full = src[i:end]
    else:
        content = src[start:end]
        full = src[i:end + len(close)]
        end = end + len(close)
    # un bracket long qui commence par un saut de ligne perd ce saut (règle Lua)
    if content.startswith("\r\n"):
        content = content[2:]
    elif content.startswith("\n") or content.startswith("\r"):
        content = content[1:]
    return full, content, end


def tokenize(src):
    """→ liste de (kind, text, value?) ; value n'est renseignée que pour les chaînes (leur contenu réel)."""
    toks = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        # espaces
        if c in " \t\r\n":
            j = i + 1
            while j < n and src[j] in " \t\r\n":
                j += 1
            toks.append(("space", src[i:j], None))
            i = j
            continue
        # commentaires
        if c == "-" and i + 1 < n and src[i + 1] == "-":
            if i + 2 < n and _long_bracket(src, i + 2):
                full, _, end = _read_long(src, i + 2)
                toks.append(("comment", src[i:end], None))
                i = end
            else:
                j = i + 2
                while j < n and src[j] not in "\r\n":
                    j += 1
                toks.append(("comment", src[i:j], None))
                i = j
            continue
        # chaînes longues
        if c == "[" and _long_bracket(src, i):
            full, content, end = _read_long(src, i)
            toks.append(("string", full, content.encode("utf-8", "surrogatepass")))
            i = end
            continue
        # chaînes entre guillemets
        if c in "\"'":
            val, full, end = _read_quoted(src, i)
            toks.append(("string", full, val))      # val = bytes réels, ou None si décodage incertain
            i = end
            continue
        # nombres
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            j = _read_number(src, i)
            toks.append(("number", src[i:j], None))
            i = j
            continue
        # noms et mots-clés
        if c.isalpha() or c == "_":
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            word = src[i:j]
            toks.append(("keyword" if word in KEYWORDS else "name", word, None))
            i = j
            continue
        # opérateurs (plus longs d'abord)
        for op in ("...", "..", "==", "~=", "<=", ">=", "//", "<<", ">>", "::"):
            if src.startswith(op, i):
                toks.append(("op", op, None))
                i += len(op)
                break
        else:
            toks.append(("op", c, None))
            i += 1
    return toks


_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
            "\\": "\\", "\"": "\"", "'": "'", "\n": "\n", "\r": "\n"}


def _read_quoted(src, i):
    """Lit une chaîne \"...\" ou '...'. Renvoie (bytes_réels ou None si incertain, texte_source, fin)."""
    quote = src[i]
    j = i + 1
    out = bytearray()
    ok = True
    n = len(src)
    while j < n:
        c = src[j]
        if c == quote:
            j += 1
            break
        if c in "\r\n":       # chaîne non terminée sur la ligne : on abandonne proprement
            ok = False
            break
        if c == "\\":
            j += 1
            if j >= n:
                ok = False
                break
            e = src[j]
            if e in _ESCAPES:
                out += _ESCAPES[e].encode("utf-8")
                j += 1
            elif e == "x" and j + 2 < n:
                try:
                    out.append(int(src[j + 1:j + 3], 16))
                    j += 3
                except ValueError:
                    ok = False
                    break
            elif e == "z":        # saute les espaces qui suivent
                j += 1
                while j < n and src[j] in " \t\r\n":
                    j += 1
            elif e.isdigit():
                k = j
                num = ""
                while k < n and src[k].isdigit() and len(num) < 3:
                    num += src[k]
                    k += 1
                out.append(int(num) & 0xFF)
                j = k
            elif e == "u" and j + 1 < n and src[j + 1] == "{":
                end = src.find("}", j)
                if end == -1:
                    ok = False
                    break
                try:
                    out += chr(int(src[j + 2:end], 16)).encode("utf-8")
                    j = end + 1
                except ValueError:
                    ok = False
                    break
            else:
                ok = False      # échappement exotique : on ne chiffrera pas cette chaîne
                break
        else:
            out += c.encode("utf-8", "surrogatepass")
            j += 1
    # avance jusqu'à la vraie fin de la chaîne dans la source, même si on a abandonné le décodage
    k = i + 1
    while k < n:
        if src[k] == "\\":
            k += 2
            continue
        if src[k] == quote:
            k += 1
            break
        if src[k] in "\r\n":
            break
        k += 1
    return (bytes(out) if ok else None), src[i:k], k


def _read_number(src, i):
    n = len(src)
    j = i
    if src[i] == "0" and i + 1 < n and src[i + 1] in "xX":
        j = i + 2
        while j < n and (src[j] in "0123456789abcdefABCDEF.pP" or (src[j] in "+-" and src[j - 1] in "pP")):
            j += 1
    else:
        while j < n and (src[j].isdigit() or src[j] in ".eE" or (src[j] in "+-" and src[j - 1] in "eE")):
            j += 1
    return j


# --------------------------------------------------------------------------
# Chiffrement des chaînes + minification
# --------------------------------------------------------------------------
def _enc_hex(data, key):
    return "".join("%02x" % (b ^ key[i % len(key)]) for i, b in enumerate(data))


def _prelude(dec_name, key):
    """Code Lua d'un décodeur XOR→chaîne, avec sa clé intégrée."""
    kh = "".join("%02x" % b for b in key)
    return (f'local {dec_name}=(function() local K="{kh}" local kn=#K//2 return function(h) local t={{}} '
            f'local m=1 for i=1,#h,2 do local b=tonumber(h:sub(i,i+1),16) '
            f'local k=tonumber(K:sub((m-1)*2%#K+1,(m-1)*2%#K+2),16) t[#t+1]=string.char(b~k) m=m+1 end '
            f'return table.concat(t) end end)()\n')


def _needs_space(a, b):
    """Faut-il un espace entre les textes de deux jetons pour qu'ils ne fusionnent pas ?"""
    if not a or not b:
        return False
    x, y = a[-1], b[0]
    wordish = (x.isalnum() or x == "_") and (y.isalnum() or y == "_")
    opish = x in "-.<>=~:/[]" and y in "-.<>=~:/[]"
    return wordish or opish


def _transform(src):
    import os as _os
    key = _os.urandom(8)
    dec = "_" + _rand_name()
    toks = tokenize(src)
    out = []
    prev = ""
    for kind, text, val in toks:
        if kind in ("space", "comment"):
            continue
        if kind == "string" and val is not None:
            piece = f'{dec}("{_enc_hex(val, key)}")'
        else:
            piece = text
        if out and _needs_space(prev, piece):
            out.append(" ")
        out.append(piece)
        prev = piece
    body = "".join(out)
    return _prelude(dec, key) + body


def _rand_name():
    import os as _os
    import string
    alpha = string.ascii_letters
    return "".join(alpha[b % len(alpha)] for b in _os.urandom(8))


def obfuscate_lua(src, strong=False):
    inner = _transform(src)
    if not strong:
        return "-- Protégé par Moby\n" + inner
    import os as _os
    key = _os.urandom(8)
    dec = "_" + _rand_name()
    blob = _enc_hex(inner.encode("utf-8"), key)
    # « return » pour laisser passer ce que le script renvoie (modules, exports FiveM qui font « return … »)
    return "-- Protégé par Moby\n" + _prelude(dec, key) + f'return load({dec}("{blob}"))()\n'


obfuscate_source = obfuscate_lua       # compat


# --------------------------------------------------------------------------
# Python : le code est encodé (zlib + base85, option XOR) et exécuté à l'identique par exec().
# --------------------------------------------------------------------------
def obfuscate_python(src, strong=False):
    import base64
    import zlib
    import os as _os
    data = zlib.compress(src.encode("utf-8"), 9)
    if strong:
        key = _os.urandom(8)
        data = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
        blob = base64.b85encode(data).decode()
        kh = base64.b85encode(key).decode()
        return ("# Protégé par Moby\n"
                "import base64 as _b, zlib as _z\n"
                f"_k = _b.b85decode('{kh}')\n"
                f"_x = _b.b85decode('{blob}')\n"
                "_x = bytes(c ^ _k[i % len(_k)] for i, c in enumerate(_x))\n"
                "exec(compile(_z.decompress(_x), '<moby>', 'exec'))\n")
    blob = base64.b85encode(data).decode()
    return ("# Protégé par Moby\n"
            "import base64 as _b, zlib as _z\n"
            f"exec(compile(_z.decompress(_b.b85decode('{blob}')), '<moby>', 'exec'))\n")


# --------------------------------------------------------------------------
# JavaScript : le code est encodé (base64, option XOR) et exécuté à l'identique par eval(). Marche sous Node et
# dans le navigateur (balise <script> classique). Ne convient pas aux modules ES (import/export) ni aux .mjs.
# --------------------------------------------------------------------------
def obfuscate_js(src, strong=False):
    import base64
    import os as _os
    data = src.encode("utf-8")
    if strong:
        key = _os.urandom(8)
        data = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
        b64 = base64.b64encode(data).decode()
        kh = ",".join(str(b) for b in key)
        return ("// Protégé par Moby\n"
                f"(function(){{var _K=[{kh}];"
                f"var _r=(typeof Buffer!=='undefined')?Buffer.from('{b64}','base64').toString('binary'):atob('{b64}');"
                "var _o='';for(var i=0;i<_r.length;i++){_o+=String.fromCharCode(_r.charCodeAt(i)^_K[i%_K.length]);}"
                "var _c=(typeof Buffer!=='undefined')?Buffer.from(_o,'binary').toString('utf8'):decodeURIComponent(escape(_o));"
                "(0,eval)(_c);})();\n")
    b64 = base64.b64encode(data).decode()
    return ("// Protégé par Moby\n"
            f"(function(){{var _c=(typeof Buffer!=='undefined')?Buffer.from('{b64}','base64').toString('utf8')"
            f":decodeURIComponent(escape(atob('{b64}')));(0,eval)(_c);}})();\n")


_OBF = {".lua": obfuscate_lua, ".py": obfuscate_python, ".pyw": obfuscate_python, ".js": obfuscate_js, ".cjs": obfuscate_js}


def obfuscate(src, ext, strong=False):
    fn = _OBF.get(ext.lower())
    if not fn:
        raise ToolError("langage non pris en charge")
    return fn(src, strong)


# --------------------------------------------------------------------------
# Outil
# --------------------------------------------------------------------------
_SKIP_DEFAULT = "fxmanifest.lua, __resource.lua, config.lua, *config*.lua, *.cfg"
_SUPPORTED = (".lua", ".py", ".pyw", ".js", ".cjs")


@tool("code_protect", "Protéger du code", "files",
      "Rend ton code source (Lua, Python, JavaScript) illisible et pénible à copier, tout en le laissant fonctionner. "
      "Pour vendre ou partager sans se faire voler le code.",
      accept=("any",), per_file=False, multi=True, kind="optional", button="Protéger",
      fields=[F("strong", "Protection renforcée", "toggle", True),
              F("skip", "Laisser en clair", "text", _SKIP_DEFAULT, placeholder="config.lua, fxmanifest.lua, *.cfg"),
              F("backup", "Sauvegarder mes originaux dans un coffre", "toggle", False),
              F("bpass", "Mot de passe de la sauvegarde", "password", "", show={"backup": True}),
              F("_dir", "Enregistrer dans", "dir", "")],
      note="Langages : Lua (ressources FiveM…), Python, JavaScript. Les fichiers de config et fxmanifest.lua sont laissés "
           "en clair par défaut (sinon la ressource ne démarre pas) ; les autres fichiers (images, .exe…) sont juste "
           "recopiés tels quels. Honnête : ça décourage fortement la copie, rien n'est incassable. Tes fichiers d'origine "
           "ne sont pas touchés. Un programme déjà compilé (.exe) ne peut pas être protégé ainsi : protège son code "
           "source avant de le compiler.")
def t_lua_obfuscate(ctx, files, o):
    import fnmatch
    import shutil
    skip = [p.strip().lower() for p in (o.get("skip") or "").replace(";", ",").split(",") if p.strip()]
    strong = bool(o.get("strong"))

    def skipped(name):
        return any(fnmatch.fnmatch(name.lower(), pat) for pat in skip)

    # on réunit les fichiers, en gardant la structure des dossiers
    jobs = []        # (chemin source, chemin relatif de sortie)
    for p in files:
        p = os.path.abspath(p)
        if os.path.isdir(p):
            root = os.path.basename(p.rstrip("/\\")) or "code"
            for dp, dirs, fs in os.walk(p):
                for fn in sorted(fs):
                    rel = os.path.relpath(os.path.join(dp, fn), p)
                    jobs.append((os.path.join(dp, fn), os.path.join(root, rel)))
                dirs.sort()
        elif os.path.isfile(p):
            jobs.append((p, os.path.basename(p)))
    if not any(j[0].lower().endswith(_SUPPORTED) for j in jobs):
        raise ToolError("Ajoute du code Lua, Python ou JavaScript (ou un dossier qui en contient).")

    first = files[0]
    parent = first.rstrip("/\\") if os.path.isdir(first) else os.path.dirname(first)
    base_out = o.get("_dir") or (os.path.dirname(parent) if os.path.isdir(first) else parent)
    stem = os.path.basename(parent) if os.path.isdir(first) else "code"
    out_root = os.path.join(base_out, stem + " (protégé)")
    k = 2
    while os.path.exists(out_root):
        out_root = os.path.join(base_out, stem + f" (protégé {k})")
        k += 1

    done = protected = clear = 0
    by_lang = {}
    total = len(jobs)
    for srcpath, rel in jobs:
        ctx.step(100 * done / total, f"Protection… {os.path.basename(srcpath)}")
        dest = os.path.join(out_root, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        ext = os.path.splitext(srcpath)[1].lower()
        if ext in _SUPPORTED and not skipped(os.path.basename(srcpath)):
            try:
                code = open(srcpath, "r", encoding="utf-8", errors="surrogatepass").read()
            except Exception:
                code = open(srcpath, "r", encoding="utf-8", errors="replace").read()
            try:
                out = obfuscate(code, ext, strong=strong)
            except ToolError:
                shutil.copy2(srcpath, dest)
                done += 1
                continue
            with open(dest, "w", encoding="utf-8", errors="surrogatepass") as fh:
                fh.write(out)
            protected += 1
            by_lang[ext] = by_lang.get(ext, 0) + 1
        else:
            shutil.copy2(srcpath, dest)
            if ext in _SUPPORTED:
                clear += 1
        done += 1
        ctx.check()
    ctx.add(out_root)
    # sauvegarde facultative : les fichiers d'origine (lisibles) rangés dans un coffre protégé par mot de passe
    backup_msg = ""
    if o.get("backup"):
        bpw = (o.get("bpass") or "").strip()
        if len(bpw) < 4:
            raise ToolError("Pour la sauvegarde, mets un mot de passe d'au moins 4 caractères (ou décoche la sauvegarde).")
        import coffre
        safe = os.path.join(out_root, stem + " - originaux.coffre")
        ctx.step(99, "Sauvegarde des originaux…")
        coffre.encrypt(files, safe, bpw, [])
        coffre._verify(safe, bpw)
        ctx.add(safe)
        backup_msg = f" Tes originaux sont sauvegardés dans « {os.path.basename(safe)} » (ton mot de passe les rouvre)."
    langs = ", ".join(f"{n} {e.lstrip('.').upper()}" for e, n in sorted(by_lang.items()))
    ctx.say(f"{protected} fichier(s) protégé(s)" + (f" ({langs})" if langs else "") +
            (f", {clear} laissé(s) en clair" if clear else "") +
            f", dans « {os.path.basename(out_root)} ». Teste avant de distribuer." + backup_msg)
