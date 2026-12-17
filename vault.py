"""Moby — gestionnaire de mots de passe (coffre à mots de passe).

Tous les mots de passe dans un seul fichier chiffré, ouvert par un **code principal** (mot de passe maître).
Sécurité, même niveau que le coffre-fort de fichiers :
- la clé vient du code principal par scrypt (lent, gourmand en mémoire : décourage les essais) ;
- tout le contenu est chiffré en AES-256-GCM (authentifié : un fichier modifié est détecté) ;
- le fichier ne contient jamais le code principal, et rien n'est envoyé en ligne ;
- le coffre se reverrouille tout seul après un moment sans activité ;
- un code principal oublié = contenu définitivement illisible (c'est le prix de la sécurité).

Le contenu déchiffré ne vit qu'en mémoire, le temps que le coffre est ouvert.
"""
import os
import io
import json
import time
import struct
import threading

import outils as O
from outils import DEP_DIR, log_error

VAULT_PATH = os.path.join(DEP_DIR, "mots-de-passe.vault")
MAGIC = b"MOBYPWD1"
SCRYPT_N = 2 ** 16
AUTO_LOCK_S = 5 * 60        # verrouillage auto après 5 min sans activité

_lock = threading.RLock()
_state = {"key": None, "entries": None, "salt": None, "touched": 0.0}


# --------------------------------------------------------------------------
def _derive(password, salt):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=SCRYPT_N, r=8, p=1).derive(password.encode("utf-8"))


def exists():
    return os.path.isfile(VAULT_PATH)


def locked():
    with _lock:
        return _state["key"] is None


def _write(entries, key, salt):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    import zlib
    nonce = os.urandom(12)
    data = zlib.compress(json.dumps(entries, ensure_ascii=False).encode("utf-8"), 9)
    ct = AESGCM(key).encrypt(nonce, data, MAGIC)
    tmp = VAULT_PATH + ".tmp"
    with open(tmp, "wb") as f:
        f.write(MAGIC + salt + nonce + ct)
    os.replace(tmp, VAULT_PATH)      # écriture atomique : pas de coffre à moitié écrit


def create(master):
    """Crée un coffre vide avec le code principal donné (échoue s'il existe déjà)."""
    if exists():
        raise O.ToolError("Un coffre existe déjà.") if hasattr(O, "ToolError") else ValueError("existe")
    salt = os.urandom(16)
    key = _derive(master, salt)
    _write([], key, salt)
    with _lock:
        _state.update(key=key, entries=[], salt=salt, touched=time.time())
    return True


def unlock(master):
    """Ouvre le coffre. Renvoie True si le code est bon, False sinon."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    import zlib
    if not exists():
        return False
    with open(VAULT_PATH, "rb") as f:
        raw = f.read()
    if raw[:8] != MAGIC or len(raw) < 8 + 16 + 12 + 16:
        raise ValueError("Fichier de coffre abîmé.")
    salt = raw[8:24]
    nonce = raw[24:36]
    ct = raw[36:]
    key = _derive(master, salt)
    try:
        data = AESGCM(key).decrypt(nonce, ct, MAGIC)
    except InvalidTag:
        return False
    entries = json.loads(zlib.decompress(data).decode("utf-8"))
    with _lock:
        _state.update(key=key, entries=entries, salt=salt, touched=time.time())
    return True


def lock():
    with _lock:
        _state.update(key=None, entries=None, salt=None, touched=0.0)


def touch():
    with _lock:
        if _state["key"] is not None:
            _state["touched"] = time.time()


def auto_lock_check():
    """Verrouille si le coffre est resté ouvert sans activité : appelé régulièrement par l'interface."""
    with _lock:
        if _state["key"] is not None and time.time() - _state["touched"] > AUTO_LOCK_S:
            lock()
            return True
    return False


def _require():
    if _state["key"] is None:
        raise ValueError("verrouillé")


def _persist():
    _write(_state["entries"], _state["key"], _state["salt"])


def list_entries(query=""):
    """Liste des entrées SANS les mots de passe (le mot de passe n'est lu qu'à la demande)."""
    with _lock:
        _require()
        q = (query or "").strip().lower()
        out = []
        for e in _state["entries"]:
            if q and q not in (e.get("title", "") + " " + e.get("username", "") + " " + e.get("url", "")).lower():
                continue
            out.append({"id": e["id"], "title": e.get("title", ""), "username": e.get("username", ""),
                        "url": e.get("url", ""), "updated": e.get("updated", "")})
        out.sort(key=lambda x: x["title"].lower())
        _state["touched"] = time.time()
        return out


