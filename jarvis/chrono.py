"""Chronomètre d'une demande, étape par étape : écoute, transcription, cerveau, outils, voix.

Une ligne « [chrono] » par demande, écrite dans data/console.log, pour mesurer chez soi où part le temps.
Rien n'est envoyé ailleurs ; si l'écriture échoue, la demande n'en souffre pas.
"""
from __future__ import annotations

import sys
import threading
import time

_lock = threading.Lock()
current: "Chrono | None" = None         # chronomètre de la demande en cours (une seule à la fois)


class Chrono:
    def __init__(self, ecoute: dict | None = None):
        self.t0 = time.monotonic()      # instant où la phrase est finie d'enregistrer (ou tapée)
        self.ecoute = dict(ecoute or {})
        self.etapes: dict[str, float] = {}
        self.outils, self.nb_outils = 0.0, 0
        self.voix_debut: float | None = None
        self.voix_fin: float | None = None
        self.voie = "cerveau"           # cerveau | direct (ordre reconnu sans IA)
        self.texte, self.modele, self.reponse = "", "", ""     # 20/12 : journal de chaque ordre (journal_ordres)
        self.outils_detail: list = []   # (nom, lancé à … s, durée, réussi)

    def mesure(self, nom: str, secondes: float) -> None:
        self.etapes[nom] = self.etapes.get(nom, 0.0) + max(0.0, secondes)

    def outil(self, secondes: float, nom: str = "", ok: bool = True) -> None:
        with _lock:
            self.outils += max(0.0, secondes)
            self.nb_outils += 1
            if nom:
                self.outils_detail.append((nom, time.monotonic() - secondes - self.t0, secondes, ok))

    def premier_son(self) -> None:
        if self.voix_debut is None:
            self.voix_debut = time.monotonic()

    def ressenti(self) -> float | None:
        """0.45 : ce que JB attend vraiment, de la fin de sa parole au premier son (fin de phrase, transcription et
        attentes comprises). None si la demande n'est pas venue par la voix. t0 ne bouge pas : les anciennes séries
        (« premiers mots à ») restent comparables."""
        fin = self.ecoute.get("t_fin")
        if fin is None or self.voix_debut is None:
            return None
        return max(0.0, self.voix_debut - (fin - float(self.ecoute.get("fin") or 0.0)))

    def ligne(self) -> str:
        e, parts = self.ecoute, []
        if e.get("parole") is not None:
            parts.append(f"parole {e['parole']:.1f} s")
        if e.get("fin") is not None:
            parts.append(f"fin de phrase {e['fin']:.2f} s ({e.get('fin_par', 'silence')})")
        if e.get("transcription") is not None:
            parts.append(f"transcription {e['transcription']:.2f} s ({e.get('modele', '?')})")
        if self.voie == "direct":
            parts.append(f"ordre direct {self.etapes.get('direct', 0.0):.2f} s")
        elif "cerveau" in self.etapes:
            pense = max(0.0, self.etapes["cerveau"] - self.outils)
            parts.append(f"cerveau {pense:.2f} s")
        if self.nb_outils:
            parts.append(f"outils {self.outils:.2f} s ({self.nb_outils})")
        if self.voix_debut is not None:
            parts.append(f"premiers mots à {self.voix_debut - self.t0:.2f} s")
            if self.voix_fin is not None:
                parts.append(f"voix {self.voix_fin - self.voix_debut:.1f} s")
        ressenti = self.ressenti()
        if ressenti is not None:
            parts.append(f"délai ressenti {ressenti:.2f} s")
        return "[chrono] " + " | ".join(parts)


def outil_nomme(secondes: float, nom: str, ok: bool) -> None:
    c = current
    if c is not None:
        c.outil(secondes, nom, ok)


def begin(ecoute: dict | None = None) -> Chrono:
    global current
    current = Chrono(ecoute)
    return current


def outil(secondes: float) -> None:
    c = current
    if c is not None:
        c.outil(secondes)


def premier_son() -> None:
    c = current
    if c is not None:
        c.premier_son()


def finish(write=None) -> str:
    """Clôt la demande en cours et écrit sa ligne. Renvoie la ligne ("" s'il n'y avait rien à mesurer)."""
    global current
    c, current = current, None
    if c is None:
        return ""
    if c.voix_debut is not None and c.voix_fin is None:
        c.voix_fin = time.monotonic()
    line = c.ligne()
    (write or _write)(line)
    try:
        from . import journal_ordres
        journal_ordres.noter(c)
    except Exception:
        pass
    return line


def _write(line: str) -> None:
    print(line)
    out = sys.stdout
    if getattr(out, "name", "").replace("\\", "/").endswith("data/console.log"):
        return                          # lancé sans terminal : print va déjà dans console.log
    try:
        from .config import DATA
        DATA.mkdir(exist_ok=True)
        with open(DATA / "console.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%d/%m %H:%M:%S')} {line}\n")
    except OSError:
        pass
