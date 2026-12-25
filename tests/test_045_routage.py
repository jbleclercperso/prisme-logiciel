"""Jarvis 0.45 « routage » : banc de l'aiguillage, ordres enchaînés, mode avec un oui, rappels et réveils, heure ailleurs,
météo d'un jour précis. Lancer : python tests/test_045_routage.py"""
import contextlib
import datetime as dt
import io
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import banc_routage as banc  # noqa: E402
from jarvis import config as C, core as K, direct, hermes, projets, tools  # noqa: E402
from jarvis.tools import encadres, extras, horloge, registry  # noqa: E402

CFG = C.load_config()
CFG["cerveau"]["fournisseur"] = "ollama"
CFG["ville"] = "Lyon"
SEUIL, SEUIL_PIEGES = 0.98, 0.99
NOW = banc.NOW


class FauxCerveau:
    model = "essai"

    def __init__(self, repond=lambda t: "Voilà ma réponse."):
        self.demandes, self.repond, self.on_text = [], repond, None

    def ask(self, text):
        self.demandes.append(text)
        r = self.repond(text)
        if self.on_text:
            self.on_text(r)
        return r

    def reload_tools(self): pass
    def reset(self): pass


@contextlib.contextmanager
def coeur(outils: dict, repond=lambda t: "Voilà ma réponse."):
    """Un vrai Core, un faux cerveau, des outils remplacés ; rien n'est écrit dans data/."""
    vieux, data = K.make_brain, C.DATA
    saved = {n: registry.TOOLS[n].func for n in outils}
    K.make_brain = lambda config, on_tool=None: FauxCerveau(repond)
    C.DATA = K.DATA = Path(tempfile.mkdtemp(prefix="jarvis-045-"))
    appels = []

    def faux(nom, sortie):
        def f(**a):
            appels.append((nom, a))
            return sortie(a) if callable(sortie) else sortie
        return f
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            c = K.Core(CFG)
            for n, sortie in outils.items():
                registry.TOOLS[n].func = faux(n, sortie)
            c.config = {**CFG, "rappel_automatique": False, "projets": {**CFG["projets"], "actif": False},
                        "hermes": {**CFG["hermes"], "actif": False}}
            c.confirm = lambda q, d="": False                   # jamais de question au clavier pendant l'essai
            registry.runtime.confirm = lambda q, d="": c.confirm(q, d)
            yield c, appels
    finally:
        K.make_brain, C.DATA, K.DATA = vieux, data, data
        for n, f in saved.items():
            registry.TOOLS[n].func = f


# --------------------------------------------------------------------------- le banc
def test_banc_au_dessus_du_seuil():
    r = banc.mesurer()
    assert r["total"] >= 400 and r["pieges"] >= 120, r
    faux = "\n".join(f"{p} : attendu {a}, pris {v} ({f})" for p, a, v, f, _ in r["ecarts"])
    assert r["taux"] >= SEUIL, f"{r['taux']:.3f}\n{faux}"
    assert r["pieges_justes"] / r["pieges"] >= SEUIL_PIEGES, faux
    assert r["median_ms"] < 20, r["median_ms"]


def test_chaque_outil_vise_existe():
    """Tous les ordres du banc visent un outil réel, avec des paramètres et des actions qu'il connaît."""
    vus = set()
    with banc.faux_pc() as cfg:
        for phrase, voie, _ in banc.lire():
            if not voie.startswith("direct"):
                continue
            with contextlib.redirect_stdout(io.StringIO()):
                suite = direct.enchainer(phrase, cfg, now=NOW)
            for o in suite.ordres if suite else []:
                if not o.tool:
                    assert o.reply, phrase
                    continue
                t = registry.TOOLS[o.tool]
                assert set(o.args) <= set(t.params) and set(t.required) <= set(o.args), (phrase, o.tool, o.args)
                for k, v in o.args.items():
                    enum = t.params[k].get("enum")
                    assert not enum or v in enum, (phrase, k, v, enum)
                vus.add(o.tool)
    assert {"gerer_rappels", "rappel", "alimentation", "lire_emails", "ouvrir_url", "recherche_navigateur", "volume"} <= vus


