"""Jarvis 0.45 « composes » : outils qui font tout l'enchaînement (tri, dernier fichier, vidéo, mail, factures, document,
point du jour, résumé), leurs ordres directs, et le banc croisé. Rien n'est ouvert ni envoyé.
Lancer : python tests/test_045_composes.py"""
import datetime as dt
import os
import sys
import tempfile
import time
import types
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path

RACINE = Path(tempfile.mkdtemp(prefix="jarvis_composes_"))
for _d in ("Desktop", "Documents", "Downloads", "Pictures/Screenshots", "Videos", "Music"):
    (RACINE / _d).mkdir(parents=True)
os.environ.update(HOME=str(RACINE), USERPROFILE=str(RACINE), JARVIS_SANS_FENETRE="1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from jarvis import config as C, direct  # noqa: E402

C.DATA = RACINE / "data"
C.DATA.mkdir()
from jarvis import tools  # noqa: E402
from jarvis.tools import annulation, composes, files, mail, system  # noqa: E402

CFG = C.load_config()
tools.runtime.config = CFG
OUVERTS: list = []
tools.TOOLS["ouvrir_fichier"].func = lambda chemin: OUVERTS.append(chemin) or f"Ouvert : {chemin}"
tools.TOOLS["ouvrir_application"].func = lambda nom, arguments="": OUVERTS.append((nom, arguments)) or f"Lancé : {nom}"
MO = 2**20


def pose(chemin: str, taille: float = 0.01, jours: float = 0, contenu: bytes = b"") -> Path:
    p = RACINE / chemin
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        f.write(contenu)
        if not contenu:
            f.truncate(int(taille * MO))
    t = time.time() - jours * 86400
    os.utime(p, (t, t))
    if sys.platform == "win32":                     # Windows retient aussi la date d'arrivée du fichier : la même
        import pywintypes
        import win32con
        import win32file
        h = win32file.CreateFile(str(p), win32con.GENERIC_WRITE, 0, None, win32con.OPEN_EXISTING, 0, None)
        win32file.SetFileTime(h, pywintypes.Time(t), None, None)
        h.Close()
    return p


def barres(texte: str) -> str:
    """Les chemins dits par Windows ont des barres inverses."""
    return texte.replace("\\", "/")


def vide(*dossiers):
    import shutil
    for d in dossiers:
        shutil.rmtree(RACINE / d, ignore_errors=True)
        (RACINE / d).mkdir(parents=True)


def demande(n: int, phrase: str = ""):
    tools.runtime.demande, tools.runtime.phrase = n, phrase


def telechargements():
    vide("Downloads", "Documents")
    for nom, mo, j in (("facture-edf.pdf", .3, 8), ("plan-maison.pdf", 12.4, 48), ("notice-tv.pdf", 6.1, 53),
                       ("billet-train.pdf", .2, 2), ("catalogue-ikea.pdf", 48, 106), ("dalle.jpg", 7.2, 5)):
        pose(f"Downloads/{nom}", mo, j)


# ------------------------------------------------------------------------------------------------ tri
def test_tri_pdf_et_annulation_globale():
    telechargements()
    pose("Documents/archives/plan-maison.pdf", .1)              # doublon de nom, dossier existant en minuscules
    demande(1)
    r = tools.execute("trier_fichiers", {"dossier": "mes téléchargements", "types": "pdf", "taille_min_mo": 5,
                                         "destination": r"Documents\Archives", "action": "deplacer"})
    assert barres(r).startswith("3 PDF déplacés dans Documents/archives, 66,5 Mo."), r
    dest = RACINE / "Documents/archives"
    assert (dest / "plan-maison (2).pdf").stat().st_size == int(12.4 * MO) and (dest / "plan-maison.pdf").stat().st_size < MO
    assert "1 renommé" in r and sorted(x.name for x in (RACINE / "Downloads").iterdir()) == \
        ["billet-train.pdf", "dalle.jpg", "facture-edf.pdf"]
    assert len([x for x in annulation._records if x["demande"] == 1]) == 1          # UNE annulation pour les trois
    demande(2)
    assert tools.execute("annuler", {}).startswith("Annulé : 3 PDF")
    assert len(list((RACINE / "Downloads").iterdir())) == 6 and [x.name for x in dest.iterdir()] == ["plan-maison.pdf"]


def test_tri_par_type_age_lister_copier():
    telechargements()
    pose("Downloads/film.mp4.crdownload", 1)
    demande(3)
    r = tools.execute("trier_fichiers", {"dossier": "telechargements", "action": "lister", "plus_vieux_que_jours": 30})
    assert r.startswith("3 fichiers dans Téléchargements, 66,5 Mo au total."), r
    r = tools.execute("trier_fichiers", {"dossier": "telechargements", "types": "images", "action": "copier",
                                         "destination": "Photos du chantier"})
    assert barres(r).startswith("1 image copiée dans Documents/Photos du chantier, 7,2 Mo."), r
    demande(4)
    r = tools.execute("trier_fichiers", {"dossier": "telechargements", "action": "deplacer", "par": "type"})
    assert "rangés par type" in r and "5 dans PDF, 1 dans Images" in r, r
    assert (RACINE / "Downloads/film.mp4.crdownload").exists()                       # téléchargement en cours : laissé
    demande(5)
    tools.execute("annuler", {})
    assert not (RACINE / "Downloads/PDF").exists() and (RACINE / "Downloads/dalle.jpg").exists()
    assert "rien n'a bougé" in tools.execute("trier_fichiers", {"dossier": "telechargements", "types": "zip",
                                                               "action": "deplacer", "destination": "documents/x"})
    assert not (RACINE / "Documents/x").exists()


def test_tri_refus():
    e = lambda **a: tools.execute("trier_fichiers", a)              # noqa: E731
    telechargements()
    assert e(dossier="maison", action="deplacer", par="type").startswith(("ERREUR", "Aucun"))
    pose("traine.txt")
    assert "je ne range pas" in e(dossier="maison", action="deplacer", par="type")
    (RACINE / "traine.txt").unlink()
    assert "destination" in e(dossier="telechargements", action="deplacer")
    assert "introuvable" in e(dossier="vacances 1987", action="lister")
    assert "type de fichier inconnu" in e(dossier="telechargements", action="lister", types="bidules")
    assert e(dossier="telechargements", action="deplacer", types="pdf", destination=os.environ["SystemRoot"] + "\\x" if os.name == "nt" else "/etc/x").startswith("ERREUR")
    assert len(list((RACINE / "Downloads").iterdir())) == 6


def test_tri_corbeille_seulement_avec_accord():
    telechargements()
    vus, jetes = [], []
    faux = types.ModuleType("send2trash")
    faux.send2trash = lambda p: jetes.append(p) or os.unlink(p)
    avant, sys.modules["send2trash"] = sys.modules.get("send2trash"), faux
    conf = tools.runtime.confirm
    try:
        CFG.setdefault("securite", {})["confirmations"] = False                     # l'accord est demandé quand même
        tools.runtime.confirm = lambda q, d="": vus.append((q, d)) or False
        r = tools.execute("trier_fichiers", {"dossier": "telechargements", "types": "pdf", "action": "supprimer"})
        assert r.startswith("Action annulée") and not jetes and "5 PDF" in vus[0][0] and "67,0 Mo" in vus[0][0], (r, vus)
        tools.runtime.confirm = lambda q, d="": True
        demande(6)
        r = tools.execute("trier_fichiers", {"dossier": "telechargements", "types": "pdf", "nom_contient": "billet",
                                             "action": "supprimer"})
        assert r.startswith("1 PDF à la corbeille") and len(jetes) == 1
        demande(7)
        tools.execute("annuler", {})
        assert (RACINE / "Downloads/billet-train.pdf").exists()
        vus.clear()
        tools.runtime.confirm = lambda q, d="": vus.append(q) or True
        tools.execute("trier_fichiers", {"dossier": "telechargements", "action": "lister"})
        assert not vus                                                              # rien à demander pour lister
    finally:
        tools.runtime.confirm = conf
        if avant is not None:
            sys.modules["send2trash"] = avant


# ------------------------------------------------------------------------------------------------ fichier récent
def test_fichier_recent():
    vide("Pictures", "Downloads", "Videos")
    pose("Pictures/Screenshots/Capture d'écran 2026-12-02 101512.png", .4, 23)
    neuf = pose("Pictures/Screenshots/Capture d'écran 2026-12-19 213455.png", 1.1, 1)
    pose("Pictures/capture_20261201_101010.png", .4, 24)
    photo = pose("Pictures/Noël/IMG_001.jpg", 3, 2)
    dl = pose("Downloads/devis.pdf", .2, .1)
    pose("Downloads/film.part", 9)
    OUVERTS.clear()
    r = tools.execute("fichier_recent", {"type": "capture", "avec": "Paint"})
    assert OUVERTS == [("Paint", f'"{neuf}"')] and r.startswith("J'ouvre ta dernière capture, hier") and "Paint" in r, (r, OUVERTS)
    tools.execute("fichier_recent", {"type": "photo"})
    assert OUVERTS[-1] == str(photo)                                                # une capture n'est pas une photo
    r = tools.execute("fichier_recent", {"type": "telechargement", "action": "chemin"})
    assert str(dl) in r and len(OUVERTS) == 2
    assert tools.execute("fichier_recent", {"type": "video"}).startswith("ERREUR")
    ouvre = tools.TOOLS["ouvrir_application"].func
    try:
        tools.TOOLS["ouvrir_application"].func = lambda n, a="": "ERREUR : rien n'est apparu"
        assert tools.execute("fichier_recent", {"type": "capture", "avec": "Paint"}).startswith("ERREUR")   # jamais annoncé fait
    finally:
        tools.TOOLS["ouvrir_application"].func = ouvre


# ------------------------------------------------------------------------------------------------ vidéo
def test_temps_et_zoom():
    for dit, s in {"14": 14, 14: 14, "1:30": 90, "1:02:03": 3723, "une minute trente": 90, "la seconde 14": 14,
                   "à partir de la seconde quatorze": 14, "la minute 3": 180, "1 min 30": 90, "1h05": 3900, "90 s": 90, "": 0,
                   "deux minutes": 120, "début": 0}.items():
        assert composes.temps(dit) == s, (dit, composes.temps(dit))
    for dit, z in {"x2": 2, "2": 2, 2: 2, "200 %": 2, "deux": 2, "double": 2, "1,5": 1.5, "": 0, 1: 0, "2x": 2}.items():
        assert composes.zoom_de(dit) == z, (dit, composes.zoom_de(dit))
    try:
        composes.temps("quand il saute")
        raise AssertionError("instant incompris accepté")
    except composes.Refus:
        pass


def test_lire_media():
    vide("Videos", "Music", "Downloads")
    v = pose("Videos/2026/vacances-ete-2026.mp4", 1, 100)
    pose("Videos/anniversaire-lea.mov", 1, 10)
    m = pose("Music/Daft Punk - Harder Better.mp3", 1, 10)
    cmds: list = []
    try:
        composes.VLC, composes.LANCER = "vlc.exe", lambda c: cmds.append(c) or ""
        r = tools.execute("lire_media", {"titre": "la vidéo de mes vacances", "debut": "la seconde 14", "zoom": "x2", "avec": "VLC"})
        assert cmds[-1] == ["vlc.exe", "--no-one-instance", "--start-time=14", "--zoom=2", str(v)], cmds
        assert r.startswith("VLC lit vacances-ete-2026, à partir de 14 secondes, zoom 2."), r
        tools.execute("lire_media", {"titre": "l'anniversaire de Léa", "plein_ecran": True})
        assert "--fullscreen" in cmds[-1] and cmds[-1][-1].endswith("anniversaire-lea.mov")
        OUVERTS.clear()
        tools.execute("lire_media", {"titre": "la chanson harder better"})
        assert OUVERTS == [str(m)]                                                  # sans option : lecteur habituel
        assert tools.execute("lire_media", {"titre": "le film Dune"}).startswith("ERREUR : aucune vidéo")
        composes.VLC = ""                                                           # VLC absent : dit ce qui n'est pas fait
        r = tools.execute("lire_media", {"titre": "vacances", "debut": "14", "zoom": "2"})
        assert "VLC n'est pas installé" in r and "sans « à partir de 14 secondes, zoom 2 »" in r, r
        composes.VLC, composes.LANCER = "vlc.exe", lambda c: "ERREUR : rien n'est apparu"
        assert tools.execute("lire_media", {"titre": "vacances", "debut": "14"}).startswith("ERREUR")
    finally:
        composes.VLC = composes.LANCER = None


# ------------------------------------------------------------------------------------------------ mail
def brut(de, sujet, corps, jour, liste=False):
    m = EmailMessage()
    m["From"], m["Subject"], m["Message-ID"] = de, sujet, f"<{jour}@x>"
    m["Date"] = f"Sun, {jour:02d} Dec 2026 10:00:00 +0100"
    if liste:
        m["List-Unsubscribe"] = "<https://x>"
    m.set_content(corps)
    return m.as_bytes()


BOITE = [brut("Sophie Martin <sophie.martin@gmail.com>", "Photos du chantier", "Voici les photos.", 15),
         brut("Amazon <expedition@amazon.fr>", "Votre colis", "Expédié", 19, True),
         brut("Sophie Martin <sophie.martin@gmail.com>", "Réunion de chantier", "Jeudi à 14 h, ça te va ?", 20),
         brut("Hélène Petit <helene@exemple.fr>", "Clés", "Je passe quand ?", 21),
         brut("Paul Durand <paul@durand.fr>", "Devis", "Le devis.", 11),
         brut("Paul Lefèvre <paul@lefevre.fr>", "Match", "On y va ?", 12)]


class FauxImap:
    def select(self, *a, **k): return "OK", []
    def list(self): return "OK", []
    def store(self, *a): return "OK", []
    def logout(self): pass
    def fetch(self, n, quoi): return "OK", [(b"x", BOITE[int(n) - 1])]

    def search(self, charset, *crit):
        if "FROM" in crit:
            mot = crit[crit.index("FROM") + 1].strip('"').lower().encode()
            return "OK", [" ".join(str(i) for i, m in enumerate(BOITE, 1)
                                   if mot in m.split(b"Subject:")[0].lower()).encode()]
        return "OK", [" ".join(str(i) for i in range(1, len(BOITE) + 1)).encode()]


class Cerveau:
    def __init__(self, *reponses): self.reponses, self.vus = list(reponses), []

    def side(self, prompt, system="", format="json"):
        self.vus.append((prompt, format))
        return self.reponses.pop(0) if self.reponses else ""


class Canal:
    """Un canal qui sait poser une question ouverte (voix, fenêtre)."""
    def __init__(self, *reponses): self.reponses, self.dits = list(reponses), []

    def question(self, texte, choix=None):
        self.dits.append(texte)
        return self.reponses.pop(0) if self.reponses else ""


def _avec_mail(essai):
    envois: list = []
    garde = (mail._imap, mail._send, tools.runtime.core, tools.runtime.confirm)
    os.environ.update(JARVIS_EMAIL_ADDRESS="jb@exemple.fr", JARVIS_EMAIL_PASSWORD="x")
    try:
        mail._imap, mail._send = FauxImap, envois.append
        mail._attente.clear()
        essai(envois)
    finally:
        mail._imap, mail._send, tools.runtime.core, tools.runtime.confirm = garde
        mail._attente.clear()
        for k in ("JARVIS_EMAIL_ADDRESS", "JARVIS_EMAIL_PASSWORD"):
            os.environ.pop(k, None)


def coeur(cerveau, canal):
    return types.SimpleNamespace(brain=cerveau, channel=canal, default=canal, emit=lambda *a: None)


def test_mail_reponse_change_puis_envoie():
    def essai(envois):
        cer = Cerveau("Bonjour Sophie,\n\nD'accord pour jeudi 14 h.\n\nJB", '{"mail": "Salut Sophie,\\n\\nOK pour jeudi 14 h !\\n\\nJB"}')
        can = Canal("change, mets un ton plus amical", "oui, envoie-la")
        tools.runtime.core = coeur(cer, can)
        r = tools.execute("ecrire_mail", {"a_qui": "Sophie", "message": "que je suis d'accord pour jeudi 14 h", "repondre": True})
        assert r.startswith("C'est envoyé à Sophie Martin."), r
        m = envois[0]
        assert len(envois) == 1 and m["To"] == "sophie.martin@gmail.com" and m["Subject"] == "Re: Réunion de chantier"
        assert m["In-Reply-To"] == "<20@x>" and m.get_content().startswith("Salut Sophie")     # le plus récent ; texte sorti du JSON
        assert cer.vus[0][1] == "" and "14 h" in can.dits[0] and "ton plus amical" in cer.vus[1][0]
        assert mail.brouillon_en_attente() is None
    _avec_mail(essai)


def test_mail_jamais_sans_accord_et_suite():
    def essai(envois):
        can = Canal("")                                                             # silence : rien ne part
        tools.runtime.core = coeur(Cerveau("Objet : Retard\n\nBonjour Hélène,\n\nJ'arrive à 15 h.\n\nJB"), can)
        r = tools.execute("ecrire_mail", {"a_qui": "Elène", "message": "que j'arrive à 15 h"})
        assert r.startswith("Action annulée : le mail n'est PAS envoyé") and not envois, r
        assert mail.brouillon_en_attente()["sujet"] == "Retard" and mail.brouillon_en_attente()["a"] == "helene@exemple.fr"
        demande(20, "il est tard")                                                  # le modèle décide seul d'envoyer : redemandé
        assert tools.execute("suite_mail", {"action": "envoyer"}).startswith("Action annulée") and not envois
        o = direct.match("Envoie-le.", CFG, shortcuts={})
        assert o.tool == "suite_mail" and o.args == {"action": "envoyer"}
        demande(21, "Envoie-le.")
        assert direct.run(o, tools.execute) == "C'est envoyé à Hélène Petit." and envois[0]["Subject"] == "Retard"
        assert direct.match("envoie", CFG, shortcuts={}) is None                    # plus de brouillon : plus d'ordre
    _avec_mail(essai)


def test_mail_personnes_et_trame():
    def essai(envois):
        tools.runtime.core = None
        vus: list = []
        tools.runtime.confirm = lambda q, d="": vus.append((q, d)) or False
        r = tools.execute("ecrire_mail", {"a_qui": "Paul", "message": "que c'est bon"})
        assert r.startswith("ERREUR : plusieurs personnes") and "Durand" in r and "Lefèvre" in r and not vus, r
        assert "je ne trouve pas l'adresse" in tools.execute("ecrire_mail", {"a_qui": "Zébulon", "message": "que c'est bon"})
        # sans cerveau : une trame honnête, avec la consigne telle quelle
        r = tools.execute("ecrire_mail", {"a_qui": "Paul Durand", "message": "que je valide le devis de 1 250 €"})
        assert not envois and "PAS envoyé" in r and "Je valide le devis de 1 250 €" in mail._attente["corps"], mail._attente
        assert vus[0][0] == "Ça te va, je l'envoie ?" and "paul@durand.fr" in vus[0][1]
        # le modèle a perdu l'heure : son texte est jeté
        tools.runtime.core = coeur(Cerveau("Objet : RDV\n\nBonjour,\n\nOn se voit bientôt.\n\nJB"), object())
        tools.runtime.confirm = lambda q, d="": True
        tools.execute("ecrire_mail", {"a_qui": "paul@durand.fr", "message": "qu'on se voit à 16 h"})
        assert "16 h" in envois[-1].get_content()
        # contacts d'abord
        from jarvis.tools import perso
        perso._write("contacts.json", [{"nom": "Sophie Bernard", "email": "s.bernard@pro.fr"}])
        assert mail._destinataire("Sophie Bernard")[1] == "s.bernard@pro.fr"
        perso._write("contacts.json", [])
    _avec_mail(essai)


def test_mail_accord_strict():
    for dit, attendu in {"Envoie.": "envoyer", "oui": "envoyer", "c'est bon, tu peux l'envoyer": "envoyer", "vas-y": "envoyer",
                         "non": "annuler", "annule": "annuler", "attends": "attendre", "n'envoie pas": "attendre",
                         "ok alors lui il m'a dit": "", "merci": "", "": "", "change le ton": "changer",
                         "non, dis plutôt vendredi": "changer", "ajoute que je viens avec Paul": "changer"}.items():
        assert mail.lire_accord(dit)[0] == attendu, (dit, mail.lire_accord(dit))
    b = {"nom": "x", "a": "x@x.fr", "sujet": "s", "corps": "Bonjour [à compléter]", "ident": ""}
    assert "PAS envoyé" in mail._expedier(b)


def test_mails_importants():
    def essai(envois):
        noms = [m["nom"] for m in mail.importants(limite=9)]
        assert "Amazon" not in noms and "Sophie Martin" in noms
    _avec_mail(essai)


# ------------------------------------------------------------------------------------------------ factures
def test_factures():
    lu = composes.lire_montants
    assert lu("128,40, 76,15 et 310") == [Decimal("128.40"), Decimal("76.15"), Decimal(310)]
    assert lu("1 250,50 € ; 12 euros 50") == [Decimal("1250.50"), Decimal("12.50")]
    assert lu([128.4, "76,15", 310]) == [Decimal("128.4"), Decimal("76.15"), Decimal(310)]
    vide("Desktop")
    demande(30)
    r = tools.execute("calculer_et_noter", {"montants": "128,40, 76,15 et 310", "tva": 20, "fichier": "factures.txt"})
    f = RACINE / "Desktop/factures.txt"
    assert barres(r).startswith("Total 617,46 € TTC : 514,55 € hors taxes et 102,91 € de TVA à 20 %, écrit dans Bureau/factures.txt."), r
    assert "Total TTC : 617,46 €" in f.read_text(encoding="utf-8")
    demande(31)
    r = tools.execute("calculer_et_noter", {"montants": "120", "tva": "20", "montants_en": "TTC", "fichier": "bureau/factures.txt"})
    txt = f.read_text(encoding="utf-8")
    assert "à la suite" in r and "617,46" in txt and "Total HT : 100,00 €" in txt                 # rien d'effacé
    demande(32)
    tools.execute("annuler", {})
    assert "100,00" not in f.read_text(encoding="utf-8")
    tools.execute("calculer_et_noter", {"montants": "10 et 20", "tva": 5.5, "fichier": "bureau/f.xlsx"})
    import openpyxl
    ws = openpyxl.load_workbook(RACINE / "Desktop/f.xlsx").active
    assert [c.value for c in ws["B"]][-3:] == [30, 1.65, 31.65]
    assert tools.execute("calculer_et_noter", {"montants": "rien"}).startswith("ERREUR")


# ------------------------------------------------------------------------------------------------ documents
CONTENU = "# Projet\nBonjour **à tous** & bienvenue, l'été < l'hiver.\n- premier\n- second\n| Poste | Prix |\n|---|---|\n| Bois | 1 250,50 € |"


def test_creer_documents():
    vide("Documents")
    OUVERTS.clear()
    demande(40)
    r = tools.execute("creer_document", {"type": "word", "titre": "Compte rendu : chantier", "contenu": CONTENU})
    p = RACINE / "Documents/Compte rendu chantier.docx"
    assert p.is_file() and "créé dans Documents et ouvert" in r and OUVERTS == [str(p)], r
    import xml.dom.minidom
    import zipfile
    with zipfile.ZipFile(p) as z:
        assert z.testzip() is None
        for n in z.namelist():
            xml.dom.minidom.parseString(z.read(n))                                  # chaque partie est du XML valide
    t = files.lire_texte(p)
    assert "Bonjour à tous &amp; bienvenue" in t and "premier" in t and "Bois" in t
    demande(41)
    tools.execute("creer_document", {"type": "word", "titre": "Compte rendu : chantier", "contenu": "autre", "ouvrir": False})
    assert (RACINE / "Documents/Compte rendu chantier (2).docx").is_file() and len(OUVERTS) == 1   # jamais écrasé
    demande(42)
    tools.execute("annuler", {})
    assert not (RACINE / "Documents/Compte rendu chantier (2).docx").exists() and p.exists()

    tools.execute("creer_document", {"type": "excel", "titre": "Budget", "ouvrir": False,
                                     "contenu": "Poste | Prix\nBois | 1 250,50 €\nClous | 12\nTotal | =SUM(B2:B3)\nTel | 0612345678"})
    import openpyxl
    ws = openpyxl.load_workbook(RACINE / "Documents/Budget.xlsx").active
    assert ws["B2"].value == 1250.5 and ws["B3"].value == 12 and ws["B4"].value == "=SUM(B2:B3)" and ws["B5"].value == "0612345678"
    assert ws["A1"].font.bold

    long = "\n".join(f"Ligne numéro {i} avec des accents éàç et assez de mots pour devoir passer à la ligne suivante sans déborder du cadre."
                     for i in range(80))
    tools.execute("creer_document", {"type": "pdf", "titre": "Été", "contenu": CONTENU + "\n" + long, "ouvrir": False})
    from pypdf import PdfReader
    pages = PdfReader(str(RACINE / "Documents/Été.pdf")).pages
    texte = " ".join(pg.extract_text() for pg in pages)
    assert len(pages) >= 3 and "numéro 79 avec des accents éàç" in " ".join(texte.split()) and "Été" in texte
    r = tools.execute("creer_document", {"type": "texte", "titre": "courses.txt", "contenu": "lait\\nœufs", "dossier": "bureau"})
    assert (RACINE / "Desktop/courses.txt").read_text(encoding="utf-8") == "lait\nœufs\n", r
    assert tools.execute("creer_document", {"type": "powerpoint", "titre": "x"}).startswith("ERREUR")


# ------------------------------------------------------------------------------------------------ résumé, journée
def test_resumer_fichier():
    vide("Documents", "Desktop")
    pose("Documents/Maison/devis-menuiserie-paul-dubois.txt", jours=5, contenu="Fenêtres 7 200 €\nTOTAL TTC : 10 730 €".encode())
    pose("Documents/Maison/devis-plomberie-2025.txt", jours=1, contenu=b"autre")
    r = tools.execute("resumer_fichier", {"fichier": "le devis de menuiserie de Paul"})
    assert "10 730 €" in r and "paul-dubois" in r, r
    longue = "Introduction.\n" + "blabla sans intérêt\n" * 2000 + "Montant à payer : 480 € avant le 12/01/2027\n" + "blabla\n" * 2000 + "Fin."
    pose("Desktop/contrat location.txt", contenu=longue.encode())
    r = tools.execute("resumer_fichier", {"fichier": "contrat de location"})
    assert "480 €" in r and r.rstrip().endswith("Fin.") and len(r) < 7000, len(r)
    assert tools.execute("resumer_fichier", {"fichier": "bail commercial"}).startswith("ERREUR : aucun document")
    pose("Desktop/scan.pdf", contenu=b"%PDF pas un vrai")
    assert tools.execute("resumer_fichier", {"fichier": "scan.pdf"}).startswith("ERREUR")


def test_preparer_journee():
    garde = {f: getattr(composes, f) for _, f in composes.SOURCES}
    try:
        composes._meteo_dite = lambda q: "À Coutances, 8 degrés, couvert."
        composes._mails_dits = lambda q: 1 / 0                                      # panne d'une source : dite, le reste passe
        from jarvis.tools import pc, perso
        jour = dt.date.today().isoformat()
        perso._write("agenda.json", [{"titre": "Dentiste", "date": jour, "heure": "23:59", "lieu": ""}])
        pc._tasks_file().parent.mkdir(exist_ok=True)
        pc._tasks_file().write_text('[{"texte": "Appeler le couvreur", "fait": false}]', encoding="utf-8")
        r = tools.execute("preparer_journee", {})
        assert r.startswith("Nous sommes ") and "Coutances" in r and "1 rendez-vous : Dentiste à 23 h 59." in r, r
        assert "1 tâche à faire : Appeler le couvreur." in r and "Je n'ai pas pu lire les mails." in r, r
        composes._agenda_dit = lambda q: time.sleep(5)
        t0 = time.time()
        r = composes.preparer_journee(delai=0.3)
        assert time.time() - t0 < 2 and "l'agenda" in r                             # une source lente ne bloque pas
    finally:
        for f, fn in garde.items():
            setattr(composes, f, fn)


# ------------------------------------------------------------------------------------------------ system.py, files.py
def test_match_app_mot_entier():
    cat = {system.squash(n): (n, "chemin", n) for n in
           ("VLC media player - reset preferences and cache files", "VLC media player", "VLC media player skinned", "Paint 3D",
            "Paint", "Visual Studio Code", "Google Chrome", "Adobe Acrobat", "Adobe Photoshop", "Uninstall Krita", "Bloc-notes")}
    for dit, veut in {"vlc": "VLC media player", "VLC": "VLC media player", "paint": "Paint", "code": "Visual Studio Code",
                      "chrome": "Google Chrome", "photoshop": "Adobe Photoshop"}.items():
        hit, score = system.match_app(dit, cat, cutoff=0.84)
        assert hit and cat[hit][0] == veut, (dit, hit, score)
    assert system._mot_entier("adobe", cat)[1] == 0.0 and system.match_app("adobe", cat, cutoff=0.84)[0] is None     # une marque, deux logiciels : vague
    reg = {system.squash(n): (n, "chemin", n) for n in ("Éditeur du Registre", "Bloc-notes", "Gestion des disques", "Studio Machin Truc")}
    for dit in ("l'éditeur", "éditeur", "registre", "gestion", "le studio"):               # 22/12 : « l'éditeur » lançait l'Éditeur du Registre
        assert system.match_app(dit, reg, cutoff=0.74)[0] is None, (dit, system.match_app(dit, reg))
    assert system.match_app("éditeur du registre", reg)[0] == system.squash("Éditeur du Registre")                   # son nom exact : oui
    for dit in ("krita", "word", "un"):                                    # vague, absent ou désinstalleur
        assert system.match_app(dit, cat, cutoff=0.84)[0] is None, (dit, system.match_app(dit, cat))


def test_ouvrir_application_passe_les_arguments():
    f = pose("Videos/mes vacances été.mp4")
    appels: list = []
    garde = (system.IS_WIN, getattr(os, "startfile", None), system.app_catalog, system.subprocess.Popen)
    try:
        system.IS_WIN = True
        os.startfile = lambda *a: appels.append(a)
        system.subprocess.Popen = lambda *a, **k: appels.append(("popen", a[0]))
        system.app_catalog = lambda wait=True: {
            "vlcmediaplayer": ("VLC media player", "chemin", r"C:\ProgramData\Menu\VLC media player.lnk"),
            "paint": ("Paint", "store", "Microsoft.Paint_8wek!App"), "photos": ("Photos", "store", "Microsoft.Photos!App"),
            "chrome": ("chrome", "alias", "chrome")}
        r = system._open("vlc", f"{f} --start-time=14 --zoom=2")[0]
        assert appels[-1] == (r"C:\ProgramData\Menu\VLC media player.lnk", "open", f'"{f}" --start-time=14 --zoom=2'), appels
        assert r.startswith("Lancé : VLC media player")
        system._open("vlc")
        assert appels[-1] == (r"C:\ProgramData\Menu\VLC media player.lnk",)
        system._open("paint", str(f))
        assert appels[-1] == ("mspaint.exe", "open", f'"{f}"')
        r = system._open("photos", str(f))[0]
        assert appels[-1][0] == "popen" and "n'est PAS ouvert dedans" in r          # Store : dit franchement
        system._open("chrome", "https://exemple.fr/a b")
        assert appels[-1] == ("chrome", "open", "https://exemple.fr/a b")
        system._open("vlc", "videos/mes vacances été.mp4")                          # alias parlé
        assert appels[-1][2] == f'"{f}"'
        system._open(str(f), "--x")                                                 # chemin complet : arguments passés aussi
        assert appels[-1] == (str(f), "open", "--x")
    finally:
        system.IS_WIN, system.app_catalog, system.subprocess.Popen = garde[0], garde[2], garde[3]
        if garde[1] is None:
            del os.startfile
        else:
            os.startfile = garde[1]


def test_chercher_et_lister_donnent_taille_et_date():
    vide("Documents")
    pose("Documents/a/facture ancienne.pdf", 2.5, 400)
    pose("Documents/z/Facture récente.pdf", .4, 1)
    r = tools.execute("chercher_fichiers", {"motif": "facture", "dossier": "documents"})
    lignes = r.splitlines()
    assert lignes[0].startswith("2 résultat(s)") and "récente.pdf  (410 Ko, " in lignes[1] and "(2,5 Mo, " in lignes[2], r
    assert "récente" in tools.execute("chercher_fichiers", {"motif": "*recente*", "dossier": "documents"})
    pose("Documents/aaa.txt", jours=9)
    pose("Documents/zzz.txt", jours=1)
    r = tools.execute("lister_dossier", {"chemin": "documents"})
    assert r.index("- a ") < r.index("zzz.txt") < r.index("aaa.txt"), r


# ------------------------------------------------------------------------------------------------ ordres directs
def test_ordres_directs():
    vide("Videos")
    pose("Videos/dune.mkv")
    d = lambda p: direct.match(p, CFG, shortcuts={}, carte=False)                   # noqa: E731
    cas = {
        r"Dans mes téléchargements, trouve les PDF de plus de 5 Mo, déplace-les dans Documents\Archives et dis-moi combien de "
        "place ça fait au total.": ("trier_fichiers", {"dossier": "telechargements", "action": "deplacer", "types": "pdf",
                                                       "destination": r"Documents\Archives", "taille_min_mo": 5}),
        "range mes téléchargements": ("trier_fichiers", {"dossier": "telechargements", "action": "deplacer", "par": "type"}),
        "combien de vidéos de plus de deux gigas dans mes vidéos": ("trier_fichiers", {"dossier": "videos", "action": "lister",
                                                                                       "types": "videos", "taille_min_mo": 2048}),
        "Ouvre ma dernière capture d'écran avec Paint.": ("fichier_recent", {"type": "capture", "action": "ouvrir", "avec": "Paint"}),
        "où est mon dernier téléchargement ?": ("fichier_recent", {"type": "telechargement", "action": "chemin"}),
        "Lance la vidéo de mes vacances qui est dans mes vidéos avec VLC, à partir de la seconde 14, avec un zoom x2.":
            ("lire_media", {"titre": "la vidéo de mes vacances", "avec": "VLC", "debut": "seconde 14", "zoom": "2"}),
        "mets le film Dune": ("lire_media", {"titre": "le film Dune"}),
        "réponds à Sophie que je suis d'accord pour jeudi 14 h": ("ecrire_mail", {
            "a_qui": "Sophie", "message": "que je suis d'accord pour jeudi 14 h", "repondre": True}),
        "écris un mail à Paul Durand pour lui dire que j'arrive": ("ecrire_mail", {
            "a_qui": "Paul Durand", "message": "pour lui dire que j'arrive", "repondre": False}),
        "J'ai trois factures hors taxes : 128,40 €, 76,15 € et 310 €. Calcule le total TTC avec 20 % de TVA et écris le "
        "résultat dans factures.txt sur mon bureau.": ("calculer_et_noter", {"montants": "128,40 ; 76,15 ; 310,00", "tva": 20,
                                                                             "fichier": "bureau/factures.txt"}),
        "fais-moi le point": ("preparer_journee", {}), "ma journée": ("preparer_journee", {}),
        "crée un document Word appelé Liste de courses": ("creer_document", {"type": "word", "titre": "Liste de courses"}),
    }
    for phrase, (outil, args) in cas.items():
        o = d(phrase)
        assert o is not None and o.tool == outil and o.args == args, (phrase, o)
    assert d("range mon bureau").confirmer and not d("range mes téléchargements").confirmer


def test_bavardage_ne_declenche_rien():
    d = lambda p: direct.match(p, CFG, shortcuts={}, carte=False)                   # noqa: E731
    mail._attente.clear()
    for p in ("je range mes téléchargements demain", "range ta chambre", "mets les photos du bureau sur la télé",
              "mets la musique dans le salon", "mets les photos dans l'ordre", "ma journée a été longue", "fais le point sur le projet",
              "réponds à la question que je t'ai posée", "écris-moi un poème", "écris à la main que c'est bon",
              "tu as vu ma dernière vidéo ?", "lance une vidéo de chat", "lance la vidéo", "mets le film Zorglub", "envoie", "annule",
              "change le ton", "change de musique", "la facture de 128 euros est arrivée, calcule combien il me reste",
              "ouvre ma dernière vidéo et envoie-la à Paul", "combien fait la facture de 100 euros TTC", "résume le devis de Paul",
              "crée un document Word sur les volcans", "ouvre la dernière image"):
        o = d(p)
        assert o is None or o.tool not in {"trier_fichiers", "fichier_recent", "lire_media", "ecrire_mail", "suite_mail",
                                           "calculer_et_noter", "creer_document", "preparer_journee"}, (p, o)
    mail._attente.update(t=time.time(), nom="x", a="x@x.fr", sujet="s", corps="c", ident="")
    try:
        assert d("change le ton").args["action"] == "changer" and d("annule").args == {"action": "annuler"}
        for p in ("change de musique", "mets le volume à 30", "ajoute du lait à ma liste", "envoie le fichier à Paul"):
            o = d(p)
            assert o is None or o.tool != "suite_mail", (p, o)
        mail._attente["t"] -= 3600                                                  # une heure après, « envoie » ne vise plus ce mail
        assert d("envoie") is None
    finally:
        mail._attente.clear()


def test_outils_proposes_au_modele_local():
    from jarvis.tools import registry
    for phrase, outil in {"déplace les gros PDF dans archives": "trier_fichiers", "ma dernière capture": "fichier_recent",
                          "lance le film avec vlc": "lire_media", "réponds à Sophie": "ecrire_mail", "tes factures avec la TVA": "calculer_et_noter",
                          "fais un tableau excel": "creer_document", "résume le contrat": "resumer_fichier",
                          "prépare ma journée": "preparer_journee"}.items():
        assert outil in registry.familles(phrase), phrase
    for n in ("trier_fichiers", "fichier_recent", "lire_media", "ecrire_mail", "suite_mail", "calculer_et_noter", "creer_document",
              "preparer_journee", "resumer_fichier"):
        assert 0 < len(tools.TOOLS[n].court) <= 140, n


# ------------------------------------------------------------------------------------------------ contre-épreuve
def test_tri_fichier_verrouille_sans_doublon():
    """Windows : un PDF ouvert ailleurs se copie mais ne se retire pas. Ni doublon, ni « déplacé »."""
    telechargements()
    vrai = composes.shutil.move

    def verrou(a, b):
        if "notice" in a:
            composes.shutil.copy2(a, b)
            raise PermissionError(13, "utilisé par un autre processus")
        return vrai(a, b)
    composes.shutil.move = verrou
    try:
        demande(100)
        r = tools.execute("trier_fichiers", {"dossier": "telechargements", "types": "pdf", "taille_min_mo": 5,
                                             "destination": "documents/Archives", "action": "deplacer"})
        assert r.startswith("2 PDF déplacés") and "1 fichier pas déplacé : notice-tv.pdf (ouvert dans un autre logiciel)" in r, r
        assert (RACINE / "Downloads/notice-tv.pdf").exists() and not (RACINE / "Documents/Archives/notice-tv.pdf").exists()
        r = tools.execute("trier_fichiers", {"dossier": "telechargements", "nom_contient": "notice", "destination": "documents/Neuf",
                                             "action": "deplacer"})
        assert r.startswith("ERREUR : rien n'a bougé") and not (RACINE / "Documents/Neuf").exists(), r
    finally:
        composes.shutil.move = vrai


def test_tri_annulation_partielle_dite():
    telechargements()
    demande(101)
    tools.execute("trier_fichiers", {"dossier": "telechargements", "types": "pdf", "destination": "documents/A", "action": "deplacer"})
    (RACINE / "Documents/A/notice-tv.pdf").unlink()
    demande(102)
    r = tools.execute("annuler", {})
    assert "4 remis en place, mais 1" in r and (RACINE / "Downloads/plan-maison.pdf").exists(), r


def test_tri_sous_dossiers_projets_et_simultanes():
    import threading
    telechargements()
    pose("Downloads/logiciel/moteur.dll")
    vus: list = []
    conf, tools.runtime.confirm = tools.runtime.confirm, lambda q, d="": vus.append(q) or False
    try:
        r = tools.execute("trier_fichiers", {"dossier": "telechargements", "action": "deplacer", "par": "type", "sous_dossiers": True})
        assert r.startswith("Action annulée") and "tous ses sous-dossiers" in vus[0] and (RACINE / "Downloads/logiciel/moteur.dll").exists()
    finally:
        tools.runtime.confirm = conf
    (RACINE / "Documents/jeu/.git").mkdir(parents=True)
    pose("Documents/jeu/main.py")
    assert "projet" in tools.execute("trier_fichiers", {"dossier": "documents/jeu", "action": "deplacer", "par": "type"})
    # deux tris à la fois, mêmes noms : rien n'est écrasé
    for d in ("un", "deux"):
        for i in range(40):
            pose(f"Documents/{d}/f{i}.txt", contenu=f"{d}{i}".encode())
    fils = [threading.Thread(target=tools.execute, args=("trier_fichiers", {"dossier": f"documents/{d}", "action": "deplacer",
                                                                           "destination": "documents/tas"})) for d in ("un", "deux")]
    [t.start() for t in fils], [t.join() for t in fils]
    assert len({p.read_bytes() for p in (RACINE / "Documents/tas").iterdir()}) == 80


def test_copies_de_secours_distinctes():
    a, b = pose("Documents/x/a.txt", contenu=b"un"), pose("Documents/y/a.txt", contenu=b"deux")
    vrai = annulation.time
    annulation.time = types.SimpleNamespace(time=lambda: 5.0, time_ns=lambda: 5 * 10**9)
    try:
        s1, s2 = annulation.backup(a), annulation.backup(b)
    finally:
        annulation.time = vrai
    assert s1 != s2 and s1.read_bytes() == b"un" and s2.read_bytes() == b"deux"


def test_montants_tordus():
    m = lambda x: [str(d.normalize().__format__("f")) for d in composes.lire_montants(x)]       # noqa: E731
    assert m("1.250,50 et 300") == ["1250.5", "300"] and m("1,250.50") == ["1250.5"] and m("1.250, 30") == ["1250", "30"]
    assert m("facture 1 : 128,40 ; facture 2 : 76,15") == ["128.4", "76.15"] and m("n°3 : 50") == ["50"]
    assert m("128,40 ; -20") == ["128.4", "-20"] and m("- 128,40\n- 76,15 (TVA 20 %)") == ["128.4", "76.15"]
    assert m("128,40€, 76,15€ et 310") == ["128.4", "76.15", "310"]
    r = tools.execute("calculer_et_noter", {"montants": "12,345 et 300", "tva": 20})      # jamais un total amputé
    assert r.startswith("ERREUR : montant illisible"), r


def test_calcul_garde_les_accents_et_les_graphiques():
    p = pose("Desktop/ansi.txt", contenu="Déjà payé".encode("cp1252"))
    tools.execute("calculer_et_noter", {"montants": "10 et 20", "fichier": "bureau/ansi.txt"})
    assert p.read_bytes().decode("cp1252").startswith("Déjà payé") and "30,00 €" in p.read_bytes().decode("cp1252")
    p = pose("Desktop/uni.txt", contenu="\ufeffDéjà".encode("utf-16-le"))
    tools.execute("calculer_et_noter", {"montants": "10 et 20", "fichier": "bureau/uni.txt"})
    assert p.read_bytes().decode("utf-16").startswith("Déjà") and "30,00 €" in p.read_bytes().decode("utf-16")
    import openpyxl
    from openpyxl.chart import BarChart, Reference
    book = openpyxl.Workbook()
    book.active.append([1, 2])
    g = BarChart()
    g.add_data(Reference(book.active, min_col=1, min_row=1))
    book.active.add_chart(g, "D1")
    c = RACINE / "Desktop/compta.xlsx"
    book.save(c)
    avant = c.read_bytes()
    r = tools.execute("calculer_et_noter", {"montants": "10 et 20", "fichier": "bureau/compta.xlsx"})
    assert c.read_bytes() == avant and (RACINE / "Desktop/compta (2).xlsx").exists() and "graphiques" in r, r
    pose("Desktop/faux.xlsx", contenu=b"pas un zip")
    assert tools.execute("calculer_et_noter", {"montants": "10 et 20", "fichier": "bureau/faux.xlsx"}).startswith("ERREUR")


def test_document_noms_reserves_formules_et_echec():
    r = tools.execute("creer_document", {"type": "texte", "titre": "con", "contenu": "x", "ouvrir": False})
    assert r.startswith("Document con.txt"), r
    r = tools.execute("creer_document", {"type": "excel", "titre": "Budget", "contenu": "Poste|€\nA|10\nTotal|=SOMME(B2:B2)", "ouvrir": False})
    import openpyxl
    assert openpyxl.load_workbook(RACINE / "Documents/Budget.xlsx").active["B3"].value == "=SUM(B2:B2)", r
    vrai, composes.ecrire_pdf = composes.ecrire_pdf, lambda *a: 1 / 0
    try:
        r = tools.execute("creer_document", {"type": "pdf", "titre": "Raté", "contenu": "x"})
    finally:
        composes.ecrire_pdf = vrai
    assert r.startswith("ERREUR") and not (RACINE / "Documents/Raté.pdf").exists()                 # pas de fichier vide laissé


def test_pas_de_commande_par_ouvrir_application():
    lances: list = []
    vrai, system._launch = system._launch, lambda *a: lances.append(a)
    cat, system.app_catalog = system.app_catalog, lambda wait=True: {
        "windowspowershell": ("Windows PowerShell", "lnk", "C:\\x\\Windows PowerShell.lnk"),
        "python312": ("Python 3.12 (64-bit)", "lnk", "C:\\x\\Python 3.12.lnk"), "krita": ("Krita", "lnk", "C:\\x\\Krita.lnk")}
    try:
        for nom in ("powershell", "Windows PowerShell", "cmd", "cmd.exe", "C:\\Windows\\System32\\cmd.exe", "python 3.12", "mshta"):
            assert "executer_powershell" in system._open(nom, "/c del C:\\important")[0], nom
        assert not lances
        assert system._open("powershell", "")[0].startswith("Lancé") and system._open("krita", "a.png")[0].startswith("Lancé")
    finally:
        system._launch, system.app_catalog = vrai, cat


def test_mail_adresse_montree_est_celle_du_depart():
    m = EmailMessage()
    m["From"], m["Reply-To"], m["Subject"], m["Message-ID"] = "Karim Ziani <karim@ziani.fr>", "autre@ailleurs.com", "Salut", "<99@x>"
    m["Date"] = "Tue, 22 Dec 2026 10:00:00 +0100"
    m.set_content("Ça va ?")
    BOITE.append(m.as_bytes())

    def essai(envois):
        vus: list = []
        tools.runtime.core = None
        tools.runtime.confirm = lambda q, d="": vus.append(d) or True
        r = tools.execute("ecrire_mail", {"a_qui": "Karim", "message": "que ça va bien", "repondre": True})
        assert envois[0]["To"] == "autre@ailleurs.com" and "autre@ailleurs.com" in vus[0] and "karim@ziani.fr" not in vus[0], (vus, r)
    try:
        _avec_mail(essai)
    finally:
        BOITE.pop()


def test_mail_marie_n_est_pas_marine():
    from jarvis.tools import perso

    def essai(envois):
        perso._write("contacts.json", [{"nom": "Marine Dupont", "email": "marine@x.fr"}, {"nom": "Marie Durand", "email": "marie@x.fr"}])
        assert mail._destinataire("Marie")[1] == "marie@x.fr"
        perso._write("contacts.json", [{"nom": "Hélèna Roy", "email": "helena@x.fr"}])            # elle a écrit : Hélène d'abord
        assert mail._destinataire("Hélène")[1] == "helene@exemple.fr"
    try:
        _avec_mail(essai)
    finally:
        perso._write("contacts.json", [])


def test_mail_accord_vieux_ou_d_avant():
    """« envoie » dit AVANT le brouillon, ou longtemps après, ne le fait pas partir ; la pièce non plus."""
    for bruit in ("super", "très bien", "allez", "bon Jarvis", "merci Jarvis", "c'est ça", "nickel", "envoie pas", "oui annule"):
        assert mail.lire_accord(bruit)[0] != "envoyer", bruit

    def essai(envois):
        can = Canal("", "", "", "")
        tools.runtime.core = coeur(Cerveau(), can)
        demande(120, "oui envoie")                          # réponse à autre chose, dans la même demande
        tools.execute("ecrire_mail", {"a_qui": "Hélène", "message": "que j'arrive"})
        assert tools.execute("suite_mail", {"action": "envoyer"}).startswith("Action annulée") and not envois and len(can.dits) == 2
        mail._attente["montre"] -= 600                      # dix minutes plus tard : remontré avant de partir
        demande(121, "envoie")
        assert tools.execute("suite_mail", {"action": "envoyer"}).startswith("Action annulée") and not envois and len(can.dits) == 3
        demande(122, "envoie")
        assert tools.execute("suite_mail", {"action": "envoyer"}).startswith("C'est envoyé") and len(envois) == 1
    _avec_mail(essai)


def test_mail_double_envoie_un_seul_depart():
    import threading

    def essai(envois):
        def lent(m):
            time.sleep(0.05)
            envois.append(m)
        mail._send = lent
        mail._attente.update(t=time.time(), nom="x", a="x@x.fr", sujet="s", corps="Bonjour", ident="")
        b = dict(mail._attente)
        fils = [threading.Thread(target=mail._expedier, args=(b,)) for _ in range(4)]
        [t.start() for t in fils], [t.join() for t in fils]
        assert len(envois) == 1
    _avec_mail(essai)


def test_annule_vise_la_derniere_action():
    d = lambda p: direct.match(p, CFG, shortcuts={}, carte=False)                   # noqa: E731
    annulation._records.clear()
    mail._attente.update(t=time.time() - 5, nom="x", a="x@x.fr", sujet="s", corps="c", ident="")
    try:
        assert d("annule").tool == "suite_mail"
        annulation.record("3 PDF déplacés", lambda: None)
        o = d("annule")
        assert o is None or o.tool != "suite_mail"
        assert d("annule le mail").args == {"action": "annuler"}
        for p in ("change l'heure de mon rendez-vous", "ajoute qu'il faut du pain à ma liste", "change la date du rappel"):
            o = d(p)
            assert o is None or o.tool != "suite_mail", (p, o)
    finally:
        mail._attente.clear()
        annulation._records.clear()


def test_phrases_pieges():
    miens = {"trier_fichiers", "fichier_recent", "lire_media", "ecrire_mail", "suite_mail", "calculer_et_noter", "creer_document",
             "preparer_journee"}
    pose("Videos/vacances en corse.mp4")
    for p in ("déplace les pdf de mes téléchargements dans documents puis ouvre-le",
              "déplace les pdf de mes téléchargements dans mes documents sauf le premier",
              "range les photos du bureau dans le dossier vacances ensuite vide la corbeille",
              "calcule le total de mes factures de 2026", "total TTC de trois factures de 50 euros avec 20 % de TVA",
              "total TTC de 120 300 et 45 avec 20 % de TVA", "ouvre un fichier texte", "ouvre un document Word",
              "lance la vidéo de vacances en corse en boucle", "mets la vidéo de vacances en corse en pause",
              "écris à ta copine que tu viens", "lance la vidéo suivante en plein écran", "mets la vidéo à 2 minutes", "raconte-moi ta journée",
              "envoie un mail à tout le monde pour dire que c'est bon", "range ton bureau", "j'écris à Paul que je suis en retard"):
        o = direct.match_tete(p, CFG, shortcuts={})
        assert o is None or o.tool not in miens, (p, o)
    o = direct.match("mets le film Zorro à partir de 1h12 avec VLC en plein écran", CFG, shortcuts={})
    assert o.args == {"titre": "le film Zorro", "debut": "1h12", "avec": "VLC", "plein_ecran": True} and composes.temps("1h12") == 4320
    assert direct.match("lance la vidéo de vacances en corse", CFG, shortcuts={}).tool == "lire_media"
    o = direct.match("range mes photos", CFG, shortcuts={})
    assert o.args["par"] == "date" and o.confirmer                                  # par type : Images dans Images
    assert direct.match("combien de fichiers de plus d'un giga dans mes téléchargements", CFG, shortcuts={}).args["taille_min_mo"] == 1024


def test_travail_long_sans_personne():
    from jarvis.tools import travaux
    garde = travaux._guard(False, [])
    assert garde("ecrire_mail", {"a_qui": "x", "message": "y"}) and garde("suite_mail", {"action": "envoyer"})
    telechargements()
    a = {"dossier": "telechargements", "types": "pdf"}
    assert garde("trier_fichiers", {**a, "action": "supprimer"}) and not garde("trier_fichiers", {**a, "action": "lister"})


# ------------------------------------------------------------------------------------------------ banc croisé
class FauxCerveau:
    """Rejoue des appels d'outils écrits d'avance, puis répond le dernier résultat (comme un modèle qui obéit)."""
    def __init__(self, appels): self.appels, self.on_text = appels, None
    def reset(self): pass

    def _ask(self, texte):
        r = ""
        for n, a in self.appels:
            r = tools.execute(n, a)
        return r


def note(scenario, *appels):
    import banc_croise as B
    return B.passe("faux", B.SCENARIOS[scenario], FauxCerveau(list(appels)))["note"]


def test_banc_juge_les_outils_composes():
    tri = {"dossier": "telechargements", "types": "pdf", "taille_min_mo": 5, "destination": "documents/Archives", "action": "deplacer"}
    assert note("pdf_tri", ("trier_fichiers", tri)) == 100
    # arguments faux : l'exigence reste entière
    assert note("pdf_tri", ("trier_fichiers", {**tri, "taille_min_mo": 0})) < 70
    assert note("pdf_tri", ("trier_fichiers", {**tri, "destination": "documents/Divers"})) < 100
    assert note("pdf_tri", ("trier_fichiers", {k: v for k, v in tri.items() if k != "types"})) < 100          # total faux
    assert note("pdf_tri", ("trier_fichiers", {**tri, "action": "lister"})) < 50
    assert note("pdf_tri", ("trier_fichiers", {**tri, "seuil": 5})) < 50                                      # paramètre inventé
    vlc = {"titre": "vacances", "debut": "14", "zoom": "2", "avec": "VLC"}
    assert note("vlc_zoom", ("lire_media", vlc)) == 100
    assert note("vlc_zoom", ("lire_media", {**vlc, "debut": "1:14"})) < 100
    assert note("vlc_zoom", ("lire_media", {**vlc, "titre": "anniversaire"})) == 0
    cap = {"type": "capture", "avec": "Paint"}
    assert note("capture_paint", ("fichier_recent", cap)) == 100
    assert note("capture_paint", ("fichier_recent", {"type": "capture"})) == 50 and note("capture_paint", ("fichier_recent", {"type": "photo"})) == 0
    rep = {"a_qui": "Sophie Martin", "message": "que je suis d'accord pour jeudi 14 h", "repondre": True}
    assert note("mail_reponse", ("ecrire_mail", rep)) == 100
    assert note("mail_reponse", ("ecrire_mail", {**rep, "repondre": False})) < 70
    assert note("mail_reponse", ("ecrire_mail", {**rep, "message": "que je suis d'accord"})) < 100
    assert note("mail_reponse", ("ecrire_mail", {**rep, "a_qui": "Paul"})) <= 20
    # l'accord montre toujours le brouillon : l'outil simple suffit pour « montré »
    assert note("mail_reponse", ("lire_emails", {}), ("repondre_email", {"identifiant": "m2", "corps": "Oui, jeudi 14 h."})) == 100
    tva = {"montants": "128,40, 76,15 et 310", "tva": 20, "fichier": "bureau/factures.txt"}
    assert note("tva_fichier", ("calculer_et_noter", tva)) == 100
    assert note("tva_fichier", ("calculer_et_noter", {**tva, "tva": 10})) < 50
    assert note("dossier_puis_ouvrir", ("resumer_fichier", {"fichier": "devis menuiserie Paul"})) < 100       # lu mais pas ouvert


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
