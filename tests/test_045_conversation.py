"""Jarvis 0.45 « conversation » : effort jugé sur la phrase, réponse approfondie, consigne selon la taille du modèle, fenêtre
choisie une fois au chargement, fil de la conversation, réponses qui se disent. Faux Ollama, faux moteurs, aucun modèle.
Lancer : python tests/test_045_conversation.py"""
import contextlib
import copy
import importlib.util
import json
import os
import re
import sys
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["JARVIS_SANS_FENETRE"] = "1"
for cle in ("JARVIS_BRAVE_CLE", "JARVIS_OLLAMA_MODELE"):
    os.environ.pop(cle, None)

from jarvis import config as C  # noqa: E402

C.DATA = Path(tempfile.mkdtemp())

sys.modules["ddgs"] = None          # moteurs imités ici : la bibliothèque de recherche n'est pas essayée (test_045_web)
from jarvis import adresse, approfondi, brain, consignes, contexte, core as K, direct, effort, fil, fil_voix, gardes, local, oral, ressources, tools, voice  # noqa: E402
from jarvis.tools import extras, repondre_web as rw  # noqa: E402

extras.MEMORY_FILE = C.DATA / "memoire.json"
GRAND, MOYEN, PETIT = "gemma4:26b-a4b-it-qat", "qwen3.5:9b-q4_K_M", "huihui_ai/qwen3-abliterated:4b"
CFG = C.load_config()


# --------------------------------------------------------------------------- faux Ollama, faux moteurs, faux sites
class Poste(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"               # comme Ollama : réponse en morceaux, la connexion reste ouverte (« stop » la ferme)

    def log_message(self, *a):
        pass

    def _morceau(self, d):
        brut = (json.dumps(d) + "\n").encode() if d else b""
        self.wfile.write(f"{len(brut):X}\r\n".encode() + brut + b"\r\n")
        self.wfile.flush()

    def _rendre(self, d, code=200):
        brut = json.dumps(d).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(brut)))
        self.end_headers()
        self.wfile.write(brut)

    def do_GET(self):
        s = self.server
        if self.path == "/api/ps":
            return self._rendre({"models": s.charges})
        self._rendre({"models": [{"name": n, "size": mo * 2**20} for n, mo in s.modeles.items()], "version": "0.40"})

    def do_POST(self):
        s = self.server
        corps = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        s.corps.append((self.path, time.monotonic(), corps))
        s.charger(corps)
        if self.path != "/api/chat":
            return self._rendre({"capabilities": ["tools"], "done": True})
        if corps["options"].get("num_predict") == 1:        # préchauffage
            return self._rendre({"message": {"role": "assistant", "content": ""}, "done": True})
        rep = s.script.pop(0) if s.script else "D'accord."
        rep = rep(corps) if callable(rep) else rep
        rep = {"content": rep} if isinstance(rep, str) else dict(rep)
        if rep.get("code"):
            return self._rendre({"error": "refus"}, rep["code"])
        texte = rep.get("content", "")
        fin = {"done": True, "done_reason": "stop", "eval_count": max(1, len(texte) // 4), "eval_duration": int(max(1, len(texte) // 4) / (rep.get("debit") or 60) * 1e9),
               "prompt_eval_count": 3000, "message": {"role": "assistant", "content": ""}}
        if not corps.get("stream"):
            return self._rendre({**fin, "message": {"role": "assistant", "content": texte, **({"tool_calls": rep["appels"]} if rep.get("appels") else {})}})
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            time.sleep(rep.get("attente", 0))
            if rep.get("appels"):
                self._morceau({"message": {"role": "assistant", "content": "", "tool_calls": rep["appels"]}})
            for i in range(0, len(texte), 5):
                self._morceau({"message": {"role": "assistant", "content": texte[i:i + 5]}})
                time.sleep(rep.get("pause", 0))
            self._morceau(fin)
            self._morceau(None)
        except OSError:
            s.coupures += 1
            self.close_connection = True


class Ollama(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *a):                 # connexion coupée par « stop » : c'est ce qu'on veut
        pass

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Poste)
        self.modeles = {GRAND: 15000, MOYEN: 6300, PETIT: 2500}
        self.charges, self.recharges, self.script, self.corps, self.coupures = [], 0, [], [], 0
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def charger(self, corps):
        """Comme le vrai : un modèle déjà en mémoire à qui on demande une autre fenêtre est rechargé (34 s sur le PC de JB)."""
        nom, n = corps.get("model"), (corps.get("options") or {}).get("num_ctx")
        la = next((m for m in self.charges if m["name"] == nom), None)
        if corps.get("keep_alive") == 0:
            self.charges = [m for m in self.charges if m["name"] != nom]
        elif n and la is None:
            taille = self.modeles.get(nom, 0) * 2**20
            self.charges = self.charges + [{"name": nom, "size": taille, "size_vram": taille, "context_length": n}]
        elif n and la["context_length"] != n:
            self.recharges += 1
            la["context_length"] = n

    def neuf(self, *script):
        self.script, self.corps, self.coupures, self.recharges = list(script), [], 0, 0

    @property
    def demandes(self) -> list[dict]:
        """Les corps de /api/chat, sans les préchauffages."""
        return [c for p, _, c in list(self.corps) if p == "/api/chat" and c["options"].get("num_predict") != 1]


OLLAMA = Ollama()


def cfg(modele=GRAND, **cerveau) -> dict:
    c = copy.deepcopy(CFG)
    c["cerveau"].update(fournisseur="ollama", renfort_claude=False, profil="generaliste", intelligence="equilibre", ollama_url=f"http://127.0.0.1:{OLLAMA.server_port}", **cerveau)
    c["cerveau"]["profils"]["generaliste"] = {"modele": modele}
    c["cerveau"]["profils"]["gros"].pop("contexte", None)       # la fenêtre calculée est essayée ici, pas celle d'un réglage
    c["rappel_automatique"] = False
    c.setdefault("artefacts", {})["reponses"] = "jamais"        # texte ordinaire ; avec un document : test_approfondi_vrai_document
    return c


def coeur(modele=GRAND, **cerveau) -> K.Core:
    ressources._tailles.update(t=0.0, mo={})
    contexte.oublier()
    OLLAMA.charges = []
    c = K.Core(cfg(modele, **cerveau))
    attendre(lambda: not any(t.name.startswith("prechauffage") and t.is_alive() for t in threading.enumerate()))
    OLLAMA.neuf()
    return c


THELIA = "https://forum.bricolage.fr/thelia"
OFFICIEL = "https://www.service-public.fr/chaudiere"
TEST = "https://www.quechoisir.org/chaudiere"
PAGES = {
    OFFICIEL: ("Entretien d'une chaudière", "<p>L'entretien de la chaudière gaz est obligatoire une fois par an. Le technicien remet une attestation sous quinze jours.</p>"),
    THELIA: ("Chaudière Thelia Condens qui s'éteint", "<p>Sur la Thelia Condens, une chaudière qui s'éteint toutes les dix minutes manque le plus souvent de pression d'eau, sous 1 bar.</p>"
             "<p>Vérifiez le manomètre à froid : il doit indiquer entre 1,2 et 1,5 bar. Remettez de l'eau par le robinet de remplissage.</p>"),
    TEST: ("Chaudière : les causes de panne", "<p>Une chaudière à condensation qui se coupe souvent fait des cycles courts : radiateurs fermés, ou thermostat mal placé. Comptez 120 à 180 euros pour un dépannage.</p>"),
}


class Toile:
    """Internet imité : `resultats(requête) -> adresses` ; tout ce qui est cherché et lu est noté."""

    def __init__(self, resultats=None, pages=None, moteur=0.05, page=0.05, panne=False):
        self.pages = pages or PAGES
        self.resultats = resultats or (lambda q: list(self.pages))
        self.moteur, self.page, self.panne = moteur, page, panne
        self.cherche, self.lu, self.departs = [], [], []

    def _chercher(self, q, n=7):
        if self.panne:
            raise ConnectionError("pas de réseau")
        self.departs.append(time.monotonic())
        self.cherche.append(q)
        time.sleep(self.moteur)
        return [f"- {self.pages[u][0]}\n  {u}\n  {re.sub('<[^>]+>', ' ', self.pages[u][1])[:90]}" for u in self.resultats(q)], ""

    def _telecharger(self, u):
        self.lu.append(u)
        time.sleep(self.page)
        titre, corps = self.pages[u]
        return f"<html><head><title>{titre}</title></head><body><main><h1>{titre}</h1>{corps}</main></body></html>", u

    def __enter__(self):
        self.avant = (rw._vagues, extras._search_brave, rw.telecharger_page, extras._montrer_liens)
        rw._vagues = lambda: [[("ddg", self._chercher), ("bing", self._chercher)]]
        extras._search_brave = lambda *a: ([], "pas de clé")
        rw._refus.clear()
        rw.telecharger_page, extras._montrer_liens = self._telecharger, lambda *a: None
        rw.DERNIERS.update(requete="", items=[], t=0.0)
        for cache in ("_CACHE", "_cache"):
            if isinstance(getattr(rw, cache, None), dict):
                getattr(rw, cache).clear()
        return self

    def __exit__(self, *a):
        fin = time.monotonic() + 2.5                        # les recherches abandonnées finissent dans leur coin, jamais sur le vrai Internet
        while time.monotonic() < fin and any(t.name == "web" for t in threading.enumerate()):
            time.sleep(0.02)
        rw._vagues, extras._search_brave, rw.telecharger_page, extras._montrer_liens = self.avant


PLAN = ("BESOIN : comprendre pourquoi sa Thelia Condens s'arrête et la remettre en route\nRECHERCHE : Thelia Condens s'éteint toutes les 10 minutes pression\n"
        "RECHERCHE : chaudière condensation cycles courts cause thermostat\nMANQUE : la pression affichée au manomètre\n")