# --------------------------------------------------------------------------- nettoyage, mode
def test_nettoyage_du_debut():
    for dit, sec in (("Euh, bon alors Jarvis, ouvre Chrome", "ouvre Chrome"),
                     ("Est-ce que tu peux m'ouvrir le bloc-notes s'il te plaît ?", "ouvre moi le bloc-notes?"),
                     ("Je voudrais que tu mettes le son à 30", "mets le son à 30"), ("Tu m'ouvres Word ?", "ouvre moi Word ?"),
                     ("Il faut que tu fermes Chrome", "ferme Chrome"), ("Mais le son à 30", "mets le son à 30"),
                     ("Ouvre Chrome là", "ouvre Chrome")):
        assert direct.nettoyer(dit) == sec, (dit, direct.nettoyer(dit))
    assert direct.nettoyer("Et il pleut encore") == "Et il pleut encore"
    assert direct.nettoyer("Ferme-la").lower().startswith("ferme-la")            # « la » n'est pas « là »
    assert direct.match("Tu peux fermer Chrome", CFG, shortcuts={}) is None       # sans carte : pas de fermeture devinée
    assert direct.CLOSE.match("fermer chrome")["x"] == "chrome"                   # et non « r chrome »


def test_passage_en_ligne_seulement_avec_un_oui():
    questions, modes = [], []
    with coeur({}) as (c, _):
        c.set_mode = lambda k: modes.append(k) or f"C'est fait : {k}."
        c.confirm = lambda q, d="": questions.append(q) or False
        assert c.ask("Reviens sur Claude.") == "D'accord, je reste en local." and not modes and len(questions) == 1
        assert c.ask("Passe en mode mixte.") == "D'accord, je reste en local." and not modes
        c.confirm = lambda q, d="": True
        assert c.ask("Reviens sur Claude.") == "C'est fait : forfait." and modes == ["forfait"]
        questions.clear()
        c.confirm = lambda q, d="": questions.append(q) or False
        c.ask("Passe en local")
        assert modes[-1] == "ollama" and not questions                            # revenir en local : sans question
        n = len(modes)
        for phrase in ("Mets du Claude François.", "On va chez Claude demain.", "Va voir en ligne le prix du vélo."):
            assert c.ask(phrase) == "Voilà ma réponse.", phrase
        assert len(modes) == n and not questions
        # même si le modèle se trompe d'outil : la question est posée, rien ne bascule
        registry.runtime.phrase = "Mets du Claude François."
        registry.runtime.config, vieux = c.config, registry.runtime.config
        try:
            assert tools.execute("reglages", {"action": "changer", "reglage": "cerveau", "valeur": "forfait"}).startswith("D'accord")
            assert tools.execute("profil_modele", {"action": "changer", "profil": "claude"}).startswith("D'accord")
        finally:
            registry.runtime.config = vieux
        assert len(modes) == n and len(questions) == 2


# --------------------------------------------------------------------------- ordres enchaînés
def test_enchainement_dans_le_coeur():
    vus = []
    with coeur({"volume": "Volume : ok.", "ouvrir_url": "Ouvert."}) as (c, appels):
        c.observers.append(lambda k, t: vus.append((k, t)))
        assert c.ask("Monte le son puis va sur YouTube.") == "Volume monté. J'ouvre YouTube."
        assert [n for n, _ in appels] == ["volume", "ouvrir_url"] and not c.brain.demandes and c.voie == "direct"
        # début direct, suite au cerveau : lui seul, prévenu de ce qui est fait, et la voix part tout de suite
        appels.clear(); vus.clear()
        flux = []
        r = c.ask("Mets le son à 20 et raconte-moi une blague.", stream=flux.append)
        assert r == "Volume à 20 %. Voilà ma réponse." and flux == ["Volume à 20 %. ", "Voilà ma réponse."], (r, flux)
        assert appels == [("volume", {"action": "niveau", "niveau": 20})] and len(c.brain.demandes) == 1
        d = c.brain.demandes[0]
        assert d.endswith("]\nraconte-moi une blague.") and "« Mets le son à 20 » → Volume à 20 %." in d, d
        assert [t for k, t in vus if k == "vous"] == ["Mets le son à 20 et raconte-moi une blague."]
        assert [t for k, t in vus if k == "jarvis"] == ["Volume à 20 %.", "Voilà ma réponse."]
        assert registry.runtime.phrase == "raconte-moi une blague." and not c.reste and not c._en_suite


