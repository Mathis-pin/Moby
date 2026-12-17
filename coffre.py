"""Moby — coffre-fort de fichiers : chiffre des fichiers ou un dossier avec un mot de passe, en un seul fichier .coffre.

Sécurité (chiffrement d'authentification, standard et éprouvé) :
- la clé vient du mot de passe par scrypt (fonction lente et gourmande en mémoire : décourage les essais massifs) ;
- les données sont chiffrées en AES-256-GCM, par morceaux : chaque morceau est authentifié, donc un fichier modifié,
  tronqué ou réordonné est détecté à l'ouverture ;
- un mauvais mot de passe est rejeté proprement ;
- rien n'est envoyé nulle part, tout se passe sur la machine.

Ce que ça fait et ne fait pas : le coffre sert à ranger, archiver ou envoyer des fichiers à l'abri. Un script (ex. Lua
FiveM) rangé dans un coffre ne tourne plus tant qu'il n'est pas ressorti : pour protéger un script qui doit s'exécuter
chez l'acheteur, c'est l'obfuscation qu'il faut, pas le coffre."""
import os
import io
import struct
import fnmatch

import outils as O
from outils import log_error
import tools as T
from tools import tool, F, ToolError

MAGIC = b"MOBYCOFFRE1\n"      # 12 octets : repère de format + version
CHUNK = 1024 * 1024           # 1 Mio de données en clair par morceau chiffré
_END = b"\x00MOBY-COFFRE-FIN"   # marqueur de fin : prouve que le fichier n'a pas été tronqué
SCRYPT_N = 2 ** 16            # coût scrypt (≈ 64 Mio de mémoire) : lourd à attaquer, rapide pour un mot de passe juste


# --------------------------------------------------------------------------
def _derive(password, salt):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=SCRYPT_N, r=8, p=1).derive(password.encode("utf-8"))


def _collect(paths, excludes):
    """Liste (nom dans le coffre, chemin réel) des fichiers à chiffrer. Un dossier est parcouru en entier.
    `excludes` : motifs (ex. config.lua, *.env) à laisser de côté, comparés au nom et au chemin relatif."""
    entries = []

    def excluded(rel, name):
        return any(fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, pat + "/*")
                   or rel.startswith(pat.rstrip("/") + "/") for pat in excludes)

    for p in paths:
        p = os.path.abspath(p)
        if os.path.isdir(p):
            root_name = os.path.basename(p.rstrip("/\\")) or "dossier"
            for dirpath, dirs, files in os.walk(p):
                for fn in sorted(files):
                    full = os.path.join(dirpath, fn)
                    rel = os.path.relpath(full, p).replace("\\", "/")
                    if excluded(rel, fn):
                        continue
                    entries.append((root_name + "/" + rel, full))
                dirs.sort()
        elif os.path.isfile(p):
            if not any(fnmatch.fnmatch(os.path.basename(p), pat) for pat in excludes):
                entries.append((os.path.basename(p), p))
    return entries


def _frames(entries, on_file=None):
    """Produit le flux en clair : pour chaque fichier, un en-tête (nom, taille) puis ses données ; 0x00 à la fin."""
    for arcname, full in entries:
        if on_file:
            on_file(arcname, full)
        data_len = os.path.getsize(full)
        name = arcname.encode("utf-8")
        yield b"\x01" + struct.pack(">H", len(name)) + name + struct.pack(">Q", data_len)
        with open(full, "rb") as fh:
            while True:
                b = fh.read(CHUNK)
                if not b:
                    break
                yield b
    yield b"\x00"


def _blocks(byte_iter, size):
    """Regroupe un flux d'octets en blocs d'exactement `size` (le dernier peut être plus court)."""
    buf = bytearray()
    for piece in byte_iter:
        buf += piece
        while len(buf) >= size:
            yield bytes(buf[:size])
            del buf[:size]
    if buf:
        yield bytes(buf)


def encrypt(paths, out_path, password, excludes, progress=None, cancel=None):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    import os as _os
    salt = _os.urandom(16)
    prefix = _os.urandom(8)
    key = _derive(password, salt)
    aes = AESGCM(key)
    entries = _collect(paths, excludes)
    if not entries:
        raise ToolError("Aucun fichier à chiffrer (tout a-t-il été exclu ?).")
    total = sum(os.path.getsize(f) for _, f in entries) or 1
    done = [0]

    def on_file(arcname, full):
        if cancel and cancel():
            raise _Cancelled()

    with open(out_path, "wb") as out:
        out.write(MAGIC)
        out.write(salt)
        out.write(bytes([16, 8, 1]))        # repères des réglages scrypt (N=2^16, r=8, p=1)
        out.write(prefix)
        counter = 0
        seen = 0
        for block in _blocks(_frames(entries, on_file), CHUNK):
            nonce = prefix + struct.pack(">I", counter)
            ct = aes.encrypt(nonce, block, MAGIC)
            out.write(struct.pack(">I", len(ct)))
            out.write(ct)
            counter += 1
            seen += len(block)
            if progress:
                progress(min(99.0, 100.0 * seen / total))
            if cancel and cancel():
                raise _Cancelled()
        nonce = prefix + struct.pack(">I", counter)
        ct = aes.encrypt(nonce, _END, MAGIC)
        out.write(struct.pack(">I", len(ct)))
        out.write(ct)
    return len(entries), total


