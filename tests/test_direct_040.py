"""0.40 : ordres directs au maximum, carte du PC tolérante aux fautes, encadrés premium, second cerveau.

Lancer : python tests/test_direct_040.py (chaque test est indépendant ; un résumé OK / ÉCHEC à la fin)."""
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import artefacts, carte_pc, config as C, direct, second_cerveau as S, tools  # noqa: E402
from jarvis.tools import encadres as E  # noqa: E402

CFG = C.load_config()
CFG["ville"] = ""
tools.runtime.config = CFG
artefacts._sauver = lambda item: None               # pas de fiche écrite dans data/fiches pendant les essais
TMP = Path(tempfile.mkdtemp(prefix="jarvis040-"))
carte_pc.CHEMIN_USAGE = TMP / "carte_pc.json"
carte_pc.CHEMIN_CACHE = TMP / "carte_pc_cache.json"
H = r"C:\Users\Test"


def E_(nom, genre, chemin, alias=(), source="connu"):
    return carte_pc._entree(nom, genre, chemin, source, list(alias), cible=nom if genre == "app" else "")


CARTE = [
    E_("Documents", "dossier", H + r"\Documents", ["mes documents"]),
    E_("Téléchargements", "dossier", H + r"\Downloads", ["downloads"]),
    E_("Images", "dossier", H + r"\Pictures", ["photos"]),
    E_("Vidéos", "dossier", H + r"\Videos"),
    E_("Musique", "dossier", H + r"\Music"),
    E_("Bureau", "dossier", H + r"\Desktop", ["desktop"]),
    E_("ComfyUI", "dossier", H + r"\Comfy\ComfyUI", source="comfy"),
    E_("Sorties de ComfyUI", "dossier", H + r"\Comfy\output", ["sorties comfy", "output comfy"], "comfy"),
    E_("ComfyStudio", "dossier", H + r"\ComfyStudio", ["dossier du studio"], "comfy"),
    E_("NapBuild", "dossier", H + r"\Projets\NapBuild", source="perso"),
    E_("Projets", "dossier", H + r"\Projets", source="perso"),
    E_("Comfy Desktop", "app", r"C:\Menu\Comfy Desktop.lnk"),
    E_("NapBuild", "app", r"C:\Menu\NapBuild.lnk"),
    E_("Google Chrome", "app", r"C:\Menu\Google Chrome.lnk"),
    E_("Word", "app", r"C:\Menu\Word.lnk"),
    E_("Telegram", "app", r"C:\Menu\Telegram.lnk"),
    E_("facture_garage", "fichier", H + r"\Documents\facture_garage.pdf", ["facture_garage.pdf"], "recent"),
    E_("image_00015_", "fichier", H + r"\Pictures\image_00015_.png", ["image_00015_.png"], "index"),
]


def installer():
    carte_pc._installer(json.loads(json.dumps(CARTE)))
    carte_pc._etat["t"] = time.time() + 3600             # pas de reconstruction en fond pendant les essais
    carte_pc.vider_choix()
    carte_pc.CHEMIN_USAGE.unlink(missing_ok=True)


def m(text, **kw):
    installer() if kw.pop("reset", True) else None
    return direct.match(text, CFG, carte=True, **kw)


# --------------------------------------------------------------------------- texte, phonétique
def test_normalisation_et_phonetique():
    assert carte_pc.normaliser("Mes Vidéos") == "video"
    assert carte_pc.normaliser("le dossier des Téléchargements") == "telechargement"
    assert carte_pc.genre_demande("le dossier documant") == "dossier"
    assert carte_pc.genre_demande("l'application Word") == "app"
    same = [("documant", "Documents"), ("telecharjement", "Téléchargements"), ("confit", "comfy"), ("foto", "photo"),
            ("musik", "musique"), ("vidéo", "videos"), ("kalkulatrisse", "calculatrice")]
    for a, b in same:
        assert carte_pc.phonetique(a) == carte_pc.phonetique(b), (a, b, carte_pc.phonetique(a), carte_pc.phonetique(b))
    assert carte_pc.phonetique("documents") != carte_pc.phonetique("musique")
    assert carte_pc.dice(carte_pc.trigrammes("napbuild"), carte_pc.trigrammes("napbuild")) == 1.0


