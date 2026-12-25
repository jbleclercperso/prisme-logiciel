"""Panneau « Nouvelle création » (jarvis/studio_panneau.py) : phrase → panneau prérempli → Studio (auto ou visage
sur vidéo) → suivi, accord ▶ Lancer, fin. Avec un petit faux Studio local (rien n'est envoyé au vrai)."""
import base64
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import artefacts, direct, studio_panneau as sp  # noqa: E402
from jarvis.tools.registry import runtime  # noqa: E402

EXEMPLE = ("fais-moi une vidéo de 10 s en qualité normale : mon fils, dont je te donne la photo, sur cette vidéo de "
           "chevalier qui rugit")


class Faux:
    def __init__(self):
        self.recus, self.jobs, self.envois, self.go, self.moves = [], {}, [], [], []
        self.hint, self.dls = None, {}                   # hint : réponse de /auto/lorahint (None = route absente)
        f = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _rep(self, d, code=200):
                b = json.dumps(d).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                if self.path.startswith("/studio-api/jobs"):
                    return self._rep({"active": [j for j in f.jobs.values() if j["status"] != "done"],
                                      "recent": [j for j in f.jobs.values() if j["status"] == "done"]})
                if self.path.startswith("/studio-api/catalog"):
                    return self._rep({"recipes": {"26": {"missing": []}, "18": {"missing": []}, "22": {"missing": ["x"]},
                                                  "25": {"missing": []}, "17": {"missing": []}}})
                if self.path.startswith("/studio-api/people"):
                    return self._rep({"items": [{"id": "p1", "name": "Tom", "photos": ["tom1.png"]}]})
                if self.path.startswith("/studio-api/downloads"):
                    for d in f.dls.values():                 # chaque lecture avance le téléchargement
                        d["done"] = min(d["total"], d["done"] + 50)
                        d["status"] = "done" if d["done"] >= d["total"] else "download"
                    return self._rep({"items": list(f.dls.values())})
                if self.path.startswith("/studio-api/status"):
                    return self._rep({"comfy": "up"})
                return self._rep({"error": "?"}, 404)

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path == "/studio-api/upload":
                    m = re.search(rb'filename="([^"]+)"', raw)
                    nom = m.group(1).decode() if m else "f.png"
                    uid = f"u{len(f.envois)}{Path(nom).suffix}"
                    f.envois.append((nom, len(raw)))
                    return self._rep({"id": uid, "name": nom})
                b = json.loads(raw or b"{}")
                if self.path == "/studio-api/auto/lorahint":
                    return self._rep(f.hint) if f.hint is not None else self._rep({"error": "?"}, 404)
                if self.path == "/studio-api/auto/lorafetch":
                    f.dls["d1"] = {"id": "d1", "status": "download", "done": 0, "total": 100}
                    return self._rep({"download": "d1", "loraId": "LTX-2.3\\Grand ecart.safetensors", "name": b.get("name")})
                if self.path == "/studio-api/jobs":
                    f.recus.append(b)
                    if b.get("auto"):
                        js = [{"id": "a1", "status": "waiting", "label": "✨ Qwen · étape 1/2", "out": "image", "hold": False},
                              {"id": "a2", "status": "waiting", "label": "✨ LTX · étape 2/2", "out": "video",
                               "hold": bool(b.get("autoPreview")), "afterJob": "a1"}]
                        rep = {"jobs": js, "planSteps": ["Qwen change la tenue", "LTX anime la photo"]}
                    else:
                        js = [{"id": "v1", "status": "waiting", "label": b.get("label"), "out": "video", "hold": False}]
                        rep = {"jobs": js}
                    for j in js:
                        j.update(estimate=60, nseg=1, progress={"value": 0, "max": 0, "phase": ""})
                        f.jobs[j["id"]] = j
                    return self._rep(rep)
                m = re.match(r"/studio-api/jobs/(\w+)/(go|move|cancel)", self.path)
                if m:
                    (f.go if m.group(2) == "go" else f.moves).append(m.group(1))
                    if m.group(2) == "go":
                        f.jobs[m.group(1)]["hold"] = False
                    return self._rep({"ok": True})
                return self._rep({"error": "?"}, 404)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"


