"""Jarvis 0.45, tous les lots ENSEMBLE : une journée de JB sans clavier ni souris. Douze suites de phrases parlées passent
par la vraie boucle vocale, le vrai filtre de la pièce, le vrai Core, les vrais ordres directs et les vrais outils.
Faux : Ollama, le bureau de Windows, la boîte mail, Internet, le micro et la voix.
Lancer : python tests/test_045_ensemble_quotidien.py  (--detail : toute la conversation)"""
import copy
import datetime as dt
import io
import json
import re
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_045_composes as M  # noqa: E402  (dossiers de JB et boîte mail d'essai : à importer en premier)
import test_045_gestes as G  # noqa: E402  (faux bureau de Windows)

import requests  # noqa: E402
from jarvis import __main__ as app, adresse, brain, bureau, carte_pc, config as C, core as K, dictee, direct  # noqa: E402
from jarvis import engagements, projets, tools, voice  # noqa: E402
from jarvis.tools import annulation, composes, extras, gestes, mail, numeros, registry, repondre_web, souvenirs, system  # noqa: E402

DETAIL = "--detail" in sys.argv
RESULTATS = [{"titre": "RTX 5090 : le prix baisse", "url": "https://ldlc.fr/rtx", "extrait": "2 349 €"},
             {"titre": "Test de la RTX 5090", "url": "https://aside.fr/rtx", "extrait": "Très rapide."},
             {"titre": "RTX 5090 chez Leclerc", "url": "https://leclerc.fr/rtx", "extrait": "En stock."}]
NUMS = lambda *noms: [numeros.Element(n, "Button", (110, 110 + 40 * i, 210, 140 + 40 * i)) for i, n in enumerate(noms)]  # noqa: E731


class Tour:
    """Une phrase entendue et ce qu'elle doit donner.
    veut : outils attendus, chacun une fois et dans l'ordre (« geste numeros ») ; « veille », « ignoré », « en veille » ;
    dit : motif de la phrase dite ; etat : ce qui doit rester ouvert après (numeros, defile, brouillon, choix, rappel) ;
    ia : ce que répond le modèle, un élément par appel (texte, ou outil demandé) : tous doivent servir, aucun de plus ;
    cote : ce que rend le modèle quand un outil lui fait rédiger ; reponses : ce que JB répond à une question ;
    dicte : ce qu'il dicte ; avant : à faire juste avant ; pause : secondes de silence avant la phrase."""

    def __init__(self, phrase, veut="", dit="", etat="", ia=(), cote=(), reponses=(), dicte=(), avant=None, pause=2.0, args=None):
        self.phrase, self.veut, self.dit, self.ouvert, self.args = phrase, veut, dit, etat.split(), args or {}
        self.ia, self.cote, self.reponses, self.dicte = [ia] if isinstance(ia, str) else list(ia), list(cote), list(reponses), list(dicte)
        self.avant, self.pause = avant, pause
        self.sort, self.outils, self.dits, self.questions, self.appels, self.voie, self.etat, self.recu = "", [], [], [], 0, "", {}, []

    def __str__(self):
        return (f"« {self.phrase} » [{self.sort}{' ' + self.voie if self.voie else ''}, {self.appels} appel(s)] "
                + " ; ".join(f"{n}{a}{'' if ok else ' ÉCHEC'}" for n, a, ok in self.outils)
                + f"\n      dit : {' | '.join(self.dits)}" + (f"\n      état : {self.etat}" if any(self.etat.values()) else ""))

    def verifie(self):
        assert [k for k, v in self.etat.items() if v and k != "suite"] == self.ouvert, f"resté ouvert\n{self}"
        if self.veut in ("ignoré", "en veille", "veille"):
            assert self.sort == ("entendu" if self.veut == "veille" else self.veut), self
            assert not self.outils and not self.dits and not self.appels, self
            return
        assert self.sort == "entendu" and [n for n, _, _ in self.outils] == self.veut.split(), self
        assert "(imprévu)" not in " ".join(self.dits) and not self.ia and not self.cote and not self.reponses, self
        for k, v in self.args.items():
            assert any(a.get(k) == v for _, a, _ in self.outils), (k, v, str(self))
        assert self.dits and re.search(self.dit, " ".join(self.dits)), (self.dit, str(self))