def test_echec_au_milieu_rien_de_perdu():
    with coeur({"volume": "Volume : ok.", "ouvrir_url": "ERREUR : pas de navigateur", "media": "ok"}) as (c, appels):
        r = c.ask("Monte le son, va sur YouTube et mets pause.")
        assert r == "Volume monté. Voilà ma réponse."
        assert [n for n, _ in appels] == ["volume", "ouvrir_url"]                 # rien n'est refait derrière
        assert "va sur YouTube, puis mets pause" in c.brain.demandes[-1]
        appels.clear()
        c.ask("Va sur YouTube et monte le son.")                                  # le premier échoue : toute la phrase
        assert c.brain.demandes[-1].endswith("Va sur YouTube et monte le son.") and [n for n, _ in appels] == ["ouvrir_url"]


def test_bavardage_laisse_de_cote_et_note():
    with coeur({"volume": "ok"}) as (c, appels):
        assert c.ask("Monte le son, on entend rien du tout ici") == "Volume monté." and len(appels) == 1
        c.ask("Merci")
        assert "dit aussi, non traité : « on entend rien du tout ici »" in c.brain.demandes[-1]
    with banc.faux_pc() as cfg:
        s = direct.enchainer("ouvre mes téléchargements déjà tout ce que je lance dans mes projets c'est fou", cfg)
        assert len(s.ordres) == 1 and not s.reste and s.ignore                    # 0.44 : pas d'action tirée du bavardage
        for phrase in ("Ouvre Chrome mais en navigation privée.", "Et la météo, parce que je vais à Paris demain."):
            assert direct.enchainer(phrase, cfg) is None, phrase                  # la suite change l'ordre : au cerveau
        s = direct.enchainer("C'est trop fort. Baisse le son.", cfg)
        assert len(s.ordres) == 1                                                 # pas deux fois
    assert direct.ensemble(["J'ouvre Word.", "J'ouvre Excel.", "J'ouvre Outlook.", "Volume monté."]) \
        == "J'ouvre Word, Excel et Outlook. Volume monté."


def test_eteindre_demande_toujours():
    questions = []
    with coeur({"alimentation": "eteindre dans 30 secondes."}) as (c, appels):
        c.confirm = lambda q, d="": questions.append(q) or False
        assert c.ask("Éteins le PC.") == "D'accord, je ne fais rien." and not appels and len(questions) == 1
        c.confirm = lambda q, d="": True
        assert "annule l'extinction" in c.ask("Éteins le PC dans une heure.")
        assert appels == [("alimentation", {"action": "eteindre", "minutes": 60})]
    assert direct.match("Éteins la machine", CFG, shortcuts={}) is None            # la machine à laver ?


def test_repete_et_continue():
    longue = "Il était une fois un marin breton."
    with coeur({}, lambda t: longue) as (c, _):
        K.DERNIERE.update(texte="", dit="", t=0.0)
        c.ask("Raconte une histoire")
        assert c.ask("Répète.") == longue and len(c.brain.demandes) == 1
        c.emit("jarvis", K.INTERROMPU)
        assert c.ask("Qu'est-ce que tu as dit ?") == longue                        # pas « (interrompu) »
        c.ask("Continue.")
        assert len(c.brain.demandes) == 2                                          # la suite de l'histoire : au cerveau
        c.coupee = True
        assert c.ask("Continue.") == longue and not c.coupee and len(c.brain.demandes) == 2


