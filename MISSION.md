# MISSION — Transformation de Jarvis en assistant IA local généraliste, vocal et agentique

Document de JB, reçu le 18/12/2026, recopié tel quel. C'est le cahier des charges de la suite de Jarvis.
L'avancement se suit dans `RELAIS.md`, pas ici.

## 1. Objectif général

Je souhaite faire évoluer mon Jarvis existant pour en faire un véritable assistant personnel intelligent, comparable dans son fonctionnement à ChatGPT, Claude et aux agents de développement autonomes, mais fonctionnant prioritairement en local sur mon ordinateur.

Je ne veux pas simplement un chatbot ni un assistant limité à des commandes prédéfinies. Je veux une IA généraliste capable de converser naturellement, de comprendre mes intentions, de réfléchir, de rechercher des informations, d'utiliser des outils, de créer des logiciels et d'agir sur mon ordinateur.

Je souhaite notamment pouvoir faire du vibe coding entièrement à l'oral, sans avoir à rédiger mes instructions.

## 2. Configuration matérielle

Mon ordinateur fonctionne sous Windows 11 et dispose notamment de :

- NVIDIA RTX 5080 avec 16 Go de VRAM.
- 32 Go de RAM.
- Un processeur performant.
- Ollama déjà installé.
- Un Jarvis personnel déjà en cours de développement.

L'ensemble doit être optimisé pour cette configuration. Vérifier les caractéristiques réelles de la machine avant de procéder aux installations.

## 3. Préserver le Jarvis existant

Avant toute modification, analyser intégralement l'architecture actuelle de Jarvis, ses fichiers, ses dépendances et ses fonctionnalités.

Conserver impérativement :

- Les commandes rapides exécutées sans solliciter inutilement un LLM.
- Le contrôle de Windows.
- Le lancement des applications.
- La recherche et l'indexation des fichiers.
- Les fonctionnalités vocales déjà opérationnelles.
- Les API déjà configurées.
- Les automatisations existantes.
- Les autres modules déjà développés.

Ne pas reconstruire Jarvis depuis zéro.

Effectuer une sauvegarde ou créer un point de restauration Git avant toute modification importante.

## 4. Installer et intégrer Hermes Agent

Utiliser Hermes Agent de Nous Research comme moteur agentique principal pour les tâches complexes.

Dépôt officiel :
https://github.com/NousResearch/hermes-agent

Documentation :
https://hermesagent.com/docs

Analyser la dernière version stable disponible et installer les composants nécessaires sur Windows.

Privilégier une installation native lorsque celle-ci est pleinement fonctionnelle. N'utiliser WSL2 ou Docker que si cela apporte un réel avantage technique.

Configurer Hermes pour qu'il puisse utiliser :

- Les modèles locaux d'Ollama.
- Les outils de Jarvis.
- Les API externes.
- Les fichiers et dossiers autorisés.
- Les terminaux et scripts.
- Les outils de développement.
- Les extensions MCP.
- Les compétences réutilisables.
- Une mémoire persistante.

Hermes doit pouvoir décomposer une demande complexe en plusieurs actions, utiliser les outils nécessaires, contrôler les résultats obtenus, corriger ses erreurs et poursuivre la tâche.

Il ne doit pas se limiter à produire des conseils ou à expliquer ce que je devrais faire moi-même lorsqu'il dispose des outils permettant de réaliser la tâche.

## 5. Intégration d'Ollama et sélection des modèles

Conserver Ollama comme moteur principal d'inférence locale.

Adresse habituelle de l'API :
http://127.0.0.1:11434

Endpoint compatible OpenAI, si nécessaire :
http://127.0.0.1:11434/v1

Mettre en place une architecture permettant de changer facilement de modèle sans modifier le code de Jarvis.

Je souhaite disposer de plusieurs profils :

**Profil généraliste**

Un modèle performant en français, capable de discuter naturellement, de raisonner, d'analyser des documents, d'utiliser des outils et de programmer occasionnellement.

**Profil Abliterated**

Un modèle généraliste communautaire de type Abliterated, privilégiant une conversation ouverte, directe et peu restrictive sur les sujets légitimes.

Étudier notamment les modèles Huihui-AI et les variantes Qwen généralistes disponibles.

