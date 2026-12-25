"""« Teste mes modèles » (0.45) : à la voix, lance outils/essai_modeles.py à part, annonce le résultat, applique après un oui.

match(phrase, phrase repliée, config) est appelé par direct.py avant les autres règles : phrases entières seulement."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time

from . import config as _config

# « modèles » veut aussi dire 3D, robes, lettres… : sans « d'IA », « locaux », « installés »…, il faut « teste mes modèles »
# ou « le test des modèles » ; « compare mes modèles » tout court va au cerveau (il a l'outil essai_modeles).
QUI = r"(?:modeles?|cerveaux|ia)"
PRECIS = r"(?: (?:locaux|locales|installes|installees|d'ia|d'ollama|ollama|de langage|d'intelligence artificielle))"
VERBE = r"(?:test(?:e[rz]?)?|essaye[rz]?|essaie|compare[rz]?|mesure[rz]?)"
FIN = r"(?: (?:maintenant|stp|s'il te plait|pour voir|sur (?:ce|mon) pc))*[ .!?]*$"
DEBUT = r"^(?:jarvis )?(?:(?:est ce que )?tu (?:peux|pourrais) |(?:peux|pourrais) tu |vas y |allez )?"
LANCER = re.compile(DEBUT + rf"(?:(?:test(?:e[rz]?)?|essaye[rz]?|essaie) (?:tous |toutes )?(?:mes|tes|nos) (?:differents )?{QUI}{PRECIS}*"
                            rf"|teste[rz]? (?:tous )?les modeles|(?:compare[rz]?|mesure[rz]?) (?:tous )?tes (?:modeles|cerveaux)"
                            rf"|{VERBE} (?:tous |toutes )?(?:les|mes|tes|nos) (?:differents )?{QUI}{PRECIS}+)" + FIN)
LANCER_DES = re.compile(DEBUT + r"(?:(?:re)?(?:fais|faire|lance[rz]?)) (?:un |le |l' ?)(?:test|essai|banc d'essai|comparatif) "
                                rf"(?:des|(?:de|sur|entre) (?:tous )?(?:mes|les|tes|nos)) (?:modeles|cerveaux){PRECIS}*" + FIN)
ARRETER = re.compile(DEBUT + r"(?:(?:arrete|stoppe|annule|coupe)[rz]? (?:le |l' ?)(?:test|essai|banc d'essai) (?:des|de mes|de tes)"
                             r"|arrete[rz]? de tester (?:les|mes|tes)) modeles" + FIN)
RESULTAT = re.compile(DEBUT + r"(?:(?:donne|montre|affiche|dis|c'est quoi)(?: moi)? (?:le |les )(?:resultats?) (?:du test|de l' ?essai|des tests)"
                              r"|ou en est (?:le test|l' ?essai)) (?:des|de mes|de tes) modeles" + FIN)
APPLIQUER = re.compile(DEBUT + r"(?:oui |ok |d'accord )?(?:(?:applique[rz]?|adopte) (?:les |ces |tes )(?:meilleurs |bons |nouveaux )?modeles"
                               r"(?: conseilles| proposes)?|(?:mets(?: en place)?|prends) (?:les |ces |tes )(?:meilleurs modeles|"
                               r"modeles (?:conseilles|proposes)))" + FIN)
OUI = re.compile(r"^(?:jarvis )?(?:oui|ouais|ok|d'accord|vas y|oui vas y|applique(?: les)?|oui applique(?: les)?|mets les(?: en place)?"
                 r"|oui mets les(?: en place)?|oui s'il te plait|oui merci)[ .!]*$")
NON = re.compile(r"^(?:jarvis )?(?:non|non merci|laisse|laisse tomber|ne change rien|non laisse(?: tomber)?|pas maintenant)[ .!]*$")
ATTENTE_OUI = 120           # secondes pendant lesquelles un simple « oui » répond à la proposition
VALABLE = 7 * 86400         # au-delà, les mesures ne disent plus rien : refaire l'essai

propose: dict = {"t": 0.0, "conseil": None}
_suivi: threading.Thread | None = None


def _plat(f: str) -> str:
    return " ".join(re.sub(r"[-,;:]", " ", f.replace("’", "'")).split())


def match(orig: str, f: str, config: dict):
    from .direct import Order
    f = _plat(f)
    if propose["conseil"] and time.time() - propose["t"] < ATTENTE_OUI:
        if OUI.match(f):
            return Order("essai_modeles", "essai_modeles", {"action": "appliquer"}, "", verbatim=True)
        if NON.match(f):
            return Order("essai_modeles", "", {}, "D'accord, je garde les modèles d'avant.", apres=oublier)
        propose["t"] = 0.0          # il a parlé d'autre chose : son prochain « oui » répondra à une autre question
    if LANCER.match(f) or LANCER_DES.match(f):
        return Order("essai_modeles", "essai_modeles", {"action": "lancer"}, "", verbatim=True)
    if ARRETER.match(f):
        return Order("essai_modeles", "essai_modeles", {"action": "arreter"}, "", verbatim=True)
    if RESULTAT.match(f):
        return Order("essai_modeles", "essai_modeles", {"action": "resultat"}, "", verbatim=True)
    if APPLIQUER.match(f):
        return Order("essai_modeles", "essai_modeles", {"action": "appliquer"}, "", verbatim=True)
    return None


def oublier() -> None:
    propose.update(t=0.0, conseil=None)


def _module():
    """outils/essai_modeles.py, chargé seulement au besoin."""
    chemin = str(_config.ROOT / "outils")
    if chemin not in sys.path:
        sys.path.insert(0, chemin)
    import essai_modeles
    return essai_modeles


def dernier() -> dict:
    """Le dernier essai (data/essai-modeles.json), {} s'il est absent ou trop vieux."""
    try:
        d = json.loads((_config.DATA / "essai-modeles.json").read_text(encoding="utf-8"))
        return d if time.time() - float(d.get("date") or 0) < VALABLE else {}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def accord(phrase: str) -> bool:
    """Sa phrase vaut-elle déjà un oui à la proposition ? (sinon l'outil pose la question)"""
    from .direct import fold
    f = _plat(fold(phrase or ""))
    return bool(APPLIQUER.match(f) or (propose["conseil"] and time.time() - propose["t"] < ATTENTE_OUI and OUI.match(f)))


