"""Ordres directs de la dictée (0.45) : « tape bonjour Paul », « écris bonjour à tous » tapent le texte au curseur ;
« prends note que… » retient l'information ; une dictée demandée par écrit réveille le micro.

« écris » est piégeux (« écris-moi un poème », « écris plus court », « écris-lui que je suis en retard ») : dès que la
suite ressemble à une consigne plutôt qu'à un texte, c'est au cerveau."""
from __future__ import annotations

import re

from . import dictee
from .direct import FIRST_PERSON, Order, PRE, fold

_ORDRE = re.compile(rf"^\W*(?:(?:dis |hey |ok )?jarvis\W+)?{PRE}(?P<v>ecris|ecrire|tape|taper)(?P<ici> ici)?"
                    r"(?P<mot> (?:le mot|les mots|le texte(?: suivant)?|la phrase(?: suivante)?|ceci|ca|juste|simplement))?"
                    r"(?P<sep> ?[:,] ?| )(?P<x>\S.*)$")
# premier mot qui annonce une consigne, une touche ou un objet à rédiger
_CONSIGNE = set("n moi lui leur nous toi me te m t l y le la les un une des du de d deux trois quatre cinq six dix quelques "
                "mon ma mes ton ta tes son sa ses notre nos votre vos leurs ce cet cette ces ca cela ceci que qu qui quoi "
                "comment pourquoi comme a au aux en pour sur sous dans avec sans par vers chez plus moins mieux bien mal vite "
                "correctement lentement encore pas rien tout tous toute quelque chose autre et ou ni puis jusqu seulement "
                "dedans dessus dessous maintenant quand si des lorsque "
                "entree echap echappe tab tabulation espace suppr retour f5 ctrl controle alt maj majuscule gros grand petit "
                "fort court long fleche supprimer inser insert windows win origine page barre propre davantage tel telle chaque plusieurs "
                "texte poeme code python html resume article histoire "
                "phrase paragraphe slogan titre chanson roman haiku biographie commentaire reponse description introduction "
                "conclusion discours blague devinette dialogue scenario nouvelle conte essai synthese traduction annonce "
                "legende critique lettre courrier cv citation dissertation scene chapitre".split())
_COMMENT = re.compile(r"\ben (?:anglais|francais|espagnol|italien|allemand|portugais|arabe|chinois|japonais|russe|latin|neerlandais|"
                      r"majuscules?|minuscules?|gras|italique|rouge|bleu|vert|noir|gros|petit|grand|toutes lettres|chiffres|"
                      r"une phrase|\d+ mots)\b|\b(?:\w+|\d+) fois[\s.!]*$")
_AILLEURS = re.compile(
    r"\b(?:fichiers?|dossiers?|mails?|e mails?|emails?|courriels?|notes?|fiches?|lettres?|sms|messages?|post|tweet|"
    r"documents?|liste|agenda|calendrier|presse papiers?|memo|script|programme|word|excel|powerpoint|bloc notes?|notepad|"
    r"google|chrome|navigateur|barre d'adresse|barre de recherche|youtube|whatsapp|telegram|discord|messenger|outlook|gmail|"
    r"facebook|instagram|slack|teams|mot de passe|clavier|terminal|powershell)\b")
_AU_REVOIR = re.compile(r"a (?:bientot|demain|plus tard|tout a l'heure|ce soir|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|la semaine prochaine)\b")
_ENCHAINE = re.compile(r"\b(?:et|puis|ensuite)(?: ensuite| puis)? (?:l'|le |la |les |tu )?(?:ouvre|lance|envoie|valide|appuie|ferme|"
                       r"mets|enregistre|sauvegarde|cherche|imprime|traduis|corrige|entree|fais|va|clique|copie)\b")
# « tape bonjour. Ferme la fenêtre. » : une seconde demande suit
_SECONDE = re.compile(r"[.!?;] +(?:jarvis\W+)?(?:ouvre|lance|envoie|valide|appuie|ferme|enregistre|sauvegarde|cherche|imprime|traduis|corrige|"
                      r"clique|copie|efface|supprime|mets)\b")
_RETENIR = re.compile(rf"^\W*(?:jarvis\W+)?{PRE}(?:prends|prend|prendre) (?:bien )?note (?:que |qu')(?P<x>.+?)[\s.!]*$")


def match(orig: str, f: str, config: dict) -> Order | None:
    m = _RETENIR.match(f)
    if m:                                                   # même règle que « note que… » : la 1re personne est reformulée
        x = orig[m.start("x"):m.end("x")]
        if FIRST_PERSON.search(fold(x)) or len(x) > 140:
            return None
        return Order("retenir", "memoriser", {"information": x[0].upper() + x[1:]}, "C'est noté.")
    if dictee.lancer is not None:
        d = dictee.depart(orig)
        if d is not None and d.genre == "curseur":          # tapé dans sa fenêtre : la boucle vocale prend la suite
            return Order("dictee", "", {}, "Je prends la dictée.", apres=lambda: dictee.demander(d))
    m = _ORDRE.match(f)
    if not m:
        return None
    x = orig[m.start("x"):].strip()
    net = bool(m.group("mot") and m.group("mot").strip() not in ("ca", "ceci", "juste", "simplement") or ":" in m.group("sep"))
    fx = fold(x)
    if m.group("mot") and m.group("mot").startswith((" ca", " ceci")) and ":" not in m.group("sep"):
        return None                                         # « écris ça dans un fichier »
    premier = re.split(r"[\s'.,;:!?]+", fx)[0]
    if premier.startswith("de") and fx.startswith("de passe"):
        return None
    if not net and not _AU_REVOIR.match(fx) and (premier in _CONSIGNE or premier.rstrip("s") in _CONSIGNE or premier.endswith("ment") and premier != "comment"
                    or m.group("v").startswith("ecri") and re.match(r"\d+ [a-z]", fx)):       # « écris 3 idées de titres »
        return None
    if not net and _COMMENT.search(fx):                     # « écris merci en japonais », « tape bonjour dix fois »
        return None
    if re.fullmatch(r"f ?\d{1,2}[\s.!]*", fx):              # « tape F11 » : une touche
        return None
    if _AILLEURS.search(re.sub(r"(?:\barobase|@)\s*[\w.-]+", "", fx)) or _ENCHAINE.search(fx) or _SECONDE.search(fx) or re.search(r"\b(?:dans|sur) (?:le |la |l'|mon |ma )?[A-Z]", x):
        return None
    x = re.sub(r"(?:\s*,)?(?:\s+merci)?\s*,?\s+jarvis[\s.!]*$", "", x, flags=re.I) or x        # il lui parle, ce n'est pas du texte
    if x.endswith("?") and re.search(r"\b(?:peux|pourrais|veux bien)\b", f[:m.start("v")]):
        x = x.rstrip("? ")                                  # « tu peux écrire bonjour ? » : la question n'est pas le texte
    texte, _ = dictee.formater(x.strip("\"«» "), phrase=False)
    if not re.search(r"\w", texte):
        return None
    return Order("ecrire", "taper_texte", {"texte": texte}, "", verbatim=True)     # la phrase de l'outil : où c'est tapé
