"""Dictée au curseur (0.45) : ce qu'il dit est tapé tout de suite dans la fenêtre où il travaille, sans modèle.

Trois étages, essayables séparément :
- le texte (`formater`) : ponctuation parlée, espaces et majuscules françaises, recollage avec ce qui précède ;
- la séance (`Dictee`) : morceaux et corrections à la voix. Elle compare ce qui doit être à l'écran à ce qui y est
  déjà : elle efface la fin qui change et retape le reste. Rien n'est tenu pour tapé si l'écriture a échoué ;
- Windows (`Bureau`) : la fenêtre visée, le retour dessus, la frappe. Remplaçable par un faux dans les essais.
`seance` relie le tout au micro. L'ancienne « note dictée » (fiche, presse-papiers) reste dans __main__.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass

from .direct import PRE, SUF, UNITS, fold, key, number

NBSP = "\u00a0"
D = r"dict(?:ees?|er|ez|es?)"                       # « dictée » tel que Whisper l'écrit : dictée, dicter, dicté…


def _m(motif: str) -> str:
    """Espaces du motif tolérants : la transcription glisse des virgules et des points entre les mots."""
    return motif.replace(" ", r"[\s.,;:!?'\"]+")


# --------------------------------------------------------------------------- début
@dataclass
class Depart:
    genre: str                                      # « curseur » (tapé au fur et à mesure) ou « note » (mise au propre)
    ou: str = ""                                    # « dans Word » : la fenêtre à viser
    debut: str = ""                                 # texte déjà dit dans la même phrase
    consigne: str = ""                              # note : quoi en faire (« un mail pour Sophie »)


_TETE = rf"^\W*(?:(?:dis |hey |ok )?jarvis\W+)?{PRE}(?:je (?:veux|voudrais|vais|peux) )?"
_ECRIS = r"(?:ecris|ecrire|ecrit|ecrivez|tape|tapes|taper)"
_CURSEUR = re.compile(
    _TETE + r"(?:" + D + r"(?: ici| au curseur| un texte| du texte| quelque chose)|(?P<douce>je (?:te )?" + D + r"|(?:prends|prend|prendre) (?:en |sous )" + D + r"|"
    r"(?:(?:passe|mets toi|bascule) en |active |lance |demarre |commence |reprends |fais |on fait )?(?:le |la |une )?(?:mode )?" + D +
    r"(?: vocale| ici| maintenant)?)|"
    r"(?:(?:passe|mets toi|bascule) en |active |lance )?(?:le )?mode clavier|"
    r"(?:prends|prend|prendre) la " + D + r"|"
    + _ECRIS + r" (?:ici )?(?:tout )?ce que (?:je (?:te |vais (?:te )?)?(?:dis|dire|dicte|dicter))|"
    + _ECRIS + r" (?:ici )?sous ma " + D +
    r")(?: jarvis)?(?P<suite>.*)$")
_NOTE = re.compile(_TETE + r"(?:mode )?(?:notes? dictees?|(?:prends|prend|prendre) (?:une |des |en )?notes?|"
                   + D + r" (?:moi )?une note|(?:note|noter) (?:ici )?(?:tout )?ce que (?:je (?:te |vais (?:te )?)?(?:dis|dire|dicte|dicter)))(?: jarvis)?(?P<suite>.*)$")
# « dictée », « la dictée », « je dicte » sans verbe d'ordre : peut n'être qu'un sujet de conversation
_NU = re.compile(rf"^\W*(?:(?:dis |hey |ok )?jarvis\W+)?(?:(?P<art>le |la |une )?(?:mode )?(?:{D}|mode clavier)|je (?:te )?{D})(?: vocale)?$")
_BAVARDE = re.compile(r"(?:c|ce|cela|ca|il|elle|ils|elles|on|mais|et|ou|donc|quoi|qui|que|quel|quelle|pas|ni|bof|non|oui)\b")
_DANS = re.compile(r"^ (?:dans|sur) (?:(?:le|la|les|mon|ma|mes|un|une|ce|cette) |l')?(?P<ou>[^.,;:!?]+)(?P<suite>.*)$")
_CONSIGNE = re.compile(r"^(?:c'est |pour |fais en |fais |mets |envoie |range |enregistre |copie |ajoute )?.*"
                       r"\b(?:mails?|e mails?|courriels?|messages?|sms|fichiers?|notes?|fiches?|lettres?|presse papiers?|"
                       r"courriers?|memos?|liste)\b")
_AUTRE_USAGE = re.compile(r"\b(?:fichiers?|(?<!bloc )notes?|fiches?|presse papiers?|dossiers?|agenda|liste)\b")
_ICI = re.compile(r"^(?:fenetre(?: active| ouverte)?|document|page|champ|texte|mail|message|ordinateur|pc|ordi|curseur|"
                  r"fenetre ou je suis|logiciel|application|appli)$")


def depart(text: str) -> Depart | None:
    """Cette phrase demande-t-elle une dictée ? None : autre chose (« prends note que… » est à retenir)."""
    orig = " ".join(str(text or "").replace("’", "'").split())
    f = fold(orig)
    m = _NOTE.match(f)
    if m:
        suite = orig[m.start("suite"):]
        if re.fullmatch(rf"{SUF}[\s.!?]*", fold(suite)):
            return Depart("note")
        suite = suite.lstrip()
        if suite[0] in ".,:;":                      # « prends note : acheter du pain » : la note a commencé
            suite = suite.strip(" .,:;")
            return Depart("note", consigne=suite) if _CONSIGNE.match(fold(suite)) and len(suite.split()) < 7 \
                else Depart("note", debut=suite)
        return None                                 # « prends note que… », « prends des notes sur… » : pas une dictée
    m = _CURSEUR.match(f)
    if not m:
        return None
    suite, ou = orig[m.start("suite"):], ""
    nu = _NU.match(f[:m.start("suite")].rstrip())
    apres = fold(suite).lstrip(" .,:;!?…")
    if nu and apres and not re.fullmatch(SUF + r"[\s.!?]*", " " + apres) and not suite.startswith(" ") \
            and (nu.group("art") or suite[0] in ",?!" and _BAVARDE.match(apres)):
        return None                                 # « la dictée, c'était dur » : il en parle
    if nu and suite.rstrip().endswith("?") and not apres:
        return None                                 # « la dictée ? »
    if re.match(r"[\w']", suite):                   # le mot n'était pas fini (« dictes-moi », « dicteur »)
        return None
    d = _DANS.match(fold(suite))
    if d:
        ou = suite[d.start("ou"):d.end("ou")].strip()
        ou = ou[:len(ou) - len(m2.group(0))] if (m2 := re.search(SUF + r"$", fold(ou))) and m2.group(0) else ou
        if _AUTRE_USAGE.search(fold(ou)):           # « écris ce que je dis dans un fichier » : note, puis le cerveau range
            return Depart("note", consigne="mets-le" + suite)
        if len(ou.split()) > 5 or re.search(r"\b(?:et|puis)\b", fold(ou)):       # « … dans Word et ouvre Chrome »
            return None
        if _ICI.match(fold(ou)):
            ou = ""
        suite = suite[d.start("suite"):]
    if re.fullmatch(rf"{SUF}[\s.!?…:,]*", fold(suite)):
        return Depart("curseur", ou=ou)
    if suite.lstrip()[0] not in ".,:;!?…":
        return Depart("note", consigne=suite.strip(" .")) if m.group("douce") and _CONSIGNE.match(fold(suite.strip())) \
            and len(suite.split()) < 12 else None   # « je te dicte un mail pour Marie »
    reste = suite.strip(" .,:;!?…")
    if not d and m.group("douce") and len(reste.split()) < 9 and _CONSIGNE.match(fold(reste)) \
            and re.match(r"(?:c'est|pour|un|une|fais|mets|envoie|range|enregistre|copie|ajoute)\b", fold(reste)):
        return Depart("note", consigne=reste)       # « prends en dictée, un mail pour Sophie »
    return Depart("curseur", ou=ou, debut=suite.lstrip(" .,:;!?…"))


# --------------------------------------------------------------------------- ponctuation parlée
_OUVRE, _FERME = r"ouvr(?:ez|e|es|ir|er)", r"ferm(?:ez|e|es|er)"
_PARLE = [                                          # du plus long au plus court : (mots, signe)
    ("trois petits points", "…"), ("points de suspension", "…"), ("point de suspension", "…"),
    ("point d'interrogation", "?"), ("point d'exclamation", "!"), ("point virgule", ";"),
    ("deux points", ":"), ("2 points", ":"), ("point final", "."),
    ("nouveau paragraphe", "\n\n"), ("(?:saute|sautez|sauter) une ligne", "\n\n"),
    ("(?:va|vas|allez|passe|passez|retour|retourne|reviens) a la ligne", "\n"), ("a la ligne", "\n"),
    ("nouvelle ligne", "\n"),
    (_OUVRE + r" (?:les |des )?guillemets?", "«"), (_FERME + r" (?:les |des )?guillemets?", "»"),
    (_OUVRE + r" (?:la |les |une |des )?parentheses?", "("), (_FERME + r" (?:la |les |une |des )?parentheses?", ")"),
    ("trait d'union", "-"), ("tiret (?:du )?bas", "_"), ("underscore", "_"), ("tiret", "– "),
    ("arobase|arobas|arobaze", "@"), ("nouvelle puce", "•"), ("puce", "•"), ("virgule", ","), ("point", "."),
]
_PARLE = [(re.compile(p), s) for p, s in _PARLE]
_DET = set("un une le la les l ce cet cette ces de du des d mon ma mes ton ta tes son sa ses notre votre nos vos leur leurs "
           "chaque quel quelle quels aucun aucune au aux premier premiere deuxieme troisieme dernier derniere bon mauvais "
           "petit grand autre meme seul tout quelque second nouveau gros demi sans par en tel beau joli".split())
_PAS_POINT = _DET | set("rond mi fait faire fais faisons mise ne marque marquer cuit a quel ni".split())
_APRES_POINT = set("important importants fort forts faible faibles commun communs noir noirs mort morts culminant central "
                   "cle cles critique critiques essentiel essentiels positif positifs negatif negatifs sensible sensibles "
                   "precis g zero relais presse".split())
_PAS_DEUX_POINTS = _DET | set("marque marques marquer gagne gagner gagnes perdu perdre perds ajoute ajouter retire vaut a ont "
                              "as ai avec sur obtenu entre aborder aborde abordes souleve soulever evoque evoquer discute discuter "
                              "traite traiter manque manquait voir vu reste encore ces trente quarante "
                              "vingt".split())
_PAS_LIGNE = set("va vas aller allez alle passe passer passez reviens revenir retourne retour peche pecher pecheur attention "
                 "jusqu est sera".split())
_APRES_LIGNE = set("de du des d numero verte rouge bleue droite directe".split())
_APRES_PUCE = set("electronique sim gps graphique rfid savante".split())
_SUJET = set("faut de d a pour je tu il elle on vous nous doit doivent peut peux va vais".split())
_TLD = {"com", "fr", "net", "org", "eu", "io", "be", "ch", "ca", "co", "info"}
_SITE = {"com", "fr", "net", "org", "eu", "io"}     # hors adresse mail : « point ça va », « point info » sont des phrases
_FICHIER = {"pdf", "docx", "xlsx", "pptx", "txt", "zip", "jpg", "jpeg", "png", "mp3", "mp4", "csv", "html", "json"}
_TOUJOURS_MOT = re.compile(r"point (?:par point|barre\b|de (?!toute|toutes|plus|rien|temps|mon cote)\w|d'(?!ailleurs|accord|abord|ici|apres)\w)")
_PONCT = ".,;:!?…"
# mots de tous les jours : seuls eux perdent la majuscule que Whisper met au début de chaque morceau (un nom propre la garde)
_COURANTS = set("je j tu t il elle on nous vous ils elles le la les l un une des du de d et ou mais donc or ni car que qu qui "
                "dont quand comme si ce c cet cette ces ca mon ma mes ton ta tes son sa ses notre nos votre vos leur leurs "
                "au aux en dans sur sous avec sans pour par vers chez entre puis alors ensuite apres avant aussi encore "
                "parce afin lorsque pendant depuis jusqu meme tout tous toute toutes tres plus moins bien pas ne n s y a "
                "aujourd demain hier maintenant merci bonne bon voici voila est sont peux peut faut lundi mardi mercredi jeudi vendredi "
                "samedi dimanche janvier fevrier avril mai juin juillet aout septembre octobre novembre decembre vers environ "
                "surtout seulement sinon enfin chaque quelques deux trois quatre cinq dix soit cela celui celle ceux".split())
_SUITES = set("que qu qui dont et ou ni car parce afin".split())    # une phrase ne commence pas là : le morceau continue


@dataclass
class _Bout:
    mot: str = ""
    signe: str = ""
    dit: bool = False                               # signe prononcé (sinon : mis par la transcription)
    brut: bool = False                              # adresse mail, site : à laisser tel quel

    @property
    def f(self) -> str:
        return fold(self.mot)


def _decoupe(brut: str) -> list[_Bout]:
    out: list[_Bout] = []
    text = unicodedata.normalize("NFC", str(brut or "")).replace("’", "'").replace("...", "…").replace(NBSP, " ").replace("\u202f", " ")
    text = re.sub(r"\b(point)-(virgule)\b", r"\1 \2", text, flags=re.I)
    for c in text.split():
        m = re.match(r"^([«“(\[]*)(.*?)([.,;:!?…»”)\]]*)$", c, flags=re.S)
        avant, mot, apres = m.groups()
        if mot in ("M", "MM", "Dr", "St") and apres.startswith("."):
            mot, apres = mot + ".", apres[1:]
        out += [_Bout(signe={"“": "«", "[": "["}.get(s, s)) for s in avant]
        if mot:
            out.append(_Bout(mot=mot))
        out += [_Bout(signe={"”": "»"}.get(s, s)) for s in apres]
    return out


def _nombre(mot: str) -> bool:
    return bool(mot) and mot not in ("un", "une") and number(mot) is not None


def _tete(mot: str) -> str:
    """« d'argent » → « d », « qu'il » → « qu » : ce qui compte pour juger du voisinage."""
    return mot.split("'")[0]


def _garde(signe: str, mots: str, avant: str, apres: str, seul: bool, liste: bool = False, suite: str = "") -> bool:
    """Le mot est-il ici un vrai mot (« un point important », « la virgule manque ») plutôt qu'une ponctuation ?"""
    if seul:
        return False
    prec = avant.split("'")[-1] if avant else ""
    if signe == ",":
        return prec in _DET or apres == "flottante"
    if signe == "." and mots == "point":
        return apres not in _TLD and (prec in _PAS_POINT or prec in ("0", "1", "zero") or _nombre(prec) and _nombre(apres)
                                      or _tete(apres) in _APRES_POINT or bool(_TOUJOURS_MOT.match("point " + suite))
                                      or not avant and apres in ("sur", "du", "des"))
    if signe == ":":
        return prec in _PAS_DEUX_POINTS or _nombre(prec) or _tete(apres) in _APRES_POINT or _tete(apres) in ("de", "d")
    if signe == "\n" and mots.endswith("a la ligne"):
        return prec in _PAS_LIGNE or bool(avant) and mots != "a la ligne" or _tete(apres) in _APRES_LIGNE or apres.isdigit()
    if signe == "•":
        return mots == "puce" and bool(avant) and not liste or prec in _DET or apres in _APRES_PUCE
    if signe in "«»()":
        return prec in _SUJET
    return prec in _DET


