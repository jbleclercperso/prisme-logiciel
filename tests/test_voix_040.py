"""0.40 (D) : voix neuronale locale (`voix.tts: local_neural`) jouée phrase par phrase, repli automatique sur
Edge (Vivienne) dès qu'elle manque, carte graphique rendue à ComfyUI quand il génère. Aucun son joué, aucun
vrai serveur lancé : moteur, transport et ressources sont des faux."""
import io
import os
import sys
import tempfile
import time
import wave
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="jarvis_voix_"))
from jarvis import config as cfgmod  # noqa: E402

cfgmod.DATA = TMP / "data"
cfgmod.DATA.mkdir(parents=True, exist_ok=True)
from jarvis import tts_neural  # noqa: E402
from jarvis import voice  # noqa: E402
from jarvis.tts_neural import NeuralIndisponible, NeuralVoice  # noqa: E402


def _wav_bytes(n: int = 2400) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x01" * n)
    return buf.getvalue()


class FauxHttp:
    """Serveur de voix simulé : enregistre les requêtes, répond comme tts_serveur.py."""

    def __init__(self, pret=True, panne=False):
        self.pret, self.panne, self.appels = pret, panne, []

    def __call__(self, method, path, body=None, timeout=3.0):
        self.appels.append((method, path, (body or {}).get("texte")))
        if path == "/etat":
            return {"pret": self.pret, "moteur": "pocket", "device": "cuda"}
        if path == "/dire":
            if self.panne:
                raise ConnectionError("serveur tombé")
            return _wav_bytes()
        return {"ok": True}


class FauxRessources:
    def __init__(self, en_cours=0, libre=10000):
        self.en_cours, self.libre = en_cours, libre

    def comfy(self, config, timeout=2.5):
        return {"en_cours": self.en_cours}

    def cartes(self, cache=5.0):
        return [{"total": 16303, "utilise": 16303 - self.libre}]


def _cfg(**kw):
    c = {"tts": "local_neural", "tts_voix": "fr-FR-VivienneMultilingualNeural", "tts_vitesse": "+8%",
         "tts_neural_python": str(TMP / "absent" / "python.exe"), "tts_neural_device": "cuda"}
    c.update(kw)
    return c


class FauxNeural:
    """Remplace NeuralVoice dans le Speaker."""
    instances = []

    def __init__(self, cfg, echoue=False):
        self.cfg, self.echoue, self.dites, self.demarre, self.limite = cfg, echoue, [], 0, None
        FauxNeural.instances.append(self)

    def demarrer(self):
        self.demarre += 1
        return True

    def clip(self, text):
        if self.echoue or (self.limite is not None and len(self.dites) >= self.limite):
            raise NeuralIndisponible("voix neuronale en cours de chargement")
        self.dites.append(text)
        p = TMP / f"neural_{len(self.dites)}.wav"
        p.write_bytes(_wav_bytes())
        return str(p), False

    def repli_signale(self, raison):
        return True


def _speaker(cfg, faux=None):
    old = tts_neural.NeuralVoice
    tts_neural.NeuralVoice = (lambda c: faux) if faux is not None else FauxNeural
    try:
        sp = voice.Speaker(cfg)
        time.sleep(0.05)                    # laisse le préchauffage (fil de fond) passer
    finally:
        tts_neural.NeuralVoice = old
    if faux is not None:
        sp._neural_voice = faux
    sp.edge_dites = []
    sp.jouees = []

    def faux_edge(text):
        sp.edge_dites.append(text)
        p = TMP / f"edge_{len(sp.edge_dites)}.mp3"
        p.write_bytes(b"x" * 600)
        return str(p), False

    sp._edge_clip = faux_edge
    sp._play = lambda path: sp.jouees.append(os.path.basename(path))
    return sp


