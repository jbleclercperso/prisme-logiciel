# Hermes Agent — ce qui a été lu dans la documentation officielle (18/12/2026)

Sources : hermesagent.com/docs (pages en Markdown : ajouter `.md` à l'adresse), fichier `pyproject.toml` de
la branche principale du dépôt NousResearch/hermes-agent, code de la version 0.19.0 publiée sur PyPI.
Rien de ce qui suit n'a été essayé sur le PC de JB.

## Version et installation sous Windows
- Licence MIT. Branche principale : 1.0.6 (Python 3.11 à 3.14). PyPI s'arrête à 0.19.0 (juillet 2026) :
  **ne pas installer par pip**, passer par l'installateur officiel, qui prend la dernière version stable.
- Windows 10 / 11 **natif** (sans WSL ni Docker), sans droits d'administrateur :
  `& ([scriptblock]::Create((irm https://hermesagent.com/install.ps1))) -NonInteractive`
  (canal `stable` par défaut ; `-IncludeDesktop` ajoute l'application de bureau).
  Dossier : `%LOCALAPPDATA%\hermes` (programme, `config.yaml`, `.env`). Commande `hermes` ajoutée au PATH.
- Natif sous Windows d'après la matrice officielle : ligne de commande, passerelle, tâches planifiées,
  navigateur (Chromium), serveurs MCP, Ollama local, démarrage à l'ouverture de session (`hermes gateway install`,
  tâche planifiée). WSL2 n'apporte rien pour notre usage.
- Antivirus : `uv.exe` du dossier `bin` peut être mis en quarantaine à tort (exclure le dossier).
- Version réellement installée : à relever par `hermes --version` ; diagnostic : `hermes doctor`.

## Ollama
- Fournisseur « custom » : dans `config.yaml` de Hermes
  `model: {default: "<modèle>", provider: "custom", base_url: "http://localhost:11434/v1"}`.
- **Hermes refuse un modèle dont la fenêtre fait moins de 64 000 jetons.** Ollama démarre bien plus bas :
  créer une variante par Modelfile (`FROM <modèle>` + `PARAMETER num_ctx 64000`, `ollama create <nom>-64k`)
  ou régler `model.ollama_num_ctx: 65536`.
- Conséquence pour 16 Go de mémoire vidéo : un modèle de 14 milliards de paramètres en 4 bits (9 à 10 Go) plus
  64 000 jetons de contexte est à la limite ; au-delà, Ollama déborde sur le processeur et tout ralentit.
  C'est LE point à mesurer chez JB avant de choisir les modèles (occupation `nvidia-smi`, `ollama ps`).
- À chaque appel, Hermes envoie sa consigne et la description de tous ses outils : le premier tour est lent
  avec un modèle local ; réduire les outils activés (`hermes tools`).

## Piloter Hermes depuis Jarvis (interfaces officielles)
- **Serveur API local**, compatible OpenAI : dans `.env` de Hermes `API_SERVER_ENABLED=true` et
  `API_SERVER_KEY=<clé>`, puis `hermes gateway` → `http://127.0.0.1:8642` (machine seule par défaut).
- Pour une tâche longue, l'API « runs » :
  `POST /v1/runs` (`input`, `session_id`, `instructions`) → `run_id` ;
  `GET /v1/runs/{id}/events` (flux SSE : `message.delta`, `tool.started`, `tool.completed`, `run.completed`,
  `run.failed`…) ; `POST /v1/runs/{id}/stop` ; `POST /v1/runs/{id}/approval` (accord demandé) ;
  `GET /health`. C'est ce qu'il faut pour le mode « travail » (actions, résultats, erreurs, arrêt).
- Aussi : `/v1/chat/completions`, `/v1/responses`, `/api/sessions`, `/v1/skills`, `/v1/toolsets`.
- Autres voies : ACP (éditeurs de code), WebSocket de la passerelle (celle de l'application de bureau).
- Application Hermes Desktop : Electron + React, liée à son propre moteur ; pas un composant à embarquer dans
  la fenêtre de Jarvis. On garde l'interface de Jarvis et on parle à Hermes par l'API.

## Donner les outils de Jarvis à Hermes
- Hermes lit des serveurs MCP déclarés dans son `config.yaml` (`mcp_servers:`, en local par `command` + `args`,
  ou par adresse HTTP) ; filtrage des outils par serveur. Jarvis doit donc exposer ses outils par un serveur MCP.

## Voix, mémoire, compétences, sécurité
- Voix native de Hermes : faite pour son terminal et son application (appui-pour-parler ou continu, fin après
  3 s de silence, coupure à la voix, écoute Faster-Whisper locale, voix Edge par défaut ; voix locales Piper,
  NeuTTS, KittenTTS ; mot de réveil openWakeWord). Elle ne se branche pas sur une autre interface : **on garde
  la voix de Jarvis** (déjà Faster-Whisper + Silero + Piper + coupure) et on envoie le texte à Hermes.
- Mémoire native : deux fichiers bornés (`MEMORY.md`, `USER.md`) injectés au début de chaque session,
  recherche dans les anciennes conversations (FTS5), compétences écrites après une tâche complexe
  (norme agentskills.io). Mémoire par conversation : en-tête `X-Hermes-Session-Key`.
- Accords : `approvals.mode` (les commandes dangereuses demandent un accord ; par l'API, refus par défaut
  tant que personne ne répond : `unattended_mode: deny`).
- Recherche web : fournisseurs au choix (page `features/web-search`, Brave à vérifier à l'installation) ;
  sinon l'outil Brave de Jarvis passe par MCP.
