"""Encadrés « premium » (0.40) montrés dans la fenêtre d'aperçu, sans modèle : météo (jour et heures), agenda du
jour, tâches et rappels, état de la machine. Chaque outil affiche sa fiche et renvoie UNE phrase à dire.
Les données sont calculées ici ; le rendu est dans artefacts.html (RENDUS.meteo, agenda, taches, machine)."""
from __future__ import annotations

import datetime as dt
import re
import shutil
import time

from .. import artefacts
from .registry import runtime, tool

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]

# --------------------------------------------------------------------------- météo
WMO = {0: ("Ciel dégagé", "soleil"), 1: ("Plutôt dégagé", "soleil"), 2: ("Éclaircies", "eclaircie"),
       3: ("Couvert", "nuage"), 45: ("Brouillard", "brouillard"), 48: ("Brouillard givrant", "brouillard"),
       51: ("Bruine légère", "pluie"), 53: ("Bruine", "pluie"), 55: ("Bruine dense", "pluie"),
       56: ("Bruine verglaçante", "pluie"), 57: ("Bruine verglaçante", "pluie"),
       61: ("Pluie faible", "pluie"), 63: ("Pluie", "pluie"), 65: ("Forte pluie", "pluie"),
       66: ("Pluie verglaçante", "pluie"), 67: ("Pluie verglaçante", "pluie"),
       71: ("Neige faible", "neige"), 73: ("Neige", "neige"), 75: ("Forte neige", "neige"), 77: ("Grésil", "neige"),
       80: ("Averses", "averse"), 81: ("Averses", "averse"), 82: ("Fortes averses", "averse"),
       85: ("Averses de neige", "neige"), 86: ("Averses de neige", "neige"),
       95: ("Orage", "orage"), 96: ("Orage et grêle", "orage"), 99: ("Orage et grêle", "orage")}
_meteo_cache: dict = {}


def ciel(code) -> tuple[str, str]:
    try:
        return WMO.get(int(code), ("—", "nuage"))
    except (TypeError, ValueError):
        return ("—", "nuage")


def ville_par_defaut() -> str:
    """config.yaml (ville), sinon un fait retenu (« JB habite à Nantes »)."""
    v = str(runtime.config.get("ville") or "").strip()
    if v:
        return v
    try:
        from .extras import load_facts
        for f in reversed(load_facts()):
            m = re.search(r"\b(?:habite|vit|réside|reside|domicilié|domicilie)\s+(?:à|a|au|en)\s+([A-ZÉÈ][\w'\- ]{1,40}?)(?:[,.;]|$| \()",
                          f["texte"])
            if m:
                return m.group(1).strip()
    except Exception:
        pass
    return ""


