"""L'encadré d'aperçu (artefacts) : une fenêtre SANS BORD ni barre de titre, toujours devant, qui ne prend pas
le clavier, posée juste au-dessus de la bulle de Jarvis et à la hauteur de ce qu'elle montre.

Processus à part (pywebview a besoin de son propre fil principal) :
    python -m jarvis.apercu <adresse de la page> [fenêtre qui avait la main] [cachee=<instant du lancement, en ms>]
La page (artefacts.html) dit sa hauteur à chaque résultat ; on demande alors au serveur de Jarvis où se poser
(/place : au-dessus de la bulle, là où elle est), puis on se redimensionne. La croix cache l'encadré ; il revient
tout seul au résultat suivant.

0.45 : JB la déplace par l'en-tête et la redimensionne par ses bords. WebView2 recouvre toute la fenêtre et garde la
souris pour lui : Windows ne voit jamais les bords (WM_NCHITTEST n'arrive pas). La voie sûre est donc celle-ci : la
page dit « il vient d'attraper tel bord », et ici on suit la souris (GetCursorPos) jusqu'à ce que le bouton soit
relâché, en posant la fenêtre avec SetWindowPos. Tout est en pixels de l'écran : mise à l'échelle et plusieurs écrans
compris. Près d'un bord de l'écran, elle s'aimante comme une fenêtre de Windows (moitié, quart, plein écran)."""
from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

MINI = (320, 180)               # taille minimale, pixels logiques
Rect = tuple                    # (gauche, haut, droite, bas), pixels de l'écran


# --------------------------------------------------------------------------- géométrie (sans Windows : essayée à part)
def tirer(prise: str, r: Rect, dx: int, dy: int, mini: tuple) -> Rect:
    """Le rectangle après un déplacement de souris (dx, dy) sur cette prise : n s e o, no ne so se, ou « deplacer ».
    Le bord opposé ne bouge jamais, même à la taille minimale."""
    g, h, d, b = r
    if prise == "deplacer":
        return g + dx, h + dy, d + dx, b + dy
    if "o" in prise:
        g = min(g + dx, d - mini[0])
    if "e" in prise:
        d = max(d + dx, g + mini[0])
    if prise.startswith("n"):
        h = min(h + dy, b - mini[1])
    if prise.startswith("s"):
        b = max(b + dy, h + mini[1])
    return g, h, d, b


def ecran_de(x: int, y: int, ecrans: list) -> dict:
    """L'écran qui contient ce point, sinon le plus proche. ecrans : [{"tout": Rect, "utile": Rect, "dpi": 96}]"""
    def loin(e):
        g, h, d, b = e["tout"]
        return max(g - x, 0, x - d + 1) ** 2 + max(h - y, 0, y - b + 1) ** 2
    return min(ecrans, key=loin)


