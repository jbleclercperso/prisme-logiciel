# Jarvis — assistant vocal personnel pour Windows

Vous dites « Hey Jarvis », vous parlez, il agit sur le PC et répond à voix haute.
Depuis la 0.32, le cerveau est **local** (Ollama, sur votre carte graphique) : rien ne part en ligne sans votre
accord. Claude, **sur votre forfait** (Pro / Max, sans clé API), reste possible : en renfort sur un oui, ou en
mode forfait comme avant.

## Installation (5 minutes)

1. Installer **Python 3.11 ou 3.12** depuis https://www.python.org/downloads/ en cochant **« Add python.exe to PATH »**.
   (Évitez 3.13+ pour l'instant : certaines bibliothèques audio n'ont pas encore de version précompilée.)
2. Décompresser ce dossier, par exemple dans `C:\Jarvis`.
3. Double-cliquer sur **`install.bat`** : il crée l'environnement et installe tout.
4. Double-cliquer sur **`Installer-local.bat`** : Ollama et les modèles locaux (voir « Faire tourner Jarvis en
   local »). Pour passer par le forfait Claude à la place : `Connexion-Claude.bat`, puis
   `fournisseur: forfait` dans `config.yaml`.
5. Double-cliquer sur **`Jarvis.bat`** : la forme apparaît dans le coin de l'écran, sans fenêtre de terminal.

Au premier lancement vocal, Jarvis télécharge le modèle de reconnaissance vocale (~500 Mo) : c'est normal.

## Utilisation

| Pour… | Faites |
|---|---|
| Réveiller Jarvis | Dis **« Jarvis »**, seul ou en début de phrase (« Jarvis, ouvre Chrome »), ou **clique sur la forme**, ou **Ctrl+Alt+J** |
| Enchaîner (0.35 : conversation continue) | Une fois réveillé, il t'écoute **sans mot de réveil** : après chaque réponse (bip court), parle quand tu veux. Il retourne en veille après 45 s de silence ou sur « merci ». « Mode conversation » / « arrête la conversation continue » changent le mode à la voix |
| Parler longtemps | Parle normalement : plus ta phrase est longue, plus tes pauses sont tolérées ; une phrase laissée en suspens (« … et », « euh ») est attendue. Pour plusieurs minutes : **« écoute-moi jusqu'au bout »**, puis **« à toi »** quand tu as fini |
| Appui-pour-parler | **Tiens Ctrl droite**, parle, relâche (ni mot de réveil ni fin de phrase à deviner). Ou tiens le bouton 🎙 de la fenêtre |
| Voir ce qu'il comprend | Dans la fenêtre, ta phrase s'écrit pendant que tu parles, sa réponse pendant qu'il l'écrit |
| Régler sa voix | « Parle plus fort », « parle moins fort », « parle plus vite », « parle plus lentement » ; ou Paramètres → Voix (voix, volume, vitesse) |
| Lui couper la parole | Dis **« stop »**, « arrête », « non… », « laisse tomber », « t'embête pas » (il se tait **et abandonne** ce qu'il faisait), ou « tais-toi », « chut », « Jarvis » (il se tait seulement). Enchaîne aussitôt ta nouvelle demande, sans redire « Jarvis ». Ou **Ctrl+Alt+J** |
| Entendre la fin d'une réponse raccourcie | « la suite » (par défaut il ne dit que trois phrases ; tout le texte reste dans la bulle) |
| Finir l'échange | « Merci Jarvis » |
| Repartir de zéro | « Nouvelle conversation » |
| Le quitter | « Au revoir Jarvis » |

Exemples de demandes :

- « Ouvre Chrome et Spotify », « Ferme le bloc-notes », « Mets le volume à 30 », « Chanson suivante »
- « Cherche sur YouTube un tuto Excel », « Quel temps fait-il à Lyon demain ? », « Qui a gagné le match hier ? »
- « Trouve ma dernière facture PDF et copie-la sur le bureau », « Range mes téléchargements par type de fichier »
- « Lis-moi le fichier notes.txt du bureau et résume-le », « Écris un compte rendu dans Documents »
- « Envoie un mail à Paul pour dire que j'aurai dix minutes de retard », « Lis mes mails non lus »
- « Regarde mon écran et dis-moi ce que signifie cette erreur »
- « Tape : bonjour à tous », « Fais Ctrl+S », « Réduis toutes les fenêtres »
- « Minuteur de dix minutes pour les pâtes », « Rappelle-moi à 17 h 30 d'appeler le garage »
- « Retiens que l'adresse de Paul est paul@exemple.fr », « État du PC ? », « Verrouille la session »

## Ce que Jarvis sait faire (53 outils)

- **Applications** : lancer (raccourcis du menu Démarrer, applis du Store, alias de `config.yaml`), fermer, gérer les fenêtres
- **Fichiers** : lister, lire (txt, pdf, docx…), écrire, chercher, copier, déplacer, supprimer (corbeille), ouvrir
- **Web** : ouvrir un site, rechercher (Google, YouTube, Maps…), chercher une réponse sur Internet, lire une page, météo
- **E-mail** : envoyer avec pièces jointes, lire la boîte de réception
- **PC** : volume, lecture multimédia, capture d'écran analysée par l'IA, saisie de texte, raccourcis clavier,
  presse-papiers, état du système, verrouillage / veille / redémarrage / extinction, commandes PowerShell
- **Piloter un logiciel par ses boutons** : Jarvis lit la liste des boutons, champs et listes d'une fenêtre
  et agit sur eux par leur nom, où que soit la fenêtre, quelle que soit sa taille, même réduite
- **N'importe quel logiciel, en dernier recours** : il regarde l'écran (capture), puis clique, fait défiler, tape et vérifie,
  comme vous le feriez à la souris (« clique sur Envoyer », « coche la case en bas »)
- **Réglages Windows** : luminosité, mode sombre, fond d'écran, Wi-Fi, corbeille, pages des Paramètres
- **Logiciels** : chercher, installer, désinstaller, mettre à jour (winget)
- **Divers** : état du réseau, téléchargement d'un fichier, zip / dézip, impression, notifications, liste de tâches
- **Agenda, contacts, tâches** : « ajoute dentiste jeudi à 14 h 30 », « qu'est-ce que j'ai demain ? » ; il
  prévient une heure avant chaque rendez-vous
- **Mémoire des échanges** : la conversation reprend après un redémarrage, et il retrouve dans son historique
  ce qui a été dit ou fait les jours précédents
- **Routines** : « quand je dis mode travail, ouvre Outlook, Chrome et mets le volume à 20 » : il retient et rejoue
- **Mémoire** : retient durablement ce que vous lui dites (stocké dans `data/memoire.json`)
- **Minuteurs et rappels** vocaux, conservés même si Jarvis est relancé

## L'écosystème autour de la voix

**L'interface (0.34 : une seule fenêtre).** Deux éléments, une seule identité :

- **La goutte**, dans le coin de l'écran, sur fond transparent : petite et calme au repos, elle grossit et passe
  au vert quand elle t'écoute, tourne en ambre quand elle réfléchit, ondule en corail quand elle parle. Une
  bulle de texte apparaît à côté le temps de l'échange. On la déplace à la souris.
