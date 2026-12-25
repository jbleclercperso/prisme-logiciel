"""De l'écrit au parlé (0.45) : les nombres, unités et signes comme on les dit, jamais une liste récitée, et une réponse
qui s'arrête à une fin de phrase, jamais une phrase avant la fin. Aucun modèle, tout s'essaie à la main."""
from __future__ import annotations

import re

MOIS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()


class Attente(str):
    """« Je regarde ça. » : une phrase d'attente. Elle se dit, mais ne compte pas dans la longueur de la réponse."""


# --------------------------------------------------------------------------- nombres, unités, signes
_ESP = "[ \u00a0\u202f]"
_UNITES = {"kwh/m²": "kilowattheures au mètre carré", "€/m²": "euros le mètre carré", "€/kwh": "euros le kilowattheure", "€/kg": "euros le kilo",
           "€/h": "euros de l'heure", "km/h": "kilomètres heure", "mbit/s": "mégabits par seconde", "mb/s": "mégabits par seconde",
           "gbit/s": "gigabits par seconde", "mo/s": "mégas par seconde", "go/s": "gigas par seconde", "tr/min": "tours par minute",
           "l/min": "litres par minute", "m³/h": "mètres cubes heure", "kwh": "kilowattheures", "wh": "wattheures", "kwc": "kilowatts crête", "kw": "kilowatts", "mw": "mégawatts",
           "w": "watts", "mah": "milliampères heure", "ma": "milliampères", "a": "ampères", "v": "volts", "ghz": "gigahertz", "mhz": "mégahertz", "hz": "hertz",
           "db": "décibels", "to": "téras", "go": "gigas", "mo": "mégas", "ko": "kilos octets", "km": "kilomètres", "cm": "centimètres",
           "mm": "millimètres", "m²": "mètres carrés", "m2": "mètres carrés", "m³": "mètres cubes", "m3": "mètres cubes", "cm²": "centimètres carrés",
           "m": "mètres", "kg": "kilos", "mg": "milligrammes", "g": "grammes", "ml": "millilitres", "cl": "centilitres", "l": "litres",
           "min": "minutes", "mn": "minutes", "sec": "secondes", "s": "secondes", "h": "heures", "j": "jours", "°c": "degrés", "° c": "degrés",
           "°": "degrés", "€": "euros", "eur": "euros", "k€": "mille euros", "m€": "millions d'euros", "$": "dollars", "%": "pour cent", "£": "livres"}
# unités d'une ou deux lettres : seulement collées ou presque à un nombre, casse respectée (« 3 A » oui, « 3 a » non)
_CASSE = {"a": "A", "v": "V", "w": "W", "j": "j", "m": "m", "g": "g", "s": "s", "h": "h", "l": "lL", "mw": "MW", "ma": "mA", "to": "To", "go": "Go", "mo": "Mo",
          "ko": "Ko", "k€": "k€", "m€": "M€"}
_NB = r"\d+(?:[.,]\d+)?"
_UNITE = "|".join(re.escape(u) for u in sorted(_UNITES, key=len, reverse=True))
_MESURE = re.compile(rf"(?<![\w.,])(?P<n>{_NB}){_ESP}?(?P<u>{_UNITE})(?![\w²³/€])", re.I)
_PAR = re.compile(r"(?<=[a-zéè€%²h])/(an|mois|jour|semaine|heure|nuit|personne|litre|kilo|mètre|séance|page)\b")
_PLAGE = re.compile(rf"(?<![\w/.,-])({_NB}){_ESP}?(?:-|–|—){_ESP}?({_NB})(?={_ESP}?(?:{_UNITE}|euros?|minutes?|heures?|jours?|semaines?|mois|ans?|années?|degrés?|"
                    r"personnes?|fois|mètres?|kilos?|litres?|pages?|étapes?|centimètres?|kilomètres?|bars?|couches?)(?!\w))", re.I)
_SCORE = re.compile(r"(?<![\w/.,-])(\d{1,2})(?:-|–)(\d{1,2})(?![\w/-])")
_PARLE_SCORE = re.compile(r"\b(?:score|match|victoire|gagn|batt|bat\b|impos|mèn|nul|but|finale|set|inclin|perd)", re.I)
_ORDRE = {"1er": "premier", "1re": "première", "1ère": "première", "2e": "deuxième", "2ème": "deuxième", "2nd": "second", "2nde": "seconde", "3e": "troisième",
          "3ème": "troisième", "4e": "quatrième", "4ème": "quatrième", "5e": "cinquième", "5ème": "cinquième", "6e": "sixième", "7e": "septième",
          "8e": "huitième", "9e": "neuvième", "10e": "dixième"}
