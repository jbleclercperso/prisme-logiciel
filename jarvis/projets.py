"""Espace de travail par projet (0.36, « vibe coding ») : un dossier, Git, un historique, une mémoire.

Jarvis tient le projet (dossier, versions, commandes de lancement et de test, verdicts) ; Hermes écrit le code.
Le verdict vient toujours d'une commande réellement exécutée (code de retour), jamais de ce que dit le modèle.
Dans chaque projet, le dossier `.jarvis/` (hors Git) garde : projet.json, historique.jsonl, MEMOIRE.md,
commandes.txt (écrit par Hermes : LANCER / TESTER) et les sorties des derniers essais.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

from . import config as cfgmod

IS_WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WIN else 0
IGNORE = ["__pycache__/", "*.pyc", ".venv/", "venv/", "node_modules/", "dist/", "build/", ".gradle/", "*.log",
          ".env", "*.blend1"]
MAX_FICHIERS_GIT = 8000         # dossier existant plus gros que cela : pas de Git posé d'office
_lances: dict[str, subprocess.Popen] = {}      # programme lancé par projet (pour l'arrêter avant de le relancer)


# --------------------------------------------------------------------------- réglages, registre
def settings(config: dict) -> dict:
    return dict(config.get("projets") or {})


def root(config: dict) -> Path:
    d = str(settings(config).get("dossier") or "").strip()
    if d:
        return Path(os.path.expandvars(os.path.expanduser(d)))
    from .tools.files import resolve
    return resolve("documents") / "Jarvis" / "projets"


def _registry_path() -> Path:
    return cfgmod.DATA / "projets.json"


def _registry() -> dict:
    try:
        reg = json.loads(_registry_path().read_text(encoding="utf-8"))
    except Exception:
        reg = {}
    reg.setdefault("projets", {})
    reg.setdefault("courant", "")
    reg.setdefault("vu", 0)
    return reg


def _save_registry(reg: dict) -> None:
    cfgmod.DATA.mkdir(exist_ok=True)
    _registry_path().write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")


def fold(text: str) -> str:
    s = unicodedata.normalize("NFD", str(text or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()


def slug(name: str) -> str:
    return fold(name).replace(" ", "-")[:40].strip("-") or "projet"


_VIDES = set("un une le la les des de du d l mon ma mes ce cet cette petit petite petits nouveau nouvelle nouvel simple "
             "vrai vraie joli jolie mini gros grosse moi me pour avec et en a au aux qui que sur dans sous par je tu "
             "il veux voudrais peux stp jarvis s te plait moderne local locale possibilite".split())
_VERBES = set("cree creer fabrique construis developpe programme code ecris genere monte fais".split())
_OBJETS = set("appli application applications logiciel logiciels programme programmes script scripts site sites web "
              "internet page pages jeu jeux outil outils extension bot macro modele 3d projet base donnees tableur api".split())


def name_from(text: str) -> str:
    """Un nom court tiré de la demande : « crée-moi un logiciel de gestion de mes factures, avec… » → gestion factures."""
    text = str(text or "").strip(" ,.;:!?")
    keep = lambda ws: [w for w in ws if w not in _VIDES and w not in _VERBES and w not in _OBJETS and len(w) > 1]  # noqa: E731
    head = re.split(r"[,.;:!?]| avec | qui | pour que | et qui ", " " + text + " ")[0]
    kept = keep(fold(head).split()) or keep(fold(text).split())
    if not kept:                                    # « crée-moi un jeu » : l'objet sert de nom
        kept = [w for w in fold(text).split() if w in _OBJETS and w not in ("web", "internet", "donnees")][:1]
    return " ".join(kept[:3]) or "projet " + time.strftime("%d-%m %Hh%M")


# --------------------------------------------------------------------------- un projet
def _meta_dir(folder: Path) -> Path:
    return folder / ".jarvis"


def load(folder: Path | str) -> dict | None:
    folder = Path(folder)
    try:
        p = json.loads((_meta_dir(folder) / "projet.json").read_text(encoding="utf-8"))
    except Exception:
        return None
    p["dossier"] = str(folder)
    return p


def save(project: dict) -> None:
    d = _meta_dir(Path(project["dossier"]))
    d.mkdir(parents=True, exist_ok=True)
    kept = {k: v for k, v in project.items() if not k.startswith("_")}
    (d / "projet.json").write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")


def listing() -> list[dict]:
    reg = _registry()
    out = []
    for ident, e in reg["projets"].items():
        out.append({"id": ident, "nom": e.get("nom", ident), "dossier": e.get("dossier", ""),
                    "cree": e.get("cree", ""), "courant": ident == reg["courant"],
                    "present": Path(e.get("dossier", "")).is_dir()})
    return sorted(out, key=lambda e: e["cree"], reverse=True)


def find(name: str) -> dict | None:
    """Projet retrouvé par son nom, même écorché par la reconnaissance vocale."""
    import difflib
    wanted = fold(re.sub(r"^(?:le |la |mon |ma )?(?:projet )?", "", fold(name)))
    if not wanted:
        return None
    items = listing()
    for e in items:
        if wanted in (fold(e["nom"]), fold(e["id"])):
            return load(e["dossier"]) if e["present"] else None
    for e in items:
        if e["present"] and (wanted in fold(e["nom"]) or fold(e["nom"]) in wanted):
            return load(e["dossier"])
    names = {fold(e["nom"]): e for e in items if e["present"]}
    close = difflib.get_close_matches(wanted, list(names), n=1, cutoff=0.72)
    return load(names[close[0]]["dossier"]) if close else None


def current(config: dict | None = None, alive: bool = False) -> dict | None:
    """Le projet ouvert. alive=True : seulement s'il a servi récemment (`veille_minutes`) : au-delà, une phrase
    comme « ajoute… » n'est plus prise pour une suite du projet."""
    reg = _registry()
    e = reg["projets"].get(reg["courant"])
    if not e:
        return None
    if alive:
        limit = float(settings(config or {}).get("veille_minutes", 30) or 0) * 60
        if limit and time.time() - float(reg.get("vu") or 0) > limit:
            return None
    return load(e["dossier"])


