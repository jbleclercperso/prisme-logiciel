"""Cartes de choix : dès qu'il y a plusieurs options, Jarvis les montre au premier plan sous forme de cartes
numérotées (image, titre, sous-titre). On choisit d'un clic, en disant le numéro (« la 3 », « la troisième »),
ou un mot de la carte (sa liste `say`, son titre). Une phrase comme « annule » ou « aucune » abandonne.

Utilisable par n'importe quelle fonction de Jarvis :

    from jarvis import cartes
    carte = cartes.choisir("Quel LoRA ?", [{"title": "…", "subtitle": "…", "image": "https://…", "say": ["…"]}, …])

Une carte est un dict : `title` (obligatoire), `subtitle`, `image`, `video`, `say` (mots acceptés à la voix),
`id` (rendu tel quel), `n` (numéro ; sinon sa place, à partir de 1). Rien d'autre n'est affiché : jamais de nom
de fichier.

La page est servie par un petit serveur qui n'écoute que sur cet ordinateur (127.0.0.1, port libre) et exige
un jeton tiré pour ce choix : aucun site ni autre appareil ne peut répondre à la place de l'utilisateur.
`flou=True` floute les images (survol ou bouton pour les voir), comme la bibliothèque du Studio.
"""
from __future__ import annotations

import html as _html
import json
import os
import queue
import re
import secrets
import subprocess
import threading
import time
import unicodedata
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ANNULER = re.compile(r"\b(annule|annuler|aucune?|rien|laisse tomber|stop|arrete|non merci|pas besoin|oublie)\b")
ORDINAUX = {"premier": 1, "premiere": 1, "un": 1, "une": 1, "deuxieme": 2, "second": 2, "seconde": 2, "deux": 2,
            "troisieme": 3, "trois": 3, "quatrieme": 4, "quatre": 4, "cinquieme": 5, "cinq": 5, "sixieme": 6,
            "six": 6, "septieme": 7, "sept": 7, "huitieme": 8, "huit": 8, "neuvieme": 9, "neuf": 9, "dixieme": 10,
            "dix": 10, "onzieme": 11, "onze": 11, "douzieme": 12, "douze": 12, "treizieme": 13, "treize": 13,
            "quatorzieme": 14, "quatorze": 14, "quinzieme": 15, "quinze": 15, "seizieme": 16, "seize": 16,
            "dernier": -1, "derniere": -1}
# mots sans valeur autour d'un numéro : « je prends la numéro 3 s'il te plaît »
REMPLISSAGE = {"la", "le", "l", "les", "numero", "num", "no", "n", "carte", "choix", "option", "je", "prends", "prend",
               "veux", "voudrais", "mets", "met", "choisis", "choisi", "celle", "celui", "ci", "ca", "c", "est", "plutot",
               "alors", "euh", "bon", "ok", "oui", "va", "pour", "s", "il", "te", "plait", "stp", "svp", "merci",
               "jarvis", "donc", "a", "de", "du", "en", "photo", "image", "lora", "modele"}