def _reperer(items: list[_Bout], veille: str) -> list[_Bout]:
    """Remplace les mots de ponctuation par leur signe. veille : dernier mot déjà tapé, s'il n'est pas ponctué."""
    out: list[_Bout] = []
    seuls = _que_des_signes(items)                  # « virgule » dit tout seul : jamais un mot
    i = 0
    while i < len(items):
        if not items[i].mot:
            out.append(items[i])
            i += 1
            continue
        trouve = None
        for n in range(4, 0, -1):
            bloc = items[i:i + n]
            if len(bloc) < n or not all(b.mot for b in bloc):
                continue
            mots = " ".join(b.f for b in bloc)
            for rule, signe in _PARLE:
                if rule.fullmatch(mots):
                    trouve = (n, mots, signe)
                    break
            if trouve:
                break
        if trouve:
            n, mots, signe = trouve
            avant = out[-1].f if out and out[-1].mot else ("" if out else veille)
            suivant = items[i + n] if i + n < len(items) else None
            apres = suivant.f if suivant is not None and suivant.mot else ""
            va = 1 if avant in ("un", "une") else number(avant) if avant else None
            vp = number(apres) if apres else None
            if (signe == "," or signe == "." and avant.isdigit() and apres.isdigit()) and va is not None and vp is not None \
                    and not (len(out) > 1 and out[-2].mot and number(out[-2].f) is not None):    # « 3 virgule 5 »
                if out and out[-1].mot and out[-1].f == avant:
                    out[-1] = _Bout(mot=f"{avant if avant.isdigit() else va}{signe}{suivant.mot if apres.isdigit() else vp}")
                    i += n + 1
                    continue
            if not (signe == "," and _nombre(avant) and _nombre(apres)) and not _garde(
                    signe, mots, avant, apres, seuls, liste=any(b.signe == "•" for b in out),
                    suite=" ".join(b.f for b in items[i + n:i + n + 3] if b.mot)):
                out.append(_Bout(signe=signe, dit=True))
                i += n
                continue
            out += items[i:i + n]
            i += n
            continue
        out.append(items[i])
        i += 1
    return out