def remettre(r: Rect, ecrans: list) -> Rect:
    """Le même rectangle, ramené en entier dans l'écran où il se trouve (ou le plus proche si cet écran n'est plus là)."""
    e = ecran_de((r[0] + r[2]) // 2, (r[1] + r[3]) // 2, ecrans)["utile"]
    l, h = min(r[2] - r[0], e[2] - e[0]), min(r[3] - r[1], e[3] - e[1])
    x, y = max(e[0], min(r[0], e[2] - l)), max(e[1], min(r[1], e[3] - h))
    return x, y, x + l, y + h


def aimant(x: int, y: int, ecrans: list, bord: int = 6) -> tuple[str, Rect] | None:
    """Souris lâchée contre un bord de l'écran : où la fenêtre s'aimante, comme sous Windows. Un bord qui touche un
    autre écran n'aimante pas (la souris y passe)."""
    e = ecran_de(x, y, ecrans)
    g, h, d, b = e["tout"]
    ug, uh, ud, ub = e["utile"]
    mx, my = (ug + ud) // 2, (uh + ub) // 2
    if not (g <= x < d and h <= y < b):
        return None

    def libre(px, py):
        return not any(o is not e and o["tout"][0] <= px < o["tout"][2] and o["tout"][1] <= py < o["tout"][3] for o in ecrans)
    coin = (b - h) // 8
    if x <= g + bord and libre(g - 2, y):
        return ("quart", (ug, uh, mx, my)) if y < h + coin else ("quart", (ug, my, mx, ub)) if y >= b - coin else ("gauche", (ug, uh, mx, ub))
    if x >= d - 1 - bord and libre(d + 1, y):
        return ("quart", (mx, uh, ud, my)) if y < h + coin else ("quart", (mx, my, ud, ub)) if y >= b - coin else ("droite", (mx, uh, ud, ub))
    if y <= h + 1 and libre(x, h - 2):
        return "agrandi", (ug, uh, ud, ub)
    return None


def sous_la_souris(taille: tuple, x: int, y: int, avant: Rect, haut: int) -> Rect:
    """Une fenêtre agrandie qu'on tire reprend sa taille en gardant l'en-tête sous la souris."""
    part = (x - avant[0]) / max(1, avant[2] - avant[0])
    g = int(x - taille[0] * part)
    return g, y - haut, g + taille[0], y - haut + taille[1]


# --------------------------------------------------------------------------- la fenêtre Windows
class Cadre:
    """Déplace, redimensionne, agrandit et montre la fenêtre `hwnd` par l'API Windows, sans jamais prendre le clavier.
    `noter(dict)` reçoit la place et la taille choisies par JB, quand il relâche la souris."""

    def __init__(self, hwnd: int, noter=None):
        import ctypes
        from ctypes import wintypes
        self.c, self.w = ctypes, wintypes
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.hwnd = hwnd
        self.noter = noter or (lambda d: None)
        u, H = self.u, ctypes.c_void_p
        u.SetWindowPos.argtypes = [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        u.GetWindowRect.argtypes = [H, ctypes.POINTER(wintypes.RECT)]
        u.ShowWindow.argtypes = [H, ctypes.c_int]
        u.IsWindowVisible.argtypes = [H]
        u.SetForegroundWindow.argtypes = [H]
        self._long = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW), getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
        self._long[0].argtypes, self._long[0].restype = [H, ctypes.c_int], ctypes.c_ssize_t
        self._long[1].argtypes, self._long[1].restype = [H, ctypes.c_int, ctypes.c_ssize_t], ctypes.c_ssize_t
        self.etat = "normal"                # normal | agrandi | plein | gauche | droite | quart
        self.avant: Rect | None = None      # sa place d'avant l'agrandissement
        self.profil, self.cle, self.tenu = "petit", "", False
        self._prise, self._lachee = threading.Lock(), 0     # numéro de la dernière prise que la page a vue relâchée

    # --- lire
    def rect(self) -> Rect:
        r = self.w.RECT()
        self.u.GetWindowRect(self.hwnd, self.c.byref(r))
        return r.left, r.top, r.right, r.bottom

    def souris(self) -> tuple[int, int]:
        p = self.w.POINT()
        self.u.GetCursorPos(self.c.byref(p))
        return p.x, p.y

    def appuyee(self) -> bool:
        bouton = 0x02 if self.u.GetSystemMetrics(23) else 0x01      # boutons inversés : celui de JB
        return bool(self.u.GetAsyncKeyState(bouton) & 0x8000)

    def ecrans(self) -> list:
        c, w, out = self.c, self.w, []

        class INFO(c.Structure):
            _fields_ = [("taille", w.DWORD), ("tout", w.RECT), ("utile", w.RECT), ("drapeaux", w.DWORD)]
        proto = c.WINFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p, c.POINTER(w.RECT), c.c_ssize_t)

        def un(moniteur, dc, r, x):
            i = INFO()
            i.taille = c.sizeof(INFO)
            if self.u.GetMonitorInfoW(c.c_void_p(moniteur), c.byref(i)):
                dpi = c.c_uint(96)
                try:
                    c.windll.shcore.GetDpiForMonitor(c.c_void_p(moniteur), 0, c.byref(dpi), c.byref(c.c_uint(96)))
                except (AttributeError, OSError):
                    pass
                q = lambda t: (t.left, t.top, t.right, t.bottom)
                e = {"tout": q(i.tout), "utile": q(i.utile), "dpi": dpi.value or 96}
                out.insert(0, e) if i.drapeaux & 1 else out.append(e)      # l'écran principal d'abord
            return 1
        self._cb = proto(un)                                               # gardé en vie pendant l'appel
        self.u.EnumDisplayMonitors(None, None, self._cb, 0)
        return out or [{"tout": (0, 0, 1920, 1080), "utile": (0, 0, 1920, 1040), "dpi": 96}]

    def echelle(self) -> float:
        try:
            d = self.u.GetDpiForWindow(self.c.c_void_p(self.hwnd))
            if d:
                return d / 96
        except (AttributeError, OSError):
            pass
        r = self.rect()
        return ecran_de((r[0] + r[2]) // 2, (r[1] + r[3]) // 2, self.ecrans())["dpi"] / 96

    # --- agir
    def poser(self, r: Rect) -> None:
        self.u.SetWindowPos(self.hwnd, None, int(r[0]), int(r[1]), int(r[2] - r[0]), int(r[3] - r[1]), 0x0010 | 0x0004)     # sans activer, sans changer l'ordre

    def visible(self) -> bool:
        return bool(self.u.IsWindowVisible(self.hwnd))

    def montrer(self) -> None:
        self._sans_clavier(True)
        self.u.ShowWindow(self.hwnd, 4)                                     # SW_SHOWNOACTIVATE
        self.u.SetWindowPos(self.hwnd, self.c.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)     # toujours devant

    def cacher(self) -> str:
        self.u.ShowWindow(self.hwnd, 0)
        self._sans_clavier(True)
        if self.etat in ("agrandi", "plein"):       # la prochaine petite réponse ne s'ouvrira pas en plein écran
            return self.agrandir("retablir")
        return self._etat(self.etat)

    def _sans_clavier(self, oui: bool) -> None:
        ex = self._long[0](self.hwnd, -20)
        voulu = (ex | 0x80 | 0x08000000) & ~0x40000 if oui else ex & ~0x08000000    # ni barre des tâches, ni clavier
        if voulu != ex:
            self._long[1](self.hwnd, -20, voulu)

    def clavier(self) -> None:
        """JB remplit un champ ou a sélectionné un texte à copier : là, et là seulement, la fenêtre prend le clavier."""
        self._sans_clavier(False)
        self.u.SetForegroundWindow(self.hwnd)

    def arrondir(self) -> None:
        try:
            pref = self.c.c_int(1 if self.etat in ("agrandi", "plein") else 2)       # coins arrondis de Windows 11
            self.c.windll.dwmapi.DwmSetWindowAttribute(self.c.c_void_p(self.hwnd), 33, self.c.byref(pref), 4)
        except (AttributeError, OSError):
            pass

    def _etat(self, e: str) -> str:
        self.etat = e
        self.arrondir()
        return e if e in ("agrandi", "plein") else "normal"

    def placer(self, p: dict, sc: float | None = None) -> None:
        """La place calculée par le serveur (/place) : logique, sauf « pos » (là où JB l'a mise, en pixels de l'écran)."""
        ecrans = self.ecrans()
        if p.get("pos"):
            x, y = p["pos"]
            k = ecran_de(x, y, ecrans)["dpi"] / 96
        else:
            k = sc or ecrans[0]["dpi"] / 96
            x, y = p["x"] * k, p["y"] * k
        r = (int(x), int(y), int(x + p["w"] * k), int(y + p["h"] * k))
        self.poser(r if p["x"] < -2000 else remettre(r, ecrans))            # essais : hors de l'écran exprès

    # --- la souris
    def lacher(self, numero: int) -> None:
        """La page a vu le bouton relâché (utile si Windows cache l'état de la souris : programme administrateur devant)."""
        self._lachee = max(self._lachee, int(numero or 0))

    def saisir(self, prise: str, numero: int = 0, attente: float = 0.006) -> str:
        """Suit la souris jusqu'à ce que le bouton soit relâché. Rend l'état de la fenêtre."""
        if not self._prise.acquire(blocking=False):
            return self._etat(self.etat)
        try:
            vu, bouge, lieu = False, time.monotonic(), None

            def tenue() -> bool:
                nonlocal vu, bouge, lieu
                if numero and self._lachee >= numero:
                    return False
                if self.appuyee():
                    vu = True
                    return True
                if vu or not numero:                        # vue enfoncée, puis plus : relâchée
                    return False
                p = self.souris()                           # jamais vue enfoncée : clic déjà fini, ou état caché par Windows
                if p != lieu:
                    lieu, bouge = p, time.monotonic()
                return time.monotonic() - bouge < 0.8
            return self._suivre(prise, attente, tenue)
        finally:
            self._prise.release()

    def _suivre(self, prise: str, attente: float, tenue) -> str:
        x0, y0 = self.souris()
        r0, k = self.rect(), self.echelle()
        mini = (int(MINI[0] * k), int(MINI[1] * k))
        parti, dernier, limite = False, None, time.monotonic() + 120
        if prise != "deplacer" and self.etat in ("agrandi", "plein"):
            return self._etat(self.etat)
        while tenue() and time.monotonic() < limite:
            x, y = self.souris()
            if not parti and abs(x - x0) < 4 and abs(y - y0) < 4:           # un clic n'est pas un déplacement
                time.sleep(attente)
                continue
            if not parti:
                parti = True
                if prise == "deplacer" and self.etat != "normal" and self.avant:
                    l, h = self.avant[2] - self.avant[0], self.avant[3] - self.avant[1]
                    r0 = sous_la_souris((l, h), x, y, r0, int(20 * k))      # agrandie : elle reprend sa taille
                    x0, y0 = x, y
                    self._etat("normal")
            if (x, y) != dernier:
                dernier = (x, y)
                self.poser(tirer(prise, r0, x - x0, y - y0, mini))
            time.sleep(attente)
        if not parti:
            return self._etat(self.etat)
        ecrans, r = self.ecrans(), self.rect()
        if prise == "deplacer":
            a = aimant(*self.souris(), ecrans)
            if a:
                self.avant = remettre(r, ecrans)
                self.poser(a[1])
                return self._etat(a[0])
            if r[1] < ecran_de(*self.souris(), ecrans)["utile"][1]:         # l'en-tête reste attrapable
                r = remettre(r, ecrans)
                self.poser(r)
        else:
            self.tenu = True
        self._etat("normal")
        self._retenir(r, prise != "deplacer")
        return "normal"

    def _retenir(self, r: Rect, taille: bool) -> None:
        k = self.echelle()
        d = {"pos": [r[0], r[1]], "profil": self.profil}
        if taille:
            d.update(l=round((r[2] - r[0]) / k), h=round((r[3] - r[1]) / k))
        self.noter(d)

    # --- la barre et la voix
    def agrandir(self, comment: str = "bascule") -> str:
        """bascule | plein (tout l'écran) | retablir | plus | moins (d'un quart)"""
        ecrans, r = self.ecrans(), self.rect()
        e = ecran_de((r[0] + r[2]) // 2, (r[1] + r[3]) // 2, ecrans)
        if comment in ("plus", "moins"):
            if self.etat in ("agrandi", "plein"):
                return self.agrandir("retablir") if comment == "moins" else self._etat(self.etat)
            k, f = self.echelle(), 1.25 if comment == "plus" else 0.8
            l, h = max(int(MINI[0] * k), int((r[2] - r[0]) * f)), max(int(MINI[1] * k), int((r[3] - r[1]) * f))
            n = remettre((r[2] - l, r[3] - h, r[2], r[3]), ecrans)          # le coin près de Jarvis ne bouge pas
            self.poser(n)
            self.tenu = True
            self._retenir_taille(n)
            return self._etat("normal")
        if comment == "retablir" or (comment == "bascule" and self.etat in ("agrandi", "plein")):
            if self.etat != "normal" and self.avant:
                self.poser(remettre(self.avant, ecrans))
            return self._etat("normal")
        if self.etat not in ("agrandi", "plein"):
            self.avant = self.avant if self.etat != "normal" and self.avant else r
        self.poser(e["tout"] if comment == "plein" else e["utile"])
        return self._etat("plein" if comment == "plein" else "agrandi")

    def _retenir_taille(self, r: Rect) -> None:
        k = self.echelle()
        self.noter({"profil": self.profil, "l": round((r[2] - r[0]) / k), "h": round((r[3] - r[1]) / k)})

    def caler(self, cote: str) -> str:
        """« mets-le à gauche / à droite / au milieu / en haut / en bas » : même taille, à 12 pixels du bord."""
        if self.etat != "normal":
            self.agrandir("retablir")
        r, ecrans, m = self.rect(), self.ecrans(), int(12 * self.echelle())
        g, h, d, b = ecran_de((r[0] + r[2]) // 2, (r[1] + r[3]) // 2, ecrans)["utile"]
        l, t = r[2] - r[0], r[3] - r[1]
        x = {"gauche": g + m, "droite": d - m - l, "milieu": (g + d - l) // 2}.get(cote, r[0])
        y = {"haut": h + m, "bas": b - m - t, "milieu": (h + b - t) // 2}.get(cote, r[1])
        n = remettre((x, y, x + l, y + t), ecrans)
        self.poser(n)
        self.noter({"pos": [n[0], n[1]], "profil": self.profil})
        return self._etat("normal")


# --------------------------------------------------------------------------- le processus
def main(url: str, avant: int = 0, cachee: str = "") -> None:
    if sys.platform == "win32":                 # chaque écran à son échelle : les pixels lus et posés sont les vrais
        try:
            import ctypes
            if not ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass
    import webview

    q = urlparse(url)
    base, token = f"{q.scheme}://{q.netloc}", parse_qs(q.query).get("t", [""])[0]

    def place(h: float, profil: str = "petit") -> dict:
        with urllib.request.urlopen(f"{base}/place?t={token}&h={int(h)}&profil={profil}", timeout=3) as r:
            return json.loads(r.read().decode("utf-8"))

    def noter(d: dict) -> None:
        try:
            corps = json.dumps({"nom": "fenetre", "donnees": d}).encode("utf-8")
            urllib.request.urlopen(urllib.request.Request(f"{base}/action?t={token}", data=corps), timeout=3).close()
        except OSError as e:
            print(f"[apercu] place non retenue : {e}")

    boite: dict = {"cadre": None}

    def cadre() -> Cadre | None:
        """La fenêtre Windows, dès qu'elle existe ; None ailleurs (macOS, Linux : pywebview fait ce qu'il peut)."""
        if boite["cadre"] is None and sys.platform == "win32":
            try:
                boite["cadre"] = Cadre(int(str(win.native.Handle.ToInt64())), noter)
            except Exception as e:
                print(f"[apercu] fenêtre : {type(e).__name__}: {e}")
        return boite["cadre"]

    class Api:
        def taille(self, h, profil="petit", cle=""):    # h : hauteur du contenu, en pixels CSS (0 pour une page)
            try:
                c = cadre()
                if c is not None:
                    neuf = cle != c.cle or profil != c.profil
                    c.cle, c.profil = cle, profil
                    if neuf and c.etat in ("normal",):
                        c.tenu = False
                    if c.etat != "normal" or c.tenu or c._prise.locked():      # agrandie, ou à la taille qu'il vient de lui donner
                        return
                    c.placer(place(float(h), profil))
                    return
                p = place(float(h), profil)
                win.resize(int(p["w"]), int(p["h"]))
                win.move(int(p["x"]), int(p["y"]))
            except Exception as e:
                print(f"[apercu] {type(e).__name__}: {e}")

        def montrer(self):
            c = cadre()
            c.montrer() if c is not None else win.show()

        def fermer(self):
            c = cadre()
            if c is not None:
                return c.cacher()
            win.hide()
            return "normal"

        def saisir(self, prise, numero=0):
            c = cadre()
            return c.saisir(str(prise), int(numero or 0)) if c is not None else "normal"

        def lacher(self, numero=0):
            c = cadre()
            if c is not None:
                c.lacher(numero)

        def agrandir(self, comment="bascule"):
            c = cadre()
            if c is not None:
                return c.agrandir(str(comment))
            win.toggle_fullscreen()
            return "normal"

        def caler(self, cote):
            c = cadre()
            if c is None:
                return "normal"
            if cote == "place":                             # « remets-le à sa place » : de nouveau près de la forme
                noter({"libre": True})
                if c.etat != "normal":
                    c.agrandir("retablir")
                r, k = c.rect(), c.echelle()
                c.tenu = False
                c.placer(place((r[3] - r[1]) / k, c.profil))
                return "normal"
            return c.caler(str(cote))

        def clavier(self, oui=True):            # panneau du Studio : rendu dès qu'il a fini d'écrire
            c = cadre()
            if c is not None:
                c.clavier() if oui else c._sans_clavier(True)

    p = place(300)
    win = webview.create_window("Jarvis · Aperçu", url + (f"#{cachee}" if cachee else ""), js_api=Api(), width=int(p["w"]), height=int(p["h"]),
                                x=int(p["x"]), y=int(p["y"]), frameless=True, on_top=True, focus=False, hidden=bool(cachee),
                                resizable=True, min_size=(200, 120), easy_drag=False, shadow=True, background_color="#0c0c0e")

    def sans_la_main() -> None:
        """Juste avant que pywebview ne montre la fenêtre (Show, qui l'activerait : le clavier quitterait ce que JB fait, un jeu
        en plein écran se réduirait) : elle est montrée ici sans être activée, et il n'a alors plus rien à faire."""
        c = cadre()
        if c is None:
            return
        c._sans_clavier(True)
        if cachee:                                          # pywebview la montre un instant puis la cache : hors de l'écran
            c.u.SetWindowPos(c.hwnd, None, -32000, -32000, 0, 0, 0x0001 | 0x0004 | 0x0010)
        c.u.ShowWindow(c.hwnd, 4)                           # SW_SHOWNOACTIVATE

    def habiller() -> None:            # coins arrondis de Windows 11, ni clavier ni barre des tâches
        c = cadre()
        if c is None:
            return
        try:
            c.arrondir()
            c._sans_clavier(True)
            if avant and not boite.get("rendu"):    # la main revient tout de suite à ce que JB faisait (une fois)
                boite["rendu"] = True
                c.u.SetForegroundWindow(c.c.c_void_p(avant))
        except Exception as e:
            print(f"[apercu] habillage : {type(e).__name__}: {e}")

    if hasattr(win.events, "before_show"):
        win.events.before_show += sans_la_main
    win.events.shown += habiller
    win.events.loaded += habiller
    webview.start(private_mode=False)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 0,
         next((a for a in sys.argv[3:] if a.startswith("cachee")), ""))
