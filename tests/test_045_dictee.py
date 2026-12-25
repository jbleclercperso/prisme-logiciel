"""Jarvis 0.45 : dictée au curseur (texte, corrections à la voix, séance au micro, fenêtre visée, ordres directs).
Faux écran, faux micro, fausses fenêtres : aucun Windows nécessaire. Lancer : python tests/test_045_dictee.py"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import config as C, dictee as D, direct  # noqa: E402

S = "\u00a0"


class Ecran:
    """Un champ de texte : ce qui est vraiment affiché après frappes et retours arrière."""

    def __init__(self):
        self.t, self.panne = "", False

    def ecrire(self, x):
        if self.panne:
            raise OSError("collage refusé")
        self.t += x
        return "Texte tapé."

    def effacer(self, n):
        assert 0 < n <= len(self.t), (n, self.t)
        self.t = self.t[:-n]


def _seance(*morceaux, **kw):
    e, dit = Ecran(), []
    s = D.Dictee(e.ecrire, e.effacer, dire=dit.append, **kw)
    for m in morceaux:
        s.recevoir(m)
        assert e.t == s.texte, (m, e.t, s.texte)
    return s, e, dit


# --------------------------------------------------------------------------- texte
def test_ponctuation_parlee():
    cas = {
        "Bonjour Paul, virgule, je viens demain. Point.": "Bonjour Paul, je viens demain.",
        "Bonjour Paul virgule tu viens point d'interrogation": f"Bonjour Paul, tu viens{S}?",
        "Je viens demain point je serai là": "Je viens demain. Je serai là",
        "C'est super, point d'exclamation.": f"C'est super{S}!",
        "Voici la liste deux points des pommes point-virgule des poires": f"Voici la liste{S}: des pommes{S}; des poires",
        "Je pense points de suspension": "Je pense…",
        "Bonjour, à la ligne, je t'écris. Nouveau paragraphe. À bientôt.": "Bonjour\nJe t'écris.\n\nÀ bientôt.",
        "Je viens demain. Point à la ligne. Merci.": "Je viens demain.\nMerci.",
        "Il a dit ouvrez les guillemets oui fermez les guillemets.": f"Il a dit «{S}oui{S}».",
        "Demain, ouvrez la parenthèse, sauf pluie, fermez la parenthèse, on sort.": "Demain (sauf pluie) on sort.",
        "Puce pommes puce poires": "• pommes\n• poires",
        "Tiret pommes à la ligne tiret poires": "- pommes\n- poires",
        "Mon adresse est Jean point Dupont arobase gmail point com.": "Mon adresse est jean.dupont@gmail.com.",
        "Le site est jarvis point com.": "Le site est jarvis.com.",
        "Il fait 3 virgule 5 mètres.": "Il fait 3,5 mètres.",
    }
    for dit, attendu in cas.items():
        assert D.formater(dit)[0] == attendu, (dit, D.formater(dit)[0])


def test_mots_qui_ne_sont_pas_de_la_ponctuation():
    for t in ("C'est un point important.", "La virgule manque ici.", "Il faut mettre au point le moteur.",
              "Le point du jour est clair.", "À quel point tu l'aimes.", "Il a marqué deux points.", "On fait le point demain.",
              "La puce électronique chauffe.", "Il ferme la parenthèse.", "La ligne 12 est coupée.", "Ce tiret est trop long.",
              "Rendez-vous à la ligne de métro.", "Le nouveau paragraphe est bon.", "Un point c'est tout.",
              "La carte à puce est cassée.", "Rendez-vous à 14:30 chez M. Dupont."):
        assert D.formater(t)[0] == t, (t, D.formater(t)[0])
    assert D.formater("Tu viens ? Oui !")[0] == f"Tu viens{S}? Oui{S}!"          # espaces françaises


def test_recollage_des_morceaux():
    cas = [
        (["Je voulais te dire.", "Que je viens demain."], "Je voulais te dire que je viens demain."),
        (["Bonjour Paul.", "Virgule.", "Je viens demain.", "Point d'interrogation."], f"Bonjour Paul, je viens demain{S}?"),
        (["Bonjour Paul, virgule", "Paul Martin est là."], "Bonjour Paul, Paul Martin est là."),
        (["Je viens avec...", "Le chien."], "Je viens avec le chien."),
        (["Il pleut.", "Je reste."], "Il pleut. Je reste."),
        (["C'est un", "point important."], "C'est un point important."),
        (["Cher Paul,", "À la ligne.", "merci."], "Cher Paul\nMerci."),
    ]
    for morceaux, attendu in cas:
        s, _, _ = _seance(*morceaux)
        assert s.texte == attendu, (morceaux, s.texte)


# --------------------------------------------------------------------------- corrections
def test_corrections_a_la_voix():
    cas = [
        (["Je viens demain.", "Je suis content.", "Efface ça."], "Je viens demain."),
        (["Je viens demain, efface ça.", "Je viens jeudi."], "Je viens jeudi."),
        (["Je viens demain. Efface ça. Je viens jeudi."], "Je viens jeudi."),
        (["Un. Deux. Trois.", "Efface la dernière phrase."], "Un. Deux."),
        (["Je viens demain matin", "Efface le dernier mot"], "Je viens demain"),
        (["Je viens demain matin tôt", "efface les deux derniers mots"], "Je viens demain"),
        (["Paul est là. Je vois Paul.", "Remplace Paul par Pierre."], "Paul est là. Je vois Pierre."),
        (["Paul est là. Je vois Paul.", "Remplace Paul par Pierre partout."], "Pierre est là. Je vois Pierre."),
        (["Bonjour.", "Attention danger.", "En majuscules."], "Bonjour. ATTENTION DANGER."),
        (["Bonjour Paul.", "Efface ça.", "Annule."], "Bonjour Paul."),
        (["Bonjour Paul.", "Remplace Paul par Pierre.", "Annule."], "Bonjour Paul."),
        (["Bonjour Paul.", "Ça va ?", "Remplace Paul par Pierre.", "Efface ça."], "Bonjour Pierre."),
        (["Bonjour.", "Efface tout."], ""),
    ]
    for morceaux, attendu in cas:
        s, _, _ = _seance(*morceaux)
        assert s.texte == attendu, (morceaux, s.texte)
    s, _, dit = _seance("Bonjour Paul.", "Relis.")
    assert dit == ["Bonjour Paul."] and s.texte == "Bonjour Paul."
    s, _, dit = _seance("Bonjour Paul.", "Remplace Marie par Pierre.")
    assert "Marie" in dit[0] and s.texte == "Bonjour Paul."
    s, _, dit = _seance("Efface ça.", "Annule.")
    assert len(dit) == 2 and s.texte == ""


def test_texte_qui_ressemble_a_un_ordre():
    for t in ("J'ai fini le devis.", "Annule le rendez-vous de mardi.", "Il faut qu'il efface ça demain.",
              "Change les piles en rentrant.", "Stop au feu rouge.", "C'est la fin du mois.", "Il a arrêté la dictée hier.",
              "On remplace le moteur par un neuf.", "Écris en majuscules ton nom."):
        s, _, dit = _seance(t)
        assert s.texte == t and not s.fini and not dit, (t, s.texte, dit)


def test_fins():
    for t in ("Fin de dictée.", "Fin de la dictée", "Stop dictée.", "Stop, dictée.", "Arrête la dictée.", "Arrête de dicter",
              "J'ai fini.", "Stop.", "Jarvis, fin de dictée.", "Quitte le mode clavier"):
        s, _, _ = _seance("Bonjour.", t)
        assert s.fini and s.texte == "Bonjour.", (t, s.texte)
    s, _, _ = _seance("Et voilà fin de dictée")
    assert s.fini and s.texte == "Et voilà" and s.bilan() == "Dictée finie, 2 mots."


def test_frappe_ratee_jamais_annoncee_faite():
    e, dit = Ecran(), []
    s = D.Dictee(e.ecrire, e.effacer, dire=dit.append)
    s.recevoir("Bonjour.")
    e.panne = True
    s.recevoir("Je viens demain.")
    s.recevoir("Sans faute.")
    assert e.t == "Bonjour." and len(dit) == 1 and "pas" in s.bilan()        # dit une fois, texte gardé
    e.panne = False
    s.recevoir("À jeudi.")
    assert e.t == s.texte == "Bonjour. Je viens demain. Sans faute. À jeudi." and s.bilan() == "Dictée finie, 8 mots."
    devant = [False]
    s = D.Dictee(e.ecrire, e.effacer, pret=lambda: devant[0])
    s.recevoir("Perdu.")
    assert s.tape == "" and s.texte == "Perdu." and "Perdu" not in e.t       # mauvaise fenêtre devant : rien n'est tapé


# --------------------------------------------------------------------------- mise au propre
def test_mise_au_propre_locale():
    s, e, _ = _seance("Bonjour paul je vien demain.", "Mets au propre.", propre=lambda t: "Bonjour Paul, je viens demain.")
    assert e.t == "Bonjour Paul, je viens demain."
    s.recevoir("Annule.")
    assert e.t == "Bonjour paul je vien demain."
    s, e, dit = _seance("Bonjour.", "Mets-le au propre.", propre=lambda t: None)
    assert e.t == "Bonjour." and "pas pu" in dit[0]

    envoye = []

    class Rep:
        def __init__(self, texte):
            self.texte = texte

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": self.texte}}

    class Local:
        url, model = "http://127.0.0.1:11434/api/chat", "qwen3:14b"

        def _speed(self):
            return {"think": True, "options": {"num_ctx": 8192}}

    class Mixte:
        local = Local()

    def poster(rep):
        return lambda url, timeout, json: envoye.append((url, json)) or Rep(rep)
    t = "bonjour paul je vien demain"
    assert D.au_propre(t, Mixte(), poster("<think>hum</think>« Bonjour Paul, je viens demain. »")) == "Bonjour Paul, je viens demain."
    url, corps = envoye[0]
    assert url.startswith("http://127.0.0.1") and corps["think"] is False and "format" not in corps \
        and corps["options"]["num_ctx"] == 8192 and "tools" not in corps
    assert D.au_propre(t, Mixte(), poster("Bien sûr ! " * 20)) is None       # il a répondu au lieu de corriger
    assert D.au_propre(t, object(), poster("x")) is None                     # pas de cerveau local : jamais Claude


# --------------------------------------------------------------------------- départ
def test_departs():
    curseur = {"Dictée.": "", "Prends la dictée.": "", "Prends en dictée": "", "Écris ce que je dis.": "", "Mode clavier": "",
               "Lance la dictée s'il te plaît": "", "Je veux dicter un texte": "", "Tu peux écrire ce que je te dis ?": "",
               "Tape ce que je dis": "", "Dicter.": "", "Dicte ici": "", "Dicte dans Word": "Word",
               "Écris ce que je dis dans le bloc-notes": "bloc-notes", "Prends la dictée dans la fenêtre active": ""}
    for t, ou in curseur.items():
        d = D.depart(t)
        assert d is not None and d.genre == "curseur" and d.ou == ou and not d.debut, (t, d)
    assert D.depart("Dictée dans Word. Bonjour Paul.").debut == "Bonjour Paul."
    notes = {"Prends une note.": "", "Prends note": "", "Note dictée.": "", "Prends en dictée, un mail pour Sophie": "un mail pour Sophie",
             "Je te dicte un mail pour Marie.": "un mail pour Marie", "Écris ce que je dis dans un fichier": "mets-le dans un fichier"}
    for t, consigne in notes.items():
        d = D.depart(t)
        assert d is not None and d.genre == "note" and d.consigne == consigne, (t, d)
    assert D.depart("Prends note : acheter du pain").debut == "acheter du pain"
    for t in ("Prends note que le plombier passe mardi.", "Prends note de mon rendez-vous", "Dicte-moi la recette",
              "C'est quoi une dictée ?", "La dictée était difficile", "Ouvre la dictée vocale de Word", "Dictée de CM2",
              "J'ai fait une dictée", "Prends des notes sur la réunion", "Écris bonjour", "Ferme le clavier"):
        assert D.depart(t) is None, (t, D.depart(t))


# --------------------------------------------------------------------------- séance entière, faux micro
class Micro:
    """Rend les morceaux un à un, comme record + transcribe."""

    def __init__(self, morceaux):
        self.suite, self.cfg, self.cancel = list(morceaux), {"pause_dictee": 2.5}, threading.Event()
        self.cut, self._keep, self.prefix, self.vad, self.demandes = None, False, "", None, []

    def record(self, **kw):
        self.demandes.append((kw, self._keep))
        return self.suite.pop(0) if self.suite else None

    def transcribe(self, audio):
        return audio


class Fenetres(D.Bureau):
    def __init__(self, ecran, presentes=("Document1 - Word",)):
        self.e, self.presentes, self.retours = ecran, presentes, 0
        self.ecrire, self.effacer = ecran.ecrire, ecran.effacer

    def cible(self, ou=""):
        return next((i for i, t in enumerate(self.presentes, 1) if ou.lower() in t.lower()), 0)

    def titre(self, h):
        return self.presentes[h - 1]

    def revenir(self, h, attente=0):
        self.retours += 1
        return True


def _jouer(d, morceaux, muet=False, **kw):
    ev, dit, e, mic = [], [], Ecran(), Micro(morceaux)

    class Core:
        config = {"assistant": {"nom": "Jarvis"}, "voix": {"muet": muet}}
        aside, brain = [], None

        def emit(self, k, t):
            ev.append((k, t))

    class Voix:
        def say(self, t):
            if not muet:
                dit.append(t)
    core = Core()
    b = Fenetres(e, **kw)
    s = D.seance(core, mic, Voix(), lambda *a: None, d, bureau=b)
    return s, e, ev, dit, mic, core, b


def test_seance_au_micro():
    s, e, ev, dit, mic, core, b = _jouer(D.depart("Dicte dans Word"), ["Bonjour Paul.", "", "Je viens demain.", "Fin de dictée.", "jamais"])
    assert e.t == "Bonjour Paul. Je viens demain." and dit[-1] == "Dictée finie, 5 mots." and mic.suite == ["jamais"]
    assert any(k == "notification" and "Dictée en cours" in t and "Word" in t for k, t in ev)      # visible à l'écran
    assert ("etat", "écoute") in ev and ev[-1] == ("jarvis", "Dictée finie, 5 mots.") and ("dictee", "") in ev
    kw, garde = mic.demandes[0]
    assert kw["start_timeout"] == 60 and kw["silence"] == 2.5 and garde is False and mic.demandes[1][1] is True
    assert "Bonjour Paul. Je viens demain." in core.aside[-1] and b.retours >= 2 and mic.prefix == ""


def test_seance_voix_coupee_silence_et_sans_fenetre():
    s, e, ev, dit, *_ = _jouer(D.Depart("curseur", debut="Bonjour Paul."), ["Merci."], muet=True)
    assert e.t == "Bonjour Paul. Merci." and not dit                            # 60 s de silence : fin d'elle-même
    assert ev[-1][0] == "jarvis" and "Je n'entends plus rien" in ev[-1][1] and any(k == "notification" for k, _ in ev)
    s, e, ev, dit, *_ = _jouer(D.Depart("curseur", ou="Excel"), ["Bonjour."])
    assert s is None and e.t == "" and "Excel" in dit[0]                       # pas ouverte : rien n'est tapé ailleurs


def test_pause_et_bruit_de_fond():
    """Le vrai enregistrement : une hésitation d'1,5 s ne coupe pas, 2,5 s coupent, et un bruit constant n'attend pas 120 s."""
    import numpy as np
    import queue
    from jarvis import voice as V

    def essai(trames):
        lst = object.__new__(V.Listener)
        lst.np, lst.cfg, lst.noise, lst.q = np, {"silence_fin": 1.0, "pause_dictee": 2.5, "pause_longue": 2.5}, 60.0, queue.Queue()
        lst._keep, lst._recording, lst.live, lst.prefix, lst.last = True, False, None, "", {}
        lst.cancel, lst.ptt = threading.Event(), threading.Event()

        def parole(audio):                          # parole = fort (> 0,1) ; le bruit n'en est pas
            fort = np.nonzero(np.abs(audio) > 0.1)[0]
            return [(int(fort[0]), int(fort[-1]))] if len(fort) else []
        lst.vad = V.EndDetector(0.55, parole)
        lst.transcribe = lambda audio: len(audio) / V.SR
        for niveau, secondes in trames:
            for _ in range(int(secondes * V.SR / V.FRAME)):
                lst.q.put(np.full(V.FRAME, niveau, dtype=np.int16))
        duree = D.ecouter(lst, 0.1)
        assert lst.vad.tail == 0.55 and lst.cfg["silence_fin"] == 1.0 and lst._keep
        return duree
    d = essai([(8000, 2.0), (0, 1.5), (8000, 2.0), (0, 6.0), (8000, 2.0)])
    assert 7.5 <= d <= 9.0, d
    d = essai([(8000, 4.0), (900, 100.0)])          # ventilateur ou télé au-dessus du seuil
    assert 6.0 <= d <= 9.0, d


# --------------------------------------------------------------------------- fenêtres (faux user32)
def test_fenetre_visee():
    class U:
        """Trois fenêtres de l'avant vers l'arrière : la barre des tâches, Jarvis, Word, Chrome."""
        f = {1: ("", "Shell_TrayWnd"), 2: ("Jarvis", "Chrome_WidgetWin_1"), 3: ("Lettre - Word", "OpusApp"),
             4: ("Word gratuit ? - Google Chrome", "Chrome_WidgetWin_1"), 9: ("Enregistrer sous", "#32770")}
        devant = 2

        def GetForegroundWindow(self): return self.devant
        def GetTopWindow(self, h): return 1
        def GetWindow(self, h, k): return h + 1 if h < 4 else 0
        def GetAncestor(self, h, k): return 3 if h == 9 else h
        def IsWindow(self, h): return h in self.f
        def IsWindowVisible(self, h): return True
        def IsIconic(self, h): return False

    u = U()
    b = D.Bureau(user=u)
    b.titre, b.classe = lambda h: u.f[h][0], lambda h: u.f[h][1]
    b.a_jarvis = lambda h: h == 2
    assert b.cible() == 3                           # la fenêtre de Jarvis est devant : celle d'en dessous
    u.devant = 4
    assert b.cible() == 4 and b.cible("Word") == 3 and b.cible("le bloc-notes") == 0 and b.cible("navigateur") == 4
    u.devant = 9
    assert b.devant(3) and b.revenir(3)             # sa boîte de dialogue compte comme elle
    assert not b.revenir(77)                        # fenêtre fermée
    u.devant = 4
    from jarvis import fenetre
    vrai, fenetre.show = fenetre.show, lambda h: setattr(u, "devant", h)
    try:
        assert b.revenir(3) and u.devant == 3
        fenetre.show = lambda h: False
        u.devant = 4
        assert not b.revenir(3, attente=0.1)        # Windows refuse : on ne tape pas ailleurs
    finally:
        fenetre.show = vrai


# --------------------------------------------------------------------------- ordres directs
def test_tape_et_ecris():
    cfg = C.load_config()

    def m(t):
        o = direct.match(t, cfg, shortcuts={})
        return o.args["texte"] if o is not None and o.tool == "taper_texte" else None
    for t, attendu in {"écris bonjour à tous": "bonjour à tous", "Tape bonjour Paul.": "bonjour Paul",
                       "écris ici je serai là demain": "je serai là demain", "tape le mot bonjour": "bonjour",
                       "écris merci point d'exclamation": f"merci{S}!", "Écris : on se voit demain": "on se voit demain",
                       "tu peux écrire bonjour à tous ?": "bonjour à tous"}.items():
        assert m(t) == attendu, (t, m(t))
    for t in ("écris-moi un poème", "écris trois idées de titres", "écris bonjour à Paul par mail", "écris ça dans un fichier",
              "écris-lui que je suis en retard", "écris plus court", "dicte-moi la recette", "tape sur entrée", "tape entrée",
              "écris bonjour à tous dans Word", "tape le mot de passe", "écris bonjour et envoie", "écris une note",
              "écris un mail à Paul", "écris bonjour à Marie sur Signal", "écris la note et copie-la", "écris un fichier test",
              "il écrit bonjour", "écris python", "écris en français", "tape dedans", "écris une fonction"):
        assert m(t) is None, (t, m(t))
    o = direct.match("Prends note que le plombier passe mardi.", cfg, shortcuts={})
    assert o.tool == "memoriser" and o.args == {"information": "Le plombier passe mardi"}
    assert direct.match("Prends note que je dois partir", cfg, shortcuts={}) is None        # à reformuler : au cerveau


def test_dictee_demandee_par_ecrit():
    cfg = C.load_config()
    assert direct.match("Dictée", cfg, shortcuts={}) is None                    # pas de micro (mode texte) : au cerveau
    reveils = []
    D.lancer = lambda: reveils.append(1)
    try:
        o = direct.match("Dictée", cfg, shortcuts={})
        assert o.kind == "dictee" and direct.run(o, None) == "Je prends la dictée."
        for _ in range(100):
            if reveils:
                break
            time.sleep(0.01)
        assert reveils and D.prendre().genre == "curseur" and D.prendre() is None
    finally:
        D.lancer, D.en_attente = None, None


def test_boucle_vocale():
    """« écris ce que je dis » passe par la séance, « prends une note » par l'ancienne note mise au propre."""
    from jarvis import __main__ as app, voice as V
    demandes, seances, script, fins = [], [], [], []

    class Ear(Micro):
        last, vad, barge = {}, None, None

        def __init__(self, *a):
            super().__init__([])

        def wait_for_wake(self):
            return "mot"

        def listen(self, start_timeout=6.0, strict=False):
            if not script:
                raise KeyboardInterrupt
            return script.pop(0)

        def dictate(self, end_words=None, idle=20.0):
            fins.append((bool(end_words.search("et voila stop dictee")), idle))
            return "acheter du pain"

        def take_cut(self):
            return None

        def close(self):
            pass

    class Haut:
        def __init__(self, *a):
            self.stop, self.speaking = threading.Event(), threading.Event()

        def say(self, t):
            pass

        def say_stream(self, morceaux, on_start=None):
            return len(list(morceaux))

    class Core:
        default, interrupted = None, False
        config = {"assistant": {"nom": "Jarvis", "appellation": "JB"}, "voix": {"flux": False}}

        def emit(self, k, t):
            pass

        def ask(self, t, channel=None, stream=None):
            demandes.append(t)
            return "Fait."

    saved = V.Listener, V.Speaker, V.beep, app.announce_missed, D.seance
    V.Listener, V.Speaker, V.beep, app.announce_missed = Ear, Haut, lambda *a, **k: None, lambda c: None
    D.seance = lambda core, l, v, b, d, stop=None: seances.append(d)
    try:
        script[:] = ["Écris ce que je dis.", "Prends une note.", "Prends note que le plombier passe mardi."]
        app.run_voice(Core(), threading.Event())
    finally:
        V.Listener, V.Speaker, V.beep, app.announce_missed, D.seance = saved
        D.lancer = None
    assert len(seances) == 1 and seances[0].genre == "curseur"
    assert fins == [(True, 60.0)] and "acheter du pain" in demandes[0] and "presse-papiers" in demandes[0]
    assert demandes[1].startswith("Prends note que")                            # plus une dictée : au cœur, qui retient


