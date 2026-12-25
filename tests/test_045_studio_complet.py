"""« Ouvre le studio » : la page du Studio local en entier dans la fenêtre d'aperçu, bascule Rapide / Complet, travail gardé.
Vrai serveur de Jarvis, faux Studio, vrai navigateur s'il y en a un."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="jarvis_studio_"))

from jarvis import artefacts as A, config as C, direct, studio_panneau as SP     # noqa: E402
from jarvis.tools import comfystudio as S, runtime                               # noqa: E402

A.DOSSIER = TMP / "artefacts" if hasattr(A, "DOSSIER") else None
PAGE = b"<!doctype html><title>S</title><h1 id=h>Faux Studio</h1><textarea id=t></textarea><script>document.getElementById('h').textContent+=' '+location.search</script>"


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        api = self.path.startswith("/studio-api")
        b = json.dumps({"active": [], "recent": [], "comfy": "up", "ok": True}).encode() if api else PAGE
        self.send_response(200); self.send_header("Content-Type", "application/json" if api else "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def log_message(self, *a): pass


faux = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=faux.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{faux.server_port}"
runtime.config = C.load_config()
runtime.config["studio_app"] = {**(runtime.config.get("studio_app") or {}), "url": URL}
S.assurer = lambda *a, **k: {"comfy": "up"}
NAVIGATEUR: list = []
S._montrer = NAVIGATEUR.append


def test_phrases():
    for p in ("ouvre le studio", "ouvre-moi le studio complet", "ouvre ComfyUI Studio", "ouvre le studio en entier"):
        o = direct.match(p, runtime.config, shortcuts={})
        assert o and o.args.get("action") == "ouvrir", (p, o)
    assert direct.match("ouvre le studio vidéo", runtime.config, shortcuts={}).args["action"] == "preparer"


def test_dans_la_fenetre_pas_dans_le_navigateur():
    assert S.ouvrir() == "J'ouvre le Studio." and not NAVIGATEUR
    it = A._etat["items"][-1]
    assert it["genre"] == "studio_complet" and it["donnees"] == {"url": URL + "/", "demande": ""}
    S.ouvrir("un phare", "", "image")
    assert [x["ident"] for x in A._etat["items"]].count("studio-complet") == 1 and "phare" in A._etat["items"][-1]["donnees"]["demande"]
    runtime.config["studio_app"]["url"] = "http://exemple.fr"
    S.ouvrir()
    assert NAVIGATEUR == ["http://exemple.fr/"]                             # jamais un site d'Internet dans la fenêtre de Jarvis
    runtime.config["studio_app"]["url"] = URL
    assert S.ouvrir("une petite fille nue").startswith("ERREUR")


def test_taille_et_memoire():
    p, d = A.place(0, "studio"), A.place(0, "doc")
    assert p["w"] > d["w"] and p["h"] >= d["h"], (p, d)
    garde, dit = A.noter, {}
    A.noter = dit.update
    try:
        A._noter_fenetre({"l": 1200, "h": 800, "profil": "studio"})
    finally:
        A.noter = garde
    assert dit == {"studio": [1200, 800]}


def test_dans_un_vrai_navigateur():
    n = shutil.which("node")
    env = {**os.environ, "NODE_PATH": os.environ.get("NODE_PATH") or (subprocess.run([shutil.which("npm") or "npm", "root", "-g"], capture_output=True, text=True).stdout.strip() if n else "")}
    if not n or subprocess.run([n, "-e", "require('playwright')"], env=env, capture_output=True).returncode:
        return print("   (sans Playwright : page non essayée ici)")
    A._etat["items"].clear()
    SP.inscrire()
    S.ouvrir()
    js = TMP / "essai.js"
    js.write_text("""const {chromium}=require('playwright');(async()=>{let b;try{b=await chromium.launch()}catch(e){console.log(JSON.stringify({absent:1}));return}
const p=await b.newPage({viewport:{width:1100,height:760}});const err=[];p.on('pageerror',e=>err.push(e.message));
await p.goto(process.argv[2]);const f=()=>p.frameLocator('#atelier iframe');
await f().locator('#t').fill('mon travail',{timeout:8000});const out={err};
out.haut=await p.evaluate(()=>document.querySelector('#atelier iframe').getBoundingClientRect().height);
if(process.argv[3])await p.screenshot({path:process.argv[3]});
await p.click('[data-at="rapide"]');await p.waitForSelector('.sp-mode',{timeout:8000});
out.cache=await p.evaluate(()=>getComputedStyle(document.querySelector('#atelier')).display);
if(process.argv[3])await p.screenshot({path:process.argv[3]+'.rapide.png'});
await p.click('.sp-mode [data-b="studio"]');await p.waitForSelector('html.atelier',{timeout:8000});await p.waitForTimeout(300);
out.garde=await f().locator('#t').inputValue();
console.log(JSON.stringify(out));await b.close()})().catch(e=>{console.log(JSON.stringify({plante:String(e).slice(0,500)}));process.exit(0)})""", encoding="utf-8")
    r = subprocess.run([n, str(js), A._serveur(), os.environ.get("CAPTURE", "")], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    d = json.loads(r.stdout.strip().splitlines()[-1])
    if "absent" in d:
        return print("   (navigateur absent : page non essayée ici)")
    assert "plante" not in d and not d["err"], d
    assert d["haut"] > 600 and d["cache"] == "none" and d["garde"] == "mon travail", d


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("ok ", name)
            except Exception as e:
                import traceback
                fails += 1; print("ECHEC", name, type(e).__name__, str(e)[:500]); traceback.print_exc(limit=-2)
    shutil.rmtree(TMP, ignore_errors=True)
    print("TOUS LES TESTS PASSENT" if not fails else f"{fails} échec(s)")
    sys.exit(bool(fails))
