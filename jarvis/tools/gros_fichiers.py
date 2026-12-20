"""Les plus gros fichiers du PC, affichés en artefact (taille, part du disque, dossier, type), sans le modèle.

Parcours de tous les disques fixes (≈ 18 s pour 414 000 fichiers sur le PC de JB le 19/12), résultat gardé
30 minutes. Les fichiers système (pagefile.sys, hiberfil.sys…) sont mis de côté et signalés : on ne les efface
pas soi-même. Les blobs d'Ollama reçoivent le nom du modèle qu'ils contiennent."""
from __future__ import annotations

import heapq
import json
import os
import shutil
import string
import threading
import time
from pathlib import Path

from .. import artefacts
from .registry import tool

SYSTEME = {"pagefile.sys", "hiberfil.sys", "swapfile.sys", "memory.dmp"}
SAUTER = {"windows", "$recycle.bin", "system volume information", "$sysreset", "$winreagent", "recovery"}
GARDE_S = 30 * 60
DUREE_MAX = 60.0

_cache: dict = {}
_lock = threading.Lock()

CATEGORIES = [
    ("modele", (".safetensors", ".gguf", ".ckpt", ".pt", ".pth", ".bin", ".onnx", ".sft")),
    ("video", (".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".wmv", ".ts")),
    ("archive", (".zip", ".7z", ".rar", ".tar", ".gz", ".xz", ".cab", ".msi", ".exe")),
    ("disque", (".vhdx", ".vhd", ".iso", ".img", ".vmdk", ".qcow2", ".wim", ".esd")),
    ("image", (".png", ".jpg", ".jpeg", ".psd", ".tif", ".tiff", ".raw", ".exr")),
    ("jeu", (".pak", ".ucas", ".utoc", ".vpk", ".bundle", ".forge")),
]


def _disques() -> list[str]:
    if os.name != "nt":
        return ["/"]
    out = []
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            root = f"{letter}:\\"
            if mask >> i & 1 and ctypes.windll.kernel32.GetDriveTypeW(root) == 3:      # 3 = disque fixe
                out.append(root)
    except Exception:
        out = ["C:\\"]
    return out or ["C:\\"]


def _modeles_ollama() -> dict[str, str]:
    """sha256-… → nom du modèle Ollama (lu dans ses manifestes)."""
    base = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")
    names: dict[str, str] = {}
    for m in (base / "manifests").rglob("*"):
        if not m.is_file():
            continue
        try:
            data = json.loads(m.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        parts = m.relative_to(base / "manifests").parts           # registre / espace / modèle / étiquette
        label = "/".join(parts[-3:-1]).removeprefix("library/") + ":" + parts[-1]
        for layer in data.get("layers") or []:
            if str(layer.get("mediaType", "")).endswith(".model"):
                names[str(layer.get("digest", "")).replace(":", "-")] = label
    return names


def categorie(chemin: str) -> str:
    low = chemin.lower()
    if "\\.ollama\\models\\blobs\\" in low or "/.ollama/models/blobs/" in low:
        return "modele"
    ext = os.path.splitext(low)[1]
    for cat, exts in CATEGORIES:
        if ext in exts:
            return cat
    return "autre"


def parcourir(racines: list[str], nombre: int = 5, duree_max: float = DUREE_MAX) -> dict:
    """Les `nombre` plus gros fichiers sous ces racines (tas de taille fixe : peu de mémoire)."""
    t0, n, tas, systeme, partiel = time.time(), 0, [], [], False
    propres: dict = {}                  # dossier -> octets de ses propres fichiers (pour les plus gros dossiers)
    for racine in racines:
        pile = [racine]
        while pile:
            if time.time() - t0 > duree_max:
                partiel = True
                break
            d = pile.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                if not (d.rstrip("\\/") == racine.rstrip("\\/") and e.name.lower() in SAUTER):
                                    pile.append(e.path)
                            elif e.is_file(follow_symlinks=False):
                                n += 1
                                s = e.stat(follow_symlinks=False).st_size
                                propres[d] = propres.get(d, 0) + s
                                if e.name.lower() in SYSTEME:
                                    systeme.append((s, e.path))
                                elif len(tas) < nombre:
                                    heapq.heappush(tas, (s, e.path))
                                elif s > tas[0][0]:
                                    heapq.heapreplace(tas, (s, e.path))
                        except OSError:
                            pass
            except OSError:
                pass
    return {"fichiers": sorted(tas, reverse=True), "systeme": sorted(systeme, reverse=True), "vus": n,
            "duree": time.time() - t0, "partiel": partiel, "quand": time.time(), "propres": propres}


def parcourir_tout(racines: list[str], nombre: int) -> dict:
    """Un fil par disque (des disques différents se lisent en même temps), résultats fusionnés."""
    if len(racines) == 1:
        return parcourir(racines, nombre)
    parts: list[dict] = []
    fils = [threading.Thread(target=lambda r=r: parts.append(parcourir([r], nombre)), daemon=True) for r in racines]
    t0 = time.time()
    for f in fils:
        f.start()
    for f in fils:
        f.join(DUREE_MAX + 5)
    tous = sorted((x for p in parts for x in p["fichiers"]), reverse=True)[:nombre]
    return {"fichiers": tous, "systeme": sorted((x for p in parts for x in p["systeme"]), reverse=True),
            "vus": sum(p["vus"] for p in parts), "duree": time.time() - t0,
            "propres": {k: v for p in parts for k, v in (p.get("propres") or {}).items()},
            "partiel": any(p["partiel"] for p in parts) or len(parts) < len(racines), "quand": time.time()}


def resultat(nombre: int = 5, chemin: str = "tout", frais: bool = False) -> dict:
    racines = _disques() if chemin in ("", "tout", "pc", "ordinateur") else [str(Path(chemin))]
    cle = (tuple(racines), max(nombre, 10))
    got = _cache.get(cle)
    if got is not None and not frais and time.time() - got["quand"] > GARDE_S \
            and time.time() - got["quand"] < 12 * 3600 and not _lock.locked():
        # réponse tout de suite avec le parcours d'avant (vitesse 0.44), le nouveau se fait en fond
        threading.Thread(target=lambda: resultat(nombre, chemin, frais=True), daemon=True, name="gros-fichiers").start()
        return {**got, "racines": racines, "fichiers": got["fichiers"][:nombre]}
    with _lock:
        got = _cache.get(cle)
        if got is None or frais or time.time() - got["quand"] > GARDE_S:
            got = _cache[cle] = parcourir_tout(racines, max(nombre, 10))
    return {**got, "racines": racines, "fichiers": got["fichiers"][:nombre]}


CONTENEURS = {"users", "appdata", "local", "roaming", "locallow", "program files", "program files (x86)", "programdata"}


def gros_dossiers(r: dict, nombre: int = 5) -> list[tuple[int, str]]:
    """Les dossiers qui pèsent le plus, sans doublon parent/enfant : on descend dans un dossier tant qu'un seul
    sous-dossier en fait l'essentiel (≥ 60 %), et toujours dans les conteneurs (Users, AppData, Program Files…)
    et la maison, pour nommer des dossiers parlants (« Comfy-Desktop », « Téléchargements »)."""
    propres = r.get("propres") or {}
    total: dict = {}
    enfants: dict = {}
    racines = {x.rstrip("\\/").lower() for x in r.get("racines") or []}
    for d, s in propres.items():
        p = d.rstrip("\\/")
        while True:
            total[p] = total.get(p, 0) + s
            parent = os.path.dirname(p)
            if not parent or parent == p or p.lower() in racines:
                break
            enfants.setdefault(parent.rstrip("\\/"), set()).add(p)
            p = parent.rstrip("\\/")
    maison = str(Path.home()).lower()
    tas = [(-total.get(x.rstrip("\\/"), 0), x.rstrip("\\/")) for x in r.get("racines") or []]
    heapq.heapify(tas)
    out: list[tuple[int, str]] = []
    while tas and len(out) < nombre:
        moins, p = heapq.heappop(tas)
        taille, kids = -moins, enfants.get(p, set())
        gros = max((total.get(k, 0) for k in kids), default=0)
        low = p.lower()
        creuser = kids and (low in racines or os.path.basename(low) in CONTENEURS or maison.startswith(low)
                            or gros >= 0.6 * taille)
        if creuser:
            for k in kids:
                heapq.heappush(tas, (-total.get(k, 0), k))
            reste = taille - sum(total.get(k, 0) for k in kids)       # ses propres fichiers
            if reste >= 0.6 * taille and low not in racines:
                out.append((taille, p))
        elif taille > 0:
            out.append((taille, p))
    return out


@tool("plus_gros_dossiers",
      "Trouve les dossiers qui prennent le plus de place sur le PC et les AFFICHE dans la fenêtre d'aperçu. "
      "Pour « mes plus gros dossiers », « les dossiers les plus volumineux ». Ensuite, une phrase seulement.",
      {"nombre": {"type": "integer", "description": "Combien de dossiers (défaut 5)."}})
def plus_gros_dossiers(nombre: int = 5) -> str:
    nombre = max(1, min(int(nombre or 5), 25))
    ident = f"dossiers-{time.time():.0f}"
    deja = any(time.time() - v["quand"] < GARDE_S and v.get("propres") for v in _cache.values())
    if not deja:
        artefacts.montrer("attente", f"Les {nombre} plus gros dossiers",
                          {"message": "Je parcours les disques… (vingt secondes environ)"}, ident=ident)
    r = resultat(nombre)
    if not r.get("propres"):
        r = resultat(nombre, frais=True)
    top = gros_dossiers(r, nombre)
    if not top:
        return "ERREUR : aucun dossier lisible."
    d = donnees({**r, "fichiers": top, "systeme": []})
    tot = sum(x["octets"] for x in d["items"]) or 1
    for x in d["items"]:
        x["categorie"] = "dossier"
        x["nom"] = os.path.basename(x["chemin"]) or x["chemin"]
        x["part"] = round(100 * x["octets"] / tot, 1)                 # part du total de ces dossiers (barres)
        x["part_txt"] = artefacts.pct(x["part"])
    sous = f"{r['vus']:,} fichiers parcourus en {r['duree']:.0f} s".replace(",", " ")
    shown = artefacts.montrer("dossiers", f"Les {len(d['items'])} plus gros dossiers", d, sous_titre=sous, ident=ident)
    a = d["items"][0]
    lignes = [f"Le plus gros : {a['nom']}, {a['taille_txt']}. Le détail est dans la fenêtre.", "[détail]", f"Fiche {shown}."]
    lignes += [f"- {x['nom']} : {x['taille_txt']} ({x['pct_txt']} du disque) — {x['dossier']}" for x in d["items"]]
    return "\n".join(lignes)


def prechauffer(delai: float = 90.0) -> None:
    """En fond, peu après le lancement : la première question « mes plus gros fichiers » répond tout de suite."""
    def run() -> None:
        time.sleep(delai)
        try:
            resultat(5)
        except Exception as e:
            print(f"[gros fichiers] parcours de fond : {type(e).__name__}: {e}")
    threading.Thread(target=run, daemon=True, name="gros-fichiers").start()


def donnees(r: dict) -> dict:
    """Données de l'artefact « fichiers » (voir artefacts.html, RENDUS.fichiers)."""
    blobs = _modeles_ollama() if any(categorie(p) == "modele" and "blobs" in p.lower() for _, p in r["fichiers"]) else {}
    disques = {}
    for root in r["racines"]:
        try:
            disques[root] = shutil.disk_usage(root)
        except OSError:
            pass
    total_disque = sum(u.total for u in disques.values()) or 1
    libre = sum(u.free for u in disques.values())
    items = []
    for s, p in r["fichiers"]:
        nom = os.path.basename(p)
        if os.path.basename(p) in blobs:
            nom = f"Modèle Ollama {blobs[nom]}"
        root = next((d for d in disques if p.upper().startswith(d.upper())), None)
        part = s / (disques[root].total if root else total_disque) * 100
        items.append({"nom": nom, "dossier": os.path.dirname(p), "chemin": p, "octets": s, "taille_txt": artefacts.taille(s),
                      "pct_disque": part, "pct_txt": artefacts.pct(part), "categorie": categorie(p)})
    total = sum(x["octets"] for x in items)
    notes = []
    if r["systeme"]:
        s, p = r["systeme"][0]
        notes.append(f"Hors classement : {os.path.basename(p)} ({artefacts.taille(s)}, fichier de Windows).")
    if r["partiel"]:
        notes.append(f"Parcours arrêté au bout de {DUREE_MAX:.0f} s : d'autres gros fichiers peuvent manquer.")
    return {"items": items, "total_octets": total, "total_txt": artefacts.taille(total),
            "pct_disque": total / total_disque * 100, "pct_disque_txt": artefacts.pct(total / total_disque * 100),
            "disque": " ".join(d.rstrip("\\") for d in disques), "libre_txt": artefacts.taille(libre),
            "occupe_pct": (1 - libre / total_disque) * 100, "note": " ".join(notes),
            "part_occupe": total / max(1, total_disque - libre) * 100,
            "part_occupe_txt": artefacts.pct(total / max(1, total_disque - libre) * 100)}


@tool("plus_gros_fichiers",
      "Trouve les plus gros fichiers du PC (tous les disques, ou un dossier) et les AFFICHE dans la fenêtre "
      "d'aperçu : taille, part du disque, dossier, type. Pour « mes plus gros fichiers », « qu'est-ce qui "
      "prend de la place sur mon disque ». Ensuite, dis seulement une phrase (le plus gros) : la fiche montre le reste.",
      {"nombre": {"type": "integer", "description": "Combien de fichiers (défaut 5)."},
       "chemin": {"type": "string", "description": "Dossier à parcourir ; « tout » (défaut) = tous les disques."}})
def plus_gros_fichiers(nombre: int = 5, chemin: str = "tout") -> str:
    nombre = max(1, min(int(nombre or 5), 25))
    ident = f"gros-{time.time():.0f}"
    deja = any(time.time() - v["quand"] < GARDE_S for v in _cache.values())
    if not deja:
        artefacts.montrer("attente", f"Les {nombre} plus gros fichiers", {"message": "Je parcours les disques… (vingt secondes environ)"},
                          ident=ident)
    r = resultat(nombre, chemin)
    if not r["fichiers"]:
        return f"ERREUR : aucun fichier lisible sous {', '.join(r['racines'])}."
    d = donnees(r)
    sous = f"{r['vus']:,} fichiers parcourus en {r['duree']:.0f} s".replace(",", " ")
    shown = artefacts.montrer("fichiers", f"Les {len(d['items'])} plus gros fichiers", d, sous_titre=sous, ident=ident)
    top = d["items"][0]
    lignes = [f"Le plus gros : {top['nom']}, {top['taille_txt']}. Ces {len(d['items'])} fichiers font {d['total_txt']}, "
              f"{d['pct_disque_txt']} du disque. Le détail est dans la fenêtre.",
              "[détail]", f"Fiche {shown}."]
    lignes += [f"- {x['nom']} : {x['taille_txt']} ({x['pct_txt']} du disque) — {x['dossier']}" for x in d["items"]]
    if d["note"]:
        lignes.append(d["note"])
    return "\n".join(lignes)