def _que_des_signes(items: list[_Bout]) -> bool:
    """Le morceau entier n'est que de la ponctuation dite (« virgule », « point à la ligne ») ?"""
    reste = " ".join(b.f for b in items if b.mot)
    while reste:
        for rule, _ in _PARLE:
            m = rule.match(reste)
            if m and (m.end() == len(reste) or reste[m.end()] == " "):
                reste = reste[m.end():].strip()
                break
        else:
            return False
    return True


def _adresse(mot: str) -> str:
    """Un morceau d'adresse : sans accents ni majuscules, traits d'union gardés."""
    return "".join("-" if c == "-" else f for c, f in zip(mot, fold(mot)))


def _adresses(items: list[_Bout]) -> list[_Bout]:
    """« jean point dupont arobase gmail point com » → « jean.dupont@gmail.com » ; « jarvis point com » → « jarvis.com »."""
    lien = {".": ".", "_": "_", "-": "-", "– ": "-"}
    out = [b for i, b in enumerate(items)           # les signes mis par la transcription autour de l'arobase
           if not (b.signe and not b.dit and (i + 1 < len(items) and items[i + 1].signe == "@"
                                              or i and items[i - 1].signe == "@"))]
    i = 0
    while i < len(out):
        if out[i].signe == "@" and 0 < i < len(out) - 1 and out[i - 1].mot and out[i + 1].mot:
            a, z = i - 1, i + 1
            while a >= 2 and out[a - 1].dit and out[a - 1].signe in lien and out[a - 2].mot:
                a -= 2
            while z + 2 < len(out) and out[z].f.split(".")[-1] not in _TLD and out[z + 1].dit \
                    and out[z + 1].signe in lien and out[z + 2].mot:
                z += 2
            mot = "".join(_adresse(b.mot) if b.mot else lien.get(b.signe, b.signe) for b in out[a:z + 1])
            out[a:z + 1] = [_Bout(mot=mot, brut=True)]
            i = a
        elif out[i].signe == "." and out[i].dit and 0 < i < len(out) - 1 and out[i - 1].mot and out[i + 1].mot \
                and (out[i + 1].f in _SITE | _FICHIER or out[i - 1].f == "www"):
            out[i - 1:i + 2] = [_Bout(mot=f"{out[i - 1].mot}.{_adresse(out[i + 1].mot)}", brut=True)]
            i -= 1                                  # « www point google point com » : la suite s'y ajoute
        i += 1
    return out


def _absorber(items: list[_Bout]) -> list[_Bout]:
    """La transcription ponctue aussi (« Bonjour, virgule, je… ») : la ponctuation dite efface celle qui la touche."""
    out: list[_Bout] = []
    i = 0
    while i < len(items):
        if not items[i].signe:
            out.append(items[i])
            i += 1
            continue
        j = i
        while j < len(items) and items[j].signe:
            j += 1
        groupe = items[i:j]
        i = j
        if not any(b.dit for b in groupe):
            out += groupe
            continue
        ponct = any(b.dit and b.signe in _PONCT for b in groupe)
        deja = False                                # un signe dit a-t-il déjà été passé ?
        for b in groupe:
            if b.dit:
                deja = True
                out.append(b)
            elif b.signe not in _PONCT:
                out.append(b)
            elif not ponct and not deja and b.signe != ",":       # « … demain. À la ligne. » : le point reste
                if not any(x.dit and x.signe in "-_@»)" for x in groupe):
                    out.append(b)
            elif not ponct and deja and b.signe in ".!?…" and out[-1].signe in "»)" and j == len(items):
                out.append(b)                       # « … fermez les guillemets. » : le point finit la phrase
    return out


def _fin_de_phrase(text: str) -> bool:
    t = text.rstrip()
    return not t or t.rstrip(" »)" + NBSP)[-1:] in (".", "!", "?", "…") or text.rstrip(" ").endswith("\n")


def _majuscule(mot: str, haut: bool) -> str:
    return (mot[:1].upper() if haut else mot[:1].lower()) + mot[1:]


