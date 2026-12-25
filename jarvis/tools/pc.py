"""Outils avancés : souris guidée par capture d'écran, réglages Windows, logiciels, réseau, archives, tâches."""
from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .. import config as _config
from ..config import DATA
from . import system
from .files import resolve
from .registry import runtime, tool
from .system import IS_WIN, NO_WINDOW, _powershell


# --- souris (coordonnées = pixels de la dernière capture d'écran) -----------
@tool("souris",
      "Agit avec la souris. Les coordonnées x,y sont celles de la DERNIÈRE image renvoyée par capture_ecran "
      "(fais toujours une capture avant, et une après pour vérifier). Pour piloter un logiciel, donne "
      "'fenetre' (le même titre qu'à capture_ecran) : la fenêtre est remise en plein écran et les coordonnées "
      "sont comptées dans cette fenêtre, ce qui reste juste d'une fois sur l'autre.",
      {"action": {"type": "string", "enum": ["clic", "double_clic", "clic_droit", "deplacer", "defiler", "glisser"]},
       "x": {"type": "integer"}, "y": {"type": "integer"},
       "x2": {"type": "integer", "description": "Arrivée, pour 'glisser'."},
       "y2": {"type": "integer"},
       "quantite": {"type": "integer", "description": "Pour 'defiler' : crans, positif = vers le haut."},
       "fenetre": {"type": "string", "description": "Partie du titre de la fenêtre dans laquelle agir."}},
      ["action"])
def souris(action: str, x: int | None = None, y: int | None = None, x2: int | None = None,
           y2: int | None = None, quantite: int = -5, fenetre: str = "") -> str:
    import pyautogui
    pyautogui.FAILSAFE = False
    s, ox, oy = system.SCREEN_SCALE, 0, 0
    if fenetre:
        try:
            ox, oy, width, height = system.window_box(fenetre)
        except LookupError as e:
            return f"ERREUR : {e}."
        s = system.window_scale(width, height)
    pos = (int(ox + x * s), int(oy + y * s)) if x is not None and y is not None else None
    if action == "defiler":
        if pos:
            pyautogui.moveTo(*pos)
        pyautogui.scroll(int(quantite) * 120 if IS_WIN else int(quantite))
        return f"Défilement de {quantite} crans."
    if pos is None:
        return "ERREUR : x et y sont nécessaires."
    if action in ("clic", "double_clic"):
        from .numeros import _nom_au_point, risque
        nom = _nom_au_point(*pos)
        if risque(nom) and not runtime.confirm(f"Je clique sur « {nom[:60]} » ?"):
            return "Action annulée : il a refusé le clic."
    if action == "clic":
        pyautogui.click(*pos)
    elif action == "double_clic":
        pyautogui.doubleClick(*pos)
    elif action == "clic_droit":
        pyautogui.rightClick(*pos)
    elif action == "deplacer":
        pyautogui.moveTo(*pos)
    elif action == "glisser":
        if x2 is None or y2 is None:
            return "ERREUR : x2 et y2 sont nécessaires pour glisser."
        pyautogui.moveTo(*pos)
        pyautogui.dragTo(int(ox + x2 * s), int(oy + y2 * s), duration=0.4, button="left")
    time.sleep(0.3)
    return f"{action} en ({x}, {y})."


# --- réglages Windows -------------------------------------------------------
PAGES = {"wifi": "network-wifi", "bluetooth": "bluetooth", "affichage": "display", "son": "sound",
         "mises_a_jour": "windowsupdate", "applications": "appsfeatures", "batterie": "batterysaver",
         "stockage": "storagesense", "notifications": "notifications", "imprimantes": "printers",
         "souris": "mousetouchpad", "clavier": "keyboard", "confidentialite": "privacy",
         "personnalisation": "personalization", "comptes": "yourinfo", "vpn": "network-vpn",
         "date_heure": "dateandtime", "demarrage": "startupapps", "accueil": ""}


@tool("reglage_windows",
      "Modifie un réglage Windows : luminosite (0-100), mode_sombre (oui/non), fond_ecran (chemin d'image), "
      "wifi (oui/non), vider_corbeille, ou ouvre une page des Paramètres (valeur = "
      + ", ".join(PAGES) + ").",
      {"reglage": {"type": "string", "enum": ["luminosite", "mode_sombre", "fond_ecran", "wifi",
                                               "vider_corbeille", "page_parametres"]},
       "valeur": {"type": "string"}}, ["reglage"],
      confirm=lambda a: "Vider définitivement la corbeille ?" if a["reglage"] == "vider_corbeille" else "")
