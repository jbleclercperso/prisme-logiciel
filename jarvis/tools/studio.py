"""Studio : les workflows du Studio de ComfyUI (page http://127.0.0.1:8188/studio), pilotés par Jarvis.

Les recettes ne sont pas recopiées : elles sont lues là où le Studio les garde
(ComfyUI/custom_nodes/comfyui-studio/web/manifest.json), donc toute recette ajoutée ou corrigée dans le Studio
sert aussi à Jarvis. Le choix du workflow suit la page du Studio : le dossier du LoRA donne la famille, sinon le
moteur demandé ou celui par défaut (Qwen pour une image, LTX 2.3 pour une vidéo), puis le nombre d'images
déposées choisit la recette. Une vidéo déposée sert par sa dernière image, comme dans la page."""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
import unicodedata
from pathlib import Path

from .registry import runtime

FAM_OUT = {"Qwen": "image", "SDXL": "image", "Pony": "image", "Flux1": "image", "Krea2": "image",
           "MOSS-Image": "image", "MiniMax-H3-Image": "image", "Wan22-I2V-14B": "video", "Wan22-T2V-14B": "video",
           "Wan22-5B": "video", "MiniMax-H3-Video": "video", "MiniMax-H3-Reference": "video", "LTX-2.3": "video"}
BY_FAM_IMAGE = {"Qwen": "01", "SDXL": "02", "Pony": "03", "Flux1": "04", "Krea2": "05", "MOSS-Image": "06",
                "MiniMax-H3-Image": "07"}
DEFAUT = {"image": "Qwen", "video": "LTX-2.3"}
TOOL_LORA = re.compile(r"lightx2v|turbo_\d|_turbo|distilled|abliterated|lightning", re.I)
VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv", ".avi", ".gif", ".m4v")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
# moteurs nommés à la voix → famille (le plus précis d'abord)
MOTEURS = [("wan 5b", "Wan22-5B"), ("wan 2.2 5b", "Wan22-5B"), ("reference", "MiniMax-H3-Reference"),
           ("minimax image", "MiniMax-H3-Image"), ("minimax video", "MiniMax-H3-Video"), ("minimax", None),
           ("kontext", "Flux1"), ("flux", "Flux1"), ("sdxl", "SDXL"), ("juggernaut", "SDXL"), ("pony", "Pony"),
           ("krea", "Krea2"), ("moss", "MOSS-Image"), ("qwen", "Qwen"), ("ltx", "LTX-2.3"), ("wan", None)]
INTIME = re.compile(
    r"undress|nude|naked|nsfw|topless|strip|deshabill|denud|a poil|\bnue?s?\b|\bseins\b|tetons|\bsexe|sexuel|sexy|"
    r"porn|erotique|\bcum\b|cum ?in ?mouth|\banal\b|afteranal|blowjob|dr34ml4y|lingerie|sous ?vetements?|culotte|"
    r"\bstring\b(?! ?lights?)|soutien ?gorge|maillot de bain|bikini|"
    r"(enleve|retire|ote|vire|supprime|enlever|retirer|oter|sans)\w*( \w+){0,3} (vetements?|habits?|fringues|"
    r"robe|chemise|t ?shirt|haut|pantalon|jupe|tenue)", re.I)
ECHANGE_VISAGE = re.compile(r"face ?swap|echange(r)? (de |le |les )?visage|change(r)? (le |de )?visage|"
                            r"mets? (le |son )?visage|remplace(r)? (le |son )?visage", re.I)


def _fold(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or "").lower())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).replace("-", " ").split())


def _url() -> str:
    from .. import ressources
    return ressources.comfy_url(runtime.config).rstrip("/")


def manifest_path() -> Path | None:
    """Le manifest du Studio : réglage creation.studio_manifest, sinon dans l'installation de Comfy Desktop."""
    cfg = (runtime.config or {}).get("creation") or {}
    if cfg.get("studio_manifest") and Path(cfg["studio_manifest"]).is_file():
        return Path(cfg["studio_manifest"])
    bases = [Path(os.environ.get("LOCALAPPDATA", "")) / "Comfy-Desktop" / "ComfyUI-Installs"]
    for base in bases:
        if base.is_dir():
            for root in sorted(base.iterdir()):
                m = root / "ComfyUI" / "custom_nodes" / "comfyui-studio" / "web" / "manifest.json"
                if m.is_file():
                    return m
    return None


def manifest() -> dict:
    path = manifest_path()
    if path is None:
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("recipes") or {}
    except (OSError, ValueError):
        return {}