Ne pas sélectionner automatiquement un modèle uniquement parce qu'il est présenté comme non censuré. Vérifier également sa qualité de raisonnement, son français, sa stabilité et sa capacité à effectuer des appels d'outils.

**Profil développement**

Un modèle spécialisé dans la programmation et la résolution de problèmes techniques complexes.

**Profil rapide**

Un modèle léger pour les réponses simples, l'analyse des intentions et les tâches nécessitant une très faible latence.

Identifier les meilleurs modèles réellement disponibles au moment de l'installation.

Comparer notamment les modèles généralistes Qwen, leurs variantes Abliterated et les autres familles récentes pertinentes.

Privilégier initialement les modèles quantifiés en 4 bits pouvant fonctionner confortablement avec 16 Go de VRAM.

Vérifier la compatibilité avec les exigences de contexte de Hermes, notamment pour les tâches agentiques longues. Ne pas confondre la longueur de contexte théorique du modèle avec celle réellement utilisable sur ma machine.

Tester réellement les performances avant de choisir les modèles définitifs.

Permettre une sélection manuelle du modèle et, si cela fonctionne correctement, un routage automatique selon la nature de la demande.

Éviter de charger simultanément plusieurs gros modèles en VRAM.

## 6. Interface graphique intégrée à Jarvis

Je veux utiliser Jarvis comme point d'entrée unique.

Lorsque je clique sur l'icône Jarvis dans Windows ou que j'utilise son raccourci, je souhaite voir apparaître une interface moderne, sous forme de carte ou de fenêtre flottante.

Cette interface doit être :

- Moderne, sobre et intuitive.
- Disponible en mode sombre.
- Déplaçable et redimensionnable.
- Réductible dans la zone de notification Windows.
- Éventuellement maintenue au premier plan.
- Accessible rapidement par un raccourci clavier.
- Utilisable sans ouvrir manuellement plusieurs logiciels ou terminaux.

Prévoir trois niveaux d'affichage :

**Mode compact**

Petite carte flottante permettant de parler à Jarvis, de consulter ses réponses et d'accéder aux principales commandes.

**Mode conversation**

Interface complète similaire à ChatGPT, avec historique, conversations multiples, pièces jointes, choix du modèle, microphone et réponses écrites ou vocales.

**Mode travail**

Espace agrandi pour le développement, les recherches complexes et les tâches agentiques.

Afficher les fichiers concernés, les actions réalisées, les résultats, le code, les erreurs, les tests et la progression des tâches.

Étudier en priorité les possibilités suivantes :

1. Utiliser Hermes Agent comme backend et conserver ou améliorer l'interface actuelle de Jarvis.
2. Réutiliser les composants de Hermes Desktop lorsque leur architecture et leur licence le permettent.
3. Intégrer une interface web locale dans Jarvis via WebView2, Tauri, Electron ou une technologie adaptée à l'architecture existante.
4. Utiliser Open WebUI uniquement si son intégration permet de gagner du temps ou d'obtenir des fonctionnalités réellement utiles qui ne sont pas déjà disponibles.

Ne pas installer systématiquement Open WebUI et Hermes Desktop ensemble.

L'objectif est d'éviter les doublons et de disposer d'une seule interface cohérente, portant l'identité de Jarvis.

Si une intégration directe de Hermes Desktop est trop complexe, privilégier la communication avec Hermes par ses interfaces officielles plutôt que de tenter d'intégrer artificiellement sa fenêtre Windows.

## 7. Conversation vocale naturelle

Cette fonctionnalité est essentielle.

Je veux pouvoir converser oralement avec Jarvis aussi naturellement que possible, comme avec le mode vocal de ChatGPT.

Je ne veux pas être obligé de cliquer sur un microphone avant chaque phrase.

Mettre en place :

- Un mode de conversation continue.
- Un mode push-to-talk facultatif.
- Un mot d'activation Jarvis, si pertinent.
- La détection automatique du début et de la fin de mes phrases.
- La transcription en temps réel ou quasi réel.
- Une réponse vocale naturelle en français.
- La possibilité d'interrompre Jarvis lorsqu'il parle.
- La possibilité de corriger ou de compléter mes instructions.
- La conservation du contexte conversationnel.
- Une transcription écrite simultanée.
- Un réglage de la voix, du volume et de la vitesse.