def reglage_windows(reglage: str, valeur: str = "") -> str:
    if not IS_WIN:
        return "ERREUR : disponible uniquement sous Windows."
    oui = valeur.strip().lower() in ("oui", "on", "true", "1", "active", "activer")
    if reglage == "luminosite":
        n = max(0, min(100, int(float(valeur))))
        out = _powershell("(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
                          f".WmiSetBrightness(1,{n})")
        return ("ERREUR : cet écran ne permet pas le réglage logiciel de la luminosité (écran externe ?)."
                if "stderr" in out else f"Luminosité réglée à {n} %.")
    if reglage == "mode_sombre":
        v = 0 if oui else 1
        key = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        _powershell(f"Set-ItemProperty -Path '{key}' -Name AppsUseLightTheme -Value {v}; "
                    f"Set-ItemProperty -Path '{key}' -Name SystemUsesLightTheme -Value {v}")
        return f"Mode {'sombre' if oui else 'clair'} activé."
    if reglage == "fond_ecran":
        import ctypes
        p = resolve(valeur)
        if not p.is_file():
            return f"ERREUR : image introuvable : {p}"
        ctypes.windll.user32.SystemParametersInfoW(20, 0, str(p), 3)
        return f"Fond d'écran changé : {p.name}"
    if reglage == "wifi":
        out = _powershell(f"netsh interface set interface name='Wi-Fi' admin={'enabled' if oui else 'disabled'}")
        if "stderr" in out or "admin" in out.lower() or "élévation" in out.lower() or "elevation" in out.lower():
            os.startfile("ms-settings:network-wifi")  # type: ignore[attr-defined]
            return "Droits administrateur requis : j'ai ouvert la page Wi-Fi des Paramètres à la place."
        return f"Wi-Fi {'activé' if oui else 'désactivé'}."
    if reglage == "vider_corbeille":
        _powershell("Clear-RecycleBin -Force -ErrorAction SilentlyContinue")
        return "Corbeille vidée."
    page = PAGES.get(valeur.strip().lower().replace(" ", "_"), valeur.strip())
    os.startfile(f"ms-settings:{page}")  # type: ignore[attr-defined]
    return f"Page des paramètres ouverte : {valeur or 'accueil'}."


# --- logiciels --------------------------------------------------------------
@tool("logiciels",
      "Gère les logiciels avec winget : chercher, installer, desinstaller, mettre_a_jour (nom vide = tout), "
      "ou lister ceux installés.",
      {"action": {"type": "string", "enum": ["chercher", "installer", "desinstaller", "mettre_a_jour", "lister"]},
       "nom": {"type": "string"}}, ["action"],
      confirm=lambda a: (f"{a['action']} {a.get('nom') or 'tous les logiciels'} ?"
                         if a["action"] in ("installer", "desinstaller", "mettre_a_jour") else ""))
def logiciels(action: str, nom: str = "") -> str:
    if not shutil.which("winget"):
        return "ERREUR : winget est introuvable sur ce PC (installer « App Installer » depuis le Microsoft Store)."
    accept = ["--accept-source-agreements", "--disable-interactivity"]
    cmds = {"chercher": ["search", nom] + accept,
            "lister": ["list"] + ([nom] if nom else []) + accept,
            "installer": ["install", nom, "--silent", "--accept-package-agreements"] + accept,
            "desinstaller": ["uninstall", nom, "--silent"] + accept,
            "mettre_a_jour": ["upgrade"] + ([nom] if nom else ["--all"]) + ["--silent", "--accept-package-agreements"] + accept}
    r = subprocess.run(["winget"] + cmds[action], capture_output=True, text=True, timeout=900,
                       encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip() and not set(ln.strip()) <= set("-\\|/ █▒")]
    return "\n".join(lines)[-5000:] or f"(terminé, code {r.returncode})"


# --- réseau / téléchargement / archives / impression ------------------------
@tool("reseau", "État du réseau : adresses IP, Wi-Fi connecté, accès Internet.")
def reseau() -> str:
    import socket
    import psutil
    lines = []
    for name, addrs in psutil.net_if_addrs().items():
        ips = [a.address for a in addrs if a.family == socket.AF_INET and not a.address.startswith("127.")]
        if ips:
            lines.append(f"{name} : {', '.join(ips)}")
    if IS_WIN:
        out = _powershell("netsh wlan show interfaces")
        for ln in out.splitlines():
            if ln.strip().lower().startswith(("ssid", "signal")):
                lines.append(ln.strip())
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=4).close()
        lines.append("Internet : connecté")
    except OSError:
        lines.append("Internet : INJOIGNABLE")
    return "\n".join(lines)


