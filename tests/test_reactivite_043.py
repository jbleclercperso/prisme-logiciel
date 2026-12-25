"""0.43 « au doigt et à l'œil » (19/12 au soir, sur le PC de JB) : sortie du son, réveil, seuil du micro,
encadré machine, mise à jour."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JARVIS_SANS_FENETRE"] = "1"

from jarvis import direct  # noqa: E402
from jarvis.voice import choisir_sortie, find_wake, plancher  # noqa: E402

NOMS = ["Mi TV (NVIDIA High Definition Audio)", "Haut-parleurs (Realtek Speaker)"]


def test_sortie_evite_la_tele():
    assert choisir_sortie(NOMS, "Mi TV (NVIDIA High Definition A", "auto") == NOMS[1]        # défaut = télé
    assert choisir_sortie(NOMS, "Haut-parleurs (Realtek Speaker)", "auto") is None          # défaut déjà bon
    assert choisir_sortie(NOMS, "", "tv") == NOMS[0] and choisir_sortie(NOMS, "", "haut-parleurs") == NOMS[1]
    assert choisir_sortie(NOMS[:1], "Mi TV (NVIDIA High Definition A", "auto") is None      # que la télé : elle


def test_reveil_partout_et_seuil():
    assert find_wake("bon alors Jarvis ouvre le dossier images", partout=True) == (True, "ouvre le dossier images")
    assert find_wake("oh oh, j'arvisse", partout=True)[0]
    assert not find_wake("j'arrive dans deux minutes", partout=True)[0]
    assert not find_wake("bon alors Jarvis ouvre le dossier")[0]                 # sans partout : en tête seulement
    assert plancher(10.0) == 120.0 and plancher(100.0) == 400.0 and plancher(10.0, {"seuil_micro": 80}) == 80.0


def test_ordres_directs():
    cfg = {"cerveau": {"fournisseur": "ollama"}}
    m = lambda t: direct.match(t, cfg, shortcuts={})                             # noqa: E731
    for t in ("affiche-moi la RAM", "affiche la RAM et la VRAM", "montre-moi la carte graphique",
              "qu'est-ce qui prend la RAM ?"):
        assert m(t).tool == "encadre_machine", t
    for t in ("je ne t'entends pas", "parle sur les haut-parleurs", "j'entends rien"):
        o = m(t)
        assert o.tool == "reglages" and o.args["valeur"] == "haut-parleurs", t
    assert m("parle sur la télé").args["valeur"] == "tv"


def test_maj_lance_l_installateur_et_pas_jarvis_bat():
    src = (Path(__file__).resolve().parent.parent / "jarvis" / "maj.py").read_text(encoding="utf-8")
    assert '["cmd", "/c", str(fichier)]' in src and "_console(INSTALLATEUR)" in src and '"start", "Jarvis"' not in src


def test_action_ecrite_en_texte_executee():
    from jarvis.brain import appel_ecrit
    c = appel_ecrit('chercher_index "derniers mails" "tout" "8"')
    assert c and c[0]["function"] == {"name": "chercher_index",
                                      "arguments": {"recherche": "derniers mails", "genre": "tout", "nombre": 8}}
    assert appel_ecrit('ouvrir_fichier("C:/x")')[0]["function"]["arguments"] == {"chemin": "C:/x"}
    for phrase in ("Il est 23 h 41.", "merci", "parfait", "Bonjour JB, tout va bien ?"):
        assert appel_ecrit(phrase) == [], phrase


def test_ecoute_libre_courte_apres_reponse():
    from jarvis import ecoute
    cfg = {"conversation": "continue", "conversation_veille": 45}
    assert ecoute.apres_reponse(cfg, "direct", "Il est 23 h 41.") == 5.0
    assert ecoute.apres_reponse(cfg, "", "Voilà ce que j'ai trouvé.") == 12.0
    assert ecoute.apres_reponse(cfg, "", "Tu veux que je décharge le modèle ?") == 45.0
    assert ecoute.apres_reponse({"conversation": "suivi", "suivi_secondes": 0}, "", "x") == 0.0


def test_dossier_virgule_ordre_direct():
    import re
    src = (Path(__file__).resolve().parent.parent / "jarvis" / "direct.py").read_text(encoding="utf-8")
    assert "dossier|r[ée]pertoire)\\s*,\\s*" in src


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
    print("TOUS LES TESTS PASSENT")
