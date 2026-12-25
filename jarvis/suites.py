"""Ce qui attend encore un mot de JB (0.45, tous les lots ensemble) : numéros ou grille à l'écran, page qui défile, mail
montré, rappel ou modèles proposés, souvenir dont on parle. La boucle vocale s'en sert deux fois : « stop », « laisse
tomber », « non merci » répondent d'abord à ce qui attend (ils mettaient en veille, et la page défilait toujours, le mail
restait prêt à partir) ; et elle écoute assez longtemps pour entendre « 12 » ou « stop »."""
from __future__ import annotations

import contextlib
import time

from .direct import fold


def _numeros_ou_defilement(orig: str, f: str) -> bool:
    from .gestes_voix import attendu
    return attendu(orig)


def _mail(orig: str, f: str) -> bool:
    from . import composes_voix
    return composes_voix.suite_brouillon(orig, f) is not None


def _rappel(orig: str, f: str) -> bool:
    from . import engagements, memoire_voix
    return bool((memoire_voix.OUI.fullmatch(f) or memoire_voix.NON.fullmatch(f)) and engagements.en_attente())


def _routine(orig: str, f: str) -> bool:
    from . import habitudes, habitudes_voix as v
    return bool((v.OUI.fullmatch(f) or v.NON.fullmatch(f)) and habitudes.routine_en_attente())


def _modeles(orig: str, f: str) -> bool:
    from . import modeles_voix as m
    p = m._plat(f)
    return bool(m.propose["conseil"] and time.time() - m.propose["t"] < m.ATTENTE_OUI and (m.OUI.match(p) or m.NON.match(p)))


def _souvenir(orig: str, f: str) -> bool:
    from . import memoire_voix
    from .tools import souvenirs
    return bool(memoire_voix.OUBLIE.fullmatch(f) and (souvenirs.cites() or souvenirs.a_relire()))


@contextlib.contextmanager
def _prochaine_demande():
    """« Rien d'autre demandé depuis » se compte en demandes : on juge comme si la phrase en était déjà une, sinon le
    filtre dirait oui et l'ordre direct, une demande plus tard, non."""
    from .tools.registry import runtime
    n = 1 if runtime.suivi is None else 0
    runtime.demande += n
    try:
        yield
    finally:
        runtime.demande -= n


def repond(text: str) -> bool:
    """Cette phrase répond-elle à ce qui attend ? Alors elle n'est ni un « va dormir », ni du bavardage."""
    orig = " ".join(str(text or "").replace("’", "'").split())
    f = fold(orig)
    if not f or len(f.split()) > 20:
        return False
    with _prochaine_demande():
        for essai in (_numeros_ou_defilement, _mail, _rappel, _routine, _modeles, _souvenir):
            try:
                if essai(orig, f):
                    return True
            except Exception as e:
                print(f"[suites] {essai.__name__} : {type(e).__name__}: {e}")
    return False


def delai() -> float:
    """Secondes d'écoute à garder ouvertes, sans « Jarvis », pour ce qui attend ; 0 : rien n'attend."""
    from .tools import gestes, mail, numeros
    try:
        if gestes.defilement.actif():
            return gestes.CONTINU["max"]
        if numeros.actif():
            return numeros.DUREE
        with _prochaine_demande():
            if mail.brouillon_frais():
                return 45.0
    except Exception as e:
        print(f"[suites] délai : {type(e).__name__}: {e}")
    return 0.0
