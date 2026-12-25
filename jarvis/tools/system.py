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

from .files import _norm
from .registry import runtime, tool

IS_WIN = sys.platform == "win32"
SCREEN_SCALE = 1.0      # pixels écran par pixel de la dernière capture envoyée au modèle

if IS_WIN:              # coordonnées souris et captures en pixels réels, quel que soit le zoom Windows
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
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
               "installer", "installation", "studio", "center", "centre", "new", "nouveau", "game", "games", "jeux"}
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
            s = 0.8 + 0.19 * min(len(key), len(want)) / max(len(key), len(want))
        else:
            s = difflib.SequenceMatcher(None, want, key).ratio()
            if key[:1] != want[:1] and key[-3:] != want[-3:]:
                s -= 0.1                                     # ni le début ni la fin en commun : peu probable
        if s > score:
            best, score = key, s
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
      "l'outil cherche lui-même dans le menu Démarrer, le Bureau et les dossiers de programmes, et vérifie.",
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
    close = difflib.get_close_matches(squash(nom), list(catalog), n=5, cutoff=0.45)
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


@tool("fermer_application", "Ferme un logiciel par son nom de processus (ex: 'chrome', 'notepad').",
      {"nom": {"type": "string"}}, ["nom"],
      confirm=lambda a: f"Fermer {a['nom']} ? Le travail non enregistré sera perdu.")
def fermer_application(nom: str) -> str:
    import psutil
    key = _norm(nom).removesuffix(".exe")
    killed = 0
    for p in psutil.process_iter(["name"]):
        pname = _norm(p.info["name"] or "").removesuffix(".exe")
        if pname and (pname == key or key in pname):
            try:
                p.terminate()
                killed += 1
            except psutil.Error:
                pass
    if not killed:
        return f"Aucun processus trouvé pour '{nom}'."
    time.sleep(1.5)                                                  # vérification, puis arrêt forcé si besoin
    left = [p for p in psutil.process_iter(["name"])
            if (lambda n: n and (n == key or key in n))(_norm(p.info["name"] or "").removesuffix(".exe"))]
    for p in left:
        try:
            p.kill()
        except psutil.Error:
            pass
    from . import annulation
    annulation.record(f"fermeture de {nom}", None)
    return f"{nom} fermé et vérifié ({killed} processus)" + (", arrêt forcé nécessaire." if left else ".")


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
@tool("volume", "Règle le volume du PC : monter, baisser, couper/rétablir, ou fixer un niveau (0-100).",
      {"action": {"type": "string", "enum": ["monter", "baisser", "muet", "niveau"]},
       "niveau": {"type": "integer", "description": "0 à 100, pour l'action 'niveau'."}},
      ["action"])
def volume(action: str, niveau: int = 50) -> str:
    if action == "monter":
        _press(VK["volume_haut"], 5)
    elif action == "baisser":
        _press(VK["volume_bas"], 5)
    elif action == "muet":
        _press(VK["volume_muet"])
    else:
        niveau = max(0, min(100, int(niveau)))
        _press(VK["volume_bas"], 50)       # chaque pas = 2 %
        _press(VK["volume_haut"], niveau // 2)
        return f"Volume réglé à {niveau} %."
    return f"Volume : {action}."


@tool("media", "Contrôle la lecture en cours (Spotify, YouTube, VLC...).",
      {"action": {"type": "string", "enum": ["lecture_pause", "suivant", "precedent", "stop"]}}, ["action"])
def media(action: str) -> str:
    _press(VK[action])
    return f"Média : {action}."


# --- clavier / écran / fenêtres --------------------------------------------
@tool("taper_texte", "Tape du texte au clavier dans la fenêtre active (dictée).",
      {"texte": {"type": "string"},
       "entree": {"type": "boolean", "description": "Appuyer sur Entrée à la fin."}}, ["texte"])
def taper_texte(texte: str, entree: bool = False) -> str:
    import pyautogui
    import pyperclip
    old = ""
    try:
        old = pyperclip.paste()
    except Exception:
        pass
    pyperclip.copy(texte)           # collage : fiable avec les accents
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.15)
    if entree:
        pyautogui.press("enter")
    try:
        pyperclip.copy(old)
    except Exception:
        pass
    return "Texte tapé."


