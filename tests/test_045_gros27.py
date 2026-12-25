"""Jarvis 0.45 « le modèle le plus intelligent possible » : intelligence max (grand.py), « installe le meilleur modèle »
(outils/meilleur_modele.py, grand_voix.py). Faux Ollama qui a une vraie carte de 16 Go. Lancer : python tests/test_045_gros27.py"""
import contextlib
import copy
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "outils"), str(ROOT / "tests")):
    sys.path.insert(0, p)

from jarvis import brain as B, config as C, direct, grand as G, grand_voix as V, local, orchestre, ressources as R, temoin  # noqa: E402
from jarvis.tools.registry import TOOLS, execute, familles, runtime  # noqa: E402
import essai_modeles as E  # noqa: E402
import meilleur_modele as M  # noqa: E402

G26, G12, Q4 = "gemma4:26b-a4b-it-qat", "gemma4:12b-it-qat", "qwen3.5:4b-q4_K_M"
HF = "hf.co/ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF:Qwen3.8-27B-GSQ-RCO-"
Q27, Q27S, GRAS = "jarvis/qwen3.8:27b-iq3_xxs", "jarvis/qwen3.8:27b-iq3_s", "qwen3.8:27b-q4_K_M"
TOTAL = 16303


def cfg_(url="", **cerveau):
    """Les réglages d'origine, sans rien de ce PC-ci."""
    cfg = {**copy.deepcopy(C.DEFAULTS), "ressources": {}, "creation": {}}
    cfg["cerveau"]["profils"] = {n: dict(p) for n, p in C.PROFILS.items()}
    cfg["cerveau"]["profils"]["generaliste"]["modele"] = G12        # repris tout seul parmi ses modèles, pas nommé par lui
    cfg["cerveau"].update(fournisseur="ollama", profil="generaliste", modeles_repris=[f"generaliste : {G12}"],
                          **({"ollama_url": url} if url else {}), **cerveau)
    return cfg


# --------------------------------------------------------------------------- un Ollama avec sa carte graphique
class Monde:
    """Ce qui est installé, chargé, téléchargeable ; la place prise dépend des poids, de la fenêtre et du brouillon."""

    def __init__(self, installes=(), charges=(), autres=2600, disque=200.0, brouillon=300):
        self.ligne = {G26: self.fiche(14100, "a", 1159, outils=True), G12: self.fiche(6866, "b", outils=True), Q4: self.fiche(3150, "c", outils=True)}
        for v, mo, n in (("IQ3_S-mtp.gguf", 11559, "f"), ("IQ3_XXS-mtp.gguf", 9959, "9")):
            self.ligne[HF + v] = self.fiche(mo, n, 885)                 # Hugging Face : gabarit sans outils
        self.ligne[GRAS] = self.fiche(17166, "8", outils=True)
        self.ligne["hf.co/SC117/gemma-4-26B-A4B-it-qat-heretic-GGUF:UD-Q4_K_XL"] = self.fiche(13589, "7", 1130)
        self.ligne["hf.co/huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF:Huihui-Qwen3.8-27B-abliterated-GSQ-RCO-IQ3_XXS-mtp.gguf"] = \
            self.fiche(9959, "6", 885)
        self.modeles = {n: dict(self.ligne[n]) for n in installes}
        self.charges, self.total, self.autres, self.disque0, self.brouillon = {}, TOTAL, autres, disque, brouillon
        self.pannes, self.journal, self.vieux, self.genere, self.muets = [], [], False, False, set()
        self.sur_pull = lambda nom, i: None
        for n in charges:
            self.charger(n, 8192)
        self.journal.clear()

    @staticmethod
    def fiche(mo, lettre, proj=0, outils=False):
        return {"mo": mo, "blob": lettre * 64, "proj": proj, "outils": outils, "renderer": "", "parser": "", "params": {}}

    def disque(self):
        blobs = {m["blob"]: m["mo"] + m["proj"] for m in self.modeles.values()}
        return self.disque0 - sum(blobs.values()) * R.MO / 1e9

    def charger(self, nom, ctx):
        m = self.modeles[nom]
        if nom in self.charges and self.charges[nom]["ctx"] == ctx:
            return
        besoin = m["mo"] + m["proj"] + ctx * 72 // 1000 + 350 + (self.brouillon if m["params"].get("draft_num_predict") else 0)
        libre = self.total - self.autres - 1024
        if besoin + sum(c["mo"] for n, c in self.charges.items() if n != nom) > libre:
            self.charges = {}                                           # Ollama chasse les autres
        self.charges[nom] = {"ctx": ctx, "mo": besoin, "part": min(1.0, libre / besoin)}
        self.journal.append(("charge", nom, ctx))

    def utilise(self):
        return int(self.autres + sum(c["mo"] * c["part"] for c in self.charges.values()))


