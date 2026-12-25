"""Comparer deux phrases d'ordre (0.45, pour jarvis/habitudes.py) : ce qui compte dans « euh, tu peux me balancer la
compta ? », ce qui varie d'une fois sur l'autre (« 10 minutes », « demain », « le salon »), et si deux phrases demandent
la même chose.

Fonctions pures : ni fichier, ni réseau, ni outil. Règle d'or : deux phrases ne se valent que si CHAQUE mot utile de l'une
a son pareil dans l'autre, dans le même ordre (même mot, même son, synonyme sûr). Un mot en trop, un chiffre ou un nom
propre différent : ce n'est pas la même demande, le cerveau s'en charge."""
from __future__ import annotations

import datetime as dt
import difflib
import re
from dataclasses import dataclass, field

from . import direct
from .carte_pc import phonetique_mot
from .direct import DURATION, FORMES, HEURE_DITE, JOUR, NUM, VERBS, fold

# --------------------------------------------------------------------------- lexique
# mots qui ne changent pas l'ordre (les pronoms « je, tu, il, on » n'y sont pas : « tu as ouvert la compta » n'en est pas un)
VIDES = set("le la les l un une des du de d mon ma mes ton ta tes sa ses ce cet cette ces notre nos votre vos au aux a en moi me m te t toi "
            "s stp svp merci jarvis please vite vitesse maintenant donc alors bon hein voir juste bien aussi ici euh heu hop allez tiens plait "
            "sur dans pour avec par chez vers et puis ok oui stplait rapidement quand meme la bas hé eh".split())
_IRREGULIERS = {"sortir": "sors", "sort": "sors", "sortez": "sors", "sortes": "sors", "tenir": "tiens", "voir": "vois", "vois": "vois",
                "eteint": "eteins", "met": "mets", "fait": "fais", "prend": "prends", "ouvres": "ouvre", "dire": "dis", "veux": "veux"}
# un même sens, sans risque de confusion sur un PC ou dans une maison ; le premier mot nomme la classe
_CLASSES = """ouvre rouvre|lance demarre|affiche montre|ferme quitte|monte augmente|baisse diminue reduis|coupe eteins arrete stoppe|allume rallume|
active reactive|cherche recherche|supprime efface|range trie|ordi ordinateur pc becane machine|tele television tv|dossier repertoire|
appli application app logiciel programme|mail email courriel mel|photo image cliche|telechargement download|internet web|ecran moniteur|
calculatrice calculette|telephone portable smartphone|musique zique zik|clim climatisation|navigateur browser"""
CLASSE = {m: c.split()[0] for c in _CLASSES.replace("\n", "").split("|") for m in c.split()}
OUVRANTS = {"ouvre", "lance", "affiche", "va", "mets", "vas"}      # le même geste quand l'ordre ouvre quelque chose
FERMANTS = {"ferme"}
GENERIQUES = {"dossier": {"dossier"}, "app": {"appli"}, "site": {"site", "page"}, "fichier": {"fichier", "document"}}

# la phrase dépend de ce qui précède ou de ce qu'il a sous les yeux : jamais apprise
CONTEXTE = re.compile(
    r"\b(?:ca|cela|ceci|celui|celle|ceux|celles|pareil|idem|memes?|autres?|suivante?s?|precedente?s?|dessus|dessous|dedans|lui|leur|eux|"
    r"elles?|ils?|on|nous|vous|quelqu'un|quelque chose|un truc|un machin|n'importe|tout a l'heure|d'avant|d'apres|en cours|actuel(?:le)?|"
    r"comme (?:avant|hier|la derniere fois|tout a l'heure)|encore|a nouveau|de nouveau|refais|recommence|continue|la suite|"
    r"ce que|celui la|fenetre active|je viens|tu viens|j'ai (?!besoin)|sauf|sinon|si|quand|des que|apres avoir|avant de)\b|"
    r"\b(?:cet?|cette|ces) (?!soir|matin|midi|apres midi|semaine|week)|\b(?:le|la|les|l'|y|en)\W*$|^(?:et|ou|mais)\b")