FICHIERS = (".pdf", ".zip", ".7z", ".rar", ".exe", ".msi", ".iso", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
            ".odt", ".csv", ".txt", ".epub", ".mp3", ".wav", ".flac", ".mp4", ".mkv", ".avi", ".mov", ".jpg", ".jpeg",
            ".png", ".gif", ".webp", ".svg", ".stl", ".apk", ".safetensors", ".gguf", ".json", ".tar", ".gz", ".torrent")


def _file_links(html_text: str, base: str) -> list[str]:
    """Les liens d'une page qui mènent à des fichiers (pour proposer la bonne adresse au cerveau)."""
    import re
    from urllib.parse import urljoin, urlparse
    out = []
    for href in re.findall(r"""(?:href|src)\s*=\s*["']([^"'#]+)["']""", html_text, re.I):
        url = urljoin(base, href.strip())
        path = urlparse(url).path.lower()
        if url.startswith("http") and (path.endswith(FICHIERS) or "download" in url.lower() or "telecharg" in url.lower()):
            if url not in out:
                out.append(url)
    return out


@tool("telecharger",
      "Télécharge un fichier d'Internet (document, image, programme, archive, vidéo en lien direct) dans le dossier "
      "Téléchargements (ou 'dossier'). Donne l'adresse du fichier ; si tu donnes l'adresse d'une page, l'outil "
      "renvoie la liste des fichiers qu'elle propose : rappelle-le alors avec la bonne adresse. 'nom' = nom du "
      "fichier, si tu veux le choisir. Sans adresse connue, cherche-la d'abord avec chercher_web.",
      {"url": {"type": "string"}, "dossier": {"type": "string"}, "nom": {"type": "string"}}, ["url"])
def telecharger(url: str, dossier: str = "telechargements", nom: str = "") -> str:
    import mimetypes
    import re
    import requests
    from urllib.parse import unquote, urlparse
    url = url.strip().strip("<>\"'")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    dest = resolve(dossier)
    dest.mkdir(parents=True, exist_ok=True)
    with requests.get(url, stream=True, timeout=(15, 120), headers={"User-Agent": "Mozilla/5.0"}) as r:
        r.raise_for_status()
        kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
        cd = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', r.headers.get("content-disposition", ""), re.I)
        wanted_page = urlparse(r.url).path.lower().endswith((".html", ".htm"))
        if kind == "text/html" and not cd and not wanted_page:      # une page, pas un fichier : on montre ses fichiers
            links = _file_links(r.text[:800000], r.url)
            if links:
                return ("ERREUR : cette adresse est une page web, pas un fichier ; rien n'est téléchargé. Fichiers "
                        "proposés par la page, à reprendre avec telecharger :\n" + "\n".join(links[:25]))
            return ("ERREUR : cette adresse est une page web sans lien direct vers un fichier ; rien n'est "
                    "téléchargé. Cherche l'adresse du fichier (chercher_web), ou ouvre la page avec ouvrir_url "
                    "pour qu'il le télécharge lui-même.")
        name = unquote(cd.group(1)) if cd else unquote(Path(urlparse(r.url).path).name) or "telechargement"
        if nom.strip():
            name = nom.strip() + ("" if Path(nom.strip()).suffix else Path(name).suffix)
        if not Path(name).suffix:
            name += mimetypes.guess_extension(kind) or ""
        name = re.sub(r'[<>:"/\\|?*]', "_", name)
        path, n = dest / name, 1
        while path.exists():                        # jamais par-dessus un fichier à lui (un « facture.pdf » d'hier)
            n += 1
            path = dest / f"{Path(name).stem} ({n}){Path(name).suffix}"
        size = 0
        with open(path, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                size += len(chunk)
    if not size:
        path.unlink(missing_ok=True)
        return "ERREUR : le serveur a renvoyé un fichier vide ; rien n'est gardé."
    return f"Téléchargé : {path} ({size / 2**20:.1f} Mo)"


@tool("archive", "Compresse un fichier/dossier en .zip, ou décompresse une archive (zip, tar...).",
      {"action": {"type": "string", "enum": ["compresser", "decompresser"]},
       "source": {"type": "string"}, "destination": {"type": "string", "description": "Optionnel."}},
      ["action", "source"])
def archive(action: str, source: str, destination: str = "") -> str:
    src = resolve(source)
    if not src.exists():
        return f"ERREUR : introuvable : {src}"
    if action == "compresser":
        base = resolve(destination) if destination else src.parent / src.stem
        base = base.with_suffix("") if base.suffix == ".zip" else base
        out = shutil.make_archive(str(base), "zip", root_dir=src.parent, base_dir=src.name)
        return f"Archive créée : {out}"
    dest = resolve(destination) if destination else src.parent / src.stem
    shutil.unpack_archive(str(src), str(dest))
    return f"Décompressé dans : {dest}"


@tool("imprimer", "Envoie un document à l'imprimante par défaut.",
      {"chemin": {"type": "string"}}, ["chemin"],
      confirm=lambda a: f"Imprimer {resolve(a['chemin']).name} ?")
def imprimer(chemin: str) -> str:
    p = resolve(chemin)
    if not p.is_file():
        return f"ERREUR : introuvable : {p}"
    os.startfile(str(p), "print")  # type: ignore[attr-defined]
    return f"Impression lancée : {p.name}"


@tool("notification", "Affiche une notification Windows (bulle) avec un titre et un message.",
      {"titre": {"type": "string"}, "message": {"type": "string"}}, ["titre", "message"])
def notification(titre: str, message: str) -> str:
    if not IS_WIN:
        return "ERREUR : disponible uniquement sous Windows."
    esc = lambda s: s.replace("'", "''")  # noqa: E731
    script = ("Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
              "$n = New-Object System.Windows.Forms.NotifyIcon; $n.Icon = [System.Drawing.SystemIcons]::Information; "
              f"$n.Visible = $true; $n.ShowBalloonTip(8000, '{esc(titre)}', '{esc(message)}', 'Info'); "
              "Start-Sleep -Seconds 9; $n.Dispose()")
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
                     creationflags=NO_WINDOW)
    return "Notification affichée."


