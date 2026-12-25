"""Jarvis 0.45 « gestes » : fenêtres, défilement, onglets, touches, numéros et clic par nom à la voix, fermeture
propre, son et pause par l'état réel. Un faux bureau de Windows remplace user32 : rien n'est cliqué pour de vrai.
Lancer : python tests/test_045_gestes.py"""
import ctypes
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import bureau, config as C, direct, gestes_voix, pastilles, son, tools  # noqa: E402
from jarvis.bureau import Fenetre  # noqa: E402
from jarvis.tools import gestes, numeros, system  # noqa: E402

CFG = C.load_config()
_attendre = bureau.attendre
bureau.attendre = lambda vrai, delai=0.8, pas=0.04: _attendre(vrai, min(delai, 0.12), 0.01)      # le faux bureau répond tout de suite
R = tools.runtime


class Faux:
    """Un bureau à deux écrans, avec des fenêtres qui réagissent comme sous Windows."""
    def __init__(self, *fens):
        self.f = {w.hwnd: w for w in fens}
        self.ordre = [w.hwnd for w in fens]
        self.devant = self.ordre[0] if self.ordre else 0
        self.r = {h: (100, 100, 900, 700) for h in self.ordre}
        self.e = {h: "reduite" if w.reduite else "normale" for h, w in self.f.items()}
        self.touches, self.textes, self.clics, self.crans = [], [], [], []
        self.demande, self.admin, self.menus, self.tetu = set(), set(), {}, set()
        self.pp, self.pt, self.selection, self.bv = [1, True], (5, 5), True, (1, 2)
        self.sur_touche = {}
        self.texte = True

    def info(self, h):
        w = self.f[h]
        w.reduite = self.e[h] == "reduite"
        return Fenetre(w.hwnd, w.titre, w.classe, w.pid, w.exe, w.reduite)
    def avant(self): return self.info(self.devant) if self.devant in self.f else None
    def liste(self): return [self.info(h) for h in self.ordre if h in self.f]
    def popups(self, h): return list(self.menus.get(h, []))
    def existe(self, h): return h in self.f
    def bloquee(self, h): return h in self.demande and h in self.f and self.f[h].classe == "attend"
    def etat(self, h): return self.e.get(h, "normale")
    def montrer(self, h, c):
        if h not in self.tetu:
            self.e[h] = {"agrandir": "agrandie", "reduire": "reduite", "restaurer": "normale"}[c]
    def fermer(self, h):
        if h in self.demande: self.f[h].classe = "attend"
        elif h not in self.tetu: self.f.pop(h)
        return True
    def rect(self, h): return self.r.get(h, (100, 100, 900, 700))
    def placer(self, h, c): self.r[h] = tuple(c)
    def activer(self, h):
        if h in self.tetu: return False
        self.devant = h; self.ordre.remove(h); self.ordre.insert(0, h); return True
    def protegee(self, pid): return pid in self.admin
    def moniteurs(self): return [{"id": 1, "ecran": (0, 0, 1920, 1080), "utile": (0, 0, 1920, 1040)},
                                 {"id": 2, "ecran": (1920, 0, 4480, 1440), "utile": (1920, 0, 4480, 1400)}]
    def moniteur_de(self, h): return self.moniteurs()[1 if self.rect(h)[0] >= 1920 else 0]
    def echelle(self, h): return 1.0
    def bureau_virtuel(self): return self.bv
    def appuyer(self, combo, fois=1):
        self.touches += [combo] * fois
        if combo in ("ctrl+c", "ctrl+x") and self.selection: self.pp[0] += 1
        if combo == "win+ctrl+droite": self.bv = (self.bv[0] + 1, self.bv[1])
        if combo in self.sur_touche: self.sur_touche[combo](self)
        return True
    def ecrire(self, t): self.textes.append(t); return True
    def pointeur(self, ou=None):
        if ou: self.pt = tuple(ou)
        return self.pt
    def fenetre_au_point(self, x, y): return self.devant
    def clic(self, x, y, bouton="gauche", double=False): self.clics.append((x, y, bouton, double)); return True
    def molette(self, d): self.crans.append(d); return True
    def presse_papiers(self): return tuple(self.pp)
    def dans_un_texte(self): return self.texte


class FauxCalque:
    def __init__(self): self.vu, self.caches, self.panne = [], 0, ""
    def montrer(self, cadre, items, duree, echelle=1.0, grille=False): self.vu.append((cadre, items, grille)); return self.panne
    def cacher(self): self.caches += 1


def chrome(h=10, titre="Actus - Google Chrome"): return Fenetre(h, titre, "chrome_widgetwin_1", 500, "chrome")
def word(h=20, titre="Lettre.docx - Word"): return Fenetre(h, titre, "opusapp", 600, "winword")


def pose(*fens):
    f = bureau.ecran = Faux(*(fens or (chrome(), word())))
    numeros.calque = FauxCalque()
    numeros.etat = numeros._Etat()
    gestes.defilement.stop()
    gestes.dernier.update(action="", valeur="", t=0.0, demande=0)
    gestes._reduites.clear()
    R.config = CFG
    R.phrase = ""
    R.confirm = lambda *a: (_ for _ in ()).throw(AssertionError(f"accord demandé sans raison : {a}"))
    return f


def dis(phrase):
    """La phrase passe par les ordres directs et s'exécute ; renvoie (ordre, ce qui est dit)."""
    R.phrase = phrase
    o = direct.match(phrase, CFG, shortcuts={})
    assert o is not None, f"non reconnu : {phrase}"
    return o, direct.run(o, tools.execute)


