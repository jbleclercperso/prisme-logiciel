"""Carte du PC tolérante aux fautes (0.40) : dossiers connus, applications, fichiers récents, retrouvés malgré la
transcription (« ouvre le dossier documant » → Documents, « lance snap built » → NapBuild, « ouvre confit » → Comfy).

- Construction en fond, peu coûteuse (≈ 1 à 3 s, sans parcours de disque entier) : dossiers personnels et leurs
  sous-dossiers, dossiers de ComfyUI, projets, applications du menu Démarrer et du Bureau, fichiers et dossiers
  récents de Windows, derniers fichiers de l'index. Gardée dans data/carte_pc_cache.json (servie tout de suite au
  lancement suivant), rafraîchie toutes les 30 minutes sans jamais bloquer une demande.
- Recherche floue : normalisation (accents, casse, pluriels, articles), phonétique française maison, distance
  d'édition et trigrammes, bonus d'usage (ce que JB ouvre souvent), alias appris (« mon dossier Comfy »).
- Décision : un candidat clair → on agit ; plusieurs proches → encadré de choix et « lequel ? ».
Usage et alias : data/carte_pc.json."""
from __future__ import annotations

import difflib
import json
import math
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

from . import config as _config

RAFRAICHIR = 30 * 60
AGIR = 0.86            # score à partir duquel un candidat seul est pris
PROCHE = 0.80          # en dessous : rien (le cerveau s'en charge)
ECART = 0.05           # deux candidats à moins de cet écart : on demande lequel
FICHIER_SEUL = 0.93    # un fichier n'est pris sans le mot « fichier » que s'il ressemble vraiment
MAX_RECENTS = 200

CHEMIN_CACHE: Path | None = None        # remplacés dans les tests
CHEMIN_USAGE: Path | None = None

_etat: dict = {"entrees": None, "t": 0.0, "busy": False, "duree": 0.0, "variantes": None}
_lock = threading.Lock()

# --------------------------------------------------------------------------- texte
ARTICLES = {"le", "la", "les", "l", "un", "une", "des", "du", "de", "d", "mon", "ma", "mes", "ton", "ta", "tes",
            "son", "sa", "ses", "notre", "nos", "votre", "vos", "ce", "cet", "cette", "ces", "au", "aux", "on"}
GENERIQUES = {"dossier": "dossier", "dossiers": "dossier", "repertoire": "dossier", "repertoires": "dossier",
              "fichier": "fichier", "fichiers": "fichier", "document": "fichier",
              "application": "app", "applications": "app", "appli": "app", "app": "app", "logiciel": "app",
              "logiciels": "app", "programme": "app", "programmes": "app"}


def fold(text: str) -> str:
    s = str(text or "").replace("œ", "oe").replace("æ", "ae").replace("’", "'")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def _singulier(w: str) -> str:
    if len(w) > 3 and w[-1] in "sx" and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def normaliser(text: str, garder_generique: bool = False) -> str:
    """« Mes Vidéos » → « video » ; « le dossier des Téléchargements » → « telechargement »."""
    words = re.sub(r"[^a-z0-9]+", " ", fold(text)).split()
    while len(words) > 1 and (words[0] in ARTICLES or (not garder_generique and words[0] in GENERIQUES)):
        words = words[1:]
    return " ".join(_singulier(w) for w in words)


def genre_demande(text: str) -> str:
    """Le genre que la phrase précise (« le dossier X » → dossier), sinon ''."""
    for w in re.sub(r"[^a-z0-9]+", " ", fold(text)).split()[:3]:
        if w in GENERIQUES:
            return GENERIQUES[w]
    return ""


