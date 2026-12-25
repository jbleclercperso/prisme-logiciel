"""Cartes de choix et Studio de création (sans réseau : le Studio est simulé)."""
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JARVIS_SANS_FENETRE"] = "1"

from jarvis import cartes, direct  # noqa: E402
from jarvis.tools import comfystudio as cs  # noqa: E402

CARTES = [
    {"id": "LTX-2.3\\DR34ML4Y_LT3X_V3.safetensors", "title": "DR34ML4Y v3 · positions (LTX)", "subtitle": "s",
     "image": "https://exemple/a.jpg", "say": ["DR34ML4Y v3", "Positions", "missionnaire", "LTX 2.3"]},
    {"id": "Wan\\x_v1.safetensors", "title": "DR34ML4Y v1 · positions (Wan)", "say": ["DR34ML4Y v1", "Positions", "missionnaire", "Wan 2.2"]},
    {"id": "MiniMax\\swap.safetensors", "title": "Échange de personnage (MiniMax)", "say": ["Personnage", "MiniMax H3"]},
]


def test_resolution():
    r = cartes.resoudre
    assert r("la 3", CARTES)["id"] == "MiniMax\\swap.safetensors"
    assert r("numéro deux", CARTES)["n"] == 2 and r("la deuxième", CARTES)["n"] == 2
    assert r("euh la première s'il te plaît", CARTES)["n"] == 1 and r("la dernière", CARTES)["n"] == 3
    assert r("la v3 en LTX", CARTES)["n"] == 1 and r("DR34ML4Y v3", CARTES)["n"] == 1
    assert r("échange de personnage", CARTES)["n"] == 3 and r("positions wan", CARTES)["n"] == 2
    assert r("missionnaire", CARTES) is None and len(cartes.candidats("missionnaire", CARTES)) == 2   # ambigu
    assert r("la 9", CARTES) is None and r("", CARTES) is None
    assert cartes.ANNULER.search(cartes.fold("laisse tomber"))


def test_page_sans_nom_de_fichier_et_jeton():
    ch = cartes.Choix("Quel LoRA ?", CARTES, flou=True)
    html = urllib.request.urlopen(ch.url).read().decode()
    assert ".safetensors" not in html and "LT3X" not in html and 'class="flou"' in html and html.count('class="carte"') == 3
    try:
        urllib.request.urlopen(urllib.request.Request(ch.url.split("?")[0] + "choix?t=faux&n=1", method="POST"))
        assert False, "jeton non vérifié"
    except urllib.error.HTTPError as e:
        assert e.code == 403
    urllib.request.urlopen(urllib.request.Request(ch.url.replace("/?", "/choix?") + "&n=2", method="POST"))
    assert ch.clics.get(timeout=2)["n"] == 2
    ch.terminer()


def test_choisir_clic_voix_annulation():
    def cliquer(self, *a):
        threading.Timer(0.3, lambda: urllib.request.urlopen(urllib.request.Request(
            self.url.replace("/?", "/choix?") + "&n=3", method="POST"))).start()
    old = cartes.Choix.ouvrir
    try:
        cartes.Choix.ouvrir = cliquer
        assert cartes.choisir("Quel LoRA ?", CARTES, attente=5, core=None)["n"] == 3
        cartes.Choix.ouvrir = lambda self, *a: "test"
        replies = iter(["missionnaire", "la v1"])

        class Core:
            panel = None

            def question(self, q, choices=None, default="", wait=0):
                time.sleep(0.1)
                return next(replies, "")
        assert cartes.choisir("Quel LoRA ?", CARTES, attente=5, core=Core())["n"] == 2

        class Non(Core):
            def question(self, q, choices=None, default="", wait=0):
                return "annule"
        assert cartes.choisir("Quel LoRA ?", CARTES, attente=5, core=Non()) is None
        assert cartes.choisir("x", CARTES[:1])["n"] == 1                      # une seule carte : pas de question
    finally:
        cartes.Choix.ouvrir = old


def test_ordres_directs_studio():
    cfg = {"cerveau": {"fournisseur": "claude"}}
    old = cs.joignable
    cs.joignable = lambda timeout=3.0: {"comfy": "up"}                        # Studio présent
    try:
        m = lambda t: direct.match(t, cfg, shortcuts={})                    # noqa: E731
        assert m("ouvre le studio").args == {"action": "ouvrir", "want": "", "prompt": ""}
        assert m("fais-moi une vidéo").args["action"] == "preparer"              # le panneau « Nouvelle création »
        assert m("fais moi une image d'un chat dans le studio").args["action"] == "preparer"
        assert m("quel LoRA pour la vidéo ?").args == {"action": "choisir_lora", "want": "video"}
        assert m("où en est ma vidéo ?").args == {"action": "suivi"}
        assert m("démarre ComfyUI").args == {"action": "demarrer_comfy"}
        assert m("fais-moi une vidéo d'un chat").args == {"action": "preparer", "prompt": "fais-moi une vidéo d'un chat"}
        assert m("ouvre ComfyUI") is None and m("ça avance ?") is None and m("où en est le projet") is None
    finally:
        cs.joignable = old


def test_url_prerempli():
    u = cs.url_page("un voilier", "LTX-2.3\\X.safetensors", "video")
    assert u.startswith("http://127.0.0.1:8190/?") and "want=video" in u and "prompt=un%20voilier" in u and "%5CX" in u


def test_photo_deposee_passe_par_le_studio(tmp=None):
    from types import SimpleNamespace
    from jarvis import tools
    from jarvis.core import Core
    from jarvis.tools import studio
    photo = Path(os.environ.get("TEMP", ".")) / "jarvis-essai-photo.png"
    photo.write_bytes(b"x")
    me = SimpleNamespace(STUDIO_ORDRE=Core.STUDIO_ORDRE, config={"studio_app": {"panneau": False}})   # ancien chemin
    tools.runtime.suivi = []
    vu = {}
    old = cs.retoucher, studio.lancer, studio.disponible
    try:
        cs.retoucher = lambda t, f, s="", l="": vu.setdefault("studio", (t, f, s)) and "Créé en 40 s : C:\\x\\a.png. Ouvert à l'écran."
        assert "40 secondes" in Core._route_studio(me, "mets-lui un chapeau de cow-boy", [str(photo)])
        assert vu["studio"][2] == "" and vu["studio"][1] == [str(photo)]
        cs.retoucher = lambda *a, **k: None                              # Studio éteint : ancien chemin
        studio.disponible = lambda: True
        studio.lancer = lambda *a, **k: vu.setdefault("ancien", a) and "Créé en 9 s : C:\\x\\b.png."
        Core._route_studio(me, "mets-lui un chapeau de cow-boy", [str(photo)])
        assert "ancien" in vu
        assert Core._route_studio(me, "c'est quoi sur cette photo ?", [str(photo)]) is None
    finally:
        cs.retoucher, studio.lancer, studio.disponible = old
        photo.unlink(missing_ok=True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
    print("TOUS LES TESTS PASSENT")
