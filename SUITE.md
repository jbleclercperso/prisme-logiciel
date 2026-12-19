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

1. **Relever la configuration réelle** : modèle exact de la carte, mémoire vidéo, RAM. JB annonce une
   5070 Ti à 12 Go (version portable ; la version de bureau en a 16). Profil du kit : `essentiel12` pour
   12 Go, `essentiel` pour 16 Go.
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

## Rendre Jarvis plus autonome : pistes, par ordre d'intérêt

Discuté avec JB le 01/12/2026. Il a dit : « on attaque tous les chantiers », objectif « second cerveau ».
Fait : le bilan quotidien ; l'envoi et la réponse aux e-mails avec aperçu puis accord ; le suivi des mails
étoilés sans réponse ; le rapport du matin (début du chantier 4 et du chantier 5). Reste à faire : tout le
reste de la liste, dans l'ordre. Rien de ce qui touche aux e-mails n'a été essayé sur sa vraie boîte.

Fait aussi le 01/12/2026 : vérification après les lancements, fermetures, écritures et copies ; « annule ce
que tu viens de faire » ; règles « quand ceci arrive, fais cela ».

Fait le 01/12/2026 au soir : marées (api-maree.fr, vérifié sur le vrai service avec la clé de démonstration)
dans un outil et dans le rapport du matin ; connecteur Home Assistant pour les objets connectés et la télé
(testé avec un faux serveur seulement). À demander à JB : son port habituel, sa box ou sa télé, et s'il a
déjà un Home Assistant.

Fait le 01/12/2026, plus tard : commande de la télé Xiaomi par ADB (testée sur une télé simulée seulement) ;
agenda en ligne en lecture par adresse iCal ; lecture des longs documents et des tableurs ; dictée longue ;
colis, factures et veille dans le rapport du matin. JB veut « le maximum de choses », y compris celles qui
ne servent que deux ou trois fois par an.

À demander à JB : la ville côtière pour les marées (il a répondu « 8000 », pensant à un port réseau).
Home Assistant : il n'en a pas (il utilise Alexa) et est d'accord pour qu'on l'installe ; à faire sur son NAS
quand une session aura accès à sa machine. La télé n'en a pas besoin.