class _Cancelled(Exception):
    pass


class _Extractor:
    """Reçoit le flux déchiffré morceau par morceau et écrit les fichiers au fur et à mesure (sans tout garder en mémoire)."""
    def __init__(self, out_dir):
        self.out_dir = out_dir
        self.buf = bytearray()
        self.state = "head"
        self.remaining = 0
        self.cur = None
        self.names = []

    def feed(self, data):
        self.buf += data
        while True:
            if self.state == "head":
                if not self.buf:
                    return
                tag = self.buf[0]
                if tag == 0x00:
                    self.state = "done"
                    return
                if len(self.buf) < 1 + 2:
                    return
                nlen = struct.unpack(">H", self.buf[1:3])[0]
                if len(self.buf) < 1 + 2 + nlen + 8:
                    return
                name = self.buf[3:3 + nlen].decode("utf-8", "replace")
                self.remaining = struct.unpack(">Q", self.buf[3 + nlen:3 + nlen + 8])[0]
                del self.buf[:3 + nlen + 8]
                safe = _safe_join(self.out_dir, name)
                os.makedirs(os.path.dirname(safe), exist_ok=True)
                self.cur = open(safe, "wb")
                self.names.append(name)
                self.state = "data"
            elif self.state == "data":
                if self.remaining <= 0:
                    self.cur.close()
                    self.cur = None
                    self.state = "head"
                    continue
                take = min(self.remaining, len(self.buf))
                if take == 0:
                    return
                self.cur.write(self.buf[:take])
                del self.buf[:take]
                self.remaining -= take
            else:
                return

    def close(self):
        if self.cur:
            self.cur.close()


def _safe_join(base, name):
    """Empêche un nom piégé (../…) d'écrire hors du dossier de sortie."""
    base = os.path.abspath(base)
    full = os.path.abspath(os.path.join(base, name))
    if full != base and not full.startswith(base + os.sep):
        raise ToolError("Nom de fichier suspect dans le coffre.")
    return full


def decrypt(in_path, out_dir, password, progress=None, cancel=None):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    size = os.path.getsize(in_path)
    with open(in_path, "rb") as fh:
        if fh.read(len(MAGIC)) != MAGIC:
            raise ToolError("Ce n'est pas un coffre Moby (ou le fichier est abîmé).")
        salt = fh.read(16)
        params = fh.read(3)
        prefix = fh.read(8)
        if len(salt) < 16 or len(prefix) < 8:
            raise ToolError("Coffre incomplet.")
        key = _derive(password, salt)
        aes = AESGCM(key)
        ex = _Extractor(out_dir)
        counter = 0
        ended = False
        try:
            while True:
                hdr = fh.read(4)
                if len(hdr) < 4:
                    break
                clen = struct.unpack(">I", hdr)[0]
                ct = fh.read(clen)
                if len(ct) < clen:
                    raise ToolError("Coffre tronqué : des données manquent.")
                nonce = prefix + struct.pack(">I", counter)
                try:
                    pt = aes.decrypt(nonce, ct, MAGIC)
                except InvalidTag:
                    ex.close()
                    if counter == 0:
                        raise ToolError("Mot de passe incorrect (ou fichier modifié).")
                    raise ToolError("Le coffre a été modifié ou est abîmé : ouverture refusée.")
                counter += 1
                if pt == _END:
                    ended = True
                    break
                ex.feed(pt)
                if progress:
                    progress(min(99.0, 100.0 * fh.tell() / size))
        finally:
            ex.close()
        if not ended:
            raise ToolError("Coffre incomplet ou tronqué : il manque la fin du fichier.")
    return ex.names


# ==========================================================================
# Outil
# ==========================================================================
@tool("coffre", "Coffre-fort", "files",
      "Chiffre des fichiers ou un dossier avec un mot de passe, en un seul fichier .coffre. Sans le mot de passe, illisible.",
      accept=("any",), per_file=False, multi=True, kind="optional", button="Verrouiller",
      fields=[F("mode", "Que faire ?", "seg", "lock", options=[["lock", "Verrouiller (chiffrer)"],
                                                               ["unlock", "Ouvrir un .coffre"]]),
              F("password", "Mot de passe", "password", "", placeholder="choisis un mot de passe solide"),
              F("exclude", "Ne pas chiffrer (facultatif)", "text", "", placeholder="config.lua, *.env",
                show={"mode": "lock"}),
              F("_dir", "Enregistrer dans", "dir", "")],
      note="Choisis un mot de passe long et garde-le : sans lui, personne (ni Moby, ni moi) ne peut rouvrir le coffre, "
           "c'est impossible à récupérer. Rien n'est envoyé en ligne. Tes fichiers d'origine ne sont pas effacés.")
