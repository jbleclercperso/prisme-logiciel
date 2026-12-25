"""Ordres directs : les phrases simples et connues sont exécutées sur place, sans appeler le cerveau.

« Monte le volume », « pause », « ouvre Chrome », « quelle heure est-il », « minuteur de 5 minutes »,
« retiens que… », « ajoute … à ma liste », « refais <procédure apprise> ». La phrase entière doit
correspondre à un modèle connu ; au moindre doute (phrase composée, logiciel inconnu, procédure à
paramètres, première personne à reformuler, erreur de l'outil), on renvoie None et le cerveau s'en occupe
comme avant. Le cerveau est mis au courant de ce qui a été fait sans lui, à sa demande suivante.

0.45 : le début de phrase est nettoyé (« euh, tu peux m'ouvrir… »), les ordres enchaînés sont exécutés d'affilée
(enchainer), et ce qui n'est pas direct est rendu au cerveau au lieu d'être perdu. Banc : tests/banc_routage.py.
"""
from __future__ import annotations

import os
import re
import threading
import time
import datetime as dt
import unicodedata
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- texte
_SPECIAL = {"’": "'", "‘": "'", "«": '"', "»": '"', "-": " ", "œ": "o", "æ": "a", "\u00a0": " "}


def fold(text: str) -> str:
    """Minuscules sans accents, caractère pour caractère (même longueur : les positions restent valables)."""
    out = []
    for c in text:
        c = _SPECIAL.get(c, c)
        base = unicodedata.normalize("NFKD", c).encode("ascii", "ignore").decode()[:1]
        out.append((base or c).lower())
    return "".join(out)


UNITS = {"zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
         "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15,
         "seize": 16, "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60,
         "cent": 100}
_WORD = "|".join(sorted(UNITS, key=len, reverse=True))
NUM = rf"(?:\d+|(?:{_WORD})(?:\s+(?:et\s+)?(?:{_WORD}))*)"


