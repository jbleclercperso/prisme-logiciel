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

## Projet
- État, plan et préférences : `SUITE.md`. Tests : `python3 tests/test_core.py`.
- Banc d'essai Windows : GitHub Actions (`.github/workflows/jarvis-windows.yml`), verdict lu avec `gh api`.
- Jarvis tourne sur le forfait Claude (Agent SDK), jamais sur l'API payante.
- Livraison : `git archive` du dépôt en zip, envoyé à JB.

# Compact instructions
Garder : préférences de JB, état des versions, défauts ouverts, ce qui n'est pas vérifié sur son PC.
Laisser tomber : sorties de commandes, code déjà poussé, essais abandonnés.
