"""Mémoire du PC et de la carte graphique : mesure, surveillance, partage entre le modèle local et ComfyUI.

Rien ne sort de la machine : psutil, le programme nvidia-smi du pilote, l'adresse locale d'Ollama et celle de
ComfyUI. Sans carte NVIDIA (PC d'attente, banc d'essai), tout marche quand même : la carte est dite absente.

Partage de la carte (réglage `ressources.partage`) : un seul gros occupant à la fois.
- avant une génération d'image ou de vidéo : les modèles d'Ollama sont déchargés ;
- après : ComfyUI rend la mémoire (`liberer_comfyui`), le modèle local se recharge à la demande suivante ;
- avant une réponse locale : si ComfyUI garde la carte sans rien générer, il la rend ; s'il génère, on n'y
  touche pas (la réponse sera plus lente, et c'est dit une fois).
Quand ComfyUI est fermé, le plus gros modèle a la carte pour lui seul (« intelligence max », grand.py, 0.45).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque

from . import config as _config
from . import local

MO = 1024 * 1024
D = {"actif": True, "periode": 20, "partage": True, "liberer_comfyui": True, "alerte_ram": 92, "alerte_carte": 97,
     "marge_mo": 1500}

dernier: dict = {}                      # dernière mesure faite par le fil de surveillance
historique: deque = deque(maxlen=180)   # une heure à 20 s : (heure, ram %, carte %)
pics: dict = {"ram": 0.0, "carte": 0.0}
_alertes: dict = {}                     # sujet -> heure de la dernière alerte
_smi_cache: dict = {"t": 0.0, "cartes": [], "vu": False}
_thread: threading.Thread | None = None


def settings(config: dict) -> dict:
    return {**D, **(config.get("ressources") or {})}


# --------------------------------------------------------------------------- mémoire du PC
def ram() -> dict:
    """Mémoire vive, en Mo : total, utilisée, libre, pourcentage, part de Jarvis (ce programme et ses enfants)."""
    import psutil
    vm = psutil.virtual_memory()
    mine = 0
    try:
        me = psutil.Process()
        for p in [me] + me.children(recursive=True):
            try:
                mine += p.memory_info().rss
            except psutil.Error:
                pass
    except psutil.Error:
        pass
    return {"total": round(vm.total / MO), "utilise": round((vm.total - vm.available) / MO),
            "libre": round(vm.available / MO), "pct": float(vm.percent), "jarvis": round(mine / MO)}


def gros(n: int = 3) -> list[dict]:
    """Les programmes qui occupent le plus de mémoire vive : [{nom, mo}]."""
    import psutil
    total: dict[str, int] = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            total[p.info["name"] or "?"] = total.get(p.info["name"] or "?", 0) + p.info["memory_info"].rss
        except (psutil.Error, AttributeError, TypeError):
            pass
    return [{"nom": k, "mo": round(v / MO)} for k, v in sorted(total.items(), key=lambda kv: -kv[1])[:n]]


# --------------------------------------------------------------------------- carte graphique
def smi() -> str | None:
    """Le programme nvidia-smi (fourni par le pilote NVIDIA), ou None sans carte NVIDIA."""
    found = shutil.which("nvidia-smi")
    if found:
        return found
    if sys.platform == "win32":
        path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
        if os.path.exists(path):
            return path
    return None


def _num(text: str) -> float | None:
    try:
        return float(text.strip())
    except ValueError:
        return None                                 # « [N/A] », « [Not Supported] »


def parse_cartes(text: str) -> list[dict]:
    """Sortie de nvidia-smi --query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu
    --format=csv,noheader,nounits → [{nom, total, utilise, libre, pct, charge, temperature}] (Mo)."""
    out = []
    for raw in text.splitlines():
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) < 3:
            continue
        total, used = _num(parts[1]), _num(parts[2])
        if not total:
            continue
        used = used or 0.0
        out.append({"nom": parts[0], "total": round(total), "utilise": round(used), "libre": round(total - used),
                    "pct": round(100 * used / total, 1), "charge": _num(parts[3]) if len(parts) > 3 else None,
                    "temperature": _num(parts[4]) if len(parts) > 4 else None})
    return out


def parse_programmes(text: str) -> list[dict]:
    """Sortie de nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader,nounits.
    Sous Windows la mémoire par programme est souvent « [N/A] » : mo vaut alors None."""
    out = []
    for raw in text.splitlines():
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        name = parts[1].replace("\\", "/").rsplit("/", 1)[-1]
        mo = _num(parts[2])
        out.append({"pid": int(parts[0]), "nom": name, "mo": round(mo) if mo is not None else None})
    return out


def _smi_run(args: list[str]) -> str:
    exe = smi()
    if not exe:
        return ""
    flags = 0x08000000 if sys.platform == "win32" else 0
    try:
        r = subprocess.run([exe, *args, "--format=csv,noheader,nounits"], capture_output=True, text=True,
                           timeout=8, creationflags=flags)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def cartes(cache: float = 5.0) -> list[dict]:
    """Cartes NVIDIA vues (vide sans carte ou sans pilote). Mesure gardée `cache` secondes."""
    now = time.time()
    if _smi_cache["vu"] and now - _smi_cache["t"] < cache:
        return _smi_cache["cartes"]
    found = parse_cartes(_smi_run(["--query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu"]))
    _smi_cache.update(t=now, cartes=found, vu=True)
    return found


def programmes() -> list[dict]:
    return parse_programmes(_smi_run(["--query-compute-apps=pid,process_name,used_memory"]))


# --------------------------------------------------------------------------- ComfyUI
ACTIF: str | None = None      # le ComfyUI en service : le tien (8188) ou celui que Jarvis a lancé (8189)


def comfy_url(config: dict) -> str:
    return ACTIF or str((config.get("creation") or {}).get("comfyui_url") or "http://127.0.0.1:8188").rstrip("/")


def comfy_find(config: dict) -> str | None:
    """Le ComfyUI qui répond : celui de Comfy Desktop ouvert par JB (creation.comfyui_url, 8188) d'abord, sinon
    celui que Jarvis a lancé lui-même (port 8189, pour ne jamais prendre la place du sien). None : aucun."""
    import requests
    global ACTIF
    mine = str((config.get("creation") or {}).get("comfyui_url") or "http://127.0.0.1:8188").rstrip("/")
    port = int((config.get("creation") or {}).get("port_jarvis") or 8189)
    for url in (mine, f"http://127.0.0.1:{port}"):
        try:
            requests.get(url + "/system_stats", timeout=1.5).raise_for_status()
            ACTIF = url
            return url
        except Exception:
            continue
    ACTIF = None
    return None


def comfy(config: dict, timeout: float = 2.5) -> dict | None:
    """État de ComfyUI, ou None s'il ne répond pas : {en_cours, en_attente, vram_total, vram_libre} (Mo)."""
    import requests
    try:
        q = requests.get(comfy_url(config) + "/queue", timeout=timeout).json()
    except Exception:
        return None
    out = {"en_cours": len(q.get("queue_running") or []), "en_attente": len(q.get("queue_pending") or []),
           "vram_total": None, "vram_libre": None}
    try:
        devices = requests.get(comfy_url(config) + "/system_stats", timeout=timeout).json().get("devices") or []
        if devices:
            out["vram_total"] = round(int(devices[0].get("vram_total") or 0) / MO)
            out["vram_libre"] = round(int(devices[0].get("vram_free") or 0) / MO)
    except Exception:
        pass
    return out