def outil(nom, **args):
    return (nom, args)


class Ollama:
    """Les réponses du tour en cours ; un appel non prévu est noté et répond « (imprévu) »."""

    def __init__(self, journee):
        self.j = journee

    def __call__(self, url, json=None, timeout=None, stream=False, **k):
        t, corps = self.j.tour, json or {}

        class R:
            status_code, text = 200, ""
            def raise_for_status(self): pass
            def close(self): pass
        r = R()
        if not url.endswith("/api/chat"):
            r.json = lambda: {"capabilities": []}
            return r
        if not corps.get("tools"):                      # un outil fait rédiger, ou la mémoire trie au calme
            rep = t.cote.pop(0) if t and t.cote else ""
        elif t is None:
            rep = ""
        else:
            t.appels += 1
            t.recu.append(copy.deepcopy(corps["messages"]))
            rep = t.ia.pop(0) if t.ia else "(imprévu)"
        msg = {"role": "assistant", "content": rep} if isinstance(rep, str) else {
            "role": "assistant", "content": "", "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in
                                                               (rep if isinstance(rep, list) else [rep])]}
        fin = {"message": msg, "done": True, "done_reason": "stop", "prompt_eval_count": 1000}
        r.json = lambda: fin
        r.iter_lines = lambda: iter([__import__("json").dumps(fin).encode()])
        return r


