"""Travaux longs en plusieurs temps : un plan écrit, exécuté étape par étape, contrôlé, repris après un arrêt.

Un travail est une liste d'étapes numérotées gardée dans data/travaux.json. Un fil discret exécute une étape à
la fois quand Jarvis est au calme, avec ses outils habituels, contrôle le résultat, enregistre l'état, puis
passe à la suivante. Un arrêt de Jarvis ou du PC ne perd rien : le travail reprend à l'étape où il en était.
Rien d'irréversible n'est fait sans accord : l'étape s'arrête et la question est posée.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from .. import config as _config
from . import extras
from .registry import TOOLS, runtime, tool

FILE: Path | None = None        # remplacé pendant l'autotest
DEFAULTS = {"actif": False, "etapes_max": 12, "essais": 2, "etapes_par_jour": 40, "calme": 45}
MAX_OPEN = 5                    # travaux non terminés en même temps
KEEP = 30                       # travaux terminés ou annulés gardés pour mémoire
OPEN = ("en_cours", "pause", "accord", "bloque")
LABELS = {"en_cours": "en cours", "pause": "en pause", "accord": "attend ton accord", "bloque": "bloqué",
          "termine": "terminé", "annule": "annulé"}
# outils qui n'ont rien à faire dans une étape, et ceux qui demandent toujours un accord
INTERDITS = {"lancer_travail", "travaux", "lancer_mission", "creer_extension", "extensions", "planifier", "regle",
             "apprendre_procedure", "proposition_procedure", "reglages", "oublier"}
SENSIBLES = {"supprimer", "envoyer_email", "repondre_email", "ecrire_mail", "suite_mail", "executer_powershell", "logiciels", "alimentation",
             "imprimer", "fermer_application", "envoyer_sur_telephone"}
VERDICT = re.compile(r"^\W*(étape\s+réussie|étape\s+échouée|accord\s+nécessaire)\s*[:—–-]?\s*(.*)$", re.I | re.M)
_lock = threading.RLock()
state = {"etape": ""}           # « nom, étape n » pendant qu'une étape s'exécute

PROMPT = """[Travail long « {nom} », étape {i} sur {n}] Tu poursuis seule un travail qu'il t'a confié. Il n'est pas \
devant toi : ne lui pose pas de question, ne lui parle pas.
Objectif du travail : {objectif}
{fait}Étape à faire maintenant : {etape}
{reste}{note}Fais seulement cette étape avec tes outils, puis vérifie son résultat (le fichier existe, la page dit bien \
cela, le total tombe juste). {regle}
Termine ta réponse par une seule ligne, sous l'une de ces trois formes exactement :
ÉTAPE RÉUSSIE : en une phrase, ce qui est fait et ce qu'il faut savoir pour la suite{fin}
ÉTAPE ÉCHOUÉE : ce qui bloque
ACCORD NÉCESSAIRE : l'action précise qu'il doit autoriser"""
REGLE = ("Rien d'irréversible sans son accord (supprimer, envoyer un e-mail, commande PowerShell, installer ou "
         "désinstaller, fermer un logiciel, imprimer, éteindre) : si l'étape l'exige, n'agis pas et demande l'accord.")
REFUS = ("Action annulée : pendant un travail long, cette action demande son accord. N'insiste pas et ne la "
         "contourne pas : termine par la ligne « ACCORD NÉCESSAIRE : … » en décrivant l'action précise.")


def options() -> dict:
    return {**DEFAULTS, **(runtime.config.get("travaux") or {})}


def _path() -> Path:
    return FILE or _config.DATA / "travaux.json"


def load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("travaux"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"travaux": [], "jour": "", "etapes_jour": 0, "plein": ""}


def save(data: dict) -> None:
    done = [t for t in data["travaux"] if t["etat"] not in OPEN]
    for old in done[:-KEEP]:
        data["travaux"].remove(old)
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")            # écrit à côté puis remplacé : jamais de fichier à moitié écrit
    draft.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(draft, path)


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", extras._plain(name)).strip()


def _find(data: dict, nom: str, states=OPEN) -> dict | None:
    pool = [t for t in data["travaux"] if t["etat"] in states]
    key = _key(nom)
    if not key:
        return pool[0] if len(pool) == 1 else None
    for t in reversed(pool):
        if _key(t["nom"]) == key:
            return t
    for t in reversed(pool):
        if key in _key(t["nom"]) or _key(t["nom"]) in key:
            return t
    return None


def _next(t: dict) -> int | None:
    return next((i for i, e in enumerate(t["etapes"]) if e["etat"] == "a_faire"), None)


def _current(data: dict) -> dict | None:
    return next((t for t in data["travaux"] if t["etat"] == "en_cours"), None)


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _budget(data: dict) -> int:
    """Étapes encore permises aujourd'hui (limite de consommation du forfait)."""
    if data.get("jour") != _today():
        data.update(jour=_today(), etapes_jour=0)
    return int(options()["etapes_par_jour"]) - int(data.get("etapes_jour", 0))