# --------------------------------------------------------------------------- phrases
def test_phrases_reconnues():
    f = pose()
    cas = {
        "mets la fenêtre à gauche": "gauche", "colle cette fenêtre à droite": "droite", "agrandis la fenêtre": "agrandir",
        "réduis la fenêtre": "reduire", "réduis tout": "bureau", "affiche le bureau": "bureau", "montre-moi le bureau": "bureau",
        "remets les fenêtres": "remettre_fenetres", "ferme la fenêtre": "fermer_fenetre", "Jarvis, ferme cette fenêtre.": "fermer_fenetre",
        "envoie cette fenêtre sur l'autre écran": "autre_ecran", "bureau virtuel suivant": "bureau_suivant",
        "passe au bureau précédent": "bureau_precedent", "nouveau bureau": "bureau_nouveau", "change de fenêtre": "fenetre_suivante",
        "passe à la fenêtre suivante": "fenetre_suivante", "mets en plein écran": "plein_ecran", "plein écran": "plein_ecran",
        "mets la vidéo en plein écran": "plein_ecran", "quitte le plein écran": "quitter_plein_ecran",
        "descends": "descendre", "descends un peu": "descendre", "tu peux descendre un peu": "descendre", "fais défiler": "descendre",
        "scrolle vers le bas": "descendre", "remonte": "monter", "remonte un peu": "monter", "défile vers le haut": "monter",
        "remonte en haut de la page": "debut", "tout en haut": "debut", "va tout en bas": "fin", "tout en bas de la page": "fin",
        "continue de descendre": "defiler", "descends tout seul": "defiler",
        "ouvre un nouvel onglet": "onglet_nouveau", "ferme l'onglet": "onglet_fermer", "onglet suivant": "onglet_suivant",
        "va à l'onglet précédent": "onglet_precedent", "rouvre l'onglet": "onglet_rouvrir", "rouvre le dernier onglet fermé": "onglet_rouvrir",
        "onglet 3": "onglet_numero", "va sur le deuxième onglet": "onglet_numero", "dernier onglet": "onglet_numero",
        "page précédente": "page_precedente", "reviens à la page d'avant": "page_precedente", "reviens en arrière": "page_precedente",
        "page suivante": "page_suivante", "actualise la page": "actualiser", "recharge la page": "actualiser",
        "zoome": "zoom_plus", "dézoome un peu": "zoom_moins", "zoom normal": "zoom_normal", "agrandis le texte": "zoom_plus",
        "appuie sur entrée": "entree", "touche échap": "echap", "échap": "echap", "appuie sur tab": "tabulation",
        "flèche du bas": "fleche_bas", "appuie sur la flèche droite": "fleche_droite", "appuie sur supprimer": "supprimer",
        "copie": "copier", "copie ça": "copier", "colle": "coller", "colle-le ici": "coller", "coupe la sélection": "couper",
        "sélectionne tout": "tout_selectionner", "contrôle z": "annuler", "annule la frappe": "annuler", "contrôle y": "retablir",
        "enregistre": "enregistrer", "sauvegarde le document": "enregistrer", "imprime cette page": "imprimer",
        "cherche tarif dans la page": "rechercher", "recherche dans cette page le mot remboursement": "rechercher",
        "efface le dernier mot": "effacer_mot", "à la ligne": "entree",
    }
    for phrase, action in cas.items():
        o = direct.match(phrase, CFG, shortcuts={})
        assert o is not None and o.tool == "geste" and o.args["action"] == action, (phrase, o)
    val = lambda p: direct.match(p, CFG, shortcuts={}).args.get("valeur", "")
    assert val("descends un peu") == "peu" and val("descends de trois pages") == "3 pages" and val("onglet cinq") == "5"
    assert val("va sur le deuxième onglet") == "2" and val("appuie trois fois sur tab") == "3" and val("flèche bas 4 fois") == "4"
    assert val("cherche tarif dans la page") == "tarif" and val("recherche dans cette page le mot remboursement") == "remboursement"
    assert not f.touches and not f.clics


def test_phrases_laissees_au_cerveau():
    """Bavardage, rédaction, ordres composés ou destinés à autre chose : pas de geste."""
    pose()
    non = ["écris moi un poème", "écris trois idées de titres", "écris bonjour à Paul par mail", "écris ça dans un fichier",
           "écris lui que je suis en retard", "écris plus court", "dicte moi la recette", "tape moi un résumé du document",
           "tape un mail pour Sophie", "tape dans tes mains", "tape m'en cinq", "tape du pied", "tape ce que je dis",
           "descends à la cave chercher le vin", "tu descends quand", "remonte le moral de maman", "je descends",
           "on ferme la fenêtre il fait froid", "la fenêtre est ouverte", "il a fermé la fenêtre", "copie de la carte grise",
           "colle-toi au mur", "enregistre ça dans mes notes", "enregistre une vidéo", "clique droit", "clique sur ça",
           "clique sur le premier résultat", "clique sur connexion puis tape mon nom", "c'est la pause", "fais une pause",
           "on fait une pause café", "stop", "douze", "12", "le 5", "le dernier onglet de mon classeur est faux", "entrée",
           "valide", "valider", "la page suivante parle de quoi", "zoome sur le problème", "réduis le son du salon",
           "agrandis la photo de mamie", "mets la table à gauche", "mets Excel à gauche", "va sur la lune", "va sur Excel",
           "passe en local", "annule", "annule ça", "supprime ça", "supprime le fichier", "active le mode sombre", "en haut",
           "force", "force la fermeture", "range tout", "donne-moi les chiffres", "plus bas", "encore"]
    for phrase in non:
        f = " ".join(phrase.split())
        o = gestes_voix.match(f, direct.fold(f), CFG)
        assert o is None, (phrase, o)


def test_anciens_ordres_intacts():
    pose()
    m = lambda p: direct.match(p, CFG, shortcuts={"chrome": "chrome"})
    assert m("monte le volume").tool == "volume" and m("chanson suivante").args == {"action": "suivant"}
    assert m("suivant").tool == "media" and m("quelle heure est-il").kind == "heure" and m("ouvre chrome").tool == "ouvrir_application"
    assert m("coupe le son").kind == "muet" and m("coupe ta voix").kind == "muet_oui" and m("arrête la musique").args == {"action": "stop"}


# --------------------------------------------------------------------------- fenêtres
def test_fenetres_verifiees():
    f = pose()
    assert dis("mets la fenêtre à gauche")[1] == "Chrome est à gauche." and f.r[10] == (0, 0, 960, 1040)
    assert dis("mets Word à droite")[1] == "Word est à droite." and f.r[20] == (960, 0, 1920, 1040) and f.devant == 20
    assert dis("mets Word à gauche et Chrome à droite")[1] == "Word à gauche, Chrome à droite."
    assert f.r[20][0] == 0 and f.r[10][0] == 960
    assert dis("agrandis la fenêtre")[1] == "Word prend tout l'écran." and f.e[20] == "agrandie"
    assert dis("envoie cette fenêtre sur l'autre écran")[1] == "Word est sur l'autre écran."
    assert f.r[20][0] >= 1920 and f.e[20] == "agrandie"
    assert dis("réduis la fenêtre")[1] == "Word est réduit."
    assert dis("va sur Word")[1] == "Word." and f.devant == 20
    f.tetu.add(20)
    assert "n'a pas bougé" in dis("agrandis la fenêtre")[1] or f.e[20] == "agrandie"
    f = pose(); f.tetu.add(10)
    out = tools.execute("geste", {"action": "reduire"})
    assert out.startswith("ERREUR") and "n'a pas bougé" in out


