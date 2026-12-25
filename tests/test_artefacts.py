"""0.39 : fenêtre d'aperçu (artefacts), plus gros fichiers, latence (ordre stable des outils, voix, ComfyUI)."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import artefacts, config as C, direct, ressources  # noqa: E402
from jarvis.tools import gros_fichiers as G  # noqa: E402
from jarvis.voice import SentenceFeed  # noqa: E402


def test_ordre_direct_gros_fichiers():
    cfg = C.load_config()
    for text, n in [("Les 5 plus gros fichiers de mon PC", 5), ("quels sont mes plus gros fichiers ?", 5),
                    ("montre-moi les dix plus gros fichiers", 10), ("quels sont les fichiers les plus lourds du pc", 5),
                    ("qu'est-ce qui prend de la place sur mon disque ?", 5)]:
        o = direct.match(text, cfg)
        assert o is not None and o.tool == "plus_gros_fichiers" and o.args["nombre"] == n, (text, o)
    assert direct.match("le plus gros", cfg) is None
    assert direct.match("ouvre le fichier gros", cfg) is None or direct.match("ouvre le fichier gros", cfg).tool != "plus_gros_fichiers"


def test_parcours_et_donnees():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "a").mkdir()
        (root / "a" / "modele.safetensors").write_bytes(b"x" * 5000)
        (root / "film.mp4").write_bytes(b"x" * 3000)
        (root / "petit.txt").write_bytes(b"x" * 10)
        (root / "pagefile.sys").write_bytes(b"x" * 9000)
        r = G.parcourir([str(root)], 2)
        assert [Path(p).name for _, p in r["fichiers"]] == ["modele.safetensors", "film.mp4"]
        assert r["systeme"] and Path(r["systeme"][0][1]).name == "pagefile.sys"
        d2 = G.donnees({**r, "racines": [str(root)]})
        assert d2["items"][0]["categorie"] == "modele" and d2["items"][1]["categorie"] == "video"
        assert d2["items"][0]["dossier"].endswith("a") and "pagefile.sys" in d2["note"]
        assert d2["total_octets"] == 8000


def test_montrer_remplace_et_page():
    n = len(artefacts._etat["items"])
    artefacts.montrer("attente", "Essai", {"message": "…"}, ident="essai-x")
    artefacts.montrer("classement", "Essai", {"items": []}, ident="essai-x")
    assert len(artefacts._etat["items"]) == n + 1 and artefacts._etat["items"][-1]["genre"] == "classement"
    page = artefacts.page_autonome([{"genre": "html", "titre": "</script><b>", "donnees": {"html": "<p>ok</p>"}}])
    assert "window.ARTEFACTS = " in page and "</script><b>" not in page
    assert artefacts.taille(1536) == "1,5 Ko" and artefacts.taille(29.1e9).endswith("Go")


def test_premiere_phrase_coupee():
    f = SentenceFeed()
    text = "Très bien, je vais regarder tout ça de près pour toi, avec les dossiers et les sous-dossiers. Voilà."
    for w in text.split(" "):
        f.feed(w + " ")
    f.close()
    assert f.pieces[0].strip().endswith(",") and len(f.pieces[0]) <= 70, f.pieces
    f = SentenceFeed()
    for w in "Bonjour JB. Il fait beau, vingt degrés.".split(" "):
        f.feed(w + " ")
    f.close()
    assert f.pieces == ["Bonjour JB. Il fait beau, vingt degrés."] or f.pieces[0].startswith("Bonjour JB. Il fait beau, vingt")


def test_ordre_stable_des_outils():
    from jarvis import brain
    cfg = C.load_config()
    b = brain.OllamaBrain(cfg)
    from jarvis.tools import registry
    core = [n for n in registry.SOCLE_LOCAL if n in brain.tools.TOOLS]       # 0.44 : socle fixe en tête
    first = [t["function"]["name"] for t in b._ordered({"copier"})]
    second = [t["function"]["name"] for t in b._ordered({"copier", "imprimer"})]
    assert first[:len(core)] == core and second[:len(first)] == first and second[-1] == "imprimer"
    assert [t["function"]["name"] for t in b._pick("bonjour")][:len(core)] == core


def test_comfy_a_fini():
    ressources._a_rendre.update(oui=True, libre=0.0)
    fini = lambda en_cours, now: ressources.comfy_a_fini({"comfyui": {"en_cours": en_cours, "en_attente": 0}}, now=now)      # noqa: E731
    assert not fini(True, 1000) and not fini(False, 1010)            # 0.45 : une minute de calme avant de reprendre la carte
    assert fini(False, 1010 + ressources.CALME_S) and not fini(False, 1200)


def test_comfy_garde_la_main_optimum():
    """20/12 : pendant une génération, le gros modèle part TOUJOURS (ComfyUI grossit en cours de route : 2 jetons/s
    mesurés quand le 14b restait) ; le résident reste."""
    cfg = C.load_config()
    cfg["cerveau"]["resident"] = "petit:4b"
    calls = []
    real, installes = ressources.local.unload, ressources._installes
    ressources._installes = lambda config: {"petit:4b": 2500, "q:4b": 2500}        # pas les modèles du PC où tourne l'essai
    ressources.local.unload = lambda config, name: calls.append(name) or True
    try:
        snap = {"comfyui": {"en_cours": True}, "modeles": [{"nom": "q:4b", "carte": 3900 * ressources.MO, "taille": 3900 * ressources.MO}],
                "cartes": [{"total": 16303, "utilise": 12000}]}
        assert ressources.comfy_garde_la_main(cfg, snap) is True and calls == ["q:4b"]   # même avec 4,3 Go libres
        res = ressources.resident(cfg)
        calls.clear(); snap["modeles"] = [{"nom": res, "carte": 3900 * ressources.MO, "taille": 3900 * ressources.MO}]
        assert ressources.comfy_garde_la_main(cfg, snap) is False and not calls          # le résident reste
        snap["comfyui"] = {"en_cours": False}
        assert ressources.comfy_garde_la_main(cfg, snap) is False
    finally:
        ressources.local.unload, ressources._installes = real, installes
        ressources._a_rendre["oui"] = False


def test_choix_processeur_pendant_comfy():
    """0.44 : jamais le processeur ni d'attente de chargement : le résident (4b) répond, le 14b se charge en fond
    seulement s'il a la place et que ComfyUI ne génère pas ; fenêtre inchangée."""
    cfg = C.load_config()
    cfg["cerveau"]["choix_auto"] = True
    big, small = "huihui_ai/qwen3-abliterated:14b", "huihui_ai/qwen3-abliterated:4b"
    saved = (ressources.local.loaded, ressources._installes, ressources.cartes, dict(ressources.dernier))
    vrai_genere = ressources.comfy_genere   # 20/12 : l'état réel de ComfyUI ne doit pas fausser l'essai
    ressources.comfy_genere = lambda config: bool((ressources.dernier.get("comfyui") or {}).get("en_cours"))
    try:
        ressources._installes = lambda config: {big: 9000, small: 2500}
        ressources.local.loaded = lambda config: [{"nom": small, "taille": 3900 * 2**20, "carte": 3900 * 2**20}]
        ressources.cartes = lambda cache=0: [{"total": 16303, "utilise": 16000}]
        ressources.dernier.clear(); ressources.dernier.update({"comfyui": {"en_cours": True}})
        pick = ressources.choix_modele(cfg, big, 8192)
        assert pick["modele"] == small and pick["carte"] and pick["contexte"] == 8192 and not pick["precharger"], pick
        ressources.dernier.update({"comfyui": {"en_cours": False}})
        ressources.cartes = lambda cache=0: [{"total": 16303, "utilise": 5500}]      # place revenue
        pick = ressources.choix_modele(cfg, big, 8192)
        assert pick["modele"] == small and pick["precharger"] == big, pick
        ressources.local.loaded = lambda config: [{"nom": big, "taille": 10 * 2**30, "carte": 10 * 2**30}]
        assert ressources.choix_modele(cfg, big, 8192)["modele"] == big
    finally:
        ressources.comfy_genere = vrai_genere
        (ressources.local.loaded, ressources._installes, ressources.cartes, d) = saved
        ressources.dernier.clear(); ressources.dernier.update(d)


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"OK    {name}")
            except Exception as e:
                fails += 1
                print(f"ÉCHEC {name} : {type(e).__name__}: {e}")
    print(f"{fails} échec(s)")
    sys.exit(1 if fails else 0)