def formater(brut: str, avant: str = "", auto: bool = False, phrase: bool = True) -> tuple[str, bool]:
    """Ajoute un morceau transcrit au texte déjà dicté. Renvoie (texte entier, son dernier signe vient-il de la
    transcription) ; `auto` est ce second renvoi du morceau d'avant : le signe est repris s'il est démenti par la
    suite (« … demain. » puis « virgule », ou « … te dire. » puis « que je viens »).
    phrase=False : texte court à taper tel quel (« tape bonjour Paul »), sans majuscule ni point ajoutés."""
    items = _decoupe(brut)
    if not any(b.mot for b in items):               # un souffle transcrit « … » : rien
        return avant, auto
    pris = ""
    if auto and avant and avant[-1] in _PONCT:
        pris = avant[-1]
        avant = avant[:-1].rstrip(NBSP)
    dernier = re.search(r"([\w'-]+)$", avant) if not pris else None
    items = _reperer(items, fold(dernier.group(1)) if dernier else "")
    if pris:
        tete = items[0]
        if tete.mot:
            from .ecoute import unfinished
            suite = tete.mot[:1].islower() or _tete(tete.f) in _SUITES or unfinished(avant.split("\n")[-1] + ".")
            if not (suite and pris in ".…"):
                items.insert(0, _Bout(signe=pris))
        else:
            items.insert(0, _Bout(signe=pris))
    items = _absorber(_adresses(items))
    while not phrase and items and items[-1].signe == "." and not items[-1].dit:
        items.pop()
    out, colle, coupe = avant, False, True         # coupe : la majuscule qui suit vient du découpage, pas de la phrase
    for n, b in enumerate(items):
        if b.mot:
            espace = "" if not out or colle or out[-1] in " \n([" + NBSP else " "
            mot = b.mot
            if phrase and not b.brut and not re.search(r"[@/\\]|\w\.\w", mot):
                if _fin_de_phrase(out):
                    mot = _majuscule(mot, True)
                elif coupe and mot[:1].isupper() and not mot[1:2].isupper() and _tete(b.f) in _COURANTS and "." not in mot:
                    mot = _majuscule(mot, False)
            out += espace + mot
            colle = coupe = False
            continue
        s, colle = b.signe, False
        coupe = coupe or b.dit
        if s in ("\n", "\n\n"):
            out = out.rstrip(" ") + s
        elif s == "•":
            out = out.rstrip(" ") + ("\n" if out.strip(" ") and not out.rstrip(" ").endswith("\n") else "") + "• "
        elif s == "– ":
            out = out.rstrip(" ")
            out += "- " if not out or out.endswith("\n") else " - "
        elif s in "-_@":
            out, colle = out.rstrip(" ") + s, True
        elif s == "«":
            out += ("" if not out or out[-1] in " \n([" else " ") + "«" + NBSP
        elif s in "([":
            out += ("" if not out or out[-1] in " \n" + NBSP else " ") + s
        elif s in ";:!?»":
            serre = not out or out[-1] in " \n" + NBSP or s in "!?" and out[-1] in "!?"
            out += s if serre else NBSP + s
        else:                                       # . , … ) ]
            out = out.rstrip(" ") + s
    fin = items[-1] if items else None
    return out, bool(fin is not None and fin.signe and not fin.dit and fin.signe in _PONCT)


# --------------------------------------------------------------------------- ordres pendant la dictée
_CA = r"(?:ca|sa|cela|le|la)"
_EFFACE = r"(?:non )?(?:efface[srz]?|effacer|supprime[srz]?|enleve[srz]?|retire[srz]?)"
_FIN = rf"(?:fin de (?:la )?{D}|{D} terminee?|stop(?:pe)? (?:la |le )?(?:{D}|mode clavier)|" \
       rf"(?:arrete[srz]?|termine[srz]?|quitte[srz]?|coupe[srz]?|finis|ferme[srz]?) (?:de )?(?:la |le |ma )?(?:mode )?{D}|" \
       rf"(?:arrete[srz]?|termine[srz]?|quitte[srz]?|coupe[srz]?) (?:le )?mode clavier)"
# isolée par la ponctuation, la fin peut avoir un mot devant : « bon, on arrête la dictée », « dictée finie »
_FIN_SEULE = rf"(?:(?:bon|allez|ok|voila|on) )*(?:{_FIN}|(?:c'est |j'ai )?finie? (?:de )?(?:la |le |ma )?{D}|{D} finie?)"
# « il a arrêté la dictée », « il faut arrêter la dictée » : du texte
_RECIT = set("a ai as ont avons avez avait avais aurait ete est sont faut va vais vas veut veux peut peux doit dois d de pour il elle "
             "ils elles je tu nous vous ne n qui que pas jamais faire fait".split())
_VAGUE = set("tout toute tous toutes ca cela le la les l toi moi vous rien".split())
_CASSE = re.compile(r"(?:mets|met|mettez|ecris) (?:une (?:majuscule|maj) (?:a|sur) (?P<y>.+)|(?P<x>.+?) en (?P<quoi>majuscules?|minuscules?|capitales))")
# reconnus aussi au milieu d'un morceau, s'ils sont isolés par la ponctuation
_MILIEU = [
    ("fin", re.compile(_m(_FIN_SEULE) + r"(?:\W+jarvis)?")),
    ("effacer", re.compile(_m(rf"{_EFFACE} {_CA}"))),
    ("phrase", re.compile(_m(rf"{_EFFACE} (?:la |ma )(?:derniere )?phrase(?: precedente)?"))),
    ("mots", re.compile(_m(rf"{_EFFACE} (?:le |les |mes )?(?P<n>\w+ )?derniers? mots?|{_EFFACE} le mot(?: precedent)?"))),
    ("ligne", re.compile(_m(rf"{_EFFACE} (?:la |le )(?:derniere |dernier )?(?:ligne|paragraphe)"))),
    ("remplacer", re.compile(r"(?:(?P<sur>remplace[srz]?|corrige[srz]?)|change[srz]?)\W+(?P<x>.+?)\s+(?:par|en)\s+(?P<y>.+?)"
                             r"(?P<partout>\W+partout)?")),
]
# reconnus seulement si le morceau entier ne dit que cela : « j'ai fini le devis », « annule le rendez-vous » sont du texte
_SEULS = [
    ("fin", re.compile(_m(r"(?:stop|arrete(?: toi)?|j'ai fini|termine|j'ai termine|c'est fini|merci jarvis|c'est bon jarvis|stop jarvis)"))),
    ("annuler", re.compile(_m(r"(?:annule[srz]?|annuler|reviens en arriere|annule (?:ca|sa|la correction))"))),
    ("relire", re.compile(_m(r"(?:relis|relit|relire|relie|relis (?:moi )?(?:ca|sa|tout|le texte)|relis moi|qu'est ce que j'ai dit)"))),
    ("tout", re.compile(_m(rf"{_EFFACE} tout"))),
    ("majuscules", re.compile(_m(r"(?:(?:mets|met|ecris|passe) )?(?:(?:ca|sa|le|la|tout) )?(?:tout )?en (?:majuscules?|lettres capitales)"))),
    ("minuscules", re.compile(_m(r"(?:(?:mets|met|ecris|passe) )?(?:(?:ca|sa|le|la|tout) )?(?:tout )?en minuscules?"))),
    ("propre", re.compile(_m(r"(?:(?:mets|met|remets) (?:(?:moi|le|la|ca|sa|tout|tout ca|le texte) )*au propre|corrige (?:le |ce )?texte)"))),
]


