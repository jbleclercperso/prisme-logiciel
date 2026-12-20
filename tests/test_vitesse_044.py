"""Jarvis 0.44 « vitesse » : ordres directs élargis, plus gros dossiers, annulation immédiate, filtre de la pièce,
voix coupée courte, choix du modèle sans attente. Lancer : python tests/test_vitesse_044.py"""
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import config as C, direct  # noqa: E402


def test_ordres_directs_elargis():
    cfg = C.load_config()
    cas = {
        "affiche les 5 dossiers les plus volumineux": ("plus_gros_dossiers", {"nombre": 5}),
        "quels sont les dossiers les plus gros": ("plus_gros_dossiers", {"nombre": 5}),
        "montre-moi les 3 plus gros dossiers": ("plus_gros_dossiers", {"nombre": 3}),
        "combien de RAM il me reste": ("encadre_machine", {}),
        "affiche les plus gros fichiers": ("plus_gros_fichiers", {"nombre": 5}),
    }
    for phrase, (tool, args) in cas.items():
        o = direct.match(phrase, cfg, shortcuts={})
        assert o is not None and o.tool == tool and o.args == args, (phrase, o)
    assert direct.match("combien font 17 fois 23", cfg, shortcuts={}).reply == "Ça fait 391."
    assert direct.match("calcule 144 divisé par 12", cfg, shortcuts={}).reply == "Ça fait 12."
    assert direct.match("combien fait 7 moins 10", cfg, shortcuts={}).reply == "Ça fait moins 3."


def test_pas_de_14b_pendant_une_generation():
    """20/12 : 14b déjà chargé mais ComfyUI génère → le résident répond et le 14b est déchargé (43 s sinon)."""
    from jarvis import ressources
    cfg = C.load_config(); cfg["cerveau"]["choix_auto"] = True
    big, small = "huihui_ai/qwen3-abliterated:14b", "huihui_ai/qwen3-abliterated:4b"
    saved = (ressources.local.loaded, ressources.local.unload, ressources._installes, dict(ressources.dernier))
    partis = []
    try:
        ressources._installes = lambda config: {big: 9000, small: 2500}
        ressources.local.loaded = lambda config: [{"nom": big, "taille": 9600 * 2**20, "carte": 9600 * 2**20}]
        ressources.local.unload = lambda config, name: partis.append(name) or True
        ressources.dernier.clear(); ressources.dernier.update({"comfyui": {"en_cours": 1}})
        c = ressources.choix_modele(cfg, big, 8192)
        time.sleep(0.2)
        assert c["modele"] == small and c["raison"] == "comfyui" and partis == [big], (c, partis)
        ressources.dernier.update({"comfyui": {"en_cours": 0}}); ressources._vu_comfy["t"] = time.time()
        ressources._vu_comfy["gen"] = False
        assert ressources.choix_modele(cfg, big, 8192)["modele"] == big
    finally:
        ressources.local.loaded, ressources.local.unload, ressources._installes = saved[:3]
        ressources.dernier.clear(); ressources.dernier.update(saved[3])


def test_claude_pendant_une_generation():
    """20/12 : par défaut tout reste local (JB) ; Claude pendant une génération seulement si claude_pendant_comfy: true."""
    from jarvis import brain, ressources
    cfg = C.load_config(); cfg["cerveau"]["renfort_claude"] = True
    b = brain.OllamaBrain(cfg, lambda *a: None)
    vus = []
    class Faux:
        def __init__(self, *a): self.on_text = None
        def ask(self, t): vus.append(t); return "Canberra."
    saved = (brain.ForfaitBrain, ressources.comfy_genere, b._choose, b._ask)
    try:
        brain.ForfaitBrain = Faux
        b._choose = lambda: ""
        b._ask = lambda t: "Sydney."
        b.model = "huihui_ai/qwen3-abliterated:4b"; b.profile = dict(b.profile, modele="huihui_ai/qwen3-abliterated:14b")
        ressources.comfy_genere = lambda config: True
        assert b.ask("capitale de l'Australie ?") == "Sydney." and not vus
        cfg["cerveau"]["claude_pendant_comfy"] = True
        assert b.ask("capitale de l'Australie ?") == "Canberra." and vus
        ressources.comfy_genere = lambda config: False
        assert b.ask("capitale de l'Australie ?") == "Sydney."
        cfg["cerveau"]["claude_pendant_comfy"] = False; ressources.comfy_genere = lambda config: True
        assert b.ask("capitale de l'Australie ?") == "Sydney."
    finally:
        brain.ForfaitBrain, ressources.comfy_genere = saved[0], saved[1]


