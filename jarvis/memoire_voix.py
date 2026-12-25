"""Ordres directs de la mémoire (0.45), sans modèle : « qu'est-ce que tu sais sur moi / sur Paul », « oublie ça »,
« c'est faux, c'est… », et la réponse à un rappel proposé (« oui », « non », « oui à 14 heures »).
Au moindre doute : None, le cerveau s'en occupe."""
from __future__ import annotations

import re

from .direct import Order

_DEBUT = r"\W*(?:(?:dis |hey |ok )?jarvis\W*)?"
SAIS = re.compile(_DEBUT + r"(?:(?:dis moi |raconte moi )?(?:tout )?(?:qu'est ce que|ce que) tu (?:sais|as retenu|connais|as en memoire)|"
                  r"tu sais quoi|que sais tu|qu'as tu retenu|dis moi (?:tout )?ce que tu sais) (?:deja )?"
                  r"(?:sur|de|d'|a propos de|au sujet de|concernant) ?(?P<x>.+?)\W*")
OUBLIE = re.compile(_DEBUT + r"(?:(?:non|nan|en fait|finalement|bon|tiens)\W+)?(?:oublie|efface|retire|enleve|supprime)"
                    r"(?P<ca> (?:tout )?(?:ca|cela|ce souvenir|ce que je (?:viens de (?:te )?dire|t'ai dit)|cette info(?:rmation)?)"
                    r"(?: de (?:ta|la) memoire)?| le de ta memoire)\W*")
RETIENS_PAS = re.compile(_DEBUT + r"(?:ne )?(?:retiens|garde|note|memorise) pas (?:ca|cela|ce que je (?:viens de (?:te )?dire|t'ai dit))"
                         r"(?: en memoire)?\W*")
OUBLIE_SUR = re.compile(_DEBUT + r"(?:oublie|efface|supprime) (?:tout )?ce que (?:tu sais|je t'ai dit|tu as retenu) (?:sur|de|a propos de) ?"
                        r"(?P<x>.+?)\W*")
FAUX = re.compile(_DEBUT + r"(?:(?:non|nan|mais non|ah non|mais)\W+)*(?:(?:c'est|c'etait|tout ca c'est) (?:completement |totalement )?"
                  r"(?:faux|pas (?:vrai|ca|exact|juste)|inexact|une erreur|plus vrai|plus le cas)|tu te trompes|tu as tort|t'as tort)"
                  r"(?:\W+(?:(?:non|mais|en fait|maintenant|desormais|plutot)\W+)*(?:c'est |c'etait |il s'agit de )?(?P<x>.+?))?\W*")
NON_C_EST = re.compile(_DEBUT + r"(?:non|nan|mais non|ah non)\W+(?:en fait )?(?:c'est|c'etait) (?!bon|rien|pas|moi|tout|fini|ca\b)(?P<x>.+?)\W*")
OUI = re.compile(_DEBUT + r"(?:oui|ouais|ouai|yes|ok|okay|d'accord|vas y|volontiers|avec plaisir|je veux bien|carrement|bien sur|"
                 r"ca marche|s'il te plait|parfait|allez)(?:\W+(?:oui|merci|vas y|je veux bien|s'il te plait|rappelle (?:le )?moi|d'accord|"
                 r"rappelle moi le))*(?P<x>(?:\W+(?:plutot )?(?:a|vers|la veille|mais).*)?)\W*")
NON = re.compile(_DEBUT + r"(?:non|nan|pas la peine|laisse|laisse tomber|inutile|ca ira|c'est bon|pas besoin)"
                 r"(?:\W+(?:merci|ca ira|c'est bon|pas la peine|laisse(?: tomber)?|pas besoin|je m'en souviendrai))*\W*")
STOP = re.compile(_DEBUT + r"(?:arrete|cesse|stop|ne me) (?:de me |me )?propose[rz]?s? (?:plus )?(?:des |de |tes |les )?rappels\W*|" + _DEBUT
                  + r"(?:arrete|cesse) avec (?:tes|les) rappels\W*")
REPRENDS = re.compile(_DEBUT + r"(?:recommence a|tu peux(?: de nouveau)?|remets toi a) me proposer des rappels\W*")


def _regler(valeur: bool):
    def faire() -> None:
        from . import config as _config
        from .tools.registry import runtime
        runtime.config["rappels_proposes"] = valeur
        _config.save_setting(None, "rappels_proposes", valeur)
    return faire


def match(orig: str, f: str, config: dict) -> Order | None:
    from .tools import souvenirs
    from .tools.registry import runtime
    if STOP.fullmatch(f):
        return Order("rappels_non", reply="D'accord, je ne te proposerai plus de rappels.", apres=_regler(False))
    if REPRENDS.fullmatch(f):
        return Order("rappels_oui", reply="D'accord, je te proposerai des rappels quand tu parles d'une date.", apres=_regler(True))
    if len(f.split()) <= 9 and (OUI.fullmatch(f) or NON.fullmatch(f)):
        from . import dates_fr, engagements
        if engagements.en_attente():
            m = OUI.fullmatch(f)
            if m:
                reste = m["x"] or ""
                if re.search(r"[a-z]", reste) and not (dates_fr.heure(reste) or "veille" in reste):
                    return None                             # « oui mais plutôt demain » : au cerveau
                return Order("rappel_propose", "rappel_propose", {"decision": "oui", "heure": reste.strip(" ,.!")}, dire=True)
            return Order("rappel_propose", "rappel_propose", {"decision": "non"}, dire=True)
    m = SAIS.fullmatch(f)
    if m:
        x = orig[m.start("x"):m.end("x")].strip(" .!?,")
        if re.fullmatch(r"(?:moi|moi meme|ma vie|ma pomme)", f[m.start("x"):m.end("x")]):
            return Order("memoire_sais", "lire_memoire", {"sujet": "moi"}, dire=True)
        if souvenirs.trouver_faits(x) and not re.match(r"(?:un|une|des|l'histoire)\b", f[m.start("x"):]):
            return Order("memoire_sais", "lire_memoire", {"sujet": x}, dire=True)
        return None                                         # « sur Napoléon » : une vraie question, au cerveau
    if OUBLIE.fullmatch(f) or RETIENS_PAS.fullmatch(f):
        return Order("memoire_oublie", "oublier", {"texte": "ça"}, dire=True)
    m = OUBLIE_SUR.fullmatch(f)
    if m:
        x = orig[m.start("x"):m.end("x")].strip(" .!?,")
        if f[m.start("x"):m.end("x")] == "moi":
            return None                                     # tout effacer : jamais d'un mot
        return Order("memoire_oublie", "oublier", {"texte": x}, dire=True) if souvenirs.trouver_faits(x) else None
    m = FAUX.fullmatch(f) or NON_C_EST.fullmatch(f)
    if m:
        vises = souvenirs.cites()                           # seulement si l'échange d'avant portait sur un souvenir
        if not vises:
            return None
        x = orig[m.start("x"):m.end("x")].strip(" .!?,") if m["x"] else ""
        if x:
            return Order("memoire_corrige", "corriger_souvenir", {"vrai": x}, dire=True)
        if len(vises) == 1 and FAUX.fullmatch(f):
            return Order("memoire_faux", reply="D'accord. C'est quoi, la bonne information ?", apres=lambda: souvenirs.citer([vises[0]["texte"]]))
    return None