def meteo_donnees(ville: str, quand: str = "aujourd'hui") -> dict:
    """Données de l'encadré météo (open-meteo, sans clé). Gardées 10 minutes par ville."""
    import requests
    k = ville.strip().lower()
    got = _meteo_cache.get(k)
    if got and time.time() - got["t"] < 600:
        raw, g = got["raw"], got["g"]
    else:
        geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                           params={"name": ville, "count": 1, "language": "fr"}, timeout=6).json()
        if not geo.get("results"):
            raise LookupError(f"ville introuvable : {ville}")
        g = geo["results"][0]
        raw = requests.get("https://api.open-meteo.com/v1/forecast", timeout=6, params={
            "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto", "forecast_days": 14,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m,is_day",
            "hourly": "temperature_2m,weather_code,precipitation_probability",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset"}).json()
        _meteo_cache[k] = {"t": time.time(), "raw": raw, "g": g}
    return meteo_depuis(raw, g, quand)


def jour_vise(quand: str, auj: dt.date) -> int:
    """0.45 : « demain », « après-demain », « samedi », « week-end » → nombre de jours d'ici là (0 : aujourd'hui)."""
    from ..direct import key
    q = key(quand)
    jour = next((i for i, j in enumerate(JOURS) if j in q.split()), None)
    n = (2 if "apres demain" in q else 1 if "demain" in q
         else max(0, 5 - auj.weekday()) if "week" in q      # déjà dedans : aujourd'hui
         else (jour - auj.weekday()) % 7 if jour is not None else None)
    if n is None:
        if q and not re.search(r"\b(?:aujourd hui|semaine|maintenant|matin|midi|soir|nuit|ce|cet)\b", q):
            try:                                            # « 2026-12-28 », donné par le modèle
                n = (dt.date.fromisoformat(quand.strip()) - auj).days
            except ValueError:
                n = -1
            if n < 0:
                raise LookupError(f"jour incompris : {quand}")
        return n or 0
    return n + 7 if "prochain" in q and n <= 1 else n       # « samedi prochain » dit un vendredi ou un samedi : l'autre


def meteo_depuis(raw: dict, g: dict, quand: str = "aujourd'hui", maintenant: dt.datetime | None = None) -> dict:
    cur, hourly, daily = raw.get("current") or {}, raw.get("hourly") or {}, raw.get("daily") or {}
    now = maintenant or dt.datetime.now()
    jour0 = jour_vise(quand, now.date())
    heures = []
    times = hourly.get("time") or []
    debut = (now.replace(minute=0, second=0, microsecond=0) if jour0 == 0
             else dt.datetime.combine(now.date() + dt.timedelta(days=jour0), dt.time(6)))
    for i, t in enumerate(times):
        when = dt.datetime.fromisoformat(t)
        if when < debut:
            continue
        if len(heures) >= 12:
            break
        if jour0 and when.hour % 2:
            continue
        lib, ico = ciel((hourly.get("weather_code") or [None])[i])
        heures.append({"h": f"{when.hour} h", "temp": round((hourly.get("temperature_2m") or [0])[i]),
                       "icone": ico, "pluie": (hourly.get("precipitation_probability") or [None])[i]})
    jours = []
    for i, d in enumerate(daily.get("time") or []):
        day = dt.date.fromisoformat(d)
        lib, ico = ciel((daily.get("weather_code") or [None])[i])
        jours.append({"jour": "Aujourd'hui" if day == now.date() else "Demain" if day == now.date() + dt.timedelta(days=1)
                      else JOURS[day.weekday()].capitalize(), "min": round(daily["temperature_2m_min"][i]),
                      "max": round(daily["temperature_2m_max"][i]), "icone": ico, "libelle": lib,
                      "pluie": (daily.get("precipitation_probability_max") or [None])[i]})
    j = jours[jour0] if len(jours) > jour0 else {}
    if not j and jour0:
        raise LookupError(f"pas de prévision pour {quand}")
    lib, ico = ciel(cur.get("weather_code"))
    nom = g.get("name", "")
    if jour0 == 0:
        principal = {"temp": round(cur.get("temperature_2m", 0)), "ressenti": round(cur.get("apparent_temperature", 0)),
                     "libelle": lib, "icone": ico, "vent": round(cur.get("wind_speed_10m", 0)),
                     "humidite": cur.get("relative_humidity_2m"), "nuit": not cur.get("is_day", 1)}
    else:
        principal = {"temp": j.get("max"), "ressenti": None, "libelle": j.get("libelle", ""), "icone": j.get("icone", "nuage"),
                     "vent": None, "humidite": None, "nuit": False}
    nb = 2 if "week" in quand.lower() and (now.weekday() + jour0) % 7 == 5 else 1           # samedi et dimanche
    return {"ville": nom, "region": g.get("admin1", ""), "quand": j.get("jour", quand).lower() if jour0 else "aujourd'hui",
            "principal": principal, "min": j.get("min"), "max": j.get("max"), "pluie": j.get("pluie"),
            "heures": heures, "jours": jours[:5], "suite": jours[jour0:jour0 + nb]}


def a_ville(nom: str) -> str:
    """« à Lyon », « au Havre », « aux Sables-d'Olonne »."""
    return "au " + nom[3:] if nom.startswith("Le ") else "aux " + nom[4:] if nom.startswith("Les ") else "à " + nom


def phrase_meteo(d: dict) -> str:
    p, ici = d["principal"], a_ville(d["ville"])
    if len(d.get("suite") or []) > 1:                       # week-end : les deux jours
        return f"{ici[0].upper() + ici[1:]}, " + " ; ".join(
            f"{x['jour'].lower()} {x['libelle'].lower()}, {x['min']} à {x['max']} degrés"
            + (f", {x['pluie']} % de risque de pluie" if (x.get("pluie") or 0) >= 40 else "") for x in d["suite"]) + "."
    if d["quand"] != "aujourd'hui":
        s = f"{d['quand'][:1].upper() + d['quand'][1:]} {ici} : {p['libelle'].lower()}, de {d['min']} à {d['max']} degrés"
    else:
        s = f"{ici[0].upper() + ici[1:]}, {p['temp']} degrés, {p['libelle'].lower()} ; entre {d['min']} et {d['max']} aujourd'hui"
    if d.get("pluie") is not None and d["pluie"] >= 40:
        s += f", {d['pluie']} % de risque de pluie"
    return s + "."


@tool("encadre_meteo",
      "Météo AFFICHÉE dans la fenêtre d'aperçu (maintenant, heure par heure, jours suivants) et dite en une phrase. "
      "Préfère-la à « meteo » quand il demande le temps qu'il fait.",
      {"ville": {"type": "string", "description": "Vide = sa ville (réglages ou mémoire)."},
       "quand": {"type": "string", "description": "aujourd'hui, demain, après-demain, un jour de la semaine, week-end ou semaine."}},
      court="Météo affichée et dite en une phrase : ville (vide = la sienne), quand (demain, samedi, week-end, semaine).")
def encadre_meteo(ville: str = "", quand: str = "aujourd'hui") -> str:
    ville = ville.strip() or ville_par_defaut()
    if not ville:
        return "ERREUR : je ne connais pas sa ville (réglage « ville » vide) : demande-la-lui."
    try:
        d = meteo_donnees(ville, quand)
    except LookupError as e:
        return f"ERREUR : {e}"
    moment = "maintenant" if d["quand"] == "aujourd'hui" else d["quand"]
    sous = f"{d['region']} · {moment}" if d["region"] else ""
    artefacts.montrer("meteo", f"Météo · {d['ville']}", d, sous_titre=sous, ident="meteo")
    if quand == "semaine":
        js = d["jours"][1:5]
        return "Les prochains jours : " + " ; ".join(f"{x['jour'].lower()} {x['libelle'].lower()}, {x['min']} à {x['max']}°"
                                                     for x in js) + "."
    return phrase_meteo(d)


# --------------------------------------------------------------------------- agenda
def agenda_donnees(quand: str = "aujourd'hui", today: dt.date | None = None) -> dict:
    from . import perso
    today = today or dt.date.today()
    start = today + dt.timedelta(days=1) if quand == "demain" else today
    end = start + dt.timedelta(days=6) if quand == "semaine" else start
    items = list(perso._read("agenda.json"))
    note = ""
    try:
        items += perso.external_events(start, end)
    except Exception as e:
        note = f"Agenda en ligne illisible ({type(e).__name__})."
    hits = sorted((e for e in items if start.isoformat() <= str(e.get("date", "")) <= end.isoformat()),
                  key=lambda e: (e["date"], e.get("heure") or ""))
    now = dt.datetime.now()
    out = []
    for e in hits:
        d = dt.date.fromisoformat(e["date"])
        passe = False
        if d == today and e.get("heure"):
            try:
                h, m = (int(x) for x in e["heure"].split(":")[:2])
                passe = (h, m) < (now.hour, now.minute)
            except ValueError:
                pass
        out.append({"titre": e.get("titre", ""), "heure": e.get("heure") or "", "lieu": e.get("lieu") or "",
                    "jour": f"{JOURS[d.weekday()]} {d.day}", "externe": bool(e.get("externe")), "passe": passe})
    titre = {"demain": "Demain", "semaine": "Les 7 prochains jours"}.get(quand, "Aujourd'hui")
    return {"titre": titre, "date": f"{JOURS[start.weekday()]} {start.day} {MOIS[start.month - 1]}",
            "items": out, "semaine": quand == "semaine", "note": note}


@tool("encadre_agenda", "Agenda AFFICHÉ dans la fenêtre d'aperçu (aujourd'hui, demain ou la semaine), dit en une phrase.",
      {"quand": {"type": "string", "enum": ["aujourd'hui", "demain", "semaine"]}})
def encadre_agenda(quand: str = "aujourd'hui") -> str:
    d = agenda_donnees(quand)
    artefacts.montrer("agenda", f"Agenda · {d['titre']}", d, sous_titre=d["date"], ident="agenda")
    a_venir = [x for x in d["items"] if not x["passe"]]
    quoi = {"demain": "demain", "semaine": "cette semaine"}.get(quand, "aujourd'hui")
    if not d["items"]:
        return f"Rien dans ton agenda {quoi}."
    if not a_venir:
        return f"Plus rien {quoi} : tes {len(d['items'])} rendez-vous sont passés."
    x = a_venir[0]
    first = f"{x['titre']}" + (f" à {x['heure'].replace(':', ' h ')}" if x["heure"] else "")
    return (f"{len(a_venir)} rendez-vous {quoi}" + (f", le premier : {first}." if len(a_venir) > 1 else f" : {first}."))


# --------------------------------------------------------------------------- tâches et rappels
def taches_donnees(now: dt.datetime | None = None) -> dict:
    from . import extras, pc
    now = now or dt.datetime.now()
    taches = [{"texte": t.get("texte", ""), "fait": bool(t.get("fait")), "date": t.get("date", "")}
              for t in pc._load_tasks() if isinstance(t, dict)]
    rappels = []
    for when, msg, timer in sorted(extras._timers, key=lambda x: x[0]):
        if when <= now or not timer.is_alive():
            continue
        reste = int((when - now).total_seconds())
        rappels.append({"message": msg, "heure": f"{when:%H:%M}", "jour": "" if when.date() == now.date() else f"{when:%d/%m}",
                        "reste": _reste(reste), "secondes": reste})
    a_faire = [t for t in taches if not t["fait"]]
    return {"taches": a_faire[:20], "faites": len(taches) - len(a_faire), "rappels": rappels[:12],
            "total": len(a_faire)}


def _reste(s: int) -> str:
    if s < 60:
        return f"dans {s} s"
    if s < 3600:
        return f"dans {s // 60} min"
    h, m = divmod(s // 60, 60)
    return f"dans {h} h {m:02d}" if m else f"dans {h} h"


@tool("encadre_taches", "Tâches à faire et rappels en attente, AFFICHÉS dans la fenêtre d'aperçu, résumés en une phrase.")
def encadre_taches() -> str:
    d = taches_donnees()
    artefacts.montrer("taches", "Tâches et rappels", d, sous_titre=f"{d['total']} à faire · {len(d['rappels'])} rappel(s)",
                      ident="taches")
    parts = []
    if d["taches"]:
        parts.append(f"{d['total']} tâche" + ("s" if d["total"] > 1 else "") + f" à faire, dont {d['taches'][0]['texte']}"
                     if d["total"] > 1 else f"une tâche : {d['taches'][0]['texte']}")
    if d["rappels"]:
        r = d["rappels"][0]
        parts.append(f"prochain rappel à {r['heure'].replace(':', ' h ')}")
    return (", ".join(parts) + ".").capitalize() if parts else "Rien à faire et aucun rappel en attente."


# --------------------------------------------------------------------------- machine
def _qui(nom: str, cmd: str) -> str:
    """Nom lisible d'un processus : à qui appartient cette mémoire ?"""
    n, c = nom.lower(), cmd.lower()
    if "llama-server" in n or n.startswith("ollama"):
        return "Modèle local (Ollama)"
    if "comfyui" in c or "comfy-desktop" in c:
        port = re.search(r"--port\s+(\d+)", c)
        return "ComfyUI" + (" (celui de Jarvis)" if port and port.group(1) == "8189" else "")
    if "comfystudio" in c:
        return "Studio"
    if "-m jarvis" in c or "jarvis.apercu" in c or "tts_serveur" in c:
        return "Jarvis (voix, écoute)"
    if n.startswith("claude"):
        return "Claude"
    if n.startswith(("chrome", "msedge", "firefox", "brave")):
        return "Navigateur"
    if n in ("dwm.exe", "explorer.exe", "memcompression", "system", "registry", "csrss.exe", "svchost.exe"):
        return "Windows"
    return re.sub(r"\.exe$", "", nom, flags=re.I)


def _vram_par_pid() -> dict[int, int]:
    """Mémoire de la carte graphique par processus (octets), lue dans les compteurs de Windows : nvidia-smi ne la
    donne pas sous Windows (pilote WDDM). Vide hors Windows ou si les compteurs manquent."""
    out: dict[int, int] = {}
    try:
        import win32pdh
        chemins = win32pdh.ExpandCounterPath(r"\GPU Process Memory(*)\Dedicated Usage")
        q = win32pdh.OpenQuery()
        try:
            hs = [(p, win32pdh.AddCounter(q, p)) for p in chemins]
            win32pdh.CollectQueryData(q)
            for p, h in hs:
                m = re.search(r"pid_(\d+)_", p)
                if not m:
                    continue
                try:
                    v = int(win32pdh.GetFormattedCounterValue(h, win32pdh.PDH_FMT_LARGE)[1])
                except Exception:
                    continue
                out[int(m.group(1))] = out.get(int(m.group(1)), 0) + v
        finally:
            win32pdh.CloseQuery(q)
    except Exception:
        pass
    return out


def processus_memoire(nb: int = 6, ram: bool = True) -> dict:
    """Qui occupe la mémoire vive et la carte graphique, regroupé par programme (ComfyUI, modèle local, Jarvis…).
    ram=False : la carte graphique seule (0,2 s ; parcourir tous les processus pour la mémoire vive prend 1 à 2 s)."""
    try:
        import psutil
    except ImportError:
        return {"ram": [], "vram": []}
    vram = _vram_par_pid()
    ram_g: dict[str, int] = {}
    vram_g: dict[str, int] = {}
    if ram:
        procs = psutil.process_iter(["pid", "name", "memory_info"])
    else:
        procs = []
        for pid, v in vram.items():
            if v >= 64 * 2**20:
                try:
                    pr = psutil.Process(pid)
                    pr.info = {"pid": pid, "name": pr.name(), "memory_info": None}
                    procs.append(pr)
                except Exception:
                    pass
    for p in procs:
        try:
            nom = p.info["name"] or "?"
            rss = p.info["memory_info"].rss if p.info["memory_info"] else 0
            v = vram.get(p.info["pid"], 0)
            if rss < 150 * 2**20 and v < 100 * 2**20:
                continue                                    # les petits ne comptent pas
            cmd = ""
            if nom.lower().startswith("python"):            # seul un Python a besoin de sa ligne de commande (lent)
                try:
                    cmd = " ".join(p.cmdline())
                except Exception:
                    pass
            qui = _qui(nom, cmd)
            ram_g[qui] = ram_g.get(qui, 0) + rss
            if v >= 64 * 2**20:
                vram_g[qui] = vram_g.get(qui, 0) + v
        except Exception:
            continue
    fmt = lambda b: f"{b / 2**30:.1f} Go".replace(".", ",")        # noqa: E731
    top = lambda g: [{"nom": k, "taille": v, "txt": fmt(v)} for k, v in sorted(g.items(), key=lambda x: -x[1])[:nb]]  # noqa: E731
    return {"ram": top(ram_g), "vram": top(vram_g)}


def machine_donnees(snap: dict | None = None) -> dict:
    from .. import ressources
    cfg = runtime.config or {}
    if snap is None:
        snap = ressources.snapshot(cfg, comfyui=True) if cfg else {"ram": ressources.ram(), "cartes": ressources.cartes(),
                                                                   "modeles": [], "comfyui": None}
    try:
        import psutil
        cpu = psutil.cpu_percent(interval=0.15)
    except Exception:
        cpu = None
    try:
        u = shutil.disk_usage("C:\\" if shutil.os.name == "nt" else "/")
        disque = {"total": u.total, "libre": u.free, "pct": round(100 * (u.total - u.free) / u.total, 1),
                  "libre_txt": artefacts.taille(u.free), "total_txt": artefacts.taille(u.total)}
    except OSError:
        disque = None
    ram = snap.get("ram") or {}
    gpu = (snap.get("cartes") or [None])[0]
    modeles = [{"nom": m["nom"], "taille_txt": artefacts.taille(m.get("taille") or 0),
                "carte_pct": round(100 * (m.get("carte") or 0) / m["taille"]) if m.get("taille") else 0}
               for m in snap.get("modeles") or []]
    comfy = snap.get("comfyui")
    mode = str((cfg.get("cerveau") or {}).get("fournisseur") or "")
    return {"ram": {"pct": ram.get("pct"), "utilise_txt": f"{(ram.get('utilise') or 0) / 1024:.1f} Go".replace(".", ","),
                    "total_txt": f"{(ram.get('total') or 0) / 1024:.0f} Go", "jarvis_txt": f"{(ram.get('jarvis') or 0) / 1024:.1f} Go".replace(".", ",")},
            "gpu": None if not gpu else {"nom": gpu["nom"], "pct": gpu["pct"], "charge": gpu.get("charge"),
                                         "temperature": gpu.get("temperature"),
                                         "utilise_txt": f"{gpu['utilise'] / 1024:.1f} Go".replace(".", ","),
                                         "total_txt": f"{gpu['total'] / 1024:.0f} Go"},
            "cpu": cpu, "disque": disque, "modeles": modeles, "qui": processus_memoire(ram=False),
            "comfy": None if comfy is None else {"en_cours": comfy.get("en_cours", 0), "en_attente": comfy.get("en_attente", 0)},
            "mode": {"forfait": "Claude (forfait)", "ollama": "Local", "mixte": "Mixte"}.get(mode, mode or "—")}


# 0.44 rendu premium : processus regroupés par programme, avec leurs numéros, pour l'arrêt depuis l'encadré
PROTEGES = {"system", "system idle process", "registry", "memcompression", "memory compression", "smss.exe", "csrss.exe",
            "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "lsaiso.exe", "svchost.exe", "dwm.exe",
            "explorer.exe", "fontdrvhost.exe", "sihost.exe", "ctfmon.exe", "audiodg.exe", "spoolsv.exe",
            "searchindexer.exe", "msmpeng.exe", "nissrv.exe", "securityhealthservice.exe", "taskhostw.exe",
            "runtimebroker.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "searchhost.exe",
            "textinputhost.exe", "applicationframehost.exe", "conhost.exe", "dllhost.exe", "wudfhost.exe",
            "lockapp.exe", "smartscreen.exe", "secure system", "vmmem", "vmmemwsl", "nvcontainer.exe",
            "nvdisplay.container.exe", "igfxem.exe", "wmiprvse.exe"}
WEBVIEW = "Fenêtres web des applis"            # msedgewebview2 : partagé par Claude, l'encadré de Jarvis, les widgets


def _qui2(nom: str, cmd: str) -> str:
    return WEBVIEW if nom.lower().startswith("msedgewebview2") else _qui(nom, cmd)


def _jarvis_pids() -> set[int]:
    """Jarvis lui-même : ce processus, ses parents Python et tous ses enfants (encadré, voix, ComfyUI de Jarvis non)."""
    try:
        import psutil
        moi = psutil.Process()
        out = {moi.pid} | {c.pid for c in moi.children(recursive=True)}
        for par in moi.parents():
            if par.name().lower().startswith(("python", "pythonw")):
                out.add(par.pid)
        return out
    except Exception:
        import os as _os
        return {_os.getpid()}


def _protege(nom: str, qui: str, pid: int, user: str, jarvis: set[int]) -> str:
    """Raison de refuser l'arrêt (vide : arrêt permis)."""
    n = nom.lower()
    if pid in jarvis or qui.startswith("Jarvis"):
        return "Jarvis lui-même"
    if qui == WEBVIEW:
        return "Partagé par plusieurs applis (Claude, l'encadré de Jarvis…)"
    if pid <= 4 or n in PROTEGES or qui == "Windows":
        return "Processus de Windows"
    if user and any(k in user.upper() for k in ("SYSTEM", "SERVICE LOCAL", "LOCAL SERVICE", "NETWORK SERVICE",
                                                 "SERVICE RÉSEAU", "AUTORITE NT", "AUTORITÉ NT", "NT AUTHORITY")):
        return "Processus système"
    return ""


def processus_detail(nb: int = 7, ram: bool = True) -> dict:
    """Comme processus_memoire, mais chaque groupe porte ses numéros de processus et s'il est protégé.
    {"ram": [{cle, nom, taille, txt, nb, pids, protege, raison}], "vram": [...]} triés du plus gros au plus petit."""
    try:
        import psutil
    except ImportError:
        return {"ram": [], "vram": []}
    vram = _vram_par_pid()
    jarvis = _jarvis_pids()
    groupes: dict[str, dict] = {}
    if ram:
        procs = psutil.process_iter(["pid", "name", "memory_info", "username"])
    else:
        procs = []
        for pid, v in vram.items():
            if v >= 64 * 2**20:
                try:
                    pr = psutil.Process(pid)
                    pr.info = {"pid": pid, "name": pr.name(), "memory_info": None, "username": ""}
                    procs.append(pr)
                except Exception:
                    pass
    for p in procs:
        try:
            pid, nom = p.info["pid"], p.info["name"] or "?"
            rss = p.info["memory_info"].rss if p.info["memory_info"] else 0
            v = vram.get(pid, 0)
            if rss < 40 * 2**20 and v < 64 * 2**20:
                continue
            cmd = ""
            if nom.lower().startswith("python"):
                try:
                    cmd = " ".join(p.cmdline())
                except Exception:
                    pass
            qui = _qui2(nom, cmd)
            g = groupes.setdefault(qui, {"nom": qui, "ram": 0, "vram": 0, "pids": [], "raison": "", "exe": set()})
            g["ram"] += rss
            g["vram"] += v if v >= 64 * 2**20 else 0
            g["pids"].append(pid)
            g["exe"].add(nom)
            r = _protege(nom, qui, pid, str(p.info.get("username") or ""), jarvis)
            if r and not g["raison"]:
                g["raison"] = r
        except Exception:
            continue
    fmt = lambda b: f"{b / 2**30:.1f} Go".replace(".", ",") if b >= 2**30 else f"{b / 2**20:.0f} Mo"   # noqa: E731

    def top(cle: str, seuil: int) -> list[dict]:
        rows = sorted((g for g in groupes.values() if g[cle] >= seuil), key=lambda g: -g[cle])[:nb]
        return [{"cle": g["nom"], "nom": g["nom"], "taille": g[cle], "txt": fmt(g[cle]), "nb": len(g["pids"]),
                 "pids": g["pids"][:200], "protege": bool(g["raison"]), "raison": g["raison"],
                 "detail": ", ".join(sorted(g["exe"]))[:120]} for g in rows]
    return {"ram": top("ram", 150 * 2**20) if ram else [], "vram": top("vram", 100 * 2**20)}


def memoire_donnees(complet: bool = False, snap: dict | None = None) -> dict:
    """Données de l'encadré « memoire » : jauges RAM et carte graphique, processus triés (avec l'arrêt)."""
    d = machine_donnees(snap)
    procs = processus_detail(ram=complet)
    ram_tot = None
    try:
        import psutil
        ram_tot = psutil.virtual_memory().total
    except Exception:
        pass
    vram_tot = None
    if d["gpu"]:
        try:
            vram_tot = float(d["gpu"]["total_txt"].split()[0].replace(",", ".")) * 2**30
        except ValueError:
            pass
    for x in procs["ram"]:
        x["pct"] = round(100 * x["taille"] / ram_tot, 1) if ram_tot else None
    for x in procs["vram"]:
        x["pct"] = round(100 * x["taille"] / vram_tot, 1) if vram_tot else None
    return {"ram": d["ram"], "gpu": d["gpu"], "cpu": d["cpu"], "disque": d["disque"], "mode": d["mode"],
            "modele": d["modeles"][0]["nom"] if d["modeles"] else "", "comfy": d["comfy"],
            "procs_ram": procs["ram"] if complet else None, "procs_vram": procs["vram"], "complet": complet}


def _montrer_memoire(d: dict) -> None:
    artefacts.montrer("memoire", "Mémoire de la machine", d, sous_titre=f"Cerveau : {d['mode']}", ident="machine")


def arreter_processus(donnees: dict) -> dict:
    """Clic sur ✕ puis « Arrêter » dans l'encadré : arrête le programme (tous ses processus), jamais Windows ni
    Jarvis. Les numéros sont relus maintenant (rien n'est pris tel quel de la page)."""
    import psutil
    cle = str((donnees or {}).get("cle") or "")
    if not cle:
        return {"ok": False, "message": "Quel programme ?"}
    jarvis = _jarvis_pids()
    cibles, refus = [], ""
    for p in psutil.process_iter(["pid", "name", "username"]):
        try:
            nom = p.info["name"] or "?"
            cmd = ""
            if nom.lower().startswith("python"):
                try:
                    cmd = " ".join(p.cmdline())
                except Exception:
                    pass
            if _qui2(nom, cmd) != cle:
                continue
            r = _protege(nom, cle, p.info["pid"], str(p.info.get("username") or ""), jarvis)
            if r:
                refus = r
                continue
            cibles.append(p)
        except Exception:
            continue
    if refus and not cibles:
        return {"ok": False, "message": f"Refusé : {cle} est protégé ({refus.lower()})."}
    if not cibles:
        return {"ok": False, "message": f"{cle} ne tourne plus."}
    libere = 0
    for p in cibles:
        try:
            libere += p.memory_info().rss
            p.terminate()
        except Exception:
            pass
    _, vivants = psutil.wait_procs(cibles, timeout=3)
    for p in vivants:
        try:
            p.kill()
        except Exception:
            pass
    _, vivants = psutil.wait_procs(vivants, timeout=2)
    try:
        from ..core import journal as _journal
        _journal("arrêt", f"{cle} arrêté depuis l'encadré ({len(cibles)} processus)")
    except Exception:
        pass

    def rafraichir() -> None:
        time.sleep(1.2)
        try:
            _montrer_memoire(memoire_donnees(complet=True))
        except Exception as e:
            print(f"[machine] {type(e).__name__}: {e}")
    import threading
    threading.Thread(target=rafraichir, daemon=True).start()
    if vivants:
        return {"ok": False, "message": f"{cle} résiste ({len(vivants)} processus encore là)."}
    return {"ok": True, "message": f"{cle} arrêté · {artefacts.taille(libere)} rendus."}


artefacts.actions["machine_arreter"] = arreter_processus


@tool("encadre_machine", "État de la machine AFFICHÉ dans la fenêtre d'aperçu : mémoire vive et carte graphique en "
      "barres, programmes qui consomment le plus (on peut en arrêter un d'un clic), processeur, disque, modèle en "
      "mémoire, ComfyUI, mode du cerveau. Dit en une phrase.")
def encadre_machine() -> str:
    d = memoire_donnees(complet=False)
    _montrer_memoire(d)

    def completer() -> None:                            # la mémoire vive par programme arrive une seconde après
        try:
            _montrer_memoire(memoire_donnees(complet=True))
        except Exception as e:
            print(f"[machine] {type(e).__name__}: {e}")
    import threading
    threading.Thread(target=completer, daemon=True).start()
    s = f"Mémoire vive à {d['ram']['pct']:.0f} %" if d["ram"]["pct"] is not None else "Mémoire vive inconnue"
    if d["gpu"]:
        s += f", carte graphique à {d['gpu']['pct']:.0f} %"
    if d["modele"]:
        s += f", {d['modele']} chargé"
    if d.get("procs_vram"):
        s += ". Sur la carte : " + ", ".join(f"{x['nom']} {x['txt']}" for x in d["procs_vram"][:3])
    else:
        s += ", ComfyUI " + ("fermé" if d["comfy"] is None else "ouvert")
    return s + "."
