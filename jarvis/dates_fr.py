"""Dates et heures dites en français (« jeudi », « demain à 14 h », « le 12 janvier », « dans trois jours »),
sans modèle : pour les engagements à rappeler et les questions sur le passé (« qu'est-ce que je t'ai dit hier »)."""
from __future__ import annotations

import datetime as dt
import re

from .direct import NUM, fold, number

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre",
        "decembre"]
_NOMS_MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
              "novembre", "décembre"]
_J, _M = "|".join(JOURS), "|".join(MOIS)
_HEURE = (rf"(?:(?:a|vers|avant|des|pour) )?(?:(?P<h>\d{{1,2}}|{NUM}) ?(?:h(?![a-z])|heures?\b|:)(?: ?(?P<m>\d{{2}}|{NUM}|et demie?|"
          r"et quart|moins le quart))?(?: (?P<ap>du soir|de l'apres midi))?|(?P<midi>midi|minuit)(?P<demi> et demie?| et quart| moins le quart)?)")


def dire(jour: dt.date, aujourd_hui: dt.date | None = None, semaine: bool = False) -> str:
    """« le 3 décembre » (année seulement si elle change), « aujourd'hui », « hier »."""
    ref = aujourd_hui or dt.date.today()
    ecart = (ref - jour).days
    if ecart in (0, 1, -1):
        return {0: "aujourd'hui", 1: "hier", -1: "demain"}[ecart]
    texte = f"{'1er' if jour.day == 1 else jour.day} {_NOMS_MOIS[jour.month - 1]}"
    if jour.year != ref.year and abs(ecart) > 60:
        texte += f" {jour.year}"
    return (f"{JOURS[jour.weekday()]} {texte}" if semaine else f"le {texte}")


def dire_heure(h: dt.time) -> str:
    if (h.hour, h.minute) in ((12, 0), (0, 0)):
        return "midi" if h.hour else "minuit"
    return f"{h.hour} heure{'s' if h.hour > 1 else ''}" + (f" {h.minute:02d}" if h.minute else "")


