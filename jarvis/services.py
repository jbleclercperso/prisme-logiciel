"""Les services dont Jarvis a besoin : état, démarrage automatique, relance, reprise après un redémarrage.

- Services suivis : Ollama (modèles locaux), la passerelle de Hermes, le serveur d'outils de Jarvis pour Hermes,
  ComfyUI (images et vidéos). Seuls ceux qui servent à cette installation sont surveillés.
- Garde : toutes les `periode` secondes, un service utile qui ne répond plus est relancé (3 essais, puis une pause
  de 10 minutes) ; la panne et le retour sont dits une fois.
- Démarrage avec Windows : une entrée dans la clé « Run » de la session (pas de droits d'administrateur).
- Reprise : `data/session.json` garde un battement et le travail en cours. Au lancement suivant, un arrêt brutal
  (coupure, redémarrage de Windows) est reconnu et le travail interrompu est proposé (« reprends »).
Tout écoute sur la machine seule ; `local_only` relève les réglages qui ouvriraient un service au réseau.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from . import config as _config
from . import hermes, local, ressources

D = {"actif": True, "periode": 60, "essais": 3, "repos": 600, "reprise": True}
LIBELLES = {"ollama": "Ollama (modèles locaux)", "hermes": "Hermes (tâches complexes)",
            "outils": "Outils de Jarvis pour Hermes", "comfyui": "ComfyUI (images et vidéos)"}
_garde: dict = {}                       # nom -> {"pannes": n, "pause": heure, "dit": bool}
_thread: threading.Thread | None = None
_lock = threading.Lock()


def settings(config: dict) -> dict:
    return {**D, **(config.get("services") or {})}


# --------------------------------------------------------------------------- ComfyUI
def comfy_desktop() -> list[str]:
    """ComfyUI Desktop installé sur ce PC : la commande qui lance son serveur seul, sans la fenêtre du logiciel
    (mêmes modèles, mêmes dossiers d'entrée et de sortie). [] s'il n'est pas installé."""
    if sys.platform != "win32":
        return []
    local_app = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    app = roaming / "Comfy Desktop"
    try:
        settings_ = json.loads((app / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings_ = {}
    try:
        installs = json.loads((app / "installations.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        installs = []
    roots = [(str(i.get("id") or ""), Path(str(i.get("installPath") or ""))) for i in installs if i.get("installPath")]
    base = Path(str(settings_.get("installDir") or local_app / "Comfy-Desktop" / "ComfyUI-Installs"))
    if base.is_dir():
        roots += [("", p) for p in sorted(base.iterdir()) if p.is_dir()]
    for inst, root in roots:
        python = root / "ComfyUI" / ".venv" / "Scripts" / "python.exe"
        main = root / "ComfyUI" / "main.py"
        if not (python.is_file() and main.is_file()):
            continue
        cmd = [str(python), "-s", str(main), "--port", "8189"]       # 8188 reste à Comfy Desktop
        paths = sorted((app / "instance-model-paths").glob(f"{inst or '*'}.yaml"))
        if paths:
            cmd += ["--extra-model-paths-config", str(paths[-1])]
        for key, flag in (("inputDir", "--input-directory"), ("outputDir", "--output-directory")):
            if settings_.get(key) and Path(settings_[key]).is_dir():
                cmd += [flag, str(settings_[key])]
        return cmd
    return []


def comfy_command(config: dict) -> str:
    """Comment lancer ComfyUI : creation.lancement s'il est réglé, sinon ComfyUI Desktop trouvé sur ce PC."""
    cmd = str((config.get("creation") or {}).get("lancement") or "").strip()
    if cmd:
        return cmd
    found = comfy_desktop()
    return subprocess.list2cmdline(found) if found else ""


def clean_env() -> dict:
    """Environnement d'un programme lancé par Jarvis, sans les bibliothèques graphiques que Jarvis ajoute pour sa
    reconnaissance vocale (cuDNN/cuBLAS de son .venv) : ComfyUI les chargeait à la place des siennes →
    « CUDNN_STATUS_SUBLIBRARY_VERSION_MISMATCH » et génération en échec."""
    root = str(Path(__file__).resolve().parent.parent).lower()
    env = {k: v for k, v in os.environ.items() if not (k.upper().startswith("VIRTUAL_ENV") or k.upper() == "PYTHONPATH")}
    env["PATH"] = os.pathsep.join(x for x in os.environ.get("PATH", "").split(os.pathsep)
                                  if x and not x.lower().startswith(root))
    env["PYTHONIOENCODING"] = "utf-8"
    return env


_comfy_proc: subprocess.Popen | None = None      # le serveur ComfyUI lancé par Jarvis (s'il y en a un)
_comfy_used = 0.0


def comfy_touch() -> None:
    """Une création vient d'utiliser ComfyUI : le serveur de Jarvis s'arrêtera après 10 min sans travail."""
    global _comfy_used
    _comfy_used = time.time()
    if _comfy_proc is not None and not any(t.name == "comfy-repos" for t in threading.enumerate()):
        threading.Thread(target=_comfy_idle, daemon=True, name="comfy-repos").start()


def _comfy_idle(idle: float = 600.0) -> None:
    global _comfy_proc
    while _comfy_proc is not None and _comfy_proc.poll() is None:
        time.sleep(30)
        if time.time() - _comfy_used > idle:
            comfy_stop()
            return


def comfy_stop() -> bool:
    """Arrête le serveur ComfyUI que Jarvis a lancé (jamais celui de Comfy Desktop)."""
    global _comfy_proc
    proc, _comfy_proc = _comfy_proc, None
    if proc is None or proc.poll() is not None:
        return False
    if ressources.ACTIF and ressources.ACTIF.endswith(":8189"):
        ressources.ACTIF = None
    try:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=20,
                       creationflags=0x08000000 if sys.platform == "win32" else 0)
        print("[services] ComfyUI de Jarvis arrêté (inactif).")
        return True
    except Exception as e:
        print(f"[services] arrêt de ComfyUI : {type(e).__name__}: {e}")
        return False


_orphelin = {"vu": 0.0}


def orphelin_comfy(config: dict, repos: float = 600.0) -> bool:
    """0.44 : un ComfyUI sur le port de Jarvis (8189) lancé par un Jarvis d'avant (relance, mise à jour) n'est plus
    surveillé et garde mémoire vive et carte graphique pour rien (vu le 20/12 : deux ComfyUI, 8188 et 8189).
    Arrêté s'il est inactif depuis `repos` secondes, ou tout de suite (inactif) si celui de JB (8188) répond."""
    import requests
    port = int((config.get("creation") or {}).get("port_jarvis") or 8189)
    if _comfy_proc is not None and _comfy_proc.poll() is None:
        return False                                    # le nôtre : _comfy_idle s'en occupe
    url = f"http://127.0.0.1:{port}"
    try:
        q = requests.get(url + "/queue", timeout=1.5).json()
    except Exception:
        _orphelin["vu"] = 0.0
        return False
    if q.get("queue_running") or q.get("queue_pending"):
        _orphelin["vu"] = time.time()
        return False
    _orphelin["vu"] = _orphelin["vu"] or time.time()
    mine = str((config.get("creation") or {}).get("comfyui_url") or "http://127.0.0.1:8188").rstrip("/")
    try:
        requests.get(mine + "/system_stats", timeout=1.5).raise_for_status()
        sien = True
    except Exception:
        sien = False
    if not sien and time.time() - _orphelin["vu"] < repos:
        return False
    import psutil
    for c in psutil.net_connections(kind="tcp"):
        if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN and c.pid:
            try:
                cmd = " ".join(psutil.Process(c.pid).cmdline()).lower()
            except psutil.Error:
                continue
            if "main.py" in cmd and f"--port {port}" in cmd:      # jamais autre chose que notre ComfyUI
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(c.pid)], capture_output=True, timeout=20,
                               creationflags=0x08000000 if sys.platform == "win32" else 0)
                if ressources.ACTIF and ressources.ACTIF.endswith(f":{port}"):
                    ressources.ACTIF = None
                print(f"[services] ComfyUI orphelin du port {port} arrêté (inactif, laissé par un Jarvis précédent).")
                _orphelin["vu"] = 0.0
                return True
    return False


def comfy_start(config: dict, wait: float = 180.0) -> bool:
    """Lance ComfyUI par la commande de `creation.lancement` (un .bat, ou une ligne de commande) et attend qu'il réponde."""
    if ressources.comfy_find(config):
        return True
    cmd = comfy_command(config)
    if not cmd:
        return False
    path = Path(cmd.strip('"')).expanduser()
    flags = 0x08000000 if sys.platform == "win32" else 0
    desktop = [] if str((config.get("creation") or {}).get("lancement") or "").strip() else comfy_desktop()
    try:
        if desktop:                                 # ComfyUI Desktop : son serveur seul, journal dans data/
            global _comfy_proc
            port = int((config.get("creation") or {}).get("port_jarvis") or 8189)
            desktop[desktop.index("--port") + 1] = str(port)
            log = open(_config.DATA / "comfyui.log", "ab")
            env = clean_env()
            _comfy_proc = subprocess.Popen(desktop, cwd=str(Path(desktop[2]).parent.parent), stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=log, creationflags=flags, env=env)
            ressources.ACTIF = f"http://127.0.0.1:{port}"
            print(f"[services] ComfyUI lancé par Jarvis sur le port {port} (8188 reste libre pour Comfy Desktop).")
            comfy_touch()
        elif path.is_file():
            if sys.platform == "win32" and path.suffix.lower() in (".bat", ".cmd"):
                args = ["cmd", "/c", str(path)]
            elif path.suffix.lower() == ".py":
                args = [sys.executable, str(path)]
            else:
                args = [str(path)]
            subprocess.Popen(args, cwd=str(path.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=flags)
        else:
            subprocess.Popen(cmd, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=flags)
    except OSError as e:
        print(f"[services] ComfyUI : {type(e).__name__}: {e}")
        return False
    end = time.time() + wait
    while time.time() < end:
        if ressources.comfy_find(config):
            return True
        time.sleep(2.0)
    return False


# --------------------------------------------------------------------------- état et relance
def utiles(config: dict) -> list[str]:
    """Les services que cette installation doit garder en marche."""
    out = []
    h = bool((config.get("hermes") or {}).get("actif", True)) and bool(hermes.program())
    if (config["cerveau"].get("fournisseur") in _config.LOCAL or h) and local.program():
        out.append("ollama")
    if h and hermes.key():
        out += ["hermes", "outils"]
    if comfy_command(config) and (config.get("creation") or {}).get("demarrage") == "toujours":
        out.append("comfyui")
    return out


def _outils_ok(config: dict) -> bool:
    import socket
    from . import mcp_serveur
    try:
        with socket.create_connection(("127.0.0.1", mcp_serveur.port(config)), timeout=1.5):
            return True
    except OSError:
        return False


def en_marche(config: dict, name: str) -> bool:
    if name == "ollama":
        return local.version(config) is not None
    if name == "hermes":
        return hermes.health(config)
    if name == "outils":
        return _outils_ok(config)
    if name == "comfyui":
        return ressources.comfy(config, timeout=2.0) is not None
    return False


def relancer(config: dict, name: str) -> bool:
    """Relance un service arrêté. True s'il répond à la fin."""
    try:
        if name == "ollama":
            return local.start(config)
        if name == "hermes":
            return hermes.start(config)
        if name == "outils":
            from . import mcp_serveur
            return mcp_serveur.start(config) and _outils_ok(config)
        if name == "comfyui":
            return comfy_start(config)
    except Exception as e:
        print(f"[services] {name} : {type(e).__name__}: {e}")
    return False


def etat(config: dict) -> list[dict]:
    """État de chaque service : [{nom, libelle, utile, installe, ok, detail}]."""
    need = utiles(config)
    out = []
    for name in ("ollama", "hermes", "outils", "comfyui"):
        ok = en_marche(config, name)
        if name == "ollama":
            installed = bool(local.program()) or ok
            detail = (f"version {local.version(config)}" if ok else
                      "arrêté" if installed else "pas installé (Installer-local.bat)")
        elif name == "hermes":
            installed = bool(hermes.program()) or ok
            detail = ("en marche" if ok else "arrêtée" if installed else "pas installé (Installer-hermes.bat)")
        elif name == "outils":
            installed = bool(hermes.key())
            detail = "en marche" if ok else "arrêté" if installed else "sans objet (Hermes pas installé)"
        else:
            installed = bool(comfy_command(config)) or ok
            detail = ("en marche" if ok else
                      "arrêté (lancé à la première création)" if installed else
                      "arrêté ; pour que je le lance moi-même : creation.lancement dans config.yaml")
        g = _garde.get(name) or {}
        if not ok and g.get("pannes", 0) >= settings(config)["essais"]:
            detail += f" ; {g['pannes']} relances sans succès"
        out.append({"nom": name, "libelle": LIBELLES[name], "utile": name in need, "installe": installed,
                    "ok": ok, "detail": detail})
    return out


def text(states: list[dict]) -> str:
    return "\n".join(f"- {s['libelle']} : {s['detail']}" + ("" if s["utile"] or s["ok"] else " (pas nécessaire ici)")
                     for s in states)


def tick(config: dict, notify=None, now: float | None = None) -> list[str]:
    """Un tour de garde : relance ce qui est utile et arrêté. Renvoie ce qui s'est passé (dit par notify)."""
    s = settings(config)
    now = now or time.time()
    events = []
    with _lock:
        for name in utiles(config):
            g = _garde.setdefault(name, {"pannes": 0, "pause": 0.0, "dit": False})
            if en_marche(config, name):
                if g["dit"]:
                    events.append(f"{LIBELLES[name]} est reparti.")
                g.update(pannes=0, pause=0.0, dit=False)
                continue
            if now < g["pause"]:
                continue
            if relancer(config, name):
                print(f"[services] {name} relancé.")
                if g["dit"]:
                    events.append(f"{LIBELLES[name]} est reparti.")
                g.update(pannes=0, pause=0.0, dit=False)
                continue
            g["pannes"] += 1
            if g["pannes"] >= s["essais"]:
                g["pause"] = now + s["repos"]
                if not g["dit"]:
                    g["dit"] = True
                    events.append(f"{LIBELLES[name]} ne répond plus et je n'arrive pas à le relancer. "
                                  "Je réessaierai dans quelques minutes.")
    try:
        orphelin_comfy(config)
    except Exception as e:
        print(f"[services] ComfyUI orphelin : {type(e).__name__}: {e}")
    for e in events:
        if notify is not None:
            try:
                notify(e)
            except Exception:
                pass
    return events


def start(core) -> bool:
    """Lance la garde des services et le battement de la session."""
    global _thread
    config = core.config
    if _thread is not None and _thread.is_alive():
        return False

    def loop() -> None:
        last = 0.0
        time.sleep(30)                              # le lancement s'occupe déjà du premier démarrage
        while True:
            try:
                battement()
                if settings(config)["actif"] and time.time() - last >= settings(config)["periode"]:
                    last = time.time()
                    tick(config, core.notify)
            except Exception as e:
                print(f"[services] {type(e).__name__}: {e}")
            time.sleep(30)

    _thread = threading.Thread(target=loop, daemon=True, name="services")
    _thread.start()
    return True


def attendre_session(config: dict, seconds: float = 20.0) -> None:
    """Lancé à l'ouverture de session Windows : Ollama se lance aussi de son côté ; on lui laisse le temps
    d'arriver avant de le lancer nous-mêmes (deux services se disputeraient le même port)."""
    if not local.program() or "ollama" not in utiles(config):
        return
    end = time.time() + seconds
    while time.time() < end and local.version(config) is None:
        time.sleep(1.0)


# --------------------------------------------------------------------------- machine seule
def _is_local(url: str) -> bool:
    host = (urlparse(url if "//" in url else "//" + url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "")


def local_only(config: dict, env: dict | None = None) -> list[str]:
    """Réglages qui ouvrent un service au réseau, ou qui visent une autre machine. Vide = tout reste sur ce PC."""
    env = os.environ if env is None else env
    out = []
    for label, url in (("Ollama (cerveau.ollama_url)", local.base(config)),
                       ("Hermes (hermes.url)", str((config.get("hermes") or {}).get("url") or "")),
                       ("ComfyUI (creation.comfyui_url)", ressources.comfy_url(config))):
        if url and not _is_local(url):
            out.append(f"{label} vise une autre machine : {url}")
    host = str(env.get("OLLAMA_HOST") or "")
    if host and not _is_local(host):
        out.append(f"La variable OLLAMA_HOST ({host}) ouvre Ollama aux autres machines du réseau.")
    return out


# --------------------------------------------------------------------------- démarrage avec Windows
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Jarvis"


def autostart_command() -> str:
    """La commande inscrite dans Windows : pythonw (sans fenêtre noire) sur le lanceur du dossier de Jarvis."""
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe")
    return f'"{quiet if quiet.exists() else exe}" "{_config.ROOT / "outils" / "demarrage.pyw"}"'


def autostart(on: bool | None = None) -> bool | None:
    """Jarvis lancé à l'ouverture de session Windows. on=None : lit l'état ; True / False : l'écrit.
    Renvoie l'état après coup, ou None hors de Windows."""
    if sys.platform != "win32":
        return None
    import winreg
    if on is None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                return bool(winreg.QueryValueEx(k, RUN_NAME)[0])
        except OSError:
            return False
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass
    old = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Jarvis.bat"
    try:                                            # ancien lanceur (demarrage-auto.bat d'avant la 0.37)
        if old.is_file():
            old.unlink()
    except OSError:
        pass
    return autostart()


# --------------------------------------------------------------------------- session et reprise
def _session_path() -> Path:
    return _config.DATA / "session.json"


def _reprise_path() -> Path:
    return _config.DATA / "reprise.json"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        print(f"[services] session : {e}")


_session: dict = {}


def boot_time() -> float:
    try:
        import psutil
        return float(psutil.boot_time())
    except Exception:
        return 0.0


def ouvrir_session(now: float | None = None, boot: float | None = None) -> dict:
    """À appeler au lancement. Renvoie ce qu'on sait de la session d'avant :
    {existe, propre, redemarre, travail, arret} ; ouvre la nouvelle (battement, pas encore « propre »)."""
    global _session
    now = now or time.time()
    old = _read(_session_path())
    beat = float(old.get("battement") or 0)
    boot = boot_time() if boot is None else boot
    prev = {"existe": bool(old), "propre": bool(old.get("propre", True)), "travail": old.get("travail") or None,
            "arret": beat, "redemarre": bool(old) and bool(boot) and beat > 0 and boot > beat}
    _session = {"debut": now, "battement": now, "propre": False, "pid": os.getpid(), "travail": None}
    _write(_session_path(), _session)
    return prev


def battement(now: float | None = None) -> None:
    if _session:
        _session["battement"] = now or time.time()
        _write(_session_path(), _session)


def travail_debut(kind: str, texte: str, projet: str = "") -> None:
    """Un travail long commence (Hermes, projet) : noté tout de suite, pour le retrouver après une coupure."""
    if _session:
        _session["travail"] = {"genre": kind, "texte": texte[:2000], "projet": projet, "debut": time.time()}
        battement()


def travail_fin() -> None:
    if _session and _session.get("travail"):
        _session["travail"] = None
        battement()


def fermer_session() -> None:
    """Arrêt voulu (« au revoir », menu Quitter) : la session suivante n'aura rien à reprendre."""
    if _session:
        _session.update(propre=True, travail=None)
        battement()


def notes_reprise(prev: dict, config: dict, now: float | None = None) -> list[str]:
    """Ce qu'il faut dire au lancement après un arrêt brutal. Le travail interrompu est gardé dans
    data/reprise.json : « reprends » le relance (pendant 24 heures)."""
    if not settings(config)["reprise"] or not prev.get("existe") or prev.get("propre"):
        return []
    work = prev.get("travail")
    if not work or not work.get("texte"):
        return []
    now = now or time.time()
    if now - float(work.get("debut") or now) > 24 * 3600:
        return []
    _write(_reprise_path(), dict(work, note=now))
    why = "Le PC a redémarré" if prev.get("redemarre") else "J'ai été arrêté"
    where = f" dans le projet {work['projet']}" if work.get("projet") else ""
    return [f"{why} pendant que je travaillais{where} sur : « {work['texte'][:160]} ». "
            "Dis « reprends » pour que je relance ce travail ; sinon je laisse."]


def a_reprendre(now: float | None = None) -> dict | None:
    work = _read(_reprise_path())
    if not work.get("texte"):
        return None
    if (now or time.time()) - float(work.get("note") or 0) > 24 * 3600:
        oublier_reprise()
        return None
    return work


def oublier_reprise() -> None:
    try:
        _reprise_path().unlink()
    except OSError:
        pass


def reprendre(core) -> str:
    """Relance le travail interrompu : dans son projet s'il en avait un (Hermes y garde le fil), sinon chez Hermes."""
    work = a_reprendre()
    if not work:
        return "Je n'ai aucun travail interrompu à reprendre."
    oublier_reprise()
    if work.get("projet"):
        from . import projets
        project = projets.find(work["projet"])
        if project is None:
            return f"ERREUR : je ne retrouve plus le projet {work['projet']}."
        projets.open_project(project)
        core.emit("projet", project["nom"])
        return projets.work(core, project, "Reprends ce travail, interrompu par un arrêt du PC. Regarde d'abord "
                                           "l'état des fichiers du projet, puis termine : " + work["texte"])
    res, message = core.hermes_run("Reprends ce travail, interrompu par un arrêt du PC ; vérifie d'abord ce qui "
                                   "a déjà été fait : " + work["texte"])
    return message
