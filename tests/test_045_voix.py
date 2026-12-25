"""Jarvis 0.45, lot « voix » : à qui parle-t-il, demandes d'un mot, attentes supprimées, bruit de fond, interruption,
oui / non naturels, mise en veille, voix de secours, délai ressenti. Lancer : python tests/test_045_voix.py"""
import asyncio
import collections
import io
import json
import queue
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from jarvis import config as C  # noqa: E402

C.DATA = Path(tempfile.mkdtemp(prefix="jarvis-voix-"))

import numpy as np  # noqa: E402

import banc_ecoute as banc  # noqa: E402
from jarvis import adresse, chrono, core as coremod, ecoute, voice  # noqa: E402
from jarvis.voice import FRAME, SR, BargeIn, EndDetector, Listener, Speaker, find_wake, follow_up, spot_cut  # noqa: E402

CFG = C.load_config()
METEO = banc.METEO
FORT, CALME = np.full(FRAME, 3000, "int16"), np.zeros(FRAME, "int16")


def bruit(niveau):
    return (np.random.default_rng(0).standard_normal(FRAME) * niveau).astype("int16")


def ecouteur(trames=(), **cfg):
    l = banc._ecouteur(**cfg)
    l._flush = lambda: None
    l._fin_parole = 0.0
    for t in trames:
        l.q.put(t)
    return l


# --------------------------------------------------------------------------- à qui parle-t-il
def test_ordres_sans_jarvis():
    for depuis in (3.0, 10.0):
        refuses = [t for t, d in banc.ORDRES if not adresse.pour_elle(t, d or "C'est fait.", depuis, (), CFG)[0]]
        assert len(refuses) <= 13, refuses                          # 69 à 75 refusés sur 105 avant la 0.45
    for t in ("Plus fort.", "Il est quelle heure", "Capture d'écran.", "Verrouille le PC.", "Trie mes téléchargements.",
              "Rédige un mail à mon assureur.", "Prépare un devis pour monsieur Martin.", "Va sur YouTube.", "Regarde mes mails."):
        assert adresse.pour_elle(t, "", None, (), CFG)[0], t


def test_la_piece_reste_dehors():
    for depuis in (3.0, 10.0):
        pris = [t for t in banc.PIECE if adresse.pour_elle(t, METEO, depuis, banc.TIERS, CFG)[0]]
        avant = [t for t in banc.PIECE if voice.adressee(t, METEO, depuis, banc.TIERS)[0]]
        assert len(pris) <= 10 and len(pris) < len(avant) / 2, pris
    for t in ("Mets ton manteau.", "Range ta chambre.", "Va te coucher.", "Tu as fini tes devoirs ?", "Il est où le doudou ?",
              "Passe-moi le sel.", "On mange dans dix minutes.", "C'est bon, j'arrive.", "tourne", "Il pleut.", "Encore !",
              "Je te rappelle plus tard."):
        assert not adresse.pour_elle(t, METEO, 3.0, (), CFG)[0], t
    # un prénom de la maison : toujours refusé, même avec un verbe d'action ; « Jarvis » passe toujours
    assert not adresse.pour_elle("Léa, ouvre la fenêtre", "", 2.0, ["Léa"], CFG)[0]
    assert not adresse.pour_elle("Mets la musique pour Léa", "", 2.0, ["Léa"], CFG)[0]
    assert adresse.pour_elle("Jarvis, mets la musique pour Léa", "", 2.0, ["Léa"], CFG)[0]
    assert not adresse.pour_elle("Il a parlé de Jarvis hier soir.", "", 60.0, (), CFG)[0]


def test_suite_courte_seulement_dans_la_foulee():
    for t in ("Et à Marseille ?", "La deuxième.", "Pas celui-là.", "Plus court.", "En français."):
        assert adresse.pour_elle(t, METEO, 9.0, (), CFG)[0], t
        assert not adresse.pour_elle(t, METEO, 60.0, (), CFG)[0], t
    assert adresse.pour_elle("Trop cher.", "Le billet coûte 89 euros.", 3.0, (), CFG)[0]
    assert not adresse.pour_elle("Trop cher.", "Le billet coûte 89 euros.", 12.0, (), CFG)[0]


def test_un_mot_en_conversation():
    l = ecouteur()
    l._fin_parole = 0.0

    def dit(mot, derniere):
        coremod.DERNIERE.update(texte=derniere, t=time.monotonic() - 2)
        l.whisper = banc._Whisper(mot)
        return l.transcribe(np.zeros(SR, "float32"), True)
    for mot in ("Développe.", "Copie.", "Pause.", "Mute."):
        assert dit(mot, "C'est fait.") == mot, mot
    assert dit("Marseille.", "C'est fait.") == "" and dit("Marseille.", "Quelle ville ?") == "Marseille."
    assert dit("tourne", "C'est fait.") == ""


