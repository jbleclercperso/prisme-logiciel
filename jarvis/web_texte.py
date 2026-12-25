"""Du code d'une page au texte utile (0.45) : encodage, extraction sans menus, faits publiés, passages classés.

Bibliothèque standard seulement, aucun accès réseau. Rien n'est jeté trop tôt : les zones douteuses (menu, pied de page,
colonne) sont marquées et passent après, car un prix se cache dans un <aside> et des horaires dans un <footer>.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import math
import re
import time
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser

DUR = {"script", "style", "noscript", "svg", "template", "iframe", "select", "canvas", "object"}   # jamais du texte
MOU = {"nav", "header", "footer", "aside"}                          # gardé, mais classé après le corps de la page
BLOC = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "br", "section", "article", "main", "table", "dt", "dd",
        "ul", "ol", "dl", "blockquote", "pre", "figcaption", "form", "button", "label", "header", "footer", "aside", "nav",
        "address", "summary", "details", "tbody", "thead"}
TITRES = {"h1", "h2", "h3", "h4"}
FAIT_META = {"price": "Prix", "lowprice": "Prix", "openinghours": "Horaires", "ratingvalue": "Note",
             "product:price:amount": "Prix", "og:price:amount": "Prix"}
DATE_META = {"article:published_time", "article:modified_time", "datepublished", "datemodified", "date", "dc.date",
             "og:updated_time", "last-modified"}
BUDGET = 2.0                    # secondes d'extraction au plus, par page
MOIS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()


def plie(text) -> str:
    s = str(text or "").lower().replace("œ", "oe").replace("æ", "ae").replace("’", "'")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


# --------------------------------------------------------------------------- encodage
def decoder(data: bytes, annonce: str = "") -> str:
    """Texte d'une page : UTF-8 si les octets s'y prêtent (même si le serveur dit autre chose ou ne dit rien), sinon
    l'encodage annoncé (en-tête, puis <meta charset>), sinon celui de Windows."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    data = data.removeprefix(b"\xef\xbb\xbf")
    for fin in range(4):                            # page coupée au milieu d'une lettre accentuée : trois octets au plus
        try:
            return (data[:-fin] if fin else data).decode("utf-8")
        except UnicodeDecodeError as e:
            if e.reason != "unexpected end of data":
                break
    m = re.search(r"charset=[\"']?\s*([\w-]+)", annonce or "", re.I)
    b = re.search(rb"(?:charset|encoding)=[\"']?\s*([\w-]+)", data[:4096], re.I)
    declares = [m[1]] if m else []
    declares += [b[1].decode("ascii", "ignore")] if b else []
    declares = ["cp1252" if d.lower().replace("_", "-") in ("iso-8859-1", "latin-1", "latin1", "us-ascii", "ascii") else d
                for d in declares]
    propre = data.decode("utf-8", "replace")        # quelques octets abîmés dans une page UTF-8 : c'est toujours de l'UTF-8
    rates = propre.count("\ufffd")
    if rates * 10 <= sum(c > "\x7f" for c in propre) - rates:
        return propre
    for nom in declares + ["cp1252"]:
        try:
            if nom.lower().replace("-", "") != "utf8":
                return data.decode(nom, "replace")
        except LookupError:
            pass
    return data.decode("cp1252", "replace")


# --------------------------------------------------------------------------- extraction
@dataclass
class Ligne:
    texte: str
    mou: bool = False           # menu, pied de page, colonne
    liens: float = 0.0          # part du texte qui est un lien
    titre: bool = False


@dataclass
class Page:
    titre: str = ""
    description: str = ""
    date: str = ""              # AAAA-MM-JJ
    lignes: list = field(default_factory=list)
    faits: list = field(default_factory=list)       # prix, horaires, notes publiés pour les moteurs

    def texte(self) -> str:
        """Le corps de la page ; tout le texte si le corps trouvé est trop maigre (page mal balisée)."""
        corps = [x for x in self.lignes if not x.mou and not (x.liens > 0.8 and len(x.texte) < 60)]
        if sum(len(x.texte) for x in corps) < 400:
            corps = self.lignes
        return "\n".join(list(dict.fromkeys(self.faits + [x.texte for x in corps])))


