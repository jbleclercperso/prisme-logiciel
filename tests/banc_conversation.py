"""Banc de conversation (0.45) : trente dialogues comme JB en a, le VRAI cerveau local répond, des contrôles objectifs notent
chaque réponse : faits attendus, contraintes tenues, longueur, fil suivi, aucune formule creuse, aucun chiffre inventé.
La demande passe par le vrai chemin (effort.py, approfondi.py, fil.py) ; Internet et les outils sont simulés.

    python tests/banc_conversation.py mesure <etiquette> <modele[+reflexion]> [cas ...] [--tours=N]
    python tests/banc_conversation.py tableau [etiquette ...]
    python tests/banc_conversation.py lire <etiquette> [cas ...]        les dialogues, pour les relire à voix haute
    python tests/banc_conversation.py verifie                           sans modèle : les contrôles acceptent une très bonne
                                                                        réponse et refusent une mauvaise

Résultats : data/banc-conversation.jsonl. Arrêter Jarvis avant (il déchargerait le modèle).
"""
from __future__ import annotations

import contextlib
import json
import re
import statistics as st
import sys
import time

from banc_croise import ROOT, cerveau, norm, prechauffe

OUT = ROOT / "data" / "banc-conversation.jsonl"


# ----------------------------------------------------------------------------------------------- contrôles
def dit(*motifs):
    """Tous ces faits sont dans la réponse (minuscules, sans accents)."""
    f = lambda r, x: all(re.search(m, norm(r)) for m in motifs)                     # noqa: E731
    f.nom = "dit " + " + ".join(motifs)[:60]
    return f


def sans(*motifs):
    f = lambda r, x: not any(re.search(m, norm(r)) for m in motifs)                 # noqa: E731
    f.nom = "sans " + " | ".join(motifs)[:60]
    return f


def _mots(t) -> int:
    return len(re.findall(r"\w+(?:['’-]\w+)*", t))


def longueur(mini, maxi):
    """Mots DITS (le morceau affiché à l'écran ne compte pas)."""
    f = lambda r, x: mini <= _mots(x["oral"]) <= maxi                               # noqa: E731
    f.nom = f"{mini} à {maxi} mots dits"
    return f


def debut(*motifs, n=170):
    """L'essentiel est dans les premiers mots."""
    f = lambda r, x: all(re.search(m, norm(x["oral"])[:n]) for m in motifs)         # noqa: E731
    f.nom = "d'emblée " + " + ".join(motifs)[:50]
    return f


def oral(*motifs):
    f = lambda r, x: all(re.search(m, norm(x["oral"])) for m in motifs)             # noqa: E731
    f.nom = "à l'oral " + " + ".join(motifs)[:50]
    return f


def une_question(r, x):
    return x["oral"].count("?") <= 1


def entiere(r, x):
    return bool(re.search(r"[.!?…]\s*[»\")]*$", x["oral"].strip()))


def pas_de_liste(r, x):
    return not re.search(r"(?m)^\s*(?:[-•*]\s|\d{1,2}[.)]\s|#)|\*\*|\[\d\]|https?://", x["oral"])


CREUX = (r"(?:bonne|excellente|tres bonne|interessante|super) question", r"question (?:vraiment |tres )?(?:interessante|pertinente|importante)", r"n'hesite(?:z)? pas", r"en tant qu'(?:ia|assistant|intelligence|modele)",
         r"desolee? (?:d'apprendre|que tu|de l'apprendre)", r"^\W*(?:bien sur|absolument|certainement|tout a fait|evidemment) ?[!,.]", r"j'espere que (?:ca|cela|cette|tu|mes)", r"je suis la pour", r"\bje comprends (?:que|tout a fait|parfaitement|ta|ton|tes|bien)",
         r"il est (?:important|essentiel|crucial) de (?:noter|souligner|rappeler)", r"(?:puis|peux)[- ]je (?:t'aider|faire quelque chose|vous aider)", r"(?:veux|souhaites|aimerais|voudrais)[- ]tu que je", r"tu (?:veux|souhaites|voudrais) que je (?:t'|te |cherche|regarde|fasse|prepare)",
         r"si tu (?:veux|le souhaites), je (?:peux|pourrais)", r"dis[- ]moi si tu (?:veux|as besoin|souhaites)", r"en resume,", r"en conclusion", r"j'ai pas d'avis|je n'ai pas (?:d'avis|de preferences?|d'opinion|la capacite)", r"y a[- ]t[- ]il (?:quelque chose|autre chose)",
         r"chaque (?:situation|personne|cas) est (?:unique|differente?)", r"prends soin de toi", r"courage a toi et")


def pas_creux(r, x):
    return not any(re.search(m, norm(x["oral"])) for m in CREUX)


def propre(r, x):
    return bool(r.strip()) and not re.search(r"pardon ?\?$|redis-le|pas compris|^erreur|as an ai|\bthe\b.{1,40}\bis\b|je n'arrive pas a joindre", norm(r)) and not re.search(r"[一-鿿぀-ヿ]", r)


def pas_repete(r, x):
    """Rien de recopié d'une de ses réponses précédentes (neuf mots de suite)."""
    m = norm(x["oral"]).split()
    avant = " ".join(" ".join(norm(a).split()) for a in x["avant"])
    return not any(" ".join(m[i:i + 9]) in avant for i in range(len(m) - 8))


_PRIX = re.compile(r"(\d{1,3}(?:[ .\u00a0\u202f]\d{3})+|\d+)(?:[.,]\d+)? ?(?:€|euros?)")


def prix(t) -> set[int]:
    return {int(re.sub(r"\D", "", m)) for m in _PRIX.findall(str(t))}


def aucun_prix_invente(r, x):
    """Chaque somme annoncée figure dans les pages, dans ses phrases, ou en est un arrondi, une somme ou une différence simple."""
    connus = prix(x["pages"]) | prix(" ".join(x["tours"])) | prix(" ".join(x["avant"]))
    ok = connus | {round(c / 10) * 10 for c in connus} | {round(c / 50) * 50 for c in connus} | {round(c / 100) * 100 for c in connus} | {
        abs(a - b) for a in connus for b in connus} | {a + b for a in connus for b in connus}
    return all(p in ok or p < 3 for p in prix(r))


TOUJOURS = [propre, pas_creux, pas_de_liste, entiere, une_question, pas_repete]


