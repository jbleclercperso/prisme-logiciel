"""Outils divers : e-mail, météo, lecture de page web, mémoire, minuteurs et rappels."""
from __future__ import annotations

import datetime as dt
import functools
import json
import mimetypes
import os
import re
import shutil
import threading
import time
import webbrowser
from email.message import EmailMessage
from pathlib import Path

from ..config import DATA, ecrire_json
from .files import resolve
from .registry import runtime, tool

# --- web --------------------------------------------------------------------
WMO = {0: "ciel dégagé", 1: "peu nuageux", 2: "partiellement nuageux", 3: "couvert", 45: "brouillard",
       48: "brouillard givrant", 51: "bruine légère", 53: "bruine", 55: "bruine forte", 61: "pluie faible",
       63: "pluie", 65: "pluie forte", 71: "neige faible", 73: "neige", 75: "neige forte", 80: "averses",
       81: "averses", 82: "fortes averses", 95: "orage", 96: "orage avec grêle", 99: "orage violent"}


@tool("meteo", "Météo actuelle et prévisions sur 3 jours pour une ville.",
      {"ville": {"type": "string"}}, ["ville"])
def meteo(ville: str) -> str:
    import requests
    geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                       params={"name": ville, "count": 1, "language": "fr"}, timeout=15).json()
    if not geo.get("results"):
        return f"ERREUR : ville introuvable : {ville}"
    g = geo["results"][0]
    w = requests.get("https://api.open-meteo.com/v1/forecast", timeout=15, params={
        "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto", "forecast_days": 3,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}).json()
    c, d = w["current"], w["daily"]
    lines = [f"{g['name']} ({g.get('country', '')}) maintenant : {c['temperature_2m']}°C "
             f"(ressenti {c['apparent_temperature']}°C), {WMO.get(c['weather_code'], '?')}, "
             f"vent {c['wind_speed_10m']} km/h."]
    for i, day in enumerate(d["time"]):
        lines.append(f"{day} : {WMO.get(d['weather_code'][i], '?')}, {d['temperature_2m_min'][i]}°C à "
                     f"{d['temperature_2m_max'][i]}°C, pluie {d['precipitation_probability_max'][i]} %.")
    return "\n".join(lines)


DELAI_MOTEUR = (2, 4)           # connexion, lecture ; la borne d'ensemble est dans repondre_web.moteurs


def _search_brave(query: str, limit: int) -> tuple[list[str], str]:
    """Recherche par l'API Brave (clé dans .env : JARVIS_BRAVE_CLE). Sans clé : moteur ignoré."""
    import html
    import requests
    key = os.environ.get("JARVIS_BRAVE_CLE", "").strip()
    if not key:
        return [], "Brave : pas de clé"
    r = requests.get("https://api.search.brave.com/res/v1/web/search", timeout=DELAI_MOTEUR,
                     params={"q": query, "count": min(limit, 20), "country": "fr", "search_lang": "fr"},
                     headers={"X-Subscription-Token": key, "Accept": "application/json"})
    if r.status_code != 200:
        return [], f"Brave : code {r.status_code}"
    clean = lambda t: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(t or ""))).strip()  # noqa: E731
    items = ((r.json().get("web") or {}).get("results") or [])[:limit]
    return ([f"- {clean(i.get('title'))}\n  {i.get('url', '')}\n  "
             + " ".join(x for x in (f"({i['page_age'][:10]})" if i.get("page_age") else "", clean(i.get("description"))) if x)
             for i in items],
            f"Brave : code 200, {len(items)} résultats")


def vraie_url(url: str) -> str:
    """Les liens de redirection des moteurs (Bing « ck/a?…&u=a1… », DuckDuckGo « l/?uddg= ») vers la vraie page."""
    import base64
    from urllib.parse import parse_qs, urlparse
    u = urlparse("https:" + url if url.startswith("//") else url)
    q = parse_qs(u.query)
    if "bing.com" in u.netloc and u.path.startswith("/ck/") and q.get("u"):
        code = q["u"][0].removeprefix("a1")
        try:
            real = base64.urlsafe_b64decode(code + "=" * (-len(code) % 4)).decode("utf-8")
            if real.startswith("http"):
                return real
        except (ValueError, UnicodeDecodeError):
            pass
    if "duckduckgo.com" in u.netloc and q.get("uddg"):
        return q["uddg"][0]
    return url


