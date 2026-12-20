"""
Studio : mixage et mastering réglés automatiquement, puis ajustables à l'oreille, en direct.

Une session garde en mémoire le travail lent (lecture des pistes, nettoyage des voix, analyse du morceau) ; chaque réglage ne
refait que le rendu d'un passage d'une vingtaine de secondes, joué en boucle. « Original » et « Moby » sont toujours au même
volume : on juge le son, pas qui joue le plus fort. L'export refait le morceau entier avec exactement les mêmes réglages.
"""
import json
import os
import re
import shutil
import threading
import time
import uuid

import numpy as np

import outils as O
import son as S

SR = 48000
SEG = 14.0                                        # secondes écoutées en boucle (court : chaque réglage s'entend vite)
LISTEN = -16.0                                    # volume d'écoute commun à l'original et à Moby (LUFS)


class _Stale(Exception):
    """Un réglage plus récent est arrivé : le rendu en cours est abandonné."""
WORK = os.path.join(O.WORK_DIR, "studio")
PRESETS = os.path.join(O.DEP_DIR, "presets")
PROJECTS = os.path.join(O.DEP_DIR, "studio_projets")


def project_id(files):
    import hashlib
    return hashlib.sha1("|".join(sorted(os.path.normcase(f) for f in files)).encode()).hexdigest()[:16]

# --------------------------------------------------------------------------
# Les réglages : clé, libellé, groupe, type, bornes, et s'ils sont visibles sans « Réglages avancés »
# --------------------------------------------------------------------------
def _r(key, label, group, lo, hi, step, unit="%", basic=False, hint="", slow=False, scale=100.0):
    return {"key": key, "label": label, "group": group, "type": "range", "min": lo, "max": hi, "step": step, "unit": unit,
            "basic": basic, "hint": hint, "slow": slow, "scale": scale}


MIX_FIELDS = [
    _r("voice_db", "Volume de la voix", "Voix", -6, 6, 0.5, "dB", True, "Par rapport au réglage automatique", scale=1),
    _r("presence", "Présence de la voix", "Voix", 0, 100, 5, basic=True, hint="Fait ressortir la voix devant la prod (autour de 3 kHz)"),
    _r("air", "Air sur la voix", "Voix", 0, 100, 5, basic=True, hint="Brillance au-dessus de 7 kHz, recréée même si la prise en manque"),
    _r("vreverb", "Réverbe de la voix", "Voix", 0, 100, 5, basic=True, hint="Derrière la voix : elle s'efface quand tu rappes"),
    _r("vdelay", "Écho de la voix", "Voix", 0, 100, 5, hint="Calé sur le tempo, seulement entre les phrases"),
    _r("vcomp", "Compression de la voix", "Voix", 0, 100, 5, hint="Plus haut : voix plus régulière, plus collée devant"),
    _r("rider", "Suivi mot par mot", "Voix", 0, 100, 5, hint="Remonte les mots trop bas et redescend les trop forts avant la compression : chaque mot se comprend"),
    _r("ess", "Dé-esseur", "Voix", 0, 100, 5, hint="Adoucit les « s » et les « ch » qui sifflent"),
    _r("back_db", "Volume", "Chœurs et doubles", -8, 6, 0.5, "dB", hint="Chœurs, doubles, 2e voix enregistrées et créées", scale=1),
    _r("back_presence", "Présence", "Chœurs et doubles", 0, 100, 5),
    _r("back_air", "Air", "Chœurs et doubles", 0, 100, 5),
    _r("back_reverb", "Réverbe", "Chœurs et doubles", 0, 100, 5),
    _r("back_width", "Largeur", "Chœurs et doubles", 0, 100, 5, hint="Écart gauche-droite des chœurs"),
    _r("back_comp", "Compression", "Chœurs et doubles", 0, 100, 5),
    _r("beat_db", "Volume de la prod", "Prod", -6, 6, 0.5, "dB", True, "Par rapport au réglage automatique", scale=1),
    _r("punch", "Punch", "Prod", 0, 100, 5, basic=True, hint="Attaques de la batterie et de l'instru mises en avant"),
    _r("low_db", "Basse", "Prod", -6, 6, 0.5, "dB", hint="Volume de la piste de basse (plusieurs pistes)", scale=1),
    _r("carve", "Place pour la voix", "Prod", 0, 100, 5, basic=True,
       hint="La prod se creuse seulement aux fréquences où la voix chante, et seulement quand elle chante : la prod garde sa force"),
    _r("width", "Largeur stéréo", "Prod", 0, 100, 5, hint="Placement gauche-droite des instruments et des chœurs"),
    _r("depth", "Profondeur des instruments", "Prod", 0, 100, 5, hint="Petite pièce autour des instruments et de la caisse claire"),
    {"key": "sound", "label": "Son visé", "group": "Ensemble", "type": "select", "options": [["auto", "Neutre"]], "basic": True,
     "hint": "L'équilibre de tout le mix est comparé à ce son"},
    _r("integ", "Intégration à la prod", "Ensemble", 0, 100, 5, True,
       "La voix sature un peu quand la prod pousse et partage sa pièce : dans la prod, pas posée dessus"),
    _r("tone", "Correction vers le son visé", "Ensemble", 0, 100, 5),
    _r("glue", "Liant (compression d'ensemble)", "Ensemble", 0, 100, 5),
    _r("warmth", "Chaleur (saturation de bande)", "Ensemble", 0, 100, 5),
    _r("tune", "Justesse (correction des notes)", "Voix", 0, 100, 5,
       hint="Recentre les notes chantées sur la gamme, sans effet robot : le rap parlé, les glissés et le vibrato ne bougent pas", slow=True),
    {"key": "tkey", "label": "Tonalité", "group": "Voix", "type": "select", "options": [], "hint": "Auto : détectée sur la prod", "slow": True},
    _r("denoise", "Réduction du souffle", "Nettoyage", 0, 100, 5, slow=True, hint="Refait le nettoyage des voix (quelques secondes)"),
    _r("eqv", "Correction des fréquences de la voix", "Nettoyage", 0, 100, 5, slow=True, hint="Refait le nettoyage des voix"),
]
MASTER_FIELDS = [
    {"key": "m_on", "label": "Mastering", "group": "Mastering", "type": "toggle", "basic": True},
    {"key": "m_style", "label": "Style", "group": "Mastering", "type": "select", "options": [], "basic": True},
    _r("m_target", "Volume final", "Mastering", -16, -7, 0.5, "LUFS", True, "−14 : streaming ; −10 à −9 : rap actuel", scale=1),
    _r("m_eq", "Correction des fréquences", "Mastering", 0, 100, 5),
    _r("m_low", "Grave", "Mastering", -4, 4, 0.5, "dB", hint="Étagère sous 90 Hz", scale=1),
    _r("m_high", "Air", "Mastering", -4, 4, 0.5, "dB", hint="Étagère au-dessus de 9 kHz", scale=1),
    _r("m_polish", "Brillance", "Mastering", 0, 100, 5, hint="Harmoniques recréées tout en haut"),
    _r("m_warmth", "Chaleur", "Mastering", 0, 100, 5, hint="Saturation de bande très légère"),
    _r("m_dyn", "Compression", "Mastering", 0, 100, 5, hint="Par bandes, 2 dB au plus"),
    _r("m_clip", "Écrêtage des pointes", "Mastering", 0, 6, 0.5, "dB", hint="Garde le punch à fort volume", scale=1),
    _r("m_width", "Largeur", "Mastering", 0, 100, 5),
    _r("m_ceil", "Plafond", "Mastering", -2, -0.1, 0.1, "dBTP", scale=1),
]
MASTER_DEFAULTS = {"m_on": True, "m_style": "auto", "m_target": -11.0, "m_eq": 0.8, "m_low": 0.0, "m_high": 0.0, "m_polish": 1.0,
                   "m_warmth": 1.0, "m_dyn": 0.6, "m_clip": 4.0, "m_width": 0.55, "m_ceil": -1.0}


