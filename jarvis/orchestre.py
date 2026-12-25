"""Tâches longues orchestrées (0.40) : Jarvis prend son temps, comme Claude, et rend un document propre.

« Va sur Internet et fais-moi un PDF complet sur l'ensemencement en multiculture, avec des photos et une page
interactive » : un fil de fond mène le travail seul, même pendant des heures.

1. Planifier : le sujet découpé en sections (titre, objectif, requêtes web, image) ; les étapes qui en découlent
   sont écrites dans data/orchestre.json, avec leur état. Le résultat de chaque étape est un fichier du dossier
   de travail (Documents/Jarvis/<sujet>) : un arrêt de Jarvis ou du PC ne fait refaire que l'étape coupée.
2. Exécuter chaque étape avec le bon moteur :
   - le petit modèle local trie et résume les pages lues (gratuit, rapide) ;
   - le gros modèle local quand la carte graphique est libre (ComfyUI garde toujours la main) ;
   - Claude par le forfait (Agent SDK, jamais l'API payante) pour le plan, la rédaction et la synthèse, quand il
     est permis (mode forfait, ou mixte avec le renfort autorisé, ou demandé par JB au lancement).
   Un moteur qui manque ou qui échoue passe la main au suivant.
3. Contrôler chaque résultat (JSON valide, longueur, sources citées, français, pas de refus) ; sinon nouvel essai
   avec les défauts relevés ; au bout des essais, la meilleure version est gardée et signalée.
4. Contenu : recherche web, lecture des pages, images libres de Wikimedia Commons (auteur, licence et source).
5. Livrer : document.pdf (Edge sans fenêtre, --print-to-pdf : aucune dépendance) avec couverture, sommaire,
   figures, sources ; interactif.html (sommaire qui suit la lecture, recherche, sections repliables, images en
   grand, petit quiz). Une phrase courte à la fin et un encadré avec les liens.
"""
from __future__ import annotations

import html as _html
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

from . import config as _config

DEFAULTS = {"actif": True, "sections_max": 8, "sources_par_section": 3, "essais": 2, "modele_claude": "sonnet",
            "delai_claude": 600, "delai_local": 900, "mots_par_page": 380}
FILE: Path | None = None            # data/orchestre.json (remplacé pendant les essais)
RACINE: Path | None = None          # Documents/Jarvis (remplacé pendant les essais)
MOTEURS: dict | None = None         # essais : {"claude"|"gros"|"petit": fonction(prompt, system, json_mode) -> str}
WEB: dict = {}                      # essais : {"chercher", "lire", "images", "telecharger"}
PDF = None                          # essais : fonction(html: Path, pdf: Path) -> str ('' = réussi, sinon l'erreur)
OUVERTES = ("en_cours", "pause", "bloque")
LIBELLES = {"en_cours": "en cours", "pause": "en pause", "bloque": "bloquée", "termine": "terminée",
            "annule": "annulée"}
UA = "JarvisAssistant/0.40 (personal assistant)"
ECARTES = ("youtube.", "facebook.", "pinterest.", "instagram.", "tiktok.", "amazon.", "twitter.", "x.com",
           "linkedin.", "reddit.")
LICENCES_LIBRES = re.compile(r"cc[ -]?by|cc0|public domain|domaine public|\bpd\b|pd-|gfdl|cc-by|attribution", re.I)
REFUS = re.compile(r"je ne peux pas|je ne suis pas en mesure|en tant qu'(?:ia|intelligence)|as an ai|i cannot|"
                   r"i can't|je n'ai pas accès|notes de recherche|les notes (?:ne|fournies)|les sources (?:fournies|ne )", re.I)
_lock = threading.RLock()
_reveil = threading.Event()
_fil: dict = {"thread": None, "core": None}
etat_courant = {"tache": "", "etape": ""}       # pendant qu'une étape tourne (pour l'état et les essais)


# --------------------------------------------------------------------------- réglages et état sur disque
def options() -> dict:
    try:
        cfg = _config.load_config().get("orchestre") or {}
    except Exception:
        cfg = {}
    return {**DEFAULTS, **{k: v for k, v in cfg.items() if v is not None}}


def _path() -> Path:
    return FILE or (_config.DATA / "orchestre.json")


def load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("taches"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"taches": []}


def save(data: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)                      # jamais de fichier à moitié écrit si le PC s'éteint


def _racine() -> Path:
    if RACINE is not None:
        return RACINE
    from .tools.files import resolve
    return resolve("documents") / "Jarvis"


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", str(text).lower()).encode("ascii", "ignore").decode()


def _find(data: dict, nom: str = "", states=OUVERTES) -> dict | None:
    """La tâche nommée (extrait du sujet ou numéro), sinon la plus récente parmi `states`."""
    cands = [t for t in data["taches"] if t["etat"] in states]
    if nom:
        k = _plain(nom).strip()
        hit = [t for t in cands if k == str(t["id"]) or k in _plain(t["sujet"])]
        return hit[-1] if hit else None
    return cands[-1] if cands else None


def _journal(t: dict, texte: str) -> None:
    t.setdefault("journal", []).append(time.strftime("%H:%M ") + texte)
    del t["journal"][:-40]
    try:
        from .tools.registry import runtime
        runtime.log("tache longue", f"{t['sujet'][:40]} : {texte[:200]}")
    except Exception:
        pass


# --------------------------------------------------------------------------- moteurs
def claude_permis(config: dict | None = None, core=None) -> bool:
    """Claude (forfait) n'est appelé que si Jarvis y est déjà : forfait, ou mixte avec le renfort autorisé
    (règle commune du cerveau : brain.claude_autorise)."""
    config = config or _config.load_config()
    kind = str((config.get("cerveau") or {}).get("fournisseur") or "")
    if kind == "mixte" and core is not None and hasattr(getattr(core, "brain", None), "renfort"):
        try:
            return bool(core.brain.renfort())
        except Exception:
            return False
    try:
        from .brain import claude_autorise
        return bool(claude_autorise(config))
    except Exception:
        return kind in ("forfait", "api")


def _installes(config: dict) -> dict:
    from . import ressources
    return {n: mo for n, mo in ressources._installes(config).items()
            if mo and not re.search(r"embed|bge|minilm|nomic|\be5\b|gte-|rerank", n.lower())}   # modèles d'index exclus


def _petit(config: dict) -> str | None:
    """Le modèle local déjà chargé (pas de changement de modèle sur la carte), sinon le plus petit installé."""
    from . import local
    sizes = _installes(config)
    held = [m["nom"] for m in local.loaded(config) if m["nom"] in sizes]
    if held:
        return min(held, key=sizes.get)
    return min(sizes, key=sizes.get) if sizes else None


def _gros(config: dict) -> str | None:
    """Le plus gros modèle local qui tient en entier dans la place libre de la carte, s'il est plus fort que le petit."""
    from . import local, ressources
    sizes = _installes(config)
    cards = ressources.cartes(cache=0)
    if not sizes or not cards or not cards[0].get("total"):
        return None
    ours = sum(m["carte"] for m in local.loaded(config)) / ressources.MO
    free = cards[0]["total"] - cards[0]["utilise"] + ours - 400
    small = _petit(config)
    for name, mo in sorted(sizes.items(), key=lambda kv: -kv[1]):
        if ressources.besoin_mo(mo, 16384) <= free and (small is None or mo > sizes.get(small, 0)):
            return name
    return None


def _ollama(config: dict, model: str, prompt: str, system: str, json_mode: bool) -> str:
    import requests
    from . import local
    deja = any(local.same(m["nom"], model) for m in local.loaded(config))
    garde = (config.get("cerveau") or {}).get("ollama_garde", -1)
    body = {"model": model, "stream": False, "think": False,
            "keep_alive": garde if deja else "3m",          # celui que Jarvis tient reste ; ceux qu'on charge partent
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "options": {"num_ctx": _config.fenetre_de(config, model) or 16384, "temperature": 0.4}}     # la sienne : pas de rechargement
    if json_mode:
        body["format"] = "json"
    r = requests.post(local.base(config) + "/api/chat", json=body, timeout=(10, float(options()["delai_local"])))
    if r.status_code >= 400 and "think" in r.text:      # Ollama ancien : sans l'option « think »
        body.pop("think", None)
        r = requests.post(local.base(config) + "/api/chat", json=body, timeout=(10, float(options()["delai_local"])))
    r.raise_for_status()
    text = (r.json().get("message") or {}).get("content") or ""
    return re.sub(r"(?s)<think>.*?</think>", "", text).strip()