_PRONOM = re.compile(r"\w-(?:le|la|les|lui|leur|y|en)(?![\w-])", re.I)              # « ouvre-le », « mets-la »
# ce qui change avec le temps : un fichier ou une page trouvés ce jour-là ne valent plus rien demain
RECENT = re.compile(
    r"\b(?:derni(?:er|ere)s?|recente?s?|nouve(?:au|aux|lle|lles|l)|premi(?:er|ere)s?|prochaine?s?|hier|avant hier|aujourd'hui|du jour|"
    r"de la semaine|du mois|de l'annee|en ce moment|plus (?:gros|recent|vieux|ancien|grand|petit|lourd)e?s?|ce (?:soir|matin|midi)|"
    r"articles?|resultats?|liens?|infos?|actualites?|actu|episode|du moment|a la mode|au hasard|une? (?:musique|chanson|video|film|photo|image))\b")
_NEGATION = re.compile(r"\b(?:ne|n'\w+|pas|jamais|plus rien|surtout pas|evite|arrete de)\b(?! (?:fort|vite|bas|haut))")
_TU = re.compile(r"^tu (?:me |m'|nous |te )?(?=[a-z]{3,}[sx]\b)")
# « il me faut Word », « j'ai besoin de la calculatrice », « je voudrais la compta » : un même souhait
_VEUX = re.compile(r"^(?:il me (?:faut|faudrait)|j'ai besoin (?:de la |de l'|des |du |de |d')|je (?:veux|voudrais)(?: bien)?(?: avoir)?|j'aimerais(?: bien)?(?: avoir)?)\b ?")


# direct.nettoyer rend les verbes sans accent : remis pour l'écran et la voix
ACCENTS = dict(x.split(":") for x in (
    "eteins:éteins arrete:arrête demarre:démarre regle:règle repete:répète enleve:enlève desactive:désactive redemarre:redémarre prepare:prépare "
    "ecris:écris deplace:déplace reduis:réduis cree:crée accelere:accélère genere:génère libere:libère previens:préviens redige:rédige reponds:réponds "
    "reserve:réserve resume:résume retablis:rétablis reveille:réveille selectionne:sélectionne telecharge:télécharge verifie:vérifie execute:exécute").split())


def accentuer(texte: str) -> str:
    """« eteins le salon » → « éteins le salon »."""
    return re.sub(r"^[a-z]+", lambda m: ACCENTS.get(m[0], m[0]), texte)


_INFINITIF = re.compile(r"(?i)^([^\W\d_]{2,}[^\W\d_iy])er(?= )")


def racine(mot: str) -> str:
    """Forme unique d'un mot replié : « balancer », « balances » → balance ; « factures » → facture."""
    if mot in _IRREGULIERS:
        return _IRREGULIERS[mot]
    if mot in FORMES or mot in VERBS:
        return FORMES.get(mot, mot)
    s = mot
    if len(s) > 3 and s[-1] in "sx" and not s.endswith(("ss", "us", "is", "as", "os")):
        s = s[:-1]
    if len(s) >= 5 and s.endswith(("er", "ez")) and not s.endswith("ier"):       # « dossier », « fichier » sont des noms
        s = s[:-1]
    return s


@dataclass
class Mot:
    dit: str                            # tel qu'il l'a dit
    plat: str                           # replié
    genre: str = "mot"                  # mot | nombre | duree | heure | jour | trou
    valeur: object = None               # 10, 600 (secondes), "15 h 30", "demain", nom du trou
    i: int = 0                          # place dans la phrase nettoyée
    j: int = 0
    cle: str = ""                       # forme unique
    classe: str = ""                    # classe de synonymes
    son: str = ""                       # clé phonétique
    propre: bool = False                # nom propre (majuscule au milieu de la phrase)

    @property
    def sens(self) -> str:
        return self.classe if self.genre in ("mot", "trou") else f"{self.genre}:{self.valeur}"


@dataclass
class Phrase:
    texte: str                          # nettoyée (« euh, tu peux m'ouvrir… » → « ouvre moi… »)
    plate: str
    mots: list = field(default_factory=list)        # tous
    utiles: list = field(default_factory=list)      # sans les mots vides

    @property
    def cle(self) -> str:
        return " ".join(m.sens for m in self.utiles)

    def valeurs(self) -> list[Mot]:
        return [m for m in self.utiles if m.genre not in ("mot", "trou")]


