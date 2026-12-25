"""Alertes à seuils, réglables : forfait Claude (semaine, 5 h), espace disque, mails suivis, carte graphique.

Chaque alerte est annoncée UNE fois par franchissement (une phrase courte à la voix, la notification de
l'interface et un petit encadré), puis réarmée quand la valeur repasse de l'autre côté du seuil. L'état des
seuils franchis est gardé dans data/alertes.json : un redémarrage ne fait pas répéter une alerte.

Usage du forfait Claude : lu sur l'adresse que Claude Code utilise pour sa commande /usage
(https://api.anthropic.com/api/oauth/usage), avec le jeton de connexion déjà rangé sur le PC par la connexion
Claude (~/.claude/.credentials.json). Ce n'est pas l'API payante : la lecture ne consomme rien. Le jeton n'est
jamais renouvelé ici (Claude Code s'en charge), jamais affiché ni écrit dans un journal.

Réglages : section `alertes` de config.yaml, à la voix (« préviens-moi à 50 % de ma limite Claude ») ou dans
l'encadré des alertes (« montre mes alertes »)."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from . import config as _config

D = {
    "actif": True,
    "periode": 300,                         # secondes entre deux tours de mesure
    "voix": True,                           # dire l'alerte (sinon seulement la notification et l'encadré)
    "encadre": True,                        # petit encadré dans la fenêtre d'aperçu
    "bulle": False,                         # en plus, une bulle de notification Windows
    "silence": "22:30-08:00",               # pas de voix la nuit : l'alerte attend la fin du silence ("" = jamais)
    "claude_semaine": [25, 50, 75, 90],     # % de la limite hebdomadaire du forfait Claude
    "claude_5h": [],                        # % de la limite des 5 heures (option, ex. [80, 95])
    "disque_go": [50, 20, 10],              # Go libres restants, par disque
    "disques": [],                          # vide = tous les disques fixes ; sinon ex. ["C:", "D:"]
    "mails_suivis": True,                   # une fois par jour : « tu as 3 mails suivis sans réponse »
    "mails_heure": "09:30",
    "mails_jours": 2,                       # ancienneté minimale (jours) d'un mail suivi pour être compté
    "carte_temperature": 85,                # °C de la carte graphique (0 = coupé)
}
NOMS = {"claude_semaine": "limite Claude de la semaine", "claude_5h": "limite Claude des 5 heures",
        "disque_go": "espace disque libre", "carte_temperature": "température de la carte graphique",
        "mails_suivis": "mails suivis sans réponse"}
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]

_lock = threading.RLock()
_cache: dict = {"usage": None, "t": 0.0, "indispo": "", "indispo_t": 0.0}
_attente: list = []                         # alertes retenues pendant le silence de nuit
_thread: threading.Thread | None = None
_core = None


class Indisponible(Exception):
    """L'usage du forfait Claude ne peut pas être lu (raison claire dans le message)."""


def settings(config: dict | None = None) -> dict:
    if config is None:
        from .tools.registry import runtime
        config = runtime.config or {}
    return {**D, **(config.get("alertes") or {})}


# --------------------------------------------------------------------------- état persistant
def _path() -> Path:
    return _config.DATA / "alertes.json"


def _load() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(state: dict) -> None:
    try:
        _path().parent.mkdir(parents=True, exist_ok=True)
        _path().write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def franchir(cle: str, valeur: float, seuils: list, sens: str = "monte", marge: float = 2.0,
             state: dict | None = None) -> float | None:
    """Le seuil nouvellement franchi à annoncer (le plus fort), ou None. Réarme les seuils quittés.
    sens « monte » : franchi quand valeur >= seuil (usage %) ; « descend » : quand valeur <= seuil (Go libres)."""
    with _lock:
        st = _load() if state is None else state
        fr = st.setdefault("franchis", {})
        avant = set(float(x) for x in fr.get(cle, []))
        seuils = sorted({float(s) for s in seuils or []})
        if sens == "monte":
            gardes = {t for t in avant if t in seuils and valeur >= t - marge}
            atteints = {t for t in seuils if valeur >= t}
        else:
            gardes = {t for t in avant if t in seuils and valeur <= t + marge}
            atteints = {t for t in seuils if valeur <= t}
        nouveaux = atteints - gardes
        fr[cle] = sorted(gardes | atteints)
        if state is None:
            _save(st)
        if not nouveaux:
            return None
        return max(nouveaux) if sens == "monte" else min(nouveaux)


