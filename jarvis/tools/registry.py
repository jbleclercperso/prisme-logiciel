"""Registre des outils que le cerveau (Claude ou IA locale) peut appeler."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .. import chrono

_depth = threading.local()
forcer = threading.local()      # .on = True : appel venu de Hermes (MCP), les questions des outils sont toujours posées


@dataclass
class Tool:
    name: str
    description: str
    params: dict
    required: list
    func: Callable[..., Any]
    confirm: Callable[[dict], str] | None = None  # renvoie la question à poser
    always: bool = False            # demander l'accord même quand les confirmations sont coupées


@dataclass
class Runtime:
    """Ponts vers l'interface (voix ou texte), renseignés au démarrage."""
    config: dict = field(default_factory=dict)
    core: Any = None                # le coeur de Jarvis (jarvis.core.Core), pour les outils qui en ont besoin
    confirm: Callable[[str], bool] = lambda question: True
    log: Callable[[str, str], None] = lambda kind, text: None      # écrit dans le journal
    demande: int = 0                # numéro de la demande en cours (regroupe les actions à annuler)
    phrase: str = ""                # ce que l'utilisateur vient de dire (pour les accords qui doivent venir de lui)
    notify: Callable[[str], None] = print
    suivi: list | None = None       # appels d'outils de la demande en cours : {outil, arguments, ok}
    apres: Callable[..., None] | None = None           # appelé après chaque outil : (nom, arguments, ok, texte, secondes)
    garde: Callable[[str, dict], str] | None = None    # pendant une étape de travail long : refuse (texte) ou laisse passer ('')
    attendre: bool = False          # True : les créations longues (vidéos) attendent leur fin au lieu de partir en fond


RETRY = {"meteo", "chercher_web", "lire_page_web", "lire_emails", "emails_a_traiter", "reseau"}
TOOLS: dict[str, Tool] = {}
runtime = Runtime()
dirty = False           # passe à True quand un outil est ajouté ou retiré en cours de route


def tool(name: str, description: str, params: dict | None = None,
         required: list | None = None, confirm: Callable[[dict], str] | None = None, always: bool = False):
    props, req = dict(params or {}), list(required or [])
    if props.get("type") == "object" and isinstance(props.get("properties"), dict):
        req = req or list(props.get("required") or [])      # schéma JSON complet fourni : on le déplie
        props = props["properties"]
    if not re.fullmatch(r"[A-Za-z0-9_]{1,60}", name or ""):
        raise ValueError(f"nom d'outil invalide : {name!r} (lettres, chiffres et _ uniquement)")
    for key, spec in props.items():
        if not isinstance(spec, dict):
            raise ValueError(f"outil {name} : le paramètre '{key}' doit être décrit par un dictionnaire "
                             "JSON Schema, par exemple {\"type\": \"string\"}")
    missing = [r for r in req if r not in props]
    if missing:
        raise ValueError(f"outil {name} : paramètres obligatoires non déclarés : {missing}")

    def deco(func):
        TOOLS[name] = Tool(name, description, props, req, func, confirm, always)
        return func
    return deco


def schema(t: Tool) -> dict:
    return {"type": "object", "properties": t.params, "required": t.required}


def anthropic_tools() -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": schema(t)}
            for t in sorted(TOOLS.values(), key=lambda t: t.name)]


def ollama_tools() -> list[dict]:
    return [{"type": "function",
             "function": {"name": t.name, "description": t.description, "parameters": schema(t)}}
            for t in sorted(TOOLS.values(), key=lambda t: t.name)]


def _coerce(value: Any, spec: dict) -> Any:
    """Les modèles envoient parfois 'true' ou '3' en texte : on remet le type annoncé par le schéma."""
    kind = spec.get("type")
    if isinstance(value, str):
        v = value.strip()
        if kind == "boolean":
            return v.lower() in ("true", "1", "oui", "yes", "vrai")
        if kind == "integer" and re.fullmatch(r"-?\d+(\.0+)?", v):
            return int(float(v))
        if kind == "number" and re.fullmatch(r"-?\d+([.,]\d+)?", v):
            return float(v.replace(",", "."))
        if kind == "array":
            import json
            try:
                parsed = json.loads(v)
                return parsed if isinstance(parsed, list) else [parsed]
            except ValueError:
                return [x.strip() for x in v.split(",") if x.strip()]
    if kind == "integer" and isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def execute(name: str, args: dict | None) -> Any:
    """Exécute un outil. Renvoie du texte, ou {"text":..., "image_b64":..., "media_type":...}."""
    trace = runtime.suivi
    t0, depth = time.monotonic(), getattr(_depth, "n", 0)
    _depth.n = depth + 1
    try:
        result = _execute(name, args)
    finally:
        _depth.n = depth
    if not depth:                                   # un outil qui en appelle d'autres (refaire) compte une fois
        chrono.outil(time.monotonic() - t0)
    text = result.get("text", "") if isinstance(result, dict) else str(result)
    ok = not text.startswith(("ERREUR", "Action annulée"))
    if trace is not None:
        trace.append({"outil": name, "arguments": dict(args or {}), "ok": ok})
    if runtime.apres is not None and not depth:
        try:
            runtime.apres(name, dict(args or {}), ok, text, time.monotonic() - t0)
        except Exception:
            pass
    return result


def _execute(name: str, args: dict | None) -> Any:
    t = TOOLS.get(name)
    if t is None:
        return f"ERREUR : outil inconnu '{name}'."
    args = {k: _coerce(v, t.params.get(k) or {}) for k, v in (args or {}).items() if v is not None}
    unknown = [k for k in args if k not in t.params]
    if unknown:
        return f"ERREUR : paramètres inconnus pour {name} : {', '.join(unknown)}. Attendus : {', '.join(t.params) or 'aucun'}."
    missing = [r for r in t.required if r not in args]
    if missing:
        return f"ERREUR : paramètres manquants : {', '.join(missing)}."
    if runtime.garde is not None:
        refusal = runtime.garde(name, args)
        if refusal:
            return refusal
    try:
        if t.confirm and (t.always or getattr(forcer, "on", False)
                          or runtime.config.get("securite", {}).get("confirmations", False)):
            question = t.confirm(args)
            detail = ""
            if isinstance(question, tuple):         # (question courte dite à voix haute, détail seulement affiché)
                question, detail = question
            if question and not (runtime.confirm(question, detail) if detail else runtime.confirm(question)):
                return ("Action annulée : il a refusé." if not t.always else
                        "Action annulée : il n'est pas d'accord avec cette version. Demande-lui en quelques "
                        "mots ce qu'il veut changer, puis propose une nouvelle version.")
        try:
            result = t.func(**args)
        except Exception as first:                  # panne réseau passagère sur un outil de lecture : 2e essai
            transient = any(k in type(first).__name__ for k in ("Timeout", "Connection", "ProxyError", "SSLError"))
            if not (transient and name in RETRY):
                raise
            import time
            time.sleep(1.5)
            result = t.func(**args)
        if isinstance(result, str) and result.startswith("ERREUR"):
            runtime.log("erreur", f"{name} : {result[:300]}")
        return result if result not in (None, "") else "OK"
    except Exception as exc:  # l'erreur est renvoyée au modèle pour qu'il s'adapte
        print(f"   [outil {name}] {type(exc).__name__}: {str(exc)[:200]}")
        runtime.log("erreur", f"{name} : {type(exc).__name__} : {str(exc)[:300]}")
        return f"ERREUR : {type(exc).__name__} : {exc}"
