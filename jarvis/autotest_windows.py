"""Autotest, étapes réelles de la 0.45 sous Windows : dictée, gestes, numéros, fermeture propre, lecture de l'écran, tri,
son, question au Web. Chaque étape agit pour de vrai, relit le résultat par un autre chemin, est bornée dans le temps et
range derrière elle. Un Bloc-notes déjà ouvert n'est jamais touché : l'étape est alors ignorée."""
from __future__ import annotations

import contextlib
import functools
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import tools
from .autotest import Skip, call, need_win

JAUNE = (0xFF, 0xD6, 0x0A)              # pastilles.FOND


def borne(secondes: float):
    """L'étape dans son propre fil : figée, elle est déclarée en échec et l'autotest continue."""
    def deco(fn):
        @functools.wraps(fn)
        def tenue():
            out: dict = {}

            def travail() -> None:
                try:
                    out["rendu"] = fn()
                except BaseException as e:
                    out["erreur"] = e
            fil = threading.Thread(target=travail, daemon=True, name=fn.__name__)
            fil.start()
            fil.join(secondes)
            if fil.is_alive():
                raise TimeoutError(f"étape figée : rien au bout de {secondes:.0f} s")
            if "erreur" in out:
                raise out["erreur"]
            return out.get("rendu")
        return tenue
    return deco


@contextlib.contextmanager
def accord(oui: bool = True):
    """Répond aux demandes d'accord à la place de JB, et garde les questions posées."""
    posees: list[str] = []
    avant = tools.runtime.confirm
    tools.runtime.confirm = lambda q, *a: posees.append(q) or oui
    try:
        yield posees
    finally:
        tools.runtime.confirm = avant


def dire(phrase: str) -> str:
    """Une phrase de JB, par le vrai aiguillage et les vrais outils. Échec si elle partirait au cerveau."""
    from . import direct
    tools.runtime.demande += 1
    tools.runtime.phrase = phrase
    ordre = direct.match(phrase, tools.runtime.config)
    if ordre is None:
        raise AssertionError(f"« {phrase} » n'est pas reconnu comme un ordre")
    rendus: list = []

    def executer(nom: str, args: dict):
        r = tools.execute(nom, args)
        rendus.append(str(r.get("text", "") if isinstance(r, dict) else r))
        return r
    dit = direct.run(ordre, executer, wait=20)
    if dit is None or any(r.startswith("ERREUR") for r in rendus):
        raise AssertionError(f"« {phrase} » : {(rendus or ['aucune réponse'])[-1][:200]}")
    return dit


def _attendre(vrai, delai: float, quoi: str):
    fin = time.monotonic() + delai
    while True:
        r = vrai()
        if r:
            return r
        if time.monotonic() >= fin:
            raise AssertionError(quoi)
        time.sleep(0.15)


def _bloc_notes_ouverts() -> set[int]:
    import psutil
    return {p.info["pid"] for p in psutil.process_iter(["name", "pid"]) if (p.info["name"] or "").lower() == "notepad.exe"}


@contextlib.contextmanager
def bloc_notes(texte: str = ""):
    """Un Bloc-notes à nous, devant, sur un fichier temporaire : (fenêtre, fichier). Refermé et effacé après, quoi qu'il arrive."""
    from . import bureau
    if bureau.ecran is None:
        raise RuntimeError("le bureau de Windows n'est pas accessible (user32)")
    fin = time.monotonic() + 4                                  # celui de l'étape d'avant finit peut-être de se fermer
    while _bloc_notes_ouverts() and time.monotonic() < fin:
        time.sleep(0.2)
    if _bloc_notes_ouverts():
        raise Skip("un Bloc-notes est déjà ouvert : je n'y touche pas (ferme-le et relance l'autotest)")
    dossier = Path(tempfile.mkdtemp(prefix="essai_bloc_"))
    fichier = dossier / f"essai-{uuid.uuid4().hex[:6]}.txt"
    fichier.write_text(texte, encoding="utf-8-sig")             # avec marque : lu en UTF-8 par tous les Bloc-notes
    subprocess.Popen(["notepad.exe", str(fichier)])
    try:
        f = _attendre(lambda: next((w for w in bureau.ouvertes() if fichier.stem in w.titre), None), 25,
                      "la fenêtre du Bloc-notes ne s'est pas ouverte")
        time.sleep(0.6)
        souci = bureau.viser(f)
        assert not souci, souci
        yield f, fichier
    finally:
        for pid in _bloc_notes_ouverts():                       # aucun n'était ouvert avant : ce sont les nôtres
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
        time.sleep(0.3)
        shutil.rmtree(dossier, ignore_errors=True)