def test_bureau_et_retour():
    f = pose()
    assert dis("affiche le bureau")[1] == "Voilà le bureau." and set(f.e.values()) == {"reduite"}
    assert dis("affiche le bureau")[1] == "Le bureau est déjà affiché."
    assert dis("remets les fenêtres")[1] == "Tes fenêtres sont revenues." and set(f.e.values()) == {"normale"} and f.devant == 10
    assert dis("bureau suivant")[1] == "Bureau 2 sur 2." and "dernier bureau" in dis("bureau suivant")[1]


def test_jamais_les_fenetres_de_jarvis():
    moi = Fenetre(1, "Jarvis", "tk", os.getpid(), "pythonw")
    hud = Fenetre(2, "JARVIS", "chrome_widgetwin_1", 77, "msedge")
    onglet = Fenetre(3, "Jarvis · dépôt - Google Chrome", "chrome_widgetwin_1", 78, "chrome")
    f = pose(moi, hud, word())
    assert bureau.est_jarvis(moi) and bureau.est_jarvis(hud) and not bureau.est_jarvis(onglet)
    assert bureau.cible().hwnd == 20
    dis("ferme la fenêtre")
    assert set(f.f) == {1, 2}                                       # Word fermé, Jarvis intact
    assert "aucune fenêtre" in dis("ferme la fenêtre")[1]
    out = tools.execute("fenetres", {"action": "fermer"})
    assert out.startswith("ERREUR") and set(f.f) == {1, 2}


def test_fermer_dit_s_il_faut_enregistrer():
    f = pose(word(), chrome()); f.demande.add(20)
    _, dit = dis("ferme la fenêtre")
    assert "pas encore fermé" in dit and "enregistrer" in dit and 20 in f.f
    o = direct.match("force la fermeture", CFG, shortcuts={})
    assert o.tool == "fermer_application" and o.args == {"nom": "winword", "force": True}
    system._refus.update(nom="", t=0.0)


class _P:
    def __init__(self, nom, pid): self.info, self.pid, self.vivant, self.tue = {"name": nom, "pid": pid}, pid, True, False
    def name(self): return self.info["name"]
    def is_running(self): return self.vivant
    def kill(self): self.vivant, self.tue = False, True
    def terminate(self): raise AssertionError("arrêt brutal sans demande")


def test_fermer_application_proprement():
    import psutil
    f = pose(word(), chrome())
    procs = [_P("WINWORD.EXE", 600), _P("chrome.exe", 500), _P("Code.exe", 700), _P("CodeHelper.exe", 701), _P("explorer.exe", 702)]
    saved = psutil.process_iter, psutil.wait_procs
    psutil.process_iter, psutil.wait_procs = (lambda *a, **k: list(procs)), (lambda ps, timeout: ([], [p for p in ps if p.vivant]))
    try:
        for vide in ("", "  ", '"'):
            assert tools.execute("fermer_application", {"nom": vide}).startswith("ERREUR") and len(f.f) == 2
        assert tools.execute("fermer_application", {"nom": "photoshop"}) == "Photoshop n'est pas ouvert."
        assert {p.info["name"] for p in system._procs("code")} == {"Code.exe"}
        f.demande.add(20)
        out = tools.execute("fermer_application", {"nom": "word"})
        assert out.startswith("ERREUR") and "enregistrer" in out and not procs[0].tue and 20 in f.f
        demandes = []
        R.confirm = lambda q, *a: demandes.append(q) or False
        assert "Action annulée" in tools.execute("fermer_application", {"nom": "word", "force": True}) and not procs[0].tue
        assert "non enregistré" in demandes[0]
        assert dis("force la fermeture de Word")[1] == "D'accord, je ne le fais pas."
        R.confirm = lambda q, *a: True
        assert "arrêté de force" in tools.execute("fermer_application", {"nom": "word", "force": True}) and procs[0].tue
        assert tools.execute("fermer_application", {"nom": "explorer", "force": True}).startswith("ERREUR") and procs[4].vivant
        procs[1].vivant = False                                     # Chrome se ferme vraiment
        assert tools.execute("fermer_application", {"nom": "chrome"}) == "Chrome est fermé." and 10 not in f.f
    finally:
        psutil.process_iter, psutil.wait_procs = saved
        system._refus.update(nom="", t=0.0)


def test_ferme_word_dit_la_verite():
    """L'ordre direct « ferme Word » dit ce que l'outil a constaté, sans repasser par le cerveau."""
    o = direct._carte_order({"nom": "Word", "genre": "app", "chemin": r"C:\x\Word.exe", "source": "appli"}, "fermer")
    assert o.verbatim and o.reply == "Je ferme Word."
    o.apres = None
    assert direct.run(o, lambda n, a: "Word n'est pas ouvert.") == "Word n'est pas ouvert."


# --------------------------------------------------------------------------- défilement
def test_defilement():
    f = pose()
    assert dis("descends")[1] == "Je descends." and f.crans == [-120] * 6 and f.pt == (5, 5)      # le pointeur revient
    f.crans.clear(); dis("encore"); assert f.crans == [-120] * 6
    f.crans.clear(); dis("remonte un peu"); assert f.crans == [120] * 2
    f.crans.clear(); dis("plus bas"); assert f.crans == [-120] * 6
    dis("tout en haut"); assert f.touches[-1] == "ctrl+debut"
    dis("va tout en bas"); assert f.touches[-1] == "ctrl+fin"


def test_defilement_continu_et_stop():
    f = pose()
    saved, gestes.CONTINU["pause"] = gestes.CONTINU["pause"], 0.02
    try:
        assert dis("continue de descendre")[1] == "Je descends, dis stop." and gestes.defilement.actif()
        assert gestes_voix.attendu("stop") and gestes_voix.attendu("plus vite") and not gestes_voix.attendu("passe-moi le sel")
        assert dis("plus vite")[1] == "Plus vite." and gestes.defilement.vitesse > 1
        time.sleep(0.15)
        assert dis("stop")[1] == "J'arrête." and not gestes.defilement.actif()
        n = len(f.crans); assert n >= 2 and set(f.crans) == {-40}
        time.sleep(0.1); assert len(f.crans) == n and f.pt == (5, 5)
        assert not gestes_voix.attendu("stop")
        dis("continue de descendre"); f.devant = 20; time.sleep(0.15)       # il passe à autre chose : ça s'arrête
        assert not gestes.defilement.actif()
    finally:
        gestes.CONTINU["pause"] = saved
        gestes.defilement.stop()


