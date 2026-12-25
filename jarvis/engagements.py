"""Engagements datés repérés dans la conversation (0.45) : « je dois rappeler le couvreur jeudi » → Jarvis propose UNE
fois un rappel, au calme, puis n'en reparle plus. Oui, non, ou « oui à 14 heures ». Repéré sans modèle ; la relecture de
fond (souvenirs.py) ajoute les tournures que ces règles ne voient pas. Réglage : rappels_proposes (config.yaml), coupé
aussi à la voix : « arrête de me proposer des rappels »."""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time

from . import config as _config
from . import dates_fr
from .direct import fold

CALME = 12                          # secondes de silence avant de proposer
ECART = 600                         # au plus une proposition toutes les dix minutes
PERIME = 6 * 3600
REPONSE = 300                       # secondes pendant lesquelles « oui » répond à la proposition
HEURE_DEFAUT = dt.time(9)

_VERBE = r"(?:(?:me|te|se|le|la|les|lui|leur|nous|vous|y|en) |[mtsl]')*[a-z']*(?:er|ir|re|oir)"
_verrou = threading.RLock()         # la voix note et répond pendant que le fil de fond propose
# ni une chose à faire, ni une date sûre : « il faut attendre lundi », « je dois dire que demain… », « jeudi ou vendredi »
_VAGUE = re.compile(r"(?:(?:me |se |nous |y )?(?:attendre|voir|dormir|parler?|partir|reposer|avouer|admettre|reconnaitre|etre|avoir|"
                    r"faire|penser|aller|lever|coucher)|avoir fini|(?:le|la|l'|ca) ?(?:faire|finir)|faire ca|y aller|(?:dire|avouer|admettre|reconnaitre|avoir|supposer|croire) (?:que|qu'|du|raison)\b.*)")
_AUTRE = re.compile(r"[,;] ?(?:il|elle|on|ils|elles|c'|je|j'|tu|mais|car|parce)|\b(?:il|elle|ils|elles|on) (?:est|a|sont|ont|m'a|s'est|etait|vient|doit)\b")
_INFINITIF = {"fasse": "faire", "aille": "aller", "sois": "être", "prenne": "prendre", "aie": "avoir", "vienne": "venir",
              "mette": "mettre", "rende": "rendre", "finisse": "finir", "parte": "partir", "ecrive": "écrire", "dise": "dire"}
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
        return [e for e in d if isinstance(e, dict) and all(k in e for k in ("phrase", "quoi", "jour"))
                and isinstance(e.get("quand", 0), (int, float))] if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _ecrire(items: list[dict]) -> None:
    from .tools.extras import ecrire_json
    ecrire_json(_file(), items[-100:])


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
        if re.search(rf"\bou (?:\w+ ){{0,2}}(?:{'|'.join(dates_fr.JOURS)}|demain|apres demain|plus tard)\b", f):
            continue                                                # « jeudi ou vendredi » : pas décidé
        apres = [a for a, _ in date["places"] if a >= m.end("p")]
        if apres and _AUTRE.search(f[m.end("p"):min(apres)]):
            continue                                                # « rappeler le couvreur, il est venu lundi »
        quoi = bout[debut:] if re.match(r"j'ai (?!promis)", m["p"]) else bout[m.end("p"):]
        base = len(bout) - len(quoi)
        for a, b in sorted(date["places"], reverse=True):       # la date retirée : elle est dite à part
            a, b = max(0, a - base), max(0, b - base)
            quoi = quoi[:a] + quoi[b:]
        quoi = re.sub(r"\b(?:et|avant|pour|a|à|vers|le|d'ici)\s*$", "", " ".join(quoi.split()).strip(" ,.;:!")).strip(" ,.")
        quoi = re.split(r",? (?:et|mais|car|parce que?|donc|sinon) (?:je|j'|il|elle|on|c'|qu'|que)\b ?", quoi)[0].strip(" ,.")
        mots = quoi.split(" ", 1)
        if fold(mots[0]) in _INFINITIF:                             # « il faut que je fasse la vidange » → « faire la vidange »
            quoi = " ".join([_INFINITIF[fold(mots[0])]] + mots[1:])
        if len(quoi) < 4 or len(quoi.split()) > 18 or _VAGUE.fullmatch(fold(quoi)):
            continue
        if any(a < debut for a, _ in date["places"]):
            debut = min(a for a, _ in date["places"])               # « demain je dois… »
        if any(re.match(r"(?:avant|d'ici)\b", f[a:b]) for a, b in date["places"]) \
                and date["jour"] > (maintenant or dt.datetime.now()).date() + dt.timedelta(days=1):
            date["jour"] -= dt.timedelta(days=1)                    # « avant lundi » : la veille au plus tard
        return {"phrase": bout[debut:].strip(" .!"), "quoi": quoi, "jour": date["jour"].isoformat(),
                "heure": f"{date['heure']:%H:%M}" if date["heure"] else ""}
    return None