class Journee:
    """Un Jarvis entier, démarré une fois par suite de phrases."""

    def __init__(self, **voix):
        for d in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"):
            M.vide(d)
        for f in C.DATA.glob("*.json*"):
            f.unlink()
        self.cfg = copy.deepcopy(M.CFG)
        self.cfg["cerveau"].update(fournisseur="ollama", renfort_claude=False, profil="generaliste", recherche_doffice=True)
        self.cfg["cerveau"]["profils"]["generaliste"] = {"modele": "qwen3.5:9b"}
        self.cfg["voix"].update(noms_tiers=["Hugo", "Léa"], conversation="continue", muet=False, **voix)
        self.cfg["assistant"]["reponses"] = "bref"
        self.cfg["projets"] = {**(self.cfg.get("projets") or {}), "actif": True}
        self.tour, self.fini, self.tours, self.effets, self.envois = None, [], [], [], []
        self.f = G.pose(G.chrome(), G.word())
        registry.runtime.confirm = None
        numeros.relever_brut = lambda hwnds: NUMS("Accueil", "Connexion", "Aide")
        annulation._records.clear()
        mail._attente.clear()
        carte_pc.vider_choix()
        carte_pc.actualiser()
        repondre_web.DERNIERS.update(requete="", items=[], t=0.0, lu=None)
        repondre_web.oublier_cache()
        direct._last.update(order=None, t=0.0)
        souvenirs.citer([])
        for x in list(extras._timers):
            x[2].cancel()
        extras._timers.clear()
        K.DERNIERE.update(texte="", t=0.0, dit="")

    # -- les effets sur le monde sont notés, jamais faits
    def _faux_outils(self):
        j = self

        def note(nom, rend):
            def faire(*pos, **a):
                a = {**dict(zip(tools.TOOLS[nom].params, pos)), **a}
                j.effets.append((nom, a))
                return rend(a) if callable(rend) else rend
            return faire
        rendus = {"ouvrir_application": lambda a: f"Lancé : {a['nom']}", "ouvrir_fichier": lambda a: f"Ouvert : {a['chemin']}",
                  "ouvrir_url": "Ouvert.", "recherche_navigateur": "Ouvert.", "fermer_application": lambda a: f"{a['nom']} est fermé.",
                  "volume": lambda a: {"muet": "Son coupé.", "retablir": "Le son est remis."}.get(a["action"], "OK"),
                  "media": lambda a: {"pause": "C'est en pause.", "lecture": "Ça repart."}.get(a["action"], "OK"),
                  "capture_ecran": "Capture enregistrée.", "encadre_meteo": "Demain à Granville : 9 degrés, pluie.",
                  "meteo": "9 degrés, pluie.", "repondre_web": self._cherche, "encadre_agenda": "Aujourd'hui : 14 h, dentiste.", "reglage_windows": "Fait."}
        garde = {n: tools.TOOLS[n].func for n in rendus if n in tools.TOOLS}
        for n in garde:
            tools.TOOLS[n].func = note(n, rendus[n])
        return garde

    def _cherche(self, a):
        repondre_web.retenir(a["question"], RESULTATS)
        return "[1] ldlc.fr : la RTX 5090 est à 2 349 € en décembre."

    def _vlc(self, commande):
        self.effets.append(("vlc", commande))
        self.ouvre(G.Fenetre(30, "vacances - Lecteur multimédia VLC", "qt5qwindowicon", 700, "vlc"))
        return ""

    def ouvre(self, w):
        """Une fenêtre s'ouvre, ou passe devant."""
        if w.hwnd not in self.f.f:
            self.f.f[w.hwnd], self.f.e[w.hwnd], self.f.r[w.hwnd] = w, "normale", (100, 100, 900, 700)
            self.f.ordre.insert(0, w.hwnd)
        self.f.devant = w.hwnd

    def _etat(self):
        b = mail._attente if mail._attente else {}
        rappel = next((e["phrase"] for e in engagements.lire() if e.get("etat") == "propose"), "")
        return {"numeros": numeros.actif(), "defile": gestes.defilement.actif(), "brouillon": b.get("nom", ""),
                "choix": bool(carte_pc.choix_actif()), "rappel": rappel, "suite": bool(self.voix.rest) if self.voix else False}

    def _clore(self):
        t, self.tour = self.tour, None
        if t is not None:
            t.voie = t.voie or getattr(self.core, "voie", "") if t.sort == "entendu" else ""
            t.etat = self._etat()
            self.fini.append(t)

    def jouer(self, *tours):
        """Joue les tours dans la vraie boucle vocale ; renvoie la liste, avec ce qui s'est passé."""
        self.tours = [t if isinstance(t, Tour) else Tour(*t) if isinstance(t, tuple) else Tour(t) for t in tours]
        file, j = list(self.tours), self
        self.voix = None

        class Oreille(voice.Listener):
            def __init__(self, cfg, speaker):
                self.cfg, self.speaker, self.config = cfg, speaker, j.cfg
                self.cancel, self.hotkey, self.ptt = threading.Event(), threading.Event(), threading.Event()
                self.last, self.cut, self.barge, self.garde, self.pending, self.watch = {}, None, None, None, "", False
                self._fin_parole, self.prefix, self._keep, self.vad = 0.0, "", False, None

            def suivant(self):
                j._clore()
                if not file:
                    return None
                j.tour = file.pop(0)
                j.core.voie = ""
                if j.tour.avant:
                    j.tour.avant(j)
                return j.tour

            def wait_for_wake(self):
                while True:
                    t = self.suivant()
                    if t is None:
                        raise KeyboardInterrupt
                    trouve, reste = voice.find_wake(t.phrase)
                    if trouve:
                        self.pending = reste
                        return "mot"
                    t.sort = "en veille"

            def listen(self, start_timeout=6.0, strict=False):
                if self.watch or not strict and not self.pending:   # une question est posée pendant la demande
                    rep = j.tour.reponses.pop(0) if j.tour and j.tour.reponses else ""
                    return rep
                if self.pending:
                    texte, self.pending = self.pending, ""
                    j.tour.sort = "entendu"
                    return texte
                if file and file[0].pause > start_timeout:          # trop tard : elle est retournée en veille
                    return ""
                t = self.suivant()
                if t is None:
                    raise KeyboardInterrupt
                self._fin_parole = time.monotonic() - t.pause
                K.DERNIERE["t"] = self._fin_parole
                if getattr(self, "suites_apres", 0.0):
                    self.suites_apres -= t.pause
                texte = t.phrase
                if len(texte.split()) < 2 and re.sub(r"[^a-z' -]", "", K.plain(texte)).strip() not in voice.SHORT_OK \
                        and not adresse.mot_seul(texte, self.config, question=self._question_en_attente()):
                    texte = ""
                if texte and not self.for_me(texte):
                    texte = ""
                t.sort = "entendu" if texte else "ignoré"
                return texte

            def dictate(self, end_words=None, idle=20.0):
                dit, j.tour.dicte = " ".join(j.tour.dicte), []
                return dit

            def take_cut(self): return None
            def reprise(self): return ""
            def close(self): pass

        class Bouche:
            def __init__(self, cfg):
                self.speaking, self.stop, self.talk = threading.Event(), threading.Event(), threading.RLock()

            def say(self, texte):
                texte = voice.clean_for_speech(texte)
                if texte and j.tour is not None:
                    j.tour.dits.append(texte)

            def say_stream(self, morceaux, on_start=None):
                for m in morceaux:
                    self.say(m)

        class Ecran:
            """La fenêtre où il dicte, et ce qui s'y écrit."""
            t = ""

            def __init__(self, *a, **k): pass
            def cible(self, ou=""): return 1 if not ou or "word" in ou.lower() else 0
            def titre(self, h): return "Lettre.docx - Word"
            def revenir(self, h, attente=0): return True
            def rendre(self): pass
            def ecrire(self, x): j.dicte += x
            def effacer(self, n): j.dicte = j.dicte[:-n]
        self.dicte = ""
        patchs = [(voice, "Listener", Oreille), (voice, "Speaker", Bouche), (voice, "beep", lambda f=0, ms=0: None),
                  (app, "announce_missed", lambda c: None), (requests, "post", Ollama(self)),
                  (dictee, "Bureau", Ecran), (dictee, "ecouter", lambda l, attente=60: j.tour.dicte.pop(0) if j.tour.dicte else None),
                  (mail, "_imap", M.FauxImap), (mail, "_send", self.envois.append), (K.Core, "warm", lambda s: None),
                  (brain.OllamaBrain, "_choose", lambda s: ""), (brain.OllamaBrain, "_comfy_relais", lambda s: False),
                  (composes, "VLC", "vlc.exe"), (composes, "LANCER", self._vlc),
                  (direct, "_installe", lambda *a, **k: False), (engagements, "CALME", 0), (engagements, "ECART", 0),
                  (composes, "_meteo_dite", lambda q: "À Coutances, 8 degrés, couvert.")]
        garde = [(o, n, getattr(o, n)) for o, n, _ in patchs]
        import os
        os.environ.update(JARVIS_EMAIL_ADDRESS="jb@exemple.fr", JARVIS_EMAIL_PASSWORD="x")
        faux = self._faux_outils()
        direct_vrai = K.Core._ask
        for o, n, v in patchs:
            setattr(o, n, v)
        sortie, sys.stdout = sys.stdout, io.StringIO()
        try:
            if getattr(self, "core", None) is None:
                self.core = K.Core(self.cfg)
            c = self.core

            def suivi(kind, texte):
                if kind == "question" and j.tour is not None:
                    j.tour.questions.append(texte)
            c.observers = [suivi]
            vrai = registry.runtime.apres

            def apres(nom, args, ok, texte, s):
                if j.tour is not None:
                    j.tour.outils.append((nom, args, ok))
                vrai(nom, args, ok, texte, s)
            registry.runtime.apres = apres
            VoixV = app.VoiceChannel
            init = VoixV.__init__

            def garder(s, *a, **k):
                init(s, *a, **k)
                j.voix = s
            VoixV.__init__ = garder
            try:
                app.run_voice(c, threading.Event())
            finally:
                VoixV.__init__ = init
                registry.runtime.apres = vrai
        finally:
            self.console, sys.stdout = sys.stdout.getvalue(), sortie
            for o, n, v in garde:
                setattr(o, n, v)
            for n, f in faux.items():
                tools.TOOLS[n].func = f
            K.Core._ask = direct_vrai
            gestes.defilement.stop()
        if DETAIL:
            print("\n".join(f"   {t}" for t in self.tours))
        for t in self.tours:
            t.verifie()
        return self.tours


