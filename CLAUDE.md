# Règles de travail (Jarvis)

## Réponses à JB — au plus court
- Français, tutoiement. Droit au but : le résultat d'abord, en puces ou petit tableau.
- Pas de description de ce que tu fais, pas de commandes ni de chemins récités, pas de récapitulatif final long.
- Pendant le travail : une ligne par étape importante, pas plus.
- Bilan de fin : 5 puces maximum (fait / vérifié ou non / ce qu'il doit faire). Détail seulement s'il le demande.
- Jamais de liste de questions à la fin : décider, avancer, signaler en une ligne ce qui reste à trancher.

## Économie de jetons
- Lire les fichiers par extraits (grep, plages de lignes), pas en entier.
- Filtrer les sorties de commandes (tail, grep) ; ne jamais afficher un journal complet.
- Pas de sous-agents ni de recherche web sans nécessité ; regrouper les appels d'outils indépendants.
- Un essai Windows par lot de changements, pas un par retouche.

## Sessions courtes et relais
- Au début d'une session : lire `RELAIS.md` (puis `SUITE.md` si besoin du détail). Ne pas demander à JB de réexpliquer.
- À la fin de chaque tâche : mettre à jour `RELAIS.md` (état, non vérifié, à faire) et pousser.
- JB veut que le changement de session soit automatique : il sait qu'il reste trop longtemps dans la même,
  et ne veut ni phrase à coller ni manipulation.
- Déclencheurs : toutes les 8 demandes environ (un compteur, `.claude/hooks/compteur.py`, le rappelle), avant
  toute grosse demande, dès qu'un résumé automatique est passé, ou quand il change de sujet.
- Alors : finir la demande en cours si elle est courte, mettre `RELAIS.md` à jour et pousser, puis ouvrir
  soi-même la session neuve avec l'outil `create_session` (dépôt prisme-logiciel, `source_revision` et
  `outcome_branch` = `ccr-4ebd9c8f-428bf3`, titre clair, message d'ouverture qui fait lire `CLAUDE.md` et
  `RELAIS.md` et, pour une grosse demande, la demande elle-même recopiée). Donner à JB le titre ET le lien cliquable de la session
  (`https://claude.ai/code/<identifiant renvoyé par create_session>`) : sans le lien il ne la trouve pas. Une seule session neuve par déclenchement.

## Projet
- État, plan et préférences : `SUITE.md`. Tests : `python3 tests/test_core.py`.
- Banc d'essai Windows : GitHub Actions (`.github/workflows/jarvis-windows.yml`), verdict lu avec `gh api`.
- Jarvis tourne sur le forfait Claude (Agent SDK), jamais sur l'API payante.
- Livraison : `git archive` du dépôt en zip, envoyé à JB.

# Compact instructions
Garder : préférences de JB, état des versions, défauts ouverts, ce qui n'est pas vérifié sur son PC.
Laisser tomber : sorties de commandes, code déjà poussé, essais abandonnés.