# --------------------------------------------------------------------------- « Jarvis, pause », « ouvre Chrome, Jarvis »
def test_demande_d_un_mot():
    assert find_wake("Jarvis, pause.") == (True, "pause.") and find_wake("Jarvis météo") == (True, "météo")
    assert find_wake("Jarvis.") == (True, "") and find_wake("Jarvis, euh...") == (True, "") and find_wake("J'ai revis ce...") == (True, "")
    assert not find_wake("il a parlé de Jarvis hier soir", partout=True)[0]
    assert find_wake("bon alors Jarvis ouvre le dossier images", partout=True) == (True, "ouvre le dossier images")


def test_nom_en_fin_de_phrase():
    assert voice.demande_avant("Ouvre mes téléchargements, Jarvis.", CFG) == "Ouvre mes téléchargements"
    assert voice.demande_avant("Et voilà pour la météo. Ouvre Chrome, Jarvis !", CFG) == "Ouvre Chrome"
    assert voice.demande_avant("Quelle heure il est, Jarvis ?", CFG) == "Quelle heure il est"
    for t in ("Il a parlé de Jarvis", "Elle s'appelle Jarvis", "Bonjour Jarvis", "Mets ton manteau, Jarvis", "Jarvis"):
        assert voice.demande_avant(t, CFG) == "", t
    l = ecouteur()
    annonces = []
    l.on_wake = annonces.append
    l.quick_text = lambda a: "Ouvre Chrome, Jarvis."
    assert l.spot_wake(np.zeros(SR, "float32")) == (True, "Ouvre Chrome") and annonces == ["suite"]


def test_bip_et_une_seule_transcription():
    """Sur la carte : le grand modèle une seule fois ; bip (« mot ») seulement si « Jarvis » est dit seul."""
    l, faits, annonces = ecouteur(), [], []
    l.on_wake = annonces.append
    l.quick_text = lambda a: faits.append("base") or "Jarvis."
    l.transcribe = lambda a, strict=False, hotwords=None: faits.append("grand") or "Jarvis, ouvre Chrome."
    assert l.spot_wake(np.zeros(SR * 2, "float32")) == (True, "ouvre Chrome.")
    assert faits == ["grand"] and annonces == ["suite"]
    assert l.spot_wake(np.zeros(SR, "float32")) == (True, "") and annonces == ["suite", "mot"] and faits == ["grand", "base"]
    assert l.spot_wake(np.zeros(SR * 2, "float32"), "Jarvis, pause.") == (True, "pause.") and len(faits) == 2


def test_hey_jarvis_suivi_d_une_demande():
    l, annonces = ecouteur([FORT] * 6), []
    l.on_wake = annonces.append
    assert l._woken("mot") == "mot" and annonces == ["suite"] and l.q.qsize() == 6      # trames remises, dans l'ordre
    l = ecouteur([CALME] * 6)
    l.on_wake = annonces.append
    l._woken("mot")
    assert annonces[-1] == "mot"


# --------------------------------------------------------------------------- attentes
def test_suite_apres_le_reveil():
    def rendu(pending, trames, suite="", depuis=0.7):
        l = ecouteur(trames)
        l.last = {"t_fin": time.monotonic() - depuis + 0.6, "fin": 0.6, "parole": 2.0}
        l.pending = pending
        l.transcribe = lambda a, strict=False, hotwords=None: suite
        t0 = time.monotonic()
        return l.listen(), time.monotonic() - t0, l
    texte, duree, l = rendu("ouvre Chrome", [])
    assert texte == "ouvre Chrome" and duree < 0.2 and not l._keep and l.last["parole"] == 2.0      # ordre complet : rien à attendre
    texte, duree, _ = rendu("quelle est la capitale du Pérou ?", [])
    assert duree < 0.2
    # hésitation : la suite, dite pendant la reconnaissance, est déjà dans la file
    texte, _, l = rendu("cherche un hôtel.", [CALME] * 3 + [FORT] * 13 + [CALME] * 20, "À Lyon pour samedi.")
    assert texte == "cherche un hôtel à Lyon pour samedi." and l.last["reprises"] == 1
    texte, _, _ = rendu("envoie un mail à Paul et", [CALME] * 9 + [FORT] * 13 + [CALME] * 20, "Dis-lui que j'arrive.")
    assert texte == "envoie un mail à Paul et dis-lui que j'arrive."
    texte, _, l = rendu("raconte une histoire", [FORT] * 3 + [CALME] * 20, "")          # le bip, une chaise
    assert texte == "raconte une histoire" and l.last["parole"] == 2.0