# --------------------------------------------------------------------------- les douze suites
T = Tour
POUR_HELENE = "Jarvis, écris un mail à Hélène pour lui dire que j'arrive à 15 h"
MAIL_15H = "Objet : Retard\n\nBonjour Hélène,\n\nJ'arrive à 15 h.\n\nJB"
PAS_PARTI = r"Je fais quoi \?.*Le mail n'est PAS envoyé.*reste prêt"


def propose(phrase):
    """Au calme, Jarvis propose un rappel pour une date dite en passant."""
    def faire(j):
        engagements._ecrire([])
        engagements.noter(phrase)
        j.core.last, j.core.etat = 0, "repos"
        assert engagements.tour(j.core), phrase
        assert "Je te le rappelle" in j.tour.dits.pop()
    return faire


def devant(hwnd):
    return lambda j: setattr(j.f, "devant", hwnd)


def test_01_matin_point_mails_reponse_corrigee_puis_envoyee():
    j = Journee()
    j.jouer(T("Jarvis, fais-moi le point", "preparer_journee", "Coutances, 8 degrés"),
            T("euh, j'ai des nouveaux mails ?", "lire_emails", r"5 mails : .*Sophie Martin, « Réunion de chantier »"),
            T("réponds à Sophie que je suis d'accord pour jeudi 14 h", "ecrire_mail", PAS_PARTI, "brouillon",
              cote=["Bonjour Sophie,\n\nD'accord pour jeudi 14 h.\n\nJB"], reponses=["Maman il m'a pris mon camion !"]),
            T("Hugo, arrête de taper !", "ignoré", etat="brouillon"),
            T("change l'heure, mets plutôt 15 h", "suite_mail", r"jeudi 15 h.*Je fais quoi", "brouillon", pause=20,
              cote=["Bonjour Sophie,\n\nD'accord pour jeudi 15 h.\n\nJB"], reponses=[""]),
            T("c'est quoi la météo de demain ?", "encadre_meteo", "9 degrés", "brouillon"),
            T("envoie-le", "suite_mail", "^C'est envoyé à Sophie Martin"),
            T("annule ça", "annuler", "Impossible à annuler : réponse envoyée à Sophie"),
            T("envoie", dit="Envoyer quoi", ia="Envoyer quoi ?"),
            T("merci", "veille"))
    assert len(j.envois) == 1 and "15 h" in j.envois[0].get_content() and j.envois[0]["To"] == "sophie.martin@gmail.com"
    assert not any("Action annulée" in d for t in j.tours for d in t.dits)      # écrit pour le modèle, jamais dit