def key(text: str) -> str:
    """Nom comparable : sans accents, ponctuation ni tirets (« Bloc-notes » = « bloc notes »)."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", fold(text)).split())


def number(text: str) -> int | None:
    text = text.strip()
    if text.isdigit():
        return int(text)
    total = 0
    for w in text.split():
        if w == "et":
            continue
        v = UNITS.get(w)
        if v is None:
            return None
        if v == 100:
            total = max(total, 1) * 100
        elif v == 20 and total % 20 == 4:           # quatre-vingt(s)
            total = total - 4 + 80
        else:
            total += v
    return total


UNIT = r"(?:secondes?|sec|s|minutes?|min|mn|heures?|h)"
_ET = rf"et quart|et demie?|moins le quart|moins {NUM}"
HEURE = (rf"(?:(?:midi|minuit)(?: (?:{_ET}|{NUM}))?|(?:\d{{1,2}}|{NUM}) ?(?:h|heures?)(?: ?(?:\d{{2}}|{NUM}|{_ET}))?)")
HEURE_DITE = rf"{HEURE}(?: (?:du matin|du soir|de l'apres midi|pile|precises?))?"
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]
_J, _M = "|".join(JOURS), "|".join(fold(m) for m in MOIS)
_MOMENT = r"(?: (?:matin|midi|apres midi|soir))"
JOUR = (rf"(?:apres demain{_MOMENT}?|demain{_MOMENT}?|aujourd'hui|ce matin|ce midi|cet apres midi|ce soir|"
        rf"(?:le |ce )?(?:{_J})(?: prochain)?(?: (?:\d{{1,2}}|1er|premier)(?: (?:{_M}))?)?{_MOMENT}?|"
        rf"le (?:\d{{1,2}}|1er|premier) (?:{_M}))")
QUEL_JOUR = rf"(?:aujourd'hui|avant hier|hier|{JOUR})"
QUAND_METEO = (rf"(?: (?:de |d'|pour |du )?(?:aujourd'hui|en ce moment|maintenant|jour|apres demain|demain(?: matin| soir| apres midi)?|ce soir|cet apres midi|"
               rf"ce matin|cette semaine|la semaine|(?:ce |le )?week end(?: prochain)?|(?:ce |le )?(?:{_J})(?: prochain)?))")
MACHINE = r"(?:(?:le|mon) (?:pc|systeme|portable|windows)|l'ordinateur(?: portable)?|l'ordi|mon ordi(?:nateur)?|la machine|windows)"
DURATION = (rf"(?:une demi heure|un quart d'heure|trois quarts d'heure|"
            rf"{NUM}\s*{UNIT}(?:\s+(?:et\s+)?{NUM}(?:\s*{UNIT})?)?(?:\s+et\s+demie?)?)")


def seconds(text: str) -> int | None:
    text = " ".join(text.split())
    fixed = {"une demi heure": 1800, "un quart d'heure": 900, "trois quarts d'heure": 2700}
    if text in fixed:
        return fixed[text]
    m = re.fullmatch(rf"({NUM})\s*({UNIT})(?:\s+(?:et\s+)?({NUM})(?:\s*({UNIT}))?)?(\s+et\s+demie?)?", text)
    if not m:
        return None
    size = {"s": 1, "m": 60, "h": 3600}

    def unit(u):
        return size["h"] if u.startswith("h") else size["m"] if u.startswith("m") else size["s"]
    n1, u1 = number(m.group(1)), unit(m.group(2))
    if n1 is None:
        return None
    total = n1 * u1
    if m.group(3):
        n2 = number(m.group(3))
        if n2 is None:
            return None
        u2 = unit(m.group(4)) if m.group(4) else (60 if u1 == 3600 else 1 if u1 == 60 else None)
        if u2 is None or u2 >= u1:
            return None
        total += n2 * u2
    if m.group(5):
        total += u1 // 2
    return total


# --------------------------------------------------------------------------- sites connus (0.45)
# noms dits (collés, sans accents) | nom à dire | adresse | recherche ({} : la demande) ; « * » : le logiciel d'abord
_SITES = """
youtube,you tube|YouTube|https://www.youtube.com|youtube
google,internet,le web|Google|https://www.google.fr|google
googlemaps,maps,googlemap|Google Maps|https://www.google.com/maps|maps
amazon,amazone|Amazon|https://www.amazon.fr|amazon
wikipedia,wiki|Wikipédia|https://fr.wikipedia.org|wikipedia
gmail,messagerie|Gmail|https://mail.google.com|https://mail.google.com/mail/u/0/#search/{}
leboncoin,boncoin|Leboncoin|https://www.leboncoin.fr|https://www.leboncoin.fr/recherche?text={}
vinted|Vinted|https://www.vinted.fr|https://www.vinted.fr/catalog?search_text={}
ebay|eBay|https://www.ebay.fr|https://www.ebay.fr/sch/i.html?_nkw={}
cdiscount|Cdiscount|https://www.cdiscount.com|https://www.cdiscount.com/search/10/{}.html
fnac|la Fnac|https://www.fnac.com|https://www.fnac.com/SearchResult/ResultList.aspx?Search={}
darty|Darty|https://www.darty.com|https://www.darty.com/nav/recherche?text={}
ikea|IKEA|https://www.ikea.com/fr/fr/|https://www.ikea.com/fr/fr/search/?q={}
leroymerlin|Leroy Merlin|https://www.leroymerlin.fr|https://www.leroymerlin.fr/search?q={}
castorama|Castorama|https://www.castorama.fr|https://www.castorama.fr/search?term={}
decathlon|Decathlon|https://www.decathlon.fr|https://www.decathlon.fr/search?Ntt={}
aliexpress|AliExpress|https://fr.aliexpress.com|
facebook|Facebook|https://www.facebook.com|https://www.facebook.com/search/top?q={}
messenger|Messenger|https://www.messenger.com|
instagram,insta|Instagram|https://www.instagram.com|
tiktok|TikTok|https://www.tiktok.com|https://www.tiktok.com/search?q={}
twitter,x|X|https://x.com|https://x.com/search?q={}
linkedin|LinkedIn|https://www.linkedin.com|
reddit|Reddit|https://www.reddit.com|https://www.reddit.com/search/?q={}
pinterest|Pinterest|https://www.pinterest.fr|https://www.pinterest.fr/search/pins/?q={}
whatsapp*|WhatsApp|https://web.whatsapp.com|
netflix*|Netflix|https://www.netflix.com|https://www.netflix.com/search?q={}
primevideo*|Prime Video|https://www.primevideo.com|
disneyplus,disney+,disney*|Disney+|https://www.disneyplus.com|
twitch*|Twitch|https://www.twitch.tv|https://www.twitch.tv/search?term={}
spotify*|Spotify|https://open.spotify.com|https://open.spotify.com/search/{}
deezer*|Deezer|https://www.deezer.com|https://www.deezer.com/search/{}
arte|Arte|https://www.arte.tv/fr/|
francetv,francetelevisions|France TV|https://www.france.tv|
allocine|AlloCiné|https://www.allocine.fr|https://www.allocine.fr/rechercher/?q={}
marmiton|Marmiton|https://www.marmiton.org|https://www.marmiton.org/recettes/recherche.aspx?aqt={}
chatgpt*|ChatGPT|https://chatgpt.com|
github|GitHub|https://github.com|https://github.com/search?q={}
huggingface|Hugging Face|https://huggingface.co|https://huggingface.co/models?search={}
civitai|Civitai|https://civitai.com|
googledrive,drive|Google Drive|https://drive.google.com|
googleagenda,googlecalendar|Google Agenda|https://calendar.google.com|
googlephotos|Google Photos|https://photos.google.com|
googletraduction,googletranslate|Google Traduction|https://translate.google.com/?hl=fr|https://translate.google.com/?hl=fr&sl=auto&tl=fr&text={}
paypal|PayPal|https://www.paypal.com/fr|
doctolib|Doctolib|https://www.doctolib.fr|
ameli,securitesociale,assurancemaladie|Ameli|https://www.ameli.fr|
impots,impotsgouv,impot|les impôts|https://www.impots.gouv.fr|
caf|la CAF|https://www.caf.fr|
francetravail,poleemploi|France Travail|https://www.francetravail.fr|
laposte|La Poste|https://www.laposte.fr|
sncf,sncfconnect|SNCF Connect|https://www.sncf-connect.com|
blablacar|BlaBlaCar|https://www.blablacar.fr|
booking|Booking|https://www.booking.com|https://www.booking.com/searchresults.fr.html?ss={}
airbnb|Airbnb|https://www.airbnb.fr|
meteofrance|Météo-France|https://meteofrance.com|
marinetraffic|MarineTraffic|https://www.marinetraffic.com|
pagesjaunes|Pages Jaunes|https://www.pagesjaunes.fr|
lemonde|Le Monde|https://www.lemonde.fr|
lefigaro|Le Figaro|https://www.lefigaro.fr|
ouestfrance|Ouest-France|https://www.ouest-france.fr|
franceinfo|France Info|https://www.francetvinfo.fr|
lequipe|L'Équipe|https://www.lequipe.fr|
"""
SITES = {n.rstrip("*").replace(" ", ""): (label, url, cherche, noms.endswith("*"))
         for noms, label, url, cherche in (x.split("|") for x in _SITES.strip().splitlines()) for n in noms.split(",")}
SITES_DITS = "google maps|le bon coin|leroy merlin|you ?tube|" + "|".join(sorted(SITES, key=len, reverse=True)).replace("+", r"\+")
NAVIGATEUR = ("google", "youtube", "maps", "amazon", "wikipedia")      # recherches connues de l'outil recherche_navigateur


# --------------------------------------------------------------------------- modèles de phrases
VERBS = {"mets": "mettre", "monte": "monter", "baisse": "baisser", "augmente": "augmenter", "diminue": "diminuer",
         "coupe": "couper", "remets": "remettre", "regle": "regler", "ouvre": "ouvrir", "lance": "lancer",
         "demarre": "demarrer", "fais": "faire", "refais": "refaire", "relance": "relancer", "reprends": "reprendre",
         "passe": "passer", "programme": "programmer", "ajoute": "ajouter", "retiens": "retenir", "note": "noter",
         "previens": "prevenir", "rappelle": "rappeler", "execute": "executer", "arrete": "arreter",
         "retablis": "retablir", "libere": "liberer", "vide": "vider", "decharge": "decharger",
         "redemarre": "redemarrer", "reduis": "reduire", "fixe": "fixer", "donne": "donner", "dis": "dire",
         "ferme": "fermer", "quitte": "quitter", "verrouille": "verrouiller", "cherche": "chercher",
         "recherche": "rechercher", "montre": "montrer", "affiche": "afficher", "lis": "lire", "prends": "prendre",
         "eteins": "eteindre", "annule": "annuler", "supprime": "supprimer", "enleve": "enlever", "reveille": "reveiller",
         "repete": "repeter", "trouve": "trouver", "envoie": "envoyer", "va": "aller", "regarde": "regarder",
         "installe": "installer", "telecharge": "telecharger", "pousse": "pousser", "verifie": "verifier",
         "consulte": "consulter", "rallume": "rallumer", "accelere": "accelerer", "cree": "creer", "ecris": "ecrire",
         "redige": "rediger", "raconte": "raconter", "explique": "expliquer", "resume": "resumer", "traduis": "traduire",
         "imprime": "imprimer", "clique": "cliquer", "copie": "copier", "colle": "coller", "tape": "taper", "joue": "jouer",
         "range": "ranger", "trie": "trier", "deplace": "deplacer", "renomme": "renommer", "enregistre": "enregistrer",
         "sauvegarde": "sauvegarder", "reponds": "repondre", "appelle": "appeler", "reserve": "reserver",
         "commande": "commander", "calcule": "calculer", "compare": "comparer", "corrige": "corriger", "agrandis": "agrandir",
         "descends": "descendre", "remonte": "remonter", "developpe": "developper", "genere": "generer", "code": "coder",
         "construis": "construire", "fabrique": "fabriquer", "prepare": "preparer", "selectionne": "selectionner",
         "bascule": "basculer", "repasse": "repasser", "utilise": "utiliser", "reviens": "revenir", "reste": "rester",
         "change": "changer", "active": "activer", "desactive": "desactiver", "continue": "continuer", "liste": "lister",
         "rouvre": "rouvrir"}
# formes parlées ramenées à l'ordre : « ouvrir », « tu ouvres », « que tu mettes », « ouvrez »
FORMES = {f: imp for imp, inf in VERBS.items() for f in
          ([inf] + ([inf[:-2] + "es", inf[:-2] + "ez"] if inf.endswith("er") and imp != "va" else []))}
FORMES.update({f: imp for imp, formes in {
    "ouvre": "ouvres ouvrez", "mets": "mettes mettez met", "remets": "remettes remettez remet", "fais": "fasses faites fait",
    "refais": "refasses refaites", "lis": "lises lisez", "prends": "prennes prenez", "reprends": "reprennes reprenez",
    "va": "vas ailles", "dis": "dises dites", "eteins": "eteignes eteignez", "retablis": "retablisses retablissez",
    "reduis": "reduises reduisez", "ecris": "ecrives ecrivez", "reponds": "repondes repondez", "previens": "previennes prevenez",
    "retiens": "retiennes retenez", "traduis": "traduises traduisez", "appelle": "appelles", "rappelle": "rappelles",
    "construis": "construises", "agrandis": "agrandisses", "descends": "descendes descendez", "reviens": "reviennes revenez",
}.items() for f in formes.split()})
FORMES["rester"] = "reste"


def v(*names: str) -> str:
    return "(?:" + "|".join(f"{n}|{VERBS.get(n, n)}" for n in names) + r")\b"       # \b : « fermer » n'est pas « ferme » + « r »


PRE = r"(?:(?:est ce que )?(?:tu peux|tu pourrais|peux tu|pourrais tu|tu veux bien|vas y|allez|stp|s'il te plait)(?:,? me\s+| m'\s*|\s+))?"
SUF = r"(?:\s*,?\s*(?:s'il te plait|s'il vous plait|stp|svp|merci|jarvis|please))*"


def full(core: str) -> re.Pattern:
    return re.compile(rf"^\W*(?:(?:dis |hey |ok )?jarvis\W*)?{PRE}(?:{core}){SUF}[\s.!?]*$")


LOUDER = r"(?: encore)?(?: un peu plus| un peu| un petit peu| un cran)?"
RULES = [
    ("voix_fort", full(rf"parle{LOUDER} plus fort|{v('monte', 'augmente')}{LOUDER} ta voix")),
    ("voix_bas", full(rf"parle{LOUDER} (?:moins fort|plus doucement)|{v('baisse', 'diminue')}{LOUDER} ta voix")),
    ("voix_vite", full(rf"parle{LOUDER} plus vite|accelere(?: un peu)?(?: ta voix| le debit)?")),
    ("sortie_pc", full(r"(?:parle|parles|reponds)(?: moi)? (?:sur|dans|par) (?:les |le )?(?:haut parleurs?|enceintes?|pc|ordi|ordinateur|casque)|"
                       r"(?:je ne t'entends|je t'entends|j'entends|on t'entend|on ne t'entend) (?:pas|plus|rien|que dalle)(?: du tout)?|"
                       r"(?:mets|remets|passe|repasse)(?: le son| ta voix)? sur (?:les )?(?:haut parleurs?|enceintes?|pc|ordi)")),
    ("sortie_tv", full(r"(?:parle|parles|reponds)(?: moi)? (?:sur|dans|par) (?:la )?(?:tele|television|tv)|"
                       r"(?:mets|passe)(?: le son| ta voix)? sur (?:la )?(?:tele|television|tv)")),
    ("voix_lent", full(rf"parle{LOUDER} (?:moins vite|plus lentement)|ralentis(?: un peu)?(?: ta voix| le debit)?")),
    # style des réponses (0.38) : développées comme une conversation, ou brèves
    ("style_long", full(r"(?:reponds|parle)(?: moi)? (?:plus longuement|plus long|plus en detail|normalement|comme une personne)|"
                        r"(?:developpe|detaille)(?: un peu)?(?: plus)? tes reponses|(?:fais|donne)(?: moi)? des reponses "
                        r"(?:plus )?(?:longues|developpees|detaillees|completes)|sois (?:plus )?(?:bavarde?|loquace|causante?)|"
                        r"(?:tes reponses sont|tu reponds) trop (?:courtes?|court|bref|brievement)|"
                        r"(?:arrete|cesse) (?:de repondre en|les reponses de) (?:trois|quatre|quelques|deux) mots|"
                        r"(?:mode|reponses?) (?:bavarde?|developpees?|longues?|discussion)")),
    ("style_bref", full(r"sois (?:plus )?(?:bref|breve|courte?|concise?)|(?:reponds|parle)(?: moi)? (?:plus court|plus brievement|"
                        r"brievement|en bref|moins longuement)|fais (?:plus )?court|(?:fais|donne)(?: moi)? des reponses "
                        r"(?:plus )?(?:courtes|breves)|(?:tes reponses sont|tu reponds|tu parles) trop (?:longues?|long|longuement)|"
                        r"(?:mode|reponses?) (?:bref|breves?|courtes?|concis)")),
    # voix coupée / remise (0.41) : elle écoute toujours, mais répond seulement par écrit, en grand
    ("muet_oui", full(rf"(?:{v('passe', 'mets')} (?:toi )?(?:en |au )?)?(?:(?:mode )?(?:muet|muette)|mode (?:silencieux|silencieuse|silence|ecrit|texte))|"
                      rf"{v('coupe', 'arrete', 'enleve')} (?:ta|la) voix|(?:reponds|ecris)(?: moi)? (?:seulement |juste |uniquement )?"
                      r"(?:par ecrit|a l'ecrit|en silence|sans parler)|ne parle plus|arrete de parler|"
                      r"tais toi et (?:ecris|reponds par ecrit)|sans la voix|sans le son")),
    ("muet_non", full(rf"reparle(?: moi)?|{v('remets', 'retablis', 'rallume', 'rends')}(?: moi)? (?:ta|la) voix|"
                      r"parle(?: moi)?(?: de nouveau| a nouveau| encore)?|tu peux (?:re)?parler|(?:mode )?(?:voix|vocal|parole)|"
                      r"reponds(?: moi)? (?:a voix haute|a la voix|en parlant)|avec la voix")),
    ("gros_installer", full(rf"{v('installe', 'telecharge', 'mets', 'prends')}(?: moi)? (?:le|un) (?:gros|grand|plus gros) modele"
                            r"(?: local)?(?: de 27 milliards| 27 milliards)?")),
    ("volume_haut", full(rf"{v('monte', 'augmente')}{LOUDER} (?:le volume|le son){LOUDER}(?: un petit peu)?|"
                         rf"(?:{v('mets')} )?(?:(?:le (?:son|volume|film)|la (?:musique|video)) )?(?:un peu |encore )?plus fort|{v('monte', 'augmente')}(?: encore)? un peu|"
                         r"(?:c'est |le son est )?pas assez fort")),
    ("volume_bas", full(rf"{v('baisse', 'diminue', 'reduis')}{LOUDER} (?:le volume|le son){LOUDER}(?: un petit peu)?|"
                        rf"(?:{v('mets')} )?(?:(?:le (?:son|volume|film)|la (?:musique|video)) )?(?:un peu |encore )?moins fort|(?:{v('mets')} )?le (?:son|volume) (?:un peu |encore )?plus bas|"
                        rf"{v('baisse', 'diminue')}(?: encore)? un peu|"
                        r"(?:c'est |le son est )?(?:un peu |beaucoup |vraiment )?trop fort")),
    ("volume_niveau", full(rf"(?:{v('mets', 'regle', 'fixe', 'monte', 'baisse', 'pousse')} )?(?:moi )?(?:le )?(?:volume|son)(?: (?:a|sur|jusqu'a))? "
                           rf"(?P<n>{NUM})(?: ?%| pour ?cent)?|"
                           rf"(?:{v('mets', 'regle', 'fixe', 'monte', 'baisse', 'pousse')} )?(?:moi )?(?:le )?(?:volume|son) "
                           r"(?P<x>(?:au |a |a la )?(?:max(?:imum)?|fond|bloc|moitie|min(?:imum)?)|au plus (?:fort|bas)(?: possible)?)")),
    ("muet", full(rf"{v('coupe')} (?:le son|le volume)|{v('mets')} (?:le son )?en sourdine|sourdine")),
    ("son_remis", full(rf"{v('remets', 'retablis', 'rallume')}(?: moi)? (?:le son|le volume)")),
    ("reprendre", full(rf"{v('reprends', 'relance', 'remets')} (?:la lecture|la musique|la video|le film)")),
    ("pause", full(rf"(?:{v('mets')} )?(?:la musique |la video |la lecture |le film )?(?:en |sur )?pause|pause (?:la musique|la video)")),
    ("stop", full(rf"(?:{v('arrete', 'coupe')}|stop) la musique")),
    ("suivant", full(rf"(?:{v('passe')} (?:a la |au )?|{v('mets')} la )?(?:chanson |musique |piste |morceau |titre |video )?suivante?|"
                     rf"{v('passe')} (?:a la suivante|au suivant)")),
    ("precedent", full(rf"(?:{v('mets', 'remets')} la )?(?:chanson |musique |piste |morceau |titre |video )?precedente?")),
    ("heure", full(r"(?:quelle heure (?:est il|il est|qu'il est|c'est)|(?:il est|c'est) quelle heure|"
                   rf"(?:(?:est ce que )?tu as |t'as |as tu |{v('donne', 'dis')} (?:moi )?)?l'heure(?: qu'il est)?|quelle heure)"
                   r"(?: en ce moment| actuellement| maintenant)?(?: (?P<p>a|au|aux|en|de|a la) (?P<ville>[a-z][a-z' ]{2,30}?))?")),
    ("date", full(rf"(?:on est|on sera|on etait|nous sommes|c'est|ce sera|c'etait) (?:quel jour|le combien|quelle date)(?: (?P<j>{QUEL_JOUR}))?|"
                  r"quel(?:le)? (?:jour|date) (?:on est|on sera|on etait|sommes nous|est on|nous sommes|sera t on|c'est|ce sera)"
                  rf"(?: (?P<j2>{QUEL_JOUR}))?|la date (?:de |d')(?P<j5>{QUEL_JOUR})|(?P<j3>{QUEL_JOUR}),? (?:on est|on sera|on etait|c'est|ce sera) (?:quel jour|le combien|quelle date)|"
                  rf"(?:(?:c'est quoi|quelle est|quelle sera|{v('donne', 'dis')} (?:moi )?) ?)la date(?: (?:de |d')?(?P<j4>{QUEL_JOUR}))?")),
    ("annee", full(r"(?:on est|nous sommes) en quelle annee|quelle annee (?:on est|sommes nous|est on)|(?:on est )?en quelle annee")),
    ("minuteur", full(rf"(?:{v('mets', 'lance', 'programme', 'demarre', 'regle', 'fais')} (?:moi )?)?un (?:minuteur|chrono|compte a rebours|timer) "
                      rf"(?:de |d'|pour |sur )?(?P<d>{DURATION})(?: (?:pour|de|d') ?(?P<m>.+))?|"
                      rf"(?:minuteur|chrono) (?:de |d')?(?P<d2>{DURATION})(?: (?:pour|de|d') ?(?P<m2>.+))?|"
                      rf"(?:{v('mets', 'lance', 'programme')} (?:moi )?)?(?P<d4>{DURATION}) (?:au|sur le|de) (?:minuteur|chrono)|"
                      rf"{v('previens', 'rappelle', 'reveille')} moi dans (?P<d3>{DURATION})(?: (?:pour|de|d'|qu') ?(?P<m3>.+))?")),
    ("reveil", full(rf"{v('reveille')} moi (?:(?P<j>{JOUR}) )?(?:a|pour|vers) (?P<h>{HEURE_DITE})(?: (?P<j2>{JOUR}))?|"
                    rf"(?:{v('mets', 'programme', 'regle', 'lance', 'ajoute')} (?:moi )?)?(?:(?:un |le |mon |une |l')?(?:reveil|alarme)) "
                    rf"(?:(?:pour )?(?P<j3>{JOUR}) (?:a |pour |vers )?|(?:a|pour|vers) )(?P<h2>{HEURE_DITE})(?: (?:pour )?(?P<j4>{JOUR}))?")),
    ("rappel_annuler", full(rf"(?:{v('annule', 'arrete', 'supprime', 'enleve', 'coupe')}|stoppe|oublie)(?: moi)? (?:(?P<tous>tou(?:s|tes)) (?:les |mes )|le |mon |l'|la |les |mes )"
                            r"(?P<q>minuteurs?|chronos?|reveils?|alarmes?|rappels?)(?: (?:de |du |des |pour |sur |d')+(?P<x>.+))?")),
    ("rappel_reste", full(r"(?:(?:il )?reste combien(?: de temps| de minutes)?|combien (?:de temps |de minutes )?(?:il |ca )?reste(?: t il)?)"
                          r"(?P<x> (?:au|sur le|pour le|avant la fin du|sur) (?:minuteur|chrono|reveil|rappel|four))?|"
                          r"(?P<x2>(?:il )?en est ou le (?:minuteur|chrono)|ou en est (?:le|mon) (?:minuteur|chrono)|(?:le|mon) (?:minuteur|chrono) en est ou)")),
    ("repete", full(rf"{v('repete')}(?: moi (?:ca|ce que tu (?:as|viens de) dire?t?))?(?: ca)?|redis(?: le| moi ca| ca)|"
                    r"(?:qu'est ce que tu (?:as dit|viens de dire|disais|dis)|tu (?:as|viens de) (?:dit|dire) quoi|t'as dit quoi|tu disais(?: quoi)?|"
                    r"j'ai pas (?:entendu|bien entendu)|je n'ai pas (?:entendu|bien entendu)|pardon,? tu as dit quoi)")),
    ("continue", full(rf"{v('continue')}|(?:dis |lis )?la suite|finis ta phrase|{v('reprends')} ou tu en etais")),
    ("eteindre", full(rf"{v('eteins', 'arrete', 'coupe')} {MACHINE}(?: dans (?P<d>{DURATION}))?")),
    ("redemarrer", full(rf"{v('redemarre', 'relance')} {MACHINE}(?: dans (?P<d>{DURATION}))?")),
    ("alim_annuler", full(rf"{v('annule', 'arrete')} (?:l'extinction|l'arret|le redemarrage)(?: du pc| de l'ordinateur)?|"
                          rf"(?:n')?(?:eteins|arrete|redemarre) (?:pas|plus) {MACHINE}")),
    ("mails", full(rf"(?:{v('lis', 'donne', 'affiche', 'montre', 'regarde', 'verifie', 'consulte')}(?: moi)? )?(?:mes|les|mon) (?P<n>nouveaux |nouveau )?"
                   r"(?:derniers? )?(?:mails?|e mails?|courriels?|courrier)(?: (?:recus|non lus|du jour|d'aujourd'hui))?|"
                   r"(?:est ce que )?(?P<n2>j'ai|j'ai recu|il y a|ai je recu|ai je) (?:des |de |un |du )?(?:nouveaux? |nouvel )?"
                   r"(?:mails?|e mails?|courriels?|courrier)(?: non lus?)?(?: aujourd'hui| ce matin| la)?")),
    ("retenir", full(rf"{v('retiens', 'note')} (?:bien )?(?:que|qu') ?(?P<x>.+)|souviens toi (?:que|qu') ?(?P<x2>.+)")),
    ("tache", full(rf"{v('ajoute', 'note', 'mets')} (?P<x>.+?) (?:a|dans|sur) (?:ma|la|mes) "
                   r"(?:liste(?: de choses a faire| des taches| de taches| de trucs a faire| (?:de |des )courses?)?|taches|choses a faire|todo)")),
    ("profil", full(rf"(?:{v('passe', 'mets', 'bascule', 'repasse', 'prends', 'utilise', 'change')} (?:toi )?)?"
                    r"(?:en |au |sur |le |pour le )?(?:mode|profil|modele) (?P<x>[a-z' ]{3,30})")),
    ("encore", full(r"encore(?: une fois| un peu| un coup| plus)?|(?:une )?autre fois")),
    # projets (0.36) : reconnus sur place, sans IA ; ceux qui visent « le projet » exigent un projet ouvert
    ("projet_liste", full(rf"(?:quels sont|{v('liste', 'montre', 'donne', 'dis')}(?: moi)?) (?:la liste de )?mes projets|"
                          r"(?:la )?liste (?:de mes|des) projets|mes projets")),
    ("projet_editeur", full(rf"{v('ouvre', 'montre')}(?: moi)? (?:le|ce|mon) projet(?: (?P<x>.+?))? (?:dans|avec|sous) "
                            r"(?P<e>vs code|vscode|visual studio code|android studio|l'explorateur|l explorateur)")),
    ("projet_dossier", full(rf"{v('ouvre', 'montre')}(?: moi)? le dossier (?:du|de ce|de mon) projet")),
    ("projet_ouvrir", full(rf"(?:{v('ouvre', 'reprends', 'rouvre', 'continue')}|retourne sur|reviens sur|on reprend|"
                           r"on continue)(?: moi)? (?:le |mon |sur le )?projet (?P<x>.+)")),
    ("projet_fermer", full(rf"(?:{v('ferme', 'quitte')}|sors de|sors du) (?:le |ce |mon )?projet|on arrete (?:le|ce) projet")),
    ("projet_lancer", full(rf"{v('lance', 'demarre', 'execute', 'relance')}(?: moi)? (?:le|ce|mon) (?:projet|programme|logiciel)|"
                           rf"{v('lance', 'relance', 'demarre', 'execute')} le|{v('montre')} moi le resultat")),
    ("projet_arreter", full(rf"{v('arrete', 'ferme', 'coupe')} (?:le|ce|mon) (?:programme|logiciel)")),
    ("projet_tester", full(rf"{v('teste')} (?:le|ce|mon) (?:projet|programme|logiciel)|{v('teste')} le|"
                           rf"(?:{v('lance', 'relance', 'fais', 'refais', 'passe', 'repasse')} )?(?:tourner )?les tests(?: du projet)?")),
    ("projet_annuler", full(rf"{v('annule')} (?:la|ta) derniere modif(?:ication)?(?: du projet)?|"
                            rf"{v('annule')} (?:le|ton) dernier (?:travail|changement)(?: du projet)?|"
                            r"reviens en arriere|reviens a la version (?:precedente|d'avant)|"
                            rf"{v('remets')} (?:la version|comme) (?:precedente|d'avant|avant)")),
    ("projet_etat", full(r"(?:ou en est|ou en est on (?:sur|avec)) (?:le|ce|mon) projet|(?:l')?etat du projet|"
                         rf"{v('resume')}(?: moi)? (?:le|ce|mon) projet|c'est quoi le projet (?:ouvert|en cours)|"
                         r"quel projet est ouvert|quel est le projet (?:ouvert|en cours)")),
    # mémoire, carte graphique, services (0.37)
    ("ressources_etat", full(r"(?:combien de memoire (?:il reste|reste t il|est utilisee|tu utilises|est prise)|"
                             r"(?:quel est |c'est quoi |donne moi )?(?:l')?(?:etat|occupation) de la (?:memoire|carte graphique|carte|vram)|"
                             r"(?:ou en est|comment va) la (?:memoire|carte graphique|vram)|"
                             r"la carte(?: graphique)? est (?:elle )?(?:pleine|libre|occupee))")),
    ("ressources_liberer", full(rf"{v('libere', 'vide', 'decharge')} (?:la |de la )?(?:memoire de la )?(?:carte graphique|carte|vram)|"
                                rf"{v('fais')} de la place sur la carte(?: graphique)?")),
    # artefacts (0.39) : les plus gros fichiers, affichés dans la fenêtre d'aperçu sans passer par le modèle
    ("calcul", full(r"(?P<t>(?:combien (?:font|fait|ca fait)|calcule(?: moi)?|ca fait combien|c'est combien|c'est quoi|quelle est|donne moi)? ?"
                    r"(?P<x>(?:la |le |\d|(?:" + _WORD + r")\b).{2,60}))")),
    ("machine_ram", full(r"combien (?:de |d')?(?:ram|rame|memoire(?: vive)?) (?:il me reste|il reste|reste t il|j'ai(?: de libre)?|"
                         r"est (?:utilisee|libre|prise|occupee)|de libre|libre)|(?:il me reste|il reste) combien de (?:ram|memoire)")),
    ("gros_dossiers", full(rf"(?:(?:quels|quel) (?:sont|est) |{v('montre', 'donne', 'liste', 'affiche', 'dis', 'trouve', 'cherche')}"
                           r"(?: moi)? )?(?:les |mes |le )?(?:(?P<n>" + NUM + r") )?(?:plus (?:gros|grands|lourds|volumineux) "
                           r"(?:dossiers?|repertoires?)|(?:dossiers?|repertoires?) (?:les )?plus (?:gros|grands|lourds|volumineux)"
                           r"|(?:dossiers?|repertoires?) qui (?:prennent|occupent|bouffent) (?:le plus de )?(?:la )?place)"
                           r"(?: (?:de|du|sur|dans) (?:mon |le |l')?(?:pc|ordinateur|ordi|disque(?: dur)?(?: c)?|machine))?")),
    ("gros_fichiers", full(rf"(?:(?:quels|quel) (?:sont|est) |{v('montre', 'donne', 'liste', 'affiche', 'dis', 'trouve', 'cherche')}"
                           r"(?: moi)? )?(?:les |mes |le )?(?:(?P<n>" + NUM + r") )?(?:plus (?:gros|grands|lourds|volumineux) fichiers?|"
                           r"fichiers? les plus (?:gros|lourds|volumineux))(?: (?:de|du|sur|dans) (?:mon |le |l')?"
                           r"(?:pc|ordinateur|ordi|disque(?: dur)?(?: c)?|machine))?|qu'est ce qui (?:prend|occupe|bouffe) "
                           r"(?:le plus )?(?:de )?(?:la )?place(?: sur (?:mon |le )?(?:pc|disque(?: dur)?|ordinateur|ordi))?")),
    ("services_etat", full(rf"(?:quel est |c'est quoi |donne moi )?(?:l')?etat (?:des|de tes) services|"
                           r"(?:est ce que )?tout tourne(?: bien)?|(?:est ce que )?(?:tes|les) services tournent")),
    ("services_relancer", full(rf"{v('relance', 'redemarre')} (?:les|tes) services")),
    ("maj_faire", full(r"(?:mets toi a jour|mets a jour jarvis|fais (?:la|ta) mise a jour|installe la (?:nouvelle|derniere) version)")),
    ("maj_retour", full(r"(?:reviens|repasse|retourne|remets toi) (?:a|sur) (?:la |ta |l')?(?:version (?:d'avant|precedente)|ancienne version)|"
                        r"(?:remets|reinstalle|reprends) (?:la |ta |l')?(?:ancienne version|version (?:d'avant|precedente))|"
                        r"annule (?:la|ta) (?:derniere )?mise a jour")),
    ("maj_etat", full(r"(?:es tu a jour|tu es a jour|y a t il une (?:mise a jour|nouvelle version)|quelle est ta version|quelle version (?:es tu|as tu))")),
    ("demarrage_oui", full(rf"(?:{v('demarre', 'lance')}(?: toi)?|tu (?:te lances|demarres)) (?:avec windows|au demarrage(?: de windows| du pc)?|"
                           r"a l'ouverture de (?:la )?session)")),
    ("demarrage_non", full(r"ne (?:demarre|te lance) (?:plus|pas) (?:avec windows|au demarrage(?: de windows| du pc)?)")),
    ("reprise", full(rf"(?:oui,? |ok,? |d.accord,? )?(?:{v('reprends')}|vas y reprends)(?: le travail| ce travail| ou tu en etais| la ou tu en etais)?|"
                     rf"{v('relance')} le travail(?: interrompu)?")),
    # tâches longues orchestrées (0.40, jarvis/orchestre.py) : lancer, suivre, pause, reprendre, annuler
    ("orchestre_lancer", full(rf"(?:va sur (?:internet|le web)\W+(?:et )?)?{v('fais', 'prepare', 'redige', 'cree', 'genere', 'ecris')}"
                              r"(?: moi| nous)? (?:un|une) (?:pdf|rapport|dossier complet|dossier documentaire|document complet|"
                              r"guide complet|expose|synthese complete|page interactive|livret)(?: \w+){0,4}? "
                              r"(?:sur|a propos de|au sujet de|concernant) (?P<x>.+)")),
    ("orchestre_etat", full(r"(?:ou en (?:est|sont)|ca avance|ca en est ou|tu en es ou)(?: avec)? (?:ma|mes|la|les|ta|tes|mon|le|ton) "
                            r"(?:taches?|recherches?|dossiers?|pdf|rapports?|documents?|guides?)(?: longues?| de fond| en cours)?|"
                            r"(?:mon|le|ton) (?:dossier|pdf|rapport|document),? (?:ca avance|il en est ou)|"
                            r"(?:ma|la) tache longue,? (?:ca avance|elle en est ou)")),
    ("orchestre_pause", full(rf"{v('mets')} (?:ma|la) (?:tache|recherche)(?: longue)? en pause|pause (?:sur )?(?:ma|la) tache(?: longue)?")),
    ("orchestre_reprendre", full(rf"{v('reprends', 'relance')} (?:ma|la) (?:tache|recherche)(?: longue)?")),
    ("orchestre_annuler", full(r"(?:annule|annuler|arrete|arreter|laisse tomber) (?:ma|la) (?:tache|recherche)(?: longue)?")),
    # le Studio de création (http://127.0.0.1:8190, outil studio_app) : l'ouvrir, choisir un LoRA en cartes, suivre
    ("studio_ouvrir", full(rf"{v('ouvre', 'lance', 'demarre', 'affiche', 'montre')}(?: moi)? (?:le |mon |ton )?(?:comfy ?ui |comfy )?studio"
                           r"(?: (?:de creation|video|d'images?|images?|complet|entier|en entier|avec toutes (?:les|ses) options|en mode complet))?(?: (?:pour|en) (?:une |la )?(?P<w>video|image|photo))?")),
    ("studio_faire", full(rf"(?:{v('fais', 'fait', 'cree', 'genere', 'realise')}(?: moi| nous)?|je veux|j'aimerais|on fait) "
                          r"(?:une |un )(?P<w>video|image|photo|clip)(?: (?:dans|avec|sur) (?:le |mon |ton )?studio)?|"
                          rf"{v('fais', 'fait', 'cree', 'genere')}(?: moi)? (?:une |un )(?P<w2>video|image|photo|clip) "
                          r"(?P<x>.+?) (?:dans|avec|sur) (?:le |mon |ton )?studio")),
    ("studio_lora", full(r"(?:quel|quels|quelle) loras?(?: (?:je prends|prendre|choisir|on prend|utiliser))?"
                         r"(?: (?:pour|en) (?:la |une |l')?(?P<w>video|image|photo))?|"
                         rf"{v('montre', 'affiche', 'propose', 'liste', 'donne')}(?: moi)? (?:les |des |mes |un |tes )?loras?"
                         r"(?: (?:du studio|disponibles))?(?: (?:pour|en) (?:la |une |l')?(?P<w2>video|image|photo))?|"
                         r"(?:aide moi a |je veux |laisse moi )?choisir (?:un |le )?lora(?: (?:pour|en) (?:la |une |l')?(?P<w3>video|image|photo))?")),
    ("studio_suivi", full(r"(?:(?:montre|affiche)(?: moi)? )?(?:mes|les) generations(?: (?:du|en cours|dans le) ?(?:studio|cours)?)?|"
                          r"(?:ou en (?:est|sont)|ca avance|ca en est ou)(?: (?:ma|mes|la|les) (?:video|image|creation|generation)s?"
                          r"(?: (?:dans|du) (?:le )?studio)?| (?:le |dans le )studio)|(?:et )?(?:ma|la) (?:video|creation|generation) "
                          r"(?:est|sera) (?:elle )?(?:prete|finie)|(?:ma|la) (?:video|creation),? (?:ca avance|elle en est ou)")),
    ("studio_comfy", full(rf"{v('demarre', 'lance', 'allume', 'relance')}(?: moi)? comfy ?ui(?: (?:dans|avec|par) le studio)?")),
    ("projet_versions", full(rf"(?:quelles sont|{v('montre', 'liste', 'donne')}(?: moi)?) les versions(?: du projet)?")),
    # 0.40 : encore plus d'ordres sans modèle
    ("meteo", full(rf"(?:(?P<nu>meteo(?= [a-z]))|(?:c'est quoi |quelle est |quelle sera |{v('donne', 'dis', 'montre', 'affiche', 'lis')}(?: moi)? )?(?:la )?meteo|"
                   r"(?:quel temps|quelle meteo)(?: (?:fait il|il fait|fera t il|il fera|va t il faire|on a|on aura|qu'il fait|qu'il fera|il va faire))?|"
                   r"il (?:fait|fera|va faire) quel temps|il fait combien(?: dehors)?|(?:il fait )?quelle temperature(?: (?:il fait|fait il|on a|il fera))?(?: dehors)?|"
                   r"(?:(?:est ce qu')?il va|va t il|(?:est ce qu')?il risque de) (?:pleuvoir|neiger|geler)|(?P<oui>(?:est ce qu')?il (?:pleut|neige)(?: dehors)?)|"
                   r"(?P<oui2>(?:est ce qu')?il (?:va faire|fera|fait) (?:beau|froid|chaud|moche|bon)(?: dehors)?))"
                   rf"(?P<q>{QUAND_METEO})?(?: (?P<p>a|pour|sur|de|du cote de|au|aux|en) (?P<ville>[a-z][a-z' ]{{1,30}}?)\b)?(?P<q2>{QUAND_METEO})?"
                   r"(?(nu)(?: (?P<ville2>[a-z][a-z' ]{1,25}?))?)(?P<q3> demain| aujourd'hui)?")),
    ("capture", full(rf"(?:{v('fais', 'prends')}(?: moi)? )?une capture(?: d'ecran| de l'ecran)?|capture(?: d'ecran| l'ecran| de l'ecran)|"
                     r"(?:fais |prends )?(?:un |une )?screenshot")),
    ("verrouiller", full(rf"{v('verrouille')}(?: le pc| l'ordinateur| l'ordi| la session| l'ecran| la machine| tout)?")),
    ("veille", full(rf"{v('mets')} (?:le pc|l'ordinateur|l'ordi|la machine|le systeme) en veille|mise en veille(?: du pc| de l'ordinateur)?")),
    ("presse_papiers", full(rf"(?:{v('lis', 'dis')}(?: moi)? (?:ce qu'il y a dans |ce que contient )?le presse papiers?|"
                            r"qu'est ce qu'il y a dans le presse papiers?|(?:que )?contient le presse papiers?|"
                            r"(?:le )?contenu du presse papiers?)")),
    ("recherche_web", full(rf"{v('cherche', 'recherche', 'trouve')}(?: moi)? (?P<x>.+) sur (?P<s>[a-z][a-z' ]+)|"
                           rf"{v('cherche', 'recherche', 'trouve')}(?: moi)? sur (?P<s2>{SITES_DITS}) (?P<x2>.+)|"
                           rf"{v('ouvre', 'montre', 'affiche', 'lance')}(?: moi)? (?:la |une |les )(?:page de )?(?:recherches?|resultats?)(?: de recherche)?"
                           r"(?P<g> google| youtube| amazon| sur google| sur youtube| sur amazon)? (?:sur|de|pour) (?P<x3>.+)|"
                           rf"{v('fais', 'lance')}(?: moi)? une recherche (?P<s4>youtube|amazon|maps) (?:sur|de|pour) (?P<x4>.+)|"
                           rf"{v('fais', 'lance')}(?: moi)? une recherche (?:sur|de|pour) (?P<x5>.+) sur (?P<s5>[a-z][a-z' ]+)")),
    ("taches_voir", full(rf"(?:quels sont |quelles sont |{v('montre', 'affiche', 'lis', 'donne', 'dis')}(?: moi)? )?(?:la liste de )?"
                         r"mes (?:rappels|taches|choses a faire|minuteurs)(?: en cours| en attente)?|(?:ma|la) liste(?: de taches| de choses a faire)?|"
                         r"qu'est ce que j'ai a faire|j'ai quoi a faire|qu'est ce qu'il me reste a faire|(?:il y a )?quoi a faire")),
    ("agenda_voir", full(r"(?:qu'est ce que j'ai|j'ai quoi|qu'est ce qu'il y a|qu'est ce qui est prevu|quoi)(?: comme rendez vous)? (?:au programme|de prevu|prevu|"
                         r"(?:dans|a) (?:mon|l') ?agenda)(?: aujourd'hui| demain| cette semaine)?|"
                         r"(?:qu'est ce que j'ai|j'ai quoi|qu'est ce qui est prevu)(?: comme rendez vous)? (?:aujourd'hui|demain|cette semaine)|"
                         r"(?:est ce que )?(?:j'ai|ai je) (?:un |des |quelque chose de prevu|quelque chose)(?:rendez vous)?(?: prevus?)? ?(?:aujourd'hui|demain|cette semaine)|"
                         rf"(?:{v('montre', 'affiche', 'lis', 'donne', 'ouvre', 'consulte')}(?: moi)? )?(?:mon|l') ?agenda(?: du jour| d'aujourd'hui| de demain| de la semaine)?|"
                         r"(?:mes|les) rendez vous(?: d'aujourd'hui| de demain| du jour| de la semaine)?|"
                         r"(?:(?:c'est quoi|quel est|donne moi) )?(?:le |mon )?(?:programme|planning) (?:du jour|d'aujourd'hui|de demain|de la semaine|aujourd'hui|demain)")),
    ("machine", full(r"(?:affiche|montre|donne|dis)(?: moi)? (?:la |le |l'|ma |mon |les )?(?:ram|rame|arabe|v ?ram|memoire(?: vive)?|"
                     r"carte graphique|gpu|ressources|utilisation(?: de la (?:ram|memoire|carte graphique))?)"
                     r"(?: (?:et|ou) (?:la |le |l')?(?:ram|v ?ram|memoire(?: vive)?|carte graphique|gpu))?(?: du pc| de l'ordi)?|"
                     r"(?:qu'est ce qui|qui) (?:prend|occupe|utilise|bouffe) (?:la |ma )?(?:ram|v ?ram|memoire|carte graphique)|"
                     r"(?:quel est |c'est quoi |donne moi |montre moi |affiche )?l'?etat (?:du pc|de la machine|de l'ordinateur|de l'ordi|"
                     r"du systeme|de mon pc)|comment va (?:le pc|la machine|l'ordinateur|l'ordi|mon pc)|(?:le pc|la machine|l'ordi) "
                     r"(?:tient le coup|va bien)|(?:etat|sante) (?:du pc|de la machine)")),
    # 0.40 (intégrations, jarvis/alertes.py) : fichier vers le téléphone, mails suivis, seuils d'alerte
    ("integ_telephone", full(rf"{v('envoie', 'transfere', 'balance', 'copie', 'mets', 'met', 'passe')}(?: moi)? (?P<x>.+?) "
                             r"(?:sur|vers|dans|a) (?:mon|le|ton) (?:telephone|tel|portable|smartphone|phone|mobile|iphone|android)")),
    ("integ_mails", full(rf"(?:{v('affiche', 'montre', 'liste', 'donne', 'sors', 'ouvre')}(?: moi)? |quels sont |"
                         r"(?:est ce que )?j'ai (?:des |encore des )?)(?:les |mes |des )?(?:mails?|e mails?|emails?|courriels?|messages?) "
                         r"(?:suivis?|en suivi|etoiles?|marques?)(?: (?:sans reponse|auxquels? je n'ai pas (?:encore )?repondu|"
                         r"en attente|non repondus?|a traiter))?(?:,? (?:et )?(?:propose|suggere|prepare|redige)(?: moi)? "
                         r"(?:des |les |une )?reponses?)?")),
    ("integ_alerte", full(rf"(?:{v('previens', 'alerte', 'avertis', 'signale')}(?: moi)?|(?:ne )?me {v('previens')}(?: plus)?|"
                          r"je veux (?:etre )?(?:prevenu|alerte)|(?:mets|regle|change) (?:une |l'|les )?alertes?) (?P<x>.*"
                          r"(?:%|pour ?cent|claude|forfait|limite|gigas?|\bgo\b|disque|degres|temperature).*)")),
    ("integ_alertes_voir", full(rf"(?:{v('montre', 'affiche', 'donne', 'liste')}(?: moi)? (?:mes |les |tes )alertes|"
                                r"(?:ou en est|ou j'en suis (?:de|sur)|combien (?:il me reste|reste t il) (?:de|sur)) (?:mon |le |ma )?"
                                r"(?:forfait|limite|abonnement|quota)(?: claude)?(?: de la semaine)?|(?:quel est )?(?:mon |l')?usage (?:de )?claude)")),
    # 0.40 (mini-applications, jarvis/applis.py) : créer, installer, ouvrir, lister ses outils ; modifier après « Modifier »
    ("applis_liste", full(rf"(?:quels sont |{v('liste', 'montre', 'affiche', 'donne')}(?: moi)? )?(?:la liste de )?mes "
                          r"(?:outils|applis|applications|mini applis)(?: perso| a moi| maison)?")),
    ("applis_ouvrir", full(rf"{v('ouvre', 'lance', 'demarre', 'affiche')}(?: moi)? (?:mon |l'|le |la |ma )?(?:outil|appli|application) (?P<x>.+)")),
    ("applis_creer", full(rf"(?:{v('cree', 'fais', 'genere', 'construis', 'developpe', 'programme', 'code')}(?: moi| nous)?|je veux|"
                          r"j'aimerais|il me faut|il me faudrait) (?:un |une )(?:petit |nouvel |nouveau )?outil(?P<x> .+)|"
                          rf"{v('cree', 'fais', 'genere', 'construis')}(?: moi| nous)? une (?:petite|mini) appli(?:cation)?(?P<x2> .+)")),
    ("applis_installer", full(rf"{v('installe')}(?: le| la| l'| moi)?(?: le| l')?(?: outil| appli| application)?"
                              r"(?: sur (?:le|mon) (?:pc|bureau|ordinateur|ordi))?")),
    ("applis_modif", full(rf"{v('ajoute', 'enleve', 'retire', 'supprime', 'change', 'modifie', 'rends', 'mets', 'agrandis', 'remplace', 'fais')}"
                          r" .{3,}")),
]
ANNULE_CA = full(r"(?:annule|annuler|defais)(?: (?:ca|tout|tout ca|ce que tu (?:viens de faire|as fait)))?")
GO = full(rf"{v('va')}(?: voir)? sur (?P<x>[^,]{{2,60}})|vas sur (?P<x2>[^,]{{2,60}})|(?:emmene|amene|mets) moi sur (?P<x3>[^,]{{2,60}})")
CLOSE = full(rf"{v('ferme', 'quitte')}(?: moi)?(?: (?:les|le|la|mon|ma|mes)\b| l')?\s*(?P<x>[^,]{{2,50}}?)")
SHOW = full(rf"(?:{v('montre', 'affiche')}(?: moi)?|va dans|vas dans|emmene moi dans|{v('ouvre')} moi) (?:le |la |les |l'|mon |ma |mes )?"
            r"(?P<x>(?:dossier|repertoire|fichier)s? (?:de |des |du |d')?[^,]{2,60}?)")
SHOW_DOSSIER = full(rf"(?:{v('montre', 'affiche')}(?: moi)?|va dans|vas dans|emmene moi dans|{v('ouvre')} moi) "
                    r"(?:le |la |les |l'|mon |ma |mes )?(?P<x>[^,]{2,40}?)")
PROC = full(rf"(?:{v('refais', 'relance', 'lance', 'fais', 'execute', 'demarre')} (?:la procedure |la routine |ma procedure )?)?(?P<x>.+)")
OPEN = full(rf"{v('ouvre', 'lance', 'demarre')}(?: moi)?(?: (?:les|le|la|une|un|mon|ma|mes)\b| l')?\s*(?P<x>[^,]+?)")
FIRST_PERSON = re.compile(r"\b(?:je|j'|me|m'|moi|mon|ma|mes)\b")


# --------------------------------------------------------------------------- début et fin de phrase (0.45)
_INTRO = re.compile(r"^\W*(?:(?:hey |ok |dis )?jarvis|euh+|heu+|hum+|hmm+|bon|ben|bah|alors|allez|ok|okay|d'accord|ouais|oui|non mais|non|"
                    r"voila|maintenant|tiens|au fait|en fait|du coup|donc|dis donc|dis(?=,)|ecoute(?=,)|attends|hop|super|parfait|merci|"
                    r"bonjour|bonsoir|salut|coucou|eh|he|hey|s'il te plait|stp|vas y|(?:est ce que )?tu m'entends|t'es la|tu es la|"
                    r"excuse moi|pardon|juste)\b[\s,.!?;:]*")
_ORDRE = "(?:" + "|".join(sorted(set(VERBS) | set(FORMES), key=len, reverse=True)) + ")"
_LIAISON = re.compile(rf"^(?:et puis|et|mais|puis|ensuite|apres)\b[ ,]*(?={_ORDRE}\b|la meteo|l'heure|quel)")
_VOEU = re.compile(
    r"^(?:(?:est ce que )?(?:tu peux|tu pourrais|peux tu|pourrais tu|tu veux bien|tu voudrais(?: bien)?|tu saurais)(?: pas)?"
    r"(?:,? (?:s'il te plait|stp),?)? (?P<p>me |m'|nous |te )?|"
    r"(?:(?:je voudrais|j'aimerais|je veux)(?: bien)?|il faudrait|il faut|faudrait|faut|j'ai besoin) que tu (?P<p2>me |m'|nous |te )?|"
    rf"que tu (?P<p4>me |m')?(?={_ORDRE}\b)|"
    r"(?:je voudrais|j'aimerais|je veux)(?: bien)? (?=" + "|".join(sorted(set(VERBS.values()), key=len, reverse=True)) + r"\b)|"
    r"(?:je voudrais|j'aimerais|je veux|il me faut)(?: bien)?(?: avoir)? (?=(?:une? |la |l'|le |mon |mes )(?:minuteur|reveil|alarme|rappel|meteo|heure|"
    r"chrono|agenda|capture))|"
    r"(?:dis|donne) moi (?=quel|combien (?:font|fait)|il (?:va|fait))|dis moi s'(?=il )|(?:est ce que )?tu sais (?=quel(?:le)? (?:heure|temps|jour))|"
    rf"tu (?P<p3>me |m')?(?=(?:{'|'.join(sorted((f for f in {**FORMES, **VERBS} if f.endswith('s')), key=len, reverse=True))})\b(?! (?:quoi|ca|pas|rien)\b)))")
_FIN = re.compile(r"[\s,]*\b(?:maintenant|tout de suite|vite fait|pour moi|aussi|vite|rapidement|hein|d'accord|si tu peux|deux secondes|"
                  r"quand meme|plutot|du coup|en fait|s'il te plait|s'il vous plait|stp|svp|merci|jarvis|ok)[\s,.!?]*$")
_OREILLE = [(re.compile(p), r) for p, r in (                # ce que la transcription confond
    (r"^(?:mais|mes|met) (?=(?:le |la |un |en |pause|plus fort|moins fort|moi ))", "mets "), (r"^quel heure\b", "quelle heure"),
    (r"^(quelle heure) (?:et|est) t'?\s?il\b", r"\1 est il"), (r"^fait (?=une? |moi )", "fais "))]


RECIT = re.compile(r"^(?:comment|pourquoi|combien|c'est quoi|qu'est ce|est ce qu(?!e tu (?:peux|pourrais))|explique|ca coute|quel|quelle|quels|quelles|qui|"
                   r"ou |quand|je (?!voudrais|veux)|j'(?!aimerais)|il (?!faut que tu|faudrait que tu|me faut)|elle |on (?!va |peut |pourrait )|ils |mon |ma |mes |tu (?:sais|connais|as)\b)")


def debut(text: str) -> str:
    """La phrase sans ses mots d'appel : « Euh, bon alors Jarvis, ouvre Chrome » → « ouvre Chrome »."""
    t = " ".join(str(text or "").replace("’", "'").split())
    for _ in range(8):
        m = _INTRO.match(fold(t))
        if not m or not m.end() or len(t) - m.end() < 2:
            break
        t = t[m.end():]
    m = _LIAISON.match(fold(t))
    return t[m.end():] if m else t