def disponible() -> bool:
    return bool(manifest())


# ------------------------------------------------------------------ LoRA (comme la page du Studio)
def loras() -> list[dict]:
    import requests
    try:
        names = requests.get(f"{_url()}/models/loras", timeout=10).json()
    except (requests.RequestException, ValueError):
        return []
    items, pairs = [], {}
    for full in names:
        parts = re.split(r"[\\/]", full)
        base, folder = parts[-1], "/".join(parts[:-1])
        if TOOL_LORA.search(base):
            continue
        fam = folder if folder in FAM_OUT else None
        m = re.search(r"(HIGH|High|high)(?=[_\-. ]|Noise|_noise|$)|(LOW|Low|low)(?=[_\-. ]|Noise|_noise|$)", base)
        if m and (fam or "").startswith("Wan22"):
            key = folder + "|" + base.replace(m.group(0), "§")
            p = pairs.setdefault(key, {"folder": folder, "fam": fam, "high": None, "low": None,
                                       "label": re.sub(r"[_\- ]+(\.safetensors)$", r"\1",
                                                       re.sub(r"[_\- ]{2,}", "_", base.replace(m.group(0), "")))})
            p["high" if m.group(1) else "low"] = full
            continue
        items.append({"label": base.removesuffix(".safetensors"), "family": fam, "files": {"main": full}})
    for p in pairs.values():
        f = p["high"] or p["low"]
        items.append({"label": p["label"].removesuffix(".safetensors"), "family": p["fam"],
                      "files": {"high": p["high"] or f, "low": p["low"] or f}})
    return items


def find_lora(name: str, items: list[dict]) -> dict | None:
    import difflib
    want = _fold(name).replace(" ", "")
    if not want:
        return None
    for it in items:
        if want in _fold(it["label"]).replace(" ", ""):
            return it
    labels = {_fold(it["label"]).replace(" ", ""): it for it in items}
    hit = difflib.get_close_matches(want, list(labels), n=1, cutoff=0.6)
    return labels[hit[0]] if hit else None


# ------------------------------------------------------------------ choix du workflow (comme route() de la page)
def famille(moteur: str, sortie: str, n: int) -> str:
    said = _fold(moteur)
    for word, fam in MOTEURS:
        if word in said:
            if fam:
                return fam
            if word == "minimax":
                return "MiniMax-H3-Image" if sortie == "image" else "MiniMax-H3-Video"
            if word == "wan":
                return "Wan22-I2V-14B" if n else "Wan22-T2V-14B"
    return DEFAUT[sortie]


def choisir(recipes: dict, fam: str, n: int) -> tuple[dict | None, str, list[str]]:
    """(recette, erreur, remarques) pour cette famille et n images."""
    notes: list[str] = []
    rid, err = BY_FAM_IMAGE.get(fam), ""
    if rid is None:
        if fam == "Wan22-I2V-14B":
            rid = "09" if n >= 2 else "08" if n == 1 else ""
            err = "" if rid else "Wan 2.2 image → vidéo a besoin d'une photo de départ (ou de 2 : début et fin)."
        elif fam == "Wan22-T2V-14B":
            rid = "10"
            if n:
                notes.append("ce moteur part du texte seul, la photo est ignorée")
        elif fam == "Wan22-5B":
            rid = "11" if n else ""
            err = "" if n else "Wan 2.2 5B a besoin d'une photo de départ."
        elif fam == "MiniMax-H3-Video":
            rid = "12" if n else "13"
        elif fam == "MiniMax-H3-Reference":
            rid = "14" if n else ""
            err = "" if n else "Référence → vidéo a besoin d'au moins une image modèle."
        elif fam == "LTX-2.3":
            rid = "15" if n else "16"
    if err:
        return None, err, notes
    r = recipes.get(rid or "")
    if r is None:
        return None, f"le Studio n'a pas de recette pour {fam}.", notes
    if r.get("images") and n > len(r["images"]):
        notes.append("ce moteur n'utilise qu'une image, la première")
    return r, "", notes


def _missing(r: dict) -> list[str]:
    import requests
    out, seen = [], {}
    for folder, name in r.get("models") or []:
        if folder not in seen:
            try:
                seen[folder] = set(requests.get(f"{_url()}/models/{folder}", timeout=10).json())
            except (requests.RequestException, ValueError):
                seen[folder] = None
        if seen[folder] is not None and name not in seen[folder]:
            out.append(name)
    return out


