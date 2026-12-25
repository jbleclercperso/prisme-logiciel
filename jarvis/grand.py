"""Intelligence max (0.45) : quand ComfyUI est fermé, le plus gros modèle a la carte graphique pour lui seul.

La place sur le PC de JB (RTX 5080 Laptop, 16 303 Mo), en Mo :
    Windows, l'écran et Whisper (large-v3-turbo) ....... environ 2 600
    marge que llama.cpp garde vide (son réglage) ....... 1 024
    reste pour le modèle et sa conversation ............ environ 12 700
Un 27 milliards en 3 bits (10 400 de poids, 1 700 pour 16 000 jetons de conversation, le calcul et le brouillon) y tient
EN ENTIER, mais seul : avec un petit résident à côté (3 000 à 6 000) il déborderait. D'où la règle :
- ComfyUI fermé, ou au repos depuis trois minutes (il a rendu la carte) : le gros modèle, seul ; le résident s'en va ;
- ComfyUI s'ouvre ou génère, ou un jeu passe en plein écran : le gros s'en va, le petit résident répond ;
- jamais au milieu d'une réponse ; le gros revient en fond ; deux notes du témoin (temoin.py) le disent, sans phrase.

Réglages : cerveau.intelligence (max | equilibre), cerveau.grand (un nom ; vide = automatique ; non = aucun). Un modèle que
JB a nommé lui-même, un autre profil (« passe en mode rapide ») ou « mode équilibré » passent toujours avant."""
from __future__ import annotations

import contextlib
import functools
import os
import re
import socket
import sys
import threading
import time
from urllib.parse import urlsplit

from . import config as _config
from . import local

NON = ("non", "aucun", "false", "0", "no", "off")
EQUILIBRE = ("equilibre", "équilibre", "equilibree", "équilibrée", "normal", "normale", *NON)
# Gros modèles qui valent la peine sur 16 Go, du meilleur au moins bon pour parler français (docs/MODELES-LOCAUX.md).
# Les « denses » (tous leurs poids servent à chaque mot) seulement en version compacte, qui tient entière sur la carte.
GRANDS = [r"gemma-?4[^:]*:26b", r"muse-glimmer-1\.5[^:]*:(?:28|30)b", r"qwen3\.8[^:]*:27b"]
COMPACT_MO = 13000          # au-delà, un dense déborde d'une carte de 16 Go à côté de la reconnaissance vocale
SANS_FILTRE = re.compile(r"abliterat|heretic|uncensored", re.I)         # jamais pris d'office à la place d'un modèle ordinaire
GARDE = "30m"               # Jarvis fermé ou planté : le gros rend la carte tout seul ; tant qu'il tourne, tour() prolonge
REPOS_COMFY = 180           # ressources.comfy_repos_s : ComfyUI ouvert mais sans rien générer depuis ce temps


# --------------------------------------------------------------------------- lequel
def mode(config: dict) -> str:
    v = str((config.get("cerveau") or {}).get("intelligence", "max")).strip().lower()
    return "equilibre" if v in EQUILIBRE else "max"


def rang(nom: str, mo: int = 0) -> int | None:
    """Place de ce modèle parmi les gros qui valent la peine ici, None s'il n'en est pas (petit, trop lourd, de code)."""
    court = local.canon(nom)
    if local.variante(nom) or any(k in court for k in local.AUTRES):
        return None
    hit = next((i for i, m in enumerate(GRANDS) if re.match(m, court)), None)
    return None if hit is None or (hit and not 0 < mo <= COMPACT_MO) else hit


def fenetre(config: dict, nom: str = "") -> int:
    """La mémoire de travail du gros (jetons) : celle mesurée pour lui à l'installation, sinon celle du profil « gros »,
    16 000 d'origine. Ces modèles la paient peu : un quart des couches de Qwen 3.8 garde un cache (512 Mo pour 8 000
    jetons de plus), un sixième pour Gemma 4."""
    return _config.fenetre_de(config, nom) or max(_config.profile(config)["contexte"], _config.profile(config, "gros")["contexte"])


