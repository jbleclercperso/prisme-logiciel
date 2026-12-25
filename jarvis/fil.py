"""Le fil de la conversation (0.45), pour qu'elle puisse durer des heures.

- Les échanges sont gardés mot à mot ; quand ils prennent trop de place dans la fenêtre du modèle, les plus vieux sont
  résumés PAR LE MODÈLE, au calme (personne ne parle, ComfyUI ne génère pas), et ne lui sont plus envoyés (rien n'est effacé :
  brain._departs) ; la conversation allégée est relue d'avance : la demande suivante n'attend rien. Coupé net si une demande arrive.
- Le résumé garde aussi les sujets, ce qui est décidé, et la phrase à dire à « on en était où ? ».
- « reviens à ce que tu disais sur le poêle », « tu disais quoi sur… », « qu'est-ce qu'on a décidé ? » : le passage est
  retrouvé et glissé devant la demande (bloc), même s'il a quitté la fenêtre ou si Jarvis a été relancé.
Tout reste sur le PC : data/fil.json, une seule conversation, effacée quand on repart de zéro.
"""
from __future__ import annotations

import json
import re
import threading
import time

from . import config as _config
from .direct import fold

GARDES = 3                  # derniers échanges toujours laissés mot à mot
PLEIN = 36000               # caractères de conversation (≈ 12 000 jetons) au-delà desquels on allège, même si la fenêtre est
                            # plus grande : tout relire après une perte du cache prendrait de longues secondes
PART = 0.5                  # … ou la moitié de la place libre de la fenêtre
PAUSE = 150                 # secondes de silence après lesquelles la phrase de reprise est préparée
REPRISE_H = 12              # une conversation d'hier soir se reprend ; au-delà, elle est du ressort de la mémoire longue
MAX_ECHANGES = 60
_disque = threading.Lock()


class Fil:
    """Ce qui s'est dit dans la conversation en cours, et ce qu'il faut en retenir."""

    def __init__(self):
        self.vider()
        self.lu = False                     # la conversation d'avant (fichier) a-t-elle été relue ?

    def vider(self) -> None:
        self.echanges: list[dict] = []      # {"q", "r", "t", "leger"}
        self.ancien: dict | None = None     # celle d'avant l'arrêt de Jarvis, si elle date de moins de douze heures
        self.lu = True
        self.resume = ""                    # les vieux échanges, résumés par le modèle
        self.sujets: list[str] = []
        self.decisions: list[str] = []
        self.reprise = ""                   # à dire tel quel à « on en était où ? »
        self.vus = 0                        # nombre d'échanges couverts par ce résumé
        self.total = 0                      # échanges depuis le début (même ceux qu'on ne garde plus mot à mot)
        self.change = False

    def noter(self, question: str, reponse: str) -> None:
        q, r = " ".join(str(question or "").split()), str(reponse or "").strip()
        if len(q) < 2 or not r or q.startswith("[") or re.match(r"\(interrompu\)|Je n'ai pas (?:compris|réussi)|Je n'arrive pas à joindre", r):
            return
        try:                                # un code, un mot de passe : jamais écrit ici
            from .tools.souvenirs import secret
            if secret(q) or secret(r):
                return
        except Exception:
            pass
        from . import effort
        leger = effort.juger(q).niveau == effort.VIF        # « ouvre Chrome », « bonjour » : rien à reprendre plus tard
        self.echanges = (self.echanges + [{"q": q[:600], "r": r[:3000], "t": time.time(), "leger": leger}])[-MAX_ECHANGES:]
        self.total += 1
        self.change = True

    def notes(self, limite: int = 1300) -> str:
        """Le résumé tel qu'il précède la conversation : ce qui s'est dit, puis ce qui est décidé."""
        if not self.resume:
            return ""
        t = self.resume.rstrip(" .") + "."
        if self.decisions:
            t += " Décidé : " + " ; ".join(d.rstrip(" .") for d in self.decisions[-5:]) + "."
        return t if len(t) <= limite else t[:limite].rsplit(" ", 1)[0] + "…"

    def frais(self) -> bool:
        """La phrase de reprise vaut-elle encore (rien dit depuis) ?"""
        return bool(self.reprise) and self.vus >= self.total and self.total > 0

    def fond(self) -> list[dict]:
        """Les échanges qui comptent, sans les ordres ni les bonjours."""
        return [e for e in self.echanges if not e.get("leger")]

    def en_dict(self) -> dict:
        a = self.ancien or {}
        return {"t": time.time(), "echanges": (list(a.get("echanges") or [])[-20:] + self.echanges)[-MAX_ECHANGES:],
                "resume": self.resume or a.get("resume") or "", "sujets": self.sujets or list(a.get("sujets") or []),
                "decisions": self.decisions or list(a.get("decisions") or []), "reprise": self.reprise, "vus": self.vus, "total": self.total}


