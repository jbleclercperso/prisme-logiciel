# Relais — point de reprise entre sessions

Fichier court, tenu à jour à la fin de chaque tâche. Une session neuve lit ce fichier d'abord, puis
`SUITE.md` seulement si elle a besoin du détail.

Mis à jour : 29/12/2026.

## Demande du 29/12 — plusieurs comptes (PLAN PROPOSÉ, attend l'accord de JB, rien de codé)
- JB veut connecter plusieurs comptes comme cerveau (ChatGPT, Grok, etc., en plus de Claude et du local) et en changer facilement.
- Vérifié le 29/12 (docs officielles) — le principe est le même que pour Claude : le programme officiel de l'éditeur, connecté
  une fois au forfait dans le navigateur, puis appelé sans fenêtre par Jarvis :
  - ChatGPT (Plus/Pro) : OUI. Codex CLI, « Sign in with ChatGPT », usage inclus dans le forfait ; `codex exec` réutilise la
    connexion enregistrée (developers.openai.com/codex/noninteractive, /codex/auth). OpenAI conseille la clé API pour les robots
    d'intégration, pas pour un usage perso sur son PC.
  - Grok (SuperGrok / X Premium+) : OUI par Grok Build (`grok`, connexion navigateur, mode sans fenêtre `-p`,
    docs.grok.com/build/cli/headless-scripting). L'API xAI reste payante à part (non incluse dans le forfait).
  - Gemini : OUI par Gemini CLI (connexion Google ; quotas/jour : 1000 gratuit, 1500 AI Pro, 2000 Ultra ; `-p` réutilise la
    connexion, geminicli.com/docs). NON VÉRIFIÉ : les conditions interdiraient qu'un autre logiciel se serve de cette connexion
    (lu de seconde main) → lire `docs/resources/tos-privacy.md` du dépôt gemini-cli avant de coder ; ici Jarvis lance la CLI
    d'origine, non modifiée.
  - Non vérifié partout : limites réelles de chaque forfait, comportement sous Windows, délai de réponse (ces CLI sont des agents
    de code, lents au démarrage → mauvais pour la voix courte, bons pour la réflexion).
- Code aujourd'hui : `cerveau.fournisseur` ∈ ollama / mixte / forfait (/api) ; `make_brain` (brain.py), `Core.MODES`, `set_mode`,
  `demander_mode` (core.py), menu « Mode » (fenetre.py:204), phrases (direct.py ~629-660), `resolve` (config.py), HUD (hud.py 430/662),
  `claude_autorise` (brain.py).
- Plan proposé : (1) nouveau `jarvis/comptes.py` : table des comptes (chatgpt→codex, grok→grok, gemini→gemini), détection
  « installé / connecté », appel sans fenêtre ; (2) brain.py : un `CompteBrain` + `make_brain` ; (3) core.py : MODES étendus,
  même garde « rien en ligne sans son oui » ; (4) fenetre.py : menu Mode → une ligne par compte connecté + « Connecter un compte… »
  (ouvre la connexion navigateur de la CLI) ; (5) direct.py : « passe sur ChatGPT / Grok / Gemini » ; (6) config.py, hud.py, tests.
  Étape 1 conseillée : ChatGPT seul, en réflexion (sans les outils de Jarvis), essai Windows, puis Grok et Gemini.
  À trancher par JB : quels forfaits il paie vraiment ; outils de Jarvis donnés à ces comptes (par MCP, plus long) ou réflexion seule.
- Contexte : ComfyUI tourne en même temps chez lui, le mode local sature la carte. Dit à JB : le mode Claude libère la VRAM du modèle ;
  l'écoute (Whisper) reste sur la carte sauf `whisper_device: cpu` (non remesuré sur 0.45).

## Chantier 0.45 — tout est fusionné, pas encore livré
- Travailler seul et à l'économie : pas d'équipe en parallèle, pas de grosse mesure de modèle dans le cloud, une chose à la fois.
- Dedans : cerveau, aiguillage, gestes, dictée, écoute, recherche Internet (`tools/repondre_web.py`, ddgs d'abord), réponses approfondies
  (`approfondi.py`), documents dans l'artefact (`document.py`, `apercu.py`), habitudes (`habitudes.py`), fil de conversation (`fil.py`,
  `contexte.py`), lecture d'écran (`tools/voir_ecran.py`), accords (`accords.py`), mise à jour protégée (`maj.py`), gros modèle (`grand.py`,
  `outils/meilleur_modele.py`, `docs/MODELES-LOCAUX.md`), panneau du Studio (`studio_panneau.py`), garde-fou du Studio (`studio_guard.py`, à ne
  jamais retirer).
- Le dépôt est PUBLIC : aucun prénom, chemin personnel ni relevé de PC dans les fichiers poussés.
- Tests (Linux) : tous verts sauf 5 échecs propres à Linux, anciens : applis_apprises `test_cles`, applis_040 `test_creation_apercu…`,
  studio_suivi `test_annuler_relancer…`, vitesse_044 `test_plus_gros_dossiers…`, rendu_premium `test_memoire_et_arret_protege`. Routage
  1037/1037, pièges 426/426 ; habitudes : 450 demandes sur 1069 refaites sans modèle, 0 action fausse.
- Banc rapide à part : `.github/workflows/jarvis-windows-rapide.yml`, verdict en six minutes. Banc complet : Hermes échoue (délai sur processeur).
- **RÈGLE D'OR DE JB (25/12) : aucun fichier Python de Jarvis n'est modifié sans son accord préalable.** Lui dire d'abord quel fichier, quoi et
  pourquoi, attendre son oui, puis ne faire que cela. Des changements faits sans accord ont dû être annulés.
- Accordé et fait le 25/12, rien d'autre : (1) ComfyUI au repos rend la carte tout de suite, modèle à cheval rechargé en entier, demande gardée
  s'il crée (`ressources.py`, `attente.py`) ; (2) « cette photo-là, mets-lui… » (`regarde.py`) ; (3) Studio complet dans la fenêtre ;
  (4) lenteurs : Ollama muet interrogé des milliers de fois, page web tordue sous Python 3.12.10, notes courtes à l'écran.
- Accordé et fait ensuite le 25/12, cinq fichiers (`core.py`, `widget.py`, `hud.py`, `voice.py`, `__main__.py`) : une photo posée + retouche part
  au Studio sans panneau et le résultat s'ouvre à l'écran (vidéo ou plusieurs fichiers : panneau, comme avant) ; un fichier posé sur la forme ou
  dans la fenêtre fait écouter 20 s sans « Jarvis », même posé pendant qu'elle est occupée ou démarre (`tests/test_045_depot.py`).
- NON accordé, ne pas le faire : lecture entière des PDF, Word et Excel ouverts à l'écran.
- Vérifié sur un vrai Windows (banc) : photo retrouvée dans Edge et Paint. ComfyUI et Studio : faux serveurs seulement.
- JB trouve Jarvis inutilisable sur son poste (lent à démarrer, 2-3 s avant le vert, pas de réponse). Cause probable, non prouvée : ComfyUI ouvert
  et aucun petit modèle. La version de son poste n'a rien de tout ceci.

**Décision de JB (25/12), la dernière, ferme : la 0.45 = blocs 1 à 8 SEULEMENT** (1 automatismes, 2 vitesse et carte, 3 écoute, 4 dictée, 5 pilotage de
Windows, 6 écran, 7 Internet, 8 documents). Tout le reste est enlevé, pour plus tard : 9 Studio, 10 fichiers/mails/journée, 11 mémoire et
apprentissage, 12 modèles, 13 fiabilité et sécurité, 14 installation protégée. Ne plus rediscuter la liste.
Ce qui dépend d'un bloc enlevé sort aussi (apprentissage et rappels/routines proposés du 1, photo vers le Studio du 6). Seule exception :
`studio_guard.py` ne se retire jamais. Sans le 14, livrer dans un dossier à part, jamais par l'ancien installateur (il efface les ajouts du PC).
JB a donné l'ordre d'enlever 9 à 14 « de façon exhaustive » : le retrait est lancé, limité à ça. La version complète (blocs 1 à 14) reste au commit
5a51893, pour y reprendre les blocs suivants. Ensuite : tests, banc Windows, liste des fichiers Python changés à JB, son oui avant tout envoi.

À faire :
1. Lire le banc rapide Windows du dernier envoi. Un correctif Python = demander à JB d'abord.
2. Livrer, seulement avec son oui : `VERSION-VALIDEE` (« <sha> 0.45.0 »), `STABLE` laissé à 279bb70 (0.44.0), envoyer le seul `Jarvis-Installer.bat`.
3. Avec lui, sur son poste : temps de démarrage, délai avant le vert, réponse avec ComfyUI ouvert au repos, photo, Studio complet.

## Chantier « rendu premium » (20/12, 2 h 25)
- **Encadré de lecture** (voix coupée, `widget.Lecture`) : fini la boîte claire en bas ; noir mat (#0c0c0e), texte blanc,
  coins arrondis Windows 11, 400 px comme l'aperçu, posé **juste au-dessus de la forme** ; l'encadré d'aperçu se pose
  au-dessus de lui (`artefacts.bouger()`, `/etat?pl=`) et, s'il est trop haut, reste au-dessus en défilant au lieu de
  partir à gauche. Hauteur calculée aux polices (Tk mesurait mal une fenêtre cachée). Saisie clavier en noir aussi.
- **Nouveaux rendus** dans `jarvis/artefacts_rendu.js` (servi après plus.js, la météo n'est pas touchée) :
  `recette` (outil **`fiche_recette`**, `tools/recette.py`, famille « repas/recette/manger… ») : photo, préparation,
  cuisson, personnes, ingrédients cochables, étapes, astuce. Photo : ComfyUI de Jarvis (8189, recette creer_image)
  **seulement s'il tourne et n'a rien en file**, sinon Openverse puis Wikimedia Commons (sans clé ; DuckDuckGo Images
  exige maintenant une preuve « pas un robot » : abandonné), gardée dans data/recettes.
  `memoire` (outil `encadre_machine`) : barres RAM et VRAM, programmes triés par RAM et par VRAM, **✕ → « Arrêter ? »
  dans l'encadré** (action `machine_arreter`, numéros relus côté Jarvis) ; refusés (cadenas) : Windows, services
  système, processus de Jarvis et ses enfants, WebView2 partagé. `dossiers` (outil `plus_gros_dossiers`) : barre de
  répartition, barres et « % du total ». `liste` (`jarvis/rendu.py`, appelé par core.py) : toute réponse en étapes,
  puces ou tableau s'affiche en encadré si aucun outil n'en a ouvert un.
- **Vérifié** : séries de tests vertes (+ `tests/test_rendu_premium.py`, 9) ; à l'écran de JB (captures) : forme →
  encadré noir → fiche recette, encadré mémoire (✕ puis Annuler), dossiers réels (390 Go), lecture seule.
  Démo faite par script posé au-dessus de la forme (JB absent : pas de demande tapée dans Jarvis).
- **Vitesse de la recette** (demande du directeur, 18,5 s mesurées) : la photo était déjà en fond (outil rendu en
  0,07 s) ; le délai venait de Claude qui écrivait toute la recette dans l'appel d'outil AVANT de parler. Consigne de
  l'outil : annonce d'abord (« …, la fiche arrive »), puis l'outil, puis « Bon appétit ! » ; fiche courte (8 ingrédients,
  6 étapes). Mesuré avec Claude (forfait), cerveau réel : premiers mots 0,6-3,4 s (7,8 s avant), fiche à 3-6 s (00830b1).
- **Non vérifié** : le 14b appelle-t-il bien `fiche_recette` pour « une idée de repas rapide » (surtout en voix
  coupée, où on lui demande « une ou deux phrases ») ; photo ComfyUI 8189 (il était éteint) ; arrêt réel d'un programme
  de JB depuis l'encadré (testé sur un processus d'essai seulement).

## 0.44 — vitesse (20/12, 1 h 55) — détail et mesures dans `docs/AUDIT-VITESSE.md`
- Poussé jusqu'à 4671656 (branche ccr-4ebd9c8f-428bf3), installé dans C:\Jarvis. STABLE PAS avancé : banc
  Windows du 7c68139 en attente, lire les suivants avec `gh api` et avancer STABLE (« <sha> 0.44.0 », [skip ci]) au vert.
- Fait : jamais attendre un chargement (ordres directs sans modèle ; résident 4b toujours sur la carte ; 14b
  seulement s'il est chargé, préchargé en fond ; plus de processeur ni de 30b) ; liste d'outils fixe
  (`registry.SOCLE_LOCAL`, cache Ollama : 14b 7/7 à 0,4 s) ; contexte fixe 8192 ; annulation qui coupe la
  connexion (0,4 s au lieu de ~10 s) ; Whisper large-v3-turbo ; ordre reconnu en tête de phrase malgré le
  bavardage de la pièce ; nom d'outil jamais lu ; filtre de la pièce durci ; réponses courtes en voix coupée ;
  gros dossiers instantanés (cache) ; **priorité GPU haute de Jarvis face à ComfyUI** (`ressources.priorite_carte`).
- Banc d'étalonnage : `tests/banc_etalon.py mesure <étiquette> [tours]` puis `compare A B` (RAM, VRAM, ComfyUI
  notés à chaque phrase, justesse vérifiée ; résultats dans `data/banc-etalon.jsonl`). Fait sous charge le 20/12
  (« charge-20dec », « charge-prio-gpu »). **À faire demain avec JB : même banc PC libre (ComfyUI fermé),
  étiquette « libre-21dec », puis `compare charge-prio-gpu libre-21dec`** : c'est son point zéro.