- **La fenêtre de Jarvis**, ouverte par un clic sur la goutte, par l'icône près de l'horloge ou par
  **Ctrl+Alt+Espace** (le même raccourci la range). Déplaçable, redimensionnable, sombre. Trois niveaux, au
  choix en haut de la fenêtre :
  - **Carte** : petite carte flottante en bas à droite ; écrire, parler (micro), lire les réponses, joindre un
    fichier, arrêter.
  - **Conversation** : l'historique à gauche (plusieurs conversations, recherche, renommer, supprimer), le fil
    au centre, les pièces jointes (bouton 📎, glisser-déposer ou coller), le choix du modèle (profils locaux),
    les réponses écrites ou dites à voix haute.
  - **Travail** : en plus, à droite, ce que Jarvis et Hermes font : actions une à une (durée, réussite ou
    échec), fichiers touchés, code écrit et commandes lancées, erreurs, progression, bouton **Arrêter**. Si
    Hermes pose une question en cours de travail, elle s'affiche avec un champ pour répondre (sans réponse en
    trois minutes, il décide seul).
- **Zone de notification** (icône de la goutte près de l'horloge) : ouvrir, choisir le niveau, paramètres,
  parler, arrêter la demande, garder la fenêtre **toujours au premier plan**, la masquer, quitter. Fermer ou
  ranger la fenêtre n'arrête pas Jarvis.
- **Paramètres** (roue dentée) : *Clés et API* (les clés sont chiffrées par Windows et ne sont plus jamais
  affichées ; une API ajoutée ici est utilisable tout de suite par Jarvis, sans toucher au code), *Voix*
  (voix, moteur, vitesse, coupure, mot de réveil, essai), *Mémoire* (consulter, modifier, supprimer les
  souvenirs, les résumés et les procédures), *Interface*.

Changer de conversation remet Jarvis à zéro et lui rend le fil de celle que tu reprends. Tout ce qui se dit à
la voix va aussi dans la conversation ouverte. Réglages : `interface` (`forme` = goutte + fenêtre à la
demande, `tableau` = fenêtre seule ouverte au lancement, `aucune`) et `interface_options` (`clic: carte` ou
`parler`, `raccourci`, `zone_notification`, `taille`).

**Les fiches visuelles.** Quand la réponse est un tableau, un classement ou une série de chiffres, Jarvis
l'affiche dans une petite fenêtre flottante au lieu de la réciter : « fais-moi un tableau de mes dossiers les
plus volumineux », « compare ces trois forfaits », « résume mes rendez-vous de la semaine ». À l'oral, elle dit
juste l'essentiel. Les trente dernières fiches sont gardées dans `data/fiches`.

**Depuis le téléphone (Telegram).** Écrivez ou dictez un message vocal à votre bot privé : Jarvis agit sur le
PC et répond. « Envoie-moi le PDF du bureau », « fais une capture d'écran et envoie-la-moi », « éteins le PC ».
Un fichier envoyé au bot arrive dans Téléchargements. Seul votre identifiant est accepté. Réglage en deux
lignes dans `.env` (explications dans le fichier).

**Navigateur piloté.** « Va sur le site de la SNCF et cherche un Paris-Lyon vendredi matin », « remplis ce
formulaire avec mes coordonnées ». Jarvis ouvre Edge (ou Chrome), lit la page, clique et saisit. Il utilise
un profil à part : connectez-vous une fois à vos sites dans cette fenêtre, les sessions sont gardées.

**Missions de fond.** « Lance une mission : compare les cinq meilleurs PC portables à 32 Go et fais-moi un
rapport ». Un second Claude travaille seul dans `Documents/Jarvis/missions/<nom>` (recherche web, lecture et
écriture de fichiers), Jarvis reste disponible et annonce la fin. `missions.terminal: true` l'autorise en
plus à lancer des commandes.

**Travaux longs.** « Trie mes factures de l'année et fais-moi le tableau », « prépare le dossier complet du
bateau ». Jarvis écrit un plan en étapes numérotées (12 au plus), le garde dans `data/travaux.json` et
l'exécute une étape à la fois quand elle est au calme, avec ses outils habituels. Chaque étape est contrôlée
(deux essais, puis elle prévient) et l'état est enregistré : après un arrêt de Jarvis ou du PC, le travail
reprend à l'étape où il en était. Rien d'irréversible n'y est fait seul : pour supprimer, envoyer un e-mail,
lancer une commande ou fermer un logiciel, le travail s'arrête et demande ton accord. « Où en est le
travail », « mets-le en pause », « reprends », « passe cette étape », « annule-le », « coupe les travaux ».
Limites dans la section `travaux` de `config.yaml` (40 étapes par jour pour ménager le forfait). Pendant
qu'une étape s'exécute, Jarvis ne répond pas à une autre demande : elle passe juste après.

**Planning.** « Tous les matins de semaine à 8 h, donne-moi la météo, mes mails non lus et mes tâches. »
« À 18 h, ferme Outlook et lance Spotify. » Jarvis exécute l'instruction à l'heure dite.

**Surveillance.** Il prévient si la batterie passe sous 15 % ou si un disque est presque plein.

**Les e-mails.** « Envoie un mail à Marc pour lui dire que… » : Jarvis cherche l'adresse dans tes contacts,
rédige, et te montre le brouillon dans une fenêtre. Elle demande « Ça te va, je l'envoie ? ». Oui : il part.
Non : elle te demande quoi changer et te montre la nouvelle version. Cet accord est toujours demandé pour
un e-mail, même si les autres confirmations sont coupées. Elle sait aussi répondre à un message reçu.

**Les mails suivis.** Les messages que tu as marqués d'une étoile dans Gmail et auxquels tu n'as pas répondu
depuis une semaine : « est-ce que j'ai des mails importants en attente ? ». Elle les résume, propose une
réponse, et l'envoie si tu es d'accord.

**Le rapport du matin.** À l'heure réglée (`rapport_matin`, 8 h 30 par défaut), ou au lancement si l'heure
est passée : météo, rendez-vous, tâches, rappels et mails suivis en attente, dans une fiche, avec l'essentiel
dit à voix haute. « Fais-moi mon rapport » le relance. Renseigne `ville` pour la météo.

Tout cela demande l'adresse et le mot de passe d'application Gmail dans `.env` (voir plus bas).

**Les règles.** « Quand un PDF arrive dans mes téléchargements, range-le dans Documents/Factures. » Jarvis
surveille et applique la consigne toute seule. Déclencheurs : un nouveau fichier dans un dossier, un e-mail
reçu, un logiciel lancé ou fermé, la batterie sous un niveau (et une heure fixe, avec le planning).
« Quelles règles as-tu ? », « supprime la règle … ». Une règle ne peut pas se déclencher plus de six fois par
heure. Chaque déclenchement passe par Claude, donc consomme un peu de forfait.

**Annuler.** « Annule ce que tu viens de faire » défait tout ce qu'a produit la dernière demande : fichiers
créés, modifiés, déplacés ou jetés, rendez-vous, tâches, contacts, informations mémorisées, règles. Elle dit
ce qu'elle n'a pas pu annuler : un e-mail parti, une commande, un logiciel fermé. Les copies de secours
restent quinze jours dans `data/annulation` (fichiers de moins de 200 Mo).

**Vérifier.** Après un lancement de logiciel, Jarvis contrôle qu'une fenêtre est réellement apparue ; après
une copie, que la taille est la même ; après une fermeture, que le programme est bien arrêté. Si ce n'est
pas le cas, elle le dit au lieu d'annoncer que c'est fait.

**Les marées.** « À quelle heure est la basse mer ? », « les marées de demain à Cancale ». Heures et hauteurs
des basses et pleines mers, avec les coefficients, pour 139 ports de la Manche et de l'Atlantique. Les
hauteurs sont données au-dessus du zéro des cartes, comme dans les annuaires. Renseigne `port` dans
`config.yaml` et la marée du jour entre dans le rapport du matin, basse mer en tête. Il faut une clé gratuite
du site api-maree.fr, à mettre dans `.env` ; sans clé, seuls neuf ports de démonstration répondent.

**La maison connectée.** Si tu as un Home Assistant (il s'installe sur un NAS ou un mini-ordinateur), Jarvis
commande tout ce qu'il connaît : « allume la lampe du salon », « mets la télé sur la 3 », « baisse le son de
la télé à 25 », « ferme les volets », « mets le chauffage à 20 ». Adresse et jeton à mettre dans `.env`.

**La télévision.** Une télé Android TV ou Google TV (Xiaomi, Sony, Philips…) dont le mode développeur et le
débogage réseau sont activés se commande directement depuis le PC : « allume la télé », « mets la 27 »,
« monte le son », « mets le volume à 30 », « lance Netflix », « passe sur HDMI 2 », « pause ». La première
fois : « cherche la télé », et elle retient son adresse. Il faut le programme `adb` sur le PC
(`winget install Google.PlatformTools`).

**Agenda Google.** Colle dans `.env` l'« adresse secrète au format iCal » de ton agenda (dans ses paramètres)
: tes rendez-vous entrent dans « qu'est-ce que j'ai demain ? », dans le rapport du matin et dans les rappels
une heure avant. C'est en lecture seule : ce que tu ajoutes par Jarvis va dans son propre agenda.

**Les documents.** « Résume-moi ce PDF », « compare ces deux devis », « que dit ce tableau Excel ? » : elle
lit les PDF, Word, Excel et fichiers texte en entier, même longs, puis répond ou affiche une fiche.

**La dictée.** « Prends la dictée », « écris ce que je dis », « dicte dans Word », « mode clavier » : ce que tu dis est
tapé au fur et à mesure là où est ton curseur, dans n'importe quelle application. Tu dis la ponctuation si tu veux
(« virgule », « point », « point d'interrogation », « à la ligne », « nouveau paragraphe », « ouvrez les guillemets »,
« puce », « arobase »…) et tu corriges à la voix : « efface ça », « efface le dernier mot », « efface la dernière
phrase », « remplace Paul par Pierre », « en majuscules », « mets Paul en majuscules », « annule », « relis », « mets au propre ». « Fin de dictée »
(ou 60 s de silence) arrête. Pour un petit texte : « tape bonjour Paul ».
**La note dictée.** « Prends une note », « note ce que je dis », ou « prends en dictée, un mail pour Sophie » : elle met le texte au propre à la
fin, puis en fait ce que tu as demandé ; sans consigne, elle l'affiche et le copie dans le presse-papiers.

**Colis, factures, veille.** Le rapport du matin relève dans tes mails de la semaine les colis en cours de
livraison et les factures à payer. Ajoute des sujets à la ligne `veille` de `config.yaml` et il y joint les
nouvelles du jour sur ces sujets.

**Ses propres réglages.** « Change de voix », « prends la voix d'Éloïse », « parle plus vite », « arrête
d'écouter après tes réponses », « mets le rapport du matin à 7 h » : elle change le réglage tout de suite et
le garde. « Quelles voix as-tu ? » en donne la liste.

**Les logiciels sans boutons lisibles.** Quand un logiciel n'expose pas ses boutons à Windows (c'est le cas de
NapBuild), Jarvis le met en plein écran et clique en se repérant dans sa fenêtre. Comme une fenêtre en plein
écran a toujours la même disposition, ces clics peuvent être enregistrés dans une procédure et rejoués.

**La mémoire longue.** Après chaque discussion, une fois le calme revenu, Jarvis relit les derniers échanges
et retient seule ce qui restera vrai : les personnes de ton entourage, tes projets, tes préférences, tes
décisions. Elle tient aussi un résumé daté de chaque journée (`data/resumes`). Tout se retrouve à la voix :
« qu'est-ce que tu sais sur Claire », « qu'est-ce qu'on a fait mardi », « où en est le projet bateau ». Cette
relecture passe par le petit modèle (haiku), à part de la conversation, pour consommer peu du forfait.
« Oublie ce que tu sais sur… » efface. Désactivable avec `memoire_automatique: false`.

**Les compétences qu'elle s'écrit.** Quand une demande lui a fait enchaîner plusieurs actions sans erreur
(ranger des fichiers, piloter un logiciel, une routine) et qu'aucune procédure ne la couvre, Jarvis te pose la
question une fois, au calme : « Au fait, j'ai réussi à…, en 3 étapes. Je garde la manipulation pour la refaire
d'un coup ? ». « Oui, garde-la » l'enregistre : elle se rejoue ensuite sans réflexion, avec ce qui change
(un nom, un dossier) en paramètre. « Non » l'écarte pour de bon. Elle ne repropose jamais la même, et pas plus
d'une proposition toutes les quatre heures. Les étapes gardées sont celles qui ont vraiment été exécutées ; le
petit modèle (haiku) ne fait que juger si cela vaut la peine. Désactivable avec `competences_automatiques: false`.

**Ce qu'elle apprend toute seule.** Une demande que l'IA a réussie se refait ensuite sans elle, en quelques
millisecondes : « balance la compta » demande une réflexion la première fois, plus jamais après, même dit autrement.
Durées, dates et noms sont recalculés (deux exemples suffisent : « compte 10 minutes », « compte 25 minutes », puis
n'importe quelle durée). Les questions, les envois, les suppressions et les commandes ne sont jamais faits de cette
façon, et ce qui demande ton accord le demande toujours. « Non, pas ça » l'oublie et retient la bonne action.
« Quand je dis au boulot, ouvre Word et Excel », « qu'est-ce que tu as appris ? », « oublie ce raccourci »,
« c'est quoi mes habitudes ? », « arrête d'apprendre » marchent à la voix. Quand tu demandes les mêmes choses tous les
matins, elle te propose une seule fois de le faire d'un mot. Tout est dans `data/habitudes.json`, une ligne par
raccourci. Désactivable avec `habitudes: false` (et `routines_proposees: false`).

**L'index du PC.** Jarvis tient un index de tes dossiers (Documents, Bureau, Téléchargements par défaut) et de
tes e-mails reçus des six derniers mois : le nom de chaque fichier, le début du texte des documents (pdf, Word,
Excel, texte) et, pour un e-mail, l'expéditeur, l'objet, la date et les premières lignes. « Où est la facture
du garage », « retrouve le mail de Claire sur le bateau », « quels documents parlent de l'assurance » : la
réponse est immédiate, sans fouiller le disque. Tout reste sur le PC (`data/index.db`), et l'indexation ne
consomme rien du forfait : elle ne passe pas par l'IA. La mise à jour se fait seule, au calme, deux minutes après
le lancement puis toutes les six heures, en ne relisant que ce qui a changé. Sont laissés de côté les dossiers
système et cachés, le dossier de Jarvis, et tout ce qui ressemble à un secret (`.env`, clés, fichiers de mots de
passe, lignes « mot de passe : … »). « Mets l'index à jour », « où en est l'index », « vide l'index », « coupe
l'index » ; dossiers et durée dans la section `index` de `config.yaml`.

**Le bilan.** Une fois par jour, quand elle ne fait rien, Jarvis relit ce qui s'est passé : tes demandes,
ses actions, les erreurs de ses outils. Elle en tire seule trois choses : les informations durables à retenir
(« tu utilises Gmail, pas Outlook »), les manipulations qui ont marché à enregistrer comme procédures, et des
leçons sur ce qui a raté pour ne pas recommencer. Chaque bilan est gardé dans `data/bilans`. Tu peux aussi le
demander : « fais ton bilan ». Désactivable avec `bilan_automatique: false`.

**Procédures apprises.** Quand Jarvis réussit une manipulation en plusieurs étapes que tu redemanderas, elle
l'enregistre d'elle-même : la suite exacte d'actions qui a marché, avec ce qui change d'une fois sur l'autre
laissé en paramètre (un nom de client, un type de projet). La fois suivante, elle la rejoue telle quelle, en
une seconde, sans réfléchir. C'est ce qui permet au modèle local de refaire seul ce que Claude a trouvé une
première fois. « Quelles procédures connais-tu ? », « oublie la procédure … ». Elles sont dans
`data/savoir_faire.json`. Si une procédure échoue en cours de route, elle s'arrête et le dit.

**Extensions.** « Crée-toi un outil pour … » : Jarvis écrit lui-même un module Python dans `extensions/`,
le charge à chaud et s'en sert dès la demande suivante. Vous pouvez aussi y déposer vos propres modules
(modèle dans `extensions/_exemple.py.txt`).

## Autorisations

Par défaut, Jarvis **agit directement**, sans demander la permission. Deux garde-fous restent en place : les
suppressions vont à la corbeille (récupérables), et une liste noire refuse les commandes destructrices
(formatage, effacement de disque…). Pour qu'elle demande « oui ou non » avant de supprimer, d'envoyer un
e-mail, de lancer une commande PowerShell ou d'éteindre le PC : `confirmations: true` dans `config.yaml`.
Dans ce cas la question est courte à l'oral, et le détail (la commande, par exemple) est seulement affiché
dans la bulle.

## Réglages (`config.yaml`)

- `cerveau.modele_forfait` : `sonnet` (défaut), `haiku` (plus rapide, consomme très peu de forfait),
  `opus` (le plus fort, consomme davantage).
- `cerveau.fournisseur` : `auto` (défaut : local, sauf installation déjà en service sur le forfait), `ollama`,
  `mixte`, `forfait`, `api` (clé API payante, facultatif). Voir « Faire tourner Jarvis en local ».
- `voix.tts_voix` : `fr-FR-DeniseNeural` (femme, par défaut), `fr-FR-VivienneMultilingualNeural`, `fr-FR-EloiseNeural`, `fr-FR-HenriNeural` (homme)…
- `voix.whisper_modele` : `small` par défaut (sur le processeur) ; `medium` ou `large-v3` avec un bon PC.
- `voix.whisper_device` : `auto` (défaut) essaie la carte NVIDIA et retombe seul sur le processeur si la carte
  ou ses bibliothèques manquent ; `cpu` ou `cuda` pour forcer. Sur la carte, le modèle est
  `voix.whisper_modele_carte` (`large-v3-turbo`). Les bibliothèques CUDA (`requirements-carte.txt`) sont
  installées par `install.bat` et `Mise-a-jour.bat` quand `nvidia-smi` répond.

### Lancer un logiciel (0.31)
- Le catalogue des logiciels (menu Démarrer, Bureau, Store, `applications` de `config.yaml`) est dressé au
  démarrage et gardé en mémoire : « lance X » part en quelques millisecondes, sans IA, quand X y est.
- Un nom écorché par la reconnaissance vocale est rapproché du plus ressemblant (« une app build » → NapBuild) ;
  Jarvis dit le nom qu'il a compris (« J'ouvre NapBuild. »).
- Logiciel sans raccourci : il fouille quatre secondes les dossiers de programmes, le Bureau, Documents et le
  dossier personnel, lance ce qu'il trouve et s'en souvient (`data/applications.json`).
- « Ouvert » n'est dit que si une fenêtre ou un programme **de ce logiciel** est apparu ; sinon il dit que rien
  ne s'est ouvert. Pour un nom qu'il n'entend jamais bien : `applications:` dans `config.yaml` (nom dit → programme).

### Garde-fous (0.30) : il ne tourne plus en rond
- Une demande dure 90 s au plus (`cerveau.delai_max`) : passé ce délai il s'arrête et le dit. « Prends ton temps »
  dans la demande lui en donne 300.
- Le même appel d'outil répété trois fois dans une demande est refusé ; il doit dire ce qui bloque.
- Il dit ce qu'il a fait (« Chrome est ouvert. »), plus « C'est fait » tout seul ; dans le doute il redemande.
- Rien ne se lance seul en arrière-plan : travaux longs (`travaux.actif`) et compétences proposées
  (`competences_automatiques`) sont coupés par défaut.
- Réflexion `effort: medium` (comprend mieux ; `low` pour revenir au plus rapide) ; fin de phrase après 0,7 s de
  silence (`fin_vad`) ; une demande dite d'un trait avec « Jarvis » n'est plus tronquée à la première pause.

### Voix naturelle (0.35)
- **Conversation continue** (`voix.conversation: continue`, réglage d'origine) : après le réveil, l'écoute reste
  ouverte sans mot de réveil ; retour en veille après `conversation_veille` secondes de silence (45) ou sur
  « merci ». Dans cette écoute, une transcription douteuse ou un bruit est ignoré et ne referme rien. La fenêtre
  affiche « ● à l'écoute ». `conversation: suivi` rend l'ancien comportement (`suivi_secondes` après chaque réponse).
- **Pauses** : un ordre court se conclut après `fin_vad` (0,7 s) ; au-delà de 4 s de parole, la patience grandit
  jusqu'à `pause_longue` (2,5 s) à 12 s de parole. Une phrase qui s'arrête sur « et », « que », « euh », une
  virgule ou des points de suspension est attendue (jusqu'à `pause_longue`) puis recollée. Une prise de parole
  peut durer `duree_max` secondes (300).
- **Longue demande** : « écoute-moi jusqu'au bout », « laisse-moi t'expliquer »… : il écoute passage après passage
  (pauses de `pause_dictee`) jusqu'à « à toi », « j'ai fini », « c'est tout », ou 12 s de silence. La dictée à
  recopier (« je te dicte » … « fin de dictée ») reste à part.
- **Appui-pour-parler** (`voix.appui_parler: "ctrl droite"`, vide = aucune) : tenue 0,25 s, la touche ouvre
  l'écoute ; tant qu'elle est tenue rien n'est coupé ; relâchée, la phrase part. Une frappe brève ne fait rien.
  L'état du clavier est lu directement (pas de crochet clavier). Le bouton 🎙 de la fenêtre, tenu, fait pareil.
- **Transcription en direct** (`voix.transcription_directe`) : pendant que tu parles, un calcul à part (petit
  modèle sur le processeur, grand sur la carte) écrit ce qui est compris dans la fenêtre ; le texte retenu reste
  celui de la transcription finale. La réponse s'écrit aussi au fil de l'eau (cerveau Claude ; un modèle local
  répond d'un bloc).
- **Sa voix** : `voix.volume` (0 à 100, indépendant du volume de Windows), `tts_vitesse`, `tts_voix`, à la voix
  ou dans Paramètres → Voix.
- **Raccourcis** : Ctrl+Alt+J et Ctrl+Alt+Espace sont posés par Windows lui-même (`RegisterHotKey`), avec la
  bibliothèque `keyboard` en secours.

### Lui couper la parole (0.30)
Pendant qu'il parle, et pendant qu'il travaille en silence, le micro reste ouvert : Whisper
réécoute en continu ce qui dépasse sa propre voix et cherche un mot de coupure. Contre l'écho des enceintes, deux
garde-fous : un mot que Jarvis est lui-même en train de dire ne compte pas, et les mots trop courants (« non »,
« c'est bon ») ne comptent qu'en tête de phrase et dits plus fort que lui. Mesuré sur le banc avec deux voix de
synthèse mêlées : 8 mots sur 10 entendus, coupure en 1 s environ, aucune coupure spontanée ; « stop » et
« tais-toi » passent mal quand les enceintes sont fortes (« Jarvis », « arrête », « non » passent).

| Si… | Réglage (`voix`) |
|---|---|
| il se coupe tout seul (enceintes fortes) | `coupure: fort` (il faut parler plus fort que lui), puis monter `coupure_sensibilite` (2.5) ; ou baisser les enceintes, ou un casque |
| il ne t'entend pas | dire « stop » plutôt que « non » ; baisser `coupure_sensibilite` (1.3) ; rapprocher le micro |
| tu veux tes propres mots | `coupure_mots: ["minute papillon"]` |
| tu n'en veux pas | `coupure: false` (reste Ctrl+Alt+J) |
| il parle trop ou pas assez | `phrases_max` (3 par défaut ; 0 = tout dire). « Explique », « détaille », « raconte », « lis » lèvent la limite |

Chaque coupure laisse une ligne `[coupure]` dans `data/console.log` (ce qui a été entendu, ce qui a été compris).
La voix Windows de secours (`tts: sapi`) ne s'interrompt qu'à la fin de la phrase.

### Vitesse : où part le temps

- Fin de phrase : un détecteur de voix (Silero, livré avec Whisper) clôt la phrase après `fin_vad` (0,5 s)
  de silence ; `silence_fin` (1,3 s) reste le repli. La dictée longue garde ses pauses de 2,5 s.
- Transcription : faisceau 1 pour les phrases de moins de `phrase_courte` secondes (`faisceau_court`), 5 au-delà.
- Ordres directs (`ordres_directs: true`) : les phrases simples sont exécutées sur place, sans appeler
  le cerveau, en une fraction de seconde : volume (« monte le volume », « volume à 30 % », « coupe le son »),
  lecture (« pause », « chanson suivante »), « quelle heure est-il », « on est quel jour », « minuteur de
  5 minutes (pour les pâtes) », « retiens que Paul préfère le thé », « ajoute du pain à ma liste »,
  « ouvre Chrome » (logiciels de `applications` ou du menu Démarrer, nom exact), « refais <procédure apprise
  sans paramètre> », « encore » (répète le dernier réglage de volume ou de piste). Toute autre phrase, une
  phrase composée (« … et … »), un logiciel inconnu ou un échec de l'outil passent par le cerveau comme avant ;
  le cerveau est mis au courant de ce qui a été fait sans lui. Se coupe à la voix (« coupe les ordres directs »).
- Flux continu (`voix.flux: true`) : avec le forfait Claude, la réponse est dite phrase par phrase pendant
  que Claude écrit la suite (messages partiels de l'Agent SDK) ; une phrase d'attente (« Je regarde la
  météo. ») part avant que l'outil ait fini. La liste des sources n'est jamais lue. `flux: false` revient à
  la réponse dite d'un bloc. Le mode local (Ollama) et les ordres directs répondent d'un bloc.
- Rappel automatique (`rappel_automatique: true`) : avant chaque demande au cerveau, Jarvis cherche sur
  place, sans IA, ce qu'elle sait déjà du sujet (faits retenus, résumés et bilans du jour, contacts, agenda,
  tâches, procédures, et documents ou e-mails de l'index quand la phrase est précise) et le glisse devant la
  demande, quatre ou cinq lignes au plus. Rien n'est glissé si rien ne correspond vraiment.
- Voix locale (`voix.tts: piper`) : Piper fabrique la voix sur le PC, sans Internet, en une fraction de
  seconde par phrase (voix `tts_voix_locale`, `fr_FR-siwis-medium` par défaut, téléchargée une fois, une
  soixantaine de Mo, dans `data/voix_locales`). Si Piper manque ou échoue, Edge reprend, puis la voix
  Windows. Se change à la voix (« passe sur la voix locale »). Qualité à juger à l'oreille : Edge reste
  la voix par défaut.
- Petit modèle local (`cerveau.fournisseur: mixte`) : les demandes simples restent sur Ollama (gratuit, sans
  Internet), les demandes riches (recherche, mails, rédaction, plusieurs étapes, plus de 30 mots) vont droit
  à Claude sans essai local (`aiguillage: true`). Ollama garde le modèle chargé (`ollama_garde`), sans
  réflexion cachée (`ollama_reflexion: false`) et avec une fenêtre assez grande pour les outils
  (`ollama_contexte`). Réglage le plus simple en attendant : `modele_forfait: haiku`.
- Chronomètre : après chaque demande à la voix, une ligne `[chrono]` dans `data/console.log` donne la durée
  de la parole, de la fin de phrase, de la transcription (modèle et appareil), du cerveau, des outils, et
  l'instant des premiers mots. C'est elle qu'il faut regarder pour savoir quoi régler.
- `voix.seuil_reveil` : baissez à 0.3 si « Hey Jarvis » n'est pas détecté, montez à 0.7 s'il se déclenche seul.
- `applications` : ajoutez vos propres noms parlés → programme, dossier ou site.

### E-mail (optionnel)

Dans `.env`, renseignez `JARVIS_EMAIL_ADDRESS` et `JARVIS_EMAIL_PASSWORD`. Pour Gmail, il faut un
**mot de passe d'application** (https://myaccount.google.com/apppasswords), pas le mot de passe habituel.
Sans cela, Jarvis ouvre un brouillon pré-rempli dans votre messagerie et vous cliquez sur Envoyer.

### Faire tourner Jarvis en local (réglage d'origine depuis la 0.32)

1. Double-cliquer sur **`Installer-local.bat`** : il relève la carte graphique et la mémoire, installe Ollama
   s'il manque (installateur officiel), télécharge les modèles candidats (`outils/modeles-candidats.yaml`,
   une cinquantaine de Go), crée leur variante à 64 000 jetons (exigée par Hermes), mesure le délai du premier
   mot, le débit, l'appel d'outil et l'occupation de la carte, et écrit `data/local-rapport.txt`.
   Essai rapide avec un seul petit modèle : `Installer-local.bat --court`.
2. Qui réfléchit (`cerveau.fournisseur`) :
   - `auto` (d'origine) : local sur une installation neuve. Une installation déjà en service sur le forfait
     Claude y reste ; Jarvis propose le local une fois, et rien ne change tant qu'on n'a pas dit
     « passe en mode local » (refusé, sans rien casser, si Ollama ou le modèle ne sont pas prêts).
   - `ollama` : tout sur ce PC, jamais Claude (les missions de fond, qui passent par Claude, sont refusées).
   - `mixte` : local ; quand le modèle cale, Jarvis **demande** « veux-tu que je passe par Claude ? » et
     n'y va que sur un oui, pour cette demande. « Tu peux repasser par Claude » l'autorise une fois pour
     toutes (`renfort_claude`), « reste en local » le coupe. Le modèle ne peut pas se l'autoriser seul.
   - `forfait` : tout par l'abonnement Claude, comme avant.
3. Profils de modèles (`cerveau.profils`) : `generaliste`, `abliterated` (sans filtre), `developpement`,
   `rapide`, `gros`. On en change à la voix, sans relancer (« passe en mode développement », « mode rapide »,
   « mode sans filtre », « mode généraliste », « quel modèle utilises-tu ») ; l'ancien modèle quitte la carte :
   un seul gros modèle chargé à la fois. Le nom du modèle de chaque profil se change dans `config.yaml`
   (on peut aussi ajouter ses propres profils, avec `contexte`, `reflexion`, `alias`).
4. Au lancement, Jarvis vérifie qu'Ollama répond (il le relance s'il est installé mais arrêté) et que le
   modèle du profil est téléchargé ; sinon il le dit en clair. `Jarvis-debug.bat` et le diagnostic montrent
   l'état de chaque profil.
5. Pour une voix hors ligne aussi : `tts: piper`.

Tout le reste (outils, mémoire, agenda, extensions, interface) est identique. En local, Jarvis garde l'accès
à Internet par ses propres outils (recherche, lecture de page, météo, navigateur). Limites : un modèle local
suit moins bien les demandes à plusieurs étapes, et ne lit les captures d'écran que s'il sait voir les images.

Le modèle local occupe la carte graphique. Avant une génération d'image ou de vidéo, Jarvis le décharge pour
laisser la place (« libère la carte graphique ») ; il se recharge à la demande suivante.

### Tâches complexes : Hermes Agent (0.33)

Hermes Agent (Nous Research) est le moteur des tâches longues : créer une application, un script ou un site,
programmer et tester, mener une recherche approfondie, piloter Blender par script. Jarvis garde sa voix, ses
ordres directs et son cerveau ; il confie à Hermes ce qui est complexe et dit sa réponse.

1. D'abord `Installer-local.bat` (Ollama et les modèles), puis double-cliquer sur **`Installer-hermes.bat`** :
   il crée la variante à 64 000 jetons du modèle du profil `hermes.profil` (Hermes refuse moins), installe
   Hermes par son installateur officiel (sans droits d'administrateur, dans `%LOCALAPPDATA%\hermes`), le règle
   sur Ollama (rien en ligne), active son serveur local avec une clé tirée au hasard, lui déclare les outils
   de Jarvis, lance sa passerelle (et la relance à chaque ouverture de session : Windows demande une fois
   l'autorisation), puis fait un essai réel. Rapport : `data/hermes-rapport.txt`.
   Autre modèle : `Installer-hermes.bat --modele <nom dans Ollama>`. La configuration d'origine de Hermes est
   gardée dans `config.yaml.avant-jarvis`.
2. Qui fait quoi, sans rien choisir :
   - « monte le volume », « ouvre Android Studio » : ordre direct, sans IA ;
   - « explique-moi… », « retrouve ma facture… » : le cerveau de Jarvis et ses outils ;
   - « crée-moi une application… », « écris-moi un script… », « fais une recherche approfondie sur… »,
     « …dans Blender », « corrige le bug de mon script » : Hermes ;
   - « demande à Hermes de… » force le passage ; le cerveau peut aussi lui confier un travail de lui-même
     (outil `confier_a_hermes`). Si Hermes n'est pas installé ou ne répond pas, le cerveau prend la demande.
3. Pendant le travail, la bulle montre ce que fait Hermes ; « stop » ou « arrête » l'arrête pour de bon.
   Une commande dangereuse te vaut une question (oui / non) ; sans réponse, c'est non. Durée maximale :
   `hermes.delai_max` (30 minutes).
4. Hermes se sert des outils de Jarvis (logiciels, volume, index des documents, mémoire, agenda, e-mails,
   recherche web…) par un petit serveur local protégé par la même clé. La liste se règle dans `hermes.outils`.
   Un outil délicat (e-mail, fermer un logiciel, supprimer…) demande toujours ton accord.
5. **Rien ne part vers un modèle en ligne sans ton oui** : si la configuration de Hermes désigne autre chose
   qu'Ollama (modèle principal, repli, modèle auxiliaire), Jarvis pose la question avant chaque envoi.
6. Un seul gros modèle sur la carte : Jarvis retire le sien pendant que Hermes travaille ; il revient à la
   demande suivante. « Hermes est-il prêt ? » donne son état ; le diagnostic aussi.

Essayé pour de vrai sur le banc Windows (18/12, processeur seul, petit modèle `qwen3.5:2b` à 64 000 jetons) :
Hermes 1.0.6 installé par son installateur officiel en 6 minutes, passerelle lancée, réponse en 160 s, outil de
Jarvis appelé par Hermes, arrêt en route obtenu. Pas encore essayé : sur une carte graphique avec un vrai
modèle, la demande d'accord pour de vrai, le lancement à l'ouverture de session.

Réglages : section `hermes` de `config.yaml` (`actif`, `aiguillage`, `profil`, `delai_max`, `session`, `outils`).

### Créer des logiciels en parlant : les projets (0.36)

« Jarvis, crée-moi un petit logiciel de gestion de mes factures, avec une base locale et un export Excel. »
Jarvis ouvre un **projet**, Hermes écrit le code, et **Jarvis contrôle lui-même** le résultat.

- **Un espace par projet** : un dossier dans `Documents\Jarvis\projets\<nom>` (réglage `projets.dossier`), ses
  versions **Git** (une avant et une après chaque travail), son historique et sa mémoire (dossier `.jarvis` du
  projet : `historique.jsonl`, `MEMOIRE.md`, commandes de lancement et de test). Hermes reçoit ce contexte à
  chaque demande, et garde une conversation à part par projet.
- **Créer, lancer, tester, corriger** : après chaque travail, Jarvis lance les tests et le programme, lit le code
  de retour, et renvoie la vraie erreur à Hermes pour correction (2 fois au plus, `projets.corrections_max`). Ce
  qu'il te dit (« Tests réussis après 1 correction », « Les tests échouent encore : … », « aucun fichier n'a
  changé ») vient de ce contrôle, jamais de ce qu'affirme le modèle.
- **Continuer à la voix**, tant que le projet est ouvert : « ajoute un bouton d'export », « change la couleur »,
  « corrige » (il joint la dernière erreur), « dans le projet factures, ajoute… ». Après 30 minutes sans parler
  du projet (`projets.veille_minutes`), ces phrases redeviennent des demandes ordinaires ; « dans le projet, … »
  marche toujours.
- **Sans IA, tout de suite** : « lance-le », « lance les tests », « arrête le programme », « reviens en arrière »
  (annule le dernier travail par une nouvelle version : rien n'est perdu), « où en est le projet », « quels sont
  mes projets », « ouvre le projet factures », « ferme le projet », « ouvre le dossier du projet », « ouvre le
  projet dans VS Code » (ou Android Studio ; autres logiciels : `projets.editeurs`).
- **Projet existant** : « adopte le dossier D:\\MonAppli comme projet » ; rien n'y est modifié hors `.jarvis`
  (ignoré par Git), et Git n'est posé que s'il n'y est pas déjà (jamais sur un dossier de plus de 8 000 fichiers).
- **Blender par script** : « dans Blender, crée un cube rouge… » ouvre un projet 3D ; Hermes écrit un script
  Python (bpy) que Blender exécute sans fenêtre ; les `.blend` et exports restent dans le projet. L'outil
  `blender` (état, script, ouvrir) trouve Blender tout seul dans `Program Files` (sinon `blender.chemin`).
- La fenêtre affiche le projet ouvert (📁 en haut, un clic ouvre son dossier) ; le travail de Hermes se suit dans
  la vue Travail, « stop » l'arrête.
- **Il faut** : Hermes installé (`Installer-hermes.bat`) et, pour les versions et le retour en arrière,
  **Git for Windows** (le diagnostic dit s'il manque ; sans lui les projets marchent, sans versions).
- Hermes seul ou un agent de code en plus (OpenCode) : étude et décision dans `docs/VIBE.md`.

Limites connues : pendant un travail, Jarvis ne traite pas d'autre demande (« stop » l'arrête) ; la qualité du
code dépend du modèle local choisi (à mesurer chez toi) ; un programme à fenêtre est seulement observé quelques
secondes après son lancement (un plantage plus tardif n'est pas vu) ; les commandes de lancement et de test
viennent de Hermes ou sont devinées d'après les fichiers (Python, npm, page HTML).

### Finitions (0.37) : mémoire, services, reprise, validation

**Mémoire du PC et de la carte graphique.** Jarvis mesure toutes les 20 secondes la mémoire vive, la carte
NVIDIA (par `nvidia-smi`, fourni avec le pilote), le modèle local chargé dans Ollama et l'état de ComfyUI.
« État de la mémoire », « combien de mémoire il reste ? », « libère la carte » se disent à la voix ; le détail
est dans la fenêtre : Paramètres, onglet **Système**. Il prévient (une fois par sujet, toutes les 6 heures au
plus) quand la mémoire vive est presque pleine ou quand son modèle ne tient plus en entier sur la carte.

**Partage de la carte avec ComfyUI** (`ressources.partage`) : un seul gros occupant à la fois.

| Moment | Ce que fait Jarvis |
|---|---|
| avant une image ou une vidéo | décharge les modèles d'Ollama (le sien et celui de Hermes) |
| après la génération | demande à ComfyUI de rendre la carte (`liberer_comfyui`), sauf s'il a encore du travail en file |
| avant une réponse locale | si ComfyUI garde la carte sans rien générer, il la lui fait rendre ; s'il génère, il n'y touche pas |

`creation.lancement` (chemin du `.bat` de ComfyUI) : Jarvis lance ComfyUI lui-même à la première création.

**Services.** Ollama, la passerelle de Hermes et le serveur d'outils de Jarvis sont lancés au démarrage et
surveillés : un service utile qui s'arrête est relancé (3 essais, puis une pause de 10 minutes) ; la panne et
le retour sont dits une fois. « Est-ce que tout tourne ? », « relance les services ». Tout écoute sur la
machine seule ; le diagnostic signale un réglage qui ouvrirait un service au réseau (`OLLAMA_HOST`, adresse
distante).

**Démarrage avec Windows.** « Démarre avec Windows » / « ne démarre plus avec Windows », la case de l'onglet
Système, ou `demarrage-auto.bat` (`demarrage-auto.bat non` pour annuler). Entrée dans la clé « Run » de ta
session : sans droits d'administrateur, sans fenêtre noire.

**Reprise après un redémarrage.** Jarvis note en continu qu'il tourne et le travail en cours (projet, tâche
confiée à Hermes). Après une coupure ou un redémarrage de Windows : il se relance (démarrage avec Windows),
relance ses services, retrouve la conversation et le projet ouverts, les rappels manqués, les travaux longs ;
si un travail a été coupé en route, il le dit et « reprends » le relance (pendant 24 heures). Après un arrêt
voulu (« au revoir », Quitter), rien n'est proposé.

**Validation : les 17 essais de la mission.** `Validation.bat` (Jarvis fermé) passe l'autotest complet puis
les 17 essais du cahier des charges, pour de vrai sur ton PC, et mesure : latence de transcription, délai
avant le premier mot, débit du modèle, occupation mémoire. Chaque essai finit par OK, ÉCHEC ou NON ESSAYÉ
(avec la raison). Rapport : `data\validation-rapport.txt`. Composants installés, ports, fichiers et dépannage :
`docs/COMPOSANTS.md`.

### Générations du Studio : variante en barre (0.42, coupée d'origine)
Le suivi des créations se voit d'origine en haut de l'encadré. Variante, avec `generations.actif: true` (et
`studio_app.suivi: false`) : dès qu'une création est en file ou en cours dans le Studio, une petite barre apparaît au-dessus de la forme (et en
haut de la fenêtre de Jarvis) : une ligne par création, avec son état, son avancement en % et le temps restant.
Quand une création finit : une bulle le signale, et un clic sur sa ligne ouvre l'image ou la vidéo. La croix retire
une ligne finie ; sans rien à montrer, la barre disparaît. Réglages : `generations` dans `config.yaml`.

### Documents et encadré (0.45)

« Résume-moi Dune », « compare le café et le thé », « fais-moi un programme de musculation », « de quoi parle Inception » :
elle dit l'essentiel en deux phrases pendant que le document s'écrit dans l'encadré. Une question simple ouvre une petite
carte, qui s'efface toute seule.

| Pour | Faire ou dire |
|---|---|
| Déplacer, redimensionner | tirer l'en-tête, un bord ou un coin ; double-clic sur l'en-tête : agrandir ; contre un bord de l'écran : elle s'aimante |
| À la voix | « agrandis-le », « mets-le à gauche », « en plein écran », « descends », « écris plus gros », « ferme-le », « remets-le à sa place » |
| Écouter | « lis-le-moi » |
| Retoucher | « raccourcis-le », « ajoute une partie sur… », « refais-le en tableau », « traduis-le en anglais », « remplace Paul par Jean », « reviens à la version d'avant » |
| Garder | « enregistre-le en PDF » (ou en Word, ou « sur mon bureau »), « copie-le », « imprime-le » ; sans autre indication : `Documents\Jarvis` |
| Retrouver | « remontre-moi le résumé du livre d'hier » |
| Régler | « arrête d'ouvrir des encadrés », « remets les encadrés » ; dans `config.yaml` : `artefacts.reponses` (auto, documents, jamais), `theme`, `duree_carte` |

### Couper sa voix (0.41)
Elle parle d'origine. Pour qu'elle se taise et réponde seulement par écrit : dire « mode muet » (ou « coupe la
voix », « réponds par écrit »), appuyer sur **Ctrl+Alt+M**, ou clic droit sur la forme → « Voix coupée ». Elle
écoute toujours. Ses réponses s'écrivent alors en grand dans un panneau à gauche de la forme, au fil de
l'écriture, et y restent le temps d'être lues (molette pour remonter, clic pour fermer). « Reparle » ou
Ctrl+Alt+M lui rend la voix. Le réglage est gardé d'un lancement à l'autre (`voix.muet`,
`interface_options.taille_lecture`).

### Conversation et gros modèle (0.38)
- **Elle répond pour de bon.** Réglage d'origine `assistant.reponses: conversation` : un ordre reste confirmé en une
  phrase, mais une question, un avis ou une discussion reçoit une vraie réponse développée, dite en entier.
  À la voix : « réponds plus longuement », « sois bref ». En local, la première phrase est dite pendant que le
  modèle écrit la suite.
- **Le modèle local agit enfin.** Les 90 outils décrits pesaient plus que sa fenêtre de 16 000 jetons : Ollama
  coupait sans prévenir et le modèle répondait « je n'ai rien fait ». Il reçoit maintenant un socle d'une
  trentaine d'outils plus ceux que la demande évoque ; la conversation et les résultats d'outils sont tenus dans
  la fenêtre.
- **Télécharger** : l'outil accepte l'adresse d'une page et renvoie les fichiers qu'elle propose.
- **Intelligence max (0.45)** : quand ComfyUI est fermé (ou n'a rien fait depuis trois minutes), le plus gros modèle
  installé a la carte graphique pour lui seul et répond ; dès que ComfyUI s'ouvre ou génère, il laisse la place et le
  petit modèle répond. Jamais au milieu d'une réponse ; deux petites notes le signalent. « Intelligence max », « mode
  équilibré », « quel modèle tu utilises ? » (`cerveau.intelligence`, `cerveau.grand`).
- **« Installe le meilleur modèle »** (ou `Installer-gros-modele.bat`) : vérifie le disque et la carte, télécharge en
  fond les gros modèles qui y tiennent (≈ 27 Go), les règle, les compare au modèle actuel avec les mêmes questions et
  garde le meilleur, sans redémarrer. « Où en est l'installation du modèle ? », « arrête l'installation »,
  « supprime les modèles perdants » (après un oui, et seulement ceux qu'il a téléchargés). Variante : « installe le
  meilleur modèle sans filtre ». Ce qu'on peut en attendre, code compris : `docs/MODELES-LOCAUX.md`.
- **Tes modèles, mesurés chez toi (0.45)** : « teste mes modèles » (ou double-clic sur `Essai-modeles.bat`) pose à
  chaque modèle déjà installé les mêmes questions et des ordres simulés (rien n'est ouvert ni envoyé), sans rien
  télécharger, en 25 minutes au plus. Tableau dans `data/essai-modeles.txt` ; Jarvis propose le meilleur principal
  et le meilleur petit modèle, et ne change rien sans ton oui. Refusé pendant une génération de ComfyUI ; « arrête
  l'essai des modèles » l'arrête et remet les modèles qui étaient chargés.

### Lancement, démarrage automatique, mise à jour

- **Un seul fichier : `Jarvis-Installer.bat`.** Double-clic : il télécharge la version validée, installe ce
  qui manque, garde tes réglages et ta mémoire (`data`, `.env`, `config.yaml`), pose l'icône **Jarvis** sur le
  Bureau et lance Jarvis. Rien à dézipper ni à déplacer. Le même fichier sert à la mise à jour.
- Ensuite : l'icône **Jarvis** du Bureau pour lancer ; « mets-toi à jour » quand Jarvis annonce une version neuve
  (il se ferme, se met à jour et revient). `maj.verifier: false` dans `config.yaml` coupe l'annonce.
- `install.bat` : installation à la main dans le dossier courant (ancienne méthode).
- `demarrage-auto.bat` : Jarvis démarre avec Windows (0.37 : sans fenêtre noire ; `demarrage-auto.bat non` l'annule).
- `Mise-a-jour.bat` : appelle `Jarvis-Installer.bat` (version validée, celle du fichier `STABLE`).

## Dépannage

- Jarvis tourne sans terminal ; ses messages techniques vont dans `data/console.log`. Pour les voir en
  direct, lancer `Jarvis-debug.bat`. Pour l'arrêter : clic droit sur la forme, ou « au revoir Jarvis ».

- « Je ne suis pas connecté à votre compte Claude » : lancez `Connexion-Claude.bat`.
- Jarvis puise dans le même quota que vos autres usages de Claude : forfait épuisé, il le dit et reprend
  quand le quota se recharge (ou passez sur `haiku`, ou sur Ollama).

- **`Validation.bat`** : l'autotest, puis les 17 essais de validation avec mesures (`data/validation-rapport.txt`).
- **`Autotest.bat`** : teste une à une toutes les fonctions sur votre PC (Claude, fichiers, applications,
  clavier, capture, voix, micro, haut-parleur) et écrit le rapport `data/autotest.txt`. À lancer en premier
  si quelque chose cloche ; le rapport dit exactement quoi.
- `data/journal.log` garde la trace de ce que Jarvis a entendu, fait et répondu.
- `python -m jarvis --diagnostic` : état de l'installation. `python -m jarvis --micros` : liste des micros
  (reportez le numéro dans `voix.micro`).
- Le raccourci Ctrl+Alt+J ne répond pas dans une fenêtre lancée en administrateur : lancez Jarvis en administrateur aussi.
- Pas de son : passez `tts: sapi`.

## Architecture

```
jarvis/
  __main__.py     démarrage, boucle vocale, mode texte
  core.py         coeur partagé : un seul cerveau pour la voix, la fenêtre, Telegram et le planning
  blob.py / widget.py  la forme animée et sa fenêtre transparente
  hud.py / hud.html    la fenêtre de Jarvis : carte, conversation, travail, paramètres (page servie en local)
  fenetre.py      la fenêtre sous Windows (niveaux, premier plan, masquer), zone de notification, raccourci
  conversations.py  conversations multiples gardées dans data/conversations
  coffre.py       clés d'API chiffrées par Windows, carnet des API ajoutées (outil api_externe)
  telegram.py     pilotage depuis le téléphone
  autotest.py     autotest complet du PC
  brain.py        cerveau : forfait Claude (Claude Agent SDK), Ollama, ou API ; mêmes outils
  local.py        Ollama : service, modèles, un seul chargé à la fois
  hermes.py       pont vers Hermes Agent (tâches complexes) : lancer, suivre, arrêter, accord, routage
  mcp_serveur.py  les outils de Jarvis offerts à Hermes (protocole MCP, machine seule)
  voice.py        micro → mot de réveil (openWakeWord) → faster-whisper → edge-tts / SAPI
  tools/          les outils (fichiers, système, PC, missions, planning, extensions...)
extensions/       vos outils supplémentaires, chargés au démarrage
tests/test_core.py   tests hors-ligne : python tests/test_core.py
```