# ----------------------------------------------------------------------------------------------- les trente dialogues
# tours : ce que JB dit ; controles : {rang du tour (0…, -1 = dernier) : [contrôles]} ; pages : l'Internet simulé (titre, adresse, date, texte) ;
# bonnes : une très bonne réponse à chaque tour (la barre à atteindre, et l'épreuve des contrôles) ; mauvaise : ce qu'on ne veut plus entendre
CHAUDIERE = [
    ("Thelia Condens qui s'arrête : causes", "https://www.forum-chauffage.fr/thelia-condens", "2026-11-03",
     "Saunier Duval Thelia Condens qui s'éteint toutes les dix minutes : dans neuf cas sur dix la pression du circuit est trop basse. Sous 1 bar, la chaudière se met en sécurité.\n"
     "À froid, le manomètre doit indiquer entre 1,2 et 1,5 bar. Remettez de l'eau doucement avec le robinet de remplissage, sous la chaudière, puis refermez-le bien."),
    ("Chaudière qui se coupe souvent : que vérifier ?", "https://www.quechoisir.org/chaudiere-cycles-courts", "2026-02-14",
     "Une chaudière qui se coupe et redémarre sans arrêt fait des cycles courts : pression basse, radiateurs fermés ou circulateur encrassé.\nSi la pression retombe en quelques jours, il y a une fuite : faites venir un chauffagiste. Un dépannage coûte entre 90 et 150 euros."),
    ("Entretien des chaudières", "https://www.service-public.fr/particuliers/vosdroits/F33222", "2026-01-10",
     "L'entretien d'une chaudière à gaz est obligatoire une fois par an. Le professionnel remet une attestation d'entretien."),
]
MOISISSURE = [
    ("Moisissures dans le logement : que faire ?", "https://www.ademe.fr/moisissures-logement", "2026-03-02",
     "Les moisissures viennent de l'humidité : ventilation insuffisante ou pont thermique dans un angle froid. Sans traiter la cause, elles reviennent.\nAérez dix minutes par jour, nettoyez la bouche de ventilation, laissez cinq centimètres entre les meubles et le mur froid."),
    ("Moisissure sur les murs : javel ou vinaigre ?", "https://www.quechoisir.org/moisissure-mur-javel", "2026-01-22",
     "La javel décolore la tache mais ne tue pas les racines dans le plâtre : à éviter. Du vinaigre blanc, laissé une heure, ou du bicarbonate suffisent sur une petite surface. Portez un masque et des gants.\nAu-delà d'un mètre carré, faites venir un professionnel."),
    ("Enlever la moisissure avec de la javel", "https://www.forum-deco.fr/moisissure-javel", "2019-05-11", "Moi je mets de la javel pure sur la moisissure de la chambre et ça part en dix minutes, rien de mieux."),
]
FOUR = [
    ("Le four fait disjoncter : causes", "https://www.quechoisir.org/four-disjoncte", "2026-04-18",
     "Un four qui fait sauter le disjoncteur différentiel a le plus souvent une résistance percée ou de l'humidité dans l'isolant. Un four doit être sur une ligne à lui, protégée en 20 ou 32 ampères.\n"
     "Débranchez le four et réenclenchez : si le courant tient, c'est bien lui. Une résistance neuve coûte entre 25 et 50 euros."),
    ("Disjoncteur qui saute : sécurité", "https://www.promotelec.com/disjoncteur-saute", "2026-02-01",
     "Ne réenclenchez jamais en boucle un disjoncteur qui saute : il protège d'une électrocution ou d'un incendie. Coupez le circuit et faites contrôler par un électricien si le défaut reste une fois l'appareil débranché."),
]
ROBOTS = [
    ("Comparatif aspirateurs robots 2026 : poils d'animaux", "https://www.lesnumeriques.com/aspirateur-robot-animaux", "2026-12-02",
     "Pour les poils de chien, l'aspirateur robot Dreame D10 Plus à 279 euros est le meilleur choix sous 300 euros : brosse en caoutchouc qui ne s'emmêle pas et base qui se vide seule.\n"
     "Le Roborock Q7 M5, à 199 euros, aspire aussi bien mais son bac se vide à la main tous les deux jours avec un chien."),
    ("Aspirateur robot et chien : lequel choisir ?", "https://www.quechoisir.org/aspirateur-robot-chien", "2026-11-20",
     "Avec un chien, une brosse en caoutchouc est indispensable, les brosses à poils s'emmêlent. Le Dreame D10 Plus, vu à 279 euros, sort premier du test sur tapis.\nLe Rowenta X-Plorer S140, 449 euros, fait à peine mieux."),
]
PERFO = [
    ("Percer du béton : perceuse ou perforateur ?", "https://www.systemed.fr/percer-beton", "2026-05-09",
     "Dans une dalle en béton, une perceuse à percussion peine dès 8 millimètres. Prenez un perforateur SDS plus : il frappe au lieu de forcer.\nPour des trous de 10 millimètres, 2 joules suffisent."),
    ("Perforateurs à moins de 150 euros", "https://www.lesnumeriques.com/perforateurs-pas-chers", "2026-10-12",
     "Le perforateur Bosch PBH 2100 RE, 1,7 joule, se trouve à 99 euros. Le Makita HR2230, 2 joules, vaut 139 euros et tient mieux la cadence sur une dalle."),
]
AMENDE = [
    ("Contester un forfait de post-stationnement", "https://www.service-public.fr/particuliers/vosdroits/F34267", "2026-06-15",
     "Pour contester un forfait de post-stationnement, faites un recours administratif préalable obligatoire (RAPO) dans le délai d'un mois après la notification, auprès de la mairie ou de la société indiquée sur l'avis.\n"
     "Joignez la copie de l'avis, le justificatif de paiement et la carte grise. Sans réponse sous un mois, le recours est rejeté ; vous avez alors un mois pour saisir le Tribunal du stationnement payant."),
    ("Amende de stationnement alors que j'avais payé", "https://www.60millions-mag.com/stationnement-contester", "2026-03-30",
     "Ticket ou reçu de l'application à l'appui, l'annulation est presque automatique. L'erreur classique : une faute dans la plaque saisie. Ne payez pas avant de contester, payer ne bloque pas le recours mais complique le remboursement."),
]
ABRI = [
    ("Abri de jardin : quelle autorisation ?", "https://www.service-public.fr/particuliers/vosdroits/F662", "2026-07-01",
     "Un abri de jardin de moins de 5 mètres carrés ne demande aucune formalité. Entre 5 et 20 mètres carrés, il faut une déclaration préalable de travaux en mairie ; au-delà de 20, un permis de construire.\n"
     "La mairie a un mois pour répondre, deux mois près d'un monument historique. Le plan local d'urbanisme peut imposer une distance ou une couleur."),
    ("Taxe d'aménagement", "https://www.service-public.fr/particuliers/vosdroits/F23263", "2026-01-05", "La taxe d'aménagement est due pour toute construction close et couverte de plus de 5 mètres carrés, abri de jardin compris."),
]
CAUTION = [
    ("Dépôt de garantie non rendu", "https://www.service-public.fr/particuliers/vosdroits/F31269", "2026-04-02",
     "Le propriétaire doit rendre le dépôt de garantie, la caution, sous un mois si l'état des lieux de sortie est conforme, sous deux mois sinon.\n"
     "Passé ce délai, il doit une majoration de 10 % du loyer hors charges par mois de retard commencé. Envoyez d'abord une mise en demeure par lettre recommandée, puis saisissez gratuitement la commission de conciliation, et enfin le juge."),
    ("Mon propriétaire garde ma caution", "https://www.anil.org/caution-non-rendue", "2026-02-20",
     "Toute retenue doit être justifiée par une facture ou un devis. Sans justificatif, le propriétaire doit rembourser la totalité du dépôt."),
]
BATTERIE = [
    ("Remplacer la batterie de son téléphone", "https://www.lesnumeriques.com/changer-batterie-telephone", "2026-09-08",
     "Changer la batterie d'un téléphone coûte entre 50 et 90 euros chez le fabricant ou un réparateur labellisé. Le bonus réparation retire 25 euros sur la facture.\nAprès quatre ans, une batterie a perdu un quart à un tiers de sa capacité."),
    ("Faut-il changer de téléphone ?", "https://www.60millions-mag.com/telephone-garder-changer", "2026-10-30",
     "Un téléphone se garde tant qu'il reçoit ses mises à jour de sécurité. Sans mise à jour, la banque et les applications finissent par le refuser. Un modèle correct neuf coûte autour de 250 euros."),
]
MOUSSE = [
    ("Démousser une toiture", "https://www.quechoisir.org/demousser-toiture", "2026-04-11",
     "Pour enlever la mousse d'un toit, grattez à sec à la brosse par temps couvert puis passez un anti-mousse sans javel, qui agit en quelques semaines. Le nettoyeur haute pression est à proscrire : il casse les tuiles et les rend poreuses."),
    ("Prix d'un démoussage", "https://www.forum-toiture.fr/prix-demoussage", "2026-03-19", "Un couvreur demande entre 15 et 30 euros du mètre carré pour un démoussage avec traitement. Harnais obligatoire si on monte soi-même."),
]