def fields(kind):
    import cibles
    targets = [[k, f"{t['name']} · appris sur {t['n']} titres"] for k, t in cibles.targets()]
    out = []
    for f in (MIX_FIELDS if kind == "mix" else []) + MASTER_FIELDS:
        f = dict(f)
        if f["key"] == "sound":
            f["options"] = [["auto", "Neutre"]] + targets
        if f["key"] == "tkey":
            f["options"] = [["auto", "Auto (détectée)"]] + [[f"{i}:{m}", f"{S.NOTE_NAMES[i]} {'majeur' if m == 'maj' else 'mineur'}"]
                                                           for m in ("maj", "min") for i in range(12)]
        if f["key"] == "m_style":
            f["options"] = [["auto", "Auto (d'après le morceau)"]] + targets + [[k, v[0]] for k, v in S.MSTYLES.items()]
        out.append(f)
    return out


def defaults(kind, sound="auto"):
    import cibles
    P = {k: v for k, v in S.MIX_DEFAULTS.items() if k != "vstyle"} if kind == "mix" else {}
    if kind == "mix":
        P.update(tracks={}, regions=[], roles={})
    P.update(MASTER_DEFAULTS)
    t = cibles.get(sound) if sound != "auto" else None
    if t is None:
        tg = cibles.targets()
        if tg:
            sound, t = tg[0]
    if t is not None:
        if kind == "mix":
            P["sound"] = sound
        P["m_style"] = sound
        P["m_target"] = round(float(t["lufs"]["25"]) * 2) / 2
    return P