def create(nom: str, objectif: str, etapes: list) -> str:
    nom = " ".join(str(nom).split())[:60]
    steps = [" ".join(str(e).split()) for e in (etapes or []) if str(e).strip()]
    steps = [re.sub(r"^\s*(étape\s*)?\d+\s*[.):-]\s*", "", s, flags=re.I) for s in steps]
    limit = int(options()["etapes_max"])
    if not nom or not steps:
        return "ERREUR : il faut un nom et au moins une étape."
    if len(steps) > limit:
        return f"ERREUR : {len(steps)} étapes, la limite est de {limit}. Regroupe des étapes ou découpe en deux travaux."
    with _lock:
        data = load()
        if _find(data, nom) and _key(_find(data, nom)["nom"]) == _key(nom):
            return f"ERREUR : un travail « {nom} » existe déjà (action etat, reprendre ou annuler)."
        if len([t for t in data["travaux"] if t["etat"] in OPEN]) >= MAX_OPEN:
            return f"ERREUR : déjà {MAX_OPEN} travaux ouverts. Termine ou annule l'un d'eux d'abord."
        data["travaux"].append({
            "nom": nom, "objectif": " ".join(str(objectif).split()), "etat": "en_cours", "cree": time.time(),
            "maj": time.time(), "motif": "", "accord": False, "en_route": False,
            "etapes": [{"texte": s, "etat": "a_faire", "resume": "", "essais": 0} for s in steps]})
        save(data)
    return (f"Travail « {nom} » enregistré : {len(steps)} étapes. Je m'en occupe étape par étape quand je suis "
            "au calme, et je préviens à la fin ou si quelque chose bloque.")


def prompt(t: dict, i: int) -> str:
    steps = t["etapes"]
    done = [f"{k + 1}. {e['texte']} — {e['resume'] or LABELS.get(e['etat'], e['etat'])}"
            for k, e in enumerate(steps[:i]) if e["etat"] != "a_faire"]
    rest = [f"{k + 1}. {e['texte']}" for k, e in enumerate(steps) if k > i and e["etat"] == "a_faire"]
    note = ""
    if t.get("repris"):
        note += ("Cette étape a peut-être été commencée avant un arrêt : regarde d'abord ce qui est déjà fait, "
                 "ne le refais pas en double.\n")
    if steps[i]["essais"] and t.get("motif"):
        note += f"Un essai précédent n'a pas abouti ({t['motif'][:300]}) : essaie autrement.\n"
    rule = REGLE
    if t.get("accord"):
        rule = (f"Il a donné son accord pour : {t.get('demande') or 'cette étape'}. Fais-le, et rien d'autre "
                "d'irréversible.")
    last = "" if rest else " (dernière étape : ajoute en une phrase le bilan de tout le travail)"
    return PROMPT.format(
        nom=t["nom"], i=i + 1, n=len(steps), objectif=t["objectif"] or t["nom"],
        fait="Déjà fait :\n" + "\n".join(done) + "\n" if done else "", etape=steps[i]["texte"],
        reste="Restera ensuite (ne le fais pas maintenant) :\n" + "\n".join(rest) + "\n" if rest else "",
        note=note, regle=rule, fin=last)


def verdict(answer: str) -> tuple[str, str]:
    """Lit la dernière ligne de verdict : ('reussie' | 'echouee' | 'accord' | '', résumé)."""
    found = VERDICT.findall(str(answer or ""))
    if not found:
        return "", " ".join(str(answer or "").split())[:300]
    head, text = found[-1]
    kind = {"etape reussie": "reussie", "etape echouee": "echouee"}.get(_key(head), "accord")
    return kind, " ".join(text.split())[:400]