# --------------------------------------------------------------------------- sur le disque
def _fichier():
    return _config.DATA / "fil.json"


def sauver(f: Fil) -> None:
    precedent(f)                                    # relue avant d'être remplacée
    with _disque:
        try:
            _config.ecrire_json(_fichier(), f.en_dict())
            f.change = False
        except OSError as e:
            print(f"[fil] {type(e).__name__}: {e}")


def _jeune(d) -> bool:
    try:
        return isinstance(d, dict) and time.time() - float(d.get("t") or 0) < REPRISE_H * 3600 and bool(d.get("echanges"))
    except (TypeError, ValueError):
        return False


def precedent(f: Fil | None) -> dict | None:
    """La conversation d'avant l'arrêt de Jarvis, relue une seule fois."""
    if f is None:
        return None
    if not f.lu:
        f.lu = True
        try:
            d = json.loads(_fichier().read_text(encoding="utf-8"))
            f.ancien = d if _jeune(d) else None
        except (OSError, ValueError):
            f.ancien = None
    return f.ancien


def oublier(brain=None) -> None:
    """« Nouvelle conversation » : le fil est effacé, ici et sur le disque."""
    f = getattr(brain, "fil", None)
    if isinstance(f, Fil):
        f.vider()
    try:
        _fichier().unlink(missing_ok=True)
    except OSError:
        pass


def _local(core):
    b = getattr(core, "brain", None)
    return getattr(b, "local", None) or b


# --------------------------------------------------------------------------- « on en était où ? », « tu disais quoi sur… »
_POLI = r"(?:\W|(?:jarvis|dis moi|dis|bon|alors|ok|euh+|et|attends|au fait|tiens|allez|maintenant|du coup|sinon|s'il te plait)\b)*"
OU = re.compile(_POLI + r"(?:(?:on|nous) (?:en )?(?:etait|etions|est) (?:deja )?(?:rendus? )?ou|ou (?:est ce qu'on|on) en (?:etait|est)|ou en (?:etait|est) on|"
                r"(?:on parlait|on discutait|nous parlions) de quoi|de quoi (?:on parlait|parlait on|on discutait)|"
                r"(?:on reprend|reprenons|reprends)(?: (?:ou|la ou) on (?:s'est arretes?|en etait|s'etait arretes?)| notre (?:conversation|discussion))?|"
                r"(?:resume|rappelle)(?: moi)? (?:notre|la|cette) (?:conversation|discussion)|resume(?: moi)? (?:de )?ce qu'on (?:s'est|a) dit)"
                r"(?: (?:deja|tout a l'heure|hier(?: soir)?|ce matin|nous deux|toi et moi|avant))*\W*")
DECIDE = re.compile(_POLI + r"(?:qu'est ce qu'on|on|qu'a t on|c'est quoi ce qu'on) (?:a|avait|avons) (?:bien )?(?:decide|dit|conclu|retenu|choisi|convenu)(?: (?:quoi|deja|finalement|au final|pour ca|en fin de compte))*\W*")
_SUR = r"(?:sur|a propos de|a propos du|a propos des|au sujet de|au sujet du|concernant|pour|de|du|des|d')"
RETOUR = (
    re.compile(_POLI + rf"(?:(?:tu peux |on peut )?(?:reviens|revenir|revenons|on revient|retourne|retournons|repars) (?:a|sur|au|aux) )(?:ce que (?:tu|on) (?:disais|disait|as dit|a dit|racontais|expliquais|conseillais) ?{_SUR}? ?)?(?P<x>.{{3,90}}?)\W*"),
    re.compile(_POLI + rf"(?:tu (?:me )?(?:disais|as dit|avais dit|racontais|expliquais|conseillais|recommandais|parlais)|tu m'(?:as|avais) (?:dit|conseille|explique|parle|recommande)|on (?:disait|avait dit|a dit|parlait|avait decide|a decide)) (?:quoi |deja |tout a l'heure )*{_SUR} ?(?P<x>.{{3,90}}?)(?: deja| tout a l'heure)?\W*"),
    re.compile(_POLI + r"(?:c'etait|c'est) quoi (?:deja )?(?:ton|ta|tes|la|le|les|l') ?(?P<x>(?:conseil|idee|solution|premiere|deuxieme|troisieme|derniere|recommandation|option|astuce|marque|modele|chiffre|prix|etape|raison)s?\b.{0,80}?)(?: deja| dont tu (?:me )?parlais| que tu (?:me )?(?:disais|conseillais|as dite?))+\W*"),
    re.compile(_POLI + rf"{_SUR} ?(?P<x>.{{3,70}}?),? (?:tu (?:disais|avais dit|conseillais|m'as dit)|on (?:avait|a) (?:dit|decide)|on en etait) (?:quoi|ou)(?: deja)?\W*"))


