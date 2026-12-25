"""« Cette photo-là, mets-lui un costume de clown » : la vraie photo affichée part au Studio, l'original intact ;
« résume ce PDF » : le fichier est lu jusqu'au bout. Fenêtres simulées, vrais fichiers."""
from __future__ import annotations

import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="jarvis_regarde_"))

from jarvis import regarde as G                                 # noqa: E402
from jarvis.core import Core                                    # noqa: E402
from jarvis.tools import comfystudio, runtime, voir_ecran as V  # noqa: E402

CLOWN = "Tiens, cette photo-là, mets-lui un costume de clown et des lunettes noires"


def pose(nom: str, jours: float = 0) -> Path:
    import os
    p = TMP / nom
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    os.utime(p, (time.time() - jours * 86400,) * 2)
    return p


def monde(titre="", appli="", explorateurs=(), tenus=(), recents=(), adresse="", image=None, dossiers=None):
    G._fenetre = lambda: (7, titre, appli)
    G._explorateurs = lambda: list(explorateurs)
    G._tenus = lambda h: [str(x) for x in tenus]
    G._recents = lambda n: [str(x) for x in recents]
    G._adresse = lambda h: adresse
    G._image_affichee = lambda h: image
    G._dossiers = lambda: [TMP / "Images"] if dossiers is None else dossiers


def test_ce_qui_est_une_retouche_de_photo():
    for p in (CLOWN, "mets-lui un chapeau", "Transforme cette photo en dessin animé", "rends cette image plus lumineuse",
              "enlève le poteau derrière sur la photo que je regarde", "Colorie cette photo", "mets cette photo en noir et blanc"):
        assert G.retouche(p), p
    for p in ("c'est quoi cette photo ?", "mets cette photo en fond d'écran", "enlève cette photo", "range cette photo dans le dossier vacances",
              "mets cette photo en plein écran", "envoie cette photo par mail à Paul", "qui est sur cette photo", "décris cette image", "mets la musique"):
        assert not (G.retouche(p) and (G.designe(p) or G._pronom(p))), p
    assert G.designe(CLOWN) and G.designe("la photo que je suis en train de regarder") and not G.designe("mets la photo de Paul en grand")


def test_nom_du_titre():
    for t, n in {"IMG_2031.jpg - Photos": "IMG_2031.jpg", "IMG_2031.jpg \u200e- Photos": "IMG_2031.jpg", "IMG_2031 - Photos": "IMG_2031",
                 "Contrat de bail.pdf et 3 pages de plus - Profil 1 - Microsoft\u200b Edge": "Contrat de bail.pdf",
                 "vacances - été 2024.png – IrfanView (Zoom: 512 x 512)": "vacances - été 2024.png", "*plage.png - Paint": "plage.png",
                 r"C:\Photos\chat.jpg - XnView": "chat.jpg", "Photos": "Photos"}.items():
        assert G.nom_du_titre(t) == n, (t, G.nom_du_titre(t))


def test_photo_ouverte_dans_photos():
    vieux, neuf = pose("Images/a/IMG_1.jpg", 30), pose("Images/b/IMG_1.jpg", 1)
    pose("Images/IMG_10.jpg")
    monde("IMG_1 - Photos", "photos")
    assert G.photo(CLOWN) == ([str(neuf)], "")
    monde("IMG_1.jpg - Photos", "photos", recents=[vieux])                  # celle qu'il vient d'ouvrir gagne
    assert G.photo(CLOWN) == ([str(vieux)], "")
    monde("IMG_1.jpg - Photos", "photos", explorateurs=[(3, str(vieux.parent), [])])
    assert G.photo("mets-lui un chapeau de paille") == ([str(vieux)], "")


def test_explorateur():
    a, b = pose("Images/a/IMG_1.jpg"), pose("Images/chien.png")
    monde("Images", "explorer", explorateurs=[(9, "x", [str(a)]), (7, "y", [str(b)])])
    assert G.photo(CLOWN) == ([str(b)], "")
    monde("Images", "explorer", explorateurs=[(7, "y", [str(a), str(b)])])  # deux choisies : pas au hasard
    assert G.photo(CLOWN)[0] == [] and "clique dessus" in G.photo(CLOWN)[1]


