"""Le bureau de Windows vu par Jarvis (0.45) : fenêtre active, fenêtres ouvertes, écrans, touches et souris.

Tout passe par `ecran` (user32 par ctypes, sans dépendance) : les outils gestes, numeros, interface et system s'en
servent, et les essais le remplacent par un faux. Hors de Windows, `ecran` vaut None.
Rien ici n'annonce de réussite : chaque fonction renvoie ce qu'elle a pu relire après coup.
"""
from __future__ import annotations

import ctypes
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass

WIN = sys.platform == "win32"
SHELL = {"shell_traywnd", "shell_secondarytraywnd", "progman", "workerw", "notifyiconoverflowwindow", "tooltips_class32",
         "xamlexplorerhostislandwindow", "topleveltransparentwindow", "multitaskingviewframe", "taskswitcherwnd",
         "windows.ui.core.corewindow", "#32769"}
BUREAU_VIDE = {"progman", "workerw", "shell_traywnd", "shell_secondarytraywnd", "tooltips_class32"}
NAVIGATEURS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi"}
TERMINAUX = {"windowsterminal", "openconsole", "conhost", "cmd", "powershell", "pwsh", "wsl", "ubuntu"}
NOMS = {"chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "brave": "Brave", "opera": "Opera",
        "vivaldi": "Vivaldi", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "outlook": "Outlook",
        "olk": "Outlook", "onenote": "OneNote", "explorer": "l'Explorateur", "notepad": "Bloc-notes", "code": "VS Code",
        "windowsterminal": "le Terminal", "spotify": "Spotify", "discord": "Discord", "vlc": "VLC", "steam": "Steam",
        "mspaint": "Paint", "acrobat": "Acrobat", "ms-teams": "Teams", "teams": "Teams", "whatsapp": "WhatsApp",
        "telegram": "Telegram", "slack": "Slack", "photoshop": "Photoshop", "obs64": "OBS", "blender": "Blender",
        "cursor": "Cursor", "taskmgr": "Gestionnaire des tâches"}
SEP = re.compile(r"\s+[-–—|]\s+")

