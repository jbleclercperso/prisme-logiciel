"""Outils divers : e-mail, météo, lecture de page web, mémoire, minuteurs et rappels."""
from __future__ import annotations

import datetime as dt
import json
import mimetypes
import os
import re
import threading
import webbrowser
from email.message import EmailMessage
from pathlib import Path

from ..config import DATA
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


def load_facts() -> list[dict]:
    """Les faits retenus : texte, catégorie, date, source (« dit » par lui ou retenu en « auto »).
    Les anciennes mémoires, de simples textes, sont lues telles quelles."""
    try:
        raw = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    facts = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str) and item.strip():
            facts.append({"texte": item.strip(), "categorie": "", "date": "", "source": "dit"})
        elif isinstance(item, dict) and str(item.get("texte", "")).strip():
            facts.append({"texte": str(item["texte"]).strip(), "categorie": str(item.get("categorie", "")),
                          "date": str(item.get("date", "")), "source": str(item.get("source", "dit"))})
    return facts


def load_memory() -> list[str]:
    return [f["texte"] for f in load_facts()]


def _save_memory(items: list) -> None:
    MEMORY_FILE.parent.mkdir(exist_ok=True)
    MEMORY_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9@]+(?:[.-][a-z0-9]+)*", _plain(text)) if len(w) > 1}


def known(text: str, facts: list[dict] | None = None) -> bool:
    """Vrai si ce fait est déjà en mémoire, mot pour mot ou presque."""
    mine = _words(text)
    for f in load_facts() if facts is None else facts:
        other = _words(f["texte"])
        if mine == other or (mine and other and len(mine & other) / len(mine | other) >= 0.8):
            return True
    return False


def add_fact(text: str, categorie: str = "", source: str = "dit") -> bool:
    """Ajoute un fait daté à la mémoire, sauf s'il y est déjà. Renvoie vrai s'il a été ajouté."""
    text = " ".join(str(text).split())
    facts = load_facts()
    if not text or known(text, facts):
        return False
    facts.append({"texte": text, "categorie": categorie, "date": dt.date.today().isoformat(), "source": source})
    _save_memory(facts)
    return True


def forget_exact(text: str) -> None:
    _save_memory([f for f in load_facts() if f["texte"] != text])


@tool("memoriser",
      "Retient durablement une information sur l'utilisateur (préférence, contact, adresse e-mail d'un proche, "
      "habitude, projet, décision...). Elle sera connue aux prochains démarrages.",
      {"information": {"type": "string"},
       "categorie": {"type": "string", "enum": ["personne", "projet", "preference", "decision", "autre"]}},
      ["information"])
def memoriser(information: str, categorie: str = "") -> str:
    text = " ".join(information.split())
    if not add_fact(text, categorie):
        return "Je le savais déjà."
    from . import annulation
    annulation.record(f"mémorisation « {text[:50]} »", lambda: forget_exact(text))
    return "Mémorisé."


@tool("oublier", "Supprime de la mémoire les informations contenant un texte donné.",
      {"texte": {"type": "string"}}, ["texte"])
def oublier(texte: str) -> str:
    items = load_facts()
    kept = [f for f in items if texte.lower() not in f["texte"].lower()]
    _save_memory(kept)
    return f"{len(items) - len(kept)} information(s) oubliée(s)."


@tool("lire_memoire", "Relit tout ce que Jarvis a mémorisé.")
def lire_memoire() -> str:
    return "\n".join(f"- {i}" for i in load_memory()) or "Mémoire vide."


# --- minuteurs et rappels ---------------------------------------------------
_timers: list[tuple[dt.datetime, str, threading.Timer]] = []
REMINDERS_FILE = DATA / "rappels.json"


def _save_reminders() -> None:
    now = dt.datetime.now()
    data = [[w.isoformat(), msg] + ([g] if (g := getattr(t, "genre", "")) else []) for w, msg, t in _timers if w > now]
    try:
        REMINDERS_FILE.parent.mkdir(exist_ok=True)
        REMINDERS_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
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
    _schedule((when - now).total_seconds(), prefixe + message)
    return f"Rappel programmé pour {when:%d/%m à %H:%M}."


@tool("lister_rappels", "Liste les minuteurs et rappels en attente.")
def lister_rappels() -> str:
    now = dt.datetime.now()
    pending = [(w, msg) for w, msg, t in _timers if w > now and t.is_alive()]
    return "\n".join(f"- {w:%d/%m %H:%M:%S} : {msg}" for w, msg in sorted(pending)) or "Aucun rappel en attente."