def comfy_free(config: dict) -> bool:
    """Demande à ComfyUI de décharger ses modèles et de rendre la mémoire de la carte."""
    import requests
    try:
        r = requests.post(comfy_url(config) + "/free", json={"unload_models": True, "free_memory": True}, timeout=20)
        return r.status_code == 200
    except Exception:
        return False


# --------------------------------------------------------------------------- mesure d'ensemble
def snapshot(config: dict, comfyui: bool = True) -> dict:
    """Une mesure complète : mémoire vive, cartes, modèles d'Ollama en mémoire, ComfyUI."""
    snap = {"heure": time.time(), "ram": ram(), "cartes": cartes(), "modeles": local.loaded(config),
            "comfyui": comfy(config) if comfyui else None}
    return snap


def _go(mo) -> str:
    return f"{mo / 1024:.1f}".replace(".", ",") + " Go"


def text(snap: dict) -> str:
    """La mesure en français, pour être dite ou affichée."""
    r = snap["ram"]
    lines = [f"Mémoire vive : {_go(r['utilise'])} sur {_go(r['total'])} ({r['pct']:.0f} %), dont Jarvis {_go(r['jarvis'])}."]
    if snap["cartes"]:
        for c in snap["cartes"]:
            extra = "".join([f", charge {c['charge']:.0f} %" if c.get("charge") is not None else "",
                             f", {c['temperature']:.0f} °C" if c.get("temperature") is not None else ""])
            lines.append(f"Carte graphique {c['nom']} : {_go(c['utilise'])} sur {_go(c['total'])} ({c['pct']:.0f} %){extra}.")
    else:
        lines.append("Carte graphique : aucune carte NVIDIA vue sur ce PC.")
    if snap["modeles"]:
        for m in snap["modeles"]:
            where = ("en entier sur la carte" if m["carte"] >= m["taille"] > 0 else
                     "sur le processeur" if not m["carte"] else
                     f"à cheval : {round(100 * m['carte'] / m['taille'])} % sur la carte, le reste sur le processeur (lent)")
            lines.append(f"Modèle local chargé : {m['nom']}, {_go(m['taille'] / MO)}, {where}.")
    else:
        lines.append("Modèle local : aucun en mémoire.")
    c = snap.get("comfyui")
    if c:
        busy = (f"génère ({c['en_cours']} en cours, {c['en_attente']} en attente)" if c["en_cours"] or c["en_attente"]
                else "au repos")
        held = (f", occupe {_go(c['vram_total'] - c['vram_libre'])} de la carte"
                if c.get("vram_total") and c.get("vram_libre") is not None else "")
        lines.append(f"ComfyUI : {busy}{held}.")
    else:
        lines.append("ComfyUI : arrêté.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- partage de la carte
def avant_generation(config: dict, brain=None) -> list[str]:
    """Avant une image ou une vidéo : la carte est rendue par Ollama. Renvoie les modèles déchargés."""
    if not settings(config)["partage"]:
        return []
    out = []
    if brain is not None and hasattr(brain, "release"):
        try:
            brain.release()
        except Exception:
            pass
    try:
        out = local.unload_others(config, keep=resident(config))   # le résident reste (0.44)
    except Exception:
        pass
    from . import grand
    if grand.cible(config)[0]:
        grand.annoncer(config, "petit")
    return out


def apres_generation(config: dict) -> bool:
    """Après une image ou une vidéo : ComfyUI rend la carte, sauf s'il a encore du travail en file."""
    s = settings(config)
    if not (s["partage"] and s["liberer_comfyui"]):
        return False
    port = int((config.get("creation") or {}).get("port_jarvis") or 8189)
    if not comfy_url(config).endswith(f":{port}"):
        return False                                    # le Comfy Desktop de JB garde la main : on n'y touche pas
    state = comfy(config)
    if not state or state["en_cours"] or state["en_attente"]:
        return False
    return comfy_free(config)


def avant_reponse(config: dict) -> str:
    """Avant une réponse du modèle local, d'après la dernière mesure (aucun appel réseau si ComfyUI est arrêté).
    Renvoie « » (rien à faire), « libere » (ComfyUI a rendu la carte) ou « occupe » (ComfyUI génère)."""
    s = settings(config)
    snap = dernier
    if not s["partage"] or not snap or not snap.get("comfyui") or not snap.get("cartes"):
        return ""
    if any(m["carte"] >= m["taille"] > 0 for m in snap.get("modeles") or []):
        return ""                                       # déjà en entier sur la carte
    c = snap["comfyui"]
    if c["en_cours"] or c["en_attente"]:
        return "occupe"
    card = snap["cartes"][0]
    held = (c["vram_total"] - c["vram_libre"]) if c.get("vram_total") and c.get("vram_libre") is not None else 0
    if held > s["marge_mo"] or card["pct"] >= 60:
        if comfy_free(config):
            _smi_cache["vu"] = False
            dernier["comfyui"] = dict(c, vram_libre=c.get("vram_total"))
            return "libere"
    return ""


# --------------------------------------------------------------------------- quel modèle, à quel moment (0.45)
# Petits modèles capables d'être le résident, du meilleur au moins bon. Justesse aux questions mesurée par un tiers
# (home-assistant-datasets, en anglais) : qwen3.5 4b 94 %, gemma4 e4b 86 %, qwen3 4b 74 %. Le français n'est mesuré
# que par « teste mes modèles » (outils/essai_modeles.py). Un nom se lit sans son éditeur (« huihui_ai/ »).
RESIDENTS = [r"qwen3\.5[^:]*:4b", r"gemma-?4[^:]*:e4b", r"qwen3(?!\.)[^:]*:4b-instruct", r"qwen3(?!\.)[^:]*:4b",
             r"gemma-?4[^:]*:e2b", r"qwen3(?:\.5)?[^:]*:8b", r"qwen3\.5[^:]*:2b", r"qwen3(?!\.)[^:]*:1\.7b"]
RESIDENT_MAX_MO = 6500      # au-delà il ne tient plus à côté de ComfyUI (gemma4:e4b complet = 9,5 Go ; sa version qat 6,1)
# Modèles à experts (MoE) : 3 ou 4 milliards actifs seulement, donc vifs même quand une partie reste en mémoire vive.
MOE = re.compile(r"-a\d+b(?![a-z\d])|gemma-?4[^:]*:26b|qwen[34](?!\.8)[^:]*:3[05]b|gpt-oss|mixtral|[-:]moe\b")
PART_MOE, PART_DENSE = 0.35, 0.98    # part mini sur la carte sans mesure : un dense qui déborde tombe à 2-8 jetons/s
RAM_MARGE_MO = 2500                  # mémoire vive à laisser libre en plus de ce que le modèle y met
_tailles: dict = {"t": 0.0, "mo": {}}


def _installes(config: dict) -> dict:
    """Modèles d'Ollama et leur poids (Mo), gardé une minute."""
    import requests
    if time.time() - _tailles["t"] < 60 and _tailles["mo"]:
        return _tailles["mo"]
    if _tailles["t"] < 0 and time.time() + _tailles["t"] < 5:       # Ollama vient de ne pas répondre : Windows met deux secondes à
        return _tailles["mo"]                                       # le dire, et une seule question le demande dix fois
    try:
        tags = requests.get(local.base(config) + "/api/tags", timeout=3).json().get("models", [])
        _tailles["mo"] = {str(t.get("name")): round(int(t.get("size") or 0) / MO) for t in tags
                          if local.conversation(str(t.get("name")))}     # ni index (bge-m3), ni modèle en ligne
        _tailles["t"] = time.time()
    except Exception:
        _tailles["t"] = -time.time()
    return _tailles["mo"]


def besoin_mo(poids: int, contexte: int) -> int:
    """Place sur la carte pour un modèle : son poids, le cache de sa fenêtre (≈ 80 Mo par millier de jetons,
    mesuré sur le PC de JB) et les tampons de calcul."""
    return poids + contexte * 80 // 1000 + 400     # mesuré : 14b à 16k = 10,3 Go chargé (fichier 9,0 Go)


def _court(nom: str) -> str:
    return local.canon(nom)


def _nom(nom: str) -> str:
    """Ce qui se dit ou s'affiche : le nom sans son éditeur."""
    return str(nom).strip().rsplit("/", 1)[-1]


def petits(sizes: dict) -> list[str]:
    """Les modèles installés qui peuvent être le résident, du meilleur au moins bon."""
    out = []
    for motif in RESIDENTS:
        out += [n for n, mo in sorted(sizes.items(), key=lambda kv: kv[1]) if n not in out and mo <= RESIDENT_MAX_MO
                and re.match(motif + r"(?![\d.])", _court(n)) and not local.variante(n)
                and not any(k in _court(n) for k in ("thinking", "-vl", *local.AUTRES))]
    return out


def resident(config: dict) -> str:
    """Le petit modèle TOUJOURS prêt sur la carte (0.44) : il répond en 0,2-1 s quand le gros n'est pas chargé
    (ComfyUI génère, démarrage, rechargement en cours). Jamais déchargé pour ComfyUI. `cerveau.resident` ; vide =
    le meilleur petit modèle INSTALLÉ (RESIDENTS, ou `cerveau.replis` lu dans l'ordre écrit) ; « non » = pas de résident.
    Un nom réglé mais pas téléchargé ne laisse plus Jarvis sans résident : on prend le meilleur installé."""
    c = config["cerveau"]
    want = "non" if c.get("resident") is False else str(c.get("resident") or "").strip()     # « no » en YAML = False
    if want.lower() in ("non", "aucun", "false", "0"):
        return ""
    sizes = _installes(config)
    for n in [want] * bool(want) + list(c.get("replis") or []):
        hit = next((k for k in sizes if local.same(k, str(n))), "")
        if hit:
            return hit
    return next(iter(petits(sizes)), "")


_moe_vu: dict = {}


def est_moe(config: dict, nom: str) -> bool:
    """Modèle à experts ? Le nom suffit presque toujours ; sinon Ollama le dit (fiche du modèle, lue une fois)."""
    if MOE.search(_court(nom)):
        return True
    if nom not in _moe_vu:
        if next((v for k, v in _tailles["mo"].items() if local.same(k, nom)), 0) < 11000:
            return False                                # petit : la question ne se pose pas
        try:
            import requests
            info = requests.post(local.base(config) + "/api/show", json={"model": nom}, timeout=3).json().get("model_info") or {}
            _moe_vu[nom] = any(k.endswith(".expert_count") and int(v or 0) > 1 for k, v in info.items())
        except Exception:
            return False
    return _moe_vu[nom]


# --- débit réel, retenu d'une fois sur l'autre (data/debits.json) : la mesure passe avant toute règle de famille
_debits: dict = {"lu": None, "d": {}}
_debits_lock = threading.RLock()


def _debits_lire() -> dict:
    """Relu quand le fichier change : « teste mes modèles » l'écrit depuis un autre programme."""
    with _debits_lock:                                  # sous Windows, un fichier en cours de remplacement ne se lit pas
        return _debits_relire()


def _debits_relire() -> dict:
    path = _config.DATA / "debits.json"
    try:
        e = path.stat()
        vu = (str(path), e.st_mtime_ns, e.st_size)     # la taille aussi : l'heure de Windows avance par à-coups
    except OSError:
        vu = (str(path), 0, 0)
    if _debits["lu"] != vu:
        try:
            _debits["d"] = {k: v for k, v in dict(json.loads(path.read_text(encoding="utf-8"))).items() if isinstance(v, dict)}
        except (OSError, ValueError, TypeError):
            _debits["d"] = {}
        _debits["lu"] = vu
    return _debits["d"]


def retenir_debit(nom: str, debit: float, part: float, mo: int = 0, contexte: int = 0) -> None:
    """Un débit mesuré (jetons/s) avec cette part du modèle sur la carte ; lissé si la part n'a pas bougé. mo : la place
    qu'il prend vraiment, chargé avec cette fenêtre (elle vaut mieux que l'estimation de besoin_mo)."""
    if debit <= 0 or not 0 < part <= 1.01:
        return
    with _debits_lock:
        d = _debits_lire()
        old = d.get(_cle(nom)) or {}
        if old and abs(float(old.get("part", 0)) - part) <= 0.1:
            debit = 0.6 * float(old.get("debit", debit)) + 0.4 * debit
        d[_cle(nom)] = {"debit": round(debit, 1), "part": round(min(part, 1.0), 2), "t": round(time.time())}
        if mo > 0 and contexte > 0:
            d[_cle(nom)].update(mo=int(mo), contexte=int(contexte))
        elif old.get("mo"):
            d[_cle(nom)].update(mo=old["mo"], contexte=old.get("contexte"))
        try:
            path = _config.DATA / "debits.json"
            path.parent.mkdir(exist_ok=True)
            tmp = path.with_name(f"debits-{os.getpid()}.tmp")       # jamais un fichier à moitié écrit
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, path)
            e = path.stat()
            _debits["lu"] = (str(path), e.st_mtime_ns, e.st_size)
        except OSError:
            pass