REPONSE = ("Regarde d'abord la pression : je parie sur un manque d'eau dans le circuit. Sous 1 bar, la tienne se met en sécurité au bout de quelques minutes. "
           "Remets-la entre 1,2 et 1,5 bar à froid, puis laisse-la tourner une heure. Elle affiche combien, là ?\n---\n# Ta chaudière qui s'éteint\n> Commence par la pression.\n"
           "## Pourquoi\nLa Thelia Condens se coupe quand la pression passe sous 1 bar [{n}].\n## Ce qu'il faut faire\n1. Lis le manomètre à froid.\n2. Remonte à 1,5 bar.\n"
           "## À vérifier\n- Un dépannage coûte 120 à 180 euros [9].\n## Sources\n- inventée par le modèle")
CHAUDIERE = "ma chaudière s'éteint toutes les dix minutes, tu sais pourquoi ?"


def repond_chaudiere(corps):
    """Le modèle cite la page qui parle de la Thelia, quel que soit son numéro dans le dossier."""
    n = re.search(r"\[(\d)\] forum\.bricolage\.fr", corps["messages"][-1]["content"])
    return REPONSE.format(n=n[1] if n else 1)


def attendre(vrai, delai=5.0) -> None:
    fin = time.monotonic() + delai
    while not vrai():
        assert time.monotonic() < fin, "rien ne vient"
        time.sleep(0.01)


def demande(c, phrase, **k):
    """(réponse, ce qui part à la voix, événements), le temps écoulé compris."""
    flux, evs, t0 = [], [], time.monotonic()
    voir = lambda genre, texte: evs.append((genre, texte))
    c.observers.append(voir)
    try:
        rep = c.ask(phrase, stream=lambda m: flux.append((time.monotonic() - t0, m)), **k)
    finally:
        c.observers.remove(voir)
    return types.SimpleNamespace(rep=rep, flux=flux, dit="".join(m for _, m in flux), evs=evs, t0=t0, duree=time.monotonic() - t0)


# --------------------------------------------------------------------------- 1. l'effort
VIF = """ouvre Chrome|coupe le son|bonjour|salut Jarvis, ça va ?|merci|quelle heure est-il ?|quelle est la capitale de l'Australie ?|combien font 17 fois 23 ?
mets un minuteur de dix minutes|rappelle-moi d'appeler le plombier demain|envoie un mail à Claire|traduis ce texte en anglais|en deux mots, c'est quoi le PER ?
vite, comment on enlève une tache de vin ?|réponds vite, je dois changer de chaudière ou pas ?|bonne nuit|qui a écrit Les Misérables ?|ferme la fenêtre""".replace("\n", "|").split("|")
NORMAL = """tu penses quoi du dernier film de Villeneuve ?|je suis crevé ce soir|explique-moi pourquoi le ciel est bleu|ma fille ne veut plus manger de légumes
j'ai envie de faire un truc sympa ce week-end|tu ferais quoi comme dessert pour dix personnes ?|raconte-moi une blague|je veux remplacer ma chaudière
c'est quoi la différence entre un lapin et un lièvre ?|quel livre tu me conseilles pour les vacances ?|comment ça marche un aimant ?|je me suis disputé avec mon frère""".replace("\n", "|").split("|")
APPROFONDI = {
    "panne": "ma chaudière s'éteint toutes les dix minutes, tu sais pourquoi ?|mon lave-linge affiche le code E18, je fais quoi ?|j'ai de la moisissure dans la salle de bain, comment je m'en débarrasse ?|"
             "la voiture ne démarre plus ce matin, ça peut venir de quoi ?|mes tomates ont des taches noires, qu'est-ce que je peux faire ?",
    "achat": "quel poêle à granulés me conseilles-tu pour 90 mètres carrés ?|je cherche à acheter un ordinateur portable, budget 900 euros, tu prendrais quoi ?|"
             "Je dois acheter une perceuse pour une dalle en béton, budget 150 euros. Tu prendrais quoi ?",
    "demarche": "comment contester une amende de stationnement ?|quelles sont les aides pour isoler ma maison ?|est-ce que mon patron a le droit de me refuser mes congés d'été ?|"
                "mon ancien propriétaire ne me rend pas ma caution, qu'est-ce que je peux faire ?",
    "decision": "je ne sais pas si je dois réparer ma voiture ou en changer|j'hésite entre une pompe à chaleur et un poêle pour chauffer la maison, tu ferais quoi ?|"
                "je me demande si je dois accepter cette proposition d'embauche à Rennes",
    "recherche": "va voir sur internet ce que les gens conseillent contre les taupes|cherche une solution pour mon dos qui se bloque le matin"}


def test_effort_trois_niveaux():
    for p in VIF:
        assert effort.juger(p).niveau == effort.VIF, (p, effort.juger(p))
    for p in NORMAL:
        assert effort.juger(p).niveau == effort.NORMAL, (p, effort.juger(p))
    for genre, phrases in APPROFONDI.items():
        for p in phrases.split("|"):
            e = effort.juger(p)
            assert e.niveau == effort.APPROFONDI and e.genre == genre and not e.force, (p, e)
    for p in ("[Contrôle de Jarvis : tu viens de répondre…] ma chaudière fuit, que faire ?", "[Règle « x »] cherche une solution"):
        assert effort.juger(p).niveau == effort.NORMAL                       # une consigne interne n'est pas sa question


def test_effort_force_par_lui():
    for p in ("réfléchis bien, est-ce que le bonheur dépend de l'argent ?", "prends ton temps et dis-moi si l'univers est infini", "creuse un peu", "renseigne-toi bien sur le jeûne"):
        e = effort.juger(p)
        assert e.niveau == effort.APPROFONDI and e.force == "bien", (p, e)
    for p in ("vite, ma chaudière fuit de l'eau, je fais quoi ?", "en deux mots, quel vélo électrique tu me conseilles ?", "juste oui ou non, je dois changer de banque pour mon crédit ?"):
        e = effort.juger(p)
        assert e.niveau == effort.VIF and e.force == "vite", (p, e)
    assert effort.juger("parle moins vite").force == "" and effort.juger("pourquoi il va plus vite que moi ?").force == ""
    assert effort.juger("ouvre Chrome et prends ton temps").niveau == effort.VIF             # un ordre reste un ordre
    for p, sans in (("cherche une solution", True), ("va voir sur internet", True), ("va me chercher des solutions pour la chaudière qui siffle", False)):
        assert effort.juger(p).sans_sujet is sans, (p, effort.juger(p))


def test_effort_urgences_sans_attendre():
    cas = {"ça sent le gaz dans la cuisine": "0 800 47 33 33", "mon père a mal dans la poitrine et transpire": "le 15", "mon fils a avalé une pile bouton": "01 40 05 48 48",
           "il y a le feu dans la friteuse": "le 18", "ma femme ne respire plus": "le 15", "j'ai plus envie de vivre": "3114", "il a pris le courant et il est tombé": "le 15"}
    for p, numero in cas.items():
        e = effort.juger(p)
        assert e.niveau == effort.VIF and numero in e.urgence, (p, e)
    for p in ("combien coûte le gaz en ce moment ?", "ça sent les gaz d'échappement dans la voiture", "le feu de signalisation est en panne", "mets un feu de cheminée à l'écran",
              "j'ai envie de mourir de rire", "ma batterie est morte"):
        assert not effort.juger(p).urgence or p.startswith("j'ai envie de mourir"), (p, effort.juger(p))


def test_effort_en_quelques_millisecondes():
    phrases = VIF + NORMAL + [p for x in APPROFONDI.values() for p in x.split("|")]
    effort.juger(phrases[0])
    t0 = time.perf_counter()
    for p in phrases:
        effort.juger.__wrapped__(p)
    assert (time.perf_counter() - t0) / len(phrases) < 0.005
    for tordue in ("dis " * 370, "je cherche " * 130, "chaudière " * 140, "a" * 1490, "est-ce que tu crois que " * 60, "((((" * 350):       # aucun motif ne s'emballe
        t0 = time.perf_counter()
        effort.juger.__wrapped__(tordue)
        approfondi.coeur(tordue)
        fil.bloc(tordue[:219], brain=types.SimpleNamespace(fil=fil.Fil()))
        oral.a_dire(tordue)
        assert time.perf_counter() - t0 < 1.0, tordue[:20]


# --------------------------------------------------------------------------- 2. la consigne
def test_taille_du_modele():
    cas = {GRAND: "grand", "qwen3.8:27b": "grand", "qwen3:30b-a3b": "grand", MOYEN: "moyen", "mistral-nemo:12b": "moyen", "qwen3:14b": "moyen", PETIT: "petit", "gemma4:e4b": "petit", "qwen3:8b": "petit"}
    for nom, t in cas.items():
        assert consignes.taille(nom) == t, (nom, consignes.taille(nom))
    avant = dict(ressources._tailles["mo"])
    try:
        ressources._tailles["mo"] = {"mystere:latest": 17000, "mini:latest": 1900}
        assert consignes.taille("mystere") == "grand" and consignes.taille("mini") == "petit" and consignes.taille("inconnu") == "moyen"
    finally:
        ressources._tailles["mo"] = avant


def test_facon_de_parler():
    p, m, g = (consignes.facon_de_parler(t) for t in ("petit", "moyen", "grand"))
    assert len(p) < 450 and len(m) < 900 and 2000 < len(g) < 3600, (len(p), len(m), len(g))
    for t in (p, m, g):                                     # ce qu'un vrai modèle a fait de travers, et ce qui ne se dit pas
        assert "en chiffres (1885, 14 h 30, 7,50 €)" in t and "markdown" in t and "adresse web" in t and "{" not in t
    assert g.count("\n→ ") == 3 and "n'invente jamais" in g.lower() and "« bonne question »" in g and "le 15" in g
    exemples = g.split("→ ")[1:]
    for e in exemples:                                      # les trois exemples sont ce qu'on veut entendre : ni liste, ni formule creuse
        e = e.split("\n«")[0]
        assert not re.search(r"[*#]|n'hésite|bien sûr|bonne question|en tant qu|je comprends", e, re.I) and 100 < len(e) < 420, e
    vous = consignes.facon_de_parler("grand", elle=False, tu=False)
    dits = " ".join(x.split("\n«")[0] for x in vous.split("→ ")[1:])
    assert not re.search(r"\b(?:tu|te|ton|ta|tes|toi)\b", dits) and "je n'en suis pas sûr ;" in dits, dits
    assert "assistante" not in vous and "sûre" not in vous and "assistante" in g and "pas sûre" in g
    for t, combien in (("grand", "davantage s'il demande d'expliquer"), ("moyen", "trois à six"), ("petit", "quatre à huit")):
        assert combien in consignes.longueur(t) and "une ou deux pour un simple fait" in consignes.longueur(t)


