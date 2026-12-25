"""Partage de la carte avec ComfyUI quand aucun petit modèle résident n'est réglé (`resident: non`) :
au repos il la rend tout de suite ; au travail rien ne se charge par-dessus et la demande attend. Vrai serveur HTTP local."""
from __future__ import annotations

import copy
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jarvis import attente as W, config as C, local, ressources as R           # noqa: E402

GROS = "gemma4:12b-it-qat"
ETAT = {"en_cours": 0, "en_attente": 0, "occupe": 14000, "libere": 0, "obeit": True}


class Comfy(BaseHTTPRequestHandler):
    def _rend(self, d):
        b = json.dumps(d).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        self._rend({"queue_running": [1] * ETAT["en_cours"], "queue_pending": [1] * ETAT["en_attente"]})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        ETAT["libere"] += 1
        if ETAT["obeit"]:
            threading.Timer(0.5, lambda: ETAT.update(occupe=900)).start()      # la carte se vide un peu après la réponse
        self._rend({})

    def log_message(self, *a): pass


serveur = ThreadingHTTPServer(("127.0.0.1", 0), Comfy)
threading.Thread(target=serveur.serve_forever, daemon=True).start()
CFG = copy.deepcopy(C.DEFAULTS)
CFG["cerveau"] = dict(CFG["cerveau"], fournisseur="ollama", resident="non", profil="generaliste", profils={"generaliste": {"modele": GROS, "contexte": 16384}})
CFG["creation"] = dict(CFG.get("creation") or {}, comfyui_url=f"http://127.0.0.1:{serveur.server_port}", port_jarvis=1)
CHARGES: list = []
local.loaded = lambda c: list(CHARGES)
INSTALLES = R._installes
R._installes = lambda c: {GROS: 7200}
R.ram_libre_mo = lambda: 9000
R.debit_connu = lambda *a: None
R.besoin_reel = lambda *a: 0
R.cartes = lambda cache=5.0: [{"nom": "carte", "total": 16303, "utilise": 1500 + ETAT["occupe"]}]


def pose(**k):
    ETAT.update({"en_cours": 0, "en_attente": 0, "occupe": 14000, "libere": 0, "obeit": True, **k})
    CHARGES.clear()
    R._vu_comfy.update(t=0.0, gen=False); R._vu_comfy["ferme"].clear()


def test_au_repos_il_rend_la_carte_avant_le_chargement():
    pose()
    p = R._choix(CFG, GROS, 16384)
    assert p["modele"] == GROS and ETAT["libere"] == 1 and ETAT["occupe"] == 900, (p, ETAT)       # la place est vraiment là
    p = R._choix(CFG, GROS, 16384)
    assert ETAT["libere"] == 1                      # il y a la place : rien n'est redemandé


def test_jamais_vide_pendant_un_travail():
    for k in ({"en_cours": 1}, {"en_attente": 2}):
        pose(**k)
        R._choix(CFG, GROS, 16384)
        assert ETAT["libere"] == 0 and R.doit_attendre(CFG, GROS), k


def test_modele_deja_charge_rien_a_demander():
    pose()
    CHARGES.append({"nom": GROS, "taille": 8e9, "carte": 8e9, "contexte": 16384})
    R._choix(CFG, GROS, 16384)
    assert ETAT["libere"] == 0


def test_modele_a_cheval_revient_en_entier():
    """Chargé pendant que ComfyUI, au repos, occupait la carte : la moitié en mémoire vive, réponses en minutes."""
    pose()
    CHARGES.append({"nom": GROS, "taille": 8e9, "carte": 2e9, "contexte": 16384})
    partis, avant = [], local.unload
    local.unload = lambda c, n: partis.append(n) or CHARGES.clear() or True
    R._essais.clear()
    try:
        R._choix(CFG, GROS, 16384)
        assert ETAT["libere"] == 1 and partis == [GROS]
        pose(en_cours=1)
        CHARGES.append({"nom": GROS, "taille": 8e9, "carte": 2e9, "contexte": 16384})
        R._choix(CFG, GROS, 16384)
        assert ETAT["libere"] == 0 and partis == [GROS]
    finally:
        local.unload = avant
        CHARGES.clear()


