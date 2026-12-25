"""Outils fichiers : lister, lire, écrire, chercher, copier, déplacer, supprimer."""
from __future__ import annotations

import os
import re
import shutil
import time
import unicodedata
from pathlib import Path

from .registry import tool

MAX_CHARS = 20000


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return s.lower().strip()


def _known_folders() -> dict[str, Path]:
    home = Path.home()

    def first(*names: str) -> Path:
        for base in (home, home / "OneDrive"):
            for n in names:
                if (base / n).exists():
                    return base / n
        return home / names[0]

    desktop = first("Desktop", "Bureau")
    docs = first("Documents")
    dl = first("Downloads", "Téléchargements")
    pics = first("Pictures", "Images")
    music = first("Music", "Musique")
    vids = first("Videos", "Vidéos")
    return {"bureau": desktop, "desktop": desktop, "documents": docs, "mes documents": docs,
            "telechargements": dl, "downloads": dl, "images": pics, "pictures": pics,
            "photos": pics, "musique": music, "music": music, "videos": vids,
            "maison": home, "home": home, "utilisateur": home}


def resolve(path: str) -> Path:
    """Accepte un chemin Windows complet ou un alias parlé ('bureau/notes.txt')."""
    raw = os.path.expandvars(os.path.expanduser(str(path).strip().strip('"')))
    parts = raw.replace("\\", "/").split("/")
    known = _known_folders()
    head = _norm(parts[0])
    if head in known:
        return known[head].joinpath(*[p for p in parts[1:] if p])
    p = Path(raw)
    return p if p.is_absolute() else Path.home() / p


def _size(n: float) -> str:
    for unit in ("o", "Ko", "Mo", "Go"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} To"


def _mo(n: float) -> str:
    """Taille à la française, une décimale au-delà du méga : « 66,5 Mo », « 412 Ko », « 1,2 Go »."""
    if n >= 2**30:
        return f"{n / 2**30:.1f} Go".replace(".", ",")
    if n >= 2**20:
        return f"{n / 2**20:.1f} Mo".replace(".", ",")
    return f"{max(1, round(n / 1024)) if n else 0} Ko"


def _info(p) -> str:
    """« (12,4 Mo, 02/11/2026) » : de quoi choisir un fichier sans autre appel."""
    try:
        st = os.stat(p)
        return f"({'dossier' if os.path.isdir(p) else _mo(st.st_size)}, {time.strftime('%d/%m/%Y', time.localtime(st.st_mtime))})"
    except OSError:
        return ""


PATH_DOC = ("Chemin complet, ou alias : bureau, documents, telechargements, images, musique, "
            "videos, maison (ex: 'bureau/rapport.docx').")


@tool("lister_dossier", "Liste le contenu d'un dossier (nom, taille, date).",
      {"chemin": {"type": "string", "description": PATH_DOC}}, ["chemin"])
def lister_dossier(chemin: str) -> str:
    p = resolve(chemin)
    if not p.is_dir():
        return f"ERREUR : dossier introuvable : {p}"

    def order(e: Path):                                     # dossiers par nom, puis fichiers du plus récent au plus ancien
        try:
            return (e.is_file(), -e.stat().st_mtime if e.is_file() else 0, e.name.lower())
        except OSError:
            return (True, 0, e.name.lower())
    entries = sorted(p.iterdir(), key=order)
    lines = [f"Contenu de {p} ({len(entries)} éléments, fichiers du plus récent au plus ancien) :"]
    for e in entries[:200]:
        try:
            st = e.stat()
            info = "<dossier>" if e.is_dir() else _size(st.st_size)
            lines.append(f"- {e.name}  [{info}, {time.strftime('%d/%m/%Y %H:%M', time.localtime(st.st_mtime))}]")
        except OSError:
            lines.append(f"- {e.name}")
    if len(entries) > 200:
        lines.append(f"... et {len(entries) - 200} autres")
    return "\n".join(lines)