# --- réglages de Jarvis, modifiables à la voix
VOICES = {"denise": "fr-FR-DeniseNeural", "eloise": "fr-FR-EloiseNeural", "vivienne": "fr-FR-VivienneMultilingualNeural",
          "brigitte": "fr-FR-BrigitteNeural", "celeste": "fr-FR-CelesteNeural", "coralie": "fr-FR-CoralieNeural",
          "jacqueline": "fr-FR-JacquelineNeural", "josephine": "fr-FR-JosephineNeural", "yvette": "fr-FR-YvetteNeural",
          "henri": "fr-FR-HenriNeural", "remy": "fr-FR-RemyMultilingualNeural", "alain": "fr-FR-AlainNeural",
          "claude": "fr-FR-ClaudeNeural", "jerome": "fr-FR-JeromeNeural", "maurice": "fr-FR-MauriceNeural",
          "yves": "fr-FR-YvesNeural", "sylvie": "fr-CA-SylvieNeural", "ariane": "fr-CH-ArianeNeural",
          "charline": "fr-BE-CharlineNeural"}
SETTINGS = {
    "voix": ("voix", "tts_voix", "prénom de la voix : " + ", ".join(sorted(VOICES))),
    "vitesse_voix": ("voix", "tts_vitesse", "de -30 à +50 (pourcentage, ex. +15)"),
    "moteur_voix": ("voix", "tts", "edge (voix par Internet, la plus naturelle), piper (voix locale, hors ligne, "
                    "plus rapide) ou sapi (voix Windows)"),
    "volume_voix": ("voix", "volume", "volume de sa voix, de 0 à 100 (indépendant du volume de Windows)"),
    "sortie_voix": ("voix", "sortie", "où elle parle : auto (évite la télé / HDMI s'il y a des haut-parleurs), "
                    "haut-parleurs, tv, ou un morceau du nom de l'appareil"),
    "conversation": ("voix", "conversation", "continue (une fois réveillée, elle écoute sans mot de réveil jusqu'à "
                     "la veille) ou suivi (quelques secondes d'écoute après chaque réponse)"),
    "veille_conversation": ("voix", "conversation_veille", "secondes de silence avant de se remettre en veille, "
                            "en conversation continue"),
    "pauses_tolerees": ("voix", "pause_longue", "secondes de pause tolérées au milieu d'une longue phrase (0 = aucune patience)"),
    "ecoute_apres_reponse": ("voix", "suivi_secondes", "secondes d'écoute après une réponse, 0 pour couper"),
    "pause_fin_de_phrase": ("voix", "silence_fin", "secondes de silence qui terminent ta phrase, ex. 1.5"),
    "mot_de_reveil": ("voix", "mot_reveil", "jarvis ou hey_jarvis"),
    "appellation": ("assistant", "appellation", "comment elle t'appelle"),
    "taille_forme": ("interface_options", "taille", "taille de la forme à l'écran : 1 = normale, 1.5 = moitié plus "
                     "grande (pris en compte au prochain lancement)"),
    "taille_apercu": ("artefacts", "hauteur_max", "hauteur maximale de l'encadré d'aperçu (l'artefact : résultats, "
                      "panneau du Studio), en part de l'écran : petit (0.33), moyen (0.5), normal (0.66), grand (0.85), "
                      "ou « plus petit » / « plus grand ». Pour « fais l'artefact plus petit », « réduis la hauteur de "
                      "l'aperçu ». À la souris : barre du haut pour déplacer, coin bas-droit pour la taille"),
    "ton": ("assistant", "ton", "sobre, familier ou cru (façon de parler ; pris en compte au prochain lancement)"),
    "muet": ("voix", "muet", "oui = voix coupée, elle répond seulement par écrit, en grand à l'écran ; non = elle "
             "reparle. Pour « coupe ta voix », « réponds par écrit », « mode muet », « reparle », « remets la voix »"),
    "reponses": ("assistant", "reponses", "conversation (réponses développées, naturelles, comme une discussion) ou "
                 "bref (une ou deux phrases) ; appliqué tout de suite. Pour « réponds plus longuement », « sois bref »"),
    "confirmations": ("securite", "confirmations", "oui ou non"),
    "ordres_directs": (None, "ordres_directs", "oui ou non : ordres simples (volume, pause, heure, minuteur, ouvrir un "
                       "logiciel connu…) exécutés tout de suite, sans passer par le cerveau"),
    "rapport_du_matin": (None, "rapport_matin", "heure HH:MM, ou vide pour le couper"),
    "ville": (None, "ville", "ta ville, pour la météo"),
    "cerveau": ("cerveau", "fournisseur", "local (tout sur ce PC), mixte (local, et Claude seulement quand il dit "
                "oui) ou forfait (tout par Claude) ; appliqué tout de suite"),
}


