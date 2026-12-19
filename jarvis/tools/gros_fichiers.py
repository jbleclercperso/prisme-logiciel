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
            "duree": time.time() - t0, "partiel": partiel, "quand": time.time()}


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
            "partiel": any(p["partiel"] for p in parts) or len(parts) < len(racines), "quand": time.time()}


def resultat(nombre: int = 5, chemin: str = "tout", frais: bool = False) -> dict:
    racines = _disques() if chemin in ("", "tout", "pc", "ordinateur") else [str(Path(chemin))]
    cle = (tuple(racines), max(nombre, 10))
    with _lock:
        got = _cache.get(cle)
        if got is None or frais or time.time() - got["quand"] > GARDE_S:
            got = _cache[cle] = parcourir_tout(racines, max(nombre, 10))
    return {**got, "racines": racines, "fichiers": got["fichiers"][:nombre]}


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
