"""Vérifier une page Civitai AVANT de télécharger : type de fichier, dossier où le ranger, et pour un workflow,
les nœuds et modèles déjà présents dans ComfyUI, ceux à installer et ceux dont le code a disparu.

Clé Civitai facultative (certains auteurs réservent le téléchargement aux comptes) : config.json,
"civitai": {"cle": "..."}, ou variable d'environnement CIVITAI_TOKEN."""
import io
import json
import os
import re
import struct
import time
import zipfile
import zlib
from pathlib import Path

import requests

from .registry import runtime, tool

API = "https://civitai.com/api/v1"
CARTE_URL = "https://raw.githubusercontent.com/ltdrdata/ComfyUI-Manager/main/extension-node-map.json"
REGISTRE = "https://api.comfy.org/nodes/"
DOSSIERS = {"LORA": "loras", "LoCon": "loras", "DoRA": "loras", "Checkpoint": "checkpoints", "Upscaler": "upscale_models",
            "VAE": "vae", "Controlnet": "controlnet", "TextualInversion": "embeddings", "Hypernetwork": "hypernetworks",
            "MotionModule": "animatediff_models"}
NOEUDS_INTERFACE = {"Reroute", "Note", "MarkdownNote", "PrimitiveNode", "PrimitiveString", "PrimitiveInt"}
INTERFACE_SEULE = {"(rgthree)": "rgthree-comfy", "GetNode": "comfyui-kjnodes", "SetNode": "comfyui-kjnodes",
                   "(pysssss)": "comfyui-custom-scripts"}
EXT_MODELES = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf", ".sft", ".onnx")


def _comfy() -> str:
    c = runtime.config.get("creation") or {}
    return str(c.get("comfyui_url") or "http://127.0.0.1:8188").rstrip("/")


def _cle() -> str:
    return str((runtime.config.get("civitai") or {}).get("cle") or os.environ.get("CIVITAI_TOKEN") or "")


def _custom_nodes() -> Path:
    c = runtime.config.get("creation") or {}
    return Path(c.get("custom_nodes") or Path.home() / "AppData/Local/Comfy-Desktop/ComfyUI-Installs/ComfyUI/ComfyUI/custom_nodes")


def _modeles_dir() -> Path:
    c = runtime.config.get("creation") or {}
    return Path(c.get("modeles") or Path.home() / "AppData/Local/Comfy-Desktop/ComfyUI-Shared/models")


def _workflows_dir() -> Path:
    c = runtime.config.get("creation") or {}
    return Path(c.get("workflows") or Path.home() / "AppData/Local/Comfy-Desktop/ComfyUI-Installs/ComfyUI/ComfyUI/user/default/workflows")


def _taille(ko) -> str:
    ko = float(ko or 0)
    return f"{ko / 1048576:.1f} Go" if ko > 1048576 else f"{ko / 1024:.0f} Mo"


def _telecharger(url: str, cible: Path) -> str:
    """Téléchargement en flux vers un .part, renommé à la fin (rien de cassé si on coupe)."""
    entetes = {"Authorization": f"Bearer {_cle()}"} if _cle() else {}
    part = cible.with_name(cible.name + ".part")
    cible.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, headers=entetes, stream=True, timeout=60) as r:
        if r.status_code in (401, 403):
            return "refus"
        r.raise_for_status()
        with open(part, "wb") as f:
            for bloc in r.iter_content(1 << 20):
                f.write(bloc)
    part.replace(cible)
    return "ok"


def _carte() -> dict:
    """Nom de nœud -> adresse GitHub du paquet (liste tenue par ComfyUI-Manager), gardée 7 jours."""
    try:
        from .. import config as _config
        cache = Path(_config.ROOT) / "data" / "carte_noeuds.json"
    except Exception:
        cache = Path.home() / ".carte_noeuds.json"
    if not cache.is_file() or time.time() - cache.stat().st_mtime > 7 * 86400:
        try:
            r = requests.get(CARTE_URL, timeout=60)
            r.raise_for_status()
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(r.content)
        except requests.RequestException:
            if not cache.is_file():
                return {}
    brut = json.loads(cache.read_text(encoding="utf-8"))
    inverse = {}
    for depot, infos in brut.items():
        for nom in (infos[0] if infos else []):
            inverse.setdefault(nom, depot)
    return inverse