@tool("reglages",
      "Montre ou change les réglages de Jarvis elle-même, à la demande : sa voix, sa vitesse de parole, son ton (sobre, familier, cru), le mot "
      "de réveil, l'écoute après une réponse, l'heure du rapport du matin, le mode du cerveau (forfait, mixte, "
      "local)… Action 'lister' pour voir les réglages et les valeurs possibles, 'changer' avec le nom du "
      "réglage et la valeur. Après un changement de voix, dis une courte phrase pour qu'il l'entende.",
      {"action": {"type": "string", "enum": ["lister", "changer"]},
       "reglage": {"type": "string", "enum": list(SETTINGS)}, "valeur": {"type": "string"}}, ["action"])
def reglages(action: str, reglage: str = "", valeur: str = "") -> str:
    from .registry import runtime
    cfg = runtime.config

    def current(key: str):
        section, name, _ = SETTINGS[key]
        return (cfg.get(section) or {}).get(name) if section else cfg.get(name)

    if action == "lister" or reglage not in SETTINGS:
        return "\n".join(f"- {k} : {current(k)!r} ({SETTINGS[k][2]})" for k in SETTINGS)
    section, name, _ = SETTINGS[reglage]
    value: object = valeur.strip()
    note = ""
    if reglage == "voix":
        from .files import _norm
        key = _norm(valeur).split()[-1] if valeur.strip() else ""
        if key not in VOICES:
            return f"ERREUR : voix inconnue. Voix possibles : {', '.join(sorted(VOICES))}."
        value = VOICES[key]
    elif reglage == "moteur_voix":
        value = valeur.strip().lower()
        value = {"locale": "piper", "local": "piper", "internet": "edge", "windows": "sapi"}.get(value, value)
        if value not in ("edge", "piper", "sapi"):
            return "ERREUR : moteurs possibles : edge, piper, sapi."
    elif reglage == "vitesse_voix":
        n = max(-30, min(50, int(float(valeur.replace("%", "").replace("+", "") or 0))))
        value = f"{n:+d}%"
    elif reglage == "sortie_voix":
        value = valeur.strip().lower() or "auto"
        value = {"haut parleurs": "haut-parleurs", "hautparleurs": "haut-parleurs", "pc": "haut-parleurs",
                 "ordinateur": "haut-parleurs", "tele": "tv", "télé": "tv", "television": "tv", "télévision": "tv"}.get(value, value)
    elif reglage == "volume_voix":
        value = max(0, min(100, int(float(valeur.replace("%", "").replace(",", ".") or 100))))
    elif reglage == "conversation":
        value = "suivi" if valeur.strip().lower() in ("suivi", "non", "mot de reveil", "mot de réveil", "normale", "false") else "continue"
    elif reglage == "veille_conversation":
        value = max(5.0, min(600.0, float(valeur.replace(",", "."))))
    elif reglage == "pauses_tolerees":
        value = max(0.0, min(6.0, float(valeur.replace(",", "."))))
    elif reglage in ("ecoute_apres_reponse", "pause_fin_de_phrase"):
        value = max(0.0, min(30.0, float(valeur.replace(",", "."))))
    elif reglage in ("confirmations", "ordres_directs"):
        value = valeur.strip().lower() in ("oui", "true", "1", "on", "vrai")
    elif reglage == "taille_forme":
        value = max(0.6, min(3.0, float(valeur.replace(",", "."))))
        note = " Ce changement sera pris en compte au prochain lancement de Jarvis."
    elif reglage == "taille_apercu":
        mots = valeur.strip().lower().replace(",", ".").replace("%", "")
        avant = float(current("taille_apercu") or 0.66)
        nommes = {"petit": 0.33, "petite": 0.33, "moyen": 0.5, "moyenne": 0.5, "normal": 0.66, "normale": 0.66,
                  "grand": 0.85, "grande": 0.85}
        if "plus petit" in mots or "reduis" in mots or "réduis" in mots or "moins" in mots:
            value = avant * 0.7
        elif "plus grand" in mots or "agrandis" in mots or "plus haut" in mots:
            value = avant * 1.3
        elif mots in nommes:
            value = nommes[mots]
        else:
            try:
                value = float(mots) / (100 if float(mots) > 1 else 1)
            except ValueError:
                return "ERREUR : dis petit, moyen, normal, grand, plus petit ou plus grand."
        value = round(max(0.2, min(0.9, float(value))), 2)
        note = (" Appliqué au prochain affichage. Si tu l'as placé à la souris, double-clique sa barre du haut "
                "pour qu'il reprenne cette taille.")
    elif reglage == "ton":
        value = valeur.strip().lower()
        if value not in ("sobre", "familier", "cru"):
            return "ERREUR : tons possibles : sobre, familier, cru."
        note = " Ce changement sera pris en compte au prochain lancement de Jarvis."
    elif reglage == "muet":
        value = valeur.strip().lower() in ("oui", "true", "1", "on", "vrai", "muet", "coupe", "coupee", "coupée")
        core = getattr(runtime, "core", None)
        if core is not None and hasattr(core, "set_mute") and getattr(core, "config", None) is cfg:
            return core.set_mute(value)
    elif reglage == "reponses":
        from ..brain import style_of
        value = style_of({"assistant": {"reponses": valeur}})
        if valeur.strip().lower() in ("long", "longue", "longues", "longuement", "developpe", "développé", "normal"):
            value = "conversation"
        core = getattr(runtime, "core", None)
        if core is not None and hasattr(core, "set_style") and getattr(core, "config", None) is cfg:
            return core.set_style(value)
    elif reglage == "mot_de_reveil":
        value = "hey_jarvis" if "hey" in valeur.lower() else "jarvis"
    elif reglage == "cerveau":
        value = {"local": "ollama"}.get(valeur.strip().lower(), valeur.strip().lower())
        if value not in ("forfait", "mixte", "ollama"):
            return "ERREUR : modes possibles : local, mixte, forfait."
        note = " Ce changement sera pris en compte au prochain lancement de Jarvis."
        if value != "ollama" and not said_by_user(r"claude|clode|claud|forfait|mixte|en ligne"):
            return ("ERREUR : passer par Claude ne se décide pas à sa place. Il doit le demander lui-même "
                    "(« passe en mode forfait », « passe en mode mixte »).")
        if value != "forfait":
            from .. import local
            state = local.check(cfg)
            if not state["ok"]:                             # pas prêt : on ne casse pas ce qui marche
                return f"ERREUR : le mode local n'est pas prêt, je ne change rien. {state['message']}"
            note += f" {state['message']}"
        core = getattr(runtime, "core", None)
        if core is not None and hasattr(core, "set_mode") and getattr(core, "config", None) is cfg:  # tout de suite
            out = getattr(core, "demander_mode", core.set_mode)(value)      # 0.45 : en ligne seulement avec un oui
            return out if out.startswith(("ERREUR", "D'accord")) else out + " C'est en place tout de suite, sans relancer."
    if reglage != "cerveau":                                # le mode du cerveau ne change qu'au prochain lancement
        target = cfg.setdefault(section, {}) if section else cfg
        target[name] = value                                # effet immédiat (la voix relit ce réglage à chaque phrase)
    _config.save_setting(section, name, value)
    return f"Réglage « {reglage} » : {value!r}.{note}"


