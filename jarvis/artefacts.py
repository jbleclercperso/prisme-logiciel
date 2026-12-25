"""Artefacts visuels : UNE petite fenêtre « Jarvis · Aperçu », posée en haut à droite, où Jarvis montre ses
résultats en cartes soignées (gros fichiers, place prise, liens d'une recherche, fiche libre) pendant que JB
continue à naviguer. La fenêtre s'ouvre au premier artefact, puis se met à jour toute seule : plus de nouvelle
fenêtre à chaque fiche. Le rendu est fait ici, d'après des données : le modèle n'écrit pas de HTML (lent, brut).

Serveur local (127.0.0.1, jeton) : GET / (la page), GET /etat?apres=N (attente longue des nouveautés),
POST /ouvrir {chemin} (montre le fichier dans l'Explorateur, au clic de JB)."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config as _config

PAGE = Path(__file__).with_name("artefacts.html")
PLUS = Path(__file__).with_name("artefacts_plus.js")     # rendus et actions ajoutés par d'autres modules (facultatif)
RENDU = Path(__file__).with_name("artefacts_rendu.js")   # rendus « premium » : recette, mémoire, dossiers, listes
STUDIO_JS = Path(__file__).with_name("artefacts_studio.js")   # panneau « Nouvelle création » du Studio
GARDER = 20                                 # artefacts gardés (flèches ‹ › dans la fenêtre)

# Actions déclenchées depuis l'encadré (POST /action {nom, donnees}) : nom → fonction(donnees) → réponse JSON.
# Les modules s'y inscrivent (ex. carte_pc : « ouvrir_choix »). Seul l'encadré, avec le jeton, peut les appeler.
actions: dict = {}
studio = None               # suivi du Studio (studio_suivi.etat) : bandeau des générations en haut de l'encadré

_lock = threading.Condition()
_etat = {"items": [], "seq": 0, "server": None, "port": 0, "token": "", "vu": 0.0, "ouverte_a": 0.0, "pl": 0,
         "montre_a": 0.0}


# --------------------------------------------------------------------------- formats
def taille(octets: float) -> str:
    """1 234 567 890 → « 1,15 Go » (à la française)."""
    n = float(octets or 0)
    for unit in ("octets", "Ko", "Mo", "Go", "To"):
        if n < 1024 or unit == "To":
            if unit == "octets":
                return f"{int(n)} octets"
            return (f"{n:.1f}" if n < 100 else f"{n:.0f}").replace(".", ",") + f" {unit}"
        n /= 1024
    return ""


def pct(x: float) -> str:
    return (f"{x:.1f}" if x < 10 else f"{x:.0f}").replace(".", ",") + " %"


# --------------------------------------------------------------------------- publication
def montrer(genre: str, titre: str, donnees: dict, sous_titre: str = "", ident: str = "") -> str:
    """Affiche (ou remplace, même `ident`) un artefact. genre : fichiers | classement | liens | html | attente.
    Renvoie « affichée » / « non ouverte (mode test) »."""
    item = {"genre": genre, "titre": titre, "sous_titre": sous_titre, "donnees": donnees,
            "heure": time.strftime("%H:%M"), "ident": ident or f"a{time.time():.3f}"}
    with _lock:
        items = _etat["items"]
        for i, old in enumerate(items):
            if old["ident"] == item["ident"]:
                items[i] = item
                break
        else:
            items.append(item)
            del items[:-GARDER]
        _etat["seq"] += 1
        _etat["montre_a"] = time.time()
        item["seq"] = _etat["seq"]
        _lock.notify_all()
    _sauver(item)
    return _fenetre()


def bouger() -> None:
    """L'encadré doit se reposer (l'encadré de lecture de la voix coupée vient d'apparaître ou de partir)."""
    with _lock:
        _etat["pl"] += 1
        _lock.notify_all()


def montre_depuis(t: float) -> bool:
    """Un artefact a-t-il été montré depuis l'instant t (time.time()) ?"""
    return _etat["montre_a"] >= t


def _sauver(item: dict) -> None:
    """Le dernier artefact, en page autonome dans data/fiches (consultable plus tard, et pour les essais)."""
    if item["genre"] in ("attente", "html"):        # une fiche « html » est déjà enregistrée par l'outil afficher
        return
    try:
        folder = _config.DATA / "fiches"
        folder.mkdir(parents=True, exist_ok=True)
        for old in sorted(folder.glob("*.html"))[:-30]:
            old.unlink(missing_ok=True)
        page = page_autonome([item])
        slug = "".join(c if c.isalnum() else "-" for c in item["titre"].lower())[:40].strip("-") or "fiche"
        (folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}.html").write_text(page, encoding="utf-8")
    except OSError as e:
        print(f"[artefacts] fiche non enregistrée : {e}")