# --------------------------------------------------------------------------- carte floue
def test_carte_un_seul_candidat():
    installer()
    cas = {("documant", ""): "Documents", ("le dossier documant", ""): "Documents", ("telechargement", ""): "Téléchargements",
           ("mes photos", ""): "Images", ("video", ""): "Vidéos", ("sorties comfy", ""): "Sorties de ComfyUI",
           ("snap built", "app"): "NapBuild", ("nape build", "app"): "NapBuild", ("l'on snap build", "app"): "NapBuild",
           ("confit", "app"): "Comfy Desktop", ("chrome", "app"): "Google Chrome", ("word", "app"): "Word",
           ("telegrame", "app"): "Telegram"}
    for (q, pref), nom in cas.items():
        r = carte_pc.resoudre(q, carte_pc.genre_demande(q), prefere=pref)
        assert r["etat"] == "un" and r["items"][0]["nom"] == nom, (q, r)
    r = carte_pc.resoudre("le dossier napbuild", "dossier")
    assert r["etat"] == "un" and r["items"][0]["genre"] == "dossier"
    r = carte_pc.resoudre("le fichier facture garage", "fichier")
    assert r["etat"] == "un" and r["items"][0]["genre"] == "fichier"


def test_carte_rien_ou_plusieurs():
    installer()
    for q in ("la porte", "ta gueule", "fenetre", "mail", "lumiere", "netflix", "le pc", "facture"):
        assert carte_pc.resoudre(q, prefere="app")["etat"] == "aucun", q
    r = carte_pc.resoudre("comfy", prefere="app")
    assert r["etat"] == "plusieurs" and {e["nom"] for e in r["items"]} >= {"Comfy Desktop", "ComfyUI"}, r
    # un fichier ne passe pas devant un dossier de même nom sans le mot « fichier »
    r = carte_pc.resoudre("images")
    assert r["etat"] == "un" and r["items"][0]["genre"] == "dossier"


def test_usage_et_alias():
    installer()
    carte_pc.apprendre_alias("mon dossier Comfy", H + r"\Comfy\ComfyUI", "dossier")
    os.makedirs(TMP / "ali", exist_ok=True)
    carte_pc.apprendre_alias("mon atelier", str(TMP / "ali"), "dossier")
    r = carte_pc.resoudre("mon atelier")
    assert r["etat"] == "un" and r["items"][0]["chemin"] == str(TMP / "ali"), r
    assert carte_pc.oublier_alias("mon atelier") and carte_pc.resoudre("mon atelier")["etat"] == "aucun"
    carte_pc.noter_usage(H + r"\Projets")
    assert json.loads(carte_pc.CHEMIN_USAGE.read_text(encoding="utf-8"))["usage"][H + r"\Projets"][0] == 1


# --------------------------------------------------------------------------- ordres directs : carte
def test_direct_ouvrir_par_la_carte():
    cas = {"Ouvre le dossier documant": ("ouvrir_fichier", {"chemin": H + r"\Documents"}),
           "ouvre-moi le dossier documant s'il te plaît": ("ouvrir_fichier", {"chemin": H + r"\Documents"}),
           "Ouvre les téléchargements": ("ouvrir_fichier", {"chemin": H + r"\Downloads"}),
           "montre-moi le dossier des images": ("ouvrir_fichier", {"chemin": H + r"\Pictures"}),
           "va dans le dossier projets": ("ouvrir_fichier", {"chemin": H + r"\Projets"}),
           "lance snap built": ("ouvrir_application", {"nom": "NapBuild"}),
           "Lance Nape Build": ("ouvrir_application", {"nom": "NapBuild"}),
           "ouvre confit": ("ouvrir_application", {"nom": "Comfy Desktop"}),
           "ouvre le fichier facture garage": ("ouvrir_fichier", {"chemin": H + r"\Documents\facture_garage.pdf"})}
    for text, (tool, args) in cas.items():
        o = m(text)
        assert o is not None and (o.tool, o.args) == (tool, args), (text, o)
    o = m("Lance Nape Build")
    assert o.background and o.reply == "J'ouvre NapBuild." and callable(o.apres)
    o = m("ouvre le dossier documant")
    assert o.reply == "J'ouvre Documents."


