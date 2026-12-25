"""Ordres directs du fil de la conversation (0.45), sans modèle : « on en était où ? » quand la réponse a été préparée au
calme (fil.py). Rien de prêt, ou quelque chose a été dit depuis : None, le cerveau répond avec ses notes devant lui."""
from __future__ import annotations

import re

from .direct import Order

_NET = re.compile(r"\b(?:internet|google|le net|le web|forums?)\b")
RECENT = 600.0              # secondes : au-delà, « va voir sur internet » ne parle plus de sa dernière question


def match(orig: str, f: str, config: dict) -> Order | None:
    from . import fil
    if len(f.split()) > 14 or not fil.OU.fullmatch(f):
        return None
    from .tools.registry import runtime
    f0 = getattr(fil._local(runtime.core), "fil", None) if runtime.core is not None else None
    if not isinstance(f0, fil.Fil) or not f0.frais() or f0.fond()[-1:] != f0.echanges[-1:]:
        return None
    return Order("fil", reply=f0.reprise)


def au_cerveau(f: str) -> bool:
    """« va voir sur internet » juste après une question : c'est elle qu'il faut chercher, pas Google qu'il faut ouvrir."""
    if len(f.split()) > 9 or not _NET.search(f):
        return False
    from . import effort, fil
    from .tools.registry import runtime
    e = effort.juger(f)
    return runtime.core is not None and e.sans_sujet and e.niveau == effort.APPROFONDI and bool(fil.sujet(fil._local(runtime.core), age=RECENT))
