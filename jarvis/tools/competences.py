"""Compétences que Jarvis s'écrit seule : quand une demande a enchaîné plusieurs outils sans erreur et
qu'aucune procédure ne la couvre, elle propose de la garder pour la rejouer d'un coup (outil refaire).

Les étapes gardées sont celles qui ont réellement été exécutées, relevées par le registre : le cerveau,
consulté à part et sans outil (Brain.side), ne fait que juger si la manipulation vaut d'être gardée, la
nommer, et dire ce qui change d'une fois sur l'autre. Il ne peut donc ni inventer une étape ni en modifier une.
La question est posée une seule fois, au calme ; une manipulation déjà proposée n'est jamais reproposée."""
from __future__ import annotations

import json
import re
import threading
import time

from .. import config as _config
from . import registry, savoir
from .registry import TOOLS, runtime, tool

IDLE = 90               # secondes de calme avant de proposer
GAP = 4 * 3600          # au plus une proposition toutes les quatre heures
MIN_STEPS, MAX_STEPS = 2, 25
MAX_PENDING = 5
STALE = 24 * 3600       # une manipulation de la veille n'est plus proposée
# la demande est déjà une procédure, ou n'est pas rejouable telle quelle : rien à proposer
SKIP = {"refaire", "apprendre_procedure", "procedures", "proposition_procedure", "lancer_mission",
        "creer_extension", "renfort_claude", "faire_le_bilan"}
# étapes qui ne font pas partie de la manipulation (regarder l'écran, consulter ou tenir la mémoire)
NEUTRAL = savoir.FORBIDDEN | {"se_souvenir", "lire_memoire", "memoriser", "oublier", "historique", "annuler",
                              "regle", "reglages"}
BASE_DOC = ("Répond à la proposition de garder une manipulation réussie comme procédure rejouable. À appeler "
            "quand il dit oui ou non à cette proposition : garder l'enregistre (elle se rejoue ensuite avec "
            "refaire), refuser l'écarte pour de bon, voir la décrit. Ne jamais garder sans son accord.")
_lock = threading.Lock()

SYSTEM = ("Tu décides si une manipulation faite par un assistant personnel vaut d'être gardée comme "
          "procédure rejouable. Tu réponds uniquement par un objet JSON valide, sans texte autour.")
PROMPT = """{nom} a demandé à son assistante : « {demande} »
Elle a répondu : « {reponse} »

Pour cela elle a appelé ces outils, dans l'ordre, tous avec succès :
{etapes}

Procédures déjà connues :
{connues}

Réponds par cet objet JSON :
{{"garder": true ou false, "nom": "...", "description": "...", "etapes": [1, 2], \
"parametres": [{{"nom": "...", "description": "...", "valeur": "..."}}]}}

- garder : true seulement si c'est une manipulation qu'il redemandera sans doute (piloter un logiciel, une \
suite d'actions habituelle, une routine) et qu'aucune procédure connue ne la couvre. false pour une question \
ponctuelle, une recherche d'information, des essais à tâtons, ou si le résultat dépend de ce que l'assistante \
a lu en route. Le plus souvent : false.
- nom : court, en minuscules, mots séparés par _ (ex. « sauvegarde_photos »).
- description : une phrase courte à l'infinitif, sans majuscule ni point, qui se lit après « J'ai réussi à » \
(ex. « ranger les photos du téléphone par mois »).
- etapes : les numéros des étapes utiles, dans l'ordre ; écarte les consultations et les essais inutiles.
- parametres : ce qui changera d'une fois sur l'autre (un nom, un dossier, une date, un destinataire, un \
texte). « valeur » est la valeur exacte vue dans les arguments ci-dessus, recopiée telle quelle. Liste vide \
si rien ne change."""


def _pending_file():
    return _config.DATA / "a_apprendre.json"


def _file():
    return _config.DATA / "propositions.json"


