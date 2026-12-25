"""Le presse-papiers de Windows (0.45). Un autre programme (historique Win+V, Office, un gestionnaire) le tient parfois une
seconde : « OpenClipboard » échoue alors sans raison. Quelques essais avant de renoncer."""
from __future__ import annotations

import time

ESSAIS, PAUSE = 5, 0.2


def _essayer(fn, *a):
    for i in range(ESSAIS):
        try:
            return fn(*a)
        except Exception as e:
            occupe = "clipboard" in f"{type(e).__name__} {e}".lower() or "presse-papiers" in str(e).lower()
            if not occupe or i == ESSAIS - 1:
                raise
            time.sleep(PAUSE)


def copier(texte: str) -> None:
    import pyperclip
    _essayer(pyperclip.copy, texte)


def lire() -> str:
    import pyperclip
    return _essayer(pyperclip.paste)