# --------------------------------------------------------------------------- contre-essais (relecture du lot)
def test_ponctuation_contre_essais():
    cas = {
        "Il fait beau point ça va": "Il fait beau. Ça va",              # « ça » plié = « ca » : ce n'est pas un site canadien
        "C'est bon point info à suivre": "C'est bon. Info à suivre",
        "Mon mail c'est contact arobase prisme-logiciel.fr": "Mon mail c'est contact@prisme-logiciel.fr",
        "Écris à jean-paul arobase free point fr": "Écris à jean-paul@free.fr",
        "Va sur www point google point com virgule c'est bien": "Va sur www.google.com, c'est bien",
        "Le fichier rapport underscore final point pdf": "Le fichier rapport_final.pdf",
        "Vingt-trois virgule cinq pour cent": "23,5 pour cent", "J'ai un virgule cinq kilo": "J'ai 1,5 kilo",
        "C'est quatre vingt deux virgule cinq": "C'est quatre vingt deux virgule cinq", "La version 3 point 5": "La version 3.5",
        "Le numéro est le 06 12 34 56 78 point": "Le numéro est le 06 12 34 56 78.",
        "On est le 12 point je viens": "On est le 12. Je viens",
        "Je viens demain point de toute façon il pleut": "Je viens demain. De toute façon il pleut",
        "On se voit demain point d'ailleurs j'amène le vin": "On se voit demain. D'ailleurs j'amène le vin",
        "Cafe\u0301 virgule the\u0301": "Café, thé", "Virgule.": ",", "Point.": ".",
    }
    for dit, attendu in cas.items():
        assert D.formater(dit)[0] == attendu, (dit, D.formater(dit)[0])
    for t in ("On a abordé deux points à la réunion", "On avance point par point", "Il n'y a qu'un point d'eau", "C'est tout point barre",
              "Deux points de vente ont fermé", "Où est la virgule", "Il manque deux points à la moyenne"):
        assert D.formater(t)[0] == t, (t, D.formater(t)[0])