def _meme_chose(a: str, b: str) -> bool:
    """« rappeler le couvreur » = « le couvreur » ; ≠ « rappeler la banque » : plus de la moitié des mots, pas le verbe seul."""
    from .tools.extras import racines
    x, y = racines(a), racines(re.sub(r"^rappel : ", "", b, flags=re.I))
    return bool(x and y) and len(x & y) > 0.5 * min(len(x), len(y))


def _pareil(a: dict, b: dict) -> bool:
    return a["jour"] == b["jour"] and _meme_chose(a["quoi"], b["quoi"])


def _deja_prevu(e: dict) -> bool:
    """Un rendez-vous de l'agenda ou un rappel dit déjà la même chose."""
    from .tools import extras
    try:
        agenda = json.loads((_config.DATA / "agenda.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        agenda = []
    autres = [(str(a.get("date")), str(a.get("titre", ""))) for a in agenda if isinstance(a, dict)]
    autres += [(w.date().isoformat(), msg) for w, msg, _ in extras._timers]
    return any(j == e["jour"] and _meme_chose(e["quoi"], t) for j, t in autres)


def ajouter(e: dict) -> bool:
    if not actif() or _deja_prevu(e):
        return False
    with _verrou:
        items = lire()
        if any(_pareil(e, x) for x in items):               # déjà proposé, accepté ou refusé : plus jamais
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
    # le micro ne s'ouvre pas tout seul après une annonce ; son nom n'est pas prononcé, pour qu'elle ne se réveille pas elle-même
    return f"Au fait, tu as dit : « {e['phrase']} ». Je te le rappelle {_moment(quand(e))} ? Dis mon nom, puis oui ou non."


def tour(core) -> dict | None:
    """Au calme : pose la question, une seule fois. Renvoie l'engagement proposé."""
    from .tools.registry import runtime
    from .tools import souvenirs
    with _verrou:
        items = lire()
        attente = [e for e in items if e.get("etat") == "a_proposer"]
        if not attente:
            return None
        now, change = time.time(), False
        for e in attente:
            if not actif() or now - e.get("quand", 0) > PERIME or quand(e) is None or _deja_prevu(e):    # mis à l'agenda entre-temps
                e["etat"], change = "perime", True
        attente = [e for e in attente if e["etat"] == "a_proposer"]
        choisi = None
        if attente and now - max((e.get("propose", 0) for e in items), default=0) >= ECART and _calme(core):
            choisi, change = attente[-1], True
            choisi.update(etat="propose", propose=now, demande=int(runtime.demande or 0))
        if change:
            _ecrire(items)                                  # noté AVANT de parler : jamais deux fois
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
    def noter_etat(etat: str) -> None:
        with _verrou:
            items = lire()
            for x in items:
                if x.get("etat") == "propose" and x["phrase"] == e["phrase"]:
                    x["etat"] = etat
            _ecrire(items)
    if decision != "oui":
        noter_etat("refuse")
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
        fait = str(agenda("ajouter", titre=_a_toi(e["quoi"]), date=t.date().isoformat(), heure=f"{t:%H:%M}", rappel_minutes=0))
        if fait.startswith("ERREUR"):
            return fait
    else:
        extras._schedule(secondes, message)

        def defaire() -> None:
            for x in [x for x in extras._timers if x[1] == message]:
                x[2].cancel()
                extras._timers.remove(x)
            extras._save_reminders()
        annulation.record(f"rappel « {e['quoi'][:50]} »", defaire)
    noter_etat("accepte")
    return f"C'est noté, je te le rappelle {_moment(t)}."