# --------------------------------------------------------------------------- forfait Claude
def _jeton() -> str:
    """Le jeton de connexion Claude déjà présent sur le PC (jamais affiché)."""
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        oauth = json.loads((base / ".credentials.json").read_text(encoding="utf-8")).get("claudeAiOauth") or {}
        if oauth.get("accessToken") and float(oauth.get("expiresAt") or 0) / 1000 > time.time() + 60:
            return str(oauth["accessToken"])
        if oauth.get("accessToken"):
            raise Indisponible("la connexion Claude du PC est à renouveler : elle le sera dès que Claude servira")
    except (OSError, ValueError):
        pass
    return os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")


def _fin(iso: str | None) -> str:
    """« jeudi 19 h » : quand la limite repart à zéro."""
    if not iso:
        return ""
    try:
        import datetime as dt
        d = dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone()
        now = dt.datetime.now().astimezone()
        heure = f"{d.hour} h" + (f" {d.minute:02d}" if d.minute else "")
        if d.date() == now.date():
            return f"aujourd'hui {heure}"
        if (d.date() - now.date()).days == 1:
            return f"demain {heure}"
        return f"{JOURS[d.weekday()]} {heure}"
    except (ValueError, TypeError):
        return ""


def lire_usage(reponse: dict) -> dict:
    """Réponse de /api/oauth/usage → {semaine, semaine_fin, cinq_heures, cinq_heures_fin} (en %)."""
    def part(key: str):
        d = reponse.get(key) or {}
        u = d.get("utilization")
        return (float(u) if u is not None else None), d.get("resets_at")
    s, sf = part("seven_day")
    c, cf = part("five_hour")
    return {"semaine": s, "semaine_fin": sf, "cinq_heures": c, "cinq_heures_fin": cf}