# touches : codes virtuels de Windows (indépendants du clavier français ou anglais)
VK = {"entree": 0x0D, "enter": 0x0D, "return": 0x0D, "echap": 0x1B, "esc": 0x1B, "escape": 0x1B, "tab": 0x09,
      "tabulation": 0x09, "espace": 0x20, "space": 0x20, "retour": 0x08, "backspace": 0x08, "effacer": 0x08,
      "suppr": 0x2E, "supprimer": 0x2E, "delete": 0x2E, "del": 0x2E, "inser": 0x2D, "insert": 0x2D, "debut": 0x24,
      "home": 0x24, "fin": 0x23, "end": 0x23, "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
      "haut": 0x26, "up": 0x26, "bas": 0x28, "down": 0x28, "gauche": 0x25, "left": 0x25, "droite": 0x27, "right": 0x27,
      "ctrl": 0x11, "control": 0x11, "controle": 0x11, "alt": 0x12, "maj": 0x10, "shift": 0x10, "win": 0x5B,
      "windows": 0x5B, "altgr": 0xA5, "plus": 0x6B, "+": 0x6B, "moins": 0x6D, "-": 0x6D, "impr": 0x2C,
      "printscreen": 0x2C, "capslock": 0x14, "verrmaj": 0x14, "menu": 0x5D, "apps": 0x5D, "pause": 0x13,
      "flechehaut": 0x26, "flechebas": 0x28, "flechegauche": 0x25, "flechedroite": 0x27, "barreespace": 0x20,
      "pageprecedente": 0x21, "pagesuivante": 0x22, "majuscule": 0x10, "volumeup": 0xAF, "volumedown": 0xAE,
      "volumemute": 0xAD, "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
VK.update({c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"})
ETENDUES = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x26, 0x28, 0x25, 0x27, 0x5B, 0x5D, 0xA5, 0x2C}


@dataclass
class Fenetre:
    hwnd: int
    titre: str = ""
    classe: str = ""
    pid: int = 0
    exe: str = ""                   # nom du programme, en minuscules, sans .exe
    reduite: bool = False


def fold(s: str) -> str:
    s = str(s or "").replace("œ", "oe").replace("’", "'")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def touches(combo: str) -> list[int]:
    """« ctrl+maj+t » → codes des touches ; ValueError si une touche est inconnue."""
    combo = str(combo or "").lower().replace("++", "+plus").replace(" ", "")
    codes: list[int] = []
    for brut in [k for k in combo.split("+") if k]:
        k = brut if len(brut) == 1 else fold(brut)              # un signe seul garde son accent : « é » n'est pas « e »
        if k in VK:
            codes.append(VK[k])
            continue
        signe = ecran.touche_de(k) if len(k) == 1 and getattr(ecran, "touche_de", None) else [0]    # « ctrl+, » : selon le clavier
        if 0 in signe:
            raise ValueError(f"touche inconnue « {brut} »")
        codes += [c for c in signe if c not in codes]
    if not codes:
        raise ValueError("aucune touche")
    return codes


# --------------------------------------------------------------------------- entrées clavier et souris (SendInput)
class _SOURIS(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32), ("mouseData", ctypes.c_uint32),
                ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class _CLAVIER(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16), ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", _SOURIS), ("ki", _CLAVIER)]


class ENTREE(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("u", _UNION)]


def _touche(vk: int = 0, scan: int = 0, flags: int = 0) -> ENTREE:
    e = ENTREE(type=1)
    e.u.ki = _CLAVIER(vk, scan, flags, 0, 0)
    return e


def _souris(flags: int, data: int = 0) -> ENTREE:
    e = ENTREE(type=0)
    e.u.mi = _SOURIS(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
    return e


def entrees_touches(codes: list[int]) -> list[ENTREE]:
    """Appui dans l'ordre, relâchement dans l'ordre inverse."""
    ext = lambda c: 1 if c in ETENDUES else 0
    return [_touche(c, 0, ext(c)) for c in codes] + [_touche(c, 0, ext(c) | 2) for c in reversed(codes)]


def entrees_texte(texte: str) -> list[ENTREE]:
    """Le texte en Unicode : aucune touche du clavier en jeu, donc accents et emojis exacts partout."""
    out = []
    data = texte.encode("utf-16-le")
    for i in range(0, len(data), 2):
        unite = int.from_bytes(data[i:i + 2], "little")
        out += [_touche(0, unite, 4), _touche(0, unite, 4 | 2)]
    return out


# --------------------------------------------------------------------------- Windows
class Windows:
    def __init__(self) -> None:
        from ctypes import wintypes as wt
        self.wt = wt
        self.u = u = ctypes.WinDLL("user32", use_last_error=True)         # copie à nous : types déclarés sans gêner les autres
        self.k = k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.dwm = ctypes.WinDLL("dwmapi")
        self.a = ctypes.WinDLL("advapi32", use_last_error=True)
        H, B, I, D, L = wt.HWND, wt.BOOL, ctypes.c_int, wt.DWORD, ctypes.c_ssize_t
        self.ENUM = ctypes.WINFUNCTYPE(B, H, L)
        self.ENUMMON = ctypes.WINFUNCTYPE(B, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), L)
        for nom, res, args in (
                ("GetForegroundWindow", H, []), ("InternalGetWindowText", I, [H, wt.LPWSTR, I]), ("GetClassNameW", I, [H, wt.LPWSTR, I]),
                ("GetWindowThreadProcessId", D, [H, ctypes.POINTER(D)]), ("IsWindow", B, [H]), ("IsWindowVisible", B, [H]),
                ("IsIconic", B, [H]), ("IsZoomed", B, [H]), ("IsWindowEnabled", B, [H]), ("ShowWindow", B, [H, I]),
                ("ShowWindowAsync", B, [H, I]), ("SetForegroundWindow", B, [H]), ("BringWindowToTop", B, [H]),
                ("GetWindow", H, [H, wt.UINT]), ("GetAncestor", H, [H, wt.UINT]), ("GetWindowRect", B, [H, ctypes.POINTER(wt.RECT)]),
                ("SetWindowPos", B, [H, H, I, I, I, I, wt.UINT]), ("PostMessageW", B, [H, wt.UINT, ctypes.c_size_t, L]),
                ("GetWindowLongW", ctypes.c_long, [H, I]), ("EnumWindows", B, [self.ENUM, L]),
                ("MonitorFromWindow", wt.HMONITOR, [H, D]), ("GetMonitorInfoW", B, [wt.HMONITOR, ctypes.c_void_p]),
                ("EnumDisplayMonitors", B, [wt.HDC, ctypes.c_void_p, self.ENUMMON, L]), ("SetCursorPos", B, [I, I]),
                ("GetCursorPos", B, [ctypes.POINTER(wt.POINT)]), ("WindowFromPoint", H, [wt.POINT]),
                ("SendInput", wt.UINT, [wt.UINT, ctypes.c_void_p, I]), ("AttachThreadInput", B, [D, D, B]),
                ("GetClipboardSequenceNumber", D, []), ("CountClipboardFormats", I, []), ("GetSystemMetrics", I, [I]),
                ("GetKeyboardLayout", ctypes.c_void_p, [D]), ("VkKeyScanExW", ctypes.c_short, [wt.WCHAR, ctypes.c_void_p])):
            f = getattr(u, nom)
            f.restype, f.argtypes = res, args
        k.OpenProcess.restype, k.OpenProcess.argtypes = wt.HANDLE, [D, B, D]
        k.CloseHandle.argtypes = [wt.HANDLE]
        k.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, D, wt.LPWSTR, ctypes.POINTER(D)]
        self.a.OpenProcessToken.argtypes = [wt.HANDLE, D, ctypes.POINTER(wt.HANDLE)]
        self.dwm.DwmGetWindowAttribute.argtypes = [H, D, ctypes.c_void_p, D]
        self.dpi_fil()

    def dpi_fil(self) -> None:
        """Coordonnées en vrais pixels sur chaque écran, pour le fil qui appelle."""
        try:
            f = self.u.SetThreadDpiAwarenessContext
            f.restype, f.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
            if not f(ctypes.c_void_p(-4)):
                f(ctypes.c_void_p(-3))
        except Exception:
            pass

    # --- fenêtres
    def info(self, h: int) -> Fenetre:
        buf, cls, pid = ctypes.create_unicode_buffer(512), ctypes.create_unicode_buffer(256), self.wt.DWORD()
        self.u.InternalGetWindowText(h, buf, 512)               # GetWindowText attendrait une fenêtre à nous qui dort
        self.u.GetClassNameW(h, cls, 256)
        self.u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        return Fenetre(int(h), buf.value.strip(), cls.value.lower(), pid.value, self.programme(pid.value), bool(self.u.IsIconic(h)))

    def programme(self, pid: int) -> str:
        """Nom du programme, en minuscules et sans .exe (lisible même pour un programme en administrateur)."""
        p = self.k.OpenProcess(0x1000, False, pid)
        if not p:
            return ""
        try:
            chemin, n = ctypes.create_unicode_buffer(1024), self.wt.DWORD(1024)
            if not self.k.QueryFullProcessImageNameW(p, 0, chemin, ctypes.byref(n)):
                return ""
            return fold(chemin.value.replace("/", "\\").rsplit("\\", 1)[-1]).removesuffix(".exe")
        finally:
            self.k.CloseHandle(p)

    def avant(self) -> Fenetre | None:
        h = self.u.GetForegroundWindow()
        return self.info(h) if h else None

    def _hwnds(self) -> list[int]:
        out: list[int] = []
        self.u.EnumWindows(self.ENUM(lambda h, _: out.append(int(h)) or True), 0)
        return out

    def _cachee(self, h: int) -> bool:                          # sur un autre bureau virtuel, ou appli suspendue
        v = ctypes.c_int(0)
        self.dwm.DwmGetWindowAttribute(h, 14, ctypes.byref(v), 4)
        return bool(v.value)

    def liste(self) -> list[Fenetre]:
        """Les fenêtres de logiciels de ce bureau, celle du dessus d'abord."""
        out = []
        for h in self._hwnds():
            if not self.u.IsWindowVisible(h) or self._cachee(h):
                continue
            style = self.u.GetWindowLongW(h, -20)
            if style & 0x80 or (self.u.GetWindow(h, 4) and not style & 0x40000):     # outil flottant, ou boîte d'une autre
                continue
            f = self.info(h)
            if f.titre and f.classe not in SHELL:
                out.append(f)
        return out

    def popups(self, hwnd: int) -> list[int]:
        """Menus déroulants et boîtes de dialogue ouverts par cette fenêtre."""
        pid = self.info(hwnd).pid
        out = []
        for h in self._hwnds():
            if h == hwnd or not self.u.IsWindowVisible(h) or self._cachee(h):
                continue
            i = self.info(h)
            g, t, d, b = self.rect(h)
            if d - g > 8 and b - t > 8 and i.classe != "tooltips_class32" and (
                    (i.classe == "#32768" and i.pid == pid) or self.u.GetWindow(h, 4) == hwnd):
                out.append(h)
        return out

    def existe(self, h: int) -> bool:
        return bool(self.u.IsWindow(h) and self.u.IsWindowVisible(h))

    def bloquee(self, h: int) -> bool:                          # une boîte de dialogue attend une réponse
        return not self.u.IsWindowEnabled(h)

    def etat(self, h: int) -> str:
        return "reduite" if self.u.IsIconic(h) else "agrandie" if self.u.IsZoomed(h) else "normale"

    def encadree(self, h: int) -> bool:
        """A-t-elle sa barre de titre ? (Un logiciel l'enlève pour passer en plein écran.)"""
        return self.u.GetWindowLongW(h, -16) & 0xC00000 == 0xC00000

    def montrer(self, h: int, comment: str) -> None:
        self.u.ShowWindowAsync(h, {"agrandir": 3, "reduire": 6, "restaurer": 9}[comment])

    def fermer(self, h: int) -> bool:
        return bool(self.u.PostMessageW(h, 0x10, 0, 0))         # WM_CLOSE : le logiciel peut demander d'enregistrer

    def rect(self, h: int) -> tuple[int, int, int, int]:
        """Le cadre visible (sans l'ombre invisible que Windows ajoute autour)."""
        r = self.wt.RECT()
        if self.dwm.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
            self.u.GetWindowRect(h, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def placer(self, h: int, cadre: tuple) -> None:
        for _ in range(2):                                      # deux fois : la taille change en passant d'un écran à l'autre
            r = self.wt.RECT()
            self.u.GetWindowRect(h, ctypes.byref(r))
            v = self.rect(h)
            g, t = cadre[0] - (v[0] - r.left), cadre[1] - (v[1] - r.top)
            d, b = cadre[2] + (r.right - v[2]), cadre[3] + (r.bottom - v[3])
            self.u.SetWindowPos(h, 0, g, t, d - g, b - t, 0x4 | 0x10 | 0x4000)      # ni ordre, ni activation, ni attente
            time.sleep(0.05)

    def activer(self, h: int) -> bool:
        """Met la fenêtre devant et vérifie : Windows le refuse souvent à un programme resté en arrière-plan."""
        u = self.u
        if u.IsIconic(h):
            u.ShowWindowAsync(h, 9)
            self._attendre(lambda: not u.IsIconic(h), 0.6)
        devant = lambda: u.GetForegroundWindow() == h
        if devant():
            return True
        u.SetForegroundWindow(h)
        if self._attendre(devant, 0.15):
            return True
        autre, moi = u.GetForegroundWindow(), self.k.GetCurrentThreadId()
        fil = u.GetWindowThreadProcessId(autre, None) if autre else 0
        lie = bool(fil and fil != moi and u.AttachThreadInput(moi, fil, True))
        try:
            u.BringWindowToTop(h)
            u.SetForegroundWindow(h)
        finally:
            if lie:
                u.AttachThreadInput(moi, fil, False)
        if self._attendre(devant, 0.15):
            return True
        self._envoyer([_touche(0x12)])                          # Alt enfoncé : Windows accepte alors le changement
        try:
            u.SetForegroundWindow(h)
        finally:
            self._envoyer([_touche(0x12, 0, 2)])
        return self._attendre(devant, 0.4)

    @staticmethod
    def _attendre(vrai, delai: float) -> bool:
        fin = time.monotonic() + delai
        while True:
            if vrai():
                return True
            if time.monotonic() >= fin:
                return False
            time.sleep(0.02)

    def protegee(self, pid: int) -> bool:
        """Programme lancé en administrateur : Windows bloque nos touches et nos clics (sauf si Jarvis l'est aussi)."""
        try:
            if ctypes.windll.shell32.IsUserAnAdmin():
                return False
            p = self.k.OpenProcess(0x1000, False, pid)
            if not p:
                return ctypes.get_last_error() == 5
            jeton = self.wt.HANDLE()
            ok = self.a.OpenProcessToken(p, 8, ctypes.byref(jeton))
            err = ctypes.get_last_error()
            if ok:
                self.k.CloseHandle(jeton)
            self.k.CloseHandle(p)
            return not ok and err == 5
        except Exception:
            return False

    # --- écrans et bureaux virtuels
    def moniteurs(self) -> list[dict]:
        """Chaque écran, de gauche à droite : {id, ecran, utile} (utile = sans la barre des tâches)."""
        wt = self.wt

        class INFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]
        out = []

        def voir(m, _dc, _r, _l):
            i = INFO(cbSize=ctypes.sizeof(INFO))
            if self.u.GetMonitorInfoW(m, ctypes.byref(i)):
                q = lambda r: (r.left, r.top, r.right, r.bottom)
                out.append({"id": int(m), "ecran": q(i.rcMonitor), "utile": q(i.rcWork)})
            return True
        self.u.EnumDisplayMonitors(None, None, self.ENUMMON(voir), 0)
        return sorted(out, key=lambda m: m["ecran"][:2])

    def moniteur_de(self, h: int) -> dict:
        m = self.u.MonitorFromWindow(h, 2)
        tous = self.moniteurs()
        return next((x for x in tous if x["id"] == int(m or 0)), tous[0])

    def echelle(self, h: int) -> float:
        try:
            self.u.GetDpiForWindow.argtypes = [self.wt.HWND]
            return max(1.0, self.u.GetDpiForWindow(h) / 96)
        except Exception:
            return 1.0

    def bureau_virtuel(self) -> tuple[int, int] | None:
        """(numéro, nombre) du bureau virtuel affiché, lu dans le registre ; None si Windows ne le dit pas."""
        try:
            import winreg
            base = r"Software\Microsoft\Windows\CurrentVersion\Explorer\VirtualDesktops"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as c:
                ids = winreg.QueryValueEx(c, "VirtualDesktopIDs")[0]
                courant = winreg.QueryValueEx(c, "CurrentVirtualDesktop")[0]
            tous = [ids[i:i + 16] for i in range(0, len(ids), 16)]
            return tous.index(courant) + 1, len(tous)
        except Exception:
            return None

    # --- clavier, souris, presse-papiers
    def _envoyer(self, entrees: list[ENTREE]) -> int:
        if not entrees:
            return 0
        tab = (ENTREE * len(entrees))(*entrees)
        return int(self.u.SendInput(len(entrees), tab, ctypes.sizeof(ENTREE)))

    def appuyer(self, combo: str, fois: int = 1) -> bool:
        e = entrees_touches(touches(combo))
        ok = True
        for i in range(max(1, min(int(fois), 50))):
            if i:
                time.sleep(0.03)
            ok = self._envoyer(e) == len(e) and ok
        return ok

    def touche_de(self, c: str) -> list[int]:
        """Les touches qui donnent ce signe sur le clavier de la fenêtre active (Maj, Ctrl, Alt compris) ; [0] : aucune."""
        fil = self.u.GetWindowThreadProcessId(self.u.GetForegroundWindow(), None)
        v = self.u.VkKeyScanExW(c, self.u.GetKeyboardLayout(fil))
        if v == -1:
            return [0]
        return [m for bit, m in ((1, 0x10), (2, 0x11), (4, 0x12)) if v >> 8 & bit] + [v & 0xFF]

    def ecrire(self, texte: str) -> bool:
        e = entrees_texte(texte)
        ok = True
        for i in range(0, len(e), 80):                          # par paquets : certains logiciels en perdent sinon
            ok = self._envoyer(e[i:i + 80]) == len(e[i:i + 80]) and ok
            time.sleep(0.008)
        return ok

    def pointeur(self, ou: tuple | None = None) -> tuple[int, int]:
        if ou is not None:
            self.u.SetCursorPos(int(ou[0]), int(ou[1]))
        p = self.wt.POINT()
        self.u.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def fenetre_au_point(self, x: int, y: int) -> int:
        h = self.u.WindowFromPoint(self.wt.POINT(int(x), int(y)))
        return int(self.u.GetAncestor(h, 2) or 0) if h else 0

    def clic(self, x: int, y: int, bouton: str = "gauche", double: bool = False) -> bool:
        px, py = self.pointeur((x, y))
        if abs(px - x) > 2 or abs(py - y) > 2:                  # souris tenue par un autre programme
            return False
        time.sleep(0.03)                                        # le temps que l'élément se sache survolé
        droit = (bouton == "droit") != bool(self.u.GetSystemMetrics(23))          # boutons inversés dans Windows
        bas, haut = (8, 16) if droit else (2, 4)
        e = [_souris(bas), _souris(haut)] * (2 if double else 1)
        return self._envoyer(e) == len(e)

    def molette(self, delta: int) -> bool:
        return self._envoyer([_souris(0x800, delta)]) == 1

    def presse_papiers(self) -> tuple[int, bool]:
        """(numéro de version, il y a quelque chose) : le numéro change à chaque copie réelle."""
        return int(self.u.GetClipboardSequenceNumber()), self.u.CountClipboardFormats() > 0

    def dans_un_texte(self) -> bool:
        """Le curseur est-il dans une zone d'écriture (et non sur des fichiers ou des messages) ?"""
        try:
            from . import cartes_applis
            ui = cartes_applis._ui_fil()
            return ui.noms.get(ui.uia.GetFocusedElement().CurrentControlType, "") in ("Edit", "Document")
        except Exception:
            return False


def _creer():
    if not WIN:
        return None
    try:                                # avant tout autre appel à l'écran : Windows ne l'accepte plus ensuite (150 %, deux écrans)
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    try:
        return Windows()
    except Exception as e:
        print(f"[bureau] {type(e).__name__}: {e}")
        return None


_com: list = []                     # maintien du mode libre : gardé toute la vie du programme


def com_fil() -> None:
    """COM en mode libre (MTA) pour le fil qui appelle. Au premier import, comtypes met sinon ce fil en « appartement »,
    avec une fenêtre cachée que personne ne sert : les messages envoyés à toutes les fenêtres (setx, réglages) l'attendent."""
    if "comtypes" not in sys.modules and not hasattr(sys, "coinit_flags"):
        sys.coinit_flags = 0
        try:
            import comtypes
        finally:
            vars(sys).pop("coinit_flags", None)
    import comtypes
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except OSError:
        pass                        # fil déjà prêt, d'une autre façon
    if not _com:                    # un élément lu dans un fil terminé reste utilisable (« 12 » dit dans la demande d'après)
        try:
            garde = ctypes.c_void_p()
            ctypes.WinDLL("ole32").CoIncrementMTAUsage(ctypes.byref(garde))
            _com.append(garde)
        except (OSError, AttributeError):
            pass


ecran = _creer()                    # remplacé par un faux dans les essais


# --------------------------------------------------------------------------- choix de la fenêtre
def _assistant() -> str:
    try:
        from .tools.registry import runtime
        return fold((runtime.config.get("assistant") or {}).get("nom") or "jarvis")
    except Exception:
        return "jarvis"


def est_jarvis(f: Fenetre) -> bool:
    """Une fenêtre à lui (forme, tableau de bord, aperçu, console) : jamais la cible d'un geste."""
    if f.pid == os.getpid():
        return True
    t = fold(f.titre)
    if not re.match(rf"(?:jarvis|{re.escape(_assistant())})\b", t):
        return False
    if f.exe in NAVIGATEURS:                                    # fenêtre d'application sans barre : pas « … - Google Chrome »
        return not re.search(r"\W(?:google chrome|microsoft\W+edge|mozilla firefox|brave|opera|vivaldi)$", t)
    return f.exe in ("python", "pythonw", "msedgewebview2", "cmd", "conhost", "windowsterminal", "")


def ouvertes() -> list[Fenetre]:
    return [f for f in ecran.liste() if not est_jarvis(f)] if ecran is not None else []


def cible(touche: bool = False) -> Fenetre | None:
    """La fenêtre sur laquelle JB travaille : celle de devant, ou la première derrière celles de Jarvis.
    touche=True : le menu Démarrer ou une recherche Windows ouverts devant reçoivent aussi les touches."""
    if ecran is None:
        return None
    f = ecran.avant()
    if f and not est_jarvis(f) and (f.classe not in SHELL or (touche and f.classe not in BUREAU_VIDE)):
        return f
    return next((w for w in ouvertes() if not w.reduite), None)


def nom(f: Fenetre) -> str:
    """Nom court à dire : « Chrome », « Word », sinon la fin du titre."""
    if f.exe in NOMS:
        return NOMS[f.exe]
    bouts = [b for b in SEP.split(f.titre) if b.strip()]
    return ((bouts[-1] if bouts else "") or f.exe or "la fenêtre")[:40]


def titre_court(f: Fenetre) -> str:
    """Le titre de la page ou du document, sans le nom du logiciel."""
    bouts = [b for b in SEP.split(f.titre) if b.strip()]
    return (bouts[0] if bouts else "")[:45]


def chercher(dit: str, sur: bool = False) -> Fenetre | None:
    """La fenêtre ouverte dont on dit le nom (logiciel, puis document). sur=True : nom du logiciel ou titre entier
    seulement (ordre direct : pas de rapprochement au milieu d'un titre)."""
    q = re.sub(r"^(?:(?:la fenetre|le logiciel|l'appli(?:cation)?|le programme) (?:de |d')?)?(?:le |la |les |l'|mon |ma |mes )?", "",
               fold(dit)).strip(" .!?")
    if len(q) < 2:
        return None
    fens = ouvertes()

    def noms(f):
        return {fold(nom(f)).removeprefix("l'").removeprefix("le "), f.exe} - {""}

    def bouts(f):
        return {fold(b) for b in SEP.split(f.titre) if b.strip()}
    for test in (lambda f: q in noms(f), lambda f: q in bouts(f) or q == fold(f.titre)):
        for f in fens:
            if test(f):
                return f
    if len(q) >= 4:
        for f in fens:                                          # « bloc notes », « google chrome », « explorateur de fichiers »
            for n in noms(f) | bouts(f):
                a, b = re.sub(r"\W+", "", q), re.sub(r"\W+", "", n)
                if a == b or (len(b) >= 4 and (a.startswith(b) or a.endswith(b)) and len(b) / len(a) >= 0.4):
                    return f
    if not sur:
        for f in fens:
            if q in fold(f.titre):
                return f
    return None


def viser(f: Fenetre) -> str:
    """Met la fenêtre devant pour qu'elle reçoive touches et clics. '' si c'est bon, sinon la raison."""
    if ecran.protegee(f.pid):
        return f"{nom(f)} tourne en administrateur, Windows m'empêche d'y agir."
    a = ecran.avant()
    if a and a.hwnd == f.hwnd:
        return ""
    return "" if ecran.activer(f.hwnd) else f"Windows n'a pas voulu mettre {nom(f)} devant."


def attendre(vrai, delai: float = 0.8, pas: float = 0.04) -> bool:
    fin = time.monotonic() + delai
    while True:
        if vrai():
            return True
        if time.monotonic() >= fin:
            return False
        time.sleep(pas)


def fermer_propre(f: Fenetre, delai: float = 3.0) -> str:
    """Demande à la fenêtre de se fermer et regarde : 'fermee', 'question' (elle attend une réponse), 'ouverte'."""
    avant = set(ecran.popups(f.hwnd))
    if not ecran.fermer(f.hwnd):
        return "ouverte"
    question = lambda: ecran.bloquee(f.hwnd) or bool(set(ecran.popups(f.hwnd)) - avant)
    attendre(lambda: not ecran.existe(f.hwnd) or question(), delai)
    if not ecran.existe(f.hwnd):
        return "fermee"
    return "question" if question() else "ouverte"
