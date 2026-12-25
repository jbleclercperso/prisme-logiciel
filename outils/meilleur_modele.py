"""« Installe le meilleur modèle » (0.45) : le plus intelligent qui tourne vraiment bien sur CE PC.

1. Vérifie Ollama, la carte graphique et la place sur le disque. ComfyUI passe avant : s'il génère, on télécharge, et la
   mesure attend qu'il ait fini.
2. Prend, pour chaque candidat (outils/modeles-candidats.yaml), la plus grosse version qui tient sur la carte à côté de
   Windows et de la reconnaissance vocale, et télécharge ce qui manque (reprise après une coupure).
3. Un modèle pris sur Hugging Face arrive avec un gabarit appauvri : ni outils, ni brouillon, arrêt sur <think>. Une copie
   locale (jarvis/…) reçoit les bons réglages ; les poids ne sont ni retéléchargés ni dupliqués.
4. Cherche le réglage qui le laisse ENTIER sur la carte, vérifie qu'il appelle un outil, puis mesure tout le monde, ton
   modèle actuel compris, avec les mêmes questions (outils/essai_modeles.py).
5. Garde le gagnant, qui sert dès que ComfyUI est fermé (jarvis/grand.py). Rien n'est jamais supprimé sans un oui.

  Installer-gros-modele.bat                               tout, avec la progression à l'écran
  python outils/meilleur_modele.py --verifier             dit ce qu'il ferait, sans rien télécharger
  options : --sans-telechargement (compare ce qui est déjà là)  --sans-filtre  --tous (candidats facultatifs aussi)  --minutes 25

État : data/meilleur-modele-etat.json ; résultat : data/meilleur-modele.json ; journal : data/meilleur-modele.txt.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import copy
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT / "outils"), str(ROOT / "tests"), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis import config as _config  # noqa: E402
from jarvis import grand, local, ressources  # noqa: E402
import essai_modeles as E  # noqa: E402

RESERVE_GO = 15             # à laisser libre sur le disque
# Mo pris sur la carte en service par Windows, l'écran et Whisper (estimation). Au-delà du maximum, c'est un programme de
# passage (jeu, navigateur) : la vérification après chargement tranchera.
OCCUPE_MIN, OCCUPE_MAX = 2600, 3300
MARGE_CARTE = 1024          # llama.cpp garde cette place vide (LLAMA_ARG_FIT_TARGET pour la changer)
MARGE_CALCUL = 300          # un 27 milliards prend 700 Mo pour calculer (RTX 5080, mesure d'un tiers) ; besoin_mo en compte 400
ESSAIS = 4                  # téléchargement coupé : reprises avant d'abandonner
ATTENTE_CARTE = 2 * 3600    # ComfyUI génère au moment de mesurer : on attend qu'il ait fini, deux heures au plus
OUTIL = [{"type": "function", "function": {
    "name": "meteo", "description": "Donne la météo d'une ville.",
    "parameters": {"type": "object", "properties": {"ville": {"type": "string"}}, "required": ["ville"]}}}]


class Arret(Exception):
    """Installation arrêtée proprement ; le texte est la phrase à dire."""


def court(err: str) -> str:
    """Les erreurs s'écrivent « ce qui se dit | le détail » : le détail reste dans le journal."""
    return err.split(" | ")[0]


def _f(nom: str) -> Path:
    return _config.DATA / nom


