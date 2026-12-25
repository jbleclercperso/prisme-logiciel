"""Jarvis 0.45 « artefacts » : document en direct, petites cartes, fenêtre déplaçable, ordres à la voix, enregistrement,
mémoire des artefacts. Lancer : python tests/test_045_artefacts.py"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import apercu, artefacts as A, config as C, direct, document as D, document_export as E, rendu  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="jarvis-artefacts-"))
C.DATA = TMP / "data"
C.DATA.mkdir()
C.save_setting = lambda *a, **k: None               # jamais le vrai config.yaml de JB
E.DOSSIER = TMP / "Documents" / "Jarvis"

OUI = """Résume-moi Dune|Fais-moi le résumé du Comte de Monte-Cristo|Jarvis, tu peux me faire un résumé de L'Étranger de Camus ?
Je voudrais une synthèse sur la Révolution française|Explique-moi la photosynthèse|Explique comment fonctionne un trou noir
Compare l'iPhone et le Samsung Galaxy|Quelle est la différence entre un crédit et un leasing ?|Résume ce document
Quels sont les avantages et les inconvénients de la voiture électrique ?|Fais-moi un plan d'entraînement pour courir dix kilomètres
Prépare-moi un programme de musculation sur trois jours|Donne-moi une liste de films de science-fiction à voir
Donne-moi dix idées de cadeaux pour ma mère|Fais-moi la biographie de Marie Curie|Présente-moi le Portugal
Écris-moi une lettre de motivation pour un poste de serveur|Rédige un discours de mariage pour mon frère|Écris un poème sur la mer
Fais-moi un tutoriel pour installer un poêle à bois|Comment faire pousser des tomates sur un balcon ?|Comment changer une roue de voiture ?
Pourquoi le ciel est bleu le jour et rouge le soir ?|Que faire à Lisbonne en trois jours ?|Fais-moi un itinéraire de quatre jours en Bretagne
Fais un tableau comparatif des forfaits mobiles|Parle-moi de la bataille de Verdun|Raconte-moi la vie de Napoléon
Donne-moi la chronologie de la Seconde Guerre mondiale|Donne-moi des conseils pour mieux dormir|Traduis ce texte en anglais
Quelles sont les étapes pour créer une entreprise ?|Quels sont les symptômes de la grippe ?|J'aimerais que tu m'expliques la relativité
Tu peux m'expliquer la bourse ?|Propose-moi des activités pour les enfants quand il pleut|Donne-moi une méthode pour apprendre l'anglais
Fais-moi un quiz sur les capitales d'Europe|Résume l'article https://exemple.fr/actu|Fais-moi une fiche de révision sur les fractions
Aide-moi à préparer un entretien d'embauche|Dis-moi tout ce que tu sais sur les pieuvres|Rédige-moi une annonce pour vendre mon vélo
Donne-moi les grandes dates de l'histoire de France|Je veux comprendre l'inflation|Écris une nouvelle policière qui se passe à Marseille
Comment on fait pour arrêter de fumer ?|Affiche-moi un document sur les volcans|Trouve-moi des idées de noms pour mon chien
Quelles sont les causes de la Première Guerre mondiale ?"""
NON = """Ouvre Chrome|Bonjour Jarvis|Comment ça va ?|Comment tu t'appelles ?|Quelle heure est-il ?|Quelle est la capitale de l'Australie ?
Qui a peint la Joconde ?|Combien font 17 fois 23 ?|Monte le volume|Mets de la musique|Résume mes mails|Fais-moi le résumé de ma journée
Liste mes fichiers du bureau|Donne-moi la liste des programmes ouverts|Ajoute du lait à ma liste de courses|Rappelle-moi d'appeler Marc à 18 heures
Programme un minuteur de cinq minutes|Quel temps fait-il demain ?|Donne-moi une recette de crêpes|Fais-moi une image de chat
Crée une vidéo de la plage|Raconte-moi une blague|Merci beaucoup|C'est bon, laisse tomber|Tu m'entends ?|Oui vas-y
Écris un mail à Claire pour lui dire que je serai en retard|Envoie un message à Paul|Écris-moi un script python qui renomme des fichiers
Fais-moi un site web pour mon restaurant|Crée une application de suivi du poids|Quand est né Victor Hugo ?|Où se trouve le Kilimandjaro ?
Combien d'habitants à Lyon ?|Explique-moi ce que tu as fait|Pourquoi tu ne réponds pas ?|Pourquoi mon PC est lent ?|Ferme la fenêtre
Descends|Traduis bonjour en espagnol|Explique-moi l'inflation en une phrase|Résume|Quels sont mes rendez-vous demain ?|Donne-moi l'heure
Montre-moi mes photos de vacances|Fais-moi un tableau Excel avec mes dépenses|Où est la facture du garage ?|Lis mon dernier mail
Range mon bureau|Je suis fatigué|Quel est le programme télé ce soir ?|Affiche les cinq plus gros dossiers|Parle moins fort
Qui est le président de la République ?|Note que le code du portail est 1234|Le mode d'emploi du four est sur le PC ?|Pourquoi le PC redémarre tout seul ?
Pourquoi le volume est si bas ?|Programme de TF1 ce soir ?|Trouve-moi un tuto soudure sur YouTube|Trouve une idée de cadeau pour ma femme
Fais les jeux avec les enfants|Dis-moi un poème|Récite-moi une fable de La Fontaine|Raconte-moi une histoire|Tu peux me raconter une histoire ?|Ajoute une partie de tennis à mon agenda|Compare ça"""
DOC = ("# Dune\n*Frank Herbert, 1965*\n## En bref\nUne famille noble arrive sur une planète de sable. Tout le monde veut l'épice.\n"
       "## Personnages\n- **Paul** : l'héritier.\n- **Jessica** : sa mère.\n> À retenir : le pouvoir a un prix.")
DIT = "Dune, c'est l'histoire de Paul Atréides, un héritier qui devient un messie. C'est grand et politique."


def _phrases(t):
    return [p for l in t.splitlines() for p in l.split("|") if p]


# comme on parle vraiment : « tu me fais », « balance-moi », « j'ai besoin d'un », « de quoi parle »
OUI_PARLE = """tu me fais un résumé de Dune|tu me résumes Dune|j'ai besoin d'un résumé de Dune|vas-y résume-moi Dune|euh résume-moi euh Dune|balance-moi un résumé de Dune
j'voudrais comprendre comment marche un trou noir|tu peux me faire un topo sur les trous noirs|c'est quoi l'histoire de Harry Potter|de quoi parle le film Inception
raconte-moi le film Inception|ça raconte quoi, Le Parrain|c'est quoi l'intrigue de Matrix|dis-m'en plus sur Napoléon|qui était Marie Curie, raconte-moi sa vie
raconte-moi l'histoire du Petit Chaperon rouge|donne-moi un programme pour courir un semi-marathon|donne-moi le top 10 des plus grandes villes du monde
organise-moi un voyage à Rome de trois jours|tu m'écris une lettre pour mon propriétaire|tu m'expliques la relativité|j'ai envie de comprendre la crypto, explique-moi"""
NON_PARLE = """tu me racontes quoi|tu me fais rire|tu me parles de quoi là|c'est quoi l'histoire avec ce bug|c'est quoi l'histoire de ce fichier|raconte ta journée|file-moi le lien
balance le son|organise mes fichiers|propose-moi un film|il parle de quoi ce mail|de quoi parle cet article|j'ai besoin d'aide|j'ai besoin de toi|donne-moi le top
planifie une réunion demain à dix heures|ouvre le film Inception|tu me donnes la météo|tu me fais une image de chat|tu me crées un logo|fais un topo de mes mails
tu m'envoies ça par mail|j'ai besoin que tu ouvres Blender|trouve-moi un voyage pas cher pour Rome|dis-m'en plus|c'est quoi ce film|raconte-moi ce que tu as fait
fais un programme pour gérer mes factures|allez, ferme tout|vas-y continue"""


def test_quand_un_document():
    oui, non = _phrases(OUI), _phrases(NON)
    assert len(oui) >= 50 and len(non) >= 50, (len(oui), len(non))
    manques = [p for p in oui if not D.veut_document(p)]
    trop = [(p, D.type_demande(p)) for p in non if D.veut_document(p)]
    assert not manques and not trop, (manques, trop)
    manques, trop = [p for p in _phrases(OUI_PARLE) if not D.veut_document(p)], [p for p in _phrases(NON_PARLE) if D.veut_document(p)]
    assert not manques and not trop, (manques, trop)
    assert D.type_demande("Résume-moi Dune") == "resume" and D.type_demande("Compare le café et le thé") == "comparaison"
    for p in ("[Instruction planifiée « x »] résume l'actualité", "", "résume " * 200):
        assert not D.veut_document(p)