def test_direct_carte_negatifs():
    for text in ("lance la musique", "ouvre une image", "lance une vidéo", "j'ouvre la porte", "tu peux ouvrir la fenêtre ?",
                 "ouvre la porte", "il faut que je le règle encore le jeu de dos", "Ta gueule toi, ta gueule",
                 "Raconte moi une blague de cul", "Mets une veste en cuir rouge.", "ferme ta gueule", "ferme la porte",
                 "je cherche mes clés", "j'aime pas les documents", "ouvre ton cœur",
                 "le dossier documents est plein", "ouvre le dossier de la commission d'enquête sur les impôts"):
        assert m(text) is None, text


def test_direct_fermer():
    o = m("ferme la fenêtre")                               # 0.45 : la fenêtre active, fermée comme avec sa croix
    assert o is not None and (o.tool, o.args) == ("geste", {"action": "fermer_fenetre"})
    o = m("ferme Word")
    assert o is not None and o.tool == "fermer_application" and o.reply == "Je ferme Word."
    o = m("ferme le dossier téléchargements")
    assert o is not None and (o.tool, o.args) == ("fenetres", {"action": "fermer", "titre": "Téléchargements"})
    assert m("ferme le fichier facture garage") is None             # un fichier ne se « ferme » pas ainsi


def test_choix_lequel_puis_alias():
    o = m("ouvre comfy")
    assert o is not None and o.kind == "choix" and "Lequel" in o.reply and "Comfy Desktop" in o.reply, o
    said = direct.run(o, lambda t, a: "")
    assert said == o.reply and len(carte_pc.choix_actif()) >= 2
    o2 = m("le deuxième", reset=False)
    assert o2 is not None and o2.args == {"chemin": H + r"\Comfy\ComfyUI"}, o2
    assert direct.run(o2, lambda t, a: "Ouvert") == "J'ouvre ComfyUI."
    assert not carte_pc.choix_actif()
    o3 = m("ouvre comfy", reset=False)                              # retenu : plus de question
    assert o3 is not None and o3.args == {"chemin": H + r"\Comfy\ComfyUI"}, o3
    # par le nom, même écorché ; une phrase sans rapport ne prend pas le choix
    o = m("ouvre comfy")
    direct.run(o, lambda t, a: "")
    assert m("le comfy desktop", reset=False).args == {"nom": "Comfy Desktop"}
    o = m("ouvre comfy")
    direct.run(o, lambda t, a: "")
    assert m("quelle heure est-il", reset=False).kind == "heure"
    o = m("ouvre comfy")
    direct.run(o, lambda t, a: "")
    o = m("laisse tomber", reset=False)
    assert o.kind == "choix_annule" and direct.run(o, lambda t, a: "") == "D'accord." and not carte_pc.choix_actif()


