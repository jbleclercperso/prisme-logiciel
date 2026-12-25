"""« Installe le meilleur modèle » (0.45) : à la voix, lance outils/meilleur_modele.py à part, dit où ça en est (à une minute,
à la moitié, au début des mesures), met le gagnant en service sans redémarrer. Et « intelligence max », « mode équilibré »,
« supprime les modèles perdants » (toujours après un oui).

match(phrase, phrase repliée, config) est appelé par direct.py avant les autres règles : phrases entières seulement."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time

from . import config as _config
from .modeles_voix import DEBUT, FIN, _plat

LEQUEL = (r"(?:(?:le|la|les|un|une|l') ?(?:(?:meilleure?|plus gros|plus grosse|plus grande?) (?:modele|ia|cerveau)(?: local| locale)?"
          r"|(?:modele|ia|cerveau)(?: local| locale)? (?:le|la) plus (?:intelligente?|puissante?|costaude?|gros|grosse)"
          r"|(?:modele|ia|cerveau) plus (?:intelligente?|puissante?|costaude?|gros|grosse))"
          r"|(?:le|la|un|une|l') ?(?:gros |grosse |grand )?(?:modele|ia|cerveau)(?: de| en| a)? (?:27|vingt sept) ?(?:b|milliards?)(?: de parametres)?)")
SUITE = r"(?: possible)?(?: (?:qui (?:tourne|passe|tient) )?(?:pour|sur|dans) (?:ma|mon|ta|ton|ce|cette) (?:pc|ordi|ordinateur|machine|config|configuration|carte graphique|carte))?"
SANS = r"(?P<sf> (?:sans (?:filtre|censure|filtres)|non censuree?|debridee?))?"
INSTALLER = re.compile(DEBUT + rf"(?:installe|telecharge)[rz]?(?: moi| nous)? {LEQUEL}{SANS}{SUITE}{SANS.replace('sf', 'sf2')}" + FIN)
TELECHARGEMENT = r"(?:l' ?installation|le telechargement|l' ?install)"
DU = r"(?: (?:du|de l'|de la|des) ?(?:(?:nouveau|gros|meilleure?|grand) )?(?:modeles?|ia|cerveau))"
STATUT = re.compile(DEBUT + rf"(?:(?:ou (?:en est|en sont)|ca avance|ca en est ou|elle en est ou) {TELECHARGEMENT}(?P<du>{DU})?"
                            rf"|{TELECHARGEMENT}(?P<du2>{DU})? (?:en est ou|avance|est finie?|est terminee?)"
                            r"|(?:est ce que )?le (?:nouveau |gros |meilleur )?modele est (?:installe|telecharge|pret))" + FIN)
ARRETER = re.compile(DEBUT + rf"(?:arrete|stoppe|annule|coupe|interromps)[rz]? {TELECHARGEMENT}(?P<du>{DU})?" + FIN)
PERDANTS = re.compile(DEBUT + r"(?:supprime|efface|vire|enleve|desinstalle)[rz]? (?:les |le |tous les )(?:modeles? (?:perdants?|qui (?:a|ont) perdu"
                              r"|inutiles?|en trop)|perdants?)" + FIN)
PASSE = r"(?:(?:passe|repasse|reviens|(?:re)?mets(?: toi)?|active)(?: en| au| a| le| sur)? ?)?"
MAX = re.compile(DEBUT + rf"{PASSE}(?:(?:le )?mode )?(?:l' ?)?intelligence (?:au |a )?(?:max|maxi|maximum|maximale|fond)" + FIN
                 + "|" + DEBUT + rf"(?:utilise|prends|mets|passe sur) {LEQUEL}" + FIN + "|" + DEBUT + r"sers toi du meilleur modele" + FIN)
EQUILIBRE = re.compile(DEBUT + rf"{PASSE}(?:(?:le )?mode (?:intelligence )?|(?:l' ?)?intelligence )(?:equilibree?|normale)" + FIN
                       + "|" + DEBUT + r"(?:arrete|desactive|coupe|enleve|quitte)[rz]? (?:le mode |l' ?|la )?intelligence max(?:i|imum|imale)?" + FIN)
FRAIS = 30 * 86400          # au-delà, le dernier résultat ne se redit plus

_suivi: threading.Thread | None = None
_vu = {"t": 0.0, "arret": 0.0}         # dernier état suivi ; « arrête l'installation » : la fin ne se redit pas


def match(orig: str, f: str, config: dict):
    from .direct import Order
    f = _plat(f)
    m = INSTALLER.match(f)
    if m:
        args = {"action": "installer", **({"sans_filtre": True} if m.group("sf") or m.group("sf2") else {})}
    elif (m := STATUT.match(f)) and (m.group("du") or m.group("du2") or _recent()):
        args = {"action": "etat"}
    elif (m := ARRETER.match(f)) and (m.group("du") or _module().en_cours()):
        args = {"action": "arreter"}
    elif PERDANTS.match(f):
        args = {"action": "supprimer_perdants"}
    elif MAX.match(f):
        args = {"action": "max"}
    elif EQUILIBRE.match(f):
        args = {"action": "equilibre"}
    else:
        return None
    return Order("meilleur_modele", "meilleur_modele", args, "", verbatim=True)


def _recent() -> bool:
    """Une installation tourne, ou s'est finie depuis moins d'un jour : « où en est l'installation ? » parle d'elle."""
    mm = _module()
    return bool(mm.en_cours()) or time.time() - float(mm.lire("meilleur-modele.json").get("date") or 0) < 86400


def demande(phrase: str) -> bool:
    """A-t-il demandé lui-même l'installation ? (sinon l'outil pose la question avant de télécharger)"""
    from .direct import fold
    f = _plat(fold(phrase or ""))
    return bool(INSTALLER.match(f)) or bool(re.search(r"\b(?:installe|telecharge)\w* .{0,40}\b(?:modele|ia)\b", f))


def _module():
    """outils/meilleur_modele.py, chargé seulement au besoin."""
    chemin = str(_config.ROOT / "outils")
    if chemin not in sys.path:
        sys.path.insert(0, chemin)
    import meilleur_modele
    return meilleur_modele


def _liste(noms: list[str]) -> str:
    return noms[0] if len(noms) == 1 else ", ".join(noms[:-1]) + " et " + noms[-1]


# --------------------------------------------------------------------------- lancer, suivre
def lancer(config: dict, core=None, sans_filtre: bool = False, popen=subprocess.Popen) -> str:
    from . import grand, ressources
    mm = _module()
    non = mm.refus(config)
    if non:
        return "ERREUR : " + non
    liste, manque, soucis = mm.prevoir(config, sans_filtre, dire=lambda *a: None)
    if not liste:
        return ("ERREUR : pas assez de place : " + soucis[0] + ". Fais de la place, puis redemande." if soucis else
                "ERREUR : aucun gros modèle ne tient sur ta carte graphique.")
    mm.etat(en_cours=True, etape="verification")                        # tout de suite : pas deux installations à la fois
    debut = time.time()
    try:
        with (_config.DATA / "meilleur-modele-sortie.txt").open("w", encoding="utf-8") as sortie:
            proc = popen([sys.executable, str(_config.ROOT / "outils" / "meilleur_modele.py"), "--voix", *(["--sans-filtre"] if sans_filtre else [])],
                         cwd=str(_config.ROOT), stdin=subprocess.DEVNULL, stdout=sortie, stderr=subprocess.STDOUT,
                         creationflags=0x08000000 if sys.platform == "win32" else 0, env={**os.environ, "PYTHONUTF8": "1"})
    except OSError as e:
        mm.etat(en_cours=False)
        return f"ERREUR : l'installation ne démarre pas ({type(e).__name__})."
    _suivre(core, proc, debut)
    if manque:
        dit = (f"J'installe {_liste([grand.nom_dit(c['nom']) for c in manque])} : {mm.go(sum(c['go'] for c in manque))} gigas à télécharger, "
               "puis je les compare et je garde le meilleur. Continue sans t'en occuper, je te dis quand c'est prêt.")
    else:
        dit = (f"Rien à télécharger. Je compare {_liste([grand.nom_dit(c['nom']) for c in liste])} avec ton modèle actuel : "
               f"{float(config['cerveau'].get('essai_minutes', 25) or 25):.0f} minutes au plus, je serai plus lente d'ici là.")
    if ressources.comfy_genere(config):
        dit += " ComfyUI travaille : la comparaison attendra qu'il ait fini."
    return dit + " Pour arrêter : « arrête l'installation »."


def _suivre(core, proc, debut: float) -> None:
    global _suivi
    _suivi = threading.Thread(target=_attendre, args=(core, proc, debut), daemon=True, name="meilleur-modele")
    _suivi.start()


def surveiller(core) -> None:
    """Appelé à chaque tour de surveillance (grand.tour) : une installation lancée par Installer-gros-modele.bat, ou avant un
    redémarrage de Jarvis, est suivie elle aussi, et son gagnant mis en service."""
    if _suivi is not None and _suivi.is_alive():
        return
    try:
        t = (_config.DATA / "meilleur-modele-etat.json").stat().st_mtime
    except OSError:
        return
    if t <= _vu["t"]:
        return
    _vu["t"] = t
    e = _module().en_cours()
    if e:
        _suivre(core, None, float(e.get("t") or time.time()) - 1)


def _parler(core, texte: str) -> None:
    if core is not None:
        try:
            core.notify(texte)
        except Exception as e:
            print(f"[meilleur modèle] {type(e).__name__}: {e}")


def _attendre(core, proc, debut: float, pas: float = 2.0) -> None:
    """Suit l'installation jusqu'au bout. Peu de paroles : le temps qui reste, la moitié, le début des mesures, le résultat."""
    mm, dit, premier = _module(), set(), None
    while proc.poll() is None if proc is not None else bool(mm.en_cours()):
        e = mm.en_cours()
        if e.get("etape") == "telechargement":
            premier = premier or time.time()
            pct, reste = int(e.get("pct") or 0), float(e.get("reste_s") or 0)
            if pct // 10 not in dit and core is not None:
                dit.add(pct // 10)
                core.emit("action", f"Installation du modèle : {pct} %")
            if "temps" not in dit and reste and time.time() - premier > 45:
                dit.add("temps")
                if reste > 240:
                    _parler(core, f"Le modèle se télécharge, encore {mm.duree(reste)} environ.")
            elif "moitie" not in dit and pct >= 50:
                dit.add("moitie")
                if reste > 600:
                    _parler(core, f"Le modèle est à moitié téléchargé, encore {mm.duree(reste)}.")
        elif e.get("etape") == "mesure" and "mesure" not in dit:
            dit.add("mesure")
            if premier:
                _parler(core, "Les modèles sont là. Je les compare maintenant, je serai plus lente quelques minutes.")
        time.sleep(pas)
    mm.etat(en_cours=False)                                             # planté : plus rien n'est « en cours »
    _vu["t"] = time.time()
    d = mm.lire("meilleur-modele.json")
    if float(d.get("date") or 0) < int(debut) - 1:
        d = {"phrase": "L'installation du modèle s'est arrêtée sur une erreur ; je n'ai rien changé. Le détail est dans meilleur-modele-sortie.txt."}
    try:
        if core is not None:
            prendre(core.config, d, core)
            montrer(d, d.get("gagnant") or "")
    except Exception as e:
        print(f"[meilleur modèle] {type(e).__name__}: {e}")
    finally:
        if _vu["arret"] < debut:
            _parler(core, d.get("phrase") or "L'installation du modèle est finie.")


def montrer(d: dict, gagnant: str = "") -> bool:
    """La comparaison dans l'encadré : un modèle par ligne, le meilleur d'abord, celui qui est gardé en gras."""
    from . import artefacts, grand
    rs = [r for r in d.get("resultats") or [] if isinstance(r, dict) and r.get("prevus")]
    if len(rs) < 2:
        return False
    go = _module().go
    lignes = [[f"**{grand.nom_dit(r['nom'])}**" if r["nom"] == gagnant else grand.nom_dit(r["nom"]),
               f"{round(100 * r['juste'] / r['prevus'])} %" if r.get("faits") else "pas testé",
               "—" if r.get("premier") is None else f"{go(r['premier'])} s", f"{r['debit']:.0f} jetons/s" if r.get("debit") else "—",
               "—" if r.get("part") is None else f"{100 * r['part']:.0f} %"] for r in sorted(rs, key=lambda r: -r["juste"] / r["prevus"])]
    artefacts.montrer("liste", "Quel modèle pour ton PC ?", {
        "style": "tableau", "colonnes": ["Modèle", "Juste", "Premier mot", "Vitesse", "Sur la carte"], "lignes": lignes,
        "intro": "Les mêmes questions à chacun, outils simulés. Un écart de 4 % ne veut rien dire.",
        "conclusion": "Leurs réponses à la même question, pour juger le français toi-même : data/essai-modeles.txt."},
        sous_titre=f"{len(rs)} modèles comparés chez toi", ident="modeles")
    return True


def prendre(config: dict, d: dict, core=None) -> None:
    """Met le résultat en service tout de suite (le programme l'a déjà écrit dans data/reglages_voix.json)."""
    from . import local, ressources
    c = config["cerveau"]
    garde = _module().lire("reglages_voix.json").get("cerveau") or {}
    if d.get("gagnant"):
        c.update({k: garde[k] for k in ("grand", "intelligence") if k in garde})
        for profil in ("gros", "abliterated", "developpement"):
            if (garde.get("profils") or {}).get(profil, {}).get("modele"):
                c["profils"].setdefault(profil, {})["modele"] = garde["profils"][profil]["modele"]
    if isinstance(garde.get("fenetres"), dict):
        c["fenetres"] = garde["fenetres"]
    ressources._tailles.update(t=0.0)                                   # la liste des modèles installés a changé
    local.adopt(config)
    if core is None:
        return
    brain = getattr(core.brain, "local", None) or core.brain
    if hasattr(brain, "set_profile") and c.get("profil") != "generaliste" and \
            not local.same(brain.profile["modele"], _config.profile(config)["modele"]):
        brain.set_profile(c["profil"])                                  # il est en mode gros, sans filtre… : le nouveau modèle
    if hasattr(core, "warm"):
        core.warm()


# --------------------------------------------------------------------------- où ça en est, arrêter
def etat() -> str:
    from . import modeles_voix, ressources
    mm = _module()
    e = mm.en_cours()
    if not e:
        d = mm.lire("meilleur-modele.json")
        if d.get("phrase") and time.time() - float(d.get("date") or 0) < FRAIS:
            return str(d["phrase"])
        return "Aucune installation de modèle n'est en cours. Dis « installe le meilleur modèle » et je m'en occupe."
    if e.get("etape") == "telechargement":
        reste = f", encore {mm.duree(e['reste_s'])}" if e.get("reste_s") else ""
        return f"{e.get('modele')} se télécharge : {mm.go(e.get('faits') or 0)} gigas sur {mm.go(e.get('total') or 0)}{reste}."
    if e.get("etape") == "attente":
        return "Les modèles sont téléchargés ; j'attends que la carte graphique soit libre pour les comparer."
    if e.get("etape") == "reglage":
        return f"C'est téléchargé. Je règle et je vérifie {e.get('modele')}."
    if e.get("etape") == "mesure" and ressources.essai_en_cours():
        return "C'est téléchargé, je compare. " + modeles_voix.resultat()
    return "L'installation vient de commencer : je vérifie la place et les versions."


def arreter() -> str:
    mm = _module()
    e = mm.en_cours()
    if not e:
        return "Aucune installation de modèle n'est en cours."
    _vu["arret"] = time.time()
    (_config.DATA / "meilleur-modele.stop").write_text("stop", encoding="utf-8")
    if e.get("etape") == "mesure":
        (_config.DATA / "essai-modeles.stop").write_text("stop", encoding="utf-8")
        return "J'arrête la comparaison après la question en cours. Les modèles téléchargés restent là."
    return "J'arrête l'installation. Rien n'a changé ; redemande-la pour reprendre où elle en était."


# --------------------------------------------------------------------------- intelligence max ou équilibrée
def regler(config: dict, valeur: str, core=None) -> str:
    from . import grand, local
    c = config["cerveau"]
    avant = grand.cible(config)[0]
    c["intelligence"] = valeur
    _config.save_setting("cerveau", "intelligence", valeur)
    if valeur == "max" and (c.get("grand") is False or str(c.get("grand") or "").strip().lower() in grand.NON):
        c["grand"] = ""                                                 # « grand: non » l'aurait empêché
        _config.save_setting("cerveau", "grand", "")
    g, p = grand.cible(config)[0], _config.profile(config)
    if valeur == "equilibre" and avant and not local.same(avant, p["modele"]):
        def partir() -> None:
            grand.attendre_calme()
            local.unload(config, avant)
            if core is not None and hasattr(core, "warm"):
                core.warm()
        threading.Thread(target=partir, daemon=True, name="equilibre").start()
    elif core is not None and hasattr(core, "warm"):
        core.warm()
    if valeur == "equilibre":
        return f"Mode équilibré : {grand.nom_dit(p['modele'])} répond, et le petit modèle reste à côté."
    if g:
        return f"Intelligence max : {grand.nom_dit(g)} répond dès que ComfyUI est fermé, et lui laisse la carte quand tu crées."
    if p["nom"] != "generaliste":
        return f"C'est réglé, mais tu es en profil {p['nom']} : dis « passe en mode généraliste » pour t'en servir."
    return "C'est réglé, mais aucun gros modèle n'est installé. Dis « installe le meilleur modèle » et je m'en occupe."


# --------------------------------------------------------------------------- rendre la place, après un oui
def question_perdants(config: dict) -> str:
    """Ce qui partirait, avec sa taille et son rôle ; « » s'il n'y a rien à supprimer."""
    from . import grand
    mm = _module()
    p = mm.perdants(config)
    if not p:
        return ""
    noms = _liste([grand.nom_dit(x["nom"]) + (f", qui sert au mode {x['role']}" if x["role"] else "") for x in p])
    return f"Je supprime {noms} ? Ça libère {mm.go(sum(x['go'] for x in p))} gigas."


def supprimer_perdants(config: dict, core=None) -> str:
    from . import grand, local, ressources
    mm = _module()
    if mm.en_cours():
        return "ERREUR : l'installation est encore en cours. Redemande quand elle sera finie."
    p = mm.perdants(config)
    if not p:
        return "Rien à supprimer : je ne touche qu'aux modèles que j'ai téléchargés moi-même et qui ne servent pas."
    libre = mm.disque_libre(config)
    faits = [x for x in p if mm.supprimer(config, x["nom"])]
    ressources._tailles.update(t=0.0)
    reste = local.models(config)
    partis = [x for x in faits if not local.present(x["nom"], reste)]
    local.adopt(config)
    if not partis:
        return "ERREUR : Ollama a refusé de les supprimer."
    gagne = mm.disque_libre(config) - libre
    return (f"Supprimé : {_liste([grand.nom_dit(x['nom']) for x in partis])}. {mm.go(max(0.0, gagne))} gigas de libérés."
            + ("" if len(partis) == len(p) else " Le reste n'a pas pu l'être."))