def _png_workflow(data: bytes):
    """Workflow caché dans une image PNG faite avec ComfyUI."""
    if not data.startswith(b"\x89PNG"):
        return None
    i = 8
    while i + 8 <= len(data):
        n, kind = struct.unpack(">I4s", data[i:i + 8])
        corps = data[i + 8:i + 8 + n]
        i += 12 + n
        if kind == b"tEXt" and b"\0" in corps:
            cle, val = corps.split(b"\0", 1)
        elif kind == b"iTXt" and b"\0" in corps:
            cle, reste = corps.split(b"\0", 1)
            comp, reste = reste[0], reste[2:]
            val = reste.split(b"\0", 2)[-1]
            val = zlib.decompress(val) if comp else val
        else:
            continue
        if cle in (b"workflow", b"prompt"):
            try:
                return json.loads(val.decode("utf-8", "replace"))
            except ValueError:
                pass
    return None


def _workflows(data: bytes, nom: str) -> list:
    """Workflows contenus dans un fichier téléchargé (json, zip, png)."""
    out = []
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if n.lower().endswith((".json", ".png")) and z.getinfo(n).file_size < 30_000_000:
                    out += [(Path(n).name, w) for _, w in _workflows(z.read(n), n)]
        return out
    w = _png_workflow(data)
    if w is None:
        try:
            w = json.loads(data.decode("utf-8-sig"))
        except ValueError:
            return []
    return [(nom, w)] if isinstance(w, dict) else []


def _lire(wf: dict):
    """(types de nœuds -> infos paquet, noms de modèles cités) d'un workflow, format interface ou API."""
    types, modeles = {}, set()

    def note_modele(v):
        if isinstance(v, str) and v.lower().endswith(EXT_MODELES):
            modeles.add(re.split(r"[\\/]", v)[-1])

    if "nodes" in wf:
        sous = {s.get("id") for s in (wf.get("definitions") or {}).get("subgraphs", [])}
        listes = [wf["nodes"]] + [s.get("nodes", []) for s in (wf.get("definitions") or {}).get("subgraphs", [])]
        for liste in listes:
            for n in liste:
                t = n.get("type")
                if not isinstance(t, str) or t in sous or t in NOEUDS_INTERFACE:
                    continue
                p = n.get("properties") or {}
                types.setdefault(t, p.get("cnr_id") or p.get("aux_id"))
                for v in (n.get("widgets_values") or []) if isinstance(n.get("widgets_values"), list) else []:
                    note_modele(v)
    else:                                                       # format API
        for n in wf.values():
            if isinstance(n, dict) and "class_type" in n:
                types.setdefault(n["class_type"], None)
                for v in (n.get("inputs") or {}).values():
                    note_modele(v)
    return types, modeles


def _paquet(nom_noeud: str, indice, carte: dict) -> dict:
    """Où trouver le code d'un nœud manquant, et s'il existe encore."""
    depot = carte.get(nom_noeud)
    ident = indice if indice and indice != "comfy-core" else None
    for fin, paquet in INTERFACE_SEULE.items():                 # nœuds d'affichage seulement, absents d'object_info
        if not ident and not depot and (nom_noeud.endswith(fin) or nom_noeud == fin):
            ident = paquet
    if ident and "/" in ident:                                  # aux_id = auteur/depot GitHub
        depot, ident = depot or f"https://github.com/{ident}", None
    nom = ident or (depot.rstrip("/").split("/")[-1] if depot else None)
    if not nom:
        return {"nom": nom_noeud, "etat": "inconnu"}
    try:
        r = requests.get(REGISTRE + nom.lower(), timeout=20)
        if r.status_code == 200:
            return {"nom": r.json().get("id", nom), "etat": "catalogue"}
    except requests.RequestException:
        pass
    if depot:
        try:
            r = requests.head(depot, timeout=20, allow_redirects=True)
            return {"nom": nom, "etat": "mort" if r.status_code == 404 else "github", "depot": depot}
        except requests.RequestException:
            return {"nom": nom, "etat": "github", "depot": depot}
    return {"nom": nom, "etat": "inconnu"}


def _installe(nom: str, charges: set) -> str:
    """'ok' si le paquet tourne dans ComfyUI, 'panne' s'il est là mais ne se charge pas, '' sinon."""
    n = nom.lower()
    if n in charges:
        return "ok"
    try:
        if any(d.name.lower() == n for d in _custom_nodes().iterdir() if d.is_dir()):
            return "panne"
    except OSError:
        pass
    return ""