Étudier les composants suivants :

- Faster-Whisper pour la reconnaissance vocale locale.
- Silero VAD pour la détection de la parole.
- Kokoro, Piper ou un moteur local plus performant pour la synthèse vocale française.
- OpenWakeWord ou une solution équivalente pour le mot d'activation.

Vérifier en priorité les fonctionnalités vocales natives de Hermes avant de développer des composants supplémentaires.

Je veux pouvoir parler naturellement, parfois pendant plusieurs minutes, avec des hésitations et des corrections, sans que Jarvis interprète chaque petite pause comme la fin définitive de ma demande.

Optimiser la latence et empêcher Jarvis de retranscrire sa propre voix lorsqu'il parle.

Ne pas utiliser les services vocaux payants de ChatGPT, ElevenLabs ou d'autres fournisseurs cloud par défaut.

La reconnaissance vocale et la synthèse vocale doivent pouvoir fonctionner hors connexion après téléchargement des modèles nécessaires.

## 8. Vibe coding autonome

Je veux pouvoir créer des logiciels et des outils simplement en discutant avec Jarvis.

Par exemple :

« Jarvis, crée-moi un petit logiciel de gestion de mes factures, avec une interface moderne, une base de données locale et la possibilité d'exporter en Excel. »

Jarvis doit pouvoir :

- Comprendre le besoin.
- Me poser des questions uniquement lorsqu'elles sont réellement nécessaires.
- Proposer une architecture.
- Créer les fichiers et dossiers.
- Choisir les technologies adaptées.
- Écrire le code.
- Installer les dépendances nécessaires.
- Lancer le programme.
- Effectuer des tests.
- Diagnostiquer les erreurs.
- Corriger automatiquement les problèmes.
- Me présenter le résultat.
- Continuer les modifications selon mes instructions orales.

Je veux également pouvoir travailler sur un projet existant, notamment avec Android Studio, VS Code, Python, Blender ou d'autres logiciels.

Étudier si Hermes seul remplit correctement ce rôle ou s'il est préférable de lui connecter un agent de développement complémentaire, par exemple OpenCode ou un équivalent compatible avec Ollama.

Ne pas multiplier les agents inutilement.

Prévoir un espace de travail par projet, avec son propre contexte, son historique et sa mémoire.

Utiliser Git lorsque cela est pertinent afin que je puisse revenir facilement en arrière.

## 9. Accès à Internet et aux API

Jarvis doit pouvoir rechercher des informations récentes sur Internet de façon autonome.

J'ai ou je pourrai fournir des clés API, notamment Brave Search API.

Configurer :

- Brave Search.
- La consultation de pages Internet.
- L'extraction du contenu des pages.
- La consultation des documentations techniques.
- Le téléchargement de ressources autorisées.
- L'analyse et la comparaison de plusieurs sources.
- La citation des sources dans les réponses.
- L'automatisation d'un navigateur lorsque nécessaire.

Étudier Playwright ou les outils natifs de Hermes pour le pilotage d'un navigateur.

Je veux pouvoir ajouter ultérieurement de nouvelles API depuis une interface de paramètres, sans avoir à modifier manuellement le code source.

Stocker les clés API de manière sécurisée. Ne jamais les afficher dans les conversations, les journaux publics ou les dépôts Git.

Les recherches Internet et les API externes sont naturellement autorisées lorsque nécessaires, mais le raisonnement principal doit rester local.

Ne jamais basculer automatiquement vers un modèle cloud sans mon accord.

## 10. Actions autonomes et contrôle de l'ordinateur

Jarvis doit pouvoir utiliser les outils disponibles sur mon ordinateur en fonction de mes demandes.

Il doit notamment pouvoir :

- Rechercher et analyser des fichiers.
- Créer des documents.
- Manipuler des dossiers.
- Exécuter des scripts.
- Contrôler des applications.
- Programmer.
- Utiliser des logiciels de création.
- Effectuer des recherches complexes.
- Enchaîner plusieurs actions pour atteindre un objectif.
- Créer de nouvelles compétences réutilisables.