def nettoyer(text: str) -> str:
    """L'ordre tel qu'il aurait été dit sec : « tu peux m'ouvrir Word s'il te plaît ? » → « ouvre moi Word »."""
    t = debut(text)
    for motif, bon in _OREILLE:
        f = fold(t)
        m = motif.match(f)
        if m:
            t = m.expand(bon) + t[m.end():]
    for _ in range(2):                                      # « tu peux me dire | quel temps il fait »
        moi = ""
        m = _VOEU.match(fold(t))
        if m and len(t) - m.end() > 2:
            moi = " moi" if (m["p"] or m["p2"] or m["p3"] or m["p4"] or "").strip() in ("me", "m'", "nous") else ""
            t = t[m.end():] if moi else debut(t[m.end():])
        f = fold(t)
        w = re.match(r"[a-z]+", f)
        if w and (w[0] in FORMES or w[0] in VERBS) and not f.startswith("vas y"):
            suite = t[w.end():]
            t = FORMES.get(w[0], w[0]) + (moi if not fold(suite).startswith(" moi") else "") + suite
        if not m:
            break
    t = re.sub(r"(?i)^(ouvre|lance|ferme|montre|mets|monte|baisse)([ -]moi)? (?:voir|donc) ", r"\1\2 ", t)
    t = re.sub(r"(?i)^(?:regarde|vérifie|verifie|dis)(?: moi|-moi| voir)? si j'ai ", "est-ce que j'ai ", t)
    for _ in range(40):                                     # un mot à la fois, sur la fin seulement (« merci merci merci… »)
        ici = max(0, len(t) - 40)
        m = _FIN.search(fold(t[ici:]))
        if not m or ici + m.start() <= 1:
            break
        t = t[:ici + m.start()] + ("?" if "?" in t[ici + m.start():] else "")
    return re.sub(r"(?i)[ ,]+là(?=[ .!?]*$)", "", t)


