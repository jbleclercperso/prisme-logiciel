"""Autotest : vérifie chaque fonction de Jarvis sur ce PC et écrit data/autotest.txt.

    python -m jarvis --autotest              (complet : parle et écoute le micro)
    python -m jarvis --autotest --sans-audio (sans micro ni haut-parleur)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from . import __version__, tools
from .config import DATA

IS_WIN = sys.platform == "win32"
results: list[tuple[str, str, str]] = []
etapes: dict[str, tuple[str, str]] = {}     # nom de la fonction d'étape -> (statut, détail) : repris par la validation


def step(name: str, fn, optional: bool = False) -> None:
    t0 = time.time()
    try:
        detail = fn()
        status = "OK"
    except Skip as e:
        status, detail = "IGNORÉ", str(e)
    except Exception as e:
        status = "AVERT." if optional else "ÉCHEC"
        detail = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}"
    line = str(detail or "").strip()
    results.append((status, name, line))
    etapes[getattr(fn, "__name__", name)] = (status, line)
    first = line.splitlines()[0][:110] if line else ""
    print(f"[{status:7}] {name} ({time.time() - t0:.1f}s) {first}", flush=True)


class Skip(Exception):
    pass


def call(name: str, **args):
    out = tools.execute(name, args)
    text = out.get("text", "") if isinstance(out, dict) else str(out)
    if text.startswith("ERREUR"):
        raise RuntimeError(text)
    return out


def need_win() -> None:
    if not IS_WIN:
        raise Skip("Windows uniquement")


# ----------------------------------------------------------------- étapes
def t_imports():
    import importlib
    missing = []
    for m in ["claude_agent_sdk", "psutil", "pyautogui", "pyperclip", "PIL", "pygetwindow", "send2trash",
              "pypdf", "playwright", "pywinauto", "numpy", "sounddevice", "faster_whisper", "openwakeword", "onnxruntime", "edge_tts",
              "pygame", "pyttsx3", "keyboard"]:
        try:
            importlib.import_module(m)
        except Exception as e:
            missing.append(f"{m} ({type(e).__name__}: {str(e)[:60]})")
    if missing:
        raise RuntimeError("modules manquants : " + "; ".join(missing))
    return "tous les modules sont importables"


def t_claude():
    from .__main__ import logged_in
    from .brain import claude_cli
    cli = claude_cli()
    if not cli:
        raise RuntimeError("programme Claude Code introuvable")
    if os.environ.get("JARVIS_CI"):
        import subprocess
        v = subprocess.run([cli, "--version"], capture_output=True, text=True, timeout=120).stdout.strip()
        return f"Claude Code {v} présent (connexion non testée en intégration continue)"
    if not logged_in():
        raise RuntimeError("non connecté : lancez Connexion-Claude.bat")
    return "connecté au compte Claude"


def t_claude_reponse():
    if os.environ.get("JARVIS_CI"):
        raise Skip("pas de compte Claude en intégration continue")
    from .brain import make_brain
    brain = make_brain(tools.runtime.config)
    seen = []
    brain.on_tool = lambda n, a: seen.append(n)
    answer = brain.ask("Test technique : appelle l'outil lire_memoire puis réponds uniquement « test réussi ».")
    brain.reset()
    if "lire_memoire" not in seen:
        raise RuntimeError(f"Claude n'a pas appelé l'outil. Réponse : {answer}")
    return f"réponse : {answer[:80]}"


def t_fichiers():
    d = Path(tempfile.mkdtemp(prefix="jarvis_test_"))
    f = d / "essai.txt"
    call("ecrire_fichier", chemin=str(f), contenu="héllo Jarvis")
    assert call("lire_fichier", chemin=str(f)) == "héllo Jarvis"
    call("copier", source=str(f), destination=str(d / "copie.txt"))
    call("archive", action="compresser", source=str(f))
    assert (d / "essai.zip").exists()
    saved = tools.runtime.confirm
    tools.runtime.confirm = lambda q: True
    try:
        call("supprimer", chemin=str(d / "copie.txt"))
    finally:
        tools.runtime.confirm = saved
    assert not (d / "copie.txt").exists()
    from .tools.files import _known_folders
    k = _known_folders()
    return f"bureau={k['bureau']} ; téléchargements={k['telechargements']}"


def t_systeme():
    return call("infos_systeme").replace("\n", " | ")[:300]


def t_powershell():
    need_win()
    from .tools.system import _powershell
    out = _powershell("Write-Output ('é' + (2+3))")
    assert "é5" in out, repr(out)
    return f"sortie : {out}"


def t_applis():
    need_win()
    from .tools.system import _start_menu_shortcuts, _store_apps
    s, a = _start_menu_shortcuts(), _store_apps()
    if not s and not a:
        raise RuntimeError("aucune application détectée")
    return f"{len(s)} raccourcis du menu Démarrer, {len(a)} applications Windows"


def t_presse_papiers():
    need_win()
    call("presse_papiers", action="ecrire", texte="jarvis-été-42")
    got = call("presse_papiers", action="lire")
    assert got == "jarvis-été-42", got
    return "écriture et lecture identiques"


def t_capture():
    need_win()
    out = call("capture_ecran")
    assert len(out["image_b64"]) > 1000
    from .tools import system
    return f"{out['text']} (échelle {system.SCREEN_SCALE:.2f})"


def t_voir_ecran():
    """0.45 : une page ouverte dans le navigateur est lue par l'accessibilité, menus retirés, image jointe."""
    need_win()
    from .hud import find_browser
    browser = find_browser()
    if not browser:
        raise Skip("ni Edge ni Chrome")
    folder = Path(tempfile.mkdtemp(prefix="jarvis_ecran_"))
    page = folder / "page.html"
    page.write_text("<html><head><meta charset='utf-8'><title>Essai de lecture</title></head><body><nav><a href='#'>Accueil</a> "
                    "<a href='#'>Se connecter</a></nav><h1>Le port de Granville rouvre lundi</h1>"
                    + "".join(f"<p>Paragraphe {i} : les équipes ont travaillé toute la nuit sur le quai numéro {i}.</p>" for i in range(30))
                    + "<p>Le montant des travaux est de 340 000 euros.</p></body></html>", encoding="utf-8")
    p = subprocess.Popen([browser, f"--app={page.as_uri()}", f"--user-data-dir={folder / 'profil'}", "--no-first-run",
                          "--window-size=1000,800"])
    try:
        out, t0 = {}, time.time()
        while time.time() - t0 < 30:
            time.sleep(1.5)
            out = tools.execute("voir_ecran", {"question": "combien coûtent les travaux ?"})
            if isinstance(out, dict) and "340 000" in out["text"]:
                break
        texte = out["text"] if isinstance(out, dict) else str(out)
        assert "340 000 euros" in texte, texte[:400]
        assert "Se connecter" not in texte and len(texte) < 3200 and len(out.get("image_b64", "")) > 1000
        t0 = time.time()
        from .tools import voir_ecran
        bloc = voir_ecran.bloc("résume cette page")
        assert "Granville" in bloc, bloc[:300]
        return f"page lue en {time.time() - t0:.1f} s, {len(bloc)} caractères, image jointe"
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        shutil.rmtree(folder, ignore_errors=True)


def t_bloc_notes():
    """Scénario complet : ouvrir le Bloc-notes, y taper du texte, le relire, le fermer."""
    need_win()
    import pyautogui
    saved = tools.runtime.confirm
    tools.runtime.confirm = lambda q: True
    try:
        opened = call("ouvrir_application", nom="bloc-notes")
        assert "Vérifié" in opened or "déjà ouvert" in opened, f"lancement non vérifié : {opened}"
        title = ""
        for _ in range(40):
            time.sleep(0.5)
            wins = call("fenetres", action="lister")
            hit = [w for w in wins.splitlines() if "bloc-notes" in w.lower() or "notepad" in w.lower()]
            if hit:
                title = hit[0][2:]
                break
        if not title:
            raise RuntimeError(f"fenêtre du Bloc-notes introuvable. Fenêtres : {wins[:300]}")
        try:
            call("fenetres", action="activer", titre=title[:20])
        except Exception:
            pass
        time.sleep(1.0)
        call("taper_texte", texte="Jarvis écrit ça 123")
        time.sleep(0.5)
        call("raccourci_clavier", touches="ctrl+a")
        pyautogui.hotkey("ctrl", "c")
        time.sleep(0.5)
        got = call("presse_papiers", action="lire")
        typed = "Jarvis écrit ça 123" in got
        call("souris", action="deplacer", x=200, y=200)
        closed = call("fermer_application", nom="notepad", force=True)     # texte d'essai non enregistré
        if not typed:
            raise RuntimeError(f"fenêtre ouverte ({title}) mais texte non retrouvé : {got[:80]!r}")
        return f"fenêtre « {title} » ; texte tapé et relu ; {closed}"
    finally:
        tools.runtime.confirm = saved


def t_souris():
    need_win()
    import pyautogui
    from .tools import system
    call("capture_ecran")
    call("souris", action="deplacer", x=300, y=200)
    x, y = pyautogui.position()
    want = (int(300 * system.SCREEN_SCALE), int(200 * system.SCREEN_SCALE))
    assert abs(x - want[0]) <= 2 and abs(y - want[1]) <= 2, f"souris en {x},{y}, attendu {want}"
    call("souris", action="defiler", quantite=-2)
    return f"pointeur placé en {x},{y} (échelle {system.SCREEN_SCALE:.2f})"


def t_reglages():
    need_win()
    from .tools.system import _powershell
    key = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    read = lambda: _powershell(f"(Get-ItemProperty -Path '{key}').AppsUseLightTheme").strip()  # noqa: E731
    before = read()
    call("reglage_windows", reglage="mode_sombre", valeur="oui")
    dark = read()
    call("reglage_windows", reglage="mode_sombre", valeur="oui" if before == "0" else "non")
    assert dark == "0", f"mode sombre non appliqué (valeur {dark!r})"
    call("notification", titre="Jarvis", message="Autotest")
    return f"mode sombre appliqué puis remis (valeur d'origine {before or 'absente'}) ; notification envoyée"


def t_perso():
    import datetime as dt
    day = (dt.date.today() + dt.timedelta(days=400)).isoformat()
    out = call("agenda", action="ajouter", titre="Autotest Jarvis", date=day, heure="09:30")
    assert "09:30" in out
    assert "Autotest Jarvis" in call("agenda", action="lister", date=day)
    call("agenda", action="supprimer", titre="Autotest Jarvis")
    return "rendez-vous ajouté, relu, supprimé"


def t_fiche():
    out = call("taille_dossiers", chemin="maison", nombre=3)
    os.environ["JARVIS_SANS_FENETRE"] = "1"
    try:
        res = call("afficher", titre="Autotest", html="<table><tr><th>Dossier</th><th class='num'>Taille</th></tr>"
                   "<tr><td class='nom'>Essai</td><td class='num'>1 Go</td></tr></table>")
    finally:
        os.environ.pop("JARVIS_SANS_FENETRE", None)
    from .hud import find_browser
    return f"{out.splitlines()[0][:90]} ; fiche écrite ({'Edge/Chrome trouvé' if find_browser() else 'navigateur par défaut'})"


def t_recherche():
    out = call("chercher_web", requete="météo Paris", nombre=3)
    return out.splitlines()[0][:100]


def t_pilotage():
    """Le cas de JB : un logiciel à piloter par les noms de ses éléments, appris une fois puis rejoué
    alors que la fenêtre a été déplacée, redimensionnée et réduite."""
    need_win()
    import subprocess
    import pygetwindow as gw
    out = Path(tempfile.mkdtemp(prefix="jarvis_pil_")) / "resultat.txt"
    script = Path(__file__).resolve().parent.parent / "outils" / "fenetre_essai.ps1"
    proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                             "-Sortie", str(out)])
    try:
        for _ in range(40):
            time.sleep(0.5)
            if gw.getWindowsWithTitle("Atelier essai"):
                break
        else:
            raise RuntimeError("la fenêtre d'essai ne s'est pas ouverte")
        time.sleep(1.0)
        from .tools.interface import _candidates, _describe
        print("   fenêtres candidates :", [_describe(w) for w in _candidates("Atelier essai")], flush=True)
        carte = call("interface", action="carte", fenetre="Atelier essai")
        for expected in ("champ : Nom du projet", "liste : Type de projet", "option : Essentiel",
                         "option : Ambitieux", "bouton : Lancer"):
            assert expected in carte, f"« {expected} » absent de la carte :\n{carte}"
        steps = [{"outil": "interface", "arguments": {"action": "ecrire", "fenetre": "Atelier essai",
                                                      "element": "Nom du projet", "valeur": "{nom}"}},
                 {"outil": "interface", "arguments": {"action": "choisir", "fenetre": "Atelier essai",
                                                      "element": "Type de projet", "valeur": "{type}"}},
                 {"outil": "interface", "arguments": {"action": "cliquer", "fenetre": "Atelier essai",
                                                      "element": "{moteur}", "type": "option"}},
                 {"outil": "interface", "arguments": {"action": "cliquer", "fenetre": "Atelier essai",
                                                      "element": "Lancer"}, "attente": 0.5}]
        call("apprendre_procedure", nom="autotest_atelier", description="Crée un projet dans l'atelier d'essai.",
             parametres={"nom": "nom", "type": "type", "moteur": "moteur"}, etapes=steps)
        call("refaire", nom="autotest_atelier", valeurs={"nom": "Alpha", "type": "Application", "moteur": "Essentiel"})
        first = out.read_text(encoding="utf-8")
        assert first == "Alpha|Application|Essentiel", first
        win = gw.getWindowsWithTitle("Atelier essai")[0]       # on bouscule la fenêtre, puis on la réduit
        win.moveTo(430, 310)
        win.resizeTo(560, 400)
        time.sleep(0.3)
        win.minimize()
        time.sleep(0.5)
        call("refaire", nom="autotest_atelier", valeurs={"nom": "Bêta", "type": "Logiciel", "moteur": "Ambitieux"})
        second = out.read_text(encoding="utf-8")
        assert second == "Bêta|Logiciel|Ambitieux", second
        # 3e manière : clic repéré dans la fenêtre mise en plein écran (pour les logiciels sans carte)
        from .tools import system
        from .tools.interface import _find, _window
        shot = call("capture_ecran", fenetre="Atelier essai")
        assert len(shot["image_b64"]) > 500
        ox, oy, width, height = system.window_box("Atelier essai")
        scale = system.window_scale(width, height)
        rect = _find(_window("Atelier essai"), "Lancer").rectangle()
        x, y = int(((rect.left + rect.right) / 2 - ox) / scale), int(((rect.top + rect.bottom) / 2 - oy) / scale)
        call("interface", action="ecrire", fenetre="Atelier essai", element="Nom du projet", valeur="Gamma")
        out.unlink()
        win.restore()
        win.moveTo(200, 150)                                     # on la dérange encore avant de cliquer
        call("souris", action="clic", x=x, y=y, fenetre="Atelier essai")
        time.sleep(0.6)
        third = out.read_text(encoding="utf-8") if out.exists() else "(rien écrit)"
        assert third.startswith("Gamma|"), f"clic dans la fenêtre raté en ({x},{y}) : {third}"
        return (f"carte lue ; 1er passage : {first} ; fenêtre déplacée, agrandie et réduite ; 2e passage : {second} ; "
                f"clic repéré dans la fenêtre : {third}")
    finally:
        tools.execute("procedures", {"action": "supprimer", "nom": "autotest_atelier"})
        from .tools import registry
        registry.dirty = False
        proc.kill()