# --------------------------------------------------------------------------- rappels, réveils, heures
def test_rappels_jour_annulation_reste():
    saved, extras.REMINDERS_FILE = extras.REMINDERS_FILE, Path(tempfile.mkdtemp()) / "rappels.json"
    avant = list(extras._timers)
    extras._timers.clear()
    try:
        demain = dt.date.today() + dt.timedelta(days=1)
        assert "Rappel programmé" in tools.execute("rappel", {"heure": "09:00", "message": "Rappel : payer.", "jour": "demain"})
        w, msg, _ = extras._timers[0]
        assert w.date() == demain and (w.hour, w.minute) == (9, 0) and msg == "Rappel : payer."
        assert tools.execute("rappel", {"heure": "09:00", "message": "x", "jour": "2020-01-01"}).startswith("ERREUR")
        assert tools.execute("rappel", {"heure": "09:00", "message": "x", "jour": "un de ces jours"}).startswith("ERREUR")
        tools.execute("minuteur", {"secondes": 300, "message": "Le minuteur de 5 minutes est terminé : le riz."})
        tools.execute("minuteur", {"secondes": 900, "message": "Le minuteur de 15 minutes est terminé."})
        dit = tools.execute("gerer_rappels", {"action": "reste", "quoi": "minuteur"})
        assert dit.startswith("Il reste ") and "le minuteur de 5 minutes pour le riz" in dit, dit
        dit = tools.execute("gerer_rappels", {"action": "annuler", "quoi": "minuteur"})
        assert dit.startswith("J'ai annulé le minuteur de 5 minutes") and "Il en reste 1" in dit, dit
        assert [m for _, m, _ in extras._timers] == ["Rappel : payer.", "Le minuteur de 15 minutes est terminé."]
        assert "aucun rappel sur" in tools.execute("gerer_rappels", {"action": "annuler", "quoi": "dentiste"})
        assert tools.execute("gerer_rappels", {"action": "annuler", "quoi": "reveil"}) == "Aucun réveil en cours."
        old, registry.runtime.confirm = registry.runtime.confirm, lambda *a: False
        try:
            assert "ne touche à rien" in tools.execute("gerer_rappels", {"action": "annuler", "quoi": "tous"})
            assert len(extras._timers) == 2
            registry.runtime.confirm = lambda *a: True
            assert "2 en tout" in tools.execute("gerer_rappels", {"action": "annuler", "quoi": "tous"}) and not extras._timers
        finally:
            registry.runtime.confirm = old
        # un rappel à plus de 49 jours ne casse pas la minuterie de Python
        loin = dt.datetime.now() + dt.timedelta(days=70)
        extras._schedule(70 * 86400, "Rappel : loin.")
        assert extras._timers[0][2].is_alive() and extras._timers[0][2].interval <= 20 * 86400
        extras._timers.pop()[2].cancel()
        extras._fire("Rappel : loin.", loin)                                       # échéance intermédiaire : reprogrammé
        assert extras._timers and abs((extras._timers[0][0] - loin).total_seconds()) < 5
    finally:
        for x in extras._timers:
            x[2].cancel()
        extras._timers[:] = avant
        extras.REMINDERS_FILE = saved


def test_heures_dites():
    a = lambda t: direct.match(t, CFG, shortcuts={}, now=NOW)                      # noqa: E731
    assert a("Rappelle-moi demain à 3 heures d'appeler Paul").args["heure"] == "15:00"      # l'après-midi, et c'est dit
    assert a("Rappelle-moi demain à 3 heures du matin de couper l'eau").args["heure"] == "03:00"
    assert a("Rappelle-moi de préparer la réunion de demain à 18 heures").args["message"] == "Rappel : préparer la réunion de demain."
    assert a("Réveille-moi à 7 heures").reply == "Réveil mis demain à 7 heures."
    assert a("Réveille-moi à 17 heures").reply == "Réveil mis à 17 heures."
    assert a("Rappelle-moi ce matin de sortir le chien") is None                   # déjà passé : au cerveau
    minuit = time.strptime("2026-12-25 00:00", "%Y-%m-%d %H:%M")
    assert direct.match("Quelle heure est-il ?", CFG, shortcuts={}, now=minuit).reply == "Il est minuit."


