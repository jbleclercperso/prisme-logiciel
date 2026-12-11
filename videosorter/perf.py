"""Le chien de garde : mesure les gels de l'interface, et dit ce qui les precede.

« C'est lent » ne se corrige pas ; « l'interface s'est figee 4,2 s juste
apres wall.play » se corrige. Un battement toutes les 50 ms : s'il arrive en
retard, c'est que le fil d'interface etait occupe -- on note combien de
temps, et la derniere action marquee avant.

Deux niveaux. Un « a-coup » (a partir de 0,15 s) se sent sans bloquer ; un
« gel » (a partir de 0,5 s) arrete tout. L'ancien battement, toutes les
250 ms avec un seuil de 0,8 s, ne voyait aucun des a-coups de 0,1 a 0,5 s
qu'on ressent pourtant en naviguant -- impossible de les classer.
"""
from __future__ import annotations

import queue
import sys
import threading
import time
import traceback
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QTimer

from .config import PRIVATE_DIR

LOG = PRIVATE_DIR / "gel.log"
BEAT = 0.25       # secondes entre deux battements (4 reveils par seconde, pas 20)
HICCUP = 0.15     # retard a partir duquel on parle d'a-coup
STALL = 0.5       # retard a partir duquel on parle de gel
# Au-dela, les a-coups ne sont plus ecrits : une seance qui en accumule des
# milliers a deja dit ce qu'elle avait a dire, et le journal doit rester lisible.
MAX_HICCUP_LINES = 500
# Au-dela de ce retard, une sentinelle (un autre fil) releve ce que faisait le
# fil de l'interface : l'etiquette de la derniere action datait souvent de
# plusieurs minutes et n'accusait personne.
SAMPLE_AFTER = 0.3


def _ours(frame) -> list:
    """Les trames de Prisme sur la pile, de la plus profonde a la plus haute.

    Lues sur les trames elles-memes : `traceback.extract_stack` relisait les
    sources par `linecache` -- des lectures de fichiers en plein gel.
    """
    every, ours = [], []
    while frame is not None:
        code = frame.f_code
        name = code.co_filename.replace(chr(92), "/")
        spot = f"{name.rsplit('/', 1)[-1]}:{frame.f_lineno} {code.co_name}"
        every.append(spot)
        if "videosorter" in name or name.endswith("main.py"):
            ours.append(spot)
        frame = frame.f_back
    return ours or every[:2]


def _where(frame) -> str:
    """Les dernieres fonctions de Prisme sur la pile : « window.py:4521
    on_patch < board.py:900 set_items »."""
    return " < ".join(_ours(frame)[:4])


def _others(frames: dict, skip: set) -> str:
    """Ce que font les autres fils dans le code de Prisme, au meme instant.

    Un gel vient souvent d'eux : un fil de fond qui garde le verrou de Python
    fige l'interface, et la pile de l'interface n'accuse alors qu'un innocent.
    Les fils au repos (aucune trame de Prisme en tete) sont passes.
    """
    names = {t.ident: t.name for t in threading.enumerate()}
    said = []
    for ident, frame in frames.items():
        if ident in skip:
            continue
        code = frame.f_code.co_filename.replace(chr(92), "/")
        ours = _ours(frame)
        # Un fil endormi (attente d'une file, d'un verrou) a pour trame la
        # plus profonde un module de Python, pas de Prisme : sans interet.
        if "videosorter" not in code or not ours:
            continue
        said.append(f"{names.get(ident, '?')} @ {' < '.join(ours[:2])}")
        if len(said) == 4:
            break
    return " ; ".join(said)