def _cle(nom: str) -> str:
    n = str(nom).strip().lower()
    return n if ":" in n.rsplit("/", 1)[-1] else n + ":latest"


def noter_debit(config: dict, nom: str, mesures: dict) -> None:
    """Après une réponse du modèle local : son débit réel est retenu, s'il est assez gros pour déborder de la carte.
    En fond (il faut demander à Ollama où est le modèle) ; jamais pendant une génération de ComfyUI."""
    try:
        n, s = int(mesures.get("eval_count") or 0), float(mesures.get("eval_duration") or 0) / 1e9
    except (AttributeError, TypeError, ValueError):
        return
    gros_ = MOE.search(_court(nom)) or next((v for k, v in _tailles["mo"].items() if local.same(k, nom)), 0) > 8000
    if n < 20 or s <= 0 or not gros_ or (dernier.get("comfyui") or {}).get("en_cours"):
        return

    def run() -> None:
        m = next((m for m in local.loaded(config) if local.same(m["nom"], nom) and m["taille"]), None)
        if m:
            retenir_debit(nom, n / s, m["carte"] / m["taille"], round(m["taille"] / MO), m.get("contexte") or 0)
    threading.Thread(target=run, daemon=True, name="debit").start()


def besoin_reel(nom: str, contexte: int) -> int:
    """La place qu'il a vraiment prise avec cette fenêtre, 0 si on ne l'a jamais vu chargé ainsi."""
    e = _debits_lire().get(_cle(nom)) or {}
    try:
        return int(e.get("mo") or 0) if int(e.get("contexte") or 0) == int(contexte) else 0
    except (TypeError, ValueError):
        return 0