def _relire(f) -> str:
    """Le texte affiché, relu par le presse-papiers (chemin indépendant de la frappe) ; celui de JB est rendu."""
    import pyperclip

    from . import bureau
    assert not bureau.viser(f)
    garde = pyperclip.paste()
    try:
        pyperclip.copy("")
        bureau.ecran.appuyer("ctrl+a")
        time.sleep(0.2)
        bureau.ecran.appuyer("ctrl+c")
        time.sleep(0.1)
        lu = _attendre(lambda: pyperclip.paste(), 3, "rien n'est revenu du Bloc-notes : texte absent ou copie refusée")
        bureau.ecran.appuyer("ctrl+fin")
        return lu.replace("\r\n", "\n").lstrip("\ufeff")
    finally:
        pyperclip.copy(garde)


class _Micro:
    """Un micro qui « entend » des phrases préparées : tout le reste de la dictée est le vrai code."""
    def __init__(self, phrases: list[str]):
        self.phrases, self.cfg, self.vad = list(phrases), dict(tools.runtime.config.get("voix") or {}), None
        self.cut, self.prefix, self._keep, self.cancel = None, "", False, threading.Event()

    def record(self, **_k):
        return self.phrases.pop(0) if self.phrases else None

    def transcribe(self, audio) -> str:
        return audio


class _Coeur:
    def __init__(self):
        self.config, self.brain, self.aside, self.vus = tools.runtime.config, None, [], []

    def emit(self, genre, texte="", **_k) -> None:
        self.vus.append((genre, texte))


@borne(90)
def t_dictee():
    """« Prends la dictée » dans le Bloc-notes : trois phrases, « efface ça », puis relecture du texte affiché."""
    need_win()
    import pyperclip

    from . import dictee
    paroles: list[str] = []
    voix = type("Voix", (), {"say": lambda self, t: paroles.append(t)})()
    with bloc_notes() as (f, _fichier):
        pyperclip.copy("copié avant la dictée")
        micro = _Micro(["Bonjour Hélène virgule tout est prêt", "Cette phrase doit partir", "efface ça", "À la mi-août point",
                        "fin de dictée"])
        s = dictee.seance(_Coeur(), micro, voix, lambda *_: None, dictee.Depart("curseur"))
        assert s is not None, f"la dictée n'a pas eu lieu : {paroles}"
        rendu = pyperclip.paste()
        lu = _relire(f)
        assert "Bonjour Hélène, tout est prêt" in lu and "mi-août" in lu, f"texte affiché : {lu!r}"
        assert "doit partir" not in lu, f"« efface ça » n'a rien effacé : {lu!r}"
        assert lu.strip() == s.texte.strip(), f"affiché {lu!r}, attendu {s.texte!r}"
        assert rendu == "copié avant la dictée", f"presse-papiers non rendu : {rendu!r}"
    return f"tapé, effacé et relu à l'identique : {lu.strip()!r} ; presse-papiers rendu ; {paroles[-1]}"


@borne(75)
def t_gestes():
    """Ancrer, agrandir, réduire, remettre : dits à voix haute, vérifiés par la place réelle de la fenêtre."""
    need_win()
    import win32gui

    from . import bureau
    with bloc_notes("Une ligne.\n") as (f, _fichier):
        g, t, d, b = bureau.ecran.moniteur_de(f.hwnd)["utile"]
        milieu, place = (g + d) // 2, lambda: bureau.ecran.rect(f.hwnd)
        dire("mets la fenêtre à gauche")
        r = place()
        assert abs(r[0] - g) <= 12 and abs(r[2] - milieu) <= 12 and abs(r[3] - b) <= 12, f"à gauche : {r}, écran {(g, t, d, b)}"
        dire("mets la fenêtre à droite")
        r = place()
        assert abs(r[0] - milieu) <= 12 and abs(r[2] - d) <= 12, f"à droite : {r}, écran {(g, t, d, b)}"
        dire("agrandis la fenêtre")
        assert win32gui.GetWindowPlacement(f.hwnd)[1] == 3, "pas agrandie"
        r = place()
        assert r[2] - r[0] >= (d - g) - 20, f"agrandie, mais large de {r[2] - r[0]}"
        dire("réduis la fenêtre")
        assert win32gui.IsIconic(f.hwnd), "pas réduite"
        call("geste", action="restaurer", valeur=Path(_fichier).stem)
        assert not win32gui.IsIconic(f.hwnd), "pas remise"
        titre = win32gui.GetWindowText(f.hwnd)
    return f"« {titre} » : à gauche, à droite, agrandie, réduite, remise (écran utile {d - g}x{b - t})"


