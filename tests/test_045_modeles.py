"""Jarvis 0.45 « le bon modèle au bon moment » : modèles à cheval sur la carte, résident, reprise de ce qui est installé,
réglages d'Ollama, « teste mes modèles ». Faux Ollama, fausse carte. Lancer : python tests/test_045_modeles.py"""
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

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "outils"), str(ROOT / "tests")):
    sys.path.insert(0, p)

from jarvis import config as C, direct, local, modeles_voix as V, ressources as R  # noqa: E402
import essai_modeles as E  # noqa: E402

G26, G12, Q4, Q14, Q27 = ("gemma4:26b-a4b-it-qat", "gemma4:12b-it-qat", "huihui_ai/qwen3-abliterated:4b",
                          "huihui_ai/qwen3-abliterated:14b", "qwen3.8:27b-q4_K_M")
POIDS = {G26: 15259, G12: 6866, Q4: 2500, Q14: 9000, Q27: 17166}


def cfg_(principal, profil="generaliste", repris=False):
    cfg = {"cerveau": copy.deepcopy(C.DEFAULTS["cerveau"]), "ressources": {}, "creation": {}, "assistant": dict(C.DEFAULTS["assistant"])}
    cfg["cerveau"]["profils"] = {n: dict(p) for n, p in C.PROFILS.items()}
    cfg["cerveau"]["profil"] = profil
    cfg["cerveau"]["profils"][profil]["modele"] = principal
    if repris:
        cfg["cerveau"]["modeles_repris"] = [f"{profil} : {principal}"]
    return cfg


@contextlib.contextmanager
def pc(charges=(), occupe=6100, ram=12000, gen=False, sizes=None):
    """Une carte de 16 Go, sa mémoire vive, et ce qu'Ollama a chargé : [(nom, taille Mo, part sur la carte)]."""
    s = {"charges": [list(c) for c in charges], "occupe": occupe, "ram": ram, "gen": gen, "partis": []}
    noms = ("cartes", "ram_libre_mo", "comfy_genere", "_installes")
    avant, dl, du, data = {n: getattr(R, n) for n in noms}, local.loaded, local.unload, C.DATA
    R.cartes = lambda cache=0: [{"nom": "RTX 5080", "total": 16303, "utilise": s["occupe"]}]
    R.ram_libre_mo = lambda: s["ram"]
    R.comfy_genere = lambda config: s["gen"]
    R._installes = lambda config: dict(POIDS if sizes is None else sizes)
    local.loaded = lambda config: [{"nom": n, "taille": int(t * R.MO), "carte": int(t * p * R.MO), "contexte": 8192} for n, t, p in s["charges"]]
    local.unload = lambda config, n: s["partis"].append(n) or True
    R._essais.clear(), R._ignore.clear(), R._debits.update(lu=None, d={})
    with tempfile.TemporaryDirectory() as d:
        C.DATA = Path(d)
        try:
            yield s
        finally:
            time.sleep(0.05)
            C.DATA = data
            for n, f in avant.items():
                setattr(R, n, f)
            local.loaded, local.unload = dl, du
            R._essais.clear(), R._ignore.clear(), R._debits.update(lu=None, d={})


def test_moe_qui_deborde_reste_utilisable():
    """gemma4:26b à 61 % sur la carte : il répond (avant : le 4b à chaque demande, pour toujours)."""
    with pc([(G26, 16655, 0.61)], occupe=15500) as s:
        cfg = cfg_(G26, repris=True)
        for _ in range(5):
            c = R.choix_modele(cfg, G26, 8192)
            assert c["modele"] == G26 and not c["precharger"] and not c["raison"], c
        assert not s["partis"]                                      # et personne ne le décharge
        R.retenir_debit(G26, 4.0, 0.61)                             # mesuré trop lent chez lui : le résident répond
        assert R.choix_modele(cfg, G26, 8192)["modele"] == Q4
        R._debits["d"].clear(); R.retenir_debit(G26, 38.0, 0.61)
        assert R.choix_modele(cfg, G26, 8192)["modele"] == G26


