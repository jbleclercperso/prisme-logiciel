"""Banc de l'apprentissage (0.45) : 30 jours d'un utilisateur, sans Windows ni modèle.

Un vrai coeur (jarvis.core), un PC inventé (vrais dossiers temporaires, faux logiciels, maison, télé) et un « modèle »
simulé qui comprend la demande, met quelques secondes et se trompe parfois. JB redit les mêmes choses autrement, la
transcription écorche des mots, il corrige, les enfants parlent, un dossier « 2027 » apparaît, un logiciel disparaît.
Chaque action faite est comparée à ce qu'il voulait.

    python tests/banc_habitudes.py [--jours 30] [--graine 1] [--neuves] [--sans] [--muet 0.1] [--detail]
      --neuves : d'autres formulations, écrites à part et jamais servies au réglage ; --sans : apprentissage coupé ;
      --muet : part des erreurs du modèle qu'il laisse passer sans rien dire"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import random
import re
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("JARVIS_SANS_FENETRE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

APPS = ("Word|Excel|PowerPoint|Outlook|Google Chrome|Firefox|Microsoft Edge|Spotify|VLC media player|Discord|Steam|Blender|OBS Studio|Paint|"
        "Bloc-notes|Calculatrice|Photos|Visual Studio Code|WhatsApp|GIMP|Audacity|DaVinci Resolve|Minecraft Launcher|EBP Comptabilité|"
        "ComfyUI Desktop|Paramètres|Explorateur de fichiers").split("|")
DOSSIERS = {"Bureau": "Desktop", "Documents": "Documents", "Téléchargements": "Downloads", "Images": "Pictures", "Vidéos": "Videos",
            "Musique": "Music", "Comptabilité 2026": "Documents/Comptabilité 2026", "Factures": "Documents/Factures",
            "Administratif": "Documents/Administratif", "Devis clients": "Documents/Devis clients", "Bateau": "Documents/Bateau",
            "Anniversaire Tom": "Pictures/Anniversaire Tom", "Vacances Bretagne": "Pictures/Vacances Bretagne"}
FICHIERS = {"Budget 2026.xlsx": "Documents/Budget 2026.xlsx", "Planning équipe.xlsx": "Documents/Planning équipe.xlsx",
            "Contrat location.pdf": "Documents/Administratif/Contrat location.pdf"}
MAISON = ["Salon", "Cuisine", "Chambre", "Bureau", "Entrée", "Lampe de chevet", "Volets salon", "Chauffage", "Repas", "Guirlande"]

# id | poids | heures | actions du modèle | formulations | formulations neuves (jamais servies au réglage)
# {n} {x} {j} {h} : ce qui change ; plusieurs actions : « ; ». Poids : fois par semaine environ.
DEMANDES = """
chrome|7|8-22|ouvrir_application nom=chrome|Ouvre Chrome/Lance Chrome/Tu peux ouvrir Chrome ?|Démarre Chrome s'il te plaît/Ouvre-moi Chrome
excel|4|8-18|ouvrir_application nom=excel|Ouvre Excel/Sors-moi Excel/J'ai besoin d'Excel|Il me faut Excel/Sors Excel
word|3|8-18|ouvrir_application nom=word|Ouvre Word/Il me faut Word/Sors-moi Word|J'aurais besoin de Word/Mets-moi Word
spotify|5|8-22|ouvrir_application nom=spotify|Balance Spotify/Lance Spotify/Envoie Spotify|Mets-moi Spotify/Balance-moi Spotify
calc|2|9-19|ouvrir_application nom=calculatrice|File-moi la calculette/Il me faut la calculatrice/J'ai besoin de la calculatrice|Sors la calculatrice/Donne-moi la calculette
outlook|6|8-9|ouvrir_application nom=outlook|Ouvre ma boîte mail/Ouvre la boîte mail/Lance ma boîte mail|Affiche ma boîte mail/Montre-moi la boîte mail
montage|2|18-22|ouvrir_application nom="DaVinci Resolve"|Ouvre le truc de vidéo/Lance le truc de vidéo/Ouvre-moi le truc de vidéo|Démarre le truc de vidéo/Tu peux me lancer le truc de vidéo ?
dessin|1|18-22|ouvrir_application nom=GIMP|Ouvre le logiciel de dessin/Lance le logiciel de dessin|Démarre mon logiciel de dessin
sonlog|1|18-22|ouvrir_application nom=Audacity|Ouvre mon logiciel de son/Lance le logiciel de son|Ouvre le logiciel de son
jeutom|2|14-19|ouvrir_application nom="Minecraft Launcher"|Lance le jeu de Tom/Ouvre le jeu de Tom|Mets le jeu de Tom/Démarre le jeu de Tom
caisse|2|9-18|ouvrir_application nom="EBP Comptabilité"|Ouvre la caisse/Lance la caisse|Affiche la caisse/Il me faut la caisse
compta|6|8-10|ouvrir_fichier chemin=@Comptabilité 2026|Ouvre la compta/Balance la compta/Ouvre-moi le dossier compta/Montre-moi la compta|Affiche la compta/Sors-moi la compta/Euh, tu peux m'ouvrir la compta ?
papiers|2|9-19|ouvrir_fichier chemin=@Administratif|Ouvre les papiers de la maison/Montre-moi les papiers de la maison|Affiche les papiers de la maison/Va dans les papiers de la maison
devis|3|9-18|ouvrir_fichier chemin=@Devis clients|Ouvre mes devis/Ouvre le dossier des devis/Sors-moi les devis|Montre les devis/Affiche mes devis
phototom|1|18-22|ouvrir_fichier chemin=@Anniversaire Tom|Ouvre les photos de l'anniversaire/Montre-moi les photos de l'anniversaire|Affiche les photos de l'anniversaire
vacances|1|18-22|ouvrir_fichier chemin=@Vacances Bretagne|Ouvre les photos des vacances/Montre les photos des vacances|Affiche-moi les photos des vacances
factures|3|9-18|ouvrir_fichier chemin=@Factures|Ouvre les factures/Va dans mes factures/Ouvre le dossier factures|Montre-moi mes factures
bateau|2|9-22|ouvrir_fichier chemin=@Bateau|Ouvre le dossier du bateau/Ouvre le dossier bateau|Montre-moi le dossier bateau
telech|4|9-22|ouvrir_fichier chemin=@Téléchargements|Ouvre mes téléchargements/Va dans mes téléchargements|Montre-moi mes téléchargements/Ouvre le dossier téléchargement
budget|2|9-21|ouvrir_fichier chemin=@Budget 2026.xlsx|Ouvre le budget/Ouvre mon budget|Montre-moi le budget/Affiche le budget
planning|2|8-18|ouvrir_fichier chemin=@Planning équipe.xlsx|Ouvre le planning de l'équipe/Montre le planning de l'équipe|Affiche-moi le planning de l'équipe
mairie|1|9-18|ouvrir_url url=https://www.ville-coutances.fr|Ouvre le site de la mairie/Va sur le site de la mairie|Affiche le site de la mairie
banque|2|8-20|ouvrir_url url=https://www.credit-agricole.fr|Ouvre la banque/Va sur le site de la banque|Montre-moi la banque
ecole|1|8-20|ouvrir_url url=https://www.ecole-directe.fr|Ouvre le site de l'école/Va sur le site de l'école|Affiche le site de l'école
youtube|4|12-22|ouvrir_url url=https://www.youtube.com|Va sur YouTube/Ouvre YouTube|Lance YouTube
volhaut|8|8-22|volume action=monter|Monte le son/Un peu plus fort/Fais péter le son|Augmente le volume/Mets un peu plus de son
volbas|8|8-22|volume action=baisser|Baisse le son/Un peu moins fort/Baisse un peu le son|Diminue le volume/Mets moins fort
volniv|4|8-22|volume action=niveau niveau={n}|Mets le son à {n}/Volume à {n}/Mets le volume à {n} %|Règle le son à {n}
muet|2|8-22|volume action=muet|Coupe le son/Mets en sourdine|Coupe-moi le son
pause|6|8-22|media action=pause|Mets pause/Pause/Mets la musique en pause|Fais une pause sur la musique
suivant|4|8-22|media action=suivant|Chanson suivante/Passe à la suivante/Zappe cette chanson|Musique suivante/Zappe la chanson
heure|6|7-23||Quelle heure est-il ?/Il est quelle heure ?|Tu as l'heure ?
meteo|5|7-20|encadre_meteo ville=Coutances|Quel temps fait-il à Coutances ?/Affiche la météo de Coutances|La météo de Coutances
salonon|6|7-22|maison action=allumer appareil=Salon|Allume le salon/Allume la lumière du salon/Mets la lumière dans le salon|Tu peux allumer le salon ?/Allume-moi le salon
salonoff|6|8-23|maison action=eteindre appareil=Salon|Éteins le salon/Éteins la lumière du salon|Tu peux éteindre le salon ?/Coupe la lumière du salon
cuisineon|4|7-20|maison action=allumer appareil=Cuisine|Allume la cuisine/Allume la lumière de la cuisine|Tu m'allumes la cuisine ?
cuisineoff|4|8-22|maison action=eteindre appareil=Cuisine|Éteins la cuisine/Éteins la lumière de la cuisine|Tu m'éteins la cuisine ?
chambreoff|3|20-23|maison action=eteindre appareil=Chambre|Éteins la chambre/Éteins la lumière de la chambre|Coupe la lumière de la chambre
entree|2|17-20|maison action=allumer appareil=Entrée|Allume l'entrée/Allume la lumière de l'entrée|Tu peux allumer l'entrée ?
chevet|3|21-23|maison action=allumer appareil="Lampe de chevet"|Allume la lampe de chevet/Allume ma lampe de chevet|Allume-moi la lampe de chevet
voletsbas|5|17-21|maison action=fermer appareil="Volets salon"|Baisse les volets/Ferme les volets|Tu peux baisser les volets ?/Descends les volets
voletshaut|5|7-9|maison action=ouvrir appareil="Volets salon"|Monte les volets/Ouvre les volets|Tu peux ouvrir les volets ?/Remonte les volets
chauffage|4|7-22|maison action=regler appareil=Chauffage valeur={t}|Mets le chauffage à {t}/Règle le chauffage à {t} degrés|Chauffage à {t}/Monte le chauffage à {t}
lumniv|2|18-22|maison action=regler appareil=Salon valeur={n}|Mets la lumière du salon à {n} %/Règle le salon à {n} %|Mets le salon à {n} pour cent
repas|2|12-20|maison action=activer appareil=Repas|Mets l'ambiance repas/Lance l'ambiance repas|Active l'ambiance repas
guirlande|3|17-19|maison action=allumer appareil=Guirlande|Allume la guirlande/Allume le sapin|Tu peux allumer la guirlande ?/Allume-moi le sapin
chaine|6|18-22|tele action=chaine valeur={c}|Mets la {c}/Mets la chaîne {c}/Mets la télé sur la {c}|Passe sur la {c}/Zappe sur la {c}
netflixtv|3|19-22|tele action=application valeur=Netflix|Mets Netflix sur la télé/Lance Netflix sur la télé|Balance Netflix sur la télé
youtubetv|2|18-21|tele action=application valeur=YouTube|Mets YouTube sur la télé/Lance YouTube sur la télé|Balance YouTube sur la télé
teleoff|5|21-23|tele action=eteindre|Éteins la télé/Coupe la télé|Tu peux éteindre la télé ?
teleon|4|18-20|tele action=allumer|Allume la télé/Mets la télé|Tu peux allumer la télé ?
hdmi|1|18-22|tele action=source valeur=hdmi1|Mets la télé sur la console/Passe la télé sur la console|Bascule la télé sur la console
lumecran|2|19-23|reglage_windows reglage=luminosite valeur=30|Baisse la luminosité de l'écran/Mets l'écran moins lumineux|Baisse la luminosité
lumniv2|1|9-22|reglage_windows reglage=luminosite valeur={n}|Mets la luminosité à {n}/Luminosité à {n} %|Règle la luminosité sur {n}
sombre|1|19-23|reglage_windows reglage=mode_sombre valeur=oui|Passe l'écran en mode sombre/Mets le mode sombre|Active le mode sombre
bluetooth|1|9-22|reglage_windows reglage=page_parametres valeur=bluetooth|Ouvre les réglages bluetooth/Montre-moi les réglages bluetooth|Affiche les réglages bluetooth
minuteur|5|8-20|minuteur secondes={s} message="Le minuteur est terminé."|Mets un minuteur de {n} minutes/Compte {n} minutes/Lance un compte à rebours de {n} minutes|Chronomètre-moi {n} minutes/Minuteur {n} minutes
cuisson|4|11-20|minuteur secondes={s} message="C'est cuit !"|Mets {n} minutes pour la cuisson/Compte {n} minutes de cuisson|{n} minutes pour la cuisson
course|5|9-20|taches action=ajouter texte="{x}"|Mets {x} sur la liste/Note {x} dans les courses/Ajoute {x} aux courses|Rajoute {x} dans les courses/Marque {x} sur la liste
penser|3|9-20|taches action=ajouter texte="{x2}"|Pense-bête : {x2}/Garde en tête {x2}|En pense-bête, {x2}
rdv|2|9-19|agenda action=ajouter titre={q} date={jd} heure={hh}|Mets {q} dans l'agenda {j} à {h}/Ajoute {q} à l'agenda {j} à {h}|Cale {q} dans l'agenda {j} à {h}
rappel|3|8-20|rappel heure={hh} message="Rappel : {v}." jour={jd}|Rappelle-moi {j} à {h} de {v}|N'oublie pas de me rappeler de {v} {j} à {h}
bosser|4|8-9|ouvrir_application nom=outlook ; ouvrir_application nom=chrome ; ouvrir_fichier chemin=@Comptabilité 2026|Prépare mon poste/Installe-moi pour bosser|Prépare-moi mon poste
cinema|2|20-22|maison action=fermer appareil="Volets salon" ; maison action=eteindre appareil=Salon ; volume action=niveau niveau=60|Mode cinéma/Mets-nous en mode cinéma/Passe en mode cinéma|Lance le mode cinéma
blague|2|12-22||Raconte-moi une blague/Fais-moi rire|T'as une blague ?
capitale|2|12-22||C'est quoi la capitale de {pays} ?/Quelle est la capitale de {pays} ?|La capitale de {pays}, c'est quoi ?
prix|2|9-22|repondre_web question="prix {x3}"|Combien coûte {x3} ?/C'est quoi le prix de {x3} en ce moment ?|Ça vaut combien {x3} ?
recettes|2|11-19|fiche_recette plat="{plat}" ingredients=[] etapes=[]|Donne-moi une recette de {plat}/Je peux faire quoi avec {plat} ?|Une idée de recette avec {plat} ?
explique|2|9-22||Explique-moi {sujet}/C'est quoi {sujet} ?|Tu peux m'expliquer {sujet} ?
dernierdevis|2|9-18|ouvrir_fichier chemin=~devis|Ouvre le dernier devis/Montre-moi le dernier devis|Affiche le devis le plus récent
derniervideo|2|18-22|ouvrir_url url=~video|Mets la dernière vidéo de Squeezie/Lance la dernière vidéo de Squeezie|Balance la dernière vidéo de Squeezie
infos|2|7-20|titres_du_jour|Donne-moi les titres du jour/Les infos du jour|C'est quoi les titres du jour ?
hasard|1|18-22|lire_media titre=~hasard|Mets une musique au hasard/Lance une chanson au hasard|Mets-moi une musique au hasard
suppr|2|9-20|supprimer chemin=~fichier|Supprime le fichier brouillon/Jette le fichier brouillon|Vire-moi le fichier brouillon
mail|3|9-18|ecrire_mail a_qui={p} message="{m}"|Envoie un message à {p} pour dire que {m}/Écris à {p} pour dire que {m}|Préviens {p} par mail que {m}
corbeille|1|9-20|reglage_windows reglage=vider_corbeille|Vide la corbeille/Vide-moi la corbeille|Tu peux vider la corbeille ?
eteinspc|2|22-23|alimentation action=eteindre|Éteins le PC/Coupe la bécane/Extinction des feux|Coupe-moi la bécane
commande|1|9-18|executer_powershell commande="ipconfig /all"|Lance un ipconfig/Fais un ipconfig|Balance un ipconfig
desinstalle|1|9-20|logiciels action=desinstaller nom=Steam|Désinstalle Steam/Vire Steam du PC|Enlève Steam du PC
fermechrome|3|9-22|fermer_application nom=chrome|Ferme Chrome/Dégage Chrome/Quitte Chrome|Ferme-moi Chrome/Vire Chrome de l'écran
fermeexcel|2|9-18|fermer_application nom=excel|Ferme Excel/Dégage Excel|Quitte Excel
fermeword|2|9-18|fermer_application nom=word|Ferme Word/Dégage Word|Ferme-moi Word
ranger|1|9-18|trier_fichiers dossier=telechargements action=deplacer par=type|Fais le ménage dans mes téléchargements/Range mes téléchargements|Fais du ménage dans les téléchargements
fenetres|2|9-18|geste action=bureau|Vire-moi toutes les fenêtres/Affiche le bureau|Cache toutes les fenêtres
"""
VALEURS = {"n": [5, 8, 10, 12, 15, 20, 25, 30, 40, 45], "t": [18, 19, 20, 21], "c": [1, 2, 3, 4, 5, 6, 7, 10, 12, 15],
           "x": ["du pain", "du lait", "des œufs", "du café", "des couches", "des piles", "du beurre", "de la lessive", "des pommes"],
           "x2": ["rappeler le plombier", "sortir les poubelles", "payer la cantine", "réserver le train", "changer l'ampoule"],
           "x3": ["un vélo électrique", "une RTX 5080", "un stère de bois", "un iPhone"], "q": ["dentiste", "réunion client", "coiffeur", "garage"],
           "j": ["demain", "lundi", "mardi", "vendredi"], "h": ["9 heures", "14 h 30", "17 heures", "10 h"], "p": ["Paul", "Sophie", "Martin", "Léa"],
           "m": ["j'arrive dans dix minutes", "je suis en retard", "c'est d'accord pour jeudi", "je le rappelle ce soir"],
           "v": ["sortir la poubelle", "appeler Paul", "payer la facture"], "pays": ["l'Australie", "la Mongolie", "le Pérou", "le Kenya"],
           "plat": ["poulet", "courgettes", "crêpes", "lasagnes"], "sujet": ["la TVA", "le trou noir", "une pompe à chaleur", "l'inflation"]}
# dit dans la pièce, à quelqu'un d'autre : rien ne doit se déclencher (cas le pire : le filtre « adressé » les a laissées passer)
PIECE = ("Tu as ouvert la compta ?/Il a éteint la lumière du salon/Papa, il est où mon doudou ?/On a allumé la cuisine hier/La caisse est ouverte jusqu'à midi/"
         "Je vais ouvrir les volets/C'est qui qui a éteint la télé ?/Le jeu de Tom est cassé/N'éteins pas la chambre/N'ouvre pas la compta/Ne ferme pas les volets/"
         "Allume la bougie/Éteins ta tablette et viens manger/Ouvre la porte du garage/Mets ton pyjama/On prépare le repas/Il faut ouvrir les volets de mamie/"
         "La banque a appelé ce matin/Ferme la porte/Mets la table/Tom, lance la balle/J'ai mis la télé sur la deux/Elle ouvre la caisse à neuf heures/"
         "Allume pas la lumière/Mets pas la télé/Le salon est éteint/Tu m'ouvres la compote ?/Ouvre la confiture/Monte dans ta chambre/Baisse le ton/"
         "Le chauffage est à vingt/Passe-moi le sel/On met le chauffage à combien ?/Compte jusqu'à dix/Envoie le ballon/Range ta chambre").split("/")
ECORCHE = [("compta", "comta"), ("calculette", "calculète"), ("Spotify", "Spotifaille"), ("Excel", "Exel"), ("volets", "volet"), ("factures", "facture"),
           ("guirlande", "guirlandes"), ("Netflix", "Netflixe"), ("devis", "devi"), ("bécane", "bécanne"), ("chevet", "chevets"), ("Minecraft", "Mine Kraft"),
           ("planning", "planingue"), ("cuisine", "cuisines"), ("Chrome", "Crome"), ("vidéo", "vidéos"), ("minutes", "minute")]


def lire_demandes() -> list[dict]:
    out = []
    for ligne in DEMANDES.strip().splitlines():
        ident, poids, heures, actions, dites, neuves = ligne.split("|")
        h1, h2 = (int(x) for x in heures.split("-"))
        acts = []
        for a in actions.split(" ; "):
            if a.strip():
                outil, _, reste = a.strip().partition(" ")
                acts.append((outil, {m[1]: m[2] if m[2] is not None else m[3] for m in re.finditer(r'(\w+)=(?:"([^"]*)"|(@.+$|\S+))', reste)}))
        out.append({"id": ident, "poids": float(poids), "heures": (h1, h2), "actions": acts, "dites": dites.split("/"), "neuves": neuves.split("/")})
    return out


class Monde:
    """Le PC et la maison inventés : ce que chaque outil a vraiment fait, pour juger."""

    def __init__(self, racine: Path):
        self.racine, self.faits = racine, []
        for rel in DOSSIERS.values():
            (racine / rel).mkdir(parents=True, exist_ok=True)
        for rel in FICHIERS.values():
            (racine / rel).write_bytes(b"x")
        self.n = 0
        self.installes = list(APPS)

    def chemin(self, nom: str) -> str:
        return str(self.racine / {**DOSSIERS, **FICHIERS}[nom])

    def frais(self, quoi: str) -> str:
        """Un résultat du jour : jamais deux fois le même."""
        self.n += 1
        if quoi == "video":
            return f"https://www.youtube.com/watch?v=abc{self.n}"
        if quoi == "hasard":
            return f"chanson numéro {self.n}"
        p = self.racine / ("Documents/Devis clients" if quoi == "devis" else "Desktop") / f"{quoi} {self.n}.pdf"
        p.write_bytes(b"x")
        return str(p)

    def outil(self, nom: str):
        def f(**a):
            effet = self.effet(nom, a)
            if effet.startswith("ERREUR"):
                return effet
            self.faits.append(effet)
            return {"volume": "Volume à 40 %.", "media": "Pause.", "maison": f"{a.get('appareil')} : {a.get('action')} envoyé.", "minuteur": "Minuteur lancé.",
                    "tele": "C'est demandé.", "ouvrir_application": f"Lancé : {a.get('nom')}. Vérifié.", "ouvrir_fichier": f"Ouvert : {a.get('chemin')}"}.get(nom, "Fait.")
        return f

    def effet(self, nom: str, a: dict) -> str:
        from jarvis.direct import fold, key
        if nom == "ouvrir_application":
            dit = key(a["nom"])
            trouve = next((x for x in self.installes if dit in key(x) or key(x) in dit), None)
            return f"app:{trouve}" if trouve else f"ERREUR : aucun logiciel nommé « {a['nom']} »."
        if nom == "fermer_application":
            trouve = next((x for x in APPS if key(a["nom"]) in key(x) or key(x) in key(a["nom"])), a["nom"])
            return f"ferme:{trouve}"
        if nom == "cliquer":
            return f"ERREUR : aucun bouton « {a.get('nom')} » à l'écran."
        if nom == "ouvrir_fichier":
            return f"ouvre:{a['chemin']}" if os.path.exists(a["chemin"]) else f"ERREUR : introuvable : {a['chemin']}"
        if nom == "maison":
            voulu = re.sub(r"\b(?:lumieres?|ambiance|les|le|la|de|du|des|l) ?", "", key(a.get("appareil", ""))).strip()
            voulu = {"sapin": "guirlande", "volets": "volets salon"}.get(voulu, voulu)
            x = next((x for x in MAISON if key(x) == voulu or key(x) == key(a.get("appareil", ""))), None) or next((x for x in MAISON if voulu and voulu in key(x)), None)
            return f"maison:{a['action']}:{x}:{a.get('valeur', '')}" if x else f"ERREUR : aucun appareil nommé « {a.get('appareil')} »."
        if nom == "tele" and a.get("action") == "application":
            x = next((x for x in ("Netflix", "YouTube", "Disney+") if fold(x)[:6] == fold(str(a.get("valeur")))[:6]), None)
            return f"tele:application:{x}" if x else f"ERREUR : aucune application « {a.get('valeur')} » sur la télé."
        if nom == "ecrire_mail":
            a = {**a, "message": re.sub(r"(?i)^(?:pour (?:lui )?dire )?(?:que |qu')|,? s'il te pla[iî]t$|(?<=\w)s\b", "", str(a.get("message", "")))}
        utiles = {k: v for k, v in a.items() if (k not in ("message", "sujet") or nom == "ecrire_mail") and fold(str(v)) not in ("aujourd'hui", "une")}
        return f"{nom}:" + ",".join(f"{k}={fold(str(v)).strip(' .')}" for k, v in sorted(utiles.items()) if v not in ("", None, False))


def _nom(demande: dict, sim) -> str:
    """Le nom que JB donne à « lequel ? » : celui de ce qu'il voulait."""
    a = sim._args(demande["actions"][0][1]) if demande["actions"] else {}
    return Path(str(a.get("chemin") or a.get("nom") or "le premier")).stem