def test_ordres_contre_essais():
    cas = [
        (["Bonjour. Je vois M. Dupont demain.", "Efface la dernière phrase."], "Bonjour."),
        (["Il m'a dit : efface ça, et je l'ai fait."], f"Il m'a dit{S}: efface ça, et je l'ai fait."),
        (["Élan du cœur", "Remplace coeur par corps"], "Élan du corps"),
        (["Élan du coeur", "Remplace cœur par corps"], "Élan du corps"),
        (["Bonjour Paul", "Remplace Paul par Pierre virgule"], "Bonjour Pierre,"),
        (["J'ai tout repeint.", "Change tout en bleu."], "J'ai tout repeint. Change tout en bleu."),
        (["Bonjour paul", "Mets paul en majuscules."], "Bonjour PAUL"),
        (["Je vais à monde", "Mets une majuscule à monde"], "Je vais à Monde"),
        (["Mets le son en majuscules"], "Mets le son en majuscules"),
        (["Je t'écris de Remy", "Remplace Remy par R\\1my"], "Je t'écris de R\\1my"),
        (["Il a arrêté la dictée."], "Il a arrêté la dictée."),
        (["Les enfants ont fini la dictée."], "Les enfants ont fini la dictée."),
        (["Il faut arrêter la dictée"], "Il faut arrêter la dictée"),
    ]
    for morceaux, attendu in cas:
        s, _, _ = _seance(*morceaux)
        assert s.texte == attendu and not s.fini, (morceaux, s.texte)
    for t in ("On arrête la dictée.", "Bon, on arrête la dictée", "C'est fini la dictée.", "Dictée finie.", "Jarvis, arrête.", "Terminé."):
        s, _, _ = _seance("Bonjour.", t)
        assert s.fini and s.texte == "Bonjour.", (t, s.texte)
    s, _, _ = _seance("Quoi ? ! Vraiment , , oui.")         # plantait : rien entre deux signes
    assert s.texte.startswith("Quoi")
    s, _, _ = _seance("C'est bon fin de dictée")
    assert s.fini and s.texte == "C'est bon"
    s, _, _ = _seance("Bonjour paul", "À la ligne", "Mets au propre", propre=lambda t: "Bonjour Paul.")
    assert s.texte == "Bonjour Paul.\n"
    for t, fin in {"il a arrete la dictee hier": False, "il a arrete la dictee": False, "acheter du pain, stop la dictee.": True,
                   "et voila fin de dictee, merci": True, "arrete la dictee jarvis": True}.items():
        assert bool(D.FIN_NOTE.search(t)) is fin, t


