"""Le calque des numéros (0.45) : une fenêtre transparente, toujours devant, que les clics traversent.

Tkinter dans un seul fil, gardé toute la vie du programme (Tk ne supporte pas d'être détruit depuis un autre fil).
Coordonnées en pixels réels de l'écran, écrans à gauche ou au-dessus du principal compris.
"""
from __future__ import annotations

import queue
import sys
import threading
import time

CLE = "#010203"                     # couleur rendue transparente
FOND, ENCRE, BORD = "#ffd60a", "#111111", "#111111"


def disposer(items: list, largeur: int, hauteur: int, corps: int) -> list[tuple]:
    """Place des pastilles : [(numéro, x, y, l, h)] en coordonnées du calque, sans qu'elles se recouvrent."""
    poses: list[tuple] = []
    h = corps + 6
    for n, (g, t, d, b) in items:
        l = int(len(str(n)) * corps * 0.62) + 8
        x, y = g, t
        if b - t > h * 2 and d - g > l * 2:                     # grand élément : dans son coin
            x, y = g + 2, t + 2
        elif d - g > l * 2.2:                                   # bouton large : au début, à mi-hauteur
            y = (t + b - h) // 2
        else:                                                   # petite icône : juste au-dessus à gauche
            x, y = g - l // 3, t - h // 3
        for _ in range(60):
            x, y = max(0, min(x, largeur - l)), max(0, min(y, hauteur - h))
            gene = next((p for p in poses if x < p[1] + p[3] and p[1] < x + l and y < p[2] + p[4] and p[2] < y + h), None)
            if gene is None:
                break
            x = gene[1] + gene[3] + 1                           # à droite de celle qui gêne, puis dessous
            if x + l > largeur:
                x, y = g, gene[2] + gene[4] + 1
        poses.append((n, x, y, l, h))
    return poses


