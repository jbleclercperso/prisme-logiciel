"""Savoir-faire : des procédures apprises une fois (par Claude, qui a fait la manipulation) et rejouées
ensuite telles quelles, sans réflexion ni lecture d'écran. C'est ce qui permet à un modèle local modeste de
refaire seul ce qu'il n'aurait pas su trouver."""
from __future__ import annotations

import json
import re
import time

from .. import config as _config
from . import registry
from .registry import TOOLS, tool

FORBIDDEN = {"refaire", "apprendre_procedure", "procedures", "capture_ecran", "lancer_mission", "creer_extension"}
BASE_DOC = ("Rejoue une procédure déjà apprise, étape par étape, sans réfléchir. À utiliser dès que la demande "
            "correspond à l'une des procédures connues. Si une étape échoue, le résultat le dit : ne pas insister.")


def _file():
    return _config.DATA / "savoir_faire.json"


def load() -> list[dict]:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save(items: list[dict]) -> None:
    _file().parent.mkdir(exist_ok=True)
    _file().write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    refresh()
    registry.dirty = True               # les cerveaux relisent la liste des procédures


def refresh() -> None:
    """Met la liste des procédures connues dans la description de l'outil « refaire » : c'est ainsi que le
    modèle, local ou non, sait ce qu'il peut rejouer."""
    known = load()
    lines = []
    for p in known:
        params = ", ".join(p.get("parametres", {})) or "aucun"
        lines.append(f"- {p['nom']} : {p['description']} (paramètres : {params})")
    listing = "\n".join(lines) if lines else "(aucune pour l'instant)"
    if "refaire" in TOOLS:
        TOOLS["refaire"].description = f"{BASE_DOC}\nProcédures connues :\n{listing}"


def _fill(value, values: dict):
    if isinstance(value, str):
        whole = re.fullmatch(r"\{(\w+)\}", value)
        if whole and whole.group(1) in values:
            return values[whole.group(1)]                   # garde le type (nombre, booléen)
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), m.group(0))), value)
    if isinstance(value, dict):
        return {k: _fill(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, values) for v in value]
    return value


def verifier(etapes: list, parametres: dict | None = None):
    """Contrôle des étapes avant enregistrement : (étapes nettoyées, paramètres), ou le texte de l'erreur."""
    clean = []
    for i, e in enumerate(etapes, 1):
        if not isinstance(e, dict) or "outil" not in e:
            return f"ERREUR : étape {i} mal formée (attendu : outil, arguments, attente)."
        name = str(e["outil"]).replace("mcp__jarvis__", "")
        if name in FORBIDDEN or name not in TOOLS:
            return f"ERREUR : étape {i}, l'outil '{name}' n'existe pas ou ne peut pas figurer dans une procédure."
        args = e.get("arguments") or {}
        if not isinstance(args, dict):
            return f"ERREUR : étape {i}, 'arguments' doit être un objet."
        if name == "souris" and not str(args.get("fenetre", "")).strip():
            return (f"ERREUR : étape {i}, un clic de souris doit préciser 'fenetre' (le logiciel visé), sinon il "
                    "ne retombera pas au bon endroit la fois suivante.")
        if name == "minuteur":
            return f"ERREUR : étape {i}, pour patienter utilise l'outil attendre, pas minuteur."
        clean.append({"outil": name, "arguments": args, "attente": float(e.get("attente") or 0)})
    used = set(re.findall(r"\{(\w+)\}", json.dumps(clean, ensure_ascii=False)))
    params = {str(k): str(v) for k, v in (parametres or {}).items()}
    missing = used - set(params)
    if missing:
        return f"ERREUR : paramètres utilisés dans les étapes mais non décrits : {', '.join(sorted(missing))}."
    return clean, params