Je ne veux pas devoir programmer manuellement une commande pour chaque tâche possible.

Hermes doit permettre à Jarvis de découvrir et de combiner les outils existants, de construire de nouvelles compétences lorsque nécessaire et de les réutiliser ultérieurement.

Exemple :

« Jarvis, ouvre Blender et construis-moi un modèle 3D d'une hélice à quatre pales. »

Il doit être capable d'identifier une méthode appropriée, par exemple la génération et l'exécution d'un script Python pour Blender, sans nécessiter qu'une commande spécifique de création d'hélice ait été préalablement développée.

Privilégier les API, scripts et interfaces programmatiques pour contrôler les logiciels. Utiliser le pilotage visuel de l'interface graphique lorsque les autres solutions sont insuffisantes.

Prévoir des autorisations adaptées et une confirmation pour les opérations sensibles, destructives, irréversibles, financières ou impliquant l'envoi de données personnelles à des tiers.

Ne pas demander de confirmation inutile pour chaque opération ordinaire dans un espace de travail autorisé.

## 11. Routage intelligent des demandes

Mettre en place un orchestrateur central qui choisit automatiquement la méthode la plus adaptée.

Exemples :

- « Monte le volume » : commande directe, sans LLM.
- « Ouvre Android Studio » : commande directe.
- « Retrouve ma facture de novembre » : recherche dans l'index local.
- « Explique-moi ce concept » : modèle généraliste local.
- « Fais une recherche sur Internet » : Hermes avec Brave.
- « Crée-moi une application » : Hermes en mode agentique ou agent de développement associé.
- « Crée un modèle 3D dans Blender » : Hermes et outils Blender.
- « Génère-moi une vidéo » : transmission au module Jarvis Studio et à ComfyUI, si disponibles.

Je ne dois pas être obligé de choisir manuellement un mode avant chaque demande.

Jarvis doit comprendre mon intention et mobiliser automatiquement les composants nécessaires.

Les commandes simples doivent rester extrêmement rapides.

## 12. Mémoire et apprentissage

Je veux que Jarvis s'améliore progressivement à mesure que je l'utilise.

Mettre en place une mémoire locale persistante comprenant :

- Mes préférences.
- Mes habitudes de travail.
- Mes projets.
- Les décisions prises.
- Les compétences acquises.
- Les erreurs déjà rencontrées.
- Les solutions qui ont fonctionné.
- Les conversations importantes.
- Les informations relatives à mes logiciels et à mes outils.

Privilégier les capacités natives de Hermes lorsqu'elles sont adaptées.

Relier cette mémoire à l'indexation et aux fonctionnalités déjà présentes dans Jarvis.

Éviter de transmettre systématiquement l'intégralité de la mémoire au modèle. Effectuer une récupération contextuelle des informations pertinentes.

Prévoir une interface permettant de consulter, modifier et supprimer les informations mémorisées.

Les nouvelles compétences créées automatiquement doivent être testables, réversibles et distinctes du cœur stable de Jarvis.

## 13. Intégration future de Jarvis Studio

Prévoir une architecture extensible permettant d'intégrer mon projet Jarvis Studio, notamment autour de ComfyUI.

Jarvis doit à terme pouvoir piloter les workflows de création d'images et de vidéos, l'amélioration de résolution et les autres outils créatifs locaux.

Je veux pouvoir donner des instructions créatives à l'oral depuis la même interface.

Prévoir une gestion des ressources GPU afin d'éviter que ComfyUI, Ollama et les modèles vocaux saturent simultanément la VRAM.

## 14. Performances et confidentialité

L'objectif est de tirer le meilleur parti de ma RTX 5080.

Prévoir :

- L'accélération GPU lorsque pertinente.
- L'utilisation du processeur pour les tâches légères si cela libère la VRAM.
- Le chargement et déchargement intelligent des modèles.
- La gestion du cache.
- Les réponses en streaming.
- La synthèse vocale progressive, sans attendre systématiquement la réponse complète.
- La surveillance de la consommation de RAM et de VRAM.
- La gestion des erreurs et des services indisponibles.
- Le démarrage automatique des services nécessaires.
- La récupération après un redémarrage de Windows.
- Un bouton d'arrêt des tâches en cours.