def test_dense_a_cheval_mesure_et_choix_de_jb():
    with pc([(Q27, 18500, 0.75)], occupe=15800, ram=2000):
        assert R.choix_modele(cfg_(Q27, repris=True), Q27, 8192)["modele"] == Q4          # repris tout seul : non
        gros = cfg_(Q27, profil="gros")
        for _ in range(3):                                                                # « passe en mode gros » : respecté
            assert R.choix_modele(gros, Q27, 8192)["modele"] == Q27
        R.retenir_debit(Q27, 5.0, 0.75)
        assert R.choix_modele(gros, Q27, 8192)["modele"] == Q27                           # même lent : il l'a demandé


def test_memoire_vive_exigee_et_dit_une_fois():
    with pc([(Q4, 3500, 1.0)], occupe=6100, ram=12000) as s:
        cfg = cfg_(G26)
        c = R.choix_modele(cfg, G26, 8192)
        assert c["modele"] == Q4 and c["precharger"] == G26, c                            # il répond tout de suite, le 26b arrive
        s["ram"] = 2600                                                                   # Comfy Desktop garde toute la RAM
        R._essais.clear()
        for _ in range(4):
            c = R.choix_modele(cfg, G26, 8192)
            assert c["modele"] == Q4 and not c["precharger"], c
        R._alertes.clear()
        snap = {"ram": {"pct": 50.0}, "cartes": [], "modeles": [], "comfyui": None}
        dit = R.alertes(snap, cfg, now=1e6)
        assert len(dit) == 1 and "mémoire vive libre" in dit[0] and "gemma4:26b" in dit[0], dit
        assert R.alertes(snap, cfg, now=1e6 + 60) == []


def test_le_14b_prend_la_place_du_resident():
    """14b + résident + Whisper ne tiennent pas ensemble de 350 Mo : avant, le 14b n'était jamais chargé."""
    with pc([(Q4, 3500, 1.0)], occupe=6100):
        assert R.choix_modele(cfg_(Q14), Q14, 8192)["precharger"] == Q14
    with pc([(Q4, 3500, 1.0)], occupe=13000):                                             # ComfyUI au repos tient la carte
        c = R.choix_modele(cfg_(Q14), Q14, 8192)
        assert c["modele"] == Q4 and not c["precharger"]


def test_pas_d_aller_retour():
    """Résident retiré par Ollama pendant que le gros se charge : on attend le gros, on ne rappelle pas le résident.
    Et si le gros repart aussitôt chargé, on n'insiste pas à chaque demande."""
    with pc([(Q4, 3500, 1.0)], occupe=6100) as s:
        cfg = cfg_(Q14)
        assert R.choix_modele(cfg, Q14, 8192)["precharger"] == Q14
        s["charges"] = []
        c = R.choix_modele(cfg, Q14, 8192)
        assert c["modele"] == Q14 and not c["precharger"], c
        s["charges"] = [[Q4, 3500, 1.0]]
        R._essais[R._cle(Q14)] = [(time.time() - 300, True), (time.time() - 100, True)]
        assert not R.choix_modele(cfg, Q14, 8192)["precharger"]
        assert "aussitôt" in R._ignore["motif"]


def test_place_revenue_recharge_une_fois():
    with pc([(Q14, 10000, 0.6), (Q4, 3500, 1.0)], occupe=16200) as s:
        cfg = cfg_(Q14, repris=True)
        assert R.choix_modele(cfg, Q14, 8192)["modele"] == Q4
        assert not s["partis"]                                                            # pas la place : on n'y touche pas
        s["occupe"] = 11000                                                               # ComfyUI a rendu la carte
        assert R.choix_modele(cfg, Q14, 8192)["modele"] == Q4
        time.sleep(0.05)
        assert s["partis"] == [Q14]


def test_comfyui_genere_le_gros_part_toujours():
    for part in (1.0, 0.6):
        with pc([(G26, 16655, part), (Q4, 3500, 1.0)], gen=True) as s:
            c = R.choix_modele(cfg_(G26, profil="gros"), G26, 8192)
            time.sleep(0.05)
            assert c["modele"] == Q4 and c["raison"] == "comfyui" and not c["precharger"] and s["partis"] == [G26], (c, s)
    with pc([(Q4, 3500, 1.0)], gen=True) as s:
        assert not R.choix_modele(cfg_(G26), G26, 8192)["precharger"]


