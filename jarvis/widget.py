"""Interface de Jarvis : une forme vivante posée dans un coin de l'écran, sur fond transparent.
Elle respire au repos, grossit et se colore quand on l'appelle, ondule quand elle parle ; une bulle de
texte apparaît à côté le temps de l'échange. Tourne dans le fil principal."""
from __future__ import annotations

import ctypes
import json
import queue
import sys
import threading
import time

import numpy as np

from . import config as _config
from .blob import PALETTES, Blob, bubble
from .core import QUIT, Channel, plain

BASE = (480, 190, 180)                  # fenêtre et côté de la forme (la forme est à droite), écran à 100 %
W, H, B = BASE
SCALE = 1.0


def screen_scale() -> float:
    """Mise à l'échelle de Windows (1.0 = 100 %, 1.5 = 150 %…). Sans elle, sur un écran très défini, la
    forme serait dessinée en vrais pixels et paraîtrait minuscule."""
    if sys.platform != "win32":
        return 1.0
    try:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
        try:
            dpi = ctypes.windll.user32.GetDpiForSystem()
        except Exception:
            dc = ctypes.windll.user32.GetDC(0)
            dpi = ctypes.windll.gdi32.GetDeviceCaps(dc, 88)         # LOGPIXELSX
            ctypes.windll.user32.ReleaseDC(0, dc)
        return max(1.0, min(4.0, dpi / 96.0))
    except Exception:
        return 1.0


def set_scale(scale: float) -> float:
    global W, H, B, SCALE
    SCALE = max(0.6, min(5.0, float(scale)))
    W, H, B = (int(round(v * SCALE)) for v in BASE)
    return SCALE
KEY = (1, 2, 3)                         # couleur rendue transparente quand la vraie transparence manque
CLAUDE = (217, 119, 87)                 # 0.40 : témoin « Claude répond » : liseré orange cuivré autour de la forme


def liseré(blob, color=CLAUDE, scale: float = 1.0) -> np.ndarray:
    """Anneau fin et lumineux autour de la forme (RGBA, taille de la forme) : Claude a la main."""
    r = blob.base * max(0.55, blob.scale) * 1.30
    width = 2.2 * scale
    d = np.abs(blob.dist - r)
    core = np.clip(1.0 - d / width, 0, 1)
    glow = 0.35 * np.exp(-d / (5.0 * scale))
    a = np.clip(np.maximum(core, glow), 0, 1)
    out = np.zeros((blob.n, blob.n, 4), dtype=np.uint8)
    out[..., :3] = color
    out[..., 3] = (a * 235).astype(np.uint8)
    return out