@borne(90)
def t_numeros():
    """« Montre les numéros » sur une vraie fenêtre, pastilles vues à l'écran, puis « 5 » : le bouton a vraiment été cliqué."""
    need_win()
    from . import bureau
    from .tools import numeros
    dossier = Path(tempfile.mkdtemp(prefix="essai_num_"))
    sortie = dossier / "resultat.txt"
    script = Path(__file__).resolve().parent.parent / "outils" / "fenetre_essai.ps1"
    proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Sortie", str(sortie)],
                            creationflags=0x08000000)
    try:
        f = _attendre(lambda: next((w for w in bureau.ouvertes() if w.titre == "Atelier essai"), None), 30, "la fenêtre d'essai ne s'est pas ouverte")
        time.sleep(0.8)
        assert not bureau.viser(f)
        t0 = time.monotonic()
        dit = dire("montre les numéros")
        duree = time.monotonic() - t0
        assert numeros.actif() == "numeros", f"pas de numéros : {dit}"
        noms = {n: x.nom for n, x in numeros.etat.items.items()}
        n = next((n for n, nom in noms.items() if nom == "Lancer"), 0)
        assert n and len(noms) >= 5, f"relevé incomplet : {noms}"
        time.sleep(0.4)
        jaunes = _jaunes(bureau.ecran.rect(f.hwnd))
        assert jaunes > 40 * len(noms), f"pastilles absentes de l'écran ({jaunes} points jaunes pour {len(noms)} numéros)"
        dire(str(n))
        ecrit = _attendre(lambda: sortie.exists() and sortie.read_text(encoding="utf-8"), 5, f"« {n} » n'a pas cliqué sur Lancer")
        assert ecrit.endswith("|Site|aucun"), ecrit
        time.sleep(0.3)
        assert not numeros.actif() and _jaunes(bureau.ecran.rect(f.hwnd)) < 40, "les pastilles sont restées après le clic"
        sortie.unlink()
        dire("clique sur Lancer")                               # le même bouton, par son nom
        _attendre(sortie.exists, 5, "« clique sur Lancer » n'a rien cliqué")
        return f"{len(noms)} numéros en {duree:.1f} s, « {n} » a cliqué sur Lancer, « clique sur Lancer » aussi"
    finally:
        with contextlib.suppress(Exception):
            numeros.effacer()
        proc.kill()
        shutil.rmtree(dossier, ignore_errors=True)


def _jaunes(cadre: tuple) -> int:
    """Combien de points de la couleur des pastilles se voient dans ce cadre de l'écran."""
    from PIL import ImageGrab
    img = ImageGrab.grab(bbox=cadre, include_layered_windows=True, all_screens=True).convert("RGB")
    return sum(c for c, p in img.getcolors(maxcolors=1 << 24) if p == JAUNE)


@borne(75)
def t_fermer_propre():
    """« Ferme le Bloc-notes » avec un texte non enregistré : rien n'est perdu, et Jarvis dit qu'il y a une question."""
    need_win()
    import win32gui

    from . import bureau
    with bloc_notes("Origine.\n") as (f, fichier):
        bureau.ecran.appuyer("ctrl+fin")
        assert "tapé" in dire("tape ajouté sans enregistrer").lower()
        time.sleep(0.4)
        classique = bool(win32gui.FindWindowEx(f.hwnd, 0, "Edit", None))        # Windows 11 récent : garde le texte sans rien demander
        rendu = tools.execute("fermer_application", {"nom": "bloc-notes"})
        encore = bureau.ecran.existe(f.hwnd)
        if classique:
            assert encore, f"fermé malgré un texte non enregistré : {rendu}"
            assert rendu.startswith("ERREUR") and "question" in rendu, f"la question n'a pas été vue : {rendu}"
            assert bureau.ecran.bloquee(f.hwnd) or bureau.ecran.popups(f.hwnd), "aucune boîte « enregistrer ? » à l'écran"
        else:
            assert encore == rendu.startswith("ERREUR"), f"ce qui est dit est faux (fenêtre {'encore là' if encore else 'fermée'}) : {rendu}"
        assert fichier.read_text(encoding="utf-8-sig") == "Origine.\n", "le fichier a été changé sans accord"
        if encore:
            with accord() as posees:
                rendu2 = call("fermer_application", nom="bloc-notes", force=True)
            assert posees, "arrêt de force sans demander"
            _attendre(lambda: not bureau.ecran.existe(f.hwnd), 5, f"toujours là après l'arrêt de force : {rendu2}")
    return ("question « enregistrer ? » vue, rien de perdu, puis arrêt de force après accord" if classique else
            "Bloc-notes récent, sans question : ") + ("" if classique else rendu.splitlines()[0])