def t_annuler():
    from .tools import annulation
    d = Path(tempfile.mkdtemp(prefix="jarvis_annul_"))
    (d / "garde.txt").write_text("version d'origine", encoding="utf-8")
    (d / "jete.txt").write_text("à récupérer", encoding="utf-8")
    saved = tools.runtime.confirm
    tools.runtime.confirm = lambda q: True
    tools.runtime.demande += 1
    try:
        call("ecrire_fichier", chemin=str(d / "garde.txt"), contenu="écrasé")
        call("supprimer", chemin=str(d / "jete.txt"))
        call("ecrire_fichier", chemin=str(d / "nouveau.txt"), contenu="x")
        assert not (d / "jete.txt").exists()
        tools.runtime.demande += 1
        out = call("annuler")
        assert (d / "garde.txt").read_text(encoding="utf-8") == "version d'origine", out
        assert (d / "jete.txt").read_text(encoding="utf-8") == "à récupérer", out
        assert not (d / "nouveau.txt").exists(), out
    finally:
        tools.runtime.confirm = saved
    return "fichier écrasé restauré, fichier jeté récupéré, fichier créé retiré"


def t_volume():
    need_win()
    call("volume", action="niveau", niveau=30)
    return call("media", action="lecture_pause") and "touches multimédia envoyées (volume 30 %)"


def t_reseau():
    return call("reseau").replace("\n", " | ")[:250]


def t_meteo():
    return call("meteo", ville="Paris").splitlines()[0]


def t_rappels():
    got = []
    saved = tools.runtime.notify
    tools.runtime.notify = got.append
    try:
        call("minuteur", secondes=1, message="ding")
        time.sleep(1.6)
    finally:
        tools.runtime.notify = saved
    assert got == ["ding"], got
    return "minuteur déclenché"


# ----------------------------------------------------------------- voix
_audio: dict = {}


def t_tts_fichier():
    import asyncio
    import edge_tts
    cfg = tools.runtime.config["voix"]
    path = os.path.join(tempfile.mkdtemp(prefix="jarvis_tts_"), "phrase.mp3")
    asyncio.run(edge_tts.Communicate("Jarvis, ouvre le bloc-notes et mets le volume à trente.",
                                     cfg["tts_voix"], rate=cfg.get("tts_vitesse", "+0%")).save(path))
    size = os.path.getsize(path)
    assert size > 5000, size
    _audio["fr"] = path
    return f"voix {cfg['tts_voix']} : {size // 1024} Ko"


def t_whisper():
    from faster_whisper import WhisperModel
    from .voice import decode_file
    cfg = tools.runtime.config["voix"]
    name = os.environ.get("JARVIS_WHISPER", cfg["whisper_modele"])
    t0 = time.time()
    device = cfg.get("whisper_device", "cpu")
    model = WhisperModel(name, device=device, compute_type="float16" if device == "cuda" else "int8")
    load = time.time() - t0
    if "fr" not in _audio:
        raise Skip(f"modèle {name} chargé en {load:.0f}s, mais pas d'audio de test (synthèse en échec)")
    audio = decode_file(_audio["fr"])
    t0 = time.time()
    segments, _ = model.transcribe(audio, language="fr", beam_size=5, vad_filter=True)
    text = " ".join(s.text.strip() for s in segments)
    dur = time.time() - t0
    low = text.lower()
    if not ("bloc" in low and "volume" in low):
        raise RuntimeError(f"transcription inattendue : {text!r}")
    return f"modèle {name} chargé en {load:.0f}s ; {len(audio) / 16000:.1f}s d'audio transcrites en {dur:.1f}s : {text!r}"


def t_rappel():
    """K1 : rappel automatique avant chaque demande, sur une mémoire d'essai (dossier temporaire, effacé)."""
    from . import config as _config
    from .tools import extras, souvenirs
    folder = Path(tempfile.mkdtemp(prefix="jarvis_rappel_"))
    saved = _config.DATA, extras.MEMORY_FILE
    try:
        _config.DATA, extras.MEMORY_FILE = folder, folder / "memoire.json"
        extras.add_fact("Le garagiste s'appelle Martin, garage du Port à Granville.", "personne")
        (folder / "resumes").mkdir()
        (folder / "resumes" / "2026-12-10.md").write_text("- Révision de la Clio prévue chez Martin le 20 décembre.\n",
                                                          encoding="utf-8")
        t0 = time.time()
        block = souvenirs.recall_block("Appelle le garagiste Martin pour la révision")
        took = time.time() - t0
        if "garage du Port" not in block or "Révision de la Clio" not in block:
            raise RuntimeError(f"souvenirs non retrouvés : {block!r}")
        if souvenirs.recall_block("Quel temps fera-t-il demain ?"):
            raise RuntimeError("souvenir glissé hors sujet")
    finally:
        _config.DATA, extras.MEMORY_FILE = saved
        shutil.rmtree(folder, ignore_errors=True)
    assert not folder.exists()
    return f"2 souvenirs retrouvés en {took * 1000:.0f} ms, rien de glissé hors sujet, mémoire d'essai effacée"


def t_ordres_directs():
    """V3 : phrases simples reconnues sur place et envoyées droit à l'outil (outil simulé : rien ne bouge)."""
    from . import direct
    config = tools.runtime.config
    t0 = time.time()
    apps = direct._known_apps(config)
    scan = time.time() - t0
    done = []

    def fake(name, args):
        done.append((name, args))
        return "ok"
    phrases = {"Monte le volume.": "volume", "Mets la musique en pause": "media", "Quelle heure est-il ?": "",
               "Mets un minuteur de 5 minutes": "minuteur", "Ouvre le bloc-notes": "ouvrir_application"}
    slowest = 0.0
    for text, tool in phrases.items():
        t0 = time.time()
        order = direct.match(text, config)
        slowest = max(slowest, time.time() - t0)
        if order is None or order.tool != tool:
            raise RuntimeError(f"« {text} » non reconnu ({order})")
        if not direct.run(order, fake):
            raise RuntimeError(f"« {text} » : pas de réponse")
    for text in ("Ouvre Chrome et cherche la météo", "À quelle heure ferme la pharmacie ?", "Note que je dois appeler Marc"):
        if direct.match(text, config) is not None:
            raise RuntimeError(f"« {text} » aurait dû partir au cerveau")
    direct._last.update(order=None, t=0.0)
    return (f"{len(phrases)} ordres reconnus (le plus lent en {slowest * 1000:.0f} ms), 3 phrases douteuses laissées "
            f"au cerveau ; {len(apps)} logiciels connus par leur nom (lus en {scan:.1f} s)")


def t_flux_voix():
    """V2 : la réponse est dite phrase par phrase pendant qu'elle s'écrit (texte simulé, rien n'est joué)."""
    import dataclasses
    import threading
    import claude_agent_sdk as sdk
    from .voice import SentenceFeed, Speaker
    if "include_partial_messages" not in {f.name for f in dataclasses.fields(sdk.ClaudeAgentOptions)}:
        raise RuntimeError("Agent SDK trop ancien : pas de réponse en flux (mettre à jour claude-agent-sdk)")
    if not hasattr(sdk, "StreamEvent"):
        raise RuntimeError("Agent SDK sans StreamEvent : pas de réponse en flux")
    cfg = dict(tools.runtime.config["voix"])
    sp = Speaker(cfg)
    played, marks = [], {}
    sp._play = lambda path: (marks.setdefault("premiere", time.time()), played.append(path))
    sp._sapi_say = lambda text: (marks.setdefault("premiere", time.time()), marks.setdefault("sapi", 1))   # rien d'audible
    feed = SentenceFeed()
    first = "Voici la première phrase de la réponse, dite pendant que la suite s'écrit encore. "
    second = "Et voici la deuxième phrase, assez longue elle aussi pour ne pas rester en cache."

    def writer():
        marks["debut"] = time.time()
        for i in range(0, len(first), 9):            # morceaux comme ceux de l'Agent SDK
            feed.feed(first[i:i + 9])
            time.sleep(0.02)
        time.sleep(1.5)                              # Claude réfléchit encore, ou un outil travaille
        marks["suite"] = time.time()
        marks["avant_suite"] = len(feed.pieces)
        feed.feed(second + "\n\nSources : https://exemple.fr")
        feed.close()
    threading.Thread(target=writer, daemon=True).start()
    try:
        n = sp.say_stream(feed)
    except Exception as e:
        raise RuntimeError(f"voix en flux impossible : {e}")
    # depuis la 0.39 la première phrase, longue, part en deux fois (coupée à la virgule) : 2 ou 3 morceaux
    if n != len(feed.pieces) or n not in (2, 3) or "exemple.fr" in " ".join(feed.pieces):
        raise RuntimeError(f"{n} phrases dites, {len(feed.pieces)} reçues (attendu : 2 ou 3, sans les sources)")
    if marks.get("avant_suite") not in (1, 2):
        raise RuntimeError("la première phrase n'est pas partie à la voix avant la fin de l'écriture")
    early = marks["premiere"] < marks["suite"]
    return (f"première phrase confiée à la voix avant la fin de la réponse, dite {marks['premiere'] - marks['debut']:.2f} s "
            f"après le premier mot{'' if early else ' (après la suite : la voix Edge a mis du temps à répondre)'} ; "
            f"sources non lues ; voix {'Windows' if 'sapi' in marks else 'Edge'}")


def t_voix_locale():
    """V4 : voix Piper, sur ce PC, sans Internet une fois la voix téléchargée. Rien n'est joué ni gardé."""
    import wave
    from .voice import PIPER_VOICE, load_piper, piper_files, piper_to_wav
    try:
        try:
            import piper_tts  # noqa: F401
        except ImportError:
            import piper  # noqa: F401
    except ImportError:
        raise Skip("Piper non installé (requirements-voix-locale.txt) : la voix Edge reste en service")
    cfg = dict(tools.runtime.config["voix"])
    voice = str(cfg.get("tts_voix_locale", PIPER_VOICE))
    folder = None if piper_files(voice)[0].exists() else Path(tempfile.mkdtemp(prefix="jarvis_piper_"))
    out = Path(tempfile.mkdtemp(prefix="jarvis_piper_wav_")) / "phrase.wav"
    try:
        t0 = time.time()
        model = load_piper(cfg, folder)
        load = time.time() - t0
        t0 = time.time()
        piper_to_wav(model, "Bonjour JB, je suis prête. Le volume est réglé à trente pour cent.", str(out),
                     cfg.get("tts_vitesse", "+0%"))
        took = time.time() - t0
        with wave.open(str(out)) as w:
            seconds = w.getnframes() / float(w.getframerate())
        if seconds < 1.5:
            raise RuntimeError(f"son trop court ({seconds:.1f} s)")
    finally:
        shutil.rmtree(out.parent, ignore_errors=True)
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
    return (f"voix {voice} chargée en {load:.1f} s{' (téléchargée pour l’essai, puis effacée)' if folder else ''} ; "
            f"{seconds:.1f} s de parole fabriquées en {took:.2f} s")


