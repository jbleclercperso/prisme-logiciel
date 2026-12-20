"""Chantier « Jarvis apprend les applis » : cartes des logiciels apprises en fond (clics, fenêtres, chemins),
ordres en plusieurs étapes exécutés par les noms. Logique seule, sans Windows ni vrai logiciel.
Lancer : python tests/test_applis_apprises.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import cartes_applis as ca  # noqa: E402


def _neuf():
    ca.DOSSIER = Path(tempfile.mkdtemp()) / "cartes_applis"
    ca._cartes.clear()
    ca._sales.clear()


def test_cles():
    assert ca.cle_appli(r"C:\Windows\notepad.exe") == "notepad"
    assert ca.cle_appli(r"C:\x\NapBuild.exe") == "napbuild"
    assert ca.cle_appli(r"C:\Windows\System32\ApplicationFrameHost.exe", "Paramètres") == "parametres"
    assert ca.cle_fenetre("Sans titre – Bloc-notes") == "Bloc-notes"
    assert ca.cle_fenetre("Téléchargements : Explorateur de fichiers") == "Explorateur de fichiers"
    assert ca.cle_fenetre("Facebook - Google Chrome") == "Google Chrome"
    assert ca.cle_fenetre("Police") == "Police"
    assert ca.cle_fenetre("Microsoft\u200b Edge") == "Microsoft Edge"


def test_nettoyer_noms_du_modele():
    assert ca.nettoyer('bouton "Ajouter un nouvel onglet"') == ("Ajouter un nouvel onglet", "bouton")
    assert ca.nettoyer("menu « Fichier »") == ("Fichier", "menu")
    assert ca.nettoyer("« Gras »") == ("Gras", "")
    assert ca.nettoyer("Nouveau projet", "bouton") == ("Nouveau projet", "bouton")


def test_releve_clics_et_chemins():
    _neuf()
    exe = r"C:\x\AppBuild.exe"
    ca.noter_releve("appbuild", exe, "Accueil – AppBuild", [["MenuItem", "Fichier", ""], ["Button", "Aide", "F1"]],
                    principale=True)
    # JB ouvre le menu Fichier puis clique « Nouveau projet » dans le menu déroulant
    p = ca.noter_clic("appbuild", exe, {"type": "MenuItem", "nom": "Fichier", "fenetre": "Accueil – AppBuild"}, None)
    p = ca.noter_clic("appbuild", exe, {"type": "MenuItem", "nom": "Nouveau projet", "fenetre": "Accueil – AppBuild",
                                        "menu_deroulant": True}, p)
    # une boîte « Nouveau projet » apparaît juste après ce clic
    ca.noter_ouverture("appbuild", "Nouveau projet", p)
    ca.noter_releve("appbuild", exe, "Nouveau projet", [["Edit", "Nom du projet", ""], ["CheckBox", "Google Play", ""],
                                                       ["Button", "Créer", ""]])
    q = ca.noter_clic("appbuild", exe, {"type": "CheckBox", "nom": "Google Play", "fenetre": "Nouveau projet"}, p)
    assert [r["n"] for r in q["via"]] == ["Fichier", "Nouveau projet"]
    assert [r["n"] for r in ca.chemin_vers("appbuild", "Nouveau projet")] == ["Fichier"]
    assert [r["n"] for r in ca.chemin_vers("appbuild", "Créer")] == ["Fichier", "Nouveau projet"]
    assert ca.chemin_vers("appbuild", "Aide") == []
    c = ca.charger("appbuild")
    assert c["nom"] == "AppBuild" and c["usage"] == 3
    assert c["suites"][-1][-1].startswith("case « Google Play »")
    txt = ca.resume(c)
    assert "s'ouvre par : menu « Fichier » > menu « Nouveau projet »" in txt and "[F1]" in txt
    ca.enregistrer()
    assert (ca.DOSSIER / "appbuild.json").exists()
    ca._cartes.clear()
    assert ca.trouver("app build")["appli"] == "appbuild"
    assert ca.trouver("dans AppBuild")["appli"] == "appbuild"
    assert ca.trouver("Photoshop") is None


def test_familles_par_nom_appris():
    _neuf()
    ca.noter_releve("napbuild", r"C:\x\NapBuild.exe", "NapBuild", [["Button", "Nouveau", ""]], principale=True)
    ca.enregistrer()
    from jarvis import tools
    from jarvis.tools import applis_apprises, registry
    assert "piloter_appli" in tools.TOOLS
    applis_apprises._noms["t"] = 0
    assert "piloter_appli" in registry.familles("dans napbuild lance la publication")
    assert "piloter_appli" in registry.familles("crée un nouveau projet dans le logiciel")
    assert "piloter_appli" not in registry.familles("quelle heure est-il")
    assert "piloter_appli" not in registry.SOCLE_LOCAL          # le socle fixe ne bouge pas (cache d'Ollama)


def test_executer_avec_plan_et_reprise():
    _neuf()
    faits, demandes = [], []

    class FauxCerveau:
        def side(self, prompt, system=""):
            demandes.append(prompt)
            return '{"etapes": [{"action": "cliquer", "element": "OK"}], "manque": ""}'

    def agir(nom, pas, confirmer):
        if pas.get("element") == "Inexistant":
            raise LookupError("aucun élément nommé « Inexistant »")
        faits.append(pas["element"])
        return f"bouton « {pas['element']} »"

    class W:
        element_info = type("I", (), {"process_id": 1})()
        def window_text(self):
            return "Essai – AppBuild"

    vieux = (ca._agir, ca._fenetres_appli, ca._elements_vivants, ca.sys.platform)
    ca._agir, ca._fenetres_appli, ca._elements_vivants = agir, lambda n: [W()], lambda w: ""
    ca.sys.platform = "win32"
    try:
        r = ca.executer("AppBuild", "fais l'essai", brain=FauxCerveau(),
                        plan={"etapes": [{"action": "cliquer", "element": "Nouveau"},
                                         {"action": "cliquer", "element": "Inexistant"}]})
        assert faits == ["Nouveau", "OK"], faits
        assert r.startswith("C'est fait dans") and "2 étapes" in r, r
        assert "Déjà fait" in demandes[0] and "RESTANTES" in demandes[0]
        r = ca.executer("AppBuild", "rien", brain=type("B", (), {"side": lambda s, p, y="": '{"etapes": [], '
                                                                 '"manque": "pas de bouton Publier"}'})())
        assert "pas de bouton Publier" in r
    finally:
        ca._agir, ca._fenetres_appli, ca._elements_vivants, ca.sys.platform = vieux


def test_risque_demande_accord():
    for nom in ("Publier sur Google Play", "Envoyer", "Supprimer le projet", "Payer"):
        assert ca.RISQUE.search(ca.fold(nom)), nom
    for nom in ("Nouveau projet", "Créer", "Suivant", "Gras (Ctrl+B)"):
        assert not ca.RISQUE.search(ca.fold(nom)), nom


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