- **RÈGLE DE JB (20/12, ferme) : Jarvis 100 % LOCAL.** Claude n'est qu'une colonne de comparaison, jamais une
  solution. Le relais « Claude pendant les générations ComfyUI » est COUPÉ par défaut (91e8165 ;
  `cerveau.claude_pendant_comfy: true` pour le rallumer) et `renfort_claude: false` dans son config.yaml.
  Le 14b ne sert JAMAIS pendant une génération (sinon 2 jetons/s, 43 s) : sous charge, c'est le 4b qui répond.
  Chantier : pousser la justesse du local sous charge (4b : 2 à 4 justes sur 7) ; banc `local-charge-20dec`.
- BANC CROISÉ (20/12, `tests/banc_croise.py`, résultats data/banc-croise.jsonl, tableau dans AUDIT-VITESSE.md) :
  sous charge 4b 50 % / 1 s, 4b+réflexion 63 % / 16 s, 14b 43 % / 2 s, 14b+réflexion 66 % / 15 s, 30b 64 % / 88 s,
  Claude (comparaison) 88 % / 7 s. Arrêter Jarvis pendant le banc (il décharge le 14b), le relancer après.
  À faire : passage PC LIBRE (mêmes commandes, étiquette libre-croise) ; 27B dense à proposer au téléchargement.
- 20/12 soir : banc à 3 passages (4b = 14b ≈ 48 %, entiers sur la carte : la charge ralentit, ne rend pas bête) ;
  correction (journal des ordres data/journal-ordres.jsonl, contrôle action par action, réflexion auto bornée) :
  4b 62 %, 14b 58 %, ~10 s par ordre complexe. Prochain : outils composés (trier_fichiers, ouvrir_avec VLC
  --start-time/--zoom, mail brouillon affiché puis « envoie »), puis banc PC LIBRE (JB doit fermer ComfyUI).
- Ouvert : Claude reste à 3,5-4,5 s par question (pas « immédiat ») ; recette 18 s à cause de la photo (signalé à
  la session rendu) ; Whisper a entendu « 17 fois 3 » une fois ; premier mot d'edge-tts 1,5-3 s.
- Deux chantiers lancés en parallèle le 20/12 (sessions à part) : rendu premium noir des réponses et artefacts
  (recette avec photo, RAM avec processus et bouton X, gros dossiers en barres) et apprentissage des applis
  (cartes UI Automation, ordres complexes). Paragraphe « applis » ci-dessous.

## Chantier « Jarvis apprend les applis » (20/12, 2 h 10, commit 071472b)
- **Apprentissage en fond** (`jarvis/cartes_applis.py`, lancé par core.py) : un fil lit le bouton gauche 20×/s
  (pas de crochet système, souris jamais ralentie) et demande à UI Automation l'élément cliqué ; un clic dans un
  menu déroulant ou une fenêtre ouverte juste après un clic garde ce clic comme **chemin** (« Nouveau projet » par
  « Fichier »). Relevé complet de la fenêtre de devant restée 1,5 s : un seul appel en cache (0,02-0,7 s), fil de
  priorité minimale, ≤ 1 toutes les 20 s, refait après 6 h, **sauté si RAM libre < 1 200 Mo ou processeur > 85 %**
  (remis à plus tard ; ce soir RAM à 99 % → seuls les clics sont notés). Rien de ce que JB tape ni du contenu des
  pages (navigateurs : seulement leurs propres boutons). Cartes : `data/cartes_applis/<appli>.json` (jamais
  poussées). Réglages : `apprentissage_applis: {actif, ram_min_mo, ecart_s, rafraichir_h}` (défauts dans le code).
- **Outil `piloter_appli`** (famille, pas dans SOCLE_LOCAL ; appelé aussi quand la demande nomme une appli apprise) :
  `faire` (le cerveau — local d'abord, `Brain.side` — fait un plan JSON depuis la carte + les éléments visibles,
  exécuté par les noms, 2 reprises, accord demandé avant Publier/Envoyer/Supprimer/payer), `carte`, `apprendre`
  (relevé + chaque menu de la barre ouvert puis Échap), `lister`, `etat`. `interface` suit aussi le chemin appris
  quand un élément n'est pas visible.