_PHON = [
    (r"x", "ks"), (r"sch|sh|ch", "X"), (r"ph", "f"), (r"th", "t"), (r"gn", "n"), (r"qu|q|ck", "k"),
    (r"eaux?$", "o"), (r"aux?$", "o"), (r"eau|au", "o"), (r"oeu|eu", "e"), (r"ou", "u"), (r"oi", "oa"),
    (r"(?:ain|ein|aim|in|im|un|um|yn|ym)(?=[^aeiouy]|$)", "I"),
    (r"(?:an|am|en|em)(?=[^aeiouy]|$)", "A"), (r"(?:on|om)(?=[^aeiouy]|$)", "O"),
    (r"ai|ei|ay|ey", "e"), (r"(?:er|ez|et)$", "e"), (r"y", "i"),
    (r"gu(?=[ei])", "G"), (r"c(?=[ei])", "s"), (r"c", "k"), (r"g(?=[ei])", "j"), (r"G", "g"),
    (r"w", "v"), (r"z", "s"), (r"h", ""), (r"X", "x"),
]
_PHON_RE = [(re.compile(a), b) for a, b in _PHON]


def phonetique_mot(mot: str) -> str:
    s = re.sub(r"[^a-z]", "", fold(mot))
    if len(s) <= 1:
        return s
    for rx, rep in _PHON_RE:
        s = rx.sub(rep, s)
    s = re.sub(r"(.)\1+", r"\1", s)
    if len(s) > 2 and s.endswith("e"):
        s = s[:-1]
    while len(s) > 2 and s[-1] in "tdsx":
        s = s[:-1]
    return s


def phonetique(text: str) -> str:
    """Clé phonétique française (maison) : « documant » et « Documents » → « dokumA »."""
    return " ".join(p for p in (phonetique_mot(w) for w in normaliser(text).split()) if p)


def trigrammes(s: str) -> set[str]:
    s = f"  {s} "
    return {s[i:i + 3] for i in range(len(s) - 2)}


def dice(a: set, b: set) -> float:
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def variante(nom: str) -> tuple:
    n = normaliser(nom)
    p = phonetique(nom)
    sq = n.replace(" ", "")
    return (n, p, sq, p.replace(" ", ""), trigrammes(sq), n.split(), p.split())


# --------------------------------------------------------------------------- construction
def _cache_path() -> Path:
    return CHEMIN_CACHE or _config.DATA / "carte_pc_cache.json"


def _usage_path() -> Path:
    return CHEMIN_USAGE or _config.DATA / "carte_pc.json"


def _entree(nom: str, genre: str, chemin: str, source: str, alias=(), cible: str = "") -> dict:
    return {"nom": nom, "genre": genre, "chemin": chemin, "source": source, "alias": list(alias), "cible": cible}


def dossiers_connus() -> list[dict]:
    from .tools.files import _known_folders
    k = _known_folders()
    out = [_entree("Bureau", "dossier", str(k["bureau"]), "connu", ["desktop"]),
           _entree("Documents", "dossier", str(k["documents"]), "connu", ["mes documents"]),
           _entree("Téléchargements", "dossier", str(k["telechargements"]), "connu", ["downloads", "telechargement"]),
           _entree("Images", "dossier", str(k["images"]), "connu", ["pictures", "photos", "mes photos"]),
           _entree("Vidéos", "dossier", str(k["videos"]), "connu", ["videos", "mes videos"]),
           _entree("Musique", "dossier", str(k["musique"]), "connu", ["music", "ma musique"]),
           _entree("Dossier personnel", "dossier", str(Path.home()), "connu", ["maison", "dossier utilisateur", "home"])]
    return [e for e in out if Path(e["chemin"]).is_dir()]