def _claude(prompt: str, system: str, model: str, accord: bool = False) -> str:
    """Par brain.deleguer_claude : le forfait (jamais l'API payante), conversation jetable, témoin allumé.
    accord=True : JB a demandé Claude lui-même pour cette tâche (« avec Claude ») alors que le mode ne l'autorise
    pas d'office ; son accord vaut pour cette tâche seulement."""
    from .brain import claude_autorise, deleguer_claude
    config = _config.load_config()
    if accord and not claude_autorise(config) and (config.get("cerveau") or {}).get("fournisseur") != "ollama":
        config = {**config, "cerveau": {**config["cerveau"], "fournisseur": "forfait"}}
    out = deleguer_claude(config, prompt, system, modele=model, web=False, max_tours=2,
                          delai=float(options()["delai_claude"]))
    if out.startswith("ERREUR"):
        raise RuntimeError(out.removeprefix("ERREUR : ")[:300])
    return out


def _chaine(role: str, t: dict) -> list[str]:
    """Moteurs à essayer dans l'ordre. Rédaction : Claude (s'il est permis) > gros local > petit local.
    Tri et résumés : petit local > Claude."""
    lourd = role in ("plan", "redaction", "synthese")
    order = ["claude", "gros", "petit"] if lourd else ["petit", "gros", "claude"]
    if MOTEURS is not None:
        return [n for n in order if n in MOTEURS and (n != "claude" or t.get("claude"))]
    out = []
    try:
        config = _config.load_config()
    except Exception:
        config = {}
    for n in order:
        if n == "claude" and t.get("claude"):
            out.append(n)
        elif n == "gros" and lourd and config and _gros(config):
            out.append(n)
        elif n == "petit" and config and _petit(config):
            out.append(n)
    return out


def appeler(role: str, t: dict, prompt: str, system: str, json_mode: bool = False) -> tuple[str, str]:
    """Pose la question au premier moteur disponible ; un moteur qui échoue passe la main. Renvoie (texte, moteur)."""
    errors = []
    for name in _chaine(role, t):
        try:
            if MOTEURS is not None:
                text = MOTEURS[name](prompt, system, json_mode)
            elif name == "claude":
                model = options()["modele_claude"] if role != "tri" else "haiku"
                text = _claude(prompt + ("\nRéponds uniquement par le JSON demandé." if json_mode else ""), system, model,
                               accord=bool(t.get("accord_claude")))
            else:
                config = _config.load_config()
                model = _gros(config) if name == "gros" else _petit(config)
                if not model:
                    raise RuntimeError("aucun modèle local")
                text = _ollama(config, model, prompt, system, json_mode)
            if text and text.strip():
                t.setdefault("moteurs", {})[name] = t.get("moteurs", {}).get(name, 0) + 1
                return text.strip(), name
            errors.append(f"{name} : réponse vide")
        except Exception as e:
            errors.append(f"{name} : {type(e).__name__} {str(e)[:120]}")
    raise RuntimeError("aucun moteur n'a répondu (" + " ; ".join(errors or ["aucun moteur disponible"]) + ")")


def _json(text: str):
    """Le premier objet JSON d'une réponse (blocs ```json tolérés)."""
    text = re.sub(r"```(?:json)?", "", text or "")
    start = text.find("{")
    if start < 0:
        raise ValueError("pas de JSON")
    depth, instr, esc = 0, False, False
    for i in range(start, len(text)):
        c = text[i]
        if instr:
            esc = (c == "\\") and not esc
            if c == '"' and not esc:
                instr = False
            elif c != "\\":
                esc = False
            continue
        if c == '"':
            instr = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise ValueError("JSON incomplet")


# --------------------------------------------------------------------------- web
def chercher(requete: str, n: int = 6) -> list[dict]:
    if "chercher" in WEB:
        return WEB["chercher"](requete, n)
    from .tools import repondre_web as rw                   # sans les cartes de l'aperçu
    bruts, _ = rw.moteurs(requete, n, delai=8.0, fond=True)
    return [f for f in map(rw.fiche, bruts) if f["url"]]


def vraie_url(url: str) -> str:
    from .tools import extras
    return extras.vraie_url(url)


def lire(url: str) -> str:
    if "lire" in WEB:
        return WEB["lire"](url)
    from .tools import extras
    return extras.lire_page_web(url)


def lire_ensemble(urls: list[str], sujet: str, taille: int = 7000) -> dict[str, str]:
    """0.45 : plusieurs pages lues en même temps ; d'une page longue, les passages qui parlent du sujet (dans leur ordre)."""
    if "lire" in WEB:
        out = {}
        for u in urls:
            try:
                out[u] = WEB["lire"](u)
            except Exception:
                pass
        return out
    from . import web_texte as wt
    from .tools import repondre_web as rw
    out = {}
    for u, page in rw.lire_plusieurs(urls, len(urls), delai=12.0).items():
        if not isinstance(page, wt.Page):
            continue
        texte = page.texte()
        if len(texte) > taille:
            docs = [{"texte": x, "mou": m, "titre": page.titre, "ordre": i} for i, (x, m) in enumerate(wt.passages(page))]
            gardes, long = [], 0
            for d in wt.classer(sujet, docs):
                if long + len(d["texte"]) > taille:
                    break
                gardes.append(d)
                long += len(d["texte"])
            debut = texte[:taille - long] if long < 2500 else ""        # peu de passages : le début de la page en plus
            texte = "\n".join([d["texte"] for d in sorted(gardes, key=lambda d: d["ordre"])] + [debut]).strip()
        out[u] = texte
    return out


def images_libres(requete: str, n: int = 4) -> list[dict]:
    """Images libres : Wikimedia Commons, sinon Openverse (Creative Commons). {url, page, auteur, licence, legende}."""
    if "images" in WEB:
        return WEB["images"](requete, n)
    import requests
    pages = []
    for essai in range(3):                  # Commons répond parfois « trop occupé » : on réessaie un peu plus tard
        r = requests.get("https://commons.wikimedia.org/w/api.php", timeout=20, headers={"User-Agent": UA}, params={
            "action": "query", "format": "json", "generator": "search", "gsrsearch": f"{requete} filetype:bitmap",
            "gsrnamespace": 6, "gsrlimit": max(4, n * 3), "prop": "imageinfo", "iiprop": "url|extmetadata|mime",
            "iiurlwidth": 1100})
        r.raise_for_status()
        if "error" not in r.json():
            pages = sorted(((r.json().get("query") or {}).get("pages") or {}).values(), key=lambda p: p.get("index", 99))
            break
        time.sleep(2 + 2 * essai)
    out = []
    for p in pages:
        info = (p.get("imageinfo") or [{}])[0]
        if info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        meta = info.get("extmetadata") or {}

        def m(k: str) -> str:
            return re.sub(r"<[^>]+>", "", str((meta.get(k) or {}).get("value") or "")).strip()
        licence = m("LicenseShortName")
        if not LICENCES_LIBRES.search(licence):
            continue
        out.append({"url": info.get("thumburl") or info.get("url"), "page": info.get("descriptionurl", ""),
                    "auteur": " ".join(m("Artist").split())[:120] or "auteur inconnu", "licence": licence,
                    "legende": " ".join(m("ImageDescription").split())[:200]
                    or p.get("title", "").removeprefix("File:").rsplit(".", 1)[0]})
        if len(out) >= n:
            break
    if not out:
        out = _openverse(requete, n)
    return out


def _openverse(requete: str, n: int) -> list[dict]:
    import requests
    try:
        r = requests.get("https://api.openverse.org/v1/images/", timeout=20, headers={"User-Agent": UA},
                         params={"q": requete, "page_size": max(3, n * 2)})
        r.raise_for_status()
        found = r.json().get("results") or []
    except Exception:
        return []
    out = []
    for x in found:
        if not x.get("url") or str(x.get("filetype") or "jpg").lower() not in ("jpg", "jpeg", "png"):
            continue
        lic = str(x.get("license") or "").lower()
        licence = ("CC0" if lic == "cc0" else "Domaine public" if lic == "pdm" else
                   f"CC {lic.upper()} {x.get('license_version') or ''}".strip())
        out.append({"url": x["url"], "page": x.get("foreign_landing_url") or x["url"],
                    "auteur": str(x.get("creator") or "auteur inconnu")[:120], "licence": licence,
                    "legende": str(x.get("title") or requete)[:200]})
        if len(out) >= n:
            break
    return out