def test_transcription_anticipee():
    vus = []
    a = ecoute.Avance(lambda audio: vus.append(len(audio)) or "ouvre Chrome", threaded=False)
    parle = [FORT] * 12
    assert a.lancer(parle + [CALME] * 3) and not a.lancer(parle + [CALME] * 4)      # une seule à la fois
    assert a.prendre(19, 0.56) == "ouvre Chrome" and a.prendre(19, 0.56) is None
    a.debut()
    a.lancer(parle + [CALME] * 3)
    a.jeter()                                               # il reprend la parole
    assert a.prendre(30, 0.56) is None and a.jetees == 1
    a.lancer(parle + [CALME] * 3)
    assert a.prendre(27, 0.4) is None                       # fin de mot dite tout bas : le calcul ne couvre pas tout
    casse = ecoute.Avance(lambda audio: 1 / 0, threaded=False)
    casse.lancer(parle)
    assert casse.prendre(12, 1.0) is None                   # raté : transcription normale
    # dans la vraie écoute : une transcription, lancée avant la fin de la phrase
    l = ecouteur([CALME] * 3 + [FORT] * 13 + [CALME] * 20)
    tailles = []
    l.transcribe = lambda a, strict=False, hotwords=None: tailles.append(len(a)) or "Ouvre Chrome."
    assert l.listen(strict=True) == "Ouvre Chrome." and len(tailles) == 1 and l.last["anticipee"]
    l = ecouteur([CALME] * 3 + [FORT] * 13 + [CALME] * 20, transcription_anticipee=False)
    l.transcribe = lambda a, strict=False, hotwords=None: "Ouvre Chrome."
    assert l.listen(strict=True) == "Ouvre Chrome." and "anticipee" not in l.last


def test_phrase_en_suspens():
    for t in ("Baisse le son", "Quel âge il a", "Tu en as", "Joue du son"):
        assert not ecoute.unfinished(t), t
    for t in ("Envoie un mail à Paul et", "Je voudrais savoir si elle", "J'aimerais bien que nous"):
        assert ecoute.unfinished(t), t


# --------------------------------------------------------------------------- bruit de fond
def test_bruit_constant_en_veille():
    """Un ventilateur au-dessus du seuil pendant 60 s : aucune transcription, et « Jarvis » entendu aussitôt après."""
    fond, faits = bruit(250), []
    trames = [fond] * 750 + [FORT] * 20 + [fond] * 40
    l = ecouteur(trames)
    l.transcribe = lambda a, strict=False, hotwords=None: faits.append(len(a) / SR) or "Jarvis, ouvre Chrome."
    l.quick_text = lambda a: faits.append(len(a) / SR) or "Jarvis."
    assert l.wait_for_wake() == "mot" and l.pending == "ouvre Chrome."
    lues = len(trames) - l.q.qsize()
    assert len(faits) == 1 and (lues - 770) * FRAME / SR <= 0.9, (faits, lues)
    assert l._seuil() <= voice.SEUIL_MAX                    # elle ne devient pas sourde de loin
    l.noise = 400.0
    assert l._seuil() == 350.0
    l.vad = None
    assert l._seuil() == 1600.0                             # sans détecteur de voix : comme avant


def test_bruit_sans_parole_ne_bloque_pas():
    l = ecouteur([bruit(400)] * 2000)
    t0 = time.monotonic()
    assert l.record(start_timeout=0.01) is None and time.monotonic() - t0 < 5
    l = ecouteur([CALME] * 4 + [FORT] * 50 + [bruit(250)] * 1600)   # dictée dans le bruit : 120 s bloquées avant
    assert len(l.record(start_timeout=5, max_seconds=120, silence=2.5)) / SR < 9


def test_longue_explication_possible():
    l = ecouteur([CALME] * 3 + [FORT] * 1000 + [CALME] * 60)        # 80 s d'affilée
    assert len(l.record()) / SR > 78 and CFG["voix"]["duree_max"] >= 300


def test_tele_en_conversation_ouverte():
    """Sans mot de réveil, 20 s de parole qui n'est pas pour elle ne tiennent pas le micro 300 s."""
    tele = ("Le président a annoncé une nouvelle réforme ce matin devant les élus de la région, une mesure attendue "
            "depuis des mois par les syndicats et les entreprises du secteur")
    for texte, garde in ((tele, False), ("Alors voilà je voudrais que tu cherches pour moi une maison en Normandie, avec un "
                                         "jardin assez grand pour les enfants et pas trop loin de la mer si possible", True)):
        l = ecouteur([CALME] * 3 + [FORT] * 700 + [CALME] * 60)
        l.live = types.SimpleNamespace(start=lambda: None, stop=lambda: None, feed=lambda *a: None, last=texte, prefix="", off=False)
        l._strict = True
        audio = l.record()
        assert (audio is not None) is garde, texte[:40]


