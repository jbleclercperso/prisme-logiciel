"""Suivi des générations du Studio dans l'encadré de Jarvis : une ligne par travail (en file, en cours, fini),
barre de progression, pourcentage, temps restant ; au clic sur un travail fini, l'image ou la vidéo s'ouvre dans
l'encadré. « Le Studio et Jarvis ne font qu'un. »

Le Studio (http://127.0.0.1:8190) dit ses travaux : GET /studio-api/jobs → {"active": [...], "recent": [...]}.
Un fil de fond l'interroge toutes les 2,5 s tant qu'il y a du travail, toutes les 20 s sinon (30 s si le Studio est
éteint). L'encadré (artefacts.html) lit l'état mis en cache ici par GET /studio : aucun appel de plus au Studio.
Quand un travail arrive ou se termine, l'encadré se remontre ; un petit son marque la fin (témoin « fini »)."""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from urllib.parse import quote

ACTIFS = ("waiting", "queued", "running")
STATUTS = {"waiting": "En attente", "queued": "Dans la file", "running": "En cours", "done": "Terminé",
           "error": "Erreur", "cancelled": "Annulé"}
RAPIDE, LENT, ETEINT = 2.5, 20.0, 30.0       # secondes entre deux lectures : travail en cours / rien / Studio éteint

_etat = {"lignes": [], "seq": 0, "reveil": 0, "joignable": False, "lu": 0.0, "fil": None, "config": None, "vus": {}}
_lock = threading.Lock()


def _cfg() -> dict:
    return ((_etat["config"] or {}).get("studio_app") or {})


def base() -> str:
    return str(_cfg().get("url") or "http://127.0.0.1:8190").rstrip("/")


# --------------------------------------------------------------------------- calculs (purs, testés)
def pourcent(job: dict, now: float | None = None) -> float:
    """Avancement 0–100. Par segments quand le Studio donne value/max ; sinon temps écoulé / estimation, plafonné
    à 95 % tant que ce n'est pas fini."""
    st = job.get("status")
    if st == "done":
        return 100.0
    if st in ("waiting", "queued") and not (job.get("progress") or {}).get("value"):
        return 0.0
    now = time.time() if now is None else now
    p = job.get("progress") or {}
    nseg = max(1, int(job.get("nseg") or 1))
    done = int(job.get("segDone") or 0)
    mx, val = float(p.get("max") or 0), float(p.get("value") or 0)
    if mx > 0 and (val > 0 or done > 0):
        return max(0.0, min(100.0, (done + min(val, mx) / mx) / nseg * 100))
    est, started = float(job.get("estimate") or 0), job.get("started")
    if st == "running" and est > 0 and started:
        return max(0.0, min(95.0, (now - float(started)) / est * 100))
    return max(0.0, min(100.0, done / nseg * 100))


def restant(job: dict, pct: float, now: float | None = None) -> float | None:
    """Secondes restantes, ou None si on ne sait pas. En cours : d'après le rythme réel (au-delà de 5 %), sinon
    d'après l'estimation du Studio. En file : l'estimation entière."""
    st = job.get("status")
    if st not in ACTIFS:
        return None
    now = time.time() if now is None else now
    est, started = float(job.get("estimate") or 0), job.get("started")
    if st == "running" and started:
        ecoule = max(0.0, now - float(started))
        if pct >= 5:
            return max(0.0, ecoule * (100 - pct) / pct)
        if est > 0:
            return max(0.0, est - ecoule)
        return None
    return est or None


def duree(s: float | None) -> str:
    if s is None:
        return ""
    s = int(round(s))
    if s < 60:
        return f"{max(1, s)} s"
    if s < 3600:
        return f"{s // 60} min" + (f" {s % 60:02d}" if s < 600 else "")
    return f"{s // 3600} h {(s % 3600) // 60:02d}"


def lignes(data: dict, now: float | None = None, garder_min: float = 10.0) -> list[dict]:
    """Ce que l'encadré affiche : les travaux actifs (dans l'ordre du Studio), puis les finis depuis moins de
    `garder_min` minutes (le plus récent d'abord, 5 au plus)."""
    now = time.time() if now is None else now
    out = []
    recents = [j for j in (data.get("recent") or [])
               if j.get("finished") and now - float(j["finished"]) <= garder_min * 60]
    recents.sort(key=lambda j: -float(j.get("finished") or 0))
    for j in list(data.get("active") or []) + recents[:5]:
        st = str(j.get("status") or "")
        pct = pourcent(j, now)
        reste = restant(j, pct, now)
        res = j.get("result") or {}
        f, th = str(res.get("file") or ""), str(res.get("thumb") or "")
        phase = str((j.get("progress") or {}).get("phase") or "")
        nseg = int(j.get("nseg") or 1)
        if st == "running" and nseg > 1:
            phase = f"{phase} · partie {min(nseg, int(j.get('segDone') or 0) + 1)}/{nseg}".strip(" ·")
        out.append({
            "id": str(j.get("id") or ""), "label": str(j.get("label") or j.get("prompt") or "Génération")[:90],
            "out": str(res.get("kind") or j.get("out") or "image"), "statut": st,
            "statut_txt": STATUTS.get(st, st), "pct": round(pct, 1), "actif": st in ACTIFS,
            "reste_txt": f"≈ {duree(reste)}" if reste else "", "phase": phase[:80],
            "erreur": str(j.get("error") or "")[:160],
            "media": f"{base()}/out/{quote(f)}" if f else "", "vignette": f"{base()}/thumb/{quote(th)}" if th else "",
            "fichier": f, "fini_a": time.strftime("%H:%M", time.localtime(float(j["finished"]))) if j.get("finished") else "",
        })
    return out


