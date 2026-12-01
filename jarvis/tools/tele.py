"""Télévision Android TV / Google TV (Xiaomi, Sony, Philips, box…) commandée par ADB sur le réseau.
Il faut que le mode développeur et le débogage réseau soient activés sur la télé, et le programme « adb »
sur le PC (paquet Platform-Tools de Google)."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import config as _config
from .files import _norm
from .registry import runtime, tool

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
KEYS = {"allumer": "KEYCODE_WAKEUP", "eteindre": "KEYCODE_SLEEP", "accueil": "KEYCODE_HOME", "retour": "KEYCODE_BACK",
        "ok": "KEYCODE_DPAD_CENTER", "haut": "KEYCODE_DPAD_UP", "bas": "KEYCODE_DPAD_DOWN",
        "gauche": "KEYCODE_DPAD_LEFT", "droite": "KEYCODE_DPAD_RIGHT", "lecture": "KEYCODE_MEDIA_PLAY",
        "pause": "KEYCODE_MEDIA_PAUSE", "lecture_pause": "KEYCODE_MEDIA_PLAY_PAUSE", "stop": "KEYCODE_MEDIA_STOP",
        "suivant": "KEYCODE_MEDIA_NEXT", "precedent": "KEYCODE_MEDIA_PREVIOUS", "avance": "KEYCODE_MEDIA_FAST_FORWARD",
        "recul": "KEYCODE_MEDIA_REWIND", "volume_plus": "KEYCODE_VOLUME_UP", "volume_moins": "KEYCODE_VOLUME_DOWN",
        "muet": "KEYCODE_VOLUME_MUTE", "chaine_suivante": "KEYCODE_CHANNEL_UP", "chaine_precedente": "KEYCODE_CHANNEL_DOWN",
        "menu": "KEYCODE_MENU", "guide": "KEYCODE_GUIDE", "info": "KEYCODE_INFO", "parametres": "KEYCODE_SETTINGS"}
SOURCES = {"hdmi1": "KEYCODE_TV_INPUT_HDMI_1", "hdmi2": "KEYCODE_TV_INPUT_HDMI_2", "hdmi3": "KEYCODE_TV_INPUT_HDMI_3",
           "hdmi4": "KEYCODE_TV_INPUT_HDMI_4", "tv": "KEYCODE_TV", "antenne": "KEYCODE_TV"}
APPS = {"netflix": "com.netflix.ninja", "youtube": "com.google.android.youtube.tv",
        "prime video": "com.amazon.amazonvideo.livingroom", "amazon": "com.amazon.amazonvideo.livingroom",
        "disney": "com.disney.disneyplus", "molotov": "tv.molotov.app", "canal": "com.canal.android.canal",
        "mycanal": "com.canal.android.canal", "spotify": "com.spotify.tv.android", "plex": "com.plexapp.android",
        "kodi": "org.xbmc.kodi", "arte": "tv.arte.plus7", "france tv": "fr.francetv.pluzz",
        "tf1": "fr.tf1.mytf1", "twitch": "tv.twitch.android.app", "vlc": "org.videolan.vlc"}


def _adb() -> str | None:
    custom = str((runtime.config.get("tele") or {}).get("adb", "") or "")
    candidates = [custom, shutil.which("adb") or ""]
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        candidates += [rf"{local}\Android\Sdk\platform-tools\adb.exe", r"C:\platform-tools\adb.exe",
                       rf"{local}\Microsoft\WinGet\Links\adb.exe", r"C:\adb\adb.exe"]
    return next((c for c in candidates if c and Path(c).exists()), None)


def _run(args: list[str], timeout: int = 15) -> str:
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace",
                       creationflags=NO_WINDOW)
    return ((r.stdout or "") + (r.stderr or "")).strip()


def _saved_file() -> Path:
    return _config.DATA / "tele.json"


def _address() -> str:
    addr = str((runtime.config.get("tele") or {}).get("adresse", "") or "").strip()
    if not addr:
        try:
            addr = json.loads(_saved_file().read_text(encoding="utf-8"))["adresse"]
        except (OSError, ValueError, KeyError):
            addr = ""
    return addr if not addr or ":" in addr else addr + ":5555"


def _local_prefixes() -> list[str]:
    out = []
    try:
        import psutil
        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family == socket.AF_INET and a.address.startswith(("192.168.", "10.", "172.")):
                    out.append(a.address.rsplit(".", 1)[0])
    except Exception:
        pass
    return sorted(set(out))


def _probe(ip: str) -> str | None:
    try:
        with socket.create_connection((ip, 5555), timeout=0.4):
            return ip
    except OSError:
        return None


def discover() -> list[str]:
    """Cherche sur le réseau local les appareils qui acceptent ADB (port 5555)."""
    ips = [f"{p}.{i}" for p in _local_prefixes() for i in range(1, 255)]
    with ThreadPoolExecutor(max_workers=64) as pool:
        return [ip for ip in pool.map(_probe, ips) if ip]


def _shell(adb: str, addr: str, command: str, timeout: int = 15) -> str:
    out = _run([adb, "-s", addr, "shell", command], timeout)
    if "not found" in out or "offline" in out or "unauthorized" in out or "no devices" in out:
        _run([adb, "connect", addr], 10)                       # connexion perdue (télé rallumée) : on se reconnecte
        out = _run([adb, "-s", addr, "shell", command], timeout)
    return out


@tool("tele",
      "Commande la télévision (Android TV / Google TV). Actions : chercher (trouve la télé sur le réseau, à "
      "faire une fois), etat, allumer, eteindre, volume_plus, volume_moins, muet, volume (valeur 0-100), "
      "chaine (valeur = numéro), chaine_suivante, chaine_precedente, application (valeur = Netflix, YouTube, "
      "Molotov, myCanal, Prime Video, Disney, Spotify, Plex…), source (valeur = hdmi1, hdmi2, hdmi3, tv), "
      "lecture, pause, lecture_pause, stop, suivant, precedent, avance, recul, accueil, retour, ok, haut, bas, "
      "gauche, droite, menu, guide, ecrire (valeur = texte à saisir dans un champ de recherche).",
      {"action": {"type": "string"}, "valeur": {"type": "string"},
       "repetitions": {"type": "integer", "description": "Pour répéter une touche (ex. volume_plus 5 fois)."}},
      ["action"])
def tele(action: str, valeur: str = "", repetitions: int = 1) -> str:
    adb = _adb()
    if not adb:
        return ("ERREUR : le programme adb est introuvable sur ce PC. L'installer avec la commande "
                "« winget install Google.PlatformTools », ou indiquer son chemin dans config.yaml (tele: adb:).")
    action = _norm(action).replace(" ", "_")
    if action == "chercher":
        found = discover()
        if not found:
            return ("ERREUR : aucune télé trouvée sur le réseau. Vérifier qu'elle est allumée et que le débogage "
                    "réseau est activé, ou indiquer son adresse dans config.yaml (tele: adresse:).")
        names = []
        for ip in found:
            _run([adb, "connect", f"{ip}:5555"], 10)
            model = _run([adb, "-s", f"{ip}:5555", "shell", "getprop ro.product.model"], 10)
            names.append(f"{ip} ({model.splitlines()[-1] if model else 'inconnu'})")
        if len(found) == 1:
            _saved_file().parent.mkdir(exist_ok=True)
            _saved_file().write_text(json.dumps({"adresse": found[0]}), encoding="utf-8")
            return f"Télé trouvée et retenue : {names[0]}."
        return ("Plusieurs appareils trouvés : " + ", ".join(names)
                + ". Indiquer l'adresse de la télé dans config.yaml (tele: adresse:).")
    addr = _address()
    if not addr:
        return "ERREUR : je ne connais pas encore l'adresse de la télé. Lancer d'abord l'action chercher."
    state = _run([adb, "connect", addr], 10)
    if "unauthorized" in state or "failed to authenticate" in state:
        return "ERREUR : la télé demande d'autoriser ce PC : accepter le message affiché à l'écran de la télé, puis réessayer."
    if "cannot connect" in state or "failed to connect" in state or "refused" in state or "timed out" in state:
        return f"ERREUR : la télé ne répond pas à l'adresse {addr} (éteinte complètement, ou adresse changée : refaire chercher)."
    n = max(1, min(int(repetitions), 40))
    if action == "etat":
        power = _shell(adb, addr, "dumpsys power | grep -E 'mWakefulness='")
        app = _shell(adb, addr, "dumpsys window | grep -E 'mCurrentFocus'")
        awake = "allumée" if "Awake" in power else "en veille"
        m = re.search(r"\s([\w.]+)/", app)
        return f"Télé {awake}" + (f", application au premier plan : {m.group(1)}" if m else "") + "."
    if action == "volume":
        level = max(0, min(100, int(float(str(valeur).replace("%", "") or 0))))
        out = _shell(adb, addr, "cmd media_session volume --stream 3 --get")
        m = re.search(r"range \[(\d+)\.\.(\d+)\]", out)
        top = int(m.group(2)) if m else 15
        _shell(adb, addr, f"cmd media_session volume --stream 3 --set {round(level * top / 100)}")
        return f"Volume de la télé réglé à {level} %."
    if action == "chaine":
        digits = re.sub(r"\D", "", str(valeur))
        if not digits:
            return "ERREUR : il faut un numéro de chaîne. Pour une chaîne par son nom, donne son numéro."
        _shell(adb, addr, "input keyevent " + " ".join(f"KEYCODE_{d}" for d in digits) + " KEYCODE_DPAD_CENTER")
        return f"Chaîne {digits} demandée."
    if action == "application":
        wanted = _norm(valeur)
        package = next((pkg for name, pkg in APPS.items() if name in wanted or wanted in name), "")
        installed = _shell(adb, addr, "pm list packages")
        if not package or f"package:{package}" not in installed:
            hits = [ln.split(":", 1)[1].strip() for ln in installed.splitlines()
                    if ":" in ln and wanted.replace(" ", "") in ln.lower()]
            package = hits[0] if hits else (package if f"package:{package}" in installed else "")
        if not package:
            return f"ERREUR : l'application « {valeur} » ne semble pas installée sur la télé."
        _shell(adb, addr, "input keyevent KEYCODE_WAKEUP")
        out = _shell(adb, addr, f"monkey -p {package} -c android.intent.category.LEANBACK_LAUNCHER 1")
        if "No activities found" in out:
            out = _shell(adb, addr, f"monkey -p {package} -c android.intent.category.LAUNCHER 1")
        if "No activities found" in out or "Error" in out:
            return f"ERREUR : impossible de lancer {package} : {out[-120:]}"
        return f"{valeur} lancé sur la télé."
    if action == "source":
        key = SOURCES.get(_norm(valeur).replace(" ", ""))
        if not key:
            return "ERREUR : source inconnue. Sources possibles : hdmi1, hdmi2, hdmi3, hdmi4, tv."
        _shell(adb, addr, f"input keyevent {key}")
        return f"Source {valeur} demandée."
    if action == "ecrire":
        text = valeur.replace("'", "").replace('"', "").replace(" ", "%s")
        _shell(adb, addr, f"input text '{text}'")
        return "Texte saisi sur la télé."
    if action in KEYS:
        _shell(adb, addr, "input keyevent " + " ".join([KEYS[action]] * n))
        if action in ("allumer", "eteindre"):
            time.sleep(1.2)                                   # vérification : la télé a-t-elle bien changé d'état ?
            awake = "Awake" in _shell(adb, addr, "dumpsys power | grep -E 'mWakefulness='")
            if awake != (action == "allumer"):
                return f"Attention : la télé n'a pas confirmé ({'toujours en veille' if not awake else 'toujours allumée'})."
            return "Télé allumée." if awake else "Télé éteinte."
        return f"Télé : {action}" + (f" ×{n}" if n > 1 else "") + "."
    return f"ERREUR : action inconnue « {action} »."