def debit_connu(nom: str, part: float) -> float | None:
    """Le débit déjà mesuré, s'il vaut encore pour cette part sur la carte ; None = à essayer. Une bonne mesure vaut un
    mois, une mauvaise deux jours : le PC était peut-être chargé à ce moment-là."""
    e = _debits_lire().get(_cle(nom))
    try:
        if not e or abs(float(e["part"]) - part) > 0.12 or \
                time.time() - float(e["t"]) > (30 if float(e["debit"]) >= 12 else 2) * 86400:
            return None
        return float(e["debit"])
    except (KeyError, TypeError, ValueError):
        return None


def choisi(config: dict, nom: str) -> int:
    """Ce modèle est-il un choix de JB ? 2 = profil demandé (« passe en mode gros »), 1 = modèle nommé dans ses
    réglages, 0 = repris tout seul parmi ceux d'Ollama (local.adopt)."""
    if os.environ.get("JARVIS_OLLAMA_MODELE", "").strip():
        return 2
    voulu = config["cerveau"].get("grand")
    if voulu and local.same(str(voulu), nom):
        return 1                                        # 0.45 : le gros retenu après mesure, ou nommé par lui
    p = _config.profile(config)
    if not local.same(p["modele"], nom):
        return 0
    if p["nom"] != "generaliste":
        return 2
    return 0 if any(str(x).startswith("generaliste : ") for x in config["cerveau"].get("modeles_repris") or []) else 1


def carte_min(config: dict, nom: str) -> float:
    """Part du modèle à avoir sur la carte pour s'en servir sans l'avoir mesuré : `carte_min` du profil, sinon selon
    la famille. Un dense que JB a voulu a droit à un essai plus tôt : son débit mesuré tranchera ensuite."""
    for p in (config["cerveau"].get("profils") or {}).values():
        if isinstance(p, dict) and p.get("carte_min") and local.same(str(p.get("modele") or ""), nom):
            try:
                v = float(str(p["carte_min"]).replace(",", ".").strip(" %"))
            except ValueError:
                break                                   # écrit de travers : la règle de la famille
            return v / 100 if v > 1 else v              # « 60 » ou « 60 % » valent 0.6
    if est_moe(config, nom):
        return PART_MOE
    return {2: 0.5, 1: 0.85}.get(choisi(config, nom), PART_DENSE)


def _debit_min(config: dict, nom: str) -> float:
    """Débit sous lequel on préfère le résident : jamais pour un profil demandé, à moitié pour un modèle nommé."""
    base = float(config["cerveau"].get("debit_min", 12) or 0)
    return {2: 0.0, 1: base / 2}.get(choisi(config, nom), base)


def sur_carte(loaded: list[dict], nom: str) -> bool:
    return any(local.same(m["nom"], nom) and m["taille"] and m["carte"] >= m["taille"] * 0.98 for m in loaded)


def est_resident(config: dict, nom: str) -> bool:
    """Ce modèle est-il le résident (et pas aussi le principal) ?"""
    try:
        res = resident(config)
        return bool(res) and local.same(nom, res) and not local.same(
            nom, config["cerveau"]["profils"][config["cerveau"]["profil"]]["modele"])
    except Exception:
        return False


def contexte_pour(config: dict, nom: str, defaut: int) -> int:
    """La fenêtre (num_ctx) de CE modèle, toujours la même pour lui (sinon Ollama le recharge) : le principal garde celle
    demandée ; le petit modèle d'appoint, `cerveau.resident_contexte` (8 192), pour ne pas lui donner 0,6 Go de plus."""
    if est_resident(config, nom):
        try:
            return int(config["cerveau"].get("resident_contexte") or defaut)
        except (TypeError, ValueError):
            pass
    return int(defaut)


def _part(loaded: list[dict], nom: str) -> float | None:
    """Part du modèle sur la carte (0 à 1), None s'il n'est pas chargé."""
    m = next((m for m in loaded if local.same(m["nom"], nom) and m["taille"]), None)
    return None if m is None else min(1.0, m["carte"] / m["taille"])


def utilisable(config: dict, nom: str, loaded: list[dict]) -> bool:
    """Le modèle chargé répond-il assez vite pour s'en servir tout de suite ? En entier sur la carte : oui. À cheval :
    son débit mesuré décide ; pas encore mesuré, la règle de sa famille."""
    part = _part(loaded, nom)
    if part is None:
        return False
    if part >= PART_DENSE:
        return True
    vu = debit_connu(nom, part)
    return vu >= _debit_min(config, nom) if vu is not None else part >= carte_min(config, nom)


def ram_libre_mo() -> int:
    try:
        import psutil
        return round(psutil.virtual_memory().available / MO)
    except Exception:
        return 0