def heure(texte: str) -> tuple[dt.time, tuple[int, int]] | None:
    """L'heure dite dans la phrase et sa place. « 14h », « deux heures et demie », « midi ». Une durée (« dans deux
    heures », « pendant 3 heures ») n'est pas une heure."""
    f = fold(texte)
    for m in re.finditer(_HEURE, f):
        if m.start() and f[m.start() - 1].isalnum():
            continue
        if re.search(r"\b(?:dans|pendant|depuis|en|toutes les|il y a|durant) $", f[:m.start()]):
            continue
        if m["midi"]:
            t = (720 if m["midi"] == "midi" else 0) + {" et quart": 15, " moins le quart": -15}.get(m["demi"], 30 if m["demi"] else 0)
            return dt.time(t % 1440 // 60, t % 60), m.span()
        h, reste = number(m["h"]), m["m"] or ""
        if h is None or h > 23:
            continue
        mn = {"et demi": 30, "et demie": 30, "et quart": 15, "moins le quart": -15}.get(reste)
        mn = (number(reste) or 0) if mn is None and reste else (mn or 0)
        if mn > 59:
            continue
        if m["ap"] and h < 12:
            h += 12
        total = (h * 60 + mn) % 1440
        return dt.time(total // 60, total % 60), m.span()
    return None


def trouver(texte: str, maintenant: dt.datetime | None = None) -> dict | None:
    """La première date À VENIR dite dans la phrase : {"jour", "heure" (ou None), "places": [(début, fin)…]}."""
    now = maintenant or dt.datetime.now()
    auj, f = now.date(), fold(texte)
    h = heure(texte)
    jour = place = None
    defaut = None
    m = re.search(r"\b(?:apres demain|d'ici demain|demain(?: (?P<q>matin|midi|soir|apres midi))?)\b", f)
    if m:
        jour, place = auj + dt.timedelta(days=2 if m[0].startswith("apres") else 1), m.span()
        defaut = {"soir": dt.time(18), "apres midi": dt.time(14), "midi": dt.time(12)}.get(m["q"] or "")
    if jour is None:
        m = re.search(r"\b(?:ce soir|cet apres midi|tout a l'heure|aujourd'hui)\b", f)
        if m:
            jour, place = auj, m.span()
            defaut = {"ce soir": dt.time(18), "cet apres midi": dt.time(14)}.get(m[0])
            if defaut and defaut <= now.time():
                defaut = None
    if jour is None:
        m = re.search(rf"\b(?:le |pour le |avant le |d'ici le )?(?:(?:{_J}) )?(?P<d>1er|premier|\d{{1,2}}|{NUM})(?: (?P<m>{_M})(?: (?P<y>20\d\d))?|"
                      r"/(?P<n>\d{1,2})(?:/(?P<y2>\d{2,4}))?)\b", f)
        if m:
            d = 1 if m["d"] in ("1er", "premier") else number(m["d"])
            mois = MOIS.index(m["m"]) + 1 if m["m"] else int(m["n"])
            an = int(m["y"] or m["y2"] or auj.year)
            an += 2000 if an < 100 else 0
            try:
                jour = dt.date(an, mois, d or 0)
                if jour < auj and not (m["y"] or m["y2"]):
                    jour = dt.date(an + 1, mois, d)
                place = m.span()
            except ValueError:
                jour = None
    if jour is None:
        m = re.search(rf"\b(?:(?:avant|d'ici|pour|ce|le) )?(?P<j>{_J})(?P<s> prochain| en huit| de la semaine prochaine)?"
                      r"(?: (?P<q>matin|midi|soir|apres midi))?\b(?! dernier| passe)", f)
        if m and not re.search(r"\b(?:tous les|chaque|les) $", f[:m.start()]) and not f[m.start():].startswith("le "):
            n = (JOURS.index(m["j"]) - auj.weekday()) % 7 or 7
            if (m["s"] or "").strip() in ("en huit", "de la semaine prochaine"):
                fin = 6 - auj.weekday()                      # la semaine d'après, jamais celle-ci
                n = n if n > fin and m["s"].strip() != "en huit" else n + 7
            jour, place = auj + dt.timedelta(days=n), m.span()
            defaut = {"soir": dt.time(18), "apres midi": dt.time(14), "midi": dt.time(12)}.get(m["q"] or "")
    if jour is None:
        m = re.search(rf"\bdans (?P<n>\d+|{NUM}) (?P<u>jours?|semaines?|mois)\b", f)
        if m and 0 < (number(m["n"]) or 0) <= 400:
            k = {"j": 1, "s": 7, "m": 30}[m["u"][0]]
            jour, place = auj + dt.timedelta(days=number(m["n"]) * k), m.span()
    if jour is None:
        m = re.search(r"\b(?:la semaine prochaine|la semaine qui vient)\b", f)
        if m:
            jour, place = auj + dt.timedelta(days=7 - auj.weekday()), m.span()
    if jour is None and h and dt.datetime.combine(auj, h[0]) > now:
        jour, place = auj, h[1]
    if jour is None or jour < auj:
        return None
    if h:
        t = h[0]
        if 5 <= t.hour < 12 and re.search(r"\bsoir\b", f) and "matin" not in f:                 # « demain soir à 8 heures » : 20 h
            t = t.replace(hour=t.hour + 12)
        elif 1 <= t.hour < 8 and re.search(r"\bapres midi\b", f) and "matin" not in f:
            t = t.replace(hour=t.hour + 12)
        elif t.hour == 0 and "minuit" in f and (place != h[1]):                                # « dimanche à minuit » : la fin
            jour += dt.timedelta(days=1)                                                       # du dimanche
        h = (t, h[1])
    quand = h[0] if h else defaut
    if quand and dt.datetime.combine(jour, quand) <= now:
        return None
    return {"jour": jour, "heure": quand, "places": [p for p in {place, h[1] if h else place} if p]}


def periode_passee(texte: str, aujourd_hui: dt.date | None = None) -> tuple[dt.date, dt.date] | None:
    """La période passée visée : « hier », « lundi dernier », « la semaine dernière », « le 12 décembre »."""
    auj, f = aujourd_hui or dt.date.today(), fold(texte)
    un = dt.timedelta(days=1)
    if re.search(r"\bavant[ -]hier\b", f):
        return auj - 2 * un, auj - 2 * un
    if re.search(r"\bhier\b", f):
        return auj - un, auj - un
    if re.search(r"\b(?:ce matin|aujourd'hui|tout a l'heure)\b", f):
        return auj, auj
    lundi = auj - dt.timedelta(days=auj.weekday())
    if re.search(r"\bla semaine (?:derniere|passee|d'avant)\b", f):
        return lundi - 7 * un, lundi - un
    if re.search(r"\bcette semaine\b", f):
        return lundi, auj
    if re.search(r"\ble mois (?:dernier|passe)\b", f):
        fin = auj.replace(day=1) - un
        return fin.replace(day=1), fin
    m = re.search(rf"\b(?P<d>1er|\d{{1,2}}) (?P<m>{_M})(?: (?P<y>20\d\d))?\b", f)
    if m:
        try:
            j = dt.date(int(m["y"] or auj.year), MOIS.index(m["m"]) + 1, 1 if m["d"] == "1er" else int(m["d"]))
            if j > auj and not m["y"]:
                j = j.replace(year=j.year - 1)
            return j, j
        except ValueError:
            return None
    m = re.search(rf"\b(?P<j>{_J})(?: dernier| passe)?\b(?! prochain)", f)
    if m:
        j = auj - dt.timedelta(days=(auj.weekday() - JOURS.index(m["j"])) % 7 or 7)
        return j, j
    return None
