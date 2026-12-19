"""Création d'images et de vidéos en local, par ComfyUI qui tourne caché sur le PC.

Jarvis ne règle rien lui-même : il envoie des « recettes ». Une recette est un flux ComfyUI réglé une fois
pour toutes, enregistré au format programme (menu de ComfyUI : Exporter (API)) dans le dossier creation/,
dans lequel les valeurs qui changent d'une demande à l'autre sont remplacées par des repères :
{{texte}}, {{image}}, {{image2}}, {{graine}}, {{largeur}}, {{hauteur}}, {{secondes}}.
Un fichier du même nom en .txt, facultatif, décrit la recette en une ligne."""
from __future__ import annotations

import json
import random
import re
import threading
import time
import uuid
from pathlib import Path

from .. import config as _config
from .registry import runtime, tool

MARK = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def _settings() -> dict:
    return runtime.config.get("creation") or {}


def _url() -> str:
    from .. import ressources
    return ressources.comfy_url(runtime.config)


def recipes_dir() -> Path:
    return Path(_settings().get("recettes") or _config.ROOT / "creation")


def output_dir() -> Path:
    path = Path(_settings().get("dossier") or Path.home() / "Pictures" / "Jarvis")
    path.mkdir(parents=True, exist_ok=True)
    return path


def recipes() -> dict[str, dict]:
    """Recettes disponibles : nom -> {fichier, description, reperes}."""
    found = {}
    for path in sorted(recipes_dir().glob("*.json")):
        try:
            text = path.read_text(encoding="utf-8")
            json.loads(text)
        except (OSError, ValueError):
            continue
        note = path.with_suffix(".txt")
        found[path.stem.lower()] = {
            "fichier": path, "reperes": sorted(set(MARK.findall(text))),
            "description": note.read_text(encoding="utf-8").strip().splitlines()[0] if note.exists() else ""}
    return found


def fill(node, values: dict):
    """Remplace les repères. Un repère seul dans une valeur garde son type (nombre), sinon c'est du texte."""
    if isinstance(node, dict):
        return {k: fill(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [fill(v, values) for v in node]
    if isinstance(node, str):
        whole = MARK.fullmatch(node.strip())
        if whole and whole.group(1) in values:
            return values[whole.group(1)]
        return MARK.sub(lambda m: str(values.get(m.group(1), m.group(0))), node)
    return node


def _upload(path: str) -> str:
    import requests
    source = Path(path.strip().strip('"')).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"image introuvable : {source}")
    with source.open("rb") as handle:
        r = requests.post(f"{_url()}/upload/image", files={"image": (source.name, handle)},
                          data={"overwrite": "true"}, timeout=120)
    r.raise_for_status()
    data = r.json()
    return (data.get("subfolder") + "/" if data.get("subfolder") else "") + data["name"]


def _run(graph: dict, timeout: int) -> list[Path]:
    import requests
    client = uuid.uuid4().hex
    r = requests.post(f"{_url()}/prompt", json={"prompt": graph, "client_id": client}, timeout=60)
    if r.status_code != 200:
        try:
            detail = r.json()
            problems = [f"{n.get('class_type', k)} : {e.get('details') or e.get('message')}"
                        for k, n in (detail.get("node_errors") or {}).items() for e in n.get("errors", [])]
            message = "; ".join(problems) or (detail.get("error") or {}).get("message") or r.text[:300]
        except ValueError:
            message = r.text[:300]
        raise RuntimeError("ComfyUI refuse la recette : " + message)
    job = r.json()["prompt_id"]
    end = time.time() + timeout
    while time.time() < end:
        entry = requests.get(f"{_url()}/history/{job}", timeout=30).json().get(job)
        if entry:
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                errors = [m[1].get("exception_message", "") for m in status.get("messages", [])
                          if m and m[0] == "execution_error"]
                raise RuntimeError("la génération a échoué : " + (" ".join(errors).strip() or "erreur ComfyUI"))
            files = [f for out in (entry.get("outputs") or {}).values()
                     for kind in ("images", "gifs", "videos") for f in out.get(kind, [])
                     if f.get("type", "output") == "output"]
            if files or status.get("completed"):
                saved = []
                for f in files:
                    data = requests.get(f"{_url()}/view", params={"filename": f["filename"], "type": "output",
                                                                  "subfolder": f.get("subfolder", "")}, timeout=300)
                    data.raise_for_status()
                    target = output_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}-{len(saved) + 1}{Path(f['filename']).suffix}"
                    target.write_bytes(data.content)
                    saved.append(target)
                return saved
        time.sleep(1.0)
    try:
        requests.post(f"{_url()}/interrupt", timeout=10)
    except requests.RequestException:
        pass
    raise TimeoutError(f"pas de résultat au bout de {timeout} secondes, génération arrêtée")


