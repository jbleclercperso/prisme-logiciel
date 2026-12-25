"""Banc de l'aiguillage : des phrases dites comme à l'oral, avec la voie attendue. Sans modèle, sans Windows.

Voies : « direct:<genre>[+<genre>…] » (ordre(s) exécuté(s) sur place), « direct:<genre>>cerveau » (le début sur place,
la suite au cerveau), « mode:<etat|ollama|mixte|forfait> », « projet », « hermes », « cerveau », et « autre » pour les
gestes et médias servis par les modules gestes_voix / composes_voix (au cerveau tant qu'ils ne sont pas là).
« phrase => a & b » : en plus, « a » et « b » doivent se trouver dans les arguments ou dans la phrase dite.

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
Baisse le son et mets pause. => baisser & lecture_pause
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
Pause, tu peux chercher un truc sur internet ? => lecture_pause
== direct:lecture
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
Calcule 1250 plus 20 % de TVA. => 1500
Combien fait 3 plus 4 fois 2 ? => 11
Combien font 12 fois 12 divisé par 3 ? => 48
C'est quoi la racine carrée de 144 ? => 12
Combien font 100 divisé par 8 ? => 12,5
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
Tu peux m'expliquer la différence entre un volume et une partition ?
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
        elif line.strip():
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
    if prise != attendue:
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