def test_parler_de_dictee_ne_la_lance_pas():
    for t in ("La dictée, c'était dur aujourd'hui.", "Une dictée, c'est difficile.", "Dictée, elle a eu 12 sur 20.", "La dictée ?",
              "Le mode clavier, ça marche pas", "Dicter, c'est pratique", "La dictée. Zéro faute.",
              "Prends la dictée dans Chrome et ouvre Word", "Tu as eu ta dictée ?", "Arrête la dictée"):
        assert D.depart(t) is None, (t, D.depart(t))
    assert D.depart("Dictée. Bonjour Paul.").debut == "Bonjour Paul." and D.depart("Dictée, bonjour Paul").debut == "bonjour Paul"
    assert D.depart("Dictée s'il te plaît").genre == D.depart("On fait une dictée ?").genre == "curseur"
    assert D.depart("Note ce que je dis").genre == "note"


def test_ecris_reste_au_cerveau():
    cfg = C.load_config()

    def m(t):
        o = direct.match(t, cfg, shortcuts={})
        return o.args["texte"] if o is not None and o.tool == "taper_texte" else None
    for t in ("écris 3 idées de titres", "écris 10 slogans pour ma boutique", "écris merci en japonais", "écris bonjour en majuscules",
              "écris lisiblement", "écris rapidement un résumé", "écris haïku sur la mer", "écris slogans percutants",
              "écris réponse à Paul", "tape bonjour dix fois", "tape flèche gauche", "tape supprimer", "tape F11",
              "tape bonjour. Ferme la fenêtre.", "écris bonjour. Envoie-le à Paul."):
        assert m(t) is None, (t, m(t))
    for t, attendu in {"tape 1234": "1234", "tape 50 euros": "50 euros", "écris je t'aime": "je t'aime",
                       "tape bonjour Paul, merci Jarvis": "bonjour Paul",
                       "tape jean point dupont arobase gmail point com": "jean.dupont@gmail.com"}.items():
        assert m(t) == attendu, (t, m(t))


