"""Outils système Windows : applications, volume, clavier, écran, PowerShell, alimentation."""
from __future__ import annotations

import base64
import difflib
import io
import os
import re
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from .. import bureau, son
from .files import _norm
from .registry import accorde, runtime, tool

IS_WIN = sys.platform == "win32"
SCREEN_SCALE = 1.0      # pixels écran par pixel de la dernière capture envoyée au modèle (en pixels réels : voir bureau._creer)

NO_WINDOW = 0x08000000 if IS_WIN else 0

# --- touches multimédia (aucune dépendance) ---------------------------------
VK = {"volume_muet": 0xAD, "volume_bas": 0xAE, "volume_haut": 0xAF,
      "suivant": 0xB0, "precedent": 0xB1, "stop": 0xB2, "lecture_pause": 0xB3}


def _press(vk: int, times: int = 1) -> None:
    if not IS_WIN:
        raise RuntimeError("Disponible uniquement sous Windows.")
    import ctypes
    for _ in range(times):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.01)


def _powershell(cmd: str, timeout: int = 60) -> str:
    exe = "powershell" if IS_WIN else "pwsh"
    cmd = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; " + cmd      # accents corrects
    r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", cmd],
                       capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    text = out + (f"\n[stderr] {err}" if err else "")
    return (text or f"(terminé, code {r.returncode})")[:8000]


