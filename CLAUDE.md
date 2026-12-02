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
- Si JB change de sujet, ou si la session devient longue (plus d'une journée, ou résumé automatique déjà
  passé) : finir la demande en cours, mettre `RELAIS.md` à jour, puis lui dire en une ligne d'ouvrir une
  session neuve et lui donner la phrase à coller :
  « Reprends Jarvis : dépôt prisme-logiciel, branche ccr-4ebd9c8f-428bf3, lis CLAUDE.md et RELAIS.md, puis : … »
- JB a demandé à être poussé : il sait qu'il reste trop longtemps dans la même session. Le lui proposer
  de soi-même toutes les 8 demandes environ, avant toute grosse demande, et dès qu'un résumé automatique
  est passé. Un compteur automatique (`.claude/hooks/compteur.py`) le rappelle aussi.
- Une ligne, une fois par demande ; s'il veut continuer ici, continuer.

## Projet
- État, plan et préférences : `SUITE.md`. Tests : `python3 tests/test_core.py`.
- Banc d'essai Windows : GitHub Actions (`.github/workflows/jarvis-windows.yml`), verdict lu avec `gh api`.
- Jarvis tourne sur le forfait Claude (Agent SDK), jamais sur l'API payante.
- Livraison : `git archive` du dépôt en zip, envoyé à JB.

# Compact instructions
Garder : préférences de JB, état des versions, défauts ouverts, ce qui n'est pas vérifié sur son PC.
Laisser tomber : sorties de commandes, code déjà poussé, essais abandonnés.
