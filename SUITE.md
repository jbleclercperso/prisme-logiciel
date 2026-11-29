# La suite — ce qui est prévu quand le nouveau PC sera là

Écrit le 29/11/2026. Ce fichier sert de point de reprise : il dit où on en est et quoi faire, dans l'ordre.

## Où on en est

- **Jarvis** (ce dépôt, branche `ccr-4ebd9c8f-428bf3`) : version 0.10. Voix, forme animée à l'écran, une
  cinquantaine d'outils, fiches visuelles, Telegram, missions de fond, planning, extensions. Testé
  automatiquement sur un Windows de test à chaque modification. Sur le PC de JB : installé et essayé, la
  voix et le micro restent à régler à l'usage.
- **Kit IA vidéo** (`kit-ia-video/`) : guide, tour d'horizon, liste de 31 modèles aux liens vérifiés, deux
  scripts testés sur Windows, le flux Reddit MiniMax H3. Aucun modèle n'a encore été lancé.

## À faire quand le PC arrive, dans cet ordre

1. **Relever la configuration réelle** : modèle exact de la carte, mémoire vidéo, RAM. (Une 5070 Ti a 16 Go
   de mémoire vidéo. Les choix du kit en dépendent.)
2. **Installer** : pilote NVIDIA, ComfyUI, extensions (`kit-ia-video/2-installer-extensions.ps1`), modèles
   du profil essentiel. Installer aussi FaceFusion et WanGP pour comparer.
3. **Banc d'essai** : les mêmes photos et vidéos passées dans chaque méthode, avec temps de calcul, mémoire
   vidéo et RAM consommées, résultats rangés côte à côte. Méthodes à comparer :
   - face swap photo : ReActor, FaceFusion, LoRA BFS ;
   - face swap vidéo : FaceFusion, ReActor, Wan 2.2 Animate, flux Reddit H3 + SAM 3.1 ;
   - photo vers vidéo : Wan 2.2 14B en 4 étapes, Wan 2.2 5B, H3 dans WanGP, LTX-2.5.
   Sortie attendue : un tableau « marche / limite / ne passe pas » pour cette machine.
4. **Gabarits figés** : pour chaque usage retenu, un flux ComfyUI réglé une fois pour toutes, en deux
   qualités (rapide, soigné).
5. **Interface simple** : trois actions (changer un visage sur une photo, dans une vidéo, animer une photo),
   on dépose les fichiers, on lance. ComfyUI tourne caché derrière.
6. **Branchement à Jarvis** : une capacité qui pilote ComfyUI par son interface de programmation.
   « Jarvis, mets le visage de gauche sur l'image de droite », « anime cette photo ». Résultat montré dans
   une fiche flottante. Préférer désigner des fichiers plutôt que capturer l'écran (qualité intacte).

## Jarvis en local, à terme

- Déjà en local : écoute, reconnaissance vocale, tous les outils, mémoire, agenda, extensions.
- En ligne aujourd'hui : le raisonnement (Claude, sur le forfait) et la voix de synthèse.
- Bascule prévue dans le code : `fournisseur: ollama` et `tts: sapi` dans `config.yaml`. Jamais essayée
  avec un vrai modèle local.
- À faire pour une bascule propre : essayer deux ou trois modèles locaux sur les demandes types, mesurer ce
  qui se dégrade, et ajouter un mode mixte (local pour les commandes simples, Claude pour le reste).
- Contrainte : le modèle local et ComfyUI se partagent la même carte graphique. Prévoir de décharger l'un
  quand l'autre travaille.

## Préférences de JB à respecter

- L'appeler JB, le tutoyer ; voix de femme ; réponses orales réduites au minimum.
- Interface discrète, forme organique, rien qui rappelle les films.
- Agir directement, sans demander confirmation.
- Pas d'API payante : tout passe par le forfait Claude.
- Il ne veut pas toucher aux réglages : tout doit passer par une interface simple ou par la voix.