def test_heure_ailleurs_sans_base_de_fuseaux():
    """La table de secours (Windows n'a pas tzdata) donne la même heure que la base officielle, été comme hiver."""
    from zoneinfo import ZoneInfo
    for nom, (zone, base, regle) in horloge.LIEUX.items():
        t = dt.datetime(2026, 1, 3, 5)
        while base and t < dt.datetime(2027, 1, 3):
            vrai = t.replace(tzinfo=dt.timezone.utc).astimezone(ZoneInfo(zone)).replace(tzinfo=None)
            assert t + dt.timedelta(minutes=horloge._decalage(int(base), regle, t)) == vrai, (nom, t)
            t += dt.timedelta(hours=49)
    import builtins
    vrai_import = builtins.__import__

    def sans(nom, *a, **k):
        if nom == "zoneinfo":
            raise ImportError(nom)
        return vrai_import(nom, *a, **k)
    builtins.__import__ = sans
    try:
        assert horloge.heure_ailleurs("new york", dt.datetime(2026, 7, 1, 12)) == dt.datetime(2026, 7, 1, 8)
        assert horloge.heure_ailleurs("maroc", dt.datetime(2026, 7, 1, 12)) is None         # règles changeantes : cerveau
    finally:
        builtins.__import__ = vrai_import
    assert horloge.heure_ailleurs("la gare", dt.datetime(2026, 7, 1, 12)) is None


def test_meteo_jour_precis():
    base = dt.date(2026, 12, 25)                                                   # vendredi
    jours = [(base + dt.timedelta(days=i)).isoformat() for i in range(8)]
    raw = {"current": {"temperature_2m": 5, "apparent_temperature": 3, "weather_code": 3, "wind_speed_10m": 10},
           "hourly": {"time": [f"{d}T{h:02d}:00" for d in jours for h in range(24)], "temperature_2m": [4] * 192,
                      "weather_code": [3] * 192, "precipitation_probability": [0] * 192},
           "daily": {"time": jours, "weather_code": [3, 61, 0, 3, 3, 3, 3, 3], "temperature_2m_min": list(range(8)),
                     "temperature_2m_max": list(range(10, 18)), "precipitation_probability_max": [0, 80, 0, 0, 0, 0, 0, 0]}}
    now = dt.datetime(2026, 12, 25, 14)
    dit = lambda q, n=now, nom="Lyon": encadres.phrase_meteo(encadres.meteo_depuis(raw, {"name": nom}, q, n))    # noqa: E731
    assert dit("lundi").startswith("Lundi à Lyon : ") and "de 3 à 13 degrés" in dit("lundi")
    w = dit("week-end")
    assert w.startswith("À Lyon, demain ") and "80 % de risque de pluie" in w and "dimanche" in w and "de 1 à" not in w, w
    assert dit("aujourd'hui", nom="Le Havre").startswith("Au Havre, 5 degrés")
    assert dit("après-demain").startswith("Dimanche à Lyon")
    assert encadres.jour_vise("week-end", dt.date(2026, 12, 27)) == 0              # déjà dimanche


def test_mails_dits():
    texte = ("[m1] De : \"Claire Martin\" <claire@exemple.fr>\nSujet : Réunion de demain\nDate : x\nBonjour\n\n"
             "[m2] De : EDF <no-reply@edf.fr>\nSujet : Votre facture\nDate : x\nMontant")
    assert direct._dire_mails(texte) == "2 mails : Claire Martin, « Réunion de demain » ; EDF, « Votre facture »."
    assert direct._dire_mails("Aucun e-mail.") == "Aucun nouveau mail."
    with coeur({"lire_emails": lambda a: texte}) as (c, appels):
        assert c.ask("Lis-moi mes mails").startswith("2 mails") and appels[0][1] == {"nombre": 5}
    with coeur({"lire_emails": "ERREUR : pas de compte"}) as (c, _):
        assert c.ask("Lis-moi mes mails") == "Voilà ma réponse."                   # le cerveau explique