# --------------------------------------------------------------------------- interruption
def test_coupure_garde_les_ordres():
    dit = "Il fera douze degrés"
    for phrase, reste in (("Annule le rendez-vous de demain.",) * 2, ("Arrête la musique.",) * 2, ("Moins fort.",) * 2,
                          ("Non, arrête Spotify.", "arrête Spotify."), ("Et à Marseille ?",) * 2,
                          ("Attends, cherche plutôt un train.", "cherche plutôt un train."), ("Attends, je réfléchis.", ""),
                          ("Pause.", ""), ("Merci beaucoup.", ""), ("Arrête la recherche.", ""), ("Arrête là.", ""),
                          ("Arrête, la météo de Caen.", "la météo de Caen."), ("Mais non, à Marseille.", "à Marseille.")):
        assert follow_up(phrase, dit) == reste, (phrase, follow_up(phrase, dit))
    assert spot_cut("Attends.", dit) == "tais" and spot_cut("Moins fort !", dit) == "tais" and spot_cut("merci", dit) == "tais"
    assert spot_cut("Merci papa.", dit) is None                                 # à quelqu'un d'autre
    assert spot_cut("Attends.", dit, parle=False) is None and spot_cut("Stop.", dit, parle=False) == "stop"     # elle réfléchit
    assert spot_cut("Attends.", dit, loud=False) is None and spot_cut("je t'attends demain", dit) is None


def test_interruption_par_une_phrase():
    dit = "Il fera douze degrés demain à Lyon."
    assert adresse.interrompt("Non, à Marseille plutôt", dit, CFG) and adresse.interrompt("Ouvre plutôt Chrome", dit, CFG)
    for t in ("il fera douze degrés demain", "fera deux degrés à lion", "on mange bientôt les pâtes", "Mets ton manteau", "Chrome"):
        assert not adresse.interrompt(t, dit, CFG), t
    entendu, coupes = ["plutôt à Marseille ce week-end"], []

    def guetteur(**cfg):
        coupes.clear()
        b = BargeIn(cfg, lambda a: entendu[0], lambda k, t, f: coupes.append((k, t)), said=lambda: dit, threaded=False,
                    phrase=lambda t: adresse.interrompt(t, dit, CFG))
        for _ in range(20):
            b.feed(FORT, 900.0, True, 100.0)                # elle parle seule
        return b
    b = guetteur()
    assert not coupes                                       # pas plus fort que l'écho
    for _ in range(6):
        b.feed(FORT, 4000.0, True, 100.0)
    vues = len(coupes)
    for _ in range(6):
        b.feed(FORT, 4000.0, True, 100.0)
    assert vues <= 1 and coupes and coupes[0][0] == "tais"  # comprise deux fois de suite
    b = guetteur(coupure_phrase=False)
    for _ in range(20):
        b.feed(FORT, 4000.0, True, 100.0)
    assert not coupes                                       # réglage


def test_dit_pendant_qu_elle_reflechit():
    l = ecouteur()
    l.garde = collections.deque(maxlen=300)
    l.cut, l.watch, l.on_level = None, True, None
    l.barge = types.SimpleNamespace(feed=lambda *a: None)
    for t in [FORT] * 12:
        l._callback(t.reshape(-1, 1), FRAME, None, None)
    assert l.q.empty() and len(l.garde) == 12
    l.whisper = banc._Whisper("À Lyon pour samedi.")
    assert l.reprise() == "À Lyon pour samedi." and not l.garde and l.last == {}
    l.garde.extend([FORT] * 12)
    l.whisper = banc._Whisper("On mange quoi ce soir ?")
    assert l.reprise() == ""                                # la pièce
    l.whisper = None                                        # pas de parole : rien n'est transcrit
    l.garde.extend([CALME] * 40)
    assert l.reprise() == ""
    l.garde.extend([bruit(400)] * 40)
    assert l.reprise() == ""


# --------------------------------------------------------------------------- oui, non, veille
def test_oui_non_naturels():
    for t in ("oui", "carrément", "envoie", "parfait", "vas-y", "c'est bon", "allez vas-y", "pas de souci", "Exactement.",
              "oui supprime-le", "bien sûr", "fais-le"):
        assert adresse.accord(t) is True, t
    for t in ("non", "surtout pas", "bien sûr que non", "envoie pas", "ne l'envoie pas", "laisse tomber", "pas maintenant",
              "absolument pas", "annule"):
        assert adresse.accord(t) is False, t
    for t in ("Oui envoie, surtout pas demain", "oui mais change l'objet", "envoie-le plutôt à Marie", "euh", "", "attends",
              "oui, enfin non", "je sais pas", "il est parfait ton dessin"):
        assert adresse.accord(t) is None, t                 # pas clair : la question est reposée, rien ne part


def test_confirmation_a_la_voix():
    from jarvis.__main__ import VoiceChannel
    reponses, dites = [], []
    oreille = types.SimpleNamespace(listen=lambda start_timeout=8: reponses.pop(0))
    cœur = types.SimpleNamespace(config={"assistant": {"nom": "Jarvis"}}, emit=lambda *a: None)
    v = VoiceChannel(cœur, types.SimpleNamespace(say=dites.append), oreille, lambda *a: None)
    vrai, sys.stdout = sys.stdout, io.StringIO()
    try:
        for lu, attendu in ((["Carrément"], True), (["Surtout pas"], False), (["Oui, surtout pas demain", "oui"], True),
                            (["euh", ""], False)):
            reponses[:] = lu
            assert v.confirm("J'envoie ?") is attendu, lu
    finally:
        sys.stdout = vrai