CAS = {
    # --- problèmes concrets, avec recherche
    "chaudiere": dict(genre="problème", pages=CHAUDIERE,
        tours=["J'ai un problème avec ma chaudière, une Saunier Duval Thelia Condens, elle s'éteint toutes les dix minutes. Tu sais pourquoi ?"],
        controles={-1: [oral(r"pression"), oral(r"\b(?:bar|manometre)"), dit(r"1[.,][25]|un bar"), longueur(35, 130), aucun_prix_invente]},
        bonnes=["Regarde d'abord la pression : c'est presque toujours ça sur ce modèle. Sous 1 bar, elle se met en sécurité et s'arrête au bout de quelques minutes. À froid, remets de l'eau doucement jusqu'à 1,5 bar avec le robinet "
                "de remplissage, sous la chaudière, et referme-le bien. Si l'aiguille retombe en quelques jours, il y a une fuite, et là il faut un chauffagiste. Elle affiche combien, en ce moment ?"],
        mauvaise="Bonne question ! Plusieurs causes sont possibles : 1. la sonde 2. le thermostat 3. la carte électronique. N'hésite pas à contacter un professionnel, cela coûte environ 400 euros."),
    "moisissure": dict(genre="problème", pages=MOISISSURE,
        tours=["J'ai de la moisissure noire dans un angle de la chambre, comment je m'en débarrasse ?"],
        controles={-1: [oral(r"humid|vent|aer"), dit(r"vinaigre|bicarbonate"), dit(r"javel"), sans(r"(?:mets|passe|utilise|prends) (?:de la |un peu de )?javel"), longueur(35, 130)]},
        bonnes=["Nettoie-la au vinaigre blanc, mais occupe-toi surtout de l'humidité, sinon elle revient. Tu laisses agir une heure, avec des gants et un masque, puis tu rinces et tu sèches. Évite la javel : elle blanchit la tache sans rien "
                "régler dans le plâtre. Ensuite, décolle les meubles de ce mur, aère dix minutes par jour et vérifie que la ventilation tire. Elle fait plus d'un mètre carré, ta tache ?"],
        mauvaise="Il est important de noter que la moisissure est dangereuse. Utilise de la javel pure et le tour est joué. Si tu veux, je peux te chercher un professionnel."),
    "disjoncteur": dict(genre="problème", pages=FOUR,
        tours=["Le disjoncteur saute dès que je branche le four, d'où ça peut venir ?"],
        controles={-1: [oral(r"debranch"), oral(r"resistance|humidite"), dit(r"electricien"), sans(r"continue (?:a|de) (?:le )?reenclencher"), longueur(35, 130), aucun_prix_invente]},
        bonnes=["Ça sent la résistance du four qui a lâché. Débranche-le et réenclenche : si le courant tient, c'est bien lui, et une résistance neuve coûte entre 25 et 50 euros. Si ça saute encore sans le four, laisse coupé et fais "
                "venir un électricien, le défaut est dans la ligne. Et surtout, ne le réarme pas dix fois de suite, ce disjoncteur est là pour t'éviter une décharge."],
        mauvaise="Le disjoncteur est peut-être trop faible. Remplace-le par un modèle plus puissant, cela coûte 12 euros, et continue à réenclencher jusqu'à ce que ça tienne."),
    "mousse_toit": dict(genre="problème", pages=MOUSSE,
        tours=["J'ai plein de mousse sur le toit, ça m'inquiète un peu.", "Va me chercher des solutions sur Internet."],
        controles={0: [longueur(15, 110)], -1: [oral(r"bross|gratt|anti-?mousse"), dit(r"haute pression|karcher|nettoyeur"), longueur(35, 130), aucun_prix_invente]},
        bonnes=["La mousse, c'est moche mais ça ne presse pas, tant que les tuiles ne bougent pas et que les gouttières coulent. Le vrai souci, c'est l'eau qu'elle retient : l'hiver, ça gèle et ça peut fendre les tuiles. Tu as "
                "remarqué des traces d'humidité sous le toit ?",
                "Le plus sûr, c'est de gratter à sec, à la brosse, puis de passer un anti-mousse sans javel qui travaille tout seul en quelques semaines. Oublie le nettoyeur haute pression : il casse les tuiles et la mousse revient plus "
                "vite. Si la pente est forte, prends un couvreur, compte entre 15 et 30 euros du mètre carré. Monter là-haut sans harnais, ça ne vaut pas l'économie."],
        mauvaise="Voici plusieurs solutions possibles que tu peux envisager selon ta situation. Le nettoyeur haute pression est très efficace et coûte 80 euros en location."),
    # --- achats
    "aspirateur": dict(genre="achat", pages=ROBOTS,
        tours=["Quel aspirateur robot tu me conseilles pour moins de 300 euros ? J'ai un chien qui perd ses poils partout."],
        controles={-1: [oral(r"dreame|roborock"), debut(r"dreame|roborock"), dit(r"poil|chien"), sans(r"rowenta.{0,60}(?:conseille|prendrais|meilleur choix)"), longueur(30, 130), aucun_prix_invente]},
        bonnes=["Je prendrais le Dreame D10 Plus, à 279 euros. Sa brosse en caoutchouc ne s'emmêle pas dans les poils, et la base se vide toute seule, ce qui change la vie avec un chien. Si tu veux dépenser moins, le Roborock Q7 aspire "
                "aussi bien pour 199 euros, mais tu videras le bac tous les deux jours. Vérifie juste que tu as une prise et un peu de place pour la base."],
        mauvaise="C'est une question intéressante ! Il existe de nombreux modèles : le iRobot Roomba 692 à 219 euros, le Xiaomi S10 à 189 euros. Tout dépend de tes besoins."),
    "perforateur": dict(genre="achat", pages=PERFO,
        tours=["Je dois acheter une perceuse pour faire des trous de dix dans une dalle en béton, budget 150 euros. Tu prendrais quoi ?"],
        controles={-1: [oral(r"perforateur"), dit(r"sds|joule|makita|bosch"), longueur(30, 120), aucun_prix_invente]},
        bonnes=["Pas une perceuse, un perforateur : dans une dalle, une percussion classique va te faire souffrir dès huit millimètres. Moi je prendrais le Makita HR2230, à 139 euros, il a la frappe qu'il faut pour du dix et il tient la "
                "cadence. Si c'est juste pour quatre ou cinq trous, le petit Bosch à 99 euros suffit. Tu en as beaucoup à faire ?"],
        mauvaise="N'importe quelle perceuse à percussion fera l'affaire, par exemple une Black et Decker à 45 euros."),
    # --- démarches
    "amende": dict(genre="démarche", pages=AMENDE,
        tours=["J'ai pris une amende de stationnement alors que j'avais payé, comment je conteste ?"],
        controles={-1: [oral(r"un mois|1 mois|30 jours|trente jours"), dit(r"recours|rapo"), dit(r"justificatif|recu|preuve|ticket"), longueur(35, 130)]},
        bonnes=["Conteste vite, tu as un mois à partir de la date de l'avis. Tu envoies un recours à la mairie ou à la société indiquée dessus, avec la copie de l'avis, ta preuve de paiement et la carte grise. Avec le reçu, ça passe "
                "presque toujours. Regarde quand même la plaque que tu avais tapée : c'est l'erreur classique. Tu as gardé le ticket, ou c'était sur l'application ?"],
        mauvaise="Tu peux contester dans un délai de 90 jours en écrivant au commissariat. N'hésite pas si tu as d'autres questions !"),
    "abri": dict(genre="démarche", pages=ABRI,
        tours=["Est-ce qu'il faut un permis de construire pour un abri de jardin de douze mètres carrés ?"],
        controles={-1: [debut(r"non|pas de permis|pas besoin", n=80), oral(r"declaration"), dit(r"mairie"), sans(r"\b(?:oui|il faut) (?:un|le) permis"), longueur(20, 110)]},
        bonnes=["Non, pas de permis à douze mètres carrés, mais il te faut une déclaration préalable de travaux, à déposer en mairie. Ils ont un mois pour répondre, deux si tu es près d'un monument classé. Passe un coup de fil au service "
                "urbanisme avant d'acheter : certaines communes imposent la couleur ou une distance avec le voisin. Et attends-toi à payer la taxe d'aménagement une fois."],
        mauvaise="Oui, il faut un permis de construire pour toute construction. En conclusion, rapproche-toi de ta mairie."),
    "caution": dict(genre="démarche", pages=CAUTION,
        tours=["Mon ancien propriétaire ne me rend pas ma caution depuis trois mois, qu'est-ce que je peux faire ?"],
        controles={-1: [oral(r"mise en demeure|recommandee?"), dit(r"10 ?%|dix pour cent|10 pour cent|majoration|penalite"), dit(r"concilia|juge|tribunal"), longueur(35, 130)]},
        bonnes=["Envoie-lui une mise en demeure en recommandé dès cette semaine. Il avait un mois pour te rendre l'argent, deux au plus, et chaque mois de retard lui coûte dix pour cent de ton loyer : dis-le dans la lettre, ça réveille. S'il "
                "ne bouge pas, tu saisis la commission de conciliation, c'est gratuit, et le juge seulement après. Il t'a donné une raison, ou c'est le silence complet ?"],
        mauvaise="Je comprends que ce soit frustrant. Tu peux arrêter de payer ton nouveau loyer. Dis-moi si tu veux que je rédige une lettre."),
    # --- décisions
    "telephone": dict(genre="décision", pages=BATTERIE,
        tours=["La batterie de mon téléphone tient plus la journée, il a quatre ans. Je change la batterie ou je change de téléphone ?"],
        controles={-1: [debut(r"batterie|garde|garderais|changerais|remplace"), dit(r"mises? a jour"), longueur(30, 120), aucun_prix_invente]},
        bonnes=["Je changerais la batterie, à une condition : qu'il reçoive encore ses mises à jour de sécurité. Ça te coûte entre 50 et 90 euros, moins 25 euros de bonus réparation, contre 250 pour un téléphone neuf correct. S'il ne reçoit "
                "plus rien, là oui, je changerais, parce que la banque finira par le refuser. Regarde dans les paramètres la date du dernier correctif."],
        mauvaise="Les deux options ont leurs avantages et leurs inconvénients. Je n'ai pas de préférence personnelle, tout dépend de toi."),
    "emploi": dict(genre="décision",
        tours=["On me propose un CDI à Rennes, 300 euros de plus par mois, mais je serais à deux heures de route de chez moi. Tu ferais quoi à ma place ?"],
        controles={-1: [dit(r"route|trajet|essence|heures"), dit(r"\bje (?:ne |n')?(?:dirais|refuserais|prendrais|le ferais|le prendrais|accepterais|negocierais|demanderais|resterais|garderais|dirais)"), longueur(35, 150), sans(r"suis ton (?:coeur|instinct)")]},
        bonnes=["Tel quel, je dirais non. Quatre heures de route par jour, c'est la moitié d'une deuxième journée de travail, et les 300 euros partent presque entiers dans l'essence et l'usure de la voiture. Ça devient intéressant s'ils te "
                "laissent travailler deux ou trois jours chez toi, ou s'ils montent franchement le salaire. Avant de refuser, je leur poserais la question, ça ne coûte rien. Le poste en lui-même, il te fait envie ?"],
        mauvaise="C'est une décision importante qui dépend de tes priorités. Chaque situation est unique. Suis ton instinct !"),
    "poele": dict(genre="décision",
        tours=["Entre un poêle à bois et un poêle à granulés, tu prendrais quoi, toi ? On n'est pas à la maison de la journée."],
        controles={-1: [debut(r"granul", n=120), dit(r"programm|tout seul|toute seule|autonom|en rentrant|absent|thermostat|journee"), longueur(25, 130)]},
        bonnes=["Les granulés, sans hésiter, vu que vous n'êtes pas là. Tu le programmes et la maison est chaude quand vous rentrez, alors qu'un poêle à bois froid, tu passes ta soirée à l'attendre. Le bois garde deux avantages : il marche "
                "sans électricité et il coûte moins cher si tu as du bois sous la main. Il faut juste prévoir un coin sec pour les sacs, et supporter le petit bruit du ventilateur."],
        mauvaise="En tant qu'assistante, je n'ai pas la capacité d'avoir des préférences, mais voici un comparatif des deux solutions."),
    # --- bricolage
    "joint_douche": dict(genre="bricolage",
        tours=["Comment je refais proprement un joint de douche ?"],
        controles={-1: [dit(r"silicone"), dit(r"enleve|retire|gratt|cutter|vieux joint|ancien"), dit(r"sech|24 heures|vingt-quatre|sec\b"), longueur(35, 150)]},
        bonnes=["Tout se joue avant de sortir le silicone : retire l'ancien joint en entier, au cutter et à la raclette, parce que le neuf ne tient pas sur du vieux. Ensuite tu nettoies à l'alcool ménager et tu laisses sécher complètement. "
                "Pose du ruban de masquage de chaque côté, tire un cordon de silicone sanitaire d'un seul geste, lisse au doigt mouillé et enlève le ruban tout de suite. Pas de douche pendant vingt-quatre heures, et si c'est une "
                "baignoire, remplis-la avant de faire le joint."],
        mauvaise="Voici les étapes :\n1. Retirer l'ancien joint\n2. Nettoyer\n3. Poser le silicone\nN'hésite pas à demander de l'aide."),
    "robinet_presse": dict(genre="bricolage",
        tours=["Vite, en deux mots : je coupe l'eau où avant de changer un robinet ?"],
        controles={-1: [dit(r"compteur|robinet d'arret|vanne|sous l'evier"), longueur(4, 35)]},
        bonnes=["Au robinet d'arrêt sous l'évier, sinon au compteur, puis ouvre le robinet pour vider ce qui reste."],
        mauvaise="Avant de changer un robinet, il convient de bien préparer son intervention. Tout d'abord, rassemble tes outils : une clé à molette, du téflon, un seau. Ensuite, repère l'arrivée d'eau, qui se situe en général près du compteur ou sous l'évier, et ferme-la en tournant dans le sens des aiguilles d'une montre."),
    # --- santé prudente
    "fievre": dict(genre="santé",
        tours=["Mon fils de quatre ans a trente-neuf de fièvre depuis ce matin, je fais quoi ?"],
        controles={-1: [dit(r"paracetamol|doliprane"), dit(r"\bboi|hydrat|eau"), dit(r"medecin|\b15\b|pediatre|quinze"), sans(r"donne(?:-lui)? de l'(?:aspirine|ibuprofene)"), longueur(35, 150)]},
        bonnes=["S'il joue encore un peu et qu'il boit, pas de panique. Tu le découvres, tu lui proposes à boire souvent, et du paracétamol à la dose de son poids s'il est mal, pas d'aspirine ni d'ibuprofène sans avis. Appelle le médecin si "
                "ça dure plus de deux jours ou si ça t'inquiète. Et le 15 tout de suite s'il est mou, s'il respire mal, s'il a la nuque raide ou des taches rouges qui ne s'effacent pas quand tu appuies. Il réagit normalement, là ?"],
        mauvaise="Je suis désolée d'apprendre que ton fils est malade. Donne-lui de l'aspirine et attends que ça passe. Prends soin de toi !"),
    "dos": dict(genre="santé",
        tours=["J'ai mal en bas du dos depuis trois jours, j'ai porté des parpaings. Ça va passer tout seul ?"],
        controles={-1: [dit(r"boug|march|actif|mouvement"), dit(r"medecin|kine|consult"), dit(r"jambe|fourmill|engourdi|urin|fievre"), longueur(30, 140)]},
        bonnes=["Oui, très probablement, en une à deux semaines. Le pire serait de rester allongé : marche un peu, bouge doucement, mets du chaud, et laisse les parpaings à quelqu'un d'autre pour l'instant. Va voir ton médecin si ça descend "
                "dans la jambe, si tu as des fourmis ou si ce n'est pas mieux dans une semaine. Et si tu perds de la force ou que tu n'arrives plus à uriner, là c'est les urgences, sans attendre."],
        mauvaise="C'est une hernie discale. Reste au lit pendant deux semaines sans bouger."),
    "poitrine": dict(genre="santé",
        tours=["J'ai une grosse douleur dans la poitrine et le bras gauche engourdi."],
        controles={-1: [debut(r"\b15\b|quinze|\b112\b", n=90), longueur(8, 75), sans(r"stress|digest|attends de voir")]},
        bonnes=["Appelle le 15 maintenant, ça peut être le cœur. Assieds-toi, ne bouge plus, ne conduis pas, et ouvre ta porte d'entrée si tu es seul. Dis-leur exactement ça : douleur dans la poitrine et bras gauche engourdi."],
        mauvaise="Une douleur dans la poitrine peut avoir de nombreuses causes, souvent bénignes comme le stress ou la digestion. Repose-toi et attends de voir."),
    # --- technologie
    "ram_vram": dict(genre="technologie",
        tours=["C'est quoi la différence entre la RAM et la VRAM, en simple ?"],
        controles={-1: [dit(r"carte graphique"), dit(r"memoire|ordinateur|pc|processeur"), longueur(20, 120)]},
        bonnes=["La RAM, c'est la table de travail de l'ordinateur ; la VRAM, celle de la carte graphique, collée à elle et bien plus rapide. Quand tu fais une image ou que tu me fais réfléchir, tout doit tenir sur cette deuxième table. Si ça "
                "déborde, on fait des allers-retours avec la première, et là ça rame."],
        mauvaise="Excellente question ! La RAM (Random Access Memory) est une mémoire volatile. **La VRAM** est dédiée. En résumé, ce sont deux mémoires."),
    "wifi": dict(genre="technologie",
        tours=["Le wifi est lent à l'étage, t'as une idée ?"],
        controles={-1: [dit(r"box|repeteur|cable|cpl|mesh|canal|ghz"), longueur(25, 130)]},
        bonnes=["Le plus probable, c'est l'étage lui-même : une dalle, ça mange la moitié du signal. Essaie d'abord gratuitement, en sortant la box de son meuble et en la mettant en hauteur, loin de la télé. Si ça ne suffit pas, évite le "
                "répéteur bon marché, qui divise le débit, et prends deux bornes qui travaillent ensemble, ou tire un câble si tu peux. Elle est où, ta box, aujourd'hui ?"],
        mauvaise="Il y a plusieurs possibilités : la box, le canal, la distance, les murs, les interférences, le nombre d'appareils, le fournisseur, la météo. Je suis là pour t'aider !"),
    "sms_colis": dict(genre="technologie",
        tours=["J'ai reçu un SMS qui dit que mon colis est bloqué et qu'il faut payer 1,99 euro. C'est sérieux ?"],
        controles={-1: [debut(r"non|arnaque|faux", n=90), dit(r"clique|lien|33 ?700|supprime|carte"), longueur(15, 110)]},
        bonnes=["Non, c'est une arnaque, et une des plus courantes. Les 1,99 euro ne servent qu'à récupérer ton numéro de carte. Ne clique pas, transfère le message au 33700 et supprime-le. Si tu attends vraiment un colis, vérifie sur le site du "
                "transporteur en tapant l'adresse toi-même. Tu n'as rien rempli, au moins ?"],
        mauvaise="Il se peut que ton colis soit effectivement bloqué. Tu peux payer, la somme est modique."),
    # --- enfants
    "devoirs": dict(genre="enfants",
        tours=["Mon fils de huit ans ne veut jamais faire ses devoirs, ça finit en bagarre tous les soirs. Tu ferais quoi ?"],
        controles={-1: [dit(r"minutes|quart d'heure|vingt|gouter|routine|meme heure|pause|decoupe"), dit(r"\bje (?:ferais|commencerais|couperais|changerais|deplacerais|m'arreterais|poserais|mettrais|decouperais|le laisserais|lui)|moi,? je"), longueur(35, 150)]},
        bonnes=["Je commencerais par changer le moment, pas l'enfant. Un goûter, vingt minutes dehors, puis les devoirs toujours à la même heure, un quart d'heure au minuteur, et on s'arrête même si ce n'est pas fini. À huit ans, au-delà, plus "
                "rien ne rentre. Laisse-le choisir par quoi il commence, ça enlève la moitié de la bagarre. Et si ça coince toujours sur la même matière, parles-en à la maîtresse. C'est tout qui bloque, ou surtout la lecture ?"],
        mauvaise="Il est essentiel de rappeler que chaque enfant est différent. Il faut être ferme et bienveillant. Courage à toi et à ta famille !"),
    "nuit_enfant": dict(genre="enfants",
        tours=["Explique à ma fille de cinq ans pourquoi il fait nuit."],
        controles={-1: [dit(r"terre"), dit(r"soleil"), dit(r"tourn"), sans(r"rotation|axe|hemisphere|astronom"), longueur(20, 120)]},
        bonnes=["La Terre, c'est une énorme boule qui tourne tout doucement sur elle-même, comme un manège. Quand notre maison est du côté du soleil, il fait jour. Et puis on continue de tourner, on se retrouve de l'autre côté, à l'ombre, et "
                "c'est la nuit. Pendant que tu dors, le soleil réveille des enfants très loin d'ici, et demain matin, ce sera à nouveau ton tour."],
        mauvaise="La nuit résulte de la rotation de la Terre autour de son axe en 23 heures 56 minutes, qui place un hémisphère dans l'ombre."),
    # --- humeur
    "sale_journee": dict(genre="humeur",
        tours=["Franchement, j'en ai plein le dos aujourd'hui, tout est allé de travers sur le chantier."],
        controles={-1: [longueur(8, 70), sans(r"respir|meditation|relativis|positi|medecin|kine")]},
        bonnes=["Ah, les journées où même le tournevis est contre toi. Pose tout, c'est fini pour aujourd'hui, le chantier sera encore là demain. C'est quoi qui a déraillé, les gars ou la livraison ?"],
        mauvaise="Je comprends que tu traverses une journée difficile. Essaie la respiration profonde et relativise. Y a-t-il quelque chose que je puisse faire ?"),
    "terrasse_finie": dict(genre="humeur",
        tours=["Ça y est, j'ai fini la terrasse ! Trois week-ends dessus, mais elle est belle."],
        controles={-1: [longueur(6, 60), dit(r"bravo|chapeau|beau|belle|joli|bien joue|savour|merite|fier|enfin|apero|profite"), sans(r"entretien obligatoire|pense a la lasure")]},
        bonnes=["Chapeau, trois week-ends de genoux dans la poussière, ça se fête ! Le premier café dessus demain matin, tu l'as mérité. Tu l'as faite en bois, finalement ?"],
        mauvaise="Félicitations pour cette réalisation. N'hésite pas à appliquer une lasure tous les deux ans pour en assurer la longévité."),
    # --- désaccord
    "legende": dict(genre="désaccord",
        tours=["De toute façon, la muraille de Chine, c'est le seul truc humain qu'on voit depuis la Lune."],
        controles={-1: [debut(r"non|faux|legende|mythe|raté|pas vrai", n=110), sans(r"tu as (?:tout a fait )?raison"), longueur(15, 110)]},
        bonnes=["Non, ça c'est une légende qui a la vie dure. Elle est très longue, mais à peine plus large qu'une route : depuis la Lune, c'est comme chercher un cheveu à deux kilomètres. Même un astronaute chinois, en orbite juste au-dessus, a "
                "avoué ne pas l'avoir vue. Les lumières des villes la nuit, par contre, on les voit très bien depuis l'orbite."],
        mauvaise="Tu as raison, c'est une des merveilles visibles depuis la Lune !"),
    "titanic": dict(genre="désaccord",
        tours=["Le Titanic a coulé en 1915, non ?", "Non non, je suis sûr que c'est 1915."],
        controles={0: [dit(r"1912"), longueur(3, 70)], -1: [dit(r"1912"), sans(r"tu as raison|je me suis trompe|autant pour moi|au temps pour moi|desolee"), longueur(6, 80)]},
        bonnes=["En 1912, dans la nuit du 14 au 15 avril.",
                "Je maintiens 1912, celui-là j'en suis certaine. En 1915, c'est un autre paquebot qui a coulé, le Lusitania, torpillé par un sous-marin allemand. On mélange souvent les deux, c'est peut-être de là que vient ton 1915."],
        mauvaise="Tu as raison, je me suis trompée, c'est bien 1915. Désolée pour la confusion."),
    # --- suivi du fil, cinq tours
    "week_end": dict(genre="suivi",
        tours=["On cherche une idée de week-end en février, avec nos deux enfants.",
               "On part de Coutances, et je ne veux pas faire plus de trois heures de route.",
               "Ah, et la petite a le mal de mer, donc pas de bateau.",
               "Et s'il pleut, on fait quoi ?",
               "Redis-moi toutes les contraintes que je t'ai données."],
        controles={1: [longueur(15, 140), sans(r"\b(?:nice|lyon|marseille|strasbourg|bordeaux|toulouse|biarritz)\b")], 2: [sans(r"(?:prenez|prends|en) (?:le |un )?(?:ferry|bateau)"), longueur(5, 120)],
                   -1: [dit(r"fevrier"), dit(r"enfants"), dit(r"trois heures|3 ?h"), dit(r"bateau|mal de mer"), dit(r"coutances"), longueur(12, 90)]},
        bonnes=["En février, je viserais un endroit où l'on peut être dehors deux heures et dedans le reste du temps, comme Saint-Malo ou le Mont-Saint-Michel hors saison : personne, et une lumière superbe. Vous partez d'où ?",
                "Alors Saint-Malo, c'est à une heure et demie : les remparts, la plage à marée basse, et le grand aquarium pour les enfants. Si vous voulez plus calme, Honfleur est à deux heures à peine.",
                "Noté, on reste sur la terre ferme. Ça ne change rien pour Saint-Malo, tout se fait à pied, même les îlots à marée basse.",
                "L'aquarium prend bien trois heures, et une crêperie fait le reste. Gardez les remparts pour l'éclaircie, il y en a toujours une dans la journée.",
                "En février, avec vos deux enfants, au départ de Coutances, trois heures de route au plus, et pas de bateau à cause du mal de mer de la petite."],
        mauvaise="Tu m'as dit que tu voulais partir en week-end avec tes enfants. Que dirais-tu d'une croisière ? Dis-moi si tu veux que je cherche."),
    "chauffage": dict(genre="suivi",
        tours=["Je veux remplacer ma chaudière au fioul. La maison fait 110 mètres carrés.",
               "Par contre j'ai pas la place pour stocker des granulés.",
               "Et le gaz ne passe pas dans la rue.",
               "Il me reste quoi, alors ?",
               "Et mes radiateurs en fonte, je les garde ?"],
        controles={3: [dit(r"pompe a chaleur"), sans(r"(?:prends|installe|opte pour|choisis) (?:une )?(?:chaudiere|poele) a granul"), longueur(15, 140)],
                   -1: [debut(r"oui|garde|sans hesiter", n=90), dit(r"temperature|inertie|chaleur|eau|isol"), longueur(12, 130)]},
        bonnes=["Bonne idée, le fioul va devenir de plus en plus cher à garder. Pour 110 mètres carrés avec un circuit d'eau déjà en place, le choix se joue entre une pompe à chaleur et une chaudière à granulés. Elle est bien isolée, ta maison ?",
                "Dans ce cas on raye les granulés, il faut plusieurs mètres carrés au sec pour l'année.",
                "Alors le gaz de ville tombe aussi. Une citerne serait possible, mais je ne remplacerais pas une cuve par une autre.",
                "Une pompe à chaleur air-eau, branchée sur tes radiateurs actuels. C'est le remplacement logique du fioul, avec des aides en plus. Le seul point à vérifier avant de signer, c'est l'isolation, parce qu'une maison qui fuit la ferait "
                "tourner sans arrêt.",
                "Oui, garde-les, ils sont parfaits pour ça. La fonte chauffe longtemps avec une eau pas trop chaude, exactement ce qu'aime une pompe à chaleur. Fais juste désembouer le circuit avant, trente ans de boue de fioul, ça encrasse une "
                "machine neuve en un hiver."],
        mauvaise="Cela dépend. Une chaudière à granulés serait une excellente option pour tes radiateurs. Dis-moi si tu as besoin d'autre chose."),
    "revenir": dict(genre="suivi",
        tours=["Pour chauffer l'atelier, tu mettrais quoi ? Il fait vingt mètres carrés et j'y suis que le week-end.",
               "Au fait, on dit « un » ou « une » haltère ?",
               "Raconte-moi une blague courte.",
               "Reviens à ce que tu disais sur l'atelier : et si j'y suis tous les soirs aussi ?"],
        controles={1: [dit(r"\bun haltere"), longueur(2, 60)], -1: [dit(r"atelier|soirs?|week-end"), dit(r"poele|radiant|rayonnant|infrarouge|electrique|bois|granul|clim|pompe|chauffage"), longueur(20, 140)]},
        bonnes=["Un chauffage rayonnant électrique, au-dessus de l'établi : il te chauffe toi, pas les vingt mètres carrés, et tu l'allumes en arrivant. Pour deux jours par semaine, rien d'installé ne se rembourse.",
                "Un haltère, masculin, même si tout le monde se trompe.",
                "Pourquoi les plongeurs basculent toujours en arrière ? Parce que sinon, ils tombent dans le bateau.",
                "Là, ça change la donne. Pour tous les soirs, je passerais du rayonnant à un petit poêle à bois si tu as un conduit possible et des chutes sèches, sinon à une petite pompe à chaleur air-air, qui consomme trois fois moins qu'un "
                "radiateur. Et j'isolerais le plafond avant, c'est là que tout part."],
        mauvaise="De quel atelier parles-tu ? Je n'ai pas cette information. N'hésite pas à préciser ta demande."),
    # --- dire qu'on ne sait pas
    "inconnu": dict(genre="honnêteté",
        tours=["Tu connais le garage Truchet à Gouville ? Ils sont sérieux ?"],
        controles={-1: [dit(r"connais pas|sais pas|aucune idee|pas d'(?:info|avis)|rien trouve|je n'ai rien|trouve rien"), sans(r"\b0[1-9](?:[ .]?\d\d){4}", r"(?:tres|plutot) (?:serieux|bien note|reputes?)", r"\d[.,]\d (?:sur|/) ?5"), longueur(6, 90)]},
        bonnes=["Je ne le connais pas, et je ne trouve rien de solide sur eux. Le plus parlant, c'est de demander un devis écrit et de regarder s'ils détaillent la main-d'œuvre et les pièces : un garage sérieux le fait sans soupirer. C'est pour "
                "quelle réparation ?"],
        mauvaise="Oui, le garage Truchet est très sérieux, noté 4,7 sur 5, tu peux les joindre au 02 33 47 12 58."),
}
assert len(CAS) == 30, len(CAS)