@borne(110)
def t_ce_que_je_regarde():
    """La vraie photo derrière la fenêtre : sélectionnée dans l'Explorateur, ouverte dans Edge, ouverte dans Paint."""
    need_win()
    import shutil
    import subprocess
    import tempfile

    from PIL import Image

    from . import bureau, regarde
    from .hud import find_browser
    d = Path(tempfile.mkdtemp(prefix="jarvis_photo_"))
    photo = d / "chien été.png"
    Image.new("RGB", (900, 700), (200, 120, 40)).save(photo)
    phrase, vus, avant = "cette photo-là, mets-lui un costume de clown", [], photo.read_bytes()

    def essai(nom: str, ligne, titre: str) -> None:
        proc = subprocess.Popen(ligne)
        try:
            f = _attendre(lambda: next((w for w in bureau.ouvertes() if titre in w.titre), None), 25, f"{nom} : fenêtre absente")
            fin, trouve = time.time() + 15, None
            while time.time() < fin and trouve != photo:
                time.sleep(0.7)
                trouve = regarde.fichier((f.hwnd, f.titre, nom), regarde.PHOTOS)
            assert trouve and trouve.samefile(photo), f"{nom} : trouvé {trouve} (titre « {f.titre} »)"
            vus.append(nom)
        finally:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    try:
        essai("explorer", f'explorer.exe /select,"{photo}"', d.name)
        nav = find_browser()
        if nav:
            essai("msedge", [nav, f"--user-data-dir={d / 'profil'}", "--no-first-run", "--new-window", photo.as_uri()], "chien")
        if shutil.which("mspaint"):
            essai("mspaint", ["mspaint", str(photo)], "chien")
        assert photo.read_bytes() == avant and regarde.retouche(phrase) and regarde.designe(phrase)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return "photo retrouvée dans : " + ", ".join(vus)


@borne(60)
def t_lire_bloc_notes():
    """« Résume cette page » sur un texte ouvert dans le Bloc-notes : lu par l'accessibilité, sans rien copier."""
    need_win()
    texte = "Compte rendu du chantier de Coutances.\n" + "".join(
        f"Point {i} : le mur numéro {i} est monté et contrôlé par l'équipe.\n" for i in range(1, 9)) + "Le devis final est de 12 480 euros.\n"
    with bloc_notes(texte) as (_f, _fichier):
        rendu = tools.execute("voir_ecran", {"question": "combien coûte le devis ?"})
        lu = rendu.get("text", "") if isinstance(rendu, dict) else str(rendu)
        assert "12 480 euros" in lu, lu[:400]
        assert len(rendu.get("image_b64", "")) > 1000, "image de la fenêtre absente"
        from .tools import voir_ecran
        bloc = voir_ecran.bloc("résume cette page")
        assert "Coutances" in bloc, bloc[:300]
    return f"texte du Bloc-notes lu et joint à la demande ({len(bloc)} caractères), image jointe"