def cible(config: dict, principal: str = "") -> tuple[str, int]:
    """(gros modèle à mettre à la place du principal, sa fenêtre), ou (« », 0) si rien ne change. Le choix de JB passe
    avant : autre profil, modèle nommé dans ses réglages, mode équilibré. `cerveau.grand` est posé par « installe le
    meilleur modèle » (le gagnant des mesures) ou par lui."""
    from . import ressources as R
    c = config["cerveau"]
    p = _config.profile(config)
    principal = principal or p["modele"]
    if mode(config) != "max" or p["nom"] != "generaliste" or c.get("choix_auto", True) is False \
            or os.environ.get("JARVIS_OLLAMA_MODELE", "").strip() or not R.settings(config)["partage"]:
        return "", 0
    voulu = "non" if c.get("grand") is False else str(c.get("grand") or "").strip()
    if voulu.lower() in NON:
        return "", 0
    sizes = R._installes(config)
    g = next((k for k in sizes if voulu and local.same(k, voulu)), "")
    if not g:
        nomme = R.choisi(config, principal) and not local.same(principal, _config.PROFILS["generaliste"]["modele"])
        rangs = {k: r for k, mo in sizes.items() if (r := rang(k, mo)) is not None and (not nomme or local.same(k, principal))
                 and (not SANS_FILTRE.search(k) or SANS_FILTRE.search(principal))}
        gros = _config.profile(config, "gros")["modele"]
        g = min(rangs, key=lambda k: (not local.same(k, gros), rangs[k], sizes[k] > 17500, -sizes[k], k)) if rangs else ""
    return (g, fenetre(config, g)) if g else ("", 0)


def _est_cible(config: dict, nom: str) -> bool:
    try:
        g = cible(config)[0]
    except (KeyError, TypeError, AttributeError):
        return False                                    # essais : configuration réduite
    return bool(g) and local.same(g, nom)


# --------------------------------------------------------------------------- jamais au milieu d'une réponse
_verrou = threading.Condition()
_reponses = {"n": 0}


@contextlib.contextmanager
def en_reponse():
    """Une demande est en cours : aucun modèle ne part ni n'arrive tant qu'elle n'est pas finie."""
    with _verrou:
        _reponses["n"] += 1
    try:
        yield
    finally:
        with _verrou:
            _reponses["n"] -= 1
            _verrou.notify_all()


def pendant_reponse(f):
    @functools.wraps(f)
    def g(*a, **k):
        with en_reponse():
            return f(*a, **k)
    return g


def attendre_calme(maxi: float = 180.0) -> bool:
    """Attend la fin de la demande en cours. Changer de modèle entre deux étapes d'un même ordre ferait recharger
    l'autre au milieu de la réponse. False : elle dure trop, on n'attend plus."""
    fin = time.monotonic() + maxi
    with _verrou:
        while _reponses["n"] > 0:
            reste = fin - time.monotonic()
            if reste <= 0:
                return False
            _verrou.wait(min(reste, 1.0))
    return True


# --------------------------------------------------------------------------- Whisper d'abord
_voix = threading.Event()
_voix.set()                                             # texte, essais : rien à attendre


def voix_attendue(config: dict | None = None) -> None:
    """Au lancement avec la voix : Whisper doit prendre sa place AVANT le gros, qui remplit tout ce qui reste. Un gros
    laissé là par la session d'avant s'en va, sinon Whisper tomberait sur le processeur."""
    _voix.clear()

    def place() -> None:
        from . import ressources as R
        try:
            cards = R.cartes(cache=0)
            if not cards or cards[0]["total"] - cards[0]["utilise"] > 2500:
                return
            for m in local.loaded(config):
                if _est_cible(config, m["nom"]) and m["carte"]:
                    local.unload(config, m["nom"])
        except Exception as e:
            print(f"[grand] place pour la voix : {type(e).__name__}: {e}")
    if config is not None:
        threading.Thread(target=place, daemon=True, name="place-voix").start()