def test_resident_le_meilleur_installe():
    cfg = cfg_(Q14)
    cas = [({Q4: 2500, "huihui_ai/qwen3-abliterated:1.7b": 1100, "huihui_ai/qwen3-abliterated:8b": 5000, Q14: 9000}, Q4),
           ({Q4: 2500, "qwen3.5:4b-q4_K_M": 3150}, "qwen3.5:4b-q4_K_M"),
           ({Q4: 2500, "gemma4:e4b-it-qat": 5800}, "gemma4:e4b-it-qat"),
           ({Q4: 2500, "gemma4:e4b": 9060}, Q4),                    # 9,5 Go : ne tient pas à côté de ComfyUI
           ({"qwen3.5:4b-64k": 3150, "qwen3:4b-thinking": 2500, "qwen3:1.7b": 1300}, "qwen3:1.7b"),
           ({G12: 6866}, "")]
    vrai = R._installes
    try:
        for sizes, attendu in cas:
            R._installes = lambda config, sizes=sizes: sizes
            assert R.resident(cfg) == attendu, (sizes, R.resident(cfg))
        R._installes = lambda config: {Q4: 2500, "qwen3.5:4b": 3800, "qwen3:8b": 5000}
        assert R.resident({"cerveau": {"resident": Q4}}) == Q4
        assert R.resident({"cerveau": {"resident": "pas:telecharge"}}) == "qwen3.5:4b"     # avant : plus de résident du tout
        assert R.resident({"cerveau": {"resident": "non"}}) == ""
        assert R.resident({"cerveau": {"replis": ["qwen3:8b", Q4]}}) == "qwen3:8b"         # lu dans l'ordre écrit
    finally:
        R._installes = vrai


def test_adopt_prend_le_gemma_installe():
    def essai(noms):
        cfg = cfg_("qwen3.5:9b-q4_K_M")
        vrai = local._get
        local._get = lambda url, timeout=3.0: {"models": [{"name": n, "modified_at": f"2026-12-{28 - i:02d}"} for i, n in enumerate(noms)]}
        try:
            local.adopt(cfg)
        finally:
            local._get = vrai
        return {n: p["modele"] for n, p in cfg["cerveau"]["profils"].items()}
    p = essai(["bge-m3:latest", "gemma4:31b-cloud", Q4, Q14, G12, G26, Q27, "gemma4:12b-it-qat-64k"])
    assert p["generaliste"] == G12 and p["gros"] == G26 and p["rapide"] == Q4 and p["abliterated"] == Q14, p
    assert essai([Q4, "gemma4:latest"])["generaliste"] == "gemma4:latest"
    assert essai([Q4, Q14])["generaliste"] == Q14                                         # plus « le dernier touché »
    assert essai([Q14, Q27])["gros"] == Q27 and essai([Q27, "huihui_ai/qwen3-abliterated:30b-a3b"])["gros"] != Q27   # experts d'abord
    assert essai(["qwen4:35b-a3b-q4_K_M", Q4])["generaliste"] == Q4                       # Qwen4 seulement s'il n'y a rien d'autre
    assert essai(["qwen3.5:9b-q4_K_M", G12])["generaliste"] == "qwen3.5:9b-q4_K_M"        # le sien est là : rien ne change
    assert essai(["gemma4:cloud"])["generaliste"] == "qwen3.5:9b-q4_K_M"                  # jamais en ligne


def test_debit_reel_retenu():
    with pc([(G26, 16655, 0.61)], occupe=15500):
        R._tailles["mo"] = dict(POIDS)
        cfg = cfg_(G26)
        R.noter_debit(cfg, G26, {"eval_count": 100, "eval_duration": 4e9})
        for _ in range(100):
            if R.debit_connu(G26, 0.61):
                break
            time.sleep(0.02)
        assert R.debit_connu(G26, 0.61) == 25.0 and R.debit_connu(G26, 0.95) is None      # autre répartition : autre vitesse
        assert json.loads((C.DATA / "debits.json").read_text(encoding="utf-8"))[G26]["part"] == 0.61
        R.noter_debit(cfg, Q4, {"eval_count": 100, "eval_duration": 1e9})                 # petit : rien à retenir
        R.noter_debit(cfg, G26, {"eval_count": 3, "eval_duration": 1e9})                  # trop court pour une mesure
        R.noter_debit(cfg, G26, {})
        time.sleep(0.05)
        assert list(R._debits["d"]) == [G26] and R.debit_connu(G26, 0.61) == 25.0
        R._tailles.update(t=0.0, mo={})