_TROU = re.compile(r"\{(\w+)\}")
_AVANT_HEURE = re.compile(r"\b(?:a|vers|pour|avant|des|jusqu'a)\s+$")
_CENT = re.compile(r"\s*(?:%|pour ?cent)")


def lire(texte: str, nettoyer: bool = True) -> Phrase:
    """La phrase découpée : mots, durées, heures, jours, nombres, trous (« allume {x} »), chacun à sa place."""
    t = " ".join(str(texte or "").replace("’", "'").split())
    if nettoyer:
        brut, t = fold(t), direct.nettoyer(t).strip(" .!?,;:")
        if not brut.startswith(fold(t)[:9]):                # « tu peux me balancer la compta ? » → « balance la compta »
            t = _INFINITIF.sub(r"\1e", t)
        m = _TU.match(fold(t))
        if m:                                               # « tu m'allumes le salon ? » → « allumes le salon »
            t = t[m.end():]
        t = re.sub(r"(?i)^(\w+)-nous\b", r"\1-moi", t)      # « mets-nous le mode cinéma »
        m = _VEUX.match(fold(t))
        if m and len(t) - m.end() > 1:
            t = "veux " + t[m.end():]
    f = fold(t)
    pris: list[tuple[int, int, str, object]] = []

    def libre(i: int, j: int) -> bool:
        return all(j <= a or i >= b for a, b, _, _ in pris)
    for m in _TROU.finditer(t):
        pris.append((m.start(), m.end(), "trou", m.group(1)))
    for m in re.finditer(rf"(?<!\w)(?:{DURATION})(?![\w'])", f):
        s = direct.seconds(m.group(0))
        if s and libre(*m.span()) and not (_AVANT_HEURE.search(f[:m.start()]) and re.search(r"\d ?h|heures?", m.group(0))
                                           and not re.search(r"pour\s+$", f[:m.start()])):
            pris.append((*m.span(), "duree", s))
    for m in re.finditer(rf"(?<!\w)(?:{HEURE_DITE})(?!\w)", f):
        if libre(*m.span()) and direct._heure_brute(re.sub(r" (?:du matin|du soir|de l'apres midi|pile|precises?)$", "", m.group(0))):
            pris.append((*m.span(), "heure", m.group(0)))
    for m in re.finditer(rf"(?<!\w)(?:{JOUR})(?!\w)", f):
        if libre(*m.span()):
            pris.append((*m.span(), "jour", m.group(0)))
    for m in re.finditer(rf"(?<![\w.,])(?:\d+[.,]\d+|{NUM})(?!\w)", f):
        dit = m.group(0)
        if not libre(*m.span()) or dit in ("un", "une") and not re.search(r"\b(?:la|numero|chaine|canal)\s+$", f[:m.start()]):
            continue
        if dit == "cent" and re.search(r"\bpour\s+$", f[:m.start()]):
            continue
        n = float(dit.replace(",", ".")) if re.search(r"[.,]", dit) else direct.number(dit)
        if n is not None:
            fin = m.end() + (c.end() if (c := _CENT.match(f[m.end():])) else 0)
            pris.append((m.start(), m.end(), "nombre", n))
            if fin > m.end():
                pris.append((m.end(), fin, "", None))       # « % », « pour cent » : rien de plus à comprendre
    out: list[Mot] = []
    for i, j, genre, val in pris:
        if genre:
            out.append(Mot(t[i:j], f[i:j], genre, val, i, j))
    for m in re.finditer(r"[a-z0-9]+(?:[.@_&+][a-z0-9]+)*", f):
        if libre(*m.span()):
            out.append(Mot(t[m.start():m.end()], m.group(0), "mot", None, m.start(), m.end()))
    out.sort(key=lambda x: x.i)
    for n, x in enumerate(out):
        if x.genre == "mot":
            x.cle = racine(x.plat)
            x.classe = CLASSE.get(x.cle, x.cle)
            x.son = phonetique_mot(re.sub(r"mp?t", "nt", x.plat))      # « comta », « conta » : la compta
            x.propre = n > 0 and x.dit[:1].isupper()
        else:
            x.cle = x.classe = x.plat
    utiles = [x for n, x in enumerate(out) if x.genre != "mot" or not (
        x.plat in VIDES or len(x.plat) == 1 and x.plat.isalpha()
        or x.plat == "son" and not (n and out[n - 1].plat in ("le", "du", "de", "un", "mon", "plus", "sans")))]
    return Phrase(t, f, out, utiles)