- **Cartographiées sur le PC de JB** : Bloc-notes (55 éléments, menus compris), NapBuild (29), Explorateur (60),
  Claude (appris seul pendant que JB s'en servait), Chrome, Edge. Applis réelles relevées (UserAssist) : Claude,
  Comfy Desktop, Edge, Chrome, Explorateur, Codex, Grok, NapBuild (= « AppBuild »), Pense-bêtes, Calculatrice, Paint.
- **Vérifié à l'écran** : « ouvre un nouvel onglet, écris Courses : pain, lait, beurre, puis sélectionne tout et
  mets-le en gras et en italique » dans le Bloc-notes → 5 étapes justes (cerveau local, 26,7 s ; plan 4b seul : 1 s).
  Tests : `tests/test_applis_apprises.py` (6) + toute la batterie verte.
- **Non vérifié / à faire** : rien de dit à la voix par JB lui-même ; NapBuild est à l'écran de premier lancement
  sur ce PC (choix de l'IA, essai 24,90 €/mois, « Claude Code manque ») → l'ordre « démarre un projet avec
  publication Google Play » attend que JB le configure (dépense : à lui) ; menus des applis Electron (pas de barre)
  appris seulement par ses clics ; 26 s par ordre = surtout le plan du 14b, à raccourcir (plan 4b + reprise 14b).

## État (0.43)
- **0.43 installée à la main dans C:\Jarvis le 19/12 à 23 h 40, retouchée jusqu'à 0 h 06** (commits 611f996, 86a0a26,
  220bca1 ; sauvegarde dans `C:\Jarvis\sauvegarde-avant-043`). `STABLE` est encore a72d60a (0.42) : **l'avancer à
  220bca1 « 0.43.0 » dès que le banc est vert** (en cours ce soir). Ne pas écrire data/version-installee.txt.
  Défauts vus dans data/console.log de JB et corrigés :
  - voix inaudible : Windows sortait sur la télé (Mi TV, HDMI) → sortie auto sur les haut-parleurs du PC
    (réglage `voix.sortie`, « parle sur les haut-parleurs / sur la télé ») ;
  - « mets-toi à jour » plantait la relance (Jarvis.bat recevait le chemin de l'installateur) → maj.py ;
  - réveil : plancher micro 350 → 120 (pièce à 10), « Jarvis » reconnu en milieu de phrase, bavardage avant
    « Jarvis » retiré de la demande ;
  - réponses de plusieurs minutes : 5 phrases dites au plus (reste affiché, « la suite ») ; `assistant.reponses: bref`
    mis dans la config de JB ; réponse en flux plus jamais redite en entier (apostrophes ’/') ;
  - écoute libre après réponse : 5 s après un ordre simple, 12 s sinon, délai réglé seulement après une question ;
  - « passe en local » refusé (« modèle pas téléchargé ») : Ollama chargé répondait en 3,4 s > délai 3 s → 12 s +
    dernière liste en secours. JB remis en **tout local** (data/reglages_voix.json, sauvegarde .avant-local.bak) ;
  - le modèle local écrivait ses actions en texte (« chercher_index "mails" » lu tout haut) → exécutées (`appel_ecrit`) ;
  - « ouvre mon dossier, mes téléchargements » parti au cerveau (44 s) → ordre direct ;
  - « affiche la RAM » : encadré VRAM + RAM avec qui occupe quoi (ComfyUI, Ollama, Jarvis…), 0,5 s.
  Mesuré chez JB après coup : réveil 18-270 ms, « quelle heure » 2,2 s aux premiers mots, local 14B 1,5-2,7 s.
  **Reste** : quand ComfyUI (Studio, 8188) génère, le local bascule sur le 4B puis recharge le 14B (34 s à froid) ;
  deux ComfyUI tournent (8188 Studio + 8189 Jarvis) ; non vu par JB lui-même : encadré RAM, fermeture à 5 s.
- **19/12, 18 h 35 UTC : `STABLE` = a72d60a (0.42.0)**, banc 50510673798 vert : autotest 52 / 52 sans échec,
  « Interface (forme animée) » 12 images en 0,9 s (étape encore longue, 12,9 s : la forme se construit lentement sur
  le banc depuis la 0.39/0.40, cause non trouvée). Validation 13 / 17 : essais 11 (Hermes, llama3.2:3b : fichier
  modifié mais mauvaise sortie) et 15 (changement de modèle : le modèle n'est pas en mémoire après 198 s, juste après
  les 759 s de l'essai 11) en échec, 6 et 7 non essayés. L'essai 15 passait sur 3949e7e : à surveiller au prochain
  passage (charge du banc ou vraie régression du choix de modèle ?). Contient la voix coupée (0.41), la 0.40, la 0.42.
  **Rien de la voix coupée n'a été vu sous Windows ni chez JB** (panneau de lecture, Ctrl+Alt+M).
- **Tour d'amélioration** (19/12 soir, session « vitesse et artefacts ») : bandeau Studio de l'encadré : bouton
  « Annuler » (deux clics) sur un travail en cours, « Relancer » sur un travail en erreur (API Studio
  `/jobs/<id>/cancel|retry`) ; « où en sont mes générations » / « mes générations » remet l'encadré devant
  (`studio_suivi.montrer`, appelé par `comfystudio.suivi`). Visionneuse vidéo vérifiée sur une vraie vidéo
  (InfiniteTalk 5 s). **test_core enfin vert sur le PC de JB** (64/64) : les 4 « échecs connus » étaient des défauts
  des tests (vrai Ollama du PC → `sans_ollama()`, fichier lu en cp1252, écran 150 %), pas de Jarvis.
  À savoir : `C:\Jarvis` est en retard sur ce dépôt (0.41 voix coupée, 0.42 générations) → JB doit lancer
  Mise-a-jour.bat pour tout avoir.
- **Banc Windows, 19/12 16 h UTC (session « conversation et gros modèle », qui a fait la voix coupée 0.41)** :
  `STABLE` est toujours 3949e7e (0.38.0) ; aucun passage vert depuis. Corrigé côté essais : version « 0.3 » en dur
  dans `test_interface_unique_0_34`, « Voix en flux » (première phrase dite en deux fois depuis la 0.39).
  **Reste rouge : « Interface (forme animée) »** sur f994b33 : 7 images en 0,9 s (15-20 avant), forme construite en
  5,4 s (instantané avant), fils en marche : seulement le serveur `artefacts`. La voix coupée n'ajoute rien à la
  construction ; soupçon non prouvé : la machine du banc reste chargée par l'étape d'avant (« Taille des dossiers et
  fiche visuelle » : encadré d'aperçu / pywebview resté ouvert ?). L'essai refait maintenant la mesure après 20 s
  et dit les deux chiffres. Essais 10 et 11 de la validation : instables (Hermes retombe sur llama3.2:3b).
  **Pour l'autre session : vérifier que l'autotest ne laisse pas le processus d'aperçu en marche.**
- **Bandeau des générations du Studio** (19/12 fin d'après-midi, demande de JB relayée par la session Studio) :
  `jarvis/studio_suivi.py` lit `GET /studio-api/jobs` (Studio 8190) toutes les 2,5 s s'il y a du travail, 20 s
  sinon, 30 s Studio éteint. En haut de l'encadré (`artefacts.html`, `GET /studio`) : une ligne par travail
  (vignette, nom, phase, barre, %, temps restant ≈), les finis gardés 10 min (`studio_app.fini_minutes`) ;
  clic sur un fini → image/vidéo dans l'encadré (Retour, Plein écran ↗, Studio ↗). L'encadré s'ouvre/se remontre
  à l'arrivée ou à la fin d'un travail, son « fini » (trois notes, `temoin`). Coupure : `studio_app.suivi: false`.
  Vu dans le navigateur intégré avec les vrais travaux (3 en file + 5 finis, vignettes, visionneuse) ;
  tests `tests/test_studio_suivi.py` (6) ; test_core : seulement les 4 échecs connus. **Non vérifié** : dans
  Jarvis lancé (fenêtre pywebview réelle, son de fin, vidéo).
- **Jarvis 0.42, variante « barre au-dessus de la forme »** (19/12, même demande de JB, faite en double par une
  session neuve sans accès au PC) : `jarvis/generations.py` — panneau Tk au-dessus de la forme + bandeau en haut de
  la fenêtre de Jarvis, une ligne par création (état, %, temps restant), bulle à la fin, clic = ouvrir. **Coupée
  par défaut** (`generations.actif: false`) pour ne pas doubler le bandeau de l'encadré ci-dessous (même place à
  l'écran, deux notifications). Détail : `SUITE.md` (« Version 0.42 »). Tests : `tests/test_generations.py` (6,
  contre `tests/faux_studio.py`), captures sur écran simulé, étape du banc Windows « Générations du Studio ».
  **Non vérifié** : contre le vrai Studio, sous Windows réel. **À trancher par JB** : garder le bandeau de
  l'encadré seul, ou activer cette barre (et couper `studio_app.suivi`). Banc Windows 0.42 à lire.
- **Jarvis 0.41 « voix coupée »** (19/12 après-midi, demande de JB ; fusionnée avec la 0.40 de l'autre session) : « mode muet » / « reparle », Ctrl+Alt+M, clic droit sur
  la forme ou icône de notification ; voix coupée = elle écoute toujours, répond par écrit dans un grand panneau
  à gauche de la forme (`widget.Lecture`). Détail : `SUITE.md` (« Version 0.41 »). Tests : 65 fonctions, tout passe.
  Panneau vu sur un écran simulé (Linux, Xvfb 1920×1080) : lisible, 680 px de large. **Non vérifié** : sous
  Windows (mise à l'échelle, place par rapport à la forme, raccourci Ctrl+Alt+M réel), rien sur le PC de JB.
  **Banc à lire ; vert → avancer `STABLE` (0.41.0).**
- **Jarvis 0.40 « vrai cerveau qui aide » (19/12, après-midi)** — JB : « mets toutes tes propositions en place ».
  Fait par 6 sous-agents en parallèle dans C:\Jarvis, regroupé, testé et poussé ici. Version 0.40.0.
  - **Ordres directs + carte du PC** (`carte_pc.py`, `direct.py`) : 615 dossiers/applis, mise à jour en fond, recherche
    floue (phonétique, distance d'édition, trigrammes, fréquence, alias appris) : « documant » → Documents,
    « snap built » → NapBuild. Plusieurs candidats → encadré « lequel ? ». Ordre direct mesuré à 6 ms. Nouveaux
    ordres : ouvrir/fermer, météo, capture, verrouiller, veille (confirmée), presse-papiers, recherche web, rappels,
    tâches, agenda, état machine. Encadrés météo/agenda/tâches/machine/choix. Ville météo : **Blainville-sur-Mer** (Manche,
    donnée par JB le 19/12) ; « quel temps fait-il » part en direct (données en 0,3 s). Ports marée : Pointe d'Agon.
  - **Second cerveau** (`second_cerveau.py`) : FTS5 bm25 + vecteurs `bge-m3` (Ollama, 1,2 Go téléchargé, accord de JB,
    calcule sur le processeur) sur mémoire, résumés, conversations, index ; fiches personnes/projets. ~50 ms.
    `local.est_index()` écarte les modèles d'index du choix du cerveau (bge-m3 était le plus petit installé).
  - **Mixte d'origine + témoin** (`brain.py`, `temoin.py`, `widget.py`, `hud.*`) : si la connexion Claude est faite,
    mixte sans demander (migration unique, marqueur `data/mixte_040.json`). Plus AUCUNE annonce orale de bascule :
    liseré cuivré quand Claude répond, ding montant vers Claude, deux notes descendantes au retour local
    (`temoin_sonore`, `temoin_volume`). Filtre « adressé » en conversation continue (`filtre_adresse`, `noms_tiers`) :
    127 vraies demandes gardées, phrases d'enfants du 19/12 rejetées, `[écoute] ignoré : …`. Agacement → « Pardon.
    J'avais compris : … Je reprends. » puis Claude. API pour les autres : `deleguer_claude`, `deleguer_local`,
    `deleguer`, `claude_autorise`, `signal_route`.
  - **Tâches longues** (`orchestre.py`, outils `lancer_tache_longue` / `tache_longue`) : plan, étapes sur disque
    (`data/orchestre.json`), reprise, contrôle et correction, images libres créditées, PDF par Edge sans fenêtre +
    page interactive dans `Documents\Jarvis\<sujet>`. Essai réel : « compostage en lasagnes », 123 s, PDF 4 pages.
    La consigne cite désormais `lancer_tache_longue` pour les documents de recherche.
  - **Intégrations** : `envoyer_fichier_telephone` (LocalSend v2 HTTPS, puis Telegram si configuré, puis page réseau
    local + QR, `qr.py` maison) ; `alertes.py` (forfait Claude 25/50/75/90 % semaine via `/api/oauth/usage` et le
    jeton local, jamais journalisé — lu à 24 % ; disque 50/20/10 Go ; température carte ; mails suivis ; silence
    22:30-08:00 ; réglable à la voix) ; mails suivis (étoile/libellé/important) avec brouillon dans l'encadré, envoi
    seulement sur clic ou « oui, envoie ». `mail.py` : port IMAP seulement si `JARVIS_IMAP_PORT`.
  - **« Crée-moi un outil »** (`applis.py`, `applis_lanceur.py`, outil `outil_perso`) : HTML généré par Claude (repli
    gros local), vérifié + CSP (aucun réseau), aperçu Installer/Modifier/Jeter, installé dans
    `%LOCALAPPDATA%\Jarvis\applis\<nom>`, icône Pillow, raccourcis Bureau + Démarrer (AppUserModelID propre).
    Essai réel (convertisseur de cuisine, 255 s) sur un Bureau factice.
  - **Voix** (`tts_neural.py`, `tts_serveur.py`, `.venv-voix` 3,3 Go + modèles HF 4 Go) : Pocket TTS (Kyutai, voix
    estelle, processeur, 1er son 0,84-0,90 s) et Chatterbox (le plus enjoué mais 4-6 s, 4,3 Go de carte). Mesure :
    pas nettement plus naturel qu'Edge → **Edge Vivienne reste par défaut** ; `tts: local_neural` pour estelle.
    Échantillons `data/essais-voix/neural/` : à faire écouter à JB. Clonage Pocket = accepter les conditions sur
    huggingface.co/kyutai/pocket-tts + `hf auth login`.
  - Aussi poussé : la retouche de photo déposée via le Studio (`comfystudio.retoucher`, faite par une autre session
    à 11 h ; core.py du dépôt l'appelait déjà).
  - Tests : les 7 fichiers 0.40 + artefacts + studio sans échec ; `test_core` 59 OK / 4 échecs connus du PC.
  - **Non vérifié** : rien n'a tourné dans Jarvis lancé (témoin, sons, filtre, alertes vocales, encadré de choix,
    tâche de plusieurs heures, reprise après redémarrage) ; vrai téléphone (multicast, pare-feu), vrai Gmail.
  - **JB doit** : écouter les voix ; installer LocalSend (même Wi-Fi, « Enregistrement rapide »
    activé) ; mot de passe d'application Gmail dans Paramètres → Clés.
  - Hors sujet vu : dans `.venv`, faster-whisper plante sur un chemin de fichier (`av.open metadata_errors`), micro
    non concerné.
- **Jarvis 0.39 « vitesse et artefacts » (19/12, 11 h 40)** — JB : « trop lent, est-ce le local ? », veut des artefacts
  visuels premium dans une petite fenêtre. Fait dans C:\Jarvis ET poussé (le dépôt a d'abord reçu l'intégration du Studio,
  restée hors Git, et C:\Jarvis les correctifs voix c867ac4 qui lui manquaient ; fusion à trois voies sans conflit,
  anciens fichiers du PC dans `sauvegarde-avant-039`).
  - **Cause de la lenteur, mesurée** : pas le local en soi. Modèle chargé sur la carte : 1er mot en 0,07–0,09 s (4b) /
    0,19 s (14b). Le temps part dans (1) le rechargement après chaque génération ComfyUI (`comfy_garde_la_main` vide la
    carte) : 4b froid 6,6–9,4 s ; (2) le 14b quand Comfy Desktop garde ~12 Go : débordement en mémoire partagée, 82 s
    au 1er mot (relecture à 104 jetons/s, écriture 24/s). Journal du matin : cerveau 21–56 s, Comfy générant sans cesse.
  - Corrigé : modèle préparé en fond dès que ComfyUI a fini (`ressources.comfy_a_fini`, avec la conversation en cours) →
    0,08 s mesuré au lieu de ~6,6 s ; outils dans un ordre stable, nouveaux à la fin (cache Ollama gardé) ; ligne
    `[ollama]` par réponse dans `data/console.log` (chargement / relecture / écriture, « FROID ») ; voix : premier
    morceau coupé à la virgule si la phrase dépasse 70 caractères (Edge : 1,4 s au lieu de 1,8–4,2 s) ; fin de phrase
    `fin_vad` 0,7 → 0,55 s (config.yaml du PC et défaut).
  - **Artefacts** : `jarvis/artefacts.py` + `artefacts.html` — UNE fenêtre « Jarvis · Aperçu » (Edge/Chrome --app,
    460×640, haut droite), mise à jour en direct, historique ‹ ›, rendu sombre premium fait par Jarvis (le modèle
    n'écrit plus de HTML). Genres : fichiers, classement, liens, html, attente. Branchés : outil `plus_gros_fichiers`
    (tous les disques fixes, un fil par disque, 4,8 s pour 731 000 fichiers, cache 30 min, parcours de fond 90 s après le
    lancement, pagefile mis de côté, blobs Ollama nommés, clic = Explorateur sur le fichier), ordre direct « les 5 plus
    gros fichiers (de mon PC) » / « qu'est-ce qui prend de la place », `taille_dossiers`, `afficher`, `chercher_web`
    (réglage `artefacts.recherche`). Vérifié à l'œil dans le navigateur intégré (attente → résultat, liens, ‹ ›).
  - **Encadré (demande de JB en cours de session : « pas trop gros, juste au-dessus de Jarvis, pas une page web, à la
    taille du contenu »)** : `jarvis/apercu.py`, processus à part avec **pywebview** (installé dans le .venv du PC,
    ajouté à requirements.txt) : sans bord ni barre de titre, coins arrondis, toujours devant, ne prend pas le clavier
    (le premier plan est rendu à la fenêtre d'avant), hors barre des tâches, 400 px de large, hauteur = contenu
    (au plus 2/3 de l'écran), posé au-dessus de la bulle et aligné sur son bord droit (`artefacts.ancre` donnée par
    widget.py, suit la bulle déplacée) ; croix = caché, revient au résultat suivant ; fermé avec Jarvis. Sans
    pywebview : repli Edge --app (avec barre). Vérifié sur le PC **hors de l'écran** (rien montré à JB) : styles,
    premier plan inchangé, 555 px logiques pour 5 fichiers, 188 pour un lien, capture du rendu conforme.
    Une fenêtre Edge d'essai s'était ouverte sur son écran pendant un test (11 h 22), fermée aussitôt ; les essais ne
    peuvent plus en ouvrir (`test_*` / `autotest` → jamais de fenêtre).
  - Tests : `tests/test_artefacts.py` 8/8 ; `tests/test_core.py` 59 OK / 4 échecs, tous liés au PC et hors de mes
    changements (rappels : lecture sans encodage ; local_first_0_32 et menu_mode : Ollama présent ; interface_unique :
    échelle d'écran) — la suite s'arrête au 1er échec, lancée en entier par un lanceur à part. Version 0.39.0,
    `STABLE` inchangé (pas de banc Windows lancé).
  - **Non vérifié chez JB** : Jarvis n'était pas lancé (il avait dit « au revoir » à 10 h 33) ; je ne l'ai pas relancé.
    À voir à la prochaine utilisation : lignes `[ollama]` (plus de « FROID » après une génération), fenêtre d'aperçu
    réelle sur son écran, coupure de la première phrase, fin de phrase à 0,55 s (coupe-t-elle trop tôt ?).
  - **JB (19/12, 11 h 45) : « ces décisions te reviennent, fais l'optimum partout (le plus rapide, le plus performant,
    le modèle le plus intelligent possible) »** — ne plus lui poser ce genre de question. Appliqué :
    - modèle gardé sans limite (`ollama_garde: -1`, 30 min avant : 1re réponse froide après une pause) ;
    - surveillance toutes les 8 s (20 avant) : ComfyUI repris plus vite ;
    - ComfyUI génère : un modèle qui TIENT à côté (≥ 700 Mo libres) reste sur la carte ; sinon il part et le 4b est
      préparé sur le PROCESSEUR si ≥ 4,5 Go de RAM libre (mesuré : préparation 56 s en fond, puis 1er mot 1,5–4 s,
      8 jetons/s) ; sinon comme avant (revient dès que ComfyUI a fini). Phrase dite : « ComfyUI génère : je réponds
      avec QWEN3 4B sur le processeur. » ;
    - grand modèle (30b-a3b) : règle inchangée (carte presque libre ET 6 Go de RAM libres) — en pratique jamais
      tant que Comfy Desktop garde ~12 Go de RAM (2,3 Go libres mesurés).
  - **Voix** : JB trouve Kokoro robotique, veut mieux, d'accord pour payer UNE fois, pas d'abonnement. Fait : voix
    Edge passée sur `fr-FR-VivienneMultilingualNeural` (nouvelle génération, gratuite, 1er son 0,99 s contre 1,12 s
    pour Denise). Échantillons dans `data/essais-voix/` (Denise, Vivienne, Rémy, Éloïse, Henri). Piste locale
    sérieuse, non faite (téléchargement de modèle = son oui) : Kyutai TTS (français natif, flux, ~220 ms annoncés,
    mais prend de la carte).
  - Vu au passage (pas corrigé) : Jarvis répond aux conversations de la pièce (enfants) en mode conversation continue.
- **Studio de création intégré (19/12, session « Intégrer le Studio »)** : `jarvis/cartes.py` (cartes de choix
  génériques au premier plan, clic / numéro / mot), outil `studio_app` (`jarvis/tools/comfystudio.py`), ordres
  directs « ouvre le studio », « quel LoRA ? », « où en est ma vidéo ? », « démarre ComfyUI ». Détail et non vérifié :
  `docs/STUDIO-INTEGRATION.md`. **Un seul studio** : photo glissée + consigne → passe par le Studio (galerie), ouverte
  à l'écran comme avant ; ancien chemin en secours (`core._route_studio`). Cartes sans flou (demande de JB).
  **Fait directement dans C:\Jarvis (pas de Git ici) : à reporter dans le dépôt.**
- **19/12 — JB : « elle écrit mais elle ne répond pas à la voix »** (session « Jarvis 0.38 — conversation »). Pas
  d'accès à son PC ni à son `data/console.log` : cause cherchée dans le code, DEUX défauts trouvés et corrigés,
  **non confirmés chez lui** :
  1. une demande ÉCRITE dans la fenêtre n'était dite que si la case « à voix haute » était cochée (décochée
     d'origine). Maintenant dite d'origine ; son choix n'est gardé que s'il touche la case (`lecture_choisie`
     dans `data/interface.json`).
  2. la note de changement de modèle ajoutée le 18/12 au soir (« (La carte graphique est prise par ComfyUI… ) »)
     faisait commencer la réponse par « ( » : la fenêtre ne la lisait pas (test prévu pour « (interrompu) »), et à
     la voix la réponse était redite en entier. La note passe maintenant par le flux, la fenêtre ne saute plus
     que « (interrompu) ».
  Si elle reste muette quand il PARLE (micro) : il faut son `data/console.log` (lignes `[voix]`, `[local]`, `[délai]`).
  **Banc (19/12, 6 h 30 UTC)** : depuis le 18/12 au soir, 7 passages rouges. Causes corrigées : (a) mon test
  `test_conversation_gros_0_38` perturbé sous Windows par le choix de modèle et par un préchauffage laissé en fond ;
  (b) l'étape d'autotest « carte graphique » vérifiait l'ancienne règle (elle suit maintenant : seul le ComfyUI
  de Jarvis, `creation.port_jarvis`, est vidé). Passage 50445142646 (3949e7e) : tests unitaires OK, autotest
  50 / 51, validation 14 / 17 ; seul échec : « Hermes : tour complet » en délai (902 s, petit modèle du banc sur
  2 cœurs, déjà vu et jugé passager en 0.35). **Relance du 19/12 (6 h 34 → 7 h 33 UTC) : passage 50445142646 VERT sur 3949e7e ; le délai Hermes était bien
  passager. `STABLE` = 3949e7e (0.38.0) depuis le 19/12, 7 h 50 UTC : JB peut dire « mets-toi à jour » (ne fait plus
  reculer son PC). Toujours non confirmé chez lui : la voix qui répond.**
- **Jarvis 0.38 « conversation et gros modèle »** (18/12, retour de JB : réponses de 4 mots, refus de demandes
  simples, téléchargements ratés, veut un 27-32 milliards). Détail : `SUITE.md` (« Version 0.38 »).
  - Cause des refus trouvée dans le code : les 90 outils (≈ 50 000 caractères) débordaient la fenêtre de 16 384
    jetons du modèle local, Ollama tronquait en silence. Le modèle local reçoit maintenant un socle + les outils
    que la demande évoque ; conversation et résultats tenus dans la fenêtre.
  - Réponses développées d'origine (`assistant.reponses: conversation`), « réponds plus longuement » / « sois
    bref » à la voix, tout est dit (plus de plafond de 3 phrases en conversation), réponse locale dite en flux.
  - `telecharger` accepte une page et en renvoie les fichiers.
  - Profil « gros » : « installe le gros modèle » ou `Installer-gros-modele.bat` (≈ 42 Go, mesure, garde le
    meilleur, l'active s'il tient 12 jetons/s). Débit attendu d'un 27 milliards 4 bits sur 16 Go : 4 à 10
    jetons/s (estimation, non mesurée) ; `bonsai-2:27b` (8,3 Go) tient en entier.
  - Tests : 63 fonctions, tout passe. **Banc Windows (passage 50362596417, 0160a52) : autotest 51 / 51 sans
    échec, validation 15 OK / 17** (6 et 7 non essayés : pas de modèle abliterated, pas de clé Brave ; 10 et 11
    passent maintenant). Mesuré sur le banc : consigne + 29 outils du socle = 5 871 jetons lus (fenêtre 16 384) ;
    par règle de trois, consigne + 90 outils ≈ 16 000 jetons, soit la fenêtre entière avant même la conversation.
    La mesure directe « tous les outils » n'a pas tourné (l'étape « Cerveau local » s'arrête avant, sur
    l'avertissement connu : qwen3:1.7b n'appelle pas l'outil). **`STABLE` = 0160a52 (0.38.0) : JB dit « mets-toi à jour ».**
  - **Non vérifié** : rien sur le PC de JB (ni le débordement constaté dans son `data/console.log`, ni la qualité
    des réponses de son modèle abliterated avec la nouvelle consigne, ni le flux local à la voix, ni les trois
    candidats « gros », jamais téléchargés) ; le choix d'outils par mots-clés peut manquer un outil sur une
    demande inhabituelle (le modèle peut alors l'appeler par son nom s'il le connaît).
  - **À demander à JB** : son `data/console.log` après quelques demandes (lignes `[local]`, `[honnete]`), et
    `data/local-rapport.txt` après « installe le gros modèle ».
- **18/12, 13 h : STABLE avancé sur 510ff2f** (banc Windows réussi sur ce commit) : contient la fusion des retouches
  du PC de JB (glisser-déposer sur la goutte, recettes ComfyUI, outils calcul et Civitai), le mode local repris
  d'office et le menu du clic droit « Mode » / « Modèle local ». Le commit suivant (264c891, ComfyUI sans conflit
  avec Comfy Desktop) est en cours d'essai : avancer STABLE s'il passe. La session locale du PC « IA locale
  intégrée à ComfyUI » travaille dans le dossier de JB et pousse sur la branche : ne pas écraser son travail,
  tirer avant tout commit.
- **Installation en un clic (18/12, demandée par JB, excédé par les zips à déplacer)** : `Jarvis-Installer.bat`,
  un seul fichier. Il lit `STABLE` (« <commit> <version> » = version validée sur le banc), télécharge ce commit,
  pose les fichiers en gardant `data`, `.env`, `config.yaml`, installe Python/bibliothèques si besoin, refait
  l'icône du Bureau, lance Jarvis. Dossier : celui du fichier s'il contient Jarvis, sinon celui de l'icône
  existante, sinon `%USERPROFILE%\Jarvis`. « Mets-toi à jour » / « es-tu à jour » (`jarvis/maj.py`) ; annonce
  d'une version neuve au lancement. **Règle : ne plus envoyer de zip ; après un banc vert, mettre le commit
  dans `STABLE` (push `[skip ci]`) et JB dit « mets-toi à jour ».** Fichier envoyé à JB le 18/12.
  - Vu sur le banc (passage 50281238514) : dossier neuf installé, diagnostic, « déjà à jour », mise à jour forcée
    qui garde `config.yaml`. **Pas vu** : le lancement final, l'arrêt d'un Jarvis en marche, Python absent
    (winget), le PC de JB. `STABLE` = 0.36 (04192a2) tant que la 0.37 n'a pas un banc vert.
- **Jarvis 0.37 « finitions »** (lot H6) : codée (détail `SUITE.md`, « Version 0.37 »). **Banc : 1er passage
  46 / 51** — l'étape « Services » arrêtait le vrai Ollama en plein autotest, machine saturée ensuite (4 échecs
  en cascade : PowerShell, pilotage, réglages, animation). Corrigé (panne simulée ; relance réelle essayée dans
  l'étape du banc « Ollama relancé tout seul ») ; lanceur de session : délai 90 s et processus gourmands nommés.
  **Verdict (passage 50294852799, 510ff2f) : autotest 51 / 51, installation en un clic réussie.** Validation
  13 OK / 17 : essais 10 et 11 en échec (petit modèle du banc llama3.2:3b, n'écrit pas le fichier via Hermes),
  6 et 7 non essayés (pas de modèle abliterated, pas de clé Brave). `STABLE` avancé sur 510ff2f. Banc : un passage
  en cours n'est plus annulé par un push (`cancel-in-progress: false`). **Reste : `Validation.bat` sur le PC de JB
  (essais 6, 7, 10, 11 avec ses modèles), lancement réel par l'installateur jamais vu.**
- **Retour de JB le 18/12 (matin), corrigé après la 0.37** : il tournait DÉJÀ en local avec un modèle abliterated ;
  le zip a écrasé son `config.yaml` et l'a remis en forfait avec un modèle Qwen 3.5 non installé (« passe en mode
  local » refusé). Corrigé : `auto` = local dès qu'Ollama a un modèle (`config._auto_choice`), les profils
  reprennent un modèle déjà présent dans Ollama (`local.adopt`), et **clic droit sur Jarvis → « Mode » (tout local /
  mixte / Claude) et « Modèle local »** (liste des modèles d'Ollama), appliqués tout de suite sans relancer
  (`Core.set_mode`, `Core.set_model`), aussi dans l'icône de la zone de notification. Menus non essayés sur un
  vrai Windows avec une souris. **JB ne veut ni toucher à `config.yaml`, ni régressions, ni longues explications.**
  `Jarvis-Installer.bat` ne remplace plus `config.yaml` (voir ci-dessus).
  Les sessions ouvertes par `create_session` n'apparaissent pas dans sa liste de gauche : il s'en plaint ; lui
  donner les liens, ou passer par une carte « tâche suggérée ».
- **Jarvis 0.36 « vibe coding »** (18/12, lot H5 de la mission) : détail dans `SUITE.md` (« Version 0.36 »),
  README (« Créer des logiciels en parlant : les projets ») et `docs/VIBE.md` (Hermes seul ou OpenCode : Hermes
  seul, contrôlé par Jarvis ; à rouvrir après les essais chez JB).
  - Espace par projet (`jarvis/projets.py`) : dossier `Documents\Jarvis\projets\<nom>`, Git (version avant et
    après chaque travail, retour en arrière sans perte), historique et mémoire dans `.jarvis/` du projet,
    conversation Hermes à part par projet.
  - Créer / lancer / tester / corriger : Hermes écrit, **Jarvis lance lui-même les tests et le programme** et
    redemande une correction avec la vraie erreur (2 au plus) ; le constat dit vient du code de retour.
  - Reprise à la voix : projet ouvert → « ajoute… », « corrige », « dans le projet X, … » ; sans IA : « lance-le »,
    « lance les tests », « reviens en arrière », « où en est le projet », « ouvre / ferme le projet », « ouvre le
    projet dans VS Code ». Projet existant : « adopte le dossier … ».
  - Blender par script : outil `blender` (trouve Blender, exécute un script bpy sans fenêtre, relève les fichiers).
  - Fenêtre : projet ouvert affiché (📁). Outils : `projet`, `blender` (86 outils).
  - **Banc 0.36 : 49 / 49 sans échec** (passage sur a22a4f7 ; un seul avertissement, connu : le petit modèle du
    « Cerveau local » n'a pas appelé l'outil). Vu pour de vrai sous Windows : projet complet avec agent simulé
    (Git, test en échec vu, correction, retour en arrière) ; **vrai Hermes 1.0.7** (petit modèle du banc) qui
    écrit `bonjour.py` dans le projet en 90 s, lancé par Jarvis (« Bonjour JB »), 2 versions Git ; **vrai
    Blender 5.3** (cube créé, .blend et STL, relu, script faux signalé). Le passage d'avant donnait 47 / 49
    (icône de notification, texte en direct) : l'essai « projet réel » laissait la machine chargée ; corrigé
    dans l'autotest seulement. **Zip 0.36 envoyé à JB.** Pas vu : un vrai logiciel de plusieurs fichiers écrit
    par Hermes avec un gros modèle, la voix sur un projet, rien sur le PC de JB.
- **Jarvis 0.35 « voix naturelle »** (18/12, lot H4 de la mission) : détail dans `SUITE.md` (« Version 0.35 »)
  et README (« Voix naturelle »). Module nouveau `jarvis/ecoute.py`.
  - Conversation continue d'origine (`voix.conversation: continue`, veille après 45 s de silence ou « merci ») ;
    `suivi` rend l'ancien comportement ; bascule à la voix (« mode conversation »).
  - Pauses tolérées selon la longueur (`pause_longue` 2,5 s à partir de 12 s de parole), phrase en suspens
    attendue et recollée, longue demande (« écoute-moi jusqu'au bout » … « à toi »), prise de parole jusqu'à 300 s.
  - Appui-pour-parler : Ctrl droite tenue (`voix.appui_parler`), ou bouton 🎙 de la fenêtre tenu.
  - Dans la fenêtre : ce qu'il dit s'écrit pendant qu'il parle, la réponse pendant qu'elle s'écrit (Claude
    seulement ; un modèle local répond d'un bloc), pastille « ● à l'écoute ».
  - Sa voix : `voix.volume`, « parle plus fort / moins fort / plus vite / plus lentement », écran Voix complété.
  - Raccourcis posés par Windows (`RegisterHotKey`) : **Ctrl+Alt+Espace enfin vérifié sur le banc** avec de
    vraies touches (range puis remontre la fenêtre).
  - **Banc 0.35 : deux passages, 45 / 46 chacun, pas le même échec.** Passage 1 : seul le contrôle de l'essai
    vocal a échoué (Whisper a écrit « défacturé »), Hermes OK. Passage 2 (même code de Jarvis) : « Voix
    naturelle » OK, mais l'étape Hermes a dépassé ses 15 minutes (petit modèle du banc sur 2 cœurs ; elle
    passait au passage 1 et en 0.33 / 0.34 : jugé passager, **non repassé**). Pour de vrai sous Windows :
    longue demande de 12 s avec 1,4 s de pause entendue d'un seul tenant ; ordre court conclu en 0,8 s ;
    appui-pour-parler avec 2,2 s de silence sans coupure ; touche F9 réellement enfoncée (frappe brève ignorée,
    appui et relâchement vus) ; Ctrl+Alt+Espace range puis remontre la fenêtre. **Non confirmé par le banc :
    la phrase en suspens** (Whisper a rendu « Ouvre le dossier défacturé. », pas de « et » final : la reprise
    n'a pas eu lieu ; prouvée seulement par les tests). Texte en direct : premier affichage après 6,2 s avec
    `small` sur 2 cœurs (chez JB : petit modèle `base` ou carte, à mesurer). Zip 0.35 envoyé à JB le 18/12.
- **Jarvis 0.34 « interface unique »** (18/12, lot H3 de la mission) : détail dans `SUITE.md` (« Version 0.34 »)
  et README (« L'interface »).
  - Une seule fenêtre (`jarvis/hud.py`, `hud.html`) à trois niveaux : carte compacte, conversation (historique,
    conversations multiples, pièces jointes, choix du modèle, micro, réponses à voix haute), travail (actions,
    fichiers, code, erreurs, progression, bouton Arrêter). La goutte reste la forme ; l'anneau de l'ancienne
    grande fenêtre est supprimé.
  - `jarvis/conversations.py` (un fichier par conversation, reprise du fil par `core.preface`),
    `jarvis/fenetre.py` (niveaux, premier plan, masquer, icône `pystray`, raccourci Ctrl+Alt+Espace),
    `jarvis/coffre.py` + outil `api_externe` (clés chiffrées par Windows, API ajoutées sans toucher au code).
  - Acquis H2 branchés : événements de Hermes dans la vue travail, arrêt par le bouton, question ouverte de
    Hermes posée à la voix ou à l'écran (`core.question`), sans réponse = « décide toi-même ».
  - Clic sur la goutte = ouvre la fenêtre (`interface_options.clic: parler` rend l'ancien comportement).
  - **Banc 0.34 : 45 / 45 sans échec** (2 passages). Pour de vrai sous Windows : fenêtre Edge ouverte et
    connectée en 3 s, trois niveaux (écran du banc 1024×768 : le niveau travail est borné à l'écran), premier
    plan, rangée puis remontrée, icône dans la zone de notification et son menu, clé chiffrée par DPAPI et
    relue ; captures dans `docs/apercu/jarvis_*.png`. **Non vérifié sur le banc : le raccourci Ctrl+Alt+Espace**
    (les touches simulées n'y déclenchent pas la bibliothèque `keyboard` ; même bibliothèque que Ctrl+Alt+J).
    Avertissement sans rapport, déjà là en 0.33 : le petit modèle du banc n'appelle pas l'outil. Zip 0.34
    envoyé à JB le 18/12.
- **Jarvis 0.33 « pont Hermes »** (18/12, lot H2 de la mission) : détail dans `SUITE.md` (« Version 0.33 »),
  README (« Tâches complexes : Hermes Agent ») et `docs/HERMES.md` (API relevée dans le code de Hermes 1.0.6).
  - `Installer-hermes.bat` (`outils/installer_hermes.py`) : variante 64k du modèle de `hermes.profil` (ou
    `--modele`), installateur officiel de Hermes, réglage sur Ollama, clé locale, outils de Jarvis déclarés,
    passerelle lancée et relancée à l'ouverture de session, essai réel → `data/hermes-rapport.txt`.
  - `jarvis/hermes.py` : API runs (lancer, flux d'événements, arrêter, accord), état, routage.
  - `jarvis/mcp_serveur.py` : outils de Jarvis offerts à Hermes (23 d'origine, `hermes.outils`), clé exigée,
    accord toujours demandé pour un outil délicat.
  - Routage : ordre direct → Hermes si travail à construire ou « demande à Hermes de… » → sinon cerveau (qui a
    l'outil `confier_a_hermes`). Hermes absent ou arrêté : le cerveau répond. « Stop » arrête le travail.
  - Jamais en ligne sans un oui : si la configuration de Hermes vise autre chose qu'une adresse locale,
    question avant chaque envoi.
  - **Banc 0.33 : 43 / 43 sans échec** ; pour de vrai : Hermes 1.0.6 installé (6 min), passerelle, réponse,
    outil de Jarvis appelé par Hermes, arrêt en route, avec `qwen3.5:2b-64k` sur processeur (160 s par tour).
    Zip 0.33 envoyé à JB le 18/12.
- **Jarvis 0.32 « local d'abord »** (18/12, lot H1 de la mission) : détail dans `SUITE.md` (« Version 0.32 »)
  et README (« Faire tourner Jarvis en local »).
  - `fournisseur: auto` : installation neuve = locale (Ollama) ; **l'installation de JB reste sur le forfait**
    (traces dans `data/`, choix gardé dans `data/cerveau_auto.json`), Jarvis lui propose le local une fois au
    lancement ; « passe en mode local » est refusé sans rien changer si Ollama ou le modèle manquent.
  - Jamais Claude sans un oui : `renfort_claude: false` ; en `mixte`, question avant chaque relais ; le modèle
    ne peut pas s'autoriser Claude seul ; missions de fond refusées en tout local.
  - Profils generaliste / abliterated / developpement / rapide (`cerveau.profils`), changés à la voix sans
    relancer (« passe en mode développement »), un seul modèle chargé à la fois.
  - Vérification d'Ollama au lancement (relance du service, modèle présent, message clair), diagnostic par profil.
  - `Installer-local.bat` → `data/local-rapport.txt` (8 candidats, environ 48 Go, variantes 64k, mesures).
  - Banc Windows : Ollama 0.40.23 installé pour de vrai, `qwen3:1.7b` sur le processeur : script en mode court
    OK (premier mot 2,4 s, 25 jetons/s, appel d'outil oui, variante créée et chargée), service relancé seul OK,
    autotest « Cerveau local » OK (réponse, vrai appel d'outil par `OllamaBrain`, changement de profil,
    déchargement). Avec la consigne et les 81 outils de Jarvis, ce petit modèle sur 2 cœurs ne répond pas en
    4 minutes : normal sans carte, **à mesurer chez JB**. **Banc 0.32 : 42 / 42 sans échec**
    (au passage précédent, « Bloc-notes » avait échoué une fois pendant que le modèle occupait les 2 cœurs :
    passager, à surveiller). Zip 0.32 envoyé à JB le 18/12.
- **Jarvis 0.31** (17/12, soir) : lancement d'un logiciel refait après « lance NapBuild » raté chez JB (entendu
  « une app build », très long, « c'est fait » sans rien) : catalogue des logiciels en mémoire, nom écorché
  rapproché, recherche bornée sur le disque puis mémorisée, vérification qui ne ment plus, « lance une … » en
  direct. Détail : `SUITE.md` (« Version 0.31 »). Banc Windows 0.31 : 42 / 42 sans échec (Bloc-notes
  ouvert et vérifié pour de bon, 188 logiciels au catalogue). Avertissement utile : sur sa seule voix, le guet de
  coupure a une fois « entendu » Jarvis → le mot « Jarvis » n'est plus soufflé au modèle pendant ce guet (corrigé
  après le banc, non repassé). Zip 0.31 envoyé à JB le 17/12.
- **Jarvis 0.30** (17/12) : coupure à la voix pendant qu'il parle ou travaille (« stop », « arrête », « non… »,
  « laisse tomber », « t'embête pas » = se tait et abandonne ; « tais-toi », « chut », « Jarvis » = se tait),
  enchaînement sur la suite de la phrase sans mot de réveil, filtre d'écho, réglages `voix.coupure`
  (true | fort | false), `coupure_sensibilite`, `coupure_mots` ; réponses dites limitées à 3 phrases
  (`phrases_max`, « la suite » dit le reste). Détail : `SUITE.md` (« Version 0.30 ») et README (« Lui couper la parole »).
  Second volet le même jour (JB : « il dit toujours c'est fait, réfléchit 15-20 minutes, tourne en rond ») :
  délai de 90 s par demande, refus du même appel d'outil répété, plus de « C'est fait » seul, redemande dans le
  doute, travaux longs et compétences proposées **coupés par défaut**, `effort: medium`, `fin_vad: 0.7`, demande
  avec « Jarvis » non tronquée. Diagnostic fait sans ses journaux : la vraie cause reste à confirmer.
  Banc Windows 0.30 : 42 / 42 sans échec (44 étapes, 2 avertissements : Ollama absent ; « coupure avec de vraies
  voix mêlées » = 8 mots sur 10 entendus avec le modèle principal `small`, 1 s en moyenne, aucune coupure
  spontanée ; ratés : « stop » et « tais-toi » à écho fort). Essais écartés : souffler les mots au modèle
  (invente « Arrête. »), petit modèle `base` (5/10), fenêtre entière sans repérage du début (se coupe seule).
  Zip 0.30 envoyé à JB le 17/12.
- Version précédente, 0.29 :
  Jarvis 0.29 sur la branche `ccr-4ebd9c8f-428bf3`, zip envoyé et installé chez JB le 17/12.
  Banc Windows 0.29 : 42 étapes, 40 sans échec, 0 échec, 2 ignorées (« Claude répond » : pas de forfait ; Ollama absent).
  Mesures du banc (processeur, sans carte) : Piper fabrique 4,1 s de voix en 0,12 s ; détecteur de fin de phrase
  décide en 2 ms ; ordres directs reconnus en 1 ms ; rappel automatique en 1 ms ; première phrase en flux dite
  0,66 s après le premier mot (Edge, par Internet).
- 0.29 = plan vitesse (lots V1, V3, V2, K1, V4, V5), détail dans `SUITE.md` (« Version 0.29 ») et le README
  (« Vitesse : où part le temps »). Tout ce qui dépend du matériel a un repli ; les PC d'attente gardent
  Whisper `small` sur le processeur et la voix Edge.
  - V1 : `whisper_device: auto` → carte NVIDIA avec `large-v3-turbo` (essai de transcription au chargement,
    repli processeur si CUDA manque) ; `requirements-carte.txt` (cuBLAS, cuDNN 9) installé par install.bat /
    Mise-a-jour.bat si `nvidia-smi` répond ; faisceau 1 sous 6 s ; fin de phrase par Silero après 0,5 s
    (`fin_vad`, repli `silence_fin` 1,3 s) ; ligne `[chrono]` par demande dans `data/console.log`.
  - V3 : `jarvis/direct.py`, ordres directs sans IA (volume, lecture, heure, date, minuteur, « retiens que »,
    liste, logiciel connu par son nom exact, procédure apprise sans paramètre, « encore ») ; doute ou échec →
    cerveau ; le cerveau est mis au courant à la demande suivante. Réglage `ordres_directs`.
  - V2 : réponse dite en flux (`include_partial_messages`, `SentenceFeed`, `Speaker.say_stream`), réglage
    `voix.flux`. Marche aussi quand Claude prend le relais en mode mixte.
  - K1 : rappel automatique avant chaque demande au cerveau (`souvenirs.recall_block`), réglage `rappel_automatique`.
  - V4 : voix locale Piper au choix (`voix.tts: piper`, repli Edge puis Windows), `requirements-voix-locale.txt`.
  - V5 : mode mixte avec aiguillage (le riche droit à Claude), Ollama gardé chargé, sans réflexion cachée, fenêtre 16 k.
- 0.28 = lot d, travaux longs (`jarvis/tools/travaux.py`) : plan en étapes numérotées (12 au plus) gardé dans
  `data/travaux.json` ; fil discret (60 s après le lancement, puis toutes les 15 s) qui exécute une étape à la
  fois par `core.ask(..., note=False)` quand Jarvis est au calme (45 s sans demande) ; chaque étape finit par un
  verdict (« ÉTAPE RÉUSSIE / ÉCHOUÉE / ACCORD NÉCESSAIRE ») contrôlé (pas de verdict ou aucun outil abouti =
  raté ; 2 ratés = bloqué et annoncé) ; état écrit après chaque étape, reprise annoncée au lancement ; garde
  dans le registre (`runtime.garde`) : pendant une étape, les outils délicats (supprimer, e-mails, PowerShell,
  logiciels, fermer, imprimer, éteindre, téléphone, et tout outil dont la confirmation répond) sont refusés
  tant qu'il n'a pas dit oui ; limite de 40 étapes par jour. Outils `lancer_travail` et `travaux` (etat, pause,
  reprendre, accord, passer, annuler, couper, activer). Réglage `travaux`. Les missions de fond restent à part
  (second agent dans un dossier, non reprises après un arrêt).
- 0.27 = lot c, index du PC (`jarvis/tools/index.py`) : base locale `data/index.db` (SQLite FTS5, recherche
  simple de secours si FTS5 manque) ; fichiers des dossiers suivis (nom toujours, texte des txt, md, csv, pdf,
  docx, xlsx, odt par extrait de 12 000 caractères) et e-mails de la boîte de réception (180 jours, 400 par
  passage, par IMAP) ; fil discret (2 min après le lancement, puis toutes les 6 h, seulement ce qui a changé, en
  pause pendant une demande) ; aucun appel au cerveau ; exclusions : dossiers système et cachés, dossier de
  Jarvis, noms et lignes qui ressemblent à un secret. Outils `chercher_index` et `index_pc` (etat, actualiser,
  vider, couper, activer). Réglage `index` (actif, dossiers, mails, mails_jours, taille_max_mo).
- 0.26 = lot b, compétences proposées (`jarvis/tools/competences.py`) : le registre relève les appels d'outils
  de chaque demande (`runtime.suivi`) ; une demande à 2 outils ou plus, sans erreur, non couverte, est mise de
  côté (`data/a_apprendre.json`) ; au calme, `Brain.side` juge si elle vaut d'être gardée, la nomme et désigne
  les paramètres (les étapes restent celles exécutées, jamais réécrites) ; question dite une fois
  (`core.notify`), au plus une toutes les 4 h, jamais la même (`data/propositions.json`) ; outil
  `proposition_procedure` (garder / refuser / voir). Réglage `competences_automatiques`.
- 0.25 = lot a du « deuxième cerveau », mémoire longue automatique (`jarvis/tools/souvenirs.py`) :
  faits datés et classés dans `data/memoire.json` (ancien format relu tel quel, doublons refusés) ; après 90 s
  de calme, les échanges sont relus par un appel à part (`Brain.side`, haiku sur le forfait) qui retient les
  faits durables et écrit le résumé du jour dans `data/resumes/` ; outil `se_souvenir` (faits, résumés, bilans,
  contacts, agenda, tâches, procédures, journal complet, ou une journée). Réglage `memoire_automatique`.
- JB n'a encore installé aucune version après la 0.19. Il a deux PC d'attente (8 Go, et 16 Go avec grand
  écran et mise à l'échelle) ; le nouveau PC (RTX 5070 Ti) est là ou imminent, pas encore en service (JB, 16/12).

- Après la 0.24 (poussé, pas encore dans un zip) : recherche web par l'API Brave si `JARVIS_BRAVE_CLE` est dans
  `.env`, sinon DuckDuckGo puis Bing comme avant. Essayée ici avec la vraie clé de JB : elle répond. Il lui
  reste à la coller dans le `.env` de son PC. Ne jamais la mettre dans le dépôt.

- 17/12 : JB est sur le nouveau PC ; zip 0.29 envoyé, installation en cours chez lui. Forme : il **garde la
  goutte** (anneau, lucioles et gélule écartés, ne pas les reproposer).

- 17/12 : Jarvis 0.29 installé et lancé sur le nouveau PC, en mode `forfait`. JB veut à terme du tout-local
  (Ollama expliqué, pas encore fait chez lui). **Demande ouverte : couper Jarvis à la voix pendant qu'il parle**
  (« stop », « arrête », « non », « t'embête pas ») ; aujourd'hui seul Ctrl+Alt+J le fait taire. Il le trouve
  aussi trop bavard (longues phrases). → **fait en 0.30**, à essayer chez lui.

## Non vérifié chez JB (à confirmer par son `data/console.log` et `data/autotest.txt`)
- **Projets (0.36)** : jamais essayés avec un modèle capable. Tests et banc : la mécanique (dossier, Git, tests,
  correction, retour en arrière) est réelle, mais l'agent est simulé ou tenu par le tout petit modèle du banc.
  À voir chez lui, avec le modèle du profil choisi : Hermes travaille-t-il bien dans le dossier du projet (l'API
  de Hermes n'a pas de « dossier de travail » par demande : le chemin est donné dans la consigne) ; écrit-il
  `.jarvis/commandes.txt` (sinon Jarvis devine : Python, npm, page HTML) ; écrit-il un test ; les corrections
  aboutissent-elles ; durée d'un vrai logiciel (délai `hermes.delai_max` 30 min par travail) ; un programme à
  fenêtre est-il bien lancé et laissé ouvert ; « ajoute… » pris à tort pour une suite du projet (sinon
  `projets.suite: false` ou « ferme le projet ») ; Git for Windows présent (ligne « Projets » du diagnostic) ;
  VS Code / Android Studio trouvés. Blender : trouvé tout seul chez lui ? (sinon `blender.chemin`) ; rendu d'image
  non essayé (le banc n'a pas de carte) ; Hermes pense-t-il au script sans fenêtre.
- **Voix naturelle (0.35)** : jamais essayée avec un vrai micro. Banc : vraies phrases de synthèse, vrai Whisper
  (`small`, processeur), vrai détecteur de voix, sans micro ni enceintes. À voir chez lui : la conversation
  continue prend-elle la télé ou une autre personne pour une demande pendant les 45 s (sinon baisser
  `conversation_veille` ou `conversation: suivi`) ; s'entend-elle elle-même en conversation ouverte ; la patience
  (2,5 s après une longue phrase) est-elle trop lente ou encore trop courte ; Ctrl droite tenue sur son clavier
  (et pas de déclenchement quand il s'en sert pour un raccourci) ; bouton 🎙 tenu ; texte en direct sur sa carte
  (grand modèle) : délai et justesse ; réponse mot à mot avec le vrai Claude (ici : morceaux simulés) ;
  volume de la voix avec Edge et Piper ; Ctrl+Alt+J posé par Windows (seul Ctrl+Alt+Espace a été essayé).
- **Interface unique (0.34)** : jamais vue sur son PC. Le raccourci Ctrl+Alt+Espace n'a marché que sur le banc (0.35), pas encore chez lui. Essayée ici dans Chromium avec un faux cerveau, et sur le
  banc Windows (vraie fenêtre Edge, sans cerveau Claude). À voir chez lui : ouverture par clic sur la goutte,
  par l'icône près de l'horloge (peut être rangée par Windows dans « icônes masquées ») et par Ctrl+Alt+Espace ;
  tailles des trois niveaux avec sa mise à l'échelle et son grand écran ; premier plan ; lisibilité ; vue travail
  avec le vrai cerveau et le vrai Hermes (les actions s'affichent-elles, l'arrêt arrête-t-il vraiment) ;
  question ouverte de Hermes (jamais produite par un vrai Hermes : noms de champs supposés d'après la
  documentation) ; réponses à voix haute d'une demande écrite pendant que le micro écoute ; reprise d'une
  ancienne conversation avec le vrai cerveau ; pièces jointes pdf / images ; clés déplacées de `.env` vers le
  coffre (elles disparaissent de `.env` : normal) ; une vraie API ajoutée (seul un faux serveur a été appelé).
- **Hermes (0.33)** : rien n'est installé chez lui. À faire par JB : `Installer-local.bat` (rapport → choix des
  modèles), puis `Installer-hermes.bat`, et renvoyer `data/hermes-rapport.txt`. Jamais essayé pour de vrai,
  même sur le banc : une demande d'accord de Hermes (fausse passerelle seulement), le lancement à l'ouverture
  de session (Windows posera une question d'autorisation), une carte graphique et un modèle de taille normale
  (9 milliards de paramètres + 64 000 jetons : à la limite de 16 Go), la voix pendant un travail, la qualité
  du routage sur ses vraies phrases (règle `hermes.COMPLEXE`). Sur le banc, le tout petit modèle a une fois
  préféré son terminal à l'outil de Jarvis. Les 15 groupes d'outils de Hermes (40 outils) alourdissent le
  premier tour : à réduire d'après ses mesures (`--outils-min` en garde 5).
- **Local (0.32)** : rien n'a tourné sur une carte graphique. Les quatre modèles d'origine des profils sont
  des noms relevés sur ollama.com, jamais chargés ici : qualité du français, fiabilité des appels d'outils avec
  les 81 outils (fenêtre de 16 384 jetons : suffisante ?), délai réel, tenue à 64 000 jetons dans 16 Go → tout
  vient de son `data/local-rapport.txt`. L'installation silencieuse d'Ollama a marché sur le banc (Windows
  Server), pas essayée sur son Windows ; le script officiel `install.ps1` n'y a rien installé (écarté).
  Reconnaissance vocale de « passe en mode développement / sans filtre » : non essayée à la voix. La
  proposition du local au lancement est dite une fois : à voir si elle tombe bien. Le mode `mixte` (question
  avant Claude) n'est essayé qu'avec de faux cerveaux.
- Lancement de NapBuild (0.31) : on ne sait pas où il est sur son PC ni sous quel nom ; essayé ici avec des
  dossiers d'essai seulement. S'il n'est pas trouvé : lui demander l'emplacement, l'ajouter à `applications`.
  On ne sait pas non plus s'il avait déjà installé la 0.30 quand il a signalé le problème.
- **Cause réelle des 15-20 minutes de réflexion (0.29)** : inconnue faute de journaux. Demander `data/console.log`
  et `data/journal` du jour ; regarder s'il existe un `data/travaux.json` en cours (suspect n° 1).
- Coupure à la voix (0.30) : jamais essayée avec un vrai micro et de vraies enceintes (ici : logique seule ; banc :
  voix de synthèse mélangées). À voir chez lui : se coupe-t-elle seule sur son écho (alors `coupure: fort`),
  entend-elle « stop » par-dessus sa propre voix, délai de coupure sur la carte, « non » en tête de phrase,
  arrêt réel de la demande par le forfait (`client.interrupt`), reprise sur la suite de la phrase. Lignes
  `[coupure]` de son console.log. Limite de 3 phrases dites : trop ou pas assez ?
- Vitesse 0.29 (rien n'est mesurable ici sur sa carte) : Whisper sur la RTX 5070 Ti (Blackwell : les paquets
  CUDA de CTranslate2 peuvent ne pas la connaître → repli processeur, visible dans la ligne « Écoute » du
  diagnostic et dans console.log) ; fin de phrase à 0,5 s (risque de couper s'il marque des pauses : monter
  `fin_vad` à 0,7) ; faisceau 1 (précision des phrases courtes) ; flux continu avec le vrai Claude (jamais
  essayé avec le vrai cerveau : seulement des événements simulés) ; voix Piper (modèle non téléchargeable ici,
  essayée seulement sur le banc) ; Ollama (absent ici et sur le banc). Les lignes `[chrono]` de son
  console.log diront où part le temps.
- Travaux longs (0.28) : jamais essayés avec le vrai cerveau (faux cerveau dans les tests et l'autotest). À voir
  chez lui : le cerveau pense-t-il à `lancer_travail`, écrit-il des étapes vérifiables, termine-t-il bien par la
  ligne de verdict, demande-t-il l'accord au bon moment. Limites connues : pendant une étape (une à deux
  minutes), Jarvis ne répond pas à une autre demande ; les étapes passent par la conversation principale
  (elles l'allongent) ; après un accord, toute l'étape est autorisée, pas seulement l'action annoncée.
- Index du PC (0.27) : essayé sur des dossiers d'essai et une fausse boîte aux lettres seulement. À voir chez lui :
  durée du premier passage sur ses vrais dossiers (OneDrive, gros pdf), lecture de sa vraie boîte Gmail, et si le
  cerveau pense bien à `chercher_index` avant `chercher_fichiers`. Les pdf scannés (images) ne donnent que leur nom.
- Compétences proposées (0.26) : jamais essayées avec le vrai cerveau ; à juger chez lui : la question tombe-t-elle
  au bon moment (90 s après, à voix haute), haiku choisit-il bien quoi garder et quels paramètres.
- Mémoire longue (0.25) : l'appel à part par le forfait a été essayé ici (Linux), pas sur son PC ; qualité du
  tri à juger sur ses vraies discussions (`data/memoire.json`, `data/resumes/`).
- Réveil rapide avec sa voix (0.22), voix phrase par phrase (0.23).
- Taille de la forme avec mise à l'échelle, fenêtre noire du moteur Claude masquée (0.24).
- Étape « pilotage » de l'autotest sur son Windows 10 ; Gmail, agenda, télé, Telegram, rapport du matin.

## À faire ensuite
**GRAND CHANTIER DEMANDÉ PAR JB (25/12) : refaire le tour complet de Jarvis et « passer un niveau ».** Son
constat : « hyper moyen » ; même les modèles de 27 milliards répondent mal, se plantent une fois sur deux et
sont très lents. Son but : ne presque plus toucher clavier ni souris, tout faire à la voix (recherche Internet,
travail sur le PC, conversation, génération, deuxième cerveau), fiable et fluide. Il autorise une nuit de
travail sans limite de dépense, une équipe d'agents, le mode orchestrateur. Session : « Jarvis — grand tour et
montée de niveau ».

**RETOUR DE JB (18/12, sur la 0.37 en local) : « ça ne me va pas du tout ».** Réponses de quatre mots, refuse
ou rate des demandes simples (n'a pas su télécharger des fichiers), pas de vraie conversation. Il veut parler
à Jarvis comme à Claude et demande un modèle plus gros (27 ou 32 milliards). Causes déjà visibles : la consigne
de `jarvis/brain.py` impose « une ou deux phrases, trente mots au plus », `voix.phrases_max: 3`, et les profils
sont des modèles de 9 milliards. Session ouverte : « Jarvis — vraie conversation et modèle plus gros ».

**PRIORITÉ : mission de JB dans `MISSION.md`** (Jarvis local, vocal, agentique ; Hermes Agent moteur des
tâches complexes ; Ollama moteur local ; une seule interface). Étapes 1 à 3 de sa méthode FAITES le 18/12 :
- Sauvegarde : point de restauration = commit `ca0452a` (Jarvis 0.31) ; l'étiquette `avant-mission-hermes-0.31`
  n'a pas pu être poussée (le dépôt n'accepte que la branche depuis une session cloud). JB a aussi le zip 0.31.
- Documentation Hermes lue : **`docs/HERMES.md`** (à lire avant de coder le pont). Réseau de l'environnement :
  hermesagent.com, hermes-agent.nousresearch.com et ollama.com ajoutés avec l'accord de JB.
- Décisions qui changent : le local devient le défaut, jamais de bascule vers Claude sans son accord ; Hermes
  est installé pour de bon et « enrichit Jarvis, ne le remplace pas ».
- Aucun dossier du PC de JB n'est relié à la session cloud (vérifié le 18/12). Installations, modèles, mesures
  et les 17 essais se font sur son PC : par lui avec les scripts fournis, ou par une session Claude ouverte
  sur ce PC (application Claude de bureau, dossier de Jarvis partagé). Ne rien déclarer opérationnel sans essai.
- Carte graphique : **RTX 5080 16 Go** (confirmé par JB le 18/12 ; les mentions « 5070 Ti » plus haut sont fausses).

**H1 FAIT (0.32, zip envoyé le 18/12). À faire par JB sur son PC, dans l'ordre :**
1. Décompresser le zip 0.32 par-dessus son dossier (`data/` reste ; même si `config.yaml` est remplacé par
   celui du zip, il reste en forfait grâce aux traces de `data/`). Lancer `install.bat` n'est pas nécessaire.
2. Lancer `Installer-local.bat` (environ 48 Go, une heure ou plus selon sa connexion), renvoyer
   `data/local-rapport.txt`.
3. Avec le rapport : choisir le modèle de chaque profil (noms dans `config.yaml`, `cerveau.profils`), puis il
   dit « passe en mode local » et relance Jarvis.
**Suite : lot H2 (0.33, pont Hermes), dans une session neuve.** Lire `docs/HERMES.md`. Acquis utiles :
`jarvis/local.py` (service, modèles, chargés, déchargement), variantes `<modèle>-64k` créées par le script,
banc Windows avec Ollama + `qwen3:1.7b` déjà en place (y ajouter l'installation de Hermes).

Audit de l'existant face à la mission :
| Point de la mission | État dans Jarvis 0.31 |
|---|---|
| Ordres directs sans IA, Windows, logiciels (§3, §11) | fait (`direct.py`, `pc.py`, `system.py`) ; non confirmé chez JB |
| Index des fichiers et mails (§3) | fait (0.27) ; non éprouvé sur ses vrais dossiers |
| Voix : réveil, fin de phrase Silero, Whisper sur carte, Piper, coupure, flux (§7) | fait (0.22 à 0.30) ; manque : conversation continue sans mot de réveil, longue dictée avec pauses, réglages voix dans l'interface |
| Brave, lecture de pages, navigateur (§9) | Brave + pages faits ; pilotage de navigateur partiel (`browser.py`) ; pas d'écran « clés API » |
| Ollama (§5) | FAIT en 0.32 : profils, changement à la voix, vérification au lancement, script d'installation et de mesure ; essayé pour de vrai sur le banc (petit modèle, processeur) ; choix des modèles en attente du rapport de JB ; routage automatique entre profils pas fait |
| Hermes Agent (§4) | rien |
| Interface carte / conversation / travail (§6) | forme (goutte) + tableau ; pas de conversations multiples, ni pièces jointes, ni choix du modèle, ni vue travail |
| Vibe coding, espace par projet (§8) | missions de fond (second agent Claude dans un dossier) ; rien en local |
| Mémoire, compétences (§12) | faits (0.25, 0.26, K1) ; pas d'écran pour consulter / modifier / supprimer |
| Studio ComfyUI, mémoire de la carte (§13) | `creation.py` + déchargement d'Ollama (`release`) ; pas de surveillance VRAM |
| Routage (§11) | direct → cerveau ; aiguillage `mixte` vers Claude (à remplacer par : direct → index → local → Hermes) |
| Défaut local, pas de cloud sans accord (§9) | FAIT en 0.32 (`fournisseur: auto`, question avant Claude) ; JB reste en forfait tant qu'il n'a pas dit « passe en mode local » |

Lots, un zip par version (tout le code se fait ici ; chaque lot a sa part « sur le PC de JB ») :
- **H1 (0.32) Local d'abord — FAIT** : profils de modèles (généraliste, abliterated, développement, rapide) dans la
  config, changement à la voix et sans toucher au code, un seul gros modèle chargé à la fois ; `renfort_claude`
  coupé par défaut et jamais de relais vers Claude sans oui explicite ; vérification d'Ollama au lancement ;
  script `Installer-local.bat` (relève `nvidia-smi`, RAM, version d'Ollama ; télécharge les modèles candidats ;
  crée les variantes 64 k ; mesure débit, délai du premier mot, occupation de la carte ; écrit
  `data/local-rapport.txt`). Banc Windows : installer Ollama + un petit modèle sur le processeur pour essayer
  enfin `OllamaBrain` pour de vrai. Chez JB : lancer le script, renvoyer le rapport → choix des modèles.
- **H2 (0.33) Pont Hermes : FAIT le 18/12** (reste sa part chez JB, voir « Non vérifié ») : `Installer-hermes.bat` (installateur officiel, config Ollama, clé d'API locale,
  passerelle au démarrage) ; `jarvis/hermes.py` (API runs : lancer, suivre le flux, arrêter, accord) ; serveur
  MCP de Jarvis pour que Hermes se serve de ses outils ; routage : demande complexe → Hermes. Banc Windows :
  installer Hermes pour de vrai et faire un tour complet avec un petit modèle.
- **H3 (0.34) Interface unique** : FAIT (voir « État »). Reste possible : accord d'une demande vocale par
  bouton, analyse d'images jointes.
- **H4 (0.35) Voix naturelle** : FAIT (voir « État »). Reste possible : réponse en flux avec un modèle local
  (`OllamaBrain` répond d'un bloc : c'est le premier gain de délai à faire en local), touche d'appui-pour-parler
  prise en compte sans relancer, accord d'une demande vocale par bouton.
- **H5 (0.36) Vibe coding** : FAIT (voir « État »). Reste possible : liste des projets et de leur historique dans
  la fenêtre (aujourd'hui : seulement le projet ouvert), environnement Python par projet créé par Jarvis (laissé
  à Hermes), rendu Blender, essai d'OpenCode si Hermes déçoit (`docs/VIBE.md`), plusieurs travaux en parallèle.
- **H6 (0.37) Finitions** : surveillance RAM / VRAM et partage avec ComfyUI, démarrage automatique des
  services, reprise après redémarrage, les 17 essais de validation et les mesures chez JB, documentation.

0. **Plan « vitesse, mémoire, mobile » (audit du 16/12) : V1, V3, V2, K1, V4, V5 FAITS (0.29).** Reste : M1 en note ; « bloc-notes commun » et « rappels spontanés » de K1 ; mesurer chez JB (lignes `[chrono]`) et régler.
   Rappel du plan d'origine : Accord de JB le 16/12 : avancer tout de suite sur les
   gains de vitesse (V1, V3, V2, puis K1, V4, V5), le maximum prêt pour la mise en service du nouveau PC ; session
   « Jarvis 0.29 — vitesse » (Opus 5.5, effort élevé, à sa demande). Le mobile attend.
   « Skydive » = produit d'OpenAI sorti le 14/12/2026 : pilotage du Mac à la voix dans l'appli ChatGPT, annoncé
   17 à 26 fois plus rapide que leur ancien pilotage ; forfait Pro, pas en Europe, pas encore sous Windows
   (articles non lus en entier : sites hors réseau de la session ; mécanismes internes non vérifiés).
   Où part le temps aujourd'hui (estimé d'après le code, réglages d'origine, jamais mesuré chez lui) : fin de
   phrase 1,3 s (`silence_fin`) + Whisper `small` sur processeur, faisceau 5 : 1,5 à 3 s + cerveau sonnet avec
   80 outils (environ 12 000 jetons), réponse attendue en entier avant de parler : 3 à 8 s, plus à chaque
   outil + première phrase Edge par Internet : 0,5 à 1 s. Total 6 à 13 s. Cible : ordre simple sous 1 s,
   premiers mots d'une réponse vers 2 s.
   Lots, dans l'ordre recommandé :
   - V1 Écoute sur la carte graphique : `whisper_device: cuda`, modèle `large-v3-turbo`, faisceau 1 pour les
     phrases courtes, fin de phrase par détecteur de voix (0,5 s au lieu de 1,3), chronomètre par étape écrit
     dans `console.log` (pour mesurer chez lui). Gain 2 à 4 s. Petit.
   - V3 Ordres directs sans IA : phrases connues (volume, pause, ouvre tel logiciel, heure, minuteur, note,
     procédures apprises) reconnues sur place et envoyées droit à l'outil. 5 à 10 s → moins d'1 s. Moyen.
   - V2 Flux continu : dire la première phrase pendant que Claude écrit la suite (`include_partial_messages`
     de l'Agent SDK ; aujourd'hui `_ask` attend tout). Gain 1 à 4 s ressenti. Moyen.
   - M1 Mobile : EN NOTE, PAS MAINTENANT (JB, 16/12). Il refuse Telegram et toute dépendance à un service tiers ;
     une vraie application est envisageable. Il veut que ça serve aussi PC éteint (dictaphone, notes, envoi de
     mails depuis son Gmail sur le mobile), et commande le PC quand il est allumé. Ne pas enrichir Telegram.
   - K1 Mémoire « vrai Jarvis » : rappel automatique avant chaque demande (recherche dans les faits, résumés
     et index selon la phrase, glissée dans la demande ; aujourd'hui seuls 80 faits sont dans la consigne et
     le reste dépend de l'outil `se_souvenir`), bloc-notes commun, rappels spontanés. Et surtout éprouver
     les lots a à d chez lui (zip 0.28).
   - V4 Voix locale (Piper ou Kokoro) : 0,5 à 1 s gagnée et hors ligne ; qualité de la voix à juger par JB.
   - V5 Petit modèle local pour les demandes simples (mode `mixte` déjà codé, Ollama sur la carte) : à comparer
     sur son PC ; partage la mémoire de la carte avec ComfyUI. Réglage immédiat possible : `modele_forfait: haiku`.
1. Corriger d'après ses journaux dès qu'il les envoie.
2. **Deuxième cerveau** (voulu par JB le 16/12 : Jarvis doit tout connaître et tout gérer ; reprendre le
   meilleur de Hermes Agent sans changer de base). Par lots, dans cet ordre :
   a. Mémoire longue automatique : FAIT (0.25).
   b. Compétences qu'il s'écrit seul : FAIT (0.26).
   c. Index du PC, des documents et des mails, interrogeable à la voix : FAIT (0.27).
   d. Tâches longues en plusieurs temps (plan, contrôle, reprise) : FAIT (0.28).
   Les quatre lots sont faits : reste à les éprouver chez JB (zip 0.28 à lui envoyer quand il le demande).
   Le modèle Hermes (Nous Research) est un candidat pour le cerveau local, à comparer sur le nouveau PC.
3. Nouveau PC : recettes ComfyUI (`creation/LISEZ-MOI.md`), fenêtre « atelier », modèle local et ton cru,
   procédure NapBuild stable, index du PC.
   Recherche web gratuite : brancher SearXNG installé sur le PC (adresse dans la config, même principe que
   Brave), en premier, avec la clé Brave en secours automatique. Voulu par JB le 16/12 (objectif : IA locale
   complète à 0 €) ; pas encore codé.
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

## Fusion des retouches faites sur le PC de JB (17-18/12, session locale « IA locale intégrée à ComfyUI »)
Le zip 0.36 décompressé sur le PC le 18/12 à 10:19 avait effacé ces retouches (faites hors dépôt). Elles sont
maintenant DANS le dépôt — ne pas les retirer :
- Glisser-déposer de fichiers sur la forme (bulle) : `widget.py` FileDrop (WM_DROPFILES) + `add_files` ;
  `core.attachments`, ajoutés aux `pieces` de la demande suivante (`Core.ask`).
- `attachments_block` : documents jusqu'à 12 000 caractères donnés en entier (sinon début 8 000), fichiers
  numérotés (« la première »), consignes : calculer pour tout calcul, rédiger dans la réponse, ne jamais
  modifier les fichiers ; pour les images, noms EXACTS des recettes (`_recettes`) et règle visage image/image2.
  Essai réel Qwen fait sur le PC : facture TTC juste, question Word juste, mail rédigé sans toucher au fichier.
- `files.py` : ecrire_fichier refuse pdf/docx/xlsx/pptx/images/zip (Qwen avait écrit un mail par-dessus un .docx).
- Nouveaux outils intégrés : `tools/calcul.py` (calculer, calcul exact par ast) et `tools/civitai.py`
  (verifier_workflow : lien Civitai → type, dossier, nœuds/modèles présents ou manquants, puis téléchargement
  et rangement après confirmation, « tout le pack », mots déclencheurs).
- `creation/` : recettes creer_image (Z-Image Turbo), modifier_image et visage_flux (FLUX.2 Klein 4B),
  animer_photo et texte_vers_video (MiniMax H3), visage (ReActor). Modèles déjà installés chez JB.
- Tests : mêmes 3 échecs qu'avant la fusion sur le PC de JB (Ollama installé, fenêtre Jarvis ouverte) :
  test_local_first_0_32, test_interface_unique_0_34, test_menu_mode_model_and_adoption.
- **IMPORTANT : `STABLE` pointe encore sur 04192a2 (0.36, avant la fusion).** « Mise-a-jour.bat » / Jarvis-Installer réinstallerait donc la 0.36 sans ces retouches et les effacerait à nouveau du PC de JB. Avancer STABLE après la fusion (16c6c45 ou plus) dès que le banc 0.37 passe.

## Audit du 18/12 (session locale « chef d'orchestre ») — PC de JB passé en 0.37
- Cause de « il dit qu'il lance mais ne lance pas » : ComfyUI éteint → `creer` en erreur → Qwen répondait « Je lance
  ComfyUI » sans rien appeler. Corrigé : `services.comfy_desktop()` lance le serveur de ComfyUI Desktop tout seul
  (port 8188, sans fenêtre, journal `data/comfyui.log`) ; garde-fou `Core._honnete` (annonce d'action sans outil réussi :
  seconde chance au cerveau, puis « je n'ai rien fait » ; outils en échec : l'erreur dite telle quelle).
- `creer` : texte par défaut pour animer_photo ; vidéo depuis une photo → animer_photo ; vidéos en fond avec
  notification (runtime.attendre=True pour attendre) ; durée bornée 3–12 s. Délai de 90 s suspendu pendant un outil long.
- Dépôt : doublons supprimés, la conversation s'ouvre au dépôt sur la bulle ; fichier déposé dans la fenêtre joint
  aussi à la demande DITE. Consigne du cerveau : il reçoit les fichiers déposés.
- Mode : « passe en local », « reviens sur Claude », « mode mixte » = ordre direct immédiat ; `reglages cerveau`
  immédiat quand le coeur tourne ; clic droit : « Qui réfléchit » en un clic (plus de sous-menu).
- Vérification relançable : `outils/verifier_tout.py` (vrai cerveau, confirmations refusées, rien ouvert à l'écran,
  mémoire et journal de JB épargnés) ; protocole `docs/CONTROLE.md`.
- Essais réels sur le PC (local Qwen 14B) : TOUT VERT — cerveau, honnêteté, dépôt bulle (veste en cuir rouge),
  dépôt fenêtre, PDF 407,40 € avec calculer, Word, mail sans toucher au fichier, creer_image, visage_flux, visage,
  Civitai, 91 outils cohérents, local → Claude → local. animer_photo a produit un .mp4 ; texte_vers_video NON
  revérifié (JB a demandé d'arrêter les vidéos).
- PC : 0.37 installée par-dessus (sauvegarde `sauvegarde-avant-audit\`, fichiers `*.avant-audit.bak`). Profil local →
  `huihui_ai/qwen3-abliterated:14b` ; doublon `qwen3.5-abliterated:9b` (même modèle, copié sans accord) retiré.
- JB est excédé : ne rien ouvrir à son écran, ne lancer aucune vidéo ni téléchargement sans qu'il le demande.
- STABLE pointe toujours sur la 0.36 : à avancer seulement après le banc Windows de cette version.
- Suite du 18/12 (après « passe en local » mal compris) : Whisper avait entendu « Passons local ». Corrigé :
  transcription large-v3 en int8_float16 (moitié de mémoire), faisceau 5 aussi pour les phrases courtes, vocabulaire
  de Jarvis donné à Whisper (`voice.vocabulary`, `voix.vocabulaire`) : 19/36 → 34/36 phrases exactes, 0,26 s par phrase.
  `direct.mode_order` tolérant (« passons local », « reste en local », « tu es en local ? » → état) ; profil_modele
  « local »/« claude » → change le mode ; réponses claires (« C'est fait : je tourne en local, sur … »).
  Préchauffage du cerveau local (consigne + outils lus d'avance) : 2,3–2,8 s par réponse au lieu de 13 s la 1re fois.
  Réponse vide du modèle local : plus de « C'est fait. » inventé. Point « ecoute » ajouté à verifier_tout.py.
- Non vérifié : micro réel (le son des haut-parleurs est filtré par l'anti-écho, test fait par voix de synthèse
  injectée dans le Whisper de Jarvis) ; vidéo texte_vers_video.
- Conflit de port (18/12, 13 h 30) : le ComfyUI lancé par Jarvis prenait le 8188 de Comfy Desktop (« port already
  in use »). Corrigé : `ressources.comfy_find` utilise Comfy Desktop s'il est ouvert (8188), sinon Jarvis lance son
  propre serveur sur 8189 (`creation.port_jarvis`), arrêté après 10 min sans création (`services.comfy_stop`).
  Vérifié sur le PC : création via le Comfy Desktop de JB, puis serveur de Jarvis sur 8189 EN MÊME TEMPS, arrêt propre.
- Raccourci « Modèles ComfyUI (checkpoints, loras) » sur le bureau de JB → ComfyUI-Shared\models.
- Jarvis muet le soir du 18/12 (signalé par la session « IA locale intégrée à ComfyUI ») : Comfy Desktop gardait
  11,6 Go de carte après les créations de JB, Qwen ne pouvait plus se charger, la demande attendait 300 s en silence.
  Corrigé : `ressources.place_pour_modele` mesure la carte EN DIRECT avant chaque réponse locale et fait /free sur
  tout ComfyUI joignable au repos (8188 et 8189) ; génération en cours → phrase claire tout de suite ; lecture Ollama
  bornée sous le délai (75 s), un essai de plus si la carte a été libérée ; préchauffage relancé après une création.
  Vérifié sur le PC (point « carte » de verifier_tout.py) : réponse en ~30 s (rechargement de Qwen compris) au lieu
  de 300 s ; explication en 8 s pendant une génération.
- 18/12, 22 h 50 : PC de JB passé en 0.38 + correctif carte (bc939b5), sauvegarde `sauvegarde-avant-038\`.
  `verifier_tout.py` sur le PC : TOUT VERT (15 points : écoute, cerveau, honnêteté, dépôts, documents, recettes
  d'images, Civitai, 91 outils, mode, carte). STABLE pointe sur 1114a95 (0.38 SANS le correctif carte) : à avancer
  sur bc939b5 ou suivant après le banc, sinon « mets-toi à jour » ramènerait le défaut de la carte.
- 18/12, 23 h 20 — consigne de JB : ComfyUI GARDE LA MAIN, on ne le vide jamais pour Ollama (le /free de bc939b5 est
  retiré). À la place, `ressources.choix_modele` mesure la carte avant chaque demande : 14b s'il tient, sinon le plus
  gros repli installé de la famille (`cerveau.replis`, défaut qwen3-abliterated 8b / 4b / 1.7b ; fenêtre réduite
  à 8k ou 4k au besoin), sinon le processeur ; retour au 14b quand la place revient, annoncé en une phrase.
  Seul le Comfy Desktop de JB n'est jamais vidé ; le ComfyUI de Jarvis (8189) rend toujours la carte après son travail.
  Pendant qu'un ComfyUI génère, le modèle local quitte la carte.
  NON VÉRIFIÉ à moins de 20 s : aucun petit modèle installé. Sans lui, le 14b partagé carte/processeur répond en
  15 à 67 s (une réponse fausse). Proposé à JB : `huihui_ai/qwen3-abliterated:4b` (2,5 Go) ; 8b (5,0 Go) en option.
  En attente de son OUI : ne rien télécharger avant.
  Trouvé aussi : un test unitaire lançait un vrai ComfyUI (8189) resté orphelin, qui gardait la carte ; corrigé.
- 18/12, 23 h 30 — lenteur (JB : « il a réfléchi 15 s pour lancer un logiciel ») : chaque appel à Ollama passait
  par « localhost », que Windows résout en 2 s (IPv6 d'abord). Adresse 127.0.0.1 partout (local.base, défaut,
  config.yaml). Mesuré sur le PC : réponses de 4–7 s → 0,3–1,4 s (Ollama lui-même : 0,3 s).
  « lance le logiciel X » : les mots « logiciel / application / programme » sont retirés → ordre direct, < 1 s.
  Prisme (projet de JB, `Projets\prisme-logiciel\VideoSorter.bat`) ajouté aux applications du config.yaml du PC.
  doc_pdf_calcul : rouge 1 fois sur 3 (le modèle a calculé de tête), vert ensuite.
- 19/12, 1 h 30 : modèles 30b-a3b (grand) et 4b (repli) téléchargés avec l'accord de JB. Trois niveaux codés
  (`ressources.choix_modele` : grand si la carte est presque libre ET la mémoire du PC garde 6 Go, `cerveau.grand_marge_ram_mo`).
  Plus jamais tout sur le processeur : lire la consigne et les outils y prenait plus d'une minute (le chapeau de
  cow-boy : image faite, puis 90 s de silence). Après une création réussie, la réponse est dite tout de suite, sans
  repasser par le modèle. Correctif : la fenêtre « changée » à tort au premier appel (déchargement inutile).
  PROBLÈME OUVERT : le Comfy Desktop de JB garde ~9-10 Go au repos ; tant qu'il est ouvert, Jarvis est sur le 4b avec
  une fenêtre de 4k, qui comprend mal (n'appelle plus les outils). Décision demandée à JB : laisser ComfyUI garder la
  carte, ou la lui faire rendre après quelques minutes sans génération. Le grand modèle n'est pas mesuré pour la même raison.
- 19/12, 2 h : STUDIO. Jarvis pilote les 16 workflows du Studio de ComfyUI (`jarvis/tools/studio.py`), lus EN DIRECT
  dans `custom_nodes/comfyui-studio/web/manifest.json` (fait par la session « Workflow ComfyUI avec LoRA ») ; choix
  du workflow recopié de la page /studio (famille du LoRA, sinon moteur nommé, sinon Qwen pour une image / LTX 2.3 pour
  une vidéo ; nombre d'images ; une vidéo déposée sert par sa dernière image). Fichier déposé + ordre de retouche ou
  d'animation → Studio en direct, sans le modèle (`Core._route_studio`). `creer` recettes modifier_image / animer_photo /
  texte_vers_video / studio → Studio. Échange de visage sur une vidéo → MiniMax H3 référence + LoRA character swap
  (il faut la vidéo ET la photo du visage). « ouvre le studio » → http://127.0.0.1:8188/studio (config.yaml du PC).
  Vérifié : photo + « décor de jungle et habit de lutin » → Qwen Rapid AIO, 28 s, bon résultat.
  REFUS : aucune retouche intime/sexuelle d'une photo ou vidéo de vraie personne (filtre `studio.INTIME`, aussi dans
  creer) — JB l'a demandé ce soir sur une photo Facebook ; une première version du filtre a laissé passer
  « enlève-lui ses vêtements » pendant mes essais (photo de test), images supprimées, filtre corrigé et vérifié.
  ComfyUI rend la carte après 3 min sans génération (accord de JB, `ressources.comfy_repos`, `ressources.comfy_repos_s`).
  ComfyUI de secours (8189) lancé avec un environnement propre : les DLL cuDNN de Whisper dans le PATH de Jarvis
  faisaient échouer les générations (CUDNN_STATUS_SUBLIBRARY_VERSION_MISMATCH). Place estimée par modèle corrigée
  (14b à 16k = 10,3 Go). NON VÉRIFIÉ : vidéos du Studio par Jarvis (pas lancées), grand modèle 30b (mesure à faire).
- 19/12, 2 h 20 — micro comme dans Claude : dans la fenêtre, un clic sur le gros bouton micro (52 px, rouge qui pulse
  pendant l'écoute) = elle écoute sans fin de phrase automatique (pauses permises), second clic (■) = envoyé ; oubli :
  envoyé au bout de 10 min. Bâti sur l'appui-pour-parler existant (`Listener.hold`). Vérifié : phrase + 3 s de pause +
  phrase → un seul message, texte complet (voix de synthèse injectée). Dépôt sur la bulle → elle écoute tout de suite
  (`interface_options.depot_ecoute`). NON VÉRIFIÉ à la souris dans la vraie fenêtre.
  Tests : `CONFIG["cerveau"]["choix_auto"] = False` (pas de choix de modèle d'après la vraie carte pendant les tests).
- 19/12, 10 h : scénario « ComfyUI chargé » refait avec le 4b (accord de JB) : VERT 2 fois (≈ 11 Go pris par ComfyUI,
  réponse juste en 6 et 12 s, aucun /free). Fenêtre minimale 8k pour les replis : à 4k le 4b ne répondait plus juste.