def touch() -> None:
    reg = _registry()
    reg["vu"] = time.time()
    _save_registry(reg)


def open_project(project: dict) -> None:
    reg = _registry()
    reg["projets"][project["id"]] = {"nom": project["nom"], "dossier": project["dossier"],
                                     "cree": project.get("cree", "")}
    reg["courant"], reg["vu"] = project["id"], time.time()
    _save_registry(reg)


def close() -> str:
    reg = _registry()
    name = (reg["projets"].get(reg["courant"]) or {}).get("nom", "")
    reg["courant"] = ""
    _save_registry(reg)
    return name


def forget(ident: str) -> bool:
    """Retire un projet de la liste de Jarvis. Le dossier n'est jamais supprimé."""
    reg = _registry()
    if ident not in reg["projets"]:
        return False
    del reg["projets"][ident]
    if reg["courant"] == ident:
        reg["courant"] = ""
    _save_registry(reg)
    return True


def discard(project: dict) -> bool:
    """Projet créé pour un travail qui n'est jamais parti : retiré, et son dossier supprimé s'il est encore vide."""
    forget(project["id"])
    folder = Path(project["dossier"])
    if project.get("adopte") or not folder.is_dir():
        return False
    if any(p.name not in (".git", ".jarvis", ".gitignore") for p in folder.iterdir()):
        return False
    def writable(func, path, _exc):                 # Git pose ses objets en lecture seule sous Windows
        try:
            os.chmod(path, 0o700)
            func(path)
        except OSError:
            pass
    shutil.rmtree(folder, onerror=writable)
    return not folder.exists()


def create(config: dict, nom: str, description: str = "", dossier: str | Path | None = None) -> dict:
    """Projet neuf (dossier créé, Git posé) ou dossier existant adopté (rien n'y est modifié hors `.jarvis/`)."""
    reg = _registry()
    adopted = dossier is not None
    if adopted:
        folder = Path(os.path.expandvars(os.path.expanduser(str(dossier).strip().strip('"'))))
        if not folder.is_dir():
            raise FileNotFoundError(f"dossier introuvable : {folder}")
        known = load(folder)
        if known:                                   # déjà un projet de Jarvis : on le rouvre
            open_project(known)
            return known
        nom = nom or folder.name
    ident = base = slug(nom)
    n = 2
    while ident in reg["projets"] or (not adopted and (root(config) / ident).exists()):
        ident, n = f"{base}-{n}", n + 1
    if not adopted:
        folder = root(config) / ident
        folder.mkdir(parents=True)
    project = {"id": ident, "nom": nom.strip() or ident, "description": description.strip(),
               "cree": time.strftime("%Y-%m-%d %H:%M"), "adopte": adopted, "lancer": "", "tester": "",
               "dossier": str(folder)}
    save(project)
    memo = _meta_dir(folder) / "MEMOIRE.md"
    if not memo.exists():
        memo.write_text(f"# Mémoire du projet {project['nom']}\n\n"
                        + (f"But : {description.strip()}\n" if description.strip() else ""), encoding="utf-8")
    project["git"] = git_init(project)
    save(project)
    open_project(project)
    history(project, "creation", description or nom, adopte=adopted)
    return project