# --------------------------------------------------------------------------- projets, Hermes
def test_projets_et_hermes():
    for q in ("Comment on code un site web ?", "Fais-moi un jeu de mots.", "Écris un programme de musculation.",
              "J'ai créé un site l'an dernier.", "C'est quoi un modèle 3D ?"):
        assert projets.route(q, CFG) is None and hermes.route(q, CFG) is None, q
    for o in ("Tu peux me créer un site web pour le bateau ?", "Écris un programme de gestion des stocks",
              "Crée-moi un programme de facturation"):
        assert projets.route(o, CFG)[0] == "creer" and hermes.route(o, CFG), o
    ouvert, projets.current = projets.current, lambda *a, **k: {"nom": "essai", "id": "1"}
    try:
        assert projets.route("Ajoute un bouton rouge", CFG)[0] == "suite"
        for q in ("Corrige le texte de mon mail", "Change la musique", "Ajoute un rendez-vous demain à 15 heures"):
            assert projets.route(q, CFG) is None, q
    finally:
        projets.current = ouvert


def test_hermes_absent_une_seule_attente():
    n, check = [], hermes.check
    hermes.check = lambda config, **k: n.append(1) or {"ok": False, "etat": "arrete", "message": "x", "local": True, "modele": ""}
    try:
        with coeur({}) as (c, _):
            c.config = {**CFG, "rappel_automatique": False}
            assert c.ask("Crée-moi un programme de facturation") == "Voilà ma réponse." and len(n) == 1, n
    finally:
        hermes.check = check


# --------------------------------------------------------------------------- relecture du lot : défauts trouvés en l'attaquant
def test_extinction_accord_meme_si_le_modele_decide():
    """Confirmations coupées (réglage de JB) : éteindre demande quand même, une seule fois, et dit la vérité ensuite."""
    from jarvis.tools import system
    questions, codes, lances = [], [], []
    vieux = system.IS_WIN, system._shutdown, registry.runtime.config
    with coeur({}) as (c, _):
        try:
            registry.runtime.config = c.config = {**c.config, "securite": {"confirmations": False}}
            system.IS_WIN = True
            system._shutdown = lambda *a: lances.append(a) or (codes.pop(0) if codes else 0)
            c.confirm = lambda q, d="": questions.append(q) or False
            r = tools.execute("alimentation", {"action": "eteindre", "minutes": 5})
            assert r.startswith("Action annulée") and questions == ["J'éteins le PC dans 5 minutes ?"] and not lances
            c.confirm = lambda q, d="": questions.append(q) or True
            questions.clear()
            assert c.ask("Éteins le PC").startswith("J'éteins le PC dans 30 secondes") and len(questions) == 1
            assert lances == [("/s", "/t", "30")] and registry.accorde.outil == ""
            lances.clear(); codes[:] = [1190, 0, 0]                     # déjà prévu : remplacé
            assert not tools.execute("alimentation", {"action": "redemarrer", "minutes": 2}).startswith("ERREUR")
            assert lances == [("/r", "/t", "120"), ("/a",), ("/r", "/t", "120")]
            codes[:] = [5]                                              # refusé par Windows : jamais « j'éteins »
            assert tools.execute("alimentation", {"action": "eteindre"}).startswith("ERREUR")
            codes[:] = [1116]
            assert "Aucune extinction" in tools.execute("alimentation", {"action": "annuler"})
        finally:
            system.IS_WIN, system._shutdown, registry.runtime.config = vieux