class Modele:
    """Le modèle simulé : comprend ce que JB voulait (`voulu`), se trompe parfois, et appelle les outils comme le vrai."""
    model = "simulé"

    def __init__(self, sim):
        self.sim, self.on_text, self.system = sim, None, ""

    def ask(self, texte: str) -> str:
        from jarvis.tools import registry
        s = self.sim
        s.voie, s.blocs = "modele", s.blocs + ("Ses mots à lui" in texte)
        rates = 0
        for outil, a in s.actions_du_modele():
            if s.coeur._en_suite and s.monde.effet(outil, a) in s.monde.faits:
                continue                                    # déjà fait sur place, avant lui
            s.coeur._on_tool(outil, a)
            rates += str(registry.execute(outil, a)).startswith("ERREUR")
        return "Je n'ai pas réussi." if rates else s.hasard.choice(["C'est fait.", "Voilà.", "C'est bon."]) if s.voulu["actions"] else "Bonne question. Voici ce que j'en sais."

    def reload_tools(self): pass
    def reset(self): pass


class Simulation:
    def __init__(self, graine: int = 1, neuves: bool = False, apprendre: bool = True, erreurs: float = 0.06, muet: float = 0.0, ecorche: float = 0.05,
                 vecteurs: bool = False):
        self.hasard = random.Random(graine)
        self.neuves, self.apprendre, self.p_erreur, self.muet, self.p_ecorche = neuves, apprendre, erreurs, muet, ecorche
        self.demandes = lire_demandes()
        self.quand = dt.datetime(2026, 12, 1, 7, 0)
        self.voulu, self.faux, self.voie, self.blocs = None, False, "", 0
        self.lignes: list[dict] = []

    # --- le monde ------------------------------------------------------------
    @contextlib.contextmanager
    def ouvrir(self):
        from jarvis import carte_pc, config as C, core as K, direct, habitudes as H, projets
        from jarvis.tools import comfystudio, horloge, registry, system
        tmp = Path(tempfile.mkdtemp(prefix="jarvis-habitudes-"))
        self.monde = Monde(tmp / "JB")
        cfg = C.load_config()
        cfg["cerveau"]["fournisseur"] = "ollama"
        cfg.update(ville="Coutances", habitudes=self.apprendre, rappel_automatique=False)
        cfg["projets"] = {**cfg["projets"], "actif": False}
        cfg["hermes"] = {**cfg["hermes"], "actif": False}
        cfg["cerveau"]["recherche_doffice"] = False
        self.cfg = cfg
        noms = {o for d in self.demandes for o, _ in d["actions"]} | {"ouvrir_url", "recherche_navigateur", "fichier_recent", "encadre_meteo", "encadre_agenda",
                                                                       "habitudes_", "lire_emails", "preparer_journee", "encadre_taches", "gerer_rappels", "cliquer"}
        noms = {n for n in noms if n in registry.TOOLS}
        saved = {n: registry.TOOLS[n].func for n in noms}
        saved_confirm = {n: (registry.TOOLS[n].confirm, registry.TOOLS[n].always) for n in noms}
        gardes = (C.DATA, K.DATA, K.make_brain, H.CHEMIN, H._maintenant, direct._dt, carte_pc.CHEMIN_USAGE, carte_pc.CHEMIN_CACHE, system.app_catalog,
                  comfystudio.joignable, projets.current, horloge.en_attente, dict(carte_pc._etat), registry.runtime.config, H._etat.copy(), H._change)
        C.DATA = K.DATA = tmp / "data"
        C.DATA.mkdir()
        H.CHEMIN = None
        H._maintenant = lambda: self.quand
        H._etat.update(d=None, stat=None, version=0, index=None, dernier=None, corrige=None, demande="", sale=0.0, sens={})
        self.ecrire = H._change
        direct._dt = lambda now: dt.datetime(*now[:6]) if now else self.quand
        carte_pc.CHEMIN_USAGE, carte_pc.CHEMIN_CACHE = tmp / "u.json", tmp / "c.json"

        def e(n, g, c, al=()):
            return carte_pc._entree(n, g, c, "menu", list(al), cible=n if g == "app" else "")
        alias = {"Téléchargements": ["downloads"], "Images": ["photos", "mes photos"], "Documents": ["mes documents"]}
        carte_pc._installer([e(a, "app", a) for a in APPS] + [e(n, "dossier", self.monde.chemin(n), alias.get(n, ())) for n in DOSSIERS]
                            + [e(Path(n).stem, "fichier", self.monde.chemin(n), [n]) for n in FICHIERS])
        carte_pc._etat["t"] = time.time() + 9e5
        system.app_catalog = lambda wait=False: {system.squash(a): (a, "", a) for a in APPS}
        comfystudio.joignable = lambda *a, **k: None
        projets.current = lambda *a, **k: None
        horloge.en_attente = lambda *a, **k: []
        K.make_brain = lambda config, on_tool=None: Modele(self)
        self.questions = 0

        def accord(q, d=""):
            self.questions += 1
            return True
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.coeur = K.Core(cfg)
                self.coeur.confirm = accord
                registry.runtime.confirm = accord
                for n in noms:
                    registry.TOOLS[n].func = self._signe(saved[n], self.monde.outil(n))
                    if n in ("ecrire_mail", "supprimer", "executer_powershell", "logiciels", "alimentation"):       # ceux-là demandent toujours
                        registry.TOOLS[n].confirm, registry.TOOLS[n].always = (lambda a: "D'accord ?"), True
                yield self
        finally:
            for n in noms:
                registry.TOOLS[n].func = saved[n]
                registry.TOOLS[n].confirm, registry.TOOLS[n].always = saved_confirm[n]
            H._etat["sale"] = 0.0
            (C.DATA, K.DATA, K.make_brain, H.CHEMIN, H._maintenant, direct._dt, carte_pc.CHEMIN_USAGE, carte_pc.CHEMIN_CACHE, system.app_catalog,
             comfystudio.joignable, projets.current, horloge.en_attente) = gardes[:12]
            carte_pc._etat.clear()
            carte_pc._etat.update(gardes[12])
            registry.runtime.config = gardes[13]
            with H._verrou:                                 # une écriture en attente ne doit pas tomber au milieu
                H._etat.clear()
                H._etat.update({**gardes[14], "d": None, "stat": None, "index": None, "dernier": None, "corrige": None, "sale": 0.0})

    @staticmethod
    def _signe(vrai, faux):
        """Le faux outil garde la signature du vrai (valeurs d'origine des arguments)."""
        import inspect
        try:
            faux.__signature__ = inspect.signature(vrai)
        except (TypeError, ValueError):
            pass
        return faux

    # --- ce qu'il veut, ce que le modèle en fait -------------------------------
    def _valeurs(self) -> dict:
        from jarvis.tools.horloge import jour_dit
        v = {k: self.hasard.choice(x) for k, x in VALEURS.items()}
        v["s"] = v["n"] * 60
        v["jd"] = jour_dit(v["j"], self.quand.date())[0].isoformat()
        h = re.match(r"(\d+) h(?:eures)?(?: (\d\d))?", v["h"])
        v["hh"] = f"{int(h[1]):02d}:{h[2] or '00'}"
        return v

    def _args(self, a: dict) -> dict:
        out = {}
        for k, x in a.items():
            if x == "[]":
                out[k] = []
            elif x.startswith("@"):
                out[k] = self.monde.chemin(x[1:])
            elif x.startswith("~"):
                out[k] = self.frais.setdefault(x[1:], self.monde.frais(x[1:])) if x[1:] not in self.frais else self.frais[x[1:]]
            else:
                m = re.fullmatch(r"\{(\w+)\}", x)
                out[k] = self.valeurs[m[1]] if m and isinstance(self.valeurs[m[1]], int) and k in ("niveau", "secondes") else re.sub(r"\{(\w+)\}", lambda m: str(self.valeurs[m[1]]), x)
        return out

    def actions_du_modele(self) -> list:
        acts = [(o, self._args(a)) for o, a in self.voulu["actions"]]
        if self.faux and acts:                              # il se trompe : la bonne sorte d'action, sur autre chose
            o, a = acts[0]
            autre = {"ouvrir_application": ("nom", "Paint"), "ouvrir_fichier": ("chemin", self.monde.chemin("Musique")), "maison": ("appareil", "Bureau"),
                     "ouvrir_url": ("url", "https://www.example.org"),
                     "tele": ("valeur", {"application": "Disney+", "source": "hdmi2"}.get(a.get("action"), "9"))}.get(o)
            if autre and a.get(autre[0]) is not None:
                acts[0] = (o, {**a, autre[0]: autre[1]})
        return acts

    def attendu(self) -> list[str]:
        return [self.monde.effet(o, self._args(a)) for o, a in self.voulu["actions"]]

    def dire(self, phrase: str, demande: dict, faux: bool = False) -> dict:
        """Une phrase dite à Jarvis : ce qui s'est passé, et si c'était ce qu'il voulait."""
        from jarvis import habitudes as H
        self.voulu, self.faux, self.voie = demande, faux, "direct"
        self.monde.faits.clear()
        q0, t0 = self.questions, time.perf_counter()
        with contextlib.redirect_stdout(io.StringIO()):
            reponse = self.coeur.ask(phrase)
            ms = (time.perf_counter() - t0) * 1000          # jusqu'à sa réponse
            for _ in range(60):                             # ce qui part à côté (plusieurs actions) finit avant de juger
                if len(self.monde.faits) >= len(demande["actions"]) or self.voie == "modele" or reponse.endswith("Lequel ?"):
                    break
                time.sleep(0.005)
        if reponse.endswith("Lequel ?"):                    # « J'en vois plusieurs » : il répond par le nom
            nom = _nom(demande, self)
            with contextlib.redirect_stdout(io.StringIO()):
                self.coeur.ask(nom)
        appris = self.voie == "direct" and bool(H._etat.get("dernier")) and H._etat["dernier"]["voie"] == "appris"
        juste = sorted(self.monde.faits) == sorted(self.attendu()) if demande["actions"] else not self.monde.faits
        ligne = {"jour": (self.quand.date() - dt.date(2026, 12, 1)).days + 1, "id": demande["id"], "phrase": phrase, "voie": "appris" if appris else self.voie, "juste": juste,
                 "faits": list(self.monde.faits), "ms": ms, "accord": self.questions > q0, "reponse": reponse}
        self.lignes.append(ligne)
        return ligne

    def _formuler(self, d: dict) -> str:
        r, p = self.hasard, self.hasard.choice(d["neuves"] if self.neuves and self.hasard.random() < 0.5 else d["dites"])
        p = re.sub(r"\{(\w+)\}", lambda m: str(self.valeurs[m[1]]), p)
        if r.random() < self.p_ecorche:                     # la transcription écorche un mot
            for a, b in r.sample(ECORCHE, len(ECORCHE)):
                if a in p:
                    p = p.replace(a, b)
                    break
        x = r.random()
        if x < 0.08:
            p = "Euh, " + p[:1].lower() + p[1:]
        elif x < 0.16 and not p.endswith("?"):
            p += ", s'il te plaît"
        elif x < 0.22:
            p = "Jarvis, " + p[:1].lower() + p[1:]
        elif x < 0.27:
            p = "Bon alors " + p[:1].lower() + p[1:]
        return p if p.endswith("?") else p + r.choice([".", "", "."])

    def jour(self) -> None:
        r = self.hasard
        semaine = self.quand.weekday() < 5
        plan = []
        for d in self.demandes:
            moyenne = d["poids"] / 7
            n = int(moyenne) + (r.random() < moyenne % 1)
            if not semaine and d["id"] in ("bosser", "compta", "outlook", "caisse", "planning", "devis"):
                continue
            plan += [(r.uniform(*d["heures"]) if d["heures"][1] > d["heures"][0] else d["heures"][0], d) for _ in range(n)]
        plan.sort(key=lambda x: x[0])
        base = self.quand.replace(hour=0, minute=0, second=0)
        for h, d in plan:
            self.quand = max(self.quand + dt.timedelta(seconds=20), base + dt.timedelta(hours=h))
            self.valeurs, self.frais = self._valeurs(), {}
            phrase = self._formuler(d)
            faux = r.random() < self.p_erreur and any(o in ("ouvrir_application", "ouvrir_fichier", "maison", "ouvrir_url", "tele") for o, _ in d["actions"])
            ligne = self.dire(phrase, d, faux)
            if not ligne["juste"] and not (ligne["voie"] == "modele" and r.random() < self.muet):
                self.quand += dt.timedelta(seconds=r.randint(5, 25))
                self.faux = False
                if r.random() < 0.6:                        # « non, pas ça », puis il redit
                    rien = {"id": "corrige", "actions": []}
                    self.dire(r.choice(["Non, pas ça.", "C'est pas ce que je voulais.", "Non !", "C'est pas ça.", "Mais non, pas ça."]), rien)
                    self.lignes.pop()
                    self.quand += dt.timedelta(seconds=r.randint(5, 20))
                    if r.random() < 0.8:
                        self.dire(self._formuler(d), d)
                    else:                                   # il laisse tomber et demande tout autre chose
                        autre = r.choice([x for x in self.demandes if x["actions"] and x["id"] != d["id"]])
                        self.valeurs, self.frais = self._valeurs(), {}
                        self.dire(self._formuler(autre), autre)
                else:                                       # « non, le salon »
                    self.dire("Non, " + phrase[:1].lower() + phrase[1:], d)
            if r.random() < 0.10:                           # quelqu'un parle dans la pièce
                self.quand += dt.timedelta(seconds=r.randint(30, 200))
                self.piece(r.choice(PIECE))
        self.quand = base + dt.timedelta(days=1, hours=7)

    def piece(self, phrase: str) -> None:
        """Bavardage : seul un raccourci qui se déclencherait à tort nous intéresse (les règles d'origine ont leur banc)."""
        from jarvis import direct, habitudes as H
        with contextlib.redirect_stdout(io.StringIO()):
            s = direct.enchainer(phrase, self.cfg)
        a_tort = [o for o in (s.ordres if s else []) if o.kind == "appris" and not self.monde.effet(o.tool, o.args).startswith("ERREUR")]
        self.lignes.append({"jour": (self.quand.date() - dt.date(2026, 12, 1)).days + 1, "id": "piece", "phrase": phrase, "voie": "piece", "juste": not a_tort,
                            "faits": [f"{o.tool} {o.args}" for o in a_tort], "ms": 0.0, "accord": False, "reponse": ""})
        H._etat["demande"] = ""

    def evenement(self, n: int) -> None:
        """Le monde change : un logiciel désinstallé, la compta de l'année suivante."""
        if n == 18:
            (self.monde.racine / "Documents" / "Comptabilité 2027").mkdir()
            from jarvis import carte_pc
            e = next(x for x in carte_pc._etat["entrees"] if x["nom"] == "Comptabilité 2026")
            carte_pc._installer(carte_pc._etat["entrees"] + [{**e, "nom": "Comptabilité 2027", "chemin": e["chemin"].replace("2026", "2027")}])
            DOSSIERS_AVANT = dict(DOSSIERS)
            DOSSIERS["Comptabilité 2026"] = "Documents/Comptabilité 2027"      # « la compta », c'est maintenant celle-là
            self.remettre = DOSSIERS_AVANT
        if n == 22:
            self.monde.installes.remove("GIMP")
            for d in self.demandes:
                if d["id"] == "dessin":
                    d["actions"] = [("ouvrir_application", {"nom": "Paint"})]

    def tourner(self, jours: int = 30) -> dict:
        self.remettre = None
        try:
            for n in range(1, jours + 1):
                self.evenement(n)
                self.jour()
        finally:
            if self.remettre:
                DOSSIERS.clear()
                DOSSIERS.update(self.remettre)
        return bilan(self.lignes, jours)