def _search_ddg(query: str, limit: int) -> tuple[list[str], str]:
    import html
    import requests
    r = requests.post("https://html.duckduckgo.com/html/", data={"q": query, "kl": "fr-fr"}, timeout=DELAI_MOTEUR,
                      headers={"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"})
    clean = lambda s: " ".join(html.unescape(re.sub(r"<[^>]+>", "", s)).split())  # noqa: E731
    out = []
    blocks = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=class="result__a"|\Z)', r.text, flags=re.S)
    for href, title, rest in blocks:
        url = vraie_url(html.unescape(href))
        if "duckduckgo.com" in url[:40]:                 # publicité (y.js) : pas un résultat
            continue
        snippet = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', rest, flags=re.S)
        out.append(f"- {clean(title)}\n  {url}\n  {clean(snippet.group(1)) if snippet else ''}")
        if len(out) >= limit:
            break
    return out, f"DuckDuckGo : code {r.status_code}, {len(r.text)} caractères"


_PUB = re.compile(r"bing\.com/aclick|duckduckgo\.com/y\.js|googleadservices|doubleclick|/aclk\?")
_CREUX = set("le la les un une des de du d l et ou a au aux en dans sur pour par que qui quoi quel quelle quels quelles "
             "est sont c ce cet cette ces comment pourquoi combien quand ou y il elle on je tu me te se ne pas plus "
             "avec sans the of and to in is what how".split())


_QUAND = re.compile(r"20\d\d|janvier|fevrier|mars|avril|mai|juin|juillet|aout|septembre|octobre|novembre|decembre|aujourd|hui|hier|demain|"
                    r"soir|matin|midi|jour|semaine|mois|annee|actuel\w*|maintenant|dernier\w*|prochain\w*|date|heure")


def _pertinents(results: list[str], query: str) -> list[str]:
    """22/12 : ne garde que les résultats qui parlent de la question. Un moteur de repli ne retenait que le premier mot :
    « prix Goncourt 2026 » donnait le prix du fioul. Il faut un autre mot de la question que le premier (dates à part)."""
    termes = [t for t in dict.fromkeys(re.findall(r"[a-z0-9]{3,}", _plain(query))) if t not in _CREUX and not _QUAND.fullmatch(t)]
    if len(termes) < 2:                             # un seul mot : rien à recouper
        return results
    return [r for r in results if any(t in _plain(r) for t in termes[1:])]


def _search_ddgs(query: str, limit: int, moteur: str = "duckduckgo") -> tuple[list[str], str]:
    """22/12 : bibliothèque ddgs, qui se présente comme un vrai navigateur. Chez JB, les pages HTML de DuckDuckGo
    répondaient 202 (robot détecté) et Bing ne gardait que le premier mot de la question. Un moteur par appel : ils
    partent ensemble (repondre_web.moteurs). Sans la bibliothèque : moteur ignoré."""
    try:
        from ddgs import DDGS
    except ImportError:
        return [], "ddgs : non installé"
    out, vus = [], set()
    for x in DDGS(timeout=DELAI_MOTEUR[1]).text(query, region="fr-fr", max_results=limit + 2, backend=moteur) or []:
        url = str(x.get("href") or "")
        if url.startswith("http") and url not in vus and not _PUB.search(url):
            vus.add(url)
            out.append(f"- {' '.join(str(x.get('title') or '').split())[:110]}\n  {url}\n  {' '.join(str(x.get('body') or '').split())}")
    return out[:limit], f"{moteur} : {len(out)} résultats"


def _search_bing(query: str, limit: int) -> tuple[list[str], str]:
    import html
    import requests
    r = requests.get("https://www.bing.com/search", params={"q": query, "setlang": "fr", "cc": "FR"}, timeout=DELAI_MOTEUR,
                     headers={"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"})
    clean = lambda s: " ".join(html.unescape(re.sub(r"<[^>]+>", "", s)).split())  # noqa: E731
    out = []
    for block in re.findall(r'<li class="b_algo".*?</li>', r.text, flags=re.S):
        link = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, flags=re.S)
        if not link:
            continue
        snippet = re.search(r'<p[^>]*>(.*?)</p>', block, flags=re.S)
        out.append(f"- {clean(link.group(2))}\n  {vraie_url(html.unescape(link.group(1)))}\n  {clean(snippet.group(1)) if snippet else ''}")
        if len(out) >= limit:
            break
    return out, f"Bing : code {r.status_code}, {len(r.text)} caractères"


UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def _montrer_liens(requete: str, results: list[str]) -> None:
    """0.39 : les résultats s'affichent aussi en cartes cliquables dans la fenêtre d'aperçu (artefacts.recherche)."""
    from .. import config as _cfg
    try:
        if not ((_cfg.load_config().get("artefacts") or {}).get("recherche", True)):
            return
        from urllib.parse import urlparse
        from .. import artefacts
        items = []
        for r in results:
            lines = [x.strip() for x in r.strip().lstrip("- ").split("\n")]
            url = next((x for x in lines if x.startswith("http")), "")
            if not url:
                continue
            items.append({"titre": lines[0], "url": url, "site": urlparse(url).netloc.removeprefix("www."),
                          "extrait": " ".join(x for x in lines[1:] if x != url)})
        if items:
            artefacts.montrer("liens", requete[:1].upper() + requete[1:], {"items": items[:8]},
                              sous_titre=f"{len(items)} résultats sur Internet")
    except Exception as e:
        print(f"[artefacts] liens non affichés : {type(e).__name__}: {e}")


@tool("chercher_web",
      "Cherche sur Internet et renvoie les premiers résultats (titre, adresse, extrait), sans lire les pages : pour "
      "trouver une ADRESSE (site, fichier à télécharger). Pour répondre à une question, utilise repondre_web.",
      {"requete": {"type": "string"}, "nombre": {"type": "integer", "description": "Défaut 6."}}, ["requete"],
      court="Trouve des adresses de sites ou de fichiers sur Internet. Pour répondre à une question : repondre_web.")
def chercher_web(requete: str, nombre: int = 6) -> str:
    from . import repondre_web as rw
    results, notes = rw.moteurs(requete, max(1, int(nombre)))
    if results:
        rw.retenir(requete, [rw.fiche(r) for r in results])
        _montrer_liens(requete, results)
        return "\n".join(results)
    return ("ERREUR : aucun résultat. Les moteurs ont répondu sans résultat exploitable (" + " ; ".join(notes)
            + "). Solution de repli : ouvrir la recherche avec l'outil navigateur.")


@tool("lire_page_web", "Lit une page web et renvoie son texte, sans les menus (pour la lire ou la résumer). Avec "
      "« question » : seulement les passages qui y répondent.",
      {"url": {"type": "string"},
       "question": {"type": "string", "description": "Ce qu'on cherche dans la page (facultatif)."}}, ["url"],
      court="Lit le texte d'une page web dont on a l'adresse ; « question » : seulement les passages utiles.")
def lire_page_web(url: str, question: str = "") -> str:
    from . import repondre_web as rw
    return rw.texte_page(url, question)


# --- mémoire ----------------------------------------------------------------
MEMORY_FILE = DATA / "memoire.json"


def _plain(text: str) -> str:
    import unicodedata
    text = str(text).lower().replace("œ", "oe").replace("æ", "ae")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


_illisible = False                  # la dernière lecture de la mémoire a échoué alors que le fichier existe
_mem = threading.RLock()            # la voix, la fenêtre et la relecture de fond écrivent la même mémoire


def _seul(f):
    """Lire, changer, réécrire la mémoire d'un seul tenant : sans cela un fait ajouté au même moment était perdu."""
    @functools.wraps(f)
    def tenu(*a, **k):
        with _mem:
            return f(*a, **k)
    return tenu


def load_facts() -> list[dict]:
    """Les faits retenus : texte, catégorie, date, source (« dit » par lui ou retenu en « auto »). En plus, s'il y a
    lieu (0.45) : appui « suppose » (Jarvis l'a déduit, il ne l'a pas dit) et avant (versions remplacées, datées).
    Les anciennes mémoires, de simples textes, sont lues telles quelles."""
    global _illisible
    try:
        with _mem:
            raw = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
            _illisible = False
    except FileNotFoundError:
        _illisible = False
        return []
    except OSError as e:                            # tenu un instant par un antivirus ou OneDrive : là, mais illisible
        print(f"[mémoire] illisible ({type(e).__name__}: {e})")
        _illisible = True
        return []
    except ValueError:                              # fichier abîmé : mis de côté, jamais écrasé par une mémoire vide
        try:
            shutil.copy2(MEMORY_FILE, MEMORY_FILE.with_suffix(".abime.json"))
        except OSError:
            pass
        return []
    facts = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str) and item.strip():
            facts.append({"texte": item.strip(), "categorie": "", "date": "", "source": "dit"})
        elif isinstance(item, dict) and str(item.get("texte", "")).strip():
            facts.append({"texte": str(item["texte"]).strip(), "categorie": str(item.get("categorie", "")),
                          "date": str(item.get("date", "")), "source": str(item.get("source", "dit")),
                          **{k: item[k] for k in ("appui", "avant") if item.get(k)}})
    return facts