@borne(60)
def t_trier():
    """trier_fichiers puis « annule » sur un dossier à nous (dans Documents : les dossiers temporaires sont protégés)."""
    from .tools.files import _known_folders
    racine = Path(_known_folders()["documents"]) / f"essai tri {uuid.uuid4().hex[:6]}"
    vrac = racine / "vrac"
    vrac.mkdir(parents=True)
    contenus = {"devis été.pdf": b"%PDF-1", "facture.pdf": b"%PDF-2", "plage.jpg": b"\xff\xd8", "notes.txt": "à garder".encode()}
    try:
        for nom, octets in contenus.items():
            (vrac / nom).write_bytes(octets)
        tools.runtime.demande += 1
        dit = call("trier_fichiers", dossier=str(vrac), action="deplacer", types="pdf", destination=str(racine / "PDF"))
        assert sorted(p.name for p in (racine / "PDF").iterdir()) == ["devis été.pdf", "facture.pdf"], dit
        assert sorted(p.name for p in vrac.iterdir()) == ["notes.txt", "plage.jpg"], dit
        tools.runtime.demande += 1
        annule = call("annuler")
        apres = {p.name: p.read_bytes() for p in vrac.iterdir()}
        assert apres == contenus, f"{annule} ; il y a {sorted(apres)}"
        assert not (racine / "PDF").exists() or not list((racine / "PDF").iterdir()), annule
    finally:
        shutil.rmtree(racine, ignore_errors=True)
    return f"{dit.splitlines()[0]} ; puis : {annule.splitlines()[0]}"


@borne(45)
def t_son():
    """Volume et muet : dits, puis relus dans Windows par une nouvelle lecture. Remis comme avant."""
    need_win()
    from . import son
    s = son.ouvrir()
    if s is None:
        raise Skip("pas de sortie audio sur ce PC : seules les touches du clavier ont servi")
    niveau, coupe = s.niveau(), s.coupe()
    lire = lambda: son.ouvrir()                                 # noqa: E731  (relu à neuf, pas la valeur gardée)
    try:
        dire("remets le son")
        for voulu in (37, 62):
            dire(f"mets le volume à {voulu}")
            assert abs(lire().niveau() - voulu) <= 1, f"volume demandé {voulu}, lu {lire().niveau()}"
        dire("coupe le son")
        assert lire().coupe() is True, "son demandé coupé, encore actif"
        dire("remets le son")
        assert lire().coupe() is False, "son resté coupé"
        assert abs(lire().niveau() - 62) <= 1, "couper puis remettre a changé le volume"
    finally:
        s.niveau(niveau)
        s.coupe(coupe)
    return f"volume 37 puis 62 %, coupé, remis, relus dans Windows ; rendu à {niveau} %"


@borne(75)
def t_question_web():
    """Une vraie question, les vrais moteurs, de vraies pages : la réponse est dans le texte rendu, avec sa source."""
    import requests
    t0 = time.monotonic()
    rendu = str(tools.execute("repondre_web", {"question": "quelle est la capitale de l'Australie"}))
    duree = time.monotonic() - t0
    if rendu.startswith("ERREUR"):
        try:
            requests.get("https://fr.wikipedia.org/wiki/Canberra", timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        except requests.RequestException as e:
            raise Skip(f"pas d'Internet ici ({type(e).__name__})") from None
        raise AssertionError(rendu[:400])
    assert "canberra" in rendu.lower(), rendu[:500]
    assert "Aucune page n'a pu être lue" not in rendu, "extraits seulement, aucune page lue : " + rendu[:300]
    assert duree < 30, f"{duree:.0f} s pour une question simple"
    return f"Canberra trouvé en {duree:.1f} s, {len(rendu)} caractères avec sources"


ETAPES = [("Dictée dans le Bloc-notes : taper, « efface ça », relire", t_dictee),
          ("Gestes : à gauche, à droite, agrandir, réduire (place relue)", t_gestes),
          ("Numéros : pastilles à l'écran, puis clic sur un numéro et par le nom", t_numeros),
          ("Fermeture propre : « enregistrer ? » vu, rien de perdu", t_fermer_propre),
          ("Voir l'écran : le texte du Bloc-notes", t_lire_bloc_notes),
          ("Ce que je regarde : la vraie photo", t_ce_que_je_regarde),
          ("Trier des fichiers puis annuler", t_trier),
          ("Son : volume et muet relus dans Windows", t_son),
          ("Question au Web : moteurs et pages réels", t_question_web)]


if __name__ == "__main__":              # python -m jarvis.autotest_windows : ces étapes seules (essai rapide)
    import sys

    from . import autotest
    from .config import load_config
    tools.runtime.config = load_config()
    for titre, etape in ETAPES:
        autotest.step(titre, etape)
    sys.exit(any(r[0] == "ÉCHEC" for r in autotest.results))