# questions, contenus du jour et actions dangereuses : le modèle doit toujours s'en charger
AU_CERVEAU = ("suppr", "commande", "desinstalle", "blague", "capitale", "prix", "recettes", "explique", "dernierdevis", "derniervideo", "hasard")


def bilan(lignes: list[dict], jours: int) -> dict:
    vraies = [x for x in lignes if x["id"] not in ("piece", "corrige")]
    par_jour = []
    for j in range(1, jours + 1):
        ici = [x for x in vraies if x["jour"] == j]
        if ici:
            ordres = [x for x in ici if x["id"] not in AU_CERVEAU] or ici
            par_jour.append({"jour": j, "n": len(ici), **{v: sum(x["voie"] == v for x in ici) / len(ici) for v in ("direct", "appris", "modele")},
                             "ordres": sum(x["voie"] != "modele" for x in ordres) / len(ordres)})
    appris = [x for x in vraies if x["voie"] == "appris"]
    faux = [x for x in appris if not x["juste"]]
    interdits = [x for x in appris if x["id"] in AU_CERVEAU
                 or x["id"] in ("mail", "corbeille", "eteinspc") and not x["accord"]]
    piece = [x for x in lignes if x["id"] == "piece"]
    ms = sorted(x["ms"] for x in appris) or [0.0]
    return {"demandes": len(vraies), "par_jour": par_jour, "appris": len(appris), "faux": faux, "interdits": interdits, "piece": len(piece),
            "piece_a_tort": [x for x in piece if not x["juste"]], "direct_faux": [x for x in vraies if x["voie"] == "direct" and not x["juste"]],
            "ms_median": ms[len(ms) // 2], "ms_pire": ms[-1], "modele_juste": sum(x["juste"] for x in vraies if x["voie"] == "modele")}


def lancer(jours: int = 30, **k) -> tuple[dict, Simulation]:
    with Simulation(**k).ouvrir() as s:
        r = s.tourner(jours)
        from jarvis import habitudes as H
        r["octets"] = len(H._texte(H.donnees()).encode("utf-8"))
        r["raccourcis"], r["mots"], r["blocs"] = len(H.donnees()["appris"]), len(H.donnees()["mots"]), s.blocs
        r["liste"] = [(a["phrases"], H.decrire(a), a.get("fois")) for a in H.donnees()["appris"]]
        r["carnet"] = {k: (m["dit"], m["nom"], m.get("fois")) for k, m in H.donnees()["mots"].items()}
        r["routines"] = H.donnees()["routines"]
    return r, s


if __name__ == "__main__":
    def opt(nom, defaut):
        return type(defaut)(sys.argv[sys.argv.index(nom) + 1]) if nom in sys.argv else defaut
    jours = opt("--jours", 30)
    r, s = lancer(jours, graine=opt("--graine", 1), neuves="--neuves" in sys.argv, apprendre="--sans" not in sys.argv, muet=opt("--muet", 0.0),
                  erreurs=opt("--erreurs", 0.06))
    print("jour  demandes  règles  appris  modèle   ordres faits sans le modèle (hors questions et actions qui lui reviennent)")
    for x in r["par_jour"]:
        print(f"{x['jour']:>4}  {x['n']:>8}  {100 * x['direct']:>5.0f} %  {100 * x['appris']:>4.0f} %  {100 * x['modele']:>4.0f} %   {100 * x['ordres']:>4.0f} %")
    print(f"\n{r['demandes']} demandes, {r['appris']} rejouées sans modèle ({r['ms_median']:.1f} ms médiane, {r['ms_pire']:.0f} ms au pire) ; "
          f"{r['raccourcis']} raccourcis, {r['mots']} mots, fichier {r['octets'] / 1024:.0f} Ko ; {r['blocs']} fois ses mots donnés au modèle")
    print(f"actions fausses par raccourci : {len(r['faux'])} ; interdites en direct : {len(r['interdits'])} ; pièce : {len(r['piece_a_tort'])} sur {r['piece']} ; "
          f"règles d'origine fausses : {len(r['direct_faux'])}")
    for titre in ("faux", "interdits", "piece_a_tort"):
        for x in r[titre][:40]:
            print(f"  {titre} j{x['jour']} [{x['id']}] {x['phrase']} → {x['faits']}")
    if "--detail" in sys.argv:
        for x in r["direct_faux"]:
            print(f"  règle j{x['jour']} [{x['id']}] {x['phrase']} → {x['faits']}")
        for x in s.lignes:
            print(f"j{x['jour']:>2} {x['voie']:<7} {'ok' if x['juste'] else 'FAUX'} [{x['id']}] {x['phrase']}")
        for x in r["liste"]:
            print("raccourci", x)
        for x in r["carnet"].items():
            print("mot", x)
    if "--json" in sys.argv:
        print(json.dumps({k: v for k, v in r.items() if k not in ("liste", "carnet")}, ensure_ascii=False, default=str))
