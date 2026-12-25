"""Ollama, le moteur local : service joignable, modèles présents, un seul gros modèle chargé à la fois.

Rien ici n'appelle un service en ligne : tout passe par l'adresse locale d'Ollama (cerveau.ollama_url)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import config as _config


def base(config: dict) -> str:
    url = str(config["cerveau"].get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")
    return url.replace("://localhost", "://127.0.0.1")     # « localhost » coûte 2 s par appel sous Windows (IPv6 d'abord)


def _get(url: str, timeout: float = 3.0) -> dict:
    import requests
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    return r.json()


def version(config: dict) -> str | None:
    """Version du service Ollama, ou None s'il ne répond pas."""
    try:
        return str(_get(base(config) + "/api/version").get("version") or "?")
    except Exception:
        return None


INDEX = ("embed", "bge-", "bge:", "minilm", "e5-", "mxbai", "granite-embedding", "snowflake-arctic")


def est_index(nom: str) -> bool:
    """Modèle de recherche (vecteurs), incapable de converser : jamais choisi comme cerveau (0.40 : bge-m3)."""
    n = str(nom).lower().rsplit("/", 1)[-1]
    return any(k in n for k in INDEX) or n.startswith("bge")


def nuage(nom: str) -> bool:
    """Modèle « cloud » d'Ollama (gemma4:cloud, gemma4:31b-cloud) : il tourne chez Ollama, pas ici. Jamais pris."""
    tag = str(nom).lower().rsplit("/", 1)[-1].partition(":")[2]
    return tag == "cloud" or tag.endswith("-cloud")


def conversation(nom: str) -> bool:
    """Un modèle qui peut servir de cerveau à Jarvis : ni index, ni en ligne."""
    return bool(nom) and not est_index(nom) and not nuage(nom)


def variante(nom: str) -> bool:
    """Copie à grande fenêtre faite pour Hermes (« …-64k ») : même modèle, mais plus lourd sur la carte."""
    return bool(re.search(r"-\d+k$", str(nom).lower()))


_models_cache: dict = {"t": 0.0, "noms": []}


def models(config: dict) -> list[str]:
    """Noms des modèles de conversation installés (vide si le service ne répond pas ; sans les modèles d'index).
    19/12 au soir : Ollama chargé mettait 3,4 s à répondre, plus que l'ancien délai de 3 s ; la liste vide faisait
    refuser « passe en local » (« modèle pas téléchargé ») alors qu'il était en mémoire. Délai de 12 s, et la
    dernière liste lue (moins de 30 min) sert si Ollama tarde encore."""
    import requests
    url = base(config)
    try:
        noms = [n for n in (str(m.get("name") or m.get("model") or "")
                            for m in _get(url + "/api/tags", timeout=12.0).get("models", []))
                if conversation(n)]
        _models_cache.update(t=time.time(), noms=noms, url=url)
        return noms
    except requests.Timeout:                        # Ollama tarde (pas absent) : la dernière liste lue
        if _models_cache.get("url") == url and time.time() - _models_cache["t"] < 1800:
            return list(_models_cache["noms"])
        return [n for n in (m["nom"] for m in loaded(config)) if conversation(n)]
    except Exception:
        return []


# Ordre de préférence pour le profil généraliste (0.45), parmi les modèles DÉJÀ installés : ce qui tient en entier
# sur 16 Go à côté de la reconnaissance vocale passe devant. Mesures de tiers, en anglais ; « teste mes modèles »
# fait le vrai classement chez JB. Qwen4 est mis en dernier : il glisse du chinois dans le français.
GENERALISTES = [r"gemma-?4[^:]*:12b", r"qwen3\.[568][^:]*:9b", r"gemma-?4[^:]*:26b", r"ministral-3[^:]*:14b", r"qwen3[^:]*:14b",
                r"nemotron-3\.5[^:]*:e4b", r"gemma-?4[^:]*:(?:e4b|latest)", r"gemma-?4$", r"qwen3[^:]*:8b"]