def test_priorite_carte():
    """20/12 : Jarvis passe devant ComfyUI sur la carte ; désactivable par priorite_carte: false."""
    from jarvis import ressources
    assert ressources.priorite_carte({"priorite_carte": False}) == "priorité laissée à Windows"
    assert ressources.priorite_carte({}).startswith("priorité")


def test_ordre_en_tete_de_phrase():
    """20/12 : le bavardage de la pièce collé derrière l'ordre ne l'empêche plus."""
    cfg = C.load_config()
    o = direct.match_tete("affiche les 5 dossiers les plus volumineux je vais pouvoir utiliser la longueur max", cfg, shortcuts={})
    assert o is not None and o.tool == "plus_gros_dossiers"
    o = direct.match_tete("affiche la RAM même pour la file d'attente toi des fois je peux", cfg, shortcuts={})
    assert o is not None and o.tool == "encadre_machine"
    assert direct.match_tete("ferme Chrome et puis après on verra bien", cfg, shortcuts={}) is None     # pas sûr
    assert direct.match_tete("donne moi une idée de repas rapide pour ce soir", cfg, shortcuts={}) is None


def test_plus_gros_dossiers_sans_doublon():
    from jarvis.tools import gros_fichiers as g
    home = str(Path.home())
    r = {"racines": ["C:\\"], "propres": {
        os.path.join(home, "Downloads"): 20 * 10**9,
        os.path.join(home, "AppData", "Local", "Comfy", "models", "a"): 150 * 10**9,
        os.path.join(home, "AppData", "Local", "Comfy", "models", "b"): 150 * 10**9,
        os.path.join(home, "AppData", "Local", "Petit"): 1 * 10**9,
        "C:\\Program Files\\Jeu": 30 * 10**9,
    }}
    top = g.gros_dossiers(r, 3)
    noms = [os.path.basename(p) for _, p in top]
    assert noms == ["models", "Jeu", "Downloads"], top            # « models » (pas Comfy ni AppData), ni a ni b


def test_annuler_coupe_la_connexion():
    """« Annuler » pendant qu'Ollama charge (rien n'arrive encore) : retour en moins d'une seconde."""
    class Lent(BaseHTTPRequestHandler):
        def do_POST(self):
            time.sleep(8)
            try:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"message": {"role": "assistant", "content": "trop tard"}, "done": true}\n')
            except OSError:
                pass

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Lent)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    from jarvis.brain import OllamaBrain
    cfg = C.load_config()
    cfg["cerveau"]["ollama_url"] = f"http://127.0.0.1:{srv.server_address[1]}"
    b = OllamaBrain.__new__(OllamaBrain)
    b.config, b.url, b._stop = cfg, f"http://127.0.0.1:{srv.server_address[1]}/api/chat", False
    out = {}

    def run():
        t0 = time.time()
        try:
            b._http({"model": "x", "messages": [], "stream": True})
            out["r"] = "réponse"
        except Exception as e:
            out["r"] = type(e).__name__
        out["t"] = time.time() - t0
    th = threading.Thread(target=run)
    th.start()
    time.sleep(0.4)
    t1 = time.time()
    b.cancel()
    th.join(3)
    srv.shutdown()
    assert out.get("r") == "ConnectionError" and time.time() - t1 < 1.0, out


def test_filtre_de_la_piece():
    from jarvis.voice import adressee
    non = ["voilà, elle va auditer de tous les côtés", "tourne",
           "tu vois, il est parti à l'école ce matin avec son cartable et ses copains de la classe"]
    oui = ["ouvre le dossier Images", "quelle heure est-il ?", "merci", "je t'explique les boutons"]
    for t in non:
        assert not adressee(t, "Réponse.", 3.0)[0], (t, adressee(t, "Réponse.", 3.0))
    for t in oui:
        assert adressee(t, "Réponse.", 3.0)[0], (t, adressee(t, "Réponse.", 3.0))


def test_voix_coupee_court():
    from jarvis.widget import court
    assert court('afficher {"titre": "Rame", "html": "<table>"}') == "…"
    assert court("Un. Deux. Trois. Quatre.") == "Un. Deux. …"
    assert len(court("mot " * 200)) <= 285


