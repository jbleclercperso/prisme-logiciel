# Kit IA vidéo — face swap et animation de photos sur le nouveau PC

Préparé le 29/11/2026. Tout tourne en local dans **ComfyUI**, gratuit, sans abonnement.

> À lire aussi : **`TOUR-D-HORIZON.md`**, le point sur ce qui se fait de mieux fin novembre 2026
> (MiniMax H3, WanGP, LTX-2.5, réglages de vitesse, finition). Il nuance plusieurs conseils de ce guide.

## Ce qu'il faut savoir avant

**La carte graphique.** JB annonce une RTX 5070 Ti à **12 Go** de mémoire vidéo : c'est la version pour PC
portable (la version pour PC de bureau en a 16). Le kit prévoit les deux : profil **`essentiel12`** pour
12 Go, profil **`essentiel`** pour 16 Go. Les deux contiennent les mêmes outils ; seul change le niveau de
compression des trois gros modèles vidéo. À confirmer sur la machine avant de télécharger, sinon prendre
`essentiel12`, qui marche dans les deux cas.

**Le conseil Reddit** (flux MiniMax H3 + SAM3) : analysé plus bas, dans « Le flux recommandé sur Reddit ».
Il est joint dans `workflows/` et ses modèles sont dans le profil `h3`.

## Les trois usages et l'outil retenu pour chacun

| Tu veux… | Outil | Pourquoi |
|---|---|---|
| Changer un visage sur une **photo** | **ReActor** (dans ComfyUI) | Rapide (quelques secondes), fiable, peu gourmand |
| Changer un visage ou un personnage dans une **vidéo** | **Wan 2.2 Animate** | Remplace la personne en gardant mouvements, expressions et lumière ; bien plus stable que le visage collé image par image |
| Changer un visage dans une vidéo, **vite** | **ReActor** image par image | Plus rapide, mais peut scintiller ; bien pour un premier jet |
| Changer un visage, **le plus simplement possible** | **FaceFusion** (logiciel à part) | Une seule fenêtre, pas de nœuds ; voir plus bas |
| **Animer une photo** (photo → vidéo) | **Wan 2.2 image-vers-vidéo 14B**, avec l'accélérateur 4 étapes | La meilleure qualité en local sur 16 Go ; l'accélérateur divise le temps de calcul par 5 à 8 |

### L'alternative sans ComfyUI : FaceFusion

FaceFusion est un logiciel à part, entièrement dédié au face swap sur photo et sur vidéo : une seule fenêtre,
on choisit le visage source, la cible, on lance. Pas de schéma de nœuds à comprendre. C'est le chemin le plus
simple pour débuter, et il est assez léger pour tourner déjà sur le PC actuel (4 Go de mémoire vidéo), plus
lentement.

- Ce qu'il fait bien : face swap photo et vidéo rapide, synchronisation des lèvres, amélioration du visage.
- Ce qu'il ne fait pas : animer une photo, ni remplacer un personnage entier. Pour ça, il faut ComfyUI et Wan.
- Il travaille image par image, comme ReActor : rendu très correct, mais moins stable que Wan Animate ou le
  flux H3 sur les mouvements rapides et les profils.
- Installation : le dépôt https://github.com/facefusion/facefusion prévient que l'installation manuelle
  « demande des compétences techniques et n'est pas recommandée aux débutants » et renvoie vers un
  installateur Windows (http://windows-installer.facefusion.io). Une fois installé, il se lance avec
  `python facefusion.py run`. Je n'ai pas pu lire la documentation d'installation d'ici (site bloqué par le
  réseau de la session) : les commandes exactes, le prix éventuel de l'installateur et la liste des modèles
  ne sont donc pas vérifiés, et rien n'est prévu pour lui dans les scripts du kit.

Mon conseil : FaceFusion pour les échanges de visage simples et rapides, ComfyUI pour tout le reste.

En réserve dans le profil « complet » : Wan 2.2 5B (animation plus rapide et plus légère) et les LoRA
**BFS** (échange de tête complet sur photo, plus fin que ReActor mais demande le gros modèle Qwen Image 2.1).

Ordre de grandeur à attendre sur 16 Go, à vérifier sur ta machine : une vidéo de 5 secondes en 480p avec
l'accélérateur prend quelques minutes ; en 720p, nettement plus. Commence toujours petit (480p, 3 secondes).

## Ce qu'il y a dans ce dossier

- `modeles.csv` : la liste des fichiers à télécharger, avec leur taille et leur rôle. Les 33 liens ont été
  vérifiés un par un le 29/11/2026 (ils répondent, tailles conformes).
- `1-telecharger-modeles.ps1` : télécharge tout vers le NAS ou un disque, rangé comme ComfyUI l'attend.
  Profil **essentiel12** (carte 12 Go) : 43 Go. Profil **essentiel** (carte 16 Go) : 46 Go.
  Profil **complet** : 109 Go. Profil **h3** (flux Reddit) : 36 Go.
- `2-installer-extensions.ps1` : sur le nouveau PC, installe les extensions et relie ComfyUI au dossier de
  modèles.

