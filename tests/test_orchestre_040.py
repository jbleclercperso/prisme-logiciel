"""0.40 : tâches longues orchestrées (jarvis/orchestre.py), avec un faux cerveau et un faux web.

Plan, étapes, moteurs et replis, contrôle et correction, reprise après interruption, PDF produit, suivi
(pause, reprise, annulation, ordres directs), outils."""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
os.environ["JARVIS_ORCHESTRE_SANS_FIL"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import config as C, direct, orchestre as O  # noqa: E402
from jarvis.tools import registry  # noqa: E402
import jarvis.tools  # noqa: E402,F401  (enregistre les outils)

PHRASES = ("Le semis direct sous couvert protège le sol et garde son humidité. Les associations de cultures "
           "comme le maïs, le haricot et la courge se complètent. La rotation limite les maladies et les "
           "ravageurs. Un mélange de graines adapté au climat améliore la levée et la structure du sol. ")
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 6000


class FauxCore:
    def __init__(self):
        self.notes, self.aside, self.channel, self.brain = [], [], None, None

    def notify(self, message):
        self.notes.append(message)


def texte_section(n_mots=190, langue="fr"):
    base = PHRASES if langue == "fr" else "The soil is covered and the seeds of many crops are sown with care. "
    words = (base * 20).split()[:n_mots]
    return "### Principe\n" + " ".join(words[:n_mots // 2]) + " [1].\n\n- **Point clé** : " + \
        " ".join(words[n_mots // 2:]) + " [2]."


def faux_moteurs(appels, plan_sections=3, redac=None, claude_ko=False):
    def claude(prompt, system, json_mode):
        appels.append(("claude", prompt[:40]))
        if claude_ko:
            raise RuntimeError("forfait épuisé")
        return reponse(prompt)

    def gros(prompt, system, json_mode):
        appels.append(("gros", prompt[:40]))
        return reponse(prompt)

    def petit(prompt, system, json_mode):
        appels.append(("petit", prompt[:40]))
        return reponse(prompt)

    def reponse(prompt):
        if "Prépare le plan" in prompt:
            return json.dumps({"titre": "Ensemencement en multiculture", "sous_titre": "Semer plusieurs cultures ensemble",
                               "image_couverture": "polyculture field", "sections": [
                                   {"titre": f"Partie {k + 1}", "objectif": "expliquer", "requetes": [f"requete {k}"],
                                    "image": f"seed {k}"} for k in range(plan_sections)]})
        if "Relève les faits" in prompt:
            return '{"pertinent": true, "points": ["Le couvert protège le sol.", "La rotation limite les maladies."]}'
        if "Rédige la section" in prompt:
            return redac(prompt) if redac else texte_section()
        if "introduction" in prompt:
            return json.dumps({"introduction": "Ce dossier présente " + "les techniques de semis associés " * 8,
                               "a_retenir": ["Couvrir le sol", "Associer les cultures", "Tourner"],
                               "quiz": [{"question": "Pourquoi couvrir le sol ?", "choix": ["Humidité", "Couleur"],
                                         "bonne": 0, "explication": "Il garde l'eau."}]})
        return "{}"
    return {"claude": claude, "gros": gros, "petit": petit}


def faux_web(compteur=None):
    def chercher(q, n):
        return [{"titre": f"Page {q} {k}", "url": f"https://exemple{k}.fr/{re.sub(r'\W+', '-', q)}", "extrait": "x"}
                for k in range(4)]

    def lire(url):
        if compteur is not None:
            compteur.append(url)
        return PHRASES * 4

    def images(q, n):
        return [{"url": f"https://upload.example/{re.sub(r'\W+', '_', q)}.jpg", "page": f"https://commons.example/{q}",
                 "auteur": "Jean Dupont", "licence": "CC BY-SA 4.0", "legende": f"Photo {q}"}]

    def telecharger(url, dest):
        dest.write_bytes(JPEG)
        return True
    return {"chercher": chercher, "lire": lire, "images": images, "telecharger": telecharger}


def faux_pdf(html, pdf):
    assert html.exists()
    pdf.write_bytes(b"%PDF-1.4\n" + b"1 0 obj << /Type /Page >> endobj\n" * 3 + b"x" * 6000)
    return ""


class Bac:
    """Dossier et état temporaires, moteurs et web factices ; tout est remis en place à la sortie."""
    def __init__(self, moteurs=None, pdf=faux_pdf, web=None):
        self.moteurs, self.pdf, self.web = moteurs, pdf, web

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old = (O.FILE, O.RACINE, O.MOTEURS, O.WEB, O.PDF)
        O.FILE, O.RACINE = root / "orchestre.json", root / "Documents" / "Jarvis"
        O.MOTEURS = self.moteurs if self.moteurs is not None else faux_moteurs([])
        O.WEB, O.PDF = self.web or faux_web(), self.pdf
        return root

    def __exit__(self, *exc):
        O.FILE, O.RACINE, O.MOTEURS, O.WEB, O.PDF = self.old
        self.tmp.cleanup()


def test_plan_et_etapes():
    appels = []
    with Bac(faux_moteurs(appels)):
        t = O.lancer("ensemencement en multiculture", "fais-moi un PDF complet", pages=2, sections=3, claude=True)
        assert [e["genre"] for e in t["etapes"]] == ["plan"]
        assert O.faire_une_etape().startswith("Préparer le plan")
        t = O.load()["taches"][0]
        genres = [e["genre"] for e in t["etapes"]]
        assert genres == ["plan"] + ["recherche"] * 3 + ["images"] + ["redaction"] * 3 + \
            ["synthese", "mise_en_page", "pdf", "livraison"], genres
        assert t["etapes"][0]["etat"] == "faite" and t["etapes"][0]["moteur"] == "claude"
        assert t["plan"]["titre"] == "Ensemencement en multiculture" and len(t["plan"]["sections"]) == 3
        assert appels[0][0] == "claude"                      # le plan : moteur fort d'abord
        assert O.avancement(t)[:2] == (1, 12)


def test_bout_en_bout_reprise_et_pdf():
    appels, lus = [], []
    core = FauxCore()
    with Bac(faux_moteurs(appels), web=faux_web(lus)) as root:
        O.lancer("ensemencement en multiculture", "PDF avec photos et page interactive", pages=2, sections=3,
                 claude=True, core=core)
        for _ in range(4):                                   # plan + 3 recherches
            assert O.faire_une_etape(core)
        # coupure en pleine étape (Jarvis arrêté pendant la recherche d'images) : l'étape reste « en_cours » sur disque
        data = O.load()
        step = next(e for e in data["taches"][0]["etapes"] if e["etat"] == "a_faire")
        step["etat"] = "en_cours"
        O.save(data)
        annonces = O.reprise()
        assert annonces and "Je reprends ta tâche" in annonces[0] and "étape 5 sur 12" in annonces[0], annonces
        assert all(e["etat"] != "en_cours" for e in O.load()["taches"][0]["etapes"])
        n_lus = len(lus)
        O.executer(core)
        assert len(lus) == n_lus                             # les recherches faites ne sont pas refaites
        t = O.load()["taches"][0]
        assert t["etat"] == "termine", O.resume(t, detail=True)
        assert all(e["etat"] == "faite" for e in t["etapes"]), [(e["titre"], e["etat"], e["note"]) for e in t["etapes"]]
        folder = Path(t["dossier"])
        assert folder.parent == root / "Documents" / "Jarvis"
        pdf, page = Path(t["resultat"]["pdf"]), Path(t["resultat"]["html"])
        assert pdf.exists() and page.exists() and pdf.suffix == ".pdf"
        doc = (folder / "document.html").read_text(encoding="utf-8")
        assert "Sommaire" in doc and 'id="source-1"' in doc and "images/image_couverture.jpg" in doc
        assert "CC BY-SA 4.0" in doc and 'class="cite"' in doc
        inter = page.read_text(encoding="utf-8")
        assert 'class="chap quiz"' in inter and "Chercher dans le dossier" in inter and "<script>" in inter
        assert len(t["images"]) == 4 and all((folder / im["fichier"]).exists() for im in t["images"])
        # les tris sont faits par le petit modèle, la rédaction par Claude
        assert {m for m, p in appels if p.startswith("Sujet du dossier")} == {"petit"}
        assert {m for m, p in appels if p.startswith("Dossier :")} == {"claude"}
        assert core.notes and "est prêt" in core.notes[-1] and len(core.notes[-1]) < 160
        assert core.aside and "terminée" in core.aside[-1]


def test_pdf_reel_par_edge():
    from jarvis.hud import find_browser
    if not find_browser():
        print("   (Edge absent : essai sauté)")
        return
    with Bac(faux_moteurs([]), pdf=None):
        O.lancer("ensemencement en multiculture", pages=6, sections=3, claude=True)
        O.executer()
        t = O.load()["taches"][0]
        assert t["etat"] == "termine", O.resume(t, detail=True)
        pdf = Path(t["resultat"]["pdf"])
        assert pdf.read_bytes()[:5] == b"%PDF-" and O.pages_pdf(pdf) >= 3, O.pages_pdf(pdf)   # couverture, sommaire, texte


def test_controle_et_correction():
    prompts = []

    def redac(prompt):
        prompts.append(prompt)
        return "Too short." if len(prompts) == 1 else texte_section()
    with Bac(faux_moteurs([], plan_sections=2, redac=redac)):
        O.lancer("sujet d'essai", sections=2, pages=2, claude=True)
        O.executer()
        t = O.load()["taches"][0]
        assert t["etat"] == "termine"
        first = next(e for e in t["etapes"] if e["genre"] == "redaction")
        assert first["essais"] == 1 and first["etat"] == "faite"
        assert "trop courte" in prompts[1] and "pas en français" not in prompts[0]
        assert O.controler_section("Je ne peux pas faire cela.", 100, {1})
        assert O.controler_section(texte_section(120, "en"), 100, {1}) == ["pas en français"] or \
            "pas en français" in O.controler_section(texte_section(120, "en"), 100, {1})
        assert O.controler_section(texte_section(), 150, {1, 2}) == []


def test_meilleure_version_gardee():
    with Bac(faux_moteurs([], plan_sections=2, redac=lambda p: texte_section(40))):
        O.lancer("sujet court", sections=2, pages=2, claude=True)
        O.executer()
        t = O.load()["taches"][0]
        assert t["etat"] == "termine"
        red = [e for e in t["etapes"] if e["genre"] == "redaction"]
        assert all(e["etat"] == "faite" and "gardée malgré" in e["note"] for e in red), red


def test_moteurs_et_replis():
    appels = []
    with Bac(faux_moteurs(appels, claude_ko=True)):
        t = O.lancer("sujet", sections=2, claude=True)
        O.faire_une_etape()
        t = O.load()["taches"][0]
        assert t["etapes"][0]["moteur"] == "gros" and [a[0] for a in appels] == ["claude", "gros"]
    appels.clear()
    with Bac(faux_moteurs(appels)):
        O.lancer("sujet", sections=2, claude=False)       # Claude non permis : jamais appelé
        O.executer()
        assert appels and "claude" not in {a[0] for a in appels}
    with Bac({}):                                         # aucun moteur : le plan de secours, puis bloqué à la rédaction
        O.lancer("ensemencement", sections=2, claude=False)
        O.executer()
        t = O.load()["taches"][0]
        assert t["etapes"][0]["note"].startswith("plan de secours")
        assert t["etat"] == "bloque" and "Rédiger" in t["motif"], O.resume(t, detail=True)
    cfg = {"cerveau": {"fournisseur": "ollama"}}
    assert not O.claude_permis(cfg) and O.claude_permis({"cerveau": {"fournisseur": "forfait"}})

    class B:
        def renfort(self):
            return True

    class K:
        brain = B()
    assert O.claude_permis({"cerveau": {"fournisseur": "mixte"}}, K()) and not O.claude_permis({"cerveau": {"fournisseur": "mixte"}})


def test_pause_reprendre_annuler():
    with Bac():
        O.lancer("sujet en pause", sections=2, claude=True)
        assert "mise en pause" in O.changer("pause")
        assert O.faire_une_etape() == ""
        assert O.changer("pause").startswith("ERREUR")
        assert "Je reprends" in O.changer("reprendre")
        assert O.faire_une_etape()
        assert "annulée" in O.changer("annuler", "pause")
        assert O.load()["taches"][0]["etat"] == "annule" and O.faire_une_etape() == ""


def test_ordres_directs_et_outils():
    cfg = C.load_config()
    with Bac():
        assert direct.match("où en est ma tâche ?", cfg) is None          # aucune tâche : au cerveau
        o = direct.match("fais-moi un PDF complet sur les techniques d'ensemencement en multiculture, avec des photos", cfg)
        assert o and o.tool == "lancer_tache_longue" and o.args["sujet"] == "les techniques d'ensemencement en multiculture"
        registry.runtime.phrase = o.args["demande"]
        out = registry.execute(o.tool, o.args)
        assert "lancée" in out, out
        for phrase, action in [("Jarvis, où en est ma tâche ?", "etat"), ("ça avance mon dossier ?", "etat"),
                               ("mets ma tâche en pause", "pause"), ("reprends ma tâche", "reprendre"),
                               ("annule la tâche longue", "annuler")]:
            o = direct.match(phrase, cfg)
            assert o and o.tool == "tache_longue" and o.args["action"] == action, (phrase, o)
        etat = registry.execute("tache_longue", {"action": "etat"})
        assert "0 %" in etat and "en cours" in etat, etat
        O.faire_une_etape()
        detail = registry.execute("tache_longue", {"action": "detail"})
        assert "Plan :" in detail and "Partie 1" in detail and "Dossier :" in detail, detail
        picked = registry.pick("fais-moi un rapport complet sur les abeilles", 24000)
    assert picked is None or "lancer_tache_longue" in picked


def test_md_html_et_json():
    h = O.md_html("### Titre\nUn **fait** <b>[1] et [9].\n- point [1, 2]\n- autre\n\nFin *ici*.", {1, 2})
    assert "<h3>Titre</h3>" in h and "<strong>fait</strong>" in h and "&lt;b&gt;" in h
    assert 'href="#source-1"' in h and "source-9" not in h and h.count("<li>") == 2 and "<em>ici</em>" in h
    assert O._json('voici ```json\n{"a": "x}y", "b": [1]}\n``` fin') == {"a": "x}y", "b": [1]}
    bing = ("https://www.bing.com/ck/a?!&&p=8b76&ptn=3&ver=2&hsh=4&u=a1aHR0cHM6Ly9mci53aWtpcGVkaWEub3JnL3dpa2kv"
            "Q29tcG9zdGFnZV8oYmlvbG9naWUp&ntb=1")
    assert O.vraie_url(bing) == "https://fr.wikipedia.org/wiki/Compostage_(biologie)"
    assert O.vraie_url("https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexemple.fr%2Fa") == "https://exemple.fr/a"
    assert O.vraie_url("https://exemple.fr/b") == "https://exemple.fr/b"


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"OK    {name}")
            except Exception as e:
                import traceback
                fails += 1
                print(f"ÉCHEC {name} : {type(e).__name__}: {e}")
                traceback.print_exc(limit=3)
    print(f"{fails} échec(s)")
    sys.exit(1 if fails else 0)