def contextuelle(p: Phrase) -> bool:
    """« ouvre-le », « ferme ça », « mets l'autre » : ne veut rien dire toute seule."""
    return bool(CONTEXTE.search(p.plate) or _PRONOM.search(p.texte))


_EN_COURS = re.compile(r"\bcet?(?:te)? (?:chanson|musique|morceau|titre|video|film|episode|page|fenetre|onglet|chaine|pub)\b")


def en_cours(p: Phrase) -> bool:
    """« zappe cette chanson » : ce qui passe en ce moment ; l'action (suivant, pause) vaut quelle que soit la chanson."""
    return bool(_EN_COURS.search(p.plate)) and not CONTEXTE.search(_EN_COURS.sub("x", p.plate)) and not _PRONOM.search(p.texte)


def recente(p: Phrase) -> bool:
    return bool(RECENT.search(p.plate))


def niee(p: Phrase) -> bool:
    return bool(_NEGATION.search(p.plate))


# --------------------------------------------------------------------------- proximité
def _pareil(a: Mot, b: Mot, famille: frozenset, connus: frozenset) -> float:
    """1 : même mot ; 0,96 : synonyme ou même son ; un peu moins : faute de transcription évidente ; 0 : autre chose."""
    if a.genre != b.genre:
        return 0.0
    if a.genre != "mot":
        return 1.0 if a.valeur == b.valeur else 0.0
    if a.cle == b.cle:
        return 1.0
    if a.classe == b.classe or (a.classe in famille and b.classe in famille):
        return 0.96
    if a.cle in connus and b.cle in connus:
        return 0.0                                          # deux mots qu'il emploie pour deux choses différentes
    if len(a.son) >= 3 and a.son == b.son and a.plat[:1] == b.plat[:1]:
        return 0.95
    if min(len(a.plat), len(b.plat)) >= 6 and not (a.propre or b.propre) and not (a.plat in VERBS or b.plat in VERBS):
        r = difflib.SequenceMatcher(None, a.plat, b.plat).ratio()
        if r >= 0.86 and a.son[:1] == b.son[:1]:
            return 0.97 * r
    return 0.0


def proximite(a: list[Mot], b: list[Mot], famille=frozenset(), generiques=frozenset(), connus=frozenset()) -> float:
    """0 à 1. Tous les mots utiles se répondent dans l'ordre, sinon 0 ; seuls des mots génériques (« le dossier ») peuvent
    manquer d'un côté. Un seul mot d'accord ne suffit jamais."""
    famille, connus = frozenset(famille), frozenset(connus)
    n, m = len(a), len(b)
    if not n or not m or abs(n - m) > 2:
        return 0.0
    if [x.sens for x in a] == [x.sens for x in b]:
        return 1.0 if all(x.cle == y.cle for x, y in zip(a, b)) else 0.98
    poids = lambda x: 1.0 if x.genre == "mot" and x.plat in FORMES or x.cle in VERBS else 1.5                      # noqa: E731
    memo: dict = {}

    def suite(i: int, j: int):
        """(points, poids) du meilleur alignement de a[i:] et b[j:], ou None."""
        if (i, j) in memo:
            return memo[i, j]
        if i == n and j == m:
            return 0.0, 0.0
        best = None
        if i < n and j < m and (s := _pareil(a[i], b[j], famille, connus)):
            r = suite(i + 1, j + 1)
            if r is not None:
                w = poids(a[i])
                best = (r[0] + w * s, r[1] + w)
        for x, di, dj in ((a[i] if i < n else None, 1, 0), (b[j] if j < m else None, 0, 1)):
            if x is not None and x.classe in generiques:
                r = suite(i + di, j + dj)
                if r is not None:
                    c = (r[0] + 0.4 * 0.8, r[1] + 0.4)
                    if best is None or c[0] / c[1] > best[0] / best[1]:
                        best = c
        memo[i, j] = best
        return best
    r = suite(0, 0)
    if r is None or not r[1]:
        return 0.0
    communs = sum(1 for x in a if any(_pareil(x, y, famille, connus) for y in b))
    return r[0] / r[1] if communs >= 2 or n == m == 1 else 0.0