class Layered:
    """Fenêtre Windows à transparence par pixel (bords doux, ombres, clics qui traversent le vide)."""

    def __init__(self, tk_id: int):
        from ctypes import wintypes as wt
        self.u, self.g = ctypes.windll.user32, ctypes.windll.gdi32
        u, g = self.u, self.g
        u.GetAncestor.restype = wt.HWND
        u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        u.GetDC.restype = wt.HDC
        u.GetDC.argtypes = [wt.HWND]
        u.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
        u.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
        u.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, wt.LONG]
        u.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.c_void_p, ctypes.c_void_p, wt.HDC,
                                          ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        u.UpdateLayeredWindow.restype = wt.BOOL
        g.CreateCompatibleDC.restype = wt.HDC
        g.CreateCompatibleDC.argtypes = [wt.HDC]
        g.CreateDIBSection.restype = wt.HBITMAP
        g.CreateDIBSection.argtypes = [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p),
                                       wt.HANDLE, wt.DWORD]
        g.SelectObject.restype = wt.HGDIOBJ
        g.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
        g.DeleteObject.argtypes = [wt.HGDIOBJ]
        g.DeleteDC.argtypes = [wt.HDC]
        self.hwnd = u.GetAncestor(tk_id, 2) or tk_id
        style = u.GetWindowLongW(self.hwnd, -20)
        u.SetWindowLongW(self.hwnd, -20, style | 0x80000 | 0x80)       # WS_EX_LAYERED | WS_EX_TOOLWINDOW
        self.wt = wt

    def show(self, rgba: np.ndarray, x: int, y: int) -> None:
        wt, u, g = self.wt, self.u, self.g
        h, w = rgba.shape[:2]
        a = rgba[..., 3:4].astype(np.uint16)
        bgra = np.empty((h, w, 4), dtype=np.uint8)
        bgra[..., 0] = (rgba[..., 2] * a[..., 0]) // 255                # couleurs prémultipliées, ordre BGRA
        bgra[..., 1] = (rgba[..., 1] * a[..., 0]) // 255
        bgra[..., 2] = (rgba[..., 0] * a[..., 0]) // 255
        bgra[..., 3] = rgba[..., 3]

        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]

        bmi = BMI(ctypes.sizeof(BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        screen = u.GetDC(None)
        mem = g.CreateCompatibleDC(screen)
        bits = ctypes.c_void_p()
        bmp = g.CreateDIBSection(mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if not bmp:
            g.DeleteDC(mem)
            u.ReleaseDC(None, screen)
            raise OSError("CreateDIBSection a échoué")
        ctypes.memmove(bits, bgra.ctypes.data, w * h * 4)
        old = g.SelectObject(mem, bmp)
        pos, size, src = wt.POINT(x, y), wt.SIZE(w, h), wt.POINT(0, 0)
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)                      # AC_SRC_OVER, alpha global 255, AC_SRC_ALPHA
        ok = u.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(pos), ctypes.byref(size), mem,
                                   ctypes.byref(src), 0, ctypes.byref(blend), 2)
        g.SelectObject(mem, old)
        g.DeleteObject(bmp)
        g.DeleteDC(mem)
        u.ReleaseDC(None, screen)
        if not ok:
            raise OSError("UpdateLayeredWindow a échoué")


class FileDrop:
    """Glisser-déposer de fichiers sur la forme (Windows) : on écoute WM_DROPFILES sur les fenêtres de Tk."""

    def __init__(self, hwnds, on_files):
        from ctypes import wintypes
        u, sh = ctypes.windll.user32, ctypes.windll.shell32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        u.SetWindowLongPtrW.restype = ctypes.c_void_p
        u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        u.CallWindowProcW.restype = LRESULT
        u.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        sh.DragQueryFileW.restype = wintypes.UINT
        sh.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
        sh.DragFinish.argtypes = [ctypes.c_void_p]
        sh.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
        self.procs, self.old = [], {}
        for hwnd in dict.fromkeys(h for h in hwnds if h):
            def proc(h, msg, wp, lp, hwnd=hwnd):
                if msg == 0x0233:                       # WM_DROPFILES
                    files = []
                    try:
                        for i in range(sh.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)):
                            size = sh.DragQueryFileW(wp, i, None, 0) + 1
                            buf = ctypes.create_unicode_buffer(size)
                            sh.DragQueryFileW(wp, i, buf, size)
                            files.append(buf.value)
                    finally:
                        sh.DragFinish(wp)
                    try:
                        on_files(files)
                    except Exception as e:
                        print(f"[interface] dépôt de fichiers : {e}")
                    return 0
                return u.CallWindowProcW(self.old[hwnd], h, msg, wp, lp)
            cb = WNDPROC(proc)
            self.procs.append(cb)                       # garder la fonction en vie
            self.old[hwnd] = u.SetWindowLongPtrW(hwnd, -4, ctypes.cast(cb, ctypes.c_void_p))   # GWLP_WNDPROC
            sh.DragAcceptFiles(hwnd, True)


def court(text: str, limite: int = 280) -> str:
    """Voix coupée (0.44) : deux phrases au plus à l'écran, jamais un appel d'outil écrit en texte par le modèle
    (« afficher {"titre": … <table> ») ni un pavé ; le reste vient avec « la suite »."""
    import re
    t = " ".join(str(text or "").split())
    if not t:
        return ""
    if re.match(r"^[a-z]+_[a-z_]+\s*[({\"]|^\{|^\w+\s*\{\s*\"", t) or "<table" in t or "<div" in t:
        return "…"
    parts = re.split(r"(?<=[.!?…])\s+", t)
    out = " ".join(parts[:2])
    if len(out) > limite:
        out = out[:limite].rsplit(" ", 1)[0] + " …"
    elif len(parts) > 2:
        out += " …"
    return out


