<p align="center">
  <img src="moby.png" width="96" alt="Moby">
</p>

<h1 align="center">Moby</h1>

<p align="center"><b>Ta boîte à outils, sur ton ordinateur.</b><br>
Télécharger, convertir, améliorer avec l'IA : près de 50 outils dans une seule appli, sans compte, sans abonnement, sans envoyer tes fichiers sur Internet.</p>

<p align="center">
  <a href="https://github.com/Mathis-pin/Moby/releases/latest"><b>⬇ Télécharger pour Windows ou Mac</b></a>
</p>

![Accueil de Moby](docs/accueil.png)

## Ce que fait Moby

| | |
|---|---|
| **Télécharger** | YouTube, Instagram, TikTok, X, Vimeo, SoundCloud… en qualité maximale (vidéo, audio, films), recherche de vidéos et de chaînes, historique. |
| **Convertir** | Vidéo, audio, image et PDF (MP4, MOV ProRes, MKV, WebM, GIF, MP3, WAV, FLAC, JPG, PNG, WebP, ICO…), documents Word, Excel, PowerPoint et OpenDocument (avec LibreOffice, installé dans Moby), sous-titres, polices, modèles 3D, image → SVG pour la découpe. |
| **Vidéo** | Upscaling IA jusqu'en 4K (Real-ESRGAN, SeedVR2) avec aperçu avant/après, couper et assembler, compresser à une taille précise, sous-titres (intégrés ou incrustés), transcription automatique avec éditeur (Windows et Mac), traduction des sous-titres dans 18 langues sans Internet, recadrage vertical qui suit le visage, 60 images/s, stabilisation, enregistrement de l'écran. |
| **Audio** | Séparer la voix et la musique, débruiter, normaliser le volume (YouTube, podcast, télé), couper les silences, BPM et tonalité, tags et pochette. |
| **Image** | Détourage au cheveu près, photo produit, gomme magique, agrandissement IA, restauration des visages flous ou anciens, compression, traitement par lots avec filigrane, texte d'une image (OCR), suppression des infos cachées (GPS). |
| **Documents et PDF** | Fusionner, diviser, garder ou tourner des pages, compresser, protéger par mot de passe, lire un scan, PDF vers Word, Word / Excel / PowerPoint vers PDF. |
| **Fichiers** | Archives ZIP et 7z avec mot de passe, polices, doublons, renommage en lot, rangement automatique d'un dossier, empreintes SHA-256. |
| **3D** | Convertir (STL, 3MF, OBJ, PLY, GLB), réparer, simplifier, mesurer (dimensions, poids, longueur de filament). |
| **Utilitaires** | Recettes (plusieurs outils enchaînés en un clic, par exemple débruiter → couper les silences → normaliser), QR codes, capture d'écran avec floutage automatique des infos sensibles, pipette (HEX, RGB, HSL, CMJN), dossiers surveillés, veille ou arrêt du PC à la fin des tâches. |

## Des tâches qu'on garde en main

Chaque tâche affiche son temps restant. On peut la mettre en pause, la reprendre plus tard (même un autre jour) ou l'annuler. Une petite icône montre en direct ce qu'elle consomme : processeur, mémoire, disque, carte graphique.

![Tâches et ressources en temps réel](docs/taches.png)

## Voir le résultat tout de suite

Pour les images, un curseur avant / après montre le résultat sans ouvrir le fichier.

![Détourage avec comparaison avant / après](docs/detourage.png)

| Thème sombre | Outils par famille |
|---|---|
| ![Thème sombre](docs/accueil-sombre.png) | ![Outils d'image](docs/image.png) |

![Sous-titres incrustés, thème sombre](docs/sous-titres-sombre.png)

## Installer

1. Va dans [Releases](https://github.com/Mathis-pin/Moby/releases/latest).
2. **Windows** : télécharge **`Moby-Setup.exe`** et lance-le. L'installateur te demande où installer Moby (par défaut dans les Programmes), pour tous les utilisateurs ou seulement pour toi, puis crée les raccourcis sur le Bureau et dans le menu Démarrer. Relancer l'installateur met à jour Moby au même endroit : il n'est jamais installé en double.
   **Mac (puce Apple)** : télécharge `Moby-mac.zip`, décompresse, glisse `Moby.app` dans Applications. Au premier lancement : clic droit → Ouvrir (l'appli n'est pas signée par Apple).
3. Au premier lancement, Moby installe FFmpeg et yt-dlp (une minute environ).

> **Message « Windows a protégé votre ordinateur » ?** Moby n'est pas encore signé numériquement (une signature coûte de 120 à 300 € par an). Clique sur **Informations complémentaires**, puis sur **Exécuter quand même**. Ce message disparaît avec une signature ou quand assez de personnes ont téléchargé l'appli.

`Moby-windows.exe` existe aussi en version portable (un seul fichier, sans installation). Si Moby est déjà installé, il ouvre simplement la version installée.

**Léger** : l'appli fait environ 125 Mo. Les modèles d'IA (de 1 Mo à 3 Go) ne sont pas inclus : ils s'installent en un clic depuis la Bibliothèque, seulement pour les outils dont tu te sers. Réglages, outils et modèles sont rangés au même endroit (`%LOCALAPPDATA%\Moby` sous Windows), quel que soit l'emplacement de l'appli.

**Toujours à jour** : Moby vérifie à chaque démarrage, puis toutes les 3 heures, s'il existe une nouvelle version, et se met à jour en un clic (le fichier est vérifié par son empreinte SHA-256 avant d'être installé).

## Confidentialité et sécurité

- Tout se passe sur ton ordinateur : tes fichiers ne sont envoyés nulle part.
- L'interface est une page chargée en mémoire, sans accès à Internet (politique de sécurité stricte). Elle ne peut appeler que les fonctions listées dans `moby.py`, qui vérifient tout ce qu'elles reçoivent.
- Moby ne modifie et ne supprime jamais tes originaux : chaque résultat est un nouveau fichier.

## Développement

```
python -m pip install -r requirements.txt
python moby.py
```

| Fichier | Rôle |
|---|---|
| `moby.py` | cœur de l'appli, tâches, pont sécurisé vers l'interface |
| `outils.py` | téléchargement, conversion, upscaling, mises à jour de yt-dlp et FFmpeg |
| `tools.py` | outils sans IA (vidéo, audio, image, PDF, fichiers, 3D, QR) |
| `ia.py` | outils d'IA et gestion des modèles |
| `petits.py` | OCR, capture, pipette, enregistrement, dossiers surveillés |
| `ui/` | interface (HTML, CSS, JavaScript) |

Publier une version : changer `APP_VERSION` dans `outils.py`, puis pousser un tag `vX.Y.Z`. GitHub compile Windows et Mac, et publie la release avec les empreintes.

---

Police Inter (SIL Open Font License). Moteurs et modèles tiers : FFmpeg, yt-dlp, Real-ESRGAN, SeedVR2, whisper.cpp, BiRefNet, LaMa, MDX-Net, RNNoise, RIFE, YuNet, GFPGAN, NLLB-200 (usage non commercial), LibreOffice — chacun sous sa propre licence.