def _avec_faux():
    f = Faux()
    runtime.config = {"studio_app": {"url": f.url, "proches": {"mon fils": "Tom"}}}
    sp._cache.update(catalogue=None, personnes=None)
    sp._fil["t"] = threading.current_thread()           # pas de fil de suivi : on le fait à la main
    return f


def test_analyse_de_l_exemple():
    a = sp.analyser(EXEMPLE)
    assert a["want"] == "video" and a["mode"] == "visage_video" and a["duree"] == 10 and a["qualite"] == "normal"
    assert a["besoin_photo"] and a["besoin_video"] and "chevalier qui rugit" in a["prompt"]
    assert "10 s" not in a["prompt"] and "dont je te donne" not in a["prompt"]


def test_analyse_options():
    a = sp.analyser("fais-moi une vidéo de mon fils en chevalier, 20 secondes, en qualité soignée, format portrait, "
                    "et montre-moi la photo avant, améliore la photo d'abord")
    assert (a["mode"], a["duree"], a["qualite"], a["format"], a["apercu"], a["ameliorer"]) == ("auto", 20, "soigne", "port", True, True)
    assert a["prompt"] == "Mon fils en chevalier"
    b = sp.analyser("génère une image carrée d'une forêt enchantée en mode éclair")
    assert (b["want"], b["format"], b["qualite"], b["prompt"]) == ("image", "square", "flash", "Une forêt enchantée")
    assert sp.analyser("anime cette photo")["besoin_photo"] and sp.analyser("anime cette photo")["want"] == "video"
    assert sp.analyser("ouvre mes téléchargements") is None
    assert direct.match("fais-moi une capture d'écran", {}, shortcuts={}) is None or \
        direct.match("fais-moi une capture d'écran", {}, shortcuts={}).kind != "studio_preparer"


def test_ordre_direct_long():
    from jarvis.tools import comfystudio as cs
    old = cs.joignable
    cs.joignable = lambda timeout=3.0: {"comfy": "up"}
    try:
        o = direct.match(EXEMPLE + ", s'il te plaît, avec un beau rugissement bien fort et une lumière dorée de fin de journée", {}, shortcuts={})
        assert o.kind == "studio_preparer" and o.args["action"] == "preparer"
    finally:
        cs.joignable = old


def test_panneau_visage_sur_video():
    f = _avec_faux()
    dit = sp.ouvrir(EXEMPLE)
    p = sp.courant()
    assert p and p["mode"] == "visage_video" and "vidéo à modifier" in dit
    assert p["fichiers"]["photo"]["id"] == "tom1.png"              # « mon fils » : réglage studio_app.proches
    img = "data:image/png;base64," + base64.b64encode(b"\x89PNG photo").decode()
    vid = "data:video/mp4;base64," + base64.b64encode(b"video").decode()
    pub = artefacts.action("studio_p_fichier", {"ident": p["ident"], "role": "photo", "nom": "tom.jpg", "data": img})
    assert pub["ok"] and pub["resultat"]["manque"] == ["la vidéo à modifier"]
    pub = artefacts.action("studio_p_fichier", {"ident": p["ident"], "role": "video", "nom": "chevalier.mp4", "data": vid})
    assert pub["ok"] and pub["resultat"]["manque"] == []
    assert sp.ordre_vocal("vas-y") == "valider"
    assert sp.valider_vocal().startswith("C'est lancé")
    b = f.recus[-1]
    assert b["recipe"] == "26" and b["images"] == ["u0.jpg"] and b["sourceVideo"] == "u1.mp4" and b["source"] == "jarvis"
    assert p["etat"] == "lance" and p["jobs"] == ["v1"]