def fold(text: str) -> str:
    """Minuscules sans accents ni ponctuation (« LTX-2.3 » → « ltx 2.3 »)."""
    s = unicodedata.normalize("NFKD", str(text or "").lower().replace("’", "'"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^\w.]+|(?<!\d)\.|\.(?!\d)", " ", s)
    return " ".join(s.replace("_", " ").split())


def normaliser(cartes: list[dict]) -> list[dict]:
    out = []
    for i, c in enumerate(cartes or [], 1):
        if not isinstance(c, dict) or not str(c.get("title") or "").strip():
            continue
        c = dict(c)
        c["n"] = int(c.get("n") or i)
        c["say"] = [str(s) for s in (c.get("say") or []) if str(s).strip()]
        out.append(c)
    return out


def _numero(f: str, nmax: int) -> int | None:
    """Le numéro dit, si la phrase n'est QUE ça (au remplissage près) : « la 3 », « numéro trois », « la troisième »."""
    mots = [m for m in f.split() if m not in REMPLISSAGE]
    if len(mots) == 1:
        m = mots[0]
        n = int(m) if m.isdigit() else ORDINAUX.get(m)
        if n == -1:
            return nmax
        if n and 1 <= n <= nmax:
            return n
    return None


def candidats(texte: str, cartes: list[dict]) -> list[dict]:
    """Les cartes que la phrase désigne, la meilleure d'abord (plusieurs = ambigu)."""
    cartes = normaliser(cartes)
    f = fold(texte)
    if not f or not cartes:
        return []
    n = _numero(f, max(c["n"] for c in cartes))
    if n is not None:
        return [c for c in cartes if c["n"] == n][:1]
    padded = f" {f} "
    mots = {m for m in f.split() if m not in REMPLISSAGE and len(m) >= 2 and m not in ORDINAUX}
    scores = []
    for c in cartes:
        # 1) nombre de mots dits présents sur la carte (« positions wan », « la v3 en LTX ») ;
        # 2) à égalité, la plus longue expression reconnue telle quelle (titre, morceau de titre, mot de `say`)
        hay = set(fold(" ".join([c["title"], *c["say"]])).split())
        k = len(mots & hay)
        best = 0
        phrases = [c["title"], *c["say"], *re.split(r"\s*[·|/(),]\s*", str(c["title"]))]
        for phrase in phrases:
            p = fold(phrase)
            if len(p) >= 3 and f" {p} " in padded:
                best = max(best, len(p))
        if k or best:
            scores.append(((k, best), c))
    if not scores:
        isoles = [k for k in ORDINAUX if k not in ("un", "une", "second", "seconde")]
        m = re.search(r"\b(" + "|".join(sorted(isoles, key=len, reverse=True)) + r"|\d+)\b", f)
        if m and len(f.split()) <= 6:                       # « la troisième en haut » : un ordinal isolé
            k = int(m.group(1)) if m.group(1).isdigit() else ORDINAUX[m.group(1)]
            k = max(c["n"] for c in cartes) if k == -1 else k
            return [c for c in cartes if c["n"] == k][:1]
        return []
    top = max(s for s, _ in scores)
    return [c for s, c in scores if s == top]


def resoudre(texte: str, cartes: list[dict]) -> dict | None:
    """La carte désignée par la phrase, ou None (rien de clair, ou plusieurs cartes possibles)."""
    found = candidats(texte, cartes)
    return found[0] if len(found) == 1 else None


# --------------------------------------------------------------------------- page
PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITRE__</title>
<style>
  :root { --fond:#14151b; --carte:#1f2029; --encre:#f1f1f5; --doux:#9a9aab; --a1:#7c83fd; --ok:#22a078; }
  * { box-sizing:border-box; }
  body { margin:0; padding:18px 20px 24px; background:var(--fond); color:var(--encre);
         font:15px/1.45 "Segoe UI", system-ui, sans-serif; }
  header { display:flex; align-items:baseline; gap:14px; flex-wrap:wrap; margin-bottom:14px; }
  h1 { font-size:20px; font-weight:600; margin:0; }
  .aide { color:var(--doux); font-size:13px; }
  .actions { margin-left:auto; display:flex; gap:8px; }
  button.petit { background:#2a2b36; color:var(--encre); border:0; border-radius:99px; padding:6px 14px; cursor:pointer; font:inherit; font-size:13px; }
  button.petit:hover { background:#353646; }
  .grille { display:grid; grid-template-columns:repeat(auto-fill, minmax(210px, 1fr)); gap:14px; }
  .carte { position:relative; background:var(--carte); border-radius:16px; overflow:hidden; cursor:pointer;
           border:2px solid transparent; transition:transform .12s, border-color .12s; }
  .carte:hover { transform:translateY(-2px); border-color:var(--a1); }
  .carte.choisie { border-color:var(--ok); }
  .im { aspect-ratio:4/5; background:#2a2b36; display:flex; align-items:center; justify-content:center; overflow:hidden; }
  .im img, .im video { width:100%; height:100%; object-fit:cover; display:block; }
  .im .vide { font-size:44px; color:#555; }
  .flou .im img, .flou .im video { filter:blur(16px) saturate(.8); transform:scale(1.08); transition:filter .2s; }
  .flou .carte:hover .im img, .flou .carte:hover .im video { filter:none; transform:none; }
  .num { position:absolute; left:10px; top:10px; min-width:34px; height:34px; padding:0 8px; border-radius:99px;
         background:rgba(0,0,0,.72); font-weight:700; font-size:18px; display:flex; align-items:center; justify-content:center; }
  .txt { padding:10px 12px 12px; }
  .titre { font-weight:600; font-size:15px; }
  .sous { color:var(--doux); font-size:12.5px; margin-top:3px; display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden; }
  #fin { display:none; position:fixed; inset:0; background:rgba(10,11,15,.86); align-items:center; justify-content:center;
         font-size:22px; text-align:center; padding:20px; }
</style></head>
<body class="__FLOU__">
<header><h1>__TITRE__</h1><span class="aide">__AIDE__</span>
<div class="actions">__BOUTON_FLOU__<button class="petit" id="aucun">Aucune</button></div></header>
<div class="grille">__CARTES__</div>
<div id="fin"></div>
<script>
const T = "__JETON__";
function fin(msg) { const f = document.getElementById('fin'); f.textContent = msg; f.style.display = 'flex';
  setTimeout(() => window.close(), 1300); }
function envoyer(n) {
  fetch('/choix?t=' + T + '&n=' + n, {method: 'POST'}).then(r => r.json()).then(d => fin(d.texte || 'Choisi.'))
    .catch(() => fin('Choix envoyé.'));
  document.querySelectorAll('.carte').forEach(c => c.classList.toggle('choisie', c.dataset.n == n));
}
document.querySelectorAll('.carte').forEach(c => c.onclick = () => envoyer(c.dataset.n));
document.getElementById('aucun').onclick = () => envoyer(0);
const bf = document.getElementById('voir'); if (bf) bf.onclick = () => {
  document.body.classList.toggle('flou'); bf.textContent = document.body.classList.contains('flou') ? 'Voir les images' : 'Flouter'; };
document.addEventListener('keydown', e => { const k = parseInt(e.key, 10);
  if (k >= 1 && k <= 9 && document.querySelector('.carte[data-n="' + k + '"]')) envoyer(k);
  if (e.key === 'Escape') envoyer(0); });
setInterval(() => fetch('/etat?t=' + T).then(r => r.json()).then(d => { if (d.fini) fin(d.texte || 'C\\'est choisi.'); })
  .catch(() => window.close()), 1000);
window.focus();
</script></body></html>"""


def _carte_html(c: dict) -> str:
    e = _html.escape
    img = str(c.get("image") or "")
    vid = str(c.get("video") or "")
    if img.startswith(("http://", "https://", "data:image/")):
        media = f'<img src="{e(img)}" loading="lazy" referrerpolicy="no-referrer" alt="">'
    elif vid.startswith(("http://", "https://")):
        media = f'<video src="{e(vid)}" muted loop autoplay playsinline></video>'
    else:
        media = '<span class="vide">◇</span>'
    sous = f'<div class="sous">{e(str(c.get("subtitle") or ""))}</div>' if c.get("subtitle") else ""
    return (f'<div class="carte" data-n="{c["n"]}"><div class="im">{media}</div><div class="num">{c["n"]}</div>'
            f'<div class="txt"><div class="titre">{e(str(c["title"]))}</div>{sous}</div></div>')


def page(titre: str, cartes: list[dict], jeton: str, flou: bool = False, aide: str = "") -> str:
    cartes = normaliser(cartes)
    aide = aide or "Clique sur une carte, ou dis son numéro (« la 3 ») ou un de ses mots."
    return (PAGE.replace("__TITRE__", _html.escape(titre)).replace("__AIDE__", _html.escape(aide))
            .replace("__FLOU__", "flou" if flou else "")
            .replace("__BOUTON_FLOU__", '<button class="petit" id="voir">Voir les images</button>' if flou else "")
            .replace("__JETON__", jeton).replace("__CARTES__", "".join(_carte_html(c) for c in cartes)))


# --------------------------------------------------------------------------- serveur et fenêtre
class Choix:
    """Un choix affiché : le serveur de la page, la file des clics, l'état « fini » que la page surveille."""

    def __init__(self, titre: str, cartes: list[dict], flou: bool = False, aide: str = ""):
        self.cartes = normaliser(cartes)
        self.jeton = secrets.token_urlsafe(18)
        self.clics: queue.Queue = queue.Queue()
        self.fini = False
        self.texte_fin = ""
        self._page = page(titre, self.cartes, self.jeton, flou, aide).encode("utf-8")
        owner = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):                      # silencieux
                pass

            def _ok(self, body: bytes, kind: str = "application/json") -> None:
                self.send_response(200)
                self.send_header("Content-Type", kind + "; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _auth(self) -> dict | None:
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if not secrets.compare_digest(q.get("t", ""), owner.jeton):
                    self.send_response(403)
                    self.end_headers()
                    return None
                q["_path"] = u.path
                return q

            def do_GET(self):
                q = self._auth()
                if q is None:
                    return
                if q["_path"] == "/etat":
                    return self._ok(json.dumps({"fini": owner.fini, "texte": owner.texte_fin}).encode())
                return self._ok(owner._page, "text/html")

            def do_POST(self):
                q = self._auth()
                if q is None:
                    return
                if q["_path"] != "/choix":
                    return self._ok(b"{}")
                try:
                    n = int(q.get("n", "0"))
                except ValueError:
                    n = 0
                carte = next((c for c in owner.cartes if c["n"] == n), None)
                owner.clics.put(carte or {})
                texte = f"Choisi : {carte['title']}" if carte else "Aucune carte choisie."
                self._ok(json.dumps({"texte": texte}, ensure_ascii=False).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/?t={self.jeton}"

    def ouvrir(self, largeur: int = 980, hauteur: int = 760) -> str:
        return ouvrir_fenetre(self.url, largeur, hauteur)

    def terminer(self, texte: str = "") -> None:
        """La page se ferme d'elle-même à sa prochaine visite d'état, puis le serveur s'arrête."""
        self.fini, self.texte_fin = True, texte
        threading.Timer(4.0, self.server.shutdown).start()


def ouvrir_fenetre(url: str, largeur: int = 980, hauteur: int = 760) -> str:
    """Fenêtre d'application (Chrome / Edge en mode --app) au premier plan, sinon le navigateur par défaut."""
    if os.environ.get("JARVIS_SANS_FENETRE"):
        return "non ouverte (mode test)"
    try:
        from .hud import find_browser
        exe = find_browser()
    except Exception:
        exe = None
    if exe:
        profile = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Jarvis" / "cartes"
        try:
            subprocess.Popen([exe, f"--app={url}", f"--window-size={largeur},{hauteur}", f"--user-data-dir={profile}",
                              "--no-first-run", "--no-default-browser-check"])
            return "ouverte"
        except OSError:
            pass
    webbrowser.open(url)
    return "ouverte dans le navigateur"


def choisir(titre: str, cartes: list[dict], question: str = "", attente: float = 180.0, flou: bool = False,
            core=None, aide: str = "") -> dict | None:
    """Montre les cartes et attend le choix : clic, numéro ou mot dit (ou tapé dans la fenêtre de Jarvis).
    Renvoie la carte choisie, ou None (annulé, rien compris deux fois, ou pas de réponse à temps).
    Une seule carte : elle est rendue sans rien demander."""
    cartes = normaliser(cartes)
    if not cartes:
        return None
    if len(cartes) == 1:
        return cartes[0]
    if core is None:
        try:
            from .tools.registry import runtime
            core = runtime.core
        except Exception:
            core = None
    choix = Choix(titre, cartes, flou, aide)
    choix.ouvrir()
    fin = time.monotonic() + attente
    reponses: queue.Queue = queue.Queue()
    question = question or f"{titre} Dis le numéro de la carte, ou clique dessus."

    def ecouter(q: str) -> None:
        try:
            reponses.put(str(core.question(q, None, default="", wait=max(5.0, fin - time.monotonic())) or ""))
        except Exception as e:
            print(f"[cartes] {type(e).__name__}: {e}")
            reponses.put("")

    essais = 0
    if core is not None:
        threading.Thread(target=ecouter, args=(question,), daemon=True).start()
    resultat = None
    try:
        while time.monotonic() < fin:
            try:
                clic = choix.clics.get(timeout=0.25)
                resultat = clic or None                     # {} = « Aucune »
                break
            except queue.Empty:
                pass
            try:
                dit = reponses.get_nowait()
            except queue.Empty:
                continue
            if not dit.strip():                             # silence : la fenêtre reste, le clic suffit
                continue
            if ANNULER.search(fold(dit)) and not candidats(dit, cartes):
                break
            trouve = candidats(dit, cartes)
            if len(trouve) == 1:
                resultat = trouve[0]
                break
            essais += 1
            if essais >= 2 or core is None:
                continue                                    # plus de relance à la voix : le clic reste possible
            if trouve:
                q = "Plusieurs cartes correspondent : " + ", ".join(str(c["n"]) for c in trouve[:5]) + ". Laquelle ?"
            else:
                q = "Je n'ai pas compris. Dis le numéro de la carte."
            threading.Thread(target=ecouter, args=(q,), daemon=True).start()
    finally:
        panel = getattr(core, "panel", None) if core is not None else None
        if panel is not None:
            try:
                panel.question_done()                       # une question restée affichée dans la fenêtre de Jarvis
            except Exception:
                pass
        choix.terminer(f"Choisi : {resultat['title']}" if resultat else "Choix abandonné.")
    return resultat