## Marche à suivre

### Maintenant, sur le PC actuel (pour remplir le NAS)

1. Clic droit sur `1-telecharger-modeles.ps1` → « Exécuter avec PowerShell ».
2. Indique le dossier du NAS, par exemple `\\NOM-DU-NAS\home\IA-Video`.
3. Laisse tourner (43 à 46 Go). Si ça coupe, relance : il reprend où il en était.

Pour une carte 12 Go : `powershell -ExecutionPolicy Bypass -File 1-telecharger-modeles.ps1 -Profil essentiel12`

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

## Le flux recommandé sur Reddit (MiniMax H3 + SAM3)

**Ce qu'il fait.** Tu donnes une vidéo et une ou deux photos du visage voulu. SAM 3.1 repère et suit le
visage (ou la tête, ou le corps : c'est un simple mot à changer) image par image, le flux découpe cette
zone, la fait régénérer par le modèle vidéo MiniMax H3 à partir de tes photos de référence, puis la recolle
dans la vidéo d'origine avec un bord adouci. Il peut aussi régénérer le son. Limite : 220 images, soit
environ 9 secondes par passage.

**Est-ce pertinent ?** La méthode est la bonne : ne régénérer que la zone masquée garde tout le reste de la
vidéo intact, et c'est plus stable qu'un visage collé image par image. Le flux est propre et documenté
(auteur : drozbay, extension MaskVidExperiments).

**Le problème : le poids.** Tel qu'il est réglé, il charge 19,5 Go pour le modèle vidéo et 25,3 Go pour
l'encodeur de texte, plus 4,9 Go de VAE. C'est taillé pour 24 Go de mémoire vidéo et 64 Go de RAM.
Avec 16 Go de mémoire vidéo et 32 Go de RAM, il faut prendre les versions les plus compactes (celles du
profil `h3` : 14,9 Go + 14,6 Go + 2,6 Go) et l'accélérateur 4 étapes. Ça devrait tourner, mais lentement et
sans marge : je ne peux pas le garantir sans l'essayer sur la machine.

**Mon conseil.** Commencer par Wan 2.2 Animate (profil essentiel), fait pour ta configuration. Garder le
flux H3 comme deuxième étape, à essayer une fois le reste en place : s'il passe, il donnera sans doute un
meilleur rendu sur les gros plans.

**Pour l'essayer** : `-Profil h3` au téléchargement (36 Go), installer en plus l'extension
`https://github.com/drozbay/MaskVidExperiments` (via ComfyUI-Manager), ouvrir le flux, et dans les trois
chargeurs choisir les fichiers compacts du kit à la place de ceux présélectionnés. Dans l'échantillonneur,
passer de 20 étapes à 4 avec l'accélérateur.

**Licence.** D'après la documentation ComfyUI, faire tourner H3 en local pour un usage commercial demande
une licence MiniMax. Pour un usage personnel, vérifie les conditions sur la page du modèle.

## Ce que je peux faire à ta place, et ce qui reste à toi

- **Installation et réglages** : si le nouveau PC est relié à une session (ou via Jarvis), je peux installer
  ComfyUI, les extensions, régler les flux et corriger les erreurs moi-même.
- **Utilisation au quotidien** : ComfyUI se pilote par programme. Je peux ajouter à Jarvis une capacité du
  genre « Jarvis, anime cette photo » ou « mets ce visage sur cette vidéo » : elle lance le bon flux et
  t'affiche le résultat, sans que tu ouvres ComfyUI.
- **Ce qui reste à toi** : choisir les photos et vidéos, juger le résultat, redemander une variante.

## Ce qui est vérifié, et ce qui ne l'est pas

Vérifié : les 33 liens de téléchargement ; les deux scripts, exécutés sur un vrai Windows avec une petite
liste d'essai (téléchargement, reprise, décompression, clonage des six extensions).

Pas vérifié : aucun modèle n'a été lancé. Les temps de calcul et la tenue en mémoire sont des estimations,
en particulier pour le flux H3 sur 16 Go.

## Sources

- Documentation ComfyUI, Wan 2.2 Animate : https://docs.comfy.org/tutorials/video/wan/wan2-2-animate
- Modèles Wan 2.2 officiels pour ComfyUI : https://huggingface.co/Comfy-Org/Wan-2.2
- Versions compactes GGUF : https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF et
  https://huggingface.co/QuantStack/Wan2.2-Animate-14B-GGUF
- ReActor : https://github.com/Gourieff/ComfyUI-ReActor et https://huggingface.co/datasets/Gourieff/ReActor
- FaceFusion : https://github.com/facefusion/facefusion
- BFS (échange de tête) : https://huggingface.co/Alissonerdx/BFS-Best-Face-Swap
- MiniMax H3 pour ComfyUI : https://huggingface.co/Comfy-Org/MiniMax-H3 et
  https://docs.comfy.org/tutorials/partner-nodes/minimax/minimax-h3
- Extension du flux Reddit : https://github.com/drozbay/MaskVidExperiments
