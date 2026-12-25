"""Ordres directs de l'apprentissage (0.45, jarvis/habitudes.py) : « qu'est-ce que tu as appris ? », « oublie ce raccourci »,
« quand je dis X je veux dire Y », « non, pas ça » juste après un ordre fait sans le modèle, « oui » à une routine proposée.
Ce qu'il a enseigné ou corrigé passe ici avant les règles d'origine. Au moindre doute : None."""
from __future__ import annotations

import re

from . import habitudes
from .direct import Order, fold

_DEBUT = r"\W*(?:(?:dis |hey |ok )?jarvis\W+)?(?:(?:est ce que )?(?:tu peux|tu pourrais|peux tu)(?: me)? |s'il te plait\W+)?"
_FIN = r"(?:\W+(?:s'il te plait|stp|jarvis|merci))*\W*"
_RACC = r"(?:raccourcis?|automatismes?)"
APPRIS = re.compile(
    _DEBUT + rf"(?:(?:dis|montre|affiche|donne|lister?)(?: moi)? )?(?:(?:qu'est ce que|ce que) tu (?:as|m'as)|qu'as tu|tu as|t'as|as tu) "
             r"(?:deja )?appris(?: quoi)?(?: (?:de|sur|avec) (?:moi|mes habitudes)| tout(?:e)? seule?| recemment| depuis|"
             r" cette semaine| aujourd'hui| ces derniers temps| jusqu'ici)*" + _FIN + "|" + _DEBUT
    + rf"(?:(?:montre|affiche|donne|liste|dis)(?: moi)? |quels sont |c'est quoi |(?:quels|quel) )?(?:la liste (?:de|des) )?(?:mes|tes|les|nos)? ?{_RACC}"
      r"(?: (?:que tu (?:as appris|connais)|appris|enregistres|tu (?:connais|as appris)))?" + _FIN)
HABITUDES = re.compile(_DEBUT + r"(?:c'est quoi |quelles sont |tu connais |dis moi |montre moi )mes habitudes" + _FIN + "|" + _DEBUT
                       + r"(?:qu'est ce que|ce que) (?:je|j') ?(?:fais|ouvre|lance) (?:d'habitude|le plus(?: souvent)?|souvent)(?: le (?:matin|midi|soir)| l'apres midi)?" + _FIN)
OUBLIE = re.compile(_DEBUT + rf"(?:oublie|supprime|efface|enleve|retire|desapprends)(?: moi)? (?:(?P<ce>ce|le dernier|ton dernier) (?:{_RACC}|automatisme)|"
                    rf"ce que tu (?:viens d'apprendre|as appris en dernier)|(?P<tout>tou(?:s|t) (?:(?:tes|les|mes) {_RACC}|ce que tu as appris(?: tout(?:e)? seule?| de moi)?))|"
                    rf"(?:le |mon |ton )?(?:raccourci|automatisme|mot|routine) (?:de |du |des |d'|pour |qui dit |quand je dis )?(?P<x>.+?)|quand je (?:te )?dis (?P<x2>.+?))" + _FIN)
NE_FAIS_PLUS = re.compile(_DEBUT + r"(?:quand je (?:te )?dis (?P<x>.+?),? )?ne (?:fais|le fais) plus (?:ca|cela|rien)(?: quand je (?:te )?dis (?P<x2>.+?))?" + _FIN)
REMETS = re.compile(_DEBUT + rf"(?:(?:non|finalement|en fait)\W+)*(?:remets|garde|retablis|reprends) (?:le |ce |ton )?(?:dernier )?{_RACC}(?: finalement)?" + _FIN)
# « quand je dis au boulot, tu ouvres Word et Excel » ; « par la compta je veux dire le dossier comptabilité 2026 »
_VEUT = (r"(?:(?:ca|cela) veut dire|(?:en fait )?je (?:veux|voulais)(?: dire)?|je parlais (?:de |du |des |d')|je voudrais|j'aimerais|c'est (?:que je veux|pour dire|pour|le |la |les |l'|mon |ma |mes )|(?:il )?(?:faut que tu|tu dois)|tu dois comprendre|"
         r"tu comprends|comprends|j'entends|je parle (?:de |du |des |d'))")
