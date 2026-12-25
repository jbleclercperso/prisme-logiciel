"""Engagements datés repérés dans la conversation (0.45) : « je dois rappeler le couvreur jeudi » → Jarvis propose UNE
fois un rappel, au calme, puis n'en reparle plus. Oui, non, ou « oui à 14 heures ». Repéré sans modèle ; la relecture de
fond (souvenirs.py) ajoute les tournures que ces règles ne voient pas. Réglage : rappels_proposes (config.yaml), coupé
aussi à la voix : « arrête de me proposer des rappels »."""
from __future__ import annotations

import datetime as dt
import json
import re
import time

from . import config as _config
from . import dates_fr
from .direct import fold

CALME = 12                          # secondes de silence avant de proposer
ECART = 600                         # au plus une proposition toutes les dix minutes
PERIME = 6 * 3600
REPONSE = 300                       # secondes pendant lesquelles « oui » répond à la proposition
HEURE_DEFAUT = dt.time(9)

_VERBE = r"[a-z']*(?:er|ir|re|oir)"
DOIT = re.compile(
    r"(?:^|[,.;:!] ?|\b(?:et|mais|car|donc|alors|puis|parce que|bon|ah|oh|tiens|au fait|en fait|aussi|sinon|vrai que|crois que|"
    rf"pense que|oublie pas que|{'|'.join(dates_fr.JOURS)}|demain|matin|midi|soir|prochaine?|apres midi) )(?P<p>(?:(?:il )?faut (?:absolument |vraiment |que je pense a |pas que j'oublie de )?"
    r"(?:que j(?:e |')(?!sache)|qu'on (?!sache))|(?:il )?faudra(?:it)? (?:que j(?:e |')|qu'on )|"
    rf"je (?:dois|devrai|vais devoir|devrais) (?:absolument |vraiment |encore |aussi )?(?={_VERBE}\b)|"
    rf"(?:il )?faut (?:absolument |vraiment )?(?={_VERBE}\b)|je ne dois pas oublier de |j'ai promis (?:a [\w-]+ )?(?:de |d')|"
    r"je me suis engage a |j'ai (?:un |une )?(?:rendez vous|rdv|reunion|controle technique|entretien|visite)\b))")
NON = re.compile(r"\?\s*$|\b(?:est ce que je dois|si je dois|rappelle moi|rappelez moi|mets? (?:moi )?un rappel|note|ajoute|"
                 r"previens moi|je ne dois (?:pas|plus) (?!oublier)|je n'ai pas|j'ai plus|j'aurais du|annule|imagine|"
                 r"par exemple|exemple|dans le film|dans l'histoire)\b")


def _file():
    return _config.DATA / "engagements.json"


def lire() -> list[dict]:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _ecrire(items: list[dict]) -> None:
    _config.DATA.mkdir(exist_ok=True)
    _file().write_text(json.dumps(items[-100:], ensure_ascii=False, indent=1), encoding="utf-8")


def actif() -> bool:
    from .tools.registry import runtime
    return bool(runtime.config.get("rappels_proposes", True))


def reperer(phrase: str, maintenant: dt.datetime | None = None) -> dict | None:
    """L'engagement daté dit dans la phrase : {"phrase", "quoi", "jour", "heure"} ou None. Exigeant : première personne,
    obligation, date précise à venir ; ni question, ni ordre, ni supposition."""
    phrase = " ".join(str(phrase).replace("’", "'").split())
    for bout in re.split(r"(?<=[.!?;])\s+", phrase):
        f = fold(bout)
        m = DOIT.search(f)
        if not m or NON.search(f) or len(bout) > 220:
            continue
        date = dates_fr.trouver(bout, maintenant)
        if date is None:
            continue
        debut = m.start("p")
        quoi = bout[debut:] if re.match(r"j'ai (?!promis)", m["p"]) else bout[m.end("p"):]
        base = len(bout) - len(quoi)
        for a, b in sorted(date["places"], reverse=True):       # la date retirée : elle est dite à part
            a, b = max(0, a - base), max(0, b - base)
            quoi = quoi[:a] + quoi[b:]
        quoi = re.sub(r"\b(?:et|avant|pour|a|à|vers|le|d'ici)\s*$", "", " ".join(quoi.split()).strip(" ,.;:!")).strip(" ,.")
        if len(quoi) < 4 or len(quoi.split()) > 18:
            continue
        if any(a < debut for a, _ in date["places"]):
            debut = min(a for a, _ in date["places"])               # « demain je dois… »
        if any(re.match(r"(?:avant|d'ici)\b", f[a:b]) for a, b in date["places"]) \
                and date["jour"] > (maintenant or dt.datetime.now()).date() + dt.timedelta(days=1):
            date["jour"] -= dt.timedelta(days=1)                    # « avant lundi » : la veille au plus tard
        return {"phrase": bout[debut:].strip(" .!"), "quoi": quoi, "jour": date["jour"].isoformat(),
                "heure": f"{date['heure']:%H:%M}" if date["heure"] else ""}
    return None


