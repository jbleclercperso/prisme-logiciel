"""Planning : instructions exécutées automatiquement à heure fixe, et surveillance du PC (batterie, disque)."""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time

from .. import config as _config
from .registry import runtime, tool

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
_lock = threading.Lock()
_alerts: dict[str, float] = {}


def _file():
    return _config.DATA / "planning.json"


def _load() -> list[dict]:
    return _config.lire_json(_file(), [])


def _save(items: list[dict]) -> None:
    _config.ecrire_json(_file(), items, 2)


def _parse_days(jours: str) -> list[int]:
    j = jours.lower()
    if not j or "tous" in j or "chaque jour" in j or "quotidien" in j:
        return list(range(7))
    if "semaine" in j or "ouvr" in j:
        return [0, 1, 2, 3, 4]
    if "week" in j:
        return [5, 6]
    days = [i for i, name in enumerate(JOURS) if name in j]
    return days or list(range(7))


@tool("planifier",
      "Programme une instruction que Jarvis exécutera automatiquement à heure fixe, comme si l'utilisateur la "
      "lui disait (ex. briefing du matin : météo, e-mails non lus, tâches du jour ; « à 18 h en semaine, "
      "ferme Outlook et lance Spotify »).",
      {"nom": {"type": "string"},
       "heure": {"type": "string", "description": "HH:MM (24 h)."},
       "jours": {"type": "string", "description": "'tous les jours', 'en semaine', 'week-end', ou 'lundi, jeudi'."},
       "instruction": {"type": "string", "description": "Ce que Jarvis doit faire, rédigé comme une demande."}},
      ["nom", "heure", "instruction"])
def planifier(nom: str, heure: str, instruction: str, jours: str = "tous les jours") -> str:
    h, m = (int(x) for x in re.split(r"[:h]", heure.strip())[:2])
    if not (0 <= h < 24 and 0 <= m < 60):
        return "ERREUR : heure invalide."
    with _lock:
        items = [i for i in _load() if i["nom"].lower() != nom.lower()]
        days = _parse_days(jours)
        items.append({"nom": nom, "heure": f"{h:02d}:{m:02d}", "jours": days, "instruction": instruction,
                      "dernier": ""})
        _save(items)
    return f"Planifié : « {nom} » à {h:02d}:{m:02d}, {', '.join(JOURS[d] for d in days)}."


@tool("planning", "Liste les instructions planifiées, ou en supprime une.",
      {"action": {"type": "string", "enum": ["lister", "supprimer"]}, "nom": {"type": "string"}}, ["action"])
def planning(action: str, nom: str = "") -> str:
    with _lock:
        items = _load()
        if action == "supprimer":
            if not nom.strip():
                return "ERREUR : quelle planification ? Il me faut son nom."
            kept = [i for i in items if nom.lower() not in i["nom"].lower()]
            partis = [i for i in items if i not in kept]
            if partis:
                _save(kept)
                from . import annulation
                annulation.record(f"suppression de « {partis[0]['nom']} » du planning",
                                  lambda: _save(_load() + [i for i in partis if i not in _load()]))
            return f"{len(items) - len(kept)} planification(s) supprimée(s)."
    return "\n".join(f"- {i['nom']} : {i['heure']} ({', '.join(JOURS[d] for d in i['jours'])}) — {i['instruction']}"
                     for i in items) or "Rien de planifié."


def due(now: dt.datetime | None = None) -> list[dict]:
    """Renvoie les planifications à exécuter maintenant et les marque comme faites pour aujourd'hui."""
    now = now or dt.datetime.now()
    today, hhmm = now.strftime("%Y-%m-%d"), now.strftime("%H:%M")
    out = []
    with _lock:
        items = _load()
        for i in items:
            # tolérance de 10 minutes si le PC était occupé ou en veille à l'heure dite
            late = (now - now.replace(hour=int(i["heure"][:2]), minute=int(i["heure"][3:]), second=0)).total_seconds()
            if now.weekday() in i["jours"] and i.get("dernier") != today and hhmm >= i["heure"] and late < 600:
                i["dernier"] = today
                out.append(i)
        if out:
            _save(items)
    return out


def _watch() -> list[str]:
    """Alertes de surveillance (au plus une par sujet toutes les 6 heures)."""
    import psutil
    alerts = []

    def once(key: str, message: str) -> None:
        if time.time() - _alerts.get(key, 0) > 6 * 3600:
            _alerts[key] = time.time()
            alerts.append(message)

    bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if bat and not bat.power_plugged and bat.percent <= 15:
        once("batterie", f"La batterie est à {bat.percent:.0f} pour cent, pensez à brancher le chargeur.")
    for part in psutil.disk_partitions():
        try:
            u = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        if u.total > 10 * 2**30 and u.free < 5 * 2**30:
            once(f"disque{part.device}", f"Le disque {part.device[:2]} est presque plein : "
                                          f"il reste {u.free / 2**30:.1f} giga-octets.")
    return alerts