def lire_texte(p: Path) -> str:
    """Tout le texte d'un fichier (txt, csv, code, pdf, docx, xlsx)  ; ValueError s'il est illisible."""
    ext = p.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        text = "\n".join((page.extract_text() or "") for page in PdfReader(str(p)).pages)
    elif ext == ".docx":
        import re
        import zipfile
        xml = zipfile.ZipFile(p).read("word/document.xml").decode("utf-8", "ignore")
        text = re.sub(r"<[^>]+>", "", xml.replace("</w:p>", "\n"))
    elif ext in (".xlsx", ".xlsm"):
        import openpyxl
        book = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
        parts = []
        for sheet in book.worksheets:
            parts.append(f"## Feuille : {sheet.title}")
            for row in sheet.iter_rows(values_only=True):
                if any(c is not None for c in row):
                    parts.append(" | ".join("" if c is None else str(c) for c in row))
        text = "\n".join(parts)
    else:
        data = p.read_bytes()
        if b"\x00" in data[:2000]:
            raise ValueError(f"{p.name} est un fichier binaire ({_size(len(data))}), illisible en texte.")
        text = data.decode("utf-8", "replace")
    return text


@tool("lire_fichier",
      "Lit le texte d'un fichier (txt, md, csv, json, code, pdf, docx, xlsx). Un long document est rendu par "
      "morceaux : le résultat indique la valeur de 'debut' à redonner pour lire la suite. Pour résumer ou "
      "comparer des documents, lis-les en entier avant de répondre.",
      {"chemin": {"type": "string", "description": PATH_DOC},
       "debut": {"type": "integer", "description": "Position de départ pour lire la suite d'un long document."}},
      ["chemin"])
def lire_fichier(chemin: str, debut: int = 0) -> str:
    p = resolve(chemin)
    if not p.is_file():
        return f"ERREUR : fichier introuvable : {p}"
    try:
        text = lire_texte(p)
    except ValueError as e:
        return f"ERREUR : {e}"
    start = max(0, int(debut))
    chunk = text[start:start + MAX_CHARS]
    if start + MAX_CHARS < len(text):
        chunk += (f"\n[Document de {len(text)} caractères : tu en as lu jusqu'à {start + MAX_CHARS}. "
                  f"Pour la suite, rappelle lire_fichier avec debut={start + MAX_CHARS}.]")
    return chunk or "(fichier vide)"


@tool("ecrire_fichier", "Crée ou remplace un fichier texte. 'ajouter' = true pour écrire à la suite.",
      {"chemin": {"type": "string", "description": PATH_DOC},
       "contenu": {"type": "string"},
       "ajouter": {"type": "boolean", "description": "Ajouter à la fin au lieu de remplacer."}},
      ["chemin", "contenu"])
def ecrire_fichier(chemin: str, contenu: str, ajouter: bool = False) -> str:
    from . import annulation
    p = resolve(chemin)
    if p.suffix.lower() in (".pdf", ".docx", ".doc", ".xlsx", ".xlsm", ".xls", ".pptx", ".odt", ".png", ".jpg",
                            ".jpeg", ".webp", ".mp4", ".zip"):
        return (f"ERREUR : ecrire_fichier n'écrit que du texte brut, pas dans un {p.suffix} (cela abîmerait {p.name}). "
                "Écris le texte dans ta réponse, ou dans un nouveau fichier .txt ou .md.")
    p.parent.mkdir(parents=True, exist_ok=True)
    saved = annulation.backup(p) if p.is_file() else None
    existed = p.exists()
    with open(p, "a" if ajouter else "w", encoding="utf-8") as f:
        f.write(contenu)
    if not p.is_file():                                             # vérification : le fichier est bien là
        return f"ERREUR : le fichier n'a pas été écrit : {p}"
    if not existed:
        annulation.record(f"création de {p.name}", lambda: annulation.discard(p))
    else:
        annulation.record(f"modification de {p.name}", (lambda: annulation.restore(saved, p)) if saved else None)
    return f"Fichier écrit : {p} ({_size(p.stat().st_size)})"