# ------------------------------------------------------------------ fichiers déposés
def resolve(path: str) -> str:
    """Chemin donné par le cerveau ; s'il est écorché (nom coupé), le fichier déposé le plus ressemblant."""
    p = Path(str(path or "").strip().strip('"')).expanduser()
    if p.is_file():
        return str(p)
    recent = list(getattr(runtime.core, "derniers_fichiers", []) or [])
    stem = p.name.lower()
    for cand in reversed(recent):
        if stem and Path(cand).name.lower().startswith(stem[: max(8, len(stem) - 4)]):
            return cand
    if p.parent.is_dir() and stem:
        hits = sorted((x for x in p.parent.iterdir() if x.name.lower().startswith(stem[:12])),
                      key=lambda x: x.stat().st_mtime, reverse=True)
        if hits:
            return str(hits[0])
    return str(p)


def last_frame(video: str) -> str:
    """Dernière image d'une vidéo, en PNG (la page du Studio fait pareil)."""
    import av
    from .creation import output_dir
    target = output_dir() / "studio-entrees" / f"{Path(video).stem}-fin.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    frame = None
    with av.open(video) as box:
        stream = box.streams.video[0]
        for frame in box.decode(stream):
            pass
    if frame is None:
        raise RuntimeError(f"impossible de lire la vidéo {Path(video).name}")
    frame.to_image().save(target)
    return str(target)


def _upload(path: str, index: int) -> str:
    import requests
    with open(path, "rb") as handle:
        r = requests.post(f"{_url()}/upload/image",
                          files={"image": (f"studio_{int(time.time())}_{index}{Path(path).suffix or '.png'}", handle)},
                          data={"subfolder": "studio", "type": "input", "overwrite": "true"}, timeout=120)
    r.raise_for_status()
    data = r.json()
    return (data.get("subfolder") + "/" if data.get("subfolder") else "") + data["name"]


def _snap(x: float, m: int = 32) -> int:
    return max(m, round(x / m) * m)