GROS = [r"gemma-?4[^:]*:26b", r"qwen3(?:\.\d)?[^:]*:30b", r"gpt-oss", r"qwen3\.[56][^:]*:35b"]     # à experts d'abord ;
# un 27-32 milliards dense (qwen3.8:27b, 18 Go) déborde d'une carte de 16 Go : chaque mot attend la mémoire vive. Sa version
# compacte (3 bits, 13 Go au plus) y tient entière, seule sur la carte : elle passe juste après Gemma 4 26b (grand.py).
PETITS = r":(?:0\.\d|1|1\.\d|2|3|4|e2|e4)b"
AUTRES = ("coder", "code", "devstral", "ocr", "guard", "math", "qwen4", "medgemma", "translate")      # pas pour la conversation


def canon(nom: str) -> str:
    """Le nom sans son éditeur et avec la taille à sa place : « hf.co/unsloth/gemma-4-12B-it-GGUF:Q4_K_M » (pris sur
    Hugging Face) ou « gemma4-12b:latest » (copie faite maison) se lisent comme « gemma4:12b… »."""
    base_, _, tag = str(nom).strip().lower().rsplit("/", 1)[-1].partition(":")
    m = None if re.match(r"e?\d+(?:\.\d+)?b(?![a-z\d])", tag) else re.search(r"[-_](e?\d+(?:\.\d+)?b)(?![a-z\d])", base_)
    if m:
        base_, tag = base_[:m.start()] + base_[m.end():], m.group(1) + (f"-{tag}" if tag and tag != "latest" else "")
    return base_ + (f":{tag}" if tag else "")


def _rang(nom: str, ordre: list[str], mo: int = 0) -> float:
    court = canon(nom)
    if any(k in court for k in AUTRES):
        return len(ordre) + 2
    hit = next((i for i, m in enumerate(ordre) if re.match(m, court)), None)
    if hit is None and mo and (ordre is GENERALISTES or ordre is GROS):
        from .grand import GRANDS, rang
        if (r := rang(nom, mo)) is not None:            # gros dense compact : après Gemma 4 26b
            return ordre.index(GRANDS[0]) + 0.1 * r
    if hit is None and ordre is GENERALISTES and (t := re.search(r":(\d+)b", court)) and int(t.group(1)) >= 27:
        from .ressources import MOE
        if not MOE.search(court):
            return len(ordre) + 1                   # gros dense non classé : il déborde, il ne servirait jamais
    return hit if hit is not None else len(ordre) + (1 if re.search(PETITS, court) else 0)


def adopt(config: dict) -> list[str]:
    """Reprend ce qui est déjà dans Ollama : un profil dont le modèle n'est pas téléchargé prend un modèle
    installé qui lui convient, au lieu d'en réclamer un autre : le mieux noté pour ce profil (0.45 : un Gemma 4 passe
    devant un vieux 4b, même touché plus récemment), et à égalité le dernier installé. Renvoie ce qui a été repris."""
    if os.environ.get("JARVIS_OLLAMA_MODELE"):
        return []
    try:
        found = _get(base(config) + "/api/tags", timeout=2).get("models", [])
    except Exception:
        return []
    found = sorted(found, key=lambda m: str(m.get("modified_at") or ""), reverse=True)
    names = [str(m.get("name") or m.get("model") or "") for m in found]
    poids = {n: round(int(m.get("size") or 0) / (1024 * 1024)) for n, m in zip(names, found)}
    usable = [n for n in names if conversation(n) and not variante(n)]
    from .ressources import RESIDENTS
    profils = config["cerveau"]["profils"]
    taken = []

    def pick(name: str, wanted, ordre=GENERALISTES) -> None:
        p = profils.get(name)
        if not p or present(str(p.get("modele") or ""), names):
            return
        for n in sorted(usable, key=lambda n: _rang(n, ordre, poids.get(n, 0)) if ordre else 0):
            if wanted(n.lower()) or wanted(canon(n)):
                p["modele"] = n
                taken.append(f"{name} : {n}")
                return

    pick("abliterated", lambda n: "abliter" in n or "uncensored" in n)
    pick("developpement", lambda n: "coder" in n or "code" in n or "devstral" in n, [])
    from .grand import rang                             # 0.45 : sans modèle de code, le 27-30 milliards compact, meilleur codeur
    pick("developpement", lambda n: next((True for k, mo in poids.items() if canon(k) == n and rang(k, mo)), False), GROS)
    pick("gros", lambda n: bool(re.search(r"(?<![\d.])(?:2[0-9]|3[0-9])b|gpt-oss", n)) and "qwen4" not in n, GROS)
    pick("rapide", lambda n: bool(re.search(PETITS, n)), RESIDENTS)
    pick("generaliste", lambda n: True)
    if taken:
        config["cerveau"]["modeles_repris"] = taken
    return taken