PRECISION = re.compile(r"(?:\W|(?:jarvis|ben|bah|euh+|alors|bon|donc)\b)*(?:c'est|ce sont|c'etait|oui|non|il|elle|ils|elles|ca|depuis|environ|a peu pres|et|mais|aussi|plutot|pas|"
                       r"en|dans|sur|avec|sans|je (?:l'ai|les ai|crois|pense)|j'ai deja|on a deja|\d+)\b")


def _il_y_a(t: float) -> str:
    m = (time.time() - t) / 60
    if m < 2:
        return "à l'instant"
    if m < 90:
        return f"il y a {round(m)} minutes"
    return time.strftime("à %H h %M", time.localtime(t)) if time.strftime("%j", time.localtime(t)) == time.strftime("%j") else \
        time.strftime("hier à %H h %M", time.localtime(t))


def _cite(e: dict, r: int = 700) -> str:
    rep = " ".join(re.sub(r"[*#>`|]+", " ", str(e.get("r") or "")).split())
    rep = rep if len(rep) <= r else rep[:r].rsplit(" ", 1)[0] + "…"
    return f"{_il_y_a(float(e.get('t') or 0))}, il a dit « {e['q'][:220]} » et tu as répondu « {rep} »"


def _etat(d: dict) -> str:
    """Le fil en quelques lignes : résumé, sujets, décisions, dernier échange."""
    out = []
    if d.get("resume"):
        out.append(f"Résumé : {d['resume'][:900]}")
    if d.get("sujets"):
        out.append("Sujets, le dernier en fin de liste : " + " ; ".join(d["sujets"][-6:]))
    if d.get("decisions"):
        out.append("Décidé : " + " ; ".join(d["decisions"][-6:]))
    if d.get("echanges"):
        for e in d["echanges"][-2:]:
            out.append("Échange " + _cite(e, 450))
    return "\n".join(f"- {x}" for x in out)


def _chercher(x: str, echanges: list[dict]) -> list[dict]:
    """Les échanges qui parlent de x, le meilleur d'abord (deux au plus)."""
    from . import web_texte as wt
    docs = [{"texte": f"{e['q']} {e['r']}", "titre": e["q"], "rang": 0, "e": e, "i": i} for i, e in enumerate(echanges)]
    tries = [d for d in wt.classer(x, docs) if d["couvre"] >= 0.34]
    if not tries:
        return []
    bons = [d for d in tries if d["note"] >= tries[0]["note"] * 0.6][:2]
    return [d["e"] for d in sorted(bons, key=lambda d: d["i"])]


def bloc(phrase: str, core=None, brain=None) -> str:
    """Ce qu'il faut remettre sous les yeux du modèle quand JB revient en arrière, ou « »."""
    brut = " ".join(str(phrase or "").replace("’", "'").split())
    if not brut or len(brut) > 220 or brut.startswith("["):
        return ""
    f = fold(brut)
    f0 = getattr(brain if brain is not None else _local(core), "fil", None)
    if not isinstance(f0, Fil):
        return ""
    if OU.fullmatch(f) or DECIDE.fullmatch(f):
        ici = {"echanges": f0.fond(), "resume": f0.resume, "sujets": f0.sujets, "decisions": f0.decisions} if f0.fond() else None
        d = ici or precedent(f0)
        if d is None:
            return ""
        vieux = "" if ici else "Tu as été relancée depuis : ce qui suit est votre conversation d'avant.\n"
        fin = ("Dis en une ou deux phrases ce qui a été décidé ; si rien ne l'est, dis-le franchement et rappelle l'hésitation." if DECIDE.fullmatch(f) else
               "Dis en deux ou trois phrases où vous en étiez et ce qui restait à trancher.")
        return f"[Le fil de votre conversation, pour lui répondre de mémoire, sans réciter ces notes ni appeler d'outil :\n{vieux}{_etat(d)}\n{fin}]\n"
    for motif in RETOUR:
        m = motif.fullmatch(f)
        if not m:
            continue
        x = brut[m.start("x"):m.end("x")] if len(brut) == len(f) else m["x"]
        if re.fullmatch(r"(?:\W|ca|cela|moi|toi|l'instant|rien|tout|claude|local|le (?:bureau|menu|debut)|la (?:maison|page)|projet.*)+", fold(x)):
            return ""
        trouves = _chercher(x, f0.fond()) or _chercher(x, (precedent(f0) or {}).get("echanges") or [])
        if not trouves:
            return ""
        return ("[Il revient sur un échange de votre conversation :\n" + "\n".join("- " + _cite(e) for e in trouves)
                + "\nReprends-le là où il s'était arrêté, sans tout répéter.]\n")
    return ""