_FAIS = r"(?:ouvre|lance|mets|ferme|eteins|allume|demarre|affiche|montre|coupe|baisse|monte|joue|prepare)"
ENSEIGNE = re.compile(_DEBUT + r"(?:(?:retiens|note|apprends)(?: bien)? (?:que )?(?:,? )?)?(?:a partir de maintenant,? |maintenant,? |desormais,? )?(?:quand|si|lorsque|des que|a chaque fois que) "
                      rf"(?:je (?:te )?(?:dis|disais|demande|parle de|parle du)|j'ai dit|je t'ai dit) (?P<x>.+?)(?:\W+(?P<v>{_VEUT})\W*|\W*,\W*(?:alors )?|"
                      rf"\W+(?=tu [a-z]+(?:s|x)\b)|(?<! la)(?<! le)(?<! les)(?<! du)(?<! une)\W+(?={_FAIS}\b))(?P<y>.+?)" + _FIN)
ENSEIGNE_PAR = re.compile(_DEBUT + r"(?:par|pour moi,?|chez moi,?) (?P<x>.+?),? (?:je veux dire|j'entends|ca veut dire|c'est) (?P<y>.+?)" + _FIN)
VEUT_DIRE = re.compile(_DEBUT + r"(?P<x>[^,?]{2,40}?),? ca veut dire (?!quoi)(?P<y>[^?]{2,}?)" + _FIN)
OUI = re.compile(_DEBUT + r"(?:oui|ouais|yes|ok|okay|d'accord|vas y|volontiers|carrement|bien sur|avec plaisir|je veux bien|ca marche)"
                 r"(?:\W+(?:oui|merci|vas y|je veux bien|s'il te plait|bonne idee|fais le))*"
                 r"(?:\W+(?:avec|appelle (?:la|le|ca)|ce sera|on dit|mais avec|mais)?\W*(?:le mot |dis )?(?P<x>[a-z][a-z' ]{2,30}?))?\W*")
NON = re.compile(_DEBUT + r"(?:non|nan|pas la peine|laisse(?: tomber)?|inutile|pas besoin|ca ira|c'est bon)(?:\W+(?:merci|ca ira|c'est bon|laisse(?: tomber)?|pas (?:la peine|besoin)))*\W*")
ARRETE = re.compile(_DEBUT + r"(?:arrete|cesse) d'apprendre(?: (?:tout(?:e)? seule?|mes (?:habitudes|raccourcis)))*" + _FIN + "|" + _DEBUT
                    + r"n'apprends plus (?:rien|mes (?:habitudes|raccourcis))(?: tout(?:e)? seule?)?" + _FIN)
REAPPRENDS = re.compile(_DEBUT + r"(?:recommence a apprendre|remets toi a apprendre|apprends (?:de nouveau )?(?:mes habitudes|tout(?:e)? seule?))(?: (?:mes habitudes|tout(?:e)? seule?))*" + _FIN)


def _outil(action: str, **a) -> Order:
    return Order("habitudes", "habitudes", {"action": action, **{k: v for k, v in a.items() if v}}, dire=True)


def _regler(valeur: bool):
    def faire() -> None:
        from . import config as _config
        from .tools.registry import runtime
        runtime.config["habitudes"] = valeur
        _config.save_setting(None, "habitudes", valeur)
    return faire


def match(orig: str, f: str, config: dict) -> Order | None:
    if getattr(habitudes._garde, "n", 0):                   # habitudes cherche l'ordre d'origine : pas de détour par ici
        return None
    if REAPPRENDS.fullmatch(f):
        return Order("habitudes_oui", reply="D'accord, je retiens de nouveau ce que tu me demandes souvent.", apres=_regler(True))
    if not habitudes.actif(config):
        return None
    dit = lambda m, *noms: next((orig[m.start(k):m.end(k)].strip(" .!?,;:«»\"") for k in noms if m.groupdict().get(k)), "")      # noqa: E731
    if ARRETE.fullmatch(f):
        return Order("habitudes_non", reply="D'accord, je n'apprends plus rien de nouveau, et je ne me sers plus de mes raccourcis.", apres=_regler(False))
    if len(f.split()) <= 9 and habitudes.routine_en_attente():
        m = OUI.fullmatch(f)
        if m:
            x = dit(m, "x")
            return _outil("routine", nom=x if not re.fullmatch(r"(?:au boulot|oui|merci)?", fold(x)) or fold(x) == "au boulot" else "", vers="oui")
        if NON.fullmatch(f):
            return _outil("routine", vers="non")
    if APPRIS.fullmatch(f):
        return _outil("lister")
    if HABITUDES.fullmatch(f):
        return _outil("profil")
    if REMETS.fullmatch(f):
        return _outil("remettre")
    m = OUBLIE.fullmatch(f)
    if m:
        if m["tout"]:
            return Order("habitudes", "habitudes", {"action": "oublier", "nom": "tout"}, dire=True,
                         confirmer="J'oublie tous les raccourcis et tous les mots que tu m'as appris ?")
        return _outil("oublier", nom=dit(m, "x", "x2"))
    m = NE_FAIS_PLUS.fullmatch(f)
    if m and (m["x"] or m["x2"]):
        return _outil("oublier", nom=dit(m, "x", "x2"))
    o = _enseigne(orig, f, dit)
    if o is not None:
        return o
    o = _corrige(orig) or _reponse(orig, f)
    return o if o is not None else habitudes.prioritaire(orig, config)


