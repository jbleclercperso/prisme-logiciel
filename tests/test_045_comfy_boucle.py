"""25/12 : relevé chez JB. Avec `resident: non`, Jarvis rechargeait son modèle en boucle pendant que ComfyUI générait
(16 chargements en 10 minutes, 15 à 138 s chacun), mémoire saturée, gels et écrans bleus."""
from __future__ import annotations

import copy
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jarvis import brain as B, config as C, core as K, local, ressources as R           # noqa: E402

GROS, PETIT = "gemma4:12b-it-qat", "qwen3-abliterated:4b"


def rejouer(scenario, resident="non", parle_a=()):
    """scenario(t) -> (en cours, en attente) chaque seconde ; renvoie les chargements [(t, modèle)]."""
    cfg = copy.deepcopy(C.DEFAULTS)
    cfg["cerveau"] = dict(cfg["cerveau"], fournisseur="ollama", resident=resident, profil="generaliste",
                          profils={"generaliste": {"modele": GROS}})
    t, la, faits = [0.0], {GROS}, []
    garde = (local.loaded, local.unload, R._installes, R.comfy_genere, R.chargeable, R.en_conversation, dict(R._a_rendre))
    local.loaded = lambda c: [{"nom": n, "taille": 8_000_000_000, "carte": 8_000_000_000, "contexte": 16384} for n in la]
    local.unload = lambda c, n: la.discard(n) or True
    R._installes = lambda c: {GROS: 7200, PETIT: 2500}
    R.comfy_genere = lambda c: bool(scenario(t[0])[0])
    R.chargeable = lambda *a, **k: (True, 1.0, "")
    R.en_conversation = lambda delai=180.0: any(0 <= t[0] - p < delai for p in parle_a)
    R._a_rendre.update(oui=False, libre=0.0); R._essais.clear()

    class Faux(B.OllamaBrain):
        def __init__(self):
            self.config, self.profile, self.picked, self.messages, self.system = cfg, C.profile(cfg), set(), [{}], ""
            self.model = self.profile["modele"]
        def _pick(self, x): return []
        def _speed(self, model=None): return {"options": {}}
        ratio = 3.3
        url = "x"

    def post(url, timeout=0, json=None):
        faits.append((t[0], json["model"])); la.add(json["model"]); t[0] += 30
    import requests
    vrai, requests.post = requests.post, post
    try:
        b = Faux()
        while t[0] < 1800:
            c = scenario(t[0])
            snap = {"comfyui": {"en_cours": c[0], "en_attente": c[1]}, "modeles": local.loaded(cfg)}
            if R.comfy_garde_la_main(cfg, snap) and R.resident(cfg): b.warm()
            if R.comfy_a_fini(snap, now=1000 + t[0]): b.warm()
            t[0] += 8
    finally:
        requests.post = vrai
        local.loaded, local.unload, R._installes, R.comfy_genere, R.chargeable, R.en_conversation = garde[:6]
        R._a_rendre.update(garde[6])
    return faits


def test_generation_longue_sans_un_seul_chargement():
    assert rejouer(lambda t: (1, 0) if t < 1700 else (0, 0)) == [(1760.0, GROS)] or \
        [m for _, m in rejouer(lambda t: (1, 0) if t < 1700 else (0, 0))] == [GROS]     # une fois, après une minute de calme


def test_serie_de_creations():
    serie = lambda t: (1, 3) if t < 1500 and t % 70 < 60 else (0, 0)        # 21 créations, 10 s entre deux
    assert len(rejouer(serie)) == 1
    attente = lambda t: (0, 2) if t < 1000 else (0, 0)                      # rien en cours, mais la file n'est pas vide
    assert all(quand >= 1000 for quand, _ in rejouer(attente))


def test_il_parle_a_jarvis_le_modele_revient_sans_attendre():
    faits = rejouer(lambda t: (1, 0) if t < 200 else (0, 0), parle_a=(150,))
    assert faits and 200 <= faits[0][0] < 220, faits


def test_avec_resident_le_petit_seul_pendant_la_generation():
    faits = rejouer(lambda t: (1, 0) if t < 1700 else (0, 0), resident=PETIT)
    assert faits[0][1] == PETIT and all(m == PETIT for t, m in faits if t < 1700), faits


def test_prechauffage_refuse_pendant_une_generation():
    import inspect
    src = inspect.getsource(R.start)
    assert "comfy_garde_la_main(config, snap) and resident(config)" in src        # la vraie boucle, pas seulement la copie d'ici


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