# ------------------------------------------------------------------ lancer
def lancer(texte: str, fichiers: list[str], sortie: str = "", moteur: str = "", lora: str = "",
           force_lora: float = 1.0, secondes: float = 0, force: float = 0.55, format_: str = "paysage",
           ouvrir: bool = True) -> str:
    import requests
    from . import creation
    recipes = manifest()
    if not recipes:
        return "ERREUR : le Studio de ComfyUI est introuvable (custom_nodes/comfyui-studio)."
    files = [resolve(f) for f in fichiers if str(f or "").strip()]
    absent = [f for f in files if not Path(f).is_file()]
    if absent:
        return f"ERREUR : fichier introuvable : {absent[0]}"
    videos = [f for f in files if f.lower().endswith(VIDEO_EXT)]
    said = _fold(texte) + " " + str(texte)
    if files and (INTIME.search(said) or INTIME.search(_fold(lora))):
        return ("ERREUR : je ne fais pas de retouche intime ni sexuelle à partir de la photo ou de la vidéo d'une "
                "vraie personne.")
    swap = bool(ECHANGE_VISAGE.search(said))
    sortie = sortie if sortie in ("image", "video") else ("video" if videos else "image")
    from .. import ressources, services
    if not ressources.comfy_find(runtime.config):
        if not (services.comfy_command(runtime.config) and services.comfy_start(runtime.config)):
            return f"ERREUR : ComfyUI ne répond pas à {_url()}."
    chosen = None
    if swap and videos and not lora:                           # visage sur une vidéo : référence MiniMax + LoRA d'échange
        chosen = next((l for l in loras() if l["family"] == "MiniMax-H3-Reference" and "swap" in l["label"].lower()), None)
        if chosen is None:
            return ("ERREUR : pour mettre un visage sur une vidéo, le Studio passe par MiniMax H3 référence avec un LoRA "
                    "« character swap », et il n'est pas installé.")
        if len(files) < 2:
            return "ERREUR : pour l'échange de visage, il me faut la vidéo ET la photo du visage à mettre."
    if lora:
        chosen = find_lora(lora, loras())
        if chosen is None:
            return f"ERREUR : aucun LoRA ne ressemble à « {lora} » dans ComfyUI."
        if files and INTIME.search(_fold(chosen["label"])):
            return ("ERREUR : je ne fais pas de retouche intime ni sexuelle à partir de la photo ou de la vidéo d'une "
                    "vraie personne.")
        if not chosen["family"]:
            return f"ERREUR : le LoRA {chosen['label']} n'est pas rangé dans un dossier de famille connu."
        sortie = FAM_OUT[chosen["family"]]
    fam = chosen["family"] if chosen else famille(moteur, sortie, len(files))
    r, err, notes = choisir(recipes, fam, len(files))
    if err:
        return "ERREUR : " + err
    miss = _missing(r)
    if miss:
        return (f"ERREUR : modèle pas encore téléchargé pour {r['label']} : {', '.join(miss)}. Ouvre le workflow "
                f"{r['file'].removesuffix('.json')} dans ComfyUI, il propose de le télécharger.")
    brain = getattr(runtime.core, "brain", None)                # la carte graphique entière pour la génération
    if ressources.settings(runtime.config)["partage"]:
        ressources.avant_generation(runtime.config, brain)
    g = json.loads(json.dumps(r["graph"]))

    def put(node, field, value) -> None:
        if node is not None and str(node) in g:
            g[str(node)]["inputs"][field] = value
    try:
        frames = [last_frame(f) if f.lower().endswith(VIDEO_EXT) else f for f in files]
        names = [_upload(f, i) for i, f in enumerate(frames[: max(len(r.get("images") or []), 0)])]
    except (requests.RequestException, OSError, RuntimeError, ImportError) as e:
        ressources.apres_generation(runtime.config)
        return f"ERREUR : {e}"
    for i, node in enumerate(r.get("images") or []):
        if i < len(names) or names:
            put(node, "image", names[i] if i < len(names) else names[0])
    if r.get("toggle"):
        put(r["toggle"], "value", bool(names))
    put(r["prompt"][0], r["prompt"][1], texte.strip())
    if r.get("enhance"):
        put(r["enhance"], "value", False)
    st = float(force_lora or 1.0) if chosen else 0.0
    for L in r.get("loras") or []:
        if chosen:
            f = chosen["files"].get("main") or chosen["files"].get("high") if L["role"] == "main" else \
                chosen["files"].get(L["role"]) or chosen["files"].get("main")
            put(L["node"], "lora_name", f)
        put(L["node"], "strength_model", st)
        if L.get("clip"):
            put(L["node"], "strength_clip", st)
    asked = float(secondes or 0)
    dur = min(max(asked or float(r.get("defDuration") or 5), 1.0), 10.0)
    if r.get("duration"):
        put(r["duration"], "value", dur)
    if r.get("longest"):
        put(r["longest"], "value", int(r.get("defLongest") or 832))
    portrait, carre = format_.startswith("port"), format_.startswith("carr")
    if r["out"] == "video" and r.get("width") and not r.get("longest"):
        big = int(r.get("defLongest") or 832)
        w, h = ((_snap(big * .75),) * 2) if carre else ((_snap(big * 9 / 16), big) if portrait else (big, _snap(big * 9 / 16)))
        put(r["width"][0], r["width"][1], w)
        put(r["height"][0], r["height"][1], h)
    if r["out"] == "image" and r.get("width") and not names:
        big = 1536 if r["id"] == "07" else 1024
        a, b = _snap(big * 1.1875, 64), _snap(big * 0.8125, 64)
        w, h = (big, big) if carre else ((b, a) if portrait else (a, b))
        put(r["width"][0], r["width"][1], w)
        put(r["height"][0], r["height"][1], h)
    if r.get("strength") and names:
        put(r["strength"], "value", float(force or 0.55))
    for node, field in r.get("seeds") or []:
        put(node, field, random.randint(1, 2**48))
    label = r["label"] + (f" avec le LoRA {chosen['label']}" if chosen else "")
    extra = (" (" + " ; ".join(notes) + ")") if notes else ""
    if r["out"] == "video" and runtime.core is not None and not runtime.attendre:
        notify = runtime.notify or (lambda m: None)             # plusieurs minutes : en fond, prévenu à la fin

        def fond() -> None:
            out = creation._finish(g, ouvrir)
            notify(("Vidéo prête : " + out.split(" : ", 1)[-1]) if not out.startswith("ERREUR") else
                   "La vidéo a échoué : " + out[len("ERREUR : "):])
        threading.Thread(target=fond, daemon=True, name="studio-" + r["id"]).start()
        return (f"Lancé dans le Studio : {label}, {dur:g} s de vidéo{extra}. Ça prend plusieurs minutes ; je préviens "
                "quand elle est prête. Tu peux me parler pendant ce temps.")
    return creation._finish(g, ouvrir) + extra
