"""Générations du Studio : suivi des créations en cours (images, vidéos) et petite barre toujours visible.

Le Studio tourne à part (http://127.0.0.1:8190, sans clé en local) ; Jarvis ne fait que le lire :
GET /studio-api/jobs → {"active": [...], "recent": [...]}. Rien n'est modifié côté Studio.

- `lignes()` : une ligne par création (nom, état, %, temps restant), calculée à l'instant.
- `Suivi` : fil discret qui interroge le Studio (toutes les 2,5 s s'il y a des créations actives, lentement
  sinon), repère celles qui finissent et prévient.
- `Barre` : le panneau Tk posé au-dessus de la forme, montré seulement quand il y a quelque chose à voir.

Coupé par défaut (`generations.actif: false`) : l'encadré a déjà son bandeau (`jarvis/studio_suivi.py`,
`studio_app.suivi`). N'activer que l'un des deux, sinon double affichage et double notification.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import threading
import time
import urllib.request
import webbrowser
from urllib.parse import quote

DEFAUT = {"actif": False, "adresse": "http://127.0.0.1:8190",
          "rythme": 2.5,            # secondes entre deux lectures quand des créations sont actives
          "repos": 20,              # … quand il n'y en a pas
          "garde_min": 10,          # une création finie reste affichée ce nombre de minutes
          "notification": True, "voix": False, "lignes_max": 10}

ETATS = {"waiting": "file", "queued": "file", "pending": "file", "running": "cours", "done": "fini",
         "error": "erreur", "failed": "erreur", "cancelled": "annule", "canceled": "annule"}
LIBELLES = {"file": "en file", "cours": "en cours", "fini": "fini", "erreur": "erreur", "annule": "annulée"}
ACTIFS = ("file", "cours")


def reglages(config: dict | None) -> dict:
    out = dict(DEFAUT)
    out.update((config or {}).get("generations") or {})
    out["adresse"] = str(out["adresse"]).rstrip("/")
    return out


def _nombre(v, defaut: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return defaut


def instant(v) -> float | None:
    """Un horodatage du Studio en secondes : accepte secondes, millisecondes ou date ISO."""
    if v in (None, "", 0, False):
        return None
    try:
        n = float(v)
        return n / 1000.0 if n > 1e11 else n
    except (TypeError, ValueError):
        pass
    try:
        return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def etat(job: dict) -> str:
    return ETATS.get(str(job.get("status", "")).lower(), "file")


def avancement(job: dict, now: float | None = None) -> float:
    """Entre 0 et 1. (segDone + value/max) / nseg si max > 0, sinon temps écoulé / estimate, plafonné à 95 %
    tant que ce n'est pas fini."""
    e = etat(job)
    if e == "fini":
        return 1.0
    if e != "cours":
        return 0.0
    now = time.time() if now is None else now
    p = job.get("progress") or {}
    value, maxi = _nombre(p.get("value")), _nombre(p.get("max"))
    nseg = max(1.0, _nombre(job.get("nseg"), 1.0))
    if maxi > 0:
        frac = (_nombre(job.get("segDone")) + min(1.0, max(0.0, value / maxi))) / nseg
        return max(0.0, min(0.99, frac))
    debut, estime = instant(job.get("started")), _nombre(job.get("estimate"))
    if debut and estime > 0:
        return max(0.0, min(0.95, (now - debut) / estime))
    return 0.0


def restant(job: dict, now: float | None = None) -> float | None:
    """Secondes qui restent, si on peut le dire : d'après l'allure réelle dès 5 % faits, sinon d'après
    l'estimation du Studio. En file : la durée estimée de la création."""
    e = etat(job)
    estime = _nombre(job.get("estimate"))
    if e == "file":
        return estime if estime > 0 else None
    if e != "cours":
        return None
    now = time.time() if now is None else now
    debut = instant(job.get("started"))
    ecoule = max(0.0, now - debut) if debut else None
    p = job.get("progress") or {}
    frac = avancement(job, now)
    if _nombre(p.get("max")) > 0 and frac >= 0.05 and ecoule is not None:
        return max(0.0, ecoule * (1.0 - frac) / frac)
    if estime > 0 and ecoule is not None:
        return max(0.0, estime - ecoule)
    return None


def duree(s: float | None) -> str:
    if s is None:
        return ""
    s = int(round(s))
    if s < 60:
        return f"{max(1, s)} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d}" if s < 600 else f"{round(s / 60)} min"
    return f"{s // 3600} h {(s % 3600) // 60:02d}"