def test_consigne_neutre():
    """La consigne ajoutée s'enlève sans trace : le choix des outils et la réflexion ne voient que la phrase de JB."""
    from jarvis import brain
    from jarvis.tools import runtime
    for genre in list(D._SQUELETTES) + [""]:
        c = D.consigne("résume-moi Dune", genre)
        assert not brain.agace(c) and c.count("\n---\n") == 1 and len(c) < 1100, (genre, len(c))
        t = "[Rappels]\nrésume-moi Dune"
        assert D.sans_consigne(t + c) == t
        runtime.phrase = "résume-moi Dune"
        assert brain.OllamaBrain._phrase(t + c) == "résume-moi Dune"
    s = D.Seance("raccourcis-le", "resume", ("raccourcir", ""), {"ident": "x", "titre": "Dune", "donnees": {"md": DOC}})
    d = s.demande("raccourcis-le")
    assert DOC in d and D.sans_consigne(d).strip() == "raccourcis-le"
    assert D.titre_question("résume-moi Dune") == "Résumé : Dune"


def test_decoupeur():
    cas = {
        "normal": DIT + "\n---\n" + DOC, "ligne vide": DIT + "\n\n---\n\n" + DOC, "egal": DIT + "\n=====\n" + DOC,
        "etoiles": DIT + "\n***\n" + DOC, "colle": DIT + " --- " + DOC, "oublie": DIT + "\n\n" + DOC, "oublie colle": DIT + "\n" + DOC,
        "clos": DIT + "\n---\n```markdown\n" + DOC + "\n```", "balise": DIT + "\n<document>\n" + DOC + "\n</document>",
        "etiquette": "**À dire :** " + DIT + "\n---\n" + DOC, "date": "[vendredi 25/12/2026 10:13] " + DIT + "\n---\n" + DOC,
        "date nue": "Vendredi 25/12/2026 10:12\n\n" + DIT + "\n\n---\n\n" + DOC,
        "reflexion": "<think>Je dois ## faire --- ça</think>" + DIT + "\n---\n" + DOC, "double": DIT + "\n---\n---\n" + DOC,
        "politesse": DIT + "\n---\n" + DOC + "\n\nN'hésite pas si tu veux plus de détails !",
        "intitule": DIT + "\nDocument :\n" + DOC}
    for nom, texte in cas.items():
        for pas in (1, 3, 11, 10 ** 6):
            out = []
            d = D.Decoupeur(out.append)
            for i in range(0, len(texte), pas):
                d.recoit(texte[i:i + pas])
            dit, md = d.fin()
            assert dit == DIT and md == DOC, (nom, pas, dit, md)
            assert " ".join("".join(out).split()) == DIT, (nom, pas, out)
    # gras, code et liens ne se disent jamais
    d = D.Decoupeur()
    d.recoit("**Dune**, c'est l'histoire de *Paul*, un `héritier` ([source](https://x.fr)).\n---\n" + DOC)
    assert d.fin()[0] == "Dune, c'est l'histoire de Paul, un héritier (source)."


def test_decoupeur_rien_de_perdu():
    d = D.Decoupeur()                               # le document d'emblée : la voix prend sa première vraie phrase
    d.recoit(DOC)
    dit, md = d.fin()
    assert dit.startswith("Une famille noble arrive") and md == DOC
    long = "Le roman suit une famille noble envoyée sur une planète de sable, Arrakis, où pousse l'épice. " * 9
    out = []
    d = D.Decoupeur(out.append)
    for x in long:
        d.recoit(x)
    dit, md = d.fin()                               # un seul bloc de prose : le début se dit, tout s'affiche
    assert len(D.phrases(dit)) == 3 and md.strip() == long.strip() and dit.endswith(".")
    d = D.Decoupeur()
    d.recoit("Je ne connais pas ce livre.")
    assert d.fin() == ("Je ne connais pas ce livre.", "")
    d = D.Decoupeur()                               # trop bavard avant les tirets : la suite passe en chapeau
    d.recoit("Un. Deux phrases ici. Trois phrases là. Quatre, encore une. Cinq pour finir.\n---\n# Titre\nTexte.")
    dit, md = d.fin()
    assert "Cinq pour finir." in md and "Quatre" not in dit and md.startswith("# Titre")


# --------------------------------------------------------------------------- la chaîne entière, avec un faux Ollama
class FauxOllama:
    def __init__(self):
        self.reponses, self.recus = [], []
        faux = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self._json({"models": [], "version": "0.30"})

            def do_POST(self):
                corps = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not self.path.endswith("/api/chat"):
                    return self._json({"capabilities": ["tools"]})
                texte = corps["messages"][-1]["content"]
                if texte == "ok" or corps.get("options", {}).get("num_predict") == 1:
                    return self._json({"message": {"content": "ok"}, "done": True})
                faux.recus.append(corps)
                r = faux.reponses.pop(0) if faux.reponses else "D'accord."
                if not corps.get("stream"):
                    return self._json({"message": {"role": "assistant", "content": r}, "done": True})
                self.send_response(200)
                self.end_headers()
                for i in range(0, len(r), 9):
                    self.wfile.write((json.dumps({"message": {"content": r[i:i + 9]}, "done": False}) + "\n").encode())
                    self.wfile.flush()
                    time.sleep(0.001)
                self.wfile.write((json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode())

            def _json(self, d):
                b = json.dumps(d).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
        self.s = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.s.daemon_threads = True
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.s.server_address[1]}"


_coeur = {}


def coeur():
    if not _coeur:
        from jarvis import brain, core
        core.journal = lambda *a, **k: None
        faux = FauxOllama()
        cfg = C.load_config()
        cfg["cerveau"].update(fournisseur="ollama", ollama_url=faux.url, choix_auto=False)
        cfg.update(rappel_automatique=False)
        c = core.Core(cfg)
        assert isinstance(c.brain, brain.OllamaBrain)
        c.brain.url = faux.url + "/api/chat"
        c.brain._choose = lambda: ""
        _coeur.update(c=c, faux=faux)
        time.sleep(0.3)
        faux.recus.clear()
    return _coeur["c"], _coeur["faux"]


def test_document_en_direct():
    c, faux = coeur()
    faux.reponses = [DIT + "\n---\n" + DOC]
    dits, etats = [], []
    vrai = A.maj
    A.maj = lambda i, d, **k: (etats.append(d), vrai(i, d, **k))[1]
    D.Seance.CADENCE = 0.0
    try:
        out = c.ask("résume-moi Dune", stream=dits.append)
    finally:
        A.maj, D.Seance.CADENCE = vrai, 0.07
    assert out == DIT and " ".join("".join(dits).split()) == DIT, (out, dits)
    it = A._etat["items"][-1]
    assert it["genre"] == "document" and it["titre"] == "Dune" and it["donnees"]["md"] == DOC and not it["donnees"]["vivant"]
    assert len(etats) > 5 and etats[0]["vivant"], "le document doit s'écrire en direct"
    assert len(faux.recus) == 1, "un seul appel au modèle"
    envoye = faux.recus[0]["messages"][-1]["content"]
    assert envoye.rstrip().endswith("]]") and "résume-moi Dune" in envoye.split(D.MARQUE)[0]
    hist = "\n".join(str(m["content"]) for m in c.brain.messages)       # l'historique du modèle ne traîne pas le document
    assert D.MARQUE not in hist and len(hist) < len(c.brain.system) + 1500 and "Texte affiché à l'écran" in hist
    assert not D.en_cours()


def test_cache_du_modele_menage():
    """Consigne et outils (relus du cache d'Ollama) ne bougent pas quand une demande devient un document."""
    c, faux = coeur()
    c.reset()
    faux.recus.clear()
    demandes = ["Quelle est la capitale de l'Australie ?", "résume-moi Dune", "Qui a peint la Joconde ?", "compare le café et le thé", "C'est quoi un quasar ?"]
    faux.reponses = ["Canberra, pas Sydney.", DIT + "\n---\n" + DOC * 6, "Léonard de Vinci.", DIT + "\n---\n" + DOC * 6, "Le noyau d'une galaxie."]
    for q in demandes:
        c.ask(q)
    assert len(faux.recus) == 5
    rendus = [json.dumps(r["tools"], ensure_ascii=False) + "".join(f"<{m['role']}>{m['content']}" for m in r["messages"]) for r in faux.recus]
    assert all(r["tools"] == faux.recus[0]["tools"] and r["messages"][0] == faux.recus[0]["messages"][0] for r in faux.recus)
    for avant, r in zip(rendus, rendus[1:]):        # ce qui est nouveau à lire reste petit, même après un long document
        commun = next((i for i, (x, y) in enumerate(zip(avant, r)) if x != y), min(len(avant), len(r)))
        assert len(r) - commun < 1500, len(r) - commun
    faux.reponses = [DIT + "\n---\n" + DOC]
    c.ask("résume l'article https://exemple.fr/actu")
    assert "lire_page_web" in str(faux.recus[-1]["tools"]), "un document tiré d'une page a besoin de ses outils"