@tool("creer_dossier", "Crée un dossier.", {"chemin": {"type": "string", "description": PATH_DOC}}, ["chemin"])
def creer_dossier(chemin: str) -> str:
    from . import annulation
    p = resolve(chemin)
    existed = p.exists()
    p.mkdir(parents=True, exist_ok=True)
    if not existed:
        annulation.record(f"création du dossier {p.name}", lambda: p.rmdir() if p.is_dir() and not any(p.iterdir()) else None)
    return f"Dossier créé : {p}" if not existed else f"Le dossier existe déjà : {p}"


@tool("chercher_fichiers",
      "Cherche des fichiers par nom (motif avec *, ex: '*facture*.pdf') dans un dossier et ses sous-dossiers. "
      "Donne le chemin, la taille et la date de chacun, du plus récent au plus ancien.",
      {"motif": {"type": "string"},
       "dossier": {"type": "string", "description": "Où chercher (défaut : maison). " + PATH_DOC}},
      ["motif"])
def chercher_fichiers(motif: str, dossier: str = "maison") -> str:
    import fnmatch
    base = resolve(dossier)
    if "*" not in motif and "?" not in motif:
        motif = f"*{motif}*"
    motif = motif.lower().replace("[", "[[]")               # « [brouillon] » : un nom, pas un motif
    plain = _norm(motif)                                    # « été » trouve « ete », et l'inverse
    skip = {"appdata", "node_modules", ".git", "$recycle.bin", ".venv", "__pycache__"}
    found, deadline = [], time.time() + 20
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d.lower() not in skip and not d.startswith(".")]
        for name in files + dirs:
            if fnmatch.fnmatch(name.lower(), motif) or fnmatch.fnmatch(_norm(name), plain):
                found.append(os.path.join(root, name))
        if len(found) >= 500 or time.time() > deadline:
            break
    if not found:
        return f"Aucun résultat pour '{motif.replace('[[]', '[')}' dans {base}."

    def quand(f: str) -> float:
        try:
            return os.path.getmtime(f)
        except OSError:
            return 0.0
    found.sort(key=quand, reverse=True)
    more = f"\n... et {len(found) - 50} autres" if len(found) > 50 else ""
    return f"{len(found)} résultat(s) :\n" + "\n".join(f"{f}  {_info(f)}".rstrip() for f in found[:50]) + more


@tool("taille_dossiers",
      "Mesure la place prise sur le disque : classe les sous-dossiers (et gros fichiers) d'un dossier du plus "
      "volumineux au moins volumineux, avec leur taille et leur part du disque. Pour « qu'est-ce qui prend "
      "de la place », « mes plus gros dossiers ».",
      {"chemin": {"type": "string", "description": "Dossier à analyser (défaut : maison). " + PATH_DOC},
       "nombre": {"type": "integer", "description": "Combien d'éléments renvoyer (défaut 10)."}})
