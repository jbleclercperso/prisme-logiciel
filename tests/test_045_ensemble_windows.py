"""Jarvis 0.45, les lots ensemble vus par Windows : lancement qui survit à une panne, zoom d'écran, COM, fichiers tenus par un
autre fil, étapes de l'autotest réel. Tourne sur Linux (Windows imité) et sur le vrai Windows du banc.
Lancer : python tests/test_045_ensemble_windows.py"""
import ctypes
import importlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

RACINE = Path(tempfile.mkdtemp(prefix="jarvis_ens_win_"))
for d in ("Desktop", "Documents", "Downloads"):
    (RACINE / d).mkdir()
os.environ.update(HOME=str(RACINE), USERPROFILE=str(RACINE), JARVIS_SANS_FENETRE="1")
DEPOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEPOT))

from jarvis import config as C  # noqa: E402

C.DATA = RACINE / "data"
C.DATA.mkdir()

from jarvis import autotest_windows, bureau, conversations, core as core_mod, tools, voice  # noqa: E402
from jarvis import __main__ as principal  # noqa: E402
from jarvis.tools import extras  # noqa: E402

core_mod.DATA = C.DATA
extras.MEMORY_FILE = C.DATA / "memoire.json"
extras.REMINDERS_FILE = C.DATA / "rappels.json"
CFG = C.load_config()
CFG["cerveau"].update(fournisseur="ollama", renfort_claude=False)
tools.runtime.config = CFG
FACULTATIVES = ("comtypes pywinauto win32com pythoncom win32gui PIL psutil pyautogui pyperclip pygetwindow sounddevice pygame openpyxl pypdf "
                "send2trash edge_tts keyboard webview pystray faster_whisper openwakeword onnxruntime piper pyttsx3 playwright anthropic "
                "claude_agent_sdk icalendar recurring_ical_events tkinter").split()


# ------------------------------------------------------------------------------------------------ lancement
def test_demarrage_survit_a_un_service_en_panne():
    """Avant : une exception dans un seul service (mémoire abîmée, Windows qui refuse) et Jarvis ne se lançait plus."""
    services = {"tools.planning": "start", "tools.souvenirs": "start", "tools.index": "start", "tools.travaux": "start", "orchestre": "start",
                "ressources": "start", "alertes": "start", "generations": "start", "services": "start", "maj": "start",
                "telegram": "start", "tools.system": "app_catalog"}
    faits, gardes = [], []

    def panne(nom):
        def f(*a, **k):
            faits.append(nom)
            if nom != "telegram":
                raise PermissionError(f"{nom} : accès refusé")
        return f
    try:
        for nom, fonction in services.items():
            m = importlib.import_module("jarvis." + nom)
            gardes.append((m, fonction, getattr(m, fonction)))
            setattr(m, fonction, panne(nom))
        gardes.append((principal, "hermes_boot", principal.hermes_boot))
        principal.hermes_boot = lambda config: None
        coeur = principal.boot(CFG)
    finally:
        for m, nom, vrai in gardes:
            setattr(m, nom, vrai)
    assert sorted(faits) == sorted(services), faits                                 # tous essayés, malgré les pannes d'avant
    dit = coeur.ask("Quelle heure est-il ?")
    assert dit.startswith("Il est "), dit