def verifier(lien: str, tout: bool = False):
    """Renvoie (rapport, installation) ; installation = None ou (question, fonction qui installe)."""
    m = re.search(r"/models/(\d+)", lien)
    if not m:
        return "ERREUR : ce n'est pas un lien de page Civitai (il faut https://civitai.com/models/…).", None
    version = re.search(r"modelVersionId=(\d+)", lien)
    r = requests.get(f"{API}/models/{m.group(1)}", timeout=30)
    if r.status_code != 200:
        return f"ERREUR : Civitai ne trouve pas cette page ({r.status_code}).", None
    page = r.json()
    versions = page.get("modelVersions") or []
    v = next((x for x in versions if version and str(x.get("id")) == version.group(1)), versions[0] if versions else {})
    sorte, base = page.get("type", "?"), v.get("baseModel", "?")
    lignes = [f"« {page.get('name', '?')} » — type {sorte}, pour {base}, version « {v.get('name', '?')} »."]

    if sorte != "Workflows":
        dossier = DOSSIERS.get(sorte)
        lignes.append(f"Ce n'est pas un workflow mais un modèle : à ranger dans models\\{dossier}." if dossier else
                      "Ce n'est pas un workflow : regarde la description pour savoir où le ranger.")
        if sorte in ("LORA", "LoCon", "DoRA"):
            lignes.append(f"Un LoRA ne marche qu'avec le modèle de base indiqué ({base}).")
        if not dossier:
            return "\n".join(lignes), None
        choix = [x for x in versions if x.get("baseModel") == base] if tout else [v]
        if tout:
            autres = len(versions) - len(choix)
            lignes.append(f"Pack : {len(versions)} versions, dont {len(choix)} pour {base}"
                          + (f" ({autres} pour d'autres modèles de base, laissées de côté)." if autres else "."))
        a_prendre = []
        for x in choix:
            fichiers = [f for f in x.get("files", []) if f.get("type") == "Model"] or x.get("files", [])
            f = next((y for y in fichiers if y.get("primary")), fichiers[0] if fichiers else None)
            if not f:
                continue
            cible = _modeles_dir() / dossier / f["name"]
            mots = ", ".join(w.strip() for w in (x.get("trainedWords") or []) if w.strip())
            etat = "déjà chez toi" if cible.exists() else _taille(f.get("sizeKB"))
            lignes.append(f"- {x.get('name', '?')} : {f['name']} ({etat})" + (f" — mots déclencheurs : {mots}" if mots else ""))
            if not cible.exists():
                a_prendre.append((f, cible, mots))
        if len(versions) > 1 and not tout:
            lignes.append(f"(La page a {len(versions)} versions : dis « tout le pack » pour les prendre toutes.)")
        if not a_prendre:
            return "\n".join(lignes), None

        def installer():
            faits, refus = [], 0
            for f, cible, mots in a_prendre:
                if _telecharger(f["downloadUrl"], cible) == "refus":
                    refus += 1
                    continue
                if mots:                                        # pense-bête à côté du fichier
                    cible.with_suffix(".txt").write_text(f"Mots déclencheurs : {mots}\n", encoding="utf-8")
                faits.append(cible.name)
            texte = f"Installé dans models\\{dossier} : {len(faits)} fichier(s)." if faits else "Rien installé."
            if refus:
                texte += f" {refus} réservé(s) aux comptes Civitai : il faut une clé Civitai."
            return texte + (" Redémarre ComfyUI pour les voir dans la liste." if faits else "")
        total = sum(float(f.get("sizeKB") or 0) for f, _, _ in a_prendre)
        quoi = a_prendre[0][0]["name"] if len(a_prendre) == 1 else f"{len(a_prendre)} fichiers"
        return "\n".join(lignes), (f"Je télécharge {quoi} ({_taille(total)}) dans models\\{dossier} ?", installer)

    # --- Workflow : récupérer le(s) fichier(s) sans rien installer
    entetes = {"Authorization": f"Bearer {_cle()}"} if _cle() else {}
    trouves, refus = [], False
    for f in v.get("files", []):
        if (f.get("sizeKB") or 0) > 50_000:
            continue
        rep = requests.get(f["downloadUrl"], headers=entetes, timeout=90)
        if rep.status_code in (401, 403):
            refus = True
            continue
        if rep.ok:
            trouves += _workflows(rep.content, f.get("name", "workflow"))
    if not trouves:
        if refus:
            lignes.append("L'auteur réserve le téléchargement aux comptes Civitai : sans clé Civitai, je ne peux pas lire "
                          "le workflow. Voici seulement ce que dit la page :")
        else:
            lignes.append("Je n'ai trouvé aucun workflow lisible dans les fichiers. Voici ce que dit la page :")
        liens = sorted(set(re.findall(r"https://github\.com/[\w.-]+/[\w.-]+", page.get("description") or "")))
        for l in liens[:15]:
            try:
                etat = "N'EXISTE PLUS" if requests.head(l, timeout=20, allow_redirects=True).status_code == 404 else "existe"
            except requests.RequestException:
                etat = "injoignable"
            lignes.append(f"- {l} : {etat}")
        if not liens:
            lignes.append("- aucun lien de nœud cité dans la description.")
        return "\n".join(lignes), None

    # --- Comparer avec ComfyUI
    try:
        info = requests.get(f"{_comfy()}/object_info", timeout=60).json()
    except requests.RequestException:
        return "\n".join(lignes + ["ComfyUI n'est pas lancé : je ne peux pas comparer avec ce que tu as. Lance-le et redemande."]), None
    charges = {str(d.get("python_module", "")).split(".", 1)[-1].lower() for d in info.values()
               if str(d.get("python_module", "")).startswith("custom_nodes.")}
    presents = set()
    try:
        for dossier in requests.get(f"{_comfy()}/models", timeout=20).json():
            if dossier not in ("custom_nodes", "configs", "datasets"):
                presents |= {re.split(r"[\\/]", x)[-1] for x in requests.get(f"{_comfy()}/models/{dossier}", timeout=20).json()}
    except (requests.RequestException, ValueError):
        pass
    carte, a_faire = None, False
    for nom_wf, wf in trouves[:6]:
        types, modeles = _lire(wf)
        manquants = {t: i for t, i in types.items() if t not in info}
        groupes = {}
        if manquants:
            carte = carte if carte is not None else _carte()
            for t, i in manquants.items():
                p = _paquet(t, i, carte)
                etat = _installe(p["nom"], charges) if p["etat"] != "inconnu" else ""
                if etat == "ok":
                    continue                                    # nœud d'interface d'un paquet déjà installé
                cle = (p["nom"], "panne" if etat == "panne" else p["etat"])
                groupes.setdefault(cle, []).append(t)
        lignes.append(f"\nWorkflow {nom_wf} : {len(types) - sum(len(x) for x in groupes.values())} nœuds sur {len(types)} déjà là.")
        textes = {"catalogue": "à installer, se trouve dans « Gérer les extensions »",
                  "github": "à installer, seulement sur GitHub (je peux l'installer pour toi)",
                  "mort": "CODE DISPARU, impossible à installer : le workflow ne marchera pas tel quel",
                  "panne": "déjà installé mais en panne dans ComfyUI",
                  "inconnu": "introuvable dans les catalogues"}
        for (nom, etat), ts in sorted(groupes.items(), key=lambda x: x[0][1] != "mort"):
            lignes.append(f"- {nom} : {textes[etat]} ({', '.join(ts[:4])}{'…' if len(ts) > 4 else ''})")
        absents = sorted(x for x in modeles if x not in presents)
        if absents:
            lignes.append(f"- Modèles à télécharger : {', '.join(absents[:10])}{'…' if len(absents) > 10 else ''}")
        if not groupes and not absents:
            lignes.append("- Tout est déjà là : il devrait marcher directement.")
        a_faire = a_faire or bool(groupes or absents)

    def installer():
        dossier = _workflows_dir()
        dossier.mkdir(parents=True, exist_ok=True)
        noms = []
        for nom_wf, wf in trouves[:6]:
            nom = re.sub(r'[<>:"/\\|?*]', "_", Path(nom_wf).stem) + ".json"
            (dossier / nom).write_text(json.dumps(wf, ensure_ascii=False, indent=1), encoding="utf-8")
            noms.append(nom)
        return (f"Workflow rangé dans ComfyUI : {', '.join(noms)}. Ouvre-le par le menu des flux de travail"
                + (" ; installe d'abord ce qui manque (liste ci-dessus)." if a_faire else "."))
    question = "Je range ce workflow dans ComfyUI" + (" (il manque encore des choses, voir la liste)" if a_faire else "") + " ?"
    return "\n".join(lignes), (question, installer)