# --------------------------------------------------------------------------- onglets, touches
def test_onglets_et_pages():
    f = pose()
    def titre(t): return lambda b: setattr(b.f[10], "titre", t)
    f.sur_touche = {"ctrl+tab": titre("Gmail - Google Chrome"), "ctrl+t": titre("Nouvel onglet - Google Chrome"), "ctrl+w": titre("Actus - Google Chrome")}
    assert dis("ouvre un nouvel onglet")[1] == "Nouvel onglet."
    assert dis("onglet suivant")[1] == "Gmail."
    assert "pas de changement" in dis("onglet suivant")[1]                                    # un seul onglet : on le dit
    assert dis("ferme l'onglet")[1] == "Onglet fermé."
    dis("onglet 3"); assert f.touches[-1] == "ctrl+3"
    assert "1 à 8" in tools.execute("geste", {"action": "onglet_numero", "valeur": "12"})
    dis("page précédente"); assert f.touches[-1] == "alt+gauche"
    f = pose(word())
    assert "pas d'onglets" in dis("ferme l'onglet")[1] and not f.touches                      # jamais Ctrl+W dans Word


def test_copier_verifie():
    f = pose()
    assert dis("copie ça")[1] == "Copié."
    f.selection = False
    assert "rien n'est sélectionné" in dis("copie")[1]
    f.pp[1] = False
    assert "vide" in dis("colle")[1] and "ctrl+v" not in f.touches
    dis("appuie trois fois sur tab"); assert f.touches[-3:] == ["tab"] * 3
    f.admin.add(500)
    assert "administrateur" in dis("appuie sur entrée")[1]


def test_accord_avant_supprimer_et_envoyer():
    f = pose(Fenetre(30, "Photos - Explorateur de fichiers", "cabinetwclass", 800, "explorer"))
    demandes = []
    R.confirm = lambda q, *a: demandes.append(q) or False
    f.texte = False
    assert dis("appuie sur supprimer")[1] == "D'accord, je ne le fais pas." and demandes and not f.touches
    f.texte = True
    dis("appuie sur supprimer"); assert f.touches == ["suppr"] and len(demandes) == 1          # dans un texte : pas de question
    f = pose(Fenetre(40, "Paul - WhatsApp", "x", 900, "whatsapp"))
    R.confirm = lambda q, *a: demandes.append(q) or False
    R.phrase = "réponds à Paul que je viens"                                                    # le modèle appuie de lui-même
    assert "Action annulée" in tools.execute("geste", {"action": "entree"}) and not f.touches
    dis("appuie sur entrée"); assert f.touches == ["entree"]                                    # il l'a dit : pas de question


def test_plein_ecran():
    f = pose(chrome(titre="Recette - YouTube - Google Chrome"))
    f.sur_touche = {"f": lambda b: b.r.update({10: (0, 0, 1920, 1080)}), "echap": lambda b: b.r.update({10: (0, 0, 900, 700)})}
    assert dis("mets la vidéo en plein écran")[1] == "Plein écran." and f.touches == ["f"]
    assert dis("quitte le plein écran")[1] == "Fini le plein écran."
    f = pose(word())
    assert "agrandi" in dis("plein écran")[1] and not f.touches                                 # F11 ferait autre chose dans Word


def test_enregistrer_et_rechercher():
    f = pose(Fenetre(50, "*notes.txt - Bloc-notes", "notepad", 910, "notepad"))
    f.sur_touche = {"ctrl+s": lambda b: setattr(b.f[50], "titre", "notes.txt - Bloc-notes")}
    assert dis("enregistre")[1] == "Enregistré."
    f.sur_touche = {"ctrl+s": lambda b: b.menus.update({50: [51]})}
    assert "où enregistrer" in dis("enregistre")[1]
    f = pose(Fenetre(60, "Boîte de réception - Outlook", "x", 920, "outlook"))
    dis("cherche facture dans la page")
    assert f.touches == ["ctrl+e", "entree"] and f.textes == ["facture"]                        # Ctrl+F y transfère le mail


# --------------------------------------------------------------------------- numéros
def _els(*noms):
    return [numeros.Element(n, "Button", (110, 110 + 40 * i, 210, 140 + 40 * i)) for i, n in enumerate(noms)]


def test_numeros_puis_clic():
    f = pose()
    numeros.relever_brut = lambda hwnds: _els("Accueil", "Connexion", "Aide")
    assert direct.match("2", CFG, shortcuts={}) is None and not gestes_voix.attendu("2")
    assert dis("montre les numéros")[1] == "3 numéros."
    cadre, items, grille = numeros.calque.vu[-1]
    assert [n for n, _ in items] == [1, 2, 3] and not grille
    assert gestes_voix.attendu("2") and gestes_voix.attendu("clique sur le deux") and not gestes_voix.attendu("il a deux ans")
    assert dis("deux")[1] == "J'ai cliqué sur « Connexion »." and f.clics == [(160, 165, "gauche", False)]
    assert numeros.actif() == "" and numeros.calque.caches                                     # effacés au clic
    for phrase, attendu in {"double-clique 1": ("gauche", True), "clic droit 1": ("droit", False), "clique sur le 1": ("gauche", False),
                            "numéro un": ("gauche", False), "le 1": ("gauche", False), "double-clique sur le 1": ("gauche", True)}.items():
        dis("montre les numéros"); dis(phrase)
        assert f.clics[-1][2:] == attendu, phrase
    dis("affiche les numéros")
    assert "de 1 à 3" in dis("clique sur le 9")[1] and numeros.actif() == "numeros"
    assert dis("cache les numéros")[1] == "C'est caché." and numeros.actif() == ""
    dis("montre les numéros"); numeros.etat.t -= 21
    assert numeros.actif() == "" and direct.match("2", CFG, shortcuts={}) is None               # 20 s passées