def test_02_mail_abandonne_ne_part_plus():
    j = Journee()
    mail_ = dict(cote=[MAIL_15H], reponses=[""])
    j.jouer(T(POUR_HELENE, "ecrire_mail", PAS_PARTI, "brouillon", **mail_),
            T("laisse tomber", "suite_mail", "^Brouillon abandonné"),
            T("Jarvis, envoie", dit="Envoyer quoi", ia="Envoyer quoi ?"),
            T(POUR_HELENE, "ecrire_mail", PAS_PARTI, "brouillon", **mail_),
            T("mets un minuteur de 5 minutes", "minuteur", "Minuteur de 5 minutes", "brouillon"),
            T("annule", "annuler", "^Annulé : minuteur", "brouillon"),          # le minuteur, pas le mail
            T("c'est quoi un trou noir ?", dit="étoile", etat="brouillon", ia="Le reste d'une étoile effondrée."),
            T("plus court", dit="Une étoile", etat="brouillon", ia="Une étoile effondrée."),       # sa réponse, pas le mail
            T("annule le mail", "suite_mail", "^Brouillon abandonné"),
            T(POUR_HELENE, "ecrire_mail", PAS_PARTI, "brouillon", **mail_),
            T("oui", "suite_mail", PAS_PARTI, "brouillon", reponses=["euh attends"]),              # pas un accord d'envoi : remontré
            T("quelle heure est-il ?", dit="Il est", etat="brouillon"), T("monte le son", "volume", etat="brouillon"),
            T("ouvre mes documents", "ouvrir_fichier", etat="brouillon"),
            T("envoie-le", "suite_mail", PAS_PARTI, "brouillon", reponses=[""]))         # trois demandes plus tard : remontré
    assert not j.envois and not extras._timers