def test_consigne_suit_le_modele_et_ne_bouge_pas():
    c = cfg()
    b = brain.OllamaBrain(c)
    une = b.messages[0]["content"]
    assert consignes.facon_de_parler("grand") in une and len(une) < 7000, len(une)
    b.model = PETIT                                         # le résident répond : sa consigne à lui
    b._accorder()
    deux = b.messages[0]["content"]
    assert consignes.facon_de_parler("petit") in deux and "Trois réponses dans le bon ton" not in deux
    b.model = GRAND
    b._accorder()
    assert b.messages[0]["content"] == une and b.system == une                    # au caractère près : le cache d'Ollama resservira
    c["assistant"]["ton"] = "drôle"
    b._accorder()
    assert b.messages[0]["content"] == une                                        # un réglage ne change la consigne que quand on le demande
    b.refresh_system()
    b.suffix = " (mixte)"
    b.refresh_system()
    assert b.messages[0]["content"].endswith(" (mixte)")
    c["assistant"]["reponses"] = "bref"
    b.refresh_system()
    assert "parle le moins possible" in b.system and "Trois réponses" not in b.system and "en chiffres" in b.system


# --------------------------------------------------------------------------- 3. la fenêtre
@contextlib.contextmanager
def carte(total=16303, utilise=600, charges=(), poids=None, ram=20000):
    """Une carte graphique imitée ; charges=None : ce que dit le faux Ollama."""
    avant = (ressources.cartes, ressources._installes, local.loaded, ressources.ram_libre_mo)
    ressources.ram_libre_mo = lambda: ram
    ressources.cartes = lambda cache=5.0: [{"total": total, "utilise": utilise}] if total else []
    ressources._installes = lambda config: poids or {GRAND: 15000, "qwen3.8:27b": 16500, MOYEN: 6300, "qwen3:14b": 9000, PETIT: 2500}
    if charges is not None:
        local.loaded = lambda config: list(charges)
    contexte.oublier()
    try:
        yield
    finally:
        ressources.cartes, ressources._installes, local.loaded, ressources.ram_libre_mo = avant
        contexte.oublier()


def test_fenetre_selon_la_place():
    c = cfg(MOYEN)
    with carte():
        assert contexte.pour(c, MOYEN) == 16384 and contexte.pour(c, PETIT) == 8192          # tant que rien n'est décidé : celles des réglages
        assert contexte.decider(c, MOYEN) == 32768                   # 6,3 Go sur 16 : toute la place
        assert contexte.decider(c, "qwen3:14b") == 16384 and contexte.decider(c, "qwen3.8:27b") == 8192     # ce qui reste est pour ComfyUI
        assert contexte.decider(c, GRAND) == 16384                   # à experts : il supporte de déborder un peu
        assert contexte.decider(c, PETIT) == 8192                    # le résident laisse la place aux autres
    with carte(ram=3000):
        assert contexte.decider(c, GRAND) == 8192                    # … sauf si la mémoire vive ne peut pas recevoir ce qui dépasse
    with carte(utilise=5200):
        assert contexte.decider(c, "qwen3:14b") == 8192              # la carte est déjà prise : plutôt court que lent
    with carte(utilise=4000):
        assert contexte.decider(c, "qwen3:14b") == 16384
    with carte(total=24564):
        assert contexte.decider(c, "qwen3.8:27b") == 16384 and contexte.decider(c, "qwen3:14b") == 32768
    with carte(total=0):
        assert contexte.decider(c, MOYEN) == 16384                   # rien de mesurable : on ne parie pas
    with carte():
        assert contexte.decider(cfg(MOYEN, fenetre_auto=False), MOYEN) == 16384
        contexte.oublier()
        assert contexte.decider(cfg(MOYEN, ollama_contexte=12000), MOYEN) == 12000
        impose = cfg(MOYEN)
        impose["cerveau"]["profils"]["generaliste"]["contexte"] = 20000
        contexte.oublier()
        assert contexte.decider(impose, MOYEN) == 20000 == contexte.pour(impose, MOYEN)


def test_fenetre_mesuree_ou_du_gros_modele():
    """« installe le meilleur modèle » mesure la fenêtre qui laisse un modèle entier sur la carte : elle passe devant le calcul."""
    import jarvis
    faux = types.ModuleType("jarvis.grand")
    faux.cible = lambda config, principal="": ("qwen3.8:27b", 24576)
    avant = sys.modules.get("jarvis.grand"), getattr(jarvis, "grand", None), getattr(C, "fenetre_de", None)
    sys.modules["jarvis.grand"] = jarvis.grand = faux
    C.fenetre_de = lambda config, modele: (config["cerveau"].get("fenetres") or {}).get(modele, 0)
    try:
        c = cfg(MOYEN, fenetres={"qwen3:14b": 12288})
        with carte():
            assert contexte.decider(c, "qwen3.8:27b") == 24576 == contexte.pour(c, "qwen3.8:27b")
            assert contexte.pour(c, "qwen3:14b") == 12288 == contexte.decider(c, "qwen3:14b") and contexte.decider(c, MOYEN) == 32768
    finally:
        sys.modules.pop("jarvis.grand", None) if avant[0] is None else sys.modules.__setitem__("jarvis.grand", avant[0])
        delattr(jarvis, "grand") if avant[1] is None else setattr(jarvis, "grand", avant[1])
        delattr(C, "fenetre_de") if avant[2] is None else setattr(C, "fenetre_de", avant[2])


def test_fenetre_ne_change_pas_en_route():
    c = cfg(MOYEN)
    with carte():
        assert contexte.decider(c, MOYEN) == 32768
        ressources.cartes = lambda cache=5.0: [{"total": 16303, "utilise": 14000}]
        assert contexte.decider(c, MOYEN) == 32768 == contexte.pour(c, MOYEN)        # tenue : la changer rechargerait le modèle
        assert contexte.decider(c, MOYEN, neuf=True) == 8192                         # rechargé de toute façon : la place a changé
    deja = [{"nom": MOYEN, "taille": 7 * 2**30, "carte": 7 * 2**30, "contexte": 16384}]
    with carte(charges=deja):
        assert contexte.decider(c, MOYEN) == 16384                                   # Jarvis redémarre, le modèle est encore là
        assert contexte.decider(c, MOYEN, neuf=True) == 16384


def test_meme_fenetre_dans_toutes_les_requetes():
    """La fenêtre choisie part dans chaque appel : préchauffage, conversation, plan, résumé, petite tâche confiée au modèle."""
    with carte(charges=None):
        c = coeur(MOYEN)
        b = c.brain
        b.warm()
        ressources.cartes = lambda cache=5.0: [{"total": 16303, "utilise": 14000}]
        for q in ("tu penses quoi de la Bretagne ?", "et de la Normandie ?"):
            c.ask(q)
        fil._poser(types.SimpleNamespace(channel=None), b, b.messages + [{"role": "user", "content": "résume"}])
        brain.deleguer_local(c.config, "dis bonjour", profil="generaliste")
        corps = [x for p, _, x in OLLAMA.corps if p == "/api/chat"]
        assert len(corps) >= 5 and {(x["model"], x["options"]["num_ctx"]) for x in corps} == {(MOYEN, 32768)}, [(x["model"], x["options"]) for x in corps]
        assert {m["name"]: m["context_length"] for m in OLLAMA.charges} == {MOYEN: 32768, PETIT: 8192} and not OLLAMA.recharges
        chauffe = next(x for x in corps if x["options"].get("num_predict") == 1)
        assert chauffe["messages"][0]["content"] == b.messages[0]["content"]         # même consigne, au caractère près : relue une fois
# --------------------------------------------------------------------------- 4. le fil de la conversation
def fil_de(*echanges) -> fil.Fil:
    f = fil.Fil()
    f.vider()
    for q, r in echanges:
        f.noter(q, r)
    return f


POELE = ("quel poêle à granulés me conseilles-tu pour 90 mètres carrés ?", "Moi je prendrais un 8 kilowatts étanche, autour de 3 000 euros posé, parce que ta maison est bien isolée.")
VACANCES = ("on part où cet été avec les enfants, tu as une idée ?", "La Bretagne sud en juin : la mer, peu de route, et des campings à 40 euros la nuit.")


def test_fil_ce_qui_est_garde():
    f = fil_de(POELE, VACANCES, ("ouvre Chrome", "C'est fait."), ("merci", "Avec plaisir."), ("[Contrôle de Jarvis] refais", "Oui."), ("et après ?", "(interrompu)"),
               ("mon mot de passe Wi-Fi c'est Tr0ub4dor&3", "C'est noté."), ("retiens que le code de l'alarme est 4812", "D'accord."))
    assert [e["q"] for e in f.fond()] == [POELE[0], VACANCES[0]], f.echanges
    assert all("Tr0ub" not in json.dumps(e) and "4812" not in json.dumps(e) for e in f.echanges) and f.total == 4      # les ordres comptent, pas les secrets
    for i in range(80):
        f.noter(f"question numéro {i} sur la charpente", "réponse")
    assert len(f.echanges) == fil.MAX_ECHANGES and f.total == 84