def test_fenetre_lancee_des_la_question():
    """La petite carte n'attend pas la fenêtre : elle se lance, cachée, dès qu'une vraie question est posée."""
    vus, vrai = [], A.preparer
    A.preparer = lambda: vus.append(1)
    try:
        for p, n in (("Quelle est la capitale de l'Australie ?", 1), ("c'est quoi un quasar", 1), ("ouvre Chrome", 0), ("bonjour", 0), ("comment ça va ?", 0),
                     ("[Travail long 2/4] écris la suite", 0), ("mets la musique plus fort", 0)):
            vus.clear()
            assert D.preparer(p, C.load_config()) is None and len(vus) == n, (p, vus)
        vus.clear()
        D.preparer("Quelle est la capitale de l'Australie ?", {"artefacts": {"reponses": "documents"}})
        assert not vus
    finally:
        A.preparer = vrai
    A.preparer()                                    # pendant les essais : jamais de fenêtre
    assert A._proc["p"] is None


def test_ouvert_tout_de_suite_referme_si_rien():
    """L'encadré s'ouvre dès la demande, avec le titre ; si la réponse n'a pas de document, il s'en va sans laisser de trace."""
    c, faux = coeur()
    vus, vrai = [], c.brain.ask
    n, idents = A._etat["ncmd"], [x["ident"] for x in A._etat["items"]]
    c.brain.ask = lambda t: (vus.append(dict(A._etat["items"][-1])), vrai(t))[1]
    faux.reponses = ["Je ne connais pas ce livre."]
    try:
        assert c.ask("résume-moi le livre Zorglub et la mouette") == "Je ne connais pas ce livre."
    finally:
        c.brain.ask = vrai
    assert vus[0]["genre"] == "document" and vus[0]["titre"] == "Résumé : le livre Zorglub et la mouette" and vus[0]["donnees"]["vivant"]
    assert [x["ident"] for x in A._etat["items"]] == idents, "aucun document vide ne reste"
    assert A._etat["ncmd"] == n + 1 and A._etat["cmds"][-1]["nom"] == "fermer"
    # le cerveau en panne : même ménage
    def panne(t):
        raise RuntimeError("coupé")
    c.brain.ask = panne
    try:
        c.ask("résume-moi Dune")
    except RuntimeError:
        pass
    finally:
        c.brain.ask = vrai
    assert [x["ident"] for x in A._etat["items"]] == idents and not D.en_cours()
    # coupé en route : ce qui est écrit reste, et le dit
    def coupee(t):
        for x in (DIT, "\n---\n", DOC[:150]):
            c.brain.on_text(x)
        c.interrupted = True
        return "(interrompu)"
    c.brain.ask = coupee
    try:
        c.ask("résume-moi Dune")
    finally:
        c.brain.ask = vrai
    it = A._etat["items"][-1]
    assert it["donnees"]["md"].startswith("# Dune") and not it["donnees"]["vivant"] and "interrompue" in it["donnees"]["note"]


def test_premiers_mots_sans_attendre():
    """Vrai modèle de 26 milliards : la date recopiée seule sur sa ligne retenait la voix jusqu'aux tirets."""
    for tete in ("", "Vendredi 25/12/2026 03:27\n\n", "[vendredi 25/12/2026 03:27] ", "Vendredi 25 décembre 2026.\n\n", "**À dire :** ", "À voix haute :\n",
                 "D'abord une ou deux phrases à voix haute :\n", "### Voix haute\n", "<|channel>thought\nbon ---\n<channel|>", "---\n", "```markdown\n"):
        recu, n, d = [], 0, None
        d = D.Decoupeur(lambda m: recu.append((n, m)))
        for x in (tete + DIT + "\n---\n" + DOC):
            n += 1
            d.recoit(x)
        assert recu[0][0] - len(tete) < 30 and d.fin()[:1] == (DIT,), (tete, recu[:2])
    code = "# Installer Python\n\n## Étapes\n1. **Télécharge** : le fichier\n\n```powershell\npython --version\n```\n\nVoilà ce qui doit s'afficher."
    puces = ". ".join(("- Dune est un roman immense", "\n- C'est l'histoire de Paul")) + "."
    for texte, dit, md in ((DIT + "\n\n" + code, DIT, code),                       # la fin d'un bloc de code n'est pas un séparateur
                           ("**" + DIT + "**\n---\n" + DOC, DIT, DOC), ("**" + DIT + "** --- " + DOC, DIT, DOC),
                           (puces + "\n---\n" + DOC, "Dune est un roman immense. C'est l'histoire de Paul.", DOC),
                           ("1. " + DIT + "\n2. " + DOC, DIT, DOC)):
        for pas in (1, 5, 10 ** 6):
            d = D.Decoupeur()
            for i in range(0, len(texte), pas):
                d.recoit(texte[i:i + pas])
            assert d.fin() == (dit, md), (pas, texte[:40], d.fin())
    c, faux = coeur()                               # le petit modèle répond en JSON : déballé, rien n'est lu tel quel
    faux.reponses = [json.dumps({"dire": DIT, "document": DOC}, ensure_ascii=False)]
    dits = []
    assert c.ask("résume-moi Dune", stream=dits.append) == DIT and A._etat["items"][-1]["donnees"]["md"] == DOC and "{" not in "".join(dits)


def test_date_recopiee():
    """« [vendredi 25/12/2026 10:12] … » : la date glissée devant la demande n'est ni dite, ni un frein pour la voix."""
    c, faux = coeur()
    faux.reponses = ["[vendredi 25/12/2026 10:12] La capitale est Canberra, pas Sydney."]
    dits = []
    assert c.ask("Quelle est la capitale de l'Australie ?", stream=dits.append) == "La capitale est Canberra, pas Sydney."
    assert "".join(dits).strip().startswith("La capitale") and len(dits) > 1, dits
    for t in ("[", "[vend", "Vendredi", "vendredi 25/12", "25/12/2026 10:"):
        assert D._DATE_EN_ROUTE.match(t), t
    for t in ("Mardi soir", "Dune raconte", "J'aime", "1789, c'est", "12 % des"):
        assert not D._DATE_EN_ROUTE.match(t), t


def test_outil_ecrit_en_toutes_lettres():
    """Le modèle écrit l'appel au lieu de le faire : exécuté, jamais dit ; puis le document arrive normalement."""
    c, faux = coeur()
    from jarvis import tools
    faits, dits, vrai = [], [], tools.TOOLS["chercher_web"].func
    tools.TOOLS["chercher_web"].func = lambda **k: faits.append(k) or "Dune : roman de Frank Herbert, 1965."
    faux.recus.clear()
    faux.reponses = ['chercher_web("Dune roman")', DIT + "\n---\n" + DOC]
    try:
        assert c.ask("résume-moi Dune", stream=dits.append) == DIT
    finally:
        tools.TOOLS["chercher_web"].func = vrai
    assert faits and " ".join("".join(dits).split()) == DIT and A._etat["items"][-1]["donnees"]["md"] == DOC
    for t, passe in (("calculer(12)", False), ('{"nom": "x"}', False), ("dune (1965) raconte une guerre longue", True), ("un document assez long pour passer", True),
                     ("Dune raconte", True), ("se_souvenir", False)):
        vus = []
        p = D.Porte(type("B", (), {"_dit": "", "_dire": lambda self, x: vus.append(x)})())
        for i in range(1, len(t) + 1):
            p.recoit(t[:i])
        assert bool(vus) == passe and (not passe or "".join(vus) == t), (t, vus)


def test_precision_demandee():
    """« Résume-moi un livre. — Lequel ? — Dune » : la précision donne le document."""
    c, faux = coeur()
    faux.reponses = ["Lequel veux-tu que je résume ?"]
    n = len(A._etat["items"])
    assert c.ask("résume-moi un livre") == "Lequel veux-tu que je résume ?" and len(A._etat["items"]) in (n, A.GARDER)
    faux.reponses = [DIT + "\n---\n" + DOC]
    assert c.ask("Dune, de Frank Herbert") == DIT
    it = A._etat["items"][-1]
    assert it["donnees"]["md"] == DOC and it["donnees"]["type"] == "resume"
    for suite in ("non laisse tomber", "merci", "quelle est la capitale du Pérou ?", "ouvre Chrome", "Dune, de Frank Herbert, mais raconte-moi plutôt autre chose de plus long"):
        D._encours["attente"] = ("resume", time.time())
        assert D.preparer(suite, C.load_config()) is None, suite
        assert D.preparer("Dune", C.load_config()) is None, "la précision ne sert qu'une fois"
    D._encours["attente"] = ("resume", time.time() - 300)
    assert D.preparer("Dune", C.load_config()) is None


def test_forme_selon_le_sujet():
    f = lambda p: D._forme(p, D.type_demande(p))
    assert "Personnages" in f("résume-moi Dune") and "Personnages" in f("fais-moi le résumé du Comte de Monte-Cristo")
    for p in ("résume-moi la révolution française", "résume l'article https://exemple.fr", "résume ce document"):
        assert "Points clés" in f(p).replace("points", "Points") and "Personnages" not in f(p), p
    assert "Personnages" in f("c'est quoi l'histoire de Harry Potter") and "Dates clés" in f("c'est quoi l'histoire de la tour Eiffel")
    assert "Dates clés (seulement" in f("raconte-moi l'histoire du Petit Chaperon rouge") and "Personnages" in f("de quoi parle le film Inception")
    assert "Objet" in f("écris-moi une lettre de résiliation") and "Repères" in f("parle-moi du Portugal")
    assert "Dates clés" in f("raconte-moi la vie de Napoléon") and "| Critère |" in f("compare le café et le thé")