def chargeable(config: dict, nom: str, contexte: int, loaded: list[dict] | None = None,
               cache: float = 3, seul: bool = False) -> tuple[bool, float, str]:
    """Peut-on charger ce modèle maintenant ? (oui/non, part qui tiendrait sur la carte, ce qui manque).
    À côté de ce qui occupe déjà la carte (Whisper, ComfyUI) ; le résident, lui, peut céder sa place : Ollama le
    retire tout seul et il revient dès que ComfyUI génère. Ce qui déborde doit tenir en mémoire vive LIBRE.
    seul (0.45, grand.py) : tous les modèles de Jarvis lui laissent la carte."""
    sizes = _installes(config)
    mo = next((v for k, v in sizes.items() if local.same(k, nom)), 0)
    cards = cartes(cache=cache)
    if not mo or not cards or not cards[0].get("total"):
        return True, 1.0, ""                            # rien de mesurable : Ollama décide
    loaded = local.loaded(config) if loaded is None else loaded
    res = resident(config)
    libre = cards[0]["total"] - cards[0]["utilise"] - 500
    libre += sum(m["carte"] for m in loaded if local.same(m["nom"], nom) or (res and local.same(m["nom"], res))
                 or (seul and m["nom"] and not local.est_index(m["nom"]))) / MO
    besoin = besoin_reel(nom, contexte) or besoin_mo(mo, contexte)
    part = max(0.0, min(1.0, libre / besoin))
    if part >= 1:
        return True, 1.0, ""
    if part < carte_min(config, nom):
        return False, part, f"il manque {_go(besoin - libre)} sur la carte graphique"
    vu = debit_connu(nom, part)
    if vu is not None and vu < _debit_min(config, nom):
        return False, part, f"à cheval sur la mémoire vive il n'écrit que {vu:.0f} jetons par seconde"
    manque = (1 - part) * besoin + RAM_MARGE_MO - ram_libre_mo()
    if manque > 0:
        return False, part, f"il manque {_go(manque)} de mémoire vive libre"
    return True, part, ""


def place_pour(config: dict, nom: str, contexte: int, loaded: list[dict] | None = None) -> bool:
    return chargeable(config, nom, contexte, loaded)[0]


_essais: dict = {}          # modèle -> [(heure, résident chargé à ce moment)] : chargements lancés depuis 10 min
_ignore: dict = {}          # le modèle principal ne peut pas servir en ce moment : {"nom", "motif", "n", "resident"}


def _essai_permis(nom: str, residents_charges: bool, now: float | None = None) -> bool:
    """Deux chargements au plus en 10 minutes : si le modèle repart aussitôt (Ollama n'a pas la place pour les deux),
    on n'insiste pas à chaque demande. Redemander dans les 45 s, c'est le même chargement."""
    now = time.time() if now is None else now
    vus = _essais[_cle(nom)] = [e for e in _essais.get(_cle(nom), []) if now - e[0] < 600]
    if vus and (now - vus[-1][0] < 45 or _prechauffe_en_cours()):     # 16 Go se lisent parfois en plus de 45 s
        return True
    if len(vus) >= 2:
        return False
    vus.append((now, residents_charges))
    return True


def _prechauffe_en_cours() -> bool:
    brain = sys.modules.get(f"{__package__}.brain")
    return brain is not None and brain.OllamaBrain._prechauffe.locked()


def essai_en_cours() -> bool:
    """« Teste mes modèles » tourne-t-il (outils/essai_modeles.py) ? Son fichier d'état est rafraîchi à chaque question
    (le chargement d'un gros modèle peut prendre plusieurs minutes) ; fenêtre fermée brutalement : son programme n'existe plus."""
    try:
        f = _config.DATA / "essai-modeles-etat.json"
        if time.time() - f.stat().st_mtime > 900:
            return False
        e = json.loads(f.read_text(encoding="utf-8"))
        if not e.get("en_cours"):
            return False
        import psutil
        return psutil.pid_exists(int(e["pid"])) if e.get("pid") else True
    except (OSError, ValueError, TypeError, AttributeError, ImportError):
        return False


_vu_comfy = {"t": 0.0, "gen": False, "ferme": {}}     # ferme : adresse -> heure où personne n'y écoutait


def comfy_genere(config: dict) -> bool:
    """ComfyUI génère-t-il EN CE MOMENT (le sien de JB ou celui de Jarvis) ? Interrogé à la demande (quelques ms,
    gardé 1 s) : la surveillance ne passe que toutes les 20 s, trop tard pour choisir le modèle."""
    if (dernier.get("comfyui") or {}).get("en_cours"):
        return True
    now = time.time()
    if now - _vu_comfy["t"] < 1.0:
        return _vu_comfy["gen"]
    import requests
    port = int((config.get("creation") or {}).get("port_jarvis") or 8189)
    gen = False
    for url in dict.fromkeys([comfy_url(config), f"http://127.0.0.1:{port}"]):
        if now - _vu_comfy["ferme"].get(url, 0) < 15:   # ComfyUI met plus de 15 s à démarrer
            continue
        try:                                        # 0.45 : Windows réessaie un port fermé ; deux fois 0,3 s à CHAQUE demande
            q = requests.get(url + "/queue", timeout=(0.05, 0.3)).json()
            if q.get("queue_running"):
                gen = True
                break
        except (requests.ConnectTimeout, requests.ConnectionError):
            _vu_comfy["ferme"][url] = now
        except Exception:
            continue
    _vu_comfy.update(t=now, gen=gen)
    return gen


def choix_modele(config: dict, principal: str, contexte: int) -> dict:
    """Quel modèle local pour CETTE demande. « Intelligence max » (0.45, grand.py) : le gros modèle passe avant le
    principal dès qu'il répond ou peut se charger ; sinon, la règle habituelle (_choix)."""
    from . import grand
    g, fen = grand.cible(config, principal)
    if g:
        out = _choix(config, g, fen, seul=True)
        if out["modele"] and (local.same(out["modele"], g) or out["precharger"] or out["raison"] == "comfyui"
                              or local.same(g, principal)):
            return out
        if not local.same(g, principal) and _part(local.loaded(config), g) is not None:     # chargé mais inutilisable :
            threading.Thread(target=local.unload, args=(config, g), daemon=True).start()     # il gêne le principal
    return _choix(config, principal, fen if g and local.same(g, principal) else contexte)


