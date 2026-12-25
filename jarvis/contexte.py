"""La fenêtre du modèle local (0.45) : plus grande quand la carte graphique a la place, choisie UNE fois, au chargement.

Changer de fenêtre en route fait recharger le modèle par Ollama (34 s mesurées pour un 14 milliards) : une fois choisie,
elle ne bouge plus tant que le modèle reste en mémoire. S'il y est déjà quand Jarvis démarre, sa fenêtre est reprise telle
quelle. Le petit modèle résident garde la sienne (resident_contexte) : il doit laisser la place aux autres.

Réglages (config.yaml, cerveau) : ollama_contexte = 16384, où tient une vraie conversation (JB, 21/12) ; 8192 si la carte ne
peut pas ; fenetre_auto: false = toujours ollama_contexte ; contexte: 32768 dans un profil = imposée.
Une fenêtre mesurée pour un modèle, ou celle du gros modèle qui a la carte pour lui seul (grand.py), passe devant le calcul.
"""
from __future__ import annotations

import threading

from . import config as _config
from . import local

VOULUE = 16384
BASE = 8192                 # le repli, quand la carte n'a pas la place
# fenêtre -> place à laisser libre en plus sur la carte (Mo) : la reconnaissance vocale se charge souvent après, et ComfyUI a
# besoin du reste. La plus grande n'est prise que sur une carte vraiment large.
TAILLES = ((32768, 5000), (16384, 1300))
PART_EXPERTS = 0.80         # un modèle à experts supporte de déborder un peu : 16384 si 80 % au moins reste sur la carte
MAXI = 65536
_tenues: dict[str, int] = {}
_verrou = threading.Lock()


def _cle(modele: str) -> str:
    n = str(modele).strip().lower()
    return n if ":" in n.rsplit("/", 1)[-1] else n + ":latest"


def _defaut(config: dict, modele: str = "") -> int:
    from . import ressources
    c = config.get("cerveau") or {}
    try:
        if modele and ressources.est_resident(config, modele):
            return int(c.get("resident_contexte") or BASE)
        return int(c.get("ollama_contexte") or VOULUE)
    except (TypeError, ValueError):
        return VOULUE


def _imposee(config: dict, modele: str) -> int:
    """La fenêtre que JB a écrite lui-même dans le profil de ce modèle, ou 0."""
    for p in ((config.get("cerveau") or {}).get("profils") or {}).values():
        if isinstance(p, dict) and p.get("contexte") and local.same(str(p.get("modele") or ""), modele):
            try:
                return int(p["contexte"])
            except (TypeError, ValueError):
                return 0
    return 0


def _mesuree(config: dict, modele: str) -> int:
    """Celle que « installe le meilleur modèle » a mesurée pour lui (réglages) ; 0 : aucune."""
    try:
        return int(getattr(_config, "fenetre_de", lambda *a: 0)(config, modele) or 0)
    except (TypeError, ValueError):
        return 0


def _du_gros(config: dict, modele: str) -> int:
    """Celle du gros modèle qui a la carte pour lui seul (grand.py) ; 0 : ce n'est pas lui."""
    try:
        from . import grand
        gros, n = grand.cible(config)
        return int(n or 0) if gros and local.same(gros, modele) else 0
    except Exception:                                   # lot absent, ou configuration réduite d'un essai
        return 0


def pour(config: dict, modele: str, profil: dict | None = None) -> int:
    """La fenêtre de ce modèle, sans rien demander à personne : celle qui est tenue, sinon celle des réglages."""
    tenue = _mesuree(config, modele) or _tenues.get(_cle(modele))
    if tenue:
        return tenue
    p = profil or {}
    if p.get("contexte") and (not p.get("modele") or local.same(str(p["modele"]), modele)):
        return int(p["contexte"])
    return _imposee(config, modele) or _defaut(config, modele)


def _libre(config: dict, modele: str, loaded: list[dict]) -> tuple[int, int]:
    """(poids du modèle, place qu'il peut prendre sur la carte), en Mo ; (0, 0) si rien n'est mesurable. Même compte que
    ressources.chargeable : ce qu'il occupe déjà et le résident, qui lui cède sa place, comptent comme libres."""
    from . import ressources
    mo = next((v for k, v in ressources._installes(config).items() if local.same(k, modele)), 0)
    cards = ressources.cartes(cache=5)
    if not mo or not cards or not cards[0].get("total"):
        return 0, 0
    res = ressources.resident(config)
    rendu = sum(m["carte"] for m in loaded if local.same(m["nom"], modele) or (res and local.same(m["nom"], res)))
    return mo, round(cards[0]["total"] - cards[0]["utilise"] - 500 + rendu / ressources.MO)


def _choisir(config: dict, modele: str, loaded: list[dict]) -> int:
    from . import ressources
    voulue = _defaut(config, modele)
    if voulue != VOULUE or (config.get("cerveau") or {}).get("fenetre_auto", True) is False:
        return voulue                               # il a choisi lui-même, ou c'est le résident
    mo, libre = _libre(config, modele, loaded)
    if not mo:
        return voulue                               # pas de carte, ou poids inconnu
    for taille, marge in TAILLES:
        if ressources.besoin_mo(mo, taille) + marge <= libre:
            return taille
    if ressources.est_moe(config, modele) and libre >= PART_EXPERTS * ressources.besoin_mo(mo, 16384):
        # il déborde un peu : ce qui dépasse doit tenir en mémoire vive, sinon la petite fenêtre, qui le laisse au moins répondre
        return 16384 if ressources.chargeable(config, modele, 16384, loaded)[0] else BASE
    return BASE


def decider(config: dict, modele: str, profil: dict | None = None, neuf: bool = False, loaded: list[dict] | None = None) -> int:
    """Choisit la fenêtre d'un modèle qu'on va charger, et la tient. neuf : il va être (re)chargé, la place a pu changer.
    Déjà en mémoire : sa fenêtre actuelle est gardée, quelle qu'elle soit (la changer le ferait recharger)."""
    cle = _cle(modele)
    fixee = _mesuree(config, modele) or _du_gros(config, modele)
    if fixee:
        _tenues[cle] = fixee
        return fixee
    if not neuf and cle in _tenues:
        return _tenues[cle]
    with _verrou:
        if not neuf and cle in _tenues:
            return _tenues[cle]
        imposee = _imposee(config, modele)
        if imposee:
            _tenues[cle] = imposee
            return imposee
        try:
            loaded = local.loaded(config) if loaded is None else loaded
            la = next((int(m.get("contexte") or 0) for m in loaded if local.same(m["nom"], modele)), 0)
            if BASE <= la <= MAXI:
                n = la
            else:
                n = _choisir(config, modele, loaded)
        except Exception as e:
            print(f"[fenêtre] {type(e).__name__}: {e}")
            return pour(config, modele, profil)
        if _tenues.get(cle) != n:
            print(f"[fenêtre] {modele.rsplit('/', 1)[-1]} : {n} jetons")
        _tenues[cle] = n
        return n


def oublier(modele: str = "") -> None:
    """Pour les essais, et quand un modèle est remplacé par un autre du même nom."""
    if modele:
        _tenues.pop(_cle(modele), None)
    else:
        _tenues.clear()