class Ollama(BaseHTTPRequestHandler):
    m: Monde

    def log_message(self, *a):
        pass

    def _json(self, d, code=200):
        raw = json.dumps(d).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        m = Ollama.m
        if self.path == "/api/ps":
            return self._json({"models": [{"name": n, "size": c["mo"] * R.MO, "size_vram": int(c["mo"] * c["part"] * R.MO), "context_length": c["ctx"]}
                                          for n, c in m.charges.items()]})
        if self.path == "/api/tags":
            return self._json({"models": [{"name": n, "size": (x["mo"] + x["proj"]) * R.MO, "digest": n} for n, x in m.modeles.items()]})
        self._json({"version": "0.40.26"})

    def do_DELETE(self):
        nom = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
        Ollama.m.journal.append(("delete", nom))
        Ollama.m.charges.pop(nom, None)
        self._json({}, 200 if Ollama.m.modeles.pop(nom, None) else 404)

    def do_POST(self):
        m = Ollama.m
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        nom = b.get("model", "")
        if self.path == "/api/pull":
            return self.pull(m, nom)
        if self.path == "/api/create":
            return self.create(m, nom, b)
        if nom not in m.modeles:
            return self._json({"error": f"model '{nom}' not found"}, 404)
        x = m.modeles[nom]
        if self.path == "/api/show":
            return self._json({"modelfile": f"# Modelfile\nFROM /pas/la/models/blobs/sha256-{x['blob']}\nPARAMETER stop <think>\n", "renderer": x["renderer"],
                               "capabilities": ["completion"] + (["tools"] if x["outils"] else []) + (["vision"] if x["proj"] else [])})
        if b.get("keep_alive") == 0:
            m.charges.pop(nom, None)
            m.journal.append(("decharge", nom))
            return self._json({"done": True})
        m.charger(nom, (b.get("options") or {}).get("num_ctx", 4096))
        if self.path == "/api/generate":
            return self._json({"response": "", "done": True})
        q = next((z["content"] for z in reversed(b["messages"]) if z["role"] == "user"), "").lower()
        dit = "C'est Canberra." if "australie" in q else "On te rend 27,50 euros." if "ciment" in q and nom != G12 else "Je ne sais pas."
        msg = {"role": "assistant", "content": dit}
        if "lyon" in q and b.get("tools") and x["outils"] and nom not in m.muets:
            msg = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "meteo", "arguments": {"ville": "Lyon"}}}]}
        self._json({"message": msg, "done": True, "eval_count": 40, "eval_duration": int(5e8), "prompt_eval_count": 100, "prompt_eval_duration": 1})

    def pull(self, m, nom):
        m.journal.append(("pull", nom))
        self.send_response(200)
        self.end_headers()
        panne = m.pannes.pop(0) if m.pannes else ("" if nom in m.ligne else "pull model manifest: file does not exist")
        lignes = [{"status": "pulling manifest"}]
        x = m.ligne.get(nom)
        for i in range(1, 5) if x else ():
            if panne and i == 3:
                break
            lignes.append({"status": "pulling", "digest": "sha256:" + x["blob"], "total": x["mo"] * R.MO, "completed": x["mo"] * R.MO * i // 4})
        lignes.append({"error": panne} if panne and panne != "coupe" else {"status": "success"})
        with contextlib.suppress(OSError):
            for i, ligne in enumerate(lignes if panne != "coupe" else lignes[:-1]):
                m.sur_pull(nom, i)
                self.wfile.write(json.dumps(ligne).encode() + b"\n")
                self.wfile.flush()
            if not panne:
                m.modeles[nom] = dict(x)

    def create(self, m, nom, b):
        m.journal.append(("create", nom, b.get("renderer"), "from" if "from" in b else "files", dict(b.get("parameters") or {})))
        if m.vieux and "draft_num_predict" in (b.get("parameters") or {}):
            return self._json({"error": "unknown parameter 'draft_num_predict'"}, 400)
        if b.get("renderer") not in ("qwen3.8", "qwen3.5", "gemma4"):
            return self._json({"error": "unknown renderer"}, 400)
        if "from" in b:
            if b["from"] not in m.modeles:
                return self._json({"error": "not found"}, 404)
            x = dict(m.modeles[b["from"]])
        else:
            blob = next(iter(b["files"].values())).removeprefix("sha256:")
            x = next((dict(z, proj=0) for z in [*m.modeles.values(), *m.ligne.values()] if z["blob"] == blob), None)
            if x is None:
                return self._json({"error": "blob not found"}, 400)
        m.charges.pop(nom, None)                                        # recréé : à recharger
        m.modeles[nom] = {**x, "renderer": b["renderer"], "parser": b["parser"], "params": dict(b["parameters"]),
                          "outils": f"{nom}|{b['renderer']}" not in m.muets}
        self._json({"status": "success"})


@contextlib.contextmanager
def monde(**k):
    """Le faux Ollama, sa carte, un dossier data neuf ; ComfyUI fermé."""
    m = Ollama.m = Monde(**k)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    avant = [(o, n, getattr(o, n)) for o, n in ((R, "cartes"), (R, "ram_libre_mo"), (R, "comfy_genere"), (G, "comfy_ouvert"), (M, "disque_libre"),
                                                (E, "liberer_comfy"), (local, "reglage_pose"), (C, "DATA"), (time, "sleep"), (temoin, "jouer"))]
    R.cartes = lambda cache=0: [{"nom": "RTX 5080 Laptop", "total": m.total, "utilise": m.utilise()}]
    R.ram_libre_mo = lambda: 16000
    R.comfy_genere = lambda config: m.genere
    G.comfy_ouvert = lambda config: m.genere or getattr(m, "ouvert", False)
    M.disque_libre = lambda config: m.disque()
    E.liberer_comfy = lambda config: None
    local.reglage_pose = lambda nom: ""
    m.sons = []
    temoin.jouer = lambda nom, config=None: m.sons.append(nom)
    vrai = time.sleep
    time.sleep = lambda s: vrai(min(s, 0.02))
    with tempfile.TemporaryDirectory() as d:
        C.DATA = Path(d)
        neuf()
        try:
            yield m, cfg_(f"http://127.0.0.1:{srv.server_address[1]}"), Path(d)
        finally:
            vrai(0.05)
            for o, n, v in avant:
                setattr(o, n, v)
            srv.shutdown()
            neuf()


def neuf():
    R._tailles.update(t=0.0, mo={}), R._debits.update(lu=None, d={}), R._ignore.clear(), R._essais.clear(), R._repos.clear()
    R._vu_comfy.update(t=0.0, gen=False, ferme={}), R.dernier.clear(), R._moe_vu.clear()
    G._comfy.update(etat="", t=0.0, actif=0.0, jeu=False), G._charge.update(nom="", t=0.0), G._dit.update(etat=""), G._vie.update(t=0.0)
    G._reponses["n"] = 0
    G._voix.set(), G._file.clear()
    V._vu.update(t=0.0, arret=0.0)
    V._suivi = None


def attendre(cond, maxi=5.0):
    fin = time.monotonic() + maxi
    while not cond() and time.monotonic() < fin:
        time.sleep(0.01)
    return cond()


class Coeur:
    """Le cœur de Jarvis, réduit à ce que touchent ces modules."""
    hermes_actif, etat = False, "repos"

    def __init__(self, config, brain=None):
        self.config, self.brain, self.dits, self.faits, self.chauffes = config, brain, [], [], 0

    def notify(self, m): self.dits.append(m)
    def emit(self, k, t): self.faits.append((k, t))
    def warm(self): self.chauffes += 1


def essai(notes, arret=""):
    """À la place des mesures : {modèle: (juste sur 29, jetons/s)} ; vérifie que chacun est mesuré avec sa fenêtre."""
    def f(cfg, minutes, noms, dire=print):
        essai.noms, essai.fenetres = list(noms), dict(cfg["cerveau"]["fenetres"])
        assert not Ollama.m.charges, "rien ne doit rester chargé avant l'essai"
        res = [{"nom": n, "mo": 9000, "juste": notes[n][0], "prevus": 29, "faits": 0 if arret else 29, "premier": 0.6, "debit": notes[n][1],
                "vides": 0, "chinois": 0, "rates": [], "note": ""} for n in noms]
        M._ecrire("essai-modeles.json", {"date": time.time(), "resultats": res, "conseil": {"principal": noms[0], "change": True}})
        return {"resultats": res, "arret": arret, "conseil": {}, "phrase": ""}
    return f


@contextlib.contextmanager
def essayer(notes, arret=""):
    vrai, E.essayer = E.essayer, essai(notes, arret)
    try:
        yield
    finally:
        E.essayer = vrai


muet = lambda *a, **k: None         # noqa: E731


# --------------------------------------------------------------------------- 1. le montage
def test_le_gros_prend_la_carte_quand_comfyui_est_ferme():
    with monde(installes=(G26, G12, Q4), charges=(Q4,)) as (m, cfg, d):
        assert G.mode(cfg) == "max" and G.cible(cfg) == (G26, 16384)
        p = R.choix_modele(cfg, G12, 8192)              # pas encore là : le petit répond tout de suite, le gros arrive
        assert (p["modele"], p["contexte"], p["precharger"], p["fenetre"], p["seul"]) == (Q4, 8192, G26, 16384, G26), p
        assert G.avant_charge(cfg, G26) and not m.charges, m.charges            # le résident lui laisse toute la carte
        m.charger(G26, 16384)
        p = R.choix_modele(cfg, G12, 8192)
        assert (p["modele"], p["contexte"], p["precharger"]) == (G26, 16384, ""), p
        assert "Gemma 4 26b répond" in G.etat_dit(cfg), G.etat_dit(cfg)


def test_27_milliards_compact_seulement():
    with monde(installes=(G12, Q4, GRAS), charges=(Q4,)) as (m, cfg, d):
        assert G.cible(cfg) == ("", 0) and R.choix_modele(cfg, G12, 8192)["precharger"] == G12      # 18 Go : jamais d'office
        m.modeles[Q27] = {**m.ligne[HF + "IQ3_XXS-mtp.gguf"], "proj": 0, "outils": True}
        R._tailles.update(t=0.0)
        assert G.cible(cfg) == (Q27, 16384)
        assert R.chargeable(cfg, Q27, 16384, seul=True)[:2] == (True, 1.0), R.chargeable(cfg, Q27, 16384, seul=True)
        m.modeles[G26] = dict(m.ligne[G26])
        R._tailles.update(t=0.0)
        assert G.cible(cfg)[0] == G26                   # le mieux noté en français d'abord…
        cfg["cerveau"]["grand"] = Q27
        assert G.cible(cfg)[0] == Q27 and R.choisi(cfg, Q27) == 1           # … sauf si la mesure ou JB en a décidé autrement


def test_le_choix_de_jb_passe_avant():
    with monde(installes=(G26, G12, Q4, "qwen3.5:4b-q4_K_M")) as (m, cfg, d):
        for r in ({"intelligence": "equilibre"}, {"grand": "non"}, {"grand": False}, {"profil": "rapide"}, {"profil": "gros"}, {"choix_auto": False}):
            c = copy.deepcopy(cfg)
            c["cerveau"].update(r)
            assert G.cible(c) == ("", 0), r
        c = copy.deepcopy(cfg)
        c["cerveau"]["modeles_repris"] = []             # Gemma 4 12b, nommé par lui dans ses réglages
        assert G.cible(c) == ("", 0) and "que tu as choisi" in G.etat_dit(c)
        c["cerveau"]["grand"] = G26                     # il a aussi demandé le gros : les deux se suivent
        assert G.cible(c)[0] == G26
        os.environ["JARVIS_OLLAMA_MODELE"] = G12
        try:
            assert G.cible(cfg) == ("", 0)
        finally:
            os.environ.pop("JARVIS_OLLAMA_MODELE")


def test_comfyui_ouvert_genere_ferme():
    with monde(installes=(G26, G12, Q4), charges=()) as (m, cfg, d):
        now = time.time()
        m.charger(G26, 16384)
        assert G.regarder_comfy(cfg, now) == "ferme" and not G.comfy_en_usage(cfg, now)
        m.genere = True
        p = R.choix_modele(cfg, G12, 8192)
        assert p["modele"] == Q4 and p["raison"] == "comfyui" and not p["precharger"], p          # il génère : le petit
        assert G.regarder_comfy(cfg, now) == "genere" and "ComfyUI génère" in G.etat_dit(cfg)
        m.genere, m.ouvert, m.charges = False, True, {}
        assert G.regarder_comfy(cfg, now + 5) == "ouvert" and G.comfy_en_usage(cfg, now + 5)      # il vient de servir : la carte est à lui
        assert R.choix_modele(cfg, G12, 8192)["precharger"] != G26      # au plus le 12 milliards d'avant, s'il tient à côté
        G.regarder_comfy(cfg, now + 200)
        assert not G.comfy_en_usage(cfg, now + 200)     # trois minutes sans rien faire : le gros peut revenir
        cfg["ressources"]["comfy_repos_s"] = 0
        assert G.comfy_en_usage(cfg, now + 9999)        # 0 = jamais tant qu'il est ouvert


def test_un_jeu_en_plein_ecran_a_la_carte():
    with monde(installes=(G26, G12, Q4)) as (m, cfg, d):
        core, vrai = Coeur(cfg), G.jeu
        m.charger(G26, 16384)
        G.tour(core, {"modeles": local.loaded(cfg)})
        try:
            G.jeu = lambda: True
            G.tour(core, {"modeles": local.loaded(cfg)})
            assert G26 not in m.charges and core.chauffes == 1 and "Un jeu occupe l'écran" in G.etat_dit(cfg), G.etat_dit(cfg)
            G._comfy["actif"] -= 900
            G.tour(core, {"modeles": local.loaded(cfg)})
            assert G.comfy_en_usage(cfg) and core.chauffes == 1                                   # tant qu'il joue, le gros ne revient pas
            G.jeu = lambda: False
            G.tour(core, {"modeles": local.loaded(cfg)})
            assert not G.comfy_en_usage(cfg) and core.chauffes == 2
        finally:
            G.jeu = vrai
        assert G.jeu() is False                         # hors de Windows : rien à demander


def test_jamais_au_milieu_d_une_reponse():
    with monde(installes=(G26, G12, Q4), charges=()) as (m, cfg, d):
        m.charger(G26, 16384)
        fil = threading.Thread(target=G.laisser_la_place, args=(cfg, G26), daemon=True)
        with G.en_reponse():
            fil.start()
            time.sleep(0.02), time.sleep(0.02), time.sleep(0.02)
            assert G26 in m.charges, "le gros est parti au milieu de la réponse"
            assert not G.attendre_calme(0.05)
        fil.join(3)
        assert G26 not in m.charges
        parti = threading.Event()
        with G.en_reponse():                            # et il ne revient pas non plus pendant une réponse
            threading.Thread(target=lambda: (G.avant_charge(cfg, G26), parti.set()), daemon=True).start()
            assert not parti.wait(0.15)
        assert parti.wait(3)
        assert B.OllamaBrain.ask.__wrapped__            # chaque demande au cerveau local est protégée ainsi


def test_whisper_d_abord():
    with monde(installes=(G26, G12, Q4), charges=(Q4,)) as (m, cfg, d):
        fait = []
        G.voix_attendue(cfg)
        threading.Thread(target=lambda: fait.append(G.avant_charge(cfg, G26)), daemon=True).start()
        time.sleep(0.02), time.sleep(0.02), time.sleep(0.02)
        assert not fait and Q4 in m.charges             # Whisper n'a pas encore sa place : le gros attend
        G.voix_prete()
        assert attendre(lambda: fait == [True]) and not m.charges
        m.autres = 1500
        m.charger(G26, 16384)                           # laissé là par la session d'avant : la carte est pleine
        G.voix_attendue(cfg)
        assert attendre(lambda: G26 not in m.charges), "Whisper serait tombé sur le processeur"
        G.voix_prete()


def test_le_temoin_l_annonce():
    with monde(installes=(G26, G12, Q4)) as (m, cfg, d):
        avant, runtime.core = runtime.core, Coeur(cfg)
        try:
            assert not G.annoncer(cfg, "grand", G26)                                              # au démarrage : rien
            assert G.annoncer(cfg, "petit") and attendre(lambda: m.sons == ["petit"]) and not G.annoncer(cfg, "petit")
            G.apres_charge(cfg, G26)
            assert attendre(lambda: m.sons == ["petit", "grand"]), m.sons
            assert ("modele", "grand " + G26) in runtime.core.faits and not runtime.core.dits     # deux notes, jamais de phrase
            assert {"grand", "petit"} <= set(temoin.SONS)
        finally:
            runtime.core = avant


def test_surveillance_ouvre_ferme_prolonge():
    with monde(installes=(G26, G12, Q4)) as (m, cfg, d):
        core, snap = Coeur(cfg), lambda: {"modeles": local.loaded(cfg)}
        m.charger(G26, 16384)
        G.tour(core, snap())
        m.journal.clear()
        G._vie["t"] = 0.0
        G.tour(core, snap())
        assert not core.chauffes and G26 in m.charges and G._vie["t"]                             # prolongé, pas rechargé
        E.etat(en_cours=True)
        m.ouvert = True
        G.tour(core, snap())
        assert G26 in m.charges                         # pendant une mesure, la surveillance ne touche à rien
        E.etat(en_cours=False)
        G._comfy["etat"] = "ferme"
        G.tour(core, snap())
        assert G26 not in m.charges and core.chauffes == 1                                        # ComfyUI s'ouvre : la carte est à lui
        m.ouvert = False
        G.tour(core, snap())
        assert core.chauffes == 2                       # il se ferme : le gros revient en fond
        m.charger(G26, 16384)
        G.fermer(cfg)
        assert G26 not in m.charges                     # Jarvis se ferme : la carte est rendue


def test_chaque_gros_garde_sa_fenetre():
    with monde(installes=(G12, Q4)) as (m, cfg, d):
        m.modeles[Q27] = {**m.ligne[HF + "IQ3_XXS-mtp.gguf"], "proj": 0, "outils": True}
        cfg["cerveau"].update(grand=Q27, fenetres={Q27: 12288})
        cfg["cerveau"]["profils"]["gros"]["modele"] = Q27
        assert G.cible(cfg) == (Q27, 12288) and C.profile(cfg, "gros")["contexte"] == 12288 and C.profile(cfg)["contexte"] == 16384
        m.charger(Q27, 12288)
        m.journal.clear()
        assert orchestre._ollama(cfg, Q27, "salut", "", False)                                    # documents longs
        assert not B.deleguer_local(cfg, "salut").startswith("ERREUR")                            # étape confiée au gros
        assert ("charge", Q27, 12288) not in m.journal and [j for j in m.journal if j[0] == "charge"] == [], m.journal
        cfg["cerveau"]["profils"]["gros"]["modele"] = "absent:30b"
        B.deleguer_local(cfg, "salut")                  # pas de gros : le modèle du profil actif, avec SA fenêtre
        assert m.journal[-1] == ("charge", G12, 16384), m.journal
        E.etat(en_cours=True)                           # pendant un essai : le modèle chargé répond, sans changer de fenêtre
        m.charger(Q27, 12288)
        p = R.choix_modele(cfg, G12, 8192)
        assert (p["modele"], p["contexte"]) == (Q27, 12288), p


def test_le_cerveau_parle_au_gros_comme_il_faut():
    with monde(installes=(G12, Q4)) as (m, cfg, d):
        m.modeles[Q27] = {**m.ligne[HF + "IQ3_XXS-mtp.gguf"], "proj": 0, "outils": True}
        cfg["cerveau"]["grand"] = Q27
        cfg["cerveau"]["profils"]["generaliste"]["modele"] = G12
        m.charger(Q27, 16384)
        b = B.OllamaBrain({**C.load_config(), "cerveau": cfg["cerveau"], "ressources": {}, "creation": {}}, muet)
        b._choose()
        s = b._speed()
        assert b.model == Q27 and s["options"]["num_ctx"] == 16384 and s["keep_alive"] == "30m" and s["think"] is False, s
        b._complexe = True
        assert b._speed()["think"] == "low"             # « medium » réfléchit deux mille jetons avant de répondre
        m.genere = True
        b._choose()
        assert b.model == Q4 and b._speed()["options"]["num_ctx"] == 8192 and b._speed()["keep_alive"] == -1, b._speed()


def test_reprise_de_ce_qui_est_installe():
    with monde(installes=(G12, Q4)) as (m, cfg, d):
        m.modeles[Q27] = {**m.ligne[HF + "IQ3_XXS-mtp.gguf"], "proj": 0, "outils": True}
        local.adopt(cfg)
        p = {n: x["modele"] for n, x in cfg["cerveau"]["profils"].items()}
        assert p["generaliste"] == G12 and p["gros"] == Q27 and p["developpement"] == Q27, p      # meilleur codeur, faute de modèle de code


# --------------------------------------------------------------------------- 2. l'installateur : choisir
def test_version_qui_tient_sur_la_carte():
    with monde(installes=(G12, Q4), charges=(G12, Q4)) as (m, cfg, d):
        noms = lambda **k: [c["nom"] for c in M.candidats(cfg, dire=muet, **k)]     # noqa: E731
        assert M.place_carte(cfg) == TOTAL - 2600 - 1024                            # nos propres modèles ne comptent pas
        assert noms() == [G26, Q27]
        m.autres = 6000                                 # un jeu, un navigateur gourmand : la version compacte reste proposée
        assert noms() == [G26, Q27]
        m.autres, m.ouvert = 9000, True                 # ComfyUI ouvert : ce qu'il tient, il le rendra
        assert M.place_carte(cfg) == TOTAL - 2600 - 1024
        m.autres, m.ouvert = 2600, False
        plein = M.besoin(9959, 16384)
        local.reglage_pose = lambda nom: "q8_0" if nom == "OLLAMA_KV_CACHE_TYPE" else ""
        assert plein - M.besoin(9959, 16384) == 655     # cache de conversation en 8 bits : moitié moins
        local.reglage_pose = lambda nom: "512" if nom == "LLAMA_ARG_FIT_TARGET" else ""
        assert M.place_carte(cfg) == TOTAL - 2600 - 512
        local.reglage_pose = lambda nom: ""
        R.cartes = lambda cache=0: [{"nom": "RTX 4070", "total": 12282, "utilise": 2600}]
        assert noms() == [G26]                          # 12 Go : aucun dense n'entre, celui à experts reste
        R.cartes = lambda cache=0: [{"nom": "RTX 5090", "total": 24463, "utilise": 2600}]
        assert noms()[1] == Q27S
        m.modeles[Q27] = {**m.ligne[HF + "IQ3_XXS-mtp.gguf"]}
        assert noms()[1] == Q27                         # déjà installé : pas de nouveau téléchargement pour un peu mieux
        assert len(noms(tous=True)) == 4 and [n.split(":")[0] for n in noms(sans_filtre=True)] == ["jarvis/gemma4-heretic", "jarvis/qwen3.8-abliterated"]
        R.cartes = lambda cache=0: []
        assert "NVIDIA" in M.refus(cfg)


def test_installation_complete():
    with monde(installes=(G12, Q4), charges=(Q4,)) as (m, cfg, d), essayer({G26: (27, 60.0), Q27: (26, 40.0), G12: (23, 70.0)}):
        lignes = []
        out = M.installer(cfg, dire=lignes.append)
        assert [j[1] for j in m.journal if j[0] == "pull"] == [G26, HF + "IQ3_XXS-mtp.gguf"]
        cree = next(j for j in m.journal if j[0] == "create")
        assert cree[1:4] == (Q27, "qwen3.8", "files") and cree[4]["draft_num_predict"] == 2 and "<think>" not in cree[4]["stop"], cree
        assert m.modeles[Q27]["parser"] == "qwen3.5" and m.modeles[Q27]["proj"] == 0              # texte seul : deux Go de carte gagnés
        assert HF + "IQ3_XXS-mtp.gguf" not in m.modeles and Q27 in m.modeles                            # le nom d'origine est parti, pas les poids
        assert essai.noms == [G26, Q27, G12] and essai.fenetres == {G26: 16384, Q27: 16384}
        assert out["gagnant"] == G26 and out["code"] == Q27 and out["perdants"] == [], out
        garde = json.loads((d / "reglages_voix.json").read_text(encoding="utf-8"))["cerveau"]
        assert garde["grand"] == G26 and garde["intelligence"] == "max" and garde["profils"]["developpement"]["modele"] == Q27, garde
        assert "generaliste" not in garde["profils"]    # son modèle à lui n'est pas touché
        assert list(m.charges) == [Q4] and not R.essai_en_cours()                                 # comme avant
        assert out["phrase"].startswith("Le meilleur sur ton PC : Gemma 4 26b, 93 % de juste, premier mot en 0,6 seconde. Il répond dès que ComfyUI"), out["phrase"]
        assert "Qwen 3.8 27b 90 %" in out["phrase"] and "« passe en mode développement »" in out["phrase"]
        texte = "\n".join(lignes)
        assert "RENDERER qwen3.8" in texte and "PARAMETER stop <|im_end|>" in texte and "%" in texte, texte
        assert json.loads((d / "essai-modeles.json").read_text(encoding="utf-8"))["conseil"] == {}    # « applique les modèles » n'y touche pas


def test_le_plus_juste_gagne_et_le_bruit_ne_compte_pas():
    r = lambda n, j, deb=50.0, **k: {"nom": n, "juste": j, "prevus": 29, "faits": 29, "premier": 0.6, "debit": deb, "vides": 0, "chinois": 0, **k}  # noqa: E731
    cfg = cfg_()
    d = lambda *rs: (M.departager(cfg, list(rs), [G26, Q27, G12]) or {}).get("nom")   # noqa: E731
    assert d(r(G26, 25), r(Q27, 26), r(G12, 26)) == G26 and d(r(G26, 22), r(Q27, 26), r(G12, 24)) == Q27
    assert d(r(G26, 27, 6.0), r(G12, 20)) == G12        # trop lent pour la voix
    assert d(r(G26, 28, chinois=3), r(G12, 20)) == G12 and d(r(G26, 5)) is None


def test_un_dense_doit_tenir_en_entier():
    with monde(installes=(G12, Q4), brouillon=1500) as (m, cfg, d), essayer({G26: (20, 60.0), Q27: (27, 40.0), G12: (20, 70.0)}):
        out = M.installer(cfg, dire=muet)               # avec le brouillon il déborde un peu : fenêtre plus courte d'abord
        assert out["gagnant"] == Q27 and essai.fenetres[Q27] == 12288 and m.modeles[Q27]["params"]["draft_num_predict"] == 2, essai.fenetres
        assert json.loads((d / "reglages_voix.json").read_text(encoding="utf-8"))["cerveau"]["fenetres"] == {Q27: 12288}
        assert G.cible(cfg) == (Q27, 12288)
    with monde(installes=(G12, Q4), brouillon=2000) as (m, cfg, d), essayer({G26: (20, 60.0), Q27: (27, 40.0), G12: (20, 70.0)}):
        M.installer(cfg, dire=muet)                     # un gros brouillon : on s'en passe, la conversation garde sa place
        assert essai.fenetres[Q27] == 16384 and "draft_num_predict" not in m.modeles[Q27]["params"]
        assert "fenetres" not in json.loads((d / "reglages_voix.json").read_text(encoding="utf-8"))["cerveau"]
    with monde(installes=(G12, Q4)) as (m, cfg, d), essayer({G26: (20, 60.0), Q27: (27, 40.0), G12: (20, 70.0)}):
        m.total, m.ligne[HF + "IQ3_S-mtp.gguf"]["mo"] = 17500, 16000          # une carte plus grande, mais plus lourd que prévu
        M.installer(cfg, dire=muet)
        assert Q27 in m.modeles and Q27S not in m.modeles and HF + "IQ3_S-mtp.gguf" not in m.modeles, list(m.modeles)
        assert set(M.poses()) == {G26, Q27}


def test_gabarit_inconnu_brouillon_inconnu_outil_muet():
    with monde(installes=(G12, Q4)) as (m, cfg, d), essayer({G26: (20, 60.0), Q27: (27, 40.0), G12: (20, 70.0)}):
        m.vieux, m.muets = True, {f"{Q27}|qwen3.8"}     # Ollama sans brouillon, et dont le premier gabarit n'appelle pas les outils
        out = M.installer(cfg, dire=muet)
        assert m.modeles[Q27]["renderer"] == "qwen3.5" and "draft_num_predict" not in m.modeles[Q27]["params"] and out["gagnant"] == Q27
    with monde(installes=(G12, Q4)) as (m, cfg, d), essayer({G26: (20, 60.0), G12: (24, 70.0)}):
        m.muets = {f"{Q27}|qwen3.8", f"{Q27}|qwen3.5"}
        out = M.installer(cfg, dire=muet)
        assert essai.noms == [G26, G12] and Q27 not in m.modeles, essai.noms                      # une copie muette ne reste pas là
        assert out["gagnant"] == G12 and "Ton modèle actuel reste le meilleur" in out["phrase"] and "n'appelle pas les outils" in out["phrase"]
        assert "Je ne change rien." in out["phrase"] and G.cible(cfg) == ("", 0)                  # le 26b installé ne prend pas sa place
        assert [p["nom"] for p in out["perdants"]] == [G26, HF + "IQ3_XXS-mtp.gguf"] and "supprime les modèles perdants" in out["phrase"]


def test_le_disque():
    with monde(installes=(G12, Q4), disque=38.5) as (m, cfg, d), essayer({Q27: (27, 40.0), G12: (20, 70.0)}):
        assert 27 < m.disque() < 29                     # 28 Go libres, 15 de marge : le premier (16) n'entre pas, le second (11) oui
        out = M.installer(cfg, dire=muet)
        assert [j[1] for j in m.journal if j[0] == "pull"] == [HF + "IQ3_XXS-mtp.gguf"] and out["gagnant"] == Q27
        assert "Gemma 4 26b demande 16 gigas" in out["phrase"], out["phrase"]
    with monde(installes=(G12, Q4), disque=30.0) as (m, cfg, d):
        try:
            M.installer(cfg, dire=muet)
            raise AssertionError("le disque est trop plein")
        except M.Arret as e:
            assert "Pas assez de place" in str(e) and "gros dossiers" in str(e), e
        assert not [j for j in m.journal if j[0] == "pull"]
        assert V.lancer(cfg, None, popen=muet).startswith("ERREUR : pas assez de place") and not M.en_cours()


def test_dossier_d_ollama():
    with monde(installes=(G12,)) as (m, cfg, d):
        assert M.dossier_ollama(cfg) == Path.home() / ".ollama" / "models"                        # le chemin de la fiche n'existe pas ici
        vrai, M.fiche = M.fiche, lambda config, nom: {"modelfile": f"FROM {d}{os.sep}blobs{os.sep}sha256-{'a' * 64}\n"}
        try:
            assert M.dossier_ollama(cfg) == d           # déplacé dans l'application : lu dans la fiche d'un modèle
        finally:
            M.fiche = vrai
    m = M.re.search(r"^FROM (.+?)[\\/]blobs[\\/]sha256", "FROM D:\\IA\\models\\blobs\\sha256-abc", M.re.M)
    assert m.group(1) == "D:\\IA\\models"


def test_coupures_et_refus_du_reseau():
    with monde(installes=(G12, Q4)) as (m, cfg, d):
        m.pannes = ["pull model manifest: file does not exist", "coupe"]
        assert M.tirer(cfg, HF + "IQ3_XXS-mtp.gguf") == "" or m.pannes == [], m.journal
        m.pannes = ["coupe", "read: connection reset by peer"]
        assert M.tirer(cfg, G26) == "" and len([j for j in m.journal if j[1] == G26]) == 3        # repris deux fois
        m.journal.clear()
        m.pannes = ["pull model manifest: 412: The model you are attempting to pull requires a newer version of Ollama."] * 3
        err = M.tirer(cfg, G26)
        assert len(m.journal) == 1 and "trop ancien" in M.dire_erreur(err)                        # inutile d'insister
        m.pannes = []
        err = M.tirer(cfg, "hf.co/personne/rien:Q4")
        assert "introuvable" in M.dire_erreur(err) and M.dire_erreur("write: no space left on device") == "le disque est plein"
        assert M.dire_erreur("ReadTimeout : 300") == "la connexion a coupé"


def test_un_telechargement_rate_n_arrete_pas_l_autre():
    with monde(installes=(G12, Q4)) as (m, cfg, d), essayer({Q27: (27, 40.0), G12: (20, 70.0)}):
        del m.ligne[G26]
        out = M.installer(cfg, dire=muet)
        assert out["gagnant"] == Q27 and "Gemma 4 26b n'a pas pu être téléchargé : il est introuvable en ligne" in out["phrase"], out["phrase"]
        del m.ligne[HF + "IQ3_XXS-mtp.gguf"], m.modeles[Q27]
        try:
            M.installer(cfg, dire=muet)
            raise AssertionError
        except M.Arret as e:
            assert "Redemande plus tard" in str(e)


def test_arret_demande():
    with monde(installes=(G12, Q4), charges=(Q4,)) as (m, cfg, d):
        m.sur_pull = lambda nom, i: (d / "meilleur-modele.stop").write_text("stop") if i == 2 else None
        try:
            M.installer(cfg, dire=muet)
            raise AssertionError
        except M.Arret as e:
            assert "rien n'a changé" in str(e) and "reprendre" in str(e)
        assert list(m.charges) == [Q4] and not (d / "reglages_voix.json").exists()


def test_la_mesure_attend_comfyui():
    with monde(installes=(G12, Q4), charges=(Q4,)) as (m, cfg, d), essayer({G26: (27, 60.0), Q27: (26, 40.0), G12: (23, 70.0)}):
        m.genere, vus = True, []
        vrai = M.etat
        M.etat = lambda **k: (vus.append(k.get("etape")), vrai(**k), setattr(m, "genere", False) if k.get("etape") == "attente" else None)
        try:
            out = M.installer(cfg, dire=muet)
        finally:
            M.etat = vrai
        assert out["gagnant"] == G26 and "telechargement" in vus and vus.index("telechargement") < vus.index("attente") < vus.index("reglage"), vus
        m.genere, avant = True, M.ATTENTE_CARTE
        M.ATTENTE_CARTE = 0
        try:
            M.installer(cfg, dire=muet)
            raise AssertionError
        except M.Arret as e:
            assert "rien ne sera retéléchargé" in str(e)
        finally:
            M.ATTENTE_CARTE = avant


def test_essai_interrompu_ne_choisit_rien():
    with monde(installes=(G12, Q4)) as (m, cfg, d), essayer({G26: (27, 60.0), Q27: (26, 40.0), G12: (23, 70.0)}, arret="ComfyUI s'est mis à générer"):
        out = M.installer(cfg, dire=muet)
        assert not out["gagnant"] and "sans rien retélécharger" in out["phrase"] and not cfg["cerveau"]["grand"]
        m.journal.clear()
        E.essayer = essai({G26: (27, 60.0), Q27: (26, 40.0), G12: (23, 70.0)})
        assert M.installer(cfg, dire=muet)["gagnant"] == G26 and not [j for j in m.journal if j[0] in ("pull", "create")]    # la 2e fois : mesure seule


def test_sans_filtre():
    h, q = "jarvis/gemma4-heretic:26b-q4_k_xl", "jarvis/qwen3.8-abliterated:27b-iq3_xxs"
    with monde(installes=(G12, Q4)) as (m, cfg, d), essayer({h: (24, 60.0), q: (27, 40.0)}):
        out = M.installer(cfg, sans_filtre=True, dire=muet)
        garde = json.loads((d / "reglages_voix.json").read_text(encoding="utf-8"))["cerveau"]
        assert out["gagnant"] == q and garde["profils"]["abliterated"]["modele"] == q and "grand" not in garde, garde
        assert m.modeles[h]["proj"] == 1130 and "« passe en mode sans filtre »" in out["phrase"]   # celui à experts garde ses yeux
        fen = garde.get("fenetres", {})                         # 16 384 est la fenêtre d'origine depuis le 21/12 : inutile de l'écrire
    assert set(fen.values()) <= {16384} and C.profile({**cfg, "cerveau": {**cfg["cerveau"], "fenetres": fen}}, "abliterated")["contexte"] == 16384


def test_perdants_jamais_les_modeles_de_jb():
    with monde(installes=(G12, Q4, GRAS)) as (m, cfg, d), essayer({G26: (27, 60.0), Q27: (20, 40.0), G12: (23, 70.0)}):
        M.finir(M.installer(cfg, dire=muet), muet)
        p = M.perdants(cfg)
        assert [x["nom"] for x in p] == [Q27] and p[0]["role"], p                                 # GRAS et G12 sont à lui
        t, questions, (avant, rt) = TOOLS["meilleur_modele"], [], (runtime.config, runtime.confirm)
        runtime.config = cfg
        try:
            runtime.confirm = lambda q, *a: questions.append(q) or False
            assert execute("meilleur_modele", {"action": "supprimer_perdants"}).startswith("Action annulée") and Q27 in m.modeles
            assert questions == ["Je supprime Qwen 3.8 27b, qui sert au mode développement ? Ça libère 11,4 gigas."], questions
            runtime.confirm = lambda q, *a: True
            dit = execute("meilleur_modele", {"action": "supprimer_perdants"})
            assert dit.startswith("Supprimé : Qwen 3.8 27b. 10,4 gigas") and set(m.modeles) == {G26, G12, Q4, GRAS}, dit
            assert "Rien à supprimer" in execute("meilleur_modele", {"action": "supprimer_perdants"})   # sans question : il n'y a rien
            assert t.always and 0 < len(t.court) <= 140
        finally:
            runtime.config, runtime.confirm = avant, rt


def test_programme_entier():
    """Comme le lance le .bat, avec les vraies mesures (questions courtes) sur le faux Ollama."""
    with monde(installes=(G12, Q4), charges=(Q4,)) as (m, cfg, d):
        vrais = C.load_config, E.essayer
        C.load_config = lambda path=None: {**vrais[0](), "cerveau": cfg["cerveau"], "ressources": {}, "creation": {}}
        E.essayer = lambda *a, **k: vrais[1](*a, **{**k, "court": True})
        try:
            assert M.main(["--verifier"]) == 0 and not m.journal
            assert "À télécharger : 27,4 Go" in (d / "meilleur-modele.txt").read_text(encoding="utf-8")
            assert M.main([]) == 0, (d / "meilleur-modele.txt").read_text(encoding="utf-8")
            r = json.loads((d / "meilleur-modele.json").read_text(encoding="utf-8"))
            assert r["gagnant"] == G26 and r["phrase"].startswith("Le meilleur sur ton PC : Gemma 4 26b") and not M.en_cours(), r
            assert {x["nom"] for x in r["resultats"]} == {G26, Q27, G12}
            assert G26 in (d / "essai-modeles.txt").read_text(encoding="utf-8") and list(m.charges) == [Q4]
            M.etat(en_cours=True)
            assert M.main([]) == 2 and M.en_cours()     # une autre tourne : elle garde son état
            M.etat(en_cours=False)
            vrai, M.installer = M.installer, lambda *a, **k: 1 / 0
            try:
                assert M.main(["--voix"]) == 1 and "ZeroDivisionError" in M.lire("meilleur-modele.json")["phrase"] and not M.en_cours()
            finally:
                M.installer = vrai
        finally:
            C.load_config, E.essayer = vrais


# --------------------------------------------------------------------------- 3. à la voix
OUI = {
    "installer": ("installe le meilleur modèle", "Jarvis, installe le meilleur modèle possible s'il te plaît", "installe-moi la meilleure IA",
                  "télécharge le modèle le plus intelligent", "installe l'IA la plus intelligente possible", "installe un modèle 27 milliards",
                  "installe une IA en 27B", "tu peux installer le meilleur modèle ?", "installe la meilleure IA qui tourne sur mon PC"),
    "etat": ("où en est l'installation du modèle ?", "ça avance le téléchargement du modèle ?", "où en est le téléchargement du gros modèle"),
    "arreter": ("arrête l'installation du modèle", "annule le téléchargement du modèle"),
    "max": ("intelligence max", "passe en mode intelligence max", "mets l'intelligence au maximum", "utilise le meilleur modèle",
            "sers-toi du meilleur modèle"),
    "equilibre": ("mode équilibré", "repasse en mode équilibré", "désactive l'intelligence max"),
    "supprimer_perdants": ("supprime les modèles perdants", "efface le modèle perdant")}


def test_phrases():
    with monde(installes=(G12, Q4)) as (m, cfg, d):
        for action, phrases in OUI.items():
            for x in phrases:
                o = direct.match(x, cfg, shortcuts={})
                assert o is not None and o.tool == "meilleur_modele" and o.args == {"action": action}, (x, o)
        o = direct.match("installe le meilleur modèle sans filtre pour mon PC", cfg, shortcuts={})
        assert o.args == {"action": "installer", "sans_filtre": True}
        assert direct.match("installe le gros modèle", cfg, shortcuts={}).args == {"action": "installer_gros"}
        for x in ("installe Blender", "télécharge le meilleur modèle de Flux", "quel est le meilleur modèle", "équilibré", "où en est l'installation ?",
                  "arrête l'installation", "le modèle est prêt ?", "supprime les modèles", "j'ai installé le meilleur modèle hier", "mets la meilleure chanson",
                  "elle a dit intelligence max dans la vidéo", "mets le mode d'alimentation équilibré", "n'installe pas le meilleur modèle",
                  "il faudrait installer le meilleur modèle un jour", "trouve-moi le meilleur modèle de perceuse", "", "?!"):
            o = V.match(x, direct.fold(x), cfg)
            assert o is None, (x, o)
        M.etat(en_cours=True, etape="telechargement", modele="Gemma 4 26b", faits=4.2, total=27.9, pct=15, reste_s=1300)
        assert direct.match("où en est l'installation ?", cfg, shortcuts={}).args == {"action": "etat"}      # une seule en cours : c'est elle
        assert direct.match("arrête l'installation", cfg, shortcuts={}).args == {"action": "arreter"}
        assert V.etat() == "Gemma 4 26b se télécharge : 4,2 gigas sur 27,9, encore 22 minutes."
        assert V.arreter().startswith("J'arrête") and (d / "meilleur-modele.stop").exists()
        M.etat(en_cours=False)
        assert "Aucune installation" in V.etat() and "Aucune" in V.arreter()


class Proc:
    """Le programme lancé à part : une étape de plus à chaque regard."""
    def __init__(self, cmd, etapes, fin, **k):
        self.cmd, self.etapes, self.fin = cmd, list(etapes), fin

    def poll(self):
        if self.etapes:
            M.etat(en_cours=True, **self.etapes.pop(0))
            return None
        self.fin()
        return 0


def test_lancer_suivre_et_mettre_en_service():
    with monde(installes=(G12, Q4), charges=(Q4,)) as (m, cfg, d):
        core, vu = Coeur(cfg), {}

        def fin():
            m.modeles[G26] = dict(m.ligne[G26])
            C.save_setting("cerveau", "fenetres", {G26: 12288})
            C.save_setting("cerveau", "grand", G26)
            M.finir({"gagnant": G26, "code": "", "phrase": "Le meilleur sur ton PC : Gemma 4 26b."}, muet)
        dl = {"etape": "telechargement", "modele": "Gemma 4 26b", "total": 27.9}
        etapes = [{**dl, "faits": 1, "pct": 3, "reste_s": 1500}, {**dl, "faits": 14, "pct": 51, "reste_s": 700}, {"etape": "mesure"}]
        vrai = time.time
        dit = V.lancer(cfg, core, popen=lambda cmd, **k: vu.setdefault("p", Proc(cmd, etapes, fin)))
        assert dit.startswith("J'installe Gemma 4 26b et Qwen 3.8 27b : 27,4 gigas à télécharger") and "arrête l'installation" in dit, dit
        assert "--voix" in vu["p"].cmd and str(vu["p"].cmd[1]).endswith("meilleur_modele.py")
        V._suivi.join(5)
        assert core.dits == ["Le modèle est à moitié téléchargé, encore 12 minutes.",
                             "Les modèles sont là. Je les compare maintenant, je serai plus lente quelques minutes.",
                             "Le meilleur sur ton PC : Gemma 4 26b."], core.dits
        assert ("action", "Installation du modèle : 51 %") in core.faits and core.chauffes == 1
        assert G.cible(cfg) == (G26, 12288) and not M.en_cours() and vrai() - V._vu["t"] < 5      # sans redémarrer
        assert V.lancer(cfg, core, popen=lambda *a, **k: Proc(a, [], fin)).startswith("J'installe Qwen 3.8 27b")
        V._suivi.join(5)
        core.dits.clear()                               # arrêté à la voix : c'est dit tout de suite, pas une deuxième fois à la fin
        V.lancer(cfg, core, popen=lambda *a, **k: Proc(a, [dl], lambda: M.finir({"phrase": "J'ai arrêté l'installation, rien n'a changé."}, muet)))
        assert V.arreter().startswith("J'arrête l'installation")
        V._suivi.join(5)
        assert core.dits == [] and not (d / "meilleur-modele.stop").exists()
        M.etat(en_cours=True)
        assert V.lancer(cfg, core, popen=None).startswith("ERREUR : Une installation")


def test_la_comparaison_s_affiche():
    from jarvis import artefacts
    r = lambda n, j, **k: {"nom": n, "juste": j, "prevus": 29, "faits": 29, "premier": 0.6, "debit": 58.2, "part": 0.76, **k}       # noqa: E731
    vus, vrai = [], artefacts.montrer
    artefacts.montrer = lambda *a, **k: vus.append((a, k))
    try:
        assert not V.montrer({"resultats": [r(G26, 20)]}) and not V.montrer({}) and not V.montrer({"resultats": [1, 2]})
        assert V.montrer({"resultats": [r(G12, 23), r(G26, 27), r(Q27, 0, faits=0, premier=None, debit=None, part=None)]}, G26)
        (genre, titre, d), k = vus[-1]
        assert genre == "liste" and d["style"] == "tableau" and k["sous_titre"].startswith("3 modèles")
        assert d["lignes"][0] == ["**Gemma 4 26b**", "93 %", "0,6 s", "58 jetons/s", "76 %"] and d["lignes"][-1][1] == "pas testé", d["lignes"]
    finally:
        artefacts.montrer = vrai


def test_on_peut_juger_le_francais_soi_meme():
    r = {"nom": G26, "mo": 9000, "juste": 27, "prevus": 29, "faits": 29, "questions": [24, 24], "ordres": [3, 5], "premier": 0.6, "debit": 58.0, "part": 1.0,
         "vram_mo": 9000, "vides": 0, "chinois": 0, "rates": [], "note": "", "textes": {"conseil": "Couche-toi à heure fixe.\nPas d'écran."}}
    conseil = {"principal": "", "resident": "", "actuel_principal": G12, "actuel_resident": ""}
    t = E.tableau([r, {**r, "nom": G12, "textes": {"conseil": "Compte les moutons."}}], conseil)
    assert "Pour juger le français toi-même" in t and f"{G26} : Couche-toi à heure fixe. Pas d'écran." in t and "Compte les moutons." in t, t
    assert set(E.A_LIRE) <= set(__import__("banc_questions").CAS)


def test_programme_plante_ou_lance_par_le_bat():
    with monde(installes=(G12, Q4)) as (m, cfg, d):
        core = Coeur(cfg)
        V.lancer(cfg, core, popen=lambda *a, **k: Proc(a, [], lambda: None))
        V._suivi.join(5)
        assert "erreur" in core.dits[-1] and not M.en_cours() and not cfg["cerveau"]["grand"]
        core.dits.clear()
        V.surveiller(core)
        assert V._suivi is None or not V._suivi.is_alive()                                        # rien ne tourne : rien à suivre
        time.sleep(0.02)
        M.etat(en_cours=True, etape="telechargement", pct=1)                                      # Installer-gros-modele.bat, lancé à la main
        V.surveiller(core)
        assert V._suivi.is_alive() and not core.dits
        m.modeles[G26] = dict(m.ligne[G26])
        C.save_setting("cerveau", "grand", G26)
        M.finir({"gagnant": G26, "phrase": "Voilà."}, muet)
        V._suivi.join(5)
        assert core.dits == ["Voilà."] and G.cible(cfg)[0] == G26


def test_l_interface_montre_le_modele_qui_repond():
    from jarvis.hud import Hud
    with monde(installes=(G26, G12, Q4)) as (m, cfg, d):
        h = Hud.__new__(Hud)
        h.core = Coeur({**cfg, "hermes": {"actif": False}})
        vu = lambda: {p["nom"]: p for p in h.models()["profils"]}["generaliste"]     # noqa: E731
        assert vu()["modele"] == G26 and vu()["present"] and vu()["actif"]
        cfg["cerveau"]["intelligence"] = "equilibre"
        assert vu()["modele"] == G12


def test_intelligence_max_ou_equilibree():
    with monde(installes=(G26, G12, Q4)) as (m, cfg, d):
        core = Coeur(cfg)
        m.charger(G26, 16384)
        dit = V.regler(cfg, "equilibre", core)
        assert dit == "Mode équilibré : Gemma 4 12b répond, et le petit modèle reste à côté." and attendre(lambda: G26 not in m.charges and core.chauffes == 1)
        assert json.loads((d / "reglages_voix.json").read_text(encoding="utf-8"))["cerveau"]["intelligence"] == "equilibre" and "équilibré" in G.etat_dit(cfg)
        cfg["cerveau"]["grand"] = "non"
        assert V.regler(cfg, "max", core).startswith("Intelligence max : Gemma 4 26b répond dès que ComfyUI est fermé") and core.chauffes == 2
        cfg["cerveau"]["profil"] = "rapide"
        assert "« passe en mode généraliste »" in V.regler(cfg, "max", core)
        cfg["cerveau"]["profil"] = "generaliste"
        del m.modeles[G26]
        R._tailles.update(t=0.0)
        assert "installe le meilleur modèle" in V.regler(cfg, "max", core)


def test_l_outil_demande_quand_il_faut():
    avant = runtime.phrase
    try:
        c = TOOLS["meilleur_modele"].confirm
        runtime.phrase = "tu es un peu bête parfois"    # l'idée vient du cerveau : on demande avant trente gigas
        assert "trentaine de gigas" in c({"action": "installer"})
        runtime.phrase = "installe le meilleur modèle"
        assert c({"action": "installer"}) == "" and c({"action": "etat"}) == "" and c({"action": "max"}) == ""
    finally:
        runtime.phrase = avant
    assert "meilleur_modele" in familles("quel modèle d'IA est le mieux pour mon PC ?") and "meilleur_modele" not in familles("ouvre Chrome")
    from jarvis import gardes
    assert gardes.a_agi("meilleur_modele", {"action": "installer"}) and not gardes.a_agi("meilleur_modele", {"action": "etat"}, "installe le modèle")


def test_prends_le_gros_modele_quand_il_est_la():
    with monde(installes=(G26, G12, Q4)) as (m, cfg, d):
        avant = runtime.config, runtime.core, runtime.phrase, V.lancer
        runtime.config, runtime.core, runtime.phrase = cfg, Coeur(cfg), "prends le gros modèle"
        V.lancer = lambda *a, **k: "lancé"
        try:
            assert execute("profil_modele", {"action": "installer_gros"}).startswith("Intelligence max")
            runtime.phrase = "installe le gros modèle"
            assert execute("profil_modele", {"action": "installer_gros"}) == "lancé"
        finally:
            runtime.config, runtime.core, runtime.phrase, V.lancer = avant


def test_fichiers():
    import yaml
    r = subprocess.run([sys.executable, str(ROOT / "outils" / "meilleur_modele.py"), "--help"], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0 and "--verifier" in r.stdout, r.stderr[-300:]
    bat = (ROOT / "Installer-gros-modele.bat").read_bytes()
    assert b"outils\\meilleur_modele.py %*" in bat and bat.isascii() and bat.count(b"\r\n") == bat.count(b"\n")
    plan = yaml.safe_load((ROOT / "outils" / "modeles-candidats.yaml").read_text(encoding="utf-8"))
    for c in plan["candidats"]["gros"] + plan["gros_sans_filtre"]:
        poids = [v["poids_mo"] for v in c.get("versions", [])]
        assert poids == sorted(poids, reverse=True) and not local.nuage(c["modele"]), c                # de la plus fine à la plus petite
        if c.get("copie"):
            assert c["copie"]["renderer"] and c["copie"]["parser"] and "<think>" not in c["copie"]["parametres"].get("stop", [])
            assert G.rang(c["copie"]["nom"], 11000) is not None                                        # Jarvis reconnaît sa copie comme un gros
    y = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["cerveau"]
    assert y["intelligence"] == C.DEFAULTS["cerveau"]["intelligence"] == "max" and y["grand"] == ""
    doc = (ROOT / "docs" / "MODELES-LOCAUX.md").read_text(encoding="utf-8")
    assert "https://" in doc and "Inconnu" in doc and len(doc.splitlines()) < 130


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
                print(f"ECHEC {name} {type(e).__name__} {e}")
                traceback.print_exc()
    print(f"{fails} échec(s)" if fails else "TOUS LES TESTS PASSENT")
    sys.exit(1 if fails else 0)
