"""Connecteurs vers l'extérieur : marées (api-maree.fr) et maison connectée (Home Assistant)."""
from __future__ import annotations

import datetime as dt
import difflib
import os

from .files import _norm
from .registry import runtime, tool

def habitual_ports() -> list[str]:
    value = runtime.config.get("port") or []
    if isinstance(value, str):
        value = [v for v in value.split(",")]
    return [str(v).strip() for v in value if str(v).strip()]


# --------------------------------------------------------------------------- marées
TIDE_API = "https://api-maree.fr"
DEMO_KEY = "0" * 32
_sites: list[dict] = []


def _tide_key() -> str:
    return os.environ.get("JARVIS_MAREE_CLE", "").strip() or DEMO_KEY


def _tide_get(path: str, **params) -> dict:
    import requests
    r = requests.get(f"{TIDE_API}{path}", params=params, timeout=20,
                     headers={"Authorization": f"Bearer {_tide_key()}"})
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200:
        raise RuntimeError(data.get("error") or f"réponse {r.status_code}")
    return data


def _site(port: str) -> dict:
    global _sites
    if not _sites:
        _sites = _tide_get("/sites")["sites"]
    wanted = _norm(port).replace("-", " ")
    names = {_norm(s["site_name"]).replace("-", " "): s for s in _sites}
    names.update({_norm(s["site_id"]).replace("-", " "): s for s in _sites})
    if wanted in names:
        return names[wanted]
    partial = [k for k in names if wanted in k or k in wanted]
    if partial:
        return names[min(partial, key=len)]
    close = difflib.get_close_matches(wanted, list(names), n=1, cutoff=0.7)
    if close:
        return names[close[0]]
    raise LookupError("port inconnu : " + port + ". Ports proches : "
                      + ", ".join(sorted({s["site_name"] for s in _sites if s["site_name"][:1].lower() == port[:1].lower()})[:12]))


@tool("marees",
      "Marées d'un port de la façade Manche-Atlantique : heures et hauteurs des basses mers et des pleines "
      "mers, avec les coefficients. Les hauteurs sont en mètres au-dessus du zéro des cartes, comme dans les "
      "annuaires de marée. Sans port indiqué, utilise son port habituel.",
      {"port": {"type": "string", "description": "Nom du port (optionnel s'il a un port habituel)."},
       "jour": {"type": "string", "description": "AAAA-MM-JJ, 'aujourd'hui' ou 'demain' (défaut : aujourd'hui)."},
       "jours": {"type": "integer", "description": "Nombre de jours à donner (défaut 1, maximum 7)."}})
def marees(port: str = "", jour: str = "", jours: int = 1) -> str:
    if not port.strip():
        usual = habitual_ports()
        if not usual:
            return "ERREUR : aucun port indiqué, et pas de port habituel réglé (ligne « port » de config.yaml)."
        if len(usual) > 1:                                  # plusieurs ports habituels : on les donne tous
            return "\n\n".join(marees(p, jour, jours) for p in usual)
        port = usual[0]
    port = port.strip()
    today = dt.date.today()
    key = _norm(jour)
    start = today + dt.timedelta(days=1) if key == "demain" else today if key in ("", "aujourd'hui", "aujourdhui") \
        else dt.date.fromisoformat(jour.strip())
    end = start + dt.timedelta(days=max(1, min(int(jours), 7)) - 1)
    try:
        site = _site(port)
        data = _tide_get("/tide-extrema", site=site["site_id"], tz="Europe/Paris",
                         **{"from": start.isoformat(), "to": end.isoformat()})
    except LookupError as e:
        return f"ERREUR : {e}"
    except RuntimeError as e:
        if "invalid_site" in str(e) or "key" in str(e).lower() or "401" in str(e) or "403" in str(e):
            return ("ERREUR : ce port demande une clé personnelle. Créer un compte gratuit sur api-maree.fr et "
                    "mettre la clé dans .env (JARVIS_MAREE_CLE). Sans clé, seuls quelques ports de démonstration "
                    "répondent (Brest, Saint-Malo, Cherbourg, Calais, Dunkerque, Bénodet…).")
        return f"ERREUR : service de marées : {e}"
    names = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    lines = [f"Marées à {data.get('site_name', site['site_name'])} (hauteurs au-dessus du zéro des cartes) :"]
    for day in data.get("data", []):
        d = dt.date.fromisoformat(day["date"])
        lines.append(f"{names[d.weekday()]} {d:%d/%m} :")
        for e in day.get("extrema", []):
            label = "basse mer" if e["type"] == "BM" else "pleine mer"
            coef = f", coefficient {e['coef']}" if e.get("coef") else ""
            lines.append(f"- {label} à {e['time'].replace(':', ' h ')} : {e['height']:.2f} m{coef}")
    lines.append("(Prévisions calculées, coefficients non officiels : ne pas s'en servir pour la navigation.)")
    return "\n".join(lines)