# --------------------------------------------------------------------------- ce qui varie
def valeurs_de(x: Mot, now: dt.datetime | None = None) -> dict:
    """Les façons dont une valeur dite peut se retrouver dans les arguments d'un outil, recalculées à cet instant.
    Les nombres servent aux arguments chiffrés, les textes aux autres."""
    now = now or dt.datetime.now()
    if x.genre == "duree":
        s = int(x.valeur)
        out = {"secondes": s, "dite": direct._say_duration(s)}
        if s % 60 == 0:
            out["minutes"] = s // 60
        if s % 3600 == 0:
            out["heures"] = s // 3600
        return {**out, "mots": x.dit}
    if x.genre == "nombre":
        n = int(x.valeur) if float(x.valeur).is_integer() else x.valeur
        return {"nombre": n, "chiffres": str(n).replace(".", ","), "mots": x.dit}
    if x.genre == "heure":
        base = re.sub(r" (?:du matin|du soir|de l'apres midi|pile|precises?)$", "", str(x.valeur))
        hm = direct._heure_brute(base)
        if hm is None:
            return {"mots": x.dit}
        h, mn = hm
        if h < 12 and re.search(r"du soir|de l'apres midi", str(x.valeur)):
            h += 12
        out = {"hhmm": f"{h:02d}:{mn:02d}"}
        a_venir = direct.heure_texte(base, now.timetuple())
        if a_venir and not re.search(r"du (?:matin|soir)|apres midi", str(x.valeur)):
            out["prochaine"] = f"{a_venir[0]:02d}:{a_venir[1]:02d}"
        return {**out, "mots": x.dit}
    if x.genre == "jour":
        from .tools.horloge import jour_dit
        got = jour_dit(str(x.valeur), now.date())
        out = {"date": got[0].isoformat(), "date_fr": f"{got[0]:%d/%m/%Y}"} if got else {}
        return {**out, "mots": x.dit}
    return {"mots": x.dit}


def nommer(mots: list[Mot]) -> list[tuple[str, Mot]]:
    """Un nom par valeur, dans l'ordre : duree, nombre, nombre2…"""
    vus: dict = {}
    out = []
    for x in mots:
        if x.genre == "mot":
            continue
        base = str(x.valeur) if x.genre == "trou" else x.genre
        vus[base] = vus.get(base, 0) + 1
        out.append((base if vus[base] == 1 else f"{base}{vus[base]}", x))
    return out


def _plat(v) -> str:
    return " ".join(re.sub(r"[^a-z0-9:%/]+", " ", fold(str(v))).split())


def gabarit(valeur, dites: dict[str, dict]):
    """L'argument avec, à la place de ce qui vient de la phrase, sa marque : 600 → « {duree.secondes} », « Le minuteur de
    10 minutes est terminé » → « Le minuteur de {duree.dite} est terminé ». dites : nom → valeurs_de(…)."""
    if isinstance(valeur, bool) or valeur is None:
        return valeur
    if isinstance(valeur, (int, float)):
        for nom, vals in dites.items():
            for k, v in vals.items():
                if isinstance(v, (int, float)) and float(v) == float(valeur):
                    return f"{{{nom}.{k}}}"
        return valeur
    if not isinstance(valeur, str):
        return valeur
    textes = [(nom, sorted(((k, v) for k, v in vals.items() if isinstance(v, str) and v), key=lambda kv: -len(kv[1])))
              for nom, vals in dites.items()]
    for nom, vals in textes:                                # l'argument entier vient de la phrase
        for k, v in vals:
            if _plat(v) and _plat(v) == _plat(valeur):
                return f"{{{nom}.{k}}}"
    out = valeur
    for nom, vals in textes:                                # ou seulement un morceau, une fois par valeur
        for k, v in vals:
            m = re.search(rf"(?<![\w{{.]){re.escape(fold(v))}(?![\w}}])", fold(out))
            if m:
                out = out[:m.start()] + f"{{{nom}.{k}}}" + out[m.end():]
                break
    return out


