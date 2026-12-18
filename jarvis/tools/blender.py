"""Blender piloté par script (0.36) : un script Python (bpy) exécuté sans fenêtre, sortie et fichiers contrôlés."""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .registry import runtime, tool

IS_WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WIN else 0
_found: dict = {}


def find(config: dict | None = None) -> str | None:
    """Le programme Blender : réglage `blender.chemin`, puis PATH, puis les dossiers d'installation habituels."""
    cfg = ((config if config is not None else runtime.config) or {}).get("blender") or {}
    custom = os.path.expandvars(str(cfg.get("chemin") or "").strip().strip('"'))
    if custom:
        p = Path(custom)
        if p.is_dir():
            p = p / ("blender.exe" if IS_WIN else "blender")
        return str(p) if p.exists() else None
    if _found.get("t", 0) > time.time() - 300:
        return _found.get("chemin")
    hit = shutil.which("blender")
    if not hit and IS_WIN:
        places = []
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramW6432", ""),
                     os.environ.get("LOCALAPPDATA", "")):
            if base:
                places += glob.glob(os.path.join(base, "Blender Foundation", "Blender*", "blender.exe"))
                places += glob.glob(os.path.join(base, "Programs", "Blender Foundation", "Blender*", "blender.exe"))
        places += glob.glob(r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe")
        places += glob.glob(os.path.join(os.environ.get("USERPROFILE", ""), "blender*", "blender.exe"))
        if places:      # la version la plus récente
            hit = sorted(places, key=lambda p: [int(n) for n in re.findall(r"\d+", os.path.dirname(p))] or [0])[-1]
    _found.update(t=time.time(), chemin=hit)
    return hit


def version(program: str) -> str:
    try:
        r = subprocess.run([program, "--version"], capture_output=True, text=True, timeout=60,
                           encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        m = re.search(r"Blender\s+([\d.]+)", r.stdout or "")
        return m.group(1) if m else ""
    except Exception:
        return ""


def _workdir() -> Path:
    from .. import projets
    project = projets.current(runtime.config)
    if project:
        d = Path(project["dossier"]) / "blender"
    else:
        from .files import resolve
        d = resolve("documents") / "Jarvis" / "blender"
    d.mkdir(parents=True, exist_ok=True)
    return d


def run_script(script: str, blend: str = "", timeout: float = 600, program: str | None = None,
               workdir: Path | None = None) -> dict:
    """Exécute un script (chemin d'un .py, ou code) dans Blender sans fenêtre.
    {ok, code, sortie, script, fichiers (créés ou modifiés dans le dossier de travail), duree}."""
    program = program or find()
    if not program:
        return {"ok": False, "code": None, "sortie": "Blender est introuvable sur ce PC.", "script": "", "fichiers": [],
                "duree": 0.0}
    from .files import resolve
    workdir = workdir or _workdir()
    text = str(script or "").strip()
    is_path = "\n" not in text and text.lower().endswith(".py") and len(text) < 400
    if is_path:
        path = resolve(text)
        if not path.exists() and (workdir / text).exists():
            path = workdir / text
        if not path.exists():
            return {"ok": False, "code": None, "sortie": f"script introuvable : {path}", "script": str(path),
                    "fichiers": [], "duree": 0.0}
    else:
        path = workdir / f"script_{time.strftime('%Y%m%d_%H%M%S')}.py"
        path.write_text(text + "\n", encoding="utf-8")
    cmd = [program, "--background"]
    if blend:
        b = resolve(blend)
        if not b.exists():
            return {"ok": False, "code": None, "sortie": f"fichier Blender introuvable : {b}", "script": str(path),
                    "fichiers": [], "duree": 0.0}
        cmd.append(str(b))
    cmd += ["--python-exit-code", "1", "--python", str(path)]
    def state() -> dict:
        seen = {}
        for folder in {path.parent, workdir}:
            for f in folder.rglob("*"):
                try:
                    if f.is_file() and f != path and ".jarvis" not in f.parts and ".git" not in f.parts:
                        st = f.stat()
                        seen[str(f)] = (st.st_mtime_ns, st.st_size)
                except OSError:
                    pass
        return seen
    before = state()
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=str(path.parent), capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        code, out = r.returncode, (r.stdout or "") + ("\n" + r.stderr if r.stderr else "")
    except subprocess.TimeoutExpired as e:
        code, out = None, f"{e.stdout or ''}\n(Blender n'a pas fini en {timeout:.0f} s)"
    except OSError as e:
        code, out = None, f"{type(e).__name__}: {e}"
    made = [f for f, sig in state().items() if before.get(f) != sig]
    lines = [ln for ln in out.splitlines() if ln.strip() and not ln.startswith(("Blender ", "Read prefs", "Color management"))]
    failed = code != 0 or "Traceback (most recent call last)" in out
    return {"ok": not failed, "code": code, "sortie": "\n".join(lines)[-3000:], "script": str(path),
            "fichiers": sorted(set(made))[:30], "duree": round(time.time() - t0, 1)}


def _confirm(a: dict):
    if a.get("action") != "script":
        return None
    body = str(a.get("script") or "")
    return ("J'exécute ce script dans Blender ?", body[:400])


@tool("blender",
      "Blender (3D) piloté par script, sans fenêtre. action='etat' : Blender est-il installé, où, quelle version. "
      "action='script' : exécute un script Python Blender (bpy) ; `script` = le code, ou le chemin d'un fichier .py ; "
      "`fichier` = un .blend à ouvrir avant (facultatif). Le script doit enregistrer lui-même son résultat "
      "(bpy.ops.wm.save_as_mainfile, export, rendu) : la réponse donne la sortie de Blender et les fichiers créés. "
      "action='ouvrir' : ouvre Blender à l'écran, avec `fichier` s'il est donné.",
      {"action": {"type": "string", "enum": ["etat", "script", "ouvrir"]},
       "script": {"type": "string", "description": "code Python (bpy) ou chemin d'un fichier .py"},
       "fichier": {"type": "string", "description": "fichier .blend à ouvrir"}},
      ["action"], confirm=_confirm)
def blender(action: str, script: str = "", fichier: str = "") -> str:
    program = find()
    if not program:
        return ("ERREUR : Blender est introuvable sur ce PC. Installe-le (blender.org) ou donne son chemin dans "
                "config.yaml (blender.chemin).")
    if action == "etat":
        return f"Blender {version(program) or '(version inconnue)'} : {program}"
    if action == "ouvrir":
        from .files import resolve
        cmd = [program] + ([str(resolve(fichier))] if fichier else [])
        subprocess.Popen(cmd, creationflags=NO_WINDOW)
        return "Blender est ouvert" + (f" avec {Path(fichier).name}." if fichier else ".")
    if action == "script":
        if not script.strip():
            return "ERREUR : il faut un script (code ou chemin d'un fichier .py)."
        limit = float((runtime.config.get("blender") or {}).get("delai_max", 600))
        res = run_script(script, fichier, timeout=limit, program=program)
        head = (f"Script exécuté sans erreur en {res['duree']} s." if res["ok"] else
                f"ERREUR : le script a échoué dans Blender (code {res['code']}).")
        made = ("\nFichiers créés ou modifiés :\n" + "\n".join(res["fichiers"])) if res["fichiers"] else \
            "\nAucun fichier créé : le script doit enregistrer son résultat."
        return f"{head}\nScript : {res['script']}{made}\nSortie de Blender :\n{res['sortie'][-1500:]}"
    return "ERREUR : action inconnue (etat, script, ouvrir)."
