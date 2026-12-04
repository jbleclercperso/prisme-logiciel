# Relais — point de reprise entre sessions

Fichier court, tenu à jour à la fin de chaque tâche. Une session neuve lit ce fichier d'abord, puis
`SUITE.md` seulement si elle a besoin du détail.

Mis à jour : 02/12/2026.

## État
- Jarvis : version 0.24, branche `ccr-4ebd9c8f-428bf3`, zip envoyé à JB. Banc Windows : 30/30.
- JB n'a encore installé aucune version après la 0.19. Il a deux PC d'attente (8 Go, et 16 Go avec grand
  écran et mise à l'échelle) ; le nouveau PC (RTX 5070 Ti) arrive bientôt.

- Après la 0.24 (poussé, pas encore dans un zip) : recherche web par l'API Brave si `JARVIS_BRAVE_CLE` est dans
  `.env`, sinon DuckDuckGo puis Bing comme avant. La clé dictée par JB (8 chiffres) est incomplète : une clé
  Brave commence par « BSA » et fait une trentaine de caractères. Ne jamais la mettre dans le dépôt.

## Non vérifié chez JB (à confirmer par son `data/console.log` et `data/autotest.txt`)
- Réveil rapide avec sa voix (0.22), voix phrase par phrase (0.23).
- Taille de la forme avec mise à l'échelle, fenêtre noire du moteur Claude masquée (0.24).
- Recherche Brave avec sa vraie clé (testée seulement avec une réponse simulée).
- Étape « pilotage » de l'autotest sur son Windows 10 ; Gmail, agenda, télé, Telegram, rapport du matin.

## À faire ensuite
1. Corriger d'après ses journaux dès qu'il les envoie.
2. Tâches longues en plusieurs temps (plan, contrôle, reprise).
3. Nouveau PC : recettes ComfyUI (`creation/LISEZ-MOI.md`), fenêtre « atelier », modèle local et ton cru,
   procédure NapBuild stable, index du PC.
4. Vidéo locale : JB a repéré « Singularity v2 x 10Eros-Max » (civitai.com/models/3019421, base MiniMax H3,
   fusion de deux affinages « référence vers vidéo + son »). Version visée : PRISM-DMAD-PDMD, 8 étapes, sans
   LoRA turbo, Euler / Beta57, shift 12/3 ; fichiers 15,5 Go (w6a8) ou 19,8 Go (int8), aussi sur Hugging Face
   (OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM). À essayer sur le nouveau PC avant d'en faire une recette.

## Sujets — une session par sujet
| Sujet | Où regarder |
|---|---|
| Jarvis (assistant vocal) | ce fichier, `SUITE.md` |
| Création d'images et vidéo en local | `creation/`, `kit-ia-video/` |
| NapBuild piloté par Jarvis | `SUITE.md`, section NapBuild |