# --- cerveau local : profils de modèles, renfort de Claude et mémoire de la carte graphique
def said_by_user(pattern: str) -> bool:
    """Vrai si la phrase que l'utilisateur vient de dire contient ce mot : certains accords doivent venir de lui."""
    from ..accords import dite
    from ..direct import fold
    return bool(re.search(rf"\b(?:{pattern})\b", fold(dite())))


def find_profile(cfg: dict, wanted: str) -> str | None:
    """Le profil désigné par ce mot : son nom, un de ses alias (« sans filtre », « code »…), ou son début."""
    from ..direct import fold
    w = fold(wanted).strip()
    w = re.sub(r"^(?:le |la |l'|en |au |a |mode |profil |modele )+", "", w).strip()
    profils = cfg["cerveau"].get("profils") or {}
    for name, p in profils.items():
        if w == fold(name) or w in [fold(a) for a in (p.get("alias") or [])]:
            return name
    for name in profils:
        if len(w) >= 3 and fold(name).startswith(w):
            return name
    return None


@tool("profil_modele",
      "Profils de modèles locaux (généraliste, abliterated = sans filtre, développement, rapide, gros = 26 "
      "milliards, plus fin mais plus lent). Action 'lister' : "
      "les profils, leur modèle, lequel est actif, lesquels sont téléchargés. Action 'changer' avec le profil : "
      "change tout de suite de modèle, sans relancer Jarvis (l'ancien quitte la carte graphique). Pour « passe en "
      "mode développement », « prends le modèle rapide », « mode sans filtre », « quel modèle utilises-tu ». "
      "Action 'installer_gros' : télécharge et mesure le gros modèle (« installe le gros modèle »).",
      {"action": {"type": "string", "enum": ["lister", "changer", "installer_gros"]}, "profil": {"type": "string"}},
      ["action"])
