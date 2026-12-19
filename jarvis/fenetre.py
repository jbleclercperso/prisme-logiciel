"""La fenêtre de Jarvis sous Windows : la retrouver, la montrer, la cacher, la garder au premier plan, la
mettre à la taille d'un des trois niveaux ; l'icône de la zone de notification ; le raccourci clavier.

La fenêtre elle-même est une fenêtre d'application Edge ou Chrome (sans barres de navigateur) qui affiche la
page servie par hud.py. Hors de Windows, ces fonctions ne font rien et le disent (None ou False).
"""
from __future__ import annotations

import sys
import threading

WIN = sys.platform == "win32"
# largeur, hauteur (pixels à 100 %), et où la poser : coin bas droit ou centre
MODES = {"compact": (400, 580, "coin"), "conversation": (1000, 740, "centre"), "travail": (1440, 900, "centre")}
CLASSES = ("Chrome_WidgetWin_1", "Chrome_WidgetWin_0")


def scale() -> float:
    if not WIN:
        return 1.0
    try:
        import ctypes
        dc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(dc, 88)
        ctypes.windll.user32.ReleaseDC(0, dc)
        return max(1.0, dpi / 96.0)
    except Exception:
        return 1.0


def work_area() -> tuple[int, int, int, int]:
    """Zone utile de l'écran principal (sans la barre des tâches) : gauche, haut, droite, bas."""
    if WIN:
        try:
            import ctypes
            from ctypes import wintypes
            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):
                return rect.left, rect.top, rect.right, rect.bottom
        except Exception:
            pass
    return 0, 0, 1920, 1040


def geometry(mode: str) -> tuple[int, int, int, int]:
    """Position et taille d'un niveau d'affichage, bornées à l'écran : x, y, largeur, hauteur."""
    w, h, where = MODES.get(mode, MODES["conversation"])
    k = scale()
    left, top, right, bottom = work_area()
    w, h = min(int(w * k), right - left), min(int(h * k), bottom - top)
    if where == "coin":
        return right - w - int(16 * k), bottom - h - int(16 * k), w, h
    return left + (right - left - w) // 2, top + (bottom - top - h) // 2, w, h


def find(title: str) -> int | None:
    """La fenêtre d'application dont le titre est exactement celui-ci (ou commence par lui)."""
    if not WIN or not title:
        return None
    import ctypes
    from ctypes import wintypes
    user = ctypes.windll.user32
    exact, loose = [], []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        cls = ctypes.create_unicode_buffer(64)
        user.GetClassNameW(hwnd, cls, 64)
        if cls.value not in CLASSES:
            return True
        n = user.GetWindowTextLengthW(hwnd)
        if not n:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user.GetWindowTextW(hwnd, buf, n + 1)
        if buf.value == title:
            exact.append(hwnd)
        elif buf.value.startswith(title + " "):
            loose.append(hwnd)
        return True
    user.EnumWindows(each, 0)
    found = exact or loose
    return int(found[0]) if found else None


def visible(hwnd: int | None) -> bool:
    if not WIN or not hwnd:
        return False
    import ctypes
    user = ctypes.windll.user32
    return bool(user.IsWindowVisible(hwnd)) and not user.IsIconic(hwnd)


def hide(hwnd: int | None) -> bool:
    if not WIN or not hwnd:
        return False
    import ctypes
    ctypes.windll.user32.ShowWindow(hwnd, 0)                # SW_HIDE : plus dans la barre des tâches
    return True


def show(hwnd: int | None) -> bool:
    """Montre la fenêtre et la met devant les autres."""
    if not WIN or not hwnd:
        return False
    import ctypes
    user = ctypes.windll.user32
    user.ShowWindow(hwnd, 9 if user.IsIconic(hwnd) else 5)  # SW_RESTORE ou SW_SHOW
    user.keybd_event(0x12, 0, 0, 0)                         # Alt enfoncé puis relâché : Windows autorise alors
    user.keybd_event(0x12, 0, 2, 0)                         # ce programme à passer devant les autres
    user.SetForegroundWindow(hwnd)
    user.BringWindowToTop(hwnd)
    return True


def topmost(hwnd: int | None, on: bool) -> bool:
    if not WIN or not hwnd:
        return False
    import ctypes
    user = ctypes.windll.user32
    user.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint]
    return bool(user.SetWindowPos(hwnd, -1 if on else -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010))


def is_topmost(hwnd: int | None) -> bool:
    if not WIN or not hwnd:
        return False
    import ctypes
    user = ctypes.windll.user32
    user.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    return bool(user.GetWindowLongW(hwnd, -20) & 0x8)       # WS_EX_TOPMOST