_MARQUE = re.compile(r"\{(\w+)\.(\w+)\}")


def remplir(valeur, dites: dict[str, dict]):
    """L'inverse de gabarit. ValueError si une valeur manque (« 1 h 10 » ne fait pas un nombre rond d'heures)."""
    if not isinstance(valeur, str):
        return valeur
    entier = _MARQUE.fullmatch(valeur)

    def une(m):
        v = (dites.get(m.group(1)) or {}).get(m.group(2))
        if v is None:
            raise ValueError(f"valeur absente : {m.group(0)}")
        return v
    if entier:
        return une(entier)
    return _MARQUE.sub(lambda m: str(une(m)), valeur)


def marques(valeur) -> set[str]:
    return {m.group(1) for m in _MARQUE.finditer(valeur)} if isinstance(valeur, str) else set()


# --------------------------------------------------------------------------- phrases à trous
MAX_TROU = 5                            # mots utiles au plus dans un trou au milieu de la phrase
_SECOND_ORDRE = re.compile(r"\b(?:et|puis|ensuite)\b")


def _mot_de_trou(x: Mot) -> bool:
    return x.genre in ("mot", "nombre") and x.plat not in (
        "je", "tu", "il", "elle", "on", "nous", "vous", "ils", "elles", "pas", "et", "puis", "ensuite", "ou", "mais", "que", "qui", "qu",
        "quand", "si", "parce", "plus", "moins", "sans")


def place(p: Phrase, valeur: str) -> tuple[int, int] | None:
    """Où cette valeur d'argument est dite dans la phrase : (premier mot utile, dernier + 1). Articles et accents ignorés."""
    v = lire(valeur, nettoyer=False).utiles
    if not v:
        return None
    voulu = [x.plat for x in v]
    for i in range(len(p.utiles) - len(v) + 1):
        if [x.plat for x in p.utiles[i:i + len(v)]] == voulu:
            return i, i + len(v)
    return None


def _place_exacte(p: Phrase, texte: str, fin: bool) -> tuple[int, int] | None:
    """Où ce texte est dit mot pour mot (articles compris) dans la phrase ; fin : seulement s'il la termine."""
    t = fold(texte).strip(" .!?,;:")
    f = p.plate.rstrip(" .!?,;:")
    i = f.rfind(t) if t else -1
    while i > 0 and (f[i - 1].isalnum() or i + len(t) < len(f) and f[i + len(t)].isalnum()):
        i = f.rfind(t, 0, i)
    return (i, i + len(t)) if i > 0 and (not fin or i + len(t) == len(f)) else None


def trouer(p: Phrase, valeurs: list[tuple[str, str, bool]]) -> tuple[str, dict[str, str], set] | None:
    """La phrase avec un trou à la place de chaque argument qui y est dit. valeurs : (nom, texte, texte libre ?).
    Renvoie (« envoie un message à {a_qui} pour dire {message} », {nom: dit}, trous qui vont jusqu'au bout), ou None."""
    pris: list[tuple[int, int, str]] = []
    exacts: dict[str, int] = {}
    for nom, texte, libre in valeurs:
        got = None
        ou = _place_exacte(p, texte, libre) or _place_exacte(p, texte, False)
        if ou:                                              # « … que | j'arrive », « note | du pain | dans les courses »
            dedans = [k for k, x in enumerate(p.utiles) if ou[0] <= x.i and x.j <= ou[1]]
            if dedans:
                got, exacts[nom] = (dedans[0], dedans[-1] + 1), ou[0]
        got = got or place(p, texte)
        if got is None or any(not (got[1] <= a or got[0] >= b) for a, b, _ in pris):
            return None
        pris.append((*got, nom))
    libres = {nom for nom, _, libre in valeurs if libre}
    pris.sort()
    if not pris or sum(b - a for a, b, _ in pris) >= len(p.utiles):
        return None                                         # rien de fixe : tout deviendrait un ordre
    out, fin, dits, suites = [], 0, {}, set()
    for a, b, nom in pris:
        mots = p.utiles[a:b]
        if b == len(p.utiles) and nom in libres:
            suites.add(nom)
        elif not all(_mot_de_trou(x) for x in mots) or b - a > MAX_TROU:
            return None
        la = exacts.get(nom, mots[0].i)
        out.append(p.texte[fin:la] + "{" + nom + "}")
        fin = mots[-1].j
        dits[nom] = p.texte[la:mots[-1].j]
    return "".join(out) + p.texte[fin:], dits, suites