Premier retour réel du PC de JB (01/12/2026, Windows 10, 8 Go de RAM, disque C plein à 98,6 %) : autotest
30/31 ; Jarvis a créé deux projets dans NapBuild à la souris (NapBuild n'expose pas ses boutons : carte vide).
Défauts vus dans son journal et corrigés en 0.20 : « Jarvis » transcrit « J'ai revis », « J'ai un vis »,
« J'en revisse » ; le minuteur détourné pour patienter (outil attendre ajouté) ; pas d'outil pour changer de
voix (outil reglages) ; phrases coupées en deux par une pause (silence de fin passé à 1,3 s). Échec de
l'autotest « pilotage par les noms » : l'étape 3 a lu la barre des tâches au lieu de la fenêtre d'essai ;
choix de la fenêtre durci, cause exacte non établie, à revoir sur son prochain autotest.
Pour NapBuild : faire enregistrer la création de projet comme procédure, avec des clics rattachés à la
fenêtre (paramètre fenetre de souris et capture_ecran).

Reste à faire :

1. **Tâches longues en plusieurs temps** : plan, exécution, contrôle, compte rendu, avec reprise après une
   interruption. Les missions de fond en sont la base.
2. **Anticiper davantage** : suggestions tirées des habitudes relevées par le bilan.
3. **Connecteurs** : Agenda Google en direct, Spotify et enceintes, ComfyUI (face swap, animation), NapBuild.
4. **Voix plus naturelle** : pouvoir lui couper la parole à la voix, réponse qui commence plus vite,
   reconnaître qui parle.

**En attente du nouveau PC, à la demande de JB : connaître le PC.** Un index, tenu à jour en arrière-plan,
des fichiers et dossiers importants, des logiciels installés et de la carte de leurs boutons. Ne pas le
faire sur le PC actuel, qui ne servira pas à Jarvis.

## NapBuild piloté par Jarvis

Demande de JB (29/11/2026) : « Jarvis, lance NapBuild, crée un nouveau projet, choisis application, lance
avec le moteur essentiel », y compris avec Jarvis en 100 % local.

- Lancer NapBuild marche déjà (outil `ouvrir_application`).
- Voie disponible tout de suite : les procédures apprises. Claude fait la manipulation une fois (capture
  d'écran, clics, raccourcis), l'enregistre, et le modèle local la rejoue. Fragile si elle repose sur des
  clics à des positions fixes : préférer les raccourcis clavier de NapBuild.
- Voie la plus solide : ajouter à NapBuild une commande directe (type de projet, moteur, nom), et un
  outil Jarvis qui l'appelle. Fiable même avec un petit modèle local, sans lecture d'écran.
- Voie de secours : capture d'écran et souris. Possible avec Claude, peu fiable avec un modèle local.
- Bloquant : le code de NapBuild n'est dans aucun dépôt accessible à la session du 29/11. Demander l'accès
  à son dépôt, ou une description de son fonctionnement, avant de commencer.

## Enceintes Alexa

Demande de JB (29/11/2026) : lancer Spotify sur ses enceintes Alexa depuis Jarvis, et si possible parler à
Jarvis depuis les enceintes.

- Musique sur une enceinte : passer par Spotify Connect (les Echo y apparaissent comme appareils de lecture).
  Demande un compte Spotify Premium et une application développeur Spotify, à créer par JB, puis une
  connexion unique. À vérifier avant de coder : les conditions actuelles de l'interface Spotify.
- Parler à Jarvis depuis une enceinte : créer une skill Alexa privée (« Alexa, demande à Jarvis de … ») qui
  transmet la phrase au PC. Demande un compte développeur Amazon et que le PC soit joignable depuis
  Internet (tunnel). Limites connues : formule d'appel obligatoire, réponse à rendre en quelques secondes.
- Faire parler Jarvis par une enceinte : l'appairer au PC en Bluetooth suffit, sans rien coder.
- Rien de tout cela n'est commencé ni vérifié.

## Jarvis en local, à terme

- Déjà en local : écoute, reconnaissance vocale, tous les outils, mémoire, agenda, extensions.
- En ligne aujourd'hui : le raisonnement (Claude, sur le forfait) et la voix de synthèse.
- Depuis la 0.32 le local est le réglage d'origine (`fournisseur: auto`), voir « Version 0.32 » en bas :
  `ollama` (tout local), `mixte` (local, Claude seulement sur un oui), `forfait` (comme avant).
- Internet en local : Jarvis a ses propres outils (recherche, lecture de page, météo, navigateur piloté),
  indépendants de Claude.
- **Consigne : laisser la carte graphique au programme qui travaille.** Avant de lancer une génération
  d'image ou de vidéo, Jarvis décharge son modèle local (outil `liberer_carte_graphique`) ; il se recharge
  à la demande suivante. La capacité de face swap devra l'appeler systématiquement. Pendant une génération,
  JB évitera de lui parler.
- Apprentissage : quand Claude réussit une manipulation en plusieurs étapes, il l'enregistre comme
  procédure (outil `apprendre_procedure`) ; le modèle local la rejoue avec `refaire`. Si le rejeu échoue en
  mode mixte, Claude reprend la main et réenregistre.
- Essayé pour de vrai sur le banc Windows depuis la 0.32, avec un tout petit modèle sur le processeur
  (qwen3:1.7b). Jamais essayé sur une carte graphique ni avec les modèles candidats : c'est l'objet du rapport
  d'`Installer-local.bat` chez JB.

## Préférences de JB à respecter

- L'appeler JB, le tutoyer ; voix de femme ; réponses orales réduites au minimum.
- Interface discrète, forme organique, rien qui rappelle les films.
- Agir directement, sans demander confirmation.
- Pas d'API payante : tout passe par le forfait Claude.
- Il ne veut pas toucher aux réglages : tout doit passer par une interface simple ou par la voix.

## Ajouts de la version 0.21 (création locale et ton)

- **Outil `creer`** (`jarvis/tools/creation.py`) : Jarvis pilote ComfyUI par son interface de programmation
  (envoi des photos, lancement, attente, récupération du résultat dans `Images\Jarvis`). Il exécute des
  **recettes** rangées dans `creation/` (principe et repères : `creation/LISEZ-MOI.md`). Vérifié contre un
  faux serveur seulement : **aucune recette réelle n'existe encore**, elles se font sur le nouveau PC après
  les essais (générer, retoucher, montage, visage, animer, visage-video).
- **Réglage `ton`** (sobre, familier, cru), dans `config.yaml` ou à la voix. Prévu surtout pour un modèle
  local sans filtre. À faire sur le nouveau PC : choisir ce modèle (famille « abliterated » ou Dolphin dans
  Ollama, 12 à 14 milliards de paramètres pour 12 Go), vérifier son français et sa fiabilité sur les outils ;
  s'il est mauvais sur les outils, prévoir deux modèles (un pour agir, un pour bavarder).
- Reste à faire côté création : une petite fenêtre « atelier » (déposer une ou deux photos, écrire la
  consigne, voir le résultat et l'historique) posée sur ce même outil.

## Version 0.29 — vitesse (16/12/2026)

Lots V1, V3, V2, K1, V4, V5 du plan « vitesse, mémoire, mobile ». Tout ce qui dépend du matériel a un repli ;
les deux PC d'attente gardent leur comportement (Whisper `small` sur le processeur, voix Edge).
- V1 : `whisper_device: auto` (carte NVIDIA → `large-v3-turbo`, sinon processeur), essai de transcription au
  chargement pour révéler les bibliothèques CUDA manquantes, `requirements-carte.txt` installé si `nvidia-smi`
  répond ; faisceau 1 sous 6 s ; fin de phrase par Silero (`fin_vad` 0,5 s) ; ligne `[chrono]` par demande
  dans `data/console.log` (`jarvis/chrono.py`).
- V3 : `jarvis/direct.py`, ordres simples sans cerveau ; au moindre doute ou échec, le cerveau ; il est mis au
  courant à sa demande suivante (`Core.aside`).
- V2 : `include_partial_messages` de l'Agent SDK → `SentenceFeed` → `Speaker.say_stream` ; micro rouvert entre
  deux phrases (question oui / non possible) ; réponse finale redite seulement si elle diffère (erreur).
- K1 : `souvenirs.recall_block`, glissé devant chaque demande au cerveau (faits, résumés, bilans, contacts,
  agenda, tâches, procédures, index en recherche stricte).
- V4 : `tts: piper` (voix `fr_FR-siwis-medium` téléchargée dans `data/voix_locales`), repli Edge puis SAPI ;
  `requirements-voix-locale.txt` installé à part.
- V5 : mode `mixte` avec `aiguillage` (le riche droit à Claude), Ollama `keep_alive`, `think: false`, `num_ctx`.

Réglages à faire sur le nouveau PC : rien d'obligatoire (tout est en `auto`). Lire la ligne « Écoute » du
diagnostic et les lignes `[chrono]` ; essayer `tts: piper` à l'oreille ; essayer `fournisseur: mixte` avec
`ollama_modele: qwen3:8b` une fois Ollama installé.

## Version 0.30 — couper Jarvis à la voix (17/12/2026)
Demande de JB : pouvoir dire « stop, arrête, non, tu fais une mauvaise route, t'embête pas » pendant qu'il parle.
- `voice.BargeIn` : pendant la parole (`speaker.speaking`) et pendant toute la demande (`listener.watch`), les
  trames du micro vont au guetteur au lieu d'être jetées ; fenêtre de 2,4 s transcrite par le petit modèle
  (`quick_text`), une transcription à la fois, seulement s'il y a du son.
- `spot_cut` : liste `CUTS` (genre `stop` = se taire + `core.cancel()`, genre `tais` = se taire) ; mots faibles
  (« non », « merci », « attends », « c'est bon ») seulement en tête et plus forts que l'écho (médiane du niveau
  du micro pendant qu'elle parle × `coupure_sensibilite`) ; les mots de `speaker.said()` (deux dernières phrases
  dites) sont écartés.
- À la coupure : `speaker.stop`, la fenêtre est remise dans la file du micro, `run_voice` réécoute la phrase
  entière avec le grand modèle, `follow_up` jette ce qui précède le mot de coupure et garde la demande qui suit
  (traitée sans mot de réveil) ; `core.coupee` prévient le cerveau à la demande suivante.
- `core.interrupted` : une demande arrêtée renvoie « (interrompu) », n'est ni dite ni retenue. Ollama : arrêt
  entre deux étapes (`OllamaBrain.cancel`).
- Moins bavard : `voix.phrases_max` (3), reste dans `VoiceChannel.rest`, dit par « la suite » ; consigne du
  cerveau resserrée (une ou deux phrases, trente mots).
- Limites connues : pas d'annulation d'écho véritable (pas de traitement du signal) ; un outil déjà lancé va au
  bout ; la voix SAPI ne se coupe qu'en fin de phrase ; une télé allumée qui dit « arrête » peut arrêter une
  demande en cours (jamais au repos : le guet n'existe que pendant une demande ou une parole).


### 0.30, second volet — « il dit toujours c'est fait, il réfléchit 15 minutes, il tourne en rond » (JB, 17/12)
Diagnostic fait sans ses journaux (PC non joignable). Causes possibles trouvées dans le code, toutes traitées :
- aucune borne de temps (600 s par appel, 25 tours) → `Core._deadline` : interruption à `cerveau.delai_max` (90 s),
  abandon forcé 15 s après (`ForfaitBrain.abort`), réponse `TROP_LONG` ;
- travaux longs lancés par le cerveau pour une demande ordinaire puis exécutés seuls étape par étape → coupés par
  défaut, paragraphe retiré de la consigne quand `travaux.actif` est faux ; compétences proposées coupées aussi ;
- même outil rappelé en boucle → refus au troisième appel identique (`ForfaitBrain._calls`) ;
- « C'est fait » : la consigne le donnait en modèle ; repli `acted` qui l'annonçait même après une erreur d'outil ;
- compréhension : `effort` low → medium ; `fin_vad` 0,5 → 0,7 ; demande avec le mot de réveil tronquée à la
  première pause (`Listener.listen` reprend la suite pendant 0,6 s) ; consigne « dans le doute, redemande ».
À confirmer par son `data/console.log` (lignes `[délai]`, `[chrono]`, `[coupure]`).

## Version 0.31 — lancer un logiciel (17/12/2026)
JB : « je lui ai demandé de lancer NapBuild (entendu “une app build”), pas capable, un temps fou, il dit c'est fait
et rien ne se passe ». Défauts trouvés dans `tools/system.py` et `direct.py` :
- `_verified_launch` déclarait « Vérifié » dès qu'un titre de fenêtre changeait (onglet, horloge) ou qu'un
  programme quelconque démarrait → faux « c'est fait ». Désormais : fenêtre nouvelle (identifiant) ou programme
  nouveau **au nom du logiciel**, sinon « ERREUR : lancé mais rien n'est apparu ».
- `_best` prenait le premier nom contenu dans l'autre (noms courts) → mauvais logiciel lancé. Remplacé par
  `match_app` (ressemblance notée, seuil 0,74 ; 0,84 pour l'ordre direct).
- chaque appel reparcourait tout le Bureau (`rglob`) et lançait PowerShell (`Get-StartApps`) → catalogue en
  mémoire (`app_catalog`), dressé au démarrage, rafraîchi en fond toutes les 10 minutes.
- logiciel sans raccourci : `_hunt` (4 s, 3 niveaux) puis mémorisation dans `data/applications.json`.
- `OPEN` découpait « une » en « un » + « e » (« lance une … » ne marchait pas en direct).
- consigne : un seul appel à `ouvrir_application`, ne pas fouiller le disque après une ERREUR.
Inconnu : où est NapBuild sur son PC (raccourci, dossier de projet ?) ; s'il n'est pas trouvé, lui demander
l'emplacement et l'ajouter à `applications`.

## Version 0.32 — local d'abord (18/12/2026, lot H1 de la mission)

Mission de JB (`MISSION.md`, §5, §9, §11) : Ollama moteur principal, plusieurs profils de modèles, jamais de
bascule vers un modèle en ligne sans son accord.

- **Qui réfléchit** (`cerveau.fournisseur`) : `auto` d'origine. Installation neuve → `ollama`. Installation
  qui a déjà servi (traces dans `data/` : `session.json`, `journal`, `memoire.json`, `console.log`) → reste
  `forfait` ; le choix est écrit une fois dans `data/cerveau_auto.json`. Une config qui dit `forfait` en toutes
  lettres reste aussi sur le forfait. Au premier lancement en forfait, Jarvis propose le local une fois
  (`data/local_propose.json`). « Passe en mode local » (outil `reglages`) est refusé sans rien changer tant
  qu'Ollama ou le modèle du profil ne sont pas prêts.
- **Jamais Claude sans un oui** : `renfort_claude: false` d'origine. En `mixte`, quand le modèle local cale
  (mot DELEGUER, Ollama injoignable, trop d'étapes), Jarvis demande « veux-tu que je passe par Claude, en
  ligne, pour cette demande ? » ; un oui ne vaut que pour cette demande ; ni oui ni non = demande suivante.
  « Tu peux repasser par Claude » l'autorise une fois pour toutes : l'outil vérifie que le mot vient de la
  phrase de JB (`runtime.phrase`), le modèle ne peut pas se l'accorder. Même garde pour repasser en mode
  forfait ou mixte. En mode `ollama`, les missions de fond (agent Claude) sont refusées.
- **Profils** (`cerveau.profils`, `cerveau.profil`) : generaliste, abliterated, developpement, rapide ; chacun
  a `modele` et au besoin `contexte`, `reflexion`, `alias`. Changement à la voix sans relancer : ordre direct
  (« passe en mode développement », « mode rapide », « mode sans filtre ») ou outil `profil_modele`
  (lister / changer). L'ancien modèle est déchargé (`local.unload_others`) : un seul gros modèle à la fois ; la
  conversation est gardée ; le choix est gardé dans `data/reglages_voix.json`. L'ancien réglage
  `ollama_modele` d'une config d'avant est repris comme modèle du profil généraliste.
- **Modèles d'origine** (noms relevés sur ollama.com le 18/12, 4 bits, badge « tools », fenêtre 256 000) :
  generaliste `qwen3.5:9b-q4_K_M` (6,6 Go), abliterated `huihui_ai/qwen3.5-abliterated:9b` (6,6 Go),
  developpement `mimo-v2.6:9b-q4_K_M` (6,6 Go), rapide `qwen3.5:4b-q4_K_M` (3,3 Go). Ce ne sont que des
  candidats de départ, pas un choix : aucun n'a tourné ici. Autres candidats mesurés par le script :
  `gemma4:12b-it-q4_K_M`, `huihui_ai/qwen3-abliterated:14b` (fenêtre maximale 40 000 : inutilisable par
  Hermes), `ornith:9b`, `qwen3:4b-instruct`. Les Qwen plus récents (3.6, 3.8, 4) commencent à 17 Go : trop
  gros pour 16 Go. Qualité du français et fiabilité des appels d'outils : à lire dans le rapport de JB.
- **Vérification au lancement** (`jarvis/local.py`) : service joignable (relancé par `ollama serve` s'il est
  installé mais arrêté), modèle du profil téléchargé ; sinon message clair dit et affiché, les ordres directs
  restent en service. Modèle préchargé en arrière-plan. Le diagnostic liste l'état de chaque profil.
  Erreurs d'Ollama dites en clair (modèle absent, modèle sans outils) ; réglage `think` retiré tout seul pour
  un modèle qui le refuse.
- **`Installer-local.bat`** (`outils/installer_local.py`, liste dans `outils/modeles-candidats.yaml`) : relève
  machine, carte (`nvidia-smi`), mémoire, disque ; installe Ollama par l'installateur officiel
  (`OllamaSetup.exe /VERYSILENT`) s'il manque ; télécharge les 8 candidats (environ 48 Go, question avant) ;
  pour chacun : chargement, premier mot à froid et à chaud, débit, réponse en français, appel d'outil,
  occupation (`/api/ps` : part sur la carte, fenêtre réellement chargée ; `nvidia-smi`), puis variante
  `<modèle>-64k` (`/api/create`, `num_ctx 64000`) et les mêmes mesures à 64 000 ; résumé ; rien n'est changé
  dans `config.yaml`. Options `--court`, `--modeles`, `--profils`, `--sans-telechargement`, `--oui`.
- **Banc Windows** : Ollama installé pour de vrai, `qwen3:1.7b` sur le processeur, script en mode court,
  relance automatique du service, et l'étape d'autotest « Cerveau local » (réponse, appel d'outil réel,
  changement de profil, déchargement). Les rapports sont déposés dans `docs/apercu/`.


## Version 0.33 — pont Hermes (18/12/2026, lot H2 de la mission)

Mission de JB (`MISSION.md`, §4, §10, §11) : Hermes Agent moteur des tâches complexes, relié à Jarvis, qui
garde sa voix, ses ordres directs et son cerveau. Ce qui a été lu chez Hermes : `docs/HERMES.md`.

- **Routage** (`core.ask`) : ordre direct (`direct.py`) → Hermes si la phrase est un travail à construire
  (`hermes.COMPLEXE` : créer / écrire / développer une application, un script, un site, un jeu, un modèle 3D ;
  recherche approfondie ; « dans Blender » ; corriger / tester un code) ou si JB dit « demande à Hermes de… »
  → sinon le cerveau, qui peut lui-même confier un travail (outil `confier_a_hermes`). Hermes absent, coupé ou
  arrêté : la demande revient au cerveau sans erreur (sauf demande nommée : la raison est dite). Une simple
  « cherche sur Internet » reste au cerveau (outil Brave de Jarvis) : c'est plus rapide.
- **Pont** (`jarvis/hermes.py`) : `check` (installé, clé, passerelle relancée au besoin, modèle lu dans la
  configuration de Hermes), `launch`, `events` (flux SSE, reprise par `Last-Event-ID`, repli sur l'état si le
  flux casse), `stop`, `approve`, `clarify`, et `run` qui suit un travail jusqu'au bout (délai
  `hermes.delai_max`, arrêt par « stop » ou le menu). Une conversation Hermes par jour (`hermes.session`).
- **Accords** : Hermes est réglé en `approvals.mode: manual` ; sa demande d'accord devient une question de
  Jarvis (voix ou écran), réponse `once` ou `deny` ; personne pour répondre = refus. Une question ouverte de
  Hermes (`clarify`) reçoit « décide toi-même et continue » (à reprendre avec l'interface du lot H3).
- **Jamais en ligne sans un oui** : `hermes.model_route` lit `model`, `fallback_providers`, `auxiliary`,
  `compression`, `delegation` ; tout ce qui ne vise pas une adresse locale déclenche une question avant chaque
  envoi. Le modèle réellement servi (champ `runtime` de Hermes) est écrit dans `data/journal.log`.
- **Outils de Jarvis pour Hermes** (`jarvis/mcp_serveur.py`) : serveur MCP écrit à la main (HTTP, JSON-RPC,
  sans dépendance), `127.0.0.1:8765/mcp`, clé = celle du serveur API de Hermes, appels d'une page web refusés.
  Sélection d'origine de 23 outils (`hermes.outils`, ou « tous ») ; jamais offerts : ceux qui rappelleraient
  Hermes, changeraient Jarvis ou lui retireraient son modèle. Un outil délicat (liste `SENSIBLES` des travaux
  longs, ou question propre à l'outil) demande toujours l'accord, même si les confirmations sont coupées
  (`registry.forcer`). Éprouvé ici avec le vrai client MCP (paquet `mcp` 2.3).
- **Installateur** (`Installer-hermes.bat`, `outils/installer_hermes.py`) : variante 64k du modèle de
  `hermes.profil` (ou `--modele`, `--secours`) ; installateur officiel `-NonInteractive` ; fusion dans le
  `config.yaml` de Hermes (sauvegarde `config.yaml.avant-jarvis`, le reste intact) : `model` (custom, Ollama,
  `context_length`), `approvals.mode: manual`, `mcp_servers.jarvis` ; `.env` : `API_SERVER_ENABLED`,
  `API_SERVER_KEY` (48 caractères au hasard, gardée d'un passage à l'autre), `HERMES_API_TIMEOUT` ;
  `hermes gateway install --start-now --start-on-login` ; essai réel (réponse, puis outil de Jarvis appelé) ;
  `data/hermes-rapport.txt`. Options de banc : `--leger`, `--outils-min`, `--sans-demarrage-auto`.
- **Au lancement de Jarvis** : si Hermes est installé, serveur d'outils démarré et passerelle relancée si elle
  est arrêtée (fil de fond) ; diagnostic : ligne « Hermes ». Un seul gros modèle sur la carte : celui de
  Jarvis est retiré pendant un travail de Hermes.
- Le délai de 90 s par demande ne coupe pas un travail confié à Hermes par le cerveau (il a son propre délai).
- Tests : `test_hermes_bridge_0_33` (fausse passerelle : flux, accord avec identité, arrêt, délai, échec, clé
  refusée, routage dans le cœur, modèle en ligne refusé puis accepté, serveur MCP, configuration écrite).

**Banc Windows 0.33 (18/12, 3e passage) : 43 / 43 sans échec.** Pour de vrai, processeur seul (2 cœurs, 16 Go) :
- `qwen3:1.7b` refusé par l'installateur (fenêtre maximale 40 960 < 64 000) ; secours `qwen3.5:2b` téléchargé,
  variante `qwen3.5:2b-64k` créée (3,3 Go chargés à 64 000 jetons).
- Hermes 1.0.6 installé par l'installateur officiel en 355 s, dans `%LOCALAPPDATA%\hermes\bin\hermes.exe` ; sa
  configuration d'origine visait `anthropic/claude-opus-4.6` (en ligne) → remplacée par Ollama.
- `hermes gateway install --start-now --no-start-on-login` : passerelle en marche, clé acceptée. 15 groupes
  d'outils actifs d'origine (40 outils) ; avec `--outils-min` il en reste 5 (terminal, file, skills, todo, memory).
- Essai de l'installateur : réponse simple en 160 s (« prett » : petit modèle) ; outil de Jarvis appelé par
  Hermes en 145 s (il cherche l'outil par `tool_search` puis appelle `mcp__jarvis__infos_systeme`), réponse juste.
- Autotest : travail fini en 94 s, 22 événements suivis, mais cette fois le petit modèle a préféré son terminal à
  l'outil de Jarvis (avertissement) ; arrêt en route obtenu en 33 s. Diagnostic : « Hermes prêt (…, local) ».
- Avertissement hors Hermes : « Cerveau local » : `qwen3:1.7b` n'a pas appelé l'outil cette fois (instable).
- Deux passages perdus avant : l'installateur officiel, lancé depuis PowerShell 7, ne trouvait pas `Get-FileHash`
  (variable `PSModulePath` héritée ; sous Windows son nom arrive en majuscules) → retirée avant de lancer
  Windows PowerShell. Ne concerne pas un double-clic sur le .bat, mais le correctif reste.
- Après ce passage : seules des phrases ont changé (nom des outils de Jarvis vus par Hermes) ; non repassé.
- **Jamais essayé pour de vrai** : une demande d'accord de Hermes (seulement avec la fausse passerelle), le
  lancement à l'ouverture de session (`--start-on-login`, avec la question de Windows), une carte graphique, un
  modèle de taille normale, la voix pendant un travail.

Limites connues : le choix du modèle de Hermes attend le rapport de JB (`data/local-rapport.txt`) ; un modèle
de 9 milliards de paramètres avec 64 000 jetons de contexte est à la limite de 16 Go de carte ; la consigne et
les outils de Hermes pèsent lourd au premier tour ; pendant un travail Jarvis ne répond pas à autre chose
(sauf « stop ») ; la réponse de Hermes n'est dite qu'à la fin ; l'espace de travail par projet, l'affichage du
travail en cours et les conversations multiples sont les lots H3 et H5.

## Version 0.34 — interface unique (18/12/2026, lot H3 de la mission)

Mission de JB (`MISSION.md`, §6 et §9) : Jarvis point d'entrée unique, une fenêtre à trois niveaux, zone de
notification, raccourci, premier plan, paramètres sans toucher au code. Choix d'architecture (§6, options 1
et 3) : Hermes reste le moteur, l'interface reste celle de Jarvis ; pas d'Open WebUI ni de Hermes Desktop.

- **Une seule fenêtre** (`jarvis/hud.py` + `jarvis/hud.html`) : page servie sur `127.0.0.1` avec jeton, montrée
  dans une fenêtre d'application Edge ou Chrome (déplaçable, redimensionnable, sombre). Trois niveaux, la même
  page : carte compacte (400×580, coin bas droit), conversation (1000×740), travail (1440×900). La goutte
  reste la forme (dans le coin de l'écran et en tête de la fenêtre) ; l'ancien anneau de la grande fenêtre est
  supprimé.
- **Conversations** (`jarvis/conversations.py`) : un fichier par conversation dans `data/conversations/` ;
  tout ce qui se dit (voix, clavier, fenêtre) va dans la conversation ouverte ; liste, recherche, renommer,
  supprimer ; au lancement, la dernière est reprise si elle a moins de 12 h. Changer de conversation =
  `core.reset()` puis les 8 derniers échanges glissés une fois devant la demande suivante (`core.preface`) :
  indépendant du cerveau (forfait, local, mixte).
- **Pièces jointes** : bouton, glisser-déposer ou coller ; rangées dans `data/pieces/` (30 Mo au plus) ; texte
  court donné tel quel au cerveau (txt, md, csv, pdf, docx, xlsx par `index.extract`), sinon le chemin, qu'il
  ouvre avec ses outils. Une demande avec pièce jointe ne passe pas par les ordres directs.
- **Choix du modèle** : liste des profils de `cerveau.profils` avec leur modèle et « pas téléchargé » si Ollama
  ne l'a pas ; rien n'est présumé (le choix des modèles attend toujours `data/local-rapport.txt`). En mode
  forfait, le profil est seulement retenu pour le mode local.
- **Vue travail** : `core.work` émet le suivi (`travail` : demande, début, fin, note, repos) pour les outils de
  Jarvis (`registry.runtime.apres`, nouveau) comme pour ceux de Hermes (`tool.started` / `tool.completed`) ;
  le serveur tient l'état (actions avec durée et réussite, fichiers, code écrit et commandes, erreurs) et la
  page le relit (`/travail`). Progression : chiffrée seulement pour un travail long (étape i sur n) ; sinon
  nombre d'actions et temps écoulé, sans pourcentage inventé. Bouton Arrêter = `core.cancel`.
- **Question ouverte de Hermes** (`clarify.request`) : `hermes.run(ask=…)` → `core.question` : dite par la voix
  si la demande vient de la voix, affichée dans la fenêtre si elle est ouverte, première réponse retenue ;
  rien en trois minutes = « décide toi-même ».
- **Zone de notification, raccourci, premier plan** (`jarvis/fenetre.py`) : icône `pystray` (la goutte), menu
  (ouvrir, niveaux, paramètres, parler, arrêter, premier plan, masquer, quitter) ; `interface_options.raccourci`
  (Ctrl+Alt+Espace) montre ou range la fenêtre ; premier plan, masquer, taille par l'API Windows (fenêtre
  retrouvée par son titre) ; niveau et premier plan gardés dans `data/interface.json`.
- **Paramètres** : *Clés et API* (`jarvis/coffre.py`) : clés chiffrées par Windows (DPAPI) dans
  `data/coffre.json`, chargées au lancement, retirées de `.env` quand on les enregistre, jamais renvoyées à
  l'écran ni au modèle ; noms réservés refusés (`ANTHROPIC_*`, `PATH`…) ; **API ajoutées** (`data/apis.json`,
  outil `api_externe`) : adresse de base en https, clé en Bearer, en-tête ou paramètre, ajoutée à l'appel par
  Jarvis ; le chemin ne peut pas sortir de l'adresse, pas de redirection suivie, clé masquée dans la réponse.
  *Voix* : voix, moteur, vitesse, phrases dites, écoute après réponse, fin de phrase, coupure, flux, mot de
  réveil, raccourci, essai. *Mémoire* : souvenirs (ajouter, modifier, supprimer), procédures, résumés, mémoire
  et rappel automatiques. *Interface* : niveau, premier plan, réponses à voix haute.
- **Clic sur la goutte** : ouvre la fenêtre (`interface_options.clic: carte`) ; `parler` rend l'ancien
  comportement (champ de saisie + écoute).

Essayé ici (Linux) : 1 test nouveau (`test_interface_unique_0_34`) et la page pilotée dans un vrai Chromium
(conversations, pièce jointe, travail en cours et arrêt, question ouverte, paramètres) sans erreur de page.
Banc Windows : voir `RELAIS.md`.

Limites connues :
- La fenêtre est celle d'Edge ou de Chrome en mode application : pas de WebView2 embarqué.
- Une image jointe n'est donnée que par son chemin : son analyse dépend du cerveau et de ses outils.
- Les réponses ne s'écrivent pas mot à mot dans la fenêtre : elles arrivent entières (la voix, elle, est en flux).
- Une demande d'accord née d'une demande vocale se règle à la voix, pas par un bouton de la fenêtre.
- Changer de conversation pendant une demande est refusé (attendre ou arrêter).

## Version 0.42 — barre « Générations du Studio » (19/12/2026)
**Variante coupée par défaut** (`generations.actif: false`) : la même demande a été livrée le même jour par une autre
session dans l'encadré (`jarvis/studio_suivi.py`, vérifiée avec les vraies créations) ; les deux se poseraient au même
endroit et préviendraient deux fois. À JB de choisir.
JB : voir en permanence les créations du Studio (file, avancement, fin). `jarvis/generations.py` (nouveau, lecture
seule de `GET http://127.0.0.1:8190/studio-api/jobs`, rien de changé côté Studio ni dans les modules de création) :
- `Suivi` : fil discret, lecture toutes les 2,5 s s'il y a des créations actives, 20 s sinon, 30 s si le Studio est
  fermé ; repère les créations vues se terminer → petite notification (bulle + fenêtre, sans la voix ;
  `generations.voix: true` pour qu'il le dise). Ce qui était déjà fini au lancement ne prévient pas.
- % = (segDone + value/max) / nseg si max > 0, sinon temps écoulé / estimate plafonné à 95 %. Temps restant : d'après
  l'allure réelle dès 5 %, sinon d'après l'estimation ; en file : durée estimée.
- `Barre` (Tk) au-dessus de la forme, et bandeau en haut de la fenêtre de Jarvis (`/generations`, avec miniatures) :
  une ligne par création, toute la file visible (10 lignes, puis « + N autres »), montrés seulement s'il y a des
  créations actives ou finies depuis moins de 10 min (`garde_min`). Clic sur une ligne finie = ouvre l'image ou la
  vidéo (`/out/<fichier>`) ; autre ligne ou titre = page du Studio ; croix = retirer la ligne.
- Réglages `generations` (actif, adresse, rythme, repos, garde_min, notification, voix, lignes_max).
- Essais : `tests/test_generations.py` contre `tests/faux_studio.py` (même API) ; étape du banc Windows
  « Générations du Studio » (panneau réellement posé). **Pas essayé contre le vrai Studio de JB** (PC injoignable).

## Version 0.41 — voix coupée et grand panneau de lecture (19/12/2026)
JB : « par défaut elle me parle, mais des fois je voudrais qu'elle se taise et réponde à l'écrit ; le petit bandeau
est trop petit pour suivre ». `Core.set_mute` / `muted` (`voix.muet`, gardé dans `data/reglages_voix.json`,
événement « muet »), `Speaker.say` / `say_stream` muets, ordres directs `muet_oui` / `muet_non`, réglage `muet`
de l'outil `reglages`, raccourci `voix.raccourci_muet` (Ctrl+Alt+M), case dans le clic droit de la forme et dans
l'icône de notification. `widget.Lecture` : panneau Tk à gauche de la forme (texte ~26 px, flux « … », durée de
lecture selon la longueur, clic = fermer). Aussi : demandes écrites dites d'origine (`lecture_choisie`), note de
changement de modèle passée par le flux.

## Version 0.38 — conversation et gros modèle (18/12/2026, retour de JB sur le mode local)
JB : « réponses de 4 mots », « n'a même pas réussi à télécharger des fichiers », « des requêtes toutes simples, il
dit qu'il ne les fait pas », « brancher un 27 ou 32 milliards ».
- **Cause principale des refus (trouvée dans le code, pas dans ses journaux)** : les 90 outils décrits font
  ≈ 50 000 caractères, soit autant que la fenêtre `ollama_contexte` 16384 à eux seuls ; avec la consigne, Ollama
  tronquait sans prévenir. Le modèle perdait sa consigne ou ses outils, annonçait l'action sans l'appeler, et le
  garde-fou `_honnete` remplaçait par « Je n'ai rien fait… ». Corrigé : `registry.pick` (socle de 29 outils +
  familles par mots de la demande + extensions), `OllamaBrain._pick` (liste stable dans une conversation),
  `_fit` (vieux échanges retirés avant de déborder), résultats d'outils bornés, `_measure` (jetons réellement lus
  par Ollama : corrige l'estimation, écrit « fenêtre pleine » dans la console).
- **Style** : `assistant.reponses` = conversation (d'origine) | bref. `STYLE_CONVERSATION` / `STYLE_BREF` dans
  `brain.py` ; ordres directs « réponds plus longuement » / « sois bref » ; `Core.set_style` ;
  `Brain.refresh_system` (la conversation en cours est gardée) ; `phrases_max` ne vaut plus qu'en bref ;
  une remarque ou une humeur n'est plus prise pour un bruit (« Pardon ? »).
- **Flux local** : `OllamaBrain._post` lit la réponse d'Ollama au fil de l'eau quand une voix ou la fenêtre écoute.
- **Téléchargement** : `telecharger` complète l'adresse, reconnaît une page et renvoie ses liens de fichiers,
  nomme le fichier (`nom`, extension d'après le type), refuse un fichier vide ; consigne : chercher l'adresse
  plutôt que dire « je ne peux pas ».
- **Profil gros** : `PROFILS["gros"]` (qwen3.8:27b-q4_K_M, délai 240 s), candidats dans
  `outils/modeles-candidats.yaml` (qwen3.8:27b 18 Go, gemma4:26b-a4b-it-qat 16 Go, bonsai-2:27b 8,3 Go, relevés
  sur ollama.com le 18/12), `installer_local.py --profils gros --sans-hermes --choisir` (mesure « en vrai » avec
  la consigne et les outils, `choose`), `Installer-gros-modele.bat`, « installe le gros modèle ».
  `Installer-local.bat` seul ne télécharge pas le profil gros.
- Non fait : variante 64k du gros modèle pour Hermes ; choix d'outils pour Claude (inutile, sa fenêtre est grande).

## Version 0.37 — finitions (18/12/2026, lot H6 de la mission)

Mission de JB (`MISSION.md`, §14, §16, §17) : surveiller la mémoire vive et celle de la carte, la partager avec
ComfyUI, démarrer seul les services, se relever d'un redémarrage de Windows, passer les 17 essais de
validation avec mesures, documenter les composants.

- `jarvis/ressources.py` : mémoire vive (psutil), carte NVIDIA (`nvidia-smi`, absent = pas de carte), modèles
  d'Ollama en mémoire, ComfyUI (`/queue`, `/system_stats`, `/free`) ; fil de mesure (20 s), pics, alertes (une
  par sujet toutes les 6 h : mémoire vive pleine, modèle à cheval carte / processeur, carte pleine sans raison) ;
  partage : `avant_generation` (Ollama déchargé), `apres_generation` (ComfyUI rend la carte s'il n'a plus de
  file), `avant_reponse` (d'après la dernière mesure, sans appel réseau quand ComfyUI est arrêté), `liberer`.
- `jarvis/services.py` : état et relance d'Ollama, Hermes, serveur d'outils, ComfyUI (`creation.lancement`) ;
  garde (`tick` : 3 essais, pause 10 min, panne et retour dits une fois) ; `local_only` (services ouverts au
  réseau) ; démarrage avec Windows (clé « Run » de la session → `outils/demarrage.pyw`, l'ancien `.bat` du
  dossier Démarrage est retiré) ; session (`data/session.json` : battement, travail en cours, arrêt voulu ou
  non, redémarrage reconnu par l'heure de démarrage de Windows) ; reprise (`data/reprise.json`, « reprends »).
- `jarvis/tools/ressources.py` : outils `ressources` (etat, liberer) et `services` (etat, relancer,
  demarrage_windows, reprendre) : 88 outils. `direct.py` : 7 ordres sans IA de plus.
- Branchements : `creation.py` (ComfyUI lancé à la demande, carte rendue avant et après), `brain.py`
  (`avant_reponse` avant chaque réponse locale), `core.hermes_run` et `projets.work` (travail noté dans la
  session), `__main__` (session ouverte et fermée, `--demarrage`, `--demarrage-windows`, `--validation`,
  diagnostic complété), `hud.py` / `hud.html` (Paramètres → onglet Système).
- `jarvis/validation.py` + `Validation.bat` : autotest complet puis les 17 essais de §17, chacun OK / ÉCHEC /
  NON ESSAYÉ avec la raison, mesures (transcription, premier mot, débit, mémoire), rubrique « à faire à la
  voix ». L'essai 16 coupe Internet dans le programme (connexions et noms extérieurs refusés, relais retirés),
  pas sur le PC. Rapport `data/validation-rapport.txt`.
- Réglages : `ressources` (actif, periode, partage, liberer_comfyui, alerte_ram, alerte_carte, marge_mo),
  `services` (actif, periode, essais, repos, reprise), `creation.lancement`, `creation.demarrage`.
- Documentation : `docs/COMPOSANTS.md` (composants, ports, fichiers, essais, dépannage), README (« Finitions »).
- Essais : `test_finitions_0_37` (faux Ollama et faux ComfyUI locaux) ; autotest : « Mémoire et carte
  graphique » (ComfyUI simulé, vrai Ollama déchargé), « Services » (sur le banc : Ollama arrêté pour de vrai
  puis relancé par la garde ; registre Windows écrit, relu, remis ; lanceur exécuté depuis un autre dossier).
- Pas fait dans ce lot : réponse en flux d'un modèle local (`OllamaBrain` répond d'un bloc) ; réouverture de la
  fenêtre au niveau où elle était ; vrai ComfyUI et vraie carte NVIDIA (ni l'un ni l'autre sur le banc).

- **Banc Windows 0.37 (passage 50294852799, commit 510ff2f) : autotest 51 / 51 sans échec**, installation en un clic réussie. Validation : 13 OK sur 17 ; essais 10 et 11 en échec (le petit modèle du banc, llama3.2:3b, n'écrit pas le fichier demandé à Hermes : à refaire avec un modèle capable, sur le PC de JB) ; 6 (pas de modèle abliterated sur le banc) et 7 (pas de clé Brave) non essayés.

## Version 0.36 — vibe coding (18/12/2026, lot H5 de la mission)

Mission de JB (`MISSION.md`, §8) : créer des logiciels en discutant, un espace par projet avec contexte,
historique et mémoire, Git pour revenir en arrière, projets existants, Blender. Étude « Hermes seul ou
OpenCode » : `docs/VIBE.md` (Hermes seul, contrôle extérieur par Jarvis ; à rouvrir après les essais chez JB).

- `jarvis/projets.py` : registre (`data/projets.json`), création / adoption d'un dossier, `.jarvis/` par projet
  (projet.json, historique.jsonl, MEMOIRE.md, commandes.txt, sorties), Git (init, exclusion locale de `.jarvis/`,
  version avant et après chaque travail, retour en arrière par `git revert` : rien n'est perdu), commandes de
  lancement et de test (annoncées par Hermes, gardées, sinon devinées), contrôle réel (`test`, `launch`, `check`),
  boucle `work` (Hermes → contrôle → correction redemandée avec la vraie sortie, `corrections_max`), contexte
  donné à Hermes (`context`), routage des phrases (`route`).
- `jarvis/tools/projets.py` : outil `projet` (16 actions) pour le cerveau, les ordres directs et la fenêtre.
- `jarvis/tools/blender.py` : outil `blender` (etat, script, ouvrir) ; Blender trouvé seul, script exécuté sans
  fenêtre (`--background --python-exit-code 1 --python`), fichiers créés relevés, accord demandé pour un script.
- `core.py` : `_route_projet` avant `_route_hermes` ; `hermes_run` (résultat complet, session / consigne / clé de
  mémoire par projet). « Demande à Hermes de… » reste un travail libre, sans projet. Rien ne part (Hermes
  arrêté, modèle en ligne refusé) : pas de projet créé, le cerveau répond comme avant.
- `direct.py` : 11 ordres de projet sans IA ; `hud.py` / `hud.html` : projet ouvert affiché, `/projets`, `/projet`.
- Hermes reçoit l'outil `blender` par MCP, jamais l'outil `projet` (pas de boucle).
- Réglages : `projets` (actif, dossier, suite, veille_minutes, verifier, lancer_apres, corrections_max,
  delai_test, observation, editeurs), `blender` (chemin, delai_max).
- Essais : `test_projets_0_36` (faux Hermes qui écrit de vrais fichiers ; vrais Git et Python) ; autotest :
  « Projets » (agent simulé, tout le reste réel), « Projet : Hermes écrit un programme pour de vrai »
  (facultatif), « Blender par script » (facultatif si Blender absent). Banc : Blender installé par Chocolatey.
- Essayé dans le conteneur : le script Blender de l'autotest avec le vrai moteur Blender 5.3.1 (module `bpy`,
  pas le programme Windows) : cube créé, .blend relu, export STL, script faux signalé.

- **Banc Windows : 49 / 49** (a22a4f7). Vrai Hermes 1.0.7 : programme écrit dans le projet puis lancé par Jarvis ; vrai Blender 5.3 : cube créé, enregistré, relu. Non vu : gros projet, gros modèle, PC de JB.

## Version 0.35 — voix naturelle (18/12/2026, lot H4 de la mission)

Mission de JB (`MISSION.md`, §7) : converser comme avec un mode vocal, sans cliquer ni redire le mot de réveil,
parler longtemps avec des hésitations sans être coupé, appui-pour-parler facultatif, transcription simultanée,
réglage de la voix, du volume et de la vitesse. La voix native de Hermes ne se branche pas sur une autre
interface (`docs/HERMES.md`) : c'est la voix de Jarvis qui est étendue. Module nouveau : `jarvis/ecoute.py`
(tout ce qui s'essaie sans micro).

- **Conversation continue** (`voix.conversation: continue`, d'origine) : après le réveil, l'écoute reste ouverte
  sans mot de réveil pendant `conversation_veille` secondes de silence (45) après chaque réponse ; « merci » met
  en veille. Dans cette écoute (transcription stricte), un bruit ou des mots douteux sont ignorés et ne
  referment plus la conversation (`hear` dans `run_voice`) ; un mot seul n'est accepté que s'il est une réponse
  courante (`voice.SHORT_OK` : oui, non, merci, d'accord, stop…). « Mode conversation » / « arrête la
  conversation continue » basculent à la voix (gardé dans `data/reglages_voix.json`) ; `conversation: suivi`
  rend l'ancien comportement. Événement `conversation` (ouverte / veille) → pastille « ● à l'écoute ».
- **Pauses tolérées** (`ecoute.patience`) : silence de fin = `fin_vad` jusqu'à 4 s de parole, puis croissant
  jusqu'à `pause_longue` (2,5 s) à 12 s de parole ; le repli au silence suit (patience + 0,6 s). Durée maximale
  d'une prise de parole : `duree_max` (300 s, au lieu de 30).
- **Phrase en suspens** (`ecoute.unfinished`) : texte fini par « et », « que », « de », « euh »…, une virgule
  ou des points de suspension (même si la transcription a mis un point après « et ») → nouvelle écoute de
  `pause_longue` secondes, morceaux recollés (`ecoute.join`), jusqu'à 6 reprises ; ce qui est dit pendant la
  transcription n'est pas perdu.
- **Longue demande** : « écoute-moi jusqu'au bout », « laisse-moi t'expliquer »… → `Listener.dictate` avec la
  formule de fin « à toi », « j'ai fini », « c'est tout » (ou 12 s de silence) ; le tout part comme une seule
  demande. La dictée à recopier reste à part.
- **Appui-pour-parler** : `voix.appui_parler` (« ctrl droite » d'origine, vide = aucune). `ecoute.KeyWatch` lit
  l'état du clavier 40 fois par seconde (`GetAsyncKeyState`, pas de crochet clavier) : tenue 0,25 s = écoute
  ouverte ; relâchée = phrase finie ; une frappe brève ou Ctrl droite prise dans un raccourci (Ctrl+C) ne fait
  rien. Pendant l'appui : ni seuil ni silence ; la dernière demi-seconde d'avant est gardée (`Listener.ring`) ;
  si Jarvis parlait, elle se tait. Le bouton 🎙 de la fenêtre tenu 0,3 s fait pareil (`/micro {appui}`, relâché
  d'office après 3 min si la page disparaît) ; clic bref = comme avant.
- **Transcription en direct** (`ecoute.Live`, `voix.transcription_directe`) : pendant l'enregistrement, un
  calcul à part (un seul à la fois, toutes les 0,7 s ; petit modèle sur le processeur, grand sur la carte)
  transcrit ce qui est dit ; par blocs de 10 s figés aux pauses pour borner le coût ; événement `dictee` →
  bulle provisoire dans la fenêtre, remplacée par la demande retenue (transcription finale).
- **Réponse au fil de l'eau dans la fenêtre** : `core.ask` relaie chaque morceau écrit par le cerveau
  (événement `flux`) à la fenêtre en plus de la voix ; bulle provisoire remplacée par la réponse finale.
  Cerveau Claude seulement : `OllamaBrain` répond d'un bloc (`stream: False`).
- **Sa voix** : `voix.volume` (0 à 100, appliqué à la lecture : pygame et SAPI) ; ordres directs « parle plus
  fort / moins fort / plus vite / plus lentement » (crans de 20 % et 12 %) ; réglages `volume_voix`,
  `conversation`, `veille_conversation`, `pauses_tolerees` dans l'outil `reglages` ; écran Voix : volume,
  conversation, veille, pauses, transcription en direct, touche d'appui-pour-parler.
- **Raccourcis** : `ecoute.native_hotkey` (`RegisterHotKey` de Windows) pour Ctrl+Alt+J et Ctrl+Alt+Espace,
  bibliothèque `keyboard` en secours.
- Robustesse : un micro muet ne bloque plus l'écoute jusqu'à la durée maximale.

Essayé ici (Linux) : 2 tests nouveaux (`test_voix_naturelle_0_35`, `test_boucle_vocale_0_35`) ; la page
pilotée dans un vrai Chromium (bulle provisoire, réponse mot à mot, bouton tenu, pastille, écran Voix) sans
erreur de page. Ni Whisper ni la synthèse ne sont joignables d'ici : l'essai réel est celui du banc Windows
(étape « Voix naturelle », voir `RELAIS.md`).

Limites connues :
- En conversation continue, une autre voix dans la pièce (télé, appel) peut être prise pour une demande pendant
  les 45 s : dire « merci », baisser `conversation_veille`, ou repasser en `suivi`.
- La patience coûte du délai : après une longue phrase (12 s et plus), elle attend 2,5 s de silence avant de répondre.
- Le texte affiché en direct vient d'un petit modèle sur le processeur : il peut différer du texte retenu.
- La touche d'appui-pour-parler n'est prise en compte qu'au lancement.
- Pendant qu'une demande est en cours, l'appui-pour-parler n'interrompt pas (dire « stop »).