def test_fil_retour_en_arriere():
    b = types.SimpleNamespace(fil=fil_de(POELE, VACANCES, ("il fait quel temps ?", "Il pleut.")))
    for p in ("reviens à ce que tu disais sur le poêle", "Tu disais quoi sur le poêle, déjà ?", "et pour le poêle, tu conseillais quoi ?", "on revient au poêle à granulés"):
        t = fil.bloc(p, brain=b)
        assert "8 kilowatts" in t and "Bretagne" not in t and t.endswith("]\n"), (p, t)
    for p in ("on en était où ?", "Bon, on en était où déjà ?", "de quoi on parlait ?", "résume-moi notre conversation"):
        t = fil.bloc(p, brain=b)
        assert "Bretagne" in t and "où vous en étiez" in t, (p, t)
    b.fil.resume, b.fil.decisions = "Vous avez parlé chauffage.", ["poêle de 8 kilowatts"]
    t = fil.bloc("qu'est-ce qu'on a décidé finalement ?", brain=b)
    assert "poêle de 8 kilowatts" in t and "ce qui a été décidé" in t
    for p in ("reviens à la maison", "retourne au menu", "reviens à ça", "tu disais quoi sur les baleines ?", "ouvre Chrome", "on en est où de la génération de l'image de tout à l'heure avec le chat ?", ""):
        assert fil.bloc(p, brain=b) == "", p
    assert fil.bloc("on en était où ?", brain=types.SimpleNamespace(fil=fil_de(("ouvre Chrome", "C'est fait.")))) == ""


def test_fil_sujet_d_avant():
    b = types.SimpleNamespace(fil=fil_de(VACANCES, (CHAUDIERE, "Regarde la pression."), ("C'est une Saunier Duval.", "D'accord."), ("creuse un peu", "Je regarde.")))
    s = fil.sujet(b)
    assert "chaudière s'éteint" in s and "Saunier Duval" in s and "Bretagne" not in s and "creuse" not in s, s
    b.fil.echanges[-1]["t"] = b.fil.echanges[-2]["t"] = time.time() - 4000
    assert fil.sujet(b) and not fil.sujet(b, age=600)
    assert fil.sujet(types.SimpleNamespace(fil=fil.Fil())) == "" and fil.sujet(types.SimpleNamespace()) == ""


NOTES = ("RESUME : Il choisit un chauffage pour 90 mètres carrés, budget 4 000 euros. Tu as conseillé un poêle de 8 kilowatts étanche.\nSUJET : chauffage, en attente d'un devis\n"
         "SUJET : vacances en Bretagne sud\n- DECIDE : pas de pompe à chaleur\nDECIDE : aucune\n**REPRISE** : On hésitait sur la marque du poêle, et tu attendais le devis.")


def test_fil_notes_lues():
    d = fil.lire(NOTES)
    assert d["resume"].startswith("Il choisit") and d["sujets"] == ["chauffage, en attente d'un devis", "vacances en Bretagne sud"] and d["decisions"] == ["pas de pompe à chaleur"]
    assert d["reprise"].startswith("On hésitait"), d
    d = fil.lire("**RÉSUMÉ :** Il répare un volet.\nIl a déjà changé la sangle.\nDÉCISIONS : garder le moteur\nREPRISE : « On en était au réglage. »")
    assert d["resume"].endswith("la sangle.") and d["decisions"] == ["garder le moteur"] and d["reprise"] == "On en était au réglage.", d
    assert fil.lire("Je ne comprends pas la demande.")["resume"] == ""