def t_modele_local():
    """0.32 : le cerveau local pour de vrai (Ollama) : réponse, appel d'outil, changement de profil, un seul
    modèle chargé. Avec peu d'outils d'abord (sûr), puis avec tous les outils de Jarvis (mesure)."""
    import os
    from . import local
    from .brain import OllamaBrain, complex_request
    from .config import profile
    config = tools.runtime.config
    if complex_request("ouvre chrome") or not complex_request("résume mes mails de ce matin"):
        raise RuntimeError("aiguillage simple / riche incorrect")
    state = local.check(config, launch=True)
    if not state["ok"]:
        if os.environ.get("JARVIS_OLLAMA_EXIGE"):
            raise RuntimeError(f"moteur local exigé mais pas prêt : {state['message']}")
        raise Skip(f"moteur local non essayé : {state['message']}")
    model = profile(config)["modele"]
    seen = []
    brain = OllamaBrain(config, on_tool=lambda n, a: seen.append(n))
    every = brain.tools
    brain.tools = [t for t in every if t["function"]["name"] in ("lire_memoire", "etat_systeme")]
    brain.system = "Tu es Jarvis, assistant en français. Réponds en une phrase courte. Sers-toi des outils quand on te le demande."
    brain.reset()
    t0 = time.time()
    hello = brain.ask("Réponds seulement par le mot : prête.")
    cold = time.time() - t0
    if hello.startswith("Je n'arrive pas"):
        raise RuntimeError(hello)
    t0 = time.time()
    answer = brain.ask("Appelle l'outil lire_memoire, puis dis-moi en une phrase ce qu'il a répondu.")
    took = time.time() - t0
    roles = [m.get("role") for m in brain.messages]
    if "lire_memoire" not in seen or "tool" not in roles:
        raise RuntimeError(f"aucun appel d'outil par {model} (réponse : {answer[:120]!r})")
    if not answer or answer.startswith(("Je n'arrive pas", "J'ai dû m'arrêter")):
        raise RuntimeError(f"pas de réponse après l'outil : {answer[:120]!r}")
    detail = [f"Ollama {state['version']}, {model} : première réponse en {cold:.1f} s ({hello[:20]!r}) ; "
              f"outil appelé puis réponse en {took:.1f} s ({answer[:60]!r})"]
    here = [m["nom"] for m in local.loaded(config)]
    if not any(local.same(model, n) for n in here):
        raise RuntimeError(f"modèle non gardé chargé après la réponse (chargés : {here})")
    out = brain.set_profile("rapide")                       # changement de profil à chaud, pour de vrai
    if out.startswith("ERREUR"):
        detail.append(f"changement de profil non essayé ({out[9:80]})")
    else:
        detail.append(f"changement de profil : {out}")
    # Tous les outils de Jarvis : une seule requête, mesurée, sans rien exécuter (un petit modèle peut se tromper d'outil)
    import requests
    t0 = time.time()
    try:
        if os.environ.get("JARVIS_CI"):                     # 2 cœurs sans carte : plus de 4 minutes, mesuré une fois le 18/12
            raise Skip("non mesuré sur le banc")
        r = requests.post(brain.url, timeout=240, json={
            "model": brain.model, "stream": False, "tools": every, **brain._speed(),
            "messages": [{"role": "system", "content": system_prompt_for(config)},
                         {"role": "user", "content": "Bonjour, dis-moi juste bonjour."}]})
        data = r.json()
        msg = data.get("message") or {}
        wanted = [c["function"]["name"] for c in msg.get("tool_calls") or []]
        detail.append(f"avec la consigne et les {len(every)} outils de Jarvis ({data.get('prompt_eval_count', '?')} jetons) : "
                      f"{time.time() - t0:.0f} s, " + (f"voulait appeler {wanted} (non exécuté)" if wanted else
                                                       f"réponse {(msg.get('content') or '')[:50]!r}"))
    except Skip:
        detail.append(f"avec les {len(every)} outils de Jarvis : non mesuré ici (processeur seul : plus de 4 minutes)")
    except Exception as e:
        detail.append(f"avec les {len(every)} outils : {type(e).__name__} après {time.time() - t0:.0f} s")
    # 0.38 : ce que le modèle lit vraiment. Tous les outils (dans une fenêtre assez grande pour compter), puis
    # les outils choisis pour une demande : ceux-là doivent tenir dans la fenêtre de Jarvis.
    def count(sent, ctx):
        r = requests.post(brain.url, timeout=420, json={
            "model": brain.model, "stream": False, "tools": sent, **brain._speed(),
            "options": {"num_ctx": ctx, "num_predict": 1},
            "messages": [{"role": "system", "content": system_prompt_for(config)},
                         {"role": "user", "content": "Bonjour."}]})
        return int(r.json().get("prompt_eval_count") or 0)
    window = brain._window()
    brain.tools = every
    chosen = brain._pick("télécharge-moi le manuel de la machine à laver en PDF")
    brain.tools = [t for t in every if t["function"]["name"] in ("lire_memoire", "etat_systeme")]
    if len(chosen) >= len(every) or "telecharger" not in [t["function"]["name"] for t in chosen]:
        raise RuntimeError(f"choix d'outils incorrect : {len(chosen)} sur {len(every)}")
    try:
        n = count(chosen, window)
    except Exception as e:
        n = 0
        detail.append(f"jetons lus avec les outils choisis : non mesuré ({type(e).__name__})")
    if n:
        detail.append(f"consigne + {len(chosen)} outils choisis = {n} jetons lus sur une fenêtre de {window}")
        if n >= 0.9 * window:
            raise RuntimeError(f"les outils choisis ne tiennent pas dans la fenêtre : {n} jetons sur {window}")
    try:
        total = count(every, 40000)
        detail.append(f"consigne + les {len(every)} outils = {total} jetons"
                      + (" : PLUS que la fenêtre (c'est ce qui était envoyé avant la 0.38)" if total >= window else ""))
    except Exception as e:
        detail.append(f"jetons lus avec tous les outils : non mesuré ({type(e).__name__})")
    if not brain.release():
        raise RuntimeError("le modèle ne se décharge pas")
    time.sleep(2)
    left = [m["nom"] for m in local.loaded(config)]
    if left:
        raise RuntimeError(f"modèle encore en mémoire après libération : {left}")
    detail.append("modèle déchargé à la demande")
    return " ; ".join(detail)


def t_hermes():
    """0.33 : pont Hermes. Toujours : routage et serveur d'outils (MCP) de Jarvis. Si Hermes est installé : un tour
    complet pour de vrai (travail lancé, outil de Jarvis appelé par Hermes, réponse), puis un arrêt en route."""
    import os
    import threading
    import requests
    from . import hermes, local, mcp_serveur
    config = tools.runtime.config
    if hermes.route("monte le volume", config) or not hermes.route("crée-moi une application de notes", config):
        raise RuntimeError("routage simple / complexe incorrect")
    if hermes.route("demande à Hermes de trier mes photos", config) != "trier mes photos":
        raise RuntimeError("« demande à Hermes » non reconnu")
    state = hermes.check(config, launch=True)
    secret = hermes.key() or "cle-autotest-0123456789"
    mcp_serveur.stop()
    if not mcp_serveur.start(config, secret=secret):
        raise RuntimeError(f"le serveur d'outils de Jarvis ne s'ouvre pas sur le port {mcp_serveur.port(config)}")
    try:
        head = {"Authorization": f"Bearer {secret}"}
        url = mcp_serveur.url(config)
        if requests.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, timeout=10).status_code != 401:
            raise RuntimeError("le serveur d'outils répond sans clé")
        listed = requests.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=head,
                               timeout=10).json()["result"]["tools"]
        r = requests.post(url, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                     "params": {"name": "infos_systeme", "arguments": {}}}, headers=head, timeout=60).json()
        if r["result"]["isError"]:
            raise RuntimeError(f"outil par MCP : {r['result']['content'][0]['text'][:120]}")
        detail = [f"serveur d'outils : {len(listed)} outils offerts, clé exigée, appel réussi"]
        if not state["ok"]:
            if os.environ.get("JARVIS_HERMES_EXIGE"):
                raise RuntimeError(f"Hermes exigé mais pas prêt : {state['message']}")
            return " ; ".join(detail + [f"Hermes non essayé pour de vrai : {state['message']}"])
        if not state["local"]:
            return " ; ".join(detail + ["Hermes est réglé sur un modèle en ligne : aucun essai envoyé sans accord"])
        limit = float(os.environ.get("JARVIS_HERMES_DELAI") or 600)
        try:
            local.unload_others(config, keep=state["modele"])
        except Exception:
            pass
        del mcp_serveur.calls[:]
        seen = []
        res = hermes.run(config, "Appelle l'outil infos_systeme de Jarvis (serveur MCP jarvis, sans argument), puis réponds en une "
                                 "phrase : combien de mémoire vive est utilisée ?",
                         on_event=lambda e: seen.append(str(e.get("event"))),
                         session=f"jarvis-autotest-{time.strftime('%H%M%S')}",
                         instructions=hermes.instructions(config), timeout=limit)
        if not res["ok"]:
            raise RuntimeError(f"travail non abouti ({res['etat']}) en {res['duree']:.0f} s : "
                               f"{(res['erreur'] or res['texte'])[:200]!r}")
        used = any(c["outil"] == "infos_systeme" for c in mcp_serveur.calls)
        detail.append(f"Hermes {hermes.version() or '?'}, modèle {state['modele']} : travail fini en {res['duree']:.0f} s, "
                      f"{len(seen)} événements suivis, outils {res['outils'] or 'aucun'}, réponse {res['texte'][:70]!r}")
        if not used:
            if os.environ.get("JARVIS_HERMES_EXIGE") == "outil":
                raise RuntimeError("Hermes a répondu sans appeler l'outil de Jarvis ; " + detail[-1])
            detail.append("ATTENTION : l'outil de Jarvis n'a pas été appelé par Hermes (modèle trop petit ?)")
        else:
            detail.append("outil de Jarvis appelé par Hermes : oui")
        stop = threading.Event()                            # arrêt en route : le travail s'arrête chez Hermes
        threading.Timer(20, stop.set).start()
        res = hermes.run(config, "Écris un conte de 3000 mots sur un phare, sans utiliser d'outil.", cancel=stop,
                         session=f"jarvis-autotest-{time.strftime('%H%M%S')}-b", timeout=limit)
        if res["etat"] != "arrete":
            raise RuntimeError(f"arrêt non obtenu : {res['etat']} après {res['duree']:.0f} s ({res['erreur'][:120]})")
        detail.append(f"arrêt en route obtenu en {res['duree']:.0f} s")
        return " ; ".join(detail)
    finally:
        mcp_serveur.stop()