def _guard(authorised: bool, hits: list):
    def check(name: str, args: dict) -> str:
        if name in INTERDITS:
            return f"ERREUR : l'outil {name} ne s'utilise pas pendant un travail long."
        if authorised:
            return ""
        t = TOOLS.get(name)
        asks = name in SENSIBLES or bool(t and t.always and name != "trier_fichiers")     # lui ne demande que pour jeter
        if not asks and t and t.confirm:            # l'outil lui-même juge l'action délicate
            try:
                asks = bool(t.confirm(args))
            except Exception:
                asks = True
        if asks:
            hits.append(name)
            return REFUS
        return ""
    return check


def _channel(authorised: bool):
    from ..core import Channel

    class Silent(Channel):
        """Personne en face : une confirmation n'est accordée que s'il a déjà dit oui pour cette étape."""
        name = "travail"

        def confirm(self, question: str) -> bool:
            return authorised

        def notify(self, message: str) -> None:
            pass
    return Silent()


def idle(core, now: float | None = None) -> bool:
    if getattr(core, "channel", None) is not None:
        return False
    return (time.time() if now is None else now) - float(getattr(core, "last", 0) or 0) >= float(options()["calme"])


def due(core, now: float | None = None) -> bool:
    if not options()["actif"] or not idle(core, now):
        return False
    with _lock:
        data = load()
        return bool(_current(data)) and _budget(data) > 0


def advance(core) -> str:
    """Exécute une étape du premier travail en cours. Renvoie une ligne de bilan, ou '' si rien n'a été fait."""
    with _lock:
        data = load()
        t = _current(data)
        if t is None:
            return ""
        i = _next(t)
        if i is None:
            return _finish(core, data, t)
        if _budget(data) <= 0:
            if data.get("plein") != _today():
                data["plein"] = _today()
                save(data)
                core.notify(f"J'ai atteint la limite de {options()['etapes_par_jour']} étapes de travaux pour "
                            f"aujourd'hui. Le travail « {t['nom']} » continuera demain.")
            return ""
        lock = getattr(core, "lock", None)
        if lock is not None and not lock.acquire(blocking=False):
            return ""                               # une demande est en cours : elle passe avant
        nom, authorised, text = t["nom"], bool(t.get("accord")), prompt(t, i)
        t.update(en_route=True, maj=time.time())
        data["etapes_jour"] = int(data.get("etapes_jour", 0)) + 1
        save(data)
    hits: list = []
    state["etape"] = f"{nom}, étape {i + 1}"
    runtime.garde = _guard(authorised, hits)
    try:
        try:
            answer = core.ask(text, _channel(authorised), note=False)
        except Exception as e:
            answer = f"ÉTAPE ÉCHOUÉE : {type(e).__name__} : {str(e)[:200]}"
        trace = list(getattr(core, "trace", None) or [])
    finally:
        runtime.garde = None
        state["etape"] = ""
        if lock is not None:
            lock.release()
    kind, summary = verdict(answer)
    if kind == "reussie" and trace and not any(c.get("ok") for c in trace):
        kind, summary = "echouee", "aucun outil n'a abouti pendant l'étape, malgré une réponse positive"
    if kind == "" and hits:
        kind, summary = "accord", f"utiliser {', '.join(sorted(set(hits)))} pour : {t['etapes'][i]['texte']}"
    with _lock:
        data = load()
        t = _find(data, nom, states=tuple(LABELS))
        if t is None or i >= len(t["etapes"]):
            return ""
        step = t["etapes"][i]
        t.update(en_route=False, repris=False, maj=time.time())
        message = ""
        if kind == "reussie":
            step.update(etat="faite", resume=summary or "fait")
            t.update(accord=False, demande="", motif="")
            if t["etat"] == "en_cours" and _next(t) is None:
                return _finish(core, data, t)
        elif kind == "accord":
            t["demande"] = summary or step["texte"]
            if t["etat"] == "en_cours":
                t.update(etat="accord", accord=False)
                message = (f"Travail « {nom} », étape {i + 1} : il me faut ton accord pour {t['demande']}. "
                           "Dis-moi oui, ou de passer l'étape.")
        else:
            step["essais"] += 1
            t.update(motif=summary or "pas de résultat clair", accord=False)
            if t["etat"] == "en_cours" and step["essais"] >= int(options()["essais"]):
                t["etat"] = "bloque"
                message = (f"Travail « {nom} » bloqué à l'étape {i + 1} sur {len(t['etapes'])} : {t['motif'][:200]}. "
                           "Dis-moi de reprendre, de passer l'étape ou d'annuler.")
        save(data)
    runtime.log("travail", f"{nom}, étape {i + 1} : {kind or 'sans verdict'} — {summary[:200]}")
    if message:
        core.notify(message)
    return f"{nom}, étape {i + 1} : {kind or 'sans verdict'}"