def test_numero_risque_demande():
    f = pose()
    numeros.relever_brut = lambda hwnds: _els("Répondre", "Envoyer", "Éléments envoyés")
    demandes = []
    R.confirm = lambda q, *a: demandes.append(q) or False
    dis("montre les numéros")
    assert dis("2")[1] == "D'accord, je ne le fais pas." and "Envoyer" in demandes[0] and not f.clics
    assert numeros.risque("Payer maintenant") and numeros.risque("Supprimer") and numeros.risque("Publier") and numeros.risque("Send")
    for sur in ("Éléments envoyés", "Éléments supprimés", "Mes commandes", "Papier peint", "Transparence", "Se connecter"):
        assert not numeros.risque(sur), sur


def test_element_qui_a_bouge_ou_disparu():
    f = pose()
    class U:
        class CurrentBoundingRectangle: left, top, right, bottom = 300, 300, 400, 340
    class Parti:
        @property
        def CurrentBoundingRectangle(self): e = OSError("disparu"); e.hresult = -2147220991; raise e
    a, b = _els("Un", "Deux"); a.uia, b.uia = U(), Parti()
    numeros.relever_brut = lambda hwnds: [a, b]
    dis("montre les numéros"); dis("1"); assert f.clics == [(350, 320, "gauche", False)]          # la page a défilé : bonne place
    a.rect = (110, 110, 210, 140)
    dis("montre les numéros")
    assert "n'est plus là" in dis("2")[1] and len(f.clics) == 1


def test_grille_de_repli():
    f = pose(chrome()); f.r[10] = (0, 0, 900, 900)
    def panne(h): raise OSError("rien")
    numeros.relever_brut = panne
    _, dit = dis("montre les numéros")
    assert "grille" in dit and numeros.actif() == "grille" and numeros.calque.vu[-1][2]
    assert dis("5")[1] == "5." and numeros.etat.region == (300, 300, 600, 600)
    dis("cinq"); assert numeros.etat.region == (400, 400, 500, 500)
    dis("reviens"); assert numeros.etat.region == (300, 300, 600, 600)
    assert dis("clique")[1] == "Cliqué." and f.clics == [(450, 450, "gauche", False)] and numeros.actif() == ""
    assert direct.match("clique", CFG, shortcuts={}) is None
    dis("grille"); dis("double-clique sur le 1"); assert f.clics[-1] == (150, 150, "gauche", True)
    numeros.calque.panne = "TclError"
    out = tools.execute("numeros", {"action": "grille"})
    assert out.startswith("ERREUR") and numeros.actif() == ""                                   # rien d'affiché : on le dit


def test_clique_sur_un_nom():
    f = pose()
    numeros.relever_brut = lambda hwnds: _els("Se connecter", "Paramètres", "Enregistrer sous", "Aide", "Envoyer")
    assert dis("clique sur paramètre")[1] == "J'ai cliqué sur « Paramètres »." and f.clics[-1][:2] == (160, 165)
    assert "Se connecter" in dis("clique sur connecter")[1]
    assert "Enregistrer sous" in dis("appuie sur le bouton enregistrer")[1]
    assert "je ne vois pas" in dis("clique sur facturation")[1] and len(f.clics) == 3
    demandes = []
    R.confirm = lambda q, *a: demandes.append(q) or True
    dis("clique sur envoyer"); assert len(demandes) == 1 and len(f.clics) == 4
    numeros.relever_brut = lambda hwnds: _els("Télécharger", "Télécharger", "Aide")
    o, dit = dis("clique sur télécharger")
    assert dit == "Il y en a 2, dis le numéro." and len(f.clics) == 4 and numeros.actif()
    dis("le 2"); assert f.clics[-1][:2] == (160, 165)
    numeros.relever_brut = lambda hwnds: []
    assert "grille" in dis("clique sur aide")[1]


def test_tri_du_releve():
    E = numeros.Element
    bruts = [E("Bas", "Button", (10, 300, 60, 320)), E("Ligne", "ListItem", (10, 10, 200, 40)), E("Lien", "Hyperlink", (12, 11, 199, 39)),
             E("Dehors", "Button", (5000, 10, 5050, 40)), E("Caché", "Button", (10, 100, 60, 120), visible=False), E("Mince", "Button", (10, 10, 12, 40)),
             E("Droite", "Button", (300, 12, 360, 38))]
    assert [e.nom for e in numeros.trier(bruts, [(0, 0, 1000, 800)])] == ["Ligne", "Droite", "Bas"]


