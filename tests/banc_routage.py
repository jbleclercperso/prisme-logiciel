"""Banc de l'aiguillage : des phrases dites comme à l'oral, avec la voie attendue. Sans modèle, sans Windows.

Voies : « direct:<genre>[+<genre>…] » (ordre(s) exécuté(s) sur place), « direct:<genre>>cerveau » (le début sur place,
la suite au cerveau), « mode:<etat|ollama|mixte|forfait> », « projet », « hermes », « cerveau », et « autre » pour les
gestes et médias servis par les modules gestes_voix / composes_voix (au cerveau tant qu'ils ne sont pas là).
Deux voies acceptables : « voie|voie ». « phrase => a & b » : en plus, « a » et « b » doivent se trouver dans les arguments ou dans la phrase dite.

Lancer : python tests/banc_routage.py [--tout] ; appelé avec un seuil par tests/test_045_routage.py."""
import contextlib
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("JARVIS_SANS_FENETRE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CAS = """
== direct:ouvrir
Ouvre Chrome. => chrome
Euh, ouvre Chrome. => chrome
Bon, ouvre Chrome.
Alors ouvre Chrome.
Non mais ouvre Chrome.
OK, ouvre Chrome.
Ok Jarvis, vas-y ouvre Chrome.
Allez, ouvre Chrome.
S'il te plaît, ouvre Chrome.
Jarvis, tu m'entends ? Ouvre Chrome.
Et ouvre Chrome aussi.
Maintenant ouvre Chrome.
Ouvre Chrome là.
Ouvre Chrome vite fait.
Ouvre Chrome tout de suite.
Ouvre-moi mes téléchargements. => Downloads
Tu peux ouvrir Spotify s'il te plaît ? => Spotify
Est-ce que tu peux m'ouvrir le bloc-notes ? => bloc-notes
Je voudrais que tu ouvres Word. => word
J'aimerais ouvrir Excel. => excel
Il faut que tu m'ouvres Excel. => excel
Peux-tu m'ouvrir Chrome ?
Tu m'ouvres Chrome ?
Tu ouvres Firefox s'il te plaît ? => firefox
Jarvis, est-ce que tu pourrais ouvrir la calculatrice ? => calculatrice
Ouvrir Chrome.
Ouvrez Chrome.
Ouvres Word. => word
Lancer Spotify. => Spotify & J'ouvre Spotify
Tu peux lancer Spotify ? => J'ouvre Spotify
Démarre Discord. => Discord
Lance VLC. => VLC
Ouvre VLC. => VLC
Ouvre crome. => Chrome
Ouvre OBS. => OBS
Ouvre le dossier factures. => Factures
Ouvre la facture du garage. => f.pdf
Montre-moi le dossier Bateau. => Bateau
Va dans mes documents. => Documents
Ouvre l'explorateur. => explorateur
Ouvre le navigateur. => navigateur
Ouvre Spotify pour moi. => Spotify
Ouvre mes images. => Images
J'ai besoin que tu ouvres le bloc-notes. => bloc-notes
== direct:fermer
Ferme Chrome. => chrome
Tu peux fermer Chrome ? => chrome
Peux-tu fermer Spotify ? => Spotify
Fermer Chrome. => chrome
Bon, ferme Word maintenant. => Word
Je voudrais que tu fermes Excel. => Excel
Ferme VLC. => vlc
Quitte Discord. => Discord
== direct:ouvrir+ouvrir
Ouvre Word et Excel. => word & excel
Ouvre Chrome et Spotify. => chrome & Spotify
Ouvre Spotify et Discord. => Spotify & Discord
Ouvre les images et les vidéos. => Images & Vidéos
Lance Spotify et le bloc-notes. => Spotify & bloc-notes
Ouvre Chrome puis ouvre Spotify. => chrome & Spotify
Tu peux ouvrir Word et Excel s'il te plaît ? => word & excel
== direct:ouvrir+ouvrir+ouvrir
Ouvre Word, Excel et Outlook. => word & excel & outlook
== direct:fermer+fermer
Ferme Word et Excel. => Word & Excel
Ferme Chrome et Spotify. => chrome & Spotify
== direct:fermer+ouvrir
Ferme Chrome et ouvre Firefox. => chrome & firefox
== direct:volume_haut+ouvrir
Monte le son puis lance Spotify. => monter & Spotify
Bon alors monte le son et ouvre Discord. => monter & Discord
== direct:volume_niveau+ouvrir
Mets le volume à 30 et lance Spotify. => 30 & Spotify
Mets le son à 40, ouvre Word. => 40 & word
== direct:ouvrir+volume_niveau
Ouvre Spotify et mets le son à 25. => Spotify & 25
Lance Spotify, monte le volume à fond. => 100
== direct:volume_bas+pause
Baisse le son et mets pause. => baisser & pause
== direct:minuteur+volume_bas
Mets un minuteur de cinq minutes et baisse le son. => 300 & baisser
== direct:heure+meteo
Quelle heure est-il et quel temps fait-il ? => 14 heures & Lyon
== direct:meteo+agenda_voir
Affiche la météo de demain et l'agenda. => demain & encadre
== direct:site+ouvrir
Ouvre YouTube et le bloc-notes. => youtube.com & bloc-notes
== direct:ouvrir+recherche_web
Ouvre Chrome, va sur Leboncoin et cherche un vélo. => leboncoin.fr/recherche & un v
== direct:recherche_web
Ouvre YouTube et cherche un tuto pour poncer un parquet. => youtube & poncer
Va sur Amazon et cherche des piles rechargeables. => amazon & piles
Cherche des perceuses sur Amazon. => amazon & perceuses
Cherche-moi une recette de tarte aux pommes sur YouTube. => youtube & tarte aux pommes
Cherche sur YouTube un tuto pour poncer. => youtube & tuto pour poncer
Trouve la rue de Siam sur Google Maps. => maps & rue de Siam
Tu peux chercher un vélo électrique sur Leboncoin ? => leboncoin & lectrique
Ouvre la recherche Google sur les pompes à chaleur. => google & les pompes
Montre-moi les résultats Google pour RTX 5090. => google & RTX 5090
Ouvre une recherche Google sur le lithium. => google & lithium
Cherche Victor Hugo sur Wikipédia. => wikipedia & Victor Hugo
Je voudrais que tu cherches des enceintes sur Amazon. => amazon & enceintes
== direct:site
Va sur YouTube. => youtube.com
Ouvre YouTube. => youtube
Ouvre Leboncoin. => leboncoin.fr
Va sur le site de Leboncoin. => leboncoin.fr
Va sur le bon coin. => leboncoin.fr
Ouvre Facebook. => facebook.com
Ouvre Netflix. => netflix.com
Ouvre Amazon. => amazon.fr
Ouvre ChatGPT. => chatgpt.com
Ouvre Google Maps. => google.com/maps
Ouvre Gmail. => mail.google
Ouvre-moi Vinted. => vinted.fr
Euh, va sur Amazon. => amazon.fr
Tu peux aller sur YouTube ? => youtube.com
Je voudrais aller sur Leboncoin. => leboncoin.fr
Emmène-moi sur Instagram. => instagram.com
Va sur Doctolib s'il te plaît. => doctolib.fr
Ouvre le site des impôts. => impots.gouv.fr
Ouvre le site de Météo-France. => meteofrance.com
Va sur lemonde.fr. => https://lemonde.fr
Ouvre marinetraffic point com. => https://marinetraffic.com
Affiche Google. => google
== direct:volume_haut
Monte le son.
Monte un peu le son.
Monte le son un petit peu.
Augmente le volume s'il te plaît.
Plus fort.
Mets plus fort.
C'est pas assez fort. => monter
Tu peux monter le son ?
Monte le son, on entend rien. => monter
== direct:volume_bas
Baisse le son.
Baisse un peu.
C'est trop fort. => baisser
C'est un peu trop fort. => baisser
Trop fort. => baisser
Moins fort.
Tu peux baisser un peu le volume ?
Baisser le son.
== direct:volume_niveau
Volume 30. => 'niveau': 30
Volume à 30. => 30
Son à 30 %. => 30
Mets le son à 50. => 50
Mais le son à 30. => 30
Mets le son a trente pour cent. => 30
Mets le volume au maximum. => 100
Monte le son à fond. => 100
Le son au max. => 100
Mets le volume à la moitié. => 50
Mets le son à moitié. => 50
Baisse le son au minimum. => 'niveau': 10
Règle le volume sur quarante. => 40
Volume maximum. => 100
Euh, volume vingt-cinq. => 25
Baisse le volume à quinze. => 15
== direct:muet
Coupe le son.
Mets en sourdine.
Couper le son.
== direct:son_remis
Remets le son. => !Sourdine.
Rétablis le son.
== direct:pause
Mets la vidéo en pause.
Mets pause. => Pause
Met pause.
Pause.
Mets la musique en pause s'il te plaît.
== direct:pause>cerveau
Pause, tu peux chercher un truc sur internet ? => pause
== direct:reprendre
Reprends la musique. => !Pause.
Remets la musique.
Relance la vidéo.
== direct:stop
Arrête la musique.
Coupe la musique.
== direct:suivant
Chanson suivante.
Suivant.
Passe à la suivante.
Musique suivante, s'il te plaît.
== direct:precedent
Remets la chanson précédente.
== direct:heure
Quelle heure est-il ? => 14 heures
Quel heure est-il ? => 14 heures
Il est quelle heure là ? => 14 heures
Tiens, au fait, quelle heure il est ? => 14 heures
Tu peux me dire l'heure ? => 14 heures
T'as l'heure ? => 14 heures
Quelle heure il est, parce que j'ai rendez-vous. => 14 heures
Donne-moi l'heure s'il te plaît Jarvis. => 14 heures
Quelle heure il est à New York ? => New York & 8 heures
Quelle heure est-il à Tokyo ? => Tokyo & 22 heures
Il est quelle heure à New York là ? => 8 heures
Quelle heure il est au Japon ? => 22 heures
Donne-moi l'heure de Londres. => Londres & 13 heures
Il est quelle heure à Montréal maintenant ? => 8 heures
Quelle heure il est à Sydney ? => Sydney & minuit
== direct:date
On est quel jour ? => vendredi 25 décembre
On est le combien aujourd'hui ? => 25 décembre
Quelle est la date ? => 25 décembre
Quel jour on est demain ? => samedi 26 décembre
On sera quel jour demain ? => samedi 26
Quelle date on sera après-demain ? => dimanche 27
C'est quoi la date de demain ? => 26 décembre
Lundi on est le combien ? => 28 décembre
On était quel jour hier ? => jeudi 24
On est en quelle année ? => 2026
== direct:meteo
Quel temps il fait ? => Lyon & aujourd'hui
Il fait quel temps ? => Lyon
Quel temps fait-il demain ? => demain
Il va pleuvoir demain ? => demain
Quelle est la météo à Marseille ? => Marseille
Météo Marseille. => Marseille
Quel temps fait-il à Paris demain ? => Paris & demain
Quel temps il fera samedi ? => samedi
Donne-moi la météo de la semaine. => semaine
Est-ce qu'il va faire beau ce week-end ? => week-end
C'est quoi la météo pour ce week-end à Nantes ? => Nantes & week-end
Il fait combien dehors ? => Lyon
Quelle température il fait à Lille ? => Lille
La météo de lundi au Havre. => Le Havre & lundi
Et la météo de demain ? => demain
Est-ce qu'il va pleuvoir dimanche à Brest ? => Brest & dimanche
Quel temps il fera après-demain ? => apr
Il pleut ? => aujourd'hui
Bon, tu peux me donner la météo de Saint-Malo ? => Saint-Malo
== direct:minuteur
Mets un minuteur de dix minutes. => 600
Minuteur 5 minutes. => 300
Mets 5 minutes au minuteur. => 300
Lance un minuteur de vingt minutes pour le poulet. => 1200 & poulet
Je voudrais un minuteur de trois minutes. => 180
Rappelle-moi dans une heure de sortir le chien. => 3600 & sortir le chien
Rappelle-moi dans 10 minutes d'appeler ma mère. => 600 & appeler ta mère
Préviens-moi dans un quart d'heure. => 900
Réveille-moi dans vingt minutes. => 1200
Tu peux mettre un minuteur de 8 minutes ? => 480
== direct:reveil
Réveille-moi à 7 heures. => 07:00 & demain
Mets-moi un réveil à 7 heures demain matin. => 07:00 & demain
Réveille-moi demain à six heures et demie. => 06:30 & demain
Mets le réveil à 6 h 45. => 06:45
Programme un réveil pour lundi à 8 heures. => 08:00 & 2026-12-28
Réveil à sept heures et quart. => 07:15
Tu peux me réveiller à 8 heures ? => 08:00
Mets une alarme à 17 heures. => 17:00
== direct:rappel_heure
Rappelle-moi d'appeler le garage à 17 heures. => 17:00 & appeler le garage
Rappelle-moi demain à 9 heures d'appeler le dentiste. => 09:00 & 2026-12-26 & appeler le dentiste
Rappelle-moi à 20 heures de sortir les poubelles. => 20:00 & sortir les poubelles
Rappelle-moi de prendre mes clés à 18 heures. => 18:00 & prendre tes clés
Rappelle-moi lundi à 14 heures d'appeler la banque. => 2026-12-28 & 14:00
Rappelle-moi d'arroser les plantes demain à 10 heures. => 2026-12-26 & 10:00 & arroser les plantes
Rappelle-moi de sortir les poubelles ce soir. => 20:00 & sortir les poubelles
Tu peux me rappeler de payer la cantine mardi à 9 heures ? => 2026-12-29 & payer la cantine
Mets-moi un rappel demain à 11 heures pour le plombier. => 2026-12-26 & plombier
Il faut que tu me rappelles d'acheter du pain à 18 heures 30. => 18:30 & acheter du pain
Rappelle-moi demain matin de rappeler Claire. => 2026-12-26 & 09:00 & rappeler Claire
Rappelle-moi samedi 2 janvier à midi de réserver. => 2027-01-02 & 12:00
== direct:rappel_annuler
Annule le minuteur. => minuteur
Arrête le minuteur.
Annule mon réveil. => reveil
Supprime le rappel du dentiste. => dentiste
Enlève tous les minuteurs. => tous
Tu peux annuler le rappel ? => rappel
== direct:rappel_reste
Combien de temps il reste ?
Il reste combien de temps au minuteur ?
Combien de temps reste-t-il ?
Il en est où le minuteur ?
Il reste combien au minuteur là ?
== direct:repete
Répète.
Tu peux répéter ?
Qu'est-ce que tu as dit ?
Tu as dit quoi ?
Répète s'il te plaît, j'ai pas entendu.
Redis-le.
== direct:eteindre
Éteins le PC. => eteindre
Éteins l'ordinateur s'il te plaît.
Tu peux éteindre l'ordi ?
Éteins le PC dans une heure. => 60
== direct:redemarrer
Redémarre l'ordinateur. => redemarrer
Redémarre le PC.
Tu peux redémarrer la machine ?
== direct:alim_annuler
Annule l'extinction. => annuler
N'éteins pas le PC.
Annule le redémarrage.
== direct:veille
Mets le PC en veille.
== direct:verrouiller
Verrouille le PC.
Verrouiller la session.
== direct:capture
Fais une capture d'écran.
Prends une capture.
== direct:mails
Lis-moi mes mails. => lire_emails
J'ai reçu des mails ? => lire_emails & non_lus
Lis mes derniers mails.
J'ai des nouveaux mails ? => non_lus
Est-ce que j'ai reçu des mails ? => non_lus
Tu peux me lire mes mails ?
== direct:agenda_voir
J'ai quoi aujourd'hui ? => aujourd'hui
Qu'est-ce que j'ai de prévu demain ? => demain
Qu'est-ce que j'ai demain ? => demain
Ouvre l'agenda. => encadre
C'est quoi mon programme aujourd'hui ? => aujourd'hui
J'ai des rendez-vous demain ? => demain
J'ai quoi de prévu cette semaine ? => semaine
Montre-moi mon agenda.
== direct:taches_voir
Mes tâches.
Qu'est-ce que j'ai à faire ?
== direct:tache
Ajoute du lait à ma liste.
Ajoute du pain à la liste de courses. => du pain
Ajoute du beurre sur ma liste de courses. => du beurre
== direct:retenir
Retiens que le code du portail est 4512. => 4512
Souviens-toi que la voiture passe au contrôle technique en mars. => mars
Note que le plombier s'appelle Marc. => Marc
== direct:calcul
Combien font 17 fois 23 ? => 391
17 fois 23 ? => 391
Calcule 20 % de 350. => 70
Combien font 15 % de 240 ? => 36
C'est combien 20 % de 150 ? => 30
Combien fait 3 plus 4 fois 2 ? => 11
Combien font 12 fois 12 divisé par 3 ? => 48
C'est quoi la racine carrée de 144 ? => 12
Combien font 100 divisé par 8 ? => 12,5
== direct:ouvrir+volume_niveau
Tu ouvres Word et tu mets le son à 30. => word & 30
== direct:minuteur+volume_bas
Mets un minuteur de 8 minutes pour les pâtes et baisse le son. => 480 & les pâtes. & baisser
== direct:rappel_heure+ouvrir
Rappelle-moi à 18 heures de sortir le chien et ouvre Chrome. => 18:00 & sortir le chien. & chrome
== direct:calcul|direct:factures
Calcule 1250 plus 20 % de TVA. => 1
== direct:machine
Affiche la RAM.
Comment va le PC ?
== mode:ollama
Passe en local.
Passons en local.
Passons local.
On passe en local maintenant.
Je veux du 100 % local.
Change de mode, passe en local.
Reste en local.
Bon, repasse en mode local s'il te plaît.
Tu peux passer en local ?
Je voudrais que tu restes en local.
== mode:mixte
Passe en mode mixte.
Mode mixte.
== mode:forfait
Reviens sur Claude.
Passe sur Claude.
Repasse sur Claude maintenant.
Bascule sur Claude.
Passe en mode Claude.
== mode:etat
Tu es en local ?
T'es sur quel modèle là ?
Tu utilises quel modèle ?
Tu tournes sur quoi ?
C'est quel modèle là ?
On est en mode local ?
Tu marches en local là ?
Tu es Claude ?
Quel modèle tu utilises ?
Est-ce que tu es en local ou sur Claude ?
T'es toujours en local ?
== projet
Crée-moi un site web pour le bateau.
Tu peux me créer un site web pour le bateau ?
Crée une application météo.
Écris un programme de gestion des stocks.
Crée-moi un programme de facturation.
Bon, fais-moi un jeu de serpent.
Tu peux m'écrire un script pour renommer mes photos ?
Je voudrais que tu me crées une application de recettes.
Développe un petit logiciel de devis.
Code-moi un jeu de morpion.
== hermes
Demande à Hermes de ranger mes photos.
Fais une recherche approfondie sur les pompes à chaleur.
Corrige le code du site.
== direct:ouvrir>cerveau
Ouvre Spotify et mets du jazz qui swingue pour le repas. => Spotify
Ouvre Word, écris une lettre à la mairie. => word
Ouvre Word et rédige une lettre de motivation. => word
Ouvre mes images, je voudrais voir celles de Noël. => Images
Ouvre Chrome et trouve-moi un hôtel pas cher à Vannes. => chrome
== direct:site>cerveau
Ouvre YouTube et explique-moi comment on supprime un compte. => youtube
== direct:capture>cerveau
Prends une capture et envoie-la à Claire. => capture
== direct:volume_niveau>cerveau
Mets le son à 20 et raconte-moi une blague. => 20
== autre
Ouvre un nouvel onglet.
Descends la page.
Mets la fenêtre à droite.
Mets du jazz sur Spotify.
Joue Daft Punk.
Clique sur valider.
Ouvre YouTube et mets Daft Punk.
Copie ça.
Passe en plein écran.
Trie mes téléchargements par type.
Ouvre le dernier fichier téléchargé.
Écris un mail à Claire pour dire que j'arrive.
Regarde mon écran et dis-moi ce que tu vois.
== cerveau
Est-ce que j'ai un antivirus sur mon PC ?
Où sont les photos sur mon PC ?
Est-ce que Word est installé sur le PC ?
Quels fichiers sont lourds sur le PC ?
Combien de photos j'ai sur mon PC ?
C'est quoi un modèle local ?
Quel modèle de voiture tu me conseilles ?
C'est quoi la mode cette année ?
Quel est le mode d'emploi de la machine ?
Le mode d'emploi du four est sur le PC ?
C'est quoi le mode de vie des lions ?
Est-ce que je peux payer mes impôts en ligne ?
Est-ce que Claude est mieux que ChatGPT ?
C'est quoi Claude ?
Tu connais Claude François ?
Mets du Claude François.
Mets la chanson de Claude François.
Je veux écouter Claude Nougaro.
On va chez Claude demain.
Claude arrive à quelle heure ce soir ?
Passe le bonjour à Claude.
Passe chez Claude récupérer la perceuse.
Va voir en ligne le prix du vélo.
Reste en ligne.
Je veux résilier mon abonnement Netflix.
Tu me conseilles quel abonnement Netflix ?
On va changer de forfait mobile.
Le forfait mobile Free, c'est combien ?
Je travaille sur le PC toute la journée.
On va manger local ce soir.
Je mange local.
Quel médecin local tu me conseilles ?
On passe au local chercher les vélos.
Mets les cartons dans le local.
Le cloud c'est quoi ?
On est en mode avion ?
Tu es connecté à internet ?
Est-ce que tu utilises internet ?
Il est sur quel modèle, ton frère ?
C'est quel modèle, cette voiture ?
Comment on code un site web ?
Explique-moi comment créer un site web.
Ça coûte combien de créer une application ?
Est-ce qu'il faut savoir programmer pour créer une application ?
Tu sais écrire un script ?
Fais-moi un jeu de mots.
Écris le programme de la soirée.
Écris un programme de musculation.
Fais le programme de la journée.
Fais les jeux avec les enfants.
Monte les outils à l'étage.
Monte le projet de loi en résumé.
J'ai créé un site web l'année dernière.
Mon frère développe un jeu vidéo.
C'est quoi un modèle 3D ?
Comment on crée un objet dans Blender ?
Tu connais Blender ?
Je fais des recherches sur internet pour mon travail.
Quel est le meilleur programme pour monter une vidéo ?
Je veux un outil pour percer du béton.
Il me faut un outil pour couper du carrelage.
Il me faudrait un outil simple.
Mets un rappel sur mon téléphone.
Passe l'appel sur mon portable.
Envoie un message à Claire sur son téléphone.
Cherche sur internet le prix d'une RTX 5090.
Cherche le prix d'une RTX 5090 sur internet et dis-moi.
Trouve-moi le meilleur restaurant de Lyon sur internet.
Trouve-moi sur Google un plombier.
Recherche sur Google meilleur aspirateur robot.
Fais une recherche sur internet sur les pompes à chaleur.
Fais une recherche sur les moteurs hors-bord.
Fais-moi une recherche sur le prix du gasoil.
Regarde sur internet si le Leclerc est ouvert.
Va sur internet et cherche la météo marine.
Cherche le mail de Claire sur Amazon.
Cherche dans mes mails la facture d'Amazon.
Cherche la recette que j'ai enregistrée sur le web.
Cherche des vols pour Lisbonne.
Qui a gagné le match hier soir ?
Combien coûte une Tesla Model 3 ?
Comment ouvrir un fichier RAR ?
Comment je fais pour ouvrir les ports de ma box ?
Pourquoi mon PC est lent ?
Pourquoi le volume est si bas ?
Ouvre la porte.
Ferme la porte.
Ferme les volets.
Ferme les yeux.
Ferme-la.
Ferme le dossier.
Il faut ouvrir la fenêtre.
Il faut lancer une machine.
Je veux fermer mon compte bancaire.
J'ouvre une bière et j'arrive.
On va ouvrir un compte à la Poste.
Tu ouvres la porte à ton frère ?
Lance une blague.
Lance les dés.
Lance la machine à laver dans une heure.
Ouvre le vin et mets la table.
Démarre la voiture.
Éteins la lumière du salon.
Éteins la télé.
Il faut que j'éteigne le PC avant de partir.
Comment on redémarre un PC bloqué ?
Coupe la télé.
Coupe le pain.
Monte le chauffage.
Monte me voir.
Monte dans la voiture.
Baisse la luminosité de la lampe du salon.
C'est trop fort ce qu'il a fait hier.
Le son est bon ici.
On a volume 30 litres dans le réservoir.
Il a mis le son à fond toute la nuit.
Le volume d'une sphère de rayon 3 ?
Il parle plus fort que moi.
Le prix du gaz monte et baisse sans arrêt, pourquoi ?
Combien de fois par semaine il faut arroser un cactus ?
Quelle heure il sera à Tokyo quand il sera midi ici ?
À quelle heure ferme le Leclerc ?
À quelle heure se lève le soleil demain ?
Dis-moi à quelle heure part le train pour Rennes.
Il est quelle heure à la gare, sur le panneau ?
Quel jour tombe Pâques l'année prochaine ?
Quel jour il vient, le plombier ?
Il fait un froid de canard.
Et il pleut encore, c'est pas vrai.
Il fait beau aujourd'hui.
Il fera bon vivre là-bas.
La météo marine.
C'est quand mon rendez-vous chez le dentiste ?
Rappelle-moi le nom du plombier.
Rappelle-moi pourquoi on a changé la chaudière.
Rappelle-moi ce que je dois faire à midi.
Rappelle-moi quand tu as fini.
Il m'a réveillé à 7 heures.
Je me réveille à 7 heures demain.
Le réveil a sonné à 6 heures.
Combien de temps il reste avant Noël ?
Combien de temps il faut pour cuire un œuf ?
Il reste combien de pâtes ?
Il reste combien de places pour le concert ?
Annule ma commande Amazon.
Annule le rendez-vous de demain.
Répète-moi le numéro de Claire.
Il répète toujours la même chose.
Continue tout droit après le rond-point.
Continue ton histoire.
J'ai lu mes mails ce matin.
Lis le mail de Claire et réponds-lui.
Cherche le mail de la banque.
J'ai envoyé des mails toute la journée.
J'ai quoi comme options pour Lisbonne ?
Qu'est-ce que j'ai fait hier ?
J'ai regardé un film hier, c'était pas mal.
Je suis allé sur YouTube hier soir.
Il va sur Facebook toute la journée.
J'ai acheté des perceuses sur Amazon.
Tu as vu la vidéo sur YouTube hier ?
C'est quoi l'intérêt de Netflix ?
Amazon a encore perdu mon colis.
Trouve le dernier devis et ouvre-le.
Ferme Chrome et puis après on verra bien.
Raconte-moi une blague.
Ça va ?
Bonjour Jarvis.
Merci beaucoup.
Je suis fatigué ce soir.
Trouve une idée de cadeau pour ma femme.
On mange quoi ce soir ?
Donne-moi une idée de repas rapide pour ce soir.
Résume-moi la révolution française.
Écris une lettre de résiliation pour Free.
Montre-moi comment faire une tarte.
Mets la table.
Mets ton manteau et va jouer dehors.
Ouvre ton cadeau et dis merci.
Alors, tu viens ou quoi ?
Et toi, tu en penses quoi ?
Non mais tu te rends compte, il a ouvert la porte et il est parti.
Bon, je vais y aller, je ferme tout et j'arrive.
Mets un minuteur de 5 minutes pour les pâtes et un autre de 10 minutes pour le riz.
Tu peux m'expliquer la différence entre un volume et une partition ?
# deuxième série, écrite une fois le code fini (première mesure : 167 sur 181, pièges 70 sur 71)
== direct:ouvrir
Dis Jarvis, ouvre-moi donc Excel. => excel
Tu pourrais me lancer Discord ? => Discord
Vas-y, lance Steam. => Steam
Ouvre-moi le dossier devis s'il te plaît. => Devis
Je veux ouvrir Blender. => Blender
Est-ce que tu peux démarrer Paint pour moi ? => Paint
Ouvre WhatsApp. => WhatsApp
Hop, ouvre la calculatrice vite.
Voilà, maintenant tu ouvres Firefox. => firefox
== direct:fermer
Ferme-moi Discord. => Discord
Tu veux bien fermer Firefox ? => firefox
== direct:ouvrir+ouvrir
Lance Discord et Steam. => Discord & Steam
Ouvre-moi Chrome et mes téléchargements. => chrome & Downloads
Ouvre Paint, puis lance la calculatrice. => Paint & calculatrice
== direct:pause+ouvrir
Mets la musique en pause et ouvre Word. => word
== direct:volume_niveau+minuteur
Mets le son à 15 et lance un minuteur de 20 minutes. => 15 & 1200
== direct:fermer+fermer+ouvrir
Ferme Word, ferme Excel et lance Spotify.
== direct:site+volume_bas
Va sur Netflix et baisse le son. => netflix
== direct:site
Ouvre-moi Google Maps s'il te plaît. => google.com/maps
Tu peux me mettre sur YouTube ? => youtube
Va voir sur Doctolib. => doctolib
Ouvre la page Facebook. => facebook
Va sur le site de la SNCF. => sncf
Ouvre Booking. => booking
Je veux aller sur Vinted. => vinted
Ouvre mairie-brest.fr. => mairie
== direct:recherche_web
Trouve-moi une perceuse d'occasion sur Leboncoin. => leboncoin
Cherche la bande-annonce de Dune sur YouTube. => Dune
Va sur YouTube et cherche des vidéos de voile. => voile
Cherche un restaurant italien sur Maps. => maps
Ouvre une recherche Google pour les horaires de la déchetterie. => google
== direct:volume_haut
Tu peux mettre un peu plus fort ?
Augmente un peu le son là.
== direct:volume_bas
Baisse le son s'il te plaît, c'est trop fort.
C'est beaucoup trop fort.
Baisse un petit peu le son.
== direct:volume_niveau
Mets le son à fond. => 100
Volume à 80 pour cent. => 80
Mets le volume à dix. => 10
Son au minimum. => 10
Tu peux mettre le son à 60 ? => 60
== direct:son_remis
Tu peux remettre le son ?
== direct:reprendre
Relance la musique s'il te plaît.
== direct:heure
Il est quelle heure en ce moment ? => 14
Quelle heure est-il à Los Angeles ? => 5 heures
Tu sais quelle heure il est ? => 14 heures
Il est quelle heure en Chine là maintenant ? => 21
L'heure à Dubaï ? => 17
== direct:date
C'est quel jour demain ? => samedi 26
On sera le combien samedi ? => 26
La date d'aujourd'hui ? => 25
== direct:meteo
Il fait froid dehors ? => Lyon
Tu peux me dire quel temps il fera demain à Strasbourg ? => Strasbourg & demain
C'est quoi la météo cet après-midi ? => aujourd'hui
Il va neiger ce week-end ? => week-end
Est-ce qu'il pleut à Quimper ? => Quimper
Météo de dimanche à Bordeaux. => Bordeaux & dimanche
Il fera beau mardi ? => mardi
Quel temps on aura vendredi ? => vendredi
== direct:minuteur
Lance-moi un chrono de 3 minutes. => 180
Mets-moi un minuteur d'une heure et demie. => 5400
Tu peux me prévenir dans 25 minutes ? => 1500
== direct:reveil
Réveille-moi demain matin à 6 h 30. => 06:30
Mets un réveil demain à 9 heures. => 09:00
Tu me réveilles à 7 h 15 ? => 07:15
Mets-moi une alarme pour 19 heures. => 19:00
== direct:rappel_heure
Rappelle-moi de téléphoner au garage demain après-midi. => 15:00 & 2026-12-26
Rappelle-moi vendredi prochain à 10 heures de payer le loyer. => 10:00 & 2027-01-01
Pense à me rappeler de sortir le linge à 16 heures. => 16:00
Rappelle-moi ce soir à 21 heures de fermer le garage. => 21:00
Rappelle-moi qu'il faut acheter du lait à 18 heures. => 18:00
== direct:rappel_annuler
Coupe le réveil. => reveil
Annule tous mes rappels. => tous
Oublie le minuteur.
== direct:rappel_reste
Il reste combien sur le minuteur ?
Combien de temps il reste au minuteur ?
== direct:repete
T'as dit quoi ?
J'ai pas entendu.
Tu peux me répéter ça ?
== direct:eteindre
Éteins mon PC.
Arrête l'ordinateur.
Tu peux éteindre l'ordinateur dans 30 minutes ? => 30
== direct:mails
Regarde mes mails.
Est-ce que j'ai des nouveaux mails ?
Donne-moi mes derniers mails.
== direct:agenda_voir
Qu'est-ce qu'il y a de prévu aujourd'hui ?
Mon planning de demain. => demain
J'ai un rendez-vous demain ? => demain
== direct:tache
Mets des piles sur la liste de courses. => piles
Tu peux ajouter du café à ma liste ? => caf
== direct:calcul
Combien ça fait 25 fois 4 ? => 100
150 divisé par 6. => 25
20 % de 80, ça fait combien ? => 16
Tu peux me calculer 45 plus 78 ? => 123
== mode:ollama
Remets-toi en local.
Repasse en local s'il te plaît.
== mode:etat
Là tu tournes sur quoi ?
T'es sur Claude là ?
C'est quoi ton modèle ?
Tu es en local ou pas ?
== mode:forfait
Tu peux repasser sur Claude ?
== projet
Fais-moi un petit site internet pour vendre des bateaux.
J'aimerais que tu me développes une appli de suivi de budget.
Écris-moi un script Python qui trie des photos.
== direct:ouvrir>cerveau
Ouvre Excel et fais-moi un tableau des dépenses du mois. => excel
Lance Word et prépare un courrier pour EDF. => word
== direct:heure>cerveau
Il est quelle heure et est-ce que la boulangerie est encore ouverte ?
== cerveau
T'as vu le match hier ?
C'est ouvert le dimanche, Leroy Merlin ?
Google a sorti un nouveau truc ?
J'ai mis le son trop fort hier.
Il faut que je ferme les volets avant ce soir.
Maman, ouvre la porte !
Tu peux ouvrir la fenêtre, il fait chaud.
Ouvre la bouche.
Lance-moi la balle.
Ferme ta gueule.
Va te coucher.
Va chercher le pain.
Mets du sel dans l'eau.
Mets tes chaussures, on y va.
On part à quelle heure demain ?
Il est quelle heure le film ce soir ?
Quel temps de cuisson pour un rôti de 800 grammes ?
Combien de temps il reste à la machine ?
Combien il reste sur mon compte ?
Il me reste combien de jours de congé ?
Monte, on t'attend.
Baisse les bras.
Coupe les tomates.
Le local de la mairie est ouvert ?
Le modèle de la voiture c'est quoi ?
On passe par Rennes ou par Nantes ?
Claude a appelé ce matin.
Passe-moi le sel.
Mets Claude au courant.
Tu es sur la photo ?
Tu es en forme aujourd'hui ?
On est sur la bonne route ?
Tu fonctionnes comment ?
Rappelle Claire demain.
Rappelle-moi qui a écrit Germinal.
Je te rappelle à 17 heures.
Elle m'a rappelé à 9 heures.
Réveille les enfants à 8 heures.
Annule tout.
Supprime le rappel que j'ai vu sur mon téléphone de vendredi dernier.
Répète après moi : bonjour.
Éteins la musique et la lumière.
Éteins le four dans dix minutes.
Redémarre la box.
Calcule l'aire d'un cercle de rayon 5.
Combien font deux verres d'eau en millilitres ?
C'est quoi 5 G ?
20 euros, ça fait combien en dollars ?
Fais un programme pour ma semaine de vacances en Bretagne.
Crée un compte sur Leboncoin.
Écris un poème sur la mer.
Code postal de Vannes.
Fais une liste de jeux pour l'anniversaire de Tom.
Programme de TF1 ce soir ?
Corrige la dictée de ma fille.
Recherche dans mes documents le contrat d'assurance.
Trouve sur internet les horaires du Leclerc.
Cherche qui a inventé le téléphone.
Regarde la météo marine sur internet.
Netflix c'est combien par mois ?
YouTube ne marche plus.
Lis ce mail.
J'ai reçu un mail bizarre d'EDF.
On a rendez-vous quand avec le notaire ?
Le minuteur est cassé.
Bon, moi je vais me coucher, éteins pas la lumière.
Il a dit ouvre Chrome et rien ne s'est passé.
Est-ce que je dois éteindre le PC la nuit ?
Pourquoi tu as ouvert Chrome ?
Arrête de dire n'importe quoi.
La réunion est à 15 heures, rappelle-moi le code Zoom.
Ouvre le budget.
Bon, on va sur Leboncoin.
Regarde si y'a des selles de vélo sur Vinted.
# troisième série, même principe (première mesure : 121 sur 131, pièges 62 sur 64)
== direct:ouvrir
Jarvis ouvre Audacity. => Audacity
Peux-tu ouvrir le dossier Projets ? => Projets
Tu m'ouvres le gestionnaire des tâches ?
Euh Jarvis, lance-moi Epic Games. => Epic
Ouvre mes vidéos là. => Vid
Ouvre voir le bloc-notes.
== direct:ouvrir+ouvrir
Ouvre Word et aussi Excel. => word & excel
Lance Steam puis Discord. => Steam & Discord
== direct:ouvrir+volume_haut
Ouvre Spotify et monte un peu le son. => Spotify
== direct:volume_niveau+reprendre
Mets le son à 40 et reprends la musique. => 40
== direct:site+site
Ouvre YouTube et Facebook. => youtube & facebook
== direct:heure+date
Quelle heure il est et on est quel jour ? => 14 & 25
== direct:site
Va sur Amazon là. => amazon
Tu peux m'ouvrir Netflix ? => netflix
Ouvre le site d'Ikea. => ikea
Affiche-moi YouTube. => youtube
Mets-moi sur Twitch. => twitch
Ouvre Wikipédia. => wikipedia
Va sur France Info. => francetvinfo
== direct:recherche_web
Tu peux me trouver un tuto pour changer un robinet sur YouTube ? => robinet
Cherche une table basse sur Ikea. => ikea
Ouvre Leboncoin et cherche une remorque à bateau. => leboncoin & remorque
Trouve l'aéroport de Nantes sur Google Maps. => maps
== direct:volume_bas
Tu peux baisser le son ?
Le son est trop fort.
Baisse encore un peu.
== direct:volume_niveau
Mets-moi le volume à trente-cinq. => 35
Le volume à cent. => 100
Monte le volume au max. => 100
== direct:heure
Quelle heure il est à Montréal ? => 8 heures
Dis-moi quelle heure il est. => 14 heures
Il est quelle heure à la Réunion ? => 17 heures
== direct:date
On est quel jour après-demain ? => dimanche 27
Quel jour sommes-nous ? => vendredi
== direct:meteo
Quel temps fait-il à Saint-Malo en ce moment ? => Saint-Malo
La météo à Toulouse ce week-end. => Toulouse & week-end
Va-t-il pleuvoir demain ? => demain
Il fait combien à Madrid ? => Madrid
Il fait chaud à Nice ? => Nice
Jarvis, la météo. => Lyon
== direct:minuteur
Mets-moi un minuteur sur 12 minutes. => 720
Rappelle-moi dans deux heures de rentrer le linge. => 7200 & rentrer
== direct:reveil
Tu peux me mettre un réveil pour 6 heures ? => 06:00
Règle le réveil à 7 h 30 pour lundi. => 07:30 & 12-28
== direct:rappel_heure
Rappelle-moi d'appeler maman dimanche à 18 heures. => 2026-12-27 & 18:00
Mets un rappel pour demain 10 heures : réunion avec Paul. => 10:00 & Paul
Rappelle-moi le 5 janvier à 9 heures de déclarer la TVA. => 2027-01-05 & TVA
Rappelle-moi de récupérer le colis à midi demain. => 12:00 & 2026-12-26
== direct:rappel_annuler
Supprime le minuteur.
Annule l'alarme de demain.
== direct:mails
Tu peux regarder si j'ai des mails ?
J'ai du courrier ?
== direct:agenda_voir
J'ai quoi à l'agenda demain ? => demain
Qu'est-ce que j'ai au programme aujourd'hui ?
== direct:calcul
C'est combien 48 divisé par 4 ? => 12
Combien font douze fois douze ? => 144
Combien font 1 200 moins 15 % ? => 1020
== direct:redemarrer
Redémarre l'ordi s'il te plaît.
== direct:alim_annuler
N'éteins pas l'ordinateur.
== mode:etat
Tu tournes en local ou sur Claude ?
On est sur quel modèle là ?
== mode:ollama
Allez, on repasse en local.
== projet
Tu peux me coder un petit jeu de Tetris ?
Fais un site de la mairie.
== direct:site>cerveau
Ouvre Amazon et dis-moi si ma commande est arrivée. => amazon
== direct:volume_bas>cerveau
Baisse le son et dis-moi qui a gagné le Tour de France en 1998.
== cerveau
Ouvre les huîtres.
Ouvre-toi un peu aux autres.
Ouvre Photoshop.
Lance le lave-vaisselle.
Ferme le portail.
On ferme à quelle heure ?
Je lance une lessive et je reviens.
Tu peux fermer la porte derrière toi ?
Va voir ta grand-mère.
Va te laver les mains.
Mets la clim.
Mets le couvert et appelle les enfants.
Monte les valises dans la chambre.
Baisse d'un ton.
Coupe-moi une part de gâteau.
Reste là.
Reste avec Claude.
On passe chez toi en local ou en visio ?
Je passe sur Claude pour la suite du projet.
Tu passes à quelle heure ?
Tu es où ?
Tu es là ?
T'es sûr ?
C'est quel modèle ton téléphone ?
Quelle heure tu veux manger ?
L'heure d'hiver c'est quand ?
Il est quelle heure quand tu te lèves ?
Quel jour férié on a en mai ?
Il pleut des cordes.
Il va pleuvoir, rentre le linge.
Il fait trop chaud ici.
Rappelle-moi à quelle heure ferme la banque.
Je dois rappeler le garage demain à 9 heures.
Ils ont annulé le réveil des enfants.
Il reste combien de lait ?
Combien de minutes pour cuire des pâtes ?
Qu'est-ce que tu as mangé ?
Répète ta leçon.
Continue comme ça.
La suite au prochain épisode.
Éteins la lumière.
Cherche les clés.
Cherche mon téléphone.
Trouve-moi une solution pour réparer ça.
Cherche pas, c'est cassé.
Fais une recherche sur mon grand-père.
Écris le script de la vidéo de Noël.
Mon site web est en panne.
Tu as programmé la machine ?
Regarde ce que je fais.
Je veux acheter une perceuse sur Leboncoin.
On regarde un film sur Netflix ?
Il y a quoi ce soir sur Arte ?
C'est quoi le meilleur film sur Netflix ?
J'ai commandé sur Amazon et j'attends.
Trois fois rien.
Un plus un égale deux, non ?
C'est quoi la moitié du chemin ?
On était deux sur trois à venir.
Merci Jarvis.
Stop.
D'accord.
Oui.
Non merci, ça ira.
== direct:applis_creer
Programme-moi un outil de sauvegarde automatique.
# relecture du lot : phrases d'attaque, les premières étaient ratées
== cerveau
Rappelle-moi ce qu'on a dit lundi.
Rappelle-moi le film qu'on a vu samedi.
Rappelle-moi au téléphone à 15 heures.
Rappelle-moi mardi le 29 à 8h de payer l'impôt.
Donne-moi l'heure de la réunion.
Ouvre le fichier config.io.
Ouvre le dossier rapport.fr.
Ouvre Chrome, non, Word.
Monte le son, non baisse le son.
Éteins le portable.
Relance la machine.
Tu disais quoi à Paul ?
Cherche des vis inox sur Leroy Merlin et sur Amazon.
La racine carrée de -4.
Lance le studio de musculation.
Ouvre Word lettre maman.
Ouvre Excel budget 2026.
Ouvre Chrome en navigation privée.
Combien font 10 divisé par 0 ?
== direct:rappel_heure
Rappelle-moi ce soir à minuit de fermer le portail. => 00:00 & 2026-12-26
Rappelle-moi demain à midi et demi de manger. => 12:30 & rappel : manger
Rappelle-moi à midi moins le quart de lancer le riz. => 11:45 & rappel : lancer le riz
Rappelle-moi à 9 heures moins 10 de partir. => 20:50 & rappel : partir
== direct:reveil
Mets une alarme pour demain 6 h 45. => 06:45 & 2026-12-26
Réveille-moi à 7 heures moins le quart. => 06:45
== direct:calcul
Calcule 500 - 120 + 30. => 410
Combien font 1000 - 250 ? => 750
== direct:volume_bas
Mets le son plus bas. => baisser
Mets le volume un peu plus bas. => baisser
Baisse le son plutôt.
== direct:volume_niveau
Mets le son au plus bas. => 'niveau': 10
== direct:retenir+volume_haut
Note que Paul arrive demain et monte le son. => 'Paul arrive demain'}
== direct:date
On est quel jour le 14 juillet ? => ce sera le mercredi 14 juillet 2027
== direct:meteo
La météo de samedi prochain. => samedi prochain
Quel temps il fera le week-end prochain ? => week-end prochain
== direct:site>cerveau
Ouvre Amazon et achète des piles. => achète des piles
== direct:ouvrir
Ouvre le navigateur Firefox. => firefox
== direct:heure
Quelle heure est-il à la Réunion ? => La Réunion, il est 17
== direct:volume_haut>cerveau
Monte le son et passe en local. => reste passe en local
== cerveau
Paul m'a dit de fermer Word.
J'ai ouvert Chrome ce matin.
Tu crois que je peux fermer Excel ?
Quand tu lances Spotify, ça rame.
Demain il faut que je lance une lessive.
On ouvre les cadeaux à minuit.
Il est monté au grenier.
Les enfants, on va sur la plage.
Maman a dit pas plus fort.
Le film commence à 21 heures.
Mets tes chaussures et ferme la porte.
Ouvre-moi une bière.
Ferme bien la voiture.
Tu ouvres quand la boutique ?
Baisse d'un ton, tu veux.
Prends le pain et ouvre le beurre.
Montre-moi tes mains.
Affiche ta liste au frigo.
Lance-lui le ballon.
Rappelle-moi pourquoi on a acheté ça lundi.
Rappelle-moi le prix qu'on a payé samedi.
Quelle heure tu m'as dit déjà ?
C'est quand la réunion de demain ?
Le réveil de Paul sonne à 7 heures.
Il reste combien de lait ?
Coupe le gâteau en huit.
Coupe la vidéo en deux parties.
Annule mon rendez-vous chez le dentiste.
Arrête le four.
Éteins la télé et va te coucher.
Éteins l'ordi de Paul.
Pourquoi le PC redémarre tout seul ?
Tu as vu le mail de Claire ?
Trouve-moi un cadeau pour maman.
Combien fait un litre en gallons ?
La moitié du temps il répond pas.
Combien ça fait en euros, 50 dollars ?
Quel jour ils passent les poubelles ?
Il va pleuvoir, rentre le linge.
Tu préfères Lyon ou Marseille ?
Quel temps il faisait hier ?
Je suis passé sur Claude hier soir.
Pourquoi tu passes pas en local ?
C'est mieux en local ou sur Claude ?
Un modèle réduit de bateau, ça coûte combien ?
Répète pas ça à maman.
Continue tes devoirs.
On a fait un site pour le club l'an dernier.
Raconte-moi un jeu que tu connais.
Il a écrit un programme en 1984.
J'ouvre Word et rien ne se passe.
Ouvre Word, non, Excel.
Le son est bizarre sur YouTube.
Va sur ton lit.
Cherche dans mes mails la facture EDF.
== direct:volume_bas
Tu pourrais pas baisser le son ?
Baisse encore un peu le volume.
== direct:volume_haut
Vas-y, monte le son.
== direct:volume_niveau
Mets-moi le volume à quarante-cinq. => 'niveau': 45
Pousse le son à 80 %. => 'niveau': 80
== direct:ouvrir
Est-ce que tu veux bien lancer Firefox ?
Bon allez, ouvre PowerPoint. => powerpoint
Tu m'affiches le dossier devis ? => Devis
== direct:fermer
Tu peux quitter Discord s'il te plaît ? => Discord
Il faut que tu fermes Spotify. => Spotify
== direct:ouvrir+ouvrir
Lance Discord et Steam. => Discord & Steam
Tu peux m'ouvrir Outlook puis Firefox ? => outlook & firefox
== direct:site
Emmène-moi sur Vinted. => vinted.fr
Ouvre-moi le site de la SNCF. => sncf-connect
== direct:recherche_web
Tu peux me chercher des pneus sur Leboncoin ? => pneus & leboncoin
Trouve-moi un tuto soudure sur YouTube. => tuto soudure & youtube
== direct:meteo
Il fera beau samedi ? => samedi
Tu peux me dire s'il va pleuvoir à Brest demain ? => Brest & demain
Quel temps fera-t-il lundi à Toulouse ? => Toulouse & lundi
== direct:heure
Il est quelle heure à Montréal ? => 8 heures
T'as l'heure ? => 14 heures
== direct:date
On sera quel jour dimanche ? => 27 décembre
== direct:minuteur
Lance un minuteur de trois quarts d'heure. => 2700
Préviens-moi dans dix minutes. => 600
== direct:reveil
Réveille-moi lundi à six heures trente. => 06:30 & 2026-12-28
Mets le réveil à 7h15 demain. => 07:15
== direct:rappel_heure
Rappelle-moi mercredi à 14 h d'appeler le notaire. => 14:00 & 2026-12-30 & notaire
Mets-moi un rappel à 19 heures pour sortir le rôti. => 19:00 & rôti
== direct:rappel_annuler
Annule mon réveil. => reveil
== direct:calcul
Combien ça fait 12 fois 12 ? => 144
Ça fait combien 15 % de 80 ? => 12
C'est combien 7 fois 8 ? => 56
== direct:volume_bas>cerveau
Baisse le son et explique-moi la TVA. => explique-moi la TVA
== direct:eteindre
Tu peux éteindre l'ordinateur dans un quart d'heure ? => 15
== cerveau
Corrige mes tests de français.
Ouvre d'abord la porte du garage.
Tu as fermé Word ?
Ferme les yeux deux minutes.
Mets-toi à table.
Le volume du coffre c'est combien de litres ?
Volume du cube de 3 mètres ?
Passe le sel.
Rappelle-toi de Claire ?
Rappelle Claire ce soir.
Je dois rappeler le garage à 16 heures.
Tu peux noter les dépenses de la semaine ?
Un rappel, c'est quoi ?
Le réveil a pas sonné ce matin.
Demain on est de repos.
Il est tard, on mange à quelle heure ?
Ouvre l'œil et le bon.
Lance pas Spotify maintenant.
Je sais pas ouvrir Excel.
Est-ce que Discord est ouvert ?
Spotify consomme combien de mémoire ?
C'est Paul qui a ouvert YouTube.
Va sur la gauche.
Va voir si le chien dort.
Écris à Claire que j'arrive.
Dix moins trois personnes, ça suffit ?
C'est à fond là-bas.
Tout tourne autour de lui.
Encore toi ?
La carte est pleine de miettes.
== direct:ouvrir+fermer
Ouvre Word et ferme Excel.
== direct:pause
Mets la musique en pause.
Pause s'il te plaît.
== direct:suivant
Passe à la chanson suivante.
== direct:site
Tu peux aller sur Wikipédia ? => wikipedia
Va sur mairie-vannes.fr. => mairie-vannes.fr
== direct:ouvrir
Ouvre voir mes factures. => Factures
Lance-moi GIMP. => GIMP
== direct:date
On est le combien ? => 25 décembre
== direct:meteo
Météo Marseille. => Marseille
Quel temps fait-il au Havre ? => Le Havre
== direct:minuteur
Un minuteur de 3 minutes pour le thé. => 180 & thé
== direct:reveil
Programme une alarme à 6 heures du matin. => 06:00
== direct:rappel_heure
Rappelle-moi le 2 janvier de renouveler l'assurance. => 2027-01-02
Rappelle-moi ce soir de sortir les poubelles. => 20:00
"""

APPS = ("Word|Excel|PowerPoint|Outlook|Google Chrome|Firefox|Microsoft Edge|Spotify|VLC media player|Discord|Steam|Blender|"
        "OBS Studio|Paint|Bloc-notes|Calculatrice|ComfyUI Desktop|Paramètres|Photos|Visual Studio Code|WhatsApp|Ollama|"
        "Hermes|Gestionnaire des tâches|Explorateur de fichiers|Invite de commandes|Horloge|Calendrier|Caméra|Prisme|GIMP|"
        "Audacity|DaVinci Resolve|7-Zip|qBittorrent|Epic Games Launcher|NVIDIA App|LocalSend|Windows PowerShell").split("|")
DOSSIERS = [("Bureau", ["desktop"]), ("Documents", ["mes documents"]), ("Téléchargements", ["downloads"]),
            ("Images", ["pictures", "photos", "mes photos"]), ("Vidéos", ["videos"]), ("Musique", ["music", "ma musique"]),
            ("Factures", []), ("Projets", []), ("Bateau", []), ("Devis", []), ("ComfyUI", []),
            ("Sorties de ComfyUI", ["output"]), ("ComfyStudio", ["dossier du studio"]), ("Photos vacances 2025", [])]
NOW = time.strptime("2026-12-25 14:00", "%Y-%m-%d %H:%M")          # un vendredi


def lire() -> list[tuple[str, str, list[str]]]:
    out, voie = [], ""
    for line in CAS.strip().splitlines():
        if line.startswith("== "):
            voie = line[3:].strip()
        elif line.strip() and not line.startswith("#"):
            phrase, _, attendu = line.partition(" => ")
            out.append((phrase.strip(), voie, [x.strip() for x in attendu.split(" & ") if x.strip()]))
    return out


@contextlib.contextmanager
def faux_pc():
    """Une carte du PC inventée, une ville, un minuteur en cours, une réponse à répéter ; tout est remis après."""
    from jarvis import carte_pc, config as C, core, direct, projets, tools
    from jarvis.tools import comfystudio, encadres, horloge, system
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-banc-"))
    cfg = C.load_config()
    cfg["cerveau"]["fournisseur"] = "ollama"
    cfg["ville"] = "Lyon"
    H = "C:\\Users\\JB"

    def e(n, g, c=None, al=()):
        return carte_pc._entree(n, g, c or n, "menu", list(al), cible=n if g == "app" else "")
    carte = ([e(a, "app") for a in APPS]
             + [e(d, "dossier", H + "\\" + {"Téléchargements": "Downloads"}.get(d, d), al) for d, al in DOSSIERS]
             + [e("facture garage", "fichier", H + r"\f.pdf", ["facture garage.pdf"]),
                e("devis toiture", "fichier", H + r"\d.pdf", ["devis toiture.pdf"]),
                e("budget 2026", "fichier", H + r"\b.xlsx", ["budget 2026.xlsx"])])
    saved = (C.DATA, carte_pc.CHEMIN_USAGE, carte_pc.CHEMIN_CACHE, system.app_catalog, comfystudio.joignable,
             tools.runtime.config, os.path.isdir, horloge.en_attente, dict(core.DERNIERE), dict(carte_pc._etat),
             projets.current, dict(direct._last), encadres.ville_par_defaut)
    isdir = os.path.isdir
    try:
        C.DATA = tmp
        carte_pc.CHEMIN_USAGE, carte_pc.CHEMIN_CACHE = tmp / "u.json", tmp / "c.json"
        tools.runtime.config = cfg
        carte_pc._installer(carte)
        carte_pc._etat["t"] = time.time() + 9e5
        system.app_catalog = lambda wait=False: {a: (a, a, a) for a in APPS}
        comfystudio.joignable = lambda *a, **k: None
        projets.current = lambda *a, **k: None
        os.path.isdir = lambda p: str(p).startswith("C:\\") or isdir(p)
        horloge.en_attente = lambda *a, **k: [(None, "Le minuteur de 5 minutes est terminé.", None)]
        core.DERNIERE.update(texte="Il fait 12 degrés à Lyon.", t=time.monotonic())
        core.DERNIERE["dit"] = "Il fait 12 degrés à Lyon."
        yield cfg
    finally:
        (C.DATA, carte_pc.CHEMIN_USAGE, carte_pc.CHEMIN_CACHE, system.app_catalog, comfystudio.joignable,
         tools.runtime.config, os.path.isdir, horloge.en_attente) = saved[:8]
        core.DERNIERE.clear(); core.DERNIERE.update(saved[8])
        carte_pc._etat.clear(); carte_pc._etat.update(saved[9])
        projets.current = saved[10]
        direct._last.clear(); direct._last.update(saved[11])
        encadres.ville_par_defaut = saved[12]


def voie(phrase: str, cfg: dict) -> tuple[str, str]:
    """(voie prise, arguments et phrase dite) : le même ordre de passage que core._ask."""
    from jarvis import carte_pc, direct, hermes, projets
    carte_pc.vider_choix()
    direct._last.update(order=None, t=0.0)
    kind = direct.mode_order(phrase)
    if kind:
        return "mode:" + kind, ""
    suite = direct.enchainer(phrase, cfg, now=NOW)
    if suite is not None:
        nom = "direct:" + "+".join(o.kind for o in suite.ordres) + (">cerveau" if suite.reste else "")
        quoi = " ".join(f"{o.tool} {o.args} {o.reply}" for o in suite.ordres) + (f" RESTE {suite.reste}" if suite.reste else "")
        return nom, quoi
    if projets.route(phrase, cfg):
        return "projet", ""
    if hermes.route(phrase, cfg):
        return "hermes", ""
    return "cerveau", ""


def juger(attendue: str, contient: list[str], prise: str, quoi: str) -> str:
    """« » si la voie est la bonne, sinon ce qui cloche."""
    if attendue == "autre":
        connus = ("direct:geste", "direct:numero", "direct:media", "direct:fichier", "direct:mail", "direct:clic")
        from jarvis import direct
        if prise == "cerveau" or (prise.startswith("direct:") and direct._modules_voix()) or prise.startswith(connus):
            return ""
        return "gestes, médias ou cerveau attendus"
    if prise not in attendue.split("|"):
        return "autre voie"
    bas = quoi.lower()
    manque = [x for x in contient if (x[1:].lower() in bas if x.startswith("!") else x.lower() not in bas)]
    return f"arguments : {', '.join(manque)}" if manque else ""


def mesurer(detail: bool = False) -> dict:
    cas, ecarts, pieges, temps = lire(), [], [0, 0], []
    with faux_pc() as cfg:
        for phrase, attendue, contient in cas:
            with contextlib.redirect_stdout(io.StringIO()):
                t0 = time.perf_counter()
                try:
                    prise, quoi = voie(phrase, cfg)
                except Exception as e:                      # une exception est un écart, pas un arrêt du banc
                    prise, quoi = f"{type(e).__name__}: {e}", ""
                temps.append(time.perf_counter() - t0)
            faute = juger(attendue, contient, prise, quoi)
            if attendue == "cerveau":
                pieges[0] += 1
                pieges[1] += not faute
            if faute:
                ecarts.append((phrase, attendue, prise, faute, quoi))
            if detail:
                print(f"{'ÉCART' if faute else 'ok   '} {phrase}  →  {prise}  {quoi}")
    temps.sort()
    return {"total": len(cas), "justes": len(cas) - len(ecarts), "taux": (len(cas) - len(ecarts)) / len(cas),
            "pieges": pieges[0], "pieges_justes": pieges[1], "ecarts": ecarts,
            "median_ms": temps[len(temps) // 2] * 1000, "pire_ms": temps[-1] * 1000}


if __name__ == "__main__":
    r = mesurer("--tout" in sys.argv)
    for phrase, attendue, prise, faute, quoi in r["ecarts"]:
        print(f"ÉCART  {phrase}\n       attendu {attendue}, pris {prise} ({faute}) {quoi[:160]}")
    print(f"\n{r['justes']}/{r['total']} phrases bien aiguillées ({100 * r['taux']:.1f} %) ; pièges laissés au cerveau : "
          f"{r['pieges_justes']}/{r['pieges']} ; {r['median_ms']:.1f} ms par phrase, {r['pire_ms']:.0f} ms au pire")
    if "--json" in sys.argv:
        print(json.dumps({k: v for k, v in r.items() if k != "ecarts"}, ensure_ascii=False))