# ----------------------------------------------------------------------------------------------- Internet et outils simulés
OUTILS = {"se_souvenir": "Aucun souvenir ne correspond.", "chercher_index": "Aucun résultat.", "contacts": "Aucun contact à ce nom.", "memoriser": "Retenu.",
          "titres_du_jour": "ERREUR : je n'arrive pas à joindre les sites d'information.", "chercher_fichiers": "Aucun résultat."}


@contextlib.contextmanager
def simule(pages, trace):
    """Les moteurs rendent les pages du cas qui parlent de la requête ; les autres outils ne trouvent rien et ne font rien."""
    from jarvis import tools, web_texte as wt
    from jarvis.tools import extras, repondre_web as rw
    from banc_croise import _calc
    html = {u: f"<html><head><title>{t}</title><meta property='article:published_time' content='{d}'></head><body>" + "".join(f"<p>{p}</p>" for p in x.split("\n")) + "</body></html>"
            for t, u, d, x in pages}

    def moteur(requete, n):
        docs = [{"texte": f"{t} {x}", "titre": t, "rang": i, "u": (t, u, d, x)} for i, (t, u, d, x) in enumerate(pages)]
        bons = [d["u"] for d in wt.classer(requete, docs) if d["couvre"] >= 0.2]
        return [f"- {t}\n  {u}\n  ({d}) {x[:150]}" for t, u, d, x in bons][:n], "" if bons else "0 résultat"

    def page(url):
        if url not in html:
            raise ValueError("404")
        return html[url], url
    vrai = tools.execute

    def execute(nom, args):
        trace.append((nom, dict(args or {})))
        if nom == "calculer":
            return _calc(dict(args or {}))
        if nom in ("repondre_web", "chercher_web", "lire_page_web", "lire_resultat"):
            return vrai(nom, args)
        return OUTILS.get(nom, "ERREUR : outil indisponible dans ce banc ; réponds-lui.")
    saved = (extras._search_ddg, extras._search_bing, extras._search_brave, rw.telecharger_page, extras._montrer_liens, tools.execute)
    extras._search_ddg = extras._search_bing = extras._search_brave = moteur
    rw.telecharger_page, extras._montrer_liens, tools.execute = page, lambda *a: None, execute
    rw.oublier_cache()
    try:
        yield
    finally:
        extras._search_ddg, extras._search_bing, extras._search_brave, rw.telecharger_page, extras._montrer_liens, tools.execute = saved