def profil_modele(action: str, profil: str = "") -> str:
    from .. import local
    from .registry import runtime
    cfg = runtime.config
    c = cfg["cerveau"]
    brain = getattr(runtime.core, "brain", None)
    is_local = hasattr(brain, "set_profile")
    if action == "installer_gros":                  # « installe le gros modèle » : téléchargement et mesures, à part
        bat = _config.ROOT / "Installer-gros-modele.bat"
        if not IS_WIN or not bat.exists():
            return "ERREUR : Installer-gros-modele.bat est introuvable dans mon dossier. Dis « mets-toi à jour » d'abord."
        subprocess.Popen(["cmd", "/c", "start", "Jarvis - gros modele", "cmd", "/c", str(bat)], cwd=str(_config.ROOT))
        return ("Installation du gros modèle lancée dans une fenêtre à part : environ 24 gigas à "
                "télécharger, puis les mesures. À la fin, la fenêtre dit lequel est gardé ; relance-moi ensuite.")
    if action != "changer" or not profil.strip():
        names = local.models(cfg)
        up = bool(names) or bool(local.version(cfg))
        lines = []
        for name in c["profils"]:
            p = _config.profile(cfg, name)
            here = "" if not up else (" — téléchargé" if local.present(p["modele"], names) else " — PAS téléchargé")
            mark = " (actif)" if name == c.get("profil") and is_local else ""
            lines.append(f"- {name}{mark} : {p['modele']}{here} — {p['pour']}")
        head = ("Profils de modèles locaux :" if is_local else
                "Jarvis tourne sur Claude (mode forfait) ; profils locaux prévus :")
        return "\n".join([head] + lines + ([] if up else ["Ollama ne répond pas : état des téléchargements inconnu."]))
    name = find_profile(cfg, profil)
    kind = {"local": "ollama", "ollama": "ollama", "mixte": "mixte", "claude": "forfait", "forfait": "forfait",
            "cloud": "forfait"}.get(profil.strip().lower())
    if name is None and kind and hasattr(runtime.core, "set_mode"):    # « profil local » : c'est le MODE qu'il veut
        return getattr(runtime.core, "demander_mode", runtime.core.set_mode)(kind)
    if name is None:
        return f"ERREUR : profil inconnu. Profils : {', '.join(c['profils'])}."
    if not is_local:
        _config.save_setting("cerveau", "profil", name)
        c["profil"] = name
        return (f"Profil {name} retenu pour le mode local. Jarvis tourne en ce moment sur Claude : il servira "
                "quand le mode local sera en service.")
    out = brain.set_profile(name)
    if not out.startswith("ERREUR"):
        _config.save_setting("cerveau", "profil", name)
    elif name == "gros" and "pas téléchargé" in out:
        return "ERREUR : le gros modèle n'est pas encore téléchargé. Dis « installe le gros modèle » : je m'en occupe."
    return out