# --------------------------------------------------------------------------- choix du moteur
def test_moteur_choisi():
    assert voice.Speaker.__new__(voice.Speaker)._engine.__func__  # méthode présente
    for cfg, attendu in (({"tts": "local_neural"}, "local_neural"), ({"tts": "edge"}, "edge"),
                         ({"tts": "edge", "tts_moteur": "local_neural"}, "local_neural"),
                         ({"tts": "neural"}, "local_neural"), ({"tts": "sapi"}, "sapi"), ({}, "edge")):
        sp = voice.Speaker.__new__(voice.Speaker)
        sp.cfg = cfg
        assert sp._engine() == attendu, (cfg, sp._engine())
    assert tts_neural.voulu({"tts": "local_neural"}) and not tts_neural.voulu({"tts": "edge"})


def test_defaut_reste_edge():
    """La voix par défaut reste Edge (Vivienne) : la voix neuronale ne démarre pas plus vite qu'elle sur ce PC."""
    cfg = cfgmod.load_config()
    assert str(cfg["voix"].get("tts_moteur") or cfg["voix"]["tts"]).lower() == "edge"
    assert cfg["voix"]["tts_voix"] == "fr-FR-VivienneMultilingualNeural"


def test_prechauffage_en_fond():
    FauxNeural.instances.clear()
    sp = _speaker(_cfg())
    assert FauxNeural.instances and FauxNeural.instances[-1].demarre == 1
    FauxNeural.instances.clear()
    _speaker(_cfg(tts="edge"))
    assert not FauxNeural.instances           # rien de lancé quand la voix neuronale n'est pas choisie
    assert sp._engine() == "local_neural"


# --------------------------------------------------------------------------- repli sur Edge
def test_neural_dit_la_phrase():
    faux = FauxNeural({})
    sp = _speaker(_cfg(), faux)
    path, tmp = sp._clip("Salut JB !")
    assert "neural_" in path and faux.dites == ["Salut JB !"] and not sp.edge_dites


def test_repli_edge_si_pas_prete():
    faux = FauxNeural({}, echoue=True)
    sp = _speaker(_cfg(), faux)
    path, _ = sp._clip("Salut JB !")
    assert "edge_" in path and sp.edge_dites == ["Salut JB !"]


def test_flux_repli_en_cours_de_route():
    """La voix neuronale lâche au milieu d'une réponse : la suite part par Edge, sans trou ni répétition."""
    faux = FauxNeural({})
    faux.limite = 1
    sp = _speaker(_cfg(), faux)
    feed = voice.SentenceFeed()
    for chunk in ("Première phrase assez longue pour partir. ", "Deuxième phrase, toujours là. ",
                  "Troisième phrase pour finir."):
        feed.feed(chunk)
    feed.close()
    dites = sp.say_stream(feed)
    assert dites == 3, dites
    assert len(sp.jouees) == 3
    assert len(faux.dites) == 1 and len(sp.edge_dites) == 2    # la 1re par la voix locale, la suite par Edge


# --------------------------------------------------------------------------- client du serveur
def test_client_cache_et_fichier():
    http = FauxHttp()
    nv = NeuralVoice(_cfg(), http=http, ressources=FauxRessources())
    nv.pret = True
    p1, tmp1 = nv.clip("C'est fait, JB.")
    assert os.path.getsize(p1) > 100 and not tmp1
    assert ("POST", "/dire", "C'est fait, Jibé.") in http.appels     # prononciation retouchée
    n = len([a for a in http.appels if a[1] == "/dire"])
    p2, _ = nv.clip("C'est fait, JB.")
    assert p2 == p1 and len([a for a in http.appels if a[1] == "/dire"]) == n    # phrase courte : cache
    long = "Voici une phrase nettement plus longue que soixante caractères, donc jamais gardée en cache."
    p3, tmp3 = nv.clip(long)
    assert tmp3 and os.path.exists(p3)
    os.remove(p3)


def test_client_pas_pret_ou_absent():
    nv = NeuralVoice(_cfg(), http=FauxHttp(pret=False), ressources=FauxRessources())
    try:
        nv.clip("Bonjour")
        raise AssertionError("aurait dû lever")
    except NeuralIndisponible as e:
        assert "absent" in str(e) or "chargement" in str(e)