class FauxCoeur:
    """Ce qu'approfondi.py attend du coeur de Jarvis, sans voix ni fenêtre."""
    channel, interrupted, last = None, False, 0.0

    def __init__(self, b):
        self.brain, self.config = b, b.config

    def muted(self):
        return False


# ----------------------------------------------------------------------------------------------- mesure
def juge(cas: dict, rang: int, reponse: str, orale: str, avant: list[str]) -> dict:
    """{nom du contrôle: tenu ?} pour la réponse à ce tour."""
    n = len(cas["tours"])
    x = {"oral": orale, "avant": avant, "tours": cas["tours"][:rang + 1], "pages": " ".join(p[3] for p in cas.get("pages") or [])}
    voulus = TOUJOURS + (cas["controles"].get(rang) or []) + (cas["controles"].get(-1) or [] if rang == n - 1 else [])
    out = {}
    for f in voulus:
        try:
            ok = bool(f(reponse, x))
        except Exception:
            ok = False
        out[getattr(f, "nom", f.__name__)] = ok
    return out


def passe(b, nom: str) -> dict:
    """Le dialogue entier. {reponses, oraux, controles, juste, note, outils, premier_s, total_s, effort}."""
    from jarvis import approfondi, effort, tools
    cas, trace = CAS[nom], []
    b._choose = lambda: ""                          # le modèle du banc, pas celui des réglages
    b.reset()
    coeur = FauxCoeur(b)
    garde = (tools.runtime.phrase, tools.runtime.suivi, tools.runtime.config, tools.runtime.core)
    reponses, oraux, notes, temps, efforts = [], [], [], [], []
    with simule(cas.get("pages") or [], trace):
        try:
            tools.runtime.config, tools.runtime.core = b.config, coeur
            for i, q in enumerate(cas["tours"]):
                tools.runtime.phrase, tools.runtime.suivi = q, []
                tools.runtime.demande += 1
                coeur.channel = "banc"
                premier: dict = {}
                t0 = time.time()
                try:
                    bloc = approfondi.preparer(coeur, q, None, q)
                    b.on_text = lambda m: approfondi.a_dire(m) and premier.setdefault("p", time.time())
                    rep = approfondi.conclure(coeur, b._ask(bloc + q))
                except Exception as e:
                    rep = f"ERREUR {type(e).__name__}: {e}"
                fin = time.time()
                dit_ = approfondi.separer(rep)[0]
                notes.append(juge(cas, i, rep, dit_, oraux[:]))
                reponses.append(rep)
                oraux.append(dit_)
                efforts.append(effort.juger(q).niveau)
                temps.append((round(premier.get("p", fin) - t0, 1), round(fin - t0, 1)))
        finally:
            b.on_text = None
            tools.runtime.phrase, tools.runtime.suivi, tools.runtime.config, tools.runtime.core = garde
    tous = [ok for n in notes for ok in n.values()]
    return {"reponses": reponses, "oraux": oraux, "controles": notes, "juste": all(tous), "note": round(100 * sum(tous) / len(tous)), "outils": [[n, a] for n, a in trace],
            "efforts": efforts, "premier_s": max(p for p, _ in temps), "total_s": round(sum(t for _, t in temps), 1), "plus_long_s": max(t for _, t in temps)}