class _Lecteur(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.dur: list[str] = []
        self.mou: list[str] = []
        self.corps = 0                              # dans <article> ou <main> : un <header> y porte le titre ou le prix
        self.lien = 0
        self.ld: list[str] = []
        self.dans_ld = self.dans_titre = self.entete = False
        self.page = Page()
        self.meta: list[tuple[str, str]] = []
        self.cur: list[str] = []
        self.n_lien = 0
        self.og = ""

    def ligne(self) -> None:
        t = " ".join("".join(self.cur).split()).strip(" ;|·•")
        if t:
            self.page.lignes.append(Ligne(t, bool(self.mou), min(1.0, self.n_lien / len(t)), self.entete))
        self.cur, self.n_lien = [], 0

    def handle_startendtag(self, tag, attrs):       # « <div/> » : lu comme les navigateurs, jamais refermé, sans gravité
        self.handle_starttag(tag, attrs)
        if tag in DUR or tag in MOU:
            self.handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "script":
            self.dans_ld = "ld+json" in a.get("type", "").lower()
            if self.dans_ld:
                self.ld.append("")
        if tag == "title" and not self.page.titre and not self.dur:
            self.dans_titre = True
        if tag == "meta":
            nom = (a.get("property") or a.get("name") or a.get("itemprop") or a.get("http-equiv") or "").lower()
            if a.get("content"):
                self.meta.append((nom, a["content"].strip()))
        elif a.get("itemprop", "").lower() in FAIT_META and a.get("content"):
            self.meta.append((a["itemprop"].lower(), a["content"].strip()))
        elif tag == "time" and a.get("datetime") and not self.page.date and (self.corps or not self.mou):
            self.page.date = _jour(a["datetime"])
        if tag in DUR:
            self.dur.append(tag)
            return
        if self.dur and tag in BLOC and self.dur[-1] in ("svg", "select", "canvas", "object", "iframe"):
            self.dur.clear()                        # balise jamais refermée : la page continue
        if self.dur:
            return
        if tag in ("article", "main"):
            self.ligne()
            self.mou.clear()                        # un menu jamais refermé ne cache pas l'article qui suit
            self.corps += 1
        elif tag in MOU and not (tag in ("header", "footer") and self.corps):
            self.ligne()
            self.mou.append(tag)
        if tag in BLOC:
            self.ligne()
            self.entete = tag in TITRES
        elif tag in ("td", "th"):
            self.cur.append(" ; ")
        elif tag == "a":
            self.lien += 1

    def handle_endtag(self, tag):
        if tag == "script":
            self.dans_ld = False
        if tag == "title":
            self.dans_titre = False
        if tag in DUR:
            if tag in self.dur:
                while self.dur and self.dur.pop() != tag:
                    pass
            return
        if self.dur:
            return
        if tag == "a":
            self.lien = max(0, self.lien - 1)
        if tag in BLOC:
            self.ligne()
            if tag in TITRES:
                self.entete = False
            self.lien = 0 if tag in ("p", "li", "tr", "nav") else self.lien         # lien jamais refermé
        if tag in ("article", "main"):
            self.corps = max(0, self.corps - 1)
        elif tag in MOU and tag in self.mou:
            while self.mou and self.mou.pop() != tag:
                pass

    def handle_data(self, data):
        if self.dans_ld and self.ld:
            self.ld[-1] += data
        elif self.dans_titre:
            self.page.titre = (self.page.titre + data)[:300]
        elif not self.dur:
            self.cur.append(data)
            if self.lien:
                self.n_lien += len(" ".join(data.split()))


def _jour(s) -> str:
    m = re.search(r"(20\d\d|19\d\d)-(\d\d)-(\d\d)", str(s or ""))
    return m[0] if m else ""


JOURS_EN = {"monday": "lundi", "tuesday": "mardi", "wednesday": "mercredi", "thursday": "jeudi", "friday": "vendredi",
            "saturday": "samedi", "sunday": "dimanche", "publicholidays": "jours fériés", "mo": "lundi", "tu": "mardi",
            "we": "mercredi", "th": "jeudi", "fr": "vendredi", "sa": "samedi", "su": "dimanche"}


def _jours(v) -> str:
    noms = [str(x.get("name") if isinstance(x, dict) else x).rsplit("/", 1)[-1] for x in (v if isinstance(v, list) else [v]) if x]
    return ", ".join(JOURS_EN.get(n.lower(), n) for n in noms)


def _json_ld(brut: str):
    brut = re.sub(r"^\s*(?://)?\s*<!\[CDATA\[|(?://)?\s*\]\]>\s*$|^\s*<!--|-->\s*$", "", brut).strip().rstrip(";")
    for essai in (brut, re.sub(r",\s*([}\]])", r"\1", brut)):       # virgule en trop : fréquent
        try:
            return json.loads(essai, strict=False)
        except ValueError:
            continue
    return None


def faits_publies(blocs: list[str]) -> tuple[list[str], str, list[str]]:
    """Ce que le site publie pour les moteurs (JSON-LD, schema.org) : prix, horaires, notes, matchs ; la date ; et les
    textes longs (corps d'article, questions-réponses), seule source lisible d'une page faite en JavaScript."""
    faits, dates, textes = [], [], []

    def voir(x, nom="", prof=0):
        if prof > 12:
            return
        if isinstance(x, list):
            for y in x[:60]:
                voir(y, nom, prof + 1)
            return
        if not isinstance(x, dict):
            return
        nom = str(x.get("name") or x.get("headline") or nom or "")[:120]
        sur = f" de {nom}" if nom else ""
        for k in ("price", "lowPrice"):
            if str(x.get(k) or "").strip() not in ("", "0", "0.0", "0.00"):
                mon = {"EUR": "€", "USD": "$", "GBP": "£"}.get(str(x.get("priceCurrency") or ""), str(x.get("priceCurrency") or ""))
                haut = f" à {x['highPrice']} {mon}" if k == "lowPrice" and x.get("highPrice") else ""
                faits.append(f"Prix{sur} : {'à partir de ' if k == 'lowPrice' else ''}{x[k]} {mon}{haut}".strip())
                break
        h = x.get("openingHoursSpecification")
        for o in (h if isinstance(h, list) else [h] if h else [])[:14]:
            if isinstance(o, dict):
                ouv, fer = str(o.get("opens") or "")[:5], str(o.get("closes") or "")[:5]
                quand = _jours(o.get("dayOfWeek")) or (f"du {o['validFrom']} au {o.get('validThrough')}" if o.get("validFrom") else "")
                faits.append(f"Horaires{sur} : {quand} " + ("fermé" if not ouv or ouv == fer else f"{ouv} à {fer}"))
        if x.get("openingHours"):
            v = x["openingHours"]
            v = ", ".join(map(str, v)) if isinstance(v, list) else str(v)
            faits.append(f"Horaires{sur} : " + re.sub(r"\b(Mo|Tu|We|Th|Fr|Sa|Su)\b", lambda m: JOURS_EN[m[1].lower()], v)[:300])
        note = x.get("aggregateRating")
        if isinstance(note, dict) and note.get("ratingValue"):
            nb = note.get("reviewCount") or note.get("ratingCount")
            faits.append(f"Note{sur} : {note['ratingValue']} sur {note.get('bestRating') or 5}" + (f" ({nb} avis)" if nb else ""))
        if "Event" in str(x.get("@type")) and x.get("startDate"):
            lieu = x.get("location") if isinstance(x.get("location"), dict) else {}
            faits.append(f"Évènement{sur} : {str(x['startDate'])[:16].replace('T', ' à ')} {lieu.get('name') or ''}".strip())
        for k in ("dateModified", "datePublished", "uploadDate"):
            if _jour(x.get(k)):
                dates.append(_jour(x[k]))
                break
        if isinstance(x.get("articleBody"), str) and len(x["articleBody"]) > 200:
            textes.append(re.sub(r"<[^>]+>", " ", html.unescape(x["articleBody"])))
        rep = x.get("acceptedAnswer")
        if isinstance(rep, dict) and rep.get("text"):
            textes.append(f"{nom} " + re.sub(r"<[^>]+>", " ", html.unescape(str(rep["text"]))))
        for k, v in x.items():
            if k not in ("openingHoursSpecification", "aggregateRating", "acceptedAnswer", "review") and isinstance(v, (dict, list)):
                voir(v, nom, prof + 1)
    for b in blocs:
        try:
            voir(_json_ld(b))
        except (TypeError, ValueError, AttributeError, RecursionError):
            continue
    return list(dict.fromkeys(faits))[:14], max(dates, default=""), textes[:12]


def _ote(source: str, balises) -> str:
    """La source sans les commentaires ni ces blocs, s'ils sont refermés. Sans expression régulière : sur une page faite de
    balises jamais fermées, elle bloquait tout Jarvis près d'une minute."""
    bas = source.lower() if len(source.lower()) == len(source) else source
    for debut, fin in [("<!--", "-->")] + [(f"<{b}", f"</{b}") for b in balises]:
        out, pos = [], 0
        while (i := bas.find(debut, pos)) >= 0 and (j := bas.find(fin, i)) >= 0:
            k = bas.find(">", j)
            k = k + 1 if k >= 0 else len(bas)
            out.append(source[pos:i])
            pos = k
        source = " ".join(out + [source[pos:]])
        bas = source.lower() if len(source.lower()) == len(source) else source
    return source


def extraire(source: str) -> Page:
    """La page lue : titre, date, lignes de texte, faits publiés. Tolère les pages abîmées."""
    p, fin = _Lecteur(), time.monotonic() + BUDGET
    try:
        for i in range(0, len(source), 32768):      # par morceaux : une page tordue (balise jamais fermée) coûterait une minute
            p.feed(source[i:i + 32768])
            if time.monotonic() > fin:
                break
        else:
            # Python 3.12.10 (celui que pose l'installateur) relit tout le reste à chaque « < » d'une balise jamais fermée : au
            # carré, des minutes. Corrigé dans les versions suivantes, sans installateur Windows : le reste est borné ici.
            p.rawdata = p.rawdata[:20000]
            p.close()
    except Exception:                               # HTMLParser peut lever sur une déclaration tordue : on garde le début
        pass
    p.ligne()
    page = p.page
    if sum(len(x.texte) for x in page.lignes) < 200 and len(source) > 1500:        # <script> ou <title> jamais refermé
        brut = _ote(source[:600_000], ("script", "style", "noscript", "svg"))
        brut = re.sub(r"<[^<>]{1,5000}>", "\n", re.sub(r"(?i)<(?:script|style)\b[^<>]{0,500}>(?=[^<]{0,5000}<(?:div|p|h\d|body))", " ", brut))
        secours = [Ligne(" ".join(html.unescape(x).split())) for x in brut.split("\n") if len(x.split()) > 2]
        if sum(len(x.texte) for x in secours) > sum(len(x.texte) for x in page.lignes):
            page.lignes = secours
    faits, date, textes = faits_publies(p.ld)
    monnaie = next((v for k, v in p.meta if "currency" in k), "")
    for k, v in p.meta:
        if k in FAIT_META and v not in ("", "0", "0.00"):
            suite = {"EUR": " €", "USD": " $"}.get(monnaie, f" {monnaie}") if FAIT_META[k] == "Prix" else ""
            faits.append(f"{FAIT_META[k]} : {v}{suite}".strip())
        elif k in DATE_META and _jour(v):
            date = max(date, _jour(v))
        elif k in ("description", "og:description") and not page.description:
            page.description = " ".join(v.split())[:400]
        elif k == "og:title" and not page.titre:
            page.titre = v
    page.titre = " ".join(page.titre.split())[:160]
    page.date = date or page.date
    page.faits = list(dict.fromkeys(faits))[:14]
    if sum(len(x.texte) for x in page.lignes if not x.mou) < 600:       # page en JavaScript : ce qu'elle publie à part
        for t in textes:
            page.lignes += [Ligne(" ".join(x.split())) for x in t.split("\n") if x.strip()]
    if page.description and not any(page.description[:60] in x.texte for x in page.lignes):
        page.lignes.insert(0, Ligne(page.description))
    return page


# --------------------------------------------------------------------------- passages et classement
BRUIT = re.compile(r"cookie|javascript|consentement|newsletter|s'abonner|inscrivez vous|mentions legales|tous droits|"
                   r"conditions generales|partager sur|creer un compte|mot de passe|vos donnees|publicite|politique de confidentialite")
VIDES = set("les des une que qui quoi est sur pour pas par avec dans mon mes ton tes son ses nos vos leur aux moi toi lui "
            "elle nous vous ils elles sais sait dit dire quel quelle quels quelles quand comment cette ces cet tout tous "
            "plus jarvis fais faire fait peux veux est ce etait sont ont avoir etre combien donne cherche trouve internet "
            "web google the and actuel actuelle actuellement moment maintenant heure heures "
            "un en de du la le il on ou et au je tu se sa si ne".split())
JOURS = "lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche"
_DATES = {plie(x)[:7] for x in MOIS + JOURS.split('|')}
# forme attendue de la réponse, d'après la question : (motif de question, motif dans le passage, mots équivalents)
FORMES = [
    (r"\bprix\b|\bcout|\btarif|\bcours d|\bvaut\b|a combien|\btaux\b|\bsmic\b",
     r"\d[\d .,\u202f\u00a0]*\s?(?:€|eur\b|euros?|\$|usd|dollars?|%)", ("prix", "tarif", "euro", "cours")),
    (r"horaire|quelle heure|\bouvert|\bferme|\bouvre|\bgarde\b",
     rf"\d{{1,2}}\s?(?:h|:)\s?\d{{0,2}}|\bferme\b|24 ?/ ?24|(?:{JOURS})", ("horaire", "ouvert", "ferme", "ouverture")),
    (r"\bscore|\bmatch|\bgagn|\bresultat|fait combien|classement", r"\b\d{1,3}\s?(?:-|–|a|/)\s?\d{1,3}\b|\bbat(?:tu|tent)?\b|victoire|vainqueur",
     ("score", "victoire", "match", "vainqueur")),
    (r"\bquand\b|\bdate\b|\bsort(?:ie)?\b|prochain", rf"\b\d{{1,2}}(?:er)? (?:{'|'.join(plie(m) for m in MOIS)})|\b20\d\d\b", ("sortie", "date")),
    (r"\bqui (?:est|dirige)|c'est qui", r"\bnomme|\belue?\b|\bactuel|en fonction|depuis", ("nomme", "actuel")),
]


def mots(text) -> list[str]:
    """Mots utiles, réduits à une racine grossière (« horaires » = « horaire », « fermeture » = « fermet »)."""
    out = []
    for w in re.findall(r"[a-z]+|\d+", plie(text)):
        if w in VIDES or len(w) < 2:
            continue
        if len(w) > 3 and w[-1] in "sx" and not w.isdigit():
            w = w[:-1]
        out.append(w if w.isdigit() else w[:7])
    return out


def passages(page: Page, taille: int = 420) -> list[tuple[str, bool]]:
    """La page en morceaux d'environ `taille` caractères, coupés aux titres : (texte, zone secondaire)."""
    lignes = page.lignes
    out: list[tuple[str, bool]] = [(f, False) for f in page.faits]
    cur, mou, titre = "", False, ""

    def poser():
        nonlocal cur
        if len(cur) >= 25 or re.search(r"\d", cur):
            out.append((cur, mou))
        cur = ""
    for x in lignes:
        t = x.texte
        if x.liens > 0.75 and not re.search(r"\d", t) and len(t) < 80:
            continue                                # entrée de menu
        if x.titre:
            poser()
            titre, mou = t[:120], x.mou
            cur = titre + " :" if not titre.endswith((":", "?", ".", "!")) else titre
            continue
        if cur and (x.mou != mou or len(cur) + len(t) > taille):
            poser()
            if titre and x.mou == mou and len(titre) < 90:
                cur = titre + " :"                  # la suite d'une rubrique garde son titre
        mou = x.mou
        while len(t) > taille * 1.4:                # paragraphe fleuve : coupé à une fin de phrase
            k = max(t.rfind(". ", 0, taille), t.rfind(" ; ", 0, taille))
            k = k + 1 if k > taille // 3 else t.rfind(" ", 0, taille)
            k = k if k > 0 else taille
            cur = (cur + " " + t[:k]).strip()
            poser()
            t = t[k:].strip()
        cur = (cur + " " + t).strip()
    poser()
    vus, uniques = set(), []
    for t, m in out:
        k = re.sub(r"\W+", " ", t.lower())[:90]
        if k not in vus:
            vus.add(k)
            uniques.append((t, m))
    return uniques


def classer(question: str, docs: list[dict]) -> list[dict]:
    """docs : {texte, titre, mou, rang}. Du plus utile au moins utile : bm25, part des mots de la question retrouvés,
    forme attendue de la réponse (un prix, une heure, un score). Sans aucun mot commun : écarté."""
    q = list(dict.fromkeys(mots(question)))
    if not q or not docs:
        return []
    forts = {w for w in q if not w.isdigit() and w not in _DATES} or set(q)     # « 2026 » seul ne prouve rien
    fq = plie(question)
    formes = [(re.compile(rep), eq) for quoi, rep, eq in FORMES if re.search(quoi, fq)]
    sac = [mots(d["texte"]) for d in docs]
    titres = [set(mots(d.get("titre"))) for d in docs]
    n, moyen = len(docs), sum(map(len, sac)) / len(docs) or 1.0
    df = {w: sum(w in s for s in map(set, sac)) for w in q}
    idf = {w: math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5)) for w in q}
    equiv = {plie(e)[:7] for _, eq in formes for e in eq}
    total = len(q)
    out = []
    for d, s, t in zip(docs, sac, titres):
        tf = {w: s.count(w) for w in q}
        dans, titre = {w for w in q if tf[w]}, {w for w in q if w in t}
        if not (dans | titre) & forts:
            continue
        bm = sum(idf[w] * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * len(s) / moyen)) for w in dans)
        couvre = (len(dans) + 0.7 * len(titre - dans)) / total
        note = bm + 4.0 * couvre
        texte = plie(d["texte"])
        if formes:
            bonne = any(rep.search(d["texte"].lower()) or rep.search(texte) for rep, _ in formes)
            note += (2.5 * couvre + (0.4 if equiv & set(s) else 0)) if bonne else -1.0
        elif not dans:
            note -= 1.5
        if d.get("fait"):
            note += 0.8
        if d.get("mou"):
            note -= 1.2
        if BRUIT.search(texte):
            note -= 2.5
        note -= 0.12 * d.get("rang", 0)
        out.append(dict(d, note=round(note, 3), couvre=round(couvre, 3)))
    out.sort(key=lambda d: -d["note"])
    return out


def date_dite(jour: str) -> str:
    """« 2026-12-24 » -> « 24/12/2026 » ; vide si inconnue ou absurde (page datée du futur)."""
    try:
        d = dt.date.fromisoformat(jour)
    except ValueError:
        return ""
    return f"{d:%d/%m/%Y}" if d <= dt.date.today() + dt.timedelta(1) else ""