def test_mise_en_veille_naturelle():
    for t in ("merci", "Merci beaucoup.", "ok merci", "c'est bon merci", "laisse tomber", "bonne nuit", "mets-toi en veille",
              "merci Jarvis", "super, merci", "c'est tout", "stop"):
        assert adresse.veille(t), t
        assert adresse.pour_elle(t, METEO, 10.0, (), CFG)[0], t
    for t in ("merci de fermer Chrome", "mets le PC en veille", "laisse la fenêtre ouverte", "c'est tout ce que tu as trouvé",
              "rien ne marche", "bonne nuit Léa", "merci mon chéri", "ok", "d'accord", "c'est bon"):
        assert not adresse.veille(t), t


# --------------------------------------------------------------------------- voix de secours
class _FauxEdge(types.ModuleType):
    def __init__(self, premier=0.0, erreur=None):
        super().__init__("edge_tts")
        self.appels = 0
        module = self

        class Communicate:
            def __init__(self, text, voice, rate="+0%"):
                module.appels += 1

            async def stream(self):
                if erreur:
                    raise erreur
                await asyncio.sleep(premier)
                yield {"type": "audio", "data": b"x" * 900}
                yield {"type": "SentenceBoundary"}
        self.Communicate = Communicate


def _haut_parleur(edge, piper=True):
    sys.modules["edge_tts"] = edge
    sp = Speaker({"tts": "edge", "tts_voix": "fr-FR-VivienneMultilingualNeural", "tts_vitesse": "+8%"})
    sp.piper_pret = lambda: piper
    sp._piper_clip = lambda text: ("piper.wav", False)
    return sp


def test_disjoncteur_edge():
    ancien, lent = sys.modules.get("edge_tts"), voice.EDGE_LENT
    vrai, sys.stdout = sys.stdout, io.StringIO()
    longue = "Une phrase assez longue pour ne pas être gardée dans le cache des accusés."
    try:
        edge = _FauxEdge()
        sp = _haut_parleur(edge)
        path, temporaire = sp._clip(longue)
        assert temporaire and Path(path).stat().st_size == 900 and edge.appels == 1
        court, temporaire = sp._clip("C'est fait.")
        assert not temporaire and sp._clip("C'est fait.")[0] == court and edge.appels == 2       # gardé
        # en panne : une seule tentative, puis Piper sans réessayer ; les accusés déjà dits gardent la voix de JB
        panne = _FauxEdge(erreur=OSError("plus de réseau"))
        sp = _haut_parleur(panne)
        assert sp._clip(longue)[0] == "piper.wav" and sp._clip(longue)[0] == "piper.wav" and panne.appels == 1
        assert sp._clip("C'est fait.")[0] == court and sp._engine() == "edge"
        sp._edge_repos = time.monotonic() - 1               # 5 minutes plus tard : on réessaie
        sp._clip(longue)
        assert panne.appels == 2
        # trop lent à donner le premier son : pareil
        voice.EDGE_LENT = 0.1
        mou = _FauxEdge(premier=3.0)
        sp = _haut_parleur(mou)
        t0 = time.monotonic()
        assert sp._clip(longue)[0] == "piper.wav" and time.monotonic() - t0 < 1.0
        # sans Piper : voix Windows, sans reperdre l'attente à chaque phrase
        sp = _haut_parleur(panne, piper=False)
        dites = []
        sp._sapi_say = dites.append
        n = panne.appels
        sp.say(longue), sp.say(longue)
        assert dites == [longue, longue] and panne.appels == n + 1
    finally:
        sys.stdout, voice.EDGE_LENT = vrai, lent
        sys.modules.pop("edge_tts", None)
        if ancien is not None:
            sys.modules["edge_tts"] = ancien


def test_accuses_prepares():
    ancien = sys.modules.get("edge_tts")
    try:
        edge = _FauxEdge()
        sp = _haut_parleur(edge)
        sp.cfg["tts_vitesse"] = "+9%"                       # autre vitesse : autre cache
        sp.preparer_accuses(attente=0).join(10)
        assert edge.appels == len(voice.ACCUSES) and all(sp._son_pret(sp._cache_edge(p)) for p in voice.ACCUSES)
        sp.preparer_accuses(attente=0).join(10)
        assert edge.appels == len(voice.ACCUSES)            # déjà prêts
        sp.cfg["tts"] = "sapi"
        assert sp.preparer_accuses(attente=0) is None
    finally:
        sys.modules.pop("edge_tts", None)
        if ancien is not None:
            sys.modules["edge_tts"] = ancien