def ordres(brut: str, dicte: str = "") -> list[tuple[str, dict]]:
    """Le morceau, découpé en texte à taper et en ordres : [(« texte », {brut}), (« effacer », {}), …]."""
    orig = " ".join(str(brut or "").replace("’", "'").split())
    m = re.match(r"^\W*(?:(?:hey|he|ok|dis) )?jarvis\W+(?=\w)", fold(orig))
    if m and all(g != "texte" for g, _ in ordres(orig[m.end():], dicte)):
        orig = orig[m.end():]                       # « Jarvis, fin de dictée »
    f = fold(orig)
    entier = f.strip(" .,;:!?…")
    for genre, rule in _SEULS:
        if rule.fullmatch(entier):
            return [(genre, {})]
    m = _CASSE.fullmatch(entier)                    # « mets Paul en majuscules », « mets une majuscule à monde »
    if m:
        g = "x" if m.group("x") else "y"
        d0 = f.index(entier)
        x = orig[d0 + m.start(g):d0 + m.end(g)]
        if _trouver(dicte, x):
            y = _majuscule(x, True) if g == "y" else x.lower() if m.group("quoi").startswith("min") else x.upper()
            return [("remplacer", {"x": x, "y": y, "partout": False, "tel": True})]
    out: list[tuple[str, dict]] = []
    debut = 0                                       # début du texte pas encore rendu
    for m in re.finditer(r"[^.,;:!?…]+", f):        # chaque groupe entre deux ponctuations
        g = m.group(0)
        clause = g.strip()
        a = m.start() + len(g) - len(g.lstrip())
        if a < debut or not clause:                 # « Quoi ? ! » : rien entre deux signes
            continue
        trouve = None
        for genre, rule in _MILIEU:
            # « stop, dictée », « remplace Paul, par Pierre » : l'ordre peut traverser une virgule
            r = rule.fullmatch(clause)
            fin = a + len(clause)
            if r is None and genre in ("fin", "remplacer"):
                bout = re.match(r"[^.;:!?…]+", f[a:]).group(0).rstrip(" ,")
                r, fin = rule.fullmatch(bout), a + len(bout)
            if r is None:
                continue
            infos: dict = {}
            if genre == "remplacer":
                infos = {"x": orig[a + r.start("x"):a + r.end("x")].strip(" \"«»,"),
                         "y": orig[a + r.start("y"):a + r.end("y")].strip(" \"«»,"), "partout": bool(r.group("partout"))}
                if not r.group("sur") and fold(infos["x"]) in _VAGUE:
                    continue                        # « change tout en bleu » : du texte
                if not (_trouver(dicte, infos["x"]) or r.group("sur") and " par " in clause and fin >= len(f.rstrip(" .,;:!?…")) and not a):
                    continue                        # rien de tel dans le texte : c'est du texte à taper
            elif genre == "mots":
                n = (r.groupdict().get("n") or "").strip()
                nombre = int(n) if n.isdigit() else UNITS.get(n, 1)
                infos = {"n": max(1, min(nombre, 50))}
            if genre not in ("fin", "remplacer") and re.search(r":\W*$|\"\s*$", f[:a]):
                continue                            # « il m'a dit : efface ça » : une citation
            trouve = (genre, infos, fin)
            break
        if trouve is None and clause:               # « … et voilà fin de dictée » : la fin ferme aussi sans ponctuation
            r = re.search(r"\s(" + _m(_FIN) + r")$", clause)
            if r and not f[m.end():].strip(" .,;:!?…") and key(clause[:r.start()] or "x").split()[-1] not in _RECIT:
                avant = orig[debut:a + r.start()].strip()
                return out + ([("texte", {"brut": avant})] if avant else []) + [("fin", {})]
        if trouve is None:
            continue
        genre, infos, fin = trouve
        avant = orig[debut:a].strip()
        if re.search(r"\w", avant):
            out.append(("texte", {"brut": avant}))
        out.append((genre, infos))
        if genre == "fin":
            return out
        debut = fin + len(re.match(r"[\s.,;:!?…]*", f[fin:]).group(0))
    reste = orig[debut:].strip()
    if re.search(r"\S", reste):
        out.append(("texte", {"brut": reste}))
    return out


def _trouver(texte: str, x: str) -> list[tuple[int, int]]:
    """Où se trouve x (mots entiers, sans accents ni majuscules) dans le texte dicté."""
    # « cœur » plié donne « cor » : le « oe » de l'un vaut le « œ » de l'autre
    cherche = r"[\s\-]+".join(re.escape(w).replace("oe", "oe?") for w in
                              fold(x.replace("œ", "oe").replace("Œ", "oe")).strip(" .,;:!?…").split())
    if not cherche or not texte:
        return []
    return [m.span() for m in re.finditer(rf"(?<!\w){cherche}(?!\w)", fold(texte))]


def _remplacer(texte: str, x: str, y: str, partout: bool = False, tel: bool = False) -> str:
    places = _trouver(texte, x)
    y = y.strip(" .,;:!?…")
    y = y if tel else formater(y, phrase=False)[0]  # « par Pierre virgule »
    for a, z in reversed(places if partout else places[-1:]):
        neuf = y
        if tel:
            pass
        elif texte[a:a + 1].isupper() and _fin_de_phrase(texte[:a]):
            neuf = _majuscule(neuf, True)
        elif neuf[:1].isupper() and _tete(fold(neuf)) in _COURANTS and not _fin_de_phrase(texte[:a]):
            neuf = _majuscule(neuf, False)
        texte = texte[:a] + neuf + texte[z:]
    return texte


def _sans_mots(texte: str, n: int) -> str:
    for _ in range(n):
        texte = re.sub(r"[ \u00a0]*[\w'’\-@.]*\w[^\w]*$", "", texte)
    return texte


def _sans_phrase(texte: str) -> str:
    t = re.sub(r"[\s.!?…»)\u00a0]+$", "", texte)
    fins = [m.end() for m in re.finditer(r"(?<!\bM)(?<!\bMM)(?<!\bDr)(?<!\bSt)[.!?…]+(?:\u00a0?[»)])*(?=[\s\u00a0])|\n", t)]
    return texte[:fins[-1]] if fins else ""