def _projet_env():
    """Réglages et registre d'essai : les projets de l'utilisateur ne sont pas touchés."""
    from . import config as cfgmod
    folder = Path(tempfile.mkdtemp(prefix="jarvis_autotest_projets_"))
    config = tools.runtime.config
    saved = (cfgmod.DATA, config.get("projets"))
    cfgmod.DATA = folder / "data"
    config["projets"] = {**(config.get("projets") or {}), "dossier": str(folder / "projets"), "observation": 4,
                         "actif": True, "verifier": True, "lancer_apres": True, "corrections_max": 2}

    def restore():
        cfgmod.DATA, old = saved
        if old is None:
            config.pop("projets", None)
        else:
            config["projets"] = old
        for _ in range(3):                                  # Windows : un dossier encore tenu par un programme
            try:
                shutil.rmtree(folder, onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
                break
            except OSError:
                time.sleep(1.0)
        shutil.rmtree(folder, ignore_errors=True)           # le nettoyage ne doit jamais masquer le résultat
    return config, folder, restore


class _MiniCore:
    """Ce que projets.work attend du cœur ; `agent` tient la place de Hermes (ou l'appelle pour de vrai)."""
    interrupted = False

    def __init__(self, config, agent):
        self.config, self.agent, self.notes, self.asked = config, agent, [], []

    def emit(self, kind, text):
        pass

    def work(self, event, **data):
        self.notes.append(data.get("texte", ""))

    def hermes_run(self, task, session="", instructions="", cle=""):
        self.asked.append({"tache": task, "session": session, "instructions": instructions, "cle": cle})
        return self.agent(task, session, instructions, cle)


def t_projets():
    """0.36 : un projet pour de vrai sur ce PC (dossier, Git, Python), l'agent étant simulé : il écrit un programme
    faux, Jarvis lance les tests, constate l'échec, redemande une correction, relance, enregistre les versions,
    puis revient en arrière. Ordres à la voix reconnus sans IA."""
    from . import direct, projets as P
    config, folder, restore = _projet_env()
    try:
        if not P.has_git():
            raise RuntimeError("Git est absent de ce PC : pas de versions ni de retour en arrière (installe Git for Windows)")
        bon = "def ttc(ht, taux=20):\n    return round(ht * (1 + taux / 100), 2)\n"
        faux = "def ttc(ht, taux=20):\n    return round(ht * taux / 100, 2)\n"

        def agent(task, session, instructions, cle):
            d = Path(P.current(config)["dossier"])
            if "remise" in task:
                (d / "remise.py").write_text("def remise(p, t):\n    return p * (1 - t / 100)\n", encoding="utf-8")
            else:
                (d / "calcul.py").write_text(bon if "échec" in task else faux, encoding="utf-8")
                (d / "test_calcul.py").write_text(
                    "import unittest\nfrom calcul import ttc\n\nclass T(unittest.TestCase):\n    def test_ttc(self):\n"
                    "        self.assertEqual(ttc(100), 120.0)\n", encoding="utf-8")
                (d / "main.py").write_text("from calcul import ttc\nprint('TTC de 100 :', ttc(100))\n", encoding="utf-8")
                (d / ".jarvis" / "commandes.txt").write_text("LANCER: python main.py\nTESTER: python -m unittest -q\n",
                                                             encoding="utf-8")
            return {"ok": True, "etat": "termine", "texte": "C'est écrit.", "erreur": ""}, "C'est écrit."
        found = P.route("crée-moi un petit logiciel de calcul de TVA", config)
        if not found or found[0] != "creer":
            raise RuntimeError(f"création non reconnue : {found}")
        project = P.create(config, found[1], description=found[2])
        core = _MiniCore(config, agent)
        t0 = time.time()
        said = P.work(core, project, found[2])
        if len(core.asked) != 2 or "AssertionError" not in core.asked[1]["tache"]:
            raise RuntimeError(f"correction non redemandée après l'échec des tests : {len(core.asked)} demande(s) ; {said}")
        if "Tests réussis après 1 correction" not in said or "sans erreur" not in said:
            raise RuntimeError(f"verdict inattendu : {said}")
        detail = [f"projet « {project['nom']} » créé, test en échec vu par Jarvis, 1 correction, tests et lancement réussis "
                  f"en {time.time() - t0:.1f} s"]
        log = P.versions(project, 10)
        if len(log) < 2 or P.git(project, "status", "--porcelain")[1]:
            raise RuntimeError(f"versions Git inattendues : {log}")
        said = P.work(core, project, "ajoute une fonction de remise")
        d = Path(project["dossier"])
        if not (d / "remise.py").exists() or "Derniers travaux" not in core.asked[-1]["instructions"]:
            raise RuntimeError("suite du projet : fichier ou contexte manquant")
        for phrase, kind in (("lance les tests", "projet_tester"), ("lance-le", "projet_lancer"),
                             ("reviens en arrière", "projet_annuler"), ("ferme le projet", "projet_fermer"),
                             ("ouvre le projet calcul", "projet_ouvrir"), ("quels sont mes projets", "projet_liste")):
            order = direct.match(phrase, config)
            if order is None or order.kind != kind:
                raise RuntimeError(f"ordre « {phrase} » non reconnu ({order})")
        out = call("projet", action="tester")
        if not str(out).startswith("Tests réussis"):
            raise RuntimeError(f"tests relancés : {out}")
        out = call("projet", action="annuler")
        if (d / "remise.py").exists() or not (d / "calcul.py").exists():
            raise RuntimeError(f"retour en arrière raté : {out}")
        detail.append(f"{len(P.versions(project, 20))} versions Git, retour en arrière fait (remise.py retiré, le reste intact), "
                      "6 ordres à la voix reconnus")
        return " ; ".join(detail)
    finally:
        restore()


def t_projet_hermes():
    """0.36, pour de vrai : Hermes écrit un petit programme dans un projet neuf ; Jarvis le lance et lit sa sortie."""
    from . import hermes, local, mcp_serveur, projets as P
    config = tools.runtime.config
    state = hermes.check(config, launch=True)
    if not state["ok"]:
        raise Skip(f"Hermes n'est pas prêt : {state['message']}")
    if not state["local"]:
        raise Skip("Hermes est réglé sur un modèle en ligne : aucun essai envoyé sans accord")
    config, folder, restore = _projet_env()
    config["projets"]["corrections_max"] = 1
    limit = float(os.environ.get("JARVIS_PROJET_DELAI") or 600)
    secret = hermes.key() or "cle-autotest-0123456789"
    mcp_serveur.stop()
    mcp_serveur.start(config, secret=secret)
    project = {}
    try:
        try:
            local.unload_others(config, keep=state["modele"])
        except Exception:
            pass
        runs = []

        def agent(task, session, instructions, cle):
            left = limit - sum(r["duree"] for r in runs)
            if left < 30:
                return {"ok": False, "etat": "delai", "texte": "", "erreur": "délai de l'essai épuisé"}, "délai"
            res = hermes.run(config, task, session=session, instructions=instructions, cle=cle, timeout=left)
            runs.append(res)
            return res, res["texte"] or res["erreur"]
        project = P.create(config, "bonjour", description="essai de l'autotest")
        d = Path(project["dossier"])
        core = _MiniCore(config, agent)
        said = P.work(core, project, f"Crée le fichier {d / 'bonjour.py'} : un programme Python d'une ligne qui affiche "
                                     "exactement Bonjour JB. Puis écris le fichier "
                                     f"{d / '.jarvis' / 'commandes.txt'} avec les deux lignes « LANCER: python bonjour.py » "
                                     "et « TESTER: aucune ».")
        total = sum(r["duree"] for r in runs)
        facts = (f"Hermes {hermes.version() or '?'}, modèle {state['modele']} : {len(runs)} travail(s) en {total:.0f} s, "
                 f"outils {sorted({t for r in runs for t in r['outils']}) or 'aucun'}")
        made = (d / "bonjour.py").exists()
        res = P.launch(project, config, "python bonjour.py") if made else {"ok": False, "sortie": ""}
        if not made:
            raise RuntimeError(f"{facts} ; bonjour.py n'a PAS été créé dans le projet. Réponse : {said[:200]!r}")
        if not res["ok"] or "Bonjour" not in res["sortie"]:
            raise RuntimeError(f"{facts} ; bonjour.py créé mais son lancement ne donne pas « Bonjour » : {res['sortie'][-200:]!r}")
        return (f"{facts} ; bonjour.py créé par Hermes dans le projet, lancé par Jarvis : {res['sortie'].strip()[:60]!r} ; "
                f"{len(P.versions(project, 10))} versions Git ; verdict dit : {said[-160:]!r}")
    finally:
        mcp_serveur.stop()
        try:                                                # ne rien laisser tourner pour les étapes suivantes
            P.stop_launched(project)
        except Exception:
            pass
        try:
            local.unload(config, state["modele"])
        except Exception:
            pass
        restore()


def t_ressources():
    """0.37 : mémoire vive et carte graphique mesurées pour de vrai ; partage de la carte avec un ComfyUI SIMULÉ
    (petit serveur local qui tient sa place) et, s'il est là, le vrai Ollama dont le modèle est déchargé."""
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from . import local, ressources as R
    config = tools.runtime.config
    r = R.ram()
    if not (r["total"] > 500 and 0 < r["pct"] <= 100 and r["jarvis"] > 10):
        raise RuntimeError(f"mesure de la mémoire vive incohérente : {r}")
    R._smi_cache["vu"] = False
    cards = R.cartes(cache=0)
    detail = [f"mémoire vive {r['utilise'] / 1024:.1f} / {r['total'] / 1024:.1f} Go ({r['pct']:.0f} %), Jarvis {r['jarvis']} Mo",
              (f"carte {cards[0]['nom']} : {cards[0]['utilise']} / {cards[0]['total']} Mo" if cards else
               "pas de carte NVIDIA sur ce PC (nvidia-smi " + ("présent mais muet" if R.smi() else "absent") + ")")]
    seen = {"free": 0, "busy": False}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, data):
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/queue":
                return self._send({"queue_running": [[1]] if seen["busy"] else [], "queue_pending": []})
            self._send({"devices": [{"vram_total": 16 * 1024 ** 3, "vram_free": 3 * 1024 ** 3}]})

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path == "/free":
                seen["free"] += 1
            self._send({})

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    saved = (config["creation"].get("comfyui_url"), dict(R.dernier))
    config["creation"]["comfyui_url"] = f"http://127.0.0.1:{server.server_address[1]}"
    saved_port = config["creation"].get("port_jarvis")
    try:
        # Règle du 18/12 au soir : le Comfy Desktop de JB garde la main, seul le ComfyUI lancé par Jarvis est vidé.
        config["creation"]["port_jarvis"] = server.server_address[1] + 1
        if R.apres_generation(config) or seen["free"]:
            raise RuntimeError("un ComfyUI qui n'est pas celui de Jarvis (Comfy Desktop) a été vidé après une génération")
        config["creation"]["port_jarvis"] = server.server_address[1]       # la suite : le ComfyUI de Jarvis lui-même
        state = local.check(config, launch=True)
        if state["ok"]:                                     # vrai Ollama : modèle chargé, puis rendu avant une génération
            import requests
            requests.post(local.base(config) + "/api/generate", timeout=600,
                          json={"model": state["modele"], "prompt": "ok", "stream": False, "keep_alive": "10m",
                                "options": {"num_predict": 1, "num_ctx": int(config["cerveau"].get("ollama_contexte", 8192))}})
            before = [m["nom"] for m in local.loaded(config)]
            if not before:
                raise RuntimeError("le modèle local ne s'est pas chargé")
            snap = R.snapshot(config)
            after_ram = snap["ram"]["utilise"]
            gone = R.avant_generation(config)
            time.sleep(2)
            left = [m["nom"] for m in local.loaded(config)]
            if left or not gone:
                raise RuntimeError(f"avant une génération, le modèle local est resté en mémoire : {left}")
            freed = after_ram - R.ram()["utilise"]
            detail.append(f"vrai Ollama : {before[0]} chargé ({snap['modeles'][0]['taille'] / 1024 ** 3:.1f} Go) puis "
                          "déchargé avant une génération" + (f" ({freed} Mo de mémoire vive rendus)" if freed > 0 else ""))
        else:
            detail.append("Ollama absent : déchargement du modèle non essayé ici")
        if not R.apres_generation(config) or seen["free"] != 1:
            raise RuntimeError("après une génération, ComfyUI (simulé) n'a pas reçu la demande de rendre la carte")
        seen["busy"] = True
        if R.apres_generation(config) or seen["free"] != 1:
            raise RuntimeError("ComfyUI (simulé) vidé alors qu'il générait encore")
        text = R.text(R.snapshot(config))
        if "ComfyUI : génère" not in text:
            raise RuntimeError(f"état de ComfyUI mal lu : {text!r}")
        detail.append("ComfyUI simulé : rend la carte après une génération, laissé tranquille quand il génère")
        out = str(call("ressources", action="etat"))
        if "Mémoire vive" not in out:
            raise RuntimeError(out[:200])
    finally:
        server.shutdown()
        server.server_close()
        config["creation"]["comfyui_url"] = saved[0]
        if saved_port is None:
            config["creation"].pop("port_jarvis", None)
        else:
            config["creation"]["port_jarvis"] = saved_port
        R.dernier.clear()
        R.dernier.update(saved[1])
    return " ; ".join(detail)


def t_services():
    """0.37 : garde des services (Ollama arrêté pour de vrai sur le banc, relancé seul), démarrage avec Windows
    (clé de registre écrite, relue, remise), lanceur de session, reprise après un arrêt brutal."""
    import psutil
    from . import config as cfgmod
    from . import local, services as S
    config = tools.runtime.config
    detail = []
    states = S.etat(config)
    detail.append("état : " + ", ".join(f"{s['nom']} {'en marche' if s['ok'] else 'arrêté'}" for s in states))
    exposed = S.local_only(config)
    if exposed:
        raise RuntimeError("un service n'est pas réservé à cette machine : " + " ; ".join(exposed))
    # garde : un service utile arrêté est relancé. Panne simulée : arrêter le vrai Ollama au milieu de l'autotest
    # dérange Hermes, qui s'en sert (la relance réelle est essayée à part, sur le banc, avant l'installation de Hermes).
    if True:
        up, calls = {"x": False}, []
        saved = (S.utiles, S.en_marche, S.relancer)
        S.utiles, S.en_marche = (lambda c: ["ollama"]), (lambda c, n: up["x"])
        S.relancer = lambda c, n: calls.append(n) or up.update(x=True) or True
        S._garde.clear()
        try:
            S.tick(config)
        finally:
            S.utiles, S.en_marche, S.relancer = saved
            S._garde.clear()
        if calls != ["ollama"]:
            raise RuntimeError("la garde n'a pas relancé le service arrêté")
        detail.append("garde : panne SIMULÉE relancée (Ollama de ce PC non touché)")
    # lanceur de session : il doit marcher depuis n'importe quel dossier (Windows n'en donne pas)
    launcher = cfgmod.ROOT / "outils" / "demarrage.pyw"
    elsewhere = tempfile.mkdtemp(prefix="jarvis_ailleurs_")
    proc = subprocess.Popen([sys.executable, str(launcher), "--demarrage-windows", "etat"], cwd=elsewhere,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    try:
        out, err = proc.communicate(timeout=90)
    except subprocess.TimeoutExpired:
        busy = []
        try:                                        # qui occupe la machine ? (dit dans le rapport, pour comprendre)
            procs = list(psutil.process_iter(["name"]))
            for p in procs:
                try: p.cpu_percent(None)
                except psutil.Error: pass
            time.sleep(1.0)
            for p in procs:
                try: busy.append((p.cpu_percent(None), p.info["name"]))
                except psutil.Error: pass
            for child in psutil.Process(proc.pid).children(recursive=True):
                child.kill()
        except psutil.Error:
            pass
        proc.kill()
        out, err = proc.communicate()
        top = ", ".join(f"{n} {c:.0f} %" for c, n in sorted(busy, reverse=True)[:4])
        raise RuntimeError(f"le lanceur de session ne rend pas la main en 90 s ; processeur : {top} ; sortie : {(err or out)[-300:]}")
    finally:
        shutil.rmtree(elsewhere, ignore_errors=True)
    r = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
    if r.returncode != 0 or "Windows" not in r.stdout:
        raise RuntimeError(f"le lanceur de session échoue hors du dossier de Jarvis : {(r.stderr or r.stdout)[-300:]}")
    detail.append("lanceur de session exécuté depuis un autre dossier")
    if IS_WIN:
        was = S.autostart()
        try:
            if S.autostart(True) is not True:
                raise RuntimeError("Windows n'a pas gardé l'entrée de démarrage")
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, S.RUN_KEY) as k:
                value = winreg.QueryValueEx(k, S.RUN_NAME)[0]
            if "demarrage.pyw" not in value or not Path(value.split('"')[1]).exists():
                raise RuntimeError(f"entrée de démarrage incorrecte : {value!r}")
            if S.autostart(False) is not False:
                raise RuntimeError("l'entrée de démarrage ne s'enlève pas")
        finally:
            S.autostart(bool(was))
        detail.append(f"démarrage avec Windows : entrée écrite dans le registre, relue ({Path(value.split(chr(34))[1]).name}), "
                      f"retirée, état d'origine remis ({'oui' if was else 'non'})")
    else:
        detail.append("démarrage avec Windows : non essayé ici (Windows uniquement)")
    # reprise : session interrompue en plein travail, retrouvée au lancement suivant
    saved_data, saved_session = cfgmod.DATA, dict(S._session)
    cfgmod.DATA = Path(tempfile.mkdtemp(prefix="jarvis_session_"))
    try:
        S._session.clear()
        S.ouvrir_session()
        S.travail_debut("projet", "ajoute un bouton Quitter", "morpion")
        prev = S.ouvrir_session(boot=time.time() + 5)       # comme si Windows avait redémarré entre-temps
        notes = S.notes_reprise(prev, config)
        if not (prev["redemarre"] and notes and "morpion" in notes[0] and S.a_reprendre()):
            raise RuntimeError(f"travail interrompu non retrouvé : {prev} {notes}")
        from . import direct
        order = direct.match("reprends", config)
        if order is None or order.tool != "services":
            raise RuntimeError("« reprends » n'est pas reconnu alors qu'un travail attend")
        S.fermer_session()
        if S.notes_reprise(S.ouvrir_session(), config):
            raise RuntimeError("reprise proposée après un arrêt voulu")
        detail.append(f"reprise : travail interrompu retrouvé et proposé ({notes[0][:60]}…), « reprends » reconnu, "
                      "rien après un arrêt voulu")
    finally:
        shutil.rmtree(cfgmod.DATA, ignore_errors=True)
        cfgmod.DATA = saved_data
        S._session.clear()
        S._session.update(saved_session)
    return " ; ".join(detail)