@dataclass
class Order:
    kind: str
    tool: str = ""                      # "" : réponse sans outil (heure, date)
    args: dict = field(default_factory=dict)
    reply: str = ""                     # ce qui est dit si l'outil réussit
    background: bool = False            # lancé à part : on répond sans attendre la fin (ouverture d'un logiciel)
    verbatim: bool = False              # la réponse de l'outil est dite telle quelle, erreur comprise (projets)
    apres: object = None                # appelé après réussite (usage de la carte, encadré de choix…)
    confirmer: str = ""                 # question posée avant d'agir (mise en veille)
    dire: bool = False                  # dire la première ligne de la réponse de l'outil (encadrés) ; erreur → cerveau
    dit: object = None                  # fonction(réponse de l'outil) → phrase à dire (mails lus)


# --------------------------------------------------------------------------- reconnaissance
_apps_cache: dict = {"t": 0.0, "noms": {}}
_last: dict = {"order": None, "t": 0.0, "demande": 0}
REPEATABLE = {"volume_haut", "volume_bas", "suivant", "precedent"}


def _known_apps(config: dict, shortcuts=None) -> dict[str, str]:
    """Noms de logiciels sûrs : ceux de config.yaml (applications) et le catalogue du PC (menu Démarrer,
    Bureau, logiciels déjà trouvés). Lu en mémoire, sans jamais attendre."""
    names = {key(k): str(k) for k in (config.get("applications") or {})}
    if shortcuts is None:
        from .tools import system
        try:
            shortcuts = {key(label): label for label, _, _ in system.app_catalog(wait=False).values()}
        except Exception:
            shortcuts = {}
    for k, stem in shortcuts.items():
        names.setdefault(k, stem)
        tete = str(stem).split(" ")[0]
        if len(tete) < len(str(stem)) and re.fullmatch(r"[A-Z0-9]{3,5}", tete):     # « VLC media player » se dit « VLC »
            names.setdefault(tete.lower(), stem)
    return names


def _installe(nom: str, shortcuts=None) -> bool:
    """Ce logiciel est-il dans le catalogue du PC ? (« ouvre Netflix » : l'application si elle y est, sinon le site)"""
    if shortcuts is None:
        from .tools import system
        try:
            shortcuts = {key(label): label for label, _, _ in system.app_catalog(wait=False).values()}
        except Exception:
            return False
    return any(k.replace(" ", "") == nom for k in shortcuts)


def _procedures() -> dict[str, dict]:
    try:
        from .tools import savoir
        return {key(p["nom"].replace("_", " ")): p for p in savoir.load() if p.get("nom")}
    except Exception:
        return {}


_PASSE = (r"(?:(?:on |tu )?(?:passes?|passons|bascules?|basculons|rebascules?|repasses?|repassons|restes?|rester|reviens|revient|revenons|retournes?)"
          r"|mets|remets|utilise|active|tourne|travaille|fonctionne|je veux|je prefere|change)(?: toi| te| moi)?")
_TOUT = r"(?:100 ?% ?|100 pour (?:100|cent) |cent pour cent |tout |purement |entierement |completement |uniquement )"
_LOCAL = (rf"(?:en (?:mode )?{_TOUT}?local|(?:(?:en|au|le|sur le) )?(?:mode|modele|model|cerveau|ia) (?:tout )?(?:en )?local(?:e)?|"
          rf"(?:du |en )?{_TOUT}(?:en )?local|localement)")
_FIN_MODE = (r"(?: (?:sur (?:le|ce|mon) pc|uniquement|seulement|sans claude|maintenant|la|tout de suite|pour l'instant|"
             r"desormais|aujourd'hui|s'il te plait|stp|merci))*")
_CLAUDE = r"(?:claude|clode|claud|(?:le )?forfait(?: claude)?|(?:le )?cloud)"
_MODE_ORDRES = [(k, re.compile(rf"^(?:{r}){_FIN_MODE}$")) for k, r in (
    ("ollama", rf"(?:{_PASSE} )?{_LOCAL}|{_PASSE} local"),
    ("mixte", rf"(?:{_PASSE} )?(?:(?:en|au|le|sur le) )?(?:mode|modele) mixte|{_PASSE} (?:en )?mixte"),
    # en ligne : phrase entière seulement, jamais « mets du Claude François » ; et un oui est demandé (core._direct)
    ("forfait", rf"(?!je )(?:{_PASSE} )?(?:(?:en|au|sur le) )?(?:mode|modele) {_CLAUDE}|(?!je |mets moi ){_PASSE} (?:sur|par) {_CLAUDE}|"
                r"(?:utilise|active) claude"))]
_MODE_LOCAL = re.compile(rf"(?:^|[,.;] ?|\bet |\balors ){_PASSE} (?:{_LOCAL}|local){_FIN_MODE}$")
_QUEL = r"(?:quel (?:modele|cerveau|mode)|quoi)"
_ETAT = re.compile(
    r"^(?:la )?(?:est ce que )?(?:"
    r"(?:tu es|t'es|t es|es tu|tu tournes|tournes tu|tu marches|marches tu|tu fonctionnes|tu passes|tu reflechis|on est|on tourne)"
    r"(?: (?:encore|toujours|bien|vraiment|la))*(?: (?:en|sur|par|avec))?(?: (?:le|mode|modele|tout))* (?:local|claude|mixte|ollama|forfait|cloud)"
    r"(?: ou (?:bien )?(?:(?:en|sur|par|avec) )?(?:le )?(?:local|claude|mixte|forfait|cloud|ligne|pas|non))?|"
    rf"(?:tu es|t'es|t es|tu tournes|tu marches|tu fonctionnes|tu reflechis|on est|on tourne)(?: la)? (?:sur|avec|en|dans) {_QUEL}|"
    r"(?:tu utilises|tu as|t'as) quel (?:modele|cerveau)|tu utilises (?:claude|ollama)|"
    r"quel (?:modele|cerveau|mode) (?:est ce que )?(?:tu utilises|utilises tu|tu as|tourne)|"
    r"(?:c'est quoi|quel est) ton (?:modele|cerveau|mode)|c'est quel (?:modele|cerveau) (?:la|maintenant|en ce moment|que tu utilises|qui tourne)|"
    r"(?:sur|avec) quel (?:modele|cerveau) tu (?:tournes|es|marches|fonctionnes))"
    r"(?: (?:la|maintenant|en ce moment|actuellement|aujourd'hui|exactement|deja|toi))*$")


def mode_order(text: str) -> str | None:
    """Qui réfléchit, dit en peu de mots : « passe en local », « passons local », « reste en local », « mode
    mixte », « reviens sur Claude »… → 'ollama' | 'mixte' | 'forfait' ; « tu es en local ? » → 'etat' ; sinon None.
    0.45 : la phrase ENTIÈRE doit parler du mode (« un antivirus sur mon PC ? » partait en « je tourne en local ») ;
    seul le passage en local garde un peu de tolérance, il ne fait rien sortir du PC."""
    court = lambda t: re.sub(r"[ ,.!?]+", " ", fold(t)).strip()                     # noqa: E731
    f = court(debut(text))
    if not f or len(f.split()) > 12:
        return None
    if _ETAT.match(f):
        return "etat"
    propre = nettoyer(text)
    for kind, rule in _MODE_ORDRES:
        if rule.match(f) or rule.match(court(propre)):
            return kind
    if re.search(r"\b(?:pas|plus|jamais|sans) (?:en |le |du )?(?:mode )?local", f):
        return None                                     # « ne passe pas en local » : au cerveau
    m = _MODE_LOCAL.search(fold(propre).strip(" .!")) if "?" not in text else None
    if m and m.start() and not fold(propre).startswith("change") and demande(propre[:m.start()]):
        return None                                     # « monte le son et passe en local » : deux demandes, rien ne se perd
    return "ollama" if m else None


# chacun : match(phrase, phrase repliée, config) -> Order | None ; un module absent est ignoré
MODULES_VOIX = ("habitudes_voix", "dictee_voix", "artefacts_voix", "gestes_voix", "composes_voix", "web_voix", "memoire_voix",
                "modeles_voix", "grand_voix", "fil_voix")