def _dit_dans(modele: Phrase, i: int, p: Phrase, j: int, fin: int) -> str:
    """Le texte dit à la place du trou n° i : tout ce qui suit le mot fixe d'avant, moins le petit mot de liaison du modèle."""
    a, b = modele.utiles, p.utiles
    dit = p.texte[b[j - 1].j if j else 0:fin].strip(" ,:")
    lien = modele.texte[a[i - 1].j if i else 0:a[i].i].strip(" ,:")             # « n'oublie pas d'|… », « allume la |… »
    if lien and fold(dit).startswith(fold(lien)) and (not lien[-1].isalnum() or not dit[len(lien):len(lien) + 1].isalnum()):
        return dit[len(lien):].strip()
    return re.sub(r"(?i)^(?:(?:de |d'|du |des |à |au |que |qu'|le |la |les |l'|un |une |mon |ma |mes )(?=\S))+", "", dit) if lien else dit


def reconnaitre(modele: Phrase, p: Phrase, libres: bool = False, maxi: dict | None = None, suites=(), dates: bool = False) -> dict | None:
    """Les valeurs dites si la phrase suit ce modèle ({nom: Mot ou {"mots": texte}}), sinon None. Les mots fixes doivent
    être les mêmes (synonymes et sons admis) ; un trou reçoit 1 à n mots, ou toute la fin s'il est dans `suites` (sans jour
    ni heure, sauf `dates`) ; les durées, nombres, heures et jours peuvent changer si `libres`."""
    a, b, maxi = modele.utiles, p.utiles, maxi or {}
    if len(b) < len(a):
        return None

    def suite(i: int, j: int) -> list | None:
        if i == len(a):
            return [] if j == len(b) else None
        x = a[i]
        if x.genre == "trou":
            nom = str(x.valeur)
            if nom in suites:
                if i != len(a) - 1 or j >= len(b) or len(b) - j > 25 or not dates and any(
                        y.genre in ("jour", "heure", "duree") for y in b[j:]):
                    return None                             # « note… demain à 9 h » : peut-être un rappel, au cerveau
                dit = _dit_dans(modele, i, p, j, len(p.texte))
                return None if not dit or direct._colle(dit) else [(nom, {"mots": dit})]
            for k in range(1, min(maxi.get(nom, MAX_TROU), len(b) - j) + 1):
                pris = b[j:j + k]
                if not all(_mot_de_trou(y) for y in pris):
                    break
                r = suite(i + 1, j + k)
                if r is not None:
                    dit = _dit_dans(modele, i, p, j, pris[-1].j)
                    return None if not dit or _SECOND_ORDRE.search(fold(dit)) else [(nom, {"mots": dit})] + r
            return None
        if j >= len(b):
            return None
        y = b[j]
        if x.genre == "mot":
            return suite(i + 1, j + 1) if _pareil(x, y, frozenset(), frozenset()) >= 0.95 else None
        if x.genre != y.genre or not (libres or x.valeur == y.valeur):
            return None
        r = suite(i + 1, j + 1)
        return None if r is None else [(x.genre, y)] + r
    r = suite(0, 0)
    if r is None:
        return None
    out, vus = {}, {}
    for nom, v in r:
        vus[nom] = vus.get(nom, 0) + 1
        out[nom if vus[nom] == 1 else f"{nom}{vus[nom]}"] = v
    return out


def moule(p: Phrase) -> str:
    """La tournure sans ses valeurs : « mets minuteur #duree » vaut pour 10 comme pour 25 minutes."""
    return " ".join(x.classe if x.genre in ("mot", "trou") else "#" + x.genre for x in p.utiles)