def test_choix_sans_attente_et_resident_garde():
    from jarvis import ressources
    cfg = C.load_config()
    cfg["cerveau"]["choix_auto"] = True
    big, small = "huihui_ai/qwen3-abliterated:14b", "huihui_ai/qwen3-abliterated:4b"
    saved = (ressources.local.loaded, ressources._installes, ressources.cartes, ressources.local.unload, dict(ressources.dernier))
    calls = []
    vrai_genere = ressources.comfy_genere   # 20/12 : l'état réel de ComfyUI ne doit pas fausser l'essai
    ressources.comfy_genere = lambda config: bool((ressources.dernier.get("comfyui") or {}).get("en_cours"))
    try:
        ressources._installes = lambda config: {big: 9000, small: 2500}
        ressources.local.loaded = lambda config: []
        ressources.cartes = lambda cache=0: [{"total": 16303, "utilise": 2000}]
        ressources.dernier.clear(); ressources.dernier.update({"comfyui": {"en_cours": False}})
        pick = ressources.choix_modele(cfg, big, 8192)
        assert pick["modele"] == small and pick["precharger"] == big     # rien de chargé : résident + 14b en fond
        ressources.local.unload = lambda config, name: calls.append(name) or True
        snap = {"comfyui": {"en_cours": True}, "cartes": [{"total": 16303, "utilise": 16100}],
                "modeles": [{"nom": big, "carte": 10 * 2**30, "taille": 10 * 2**30},
                            {"nom": small, "carte": 3 * 2**30, "taille": 3 * 2**30}]}
        assert ressources.comfy_garde_la_main(cfg, snap) and calls == [big]   # le résident reste
    finally:
        ressources.comfy_genere = vrai_genere
        (ressources.local.loaded, ressources._installes, ressources.cartes, ressources.local.unload, d) = saved
        ressources.dernier.clear(); ressources.dernier.update(d)
        ressources._a_rendre["oui"] = False



def test_actions_annoncees_sans_outil():
    """20/12 (banc croisé) : « Volume à trente. Spotify est ouvert. » sans outil = actions inventées, repérées une à une."""
    from jarvis import brain
    assert brain.actions_manquantes("Volume à trente. Spotify est ouvert. Rappel dans vingt-cinq minutes.", set()) == \
        ["volume", "ouvrir_application", "rappel"]
    assert brain.actions_manquantes("Plan-maison.pdf est ouvert.", {"ouvrir_fichier"}) == []
    assert brain.actions_manquantes("Tu veux que je l'envoie ?", set()) == []
    assert brain.actions_manquantes("Il fait 12 degrés à Caen.", set()) == []
    assert brain.ordre_complexe("Mets le volume à 30 %, lance Spotify, et rappelle-moi dans 25 minutes")
    assert not brain.ordre_complexe("ouvre mes téléchargements")


def test_journal_des_ordres(tmp=None):
    """20/12 : chaque ordre laisse une ligne (modèle, temps, outils, RAM/VRAM) dans data/journal-ordres.jsonl."""
    import json, tempfile, time
    from pathlib import Path
    from jarvis import chrono, journal_ordres, config as cfgmod
    d = Path(tempfile.mkdtemp())
    saved = cfgmod.DATA
    try:
        cfgmod.DATA = d
        c = chrono.begin({"transcription": 0.4})
        c.texte, c.modele, c.reponse = "ouvre le bloc-notes", "qwen3:4b", "Bloc-notes ouvert."
        chrono.outil_nomme(0.2, "ouvrir_application", True)
        chrono.finish(write=lambda line: None)
        for _ in range(50):
            if (d / journal_ordres.FICHIER).exists():
                break
            time.sleep(0.1)
        time.sleep(0.3)
        x = json.loads((d / journal_ordres.FICHIER).read_text(encoding="utf-8").splitlines()[-1])
        assert x["ordre"] == "ouvre le bloc-notes" and x["modele"] == "qwen3:4b" and x["outils"][0]["nom"] == "ouvrir_application"
        assert x["transcription_s"] == 0.4 and "ram_pct" in x["etat"]
    finally:
        cfgmod.DATA = saved

if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok  {name}")
            except Exception as e:
                fails += 1
                print(f"ECHEC {name} {type(e).__name__} {e}")
    print(f"{fails} échec(s)" if fails else "TOUS LES TESTS PASSENT")
    sys.exit(1 if fails else 0)
