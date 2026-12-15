# Moby

Ta boîte à outils, sur ton ordinateur : télécharger, convertir, améliorer.

- **Télécharger** : YouTube, Instagram, TikTok, X, Vimeo, SoundCloud… en qualité maximale (vidéo, audio, films), recherche de vidéos et de chaînes, historique.
- **Convertir** : vidéo, audio, image et PDF (MP4, MOV ProRes, MKV, WebM, GIF, MP3, WAV, FLAC, JPG, PNG, WebP, ICO, PDF…).
- **Upscaling IA** : Real-ESRGAN (Nomos, UltraSharp…) et SeedVR2, avec aperçu avant/après et finition en direct.
- **Tâches** : temps restant, pause, reprise plus tard (même un autre jour), ressources utilisées en temps réel.
- **Bibliothèque** : les moteurs et modèles d'IA s'installent à la demande, l'appli reste légère.

D'autres outils arrivent version après version (sous-titres, transcription, PDF, archives, détourage…).

## Installer

Va dans l'onglet [Releases](https://github.com/Mathis-pin/Moby/releases/latest) :

- **Windows** : `Moby-windows.exe`, à placer dans le dossier de ton choix (ses données vont dans un dossier `Dependances` à côté).
- **Mac (puce Apple)** : `Moby-mac.zip`, décompresse et glisse `Moby.app` dans Applications. Au premier lancement : clic droit → Ouvrir (l'appli n'est pas signée par Apple).

Moby vérifie à chaque démarrage, puis toutes les 3 heures, s'il existe une nouvelle version, et se met à jour en un clic (avec vérification de l'empreinte SHA-256 du fichier).

## Sécurité

L'interface est une page HTML chargée en mémoire, sans serveur et sans accès réseau (Content-Security-Policy stricte). Elle n'appelle que les fonctions listées dans `moby.py` (`API`), qui vérifient tout ce qu'elles reçoivent.

## Développement

```
python -m pip install -r requirements.txt
python moby.py
```

`outils.py` contient le moteur (téléchargement, conversion, upscaling, mises à jour de yt-dlp et FFmpeg), `moby.py` le cœur de l'appli et le pont vers l'interface (`ui/`).
Publier une version : changer `APP_VERSION` dans `outils.py`, puis créer un tag `vX.Y.Z` : GitHub compile Windows et Mac et publie la release.

Police Inter (SIL Open Font License).