# --------------------------------------------------------------------------- ordres directs : le reste
def test_direct_nouveaux_ordres_positifs():
    now = time.strptime("2026-12-19 14:10", "%Y-%m-%d %H:%M")
    cas = {"fais une capture d'écran": ("capture_ecran", {"enregistrer": True}),
           "capture d'écran": ("capture_ecran", {"enregistrer": True}),
           "verrouille le pc": ("alimentation", {"action": "verrouiller"}),
           "mets le pc en veille": ("alimentation", {"action": "veille"}),
           "lis-moi le presse-papiers": ("presse_papiers", {"action": "lire"}),
           "qu'est-ce qu'il y a dans le presse-papiers ?": ("presse_papiers", {"action": "lire"}),
           "cherche des recettes de crêpes sur youtube": ("recherche_navigateur", {"requete": "des recettes de crêpes", "site": "youtube"}),
           "ouvre la recherche google sur le prix du cuivre": ("recherche_navigateur", {"requete": "le prix du cuivre", "site": "google"}),
           "rappelle-moi de sortir mon linge à 18h": ("rappel", {"heure": "18:00", "message": "Rappel : sortir ton linge."}),
           "rappelle-moi demain à 9 h d'appeler Paul": ("rappel", {"heure": "09:00", "message": "Rappel : appeler Paul.", "jour": "2026-12-20"}),
           "rappelle-moi d'appeler le garagiste à 15h30": ("rappel", {"heure": "15:30", "message": "Rappel : appeler le garagiste."}),
           "rappelle-moi à 18 heures de sortir le chien": ("rappel", {"heure": "18:00", "message": "Rappel : sortir le chien."}),
           "rappelle-moi de sortir les poubelles à 3 heures": ("rappel", {"heure": "15:00", "message": "Rappel : sortir les poubelles."}),
           "quels sont mes rappels": ("encadre_taches", {}), "mes tâches": ("encadre_taches", {}),
           "qu'est-ce que j'ai à faire": ("encadre_taches", {}),
           "qu'est-ce que j'ai de prévu demain": ("encadre_agenda", {"quand": "demain"}),
           "mon agenda": ("encadre_agenda", {"quand": "aujourd'hui"}),
           "montre-moi mon agenda de la semaine": ("encadre_agenda", {"quand": "semaine"}),
           "comment va le pc": ("encadre_machine", {}), "état de la machine": ("encadre_machine", {}),
           "quel temps fait-il à Lyon": ("encadre_meteo", {"ville": "Lyon", "quand": "aujourd'hui"}),
           "la météo de demain à Nantes": ("encadre_meteo", {"ville": "Nantes", "quand": "demain"}),
           "il va pleuvoir demain à Lille ?": ("encadre_meteo", {"ville": "Lille", "quand": "demain"})}
    for text, (tool, args) in cas.items():
        o = m(text, now=now)
        assert o is not None and (o.tool, o.args) == (tool, args), (text, o)
    assert m("mets le pc en veille").confirmer
    assert m("verrouille le pc").confirmer == ""


def test_direct_nouveaux_ordres_negatifs():
    for text in ("quel temps fait-il", "il fait beau aujourd'hui", "la veille de Noël", "je suis en veille",
                 "recherche le prix du cuivre sur internet",        # 0.45 : la réponse, pas un onglet Google
                 "rappelle-moi pourquoi on a fait ça", "cherche mes factures", "cherche un restaurant",
                 "recherche le prix du cuivre sur internet",         # 0.45 : Jarvis cherche et répond (web_voix)
                 "ma capture a raté", "j'ai verrouillé la porte", "le presse-papiers est vide ?",
                 "mes tâches sont trop longues à faire, tu comprends", "l'agenda de Paul est plein",
                 "la machine à laver fuit", "comment va ta mère", "c'est la météo qui m'énerve parce qu'il pleut tout le temps"):
        assert m(text) is None, text
    # une ville réglée : « quel temps fait-il » part en direct
    CFG["ville"] = "Rennes"
    try:
        o = m("quel temps fait-il ?")
        assert o is not None and o.args == {"ville": "Rennes", "quand": "aujourd'hui"}
    finally:
        CFG["ville"] = ""


def test_heure_texte():
    now = time.strptime("2026-12-19 14:10", "%Y-%m-%d %H:%M")
    assert direct.heure_texte("15h30", now) == (15, 30)
    assert direct.heure_texte("3 heures", now) == (15, 0)              # 3 h déjà passé : l'après-midi
    assert direct.heure_texte("9 h 15", time.strptime("2026-12-19 08:00", "%Y-%m-%d %H:%M")) == (9, 15)
    assert direct.heure_texte("midi", now) == (12, 0)
    assert direct.heure_texte("dix heures et quart", time.strptime("2026-12-19 08:00", "%Y-%m-%d %H:%M")) == (10, 15)
    assert direct.heure_texte("17 h moins le quart", now) == (16, 45)
    assert direct.heure_texte("25 h", now) is None