_ABREGES = ((r"\bp\. ?ex\.", "par exemple"), (r"\bc\.?-?à-?d\.?(?= )", "c'est-à-dire"), (r"\benv\.(?= )", "environ"), (r"\bmax\.(?= )", "au maximum"), (r"\bmin\.(?= \d)", "au minimum"),
            (r"\b[Nn]°\s?(?=\d)", "numéro "), (r"\bvs\.?(?= )", "contre"), (r"\bM\.(?= [A-ZÉ])", "monsieur"), (r"\bMme\b", "madame"), (r"\bDr\b\.?(?= [A-ZÉ])", "docteur"),
            (r"\b24 ?h?/24\b(?:,? ?(?:et )?7 ?j?/7\b)?", "jour et nuit"), (r"\b24/7\b", "jour et nuit"), (r"\b7 ?j?/7\b", "sept jours sur sept"), (r"\bet/ou\b", "ou"), (r"\bqualité/prix\b", "qualité prix"),
            (r"\s*(?:→|⇒|=>|->)\s*", ", "), (r"(?:≈|~)\s?(?=\d)", "environ "), (r"≥\s?(?=\d)", "au moins "), (r"≤\s?(?=\d)", "au plus "), (r"(?<!\w)>\s?(?=\d)", "plus de "),
            (r"(?<!\w)<\s?(?=\d)", "moins de "), (r"(?<=\d) ?× ?(?=\d)|(?<=\d) x (?=\d)", " fois "), (r"(?<=\w) & (?=\w)", " et "), (r"(?<=\w) \+ (?=\w)", " plus "), (r"(?<=[\w)]) = (?=[\w(])", " égale "),
            (r"(?<!\w)\+/-\s?(?=\d)|±\s?(?=\d)", "plus ou moins "), (r"…(?=\w)", "… "))
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u26FF\u2700-\u27BF\uFE0F\u200D\u20E3]+")
_RENVOI = re.compile(r"\s*\[\d{1,2}(?:\s?[,;-]\s?\d{1,2})*\]|\s*\((?:sources?|cf\.?|voir)\s?:? ?\[?\d[^)]*\)", re.I)


def _mesure(m: re.Match) -> str:
    n, u = m["n"], m["u"]
    cle = u.lower()
    if cle in _CASSE and u not in _CASSE[cle] and u != _CASSE[cle]:
        return m.group(0)
    if cle == "h" and re.match(r"\d", m.string[m.end():m.end() + 1]):
        return m.group(0)
    dit = _UNITES[cle]
    entier, _, dec = n.replace(".", ",").partition(",")
    if cle in ("€", "eur") and len(dec) == 2:               # 12,50 € → 12 euros 50
        return f"{entier} {'euro' if entier in ('0', '1') else 'euros'}{'' if dec == '00' else ' ' + dec.lstrip('0')}"
    if cle == "k€" and not dec:
        return f"{'' if entier == '1' else entier + ' '}mille euros"
    if cle == "m€":
        return f"{entier}{',' + dec if dec else ''} million{'s' if int(entier) > 1 else ''} d'euros"
    if int(entier) < 2:
        dit = re.sub(r"(?<=\w)s\b", "", dit)               # « 1 litre », « 0,5 kilo »
    return f"{entier}{',' + dec if dec else ''} {dit}"


def _heure(m: re.Match) -> str:
    h, mn = int(m[1]), int(m[2] or 0)
    if h > 24 or mn > 59:
        return m.group(0)
    return f"{h} heure{'s' if h > 1 else ''}{f' {mn}' if mn else ''}"


def _date(m: re.Match) -> str:
    j, mo, an = int(m[1]), int(m[2]), m[3]
    if not (1 <= j <= 31 and 1 <= mo <= 12):
        return m.group(0)
    return f"{'premier' if j == 1 else j} {MOIS[mo - 1]}{' ' + an if an else ''}"


