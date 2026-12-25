"""Le Studio (application de création d'images et de vidéos, http://127.0.0.1:8190, dossier ComfyStudio).

Ce n'est pas l'ancien « Studio de ComfyUI » de `studio.py` (page /studio de ComfyUI, piloté nœud par nœud) :
celui-ci est un serveur à part, toujours allumé, qui tient sa file de travaux, lance ComfyUI au besoin, enchaîne
les longues vidéos et range les LoRA sous des noms lisibles. Jarvis ne fait que lui parler (docs/API.md du Studio) :
- l'ouvrir à l'écran, prérempli (texte, LoRA, image ou vidéo) ;
- montrer les LoRA en cartes au premier plan (jarvis/cartes.py) : choix au clic, au numéro ou par un mot ;
- lui confier une création et dire quand elle est prête ;
- démarrer ComfyUI, dire où en sont les créations.
Les LoRA ne sont jamais nommés par leur fichier (« DR34ML4Y_LT3X_V3 ») : titre, image et description seulement.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from .. import studio_guard
from .registry import runtime, tool

DOSSIER = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "ComfyStudio"
A = "/studio-api"


def _cfg() -> dict:
    return (runtime.config or {}).get("studio_app") or {}


def base() -> str:
    return str(_cfg().get("url") or "http://127.0.0.1:8190").rstrip("/")


def _dossier() -> Path:
    return Path(_cfg().get("dossier") or DOSSIER)


def _req(method: str, path: str, body: dict | None = None, timeout: float = 10.0) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(base() + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error")
        except Exception:
            msg = None
        raise RuntimeError(msg or f"le Studio répond {e.code}") from None


def joignable(timeout: float = 3.0) -> dict | None:
    """L'état du Studio (`/status`), ou None s'il ne répond pas."""
    try:
        return _req("GET", A + "/status", timeout=timeout)
    except Exception:
        return None


def assurer(attente: float = 25.0) -> dict | None:
    """Le Studio répond, quitte à lancer son serveur (sans fenêtre, détaché de Jarvis)."""
    st = joignable()
    if st is not None:
        return st
    d = _dossier()
    exe, script = d / "venv" / "Scripts" / "pythonw.exe", d / "server.py"
    if not script.is_file():
        return None
    flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0     # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen([str(exe if exe.is_file() else "pythonw"), str(script)], cwd=str(d), creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True)
    except OSError as e:
        print(f"[studio_app] lancement impossible : {e}")
        return None
    fin = time.monotonic() + attente
    while time.monotonic() < fin:
        time.sleep(1.0)
        st = joignable(2.0)
        if st is not None:
            return st
    return None


def url_page(prompt: str = "", lora: str = "", want: str = "", tab: str = "") -> str:
    q = {k: v for k, v in (("want", want), ("lora", lora), ("prompt", prompt), ("tab", tab)) if v}
    return base() + "/" + ("?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote) if q else "")


def _montrer(url: str) -> None:
    if os.environ.get("JARVIS_SANS_FENETRE"):
        return
    if os.name == "nt":
        os.startfile(url)  # type: ignore[attr-defined]
    else:
        webbrowser.open(url)


def _dans_la_fenetre(page: str) -> bool:
    """Le Studio entier dans la fenêtre d'aperçu de Jarvis. False : pas de fenêtre ici, ou un Studio qui n'est pas sur ce PC."""
    if urllib.parse.urlsplit(page).hostname not in ("127.0.0.1", "localhost"):
        return False
    from .. import artefacts, studio_panneau
    studio_panneau.inscrire()
    try:                                            # « demande » : la page n'est rechargée que pour une demande précise
        artefacts.montrer("studio_complet", "Studio", {"url": page, "demande": page if "?" in page else ""}, ident="studio-complet")
        artefacts.commande("montrer", ident="studio-complet")       # déjà ouvert plus tôt : ramené devant
        return True
    except Exception as e:
        print(f"[studio_app] fenêtre : {type(e).__name__}: {e}")
        return False


def ouvrir(prompt: str = "", lora: str = "", want: str = "", tab: str = "") -> str:
    refuse = studio_guard.refus(prompt, lora, reel=False)
    if refuse:
        return "ERREUR : " + refuse
    if assurer() is None:
        return "ERREUR : le Studio ne répond pas et je n'ai pas pu le lancer."
    page = url_page(prompt, lora, want, tab)
    if str(_cfg().get("page") or "fenetre") == "navigateur" or not _dans_la_fenetre(page):
        _montrer(page)
    quoi = {"video": " pour une vidéo", "image": " pour une image"}.get(want, "")
    return f"J'ouvre le Studio{quoi}." + (" Le LoRA est déjà choisi." if lora else "")


# --------------------------------------------------------------------------- cartes de LoRA
def _cartes_catalogue(want: str, q: str) -> list[dict]:
    """Repli pour un Studio plus ancien sans /choices : mêmes cartes, construites depuis /catalog."""
    cat = _req("GET", A + "/catalog", timeout=15)
    fams = cat.get("families") or {}
    out = []
    for l in cat.get("loras") or []:
        f = fams.get(l.get("family"), {})
        if want and f.get("out") != want:
            continue
        trig = l.get("triggers") or []
        say = [str(l.get("name", "")).split(" · ")[0], *(l.get("effects") or []),
               *[t.get("label") for t in trig if t.get("label")], f.get("name", "")]
        hay = " ".join([str(l.get("name", "")), str(l.get("what") or ""), *map(str, say)]).lower()
        if q and q.lower() not in hay:
            continue
        out.append({"id": l.get("id"), "title": l.get("name") or "LoRA", "subtitle": l.get("what") or l.get("desc") or "",
                    "image": l.get("preview"), "video": l.get("previewVideo"), "family": f.get("name", l.get("family")),
                    "out": f.get("out"), "say": [s for s in dict.fromkeys(say) if s]})
    for i, c in enumerate(out, 1):
        c["n"] = i
    return out


def cartes_lora(want: str = "", q: str = "") -> list[dict]:
    params = {"kind": "lora", **({"want": want} if want else {}), **({"q": q} if q else {})}
    try:
        return list(_req("GET", A + "/choices?" + urllib.parse.urlencode(params), timeout=15).get("cards") or [])
    except RuntimeError as e:
        if "404" not in str(e) and "Not Found" not in str(e):
            raise
    return _cartes_catalogue(want, q)


def choisir_lora(want: str = "", q: str = "") -> dict | None:
    from .. import cartes
    items = cartes_lora(want, q)
    if not items and q:                                     # le filtre ne trouve rien : toute la bibliothèque
        items = cartes_lora(want)
    if not items:
        return None
    quoi = {"video": " pour la vidéo", "image": " pour l'image"}.get(want, "")
    return cartes.choisir(f"Quel LoRA{quoi} ?", items, question=f"Quel LoRA{quoi} ? Dis le numéro de la carte.",
                          flou=bool(_cfg().get("flou", False)))


# --------------------------------------------------------------------------- créations
def studio_panneau_personne(texte: str) -> bool:
    """La phrase nomme-t-elle une vraie personne (« ma femme », ou quelqu'un de « Mes personnes » du Studio) ?"""
    from .. import studio_panneau
    return bool(studio_panneau.PERSONNE.search(studio_panneau.fold(texte)) or studio_panneau._personne_nommee(texte))


def creer(prompt: str, lora: str = "", want: str = "", duree: float = 0, suivre: bool = True) -> str:
    if not str(prompt or "").strip():
        return "ERREUR : il me faut une description de ce qu'il faut créer."
    refuse = studio_guard.refus(prompt, lora, reel=studio_panneau_personne(prompt))
    if refuse:
        return "ERREUR : " + refuse
    if assurer() is None:
        return "ERREUR : le Studio ne répond pas et je n'ai pas pu le lancer."
    body = {"prompt": prompt, "source": "jarvis"}
    if lora:
        body["lora"] = lora
    if want in ("video", "image"):
        body["want"] = want
    if duree:
        body["duration"] = float(duree)
    jobs = _req("POST", A + "/jobs", body, timeout=20).get("jobs") or []
    if not jobs:
        return "ERREUR : le Studio n'a pas pris la demande."
    est = sum(int(j.get("estimate") or 0) for j in jobs)
    if suivre:
        threading.Thread(target=_suivre, args=([j["id"] for j in jobs if j.get("id")], est), daemon=True).start()
    nseg = jobs[0].get("nseg") or 1
    quoi = "La vidéo" if (jobs[0].get("out") or want) == "video" else "La création"
    morceaux = f" en {nseg} morceaux" if nseg > 1 else ""
    return f"C'est parti dans le Studio. {quoi} est prévue{morceaux}, environ {_duree(est)}. Je te dis quand c'est prêt."


def _duree(s: float) -> str:
    s = int(s or 0)
    if s < 90:
        return "une minute"
    if s < 3600:
        return f"{round(s / 60)} minutes"
    h, m = divmod(round(s / 60), 60)
    return f"{h} h {m:02d}" if m else f"{h} heure" + ("s" if h > 1 else "")


def _suivre(ids: list[str], estimation: int) -> None:
    """Prévient quand les travaux confiés par Jarvis sont finis (ou en erreur)."""
    fin = time.monotonic() + max(1800, estimation * 3) + 600
    restants = set(ids)
    while restants and time.monotonic() < fin:
        time.sleep(20)
        try:
            d = _req("GET", A + "/jobs", timeout=10)
        except Exception:
            continue
        for j in (d.get("active") or []) + (d.get("recent") or []):
            if j.get("id") not in restants or j.get("status") not in ("done", "error", "cancelled"):
                continue
            restants.discard(j["id"])
            if j["status"] == "cancelled":                  # annulé dans le Studio : rien à annoncer
                continue
            quoi = "ta vidéo" if j.get("out") == "video" else "ta création"
            if j["status"] == "done":
                f = (j.get("result") or {}).get("file")
                lien = f" {base()}/out/{urllib.parse.quote(f)}" if f else ""
                runtime.notify(f"Studio : {quoi} est prête.{lien}")
            else:
                runtime.notify(f"Studio : {quoi} a échoué ({str(j.get('error') or 'erreur inconnue')[:120]}).")


def suivi() -> str:
    try:                                    # le bandeau des générations remis devant, dans l'encadré
        from .. import studio_suivi
        studio_suivi.montrer()
    except Exception:
        pass
    st = joignable()
    if st is None:
        return "Le Studio ne répond pas."
    d = _req("GET", A + "/jobs", timeout=10)
    act = d.get("active") or []
    parts = []
    for j in act[:3]:
        quoi = "une vidéo" if j.get("out") == "video" else "une image"
        p = j.get("progress") or {}
        if j.get("status") == "running":
            seg = f", morceau {j.get('segDone', 0) + 1} sur {j['nseg']}" if (j.get("nseg") or 1) > 1 else ""
            pct = f", {round(100 * p['value'] / p['max'])} %" if p.get("max") else ""
            parts.append(f"{quoi} en cours{seg}{pct}")
        else:
            parts.append(f"{quoi} en attente")
    rec = [j for j in (d.get("recent") or []) if j.get("status") in ("done", "error")]
    if not act:
        txt = "Rien en cours dans le Studio."
        if rec:
            last = rec[0]
            txt += " Dernière création : " + ("prête." if last["status"] == "done" else "en erreur.")
        return txt
    txt = f"{len(act)} création{'s' if len(act) > 1 else ''} dans le Studio : " + " ; ".join(parts) + "."
    if st.get("comfy") == "down":
        txt += " ComfyUI est fermé : elles attendent qu'il s'ouvre."
    return txt


def demarrer_comfy() -> str:
    st = assurer()
    if st is None:
        return "ERREUR : le Studio ne répond pas et je n'ai pas pu le lancer."
    if st.get("comfy") == "up":
        return "ComfyUI est déjà ouvert."
    if st.get("comfy") == "starting":
        return "ComfyUI est en train de démarrer."
    try:
        _req("POST", A + "/comfy/start", {}, timeout=15)
    except RuntimeError as e:
        return f"ERREUR : {e}"
    return "Je démarre ComfyUI, il faut une trentaine de secondes."


# --------------------------------------------------------------------------- photo déposée sur Jarvis
# Un seul studio : la retouche demandée à Jarvis (photo glissée + « mets-lui des lunettes ») passe par le Studio,
# donc elle arrive dans sa galerie et son historique, et Jarvis l'ouvre à l'écran dès qu'elle est prête, comme avant.
def _upload(path: str) -> str:
    import requests
    with open(path, "rb") as fh:
        r = requests.post(base() + A + "/upload", files={"file": (Path(path).name, fh)}, timeout=120)
    d = r.json()
    if r.status_code >= 400 or not d.get("id"):
        raise RuntimeError(d.get("error") or f"envoi refusé ({r.status_code})")
    return d["id"]


def _job(jid: str) -> dict | None:
    d = _req("GET", A + "/jobs", timeout=10)
    return next((j for j in (d.get("active") or []) + (d.get("recent") or []) if j.get("id") == jid), None)


def _attendre(jid: str, delai: float) -> dict | None:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        try:
            j = _job(jid)
        except Exception:
            j = None
        if j and j.get("status") in ("done", "error", "cancelled"):
            return j
        time.sleep(2.0)
    return None


def _rapatrier(j: dict, ouvrir_: bool) -> list[Path]:
    """Copie le résultat dans le dossier des créations de Jarvis (Images\\Jarvis) et l'ouvre à l'écran."""
    from . import creation
    f = (j.get("result") or {}).get("file")
    if not f:
        return []
    dest = creation.output_dir() / ("studio-" + Path(f).name)
    with urllib.request.urlopen(base() + "/out/" + urllib.parse.quote(f), timeout=120) as resp:
        dest.write_bytes(resp.read())
    if ouvrir_ and not os.environ.get("JARVIS_SANS_FENETRE"):
        try:
            os.startfile(str(dest))  # type: ignore[attr-defined]       # visionneuse de Windows, comme avant
        except (AttributeError, OSError):
            pass
    return [dest]


def retoucher(texte: str, fichiers: list[str], sortie: str = "", lora: str = "", ouvrir_: bool = True) -> str | None:
    """Photo(s) ou vidéo déposée(s) + consigne → création dans le Studio. None : Studio injoignable (Jarvis garde
    alors son ancien chemin, le Studio de ComfyUI). Même réponse que creation._finish (« Créé en 23 s : … »)."""
    from . import studio
    files = [studio.resolve(f) for f in fichiers if str(f or "").strip()]
    absent = [f for f in files if not Path(f).is_file()]
    if absent:
        return f"ERREUR : fichier introuvable : {absent[0]}"
    said = studio._fold(texte) + " " + str(texte)
    refuse = studio_guard.refus(said, lora, *(Path(f).name for f in files), reel=bool(files))
    if refuse:
        return "ERREUR : " + refuse
    st = assurer(15.0)
    if st is None:
        return None
    if st.get("comfy") == "down":                           # le Studio attendrait : ComfyUI démarré tout de suite
        try:
            _req("POST", A + "/comfy/start", {}, timeout=15)
        except Exception:
            pass
    from .. import ressources
    brain = getattr(runtime.core, "brain", None)
    partage = False
    try:
        partage = bool(ressources.settings(runtime.config)["partage"])
        if partage:                                         # la carte graphique entière pour la génération
            ressources.avant_generation(runtime.config, brain)
    except Exception as e:
        print(f"[studio_app] carte graphique : {e}")
    started = time.time()

    def rendre() -> None:
        if partage:
            try:
                ressources.apres_generation(runtime.config)
                if runtime.core is not None and hasattr(runtime.core, "warm"):
                    runtime.core.warm()
            except Exception:
                pass
    try:
        ids = [_upload(f) for f in files]
        body = {"prompt": texte.strip(), "images": ids, "source": "jarvis"}
        if sortie in ("image", "video"):
            body["want"] = sortie
        if lora:
            body["lora"] = lora
        jobs = _req("POST", A + "/jobs", body, timeout=30).get("jobs") or []
    except Exception as e:
        rendre()
        return f"ERREUR : Studio — {e}"
    if not jobs:
        rendre()
        return "ERREUR : le Studio n'a pas pris la demande."
    j0 = jobs[0]
    delai = float(((runtime.config or {}).get("creation") or {}).get("delai_max") or 1800)

    def fini(j: dict | None) -> str:
        rendre()
        if j is None:
            return ("ERREUR : c'est encore en cours dans le Studio ; le résultat sera dans sa galerie.")
        if j["status"] != "done":
            return f"ERREUR : {j.get('error') or 'création annulée dans le Studio'}"
        out = _rapatrier(j, ouvrir_)
        if not out:
            return "ERREUR : le Studio a fini sans fichier."
        return (f"Créé en {time.time() - started:.0f} s : " + ", ".join(str(p) for p in out)
                + (". Ouvert à l'écran." if ouvrir_ else "."))
    if (j0.get("out") or sortie) == "video" and runtime.core is not None and not runtime.attendre:
        def fond() -> None:                                 # plusieurs minutes : en fond, prévenu à la fin
            out = fini(_attendre(j0["id"], max(delai, int(j0.get("estimate") or 0) * 3)))
            runtime.notify(("Vidéo prête : " + out.split(" : ", 1)[-1]) if not out.startswith("ERREUR") else
                           "La vidéo a échoué : " + out[len("ERREUR : "):])
        threading.Thread(target=fond, daemon=True, name="studio-app-" + j0["id"]).start()
        return (f"Lancé dans le Studio ({j0.get('label') or 'vidéo'}), environ {_duree(j0.get('estimate'))}. "
                "Je préviens quand elle est prête. Tu peux me parler pendant ce temps.")
    return fini(_attendre(j0["id"], delai))


def preparer(texte: str, want: str = "", duree: float = 0, fichiers: list[str] | None = None) -> str:
    """Le panneau « Nouvelle création » (jarvis/studio_panneau.py), prérempli d'après la phrase."""
    from .. import studio_panneau
    if assurer() is None:
        return "ERREUR : le Studio ne répond pas et je n'ai pas pu le lancer."
    info = studio_panneau.analyser(texte, fichiers) or {"want": want or "video", "mode": "auto",
                                                         "prompt": studio_panneau.nettoyer(texte, [])}
    if want in ("image", "video") and info.get("mode") == "auto" and not studio_panneau.CREER.search(studio_panneau.fold(texte)):
        info["want"] = want
    if duree and not info.get("duree"):
        info["duree"] = int(duree)
    return studio_panneau.ouvrir(texte, fichiers, info)


def _dit(carte: dict) -> str:
    """Ce qui est dit d'une carte : son numéro et la partie lisible du titre (« DR34ML4Y v3 · positions (LTX) »
    → « la carte 3, positions (LTX) ») ; le titre entier reste affiché sur la carte."""
    t = str(carte.get("title") or "")
    lisible = t.split(" · ", 1)[1] if " · " in t else t
    return f"la carte {carte.get('n')}, {lisible}"


# --------------------------------------------------------------------------- outil
@tool("studio_app",
      "Le STUDIO de création (application à part, http://127.0.0.1:8190) : l'ouvrir à l'écran (prérempli), montrer "
      "les LoRA en cartes à choisir au premier plan, y lancer une image ou une vidéo, dire où en sont les "
      "créations, démarrer ComfyUI. À utiliser quand il parle du Studio, demande quel LoRA prendre, ou demande "
      "d'ouvrir le Studio. « L'éditeur », « l'éditeur vidéo », « le studio vidéo », « l'outil de montage », « le "
      "panneau de création » : c'est CE studio (action preparer, prompt vide), jamais ouvrir_application. "
      "Ne cite jamais un nom de fichier de LoRA : les cartes s'en chargent. "
      "Pour TOUTE demande de création d'image ou de vidéo (« fais-moi une vidéo de… », « anime cette photo », "
      "« mets le visage de Tom sur cette vidéo ») : action preparer avec prompt = la phrase entière de "
      "l'utilisateur ; Jarvis ouvre un panneau prérempli (photo/vidéo à glisser, durée, qualité, format) que "
      "l'utilisateur valide. valider : lancer le panneau ouvert ; accord : lancer la vidéo qui attend son accord.",
      {"action": {"type": "string", "enum": ["preparer", "valider", "accord", "lora", "ouvrir", "choisir_lora", "creer", "suivi", "demarrer_comfy"]},
       "prompt": {"type": "string", "description": "Ce qu'il faut créer (optionnel pour ouvrir)."},
       "want": {"type": "string", "enum": ["video", "image", ""], "description": "Vidéo ou image."},
       "lora": {"type": "string", "description": "Identifiant de LoRA venu d'une carte, ou quelques mots."},
       "recherche": {"type": "string", "description": "Pour choisir_lora : mots pour filtrer les cartes."},
       "duree": {"type": "number", "description": "Durée de la vidéo en secondes."},
       "ensuite": {"type": "string", "enum": ["ouvrir", "creer"],
                   "description": "Après le choix du LoRA : ouvrir le Studio prérempli (défaut) ou lancer la création."}},
      ["action"])
def studio_app(action: str, prompt: str = "", want: str = "", lora: str = "", recherche: str = "", duree: float = 0,
               ensuite: str = "ouvrir") -> str:
    try:
        if action == "preparer":
            return preparer(prompt, want, duree)
        if action == "valider":
            from .. import studio_panneau
            return studio_panneau.valider_vocal()
        if action == "accord":
            from .. import studio_panneau
            return studio_panneau.accord_vocal()
        if action == "lora":                            # prompt : "sans_lora" ou "lora_<n>"
            from .. import studio_panneau
            return studio_panneau.lora_vocal(prompt if prompt.startswith(("sans_lora", "lora_")) else "lora_1")
        if action == "ouvrir":
            return ouvrir(prompt, lora, want)
        if action == "suivi":
            return suivi()
        if action == "demarrer_comfy":
            return demarrer_comfy()
        if action == "creer" and lora:
            return creer(prompt, lora, want, duree)
        if action in ("choisir_lora", "creer"):
            if assurer() is None:
                return "ERREUR : le Studio ne répond pas et je n'ai pas pu le lancer."
            carte = choisir_lora(want, recherche)
            if carte is None:
                return "Pas de LoRA choisi." if cartes_lora(want) else "Le Studio n'a aucun LoRA pour ça."
            if (action == "creer" or ensuite == "creer") and prompt.strip():
                return f"LoRA choisi : {_dit(carte)}. " + creer(prompt, carte["id"], want, duree)
            ouvrir(prompt, carte["id"], want)
            return f"LoRA choisi : {_dit(carte)}. J'ouvre le Studio avec."
        return f"ERREUR : action inconnue « {action} »."
    except Exception as e:
        return f"ERREUR : Studio — {e}"


try:                                    # actions de l'encadré du panneau « Nouvelle création »
    from .. import studio_panneau as _panneau
    _panneau.inscrire()
except Exception as _e:                 # jamais de quoi empêcher Jarvis de démarrer
    print(f"[studio_app] panneau : {type(_e).__name__}: {_e}")