# --------------------------------------------------------------------------- délai ressenti, passages douteux, boucle
def test_delai_ressenti():
    now = time.monotonic()
    c = chrono.begin({"t_fin": now - 0.5, "fin": 0.6, "transcription": 0.4, "parole": 2.0})
    c.texte = "ouvre Chrome"
    c.voix_debut = now + 1.0
    assert abs(c.ressenti() - 2.1) < 0.01
    ligne = chrono.finish(write=lambda l: None)
    assert "délai ressenti 2.10 s" in ligne and "premiers mots à" in ligne
    fichier = C.DATA / "journal-ordres.jsonl"
    for _ in range(60):
        if fichier.exists() and fichier.read_text(encoding="utf-8").strip():
            break
        time.sleep(0.1)
    assert json.loads(fichier.read_text(encoding="utf-8").splitlines()[-1])["ressenti_s"] == 2.1
    c = chrono.Chrono({})                                   # demande tapée au clavier
    c.premier_son()
    assert c.ressenti() is None and "ressenti" not in c.ligne()


def test_passage_douteux_garde():
    seg = lambda t, p: types.SimpleNamespace(text=t, no_speech_prob=0.02, avg_logprob=p, compression_ratio=1.0)  # noqa: E731
    l = ecouteur()
    vrai, sys.stdout = sys.stdout, io.StringIO()
    try:
        l.whisper = types.SimpleNamespace(transcribe=lambda a, **k: ([seg("Envoie le devis à Paul,", -0.4), seg("mais pas la facture.", -0.8)], None))
        assert l.transcribe(np.zeros(SR * 2, "float32"), True) == "Envoie le devis à Paul, mais pas la facture."
        assert "peu sûr" in sys.stdout.getvalue()
    finally:
        sys.stdout = vrai
    l.whisper = types.SimpleNamespace(transcribe=lambda a, **k: ([seg("charabia de la pièce", -0.8)], None))
    assert l.transcribe(np.zeros(SR * 2, "float32"), True) == ""


def _boucle(ouies, gardes=(), coupes=(), tiers=()):
    """run_voice de bout en bout, sans micro. Renvoie les demandes parties au cerveau. ouies : ce que listen entend ;
    gardes : dit pendant chaque réponse ; coupes : coupure après chaque demande ("" = aucune)."""
    from jarvis import __main__ as app
    bips, demandes, ouies, gardes, coupes = [], [], list(ouies), list(gardes), list(coupes)

    class Oreille:
        def __init__(self, cfg, speaker):
            self.cancel, self.last, self.cut, self.barge, self.watch, self.tours = threading.Event(), {}, None, None, False, 0

        def wait_for_wake(self):
            self.tours += 1
            if self.tours > 1:
                raise KeyboardInterrupt
            self.on_wake("suite")
            assert not bips
            self.on_wake("mot")
            assert bips == [880]

        def listen(self, start_timeout=6.0, strict=False):
            return ouies.pop(0)

        def reprise(self):
            return gardes.pop(0) if gardes else ""

        def take_cut(self):
            kind = coupes.pop(0) if coupes else ""
            return {"kind": kind, "text": "", "said": "Il fera beau", "t": 0.0} if kind else None

        hold = _on_hotkey = close = lambda self, *a: None

    class Bouche:
        def __init__(self, cfg):
            self.speaking, self.stop = threading.Event(), threading.Event()

        def say(self, text):
            pass

    class Coeur:
        default, interrupted = None, False
        config = {"assistant": {"nom": "Jarvis", "appellation": "JB"}, "voix": {"flux": False, "phrases_max": 0, "noms_tiers": list(tiers)}}

        def emit(self, *a):
            pass

        def ask(self, text, channel=None, stream=None):
            demandes.append(text)
            return "Voilà."
    garde = (voice.Listener, voice.Speaker, voice.beep, app.announce_missed)
    voice.Listener, voice.Speaker, voice.beep, app.announce_missed = Oreille, Bouche, lambda f=0, ms=0: bips.append(f), lambda c: None
    vrai, sys.stdout = sys.stdout, io.StringIO()
    try:
        app.run_voice(Coeur(), threading.Event())
    finally:
        sys.stdout = vrai
        voice.Listener, voice.Speaker, voice.beep, app.announce_missed = garde
    assert not ouies
    return demandes


def test_boucle_reprise_et_bip():
    """La boucle vocale : bip seulement si « Jarvis » est seul ; ce qui est dit pendant la réflexion devient la
    demande suivante ; « merci beaucoup » ramène à la veille."""
    assert _boucle(["cherche un hôtel", "merci beaucoup"], ["À Lyon pour samedi."]) == ["cherche un hôtel", "À Lyon pour samedi."]


def test_boucle_repetition_et_coupure():
    # répété par impatience : une seule fois ; « plus fort » répété : deux fois
    assert _boucle(["Envoie le mail à Paul", "merci"], ["Envoie le mail à Paul !"]) == ["Envoie le mail à Paul"]
    assert _boucle(["plus fort", "merci"], ["Plus fort !"]) == ["plus fort", "Plus fort !"]
    # il la coupe pour parler à quelqu'un d'autre : rien ne part ; pour la corriger : la correction part
    for dit in ("Attends, mets ton manteau.", "Non Hugo, arrête de taper."):
        assert _boucle(["la météo", dit, "merci"], coupes=["tais"], tiers=["Hugo"]) == ["la météo"], dit
    assert _boucle(["la météo", "Non, à Marseille.", "merci"], coupes=["tais"]) == ["la météo", "à Marseille."]


