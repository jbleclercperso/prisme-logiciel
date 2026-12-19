"""Faux Studio pour les essais : même API que le vrai (GET /studio-api/jobs, /out/<fichier>, /thumb/<fichier>).
Les créations avancent toutes seules ; `python tests/faux_studio.py [port] [vitesse]` le lance à la main."""
from __future__ import annotations

import base64
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


class FauxStudio:
    def __init__(self, port: int = 0, vitesse: float = 1.0):
        self.vitesse, self.lock = vitesse, threading.Lock()
        self.debut = time.time()
        # (id, nom, sortie, segments, durée estimée en s, avec avancement détaillé ?)
        self.plan = [("j1", "Voilier au coucher du soleil", "video", 3, 60, True),
                     ("j2", "Portrait de Léa, lumière douce", "image", 1, 20, False),
                     ("j3", "Plage de Blainville, drone", "video", 4, 90, True),
                     ("j4", "Logo Prisme, version bleue", "image", 1, 15, True),
                     ("j5", "Chat qui saute, ralenti", "video", 2, 45, True),
                     ("j6", "Affiche fête de la mer", "image", 1, 15, False)]
        self.erreur = {"j4"}
        self.anciens = [{"id": "j0", "label": "Essai d'hier", "status": "done", "out": "image", "nseg": 1, "segDone": 1,
                         "progress": {"seg": 0, "value": 0, "max": 0, "phase": ""}, "estimate": 12,
                         "started": self.debut - 4000, "finished": self.debut - 3900, "error": None,
                         "result": {"file": "j0.png", "thumb": "j0.jpg", "kind": "image"}}]
        studio = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/studio-api/jobs"):
                    body, ctype = json.dumps(studio.jobs()).encode(), "application/json"
                elif self.path.startswith(("/out/", "/thumb/")):
                    body, ctype = PNG, "image/png"
                else:
                    body, ctype = b"<h1>Faux Studio</h1>", "text/html"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.http = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.port = self.http.server_address[1]
        self.adresse = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def jobs(self, now: float | None = None) -> dict:
        """Une création à la fois, dans l'ordre ; les suivantes attendent."""
        now = time.time() if now is None else now
        t = (now - self.debut) * self.vitesse
        active, recent, depart = [], list(self.anciens), 0.0
        for ident, nom, sortie, nseg, estime, fin_detail in self.plan:
            reel = estime * 0.8                         # la vraie durée : un peu moins que l'estimation
            job = {"id": ident, "label": nom, "out": sortie, "nseg": nseg, "segDone": 0, "estimate": estime,
                   "progress": {"seg": 0, "value": 0, "max": 0, "phase": ""}, "started": None, "finished": None,
                   "error": None, "result": None}
            if t < depart:
                job["status"] = "queued" if depart - t < 1e9 else "waiting"
                active.append(job)
            elif t < depart + reel:
                frac = (t - depart) / reel * nseg
                job.update(status="running", started=self.debut + depart / self.vitesse, segDone=int(frac))
                if fin_detail:
                    job["progress"] = {"seg": int(frac), "value": int((frac % 1) * 20), "max": 20, "phase": "diffusion"}
                active.append(job)
            else:
                job.update(started=self.debut + depart / self.vitesse, finished=self.debut + (depart + reel) / self.vitesse,
                           segDone=nseg)
                if ident in self.erreur:
                    job.update(status="error", error="mémoire de la carte insuffisante")
                else:
                    ext = "mp4" if sortie == "video" else "png"
                    job.update(status="done", result={"file": f"{ident}.{ext}", "thumb": f"{ident}.jpg", "kind": sortie})
                recent.insert(0, job)
            depart += reel
        return {"active": active, "recent": recent}

    def stop(self) -> None:
        self.http.shutdown()


if __name__ == "__main__":
    s = FauxStudio(int(sys.argv[1]) if len(sys.argv) > 1 else 8190, float(sys.argv[2]) if len(sys.argv) > 2 else 1.0)
    print("Faux Studio sur", s.adresse)
    while True:
        time.sleep(1)