def _read(path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _write(path, items: list) -> None:
    _config.ecrire_json(path, items)


def proposals() -> list[dict]:
    return _read(_file())


def _enabled() -> bool:
    return bool(runtime.config.get("competences_automatiques", False))


def signature(steps: list[dict]) -> str:
    return ">".join(s["outil"] for s in steps)


def candidate(trace: list[dict]) -> list[dict]:
    """Les étapes rejouables d'une demande, ou une liste vide si elle n'est pas à proposer."""
    steps = [{"outil": str(s["outil"]).replace("mcp__jarvis__", ""), "arguments": s.get("arguments") or {}}
             for s in trace]
    if any(not s.get("ok") for s in trace) or any(s["outil"] in SKIP for s in steps):
        return []
    steps = [s for s in steps if s["outil"] not in NEUTRAL]
    if not MIN_STEPS <= len(steps) <= MAX_STEPS or isinstance(savoir.verifier(steps), str):
        return []
    sig = signature(steps)
    if any(p.get("signature") == sig for p in proposals()):             # déjà proposée : on n'insiste pas
        return []
    if any(signature(p.get("etapes", [])) == sig for p in savoir.load()):       # déjà couverte
        return []
    return steps


def note(question: str, answer: str, trace: list[dict] | None) -> None:
    """Appelé après chaque réponse : met de côté une demande qui a enchaîné plusieurs outils sans erreur."""
    question = " ".join(str(question).split())
    if not trace or not question or question.startswith("[") or not _enabled():
        return
    steps = candidate(trace)
    from . import souvenirs
    if not steps or souvenirs.secret(question + " " + json.dumps([s["arguments"] for s in steps], ensure_ascii=False)):
        return                                      # un mot de passe tapé pour lui ne devient jamais une étape gardée
    with _lock:
        items = [i for i in _read(_pending_file()) if signature(i["etapes"]) != signature(steps)]
        items.append({"quand": time.time(), "lui": question[:600], "elle": " ".join(str(answer).split())[:300],
                      "etapes": steps})
        _write(_pending_file(), items[-MAX_PENDING:])


def due(now: float | None = None) -> bool:
    if not _enabled():
        return False
    items = _read(_pending_file())
    if not items:
        return False
    now = time.time() if now is None else now
    last = max((float(p.get("quand", 0)) for p in proposals()), default=0)
    return now - float(items[-1].get("quand", 0)) >= IDLE and now - last >= GAP


def _swap(value, old: str, name: str):
    """Remplace la valeur vue par {nom} dans un argument (chaîne, nombre, liste ou objet)."""
    if isinstance(value, str):
        if value == old:
            return "{" + name + "}"
        return value.replace(old, "{" + name + "}") if len(old) >= 3 else value
    if isinstance(value, dict):
        return {k: _swap(v, old, name) for k, v in value.items()}
    if isinstance(value, list):
        return [_swap(v, old, name) for v in value]
    if not isinstance(value, bool) and isinstance(value, (int, float)) and str(value) == old:
        return "{" + name + "}"
    return value


def build(reply: str, steps: list[dict]) -> dict | None:
    """Lit l'avis du cerveau et fabrique la procédure à partir des étapes réellement exécutées.
    None si elle n'est pas à garder ou si la réponse est inexploitable."""
    m = re.search(r"\{.*\}", reply or "", flags=re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict) or data.get("garder") is not True:
        return None
    name = re.sub(r"[^a-z0-9_]+", "_", str(data.get("nom", "")).lower()).strip("_")[:40]
    text = " ".join(str(data.get("description", "")).split()).rstrip(".")[:160]
    if not name or len(text) < 6:
        return None
    wanted = data.get("etapes")
    wanted = [n for n in wanted if isinstance(n, int) and not isinstance(n, bool)] if isinstance(wanted, list) else []
    index = sorted({n for n in wanted if 1 <= n <= len(steps)}) or list(range(1, len(steps) + 1))
    kept = [{"outil": steps[n - 1]["outil"], "arguments": steps[n - 1]["arguments"], "attente": 0} for n in index]
    if len(kept) < MIN_STEPS:
        return None
    params = {}
    for p in data.get("parametres") or []:
        if not isinstance(p, dict):
            continue
        key = re.sub(r"\W+", "_", str(p.get("nom", "")).lower()).strip("_")[:30]
        old = str(p.get("valeur", ""))
        if not key or not old.strip() or key in params or "{" in old:
            continue
        swapped = [{**s, "arguments": _swap(s["arguments"], old, key)} for s in kept]
        if swapped != kept:                         # la valeur figurait bien dans les arguments
            kept = swapped
            params[key] = " ".join(str(p.get("description", "")).split())[:120] or key
    if isinstance(savoir.verifier(kept, params), str):
        return None
    known = {p["nom"] for p in savoir.load()} | {p["nom"] for p in proposals()}
    base, n = name, 2
    while name in known:
        name, n = f"{base}_{n}", n + 1
    return {"nom": name, "description": text, "parametres": params, "etapes": kept}


def question(proposal: dict) -> str:
    return (f"Au fait, j'ai réussi à {proposal['description']}, en {len(proposal['etapes'])} étapes. "
            "Je garde la manipulation pour la refaire d'un coup ? Dis-moi oui ou non quand tu veux.")


def refresh() -> None:
    """Glisse la proposition en attente dans la description de l'outil : c'est ainsi que le cerveau sait
    de quoi il parle quand il répond « oui, garde-la »."""
    waiting = [p for p in proposals() if p.get("etat") == "proposee"]
    listing = "\n".join(f"- {p['nom']} : {p['description']}" for p in waiting[-3:]) or "(aucune)"
    doc = f"{BASE_DOC}\nPropositions en attente de sa réponse :\n{listing}"
    t = TOOLS.get("proposition_procedure")
    if t is not None and t.description != doc:
        t.description = doc
        registry.dirty = True


def run(core) -> dict | None:
    """Examine la plus récente des manipulations mises de côté et, si elle vaut d'être gardée, pose la
    question une fois. Renvoie la proposition faite."""
    lock = getattr(core, "lock", None)
    if lock is not None:                            # jamais pendant une demande
        if not lock.acquire(blocking=False):
            return None
        lock.release()
    with _lock:
        items = _read(_pending_file())
        _write(_pending_file(), [])
    items = [i for i in items if time.time() - float(i.get("quand", 0)) < STALE]
    side = getattr(core.brain, "side", None)
    if not items or side is None:
        return None
    item = items[-1]
    steps = candidate([{**s, "ok": True} for s in item["etapes"]])      # entre-temps apprise ou proposée ?
    if not steps:
        return None
    a = runtime.config.get("assistant", {})
    prompt = PROMPT.format(
        nom=a.get("appellation", "L'utilisateur"), demande=item["lui"], reponse=item["elle"],
        etapes="\n".join(f"{n}. {s['outil']} {json.dumps(s['arguments'], ensure_ascii=False)[:500]}"
                         for n, s in enumerate(steps, 1)),
        connues="\n".join(f"- {p['nom']} : {p['description']}" for p in savoir.load()) or "(aucune)")
    try:
        reply = side(prompt, SYSTEM)
    except Exception as e:
        runtime.log("erreur", f"compétences : {type(e).__name__} : {str(e)[:200]}")
        return None
    proposal = build(reply, steps)
    record = {"signature": signature(steps), "quand": time.time(), "demande": item["lui"][:200]}
    if proposal is None:                            # jugée sans intérêt : on ne la réexaminera pas
        _write(_file(), (proposals() + [{**record, "etat": "ecartee", "quand": 0}])[-200:])
        return None
    proposal = {**record, **proposal, "etat": "proposee"}
    _write(_file(), (proposals() + [proposal])[-200:])
    refresh()
    runtime.log("competence", f"proposée : {proposal['nom']} ({len(proposal['etapes'])} étapes)")
    core.notify(question(proposal))
    return proposal


@tool("proposition_procedure", BASE_DOC,
      {"decision": {"type": "string", "enum": ["garder", "refuser", "voir"]},
       "nom": {"type": "string", "description": "Nom de la proposition ; vide = la plus récente."}},
      ["decision"])
def proposition_procedure(decision: str, nom: str = "") -> str:
    items = proposals()
    waiting = [p for p in items if p.get("etat") == "proposee" and (not nom or p.get("nom") == nom)]
    if not waiting:
        return "Aucune proposition en attente."
    p = waiting[-1]
    if decision == "voir":
        steps = "\n".join(f"{n}. {s['outil']} {json.dumps(s['arguments'], ensure_ascii=False)[:200]}"
                          for n, s in enumerate(p["etapes"], 1))
        params = ", ".join(p["parametres"]) or "aucun"
        return f"{p['nom']} : {p['description']} (paramètres : {params})\n{steps}"
    if decision == "garder":
        out = savoir.apprendre_procedure(p["nom"], p["description"][:1].upper() + p["description"][1:] + ".",
                                         p["etapes"], p["parametres"])
        if out.startswith("ERREUR"):
            return out
        p["etat"] = "gardee"
    elif decision == "refuser":
        p["etat"] = "refusee"
        out = "Entendu, je ne la garde pas et je ne la reproposerai pas."
    else:
        return "ERREUR : décision attendue : garder, refuser ou voir."
    _write(_file(), items)
    refresh()
    return out


refresh()