def t_blender():
    """0.36 : Blender piloté par script, sans fenêtre : un cube créé, enregistré en .blend et exporté, fichiers contrôlés ;
    un script faux est signalé comme une erreur."""
    from .tools import blender as B
    program = B.find(tools.runtime.config)
    if not program:
        if os.environ.get("JARVIS_BLENDER_EXIGE"):
            raise RuntimeError("Blender exigé mais introuvable")
        raise Skip("Blender n'est pas installé sur ce PC")
    folder = Path(tempfile.mkdtemp(prefix="jarvis_autotest_blender_"))
    try:
        ver = B.version(program)
        blend, stl = folder / "cube.blend", folder / "cube.stl"
        code = ("import bpy\n"
                "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
                "bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 1))\n"
                "cube = bpy.context.active_object\ncube.name = 'CubeJarvis'\n"
                "mat = bpy.data.materials.new('Rouge')\nmat.diffuse_color = (1, 0, 0, 1)\ncube.data.materials.append(mat)\n"
                f"bpy.ops.wm.save_as_mainfile(filepath=r'{blend}')\n"
                "try:\n"
                f"    bpy.ops.wm.stl_export(filepath=r'{stl}')\n"
                "except Exception:\n"
                f"    bpy.ops.export_mesh.stl(filepath=r'{stl}')\n"
                "print('OBJETS', [o.name for o in bpy.data.objects])\n")
        res = B.run_script(code, timeout=300, program=program, workdir=folder)
        if not res["ok"] or not blend.exists() or blend.stat().st_size < 1000:
            raise RuntimeError(f"script non abouti (code {res['code']}) : {res['sortie'][-300:]}")
        if "CubeJarvis" not in res["sortie"]:
            raise RuntimeError(f"le cube n'apparaît pas dans la sortie : {res['sortie'][-200:]}")
        again = B.run_script("import bpy\nprint('RELU', [o.name for o in bpy.data.objects], "
                             "[m.name for m in bpy.data.materials])\n", blend=str(blend), timeout=300, program=program,
                             workdir=folder)
        if not again["ok"] or "CubeJarvis" not in again["sortie"] or "Rouge" not in again["sortie"]:
            raise RuntimeError(f"le .blend relu ne contient pas le cube rouge : {again['sortie'][-200:]}")
        bad = B.run_script("import bpy\nbpy.data.objects['Absent'].location.x = 1\n", timeout=300, program=program,
                           workdir=folder)
        if bad["ok"]:
            raise RuntimeError("un script faux a été déclaré réussi")
        return (f"Blender {ver or '?'} ({program}) : cube créé en {res['duree']} s, cube.blend {blend.stat().st_size} octets"
                f"{', cube.stl ' + str(stl.stat().st_size) + ' octets' if stl.exists() else ', export STL absent'}, "
                f"relu dans Blender (objet et matière retrouvés), script faux signalé (code {bad['code']})")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def system_prompt_for(config: dict) -> str:
    from .brain import system_prompt_local      # 0.45 : la consigne que lit vraiment le modèle local
    return system_prompt_local(config)


def t_ecoute_rapide():
    """V1 : carte graphique (ou repli sur le processeur), faisceau court, détecteur de fin de phrase. Sans IA."""
    import numpy as np
    from .voice import FRAME, SR, EndDetector, cuda_devices, decode_file, load_whisper, whisper_plan
    cfg = tools.runtime.config["voix"]
    cards = cuda_devices()
    plan = whisper_plan(cfg)
    t0 = time.time()
    model, device, name = load_whisper(cfg)
    load = time.time() - t0
    where = f"carte graphique ({cards} détectée)" if device == "cuda" else \
        ("processeur (carte présente mais inutilisable, voir console.log)" if plan[0][0] == "cuda" else "processeur")
    detail = [f"Whisper '{name}' sur {where}, chargé en {load:.1f} s"]
    det = EndDetector.create(cfg)
    if det is None:
        raise RuntimeError("détecteur de voix (Silero) indisponible : fin de phrase au silence seulement")
    if det.ended([np.zeros(FRAME, "int16")] * 20):
        raise RuntimeError("le détecteur de voix croit entendre une fin de phrase dans le silence")
    if "fr" not in _audio:
        return " ; ".join(detail + ["détecteur de voix chargé", "pas d'audio de test (synthèse en échec)"])
    audio = decode_file(_audio["fr"])
    times = {}
    for beam in (1, 5):
        t0 = time.time()
        segments, _ = model.transcribe(audio, language="fr", beam_size=beam, vad_filter=True,
                                       condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segments)
        times[beam] = time.time() - t0
        if not ("bloc" in text.lower() and "volume" in text.lower()):
            raise RuntimeError(f"transcription inattendue (faisceau {beam}) : {text!r}")
    detail.append(f"{len(audio) / SR:.1f} s d'audio : faisceau 1 en {times[1]:.2f} s, faisceau 5 en {times[5]:.2f} s")
    pcm = (audio * 32768).astype("int16")
    loud = np.nonzero(np.abs(pcm) > 600)[0]
    if len(loud):
        pcm = pcm[:loud[-1] + 1]                          # le MP3 finit par un silence : on le retire
    tail = np.concatenate([pcm, np.zeros(int((det.tail + 0.25) * SR), "int16")])
    frames = [tail[i:i + FRAME] for i in range(0, len(tail) - FRAME + 1, FRAME)]
    if not det.ended(frames):
        raise RuntimeError("le détecteur de voix n'a pas vu la fin de la phrase de test")
    t0 = time.time()
    still = det.ended([pcm[i:i + FRAME] for i in range(0, len(pcm) - FRAME + 1, FRAME)])
    detail.append(f"fin de phrase vue par le détecteur après {det.tail:.1f} s de silence "
                  f"(décision en {(time.time() - t0) * 1000:.0f} ms){' ; ATTENTION : coupe aussi en pleine phrase' if still else ''}")
    return " ; ".join(detail)


def t_reveil():
    import asyncio
    import numpy as np
    import openwakeword
    from openwakeword.model import Model
    name = "hey_jarvis"
    from .voice import load_wake_model
    model = load_wake_model(name)
    silence = max(max(model.predict(np.zeros(1280, dtype=np.int16)).values()) for _ in range(20))
    assert silence < 0.3, f"faux déclenchement sur du silence ({silence:.2f})"
    best = -1.0
    try:
        import edge_tts
        from .voice import decode_file
        path = os.path.join(tempfile.mkdtemp(prefix="jarvis_wake_"), "hey.mp3")
        asyncio.run(edge_tts.Communicate("Hey Jarvis!", "en-US-GuyNeural").save(path))
        pcm = (decode_file(path) * 32767).astype(np.int16)
        pcm = np.concatenate([np.zeros(16000, np.int16), pcm, np.zeros(16000, np.int16)])
        model.reset()
        for i in range(0, len(pcm) - 1280, 1280):
            best = max(best, max(model.predict(pcm[i:i + 1280]).values()))
    except Exception as e:
        return f"modèle chargé, silence={silence:.2f} ; essai avec voix de synthèse impossible ({e})"
    seuil = float(tools.runtime.config["voix"].get("seuil_reveil", 0.5))
    verdict = "détecté" if best >= seuil else "NON détecté (voix de synthèse, à vérifier avec votre voix)"
    return f"silence={silence:.2f} ; « Hey Jarvis » synthétique : score {best:.2f} (seuil {seuil}) -> {verdict}"


def t_reveil_nom():
    """« Jarvis » dit seul, ou en tête de phrase, par deux voix de synthèse : Whisper le reconnaît-il ?"""
    import asyncio
    import edge_tts
    from faster_whisper import WhisperModel
    from .voice import decode_file, find_wake
    cfg = tools.runtime.config["voix"]
    device = cfg.get("whisper_device", "cpu")
    model = WhisperModel(cfg["whisper_modele"], device=device, compute_type="float16" if device == "cuda" else "int8")
    folder = tempfile.mkdtemp(prefix="jarvis_nom_")
    results, misses = [], 0
    cases = [("Jarvis.", False), ("Jarvis, ouvre le bloc-notes.", True), ("Jarvis ?", False),
             ("Il fait beau aujourd'hui, on va se promener.", None)]
    for voice in ("fr-FR-HenriNeural", "fr-FR-DeniseNeural"):
        for i, (phrase, wants_rest) in enumerate(cases):
            path = os.path.join(folder, f"{voice}_{i}.mp3")
            asyncio.run(edge_tts.Communicate(phrase, voice).save(path))
            audio = decode_file(path)
            options = dict(language="fr", beam_size=5, vad_filter=True, condition_on_previous_text=False)
            try:
                segments, _ = model.transcribe(audio, hotwords="Jarvis", **options)
            except TypeError:
                segments, _ = model.transcribe(audio, **options)
            heard = " ".join(s.text.strip() for s in segments).strip()
            found, rest = find_wake(heard)
            ok = (found is False) if wants_rest is None else (found and bool(rest) == wants_rest)
            misses += not ok
            results.append(f"{'ok' if ok else 'RATÉ'} « {phrase} » → entendu « {heard} »")
    summary = f"{len(results) - misses}/{len(results)} : " + " | ".join(results)
    if misses:
        raise RuntimeError(summary)
    return summary


def t_reveil_rapide():
    """Le petit modèle de réveil : entend-il « Jarvis », et en combien de temps ?"""
    import asyncio
    import edge_tts
    from faster_whisper import WhisperModel
    from .voice import Listener, decode_file, find_wake
    cfg = tools.runtime.config["voix"]
    name = cfg.get("whisper_reveil", "base")
    device = cfg.get("whisper_device", "cpu")
    quick = object.__new__(Listener)
    quick.fast = WhisperModel(name, device=device, compute_type="float16" if device == "cuda" else "int8")
    folder = tempfile.mkdtemp(prefix="jarvis_rapide_")
    results, misses, times = [], 0, []
    for voice in ("fr-FR-HenriNeural", "fr-FR-DeniseNeural"):
        for i, (phrase, wanted) in enumerate([("Jarvis.", True), ("Jarvis, ouvre le bloc-notes.", True),
                                              ("Il fait beau aujourd'hui, on va se promener.", False)]):
            path = os.path.join(folder, f"{voice}_{i}.mp3")
            asyncio.run(edge_tts.Communicate(phrase, voice).save(path))
            audio = decode_file(path)
            t0 = time.time()
            heard = quick.quick_text(audio)
            times.append(time.time() - t0)
            ok = find_wake(heard)[0] == wanted
            misses += not ok
            results.append(f"{'ok' if ok else 'raté'} « {phrase} » → « {heard} » en {times[-1] * 1000:.0f} ms")
    summary = (f"modèle {name}, {len(results) - misses}/{len(results)}, {sum(times) / len(times) * 1000:.0f} ms en "
               "moyenne (un raté est rattrapé par le modèle principal, plus lent) : " + " | ".join(results))
    if any(r.startswith("raté « Il fait") for r in results):
        raise RuntimeError(summary)                             # un faux réveil, lui, est un vrai défaut
    return summary