def test_client_panne_serveur():
    nv = NeuralVoice(_cfg(), http=FauxHttp(panne=True), ressources=FauxRessources())
    nv.pret = True
    try:
        nv.clip("Une phrase qui ne passera pas car le serveur est tombé entre-temps, hélas.")
        raise AssertionError("aurait dû lever")
    except NeuralIndisponible:
        pass
    assert nv.pret is False                          # l'état sera revérifié à la phrase suivante


def test_carte_rendue_a_comfyui():
    http, res = FauxHttp(), FauxRessources(en_cours=1, libre=600)
    nv = NeuralVoice(_cfg(tts_neural_moteur="chatterbox"), http=http, ressources=res)
    nv.pret = True
    try:
        nv.clip("Bonjour")
        raise AssertionError("aurait dû lever : la carte est à ComfyUI")
    except NeuralIndisponible as e:
        assert "ComfyUI" in str(e)
    assert ("POST", "/liberer", None) in http.appels and nv.libere
    res.en_cours = 0
    nv._vu = 0
    nv.partage()
    time.sleep(0.1)
    assert not nv.libere and ("POST", "/reprendre", None) in http.appels


def test_pocket_continue_sur_processeur():
    http, res = FauxHttp(), FauxRessources(en_cours=1, libre=600)
    nv = NeuralVoice(_cfg(tts_neural_moteur="pocket"), http=http, ressources=res)
    nv.pret = True
    p, _ = nv.clip("Bonjour")                        # Pocket passe sur le processeur et continue de parler
    assert os.path.exists(p) and nv.libere


def test_place_suffisante_on_ne_touche_a_rien():
    http = FauxHttp()
    nv = NeuralVoice(_cfg(), http=http, ressources=FauxRessources(en_cours=1, libre=5000))
    nv.pret = True
    nv.clip("Bonjour")
    assert ("POST", "/liberer", None) not in http.appels and not nv.libere


def test_sur_processeur_jamais_de_conflit():
    """Réglage par défaut (processeur) : la voix ne touche jamais à la carte, même si ComfyUI génère."""
    http = FauxHttp()
    nv = NeuralVoice(_cfg(tts_neural_device="cpu"), http=http, ressources=FauxRessources(en_cours=1, libre=100))
    nv.pret = True
    nv.clip("Bonjour")
    assert ("POST", "/liberer", None) not in http.appels and not nv.libere
    d = cfgmod.load_config()["voix"]
    assert d["tts_neural_device"] == "cpu" and d["tts_neural_voix"] == "estelle"


# --------------------------------------------------------------------------- serveur (sans modèle)
def test_serveur_wav_et_parent():
    import argparse
    from jarvis import tts_serveur
    import numpy as np
    a = argparse.Namespace(moteur="pocket", voix="fantine", device="cpu", langue="french_24l",
                           exageration=0.7, cfg=0.4)
    m = tts_serveur.Moteur(a)
    try:
        m.wav("x")
        raise AssertionError("aurait dû lever : pas prêt")
    except RuntimeError:
        pass
    m.pret, m.model, m.sr = True, object(), 24000
    m.synth = lambda t: np.linspace(-1.2, 1.2, 4800).astype(np.float32)
    data = m.wav("Bonjour")
    with wave.open(io.BytesIO(data)) as w:
        assert w.getframerate() == 24000 and w.getnframes() == 4800 and w.getsampwidth() == 2
    assert tts_serveur.parent_vivant(os.getpid()) and tts_serveur.parent_vivant(0)


if __name__ == "__main__":
    ok = ko = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                ok += 1
                print("ok ", name)
            except Exception as e:
                import traceback
                ko += 1
                print("ECHEC", name, type(e).__name__, str(e)[:300])
                traceback.print_exc(limit=3)
    print(f"{ok} ok, {ko} échec(s)")
    sys.exit(1 if ko else 0)