def lancer(config: dict, core=None, popen=subprocess.Popen) -> str:
    global _suivi
    em = _module()
    non = em.refus(config)
    if non:
        return "ERREUR : " + non
    n = len(em.installes(config))
    if not n:
        return "ERREUR : je ne trouve aucun modèle de conversation dans Ollama."
    maxi = float(config["cerveau"].get("essai_minutes", 25) or 25)
    flags = 0x08000000 if sys.platform == "win32" else 0
    _config.DATA.mkdir(exist_ok=True)
    (_config.DATA / "essai-modeles.json").unlink(missing_ok=True)       # un essai planté ne ressort pas l'ancien résultat
    em.etat(en_cours=True)                                              # tout de suite : pas deux essais à la fois
    try:
        with (_config.DATA / "essai-modeles-sortie.txt").open("w", encoding="utf-8") as sortie:
            proc = popen([sys.executable, str(_config.ROOT / "outils" / "essai_modeles.py"), "--voix", "--minutes", f"{maxi:g}"],
                         cwd=str(_config.ROOT), stdin=subprocess.DEVNULL, stdout=sortie, stderr=subprocess.STDOUT, creationflags=flags,
                         env={**os.environ, "PYTHONUTF8": "1"})
    except OSError as e:
        em.etat(en_cours=False)
        return f"ERREUR : l'essai ne démarre pas ({type(e).__name__})."
    oublier()
    _suivi = threading.Thread(target=_attendre, args=(proc, config, core, maxi), daemon=True, name="essai-modeles")
    _suivi.start()
    return (f"Je teste {n} modèle{'s' if n > 1 else ''} avec les mêmes questions, sans rien toucher pour de vrai. "
            f"Compte {min(maxi, max(2, 4 * n)):.0f} minutes environ, {maxi:.0f} au plus ; d'ici là je serai plus lente. Je te dirai "
            "lequel est le meilleur. Pour arrêter : « arrête l'essai des modèles ».")


def _attendre(proc, config: dict, core, maxi: float) -> None:
    try:
        proc.wait(timeout=60 * maxi + 600)
    except subprocess.TimeoutExpired:                       # il devait se borner lui-même : coupé, et l'état est effacé
        proc.kill()
    _module().etat(en_cours=False)
    d = dernier()
    dit = d.get("phrase") or "L'essai des modèles s'est arrêté sur une erreur ; je n'ai rien changé. Le détail est dans essai-modeles-sortie.txt."
    if (d.get("conseil") or {}).get("change"):
        propose.update(t=time.time() + 25, conseil=d["conseil"])        # + le temps de le dire
    if core is not None:
        try:
            if d.get("resultats"):
                core.emit("action", "Essai des modèles : tableau dans data/essai-modeles.txt")
                from . import grand_voix
                grand_voix.montrer(d, (d.get("conseil") or {}).get("principal") or "")
            core.notify(dit)
        except Exception as e:
            print(f"[essai modèles] {type(e).__name__}: {e}")
        if getattr(core, "warm", None):
            core.warm()


def arreter() -> str:
    from . import ressources
    if not ressources.essai_en_cours():
        return "Aucun essai des modèles n'est en cours."
    (_config.DATA / "essai-modeles.stop").write_text("stop", encoding="utf-8")
    return "J'arrête l'essai après la question en cours, et je remets les modèles d'avant."


def resultat() -> str:
    from . import ressources
    if ressources.essai_en_cours():
        try:
            e = json.loads((_config.DATA / "essai-modeles-etat.json").read_text(encoding="utf-8"))
            return (f"L'essai est en cours : modèle {e['rang']} sur {e['sur']}, question {e['question']} sur {e['questions']}, "
                    f"encore {e['minutes_max']} minutes au plus.")
        except (OSError, ValueError, KeyError):
            return "L'essai est en cours."
    d = dernier()
    if not d:
        return "Pas d'essai récent. Dis « teste mes modèles » et je m'en occupe."
    if (d.get("conseil") or {}).get("change"):
        propose.update(t=time.time(), conseil=d["conseil"])
    return str(d.get("phrase") or "L'essai n'a rien donné.")


def appliquer(config: dict, core=None) -> str:
    conseil = propose["conseil"] or dernier().get("conseil") or {}
    if not conseil.get("principal") and not conseil.get("resident"):
        return "ERREUR : je n'ai pas de modèle à conseiller. Dis d'abord « teste mes modèles »."
    dit = _module().appliquer(config, conseil)
    if dit.startswith("ERREUR"):
        return dit
    oublier()
    brain = getattr(core, "brain", None)
    if config["cerveau"].get("profil") != "generaliste":
        return dit + f" Tu es en profil {config['cerveau'].get('profil')} : dis « passe en mode généraliste » pour t'en servir."
    if hasattr(brain, "set_profile"):
        out = brain.set_profile("generaliste")
        if out.startswith("ERREUR"):
            return out
        if getattr(core, "warm", None):
            threading.Thread(target=core.warm, daemon=True).start()
    return dit