def ligne(job: dict, base: str, now: float | None = None) -> dict:
    e = etat(job)
    res = job.get("result") or {}
    fichier, vignette = res.get("file"), res.get("thumb")
    r = restant(job, now)
    p = job.get("progress") or {}
    return {"id": str(job.get("id", "")), "nom": str(job.get("label") or job.get("id") or "Création"),
            "etat": e, "libelle": LIBELLES[e], "pct": int(round(avancement(job, now) * 100)),
            "restant": None if r is None else int(round(r)), "restant_texte": duree(r),
            "phase": str(p.get("phase") or ""), "genre": str(res.get("kind") or job.get("out") or ""),
            "url": f"{base}/out/{quote(str(fichier))}" if fichier else "",
            "vignette": f"{base}/thumb/{quote(str(vignette))}" if vignette else "",
            "erreur": str(job.get("error") or "") if e == "erreur" else ""}


def detail(l: dict) -> str:
    """La partie droite d'une ligne, en clair : « en cours · 42 % · reste 1 min 20 »."""
    if l["etat"] == "cours":
        return f"en cours · {l['pct']} %" + (f" · reste {l['restant_texte']}" if l["restant_texte"] else "")
    if l["etat"] == "file":
        return "en file" + (f" · ≈ {l['restant_texte']}" if l["restant_texte"] else "")
    if l["etat"] == "fini":
        return "fini · clic pour ouvrir"
    if l["etat"] == "erreur":
        return "erreur" + (f" · {l['erreur']}" if l["erreur"] else "")
    return l["libelle"]


class Suivi:
    """Lit le Studio en fond. `lignes()` rend ce qu'il faut montrer, `on_fini` est appelé pour chaque création
    qu'on a vue se terminer (fini ou erreur)."""

    def __init__(self, config: dict | None = None, lire=None):
        self.cfg = reglages(config)
        self.base = self.cfg["adresse"]
        self._lire = lire or self._http
        self.lock = threading.Lock()
        self.actives: list[dict] = []
        self.recentes: list[dict] = []
        self.vues: dict[str, str] = {}          # id → dernier état connu
        self.finies: dict[str, float] = {}      # id → heure de fin retenue (pour l'effacement)
        self.cachees: set[str] = set()          # lignes finies fermées d'un clic
        self.on_fini: list = []
        self.joignable = False
        self.premiere = True                    # première lecture : ce qui est déjà fini ne prévient pas
        self._stop = threading.Event()
        self._fil: threading.Thread | None = None

    # --- lecture -----------------------------------------------------------
    def _http(self) -> dict:
        ouvreur = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # local : jamais de proxy
        with ouvreur.open(self.base + "/studio-api/jobs", timeout=3) as r:
            return json.loads(r.read().decode("utf-8", "replace"))

    def lire(self) -> bool:
        """Une lecture du Studio. Rend True s'il a répondu."""
        try:
            data = self._lire() or {}
        except Exception:
            with self.lock:
                self.joignable, self.actives = False, []
            return False
        now = time.time()
        actives = [j for j in (data.get("active") or []) if isinstance(j, dict)]
        recentes = [j for j in (data.get("recent") or []) if isinstance(j, dict)]
        annonces = []
        with self.lock:
            for j in actives + recentes:
                ident, e = str(j.get("id", "")), etat(j)
                avant = self.vues.get(ident)
                if e in ("fini", "erreur"):
                    if ident not in self.finies:
                        vu_finir = avant in ACTIFS or (avant is None and not self.premiere)
                        self.finies[ident] = now if vu_finir else (instant(j.get("finished")) or now)
                        if vu_finir:
                            annonces.append(ligne(j, self.base, now))
                self.vues[ident] = e
            self.actives = [j for j in actives if etat(j) in ACTIFS]
            self.recentes = [j for j in actives + recentes if etat(j) in ("fini", "erreur")]
            self.joignable, self.premiere = True, False
            if len(self.vues) > 2000:                                   # mémoire bornée
                presents = {str(j.get("id", "")) for j in actives + recentes}
                self.vues = {k: v for k, v in self.vues.items() if k in presents}
                self.finies = {k: v for k, v in self.finies.items() if k in presents}
                self.cachees &= presents
        for l in annonces:
            for f in list(self.on_fini):
                try:
                    f(l)
                except Exception as e:
                    print(f"[générations] {type(e).__name__}: {e}")
        return True

    # --- ce qu'on montre ---------------------------------------------------
    def lignes(self, now: float | None = None) -> list[dict]:
        """En cours d'abord, puis en file dans l'ordre du Studio, puis les finies récentes (la dernière en tête)."""
        now = time.time() if now is None else now
        garde = float(self.cfg["garde_min"]) * 60.0
        with self.lock:
            actives = sorted(self.actives, key=lambda j: 0 if etat(j) == "cours" else 1)
            finies = [j for j in self.recentes
                      if str(j.get("id", "")) not in self.cachees
                      and now - self.finies.get(str(j.get("id", "")), now) <= garde]
            finies.sort(key=lambda j: -self.finies.get(str(j.get("id", "")), 0))
            return [ligne(j, self.base, now) for j in actives + finies]

    def actif(self) -> bool:
        with self.lock:
            return bool(self.actives)

    def cacher(self, ident: str) -> None:
        with self.lock:
            self.cachees.add(str(ident))

    def ouvrir(self, ident: str = "") -> str:
        """Ouvre le résultat d'une création finie (image ou vidéo), sinon la page du Studio. Rend l'adresse."""
        cible = self.base + "/"
        for l in self.lignes():
            if l["id"] == str(ident) and l["url"]:
                cible = l["url"]
        try:
            webbrowser.open(cible)
        except Exception as e:
            print(f"[générations] ouverture impossible ({type(e).__name__}: {e}).")
        return cible

    # --- fil ---------------------------------------------------------------
    def attente(self, repondu: bool) -> float:
        if not repondu:
            return max(float(self.cfg["repos"]), 30.0)      # Studio fermé : on repasse de loin en loin
        if self.actif():
            return max(1.0, float(self.cfg["rythme"]))
        return max(2.0, float(self.cfg["repos"]))

    def _boucle(self) -> None:
        while not self._stop.is_set():
            self._stop.wait(self.attente(self.lire()))

    def start(self) -> "Suivi":
        if self._fil is None:
            self._fil = threading.Thread(target=self._boucle, daemon=True, name="generations")
            self._fil.start()
        return self

    def stop(self) -> None:
        self._stop.set()