def taille_dossiers(chemin: str = "maison", nombre: int = 10) -> str:
    base = resolve(chemin)
    if not base.is_dir():
        return f"ERREUR : dossier introuvable : {base}"
    deadline = time.time() + 45
    partial = False

    def size_of(path: str) -> int:
        nonlocal partial
        total, stack = 0, [path]
        while stack:
            if time.time() > deadline:
                partial = True
                break
            try:
                with os.scandir(stack.pop()) as it:
                    for e in it:
                        try:
                            if e.is_symlink():
                                continue
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                            else:
                                total += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
            except OSError:
                pass
        return total

    items = []
    try:
        entries = list(os.scandir(base))
    except OSError as e:
        return f"ERREUR : accès refusé à {base} : {e}"
    for e in entries:
        try:
            if e.is_symlink():
                continue
            if e.is_dir(follow_symlinks=False):
                items.append((size_of(e.path), e.name, "dossier"))
            else:
                items.append((e.stat().st_size, e.name, "fichier"))
        except OSError:
            pass
    items.sort(reverse=True)
    disk = shutil.disk_usage(base)
    total = sum(s for s, _, _ in items)
    lines = [f"Analyse de {base} : {_size(total)} au total, soit {total / disk.total * 100:.1f} % du disque "
             f"(disque : {_size(disk.total)}, dont {_size(disk.free)} libres)."]
    for s, name, kind in items[:max(1, int(nombre))]:
        lines.append(f"- {name} ({kind}) : {_size(s)} — {s / disk.total * 100:.1f} % du disque, "
                     f"{s / total * 100 if total else 0:.0f} % de ce dossier")
    if partial:
        lines.append("(Analyse interrompue au bout de 45 secondes : les tailles sont des minimums.)")
    try:                                    # 0.39 : le classement s'affiche aussi dans la fenêtre d'aperçu
        from .. import artefacts
        from .gros_fichiers import categorie
        shown = items[:max(1, int(nombre))]
        artefacts.montrer("classement", f"Ce qui prend de la place dans {base.name or base}", {
            "resume": [{"valeur": artefacts.taille(total), "legende": f"dans {base}", "jauge": min(100, total / disk.total * 100)},
                       {"valeur": artefacts.taille(disk.free), "legende": f"libres sur {artefacts.taille(disk.total)}",
                        "jauge": disk.free / disk.total * 100}],
            "items": [{"nom": name, "detail": "dossier" if kind == "dossier" else "fichier", "valeur": s,
                       "valeur_txt": artefacts.taille(s), "part_txt": f"{s / total * 100 if total else 0:.0f} % de ce dossier",
                       "categorie": "dossier" if kind == "dossier" else categorie(name), "chemin": str(base / name)}
                      for s, name, kind in shown],
            "note": "Tailles minimales : analyse interrompue au bout de 45 s." if partial else
                    "Clic sur une ligne : ouvert dans l'Explorateur."}, sous_titre=f"{artefacts.pct(total / disk.total * 100)} du disque")
        lines.append("(Classement affiché dans la fenêtre d'aperçu : ne le récite pas, dis le principal en une phrase.)")
    except Exception as e:
        print(f"[artefacts] classement non affiché : {type(e).__name__}: {e}")
    return "\n".join(lines)


@tool("copier", "Copie un fichier ou un dossier (transfert vers clé USB, autre dossier, etc.).",
      {"source": {"type": "string", "description": PATH_DOC},
       "destination": {"type": "string", "description": "Dossier ou chemin cible."}},
      ["source", "destination"])
def copier(source: str, destination: str) -> str:
    src, dst = resolve(source), resolve(destination)
    if not src.exists():
        return f"ERREUR : source introuvable : {src}"
    if dst.is_dir():
        dst = dst / src.name
    from . import annulation
    dst.parent.mkdir(parents=True, exist_ok=True)
    existed = dst.exists()
    saved = annulation.backup(dst) if existed and src.is_file() and dst.is_file() else None
    if existed and src.is_file() and not saved:
        return f"ERREUR : {dst.name} existe déjà dans {dst.parent.name} et je ne peux pas en garder une copie : rien n'est remplacé."
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)
    if not dst.exists() or (src.is_file() and dst.stat().st_size != src.stat().st_size):
        return f"ERREUR : la copie est incomplète : {dst}"          # vérification : même taille que l'original
    annulation.record(f"copie de {src.name} vers {dst.parent.name}", 
                      (lambda: annulation.restore(saved, dst)) if saved else None if existed else (lambda: annulation.discard(dst)))
    return f"Copié et vérifié : {src} -> {dst}"


@tool("deplacer", "Déplace ou renomme un fichier ou un dossier.",
      {"source": {"type": "string", "description": PATH_DOC},
       "destination": {"type": "string", "description": "Dossier ou nouveau chemin."}},
      ["source", "destination"])