def voix_prete() -> None:
    _voix.set()


# --------------------------------------------------------------------------- ComfyUI : fermé, ouvert, en train de générer
_comfy: dict = {"etat": "", "t": 0.0, "actif": 0.0, "jeu": False}       # dernier regard, dernière activité (ouverture, génération)


def jeu() -> bool:
    """Un jeu en plein écran (Direct3D, Windows le dit lui-même) : il a besoin de la carte, autant que ComfyUI."""
    if sys.platform != "win32":
        return False
    import ctypes
    try:
        etat = ctypes.c_int(0)
        return ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(etat)) == 0 and etat.value == 3
    except (OSError, AttributeError):
        return False


def comfy_ouvert(config: dict) -> bool:
    """ComfyUI (le sien ou celui de Jarvis) est-il lancé ? Un port qui accepte la connexion suffit : pendant qu'il charge
    un modèle il ne répond plus à rien, et ne doit surtout pas passer pour fermé."""
    c = config.get("creation") or {}
    u = urlsplit(str(c.get("comfyui_url") or "http://127.0.0.1:8188"))
    for hote, port in dict.fromkeys([(u.hostname or "127.0.0.1", u.port or 8188), ("127.0.0.1", int(c.get("port_jarvis") or 8189))]):
        try:
            socket.create_connection(("127.0.0.1" if hote == "localhost" else hote, port), timeout=0.4).close()
            return True
        except OSError:
            continue
    return False


def regarder_comfy(config: dict, maintenant: float | None = None) -> str:
    """ferme | ouvert | genere, et l'heure de sa dernière activité. Un jeu en plein écran vaut ComfyUI ouvert et actif."""
    from . import ressources as R
    now = time.time() if maintenant is None else maintenant
    etat, joue = "genere" if R.comfy_genere(config) else "ouvert" if comfy_ouvert(config) else "ferme", jeu()
    if etat == "genere" or joue or (etat == "ouvert" and _comfy["etat"] in ("", "ferme")):
        _comfy["actif"] = now
    if joue and etat == "ferme":
        etat = "ouvert"
    _comfy.update(etat=etat, t=now, jeu=joue)
    if etat != "ferme":
        R._vu_comfy["ferme"].clear()                    # il vient de s'ouvrir : à interroger de nouveau
    return etat


def comfy_en_usage(config: dict, maintenant: float | None = None) -> bool:
    """ComfyUI est ouvert et a servi il y a moins de trois minutes : il garde la carte, le gros modèle n'y revient pas."""
    from . import ressources as R
    now = time.time() if maintenant is None else maintenant
    if now - _comfy["t"] > 30 or not _comfy["etat"]:
        regarder_comfy(config, now)                     # la surveillance n'est pas encore passée
    if _comfy["etat"] == "ferme":
        return False
    repos = float((config.get("ressources") or {}).get("comfy_repos_s", REPOS_COMFY) or 0)
    dernier = max([_comfy["actif"]] + [float(s.get("t") or 0) for s in list(R._repos.values())])
    return repos <= 0 or now - dernier < repos


# --------------------------------------------------------------------------- charger, laisser la place
_charge = {"nom": "", "t": 0.0}
_file: set = set()                                      # chargements en attente du calme : un seul par modèle


def en_charge(nom: str) -> bool:
    """Ce modèle est-il en train de se charger ? Demander le résident maintenant le chasserait de la carte."""
    return bool(_charge["nom"]) and local.same(_charge["nom"], nom) and time.time() - _charge["t"] < 300