class Calque:
    def __init__(self) -> None:
        self.q: queue.Queue = queue.Queue()
        self.fil: threading.Thread | None = None
        self.visible = False

    def montrer(self, cadre: tuple, items: list, duree: float, echelle: float = 1.0, grille: bool = False) -> str:
        """Affiche. cadre = (gauche, haut, droite, bas) à l'écran ; items = [(numéro, rectangle à l'écran)].
        '' si c'est à l'écran, sinon la raison."""
        if self.fil is None or not self.fil.is_alive():
            self.q = queue.Queue()
            self.fil = threading.Thread(target=self._vivre, args=(self.q,), daemon=True, name="pastilles")
            self.fil.start()
        rep: queue.Queue = queue.Queue()
        self.q.put(("montrer", cadre, items, duree, echelle, grille, rep))
        try:
            return rep.get(timeout=4.0)
        except queue.Empty:
            return "l'affichage ne répond pas"

    def cacher(self) -> None:
        if self.fil is None or not self.fil.is_alive():
            return
        fait = threading.Event()
        self.q.put(("cacher", fait))
        fait.wait(1.0)                                          # le clic doit partir une fois le calque retiré

    # --- dans le fil de Tk
    def _vivre(self, q: queue.Queue) -> None:
        try:
            if sys.platform == "win32":
                import ctypes
                f = ctypes.WinDLL("user32").SetThreadDpiAwarenessContext
                f.restype, f.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
                f(ctypes.c_void_p(-4))
        except Exception:
            pass
        root = win = toile = None                               # une seule fenêtre, réutilisée : la détruire peut bloquer
        fin = 0.0
        while True:
            try:
                cmd = q.get(timeout=0.03 if self.visible else 0.1) if root is not None else q.get()
            except queue.Empty:
                cmd = None
            try:
                if cmd is None:
                    root.update()                               # toujours : une fenêtre qui ne répond plus bloque les autres
                    if not self.visible or time.monotonic() < fin:
                        continue
                    cmd = ("cacher", threading.Event())
                if cmd[0] == "cacher":
                    if self.visible:
                        self.visible = False
                        toile.delete("all")                     # vidée et rangée hors de l'écran plutôt que masquée :
                        win.geometry("1x1+-32000+-32000")       # Windows ne change alors jamais de fenêtre active
                        root.update()
                    cmd[1].set()
                    continue
                _, cadre, items, duree, echelle, grille, rep = cmd
                if root is None:
                    import tkinter
                    root = tkinter.Tk()
                    if getattr(tkinter, "_default_root", None) is root:
                        tkinter._default_root = None            # jamais la racine par défaut des autres fenêtres
                    root.withdraw()
                    win = tkinter.Toplevel(root, bg=CLE)
                    win.withdraw()
                    win.overrideredirect(True)
                    toile = tkinter.Canvas(win, bg=CLE, highlightthickness=0, bd=0)
                    toile.pack(fill="both", expand=True)
                    win.attributes("-topmost", True)
                    if sys.platform == "win32":
                        win.attributes("-transparentcolor", CLE)
                self._dessiner(toile, cadre, items, echelle, grille)
                g, t, d, b = (int(v) for v in cadre)
                win.geometry(f"{max(1, d - g)}x{max(1, b - t)}+{g}+{t}")
                win.update_idletasks()
                _traversable(win)
                if win.state() == "withdrawn":
                    win.deiconify()
                win.lift()
                root.update()
                _traversable(win)                               # Tk peut remettre ses styles en affichant
                fin = time.monotonic() + duree
                self.visible = True
                rep.put("")
            except Exception as e:
                print(f"[pastilles] {type(e).__name__}: {e}")
                self.visible = False
                if cmd and cmd[0] == "montrer":
                    cmd[-1].put(f"{type(e).__name__}: {e}")
                elif cmd:
                    cmd[1].set()

    @staticmethod
    def _dessiner(c, cadre, items, echelle, grille) -> None:
        g, t, d, b = (int(v) for v in cadre)
        corps = max(12, round((13 if not grille else 30) * echelle))
        c.delete("all")
        locaux = [(n, (r[0] - g, r[1] - t, r[2] - g, r[3] - t)) for n, r in items]
        if grille:
            for n, (x1, y1, x2, y2) in locaux:
                c.create_rectangle(x1, y1, x2 - 1, y2 - 1, outline=BORD, width=3)
                c.create_rectangle(x1, y1, x2 - 1, y2 - 1, outline=FOND, width=1)
                cote = min(corps, max(10, (y2 - y1) // 2), max(10, (x2 - x1) // 2))
                mx, my, r = (x1 + x2) // 2, (y1 + y2) // 2, max(7, int(cote * 0.7))
                c.create_oval(mx - r, my - r, mx + r, my + r, fill=FOND, outline=BORD)
                c.create_text(mx, my, text=str(n), fill=ENCRE, font=("Segoe UI", -cote, "bold"))
            return
        police = ("Segoe UI", -corps, "bold")                   # taille négative : en pixels
        for n, x, y, l, h in disposer(locaux, max(1, d - g), max(1, b - t), corps):
            c.create_rectangle(x, y, x + l, y + h, fill=FOND, outline=BORD)
            c.create_text(x + l // 2, y + h // 2, text=str(n), fill=ENCRE, font=police)


def _traversable(win) -> None:
    """Les clics passent à travers, la fenêtre ne prend jamais la main et n'apparaît pas dans la barre des tâches."""
    if sys.platform != "win32":
        return
    import ctypes
    u = ctypes.WinDLL("user32")
    u.GetAncestor.restype, u.GetAncestor.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_uint]
    u.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    u.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
    h = u.GetAncestor(win.winfo_id(), 2) or win.winfo_id()
    # LAYERED | TRANSPARENT | NOACTIVATE | TOOLWINDOW
    u.SetWindowLongW(h, -20, u.GetWindowLongW(h, -20) | 0x80000 | 0x20 | 0x08000000 | 0x80)