def test_familles():
    for n in (G26, "gemma4:26b", "huihui_ai/gemma-4-abliterated:26b-qat", "huihui_ai/qwen3-abliterated:30b-a3b", "qwen3:30b", "gpt-oss:20b", "qwen3.5:35b"):
        assert R.MOE.search(R._court(n)), n
    for n in (G12, Q27, "qwen3:32b", "gemma4:31b", Q14, "gemma4:e4b"):
        assert not R.MOE.search(R._court(n)), n


def test_reglages_ollama_avec_accord():
    import installer_local as I
    poses, envs = [], {}
    vrais = (local.reglage_pose, local.poser_reglage, local.start, I.run, sys.platform, I.time.sleep)
    local.reglage_pose = lambda n: envs.get(n, "")
    local.poser_reglage = lambda n, v: poses.append(n) or envs.update({n: v}) or True
    local.start = lambda config, wait=20: True
    I.run = lambda cmd, timeout=30: ""
    try:
        I.time.sleep = lambda s: None
        sys.platform = "win32"
        assert I.reglages_ollama({}, accord=False) is False and not poses                  # sans accord : rien
        envs["OLLAMA_KV_CACHE_TYPE"] = "q4_0"
        assert I.reglages_ollama({}, accord=True) is True and poses == ["OLLAMA_FLASH_ATTENTION"]
        assert envs["OLLAMA_KV_CACHE_TYPE"] == "q4_0"                                      # le sien n'est pas remplacé
        assert I.reglages_ollama({}, accord=True) is False
        poses.clear(); envs.clear(); envs["OLLAMA_FLASH_ATTENTION"] = "0"
        assert I.reglages_ollama({}, accord=True) is False and not poses
    finally:
        local.reglage_pose, local.poser_reglage, local.start, I.run, sys.platform, I.time.sleep = vrais


# ----------------------------------------------------------------------------------------------- « teste mes modèles »
def test_phrases():
    cfg = C.load_config()
    V.oublier()
    for phrase, action in {"Teste mes modèles.": "lancer", "Jarvis, tu peux tester mes modèles ?": "lancer", "compare mes modèles": "lancer",
                           "fais un test de mes modèles": "lancer", "lance l'essai des modèles": "lancer", "teste tous mes modèles locaux": "lancer",
                           "arrête l'essai des modèles": "arreter", "montre-moi les résultats du test des modèles": "resultat",
                           "applique les modèles": "appliquer", "oui, applique les meilleurs modèles": "appliquer"}.items():
        o = direct.match(phrase, cfg, shortcuts={})
        assert o is not None and o.tool == "essai_modeles" and o.args == {"action": action}, (phrase, o)
    for phrase in ("il faudrait que je teste mes modèles demain au bureau", "teste mes modèles de voiture", "oui", "j'ai testé mes modèles hier",
                   "installe les modèles", "mets les modèles dans le dossier", "teste le micro", "non", "compare les prix",
                   "elle a testé les modèles de robe"):
        o = V.match(phrase, direct.fold(phrase), cfg)
        assert o is None, (phrase, o)
    V.propose.update(t=time.time(), conseil={"principal": G12, "resident": "", "change": True})
    try:
        assert V.match("Oui.", direct.fold("Oui."), cfg).args == {"action": "appliquer"}
        assert V.accord("oui") and V.accord("Applique les modèles") and not V.accord("raconte une blague")
        assert V.match("oui mais non attends", direct.fold("oui mais non attends"), cfg) is None
        assert V.match("non", "non", cfg).tool == ""
        V.propose["t"] = time.time() - 600
        assert V.match("oui", "oui", cfg) is None and not V.accord("oui")                  # trop tard : un « oui » de la pièce
    finally:
        V.oublier()