def telecharger(url: str, dest: Path) -> bool:
    if "telecharger" in WEB:
        return WEB["telecharger"](url, dest)
    import requests
    with requests.get(url, timeout=(15, 60), headers={"User-Agent": UA}, stream=True) as r:
        r.raise_for_status()
        if not r.headers.get("content-type", "").startswith("image/"):
            return False
        data = r.raw.read(8_000_000, decode_content=True)
    dest.write_bytes(data)
    return True


def _image_ok(path: Path) -> bool:
    try:
        head = path.read_bytes()[:8]
    except OSError:
        return False
    return path.stat().st_size > 3000 and (head[:3] == b"\xff\xd8\xff" or head[:8] == b"\x89PNG\r\n\x1a\n")


# --------------------------------------------------------------------------- lancement et suivi
def _nom_dossier(sujet: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", sujet).strip(" .")
    s = " ".join(s.split())[:60].strip(" .") or "Tâche"
    return s[:1].upper() + s[1:]


def lancer(sujet: str, demande: str = "", livrables: str = "pdf,html", pages: int = 0, sections: int = 0,
           claude: bool | None = None, core=None) -> dict:
    """Crée la tâche (étape « plan » seulement : les autres viennent du plan) et réveille le fil."""
    sujet = " ".join(str(sujet).split()).strip(" .") or "Recherche"
    want = {x.strip().lower() for x in re.split(r"[,; ]+", livrables or "pdf,html") if x.strip()}
    want = {"pdf" if "pdf" in x else "html" if ("html" in x or "interac" in x or "page" in x) else x for x in want}
    want = [x for x in ("pdf", "html") if x in want] or ["pdf", "html"]
    with _lock:
        data = load()
        root = _racine()
        name = _nom_dossier(sujet)
        folder, k = root / name, 2
        while folder.exists() and any(t.get("dossier") == str(folder) for t in data["taches"]):
            folder, k = root / f"{name} ({k})", k + 1
        folder.mkdir(parents=True, exist_ok=True)
        ident = max([int(t["id"]) for t in data["taches"]] + [0]) + 1
        t = {"id": ident, "sujet": sujet, "demande": demande or sujet, "dossier": str(folder), "etat": "en_cours",
             "livrables": want, "pages": int(pages or 0), "sections_voulues": int(sections or 0),
             "claude": claude_permis(core=core) if claude is None else bool(claude),
             "accord_claude": bool(claude) and not claude_permis(core=core),
             "cree": time.time(), "maj": time.time(), "etapes": [_etape("plan", "Préparer le plan")],
             "sources": [], "images": [], "resultat": {}, "moteurs": {}}
        _journal(t, "tâche créée" + (" (Claude permis)" if t["claude"] else " (tout en local)"))
        data["taches"].append(t)
        closed = [x for x in data["taches"] if x["etat"] not in OUVERTES]
        data["taches"] = [x for x in data["taches"] if x["etat"] in OUVERTES or x in closed[-20:]]
        save(data)
    _assurer_fil(core)
    _reveil.set()
    return t


def _etape(genre: str, titre: str, section: int | None = None) -> dict:
    return {"genre": genre, "titre": titre, "section": section, "etat": "a_faire", "essais": 0, "moteur": "",
            "note": "", "duree": 0.0}


def avancement(t: dict) -> tuple[int, int, int]:
    """(faites, total, pourcentage). Avant le plan, le total n'est pas connu : on compte 12 étapes."""
    done = sum(1 for e in t["etapes"] if e["etat"] in ("faite", "passee"))
    total = len(t["etapes"]) if len(t["etapes"]) > 1 else 12
    return done, total, 100 if t["etat"] == "termine" else min(99, round(100 * done / max(1, total)))


def resume(t: dict, detail: bool = False) -> str:
    done, total, pct = avancement(t)
    cur = next((e for e in t["etapes"] if e["etat"] in ("en_cours", "a_faire")), None)
    mins = int(((t.get("fin") or time.time()) - t["cree"]) // 60)
    line = f"« {t['sujet']} » : {LIBELLES.get(t['etat'], t['etat'])}, {pct} % ({done} étapes sur {total}, {mins} min)"
    if t["etat"] in OUVERTES and cur:
        line += f", étape en cours : {cur['titre'].lower()}"
    if t["etat"] == "bloque" and t.get("motif"):
        line += f". Bloquée : {t['motif'][:200]}"
    res = t.get("resultat") or {}
    if res:
        line += ". Fichiers : " + ", ".join(str(v) for v in res.values())
    if detail:
        plan = t.get("plan") or {}
        line += f"\nDemande : {t['demande'][:400]}\nDossier : {t['dossier']}"
        if plan.get("sections"):
            line += "\nPlan : " + " ; ".join(s["titre"] for s in plan["sections"])
        line += "\nÉtapes :\n" + "\n".join(
            f"  {i + 1}. [{e['etat']}] {e['titre']}" + (f" ({e['moteur']})" if e["moteur"] else "")
            + (f" — {e['note'][:160]}" if e["note"] else "") for i, e in enumerate(t["etapes"]))
        line += f"\nSources trouvées : {len(t['sources'])}, images : {len(t['images'])}"
        if t.get("moteurs"):
            line += ", moteurs : " + ", ".join(f"{k} ×{v}" for k, v in t["moteurs"].items())
    return line


def changer(action: str, nom: str = "") -> str:
    """pause, reprendre, annuler. Renvoie la phrase à dire."""
    with _lock:
        data = load()
        states = {"pause": ("en_cours",), "reprendre": ("pause", "bloque"), "annuler": OUVERTES}[action]
        t = _find(data, nom, states)
        if t is None:
            return "ERREUR : aucune tâche longue " + {"pause": "en cours", "reprendre": "en pause ou bloquée",
                                                       "annuler": "ouverte"}[action] + (f" pour « {nom} »." if nom else ".")
        if action == "pause":
            t["etat"] = "pause"
            msg = f"Tâche « {t['sujet']} » mise en pause" + (" (l'étape en cours se termine d'abord)."
                                                              if etat_courant["tache"] == str(t["id"]) else ".")
        elif action == "reprendre":
            t["etat"], t["motif"] = "en_cours", ""
            for e in t["etapes"]:
                if e["etat"] == "echouee":
                    e.update(etat="a_faire", essais=0)
            msg = f"Je reprends la tâche « {t['sujet']} »."
        else:
            t.update(etat="annule", fin=time.time())
            msg = f"Tâche « {t['sujet']} » annulée. Ce qui est fait reste dans {t['dossier']}."
        _journal(t, action)
        t["maj"] = time.time()
        save(data)
    _reveil.set()
    return msg


# --------------------------------------------------------------------------- encadrés
def _carte_progression(t: dict) -> str:
    done, total, pct = avancement(t)
    sym = {"faite": "✓", "passee": "–", "en_cours": "●", "echouee": "✗", "a_faire": "○"}
    col = {"faite": "#3ddc97", "en_cours": "#8b7cff", "echouee": "#ff6e8a", "passee": "#9aa3b2", "a_faire": "#9aa3b2"}
    rows = "".join(
        f'<div style="display:flex;gap:8px;padding:3px 0;opacity:{1 if e["etat"] != "a_faire" else .6}">'
        f'<span style="color:{col[e["etat"]]};width:14px">{sym[e["etat"]]}</span>'
        f'<span style="flex:1">{_html.escape(e["titre"])}</span>'
        f'<span style="color:#9aa3b2;font-size:12px">{_html.escape(e["moteur"])}</span></div>'
        for e in t["etapes"][:30])
    return (f'<div style="font-size:14px"><div style="display:flex;justify-content:space-between;margin-bottom:6px">'
            f'<b>{pct} %</b><span style="color:#9aa3b2">{done}/{total} étapes · {LIBELLES.get(t["etat"], "")}</span></div>'
            f'<div style="height:8px;border-radius:4px;background:#ffffff14;overflow:hidden;margin-bottom:10px">'
            f'<div style="height:100%;width:{pct}%;background:linear-gradient(90deg,#8b7cff,#4cc9f0)"></div></div>'
            f'{rows}<div class="ligne cliquable" data-chemin="{_html.escape(t["dossier"])}" '
            f'style="margin-top:10px;cursor:pointer;color:#7aa2ff">Ouvrir le dossier de travail</div></div>')


def montrer_progression(t: dict) -> None:
    try:
        from . import artefacts
        artefacts.montrer("html", t["sujet"][:1].upper() + t["sujet"][1:], {"html": _carte_progression(t)},
                          sous_titre="Tâche longue", ident=f"orchestre-{t['id']}")
    except Exception as e:
        print(f"[orchestre] encadré : {type(e).__name__}: {e}")


def _montrer_livraison(t: dict) -> None:
    res = t.get("resultat") or {}
    lignes = []
    for key, label in (("pdf", "Document PDF"), ("html", "Page interactive")):
        if res.get(key):
            lignes.append(f'<div class="ligne cliquable" data-chemin="{_html.escape(res[key])}" style="cursor:pointer;'
                          f'padding:8px 0"><b>{label}</b><br><span style="color:#9aa3b2;font-size:12px">'
                          f'{_html.escape(res[key])}</span></div>')
    stats = (f"{len([s for s in (t.get('plan') or {}).get('sections', [])])} sections · {len(t['images'])} images · "
             f"{len(t['sources'])} sources · {int(((t.get('fin') or time.time()) - t['cree']) // 60)} min")
    try:
        from . import artefacts
        artefacts.montrer("html", (t.get("plan") or {}).get("titre") or t["sujet"],
                          {"html": f'<div style="font-size:14px">{"".join(lignes)}'
                                   f'<div style="color:#9aa3b2;margin-top:8px">{stats}</div></div>'},
                          sous_titre="Tâche longue terminée", ident=f"orchestre-{t['id']}")
    except Exception as e:
        print(f"[orchestre] encadré : {type(e).__name__}: {e}")


# --------------------------------------------------------------------------- étapes
SYSTEME = ("Tu travailles seul, en fond, pour JB, sur une tâche longue de recherche documentaire. Tu écris en "
           "français, avec précision, sans inventer de faits ni de chiffres absents des notes.")


def _nb_sections(t: dict) -> tuple[int, int]:
    hi = int(options()["sections_max"])
    if t.get("sections_voulues"):
        n = max(1, min(hi, t["sections_voulues"]))
        return n, n
    if t.get("pages"):
        n = max(2, min(hi, t["pages"] + 1))
        return n, n
    return 4, min(hi, 7)


def _plan_secours(t: dict) -> dict:
    titres = ["Définitions et principes", "Les techniques principales", "Mise en pratique", "Avantages, limites et conseils"]
    lo, hi = _nb_sections(t)
    return {"titre": t["sujet"][:1].upper() + t["sujet"][1:], "sous_titre": "Dossier documentaire",
            "image_couverture": t["sujet"], "sections": [
                {"titre": s, "objectif": s, "requetes": [f"{t['sujet']} {s.lower()}"], "image": t["sujet"]}
                for s in titres[:max(lo, min(hi, 4))]]}


def etape_plan(t: dict, e: dict) -> str:
    lo, hi = _nb_sections(t)
    nb = f"exactement {lo}" if lo == hi else f"de {lo} à {hi}"
    prompt = (f"Demande de JB : {t['demande']}\nSujet : {t['sujet']}\n{e['note'] and 'Défauts du premier essai : ' + e['note'] + chr(10)}"
              f"Prépare le plan d'un dossier documentaire complet, avec {nb} sections qui ne se recouvrent pas. "
              "Rends UNIQUEMENT ce JSON :\n"
              '{"titre": "titre du dossier", "sous_titre": "une phrase", "image_couverture": "requête courte EN ANGLAIS '
              'pour trouver une photo sur Wikimedia Commons", "sections": [{"titre": "...", "objectif": "ce que la '
              'section doit expliquer, en une phrase", "requetes": ["requête web en français", "autre requête"], '
              '"image": "requête courte EN ANGLAIS pour une photo de cette section"}]}')
    text, moteur = appeler("plan", t, prompt, SYSTEME, json_mode=True)
    e["moteur"] = moteur
    plan = _json(text)
    secs = [s for s in (plan.get("sections") or []) if isinstance(s, dict) and str(s.get("titre") or "").strip()]
    if not secs:
        raise ValueError("plan sans section")
    if len(secs) < (lo if t.get("sections_voulues") else min(lo, 2)):
        raise ValueError(f"{len(secs)} sections au lieu de {lo} au moins")
    secs = secs[:hi]
    for s in secs:
        s["titre"] = str(s["titre"]).strip()[:120]
        s["objectif"] = str(s.get("objectif") or s["titre"])[:300]
        reqs = [str(q).strip() for q in (s.get("requetes") or []) if str(q).strip()]
        s["requetes"] = reqs[:3] or [f"{t['sujet']} {s['titre']}"]
        s["image"] = str(s.get("image") or t["sujet"])[:100]
    t["plan"] = {"titre": str(plan.get("titre") or t["sujet"])[:140], "sous_titre": str(plan.get("sous_titre") or "")[:240],
                 "image_couverture": str(plan.get("image_couverture") or t["sujet"])[:100], "sections": secs}
    _ajouter_etapes(t)
    return f"{len(secs)} sections"


def _ajouter_etapes(t: dict) -> None:
    secs = t["plan"]["sections"]
    steps = [_etape("recherche", f"Rechercher : {s['titre']}", i) for i, s in enumerate(secs)]
    steps.append(_etape("images", "Trouver des images libres"))
    steps += [_etape("redaction", f"Rédiger : {s['titre']}", i) for i, s in enumerate(secs)]
    steps.append(_etape("synthese", "Introduction, points clés et quiz"))
    steps.append(_etape("mise_en_page", "Mise en page"))
    if "pdf" in t["livrables"]:
        steps.append(_etape("pdf", "Fabriquer le PDF"))
    steps.append(_etape("livraison", "Livrer"))
    t["etapes"] = [x for x in t["etapes"] if x["genre"] == "plan"] + steps


def _source(t: dict, url: str, titre: str) -> int:
    for s in t["sources"]:
        if s["url"] == url:
            return s["n"]
    n = len(t["sources"]) + 1
    t["sources"].append({"n": n, "url": url, "titre": titre[:160]})
    return n


def _trier_page(t: dict, e: dict, sec: dict, r: dict, page: str) -> dict | None:
    """Les faits utiles d'une page, triés par le modèle ; None si elle ne sert à rien."""
    url = r["url"]
    if len(page) < 400:
        return None
    prompt = (f"Sujet du dossier : {t['sujet']}\nSection : {sec['titre']} — {sec['objectif']}\n"
              f"Page « {r['titre']} » ({url}) :\n{page[:9000]}\n\n"
              "Relève les faits utiles à cette section (précis, vérifiables, chiffres et noms compris), en "
              'français. Rends UNIQUEMENT ce JSON : {"pertinent": true ou false, "points": ["fait 1", "fait 2"]} '
              "(8 points au plus ; pertinent false si la page ne parle pas du sujet).")
    try:
        text, moteur = appeler("tri", t, prompt, SYSTEME, json_mode=True)
        got = _json(text)
        e["moteur"] = moteur
    except Exception:
        got = {"pertinent": True, "points": [page[:1200]]}     # sans moteur : l'extrait brut, trié plus tard
    points = [str(p).strip() for p in (got.get("points") or []) if str(p).strip()][:8]
    if got.get("pertinent") is False or not points:
        return None
    return {"n": _source(t, url, r["titre"]), "titre": r["titre"], "url": url, "points": points}


def etape_recherche(t: dict, e: dict) -> str:
    sec = t["plan"]["sections"][e["section"]]
    folder = Path(t["dossier"]) / "notes"
    folder.mkdir(exist_ok=True)
    want = int(options()["sources_par_section"])
    seen = {s["url"] for s in t["sources"]}
    queries = sec["requetes"][e["essais"] % len(sec["requetes"]):] + sec["requetes"]
    if e["essais"]:
        queries.append(f"{t['sujet']} {sec['titre']}")
    notes, lus = [], 0
    for q in dict.fromkeys(queries):
        bons = []
        for r in chercher(q, 8):
            url = r["url"]
            if any(b in url for b in ECARTES) or url in seen or url.lower().endswith(".pdf"):
                continue
            seen.add(url)
            bons.append(r)
        while bons and len(notes) < want and lus < want * 3:
            lot, bons = bons[:want - len(notes) + 1], bons[want - len(notes) + 1:]     # une page d'avance
            pages = lire_ensemble([r["url"] for r in lot], f"{t['sujet']} {sec['titre']} {sec['objectif']}")
            lus += len(lot)
            for r in lot:
                if len(notes) >= want:
                    break
                note = _trier_page(t, e, sec, r, pages.get(r["url"]) or "")
                if note:
                    notes.append(note)
        if len(notes) >= want:
            break
    if not notes:
        raise ValueError("aucune page utile trouvée")
    (folder / f"section_{e['section'] + 1}.json").write_text(json.dumps(notes, ensure_ascii=False, indent=1),
                                                             encoding="utf-8")
    return f"{len(notes)} sources retenues"


def etape_images(t: dict, e: dict) -> str:
    folder = Path(t["dossier"]) / "images"
    folder.mkdir(exist_ok=True)
    plan, got = t["plan"], []
    wanted = [("couverture", plan.get("image_couverture") or t["sujet"])] + \
             [(i, s.get("image") or s["titre"]) for i, s in enumerate(plan["sections"])]
    used = {im["page"] for im in t["images"]}
    for place, query in wanted:
        if any(im.get("place") == place for im in t["images"]):
            continue
        try:
            cands = images_libres(query, 3) or images_libres(t["sujet"], 3)
        except Exception:
            cands = []
        words = {w for w in re.findall(r"[a-z]{4,}", _plain(query))}
        for c in cands:
            if c.get("page") in used or not c.get("url"):
                continue
            if words and not words & set(re.findall(r"[a-z]{4,}", _plain(f"{c.get('legende', '')} {c.get('page', '')}"))):
                continue                                # sans rapport visible avec la requête : mieux vaut pas d'image
            ext = ".png" if str(c["url"]).lower().split("?")[0].endswith(".png") else ".jpg"
            dest = folder / f"image_{place}{ext}"
            try:
                if not telecharger(c["url"], dest) or not _image_ok(dest):
                    dest.unlink(missing_ok=True)
                    continue
            except Exception:
                dest.unlink(missing_ok=True)
                continue
            used.add(c.get("page"))
            got.append(dict(c, fichier=f"images/{dest.name}", place=place))
            break
    t["images"] += got
    if not t["images"]:
        e["note"] = "aucune image libre trouvée"
        return "aucune image (le document sera sans illustration)"
    return f"{len(t['images'])} images libres"


def _notes(t: dict, i: int) -> list:
    try:
        return json.loads((Path(t["dossier"]) / "notes" / f"section_{i + 1}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _mots_cible(t: dict) -> int:
    n = max(1, len(t["plan"]["sections"]))
    if t.get("pages"):
        return max(110, int(t["pages"] * int(options()["mots_par_page"]) * 0.8 / n))
    return 450


def controler_section(texte: str, cible: int, sources: set) -> list[str]:
    """Défauts d'une section rédigée (liste vide = bonne)."""
    out = []
    words = len(re.findall(r"\w+", texte))
    if words < cible * 0.6:
        out.append(f"trop courte ({words} mots pour {cible} attendus)")
    if words > cible * 2.2:
        out.append(f"trop longue ({words} mots pour {cible} attendus)")
    if REFUS.search(texte):
        out.append("contient un refus, une remarque sur toi-même ou sur les notes")
    cited = {int(x) for x in re.findall(r"\[(\d+)\]", texte)}
    if sources and not cited & sources:
        out.append("aucune source citée sous la forme [n]")
    f = f" {_plain(texte)} "
    fr = sum(f.count(w) for w in (" le ", " la ", " les ", " des ", " est ", " et ", " une "))
    en = sum(f.count(w) for w in (" the ", " and ", " is ", " of ", " with "))
    if en > fr:
        out.append("pas en français")
    return out


def etape_redaction(t: dict, e: dict) -> str:
    i, plan = e["section"], t["plan"]
    sec, notes, cible = plan["sections"][i], _notes(t, i), _mots_cible(t)
    autres = "; ".join(s["titre"] for j, s in enumerate(plan["sections"]) if j != i)
    corpus = "\n".join(f"[{n['n']}] {n['titre']} :\n" + "\n".join(f"- {p}" for p in n["points"]) for n in notes)
    prompt = (f"Dossier : {plan['titre']} — {plan.get('sous_titre', '')}\nDemande de JB : {t['demande']}\n"
              f"Rédige la section « {sec['titre'] } » ({sec['objectif']}). Les autres sections ({autres}) traitent "
              f"le reste : ne les répète pas.\nNotes de recherche (sources numérotées) :\n{corpus or '(aucune note)'}\n\n"
              f"Environ {cible} mots. Forme : paragraphes clairs, éventuellement des intertitres « ### » et des listes "
              "« - », du **gras** pour les notions clés. Cite les sources par leur numéro entre crochets, comme [2], "
              "juste après le fait. N'écris pas le titre de la section, pas d'introduction générale du dossier, pas "
              "de conclusion sur toi-même. Ne parle jamais des notes ni de ce qu'elles ne disent pas : ce qui y manque, "
              "complète-le par des connaissances générales sûres, sans numéro de source. Uniquement le texte de la section.")
    if e["note"]:
        prompt += f"\nTon essai précédent avait ces défauts, corrige-les : {e['note']}"
    text, moteur = appeler("redaction", t, prompt, SYSTEME)
    e["moteur"] = moteur
    text = re.sub(rf"^\s*#+\s*{re.escape(sec['titre'])}\s*\n", "", text.strip(), flags=re.I)
    folder = Path(t["dossier"]) / "sections"
    folder.mkdir(exist_ok=True)
    defauts = controler_section(text, cible, {n["n"] for n in notes})
    best = folder / f"section_{i + 1}.md"
    if defauts:
        e["note"] = "; ".join(defauts)
        old = best.read_text(encoding="utf-8") if best.exists() else ""
        if len(re.findall(r"\w+", text)) > len(re.findall(r"\w+", old)):
            best.write_text(text, encoding="utf-8")         # meilleure version gardée en réserve
        if e["essais"] + 1 >= int(options()["essais"]) and best.exists():
            return f"gardée malgré : {e['note']}"            # au bout des essais : la meilleure, signalée
        raise ValueError(e["note"])
    best.write_text(text, encoding="utf-8")
    e["note"] = ""
    nb = len(re.findall(r"\w+", text))         # hors de la f-string : Python 3.11 y refuse la barre oblique
    return f"{nb} mots"


def etape_synthese(t: dict, e: dict) -> str:
    plan = t["plan"]
    extraits = "\n\n".join(f"## {s['titre']}\n{_section_md(t, i)[:1500]}" for i, s in enumerate(plan["sections"]))
    prompt = (f"Dossier : {plan['titre']}\nDemande de JB : {t['demande']}\nContenu rédigé :\n{extraits}\n\n"
              "Écris d'après ce contenu seulement. Rends UNIQUEMENT ce JSON : "
              '{"introduction": "chapeau de 60 à 110 mots qui donne envie de lire", '
              '"a_retenir": ["5 à 7 points clés courts"], '
              '"quiz": [{"question": "...", "choix": ["a", "b", "c"], "bonne": 0, "explication": "une phrase"}]} '
              "avec 4 questions de quiz.")
    try:
        text, moteur = appeler("synthese", t, prompt, SYSTEME, json_mode=True)
        e["moteur"] = moteur
        got = _json(text)
        intro = str(got.get("introduction") or "").strip()
        if len(intro.split()) < 20:
            raise ValueError("introduction trop courte")
    except Exception as exc:
        if e["essais"] + 1 < int(options()["essais"]):
            raise
        got, intro = {}, plan.get("sous_titre") or ""               # au bout des essais : document sans quiz
        e["note"] = f"synthèse réduite ({type(exc).__name__})"
    quiz = []
    for q in got.get("quiz") or []:
        try:
            choix = [str(c) for c in q["choix"]][:5]
            if q.get("question") and len(choix) >= 2 and 0 <= int(q.get("bonne", 0)) < len(choix):
                quiz.append({"question": str(q["question"]), "choix": choix, "bonne": int(q.get("bonne", 0)),
                             "explication": str(q.get("explication") or "")})
        except (KeyError, TypeError, ValueError):
            continue
    synth = {"introduction": intro, "a_retenir": [str(x) for x in (got.get("a_retenir") or [])][:8], "quiz": quiz[:6]}
    (Path(t["dossier"]) / "synthese.json").write_text(json.dumps(synth, ensure_ascii=False, indent=1), encoding="utf-8")
    return f"{len(synth['a_retenir'])} points clés, {len(quiz)} questions"


def _section_md(t: dict, i: int) -> str:
    try:
        return (Path(t["dossier"]) / "sections" / f"section_{i + 1}.md").read_text(encoding="utf-8")
    except OSError:
        return ""


# --------------------------------------------------------------------------- mise en page
def md_html(text: str, sources: set) -> str:
    """Le petit Markdown des sections (### intertitres, listes, gras, italique, [n]) en HTML sûr."""
    def inline(s: str) -> str:
        s = _html.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", s)

        def cite(m) -> str:
            nums = [int(x) for x in re.findall(r"\d+", m.group(1)) if int(x) in sources]
            return "".join(f'<sup class="cite"><a href="#source-{n}">{n}</a></sup>' for n in nums)
        return re.sub(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]", cite, s)
    out, para, items = [], [], []

    def flush() -> None:
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(x)}</li>" for x in items) + "</ul>")
            items.clear()
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
        elif re.match(r"^#{1,6}\s", line):
            flush()
            out.append(f"<h3>{inline(line.lstrip('#').strip())}</h3>")
        elif re.match(r"^[-*•]\s+", line) or re.match(r"^\d+[.)]\s+", line):
            if para:
                out.append(f"<p>{inline(' '.join(para))}</p>")
                para.clear()
            items.append(re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", line))
        else:
            if items:
                flush()
            para.append(line)
    flush()
    return "\n".join(out)


CSS = """
:root{--encre:#1d2433;--doux:#5b6474;--accent:#2f6b4f;--accent2:#7fb069;--fond:#fbfaf6;--carte:#fff;--trait:#e6e2d8}
*{box-sizing:border-box}html{font-size:16px}
body{margin:0;font-family:"Segoe UI",system-ui,sans-serif;color:var(--encre);background:var(--fond);line-height:1.6}
h1,h2,h3{font-family:Georgia,"Times New Roman",serif;line-height:1.25;color:#16221b}
h2{font-size:1.55rem;margin:0 0 .6rem;border-bottom:2px solid var(--accent2);padding-bottom:.25rem}
h3{font-size:1.12rem;margin:1.2rem 0 .3rem;color:var(--accent)}
p{margin:.55rem 0;text-align:justify;hyphens:auto}ul{margin:.4rem 0 .6rem 1.2rem;padding:0}li{margin:.2rem 0}
a{color:var(--accent)}sup.cite a{text-decoration:none;font-size:.72em;color:var(--accent);padding:0 1px}
figure{margin:1rem 0;break-inside:avoid}figure img{width:100%;max-height:330px;object-fit:cover;border-radius:6px}
figcaption{font-size:.78rem;color:var(--doux);margin-top:.25rem}
.couverture{min-height:250mm;display:flex;flex-direction:column;justify-content:flex-end;padding:18mm;color:#fff;
  background:#2f4a3c center/cover no-repeat;position:relative;break-after:page;border-radius:0}
.couverture::before{content:"";position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.05) 30%,rgba(10,25,18,.82))}
.couverture>*{position:relative}.couverture h1{color:#fff;font-size:2.6rem;margin:0 0 .5rem}
.couverture .sous{font-size:1.15rem;opacity:.92}.couverture .meta{margin-top:1.2rem;font-size:.85rem;opacity:.8}
.sommaire{break-after:page;padding:8mm 0}.sommaire ol{font-size:1.05rem;line-height:2}
.sommaire a{text-decoration:none;color:var(--encre)}
.intro{font-size:1.08rem;color:#2a3442;border-left:4px solid var(--accent2);padding:.2rem 0 .2rem 1rem;margin:0 0 1.2rem}
section.chap{margin:0 0 1.6rem}
.retenir{background:#eef5ea;border:1px solid #cfe3c4;border-radius:8px;padding:.8rem 1.2rem;break-inside:avoid}
.sources ol{font-size:.82rem;color:var(--doux)}.sources li{word-break:break-all}
.credits{font-size:.75rem;color:var(--doux)}
@page{size:A4;margin:16mm 15mm}
@media print{body{background:#fff}.couverture{margin:-16mm -15mm 0;min-height:297mm}a{color:inherit}}
"""


def _figure(im: dict) -> str:
    return (f'<figure><img src="{_html.escape(im["fichier"])}" alt="{_html.escape(im["legende"][:120])}">'
            f'<figcaption>{_html.escape(im["legende"][:160])} — {_html.escape(im["auteur"][:80])}, '
            f'{_html.escape(im["licence"])}</figcaption></figure>')


def _contenu(t: dict) -> dict:
    plan = t["plan"]
    try:
        synth = json.loads((Path(t["dossier"]) / "synthese.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        synth = {"introduction": plan.get("sous_titre", ""), "a_retenir": [], "quiz": []}
    known = {s["n"] for s in t["sources"]}
    cited = set()
    secs = []
    for i, s in enumerate(plan["sections"]):
        md = _section_md(t, i)
        if not md.strip():
            continue
        cited |= {int(n) for g in re.findall(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]", md) for n in re.findall(r"\d+", g)} & known
        img = next((im for im in t["images"] if im.get("place") == i), None)
        secs.append({"id": f"s{i + 1}", "titre": s["titre"], "html": md_html(md, known), "image": img})
    cover = next((im for im in t["images"] if im.get("place") == "couverture"), None)
    sources = [s for s in t["sources"] if s["n"] in cited] or t["sources"]
    return {"plan": plan, "synth": synth, "sections": secs, "cover": cover, "sources": sources}


def _bloc_fin(c: dict, t: dict) -> str:
    out = ""
    if c["synth"].get("a_retenir"):
        out += ('<section class="chap" id="retenir"><h2>À retenir</h2><div class="retenir"><ul>'
                + "".join(f"<li>{_html.escape(x)}</li>" for x in c["synth"]["a_retenir"]) + "</ul></div></section>")
    out += ('<section class="chap sources" id="sources"><h2>Sources</h2><ol>'
            + "".join(f'<li id="source-{s["n"]}" value="{s["n"]}">{_html.escape(s["titre"])} — '
                      f'<a href="{_html.escape(s["url"])}">{_html.escape(s["url"])}</a></li>' for s in c["sources"])
            + "</ol>")
    if t["images"]:
        out += ('<p class="credits"><b>Crédits des images</b> (licences libres) : ' + " ; ".join(
            f'{_html.escape(im["auteur"][:80])}, {_html.escape(im["licence"])}, '
            f'<a href="{_html.escape(im["page"])}">source</a>' for im in t["images"]) + ".</p>")
    return out + "</section>"


COMPACT = """
.couverture{min-height:0;height:62mm;padding:8mm 10mm;margin:-16mm -15mm 6mm;break-after:auto}
.couverture h1{font-size:1.9rem}.sommaire{break-after:auto;padding:0 0 2mm}.sommaire ol{line-height:1.5;font-size:.95rem}
figure img{max-height:170px}h2{font-size:1.3rem}body{font-size:15px}
"""


def page_document(t: dict) -> str:
    c, plan = _contenu(t), t["plan"]
    compact = 0 < int(t.get("pages") or 0) <= 3        # document court : pas de pleine page de couverture ni de sommaire
    style = f' style="background-image:url(\'{_html.escape(c["cover"]["fichier"])}\')"' if c["cover"] else ""
    date = time.strftime("%d/%m/%Y")
    toc = "".join(f'<li><a href="#{s["id"]}">{_html.escape(s["titre"])}</a></li>' for s in c["sections"])
    toc += ('<li><a href="#retenir">À retenir</a></li>' if c["synth"].get("a_retenir") else "") + \
        '<li><a href="#sources">Sources</a></li>'
    body = "".join(f'<section class="chap" id="{s["id"]}"><h2>{k + 1}. {_html.escape(s["titre"])}</h2>'
                   f'{_figure(s["image"]) if s["image"] else ""}{s["html"]}</section>'
                   for k, s in enumerate(c["sections"]))
    intro = f'<p class="intro">{_html.escape(c["synth"].get("introduction", ""))}</p>' if c["synth"].get("introduction") else ""
    return (f'<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>{_html.escape(plan["titre"])}</title>'
            f'<style>{CSS}{COMPACT if compact else ""}</style></head><body>'
            f'<div class="couverture"{style}><h1>{_html.escape(plan["titre"])}</h1>'
            f'<div class="sous">{_html.escape(plan.get("sous_titre", ""))}</div>'
            f'<div class="meta">Dossier préparé par Jarvis · {date} · {len(c["sources"])} sources</div></div>'
            f'<div class="sommaire"><h2>Sommaire</h2><ol>{toc}</ol>{intro}</div>'
            f'<main>{body}{_bloc_fin(c, t)}</main></body></html>')


CSS_INTERACTIF = """
body{background:#f4f2ec}.cadre{display:grid;grid-template-columns:270px 1fr;min-height:100vh}
nav{position:sticky;top:0;height:100vh;overflow:auto;background:#1f3a2e;color:#dfeee4;padding:18px 14px}
nav .titre{font-family:Georgia,serif;font-size:1.05rem;color:#fff;margin-bottom:12px}
nav input{width:100%;padding:8px 10px;border-radius:8px;border:0;margin-bottom:12px;font:inherit}
nav a{display:block;color:#cfe3d6;text-decoration:none;padding:6px 8px;border-radius:6px;font-size:.92rem}
nav a.actif,nav a:hover{background:#ffffff1f;color:#fff}
.barre{position:fixed;top:0;left:0;height:3px;background:#7fb069;z-index:9;width:0}
main{max-width:860px;padding:28px 40px 80px}
.entete{border-radius:14px;padding:44px 34px;color:#fff;background:#2f4a3c center/cover;position:relative;overflow:hidden;margin-bottom:22px}
.entete::before{content:"";position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.1),rgba(10,25,18,.8))}
.entete>*{position:relative}.entete h1{color:#fff;margin:0 0 6px;font-size:2.1rem}
section.chap{background:#fff;border-radius:12px;padding:18px 26px;margin:0 0 16px;box-shadow:0 1px 3px #0001}
section.chap h2{cursor:pointer;display:flex;justify-content:space-between;align-items:center;border:0;margin:0}
section.chap h2::after{content:"−";font-family:system-ui;color:#7fb069}
section.chap.ferme h2::after{content:"+"}section.chap.ferme .corps{display:none}
section.chap .corps{margin-top:.6rem}section.chap.cache{display:none}
figure img{cursor:zoom-in}.zoom{position:fixed;inset:0;background:#000d;display:none;align-items:center;justify-content:center;z-index:20;cursor:zoom-out}
.zoom img{max-width:94vw;max-height:90vh;border-radius:8px}
.quiz .q{margin:.8rem 0}.quiz button{display:block;width:100%;text-align:left;margin:.3rem 0;padding:.55rem .8rem;border-radius:8px;
  border:1px solid #d6d2c6;background:#faf9f5;font:inherit;cursor:pointer}
.quiz button.bon{background:#dff2d8;border-color:#7fb069}.quiz button.faux{background:#f9dede;border-color:#e08c8c}
.quiz .expl{font-size:.9rem;color:#5b6474;display:none}.quiz .score{font-weight:600;color:#2f6b4f}
mark{background:#fff3a8}
@media (max-width:860px){.cadre{grid-template-columns:1fr}nav{position:static;height:auto}main{padding:16px}}
"""

JS_INTERACTIF = """
const secs=[...document.querySelectorAll('section.chap')],liens=[...document.querySelectorAll('nav a')];
secs.forEach(s=>s.querySelector('h2').onclick=()=>s.classList.toggle('ferme'));
addEventListener('scroll',()=>{const h=document.documentElement;document.querySelector('.barre').style.width=
 (100*h.scrollTop/Math.max(1,h.scrollHeight-h.clientHeight))+'%';let cur='';secs.forEach(s=>{if(s.getBoundingClientRect().top<120)cur=s.id});
 liens.forEach(a=>a.classList.toggle('actif',a.getAttribute('href')==='#'+cur))});
document.querySelector('nav input').oninput=e=>{const q=e.target.value.trim().toLowerCase();
 secs.forEach(s=>{s.classList.toggle('cache',!!q&&!s.textContent.toLowerCase().includes(q));if(q)s.classList.remove('ferme')})};
const z=document.querySelector('.zoom');document.querySelectorAll('figure img').forEach(i=>i.onclick=()=>{z.querySelector('img').src=i.src;z.style.display='flex'});
z.onclick=()=>z.style.display='none';
let pts=0,rep=0;document.querySelectorAll('.quiz .q').forEach(q=>{const bonne=+q.dataset.bonne;q.querySelectorAll('button').forEach((b,i)=>b.onclick=()=>{
 if(q.dataset.fait)return;q.dataset.fait=1;rep++;if(i===bonne)pts++;b.classList.add(i===bonne?'bon':'faux');
 q.querySelectorAll('button')[bonne].classList.add('bon');q.querySelector('.expl').style.display='block';
 document.querySelector('.quiz .score').textContent=`Score : ${pts} / ${rep}`})});
"""


def page_interactive(t: dict) -> str:
    c, plan = _contenu(t), t["plan"]
    style = f' style="background-image:url(\'{_html.escape(c["cover"]["fichier"])}\')"' if c["cover"] else ""
    nav = "".join(f'<a href="#{s["id"]}">{k + 1}. {_html.escape(s["titre"])}</a>' for k, s in enumerate(c["sections"]))
    quiz = c["synth"].get("quiz") or []
    if quiz:
        nav += '<a href="#quiz">Quiz</a>'
    nav += ('<a href="#retenir">À retenir</a>' if c["synth"].get("a_retenir") else "") + '<a href="#sources">Sources</a>'
    body = "".join(f'<section class="chap" id="{s["id"]}"><h2>{k + 1}. {_html.escape(s["titre"])}</h2><div class="corps">'
                   f'{_figure(s["image"]) if s["image"] else ""}{s["html"]}</div></section>'
                   for k, s in enumerate(c["sections"]))
    if quiz:
        body += ('<section class="chap quiz" id="quiz"><h2>Quiz</h2><div class="corps"><p class="score"></p>' + "".join(
            f'<div class="q" data-bonne="{q["bonne"]}"><b>{_html.escape(q["question"])}</b>'
            + "".join(f"<button>{_html.escape(x)}</button>" for x in q["choix"])
            + f'<p class="expl">{_html.escape(q["explication"])}</p></div>' for q in quiz) + "</div></section>")
    intro = f'<p class="intro">{_html.escape(c["synth"].get("introduction", ""))}</p>' if c["synth"].get("introduction") else ""
    return (f'<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<title>{_html.escape(plan["titre"])}</title><style>{CSS}{CSS_INTERACTIF}</style></head><body>'
            f'<div class="barre"></div><div class="cadre"><nav><div class="titre">{_html.escape(plan["titre"])}</div>'
            f'<input placeholder="Chercher dans le dossier…">{nav}</nav><main>'
            f'<div class="entete"{style}><h1>{_html.escape(plan["titre"])}</h1><div>{_html.escape(plan.get("sous_titre", ""))}</div></div>'
            f'{intro}{body}{_bloc_fin(c, t)}</main></div><div class="zoom"><img alt=""></div>'
            f'<script>{JS_INTERACTIF}</script></body></html>')


def etape_mise_en_page(t: dict, e: dict) -> str:
    folder = Path(t["dossier"])
    if not any(_section_md(t, i).strip() for i in range(len(t["plan"]["sections"]))):
        raise ValueError("aucune section rédigée")
    (folder / "document.html").write_text(page_document(t), encoding="utf-8")
    if "html" in t["livrables"]:
        (folder / "interactif.html").write_text(page_interactive(t), encoding="utf-8")
        t["resultat"]["html"] = str(folder / "interactif.html")
    return "pages écrites"


def imprimer_pdf(html_path: Path, pdf_path: Path) -> str:
    """Edge (ou Chrome) sans fenêtre : --print-to-pdf. Renvoie '' si le PDF est fait, sinon l'erreur."""
    if PDF is not None:
        return PDF(html_path, pdf_path)
    from .hud import find_browser
    exe = find_browser()
    if not exe:
        return "ni Edge ni Chrome trouvé"
    profile = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Jarvis" / "edge-pdf"   # jamais celui de JB
    pdf_path.unlink(missing_ok=True)
    flags = 0x08000000 if os.name == "nt" else 0
    cmd = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
           "--disable-extensions", f"--user-data-dir={profile}", "--no-pdf-header-footer",
           "--virtual-time-budget=8000", f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()]
    try:
        subprocess.run(cmd, timeout=180, capture_output=True, creationflags=flags)
    except subprocess.TimeoutExpired:
        return "Edge n'a pas fini en 3 minutes"
    except OSError as e:
        return f"Edge : {e}"
    if not pdf_path.exists() or pdf_path.stat().st_size < 5000:
        return "Edge n'a pas produit le PDF"
    return ""


def pages_pdf(path: Path) -> int:
    try:
        import pypdf
        return len(pypdf.PdfReader(str(path)).pages)
    except Exception:
        return len(re.findall(rb"/Type\s*/Page[^s]", path.read_bytes()))


def etape_pdf(t: dict, e: dict) -> str:
    folder = Path(t["dossier"])
    pdf = folder / (_nom_dossier(t["plan"]["titre"])[:60] + ".pdf")
    err = imprimer_pdf(folder / "document.html", pdf)
    if err:
        raise RuntimeError(err)
    n = pages_pdf(pdf)
    if n < 1:
        raise RuntimeError("PDF illisible")
    t["resultat"]["pdf"] = str(pdf)
    t["pages_pdf"] = n
    return f"{n} pages"


def etape_livraison(t: dict, e: dict) -> str:
    if not t.get("resultat"):
        t["resultat"]["html"] = str(Path(t["dossier"]) / "document.html")
    return "livré"


ETAPES = {"plan": etape_plan, "recherche": etape_recherche, "images": etape_images, "redaction": etape_redaction,
          "synthese": etape_synthese, "mise_en_page": etape_mise_en_page, "pdf": etape_pdf, "livraison": etape_livraison}
FACULTATIVES = {"images", "synthese", "recherche"}    # en échec : passées, le document se fait sans


# --------------------------------------------------------------------------- exécution
def _occupe(core) -> bool:
    """Une demande de JB est en cours : elle passe avant (on attend la fin de l'étape suivante)."""
    return core is not None and getattr(core, "channel", None) is not None


def faire_une_etape(core=None) -> str:
    """Exécute la prochaine étape de la plus ancienne tâche en cours. Renvoie une ligne de bilan, '' si rien."""
    with _lock:
        data = load()
        t = next((x for x in data["taches"] if x["etat"] == "en_cours"), None)
        if t is None:
            return ""
        e = next((x for x in t["etapes"] if x["etat"] in ("a_faire", "en_cours")), None)
        if e is None:
            t.update(etat="termine", fin=time.time())
            _journal(t, "terminée")
        else:
            e["etat"] = "en_cours"
            t["maj"] = time.time()
            ident, index = t["id"], t["etapes"].index(e)
        save(data)
    if e is None:
        return _terminer(core, t)
    etat_courant.update(tache=str(ident), etape=e["titre"])
    t0, err, note = time.time(), "", ""
    try:
        note = ETAPES[e["genre"]](t, e) or ""
    except Exception as exc:
        err = f"{type(exc).__name__ if not isinstance(exc, (ValueError, RuntimeError)) else ''} {exc}".strip()
    finally:
        etat_courant.update(tache="", etape="")
    with _lock:
        data = load()
        cur = next((x for x in data["taches"] if x["id"] == ident), None)
        if cur is None:
            return ""
        # le travail de l'étape (plan, sources, images, résultat) est repris ; l'état (pause, annulée) reste celui du disque
        for k in ("plan", "sources", "images", "resultat", "moteurs", "pages_pdf"):
            if k in t:
                cur[k] = t[k]
        if e["genre"] == "plan" and not err:
            cur["etapes"] = t["etapes"]
        step = cur["etapes"][index]
        step.update(moteur=e["moteur"], duree=round(step.get("duree", 0) + time.time() - t0, 1))
        message = ""
        if not err:
            step.update(etat="faite", note=note)
            _journal(cur, f"{step['titre']} : {note}")
        else:
            step["essais"] += 1
            step["note"] = err[:300]
            e["note"] = err[:300]
            _journal(cur, f"{step['titre']} : échec ({err[:160]})")
            if step["essais"] >= int(options()["essais"]):
                if step["genre"] == "plan":
                    cur["plan"] = _plan_secours(cur)
                    _ajouter_etapes(cur)
                    cur["etapes"][0].update(etat="faite", note="plan de secours (le moteur n'a pas su le faire)")
                elif step["genre"] in FACULTATIVES:
                    step["etat"] = "passee"             # la section sera écrite sans notes (sans sources citées)
                elif step["genre"] == "pdf" and "html" in cur["livrables"]:
                    step["etat"] = "passee"
                    step["note"] = f"PDF non fait ({err[:120]}) : page HTML seulement"
                else:
                    step["etat"] = "echouee"
                    cur.update(etat="bloque", motif=f"{step['titre']} : {err[:200]}")
                    message = (f"Ta tâche « {cur['sujet']} » est bloquée à l'étape « {step['titre'].lower()} » : "
                               f"{err[:160]}. Dis-moi de la reprendre ou de l'annuler.")
            else:
                step["etat"] = "a_faire"
        cur["maj"] = time.time()
        save(data)
    if message:
        _prevenir(core, message)
    return f"{e['titre']} : {'échec — ' + err if err else note}"


def _terminer(core, t: dict) -> str:
    res = t.get("resultat") or {}
    what = "le PDF et la page interactive" if res.get("pdf") and res.get("html") else (
        "le PDF" if res.get("pdf") else "la page")
    mins = int((t["fin"] - t["cree"]) // 60)
    _montrer_livraison(t)
    _prevenir(core, f"Ton dossier sur {t['sujet']} est prêt : {what}"
                    + (f", {t['pages_pdf']} pages" if t.get("pages_pdf") else "") + f", en {mins} min.")
    if core is not None:                    # le cerveau l'apprend à la demande suivante
        try:
            core.aside = (list(core.aside) + [f"tâche longue « {t['sujet']} » terminée → " +
                                              ", ".join(f"{k} : {v}" for k, v in res.items())])[-8:]
        except Exception:
            pass
    return f"{t['sujet']} : terminée"


def _prevenir(core, message: str) -> None:
    try:
        if core is not None:
            core.notify(message)
        else:
            from .tools.registry import runtime
            runtime.notify(message)
    except Exception as e:
        print(f"[orchestre] notification : {type(e).__name__}: {e}")


def reprise() -> list[str]:
    """Au lancement de Jarvis : une étape coupée par l'arrêt est remise à faire. Renvoie ce qu'il faut annoncer."""
    out = []
    with _lock:
        data = load()
        changed = False
        for t in data["taches"]:
            for e in t["etapes"]:
                if e["etat"] == "en_cours":
                    e["etat"], changed = "a_faire", True
            if t["etat"] == "en_cours":
                done, total, _ = avancement(t)
                out.append(f"Je reprends ta tâche « {t['sujet']} » à l'étape {done + 1} sur {total}.")
        if changed:
            save(data)
    return out


def executer(core=None, limite: int = 500) -> int:
    """Mène les tâches en cours jusqu'au bout (essais, et le fil de fond). Renvoie le nombre d'étapes faites."""
    n = 0
    while n < limite and faire_une_etape(core):
        n += 1
    return n


def _boucle(core) -> None:
    try:
        for line in reprise():
            _prevenir(core, line)
    except Exception as e:
        print(f"[orchestre] reprise : {type(e).__name__}: {e}")
    while True:
        try:
            while _occupe(core):
                time.sleep(2)
            if not options()["actif"] or not faire_une_etape(core):
                _reveil.wait(30)
                _reveil.clear()
        except Exception as e:
            print(f"[orchestre] {type(e).__name__}: {e}")
            time.sleep(10)


def _assurer_fil(core) -> None:
    if core is not None:
        _fil["core"] = core
    th = _fil["thread"]
    if th is not None and th.is_alive():
        return
    if os.environ.get("JARVIS_ORCHESTRE_SANS_FIL"):     # essais : on avance à la main
        return
    _fil["thread"] = threading.Thread(target=_boucle, args=(_fil["core"],), daemon=True, name="orchestre")
    _fil["thread"].start()


def start(core) -> None:
    """Au démarrage de Jarvis : reprend les tâches coupées et attend les nouvelles."""
    _assurer_fil(core)