def _choix(config: dict, principal: str, contexte: int, seul: bool = False) -> dict:
    """La règle (0.44 : « jamais attendre un chargement »).
    Le principal s'il est DÉJÀ chargé et assez rapide (en entier sur la carte, ou à cheval si c'est un modèle à
    experts ou si son débit mesuré suffit) ; sinon le résident, et le principal se charge en fond s'il le peut et que
    ComfyUI ne génère pas (« precharger »). Chaque modèle garde toujours la même fenêtre : changer num_ctx le fait
    recharger par Ollama (34 s pour le 14b chez JB). seul : le gros modèle, qui prend toute la carte.
    Renvoie {modele, contexte, carte, raison, precharger, fenetre (celle du modèle préchargé), seul}."""
    from . import grand
    out = {"modele": principal, "contexte": contexte, "carte": True, "raison": "", "precharger": "", "fenetre": contexte,
           "seul": principal if seul else ""}
    if not settings(config)["partage"] or config["cerveau"].get("choix_auto", True) is False:
        return out
    res = resident(config)
    if not res or local.same(res, principal):
        if seul and (comfy_genere(config) or grand.comfy_en_usage(config)):
            return {**out, "modele": ""}                # pas de résident : au principal, le gros ne vient pas maintenant
        if not res and not seul:
            part = _part(local.loaded(config), principal)
            if part is None or part < PART_DENSE:       # pas chargé, ou à cheval sur la mémoire vive : une carte pleine le rend inutilisable
                etat = rendre_carte(config, principal, contexte)
                if etat:
                    print(f"[ressources] {etat}")
                if part is not None and cartes(cache=3) and chargeable(config, principal, contexte)[1] >= PART_DENSE \
                        and not comfy_genere(config) and _essai_permis(principal, False):
                    local.unload(config, principal)     # Ollama garderait la même répartition : il revient en entier
        return out
    loaded = local.loaded(config)
    repli = {**out, "modele": res, "raison": "resident",
             "contexte": contexte_pour(config, res, min(contexte, int(config["cerveau"].get("ollama_contexte") or contexte)))}
    if essai_en_cours():                                # essai des modèles : on répond avec celui qui est chargé
        la = next((m for m in loaded if m["nom"] and not local.est_index(m["nom"])), None)
        return {**repli, "modele": la["nom"], "contexte": la.get("contexte") or repli["contexte"]} if la else repli
    part = _part(loaded, principal)
    if comfy_genere(config):
        # 20/12 : 14b et ComfyUI ensemble sur la carte = débordement en mémoire partagée, 2 jetons/s (43 s
        # mesurées chez JB pour 78 jetons). Pendant une génération : le résident répond, le gros s'en va.
        if part is None:
            return repli
        _essais.pop(_cle(principal), None)
        threading.Thread(target=local.unload, args=(config, principal), daemon=True).start()
        if seul:
            grand.annoncer(config, "petit")
        return {**repli, "raison": "comfyui"}
    pret = part is not None and utilisable(config, principal, loaded)
    if pret and part >= PART_DENSE:
        _ignore.clear()
        return out
    a_cote = _part(loaded, res) is not None
    if seul and part is None:
        if grand.en_charge(principal):
            return out                                  # il arrive : appeler le résident le chasserait de la carte
        if grand.comfy_en_usage(config):
            return repli                                # ComfyUI vient de s'ouvrir ou de servir : la carte est à lui
    # déjà prêt : la mesure de la surveillance (20 s) suffit, pas de nvidia-smi (0,1 s) à chaque demande
    ok, possible, motif = chargeable(config, principal, contexte, loaded, cache=30 if pret else 3, seul=seul)
    if part is not None:
        # chargé à cheval (la carte était prise à ce moment-là) et la place est revenue : il est rechargé en entier,
        # une fois ; Ollama garderait sinon la même répartition
        gain = 0.3 if pret else 0.15
        if ok and possible >= min(PART_DENSE, part + gain) > part and _essai_permis(principal, a_cote):
            threading.Thread(target=local.unload, args=(config, principal), daemon=True).start()
            return repli
        if pret:
            _ignore.clear()
            return out
        ok, motif = False, motif or f"il ne tient qu'à {part * 100:.0f} % sur la carte graphique"
    elif ok:
        vus = _essais.get(_cle(principal)) or []
        if vus and vus[-1][1] and not a_cote and time.time() - vus[-1][0] < 60:
            return out                                  # en cours de chargement, le résident lui a cédé la place :
        ok = _essai_permis(principal, a_cote)           # le rappeler ferait tout recharger, on attend le principal
        motif = "" if ok else "la carte graphique est trop disputée, il repart aussitôt chargé"
    if ok:
        _ignore.clear()
    else:                                               # dit une fois (alertes) : jamais ignoré en silence
        n = _ignore.get("n", 0) if _ignore.get("nom") == principal else 0
        _ignore.update(nom=principal, motif=motif, resident=res, n=n + 1)
    return {**repli, "precharger": principal if ok else ""}


def _comfy_adresses(config: dict) -> list[str]:
    port = int((config.get("creation") or {}).get("port_jarvis") or 8189)
    return list(dict.fromkeys([comfy_url(config).rstrip("/"), f"http://127.0.0.1:{port}"]))


def _comfy_files(config: dict) -> dict:
    """{adresse d'un ComfyUI ouvert: travaille-t-il (en cours ou en file) ?}. Un ComfyUI ouvert qui ne répond pas à temps
    est compté au travail : en pleine génération, il met parfois plus d'une seconde."""
    import requests
    out, now = {}, time.time()
    for url in _comfy_adresses(config):
        if now - _vu_comfy["ferme"].get(url, 0) < 15:
            continue
        try:
            q = requests.get(url + "/queue", timeout=(0.05, 2)).json()
            out[url] = bool(q.get("queue_running") or q.get("queue_pending"))
        except requests.ReadTimeout:
            out[url] = True
        except (requests.ConnectTimeout, requests.ConnectionError):
            _vu_comfy["ferme"][url] = now
        except Exception:
            continue
    return out


def doit_attendre(config: dict, principal: str) -> bool:
    """Sans petit modèle résident, ComfyUI au travail : rien ne se charge par-dessus, la demande attend (attente.py)."""
    if not settings(config)["partage"] or config["cerveau"].get("choix_auto", True) is False or resident(config):
        return False
    return any(_comfy_files(config).values())


ATTENTE_CARTE_S = 12


def rendre_carte(config: dict, nom: str, contexte: int) -> str:
    """ComfyUI ouvert mais au repos garde ses modèles (14 Go sur 16) : si `nom` ne tient pas à côté, il rend la carte tout
    de suite, sans attendre les trois minutes de comfy_repos, et on attend que la place soit vraiment là. Dit ce qui a été
    fait, '' sinon. Jamais pendant un travail : /free viderait les modèles entre deux créations."""
    import requests
    cards = cartes(cache=0)
    if not cards or not cards[0].get("total") or chargeable(config, nom, contexte, cache=30)[1] >= PART_DENSE:
        return ""
    files = _comfy_files(config)
    if not files or any(files.values()):
        return ""
    rendu = []
    for url in files:
        try:
            if requests.post(url + "/free", json={"unload_models": True, "free_memory": True}, timeout=(0.5, 10)).status_code == 200:
                rendu.append(url)
                if url in _repos:
                    _repos[url]["rendu"] = True
        except Exception:
            continue
    if not rendu:
        return ""
    t0, avant, stable = time.monotonic(), cards[0]["utilise"], 0
    while time.monotonic() - t0 < ATTENTE_CARTE_S:
        time.sleep(0.4)
        cards = cartes(cache=0)
        if chargeable(config, nom, contexte, cache=30)[1] >= PART_DENSE:
            break
        stable = stable + 1 if cards and cards[0]["utilise"] >= avant - 50 else 0
        avant = cards[0]["utilise"] if cards else avant
        if stable >= 8:                                 # plus rien ne bouge depuis 3 s : la carte sert à autre chose
            break
    return f"ComfyUI était au repos : il a rendu la carte pour {_nom(nom)} ({time.monotonic() - t0:.1f} s)."