def test_pas_de_controle_sur_un_texte():
    """« La lettre est envoyée », « J'ai ouvert » dans un texte à lire ne sont pas des actions de Jarvis."""
    c, faux = coeur()
    faux.recus.clear()
    faux.reponses = ["Voici ta lettre, prête à partir.\n---\n# Lettre\nLe mail est envoyé. J'ai ouvert le dossier. C'est fait.", "NON"]
    out = c.ask("écris-moi une lettre de réclamation pour mon assurance")
    assert out == "Voici ta lettre, prête à partir." and len(faux.recus) == 1
    assert "J'ai ouvert le dossier" in A._etat["items"][-1]["donnees"]["md"]


def test_modifier_le_document():
    c, faux = coeur()
    faux.reponses = [DIT + "\n---\n" + DOC]
    c.ask("résume-moi Dune")
    ancien = A._etat["items"][-1]["ident"]
    faux.recus.clear()
    faux.reponses = ["Voilà les vers.\n---\n## Les vers des sables\nIls gardent l'épice."]
    out = c.ask("ajoute une partie sur les vers des sables")
    it = A._etat["items"][-1]
    assert out == "Voilà les vers." and it["ident"] != ancien and it["donnees"]["version"] == 2
    md = it["donnees"]["md"]
    assert "sa mère" in md and md.index("Les vers des sables") < md.index("> À retenir"), md
    assert DOC in faux.recus[0]["messages"][-1]["content"], "le document affiché est joint"
    assert A.trouver(ancien)["donnees"]["md"] == DOC, "la version d'avant reste dans l'historique"
    faux.reponses = ["Plus court.\n---\n# Dune\nUn désert, une épice, un messie."]
    c.ask("raccourcis-le")
    assert A._etat["items"][-1]["donnees"]["md"].endswith("un messie.") and A._etat["items"][-1]["donnees"]["version"] == 3
    A._etat["items"][-1]["donnees"]["md"] = "# Long\n" + "Une phrase assez longue pour compter dans la fenêtre. " * 130
    long, vraie = A._etat["items"][-1]["ident"], c.brain._window
    for fenetre in (8192, 16384):                   # petite fenêtre, long document : les outils laissent leur place au texte
        faux.recus.clear()
        A._ecouter_page({"ident": long})
        A._etat["touche_a"] = time.time()
        c.brain._window = lambda model=None, n=fenetre: n
        faux.reponses = ["Voilà.\n---\n# Long\nTexte."]
        try:
            c.ask("traduis le document en anglais")
        finally:
            c.brain._window = vraie
        assert (faux.recus[0]["tools"] == []) == (fenetre == 8192) and faux.recus[0]["options"]["num_predict"] > 2400, (fenetre, faux.recus[0]["options"])
        assert faux.recus[0]["messages"][-1]["content"].count("Une phrase assez longue") == 130, "rien n'est coupé au milieu"
    A._etat["page"] = {}
    s = D.Seance("continue le document", "", ("suite", ""), {"ident": "x", "titre": "T", "donnees": {"md": "# T\ndébut\n" + "a\n" * 4000 + "la fin"}})
    assert "la fin" in s.demande("continue le document") and len(s.demande("x")) < 7000 * D._ampleur()
    s = D.Seance("traduis-le en anglais", "", ("traduire", "anglais"), {"ident": "x", "titre": "T", "donnees": {"md": "# T\n" + "mot " * 5000}})
    s.demande("traduis-le en anglais")
    assert s.partiel and s.joint < 9100 * D._ampleur()
    D._encours["seance"] = s
    s.joint = 15000
    assert 6000 < D.jetons(16384) < 7000 and D.jetons(8192) == 3276, "un long document réécrit peut ressortir en entier"
    D._encours["seance"] = None
    assert D.jetons(16384) == 2800
    for p, g in (("refais-le en tableau", "tableau"), ("traduis-le en anglais", "traduire"), ("fais plus court", "raccourcir"),
                 ("continue le document", "suite"), ("ajoute du lait à ma liste", ""), ("ajoute une partie de tennis à mon agenda", ""),
                 ("agrandis la photo", ""), ("corrige le bug du site", ""),
                 ("mets la musique en pause", ""), ("mets le PC en veille", ""), ("corrige la dictée de ma fille", ""), ("fais les jeux avec les enfants", ""),
                 ("réécris-le pour un enfant", "forme"), ("mets-le en liste", "forme"), ("corrige-le", "corriger"), ("rends-le plus simple", "simplifier"),
                 ("refais-le plus joli", "forme"), ("simplifie-le", "simplifier"), ("développe-le", "allonger"),
                 ("tu peux le raccourcir", "raccourcir"), ("j'aimerais que tu rajoutes une section sur son enfance", "ajouter"), ("tu peux me le traduire en anglais", "traduire"),
                 ("reformule le deuxième paragraphe", "passage"), ("développe la partie sur l'épice", "passage"), ("fais-en un tableau", "tableau"),
                 ("fais-moi ça en tableau", "tableau"), ("fais-en une version plus longue", "allonger"), ("c'est trop long, raccourcis", "raccourcir"),
                 ("mets des puces", "forme"), ("reprends-le avec un ton plus drôle", "forme"), ("mets-le au propre", "corriger"), ("résume-moi ça en trois points", "raccourcir"),
                 ("trop long", ""), ("plus court", ""), ("en anglais", ""), ("continue", ""), ("ajoute du lait à la liste", ""), ("reprends la lecture", ""), ("change la musique", ""),
                 ("supprime le fichier", ""), ("corrige le bug du site", ""), ("agrandis l'image", "")):
        assert D.modification(p)[0] == g, (p, D.modification(p))
    A._etat["vu"], A._etat["page"] = time.time(), {"visible": True, "ident": A._etat["items"][-1]["ident"]}
    assert D.devant() and D.preparer("trop long", C.load_config()).modif[0] == "raccourcir"
    from jarvis import adresse
    assert adresse.pour_elle("trop long")[0]
    assert D.preparer("continue", C.load_config()) is None and not D.devant(), "écrit en entier : « continue » parle d'autre chose"
    assert D.preparer("et en anglais ?", C.load_config()) is None, "la conversation est passée à autre chose"
    A._etat["page"] = {}
    for p, g in (("traduis ça en anglais : bonjour à tous", ""), ("écris ça dans un fichier", ""), ("change de mode, passe en local", "")):
        assert D.modification(p, True)[0] == g, p
    for p, g in (("trop long", "raccourcir"), ("plus court", "raccourcir"), ("un peu plus détaillé", "allonger"), ("trop compliqué", "simplifier"), ("en anglais", "traduire"),
                 ("traduis en espagnol", "traduire"), ("remplace le premier exemple par un autre", "corriger"), ("mets un titre plus accrocheur", "passage"),
                 ("plus fort", ""), ("moins fort", ""), ("monte le son", ""), ("remplace le fichier par l'autre", ""), ("change de musique", ""), ("plus vite", "")):
        assert D.modification(p, True)[0] == g, ("devant", p, D.modification(p, True))


LONG = """# Dune
*Frank Herbert, 1965*

## En bref
Une famille noble arrive sur une planète de sable. Tout le monde veut l'épice.

## Personnages
- **Paul** : l'héritier.
- **Jessica** : sa mère.

## L'histoire
Paul arrive sur Arrakis avec les siens.

La trahison vient de l'intérieur, et le désert devient son refuge.

## L'épice et le pouvoir
| Qui | Quoi |
|---|---|
| Guilde | voyages |

Sans elle, plus de voyage.

> À retenir : le pouvoir a un prix."""