# --------------------------------------------------------------------------- lecture du Studio
def lire(timeout: float = 3.0) -> dict | None:
    try:
        with urllib.request.urlopen(base() + "/studio-api/jobs", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def etat() -> dict:
    """Pour l'encadré : {"seq", "joignable", "lignes", "studio"}."""
    with _lock:
        return {"seq": _etat["seq"], "joignable": _etat["joignable"], "lignes": list(_etat["lignes"]),
                "studio": base() + "/", "reveil": _etat["reveil"]}


def maj(data: dict | None, now: float | None = None) -> dict:
    """Range une lecture du Studio ; renvoie {"nouveaux": [...], "finis": [...]} (identifiants)."""
    now = time.time() if now is None else now
    garder = float(_cfg().get("fini_minutes", 10) or 10)
    ls = lignes(data, now, garder) if data else []
    vus, nouveaux, finis = _etat["vus"], [], []
    for li in ls:
        avant = vus.get(li["id"])
        if li["actif"] and avant is None:
            nouveaux.append(li["id"])
        if li["statut"] == "done" and avant in ACTIFS:
            finis.append(li["id"])
        vus[li["id"]] = li["statut"]
    for job in (data or {}).get("recent") or []:          # fini entre deux lectures, déjà sorti de « active »
        i = str(job.get("id") or "")
        if vus.get(i) in ACTIFS and job.get("status") == "done" and i not in finis:
            finis.append(i)
            vus[i] = "done"
    with _lock:
        if ls != _etat["lignes"] or (data is not None) != _etat["joignable"]:
            _etat["seq"] += 1
        _etat["lignes"], _etat["joignable"], _etat["lu"] = ls, data is not None, now
    return {"nouveaux": nouveaux, "finis": finis}


def _boucle() -> None:
    from . import artefacts, temoin
    premier = True
    while True:
        data = lire()
        ev = maj(data)
        actif = any(li["actif"] for li in _etat["lignes"])
        if premier:                       # au lancement de Jarvis : rien ne saute à l'écran pour l'existant
            ev = {"nouveaux": [], "finis": []}
            premier = False
            if actif:
                artefacts.ouvrir_cadre()
        if ev["nouveaux"] or ev["finis"]:
            artefacts.ouvrir_cadre()      # l'encadré (s'il n'est pas lancé) ; la page se remontre d'elle-même
        if ev["finis"]:
            try:
                temoin.jouer("fini", _etat["config"])
            except Exception as e:
                print(f"[studio] son de fin : {type(e).__name__}: {e}")
        time.sleep(ETEINT if data is None else RAPIDE if actif else LENT)


def demarrer(config: dict) -> bool:
    """Lance le suivi (une fois). Rien en mode essai, ni si studio_app.suivi est faux."""
    _etat["config"] = config
    if not _cfg().get("suivi", True) or os.environ.get("JARVIS_SANS_FENETRE"):
        return False
    if _etat["fil"] is not None:
        return True
    from . import artefacts
    artefacts.studio = etat
    artefacts.actions["studio_ouvrir"] = ouvrir
    artefacts.actions["studio_annuler"] = lambda d: commander(str((d or {}).get("id") or ""), "cancel")
    artefacts.actions["studio_relancer"] = lambda d: commander(str((d or {}).get("id") or ""), "retry")
    _etat["fil"] = threading.Thread(target=_boucle, daemon=True, name="studio-suivi")
    _etat["fil"].start()
    return True


def ouvrir(donnees: dict) -> str:
    """Clic de JB dans l'encadré : « studio » (la page du Studio) ou « media » (le fichier, dans le navigateur).
    L'adresse est refaite ici à partir du nom de fichier : l'encadré ne peut pas ouvrir n'importe quoi."""
    import webbrowser
    quoi = str((donnees or {}).get("quoi") or "studio")
    if quoi == "media":
        f = str(donnees.get("fichier") or "")
        if not f or ".." in f or f.startswith(("/", "\\")) or ":" in f:
            return "ERREUR : fichier inconnu"
        webbrowser.open(f"{base()}/out/{quote(f)}")
        return "ouvert"
    webbrowser.open(base() + "/")
    return "ouvert"


def montrer() -> bool:
    """« Où en sont mes générations ? » : l'état relu tout de suite et l'encadré remis devant (même fermé)."""
    if _etat["fil"] is None:
        return False
    from . import artefacts
    maj(lire())
    with _lock:
        _etat["reveil"] += 1
    artefacts.ouvrir_cadre()
    return True


def commander(jid: str, quoi: str) -> str:
    """Bouton de l'encadré : annuler un travail (cancel) ou relancer un travail en erreur (retry), par l'API du
    Studio (POST /studio-api/jobs/<id>/cancel|retry). Seul un identifiant connu du bandeau est accepté."""
    if quoi not in ("cancel", "retry") or not any(li["id"] == jid for li in _etat["lignes"]):
        return "ERREUR : travail inconnu"
    req = urllib.request.Request(f"{base()}/studio-api/jobs/{quote(jid)}/{quoi}", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            r.read()
    except Exception as e:
        return f"ERREUR : {type(e).__name__}: {e}"[:200]
    maj(lire())
    return "annulé" if quoi == "cancel" else "relancé"