def nombres(texte: str) -> str:
    """« 2 349 € », « 19h30 », « 10-15 min », « 30 % » → « 2349 euros », « 19 heures 30 », « 10 à 15 minutes », « 30 pour cent »."""
    t = str(texte or "")
    if not re.search(r"[\d%€&=→~≈+/]|\b(?:Mme|Dr|vs|env|ex)\b", t):
        return t
    t = re.sub(rf"(?<![\d.,])(?<!\d{_ESP})[1-9]\d{{0,2}}(?:{_ESP}\d{{3}})+(?!\d|{_ESP}\d\d\b)", lambda m: re.sub(_ESP, "", m.group(0)), t)        # 10 000 → 10000
    t = re.sub(r"(?<![\d.,])(\d{1,3})\.(\d{3})(?=\s?€| euros?)", r"\1\2", t)                                       # 2.349 €
    for motif, dit in _ABREGES:
        t = re.sub(motif, dit, t)
    t = re.sub(r"\b(\d{1,2})/(\d{1,2})/((?:19|20)\d\d)\b", _date, t)
    t = re.sub(r"(?<=\ble )(\d{1,2})/(\d{2})()\b(?!/)", _date, t)
    t = _PLAGE.sub(r"\1 à \2", t)
    if _PARLE_SCORE.search(t):
        t = _SCORE.sub(r"\1 à \2", t)
    t = re.sub(rf"(?<![\w.,])([01]?\d|2[0-4]){_ESP}?h{_ESP}?([0-5]\d)(?!\w)", _heure, t)
    t = _MESURE.sub(_mesure, _PAR.sub(r" par \1", t))
    t = re.sub(r"\b(?:1er|1re|1ère|2nde?|\d{1,2}(?:e|ème))\b(?! siècle)", lambda m: _ORDRE.get(m.group(0), m.group(0)), t)
    return t


# --------------------------------------------------------------------------- listes et mise en forme
_PUCE = re.compile(r"^\s*(?:[-•*–▪◦]|\[[ xX]\])\s+")
_NUMERO = re.compile(r"^\s*(?:\*\*)?(\d{1,2})[.)](?:\*\*)?\s+(?=\D)")
_RANGS = {1: "D'abord, ", 2: "Ensuite, ", 3: "Puis ", 4: "Après ça, ", 5: "Et ", 6: "Puis "}
_TRAIT = re.compile(r"(?m)^[ \t]*(?:-{3,}|—{2,}|_{3,}|\*{3,})[ \t]*$")
COUPURE = "\n\n———\n\n"        # entre ce qui se dit et ce qui se lit, dans une réponse gardée en texte ordinaire


def lignes(texte: str) -> str:
    """Titres, puces et numéros deviennent des phrases : une étape « 2. Purge le radiateur » se dit « Ensuite, purge le radiateur. »"""
    t = str(texte or "")
    if "\n" not in t and not _PUCE.match(t) and not _NUMERO.match(t) and not t.lstrip().startswith(("#", "|", ">")):
        return t
    out = []
    for brut in t.split("\n"):
        x = brut.replace("**", "").strip()
        if not x or _TRAIT.match(x) or re.fullmatch(r"\|?[\s:|-]+\|?", x):
            continue
        if x.startswith("|"):                               # une ligne de tableau : ses cases, séparées
            x = ", ".join(c.strip() for c in x.strip("|").split("|") if c.strip())
        x = re.sub(r"^(?:#{1,6}|>)\s*", "", x)
        m = _NUMERO.match(x)
        if m:
            x = _RANGS.get(int(m.group(1)), "Puis ") + x[m.end():]
        else:
            x = _PUCE.sub("", x)
        if x and not re.search(r"[.!?…:;,»\")]\**$", x):
            x += "."
        if x:
            out.append(x)
    return "\n".join(out)


def a_dire(texte: str) -> str:
    """Ce qui se dit d'une réponse : sans ce qui suit la coupure « ——— », sans émoji, sans renvoi de source, nombres en toutes
    lettres quand la voix les lirait mal."""
    t = str(texte or "")
    m = _TRAIT.search(t)
    if m and re.search(r"\w", t[:m.start()]):
        t = t[:m.start()]
    t = _RENVOI.sub("", _EMOJI.sub("", t))
    return nombres(lignes(t))


# --------------------------------------------------------------------------- jusqu'où parler
FIN_LONGUE = "Le reste est à l'écran."


def lettres(texte: str) -> str:
    """Les seules lettres et chiffres, sans accents : pour savoir si un texte a déjà été dit."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(texte or "").lower()) if c.isalnum())


def jusque(pieces, phrases: int, caracteres: int = 750, reste: list | None = None, queue: int = 2, signaler: bool = True):
    """Les phrases à dire d'une réponse qui s'écrit encore : au plus `phrases` phrases ou `caracteres` caractères, mais jamais
    un arrêt juste avant la fin : s'il ne reste que `queue` phrases, elles sont dites ; sinon FIN_LONGUE le signale et la
    suite va dans `reste` (« la suite » la dit). Les phrases d'attente ne comptent pas."""
    n = long = 0
    garde: list = []
    for p in pieces:
        if isinstance(p, Attente):
            yield p
            continue
        if garde or (phrases and (n >= phrases or (long >= caracteres and n >= 3))):
            garde.append(p)
            continue
        n, long = n + 1, long + len(p)
        yield p
    if garde and len(garde) <= queue and sum(map(len, garde)) <= 330:
        yield from garde
    elif garde:
        if reste is not None:
            reste.extend(garde)
        if signaler:
            yield FIN_LONGUE