def t_coffre(ctx, files, o):
    pw = (o.get("password") or "").strip()
    if len(pw) < 4:
        raise ToolError("Mets un mot de passe (au moins 4 caractères, idéalement une phrase).")
    if not files:
        raise ToolError("Ajoute des fichiers (ou un dossier) à verrouiller, ou un .coffre à ouvrir.")

    cancel = lambda: ctx.job.cancel

    if o["mode"] == "lock":
        excludes = [p.strip() for p in (o.get("exclude") or "").replace(";", ",").split(",") if p.strip()]
        first = files[0]
        # nom du coffre : le dossier, le fichier unique, ou « coffre » pour plusieurs fichiers
        if len(files) > 1:
            base = "coffre"
        elif os.path.isdir(first):
            base = os.path.basename(first.rstrip("/\\")) or "coffre"
        else:
            base = os.path.splitext(os.path.basename(first))[0]
        parent = first.rstrip("/\\") if os.path.isdir(first) else os.path.dirname(first)
        folder = o.get("_dir") or (os.path.dirname(parent) if os.path.isdir(first) else parent)
        out = os.path.join(folder, base + ".coffre")
        k = 2
        while os.path.exists(out):
            out = os.path.join(folder, f"{base} ({k}).coffre")
            k += 1
        ctx.step(1, "Chiffrement…")
        try:
            n, total = encrypt(files, out, pw, excludes, progress=lambda p: ctx.step(p, "Chiffrement…"), cancel=cancel)
        except _Cancelled:
            if os.path.exists(out):
                os.remove(out)
            raise T.Later() if ctx.job.keep else T.Stop()
        # vérification : on rouvre le coffre en mémoire pour s'assurer qu'il se déchiffre (sécurité anti-perte)
        ctx.step(99, "Vérification…")
        _verify(out, pw)
        ctx.add(out)
        if excludes:
            ctx.say(f"{n} fichier(s) chiffré(s) dans « {os.path.basename(out)} » ({O.human_size(total)}). "
                    f"Laissés en clair : {', '.join(excludes)}. Garde bien ton mot de passe.")
        else:
            ctx.say(f"{n} fichier(s) chiffré(s) dans « {os.path.basename(out)} » ({O.human_size(total)}). "
                    "Sans le mot de passe, c'est impossible à rouvrir : garde-le bien.")
    else:
        coffre = next((f for f in files if f.lower().endswith(".coffre")), files[0])
        if not coffre.lower().endswith(".coffre"):
            raise ToolError("Pour ouvrir, choisis un fichier .coffre.")
        out_dir = o.get("_dir") or os.path.join(os.path.dirname(coffre),
                                                 os.path.splitext(os.path.basename(coffre))[0] + " (ouvert)")
        k = 2
        base_dir = out_dir
        while os.path.exists(out_dir):
            out_dir = f"{base_dir} ({k})"
            k += 1
        os.makedirs(out_dir, exist_ok=True)
        ctx.step(1, "Ouverture…")
        try:
            names = decrypt(coffre, out_dir, pw, progress=lambda p: ctx.step(p, "Déchiffrement…"), cancel=cancel)
        except _Cancelled:
            import shutil
            shutil.rmtree(out_dir, ignore_errors=True)
            raise T.Later() if ctx.job.keep else T.Stop()
        except ToolError:
            import shutil
            shutil.rmtree(out_dir, ignore_errors=True)
            raise
        ctx.add(out_dir)
        ctx.say(f"{len(names)} fichier(s) sortis dans « {os.path.basename(out_dir)} ».")


def _verify(coffre, pw):
    """Rouvre le coffre sans rien écrire : si ça échoue, le coffre est inutilisable, on prévient tout de suite."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    with open(coffre, "rb") as fh:
        fh.read(len(MAGIC))
        salt = fh.read(16)
        fh.read(3)
        prefix = fh.read(8)
        key = _derive(pw, salt)
        aes = AESGCM(key)
        counter = 0
        ended = False
        while True:
            hdr = fh.read(4)
            if len(hdr) < 4:
                break
            clen = struct.unpack(">I", hdr)[0]
            ct = fh.read(clen)
            nonce = prefix + struct.pack(">I", counter)
            try:
                pt = aes.decrypt(nonce, ct, MAGIC)
            except InvalidTag:
                raise ToolError("Problème interne : le coffre créé ne se relit pas. Réessaie.")
            counter += 1
            if pt == _END:
                ended = True
                break
    if not ended:
        raise ToolError("Problème interne pendant la création du coffre. Réessaie.")