def deplacer(source: str, destination: str) -> str:
    src, dst = resolve(source), resolve(destination)
    if not src.exists():
        return f"ERREUR : source introuvable : {src}"
    if dst.is_dir():
        dst = dst / src.name
    if dst.exists():
        return f"ERREUR : la destination existe déjà : {dst}"
    from . import annulation
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    if not dst.exists() or src.exists():
        return f"ERREUR : le déplacement n'a pas abouti : {src} -> {dst}"
    annulation.record(f"déplacement de {src.name} vers {dst.parent.name}", lambda: annulation.ramener(src, dst))
    return f"Déplacé : {src} -> {dst}"


@tool("supprimer", "Envoie un fichier ou un dossier à la corbeille (récupérable).",
      {"chemin": {"type": "string", "description": PATH_DOC}}, ["chemin"],
      confirm=lambda a: f"Envoyer {resolve(a['chemin']).name} à la corbeille ?")
def supprimer(chemin: str) -> str:
    p = resolve(chemin)
    if not p.exists():
        return f"ERREUR : introuvable : {p}"
    if p == Path.home() or len(p.parts) <= 2:
        return "ERREUR : refus de supprimer un dossier racine."
    from send2trash import send2trash
    from . import annulation
    saved = annulation.backup(p)
    send2trash(str(p))
    if p.exists():
        return f"ERREUR : la suppression n'a pas abouti : {p}"
    annulation.record(f"suppression de {p.name}", (lambda: annulation.remettre(saved, p)) if saved else None)
    return f"Envoyé à la corbeille : {p}"


def _par_nom(nom: str):
    """Un dossier ou un fichier désigné par son nom → son chemin (Path) ; une phrase (str) s'il y en a plusieurs ;
    None si la carte du PC ne le connaît pas."""
    dit = re.sub(r"^(?:le |la |les |mon |ma |mes |du )?(?:dossier|repertoire|fichier|document)s? (?:de |du |des |d')?", "",
                 str(nom).strip().strip('"').replace("\\", " ").replace("/", " "), flags=re.I).strip()
    if len(dit) < 2:
        return None
    try:
        from .. import carte_pc
        r = carte_pc.resoudre(dit, prefere="dossier")
        items = [e for e in r["items"] if e["genre"] != "app" and os.path.exists(e["chemin"])]
        if r["etat"] == "un" and items:
            carte_pc.noter_usage(items[0]["chemin"])
            return Path(items[0]["chemin"])
        if r["etat"] == "plusieurs" and items:
            return ("ERREUR : plusieurs correspondent à « " + dit + " » : " + " ; ".join(e["chemin"] for e in items)
                    + ". Demande-lui lequel, puis rouvre avec le chemin complet.")
    except Exception as e:
        print(f"[ouvrir] carte du PC : {type(e).__name__}: {e}")
    return None


@tool("ouvrir_fichier", "Ouvre un fichier ou un dossier avec le programme par défaut de Windows. Accepte un chemin "
      "complet, un raccourci parlé (« bureau/notes.txt ») ou simplement le NOM du dossier ou du fichier (« ComfyUI », "
      "« mes factures », « le dossier Jarvis ») : l'outil le retrouve lui-même sur tous les disques.",
      {"chemin": {"type": "string", "description": PATH_DOC}}, ["chemin"])
def ouvrir_fichier(chemin: str) -> str:
    p = resolve(chemin)
    if not p.exists():                                  # 22/12 : un nom, pas un chemin : la carte du PC le retrouve
        trouve = _par_nom(chemin)
        if isinstance(trouve, str):
            return trouve
        if trouve is not None:
            p = trouve
    if not p.exists():
        return (f"ERREUR : introuvable : {p}. Cherche-le avec chercher_fichiers (ou chercher_index), puis rouvre "
                "avec le chemin complet ; sinon demande-lui où il se trouve.")
    if hasattr(os, "startfile"):
        os.startfile(str(p))  # type: ignore[attr-defined]
    else:
        import subprocess
        subprocess.Popen(["xdg-open", str(p)])
    return f"Ouvert : {p}"