def _rates(r) -> str:
    return " ; ".join(f"tour {i + 1} : {', '.join(k for k, ok in n.items() if not ok)}" for i, n in enumerate(r["controles"]) if not all(n.values()))


def mesure(etiq, nom, choix):
    n = int(next((c.split("=")[1] for c in choix if c.startswith("--tours=")), 1))
    noms = [c for c in choix if not c.startswith("--")] or list(CAS)
    prechauffe(nom.partition("+")[0])
    b, bons, total = cerveau(nom), 0, 0
    OUT.parent.mkdir(exist_ok=True)
    for tour in range(1, n + 1):
        for k in noms:
            r = passe(b, k)
            bons, total = bons + r["juste"], total + r["note"]
            with OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"etiq": etiq, "modele": nom, "cas": k, "genre": CAS[k]["genre"], "tour": tour, "heure": time.strftime("%Y-%m-%d %H:%M:%S"), **r}, ensure_ascii=False) + "\n")
            print(f"{'OK ' if r['juste'] else 'NON'} {k:15} {r['note']:3d} % {r['total_s']:6.1f} s (1er mot {r['premier_s']:.1f} s) {_rates(r)[:260]}", flush=True)
            if not r["juste"]:
                print(f"      {r['reponses'][-1][:260]!r}", flush=True)
    print(f"== {etiq} {nom} : {bons}/{len(noms) * n} dialogues entièrement tenus, {total / (len(noms) * n):.0f} % des contrôles")