def same(a: str, b: str) -> bool:
    """« qwen3 » et « qwen3:latest » désignent le même modèle."""
    def full(n: str) -> str:
        n = n.strip().lower()
        return n if ":" in n.rsplit("/", 1)[-1] else n + ":latest"
    return full(a) == full(b)


def present(model: str, names: list[str]) -> bool:
    return any(same(model, n) for n in names)


def loaded(config: dict) -> list[dict]:
    """Modèles en mémoire : nom, taille totale et part sur la carte graphique (octets)."""
    try:
        return [{"nom": str(m.get("name") or m.get("model") or ""), "taille": int(m.get("size") or 0),
                 "carte": int(m.get("size_vram") or 0), "contexte": int(m.get("context_length") or 0)}
                for m in _get(base(config) + "/api/ps").get("models", [])]
    except Exception:
        return []


def prolonger(config: dict, model: str, contexte: int, garde: str) -> bool:
    """Garde ce modèle chargé encore `garde` (demande vide : rien n'est calculé). Même fenêtre, sinon il se rechargerait."""
    import requests
    try:
        requests.post(base(config) + "/api/generate", timeout=30, json={
            "model": model, "keep_alive": garde, "options": {"num_ctx": contexte}})
        return True
    except requests.RequestException:
        return False


def unload(config: dict, model: str) -> bool:
    import requests
    try:
        requests.post(base(config) + "/api/generate", timeout=30, json={"model": model, "keep_alive": 0})
        return True
    except requests.RequestException:
        return False


def unload_others(config: dict, keep: str = "") -> list[str]:
    """Un seul gros modèle à la fois : décharge tout modèle en mémoire autre que celui qu'on garde."""
    out = []
    for m in loaded(config):
        if m["nom"] and not (keep and same(m["nom"], keep)):
            if unload(config, m["nom"]):
                out.append(m["nom"])
    return out


def program() -> str | None:
    """Le programme ollama, s'il est installé."""
    found = shutil.which("ollama")
    if found:
        return found
    if sys.platform == "win32":
        for root in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
            for sub in ("Programs/Ollama/ollama.exe", "Ollama/ollama.exe"):
                path = Path(root) / sub if root else None
                if path and path.exists():
                    return str(path)
    return None