def test_panneau_auto_avec_accord():
    f = _avec_faux()
    sp.ouvrir("fais-moi une vidéo de 5 s en qualité éclair de Tom en chevalier, montre-moi la photo avant, en priorité")
    p = sp.courant()
    assert p["fichiers"]["photo"]["id"] == "tom1.png"              # « Tom » connu du Studio : sa photo d'office
    r = artefacts.action("studio_p_lancer", {"ident": p["ident"], "champs": {"format": "port"}})
    assert r["ok"] and r["resultat"]["etat"] == "lance", r
    b = f.recus[-1]
    assert b["auto"] and b["want"] == "video" and b["duration"] == 5 and b["quality"] == "flash" and b["fmt"] == "port"
    assert b["autoPreview"] and b["images"] == ["tom1.png"] and b["keepFace"] is True
    assert f.moves == ["a2", "a1"]                                   # passe devant, dans l'ordre
    dits = []
    runtime.notify = dits.append
    f.jobs["a1"].update(status="done", result={"file": "a1.png", "thumb": "a1.jpg", "kind": "image"}, finished=1)
    sp._maj_lignes(p, sp.lire_jobs())
    for ev in sp._evenements(p):
        sp._dire(p, ev)
    assert any("photo transformée" in d for d in dits)
    assert sp.ordre_vocal("lance la vidéo") == "accord"
    assert "C'est parti" in sp.accord_vocal() and f.go == ["a2"]
    f.jobs["a2"].update(status="done", result={"file": "a2.mp4", "thumb": "a2.jpg", "kind": "video"}, finished=2)
    sp._maj_lignes(p, sp.lire_jobs())
    for ev in sp._evenements(p):
        sp._dire(p, ev)
    assert p["etat"] == "fini" and any("C'est prêt" in d for d in dits)
    assert sp.public(p)["lignes"][-1]["media"].endswith("/out/a2.mp4")


def test_editeur_vide_et_proches():
    _avec_faux()
    cfg = {}
    for t in ("ouvre l'éditeur", "ouvre-moi le panneau", "Jarvis, nouvelle création", "ouvre l'édition rapide"):
        o = direct.match(t, cfg, shortcuts={})
        assert o is not None and o.kind == "studio_editeur", t
    for t in ("ouvre le panneau de configuration", "ouvre le studio"):
        o = direct.match(t, cfg, shortcuts={})
        assert o is None or o.kind != "studio_editeur", t
    assert "panneau de création" in sp.ouvrir("", info={"want": "video", "mode": "auto", "prompt": ""})
    sp.ouvrir("mets le visage de mon fils sur cette vidéo, 10 secondes, qualité HD")
    p = sp.courant()
    assert p["mode"] == "visage_video" and p["qualite"] == "hd" and p["fichiers"]["photo"]["id"] == "tom1.png"
    assert sp.manque(p) == ["la vidéo à modifier"]


def test_defauts_visage_decor_nettete():
    a = sp.analyser("fais-moi une vidéo de mon fils en chevalier qui rugit")
    assert a["visage"] and a["decor"] and a["ameliorer"]
    assert not sp.analyser("fais-moi une vidéo de lui en astronaute sur la lune")["decor"]
    assert not sp.analyser("fais une vidéo de ma photo sans amélioration, il danse")["ameliorer"]
    f = _avec_faux()
    sp.ouvrir("fais-moi une vidéo de Tom en chevalier sur la plage")
    p = sp.courant()
    sp.lancer(p)
    b = f.recus[-1]
    assert b["keepFace"] is True and b["keepScene"] is False
    assert b["autoUpscale"] is False                                 # module SeedVR2 absent du faux Studio


def test_lora_de_la_banque():
    import time as _t
    f = _avec_faux()
    f.hint = {"items": [{"name": "Grand écart", "family": "LTX-2.3", "url": "https://civitai.com/models/1", "sizeMB": 300,
                         "why": ["grand écart"]}], "terms": ["grand écart"]}
    sp.ouvrir("fais-moi une vidéo de Tom qui fait un grand écart puis des squats, qualité éclair")
    p = sp.courant()
    assert sp.valider_vocal().startswith("Un LoRA de la banque pourrait aider")
    assert p["etat"] == "lora" and not f.recus                       # rien n'est lancé avant son choix
    assert sp.ordre_vocal("vas-y") == "valider" and sp.ordre_vocal("sans LoRA") == "sans_lora"
    assert sp.ordre_vocal("le 1") == "lora_1"
    assert "Je télécharge" in sp.valider_vocal()
    for _ in range(50):
        if p["etat"] == "lance":
            break
        _t.sleep(0.2)
    assert p["etat"] == "lance" and f.recus[-1]["lora"] == "LTX-2.3\\Grand ecart.safetensors" and f.recus[-1]["auto"]
    sp.ouvrir("fais-moi une vidéo de Tom qui marche à cloche-pied")
    q = sp.courant()
    sp.lancer(q)
    assert q["etat"] == "lora"
    assert sp.lora_vocal("sans_lora").startswith("C'est lancé") and "lora" not in f.recus[-1]