@tool("apprendre_procedure",
      "Enregistre une manipulation que tu viens de RÉUSSIR, pour qu'elle puisse être rejouée plus tard sans "
      "réfléchir (y compris par un modèle local plus limité). Les étapes sont les appels d'outils qui ont "
      "marché, dans l'ordre. Remplace ce qui change d'une fois sur l'autre par {nom_du_parametre}. Pour "
      "piloter un logiciel, préfère les étapes de l'outil interface (éléments désignés par leur nom) et les "
      "raccourcis clavier. Si le logiciel n'expose pas ses éléments (carte vide), les clics de souris sont "
      "admis à condition de porter le paramètre 'fenetre' : la fenêtre est alors remise en plein écran et le "
      "clic retombe au même endroit. Un clic sans 'fenetre' est refusé. Mets une étape attendre après ce "
      "qui demande du temps. Commence par une étape ouvrir_application si besoin. Pas d'étape "
      "capture_ecran. 'attente' = secondes à patienter après l'étape (ouverture d'un logiciel, chargement).",
      {"nom": {"type": "string", "description": "Nom court en minuscules, ex. 'napbuild_nouveau_projet'."},
       "description": {"type": "string", "description": "Ce que fait la procédure et quand l'utiliser."},
       "parametres": {"type": "object", "description": "{nom du paramètre: ce qu'il représente}. Vide si aucun."},
       "etapes": {"type": "array", "description": "Liste de {outil, arguments, attente}.",
                  "items": {"type": "object"}}},
      ["nom", "description", "etapes"])
def apprendre_procedure(nom: str, description: str, etapes: list, parametres: dict | None = None) -> str:
    nom = re.sub(r"[^a-z0-9_]+", "_", nom.lower()).strip("_")
    if not nom or not etapes:
        return "ERREUR : il faut un nom et au moins une étape."
    checked = verifier(etapes, parametres)
    if isinstance(checked, str):
        return checked
    clean, params = checked
    from . import system
    items = [p for p in load() if p["nom"] != nom]
    items.append({"nom": nom, "description": description.strip(), "parametres": params, "etapes": clean,
                  "echelle_ecran": system.SCREEN_SCALE, "appris_le": time.strftime("%d/%m/%Y"),
                  "reussites": 0, "echecs": 0})
    _save(items)
    return f"Procédure « {nom} » apprise ({len(clean)} étapes)."


@tool("refaire", BASE_DOC,
      {"nom": {"type": "string", "description": "Nom exact de la procédure."},
       "valeurs": {"type": "object", "description": "Valeur de chaque paramètre de la procédure."}},
      ["nom"])
def refaire(nom: str, valeurs: dict | None = None) -> str:
    from . import system
    items = load()
    proc = next((p for p in items if p["nom"] == nom), None)
    if proc is None:
        return f"ERREUR : procédure inconnue : {nom}. Connues : {', '.join(p['nom'] for p in items) or 'aucune'}."
    values = dict(valeurs or {})
    missing = [k for k in proc.get("parametres", {}) if k not in values]
    if missing:
        return f"ERREUR : valeurs manquantes pour : {', '.join(missing)}."
    saved_scale = system.SCREEN_SCALE
    system.SCREEN_SCALE = float(proc.get("echelle_ecran") or 1.0)       # mêmes repères de clic qu'à l'apprentissage
    failed = ""
    try:
        for i, step in enumerate(proc["etapes"], 1):
            result = registry.execute(step["outil"], _fill(step["arguments"], values))
            text = result.get("text", "") if isinstance(result, dict) else str(result)
            if text.startswith("ERREUR") or text.startswith("Action annulée"):
                failed = f"étape {i} sur {len(proc['etapes'])} ({step['outil']}) : {text[:200]}"
                break
            if step.get("attente"):
                time.sleep(min(30.0, float(step["attente"])))
    finally:
        system.SCREEN_SCALE = saved_scale
    proc["echecs" if failed else "reussites"] = proc.get("echecs" if failed else "reussites", 0) + 1
    try:
        _file().write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    if failed:
        return f"ERREUR : la procédure « {nom} » a échoué à l'{failed}"
    return f"Procédure « {nom} » exécutée ({len(proc['etapes'])} étapes)."


@tool("procedures", "Liste les procédures apprises, en montre une en détail, ou en supprime une.",
      {"action": {"type": "string", "enum": ["lister", "lire", "supprimer"]}, "nom": {"type": "string"}}, ["action"])
def procedures(action: str, nom: str = "") -> str:
    items = load()
    if action == "lister":
        return "\n".join(f"- {p['nom']} : {p['description']} ({len(p['etapes'])} étapes, réussie "
                         f"{p.get('reussites', 0)} fois, échouée {p.get('echecs', 0)} fois)" for p in items) \
            or "Aucune procédure apprise."
    proc = next((p for p in items if p["nom"] == nom), None)
    if proc is None:
        return f"ERREUR : procédure inconnue : {nom}."
    if action == "lire":
        return json.dumps(proc, ensure_ascii=False, indent=2)
    _save([p for p in items if p["nom"] != nom])
    return f"Procédure « {nom} » oubliée."


refresh()
