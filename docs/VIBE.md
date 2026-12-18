# Vibe coding : Hermes seul, ou un agent de développement en plus ? (18/12/2026, lot H5)

Question posée par la mission (§8) : Hermes suffit-il pour créer et corriger des logiciels, ou faut-il lui
adjoindre un agent de développement (OpenCode ou équivalent compatible Ollama) ?

## Décision pour la 0.36 : Hermes seul, encadré par Jarvis

- Hermes a déjà ce qu'il faut pour coder : terminal, lecture et écriture de fichiers, exécution de code, mémoire,
  compétences (les groupes d'outils gardés par `Installer-hermes.bat`). Un second agent ferait la même chose avec
  le même modèle local : deux consignes à charger, deux mémoires, deux installations, et un seul gros modèle
  tient sur la carte à la fois. La mission demande de ne pas multiplier les agents.
- Ce qui manque à un agent seul, quel qu'il soit, avec un modèle local : la fiabilité du « c'est fait ». Ce
  n'est pas un second agent qui la donne, c'est un contrôle extérieur. La 0.36 le met dans Jarvis
  (`jarvis/projets.py`) : après chaque travail, Jarvis lance lui-même les tests et le programme, lit le code de
  retour, et redemande une correction à Hermes avec la vraie sortie d'erreur. Le verdict dit à JB ne vient
  jamais du modèle.
- Jarvis tient aussi ce qu'un agent de code apporterait d'utile : un dossier par projet, les versions Git
  (avant et après chaque travail, retour en arrière en une phrase), l'historique et la mémoire du projet
  redonnés à Hermes à chaque demande.

## Ce qui n'est PAS établi

- Aucun modèle de la taille visée (profil `developpement`, 16 Go de mémoire vidéo, fenêtre de 64 000 jetons)
  n'a encore écrit un vrai logiciel par cette voie : le choix des modèles attend `data/local-rapport.txt` de JB.
  Le banc n'a qu'un modèle de 2 milliards de paramètres sur 2 cœurs : il prouve la mécanique, pas la qualité.
- OpenCode n'a pas été installé ni essayé ici. Sa documentation n'a pas été lue dans cette session.

## Quand rouvrir la question

Après les essais chez JB (essai n° « créer un logiciel » de la mission, §17), si l'un de ces défauts apparaît
avec le meilleur modèle du rapport :
1. Hermes modifie mal les gros fichiers (réécrit tout, casse l'existant) ;
2. il perd le fil d'un projet de plus de quelques fichiers malgré la mémoire du projet ;
3. les corrections tournent en rond (2 corrections sur 2 échouent régulièrement).
Alors essayer OpenCode sur le même projet et le même modèle, et le brancher derrière la même porte :
`Core.hermes_run` est le seul point par où passe le travail d'un projet ; le contrôle, Git et l'historique
de `projets.py` ne changent pas.