# Réglages d'Ollama posés par l'installateur, avec l'accord de JB (variables d'environnement de son compte Windows).
# Le cache de conversation passe de 16 à 8 bits : environ moitié moins de mémoire de carte pour la fenêtre, sans
# perte sensible annoncée par Ollama ; il n'est pris en compte qu'avec l'attention « flash ». Un modèle qui ne sait
# pas faire est servi comme avant : Ollama l'ignore tout seul.
REGLAGES = {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0"}


def reglage_pose(nom: str) -> str:
    """Valeur de cette variable : celle du programme, sinon celle du compte Windows (posée après son lancement)."""
    if os.environ.get(nom):
        return os.environ[nom]
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                return str(winreg.QueryValueEx(k, nom)[0])
        except OSError:
            pass
    return ""


def poser_reglage(nom: str, valeur: str) -> bool:
    """Pose la variable pour le compte Windows (setx) et la relit. False hors de Windows ou en cas d'échec."""
    if sys.platform != "win32":
        return False
    try:
        subprocess.run(["setx", nom, valeur], capture_output=True, timeout=20, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        return False
    return reglage_pose(nom) == valeur


def start(config: dict, wait: float = 20.0) -> bool:
    """Lance le service Ollama s'il est installé mais arrêté. True s'il répond à la fin."""
    if version(config):
        return True
    exe = program()
    if not exe:
        return False
    flags = 0x08000000 if sys.platform == "win32" else 0        # sans fenêtre noire
    try:
        subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, creationflags=flags,
                         env={**{k: v for k in REGLAGES if (v := reglage_pose(k))}, **os.environ})
    except OSError:
        return False
    end = time.time() + wait
    while time.time() < end:
        if version(config):
            return True
        time.sleep(0.5)
    return False


def check(config: dict, launch: bool = True) -> dict:
    """État du moteur local pour le profil actif.
    Renvoie {ok, etat, message, version, modele, profil, installes}. etat : pret | absent | arrete | sans_modele."""
    p = _config.profile(config)
    out = {"ok": False, "etat": "", "message": "", "version": None, "modele": p["modele"], "profil": p["nom"],
           "installes": []}
    v = version(config)
    if not v and launch and config["cerveau"].get("ollama_demarrage", True) and program():
        start(config)
        v = version(config)
    out["version"] = v
    if not v:
        if program():
            out["etat"] = "arrete"
            out["message"] = (f"Ollama est installé mais ne répond pas à {base(config)}. "
                              "Lance Ollama depuis le menu Démarrer, puis relance Jarvis.")
        else:
            out["etat"] = "absent"
            out["message"] = ("Ollama, le moteur des modèles locaux, n'est pas installé sur ce PC. "
                              "Double-clique sur Installer-local.bat dans le dossier de Jarvis.")
        return out
    names = out["installes"] = models(config)
    if not present(p["modele"], names):
        out["etat"] = "sans_modele"
        others = [n for n in sorted(config["cerveau"]["profils"])
                  if present(_config.profile(config, n)["modele"], names)]
        out["message"] = (f"Le modèle du profil « {p['nom']} » ({p['modele']}) n'est pas téléchargé dans Ollama. "
                          "Lance Installer-local.bat"
                          + (f", ou dis « passe en profil {others[0]} » (lui est prêt)." if others else
                             f", ou tape : ollama pull {p['modele']}"))
        return out
    out.update(ok=True, etat="pret", message=f"Ollama {v}, profil {p['nom']} ({p['modele']}) prêt.")
    return out


def warm(config: dict) -> None:
    """Au démarrage (0.44) : le résident (petit modèle toujours prêt) d'abord, puis le modèle du profil s'il a la
    place sur la carte ; les autres modèles (ancien profil, grand modèle) sont déchargés. Fenêtre fixe partout.
    « Intelligence max » (0.45) : le gros modèle attend que Whisper ait pris sa place, c'est le cerveau qui l'amène."""
    import requests
    from . import contexte, grand, ressources
    p = _config.profile(config)
    res = ressources.resident(config)
    garde = config["cerveau"].get("ollama_garde", -1)
    try:
        gros = grand.cible(config)[0]
        la = loaded(config)
        for m in la:
            if m["nom"] and not same(m["nom"], p["modele"]) and not (res and same(m["nom"], res)) and not est_index(m["nom"]) \
                    and not (gros and same(m["nom"], gros)):
                unload(config, m["nom"])
        if gros and any(same(m["nom"], gros) for m in la):
            return                                          # déjà là : charger le résident le chasserait
        for name in [res] if res and not same(res, p["modele"]) else []:
            requests.post(base(config) + "/api/generate", timeout=300, json={
                "model": name, "keep_alive": garde, "options": {"num_ctx": contexte.pour(config, name)}})
        if gros and res:
            return
        fenetre = contexte.decider(config, p["modele"], p)      # 0.45 : la plus grande qui tient, gardée ensuite
        if not res or same(res, p["modele"]) or (not ressources.comfy_genere(config) and
                                                 ressources.place_pour(config, p["modele"], fenetre)):
            requests.post(base(config) + "/api/generate", timeout=300, json={
                "model": p["modele"], "keep_alive": garde, "options": {"num_ctx": fenetre}})
    except Exception as e:
        print(f"[local] préchargement : {type(e).__name__}: {e}")
