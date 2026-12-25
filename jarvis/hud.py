"""Interface de Jarvis : une page servie en local et affichée dans une fenêtre d'application.

Une seule fenêtre, trois niveaux (carte compacte, conversation, travail) et les écrans de paramètres.
Le serveur n'écoute que sur cet ordinateur (127.0.0.1) et exige un jeton secret tiré au démarrage :
aucun site web ni autre appareil ne peut lui envoyer de commandes.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import coffre, fenetre
from . import config as _config
from .conversations import Store
from .core import QUIT, Channel, plain

PAGE = Path(__file__).with_name("hud.html")
SHOWN = ("vous", "jarvis", "outil", "notification", "etat", "niveau", "action", "confirmer", "confirme", "question",
         "dictee", "flux", "conversation", "projet", "cerveau")
MAX_PIECE = 30 * 1024 * 1024
# réglages de la voix offerts à l'écran : clé → (libellé, type, choix ou bornes, aide, section ou None = outil reglages)
VOIX = {
    "voix": ("Voix (par Internet)", "choix", None, "Prénom de la voix Edge.", None),
    "moteur_voix": ("Moteur de la voix", "choix", ["edge", "piper", "sapi"],
                    "edge = par Internet, la plus naturelle ; piper = locale, hors ligne ; sapi = voix de Windows.", None),
    "vitesse_voix": ("Vitesse de parole (%)", "nombre", [-30, 50], "De -30 à +50.", None),
    "volume_voix": ("Volume de sa voix (%)", "nombre", [0, 100], "Indépendant du volume de Windows.", "volume"),
    "conversation": ("Conversation", "choix", ["continue", "suivi"],
                     "continue = une fois réveillée, elle t'écoute sans mot de réveil jusqu'à la veille ; "
                     "suivi = quelques secondes d'écoute après chaque réponse.", "conversation"),
    "conversation_veille": ("Veille après ce silence (s)", "nombre", [5, 600],
                            "En conversation continue. « Merci » la met en veille tout de suite.", "conversation_veille"),
    "pause_longue": ("Pauses tolérées dans une longue phrase (s)", "nombre", [0, 5],
                     "Plus tu parles longtemps, plus elle attend avant de répondre. 0 = aucune patience.", "pause_longue"),
    "transcription_directe": ("Afficher ce qu'elle comprend pendant que tu parles", "bool", None, "",
                              "transcription_directe"),
    "appui_parler": ("Touche d'appui-pour-parler", "texte", None,
                     "Tenir, parler, relâcher. Ex. ctrl droite, f9. Vide = aucune. Pris en compte au prochain lancement.",
                     "appui_parler"),
    "phrases_max": ("Phrases dites par réponse (style bref)", "nombre", [1, 12],
                    "« La suite » dit le reste. En style conversation, tout est dit.", "phrases_max"),
    "ecoute_apres_reponse": ("Écoute après une réponse (s)", "nombre", [0, 30], "0 pour couper.", None),
    "pause_fin_de_phrase": ("Silence qui termine ta phrase (s)", "nombre", [0.3, 5], "", None),
    "fin_vad": ("Fin de phrase rapide (s)", "nombre", [0.3, 3], "Monter si elle te coupe quand tu marques une pause.",
                "fin_vad"),
    "coupure": ("Te laisser lui couper la parole", "choix", ["true", "fort", "false"],
                "fort = seulement si tu parles plus fort qu'elle.", "coupure"),
    "flux": ("Parler pendant qu'elle écrit la suite", "bool", None, "", "flux"),
    "mot_de_reveil": ("Mot de réveil", "choix", ["jarvis", "hey_jarvis"], "", None),
    "raccourci": ("Raccourci pour parler", "texte", None, "Pris en compte au prochain lancement.", "raccourci"),
}


def _travail() -> dict:
    return {"demande": "", "debut": 0.0, "fin": 0.0, "actif": False, "etapes": [], "fichiers": [], "erreurs": [],
            "code": [], "notes": []}


class Hud(Channel):
    name = "interface"

    def __init__(self, core, port: int = 0):
        self.core = core
        self.token = secrets.token_urlsafe(18)
        self.clients: list[queue.Queue] = []
        self.backlog: list[tuple[str, str]] = []
        self.answers: queue.Queue = queue.Queue()
        self.replies: queue.Queue = queue.Queue()
        self.on_mic = lambda: None              # branché sur le raccourci « parler » par la voix
        self.on_depot = None                    # un fichier posé dans la fenêtre : elle écoute (branché par la voix)
        self.on_typed = lambda: None            # il a écrit : la voix arrête d'écouter
        self.on_say = None                      # dire un texte à voix haute (branché par la voix)
        self.on_hold = None                     # appui-pour-parler : bouton micro tenu (branché par la voix)
        self.conversation = "veille"            # « ouverte » tant qu'elle écoute sans mot de réveil
        self.on_quit = lambda: None
        self.lock = threading.Lock()
        self.win_lock = threading.Lock()
        self.title = str(core.config["assistant"]["nom"])
        saved = self._saved()
        self.mode = saved.get("mode") if saved.get("mode") in fenetre.MODES else "compact"
        self.top = bool(saved.get("premier_plan", False))
        # Réponses dites à voix haute, aussi pour une demande écrite : d'origine depuis la 0.39 (JB : « elle écrit
        # mais ne parle pas »). Un ancien « non » jamais choisi par lui (case jamais touchée) ne compte pas.
        self.lecture_choisie = bool(saved.get("lecture_choisie", False))
        self.lecture = bool(saved.get("lecture", True)) if self.lecture_choisie else True
        self.travail = _travail()
        self.pending_question: dict | None = None
        self.launched = 0.0
        self._icon: str | None = None
        self.store = Store(core) if hasattr(core, "reset") else None
        core.observers.append(self.publish)
        if hasattr(core, "panel"):
            core.panel = self
        hud = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args) -> None:
                pass

            def _allowed(self) -> bool:
                url = urlparse(self.path)
                token = parse_qs(url.query).get("t", [""])[0]
                host = (self.headers.get("Host") or "").split(":")[0]
                return secrets.compare_digest(token, hud.token) and host in ("127.0.0.1", "localhost")

            def _send(self, code: int, body, ctype: str = "application/json") -> None:
                if not isinstance(body, (bytes, bytearray)):
                    body = json.dumps(body, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if not self._allowed():
                    return self._send(403, b"{}")
                url = urlparse(self.path)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                if url.path == "/":
                    return self._send(200, hud.page(), "text/html")
                if url.path == "/events":
                    return self._events()
                try:
                    out = hud.get(url.path, query)
                except Exception as e:
                    return self._send(500, {"erreur": f"{type(e).__name__}: {e}"})
                self._send(404 if out is None else 200, {} if out is None else out)

            def _events(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q: queue.Queue = queue.Queue()
                with hud.lock:
                    hud.clients.append(q)
                try:
                    while True:
                        try:
                            kind, text = q.get(timeout=5)
                            data = json.dumps({"k": kind, "t": text}, ensure_ascii=False)
                            self.wfile.write(f"data: {data}\n\n".encode())
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except OSError:
                    pass
                finally:
                    with hud.lock:
                        if q in hud.clients:
                            hud.clients.remove(q)

            def do_POST(self) -> None:
                if not self._allowed():
                    return self._send(403, b"{}")
                length = int(self.headers.get("Content-Length") or 0)
                url = urlparse(self.path)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                if url.path == "/joindre":
                    if length > MAX_PIECE:
                        return self._send(413, {"erreur": "fichier trop gros (30 Mo au plus)"})
                    return self._send(200, hud.attach(query.get("n", "piece"), self.rfile.read(length)))
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    body = {}
                if not isinstance(body, dict):
                    body = {}
                try:
                    out = hud.post(url.path, body)
                except ValueError as e:
                    return self._send(400, {"erreur": str(e)})
                except Exception as e:
                    return self._send(500, {"erreur": f"{type(e).__name__}: {e}"})
                if out is None:
                    return self._send(404, b"{}")
                self._send(200, out)
                if out.get("quitter"):
                    hud.on_quit()

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/?t={self.token}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def page(self) -> bytes:
        """La page, avec la goutte pour icône de la fenêtre."""
        if self._icon is None:
            try:
                import base64
                import io
                buf = io.BytesIO()
                fenetre.icon_image(48).save(buf, "PNG")
                self._icon = base64.b64encode(buf.getvalue()).decode()
            except Exception:
                self._icon = ""
        return PAGE.read_text(encoding="utf-8").replace("__ICONE__", self._icon).encode("utf-8")

    # --- état gardé d'un lancement à l'autre ------------------------------------
    @staticmethod
    def _saved() -> dict:
        try:
            data = json.loads((_config.DATA / "interface.json").read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            _config.DATA.mkdir(exist_ok=True)
            (_config.DATA / "interface.json").write_text(json.dumps(
                {"mode": self.mode, "premier_plan": self.top, "lecture": self.lecture,
                 "lecture_choisie": self.lecture_choisie}), encoding="utf-8")
        except OSError:
            pass

    # --- événements vers la page ------------------------------------------
    def publish(self, kind: str, text: str) -> None:
        if kind == "travail":
            return self._work(text)
        if kind not in SHOWN:
            return
        if kind == "conversation":
            self.conversation = text
        self._push(kind, text)

    def _push(self, kind: str, text: str) -> None:
        with self.lock:
            for q in self.clients:
                q.put((kind, text))

    def _work(self, text: str) -> None:
        """Tient l'état du travail en cours (étapes, fichiers, code, erreurs) pour la vue « travail »."""
        try:
            ev = json.loads(text)
        except ValueError:
            return
        now = time.time()
        with self.lock:
            w, kind = self.travail, ev.get("e")
            if kind == "demande":
                w = self.travail = _travail()
                w.update(demande=str(ev.get("texte", "")), debut=now, actif=True)
            elif kind == "debut":
                w["actif"] = True
                w["debut"] = w["debut"] or now
                w["etapes"].append({"n": len(w["etapes"]) + 1, "outil": ev.get("outil", ""),
                                    "libelle": ev.get("libelle") or ev.get("outil", ""), "detail": ev.get("detail", ""),
                                    "source": ev.get("source", "jarvis"), "debut": now, "etat": "en cours",
                                    "duree": 0, "resultat": ""})
                del w["etapes"][:-200]
                for f in ev.get("fichiers") or []:
                    if f not in w["fichiers"]:
                        w["fichiers"].append(f)
                if ev.get("code"):
                    files = ev.get("fichiers") or []
                    w["code"].append({"titre": files[0] if files else ev.get("outil", ""), "texte": ev["code"]})
                    del w["code"][:-12]
            elif kind == "fin":
                step = next((e for e in reversed(w["etapes"])
                             if e["outil"] == ev.get("outil") and e["etat"] == "en cours"), None)
                if step is not None:
                    step.update(etat="ok" if ev.get("ok", True) else "erreur",
                                duree=ev.get("duree") or round(now - step["debut"], 2),
                                resultat=str(ev.get("resultat") or ev.get("erreur") or ""))
                if not ev.get("ok", True):
                    w["erreurs"].append({"outil": ev.get("outil", ""), "texte": str(ev.get("erreur") or "échec")})
            elif kind == "note":
                w["notes"] = (w["notes"] + [str(ev.get("texte", ""))])[-20:]
            elif kind == "repos":
                w["actif"], w["fin"] = False, now
                for e in w["etapes"]:
                    if e["etat"] == "en cours":             # outil sans compte rendu (recherche web du forfait…)
                        e.update(etat="fini", duree=round(now - e["debut"], 2))
            for q in self.clients:
                q.put(("travail", kind or ""))

    def work_state(self) -> dict:
        with self.lock:
            w = json.loads(json.dumps(self.travail))
        now = time.time()
        w["duree"] = round(((w["fin"] or now) - w["debut"]) if w["debut"] else 0, 1)
        w["faites"] = len([e for e in w["etapes"] if e["etat"] != "en cours"])
        w["hermes"] = bool(getattr(self.core, "hermes_actif", False))
        w["long"] = None
        try:                                                # travail long en plusieurs temps : progression réelle
            from .tools import travaux
            t = travaux._current(travaux.load())
            if t:
                done = len([e for e in t["etapes"] if e["etat"] != "a_faire"])
                w["long"] = {"nom": t["nom"], "faites": done, "total": len(t["etapes"]),
                             "etapes": [{"texte": e["texte"], "etat": e["etat"]} for e in t["etapes"]]}
        except Exception:
            pass
        return w

    # --- canal (demandes tapées dans la page) -----------------------------
    def confirm(self, question: str) -> bool:
        while not self.answers.empty():
            self.answers.get_nowait()
        self.publish("confirmer", question)
        try:
            return bool(self.answers.get(timeout=120))
        except queue.Empty:
            return False
        finally:
            self.publish("confirme", "")

    def question(self, text: str, choices: list | None = None) -> str:
        """Question ouverte affichée dans la fenêtre : réponse tapée, ou chaîne vide après trois minutes."""
        while not self.replies.empty():
            self.replies.get_nowait()
        self.pending_question = {"q": text, "choix": list(choices or [])}
        self._push("demander", json.dumps(self.pending_question, ensure_ascii=False))
        try:
            return str(self.replies.get(timeout=175))
        except queue.Empty:
            return ""
        finally:
            self.question_done()

    def question_done(self) -> None:
        if self.pending_question is not None:
            self.pending_question = None
            self.replies.put("")                            # libère une attente restée ouverte
            self._push("demande_finie", "")

    def notify(self, message: str) -> None:
        pass                                    # déjà affiché par l'observateur

    def opened(self) -> bool:
        return bool(self.clients)

    def stop(self) -> None:
        threading.Thread(target=self.core.cancel, daemon=True).start()

    # --- lectures (GET) ------------------------------------------------------
    def get(self, path: str, query: dict):
        if path == "/etat":
            return self.status()
        if path == "/travail":
            return self.work_state()
        if path == "/projets":
            from . import projets
            return {"liste": projets.listing(), "dossier": str(projets.root(self.core.config))}
        if path == "/conversations":
            return {"liste": self.store.listing(query.get("q", "")) if self.store else [],
                    "courante": self.store.current if self.store else ""}
        if path == "/conversation":
            conv = self.store.get(query.get("id", "")) if self.store else None
            return conv or {"id": "", "titre": "", "messages": []}
        if path == "/modeles":
            return self.models()
        if path == "/parametres":
            return self.settings()
        if path == "/systeme":
            return self.system()
        if path == "/generations":
            from . import generations
            suivi = generations.courant()
            return {"lignes": suivi.lignes() if suivi else [], "studio": suivi.base + "/" if suivi else "",
                    "actif": bool(suivi and suivi.actif())}
        return None

    def status(self) -> dict:
        import psutil
        from .tools import pc, perso
        cfg = self.core.config
        out = {"nom": cfg["assistant"]["nom"], "cpu": psutil.cpu_percent(interval=None),
               "ram": psutil.virtual_memory().percent, "batterie": None, "agenda": [], "taches": [],
               "mode": self.mode, "premier_plan": self.top, "lecture": self.lecture, "voix": self.on_say is not None,
               "question": self.pending_question, "version": _version(),
               "conversation": self.conversation, "appui": self.on_hold is not None,
               "occupe": bool(self.travail["actif"])}
        try:
            from . import projets
            project = projets.current(cfg)
            out["projet"] = {"nom": project["nom"], "dossier": project["dossier"]} if project else None
        except Exception:
            out["projet"] = None
        bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if bat:
            out["batterie"] = bat.percent
        today = dt.date.today()
        events = sorted((e for e in perso._read("agenda.json") if e["date"] >= today.isoformat()),
                        key=lambda e: (e["date"], e.get("heure") or ""))
        for e in events[:4]:
            d = dt.date.fromisoformat(e["date"])
            day = "auj." if d == today else "demain" if d == today + dt.timedelta(days=1) else f"{d:%d/%m}"
            out["agenda"].append({"quand": f"{day} {e.get('heure') or ''}".strip(), "texte": e["titre"]})
        out["taches"] = [{"texte": t["texte"]} for t in pc._load_tasks() if not t["fait"]][:4]
        return out

    def models(self) -> dict:
        """Moteur en service et profils de modèles locaux, tels que la configuration les donne : rien n'est présumé."""
        from . import grand, local
        cfg = self.core.config
        c = cfg["cerveau"]
        names = local.models(cfg)
        up = bool(names) or bool(local.version(cfg))
        is_local = hasattr(getattr(self.core, "brain", None), "set_profile")
        profils = []
        for name in c.get("profils") or {}:
            p = _config.profile(cfg, name)
            if name == "generaliste" and up:            # 0.45, intelligence max : le gros qui répond à sa place
                p["modele"] = grand.cible(cfg)[0] or p["modele"]
            profils.append({"nom": name, "modele": p["modele"], "pour": p["pour"],
                            "present": local.present(p["modele"], names) if up and p["modele"] else None,
                            "actif": name == c.get("profil")})
        out = {"fournisseur": c.get("fournisseur"), "local": is_local, "ollama": up, "profils": profils,
               "forfait": c.get("modele_forfait"), "hermes": None}
        try:
            from . import hermes
            if (cfg.get("hermes") or {}).get("actif", True):
                st = hermes.check(cfg, launch=False)
                out["hermes"] = {"ok": st["ok"], "etat": st["etat"], "modele": st.get("modele", ""),
                                 "local": st.get("local", True), "message": st.get("message", "")}
        except Exception:
            pass
        return out

    def settings(self) -> dict:
        from .tools import extras, pc, savoir, souvenirs
        cfg = self.core.config
        voix = []
        for key, (label, kind, choices, aide, direct) in VOIX.items():
            if direct:
                value = cfg["voix"].get(direct)
            else:
                section, name, _ = pc.SETTINGS[key]
                value = cfg[section].get(name)
            if key == "voix":
                choices = sorted(pc.VOICES)
                value = next((k for k, v in pc.VOICES.items() if v == value), value)
            if key == "vitesse_voix":
                value = int(str(value or "0").replace("%", "").replace("+", "") or 0)
            if key == "coupure":
                value = str(value).lower()
            voix.append({"cle": key, "libelle": label, "type": kind, "choix": choices, "aide": aide, "valeur": value})
        resumes = []
        try:
            for f in sorted(souvenirs._summaries().glob("*.md"), reverse=True)[:60]:
                resumes.append({"jour": f.stem, "texte": f.read_text(encoding="utf-8").strip()[:4000]})
        except OSError:
            pass
        return {
            "cles": coffre.listing(), "apis": coffre.apis_public(), "chiffre": coffre.chiffre(),
            "voix": voix, "voix_active": self.on_say is not None, "version": _version(),
            "memoire": {"faits": extras.load_facts(), "categories": list(souvenirs.CATEGORIES), "resumes": resumes,
                        "procedures": [{"nom": p.get("nom", ""), "description": p.get("description", "")}
                                       for p in savoir.load()],
                        "automatique": bool(cfg.get("memoire_automatique", True)),
                        "rappel": bool(cfg.get("rappel_automatique", True))},
            "interface": {"mode": self.mode, "premier_plan": self.top, "lecture": self.lecture,
                          "raccourci": (cfg.get("interface_options") or {}).get("raccourci", ""),
                          "clic": (cfg.get("interface_options") or {}).get("clic", "carte")},
        }

    def system(self) -> dict:
        """Onglet « Système » : mémoire, carte graphique, services, démarrage avec Windows."""
        from . import ressources, services
        cfg = self.core.config
        snap = ressources.snapshot(cfg)
        return {"ram": snap["ram"], "cartes": snap["cartes"], "comfyui": snap["comfyui"],
                "modeles": [{"nom": m["nom"], "mo": round(m["taille"] / ressources.MO),
                             "carte": round(100 * m["carte"] / m["taille"]) if m["taille"] else 0} for m in snap["modeles"]],
                "pics": dict(ressources.pics), "services": services.etat(cfg), "demarrage": services.autostart(),
                "reseau": services.local_only(cfg), "partage": bool(ressources.settings(cfg)["partage"])}

    def _system(self, body: dict) -> dict:
        from . import tools as _tools
        action = str(body.get("action") or "")
        if action == "liberer":
            args = ("ressources", {"action": "liberer", "cible": str(body.get("cible") or "tout")})
        elif action == "relancer":
            args = ("services", {"action": "relancer", "nom": str(body.get("nom") or "")})
        elif action == "demarrage":
            args = ("services", {"action": "demarrage_windows", "actif": bool(body.get("actif"))})
        elif action == "partage":
            from .config import save_setting
            self.core.config.setdefault("ressources", {})["partage"] = bool(body.get("actif"))
            save_setting("ressources", "partage", bool(body.get("actif")))
            return {"ok": True, "message": "Partage de la carte " + ("activé." if body.get("actif") else "coupé.")}
        else:
            raise ValueError("action inconnue")
        out = _tools.execute(*args)
        text = out.get("text", "") if isinstance(out, dict) else str(out)
        return {"ok": not text.startswith("ERREUR"), "message": text.removeprefix("ERREUR : ")[:300]}

    # --- actions (POST) ------------------------------------------------------
    def post(self, path: str, body: dict):
        text = str(body.get("text", "")).strip()
        if path == "/ask":
            if QUIT.match(plain(text)):
                return {"ok": True, "quitter": True}
            pieces = [p for p in (self._piece(i) for i in body.get("pieces") or []) if p]
            if not text and not pieces:
                raise ValueError("demande vide")
            self.on_typed()
            threading.Thread(target=self._ask, args=(text or "Regarde ce que je t'ai joint.", pieces),
                             daemon=True).start()
        elif path == "/confirm":
            self.answers.put(bool(body.get("ok")))
        elif path == "/reponse":
            self.replies.put(text)
        elif path == "/micro":
            if "appui" in body:                 # bouton tenu : appui-pour-parler ; relâché : c'est dit
                if self.on_hold is None:
                    raise ValueError("la voix n'est pas en service dans ce lancement")
                held = bool(body.get("appui"))
                self.on_hold(held)
                timer, self._hold_timer = getattr(self, "_hold_timer", None), None
                if timer is not None:
                    timer.cancel()
                if held:                        # oubli : au bout de 10 minutes, c'est envoyé quand même
                    self._hold_timer = threading.Timer(600, self._hold_end)
                    self._hold_timer.daemon = True
                    self._hold_timer.start()
            else:
                self.on_mic()
        elif path == "/stop":
            self.stop()
        elif path == "/lecture":
            self.lecture, self.lecture_choisie = bool(body.get("on")), True
            self._save()
        elif path == "/fenetre":
            return self._window(body)
        elif path == "/conversations":
            return self._conversations(body)
        elif path == "/projet":
            action = str(body.get("action") or "")
            if action not in ("ouvrir", "fermer", "dossier", "lancer", "arreter", "tester", "editeur"):
                raise ValueError("action de projet inconnue")
            from . import tools as _tools
            return {"ok": True, "texte": str(self._tool(_tools.execute, "projet", {
                "action": action, "nom": str(body.get("nom") or ""), "texte": str(body.get("texte") or "")}))}
        elif path == "/generations":
            from . import generations
            suivi = generations.courant()
            if suivi is None:
                raise ValueError("suivi des générations coupé")
            if body.get("action") == "cacher":
                suivi.cacher(str(body.get("id") or ""))
            else:
                threading.Thread(target=suivi.ouvrir, args=(str(body.get("id") or ""),), daemon=True).start()
        elif path == "/modele":
            return self._model(body)
        elif path == "/parametres/cle":
            return self._key(body)
        elif path == "/parametres/api":
            return self._api(body)
        elif path == "/parametres/voix":
            return self._voice(body)
        elif path == "/parametres/memoire":
            return self._memory(body)
        elif path == "/parametres/systeme":
            return self._system(body)
        else:
            return None
        return {"ok": True}

    def _ask(self, text: str, pieces: list) -> None:
        answer = self.core.ask(text, self, pieces=pieces) if pieces else self.core.ask(text, self)
        if self.lecture and self.on_say is not None and answer and not str(answer).startswith("(interrompu"):
            try:
                self.on_say(answer)
            except Exception as e:
                print(f"[interface] lecture à voix haute : {type(e).__name__}: {e}")

    # pièces jointes : rangées dans data/pieces, désignées ensuite par leur identifiant
    def _hold_end(self) -> None:
        if self.on_hold is not None:
            self.on_hold(False)
        try:
            self.core.emit("micro", "off")
        except Exception:
            pass

    def attach(self, name: str, data: bytes) -> dict:
        name = re.sub(r"[^\w .()\-]+", "_", Path(str(name)).name).strip(" .") or "piece"
        folder = _config.DATA / "pieces"
        folder.mkdir(parents=True, exist_ok=True)
        ident = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        (folder / ident).mkdir()
        (folder / ident / name[-120:]).write_bytes(data)
        try:                                            # joint aussi à la prochaine demande DITE (pas seulement tapée)
            self.core.attachments = (list(self.core.attachments) + [str(folder / ident / name[-120:])])[-10:]
            if self.on_depot is not None and (self.core.config.get("interface_options") or {}).get("depot_ecoute", True):
                self.on_depot()                         # comme sur la forme : il parle tout de suite, sans « Jarvis »
        except Exception:
            pass
        return {"id": ident, "nom": name[-120:], "taille": len(data)}

    def _piece(self, ident) -> str | None:
        if not re.fullmatch(r"[0-9a-f-]{10,40}", str(ident)):
            return None
        folder = _config.DATA / "pieces" / str(ident)
        files = sorted(folder.iterdir()) if folder.is_dir() else []
        return str(files[0]) if files else None

    def _conversations(self, body: dict) -> dict:
        if self.store is None:
            raise ValueError("conversations indisponibles")
        action, cid = body.get("action"), str(body.get("id", ""))
        if action in ("nouvelle", "ouvrir", "supprimer") and self.travail["actif"]:
            raise ValueError("une demande est en cours : attends sa fin ou arrête-la")
        if action == "nouvelle":
            conv = self.store.new()
        elif action == "ouvrir":
            conv = self.store.open(cid)
            if conv is None:
                raise ValueError("conversation introuvable")
        elif action == "renommer":
            if not self.store.rename(cid, str(body.get("titre", ""))):
                raise ValueError("titre vide ou conversation introuvable")
            conv = self.store.get(cid)
        elif action == "supprimer":
            if not self.store.delete(cid):
                raise ValueError("conversation introuvable")
            conv = self.store.get()
        else:
            raise ValueError("action inconnue")
        return {"ok": True, "courante": self.store.current, "id": conv["id"] if conv else ""}

    def _tool(self, fn, *args, phrase: str = ""):
        """Appelle un outil de réglage au nom de l'utilisateur : le clic dans la fenêtre est sa demande."""
        from .tools import registry
        before = registry.runtime.phrase
        registry.runtime.phrase = phrase or before
        try:
            out = str(fn(*args))
        finally:
            registry.runtime.phrase = before
        if out.startswith("ERREUR"):
            raise ValueError(out.replace("ERREUR : ", "", 1))
        return out

    def _model(self, body: dict) -> dict:
        from .tools import pc
        if body.get("profil"):
            return {"ok": True, "message": self._tool(pc.profil_modele, "changer", str(body["profil"]))}
        if body.get("fournisseur"):
            value = str(body["fournisseur"])
            return {"ok": True, "message": self._tool(pc.reglages, "changer", "cerveau", value,
                                                      phrase=f"passe en mode {value} (forfait mixte en ligne claude)")}
        raise ValueError("rien à changer")

    def _key(self, body: dict) -> dict:
        name = str(body.get("nom", ""))
        if body.get("supprimer"):
            return {"ok": True, "supprimee": coffre.delete(name)}
        return {"ok": True, "nom": coffre.put(name, str(body.get("valeur", "")))}

    def _api(self, body: dict) -> dict:
        if body.get("supprimer"):
            return {"ok": True, "supprimee": coffre.api_delete(str(body.get("nom", "")))}
        entry = coffre.api_put(str(body.get("nom", "")), str(body.get("url", "")), str(body.get("auth", "bearer")),
                               str(body.get("champ", "")), str(body.get("description", "")), str(body.get("cle", "")))
        return {"ok": True, "nom": entry["nom"]}

    def _voice(self, body: dict) -> dict:
        from .tools import pc
        if body.get("essai"):
            if self.on_say is None:
                raise ValueError("la voix n'est pas en service dans ce lancement")
            threading.Thread(target=self.on_say, args=(str(body.get("texte") or "Voici ma voix, avec ces réglages."),),
                             daemon=True).start()
            return {"ok": True}
        key, value = str(body.get("cle", "")), body.get("valeur")
        if key not in VOIX:
            raise ValueError("réglage inconnu")
        _, kind, bounds, _, direct = VOIX[key]
        if not direct:
            return {"ok": True, "message": self._tool(pc.reglages, "changer", key, str(value))}
        if kind == "nombre":
            value = max(bounds[0], min(bounds[1], float(str(value).replace(",", "."))))
            value = int(value) if key in ("phrases_max", "volume_voix", "conversation_veille") else value
        elif kind == "bool":
            value = bool(value) and str(value).lower() not in ("false", "0", "non")
        elif key == "coupure":
            value = {"true": True, "false": False}.get(str(value).lower(), "fort")
        else:
            value = str(value).strip().lower()
            if key == "appui_parler":
                from . import ecoute
                if value and not ecoute.parse_keys(value):
                    raise ValueError("touche inconnue (ex. ctrl droite, f9, ctrl+alt+espace)")
            elif key == "conversation":
                value = "suivi" if value == "suivi" else "continue"
            elif not value:
                raise ValueError("valeur vide")
        self.core.config["voix"][direct] = value
        _config.save_setting("voix", direct, value)
        return {"ok": True, "message": f"{VOIX[key][0]} : {value}"}

    def _memory(self, body: dict) -> dict:
        from .tools import extras, savoir, souvenirs
        action = body.get("action")
        text = " ".join(str(body.get("texte", "")).split())
        if action == "ajouter":
            if not text:
                raise ValueError("texte vide")
            if not extras.add_fact(text, str(body.get("categorie", ""))):
                raise ValueError("je le savais déjà")
        elif action == "modifier":
            old, facts = str(body.get("ancien", "")), extras.load_facts()
            fact = next((f for f in facts if f["texte"] == old), None)
            if fact is None or not text:
                raise ValueError("souvenir introuvable ou texte vide")
            fact["texte"] = text
            fact.pop("appui", None)                 # 0.45 : corrigé de sa main, ce n'est plus une supposition
            if body.get("categorie") is not None:
                fact["categorie"] = str(body.get("categorie"))
            extras._save_memory(facts)
        elif action == "supprimer":
            extras.forget_exact(str(body.get("ancien", "")))
        elif action == "supprimer_resume":
            day = str(body.get("jour", ""))
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                raise ValueError("jour invalide")
            (souvenirs._summaries() / f"{day}.md").unlink(missing_ok=True)
        elif action == "supprimer_procedure":
            name = str(body.get("nom", ""))
            savoir._save([p for p in savoir.load() if p.get("nom") != name])
        elif action == "reglage":
            name = {"automatique": "memoire_automatique", "rappel": "rappel_automatique"}.get(str(body.get("nom")))
            if name is None:
                raise ValueError("réglage inconnu")
            self.core.config[name] = bool(body.get("valeur"))
            _config.save_setting(None, name, bool(body.get("valeur")))
        else:
            raise ValueError("action inconnue")
        return {"ok": True}

    # --- fenêtre -----------------------------------------------------------
    def _window(self, body: dict) -> dict:
        if body.get("mode") in fenetre.MODES:
            self.set_mode(str(body["mode"]))
        if "premier_plan" in body:
            self.set_top(bool(body["premier_plan"]))
        if body.get("masquer"):
            self.hide_window()
        return {"ok": True, "mode": self.mode, "premier_plan": self.top}

    def handle(self) -> int | None:
        return fenetre.find(self.title)

    def set_mode(self, mode: str) -> None:
        if mode not in fenetre.MODES:
            return
        self.mode = mode
        self._save()
        fenetre.place(self.handle(), mode)
        self._push("mode", mode)

    def set_top(self, on: bool) -> None:
        self.top = bool(on)
        self._save()
        fenetre.topmost(self.handle(), self.top)
        self._push("premier_plan", "1" if self.top else "")

    def hide_window(self) -> bool:
        return fenetre.hide(self.handle())

    def toggle(self) -> None:
        """Raccourci clavier : montre la fenêtre, ou la range si elle est déjà devant."""
        hwnd = self.handle()
        if hwnd and fenetre.visible(hwnd):
            fenetre.hide(hwnd)
        else:
            self.open_window()

    def open_window(self, mode: str | None = None, page: str | None = None) -> bool:
        """Montre la fenêtre de Jarvis (fenêtre d'application Edge ou Chrome, sans barres de navigateur) au niveau
        demandé ; l'ouvre si elle n'existe pas encore."""
        with self.win_lock:
            if mode in fenetre.MODES:
                self.mode = mode
                self._save()
            hwnd = self.handle()
            starting = time.time() - self.launched < 8
            if self.opened() and (hwnd or not fenetre.WIN) or (starting and not hwnd):
                if mode:
                    fenetre.place(hwnd, self.mode)
                    self._push("mode", self.mode)
                if page:
                    self._push("page", page)
                fenetre.show(hwnd)
                return True
            if hwnd:                                    # fenêtre encore là mais page déconnectée : on la rouvre
                fenetre.close(hwnd)
            url = self.url + f"&m={self.mode}" + (f"&p={page}" if page else "")
            x, y, w, h = fenetre.geometry(self.mode)
            exe = find_browser()
            self.launched = time.time()
            if exe:
                profile = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Jarvis" / "fenetre"
                try:
                    subprocess.Popen([exe, f"--app={url}", f"--window-size={w},{h}", f"--window-position={x},{y}",
                                      f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                                      "--disable-features=Translate,msEdgeTranslate"])
                    threading.Thread(target=self._settle, daemon=True).start()
                    return True
                except OSError:
                    pass
            try:
                return bool(webbrowser.open(url))
            except Exception:
                return False

    def _settle(self) -> None:
        """Après l'ouverture : la fenêtre trouvée, mise à sa place et, si demandé, gardée au premier plan."""
        for _ in range(60):
            time.sleep(0.25)
            hwnd = self.handle()
            if hwnd:
                fenetre.place(hwnd, self.mode)
                if self.top:
                    fenetre.topmost(hwnd, True)
                fenetre.show(hwnd)
                return


def _version() -> str:
    from . import __version__
    return __version__


def find_browser() -> str | None:
    if sys.platform != "win32":
        return shutil.which("msedge") or shutil.which("google-chrome") or shutil.which("chromium")
    roots = [os.environ.get(v, "") for v in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
    for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for root in roots:
            path = Path(root) / rel
            if root and path.exists():
                return str(path)
    return shutil.which("msedge") or shutil.which("chrome")