def test_proche_retrouve_dans_la_memoire():
    """Aucun prénom dans le code (dépôt public) : le réglage, sinon ce qu'il a dit à Jarvis."""
    from jarvis.tools import extras
    _avec_faux()
    runtime.config["studio_app"].pop("proches")
    avant = extras.load_facts
    try:
        extras.load_facts = lambda: []
        assert sp._proche("mon fils") == ""
        extras.load_facts = lambda: [{"texte": "Son fils s'appelle Tom, il a 8 ans"}, {"texte": "Sa fille s'appelle Zoé"}]
        assert sp._proche("mon fils") == "Tom" and sp._proche("mon garcon") == "Tom" and sp._proche("ma fille") == ""
        extras.load_facts = lambda: [{"texte": "Son frère Tom vient dimanche"}]
        assert sp._proche("mon fils") == ""
    finally:
        extras.load_facts = avant


def test_garde_fou():
    """Rien d'intime à partir de la photo d'une vraie personne : à l'ouverture, au lancement, par le nom d'un fichier, d'un LoRA."""
    from jarvis import studio_guard as g
    from jarvis.tools import comfystudio, creation, studio
    f = _avec_faux()
    for t in ("fais-moi une vidéo de Tom tout nu", "fais-moi une vidéo de ma femme en lingerie", "mets le visage de Tom sur cette vidéo porno"):
        assert sp.ouvrir(t).startswith("ERREUR : je ne fais"), t
    assert g.refus("ma fille de 12 ans nue", reel=False) == g.REFUS_MINEUR                  # jamais avec un enfant, photo ou pas
    for t in ("Tom pieds nus sur la plage", "un chevalier intimidant", "mets-lui un pull à rayures", "un cochon qui vole"):
        assert not g.refus(t, reel=True), t
    sp.ouvrir("fais-moi une vidéo de Tom en chevalier")
    p = sp.courant()
    r = artefacts.action("studio_p_lancer", {"ident": p["ident"], "champs": {"prompt": "enlève-lui ses vêtements"}})     # changé dans le panneau
    assert r["resultat"]["etat"] == "prep" and "Je ne fais pas" in r["resultat"]["message"] and not f.recus
    artefacts.action("studio_p_maj", {"ident": p["ident"], "champs": {"prompt": "en chevalier"}})
    vid = "data:video/mp4;base64," + base64.b64encode(b"video").decode()
    artefacts.action("studio_p_fichier", {"ident": p["ident"], "role": "video", "nom": "sexe_amateur.mp4", "data": vid})
    assert sp.lancer(p)["etat"] == "prep" and not f.recus
    f.hint = {"items": [{"name": "Undress v3", "family": "LTX-2.3", "url": "https://c/1", "words": ["undress"]}]}
    sp.ouvrir("fais-moi une vidéo de Tom qui danse")
    assert sp.suggestions(sp.courant()) == []
    photo = Path(os.environ.get("TEMP") or os.environ.get("TMPDIR") or "/tmp") / "jarvis-garde.png"
    photo.write_bytes(b"x")
    try:
        for dit in (studio.lancer("déshabille-la", [str(photo)]), comfystudio.retoucher("déshabille-la", [str(photo)]),
                    creation.creer("lancer", "animer_photo", "elle se met nue", str(photo)), comfystudio.creer("Tom tout nu")):
            assert dit and dit.startswith("ERREUR : je ne fais"), dit
    finally:
        photo.unlink(missing_ok=True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
    print("TOUS LES TESTS PASSENT")