def test_fin_de_seance_propre():
    """Après le bilan, sa propre voix n'est pas prise pour une demande ; un bruit sans paroles ne prolonge pas la dictée ;
    une reconnaissance en panne ne fait pas tomber la boucle vocale et garde le texte."""
    s, e, ev, dit, mic, *_ = _jouer(D.depart("Dictée"), ["Bonjour.", "Fin de dictée."])
    assert mic._keep is False and mic.cut is None
    vieux = Micro.record

    def bruit(self, **kw):                          # un ventilateur : des enregistrements sans fin, sans un mot
        self.demandes.append((kw, self._keep))
        time.sleep(0.02)
        return ""
    Micro.record = bruit
    try:
        e, mic = Ecran(), Micro([])

        class Core:
            config, aside, brain = {"assistant": {"nom": "Jarvis"}}, [], None

            def emit(self, *a):
                pass

        class Voix:
            def say(self, t):
                pass
        t0 = time.monotonic()
        s = D.seance(Core(), mic, Voix(), lambda *a: None, D.Depart("curseur", debut="Bonjour."), bureau=Fenetres(e), attente=0.3)
        assert time.monotonic() - t0 < 2 and s.texte == "Bonjour." and len(mic.demandes) > 3

        def panne(self, **kw):
            raise RuntimeError("CUDA out of memory")
        Micro.record = panne
        s = D.seance(Core(), mic, Voix(), lambda *a: None, D.Depart("curseur", debut="Bonjour."), bureau=Fenetres(e))
        assert s.texte == "Bonjour." and s.tape == s.texte

        class Casse(Fenetres):
            def cible(self, ou=""):
                raise OSError("user32")
        assert D.seance(Core(), mic, Voix(), lambda *a: None, D.Depart("curseur"), bureau=Casse(e)) is None
    finally:
        Micro.record = vieux