def get_entry(eid):
    with _lock:
        _require()
        for e in _state["entries"]:
            if e["id"] == eid:
                _state["touched"] = time.time()
                return dict(e)
    return None


def save_entry(entry):
    """Ajoute (sans id) ou met à jour (avec id) une entrée."""
    with _lock:
        _require()
        entry = {k: str(entry.get(k, "")) for k in ("id", "title", "username", "password", "url", "notes")}
        if not entry["title"].strip():
            raise ValueError("Donne au moins un nom à l'entrée.")
        entry["updated"] = time.strftime("%Y-%m-%d")
        if entry.get("id"):
            for i, e in enumerate(_state["entries"]):
                if e["id"] == entry["id"]:
                    _state["entries"][i] = entry
                    break
            else:
                _state["entries"].append(entry)
        else:
            entry["id"] = os.urandom(8).hex()
            _state["entries"].append(entry)
        _persist()
        _state["touched"] = time.time()
        return entry["id"]


def delete_entry(eid):
    with _lock:
        _require()
        _state["entries"] = [e for e in _state["entries"] if e["id"] != eid]
        _persist()
        _state["touched"] = time.time()
    return True


def change_master(old, new):
    with _lock:
        _require()
        # on vérifie l'ancien code en le redérivant sur le sel courant et en comparant à la clé en mémoire
        if _derive(old, _state["salt"]) != _state["key"]:
            return False
        if len(new) < 4:
            raise ValueError("Le nouveau code doit faire au moins 4 caractères.")
        salt = os.urandom(16)
        key = _derive(new, salt)
        _state.update(key=key, salt=salt, touched=time.time())
        _persist()
    return True


# --------------------------------------------------------------------------
def generate(length=20, upper=True, digits=True, symbols=True):
    import secrets
    import string
    pool = string.ascii_lowercase
    musts = [secrets.choice(string.ascii_lowercase)]
    if upper:
        pool += string.ascii_uppercase
        musts.append(secrets.choice(string.ascii_uppercase))
    if digits:
        pool += string.digits
        musts.append(secrets.choice(string.digits))
    if symbols:
        sym = "!@#$%*-_=+?"
        pool += sym
        musts.append(secrets.choice(sym))
    length = max(8, min(64, int(length)))
    chars = musts + [secrets.choice(pool) for _ in range(length - len(musts))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def strength(pw):
    """Petite estimation (0-4) de la robustesse d'un mot de passe, pour un repère visuel."""
    import math
    pw = pw or ""
    pool = 0
    if any(c.islower() for c in pw):
        pool += 26
    if any(c.isupper() for c in pw):
        pool += 26
    if any(c.isdigit() for c in pw):
        pool += 10
    if any(not c.isalnum() for c in pw):
        pool += 20
    bits = len(pw) * math.log2(pool) if pool else 0
    return 0 if bits < 28 else 1 if bits < 40 else 2 if bits < 60 else 3 if bits < 80 else 4


# --------------------------------------------------------------------------
def import_csv(path):
    """Importe un export CSV de Firefox ou Chrome (colonnes url/name, username, password)."""
    import csv
    with _lock:
        _require()
        added = 0
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            fields = {k.lower().strip(): k for k in (reader.fieldnames or [])}
            col = lambda *names: next((fields[n] for n in names if n in fields), None)
            c_url = col("url", "login_uri", "web site", "website")
            c_user = col("username", "login_username", "login", "user")
            c_pass = col("password", "login_password", "pass")
            c_name = col("name", "title", "hostname")
            if not c_pass:
                raise ValueError("Ce CSV ne ressemble pas à un export de mots de passe (colonne mot de passe introuvable).")
            for row in reader:
                pw = (row.get(c_pass) or "").strip()
                if not pw:
                    continue
                url = (row.get(c_url) or "").strip() if c_url else ""
                title = (row.get(c_name) or "").strip() if c_name else ""
                if not title:
                    title = url.replace("https://", "").replace("http://", "").split("/")[0] or "Sans nom"
                _state["entries"].append({"id": os.urandom(8).hex(), "title": title,
                                          "username": (row.get(c_user) or "").strip() if c_user else "",
                                          "password": pw, "url": url, "notes": "", "updated": time.strftime("%Y-%m-%d")})
                added += 1
        if added:
            _persist()
        _state["touched"] = time.time()
        return added


def count():
    with _lock:
        return len(_state["entries"]) if _state["entries"] is not None else 0