def _finish(core, data: dict, t: dict) -> str:
    t.update(etat="termine", en_route=False, maj=time.time(), fin=time.time())
    save(data)
    done = [e for e in t["etapes"] if e["etat"] == "faite"]
    skipped = len(t["etapes"]) - len(done)
    tail = done[-1]["resume"] if done else ""
    runtime.log("travail", f"{t['nom']} : terminé")
    core.notify(f"Travail « {t['nom']} » terminé, {len(done)} étapes faites"
                + (f", {skipped} passées" if skipped else "") + f". {tail}".rstrip())
    return f"{t['nom']} : terminé"


def recover() -> list[str]:
    """Au lancement : repère les travaux qu'un arrêt a coupés en pleine étape. Renvoie ce qu'il faut annoncer."""
    out = []
    with _lock:
        data = load()
        for t in data["travaux"]:
            if t["etat"] in OPEN and t.get("en_route"):
                t.update(en_route=False, repris=True)
        t = _current(data)
        if t is not None and _next(t) is not None and (t.get("repris") or _next(t) > 0):
            out.append(f"Je reprends le travail « {t['nom']} » à l'étape {_next(t) + 1} sur {len(t['etapes'])}.")
        if any(t.get("repris") for t in data["travaux"]):
            save(data)
    return out


def start(core) -> None:
    """Fil discret : une étape à la fois, seulement quand Jarvis est au calme."""
    def loop() -> None:
        time.sleep(60)
        try:
            if options()["actif"]:
                for line in recover():
                    core.notify(line)
        except Exception as e:
            print(f"[travaux] {type(e).__name__}: {e}")
        while True:
            try:
                if due(core):
                    advance(core)
            except Exception as e:
                print(f"[travaux] {type(e).__name__}: {e}")
            time.sleep(15)

    threading.Thread(target=loop, daemon=True).start()


# --------------------------------------------------------------------------- outils
@tool("lancer_travail",
      "Confie-toi un travail LONG en plusieurs temps, à faire avec tes propres outils (e-mails, fichiers, agenda, "
      "navigateur, logiciels) : « trie mes factures de l'année et fais le tableau », « prépare le dossier du "
      "bateau ». Écris le plan : des étapes numérotées, chacune faisable et vérifiable seule, dans l'ordre. Le "
      "travail est gardé sur le disque, exécuté étape par étape quand tu es au calme, contrôlé à chaque étape, "
      "et repris tout seul après un arrêt du PC. Rien d'irréversible n'y est fait sans son accord. Pour une "
      "recherche documentaire ou un programme à écrire dans un dossier, préfère lancer_mission.",
      {"nom": {"type": "string", "description": "Nom court et parlant (ex. « factures 2026 »)."},
       "objectif": {"type": "string", "description": "Le résultat attendu, en une ou deux phrases complètes."},
       "etapes": {"type": "array", "items": {"type": "string"},
                  "description": "Le plan, dans l'ordre : une phrase autonome par étape, avec ce qui permet de la vérifier."}},
      ["nom", "objectif", "etapes"],
      confirm=lambda a: f"Lancer le travail « {a['nom']} » ? Il consommera une partie du forfait.")
def lancer_travail(nom: str, objectif: str, etapes: list) -> str:
    if state["etape"]:
        return "ERREUR : pas de nouveau travail depuis une étape de travail."
    if not options()["actif"]:
        return "ERREUR : les travaux longs sont coupés (outil travaux, action activer)."
    return create(nom, objectif, etapes)


def _save_setting(active: bool) -> None:
    runtime.config.setdefault("travaux", {})["actif"] = active
    path = _config.DATA / "reglages_voix.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    saved.setdefault("travaux", {})["actif"] = active
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")