def _ecrire(nom: str, d: dict) -> None:
    _config.DATA.mkdir(exist_ok=True)
    tmp = _f(f"{nom}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, _f(nom))


def lire(nom: str) -> dict:
    try:
        d = json.loads(_f(nom).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def etat(**infos) -> None:
    """Le fichier que Jarvis lit pour dire où ça en est (jarvis/grand_voix.py)."""
    with contextlib.suppress(OSError):                      # Jarvis est en train de le lire : au prochain coup
        _ecrire("meilleur-modele-etat.json", {"pid": os.getpid(), "t": round(time.time()), **infos})


def en_cours() -> dict:
    """L'état de l'installation si elle tourne vraiment (fenêtre fermée brutalement : son programme n'existe plus)."""
    d = lire("meilleur-modele-etat.json")
    if not d.get("en_cours"):
        return {}
    try:
        import psutil
        return d if not d.get("pid") or psutil.pid_exists(int(d["pid"])) else {}
    except (ImportError, TypeError, ValueError):
        return d


def stop() -> None:
    if _f("meilleur-modele.stop").exists():
        raise Arret("J'ai arrêté l'installation, rien n'a changé. Redis « installe le meilleur modèle » pour reprendre.")


def go(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def duree(secondes: float) -> str:
    m = max(1, round(secondes / 60))
    return f"{m} minute{'s' if m > 1 else ''}" if m < 90 else f"{m // 60} h {m % 60:02d}"


# --------------------------------------------------------------------------- la place
def dossier_ollama(config: dict) -> Path:
    """Où Ollama range ses modèles : lu dans la fiche d'un modèle déjà là (elle suit aussi le réglage de l'application),
    sinon OLLAMA_MODELS, sinon le dossier d'origine."""
    for nom in local.models(config)[:1]:
        m = re.search(r"^FROM (.+?)[\\/]blobs[\\/]sha256", str(fiche(config, nom).get("modelfile") or ""), re.M)
        if m and Path(m.group(1)).is_dir():
            return Path(m.group(1))
    brut = local.reglage_pose("OLLAMA_MODELS").strip()
    return Path(brut) if brut else Path.home() / ".ollama" / "models"


def disque_libre(config: dict) -> float:
    """Go libres sur le disque où Ollama range ses modèles."""
    d = dossier_ollama(config)
    while not d.exists() and d != d.parent:
        d = d.parent
    return shutil.disk_usage(d).free / 1e9


def place_carte(config: dict) -> int:
    """Mo que le gros modèle pourra prendre en service : la carte, moins Windows, l'écran et Whisper (comptés même si Jarvis
    est fermé en ce moment), moins la marge de llama.cpp. ComfyUI ouvert : ce qu'il tient, il le rendra. 0 sans carte NVIDIA."""
    cards = ressources.cartes(cache=0)
    if not cards or not cards[0].get("total"):
        return 0
    nous = sum(m["carte"] for m in local.loaded(config)) / ressources.MO
    autres = OCCUPE_MIN if grand.comfy_ouvert(config) else min(max(cards[0]["utilise"] - nous, OCCUPE_MIN), OCCUPE_MAX)
    try:
        marge = int(local.reglage_pose("LLAMA_ARG_FIT_TARGET") or MARGE_CARTE)
    except ValueError:
        marge = MARGE_CARTE
    return round(cards[0]["total"] - autres - marge)


def besoin(poids: int, contexte: int) -> int:
    """Poids + conversation + calcul. Cache de conversation en 8 bits (réglage d'Ollama) : il prend moitié moins."""
    huit = local.reglage_pose("OLLAMA_KV_CACHE_TYPE").lower().startswith("q8")
    return ressources.besoin_mo(poids, contexte // 2 if huit else contexte) + MARGE_CALCUL


# --------------------------------------------------------------------------- les candidats
def plan() -> dict:
    import yaml
    return yaml.safe_load((ROOT / "outils" / "modeles-candidats.yaml").read_text(encoding="utf-8"))


def etiquette(modele: str) -> str:
    """« hf.co/…:UD-IQ3_XXS » ou « …:Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp.gguf » → « iq3_xxs »."""
    fin = modele.rpartition(":")[2].lower()
    m = re.search(r"i?q\d(?:_[a-z\d]+)*", fin)
    return m.group(0) if m else re.sub(r"[^\w.-]", "", fin)


def candidats(config: dict, sans_filtre: bool = False, tous: bool = False, dire=print) -> list[dict]:
    """[{nom (celui qui servira), source, go, copie, code, plus_petites}] dans l'ordre du fichier, avec pour chacun la plus
    grosse version qui tient entière sur la carte. Un candidat déjà installé garde sa version."""
    p, place, fen = plan(), place_carte(config), grand.fenetre(config)
    liste = p["gros_sans_filtre"] if sans_filtre else [c for c in p["candidats"]["gros"] if tous or not c.get("option")]
    la, out = local.models(config), []
    for c in liste:
        copie, versions = c.get("copie"), c.get("versions") or [c]
        fiches = [{"nom": f"{copie['nom']}-{etiquette(v['modele'])}" if copie else v["modele"], "source": v["modele"], "copie": copie,
                   "go": float(v.get("taille_go") or c.get("taille_go") or 0), "code": bool(c.get("code"))} for v in versions]
        i = next((i for i, x in enumerate(fiches) if local.present(x["nom"], la) or local.present(x["source"], la)), None)
        if i is None:
            i = next((i for i, v in enumerate(versions) if not v.get("poids_mo") or besoin(int(v["poids_mo"]), fen) <= place), None)
        if i is None:
            dire(f"  {grand.nom_dit(fiches[-1]['nom'])} : même sa plus petite version ne tient pas sur la carte, laissé de côté.")
            continue
        out.append({**fiches[i], "plus_petites": fiches[i + 1:]})
    return out


def prevoir(config: dict, sans_filtre: bool = False, tous: bool = False, telecharger: bool = True, dire=print) -> tuple[list, list, list]:
    """(candidats à comparer, ceux à télécharger, ce qui ne va pas). Le disque se remplit dans l'ordre de préférence."""
    la, libre = local.models(config), disque_libre(config) - RESERVE_GO
    liste, manque, soucis = [], [], []
    for c in candidats(config, sans_filtre, tous, dire):
        if not local.present(c["nom"], la) and not local.present(c["source"], la):
            if not telecharger:
                continue
            if c["go"] > libre:
                soucis.append(f"{grand.nom_dit(c['nom'])} demande {go(c['go'])} gigas, plus {RESERVE_GO} de marge, et il en reste "
                              f"{max(0, libre + RESERVE_GO):.0f} sur le disque")
                continue
            libre -= c["go"]
            manque.append(c)
        liste.append(c)
    return liste, manque, soucis


def refus(config: dict, voix: bool = False) -> str:
    """Pourquoi l'installation ne peut pas commencer (« » = elle peut)."""
    if not local.version(config) and not local.start(config):
        return ("Ollama ne répond pas. Lance-le depuis le menu Démarrer, puis redemande." if local.program() else
                "Ollama, le moteur des modèles, n'est pas installé : double-clique d'abord sur Installer-local.bat.")
    if not place_carte(config):
        return "Je ne vois pas de carte graphique NVIDIA : un gros modèle serait beaucoup trop lent sur ce PC."
    if not voix and en_cours():
        return "Une installation de modèle est déjà en cours."
    return ""


# --------------------------------------------------------------------------- télécharger
class Progres:
    """Avancement de tous les téléchargements : Go faits, vitesse des deux dernières minutes, temps qui reste."""

    def __init__(self, total_go: float, dire=print):
        self.total, self.dire, self.fini, self.pas = max(total_go, 0.1), dire, 0.0, 0
        self.vus: collections.deque = collections.deque(maxlen=300)

    def reste(self) -> int | None:
        if len(self.vus) < 2 or self.vus[-1][0] - self.vus[0][0] < 10:
            return None
        vitesse = (self.vus[-1][1] - self.vus[0][1]) / (self.vus[-1][0] - self.vus[0][0])
        return round((self.total - self.vus[-1][1]) / vitesse) if vitesse > 1e-5 else None

    def __call__(self, modele: str, faits_go: float) -> None:
        now, faits = time.time(), min(self.fini + faits_go, self.total)
        if self.vus and now - self.vus[-1][0] < 0.5:
            return
        self.vus.append((now, faits))
        while self.vus[0][0] < now - 120:
            self.vus.popleft()
        pct, reste = int(100 * faits / self.total), self.reste()
        etat(en_cours=True, etape="telechargement", modele=modele, faits=round(faits, 1), total=round(self.total, 1), pct=pct, reste_s=reste)
        if pct // 5 != self.pas:
            self.pas = pct // 5
            self.dire(f"  {pct} % ({go(faits)} Go sur {go(self.total)})" + (f", encore {duree(reste)}" if reste else ""))


# (motif, ce qui se dit, inutile de réessayer). Hugging Face répond parfois « does not exist » quand il tousse : un deuxième essai.
ERREURS = [(re.compile(m, re.I), dit, net) for m, dit, net in (
    (r"newer version of ollama", "ton Ollama est trop ancien, mets-le à jour sur ollama.com", True),
    (r"no space left|not enough (?:space|disk)|espace (?:disque )?insuffisant", "le disque est plein", True),
    (r"unauthorized|forbidden|requires? (?:access|login)|\b40[13]\b", "l'accès est refusé", True),
    (r"does not exist|not found|\b404\b", "il est introuvable en ligne", False),
    (r"", "la connexion a coupé", False))]


def tirer(config: dict, modele: str, suivre=lambda faits_go: None) -> str:
    """Télécharge un modèle dans Ollama. « » si tout va bien, sinon l'erreur. Une coupure reprend où elle en était."""
    import requests
    err = ""
    for essai in range(ESSAIS):
        for _ in range(5 * essai):
            stop()
            time.sleep(1)
        couches: dict = {}
        try:
            with requests.post(local.base(config) + "/api/pull", json={"model": modele, "stream": True}, stream=True, timeout=(10, 300)) as r:
                err = "" if r.status_code < 400 else f"{r.status_code} {r.text[:200]}"
                for raw in r.iter_lines() if not err else ():
                    stop()
                    ev = json.loads(raw) if raw else {}
                    if ev.get("error"):
                        err = str(ev["error"])[:200]
                        break
                    if ev.get("digest") and ev.get("total"):
                        couches[ev["digest"]] = max(couches.get(ev["digest"], 0), int(ev.get("completed") or 0))
                        suivre(sum(couches.values()) / 1e9)
                    if ev.get("status") == "success":
                        return ""
                err = err or "coupé avant la fin"
        except (requests.RequestException, ValueError) as e:
            err = f"{type(e).__name__} : {str(e)[:150]}"
        net = next(n for m, _, n in ERREURS if m.search(err))
        if net or ("does not exist" in err and essai):
            break
    return err


def dire_erreur(err: str) -> str:
    return next(dit for m, dit, _ in ERREURS if m.search(err))


# --------------------------------------------------------------------------- la copie locale, bien réglée
def fiche(config: dict, modele: str) -> dict:
    import requests
    try:
        r = requests.post(local.base(config) + "/api/show", json={"model": modele}, timeout=30)
        return r.json() if r.status_code < 400 else {}
    except (requests.RequestException, ValueError):
        return {}


def poids_de(f: dict) -> str:
    """Empreinte du fichier de poids, lue dans le Modelfile que montre Ollama (première ligne FROM)."""
    m = re.search(r"^FROM .*?sha256[-:]([0-9a-f]{64})", str(f.get("modelfile") or ""), re.M)
    return "sha256:" + m.group(1) if m else ""


def reglages(copie: dict, brouillon: bool = True) -> dict:
    return {k: v for k, v in (copie.get("parametres") or {}).items() if brouillon or k != "draft_num_predict"}


def modelfile(c: dict, gabarit: str, brouillon: bool = True) -> str:
    """Le Modelfile équivalent, écrit dans le journal : pour refaire la copie à la main (ollama create … -f Modelfile)."""
    lignes = [f"FROM {c['source']}", f"RENDERER {gabarit}", f"PARSER {c['copie']['parser']}"]
    for k, v in reglages(c["copie"], brouillon).items():
        lignes += [f"PARAMETER {k} {x}" for x in (v if isinstance(v, list) else [v])]
    return "\n".join(lignes)


def copier(config: dict, c: dict, gabarit: str, brouillon: bool = True) -> str:
    """Crée la copie locale : mêmes poids, gabarit et analyseur d'Ollama, brouillon et réglages. Texte seul (sans le fichier
    d'images, qui prendrait deux Go de carte) sauf « images: true ». « » si c'est fait, sinon l'erreur."""
    import requests
    corps = {"model": c["nom"], "stream": False, "renderer": gabarit, "parser": c["copie"]["parser"], "parameters": reglages(c["copie"], brouillon)}
    # poids lus chez la source, ou chez la copie elle-même si la source est déjà partie (nouveau réglage du brouillon)
    empreinte = "" if c["copie"].get("images") else poids_de(fiche(config, c["source"])) or poids_de(fiche(config, c["nom"]))
    formes = [{**corps, "files": {"modele.gguf": empreinte}}] if empreinte else []
    err = ""
    for forme in formes + [{**corps, "from": c["source"]}]:
        try:
            r = requests.post(local.base(config) + "/api/create", json=forme, timeout=900)
            err = "" if r.status_code < 400 and '"error"' not in r.text[:300] else r.text[:200]
        except requests.RequestException as e:
            err = f"{type(e).__name__} : {str(e)[:150]}"
        if not err and fiche(config, c["nom"]):
            return ""
    vieux = re.search(r"unknown (?:renderer|parser)|unsupported", err, re.I)
    return ("ton Ollama ne sait pas le régler, mets-le à jour" if vieux else "Ollama refuse la copie") + f" | {err or 'copie absente'}"


def supprimer(config: dict, nom: str) -> bool:
    import requests
    if any(local.same(m["nom"], nom) for m in local.loaded(config)):
        local.unload(config, nom)                           # Windows ne supprime pas un fichier ouvert
    try:
        ok = requests.delete(local.base(config) + "/api/delete", json={"model": nom}, timeout=60).status_code < 400
    except requests.RequestException:
        return False
    if ok:
        poser(nom, None)
    return ok


# Ce que ce programme a mis lui-même dans Ollama : seulement cela peut être proposé à la suppression.
def poses() -> dict:
    return lire("modeles-poses.json")


def poser(nom: str, taille_go: float | None) -> None:
    d = {k: v for k, v in poses().items() if not local.same(k, nom)}
    if taille_go is not None:
        d[nom] = taille_go
    with contextlib.suppress(OSError):
        _ecrire("modeles-poses.json", d)


def perdants(config: dict) -> list[dict]:
    """[{nom, go, role}] : ce que ce programme a téléchargé et qui n'est pas le modèle retenu, avec le mode où il sert encore.
    Jamais un modèle venu d'ailleurs."""
    la = local.models(config)
    p = {n: _config.profile(config, n)["modele"] for n in config["cerveau"].get("profils") or {}}
    roles = {p.pop("gros", ""): "gros", p.pop("developpement", ""): "développement"}
    gardes = [str(config["cerveau"].get("grand") or ""), ressources.resident(config) or "", *p.values()]
    return [{"nom": n, "go": float(t or 0), "role": next((r for m, r in roles.items() if m and local.same(n, m)), "")}
            for n, t in poses().items() if local.present(n, la) and not any(g and local.same(n, g) for g in gardes)]


# --------------------------------------------------------------------------- marche-t-il vraiment ?
def essayer_outil(config: dict, nom: str, contexte: int) -> str:
    """Un appel d'outil simple. « » si c'est bon, sinon ce qui cloche."""
    import requests
    corps = {"model": nom, "stream": False, "think": False, "keep_alive": "10m", "tools": OUTIL,
             "options": {"num_ctx": contexte, "num_predict": 300},
             "messages": [{"role": "user", "content": "Quel temps fait-il à Lyon ? Sers-toi de l'outil."}]}
    try:
        r = requests.post(local.base(config) + "/api/chat", json=corps, timeout=240)
        if r.status_code >= 400 and "think" in r.text:
            corps.pop("think")
            r = requests.post(local.base(config) + "/api/chat", json=corps, timeout=240)
        if r.status_code >= 400:
            return "il ne répond pas | " + r.text[:150]
        msg = r.json().get("message") or {}
    except (requests.RequestException, ValueError) as e:
        return f"il ne répond pas | {type(e).__name__}"
    for x in msg.get("tool_calls") or []:
        f = x.get("function") or {}
        if f.get("name") == "meteo" and "lyon" in json.dumps(f.get("arguments") or {}).lower():
            return ""
    return "il n'appelle pas les outils | " + repr(str(msg.get("content") or "")[:120])


def loger(config: dict, c: dict, fen: int, gabarit: str = "") -> tuple[str, int, float | None, bool]:
    """Charge le modèle et cherche le réglage qui le laisse ENTIER sur la carte : un dense à cheval sur la mémoire vive est
    deux fois plus lent. Fenêtre un peu plus courte, puis sans brouillon, puis fenêtre de moitié. Un modèle à experts
    supporte de déborder : un seul essai. Renvoie (ce qui cloche, fenêtre, part sur la carte, avec brouillon)."""
    if ressources.est_moe(config, c["nom"]):
        essais = [(fen, True)]
    elif gabarit and "draft_num_predict" in (c["copie"].get("parametres") or {}):
        essais = [(fen, True), (fen * 3 // 4, True), (fen, False), (fen // 2, False)]
    else:                                                   # rien à recréer : la fenêtre seulement
        essais = [(fen, True), (fen * 3 // 4, True), (fen // 2, True)]
    vus, pose = [], True

    def charger(f: int, brouillon: bool) -> str:
        nonlocal pose
        attendre_carte(config)
        E.etat(en_cours=True)                               # Jarvis répond avec ce qui est chargé, sans rien déplacer
        if brouillon != pose:
            err = copier(config, c, gabarit, brouillon)
            if err:
                return err
            pose = brouillon
        err = E.charger(config, c["nom"], f)
        if not err and any(m["carte"] and not local.est_index(m["nom"]) and not local.same(m["nom"], c["nom"]) for m in local.loaded(config)):
            local.unload(config, c["nom"])                  # JB a parlé à Jarvis à ce moment-là : un autre modèle a pris de la
            err = E.charger(config, c["nom"], f)            # place, la mesure serait fausse
        return err
    for f, brouillon in essais:
        err = charger(f, brouillon)
        if err and not vus:
            return f"il ne se charge pas | {err}", f, None, brouillon
        part = None if err else ressources._part(local.loaded(config), c["nom"])
        if not err:
            vus.append((1.0 if part is None else part, -len(vus), f, brouillon))
        if err or part is None or part >= ressources.PART_DENSE:
            break
    part, rang, f, brouillon = max(vus)
    if -rang != len(vus) - 1:                               # le meilleur n'est pas le dernier essayé : on y revient
        charger(f, brouillon)
    return "", f, part, brouillon


def preparer(config: dict, c: dict, fen: int, dire=print) -> tuple[str, int]:
    """Rend le candidat utilisable : copie réglée, logé sur la carte, outil vérifié. (ce qui cloche ou « », sa fenêtre)."""
    la = local.present(c["nom"], local.models(config))
    err, f = "", fen
    for gabarit in [""] if la or not c["copie"] else c["copie"]["renderer"]:
        err = copier(config, c, gabarit) if gabarit else ""
        if gabarit and err and "draft" in err:              # Ollama qui ne connaît pas encore le brouillon
            c = {**c, "copie": {**c["copie"], "parametres": reglages(c["copie"], False)}}
            err = copier(config, c, gabarit)
        if err:
            continue
        err, f, part, brouillon = loger(config, c, fen, gabarit)
        err = err or essayer_outil(config, c["nom"], f)
        if not err and part is not None and part < 0.9 and not ressources.est_moe(config, c["nom"]):
            err = f"il déborde de la carte ({part * 100:.0f} % dessus)"
        if not err:
            dire(f"  {grand.nom_dit(c['nom'])} prêt : {100 * (1 if part is None else part):.0f} % sur la carte, {f} jetons de conversation.")
            if gabarit:
                dire("  Modelfile équivalent :\n    " + modelfile(c, gabarit, brouillon).replace("\n", "\n    "))
                if local.present(c["source"], list(poses())):
                    supprimer(config, c["source"])          # notre téléchargement : son nom d'origine ne sert plus, les poids restent
                poser(c["nom"], c["go"])
            return "", f
        if "déborde" in err:
            break
    if c["copie"] and not la and fiche(config, c["nom"]):
        supprimer(config, c["nom"])                         # une copie qui ne marche pas ne doit pas être reprise par Jarvis
    return err, f


def attendre_carte(config: dict, dire=print) -> None:
    """La carte doit être libre : ComfyUI qui génère, ou « teste mes modèles » en cours, passent d'abord."""
    fin, dit = time.time() + ATTENTE_CARTE, False
    while True:
        stop()
        ressources._vu_comfy.update(t=0.0, ferme=0.0)
        essai = ressources.essai_en_cours() and lire("essai-modeles-etat.json").get("pid") != os.getpid()
        if not essai and not ressources.comfy_genere(config):
            return
        if time.time() > fin:
            raise Arret("Les modèles sont téléchargés, mais la carte graphique est restée occupée. Redis « installe le meilleur modèle » "
                        "quand elle sera libre : rien ne sera retéléchargé.")
        if not dit:
            dit = True
            dire("La carte graphique est occupée : j'attends pour mesurer.")
            etat(en_cours=True, etape="attente")
        time.sleep(10)


# --------------------------------------------------------------------------- choisir
def departager(config: dict, resultats: list[dict], ordre: list[str]) -> dict | None:
    """Le plus juste ; à une question près (4 %), le premier de la liste : le bruit d'une question ne vaut pas un choix."""
    aptes = [r for r in resultats if E._apte(r, float(config["cerveau"].get("debit_min", 12) or 0))]
    if not aptes:
        return None
    haut = [r for r in aptes if E.note(r) >= max(E.note(x) for x in aptes) - 0.04]
    return min(haut, key=lambda r: next((i for i, n in enumerate(ordre) if local.same(n, r["nom"])), 99))


def retenir(config: dict, nom: str, sans_filtre: bool = False, actuel: str = "") -> bool:
    """Le gagnant est gardé dans data/reglages_voix.json (il prime sur config.yaml). False : son modèle d'aujourd'hui, un
    moyen, reste le meilleur ; il continue avec le petit à côté, et aucun gros ne prend sa place."""
    mo = next((v for k, v in ressources._installes(config).items() if local.same(k, nom)), 0)
    change = sans_filtre or not local.same(nom, actuel) or grand.rang(nom, mo) is not None
    if change:
        profil = "abliterated" if sans_filtre else "gros"
        _config.save_model(profil, nom)
        config["cerveau"]["profils"].setdefault(profil, {})["modele"] = nom
    if not sans_filtre:
        for cle, v in (("grand", nom if change else "non"), ("intelligence", "max")):
            _config.save_setting("cerveau", cle, v)
            config["cerveau"][cle] = v
    return change


def codeur(config: dict, liste: list[dict], resultats: list[dict], noms: list[str]) -> str:
    """Le meilleur codeur des candidats (« code: true ») prend le mode développement si JB n'y a pas de modèle installé."""
    dev = _config.profile(config, "developpement")["modele"]
    c = next((c["nom"] for c in liste if c["code"] and any(local.same(r["nom"], c["nom"]) and E._apte(r, 8) for r in resultats)), "")
    if not c or (local.present(dev, noms) and not local.present(dev, list(poses()))):
        return ""
    _config.save_model("developpement", c)
    config["cerveau"]["profils"].setdefault("developpement", {})["modele"] = c
    return c


def phrase(out: dict, resultats: list[dict], actuel: str, soucis: list[str]) -> str:
    """Ce que Jarvis dit à la fin."""
    par = {r["nom"]: r for r in resultats}
    r = par[out["gagnant"]]
    dit = (f"Ton modèle actuel reste le meilleur : {grand.nom_dit(r['nom'])}" if local.same(r["nom"], actuel) else
           f"Le meilleur sur ton PC : {grand.nom_dit(r['nom'])}") + f", {round(100 * E.note(r))} % de juste"
    if r.get("premier") is not None:
        dit += f", premier mot en {go(r['premier'])} seconde{'s' if r['premier'] >= 2 else ''}"
    dit += (". Dis « passe en mode sans filtre » pour t'en servir." if out["sans_filtre"] else
            ". Il répond dès que ComfyUI est fermé." if out["change"] else ". Je ne change rien.")
    autres = [x for x in resultats if x["faits"] and x is not r]
    if autres:
        dit += " Les autres : " + ", ".join(f"{grand.nom_dit(x['nom'])} {round(100 * E.note(x))} %" for x in autres) + "."
    if out["code"] and out["code"] != out["gagnant"]:
        dit += f" Pour le code, « passe en mode développement » : c'est {grand.nom_dit(out['code'])}."
    dit += "".join(f" {s}." for s in soucis[:2])
    if out["perdants"]:
        dit += f" Pour récupérer {go(sum(p['go'] for p in out['perdants']))} gigas, dis « supprime les modèles perdants »."
    return dit


# --------------------------------------------------------------------------- tout l'enchaînement
def installer(config: dict, sans_filtre: bool = False, tous: bool = False, telecharger: bool = True, minutes: float = 0, dire=print) -> dict:
    """{phrase, gagnant, code, perdants, resultats, fenetres} ; les modèles d'avant sont remis en mémoire, quoi qu'il arrive."""
    profil = "abliterated" if sans_filtre else "generaliste"
    fen, actuel = grand.fenetre(config), _config.profile(config, profil)["modele"]
    out: dict = {"gagnant": "", "code": "", "sans_filtre": sans_filtre, "perdants": [], "resultats": [], "fenetres": {}}
    avant, noms_avant = local.loaded(config), local.models(config)
    dire(f"Carte : {place_carte(config)} Mo pour le modèle et sa conversation. Disque : {disque_libre(config):.0f} Go libres.")
    liste, manque, soucis = prevoir(config, sans_filtre, tous, telecharger, dire)
    if not liste:
        raise Arret(f"Pas assez de place : {soucis[0]}. Dis « montre mes plus gros dossiers » pour en faire, puis redemande." if soucis
                    else "Aucun gros modèle ne tient sur ta carte graphique." if telecharger else "Aucun candidat n'est installé.")
    if manque:
        dire("À télécharger : " + ", ".join(f"{grand.nom_dit(c['nom'])} ({go(c['go'])} Go)" for c in manque) + ".")
    suivi = Progres(sum(c["go"] for c in manque), dire)
    for c in manque:
        err = tirer(config, c["source"], lambda faits, c=c: suivi(grand.nom_dit(c["nom"]), min(faits, c["go"])))
        suivi.fini += c["go"]
        if err:
            dire(f"  ÉCHEC : {c['source']} — {err}")
            soucis.append(f"{grand.nom_dit(c['nom'])} n'a pas pu être téléchargé : {dire_erreur(err)}")
            liste.remove(c)
        else:
            poser(c["source"], c["go"])
    if not liste:
        raise Arret(soucis[-1] + ". Redemande plus tard : ce qui est déjà téléchargé est gardé.")
    prets, resultats, arret = [], [], ""
    try:
        for c in liste:
            attendre_carte(config, dire)
            etat(en_cours=True, etape="reglage", modele=grand.nom_dit(c["nom"]))
            E.liberer_comfy(config)
            dire(f"Réglage et vérification : {grand.nom_dit(c['nom'])}…")
            err, f = preparer(config, c, fen, dire)
            petit = {**c["plus_petites"][0], "plus_petites": []} if "déborde" in err and c["plus_petites"] else None
            if petit and telecharger and (local.present(petit["nom"], noms_avant) or petit["go"] <= disque_libre(config) - RESERVE_GO):
                dire(f"  {court(err)} : j'essaie la version en dessous, {petit['source']}.")
                suivi = Progres(petit["go"], dire)
                e2 = tirer(config, petit["source"], lambda faits: suivi(grand.nom_dit(petit["nom"]), min(faits, petit["go"])))
                if not e2:
                    poser(petit["source"], petit["go"])
                    if local.present(c["source"], list(poses())):
                        supprimer(config, c["source"])      # la version trop grosse, téléchargée à l'instant par nous
                    err, f = preparer(config, petit, fen, dire)
                    c = petit
            if err:
                dire(f"  écarté : {err}")
                soucis.append(f"{grand.nom_dit(c['nom'])} est écarté : {court(err)}")
                continue
            prets.append(c)
            out["fenetres"][c["nom"]] = f
        if not prets:
            raise Arret(soucis[-1] + ". Je n'ai rien changé.")
        noms = [c["nom"] for c in prets]
        noms += [actuel] if local.present(actuel, noms_avant) and not local.present(actuel, noms) else []
        attendre_carte(config, dire)
        etat(en_cours=True, etape="mesure", modeles=len(noms))
        dire(f"Mesure : les mêmes questions à {len(noms)} modèle{'s' if len(noms) > 1 else ''}, outils simulés.")
        cfg = {**config, "cerveau": {**copy.deepcopy(config["cerveau"]), "fenetres": dict(out["fenetres"])}}
        for m in local.loaded(config):                      # l'essai remettrait le dernier candidat vérifié : les vrais modèles
            if not local.est_index(m["nom"]):               # d'avant sont remis plus bas
                local.unload(config, m["nom"])
        essai = E.essayer(cfg, minutes or float(config["cerveau"].get("essai_minutes", 25) or 25), noms, dire=dire)
        resultats, arret = essai["resultats"], essai.get("arret") or ""
        with contextlib.suppress(OSError):                  # son conseil ne regarde pas « applique les modèles » : c'est réglé ici
            _ecrire("essai-modeles.json", {**lire("essai-modeles.json"), "conseil": {}})
    finally:
        try:
            E.remettre(config, avant)
        finally:
            E.etat(en_cours=False)
    out["resultats"] = resultats
    soucis += [f"{grand.nom_dit(r['nom'])} : {r['note']}" for r in resultats if not r["faits"] and r.get("note") and not arret]
    habituelle = _config.profile(config, profil)["contexte"] if sans_filtre else fen
    vues = {n: f for n, f in (config["cerveau"].get("fenetres") or {}).items() if n not in out["fenetres"]}
    vues.update({n: f for n, f in out["fenetres"].items() if f != habituelle})
    if vues != (config["cerveau"].get("fenetres") or {}):
        _config.save_setting("cerveau", "fenetres", vues)
        config["cerveau"]["fenetres"] = vues
    gagne = None if arret else departager(config, resultats, noms)
    if gagne is None:
        out["phrase"] = ("Les modèles sont installés, mais " + (f"la comparaison s'est arrêtée : {arret}" if arret else
                         "aucun n'est assez juste ni assez rapide ici") + ". Je n'ai rien changé. Redis « installe le meilleur modèle » "
                         "pour recommencer la comparaison, sans rien retélécharger.")
        return out
    out["gagnant"] = gagne["nom"]
    out["change"] = retenir(config, gagne["nom"], sans_filtre, actuel)
    if not sans_filtre:
        out["code"] = codeur(config, prets, resultats, noms_avant)
    out["perdants"] = [p for p in perdants(config) if p["nom"] != out["code"]]
    out["phrase"] = phrase(out, resultats, actuel, soucis)
    return out


def finir(out: dict, dire=print) -> None:
    with contextlib.suppress(OSError):
        _ecrire("meilleur-modele.json", {**out, "date": round(time.time())})
    _f("meilleur-modele.stop").unlink(missing_ok=True)
    etat(en_cours=False)
    dire("")
    dire(out["phrase"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Installe, règle, mesure et garde le meilleur gros modèle pour ce PC.")
    ap.add_argument("--sans-filtre", action="store_true", help="les versions sans filtre, pour « mode sans filtre »")
    ap.add_argument("--tous", action="store_true", help="aussi les candidats facultatifs")
    ap.add_argument("--sans-telechargement", action="store_true", help="compare seulement ce qui est déjà installé")
    ap.add_argument("--minutes", type=float, default=0, help="durée maximale des mesures (défaut : cerveau.essai_minutes)")
    ap.add_argument("--verifier", action="store_true", help="dit ce qu'il ferait, sans rien télécharger")
    ap.add_argument("--voix", action="store_true", help="lancé par Jarvis")
    args = ap.parse_args(argv)
    for flux in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            flux.reconfigure(encoding="utf-8", errors="replace")
    os.environ.pop("JARVIS_OLLAMA_MODELE", None)
    if not args.voix and en_cours():                        # son journal et son état sont à elle
        print("Une installation de modèle est déjà en cours.")
        return 2
    config = _config.load_config()
    _config.DATA.mkdir(exist_ok=True)
    with _f("meilleur-modele.txt").open("w", encoding="utf-8") as journal:
        def dire(texte: str = "") -> None:
            print(texte, flush=True)
            journal.write(texte + "\n")
            journal.flush()
        try:
            non = refus(config, args.voix)
            if non:
                finir({"gagnant": "", "phrase": non}, dire)
                return 2
            local.adopt(config)
            if args.verifier:
                liste, manque, soucis = prevoir(config, args.sans_filtre, args.tous, not args.sans_telechargement, dire)
                for c in liste:
                    dire(f"  {grand.nom_dit(c['nom'])} : {c['source']}, {go(c['go'])} Go" + ("" if c in manque else ", déjà là"))
                dire(f"À télécharger : {go(sum(c['go'] for c in manque))} Go. Disque : {disque_libre(config):.0f} Go libres. "
                     f"Carte : {place_carte(config)} Mo pour le modèle." + "".join(f"\n{s}." for s in soucis))
                return 0
            _f("meilleur-modele.stop").unlink(missing_ok=True)
            etat(en_cours=True, etape="verification")
            out = installer(config, args.sans_filtre, args.tous, not args.sans_telechargement, args.minutes, dire)
            finir(out, dire)
            return 0 if out["gagnant"] else 3
        except Arret as e:
            finir({"gagnant": "", "phrase": str(e)}, dire)
            return 3
        except KeyboardInterrupt:
            finir({"gagnant": "", "phrase": "Arrêté, rien n'a changé. Relance pour reprendre."}, dire)
            return 130
        except Exception as e:
            import traceback
            journal.write(traceback.format_exc())
            finir({"gagnant": "", "phrase": f"L'installation du modèle s'est arrêtée sur une erreur ({type(e).__name__}). "
                   "Je n'ai rien changé ; le détail est dans meilleur-modele.txt."}, dire)
            return 1


if __name__ == "__main__":
    sys.exit(main())