@tool("raccourci_clavier",
      "Envoie un raccourci ou une touche à la fenêtre active (ex: 'ctrl+s', 'alt+tab', 'win+d', 'enter', "
      "'tab', 'down', 'f5', 'esc'). 'repetitions' pour appuyer plusieurs fois.",
      {"touches": {"type": "string"}, "repetitions": {"type": "integer"}}, ["touches"])
def raccourci_clavier(touches: str, repetitions: int = 1) -> str:
    import pyautogui
    keys = [k.strip().lower() for k in touches.split("+") if k.strip()]
    keys = [{"windows": "win", "entree": "enter", "echap": "esc", "suppr": "delete", "maj": "shift"}.get(k, k)
            for k in keys]
    for _ in range(max(1, min(int(repetitions), 50))):
        pyautogui.hotkey(*keys)
    return f"Raccourci envoyé : {'+'.join(keys)}"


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


@tool("fenetres", "Liste les fenêtres ouvertes, ou en active / réduit / agrandit / ferme une par son titre.",
      {"action": {"type": "string", "enum": ["lister", "activer", "reduire", "agrandir", "fermer"]},
       "titre": {"type": "string", "description": "Partie du titre de la fenêtre."}}, ["action"])
def fenetres(action: str, titre: str = "") -> str:
    import pygetwindow as gw
    wins = [w for w in gw.getAllWindows() if w.title.strip()]
    if action == "lister":
        return "\n".join(f"- {w.title}" for w in wins) or "Aucune fenêtre."
    match = [w for w in wins if _norm(titre) in _norm(w.title)]
    if not match:
        return f"ERREUR : aucune fenêtre contenant '{titre}'."
    w = match[0]
    if action == "activer":
        if w.isMinimized:
            w.restore()
        w.activate()
    elif action == "reduire":
        w.minimize()
    elif action == "agrandir":
        w.maximize()
    elif action == "fermer":
        w.close()
    return f"{action} : {w.title}"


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


@tool("executer_powershell",
      "Exécute une commande PowerShell sur le PC et renvoie sa sortie. À utiliser quand aucun autre outil "
      "ne convient (réglages Windows, réseau, installation via winget, etc.).",
      {"commande": {"type": "string"}}, ["commande"],
      confirm=lambda a: ("J'exécute cette commande PowerShell ?", a["commande"][:300]))
def executer_powershell(commande: str) -> str:
    if BLOCKED.search(commande):
        return "ERREUR : commande refusée par la sécurité de Jarvis (opération destructrice)."
    return _powershell(commande)


@tool("alimentation", "Verrouille la session, met en veille, redémarre ou éteint le PC.",
      {"action": {"type": "string", "enum": ["verrouiller", "veille", "redemarrer", "eteindre", "annuler"]}},
      ["action"],
      confirm=lambda a: f"Confirmer : {a['action']} l'ordinateur ?" if a["action"] in ("redemarrer", "eteindre", "veille") else "")
def alimentation(action: str) -> str:
    if not IS_WIN:
        return "ERREUR : disponible uniquement sous Windows."
    cmds = {"verrouiller": "rundll32.exe user32.dll,LockWorkStation",
            "veille": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
            "redemarrer": "shutdown /r /t 30", "eteindre": "shutdown /s /t 30", "annuler": "shutdown /a"}
    subprocess.Popen(cmds[action], shell=True)
    if action in ("redemarrer", "eteindre"):
        return f"{action} dans 30 secondes (dites 'annule l'extinction' pour annuler)."
    return f"Fait : {action}."


from .registry import TOOLS as _TOOLS  # noqa: E402

_TOOLS["ouvrir_application"].func = _verified_launch