_voix_charges: list | None = None


def _modules_voix() -> list:
    global _voix_charges
    if _voix_charges is None:
        import importlib
        import importlib.util
        _voix_charges = [importlib.import_module(f"{__package__}.{n}") for n in MODULES_VOIX
                         if importlib.util.find_spec(f"{__package__}.{n}")]
    return _voix_charges


def match(text: str, config: dict, shortcuts=None, now=None, carte: bool | None = None) -> Order | None:
    """L'ordre direct reconnu dans cette phrase, ou None (le cerveau s'en chargera).
    carte : consulter la carte du PC (dossiers, applications, fichiers récents, tolérante aux fautes) ; par défaut
    oui, sauf quand les essais fournissent leur propre liste de logiciels (shortcuts)."""
    orig = " ".join(str(text or "").replace("’", "'").split())
    order = _studio_panneau_order(orig)                     # « fais-moi une vidéo de 10 s… » : le panneau du Studio
    if order is not None:
        return order
    if not orig or len(orig) > 160:
        return None
    # « ouvre mon dossier, mes téléchargements » (19/12 au soir : parti au cerveau, 44 s) → « … dossier téléchargements »
    orig = re.sub(r"\b(dossier|r[ée]pertoire)\s*,\s*(?:(?:mes|mon|ma|les|le|la|l')\s*)?", r"\1 ", orig, flags=re.I)
    f = fold(orig)
    use_carte = (shortcuts is None) if carte is None else carte
    from . import fil_voix
    if fil_voix.au_cerveau(f):                              # 0.45 : « va voir sur internet » : la question d'avant, pas Google
        return None
    if use_carte:
        order = _choice_order(orig, f)                      # réponse à « lequel ? »
        if order is not None:
            return order
    order = _match(orig, f, config, shortcuts, now, use_carte)
    if order is None:                                       # 0.45 : « euh, tu peux m'ouvrir… » → « ouvre moi… »
        propre = nettoyer(orig)
        if key(propre) != key(orig) and len(propre) > 2:
            order = _match(propre, fold(propre), config, shortcuts, now, use_carte)
    if order is None and use_carte:                         # 0.45 : une demande que le modèle a déjà réussie
        from . import habitudes
        order = habitudes.rejouer(orig, f, config)
    return order


def _match(orig: str, f: str, config: dict, shortcuts, now, use_carte: bool) -> Order | None:
    for mod in _modules_voix():                             # 0.45 : gestes, dictée, fichiers et médias composés
        try:
            order = mod.match(orig, f, config)
        except Exception as e:
            print(f"[direct] {mod.__name__} : {type(e).__name__}: {e}")
            order = None
        if order is not None:
            return order
    if ANNULE_CA.match(f):                                  # « euh non, annule ça » : ce que la demande d'avant a fait
        from .tools import annulation
        if annulation.juste_fait():
            return Order("annuler_ca", "annuler", {}, dire=True)
    for kind, rule in RULES:
        m = rule.match(f)
        if not m:
            continue
        g = {k: orig[m.start(k):m.end(k)].strip(" .!?,") for k, val in m.groupdict().items() if val}
        if kind in LACHES:                                  # 0.45 : règle large, la suite de la liste reste ouverte
            order = _parle_order(kind, g, f, orig, now, config)
            if order is None:
                continue
            return order
        if kind == "profil":                                # « passe en mode développement » : seulement en local
            from .tools.pc import find_profile
            name = find_profile(config, m.group("x")) if config["cerveau"].get("fournisseur") in ("ollama", "mixte") else None
            if name is None:
                continue                                    # pas un profil (« mode sombre »…) : règles suivantes, puis cerveau
            return Order("profil", "profil_modele", {"action": "changer", "profil": name}, f"Profil {name}.")
        if kind in ("sortie_pc", "sortie_tv"):              # où elle parle : haut-parleurs du PC ou télé
            pc_ = kind == "sortie_pc"
            return Order(kind, "reglages", {"action": "changer", "reglage": "sortie_voix",
                                            "valeur": "haut-parleurs" if pc_ else "tv"},
                         "Je parle maintenant sur les haut-parleurs du PC." if pc_ else "Je parle maintenant sur la télé.")
        if kind.startswith("voix_"):                        # sa voix à elle : volume et vitesse, par crans
            return _voice_order(kind, config)
        if kind == "meteo":                                 # il faut une ville : dite, réglée ou retenue
            order = _meteo_order(g, f, orig)
            if order is None:
                continue
            return order
        if kind == "reprise":                               # seulement s'il y a un travail interrompu à reprendre
            from . import services
            if services.a_reprendre() is None:
                continue
            return Order("reprise", "services", {"action": "reprendre"}, "", verbatim=True)
        if kind.startswith("integ_"):                       # 0.40 : téléphone, mails suivis, seuils d'alerte
            from . import alertes
            order = alertes.ordre_direct(kind, g, orig)
            if order is None:
                continue
            return order
        if kind.startswith("applis_"):                      # 0.40 : mini-applications (« crée-moi un outil… »)
            from . import applis
            order = applis.ordre_direct(kind, g, orig)
            if order is None:
                continue
            return order
        if kind.startswith("orchestre_"):
            order = _orchestre_order(kind, g, orig)
            if order is None:
                continue                                    # aucune tâche longue : règles suivantes, puis cerveau
            return order
        if kind.startswith("projet_"):
            order = _project_order(kind, g, config)
            if order is None:
                continue                                    # pas de projet ouvert ou inconnu : règles suivantes, puis cerveau
            return order
        order = _build(kind, g, f, m, now)
        if order is not None:
            return order
        return None                                         # reconnu mais douteux : au cerveau
    order = _rappel_order(orig, f, now) or _site_order(orig, f, config, shortcuts)
    if order is not None:
        return order
    procs = _procedures()
    m = PROC.match(f)
    if m and procs:
        name = key(m.group("x"))
        proc = procs.get(name) or procs.get(re.sub(r"^(?:le|la|l|les|ma|mon|mes) ", "", name))
        if proc is not None:
            if proc.get("parametres"):
                return None                                 # il faut des valeurs : le cerveau les demandera
            return Order("procedure", "refaire", {"nom": proc["nom"]}, f"C'est fait : {proc['nom'].replace('_', ' ')}.")
    m = OPEN.match(f)
    if m is None:                                           # « va sur Discord » : un logiciel connu, pas un site
        m = GO.match(f)
        if m and key(m[m.lastgroup]) in _known_apps(config, shortcuts):
            return _match("ouvre " + orig[m.start(m.lastgroup):m.end(m.lastgroup)], "ouvre " + f[m.start(m.lastgroup):m.end(m.lastgroup)],
                          config, shortcuts, now, use_carte)
        m = None
    if m and not NEGATION.match(f):
        wanted = re.sub(r"^(?:(?:le|la|l|mon|ma) )?(?:logiciels?|applications?|applis?|programmes?|jeux?|"
                        r"navigateur(?! (?:web|internet|de|du|par|habituel)\b)) (?:de |d )?", "",
                        key(m.group("x")))                  # « lance le logiciel Prisme » → « prisme »
        apps = _known_apps(config, shortcuts)
        if wanted in apps:
            label = orig[m.start("x"):m.end("x")].strip(" .!?,")
            if key(label) != wanted:                        # « le logiciel Prisme » → « Prisme »
                label = apps[wanted][:1].upper() + apps[wanted][1:]
            return Order("ouvrir", "ouvrir_application", {"nom": apps[wanted]}, f"J'ouvre {label}.", background=True)
        if use_carte:                                       # carte du PC : dossiers, applications, fichiers, au son près
            before = f[:m.start("x")]
            order = _carte_resolve(orig[m.start("x"):m.end("x")], "ouvrir",
                                   lancer=bool(re.search(r"\b(?:lance|lancer|demarre|demarrer)\b", before)),
                                   indefini=bool(re.search(r"\b(?:une?|des)\s*$", before)))
            if order is not None:
                return order
        if len(wanted) > 2 and wanted not in ("des", "les", "une", "ton", "tes", "ses") and len(wanted.split()) <= 4 and not PLUSIEURS.search(wanted):                        # nom écorché par la reconnaissance vocale : le plus ressemblant
            from .tools import system
            squashed = {system.squash(k): v for k, v in apps.items()}
            hit, score = system.match_app(wanted, squashed, cutoff=0.84)
            if hit and not _dans_un_mot(wanted, squashed[hit]) and not _en_trop(wanted, squashed[hit]):                                         # elle dit le nom compris : il entend si c'est le bon
                return Order("ouvrir", "ouvrir_application", {"nom": squashed[hit]}, f"J'ouvre {squashed[hit]}.",
                             background=True)
    if use_carte:
        m = SHOW.match(f)                                   # « montre-moi le dossier X », « va dans le dossier X »
        if m:
            order = _carte_resolve(orig[m.start("x"):m.end("x")], "ouvrir")
            if order is not None:
                return order
        m = SHOW_DOSSIER.match(f)                           # « montre-moi mes documents », « va dans téléchargement »
        if m:
            order = _carte_resolve(orig[m.start("x"):m.end("x")], "ouvrir")
            if order is not None and order.tool == "ouvrir_fichier" and os.path.isdir(str(order.args.get("chemin", ""))):
                return order
        m = CLOSE.match(f)                                  # « ferme Word », « ferme le dossier Téléchargements »
        if m and key(m.group("x")) not in NE_PAS_FERMER and not NEGATION.match(f):
            order = _carte_resolve(orig[m.start("x"):m.end("x")], "fermer")
            if order is not None:
                return order
            wanted = key(m.group("x"))
            if re.fullmatch(r"[a-z0-9]{3,5}", wanted) and wanted in _known_apps(config, shortcuts):     # « VLC », « OBS »
                return Order("fermer", "fermer_application", {"nom": wanted}, f"Je ferme {wanted.upper()}.", verbatim=True)
    return None


PLUSIEURS = re.compile(r"\b(?:et|puis|ensuite)\b")
NEGATION = re.compile(r"^\W*(?:(?:ne |n')?\w+ (?:pas|plus|jamais|rien)\b|ne |n')")
TETE_SURS = {"ouvrir", "machine", "gros_dossiers", "gros_fichiers", "heure", "date", "meteo", "calcul", "volume_haut",
             "volume_bas", "pause", "suivant", "precedent", "studio_ouvrir", "studio_suivi", "site", "volume_niveau",
             "reprendre", "repete"}


BAVARDAGE = set("je j'ai tu toi moi il elle on nous vous ils ca c'est deja meme parce alors bon euh ben bah "
                "donc mais puis apres enfin genre quoi voila tiens attends regarde ecoute ah oh hein".split())
# pas « la » (article), ni « et », « pour », « de » : « ouvre Word et Excel », « le navigateur de la maison »


def match_tete(text: str, config: dict, shortcuts=None, now=None) -> Order | None:
    """0.44 : l'ordre reconnu en TÊTE de phrase quand la suite est du bavardage de la pièce collé par la
    transcription (vu le 20/12 : « ouvre mes téléchargements déjà tout ce que je crée dans mes projets… »).
    Phrase entière d'abord ; sinon les débuts de phrase, du plus long au plus court (2 mots au moins), et seulement
    pour des ordres sans risque (ouvrir, afficher, heure, volume…)."""
    order = match(text, config, shortcuts, now)
    return order if order is not None else _tete(text, config, shortcuts, now)[0]


def _tete(text: str, config: dict, shortcuts=None, now=None, carte=None) -> tuple[Order | None, str]:
    """(ordre reconnu en tête, suite laissée de côté)."""
    words = " ".join(str(text or "").replace("’", "'").split()).split(" ")
    if len(words) < 4:
        return None, ""
    for k in range(min(len(words) - 1, 9), 1, -1):
        nxt = fold(words[k]).strip(" ,;:.")
        if not (words[k - 1].endswith((",", ";", ":")) or nxt in BAVARDAGE):
            continue                                    # « ouvre le navigateur habituel… » : la suite fait partie de l'ordre
        head, tail = " ".join(words[:k]).rstrip(" ,;:"), " ".join(words[k:])
        if k < 3 and fold(head).startswith("quel"):
            continue                                    # « quelle heure | tu veux manger ? » : la question n'est pas finie
        o = match(head, config, shortcuts, now, carte)
        if o is not None and o.kind in TETE_SURS and not _precise(o, tail):
            return o, tail
    return None, ""


def _precise(order: Order, tail: str) -> bool:
    """La suite change-t-elle l'ordre ? « Quelle heure il est | à New York », « ouvre Chrome | mais en navigation privée »."""
    if re.match(r"(?:mais |puis |alors )?(?:en|avec|sans|pas|apres avoir|avant de|seulement|uniquement|dans|sur)\b", fold(tail)):
        return True
    if order.kind == "repete":                              # « tu disais | quoi à Paul ? »
        return fold(tail).startswith("quoi ")
    return order.kind in ("heure", "date", "meteo") and bool(
        re.search(rf"\b(?:demain|hier|semaine|week end|{_J}|\d+)\b", fold(tail)) or re.search(r"\b(?:à|au|en) [A-ZÉ]", tail))


@dataclass
class Suite:
    """Ce qui est fait sur place, dans l'ordre, et ce qui reste pour le cerveau."""
    ordres: list
    textes: list                        # le morceau de phrase de chaque ordre
    reste: str = ""                     # à confier au cerveau
    ignore: str = ""                    # bavardage laissé de côté (noté, jamais perdu en silence)


_COUPE = re.compile(r"\s*[,;:.!?]+\s+(?:(?:et puis|et|puis|ensuite|apres|alors)\b[ ,]*)*|"
                    r"\s+(?:et puis|et ensuite|et apres|et|puis|ensuite)\s+(?:(?:ensuite|apres)\s+)?")
_CORRIGE = re.compile(r"(?<=\w)(?:[ ,.;!]+(?:euh+|ah|enfin))*[ ,.;!]+(?:non(?! mais\b| plus\b)|pardon|plutot|je (?:veux|voulais) dire)\b[ ,.;!]+(?=\w)")
_PAS_ORDRE = re.compile(r"^(?:regarde|ecoute|attends|tiens|viens|laisse|reste|reviens|dis donc|fais voir|fais gaffe|fais attention|"
                        r"mets (?:ton|ta|tes) |prends (?:ton|ta|tes) |va (?!sur|dans|voir|chercher))"
                        r"(?!.*\b(?:sur internet|sur google|mes mails|la meteo|l'agenda)\b)")
_SOUHAIT = re.compile(r"^(?:(?:je voudrais|j'aimerais|je veux)\b(?! dire)|(?:est ce que )?(?:tu peux|tu pourrais|peux tu|pourrais tu)\b|"
                      r"(?:il faut|faut|il faudrait) que tu\b)")
_INTERROGE = re.compile(r"^(?:est ce que|qu'est ce|quel|quelle|quels|quelles|combien|comment|pourquoi|qui|ou|quand|c'est quoi|il y a)\b")


_SUITE_VERBES = set("achete paie paye connecte inscris filtre remplis publie poste partage abonne commence telephone signe valide "
                    "efface modifie insere centre convertis".split())


def demande(tail: str) -> bool:
    """Cette suite de phrase est-elle une vraie demande (à garder), ou du bavardage de la pièce ?"""
    f = fold(debut(tail))
    if _SOUHAIT.match(f) or ("?" in tail and _INTERROGE.match(f)):
        return True
    w = re.match(r"[a-z]+", f)
    return bool(w and (w[0] in VERBS or w[0] in _SUITE_VERBES or (w[0] in FORMES and not w[0].endswith("er"))) and not _PAS_ORDRE.match(f)
                and len(f.split()) >= 2)


def enchainer(text: str, config: dict, shortcuts=None, now=None, carte: bool | None = None) -> Suite | None:
    """0.45 : « ouvre Word et Excel », « monte le son puis lance Spotify », « ouvre Word, écris une lettre » : tous les
    ordres directs dans l'ordre, le reste pour le cerveau. None : toute la phrase au cerveau."""
    orig = " ".join(str(text or "").replace("’", "'").split())
    if not orig or len(orig) > 400:
        return None
    essai = lambda t: match(t, config, shortcuts, now, carte)                       # noqa: E731
    if _CORRIGE.search(fold(orig)) and essai(orig) is None:
        return None                                         # « ouvre Chrome, non, Word » : il se reprend, au cerveau
    got = _couper(orig, essai)
    if got is not None and not got.ordres:
        return None                                         # à confier en entier (« va sur YouTube et mets… »)
    if got is None:
        o, tail = _tete(orig, config, shortcuts, now, carte)
        if o is None:
            return None
        got = Suite([o], [orig[:len(orig) - len(tail)].rstrip(" ,;:")], *((tail, "") if demande(tail) else ("", tail)))
    ordres, textes = [], []
    for o, t in zip(got.ordres, got.textes):                # « c'est trop fort, baisse le son » : une seule fois
        if not ordres or (o.kind, o.args) != (ordres[-1].kind, ordres[-1].args):
            ordres.append(o)
            textes.append(t)
    return Suite(ordres, textes, got.reste, got.ignore)