def _enseigne(orig: str, f: str, dit) -> Order | None:
    for rx in (ENSEIGNE, ENSEIGNE_PAR, VEUT_DIRE):
        m = rx.fullmatch(f)
        if not m:
            continue
        x, y = dit(m, "x"), dit(m, "y")
        if rx is ENSEIGNE and m["v"] and re.match(r"c'est (?:le |la |les |l'|mon |ma |mes )", m["v"]):
            y = orig[m.start("v"):m.end("y")].strip(" .!?,;:«»\"")[6:]             # « c'est le dossier… » : l'article compte
        if rx is not ENSEIGNE and (len(x.split()) > 5 or re.search(r"\b(?:je|tu|il|elle|on|nous|vous|ils|quoi|qui|exemple|contre|rapport)\b", fold(x))):
            continue                                        # « par exemple, c'est… », « pour moi c'est non »
        if len(x.split()) > 9 or fold(y) in ("", "quoi", "rien", "non", "oui", "ca") or "?" in orig[-3:]:
            return None                                     # « quand je dis ça, ça veut dire quoi ? » : une question
        if rx is ENSEIGNE_PAR and not re.search(r"(?:je veux dire|j'entends|ca veut dire)", f) and re.match(r"(?:pour|chez) moi", f) and len(y.split()) > 6:
            return None
        return _outil("enseigner", nom=x, vers=y)
    return None


def _corrige(orig: str) -> Order | None:
    """« non, pas ça » juste après un ordre direct ou un raccourci : l'association part tout de suite, sans le modèle."""
    last = habitudes.corrigeable()
    if last is None:
        return None
    c = habitudes.correction(orig)
    if c is None or c[0] == "laisse" or habitudes.attendue(orig):
        return None
    ouvrait = bool(last["actions"]) and last["actions"][0]["outil"] in habitudes.OUVRIR
    if c[0] == "suite":                                     # « non, la compta de 2026 » : le même verbe, avec ce qu'il voulait
        x = c[1]
        o = habitudes._direct(x)
        if o is None and ouvrait and len(x.split()) <= 6:
            o = habitudes._direct("ouvre " + re.sub(r"(?i)^(?:ouvre|lance|mets)(?:[- ]moi)? ", "", x))
        return o
    note = lambda: habitudes._etat.update(attend=habitudes._maintenant().timestamp() if ouvrait else 0.0)                       # noqa: E731
    if last["voie"] == "appris":
        return Order("corrige", reply="D'accord, j'oublie ce raccourci. Tu voulais quoi ?", apres=note)
    return Order("corrige", reply="D'accord. Tu voulais quoi ?", apres=note) if ouvrait else None


def _reponse(orig: str, f: str) -> Order | None:
    """« Tu voulais quoi ? », « la calculatrice » : il répond d'un nom, elle l'ouvre."""
    if not 0 <= habitudes._maintenant().timestamp() - habitudes._etat.get("attend", 0.0) <= 30 or len(f.split()) > 6 or f.rstrip().endswith("?"):
        return None
    x = re.sub(r"(?i)^\W*(?:(?:euh|bah|ben|jarvis|je voulais(?: dire)?|c'est|c'était|plutôt)\W+)*", "", orig)
    return None if habitudes._direct(x) is not None else habitudes._direct("ouvre " + x)