# --------------------------------------------------------------------------- maison connectée
def _ha() -> tuple[str, str]:
    return os.environ.get("JARVIS_HA_URL", "").rstrip("/"), os.environ.get("JARVIS_HA_TOKEN", "")


def _ha_call(method: str, path: str, payload: dict | None = None):
    import requests
    url, token = _ha()
    r = requests.request(method, f"{url}/api{path}", json=payload, timeout=15,
                         headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    if r.status_code == 401:
        raise RuntimeError("jeton Home Assistant refusé")
    if r.status_code >= 400:
        raise RuntimeError(f"Home Assistant a répondu {r.status_code} : {r.text[:150]}")
    return r.json() if r.text.strip() else None


HA_NOT_SET = ("ERREUR : la maison connectée n'est pas configurée. Il faut un Home Assistant sur le réseau, puis "
              "JARVIS_HA_URL (ex. http://homeassistant.local:8123) et JARVIS_HA_TOKEN (jeton d'accès longue "
              "durée) dans le fichier .env.")
KINDS = {"light": "lumière", "switch": "prise ou interrupteur", "media_player": "télé ou enceinte",
         "climate": "chauffage", "cover": "volet", "scene": "scène", "fan": "ventilateur", "lock": "serrure",
         "vacuum": "aspirateur", "remote": "télécommande", "script": "scénario", "sensor": "capteur",
         "binary_sensor": "détecteur", "camera": "caméra", "input_boolean": "interrupteur virtuel"}


def _entities() -> list[dict]:
    out = []
    for s in _ha_call("GET", "/states") or []:
        domain = s["entity_id"].split(".")[0]
        if domain in KINDS:
            out.append({"id": s["entity_id"], "domaine": domain, "etat": s.get("state", ""),
                        "nom": (s.get("attributes") or {}).get("friendly_name") or s["entity_id"],
                        "attributs": s.get("attributes") or {}})
    return out


def _entity(name: str, items: list[dict]) -> dict:
    wanted = _norm(name)
    exact = [e for e in items if _norm(e["nom"]) == wanted or e["id"] == name]
    partial = [e for e in items if wanted in _norm(e["nom"]) or wanted in e["id"]]
    found = exact or partial
    if not found:
        close = difflib.get_close_matches(wanted, [_norm(e["nom"]) for e in items], n=5, cutoff=0.5)
        raise LookupError(f"aucun appareil nommé « {name} ». Proches : {', '.join(close) or 'aucun'}")
    actionable = [e for e in found if e["domaine"] not in ("sensor", "binary_sensor")]
    return min(actionable or found, key=lambda e: len(e["nom"]))


ACTIONS = {"allumer": "turn_on", "eteindre": "turn_off", "basculer": "toggle", "ouvrir": "open_cover",
           "fermer": "close_cover", "lecture": "media_play", "pause": "media_pause", "suivant": "media_next_track",
           "precedent": "media_previous_track", "activer": "turn_on"}


@tool("maison",
      "Commande les objets connectés de la maison via Home Assistant : lumières, prises, volets, chauffage, "
      "télévision, enceintes, scènes. Actions : lister (les appareils, option 'appareil' pour filtrer par mot), "
      "etat (d'un appareil), allumer, eteindre, basculer, ouvrir, fermer, lecture, pause, suivant, precedent, "
      "activer (une scène ou un scénario), regler (valeur : luminosité en %, volume en %, température en °C, "
      "position de volet en %), chaine (met la télé sur une chaîne : valeur = numéro ou nom), source (change "
      "l'entrée de la télé : valeur = nom de la source).",
      {"action": {"type": "string", "enum": ["lister", "etat", "allumer", "eteindre", "basculer", "ouvrir",
                                              "fermer", "lecture", "pause", "suivant", "precedent", "activer",
                                              "regler", "chaine", "source"]},
       "appareil": {"type": "string", "description": "Nom de l'appareil tel qu'on le dit (« lampe du salon », « télé »)."},
       "valeur": {"type": "string"}}, ["action"])
def maison(action: str, appareil: str = "", valeur: str = "") -> str:
    if not all(_ha()):
        return HA_NOT_SET
    try:
        items = _entities()
        if action == "lister":
            word = _norm(appareil)
            shown = [e for e in items if e["domaine"] not in ("sensor", "binary_sensor") or word]
            shown = [e for e in shown if not word or word in _norm(e["nom"]) or word in _norm(KINDS[e["domaine"]])]
            return "\n".join(f"- {e['nom']} ({KINDS[e['domaine']]}) : {e['etat']}" for e in shown[:120]) \
                or "Aucun appareil trouvé."
        if not appareil:
            return "ERREUR : il faut le nom de l'appareil."
        e = _entity(appareil, items)
        domain, target = e["domaine"], {"entity_id": e["id"]}
        if action == "etat":
            extra = {k: v for k, v in e["attributs"].items()
                     if k in ("brightness", "temperature", "current_temperature", "volume_level", "source",
                              "media_title", "current_position", "unit_of_measurement")}
            return f"{e['nom']} : {e['etat']}" + (f" {extra}" if extra else "")
        if action in ACTIONS:
            service = ACTIONS[action]
            if action in ("allumer", "eteindre", "basculer") and domain == "cover":
                service = {"allumer": "open_cover", "eteindre": "close_cover", "basculer": "toggle"}[action]
            if domain == "scene" or (domain == "script" and action == "activer"):
                service = "turn_on"
            _ha_call("POST", f"/services/{domain}/{service}", target)
            return f"{e['nom']} : {action} envoyé."
        if action == "regler":
            number = float(str(valeur).replace("%", "").replace(",", ".").strip())
            if domain == "light":
                _ha_call("POST", "/services/light/turn_on", {**target, "brightness_pct": max(0, min(100, number))})
            elif domain == "media_player":
                _ha_call("POST", "/services/media_player/volume_set", {**target, "volume_level": max(0, min(100, number)) / 100})
            elif domain == "climate":
                _ha_call("POST", "/services/climate/set_temperature", {**target, "temperature": number})
            elif domain == "cover":
                _ha_call("POST", "/services/cover/set_cover_position", {**target, "position": max(0, min(100, number))})
            else:
                return f"ERREUR : je ne sais pas régler une valeur sur ce type d'appareil ({KINDS[domain]})."
            return f"{e['nom']} réglé sur {valeur}."
        if action == "chaine":
            if domain != "media_player":
                return f"ERREUR : {e['nom']} n'est pas une télévision."
            _ha_call("POST", "/services/media_player/play_media",
                     {**target, "media_content_type": "channel", "media_content_id": str(valeur).strip()})
            return f"{e['nom']} : chaîne {valeur} demandée."
        if action == "source":
            sources = e["attributs"].get("source_list") or []
            pick = next((s for s in sources if _norm(valeur) in _norm(s)), valeur)
            _ha_call("POST", "/services/media_player/select_source", {**target, "source": pick})
            return f"{e['nom']} : source {pick}."
        return f"ERREUR : action inconnue '{action}'."
    except LookupError as err:
        return f"ERREUR : {err}"
    except RuntimeError as err:
        return f"ERREUR : {err}"