# --------------------------------------------------------------------------
# Session
# --------------------------------------------------------------------------
class Session:
    def __init__(self, kind, files, roles, video=None):
        self.id = uuid.uuid4().hex[:10]
        self.kind, self.files, self.roles = kind, files, roles
        self.video = video                                  # sound design : la vidéo qui reçoit le son à l'export
        self.dir = os.path.join(WORK, self.id)
        os.makedirs(self.dir, exist_ok=True)
        self.lock = threading.Lock()
        self.phase, self.pct, self.text, self.error = "prepare", 0.0, "Lecture des pistes…", ""
        self.P = defaults(kind)
        self.auto = json.loads(json.dumps(self.P))           # réglages automatiques (pour « remettre en automatique »)
        self.prep = None                                    # mixage : préparation des pistes
        self.tracks = []
        self.splitting = None
        self.render_error = ""
        self.splits = []
        self.pid = project_id(files)
        self.project = None
        try:
            self.project = json.load(open(os.path.join(PROJECTS, self.pid + ".json"), encoding="utf-8"))
            if self.project.get("kind") == kind:
                self.P.update({k: v for k, v in self.project.get("values", {}).items() if k in self.P})
                self.splits = list(self.project.get("splits", []))
                if not self.video and os.path.isfile(self.project.get("video") or ""):
                    self.video = self.project["video"]
            else:
                self.project = None
        except Exception:
            self.project = None
        self.src = None                                     # mastering seul : le morceau
        self.plan = None                                    # analyse du morceau entier pour le mastering
        self.n = 0
        self.seg = (0, 0)
        self.gen = 0                                        # numéro du dernier rendu demandé (réglage ou passage)
        self.pgen = 0                                       # numéro du dernier réglage (le morceau entier en dépend)
        self.done_gen = -1
        self.files_out = {}                                 # rendu prêt : {"orig": chemin, "moby": chemin}
        self.ref = None                                     # morceau de référence (comparaison à volume égal)
        self.detail = []
        self.ms = 0
        self.export = None                                  # {"state", "pct", "text", "paths"}
        self.peaks = []
        self.full = {}                                      # morceau entier rendu pour le dernier réglage : {"gen", "moby", "pct"}
        self.mixc = {}                                      # dernier mix du passage (si seul le mastering change)
        self.memo = {}                                      # dernier mastering avant le limiteur (si seuls volume / écrêtage changent)
        self.orig_full = None
        self.want = threading.Event()
        self.alive = True
        threading.Thread(target=self._run, daemon=True).start()

    # -- travail de fond : préparation, puis un rendu à chaque nouveau réglage (le dernier demandé gagne)
    def _say(self, p, t):
        self.pct, self.text = p, t

    def _run(self):
        try:
            self._prepare()
        except Exception as e:
            O.log_error(f"Studio : {e}")
            self.phase, self.error = "error", str(e) if isinstance(e, S.ToolError) else "Le Studio n'a pas pu préparer ces fichiers."
            return
        self.phase = "ready"
        self.want.set()
        while self.alive:
            self.want.wait(0.5)
            if not self.alive:
                break
            if not self.want.is_set():
                continue
            self.want.clear()
            # une erreur sur un rendu ne doit jamais bloquer le Studio : on la signale et on continue
            try:
                self._render()
                self.render_error = ""
                if not self.want.is_set() and self.done_gen == self.gen and self.full.get("gen") != self.pgen:
                    self._render_full()
            except Exception as e:
                O.log_error(f"Studio, rendu : {e!r}")
                self.render_error = "Ce réglage n'a pas pu être appliqué (il est noté dans le journal d'erreurs). Change-le ou annule-le avec Ctrl+Z."
                self.done_gen = self.gen
                self.phase = "ready"

    def _prepare(self):
        if self.kind == "mix":
            tracks = []
            for k, f in enumerate(self.files):
                self._say(2 + 20 * k / len(self.files), f"Lecture de {os.path.basename(f)}…")
                tracks.append({"name": os.path.basename(f), "path": f, "x": S.load(f, SR), "role": self.roles.get(f) or "inst",
                               "gain": 0.0, "pan": None})
            raw = np.zeros((max(len(t["x"]) for t in tracks), 2), dtype=np.float32)
            for t in tracks:
                raw[:len(t["x"])] += t["x"]
            # projet repris : prods découpées remplacées par leurs pistes (gardées sur le disque)
            for d in (self.project or {}).get("splits", []):
                t = next((t for t in tracks if t["name"] == d.get("name")), None)
                parts = [p for p in d.get("parts", []) if os.path.isfile(p.get("path", ""))]
                if t and parts:
                    i = tracks.index(t)
                    tracks[i:i + 1] = [{"name": p["name"], "path": p["path"], "x": S._fit(S.load(p["path"], SR), len(t["x"])),
                                        "role": p["role"], "gain": 0.0, "pan": None} for p in parts]
            self.raw = raw
            self.tracks = tracks
            self.prep = S.mix_prepare(tracks, SR, {**S.MIX_DEFAULTS, **self.P}, say=lambda p, t: self._say(22 + p * 0.45, t))
            self.n = self.prep["n"]
            ref = sum(q["x"] * 10 ** (S.ROLE_LU[q["role"]] / 20) for q in self.prep["tracks"] if not q.get("silent"))
        else:
            self._say(5, "Lecture du morceau…")
            self.src = S.load(self.files[0], SR)
            self.raw = self.src
            self.n = len(self.src)
            ref = self.src
        self._say(70, "Choix du passage à écouter…")
        self.peaks = _peaks(ref)
        self.seg = _loudest(ref, int(SEG * SR))
        self._say(75, "Analyse du morceau pour le mastering…")
        # le mastering d'un passage se règle sur le morceau entier : pour un mix, une première version rapide suffit
        # (pistes nettoyées à leur niveau de base) ; le vrai mix complet se calcule ensuite en fond
        self._plan(ref)

    def _plan(self, mixed=None):
        """Analyse du morceau entier (équilibre, dynamique) : le mastering d'un extrait se règle comme celui du morceau."""
        if mixed is None:
            mixed, _ = S.mix_render(self.prep, self._mixP(), say=lambda p, t: self._say(75 + p * 0.2, "Premier mix complet…"))
        self.plan = None
        self.plan_mixed = mixed

    def _mixP(self):
        return {k: v for k, v in self.P.items() if k in S.MIX_DEFAULTS or k in ("tracks", "regions")}

    def _mkw(self):
        P = self.P
        st = P["m_style"]
        return {"eq": float(P["m_eq"]), "dyn": float(P["m_dyn"]), "stereo": float(P["m_width"]), "ceil": float(P["m_ceil"]),
                "target": float(P["m_target"]), "power": "loud", "style": st if st != "auto" else "auto"}

    def _mextra(self, fast):
        P = self.P
        return {"clip": float(P["m_clip"]), "polish": float(P["m_polish"]), "warmth": float(P["m_warmth"]),
                "low": float(P["m_low"]), "high": float(P["m_high"]), "fast": fast}

    def _render(self):
        with self.lock:
            gen, P = self.gen, dict(self.P)
        t0 = time.time()
        a, b = self.seg
        self._say(0, "Rendu…")
        self.phase = "render"
        if self.kind == "mix":
            roles = P.get("roles") or {}
            moved = False
            for t in self.tracks:                                # rôle changé à la main : cette piste est refaite
                r = roles.get(t["name"])
                if r and r != t["role"] and r in S.ROLE_LU:
                    t["role"] = r
                    moved = True
            if moved or self.prep.get("key") != tuple(P.get(k, S.MIX_DEFAULTS[k]) for k in S.PREP_KEYS):
                self._say(5, "Préparation des pistes modifiées…")
                self.prep = S.mix_prepare(self.tracks, SR, {**S.MIX_DEFAULTS, **self._mixP()}, old=self.prep)
                self.mixc = {}
            mk = json.dumps(self._mixP(), sort_keys=True, default=str) + f"|{a}|{b}|{id(self.prep)}"
            if self.mixc.get("k") == mk:                         # seul le mastering a changé : le mix est déjà fait
                y = self.mixc["y"]
            else:
                y, detail = S.mix_render(self.prep, self._mixP(), a, b, say=lambda p, t: self._say(p * 0.6, t))
                self.detail = detail
                self.mixc = {"k": mk, "y": y}
        else:
            mk = f"{a}|{b}"
            y = self.src[a:b]
        orig = self.raw[a:b]
        if P["m_on"]:
            if self.plan is None:                            # analyse du mastering : sur le premier mix complet
                self._say(55, "Analyse du morceau entier…")
                _, info = S.master(self.plan_mixed, SR, None, **self._mkw(), extra={**self._mextra(True), "plan_only": True})
                self.plan = info["plan"]
            memo_key = mk + json.dumps([P[k] for k in ("m_style", "m_eq", "m_dyn", "m_width", "m_polish", "m_warmth", "m_low", "m_high")],
                                       default=str) + str(id(self.plan))
            y, info = S.master(y, SR, None, **self._mkw(), plan=self.plan,
                               extra={**self._mextra(True), "memo": self.memo, "memo_key": memo_key},
                               say=lambda p, t: self._say(60 + p * 0.35, t))
            self.minfo = info
        if gen != self.gen:                                  # un réglage plus récent attend : on ne publie pas celui-ci
            self.want.set()
            return
        po = os.path.join(self.dir, f"orig_{self.seg[0]}.wav")
        pm = os.path.join(self.dir, f"moby_{gen}.wav")
        if not os.path.exists(po):
            S.save(po, _at(orig, LISTEN), SR, S.ENC["wav16"][1])
        S.save(pm, _at(y, LISTEN), SR, S.ENC["wav16"][1])
        old = self.files_out.get("moby")
        self.files_out = {"orig": po, "moby": pm, **({"ref": self.ref["path"]} if self.ref else {})}
        self.done_gen, self.ms = gen, int((time.time() - t0) * 1000)
        self.phase = "ready"
        self._say(100, "")
        if old and old != pm:
            try:
                os.remove(old)
            except OSError:
                pass

    def _render_full(self):
        """Le morceau entier avec le dernier réglage, en fond : pour écouter n'importe où et naviguer. Abandonné dès qu'un
        réglage change (le passage en boucle reste prioritaire)."""
        with self.lock:
            gen, P = self.pgen, dict(self.P)
        self.full = {"gen": gen, "pct": 0, "moby": None}

        def say(p, t):
            # un réglage plus récent, ou un passage à recalculer : le morceau entier attend (il ne doit jamais ralentir l'écoute)
            if self.pgen != gen or not self.alive or self.want.is_set():
                raise _Stale()
            self.full["pct"] = round(p)
        try:
            if self.orig_full is None:
                po = os.path.join(self.dir, "orig_full.wav")
                S.save(po, _at(self.raw, LISTEN), SR, S.ENC["wav16"][1])
                self.orig_full = po
            if self.kind == "mix":
                y, _ = S.mix_render(self.prep, self._mixP(), say=lambda p, t: say(p * 0.55, t))
            else:
                y = self.src
            if P["m_on"]:
                y, _ = S.master(y, SR, None, **self._mkw(), extra=self._mextra(True), say=lambda p, t: say(55 + p * 0.43, t))
            say(99, "")
            pm = os.path.join(self.dir, f"full_{gen}.wav")
            S.save(pm, _at(y, LISTEN), SR, S.ENC["wav16"][1])
            self.full_peaks = _peaks(y, 4000)
            self.full = {"gen": gen, "pct": 100, "moby": pm}
            for f in os.listdir(self.dir):                       # anciens rendus complets
                if f.startswith("full_") and f != os.path.basename(pm):
                    try:
                        os.remove(os.path.join(self.dir, f))
                    except OSError:
                        pass
        except _Stale:
            self.want.set()

    def split(self, name):
        """Découpe une prod (une seule piste) en batterie, basse, guitare, piano, autres instruments et voix, qui deviennent des
        pistes du mix. Le découpage est gardé : rouvrir le même fichier ne le refait pas."""
        import ia as IA
        if self.kind != "mix" or (self.splitting or {}).get("state") == "running":
            return {"ok": False}
        if not IA.asset_ok("demucs6"):
            a = IA.ASSETS["demucs6"]
            return {"need": "demucs6", "label": a["label"], "size": a["size"]}
        t = next((t for t in self.tracks if t["name"] == name), None)
        if not t:
            return {"ok": False}
        self.splitting = {"state": "running", "pct": 0, "text": "Découpage de la prod…", "name": name}
        threading.Thread(target=self._split, args=(t,), daemon=True).start()
        return {"ok": True}

    def _split(self, t):
        import hashlib
        import ia as IA
        sp = self.splitting
        try:
            st = os.stat(t["path"])
            key = hashlib.sha1(f"{t['path']}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()[:16]
            d = os.path.join(O.DEP_DIR, "studio_decoupes", key)
            names = {"drums": "Batterie", "bass": "Basse", "other": "Autres instruments", "vocals": "Voix de la prod",
                     "guitar": "Guitare", "piano": "Piano"}
            roles = {"drums": "drums", "bass": "bass", "other": "inst", "vocals": "back", "guitar": "inst", "piano": "inst"}
            if len(self.tracks) == 1:           # un morceau fini découpé : sa voix est la voix principale
                names["vocals"], roles["vocals"] = "Voix", "lead"
            if not all(os.path.isfile(os.path.join(d, f"{k}.wav")) for k in names):
                os.makedirs(d, exist_ok=True)
                mix = S.load(t["path"], 44100).T
                stems = IA.stems6(mix, say=lambda p, txt: sp.update(pct=round(p * 0.9), text=txt))
                for k, y in stems.items():
                    S.save(os.path.join(d, f"{k}.wav"), y.T.astype(np.float32), 44100, S.ENC["wav24"][1])
            sp.update(pct=92, text="Préparation des nouvelles pistes…")
            base = os.path.splitext(t["name"])[0]
            new = []
            for k, label in names.items():
                p = os.path.join(d, f"{k}.wav")
                x = S.load(p, SR)
                x = S._fit(x, len(t["x"]))
                if S.loudness(x, SR)["I"] < -50:                 # rien dans cette famille (ex. pas de piano)
                    continue
                new.append({"name": f"{base} · {label}", "path": p, "x": x, "role": roles[k], "gain": 0.0, "pan": None})
            i = self.tracks.index(t)
            self.tracks[i:i + 1] = new
            self.splits.append({"name": t["name"], "parts": [{"name": q["name"], "path": q["path"], "role": q["role"]} for q in new]})
            self.prep = S.mix_prepare(self.tracks, SR, {**S.MIX_DEFAULTS, **self._mixP()}, old=self.prep)
            self.mixc = {}
            sp.update(state="done", pct=100, text=f"Prod découpée en {len(new)} pistes.")
            self.save_project()
            with self.lock:
                self.gen += 1
                self.pgen += 1
            self.want.set()
        except Exception as e:
            O.log_error(f"Studio, découpage : {e}")
            sp.update(state="error", text=str(e) if isinstance(e, S.ToolError) else "Le découpage a échoué.")

    def peaks_at(self, t0, t1, n):
        """Forme d'onde de chaque piste entre t0 et t1 (secondes), en n points : pour le zoom."""
        a, b = int(max(0, t0) * SR), int(min(self.n / SR, t1) * SR)
        n = int(max(50, min(4000, n)))
        if b - a < n:
            return []
        def pk(x):
            m = np.abs(x[a:b]).max(axis=1) if x.ndim == 2 else np.abs(x[a:b])
            k = len(m) // n
            return m[: k * n].reshape(n, k).max(axis=1)
        out = []
        if self.kind == "mix" and self.prep:
            for q in self.prep["tracks"]:
                if q.get("silent"):
                    out.append({"name": q["name"], "role": q["role"], "v": []})
                    continue
                v = pk(q["x"])
                top = float(np.percentile(np.abs(q["x"]).max(axis=1)[:: 64], 99.9)) + 1e-9
                out.append({"name": q["name"], "role": q["role"], "v": [round(float(min(1, x / top)), 3) for x in v]})
        else:
            v = pk(self.src)
            top = float(v.max()) + 1e-9
            out.append({"name": os.path.basename(self.files[0]), "role": "", "v": [round(float(x / top), 3) for x in v]})
        return out

    # -- appelés par l'interface
    def set(self, values):
        with self.lock:
            for k, v in (values or {}).items():
                if k in ("tracks", "roles") and isinstance(v, dict):
                    self.P[k] = v
                elif k == "regions" and isinstance(v, list):
                    self.P[k] = v[:40]
                elif k in self.P and not isinstance(self.P[k], (dict, list)):
                    self.P[k] = v if isinstance(self.P[k], str) or isinstance(v, str) else (bool(v) if isinstance(self.P[k], bool) else float(v))
            self.gen += 1
            self.pgen += 1
            self.save_project()
            if "m_style" in (values or {}):
                self.plan = None                                # l'équilibre visé change : on refait l'analyse
            self.want.set()
            return self.gen

    def save_project(self):
        """Tout est gardé à chaque réglage : rouvrir les mêmes fichiers reprend là où on s'était arrêté."""
        try:
            os.makedirs(PROJECTS, exist_ok=True)
            name = os.path.basename(os.path.dirname(self.files[0])) if len(self.files) > 1 else os.path.splitext(os.path.basename(self.files[0]))[0]
            json.dump({"name": name, "kind": self.kind, "files": self.files, "roles": self.roles, "values": self.P,
                       "splits": self.splits, "video": self.video, "saved": time.time()},
                      open(os.path.join(PROJECTS, self.pid + ".json"), "w", encoding="utf-8"), ensure_ascii=False)
        except Exception as e:
            O.log_error(f"Studio, projet : {e}")

    def seek(self, start_s):
        L = int(SEG * SR)
        a = int(max(0, min(self.n - L, float(start_s) * SR)))
        self.seg = (a, min(self.n, a + L))
        with self.lock:
            self.gen += 1
        self.want.set()

    def state(self):
        fl = self.full if self.full.get("gen") == self.pgen else {"pct": 0}
        files = dict(self.files_out)
        if fl.get("moby") and self.orig_full:
            files.update(full_orig=self.orig_full, full_moby=fl["moby"])
        return {"id": self.id, "kind": self.kind, "phase": self.phase, "pct": round(self.pct), "text": self.text, "error": self.error,
                "gen": self.gen, "done": self.done_gen, "files": files, "ms": self.ms, "values": self.P,
                "full": {"ready": bool(fl.get("moby")), "pct": fl.get("pct", 0)},
                "seg": [self.seg[0] / SR, self.seg[1] / SR], "dur": self.n / SR, "peaks": self.peaks,
                "detail": self.detail[:60], "export": self.export,
                "tracks": [{"name": t["name"], "role": t["role"]} for t in self.tracks] if self.kind == "mix" else [],
                "fx_kinds": S.FX_KINDS, "roles": S.ROLES, "split": self.splitting,
                "tonality": (f"{S.NOTE_NAMES[self.prep['tonality'][0]]} {'majeur' if self.prep['tonality'][1] else 'mineur'}"
                             if self.prep and self.prep.get("tonality") else ""), "resumed": bool(self.project), "auto": self.auto,
                "video": os.path.basename(self.video) if self.video else "",
                "render_error": self.render_error,
                "alerts": [list(a) for a in (self.prep or {}).get("alerts", [])] if self.prep else [],
                "ref": {"name": self.ref["name"], "db": self.ref["db"]} if self.ref else None}

    def set_reference(self, path):
        """Un morceau de référence, ramené au même volume que ton rendu : la comparaison est honnête (le plus fort semble
        toujours meilleur). On garde ses 30 secondes les plus fortes, en général le refrain."""
        x = S.load(path, SR)
        w = min(len(x), 30 * SR)
        a = 0
        if len(x) > w:
            hop = SR // 2
            lv = 10 ** (S._level(x, hop) / 10)
            k = max(1, w // hop)
            a = int(np.argmax(np.convolve(lv, np.ones(k), "valid"))) * hop
        seg = x[a:a + w].astype(np.float32)
        target = -14.0
        mob = self.files_out.get("moby")
        if mob and os.path.isfile(mob):
            t = S.loudness(S.load(mob, SR), SR)["I"]
            if np.isfinite(t) and t > -40:
                target = t
        lu = S.loudness(seg, SR)["I"]
        g = (target - lu) if np.isfinite(lu) else 0.0
        seg = seg * 10 ** (g / 20)
        pk = float(np.abs(seg).max())
        if pk > 0.99:
            seg = np.tanh(seg / pk * 1.2) / np.tanh(1.2) * 0.99      # rare : la référence était plus douce, on évite la saturation
        out = os.path.join(self.dir, f"reference_{int(time.time())}.wav")
        S.save(out, seg, SR, S.ENC["wav24"][1])
        self.ref = {"name": os.path.basename(path), "db": round(float(g), 1), "path": out}
        self.files_out = dict(self.files_out, ref=out)
        return self.ref

    def start_export(self, extras=None):
        if self.export and self.export.get("state") == "running":
            return
        self.export = {"state": "running", "pct": 0, "text": "Mix du morceau entier…", "paths": []}
        ok = {"stream", "instru", "acap", "tv", "stems"}
        threading.Thread(target=self._export, args=(json.loads(json.dumps(self.P)), [x for x in (extras or []) if x in ok]), daemon=True).start()

    def _export(self, P, extras):
        """Le morceau entier, exactement avec les réglages du moment, plus les versions demandées."""
        e = self.export
        try:
            src = self.files[0]
            d = os.path.dirname(src)
            base = os.path.basename(d) if len(self.files) > 1 else os.path.splitext(os.path.basename(src))[0]
            if self.video:                                   # sound design : à côté de la vidéo, à son nom
                d = os.path.dirname(self.video)
                base = os.path.splitext(os.path.basename(self.video))[0] + " - sound design"
            jobs = [("", None, P["m_on"], None)]
            if "stream" in extras and P["m_on"]:
                jobs.append((" - streaming (-14)", None, True, -14.0))
            if self.kind == "mix":
                voices = {q["name"] for q in self.prep["tracks"] if q["role"] in ("lead", "back")}
                lead = {q["name"] for q in self.prep["tracks"] if q["role"] == "lead"}
                names = [q["name"] for q in self.prep["tracks"]]
                if "instru" in extras and voices:
                    jobs.append((" - instrumentale", {n: {"mute": True} for n in voices}, P["m_on"], None))
                if "tv" in extras and lead:
                    jobs.append((" - TV (sans voix principale)", {n: {"mute": True} for n in lead}, P["m_on"], None))
                if "acap" in extras and voices:
                    jobs.append((" - a cappella", {n: {"solo": True} for n in voices}, False, None))
                if "stems" in extras:
                    fam = {"voix": ("lead", "back"), "batterie": ("drums",), "basse": ("bass",), "instruments": ("inst", "beat", "fx")}
                    for label, roles in fam.items():
                        sel = [q["name"] for q in self.prep["tracks"] if q["role"] in roles]
                        if sel and len(sel) < len(names):
                            jobs.append((f" - piste {label}", {n: {"solo": True} for n in sel}, False, None))
            mixed_cache = None
            for k, (suffix, tracks, master, target) in enumerate(jobs):
                part = lambda p, t, k=k: e.update(pct=round((k + p / 100) / len(jobs) * 100), text=t)
                if self.kind == "mix":
                    if tracks is None and mixed_cache is not None:
                        y = mixed_cache
                    else:
                        MP = {kk: v for kk, v in P.items() if kk in S.MIX_DEFAULTS or kk in ("regions",)}
                        TR = json.loads(json.dumps(P.get("tracks") or {}))
                        for n, v in (tracks or {}).items():
                            TR.setdefault(n, {}).update(v)
                        MP["tracks"] = TR
                        y, _ = S.mix_render(self.prep, MP, say=lambda p, t: part(p * 0.5, "Mix" + (suffix or " du morceau entier") + "…"))
                        if tracks is None:
                            mixed_cache = y
                    if k == 0:
                        pm = _free(os.path.join(d, f"{base} - mix Studio.wav"))
                        S.save(pm, y, SR, S.ENC["wav24"][1])
                        e["paths"].append(pm)
                else:
                    y = self.src
                if master:
                    z, info = S.master(y, SR, None, eq=float(P["m_eq"]), dyn=float(P["m_dyn"]), stereo=float(P["m_width"]),
                                       ceil=float(P["m_ceil"]), target=float(target if target is not None else P["m_target"]), power="loud",
                                       style=P["m_style"],
                                       extra={"clip": float(P["m_clip"]), "polish": float(P["m_polish"]), "warmth": float(P["m_warmth"]),
                                              "low": float(P["m_low"]), "high": float(P["m_high"])},
                                       say=lambda p, t: part(50 + p * 0.48, "Master" + suffix + "…"))
                    pz = _free(os.path.join(d, f"{base} - master Studio{suffix}.wav"))
                    S.save(pz, z, SR, S.ENC["wav24"][1])
                    e["paths"].append(pz)
                    if k == 0 and self.video:
                        part(99, "Son posé sur la vidéo…")
                        pv = _free(os.path.join(d, f"{base} Studio.mp4"))
                        SD_mux(self.video, pz, pv)
                        e["paths"].append(pv)
                    if k == 0:
                        e["master"] = {"lufs": round(info["out"]["I"], 1), "tp": round(float(info.get("codec_tp") or 0), 1)}
                elif k == 0 and self.video and self.kind == "mix":
                    pv = _free(os.path.join(d, f"{base} Studio.mp4"))
                    SD_mux(self.video, pm, pv)
                    e["paths"].append(pv)
                elif k > 0:
                    pz = _free(os.path.join(d, f"{base}{suffix}.wav"))
                    S.save(pz, y, SR, S.ENC["wav24"][1])
                    e["paths"].append(pz)
            e.update(state="done", pct=100, text="Terminé.")
        except Exception as ex:
            O.log_error(f"Studio, export : {ex}")
            e.update(state="error", text=str(ex) if isinstance(ex, S.ToolError) else "L'export a échoué.")

    def close(self):
        self.alive = False
        self.want.set()
        shutil.rmtree(self.dir, ignore_errors=True)


def SD_mux(video, wav, out):
    import sounddesign
    sounddesign._mux(video, wav, out)


def _at(x, lufs):
    g = 10 ** ((lufs - S.loudness(x, SR)["I"]) / 20)
    return np.clip(x * g, -1, 1).astype(np.float32)


def _free(p):
    k, (b, e) = 2, os.path.splitext(p)
    while os.path.exists(p):
        p = f"{b} ({k}){e}"
        k += 1
    return p


def _peaks(x, n=600):
    m = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    k = max(1, len(m) // n)
    v = m[: len(m) // k * k].reshape(-1, k).max(axis=1)
    v = v / max(1e-9, float(v.max()))
    return [round(float(q), 3) for q in v]


def _loudest(x, L):
    """Le passage le plus fort et le plus plein (souvent le refrain) : c'est là qu'un mix se juge."""
    if len(x) <= L:
        return (0, len(x))
    m = (x[:, 0] ** 2 + x[:, 1] ** 2) if x.ndim == 2 else x ** 2
    hop = SR // 2
    e = np.add.reduceat(m, np.arange(0, len(m), hop))
    w = max(1, L // hop)
    c = np.convolve(e, np.ones(w), "valid")
    i = int(np.argmax(c)) * hop
    return (i, i + L)


# --------------------------------------------------------------------------
# Registre des sessions (une à la fois : le Studio garde beaucoup de son en mémoire)
# --------------------------------------------------------------------------
SESSIONS = {}


def recent_projects(limit=12):
    out = []
    if os.path.isdir(PROJECTS):
        for f in os.listdir(PROJECTS):
            try:
                d = json.load(open(os.path.join(PROJECTS, f), encoding="utf-8"))
                if all(os.path.isfile(p) for p in d.get("files", [])):
                    out.append({"id": f[:-5], "name": d.get("name", ""), "files": d["files"], "roles": d.get("roles", {}),
                                "saved": d.get("saved", 0), "n": len(d["files"]),
                                "video": d.get("video") if os.path.isfile(d.get("video") or "") else None})
            except Exception:
                pass
    return sorted(out, key=lambda p: -p["saved"])[:limit]


def forget_project(pid):
    """Oublie un projet : ses réglages, ses zones et ses découpes (les fichiers ne sont pas touchés)."""
    p = os.path.join(PROJECTS, re.sub(r"[^0-9a-f]", "", str(pid))[:40] + ".json")
    try:
        os.remove(p)
        return True
    except OSError:
        return False


def open_session(files, roles=None, video=None, mode=""):
    for s in list(SESSIONS.values()):
        s.close()
    SESSIONS.clear()
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK, exist_ok=True)
    roles = roles or S.mix_inspect_roles(files)
    kind = "master" if len(files) == 1 and roles.get(files[0]) not in ("lead", "back") and mode != "mix" else "mix"
    s = Session(kind, files, roles, video)
    SESSIONS[s.id] = s
    return s


def get(sid):
    return SESSIONS.get(sid)


def close_all():
    for s in list(SESSIONS.values()):
        s.close()
    SESSIONS.clear()


# --------------------------------------------------------------------------
# Préréglages : enregistrés, exportés, importés
# --------------------------------------------------------------------------
def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "reglage"


def presets():
    out = []
    if os.path.isdir(PRESETS):
        for f in sorted(os.listdir(PRESETS)):
            if f.endswith(".json"):
                try:
                    d = json.load(open(os.path.join(PRESETS, f), encoding="utf-8"))
                    out.append({"id": f[:-5], "name": d.get("name", f[:-5]), "values": d.get("values", {})})
                except Exception:
                    pass
    return out


def preset_save(name, values):
    name = " ".join(str(name or "").split())[:60] or "Mon réglage"
    os.makedirs(PRESETS, exist_ok=True)
    keep = {k: v for k, v in (values or {}).items() if k in S.MIX_DEFAULTS or k in MASTER_DEFAULTS}
    pid = _slug(name)
    json.dump({"name": name, "values": keep, "app": "Moby Studio"}, open(os.path.join(PRESETS, pid + ".json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return pid


def preset_delete(pid):
    p = os.path.join(PRESETS, _slug(pid) + ".json")
    if os.path.isfile(p):
        os.remove(p)


def preset_export(pid, path):
    shutil.copyfile(os.path.join(PRESETS, _slug(pid) + ".json"), path)


def preset_import(path):
    d = json.load(open(path, encoding="utf-8"))
    if not isinstance(d, dict) or not isinstance(d.get("values"), dict):
        raise S.ToolError("Ce fichier n'est pas un réglage du Studio.")
    return preset_save(d.get("name") or os.path.splitext(os.path.basename(path))[0], d["values"])