def test_navigateur():
    a, vue = pose("Images/a/été 1.jpg"), pose("capture.png")
    monde("été 1.jpg - Google Chrome", "chrome", adresse=a.as_uri(), image=vue)
    assert G.photo(CLOWN) == ([str(a)], "")
    monde("été 1.jpg - Google Chrome", "chrome", adresse="exemple.fr/x", image=vue)     # page web : l'image telle qu'affichée
    assert G.photo(CLOWN) == ([str(vue)], "")


def test_rien_de_photo_devant():
    monde("Facture.docx - Word", "winword")
    assert G.photo("mets-lui un chapeau") == ([], "")                       # « lui » sans photo devant : au cerveau
    assert G.photo("mets la musique") == ([], "")
    assert G.photo(CLOWN)[0] == [] and G.photo(CLOWN)[1]


def test_directement_au_studio():
    photo = pose("Images/chien.png")
    avant, envois, dits, garde = photo.read_bytes(), [], [], (comfystudio.retoucher, comfystudio.preparer)
    comfystudio.retoucher = lambda t, f, sortie="", lora="", **k: envois.append((t, f, sortie)) or f"Créé en 9 s : {TMP / 'r.png'}. Ouvert à l'écran."
    comfystudio.preparer = lambda *a, **k: (_ for _ in ()).throw(AssertionError("panneau à valider : il a dit directement"))
    me = types.SimpleNamespace(STUDIO_ORDRE=Core.STUDIO_ORDRE, config={}, notify=dits.append)
    runtime.suivi = []
    try:
        r = Core._route_studio(me, CLOWN, [str(photo)], tout_de_suite=True)
        assert "parti au Studio" in r and "chien.png" in r
        fin = time.time() + 3
        while not dits and time.time() < fin:
            time.sleep(0.02)
        assert envois == [(CLOWN, [str(photo)], "image")] and dits and photo.read_bytes() == avant, (envois, dits)
        n = len(envois)
        r = Core._route_studio(me, "Déshabille cette photo, mets-la nue", [str(photo)], tout_de_suite=True)
        assert "je ne fais pas de retouche intime" in r.lower() and len(envois) == n       # le garde-fou passe avant tout
    finally:
        comfystudio.retoucher, comfystudio.preparer = garde


def test_branche_dans_le_coeur():
    import inspect
    src = inspect.getsource(Core._ask)
    assert src.index("self._direct(text)") < src.index("regarde.photo(text)") < src.index("tout_de_suite=vue") < src.index("attente.concerne(self)")


def test_document_lu_en_entier():
    from docx_mini import ecrire
    p = TMP / "Images" / "Bail Coutances.docx"
    ecrire(p, ["Contrat de location entre les parties soussignées, pour un logement situé à Coutances."]
           + [f"Article {i} : le locataire entretient la pièce numéro {i} et prévient le propriétaire en cas de dégât." for i in range(200)]
           + ["Le dépôt de garantie est fixé à 640 euros, rendu sous deux mois."])
    monde("Bail Coutances.docx - Word", "winword")
    f = V._en_entier({"titre": "Bail Coutances.docx - Word", "appli": "winword", "hwnd": 7, "selection": "", "visible": "Article 3", "texte": "Article 3"})
    texte, assez = V.rendre(f, "combien coûte le dépôt de garantie dans ce document ?")
    assert assez and "640 euros" in texte and "lu en entier" in texte and len(texte) < 9500, texte[:300]
    texte, _ = V.rendre(f, "résume ce document")
    assert "Contrat de location" in texte and "640 euros" in texte and "Article 150" in texte or "Article 14" in texte
    monde("Le Monde - Google Chrome", "chrome")
    g = {"titre": "Le Monde - Google Chrome", "appli": "chrome", "hwnd": 7, "selection": "", "texte": "page"}
    assert V._en_entier(g) == g


if __name__ == "__main__":
    # un .docx minimal, sans dépendance
    import zipfile
    m = types.ModuleType("docx_mini")

    def ecrire(p, paras):
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("word/document.xml", "<w:document>" + "".join(f"<w:p><w:t>{x}</w:t></w:p>" for x in paras) + "</w:document>")
    m.ecrire = ecrire
    sys.modules["docx_mini"] = m
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("ok ", name)
            except Exception as e:
                import traceback
                fails += 1; print("ECHEC", name, type(e).__name__, str(e)[:300]); traceback.print_exc(limit=-2)
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
    print("TOUS LES TESTS PASSENT" if not fails else f"{fails} échec(s)")
    sys.exit(bool(fails))