Les services locaux doivent rester accessibles uniquement depuis la machine par défaut, sauf configuration volontaire d'un accès distant sécurisé.

L'ensemble doit fonctionner gratuitement après installation, hors éventuels coûts des API externes explicitement utilisées.

Ne pas imposer d'abonnement.

## 15. Personnalité de Jarvis

Jarvis doit se comporter comme un assistant personnel compétent, naturel, réactif et autonome.

Il doit pouvoir discuter librement des sujets généraux et techniques, donner des réponses directes, explorer des idées inhabituelles et adapter son niveau de détail à mes besoins.

Il doit distinguer les situations dans lesquelles je veux simplement discuter de celles dans lesquelles je lui demande d'agir.

Il doit éviter les réponses génériques et les explications inutiles lorsqu'une action concrète est attendue.

Il doit être capable de reconnaître ses incertitudes, de vérifier les informations et de ne jamais prétendre avoir effectué une action qui n'a pas réellement été réalisée.

## 16. Méthode d'implémentation

Je ne souhaite pas recevoir uniquement un tutoriel théorique.

Je veux que tu utilises les accès et les outils dont tu disposes pour réaliser concrètement les installations et les modifications nécessaires.

Procéder dans cet ordre :

1. Auditer le Jarvis existant.
2. Sauvegarder l'existant.
3. Vérifier les documentations officielles et les versions disponibles.
4. Installer Hermes Agent et les dépendances manquantes.
5. Connecter Hermes à Ollama.
6. Sélectionner, télécharger et tester les modèles adaptés.
7. Configurer les outils Internet et les API.
8. Intégrer les moteurs vocaux locaux.
9. Connecter les fonctionnalités actuelles de Jarvis à Hermes.
10. Adapter ou développer l'interface graphique unifiée.
11. Implémenter le routage intelligent.
12. Tester le fonctionnement de bout en bout.
13. Corriger les erreurs constatées.
14. Optimiser les performances.
15. Documenter les composants installés et leur configuration.

Réutiliser autant que possible les composants open source éprouvés plutôt que de redévelopper des fonctionnalités existantes.

Si une fonctionnalité native de Hermes répond déjà à mon besoin, l'exploiter en priorité.

Si un composant est incompatible avec Windows, ma configuration matérielle ou mon Jarvis, rechercher une alternative fonctionnelle.

## 17. Tests de validation obligatoires

Avant de considérer le travail comme terminé, effectuer les tests suivants :

- Lancement de Jarvis depuis son icône Windows.
- Ouverture de la carte flottante.
- Conversation textuelle avec un modèle local.
- Conversation vocale bidirectionnelle en français.
- Interruption d'une réponse vocale.
- Conversation avec un modèle Abliterated.
- Recherche Internet avec Brave.
- Recherche d'un fichier sur mon PC.
- Ouverture d'une application.
- Création d'un petit logiciel complet à partir d'une demande orale.
- Modification d'un projet existant.
- Exécution et vérification de tests logiciels.
- Création d'un objet simple dans Blender via un outil automatisé, si Blender est installé.
- Mémorisation et récupération d'une préférence.
- Changement de modèle.
- Fonctionnement conversationnel hors connexion.
- Vérification de l'absence de régression dans le Jarvis initial.

Mesurer également la latence de la transcription, le temps avant le début d'une réponse, la vitesse de génération et l'occupation mémoire.

Ne pas déclarer une fonctionnalité opérationnelle si elle n'a pas été effectivement testée.

## Résultat final attendu

Je veux disposer d'un véritable Jarvis personnel, local, vocal, généraliste, extensible et agentique.

Une seule interface, capable de discuter avec moi, de rechercher sur Internet, de coder, de créer des outils, de manipuler mes fichiers, d'utiliser mes applications et de réaliser des tâches complexes.

Hermes doit enrichir Jarvis, pas le remplacer.

Ollama doit rester le moteur IA local.

Les fonctionnalités déjà développées doivent être conservées.

L'objectif est que je puisse ouvrir Jarvis, commencer à parler naturellement et obtenir une réponse ou une action concrète, sans avoir à me préoccuper des différents logiciels et moteurs qui travaillent derrière l'interface.
