"""0.40 : bandeau des générations du Studio dans l'encadré (progression, temps restant, fin, ouverture)."""
import json
import os
import sys
import urllib.request
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import artefacts, studio_suivi as S  # noqa: E402

NOW = 1_000_000.0


def job(i, status, **kw):
    j = {"id": i, "label": f"Travail {i}", "out": "image", "status": status, "nseg": 1, "segDone": 0,
         "progress": {"seg": 0, "value": 0, "max": 0, "phase": "En attente de son tour"},
         "estimate": 100, "started": None, "finished": None, "error": None, "result": None}
    j.update(kw)
    return j


def test_pourcent_segments_et_estimation():
    # par segments : (segDone + value/max) / nseg
    j = job("a", "running", nseg=4, segDone=1, progress={"value": 10, "max": 20, "phase": "Rendu"}, started=NOW - 50)
    assert abs(S.pourcent(j, NOW) - 37.5) < 0.01
    # sans max : temps écoulé / estimation, plafonné à 95 %
    j = job("b", "running", started=NOW - 40)
    assert abs(S.pourcent(j, NOW) - 40) < 0.01
    j = job("c", "running", started=NOW - 400)
    assert S.pourcent(j, NOW) == 95.0
    assert S.pourcent(job("d", "done"), NOW) == 100.0
    assert S.pourcent(job("e", "waiting"), NOW) == 0.0
    # LoRA en file : max 500 mais value 0 → 0 %
    assert S.pourcent(job("f", "queued", progress={"value": 0, "max": 500, "phase": "Dans la file"}), NOW) == 0.0


def test_temps_restant():
    j = job("a", "running", started=NOW - 30, progress={"value": 50, "max": 100, "phase": ""})
    assert abs(S.restant(j, 50.0, NOW) - 30) < 0.01          # rythme réel
    j = job("b", "running", started=NOW - 2)
    assert abs(S.restant(j, 2.0, NOW) - 98) < 0.01           # début : l'estimation
    assert S.restant(job("c", "waiting", estimate=70), 0, NOW) == 70
    assert S.restant(job("d", "done"), 100, NOW) is None
    assert S.duree(45) == "45 s" and S.duree(125) == "2 min 05" and S.duree(1920) == "32 min" and S.duree(3700) == "1 h 01"


def test_lignes_actifs_puis_recents():
    data = {"active": [job("a", "running", started=NOW - 10), job("b", "waiting")],
            "recent": [job("old", "done", finished=NOW - 3600, result={"file": "x.png", "thumb": "x.jpg", "kind": "image"}),
                       job("r1", "done", finished=NOW - 60, result={"file": "studio/r 1.mp4", "thumb": "r1.jpg", "kind": "video"}),
                       job("r2", "error", finished=NOW - 30, error="plus de mémoire")]}
    ls = S.lignes(data, NOW, garder_min=10)
    assert [l["id"] for l in ls] == ["a", "b", "r2", "r1"]      # vieux fini (1 h) écarté ; récents : plus neuf d'abord
    r1 = ls[3]
    assert r1["out"] == "video" and r1["media"].endswith("/out/studio/r%201.mp4") and r1["vignette"].endswith("/thumb/r1.jpg")
    assert ls[2]["erreur"] == "plus de mémoire" and not ls[2]["actif"] and ls[0]["actif"]
    assert ls[1]["reste_txt"] == "≈ 1 min 40"


def test_evenements_nouveau_et_fini():
    S._etat["vus"].clear()
    ev = S.maj({"active": [job("a", "running", started=NOW - 5)], "recent": []}, NOW)
    assert ev == {"nouveaux": ["a"], "finis": []}
    ev = S.maj({"active": [job("a", "running", started=NOW - 5)], "recent": []}, NOW + 3)
    assert ev == {"nouveaux": [], "finis": []}
    seq = S.etat()["seq"]
    ev = S.maj({"active": [], "recent": [job("a", "done", finished=NOW + 5, result={"file": "a.png", "thumb": "a.jpg"})]}, NOW + 6)
    assert ev["finis"] == ["a"] and S.etat()["seq"] > seq
    assert S.maj(None, NOW + 9) == {"nouveaux": [], "finis": []} and S.etat()["joignable"] is False


def test_ouverture_protegee():
    ouverts = []
    import webbrowser
    vrai, webbrowser.open = webbrowser.open, ouverts.append
    try:
        assert S.ouvrir({"quoi": "media", "fichier": "studio/a b.png"}) == "ouvert"
        assert S.ouvrir({"quoi": "media", "fichier": "../../Windows/x"}).startswith("ERREUR")
        assert S.ouvrir({"quoi": "media", "fichier": "C:/x.png"}).startswith("ERREUR")
        assert S.ouvrir({"quoi": "studio"}) == "ouvert"
    finally:
        webbrowser.open = vrai
    assert ouverts == [S.base() + "/out/studio/a%20b.png", S.base() + "/"]


def test_serveur_studio_et_page():
    S._etat["vus"].clear()
    S.maj({"active": [job("z", "running", started=NOW - 5)], "recent": []}, NOW)
    artefacts.studio = S.etat
    url = artefacts._serveur()
    base, tok = url.split("/?t=")
    with urllib.request.urlopen(f"{base}/studio?t={tok}", timeout=3) as r:
        d = json.loads(r.read().decode("utf-8"))
    assert d["lignes"][0]["id"] == "z" and "studio" in d
    try:
        urllib.request.urlopen(f"{base}/studio?t=mauvais", timeout=3)
        assert False, "jeton ignoré"
    except urllib.error.HTTPError as e:
        assert e.code == 403
    page = artefacts.PAGE.read_text(encoding="utf-8")
    assert 'id="studio"' in page and "suivreStudio()" in page and "studio_ouvrir" in page
    assert S.demarrer({}) is False          # mode essai : aucun fil, aucune fenêtre


def test_annuler_relancer_et_ordre_vocal():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    recus = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            recus.append(self.path); self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
        def do_GET(self):
            body = json.dumps({"active": [job("j1", "running", started=NOW)], "recent": []}).encode()
            self.send_response(200); self.end_headers(); self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    old = S._etat["config"]
    S._etat["config"] = {"studio_app": {"url": f"http://127.0.0.1:{srv.server_address[1]}"}}
    try:
        S.maj(S.lire())
        assert S.commander("j1", "cancel") == "annulé" and recus[-1] == "/studio-api/jobs/j1/cancel"
        assert S.commander("j1", "retry") == "relancé" and recus[-1] == "/studio-api/jobs/j1/retry"
        assert S.commander("inconnu", "cancel").startswith("ERREUR") and len(recus) == 2
        assert S.commander("j1", "delete").startswith("ERREUR")
    finally:
        S._etat["config"] = old
        srv.shutdown()
    assert S.montrer() is False                 # sans fil de suivi (essais) : rien
    from jarvis import config as C, direct
    from jarvis.tools import runtime
    cfg = C.load_config(); runtime.config = cfg
    for t in ("où en sont mes générations", "mes générations", "ma génération est-elle prête ?"):
        o = direct.match(t, cfg)
        assert o is not None and o.tool == "studio_app" and o.args == {"action": "suivi"}, (t, o)


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"OK    {name}")
            except Exception as e:
                fails += 1
                print(f"ÉCHEC {name} : {type(e).__name__}: {e}")
    print(f"{fails} échec(s)")
    sys.exit(1 if fails else 0)