SUIVI: Suivi | None = None


def courant() -> Suivi | None:
    return SUIVI


def annonce(l: dict) -> str:
    if l["etat"] == "erreur":
        return f"Création en erreur : {l['nom']}." + (f" {l['erreur']}" if l["erreur"] else "")
    quoi = {"video": "Vidéo prête", "image": "Image prête"}.get(l["genre"], "Création finie")
    return f"{quoi} : {l['nom']}. Clic sur la barre pour l'ouvrir."


def start(core) -> Suivi | None:
    """Lance le suivi (une fois). La fin d'une création donne une petite notification : bulle et fenêtre,
    sans la voix sauf si `generations.voix` est mis à true."""
    global SUIVI
    cfg = reglages(getattr(core, "config", None))
    if not cfg["actif"] or SUIVI is not None:
        return SUIVI
    SUIVI = Suivi(core.config)

    def fini(l: dict) -> None:
        if not cfg["notification"]:
            return
        if cfg["voix"]:
            core.notify(annonce(l))
        else:
            core.emit("notification", annonce(l))

    SUIVI.on_fini.append(fini)
    return SUIVI.start()


# --- panneau Tk -----------------------------------------------------------------------------------------
COULEURS = {"cours": "#5b5fe0", "file": "#b9b5ab", "fini": "#2fae82", "erreur": "#d9534f", "annule": "#b9b5ab"}