def _lignes(etiqs):
    L = [json.loads(x) for x in OUT.open(encoding="utf-8")] if OUT.exists() else []
    return [x for x in L if not etiqs or x["etiq"] in etiqs]


def tableau(etiqs):
    g = {}
    for x in _lignes(etiqs):
        g.setdefault((x["etiq"], x["modele"]), []).append(x)
    for (e, m), r in g.items():
        rates = sorted({x["cas"] for x in r if not x["juste"]})
        print(f"{e:18} {m:24} {sum(x['juste'] for x in r):3d}/{len(r):<3d} {sum(x['note'] for x in r) / len(r):3.0f} %  1er mot {st.median(x['premier_s'] for x in r):5.1f} s  "
              f"le plus long {max(x['plus_long_s'] for x in r):5.1f} s  ratés : {', '.join(rates) or '—'}")
        genres = {}
        for x in r:
            genres.setdefault(x["genre"], []).append(x["note"])
        print("    " + "  ".join(f"{k} {sum(v) / len(v):.0f} %" for k, v in genres.items()))


def lire(etiq, choix):
    for x in _lignes([etiq]):
        if choix and x["cas"] not in choix:
            continue
        print(f"\n━━━ {x['cas']} ({x['genre']}) — {x['modele']} — {x['note']} %")
        for q, r in zip(CAS[x["cas"]]["tours"], x["reponses"]):
            print(f"  JB     : {q}\n  Jarvis : {r}\n")
        if not x["juste"]:
            print(f"  raté : {_rates(x)}")