def test_pastilles_ne_se_recouvrent_pas():
    items = [(i, (10 + 9 * (i % 6), 10 + 9 * (i // 6), 18 + 9 * (i % 6), 18 + 9 * (i // 6))) for i in range(1, 25)]
    p = pastilles.disposer(items, 800, 600, 13)
    assert len(p) == 24
    croise = [(a, b) for i, a in enumerate(p) for b in p[i + 1:]
              if a[1] < b[1] + b[3] and b[1] < a[1] + a[3] and a[2] < b[2] + b[4] and b[2] < a[2] + a[4]]
    assert len(croise) <= 2, croise                                                              # 24 icônes de 8 pixels
    assert all(0 <= x <= 800 - l and 0 <= y <= 600 - h for _, x, y, l, h in p)


# --------------------------------------------------------------------------- texte, son, médias
def test_taper_texte():
    f = pose()
    assert dis("tape bonjour Paul, ça va ?")[1] == "Texte tapé dans Chrome." and f.textes == ["bonjour Paul, ça va\xa0?"]
    dis("écris ici : à demain."); assert f.textes[-1] == "à demain"
    dis("tape Rennes et appuie sur entrée"); assert f.textes[-1] == "Rennes" and f.touches == ["entree"]
    import types
    colle = types.SimpleNamespace(v="avant", paste=lambda: colle.v, copy=lambda t: setattr(colle, "v", t))
    saved, sys.modules["pyperclip"] = sys.modules.get("pyperclip"), colle
    delai, system.RENDRE_APRES = system.RENDRE_APRES, 0.05
    try:
        long = "ligne une\nligne deux"
        tools.execute("taper_texte", {"texte": long})
        assert f.touches[-1] == "ctrl+v" and colle.v == long                                    # encore là pour un logiciel lent
        time.sleep(0.25); assert colle.v == "avant"                                              # puis rendu
        tools.execute("taper_texte", {"texte": long}); colle.v = "copié par JB"
        time.sleep(0.25); assert colle.v == "copié par JB"                                       # sa copie n'est pas écrasée
    finally:
        system.RENDRE_APRES = delai
        if saved is not None: sys.modules["pyperclip"] = saved
        else: sys.modules.pop("pyperclip", None)


def test_entrees_windows():
    assert ctypes.sizeof(bureau.ENTREE) == 40 or ctypes.sizeof(ctypes.c_void_p) == 4             # taille exigée par SendInput
    e = bureau.entrees_texte("é😀")
    assert [x.u.ki.wScan for x in e[::2]] == [0xE9, 0xD83D, 0xDE00] and e[0].u.ki.dwFlags == 4 and e[1].u.ki.dwFlags == 6
    t = bureau.entrees_touches(bureau.touches("ctrl+maj+t"))
    assert [(x.u.ki.wVk, x.u.ki.dwFlags) for x in t] == [(0x11, 0), (0x10, 0), (0x54, 0), (0x54, 2), (0x10, 2), (0x11, 2)]
    assert bureau.touches("ctrl++") == [0x11, 0x6B]
    try:
        bureau.touches("ctrl+bidule"); raise AssertionError("touche inconnue acceptée")
    except ValueError:
        pass


class FauxSon:
    def __init__(self, n=50, coupe=False, joue=False): self.n, self.c, self.joue = n, coupe, joue
    def niveau(self, p=None):
        if p is not None: self.n = max(0, min(100, p))
        return self.n
    def coupe(self, oui=None):
        if oui is not None: self.c = oui
        return self.c
    def pic(self): return 0.2 if self.joue else 0.0


def test_son_par_etat_reel():
    pose()
    s = FauxSon(); saved = son.ouvrir, system._press
    son.ouvrir = lambda: s
    system._press = lambda vk, times=1: (_ for _ in ()).throw(AssertionError("touche inutile"))
    try:
        assert dis("remets le son")[1] == "Le son n'était pas coupé." and not s.c                # avant : ça le coupait
        assert dis("coupe le son")[1] == "Son coupé." and s.c
        assert dis("coupe le son")[1] == "Le son est déjà coupé." and s.c
        assert dis("remets le son")[1] == "Son remis." and not s.c
        assert tools.execute("volume", {"action": "niveau", "niveau": 33}) == "Volume à 33 %." and s.n == 33
        assert tools.execute("volume", {"action": "monter"}) == "Volume à 43 %."
        appuis = []
        son.ouvrir = lambda: None; system._press = lambda vk, times=1: appuis.append((vk, times))
        assert dis("remets le son")[1] == "Je remets le son." and appuis == [(0xAF, 1), (0xAE, 1)]   # jamais la bascule : elle couperait
        assert dis("coupe le son")[1] == "Je coupe le son." and appuis[-1] == (0xAD, 1)
    finally:
        son.ouvrir, system._press = saved


def test_pause_et_reprise():
    pose()
    s = FauxSon(joue=True); appuis = []; sessions = []
    saved = son.ouvrir, system._press, system._session
    son.ouvrir = lambda: s
    bureau.attendre = _attendre
    def touche(vk, times=1): appuis.append(vk); s.joue = not s.joue
    system._press = touche
    etat = {"v": ""}
    system._session = lambda quoi: sessions.append(quoi) or etat["v"]
    try:
        assert dis("mets la musique en pause")[1] == "Pause." and not s.joue and len(appuis) == 1
        etat["v"] = "DEJA"
        assert dis("pause")[1] == "Rien n'est en lecture." and not s.joue and len(appuis) == 1     # avant : ça relançait
        assert dis("reprends la musique")[1] == "Je reprends." and s.joue and len(appuis) == 2
        assert dis("reprends la musique")[1] == "C'est déjà en lecture." and s.joue and len(appuis) == 2
        assert sessions == ["pause", "lecture"]
        s.joue = False; etat["v"] = "AUCUNE"; system._press = lambda vk, times=1: appuis.append(vk)
        assert dis("reprends la musique")[1] == "Il n'y a rien à reprendre."
        etat["v"] = ""
        assert "ERREUR" in tools.execute("media", {"action": "pause"})                            # on ne sait pas : on le dit
    finally:
        son.ouvrir, system._press, system._session = saved
        bureau.attendre = lambda vrai, delai=0.8, pas=0.04: _attendre(vrai, min(delai, 0.12), 0.01)


# --------------------------------------------------------------------------- défauts trouvés à la relecture
def test_attaque_phrases():
    """Phrases de la pièce ou pour le cerveau qui partaient en geste."""
    pose()
    for p in ("tape-toi ça", "tape toi un bon film", "tape nous un café", "tape quelque chose", "tape n'importe quoi", "tape rien",
              "écris ici ton avis sur la réforme", "écris ici un message pour Paul", "tape ici la date de demain", "refais ça",
              "arrête la voiture de force", "la pause", "passe à table", "retour à la ligne près", "page 3", "coupe le pain",
              "remonte les bretelles", "descends les poubelles", "montre-moi les numéros de téléphone", "zoome sur la photo",
              "agrandis la photo", "tout en bas de l'échelle", "imprime la recette", "appuie fort", "tue le temps", "espace"):
        assert direct.match(p, CFG, shortcuts={}) is None, p
    assert dis("tape le mot rien")[0].args == {"texte": "rien"} and dis("écris ici : un pain")[0].args == {"texte": "un pain"}
    assert direct.match("descends trois fois", CFG, shortcuts={}).args["action"] == "descendre"


def test_suite_seulement_juste_apres():
    """« annule ça » après un minuteur ne doit pas faire Ctrl+Z dans la fenêtre."""
    f = pose(); garde = R.demande
    try:
        dis("colle"); R.demande += 1
        assert gestes_voix.match("annule ça", "annule ca", CFG).args["action"] == "annuler"
        dis("descends"); R.demande += 1
        assert dis("encore")[1] == "Je descends."                       # à la suite : oui, et encore la fois d'après
        R.demande += 1; assert dis("encore")[1] == "Je descends."
        R.demande += 2                                                  # autre chose a été demandé entre-temps
        assert gestes_voix.match("continue", "continue", CFG) is None and gestes_voix.match("plus bas", "plus bas", CFG) is None
        dis("colle"); R.demande += 2
        assert gestes_voix.match("annule ça", "annule ca", CFG) is None
    finally:
        R.demande = garde


def test_projet_ouvert_garde_ses_demandes():
    from jarvis import projets
    pose(); garde = projets.current
    projets.current = lambda *a, **k: {"nom": "site"}
    try:
        assert gestes_voix.match("agrandis le texte", "agrandis le texte", CFG) is None
        assert gestes_voix.match("zoome", "zoome", CFG).args["action"] == "zoom_plus"
    finally:
        projets.current = garde


def test_onglet_nomme_jarvis():
    t = lambda titre, exe: bureau.est_jarvis(Fenetre(9, titre, "x", 78, exe))
    assert not t("Jarvis 0.45 — Mozilla Firefox", "firefox") and not t("Jarvis - Personnel – Microsoft\u200b Edge", "msedge")
    assert t("Jarvis", "msedge") and t("JARVIS · Studio", "chrome")


def test_terminal_sans_degats():
    """Ctrl+C arrêterait le programme en cours, Ctrl+F puis Entrée exécuterait le mot cherché."""
    f = pose(Fenetre(70, "PowerShell", "x", 930, "windowsterminal"))
    f.sur_touche = {"ctrl+inser": lambda b: b.pp.__setitem__(0, b.pp[0] + 1)}
    assert dis("copie ça")[1] == "Copié." and dis("colle")[1].startswith("Collé") and "ne peut pas couper" in dis("coupe la sélection")[1]
    dis("cherche rm dans la page")
    assert f.touches == ["ctrl+inser", "maj+inser", "ctrl+maj+f", "entree"]
    f = pose(Fenetre(71, "cmd", "x", 931, "cmd"))
    assert "je ne sais pas chercher" in dis("cherche rm dans la page")[1] and not f.touches and not f.textes


def test_ancrer_sans_mentir():
    f = pose(); f.r[10] = (0, 0, 1920, 1040); f.placer = lambda h, c: None                      # elle ne bouge pas
    assert "n'a pas voulu se déplacer" in dis("mets la fenêtre à gauche")[1]
    f = pose()                                                                                    # largeur minimale 1200
    f.placer = lambda h, c: f.r.__setitem__(h, (c[0], c[1], c[0] + max(1200, c[2] - c[0]), c[3]))
    assert "refuse d'être aussi étroit" in dis("mets la fenêtre à droite")[1] and f.r[10][2] == 1920
    f = pose(); f.r[10] = (0, 0, 1920, 1080); f.e[10] = "agrandie"; f.encadree = lambda h: True    # écran sans barre des tâches
    f.sur_touche = {"f11": lambda b: setattr(b, "encadree", lambda h: False)}
    assert dis("plein écran")[1] == "Plein écran." and f.touches == ["f11"]


def test_souris_reprise_pendant_le_defilement():
    f = pose(); saved, gestes.CONTINU["pause"] = gestes.CONTINU["pause"], 0.02
    try:
        dis("continue de descendre"); time.sleep(0.08)
        f.pt = (3000, 50); time.sleep(0.15)                                                       # JB bouge sa souris
        assert not gestes.defilement.actif() and f.pt == (3000, 50)
        numeros.relever_brut = lambda hwnds: _els("Un", "Deux")
        dis("continue de descendre"); dis("montre les numéros")
        assert not gestes.defilement.actif()                                                      # des numéros sur une page qui bouge : non
    finally:
        gestes.CONTINU["pause"] = saved
        gestes.defilement.stop()


def test_defilements_simultanes():
    import threading
    pose(); out = []
    ts = [threading.Thread(target=lambda i=i: out.append(tools.execute("geste", {"action": ("defiler", "stop")[i % 2]}))) for i in range(12)]
    for t in ts: t.start()
    for t in ts: t.join(10)
    gestes.defilement.stop()
    assert len(out) == 12 and not [o for o in out if "Error" in o], out


def test_envoi_toujours_avec_accord():
    f = pose(Fenetre(40, "Paul - WhatsApp", "x", 900, "whatsapp")); demandes = []
    R.confirm = lambda q, *a: demandes.append(q) or False
    for phrase in ("réponds à Paul que je viens", "prépare la réponse mais n'envoie pas", "écris-lui sans l'envoyer"):
        R.phrase = phrase
        assert "Action annulée" in tools.execute("taper_texte", {"texte": "je viens", "entree": True}), phrase
        assert "Action annulée" in tools.execute("raccourci_clavier", {"touches": "enter"}), phrase
        assert "Action annulée" in tools.execute("geste", {"action": "entree"}), phrase
    assert not f.textes and not f.touches and len(demandes) == 9
    dis("tape je viens et appuie sur entrée"); assert f.textes == ["je viens"] and f.touches == ["entree"] and len(demandes) == 9
    f = pose(Fenetre(30, "Photos", "cabinetwclass", 800, "explorer")); f.texte = False
    R.confirm = lambda q, *a: demandes.append(q) or False
    assert "Action annulée" in tools.execute("raccourci_clavier", {"touches": "shift+delete"}) and not f.touches


def test_risques_reconnus():
    r = numeros.risque
    for n in ("btnDelete", "Valider le paiement", "Confirmer l'achat", "Procéder au paiement", "Effectuer un virement", "Réserver",
              "Ne pas enregistrer", "Don't save", "Supprimer le produit Chaise de bureau ergonomique noire avec accoudoirs du panier"):
        assert r(n, "Button"), n
    for n in ("Répondre", "Rejeter", "Projeter", "Commandes rapides", "Moyens de paiement", "Play", "Confirmer"):
        assert not r(n, "Button"), n
    assert not r("Le gouvernement va publier un rapport très attendu sur la question du logement en France", "Hyperlink")


def test_jamais_le_bouton_contraire():
    """Seul le contraire est à l'écran : on ne clique pas dessus."""
    f = pose()
    for dit, seul in (("connexion", "Déconnexion"), ("installer", "Désinstaller"), ("activer", "Désactiver"),
                      ("accepter", "Continuer sans accepter"), ("non", "Nom")):
        numeros.relever_brut = lambda hwnds: _els(seul, "Aide")
        assert "je ne vois pas" in dis(f"clique sur {dit}")[1], dit
    assert not f.clics
    a, b, c = _els("Télécharger", "Télécharger", "Aide"); a.visible = b.visible = False
    numeros.relever_brut = lambda hwnds: [a, b, c]
    assert "hors de vue" in dis("clique sur télécharger")[1] and not f.clics                      # pas le premier venu


def test_defiler_efface_les_numeros():
    """La page bouge sous les pastilles : « 2 » cliquerait autre chose que ce qu'il voit."""
    f = pose(); numeros.relever_brut = lambda hwnds: _els("Un", "Deux")
    dis("montre les numéros"); dis("descends")
    assert not numeros.actif() and numeros.calque.caches and direct.match("2", CFG, shortcuts={}) is None and not f.clics


def test_grille_eteinte_ne_clique_pas():
    pose(); numeros.relever_brut = lambda hwnds: []
    dis("grille"); numeros.etat.t -= 15; dis("12"); numeros.etat.t -= 6                            # l'erreur ne prolonge pas l'affichage
    assert numeros.actif() == ""


def test_fermer_vise_le_bon_logiciel():
    import psutil
    pose(); saved = psutil.process_iter
    procs = [_P(n, 40 + i) for i, n in enumerate(("1Password.exe", "msedgewebview2.exe", "msedge.exe", "steam.exe", "WINWORD.EXE", "Discord.exe"))]
    psutil.process_iter = lambda *a, **k: list(procs)
    try:
        nom = lambda k: {p.info["name"] for p in system._procs(k)}
        assert nom("word") == nom("microsoft word") == {"WINWORD.EXE"} and nom("edge") == {"msedge.exe"}    # pas 1Password
        assert nom("team") == set() and nom("discord") == {"Discord.exe"}
    finally:
        psutil.process_iter = saved
    f = pose(); psutil.process_iter = lambda *a, **k: []
    try:
        assert tools.execute("fermer_application", {"nom": "winword"}) == "Word est fermé." and 20 not in f.f
    finally:
        psutil.process_iter = saved


def test_volume_action_inconnue():
    s = FauxSon(20); saved = son.ouvrir; son.ouvrir = lambda: s
    try:
        assert tools.execute("volume", {"action": "couper"}) == "Son coupé." and s.n == 20
        assert tools.execute("volume", {"action": "danser"}).startswith("ERREUR") and s.n == 20    # avant : réglé à 50 %
    finally:
        son.ouvrir = saved


def test_deux_collages_rendent_le_presse_papiers():
    import types
    pose(); colle = types.SimpleNamespace(v="à JB", paste=lambda: colle.v, copy=lambda t: setattr(colle, "v", t))
    saved, sys.modules["pyperclip"] = sys.modules.get("pyperclip"), colle
    delai, system.RENDRE_APRES = system.RENDRE_APRES, 0.4
    try:
        tools.execute("taper_texte", {"texte": "a\nb"}); tools.execute("taper_texte", {"texte": "c\nd"})
        time.sleep(0.8); assert colle.v == "à JB", colle.v
    finally:
        system.RENDRE_APRES = delai
        if saved is not None: sys.modules["pyperclip"] = saved
        else: sys.modules.pop("pyperclip", None)


def test_raccourcis_signes():
    f = pose(); f.touche_de = lambda c: {",": [0xBC], ".": [0x10, 0xBE]}.get(c, [0])
    assert bureau.touches("ctrl+,") == [0x11, 0xBC] and bureau.touches("ctrl+.") == [0x11, 0x10, 0xBE]
    assert bureau.touches("flèche bas") == [0x28] and bureau.touches("volumeup") == [0xAF]
    assert "touche inconnue" in tools.execute("raccourci_clavier", {"touches": "ctrl+§"})


# --------------------------------------------------------------------------- outils
def test_outils_declares():
    for nom in ("geste", "numeros", "cliquer", "interface", "taper_texte", "fermer_application", "fenetres", "volume", "media"):
        t = tools.TOOLS[nom]
        assert t.court and len(t.court) <= 140, (nom, len(t.court))
    assert tools.TOOLS["interface"].required == ["action"]
    assert set(gestes.FENETRE) | set(gestes.TOUCHES) | gestes.REPETABLES <= set(gestes.ACTIONS)
    assert set(gestes.SYNONYMES.values()) <= set(gestes.ACTIONS)
    assert {a for a, _, _ in gestes_voix._REGLES} <= set(gestes.ACTIONS)
    pose()
    for a in gestes.ACTIONS:                                                                      # aucun geste ne plante
        out = tools.execute("geste", {"action": a, "valeur": "x" if a in ("rechercher",) else ""})
        assert isinstance(out, str) and "Error" not in out, (a, out)
        bureau.ecran = Faux(chrome(), word())
    gestes.defilement.stop()
    assert tools.execute("geste", {"action": "danser"}).startswith("ERREUR")
    bureau.ecran = None                                                                           # hors de Windows
    for nom, a in (("geste", {"action": "copier"}), ("numeros", {"action": "montrer"}), ("cliquer", {"nom": "ok"}),
                   ("taper_texte", {"texte": "a"}), ("fenetres", {"action": "lister"}), ("raccourci_clavier", {"touches": "f5"})):
        assert "uniquement sous Windows" in tools.execute(nom, a), nom


def test_filtre_de_la_piece():
    """Sans « Jarvis », « 2 » passe le filtre seulement quand les numéros sont affichés."""
    from jarvis import voice
    pose()
    numeros.relever_brut = lambda hwnds: _els("Accueil", "Connexion")
    v = voice.Listener.__new__(voice.Listener)
    v.cfg, v.last, v._fin_parole = {"filtre_adresse": True}, {}, 0.0
    assert not v.for_me("deux")
    dis("montre les numéros")
    assert v.for_me("deux") and not v.for_me("le chat dort sur le canapé")
    dis("cache les numéros"); assert not v.for_me("deux")


def test_vitesse_de_reconnaissance():
    pose()
    phrases = ["descends un peu", "quel est le meilleur vin pour un gigot", "raconte moi une histoire de pirates en trois phrases"] * 40
    t0 = time.perf_counter()
    for p in phrases:
        gestes_voix.match(p, direct.fold(p), CFG)
    ms = (time.perf_counter() - t0) * 1000 / len(phrases)
    assert ms < 5, f"{ms:.1f} ms par phrase"


if __name__ == "__main__":
    fails = 0
    garde = (bureau.ecran, numeros.relever_brut, R.config, R.confirm)
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok  {name}")
            except Exception as e:
                fails += 1
                print(f"ECHEC {name} {type(e).__name__} {e}")
    bureau.ecran, numeros.relever_brut, R.config, R.confirm = garde
    print(f"{fails} échec(s)" if fails else "TOUS LES TESTS PASSENT")
    sys.exit(1 if fails else 0)