def test_retoucher_un_seul_passage():
    """Le modèle n'écrit que la partie dont JB parle : plus rapide, et le reste ne bouge pas d'une lettre."""
    for p, sorte, nom in (("développe la partie sur l'épice", "partie", "L'épice et le pouvoir"), ("tu peux développer un peu la partie sur l'histoire", "partie", "L'histoire"),
                          ("raccourcis l'introduction", "partie", "En bref"), ("détaille les personnages", "partie", "Personnages"), ("simplifie la troisième partie", "partie", "L'histoire"),
                          ("développe la partie sur la trahison", "partie", "L'histoire"), ("reformule le deuxième paragraphe", "paragraphe", "Paul arrive sur Arrakis avec les siens."),
                          ("reformule le dernier paragraphe", "paragraphe", "Sans elle, plus de voyage."), ("change le titre", "titre", "Dune"), ("refais le tableau", "tableau", "tableau"),
                          ("supprime la conclusion", "encadre", "encadré final"), ("enlève la partie sur les personnages", "partie", "Personnages")):
        c = D.cible(p, LONG)
        assert c and (c["sorte"], c["nom"]) == (sorte, nom), (p, c)
    for p in ("raccourcis-le", "corrige le premier exemple", "réécris la partie sur les dragons", "développe la septième partie", "traduis-le en anglais"):
        assert D.cible(p, LONG) is None, p
    c = D.cible("développe la partie sur l'histoire", LONG)
    avant, apres = LONG.split("## L'histoire")[0], LONG[LONG.index("## L'épice"):]
    for neuf in ("## L'histoire\nTout commence.\n\nTout finit.", "### L'histoire\nTout commence.\n\nTout finit.", "Tout commence.\n\nTout finit.",
                 avant + "## L'histoire\nTout commence.\n\nTout finit.\n\n" + apres):     # il a tout réécrit : on ne prend que sa partie
        assert D.raccorder(LONG, c, neuf) == avant + "## L'histoire\nTout commence.\n\nTout finit.\n\n" + apres, neuf[:40]
    assert D.raccorder(LONG, D.cible("change le titre", LONG), "# Les sables").startswith("# Les sables\n*Frank Herbert")
    assert D.raccorder(LONG, D.cible("reformule la conclusion", LONG), "À retenir : tout se paie.").endswith("plus de voyage.\n\n> À retenir : tout se paie.")
    c, faux = coeur()
    A.montrer("document", "Dune", {"md": LONG, "question": "résume-moi Dune", "type": "resume", "vivant": False}, ident="passage-1")
    A._etat["vu"] = time.time()
    A._ecouter_page({"visible": True, "ident": "passage-1"})
    faux.recus.clear()
    faux.reponses = ["J'ai détaillé la trahison.\n---\n## L'histoire\nTout commence sur Caladan.\n\nUn médecin trahit."]
    assert c.ask("développe la partie sur l'histoire") == "J'ai détaillé la trahison."
    demande = faux.recus[0]["messages"][-1]["content"]
    assert "seulement la partie « L'histoire »" in demande and LONG in demande and faux.recus[0]["options"]["num_predict"] <= 2800
    it = A._etat["items"][-1]
    assert it["donnees"]["md"] == avant + "## L'histoire\nTout commence sur Caladan.\n\nUn médecin trahit.\n\n" + apres and it["donnees"]["version"] == 2
    # « enlève la partie… » : sans modèle du tout
    A._ecouter_page({"visible": True, "ident": it["ident"]})
    faux.recus.clear()
    assert "Personnages" in c.ask("enlève la partie sur les personnages") and not faux.recus
    assert "## Personnages" not in A._etat["items"][-1]["donnees"]["md"] and "Un médecin trahit." in A._etat["items"][-1]["donnees"]["md"]
    A._etat["page"] = {}


def test_cartes_de_reponse():
    c, faux = coeur()
    faux.reponses = ["La tour Eiffel mesure 330 mètres avec ses antennes."]
    time.sleep(0.1)
    n = len(A._etat["items"])
    assert c.ask("quelle est la hauteur de la tour Eiffel ?").startswith("La tour")
    it = A._etat["items"][-1]
    assert len(A._etat["items"]) in (n + 1, A.GARDER) and it["genre"] == "reponse" and it["donnees"]["cle"] == "330 mètres"
    assert c.ask("combien font 17 fois 23 ?") == "Ça fait 391." and A._etat["items"][-1]["donnees"]["cle"] == "391"     # sans modèle
    for q, r in (("bonjour", "Bonjour JB."), ("tu es là ?", "Oui, je suis là."), ("comment ça va ?", "Très bien, merci."),
                 ("quel est le prix du pétrole ?", "Je n'ai pas trouvé."), ("tu m'entends ?", "Oui.")):
        assert rendu.carte(q, r, []) is None, q
    assert rendu.carte("quel est le volume ?", "Le volume est à 30 %.", [{"outil": "volume", "ok": True}]) is None
    for q, r, k in (("Qui a peint la Joconde ?", "C'est Léonard de Vinci, vers 1503.", "Léonard de Vinci"),
                    ("Quand est né Victor Hugo ?", "Il est né le 26 février 1802 à Besançon.", "26 février 1802"),
                    ("Quelle est la capitale du Pérou ?", "Lima.", "Lima"), ("Où est le Kilimandjaro ?", "Il est en Tanzanie.", "Tanzanie"),
                    ("C'est quoi un quasar ?", "Le noyau très lumineux d'une galaxie.", "")):
        d = rendu.carte(q, r, [])
        assert d and d["cle"] == k and (not k or k in r), (q, d)


def test_reglage_et_outils():
    t = time.time() - 1
    q, r = "Quelle est la capitale du Pérou ?", "La capitale du Pérou est Lima."
    A._etat["montre_a"] = 0.0
    assert not rendu.auto(q, r, t, [], {"artefacts": {"reponses": "jamais"}})
    assert not rendu.auto(q, r, t, [], {"artefacts": {"reponses": "documents"}})
    assert not rendu.auto(q, r, t, [], {}, ecran=False), "voix coupée : l'encadré de lecture suffit"
    assert D.preparer("résume-moi Dune", {"artefacts": {"reponses": "jamais"}}) is None
    from jarvis.telegram import TelegramBot
    assert D.preparer("résume-moi Dune", {}, type("C", (), {"sans_ecran": TelegramBot.sans_ecran})()) is None
    # une recherche a ouvert ses liens : ils sont enrichis, pas remplacés ; une fiche d'outil n'est pas touchée
    A.montrer("liens", "Pérou", {"items": [{"titre": "x", "url": "https://x.fr"}]}, ident="liens-essai")
    assert rendu.auto(q, r, t, [{"outil": "chercher_web", "ok": True}], {})
    assert A._etat["items"][-1]["genre"] == "liens" and A._etat["items"][-1]["donnees"]["reponse"] == r
    A.montrer("meteo", "Météo", {}, ident="meteo-essai")
    assert not rendu.auto(q, r, time.time() - 1, [], {}) and A._etat["items"][-1]["genre"] == "meteo"
    from jarvis.tools import execute
    from jarvis.tools.registry import runtime
    assert "ne s'ouvre que pour" in execute("encadre", {"action": "reponses", "valeur": "documents"})
    assert D.reglage(runtime.config) == "documents"
    execute("encadre", {"action": "reponses", "valeur": "auto"})


def _dire(phrase):
    o = direct.match(phrase, C.load_config(), shortcuts={})
    return (o.args.get("action", o.kind), o.args.get("valeur", "")) if o and o.kind.startswith("encadre") else None