def place(hwnd: int | None, mode: str) -> bool:
    if not WIN or not hwnd:
        return False
    import ctypes
    user = ctypes.windll.user32
    if user.IsZoomed(hwnd):
        user.ShowWindow(hwnd, 9)
    x, y, w, h = geometry(mode)
    user.MoveWindow.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_int]
    return bool(user.MoveWindow(hwnd, x, y, w, h, True))


def rect(hwnd: int | None) -> tuple[int, int, int, int] | None:
    if not WIN or not hwnd:
        return None
    import ctypes
    from ctypes import wintypes
    r = wintypes.RECT()
    if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def close(hwnd: int | None) -> bool:
    if not WIN or not hwnd:
        return False
    import ctypes
    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE
    return True


# --- zone de notification ---------------------------------------------------------
def icon_image(size: int = 64):
    """L'icône : la goutte de Jarvis, rendue par le même moteur que la forme."""
    from PIL import Image

    from .blob import Blob
    blob = Blob(size * 2)
    for _ in range(40):
        blob.step(0.05, "repos")
    blob.scale = 1.25
    return Image.fromarray(blob.render(), "RGBA").resize((size, size), Image.LANCZOS)


class Tray:
    """Icône dans la zone de notification : clic = ouvrir Jarvis ; menu = niveaux, parler, premier plan, quitter."""

    def __init__(self, panel, name: str = "Jarvis", on_quit=None):
        import pystray
        self.panel = panel
        item, menu = pystray.MenuItem, pystray.Menu
        self.entries = [                                     # (libellé, action) : aussi lu par les essais
            ("Ouvrir " + name, lambda: panel.open_window()),
            ("Carte compacte", lambda: panel.open_window("compact")),
            ("Conversation", lambda: panel.open_window("conversation")),
            ("Travail", lambda: panel.open_window("travail")),
            ("Paramètres", lambda: panel.open_window(page="parametres")),
            ("Parler", lambda: panel.on_mic()),
            ("Arrêter la demande en cours", lambda: panel.stop()),
            ("Masquer la fenêtre", lambda: panel.hide_window()),
        ]

        def run(fn):
            return lambda icon=None, it=None: threading.Thread(target=fn, daemon=True).start()
        items = [item(self.entries[0][0], run(self.entries[0][1]), default=True)]
        items += [item(label, run(fn)) for label, fn in self.entries[1:5]]
        core = getattr(panel, "core", None)
        if core is not None and hasattr(core, "set_mode"):       # qui réfléchit : changé d'un clic
            def switch(kind):
                return lambda: core.notify(core.set_mode(kind).replace("ERREUR : ", ""))
            items += [menu.SEPARATOR, item("Mode", menu(*[
                item(label, run(switch(kind)), checked=lambda it, k=kind: core.mode() == k, radio=True)
                for kind, label in core.MODES.items()]))]
        if core is not None and hasattr(core, "set_mute"):       # voix coupée : réponses écrites, en grand
            items += [menu.SEPARATOR, item("Voix coupée (réponses écrites)",
                                           run(lambda: core.set_mute(None, announce=True)),
                                           checked=lambda it: core.muted())]
        items += [menu.SEPARATOR] + [item(label, run(fn)) for label, fn in self.entries[5:7]]
        items += [item("Toujours au premier plan", run(lambda: panel.set_top(not panel.top)),
                       checked=lambda it: bool(panel.top)),
                  item(self.entries[7][0], run(self.entries[7][1])), menu.SEPARATOR,
                  item("Quitter " + name, run(on_quit or (lambda: None)))]
        self.icon = pystray.Icon("jarvis", icon_image(), name, menu(*items))

    def start(self) -> None:
        self.icon.run_detached()

    def stop(self) -> None:
        try:
            self.icon.stop()
        except Exception:
            pass


def hotkey(combo: str, fn) -> bool:
    """Raccourci clavier global : par Windows (RegisterHotKey), sinon par la bibliothèque keyboard."""
    combo = str(combo or "").strip().lower().replace("espace", "space")
    if not combo:
        return False
    from . import ecoute
    if ecoute.native_hotkey(combo, fn):         # par Windows lui-même (RegisterHotKey), sans crochet clavier
        return True
    try:
        import keyboard
        keyboard.add_hotkey(combo, lambda: threading.Thread(target=fn, daemon=True).start())
        return True
    except Exception as e:
        print(f"[interface] raccourci {combo} indisponible ({type(e).__name__}: {e}).")
        return False