def load_memory() -> list[str]:
    return [f["texte"] + (" (supposé, à vérifier)" if f.get("appui") == "suppose" else "") for f in load_facts()]


def _save_memory(items: list) -> None:
    with _mem:
        if _illisible:                              # « items » part d'une mémoire crue vide : l'écrire effacerait tout
            raise OSError("la mémoire est tenue par un autre programme, réessaie dans un instant")
        ecrire_json(MEMORY_FILE, items)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9@]+(?:[.-][a-z0-9]+)*", _plain(text)) if len(w) > 1}


_VIDES = set("les des une que qui est sur pas par son ses ces cet aux ils mes ton tes nos vos leur leurs elle elles nous "
             "vous dans avec pour sont etre cette plus tout tous fait ont ete ici donc mais bien tres aussi jour".split())


def racines(text: str) -> set[str]:
    """Les mots qui portent le sens, réduits à leur début (« habite », « habitait » → « habit »), et les nombres."""
    return {w[:5] for w in re.findall(r"[a-z0-9]+", _plain(text))
            if w.isdigit() or (len(w) > 2 and w not in _VIDES)}


def known(text: str, facts: list[dict] | None = None) -> bool:
    """Vrai si ce fait est déjà en mémoire, mot pour mot ou presque."""
    return fait_connu(text, load_facts() if facts is None else facts) is not None


def fait_connu(text: str, facts: list[dict]) -> dict | None:
    """Le fait qui dit déjà la même chose. « n'aime plus » et « aime », « le 3 mai » et « le 5 mai », « habite
    Rennes » et « habite Caen » se ressemblent mais ne disent PAS la même chose (0.45)."""
    mine, sens = _words(text), racines(text)
    nie = bool(re.search(r"\bn(?:e |'|’)", str(text).lower()))
    for f in facts:
        other, autre = _words(f["texte"]), racines(f["texte"])
        if mine == other and sens == autre:
            return f
        if nie != bool(re.search(r"\bn(?:e |'|’)", f["texte"].lower())) or sens - autre or not sens:
            continue                                # il apporte un mot, un nom ou un nombre : ce n'est pas le même
        if len(sens) >= 2 or len(mine & other) / len(mine | other) >= 0.8:
            return f
    return None


@_seul
def add_fact(text: str, categorie: str = "", source: str = "dit", appui: str = "") -> bool:
    """Ajoute un fait daté à la mémoire, sauf s'il y est déjà. Renvoie vrai s'il a été ajouté (ou confirmé : un
    fait supposé qu'il dit lui-même devient sûr)."""
    text = " ".join(str(text).split())
    facts = load_facts()
    if not text:
        return False
    old = fait_connu(text, facts)
    if old is not None:
        if old.get("appui") != "suppose" or appui == "suppose":
            return False
        old.pop("appui")
        old.update(texte=text, date=dt.date.today().isoformat(), source=source)
        _save_memory(facts)
        return True
    facts.append({"texte": text, "categorie": categorie, "date": dt.date.today().isoformat(), "source": source,
                  **({"appui": appui} if appui else {})})
    _save_memory(facts)
    return True


@_seul
def replace_fact(ancien: str, nouveau: str, categorie: str = "", source: str = "dit") -> bool:
    """Un fait contredit : la nouvelle version prend sa place, l'ancienne est gardée à côté avec ses dates."""
    nouveau = " ".join(str(nouveau).split())
    facts = load_facts()
    f = next((x for x in facts if x["texte"] == ancien), None)
    if f is None or not nouveau or nouveau == ancien:
        return False
    f["avant"] = (list(f.get("avant") or []) + [{"texte": ancien, "date": f["date"],
                                                 "jusqu": dt.date.today().isoformat()}])[-5:]
    f.pop("appui", None)
    jumeau = fait_connu(nouveau, [x for x in facts if x is not f])      # « retiens que… » l'avait déjà ajouté : un seul reste
    if jumeau is not None:
        facts.remove(jumeau)
    f.update(texte=nouveau, date=dt.date.today().isoformat(), source=source, categorie=categorie or f["categorie"])
    _save_memory(facts)
    return True