def _plus() -> str:
    out = []
    for f in (PLUS, RENDU, STUDIO_JS):
        try:
            out.append(f.read_text(encoding="utf-8"))
        except OSError:
            pass
    return "\n;\n".join(out)


def page_autonome(items: list) -> str:
    """La page avec ces artefacts dedans (sans serveur) : essais et aperçus. plus.js y est incorporé."""
    page = PAGE.read_text(encoding="utf-8").replace(
        '<script src="/plus.js"></script>', "<script>\n" + _plus().replace("</script", "<\\/script") + "\n</script>")
    return page.replace(
        "/*__DONNEES__*/", "window.ARTEFACTS = " + json.dumps(items, ensure_ascii=False).replace("</", "<\\/") + ";")


# --------------------------------------------------------------------------- serveur
def _serveur() -> str:
    if _etat["server"] is not None:
        return f"http://127.0.0.1:{_etat['port']}/?t={_etat['token']}"
    _etat["token"] = secrets.token_urlsafe(16)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _ok(self) -> bool:
            return parse_qs(urlparse(self.path).query).get("t", [""])[0] == _etat["token"]

        def _send(self, code: int, body, ctype: str = "application/json; charset=utf-8") -> None:
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if urlparse(self.path).path == "/plus.js":          # du code, sans données : servi sans jeton
                return self._send(200, _plus().encode("utf-8"), "text/javascript; charset=utf-8")
            if not self._ok():
                return self._send(403, {"erreur": "jeton"})
            url = urlparse(self.path)
            if url.path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if url.path == "/etat":
                q = parse_qs(url.query)
                try:
                    after = int(q.get("apres", ["0"])[0])
                    pl = int(q.get("pl", ["-1"])[0])
                except ValueError:
                    after, pl = 0, -1
                with _lock:
                    _etat["vu"] = time.time()
                    if _etat["seq"] <= after and (pl < 0 or pl == _etat["pl"]):
                        _lock.wait(20)
                    _etat["vu"] = time.time()
                    return self._send(200, {"seq": _etat["seq"], "items": list(_etat["items"]), "pl": _etat["pl"]})
            if url.path == "/studio":                         # générations du Studio (état en cache)
                return self._send(200, studio() if callable(studio) else {"seq": 0, "lignes": []})
            if url.path == "/place":
                try:
                    h = float(parse_qs(url.query).get("h", ["300"])[0])
                except ValueError:
                    h = 300.0
                return self._send(200, place(h))
            return self._send(404, {"erreur": "inconnu"})

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))     # lu d'abord : réponse propre
            if not self._ok():
                return self._send(403, {"erreur": "jeton"})
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                body = {}
            path = urlparse(self.path).path
            if path == "/ouvrir":
                return self._send(200, {"ok": montrer_dans_explorateur(str(body.get("chemin") or ""))})
            if path == "/action":
                return self._send(200, action(str(body.get("nom") or ""), body.get("donnees")))

            return self._send(404, {"erreur": "inconnu"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    _etat["server"], _etat["port"] = server, server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True, name="artefacts").start()
    return f"http://127.0.0.1:{_etat['port']}/?t={_etat['token']}"


def action(nom: str, donnees) -> dict:
    """Une action demandée par l'encadré : {"ok": bool, "resultat": ...} ou {"ok": False, "erreur": ...}."""
    fn = actions.get(nom)
    if fn is None:
        return {"ok": False, "erreur": f"action inconnue : {nom}"}
    try:
        return {"ok": True, "resultat": fn(donnees if donnees is not None else {})}
    except Exception as e:
        return {"ok": False, "erreur": f"{type(e).__name__}: {e}"[:300]}


def montrer_dans_explorateur(chemin: str) -> bool:
    """Clic de JB sur une ligne : l'Explorateur s'ouvre sur le fichier, sélectionné. Rien n'est lancé ni effacé."""
    p = Path(chemin)
    if not chemin or not p.exists() or sys.platform != "win32":
        return False
    try:
        subprocess.Popen(["explorer", "/select,", str(p)] if p.is_file() else ["explorer", str(p)])
        return True
    except OSError:
        return False


LARGEUR = 400                # largeur de l'encadré, pixels logiques (l'écran à 100 %)
ancre = None                 # bulle de Jarvis : fonction () -> (x, y, largeur, hauteur) en pixels écran (widget.py)
_proc = {"p": None}


def place(hauteur_css: float) -> dict:
    """Où poser l'encadré, en pixels logiques : juste au-dessus de la bulle, aligné sur son bord droit, à la
    hauteur du contenu (au plus les deux tiers de l'écran). Sans bulle (fenêtre de conversation seule) : en bas à
    droite."""
    from . import fenetre
    sc = fenetre.scale() or 1.0
    left, top, right, bottom = (v / sc for v in fenetre.work_area())
    w = LARGEUR
    try:                                                    # 21/12 : réglable (« fais l'artefact plus petit »)
        from .tools.registry import runtime
        part = float(((runtime.config or {}).get("artefacts") or {}).get("hauteur_max") or 0.66)
    except Exception:
        part = 0.66
    h = max(120, min(float(hauteur_css or 300), (bottom - top) * max(0.2, min(0.9, part))))
    a = None
    try:
        a = ancre() if callable(ancre) else None
    except Exception:
        a = None
    if a:
        ax, ay, aw, ah = (v / sc for v in a)
        x, y = ax + aw - w - 12, ay - h - 8
        if y < top and ay - 8 - top >= 260:                 # contenu haut : l'encadré défile, il reste au-dessus
            h, y = ay - 8 - top, top
        elif y < top:                                       # pas la place au-dessus : à gauche de la bulle
            x, y = ax - w - 8, max(top, ay + ah - h)
    else:
        x, y = right - w - 16, bottom - h - 16
    x, y = max(left, min(x, right - w)), max(top, y)
    if os.environ.get("JARVIS_APERCU_HORS_ECRAN"):           # essais : la vraie fenêtre, mais hors de l'écran
        x -= 5000
    return {"x": int(x), "y": int(y), "w": int(w), "h": int(h)}


def _fenetre() -> str:
    """Montre l'encadré. Lancé une fois (processus jarvis.apercu, fenêtre sans bord) ; ensuite la page reçoit
    chaque nouveau résultat, se remontre et s'ajuste toute seule."""
    if os.environ.get("JARVIS_SANS_FENETRE") or Path(sys.argv[0] or "").name.startswith(("test_", "autotest")):
        return "non ouverte (mode test)"           # jamais de fenêtre sur l'écran de JB pendant les essais
    url = _serveur()
    p = _proc["p"]
    if p is not None and p.poll() is None:
        return "affichée"
    now = time.time()
    if now - _etat["ouverte_a"] < 8 and now - _etat["vu"] < 30:
        return "affichée"
    _etat["ouverte_a"] = now
    try:
        import webview  # noqa: F401
        flags = 0x08000000 if sys.platform == "win32" else 0      # CREATE_NO_WINDOW : pas de console
        exe = sys.executable
        if exe.lower().endswith("python.exe") and Path(exe[:-10] + "pythonw.exe").exists():
            exe = exe[:-10] + "pythonw.exe"
        avant = 0
        try:
            import ctypes
            avant = int(ctypes.windll.user32.GetForegroundWindow() or 0)
        except Exception:
            pass
        _proc["p"] = subprocess.Popen([exe, "-m", "jarvis.apercu", url, str(avant)], cwd=str(Path(__file__).resolve().parent.parent),
                                      creationflags=flags)
        return "affichée"
    except ImportError:
        print("[artefacts] pywebview absent : aperçu dans une fenêtre d'application (avec barre de titre)")
    except OSError as e:
        print(f"[artefacts] encadré non lancé : {e}")
    from .hud import find_browser
    exe = find_browser()
    g = place(420)
    if exe:
        profile = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Jarvis" / "apercu"
        try:
            subprocess.Popen([exe, f"--app={url}", f"--window-size={g['w']},{g['h']}", f"--window-position={g['x']},{g['y']}",
                              f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check"])
            return "affichée"
        except OSError:
            pass
    import webbrowser
    webbrowser.open(url)
    return "affichée dans le navigateur"


def ouvrir_cadre() -> str:
    """L'encadré sans nouvel artefact (bandeau du Studio) : lancé s'il ne l'est pas ; sinon la page se remontre
    d'elle-même."""
    return _fenetre()


def fermer() -> None:
    """À l'arrêt de Jarvis : l'encadré (processus lancé par Jarvis) s'en va aussi."""
    p = _proc["p"]
    if p is not None and p.poll() is None:
        p.terminate()


import atexit  # noqa: E402
atexit.register(fermer)