def avant_charge(config: dict, nom: str) -> bool:
    """À appeler avant de charger un modèle en fond : attend la fin de la réponse et Whisper, puis fait de la place au
    gros. False : ce n'est plus le moment (ComfyUI est revenu, ou un autre fil s'en occupe déjà)."""
    if nom in _file:
        return False
    _file.add(nom)
    try:
        if not attendre_calme():
            return False
        if not _est_cible(config, nom):
            return True
        _voix.wait(180)
        attendre_calme()
        from . import ressources as R
        from .tools.registry import runtime
        if getattr(runtime.core, "hermes_actif", False):
            return False                                # Hermes travaille avec son modèle : il ne lui est pas retiré
        la = local.loaded(config)
        if R._part(la, nom) is None:
            if R.comfy_genere(config) or comfy_en_usage(config):
                return False
            for m in la:                                # seul sur la carte : sinon il se chargerait à cheval
                if m["nom"] and m["carte"] and not local.est_index(m["nom"]) and not local.same(m["nom"], nom):
                    local.unload(config, m["nom"])
            _charge.update(nom=nom, t=time.time())
        return True
    finally:
        _file.discard(nom)


def apres_charge(config: dict, nom: str, ok: bool = True) -> None:
    grand_ = _est_cible(config, nom)
    if grand_ or not _charge["nom"] or local.same(_charge["nom"], nom):
        _charge.update(nom="", t=0.0)
    if ok and grand_:
        _vie["t"] = time.time()
        annoncer(config, "grand", nom)


def laisser_la_place(config: dict, nom: str) -> None:
    """ComfyUI a besoin de la carte : le gros s'en va, dès que la réponse en cours est finie."""
    from . import ressources as R
    attendre_calme(60)
    if local.unload(config, nom):
        R._essais.clear()                               # parti exprès : son retour n'est pas un aller-retour
        annoncer(config, "petit")


# --------------------------------------------------------------------------- le témoin
_dit = {"etat": ""}


def annoncer(config: dict, etat: str, nom: str = "") -> bool:
    """« grand » : le gros modèle est prêt ; « petit » : le résident prend le relais. Deux notes du témoin et une ligne
    au journal, jamais de phrase ; rien au premier chargement, rien par-dessus sa voix."""
    avant, _dit["etat"] = _dit["etat"], etat
    if not avant or avant == etat:
        return False
    print(f"[grand] {'le gros modèle a la carte : ' + nom if etat == 'grand' else 'ComfyUI a la carte : le petit résident répond'}")

    def sonner() -> None:
        from . import temoin
        from .tools.registry import runtime
        core, fin = runtime.core, time.monotonic() + 30
        try:
            if core is not None:
                core.emit("modele", f"{etat} {nom}".strip())
            while getattr(core, "etat", "repos") in ("parle", "réfléchit", "agit", "écoute") and time.monotonic() < fin:
                time.sleep(0.2)
            if _dit["etat"] == etat:                    # sinon il est déjà reparti dans l'autre sens
                temoin.jouer(etat, config)
        except Exception as e:
            print(f"[témoin] {type(e).__name__}: {e}")
    threading.Thread(target=sonner, daemon=True, name="temoin-modele").start()
    return True


# --------------------------------------------------------------------------- le tour de surveillance (ressources.start)
_vie = {"t": 0.0}


def tour(core, snap: dict) -> None:
    """À chaque mesure : ComfyUI vient de s'ouvrir → la carte est libre avant sa première image ; il vient de se fermer
    → le gros revient en fond. Et le gros reste chargé tant que Jarvis tourne."""
    from . import grand_voix
    from . import ressources as R
    config = core.config
    grand_voix.surveiller(core)                         # une installation lancée hors de Jarvis (Installer-gros-modele.bat)
    avant, etat = _comfy["etat"], regarder_comfy(config)
    g, fen = cible(config)
    if not g or R.essai_en_cours():                     # pendant une mesure, c'est elle qui charge et décharge
        return
    la = R._part(snap.get("modeles") or [], g) is not None
    if etat == "ouvert" and avant == "ferme" and la:
        laisser_la_place(config, g)
        core.warm()
    elif etat == "ferme" and avant in ("ouvert", "genere"):
        core.warm()
    elif la and time.time() - _vie["t"] > 600:
        _vie["t"] = time.time()
        local.prolonger(config, g, fen, GARDE)