def test_ordres_a_la_voix():
    A._etat["page"], A._etat["touche_a"], A._etat["montre_a"] = {}, 0.0, 0.0
    assert _dire("ferme l'encadré") == ("fermer", "") and _dire("agrandis l'encadré") == ("agrandir", "plus")
    for p in ("ferme-le", "descends", "mets-le à gauche", "copie-le", "en plein écran", "mets en plein écran", "le précédent", "texte plus gros"):
        assert _dire(p) is None, p                  # rien d'affiché : ces phrases gardent leur sens habituel
    A.montrer("document", "Dune", {"md": DOC, "question": "résume-moi Dune", "type": "resume"}, ident="voix-0")
    A.montrer("document", "Dune", {"md": DOC, "question": "résume-moi Dune", "type": "resume"}, ident="voix-1")
    A._etat["vu"] = time.time()
    A._ecouter_page({"visible": True, "ident": "voix-1", "deborde": True, "agrandi": True})
    for p, attendu in {
        "réduis l'encadré": ("agrandir", "moins"), "mets-le en plein écran": ("agrandir", "plein"), "mets-le à gauche": ("caler", "gauche"),
        "mets-le à droite": ("caler", "droite"), "ferme-le": ("fermer", ""), "remontre-le": ("montrer", ""), "le précédent": ("precedent", ""),
        "enregistre-le en PDF": ("enregistrer", "pdf"), "enregistre-le en Word": ("enregistrer", "docx"), "copie-le": ("copier", ""),
        "imprime-le": ("imprimer", ""), "écris plus gros": ("zoom", "1"), "descends": ("defiler", "bas"), "remonte": ("defiler", "haut"),
        "tout en bas": ("defiler", "fin"), "quitte le plein écran": ("agrandir", "retablir"), "lis-le-moi": ("encadre_lire", ""),
        "agrandis un peu": ("agrandir", "plus"), "décale-le un peu à droite": ("caler", "droite"), "dégage-le": ("fermer", ""), "c'est écrit trop petit": ("zoom", "1"),
        "agrandis le texte": ("zoom", "1"), "laisse-le affiché": ("epingler", "oui"), "fond blanc": ("theme", "clair"), "copie tout": ("copier", ""), "document précédent": ("precedent", ""),
        "fais-en un PDF": ("enregistrer", "pdf"), "enregistre-le en Word sur mon bureau": ("enregistrer", "docx bureau"), "enregistre ça dans mes téléchargements": ("enregistrer", "pdf telechargements"),
        "rouvre le dernier document": ("montrer", ""), "montre-moi le résumé de Dune": ("retrouver", "le resume de dune"),
        "arrête d'ouvrir des encadrés": ("reponses", "jamais"), "remets les encadrés": ("reponses", "auto")}.items():
        A._etat["vu"] = time.time()                 # la page redit qu'elle est là toutes les secondes
        assert _dire(p) == attendu, (p, _dire(p))
    lu = direct.match("lis-le-moi", C.load_config(), shortcuts={}).reply
    assert "Paul : l'héritier." in lu and not re.search(r"[#*>|]", lu)
    for p in ("baisse le volume", "ouvre Chrome", "mets en pause", "quelle heure est-il", "ferme Chrome", "raccourcis-le", "suivant", "ferme la fenêtre", "zoome", "appelle la banque",
              "montre-moi le résumé de Germinal", "montre-moi le dernier document"):
        assert _dire(p) is None, p
    A._ecouter_page({"survol": True})                                  # la souris est dessus : c'est de lui qu'on parle
    assert _dire("ferme la fenêtre") == ("fermer", "") and _dire("zoome") == ("zoom", "1") and _dire("dézoome") == ("zoom", "-1")
    A._ecouter_page({"survol": False, "agrandi": False})
    A._etat["montre_a"] = A._etat["touche_a"] = time.time() - 100      # il fait autre chose : la sélection, la vidéo de devant
    for p in ("copie ça", "mets en plein écran", "quitte le plein écran", "enregistre"):
        assert _dire(p) is None, p
    assert _dire("copie le document affiché") == ("copier", "") and _dire("descends") == ("defiler", "bas")
    # « reviens à la version d'avant » : celle du document retouché ; sinon, la mise à jour de Jarvis (services)
    avant = ("reviens à la version d'avant", "remets l'ancienne version", "annule la modification", "remets-le comme avant", "c'était mieux avant")
    assert not any((_dire(p) or ("",))[0] == "precedent" for p in avant), "pas de retouche : rien à reprendre ici"
    A.montrer("document", "Dune, court", {"md": "# Dune\nCourt.", "type": "resume", "version": 2, "parent": "voix-0"}, ident="voix-2")
    A._ecouter_page({"visible": True, "ident": "voix-2", "deborde": True})
    for p in avant:
        assert _dire(p) == ("precedent", "version"), (p, _dire(p))
    from jarvis.tools import TOOLS
    assert TOOLS["encadre"].func(action="precedent", valeur="version") == "Voilà la version d'avant."
    assert A._etat["cmds"][-1]["nom"] == "montrer" and A._etat["cmds"][-1]["donnees"] == {"ident": "voix-0"}
    A.retirer("voix-0")                                                # sortie de la mémoire vive : reprise sur le disque
    assert "version d'avant" in TOOLS["encadre"].func(action="precedent", valeur="version") and A._etat["items"][-1]["ident"] == "voix-0"
    A._etat["montre_a"] = A._etat["touche_a"] = time.time() - 900      # affiché depuis un quart d'heure, souris ailleurs
    assert (_dire("reviens à la version d'avant") or ("",))[0] != "precedent"
    assert _dire("descends") is None and _dire("descends dans l'encadré") is None
    A._etat["page"] = {}


def test_titre_et_mot_remplaces_sans_modele():
    """« Remplace Paul par Jean » et « change le titre en… » : faits tout de suite, le texte n'est pas réécrit par le modèle."""
    A.montrer("document", "Dune", {"md": DOC, "question": "résume-moi Dune", "type": "resume", "vivant": False}, ident="mot-1")
    A._etat["vu"] = time.time()
    A._ecouter_page({"visible": True, "ident": "mot-1"})
    assert _dire("remplace Paul par Jean") == ("remplacer", "Paul => Jean") and _dire("remplace Marie par Jean") is None, "absent : le modèle verra"
    assert _dire("Remplace « famille noble » par « grande famille » partout.") == ("remplacer", "famille noble => grande famille")
    assert _dire("change le titre en Les sables d'Arrakis.") == ("titre", "Les sables d'Arrakis") and _dire("appelle-le Mon résumé") == ("titre", "Mon résumé")
    A.maj("mot-1", {"md": DOC + "\nLa conclusion."})
    for p in ("remplace la conclusion par un résumé", "appelle-le demain", "remplace le fichier par l'autre", "appelle Paul", "appelle maman", "change de musique"):
        assert _dire(p) is None, p
    A.maj("mot-1", {"md": DOC})
    from jarvis.tools import TOOLS
    f = TOOLS["encadre"].func
    assert f(action="remplacer", valeur="paul => Jean") == "C'est remplacé."
    it = A._etat["items"][-1]
    assert it["donnees"]["md"] == DOC.replace("Paul", "Jean") and it["donnees"]["version"] == 2 and it["donnees"]["parent"] == "mot-1"
    assert A.trouver("mot-1")["donnees"]["md"] == DOC
    A._ecouter_page({"ident": it["ident"]})
    assert f(action="titre", valeur="les sables d'Arrakis") == "C'est renommé : Les sables d'Arrakis."
    assert it["donnees"]["md"].startswith("# Les sables d'Arrakis\n") and it["titre"] == "Les sables d'Arrakis" and "sa mère" in it["donnees"]["md"]
    assert "pas" in f(action="remplacer", valeur="dragon => lion")
    A._etat["page"] = {}


def test_commandes_vers_la_page():
    from jarvis.tools import execute
    url = A._serveur()
    base, jeton = url.split("/?t=")
    lire = lambda q: json.loads(urllib.request.urlopen(f"{base}/etat?t={jeton}&{q}", timeout=5).read())
    d = lire("apres=0")
    assert d["items"] and "cmds" in d and d["prefs"]["theme"] == "sombre"
    execute("encadre", {"action": "caler", "valeur": "gauche"})
    e = lire(f"apres={d['seq']}&pl={d['pl']}&c={d['c']}&d=1")
    assert [(c["nom"], c["donnees"]) for c in e["cmds"]] == [("caler", {"cote": "gauche"})]
    A.maj(d["items"][-1]["ident"], {"x": 1})
    f = lire(f"apres={d['seq']}&d=1")               # seul l'artefact qui a changé est renvoyé en entier
    assert sum("genre" in x for x in f["items"]) == 1 and len(f["items"]) == len(d["items"])
    assert urllib.request.urlopen(f"{base}/historique?t={jeton}", timeout=5).status == 200
    try:
        urllib.request.urlopen(f"{base}/historique?t=faux", timeout=5)
        raise AssertionError("jeton non vérifié")
    except urllib.error.HTTPError as err:
        assert err.code == 403


def test_place_retenue():
    A.noter(pos=None, doc=None, petit=None)
    A.ancre = lambda: (1500, 700, 200, 200)
    try:
        p, d = A.place(300), A.place(0, "doc")
        assert p["w"] == A.LARGEUR and p["y"] + p["h"] <= 700 and "pos" not in p
        assert d["w"] >= 520 and d["h"] > 500 and d["y"] >= 0 and d["y"] + d["h"] <= 700, d
        A.action("fenetre", {"pos": [120, 80], "l": 900, "h": 640, "profil": "doc"})
        d2 = A.place(0, "doc")
        assert d2["pos"] == [120, 80] and (d2["w"], d2["h"]) == (900, 640)
        assert A.place(300)["pos"] == [120, 80] and A.place(300)["w"] == A.LARGEUR      # déplacée : plus jamais collée à la forme
        A._memo_cache.update(f=None)                # relancé : relu du disque
        assert A.place(0, "doc")["w"] == 900
        A.action("fenetre", {"libre": True})
        assert "pos" not in A.place(300) and A.place(0, "doc")["w"] == 900
        A.action("prefs", {"theme": "clair", "zoom": 1.3})
        assert A.preferences()["theme"] == "clair" and A.preferences()["zoom"] == 1.3
    finally:
        A.ancre = None
        A.noter(pos=None, doc=None, petit=None, theme=None, zoom=None)


def test_place_d_avant_reprise():
    """La place que JB avait donnée à l'encadré avant la 0.45 (apercu_place.json) n'est pas perdue."""
    vieux, garde = C.DATA / "apercu_place.json", dict(A._memo_cache)
    vieux.write_text(json.dumps({"x": 900, "y": 120, "w": 520, "h": 400}), encoding="utf-8")
    f = C.DATA / "artefacts" / "fenetre.json"
    texte = f.read_text(encoding="utf-8") if f.exists() else None
    f.unlink(missing_ok=True)
    A._memo_cache.update(f=None, d=None)
    try:
        assert A.memo()["pos"] == [900, 120] and A.place(200)["w"] == 520 and A.place(200)["pos"] == [900, 120]
        A.noter(pos=None)                           # « remets-le à sa place » : oubliée pour de bon
        A._memo_cache.update(f=None, d=None)
        assert "pos" not in A.memo()
    finally:
        vieux.unlink(missing_ok=True)
        f.unlink(missing_ok=True)
        if texte is not None:
            f.write_text(texte, encoding="utf-8")
        A._memo_cache.update(garde)