# --------------------------------------------------------------------------- la séance
class Dictee:
    """Une dictée en cours. ecrire(texte) tape au curseur, effacer(n) recule de n caractères ; les deux lèvent une
    erreur s'ils échouent. pret() : la bonne fenêtre est-elle devant ? dire(texte) : parole (ou écrit si voix coupée)."""

    def __init__(self, ecrire, effacer, pret=None, dire=None, propre=None):
        self.ecrire, self.effacer = ecrire, effacer
        self.pret = pret or (lambda: True)
        self.dire = dire or (lambda texte: None)
        self.propre = propre
        self.texte = ""                             # ce qui doit être à l'écran
        self.tape = ""                              # ce qui y est vraiment
        self.auto = False
        self.ajouts: list[tuple[str, bool]] = []    # le texte avant chaque morceau : « efface ça »
        self.passe: list[tuple] = []                # l'état avant chaque ordre : « annule »
        self.fini = False
        self.souci = ""

    # --- écran
    def _montrer(self) -> bool:
        """Amène l'écran à `texte` : efface ce qui change à la fin, tape le reste. Faux si rien n'a pu être tapé :
        le texte est gardé et repart au morceau suivant."""
        if self.texte == self.tape:
            return True
        ancien = self.souci
        try:
            if not self.pret():
                raise RuntimeError("la fenêtre de la dictée n'est plus devant")
            n = 0
            while n < min(len(self.texte), len(self.tape)) and self.texte[n] == self.tape[n]:
                n += 1
            if len(self.tape) > n:
                self.effacer(len(self.tape) - n)
                self.tape = self.tape[:n]
            if self.texte[n:]:
                rendu = self.ecrire(self.texte[n:])
                if str(rendu or "").startswith("ERREUR"):
                    raise RuntimeError(str(rendu)[9:])
            self.tape, self.souci = self.texte, ""
            return True
        except Exception as e:
            self.souci = str(e) or type(e).__name__
            print(f"[dictée] pas tapé : {type(e).__name__}: {e}")
            if not ancien:                          # dit une fois, pas à chaque morceau
                self.dire("Je n'arrive pas à écrire dans la fenêtre. Je garde ton texte.")
            return False

    # --- morceaux et ordres
    def recevoir(self, brut: str) -> None:
        for genre, infos in ordres(brut, self.texte):
            if genre == "texte":
                self.ajouter(infos["brut"])
            else:
                self.ordre(genre, infos)
            if self.fini:
                break
        self._montrer()

    def ajouter(self, brut: str) -> None:
        texte, auto = formater(brut, self.texte, self.auto)
        if texte != self.texte:
            self._garder()
            self.ajouts.append((self.texte, self.auto))
            self.texte, self.auto = texte, auto

    def _garder(self) -> None:
        self.passe = (self.passe + [(self.texte, self.auto, list(self.ajouts))])[-50:]

    def _changer(self, texte: str, auto: bool = False) -> None:
        if texte != self.texte:
            self._garder()
        self.texte, self.auto = texte, auto

    def ordre(self, genre: str, infos: dict) -> None:
        if genre == "fin":
            self.fini = True
        elif genre == "annuler":
            if self.passe:
                self.texte, self.auto, self.ajouts = self.passe.pop()
            else:
                self.dire("Il n'y a rien à annuler.")
        elif genre == "relire":
            self._montrer()
            self.dire(self.texte.strip() or "Tu n'as encore rien dicté.")
        elif not self.texte:
            self.dire("Il n'y a encore rien de dicté.")
        elif genre == "effacer":
            self._garder()
            self.texte, self.auto = self.ajouts.pop() if self.ajouts else (_sans_phrase(self.texte), False)
        elif genre == "tout":
            self._changer("")
            self.ajouts = []
        elif genre in ("phrase", "mots", "ligne"):
            neuf = _sans_phrase(self.texte) if genre == "phrase" else _sans_mots(self.texte, infos["n"]) if genre == "mots" \
                else self.texte.rstrip().rpartition("\n")[0]
            self._changer(neuf)
            self.ajouts = [a for a in self.ajouts if len(a[0]) < len(neuf) and neuf.startswith(a[0])]
        elif genre in ("majuscules", "minuscules"):
            debut = len(os.path.commonprefix([self.ajouts[-1][0], self.texte])) if self.ajouts else 0
            fin = self.texte[debut:]
            self._changer(self.texte[:debut] + (fin.upper() if genre == "majuscules" else fin.lower()), self.auto)
        elif genre == "remplacer":
            if not _trouver(self.texte, infos["x"]):
                self.dire(f"Je ne trouve pas « {infos['x']} » dans ce que tu as dicté.")
                return
            neuf = _remplacer(self.texte, infos["x"], infos["y"], infos["partout"], infos.get("tel", False))
            self._changer(neuf, self.auto)          # les repères d'« efface ça » suivent, sinon l'ancien mot reviendrait
            self.ajouts = [(a if neuf.startswith(a) else _remplacer(a, infos["x"], infos["y"], infos["partout"], infos.get("tel", False)), auto)
                           for a, auto in self.ajouts]
        elif genre == "propre":
            self._montrer()
            neuf = None
            try:
                neuf = self.propre(self.texte) if self.propre else None
            except Exception as e:
                print(f"[dictée] mise au propre : {type(e).__name__}: {e}")
            if not neuf:
                self.dire("Je n'ai pas pu mettre au propre. Ton texte n'a pas bougé.")
                return
            self._changer(neuf + re.search(r"\s*$", self.texte).group(0))        # « … à la ligne » : le retour reste
            self.ajouts = []

    def bilan(self) -> str:
        n = len(re.findall(r"\w+(?:['’-]\w+)*", self.texte))
        if not self.texte.strip():
            return "Dictée finie, rien n'a été écrit."
        if self.texte != self.tape:
            return "Dictée finie, mais je n'ai pas pu tout écrire."
        return f"Dictée finie, {n} mot{'s' if n > 1 else ''}."


# --------------------------------------------------------------------------- mise au propre, en local seulement
_PROPRE = ("Tu corriges un texte dicté à la voix. Corrige l'orthographe, les accords, la ponctuation, les majuscules et les "
           "mots visiblement mal transcrits. Ne change pas le sens, n'ajoute rien, ne réponds jamais au contenu, garde les "
           "retours à la ligne. Rends uniquement le texte corrigé, sans commentaire ni guillemets autour.")


def au_propre(texte: str, brain, poster=None) -> str | None:
    """Le texte corrigé par le modèle local (même Ollama que le cerveau), ou None. Jamais Claude : sans cerveau
    local, on ne touche à rien. brain.side impose une réponse en JSON : appel direct, en texte simple."""
    local = getattr(brain, "local", None) or brain
    url, modele = getattr(local, "url", ""), getattr(local, "model", "")
    if not str(url).endswith("/api/chat") or not modele or not texte.strip():
        return None
    if poster is None:
        import requests
        poster = requests.post
    corps = {**(local._speed() if hasattr(local, "_speed") else {}), "model": modele, "stream": False,
             "messages": [{"role": "system", "content": _PROPRE}, {"role": "user", "content": texte}]}
    if corps.get("think"):
        corps["think"] = False
    corps["options"] = {**(corps.get("options") or {}), "temperature": 0.1, "num_predict": max(200, len(texte))}
    r = poster(url, timeout=90, json=corps)
    r.raise_for_status()
    rendu = r.json()
    if rendu.get("done_reason") == "length":
        return None
    neuf = re.sub(r"<think>.*?</think>", "", rendu["message"].get("content") or "", flags=re.S).strip()
    if len(neuf) > 1 and neuf[0] in "\"«“" and neuf[-1] in "\"»”" and texte.strip()[0] not in "\"«“":
        neuf = neuf[1:-1].strip()
    if not neuf or not 0.5 < len(neuf) / len(texte.strip()) < 1.6:      # réponse au lieu d'une correction, texte coupé
        return None
    return neuf


# --------------------------------------------------------------------------- Windows : fenêtre visée et frappe
_SYSTEME = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow"}
_NOMS = {"vs code": ["visual studio code"], "navigateur": ["chrome", "edge", "firefox", "brave", "opera"],
         "bloc note": ["bloc notes", "notepad"], "bloc notes": ["bloc notes", "notepad"], "notepad": ["bloc notes", "notepad"],
         "gmail": ["gmail"], "libre office": ["libreoffice"], "blog note": ["bloc notes", "notepad"]}