def forget_exact(text: str) -> None:
    with _mem:
        _save_memory([f for f in load_facts() if f["texte"] != text])
    from . import souvenirs
    souvenirs._noter_oubli([text])                  # effacé par lui : la relecture de fond ne le réapprend pas


@tool("memoriser",
      "Retient durablement une information sur l'utilisateur (préférence, contact, adresse e-mail d'un proche, "
      "habitude, projet, décision...). Elle sera connue aux prochains démarrages.",
      {"information": {"type": "string"},
       "categorie": {"type": "string", "enum": ["personne", "projet", "preference", "decision", "autre"]}},
      ["information"], court="Retient pour toujours une information sur lui (goût, proche, projet, décision).")
def memoriser(information: str, categorie: str = "") -> str:
    from . import annulation, souvenirs
    text = " ".join(information.split())
    interne = runtime.suivi is not None and str(runtime.phrase or "").startswith("[Bilan automatique]")
    if interne and not text.startswith("Leçon"):    # 0.45 : la relecture du soir, pas lui : mêmes contrôles que la mémoire
        dits = "\n".join(re.findall(r"\[vous\] (.*)", runtime.phrase))                          # automatique
        appui = souvenirs.appui(text, dits)
        if not appui or souvenirs.secret(text) or souvenirs.oublie(text):
            return "Non retenu : il ne l'a pas dit, ou il l'a fait oublier. N'insiste pas."
        return "Mémorisé." if add_fact(text, categorie, "auto", "suppose" if appui == "suppose" else "") else "Je le savais déjà."
    from ..accords import dite
    if souvenirs.secret(text) and not re.search(r"\b(?:retiens|retenir|note|memorise|souviens|souvenir|rappelle|enregistre|garde|n'oublie)\b", _plain(dite())):
        return "Non retenu : c'est un code ou un mot de passe, et il ne t'a pas demandé de le retenir. N'insiste pas."
    added = add_fact(text, categorie)
    souvenirs.citer([text])                         # « oublie ça », « c'est faux, c'est… » juste après
    if not added:
        return "Je le savais déjà."
    souvenirs.lever_oubli(text)
    annulation.record(f"mémorisation « {text[:50]} »", lambda: forget_exact(text))
    return "Mémorisé."


@tool("oublier", "Supprime de la mémoire les informations sur un sujet. Vide ou « ça » = ce dont on vient de parler.",
      {"texte": {"type": "string"}}, ["texte"],
      court="Oublie ce qui est retenu sur un sujet ; « ça » = ce dont on vient de parler.")
def oublier(texte: str) -> str:
    from . import souvenirs
    return souvenirs.oublier(texte)


@tool("lire_memoire", "Dit ce que Jarvis sait de lui (sujet « moi » ou vide), d'une personne ou d'un projet, avec les "
      "dates. Pour « qu'est-ce que tu sais sur moi », « sur Paul ».",
      {"sujet": {"type": "string"}}, court="Ce que tu sais de lui (« moi »), d'une personne ou d'un projet, daté.")
def lire_memoire(sujet: str = "") -> str:
    if not sujet.strip():
        return "\n".join(f"- {i}" for i in load_memory()) or "Mémoire vide."
    from . import souvenirs
    return souvenirs.ce_que_je_sais(sujet)


# --- minuteurs et rappels ---------------------------------------------------
_timers: list[tuple[dt.datetime, str, threading.Timer]] = []
REMINDERS_FILE = DATA / "rappels.json"


def _save_reminders() -> None:
    now = dt.datetime.now()
    data = [[w.isoformat(), msg] + ([g] if (g := getattr(t, "genre", "")) else []) for w, msg, t in _timers if w > now]
    try:
        ecrire_json(REMINDERS_FILE, data)
    except OSError:
        pass


def _fire(message: str, when: dt.datetime | None = None) -> None:
    if when is not None and (reste := (when - dt.datetime.now()).total_seconds()) > 60:
        moi = threading.current_thread()            # plus de 20 jours : une minuterie ne va pas si loin, on repart
        _timers[:] = [x for x in _timers if x[2] is not moi]    # sinon le même rappel serait enregistré deux fois
        _schedule(reste, message, genre=getattr(moi, "genre", ""))
        return
    runtime.notify(message)
    _save_reminders()