# --------------------------------------------------------------------------- historique et mémoire
def history(project: dict, kind: str, texte: str, **extra) -> None:
    line = {"quand": time.strftime("%Y-%m-%d %H:%M:%S"), "type": kind, "texte": str(texte)[:2000], **extra}
    d = _meta_dir(Path(project["dossier"]))
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "historique.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def history_tail(project: dict, n: int = 8, kinds: tuple = ()) -> list[dict]:
    try:
        lines = (_meta_dir(Path(project["dossier"])) / "historique.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if not kinds or e.get("type") in kinds:
            out.append(e)
    return out[-n:]


def memory(project: dict, limit: int = 3000) -> str:
    try:
        text = (_meta_dir(Path(project["dossier"])) / "MEMOIRE.md").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return text if len(text) <= limit else text[:400] + "\n…\n" + text[-(limit - 400):]


def remember(project: dict, texte: str) -> None:
    with open(_meta_dir(Path(project["dossier"])) / "MEMOIRE.md", "a", encoding="utf-8") as f:
        f.write(f"\n- {time.strftime('%d/%m/%Y')} : {texte.strip()}\n")


# --------------------------------------------------------------------------- Git
def has_git() -> bool:
    return shutil.which("git") is not None


def git(project: dict, *args: str, timeout: float = 60) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=project["dossier"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"{type(e).__name__}: {e}"
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def _identity(project: dict) -> list[str]:
    """Signature des versions : celle de l'utilisateur s'il en a une, sinon « Jarvis » (sans toucher à ses réglages)."""
    code, out = git(project, "config", "user.email")
    return [] if code == 0 and out else ["-c", "user.name=Jarvis", "-c", "user.email=jarvis@localhost"]


def git_init(project: dict) -> bool:
    """Pose Git dans le projet s'il n'y est pas. `.jarvis/` reste hors des versions (exclusion locale)."""
    folder = Path(project["dossier"])
    if not has_git():
        return False
    if not (folder / ".git").exists():
        if project.get("adopte"):
            count = 0
            for _ in folder.rglob("*"):
                count += 1
                if count > MAX_FICHIERS_GIT:
                    return False                    # trop gros pour le versionner d'office
        if git(project, "init", "-q")[0] != 0:
            return False
        if not (folder / ".gitignore").exists():
            (folder / ".gitignore").write_text("\n".join(IGNORE) + "\n", encoding="utf-8")
    try:
        code, gitdir = git(project, "rev-parse", "--git-dir")
        exclude = (folder / gitdir if code == 0 else folder / ".git") / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        if ".jarvis/" not in text:
            exclude.write_text(text.rstrip("\n") + "\n.jarvis/\n", encoding="utf-8")
    except OSError:
        pass
    snapshot(project, "Projet créé par Jarvis" if not project.get("adopte") else "État avant Jarvis")
    return True


def head(project: dict) -> str:
    code, out = git(project, "rev-parse", "HEAD")
    return out.split()[0] if code == 0 and out else ""


def snapshot(project: dict, message: str) -> str:
    """Enregistre l'état du dossier comme une version s'il a changé. Renvoie l'identifiant de la version courante."""
    if not has_git() or not (Path(project["dossier"]) / ".git").exists():
        return ""
    git(project, "add", "-A")
    code, _ = git(project, "diff", "--cached", "--quiet")
    if code != 0 or not head(project):
        msg = " ".join(str(message).split())[:180] or "Jarvis"
        git(project, *_identity(project), "commit", "-q", "--allow-empty", "-m", msg)
    return head(project)


def versions(project: dict, n: int = 8) -> list[str]:
    code, out = git(project, "log", f"-{n}", "--format=%h %ad %s", "--date=format:%d/%m %H:%M")
    return out.splitlines() if code == 0 else []


def revert(project: dict) -> tuple[bool, str]:
    """Revient à l'état d'avant le dernier travail, par une version nouvelle (rien n'est perdu, on peut y revenir)."""
    if not has_git() or not (Path(project["dossier"]) / ".git").exists():
        return False, "ce projet n'a pas de versions (Git absent)"
    works = [e for e in history_tail(project, 40, ("travail",)) if e.get("avant") and not e.get("annule")]
    undone = {e.get("cible") for e in history_tail(project, 40, ("retour",))}
    works = [e for e in works if e.get("apres") not in undone]
    if not works:
        return False, "aucun travail à annuler dans ce projet"
    last = works[-1]
    snapshot(project, "Avant retour en arrière")
    if head(project) == last["avant"]:
        return False, "le dernier travail n'a rien changé aux fichiers"
    code, out = git(project, *_identity(project), "revert", "--no-edit", "--no-commit", f"{last['avant']}..HEAD")
    if code != 0:
        git(project, "revert", "--abort")
        return False, "Git n'a pas pu revenir en arrière : " + out[-200:]
    git(project, *_identity(project), "commit", "-q", "--allow-empty", "-m",
        "Jarvis : retour avant « " + " ".join(last["texte"].split())[:120] + " »")
    history(project, "retour", last["texte"], cible=last.get("apres"), version=head(project))
    return True, last["texte"]


def changed(project: dict, since: str) -> list[str]:
    if not since:
        return []
    code, out = git(project, "diff", "--name-only", since, "HEAD")
    return [ln for ln in out.splitlines() if ln.strip()] if code == 0 else []


# --------------------------------------------------------------------------- lancer et tester
def python_of(project: dict) -> str:
    folder = Path(project["dossier"])
    for rel in (".venv/Scripts/python.exe", "venv/Scripts/python.exe", ".venv/bin/python", "venv/bin/python"):
        if (folder / rel).exists():
            return str(folder / rel)
    return sys.executable


def read_commands(project: dict, text: str = "") -> dict:
    """Commandes annoncées par Hermes : fichier `.jarvis/commandes.txt`, puis lignes LANCER / TESTER de sa réponse."""
    found = {}
    sources = [text or ""]
    try:
        sources.insert(0, (_meta_dir(Path(project["dossier"])) / "commandes.txt").read_text(encoding="utf-8"))
    except OSError:
        pass
    for src in sources:
        for key, value in re.findall(r"(?im)^[\s*\-`]*(LANCER|TESTER)\s*[:=]\s*`?([^`\n]+?)`?\s*$", src):
            value = value.strip().strip('"') if value.count('"') == 2 and value.strip().startswith('"') and \
                value.strip().endswith('"') else value.strip()
            if value and fold(value) not in ("aucune", "aucun", "rien", "none", "n a", "neant"):
                found.setdefault(key.lower(), value)
            elif value:
                found.setdefault(key.lower(), "")
    return found


def detect(project: dict) -> dict:
    """Commandes devinées d'après les fichiers, quand Hermes ne les a pas données."""
    folder = Path(project["dossier"])
    out = {"lancer": "", "tester": ""}
    try:
        pkg = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        scripts = pkg.get("scripts") or {}
        if "start" in scripts:
            out["lancer"] = "npm start"
        elif "dev" in scripts:
            out["lancer"] = "npm run dev"
        if "test" in scripts and "no test specified" not in str(scripts["test"]):
            out["tester"] = "npm test"
    except Exception:
        pass
    if not out["lancer"]:
        for name in ("main.py", "app.py", "run.py", project["id"].replace("-", "_") + ".py", "index.html"):
            if (folder / name).exists():
                out["lancer"] = name if name.endswith(".html") else f"python {name}"
                break
    if not out["tester"]:
        tests = [p for p in list(folder.glob("test_*.py")) + list(folder.glob("tests/test_*.py"))
                 + list(folder.glob("*_test.py")) + list(folder.glob("tests/*_test.py"))]
        if tests:
            start = " -s tests" if not list(folder.glob("test_*.py")) + list(folder.glob("*_test.py")) else ""
            out["tester"] = f"python -m unittest discover{start}"
            try:
                import importlib.util
                if python_of(project) == sys.executable and importlib.util.find_spec("pytest"):
                    out["tester"] = "python -m pytest -q"
            except Exception:
                pass
    return out


def commands(project: dict, text: str = "") -> dict:
    """Commandes de lancement et de test du projet : annoncées par Hermes, sinon gardées, sinon devinées."""
    told = read_commands(project, text)
    guess = None
    out = {}
    for key in ("lancer", "tester"):
        value = told.get(key)
        if value is None:
            value = project.get(key) or ""
        if not value and key not in told:
            guess = guess or detect(project)
            value = guess[key]
        out[key] = value
    if out["lancer"] != project.get("lancer") or out["tester"] != project.get("tester"):
        project.update(out)
        save(project)
    return out


def _prepare(project: dict, cmd: str) -> str:
    """« python … » = l'interpréteur du projet (son environnement virtuel s'il existe, sinon celui de Jarvis)."""
    m = re.match(r"^(?:python3?|py)(?:\.exe)?(\s|$)", cmd.strip())
    if m:
        return f'"{python_of(project)}"' + cmd.strip()[m.end(0) - len(m.group(1)):]
    return cmd.strip()


def _refused(cmd: str) -> bool:
    try:
        from .tools.system import BLOCKED
        return bool(BLOCKED.search(cmd))
    except Exception:
        return False


def _env() -> dict:
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}


def _tail(text: str, limit: int = 3000) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else "…" + text[-limit:]


def test(project: dict, config: dict, cmd: str = "") -> dict:
    """Lance les tests du projet. {ok, code, sortie, duree, commande} ; ok=None s'il n'y a pas de commande."""
    cmd = cmd or commands(project)["tester"]
    if not cmd:
        return {"ok": None, "code": None, "sortie": "", "duree": 0.0, "commande": ""}
    if _refused(cmd):
        return {"ok": False, "code": None, "sortie": "commande refusée par la sécurité de Jarvis", "duree": 0.0,
                "commande": cmd}
    limit = float(settings(config).get("delai_test", 180))
    t0 = time.monotonic()
    try:
        r = subprocess.run(_prepare(project, cmd), cwd=project["dossier"], shell=True, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=limit, env=_env(), creationflags=NO_WINDOW)
        code, out = r.returncode, (r.stdout or "") + ("\n" + r.stderr if r.stderr else "")
    except subprocess.TimeoutExpired as e:
        code, out = None, f"{e.stdout or ''}\n(les tests n'ont pas fini en {limit:.0f} s)"
    except OSError as e:
        code, out = None, f"{type(e).__name__}: {e}"
    res = {"ok": code == 0, "code": code, "sortie": _tail(out), "duree": round(time.monotonic() - t0, 1),
           "commande": cmd}
    _keep(project, "tests.log", out)
    return res


def _keep(project: dict, name: str, text: str) -> None:
    try:
        d = _meta_dir(Path(project["dossier"])) / "sorties"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(str(text or ""), encoding="utf-8")
    except OSError:
        pass


def stop_launched(project: dict) -> bool:
    proc = _lances.pop(project["id"], None)
    if proc is None or proc.poll() is not None:
        return False
    try:
        if IS_WIN:      # la commande passe par un interpréteur : on arrête aussi ce qu'il a lancé
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, creationflags=NO_WINDOW)
        else:
            import signal
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        proc.wait(5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    return True


def launch(project: dict, config: dict, cmd: str = "") -> dict:
    """Lance le programme et l'observe quelques secondes. {ok, etat: en_marche | termine | plante | absent, code, sortie}."""
    cmd = cmd or commands(project)["lancer"]
    if not cmd:
        return {"ok": None, "etat": "absent", "code": None, "sortie": "", "commande": ""}
    if _refused(cmd):
        return {"ok": False, "etat": "plante", "code": None, "sortie": "commande refusée par la sécurité de Jarvis",
                "commande": cmd}
    folder = Path(project["dossier"])
    if re.fullmatch(r"[^\s\"]+\.html?", cmd.strip(), re.I) and (folder / cmd.strip()).exists():
        page = folder / cmd.strip()                 # une page : ouverte dans le navigateur
        try:
            if IS_WIN:
                os.startfile(str(page))             # noqa: S606
            else:
                import webbrowser
                webbrowser.open(page.as_uri())
        except Exception as e:
            return {"ok": False, "etat": "plante", "code": None, "sortie": f"{type(e).__name__}: {e}", "commande": cmd}
        return {"ok": True, "etat": "en_marche", "code": None, "sortie": "", "commande": cmd}
    stop_launched(project)
    d = _meta_dir(folder) / "sorties"
    d.mkdir(parents=True, exist_ok=True)
    log = d / "lancement.log"
    watch = float(settings(config).get("observation", 6))
    with open(log, "w", encoding="utf-8", errors="replace") as out:
        try:
            proc = subprocess.Popen(_prepare(project, cmd), cwd=str(folder), shell=True, stdout=out,
                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=_env(),
                                    **({"creationflags": 0x08000200} if IS_WIN else {"start_new_session": True}))
        except OSError as e:
            return {"ok": False, "etat": "plante", "code": None, "sortie": f"{type(e).__name__}: {e}", "commande": cmd}
        try:
            code = proc.wait(watch)
        except subprocess.TimeoutExpired:
            code = None
    text = _tail(log.read_text(encoding="utf-8", errors="replace"))
    if code is None:
        _lances[project["id"]] = proc
        return {"ok": True, "etat": "en_marche", "code": None, "sortie": text, "commande": cmd}
    return {"ok": code == 0, "etat": "termine" if code == 0 else "plante", "code": code, "sortie": text,
            "commande": cmd}


# --------------------------------------------------------------------------- éditeurs
EDITEURS = {
    "vscode": (("vs code", "vscode", "visual studio code", "code"), ("code", "code.cmd"),
               (r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe", r"%ProgramFiles%\Microsoft VS Code\Code.exe")),
    "android studio": (("android studio", "android"), ("studio64", "studio"),
                       (r"%ProgramFiles%\Android\Android Studio\bin\studio64.exe",
                        r"%LOCALAPPDATA%\Programs\Android Studio\bin\studio64.exe")),
    "explorateur": (("explorateur", "l explorateur", "dossier", "explorateur de fichiers"), (), ()),
}


def editor(name: str, config: dict) -> tuple[str, str | None]:
    """(nom reconnu, programme) pour « ouvre le projet dans VS Code ». Programme None = introuvable."""
    wanted = fold(name)
    custom = settings(config).get("editeurs") or {}
    for label, path in custom.items():
        if fold(label) == wanted:
            return label, os.path.expandvars(str(path))
    for label, (names, programs, places) in EDITEURS.items():
        if wanted in names or wanted == label:
            if label == "explorateur":
                return label, "explorateur"
            for prog in programs:
                hit = shutil.which(prog)
                if hit:
                    return label, hit
            for place in places:
                p = os.path.expandvars(place)
                if os.path.exists(p):
                    return label, p
            return label, None
    return name, None


def open_in(project: dict, name: str, config: dict) -> str:
    label, program = editor(name or "explorateur", config)
    folder = project["dossier"]
    if program is None:
        return f"ERREUR : je ne trouve pas {label} sur ce PC (ajoute son chemin dans config.yaml, projets.editeurs)."
    try:
        if program == "explorateur":
            if IS_WIN:
                os.startfile(folder)                # noqa: S606
            else:
                subprocess.Popen(["xdg-open", folder])
        else:
            subprocess.Popen([program, folder], shell=program.lower().endswith((".cmd", ".bat")),
                             creationflags=NO_WINDOW)
    except Exception as e:
        return f"ERREUR : {type(e).__name__} : {e}"
    return f"Projet {project['nom']} ouvert dans {label}."


# --------------------------------------------------------------------------- routage des phrases
SUITE = re.compile(
    r"^(?:jarvis )?(?:(?:est ce que )?(?:tu peux|peux tu|tu pourrais|pourrais tu) )?(?:maintenant |ensuite |puis |et |alors |la )*"
    r"(?:ajoute|rajoute|modifie|change|corrige|enleve|retire|remplace|ameliore|refais|continue|termine|finis|optimise|"
    r"debogue|repare|agrandis|reduis|deplace|traduis|simplifie|fais en sorte|il faut que|il faudrait que|"
    r"je voudrais que|j aimerais que)\b")
DANS = re.compile(r"^(?:jarvis )?(?:dans|sur|pour|au) (?:le |ce |mon )?projet\b")
# 0.45 : l'ordre en tête de phrase (« comment on code un site ? » et « mon frère développe un jeu » ne créent rien)
NOUVEAU = re.compile(
    r"^(?:(?:on va|on peut|viens on|allez on) )?(?:(?:cree|creer|fabrique|construis|developpe|programme|code|ecris|genere|fais)(?: moi| nous)?"
    r" (?:une?|le|la|les|des|mon|ma)|monte(?: moi| nous) une?) (?:(?:petite?|nouvelle|nouveau|nouvel|simple|vraie?|jolie?|mini|grosse?|gros) )?"
    r"(?:appli(?:cation)?s?|logiciels?|programmes?|scripts?|sites?(?: web| internet)?|pages? web|jeux?|"
    r"outils?|extensions?|bots?|macros?|modeles? 3d|projets?|tableurs?|api)\b")
# mêmes mots, autre sens : « un jeu de mots », « le programme de la soirée », « un script de film », « le projet de loi »
PAS_LOGICIEL = re.compile(
    r"\btests? de (?:francais|maths?|anglais|conduite|grossesse|code de la route)\b|"
    r"\bjeux? (?:de (?:mots?|societe|cartes|role|jambes)|avec|pour (?:les|mes|des) enfants)\b|\bprojets? de (?:loi|vie|vacances|voyage)\b|"
    r"\bprogrammes? (?:du |d'aujourd'hui|tele|(?:de |d'|pour )(?:la |l'|ma |mes |les |notre |nos |une |mon )?(?:soiree|journee|semaine|musculation|sport|entrainement|fete|"
    r"vacances|revisions?|television|visite|regime|remise en forme|course a pied))|\bscripts? (?:de |d'|pour )(?:un |une |la |le )?"
    r"(?:video|film|court metrage|podcast|theatre|sketch)\b")
# avec un projet ouvert, ces demandes de tous les jours ne sont pas pour lui
QUOTIDIEN = re.compile(r"\b(?:mails?|e mails?|messages?|liste|agenda|rendez vous|rappels?|minuteur|reveil|musique|chanson|son|volume|"
                       r"playlist|lumieres?|chauffage|luminosite|courses|lettre|fenetre|onglet)\b")
BLENDER = re.compile(r"\b(?:dans|avec|sous) blender\b|\bmodele 3d\b|\ben 3d\b")


def route(text: str, config: dict) -> tuple | None:
    """Ce que cette phrase demande aux projets : ("creer", nom, demande) | ("suite", projet, demande) | None."""
    s = settings(config)
    if not s.get("actif", True):
        return None
    orig = " ".join(str(text or "").split())
    f = fold(orig)
    if not f:
        return None
    if DANS.match(f):                               # « dans le projet factures, ajoute… » : toujours une suite
        words = orig.split()
        at = next((i for i, w in enumerate(words[:5]) if fold(w) == "projet"), None)
        if at is None:
            return None
        rest = words[at + 1:]
        target, ask = None, ""
        cut = re.search(r"[,:]", orig)
        if cut:
            named = " ".join(orig[:cut.start()].split()[at + 1:])
            target = find(named) if named else None
            ask = orig[cut.end():].strip()
        else:
            for n in (3, 2, 1):
                if len(rest) > n:
                    target = find(" ".join(rest[:n]))
                    if target:
                        ask = " ".join(rest[n:])
                        break
            if target is None:
                ask = " ".join(rest)
        target = target or current(config)
        return ("suite", target, ask) if target is not None and len(ask.split()) >= 2 else None
    from .direct import RECIT, debut, nettoyer
    if RECIT.match(fold(debut(orig))):              # une question ou un récit : jamais un projet
        return None
    f2 = fold(nettoyer(orig))                       # « tu peux m'écrire un script… » → « ecris moi un script… »
    if NOUVEAU.match(f2) and not PAS_LOGICIEL.search(f2):
        return ("creer", name_from(orig), orig)
    active = current(config, alive=True)
    if active is not None and s.get("suite", True) and (BLENDER.search(f) or SUITE.match(f) and not (
            QUOTIDIEN.search(f) and not re.search(r"\b(?:projet|appli\w*|programme|logiciel|site|jeu|code|bouton|page|ecran)\b", f))):
        return ("suite", active, orig)
    if active is None and BLENDER.search(f) and re.search(r"\b(?:cree|fais|fabrique|modelise|genere|construis|ajoute)\b", f):
        return ("creer", name_from(re.sub(r"(?i)\b(?:dans|avec|sous) blender\b", "", orig)), orig)
    return None


# --------------------------------------------------------------------------- consigne donnée à Hermes
def context(project: dict, config: dict, blender: str = "") -> str:
    """Le contexte du projet, donné à Hermes à chaque travail : dossier, mémoire, derniers travaux, commandes, règles."""
    cmds = {"lancer": project.get("lancer") or "", "tester": project.get("tester") or ""}
    lines = [f"PROJET « {project['nom']} ». Dossier du projet : {project['dossier']}",
             "Travaille uniquement dans ce dossier : place-toi dedans dès ta première commande, et donne des chemins "
             "complets à tes outils de fichiers. N'écris rien ailleurs sans qu'on te le demande."]
    if project.get("description"):
        lines.append("But du projet : " + project["description"][:600])
    memo = memory(project, 2500)
    if memo:
        lines.append("Mémoire du projet (.jarvis/MEMOIRE.md) :\n" + memo)
    past = history_tail(project, 6, ("travail", "retour", "note"))
    if past:
        lines.append("Derniers travaux :\n" + "\n".join(
            f"- {e['quand'][:16]} {'(annulé ensuite) ' if e['type'] == 'retour' else ''}{e['texte'][:160]}"
            + (f" → {e['verdict']}" if e.get("verdict") else "") for e in past))
    if cmds["lancer"] or cmds["tester"]:
        lines.append(f"Commandes connues : LANCER: {cmds['lancer'] or 'aucune'} ; TESTER: {cmds['tester'] or 'aucune'}")
    lines.append(
        "Méthode : choisis toi-même les technologies les plus simples qui conviennent (Python de préférence, "
        "bibliothèque standard d'abord) ; ne pose une question que si tu ne peux vraiment pas décider. Installe ce "
        "qu'il faut (dans un environnement .venv du projet pour Python). Écris au moins un test automatique qui "
        "se lance sans intervention et sans fenêtre. Lance le programme et les tests toi-même, lis les erreurs, corrige, "
        "recommence jusqu'à ce que ça marche. Ne fais pas de version Git : Jarvis les enregistre lui-même.")
    lines.append(
        "À la fin, écris le fichier .jarvis/commandes.txt du projet avec exactement deux lignes : "
        "« LANCER: <commande à taper depuis le dossier du projet> » et « TESTER: <commande> » (ou « aucune »), et "
        "ajoute à .jarvis/MEMOIRE.md une ligne par choix durable (technologies, structure, décisions). "
        "Jarvis relancera lui-même ces deux commandes pour contrôler ton travail.")
    if blender:
        lines.append(f"Blender est installé : \"{blender}\". Pour la 3D, écris un script Python (bpy) dans le projet "
                     f"et lance-le sans fenêtre : \"{blender}\" --background --python-exit-code 1 --python <script.py> "
                     "(l'outil blender de Jarvis fait la même chose). Enregistre le .blend et les exports dans le projet.")
    return "\n".join(lines)


def session_id(project: dict) -> str:
    """Une conversation Hermes par projet et par jour : le fil du projet, sans traîner des semaines de contexte."""
    return f"jarvis-projet-{project['id']}-{time.strftime('%Y%m%d')}"


def summary(project: dict) -> str:
    cmds = commands(project)
    works = history_tail(project, 3, ("travail", "retour"))
    lines = [f"Projet {project['nom']} : {project['dossier']}"]
    if project.get("description"):
        lines.append("But : " + project["description"][:200])
    lines.append("Lancement : " + (cmds["lancer"] or "pas encore de commande") + " ; tests : "
                 + (cmds["tester"] or "pas encore"))
    for e in works:
        lines.append(f"- {e['quand'][5:16]} {'retour avant : ' if e['type'] == 'retour' else ''}{e['texte'][:100]}"
                     + (f" → {e['verdict']}" if e.get("verdict") else ""))
    v = versions(project, 1)
    if v:
        lines.append("Dernière version : " + v[0])
    return "\n".join(lines)


# --------------------------------------------------------------------------- le travail : Hermes, puis le contrôle
INTERROMPU = "(interrompu)"
_COURT = re.compile(r"^(?:jarvis )?(?:vas y |allez |alors |bon |ok )?(?:corrige|repare|debogue)(?: (?:le|la|les|ca|cela|moi ca|"
                    r"l erreur|les erreurs|le probleme|le bug|les tests))?$")


def _strip_commands(text: str) -> str:
    return re.sub(r"(?im)^[\s*\-`]*(?:LANCER|TESTER)\s*[:=].*$", "", text or "").strip()


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    for ln in reversed(lines):                      # la ligne qui nomme l'erreur, pas la décoration
        if re.search(r"error|erreur|exception|failed|fail|assert|introuvable|not found|traceback", ln, re.I):
            return ln[:160]
    return lines[-1][:160] if lines else ""


def check(project: dict, config: dict, launch_too: bool | None = None) -> dict:
    """Contrôle réel du projet : les tests, puis le lancement. {ok: True | False | None (rien à contrôler),
    quoi, commande, code, sortie, tests, lancement}."""
    s = settings(config)
    out = {"ok": None, "quoi": "", "commande": "", "code": None, "sortie": "", "tests": None, "lancement": None}
    t = test(project, config)
    if t["ok"] is not None:
        out["tests"] = t
        out.update(ok=t["ok"], quoi="les tests", commande=t["commande"], code=t["code"], sortie=t["sortie"])
        if not t["ok"]:
            return out
    if launch_too if launch_too is not None else s.get("lancer_apres", True):
        r = launch(project, config)
        if r["ok"] is not None:
            out["lancement"] = r
            if not r["ok"]:
                out.update(ok=False, quoi="le programme", commande=r["commande"], code=r["code"], sortie=r["sortie"])
            elif out["ok"] is None:
                out["ok"] = True
    return out


def verdict(chk: dict, rounds: int = 0) -> str:
    """Ce que Jarvis a constaté lui-même, en une ou deux phrases."""
    parts = []
    t, r = chk.get("tests"), chk.get("lancement")
    again = f" après {rounds} correction{'s' if rounds > 1 else ''}" if rounds else ""
    if t is not None:
        parts.append(f"Tests réussis{again}." if t["ok"] else
                     f"Les tests échouent{' encore' + again if rounds else ''} : {_last_line(t['sortie']) or 'voir la sortie'}.")
    if r is not None:
        if r["etat"] == "en_marche":
            parts.append("Le programme est lancé.")
        elif r["etat"] == "termine":
            parts.append("Le programme s'est exécuté sans erreur.")
        else:
            parts.append(f"Le programme plante au lancement{' encore' + again if rounds and t is None else ''} : "
                         f"{_last_line(r['sortie']) or 'code ' + str(r['code'])}.")
    if not parts:
        parts.append("Rien n'a pu être contrôlé : ni commande de test ni commande de lancement.")
    elif t is None:
        parts.append("Pas de test automatique.")
    return " ".join(parts)


def work(core, project: dict, demande: str) -> str:
    """Un travail dans le projet (voir _work). Noté dans la session : repris sur demande après une coupure du PC."""
    from . import services
    services.travail_debut("projet", demande, project.get("nom", ""))
    try:
        return _work(core, project, demande)
    finally:
        services.travail_fin()


def _work(core, project: dict, demande: str) -> str:
    """Un travail dans le projet : version d'avant, Hermes au travail, contrôle réel (tests, lancement), corrections
    redemandées à Hermes tant que ça échoue (`corrections_max`), version d'après, historique. Renvoie la phrase à dire."""
    from . import hermes
    config = core.config
    s = settings(config)
    t0 = time.monotonic()
    touch()
    before = snapshot(project, "Avant : " + demande)
    blender = ""
    if BLENDER.search(fold(demande)) or project.get("blender"):
        try:
            from .tools import blender as blender_tool
            blender = blender_tool.find(config) or ""
        except Exception:
            blender = ""
        if not project.get("blender"):
            project["blender"] = True
            save(project)
    task = demande
    if _COURT.match(fold(demande)):                 # « corrige » tout court : la dernière erreur constatée est jointe
        last = [e for e in history_tail(project, 6, ("travail", "essai")) if e.get("sortie")]
        if last:
            task = (f"{demande}\n\nDernier contrôle fait par Jarvis ({last[-1].get('commande', '')}) : échec.\n"
                    f"Sortie :\n{last[-1]['sortie'][-2500:]}")

    def ask(text: str):
        return core.hermes_run(text, session=session_id(project), cle="jarvis-projet-" + project["id"],
                               instructions=hermes.instructions(config) + "\n\n" + context(project, config, blender))

    res, message = ask(task)
    project["_parti"] = res is not None
    if res is None:                                 # rien n'est parti
        return message
    said = _strip_commands(res.get("texte") or "")
    rounds, chk = 0, None
    if res["ok"] and s.get("verifier", True):
        limit = int(s.get("corrections_max", 2))
        while True:
            commands(project, res.get("texte") or "")
            core.emit("action", "Je contrôle le projet")
            chk = check(project, config)
            core.work("note", texte="Contrôle par Jarvis : " + verdict(chk, rounds))
            if chk["ok"] is not False or rounds >= limit or core.interrupted:
                break
            rounds += 1
            history(project, "essai", f"correction {rounds} demandée", commande=chk["commande"], sortie=chk["sortie"][-2500:])
            core.emit("action", f"Correction {rounds} : {chk['quoi']} en échec")
            res2, _ = ask(f"Jarvis vient de contrôler le projet avec la commande « {chk['commande']} » : échec"
                          + (f" (code {chk['code']})" if chk["code"] is not None else "") + ".\nSortie :\n"
                          + chk["sortie"][-2500:] + "\n\nTrouve la cause, corrige les fichiers du projet, puis relance "
                          "toi-même cette commande jusqu'à ce qu'elle réussisse. Ne change pas la commande pour la faire passer.")
            if res2 is None or not res2["ok"]:
                res = res2 or res
                break
            res = res2
            said = _strip_commands(res2.get("texte") or "") or said
    after = snapshot(project, "Jarvis : " + demande)
    files = changed(project, before) if before else []
    state = (res or {}).get("etat", "")
    if state == "arrete" or core.interrupted:
        seen = "interrompu"
    elif not (res or {}).get("ok"):
        seen = "Hermes n'a pas abouti"
    else:
        seen = verdict(chk, rounds) if chk is not None else "non contrôlé"
    history(project, "travail", demande, avant=before, apres=after, verdict=seen, corrections=rounds,
            fichiers=len(files), duree=round(time.monotonic() - t0),
            **({"commande": chk["commande"], "sortie": chk["sortie"][-2500:]} if chk and chk["ok"] is False else {}))
    touch()
    if state == "arrete" or core.interrupted:
        return INTERROMPU
    if not (res or {}).get("ok"):
        fail = ("Hermes n'a pas fini dans le temps prévu, je l'ai arrêté." if state == "delai" else
                "Hermes n'a pas abouti" + (f" : {res['erreur'][:200]}" if (res or {}).get("erreur") else "."))
        return fail + (" Dernier contrôle : " + verdict(chk, rounds) if chk is not None else "") + \
            (" Dis-moi si je relance." if state == "delai" else "")
    # le constat de Jarvis d'abord (les réponses dites sont limitées à quelques phrases), puis ce que dit Hermes
    parts = []
    if before and after and not files:
        parts.append("Attention : aucun fichier du projet n'a changé.")
    if chk is not None:
        parts.append(verdict(chk, rounds))
        if chk["ok"] is False:
            parts.append("Dis « corrige » pour que je réessaie, ou « reviens en arrière ».")
    if said:
        parts.append(said[:400])
    return " ".join(p for p in parts if p).strip() or "C'est fait."