def test_tout_s_importe_sans_bibliotheque_facultative():
    code = f"""
import sys, importlib, pathlib
bloques = set({FACULTATIVES!r})
class Bloque:
    def find_spec(self, nom, chemin=None, cible=None):
        if nom.split(".")[0] in bloques:
            raise ModuleNotFoundError(nom, name=nom)
sys.meta_path.insert(0, Bloque())
rates = []
for p in sorted(pathlib.Path("jarvis").rglob("*.py")):
    m = ".".join(p.with_suffix("").parts).removesuffix(".__init__")
    try:
        importlib.import_module(m)
    except Exception as e:
        rates.append(f"{{m}} : {{type(e).__name__}} {{e}}")
lourds = [m for m in ("numpy", "requests") if m not in sys.modules]
print("RATES", rates)
"""
    r = subprocess.run([sys.executable, "-c", code], cwd=str(DEPOT), capture_output=True, encoding="utf-8", errors="replace", timeout=120,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert "RATES []" in r.stdout, r.stdout[-800:] + r.stderr[-800:]
    assert "indisponible" not in r.stdout, r.stdout[:800]                            # aucun lot écarté au chargement


def test_les_lots_sont_tous_la():
    assert {"geste", "numeros", "cliquer", "repondre_web", "trier_fichiers", "voir_ecran"} <= set(tools.TOOLS)


def test_requirements_couvrent_les_imports_windows():
    dit = "\n".join((DEPOT / f).read_text(encoding="utf-8").lower() for f in ("requirements.txt", "requirements-voix.txt"))
    for nom in ("psutil", "pywin32", "comtypes", "pywinauto", "pyperclip", "pyautogui", "pillow", "send2trash", "numpy", "requests"):
        assert nom in dit, nom


# ------------------------------------------------------------------------------------------------ écran, COM
def test_zoom_pose_avant_le_premier_appel_a_l_ecran():
    """bureau.py est importé avant tools/system.py : c'est à lui de déclarer Jarvis conscient du zoom (150 %, deux écrans)."""
    ordre = []
    gardes = bureau.WIN, bureau.Windows, getattr(ctypes, "windll", None)
    try:
        bureau.WIN = True
        ctypes.windll = types.SimpleNamespace(shcore=types.SimpleNamespace(SetProcessDpiAwareness=lambda n: ordre.append(("zoom", n))))
        bureau.Windows = lambda: ordre.append("ecran") or "ecran"
        assert bureau._creer() == "ecran" and ordre == [("zoom", 2), "ecran"], ordre
        ctypes.windll = types.SimpleNamespace()                                      # shcore absent : Jarvis se lance quand même
        assert bureau._creer() == "ecran"
    finally:
        bureau.WIN, bureau.Windows = gardes[:2]
        if gardes[2] is None:
            del ctypes.windll
        else:
            ctypes.windll = gardes[2]


def test_structures_de_sendinput():
    if ctypes.sizeof(ctypes.c_void_p) == 8:                                          # sinon SendInput refuse tout, sans rien dire
        assert ctypes.sizeof(bureau.ENTREE) == 40 and bureau.ENTREE.u.offset == 8


def test_com_en_mode_libre_des_le_premier_import():
    """Premier import de comtypes : sans précaution il met le fil en « appartement », que personne ne sert ensuite."""
    vus = []

    class Chargeur:
        def find_spec(self, nom, chemin=None, cible=None):
            if nom == "comtypes":
                return importlib.machinery.ModuleSpec(nom, self)

        def create_module(self, spec):
            return None

        def exec_module(self, m):
            vus.append(getattr(sys, "coinit_flags", "appartement"))
            m.COINIT_MULTITHREADED = 0

            def init(mode):
                vus.append(mode)
                if len(vus) > 3:
                    raise OSError("déjà prêt autrement")
            m.CoInitializeEx = init
    vrai, chargeur, garde = sys.modules.pop("comtypes", None), Chargeur(), list(bureau._com)
    drapeau = vars(sys).pop("coinit_flags", None)
    sys.meta_path.insert(0, chargeur)
    bureau._com[:] = ["posé"]
    try:
        bureau.com_fil()
        assert vus == [0, 0] and not hasattr(sys, "coinit_flags"), vus
        bureau.com_fil()
        bureau.com_fil()                                                            # refusé par Windows : pas une panne
    finally:
        sys.meta_path.remove(chargeur)
        sys.modules.pop("comtypes", None)
        if vrai is not None:
            sys.modules["comtypes"] = vrai
        if drapeau is not None:
            sys.coinit_flags = drapeau
        bureau._com[:] = garde


def test_restaurer_une_fenetre_agrandie_avant_d_etre_reduite():
    """Windows la rend agrandie, pas à sa taille normale (vu avec le vrai Bloc-notes sous Wine) : ce n'est pas un échec."""
    sys.path.insert(0, str(DEPOT / "tests"))
    import test_045_gestes as G
    from jarvis.tools import numeros

    class Comme(G.Faux):
        passe = {}

        def montrer(self, h, c):
            if c == "reduire":
                self.passe[h] = self.etat(h)
            self.e[h] = {"agrandir": "agrandie", "reduire": "reduite"}.get(c) or (
                self.passe.pop(h, "normale") if self.etat(h) == "reduite" else "normale")
    garde = bureau.ecran, numeros.calque
    f = bureau.ecran = Comme(G.word())
    numeros.calque = G.FauxCalque()
    try:
        for action in ("agrandir", "reduire"):
            tools.execute("geste", {"action": action})
        r = tools.execute("geste", {"action": "restaurer", "valeur": "Word"})
        assert "ERREUR" not in r and f.etat(20) == "agrandie", r
        assert tools.execute("geste", {"action": "restaurer", "valeur": "Word"}) == "Taille normale." and f.etat(20) == "normale"
        f.tetu.add(20)
        f.e[20] = "reduite"
        f.montrer = lambda h, c: None                                                # elle n'obéit pas : là, c'est un échec
        assert tools.execute("geste", {"action": "restaurer", "valeur": "Word"}).startswith("ERREUR")
    finally:
        bureau.ecran, numeros.calque = garde


# ------------------------------------------------------------------------------------------------ fichiers
def _refus(n: int):
    """os.replace comme Windows quand un autre fil lit le fichier : refusé n fois."""
    vrai, reste = os.replace, [n]

    def remplace(a, b):
        if reste[0]:
            reste[0] -= 1
            raise PermissionError(13, "Accès refusé")
        return vrai(a, b)
    return vrai, remplace


def test_conversation_enregistree_meme_si_la_fenetre_la_lit():
    """Sous Windows (vérifié avec Wine), 141 enregistrements sur 300 échouaient quand la fenêtre lisait la conversation."""
    s = conversations.Store()
    conv = {"id": "abcdef123456", "messages": [{"qui": "vous", "texte": "été"}]}
    s._save(conv)
    vrai, faux = _refus(3)
    os.replace = faux
    try:
        conv["messages"].append({"qui": "jarvis", "texte": "bien noté"})
        s._save(conv)
    finally:
        os.replace = vrai
    assert len(s._load("abcdef123456")["messages"]) == 2
    assert not list(C.DATA.rglob("*.tmp"))


def test_ecriture_et_lecture_en_meme_temps():
    p, fini, ratees = C.DATA / "ensemble.json", threading.Event(), []
    C.ecrire_texte(p, "[]")

    def lire():
        while not fini.is_set():
            try:
                json.loads(p.read_text(encoding="utf-8"))
            except PermissionError:
                pass
            except ValueError as e:
                ratees.append(e)
            time.sleep(0.003)
    fils = [threading.Thread(target=lire) for _ in range(2)]
    [t.start() for t in fils]
    try:
        for i in range(60):
            C.ecrire_texte(p, json.dumps(list(range(i * 20))))
    finally:
        fini.set()
        [t.join() for t in fils]
    assert not ratees and len(json.loads(p.read_text(encoding="utf-8"))) == 59 * 20


def test_memoire_tenue_par_l_antivirus_jamais_videe():
    """Avant : fichier illisible un instant = « mémoire vide », et le « retiens que… » suivant effaçait tous les souvenirs."""
    extras._save_memory([])
    for t in ("Sa fille s'appelle Louise", "Le chat dort au garage", "Il fait du vélo le dimanche", "Son dentiste est à Coutances", "Il déteste le café"):
        tools.execute("memoriser", {"information": t})
    avant = extras.MEMORY_FILE.read_text(encoding="utf-8")
    n = len(extras.load_facts())
    assert n == 5, extras.load_facts()
    vrai = Path.read_text

    def tenu(self, *a, **k):
        if self == extras.MEMORY_FILE:
            raise PermissionError(13, "utilisé par un autre processus")
        return vrai(self, *a, **k)
    Path.read_text = tenu
    try:
        r = tools.execute("memoriser", {"information": "Paul habite à Caen"})
    finally:
        Path.read_text = vrai
    assert "ERREUR" in str(r), r
    assert extras.MEMORY_FILE.read_text(encoding="utf-8") == avant and len(extras.load_facts()) == n
    tools.execute("memoriser", {"information": "Paul habite à Caen"})
    assert len(extras.load_facts()) == n + 1                                        # l'instant d'après, tout remarche


# ------------------------------------------------------------------------------------------------ voix
def test_chemin_windows_dit_sans_antislash():
    assert voice.clean_for_speech("3 PDF déplacés dans Documents\\archives, 66,5 Mo.") == "3 PDF déplacés dans Documents, archives, 66,5 mégas."
    assert "\\" not in voice.clean_for_speech("Écrit dans C:\\Users\\JB\\Bureau\\factures.txt")
    assert voice.clean_for_speech("Deux lignes.\nIl est 10:30.") == "Deux lignes. Il est 10:30."


# ------------------------------------------------------------------------------------------------ autotest réel
def test_etapes_de_l_autotest():
    assert "2 PDF" in autotest_windows.t_trier()                                     # celle-ci marche partout, sans fenêtre
    assert not list((RACINE / "Documents").iterdir()), "l'étape ne range pas derrière elle"
    noms = [f.__name__ for _, f in autotest_windows.ETAPES]
    assert len(set(noms)) == len(noms) == 9                                          # le nom sert de clé à la validation
    if sys.platform != "win32":
        for _, f in autotest_windows.ETAPES[:5]:
            try:
                f()
                raise AssertionError(f"{f.__name__} aurait dû être ignorée ici")
            except autotest_windows.Skip:
                pass


def test_etape_figee_ou_fausse_est_un_echec():
    t0 = time.monotonic()
    try:
        autotest_windows.borne(0.3)(lambda: time.sleep(5))()
        raise AssertionError("étape figée non vue")
    except TimeoutError:
        assert time.monotonic() - t0 < 2
    vrai = tools.TOOLS["repondre_web"].func
    import requests
    garde = requests.get
    try:
        requests.get = lambda *a, **k: None                                         # Internet marche…
        tools.TOOLS["repondre_web"].func = lambda **k: "ERREUR : la recherche n'a rien donné"
        try:
            autotest_windows.t_question_web()
            raise RuntimeError("recherche en panne non vue")
        except AssertionError as e:                                                 # … mais pas la recherche : échec, pas « ignoré »
            assert "rien donné" in str(e)
    finally:
        tools.TOOLS["repondre_web"].func, requests.get = vrai, garde
    try:
        autotest_windows.dire("raconte-moi la vie de Napoléon")
        raise RuntimeError("une phrase pour le cerveau a été prise pour un ordre")
    except AssertionError:
        pass


def test_banc_windows_lance_ces_tests():
    yml = (DEPOT / ".github" / "workflows" / "jarvis-windows-rapide.yml").read_text(encoding="utf-8")
    assert "tests_paralleles.py" in yml and "tests/test_045_*.py" in yml and "jarvis.autotest_windows" in yml


if __name__ == "__main__":
    rates = 0
    for nom, fn in list(globals().items()):
        if nom.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok  {nom}", flush=True)
            except Exception as e:
                import traceback
                traceback.print_exc()
                rates += 1
                print(f"ECHEC {nom} {type(e).__name__} {e}", flush=True)
    print(f"{rates} échec(s)" if rates else "TOUS LES TESTS PASSENT", flush=True)
    os._exit(1 if rates else 0)
