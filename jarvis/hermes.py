"""Pont vers Hermes Agent (Nous Research), le moteur des tâches complexes.

Jarvis garde sa voix, ses ordres directs et son cerveau ; une demande complexe est confiée à Hermes par son
serveur API local (API « runs » : lancer, suivre le flux d'événements, arrêter, donner un accord).
Tout passe par l'adresse locale de la passerelle (hermes.url). Hermes est réglé sur Ollama par
Installer-hermes.bat ; si sa configuration désigne un modèle en ligne, rien ne part sans un oui."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

FINS = {"run.completed": "completed", "run.failed": "failed", "run.cancelled": "cancelled",
        "run.interrupted": "interrupted"}
LOCAUX = ("localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal")

CONSIGNE = ("Tu travailles pour Jarvis, l'assistant vocal de {nom}, sur son PC Windows. Fais le travail toi-même "
            "avec tes outils au lieu d'expliquer comment faire ; contrôle le résultat et corrige tes erreurs. "
            "Les outils dont le nom contient « jarvis » (serveur MCP jarvis) sont ceux de Jarvis (logiciels, volume, index des "
            "documents, mémoire, recherche web) : préfère-les quand ils conviennent. Réponds en français, en "
            "trois phrases au plus, sans mise en forme : ta réponse sera dite à voix haute. Dis ce qui est fait, "
            "où se trouve le résultat, et ce qui a échoué s'il y a lieu.")


# --------------------------------------------------------------------------- réglages, installation
def settings(config: dict) -> dict:
    return config.get("hermes") or {}


def base(config: dict) -> str:
    return str(settings(config).get("url") or "http://127.0.0.1:8642").rstrip("/")


def home() -> Path:
    """Dossier de Hermes : programme, config.yaml et .env."""
    forced = os.environ.get("HERMES_HOME", "").strip()
    if forced:
        return Path(forced)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "hermes"
    return Path.home() / ".hermes"


def program() -> str | None:
    """La commande hermes, si Hermes est installé."""
    found = shutil.which("hermes")
    if found:
        return found
    h = home()
    for folder in ("bin", "hermes-agent/venv/Scripts", "hermes-agent/.venv/Scripts", "hermes-agent/venv/bin",
                   "hermes-agent/.venv/bin"):
        for name in ("hermes.exe", "hermes.cmd", "hermes.bat", "hermes"):
            if (h / folder / name).is_file():
                return str(h / folder / name)
    return None


def read_env(path: Path | None = None) -> dict:
    out = {}
    try:
        for line in (path or home() / ".env").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def key() -> str:
    """Clé locale du serveur API de Hermes (écrite par Installer-hermes.bat dans le .env de Hermes)."""
    return os.environ.get("JARVIS_HERMES_CLE", "").strip() or read_env().get("API_SERVER_KEY", "")


def read_config(path: Path | None = None) -> dict:
    import yaml
    try:
        data = yaml.safe_load((path or home() / "config.yaml").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def _is_local(url: str) -> bool:
    host = (urlparse(url if "//" in url else "//" + url).hostname or "").lower()
    return host in LOCAUX or host.startswith(("192.168.", "10.")) or host.endswith(".local")


def model_route(cfg: dict | None = None) -> dict:
    """Où Hermes envoie ses demandes de modèle, lu dans sa configuration.
    {modele, fournisseur, adresse, local, en_ligne: [ce qui sortirait du PC]}."""
    cfg = read_config() if cfg is None else cfg
    m = cfg.get("model")
    m = {"default": m} if isinstance(m, str) else dict(m or {})
    provider, url = str(m.get("provider") or ""), str(m.get("base_url") or "")
    online = []
    if not (provider == "custom" and url and _is_local(url)):
        online.append(f"modèle principal ({provider or 'non réglé'}{' ' + url if url else ''})")
    for name in ("fallback_providers", "fallback_model"):
        entries = cfg.get(name) or []
        for e in (entries if isinstance(entries, list) else [entries]):
            e = e if isinstance(e, dict) else {"provider": str(e)}
            if not _entry_local(e):
                online.append(f"repli ({e.get('provider') or e.get('model') or '?'})")
    blocks = dict(cfg.get("auxiliary") or {}) if isinstance(cfg.get("auxiliary"), dict) else {}
    for name in ("compression", "delegation"):
        if isinstance(cfg.get(name), dict):
            blocks[name] = cfg[name]
    for name, e in blocks.items():
        if isinstance(e, dict) and not _entry_local(e):
            online.append(f"{name} ({e.get('provider')})")
    return {"modele": str(m.get("default") or m.get("model") or ""), "fournisseur": provider, "adresse": url,
            "local": not online, "en_ligne": online}


def _entry_local(e: dict) -> bool:
    """Une entrée auxiliaire reste sur le PC si elle suit le modèle principal ou vise une adresse locale."""
    provider, url = str(e.get("provider") or "").lower(), str(e.get("base_url") or "")
    if url:
        return _is_local(url)
    return provider in ("", "auto", "main", "custom", "none")


# --------------------------------------------------------------------------- passerelle
def _headers() -> dict:
    k = key()
    return {"Authorization": f"Bearer {k}"} if k else {}


def health(config: dict, timeout: float = 2.0) -> bool:
    import requests
    try:
        return requests.get(base(config) + "/health", timeout=timeout).status_code == 200
    except requests.RequestException:
        return False


def version() -> str:
    exe = program()
    if not exe:
        return ""
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=40,
                             encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                             creationflags=0x08000000 if sys.platform == "win32" else 0)
        m = re.search(r"\d+\.\d+(?:\.\d+)?", out.stdout + out.stderr)
        return m.group(0) if m else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def start(config: dict, wait: float = 45.0) -> bool:
    """Lance la passerelle de Hermes si elle est installée mais arrêtée. True si elle répond à la fin."""
    if health(config):
        return True
    exe = program()
    if not exe:
        return False
    env = dict(os.environ, HERMES_NONINTERACTIVE="1", HERMES_GATEWAY_INSTALL_START_ON_LOGIN="0", PYTHONUTF8="1")
    flags = 0x08000000 if sys.platform == "win32" else 0
    try:                                    # « gateway start » la lance en arrière-plan et rend la main
        subprocess.run([exe, "gateway", "start"], env=env, timeout=90, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[hermes] gateway start : {type(e).__name__}: {e}")
    if _wait_health(config, wait / 2):
        return True
    try:                                    # secours : la passerelle au premier plan, détachée de Jarvis
        subprocess.Popen([exe, "gateway", "run"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=flags | (0x00000200 if sys.platform == "win32" else 0))
    except OSError as e:
        print(f"[hermes] gateway run : {type(e).__name__}: {e}")
        return False
    return _wait_health(config, wait)


def _wait_health(config: dict, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if health(config):
            return True
        time.sleep(1.0)
    return False


_absent = 0.0


def check(config: dict, launch: bool = True) -> dict:
    """État de Hermes. {ok, etat, message, modele, local}. etat : pret | coupe | absent | sans_cle | arrete."""
    out = {"ok": False, "etat": "", "message": "", "modele": "", "local": True}
    if not settings(config).get("actif", True):
        out.update(etat="coupe", message="Hermes est coupé dans la configuration (hermes.actif).")
        return out
    global _absent
    exe = program()
    up = False if (not exe and time.time() < _absent) else health(config)
    if not up and not exe:                  # pas installé : on ne refrappe pas à la porte à chaque demande
        _absent = time.time() + 60
        out.update(etat="absent", message="Hermes Agent n'est pas installé sur ce PC. Double-clique sur "
                                          "Installer-hermes.bat dans le dossier de Jarvis.")
        return out
    if not key():
        out.update(etat="sans_cle", message="Hermes est installé mais son serveur API n'a pas de clé. "
                                            "Relance Installer-hermes.bat.")
        return out
    if not up and launch and settings(config).get("demarrage", True):
        up = start(config)
    if not up:
        out.update(etat="arrete", message=f"La passerelle de Hermes ne répond pas à {base(config)}. "
                                          "Tape « hermes gateway start » dans un terminal, ou relance Installer-hermes.bat.")
        return out
    route = model_route()
    out.update(ok=True, etat="pret", modele=route["modele"], local=route["local"],
               message=f"Hermes prêt ({route['modele'] or 'modèle non lu'}"
                       + (", local)." if route["local"] else " — EN LIGNE : " + ", ".join(route["en_ligne"]) + ")."))
    return out


# --------------------------------------------------------------------------- API « runs »
class HermesError(RuntimeError):
    pass


def _post(config: dict, path: str, body: dict, timeout: float = 30.0, extra: dict | None = None):
    import requests
    try:
        return requests.post(base(config) + path, json=body, timeout=timeout,
                             headers={**_headers(), **(extra or {})})
    except requests.RequestException as e:
        raise HermesError(f"la passerelle de Hermes ne répond pas ({type(e).__name__})") from e


def launch(config: dict, text: str, session: str = "", instructions: str = "", cle: str = "") -> str:
    """POST /v1/runs : lance un travail, renvoie son identifiant. cle : mémoire de Hermes à part (un projet)."""
    body = {"input": text}
    if session:
        body["session_id"] = session
    if instructions:
        body["instructions"] = instructions
    r = _post(config, "/v1/runs", body, extra={"X-Hermes-Session-Key": cle or "jarvis"})
    if r.status_code == 401:
        raise HermesError("Hermes refuse la clé de Jarvis (relance Installer-hermes.bat)")
    if r.status_code >= 400:
        raise HermesError(f"Hermes a refusé le travail ({r.status_code} : {_error_text(r)})")
    run_id = (r.json() or {}).get("run_id")
    if not run_id:
        raise HermesError("Hermes n'a pas renvoyé d'identifiant de travail")
    return str(run_id)


def _error_text(r) -> str:
    try:
        err = r.json().get("error")
        return str(err.get("message") if isinstance(err, dict) else err)[:200]
    except Exception:
        return r.text[:200]


def status(config: dict, run_id: str) -> dict:
    """GET /v1/runs/{id} : état courant (sert quand le flux d'événements est perdu)."""
    import requests
    try:
        r = requests.get(f"{base(config)}/v1/runs/{run_id}", headers=_headers(), timeout=15)
        return r.json() if r.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        return {}


def events(config: dict, run_id: str, last: int = -1, idle: float = 120.0):
    """GET /v1/runs/{id}/events : le flux d'événements (SSE), un dictionnaire par événement.
    Se termine quand Hermes ferme le flux ; lève HermesError si la liaison casse."""
    import requests
    headers = {**_headers(), "Accept": "text/event-stream"}
    if last >= 0:
        headers["Last-Event-ID"] = str(last)
    try:
        with requests.get(f"{base(config)}/v1/runs/{run_id}/events", headers=headers, stream=True,
                          timeout=(10, idle)) as r:
            if r.status_code != 200:
                raise HermesError(f"flux refusé ({r.status_code})")
            data = []
            for raw in r.iter_lines(chunk_size=1, decode_unicode=False):    # 1 : chaque événement dès son arrivée
                line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
                if line.startswith("data:"):
                    data.append(line[5:].lstrip())
                elif not line and data:
                    try:
                        event = json.loads("\n".join(data))
                    except ValueError:
                        event = None
                    data = []
                    if isinstance(event, dict):
                        yield event
    except requests.RequestException as e:
        raise HermesError(f"flux interrompu ({type(e).__name__})") from e


def stop(config: dict, run_id: str) -> bool:
    try:
        return _post(config, f"/v1/runs/{run_id}/stop", {}, timeout=15).status_code < 400
    except HermesError:
        return False


def approve(config: dict, run_id: str, event: dict, yes: bool) -> bool:
    """POST /v1/runs/{id}/approval : la réponse à une demande d'accord (une fois, ou refus)."""
    choice = "once" if yes else "deny"
    ident = _identity(event) or _identity(_pending(config, run_id, "approval"))
    for body in ([{**ident, "choice": choice}] if ident else []) + [{"choice": choice}]:
        try:
            if _post(config, f"/v1/runs/{run_id}/approval", body, timeout=20).status_code < 400:
                return True
        except HermesError:
            return False
    return False


def clarify(config: dict, run_id: str, event: dict, answer: str) -> bool:
    ident = _identity(event) or _identity(_pending(config, run_id, "clarify"))
    try:
        return _post(config, f"/v1/runs/{run_id}/clarify", {**ident, "answer": answer}, timeout=20).status_code < 400
    except HermesError:
        return False


def _identity(event: dict | None) -> dict:
    """Identité exacte d'une demande en attente (exigée par les versions récentes de Hermes)."""
    event = event or {}
    rid = event.get("request_id") or event.get("prompt_id")
    out = {"request_id": str(rid)} if rid else {}
    if rid and event.get("execution_generation") is not None:
        out["execution_generation"] = event["execution_generation"]
    return out


def _pending(config: dict, run_id: str, kind: str) -> dict:
    controls = status(config, run_id).get("pending_controls") or []
    if isinstance(controls, dict):
        controls = list(controls.values())
    for c in controls:
        if isinstance(c, dict) and kind in str(c.get("kind") or c.get("type") or c.get("event") or kind):
            return c
    return {}


def question(event: dict) -> str:
    """La question d'accord, dite à voix haute : courte, avec la commande en cause."""
    what = " ".join(str(event.get("command") or event.get("description") or event.get("tool") or "").split())
    if len(what) > 160:
        what = what[:157] + "…"
    return f"Hermes demande ton accord pour : {what}. D'accord ?" if what else "Hermes demande ton accord. D'accord ?"


SANS_REPONSE = "Décide toi-même au mieux et continue sans poser de question."


def open_question(event: dict) -> tuple[str, list]:
    """La question ouverte d'un événement clarify : texte et choix proposés, quels que soient les noms des champs."""
    text = next((str(event[k]) for k in ("question", "prompt", "message", "text", "description")
                 if isinstance(event.get(k), str) and event[k].strip()), "")
    raw = next((event[k] for k in ("choices", "options") if isinstance(event.get(k), list)), [])
    choices = [str(c.get("label") or c.get("text") or c.get("value") or "") if isinstance(c, dict) else str(c)
               for c in raw]
    return " ".join(text.split()), [c for c in choices if c.strip()]


def run(config: dict, text: str, confirm=None, on_event=None, cancel: threading.Event | None = None,
        session: str = "", instructions: str = "", timeout: float | None = None, ask=None, cle: str = "") -> dict:
    """Confie un travail à Hermes et le suit jusqu'au bout.
    confirm(question) -> bool : accord demandé à l'utilisateur (sans lui : refus). on_event(événement) : suivi.
    cancel : événement qui arrête le travail. ask(question, choix) -> réponse : question ouverte de Hermes posée à
    l'utilisateur (sans lui, ou sans réponse : « décide toi-même »). Renvoie {ok, etat, texte, erreur, outils, accords, duree, modele}."""
    t0 = time.monotonic()
    limit = float(timeout if timeout is not None else settings(config).get("delai_max", 1800) or 0)
    out = {"ok": False, "etat": "", "texte": "", "erreur": "", "outils": [], "accords": 0, "duree": 0.0,
           "modele": "", "run_id": "", "questions": 0}
    try:
        run_id = out["run_id"] = launch(config, text, session, instructions, cle)
    except HermesError as e:
        out.update(etat="refuse", erreur=str(e))
        return out
    done = threading.Event()

    def watch() -> None:                    # arrêt demandé, ou délai dépassé : on arrête le travail chez Hermes
        while not done.wait(0.5):
            late = limit > 0 and time.monotonic() - t0 > limit
            if late or (cancel is not None and cancel.is_set()):
                out["etat"] = "delai" if late else "arrete"
                stop(config, run_id)
                return
    threading.Thread(target=watch, daemon=True).start()

    deltas, last, failures, final = [], -1, 0, None
    try:
        while final is None:
            try:
                for event in events(config, run_id, last):
                    failures = 0
                    if isinstance(event.get("seq"), int):
                        last = event["seq"]
                    name = str(event.get("event") or "")
                    if on_event is not None:
                        try:
                            on_event(event)
                        except Exception as e:
                            print(f"[hermes] suivi : {type(e).__name__}: {e}")
                    if name == "message.delta":
                        deltas.append(str(event.get("delta") or ""))
                    elif name == "tool.started":
                        out["outils"].append(str(event.get("tool") or ""))
                    elif name == "approval.request":
                        out["accords"] += 1
                        yes = False
                        if confirm is not None and not (cancel is not None and cancel.is_set()):
                            try:
                                yes = bool(confirm(question(event)))
                            except Exception as e:
                                print(f"[hermes] accord : {type(e).__name__}: {e}")
                        approve(config, run_id, event, yes)
                    elif name in ("clarify.request", "clarification.request"):
                        out["questions"] += 1
                        answer = ""
                        if ask is not None and not (cancel is not None and cancel.is_set()):
                            try:
                                answer = str(ask(*open_question(event)) or "").strip()
                            except Exception as e:
                                print(f"[hermes] question : {type(e).__name__}: {e}")
                        clarify(config, run_id, event, answer or SANS_REPONSE)
                    elif name in FINS:
                        final = event
                        break
                if final is None:               # flux fermé sans événement de fin : on lit l'état
                    final = _final_from_status(config, run_id)
                    if final is None:
                        time.sleep(1.0)
            except HermesError as e:
                failures += 1
                final = _final_from_status(config, run_id)
                if final is None and failures >= 5:
                    out.update(etat=out["etat"] or "perdu", erreur=str(e))
                    return out
                if final is None:
                    time.sleep(min(2.0 * failures, 8.0))
    finally:
        done.set()
        out["duree"] = time.monotonic() - t0
    state = FINS.get(str(final.get("event") or ""), str(final.get("status") or ""))
    runtime = final.get("runtime") or {}
    out["modele"] = " / ".join(str(runtime.get(k)) for k in ("provider", "model") if runtime.get(k))
    out["texte"] = str(final.get("output") or "").strip() or "".join(deltas).strip()
    out["erreur"] = str(final.get("error") or "")
    out["etat"] = out["etat"] or {"completed": "fini", "failed": "echec", "cancelled": "arrete",
                                  "interrupted": "arrete"}.get(state, state or "inconnu")
    out["ok"] = state == "completed" and bool(out["texte"])
    return out


def _final_from_status(config: dict, run_id: str) -> dict | None:
    s = status(config, run_id)
    if s.get("status") in ("completed", "failed", "cancelled", "interrupted"):
        return {**s, "event": "run." + s["status"]}
    return None


# --------------------------------------------------------------------------- routage
# Ce qui part droit chez Hermes sans passer par le cerveau : un travail à construire ou une recherche à mener.
_OBJET = (r"(?:appli(?:cation)?s?|logiciels?|programmes?|scripts?|sites?(?: web| internet)?|pages? web|jeux?|"
          r"outils?|extensions?|bots?|macros?|modeles? 3d|projets?|bases? de donnees|tableurs?|api)")
# 0.45 : le verbe en tête, sur la phrase nettoyée (« comment on code un site ? » reste au cerveau).
COMPLEXE = re.compile(
    r"^(?:cree|creer|fabrique|construis|developpe|programme|code|ecris|genere|monte(?= moi))(?:[- ]moi)?"
    r" (?:une?|le|la|les|des|mon|ma) (?:(?:petite?|nouvelle|nouveau|nouvel|simple|vraie?|jolie?|mini|grosse?|gros) )?"
    + _OBJET + r"\b"
    r"|^(?:fais|lance|mene|realise|prepare|cherche|je voudrais|il me faut)\b.{0,20}?\b(?:recherches?|enquete|etude|veille) "
    r"(?:approfondies?|completes?|detaillees?|poussees?)\b"
    r"|^(?:fais|cree|modelise|genere|construis|ajoute|ouvre|dans|avec|sous)\b.*\b(?:(?:dans|avec|sous) blender|modele 3d)\b"
    r"|^(?:dans|avec|sous) blender\b"
    r"|^(?:corrige|debogue|repare|teste|compile|lance les tests de) (?:le|la|les|mon|ma|mes|ce|cet|cette) "
    r"(?:\w+ ){0,2}?(?:bug|bogue|code|script|programme|projet|appli(?:cation)?|site|tests?)\b"
    r"|^(?:installe|configure|mets en place) (?:\w+ ){0,4}?(?:puis|et ensuite|et apres)\b")
EXPLICITE = re.compile(r"^(?:jarvis[ ,]+)?(?:demande|confie|passe|donne|envoie)(?: (?:ca|cela|le|la|ce travail))? "
                       r"a hermes\b[ ,:]*(?:de |d')?|^(?:jarvis[ ,]+)?(?:avec|par|via) hermes[ ,:]+|^hermes[ ,:]+")


def route(text: str, config: dict) -> str | None:
    """La demande à confier à Hermes (texte à lui envoyer), ou None : le cerveau de Jarvis s'en charge."""
    s = settings(config)
    if not s.get("actif", True):
        return None
    from .direct import fold
    orig = " ".join(str(text or "").split())
    f = fold(orig)
    m = EXPLICITE.match(f)
    if m:
        rest = orig[m.end():].strip(" ,.:")
        return rest or None
    if s.get("aiguillage", True):
        from .direct import RECIT, debut, nettoyer
        from .projets import PAS_LOGICIEL
        f2 = fold(nettoyer(orig))
        if COMPLEXE.search(f2) and not RECIT.match(fold(debut(orig))) and not PAS_LOGICIEL.search(f2):
            return orig
    return None


def session_id(config: dict) -> str:
    """Une conversation Hermes par jour (il garde le fil d'une demande à la suivante), ou une par demande."""
    if settings(config).get("session", "jour") == "jour":
        return "jarvis-" + time.strftime("%Y%m%d")
    return "jarvis-" + time.strftime("%Y%m%d-%H%M%S")


def instructions(config: dict) -> str:
    return CONSIGNE.format(nom=(config.get("assistant") or {}).get("appellation") or "l'utilisateur")