def test_conseil_et_phrase():
    def r(nom, mo, juste, debit=60.0, premier=0.6, **k):
        return {"nom": nom, "mo": mo, "juste": juste, "prevus": 25, "faits": 25, "questions": [juste, 25], "ordres": [0, 0], "premier": premier,
                "debit": debit, "part": 1.0, "vram_mo": mo, "vides": 0, "chinois": 0, "rates": [], "note": "", **k}
    with pc():
        cfg = cfg_(Q14)
        res = [r(Q14, 9000, 15), r(G12, 6866, 22), r(Q4, 2500, 12, 150.0), r("qwen3.5:4b-q4_K_M", 3150, 18, 100.0),
               r(Q27, 17166, 24, 4.0), r("qwen4:35b-a3b", 35000, 25, 40.0, chinois=2), r("vide:7b", 4000, 23, vides=9)]
        c = E.conseiller(cfg, res)
        assert c["principal"] == G12 and c["resident"] == "qwen3.5:4b-q4_K_M" and c["change"], c
        dit = E.phrase(c, res)
        assert "Gemma 4 12b, 88 % de juste, premier mot en 0,6 seconde" in dit and "Qwen 3.5 4b" in dit and "Dis « oui »" in dit, dit
        texte = E.tableau(res, c, "", 12)
        assert G12 in texte and "88 %" in texte and texte.index(G12) < texte.index("\n" + Q4)
        cfg = cfg_(G12)                                         # le sien, à une question du meilleur : il reste
        c = E.conseiller(cfg, [r(G12, 6866, 22), r(Q14, 9000, 23, 90.0), r(Q4, 2500, 12)])
        assert c["principal"] == G12 and not c["change"] and "je ne change rien" in E.phrase(c, [r(G12, 6866, 22), r(Q4, 2500, 12)])
        c = E.conseiller(cfg, [r(G12, 6866, 22, faits=9)])      # coupé en route : pas de conseil sur 9 questions
        assert not c["principal"] and "Aucun" in E.phrase(c, [])


class FauxOllama(BaseHTTPRequestHandler):
    """Un « bon » modèle qui connaît les réponses, un « vide » qui ne dit rien ; note qui est chargé."""
    modeles = {G12: 6866, Q4: 2500, "bge-m3:latest": 1100, "gemma4:cloud": 1}
    charges, journal, gen_apres = [], [], None
    REPONSES = {"capitale de l'australie": "C'est Canberra.", "sacs de ciment": "On te rend 27,50 euros."}

    def log_message(self, *a):
        pass

    def _json(self, d):
        raw = json.dumps(d).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        K = FauxOllama
        if self.path == "/api/ps":
            return self._json({"models": [{"name": n, "size": K.modeles[n] * R.MO, "size_vram": K.modeles[n] * R.MO, "context_length": 8192} for n in K.charges]})
        if self.path == "/api/tags":
            return self._json({"models": [{"name": n, "size": mo * R.MO, "digest": n} for n, mo in K.modeles.items()]})
        self._json({"version": "0.40.26"})

    def do_POST(self):
        K = FauxOllama
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/generate":
            if b.get("keep_alive") == 0:
                K.charges = [n for n in K.charges if n != b["model"]]
            elif b["model"] not in K.charges:
                K.charges = K.charges + [b["model"]]
            K.journal.append((b["model"], b.get("keep_alive")))
            return self._json({"response": "", "done": True})
        if self.path != "/api/chat":
            return self._json({})
        q = next((m["content"] for m in reversed(b["messages"]) if m["role"] == "user"), "").lower()
        dit = "" if b["model"] == Q4 else next((v for k, v in K.REPONSES.items() if k in q), "Je ne sais pas te répondre là-dessus.")
        self._json({"message": {"role": "assistant", "content": dit}, "done": True, "eval_count": 40, "eval_duration": int(5e8),
                    "prompt_eval_count": 100, "prompt_eval_duration": 1})


