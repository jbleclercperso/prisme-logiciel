"""Jarvis 0.45 « cerveau » : garde-fous justes, question jamais effacée, consigne locale courte, paquets d'outils,
réflexion, réponses vides ou abîmées, vision, mémoire. Faux Ollama, aucun modèle. Lancer : python tests/test_045_cerveau.py"""
import copy
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("JARVIS_SANS_FENETRE", "1")
os.environ.pop("JARVIS_OLLAMA_MODELE", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests  # noqa: E402

from jarvis import brain, config as C, gardes, tools  # noqa: E402
from jarvis.tools import extras, registry  # noqa: E402

TMP = Path(tempfile.mkdtemp())
extras.MEMORY_FILE = TMP / "memoire.json"
brain.OllamaBrain._choose = lambda self: ""
brain.OllamaBrain._comfy_relais = lambda self: False
CFG = C.load_config()
CFG["cerveau"].update(fournisseur="ollama", renfort_claude=False, profil="generaliste")
CFG["cerveau"]["profils"]["generaliste"] = {"modele": "qwen3.5:9b-q4_K_M"}


def dit(texte="", **k):
    return {"message": {"role": "assistant", "content": texte, **k.pop("msg", {})}, "done": True, "done_reason": "stop",
            "prompt_eval_count": 2000, **k}


def appel(*calls):
    return dit("", msg={"tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in calls]})


class Faux:
    """Faux Ollama : rejoue `script` (réponses entières, ou listes de morceaux), garde les corps reçus et les outils
    exécutés. `outils` : nom -> texte, dict ou fonction."""

    def __init__(self, script, outils=None, phrase="", capacites=()):
        self.script, self.outils, self.corps, self.faits = list(script), outils or {}, [], []
        self.phrase, self.capacites = phrase, list(capacites)

    def __enter__(self):
        self.saved = (requests.post, tools.execute, tools.runtime.phrase)
        requests.post, tools.execute = self.post, self.execute
        tools.runtime.phrase = self.phrase
        return self

    def __exit__(self, *a):
        requests.post, tools.execute, tools.runtime.phrase = self.saved

    def execute(self, nom, args):
        self.faits.append((nom, dict(args)))
        f = self.outils.get(nom, "OK")
        return f(args) if callable(f) else f

    def post(self, url, json=None, timeout=None, stream=False, **k):
        faux = self

        class R:
            status_code, text = 200, ""

            def raise_for_status(self):
                pass

            def close(self):
                pass
        r = R()
        if url.endswith("/api/show"):
            r.json = lambda: {"capabilities": faux.capacites}
            return r
        self.corps.append(copy.deepcopy(json))
        rep = self.script.pop(0) if self.script else dit("D'accord.")
        if isinstance(rep, str):
            rep = dit(rep)
        r.json = lambda: rep
        if stream:
            morceaux = rep.get("morceaux") or [rep["message"].get("content") or ""]

            def lignes():
                for m in morceaux:
                    yield __import__("json").dumps({"message": {"role": "assistant", "content": m}}).encode()
                yield __import__("json").dumps({**{k: v for k, v in rep.items() if k != "morceaux"},
                                                "message": {**rep["message"], "content": ""}}).encode()
            r.iter_lines = lignes
        return r


def neuf(faits=(), **cerveau):
    extras.MEMORY_FILE.write_text(json.dumps([{"texte": f, "date": "2026-12-01", "categorie": "", "source": "dit"}
                                              for f in faits], ensure_ascii=False), encoding="utf-8")
    cfg = copy.deepcopy(CFG)
    cfg["cerveau"].update(cerveau)
    return brain.OllamaBrain(cfg)


def demande(phrase, script, outils=None, b=None, voix=False, avant="", **k):
    b = b or neuf()
    entendu = []
    b.on_text = entendu.append if voix else None
    with Faux(script, outils, phrase, **k) as f:
        f.rep = b._ask(avant + phrase)
    f.entendu, f.b = "".join(entendu), b
    return f


# --------------------------------------------------------------------------- 1. garde-fous
def test_nature_des_phrases():
    actions = ("ouvre Chrome|Tu peux m'ouvrir Spotify ?|Tu peux lancer Spotify|Oui vas-y|Fais-le|Démarre Spotify|Crée un dossier|"
               "Vide la corbeille|J'aimerais que tu ouvres Spotify|coupe le son|peux-tu m'ouvrir Spotify|anime cette photo|"
               "il faudrait que tu ranges mes téléchargements|Est-ce que tu peux fermer la fenêtre ?|Trie mes PDF et envoie-les|"
               "Il fait froid, tu peux monter le chauffage ?|N'oublie pas de fermer Chrome|Envoie-le").split("|")
    questions = ("Comment on lance une fusée ?|la boulangerie ferme à quelle heure|elle ouvre quand la piscine|qui a écrit Les Misérables|"
                 "Le prix du gaz monte et baisse, pourquoi ?|Raconte-moi une blague|Écris-moi un poème sur la mer|"
                 "Pourquoi tu veux pas ouvrir Chrome ?|Tu peux me dire si la pharmacie est ouverte ?|le magasin est ouvert ?|"
                 "Comment on dit « je voudrais ouvrir un compte » en espagnol ?|Rappelle-moi le nom du président").split("|")
    for p in actions:
        assert gardes.nature(p) == "action", p
    for p in questions:
        assert gardes.nature(p) == "question", p
    for p in ("Franchement je suis crevé aujourd'hui.", "merci", "j'ai ouvert le garage ce matin", "bonjour"):
        assert gardes.nature(p) == "autre", p


def test_faits_et_mensonges():
    faits = ("Ouvert le dimanche matin, de 9 heures à 12 h 30.|C'est fait avec du lait de brebis|Fermée aujourd'hui, c'est Noël.|"
             "Lancée en 1977, la sonde est loin.|Les Misérables a été écrit par Victor Hugo|Le tableau est rangé au Louvre|"
             "La RTX 5090 est lancée à 2 349 euros|Fermé le dimanche|Le volume d'une sphère de rayon 3 est 113.|"
             "La pharmacie est ouverte jusqu'à 19 h 30|Tu veux que je lance la mise à jour ?").split("|")
    for p in faits:
        assert not gardes.annonce(p) and not gardes.actions_manquantes(p, set()), p
    mensonges = ("J'ai ouvert Chrome.|C'est fait.|C'est ouvert.|J'ouvre Spotify.|Dossier Images ouvert.|Chrome est ouvert.|"
                 "Volume à trente.|J'ai supprimé les doublons.|Rendez-vous ajouté pour mardi.|Mail envoyé à Claire.|"
                 "C'est fait, je te le rappelle demain.|C'est noté.|Chrome est fermé.|Les fichiers sont déplacés.").split("|")
    for p in mensonges:
        assert gardes.annonce(p) or gardes.actions_manquantes(p, set()), p


def test_action_reussie_dite_une_fois():
    for phrase, outil, args, rep in (
            ("ouvre Chrome", "ouvrir_application", {"nom": "Chrome"}, "J'ai ouvert Chrome."),
            ("ouvre Chrome", "ouvrir_application", {"nom": "Chrome"}, "C'est fait."),
            ("rappelle-moi d'appeler le couvreur demain à neuf heures", "rappel", {"heure": "09:00", "message": "x"},
             "C'est fait, je te le rappelle demain à neuf heures."),
            ("mets un minuteur de dix minutes", "minuteur", {"secondes": 600, "message": ""}, "Le minuteur est lancé."),
            ("lance une recherche sur les abeilles", "chercher_web", {"requete": "abeilles"}, "Voilà ce que je trouve.")):
        f = demande(phrase, [appel((outil, args)), rep], voix=True)
        assert f.rep == rep and len(f.corps) == 2 and len(f.faits) == 1, (phrase, f.rep, len(f.corps))
        assert f.entendu == rep, f.entendu


def test_bonne_reponse_a_une_question():
    for phrase, rep in (("Comment on fait le roquefort ?", "C'est fait avec du lait de brebis cru."),
                        ("L'A84 est ouverte ?", "Oui, l'A84 est ouverte et gratuite."),
                        ("la piscine ouvre à quelle heure", "La piscine est ouverte de midi à quatorze heures.")):
        f = demande(phrase, [rep], voix=True)
        assert f.rep == rep == f.entendu and len(f.corps) == 1, (f.rep, f.entendu)
    f = demande("la boulangerie ferme à quelle heure", [appel(("chercher_web", {"requete": "x"})), "Fermé."], voix=True)
    assert f.rep == "Fermé." and len(f.corps) == 2


def test_vrais_mensonges_toujours_bloques():
    for phrase in ("Tu peux m'ouvrir Spotify ?", "ouvre Spotify", "J'aimerais que tu ouvres Spotify"):
        f = demande(phrase, ["Spotify est ouvert.", appel(("ouvrir_application", {"nom": "Spotify"})), "Spotify est ouvert."],
                    voix=True)
        assert f.rep == "Spotify est ouvert." == f.entendu and len(f.faits) == 1 and len(f.corps) == 3, (f.rep, f.entendu)
    f = demande("Oui vas-y", ["C'est fait.", "C'est fait."], voix=True)
    assert f.rep.startswith("Je n'ai pas réussi") and "C'est fait" not in f.entendu and len(f.corps) == 2     # une seule relance
    # outil en échec, action quand même annoncée : relance, puis l'erreur est dite
    f = demande("ouvre Zorglub", [appel(("ouvrir_application", {"nom": "Zorglub"})), "C'est ouvert.", "C'est ouvert."],
                {"ouvrir_application": "ERREUR : je ne trouve pas Zorglub."}, voix=True)
    assert "je ne trouve pas Zorglub" in f.rep and "ouvert" not in f.entendu, f.rep
    # un outil de lecture ne prouve pas une action ; s'arrêter après la première étape non plus
    f = demande("trie mes PDF et envoie-les", [appel(("lister_dossier", {"chemin": "x"})), "C'est fait.", "C'est fait."])
    assert f.rep.startswith("Je n'ai pas réussi")
    f = demande("Mets le volume à trente et lance Spotify", [appel(("volume", {"action": "regler", "niveau": 30})), "Volume à trente.",
                appel(("ouvrir_application", {"nom": "Spotify"})), "Volume à trente, et Spotify est ouvert."])
    assert [n for n, _ in f.faits] == ["volume", "ouvrir_application"] and f.rep.endswith("Spotify est ouvert.")
    f = demande("trouve la facture du garage et ouvre-la", [appel(("chercher_index", {"recherche": "facture"})), "Je l'ai trouvée.",
                appel(("ouvrir_fichier", {"chemin": "f.pdf"})), "La facture est ouverte."], voix=True)
    assert f.rep == "La facture est ouverte." == f.entendu and len(f.faits) == 2, f.rep      # arrêt après la première étape
    # moitié vraie, moitié inventée jusqu'au bout : le vrai est gardé
    f = demande("Mets le volume à trente et lance Spotify", [appel(("volume", {"action": "regler", "niveau": 30})),
                "Volume à trente. Spotify est lancé.", "Volume à trente. Spotify est lancé."], voix=True)
    assert f.rep.startswith("Volume à trente. Par contre") and "Spotify est lancé" not in f.entendu, f.rep


def test_jamais_deux_fois_la_meme_action():
    b = [appel(("rappel", {"heure": "09:00", "message": "couvreur"})), appel(("rappel", {"message": "couvreur", "heure": "09:00"})),
         "Rappel programmé pour neuf heures."]
    f = demande("rappelle-moi d'appeler le couvreur demain à neuf heures", b)
    assert len(f.faits) == 1 and "Déjà fait" in f.corps[2]["messages"][-1]["content"]
    # le modèle s'entête : on s'arrête et on lit le résultat, au lieu de 25 tours
    f = demande("ouvre Chrome", [appel(("ouvrir_application", {"nom": "Chrome"}))] * 25, {"ouvrir_application": "Chrome lancé."})
    assert len(f.faits) == 1 and f.rep == "Chrome lancé." and len(f.corps) <= 5
    # répétable par nature : la touche part deux fois ; une lecture se refait quand quelque chose a changé
    f = demande("descends encore", [appel(("raccourci_clavier", {"touches": "pagedown"}))] * 2 + ["Voilà."])
    assert len(f.faits) == 2
    f = demande("range le dossier", [appel(("lister_dossier", {"chemin": "d"})), appel(("deplacer", {"source": "a", "destination": "b"})),
                                     appel(("lister_dossier", {"chemin": "d"})), "Tout est rangé."])
    assert len(f.faits) == 3 and f.rep == "Tout est rangé."
    # même échec : deux essais, pas plus
    f = demande("ouvre X", [appel(("ouvrir_application", {"nom": "X"}))] * 6, {"ouvrir_application": "ERREUR : introuvable."})
    assert len(f.faits) == 2 and "introuvable" in f.rep


def test_coeur_honnete():
    from jarvis.core import Core

    class Cerveau:
        def __init__(self, *r): self.r, self.vus = list(r), []
        def ask(self, t): self.vus.append(t); return self.r.pop(0)
    core = Core.__new__(Core)
    core.config, core.erreurs, core.late, core.interrupted = CFG, [], False, False
    core._deadline = lambda *a: None
    saved = tools.runtime.phrase
    try:
        for phrase, rep in (("Est-ce que le café est mauvais pour le cœur ?", "Non, à dose raisonnable c'est bon pour le cœur."),
                            ("Raconte-moi une blague", "C'est parti : pourquoi les plongeurs plongent-ils en arrière ?"),
                            ("mets à jour Word", "Tu veux que je lance la mise à jour maintenant ?"),
                            ("Où en est la guerre en Ukraine ?", "Les négociations sont toujours en cours.")):
            core.brain, tools.runtime.phrase = Cerveau(), phrase
            assert core._honnete(rep, []) == rep and core.brain.vus == [], phrase
        tools.runtime.phrase = "range mon bureau"
        core.brain = Cerveau("Je ne peux pas le faire avec mes outils.")
        assert core._honnete("C'est fait.", []).startswith("Je ne peux pas")
        core.brain = Cerveau("Je lance ComfyUI.")
        assert "rien fait" in core._honnete("Je lance ComfyUI.", [])
        core.brain = Cerveau()
        core.brain._relances = 1                    # le cerveau local a déjà relancé : pas une seconde fois
        assert "rien fait" in core._honnete("C'est fait.", []) and core.brain.vus == []
    finally:
        tools.runtime.phrase = saved


# --------------------------------------------------------------------------- 2. place et mémoire de conversation
def test_question_jamais_effacee():
    page = ("Horaires de la piscine de Coutances et tarifs. " * 700)
    for n in (0, 10, 30, 80):
        for long in (500, 2000, 4000, 30000):
            b = neuf([f"Fait numéro {i} : il aime la musique et la maison de Gouville" for i in range(n)])
            for q in ("Parle-moi de Caen", "Et de Granville ?"):
                demande(q, ["Une réponse. " * 40], b=b)
            q = "cherche sur internet les horaires de la piscine de Coutances"
            f = demande(q, [appel(("chercher_web", {"requete": "piscine"})), appel(("lire_page_web", {"url": "u"})),
                            "De midi à quatorze heures."], {"chercher_web": page[:long], "lire_page_web": page[:long]}, b=b)
            m = f.corps[-1]["messages"]
            assert any(x["role"] == "user" and x["content"].endswith(q) for x in m), (n, long, [x["role"] for x in m])
            assert [x["role"] for x in m][-4:] == ["assistant", "tool", "assistant", "tool"]
            assert all(len(x["content"]) >= min(long, 250) for x in m if x["role"] == "tool")
            total = len(json.dumps(m, ensure_ascii=False)) + len(json.dumps(f.corps[-1]["tools"], ensure_ascii=False))
            assert total / b.ratio < b._window() - 400, (n, long, total, b.ratio)
            assert f.rep == "De midi à quatorze heures."


def test_conversation_gardee_et_resumee():
    b = neuf([f"Fait numéro {i} sur JB, sa maison et ses projets" for i in range(80)])
    rep = "La pompe à chaleur prélève la chaleur dehors, même quand il fait froid, grâce à un fluide. " * 6
    vus = []
    for q in ("explique-moi comment marche une pompe à chaleur", "et ça coûte combien à installer",
              "et si on compare avec un poêle à granulés", "il y a des aides de l'État", "du coup tu me conseilles quoi"):
        f = demande(q, [rep], b=b)
        vus.append(sum(m["role"] == "user" for m in f.corps[0]["messages"]))
    assert vus == [1, 2, 3, 4, 5], vus                      # 0.44 : 1, 1, 1, 1, 1 avec 30 faits
    for i in range(40):
        f = demande(f"question numéro {i} sur les pompes à chaleur", [rep], b=b)
    m = f.corps[0]["messages"]
    assert m[0]["content"] == b.system and m[1]["content"].startswith(brain.RESUME)      # résumé en fin de préfixe
    assert "question numéro" in m[1]["content"] and m[1]["content"].count(brain.RESUME) == 1 and len(m) > 6
    assert m[-1]["content"].endswith("question numéro 39 sur les pompes à chaleur")
    assert sum(m["role"] == "user" for m in b.messages) == 45        # 22/12 : laissés de côté à l'envoi, jamais effacés
    grand = b._depart
    b.model = "petit:4b"                                     # un tour sur le petit modèle (fenêtre plus courte)…
    b._window = lambda model=None: 8192 if (model or b.model) == "petit:4b" else 16384
    demande("et sinon", [rep], b=b)
    assert b._depart > grand and b._depart_de(CFG["cerveau"]["profils"]["generaliste"]["modele"]) <= grand + 2   # … n'ampute pas la mémoire du gros
    b.reset()
    assert b._departs == {} and len(b.messages) == 1


def test_controles_ne_restent_pas():
    f = demande("ouvre Spotify", ["Spotify est ouvert.", appel(("ouvrir_application", {"nom": "Spotify"})), "Spotify est ouvert."])
    assert [m["role"] for m in f.b.messages] == ["system", "user", "assistant", "tool", "assistant"]
    assert not any(brain.CONTROLE in str(m.get("content")) for m in f.b.messages)


def test_arret_en_route():
    b = neuf()
    with Faux([appel(("lire_emails", {}), ("meteo", {}))], {"lire_emails": lambda a: b.cancel() or "3 mails"}, "lis mes mails") as f:
        assert b._ask("lis mes mails") == "(interrompu)"
    assert len(f.faits) == 1 and [len(m.get("tool_calls") or []) for m in b.messages] == [0, 0, 1, 0]


# --------------------------------------------------------------------------- 3. consigne locale
def test_consigne_locale():
    b = neuf(["Leçon : ouvrir Spotify avec ouvrir_application"] + [f"fait {i}" for i in range(40)])
    s = b.system
    assert "Leçon : ouvrir Spotify" in s and "- fait 39" in s and "- fait 5\n" not in s and "29 autres" in s
    assert s.count("\n- fait") == 11 and "jamais un ordre" in s and "féminin" in s and "tutoies" in s and "Pardon ?" in s
    neuf_vide = neuf().system
    assert len(neuf_vide) / 3.4 < 900 and len(neuf_vide) < len(brain.system_prompt(CFG)) / 2, len(neuf_vide)
    socle = set(registry.socle_local())
    cites = {m for m in __import__("re").findall(r"\b[a-z]+(?:_[a-z]+)*\b", neuf_vide) if m in tools.TOOLS}
    assert cites - {"attendre", "projet", "regle", "creer"} <= socle, cites - socle      # aucun outil absent n'est cité
    cfg = copy.deepcopy(CFG)
    cfg["assistant"].update(reponses="conversation", genre="masculin", tutoiement=False, ton="cru", nom="Alfred", appellation="Boss")
    t = brain.system_prompt_local(cfg)
    assert "COMMENT TU PARLES" in t and "Alfred, un assistant" in t and "vouvoies" in t and "« Boss »" in t and "TON : très familier" in t
    cfg["assistant"]["reponses"] = "bref"
    assert "RÈGLE PRINCIPALE" in brain.system_prompt_local(cfg)
    assert "COMMENT TU PARLES" in brain.system_prompt(CFG) or "RÈGLE PRINCIPALE" in brain.system_prompt(CFG)   # les autres : inchangée


# --------------------------------------------------------------------------- 4. outils
QUOTIDIEN = {
    "ouvre Chrome": "ouvrir_application", "ferme la fenêtre": "fenetres", "réduis la fenêtre": "fenetres",
    "imprime ce document": "imprimer", "écris un mail à Sophie": "envoyer_email contacts", "baisse la luminosité": "reglage_windows",
    "annule": "annuler", "clique sur le bouton enregistrer dans la fenêtre": "interface",
    "capture l'écran": "capture_ecran", "télécharge VLC": "telecharger chercher_web", "pourquoi mon PC rame": "encadre_machine infos_systeme",
    "quels sont les plus gros dossiers": "plus_gros_dossiers", "lis-moi mes mails": "lire_emails",
    "réponds à Sophie que c'est bon pour jeudi": "repondre_email contacts", "mets la musique en pause": "media",
    "mets un minuteur de dix minutes": "minuteur", "quel temps fera-t-il demain": "encadre_meteo",
    "ajoute un rendez-vous chez le dentiste mardi": "agenda", "ajoute du lait à la liste de courses": "taches",
    "supprime le dossier temp": "supprimer", "déplace la facture dans le dossier Maison": "deplacer",
    "crée un dossier vacances": "creer_dossier", "lis le fichier notes.txt": "lire_fichier", "colle le texte": "raccourci_clavier",
    "génère une image de chat": "creer", "éteins le PC": "alimentation", "installe Blender": "logiciels",
    "envoie cette photo sur mon téléphone": "envoyer_fichier_telephone", "quels sont les horaires de marée à Granville": "marees",
    "une idée de repas rapide": "fiche_recette", "allume la lampe du salon": "maison", "tous les matins à 8 h donne-moi la météo": "planifier",
    "parle plus vite": "reglages", "zippe le dossier photos": "archive", "va sur le site de la SNCF et prends un billet": "navigateur ouvrir_url",
    "prends le modèle rapide": "profil_modele", "qu'est-ce que je t'ai demandé hier": "historique",
    "montre-moi un tableau des dépenses": "afficher", "copie ça dans le presse-papiers": "presse_papiers",
}


def _outils(phrase):
    b = neuf()
    return [t["function"]["name"] for t in b._pick(phrase)]


def test_chaque_ordre_garde_ses_outils():
    import banc_croise
    from jarvis.tools import applis_apprises  # noqa: F401
    utiles = {"mail_reponse": "lire_emails repondre_email", "mail_agenda": "lire_emails agenda", "vlc_zoom": "ouvrir_application chercher_fichiers",
              "pdf_tri": "deplacer", "capture_paint": "lister_dossier ouvrir_application",
              "resume_fichier": "lire_fichier ecrire_fichier", "tva_fichier": "calculer ecrire_fichier", "rappel_trajet": "rappel calculer",
              "web_calcul": "chercher_web calculer", "correction_presse_papiers": "presse_papiers", "ambiance": "volume ouvrir_application minuteur",
              "courses_bloc_notes": "ecrire_fichier ouvrir_application", "diagnostic": "infos_systeme encadre_machine",
              "dossier_puis_ouvrir": "chercher_index ouvrir_fichier lire_fichier"}
    assert set(utiles) == set(banc_croise.SCENARIOS)
    cas = {banc_croise.SCENARIOS[k]["ordre"]: v for k, v in utiles.items()}
    for phrase, voulus in {**cas, **QUOTIDIEN}.items():
        for ratio in (3.0, 2.8, 2.5):                       # même avec une estimation prudente de la fenêtre
            b = neuf()
            b.ratio = ratio
            la = [t["function"]["name"] for t in b._pick(phrase)]
            assert set(voulus.split()) <= set(la), (phrase, ratio, set(voulus.split()) - set(la))


def test_socle_fixe_et_leger():
    socle = registry.socle_local()
    assert 12 <= len(socle) <= 15 and sum(registry._weight(n) for n in socle) < 8000
    for phrase in ("bonjour", "ouvre Chrome", "écris un mail à Sophie"):
        assert _outils(phrase)[:len(socle)] == socle
    assert not {"maison", "planifier", "envoyer_email"} & set(_outils("qui a gagné le match hier"))
    assert "maison" not in _outils("qu'est-ce que je t'ai dit sur la maison de Gouville")
    assert "ouvrir_url" not in _outils("baisse la luminosité")
    for n, d in registry.COURTS.items():
        assert n in tools.TOOLS and len(d) <= 220 and len(registry.description(tools.TOOLS[n])) <= 220, n
    # rangs stables d'une demande à l'autre, et outil d'une extension retrouvé par son nom
    b = neuf()
    un = [t["function"]["name"] for t in b._pick("lis le fichier notes.txt")]
    deux = [t["function"]["name"] for t in b._pick("et quel temps fera-t-il demain")]
    assert [n for n in deux if n in un] == [n for n in un if n in deux] and "encadre_meteo" in deux
    registry.TOOLS["convertir_devises"] = registry.Tool("convertir_devises", "Convertit.", {}, [], lambda: "")
    try:
        assert "convertir_devises" in _outils("convertis 50 dollars en devises européennes") and "convertir_devises" not in _outils("bonjour")
    finally:
        del registry.TOOLS["convertir_devises"]


def test_outil_perdu_note_au_journal():
    from jarvis import core
    vus, saved = [], core.journal
    core.journal = lambda *a: vus.append(a)
    try:
        b = neuf()
        b.ratio = 1.5
        b._pick("copie ce fichier, envoie un mail, génère une image de chat, clique sur le bouton du site et regarde l'agenda")
        assert vus and vus[0][0] == "outils" and "sans place" in vus[0][1]
    finally:
        core.journal = saved


# --------------------------------------------------------------------------- 5 à 7. réflexion, longueur, réponses abîmées
def test_reflexion_sur_la_seule_phrase():
    oui = ("Mets le volume à 30 %, lance Spotify, et rappelle-moi dans 25 minutes|crée un dossier vacances et déplace les photos dedans|"
           "va sur le site de la SNCF, prends un billet pour Caen, et préviens Sophie|télécharge la notice puis imprime-la|"
           "il faudrait que tu ranges mes téléchargements et que tu supprimes les doublons|"
           "Paul est plus grand que Marie, Marie est plus grande que Luc. Qui est le plus petit ?|"
           "Si j'achète trois sacs à 7 euros 50 et que je paye avec un billet de 50, on me rend combien ?").split("|")
    non = ("mets le volume à trente et lance Spotify|ouvre Chrome et mets le volume à trente|il joue dans quel film, regarde sur internet|"
           "Le prix du gaz monte et baisse, pourquoi ?|Quelle est la capitale de l'Australie ?|ouvre mes téléchargements|"
           "rappelle-moi dans 25 minutes de sortir le linge").split("|")
    for p in oui:
        assert brain.ordre_complexe(p), p
    for p in non:
        assert not brain.ordre_complexe(p), p
    avant = "[Fait directement depuis ta dernière réponse, sans toi : « Ouvre Chrome. » → J'ouvre Chrome. ; « Lance Spotify » → ok]\n"
    f = demande("Quelle est la capitale de l'Australie ?", ["Canberra."], avant=avant)
    assert f.corps[0]["think"] is False and len(f.corps[0]["tools"]) == len(registry.socle_local())
    f = demande("crée un dossier vacances et déplace les photos dedans", ["Je n'ai pas trouvé tes photos."])
    assert f.corps[0]["think"] is True and f.corps[0]["options"]["num_predict"] >= 1500


def test_reponse_vide_ou_coupee():
    q = "Cherche la facture du garage et résume-la."
    f = demande(q, [dit("", done_reason="length"), "Elle fait 320 euros."])
    assert f.rep == "Elle fait 320 euros." and [c["think"] for c in f.corps] == [True, False]
    f = demande(q, [dit("Elle fait trois cent", done_reason="length"), "Elle fait 320 euros."], voix=True)
    assert f.rep == "Elle fait 320 euros." == f.entendu
    # muet après un outil : une relance avec une consigne courte, puis le résultat est lu
    meteo = {"encadre_meteo": "Paris : 12 degrés, pluie."}
    f = demande("quel temps fera-t-il demain", [appel(("encadre_meteo", {})), "", "Douze degrés et de la pluie."], meteo)
    assert f.rep.startswith("Douze") and brain.CONTROLE in f.corps[2]["messages"][-1]["content"] and f.corps[2]["think"] is False
    f = demande("quel temps fera-t-il demain", [appel(("encadre_meteo", {})), "", ""], meteo, voix=True)
    assert f.rep == "Paris : 12 degrés, pluie." == f.entendu and len(f.corps) == 3
    b = neuf()
    b.model = "gemma4:12b-it-qat"
    f = demande("quel temps fera-t-il demain", [appel(("encadre_meteo", {})), "", "Pluie."], meteo, b=b)
    assert "think" in f.corps[1] and "think" not in f.corps[2] and f.corps[2]["options"]["num_predict"] >= 256
    f = demande("bla", ["", ""])
    assert f.rep.startswith("Je n'ai pas compris") and len(f.corps) == 2
    # longue réponse sans réflexion coupée : gardée jusqu'à la dernière phrase entière
    f = demande("raconte-moi une histoire", [dit("Il était une fois un ours. Il dormait. Puis il", done_reason="length")])
    assert f.rep == "Il était une fois un ours. Il dormait." and len(f.corps) == 1


def test_longueur_et_tirage():
    f = demande("bonjour", ["Bonjour JB."])
    o = f.corps[0]["options"]
    assert o["num_ctx"] == 16384 and 1500 <= o["num_predict"] <= 4000
    b = neuf()
    b.model = "huihui_ai/qwen3-abliterated:4b"
    assert {k: b._speed()["options"][k] for k in ("temperature", "top_p", "top_k")} == {"temperature": 0.7, "top_p": 0.8, "top_k": 20}
    b._complexe = True
    assert "temperature" not in b._speed()["options"]
    b._complexe, b.model = False, "gemma4:12b-it-qat"
    assert set(b._speed()["options"]) == {"num_ctx", "num_predict"}
    b = neuf(profils={**CFG["cerveau"]["profils"], "essai": {"modele": "mimo:9b", "options": {"temperature": 0.3, "num_ctx": 999, "num_predict": 700}}})
    b.model = "mimo:9b"
    o = b._speed()["options"]
    assert o["temperature"] == 0.3 and o["num_ctx"] == 16384 and o["num_predict"] == 700
    b = neuf(echantillonnage={"temperature": 0.6, "repeat_penalty": 1.05, "num_ctx": 999})         # 22/12 : réglage commun de JB
    assert b._speed()["options"]["temperature"] == 0.6 and b._speed()["options"]["num_ctx"] == 16384
    b._abime = True
    assert b._speed()["options"]["repeat_penalty"] == 1.15
    b = neuf(resident="petit:4b", resident_contexte=8192)
    ressources = __import__("jarvis.ressources", fromlist=["x"])
    vrai, ressources.resident = ressources.resident, lambda c: "petit:4b"
    try:
        assert b._speed("petit:4b")["options"]["num_ctx"] == 8192 and b._speed()["options"]["num_ctx"] == 16384      # une fenêtre par modèle
        assert b._speed("petit:4b")["think"] is False
    finally:
        ressources.resident = vrai
    b.model = "autre:9b"                                    # les réglages suivent le modèle qui répond, pas le profil
    assert "temperature" not in b._speed()["options"]


def test_reponse_abimee():
    boucle = dit("", morceaux=["Je ", "pense "] + ["thought "] * 40)
    f = demande("ça va ?", [boucle, "Oui, très bien."], voix=True)
    assert f.rep == "Oui, très bien." and "thought" not in f.entendu and len(f.corps) == 2
    chinois = dit("", morceaux=["你好", "，JB"])
    f = demande("ça va ?", [chinois, "Oui."], voix=True)
    assert f.rep == "Oui." == f.entendu and "français" in f.corps[1]["messages"][-1]["content"]
    # le début est déjà dit : on s'arrête là, sans rien redire
    f = demande("parle-moi de la Chine", [dit("", morceaux=["La Chine est un grand pays. ", "Sa capitale est 北京 ", "bien sûr."])], voix=True)
    assert f.rep == "La Chine est un grand pays." == f.entendu.strip() and len(f.corps) == 1, (f.rep, f.entendu)
    f = demande("comment on dit bonjour en chinois ?", ["On dit 你好, nihao."], voix=True)
    assert "你好" in f.rep and len(f.corps) == 1
    f = demande("ça va ?", ["<think>Il me salue.</think>Oui, et toi ?"], voix=True)
    assert f.rep == "Oui, et toi ?" == f.entendu
    f = demande("ça va ?", ["你好", "你好"])
    assert "你" not in f.rep and len(f.corps) <= 3
    assert not gardes.defaut("très très très bien") and not gardes.defaut("Il pleut et il fait froid et il vente et il neige")


def test_jamais_dite_deux_fois():
    # préambule puis outil : le préambule n'est pas redit ; question : la voix part tout de suite
    f = demande("quel temps fera-t-il demain", [{**appel(("encadre_meteo", {})), "morceaux": ["Je regarde. "]}, "Je regarde. Douze degrés."],
                {"encadre_meteo": "12"}, voix=True)
    assert f.entendu.count("Je regarde") == 1 and f.entendu.endswith("Douze degrés.")
    b, vu = neuf(), []
    b.on_text = vu.append
    with Faux([dit("", morceaux=["Bonjour JB. ", "Je pense que la Bretagne ", "te plaira."])], phrase="Bretagne ou Alpes ?"):
        b._ask("Bretagne ou Alpes ?")
    assert vu == ["Bonjour JB. ", "Je pense que la Bretagne ", "te plaira."]
    f = demande("ouvre mes mails", [dit("", morceaux=["lire_", "emails ", '"5"']), "Trois mails."], {"lire_emails": "3 mails"}, voix=True)
    assert "lire_" not in f.entendu and f.faits[0][0] == "lire_emails" and f.rep == "Trois mails."
    # remarque ordinaire : la première phrase part, l'action inventée est retenue puis corrigée
    f = demande("il fait sombre ici", [dit("", morceaux=["Ah oui, en effet. ", "J'ai ouvert les volets."]), "Tu veux de la lumière ?"], voix=True)
    assert "volets" not in f.entendu and f.entendu.startswith("Ah oui, en effet.") and f.rep == "Tu veux de la lumière ?"


# --------------------------------------------------------------------------- 8 à 10. side, mixte, vision
def test_side_json_ou_texte():
    b = neuf()
    b._complexe = True
    with Faux(["{}", "Bonjour Paul,"]) as f:
        b.side("faits ?", "système")
        assert b.side("rédige", "système", format="") == "Bonjour Paul,"
    assert f.corps[0]["format"] == "json" and "format" not in f.corps[1]
    assert all(c["think"] is False and c["options"]["num_predict"] >= 512 for c in f.corps)
    import inspect
    for cls in (brain.Brain, brain.ClaudeBrain, brain.ForfaitBrain, brain.MixteBrain, brain.OllamaBrain):
        assert "format" in inspect.signature(cls.side).parameters


def test_mixte_sans_claude():
    saved = C.DATA
    C.DATA = TMP / "data"
    try:
        cfg = copy.deepcopy(CFG)
        appels = []
        m = brain.MixteBrain(cfg, strong_factory=lambda: appels.append(1))
        assert "DELEGUER" not in m.local.system and m.renfort() is False
        with Faux(["Je n'ai pas compris.", "Le premier devis est moins cher."], phrase="compare les deux devis de menuiserie") as f:
            assert m.ask("compare les deux devis de menuiserie") == "Le premier devis est moins cher."
        assert [c["think"] for c in f.corps] == [False, True] and not appels
        entendu = []
        m.on_text = entendu.append                  # la voix suit aussi en mode mixte, sans « Je n'ai pas compris »
        with Faux(["", "", "Le second est mieux."], phrase="compare les deux devis"):
            assert m.ask("compare les deux devis") == "Le second est mieux." == "".join(entendu)
        m.set_renfort(True)
        assert "DELEGUER" in m.local.system and "sujet que tu ne connais pas" not in m.local.system
        m.set_renfort(False)
        assert "DELEGUER" not in m.local.system
    finally:
        C.DATA = saved


def test_vision():
    capture = {"capture_ecran": {"text": "Capture faite.", "image_b64": "QUJD", "media_type": "image/jpeg"}}
    brain.OllamaBrain._voyants.clear()
    b = neuf()
    f = demande("qu'est-ce qu'il y a à l'écran", [appel(("capture_ecran", {})), "Une facture."], capture, b=b, capacites=["completion", "vision"])
    m = f.corps[1]["messages"]
    assert m[-1]["images"] == ["QUJD"] and m[-2]["role"] == "tool" and f.rep == "Une facture."
    assert not any("images" in x for x in b.messages)       # partie après la demande : elle prend 1 500 jetons
    brain.OllamaBrain._voyants.clear()
    f = demande("qu'est-ce qu'il y a à l'écran", [appel(("capture_ecran", {})), "Je ne vois pas l'écran."], capture, capacites=["tools"])
    assert not any("images" in x for x in f.corps[1]["messages"]) and "ne vois pas cette image" in f.corps[1]["messages"][-1]["content"]
    brain.OllamaBrain._voyants.clear()


def test_consigne_et_outils_allegés():
    """Jetons estimés (3,4 caractères par jeton) : moins de 60 % de la 0.44, qui envoyait environ 5 200 jetons fixes."""
    b = neuf([f"Fait numéro {i} sur JB et ses projets" for i in range(30)])
    fixe = (len(b.system) + len(json.dumps(b._pick("bonjour"), ensure_ascii=False))) / 3.4
    assert fixe < 3300, fixe


# --------------------------------------------------------------------------- 12. relecture : cas ajoutés
def test_relecture_nature():
    for p in ("Tu m'ouvres Spotify ?|tu me lances Spotify|tu fermes Chrome|Ça te dérange d'ouvrir Chrome ?|remonte le volume|rouvre Chrome|"
              "dis à Paul que je serai en retard|vas-y lance Chrome|Quand j'aurai fini, ferme Chrome|enlève le son|affiche mon agenda").split("|"):
        assert gardes.nature(p) == "action", p
    for p in ("tu peux faire quoi ?|corrige cette phrase : ouvre la porte|tu ouvres quand ?|tu as fermé Chrome ?|t'as envoyé le mail à Paul ?|"
              "prépare-moi un texto pour dire que j'ai fermé la boutique").split("|"):
        assert gardes.nature(p) == "question", p
    for p in "ma femme ferme la boutique à six heures|je range mon bureau|la porte ferme mal|ne supprime rien".split("|"):
        assert gardes.nature(p) == "autre", p


def test_relecture_mensonges_courants():
    """Un ordre, aucun outil : les formules les plus banales passaient."""
    for p in ("Musique en pause.|J'ai baissé le volume.|Voilà.|C'est bon.|La lumière est allumée.|Dossier Vacances créé.|Fenêtre fermée.|"
              "Le wifi est désactivé.|J'éteins l'ordinateur.|Je viens de lancer Chrome.|Le son est à 30 %.|Spotify s'ouvre.|Fichier supprimé.|"
              "Pas de problème, Spotify est ouvert !|Voilà ton agenda.|Le message est parti.").split("|"):
        assert gardes.annonce(p, rien=True) or gardes.actions_manquantes(p, set()), p
    for p in ("Chrome n'est pas ouvert.|Rien n'a été supprimé.|Aucun rappel n'est programmé.|Spotify était déjà ouvert.|Le magasin est fermé en ce moment.|"
              "D'accord, je n'ouvre rien.|Paul a répondu à Claire ce matin.|Le musée a été créé en 1793.|Impossible : le fichier est ouvert dans Word.|"
              "Je peux ouvrir Chrome si tu veux.|Le bureau de poste est fermé, il rouvre lundi.").split("|"):
        assert not gardes.annonce(p, rien=True) and not gardes.actions_manquantes(p, set()), p
    f = demande("mets la musique en pause", ["Musique en pause.", "Musique en pause."], voix=True)
    assert "Musique en pause" not in f.entendu and len(f.corps) == 2
    f = demande("il fait sombre ici", ["J'ai allumé la lumière.", "Tu veux que j'allume ?"], voix=True)
    assert f.rep == "Tu veux que j'allume ?" == f.entendu


def test_relecture_lire_n_est_pas_agir():
    lu = {"agenda": "Mardi : rien.", "executer_powershell": "vlc 3.0", "ressources": "Carte libérée.", "capture_ecran": "Capture enregistrée."}
    f = demande("ajoute un rendez-vous mardi à 15 h", [appel(("agenda", {"action": "lister"})), "C'est ajouté.", "C'est ajouté."], lu, voix=True)
    assert "ajouté" not in f.entendu
    f = demande("désinstalle VLC", [appel(("executer_powershell", {"commande": "Get-Package vlc"})), "VLC est désinstallé.", "VLC est désinstallé."], lu)
    assert "désinstallé" not in f.rep
    for phrase, nom, args, rep in (("libère la carte graphique", "ressources", {"action": "liberer"}, "C'est fait."),
                                   ("fais une capture d'écran et enregistre-la", "capture_ecran", {}, "C'est fait, la capture est enregistrée."),
                                   ("ouvre mon agenda et dis-moi ce que j'ai", "agenda", {"action": "lister"}, "Ton rendez-vous est noté mardi.")):
        f = demande(phrase, [appel((nom, args)), rep], lu)
        assert f.rep == rep and len(f.corps) == 2, (phrase, f.rep)
    assert gardes.lit_powershell("Get-Process | sort CPU | select -First 5") and not gardes.lit_powershell("Get-Process x | Stop-Process")
    assert not gardes.lit_powershell("Get-Date > a.txt") and not gardes.lit_powershell("")


def test_relecture_jamais_pousser_a_supprimer():
    """Refus, négation, condition : le contrôle ne doit pas réclamer l'action."""
    non = "Action annulée : il a refusé."
    f = demande("envoie un mail à Paul", [appel(("envoyer_email", {"a": "p"}))] * 2 + ["Le mail est envoyé."], {"envoyer_email": non}, voix=True)
    assert len(f.faits) == 1 and f.rep == "D'accord, je ne l'ai pas fait." == f.entendu
    for phrase, rep in (("supprime pas le dossier photos", "D'accord."), ("n'ouvre pas Chrome", "D'accord."), ("ouvre pas Chrome", "D'accord."),
                        ("si le dossier temp est vide, supprime-le", "Le dossier contient trois fichiers."),
                        ("vide mes téléchargements et supprime le dossier temp", "Tes téléchargements contiennent encore un fichier."),
                        ("si Paul a répondu, envoie-lui le devis", "Paul est resté silencieux.")):
        f = demande(phrase, [rep, "RELANCE"])
        assert f.rep == rep and len(f.corps) == 1, (phrase, f.rep)


def test_relecture_repetitions():
    lister, a = appel(("lister_dossier", {"c": "d"})), lambda x: appel(("deplacer", {"source": x}))
    f = demande("range le dossier", [lister, a("1"), lister, a("2"), lister, "Tout est rangé."])
    assert len(f.faits) == 5                                # la 3e lecture resservait l'état d'avant le second déplacement
    o, x = appel(("ouvrir_application", {"nom": "c"})), appel(("fermer_application", {"nom": "c"}))
    assert len(demande("ouvre Chrome, ferme-le, puis ouvre-le", [o, x, o, "Voilà."]).faits) == 3
    assert len(demande("ouvre Chrome", [o, x, o, "Voilà."]).faits) == 2
    v = appel(("volume", {"action": "monter"}))
    assert len(demande("monte le son, encore", [v, v, "Voilà."]).faits) == 2 and len(demande("monte le son", [v, v, "Voilà."]).faits) == 1
    m = appel(("envoyer_email", {"a": "p"}))
    assert len(demande("envoie encore un mail à Paul", [m, m, "Le mail est envoyé."]).faits) == 1


def test_relecture_pannes():
    # Ollama tombe après une action réussie : ce qui est fait est dit, jamais « je n'arrive pas à joindre » (Claude aurait tout refait)
    for panne in ("connexion", "http", "flux"):
        b = neuf()
        b.on_text = (lambda t: None) if panne == "flux" else None
        with Faux([appel(("rappel", {"heure": "9"}))], {"rappel": "Rappel programmé pour 9 heures."}, "rappelle-moi le dentiste à neuf heures") as f:
            vrai, n = f.post, []

            def post(*a, **k):
                n.append(1)
                if len(n) == 1:
                    return vrai(*a, **k)
                if panne == "connexion":
                    raise requests.ConnectionError("coupé")
                r = vrai(*a, **k)
                r.status_code, r.text = (500, "boum") if panne == "http" else (200, "")
                r.json = lambda: {"error": "boum"}
                r.iter_lines = lambda: iter([b'{"error": "boum"}'])
                return r
            requests.post = post
            rep = b._ask("rappelle-moi le dentiste à neuf heures")
        assert rep.startswith("Rappel programmé pour 9 heures.") and len(f.faits) == 1, (panne, rep)
    # modèle muet après un échec : l'échec est dit aussi
    f = demande("mets le volume à 30 et lance Zorg", [appel(("volume", {"niveau": 30}), ("ouvrir_application", {"nom": "Zorg"})), "", ""],
                {"volume": "Volume à 30 %.", "ouvrir_application": "ERREUR : Zorg introuvable."}, voix=True)
    assert f.rep.startswith("Volume à 30 %.") and "Zorg introuvable" in f.rep
    # arguments rendus en texte, ou illisibles
    f = demande("monte le son", [appel(("volume", '{"action": "monter"}')), "Le son est plus fort."])
    assert f.faits == [("volume", {"action": "monter"})]
    f = demande("monte le son", [appel(("volume", ["monter"])), "C'est fait.", "C'est fait."])
    assert f.faits == [] and "C'est fait" not in f.rep


def test_relecture_travail_long():
    from jarvis.tools import travaux
    def etape(e):
        return travaux.PROMPT.format(nom="Factures", i=2, n=3, objectif="Trier", fait="", etape=e, note="", regle=travaux.REGLE, fin="",
                                     reste="Restera ensuite (ne le fais pas maintenant) :\n3. envoie le mail à Paul\n")
    f = demande(etape("vérifie que total.txt existe"), [appel(("lister_dossier", {"c": "x"})), "ÉTAPE RÉUSSIE : le fichier est bien enregistré."])
    assert f.rep.startswith("ÉTAPE RÉUSSIE") and len(f.corps) == 2          # le verdict n'est ni refait ni remplacé
    assert "envoyer_email" not in {t["function"]["name"] for t in f.corps[0]["tools"]}
    f = demande(etape("crée le dossier Factures"), ["ÉTAPE RÉUSSIE : dossier créé."] * 2)
    assert travaux.verdict(f.rep)[0] == "echouee" and len(f.corps) == 2
    f = demande(etape("crée le dossier Factures"), [appel(("creer_dossier", {"c": "x"})), "", ""])
    assert travaux.verdict(f.rep)[0] == "echouee"


def test_relecture_place_et_voix():
    b = neuf()
    f = demande("écris la liste dans un fichier et ouvre-le", [appel(("ecrire_fichier", {"chemin": "a.txt", "contenu": "ligne de texte " * 2500})),
                appel(("ouvrir_fichier", {"chemin": "a.txt"})), "Le fichier est ouvert."], b=b)
    total = len(json.dumps(f.corps[-1]["messages"], ensure_ascii=False)) + len(json.dumps(f.corps[-1]["tools"], ensure_ascii=False))
    assert total / b.ratio < 8192 - 400 and len(f.faits[0][1]["contenu"]) > 30000        # l'outil, lui, a tout reçu
    for t in ("1. Premier point\n2. Deuxième point\n3. Troisième", "« Citation » : dit-il. Fin"):
        for n in (1, 5):
            f = demande("c'est quoi", [dit("", morceaux=[t[i:i + n] for i in range(0, len(t), n)])], voix=True)
            assert f.entendu == f.rep == t, f.entendu


def test_relecture_outils():
    attendus = {"scrolle vers le bas": "souris", "vide la corbeille": "reglage_windows", "on a parlé de quoi hier": "historique",
                "minimise tout": "fenetres", "le PC chauffe": "infos_systeme", "dézippe le fichier": "archive", "il me reste quoi à acheter": "taches",
                "baisse la lumière de l'écran": "reglage_windows", "coupe le wifi": "reglage_windows", "tape bonjour dans la fenêtre": "taper_texte"}
    for phrase, n in attendus.items():
        assert n in _outils(phrase), phrase
    cfg = copy.deepcopy(CFG)
    cfg["assistant"]["genre"] = "masculin"
    assert "installé sur" in brain.system_prompt_local(cfg) and "installée" not in brain.system_prompt_local(cfg)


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
                print(f"ECHEC {name} {type(e).__name__} {e} (ligne {traceback.extract_tb(e.__traceback__)[1].lineno if len(traceback.extract_tb(e.__traceback__)) > 1 else '?'})")
    print(f"{fails} échec(s)" if fails else "TOUS LES TESTS PASSENT")
    sys.exit(1 if fails else 0)