def _couper(text: str, essai, verbe: str = "", fond: int = 0) -> Suite | None:
    f = fold(text)
    o = essai(text)
    if o is not None and not (verbe and o.kind == "procedure"):
        if o.kind == "retenir":                             # « note que Paul arrive | et monte le son »
            for sep in reversed(list(_COUPE.finditer(f))):
                o1, o2 = essai(text[:sep.start()]), essai(text[sep.end():])
                if o2 is not None and o2.kind != "date" and o1 is not None and o1.kind == o.kind:
                    return Suite([o1, o2], [text[:sep.start()], text[sep.end():]])
        return Suite([o], [text])
    if verbe and not re.match(rf"{_ORDRE}\b", f):           # « ouvre Word | et Excel » : le verbe vaut pour les deux
        o = essai(f"{verbe} {text}")
        if o is not None and o.kind in ("ouvrir", "site", "fermer"):
            return Suite([o], [f"{verbe} {text}"])
    if fond > 6:
        return None
    for sep in reversed(list(_COUPE.finditer(f))):          # la plus longue tête d'abord
        head, tail = text[:sep.start()].strip(), text[sep.end():].strip()
        if len(head) < 3 or len(tail) < 2:
            continue
        o = essai(head)
        if o is None and verbe and not re.match(rf"{_ORDRE}\b", fold(head)):
            head = f"{verbe} {head}"
            o = essai(head)
            o = o if o is not None and o.kind in ("ouvrir", "site", "fermer") else None
        if o is None:
            continue
        if o.kind == "site":
            fusion = _sur_ce_site(head, o, tail, essai, fond)
            if fusion is not None:
                return fusion
        v2 = {"ouvrir": "ouvre", "site": "ouvre", "fermer": "ferme"}.get(o.kind, "")
        suite = _couper(tail, essai, v2, fond + 1)
        if suite is not None and not suite.ordres:          # la suite est d'un bloc, pour le cerveau
            return Suite([o], [head], reste=tail)
        if suite is not None:
            return Suite([o] + suite.ordres, [head] + suite.textes, suite.reste, suite.ignore)
        if demande(tail):
            return Suite([o], [head], reste=tail)
        if o.kind in TETE_SURS and not _precise(o, tail):
            return Suite([o], [head], ignore=tail)
    return None


def _sur_ce_site(head: str, o: Order, tail: str, essai, fond: int) -> Suite | None:
    """« va sur Leboncoin | et cherche un vélo » : une seule recherche, sur ce site. Suite vide : au cerveau, en entier."""
    m = re.match(r"(?:cherche|recherche|trouve|tape)(?: moi)? (?P<x>.+)", fold(nettoyer(tail)))
    nom = next((n for n, x in SITES.items() if x[1] == o.args.get("url") or x[0] in o.reply), "")
    if m and o.args.get("url") == SITES["google"][1] and "google" not in fold(head):    # « va sur internet et cherche… » : une question
        return Suite([], [])
    if m and nom and SITES[nom][2]:
        dit = nettoyer(tail)
        x, apres = dit[m.start("x"):].strip(" .!?"), ""
        for sep in _COUPE.finditer(fold(x)):                # « … cherche un vélo et monte le son »
            if demande(x[sep.end():]):
                x, apres = x[:sep.start()], x[sep.end():]
                break
        r = _recherche(x, nom)
        if r is not None:
            un = Suite([r], [f"{head} et cherche {x}"])
            if not apres:
                return un
            suite = _couper(apres, essai, "", fond + 1)
            return (Suite([r] + suite.ordres, un.textes + suite.textes, suite.reste, suite.ignore)
                    if suite is not None and suite.ordres else Suite([r], un.textes, reste=apres))
    if re.match(r"(?:mets|joue|lance|lis|regarde)(?: moi)? (?!le son|le volume|pause|en )", fold(nettoyer(tail))) and nom in (
            "youtube", "spotify", "deezer", "netflix", "twitch", "arte"):
        o2 = essai(f"{nettoyer(tail).strip(' .!?')} sur {SITES[nom][0]}")
        return Suite([o2], [f"{head} et {tail}"]) if o2 is not None else Suite([], [])
    return None


NE_PAS_FERMER = {"projet", "le projet", "programme", "logiciel", "fenetre", "la fenetre", "porte", "session", "tout",
                 "ta gueule", "la", "toi", "video", "film", "episode", "musique", "chanson", "photo", "image", "lecteur"}


def _dans_un_mot(dit: str, nom: str) -> bool:
    """« Photoshop » n'est pas « Photos » : le nom trouvé n'est qu'un bout d'un mot plus long."""
    a, b = key(dit).replace(" ", ""), key(nom).replace(" ", "")
    return b in a and len(a) - len(b) > 1 and not re.search(rf"\b{re.escape(key(nom))}\b", key(dit))


_VIDES = set("le la les l un une du de des mon ma mes moi microsoft google app appli application logiciel navigateur web programme jeu "
             "desktop studio media player s il te plait stp vite la ici maintenant donc voir aussi bien juste d j".split())


def _en_trop(dit: str, nom: str) -> bool:
    """« Word lettre maman », « le studio de musculation » : le nom est là en entier, avec autre chose. Au cerveau."""
    a, b = set(key(dit).split()), set(key(nom).split()) - {"le", "la", "les", "l", "mon", "ma"}
    return bool(b and b <= a and a - b - _VIDES)


def _carte_order(e: dict, action: str = "ouvrir", learn: str = "") -> Order | None:
    from . import carte_pc
    if action == "fermer" and e["genre"] == "fichier":
        return None
    tool, args = carte_pc.commande(e, action)

    def after() -> None:
        carte_pc.noter_usage(e["chemin"])
        if learn:                                           # « lequel ? » → réponse retenue comme surnom
            carte_pc.apprendre_alias(learn, e["chemin"], e["genre"])
            carte_pc.vider_choix()
    verb = "J'ouvre" if action == "ouvrir" else "Je ferme"
    return Order("ouvrir" if action == "ouvrir" else "fermer", tool, args, f"{verb} {e['nom']}.",
                 background=e["genre"] == "app" and action == "ouvrir", apres=after,
                 verbatim=action == "fermer")               # 0.45 : l'outil dit s'il est fermé, ou s'il demande d'enregistrer


def _carte_resolve(said: str, action: str, lancer: bool = False, indefini: bool = False) -> Order | None:
    """Un candidat clair : l'ordre ; plusieurs proches : « lequel ? » et l'encadré de choix ; sinon None."""
    from . import carte_pc
    said = said.strip(" .!?,")
    genre = carte_pc.genre_demande(said)
    if not said or len(said.split()) > 6:
        return None
    if PLUSIEURS.search(fold(said)) and not any(key(e["nom"]) == key(said) for e in carte_pc.carte()):
        return None                                         # « Word et Excel » : deux noms, pas un nom écorché
    r = carte_pc.resoudre(said, genre, prefere="" if genre else "app")
    sec = re.sub(r"(?i)(?<=\w) (?:de la |de l'|du |des |de |d'|à la |au )", " ", said)
    if not r["items"] and sec != said:                      # « la facture du garage » → « facture garage »
        r = carte_pc.resoudre(sec, genre, prefere="" if genre else "app")
    items = [e for e in r["items"] if not _dans_un_mot(said, e["nom"]) and not (e["genre"] == "app" and _en_trop(said, e["nom"]))]
    if not genre:                                           # « lance la musique », « ouvre une image » : pas un dossier
        if lancer or indefini:
            items = [e for e in items if e["genre"] == "app"]
    if not items:
        return None
    if r["etat"] == "un" or len(items) == 1:
        if r["etat"] != "un" and r["scores"][0] < carte_pc.AGIR:
            return None
        return _carte_order(items[0], action)
    if action == "fermer":
        return None
    from . import habitudes
    e = habitudes.departager(items)                         # 0.45 : celui qu'il ouvre toujours, sans poser la question
    if e is not None:
        return _carte_order(e, action)
    return Order("choix", reply=carte_pc.question(items),
                 apres=lambda: carte_pc.proposer(items, carte_pc.normaliser(said), action))


def _choice_order(orig: str, f: str) -> Order | None:
    from . import carte_pc
    if not carte_pc.choix_actif() or len(f.split()) > 7:
        return None
    if re.fullmatch(r"\W*(?:non,? )?(?:aucun|aucune|ni l'un ni l'autre|aucun des deux|laisse tomber|annule|non merci|rien|"
                    r"aucun d'eux|c'est pas ca)\W*", f):
        return Order("choix_annule", reply="D'accord.", apres=carte_pc.vider_choix)
    e = carte_pc.choisir(orig)
    if e is None:
        return None
    return _carte_order(e, carte_pc.choix["action"], learn=carte_pc.choix["texte"] or "-")


PAS_UNE_VILLE = set("et ou la mon ma mes ce cet cette ici chez maison plage mer cote montagne marine agricole france monde "
                    "agenda semaine demain vacances ski route quoi que qui samedi dimanche".split())


def _quand(q: str) -> str:
    """« de demain matin » → demain ; « ce week end » → week-end ; « samedi » → samedi."""
    jour = re.search(rf"\b(?:{_J})\b", q)
    return ("après-demain" if "apres demain" in q else "demain" if "demain" in q else "week-end" if "week" in q
            else "semaine" if "semaine" in q else jour[0] if jour else "aujourd'hui") + (" prochain" if "prochain" in q else "")


def _meteo_order(g: dict, f: str, orig: str) -> Order | None:
    from .tools.encadres import ville_par_defaut
    if re.match(r"\W*(?:est ce qu')?il (?:pleut|neige|va|fait (?:beau|froid|chaud|moche|bon)|fera (?:beau|froid|chaud|moche|bon))", f) \
            and "?" not in orig and "est ce qu" not in f:
        return None                                         # « il pleut encore » : il le constate, il ne demande rien
    p, ville = fold(g.get("p") or ""), (g.get("ville") or g.get("ville2") or "").strip()
    if ville:
        if set(key(ville).split()) & PAS_UNE_VILLE or p == "en":
            return None
        if p not in ("a", "au", "aux", "du cote de") and not ville[:1].isupper():
            return None                                     # « météo agricole », « la météo de nos voisins »
        ville = {"au": "Le ", "aux": "Les "}.get(p, "") + ville
    ville = ville or ville_par_defaut()
    if not ville:
        return None                                         # sans ville : le cerveau la demandera
    q = " ".join(fold(g.get(k) or "") for k in ("q", "q2", "q3"))
    return Order("meteo", "encadre_meteo", {"ville": ville, "quand": _quand(q)}, "", dire=True)


# --------------------------------------------------------------------------- sites, recherches (0.45)
def _site(x: str, tolerant: bool = False) -> str:
    """« le bon coin », « site de Leboncoin », « YouTube » → clé de SITES, ou vide."""
    k = re.sub(r"^(?:(?:le |la )?(?:site|page)(?: web| internet)? (?:de la |de l'|des |du |de |d')?)", "", fold(x).strip(" .!?"))
    k = re.sub(r"[^a-z0-9+]", "", k)
    for c in (k, re.sub(r"^(?:les|le|la|l)", "", k)):
        if c in SITES:
            return c
    if tolerant and len(k) >= 6:
        import difflib
        return next(iter(difflib.get_close_matches(k, SITES, 1, 0.87)), "")
    return ""


def _site_order(orig: str, f: str, config: dict, shortcuts=None) -> Order | None:
    m = GO.match(f) or OPEN.match(f) or re.match(rf"^\W*{v('affiche', 'montre')}(?: moi)? (?P<x>[^,]{{2,40}}?)[\s.!?]*$", f)
    if m is None or NEGATION.match(f):
        return None
    nom = next(k for k, val in m.groupdict().items() if val)
    x = orig[m.start(nom):m.end(nom)].strip(" .!?")
    va = m.re is GO or bool(re.match(r"(?:site|page)\b", fold(x)))
    d = re.fullmatch(r"(?:(?:le )?site (?:de )?)?((?:www\.)?[a-z0-9]+(?:[ .-][a-z0-9]+)*?)(?:\.| point )(fr|com|org|net|io|eu|be|ch|ca|info|tv)", x.lower())
    if d and not re.match(r"(?:le |la |mon |ma )?(?:fichier|dossier|document|script|page|image|photo|video)\b", fold(x)):       # « va sur lemonde.fr », « marinetraffic point com »
        adresse = d[1].replace(" point ", ".").replace(" ", "") + "." + d[2]
        return Order("site", "ouvrir_url", {"url": "https://" + adresse}, f"J'ouvre {adresse}.")
    nom = _site(x, tolerant=va)
    if not nom or (SITES[nom][3] and _installe(nom, shortcuts)):
        return None                                         # inconnu, ou le logiciel installé passe devant
    label, url, _, _ = SITES[nom]
    regle = str({key(k).replace(" ", ""): u for k, u in (config.get("applications") or {}).items()}.get(nom, ""))
    return Order("site", "ouvrir_url", {"url": regle if regle.startswith("http") else url}, f"J'ouvre {label}.")


def _recherche(x: str, site: str) -> Order | None:
    """Une recherche ouverte dans le navigateur, sur ce site (clé de SITES)."""
    if not x or len(x) > 100 or not site or not SITES[site][2]:
        return None
    if re.search(r"\b(?:et|ou|puis)$", fold(x)):
        return None                                         # « … sur Leroy Merlin et | sur Amazon » : deux sites
    if re.search(r"\b(?:e? ?mails?|courriels?|courrier|factures?|documents?|fichiers?|mes|mon|ma|que j'ai|que je)\b", fold(x)):
        return None                                         # « cherche le mail de Claire… » : dans ses affaires, pas là
    label, _, cherche, _ = SITES[site]
    dit = f"J'ouvre la recherche « {x} » sur {label}."
    if cherche in NAVIGATEUR:
        return Order("recherche_web", "recherche_navigateur", {"requete": x, "site": cherche}, dit)
    from urllib.parse import quote_plus
    return Order("recherche_web", "ouvrir_url", {"url": cherche.replace("{}", quote_plus(x))}, dit)


# --------------------------------------------------------------------------- rappels, réveils, dates, calculs (0.45)
RAPPEL = re.compile(r"^\W*(?:rappelle(?:r)? moi|(?:pense|penses|n'oublie pas) (?:a|de) me rappeler|(?:mets|programme|fais|ajoute|cree)(?: moi)? un rappel)\b[ ,]*")
PAS_RAPPEL = re.compile(r"^(?:au (?:telephone|bureau|travail|numero)|sur (?:mon|le)|ce qu'|le nom|le numero|l'adresse|la date|le code|le mot de passe|ce que|comment|pourquoi|ou|quand|combien|qui|quoi|quel|si|"
                        r"a quelle heure)\b")


def _tutoie(x: str) -> str | None:
    """« appeler ma mère » → « appeler ta mère » ; None s'il reste du « je » (à reformuler par le cerveau)."""
    x = re.sub(r"(?i)\b(mon|ma|mes)\b", lambda m: "t" + m[1][1:].lower(), x)
    return None if FIRST_PERSON.search(fold(x)) else x


def _colle(x: str) -> bool:
    """Un deuxième ordre est-il pris dans ce message ? « les pâtes | et baisse le son », « … | et un autre de 10 minutes »."""
    f = fold(x)
    for sep in _COUPE.finditer(f):
        w = re.match(r"[a-z]+", f[sep.end():])
        if w and w[0] in VERBS and w[0] not in ("reste", "va") and " " in f[sep.end():].strip():
            return True
    return bool(re.search(rf"\bet (?:une? (?:autre|deuxieme|minuteur|rappel|reveil)|{DURATION}\b)", f))


def _jour_heure(jour: str, heure: str, now, reveil: bool = False) -> tuple[dt.datetime, bool] | None:
    """(instant, aujourd'hui ?) d'un rappel ou d'un réveil ; heure vide : une heure raisonnable du moment dit."""
    from .tools.horloge import jour_dit
    t = _dt(now)
    d, moment = (jour_dit(fold(jour), t.date()) or (None, "")) if jour else (t.date(), "")
    if d is None:
        return None
    if heure:
        fh = " ".join(fold(heure).split())
        base = re.sub(r" (?:du matin|du soir|de l'apres midi|pile|precises?)$", "", fh)
        hm = _heure_brute(base)
        if hm is None:
            return None
        h, mn = hm
        if base.startswith(("midi", "minuit")) or h == 0:
            if h in (0, 23) and moment == "soir" and base.startswith("minuit"):     # « ce soir à minuit » : la nuit qui vient
                d += dt.timedelta(days=1 if h == 0 else 0)
        elif h < 12 and ("du soir" in fh or "de l'apres midi" in fh or moment in ("soir", "apres midi")):
            h += 12
        elif not reveil and not moment and "du matin" not in fh:
            if not jour:                                    # « à 3 heures » dit à 14 h : 15 h
                h, mn = heure_texte(base, now) or (h, mn)
            elif 1 <= h <= 6:                               # « demain à 3 heures » : l'après-midi
                h += 12
    else:
        h, mn = {"matin": 9, "midi": 12, "apres midi": 15, "soir": 20}.get(moment, 9), 0
    quand_ = dt.datetime.combine(d, dt.time(h, mn))
    if quand_ <= t:
        if jour:
            return None                                     # déjà passé : le cerveau demandera
        quand_ += dt.timedelta(days=1)
    return quand_, quand_.date() == t.date()