def test_collage_et_presse_papiers():
    """Vraie frappe de Bureau, faux pyautogui et pyperclip : jamais de touche Entrée, F2 dans Excel, presse-papiers rendu."""
    import types
    touches, presse = [], {"t": "mon code secret"}
    gui = types.ModuleType("pyautogui")
    gui.FAILSAFE = True
    gui.hotkey = lambda *k: touches.append("+".join(k) + ":" + presse["t"])
    gui.press = lambda k, presses=1: touches.append(f"{k}x{presses}")
    clip = types.ModuleType("pyperclip")
    clip.paste, clip.copy = lambda: presse["t"], lambda t: presse.update(t=t)
    avant = {k: sys.modules.get(k) for k in ("pyautogui", "pyperclip")}
    sys.modules.update(pyautogui=gui, pyperclip=clip)
    try:
        b = D.Bureau()
        b.u = None                                  # aucune vraie fenêtre : le même essai sous Windows et ailleurs
        b.ecrire("Bonjour")
        b.ecrire("\n- pain")
        b.effacer(3)
        assert touches == ["ctrl+v:Bonjour", "ctrl+v:\r\n- pain", "backspacex3"] and gui.FAILSAFE is False
        assert presse["t"] == "\r\n- pain"          # pas rendu tout de suite : une appli lente collerait l'ancien
        b.rendre()
        assert presse["t"] == "mon code secret"
        b.ecrire("Un")
        presse["t"] = "copié pendant la dictée"
        b.rendre()
        assert presse["t"] == "copié pendant la dictée"
        touches.clear()
        b.u, b.active, b.classe = object(), lambda: 5, lambda h: "XLMAIN"
        b.ecrire("Total")
        assert touches == ["f2x1", "ctrl+v:Total"]
    finally:
        for k, v in avant.items():
            sys.modules.pop(k) if v is None else sys.modules.__setitem__(k, v)


