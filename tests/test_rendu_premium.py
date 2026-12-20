"""Rendu premium (20/12) : encadré de lecture noir mat au-dessus de Jarvis, fiche recette avec photo, mémoire avec
arrêt de processus, gros dossiers en barres, réponse structurée en encadré « liste »."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("JARVIS_SANS_FENETRE", "1")

from jarvis import artefacts, rendu  # noqa: E402
from jarvis import config as cfgmod  # noqa: E402
from jarvis.tools import TOOLS, registry  # noqa: E402
from jarvis.tools import encadres as E  # noqa: E402
from jarvis.tools import recette as R  # noqa: E402


def test_page_contient_les_rendus():
    page = artefacts.page_autonome([])
    for genre in ("R.recette", "R.memoire", "R.dossiers", "R.liste", "machine_arreter"):
        assert genre in page, genre
    assert "&pl=${pl}" in artefacts.PAGE.read_text(encoding="utf-8")


def test_bouger_reveille_l_encadre():
    url = artefacts._serveur()
    base, token = url.split("/?t=")
    import urllib.request
    d = json.loads(urllib.request.urlopen(f"{base}/etat?t={token}&apres=999999&pl=-1", timeout=25).read())
    pl = d["pl"]
    import threading
    threading.Timer(0.3, artefacts.bouger).start()
    t = time.time()
    d = json.loads(urllib.request.urlopen(f"{base}/etat?t={token}&apres={d['seq']}&pl={pl}", timeout=25).read())
    assert d["pl"] == pl + 1 and time.time() - t < 5


def test_recette_donnees_et_outil():
    assert R.ingredient("200 g de spaghettis") == {"nom": "Spaghettis", "quantite": "200 g"}
    assert R.ingredient("2 c. à s. d'huile d'olive") == {"nom": "Huile d'olive", "quantite": "2 c. à s."}
    assert R.ingredient("Sel, poivre") == {"nom": "Sel, poivre", "quantite": ""}
    assert R._liste("1. Cuire les pâtes. 2. Égoutter. 3. Servir") == ["Cuire les pâtes", "Égoutter", "Servir"]
    assert R._liste(["- 1 oignon", "2 œufs"]) == ["1 oignon", "2 œufs"]
    assert R._minutes(90) == "1 h 30" and R._minutes(15) == "15 min" and R._total(10, 5) == "15 min"
    assert "fiche_recette" in TOOLS and "fiche_recette" in registry.familles("une idée de repas rapide")
    old = R.trouver_photo
    R.trouver_photo = lambda plat, en="": ("data:image/jpeg;base64,AAAA", "Photo · essai")
    try:
        out = TOOLS["fiche_recette"].func(plat="Omelette", ingredients=["3 œufs", "Sel"], etapes=["Battre", "Cuire"],
                                        preparation_min=5, cuisson_min=5)
        assert "Omelette" in out and "2 ingrédients" in out and "10 min" in out
        time.sleep(0.4)
        it = next(x for x in artefacts._etat["items"] if x["ident"] == "recette-omelette")
        assert it["genre"] == "recette" and it["donnees"]["photo"].startswith("data:image") and it["donnees"]["photo_etat"] == "ok"
        assert TOOLS["fiche_recette"].func(plat="Rien", ingredients=[], etapes=[]).startswith("ERREUR")
    finally:
        R.trouver_photo = old


def test_photo_comfy_seulement_si_libre():
    import requests

    class Rep:
        def __init__(self, d):
            self.d = d

        def json(self):
            return self.d
    old = requests.get
    try:
        requests.get = lambda url, **k: Rep({"queue_running": [[1]], "queue_pending": []})
        assert R.comfy_jarvis_libre() is None
        requests.get = lambda url, **k: Rep({"queue_running": [], "queue_pending": []})
        assert R.comfy_jarvis_libre(8189) == "http://127.0.0.1:8189"

        def hs(url, **k):
            raise requests.ConnectionError("fermé")
        requests.get = hs
        assert R.comfy_jarvis_libre() is None
    finally:
        requests.get = old


def test_memoire_et_arret_protege():
    d = E.memoire_donnees(complet=False, snap={"ram": {"total": 32000, "utilise": 16000, "pct": 50.0, "jarvis": 1},
                                               "cartes": [], "modeles": [], "comfyui": None})
    assert d["ram"]["pct"] == 50.0 and d["procs_ram"] is None and isinstance(d["procs_vram"], list)
    assert E._protege("csrss.exe", "csrss", 600, "", set())
    assert E._protege("svchost.exe", "Windows", 900, "", set())
    assert E._protege("python.exe", "Jarvis (voix, écoute)", 1234, "", set())
    assert E._protege("foo.exe", "foo", 4321, "", {4321})
    assert E._protege("msedgewebview2.exe", E.WEBVIEW, 77, "", set())
    assert E._protege("x.exe", "x", 999, "AUTORITE NT\\Système", set())
    assert E._protege("notepad.exe", "notepad", 5555, "PC\\JB", set()) == ""
    assert "machine_arreter" in artefacts.actions
    r = artefacts.action("machine_arreter", {"cle": "Windows"})
    assert r["ok"] and not r["resultat"]["ok"] and "protégé" in r["resultat"]["message"]
    r = artefacts.action("machine_arreter", {"cle": "Programme qui n'existe pas"})
    assert r["ok"] and not r["resultat"]["ok"]


def test_arret_d_un_vrai_processus():
    import subprocess
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        import psutil
        nom = psutil.Process(p.pid).name()
        old, oldj = E._qui2, E._jarvis_pids
        E._qui2 = lambda n, c, _o=old: "Essai arrêt" if n == nom and "time.sleep(60)" in c else _o(n, c)
        assert p.pid in oldj()                  # un enfant de Jarvis est protégé…
        E._jarvis_pids = lambda: set()          # … ici on fait comme si c'était un programme de JB
        try:
            out = E.arreter_processus({"cle": "Essai arrêt"})
        finally:
            E._qui2, E._jarvis_pids = old, oldj
        assert out["ok"], out
        assert p.wait(timeout=5) is not None
    finally:
        if p.poll() is None:
            p.kill()


def test_liste_generalisee():
    a = rendu.analyser("Voici comment faire :\n1. Ouvre les paramètres.\n2. Va dans Système.\n3. Clique sur Affichage.\nVoilà.")
    assert a["style"] == "etapes" and len(a["items"]) == 3 and a["intro"] == "Voici comment faire :" and a["conclusion"] == "Voilà."
    b = rendu.analyser("Trois idées :\n- Lire\n- Marcher dehors\n- Appeler un ami")
    assert b["style"] == "points" and b["items"][1] == "Marcher dehors"
    c = rendu.analyser("| Ville | Temp |\n|---|---|\n| Nantes | 8 |\n| Paris | 6 |")
    assert c["style"] == "tableau" and c["colonnes"] == ["Ville", "Temp"] and c["lignes"] == [["Nantes", "8"], ["Paris", "6"]]
    assert rendu.analyser("Il fait 12 degrés à Nantes avec un peu de vent cet après-midi.") is None
    assert rendu.analyser("Pour ça : 1. Allume le PC. 2. Ouvre Chrome. 3. Va sur le site.")["style"] == "etapes"
    time.sleep(1.5)                             # l'encadré mémoire rafraîchi après l'arrêt (essai d'avant) est passé
    t = time.time()
    assert rendu.auto("comment activer le mode sombre", "1. Ouvre les Paramètres\n2. Va dans Couleurs\n3. Choisis Sombre", t)
    it = artefacts._etat["items"][-1]
    assert it["genre"] == "liste" and it["titre"] == "Comment activer le mode sombre" and it["sous_titre"] == "3 étapes"
    assert not rendu.auto("autre", "1. Premier point ici\n2. Deuxième point\n3. Troisième point", t)          # un artefact a déjà été montré : rien de plus


def test_dossiers_en_barres():
    from jarvis.tools import gros_fichiers as G
    r = {"propres": {"C:\\A": 300, "C:\\B": 100}, "racines": ["C:\\"], "vus": 10, "duree": 1.0, "partiel": False,
         "systeme": [], "fichiers": []}
    old = G.resultat
    G.resultat = lambda *a, **k: r
    try:
        out = TOOLS["plus_gros_dossiers"].func(nombre=2)
    finally:
        G.resultat = old
    it = artefacts._etat["items"][-1]
    assert it["genre"] == "dossiers" and "Le plus gros" in out
    parts = [x["part"] for x in it["donnees"]["items"]]
    assert parts == [75.0, 25.0] and it["donnees"]["items"][0]["part_txt"] == "75 %"


def test_lecture_noir_mat():
    from jarvis.widget import Lecture
    assert Lecture.FOND == "#0c0c0e" and Lecture.ENCRE.startswith("#f") and Lecture.LARGEUR == artefacts.LARGEUR
    assert Lecture.linger("court") == 12.0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        cfgmod.DATA = Path(d)
        n = 0
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                fn()
                n += 1
                print("ok", name)
        print(f"{n} tests réussis")