def _schedule(seconds: float, message: str, save: bool = True, genre: str = "") -> dt.datetime:
    when = dt.datetime.now() + dt.timedelta(seconds=seconds)
    t = threading.Timer(min(seconds, 20 * 86400), _fire, args=[message, when])
    t.daemon = True
    t.genre = genre                                 # « minuteur » : retrouvé même si son message ne le dit pas
    t.start()
    _timers.append((when, message, t))
    if save:
        _save_reminders()
    return when


def _annulable(quoi: str, when: dt.datetime) -> None:
    """« Annule ça » juste après : c'est ce minuteur qui part, pas l'action d'avant."""
    from . import annulation

    def defaire() -> None:
        for x in [x for x in _timers if x[0] == when]:
            x[2].cancel()
            _timers.remove(x)
        _save_reminders()
    annulation.record(quoi, defaire)


def restore_reminders() -> list[str]:
    """Au démarrage : reprogramme les rappels enregistrés, renvoie ceux qui ont été manqués."""
    try:
        data = json.loads(REMINDERS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    now, missed = dt.datetime.now(), []
    for iso, msg, *genre in data:
        when = dt.datetime.fromisoformat(iso)
        if when > now:
            _schedule((when - now).total_seconds(), msg, save=False, genre=genre[0] if genre else "")
        else:
            missed.append(f"{msg} (prévu le {when:%d/%m à %H:%M})")
    _save_reminders()
    return missed


@tool("attendre",
      "Fait une pause de quelques secondes (30 au plus), le temps qu'un logiciel s'ouvre, qu'une page se "
      "charge ou qu'une animation finisse, avant l'action suivante. C'est l'outil à utiliser pour patienter : "
      "ne jamais utiliser minuteur pour cela.",
      {"secondes": {"type": "number"}}, ["secondes"])
def attendre(secondes: float) -> str:
    import time
    time.sleep(max(0.0, min(30.0, float(secondes))))
    return "Pause terminée."


@tool("minuteur", "Lance un minuteur DEMANDÉ PAR L'UTILISATEUR (cuisson, pause…) : Jarvis l'annonce à voix "
      "haute quand le temps est écoulé. Ne pas s'en servir pour patienter entre deux actions : utiliser attendre.",
      {"secondes": {"type": "integer"}, "message": {"type": "string", "description": "Ce qu'il faut annoncer."}},
      ["secondes"])
def minuteur(secondes: int, message: str = "Le minuteur est terminé.") -> str:
    when = _schedule(max(1, int(secondes)), message, genre="minuteur")
    _annulable("minuteur", when)
    return f"Minuteur lancé, fin à {when:%H:%M:%S}."


@tool("rappel", "Programme un rappel vocal à une heure donnée aujourd'hui (ou demain si l'heure est passée), ou un "
      "autre jour. Le rappel est conservé même si Jarvis est relancé entre-temps.",
      {"heure": {"type": "string", "description": "Format HH:MM (24 h)."}, "message": {"type": "string"},
       "jour": {"type": "string", "description": "demain, lundi, 2026-12-28… Vide : le prochain passage de l'heure."}},
      ["heure", "message"], court="Rappel vocal à une heure donnée, aujourd'hui ou un autre jour (jour).")
def rappel(heure: str, message: str, jour: str = "") -> str:
    from .horloge import quand                      # 0.45 : jour dit (« demain », « lundi »)
    now = dt.datetime.now()
    try:
        when = quand(heure, jour, now)
    except ValueError as e:
        return f"ERREUR : {e}."
    prefixe = "" if message.startswith(("Rappel", "Réveil")) else "Rappel : "
    _annulable(f"rappel « {message.removeprefix('Rappel : ').rstrip('.')[:50]} »", _schedule((when - now).total_seconds(), prefixe + message))
    return f"Rappel programmé pour {when:%d/%m à %H:%M}."


@tool("lister_rappels", "Liste les minuteurs et rappels en attente.")
def lister_rappels() -> str:
    now = dt.datetime.now()
    pending = [(w, msg) for w, msg, t in _timers if w > now and t.is_alive()]
    return "\n".join(f"- {w:%d/%m %H:%M:%S} : {msg}" for w, msg in sorted(pending)) or "Aucun rappel en attente."