def test_taper_depuis_la_fenetre_de_jarvis():
    """« C'est tapé » n'est jamais dit si la seule fenêtre est celle de Jarvis, ou si rien n'est devant."""
    class B:
        a, classe_, autre, ok = 2, "Chrome_WidgetWin_1", 0, True

        def active(self): return self.a
        def classe(self, h): return self.classe_
        def a_jarvis(self, h): return h == 2
        def cible(self): return self.autre
        def revenir(self, h): return self.ok

    def essai(**kw):
        vrai, plateforme = D.Bureau, sys.platform
        b = B()
        b.__dict__.update(kw)
        D.Bureau, sys.platform = lambda: b, "win32"
        try:
            D.hors_jarvis()
            return True
        except RuntimeError:
            return False
        finally:
            D.Bureau, sys.platform = vrai, plateforme
    assert essai(a=7) and essai(autre=7) and not essai() and not essai(autre=7, ok=False) and not essai(a=9, classe_="Progman")


def test_dictee_par_ecrit_jamais_prise():
    """Le micro n'a pas pu s'ouvrir : la demande est oubliée et c'est dit ; elle ne part pas des heures plus tard."""
    dit = []
    D.lancer, D.prevenir = lambda: None, dit.append
    try:
        D.demander(D.Depart("curseur"), essais=2, pas=0.01)
        for _ in range(100):
            if dit:
                break
            time.sleep(0.01)
        assert dit and D.prendre() is None
    finally:
        D.lancer = D.prevenir = D.en_attente = None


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