def test_geometrie_de_la_fenetre():
    r, mini = (100, 100, 500, 400), (320, 180)
    assert apercu.tirer("deplacer", r, 10, -5, mini) == (110, 95, 510, 395)
    assert apercu.tirer("se", r, 50, 60, mini) == (100, 100, 550, 460)
    assert apercu.tirer("no", r, 900, 900, mini) == (180, 220, 500, 400), "taille minimale, le coin opposé ne bouge pas"
    assert apercu.tirer("o", r, -40, 99, mini) == (60, 100, 500, 400) and apercu.tirer("n", r, 99, -20, mini) == (100, 80, 500, 400)
    un = {"tout": (0, 0, 1920, 1080), "utile": (0, 0, 1920, 1040), "dpi": 96}
    deux = {"tout": (1920, 0, 4480, 1440), "utile": (1920, 0, 4480, 1400), "dpi": 144}
    assert apercu.remettre((5000, 200, 5600, 900), [un, deux]) == (3880, 200, 4480, 900)
    assert apercu.remettre((5000, 200, 5600, 900), [un]) == (1320, 200, 1920, 900), "écran débranché : ramenée sur celui qui reste"
    assert apercu.remettre((-50, -50, 3000, 3000), [un]) == (0, 0, 1920, 1040)
    assert apercu.aimant(2, 500, [un, deux]) == ("gauche", (0, 0, 960, 1040))
    assert apercu.aimant(900, 0, [un])[0] == "agrandi" and apercu.aimant(3, 3, [un]) == ("quart", (0, 0, 960, 520))
    assert apercu.aimant(1918, 500, [un, deux]) is None, "bord partagé par deux écrans : la souris passe"
    assert apercu.aimant(1918, 500, [un])[0] == "droite" and apercu.aimant(800, 500, [un]) is None
    g = apercu.sous_la_souris((600, 400), 960, 10, (0, 0, 1920, 1040), 20)
    assert g[0] <= 960 <= g[2] and g[2] - g[0] == 600 and g[1] <= 10 <= g[3]


def test_suivre_la_souris():
    """La boucle qui déplace la fenêtre, avec une souris simulée : relâchée, clic trop court, état caché par Windows."""
    def cadre(positions, etats):
        c = object.__new__(apercu.Cadre)
        c.r, c.notes, c._prise, c._lachee, c.etat, c.avant, c.profil, c.tenu, c.k = [100, 100, 500, 400], [], threading.Lock(), 0, "normal", None, "doc", False, 0
        ecran = {"tout": (0, 0, 1920, 1080), "utile": (0, 0, 1920, 1040), "dpi": 96}
        c.rect, c.ecrans, c.echelle, c.arrondir, c.noter = lambda: tuple(c.r), lambda: [ecran], lambda: 1.0, lambda: None, c.notes.append
        c.poser = lambda r: c.r.__setitem__(slice(None), [int(v) for v in r])
        def souris():
            c.k = min(c.k + 1, len(positions) - 1)
            return positions[c.k]
        c.souris = souris
        c.appuyee = lambda: etats(c)
        return c
    pas = [(200, 110)] * 3 + [(200 + 10 * i, 110 + 5 * i) for i in range(1, 11)]
    c = cadre(pas, lambda c: c.k < 12)
    assert c.saisir("deplacer", 1, 0) == "normal" and c.r[:2] == [200, 150] and c.notes[-1]["pos"] == [200, 150] and "l" not in c.notes[-1]
    c = cadre(pas, lambda c: c.k < 12)
    c.saisir("se", 1, 0)
    assert c.r == [100, 100, 600, 450] and (c.notes[-1]["l"], c.notes[-1]["h"], c.notes[-1]["profil"]) == (500, 350, "doc") and c.tenu
    c = cadre([(200, 110)] * 3, lambda c: False)
    c._lachee = 1                                   # le bouton est déjà relâché quand l'ordre arrive : rien ne bouge
    assert c.saisir("deplacer", 1, 0) == "normal" and c.r == [100, 100, 500, 400] and not c.notes
    c = cadre(pas, lambda c: False)                 # Windows cache la souris (programme administrateur devant) : la page dit quand c'est fini
    threading.Timer(0.3, lambda: c.lacher(7)).start()
    c.saisir("deplacer", 7, 0.001)
    assert c.r[:2] == [200, 150]


def test_historique_sur_disque():
    from jarvis.artefacts_voix import retrouver
    for f in (C.DATA / "artefacts").glob("*_*.json"):
        f.unlink()
    now = time.time()
    for i, (t, q, titre, genre) in enumerate([(now - 86400, "résume-moi le livre Dune", "Dune", "document"), (now, "résume-moi 1984", "1984", "document"),
                                              (now - 3 * 86400, "compare le café et le thé", "Café ou thé", "document"),
                                              (now - 86400, "capitale du Pérou", "Capitale du Pérou", "reponse")]):
        A.retenir({"genre": genre, "titre": titre, "sous_titre": "", "ident": f"h{i}", "t": t, "heure": "10:00",
                   "donnees": {"md": "# x", "question": q, "type": "resume" if "résume" in q else "comparaison"}})
    assert retrouver("remontre-moi le résumé du livre d'hier")["titre"] == "Dune"
    assert retrouver("la comparaison du café")["titre"] == "Café ou thé" and retrouver("le résumé")["titre"] == "1984"
    assert retrouver("la facture du garage") is None and retrouver("le dossier Dune") is None
    A.retenir({"genre": "document", "titre": "Arrakis", "ident": "h9", "t": now - 5, "donnees": {"md": "Les vers des sables dorment.", "question": "?"}})
    assert retrouver("le document qui parlait des vers des sables")["titre"] == "Arrakis"
    assert _dire("remontre-moi le résumé du livre d'hier")[0] == "retrouver" and _dire("rouvre la facture du garage") is None
    A._etat["items"].clear()
    assert A.remontrer(retrouver("le livre d'hier")["cle"])["titre"] == "Dune" and A._etat["items"][-1]["titre"] == "Dune"
    assert A.remontrer("../../config.yaml") is None and A.remontrer("..\\x.json") is None
    for i in range(A.GARDER_DISQUE + 40):
        A.retenir({"genre": "reponse" if i % 2 else "document", "titre": f"n{i}", "ident": f"n{i}", "t": now + i, "donnees": {"md": "x"}})
    reste = list((C.DATA / "artefacts").glob("*_*.json"))
    assert len(reste) <= A.GARDER_DISQUE and sum("_reponse_" in f.name for f in reste) <= 60


def test_enregistrer():
    md = DOC + "\n\n| Critère | A | B |\n|---|---:|---|\n| Prix | 12 € | <b>&</b> |\n\n1. **Un**\n2. Deux\n\n- [x] fait\n- [ ] à faire\n\n```python\nif a < 1:\n    pass\n```"
    it = {"genre": "document", "titre": 'A ou B ? <Dune> / "1"', "ident": "e", "donnees": {"md": md}}
    r = E.enregistrer(it, "word")
    p = Path(r["chemin"])
    assert r["ok"] and p.suffix == ".docx" and p.parent == E.DOSSIER and not re.search(r'[<>:"/\\|?*]', p.name)
    import xml.dom.minidom as X
    with zipfile.ZipFile(p) as z:
        for n in z.namelist():
            X.parseString(z.read(n))                # du XML bien formé, partout
        t = z.read("word/document.xml").decode()
    assert "<w:tbl>" in t and 'w:val="Titre1"' in t and "&lt;b&gt;&amp;&lt;/b&gt;" in t and "☑" in t and "    pass" in t
    assert E.enregistrer(it, "docx")["chemin"] != r["chemin"], "jamais par-dessus un fichier"
    assert Path(E.enregistrer(it, "md")["chemin"]).read_text(encoding="utf-8").startswith("# Dune")
    texte, html = E.texte_simple(md), E.html_simple(md)
    assert not re.search(r"[*#`]", texte.split("if a")[0]) and "Critère\tA\tB" in texte and "[x] fait" in texte and "1. Un" in texte and "    pass" in texte
    assert "<b>Un</b>" in html and "&lt;b&gt;&amp;&lt;/b&gt;" in html and "<h1>Dune</h1>" in html and "javascript" not in E.html_simple("[x](javascript:alert(1))")
    f = E.format_html("<p>é</p>")
    a, b = (int(re.search(rf"{n}:(\d+)".encode(), f).group(1)) for n in ("StartFragment", "EndFragment"))
    assert f[a:b].decode() == "<p>é</p>" and f[int(re.search(rb"StartHTML:(\d+)", f).group(1)):].startswith(b"<html>")
    recette = {"genre": "recette", "titre": "Crêpes", "ident": "r", "donnees": {"ingredients": [{"nom": "lait", "quantite": "50 cl"}], "etapes": ["Mélange."]}}
    assert "- [ ] lait : 50 cl" in A.en_markdown(recette) and "1. Mélange." in A.en_markdown(recette)
    assert not E.enregistrer({"genre": "meteo", "titre": "x", "donnees": {}}, "pdf")["ok"]
    from jarvis import hud
    if hud.find_browser():
        r = E.enregistrer(it, "pdf")
        assert r["ok"] and Path(r["chemin"]).read_bytes()[:4] == b"%PDF", r