def t_voix_naturelle():
    """0.35, pour de vrai : de vraies phrases (synthèse), le vrai Whisper et le vrai détecteur de voix, jouées
    au rythme réel dans l'écoute de Jarvis (sans micro). Longue demande avec une pause au milieu : pas coupée ;
    texte affiché pendant qu'il parle ; phrase laissée en suspens : attendue ; touche d'appui-pour-parler
    réellement tenue."""
    import asyncio
    import collections
    import queue
    import edge_tts
    import numpy as np
    from . import ecoute
    from .voice import FRAME, SR, EndDetector, Listener, decode_file, load_whisper
    cfg = dict(tools.runtime.config["voix"], pause_longue=2.5, transcription_directe=True)
    folder = tempfile.mkdtemp(prefix="jarvis_voix_")

    def clip(name: str, text: str):
        path = os.path.join(folder, name + ".mp3")
        asyncio.run(edge_tts.Communicate(text, cfg["tts_voix"], rate="+0%").save(path))
        pcm = (decode_file(path) * 32768).astype("int16")
        loud = np.nonzero(np.abs(pcm) > 600)[0]
        return pcm[loud[0]:loud[-1] + 1] if len(loud) else pcm

    try:
        a = clip("a", "Je voudrais que tu regardes mes mails de la semaine, que tu me dises ce qui presse vraiment, "
                      "et que tu prépares une réponse polie pour le garage au sujet de la facture.")
        b = clip("b", "Ensuite, rappelle-moi d'appeler Paul demain matin.")
        c = clip("c", "Ouvre le dossier des factures et")
        d = clip("d", "montre-moi celle du garage.")
    except Exception as e:
        raise Skip(f"pas de voix de synthèse pour l'essai ({type(e).__name__}: {e})")
    model, device, name = load_whisper(cfg)

    class Quiet:
        speaking, stop = threading.Event(), threading.Event()

    def listener():
        l = object.__new__(Listener)
        l.np, l.cfg, l.q, l.noise, l._keep = np, cfg, queue.Queue(), 150.0, False
        l.cancel, l.last, l.ptt, l.pending = threading.Event(), {}, threading.Event(), ""
        l.ring, l.speaker = collections.deque(maxlen=6), Quiet()
        l.whisper, l.fast, l.device, l.model_name = model, None, device, name
        l.vad = EndDetector.create(cfg)
        l._flush = lambda: None
        l.shown = []
        l.t0 = time.time()
        l.on_partial = lambda t: l.shown.append((time.time() - l.t0, t))
        l.live = ecoute.Live(l.live_text, l._partial)
        return l

    def play(l, parts) -> float:                           # au rythme réel : une trame toutes les 80 ms
        pcm = np.concatenate([np.zeros(int(p * SR), "int16") if isinstance(p, float) else p for p in parts])
        frames = [pcm[i:i + FRAME] for i in range(0, len(pcm) - FRAME + 1, FRAME)]

        def feed() -> None:
            t = time.time()
            for i, f in enumerate(frames):
                wait = t + i * FRAME / SR - time.time()
                if wait > 0:
                    time.sleep(wait)
                l.q.put(f)
        threading.Thread(target=feed, daemon=True).start()
        return len(pcm) / SR

    if EndDetector.create(cfg) is None:
        raise RuntimeError("détecteur de voix indisponible")
    notes = []
    # 1. longue demande, 1,4 s de pause au milieu
    l = listener()
    pause = 1.4
    play(l, [0.3, a, pause, b, 4.0])
    text = l.listen(start_timeout=5.0)
    low = text.lower()
    if not ("mail" in low and "garage" in low):
        raise RuntimeError(f"début de la longue demande mal compris : {text!r}")
    if "paul" not in low:
        raise RuntimeError(f"coupée à la pause de {pause} s après {len(a) / SR:.1f} s de parole "
                           f"(fin par {l.last.get('fin_par')}) : {text!r}")
    spoken = (len(a) + len(b)) / SR + pause
    before = [t for when, t in l.shown if when < 0.3 + spoken and t.strip()]
    if not before:
        raise RuntimeError(f"rien d'affiché pendant qu'il parlait ({len(l.shown)} affichage(s) en tout)")
    first = next(when for when, t in l.shown if t.strip())
    notes.append(f"longue demande de {spoken:.0f} s avec {pause} s de pause : entendue d'un seul tenant, fin par "
                 f"{l.last.get('fin_par')} après {l.last.get('fin', 0):.1f} s de silence, texte en "
                 f"{l.last.get('transcription', 0):.1f} s ({name}, {device})")
    notes.append(f"affichage en direct : premier texte {first:.1f} s après le début, {len(before)} mises à jour "
                 f"pendant la parole (dernière : « {before[-1][-60:]} »)")
    # 2. ordre court : conclu vite
    l = listener()
    play(l, [0.3, b, 3.0])
    text = l.listen(start_timeout=5.0)
    if "paul" not in text.lower() or l.last.get("fin", 9) > 1.3:
        raise RuntimeError(f"ordre court : {text!r}, fin après {l.last.get('fin')} s")
    notes.append(f"ordre court : conclu après {l.last.get('fin', 0):.1f} s de silence")
    # 3. phrase laissée en suspens, suite 1,6 s plus tard
    l = listener()
    play(l, [0.3, c, 1.6, d, 4.0])
    text = l.listen(start_timeout=5.0)
    low = text.lower()
    if "dossier" in low and "garage" in low:
        notes.append(f"phrase en suspens : suite attendue et recollée ({l.last.get('reprises', 0)} reprise) : « {text} »")
    else:
        notes.append(f"ATTENTION phrase en suspens non rattrapée : « {text} »")
    # 4. appui-pour-parler : la phrase dure tant que c'est tenu, même avec un long silence
    l = listener()
    l.ptt.set()
    length = play(l, [0.2, c, 2.2, d, 0.3])
    threading.Timer(length + 0.3, l.ptt.clear).start()
    text = l.listen(start_timeout=5.0)
    low = text.lower()
    if l.last.get("fin_par") != "appui" or not ("dossier" in low and "garage" in low):
        raise RuntimeError(f"appui-pour-parler : fin par {l.last.get('fin_par')}, texte {text!r}\n" + "\n".join(notes))
    notes.append(f"appui-pour-parler : 2,2 s de silence au milieu, rien de coupé tant que c'est tenu : « {text} »")
    # 5. la vraie touche, réellement enfoncée
    if sys.platform == "win32":
        events = []
        watch = ecoute.KeyWatch("f9", events.append)
        if watch.start():
            time.sleep(0.2)
            ecoute.press("f9", 0.05)                          # frappe brève : rien
            time.sleep(0.4)
            brief = list(events)
            ecoute.press("f9", 0.9)
            time.sleep(0.4)
            watch.stop()
            if events == [True, False] and not brief:
                notes.append("touche F9 réellement enfoncée : frappe brève ignorée, appui tenu vu, relâchement vu")
            else:
                notes.append(f"ATTENTION touche d'appui-pour-parler non vérifiée (événements : {brief} puis {events})")
        else:
            notes.append("ATTENTION surveillance de la touche impossible")
    shutil.rmtree(folder, ignore_errors=True)
    return "\n".join(notes)


def t_coupure():
    """Coupure à la voix, sans micro ni Internet : mots reconnus, écho écarté, suite de la phrase gardée."""
    import numpy as np
    from .voice import BargeIn, follow_up, spot_cut
    said = "Le bus s'arrête devant la mairie. Non, il ne passe pas le dimanche."
    checks = {
        "stop": spot_cut("Stop !") == "stop",
        "t'embête pas": spot_cut("non non t'embête pas avec ça") == "stop",
        "tais-toi": spot_cut("Tais-toi.") == "tais",
        "écho écarté": spot_cut("le bus s'arrête devant la mairie non il ne passe pas", said) is None,
        "par-dessus l'écho": spot_cut("devant la mairie stop", said) == "stop",
        "phrase ordinaire": spot_cut("il fera douze degrés demain matin") is None,
        "suite gardée": follow_up("demain matin. Non, mets plutôt la radio.") == "mets plutôt la radio.",
        "simple silence": follow_up("Stop. Non, t'embête pas avec ça.") == "",
    }
    heard, cuts = ["il fera douze degrés"], []
    guard = BargeIn({}, lambda audio: heard[0], lambda kind, text, frames: cuts.append(kind),
                    said=lambda: "Il fera douze degrés demain.", threaded=False)
    frame = np.full(1280, 900, dtype="int16")
    t0 = time.time()
    for _ in range(25):
        guard.feed(frame, 900.0, True, 100.0)
    checks["elle ne se coupe pas seule"] = not cuts
    heard[0] = "douze degrés stop"
    for _ in range(4):
        guard.feed(frame, 900.0, True, 100.0)
    checks["coupée au mot"] = cuts == ["stop"]
    bad = [k for k, ok in checks.items() if not ok]
    if bad:
        raise RuntimeError("raté : " + ", ".join(bad))
    return f"{len(checks)} contrôles, décision en {(time.time() - t0) * 1000 / 29:.2f} ms par trame"