@contextlib.contextmanager
def faux_ollama(charges):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FauxOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    FauxOllama.charges, FauxOllama.journal = list(charges), []
    data, genere, cartes = C.DATA, R.comfy_genere, R.cartes
    R.comfy_genere, R.cartes = (lambda config: False), (lambda cache=0: [{"nom": "RTX", "total": 16303, "utilise": 3000}])
    R._tailles.update(t=0.0, mo={})
    cfg = cfg_(Q4)
    cfg = {**C.load_config(), **{"cerveau": cfg["cerveau"]}}
    cfg["cerveau"].update(ollama_url=f"http://127.0.0.1:{srv.server_address[1]}", resident="", fournisseur="ollama")
    with tempfile.TemporaryDirectory() as d:
        C.DATA = Path(d)
        try:
            yield cfg, Path(d)
        finally:
            C.DATA, R.comfy_genere, R.cartes = data, genere, cartes
            R._tailles.update(t=0.0, mo={})
            R._debits.update(lu=None, d={})
            srv.shutdown()


def test_essai_de_bout_en_bout():
    """Le vrai cerveau de Jarvis sur un faux Ollama : tableau, conseil, état d'avant remis, rien de réglé sans accord."""
    with faux_ollama([Q4, "bge-m3:latest"]) as (cfg, d):
        out = E.essayer(cfg, 5, court=True, dire=lambda *a: None)
        par = {r["nom"]: r for r in out["resultats"]}
        assert list(par) == [Q4, G12], par                        # ni index ni modèle en ligne ; celui en service d'abord
        assert par[G12]["questions"] == [2, 4] and par[G12]["debit"] == 80.0 and par[G12]["part"] == 1.0, par[G12]
        assert par[Q4]["vides"] == 4 and par[Q4]["juste"] == 0, par[Q4]
        assert out["conseil"]["principal"] == G12 and out["conseil"]["change"], out["conseil"]
        assert sorted(FauxOllama.charges) == sorted([Q4, "bge-m3:latest"]), FauxOllama.charges      # comme avant
        assert "bge-m3:latest" not in [n for n, _ in FauxOllama.journal]
        texte = (d / "essai-modeles.txt").read_text(encoding="utf-8")
        assert G12 in texte and "50 %" in texte and "Outils simulés" in texte
        assert not (d / "reglages_voix.json").exists() and not R.essai_en_cours()
        dit = E.appliquer(cfg, out["conseil"])                    # après son oui
        assert dit.startswith("C'est réglé") and cfg["cerveau"]["profils"]["generaliste"]["modele"] == G12
        garde = json.loads((d / "reglages_voix.json").read_text(encoding="utf-8"))["cerveau"]
        assert garde["profils"]["generaliste"]["modele"] == G12, garde
        assert E.appliquer(cfg, {"principal": "disparu:1b"}).startswith("ERREUR")


def test_essai_arrete_et_remis():
    with faux_ollama([Q4]) as (cfg, d):
        vrai = E.mesurer

        def casse(*a, **k):
            E.charger(cfg, G12, 8192)
            raise RuntimeError("panne")
        E.mesurer = casse
        try:
            E.essayer(cfg, 5, court=True, dire=lambda *a: None)
            raise AssertionError("la panne devait remonter")
        except RuntimeError:
            pass
        finally:
            E.mesurer = vrai
        assert FauxOllama.charges == [Q4] and not R.essai_en_cours()                       # remis malgré la panne
        n = {"i": 0}

        def genere(config):
            n["i"] += 1
            return n["i"] > 3                                                             # ComfyUI démarre en plein essai
        R.comfy_genere = genere
        out = E.essayer(cfg, 5, court=True, dire=lambda *a: None)
        assert "ComfyUI" in out["arret"] and FauxOllama.charges == [Q4], (out["arret"], FauxOllama.charges)
        assert "ComfyUI génère" in E.refus(cfg)
        R.comfy_genere = lambda config: False
        (d / "essai-modeles.stop").write_text("stop")                                     # un vieux « arrête » ne compte pas
        assert not E.essayer(cfg, 5, [G12], court=True, dire=lambda *a: None)["arret"]