def test_enregistrer_ailleurs():
    garde, E.DOSSIER = E.DOSSIER, None
    try:
        for dit, ou in (("bureau", "sur le bureau"), ("telechargements", "dans Téléchargements")):
            d, mots = E._lieu(dit)
            assert mots == ou and d.name.lower() in ("desktop", "bureau", "downloads", "téléchargements"), d
        assert E._lieu("")[0].name == "Jarvis" and E._lieu("ailleurs")[1] == "dans Documents, dossier Jarvis"
    finally:
        E.DOSSIER = garde


def test_repli_sans_webview2():
    """L'encadré s'arrête aussitôt lancé (WebView2 absent) : la page s'ouvre dans Edge, et plus jamais dans le vide."""
    try:
        import webview  # noqa: F401
    except ImportError:
        return print("   (pywebview absent : non essayé)")
    ouvertes, vrais = [], (A._navigateur, A.subprocess.Popen, dict(A._proc), A._etat["vu"], A._etat["ouverte_a"])
    A._navigateur = lambda url: ouvertes.append(url) or "affichée"
    A.subprocess.Popen = lambda cmd, **k: vrais[1]([sys.executable, "-c", "raise SystemExit(1)"])
    A._proc.update(p=None, sans=False)
    A._etat.update(vu=0.0, ouverte_a=0.0, montre_a=time.time())
    try:
        assert A._fenetre(essai=True) == "affichée"
        fin = time.time() + 10
        while not ouvertes and time.time() < fin:
            time.sleep(0.05)
        assert len(ouvertes) == 1 and A._proc["sans"]
        assert A._fenetre(essai=True) == "affichée" and len(ouvertes) == 2      # la suivante : directement
        assert A._fenetre(cachee=True, essai=True) == "non ouverte" and len(ouvertes) == 2
    finally:
        A._navigateur, A.subprocess.Popen = vrais[:2]
        A._proc.clear(); A._proc.update(vrais[2])
        A._etat.update(vu=vrais[3], ouverte_a=vrais[4])


def test_fenetre_arguments_reels():
    """apercu.main avec le vrai pywebview (sans l'ouvrir) : arguments acceptés, adresse et jeton, place demandée au serveur."""
    try:
        import inspect
        import webview
    except ImportError:
        return print("   (pywebview absent : non essayé)")
    signature, vus = inspect.signature(webview.create_window), {}

    class Evenement:
        def __iadd__(self, f):
            vus.setdefault("suivis", []).append(f)
            return self

    class Fenetre:
        events = type("E", (), {"shown": Evenement(), "loaded": Evenement(), "before_show": Evenement()})()
        resize = lambda self, *a: vus.update(resize=a)
        move = lambda self, *a: vus.update(move=a)
        show = hide = toggle_fullscreen = lambda self, *a: None
    creer, demarrer = webview.create_window, webview.start
    webview.create_window = lambda *a, **k: (signature.bind(*a, **k), vus.update(a=a, k=k), Fenetre())[-1]
    webview.start = lambda *a, **k: vus.update(start=k)
    try:
        apercu.main(A._serveur(), 0, "cachee=1790000000000")
    finally:
        webview.create_window, webview.start = creer, demarrer
    assert vus["k"]["frameless"] and vus["k"]["hidden"] and not vus["k"]["focus"] and vus["a"][1].endswith("#cachee=1790000000000")
    api = vus["k"]["js_api"]
    assert len(vus["suivis"]) == 3                  # avant de se montrer (sans prendre le clavier), montrée, page chargée
    if sys.platform != "win32":
        for f in vus["suivis"]:
            f()
    api.taille(0, "doc", "x")
    if sys.platform != "win32":                     # sans la fenêtre de Windows : repli propre, rien ne plante
        assert vus["resize"][0] >= 520 and api.saisir("se") == api.agrandir() == api.caler("place") == "normal"
        api.montrer(), api.fermer(), api.clavier()
    for m in ("taille", "montrer", "fermer", "saisir", "lacher", "agrandir", "caler", "clavier"):
        assert f"api().{m}(" in A.PAGE.read_text(encoding="utf-8"), m


def _node():
    n = shutil.which("node")
    if not n:
        return None
    env = {**os.environ, "NODE_PATH": os.environ.get("NODE_PATH") or subprocess.run([shutil.which("npm") or "npm", "root", "-g"], capture_output=True, text=True).stdout.strip()}
    ok = subprocess.run([n, "-e", "require('playwright')"], env=env, capture_output=True).returncode == 0
    return (n, env) if ok else None


def test_page_rien_ne_s_injecte():
    """Une page web lue par Jarvis ne peut pas faire exécuter du code par l'encadré ; les formes attendues sont là."""
    outil = _node()
    if outil is None:
        return print("   (sans Playwright : page non essayée ici)")
    mauvais = ('# <img src=x onerror="window.PIRATE=1">\n*<svg onload=window.PIRATE=2>*\n<script>window.PIRATE=3</script>\n'
               '[clic](javascript:window.PIRATE=4) `</code><img src=x onerror=window.PIRATE=5>` [ok](https://x.fr/"onmouseover="window.PIRATE=6)\n'
               '| <img src=x onerror=window.PIRATE=7> | b |\n|---|---|\n| 1 | <iframe src="javascript:window.parent.PIRATE=8"></iframe> |\n\n```<img src=x onerror=window.PIRATE=9>\n</code></pre><script>window.PIRATE=10</script>\n```\n')
    chrono = "# Dates\n- **1957** : Spoutnik.\n- **1961** : Gagarine.\n- **21 juillet 1969** : la Lune.\n\n## Personnages\n- **Paul** : héros\n- **Jessica** : mère\n\n1. **Un** : a\n2. **Deux** : b\n"
    f = TMP / "page.html"
    f.write_text(A.page_autonome([{"genre": "document", "titre": "<img src=x onerror=window.PIRATE=11>", "ident": "a", "donnees": {"md": mauvais}},
                                  {"genre": "reponse", "titre": "x", "ident": "b", "donnees": {"question": "<script>window.PIRATE=12</script>", "texte": "<img src=x onerror=window.PIRATE=13>", "cle": "<b>"}},
                                  {"genre": "document", "titre": "Dates", "ident": "c", "donnees": {"md": chrono}}]), encoding="utf-8")
    js = TMP / "page.js"
    js.write_text("""const {chromium}=require('playwright');(async()=>{let b;try{b=await chromium.launch()}catch(e){console.log(JSON.stringify({absent:String(e)}));return}
const p=await b.newPage({viewport:{width:360,height:600}});
const err=[];p.on('pageerror',e=>err.push(e.message));await p.goto(process.argv[2]);const out={err};
for(const i of ['a','b','c']){await p.evaluate(x=>aller(x),i);await p.waitForTimeout(150);
 out[i]=await p.evaluate(()=>({pirate:window.PIRATE||0,liens:[...document.querySelectorAll('#vue a[href]')].map(a=>a.getAttribute('href')),mal:document.querySelectorAll('#vue script,#vue iframe,#vue img,#vue [onmouseover],#vue svg').length,
 temps:document.querySelectorAll('.d-temps time').length,gens:document.querySelectorAll('.d-gens > div').length,etapes:document.querySelectorAll('.d-ol > li').length,large:document.getElementById('defile').scrollWidth-document.getElementById('defile').clientWidth}));}
await p.evaluate(()=>document.querySelector('.d-ol .n').click());out.coche=await p.evaluate(()=>document.querySelectorAll('.d-ol li.fait').length);
out.typo=await p.evaluate(()=>["Vers 1789, l'abbé vit au XVIIIe siècle.","Le 1er mars, `l'an 2e`"].map(x=>window.marquer(x)));
console.log(JSON.stringify(out));await b.close()})().catch(e=>{console.log(JSON.stringify({plante:String(e).slice(0,400)}));process.exit(0)})""", encoding="utf-8")
    r = subprocess.run([outil[0], str(js), f.as_uri()], env=outil[1], capture_output=True, text=True, timeout=90)
    d = json.loads(r.stdout.strip().splitlines()[-1])
    if "absent" in d:
        return print("   (navigateur absent : page non essayée ici)", d["absent"][:80])
    assert "plante" not in d, d
    assert not d["err"], d["err"]
    for i in "abc":
        assert d[i]["pirate"] == 0 and d[i]["mal"] == 0 and d[i]["large"] <= 0, (i, d[i])
        assert all(h.startswith("https://") or h.startswith("#") for h in d[i]["liens"]), d[i]["liens"]
    assert d["c"]["temps"] == 3 and d["c"]["gens"] == 2 and d["c"]["etapes"] == 2 and d["coche"] == 1, d
    assert d["typo"] == ["Vers 1789, l’abbé vit au XVIII<sup>e</sup> siècle.", "Le 1<sup>er</sup> mars, <code>l&#39;an 2e</code>"], d["typo"]


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok  {name}")
            except Exception as e:
                fails += 1
                print(f"ECHEC {name} {type(e).__name__} {str(e)[:700]}")
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"{fails} échec(s)" if fails else "TOUS LES TESTS PASSENT")
    sys.stdout.flush()
    os._exit(1 if fails else 0)