def test_run_confirmation_dire_apres():
    calls = []
    old_confirm = tools.runtime.confirm
    try:
        tools.runtime.confirm = lambda q: False
        o = m("mets le pc en veille")
        assert direct.run(o, lambda t, a: calls.append(t) or "Fait") == "D'accord, je ne fais rien." and not calls
        tools.runtime.confirm = lambda q: True
        assert direct.run(o, lambda t, a: calls.append(t) or "Fait : veille.") == "Je mets le PC en veille." and calls
    finally:
        tools.runtime.confirm = old_confirm
    o = m("mes tâches")
    assert direct.run(o, lambda t, a: "Deux tâches à faire.\n[détail]\nx") == "Deux tâches à faire."
    assert direct.run(o, lambda t, a: "ERREUR : panne") is None
    o = m("lis-moi le presse-papiers")
    assert direct.run(o, lambda t, a: "bonjour") == "Dans le presse-papiers : bonjour"
    seen = []
    o = direct.Order("x", "outil", {}, "Ok.", apres=lambda: seen.append(1))
    assert direct.run(o, lambda t, a: "fait") == "Ok." and seen == [1]
    assert direct.run(o, lambda t, a: "ERREUR : non") is None and seen == [1]


def test_ordres_existants_intacts():
    now = time.strptime("2026-12-16 09:05", "%Y-%m-%d %H:%M")
    apps = {"spotify": "Spotify"}
    assert direct.match("Monte le volume.", CFG, shortcuts=apps, now=now).tool == "volume"
    assert direct.match("Ouvre le fichier facture", CFG, shortcuts=apps, now=now) is None
    assert direct.match("Ouvre Photoshop", CFG, shortcuts=apps, now=now) is None
    assert m("Quelle heure est-il ?", now=now).reply == "Il est 9 h 05."
    assert m("Monte le volume").tool == "volume"


def test_mesure_vitesse_ordre_direct():
    installer()
    phrases = ["ouvre le dossier documant", "lance snap built", "quel temps fait-il à Lyon", "ferme Word",
               "Raconte moi une blague", "mes tâches", "il faut que je le règle encore le jeu de dos"]
    t0 = time.perf_counter()
    for _ in range(5):
        for p in phrases:
            direct.match(p, CFG, carte=True)
    ms = (time.perf_counter() - t0) * 1000 / (5 * len(phrases))
    print(f"   [mesure] reconnaissance d'un ordre direct (carte comprise) : {ms:.1f} ms en moyenne")
    assert ms < 60, ms


# --------------------------------------------------------------------------- encadrés
RAW = {"current": {"temperature_2m": 11.6, "apparent_temperature": 8.2, "weather_code": 61, "wind_speed_10m": 20,
                   "relative_humidity_2m": 80, "is_day": 1},
       "hourly": {"time": [f"2026-12-19T{h:02d}:00" for h in range(24)] + [f"2026-12-20T{h:02d}:00" for h in range(24)],
                  "temperature_2m": list(range(48)), "weather_code": [3] * 48, "precipitation_probability": [10] * 48},
       "daily": {"time": ["2026-12-19", "2026-12-20", "2026-12-21"], "weather_code": [61, 80, 0],
                 "temperature_2m_max": [12, 10, 9], "temperature_2m_min": [8, 7, 3], "precipitation_probability_max": [90, 60, 0]}}


def test_encadre_meteo_donnees():
    import datetime as dt
    d = E.meteo_depuis(RAW, {"name": "Lyon", "admin1": "Auvergne-Rhône-Alpes"}, maintenant=dt.datetime(2026, 12, 19, 14, 20))
    assert d["principal"]["temp"] == 12 and d["principal"]["libelle"] == "Pluie faible" and d["principal"]["icone"] == "pluie"
    assert d["heures"][0]["h"] == "14 h" and len(d["heures"]) == 12
    assert [j["jour"] for j in d["jours"]] == ["Aujourd'hui", "Demain", "Lundi"] and d["min"] == 8 and d["max"] == 12
    assert E.phrase_meteo(d) == "À Lyon, 12 degrés, pluie faible ; entre 8 et 12 aujourd'hui, 90 % de risque de pluie."
    d2 = E.meteo_depuis(RAW, {"name": "Lyon"}, "demain", maintenant=dt.datetime(2026, 12, 19, 14, 20))
    assert d2["quand"] == "demain" and d2["heures"][0]["h"] == "6 h" and E.phrase_meteo(d2).startswith("Demain à Lyon : averses")