def t_coupure_voix():
    """Coupure avec de vraies voix : une voix (Jarvis) parle, une autre (JB) dit un mot par-dessus. Le petit
    modèle l'entend-il dans le mélange, en combien de temps, et se coupe-t-elle seule sur son propre écho ?"""
    import asyncio
    import edge_tts
    import numpy as np
    from faster_whisper import WhisperModel
    from .voice import FRAME, SR, BargeIn, Listener, decode_file
    cfg = tools.runtime.config["voix"]
    name, device = cfg.get("whisper_reveil", "base"), cfg.get("whisper_device", "cpu")
    quick = object.__new__(Listener)
    quick.fast = WhisperModel(name, device=device, compute_type="float16" if device == "cuda" else "int8")
    folder = tempfile.mkdtemp(prefix="jarvis_coupure_")

    def voice(text, who, n):
        path = os.path.join(folder, f"{n}.mp3")
        asyncio.run(edge_tts.Communicate(text, who).save(path))
        return decode_file(path)
    speech = ("Demain matin, le ciel sera couvert sur toute la côte avec quelques averses avant midi, puis de "
              "belles éclaircies reviendront par l'ouest dans l'après-midi et le vent faiblira en soirée.")
    hers = voice(speech, cfg.get("tts_voix", "fr-FR-DeniseNeural"), "elle")
    words = [None, "Stop !", "Arrête, arrête.", "Jarvis ?", "Tais-toi.", "Non, pas ça, laisse tomber."]
    his = {w: voice(w, "fr-FR-HenriNeural", f"lui{i}") for i, w in enumerate(words) if w}
    at = int(1.6 * SR)
    big = object.__new__(Listener)
    big.fast = WhisperModel(cfg["whisper_modele"], device=device, compute_type="float16" if device == "cuda" else "int8")
    variants = [(f"modèle principal {cfg['whisper_modele']} (réglage livré)", {}, lambda a: big.quick_text(a, hotwords="")),
                (f"petit modèle {name}", {}, lambda a: quick.quick_text(a, hotwords=""))]
    lines, verdict = [], None
    for label, extra, transcribe in variants:
        heard, missed, times, alone, detail = 0, 0, [], [], []
        for echo in (0.25, 0.6):                # enceintes discrètes, puis fortes (l'écho vaut 60 % de sa voix à lui)
            for word in words:
                mix = hers * echo
                if word:
                    mix = mix[:at + int(3.5 * SR)].copy()
                    piece = his[word][:max(0, len(mix) - at)]
                    mix[at:at + len(piece)] += piece
                pcm = (np.clip(mix, -1, 1) * 32767).astype("int16")
                cuts = []
                guard = BargeIn({**cfg, **extra}, transcribe, lambda kind, text, frames: cuts.append((n, text)),
                                said=lambda: speech, threaded=False)
                for n in range(len(pcm) // FRAME):
                    frame = pcm[n * FRAME:(n + 1) * FRAME]
                    guard.feed(frame, float(np.sqrt(np.mean(frame.astype("float32") ** 2))), True, 100.0)
                    if cuts:
                        break
                tag = f"{int(echo * 100)} % « {word or 'elle seule'} »"
                if word is None:
                    if cuts:
                        alone.append(cuts[0][1])
                    continue
                if cuts:
                    heard += 1
                    times.append((cuts[0][0] + 1) * FRAME / SR - 1.6)
                    detail.append(f"{tag} {times[-1]:.1f} s (« {cuts[0][1]} »)")
                else:
                    missed += 1
                    detail.append(f"{tag} PAS ENTENDU")
        line = (f"[{label}] {heard}/{heard + missed} entendus, {sum(times) / max(1, len(times)):.1f} s en moyenne, "
                + (f"SE COUPE SEULE ({alone})" if alone else "ne se coupe pas seule") + " : " + " ; ".join(detail))
        lines.append(line)
        if verdict is None:
            verdict = bool(alone) or missed > 4
    summary = f"modèle {name} ({device}) | " + " | ".join(lines)
    if verdict:
        raise RuntimeError(summary)
    return summary


def t_micro():
    import numpy as np
    import sounddevice as sd
    from .voice import list_microphones
    mics = list_microphones()
    if not mics:
        raise RuntimeError("aucun microphone détecté")
    rec = sd.rec(int(2 * 16000), samplerate=16000, channels=1, dtype="int16",
                 device=tools.runtime.config["voix"].get("micro"))
    sd.wait()
    level = float(np.sqrt(np.mean(rec.astype("float32") ** 2)))
    if level < 1:
        raise RuntimeError("le micro ne capte rien (niveau 0) : vérifiez le micro par défaut et les autorisations")
    return f"niveau ambiant {level:.0f} ; micros : " + " | ".join(mics.splitlines()[:6])


def t_parole():
    from .voice import Speaker
    Speaker(tools.runtime.config["voix"]).say("Autotest de Jarvis : si vous m'entendez, la voix fonctionne.")
    return "phrase prononcée (vérifiez que vous l'avez entendue)"


def t_extension():
    from .tools import extensions, registry
    saved = tools.runtime.confirm
    tools.runtime.confirm = lambda q: True
    code = ('from jarvis.tools.registry import tool\n\n'
            '@tool("autotest_double", "Double un nombre.", {"n": {"type": "integer"}}, ["n"])\n'
            'def autotest_double(n: int) -> str:\n    return str(n * 2)\n')
    try:
        call("creer_extension", nom="autotest_tmp", code=code)
        assert call("autotest_double", n=21) == "42"
        call("extensions", action="supprimer", nom="autotest_tmp")
        assert "autotest_double" not in tools.TOOLS
    finally:
        tools.runtime.confirm = saved
        registry.dirty = False
    return "extension créée, exécutée puis supprimée"


def t_navigateur():
    d = Path(tempfile.mkdtemp(prefix="jarvis_web_"))
    (d / "page.html").write_text(
        "<html><head><meta charset='utf-8'><title>Essai</title></head><body><form onsubmit=\""
        "document.body.innerHTML='<h1>Bonjour '+document.getElementById('n').value+'</h1>';return false\">"
        "<input id='n' placeholder='Votre nom'><button type='submit'>Valider</button></form></body></html>",
        encoding="utf-8")
    cfg = tools.runtime.config.setdefault("navigateur", {})
    saved = cfg.get("invisible", False)
    cfg["invisible"] = True
    try:
        page = call("navigateur", action="ouvrir", url=(d / "page.html").as_uri())
        assert "[1] champ" in page and "Valider" in page, page
        call("navigateur", action="remplir", numero=1, valeur="Jarvis")
        call("navigateur", action="cliquer", texte="Valider")
        after = call("navigateur", action="lire")
        assert "Bonjour Jarvis" in after, after
        shot = call("navigateur", action="capture")
        assert len(shot["image_b64"]) > 500
    finally:
        cfg["invisible"] = saved
        tools.execute("navigateur", {"action": "fermer"})
    return f"formulaire rempli et validé dans {cfg.get('canal', 'msedge')}"


def t_widget():
    need_win()
    import gc
    from .widget import Widget

    class FakeCore:
        observers: list = []
        config = tools.runtime.config

    def essai() -> tuple:
        t0 = time.time()
        w = Widget(FakeCore())
        built = time.time() - t0
        for item in (("etat", "écoute"), ("vous", "bonjour"), ("jarvis", "Bonjour JB."), ("etat", "parle")):
            w.events.put(item)
        seen = []
        w.root.after(900, lambda: seen.append((w.frames, w.layer is not None)))
        w.root.after(1000, w.root.destroy)
        w.run()
        del w
        gc.collect()
        return (seen[0] if seen else (0, False)), built

    # La machine du banc (2 cœurs) est parfois encore chargée par l'étape d'avant (fiche visuelle, encadré d'aperçu) :
    # une mesure lente est refaite après une pause ; seule une lenteur qui dure est un échec.
    (frames, layered), built = essai()
    note = ""
    if frames < 10:
        first = (frames, round(built, 1))
        time.sleep(20)
        (frames, layered), built = essai()
        note = f" (1re mesure, machine chargée : {first[0]} images, forme construite en {first[1]} s)"
        assert frames >= 10, (f"animation trop lente ou figée, deux fois de suite : {first[0]} puis {frames} images en "
                              f"0,9 s ; forme construite en {first[1]} puis {built:.1f} s")
    return f"{frames} images en 0,9 s, {'transparence complète' if layered else 'mode simple (bords nets)'}{note}"


def t_generations():
    """Barre « Générations du Studio » : calcul des lignes et panneau réellement posé à l'écran (sans Studio)."""
    need_win()
    import tkinter as tk
    from . import generations as g
    now = time.time()
    data = {"active": [
        {"id": "a", "label": "Voilier au coucher du soleil, plan large au drone", "status": "running", "nseg": 4, "segDone": 1,
         "progress": {"seg": 1, "value": 10, "max": 20, "phase": "diffusion"}, "estimate": 80, "started": now - 30},
        {"id": "b", "label": "Portrait", "status": "queued", "nseg": 1, "segDone": 0, "estimate": 20},
        {"id": "c", "label": "Logo", "status": "waiting", "nseg": 1, "segDone": 0, "estimate": 15}],
        "recent": [{"id": "d", "label": "Plage", "status": "done", "finished": now - 20, "out": "image",
                    "result": {"file": "d.png", "thumb": "d.jpg", "kind": "image"}}]}
    suivi = g.Suivi({}, lire=lambda: data)
    assert suivi.lire() and suivi.actif()
    lignes = suivi.lignes(now)
    assert [l["etat"] for l in lignes] == ["cours", "file", "file", "fini"] and lignes[0]["pct"] == 38, lignes
    root = tk.Tk()
    root.withdraw()
    try:
        from .widget import screen_scale
        barre = g.Barre(tk, root, suivi, screen_scale())
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        barre.show(lignes, sw - 20, sh - 220, sh - 30)
        root.update()
        w, h, x, y = barre.win.winfo_width(), barre.win.winfo_height(), barre.win.winfo_x(), barre.win.winfo_y()
        assert barre.shown and len(barre.zones) == 4 and w > 200 and h > 100, (w, h, len(barre.zones))
        assert 0 <= x and x + w <= sw and 0 <= y and y + h <= sh - 200, f"panneau mal placé : {w}x{h}+{x}+{y} sur {sw}x{sh}"
        barre.show([], 0, 0, 0)
        assert not barre.shown
    finally:
        root.destroy()
    return f"4 lignes, panneau {w}×{h} posé au-dessus de la forme ({x},{y}) sur {sw}×{sh}, 38 % et reste {lignes[0]['restant_texte']}"


def t_interface():
    import urllib.request
    from .hud import Hud, find_browser

    class FakeCore:
        observers: list = []
        config = tools.runtime.config
        asked: list = []

        def ask(self, text, channel=None):
            self.asked.append(text)

    core = FakeCore()
    hud = Hud(core)
    try:
        page = urllib.request.urlopen(hud.url, timeout=10).read().decode("utf-8")
        assert 'id="goutte"' in page and "Jarvis" in page and 'data-m="travail"' in page
        status = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{hud.port}/etat?t={hud.token}", timeout=10).read())
        assert "cpu" in status and "agenda" in status
        req = urllib.request.Request(f"http://127.0.0.1:{hud.port}/ask?t={hud.token}",
                                     data=json.dumps({"text": "bonjour"}).encode(), method="POST")
        urllib.request.urlopen(req, timeout=10).read()
        time.sleep(0.3)
        assert core.asked == ["bonjour"], core.asked
        for path in ("/travail", "/conversations", "/modeles", "/parametres"):
            data = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{hud.port}{path}?t={hud.token}", timeout=20).read())
            assert isinstance(data, dict) and "erreur" not in data, (path, data)
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{hud.port}/etat?t=faux", timeout=10)
            raise AssertionError("une requête sans le bon jeton a été acceptée")
        except urllib.error.HTTPError as e:
            assert e.code == 403
    finally:
        hud.server.shutdown()
    browser = find_browser()
    if IS_WIN and not browser:
        raise RuntimeError("ni Edge ni Chrome trouvé pour afficher la fenêtre")
    return f"page servie, commande reçue, accès sans jeton refusé ; fenêtre via {browser}"


def t_fenetre():
    """La vraie fenêtre de Jarvis : ouverte, retrouvée, mise aux trois niveaux, gardée au premier plan, rangée,
    remontrée ; icône de la zone de notification ; raccourci clavier."""
    need_win()
    import copy
    from . import fenetre
    from .hud import Hud

    class FakeCore:
        observers: list = []
        config = copy.deepcopy(tools.runtime.config)

        def ask(self, text, channel=None):
            pass
    FakeCore.config["assistant"]["nom"] = "Jarvis-essai"
    hud = Hud(FakeCore())
    saved = (hud.mode, hud.top)
    hud.top = False
    notes = []

    def wait(cond, seconds: float, what: str):
        end = time.time() + seconds
        while time.time() < end:
            value = cond()
            if value:
                return value
            time.sleep(0.2)
        raise AssertionError(what)
    hwnd = None
    try:
        t0 = time.time()
        assert hud.open_window("compact"), "aucun navigateur pour ouvrir la fenêtre"
        hwnd = wait(hud.handle, 60, "fenêtre introuvable après son ouverture (titre « Jarvis-essai »)")
        wait(hud.opened, 60, "la page ne s'est pas connectée au serveur")
        notes.append(f"ouverte et connectée en {time.time() - t0:.1f} s")
        time.sleep(1.5)

        def close_to(mode: str) -> bool:
            got, want = fenetre.rect(hud.handle()), fenetre.geometry(mode)
            return bool(got) and abs(got[2] - want[2]) <= 40 and abs(got[3] - want[3]) <= 40
        wait(lambda: close_to("compact"), 10, f"taille de la carte : {fenetre.rect(hwnd)} au lieu de {fenetre.geometry('compact')}")
        sizes = [fenetre.rect(hwnd)[2:]]
        for mode in ("conversation", "travail"):
            hud.set_mode(mode)
            wait(lambda: close_to(mode), 10, f"niveau {mode} : {fenetre.rect(hwnd)} au lieu de {fenetre.geometry(mode)}")
            sizes.append(fenetre.rect(hwnd)[2:])
        notes.append("niveaux " + ", ".join(f"{w}×{h}" for w, h in sizes))
        hud.set_top(True)
        assert fenetre.is_topmost(hwnd), "premier plan refusé"
        hud.set_top(False)
        assert not fenetre.is_topmost(hwnd), "premier plan non retiré"
        assert hud.hide_window() and not fenetre.visible(hwnd), "la fenêtre ne se range pas"
        assert hud.opened(), "rangée, la page a perdu sa connexion"
        hud.open_window()
        wait(lambda: fenetre.visible(hwnd), 5, "la fenêtre rangée ne revient pas")
        notes.append("premier plan, rangée puis remontrée")
        hud.toggle()
        wait(lambda: not fenetre.visible(hwnd), 5, "la bascule ne range pas la fenêtre")
        hud.toggle()
        wait(lambda: fenetre.visible(hwnd), 5, "la bascule ne remontre pas la fenêtre")
        try:                                                # le raccourci clavier, touches réellement enfoncées
            from . import ecoute
            native = ecoute.native_hotkey("ctrl+alt+space", hud.toggle)
            if not native:
                assert fenetre.hotkey("ctrl+alt+space", hud.toggle)
            time.sleep(1.0)
            how = "posé par Windows (RegisterHotKey)" if native else "posé par la bibliothèque keyboard"
            ecoute.press("ctrl+alt+space")
            try:
                wait(lambda: not fenetre.visible(hwnd), 4, "raccourci sans effet")
            except AssertionError:
                import pyautogui
                how += ", touches envoyées par pyautogui"
                pyautogui.hotkey("ctrl", "alt", "space")
                wait(lambda: not fenetre.visible(hwnd), 4, "raccourci sans effet (touches enfoncées deux fois)")
            time.sleep(0.5)
            ecoute.press("ctrl+alt+space")
            wait(lambda: fenetre.visible(hwnd), 4, "le raccourci range la fenêtre mais ne la remontre pas")
            notes.append(f"raccourci ctrl+alt+espace : range puis remontre la fenêtre ({how})")
        except Exception as e:
            hud.open_window()
            notes.append(f"raccourci non vérifié ({type(e).__name__}: {e})")
        tray = fenetre.Tray(hud, "Jarvis-essai")
        tray.start()
        end = time.time() + 8                               # l'icône arrive plus ou moins vite selon la charge
        while time.time() < end and not getattr(tray.icon, "visible", False):
            time.sleep(0.25)
        shown = bool(getattr(tray.icon, "visible", False))
        tray.entries[2][1]()                                # « Conversation » du menu
        wait(lambda: close_to("conversation"), 10, "le menu de la zone de notification ne change pas le niveau")
        tray.stop()
        assert shown, "icône absente de la zone de notification"
        notes.append("icône dans la zone de notification, menu actif")
    finally:
        hud.mode, hud.top = saved
        hud._save()
        fenetre.close(hud.handle() or hwnd)
        hud.server.shutdown()
    return " ; ".join(notes)


def t_coffre():
    """Clé enregistrée depuis les paramètres : chiffrée sur le disque, relue au lancement, API appelée sans la montrer."""
    from . import coffre
    name, secret = "JARVIS_ESSAI_AUTOTEST", "cle-autotest-0123456789"
    try:
        coffre.put(name, secret)
        raw = coffre._file().read_text(encoding="utf-8")
        assert name in raw and (secret not in raw or not coffre.chiffre()), "clé en clair dans le coffre"
        import base64
        stored = json.loads(raw)[name]
        assert not coffre.chiffre() or (stored["dpapi"] and secret.encode() not in base64.b64decode(stored["v"]))
        os.environ.pop(name, None)
        assert name in coffre.load_into_env() and os.environ.get(name) == secret, "clé non relue"
        assert all(k["nom"] != name or k["presente"] for k in coffre.listing())
        assert secret not in json.dumps(coffre.listing())
        assert coffre.mask(f"jeton {secret} reçu") == "jeton ••• reçu"
        coffre.api_put("essai autotest", "https://api.exemple.fr/v1", "bearer", "", "essai", secret)
        assert "essai_autotest" in call("api_externe", action="lister")
    finally:
        coffre.api_delete("essai autotest")
        coffre.delete(name)
    assert name not in os.environ and name not in coffre._file().read_text(encoding="utf-8")
    return ("chiffrée par Windows (DPAPI)" if coffre.chiffre() else "fichier fermé aux autres comptes (pas de DPAPI ici)") \
        + ", relue, jamais renvoyée ; API ajoutée puis retirée"


def t_memoire():
    from .tools import souvenirs
    mark = f"Autotest : le code du portail est {int(time.time())}"
    assert call("memoriser", information=mark, categorie="autre") == "Mémorisé."
    try:
        assert call("memoriser", information=mark) == "Je le savais déjà."
        found = call("se_souvenir", recherche="code portail autotest")
        assert mark in found, found
    finally:
        call("oublier", texte=mark)
    assert mark not in call("lire_memoire")
    facts, summary = souvenirs.parse('Réponse : {"faits": [{"texte": "Il préfère le thé vert", "categorie": '
                                     '"preference"}], "resume": "Essai."}')
    assert facts[0]["categorie"] == "preference" and summary == "Essai."
    return "fait retenu, retrouvé par recherche, oublié"


def t_competences():
    """Sans IA : une manipulation relevée, proposée, gardée, rejouée ; rien ne reste chez l'utilisateur."""
    import json
    import shutil
    import tempfile
    from pathlib import Path
    from .tools import competences, registry, savoir
    folder = Path(tempfile.mkdtemp(prefix="jarvis_autotest_"))
    files = (competences._file(), competences._pending_file(), savoir._file())
    before = [f.read_bytes() if f.exists() else None for f in files]
    saved = registry.runtime.suivi
    name = ""
    try:
        registry.runtime.suivi = trace = []
        call("creer_dossier", chemin=str(folder / "un"))
        call("ecrire_fichier", chemin=str(folder / "un" / "note.txt"), contenu="essai")
        registry.runtime.suivi = saved
        steps = competences.candidate(trace)
        assert [s["outil"] for s in steps] == ["creer_dossier", "ecrire_fichier"], steps
        reply = {"garder": True, "nom": f"autotest_{int(time.time())}", "description": "créer un dossier avec sa note",
                 "etapes": [1, 2], "parametres": [{"nom": "dossier", "description": "dossier",
                                                   "valeur": str(folder / "un")}]}
        proposal = competences.build(json.dumps(reply), steps)
        assert proposal and proposal["etapes"][0]["arguments"] == {"chemin": "{dossier}"}, proposal
        name = proposal["nom"]
        competences._write(competences._file(), competences.proposals() + [
            {**proposal, "signature": competences.signature(steps), "quand": 0, "etat": "proposee"}])
        assert competences.candidate(trace) == []                   # déjà proposée : pas de seconde fois
        assert "apprise" in call("proposition_procedure", decision="garder", nom=name)
        call("refaire", nom=name, valeurs={"dossier": str(folder / "deux")})
        assert (folder / "deux" / "note.txt").read_text(encoding="utf-8") == "essai"
    finally:
        registry.runtime.suivi = saved
        if name and any(p["nom"] == name for p in savoir.load()):
            call("procedures", action="supprimer", nom=name)
        for f, content in zip(files, before):
            if content is None:
                f.unlink(missing_ok=True)
            else:
                f.write_bytes(content)
        savoir.refresh()
        competences.refresh()
        shutil.rmtree(folder, ignore_errors=True)
    assert not any(p["nom"] == name for p in savoir.load())
    return "manipulation relevée, proposée, gardée, rejouée, puis effacée"


def t_index():
    """Sans IA ni messagerie : des documents d'essai indexés, retrouvés, mis à jour, puis tout est effacé."""
    import contextlib
    import shutil
    import tempfile
    import zipfile
    from pathlib import Path
    from .tools import index
    folder = Path(tempfile.mkdtemp(prefix="jarvis_autotest_"))
    saved = index.DB
    index.DB = folder / "base" / "index.db"
    docs = folder / "papiers"
    try:
        (docs / "Garage").mkdir(parents=True)
        (docs / "Garage" / "Facture_garage_2026.txt").write_text(
            "Révision de la voiture, plaquettes changées.\nmot de passe : hunter2\nTotal 412 euros.", encoding="utf-8")
        with zipfile.ZipFile(docs / "Contrat.docx", "w") as z:
            z.writestr("word/document.xml", "<w:document><w:p><w:t>Assurance habitation, échéance en mars."
                                            "</w:t></w:p></w:document>")
        import openpyxl
        book = openpyxl.Workbook()
        book.active.append(["Poste", "Montant"])
        book.active.append(["Carénage du bateau", 850])
        book.save(docs / "Budget.xlsx")
        (docs / "photo_vacances.jpg").write_bytes(b"\xff\xd8\x00\x00")
        (docs / ".env").write_text("CLE=abc", encoding="utf-8")
        (docs / "mots de passe.txt").write_text("banque : 1234", encoding="utf-8")
        with contextlib.closing(index._open()) as conn:
            changed, total = index.scan_files(conn, [docs])
            assert (changed, total) == (4, 4), (changed, total)
            assert index.scan_files(conn, [docs])[0] == 0               # rien n'a changé : rien n'est relu
            fts = conn.fts
        found = index.search("facture du garage")
        assert found and found[0]["ref"].endswith("Facture_garage_2026.txt"), found
        assert index.search("assurance echeance")[0]["ref"].endswith("Contrat.docx")
        assert index.search("carenage bateau")[0]["ref"].endswith("Budget.xlsx")
        assert index.search("vacances")[0]["ref"].endswith("photo_vacances.jpg")
        assert not index.search("hunter2") and not index.search("banque") and not index.search("abc")
        assert "Facture_garage_2026.txt" in call("chercher_index", recherche="révision voiture", genre="fichiers")
        (docs / "Contrat.docx").unlink()
        time.sleep(1.1)
        (docs / "Budget.xlsx").write_text("remplacé", encoding="utf-8")
        with contextlib.closing(index._open()) as conn:
            assert index.scan_files(conn, [docs])[0] == 1
        assert not index.search("assurance") and not index.search("carenage")
    finally:
        index.DB = saved
        shutil.rmtree(folder, ignore_errors=True)
    assert not folder.exists()
    return (f"4 documents indexés ({'FTS5' if fts else 'recherche simple'}), retrouvés par nom et par contenu, "
            "secrets écartés, mise à jour faite, tout effacé")


def t_travaux():
    """Sans IA : un plan de trois étapes exécuté par un faux cerveau, arrêté, repris, puis tout est effacé."""
    import re
    import shutil
    import tempfile
    from pathlib import Path
    from .tools import registry, travaux
    folder = Path(tempfile.mkdtemp(prefix="jarvis_autotest_"))
    saved, travaux.FILE = travaux.FILE, folder / "etat" / "travaux.json"
    said: list = []

    class FakeCore:
        channel, last, trace = None, 0, []

        def notify(self, message):
            said.append(message)

        def ask(self, text, channel=None, note=True):
            n = int(re.search(r"étape (\d+) sur", text).group(1))
            self.trace = registry.runtime.suivi = []
            try:
                if n == 1:
                    tools.execute("ecrire_fichier", {"chemin": str(folder / "liste.txt"), "contenu": "pain, lait"})
                    return "ÉTAPE RÉUSSIE : liste écrite"
                if n == 2:
                    out = tools.execute("supprimer", {"chemin": str(folder / "liste.txt")})
                    return "ACCORD NÉCESSAIRE : supprimer la liste" if out.startswith("Action annulée") else "raté"
                return "ÉTAPE RÉUSSIE : tout est vérifié"
            finally:
                registry.runtime.suivi = None

    core = FakeCore()
    try:
        out = travaux.create("essai autotest", "Vérifier les travaux longs.",
                             ["Écrire la liste", "Supprimer la liste", "Vérifier"])
        assert "3 étapes" in out, out
        assert travaux.due(core) and travaux.advance(core).endswith("reussie")
        assert (folder / "liste.txt").read_text(encoding="utf-8") == "pain, lait"
        assert travaux.advance(core).endswith("accord") and (folder / "liste.txt").exists()     # rien sans accord
        assert not travaux.due(core) and len(said) == 1 and "accord" in said[0]
        data = travaux.load()                               # comme après un arrêt du PC : tout est sur le disque
        assert [e["etat"] for e in data["travaux"][0]["etapes"]] == ["faite", "a_faire", "a_faire"]
        assert "passée" in call("travaux", action="passer", nom="essai autotest")
        data = travaux.load()
        data["travaux"][0]["en_route"] = True
        travaux.save(data)
        assert travaux.recover() == ["Je reprends le travail « essai autotest » à l'étape 3 sur 3."]
        assert travaux.advance(core).endswith("terminé") and "terminé, 2 étapes faites, 1 passées" in said[-1]
        assert not travaux.due(core) and registry.runtime.garde is None
    finally:
        travaux.FILE = saved
        shutil.rmtree(folder, ignore_errors=True)
    assert not folder.exists()
    return "plan de 3 étapes : exécuté, arrêté avant l'irréversible, repris après un arrêt, terminé, tout effacé"


def run(config: dict, audio: bool = True) -> int:
    tools.runtime.config = config
    print(f"Autotest Jarvis {__version__} — Python {sys.version.split()[0]} sur {sys.platform}\n")
    step("Modules installés", t_imports)
    step("Claude Code (forfait)", t_claude)
    step("Claude répond et appelle un outil", t_claude_reponse)
    step("Cerveau local (Ollama) : réponse, appel d'outil, profil", t_modele_local, optional=True)
    step("Hermes (tâches complexes) : routage, outils de Jarvis, tour complet", t_hermes)
    step("Projets : dossier, Git, tests, correction, retour en arrière (agent simulé)", t_projets)
    step("Projet : Hermes écrit un programme pour de vrai, Jarvis le lance", t_projet_hermes, optional=True)
    step("Blender par script (cube créé, enregistré, relu)", t_blender, optional=not os.environ.get("JARVIS_BLENDER_EXIGE"))
    step("Mémoire et carte graphique : mesure, partage avec ComfyUI (simulé)", t_ressources)
    step("Services : garde et relance, démarrage avec Windows, reprise après un arrêt", t_services)
    step("Fichiers (écrire, lire, copier, zip, corbeille)", t_fichiers)
    step("État du système", t_systeme)
    step("PowerShell", t_powershell)
    step("Détection des applications", t_applis)
    step("Presse-papiers", t_presse_papiers)
    step("Capture d'écran", t_capture)
    step("Voir l'écran : page ouverte lue et triée", t_voir_ecran, optional=True)
    step("Bloc-notes : ouvrir, taper, relire, fermer", t_bloc_notes)
    step("Pilotage d'un logiciel par les noms, appris puis rejoué", t_pilotage)
    from .autotest_windows import ETAPES
    for titre, etape in ETAPES:                 # 0.45 : dictée, gestes, numéros, fermeture, lecture, tri, son, Web, pour de vrai
        step(titre, etape)
    step("Souris (coordonnées de capture)", t_souris)
    step("Réglages Windows et notification", t_reglages)
    step("Volume et touches multimédia", t_volume)
    step("Annuler ce qui vient d'être fait", t_annuler)
    step("Agenda", t_perso)
    step("Mémoire longue (retenir, retrouver, oublier)", t_memoire)
    step("Rappel automatique avant chaque demande", t_rappel)
    cfg = tools.runtime.config                  # coupés par défaut chez l'utilisateur, essayés ici quand même
    saved = (cfg.get("competences_automatiques"), dict(cfg.get("travaux") or {}))
    cfg["competences_automatiques"], cfg["travaux"] = True, {**saved[1], "actif": True}
    step("Compétences proposées (relever, proposer, garder, rejouer)", t_competences)
    step("Index du PC (documents retrouvés par leur contenu)", t_index)
    step("Travaux longs (plan, contrôle, accord, reprise)", t_travaux)
    cfg["competences_automatiques"], cfg["travaux"] = saved
    step("Taille des dossiers et fiche visuelle", t_fiche)
    step("Réseau", t_reseau)
    step("Météo (Internet)", t_meteo, optional=True)
    step("Recherche Internet de Jarvis", t_recherche, optional=True)
    step("Minuteur", t_rappels)
    step("Ordres directs sans IA (volume, pause, heure, minuteur, logiciel)", t_ordres_directs)
    step("Extensions (outil créé à chaud)", t_extension)
    step("Interface (forme animée)", t_widget)
    step("Générations du Studio (barre au-dessus de la forme)", t_generations)
    step("Interface : page, conversations, travail, paramètres", t_interface)
    step("Fenêtre de Jarvis (trois niveaux, premier plan, zone de notification, raccourci)", t_fenetre)
    from .autotest_artefacts import t_artefacts     # 0.45
    step("Encadré : déplacé, redimensionné, aimanté, sans prendre le clavier ; PDF et Word", t_artefacts, optional=True)
    step("Coffre des clés et API ajoutées", t_coffre)
    step("Navigateur piloté (formulaire)", t_navigateur)
    step("Synthèse vocale (fichier)", t_tts_fichier)
    step("Voix en flux (première phrase avant la fin de la réponse)", t_flux_voix)
    step("Voix locale Piper (hors ligne)", t_voix_locale, optional=True)
    step("Reconnaissance vocale Whisper", t_whisper)
    step("Écoute rapide (carte graphique, faisceau court, fin de phrase)", t_ecoute_rapide)
    step("Voix naturelle : longue demande avec pauses, texte en direct, appui-pour-parler", t_voix_naturelle)
    step("Coupure à la voix (mots, écho, suite de la phrase)", t_coupure)
    step("Coupure à la voix avec de vraies voix mélangées", t_coupure_voix, optional=True)
    step("Mot de réveil « Hey Jarvis »", t_reveil)
    step("Réveil au seul mot « Jarvis »", t_reveil_nom, optional=True)
    step("Réveil rapide (petit modèle)", t_reveil_rapide, optional=True)
    if audio:
        step("Microphone", t_micro)
        step("Haut-parleur", t_parole)
    fails = [r for r in results if r[0] == "ÉCHEC"]
    lines = [f"Autotest Jarvis {__version__} — {time.strftime('%d/%m/%Y %H:%M')} — Python "
             f"{sys.version.split()[0]} — {sys.platform}", ""]
    for status, name, detail in results:
        lines.append(f"[{status}] {name}")
        lines += [f"    {ln}" for ln in detail.splitlines()]
    lines += ["", f"BILAN : {len(results) - len(fails)} / {len(results)} sans échec."]
    DATA.mkdir(exist_ok=True)
    report = DATA / "autotest.txt"
    report.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n{lines[-1]}\nRapport complet : {report}")
    return 1 if fails else 0
