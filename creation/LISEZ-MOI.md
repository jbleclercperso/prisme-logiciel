# Création locale : les recettes

Jarvis crée des images et des vidéos **sur le PC**, sans Internet, en pilotant ComfyUI qui tourne en
arrière-plan. Tu ne touches à aucun réglage : tu demandes (« génère-moi… », « sur cette photo, enlève… »,
« échange ces deux visages », « anime cette photo ») et Jarvis lance la bonne **recette**.

## Ce qu'est une recette

Un flux ComfyUI réglé une fois pour toutes, rangé dans ce dossier :

- `nom.json` : le flux, exporté depuis ComfyUI au format programme (menu *Flux de travail → Exporter (API)*) ;
- `nom.txt` (facultatif) : une ligne qui dit à quoi sert la recette — c'est ce que Jarvis lit pour choisir.

Dans le `.json`, on remplace les valeurs qui changent à chaque demande par des repères :

| Repère | Remplacé par |
|---|---|
| `{{texte}}` | la description ou la consigne de retouche |
| `{{image}}` | la photo de départ (Jarvis l'envoie à ComfyUI) |
| `{{image2}}` | la seconde photo (montage, visage à reprendre) |
| `{{graine}}` | un nombre tiré au hasard, pour un résultat différent à chaque fois |
| `{{largeur}}`, `{{hauteur}}` | la taille de l'image |
| `{{secondes}}` | la durée, pour une vidéo |

Exemple, dans le nœud du texte : `"text": "{{texte}}"` ; dans le nœud de chargement d'image :
`"image": "{{image}}"` ; dans le générateur : `"seed": "{{graine}}"` (un repère seul devient un nombre).

## Recettes prévues

Ce dossier est volontairement vide de recettes pour l'instant : une recette dépend des modèles réellement
installés et doit être réglée sur la vraie carte graphique. Elles seront faites sur le nouveau PC, après les
essais comparatifs :

| Nom | Usage | Modèle pressenti (à confirmer par les essais) |
|---|---|---|
| `generer` | image à partir d'une description | Z-Image Turbo ou FLUX |
| `retoucher` | « sur cette photo, fais ceci » | Qwen-Image-Edit ou FLUX Kontext |
| `montage` | réunir deux photos en une | Qwen-Image-Edit (plusieurs images) |
| `visage` | échange de visage sur photo | ReActor / FaceFusion |
| `animer` | photo → vidéo | Wan 2.2 image-vers-vidéo |
| `visage-video` | échange de visage sur vidéo | Wan 2.2 Animate (voir `kit-ia-video/`) |

## Réglages

Dans `config.yaml`, rubrique `creation` : adresse de ComfyUI, dossier des résultats (par défaut
`Images\Jarvis`), taille par défaut. Avant chaque création, Jarvis décharge son modèle local de la carte
graphique pour laisser toute la mémoire à la génération.
