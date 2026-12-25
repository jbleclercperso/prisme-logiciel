"""Demande posée pendant que ComfyUI génère, sans petit modèle réglé (`resident: non`) : charger le modèle par-dessus
sature la carte et la mémoire du PC (gels, écrans bleus). La demande est gardée, et Jarvis y répond dès que ComfyUI a
fini. Les ordres directs (volume, ouvrir, minuteur…) ne passent pas par ici : ils n'ont pas besoin du modèle."""
from __future__ import annotations

import re
import threading
import time

GARDEE = "ComfyUI est en train de créer : je garde ta demande et j'y réponds dès qu'il a fini."
OUBLIEE = "D'accord, j'oublie ce que tu m'avais demandé."
MAX, PEREMPTION_S, PAS_S, CALME_S = 5, 3 * 3600, 3.0, 4.0
_OUBLIE = re.compile(r"^(?:non[ ,]+)?(?:laisse tomber|oublie(?: ca| ma (?:question|demande)| mes (?:questions|demandes))?|"
                     r"annule(?: ma (?:question|demande))?|plus la peine|c'est plus la peine)[ .!]*$")

_file: list[dict] = []
_verrou = threading.Lock()
_fil: threading.Thread | None = None


def concerne(core) -> bool:
    """Le modèle local devrait-il se charger par-dessus une génération ? (cerveau en ligne, petit modèle réglé : non)"""
    from . import ressources
    b = getattr(core.brain, "local", None) or core.brain
    if not hasattr(b, "_prewarm"):                      # pas un cerveau local
        return False
    return ressources.doit_attendre(core.config, b.profile["modele"])


def garder(core, text: str, channel=None, pieces=None) -> str:
    global _fil
    with _verrou:
        if not any(d["texte"] == text for d in _file):
            _file.append({"texte": text, "canal": channel, "pieces": list(pieces or []), "t": time.time()})
            del _file[:-MAX]
        if _fil is None or not _fil.is_alive():
            _fil = threading.Thread(target=_suivre, args=(core,), daemon=True, name="demandes-gardees")
            _fil.start()
    return GARDEE


def oublier(text: str) -> str | None:
    """« laisse tomber » alors qu'une demande attend : elle est retirée. None : rien n'attend, ou autre chose de dit."""
    from .core import plain
    with _verrou:
        if not _file or not _OUBLIE.match(plain(text)):
            return None
        _file.clear()
    return OUBLIEE


def _suivre(core) -> None:
    global _fil
    libre = 0.0
    while True:
        with _verrou:
            _file[:] = [d for d in _file if time.time() - d["t"] < PEREMPTION_S]
            if not _file:
                _fil = None                             # sous le verrou : une demande gardée maintenant relance un fil
                return
        try:
            occupe = concerne(core)
        except Exception as e:
            print(f"[attente] {type(e).__name__}: {e}")
            occupe = False
        if occupe:
            libre = 0.0
        elif not libre:
            libre = time.monotonic()
        if occupe or time.monotonic() - libre < CALME_S:        # entre deux créations d'une série, il n'a pas fini
            time.sleep(PAS_S)
            continue
        with _verrou:
            d = _file.pop(0) if _file else None
        if d:
            _repondre(core, d)


def _repondre(core, d: dict) -> None:
    try:
        rep = core.ask(d["texte"], channel=d["canal"], pieces=d["pieces"])
    except Exception as e:
        print(f"[attente] {type(e).__name__}: {e}")
        rep = "je n'ai pas réussi à répondre, redemande-moi."
    if not rep or rep == GARDEE:                        # ComfyUI a repris : elle est de nouveau gardée
        return
    court = d["texte"] if len(d["texte"]) <= 80 else d["texte"][:77].rstrip() + "…"
    message = f"Tu m'avais demandé : « {court} ». {rep}"
    try:
        if d["canal"] is not None:
            d["canal"].notify(message)
        else:
            core.notify(message)
    except Exception as e:
        print(f"[attente] {type(e).__name__}: {e}")