BRIEF = ("[Rapport du matin] Prépare mon rapport du matin. Rassemble avec tes outils : la météo du jour{ville}, "
         "{maree}"
         "mes rendez-vous d'aujourd'hui et de demain (agenda), mes tâches en attente (taches), mes rappels "
         "(lister_rappels), et mes e-mails suivis restés sans réponse depuis une semaine (emails_a_traiter) ; "
         "pour chacun de ces e-mails, propose en une phrase ce que tu répondrais. Regarde aussi mes e-mails des "
         "sept derniers jours (lire_emails avec depuis_jours=7, nombre=40) et relève seulement les colis en "
         "cours de livraison (transporteur, date prévue) et les factures ou échéances à payer (montant, date "
         "limite).{veille} Ignore sans le mentionner une "
         "source qui n'est pas configurée ou vide. Montre le tout dans une fiche avec l'outil afficher (titre "
         "« Rapport du matin »), puis dis à voix haute seulement l'essentiel en deux phrases, en commençant "
         "par ce qui demande une action de ma part.")


def _brief_file():
    return _config.DATA / "rapport_matin.json"


def brief_due(now: dt.datetime | None = None) -> bool:
    """Vrai une fois par jour, à partir de l'heure réglée (ou dès le lancement si elle est déjà passée)."""
    hour = str(runtime.config.get("rapport_matin", "") or "").strip()
    if not hour:
        return False
    now = now or dt.datetime.now()
    try:
        h, m = (int(x) for x in re.split(r"[:h]", hour)[:2])
    except ValueError:
        return False
    if (now.hour, now.minute) < (h, m) or now.hour >= 14:        # plus de rapport « du matin » l'après-midi
        return False
    try:
        last = json.loads(_brief_file().read_text(encoding="utf-8")).get("jour", "")
    except (OSError, ValueError):
        last = ""
    return last != now.strftime("%Y-%m-%d")


def brief_done(now: dt.datetime | None = None) -> None:
    _brief_file().parent.mkdir(exist_ok=True)
    _brief_file().write_text(json.dumps({"jour": (now or dt.datetime.now()).strftime("%Y-%m-%d")}), encoding="utf-8")


def brief_prompt() -> str:
    city = str(runtime.config.get("ville", "") or "").strip()
    from .connecteurs import habitual_ports
    port = " et à ".join(habitual_ports())
    tide = (f"la marée du jour à {port} avec l'outil marees (appelle-le sans préciser de port) (donne en premier l'heure et la hauteur de la ou des "
            "basses mers, puis les pleines mers et le coefficient), ") if port else ""
    topics = runtime.config.get("veille") or []
    if isinstance(topics, str):
        topics = [t.strip() for t in topics.split(",") if t.strip()]
    watch = (" Cherche enfin sur Internet les nouvelles des dernières vingt-quatre heures sur : "
             + ", ".join(topics) + " ; deux lignes par sujet, avec la source.") if topics else ""
    return (BRIEF.replace("{ville}", f" à {city}" if city else " (si tu connais ma ville)")
            .replace("{maree}", tide).replace("{veille}", watch))


@tool("rapport_du_matin", "Prépare et affiche le rapport du matin tout de suite (météo, agenda, tâches, "
      "e-mails suivis en attente). Pour « fais-moi mon rapport », « quoi de prévu aujourd'hui ».")
def rapport_du_matin() -> str:
    return ("Fais-le maintenant en suivant cette consigne : " + brief_prompt().replace("[Rapport du matin] ", ""))


def start(core) -> None:
    """Lance le fil qui exécute le planning et la surveillance."""
    def loop() -> None:
        while True:
            time.sleep(20)
            try:
                for item in due():
                    answer = core.ask(f"[Instruction planifiée « {item['nom']} »] {item['instruction']}")
                    core.notify(answer)
                from .perso import agenda_due
                for alert in agenda_due():
                    core.notify(alert)
                from . import regles
                for rule, context in regles.check():
                    core.notify(core.ask(regles.prompt(rule, context)))
                if brief_due() and core.lock.acquire(blocking=False):
                    core.lock.release()
                    brief_done()                          # marqué avant : pas de boucle si la demande échoue
                    core.notify(core.ask(brief_prompt()))
                from . import bilan, souvenirs
                if bilan.due() and souvenirs.libre(core, 60) and core.lock.acquire(blocking=False):      # seulement si elle ne fait rien
                    core.lock.release()
                    core.emit("notification", "Je fais mon bilan de la journée…")
                    core.emit("jarvis", bilan.run(core))
                if runtime.config.get("surveillance", True):
                    for alert in _watch():
                        core.notify(alert)
            except Exception as e:
                print(f"[planning] {type(e).__name__}: {e}")

    from . import annulation
    annulation.purge()
    threading.Thread(target=loop, daemon=True).start()
