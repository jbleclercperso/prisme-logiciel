"""Heures et jours dits à la voix (0.45) : l'heure ailleurs, « demain », « lundi 28 », réveils, minuteurs en cours.

Tout est calculé sur place. Les changements d'heure sont dans la table : Windows n'a pas la base des fuseaux
(paquet tzdata) ; un pays aux règles changeantes n'est donné que si la base est là, sinon la question va au cerveau.
"""
from __future__ import annotations

import datetime as dt
import re

from ..direct import JOURS, MOIS as MOIS_DITS, _say_duration, fold, key
from .registry import runtime, tool

MOIS = [fold(m) for m in MOIS_DITS]

# --------------------------------------------------------------------------- l'heure ailleurs
# noms acceptés (sans accents) || fuseau | décalage d'hiver en minutes | règle d'heure d'été (vide : aucune)
_LIEUX = """
londres,angleterre,royaume uni,grande bretagne,ecosse,edimbourg,manchester,liverpool||Europe/London|0|eu
dublin,irlande||Europe/Dublin|0|eu
lisbonne,porto,portugal||Europe/Lisbon|0|eu
paris,france,madrid,espagne,barcelone,rome,italie,milan,berlin,allemagne,munich,bruxelles,belgique,amsterdam,pays bas,suisse,geneve,zurich,vienne,autriche,prague,varsovie,pologne,stockholm,suede,oslo,norvege,copenhague,danemark,budapest||Europe/Paris|60|eu
athenes,grece,helsinki,finlande,bucarest,roumanie,kiev,ukraine||Europe/Athens|120|eu
istanbul,turquie,ankara||Europe/Istanbul|180|
moscou,saint petersbourg||Europe/Moscow|180|
reykjavik,islande||Atlantic/Reykjavik|0|
new york,washington,boston,miami,floride,philadelphie,atlanta,montreal,quebec,toronto,ottawa||America/New_York|-300|us
chicago,houston,dallas,texas,nouvelle orleans,winnipeg||America/Chicago|-360|us
denver,colorado||America/Denver|-420|us
los angeles,san francisco,californie,las vegas,seattle,vancouver,san diego||America/Los_Angeles|-480|us
mexico||America/Mexico_City|-360|
rio,rio de janeiro,sao paulo,brasilia||America/Sao_Paulo|-180|
buenos aires,argentine||America/Argentina/Buenos_Aires|-180|
bogota,colombie,lima,perou||America/Bogota|-300|
guadeloupe,martinique,pointe a pitre,fort de france,saint martin||America/Martinique|-240|
guyane,cayenne||America/Cayenne|-180|
reunion,ile de la reunion,maurice,ile maurice||Indian/Reunion|240|
mayotte,madagascar||Indian/Mayotte|180|
noumea,nouvelle caledonie||Pacific/Noumea|660|
tahiti,papeete,polynesie||Pacific/Tahiti|-600|
hawai,honolulu||Pacific/Honolulu|-600|
tokyo,japon,osaka,kyoto,seoul,coree,coree du sud||Asia/Tokyo|540|
pekin,shanghai,chine,hong kong,taiwan,taipei||Asia/Shanghai|480|
singapour,kuala lumpur,malaisie,manille,philippines,bali||Asia/Singapore|480|
bangkok,thailande,hanoi,vietnam,saigon,phnom penh,cambodge||Asia/Bangkok|420|
inde,new delhi,delhi,bombay,mumbai,bangalore||Asia/Kolkata|330|
dubai,emirats,emirats arabes unis,abou dabi||Asia/Dubai|240|
riyad,arabie saoudite,doha,qatar,koweit||Asia/Riyadh|180|
teheran,iran||Asia/Tehran|210|
dakar,senegal,abidjan,cote d'ivoire,bamako,mali||Africa/Dakar|0|
alger,algerie,tunis,tunisie,lagos,kinshasa,cameroun,douala||Africa/Algiers|60|
johannesburg,afrique du sud,le cap||Africa/Johannesburg|120|
nairobi,kenya||Africa/Nairobi|180|
sydney,melbourne,canberra||Australia/Sydney|600|au
brisbane||Australia/Brisbane|600|
perth||Australia/Perth|480|
auckland,wellington,nouvelle zelande||Pacific/Auckland|720|nz
casablanca,maroc,marrakech,rabat,agadir||Africa/Casablanca||
le caire,egypte||Africa/Cairo||
tel aviv,israel,jerusalem||Asia/Jerusalem||
santiago,chili||America/Santiago||
"""
LIEUX = {nom: tuple(ligne.split("|")[2:]) for ligne in _LIEUX.strip().splitlines()
         for nom in ligne.split("|")[0].split(",")}