class Watchdog(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.last_action = "démarrage"
        self.last_at = time.monotonic()
        self._beat = time.monotonic()
        self.stalls = 0          # gels
        self.hiccups = 0         # a-coups
        self.worst = 0.0
        self.timer = QTimer(self)
        # Grossier suffit a 250 ms (5 % de derive : 12 ms, loin du seuil des
        # a-coups) et n'oblige pas Windows a affiner son horloge pour tout le
        # systeme, comme le faisait le battement precis de 50 ms.
        self.timer.setTimerType(Qt.CoarseTimer)
        # Ce que la sentinelle a releve pendant le retard en cours :
        # (battement, premiere pile, derniere pile, autres fils, silence).
        self._sample: tuple | None = None
        # Les lignes a ecrire : posees par l'interface, ecrites par la
        # sentinelle. Ecrire depuis `_tick` (ouvrir, ecrire, fermer) figeait
        # l'interface a son tour -- 18 s relevees dans `_say` lui-meme.
        self._lines: queue.SimpleQueue = queue.SimpleQueue()
        self._main = threading.main_thread().ident
        self._sentinel: threading.Thread | None = None
        self.timer.setInterval(int(BEAT * 1000))
        self.timer.timeout.connect(self._tick)

    def start(self, root: str = "") -> None:
        """Ouvre le journal sur une ligne d'en-tete, puis se met a battre.

        Sans elle, on ne distinguait pas une seance de tri d'une autre — ni
        d'un passage du jeu de tests — et les lignes de plusieurs jours se
        melaient sans qu'on sache laquelle regarder.
        """
        self._beat = time.monotonic()
        self._say(f"--- {datetime.now():%d/%m %H:%M:%S}  ouverture"
                  + (f" — racine {root}" if root else "") + " ---")
        self.timer.start()
        if self._sentinel is None:
            self._sentinel = threading.Thread(target=self._watch, daemon=True,
                                              name="prisme-sentinelle")
            self._sentinel.start()

    def _watch(self) -> None:
        """Hors du fil de l'interface : s'il tarde, on note ou il en est.

        Releve tant que le retard dure, et non une seule fois : sur un long
        gel, la pile prise a 0,3 s accusait la fonction du debut (15 s
        « dans » un `addItem`), pas celle qui coutait. On garde la premiere
        et la derniere. On note aussi les autres fils, et combien de temps
        la sentinelle elle-meme n'a pas pu tourner : si elle se tait, c'est
        qu'un appel gardait le verrou de Python, et aucune pile ne le dira.
        """
        woke = time.monotonic()
        while True:
            time.sleep(0.1)
            now = time.monotonic()
            mute, woke = now - woke - 0.1, now
            self._flush()
            # Rien de Qt ici (on n'est pas dans son fil) : seulement l'heure
            # du dernier battement. Au-dela de 10 min de silence, la minuterie
            # est arretee (Prisme reduit) : rien a relever.
            beat = self._beat
            if not SAMPLE_AFTER <= now - beat - BEAT < 600:
                continue
            try:
                frames = sys._current_frames()
                frame = frames.get(self._main)
                here = _where(frame) if frame is not None else ""
                others = _others(frames, {self._main, threading.get_ident()})
                del frames, frame
            except Exception:  # noqa: BLE001
                here, others = "?", ""
            kept = self._sample
            if kept is not None and kept[0] == beat:
                self._sample = (beat, kept[1], here, others or kept[3], max(kept[4], mute))
            else:
                self._sample = (beat, here, here, others, max(mute, 0.0))

    def _flush(self) -> None:
        """Ecrit les lignes en attente (fil de la sentinelle)."""
        lines = []
        while True:
            try:
                lines.append(self._lines.get_nowait())
            except queue.Empty:
                break
        if lines:
            self._write(lines)

    @staticmethod
    def _write(lines: list) -> None:
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            fresh = not LOG.exists() or LOG.stat().st_size == 0
            # Un BOM a la creation : le Bloc-notes rend alors « figée », et
            # non « figÃ©e ».
            with open(LOG, "a", encoding="utf-8-sig" if fresh else "utf-8") as out:
                out.write("\n".join(lines) + "\n")
        except OSError:
            pass

    def _say(self, line: str) -> None:
        """Pose une ligne pour le journal ; la sentinelle l'ecrit. Avant
        qu'elle tourne (ou dans un test sans elle), on ecrit sur place."""
        if self._sentinel is None or not self._sentinel.is_alive():
            return self._write([line])
        self._lines.put(line)

    def mark(self, action: str) -> None:
        """A appeler avant tout ce qui pourrait couter : on saura quoi accuser."""
        self.last_action = action
        self.last_at = time.monotonic()

    def _tick(self) -> None:
        now = time.monotonic()
        closing = self._beat
        late = now - closing - BEAT
        self._beat = now
        sample, self._sample = self._sample, None
        if late < HICCUP:
            return
        since = now - self.last_at
        where = ""
        # Un releve d'un autre battement (la sentinelle ecrivait pendant
        # qu'on remettait a zero) n'a rien a dire de ce retard-ci.
        if sample is not None and sample[0] == closing:
            _beat, first, last, others, mute = sample
            if first:
                where = f" — dans : {first}"
            if last and last != first:
                where += f" — puis : {last}"
            if others:
                where += f" — autres fils : {others}"
            if mute >= 0.3:
                where += f" — verrou de Python tenu {mute:.1f} s"
        if late < STALL:
            self.hiccups += 1
            if self.hiccups <= MAX_HICCUP_LINES:
                self._say(f"{datetime.now():%d/%m %H:%M:%S}  à-coup {late:.2f} s"
                          f"  — dernière action : {self.last_action}"
                          f" (il y a {since:.1f} s){where}")
            return
        self.stalls += 1
        self.worst = max(self.worst, late)
        self._say(f"{datetime.now():%d/%m %H:%M:%S}  interface figée {late:.1f} s"
                  f"  — dernière action : {self.last_action}"
                  f" (il y a {since:.1f} s){where}")


WATCH = Watchdog()


def mark(action: str) -> None:
    WATCH.mark(action)