class Bureau:
    """La fenêtre où il travaille : trouvée une fois au début, remise devant avant chaque frappe."""

    def __init__(self, user=None, nom: str = "Jarvis"):
        self.nom, self.u = nom, user
        if user is None and sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            u = ctypes.WinDLL("user32")                         # à part : les types posés ici ne gênent personne
            for f in ("GetForegroundWindow", "GetTopWindow", "GetWindow", "GetAncestor"):
                getattr(u, f).restype = wintypes.HWND
            u.GetTopWindow.argtypes = [wintypes.HWND]
            u.GetWindow.argtypes = u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
            for f in ("IsWindow", "IsWindowVisible", "IsIconic", "GetWindowTextLengthW"):
                getattr(u, f).argtypes = [wintypes.HWND]
            u.GetWindowTextW.argtypes = u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            self.u = u

    @property
    def present(self) -> bool:
        return self.u is not None

    def active(self) -> int:
        return int(self.u.GetForegroundWindow() or 0) if self.u else 0

    def titre(self, h: int) -> str:
        import ctypes
        buf = ctypes.create_unicode_buffer(300)
        self.u.GetWindowTextW(h, buf, 300)
        return buf.value

    def classe(self, h: int) -> str:
        import ctypes
        buf = ctypes.create_unicode_buffer(80)
        self.u.GetClassNameW(h, buf, 80)
        return buf.value

    def _pid(self, h: int) -> int:
        import ctypes
        pid = ctypes.c_ulong(0)
        self.u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        return int(pid.value)

    def a_jarvis(self, h: int) -> bool:
        """La forme, la fenêtre ou l'encadré de Jarvis : on n'y dicte pas."""
        pid = self._pid(h)
        if pid == os.getpid():
            return True
        try:
            import psutil
            ligne = " ".join(psutil.Process(pid).cmdline()).lower().replace("/", "\\")
            return any(x in ligne for x in ("jarvis.apercu", "\\jarvis\\fenetre", "\\jarvis\\apercu", "\\jarvis\\cartes"))
        except Exception:
            return self.titre(h) == self.nom

    def _cachee(self, h: int) -> bool:
        try:                                        # applis du Store en veille : « visibles » mais masquées
            import ctypes
            v = ctypes.c_int(0)
            ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(h), 14, ctypes.byref(v), 4)
            return bool(v.value)
        except Exception:
            return False

    def fenetres(self) -> list[int]:
        """Les fenêtres où l'on peut écrire, de la plus en avant à la plus en arrière (réduites comprises)."""
        out, h = [], int(self.u.GetTopWindow(None) or 0) if self.u else 0
        while h and len(out) < 200:
            if self.u.IsWindowVisible(h) and self.titre(h).strip() and self.classe(h) not in _SYSTEME \
                    and not self._cachee(h) and not self.a_jarvis(h):
                out.append(h)
            h = int(self.u.GetWindow(h, 2) or 0)    # GW_HWNDNEXT
        return out

    def cible(self, ou: str = "") -> int:
        """La fenêtre à viser : celle qui est devant, ou celle dont le nom est dit. 0 : aucune."""
        if not self.u:
            return 0
        if ou:
            noms = _NOMS.get(key(ou), [key(ou)])
            titres = [(h, key(self.titre(h))) for h in self.fenetres()]
            for test in (lambda t, n: t.endswith(" " + n) or t == n, lambda t, n: re.search(rf"\b{re.escape(n)}\b", t)):
                for h, t in titres:
                    if any(test(t, n) for n in noms):
                        return h
            return 0
        h = self.active()
        if h and self.classe(h) not in _SYSTEME and not self.a_jarvis(h):
            return h
        return next((x for x in self.fenetres() if not self.u.IsIconic(x)), 0)

    def devant(self, h: int) -> bool:
        a = self.active()
        return bool(a) and (a == h or int(self.u.GetAncestor(a, 3) or 0) == h)     # sa boîte de dialogue compte

    def revenir(self, h: int, attente: float = 0.8) -> bool:
        if not self.u or not h or not self.u.IsWindow(h):
            return False
        if self.devant(h):
            return True
        from . import fenetre
        for _ in range(2):
            fenetre.show(h)
            fin = time.monotonic() + attente / 2
            while time.monotonic() < fin:
                if self.devant(h):
                    time.sleep(0.1)                 # le curseur reprend sa place dans la fenêtre
                    return True
                time.sleep(0.04)
        return self.devant(h)

    # La dictée colle elle-même, retours à la ligne compris : une vraie touche Entrée enverrait le message dans une
    # messagerie, et une frappe lettre à lettre déclencherait les corrections automatiques de Word (les retours
    # arrière ne tomberaient plus juste). Le presse-papiers n'est rendu qu'à la fin : rendu tout de suite, une
    # application lente collait l'ancien contenu.
    _ancien: str | None = None                      # ce qu'il avait copié, à lui rendre
    _colle: str | None = None                       # ce que la dictée y a mis en dernier
    _quand = 0.0

    def _clavier(self):
        import pyautogui
        pyautogui.FAILSAFE = False                  # souris dans un coin : ce n'est pas un arrêt d'urgence ici
        if self.u and self.classe(self.active()) == "XLMAIN":
            pyautogui.press("f2")                   # Excel : sans cela, coller ou effacer remplace toute la cellule
        return pyautogui

    def ecrire(self, texte: str) -> str:
        from . import presse
        clavier = self._clavier()
        # dans un terminal, chaque retour à la ligne collé lancerait ce qui précède comme une commande
        terminal = self.u and re.search(r"cascadia|consolewindow|mintty|putty", str(self.classe(self.active())), re.I)
        texte = re.sub(r"\s*\n\s*", " ", texte) if terminal else texte.replace("\n", "\r\n")
        try:
            avant = presse.lire()
        except Exception:
            avant = None
        if avant is not None and avant != self._colle:
            self._ancien = avant                    # au début, ou s'il a copié autre chose entre-temps
        presse.copier(texte)
        self._colle, self._quand = texte, time.monotonic()
        clavier.hotkey("ctrl", "v")
        time.sleep(0.15)
        return "Texte tapé."

    def effacer(self, n: int) -> None:
        self._clavier().press("backspace", presses=n)

    def rendre(self) -> None:
        """Fin de la dictée : son presse-papiers d'avant revient, sauf s'il a copié autre chose depuis."""
        if self._colle is None or self._ancien is None:
            return
        time.sleep(max(0.0, 1.0 - (time.monotonic() - self._quand)))
        try:
            from . import presse
            if presse.lire() == self._colle:
                presse.copier(self._ancien)
        except Exception as e:
            print(f"[dictée] presse-papiers : {type(e).__name__}: {e}")
        self._ancien = self._colle = None


def hors_jarvis() -> None:
    """Avant de taper : si la fenêtre de Jarvis est devant (demande écrite dedans), on revient à celle d'avant."""
    if sys.platform != "win32":
        return
    b = Bureau()
    a = b.active()
    if a and b.classe(a) in _SYSTEME:
        raise RuntimeError("aucune fenêtre où écrire n'est devant")          # bureau, barre des tâches : rien ne serait tapé
    if not a or not b.a_jarvis(a):
        return
    h = b.cible()
    if not h:
        raise RuntimeError("aucune autre fenêtre que la mienne où écrire")
    if not b.revenir(h):
        raise RuntimeError("je n'arrive pas à revenir dans la fenêtre où écrire")


# --------------------------------------------------------------------------- au micro
ATTENTE = 60.0                                      # secondes de silence qui arrêtent la dictée
# note dictée, sur le texte sans accents ni majuscules : « fin de dictée » n'importe où, les autres formules à la fin
# seulement (« il a arrêté la dictée hier » reste dans la note)
FIN_NOTE = re.compile(rf"\b(?:fin de (?:la )?{D}|{D} terminee)\b"
                      rf"|(?:^|[.,;:!?…] |(?<! a)(?<! ai)(?<! as)(?<! ont)(?<! il)(?<! faut)(?<! de) ){_m(_FIN)}(?: jarvis)?(?=[\s.!?]*$)")
en_attente: Depart | None = None                    # dictée demandée par écrit : la boucle vocale la prend
lancer = None                                       # posé par la boucle vocale : la réveille
prevenir = None                                     # posé par la boucle vocale : prevenir(texte) l'écrit dans la fenêtre