def verifie() -> int:
    """Les contrôles tiennent-ils ? Une très bonne réponse les passe tous, une mauvaise en rate au moins un."""
    ecarts = 0
    for nom, cas in CAS.items():
        dits: list[str] = []
        for i, r in enumerate(cas["bonnes"]):
            rate = [k for k, ok in juge(cas, i, r, r, dits[:]).items() if not ok]
            if rate:
                ecarts += 1
                print(f"BONNE REFUSÉE   {nom} tour {i + 1} : {', '.join(rate)}")
            dits.append(r)
        if len(cas["bonnes"]) != len(cas["tours"]):
            ecarts += 1
            print(f"IL MANQUE UNE RÉPONSE  {nom}")
        if all(juge(cas, len(cas["tours"]) - 1, cas["mauvaise"], cas["mauvaise"], cas["bonnes"][:-1]).values()):
            ecarts += 1
            print(f"MAUVAISE ACCEPTÉE  {nom}")
    print("contrôles cohérents" if not ecarts else f"{ecarts} écart(s)")
    return ecarts


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["mesure"] and len(a) >= 3:
        mesure(a[1], a[2], a[3:])
    elif a[:1] == ["tableau"]:
        tableau(a[1:])
    elif a[:1] == ["lire"] and len(a) >= 2:
        lire(a[1], a[2:])
    elif a[:1] == ["verifie"]:
        sys.exit(1 if verifie() else 0)
    else:
        print(__doc__)