@tool("renfort_claude",
      "Autorise ou interdit, une fois pour toutes, le recours à Claude (en ligne) quand le modèle local ne sait pas "
      "faire. Coupé d'origine : sans cette autorisation, Jarvis demande à chaque fois. N'autoriser QUE si "
      "l'utilisateur vient de le demander lui-même (« tu peux repasser par Claude ») ; « n'utilise plus Claude », "
      "« reste en local » le coupent.",
      {"actif": {"type": "boolean"}}, ["actif"])
def renfort_claude(actif: bool) -> str:
    from .registry import runtime
    brain = getattr(runtime.core, "brain", None)
    if not hasattr(brain, "set_renfort"):
        if hasattr(brain, "set_profile"):
            return ("Jarvis est en mode tout local : Claude n'est jamais appelé. Pour pouvoir lui passer la main "
                    "sur accord, il faut le mode mixte (outil reglages, réglage « cerveau »).")
        return ("ERREUR : il n'y a pas de modèle local en service : Jarvis tourne entièrement sur Claude (mode "
                "forfait). Pour un mode local ou mixte, utiliser l'outil reglages (réglage « cerveau »), ce qui "
                "demande Ollama et un modèle installés sur le PC.")
    if actif and not said_by_user(r"claude|clode|claud|renfort|en ligne"):
        return ("ERREUR : cette autorisation ne se donne pas à sa place. Il doit le dire lui-même "
                "(« tu peux repasser par Claude »).")
    brain.set_renfort(actif)
    return "Renfort de Claude autorisé." if actif else "Renfort de Claude coupé : je reste en local."


@tool("liberer_carte_graphique",
      "Décharge le modèle local de la carte graphique pour laisser toute la mémoire à un programme qui en a "
      "besoin (génération d'images ou de vidéos). À appeler AVANT de lancer une génération. Le modèle se "
      "recharge tout seul à la demande suivante.")
def liberer_carte_graphique() -> str:
    from .registry import runtime
    brain = getattr(runtime.core, "brain", None)
    if not hasattr(brain, "release"):
        return "Rien à libérer : le raisonnement se fait en ligne, la carte graphique est déjà disponible."
    return "Carte graphique libérée." if brain.release() else "ERREUR : le modèle local n'a pas répondu."


# --- liste de tâches --------------------------------------------------------
def _tasks_file() -> Path:
    return DATA / "taches.json"


_taches = threading.RLock()             # l'encadré et la voix cochent la même liste


def _load_tasks() -> list[dict]:
    return _config.lire_json(_tasks_file(), [])


@tool("taches", "Liste de choses à faire de l'utilisateur : ajouter, lister, terminer (cocher) ou supprimer.",
      {"action": {"type": "string", "enum": ["ajouter", "lister", "terminer", "supprimer"]},
       "texte": {"type": "string", "description": "La tâche, ou un extrait pour la retrouver."}}, ["action"])
def taches(action: str, texte: str = "") -> str:
    with _taches:
        return _changer_taches(action, texte)


def _changer_taches(action: str, texte: str) -> str:
    from . import annulation
    items = _load_tasks()
    if action == "ajouter":
        items.append({"texte": texte.strip(), "fait": False, "date": time.strftime("%d/%m/%Y")})
        annulation.record(f"tâche « {texte.strip()[:50]} »", lambda: _config.ecrire_json(
            _tasks_file(), [t for t in _load_tasks() if t["texte"] != texte.strip()], 2))
    elif action in ("terminer", "supprimer"):
        if not texte.strip():
            return "ERREUR : quelle tâche ? Il me faut quelques mots de son texte."
        hits = [t for t in items if texte.lower() in t["texte"].lower()]
        if not hits:
            return f"ERREUR : aucune tâche contenant '{texte}'."
        partis = [dict(t) for t in hits]
        textes = {t["texte"] for t in partis}
        annulation.record(f"{'tâche cochée' if action == 'terminer' else 'suppression de la tâche'} « {partis[0]['texte'][:50]} »",
                          lambda: _config.ecrire_json(_tasks_file(), [t for t in _load_tasks() if t["texte"] not in textes] + partis, 2))
        for t in hits:
            if action == "terminer":
                t["fait"] = True
            else:
                items.remove(t)
    if action != "lister":
        _config.ecrire_json(_tasks_file(), items, 2)
    todo = [t for t in items if not t["fait"]]
    return (f"{len(todo)} tâche(s) à faire :\n" + "\n".join(f"- {t['texte']} (ajoutée le {t['date']})" for t in todo)
            if todo else "Aucune tâche en attente.")