def test_03_recherche_web_et_suites():
    j = Journee()
    j.jouer(T("Jarvis, c'est quoi le prix de la RTX 5090 ?", "repondre_web", "2 ?349", ia="Elle est à 2 349 euros chez LDLC."),
            T("et la 5080 ?", "repondre_web", "1 ?200", ia=[outil("repondre_web", question="prix RTX 5080"), "Elle est à 1 200 euros."]),
            T("ouvre le premier résultat", "ouvrir_url", "le prix baisse", args={"url": "https://ldlc.fr/rtx"}),
            T("non, l'autre", "ouvrir_url", "l'autre", ia=[outil("ouvrir_url", url="https://aside.fr/rtx"), "Voilà l'autre."]),
            T("Léa, laisse ta soeur tranquille", "ignoré"),
            T("descends", "geste", "descends"), T("encore", "geste", args={"action": "descendre"}), T("plus bas", "geste"),
            T("ouvre le deuxième résultat", "ouvrir_url", args={"url": "https://aside.fr/rtx"}),
            T("ferme l'onglet", "geste", args={"action": "onglet_fermer"}),
            T("rouvre-le", "geste", ia=[outil("geste", action="onglet_rouvrir"), "Je le rouvre."]),
            T("merci beaucoup", "veille"), T("on mange quoi ce soir ?", "en veille"))
    assert j.f.crans and [a["url"] for n, a in j.effets if n == "ouvrir_url"] == ["https://ldlc.fr/rtx", *["https://aside.fr/rtx"] * 2]


def test_04_word_dictee_puis_mise_en_forme():
    j = Journee()
    j.jouer(T("Jarvis, va sur Word", "geste", "Word"),
            T("montre les numéros", "numeros", "3 numéros", "numeros"),
            T("prends la dictée", dit="Vas-y, je tape.*5 mots",                 # les étiquettes ne restent pas sur la page
              dicte=["Bonjour Paul,", "je viens demain à deux heures.", "efface ça", "je viens lundi.", "fin de dictée"]),
            T("sélectionne tout", "geste"),
            T("mets en gras", "raccourci_clavier", "gras", ia=[outil("raccourci_clavier", touches="ctrl+g"), "C'est en gras."]),
            T("annule ça", "annuler", "^Annulé : mise en forme dans Word"),
            T("va à la ligne", "geste"), T("tape à bientôt Paul", "taper_texte", "Texte tapé dans Word"),
            T("non, annule ça", "annuler", "Annulé : texte tapé"),
            T("Hugo, pose ça.", "ignoré"),
            T("descends tout seul", "geste", "dis stop", "defile"),
            T("reprends la dictée", dit="1 mot", dicte=["PS.", "fin de dictée"]),       # la page ne bouge plus sous le curseur
            T("annule ça", "annuler", "Annulé : la dictée"),
            T("enregistre", "geste", "Word"))
    assert j.dicte == "Bonjour Paul, je viens lundi." and j.f.textes == ["à bientôt Paul"]
    assert j.f.touches == ["ctrl+a", "ctrl+g", "ctrl+z", "entree", "ctrl+z", "ctrl+s"], j.f.touches


def test_05_tri_de_fichiers_puis_annulation():
    j = Journee()
    M.telechargements()
    noms = lambda: sorted(x.name for x in (M.RACINE / "Downloads").iterdir())   # noqa: E731
    avant = noms()
    j.jouer(T("Jarvis, combien de PDF dans mes téléchargements ?", "trier_fichiers", "^5 PDF"),
            T("déplace les PDF de plus de 5 Mo de mes téléchargements dans Documents Archives", "trier_fichiers", "^3 PDF déplacés"),
            T("euh non, annule ça", "annuler", "^Annulé : 3 PDF"),
            T("range mes téléchargements", "trier_fichiers", "^6 fichiers rangés"),
            T("annule", "annuler", "^Annulé : 6 fichiers"),
            T("retiens que Paul arrive lundi", "memoriser", "noté"),
            T("monte le son", "volume"),
            T("annule ça", "annuler volume", "rebaissé",                        # ni le souvenir, ni le tri : le son
              ia=[outil("annuler"), outil("volume", action="baisser"), "J'ai rebaissé le son."]),
            T("la maîtresse elle a dit qu'on allait à la piscine", "ignoré"),
            T("ouvre le dernier PDF", "fichier_recent"),
            T("merci", "veille"))
    assert noms() == avant and any("Paul arrive lundi" in f["texte"] for f in extras.load_facts())
    assert [ok for n, _, ok in j.tours[7].outils] == [False, True]