def dossiers_comfy() -> list[dict]:
    """ComfyUI Desktop : installation, modèles, entrées, sorties, nœuds ajoutés ; et le Studio de Jarvis."""
    out = []
    app = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Comfy Desktop"
    try:
        s = json.loads((app / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    try:
        installs = json.loads((app / "installations.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        installs = []
    for i in installs if isinstance(installs, list) else []:
        root = Path(str(i.get("installPath") or "")) / "ComfyUI"
        if str(i.get("installPath") or "") and root.is_dir():
            out.append(_entree("ComfyUI", "dossier", str(root), "comfy"))
            if (root / "custom_nodes").is_dir():
                out.append(_entree("Nœuds de ComfyUI", "dossier", str(root / "custom_nodes"), "comfy",
                                   ["custom nodes", "noeuds comfy", "custom nodes comfy"]))
            break
    for key, nom, alias in (("inputDir", "Entrées de ComfyUI", ["input comfy", "entrees comfy", "input"]),
                            ("outputDir", "Sorties de ComfyUI", ["output comfy", "sorties comfy", "output",
                                                                 "images comfy", "resultats comfy"])):
        if s.get(key) and Path(s[key]).is_dir():
            out.append(_entree(nom, "dossier", str(s[key]), "comfy", alias))
    for d in s.get("modelsDirs") or []:
        if Path(d).is_dir():
            out.append(_entree("Modèles de ComfyUI", "dossier", str(d), "comfy", ["modeles comfy", "models comfy",
                                                                               "modeles comfyui"]))
            for sub, nom in (("loras", "LoRA de ComfyUI"), ("checkpoints", "Checkpoints de ComfyUI"),
                             ("diffusion_models", "Modèles de diffusion")):
                if (Path(d) / sub).is_dir():
                    out.append(_entree(nom, "dossier", str(Path(d) / sub), "comfy", [sub.replace("_", " ")]))
            break
    studio = Path.home() / "ComfyStudio"
    if studio.is_dir():
        out.append(_entree("ComfyStudio", "dossier", str(studio), "comfy", ["dossier du studio"]))
    return out


def dossiers_projets() -> list[dict]:
    out = []
    try:
        from . import projets
        for p in projets.listing():
            if p.get("present"):
                out.append(_entree(f"Projet {p['nom']}", "dossier", p["dossier"], "projet", [p["nom"]]))
    except Exception:
        pass
    return out


SAUTER = {"appdata", "application data", "cookies", "local settings", "menu demarrer", "mes documents", "modeles",
          "voisinage d'impression", "voisinage reseau", "sendto", "recent", "searches", "links", "contacts",
          "favorites", "node_modules", "__pycache__", "desktop.ini", "ma musique", "mes images", "mes videos",
          "start menu", "templates", "printhood", "nethood", "my music", "my pictures", "my videos", ".git", "venv"}


def _sous_dossiers(racine: Path, profondeur: int = 1, limite: int = 400) -> list[Path]:
    out, pile = [], [(racine, 0)]
    while pile and len(out) < limite:
        d, n = pile.pop(0)
        try:
            with os.scandir(d) as it:
                for e in it:
                    low = fold(e.name)
                    if low[:1] in ".$~_" or low in SAUTER:
                        continue
                    try:
                        if not e.is_dir(follow_symlinks=False) or e.is_symlink() or os.path.isjunction(e.path):
                            continue
                    except OSError:
                        continue
                    out.append(Path(e.path))
                    if n + 1 < profondeur:
                        pile.append((Path(e.path), n + 1))
        except OSError:
            pass
    return out


def sous_dossiers_personnels(connus: list[dict]) -> list[dict]:
    out = []
    home = Path.home()
    racines = [(home, 1)] + [(Path(e["chemin"]), 2 if e["nom"] in ("Documents", "Bureau") else 1)
                             for e in connus if e["nom"] != "Dossier personnel"]
    for extra in (home / "Projets", home / "OneDrive"):
        if extra.is_dir():
            racines.append((extra, 1))
    lecteur = (home.drive or "C:").upper()                      # 22/12 : les autres disques (D:, E:…), sur deux niveaux
    for lettre in "CDEFGHIJ":
        racine = Path(f"{lettre}:\\")
        try:
            if racine.is_dir():
                if f"{lettre}:" != lecteur:
                    out.append(_entree(f"Disque {lettre}", "dossier", str(racine), "perso", [f"disque {lettre}", f"lecteur {lettre}"]))
                racines.append((racine, 1 if f"{lettre}:" == lecteur else 2))
        except OSError:
            pass
    pris = {fold(x) for e in connus for x in [e["nom"], *e["alias"]]}
    for racine, prof in racines:
        for p in _sous_dossiers(racine, prof):
            ailleurs = (p.drive or "").upper() != lecteur and fold(p.name) in pris
            # « Téléchargements » reste celui du compte ; son homonyme d'un autre disque se dit « … du disque D »
            out.append(_entree(f"{p.name} du disque {p.drive[:1].upper()}" if ailleurs else p.name, "dossier", str(p), "perso"))
    return out


def applications() -> list[dict]:
    from .tools import system
    try:
        cat = system.app_catalog(wait=True)
    except Exception:
        cat = {}
    bruit = re.compile(r"\b(?:desinstaller|uninstall|documentation|release notes|faq|website|aide|manuel|readme|"
                       r"user documentation|revision history|example scripts)\b")
    out = []
    for key, (label, kind, target) in cat.items():
        if bruit.search(fold(label)):
            continue
        out.append(_entree(label, "app", target, "app", cible=label))
    return out


def _cible_lnk(path: Path, shell) -> str:
    try:
        return str(shell.CreateShortcut(str(path)).TargetPath or "")
    except Exception:
        return ""


def recents() -> list[dict]:
    """Fichiers et dossiers ouverts récemment (raccourcis de Windows « Récent »)."""
    folder = Path(os.environ.get("APPDATA") or "") / "Microsoft" / "Windows" / "Recent"
    if os.name != "nt" or not folder.is_dir():
        return []
    try:
        lnks = sorted(folder.glob("*.lnk"), key=lambda p: p.stat().st_mtime, reverse=True)[:MAX_RECENTS]
    except OSError:
        return []
    out = []
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        shell = win32com.client.Dispatch("WScript.Shell")
    except Exception:
        return []
    try:
        for lnk in lnks:
            target = _cible_lnk(lnk, shell)
            if not target or not os.path.exists(target):
                continue
            p = Path(target)
            if p.is_dir():
                out.append(_entree(p.name or target, "dossier", target, "recent"))
            else:
                out.append(_entree(p.stem, "fichier", target, "recent", [p.name]))
    finally:
        shell = None                                # libéré avant CoUninitialize
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass
    return out


def fichiers_index(limite: int = 300) -> list[dict]:
    """Les derniers fichiers modifiés que l'index du PC connaît (Documents, Bureau, Téléchargements)."""
    import contextlib
    import sqlite3
    db = _config.DATA / "index.db"
    if not db.exists():
        return []
    try:
        with contextlib.closing(sqlite3.connect(str(db), timeout=3)) as c:
            rows = c.execute("SELECT ref FROM docs WHERE genre = 'fichier' ORDER BY mtime DESC LIMIT ?",
                             (limite,)).fetchall()
    except sqlite3.Error:
        return []
    return [_entree(Path(r).stem, "fichier", r, "index", [Path(r).name]) for (r,) in rows if r]


def construire() -> list[dict]:
    """La carte complète (dédoublonnée : un chemin n'apparaît qu'une fois, sa source la plus parlante gardée)."""
    connus = dossiers_connus()
    parts = [connus, dossiers_comfy(), dossiers_projets()]
    for f in (sous_dossiers_personnels, ):
        parts.append(f(connus))
    for f in (applications, recents, fichiers_index):
        try:
            parts.append(f())
        except Exception as e:
            print(f"[carte] {f.__name__} : {type(e).__name__}: {e}")
    seen: dict[str, dict] = {}
    for part in parts:
        for e in part:
            k = (e["genre"] == "app" and "app:" + fold(e["nom"])) or os.path.normcase(e["chemin"])
            if k in seen:
                old = seen[k]
                old["alias"] = list(dict.fromkeys(old["alias"] + e["alias"] + ([e["nom"]] if e["nom"] != old["nom"] else [])))
                continue
            seen[k] = e
    return list(seen.values())


def _charger_cache() -> list[dict] | None:
    try:
        data = json.loads(_cache_path().read_text(encoding="utf-8"))
        return data.get("entrees") if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _installer(entrees: list[dict]) -> None:
    variantes = []
    for i, e in enumerate(entrees):
        for nom in [e["nom"]] + list(e.get("alias") or []):
            v = variante(nom)
            if v[2]:
                variantes.append((i, v))
    with _lock:
        _etat["entrees"], _etat["variantes"] = entrees, variantes


def actualiser() -> dict:
    """Reconstruit la carte (appelé en fond). Renvoie {nombre, duree}."""
    t0 = time.time()
    entrees = construire()
    _installer(entrees)
    _etat["t"], _etat["duree"] = time.time(), time.time() - t0
    try:
        _cache_path().parent.mkdir(parents=True, exist_ok=True)
        _cache_path().write_text(json.dumps({"quand": _etat["t"], "duree": _etat["duree"], "entrees": entrees},
                                            ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return {"nombre": len(entrees), "duree": _etat["duree"]}


def _fond() -> None:
    if _etat["busy"]:
        return
    _etat["busy"] = True

    def run() -> None:
        try:
            actualiser()
        except Exception as e:
            print(f"[carte] actualisation : {type(e).__name__}: {e}")
        finally:
            _etat["busy"] = False
    threading.Thread(target=run, daemon=True, name="carte-pc").start()


def carte(wait: bool = False) -> list[dict]:
    """La carte en mémoire ; jamais d'attente avec wait=False (la dernière carte enregistrée, puis la neuve)."""
    if _etat["entrees"] is None:
        cached = _charger_cache()
        if cached is not None:
            _installer(cached)
            try:
                _etat["t"] = float(json.loads(_cache_path().read_text(encoding="utf-8")).get("quand") or 0)
            except (OSError, ValueError):
                _etat["t"] = 0.0
        elif wait:
            actualiser()
    if time.time() - _etat["t"] > RAFRAICHIR:
        _fond()
    return _etat["entrees"] or []


def demarrer(delai: float = 20.0) -> None:
    """Au lancement : la carte (re)construite en fond peu après, puis toutes les 30 minutes."""
    def loop() -> None:
        time.sleep(delai)
        while True:
            try:
                actualiser()
            except Exception as e:
                print(f"[carte] {type(e).__name__}: {e}")
            time.sleep(RAFRAICHIR)
    threading.Thread(target=loop, daemon=True, name="carte-pc-boucle").start()


# --------------------------------------------------------------------------- usage et alias
def _usage() -> dict:
    try:
        d = json.loads(_usage_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _sauver_usage(d: dict) -> None:
    try:
        _usage_path().parent.mkdir(parents=True, exist_ok=True)
        _usage_path().write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def noter_usage(chemin: str) -> None:
    d = _usage()
    u = d.setdefault("usage", {})
    n, _ = u.get(chemin, [0, 0])
    u[chemin] = [n + 1, time.time()]
    _sauver_usage(d)


def plus_recent(chemin: str) -> str:
    """Le nom le plus récent parmi les voisins de même nom, à l'année ou au numéro près (« Compta 2027 » à côté de
    « Compta 2026 »), ou « » si le nom ne porte aucun chiffre (0.45)."""
    parts = [x for x in re.split(r"[\\/]+", str(chemin)) if x]
    if not parts or not re.search(r"\d", re.sub(r"\.\w{1,5}$", "", parts[-1])):
        return ""
    moule = lambda n: re.sub(r"\d+", "#", fold(n))                                  # noqa: E731
    voulu = moule(parts[-1])
    try:
        noms = [e.name for e in os.scandir(os.path.dirname(chemin)) if moule(e.name) == voulu]
    except OSError:
        return ""
    return max(noms, key=lambda n: [int(x) for x in re.findall(r"\d+", n)][:6], default="")


def apprendre_alias(nom: str, chemin: str, genre: str = "", suivre: bool = True) -> str:
    """« mon dossier Comfy » → ce chemin, retenu pour la suite. Renvoie le nom normalisé retenu. suivre : à revoir si un
    voisin plus récent apparaît (0.45)."""
    k = normaliser(nom)
    if not k:
        return ""
    d = _usage()
    d.setdefault("alias", {})[k] = {"chemin": chemin, "genre": genre}
    if suivre and genre != "app" and (v := plus_recent(chemin)):       # « la compta » : à revoir quand le dossier 2027 arrivera
        d["alias"][k]["voisin"] = v
    _sauver_usage(d)
    return k


def oublier_alias(nom: str) -> bool:
    d = _usage()
    found = d.get("alias", {}).pop(normaliser(nom), None) is not None
    _sauver_usage(d)
    return found


# --------------------------------------------------------------------------- recherche
def _score(q: tuple, v: tuple, m: difflib.SequenceMatcher) -> float:
    qn, qp, qsq, qpsq, qtri, qw, qpw = q
    n, p, sq, psq, tri, w, pw = v
    if qsq == sq:
        return 1.0
    if qpsq and qpsq == psq and len(qpsq) >= 3:
        return 0.96
    m.set_seq1(sq)
    s = m.ratio() if m.real_quick_ratio() >= 0.55 and m.quick_ratio() >= 0.55 else 0.0
    if qpsq and psq:
        mp = difflib.SequenceMatcher(None, psq, qpsq)
        if mp.real_quick_ratio() >= 0.55:
            s = max(s, 0.97 * mp.ratio())
    s = max(s, (s + dice(qtri, tri)) / 2) if s else 0.0
    k = len(qw)
    if len(qsq) >= 4 and len(w) > k and (w[:k] == qw or (qpw and pw[:k] == qpw)):
        s = max(s, 0.84 + 0.14 * len(qsq) / max(len(sq), 1))    # « comfy » → « Comfy Desktop »
    elif k == 1 and len(qsq) >= 4 and w and len(w[0]) > len(qsq) and w[0].startswith(qsq):
        s = max(s, 0.80 + 0.2 * len(qsq) / max(len(sq), 1))     # « comfy » → « ComfyUI »
    elif k == 1 and len(qpsq) >= 3 and pw and len(pw[0]) > len(qpsq) and pw[0].startswith(qpsq):
        s = max(s, 0.80 + 0.2 * len(qpsq) / max(len(psq), 1))   # même chose, au son
    elif len(qsq) >= 4 and len(w) > k and any(w[j:j + k] == qw for j in range(1, len(w) - k + 1)):
        s = max(s, 0.83 + 0.12 * len(qsq) / max(len(sq), 1))    # « chrome » → « Google Chrome »
    if sq[:1] != qsq[:1] and psq[:1] != qpsq[:1] and not (len(sq) >= 4 and (sq in qsq or qsq in sq)):
        s -= 0.06                                               # pas même la première lettre ni le premier son
    return s


def _alias_proche(q: tuple, alias: dict) -> dict | None:
    """Le surnom appris, malgré la transcription (« la comta » → « la compta ») : même son, ou à une lettre près (0.45)."""
    if len(q[2]) < 5 or not alias:
        return None
    m = difflib.SequenceMatcher(None, "", q[2])
    notes = sorted(((_score(q, variante(k), m), k) for k in alias if abs(len(k.replace(" ", "")) - len(q[2])) <= 2), reverse=True)[:2]
    if not notes or notes[0][0] < 0.9 or len(notes) > 1 and notes[0][0] - notes[1][0] < 0.05 or re.findall(r"\d+", q[0]) != re.findall(r"\d+", notes[0][1]):
        return None
    return alias[notes[0][1]]


def chercher(texte: str, genre: str = "", limite: int = 5, entrees: list[dict] | None = None,
             prefere: str = "") -> list[tuple[float, dict]]:
    """Les entrées les plus ressemblantes : [(score, entrée)], meilleures d'abord (un chemin une seule fois).
    genre : demandé par la phrase (les autres reculent) ; prefere : léger avantage (« lance X » → application)."""
    if entrees is not None:
        _installer(entrees)
    else:
        carte()
    with _lock:
        ents, variantes = _etat["entrees"] or [], _etat["variantes"] or []
    q = variante(texte)
    if not q[2]:
        return []
    usage = _usage()
    best: dict[int, float] = {}
    alias = usage.get("alias", {}).get(q[0]) or _alias_proche(q, usage.get("alias", {}))
    if alias and alias.get("voisin") and plus_recent(alias["chemin"]) != alias["voisin"]:
        alias = None                                        # un plus récent est arrivé depuis : on ne se fie plus au surnom
    m = difflib.SequenceMatcher(None, "", q[2])
    for i, v in variantes:
        s = _score(q, v, m)
        if s > best.get(i, -1):
            best[i] = s
    out = []
    counts = usage.get("usage", {})
    for i, s in best.items():
        if s < PROCHE - 0.1:
            continue
        e = ents[i]
        n = (counts.get(e["chemin"]) or [0])[0]
        s += min(0.04, 0.012 * math.log2(1 + n))
        if genre:
            s += 0.03 if e["genre"] == genre else -0.08
        elif prefere and e["genre"] == prefere:
            s += 0.08
        if e["genre"] == "fichier" and genre != "fichier":
            s -= 0.13                                           # un fichier, seulement s'il n'y a rien de mieux
        out.append((round(s, 4), e))
    known = next((e for e in ents if alias and e["chemin"] == alias.get("chemin")), None)
    if alias and (known or os.path.exists(alias.get("chemin", ""))):
        e = known or _entree(texte, alias.get("genre") or ("dossier" if os.path.isdir(alias["chemin"]) else "fichier"),
                             alias["chemin"], "alias")
        out = [(1.05, e)] + [x for x in out if x[1]["chemin"] != alias["chemin"]]
    out.sort(key=lambda x: -x[0])
    seen, uniq = set(), []
    for s, e in out:
        k = os.path.normcase(e["chemin"]) if e["genre"] != "app" else "app:" + fold(e["nom"])
        if k not in seen:
            seen.add(k)
            uniq.append((s, e))
    return uniq[:limite]


def resoudre(texte: str, genre: str = "", entrees: list[dict] | None = None, prefere: str = "") -> dict:
    """{"etat": "un" | "plusieurs" | "aucun", "items": [entrées], "scores": [...]}."""
    hits = chercher(texte, genre, 5, entrees, prefere)
    if not hits or hits[0][0] < PROCHE:
        return {"etat": "aucun", "items": [], "scores": [s for s, _ in hits]}
    top = hits[0][0]
    proches = [(s, e) for s, e in hits if s >= PROCHE and top - s <= ECART]
    if len(proches) == 1 and top >= AGIR:
        return {"etat": "un", "items": [hits[0][1]], "scores": [top]}
    if len(proches) == 1:
        return {"etat": "aucun", "items": [], "scores": [top]}       # un seul, mais pas assez sûr
    return {"etat": "plusieurs", "items": [e for _, e in proches[:4]], "scores": [s for s, _ in proches[:4]]}


# --------------------------------------------------------------------------- choix en attente
choix: dict = {"items": [], "t": 0.0, "texte": "", "action": "ouvrir"}
CHOIX_S = 90


def proposer(items: list[dict], texte: str, action: str = "ouvrir") -> str:
    """Retient les candidats et les montre dans l'encadré. Renvoie la question à dire."""
    choix.update(items=list(items), t=time.time(), texte=texte, action=action)
    try:
        from . import artefacts
        artefacts.montrer("choix", "Lequel ?", {"items": [{**e, "num": i + 1} for i, e in enumerate(items)],
                                                "demande": texte}, sous_titre=f"« {texte} »", ident="carte-choix")
    except Exception as e:
        print(f"[carte] encadré de choix : {e}")
    return question(items)


def question(items: list[dict]) -> str:
    noms = [e["nom"] + (" (application)" if e["genre"] == "app" and any(x["nom"] == e["nom"] and x is not e for x in items)
                        else "") for e in items]
    dits = ", ".join(noms[:-1]) + " ou " + noms[-1]
    return f"J'en vois plusieurs : {dits}. Lequel ?"


def choix_actif() -> list[dict]:
    if choix["items"] and time.time() - choix["t"] < CHOIX_S:
        return choix["items"]
    return []


ORDINAUX = {"premier": 1, "premiere": 1, "un": 1, "1": 1, "deuxieme": 2, "second": 2, "seconde": 2, "deux": 2, "2": 2,
            "troisieme": 3, "trois": 3, "3": 3, "quatrieme": 4, "quatre": 4, "4": 4}


def choisir(texte: str) -> dict | None:
    """Réponse à « lequel ? » : « le deuxième », « numéro 2 », « le dernier », ou le nom (même écorché)."""
    items = choix_actif()
    if not items:
        return None
    f = " ".join(re.sub(r"[^a-z0-9' ]+", " ", fold(texte)).split())
    f = re.sub(r"^(?:(?:euh|ben|bah|alors|ok|oui)\s+)*", "", f)
    m = re.fullmatch(r"(?:(?:c'est |ouvre |prends |lance )?(?:le |la |l')?(?:numero |n )?)?(\w+)(?: (?:la|celui la|celle la))?"
                     r"(?: s'il te plait| stp| merci)?", f)
    if m:
        w = m.group(1)
        if w in ("dernier", "derniere"):
            return items[-1]
        n = ORDINAUX.get(w)
        if n and n <= len(items):
            return items[n - 1]
    nom = re.sub(r"^(?:c'est |ouvre |prends |lance )?(?:celui |celle )?(?:de |du |des |le |la |les |l')?", "", f)
    q = variante(nom)                                       # le nom se compare aux seuls candidats
    if not q[2]:
        return None
    m2 = difflib.SequenceMatcher(None, "", q[2])
    scored = sorted(((max(_score(q, variante(n), m2) for n in [e["nom"]] + list(e.get("alias") or [])), e)
                     for e in items), key=lambda x: -x[0])
    if scored and scored[0][0] >= 0.8 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.05):
        return scored[0][1]
    return None


def vider_choix() -> None:
    choix.update(items=[], t=0.0)


def ouvrir_choix(donnees: dict) -> str:
    """Clic de JB sur un candidat de l'encadré (action « ouvrir_choix », chemin pris parmi les candidats seulement)."""
    chemin = str((donnees or {}).get("chemin") or "")
    e = next((x for x in choix["items"] if x["chemin"] == chemin), None)
    if e is None:
        return "ERREUR : ce n'est pas un des choix proposés."
    from . import tools
    tool, args = commande(e)
    r = tools.execute(tool, args)
    text = r.get("text", "") if isinstance(r, dict) else str(r)
    if not text.startswith("ERREUR"):
        noter_usage(e["chemin"])
        if choix["texte"]:
            apprendre_alias(choix["texte"], e["chemin"], e["genre"])
        vider_choix()
    return text


def commande(e: dict, action: str = "ouvrir") -> tuple[str, dict]:
    """L'outil qui ouvre (ou ferme) cette entrée."""
    if action == "fermer":
        if e["genre"] == "app":
            return "fermer_application", {"nom": _processus(e)}
        return "fenetres", {"action": "fermer", "titre": Path(e["chemin"]).name if e["source"] != "connu" else e["nom"]}
    if e["genre"] == "app":
        return "ouvrir_application", {"nom": e.get("cible") or e["nom"]}
    return "ouvrir_fichier", {"chemin": e["chemin"]}


def _processus(e: dict) -> str:
    """Nom du programme à fermer : l'exécutable visé par le raccourci si on le connaît, sinon le nom."""
    target = e["chemin"]
    if target.lower().endswith(".lnk") and os.name == "nt":
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            t = _cible_lnk(Path(target), win32com.client.Dispatch("WScript.Shell"))
            if t.lower().endswith(".exe"):
                return Path(t).stem
        except Exception:
            pass
    if target.lower().endswith(".exe"):
        return Path(target).stem
    return e["nom"]


try:                                    # l'encadré peut ouvrir un candidat au clic
    from . import artefacts as _artefacts
    _artefacts.actions["ouvrir_choix"] = ouvrir_choix
except Exception:                       # pragma: no cover
    pass


def stats() -> dict:
    ents = _etat["entrees"] or []
    par = {}
    for e in ents:
        par[e["genre"]] = par.get(e["genre"], 0) + 1
    try:
        octets = _cache_path().stat().st_size
    except OSError:
        octets = 0
    return {"nombre": len(ents), "par_genre": par, "duree": _etat["duree"], "quand": _etat["t"], "octets": octets,
            "alias": len(_usage().get("alias", {}))}
