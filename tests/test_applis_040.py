"""0.40 : mini-applications sur mesure (jarvis/applis.py), avec un faux cerveau et un Bureau factice.

Génération (et second essai après refus), validation (réseau, disque, HTML incomplet), aperçu dans l'encadré
(genre « appli » + actions), installation (.ico, .lnk Bureau et menu Démarrer, AppUserModelID), recherche tolérante
aux fautes, modification, suppression (raccourcis retirés, dossier à la corbeille), outil et ordres directs."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import applis as A, artefacts, direct  # noqa: E402
from jarvis.tools import registry  # noqa: E402
import jarvis.tools  # noqa: E402,F401  (enregistre les outils)

BON = """<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<title>Convertisseur cuisine</title>
<meta name="jarvis-emoji" content="🍳">
<meta name="description" content="Convertit grammes, tasses et cuillères.">
<style>body{background:#0d0f16;color:#eef0f7;font-family:"Segoe UI",system-ui}</style></head>
<body><h1>Convertisseur</h1><input id="g" value="100"><button id="ok">Convertir</button><p id="r"></p>
<script>
const cle = "conv-cuisine";
const etat = JSON.parse(localStorage.getItem(cle) || "{}");
document.getElementById("ok").onclick = () => { const g = +document.getElementById("g").value;
  document.getElementById("r").textContent = (g / 125).toFixed(2) + " tasse(s)"; etat.dernier = g;
  localStorage.setItem(cle, JSON.stringify(etat)); };
</script></body></html>"""


class Bac:
    """Racine des applis, Bureau et menu Démarrer factices, faux cerveau ; tout est rendu à la fin."""
    def __init__(self, reponses):
        self.dir = Path(tempfile.mkdtemp(prefix="jarvis-applis-"))
        self.reponses, self.appels = list(reponses), []
        self.notes = []

    def __enter__(self):
        A.RACINE, A.BUREAU, A.MENU = self.dir / "applis", self.dir / "Bureau", self.dir / "Menu" / "Jarvis"
        self._notify = registry.runtime.notify
        registry.runtime.notify = self.notes.append

        def cerveau(consigne, systeme):
            self.appels.append(consigne)
            r = self.reponses.pop(0) if self.reponses else BON
            return ("```html\n" + r + "\n```" if not r.startswith("ERREUR") else r), "claude"
        A.cerveau = cerveau
        return self

    def __exit__(self, *exc):
        A.RACINE = A.BUREAU = A.MENU = None
        A.cerveau = None
        registry.runtime.notify = self._notify
        shutil.rmtree(self.dir, ignore_errors=True)


def test_validation():
    assert A.valider(BON) == []
    cas = {
        "fetch('https://x.fr')": "fetch",
        "new XMLHttpRequest()": "XMLHttpRequest",
        "new WebSocket('ws://a')": "WebSocket",
        "eval('1+1')": "eval",
        "window.open('https://a.fr')": "navigation",
        "window.pywebview.api.x()": "système",
    }
    for code, mot in cas.items():
        err = A.valider(BON.replace("const cle", code + ";\nconst cle"))
        assert err and any(mot.lower() in e.lower() for e in err), (code, err)
    assert any("externe" in e for e in A.valider(BON.replace("<style>", '<script src="https://cdn.x/a.js"></script><style>')))
    assert any("externe" in e for e in A.valider(BON.replace("<h1>", '<img src="http://x.fr/a.png"><h1>')))
    assert any("<link>" in e for e in A.valider(BON.replace("<style>", '<link rel="stylesheet" href="a.css"><style>')))
    assert any("CSS" in e for e in A.valider(BON.replace("color:#eef0f7", "background:url(https://x/y.png)")))
    assert any("iframe" in e for e in A.valider(BON.replace("<h1>", "<iframe></iframe><h1>")))
    assert any("file:" in e for e in A.valider(BON.replace("const cle", "const f='file:///C:/a.txt';const cle")))
    assert any("DOCTYPE" in e for e in A.valider(BON.replace("<!DOCTYPE html>", "")))
    assert any("incomplet" in e for e in A.valider(BON[:-20]))
    assert A.valider("") == ["aucun document HTML dans la réponse"]
    assert A.extraire("Voici :\n```html\n" + BON + "\n```\nBonne cuisine !") == BON
    assert A.extraire(BON) == BON
    i = A.infos(BON)
    assert i == {"titre": "Convertisseur cuisine", "emoji": "🍳", "description": "Convertit grammes, tasses et cuillères."}


def test_preparer_csp_et_stockage():
    p = A.preparer(BON, {"conv-cuisine": '{"dernier":3}'})
    assert p.index("Content-Security-Policy") < p.index("<title>")
    assert "connect-src 'none'" in p and '"conv-cuisine"' in p and "defineProperty(window, 'localStorage'" in p
    assert "</script" not in A.preparer(BON, {"x": "</script><b>"}).split("/*jarvis*/")[1].split("</script>")[0]


def test_generation_et_second_essai():
    mauvais = BON.replace("const cle", "fetch('https://pub.fr');const cle")
    with Bac([mauvais, BON]) as bac:
        r = A.generer("un convertisseur d'unités de cuisine")
        assert r["ok"] and r["titre"] == "Convertisseur cuisine" and r["emoji"] == "🍳", r
        assert len(bac.appels) == 2 and "refusée" in bac.appels[1] and "fetch" in bac.appels[1]
    with Bac([mauvais, mauvais]) as bac:
        r = A.generer("un convertisseur")
        assert not r["ok"] and r["erreurs"]
    with Bac(["ERREUR : Claude injoignable"]) as bac:
        r = A.generer("un convertisseur")
        assert not r["ok"] and "injoignable" in r["erreurs"][0]


def test_creation_apercu_installation_suppression():
    vus = []
    montrer = artefacts.montrer
    artefacts.montrer = lambda genre, titre, donnees, sous_titre="", ident="": vus.append((genre, titre, donnees, ident)) or "ok"
    try:
        with Bac([BON]) as bac:
            out = A.creer("crée-moi un convertisseur d'unités de cuisine", attendre=True)
            assert "prêt" in out, out
            assert vus[0][2]["etat"] == "travail" and vus[-1][0] == "appli" and vus[-1][3] == "appli-convertisseur-cuisine"
            d = vus[-1][2]
            assert d["etat"] == "brouillon" and "Content-Security-Policy" in d["html"] and d["nom"] == "convertisseur-cuisine"
            assert any("prêt" in n for n in bac.notes)
            assert (A.RACINE / "_brouillons" / "convertisseur-cuisine" / "index.html").exists()

            # actions de l'encadré (boutons) : branchées dans artefacts.actions
            for nom in ("appli_installer", "appli_modifier", "appli_jeter", "appli_ouvrir"):
                assert nom in artefacts.actions
            r = artefacts.action("appli_installer", {"nom": "convertisseur-cuisine"})
            assert r["ok"] and r["resultat"]["ok"], r
            d = A.dossier("convertisseur-cuisine")
            assert (d / "index.html").read_text(encoding="utf-8") == BON
            ico = d / "icone.ico"
            assert ico.exists() and ico.read_bytes()[:4] == b"\x00\x00\x01\x00"      # en-tête ICO
            from PIL import Image
            assert max(Image.open(ico).info.get("sizes", {(256, 256)})) == (256, 256)
            lnk = A.BUREAU / "Convertisseur cuisine.lnk"
            assert lnk.exists() and (A.MENU / "Convertisseur cuisine.lnk").exists()
            meta = json.loads((d / "appli.json").read_text(encoding="utf-8"))
            assert meta["aumid"].startswith("Jarvis.Appli.") and len(meta["raccourcis"]) == 2
            assert not (A.RACINE / "_brouillons" / "convertisseur-cuisine").exists()
            try:                                    # le raccourci lance bien le lanceur, avec l'AppUserModelID
                import pythoncom
                from win32com.propsys import propsys, pscon
                from win32com.shell import shell
                link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                                  shell.IID_IShellLink)
                link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(lnk))
                assert link.GetPath(0)[0].lower().endswith("pythonw.exe")
                assert "-m jarvis.applis_lanceur convertisseur-cuisine" in link.GetArguments()
                assert "--racine" in link.GetArguments()
                store = link.QueryInterface(propsys.IID_IPropertyStore)
                assert store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() == meta["aumid"]
            except ImportError:
                pass
            assert vus[-1][2]["etat"] == "installee"

            # liste, recherche tolérante aux fautes, ouverture (pas de fenêtre en mode test)
            assert [m["nom"] for m in A.lister()] == ["convertisseur-cuisine"]
            for dit in ("convertisseur cuisine", "mon outil convertisseur", "convertiseur cuisinne", "le convertisseur"):
                assert A.trouver(dit) == "convertisseur-cuisine", dit
            assert A.trouver("suivi des dépenses") is None
            assert "mode test" in A.ouvrir("convertisseur")

            # modification d'une appli installée → nouveau brouillon v2, puis réinstallation (ancienne gardée)
            v2 = BON.replace("<h1>Convertisseur</h1>", "<h1>Convertisseur</h1><button id='raz'>Tout effacer</button>")
            bac.reponses.append(v2)
            out = A.modifier("ajoute un bouton pour tout effacer", "convertisseur", attendre=True)
            assert "Nouvelle version" in out, out
            assert BON in bac.appels[-1] and "tout effacer" in bac.appels[-1]
            assert vus[-1][2]["version"] == 2 and vus[-1][2]["installee"]
            assert "installé" in A.installer()
            assert "raz" in (d / "index.html").read_text(encoding="utf-8") and (d / "index.precedent.html").exists()
            assert len(list(A.BUREAU.glob("*.lnk"))) == 1

            # suppression : confirmation demandée par l'outil, raccourcis retirés, dossier à la corbeille
            corbeille = []
            import send2trash
            vrai = send2trash.send2trash
            send2trash.send2trash = lambda p: (corbeille.append(p), shutil.rmtree(p))
            questions = []
            confirm = registry.runtime.confirm
            registry.runtime.confirm = lambda q, *a: questions.append(q) or True
            try:
                out = registry.execute("outil_perso", {"action": "supprimer", "nom": "convertisseur"})
            finally:
                send2trash.send2trash = vrai
                registry.runtime.confirm = confirm
            out = out.get("text", out) if isinstance(out, dict) else out
            assert "supprimé" in out, out
            assert questions and "convertisseur-cuisine" in questions[0]
            assert corbeille == [str(d)] and not d.exists()
            assert not list(A.BUREAU.glob("*.lnk")) and not (A.MENU / "Convertisseur cuisine.lnk").exists()
            assert A.lister() == []
    finally:
        artefacts.montrer = montrer


def test_jeter_et_modifier_par_bouton():
    vus = []
    montrer = artefacts.montrer
    artefacts.montrer = lambda genre, titre, donnees, sous_titre="", ident="": vus.append(donnees) or "ok"
    try:
        with Bac([BON, BON.replace("Convertir", "Calculer")]) as bac:
            A.creer("un convertisseur de cuisine", attendre=True)
            r = artefacts.action("appli_modifier", {"nom": "convertisseur-cuisine"})       # bouton : attend la phrase
            assert r["ok"] and A.modif_en_attente() == "convertisseur-cuisine"
            assert any("change" in n for n in bac.notes)
            o = direct.match("ajoute un bouton pour tout remettre à zéro", {"cerveau": {}})
            assert o is not None and o.tool == "outil_perso" and o.args["action"] == "modifier", o
            assert o.args["nom"] == "convertisseur-cuisine"
            assert "Nouvelle version" in A.modifier(o.args["demande"], o.args["nom"], attendre=True)
            assert A.modif_en_attente() == ""
            assert direct.match("ajoute un bouton rouge", {"cerveau": {}}) is None       # plus d'attente : au cerveau
            out = artefacts.action("appli_jeter", {"nom": "convertisseur-cuisine"})
            assert out["ok"] and "jeté" in out["resultat"]["texte"]
            assert A.lire_brouillon() is None and vus[-1]["etat"] == "jete"
            assert A.installer().startswith("ERREUR")
    finally:
        artefacts.montrer = montrer


def test_ordres_directs_et_outil():
    with Bac([]) as bac:
        cfg = {"cerveau": {}}
        o = direct.match("Crée-moi un outil pour suivre mes dépenses du mois", cfg)
        assert o and o.tool == "outil_perso" and o.args["action"] == "creer" and "dépenses" in o.args["demande"]
        o = direct.match("jarvis, fais moi une petite appli pour compter mes pompes", cfg)
        assert o and o.args["action"] == "creer"
        o = direct.match("liste mes outils", cfg)
        assert o and o.args == {"action": "lister"}
        assert direct.match("ouvre mon outil pomodoro", cfg) is None                    # inconnu : au cerveau
        assert direct.match("installe-le", cfg) is None                                 # aucun brouillon
        assert direct.match("crée-moi un outil", cfg) is None                           # pour quoi faire ?
        d = A.dossier("minuteur-pomodoro")
        d.mkdir(parents=True)
        (d / "index.html").write_text(BON, encoding="utf-8")
        (d / "appli.json").write_text(json.dumps({"nom": "minuteur-pomodoro", "titre": "Minuteur Pomodoro",
                                                  "emoji": "🍅"}), encoding="utf-8")
        o = direct.match("ouvre mon outil pomodoro", cfg)
        assert o and o.args == {"action": "ouvrir", "nom": "minuteur-pomodoro"}, o
        o = direct.match("lance l'appli minuteur pomodorro", cfg)
        assert o and o.args["nom"] == "minuteur-pomodoro"
        out = registry.execute("outil_perso", {"action": "lister"})
        out = out.get("text", out) if isinstance(out, dict) else out
        assert "1 outil" in out and "Minuteur Pomodoro" in out
        assert "outil_perso" in registry.TOOLS
        assert "outil_perso" in (registry.pick("crée-moi un outil pour convertir des unités", 30000) or {"outil_perso"})


def test_icone_initiale_sans_emoji():
    with Bac([]) as bac:
        ico = A.icone(bac.dir / "i" / "x.ico", "Budget", "", "budget")
        assert ico and ico.exists() and ico.with_suffix(".png").exists()


def test_plus_js_rendu_appli():
    js = (Path(A.__file__).with_name("artefacts_plus.js")).read_text(encoding="utf-8")
    bloc = js[js.index("// --- F applis ---"):js.index("// --- fin F applis ---")]
    assert "window.RENDUS.appli" in bloc and 'sandbox="allow-scripts allow-forms allow-modals"' in bloc
    for a in ("appli_installer", "appli_modifier", "appli_jeter", "appli_ouvrir"):
        assert a in bloc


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