LONGUES = ("animer_photo", "texte_vers_video")                 # plusieurs minutes : lancées en fond
TEXTE_PAR_DEFAUT = {"animer_photo": "<Picture 1> comes to life with gentle, natural motion; slow cinematic camera "
                                    "push-in; soft ambient sound matching the scene."}


STUDIO = ("studio", "modifier_image", "animer_photo", "texte_vers_video", "image_vers_video")


@tool("creer",
      "Crée ou retouche une image ou une vidéo SUR CE PC, sans Internet, avec la carte graphique : générer une "
      "image à partir d'une description, retoucher une photo (« sur cette photo, enlève…, change…, mets… »), "
      "montage de deux photos, échange de visage, animer une photo en vidéo. Action 'lister' donne les recettes "
      "installées et ce que chacune attend ; action 'lancer' en exécute une. Le texte décrit le résultat voulu "
      "(écris-le détaillé et en anglais pour une génération). Le résultat est enregistré et ouvert à l'écran. "
      "RETOUCHE d'une photo, PHOTO ANIMÉE, VIDÉO (de 0, 1 ou 2 photos, ou d'une vidéo déposée) : recette 'studio' "
      "— le Studio de ComfyUI choisit lui-même le bon workflow ; donne les fichiers déposés dans image/image2, "
      "video=true pour une vidéo, et lora si JB en nomme un.",
      {"action": {"type": "string", "enum": ["lister", "lancer"]},
       "recette": {"type": "string", "description": "Nom de la recette (voir lister)."},
       "texte": {"type": "string", "description": "Description de l'image voulue ou de la retouche."},
       "image": {"type": "string", "description": "Chemin de la photo de départ."},
       "image2": {"type": "string", "description": "Chemin de la seconde photo (montage, visage à reprendre)."},
       "largeur": {"type": "integer"}, "hauteur": {"type": "integer"},
       "secondes": {"type": "integer", "description": "Durée, pour une vidéo."},
       "ouvrir": {"type": "boolean", "description": "Ouvrir le résultat à l'écran (défaut oui)."},
       "video": {"type": "boolean", "description": "Studio : le résultat voulu est une vidéo."},
       "lora": {"type": "string", "description": "Studio : nom (ou morceau du nom) du LoRA demandé."},
       "moteur": {"type": "string", "description": "Studio : moteur nommé par JB (Qwen, Flux, SDXL, Wan, LTX, MiniMax…)."}},
      ["action"])