def usage_claude(force: bool = False, url: str = USAGE_URL) -> dict:
    """Usage du forfait Claude (cache de 4 min). Lève Indisponible avec une raison claire."""
    import urllib.error
    import urllib.request
    now = time.time()
    if not force and _cache["usage"] is not None and now - _cache["t"] < 240:
        return _cache["usage"]
    if not force and _cache["indispo"] and now - _cache["indispo_t"] < 1800:
        raise Indisponible(_cache["indispo"])
    try:
        token = _jeton()
        if not token:
            raise Indisponible("Claude n'est pas connecté sur ce PC (lance Connexion-Claude.bat)")
        req = urllib.request.Request(url, headers={
            "Authorization": "Bearer " + token, "anthropic-beta": "oauth-2025-04-20",
            "Content-Type": "application/json", "User-Agent": "jarvis-alertes"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            code = e.code
            raise Indisponible("la connexion Claude a expiré ou ne donne pas accès à l'usage" if code in (401, 403)
                               else f"le service d'usage de Claude répond {code}") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise Indisponible("pas de réponse du service d'usage de Claude (Internet ?)") from None
        usage = lire_usage(data)
        if usage["semaine"] is None and usage["cinq_heures"] is None:
            raise Indisponible("l'usage du forfait n'est pas fourni pour ce compte")
    except Indisponible as e:
        _cache.update(indispo=str(e), indispo_t=now)
        raise
    _cache.update(usage=usage, t=now, indispo="")
    return usage


# --------------------------------------------------------------------------- mesures
def disques(s: dict) -> list[dict]:
    import psutil
    out, voulus = [], [d.upper().rstrip("\\/") for d in s.get("disques") or []]
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        lettre = part.device.rstrip("\\/").upper()
        if voulus and lettre not in voulus:
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        if u.total < 8 * 2**30:
            continue                                    # clés USB minuscules : pas d'alerte
        out.append({"disque": lettre, "libre_go": u.free / 2**30, "total_go": u.total / 2**30})
    return out


def _temperature() -> float | None:
    try:
        from . import ressources
        cartes = ressources.cartes()
        return cartes[0].get("temperature") if cartes else None
    except Exception:
        return None


def _go(x: float) -> str:
    return f"{x:.0f}" if x >= 10 else f"{x:.1f}".replace(".", ",")


def tour(s: dict, mesures: dict, state: dict | None = None) -> list[dict]:
    """Les alertes de ce tour : [{cle, message, donnees}]. `mesures` : claude, disques, temperature."""
    out = []
    u = mesures.get("claude") or {}
    if u.get("semaine") is not None and s["claude_semaine"]:
        t = franchir("claude_semaine", u["semaine"], s["claude_semaine"], "monte", 3, state)
        if t is not None:
            reste, quand = 100 - u["semaine"], _fin(u.get("semaine_fin"))
            msg = (f"Ton forfait Claude est à {t:.0f} % de la limite de la semaine." if t <= 50 else
                   f"Il ne te reste que {max(0, reste):.0f} % de ta limite Claude de la semaine.")
            if t >= 75 and quand:
                msg += f" Remise à zéro {quand}."
            out.append({"cle": "claude_semaine", "message": msg,
                        "donnees": {"jauge": u["semaine"], "unite": "%", "legende": "forfait Claude · semaine",
                                    "detail": f"remise à zéro {quand}" if quand else ""}})
    if u.get("cinq_heures") is not None and s["claude_5h"]:
        t = franchir("claude_5h", u["cinq_heures"], s["claude_5h"], "monte", 5, state)
        if t is not None:
            quand = _fin(u.get("cinq_heures_fin"))
            out.append({"cle": "claude_5h",
                        "message": f"Tu as utilisé {t:.0f} % de ta limite Claude des 5 heures"
                                   + (f", remise à zéro {quand}." if quand else "."),
                        "donnees": {"jauge": u["cinq_heures"], "unite": "%", "legende": "forfait Claude · 5 heures",
                                    "detail": f"remise à zéro {quand}" if quand else ""}})
    for d in mesures.get("disques") or []:
        t = franchir(f"disque_{d['disque']}", d["libre_go"], s["disque_go"], "descend", 2, state)
        if t is not None:
            out.append({"cle": f"disque_{d['disque']}",
                        "message": f"Il ne reste que {_go(d['libre_go'])} Go libres sur le disque {d['disque'][0]}.",
                        "donnees": {"jauge": 100 - d["libre_go"] / max(d["total_go"], 1) * 100, "unite": "%",
                                    "legende": f"disque {d['disque']} occupé",
                                    "detail": f"{_go(d['libre_go'])} Go libres sur {_go(d['total_go'])} Go"}})
    temp = mesures.get("temperature")
    if temp is not None and s["carte_temperature"]:
        t = franchir("carte_temperature", temp, [s["carte_temperature"]], "monte", 6, state)
        if t is not None:
            out.append({"cle": "carte_temperature",
                        "message": f"La carte graphique chauffe : {temp:.0f} degrés.",
                        "donnees": {"jauge": min(100, temp), "unite": "°C", "legende": "carte graphique"}})
    return out


def _silence(s: dict, now: float | None = None) -> bool:
    m = re.fullmatch(r"\s*(\d{1,2})[:h](\d{2})\s*-\s*(\d{1,2})[:h](\d{2})\s*", str(s.get("silence") or ""))
    if not m:
        return False
    t = time.localtime(now or time.time())
    cur = t.tm_hour * 60 + t.tm_min
    a, b = int(m[1]) * 60 + int(m[2]), int(m[3]) * 60 + int(m[4])
    return a <= cur < b if a < b else (cur >= a or cur < b)


# --------------------------------------------------------------------------- annonce
def annoncer(message: str, donnees: dict | None = None, cle: str = "", s: dict | None = None) -> None:
    """Annonce une alerte (aussi utilisable par les autres modules : tâche longue finie…)."""
    s = s or settings()
    if s["encadre"]:
        try:
            from . import artefacts
            artefacts.montrer("alerte", "Alerte", {"message": message, "cle": cle, **(donnees or {})},
                              time.strftime("%H:%M"), ident="alerte")
        except Exception as e:
            print(f"[alertes] encadré : {type(e).__name__}: {e}")
    if s["bulle"]:
        try:
            from .tools import execute
            execute("notification", {"titre": "Jarvis", "message": message})
        except Exception:
            pass
    core = _core
    if core is None:
        from .tools.registry import runtime
        core = runtime.core
    if core is None:
        print(f"[alerte] {message}")
        return
    if s["voix"] and _silence(s):
        _attente.append(message)                        # dite au réveil ; affichée tout de suite
        try:
            core.emit("notification", message)
        except Exception:
            pass
        return
    if s["voix"]:
        core.notify(message)
    else:
        try:
            core.emit("notification", message)
        except Exception:
            pass


def _mails_du_jour(s: dict, state: dict) -> str | None:
    """Une fois par jour, après l'heure réglée : « tu as 3 mails suivis sans réponse »."""
    if not s["mails_suivis"]:
        return None
    today = time.strftime("%Y-%m-%d")
    if state.get("mails_jour") == today:
        return None
    m = re.fullmatch(r"(\d{1,2})[:h](\d{2})", str(s["mails_heure"]).strip())
    if m and time.localtime().tm_hour * 60 + time.localtime().tm_min < int(m[1]) * 60 + int(m[2]):
        return None
    from .tools import mail
    if not all(mail._creds()):
        return None                                     # pas connecté : silence (le guide est donné à la demande)
    state["mails_jour"] = today
    try:
        n = len(mail.suivis_sans_reponse(int(s["mails_jours"]), limite=30))
    except Exception as e:
        print(f"[alertes] mails : {type(e).__name__}")
        return None
    if not n:
        return None
    return (f"Tu as {n} mail{'s' if n > 1 else ''} suivi{'s' if n > 1 else ''} sans réponse. "
            "Dis « montre mes mails suivis » pour que je te propose des réponses.")


def mesurer(s: dict) -> dict:
    out: dict = {}
    if s["claude_semaine"] or s["claude_5h"]:
        try:
            out["claude"] = usage_claude()
        except Indisponible as e:
            out["claude_indispo"] = str(e)
    try:
        out["disques"] = disques(s)
    except Exception:
        out["disques"] = []
    if s["carte_temperature"]:
        out["temperature"] = _temperature()
    return out


def un_tour(config: dict | None = None) -> list[str]:
    """Un tour complet (mesure, seuils, annonces). Renvoie les messages annoncés."""
    s = settings(config)
    if not s["actif"]:
        return []
    said = []
    if _attente and not _silence(s):
        for msg in list(_attente):
            _attente.remove(msg)
            annoncer(msg, s=s)
            said.append(msg)
    for a in tour(s, mesurer(s)):
        annoncer(a["message"], a["donnees"], a["cle"], s)
        said.append(a["message"])
    with _lock:
        state = _load()
        msg = _mails_du_jour(s, state)
        _save(state)
    if msg:
        annoncer(msg, {"legende": "mails suivis"}, "mails_suivis", s)
        said.append(msg)
    return said


def start(core) -> bool:
    """Boucle légère, à part de la surveillance de la mémoire (toutes les `periode` secondes)."""
    global _thread, _core
    _core = core
    if _thread is not None and _thread.is_alive():
        return False

    def loop() -> None:
        time.sleep(60)                                  # le démarrage d'abord
        while True:
            try:
                un_tour(core.config)
            except Exception as e:
                print(f"[alertes] {type(e).__name__}: {e}")
            time.sleep(max(60, int(settings(core.config)["periode"])))

    _thread = threading.Thread(target=loop, daemon=True, name="alertes")
    _thread.start()
    return True


# --------------------------------------------------------------------------- réglages (voix, encadré)
def _fold(t: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", str(t).lower()).encode("ascii", "ignore").decode().replace("-", " ")


def _nombres(f: str) -> list[float]:
    from .direct import number
    out = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", f)]
    if not out:
        for w in re.findall(r"\b(?:dix|vingt|trente|quarante|cinquante|soixante|quatre vingts?|cent|cinq|quinze|"
                            r"vingt cinq|soixante quinze|quatre vingt dix)\b", f):
            n = number(w)
            if n:
                out.append(float(n))
    return out


def comprendre(texte: str) -> tuple[str, list[float]] | None:
    """« préviens-moi à 50 % de ma limite Claude » → ("claude_semaine", [50]) ;
    « tous les 20 % » → [20, 40, 60, 80] ; « quand il reste moins de 30 gigas » → ("disque_go", [30])."""
    f = _fold(texte)
    if re.search(r"\b(claude|forfait|limite|abonnement)\b", f):
        cle = "claude_5h" if re.search(r"\b(5|cinq) ?h(eures?)?\b", f) else "claude_semaine"
        if re.search(r"\b(plus|jamais|coupe|arrete|desactive)\b.*\b(previen|alerte|annonce)|ne me previens plus", f):
            return cle, []
        pas = re.search(r"tou(?:s|tes) les (\d+) ?(?:%|pour ?cent)", f)
        if pas:
            n = float(pas.group(1))
            if 0 < n < 100:
                return cle, [n * i for i in range(1, int(100 // n) + 1) if n * i < 100]
        vals = [v for v in _nombres(re.sub(r"\b(5|cinq) ?h(eures?)?\b", "", f)) if 0 < v <= 100]
        if vals and re.search(r"%|pour ?cent|\ba \d", f):
            return cle, sorted(set(vals))
        return None
    if re.search(r"\b(disque|giga|go\b|espace|place)", f):
        if re.search(r"ne me previens plus|\b(coupe|desactive)\b", f):
            return "disque_go", []
        vals = [v for v in _nombres(f) if 0 < v < 100000]
        return ("disque_go", sorted(set(vals), reverse=True)) if vals else None
    if re.search(r"\b(temperature|chauffe|degres?)\b", f):
        vals = [v for v in _nombres(f) if 40 <= v <= 110]
        return ("carte_temperature", [vals[0]]) if vals else None
    return None


def regler(cle: str, seuils, config: dict | None = None) -> str:
    """Change un réglage d'alerte (effet immédiat, gardé dans data/reglages_voix.json)."""
    from .tools.registry import runtime
    cfg = config if config is not None else runtime.config
    if cle not in D:
        return f"ERREUR : alerte inconnue « {cle} ». Possibles : {', '.join(NOMS)}, voix, silence, periode."
    if cle in ("claude_semaine", "claude_5h", "disque_go"):
        if isinstance(seuils, str):
            seuils = _nombres(_fold(seuils))
        vals = sorted({float(v) for v in seuils or []}, reverse=(cle == "disque_go"))
        if cle != "disque_go" and any(not 0 < v <= 100 for v in vals):
            return "ERREUR : les seuils du forfait sont des pourcentages entre 1 et 100."
        value = [int(v) if float(v).is_integer() else v for v in vals]
    elif cle == "carte_temperature":
        vals = _nombres(_fold(str(seuils))) if not isinstance(seuils, (int, float, list)) else (
            seuils if isinstance(seuils, list) else [seuils])
        value = int(vals[0]) if vals else 0
    elif cle in ("actif", "voix", "encadre", "bulle", "mails_suivis"):
        value = str(seuils).strip().lower() in ("oui", "true", "1", "on", "vrai", "active", "activee")
    elif cle in ("periode", "mails_jours"):
        value = int(float(str(seuils).replace(",", ".")))
    else:
        value = str(seuils).strip()
    cfg.setdefault("alertes", {})[cle] = value
    _config.save_setting("alertes", cle, value)
    with _lock:                                         # nouveaux seuils : on repart d'un état propre pour eux
        st = _load()
        for k in list((st.get("franchis") or {})):
            if k == cle or (cle == "disque_go" and k.startswith("disque_")):
                st["franchis"].pop(k, None)
        _save(st)
    return phrase_reglage(cle, value)


def phrase_reglage(cle: str, value) -> str:
    if cle in ("claude_semaine", "claude_5h"):
        nom = "de la semaine" if cle == "claude_semaine" else "des 5 heures"
        if not value:
            return f"D'accord, je ne te préviens plus pour la limite Claude {nom}."
        return f"C'est noté : je te préviens à {_liste(value, ' %')} de ta limite Claude {nom}."
    if cle == "disque_go":
        if not value:
            return "D'accord, plus d'alerte d'espace disque."
        return f"C'est noté : je te préviens quand il reste moins de {_liste(value, ' Go')} libres sur un disque."
    if cle == "carte_temperature":
        return f"C'est noté : alerte à {value} degrés pour la carte graphique." if value else "Alerte de température coupée."
    return f"Réglage des alertes « {cle} » : {value!r}."


def _liste(vals, unite: str) -> str:
    vals = [f"{v:g}" for v in vals]
    return (", ".join(vals[:-1]) + " et " + vals[-1] if len(vals) > 1 else vals[0]) + unite


def etat(config: dict | None = None) -> dict:
    """Tableau de bord : usage Claude, disques, réglages (pour l'encadré et l'outil)."""
    s = settings(config)
    d: dict = {"reglages": {k: s[k] for k in ("claude_semaine", "claude_5h", "disque_go", "carte_temperature",
                                               "mails_suivis", "mails_heure", "voix", "silence", "actif")}}
    try:
        d["claude"] = usage_claude()
        d["claude"]["semaine_fin_txt"] = _fin(d["claude"].get("semaine_fin"))
        d["claude"]["cinq_heures_fin_txt"] = _fin(d["claude"].get("cinq_heures_fin"))
    except Indisponible as e:
        d["claude_indispo"] = str(e)
    try:
        d["disques"] = [{**x, "libre_txt": _go(x["libre_go"]), "total_txt": _go(x["total_go"])} for x in disques(s)]
    except Exception:
        d["disques"] = []
    return d


def montrer_tableau(config: dict | None = None) -> str:
    from . import artefacts
    return artefacts.montrer("alertes", "Alertes et réglages", etat(config), "seuils modifiables", ident="alertes")


def _action_regler(d: dict) -> dict:
    msg = regler(str(d.get("cle") or ""), d.get("valeur"))
    if msg.startswith("ERREUR"):
        raise ValueError(msg[9:])
    return {"message": msg, "etat": etat()}


def _action_etat(d: dict) -> dict:
    return etat()


try:
    from . import artefacts as _artefacts
    _artefacts.actions.update({"alertes_regler": _action_regler, "alertes_etat": _action_etat})
except Exception as _e:
    print(f"[alertes] actions de l'encadré : {_e}")


# --------------------------------------------------------------------------- ordres directs (direct.py)
def ordre_direct(kind: str, g: dict, orig: str):
    """Ordres directs 0.40 : téléphone, mails suivis, seuils d'alerte. None = au cerveau."""
    from .direct import Order
    if kind == "integ_telephone":
        what = g.get("x", "").strip()
        if not what or len(what) > 90:
            return None
        from .direct import fold                        # 0.45 : « mets un rappel sur mon téléphone » n'envoie pas de fichier
        if re.search(r"\b(?:rappels?|appels?|messages?|sms|coups? de fil|alarme|reveil|sonnerie|musique|appli\w*)\b", fold(what)):
            return None
        return Order(kind, "envoyer_fichier_telephone", {"designation": what}, "", verbatim=True)
    if kind == "integ_mails":
        return Order(kind, "mails_suivis", {}, "", verbatim=True)
    if kind == "integ_alerte":
        r = comprendre(orig)
        if r is None:
            return None
        cle, seuils = r
        return Order(kind, "alertes", {"action": "regler", "alerte": cle, "seuils": ", ".join(f"{v:g}" for v in seuils)
                                       or "aucun"}, "", verbatim=True)
    if kind == "integ_alertes_voir":
        return Order(kind, "alertes", {"action": "etat"}, "", verbatim=True)
    return None