def _dimanche(annee: int, mois: int, rang: int) -> dt.datetime:
    """Le n-ième dimanche du mois (rang -1 : le dernier), à minuit."""
    if rang > 0:
        d = dt.datetime(annee, mois, 1)
        return d + dt.timedelta(days=(6 - d.weekday()) % 7 + 7 * (rang - 1))
    d = dt.datetime(annee + mois // 12, mois % 12 + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def _decalage(base: int, regle: str, utc: dt.datetime) -> int:
    """Minutes d'avance sur l'heure universelle, heure d'été comprise."""
    h, local = dt.timedelta(hours=1), utc + dt.timedelta(minutes=base)      # heure d'hiver du lieu
    a = local.year
    if regle == "eu":
        ete = _dimanche(utc.year, 3, -1) + h <= utc < _dimanche(utc.year, 10, -1) + h
    elif regle == "us":
        ete = _dimanche(a, 3, 2) + 2 * h <= local < _dimanche(a, 11, 1) + h
    elif regle == "au":
        ete = not (_dimanche(a, 4, 1) + 2 * h <= local < _dimanche(a, 10, 1) + 2 * h)
    elif regle == "nz":
        ete = not (_dimanche(a, 4, 1) + 2 * h <= local < _dimanche(a, 9, -1) + 2 * h)
    else:
        ete = False
    return base + (60 if ete else 0)


def heure_ailleurs(lieu: str, utc: dt.datetime) -> dt.datetime | None:
    """L'heure qu'il est là-bas ; lieu : nom sans accents (« new york »). None : lieu inconnu."""
    got = LIEUX.get(lieu)
    if got is None:
        return None
    zone, base, regle = got
    try:
        from zoneinfo import ZoneInfo
        return utc.replace(tzinfo=dt.timezone.utc).astimezone(ZoneInfo(zone)).replace(tzinfo=None)
    except Exception:                       # Windows sans tzdata : la table
        if not base:
            return None
        return utc + dt.timedelta(minutes=_decalage(int(base), regle, utc))


def dire_heure(h: int, m: int) -> str:
    if m == 0:
        return {0: "minuit", 1: "1 heure"}.get(h, f"{h} heures")
    return f"{h} h {m:02d}"


# --------------------------------------------------------------------------- jours dits
_J, _M = "|".join(JOURS), "|".join(MOIS)
MOMENT = r"(?: (?:matin|midi|apres midi|soir))"


def jour_dit(texte: str, auj: dt.date) -> tuple[dt.date, str] | None:
    """« demain matin », « lundi », « samedi 2 janvier », « le 3 mars » → (jour, moment). Texte sans accents."""
    t = " ".join(texte.split())
    moment = next((m for m in ("apres midi", "matin", "midi", "soir") if re.search(rf"\b{m}$", t)), "")
    if t.startswith("apres demain"):
        return auj + dt.timedelta(days=2), moment if t != "apres demain" else ""
    if t.startswith("demain"):
        return auj + dt.timedelta(days=1), moment
    if t.startswith(("aujourd'hui", "ce matin", "ce midi", "cet apres midi", "ce soir")):
        return auj, moment
    m = re.fullmatch(rf"(?:le |ce )?(?:({_J})(?: prochain)?)?(?: ?(\d{{1,2}}|1er|premier)(?: ({_M}))?)?{MOMENT}?", t)
    if not m or not (m.group(1) or m.group(3)):
        return None
    if m.group(2):
        n = 1 if m.group(2) in ("1er", "premier") else int(m.group(2))
        for i in range(0, 13):                              # la prochaine date qui porte ce numéro (et ce mois)
            mois = (MOIS.index(m.group(3)) + 1) if m.group(3) else (auj.month - 1 + i) % 12 + 1
            an = auj.year + (i if m.group(3) else (auj.month - 1 + i) // 12)
            try:
                d = dt.date(an, mois, n)
            except ValueError:
                continue
            if d >= auj:
                return (d, moment) if not m.group(1) or d.weekday() == JOURS.index(m.group(1)) else None
        return None
    return auj + dt.timedelta(days=(JOURS.index(m.group(1)) - auj.weekday() - 1) % 7 + 1), moment


def dire_jour(d: dt.date, auj: dt.date) -> str:
    n = (d - auj).days
    if n in (0, 1, 2):
        return ("aujourd'hui", "demain", "après-demain")[n]
    num = "1er" if d.day == 1 else str(d.day)
    return JOURS[d.weekday()] if n < 7 else f"{JOURS[d.weekday()]} {num} {MOIS_DITS[d.month - 1]}"


def quand(heure: str, jour: str = "", maintenant: dt.datetime | None = None) -> dt.datetime:
    """L'instant d'un rappel : « 07:15 » et « 2026-12-28 », « demain », « lundi »… Sans jour : aujourd'hui, ou
    demain si l'heure est passée. ValueError si le jour est illisible ou déjà passé."""
    now = maintenant or dt.datetime.now()
    h, m = (int(x or 0) for x in (re.split(r"[:h]", heure.strip()) + ["0"])[:2])
    when = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if not jour.strip():
        return when if when > now else when + dt.timedelta(days=1)
    try:
        d = dt.date.fromisoformat(jour.strip())
    except ValueError:
        got = jour_dit(fold(jour).strip(" ."), now.date())
        if got is None:
            raise ValueError(f"jour incompris : {jour}") from None
        d = got[0]
    when = dt.datetime.combine(d, when.time())
    if when <= now:
        raise ValueError(f"le {d:%d/%m} à {h:02d}:{m:02d} est déjà passé")
    return when


# --------------------------------------------------------------------------- minuteurs, réveils et rappels en cours
def en_attente(quoi: str = "") -> list[tuple]:
    """Les (fin, message, minuterie) en cours, la plus proche d'abord. quoi : « minuteur », « reveil », « rappel »
    ou un mot du message ; vide : tout."""
    from . import extras
    now, q = dt.datetime.now(), key(quoi)
    items = sorted((x for x in list(extras._timers) if x[0] > now and x[2].is_alive()), key=lambda x: x[0])
    if not q:
        return items
    genre = {"minuteur": "minuteur", "reveil": "reveil", "alarme": "reveil", "rappel": "rappel"}.get(q)

    return [x for x in items if (_genre(x) == genre if genre else q in key(x[1]))]


def _genre(x: tuple) -> str:
    """Minuteur, réveil ou rappel : la marque posée par l'outil, sinon le début du message (« acheter un réveil » est un rappel)."""
    k = key(x[1])
    return getattr(x[2], "genre", "") or ("minuteur" if k.startswith(("le minuteur", "minuteur")) else
                                          "reveil" if k.startswith("reveil") else "rappel")


def _reste(s: float) -> str:
    s = max(1, int(round(s)))
    if s >= 3600:
        s -= s % 60
    elif s >= 600:
        s = round(s / 60) * 60
    return _say_duration(s)


def _nom(x: tuple) -> str:
    """« Le minuteur de 5 minutes est terminé. » → « le minuteur de 5 minutes » ; « Rappel : payer. » → « … payer »."""
    t = x[1].strip().rstrip(".")
    m = re.match(r"(?i)(le minuteur(?: de [^:]+?)?) est terminé(?: : (.+))?$", t)
    if m:
        return m.group(1)[0].lower() + m.group(1)[1:] + (f" pour {m.group(2)}" if m.group(2) else "")
    if t.lower().startswith("réveil"):
        return "le réveil"
    if _genre(x) == "minuteur":
        return f"le minuteur « {t} »"
    return "le rappel « " + re.sub(r"(?i)^(?:rappel : )+", "", t) + " »"


@tool("gerer_rappels",
      "Dit combien de temps il reste avant la fin d'un minuteur, d'un réveil ou d'un rappel, ou l'annule.",
      {"action": {"type": "string", "enum": ["reste", "annuler"]},
       "quoi": {"type": "string", "description": "minuteur, reveil, rappel, tous, ou un mot du rappel visé. Vide : le prochain."}},
      ["action"], court="Temps restant d'un minuteur, réveil ou rappel, ou son annulation.")
def gerer_rappels(action: str, quoi: str = "") -> str:
    from . import extras
    q = quoi.strip().lower()
    tous = q.startswith("tous") or q.startswith("tout")
    genre = re.sub(r"^(?:tou(?:s|t|tes)\b)? ?(?:(?:les|mes|le|la|mon)\b)? ?", "", key(q))       # « tous les rappels », « mon réveil »
    genre = genre.rstrip("s") if tous or genre in ("minuteurs", "reveils", "alarmes", "rappels") else genre
    genre = {"alarme": "reveil", "chrono": "minuteur"}.get(genre, genre)
    items = en_attente(genre)
    nom = {"minuteur": "minuteur", "reveil": "réveil", "rappel": "rappel"}.get(genre)
    if not items:
        return f"Aucun {nom} en cours." if nom else (f"Je n'ai aucun rappel sur « {quoi} »." if genre
                                                     else "Aucun minuteur ni rappel en cours.")
    now = dt.datetime.now()
    if action == "reste":
        w = items[0][0]
        s = f"Il reste {_reste((w - now).total_seconds())} pour {_nom(items[0])}"
        if (w - now).total_seconds() > 3600:
            s += f", ce sera à {dire_heure(w.hour, w.minute)}"
        return s + (f". Et {len(items) - 1} autre{'s' if len(items) > 2 else ''} après." if len(items) > 1 else ".")
    if tous and len(items) > 1 and not runtime.confirm(f"J'annule les {len(items)}, dont {_nom(items[0])} ?"):
        return "D'accord, je ne touche à rien."
    partis = items if tous else items[:1]
    for x in partis:
        x[2].cancel()
        if x in extras._timers:
            extras._timers.remove(x)
    extras._save_reminders()
    if len(partis) > 1:
        return f"C'est annulé : {len(partis)} en tout."
    fait = "J'ai annulé " + _nom(partis[0])
    return fait + (f". Il en reste {len(items) - 1}, le prochain à {dire_heure(items[1][0].hour, items[1][0].minute)}."
                   if len(items) > 1 and not tous else ".")