def _rappel_order(orig: str, f: str, now) -> Order | None:
    """« rappelle-moi demain à 9 heures d'appeler Paul », « rappelle-moi de sortir les poubelles ce soir »."""
    m = RAPPEL.match(f)
    if not m:
        return None
    x = re.sub(r"(?i)(?:[ ,]*(?:s'il te plaît|s'il te plait|stp|merci|jarvis))*[ .!?]*$", "", orig[m.end():])
    jour = heure = ""
    for _ in range(3):                                      # l'heure et le jour, dits au début ou à la fin
        fx = fold(x)
        a = "(?:a |vers |pour )?" if jour else "(?:a|vers|pour) "       # « demain 10 heures »
        for motif, est_heure in ((rf"^{a}({HEURE_DITE})(?=[ ,]|$)[ ,]*", True), (rf"^(?:pour )?({JOUR})(?=[ ,]|$)[ ,]*", False),
                                 (rf"[ ,]+{a}({HEURE_DITE})$", True), (rf"(?<!de)(?<!du)(?<!d')[ ,]+(?:pour )?({JOUR})$", False)):
            if (heure if est_heure else jour):
                continue
            c = re.search(motif, fx)
            if c:
                heure, jour = (x[c.start(1):c.end(1)], jour) if est_heure else (heure, x[c.start(1):c.end(1)])
                x = x[c.end():] if c.start() == 0 else x[:c.start()]
                break
    if not (heure or jour):
        return None
    x = x.strip(" ,:")
    fx = fold(x)
    if re.match(r"(?:le \d|\d|et |moins )", fx) or (not heure and re.search(rf"\b(?:a|vers|pour) {HEURE}(?=[ ,]|$)", fx)):
        return None                                         # « mardi le 29 à 8 h de… » : une heure dite n'est pas comprise
    if not re.match(r"(?:de|que|pour|a)\b|d'|qu'", fx) and re.search(r"\bqu(?:e|i|'on|'il|'elle)\b|\bdont\b", fx):
        return None                                         # « rappelle-moi le film qu'on a vu samedi » : une question
    x = re.sub(r"(?i)^(?:de |d'|que |qu'|pour )", "", x)
    x = _tutoie(x) if 2 < len(x) <= 100 and not PAS_RAPPEL.match(fold(x)) and not _colle(x) else None
    got = _jour_heure(jour, heure, now) if x else None
    if got is None:
        return None
    w, auj = got
    args = {"heure": f"{w:%H:%M}", "message": f"Rappel : {x}."}
    if jour and not auj:
        args["jour"] = f"{w:%Y-%m-%d}"
    from .tools.horloge import dire_jour
    return Order("rappel_heure", "rappel", args, f"Je te le rappelle {dire_jour(w.date(), _dt(now).date()) + ' ' if not auj else ''}"
                                                 f"à {w.hour} h {w.minute:02d}.")


def _dt(now) -> dt.datetime:
    return dt.datetime(*now[:6]) if now else dt.datetime.now()


def _utc(now) -> dt.datetime:
    if now is None:
        return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    from .tools import horloge                              # heure donnée par les essais : celle de Paris
    t = _dt(now)
    return t - dt.timedelta(minutes=horloge._decalage(60, "eu", t - dt.timedelta(hours=1)))


def _nombre(x: str) -> float | None:
    x = x.strip()
    try:
        return float(x.replace(" ", "").replace(",", "."))
    except ValueError:
        return number(x)


_N = rf"(?:\d{{1,3}}(?: \d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?|(?:{_WORD})(?:\s+(?:et\s+)?(?:{_WORD}))*)"
_OP = {"fois": "*", "x": "*", "×": "*", "*": "*", "multiplie par": "*", "plus": "+", "+": "+", "moins": "-", "divise par": "/",
       "sur": "/", "/": "/", "÷": "/"}
_OPS = "|".join(re.escape(o) for o in sorted(_OP, key=len, reverse=True))


def calcul(texte: str, prefixe: bool) -> float | None:
    """« 17 fois 23 », « 20 % de 350 », « 1250 plus 20 % de TVA », « la racine carrée de 144 ». None : pas un calcul."""
    texte = re.sub(r"\s*[-−–]\s*(?=[\d,.])", " moins ", texte) if prefixe else re.sub(r"\s+[-−–]\s+(?=\d)", " moins ", texte)
    if re.search(r"[-−–](?=\d)", texte):                    # « 06-12-34 » : un numéro, une date
        return None
    t = " ".join(fold(texte).strip(" .!?=").split())
    t = re.sub(r"(?:(?<=%)|(?<=cent)) de (?:tva|remise|reduction|taxes?|hausse|augmentation)$", "", t)
    t = re.sub(r" (?:euros?|ca fait combien|egale?)$", "", t)
    m = re.fullmatch(rf"({_N}) ?(?:%|pour ?cent) (?:de |d'|sur )({_N})", t)
    if m:
        a, b = _nombre(m[1]), _nombre(m[2])
        return None if a is None or b is None else a * b / 100
    m = re.fullmatch(rf"({_N}) (plus|\+|moins|avec) ({_N}) ?(?:%|pour ?cent)", t)
    if m:
        a, b = _nombre(m[1]), _nombre(m[3])
        return None if a is None or b is None else a * (1 + (-b if m[2] == "moins" else b) / 100)
    m = re.fullmatch(rf"(?:la )?(racine(?: carree)?|le carre|la moitie|moitie|le double|le triple|le tiers|le quart) (?:de |d')({_N})", t)
    if m:
        a = _nombre(m[2])
        if a is None:
            return None
        return {"racine": a ** 0.5, "le carre": a * a, "le double": 2 * a, "le triple": 3 * a, "le tiers": a / 3,
                "le quart": a / 4}.get("racine" if m[1].startswith("racine") else m[1], a / 2)
    m = re.fullmatch(rf"({_N}) au carre", t)
    if m:
        a = _nombre(m[1])
        return None if a is None else a * a
    if not re.fullmatch(rf"{_N}(?: ?(?:{_OPS}) ?{_N})+", t) or (not prefixe and " sur " in t):
        return None
    expr, i = "", 0
    for c in re.finditer(rf"({_N}) ?({_OPS})?", t):
        a = _nombre(c[1])
        if a is None or t[i:c.start()].strip():
            return None
        expr, i = expr + repr(float(a)) + (_OP[c[2]] if c[2] else ""), c.end()
    import ast
    from .tools.calcul import _eval
    try:
        return float(_eval(ast.parse(expr, mode="eval")))
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError):
        return None


def _dire_mails(text: str) -> str:
    """La liste de lire_emails en une phrase : qui, et de quoi. Le contenu reste à demander."""
    if not text.startswith("["):
        return "Aucun nouveau mail." if text.startswith("Aucun") else text[:200]
    items = re.findall(r"^\[\w+\] De : (.*)\nSujet : (.*)$", text, re.M)
    qui = lambda d: re.sub(r"\s*<[^>]*>|[\"']", "", d).strip() or d.strip("<> ")      # noqa: E731
    dits = [f"{qui(d)}, « {' '.join(s_.split())[:70]} »" for d, s_ in items[:5]]
    if not dits:
        return "Je n'arrive pas à lire la liste des mails."
    return (f"{len(items)} mails : " if len(items) > 1 else "Un mail : ") + " ; ".join(dits) + "."


LACHES = {"calcul", "repete", "continue", "rappel_reste", "rappel_annuler", "reveil", "mails", "heure", "date", "annee", "eteindre",
          "redemarrer", "alim_annuler", "reprendre", "son_remis", "agenda_voir", "recherche_web"}


def _outil_action(outil: str, voulues: tuple, sinon: str) -> str:
    """L'action de l'outil volume ou média : celle qui fixe l'état si elle existe, sinon la touche (bascule)."""
    from .tools.registry import TOOLS
    t = TOOLS.get(outil)
    permises = ((t.params.get("action") or {}).get("enum") or []) if t else []
    return next((a for a in voulues if a in permises), sinon)


def _parle_order(kind: str, g: dict, f: str, orig: str, now, config: dict) -> Order | None:
    """Ordres et questions simples de la 0.45. None : les règles suivantes, puis le cerveau."""
    from .tools import horloge
    pris = lambda *noms: next((g[n] for n in noms if g.get(n)), "")                  # noqa: E731
    t = _dt(now)
    if kind == "calcul":
        x = pris("x")
        r = calcul(x, prefixe=len(key(pris("t"))) > len(key(x)))
        if r is None:
            return None
        rond = round(r, 2)
        txt = (f"{rond:.0f}" if rond == round(rond) else f"{rond:.2f}".rstrip("0").replace(".", ",")).replace("-", "moins ")
        return Order(kind, reply=f"Ça fait {'environ ' if abs(rond - r) > 1e-9 else ''}{txt}.")
    if kind in ("repete", "continue"):
        from .tools.registry import runtime
        import sys
        coeur = sys.modules.get(f"{__package__}.core")
        dit = str((getattr(coeur, "DERNIERE", None) or {}).get("dit") or "")
        if not dit or (kind == "continue" and not getattr(runtime.core, "coupee", False)):
            return None                                     # rien à redire, ou une vraie suite à écrire : le cerveau
        return Order(kind, reply=dit)
    if kind == "heure":
        lieu, prep = pris("ville"), pris("p")
        if key(lieu) in ("la reunion", "reunion") and fold(prep) == "de":
            return None                                     # « l'heure de la réunion » : un rendez-vous, pas une île
        if not lieu:
            return Order(kind, reply=f"Il est {horloge.dire_heure(t.hour, t.minute)}.")
        la = horloge.heure_ailleurs(re.sub(r"^la ", "", key(lieu)), _utc(now))
        if la is None:
            return None                                     # « à la gare », ville inconnue : au cerveau
        jour = {1: ", on est déjà " + JOURS[la.weekday()], -1: ", on est encore " + JOURS[la.weekday()]}.get((la.date() - t.date()).days, "")
        prep, lieu = "à" if fold(prep) in ("de", "") else prep, "La Réunion" if key(lieu) == "la reunion" else lieu
        return Order(kind, reply=f"{prep[:1].upper() + prep[1:]} {lieu[:1].upper() + lieu[1:]}, il est {horloge.dire_heure(la.hour, la.minute)}{jour}.")
    if kind == "annee":
        return Order("date", reply=f"Nous sommes en {t.year}.")
    if kind == "date":
        j = fold(pris("j", "j2", "j3", "j4", "j5")).strip()
        if j in ("", "aujourd'hui"):
            d, tete = t.date(), "Nous sommes le"
        elif j in ("hier", "avant hier"):
            d = t.date() - dt.timedelta(days=1 if j == "hier" else 2)
            tete = "Hier, c'était le" if j == "hier" else "Avant-hier, c'était le"
        else:
            got = horloge.jour_dit(j, t.date())
            if got is None:
                return None
            d = got[0]
            dit = horloge.dire_jour(d, t.date())
            tete = f"{dit[:1].upper() + dit[1:]}, ce sera le" if str(d.day) not in dit and "1er" not in dit else "Ce sera le"
        return Order(kind, reply=f"{tete} {JOURS[d.weekday()]} {'1er' if d.day == 1 else d.day} {MOIS[d.month - 1]}"
                                 f"{f' {d.year}' if d.year != t.year else ''}.")
    if kind == "reveil":
        got = _jour_heure(pris("j", "j2", "j3", "j4"), pris("h", "h2"), now, reveil=True)
        if got is None:
            return None
        w, auj = got
        a = horloge.dire_heure(w.hour, w.minute)
        return Order(kind, "rappel", {"heure": f"{w:%H:%M}", "message": f"Réveil : il est {a}.", "jour": f"{w:%Y-%m-%d}"},
                     f"Réveil mis {'' if auj else horloge.dire_jour(w.date(), t.date()) + ' '}à {a}.")
    if kind == "rappel_annuler":
        q = fold(pris("q")).rstrip("s")
        q = {"chrono": "minuteur", "alarme": "reveil"}.get(q, q)
        x = pris("x")
        tous = bool(g.get("tous")) or fold(pris("q")).endswith("s")
        quoi = key(re.sub(r"(?i)^(?:le |la |les |l')", "", x)) if x else (f"tous {q}s" if tous else q)
        return Order(kind, "gerer_rappels", {"action": "annuler", "quoi": quoi}, "", verbatim=True)
    if kind == "rappel_reste":
        precis = fold(pris("x", "x2"))
        if not precis and not horloge.en_attente():
            return None                                     # rien en cours : il parle d'autre chose
        quoi = next((q for q in ("minuteur", "reveil", "rappel") if q in precis), "minuteur" if "chrono" in precis else "")
        return Order(kind, "gerer_rappels", {"action": "reste", "quoi": quoi}, "", verbatim=True)
    if kind in ("eteindre", "redemarrer"):
        if ("la machine" in f and not re.search(r"\bre?demarre", f)) or re.search(r"\b(?:le|mon) portable\b", f):
            return None                                     # la machine à laver ? son téléphone ?
        s_ = seconds(" ".join(fold(pris("d")).split())) if g.get("d") else 0
        if s_ is None or s_ > 12 * 3600:
            return None
        minutes = round(s_ / 60)
        dans = f" dans {_say_duration(minutes * 60)}" if minutes else ""
        verbe = "J'éteins" if kind == "eteindre" else "Je redémarre"
        return Order(kind, "alimentation", {"action": kind, **({"minutes": minutes} if minutes else {})},
                     f"{verbe} le PC{dans or ' dans 30 secondes'}. Dis « annule l'extinction » pour l'arrêter.",
                     confirmer=f"{verbe} le PC{dans} ? Ce qui n'est pas enregistré sera perdu.")
    if kind == "alim_annuler":
        return Order(kind, "alimentation", {"action": "annuler"}, "D'accord, le PC reste allumé.")
    if kind == "reprendre":
        return Order(kind, "media", {"action": _outil_action("media", ("lecture", "lire", "reprendre", "play"), "lecture_pause")},
                     "Je relance la lecture.")
    if kind == "son_remis":                                 # sans action dédiée : monter d'un cran rend le son sous Windows,
        return Order(kind, "volume", {"action": _outil_action("volume", ("retablir", "remettre", "son", "rallumer"), "monter")},
                     "Le son est remis.")                   # alors que la touche muet, une bascule, pourrait le couper
    if kind == "mails":
        if g.get("n2") and "?" not in orig and "est ce que" not in f and "ai je" not in f:
            return None                                     # « j'ai des mails » : une remarque
        neufs = bool(g.get("n2") or g.get("n")) or "non lu" in f
        return Order(kind, "lire_emails", {"nombre": 5, **({"non_lus_seulement": True} if neufs else {})}, "", dit=_dire_mails)
    if kind == "agenda_voir":
        if re.match(r"\W*j'ai (?:un|des|quelque)", f) and "?" not in orig:
            return None
        quand_ = "demain" if "demain" in f else "semaine" if "semaine" in f else "aujourd'hui"
        return Order(kind, "encadre_agenda", {"quand": quand_}, "", dire=True)
    if kind == "recherche_web":
        x = pris("x", "x2", "x3", "x4", "x5")
        site = _site(pris("s", "s2", "s4", "s5")) if not g.get("x3") else _site(re.sub(r"^\s*(?:sur )?", "", pris("g"))) or "google"
        if g.get("x3") and not g.get("g") and re.search(r"\bresultats? (?:de|sur|pour) (?:la |le |les |l'|mes |mon |ma )", f) and "recherche" not in f:
            return None                                     # « montre-moi les résultats de l'analyse » : pas une recherche
        if site and SITES[site][2] == "google" and re.match(r"(?:une? |des |les? )?(?:images?|photos?|logos?|fonds? d'ecran)\b", fold(x)):
            return _recherche(x, site)                      # des images se regardent
        if site and SITES[site][2] == "google" and not g.get("x3"):
            return None                                     # « cherche … sur internet » : il veut la réponse, pas un onglet
        return _recherche(x, site)
    return None


def _project_order(kind: str, g: dict, config: dict) -> Order | None:
    """Ordres sur les projets. reply='' : la réponse de l'outil est dite telle quelle (première ligne)."""
    from . import projets
    if not (config.get("projets") or {}).get("actif", True):
        return None
    action = kind[len("projet_"):]
    if action == "liste":
        return Order(kind, "projet", {"action": "liste"}, "", verbatim=True) if projets.listing() else None
    if action == "ouvrir":
        project = projets.find(g.get("x", ""))
        if project is None:
            return None
        return Order(kind, "projet", {"action": "ouvrir", "nom": project["nom"]}, "", verbatim=True)
    if action == "editeur":
        project = projets.find(g["x"]) if g.get("x") else projets.current(config)
        if project is None:
            return None
        return Order(kind, "projet", {"action": "editeur", "nom": project["nom"], "texte": g.get("e", "vs code")}, "",
                     verbatim=True)
    if projets.current(config, alive=action in ("lancer", "arreter", "tester", "annuler")) is None:
        return None
    return Order(kind, "projet", {"action": action}, "", verbatim=True)


