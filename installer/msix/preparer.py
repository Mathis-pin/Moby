"""Prépare le dossier du paquet Microsoft Store (MSIX) de Moby.

    python installer/msix/preparer.py <dossier Moby compilé (onedir)> <dossier de sortie> <version>

Copie l'appli compilée dans <sortie>/Moby, écrit AppxManifest.xml avec la version au format Store
(a.b.c.0) et fabrique toutes les icônes demandées par Windows à partir de moby.png.
"""
import os
import re
import shutil
import sys

from PIL import Image

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(os.path.dirname(ICI))


def carre(logo, taille, marge):
    """Logo centré dans un carré transparent, avec une marge (fraction du côté)."""
    fond = Image.new("RGBA", (taille, taille), (0, 0, 0, 0))
    cote = max(1, round(taille * (1 - 2 * marge)))
    l = logo.resize((cote, cote), Image.LANCZOS)
    fond.alpha_composite(l, ((taille - cote) // 2, (taille - cote) // 2))
    return fond


def large(logo, w, h, marge):
    fond = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    cote = max(1, round(h * (1 - 2 * marge)))
    l = logo.resize((cote, cote), Image.LANCZOS)
    fond.alpha_composite(l, ((w - cote) // 2, (h - cote) // 2))
    return fond


def icones(dossier):
    logo = Image.open(os.path.join(RACINE, "moby.png")).convert("RGBA")
    bbox = logo.getbbox()
    if bbox:                                   # on enlève le vide autour du logo d'origine
        logo = logo.crop(bbox)
        c = max(logo.size)
        sq = Image.new("RGBA", (c, c), (0, 0, 0, 0))
        sq.alpha_composite(logo, ((c - logo.width) // 2, (c - logo.height) // 2))
        logo = sq
    os.makedirs(dossier, exist_ok=True)
    fichiers = {}
    for echelle in (100, 125, 150, 200, 400):
        k = echelle / 100
        fichiers[f"Square44x44Logo.scale-{echelle}.png"] = carre(logo, round(44 * k), 0.06)
        fichiers[f"Square150x150Logo.scale-{echelle}.png"] = carre(logo, round(150 * k), 0.18)
        fichiers[f"Wide310x150Logo.scale-{echelle}.png"] = large(logo, round(310 * k), round(150 * k), 0.18)
        fichiers[f"StoreLogo.scale-{echelle}.png"] = carre(logo, round(50 * k), 0.04)
    for t in (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 256):
        img = carre(logo, t, 0.02)
        fichiers[f"Square44x44Logo.targetsize-{t}.png"] = img
        fichiers[f"Square44x44Logo.targetsize-{t}_altform-unplated.png"] = img
        fichiers[f"Square44x44Logo.targetsize-{t}_altform-lightunplated.png"] = img
    for nom, img in fichiers.items():
        img.save(os.path.join(dossier, nom))
    return len(fichiers)


def main():
    source, sortie, version = sys.argv[1], sys.argv[2], sys.argv[3]
    nums = [int(x) for x in re.findall(r"\d+", version)][:3]
    nums += [0] * (3 - len(nums))
    v = ".".join(str(n) for n in nums) + ".0"     # le Store impose 4 nombres, le dernier à 0
    if not os.path.isfile(os.path.join(source, "Moby.exe")):
        sys.exit(f"Moby.exe introuvable dans {source}")
    shutil.rmtree(sortie, ignore_errors=True)
    shutil.copytree(source, os.path.join(sortie, "Moby"))
    n = icones(os.path.join(sortie, "Assets"))
    with open(os.path.join(ICI, "AppxManifest.xml"), encoding="utf-8") as f:
        man = f.read().replace("{VERSION}", v)
    with open(os.path.join(sortie, "AppxManifest.xml"), "w", encoding="utf-8") as f:
        f.write(man)
    print(f"Paquet prêt dans {sortie} : version {v}, {n} icônes")


if __name__ == "__main__":
    main()