def test_06_chrome_par_numeros():
    j = Journee()
    j.jouer(T("Jarvis, va sur Chrome", "geste"), T("montre les numéros", "numeros", "3 numéros", "numeros"),
            T("non merci", "numeros", "caché"),                                 # répond aux numéros, n'endort pas
            T("clique sur connexion", "cliquer", "Connexion"), T("montre les numéros", "numeros", etat="numeros"),
            T("trois", "numeros", "Aide", pause=15),                            # il a pris le temps de regarder
            T("grille", "numeros", etat="numeros"), T("cinq", "numeros", "5", "numeros"), T("clique", "numeros", "Cliqué"),
            T("deux", "ignoré"),
            T("onglet suivant", "geste"), T("encore", "geste", args={"action": "onglet_suivant"}),
            T("les numéros", "numeros", etat="numeros"), T("rien", "numeros", "caché"),
            T("stop", "veille"))
    assert len(j.f.clics) == 3 and j.f.touches == ["ctrl+tab"] * 2


def test_07_defilement_stop_et_pieces_bruyantes():
    j = Journee()
    j.jouer(T("Jarvis, descends tout seul", "geste", "dis stop", "defile"), T("plus vite", "geste", etat="defile"),
            T("la maîtresse elle a dit que c'est demain", "ignoré", etat="defile", pause=12),
            T("tu peux me passer le sel ?", "ignoré", etat="defile", pause=30),
            T("stop", "geste", "J'arrête", pause=40),
            T("quelle heure est-il ?", dit="Il est"),
            T("Jarvis, continue de descendre", "geste", etat="defile"),
            T("c'est bon", "geste", "J'arrête"), T("stop", "veille"), T("descends", "en veille"))


def test_08_video_vlc():
    j = Journee()
    M.pose("Videos/2026/vacances-ete-2026.mp4", 1, 100)
    j.jouer(T("Jarvis, lance la vidéo des vacances avec VLC à partir de la seconde 14", "lire_media", "VLC lit vacances"),
            T("mets la à droite", "geste", "VLC"), T("mets-la en plein écran", "geste"), T("pause", "media", "en pause"),
            T("monte le son", "volume"), T("encore un peu", "volume"), T("reprends", "media", "Ça repart"),
            T("c'est qui l'acteur ?", dit="sais pas", ia="Je ne sais pas."),
            T("encore", "ignoré"),                                              # pas le volume : il a parlé d'autre chose
            T("pause", "media"), T("continue", "media", "Ça repart"),
            T("mets la musique plus fort", "volume"), T("encore", "volume"), 
            T("ferme la vidéo", "geste", "VLC"))                                # le lecteur, pas le dossier Vidéos
    assert [a["action"] for n, a in j.effets if n == "volume"] == ["monter"] * 4 and 30 not in j.f.f
    assert len([1 for n, _ in j.effets if n == "vlc"]) == 1


def test_09_rappels_proposes_et_poses():
    j = Journee()
    j.jouer(T("Jarvis, mets un minuteur de 10 minutes pour les pâtes", "minuteur"), T("il reste combien ?", "gerer_rappels", "10 minutes"),
            T("rappelle-moi d'appeler Paul demain à 9 heures", "rappel", "demain à 9 h"),
            T("annule ça", "annuler", "Annulé : rappel « appeler Paul »"), T("annule le minuteur", "gerer_rappels", "pâtes"),
            T("merci", "veille"),
            T("Jarvis, non merci", "rappel_propose", "pas de rappel", avant=propose("j'ai rendez-vous chez le garagiste demain à 10 heures")),
            T("oui", dit="Oui quoi", ia="Oui quoi ?"),
            T("merci", "veille"),
            T("Jarvis, annule", "rappel_propose", "pas de rappel", avant=propose("je dois appeler le notaire demain à 11 heures")),
            T("merci", "veille"),
            T("Jarvis, oui", "rappel_propose", "je te le rappelle", avant=propose("il faut que je sorte les poubelles demain soir")),
            T("il reste combien ?", "gerer_rappels", "poubelles"), T("non", dit="Non quoi", ia="Non quoi ?"))
    assert len(extras._timers) == 1