@tool("verifier_workflow",
      "Vérifie une page Civitai (lien civitai.com ou civitai.red /models/...) AVANT de télécharger : type de fichier, dossier "
      "où le ranger, et pour un workflow les nœuds et modèles déjà présents dans ComfyUI, à installer ou disparus. "
      "Propose ensuite de le télécharger et de le ranger au bon endroit. À utiliser dès que JB donne un lien Civitai.",
      {"lien": {"type": "string", "description": "Adresse de la page Civitai."},
       "tout": {"type": "boolean", "description": "true si JB veut toutes les versions de la page (« tout le pack »)."}},
      ["lien"])
def verifier_workflow(lien: str, tout: bool = False) -> str:
    try:
        rapport, installation = verifier(lien, bool(tout))
        core = runtime.core
        if core is not None and not rapport.startswith("ERREUR"):
            core.emit("jarvis", rapport)                        # le petit modèle résume trop : on montre tout
        if installation:
            question, installer = installation
            if runtime.confirm(question):
                rapport += "\n" + installer()
            else:
                rapport += "\n(Rien installé.)"
        if core is not None and not rapport.startswith("ERREUR"):
            return rapport + "\n[Ce rapport est déjà affiché en entier à JB : réponds seulement par une phrase courte.]"
        return rapport
    except requests.RequestException as e:
        return f"ERREUR : Civitai ou ComfyUI ne répond pas ({e.__class__.__name__})."