def test_voix_lance_suit_et_applique():
    with faux_ollama([Q4]) as (cfg, d):
        class Core:
            brain, dits = None, []
            def emit(self, *a): pass
            def notify(self, m): self.dits.append(m)

        class Proc:
            def __init__(self, cmd, **k):
                Proc.cmd = cmd
                assert R.essai_en_cours()                          # Jarvis le sait avant même que l'essai charge un modèle
            def wait(self, timeout=None):
                (d / "essai-modeles.json").write_text(json.dumps({"date": time.time(), "resultats": [1], "phrase": "Essai fini. Dis « oui ».",
                                                                  "conseil": {"principal": G12, "resident": "", "change": True}}), encoding="utf-8")
        core = Core()
        R._debits["lu"] = None
        dit = V.lancer(cfg, core, popen=Proc)
        assert dit.startswith("Je teste 2 modèles") and "25 au plus" in dit, dit
        V._suivi.join(3)
        assert core.dits == ["Essai fini. Dis « oui »."] and "--voix" in Proc.cmd and not R.essai_en_cours()
        assert V.accord("oui") and V.appliquer(cfg, core).startswith("C'est réglé") and V.propose["conseil"] is None
        assert V.resultat().startswith("Essai fini")
        assert V.arreter().startswith("Aucun essai")
        E.etat(en_cours=True, rang=1, sur=2, question=3, questions=29, minutes_max=12)
        assert "modèle 1 sur 2" in V.resultat() and V.lancer(cfg, core, popen=Proc).startswith("ERREUR : Un essai")
        assert R.choix_modele(cfg, G12, 8192)["modele"] == Q4 and not R.choix_modele(cfg, G12, 8192)["precharger"]
        assert V.arreter().startswith("J'arrête") and (d / "essai-modeles.stop").exists()
        E.etat(en_cours=False)
        V.oublier()


def test_programme_lance_par_jarvis():
    """Le programme entier, comme Jarvis le lance : il ne se refuse pas lui-même et ne règle rien tout seul."""
    with faux_ollama([Q4]) as (cfg, d):
        vrai = C.load_config
        C.load_config = lambda path=None: cfg
        try:
            E.etat(en_cours=True)
            assert E.main(["--court", "--voix", "--minutes", "3"]) == 0
            got = json.loads((d / "essai-modeles.json").read_text(encoding="utf-8"))
            assert got["conseil"]["principal"] == G12 and "Gemma 4 12b" in got["phrase"] and not R.essai_en_cours()
            assert not (d / "reglages_voix.json").exists() and FauxOllama.charges == [Q4]
            R.comfy_genere = lambda config: True
            assert E.main(["--voix"]) == 2
            assert "ComfyUI génère" in json.loads((d / "essai-modeles.json").read_text(encoding="utf-8"))["phrase"]
        finally:
            C.load_config = vrai


def test_outil_demande_l_accord():
    from jarvis.tools import ressources as T
    from jarvis.tools.registry import TOOLS, runtime
    t, avant = TOOLS["essai_modeles"], runtime.phrase
    try:
        runtime.phrase = "raconte-moi une blague"
        assert t.always and t.confirm({"action": "appliquer"}) and not t.confirm({"action": "lancer"})
        runtime.phrase = "applique les modèles conseillés"
        assert t.confirm({"action": "appliquer"}) == ""
    finally:
        runtime.phrase = avant
    assert 0 < len(t.court) <= 140 and T.essai_modeles


def test_programme_et_fichiers():
    r = subprocess.run([sys.executable, str(ROOT / "outils" / "essai_modeles.py"), "--help"], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0 and "--minutes" in r.stdout, r.stderr[-300:]
    bat = (ROOT / "Essai-modeles.bat").read_bytes()
    assert b"outils\\essai_modeles.py" in bat and b"\r\n" in bat and bat.isascii()
    import yaml
    plan = yaml.safe_load((ROOT / "outils" / "modeles-candidats.yaml").read_text(encoding="utf-8"))
    noms = [c["modele"] for l in plan["candidats"].values() for c in l]
    assert noms[0] == G12 and not any("qwen4" in n or "qwen3.8:27b" in n or local.nuage(n) for n in noms)
    y = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["cerveau"]
    assert y["resident"] == "" and y["debit_min"] == C.DEFAULTS["cerveau"]["debit_min"] and y["essai_minutes"] == 25
    from jarvis import __version__
    assert __version__ == "0.45.0"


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