def test_minuteur_du_modele_et_doublons():
    saved, extras.REMINDERS_FILE = extras.REMINDERS_FILE, Path(tempfile.mkdtemp()) / "rappels.json"
    avant = list(extras._timers)
    extras._timers.clear()
    try:
        tools.execute("minuteur", {"secondes": 600, "message": "Les pâtes sont prêtes."})       # message libre du modèle
        tools.execute("rappel", {"heure": "09:00", "message": "acheter un réveil", "jour": "demain"})
        assert tools.execute("gerer_rappels", {"action": "annuler", "quoi": "réveil"}) == "Aucun réveil en cours."
        assert "le minuteur « Les pâtes sont prêtes »" in tools.execute("gerer_rappels", {"action": "reste", "quoi": "minuteur"})
        for x in extras._timers:
            x[2].cancel()
        extras._timers.clear()
        extras.restore_reminders()                                      # relancé : il reste un minuteur
        assert len(horloge.en_attente("minuteur")) == 1 and len(horloge.en_attente("rappel")) == 1
        assert tools.execute("gerer_rappels", {"action": "annuler", "quoi": "tous les rappels"}).startswith("J'ai annulé")
        assert len(extras._timers) == 1
        # échéance intermédiaire d'un rappel lointain : enregistré une fois, pas deux
        extras._timers[0][2].cancel()
        extras._timers.clear()
        loin = dt.datetime.now() + dt.timedelta(days=70)
        t = extras.threading.Timer(0.01, extras._fire, args=["Rappel : loin.", loin])
        t.genre = "rappel"
        extras._timers.append((loin, "Rappel : loin.", t))
        t.start(); t.join()
        assert len(extras._timers) == 1 and extras.REMINDERS_FILE.read_text(encoding="utf-8").count("loin") == 1
    finally:
        for x in extras._timers:
            x[2].cancel()
        extras._timers[:] = avant
        extras.REMINDERS_FILE = saved


def test_meteo_jour_inconnu_pas_celle_d_aujourd_hui():
    ven, sam = dt.date(2026, 12, 25), dt.date(2026, 12, 26)
    for q, d, n in (("samedi", ven, 1), ("samedi prochain", ven, 8), ("samedi prochain", sam, 7), ("lundi matin", ven, 3),
                    ("ce week-end", ven, 1), ("week-end prochain", ven, 8), ("après-demain", ven, 2), ("2026-12-28", ven, 3),
                    ("demain soir", ven, 1), ("ce soir", ven, 0), ("semaine", ven, 0), ("", ven, 0)):
        assert encadres.jour_vise(q, d) == n, (q, encadres.jour_vise(q, d))
    for q in ("à Pâques", "2026-12-01"):
        try:
            encadres.jour_vise(q, ven)
        except LookupError:
            continue
        raise AssertionError(q)


def test_phrase_bouclee_ne_bloque_pas():
    """La transcription boucle parfois (« merci merci merci… ») : l'aiguillage doit rester immédiat."""
    with banc.faux_pc() as cfg:
        for mot in ("merci ", "s'il te plaît ", "ouvre Word et ", "euh ", "cent ", "9 heures "):
            t0 = time.monotonic()
            with contextlib.redirect_stdout(io.StringIO()):
                banc.voie((mot * 400)[:390] + "x", cfg)
                projets.route((mot * 900)[:3000] + "x", cfg)
            assert time.monotonic() - t0 < 1.5, mot


def test_demandes_simultanees_et_cerveau_en_panne():
    import threading
    with coeur({"volume": "ok"}, lambda t: "Fin " + t[-1:]) as (c, _):
        recu = {}
        fils = [threading.Thread(target=lambda i=i: recu.__setitem__(i, c.ask(f"Monte le son et raconte-moi l'histoire {i}")))
                for i in range(5)]
        [f.start() for f in fils]
        [f.join() for f in fils]
        assert recu == {i: f"Volume monté. Fin {i}" for i in range(5)}, recu

        def panne(_):
            raise RuntimeError("panne")
        c.brain.repond, vus = panne, []
        try:
            c.ask("Monte le son et raconte-moi une blague")
        except RuntimeError:
            pass
        c.brain.repond = lambda t: "Voilà."
        c.observers.append(lambda k, t: vus.append(k))
        assert c.ask("Raconte") == "Voilà." and vus.count("vous") == 1 and not c._en_suite and not c.reste


if __name__ == "__main__":
    import traceback
    rate = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok ", name)
            except Exception:
                rate += 1
                print("ÉCHEC", name)
                traceback.print_exc()
    print("TOUS LES TESTS PASSENT" if not rate else f"{rate} échec(s)")
    sys.exit(1 if rate else 0)