# --- applications -----------------------------------------------------------
def _start_menu_shortcuts() -> dict[str, Path]:
    """Raccourcis du menu Démarrer (en entier) et du Bureau (deux niveaux, pas tout son contenu)."""
    menus = [Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
             Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs"]
    desks = [Path.home() / "Desktop", Path.home() / "OneDrive" / "Desktop", Path.home() / "OneDrive" / "Bureau",
             Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"]
    found: dict[str, Path] = {}
    for root in menus:
        if root.is_dir():
            for ext in ("*.lnk", "*.url"):
                for f in root.rglob(ext):
                    found.setdefault(_norm(f.stem), f)
    for root in desks:
        if root.is_dir():
            for pattern in ("*.lnk", "*.url", "*.exe", "*.bat", "*.cmd", "*/*.lnk", "*/*.url"):
                for f in root.glob(pattern):
                    found.setdefault(_norm(f.stem), f)
    return found


def _store_apps() -> dict[str, str]:
    """Applications du Microsoft Store / menu Démarrer (nom -> AppID)."""
    try:
        out = _powershell("Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }", timeout=20)
    except Exception:
        return {}
    apps = {}
    for line in out.splitlines():
        if "|" in line:
            name, _, appid = line.partition("|")
            apps[_norm(name)] = appid.strip()
    return apps


ARTICLES = {"le", "la", "les", "l", "un", "une", "mon", "ma", "mes", "du", "de", "des", "logiciel", "programme",
            "application", "appli", "jeu"}
_catalog: dict = {"t": 0.0, "apps": {}, "busy": False}
LEARNED: Path | None = None             # remplacé dans les tests


def squash(name: str) -> str:
    """Nom comparable : sans accents, espaces, ponctuation ni article (« une app build » → « appbuild »)."""
    words = re.sub(r"[^a-z0-9]+", " ", _norm(name)).split()
    while len(words) > 1 and words[0] in ARTICLES:
        words = words[1:]
    return "".join(words)


def _learned_path() -> Path:
    from .. import config as _config
    return LEARNED or _config.DATA / "applications.json"


def _learned() -> dict[str, str]:
    """Logiciels trouvés une fois sur le disque (nom → chemin) : retrouvés tout de suite la fois suivante."""
    import json
    try:
        data = json.loads(_learned_path().read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _learn(name: str, target: str) -> None:
    import json
    data = _learned()
    data[name] = target
    try:
        _learned_path().parent.mkdir(parents=True, exist_ok=True)
        _learned_path().write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    _catalog["apps"][squash(name)] = (name, "chemin", target)


def _build_catalog() -> dict[str, tuple[str, str, str]]:
    """Tout ce qui peut se lancer par son nom : nom comparable → (nom affiché, genre, cible)."""
    apps: dict[str, tuple[str, str, str]] = {}
    if IS_WIN:
        for name, appid in _store_apps().items():
            apps.setdefault(squash(name), (name, "store", appid))
    for stem, path in _start_menu_shortcuts().items():
        apps[squash(stem)] = (path.stem, "chemin", str(path))
    for name, target in _learned().items():
        if os.path.exists(target):
            apps[squash(name)] = (name, "chemin", target)
    for name, target in (runtime.config.get("applications") or {}).items():
        apps[squash(str(name))] = (str(name), "alias", str(target))
    apps.pop("", None)
    return apps


def app_catalog(wait: bool = True) -> dict[str, tuple[str, str, str]]:
    """Catalogue gardé en mémoire (le dresser prend plusieurs secondes : PowerShell, parcours des raccourcis).
    Rafraîchi en arrière-plan toutes les dix minutes ; wait=False ne bloque jamais (ordres directs)."""
    import threading

    def refresh() -> None:
        try:
            _catalog["apps"] = _build_catalog()
            _catalog["t"] = time.time()
        finally:
            _catalog["busy"] = False

    if not _catalog["t"] and wait and not _catalog["busy"]:
        _catalog["busy"] = True
        refresh()
    elif time.time() - _catalog["t"] > 600 and not _catalog["busy"]:
        _catalog["busy"] = True
        threading.Thread(target=refresh, daemon=True).start()
    if wait:
        t0 = time.time()
        while not _catalog["t"] and time.time() - t0 < 25:
            time.sleep(0.1)
    return _catalog["apps"]


# mots trop communs pour désigner un logiciel à eux seuls (« ouvre Google » n'est pas Google Drive)
MOTS_VAGUES = {"app", "apps", "player", "media", "microsoft", "windows", "google", "outil", "outils", "tool", "tools",
               "pro", "free", "setup", "aide", "help", "manager", "gestionnaire", "desktop", "documentation", "web",
               "installer", "installation", "studio", "center", "centre", "new", "nouveau", "game", "games", "jeux",
               "editeur", "assistant", "lecteur", "editor", "viewer", "install", "uninstall", "config", "configuration",
               "parametres", "options", "update", "launcher", "client", "service", "adobe", "nvidia", "intel", "server",
               "console", "panneau"}
DESINSTALLE = re.compile(r"^(?:un|des)install|^(?:remove|supprimer)\b")


def _mot_entier(name: str, catalog: dict) -> tuple[str | None, float]:
    """« VLC » désigne « VLC media player » : ce qui est dit est un ou plusieurs mots entiers du nom. Plusieurs
    logiciels sans rapport portent ce mot : ressemblance trop faible pour un ordre direct (0,75)."""
    said = re.sub(r"[^a-z0-9]+", " ", _norm(name)).split()
    while len(said) > 1 and said[0] in ARTICLES:
        said = said[1:]
    if not said or all(w in MOTS_VAGUES or len(w) < 3 for w in said):
        return None, 0.0
    hits = []
    for key, entry in catalog.items():
        label = entry[0] if isinstance(entry, tuple) else str(entry)
        words = re.sub(r"[^a-z0-9]+", " ", _norm(label)).split()
        if DESINSTALLE.match(_norm(label)) or not any(words[i:i + len(said)] == said for i in range(len(words))):
            continue
        hits.append((words[:len(said)] != said, len(words), key, words))
    if not hits:
        return None, 0.0
    hits.sort(key=lambda h: h[:2])
    first = hits[0][3]                          # « VLC media player » et « VLC media player skinned » : le même
    alone = all(h[3][:len(first)] == first for h in hits)
    return hits[0][2], 0.9 if alone else 0.75


SENSIBLES = re.compile(r"registre|regedit|gestion des disques|diskmgmt|gestion de l ?ordinateur|strategie|gpedit|"
                       r"desinstall|uninstall|planificateur|msconfig|configuration du systeme|defragment|"
                       r"format|recuperation|bios")


def match_app(name: str, catalog: dict, cutoff: float = 0.74) -> tuple[str | None, float]:
    """Le logiciel du catalogue dont le nom ressemble le plus à ce qui a été dit (la reconnaissance vocale
    écorche les noms : « une app build » pour NapBuild). Renvoie (clé, ressemblance de 0 à 1)."""
    want = squash(name)
    if not want:
        return None, 0.0
    if want in catalog:
        return want, 1.0
    best, score = _mot_entier(name, catalog)
    for key in catalog:
        if DESINSTALLE.match(key) and not DESINSTALLE.match(want):
            continue                                         # « ouvre Krita » ne lance jamais « Uninstall Krita »
        if len(key) >= 4 and len(want) >= 4 and (key in want or want in key):
            # 22/12 : un bout de nom ne suffit plus (« l'éditeur » lançait l'Éditeur du Registre). Il faut la moitié
            # du nom, ou un mot entier du nom qui ne soit pas un mot passe-partout (éditeur, gestionnaire, outil…).
            part = min(len(key), len(want)) / max(len(key), len(want))
            try:
                mots = {squash(w) for w in re.sub(r"[^a-z0-9]+", " ", _norm(str(catalog[key][0]))).split()}
            except (TypeError, IndexError, KeyError):
                mots = set()
            entier = want not in MOTS_VAGUES and (want in mots or key in want)
            s = 0.8 + 0.19 * part if (part >= 0.5 or entier) else 0.45 + 0.4 * part
        else:
            s = difflib.SequenceMatcher(None, want, key).ratio()
            if key[:1] != want[:1] and key[-3:] != want[-3:]:
                s -= 0.1                                     # ni le début ni la fin en commun : peu probable
        if s > score:
            best, score = key, s
    if best and score < 0.99:                               # outil système délicat : seulement par son nom exact
        try:
            label = _norm(str(catalog[best][0]))
        except (TypeError, IndexError, KeyError):
            label = best
        if SENSIBLES.search(label) or SENSIBLES.search(best):
            return None, score
    return (best, score) if score >= cutoff else (None, score)


def _guillemets(arguments: str) -> str:
    """Arguments prêts pour un programme Windows. Un chemin dit ou écrit sans guillemets (« C:\\Mes vidéos\\été.mp4
    --zoom=2 ») les reçoit s'il existe ; les options restent telles quelles."""
    text = str(arguments or "").strip()
    if not text:
        return ""
    bare = text.strip('"')
    if '"' not in bare:
        if os.path.exists(bare):                            # « D:\\ » entre guillemets : la barre finale se double
            return f'"{bare}{chr(92) if bare.endswith(chr(92)) else ""}"'
        if re.search(r"[\\/]", bare) and "://" not in bare and not bare.startswith("-"):
            from .files import resolve                      # « images/capture.png » : alias parlé
            try:
                if resolve(bare).exists():
                    return f'"{resolve(bare)}"'
            except (OSError, ValueError):
                pass
    if '"' in text:
        return text
    for m in re.finditer(r"(?:(?<=\s)|^)(?:[A-Za-z]:[\\/]|/|\\\\)", text):
        ends = [m.start() + i for i, c in enumerate(text[m.start():]) if c == " "] + [len(text)]
        for end in reversed(ends):                          # le plus long morceau qui est un vrai chemin
            if os.path.exists(text[m.start():end]):
                return (text[:m.start()] + f'"{text[m.start():end]}" ' + _guillemets(text[end:])).strip()
    return text


def _launch(target: str, arguments: str = "") -> None:
    """Lance un programme, un raccourci (.lnk compris), un fichier ou une adresse, avec ses arguments."""
    if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) and not re.match(r"^[a-z]:[\\/]", target, re.I):
        if target.lower().startswith(("http://", "https://")):
            webbrowser.open(target)
            return
        arguments = ""                                      # « ms-settings: » : rien à passer
    args = _guillemets(arguments)
    if IS_WIN:
        if not args:
            os.startfile(target)  # type: ignore[attr-defined]
            return
        try:                                                # ShellExecute transmet aussi les arguments à un .lnk
            os.startfile(target, "open", args)  # type: ignore[attr-defined]
        except TypeError:                                   # Python 3.9 et avant : startfile sans arguments
            subprocess.Popen(f'start "" "{target}" {args}', shell=True)
    else:
        import shlex
        subprocess.Popen([target] + shlex.split(args))


# applications du Microsoft Store qui ont aussi un programme classique : lui accepte un fichier
STORE_EXE = {"paint": "mspaint.exe", "blocnotes": "notepad.exe", "notepad": "notepad.exe", "terminal": "wt.exe"}


SKIP_DIRS = {"node_modules", ".git", "venv", ".venv", "__pycache__", "appdata", "windows", "$recycle.bin",
             "site-packages", "dist", "build", "cache", "temp", "tmp"}
RUNNABLE = (".exe", ".lnk", ".bat", ".cmd", ".url")


def _hunt(name: str, budget: float = 4.0, roots=None) -> str | None:
    """Dernier recours : chercher sur le disque un programme (ou un dossier qui en contient un) dont le nom
    ressemble à ce qui est demandé. Borné dans le temps et en profondeur."""
    want = squash(name)
    if len(want) < 3:
        return None
    if roots is None:
        home = Path.home()
        env = os.environ.get
        roots = [Path(env("LOCALAPPDATA", "")) / "Programs", Path(env("PROGRAMFILES", r"C:\Program Files")),
                 Path(env("PROGRAMFILES(X86)", r"C:\Program Files (x86)")), home / "Desktop", home / "Documents",
                 home / "Downloads", home / "OneDrive", home, Path(home.anchor or "C:\\")]
    deadline = time.time() + budget
    best: tuple[float, str] = (0.0, "")

    def close(stem: str) -> float:
        got = squash(stem)
        if not got:
            return 0.0
        if got == want:
            return 1.0
        if len(got) >= 4 and (got in want or want in got) and min(len(got), len(want)) / max(len(got), len(want)) > 0.6:
            return 0.9
        return difflib.SequenceMatcher(None, want, got).ratio()

    def inside(folder: Path) -> str | None:                 # le programme d'un dossier au bon nom
        try:
            files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in RUNNABLE]
            if not files:
                files = [f for sub in folder.iterdir() if sub.is_dir() and sub.name.lower() not in SKIP_DIRS
                         for f in sub.iterdir() if f.is_file() and f.suffix.lower() in RUNNABLE][:40]
        except OSError:
            return None
        if not files:
            return None
        rank = lambda f: (close(f.stem), f.stem.lower() in ("start", "run", "launch", "lancer", "demarrer"),
                          f.suffix.lower() == ".exe")
        return str(max(files, key=rank))

    seen: set = set()
    level = [r for r in roots if r and str(r) not in ("", ".")]
    for depth in range(3):
        nxt = []
        for folder in level:
            if time.time() > deadline:
                break
            try:
                real = str(folder.resolve()).lower()
                if real in seen or not folder.is_dir():
                    continue
                seen.add(real)
                entries = list(folder.iterdir())
            except OSError:
                continue
            for e in entries:
                low = e.name.lower()
                try:
                    if e.is_dir():
                        if low in SKIP_DIRS or low.startswith("."):
                            continue
                        score = close(e.name)
                        if score >= 0.8:
                            target = inside(e)
                            if target and score > best[0]:
                                best = (score, target)
                        nxt.append(e)
                    elif e.suffix.lower() in RUNNABLE:
                        score = close(e.stem)
                        if score >= 0.8 and score > best[0]:
                            best = (score, str(e))
                except OSError:
                    continue
        if best[0] >= 0.99 or time.time() > deadline:
            break
        level = nxt
    return best[1] or None


@tool("ouvrir_application",
      "Lance un logiciel, un jeu ou une application Windows par son nom (ex: 'chrome', 'spotify', 'word'), même "
      "écorché par la reconnaissance vocale, ou par le chemin complet de son programme. Un seul appel suffit : "
      "l'outil cherche lui-même dans le menu Démarrer, le Bureau et les dossiers de programmes, et vérifie. "
      "Pas pour l'éditeur vidéo, le studio ou le panneau de création de Jarvis : c'est studio_app.",
      {"nom": {"type": "string"},
       "arguments": {"type": "string", "description": "Optionnel : fichier ou URL à ouvrir avec, et options du "
                                                      "programme (ex: C:\\Videos\\film.mp4 --fullscreen)."}},
      ["nom"], court="Lance un logiciel par son nom (même écorché) et vérifie. arguments : fichier ou URL à ouvrir avec.")
def _ouvrir_application(nom: str, arguments: str = "") -> str:
    return _open(nom, arguments)[0]


# ce qui exécute une commande reçue en argument : la voie, l'accord et les interdits d'executer_powershell s'appliquent
INTERPRETES = re.compile(r"(?:^|[\\/ ])(?:cmd|powershell(?:_ise)?|pwsh|wt|wsl|bash|sh|mshta|wscript|cscript|rundll32|regsvr32|"
                         r"msiexec|reg|regedit|schtasks|wmic|certutil|bitsadmin|pythonw?|pyw?|node|terminal|console|"
                         r"invite de commandes?|command prompt|ubuntu|debian)(?: ?[\d.]+)?(?:\.(?:exe|lnk|com|msc))?(?:$| \()")


def _commande_cachee(arguments: str, *noms: str) -> str:
    """« ERREUR… » si ces arguments seraient exécutés comme une commande (PowerShell, cmd, Python…), sinon ''."""
    if not str(arguments or "").strip() or os.path.isdir(str(arguments).strip().strip('"')) \
            or not any(INTERPRETES.search(_norm(n)) for n in noms if n):
        return ""
    return ("ERREUR : ouvrir_application n'exécute pas de commande dans un terminal ou un interpréteur. Utilise "
            "executer_powershell, qui montre la commande.")


def _open(nom: str, arguments: str = "") -> tuple[str, str, str]:
    """Lance. Renvoie (message, nom retenu, cible) ; message « ERREUR… » si rien n'a été trouvé."""
    nom = str(nom or "").strip().strip('"')
    refus = _commande_cachee(arguments, nom)
    if refus:
        return refus, nom, ""
    if os.path.isabs(nom) and os.path.exists(nom):          # chemin complet donné par le cerveau
        _launch(nom, arguments)
        _learn(Path(nom).stem, nom)
        return f"Lancé : {Path(nom).stem}", Path(nom).stem, nom
    catalog = app_catalog()
    hit, score = match_app(nom, catalog)
    if hit:
        label, kind, target = catalog[hit]
        refus = _commande_cachee(arguments, label, target)
        if refus:
            return refus, label, target
        if kind == "store":
            exe = STORE_EXE.get(hit) if arguments else None
            try:
                if exe:
                    _launch(exe, arguments)
                else:
                    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{target}"])
            except OSError:
                exe = None
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{target}"])
            if arguments and not exe:                       # jamais annoncé comme fait
                return (f"Lancé : {label}, mais VIDE : cette application du Microsoft Store ne reçoit pas de fichier. "
                        f"« {arguments} » n'est PAS ouvert dedans, dis-le.", label, target)
        else:
            _launch(target, arguments)
        return f"Lancé : {label}" + ("" if score >= 0.99 else f" (compris pour « {nom} »)"), label, target
    if IS_WIN:
        try:
            _launch(nom, arguments)                         # exécutable dans le PATH
            return f"Lancé : {nom}", nom, nom
        except OSError:
            pass
    found = _hunt(nom)
    if found and _commande_cachee(arguments, found):
        return _commande_cachee(arguments, found), Path(found).stem, found
    if found:
        _launch(found, arguments)
        _learn(Path(found).stem if squash(Path(found).stem) else nom, found)
        return f"Lancé : {Path(found).stem} (trouvé ici : {found})", Path(found).stem, found
    try:                                                    # 22/12 : pas un logiciel, mais un dossier connu ?
        from .. import carte_pc
        r = carte_pc.resoudre(nom)
        if r["etat"] == "un" and r["items"][0]["genre"] != "app" and os.path.exists(r["items"][0]["chemin"]):
            e = r["items"][0]
            _launch(e["chemin"])
            carte_pc.noter_usage(e["chemin"])
            return f"Ouvert : {e['nom']} ({e['chemin']})", e["nom"], e["chemin"]
    except Exception as e:
        print(f"[ouvrir] carte du PC : {type(e).__name__}: {e}")
    close = difflib.get_close_matches(squash(nom), list(catalog), n=5, cutoff=0.45)
    close += [k for k in catalog if len(squash(nom)) >= 4 and squash(nom) in k and k not in close][:4]
    names = ", ".join(catalog[c][0] for c in close) or "aucun"
    return (f"ERREUR : aucun logiciel nommé « {nom} » sur ce PC (menu Démarrer, Bureau, dossiers de programmes "
            f"fouillés). Noms proches : {names}. Ne cherche pas davantage : dis-lui que tu ne le trouves pas et "
            "demande-lui le nom exact ou l'emplacement.", "", "")


def _snapshot() -> tuple[dict, dict]:
    """Fenêtres visibles (identifiant → titre) et programmes en cours (pid → nom)."""
    windows, procs = {}, {}
    try:
        import pygetwindow as gw
        windows = {getattr(w, "_hWnd", w.title): w.title for w in gw.getAllWindows() if w.title.strip()}
    except Exception:
        pass
    try:
        import psutil
        procs = {p.info["pid"]: (p.info["name"] or "").lower() for p in psutil.process_iter(["pid", "name"])}
    except Exception:
        pass
    return windows, procs


def _related(label: str, target: str, text: str) -> bool:
    """Ce titre de fenêtre ou ce nom de programme est-il celui du logiciel lancé ?"""
    got = squash(text.removesuffix(".exe"))
    for want in {squash(label), squash(Path(target).stem) if target else ""}:
        if len(want) >= 3 and got and (want in got or got in want or
                                       difflib.SequenceMatcher(None, want, got).ratio() >= 0.75):
            return True
    return False


def _verified_launch(nom: str, arguments: str = "", wait: float = 8.0, snapshot=None, opener=None) -> str:
    """Lance, puis vérifie qu'une fenêtre ou un programme de CE logiciel est réellement apparu. Une fenêtre
    qui change de titre ou un programme sans rapport qui démarre au même moment ne prouvent rien."""
    snapshot = snapshot or _snapshot
    before_w, before_p = snapshot()
    result, label, target = (opener or _open)(nom, arguments)
    if result.startswith("ERREUR") or not (IS_WIN or opener) or target.startswith("http") or target.endswith(":"):
        return result                                                # site web ou page de réglages : rien à vérifier
    t0, fresh = time.time(), ""
    while time.time() - t0 < wait:
        time.sleep(0.25 if wait >= 1 else 0.01)
        windows, procs = snapshot()
        new_w = [t for h, t in windows.items() if h not in before_w and t not in ("Program Manager",)]
        new_p = [n for pid, n in procs.items() if pid not in before_p]
        hit = next((t for t in new_w if _related(label, target, t)), "")
        if hit:
            return f"{result}. Vérifié : fenêtre « {hit[:60]} » ouverte."
        if any(_related(label, target, n) for n in new_p):
            fresh = fresh or next(n for n in new_p if _related(label, target, n))
            if new_w or time.time() - t0 > 3:
                return f"{result}. Vérifié : programme démarré ({fresh})" + (f", fenêtre « {new_w[0][:60]} »." if new_w else ".")
        elif new_w and time.time() - t0 > 1.5:                       # une vraie nouvelle fenêtre, au nom différent
            return f"{result}. Vérifié : nouvelle fenêtre « {new_w[0][:60]} »."
    if fresh:
        return f"{result}. Vérifié : programme démarré ({fresh})."
    if any(_related(label, target, t) for t in before_w.values()) or any(_related(label, target, n) for n in before_p.values()):
        return f"{result}. Il était déjà ouvert."
    return (f"ERREUR : « {label} » a été lancé mais rien n'est apparu en {wait:.0f} secondes (ni fenêtre ni "
            "programme). Ne dis pas que c'est fait : dis que le lancement n'a rien donné.")


INTOUCHABLES = {"explorer", "dwm", "csrss", "winlogon", "wininit", "lsass", "services", "svchost", "smss", "system",
                "python", "pythonw", "ollama", "fontdrvhost", "sihost", "applicationframehost", "systemsettings"}
_refus: dict = {"nom": "", "t": 0.0}        # dernier logiciel qui ne s'est pas fermé (« force la fermeture »)


def _procs(key: str) -> list:
    """Les programmes de ce nom : nom exact ou nom courant (« word » = winword) ; sinon ceux dont c'est le début ou un
    mot (« photo » → photoshop). Jamais au milieu : « word » n'est pas 1Password."""
    import psutil
    colle = lambda s: re.sub(r"\W", "", _norm(s))
    serre = re.sub(r"^(?:google|microsoft|mozilla)", "", colle(key)) or colle(key)
    alias = {x for x, n in bureau.NOMS.items() if colle(re.sub(r"^(?:l['’]|le )", "", n)) in (colle(key), serre)}
    exact, proche = [], []
    for p in psutil.process_iter(["name", "pid"]):
        n = _norm(p.info["name"] or "").removesuffix(".exe")
        if not n or p.info["pid"] == os.getpid():
            continue
        if n == key or n in alias:
            exact.append(p)
        elif len(key) >= 4 and n not in INTOUCHABLES and (
                colle(n).startswith(colle(key)) or re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", n)):
            proche.append(p)
    return exact or proche


def _fenetres_de(nom: str, key: str, pids: set) -> list:
    """Ses fenêtres : par ses programmes, sinon par le nom affiché (applis du Store, « Bloc-notes »)."""
    fens = bureau.ouvertes()
    par_pid = [f for f in fens if f.pid in pids]
    if par_pid:
        return par_pid
    f = bureau.chercher(nom, sur=True)
    return [w for w in fens if (w.pid == f.pid and w.exe == f.exe and f.exe != "applicationframehost")
            or w.hwnd == f.hwnd] if f else []


@tool("fermer_application",
      "Ferme proprement un logiciel par son nom (ex: 'chrome', 'word') : ses fenêtres se ferment comme avec la croix, "
      "et s'il demande d'enregistrer, l'outil le dit sans rien perdre. 'force' = true l'arrête de force (travail non "
      "enregistré perdu) : seulement s'il le demande clairement.",
      {"nom": {"type": "string"}, "force": {"type": "boolean", "description": "Arrêt de force, seulement sur demande."}},
      ["nom"], always=True,
      confirm=lambda a: f"Forcer l'arrêt de {a['nom']} ? Le travail non enregistré sera perdu." if a.get("force") else "",
      court="Ferme proprement un logiciel par son nom. force=true seulement s'il demande de forcer.")
def fermer_application(nom: str, force: bool = False) -> str:
    nom = str(nom or "").strip().strip('"')
    key = _norm(nom).removesuffix(".exe").strip()
    if not re.sub(r"\W", "", key):
        return "ERREUR : il me faut le nom du logiciel à fermer."
    procs = _procs(key)
    pids = {p.info["pid"] for p in procs}
    fens = _fenetres_de(nom, key, pids)
    dit = bureau.NOMS.get(key, nom)                                  # « winword » se dit « Word »
    dit = dit[:1].upper() + dit[1:]
    if not procs and not fens:
        return f"{dit} n'est pas ouvert."
    if force:
        import psutil
        if not procs:
            procs = [psutil.Process(w.pid) for w in fens]
        noms = {_norm(p.name()).removesuffix(".exe") for p in procs}
        if noms & INTOUCHABLES:
            return f"ERREUR : je n'arrête pas {', '.join(sorted(noms & INTOUCHABLES))} de force, Windows ou Jarvis en a besoin."
        for p in procs:
            try:
                p.kill()
            except psutil.Error:
                pass
        reste = psutil.wait_procs(procs, timeout=3)[1]
        if reste:
            return f"ERREUR : {dit} résiste ({len(reste)} programmes encore là), sans doute lancé en administrateur."
        _refus.update(nom="", t=0.0)
        from . import annulation
        annulation.record(f"arrêt forcé de {nom}", None)
        return f"{dit} est arrêté de force."
    if not fens:
        _refus.update(nom=nom, t=time.time())
        return (f"ERREUR : {dit} tourne sans fenêtre, je ne peux pas le fermer proprement. "
                f"Dis « force la fermeture de {nom} » pour l'arrêter.")
    # toutes ses fenêtres à la fois, puis une seule attente
    avant = {w.hwnd: set(bureau.ecran.popups(w.hwnd)) for w in fens}
    for w in fens:
        bureau.ecran.fermer(w.hwnd)
    reste = lambda: [w for w in fens if bureau.ecran.existe(w.hwnd)]
    question = lambda: [w for w in reste() if bureau.ecran.bloquee(w.hwnd) or set(bureau.ecran.popups(w.hwnd)) - avant[w.hwnd]]
    bureau.attendre(lambda: not reste() or question(), 4.0, 0.1)
    ouvertes = reste()
    if ouvertes:
        _refus.update(nom=nom, t=time.time())
        w = (question() or ouvertes)[0]
        pourquoi = "il te pose une question, sans doute pour enregistrer" if question() else "il attend peut-être une réponse, regarde sa fenêtre"
        return (f"ERREUR : {dit} n'est pas encore fermé : {pourquoi}. Réponds-lui, ou dis « force la fermeture »."
                f"\n[détail] fenêtre restée ouverte : « {w.titre[:80]} »")
    from . import annulation
    annulation.record(f"fermeture de {nom}", None)
    bureau.attendre(lambda: not any(p.is_running() for p in procs), 1.0, 0.1)
    encore = [p for p in procs if p.is_running()]
    if encore and not {_norm(p.info["name"] or "").removesuffix(".exe") for p in encore} & INTOUCHABLES:
        _refus.update(nom=nom, t=time.time())
        return f"{dit} est fermé.\n[détail] il reste en arrière-plan, sans fenêtre ; force=true l'arrêterait."
    return f"{dit} est fermé."


@tool("ouvrir_url", "Ouvre une adresse web dans le navigateur par défaut.",
      {"url": {"type": "string"}}, ["url"])
def ouvrir_url(url: str) -> str:
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    webbrowser.open(url)
    return f"Ouvert : {url}"


@tool("recherche_navigateur",
      "Ouvre une recherche dans le navigateur de l'utilisateur (google, youtube, maps, amazon, wikipedia).",
      {"requete": {"type": "string"},
       "site": {"type": "string", "enum": ["google", "youtube", "maps", "amazon", "wikipedia"]}},
      ["requete"])
def recherche_navigateur(requete: str, site: str = "google") -> str:
    from urllib.parse import quote_plus
    q = quote_plus(requete)
    urls = {"google": f"https://www.google.com/search?q={q}",
            "youtube": f"https://www.youtube.com/results?search_query={q}",
            "maps": f"https://www.google.com/maps/search/{q}",
            "amazon": f"https://www.amazon.fr/s?k={q}",
            "wikipedia": f"https://fr.wikipedia.org/w/index.php?search={q}"}
    webbrowser.open(urls.get(site, urls["google"]))
    return f"Recherche '{requete}' ouverte sur {site}."


# --- son / média ------------------------------------------------------------
def _toucher(nom: str, fois: int = 1) -> None:
    _press(VK[nom], fois)


@tool("volume", "Règle le volume du PC : monter, baisser, muet (couper le son), retablir (remettre le son), ou niveau (0-100).",
      {"action": {"type": "string", "enum": ["monter", "baisser", "muet", "retablir", "niveau"]},
       "niveau": {"type": "integer", "description": "0 à 100, pour l'action 'niveau'."}},
      ["action"], court="Volume du PC : monter, baisser, muet (couper), retablir (remettre le son) ou niveau 0-100.")
def volume(action: str, niveau: int = 50) -> str:
    action = {"couper": "muet", "mute": "muet", "remettre": "retablir", "unmute": "retablir", "augmenter": "monter",
              "diminuer": "baisser", "regler": "niveau"}.get(_norm(action), _norm(action))
    if action not in ("monter", "baisser", "muet", "retablir", "niveau"):
        return f"ERREUR : action inconnue « {action} » (monter, baisser, muet, retablir, niveau)."
    s = son.ouvrir()
    if action in ("muet", "retablir"):
        veut = action == "muet"
        if s is None:                               # sans l'état réel : monter d'un cran remet toujours le son, la touche
            _toucher("volume_haut")                 # muet, elle, bascule ; on part donc d'un son remis
            _toucher("volume_bas")
            if veut:
                _toucher("volume_muet")
            return ("Je coupe le son" if veut else "Je remets le son") + ".\n[détail] touches envoyées, état non vérifié."
        if s.coupe() == veut:
            return "Le son est déjà coupé." if veut else "Le son n'était pas coupé."
        if s.coupe(veut) != veut:
            return "ERREUR : Windows n'a pas changé l'état du son."
        return "Son coupé." if veut else "Son remis."
    if s is None:
        if action == "monter":
            _toucher("volume_haut", 5)
        elif action == "baisser":
            _toucher("volume_bas", 5)
        else:
            niveau = max(0, min(100, int(niveau)))
            _toucher("volume_bas", 50)              # chaque pas = 2 %
            _toucher("volume_haut", niveau // 2)
            return f"Volume réglé à {niveau} %."
        return "Volume monté." if action == "monter" else "Volume baissé."
    avant = s.niveau()
    n = s.niveau(avant + 10 if action == "monter" else avant - 10 if action == "baisser" else int(niveau))
    if n and action != "baisser" and s.coupe():
        s.coupe(False)                              # comme la touche du clavier : monter remet le son
    if action == "monter" and avant >= 100:
        return "Le volume est déjà au maximum."
    return f"Volume à {n} %."


# Sessions de lecture de Windows (Spotify, navigateur, VLC du Store…) : l'état vrai, lu et changé par PowerShell
# (environ 1 s) ; sert à lever le doute quand le son seul ne suffit pas.
_SESSIONS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$m=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function A($o,$t){$k=$m.MakeGenericMethod($t).Invoke($null,@($o));[void]$k.Wait(3000);$k.Result}
$T=[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$g=A ($T::RequestAsync()) $T
$l=@($g.GetSessions()); if($l.Count -eq 0){'[AUCUNE]';exit}
$j=@($l|?{[string]$_.GetPlaybackInfo().PlaybackStatus -eq 'Playing'})
if('%s' -eq 'pause'){ if($j.Count -eq 0){'[DEJA]';exit}; $r=$true; foreach($s in $j){ if(-not (A ($s.TryPauseAsync()) ([bool]))){$r=$false} } }
else { if($j.Count -gt 0){'[DEJA]';exit}; $s=$g.GetCurrentSession(); if(-not $s){$s=$l[0]}; $r=A ($s.TryPlayAsync()) ([bool]) }
if($r){'[OK]'}else{'[REFUS]'}
"""


def _session(quoi: str) -> str:
    """Pause ou lecture par les sessions de Windows : OK, DEJA, AUCUNE, REFUS, ou '' si on ne sait pas."""
    if not IS_WIN:
        return ""
    try:
        m = re.search(r"\[(OK|DEJA|AUCUNE|REFUS)\]", _powershell(_SESSIONS % quoi, timeout=8))
        return m.group(1) if m else ""
    except Exception as e:
        print(f"[média] {type(e).__name__}: {e}")
        return ""


def _du_son(s, duree: float = 0.24) -> bool:
    """Du son sort-il en ce moment ?"""
    fin = time.monotonic() + duree
    while True:
        if s.pic() > 0.0002:
            return True
        if time.monotonic() >= fin:
            return False
        time.sleep(0.04)


@tool("media", "Contrôle la lecture en cours (Spotify, YouTube, VLC...) : pause, lecture (reprendre), suivant, precedent, stop. "
      "lecture_pause bascule sans regarder l'état.",
      {"action": {"type": "string", "enum": ["pause", "lecture", "suivant", "precedent", "stop", "lecture_pause"]}}, ["action"],
      court="Lecture en cours (Spotify, YouTube, VLC) : pause, lecture (reprendre), suivant, precedent, stop.")
def media(action: str) -> str:
    action = {"play": "lecture", "reprendre": "lecture"}.get(action, action)
    if action not in ("pause", "lecture"):
        _toucher(action)
        return {"suivant": "Suivant.", "precedent": "Précédent.", "stop": "Lecture arrêtée."}.get(action, f"Média : {action}.")
    veut_son = action == "lecture"
    bien, rien = ("Je reprends.", "Il n'y a rien à reprendre.") if veut_son else ("Pause.", "Rien n'est en lecture.")
    s = son.ouvrir()
    if s is not None and getattr(s, "p", True) is None:
        s = None
    if s is not None and _du_son(s) != veut_son:    # la touche bascule : sûre seulement dans ce sens
        _toucher("lecture_pause")
        if bureau.attendre(lambda: _du_son(s) == veut_son, 1.6, 0.05):
            return bien
    etat = _session(action)                         # doute levé par l'état vrai des lecteurs
    if etat == "DEJA":
        return "C'est déjà en lecture." if veut_son else rien
    if etat in ("OK", "AUCUNE"):
        return bien if etat == "OK" else rien
    if etat == "REFUS":
        return "ERREUR : le lecteur n'a pas obéi."
    if s is None:
        _toucher("lecture_pause")
        return f"{bien}\n[détail] touche envoyée, état non vérifié."
    return "ERREUR : je n'arrive pas à savoir si la lecture a changé."


# --- clavier / écran / fenêtres --------------------------------------------
COLLER_AU_DELA = 300            # au-delà (ou sur plusieurs lignes) : collage, plus rapide et sans Entrée au milieu
RENDRE_APRES = 1.5              # secondes avant de rendre le presse-papiers : un logiciel lent colle encore l'ancien sinon


_prete: dict = {"mien": None, "ancien": ""}      # ce qu'on a mis dans le presse-papiers, et ce qu'on doit y remettre


def _rendre_presse_papiers(ancien: str, le_mien: str) -> None:
    """Remet l'ancien texte plus tard, sans bloquer, et seulement si rien d'autre n'a été copié entre-temps."""
    import threading
    net = lambda s: str(s or "").replace("\r\n", "\n")
    if _prete["mien"] is not None and net(ancien) == net(_prete["mien"]):
        ancien = _prete["ancien"]                   # deux textes à la suite : c'est le sien qu'il faut rendre, pas le nôtre
    moi = {"mien": le_mien, "ancien": ancien}
    _prete.update(moi)

    def plus_tard() -> None:
        import pyperclip
        time.sleep(RENDRE_APRES)
        if _prete != moi:
            return                                  # un autre texte a été collé depuis : il s'en charge
        try:
            if ancien and net(pyperclip.paste()) == net(le_mien):
                pyperclip.copy(ancien)
        except Exception:
            pass
        _prete.update(mien=None, ancien="")
    threading.Thread(target=plus_tard, daemon=True).start()


def _accord_frappe(a: dict) -> str:
    """Taper puis Entrée dans une messagerie, c'est envoyer : accord, sauf s'il l'a dit lui-même."""
    from .gestes import question_envoi
    if bureau.ecran is None or not (a.get("entree") or "\n" in str(a.get("texte") or "")):
        return ""
    f = bureau.cible(touche=True)
    if f and not a.get("entree") and not str(a.get("texte")).endswith("\n") and f.exe not in bureau.TERMINAUX:
        return ""                       # collé d'un bloc : seules les lignes données à un terminal s'exécutent
    return question_envoi(f) if f else ""


def _noter_frappe(quoi: str, f, reversible: bool) -> None:
    """« Annule ça » juste après une frappe ou une mise en forme : Ctrl+Z là où elle est partie, pas l'action d'avant."""
    from . import annulation
    ici = runtime.demande

    def defaire() -> None:
        if runtime.demande - ici > 1 or bureau.viser(f) or not bureau.ecran.appuyer("ctrl+z"):
            raise RuntimeError("la fenêtre a changé entre-temps")
    annulation.record(quoi, defaire if reversible else None)


def _accord_raccourci(a: dict) -> str:
    from .gestes import question_touches
    return question_touches(str(a.get("touches") or ""))


@tool("taper_texte", "Tape du texte au clavier dans la fenêtre active, à l'endroit du curseur (dictée).",
      {"texte": {"type": "string"},
       "entree": {"type": "boolean", "description": "Appuyer sur Entrée à la fin."}}, ["texte"],
      confirm=_accord_frappe, always=True,
      court="Tape du texte à l'endroit du curseur, dans la fenêtre active.")
def taper_texte(texte: str, entree: bool = False) -> str:
    e = bureau.ecran
    if e is None:
        return "ERREUR : disponible uniquement sous Windows."
    texte = str(texte or "")
    if not texte and not entree:
        return "ERREUR : rien à taper."
    f = bureau.cible(touche=True)
    if f is None:
        return "ERREUR : aucune fenêtre ouverte où écrire."
    souci = "" if f.classe in bureau.SHELL else bureau.viser(f)
    if souci:
        return f"ERREUR : {souci}"
    if len(texte) <= COLLER_AU_DELA and "\n" not in texte.strip("\n"):
        fin = "\n" * (len(texte) - len(texte.rstrip("\n")))
        ok = e.ecrire(texte.rstrip("\n")) if texte.rstrip("\n") else True
        if fin:
            ok = e.appuyer("entree", len(fin)) and ok
    else:
        import pyperclip
        try:
            ancien = pyperclip.paste()
        except Exception:
            ancien = ""
        pyperclip.copy(texte)
        ok = e.appuyer("maj+inser" if f.exe in bureau.TERMINAUX else "ctrl+v")
        time.sleep(0.15)
        _rendre_presse_papiers(ancien, texte)
    if ok and entree:
        ok = e.appuyer("entree")
    if not ok:
        return f"ERREUR : Windows a bloqué la frappe dans {bureau.nom(f)}."
    _noter_frappe(f"texte tapé dans {bureau.nom(f)}", f, not entree and "\n" not in texte)
    return f"Texte tapé dans {bureau.nom(f)}."


@tool("raccourci_clavier",
      "Envoie un raccourci ou une touche à la fenêtre active (ex: 'ctrl+s', 'alt+tab', 'win+d', 'enter', "
      "'tab', 'down', 'f5', 'esc'). 'repetitions' pour appuyer plusieurs fois.",
      {"touches": {"type": "string"}, "repetitions": {"type": "integer"}}, ["touches"],
      confirm=_accord_raccourci, always=True)
def raccourci_clavier(touches: str, repetitions: int = 1) -> str:
    e = bureau.ecran
    if e is None:
        return "ERREUR : disponible uniquement sous Windows."
    try:
        codes = bureau.touches(touches)
    except ValueError as err:
        return f"ERREUR : {err}."
    if 0x5B not in codes:                           # un raccourci « win+… » s'adresse à Windows, pas à une fenêtre
        f = bureau.cible(touche=True)
        souci = "aucune fenêtre ouverte." if f is None else "" if f.classe in bureau.SHELL else bureau.viser(f)
        if souci:
            return f"ERREUR : {souci}"
    if not e.appuyer(touches, max(1, min(int(repetitions), 50))):
        return "ERREUR : Windows a bloqué ce raccourci."
    if 0x5B not in codes and re.fullmatch(r"(?:ctrl|control) ?\+ ?" + ("[gbiuvxelrjq125]" if f.exe == "winword" else "[gbiuvx]"),
                                          touches.strip().lower()):
        _noter_frappe(f"mise en forme dans {bureau.nom(f)}" if touches.strip()[-1].lower() not in "vx" else
                      f"{touches} dans {bureau.nom(f)}", f, True)
    return f"Raccourci envoyé : {touches}"


@tool("presse_papiers", "Lit ou remplace le contenu du presse-papiers.",
      {"action": {"type": "string", "enum": ["lire", "ecrire"]}, "texte": {"type": "string"}}, ["action"])
def presse_papiers(action: str, texte: str = "") -> str:
    import pyperclip
    if action == "ecrire":
        pyperclip.copy(texte)
        return "Copié dans le presse-papiers."
    return pyperclip.paste()[:8000] or "(presse-papiers vide)"


def window_box(titre: str):
    """Met la fenêtre au premier plan, en plein écran (agrandie), et renvoie son rectangle à l'écran.
    Une fenêtre toujours agrandie a toujours la même disposition : c'est ce qui rend des clics rejouables."""
    import pygetwindow as gw
    wins = [w for w in gw.getAllWindows() if w.title.strip() and _norm(titre) in _norm(w.title)]
    if not wins:
        raise LookupError(f"aucune fenêtre contenant « {titre} »")
    w = min(wins, key=lambda x: len(x.title))
    try:
        if w.isMinimized:
            w.restore()
        if not w.isMaximized:
            w.maximize()
        w.activate()
    except Exception:
        pass
    time.sleep(0.5)
    left, top = max(0, w.left), max(0, w.top)
    return left, top, max(200, w.width - (left - w.left) * 2), max(200, w.height - (top - w.top) * 2)


def window_scale(width: int, height: int) -> float:
    """Rapport entre les pixels de la fenêtre et ceux de l'image fournie au modèle (1568 au plus)."""
    return max(width, height) / 1568 if max(width, height) > 1568 else 1.0


@tool("capture_ecran",
      "Prend une capture d'écran et te la montre, pour voir ce qui est affiché. Avec 'fenetre' (partie du "
      "titre), la fenêtre est d'abord mise en plein écran et l'image ne montre qu'elle : c'est le mode à "
      "utiliser pour piloter un logiciel à la souris, en redonnant le même 'fenetre' à l'outil souris. "
      "'enregistrer' = true pour aussi la sauvegarder dans Images.",
      {"enregistrer": {"type": "boolean"},
       "fenetre": {"type": "string", "description": "Partie du titre de la fenêtre à capturer seule."}})
def capture_ecran(enregistrer: bool = False, fenetre: str = ""):
    from PIL import ImageGrab
    if fenetre:
        try:
            left, top, width, height = window_box(fenetre)
        except LookupError as e:
            return f"ERREUR : {e}."
        img = ImageGrab.grab(bbox=(left, top, left + width, top + height))
        img.thumbnail((1568, 1568))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=80)
        return {"text": f"Fenêtre « {fenetre} » en plein écran, image de {img.width}x{img.height}. Utilise ces "
                        f"coordonnées avec l'outil souris en lui donnant fenetre=\"{fenetre}\".",
                "image_b64": base64.standard_b64encode(buf.getvalue()).decode(), "media_type": "image/jpeg"}
    img = ImageGrab.grab()
    msg = f"Capture d'écran ({img.width}x{img.height})."
    if enregistrer:
        from .files import resolve
        path = resolve("images") / f"capture_{time.strftime('%Y%m%d_%H%M%S')}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        img.save(path)
        msg += f" Enregistrée : {path}"
    global SCREEN_SCALE
    full = img.width
    img.thumbnail((1568, 1568))
    SCREEN_SCALE = full / img.width
    msg += f" Image fournie en {img.width}x{img.height} : utilise ces coordonnées avec l'outil souris."
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=80)
    return {"text": msg, "image_b64": base64.standard_b64encode(buf.getvalue()).decode(),
            "media_type": "image/jpeg"}


@tool("fenetres", "Liste les fenêtres ouvertes, ou en active / réduit / agrandit / ferme une par son titre (sans titre : "
      "la fenêtre active).",
      {"action": {"type": "string", "enum": ["lister", "activer", "reduire", "agrandir", "fermer"]},
       "titre": {"type": "string", "description": "Partie du titre de la fenêtre ; vide = la fenêtre active."}}, ["action"],
      court="Fenêtres ouvertes : lister, activer, reduire, agrandir, fermer (titre vide = fenêtre active).")
def fenetres(action: str, titre: str = "") -> str:
    e = bureau.ecran
    if e is None:
        return "ERREUR : disponible uniquement sous Windows."
    if action == "lister":
        return "\n".join(f"- {f.titre}" + (" (réduite)" if f.reduite else "") for f in bureau.ouvertes()) or "Aucune fenêtre."
    titre = str(titre or "").strip()
    f = bureau.chercher(titre) if titre else bureau.cible()
    if f is None:
        return f"ERREUR : aucune fenêtre contenant « {titre} »." if titre else "ERREUR : aucune fenêtre ouverte."
    if action == "activer":
        return f"{bureau.nom(f)} est devant.\n[détail] « {f.titre} »" if e.activer(f.hwnd) else \
            f"ERREUR : Windows n'a pas voulu mettre {bureau.nom(f)} devant."
    if action == "fermer":
        fin = bureau.fermer_propre(f)
        if fin == "fermee":
            return f"Fenêtre fermée : {f.titre}"
        return f"ERREUR : « {f.titre[:60]} » n'est pas encore fermée : " + (
            "elle te pose une question, sans doute pour enregistrer." if fin == "question" else "elle attend peut-être une réponse.")
    if action not in ("reduire", "agrandir"):
        return f"ERREUR : action inconnue « {action} »."
    e.montrer(f.hwnd, action)
    if not bureau.attendre(lambda: e.etat(f.hwnd) == ("reduite" if action == "reduire" else "agrandie")):
        return f"ERREUR : {bureau.nom(f)} n'a pas changé de taille."
    return f"{bureau.nom(f)} : " + ("réduit." if action == "reduire" else "agrandi.")


# --- informations / commandes ----------------------------------------------
@tool("infos_systeme", "État du PC : processeur, mémoire, disques, batterie, processus les plus gourmands.")
def infos_systeme() -> str:
    import platform
    import psutil
    vm = psutil.virtual_memory()
    lines = [f"Système : {platform.system()} {platform.release()} ({platform.node()})",
             f"Processeur : {psutil.cpu_percent(interval=0.5)} % ({psutil.cpu_count()} cœurs)",
             f"Mémoire : {vm.percent} % utilisée ({vm.used / 2**30:.1f} / {vm.total / 2**30:.1f} Go)"]
    for part in psutil.disk_partitions():
        try:
            u = psutil.disk_usage(part.mountpoint)
            lines.append(f"Disque {part.device} : {u.percent} % ({u.free / 2**30:.0f} Go libres)")
        except OSError:
            pass
    bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if bat:
        lines.append(f"Batterie : {bat.percent:.0f} % ({'en charge' if bat.power_plugged else 'sur batterie'})")
    procs = []
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            procs.append((p.info["memory_info"].rss, p.info["name"]))
        except Exception:
            pass
    top = sorted(procs, reverse=True)[:5]
    lines.append("Plus gourmands en mémoire : " + ", ".join(f"{n} ({m / 2**20:.0f} Mo)" for m, n in top))
    return "\n".join(lines)


BLOCKED = re.compile(
    r"format-volume|\bformat\s+[a-z]:|remove-item\b.*\s[a-z]:\\\\?\s*(-|$)|rd\s+/s\s+/q\s+[a-z]:\\\\?\s*$|"
    r"del\s+/[sq].*[a-z]:\\\\\*|clear-disk|diskpart|bcdedit|reg\s+delete\s+hk(lm|cr)|"
    r"set-executionpolicy|invoke-expression.*downloadstring|\biex\b.*\bnet\.webclient", re.I)


def _question_powershell(a: dict):
    commande = str(a.get("commande") or "")
    if BLOCKED.search(commande):                    # de toute façon refusée : pas la peine de demander
        return ""
    from .. import accords
    quoi = accords.commande_risquee(commande)       # 22/12 : ce qui efface, arrête ou change le système, à chaque fois
    if quoi:
        return f"Je lance une commande {quoi}, d'accord ?", commande[:300]
    if bool((runtime.config.get("securite") or {}).get("confirmations", False)):
        return "J'exécute cette commande PowerShell ?", commande[:300]
    return ""


@tool("executer_powershell",
      "Exécute une commande PowerShell sur le PC et renvoie sa sortie. À utiliser quand aucun autre outil "
      "ne convient (réglages Windows, réseau, installation via winget, etc.).",
      {"commande": {"type": "string"}}, ["commande"],
      confirm=lambda a: _question_powershell(a))
def executer_powershell(commande: str) -> str:
    if BLOCKED.search(commande):
        return "ERREUR : commande refusée par la sécurité de Jarvis (opération destructrice)."
    return _powershell(commande)


def _shutdown(*args: str) -> int:
    """Code de retour de shutdown.exe : 0 fait, 1190 déjà prévu, 1116 rien à annuler."""
    return subprocess.run(["shutdown", *args], capture_output=True, timeout=15, creationflags=NO_WINDOW).returncode


def _question_alimentation(a: dict) -> str:
    """0.45 : éteindre, redémarrer ou mettre en veille demande toujours l'accord, même si c'est le modèle qui le décide."""
    verbe = {"eteindre": "J'éteins le PC", "redemarrer": "Je redémarre le PC", "veille": "Je mets le PC en veille"}.get(a["action"])
    if not verbe or getattr(accorde, "outil", "") == "alimentation":
        return ""
    try:
        mn = int(a.get("minutes") or 0)
    except (TypeError, ValueError):
        mn = 0
    return f"{verbe}{f' dans {mn} minutes' if mn and a['action'] != 'veille' else ''} ?"


@tool("alimentation", "Verrouille la session, met en veille, redémarre ou éteint le PC.",
      {"action": {"type": "string", "enum": ["verrouiller", "veille", "redemarrer", "eteindre", "annuler"]},
       "minutes": {"type": "integer", "description": "Délai avant d'éteindre ou de redémarrer (défaut 30 secondes)."}},
      ["action"], confirm=_question_alimentation, always=True)
def alimentation(action: str, minutes: int = 0) -> str:
    if not IS_WIN:
        return "ERREUR : disponible uniquement sous Windows."
    if action in ("verrouiller", "veille"):
        subprocess.Popen({"verrouiller": "rundll32.exe user32.dll,LockWorkStation",
                          "veille": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0"}[action], shell=True)
        return f"Fait : {action}."
    if action == "annuler":
        code = _shutdown("/a")
        return ("Fait : annuler." if code == 0 else "Aucune extinction n'était prévue." if code == 1116
                else f"ERREUR : Windows a refusé d'annuler (code {code}).")
    delai = max(30, int(minutes or 0) * 60)
    commande = ("/s" if action == "eteindre" else "/r", "/t", str(delai))
    code = _shutdown(*commande)
    if code == 1190:                                # une extinction est déjà prévue : la nouvelle la remplace
        _shutdown("/a")
        code = _shutdown(*commande)
    if code != 0:
        return f"ERREUR : Windows a refusé (code {code}), le PC reste allumé."
    return f"{action} dans {f'{minutes} minutes' if delai > 30 else '30 secondes'} (dites 'annule l'extinction' pour annuler)."


from .registry import TOOLS as _TOOLS  # noqa: E402

_TOOLS["ouvrir_application"].func = _verified_launch