def test_encadres_taches_machine_agenda():
    import datetime as dt
    from jarvis.tools import extras, pc
    old_load = pc._load_tasks
    pc._load_tasks = lambda: [{"texte": "Acheter du pain", "fait": False, "date": "19/12/2026"},
                              {"texte": "Vieux", "fait": True, "date": "01/12/2026"}]
    try:
        d = E.taches_donnees()
        assert d["total"] == 1 and d["faites"] == 1 and d["taches"][0]["texte"] == "Acheter du pain"
    finally:
        pc._load_tasks = old_load
    snap = {"ram": {"total": 32000, "utilise": 16000, "libre": 16000, "pct": 50.0, "jarvis": 2048},
            "cartes": [{"nom": "RTX", "total": 16384, "utilise": 8192, "libre": 8192, "pct": 50.0, "charge": 10.0, "temperature": 60.0}],
            "modeles": [{"nom": "qwen3:14b", "taille": 9_000_000_000, "carte": 9_000_000_000, "contexte": 8192}], "comfyui": None}
    d = E.machine_donnees(snap)
    assert d["gpu"]["pct"] == 50.0 and d["modeles"][0]["carte_pct"] == 100 and d["comfy"] is None and d["ram"]["pct"] == 50.0
    a = E.agenda_donnees("aujourd'hui", today=dt.date(2030, 1, 1))
    assert a["items"] == [] and a["titre"] == "Aujourd'hui"


def test_page_autonome_et_rendus():
    page = artefacts.page_autonome([{"genre": "meteo", "titre": "Météo", "donnees": {}, "ident": "x"}])
    for genre in ("meteo(d)", "agenda(d)", "taches(d)", "machine(d)", "choix(d)"):
        assert genre in page, genre
    assert '<script src="/plus.js"></script>' not in page and "window.RENDUS" in page and "function action(" in page


def test_extension_plus_js_et_action():
    """Pour le sous-agent E : /plus.js servi sans jeton, POST /action {nom, donnees} avec le jeton."""
    import urllib.request
    old = artefacts.PLUS
    plus = TMP / "artefacts_plus.js"
    plus.write_text("window.RENDUS.essai = (item, el) => { el.textContent = 'ok'; };", encoding="utf-8")
    artefacts.PLUS = plus
    try:
        url = artefacts._serveur()
        base, token = url.split("/?t=")
        js = urllib.request.urlopen(base + "/plus.js", timeout=5).read().decode()
        assert "window.RENDUS.essai" in js
        artefacts.actions["echo"] = lambda d: {"recu": d}
        req = urllib.request.Request(f"{base}/action?t={token}", method="POST",
                                     data=json.dumps({"nom": "echo", "donnees": {"a": 1}}).encode())
        assert json.loads(urllib.request.urlopen(req, timeout=5).read()) == {"ok": True, "resultat": {"recu": {"a": 1}}}
        req = urllib.request.Request(f"{base}/action?t=mauvais", method="POST", data=b"{}")
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("jeton non vérifié")
        except urllib.error.HTTPError as e:
            assert e.code == 403
        assert artefacts.action("inconnue", {})["ok"] is False
        assert "window.RENDUS.essai" in artefacts.page_autonome([])
        assert "ouvrir_choix" in artefacts.actions
    finally:
        artefacts.PLUS = old
        artefacts.actions.pop("echo", None)


def test_choix_au_clic():
    installer()
    carte_pc.choix.update(items=[CARTE[6], CARTE[11]], t=time.time(), texte="comfy", action="ouvrir")
    assert artefacts.action("ouvrir_choix", {"chemin": r"C:\ailleurs"})["resultat"].startswith("ERREUR")
    from jarvis.tools import registry
    old = registry.TOOLS["ouvrir_fichier"].func
    registry.TOOLS["ouvrir_fichier"].func = lambda chemin: f"Ouvert : {chemin}"
    try:
        r = artefacts.action("ouvrir_choix", {"chemin": CARTE[6]["chemin"]})
        assert r["ok"] and r["resultat"].startswith("Ouvert"), r
        assert carte_pc.resoudre("comfy", prefere="app")["items"][0]["nom"] == "ComfyUI"     # surnom appris
    finally:
        registry.TOOLS["ouvrir_fichier"].func = old


