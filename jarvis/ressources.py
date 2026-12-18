"""Mémoire du PC et de la carte graphique : mesure, surveillance, partage entre le modèle local et ComfyUI.

Rien ne sort de la machine : psutil, le programme nvidia-smi du pilote, l'adresse locale d'Ollama et celle de
ComfyUI. Sans carte NVIDIA (PC d'attente, banc d'essai), tout marche quand même : la carte est dite absente.

Partage de la carte (réglage `ressources.partage`) : un seul gros occupant à la fois.
- avant une génération d'image ou de vidéo : les modèles d'Ollama sont déchargés ;
- après : ComfyUI rend la mémoire (`liberer_comfyui`), le modèle local se recharge à la demande suivante ;
- avant une réponse locale : si ComfyUI garde la carte sans rien générer, il la rend ; s'il génère, on n'y
  touche pas (la réponse sera plus lente, et c'est dit une fois).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque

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
        out = local.unload_others(config, keep="")      # y compris le modèle de Hermes
    except Exception:
        pass
    return out


def apres_generation(config: dict) -> bool:
    """Après une image ou une vidéo : ComfyUI rend la carte, sauf s'il a encore du travail en file."""
    s = settings(config)
    if not (s["partage"] and s["liberer_comfyui"]):
        return False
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


def place_pour_modele(config: dict, model: str, besoin_mo: int = 0) -> str:
    """Avant une réponse du modèle local, mesure EN DIRECT (pas d'après la dernière mesure) : le modèle est-il en
    entier sur la carte, ou y a-t-il la place de l'y charger ? Sinon, les ComfyUI joignables (Comfy Desktop de JB
    sur 8188, celui de Jarvis sur 8189) sont priés de rendre la carte (/free), même s'il s'en est servi lui-même.
    Renvoie « » (tout va bien), « libere » (ComfyUI a rendu la carte), « occupe » (ComfyUI est en train de générer)
    ou « plein » (la carte reste prise par un autre programme)."""
    import requests
    from . import local
    if not settings(config)["partage"]:
        return ""
    for m in local.loaded(config):
        if local.same(m["nom"], model) and m["taille"] and m["carte"] >= m["taille"]:
            return ""                                   # déjà en entier sur la carte
    if not besoin_mo:
        try:
            tags = requests.get(local.base(config) + "/api/tags", timeout=3).json().get("models", [])
            size = next((int(t.get("size") or 0) for t in tags if local.same(str(t.get("name")), model)), 0)
        except Exception:
            size = 0
        besoin_mo = round(size / MO) + 2000 if size else 9000     # poids du modèle + contexte
    cards = cartes(cache=0)
    if not cards:
        return ""                                       # pas de carte NVIDIA mesurable : on laisse faire Ollama

    def free_mo() -> float:
        c = cartes(cache=0)
        return (c[0]["total"] - c[0]["utilise"]) if c and c[0].get("total") else 0

    partial = [m for m in local.loaded(config) if local.same(m["nom"], model)]     # chargé, mais en partie hors carte
    if free_mo() >= besoin_mo and not partial:
        return ""
    port = int((config.get("creation") or {}).get("port_jarvis") or 8189)
    mine = str((config.get("creation") or {}).get("comfyui_url") or "http://127.0.0.1:8188").rstrip("/")
    busy = freed = False
    for url in dict.fromkeys([mine, f"http://127.0.0.1:{port}"]):
        try:
            q = requests.get(url + "/queue", timeout=1.5).json()
        except Exception:
            continue
        if q.get("queue_running") or q.get("queue_pending"):
            busy = True
            continue
        try:
            freed = requests.post(url + "/free", json={"unload_models": True, "free_memory": True},
                                  timeout=20).status_code == 200 or freed
        except Exception:
            pass
    if freed:
        end = time.time() + 8
        while time.time() < end and free_mo() < besoin_mo:
            time.sleep(0.5)
        if partial:                                     # rechargé ensuite en entier sur la carte libérée
            local.unload(config, model)
            time.sleep(1.0)
        print(f"[ressources] ComfyUI a rendu la carte pour le modèle local ({free_mo():.0f} Mo libres).")
        _smi_cache["vu"] = False
        return "libere" if free_mo() >= besoin_mo or not busy else "occupe"
    return "occupe" if busy else "plein"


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
    split = [m for m in snap.get("modeles") or [] if 0 < m["carte"] < m["taille"]]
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
    return out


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
    config = core.config
    if not settings(config)["actif"] or (_thread is not None and _thread.is_alive()):
        return False

    def loop() -> None:
        time.sleep(5)
        while True:
            try:
                snap = mesure(config)
                for message in alertes(snap, config):
                    core.notify(message)
            except Exception as e:
                print(f"[ressources] {type(e).__name__}: {e}")
            time.sleep(max(5, int(settings(config)["periode"])))

    _thread = threading.Thread(target=loop, daemon=True, name="ressources")
    _thread.start()
    return True