def sujet(brain, sauf: str = "", age: float = 0.0) -> str:
    """La dernière question de fond (pas « creuse » ni « oui ») : ce dont on parle quand il dit « cherche une solution ».
    age : seulement si le dernier échange date de moins de tant de secondes."""
    f0 = getattr(brain, "fil", None)
    if not isinstance(f0, Fil):
        return ""
    echanges = f0.fond() or list((precedent(f0) or {}).get("echanges") or [])
    if age and not (echanges and time.time() - float(echanges[-1].get("t") or 0) < age):
        return ""
    from . import effort
    pris: list[str] = []
    for e in reversed(echanges[-8:]):
        q = e["q"]
        if q == sauf or effort.juger(q).sans_sujet:
            continue
        pris.append(q)
        f = fold(q)
        precision = len(re.findall(r"[a-z]{4,}", f)) < 3 or (PRECISION.match(f) and "?" not in q and len(f.split()) <= 14
                                                             and effort.juger(q).niveau != effort.APPROFONDI)
        if not precision or len(pris) >= 3:         # « c'est une Saunier Duval » : une précision, on remonte encore
            break
    return " ".join(reversed(pris))[:300]


# --------------------------------------------------------------------------- alléger, au calme
def _debuts(messages: list[dict]) -> list[int]:
    """Où commence chaque échange (message de JB, hors contrôles et images)."""
    from .brain import CONTROLE, IMAGE
    return [i for i, m in enumerate(messages) if i and m.get("role") == "user" and not str(m.get("content") or "").startswith((CONTROLE, IMAGE))]


def _taille(brain) -> int:
    return sum(brain._poids(m) for m in brain._envoi()[1:])


def a_alleger(brain) -> bool:
    """La conversation envoyée au modèle prend-elle trop de place ?"""
    if len([i for i in _debuts(brain.messages) if i >= brain._depart]) <= GARDES + 1:
        return False
    place = brain._limite() - brain._fixe(brain._ordered(brain.picked) if brain.picked else [])
    return _taille(brain) > min(PLEIN, PART * max(2000, place))


def _a_preparer(core, f: Fil) -> bool:
    """Une pause après une vraie discussion : la phrase de reprise se prépare d'avance."""
    return len(f.fond()) >= 3 and f.vus < f.total and time.time() - float(getattr(core, "last", 0) or 0) > PAUSE


def lire(texte: str) -> dict:
    """Les lignes RESUME / SUJET / DECIDE / REPRISE rendues par le modèle, puces et gras tolérés."""
    out = {"resume": "", "sujets": [], "decisions": [], "reprise": ""}
    cle = ""
    for ln in str(texte or "").splitlines():
        ln = re.sub(r"^[\s>*#•-]+|\*\*", "", ln).strip()
        if not ln:
            continue
        m = re.match(r"(R[ÉEée]SUM[ÉEée]|SUJETS?|D[ÉEée]CID[ÉEée]E?S?|D[ÉEée]CISIONS?|REPRISE)\s*(?:\d+\s*)?:\s*(.*)$", ln, re.I)
        if m:
            tete, x = fold(m[1]), m[2].strip().strip("«»\" ")
            cle = "resume" if tete.startswith("resu") else "sujets" if tete.startswith("sujet") else "reprise" if tete.startswith("repr") else "decisions"
            if not x or fold(x).strip(" .") in ("rien", "aucun", "aucune", "aucune decision", "neant", "aucune ligne"):
                continue
            if isinstance(out[cle], list):
                out[cle].append(x[:220])
            else:
                out[cle] = (out[cle] + " " + x).strip()
        elif cle in ("resume", "reprise"):          # la suite du résumé, sur une autre ligne
            out[cle] = (out[cle] + " " + ln.strip("«» ")).strip()
    out["resume"], out["reprise"] = out["resume"][:1500], out["reprise"][:400]
    return out