def _line(t: dict, detail: bool = False) -> str:
    n, i = len(t["etapes"]), _next(t)
    done = len([e for e in t["etapes"] if e["etat"] != "a_faire"])
    line = f"- {t['nom']} : {LABELS.get(t['etat'], t['etat'])}, {done} étapes sur {n} traitées"
    if t["etat"] in OPEN and i is not None:
        line += f" ; prochaine : {i + 1}. {t['etapes'][i]['texte']}"
    if t["etat"] == "accord":
        line += f" ; accord demandé pour : {t.get('demande', '')}"
    if t["etat"] == "bloque":
        line += f" ; blocage : {t.get('motif', '')[:200]}"
    if detail:
        line += f"\n  Objectif : {t['objectif']}"
        for k, e in enumerate(t["etapes"]):
            line += f"\n  {k + 1}. [{LABELS.get(e['etat'], e['etat'].replace('_', ' '))}] {e['texte']}"
            if e["resume"]:
                line += f" — {e['resume']}"
    return line


@tool("travaux",
      "Suit et pilote les travaux longs lancés par lancer_travail. etat : où ça en est (avec nom : le détail des "
      "étapes) ; pause / reprendre : suspend ou relance (reprendre relance aussi un travail bloqué) ; accord : il "
      "dit oui à l'action qu'un travail attend ; passer : saute l'étape en attente (il refuse l'action, ou "
      "l'étape bloque) ; annuler : abandonne le travail ; couper / activer : arrête ou reprend tous les travaux.",
      {"action": {"type": "string",
                  "enum": ["etat", "pause", "reprendre", "accord", "passer", "annuler", "couper", "activer"]},
       "nom": {"type": "string", "description": "Nom du travail (inutile s'il n'y en a qu'un)."}}, ["action"])
def travaux(action: str = "etat", nom: str = "") -> str:
    action = extras._plain(action).strip()
    if action in ("couper", "activer"):
        _save_setting(action == "activer")
        return ("Travaux longs activés." if action == "activer" else
                "Travaux longs coupés : plus aucune étape ne sera exécutée. Les plans restent enregistrés.")
    with _lock:
        data = load()
        if action == "etat":
            if nom:
                t = _find(data, nom, states=tuple(LABELS))
                return _line(t, detail=True) if t else f"ERREUR : aucun travail nommé « {nom} »."
            items = data["travaux"][-8:]
            if not items:
                return "Aucun travail long enregistré."
            head = "" if options()["actif"] else "Les travaux longs sont coupés.\n"
            if state["etape"]:
                head += f"En ce moment : {state['etape']}.\n"
            return head + "\n".join(_line(t) for t in items)
        t = _find(data, nom)
        if t is None:
            names = ", ".join(x["nom"] for x in data["travaux"] if x["etat"] in OPEN)
            return (f"ERREUR : précise le travail ({names})." if names and not nom else
                    f"ERREUR : aucun travail ouvert nommé « {nom} »." if nom else "Aucun travail ouvert.")
        i = _next(t)
        if action == "pause":
            t["etat"] = "pause"
            out = f"Travail « {t['nom']} » en pause" + (" après l'étape en cours." if t.get("en_route") else ".")
        elif action == "reprendre":
            if t["etat"] == "accord":
                return (f"Le travail « {t['nom']} » attend son accord pour : {t.get('demande', '')}. "
                        "Action accord s'il dit oui, passer s'il refuse.")
            if i is not None:
                t["etapes"][i]["essais"] = 0
            t["etat"] = "en_cours"
            out = f"Travail « {t['nom']} » relancé" + (f" à l'étape {i + 1}." if i is not None else ".")
        elif action == "accord":
            if t["etat"] != "accord":
                return f"Le travail « {t['nom']} » n'attend aucun accord."
            t.update(etat="en_cours", accord=True)
            out = f"Accord noté : le travail « {t['nom']} » continue."
        elif action == "passer":
            if i is None:
                return f"Le travail « {t['nom']} » n'a plus d'étape à passer."
            t["etapes"][i].update(etat="passee", resume=t.get("motif", "") and f"passée ({t['motif'][:120]})")
            t.update(etat="en_cours", accord=False, demande="", motif="")
            out = f"Étape {i + 1} passée, le travail « {t['nom']} » continue."
        elif action == "annuler":
            t.update(etat="annule", accord=False)
            out = f"Travail « {t['nom']} » annulé. Ce qui était déjà fait reste en place."
        else:
            return f"ERREUR : action inconnue '{action}'."
        t["maj"] = time.time()
        save(data)
    return out
