"""Le bilan : Jarvis relit ce qui s'est passé depuis son dernier bilan et en tire des leçons toute seule.
Elle retient les informations durables, enregistre les manipulations qui ont marché, et note ce qui a raté
et pourquoi. C'est ce qui la fait progresser sans qu'on ait à lui dire « retiens ça »."""
from __future__ import annotations

import json
import time

from .. import config as _config
from .registry import runtime, tool

MIN_LINES = 12          # en dessous, pas assez de matière pour un bilan automatique
MAX_CHARS = 14000


def _state_file():
    return _config.DATA / "bilan.json"


def _state() -> dict:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"dernier": "", "quand": 0}


def new_lines() -> list[str]:
    """Lignes du journal écrites depuis le dernier bilan (hors bilans eux-mêmes)."""
    try:
        lines = (_config.DATA / "journal.log").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    import re
    last = _state().get("dernier", "")
    dated = [ln for ln in lines if re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \[", ln)]
    fresh = [ln for ln in dated if ln[:19] > last] if last else dated
    return [ln for ln in fresh if "[Bilan automatique]" not in ln]


def due() -> bool:
    """Un bilan automatique par jour au plus, et seulement s'il y a eu assez d'échanges."""
    if not runtime.config.get("bilan_automatique", True):
        return False
    if time.time() - float(_state().get("quand", 0)) < 20 * 3600:
        return False
    return len(new_lines()) >= MIN_LINES


def run(core) -> str:
    lines = new_lines()
    if not lines:
        return "Rien de nouveau depuis mon dernier bilan."
    text = "\n".join(lines)[-MAX_CHARS:]
    prompt = (
        "[Bilan automatique] Voici le journal de ce qui s'est passé depuis ton dernier bilan : ses demandes "
        "(vous), tes réponses (jarvis), tes actions (outil) et les erreurs de tes outils (erreur).\n\n"
        f"{text}\n\n"
        "Tires-en les leçons, en agissant avec tes outils :\n"
        "1. Informations durables qu'il a données ou qui ressortent clairement (préférences, habitudes, "
        "personnes, dossiers, façons de faire) et que tu n'as pas déjà en mémoire : enregistre-les avec "
        "memoriser, une par appel, formulées pour être utiles plus tard. N'invente rien, ne retiens pas "
        "l'anecdotique.\n"
        "2. Manipulations en plusieurs étapes qui ont réussi et qu'il redemandera : si aucune procédure ne "
        "les couvre, enregistre-les avec apprendre_procedure.\n"
        "3. Ce qui a raté : demandes mal comprises, outils en erreur, réponses qu'il a dû corriger. Pour "
        "chaque raté récurrent ou important, enregistre avec memoriser une consigne courte qui t'évitera de "
        "le refaire (commence-la par « Leçon : »).\n"
        "Réponds ensuite par un bilan de cinq lignes au plus : ce que tu as retenu, ce que tu as appris à "
        "faire, ce qui a raté et ce que tu ne sais toujours pas faire. Sois factuelle, sans te justifier.")
    answer = core.ask(prompt)
    folder = _config.DATA / "bilans"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{time.strftime('%Y-%m-%d_%H%M')}.md").write_text(
        f"# Bilan du {time.strftime('%d/%m/%Y %H:%M')}\n\n{answer}\n\n({len(lines)} lignes de journal relues)\n",
        encoding="utf-8")
    # tout ce qui est écrit jusqu'à maintenant est considéré comme relu, y compris ce bilan lui-même
    _state_file().write_text(json.dumps({"dernier": time.strftime("%Y-%m-%d %H:%M:%S"), "quand": time.time()}),
                             encoding="utf-8")
    return answer


@tool("faire_le_bilan",
      "Relit ce qui s'est passé depuis le dernier bilan et en tire les leçons : informations à retenir, "
      "manipulations à enregistrer, ratés à ne pas refaire. Pour « fais ton bilan », « qu'as-tu appris ».")
def faire_le_bilan() -> str:
    import threading
    core = runtime.core
    if core is None:
        return "ERREUR : indisponible ici."
    if not new_lines():
        return "Rien de nouveau depuis le dernier bilan."

    def later() -> None:                 # après la réponse en cours : le bilan est une demande à part entière
        time.sleep(1.0)
        core.notify(run(core))

    threading.Thread(target=later, daemon=True).start()
    return "Bilan lancé : le résultat sera annoncé dans un instant. Réponds seulement « Je fais mon bilan. »"