def test_10_rappel_propose_pendant_un_brouillon():
    j = Journee()
    j.jouer(T(POUR_HELENE, "ecrire_mail", PAS_PARTI, "brouillon", cote=[MAIL_15H], reponses=[""]),
            T("merci", "veille", etat="brouillon"),
            T("Jarvis, oui", "rappel_propose", "je te le rappelle", "brouillon",        # le rappel, pas le mail
              avant=propose("j'ai rendez-vous chez le garagiste demain à 10 heures")),
            T("envoie", "suite_mail", "C'est envoyé à Hélène"),
            T("Jarvis, raconte-moi une blague", dit="pingouin", ia="Un pingouin entre dans un bar."),
            T("retiens que le code du portail est 4512", "memoriser"), T("oublie ça", "oublier", "4512"),
            T("qu'est-ce que tu sais sur le portail ?", dit="rien", ia="Je n'ai rien là-dessus."),
            T("stop", "veille"))
    assert len(j.envois) == 1 and len(extras._timers) == 1 and not extras.load_facts()


def test_11_projet_memoire_et_changement_brusque():
    import tempfile
    j, faits, vrai = Journee(), [], projets.work
    from jarvis import hermes
    etat = hermes.check
    hermes.check = lambda c: {"ok": True, "etat": "ok", "message": ""}
    projets.work = lambda core, p, d: faits.append((p["nom"], d)) or "C'est ajouté."
    try:
        projets.create(j.cfg, "Prisme", dossier=tempfile.mkdtemp())
        projets.create(j.cfg, "Atelier", dossier=tempfile.mkdtemp())
        projets.close()
        j.jouer(T("Jarvis, ouvre le projet Prisme", "projet", "Projet Prisme ouvert"),
                T("ajoute un bouton rouge en haut de la page", dit="ajouté"),
                T("montre les numéros", "numeros", etat="numeros"), T("annule", "numeros", "caché"),
                T("c'est quoi la capitale du Pérou ?", dit="Lima", ia="Lima."),
                T("retiens que Paul habite à Caen", "memoriser"), T("qu'est-ce que tu sais sur Paul ?", "lire_memoire", "Caen"),
                T("non, c'est Lyon", "corriger_souvenir", "habite à Lyon"),
                T("qu'est-ce que je t'ai dit sur Paul ?", dit="Lyon", ia="Qu'il habite à Lyon."),
                T("ouvre le projet Atelier", "projet", "Atelier ouvert"), T("ferme le projet", "projet", "fermé"),
                T("reviens en arrière", "geste", args={"action": "page_precedente"}),
                T("coupe le son", "volume"), T("merci", "veille"))
    finally:
        hermes.check, projets.work = etat, vrai
        projets.close()
    assert faits == [("Prisme", "ajoute un bouton rouge en haut de la page")]


def test_12_lequel_ne_vole_pas_la_reponse():
    j = Journee()
    for n in ("Travaux/devis garage janvier", "Impots/devis garage fevrier", "Travaux/photos toit nord", "Impots/photos toit sud"):
        M.pose(f"Documents/{n}/a.txt")
    carte_pc.actualiser()
    j.jouer(T("Jarvis, ouvre le dossier devis garage", dit="Lequel", etat="choix"),
            T("cherche le prix de la RTX 5090 sur internet", "repondre_web", "2 ?349", ia="2 349 euros."),
            T("le premier", "ouvrir_url", "Voilà", ia=[outil("ouvrir_url", url="https://ldlc.fr/rtx"), "Voilà."]),      # le résultat
            T("ouvre le dossier devis garage", dit="Lequel", etat="choix"), T("montre les numéros", "numeros", etat="numeros"),
            T("deux", "numeros", "Connexion"),
            T("ouvre le dossier photos toit", dit="Lequel", etat="choix"), T("laisse tomber", dit="D'accord"),
            T("ouvre le dossier photos toit", dit="Lequel", etat="choix"), T("Hugo, viens manger !", "ignoré", etat="choix"),
            T("le deuxième", "ouvrir_fichier", "toit"), T("bonne nuit", "veille"))
    assert len([1 for n, _ in j.effets if n == "ouvrir_fichier"]) == 1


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
                traceback.print_exc()
                print(f"ECHEC {name} {type(e).__name__} {e}")
    print(f"{fails} échec(s)" if fails else "TOUS LES TESTS PASSENT")
    sys.exit(1 if fails else 0)