def creer(action: str, recette: str = "", texte: str = "", image: str = "", image2: str = "", largeur: int = 0,
          hauteur: int = 0, secondes: int = 0, ouvrir: bool = True, video: bool = False, lora: str = "",
          moteur: str = "") -> str:
    import requests
    from . import studio
    wanted = recette.strip().lower()
    if action == "lancer" and (wanted in STUDIO or lora or moteur) and studio.disponible():
        # retouches et vidéos : les workflows du Studio de ComfyUI, choisis comme dans sa page
        out_video = bool(video) or wanted in ("animer_photo", "texte_vers_video", "image_vers_video")
        return studio.lancer(texte, [image, image2], "video" if out_video else "", moteur, lora,
                             secondes=secondes, ouvrir=ouvrir)
    if action == "lancer" and (image or image2) and (studio.INTIME.search(studio._fold(texte))
                                                     or studio.INTIME.search(studio._fold(recette))):
        return ("ERREUR : je ne fais pas de retouche intime ni sexuelle à partir de la photo ou de la vidéo d'une "
                "vraie personne.")
    known = recipes()
    if action == "lister" or not recette:
        if not known:
            return (f"Aucune recette installée dans {recipes_dir()}. La création locale se met en place sur le PC "
                    "qui a la carte graphique (voir creation/LISEZ-MOI.md).")
        return "\n".join(f"- {name} : {r['description'] or 'sans description'} (attend : "
                         f"{', '.join(x for x in r['reperes'] if x != 'graine') or 'rien'})" for name, r in known.items())
    name = recette.strip().lower()
    if name not in known:
        return f"ERREUR : recette inconnue. Recettes installées : {', '.join(known) or 'aucune'}."
    given = {"texte": texte.strip(), "image": image.strip(), "image2": image2.strip()}
    if name == "texte_vers_video" and given["image"] and "animer_photo" in known:
        name = "animer_photo"                                   # une vidéo À PARTIR d'une photo : on l'anime
    recipe = known[name]
    if not given["texte"] and name in TEXTE_PAR_DEFAUT:
        given["texte"] = TEXTE_PAR_DEFAUT[name]                 # « anime cette photo », sans plus de détail
    missing = [m for m in recipe["reperes"] if m in given and not given[m]]
    if missing:
        return f"ERREUR : la recette « {name} » a besoin de : {', '.join(missing)}."
    from .. import ressources, services
    if not ressources.comfy_find(runtime.config):              # Comfy Desktop ouvert (8188) ou celui de Jarvis (8189)
        started_it = False
        if services.comfy_command(runtime.config) and _settings().get("demarrage", "demande"):
            started_it = services.comfy_start(runtime.config)       # lancé par Jarvis (creation.lancement)
        if not started_it:
            return (f"ERREUR : ComfyUI ne répond pas à {_url()}. Il faut qu'il soit lancé sur ce PC "
                    + ("(la commande de creation.lancement ne l'a pas fait démarrer)."
                       if services.comfy_command(runtime.config) else
                       "(pour que je le lance moi-même, mets le chemin de son lanceur dans creation.lancement de config.yaml)."))
    brain = getattr(runtime.core, "brain", None)                # la carte graphique entière pour la génération
    if ressources.settings(runtime.config)["partage"]:
        ressources.avant_generation(runtime.config, brain)
    elif hasattr(brain, "release"):
        brain.release()
    try:
        asked_s = int(secondes or 0)
        values: dict = {"texte": given["texte"], "graine": random.randint(1, 2**31 - 1),
                        "largeur": int(largeur) or int(_settings().get("largeur", 1024)),
                        "hauteur": int(hauteur) or int(_settings().get("hauteur", 1024)),
                        "secondes": min(max(asked_s or 5, 3), 12) if name in LONGUES else (asked_s or 5)}
        for key in ("image", "image2"):
            if key in recipe["reperes"]:
                values[key] = _upload(given[key])
        graph = fill(json.loads(recipe["fichier"].read_text(encoding="utf-8")), values)
    except (requests.RequestException, OSError, RuntimeError, KeyError, ValueError) as e:
        ressources.apres_generation(runtime.config)
        return f"ERREUR : {e}"
    note = (f" (durée ramenée à {values['secondes']} s, le maximum de cette recette)"
            if name in LONGUES and asked_s > values["secondes"] else "")
    if name in LONGUES and runtime.core is not None and not runtime.attendre:
        notify = runtime.notify or (lambda m: None)             # plusieurs minutes : en fond, prévenu à la fin

        def fond() -> None:
            out = _finish(graph, ouvrir)
            notify(("Vidéo prête : " + out.split(" : ", 1)[-1]) if not out.startswith("ERREUR") else
                   "La vidéo a échoué : " + out[len("ERREUR : "):])
        threading.Thread(target=fond, daemon=True, name="creer-" + name).start()
        return (f"Lancé dans ComfyUI : {name}, {values['secondes']} s de vidéo{note}. Il faut 3 à 4 minutes ; "
                "je préviens et j'ouvre la vidéo quand elle est prête. Tu peux me parler pendant ce temps.")
    return _finish(graph, ouvrir) + note


def _finish(graph: dict, ouvrir: bool) -> str:
    """Exécute le graphe rempli, enregistre et ouvre le résultat, puis rend la carte au modèle local."""
    import requests
    from .. import ressources
    started = time.time()
    try:
        files = _run(graph, int(_settings().get("delai_max", 1800)))
    except (requests.RequestException, OSError, RuntimeError, TimeoutError, KeyError, ValueError) as e:
        ressources.apres_generation(runtime.config)
        return f"ERREUR : {e}"
    ressources.apres_generation(runtime.config)                 # ComfyUI rend la carte : le modèle local y revient
    from .. import services
    services.comfy_touch()                                      # le ComfyUI de Jarvis s'arrête après 10 min sans travail
    if runtime.core is not None and hasattr(runtime.core, "warm"):
        runtime.core.warm()                                     # le modèle local revient sur la carte, prêt à répondre
    if not files:
        return "ERREUR : la recette s'est terminée sans produire de fichier (il lui manque un nœud d'enregistrement)."
    if ouvrir:
        try:
            import os
            os.startfile(str(files[0]))                         # visionneuse de Windows
        except (AttributeError, OSError):
            pass
    return (f"Créé en {time.time() - started:.0f} s : " + ", ".join(str(f) for f in files)
            + (". Ouvert à l'écran." if ouvrir else "."))
