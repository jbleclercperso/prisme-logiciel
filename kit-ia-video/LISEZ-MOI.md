# Kit IA vidéo — face swap et animation de photos sur le nouveau PC

Préparé le 29/11/2026. Tout tourne en local dans **ComfyUI**, gratuit, sans abonnement.

## Ce qu'il faut savoir avant

**La carte graphique.** Une GeForce RTX 5070 Ti a **16 Go** de mémoire vidéo (ni 24, ni 12 ; la 5070 simple
en a 12). Tout ce kit est choisi pour 16 Go de mémoire vidéo et 32 Go de RAM. Si la carte est finalement une
5070 à 12 Go, tout fonctionne encore en prenant les variantes « plus légères » de la liste.

**Le lien Reddit.** Je n'ai pas pu le lire : Reddit refuse les lectures automatiques, et aucun de tes
appareils n'était relié à la session. Ce kit repose donc sur les sources officielles (documentation ComfyUI,
dépôts des modèles), pas sur ce fil. Si tu me colles le texte du fil et le lien du flux de travail qu'il
recommande, je l'ajoute au kit.

## Les trois usages et l'outil retenu pour chacun

| Tu veux… | Outil | Pourquoi |
|---|---|---|
| Changer un visage sur une **photo** | **ReActor** (dans ComfyUI) | Rapide (quelques secondes), fiable, peu gourmand |
| Changer un visage ou un personnage dans une **vidéo** | **Wan 2.2 Animate** | Remplace la personne en gardant mouvements, expressions et lumière ; bien plus stable que le visage collé image par image |
| Changer un visage dans une vidéo, **vite** | **ReActor** image par image | Plus rapide, mais peut scintiller ; bien pour un premier jet |
| **Animer une photo** (photo → vidéo) | **Wan 2.2 image-vers-vidéo 14B**, avec l'accélérateur 4 étapes | La meilleure qualité en local sur 16 Go ; l'accélérateur divise le temps de calcul par 5 à 8 |

En réserve dans le profil « complet » : Wan 2.2 5B (animation plus rapide et plus légère) et les LoRA
**BFS** (échange de tête complet sur photo, plus fin que ReActor mais demande le gros modèle Qwen Image 2.1).

Ordre de grandeur à attendre sur 16 Go, à vérifier sur ta machine : une vidéo de 5 secondes en 480p avec
l'accélérateur prend quelques minutes ; en 720p, nettement plus. Commence toujours petit (480p, 3 secondes).

## Ce qu'il y a dans ce dossier

- `modeles.csv` : la liste des fichiers à télécharger, avec leur taille et leur rôle. Les 25 liens ont été
  vérifiés un par un le 29/11/2026 (ils répondent, tailles conformes).
- `1-telecharger-modeles.ps1` : télécharge tout vers le NAS ou un disque, rangé comme ComfyUI l'attend.
  Profil **essentiel** : 46 Go. Profil **complet** : 91 Go.
- `2-installer-extensions.ps1` : sur le nouveau PC, installe les extensions et relie ComfyUI au dossier de
  modèles.

## Marche à suivre

### Maintenant, sur le PC actuel (pour remplir le NAS)

1. Clic droit sur `1-telecharger-modeles.ps1` → « Exécuter avec PowerShell ».
2. Indique le dossier du NAS, par exemple `\\NOM-DU-NAS\home\IA-Video`.
3. Laisse tourner (46 Go). Si ça coupe, relance : il reprend où il en était.

Pour tout prendre : `powershell -ExecutionPolicy Bypass -File 1-telecharger-modeles.ps1 -Profil complet`

### Le jour où le nouveau PC arrive

1. Mettre à jour le pilote NVIDIA.
2. Installer **ComfyUI** : sur https://github.com/Comfy-Org/ComfyUI/releases , prendre le paquet Windows
   « portable » pour carte NVIDIA et le décompresser, par exemple dans `C:\ComfyUI`. (Version en cours au
   29/11/2026 : v0.46.0.)
3. Installer Git : `winget install Git.Git`.
4. Lancer `2-installer-extensions.ps1`, lui donner le dossier `ComfyUI` et le dossier `models` du kit.
   Conseil : copie d'abord `IA-Video\models` du NAS vers un **SSD du PC**. Charger 10 Go depuis le réseau à
   chaque génération serait très lent.
5. Lancer ComfyUI. Dans le menu des modèles de flux (Templates) : **Wan 2.2 14B Image to Video** pour animer
   une photo, **Wan 2.2 Animate** pour remplacer une personne dans une vidéo. S'il manque une extension, le
   bouton « Install missing custom nodes » du gestionnaire l'installe.
6. Dans ces flux, remplacer le chargeur de modèle par « Unet Loader (GGUF) » et choisir les fichiers `.gguf`
   du kit : ce sont des versions compactes qui tiennent dans 16 Go.
7. Pour ReActor : lancer une fois `custom_nodes\ComfyUI-ReActor\install.bat`, puis utiliser le nœud
   « ReActor Fast Face Swap » (photo source du visage + image ou vidéo cible).

## Ce que je peux faire à ta place, et ce qui reste à toi

- **Installation et réglages** : si le nouveau PC est relié à une session (ou via Jarvis), je peux installer
  ComfyUI, les extensions, régler les flux et corriger les erreurs moi-même.
- **Utilisation au quotidien** : ComfyUI se pilote par programme. Je peux ajouter à Jarvis une capacité du
  genre « Jarvis, anime cette photo » ou « mets ce visage sur cette vidéo » : elle lance le bon flux et
  t'affiche le résultat, sans que tu ouvres ComfyUI.
- **Ce qui reste à toi** : choisir les photos et vidéos, juger le résultat, redemander une variante.

## Ce qui n'a pas pu être vérifié d'ici

- Les deux scripts PowerShell n'ont jamais été exécutés sur un Windows.
- Les adresses de deux extensions (lecture des `.gguf`, outils vidéo) viennent de mes connaissances, sans
  contrôle en ligne ; les autres sont citées par la documentation officielle.
- Aucun modèle n'a été lancé : les temps et la tenue en mémoire sont des estimations.

## Sources

- Documentation ComfyUI, Wan 2.2 Animate : https://docs.comfy.org/tutorials/video/wan/wan2-2-animate
- Modèles Wan 2.2 officiels pour ComfyUI : https://huggingface.co/Comfy-Org/Wan-2.2
- Versions compactes GGUF : https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF et
  https://huggingface.co/QuantStack/Wan2.2-Animate-14B-GGUF
- ReActor : https://github.com/Gourieff/ComfyUI-ReActor et https://huggingface.co/datasets/Gourieff/ReActor
- BFS (échange de tête) : https://huggingface.co/Alissonerdx/BFS-Best-Face-Swap