# --------------------------------------------------------------------------- second cerveau
def test_second_cerveau_plein_texte_et_fiches():
    from jarvis.tools import extras
    S.DB, S.FICHES = TMP / "cerveau.db", TMP / "fiches.json"
    S.DB.unlink(missing_ok=True)
    S._etat.update(sens=False, maj=0.0)
    faits = [{"texte": "Paul Martin est le garagiste de JB, il répare la Clio.", "categorie": "personne", "date": "2026-12-01", "source": "dit"},
             {"texte": "Le projet Prisme trie les vidéos de JB.", "categorie": "projet", "date": "2026-12-02", "source": "dit"},
             {"texte": "JB préfère le thé vert le matin.", "categorie": "preference", "date": "2026-12-03", "source": "dit"}]
    old_src, old_facts = S.sources, extras.load_facts
    S.sources = lambda: [("fait", f"f{i}", f["date"], f["texte"]) for i, f in enumerate(faits)] + [
        ("journal", "j1", "2026-12-18", "lui : il faut régler le jeu de direction du vélo"),
        ("resume", "r1", "2026-12-18", "JB a travaillé sur ComfyUI et les LoRA")]
    extras.load_facts = lambda: faits
    try:
        assert S.mettre_a_jour(force=True) == 5 and S.mettre_a_jour(force=True) == 0
        r = S.chercher("garagiste Clio")
        assert r and "Paul Martin" in r[0]["texte"] and r[0]["par"] == ["mots"]
        assert S.chercher("velo direction")[0]["source"] == "journal"            # sans accents, préfixes
        assert S.chercher("rien de tel zzzz") == []
        fi = S.construire_fiches()
        assert "Paul Martin" in fi and fi["Paul Martin"]["genre"] == "personne"
        assert "Prisme" in fi and fi["Prisme"]["genre"] == "projet" and "JB" not in fi
        lines = S.fiches_pour("Tu peux appeler Paul Martin demain ?")
        assert lines and lines[0].startswith("[fiche personne : Paul Martin]") and "Clio" in lines[0]
        assert S.fiches_pour("quel temps fait-il") == []
        assert S.rappel("Tu te souviens du projet Prisme ?")[0].startswith("[fiche projet : Prisme]")
        faits.pop(2)
        assert S.mettre_a_jour(force=True) == 1                                  # un fait oublié disparaît
    finally:
        S.sources, extras.load_facts = old_src, old_facts
        S._etat.update(sens=None)


def test_second_cerveau_sens_si_disponible():
    """Avec bge-m3 dans Ollama : la recherche par le sens trouve sans mot commun. Sinon : ignoré (repli plein texte)."""
    S._etat["sens"] = None
    if not S.sens_disponible(rafraichir=True):
        print("   [info] bge-m3 absent : recherche par le sens non essayée (repli plein texte)")
        return
    v = S.vecteurs(["réparer une voiture", "aller chez le mécanicien pour la révision", "recette de crêpes"], timeout=120)
    import numpy as np
    a, b, c = (np.asarray(x) for x in v)
    cos = lambda x, y: float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y)))
    assert cos(a, b) > cos(a, c), (cos(a, b), cos(a, c))


def test_mesure_construction_carte_reelle():
    """Construction de la vraie carte du PC (lecture seule) : taille et durée."""
    if os.name != "nt":
        return
    t0 = time.time()
    r = carte_pc.actualiser()
    s = carte_pc.stats()
    print(f"   [mesure] carte du PC : {r['nombre']} entrées {s['par_genre']} en {time.time() - t0:.1f} s, "
          f"{s['octets'] / 1024:.0f} Ko sur disque")
    assert r["nombre"] > 20
    t0 = time.perf_counter()
    for p in ("ouvre le dossier documant", "lance snap built", "ouvre confit", "Raconte moi une blague", "ferme Word"):
        direct.match(p, CFG, carte=True)
    print(f"   [mesure] ordre direct sur la vraie carte : {(time.perf_counter() - t0) * 200:.1f} ms en moyenne")
    carte_pc.vider_choix()
    installer()


if __name__ == "__main__":
    ok = ko = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                ok += 1
                print("OK", name)
            except BaseException:
                ko += 1
                tb = traceback.format_exc().strip().splitlines()
                print("ÉCHEC", name, "|", " / ".join(x.strip() for x in tb[-3:])[:500])
    print(f"\n{ok} OK, {ko} échec(s)")
    sys.exit(1 if ko else 0)