_repos: dict = {}                       # url ComfyUI -> {"id": dernier travail vu, "t": dernière activité, "rendu": bool}


def comfy_repos(config: dict, now: float | None = None) -> list[str]:
    """ComfyUI garde la main pendant qu'il travaille ; après `comfy_repos_s` secondes sans génération (3 min, accord
    de JB), il rend la carte graphique (/free), une fois par période de repos. Renvoie les adresses libérées."""
    import requests
    delay = float((config.get("ressources") or {}).get("comfy_repos_s", 180) or 0)
    if not settings(config)["partage"] or delay <= 0:
        return []
    now = time.time() if now is None else now
    port = int((config.get("creation") or {}).get("port_jarvis") or 8189)
    mine = str((config.get("creation") or {}).get("comfyui_url") or "http://127.0.0.1:8188").rstrip("/")
    freed = []
    for url in dict.fromkeys([mine, f"http://127.0.0.1:{port}"]):
        try:
            q = requests.get(url + "/queue", timeout=1.5).json()
            h = requests.get(url + "/history", params={"max_items": 1}, timeout=3).json()
        except Exception:
            _repos.pop(url, None)
            continue
        last = next(iter(h), None) if isinstance(h, dict) else None
        st = _repos.setdefault(url, {"id": last, "t": now, "rendu": False})
        if q.get("queue_running") or q.get("queue_pending") or last != st["id"]:
            st.update(id=last, t=now, rendu=False)
            continue
        if not st["rendu"] and now - st["t"] >= delay:
            st["rendu"] = True
            try:
                if requests.post(url + "/free", json={"unload_models": True, "free_memory": True},
                                 timeout=20).status_code == 200:
                    freed.append(url)
                    print(f"[ressources] {url} : rien généré depuis {delay:.0f} s, ComfyUI rend la carte graphique.")
            except Exception:
                pass
    return freed


RAM_PROCESSEUR_MO = 4500     # mémoire vive libre exigée pour répondre sur le processeur pendant une génération


def processeur_possible() -> bool:
    """Le petit modèle peut-il vivre sur le processeur sans étouffer le PC (Comfy Desktop garde ~12 Go de RAM) ?"""
    try:
        import psutil
        return psutil.virtual_memory().available / MO >= RAM_PROCESSEUR_MO
    except Exception:
        return False


def priorite_carte(config: dict | None = None) -> str:
    """Jarvis passe devant ComfyUI sur la carte graphique (planificateur GPU de Windows, sans droits admin)
    et un cran au-dessus pour le processeur. Mesuré le 20/12, ComfyUI qui génère, RAM 94 %, VRAM 14,8/16 Go :
    transcription 0,35-1,1 s au lieu de 2,3-16 s. ComfyUI garde toute la carte quand Jarvis ne fait rien."""
    if (config or {}).get("priorite_carte", True) is False or os.name != "nt":
        return "priorité laissée à Windows"
    out = []
    try:
        import ctypes
        f = ctypes.WinDLL("gdi32").D3DKMTSetProcessSchedulingPriorityClass
        f.argtypes = [ctypes.c_void_p, ctypes.c_int]
        f.restype = ctypes.c_long
        if f(ctypes.c_void_p(-1), 4) == 0:               # 4 = HIGH (5 = temps réel demande l'admin)
            out.append("carte graphique haute")
    except Exception:
        pass
    try:
        import psutil
        psutil.Process().nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
        out.append("processeur au-dessus de la normale")
    except Exception:
        pass
    return "priorité " + (", ".join(out) or "inchangée")


def comfy_garde_la_main(config: dict, snap: dict) -> bool:
    """ComfyUI génère : il garde toute la carte dont il a besoin (prioritaire). Règle du 19/12 (JB : « fais
    l'optimum ») : un modèle local qui TIENT à côté de ComfyUI reste (aucun rechargement, réponse immédiate) ;
    sinon il s'en va, et le petit modèle est préparé sur le processeur si la mémoire vive le permet (réponse en
    1,5-4 s mesurée, au lieu de 30 s), sinon il reviendra dès que ComfyUI aura fini (comfy_a_fini)."""
    c = snap.get("comfyui") or {}
    if not settings(config)["partage"] or not c.get("en_cours"):
        return False
    on_card = [m for m in snap.get("modeles") or [] if m.get("carte")]
    from . import grand
    grand.attendre_calme(60)                            # 0.45 : jamais entre deux étapes d'une même réponse
    # 20/12 : plus d'exception « ça tient » : ComfyUI prend de la mémoire en cours de génération, le 14b
    # débordait alors en mémoire partagée (2 jetons/s). Le gros modèle part toujours, le résident reste.
    gone = False
    res = resident(config)
    for m in on_card:
        if res and local.same(m["nom"], res):
            continue                                    # 0.44 : le résident reste (3,5 Go, réponse immédiate)
        gone = local.unload(config, m["nom"]) or gone
    if gone:
        if grand.cible(config)[0]:
            grand.annoncer(config, "petit")
        print("[ressources] ComfyUI génère : le gros modèle local lui laisse la carte (le résident reste).")
        _essais.clear()                                 # parti exprès : son retour n'est pas un aller-retour
        _a_rendre["oui"] = True
    return gone


_a_rendre = {"oui": False, "libre": 0.0}   # le modèle local a quitté la carte pour ComfyUI : à remettre quand il a fini ;
#                                            « libre » : depuis quand ComfyUI ne génère plus
CALME_S = 60                                # entre deux créations d'une série, on ne recharge rien


def en_conversation(delai: float = 180.0) -> bool:
    """JB et Jarvis viennent-ils de se parler ? Alors le modèle revient sans attendre le calme."""
    try:
        from . import core as _core
        t = float(_core.DERNIERE.get("t") or 0)
        return bool(t) and time.monotonic() - t < delai
    except Exception:
        return False


def comfy_a_fini(snap: dict, now: float | None = None) -> bool:
    """ComfyUI a fini de générer après avoir pris la place du modèle local : il faut le préparer d'avance
    (consigne et conversation relues). Sans cela la demande suivante rechargeait tout : 25 s pour le 14b (19/12).
    0.45 : seulement quand il a VRAIMENT fini. Entre deux créations d'une série (quelques secondes), recharger 7 à
    13 Go pour les rendre aussitôt saturait la mémoire du PC ; on attend une minute de calme, sauf si JB est en train
    de parler avec Jarvis."""
    now = time.monotonic() if now is None else now
    c = snap.get("comfyui") or {}
    if not _a_rendre["oui"]:
        return False
    if c.get("en_cours") or c.get("en_attente"):
        _a_rendre["libre"] = 0.0
        return False
    if not _a_rendre["libre"]:
        _a_rendre["libre"] = now
    if now - _a_rendre["libre"] < CALME_S and not en_conversation():
        return False
    _a_rendre.update(oui=False, libre=0.0)
    return True