# --------------------------------------------------------------------------- relecture : défauts trouvés en attaquant le lot
CONTRE_PIECE = ("Ferme les yeux.", "Ouvre la bouche.", "Écoute ta mère.", "Fais dodo.", "Mange ta soupe.", "T'as vu mes lunettes ?",
                "Tu peux me passer la télécommande ?", "Baisse le son de la télé, Hugo !", "Il est quelle heure maman ?",
                "Et maintenant, la météo.", "Pour Hugo c'est non.", "Dis merci à la dame.", "Non mais arrête, tu me fais mal !",
                "Je t'aime.", "Tu dors ?", "Merci papa.", "On va chez mamie dimanche ?", "Éteins la lumière de ta chambre.")
CONTRE_ORDRES = ("Selon toi, c'est une bonne idée ?", "Tu descends la page ?", "Tu joues du jazz ?", "Affiche ça sur mon grand écran.",
                 "Je te rappelle que j'ai dit plus court.", "Rappelle-moi d'appeler ma belle-mère.", "Cherche une crème pour mon bébé.",
                 "Montre ta dernière réponse.", "Prends la main sur le PC.", "Rappelle-moi d'appeler papa.",
                 "Fais un tableau des chaussures en stock.", "Donne-moi la météo pour la table de dimanche.")


def test_filtre_phrases_adverses():
    for depuis in (3.0, 10.0):
        for t in CONTRE_ORDRES:
            assert adresse.pour_elle(t, "C'est fait.", depuis, (), CFG)[0], (t, depuis)
        for t in CONTRE_PIECE:                              # sans aucun prénom réglé dans voix.noms_tiers
            if t != "Pour Hugo c'est non." or depuis > 8:
                assert not adresse.pour_elle(t, METEO, depuis, (), CFG)[0], (t, depuis)
    for t in ("À quelle température cuire la viande ?", "Comment enlever une tache sur le canapé ?", "Une question pour toi."):
        assert adresse.pour_elle(t, "C'est fait.", 3.0, (), CFG)[0], t
    for t in ("C'est pas ce que j'ai demandé.", "Tu t'es trompée.", "J'ai pas compris.", "Va dans Téléchargements."):
        assert adresse.pour_elle(t, "C'est fait.", 10.0, (), CFG)[0], t
    q = "Qu'est-ce que j'ajoute à la liste ?"               # elle vient de demander : « le pain » est la réponse
    for t in ("Le pain.", "Le sel et le poivre.", "Vendredi soir."):
        assert adresse.pour_elle(t, q, 3.0, (), CFG)[0], t
    assert not adresse.pour_elle("Le pain.", "C'est fait.", 3.0, (), CFG)[0]
    assert not adresse.pour_elle("Hugo, le pain !", q, 3.0, ("Hugo",), CFG)[0]
    assert not adresse.pour_elle("Vendredi soir.", "C'est fait.", 10.0, (), CFG)[0]     # rien ne parlait de date


def test_accord_jamais_sur_un_pas():
    """Un envoi ou une suppression ne part pas sur « pas d'accord », ni sur un oui dit à quelqu'un d'autre."""
    for t in ("pas d'accord", "Je suis pas d'accord.", "ça marche pas", "vas-y pas", "pas ok", "confirme pas", "carrément pas", "ça roule pas",
              "l'envoie pas", "fais-le pas", "c'est pas bon", "évite", "supprime rien", "je préfère pas"):
        assert adresse.accord(t) is False, t
    for t in ("dis oui à papa", "moi j'ai dit oui à maman", "oui allô ? c'est qui", "d'accord avec toi c'est une mauvaise idée",
              "il est pas là vas-y", "je veux bien que tu annules", "euh oui je crois", "ok attends", "tu m'as pas dit oui", "oui, non",
              "c'est parti où ?", "?", "…", "pourquoi pas", "J'ai pas compris"):
        assert adresse.accord(t) is None, t
    for t in ("Oui !", "OUI", "oui oui", "bah oui", "oui, pas de problème", "oui sans problème", "tu peux y aller", "Oui, ne t'inquiète pas.",
              "bien sûr que oui", "je confirme", "Oui, envoie le mail à Sophie s'il te plaît"):
        assert adresse.accord(t) is True, t


def test_appel_double():
    assert find_wake("Jarvis ! Jarvis !") == (True, "") and find_wake("Jarvis, Jarvis, pause") == (True, "pause")