def demander(d: Depart, essais: int = 60, pas: float = 0.5) -> None:
    """Dépose la demande et réveille le micro, plusieurs fois s'il le faut : la boucle vocale oublie un réveil
    reçu pendant qu'elle referme la conversation d'avant."""
    global en_attente
    en_attente = d

    def reveiller() -> None:
        global en_attente
        for _ in range(essais):
            if en_attente is not d or lancer is None:
                return
            lancer()
            time.sleep(pas)
        if en_attente is d:                         # jamais prise : oubliée, sinon elle partirait au prochain « Jarvis »
            en_attente = None
            if prevenir is not None:
                prevenir("Je n'ai pas pu commencer la dictée : le micro est occupé. Redemande-la-moi.")
    threading.Thread(target=reveiller, daemon=True, name="dictee").start()


def prendre() -> Depart | None:
    global en_attente
    d, en_attente = en_attente, None
    return d


def _pause(cfg: dict) -> float:
    try:
        return max(1.0, float(cfg.get("pause_dictee", 2.5) or 2.5))
    except (TypeError, ValueError):
        return 2.5


def ecouter(listener, attente: float = ATTENTE) -> str | None:
    """Un morceau : ce qu'il dit jusqu'à une pause (pause_dictee, 2,5 s). None : silence trop long, ou arrêté.
    Le détecteur de voix reste en service avec cette patience : sans lui, un ventilateur ou la télé repoussait la
    fin du morceau à 120 s."""
    pause, vad = _pause(getattr(listener, "cfg", {}) or {}), getattr(listener, "vad", None)
    tail = getattr(vad, "tail", None)
    try:
        if vad is None or tail is None:
            audio = listener.record(start_timeout=attente, max_seconds=60.0, silence=pause)
        else:
            cfg, vad.tail = listener.cfg, max(pause, tail)
            listener.cfg = {**cfg, "silence_fin": pause}
            try:
                audio = listener.record(start_timeout=attente, max_seconds=60.0)
            finally:
                listener.cfg, vad.tail = cfg, tail
    finally:
        listener._keep = True                       # ce qu'il dit pendant la transcription et la frappe n'est pas perdu
    return None if audio is None else listener.transcribe(audio)


def seance(core, listener, voice, beep, d: Depart, stop=None, bureau=None, propre=None, attente: float = ATTENTE) -> Dictee | None:
    """La dictée, sans jamais faire tomber la boucle vocale : une panne imprévue est dite et l'écoute continue."""
    try:
        return _seance(core, listener, voice, beep, d, stop, bureau, propre, attente)
    except Exception as e:
        print(f"[dictée] {type(e).__name__}: {e}")
        core.emit("dictee", "")
        core.emit("etat", "repos")
        core.emit("jarvis", "La dictée s'est arrêtée sur une panne.")
        voice.say("La dictée s'est arrêtée sur une panne.")
        return None
    finally:
        listener.cut = None                         # sa voix (le bilan) ne doit pas être prise pour une demande
        listener._keep = False


def _seance(core, listener, voice, beep, d: Depart, stop, bureau, propre, attente: float) -> Dictee | None:
    """Toute la dictée, du « prends la dictée » au bilan. Rien ne dépend de la voix de Jarvis : coupée, l'écran le dit."""
    bureau = bureau or Bureau(nom=core.config["assistant"]["nom"])
    cible = bureau.cible(d.ou)                      # avant de parler ou d'afficher quoi que ce soit
    if not cible:
        manque = (f"Je ne vois pas de fenêtre {d.ou} ouverte. Ouvre-la, puis redis-moi la dictée." if d.ou
                  else "Je ne vois aucune fenêtre où écrire.")
        core.emit("jarvis", manque)
        voice.say(manque)
        return None
    from .tools import annulation, gestes, numeros
    from .tools.registry import runtime
    runtime.demande += 1                            # une demande comme une autre : « encore », « annule ça » ne visent plus celle d'avant
    gestes.defilement.stop()                        # la page ne bouge plus sous le curseur
    numeros.effacer()                               # « 2 » dicté est du texte, et les étiquettes cachaient la page
    nom = " ".join(bureau.titre(cible).split())[:60]
    bandeau = f"✎ Dictée en cours{f' dans « {nom} »' if nom else ''}. Dis « fin de dictée » pour arrêter."

    def afficher() -> None:
        core.emit("etat", "écoute")
        core.emit("notification", bandeau)

    def dire(texte: str) -> None:
        core.emit("jarvis", texte)
        voice.say(texte)
        listener.cut = None
        listener._keep = False                      # sa propre voix ne se dicte pas
        afficher()

    def corriger(texte: str) -> str | None:
        core.emit("etat", "agit")
        core.emit("action", "Je mets ton texte au propre")
        try:
            return (propre or (lambda t: au_propre(t, core.brain)))(texte)
        finally:
            afficher()

    s = Dictee(bureau.ecrire, bureau.effacer, lambda: bureau.revenir(cible), dire, corriger)
    raison = ""
    bureau.revenir(cible)
    voice.say("Vas-y, je tape.")
    listener.cut = None
    beep(660)
    listener._keep = False
    afficher()
    vu = time.monotonic()                           # dernière fois qu'il a dit quelque chose
    try:
        if d.debut:
            s.recevoir(d.debut)
        while not s.fini:
            if stop is not None and stop.is_set():
                break
            listener.prefix = "✎ " + s.texte[-160:].replace("\n", " ") if s.texte else "✎"
            muet = time.monotonic() - vu            # un bruit sans paroles (ventilateur, choc) ne prolonge pas l'attente
            try:
                morceau = ecouter(listener, attente if muet < 1.0 else attente - muet) if muet < attente else None
            except Exception as e:                  # reconnaissance en panne : le texte déjà dit n'est pas perdu
                print(f"[dictée] écoute : {type(e).__name__}: {e}")
                raison = "Je n'arrive plus à t'entendre, j'arrête. "
                break
            if morceau is None:
                if not listener.cancel.is_set():
                    raison = "Je n'entends plus rien, j'arrête. "
                break
            if morceau.strip():
                s.recevoir(morceau)
                core.emit("dictee", "✎ " + s.texte[-300:])
                vu = time.monotonic()
    finally:
        listener.prefix = ""
        core.emit("dictee", "")
        core.emit("etat", "repos")
    if s.texte != s.tape:
        s._montrer()
    bilan = raison + s.bilan()
    if s.texte != s.tape:                           # rien ne se perd
        try:
            from . import presse
            presse.copier(s.texte)
            bilan += " Le texte est dans le presse-papiers."
        except Exception:
            bilan += " Le texte est dans ma fenêtre."
            core.emit("jarvis", s.texte)
    else:
        bureau.rendre()
    if s.tape:                                      # « annule ça » juste après : ce qu'elle a tapé s'efface
        ici = runtime.demande

        def defaire() -> None:
            if runtime.demande - ici > 1 or not bureau.revenir(cible):      # le curseur a pu bouger : rien d'autre n'est effacé
                raise RuntimeError("le curseur a pu changer de place")
            bureau.effacer(len(s.tape))
        annulation.record("la dictée", defaire)
    if s.texte.strip():                             # « résume ce que je viens de dicter » : le cerveau est au courant
        core.aside = (list(getattr(core, "aside", [])) + [f"dictée {'dans « ' + nom + ' »' if nom else ''} : « {s.texte[:1500]} »"])[-8:]
    core.emit("jarvis", bilan)
    voice.say(bilan)
    return s