def _voice_order(kind: str, config: dict) -> Order | None:
    voix = config.get("voix") or {}
    try:
        if kind in ("voix_fort", "voix_bas"):
            now_ = int(float(voix.get("volume", 100)))
            new = max(10, min(100, now_ + (20 if kind == "voix_fort" else -20)))
            if new == now_:
                return Order(kind, reply="Je suis déjà au maximum." if kind == "voix_fort" else "Je suis déjà au plus bas.")
            return Order(kind, "reglages", {"action": "changer", "reglage": "volume_voix", "valeur": str(new)},
                         "Je parle plus fort." if kind == "voix_fort" else "Je parle moins fort.")
        now_ = int(float(str(voix.get("tts_vitesse", "+0%")).replace("%", "").replace("+", "") or 0))
        new = max(-30, min(50, now_ + (12 if kind == "voix_vite" else -12)))
        if new == now_:
            return Order(kind, reply="Je ne peux pas aller plus vite." if kind == "voix_vite" else "Je ne peux pas aller plus lentement.")
        return Order(kind, "reglages", {"action": "changer", "reglage": "vitesse_voix", "valeur": str(new)},
                     "Je parle plus vite." if kind == "voix_vite" else "Je parle plus lentement.")
    except (TypeError, ValueError):
        return None


def _build(kind: str, g: dict, f: str, m, now) -> Order | None:
    if kind == "profil":
        return None                                         # traité dans match() : il faut la configuration
    if kind == "ressources_etat":
        return Order(kind, "ressources", {"action": "etat"}, "", verbatim=True)
    if kind == "ressources_liberer":
        return Order(kind, "ressources", {"action": "liberer"}, "", verbatim=True)
    if kind == "services_etat":
        return Order(kind, "services", {"action": "etat"}, "", verbatim=True)
    if kind == "services_relancer":
        return Order(kind, "services", {"action": "relancer"}, "", verbatim=True)
    if kind in ("maj_faire", "maj_etat", "maj_retour"):
        return Order(kind, "services", {"action": {"maj_faire": "mettre_a_jour", "maj_etat": "version", "maj_retour": "version_precedente"}[kind]},
                     "", verbatim=True)
    if kind in ("demarrage_oui", "demarrage_non"):
        return Order(kind, "services", {"action": "demarrage_windows", "actif": kind == "demarrage_oui"}, "", verbatim=True)
    if kind in ("muet_oui", "muet_non"):
        return Order(kind, "reglages", {"action": "changer", "reglage": "muet",
                                        "valeur": "oui" if kind == "muet_oui" else "non"}, "", verbatim=True)
    if kind.startswith("studio_"):
        return _studio_order(kind, g)
    if kind == "machine_ram":
        return Order("machine", "encadre_machine", {}, "")
    if kind == "gros_dossiers":
        n = number(fold(g.get("n", ""))) if g.get("n") else 5
        if n is None or not 1 <= n <= 25:
            return None
        return Order(kind, "plus_gros_dossiers", {"nombre": n}, "", verbatim=True)
    if kind == "gros_fichiers":
        n = number(fold(g.get("n", ""))) if g.get("n") else 5
        if n is None or not 1 <= n <= 25:
            return None
        return Order(kind, "plus_gros_fichiers", {"nombre": n}, "", verbatim=True)
    if kind == "capture":
        return Order(kind, "capture_ecran", {"enregistrer": True}, "Capture d'écran enregistrée dans Images.")
    if kind == "verrouiller":
        return Order(kind, "alimentation", {"action": "verrouiller"}, "Je verrouille.")
    if kind == "veille":
        return Order(kind, "alimentation", {"action": "veille"}, "Je mets le PC en veille.",
                     confirmer="Je mets le PC en veille ?")
    if kind == "presse_papiers":
        return Order(kind, "presse_papiers", {"action": "lire"}, "")
    if kind == "taches_voir":
        return Order(kind, "encadre_taches", {}, "", dire=True)
    if kind == "machine":
        return Order(kind, "encadre_machine", {}, "", dire=True)
    if kind == "gros_installer":
        return Order(kind, "profil_modele", {"action": "installer_gros"}, "", verbatim=True)
    if kind in ("style_long", "style_bref"):
        return Order(kind, "reglages", {"action": "changer", "reglage": "reponses",
                                        "valeur": "conversation" if kind == "style_long" else "bref"}, "", verbatim=True)
    if kind == "volume_haut":
        return Order(kind, "volume", {"action": "monter"}, "Volume monté.")
    if kind == "volume_bas":
        return Order(kind, "volume", {"action": "baisser"}, "Volume baissé.")
    if kind == "volume_niveau":
        x = fold(g.get("x", ""))                            # « au maximum », « à la moitié », « au minimum »
        n = (50 if "moitie" in x else 10 if re.search("min|bas", x) else 100) if x else number(fold(g.get("n", "")))
        if n is None or not 0 <= n <= 100:
            return None
        return Order(kind, "volume", {"action": "niveau", "niveau": n}, f"Volume à {n} %.")
    if kind == "muet":
        return Order(kind, "volume", {"action": "muet"}, "Sourdine.")
    if kind == "pause":
        return Order(kind, "media", {"action": "lecture_pause"}, "Pause.")
    if kind == "stop":
        return Order(kind, "media", {"action": "stop"}, "Musique arrêtée.")
    if kind in ("suivant", "precedent"):
        return Order(kind, "media", {"action": kind}, "Suivant." if kind == "suivant" else "Précédent.")
    if kind == "minuteur":
        d = g.get("d") or g.get("d2") or g.get("d3") or g.get("d4") or ""
        total = seconds(fold(d))
        if not total or total > 24 * 3600:
            return None
        what = g.get("m") or g.get("m2") or g.get("m3") or ""
        what = _tutoie(what) if len(what) <= 80 and not _colle(what) else None      # « appeler ma mère » → « ta mère »
        if what is None:
            return None                                     # message à reformuler : le cerveau le fera mieux
        message = f"Le minuteur de {_say_duration(total)} est terminé" + (f" : {what}." if what else ".")
        return Order(kind, "minuteur", {"secondes": total, "message": message},
                     f"Minuteur de {_say_duration(total)} lancé.")
    if kind == "retenir":
        x = g.get("x") or g.get("x2") or ""
        if not x or FIRST_PERSON.search(fold(x)) or len(x) > 140:
            return None                                     # « je », « mon »… : à reformuler par le cerveau
        return Order(kind, "memoriser", {"information": x[0].upper() + x[1:]}, "C'est noté.")
    if kind == "tache":
        x = g.get("x", "")
        if not x or len(x) > 100 or re.search(rf"\b(?:puis|et {_ORDRE})\b", fold(x)):
            return None
        return Order(kind, "taches", {"action": "ajouter", "texte": x}, "Ajouté à ta liste.")
    if kind == "encore":
        last = _last["order"]
        if last is None or last.kind not in REPEATABLE or time.time() - _last["t"] > 90 or _demande() - _last["demande"] > 1:
            return None                                     # « encore » après une blague : une autre blague, pas le volume
        return Order(last.kind, last.tool, dict(last.args), last.reply)
    return None


def _heure_brute(text: str) -> tuple[int, int] | None:
    """« 15 h 30 », « 3 heures et quart », « midi » → (heure, minute), telles que dites."""
    text = " ".join(text.split())
    text = re.sub(r"^(midi|minuit)\b", lambda x: "12 heures" if x[1] == "midi" else "0 heures", text)
    m = re.fullmatch(rf"(\d{{1,2}}|{NUM}) ?(?:h|heures?)(?: ?(\d{{2}}|{NUM}|{_ET}))?", text)
    if not m:
        return None
    h = number(m.group(1))
    rest = m.group(2) or ""
    mn = {"et quart": 15, "et demi": 30, "et demie": 30, "moins le quart": -15}.get(rest)
    if mn is None:                                          # « 9 heures moins 10 »
        mn = (-(number(rest[6:]) or 99) if rest.startswith("moins ") else number(rest)) if rest else 0
    if h is None or mn is None or not 0 <= h <= 23 or not -30 <= mn <= 59:
        return None
    return ((h - 1) % 24, 60 + mn) if mn < 0 else (h, mn)


def heure_texte(text: str, now=None) -> tuple[int, int] | None:
    """Pareil, mais une heure ≤ 12 déjà passée devient celle de l'après-midi (« à 3 heures » dit à 14 h : 15 h)."""
    got = _heure_brute(text)
    if got is None or re.match(r"\s*(?:midi|minuit)\b", text):
        return got
    h, mn = got
    t = now or time.localtime()
    if h < 12 and (h, mn) <= (t.tm_hour, t.tm_min) and (h + 12, mn) > (t.tm_hour, t.tm_min):
        h += 12
    return h, mn


def _want(g: dict) -> str:
    w = fold(g.get("w") or g.get("w2") or g.get("w3") or "")
    return {"video": "video", "clip": "video", "image": "image", "photo": "image"}.get(w, "")


def _studio_order(kind: str, g: dict) -> Order | None:
    """Le Studio de création : seulement s'il est installé (sinon la phrase va au cerveau, comme avant)."""
    from .tools import comfystudio
    if not (comfystudio._dossier() / "server.py").is_file() and comfystudio.joignable(1.0) is None:
        return None
    if kind == "studio_lora":
        return Order(kind, "studio_app", {"action": "choisir_lora", "want": _want(g)}, "", verbatim=True)
    if kind == "studio_suivi":
        return Order(kind, "studio_app", {"action": "suivi"}, "", verbatim=True)
    if kind == "studio_comfy":
        return Order(kind, "studio_app", {"action": "demarrer_comfy"}, "", verbatim=True)
    return Order(kind, "studio_app", {"action": "ouvrir", "want": _want(g), "prompt": re.sub(r"^(?:de |d')", "", g.get("x", ""))},
                 "", verbatim=True)


PAS_CREATION = re.compile(r"\b(?:capture|ecran|screenshot|photocopie|selfie avec mon telephone|sauvegarde|copie)\b")


def _studio_panneau_order(orig: str) -> Order | None:
    """Une demande de création (« fais-moi une vidéo de 10 s en qualité normale : mon fils, dont je te donne la photo,
    sur cette vidéo de chevalier qui rugit ») → le panneau « Nouvelle création » prérempli, à valider ; « vas-y » →
    le panneau est lancé ; « lance la vidéo » → la vidéo qui attendait l'accord sur la photo part. Seulement si le
    Studio est installé ; sinon la phrase suit son chemin habituel."""
    if not orig or len(orig) > 500:
        return None
    try:
        from .tools.registry import runtime
        if ((runtime.config or {}).get("studio_app") or {}).get("panneau", True) is False:
            return None
        from . import studio_panneau as sp
        quoi = sp.ordre_vocal(orig)
        if quoi in ("valider", "accord"):
            return Order("studio_" + quoi, "studio_app", {"action": quoi}, "", verbatim=True)
        if quoi:                                            # « sans LoRA », « le 2 » : LoRA proposés par le Studio
            return Order("studio_lora_choix", "studio_app", {"action": "lora", "prompt": quoi}, "", verbatim=True)
        f = fold(orig)
        if sp.OUVRIR.match(f):                              # « ouvre l'éditeur » : le panneau vide
            return Order("studio_editeur", "studio_app", {"action": "preparer", "prompt": ""}, "", verbatim=True)
        if not sp.CREER.search(f) or PAS_CREATION.search(f) or "?" in orig and re.search(r"\b(?:comment|pourquoi|quoi)\b", f):
            return None
        from .tools import comfystudio
        if not (comfystudio._dossier() / "server.py").is_file() and comfystudio.joignable(1.0) is None:
            return None
        if sp.analyser(orig) is None:
            return None
    except Exception as e:
        print(f"[direct] panneau du Studio : {type(e).__name__}: {e}")
        return None
    return Order("studio_preparer", "studio_app", {"action": "preparer", "prompt": orig}, "", verbatim=True)


def _orchestre_order(kind: str, g: dict, orig: str) -> Order | None:
    """Tâches longues (0.40) : le suivi seulement s'il y a une tâche ; le lancement avec la phrase entière."""
    from . import orchestre
    if kind == "orchestre_lancer":
        sujet = re.split(r",| avec | et (?:un|une|des) | en (?:\d+|deux|trois|quatre|cinq) pages", g.get("x", ""))[0]
        if len(sujet.split()) < 2:
            return None
        return Order(kind, "lancer_tache_longue", {"sujet": sujet.strip(), "demande": orig},
                     f"C'est parti, je prépare le dossier sur {sujet.strip()}. Je te préviens quand c'est prêt.")
    data = orchestre.load()
    if not data["taches"] or (kind != "orchestre_etat" and orchestre._find(data) is None):
        return None
    action = {"orchestre_etat": "etat", "orchestre_pause": "pause", "orchestre_reprendre": "reprendre",
              "orchestre_annuler": "annuler"}[kind]
    return Order(kind, "tache_longue", {"action": action}, "", verbatim=True)


def _say_duration(total: int) -> str:
    h, rest = divmod(total, 3600)
    mn, s = divmod(rest, 60)
    parts = []
    if h:
        parts.append(f"{h} heure" + ("s" if h > 1 else ""))
    if mn:
        parts.append(f"{mn} minute" + ("s" if mn > 1 else ""))
    if s:
        parts.append(f"{s} seconde" + ("s" if s > 1 else ""))
    return " et ".join(parts) if len(parts) <= 2 else f"{parts[0]}, {parts[1]} et {parts[2]}"


# --------------------------------------------------------------------------- exécution
def ensemble(dits: list[str]) -> str:
    """« J'ouvre Word. » « J'ouvre Excel. » → « J'ouvre Word et Excel. » ; le reste bout à bout."""
    out: list[str] = []
    for d in dits:
        for debut_ in ("J'ouvre ", "Je ferme "):
            if out and d.startswith(debut_) and out[-1].startswith(debut_) and d.count(".") == 1 and "«" not in d + out[-1]:
                out[-1] = out[-1].rstrip(".").replace(" et ", ", ") + " et " + d[len(debut_):]
                break
        else:
            out.append(d)
    return " ".join(out)


def _demande() -> int:
    from .tools.registry import runtime
    return int(getattr(runtime, "demande", 0) or 0)


def _after(order: Order) -> None:
    if callable(order.apres):
        try:
            order.apres()
        except Exception as e:
            print(f"[direct] après {order.kind} : {type(e).__name__}: {e}")


def run(order: Order, execute, wait: float = 1.0) -> str | None:
    """Exécute l'ordre. Renvoie la phrase à dire, ou None si l'outil a échoué (le cerveau prend la suite)."""
    from .tools.registry import accorde, runtime
    deja = bool(((runtime.config or {}).get("securite") or {}).get("confirmations", False))
    if order.confirmer:                                     # sauf si l'outil pose déjà la question (réglage)
        if not deja:
            try:
                ok = runtime.confirm(order.confirmer)
            except Exception:
                ok = False
            if not ok:
                return "D'accord, je ne fais rien."
    if not order.tool:
        result = ""
    elif order.background:
        box: dict = {}
        def travail() -> None:
            accorde.direct = True                           # sa phrase, sans modèle (accords.py) : propre à ce fil
            box["r"] = execute(order.tool, order.args)
        worker = threading.Thread(target=travail, daemon=True)
        worker.start()
        worker.join(wait)
        result = box.get("r", "")                           # encore en cours (vérification de la fenêtre) : lancé
    else:
        accorde.outil = order.tool if order.confirmer and not deja else ""     # l'outil ne repose pas la même question
        accorde.direct = True
        try:
            result = execute(order.tool, order.args)
        finally:
            accorde.outil, accorde.direct = "", False
    text = result.get("text", "") if isinstance(result, dict) else str(result or "")
    if order.verbatim and text.startswith("Action annulée"):
        return "D'accord, je ne le fais pas."
    if order.verbatim:                                      # sans la sortie brute des commandes, gardée dans le projet
        said = re.split(r"\n(?:Commande|Sortie) :|\n\[détail\]", text, maxsplit=1)[0].strip()
        if not text.startswith("ERREUR"):
            _after(order)
        return re.sub(r"^ERREUR : ", "", said)[:600] or "C'est fait."
    if text.startswith("ERREUR"):
        return None
    if order.kind == "presse_papiers":
        _after(order)
        return ("Dans le presse-papiers : " + " ".join(text.split())[:300]) if text and text != "(presse-papiers vide)" \
            else "Le presse-papiers est vide."
    if callable(order.dit):
        _after(order)
        return order.dit(text)[:900]
    if order.dire:
        _after(order)
        if text.startswith("Action annulée : il "):         # écrit pour le modèle, pas pour lui
            return "D'accord, je ne le fais pas."
        text = re.sub(r"^Action annulée : (\w)", lambda m: m[1].upper(), text)
        return text.split("\n[détail]")[0].strip()[:600] or "C'est fait."
    if text.startswith("Action annulée"):
        return "D'accord, j'annule."
    if order.kind == "procedure" and not text.startswith("Procédure"):
        return text[:200] or order.reply
    _last.update(order=order, t=time.time(), demande=_demande())
    _after(order)
    return order.reply or "C'est fait."