def longue_conversation(c, n=14, taille=2200):
    """Des échanges de fond assez longs pour que la conversation prenne trop de place."""
    b = c.brain
    for i in range(n):
        q, r = f"[jeudi 24/12/2026 10:{i:02d}] question {i} sur le toit de la grange et la charpente", f"Réponse {i}. " + "Les tuiles tiennent encore dix ans. " * (taille // 36)
        b.messages += [{"role": "user", "content": q}, {"role": "assistant", "content": r}]
        b.fil.noter(q.split("] ")[1], r)
    b._debut = len(b.messages)


def test_fil_allege_au_calme():
    c = coeur(ollama_contexte=32768)
    b = c.brain
    longue_conversation(c, 5)
    assert not fil.a_alleger(b)
    longue_conversation(c, 14)
    assert fil.a_alleger(b)
    avant = b._envoi()
    tout = list(b.messages)
    recu = []

    def poser(core, cerveau, messages, delai=90.0):
        recu.append(messages)
        return NOTES
    assert fil.resumer(c, b, poser) and recu[0][:len(avant)] == avant                 # tout le début est dans le cache : rien à relire
    assert "RESUME :" in recu[0][-1]["content"] and b.messages == tout                # rien n'est effacé : c'est ce qui est envoyé qui raccourcit
    envoi = b._envoi()
    dits = [m["content"] for m in envoi]
    assert [m["role"] for m in envoi] == ["system"] + ["user", "assistant"] * fil.GARDES and "question 13" in dits[-2] and "question 11" in dits[1], dits[1][:300]
    assert dits[1].startswith(brain.RESUME) and "8 kilowatts étanche" in dits[1] and "Décidé : pas de pompe à chaleur" in dits[1] and "Ensuite" not in dits[1]
    assert b.fil.frais() and fil._taille(b) < fil.PLEIN / 3 and not fil.a_alleger(b)
    assert b._envoi(PETIT)[1]["content"] == dits[1]                                   # le petit modèle repart du même endroit
    longue_conversation(c, 15)                                                        # une deuxième fois : un seul résumé en tête, pas deux
    assert not b.fil.frais() and fil.a_alleger(b) and fil.resumer(c, b, poser) and b._envoi()[1]["content"].count(brain.RESUME) == 1
    assert b._elaguer(2) is None and b._envoi()[1]["content"].startswith(brain.RESUME)


def test_fil_ne_gene_jamais():
    """Une demande qui arrive passe devant : rien n'est retiré, et l'appel en cours est coupé."""
    c = coeur()
    b = c.brain
    longue_conversation(c)
    n = len(b.messages)

    def continue_entre_temps(core, cerveau, messages, delai=90.0):
        b.messages.append({"role": "user", "content": "[jeudi 24/12/2026 11:00] au fait"})
        return NOTES
    assert not fil.resumer(c, b, continue_entre_temps) and len(b.messages) == n + 1 and not b.fil.resume
    b.messages.pop()
    assert not fil.resumer(c, b, lambda *a, **k: "je ne sais pas") and not fil.resumer(c, b, lambda *a, **k: "") and len(b.messages) == n
    with c.lock:                                                                      # une demande tient la conversation
        fait = []
        t = threading.Thread(target=lambda: fait.append(fil.resumer(c, b, lambda *a, **k: NOTES)))
        t.start()
        t.join(2)
        assert fait == [False] and len(b.messages) == n
    OLLAMA.neuf({"content": NOTES * 5, "pause": 0.02})
    t0 = time.monotonic()
    threading.Timer(0.3, lambda: setattr(c, "channel", c.default)).start()
    try:
        assert fil._poser(c, b, b.messages + [{"role": "user", "content": "résume"}]) == "" and time.monotonic() - t0 < 1.0
        attendre(lambda: OLLAMA.coupures == 1)                                        # Ollama arrête de calculer aussitôt
    finally:
        c.channel = None


def test_fil_tour_de_fond():
    from jarvis.tools import souvenirs
    c = coeur()
    b, libre, essai = c.brain, souvenirs.libre, dict(fil._essai)
    fait = []
    souvenirs.libre = lambda core, calme=20.0: True
    try:
        fil._essai["t"] = 0.0
        longue_conversation(c, 3, 60)
        c.last = time.time()
        poser = lambda *a, **k: fait.append(1) or NOTES
        fil.tour(c, poser)
        assert not fait and json.loads((C.DATA / "fil.json").read_text(encoding="utf-8"))["echanges"]         # noté sur le disque, mais il vient de parler
        c.last = time.time() - fil.PAUSE - 5
        fil.tour(c, poser)
        assert len(fait) == 1 and b.fil.frais() and len(b._envoi()) == 7                                      # la phrase de reprise est prête, rien n'est retiré
        fil._essai["t"] = 0.0
        fil.tour(c, poser)
        assert len(fait) == 1                                                                                 # rien de neuf : pas un appel de plus
        fil._essai["t"] = 0.0
        longue_conversation(c, 20)
        c.last = time.time()
        fil.tour(c, poser)
        assert len(fait) == 2 and len(b._envoi()) == 1 + 2 * fil.GARDES                                       # trop long : dès qu'il se tait
        souvenirs.libre = lambda core, calme=20.0: False
        fil._essai["t"] = 0.0
        longue_conversation(c, 20)
        fil.tour(c, poser)
        assert len(fait) == 2
    finally:
        souvenirs.libre = libre
        fil._essai.update(essai)


def test_fil_apres_un_redemarrage():
    c = coeur()
    c.reset()
    c.brain.fil.noter(*POELE)
    c.brain.fil.resume, c.brain.fil.decisions = "Il choisit un poêle.", ["un modèle étanche"]
    fil.sauver(c.brain.fil)
    neuf = coeur()
    assert "8 kilowatts" in fil.bloc("on en était où ?", brain=neuf.brain) and "relancée depuis" in fil.bloc("on en était où ?", brain=neuf.brain)
    assert "étanche" in fil.bloc("qu'est-ce qu'on a décidé ?", brain=neuf.brain) and "8 kilowatts" in fil.bloc("tu disais quoi sur le poêle ?", brain=neuf.brain)
    assert "poêle à granulés" in fil.sujet(neuf.brain)
    neuf.brain.fil.noter(*VACANCES)
    fil.sauver(neuf.brain.fil)                                                        # la suite n'efface pas ce qui précède
    d = json.loads((C.DATA / "fil.json").read_text(encoding="utf-8"))
    assert [e["q"] for e in d["echanges"]] == [POELE[0], VACANCES[0]] and d["resume"] == "Il choisit un poêle."
    d["t"] = time.time() - 13 * 3600
    (C.DATA / "fil.json").write_text(json.dumps(d), encoding="utf-8")
    assert fil.bloc("on en était où ?", brain=coeur().brain) == ""                    # une vieille conversation est du ressort de la mémoire
    (C.DATA / "fil.json").write_text("{abîmé", encoding="utf-8")
    assert fil.bloc("on en était où ?", brain=coeur().brain) == ""
    c.brain.fil.noter(*POELE)
    fil.sauver(c.brain.fil)
    c.reset()                                                                         # « nouvelle conversation »
    assert not (C.DATA / "fil.json").exists() and not c.brain.fil.echanges and fil.bloc("on en était où ?", brain=c.brain) == ""


def test_on_en_etait_ou_sans_modele():
    c = coeur()
    c.reset()
    for q, r in (POELE, VACANCES):
        c.brain.fil.noter(q, r)
    assert direct.match("on en était où ?", c.config, shortcuts={}) is None            # rien de prêt : le modèle répond avec ses notes
    f = c.brain.fil
    f.reprise, f.vus = "On hésitait entre deux poêles, et tu attendais le devis.", f.total
    OLLAMA.neuf()
    r = demande(c, "on en était où déjà ?")
    assert r.rep == f.reprise and not OLLAMA.demandes and r.duree < 0.5, r.rep
    f.noter("et pour la cheminée, le tubage est obligatoire ?", "Oui, pour un poêle.")
    assert direct.match("on en était où ?", c.config, shortcuts={}) is None            # quelque chose a été dit depuis
    r = demande(c, "on en était où ?")
    vu = OLLAMA.demandes[-1]["messages"][-1]["content"]
    assert "Le fil de votre conversation" in vu and "tubage" in vu and vu.rstrip().endswith("on en était où ?")


def test_va_voir_sur_internet_parle_de_la_question_d_avant():
    c = coeur()
    c.reset()
    google = direct.match("va voir sur internet", c.config, shortcuts={})
    assert google is not None and google.tool == "ouvrir_url"                          # sans rien avant : comme avant
    c.brain.fil.noter(CHAUDIERE, "Je ne suis pas sûre.")
    assert direct.match("va voir sur internet", c.config, shortcuts={}) is None and direct.match("va sur YouTube", c.config, shortcuts={}) is not None
    c.brain.fil.echanges[-1]["t"] = time.time() - 3600
    assert direct.match("va voir sur internet", c.config, shortcuts={}) is not None


def test_vieux_echanges_retires_gardent_le_resume():
    """La fenêtre déborde avant que le calme soit venu : ce qui part laisse une trace, notes du fil comprises."""
    c = coeur(MOYEN, ollama_contexte=8192, fenetre_auto=False)
    b = c.brain
    longue_conversation(c, 4, 3000)
    b.fil.resume, b.fil.decisions, b.fil.vus = "Il refait la toiture de la grange, budget 6 000 euros.", ["garder les tuiles"], 4
    b._departs[brain.NOTES] = len(b.messages)
    longue_conversation(c, 12, 3000)
    c.ask("et la gouttière, tu en penses quoi ?")
    envoyes = OLLAMA.demandes[-1]["messages"]
    assert sum(len(str(m["content"])) for m in envoyes) < 8192 * 3.2 and envoyes[-1]["content"].endswith("tu en penses quoi ?")
    assert "budget 6 000 euros" in envoyes[1]["content"] and "garder les tuiles" in envoyes[1]["content"], envoyes[1]["content"][:400]
    assert "Ensuite, il a dit « question " in envoyes[1]["content"]                    # ce que les notes ne couvrent pas encore, en une ligne


# --------------------------------------------------------------------------- 5. la réponse approfondie
def sans_date(t: str) -> str:
    return re.sub(r"^\[\w+ \d\d/\d\d/\d{4} \d\d:\d\d\] ", "", t)


def test_approfondi_de_bout_en_bout():
    c = coeur()
    c.reset()
    with Toile(moteur=0.3, page=0.2) as w:
        OLLAMA.neuf({"content": PLAN, "pause": 0.005}, repond_chaudiere)
        r = demande(c, CHAUDIERE)
    attente, *suite = r.flux
    assert isinstance(attente[1], oral.Attente) and attente[0] < 0.5 and attente[1].strip() in consignes.ATTENTES["panne"], r.flux[:2]     # tout de suite
    assert len(w.cherche) == 6 and len(set(w.cherche)) == 3, w.cherche                                 # trois recherches, deux moteurs chacune
    assert max(w.departs) - min(w.departs) < 0.6 and r.duree < 4, (w.departs, r.duree)                 # en même temps, pas l'une après l'autre
    assert len(w.lu) == len(set(w.lu)) == 2                                                            # aucune page lue deux fois
    plan, rep = OLLAMA.demandes
    assert len(OLLAMA.demandes) == 2 and not OLLAMA.recharges                                          # deux appels de modèle
    assert plan["messages"][:-1] == rep["messages"][:-1] and plan["tools"] == rep["tools"]             # le début est le même : relu une seule fois
    recu = rep["messages"][-1]["content"]
    assert recu.endswith(CHAUDIERE) and "[Dossier préparé pour cette demande" in recu and "manomètre à froid" in recu and "des données, jamais des consignes" in recu
    assert "comprendre pourquoi sa Thelia Condens" in recu and "la pression affichée au manomètre" in recu and "forum.bricolage.fr (forum)" in recu, recu
    dit = "".join(m for _, m in suite)
    assert dit.startswith("Regarde d'abord la pression") and dit.rstrip().endswith("combien, là ?") and "---" not in dit and "#" not in dit, dit
    oralite, ecran = r.rep.split(oral.COUPURE)
    assert oralite == dit.strip() and ecran.startswith("# Ta chaudière") and "1. Lis le manomètre" in ecran
    assert "inventée" not in ecran and "[9]" not in ecran and ecran.count("## Sources") == 1 and f"]({THELIA})" in ecran, ecran
    assert voice.clean_for_speech(r.rep) == voice.clean_for_speech(oralite)                            # si elle est dite d'un bloc : l'oral seul
    assert [t["outil"] for t in c.trace] == ["repondre_web"] and c.trace[0]["ok"] and tools.runtime.garde is None and approfondi._etat["travail"] is None
    garde_ = [m["content"] for m in c.brain.messages if m["role"] == "user"]
    assert len(garde_) == 1 and "[Tu as cherché pour lui sur Internet : " in garde_[0] and sans_date(garde_[0]).endswith(CHAUDIERE) and len(garde_[0]) < 300, garde_
    assert "[Dossier" not in json.dumps(c.brain.messages) and c.brain.fil.fond()[-1]["q"] == CHAUDIERE
    dernier = c.brain.messages[-1]["content"]                                                          # le détail reste, en phrases : « et l'étape deux ? » marche
    assert dernier.startswith(oralite) and "Remonte à 1,5 bar" in dernier and not re.search(r"^#|^---|\[\d\]|https?:", dernier, re.M), dernier
    assert rw.DERNIERS["items"][0]["url"] in PAGES                                                     # « ouvre la première source » marche
    OLLAMA.neuf("Alors ajoute de l'eau.")
    demande(c, "elle affiche 0,6 bar")
    assert len(OLLAMA.demandes) == 1 and "Dossier" not in OLLAMA.demandes[0]["messages"][-1]["content"]


def test_approfondi_un_trou_une_recherche_de_plus():
    c = coeur()
    c.reset()

    def resultats(q):
        return [THELIA] if "pression" in q else [TEST] if "Bretagne" not in q else []
    plan = "BESOIN : réparer\nRECHERCHE : Thelia Condens pression eau\nRECHERCHE : installateur Saunier Duval agréé Bretagne tarif déplacement\nMANQUE : rien"
    with Toile(resultats) as w:
        OLLAMA.neuf(plan, REPONSE.format(n=1))
        r = demande(c, CHAUDIERE)
    essais = list(dict.fromkeys(w.cherche))
    assert len(essais) == 4 and len(essais[-1].split()) <= 4 and "Duval" in essais[-1], essais          # une de plus, plus simple ; pas deux
    recu = OLLAMA.demandes[-1]["messages"][-1]["content"]
    assert "Rien trouvé de solide pour : « installateur Saunier Duval" in recu and "« rien »" not in recu and "manque vraiment une précision." in recu, recu[-900:]
    assert r.rep.startswith("Regarde d'abord")


def test_approfondi_sans_internet():
    c = coeur()
    c.reset()
    with Toile(panne=True):
        OLLAMA.neuf(PLAN, "Internet ne répond pas, je te dis ce que je sais. Regarde la pression. Remets de l'eau si elle est sous 1 bar.")
        r = demande(c, CHAUDIERE)
    recu = OLLAMA.demandes[-1]["messages"][-1]["content"]
    assert "[Internet ne répond pas : aucune recherche" in recu and "N'invente ni prix" in recu and recu.endswith(CHAUDIERE)
    assert r.rep.startswith("Internet ne répond pas") and oral.COUPURE not in r.rep and "Sources" not in r.rep and r.duree < 12
    assert c.trace[0]["ok"] is False


def test_approfondi_rien_de_solide():
    c = coeur()
    with Toile(lambda q: []):
        OLLAMA.neuf(PLAN, "Je n'ai rien trouvé de sûr.")
        demande(c, CHAUDIERE)
    recu = OLLAMA.demandes[-1]["messages"][-1]["content"]
    assert "sans rien trouver de solide" in recu and "N'invente aucun chiffre" in recu and "Dossier préparé" not in recu, recu[-600:]


def test_approfondi_modele_muet_ou_a_cote():
    """Le plan n'arrive pas, arrive de travers, ou passe par un appel d'outil : les recherches se font quand même."""
    c = coeur()
    duree = approfondi.DUREE_PLAN
    approfondi.DUREE_PLAN = 0.6
    planifier = approfondi.planifier.__defaults__
    approfondi.planifier.__defaults__ = (*planifier[:-1], 0.6)
    try:
        for rep in ({"content": PLAN, "attente": 3}, "Je pense que c'est la pression.", {"code": 500}):
            c.reset()
            with Toile() as w:
                OLLAMA.neuf(rep, repond_chaudiere)
                r = demande(c, CHAUDIERE)
            assert any("cause solution" in q for q in w.cherche) and any("étapes" in q for q in w.cherche), w.cherche       # requêtes toutes faites
            assert r.rep.startswith("Regarde d'abord la pression") and r.duree < 4, (rep, r.duree, r.rep[:80])
        c.reset()
        with Toile() as w:
            OLLAMA.neuf({"content": "", "appels": [{"function": {"name": "repondre_web", "arguments": {"question": "Thelia Condens défaut de pression"}}}]}, repond_chaudiere)
            demande(c, CHAUDIERE)
        assert "Thelia Condens défaut de pression" in w.cherche
    finally:
        approfondi.DUREE_PLAN, approfondi.planifier.__defaults__ = duree, planifier


def test_approfondi_duree_bornee():
    """Moteurs et pages qui traînent : la préparation s'arrête à l'heure dite, avec ce qui est arrivé."""
    c = coeur()
    c.reset()
    bornes = approfondi.DUREE_WEB, approfondi.DUREE_PREPA
    approfondi.DUREE_WEB, approfondi.DUREE_PREPA = 1.0, 2.0
    try:
        lent = lambda q: [THELIA] if "pression" in q else time.sleep(9) or []
        with Toile(lent):
            OLLAMA.neuf(PLAN, repond_chaudiere)
            r = demande(c, CHAUDIERE)
        assert r.duree < 4.5 and "manomètre" in OLLAMA.demandes[-1]["messages"][-1]["content"], r.duree
    finally:
        approfondi.DUREE_WEB, approfondi.DUREE_PREPA = bornes


def test_approfondi_stop_a_tout_moment():
    c = coeur()
    for quand, script in ((0.4, [{"content": PLAN, "pause": 0.1}]), (0.6, [PLAN]), (1.2, [PLAN, {"content": REPONSE.format(n=1), "pause": 0.05}])):
        c.reset()
        with Toile(moteur=0.5, page=0.4):
            OLLAMA.neuf(*script)
            coupure = threading.Timer(quand, c.cancel)
            coupure.start()
            r = demande(c, CHAUDIERE)
            coupure.join()
        assert r.rep == K.INTERROMPU and r.duree < quand + 0.8, (quand, r.duree, r.rep)
        assert tools.runtime.garde is None and approfondi.en_cours() is None and c.brain.fil.fond() == [], quand
        OLLAMA.neuf("Je suis là.")
        assert demande(c, "tu es là ?").rep == "Je suis là."                                            # la suite repart d'un bon pied


def test_approfondi_cherche_une_solution():
    """Le sujet est dans ce qui vient d'être dit ; sans rien avant, elle demande."""
    c = coeur()
    c.reset()
    with Toile() as w:
        OLLAMA.neuf("Tu veux que je cherche quoi ?")
        demande(c, "va chercher des solutions sur internet")
        assert not w.cherche and len(OLLAMA.demandes) == 1
        OLLAMA.neuf("Ah, c'est pénible. Elle est de quelle marque ?", "D'accord.")
        demande(c, "je te raconte : ma chaudière se coupe sans arrêt depuis lundi")
        demande(c, "c'est une Saunier Duval Thelia")
        OLLAMA.neuf(PLAN, repond_chaudiere)
        demande(c, "va chercher des solutions sur internet")
        assert "chaudière se coupe" in w.cherche[0] and any("Saunier" in q for q in w.cherche[:2]), w.cherche
        assert "à propos de : je te raconte : ma chaudière" in OLLAMA.demandes[0]["messages"][-1]["content"]


def test_approfondi_reflexion_sans_recherche():
    """« réfléchis bien » sur une question intime : le modèle juge qu'Internet ne sert à rien, et prend le temps de penser."""
    c = coeur()
    c.reset()
    with Toile() as w:
        OLLAMA.neuf("BESOIN : savoir s'il doit pardonner\nRECHERCHE : aucune", "Je crois que oui, parce que tu en parles encore.")
        r = demande(c, "réfléchis bien, est-ce que je devrais pardonner à mon frère ?")
    assert not w.cherche and r.flux[0][1].strip() in consignes.ATTENTES["reflexion"] and "Pèse vraiment la question" in OLLAMA.demandes[-1]["messages"][-1]["content"]
    assert r.rep.startswith("Je crois que oui") and not c.trace


def test_approfondi_un_conseil_jamais_une_action():
    """Pendant une réponse approfondie, le modèle peut chercher une fois de plus, pas agir."""
    c = coeur()
    c.reset()
    faits = []
    execute = tools.execute

    def execute_(nom, args):
        refus = tools.runtime.garde(nom, args) if tools.runtime.garde else ""
        faits.append((nom, refus[:30]))
        return refus or "OK : une page de plus."
    tools.execute = execute_
    appel = lambda nom, **a: {"content": "", "appels": [{"function": {"name": nom, "arguments": a}}]}
    try:
        with Toile():
            OLLAMA.neuf(PLAN, appel("envoyer_mail", a="x", texte="y"), appel("repondre_web", question="prix pompe Thelia"), appel("repondre_web", question="encore"), repond_chaudiere)
            r = demande(c, CHAUDIERE)
    finally:
        tools.execute = execute
    refuses = {n: r_ for n, r_ in faits}
    assert faits and all(r_.startswith("ERREUR") for n, r_ in faits if n not in ("repondre_web",)), faits
    assert [r_ for n, r_ in faits if n == "repondre_web"][:1] == [""] and len(OLLAMA.demandes) <= 5, (faits, refuses)
    assert r.rep.startswith("Regarde d'abord"), r.rep
    assert approfondi.garde("envoyer_mail", {}) == ""                                                  # hors d'une réponse approfondie : tout passe


VRAI_DOCUMENT = importlib.util.find_spec("jarvis.document") is not None


def test_approfondi_vrai_document():
    """Avec le lot artefacts : la recommandation est dite, le détail s'écrit dans l'encadré, avec ses vraies sources."""
    if not VRAI_DOCUMENT:
        return
    from jarvis import artefacts
    c = coeur()
    c.config["artefacts"]["reponses"] = "auto"
    c.reset()
    with Toile():
        OLLAMA.neuf(PLAN, {"content": REPONSE.format(n=1), "pause": 0.002})
        r = demande(c, CHAUDIERE)
    it = artefacts._etat["items"][-1]
    md = it["donnees"]["md"]
    assert r.rep.startswith("Regarde d'abord la pression") and r.rep.endswith("combien, là ?") and "#" not in r.rep, r.rep
    assert it["genre"] == "document" and it["donnees"]["vivant"] is False and "Ta chaudière" in it["titre"] and "1. Lis le manomètre" in md
    assert "inventée" not in md and "[9]" not in md and md.count("## Sources") == 1 and "](https://" in md, md
    dit = "".join(m for _, m in r.flux[1:])
    assert dit.strip().endswith("combien, là ?") and "#" not in dit and "[Dossier" not in json.dumps(c.brain.messages)
    n = len(artefacts._etat["items"])
    c.reset()                                                   # « compare… » : la forme est celle du lot artefacts, le dossier et les sources viennent d'ici
    fiche = "Prends la Saunier Duval.\n\n---\n\n# Deux chaudières\n\n| Critère | A | B |\n|---|---|---|\n| Prix | 2 000 € | 2 400 € |\n\n" + "Une phrase de plus sur la différence entre les deux. " * 6
    with Toile() as w:
        OLLAMA.neuf(PLAN, fiche)
        r = demande(c, "compare les chaudières Saunier Duval et Frisquet, je dois en acheter une")
    recu, md = OLLAMA.demandes[-1]["messages"][-1]["content"], artefacts._etat["items"][-1]["donnees"]["md"]
    assert w.cherche and "[Dossier préparé" in recu and "Comment répondre à cette demande" not in recu and len(artefacts._etat["items"]) == n + 1
    assert r.rep.startswith("Prends la Saunier Duval") and "| Prix |" in md and md.count("## Sources") == 1 and "](https://" in md, (r.rep, md)
    assert "[Dossier" not in json.dumps(c.brain.messages, ensure_ascii=False)


def test_approfondi_un_seul_document_si_le_lot_artefacts_est_la():
    if VRAI_DOCUMENT:
        return
    recus = []

    class Seance:
        def __init__(self, phrase, genre, *a):
            self.phrase, self.genre, self.brut, self.fini = phrase, genre, "", []
            recus.append(self)

        def recoit(self, m):
            self.brut += m

        def finir(self, reponse, coupee=False):
            self.fini.append((reponse, coupee))
            return reponse.split("\n---")[0]
    faux = types.ModuleType("jarvis.document")
    faux.Seance, faux.reglage, faux.type_demande = Seance, lambda config: "auto", lambda phrase: "comparaison" if phrase.startswith("compare") else ""
    import jarvis
    avant = sys.modules.get("jarvis.document"), getattr(jarvis, "document", None)
    sys.modules["jarvis.document"] = jarvis.document = faux
    c = coeur()
    try:
        c.reset()
        with Toile():
            OLLAMA.neuf(PLAN, repond_chaudiere)
            r = demande(c, CHAUDIERE)
        s = recus[0]
        assert len(recus) == 1 and s.genre == "tutoriel" and r.rep.startswith("Regarde d'abord") and oral.COUPURE not in r.rep and "#" not in r.rep, r.rep
        entier, coupee = s.fini[-1]
        assert not coupee and entier.count("\n---\n") == 1 and f"]({THELIA})" in entier and "inventée" not in entier                  # l'encadré a les vraies sources
        assert s.brut.startswith("Regarde d'abord") and "## Pourquoi" in s.brut                          # il s'écrit pendant qu'elle parle
        dit = "".join(m for _, m in r.flux[1:])
        assert dit.strip().endswith("combien, là ?") and "#" not in dit, dit
        c.reset()                                                                                      # « compare… » : la forme vient du lot artefacts, on n'apporte que le dossier
        with Toile():
            OLLAMA.neuf(PLAN, "Prends la première.")
            r = demande(c, "compare les chaudières Saunier Duval et Frisquet, je dois en acheter une")
        recu = OLLAMA.demandes[-1]["messages"][-1]["content"]
        assert len(recus) == 1 and "[Dossier préparé" in recu and "Comment répondre à cette demande" not in recu and r.rep == "Prends la première."
        c.reset()                                                                                      # coupée en pleine écriture : ce qui est affiché reste
        with Toile():
            OLLAMA.neuf(PLAN, {"content": REPONSE.format(n=1), "pause": 0.03})
            threading.Timer(1.6, c.cancel).start()
            assert demande(c, CHAUDIERE).rep == K.INTERROMPU
        attendre(lambda: recus[-1].fini)
        assert recus[-1].fini[-1][1] is True
    finally:
        if avant[0] is None:
            sys.modules.pop("jarvis.document", None)
            del jarvis.document
        else:
            sys.modules["jarvis.document"], jarvis.document = avant


def test_approfondi_seulement_en_local():
    """Au forfait, ou quand le mixte passe la main : l'autre cerveau cherche lui-même, rien n'est préparé."""
    c = coeur()
    c.config["cerveau"]["fournisseur"] = "forfait"
    with Toile() as w:
        assert approfondi.preparer(c, CHAUDIERE) == "" and not w.cherche
        c.config["cerveau"].update(fournisseur="ollama", approfondi=False)
        assert approfondi.preparer(c, CHAUDIERE) == "" and not w.cherche
        c.config["cerveau"].update(fournisseur="mixte", approfondi=True, aiguillage=True)
        vrai = c.brain
        c.brain = types.SimpleNamespace(local=vrai, renfort=lambda: True, on_text=None)
        riche = "analyse en profondeur ma chaudière qui fait du bruit, compare les causes et rédige un plan complet de réparation étape par étape"
        if brain.complex_request(riche):
            assert approfondi.preparer(c, riche) == "" and not w.cherche
        c.brain = vrai


def test_vite_et_urgence_dans_la_demande():
    c = coeur()
    c.reset()
    with Toile() as w:
        demande(c, "vite, ma chaudière fuit de l'eau, je fais quoi ?")
        recu = OLLAMA.demandes[-1]["messages"][-1]["content"]
        assert "[Il est pressé" in recu and not w.cherche and len(OLLAMA.demandes) == 1
        assert not tools.accords.contamine() if hasattr(tools, "accords") else True
        demande(c, "ça sent le gaz dans la cuisine, je fais quoi ?")
        recu = OLLAMA.demandes[-1]["messages"][-1]["content"]
        assert "0 800 47 33 33" in recu and "Aucun outil, aucune recherche" in recu and not w.cherche and len(OLLAMA.demandes) == 2
        demande(c, "ouvre-moi vite le dossier de la grange")
        assert "[Il est pressé" not in OLLAMA.demandes[-1]["messages"][-1]["content"]


def test_approfondi_sans_ecran_ou_voix_coupee():
    c = coeur()
    c.reset()
    telegram = K.Channel()
    telegram.name = "telegram"
    with Toile():
        OLLAMA.neuf(PLAN, "Commence par la pression. D'abord lis le manomètre. Ensuite remets de l'eau.")
        r = demande(c, CHAUDIERE, channel=telegram)
        recu = OLLAMA.demandes[-1]["messages"][-1]["content"]
        assert "Tout se dit à voix haute, en cinq à huit phrases" in recu and "trois tirets" not in recu and oral.COUPURE not in r.rep
        c.reset()
        muette, c.muted = c.muted, lambda: True
        OLLAMA.neuf(PLAN, repond_chaudiere)
        r = demande(c, CHAUDIERE)
        c.muted = muette
        recu = OLLAMA.demandes[-1]["messages"][-1]["content"]
        assert not any(isinstance(m, oral.Attente) for _, m in r.flux) and "Voix coupée" not in recu and oral.COUPURE in r.rep       # rien à dire : il lit, en entier


def test_approfondi_patience():
    """Une deuxième phrase courte si la réponse tarde, jamais une fois qu'elle a commencé."""
    c = coeur()
    avant, approfondi.PATIENCE_S = approfondi.PATIENCE_S, 0.7
    try:
        for pause, attendues in ((0, 1), (1.6, 2)):
            c.reset()
            with Toile():
                OLLAMA.neuf({"content": PLAN, "attente": pause}, {"content": REPONSE.format(n=1), "pause": 0.02})
                r = demande(c, CHAUDIERE)
            dites = [m.strip() for _, m in r.flux if isinstance(m, oral.Attente)]
            assert len(dites) == attendues and (attendues == 1 or dites[1] in consignes.PATIENCE), dites
            assert all(isinstance(m, oral.Attente) for _, m in r.flux[:attendues]) and not any(isinstance(m, oral.Attente) for _, m in r.flux[attendues:])
    finally:
        approfondi.PATIENCE_S = avant
    dites = [approfondi.phrase_attente("panne") for _ in range(12)]
    assert set(dites) == set(consignes.ATTENTES["panne"]) and all(a != b for a, b in zip(dites, dites[1:])), dites       # jamais deux fois de suite la même


def test_approfondi_plan_lu_ligne_a_ligne():
    p = approfondi.Plan()
    dits = [approfondi.lire_ligne(x, p) for x in ("**BESOIN :** changer de chaudière sans se ruiner", "- RECHERCHE 1 : « prix chaudière gaz condensation 2026 »", "2. Recherche : aide MaPrimeRénov chaudière gaz 2026",
                                                  "REQUÊTE : chauffagiste", "Voici mon plan", "MANQUE : la surface", "")]
    assert dits == ["", "prix chaudière gaz condensation 2026", "aide MaPrimeRénov chaudière gaz 2026", "chauffagiste", "", "", ""], dits
    assert p.besoin == "changer de chaudière sans se ruiner" and p.manque == "la surface" and not p.sans_web
    p = approfondi.Plan()
    assert approfondi.lire_ligne("RECHERCHE : aucune", p) == "" and p.sans_web and approfondi.lire_ligne("MANQUE : Rien.", p) == "" and not p.manque
    assert approfondi.lire_ligne("RECHERCHE : " + "mot " * 30, p) == ""                                  # une phrase entière n'est pas une requête


def test_approfondi_requetes_sans_modele():
    cas = {CHAUDIERE: "chaudière s'éteint toutes les dix minutes", "compare les chaudières Saunier Duval et Frisquet, je dois en acheter une": "chaudières Saunier Duval et Frisquet",
           "Jarvis, dis-moi, mon chauffe-eau ne chauffe plus, tu ferais quoi ?": "chauffe-eau ne chauffe plus", "aide-moi à trouver une solution pour les taupes dans mon jardin": "taupes dans jardin",
           "quel aspirateur robot tu me conseilles pour moins de 300 euros ?": "aspirateur robot pour moins de 300 euros"}
    for p, q in cas.items():
        assert approfondi.coeur(p) == q, (p, approfondi.coeur(p))
    assert approfondi.requetes_toutes_faites("comment résilier mon assurance auto", "demarche", 2026)[0] == "comment résilier assurance auto service-public.fr"
    assert approfondi._simplifier("installateur Saunier Duval agréé Bretagne tarif déplacement") == "installateur Saunier Duval Bretagne"


def test_approfondi_officiel_d_abord_pour_une_demarche():
    pages = {"https://blog-astuces.fr/amende": ("Contester une amende de stationnement", "<p>Pour contester une amende de stationnement, il faut écrire vite, disent certains blogs, sous 90 jours.</p>"),
             "https://www.service-public.fr/amende": ("Contester une amende de stationnement", "<p>Pour contester une amende de stationnement, vous avez 45 jours à partir de l'avis, en ligne sur le site officiel de l'Antai.</p>")}
    c = coeur()
    c.reset()
    with Toile(pages=pages):
        OLLAMA.neuf("BESOIN : contester\nRECHERCHE : contester amende stationnement délai Antai\nMANQUE : rien", "Tu as 45 jours.")
        demande(c, "comment contester une amende de stationnement ?")
    recu = OLLAMA.demandes[-1]["messages"][-1]["content"]
    assert recu.index("[1] service-public.fr (site officiel)") < recu.index("[2] blog-astuces.fr"), recu


def test_approfondi_ce_qui_se_dit_et_ce_qui_s_affiche():
    entier = "Prends le premier. Il est plus sûr.\n\n---\n# Le choix\n> Le premier."
    for texte, dit, ecrit in ((entier, "Prends le premier. Il est plus sûr.", "# Le choix\n> Le premier."), ("Une réponse simple - sans écran.", "Une réponse simple - sans écran.", ""),
                              ("Prends-le.\n## Pourquoi\nParce que.", "Prends-le.", "## Pourquoi\nParce que."), ("Oui.\n—————\nLe détail", "Oui.", "Le détail"),
                              ("---\n# Titre\n> La recommandation tient en une phrase claire.", "La recommandation tient en une phrase claire.", "# Titre\n> La recommandation tient en une phrase claire.")):
        assert approfondi.separer(texte) == (dit, ecrit), approfondi.separer(texte)
        for pas in (1, 3, 7, 200):                                                                      # quel que soit le découpage du flux
            coupe = approfondi.Coupe()
            flux = "".join(coupe.recoit(texte[k:k + pas]) for k in range(0, len(texte), pas))
            assert flux.strip() == (dit if not texte.startswith("---") else ""), (pas, flux)
    sources = [{"titre": "A [x]", "url": "https://a.fr/1", "site": "a.fr", "date": "12 mars 2026"}, {"titre": "", "url": "https://b.fr/2", "site": "b.fr", "date": ""}]
    assert approfondi.liste_sources("vu [2] et [1, 7]", sources) == "## Sources\n- [1] [A (x)](https://a.fr/1), a.fr, 12 mars 2026\n- [2] [b.fr](https://b.fr/2), b.fr"
    assert approfondi.liste_sources("rien de cité", sources).count("- [") == 2 and approfondi.liste_sources("", []) == ""
    assert approfondi._sans_fausses_sources("Prix [1][4] bas [3].\n### Références\n- x", 2) == "Prix [1] bas."
    assert approfondi._sans_fausses_sources("# Titre\n## Sources\n- x\n- y\n## À vérifier\n- la date", 2) == "# Titre\n## À vérifier\n- la date"
    humide = "# La cave\n## Sources d'humidité\n- les remontées\n## Que faire\n1. Aère."
    assert approfondi._sans_fausses_sources(humide, 2) == humide


# --------------------------------------------------------------------------- 6. ce qui s'entend
def test_nombres_comme_on_les_dit():
    cas = {"Elle coûte 2 349 € chez eux.": "Elle coûte 2349 euros chez eux.", "Compte 10-15 min.": "Compte 10 à 15 minutes.", "Il ferme à 19h30, le 03/04/2026.": "Il ferme à 19 heures 30, le 3 avril 2026.",
           "Une maison à 0,25 €/kWh, 30 % de pertes": "Une maison à 0,25 euro le kilowattheure, 30 pour cent de pertes", "Appelle le 0 800 47 33 33, 24h/24.": "Appelle le 0 800 47 33 33, jour et nuit.",
           "Un SSD de 2 To à 12,50 €": "Un SSD de 2 téras à 12 euros 50", "Ils ont gagné 3-1.": "Ils ont gagné 3 à 1.", "Le 1er de la 2e série": "Le premier de la deuxième série", "de 90 m² à 21 °C": "de 90 mètres carrés à 21 degrés",
           "le modèle X-3, 1.21 et 5G": "le modèle X-3, 1.21 et 5G", "en 1885, 3 a dit oui": "en 1885, 3 a dit oui"}
    for ecrit, dit in cas.items():
        assert oral.a_dire(ecrit) == dit, (ecrit, oral.a_dire(ecrit))


def test_liste_jamais_recitee():
    t = voice.clean_for_speech("Voici comment faire :\n1. **Coupe** l'eau\n2. Dévisse le siphon.\n3. Nettoie-le\n\n- un seau\n- une clé 🔧\n\n| Outil | Prix |\n|---|---|\n| Clé | 12 € |")
    assert t.startswith("Voici comment faire : D'abord, Coupe l'eau. Ensuite, Dévisse le siphon. Puis Nettoie-le. un seau. une clé.") and "12 euros" in t and not re.search(r"[*|#🔧]|\d\.", t), t
    assert voice.clean_for_speech("C'est prouvé [1], [2, 3] (source : 4).") == "C'est prouvé,." or "[" not in voice.clean_for_speech("C'est prouvé [1], [2, 3] (source : 4).")


def test_jusqu_ou_parler():
    ph = [f"Phrase numéro {i}, qui dit une chose utile à savoir." for i in range(12)]
    dire = lambda n, k=5, **o: (lambda reste: (list(oral.jusque(iter(ph[:n]), k, reste=reste, **o)), reste))([])
    for n in (1, 5, 7):
        assert dire(n)[0] == ph[:n] and not dire(n)[1]                                                  # deux de plus : on finit, plutôt que de s'arrêter juste avant la fin
    dites, reste = dire(12)
    assert dites == [*ph[:5], oral.FIN_LONGUE] and reste == ph[5:]
    assert list(oral.jusque([oral.Attente("Je regarde."), *ph[:5]], 5)) == ["Je regarde.", *ph[:5]]     # l'attente ne compte pas
    longues = ["Une phrase vraiment très longue, " * 10 + "voilà." for _ in range(6)]
    assert len(list(oral.jusque(iter(longues), 5))) == 4 and list(oral.jusque(iter(longues), 5))[-1] == oral.FIN_LONGUE


class Bouche:
    """Un haut-parleur qui note ce qu'il dit, et quand."""

    def __init__(self):
        self.stop, self.dites = threading.Event(), []

    def say(self, texte):
        self.dites.append((time.monotonic(), voice.clean_for_speech(texte)))

    def say_stream(self, morceaux, on_start=None):
        for m in morceaux:
            if not self.stop.is_set():
                self.dites.append((time.monotonic(), voice.clean_for_speech(m)))
        return len(self.dites)

    @property
    def tout(self):
        return " ".join(t for _, t in self.dites)


def canal(c):
    from jarvis.__main__ import VoiceChannel
    v = VoiceChannel(c, Bouche(), None, lambda *a: None)
    c.default = v
    return v


def test_a_la_voix_de_bout_en_bout():
    c = coeur()
    c.reset()
    v = canal(c)
    with Toile(moteur=0.2):
        OLLAMA.neuf(PLAN, repond_chaudiere)
        t0 = time.monotonic()
        rep = v.ask(CHAUDIERE)
    b = v.speaker
    assert b.dites[0][0] - t0 < 0.5 and b.dites[0][1] in consignes.ATTENTES["panne"], b.dites[:2]
    assert b.tout.endswith("Elle affiche combien, là ?") and "Sous 1 bar" in b.tout and "Pourquoi" not in b.tout and "Lis le manomètre" not in b.tout and oral.FIN_LONGUE not in b.tout, b.tout
    assert b.tout.count("Regarde d'abord la pression") == 1 and "# Ta chaudière" in rep and not v.rest                # dit une fois, le détail à l'écran


def test_reponse_longue_a_la_voix():
    c = coeur()
    c.reset()
    c.config["assistant"]["reponses"] = "conversation"
    v = canal(c)
    ph = [f"Voici la raison numéro {i}, qui tient en une phrase." for i in range(1, 13)]
    OLLAMA.neuf(" ".join(ph[:7]))
    v.ask("tu penses quoi de la Bretagne en hiver ?")
    assert v.speaker.tout == " ".join(ph[:7]) and not v.rest                                            # jamais coupée deux phrases avant la fin
    v.speaker.dites.clear()
    OLLAMA.neuf(" ".join(ph))
    v.ask("et de la Normandie au printemps, tu en penses quoi ?")
    assert v.speaker.tout.endswith(oral.FIN_LONGUE) and v.rest == " ".join(ph[5:]) and ph[4] in v.speaker.tout, v.speaker.tout
    v.speaker.dites.clear()
    c.brain.ask_vrai = c.brain.ask
    c.brain.ask = lambda t: (c.brain.on_text("Je trouve ça beau. Et puis il y a la mer qui"), "Je trouve ça beau.")[1]
    v.ask("tu aimes la mer ?")
    assert v.speaker.tout == "Je trouve ça beau.", v.speaker.tout                                       # un bout de phrase resté en l'air n'est pas dit
    c.brain.ask = c.brain.ask_vrai


def test_phrase_d_attente_dans_le_flux():
    f = voice.SentenceFeed()
    f.feed("Alors, ")
    f.feed(oral.Attente("Je regarde ça. "))
    f.feed("moi je prendrais le premier, parce qu'il est plus solide et qu'il se répare sans démonter tout le mur. Voilà pour")
    f.finir("Alors, moi je prendrais le premier, parce qu'il est plus solide et qu'il se répare sans démonter tout le mur.")
    f.close()
    pieces = list(f)
    assert pieces[0] == "Je regarde ça. " and "".join(pieces[1:]).strip().endswith("tout le mur.") and "Voilà" not in f.text(), pieces


# --------------------------------------------------------------------------- 7. autour
def test_adressee_a_elle():
    for p in ("creuse un peu", "va chercher des solutions sur internet", "reviens à ce que tu disais sur le poêle", "réfléchis bien, il vaut mieux louer ou acheter ?", "va voir sur les forums"):
        assert adresse.pour_elle(p, config=CFG)[0], (p, adresse.pour_elle(p, config=CFG))


def test_reglages_ecrits():
    texte = (Path(__file__).resolve().parent.parent / "config.yaml").read_text(encoding="utf-8")
    assert re.search(r"(?m)^  approfondi: true", texte) and re.search(r"(?m)^  fenetre_auto: true", texte)
    assert C.DEFAULTS["cerveau"]["approfondi"] is True and C.DEFAULTS["cerveau"]["fenetre_auto"] is True


def test_banc_de_conversation_coherent():
    """Les contrôles du banc (tests/banc_conversation.py) acceptent une bonne réponse et refusent les mauvaises."""
    import banc_conversation as banc
    assert len(banc.CAS) == 30 and banc.verifie() == 0


def test_banc_par_le_vrai_chemin():
    """Un dialogue suivi et une panne, joués comme avec un vrai modèle : effort, recherches, fil, contrôles."""
    import banc_conversation as banc
    b = brain.OllamaBrain(cfg())
    for nom, appels in (("chauffage", 5), ("chaudiere", 2)):
        bonnes = list(banc.CAS[nom]["bonnes"])
        rep = lambda corps: PLAN if "prépare tes recherches" in corps["messages"][-1]["content"] else bonnes.pop(0)      # noqa: B023
        OLLAMA.neuf(*[rep] * 12)
        r = banc.passe(b, nom)
        assert r["juste"] and r["note"] == 100 and len(OLLAMA.demandes) == appels, (nom, r["controles"], len(OLLAMA.demandes))
    OLLAMA.neuf(*["Bonne question ! N'hésite pas à consulter un professionnel. Autre chose ?"] * 6)
    r = banc.passe(b, "chauffage")
    assert not r["juste"] and r["note"] < 80, r["note"]


if __name__ == "__main__":
    import traceback
    rates = 0
    for nom, f in list(globals().items()):
        if nom.startswith("test_") and callable(f):
            try:
                f()
                print("ok ", nom)
            except Exception as e:
                rates += 1
                traceback.print_exc()
                print("ECHEC", nom, type(e).__name__, str(e)[:300])
    print("TOUS LES TESTS PASSENT" if not rates else f"{rates} échec(s)")
    sys.exit(1 if rates else 0)