def pause(config: dict, duree: float) -> None:
    """Entre deux mesures. Si le gros tient la carte pendant que ComfyUI est ouvert, un regard toutes les 2 s : dès qu'une
    génération part, la mesure suivante est faite tout de suite et le gros s'en va, avant que l'image ait besoin de place."""
    from . import ressources as R
    fin = time.monotonic() + duree
    while (reste := fin - time.monotonic()) > 0:
        g = cible(config)[0]
        if not g or _comfy["etat"] in ("", "ferme") or R._part(R.dernier.get("modeles") or [], g) is None:
            time.sleep(reste)
            return
        time.sleep(min(2.0, reste))
        R._vu_comfy["t"] = 0.0
        if R.comfy_genere(config):
            return


def fermer(config: dict) -> None:
    """Jarvis s'arrête : aucun gros, quel que soit son profil, ne garde la carte pour rien (un jeu, ComfyUI lancé sans lui)."""
    with contextlib.suppress(Exception):
        for m in local.loaded(config):
            if _est_cible(config, m["nom"]) or rang(m["nom"], 1) is not None:
                local.unload(config, m["nom"])


# --------------------------------------------------------------------------- ce qui se dit
def nom_dit(nom: str) -> str:
    """« gemma4:26b-a4b-it-qat » → « Gemma 4 26b »."""
    base, _, tag = local.canon(nom).partition(":")
    base = re.sub(r"[-_](?:it|instruct|gguf|qat|gsq|rco|a\d+b)\b", "", base)
    base = re.sub(r"[-_]?(?:abliterated|heretic|uncensored)", " sans filtre", base, flags=re.I)
    base = re.sub(r"([a-z])-?(\d)", r"\1 \2", base, count=1).replace("-", " ").strip()
    taille = re.match(r"(e?\d+(?:\.\d+)?b)", tag or "")
    return " ".join((base[:1].upper() + base[1:] + (" " + taille.group(1) if taille else "")).split())


def etat_dit(config: dict) -> str:
    """Qui répond, et pourquoi (« quel modèle tu utilises ? », « ressources »)."""
    from . import ressources as R
    if mode(config) != "max":
        return "Mode équilibré : je garde le modèle du profil, sans donner toute la carte graphique à un gros."
    p = _config.profile(config)
    if p["nom"] != "generaliste":
        return f"Profil {p['nom']} : {nom_dit(p['modele'])}."
    g = cible(config)[0]
    if not g:
        nomme = R.choisi(config, p["modele"]) and not local.same(p["modele"], _config.PROFILS["generaliste"]["modele"])
        return (f"J'utilise {nom_dit(p['modele'])}, le modèle que tu as choisi." if nomme else
                "Aucun gros modèle n'est installé. Dis « installe le meilleur modèle » et je m'en occupe.")
    part, res = R._part(local.loaded(config), g), R.resident(config)
    petit = nom_dit(res) if res else "le modèle du profil"
    if R.comfy_genere(config):
        return f"ComfyUI génère : {petit} répond, {nom_dit(g)} revient quand il aura fini."
    if part is not None:
        return f"Intelligence max : {nom_dit(g)} répond" + (", seul et en entier sur la carte graphique." if part >= 0.98 else
                                                           f", {part * 100:.0f} % sur la carte graphique, le reste en mémoire vive.")
    if en_charge(g):
        return f"{nom_dit(g)} se charge en ce moment, encore quelques secondes."
    if comfy_en_usage(config):
        return (f"Un jeu occupe l'écran : {petit} répond, {nom_dit(g)} revient quand tu auras fini." if _comfy["jeu"] else
                f"ComfyUI est ouvert : {petit} répond. {nom_dit(g)} revient dès que tu le fermes, ou trois minutes après "
                "sa dernière création.")
    motif = R._ignore.get("motif") if local.same(str(R._ignore.get("nom") or ""), g) else ""
    return f"{petit} répond pour l'instant ; {nom_dit(g)} " + (f"ne peut pas venir : {motif}." if motif else "se prépare à la prochaine demande.")