def liberer(config: dict, cible: str = "tout", brain=None) -> str:
    """À la demande (« libère la carte ») : décharge le modèle local, ComfyUI, ou les deux. Dit ce qui a été fait."""
    done = []
    if cible in ("tout", "modele"):
        names = []
        try:
            names = local.unload_others(config, keep="")
        except Exception:
            pass
        if brain is not None and hasattr(brain, "release") and not names:
            try:
                brain.release()
            except Exception:
                pass
        done.append("modèle local déchargé (" + ", ".join(names) + ")" if names else "aucun modèle local en mémoire")
    if cible in ("tout", "comfyui"):
        state = comfy(config)
        if not state:
            done.append("ComfyUI est arrêté")
        elif state["en_cours"]:
            done.append("ComfyUI génère en ce moment : je ne le vide pas")
        else:
            done.append("ComfyUI a rendu la mémoire" if comfy_free(config) else "ComfyUI n'a pas répondu")
    _smi_cache["vu"] = False
    time.sleep(1.0)
    c = cartes(cache=0)
    tail = f" Carte : {_go(c[0]['utilise'])} occupés sur {_go(c[0]['total'])}." if c else ""
    said = " ; ".join(done)
    return (said[:1].upper() + said[1:] + "." + tail).strip()


# --------------------------------------------------------------------------- surveillance
def alertes(snap: dict, config: dict, now: float | None = None) -> list[str]:
    """Ce qui mérite d'être dit, au plus une fois par sujet toutes les 6 heures."""
    s = settings(config)
    now = now or time.time()
    out = []

    def once(key: str, message: str) -> None:
        if now - _alertes.get(key, 0) > 6 * 3600:
            _alertes[key] = now
            out.append(message)

    r = snap["ram"]
    if r["pct"] >= s["alerte_ram"]:
        try:
            top = gros(1)
        except Exception:
            top = []
        once("ram", f"La mémoire du PC est presque pleine ({r['pct']:.0f} %)."
                    + (f" Le plus gros : {top[0]['nom']} ({_go(top[0]['mo'])})." if top else ""))
    split = [m for m in snap.get("modeles") or [] if 0 < m["carte"] < m["taille"] and not _vif(m, config)]
    if split and snap.get("cartes"):
        c = snap.get("comfyui")
        why = ("ComfyUI en garde une partie" if c and c.get("vram_total") and c.get("vram_libre") is not None
               and c["vram_total"] - c["vram_libre"] > s["marge_mo"] else "la carte est trop occupée")
        once("cheval", f"Le modèle local ne tient pas en entier sur la carte graphique ({why}) : mes réponses sont "
                       "plus lentes. Dis « libère la carte » pour que je fasse de la place.")
    elif snap.get("cartes") and snap["cartes"][0]["pct"] >= s["alerte_carte"] and not snap.get("modeles") \
            and not (snap.get("comfyui") or {}).get("en_cours"):
        once("carte", f"La carte graphique est pleine ({snap['cartes'][0]['pct']:.0f} %) alors que ni mon modèle ni "
                      "une génération ne tournent : un autre programme l'occupe.")
    ig = dict(_ignore)                                  # copie : une demande peut le vider au même moment
    if ig.get("n", 0) >= 3 and not (snap.get("comfyui") or {}).get("en_cours"):         # jamais ignoré en silence
        once("ignore " + ig["nom"], f"Je ne peux pas me servir de {_nom(ig['nom'])}, ton modèle "
             f"principal : {ig['motif']}. En attendant je réponds avec {_nom(ig['resident'])}.")
    return out


def _vif(m: dict, config: dict) -> bool:
    """Modèle à cheval mais rapide quand même (mesuré, ou modèle à experts pas encore mesuré) : rien à signaler."""
    part = m["carte"] / m["taille"]
    vu = debit_connu(m["nom"], part)
    return vu >= float(config["cerveau"].get("debit_min", 12) or 0) if vu is not None else (
        bool(MOE.search(_court(m["nom"]))) and part >= PART_MOE)


def mesure(config: dict) -> dict:
    """Une mesure rangée dans `dernier`, l'historique et les pics."""
    snap = snapshot(config)
    dernier.clear()
    dernier.update(snap)
    card = snap["cartes"][0]["pct"] if snap["cartes"] else None
    historique.append((snap["heure"], snap["ram"]["pct"], card))
    pics["ram"] = max(pics["ram"], snap["ram"]["pct"])
    if card is not None:
        pics["carte"] = max(pics["carte"], card)
    return snap


def start(core) -> bool:
    """Lance le fil de surveillance (mesure toutes les `periode` secondes, alertes dites par core.notify)."""
    global _thread
    from . import grand
    config = core.config
    if not settings(config)["actif"] or (_thread is not None and _thread.is_alive()):
        return False

    def loop() -> None:
        time.sleep(5)
        while True:
            try:
                snap = mesure(config)
                grand.tour(core, snap)              # 0.45 : ComfyUI s'ouvre ou se ferme, le gros reste chargé
                # 25/12, relevé chez JB (`resident: non` depuis le 22/12) : sans résident, ce warm() rechargeait le gros
                # modèle EN PLEINE génération ; déchargé 8 s après, rechargé, etc. : 16 chargements en 10 minutes, 15 à
                # 138 s chacun, mémoire vive à 0,4 Go, gels et écrans bleus le 23/12.
                if comfy_garde_la_main(config, snap) and resident(config) and getattr(core, "warm", None):
                    core.warm()                     # le gros modèle part ; le résident (re)prend place tout de suite
                if comfy_a_fini(snap) and getattr(core, "warm", None):
                    core.warm()                     # ComfyUI a fini : le modèle local revient sans attendre la demande
                if comfy_repos(config) and getattr(core, "warm", None):
                    time.sleep(4)                   # 21/12 : la carte se vide en quelques s ; sinon la mesure gardée (3 s)
                                                    # dit « pas de place » et le 14b ne revient qu'à la demande suivante
                    core.warm()                     # la carte est libre : le bon modèle local s'y prépare
                for message in alertes(snap, config):
                    core.notify(message)
            except Exception as e:
                print(f"[ressources] {type(e).__name__}: {e}")
            try:
                grand.pause(config, max(5, int(settings(config)["periode"])))
            except Exception as e:
                print(f"[grand] {type(e).__name__}: {e}")
                time.sleep(5)

    _thread = threading.Thread(target=loop, daemon=True, name="ressources")
    _thread.start()
    return True
