"""Ouvre une mini-application installée dans sa propre fenêtre (raccourci du Bureau) :
    pythonw -m jarvis.applis_lanceur <nom> [--racine <dossier des applis>]

Fenêtre pywebview normale : titre, redimensionnable, barre de titre sombre, taille et position retenues
(fenetre.json), sa propre icône et son propre bouton dans la barre des tâches (AppUserModelID distinct). Les données
(localStorage de l'appli) vont dans stockage.json, dans son dossier, et nulle part ailleurs. Si l'appli est déjà
ouverte, sa fenêtre revient devant au lieu d'en ouvrir une seconde.
Essais : JARVIS_APPLI_HORS_ECRAN=1 pose la fenêtre 5000 px à gauche de l'écran."""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path


def _args(argv: list[str]) -> tuple[str, str]:
    nom, racine = "", ""
    i = 0
    while i < len(argv):
        if argv[i] == "--racine" and i + 1 < len(argv):
            racine = argv[i + 1].strip('"')
            i += 2
            continue
        nom = nom or argv[i]
        i += 1
    return nom, racine


def _deja_ouverte(titre: str, appid: str) -> bool:
    """Une fenêtre de cette appli existe déjà (même titre, même processus d'appli) : on la ramène devant."""
    try:
        import ctypes
        from ctypes import wintypes
        user = ctypes.windll.user32
        hwnd = user.FindWindowW(None, titre)
        if not hwnd:
            return False
        mutex = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, "Local\\" + appid)
        if not mutex:
            return False                    # une autre fenêtre qui porte le même titre : pas la nôtre
        ctypes.windll.kernel32.CloseHandle(mutex)
        if user.IsIconic(hwnd):
            user.ShowWindow(hwnd, 9)
        user.SetForegroundWindow(wintypes.HWND(hwnd))
        return True
    except Exception:
        return False


def _ecran_ok(x: int, y: int, w: int) -> bool:
    try:
        import ctypes
        from ctypes import wintypes
        pt = wintypes.POINT(int(x + min(w, 200) / 2), int(y + 10))
        return bool(ctypes.windll.user32.MonitorFromPoint(pt, 0))     # MONITOR_DEFAULTTONULL
    except Exception:
        return True


def main(argv: list[str]) -> int:
    nom, racine = _args(argv)
    if racine:
        os.environ["JARVIS_APPLIS_DIR"] = racine
    from jarvis import applis
    d = applis.dossier(nom)
    page = d / "index.html"
    if not nom or not page.exists():
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, f"L'outil « {nom} » est introuvable (supprimé ?).", "Jarvis", 0x30)
        except Exception:
            print(f"outil introuvable : {nom}")
        return 1
    meta = applis._lire_meta(d)
    titre = meta.get("titre") or nom
    appid = meta.get("aumid") or applis.aumid(nom)
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(appid)
        if _deja_ouverte(titre, appid):
            return 0
        _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\" + appid)  # noqa: F841 (gardé ouvert)
    except Exception:
        pass

    try:
        stockage = json.loads((d / "stockage.json").read_text(encoding="utf-8"))
        if not isinstance(stockage, dict):
            stockage = {}
    except (OSError, ValueError):
        stockage = {}
    try:
        geo = json.loads((d / "fenetre.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        geo = {}
    w, h = int(geo.get("w") or 960), int(geo.get("h") or 720)
    x, y = geo.get("x"), geo.get("y")
    if x is not None and not _ecran_ok(int(x), int(y), w):
        x = y = None
    if os.environ.get("JARVIS_APPLI_HORS_ECRAN"):
        x, y = -5000 - w, 100

    import webview
    verrou = threading.Lock()
    dernier = {"n": 0}

    class Api:
        def sauver(self, texte, numero=0):
            """Données de l'appli (son localStorage) → stockage.json, dans SON dossier uniquement."""
            texte = str(texte or "")
            if len(texte.encode("utf-8")) > applis.STOCKAGE_MAX:
                return {"ok": False, "erreur": "données trop volumineuses"}
            try:
                json.loads(texte)
            except ValueError:
                return {"ok": False, "erreur": "données illisibles"}
            with verrou:
                if numero and numero < dernier["n"]:
                    return {"ok": True, "perime": True}     # un envoi plus récent est déjà écrit
                dernier["n"] = numero or dernier["n"]
                applis._ecrire(d / "stockage.json", texte)
            return {"ok": True}

    etat = {"x": x, "y": y, "w": w, "h": h, "max": bool(geo.get("max"))}

    win = webview.create_window(titre, html=applis.preparer(page.read_text(encoding="utf-8"), stockage),
                                js_api=Api(), width=w, height=h, x=x, y=y, resizable=True, min_size=(360, 280),
                                background_color="#0d0f16", text_select=True)

    def bouge(px, py):
        if not etat["max"] and px > -3000:
            etat["x"], etat["y"] = px, py

    def taille(pw, ph):
        if not etat["max"] and pw > 200:
            etat["w"], etat["h"] = pw, ph

    def maxi():
        etat["max"] = True

    def normale():
        etat["max"] = False

    def habiller():
        try:
            import ctypes
            hwnd = int(str(win.native.Handle.ToInt64()))
            sombre = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(sombre), 4)     # barre de titre sombre
            couleur = ctypes.c_int(0x00160F0D)                                                # #0d0f16 (BGR)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(couleur), 4)
            if etat["max"]:
                win.maximize()
        except Exception as e:
            print(f"[appli] habillage : {e}")
        try:                                        # épinglée depuis la barre des tâches : relance l'appli, pas Python
            import pythoncom
            from win32com.propsys import propsys, pscon
            pythoncom.CoInitialize()
            store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
            exe, args = applis.commande(nom)
            texte = lambda v: propsys.PROPVARIANTType(v, pythoncom.VT_LPWSTR)
            store.SetValue(pscon.PKEY_AppUserModel_ID, texte(appid))
            store.SetValue(pscon.PKEY_AppUserModel_RelaunchCommand, texte(f'"{exe}" {args}'))
            store.SetValue(pscon.PKEY_AppUserModel_RelaunchDisplayNameResource, texte(titre))
            if (d / "icone.ico").exists():
                store.SetValue(pscon.PKEY_AppUserModel_RelaunchIconResource, texte(str(d / "icone.ico")))
            store.Commit()
        except Exception as e:
            print(f"[appli] identité de la fenêtre : {e}")

    def fermeture():                                # (pas d'evaluate_js ici : il bloquerait la fermeture)
        if not os.environ.get("JARVIS_APPLI_HORS_ECRAN"):
            try:
                applis._ecrire(d / "fenetre.json", json.dumps(etat))
            except OSError:
                pass

    win.events.moved += bouge
    win.events.resized += taille
    win.events.maximized += maxi
    win.events.restored += normale
    win.events.shown += habiller
    win.events.closing += fermeture
    ico = d / "icone.ico"
    webview.start(icon=str(ico) if ico.exists() else None, private_mode=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
