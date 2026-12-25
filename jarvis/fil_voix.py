"""Ordres directs du fil de la conversation (0.45), sans modèle : « on en était où ? » quand la réponse a été préparée au
calme (fil.py). Rien de prêt, ou quelque chose a été dit depuis : None, le cerveau répond avec ses notes devant lui."""
from __future__ import annotations

from .direct import Order


def match(orig: str, f: str, config: dict) -> Order | None:
    from . import fil
    if len(f.split()) > 14 or not fil.OU.fullmatch(f):
        return None
    from .tools.registry import runtime
    f0 = getattr(fil._local(runtime.core), "fil", None) if runtime.core is not None else None
    if not isinstance(f0, fil.Fil) or not f0.frais() or f0.fond()[-1:] != f0.echanges[-1:]:
        return None
    return Order("fil", reply=f0.reprise)