def test_ollama_muet_pas_redemande_dix_fois():
    import requests
    n, avant, vrai = [], requests.get, INSTALLES
    requests.get = lambda *a, **k: n.append(1) or (_ for _ in ()).throw(requests.ConnectionError())
    R._tailles.update(t=0.0, mo={})
    try:
        for _ in range(20):
            vrai(CFG)
        assert len(n) == 1
        R._tailles.update(t=0.0)                    # « installe ce modèle » : redemandé tout de suite
        vrai(CFG)
        assert len(n) == 2
    finally:
        requests.get = avant
        R._tailles.update(t=0.0, mo={})


def test_carte_prise_par_autre_chose_attente_bornee():
    pose(obeit=False)
    t = time.monotonic()
    R._choix(CFG, GROS, 16384)
    assert ETAT["libere"] == 1 and time.monotonic() - t < 8


def test_comfy_ferme_ou_petit_modele_pas_d_attente():
    pose(en_cours=1)
    ferme = copy.deepcopy(CFG); ferme["creation"]["comfyui_url"] = "http://127.0.0.1:2"
    assert not R.doit_attendre(ferme, GROS)
    avec = copy.deepcopy(CFG); avec["cerveau"]["resident"] = GROS
    assert not R.doit_attendre(avec, GROS)


class Cerveau:
    profile = {"modele": GROS}
    def _prewarm(self): pass


class Canal:
    def __init__(self): self.dits = []
    def notify(self, m): self.dits.append(m)


class Coeur:
    """Le passage de core._ask, réduit à la règle essayée."""
    config, brain = CFG, Cerveau()
    def __init__(self): self.vus = []
    def ask(self, t, channel=None, pieces=None):
        if W.concerne(self):
            return W.garder(self, t, channel, pieces)
        self.vus.append((t, pieces))
        return "Quarante-deux."


def _attendre(vrai, s=8):
    fin = time.monotonic() + s
    while not vrai():
        assert time.monotonic() < fin, "trop long"
        time.sleep(0.05)


def test_demande_gardee_puis_repondue():
    W.PAS_S, W.CALME_S = 0.1, 0.4
    pose(en_cours=1)
    c, ch = Coeur(), Canal()
    assert c.ask("pourquoi le ciel est bleu ?", ch, ["a.pdf"]) == W.GARDEE
    c.ask("pourquoi le ciel est bleu ?", ch, ["a.pdf"])                    # redite : pas deux réponses
    time.sleep(0.6)
    assert not c.vus and not ch.dits
    ETAT["en_cours"] = 0; time.sleep(0.15); ETAT["en_cours"] = 1           # un trou entre deux créations d'une série
    time.sleep(0.6)
    assert not c.vus
    ETAT["en_cours"] = 0
    _attendre(lambda: ch.dits)
    assert c.vus == [("pourquoi le ciel est bleu ?", ["a.pdf"])]
    assert ch.dits == ["Tu m'avais demandé : « pourquoi le ciel est bleu ? ». Quarante-deux."]
    _attendre(lambda: W._fil is None)


def test_laisse_tomber():
    pose(en_cours=1)
    c, ch = Coeur(), Canal()
    assert W.oublier("laisse tomber") is None       # rien n'attend : la phrase garde son sens habituel
    c.ask("raconte Dune", ch)
    assert W.oublier("ouvre Chrome") is None and W.oublier("Laisse tomber.") == W.OUBLIEE
    ETAT["en_cours"] = 0
    _attendre(lambda: W._fil is None)
    assert not c.vus and not ch.dits


def test_branche_dans_le_coeur():
    """La vraie demande passe par là, après les ordres directs et avant tout appel au modèle."""
    import inspect
    from jarvis import core as K
    src = inspect.getsource(K.Core._ask)
    assert src.index("self._direct(text)") < src.index("attente.concerne(self)") < src.index("self.brain.ask(asked)")
    assert "attente.oublier(text)" in inspect.getsource(K.Core._direct)


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("ok ", name)
            except Exception as e:
                import traceback
                fails += 1; print("ECHEC", name, type(e).__name__, e); traceback.print_exc()
    print("TOUS LES TESTS PASSENT" if not fails else f"{fails} échec(s)")
    sys.exit(bool(fails))