def _poser(core, brain, messages: list[dict], delai: float = 90.0) -> str:
    """Une question au modèle en fond, dans la conversation elle-même (son début est déjà dans le cache). Coupée net dès
    qu'une demande arrive ; « » alors."""
    import http.client
    import socket
    from urllib.parse import urlsplit
    from . import gardes
    reglages = dict(brain._speed())
    if "think" in reglages:
        reglages["think"] = False
    reglages["options"] = {**(reglages.get("options") or {}), "temperature": 0.2, "num_predict": 700}
    corps = json.dumps({"model": brain.model, "stream": True, "messages": messages,
                        "tools": brain._ordered(brain.picked) if brain.picked else brain._pick(""), **reglages})
    u = urlsplit(brain.url)
    conn = http.client.HTTPConnection(u.hostname or "127.0.0.1", u.port or 80, timeout=5)
    conn.connect()
    sock = conn.sock
    sock.settimeout(delai)
    fini, coupe = threading.Event(), threading.Event()

    def veille() -> None:
        t0 = time.monotonic()
        while not fini.wait(0.05):
            if getattr(core, "channel", None) is None and time.monotonic() - t0 < delai:
                continue
            coupe.set()
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:                                    # Windows : seule la vraie fermeture réveille la lecture en cours
                socket.close(sock.detach())
            except OSError:
                pass
            return
    threading.Thread(target=veille, daemon=True, name="fil-veille").start()
    out: list[str] = []
    try:
        conn.request("POST", u.path or "/api/chat", body=corps.encode("utf-8"), headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        if r.status >= 400:
            raise RuntimeError(f"Ollama a répondu {r.status} : {r.read(200)!r}")
        for ln in r:
            if ln.strip():
                d = json.loads(ln)
                out.append((d.get("message") or {}).get("content") or "")
                if d.get("done"):
                    break
    except Exception as e:
        if not coupe.is_set():
            print(f"[fil] {type(e).__name__}: {e}")
        return ""
    finally:
        fini.set()
        conn.close()
    return "" if coupe.is_set() else gardes.sans_balises("".join(out)).strip()


def resumer(core, brain, poser=None) -> bool:
    """Résume la conversation, puis retire les vieux échanges s'ils prennent trop de place. Rend True si c'est fait."""
    from . import consignes, gardes, ressources
    from .brain import NOTES, stamp
    f = brain.fil
    avant, total = list(brain.messages), f.total
    texte = (poser or _poser)(core, brain, brain._envoi() + [{"role": "user", "content": stamp(consignes.RESUMER)}])
    d = lire(texte)
    if len(d["resume"]) < 30 or gardes.defaut(d["resume"]):
        return False
    lock = getattr(core, "lock", None)
    if lock is not None and not lock.acquire(blocking=False):
        return False                                # une demande est arrivée : on recommencera au prochain calme
    try:
        if len(brain.messages) != len(avant) or any(a is not b for a, b in zip(avant, brain.messages)):
            return False                            # la conversation a continué entre-temps
        f.resume, f.sujets, f.decisions, f.reprise = d["resume"], d["sujets"][-6:], d["decisions"][-8:], d["reprise"]
        f.vus, f.change = total, True
        lourde = a_alleger(brain)
        brain._departs[NOTES] = len(brain.messages)                 # tout ce qui précède est dans les notes
        if lourde:                                                  # les vieux échanges ne sont plus envoyés, à aucun modèle
            debuts = _debuts(brain.messages)
            for nom in {*brain._departs, brain.model, (brain.profile or {}).get("modele"), ressources.resident(brain.config)} - {NOTES, None, ""}:
                brain._departs[nom] = max(brain._depart_de(nom), debuts[-GARDES])
            print(f"[fil] conversation allégée : {len(debuts) - GARDES} échanges résumés")
    finally:
        if lock is not None:
            lock.release()
    return True


_essai = {"t": 0.0}


def tour(core, poser=None) -> None:
    """Un passage du fil de fond (toutes les cinq secondes, souvenirs.tour) : sauver, résumer, alléger, relire d'avance."""
    brain = _local(core)
    f = getattr(brain, "fil", None)
    if not isinstance(f, Fil) or not hasattr(brain, "messages"):
        return
    if f.change:
        sauver(f)
    if not f.echanges or time.time() - _essai["t"] < 20:
        return
    from .tools.souvenirs import libre
    trop = a_alleger(brain) and f.vus < f.total
    if not (trop or _a_preparer(core, f)) or not libre(core, 4.0 if trop else 20.0):
        return
    _essai["t"] = time.time()
    if resumer(core, brain, poser):
        sauver(f)
        if trop and hasattr(brain, "_prewarm") and poser is None and getattr(core, "channel", None) is None:
            brain._prewarm(brain.model)             # la conversation allégée est relue maintenant, pas à sa prochaine question
