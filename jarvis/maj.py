"""Mise à jour en un geste : Jarvis sait quelle version validée existe et se met à jour tout seul sur demande.

- Le fichier `VERSION-VALIDEE` du dépôt donne la version validée sur le banc Windows (« <commit> <version> »).
  `Jarvis-Installer.bat` installe exactement celle-là et note ce qu'il a posé dans `data/version-installee.txt`.
  (`STABLE` reste à la 0.44 : les installateurs d'avant la 0.45 le lisent, et ils ne font pas de copie de secours.)
- Avant d'écrire, l'installateur copie la version en place dans le dossier `sauvegardes` et garde ce qui a été ajouté sur le PC.
  « Reviens à la version d'avant » (ou `Revenir-en-arriere.bat`) la remet ; la mémoire et les réglages restent.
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
import urllib.error
import urllib.request

from . import __version__
from . import config as _config

DEPOT = "jbleclercperso/prisme-logiciel"
BRANCHE = "ccr-4ebd9c8f-428bf3"
URLS = [f"https://raw.githubusercontent.com/{DEPOT}/{BRANCHE}/{nom}" for nom in ("VERSION-VALIDEE", "STABLE")]
MARQUE = _config.DATA / "version-installee.txt"
REFUSEE = _config.DATA / "version-refusee.txt"          # il en est revenu : plus annoncée, installée seulement s'il la demande
INSTALLATEUR = _config.ROOT / "Jarvis-Installer.bat"
RETOUR = _config.ROOT / "Revenir-en-arriere.bat"
SAUVEGARDES = _config.ROOT / "sauvegardes"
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
    for url in URLS:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                trouvee = parse(r.read(200).decode("ascii", "ignore"))
            if trouvee[0]:
                return trouvee
        except urllib.error.HTTPError:
            continue                                # fichier absent : l'autre nom
        except Exception:
            break                                   # pas de réseau : inutile d'attendre deux fois
    return "", ""


def refusee() -> str:
    try:
        return REFUSEE.read_text(encoding="ascii", errors="ignore").strip()
    except OSError:
        return ""


def precedente() -> str:
    """Le numéro de la version gardée en copie de secours, la plus récente qui n'est pas celle-ci ; "" s'il n'y en a pas."""
    import re
    commit = installee()[0]
    try:
        dossiers = sorted((d for d in SAUVEGARDES.iterdir() if re.match(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_", d.name)
                           and not d.name.endswith("_avant-retour")), key=lambda d: d.name, reverse=True)
    except OSError:
        return ""
    for d in dossiers:
        try:
            m = re.search(r'__version__\s*=\s*"([^"]+)"', (d / "jarvis" / "__init__.py").read_text(encoding="utf-8"))
        except OSError:
            continue
        try:
            marque = parse((d / "data" / "version-installee.txt").read_text(encoding="ascii", errors="ignore"))[0]
        except OSError:
            marque = ""
        if m and (m.group(1) != __version__ or marque != commit):
            return m.group(1)
    return ""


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


def _console(fichier) -> None:
    """Un fichier .bat dans sa console à part, qui survit à l'arrêt de Jarvis."""
    from . import services
    services.fermer_session()
    env = {k: v for k, v in os.environ.items() if not k.startswith("JARVIS_INSTALL_")}
    # Ni « start » ni titre : `cmd /c start Jarvis <bat>` lançait Jarvis.bat (le titre non entouré de guillemets était
    # pris pour la commande), qui relançait Jarvis avec un argument inconnu : la mise à jour ne se faisait jamais (19/12).
    subprocess.Popen(["cmd", "/c", str(fichier)], cwd=str(_config.ROOT), env=env,
                     creationflags=0x00000010 | 0x00000200)   # nouvelle console, groupe à part


def revenir() -> str:
    """« Reviens à la version d'avant » : la copie de secours faite avant la dernière mise à jour est remise."""
    if sys.platform != "win32":
        return "ERREUR : le retour en arrière n'existe que sous Windows."
    version = precedente()
    if not version or not RETOUR.exists():
        return "ERREUR : je n'ai pas de version d'avant gardée sur ce PC."
    _console(RETOUR)
    return f"Je remets la version {version} : je me ferme, puis je reviens dans une minute."


def lancer() -> str:
    """Ferme la session proprement et passe la main à l'installateur, qui remplace les fichiers et relance Jarvis."""
    if sys.platform != "win32":
        return "ERREUR : la mise à jour automatique n'existe que sous Windows."
    if not INSTALLATEUR.exists():
        return "ERREUR : Jarvis-Installer.bat manque dans mon dossier."
    if not nouvelle():
        return f"Je suis déjà à jour (version {installee()[1]})."
    _console(INSTALLATEUR)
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
                publiee = validee()
                version = nouvelle(publiee) if publiee[0] != refusee() else ""
                if version and version != _annoncee:
                    _annoncee = version
                    core.notify(f"La version {version} de Jarvis est prête. Dis « mets-toi à jour » quand tu veux.")
            except Exception:
                pass
            time.sleep(6 * 3600)

    _thread = threading.Thread(target=loop, daemon=True)
    _thread.start()
    return True