class Barre:
    """« Générations du Studio » : petit panneau au-dessus de la forme, une ligne par création. Clic sur une
    ligne finie = ouvrir le résultat ; sur une autre = la page du Studio ; ✕ = retirer une ligne finie."""

    def __init__(self, tk, root, suivi: Suivi, scale: float = 1.0):
        import tkinter.font as tkfont
        self.tk, self.root, self.suivi, self.s = tk, root, suivi, scale
        famille = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
        self.f_nom = tkfont.Font(root=root, family=famille, size=-max(12, int(round(13 * scale))))
        self.f_petit = tkfont.Font(root=root, family=famille, size=-max(10, int(round(11 * scale))))
        self.f_titre = tkfont.Font(root=root, family=famille, size=-max(10, int(round(10 * scale))), weight="bold")
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#c9c5bc")
        self.can = tk.Canvas(self.win, bg="#fffdf9", bd=0, highlightthickness=0, cursor="hand2")
        self.can.pack(fill="both", expand=True, padx=1, pady=1)
        self.can.bind("<Button-1>", self._clic)
        self.zones: list[tuple[int, int, dict]] = []    # (haut, bas, ligne)
        self.largeur = int(360 * scale)
        self.shown, self.image, self.place = False, None, None
        self.win.withdraw()

    def _court(self, texte: str, police, largeur: int) -> str:
        if police.measure(texte) <= largeur:
            return texte
        while len(texte) > 1 and police.measure(texte + "…") > largeur:
            texte = texte[:-1]
        return texte.rstrip() + "…"

    def show(self, lignes: list[dict], right: int, top_of_shape: int, bottom_of_shape: int) -> None:
        """right : bord droit ; le panneau se pose au-dessus de la forme, ou dessous s'il n'y a pas la place."""
        if not lignes:
            return self.hide()
        s, c, w = self.s, self.can, self.largeur
        maxi = int(self.suivi.cfg.get("lignes_max", 10) or 10)
        vues, reste = lignes[:maxi], len(lignes) - maxi
        image = ([(l["id"], l["etat"], l["pct"], l["restant_texte"], l["nom"]) for l in vues], reste)
        m, h_titre, h_ligne = int(12 * s), int(24 * s), int(42 * s)
        hauteur = h_titre + h_ligne * len(vues) + (int(20 * s) if reste > 0 else 0) + int(6 * s)
        if image != self.image:
            self.image = image
            c.delete("all")
            self.zones = []
            actives = sum(1 for l in lignes if l["etat"] in ACTIFS)
            c.create_text(m, int(13 * s), anchor="w", text="GÉNÉRATIONS DU STUDIO", font=self.f_titre, fill="#80808c")
            c.create_text(w - m, int(13 * s), anchor="e", font=self.f_petit, fill="#a0a0aa",
                          text=f"{actives} en cours ou en file" if actives else "terminé")
            y = h_titre
            for l in vues:
                couleur = COULEURS.get(l["etat"], "#b9b5ab")
                finie = l["etat"] in ("fini", "erreur")
                droite = detail(l) if l["etat"] != "erreur" else "erreur"
                place_droite = self.f_petit.measure(droite) + (int(22 * s) if finie else 0)
                c.create_text(w - m - (int(18 * s) if finie else 0), y + int(11 * s), anchor="e", text=droite,
                              font=self.f_petit, fill=couleur if l["etat"] != "file" else "#80808c")
                if finie:
                    c.create_text(w - m, y + int(11 * s), anchor="e", text="×", font=self.f_nom, fill="#a0a0aa")
                c.create_text(m, y + int(11 * s), anchor="w", font=self.f_nom, fill="#26262e",
                              text=self._court(l["nom"], self.f_nom, w - 2 * m - place_droite - int(10 * s)))
                y0, y1 = y + int(25 * s), y + int(25 * s) + max(4, int(6 * s))
                c.create_rectangle(m, y0, w - m, y1, fill="#e9e5dc", outline="")
                plein = 100 if finie else l["pct"]
                if plein > 0:
                    c.create_rectangle(m, y0, m + int((w - 2 * m) * plein / 100), y1, fill=couleur, outline="")
                self.zones.append((y, y + h_ligne, l))
                y += h_ligne
            if reste > 0:
                c.create_text(m, y + int(8 * s), anchor="w", font=self.f_petit, fill="#80808c",
                              text=f"+ {reste} autre{'s' if reste > 1 else ''} — clic pour voir le Studio")
        sh = self.root.winfo_screenheight()
        y = top_of_shape - hauteur - int(6 * s)
        if y < 8:
            y = min(sh - hauteur - 8, bottom_of_shape + int(6 * s))
        place = (w + 2, hauteur + 2, max(8, right - w - 2), max(8, y))
        if place != self.place:
            self.place = place
            self.win.geometry("%dx%d+%d+%d" % place)
        if not self.shown:
            self.shown = True
            self.win.deiconify()
            self.win.lift()

    def hide(self) -> None:
        if self.shown:
            self.shown = False
            self.win.withdraw()

    def _clic(self, e) -> None:
        for haut, bas, l in self.zones:
            if haut <= e.y < bas:
                if l["etat"] in ("fini", "erreur") and e.x >= self.largeur - int(34 * self.s) and e.y < haut + int(22 * self.s):
                    self.suivi.cacher(l["id"])
                    self.image = None
                    return
                threading.Thread(target=self.suivi.ouvrir, args=(l["id"],), daemon=True).start()
                return
        threading.Thread(target=self.suivi.ouvrir, daemon=True).start()