def _pareil(a: dict, b: dict) -> bool:
    from .tools.extras import racines
    x, y = racines(a["quoi"]), racines(b["quoi"])
    return a["jour"] == b["jour"] and bool(x & y) and len(x & y) >= 0.5 * min(len(x), len(y))


def _deja_prevu(e: dict) -> bool:
    """Un rendez-vous de l'agenda ou un rappel dit déjà la même chose."""
    from .tools import extras
    sens = extras.racines(e["quoi"])
    try:
        agenda = json.loads((_config.DATA / "agenda.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        agenda = []
    autres = [(str(a.get("date")), str(a.get("titre", ""))) for a in agenda if isinstance(a, dict)]
    autres += [(w.date().isoformat(), msg) for w, msg, _ in extras._timers]
    return any(j == e["jour"] and sens & extras.racines(t) for j, t in autres)


def ajouter(e: dict) -> bool:
    if not actif() or _deja_prevu(e):
        return False
    items = lire()
    if any(_pareil(e, x) for x in items):                   # déjà proposé, accepté ou refusé : plus jamais
        return False
    items.append({**e, "etat": "a_proposer", "quand": time.time()})
    _ecrire(items)
    return True


def noter(question: str, answer: str = "") -> None:
    """Après chaque échange. Rien si elle a déjà posé un rappel ou l'a proposé elle-même."""
    from .tools.registry import runtime
    if not actif():
        return
    faits = {str(t.get("outil")) for t in (getattr(runtime.core, "trace", None) or []) if t.get("ok")}
    if faits & {"rappel", "agenda", "taches", "minuteur", "planifier"} or re.search(r"\brappel", fold(answer)):
        return
    e = reperer(question)
    if e:
        ajouter(e)


def du_modele(d: dict, paroles: str) -> None:
    """Un engagement vu par la relecture de fond : gardé si ses mots et une date sont bien dans ce qu'il a dit."""
    from .tools.extras import racines
    try:
        jour = dt.date.fromisoformat(str(d.get("date", ""))[:10])
    except ValueError:
        return
    quoi = " ".join(str(d.get("quoi", "")).split()).strip(" .")
    sens = racines(quoi)
    if not dt.date.today() <= jour <= dt.date.today() + dt.timedelta(days=366) or not sens:
        return
    for bout in re.split(r"(?<=[.!?;])\s+|\n", paroles):
        f = fold(bout)
        date = dates_fr.trouver(bout)
        if date and date["jour"] == jour and not NON.search(f) and re.search(r"\b(?:je|j'|on|m'|me|moi)", f) \
                and len(sens & racines(bout)) >= 0.6 * len(sens):
            ajouter({"phrase": bout.strip(" .!")[:160], "quoi": quoi[:120], "jour": jour.isoformat(),
                     "heure": f"{date['heure']:%H:%M}" if date["heure"] else ""})
            return


def quand(e: dict, maintenant: dt.datetime | None = None) -> dt.datetime | None:
    """Le moment du rappel : une heure avant un rendez-vous à heure fixe, à l'heure dite sinon, 9 heures par défaut."""
    now = maintenant or dt.datetime.now()
    jour = dt.date.fromisoformat(e["jour"])
    if e.get("heure"):
        t = dt.datetime.combine(jour, dt.time.fromisoformat(e["heure"]))
        if re.match(r"j'ai\b", fold(e["quoi"])) and t - dt.timedelta(hours=1) > now:
            t -= dt.timedelta(hours=1)
    else:
        t = dt.datetime.combine(jour, HEURE_DEFAUT)
        if t <= now:
            t = now.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=2)
    return t if t > now and t.date() == jour else None


def _moment(t: dt.datetime) -> str:
    return f"{dates_fr.dire(t.date(), semaine=True)} à {dates_fr.dire_heure(t.time())}"


def _a_toi(quoi: str) -> str:
    """« J'ai rendez-vous avec mon frère » → « tu as rendez-vous avec ton frère »."""
    quoi = re.sub(r"^[Jj]['’]ai\b", "tu as", quoi)
    return re.sub(r"\b(mon|ma|mes)\b", lambda m: {"mon": "ton", "ma": "ta", "mes": "tes"}[m[1]], quoi)


def question(e: dict) -> str:
    t = quand(e)
    return f"Au fait, tu as dit : « {e['phrase']} ». Je te le rappelle {_moment(t)} ?"


def tour(core) -> dict | None:
    """Au calme : pose la question, une seule fois. Renvoie l'engagement proposé."""
    from .tools.registry import runtime
    from .tools import souvenirs
    items = lire()
    attente = [e for e in items if e.get("etat") == "a_proposer"]
    if not attente:
        return None
    now = time.time()
    for e in attente:
        if not actif() or now - e["quand"] > PERIME or quand(e) is None:
            e["etat"] = "perime"
    attente = [e for e in attente if e["etat"] == "a_proposer"]
    choisi = None
    if attente and now - max((e.get("propose", 0) for e in items), default=0) >= ECART and _calme(core):
        choisi = attente[-1]
        choisi.update(etat="propose", propose=now, demande=int(runtime.demande or 0))
    _ecrire(items)                                          # noté AVANT de parler : jamais deux fois
    if choisi:
        souvenirs.runtime.log("rappel", f"proposé : {choisi['phrase']}")
        core.notify(question(choisi))
    return choisi


def _calme(core) -> bool:
    return (getattr(core, "channel", None) is None and getattr(core, "etat", "repos") not in ("parle", "réfléchit", "agit", "écoute")
            and time.time() - float(getattr(core, "last", 0) or 0) >= CALME)


def en_attente() -> dict | None:
    """La proposition à laquelle « oui » ou « non » répond : posée il y a peu, et rien d'autre dit depuis."""
    from .tools.registry import runtime
    for e in reversed(lire()):
        if e.get("etat") == "propose":
            ok = time.time() - e.get("propose", 0) < REPONSE and int(runtime.demande or 0) - int(e.get("demande", -9)) <= 1
            return e if ok else None
    return None


def repondre(decision: str, heure: str = "", veille: bool = False) -> str:
    from .tools import annulation, extras
    e = en_attente()
    if e is None:
        return "ERREUR : aucun rappel proposé en attente."
    items = lire()
    mien = next(x for x in reversed(items) if x.get("etat") == "propose" and x["phrase"] == e["phrase"])
    if decision != "oui":
        mien["etat"] = "refuse"
        _ecrire(items)
        return "D'accord, pas de rappel."
    t = quand(e)
    h = dates_fr.heure(heure) if heure else None
    if t and veille:
        t = dt.datetime.combine(t.date() - dt.timedelta(days=1), dt.time(18))
    if t and h:
        t = dt.datetime.combine(t.date(), h[0])
    if t is None or t <= dt.datetime.now():
        return "ERREUR : ce moment est déjà passé."
    message = f"Rappel : {_a_toi(e['quoi'])}."
    secondes = (t - dt.datetime.now()).total_seconds()
    if secondes > 40 * 86400:                               # au-delà, une minuterie ne tient pas : l'agenda s'en charge
        from .tools.perso import agenda
        agenda("ajouter", titre=_a_toi(e["quoi"]), date=t.date().isoformat(), heure=f"{t:%H:%M}", rappel_minutes=0)
    else:
        extras._schedule(secondes, message)

        def defaire() -> None:
            for x in [x for x in extras._timers if x[1] == message]:
                x[2].cancel()
                extras._timers.remove(x)
            extras._save_reminders()
        annulation.record(f"rappel « {e['quoi'][:50]} »", defaire)
    mien["etat"] = "accepte"
    _ecrire(items)
    return f"C'est noté, je te le rappelle {_moment(t)}."
