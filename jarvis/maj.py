"""Mise à jour en un geste : Jarvis sait quelle version validée existe et se met à jour tout seul sur demande.

- Le fichier `STABLE` du dépôt donne la version validée sur le banc Windows (« <commit> <version> »).
  `Jarvis-Installer.bat` installe exactement celle-là et note ce qu'il a posé dans `data/version-installee.txt`.
- Au lancement puis toutes les six heures, Jarvis compare les deux ; une version neuve est annoncée une fois.
- « Mets-toi à jour » : la session est fermée proprement, l'installateur remplace les fichiers (réglages et
  mémoire gardés) et relance Jarvis. Rien à télécharger ni à déplacer à la main.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import urllib.request

from . import __version__
from . import config as _config

DEPOT = "jbleclercperso/prisme-logiciel"
BRANCHE = "ccr-4ebd9c8f-428bf3"
URL = f"https://raw.githubusercontent.com/{DEPOT}/{BRANCHE}/STABLE"
MARQUE = _config.DATA / "version-installee.txt"
INSTALLATEUR = _config.ROOT / "Jarvis-Installer.bat"
_thread: threading.Thread | None = None
_annoncee = ""


def parse(text: str) -> tuple[str, str]:
    """« <commit de 40 caractères> <version> » → (commit, version) ; ("", "") si la ligne n'a pas cette forme."""
    words = (text or "").strip().splitlines()[0].split() if (text or "").strip() else []
    if not words or len(words[0]) != 40 or any(c not in "0123456789abcdef" for c in words[0]):
        return "", ""
    return words[0], (words[1] if len(words) > 1 else "")


def installee() -> tuple[str, str]:
    """Ce que l'installateur a posé (commit, version). Sans marque : commit inconnu, version du programme."""
    try:
        commit, version = parse(MARQUE.read_text(encoding="ascii", errors="ignore"))
    except OSError:
        commit, version = "", ""
    return commit, version or __version__


def validee(timeout: float = 6) -> tuple[str, str]:
    """La version validée publiée (commit, version) ; ("", "") sans réseau."""
    try:
        with urllib.request.urlopen(URL, timeout=timeout) as r:
            return parse(r.read(200).decode("ascii", "ignore"))
    except Exception:
        return "", ""


def nouvelle(publiee: tuple[str, str] | None = None, posee: tuple[str, str] | None = None) -> str:
    """La version à prendre ("" si rien de neuf ou si on ne sait pas). Sans marque d'installation, on compare
    les numéros : une installation faite à la main n'est pas redescendue vers une version plus ancienne."""
    commit, version = publiee if publiee is not None else validee()
    mien, ma_version = posee if posee is not None else installee()
    if not commit or commit == mien:
        return ""
    if not mien and version and _num(version) <= _num(ma_version):
        return ""
    return version or commit[:7]


def _num(version: str) -> tuple:
    return tuple(int(p) for p in version.split(".") if p.isdigit())


def text() -> str:
    version = nouvelle()
    if version:
        return f"La version {version} est prête (ici : {installee()[1]}). Dis « mets-toi à jour » et je m'en occupe."
    return f"Je suis à jour (version {installee()[1]})."


def lancer() -> str:
    """Ferme la session proprement et passe la main à l'installateur, qui remplace les fichiers et relance Jarvis."""
    if sys.platform != "win32":
        return "ERREUR : la mise à jour automatique n'existe que sous Windows."
    if not INSTALLATEUR.exists():
        return "ERREUR : Jarvis-Installer.bat manque dans mon dossier."
    if not nouvelle():
        return f"Je suis déjà à jour (version {installee()[1]})."
    from . import services
    services.fermer_session()
    env = {k: v for k, v in os.environ.items() if not k.startswith("JARVIS_INSTALL_")}
    # Ni « start » ni titre : `cmd /c start Jarvis <bat>` lançait Jarvis.bat (le titre non entouré de guillemets était
    # pris pour la commande), qui relançait Jarvis avec un argument inconnu : la mise à jour ne se faisait jamais (19/12).
    subprocess.Popen(["cmd", "/c", str(INSTALLATEUR)], cwd=str(_config.ROOT), env=env,
                     creationflags=0x00000010 | 0x00000200)   # nouvelle console, groupe à part : survit à l'arrêt de Jarvis
    return "Je me mets à jour : je me ferme, puis je reviens dans une minute ou deux."


def start(core) -> bool:
    """Fil discret : une minute après le lancement puis toutes les six heures, annonce une version neuve (une fois)."""
    global _thread
    if not core.config.get("maj", {}).get("verifier", True) or (_thread is not None and _thread.is_alive()):
        return False

    def loop() -> None:
        global _annoncee
        time.sleep(60)
        while True:
            try:
                version = nouvelle()
                if version and version != _annoncee:
                    _annoncee = version
                    core.notify(f"La version {version} de Jarvis est prête. Dis « mets-toi à jour » quand tu veux.")
            except Exception:
                pass
            time.sleep(6 * 3600)

    _thread = threading.Thread(target=loop, daemon=True)
    _thread.start()
    return True