class Lecture:
    """Encadré de lecture (voix coupée), juste au-dessus de la forme : noir mat, texte blanc, compact (deux phrases,
    `court`), coins arrondis de Windows 11, aligné sur l'encadré d'aperçu qui se pose, lui, au-dessus. La réponse s'y
    écrit au fil de l'écriture et reste le temps d'être lue. Molette pour remonter, clic pour fermer."""

    FOND, BORD, ENCRE, DOUX, PIED = "#0c0c0e", "#2b2b31", "#f3f3f6", "#8a8a96", "#5a5a66"
    LARGEUR = 400                                   # comme l'encadré d'aperçu (artefacts.LARGEUR), écran à 100 %

    def __init__(self, tk, root, size: int = 17):
        self.tk, self.root = tk, root
        family = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
        self.big = (family, -max(13, int(round(size * 0.92 * SCALE))))
        self.small = (family, -max(10, int(round(size * 0.70 * SCALE))))
        self.tiny = (family, -max(9, int(round(size * 0.62 * SCALE))))
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=self.BORD)
        self.pad = int(14 * SCALE)
        self.text = tk.Text(self.win, wrap="word", bd=0, relief="flat", bg=self.FOND, fg=self.ENCRE, font=self.big,
                            padx=int(16 * SCALE), pady=int(11 * SCALE), spacing1=int(1 * SCALE),
                            spacing2=int(2 * SCALE), spacing3=int(2 * SCALE), cursor="arrow",
                            highlightthickness=0, takefocus=0, insertwidth=0, selectbackground=self.FOND,
                            inactiveselectbackground=self.FOND)
        self.text.pack(fill="both", expand=True, padx=1, pady=1)
        self.text.tag_configure("dit", font=self.small, foreground=self.DOUX, spacing3=int(6 * SCALE))
        self.text.tag_configure("pied", font=self.tiny, foreground=self.PIED, spacing1=int(8 * SCALE))
        self.text.configure(state="disabled")
        for w in (self.win, self.text):
            w.bind("<Button-1>", lambda e: self.hide())
            w.bind("<MouseWheel>", lambda e: self.text.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.shown, self.content, self.rect, self._arrondi = False, None, None, False
        self.win.withdraw()

    def _hauteur(self, said: str, reply: str, width: int) -> int:
        """Hauteur du contenu, calculée avec les polices (Tk ne sait pas mesurer une fenêtre encore cachée :
        il renvoyait une hauteur énorme et l'encadré restait à moitié vide)."""
        import tkinter.font as tkfont
        place = width - 2 - 2 * int(16 * SCALE) - int(6 * SCALE)

        def lignes(texte: str, police) -> int:
            f = tkfont.Font(root=self.root, font=police)
            n, cur = 0, ""
            for para in texte.split("\n"):
                n += 1
                cur = ""
                for mot in para.split():
                    essai = (cur + " " + mot).strip()
                    if cur and f.measure(essai) > place:
                        n, cur = n + 1, mot
                    else:
                        cur = essai
            return n * (f.metrics("linespace") + int(2 * SCALE)), f
        h = 2 * int(11 * SCALE) + 2
        if said:
            hh, _ = lignes("« " + " ".join(said.split()) + " »", self.small)
            h += hh + int(6 * SCALE)
        hh, _ = lignes(reply, self.big)
        h += hh + int(3 * SCALE)
        hh, _ = lignes("Voix coupée · Ctrl+Alt+M pour la remettre · clic pour fermer", self.tiny)
        return h + hh + int(14 * SCALE)

    def _arrondir(self) -> None:
        """Coins arrondis et ombre légère de Windows 11 (comme l'encadré d'aperçu). Sans effet ailleurs."""
        if self._arrondi or sys.platform != "win32":
            return
        self._arrondi = True
        try:
            import ctypes
            hwnd = int(self.win.wm_frame(), 16) or self.win.winfo_id()
            pref = ctypes.c_int(2)                  # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
            couleur = ctypes.c_uint(0x00312b2b)     # DWMWA_BORDER_COLOR = 34 (COLORREF 0x00BBGGRR)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(couleur), ctypes.sizeof(couleur))
        except Exception:
            pass

    def show(self, said: str, reply: str, right: int, bottom: int, writing: bool = False) -> None:
        """right, bottom : le coin bas-droit où poser l'encadré (juste au-dessus de la forme)."""
        content = (said, reply, writing)
        if content != self.content or not self.shown:
            self.content = content
            t = self.text
            t.configure(state="normal")
            t.delete("1.0", "end")
            if said:
                t.insert("end", "« " + " ".join(said.split()) + " »\n", "dit")
            t.insert("end", reply.strip() + (" …" if writing else ""))
            t.insert("end", "\nVoix coupée · Ctrl+Alt+M pour la remettre · clic pour fermer", "pied")
            t.configure(state="disabled")
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            width = max(int(260 * SCALE), min(int(self.LARGEUR * SCALE), right - 8, int(sw * 0.5)))
            x = max(8, right - width)
            wanted = self._hauteur(said, reply.strip() + (" …" if writing else ""), width)
            height = max(int(56 * SCALE), min(wanted, int(sh * 0.4)))
            y = max(8, bottom - height)
            self.win.geometry(f"{width}x{height}+{x}+{y}")
            if writing or wanted > height:
                t.see("end" if writing else "1.0")
            rect = (x, y, width, height)
            if rect != self.rect:
                self.rect = rect
                self._bouger()
        if not self.shown:
            self.shown = True
            self.win.deiconify()
            self.win.lift()
            self._arrondir()
            self._bouger()

    def hide(self) -> None:
        if self.shown:
            self.shown = False
            self.win.withdraw()
            self._bouger()

    @staticmethod
    def _bouger() -> None:
        """L'encadré d'aperçu se repose au-dessus (ou se rabaisse quand celui-ci part)."""
        try:
            from . import artefacts
            artefacts.bouger()
        except Exception:
            pass

    @staticmethod
    def linger(reply: str) -> float:
        """Le temps de lire : une douzaine de caractères par seconde, entre 12 s et 4 minutes."""
        return max(12.0, min(240.0, len(reply or "") / 12.0 + 6.0))


class Widget:
    lecture = barre = None                          # panneaux créés à la demande (valeurs d'attente)
    muted, stream, read, typing, _barre_t = False, "", "", False, 0.0

    def __init__(self, core, on_quit=None):
        import tkinter as tk
        self.tk, self.core, self.on_quit = tk, core, on_quit
        self.on_mic = lambda: None
        self.on_depot = None                    # un fichier posé : elle écoute (branché par la voix)
        self._pose = 0.0                        # heure du dernier dépôt
        self.on_typed = lambda: None                    # appelé quand la demande part par le clavier
        self.on_open = None                             # ouvre la fenêtre de Jarvis : fonction(niveau, page)
        self.click = str(core.config.get("interface_options", {}).get("clic", "carte"))
        cfg = core.config.get("interface_options", {})
        self.linger = float(cfg.get("delai_repli", 7))
        self.muted = bool(core.muted()) if hasattr(core, "muted") else False
        self.lecture, self.lecture_size = None, int(cfg.get("taille_lecture", 19) or 19)
        self.stream, self.read = "", ""                 # réponse en cours d'écriture ; texte montré dans le panneau
        self.barre, self._barre_t = None, 0.0           # « Générations du Studio » (jarvis/generations.py)
        set_scale(screen_scale() * float(cfg.get("taille", 1.0) or 1.0))
        self.events: queue.Queue = queue.Queue()
        events = self.events
        self._observer = lambda kind, text: events.put((kind, text))
        core.observers.append(self._observer)

        self.blob = Blob(B)
        self.state, self.level = "repos", 0.0
        self.said = self.reply = self.action = ""
        self.route = "local"                            # 0.40 : « claude » = liseré témoin autour de la forme
        self.asking = False
        self.busy_since = 0.0                           # début du travail en cours (pour afficher la durée)
        self.answers: queue.Queue = queue.Queue()
        self.last_activity = time.time()
        self.bubble_key, self.bubble_img, self.buttons, self.bubble_at = None, None, {}, (0, 0)
        self.margin = self._load_margin()
        self.frames = 0
        self.clicks = 0                                 # compteur de clics reçus (sert aux tests)

        root = self.root = tk.Tk()
        root.title(core.config["assistant"]["nom"])
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg="#%02x%02x%02x" % KEY)
        self.place()
        root.update_idletasks()
        self._ecran = (root.winfo_screenwidth(), root.winfo_screenheight())
        try:                    # 0.39 : l'encadré d'aperçu se pose juste au-dessus de la bulle, où qu'elle soit
            from . import artefacts
            artefacts.ancre = self._ancre
        except Exception:
            pass
        self.layer, self.label, self.photo = None, None, None
        if sys.platform == "win32":
            try:
                self.layer = Layered(root.winfo_id())
            except Exception as e:
                print(f"[interface] transparence complète indisponible ({e}), mode simple.")
        if self.layer is None:
            if sys.platform == "win32":
                root.attributes("-transparentcolor", "#%02x%02x%02x" % KEY)
            self.label = tk.Label(root, bd=0, bg="#%02x%02x%02x" % KEY)
            self.label.pack()

        self.entry_win = tk.Toplevel(root)
        self.entry_win.overrideredirect(True)
        self.entry_win.attributes("-topmost", True)
        self.entry_win.configure(bg=Lecture.BORD)        # saisie : même noir mat que l'encadré de lecture
        self.entry = tk.Entry(self.entry_win, bg=Lecture.FOND, fg=Lecture.ENCRE, insertbackground=Lecture.ENCRE,
                              relief="flat", font=("Segoe UI" if sys.platform == "win32" else "DejaVu Sans", 11),
                              selectbackground="#3a3550", selectforeground=Lecture.ENCRE, highlightthickness=0)
        self.entry.pack(fill="both", expand=True, padx=1, pady=1, ipady=6, ipadx=8)
        self.entry.bind("<Return>", self._send)
        self.entry.bind("<Escape>", lambda e: self.hide_entry())
        self.entry_win.withdraw()
        self.typing = False

        self.menu = tk.Menu(root, tearoff=0)
        for label, mode, page in (("Ouvrir la carte", "compact", None), ("Conversation", "conversation", None),
                                  ("Travail", "travail", None), ("Paramètres", None, "parametres")):
            self.menu.add_command(label=label, command=lambda m=mode, p=page: self.open_panel(m, p))
        self.menu.add_separator()
        self.mode_var, self.model_var = tk.StringVar(), tk.StringVar()
        self.mode_menu = self.menu                      # le mode d'un seul clic, directement dans le menu
        self.menu.add_command(label="Qui réfléchit :", state="disabled")
        for kind, label in getattr(core, "MODES", {}).items():
            self.menu.add_radiobutton(label="   " + label, value=kind, variable=self.mode_var,
                                      command=lambda k=kind: self.choose("set_mode", k))
        self.model_menu = tk.Menu(self.menu, tearoff=0)
        self.menu.add_cascade(label="   Modèle local", menu=self.model_menu)
        self.menu.configure(postcommand=self.refresh_menu)
        self.menu.add_separator()
        self.mute_var = tk.BooleanVar(value=self.muted)
        self.menu.add_checkbutton(label="Voix coupée (réponses écrites, en grand)", variable=self.mute_var,
                                  command=lambda: threading.Thread(
                                      target=lambda: self.core.set_mute(None, announce=True), daemon=True).start())
        self.menu.add_separator()
        self.menu.add_command(label="Écrire à Jarvis", command=self.show_entry)
        self.menu.add_command(label="Parler", command=lambda: self.on_mic())
        self.menu.add_command(label="Annuler la demande en cours", command=self.cancel)
        self.menu.add_separator()
        self.menu.add_command(label="Quitter Jarvis", command=self.quit)
        for target in (root, self.label):
            if target is not None:
                target.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
                target.bind("<ButtonPress-1>", self._press)
                target.bind("<B1-Motion>", self._drag)
                target.bind("<ButtonRelease-1>", self._release)
        self._drag_from, self._moved = None, False
        self.drop = None
        if sys.platform == "win32":                     # fichiers glissés sur la forme
            try:
                tk_id = root.winfo_id()
                hwnds = [tk_id, ctypes.windll.user32.GetAncestor(tk_id, 2)]
                if self.label is not None:
                    hwnds.append(self.label.winfo_id())
                self.drop = FileDrop(hwnds, self.add_files)
            except Exception as e:
                print(f"[interface] glisser-déposer indisponible ({e}).")
        self._last = time.time()
        root.after(30, self._tick)

    # --- position ----------------------------------------------------------
    def _load_margin(self) -> tuple[int, int]:
        try:
            d = json.loads((_config.DATA / "widget.json").read_text(encoding="utf-8"))
            return int(d["droite"]), int(d["bas"])
        except (OSError, ValueError, KeyError):
            return 6, 44                                # coin bas droit, au-dessus de la barre des tâches

    def _save_margin(self) -> None:
        try:
            _config.DATA.mkdir(exist_ok=True)
            (_config.DATA / "widget.json").write_text(json.dumps({"droite": self.margin[0], "bas": self.margin[1]}))
        except OSError:
            pass

    def _ancre(self) -> tuple[int, int, int, int]:
        """Où poser l'encadré d'aperçu : au-dessus de la forme, et au-dessus de l'encadré de lecture s'il est là."""
        x, y = self._ecran[0] - W - self.margin[0], self._ecran[1] - H - self.margin[1]
        lec = self.lecture
        if lec is not None and lec.shown and lec.rect and lec.rect[1] < y:
            return (x, lec.rect[1], W, y + H - lec.rect[1])
        return (x, y, W, H)

    def origin(self) -> tuple[int, int]:
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        return sw - W - self.margin[0], sh - H - self.margin[1]

    def place(self) -> None:
        x, y = self.origin()
        self.root.geometry(f"{W}x{H}+{x}+{y}")

    # --- image -------------------------------------------------------------
    def compose(self) -> np.ndarray:
        frame = np.zeros((H, W, 4), dtype=np.uint8)
        status = self.status()
        reading = bool(self.lecture is not None and self.lecture.shown and not self.asking)
        said, reply = ("", "") if reading else (self.said, self.reply)     # voix coupée : le texte est dans le grand panneau
        key = (said, reply, self.asking, status, self.state, self.route)
        if key != self.bubble_key:
            self.bubble_key = key
            color = tuple(int(v * 0.8) for v in PALETTES.get(self.state, PALETTES["repos"])[0])
            if self.route == "claude":
                color = CLAUDE                          # l'état écrit dans la bulle prend la couleur du témoin
            img, self.buttons = (None, {}) if self.typing else bubble(said, reply, self.asking,
                                                                     status=status, status_color=color,
                                                                     scale=SCALE)
            self.bubble_img = None if img is None else np.asarray(img)
        if self.bubble_img is not None and not self.typing:
            bh, bw = self.bubble_img.shape[:2]
            near = int((1.0 - min(1.0, self.blob.scale)) * 70 * SCALE)  # forme petite : la bulle se rapproche
            bx, by = max(0, W - B - bw + int(22 * SCALE) + near), max(0, min(H - bh, (H - bh) // 2))
            self.bubble_at = (bx, by)
            frame[by:by + bh, bx:bx + bw] = self.bubble_img[:H - by, :W - bx]
        blob = self.blob.render()
        x0, y0 = W - B, (H - B) // 2
        region = frame[y0:y0 + B, x0:x0 + B].astype(np.float32)
        a = blob[..., 3:4].astype(np.float32) / 255.0
        region[..., :3] = blob[..., :3] * a + region[..., :3] * (1 - a)
        region[..., 3:4] = (a + region[..., 3:4] / 255.0 * (1 - a)) * 255.0
        if self.route == "claude":                      # témoin : liseré cuivré par-dessus, couleurs franches
            ring = liseré(self.blob, scale=SCALE)
            ra = ring[..., 3:4].astype(np.float32) / 255.0
            fa = region[..., 3:4] / 255.0
            alpha = ra + fa * (1 - ra)
            region[..., :3] = (ring[..., :3] * ra + region[..., :3] * fa * (1 - ra)) / np.maximum(alpha, 1e-6)
            region[..., 3:4] = alpha * 255.0
        frame[y0:y0 + B, x0:x0 + B] = region.clip(0, 255).astype(np.uint8)
        return frame

    def _read(self, now: float) -> None:
        """Voix coupée : la réponse (ou ce qui s'en écrit déjà) est montrée en grand, le temps d'être lue."""
        text = court(self.stream or self.read)
        if not self.muted or not text or self.typing:
            if self.lecture is not None and (not self.muted or self.typing):
                self.lecture.hide()
            return
        if self.lecture is None:
            self.lecture = Lecture(self.tk, self.root, self.lecture_size)
        if not self.stream and self.state == "repos" and now - self.last_activity > Lecture.linger(text):
            self.read = ""
            return self.lecture.hide()
        if not self.stream and not self.lecture.shown and self.lecture.content == (self.said, text, False):
            return                                      # fermé d'un clic : il ne revient pas pour le même texte
        ox, oy = self.origin()
        self.lecture.show(self.said, text, ox + W - int(12 * SCALE), oy + H // 2 - int(B * 0.36),
                          writing=bool(self.stream))

    def _generations(self, now: float) -> None:
        """Barre « Générations du Studio » au-dessus de la forme : montrée seulement s'il y a des créations."""
        if now - self._barre_t < 0.5:
            return
        self._barre_t = now
        from . import generations
        suivi = generations.courant()
        lignes = suivi.lignes(now) if suivi is not None else []
        if not lignes:
            if self.barre is not None:
                self.barre.hide()
            return
        if self.barre is None:
            self.barre = generations.Barre(self.tk, self.root, suivi, SCALE)
        ox, oy = self.origin()
        self.barre.show(lignes, ox + W - int(6 * SCALE), oy, oy + H)

    def status(self) -> str:
        """Ce que Jarvis est en train de faire, en clair, avec la durée quand ça dure."""
        if self.state == "écoute":
            return "Je t'écoute…"
        if self.state not in ("réfléchit", "agit"):
            return ""
        text = (self.action or "Je m'en occupe") if self.state == "agit" else "J'ai compris, je réfléchis"
        seconds = int(time.time() - self.busy_since) if self.busy_since else 0
        if seconds >= 60:
            return f"{text}… {seconds} s. C'est long : clic droit pour annuler."
        return f"{text}… {seconds} s" if seconds >= 6 else f"{text}…"

    def draw(self) -> None:
        frame = self.compose()
        x, y = self.origin()
        if self.layer is not None:
            self.layer.show(frame, x, y)
        else:
            from PIL import Image, ImageTk
            a = frame[..., 3:4].astype(np.float32) / 255.0
            a = (a > 0.5).astype(np.float32)            # pas de demi-transparence dans ce mode : bord net
            rgb = (frame[..., :3] * a + np.array(KEY, dtype=np.float32) * (1 - a)).astype(np.uint8)
            self.photo = ImageTk.PhotoImage(Image.fromarray(rgb, "RGB"))
            self.label.configure(image=self.photo)
        self.frames += 1

    # --- boucle ------------------------------------------------------------
    def _tick(self) -> None:
        try:
            while True:
                kind, text = self.events.get_nowait()
                if kind == "etat":
                    previous = self.state
                    self.state = text if text in ("écoute", "réfléchit", "agit", "parle") else "repos"
                    if self.state == "écoute":
                        self.said = self.reply = ""
                    working = ("réfléchit", "agit")
                    if self.state in working and previous not in working:
                        self.busy_since = time.time()
                    if self.state == "réfléchit":
                        self.action = ""
                elif kind == "action":
                    self.action = text
                elif kind == "cerveau":
                    self.route = "claude" if text == "claude" else "local"
                elif kind == "niveau":
                    self.level = min(1.0, float(text or 0))
                elif kind == "vous":
                    self.said, self.reply = text, ""
                    self.stream = self.read = ""
                elif kind == "flux":
                    self.stream += text
                elif kind == "muet":
                    self.muted = bool(text)
                    self.mute_var.set(self.muted)
                    if not self.muted and self.lecture is not None:
                        self.lecture.hide()
                elif kind in ("jarvis", "notification", "question"):
                    self.reply = text
                    self.stream, self.read = "", text
                    if kind == "notification":
                        self.said = ""
                elif kind == "boutons":
                    self.asking = True
                elif kind == "fermer":
                    self.root.destroy()
                    return
                if kind != "niveau":
                    self.last_activity = time.time()
        except queue.Empty:
            pass
        now = time.time()
        if (self.said or self.reply) and self.state == "repos" and not self.asking \
                and now - self.last_activity > self.linger:
            self.said = self.reply = ""                 # l'échange est fini : la bulle s'efface
        try:
            self._read(now)
        except Exception as e:
            print(f"[interface] panneau de lecture : {type(e).__name__}: {e}")
        try:
            self._generations(now)
        except Exception as e:
            print(f"[interface] générations du Studio : {type(e).__name__}: {e}")
        dt, self._last = min(0.1, now - self._last), now
        self.blob.step(dt, self.state, self.level)
        self.level *= 0.85
        try:
            self.draw()
        except Exception as e:
            if self.layer is not None:                  # repli définitif sur le mode simple
                print(f"[interface] {e} : passage en mode simple.")
                self.layer = None
                self.label = self.tk.Label(self.root, bd=0, bg="#%02x%02x%02x" % KEY)
                self.label.pack()
        calm = self.state == "repos" and not (self.said or self.reply)
        self.root.after(80 if calm else 33, self._tick)

    # --- souris ------------------------------------------------------------
    def _press(self, e) -> None:
        self._drag_from, self._moved = (e.x_root, e.y_root, *self.margin), False

    def _drag(self, e) -> None:
        if not self._drag_from:
            return
        x0, y0, right, bottom = self._drag_from
        if abs(e.x_root - x0) + abs(e.y_root - y0) > 4:
            self._moved = True
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            self.margin = (max(-W + B, min(sw - W, right - (e.x_root - x0))),
                           max(0, min(sh - H, bottom - (e.y_root - y0))))
            if self.layer is None:
                self.place()

    def _release(self, e) -> None:
        self._drag_from = None
        if self._moved:
            self.place()
            return self._save_margin()
        self.clicks += 1
        ox, oy = self.origin()
        x, y = e.x_root - ox - self.bubble_at[0], e.y_root - oy - self.bubble_at[1]
        for name, (x1, y1, x2, y2) in self.buttons.items():
            if self.asking and x1 <= x <= x2 and y1 <= y <= y2:
                return self._answer(name == "oui")
        if e.x_root - ox >= W - B:                      # clic sur la forme
            if self.click == "carte" and self.on_open is not None:
                return self.open_panel(None, None)      # la fenêtre de Jarvis, au niveau où il l'a laissée
            if self.typing:                             # réglage « parler » : on peut lui parler ou lui écrire
                self.hide_entry()
            else:
                self.show_entry()
                self.on_mic()                           # l'écoute démarre tout de suite, comme après « Jarvis »

    # --- saisie ------------------------------------------------------------
    def show_entry(self) -> None:
        self.typing = True
        self.bubble_key = None
        ox, oy = self.origin()
        ew, eh = int(290 * SCALE), int(38 * SCALE)
        self.entry_win.geometry(f"{ew}x{eh}+{ox + W - B - ew + int(18 * SCALE)}+{oy + H // 2 - eh // 2}")
        self.entry_win.deiconify()
        self.entry_win.lift()
        self.entry_win.focus_force()
        self.entry.focus_set()

    def hide_entry(self) -> None:
        self.typing = False
        self.bubble_key = None
        self.entry.delete(0, "end")
        self.entry_win.withdraw()

    def _send(self, event=None) -> None:
        text = self.entry.get().strip()
        self.hide_entry()
        if not text:
            return
        if QUIT.match(plain(text)):
            return self.quit()
        self.on_typed()                                 # il a écrit : on arrête d'écouter le micro
        threading.Thread(target=self.core.ask, args=(text, self.channel()), daemon=True).start()

    def add_files(self, files: list[str]) -> None:
        """Fichiers glissés sur la forme : gardés pour la prochaine demande (tapée ou dite)."""
        import os
        if not files:
            return
        before = list(self.core.attachments)
        kept = list(dict.fromkeys(before + [f for f in files if os.path.isfile(f)]))[-10:]   # un même fichier une fois
        double, self._pose = kept == before and time.monotonic() - self._pose < 1.5, time.monotonic()
        if double or not kept:
            return                                      # même dépôt reçu deux fois (forme et bulle) : rien de neuf
        self.core.attachments = kept
        names = ", ".join(os.path.basename(f) for f in kept)
        self.core.emit("jarvis", f"Reçu ({len(kept)}) : {names}. Dis-moi quoi en faire, à la voix ou par écrit.")
        if self.core.config.get("interface_options", {}).get("depot_ouvre", True):
            self.open_panel("conversation", None)       # la conversation s'ouvre : il peut parler ou écrire tout de suite
        if self.core.config.get("interface_options", {}).get("depot_ecoute", True):
            try:
                (self.on_depot or self.on_mic)()        # elle écoute, sans « Jarvis » ; occupée : dès qu'elle est libre
            except Exception:
                pass

    def cancel(self) -> None:
        threading.Thread(target=self.core.cancel, daemon=True).start()

    def refresh_menu(self) -> None:
        """À l'ouverture du menu : coche le mode en service et liste les modèles présents dans Ollama."""
        try:
            self.mute_var.set(bool(self.core.muted()))
            self.mode_var.set(self.core.mode())
            self.model_menu.delete(0, "end")
            names = self.core.local_models()
            from .config import profile
            current = profile(self.core.config)["modele"]
            for n in names:
                self.model_menu.add_radiobutton(label=n, value=n, variable=self.model_var,
                                                command=lambda m=n: self.choose("set_model", m))
            if not names:
                self.model_menu.add_command(label="(aucun modèle : Ollama arrêté ou vide)", state="disabled")
            from . import local
            self.model_var.set(next((n for n in names if local.same(n, current)), ""))
        except Exception as e:
            print(f"[menu] {type(e).__name__}: {e}")

    def choose(self, action: str, value: str) -> None:
        """Choix fait dans le menu : appliqué à part (charger un modèle prend du temps), résultat annoncé."""
        def work():
            try:
                out = getattr(self.core, action)(value)
            except Exception as e:
                out = f"ERREUR : {type(e).__name__}: {e}"
            print(f"[menu] {out}")
            try:
                self.core.notify(out.replace("ERREUR : ", ""))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def open_panel(self, mode=None, page=None) -> None:
        if self.on_open is None:
            return self.show_entry()
        threading.Thread(target=self.on_open, args=(mode, page), daemon=True).start()

    def _answer(self, value: bool) -> None:
        self.asking = False
        self.reply = ""
        self.answers.put(value)

    def channel(self):
        """Canal des demandes tapées ici : confirmations par les boutons Oui / Non de la bulle."""
        widget = self

        class WidgetChannel(Channel):
            name = "widget"

            def confirm(self, question: str) -> bool:
                while not widget.answers.empty():
                    widget.answers.get_nowait()
                widget.events.put(("boutons", ""))
                try:
                    return bool(widget.answers.get(timeout=120))
                except queue.Empty:
                    widget.asking = False
                    return False

            def notify(self, message: str) -> None:
                pass                                    # déjà affiché par l'observateur

        return WidgetChannel()

    def quit(self) -> None:
        if self.on_quit:
            self.on_quit()
        root = self.__dict__.get("root")
        if root is not None:
            root.destroy()

    def run(self) -> None:
        """Boucle d'affichage. À la sortie, libère les objets Tk ici même, dans le fil principal :
        détruits plus tard par un autre fil, ils feraient planter tout le programme."""
        import gc
        try:
            self.root.mainloop()
        finally:
            if self._observer in self.core.observers:
                self.core.observers.remove(self._observer)
            for name in ("label", "photo", "entry", "entry_win", "menu", "root", "tk", "layer", "barre", "lecture"):
                self.__dict__.pop(name, None)
            gc.collect()
