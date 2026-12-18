# Composants de Jarvis : ce qui est installé, où, et comment c'est réglé

État à la version 0.37. Tout tourne sur le PC ; rien n'écoute le réseau. Les seuls appels vers Internet sont
ceux que tu demandes (recherche, météo, e-mails, voix Edge si elle est choisie, Claude si tu l'autorises).

## Vue d'ensemble

| Composant | Rôle | Installé par | Écoute sur | Lancé par |
|---|---|---|---|---|
| Jarvis (Python, `.venv`) | voix, fenêtre, outils, routage | `install.bat` | fenêtre : `127.0.0.1`, port libre, jeton secret ; verrou d'instance : `127.0.0.1:47653` | raccourci du Bureau, ou Windows à l'ouverture de session |
| Ollama | moteur des modèles locaux | `Installer-local.bat` | `127.0.0.1:11434` | son propre démarrage, sinon Jarvis (`cerveau.ollama_demarrage`) |
| Hermes Agent | tâches complexes, écriture de logiciels | `Installer-hermes.bat` | `127.0.0.1:8642` (clé locale) | sa tâche à l'ouverture de session, sinon Jarvis (`hermes.demarrage`) |
| Outils de Jarvis pour Hermes (MCP) | Hermes se sert des outils de Jarvis | fait partie de Jarvis | `127.0.0.1:8765` (clé exigée) | Jarvis |
| ComfyUI | images et vidéos | à part (`kit-ia-video/`, `creation/LISEZ-MOI.md`) | `127.0.0.1:8188` | toi, ou Jarvis si `creation.lancement` est rempli |
| Whisper (faster-whisper) | transcription | `requirements-voix.txt` | dans Jarvis | Jarvis |
| Silero (détecteur de voix) | fin de phrase | avec faster-whisper | dans Jarvis | Jarvis |
| openWakeWord | mot de réveil | `requirements-voix.txt` | dans Jarvis | Jarvis |
| Piper | voix locale, hors ligne | `requirements-voix-locale.txt` | dans Jarvis | Jarvis (`voix.tts: piper`) |
| Edge TTS | voix en ligne (réglage d'origine) | `requirements-voix.txt` | service de Microsoft | Jarvis (`voix.tts: edge`) |
| Bibliothèques CUDA | Whisper sur la carte NVIDIA | `requirements-carte.txt` (si `nvidia-smi` répond) | — | — |
| Blender | objets 3D par script | à part (blender.org) | — | Jarvis, sans fenêtre (`blender.chemin`) |
| Git | versions des projets | à part (git-scm.com) | — | Jarvis |
| Claude (forfait, Agent SDK) | cerveau en ligne, seulement avec ton accord | `Connexion-Claude.bat` | service d'Anthropic | Jarvis |

Le choix des modèles locaux n'est pas arrêté : il dépend du rapport `data/local-rapport.txt` produit par
`Installer-local.bat` sur ton PC. Les noms des modèles vivent dans `config.yaml` (`cerveau.profils`).

## Fichiers à connaître

| Fichier | Contenu |
|---|---|
| `config.yaml` | tous les réglages, commentés |
| `data/reglages_voix.json` | réglages changés à la voix ou dans la fenêtre (priment sur `config.yaml`) |
| `data/console.log` | messages techniques (Jarvis tourne sans terminal), lignes `[chrono]` par demande |
| `data/journal.log` | ce qu'il a entendu, fait et répondu |
| `data/session.json` | battement de la session et travail en cours (sert à la reprise après une coupure) |
| `data/reprise.json` | travail interrompu proposé à la reprise (effacé après « reprends » ou 24 heures) |
| `data/local-rapport.txt` | mesures des modèles candidats (`Installer-local.bat`) |
| `data/hermes-rapport.txt` | installation et essai de Hermes (`Installer-hermes.bat`) |
| `data/autotest.txt` | autotest complet (`Autotest.bat`) |
| `data/validation-rapport.txt` | les 17 essais de la mission et les mesures (`Validation.bat`) |
| `data/coffre.json` | clés d'API, chiffrées par Windows (DPAPI) |
| `Documents\Jarvis\projets\` | un dossier par projet (Git, historique, mémoire dans `.jarvis/`) |
| `%LOCALAPPDATA%\hermes\` | configuration, clé et journaux de Hermes |

## Mémoire vive et carte graphique (`ressources`)

- Mesure toutes les `periode` secondes (20) : mémoire vive (psutil), carte NVIDIA (`nvidia-smi`), modèles
  d'Ollama en mémoire (`/api/ps`), file d'attente et mémoire de ComfyUI (`/queue`, `/system_stats`).
- À la voix : « état de la mémoire », « combien de mémoire il reste ? », « libère la carte ».
  Dans la fenêtre : Paramètres, onglet Système. Au diagnostic : `python -m jarvis --diagnostic`.
- Partage (`partage: true`) : avant une image ou une vidéo, les modèles d'Ollama quittent la carte ; après,
  ComfyUI la rend (`liberer_comfyui`) ; avant une réponse locale, un ComfyUI au repos qui garde la carte la
  rend, un ComfyUI qui génère est laissé tranquille (la réponse est plus lente, c'est dit une fois).
- Alertes (une fois par sujet, au plus toutes les 6 heures) : mémoire vive au-delà de `alerte_ram` %, modèle
  local à cheval entre la carte et le processeur, carte pleine sans que Jarvis ni ComfyUI n'y soient pour rien.
- Sans carte NVIDIA, la surveillance marche quand même (mémoire vive seule).

## Services (`services`)

- Suivis : Ollama, passerelle de Hermes, serveur d'outils de Jarvis, ComfyUI (seulement avec
  `creation.demarrage: toujours`). Un service qui ne sert pas à ton installation n'est pas surveillé.
- Garde toutes les `periode` secondes (60) : service utile arrêté → relancé ; `essais` (3) échecs de suite →
  tu es prévenu une fois, pause de `repos` secondes (600), puis nouvel essai ; le retour est dit.
- À la voix : « est-ce que tout tourne ? », « relance les services ».
- Machine seule : le diagnostic et l'onglet Système signalent `OLLAMA_HOST` réglé sur autre chose que la
  machine, ou une adresse de service distante dans `config.yaml`.

## Démarrage avec Windows

- « Démarre avec Windows » / « ne démarre plus avec Windows », case de l'onglet Système, ou
  `demarrage-auto.bat` (`demarrage-auto.bat non`).
- Mécanisme : valeur `Jarvis` dans `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, qui lance
  `pythonw outils\demarrage.pyw` (pas de fenêtre noire, pas de droits d'administrateur). L'ancien lanceur du
  dossier Démarrage (avant la 0.37) est retiré au passage.
- Lancé ainsi, Jarvis attend jusqu'à 20 secondes qu'Ollama arrive de son côté avant de le lancer lui-même.

## Reprise après un arrêt

| Ce qui est repris | Comment |
|---|---|
| Jarvis lui-même | démarrage avec Windows |
| Ollama, Hermes, outils | lancés au démarrage, puis gardés |
| conversation en cours, projet ouvert | gardés sur le disque (depuis 0.34 et 0.36) |
| rappels et minuteurs manqués | annoncés au lancement |
| travaux longs (plan par étapes) | repris d'eux-mêmes (0.28) |
| travail de projet ou tâche Hermes coupé en route | annoncé au lancement ; « reprends » le relance (24 heures) |

Un travail coupé n'est jamais relancé sans ton « reprends ». Dans un projet, la version Git d'avant le travail
existe toujours : « reviens en arrière » reste possible.

## Les 17 essais de validation

`Validation.bat` (Jarvis fermé). Durée : celle de l'autotest, plus 5 à 20 minutes selon les modèles.

| N° | Essai | Comment il est fait |
|---|---|---|
| 1 | Lancement depuis l'icône | le raccourci du Bureau est ouvert comme par un double-clic ; Jarvis doit prendre son verrou d'instance ; il est ensuite arrêté |
| 2 | Carte flottante | fenêtre ouverte, trois niveaux, premier plan, zone de notification, raccourci |
| 3 | Texte avec un modèle local | deux réponses du profil actif, en flux ; premier mot et débit mesurés |
| 4 | Vocal dans les deux sens | question dite par une voix, écrite par Whisper, répondue par le modèle local, réponse dite |
| 5 | Interruption | mots de coupure, écho, suite de la phrase |
| 6 | Modèle Abliterated | réponse du profil `abliterated`, s'il est téléchargé |
| 7 | Brave | recherche par l'API Brave, si une clé est enregistrée |
| 8 | Fichier sur le PC | fichier créé dans Documents, retrouvé par son nom, effacé |
| 9 | Application | Bloc-notes ouvert, texte tapé, relu, fermé |
| 10 | Logiciel depuis une demande orale | phrase dite, entendue, reconnue comme une création ; Hermes écrit, Jarvis lance |
| 11 | Modification d'un projet | projet existant sous Git ; Hermes le modifie, Jarvis lance et lit la sortie |
| 12 | Tests logiciels | Jarvis lance les tests : réussite vue, puis échec vu après une faute introduite |
| 13 | Blender | cube créé par script, enregistré, relu |
| 14 | Préférence | fait retenu, retrouvé, oublié |
| 15 | Changement de modèle | autre modèle chargé à chaud, l'ancien a quitté la mémoire |
| 16 | Hors connexion | connexions vers l'extérieur coupées dans le programme ; écoute, réponse, voix refaites |
| 17 | Non-régression | autotest complet |

Limites dites dans le rapport : ton micro, tes enceintes et le câble réseau débranché ne sont pas jugés par
le programme (rubrique « À faire à la voix ») ; l'essai 16 coupe Internet dans le programme, pas sur le PC.

## Dépannage rapide

| Signe | Où regarder |
|---|---|
| « Je ne peux pas réfléchir » | Ollama : onglet Système, ou `ollama list` ; `Installer-local.bat` |
| Réponses lentes d'un coup | onglet Système : modèle « à cheval » ou ComfyUI qui garde la carte → « libère la carte » |
| Hermes ne répond plus | onglet Système → Relancer ; journaux `%LOCALAPPDATA%\hermes\logs\gateway.log` |
| ComfyUI « ne répond pas » | le lancer, ou remplir `creation.lancement` |
| Jarvis ne démarre pas avec Windows | `python -m jarvis --demarrage-windows etat`, puis `demarrage-auto.bat` |
| Plus rien ne marche | `Validation.bat`, et renvoyer `data\validation-rapport.txt` |