def test_arrete_de_parler():
    for t, reste in (("Arrête de parler.", ""), ("Arrête un peu.", ""), ("Arrête un peu la musique.", "Arrête un peu la musique."),
                     ("Arrête de chercher et ouvre Chrome.", "ouvre Chrome."), ("Arrête la recherche et ouvre Chrome.", "ouvre Chrome.")):
        assert follow_up(t, "Il fera beau") == reste, (t, follow_up(t, "Il fera beau"))


def test_interruption_d_un_enfant():
    l = ecouteur()                                          # voix.noms_tiers : les prénoms de la maison
    nom = banc.TIERS[0]
    assert not l._phrase_coupe(f"Non {nom} arrête de taper") and l._phrase_coupe("Non je voulais dire Marseille")
    assert not adresse.interrompt("Attends, viens par ici, Théo !", "", CFG)


def test_parole_pendant_la_relecture():
    """Ce qu'il dit pendant que « dit pendant la réponse » est relu n'est plus perdu ; un « oui » parti avant le bip
    d'une question ne redevient pas une demande."""
    l = ecouteur()
    l.garde = collections.deque([FORT] * 12, maxlen=300)
    l.whisper = banc._Whisper("On mange quoi ce soir ?")
    assert l.reprise() == "" and l._keep
    l.garde = collections.deque([FORT] * 12, maxlen=300)
    l.whisper = banc._Whisper("À Lyon pour samedi.")
    assert l.reprise() and not l._keep
    l.garde = collections.deque([FORT] * 12, maxlen=300)
    l.record = lambda **k: None
    assert l.listen(start_timeout=0.1) == "" and not l.garde


def test_demande_repetee():
    assert adresse.meme_demande("Ouvre Chrome !", "ouvre chrome") and adresse.meme_demande("Jarvis, ouvre Chrome s'il te plaît", "Ouvre Chrome.")
    assert not adresse.meme_demande("Ouvre Firefox", "ouvre chrome") and not adresse.meme_demande("", "")


def test_long_recit_a_la_premiere_personne():
    """25 s de récit (« j'ai reçu un devis… ») sans demande encore dite : elle attend la fin."""
    recit = ("Alors j'ai reçu un devis pour ma salle de bain ce matin et je trouve que le prix est très élevé parce que mon voisin a "
             "payé deux fois moins cher pour la même chose")
    for trames, garde in ((310, True), (900, False)):
        l = ecouteur([CALME] * 3 + [FORT] * trames + [CALME] * 60)
        l.live = types.SimpleNamespace(start=lambda: None, stop=lambda: None, feed=lambda *a: None, last=recit, prefix="", off=False)
        l._strict = True
        assert (l.record() is not None) is garde, trames


def test_accuse_deja_ouvert():
    """Windows refuse de remplacer un fichier en cours de lecture : la phrase est dite quand même, Edge n'est pas puni."""
    ancien, vrai = sys.modules.get("edge_tts"), voice.os.replace
    try:
        sp = _haut_parleur(_FauxEdge())
        sp.cfg["tts_vitesse"] = "+7%"

        def refuse(*a):
            raise PermissionError(5, "Accès refusé")
        voice.os.replace = refuse
        path, temporaire = sp._clip("D'accord.")
        assert temporaire and Path(path).exists() and sp._edge_repos == 0.0
        voice.os.replace = vrai
        chemins = []
        fils = [threading.Thread(target=lambda: chemins.append(sp._clip("C'est noté.")[0])) for _ in range(6)]
        [f.start() for f in fils], [f.join() for f in fils]
        assert len(chemins) == 6 and all(Path(c).stat().st_size > 500 for c in chemins)
    finally:
        voice.os.replace = vrai
        sys.modules.pop("edge_tts", None)
        if ancien is not None:
            sys.modules["edge_tts"] = ancien


def test_transcriptions_tordues():
    """Whisper boucle parfois (« oui oui oui… » cent fois) : le jugement reste immédiat et ne lève rien."""
    tordues = ["", "?", "…", "’’'", "🙂🙂", "Œuf, naïf — ÉTÉ", "a" * 3000, "Jarvis " * 80 + "x"]
    tordues += [f"{m} " * 150 + "x" for m in ("ok", "oui", "et", "bon c'est bon", "merci", "stop", "plus", "la prochaine", "tu", "non mais")]
    t0 = time.monotonic()
    for t in tordues:
        adresse.pour_elle(t, "Il fera beau ?", 3.0, ("Hugo", ""), CFG), adresse.accord(t), adresse.veille(t), adresse.complete(t, CFG)
        adresse.interrompt(t, "x", CFG), adresse.mot_seul(t, CFG), voice.demande_avant(t, CFG), follow_up(t, "x"), spot_cut(t, "x")
    assert time.monotonic() - t0 < 5.0


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok  {name}")
            except Exception as e:
                fails += 1
                import traceback
                print(f"ECHEC {name} {type(e).__name__} {e} (l. {traceback.extract_tb(e.__traceback__)[1].lineno})")
    print(f"{fails} échec(s)" if fails else "TOUS LES TESTS PASSENT")
    sys.exit(1 if fails else 0)
