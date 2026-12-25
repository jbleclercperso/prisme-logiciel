"""L'encadré d'aperçu (artefacts) : une fenêtre SANS BORD ni barre de titre, toujours devant, qui ne prend pas
le clavier, posée juste au-dessus de la bulle de Jarvis et à la hauteur de ce qu'elle montre.

Processus à part (pywebview a besoin de son propre fil principal) :
    python -m jarvis.apercu <adresse de la page>
La page (artefacts.html) dit sa hauteur à chaque résultat ; on demande alors au serveur de Jarvis où se poser
(/place : au-dessus de la bulle, là où elle est), puis on se redimensionne. La croix cache l'encadré ; il revient
tout seul au résultat suivant."""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse


PLACE_JB = Path(__file__).resolve().parent.parent / "data" / "apercu_place.json"


def place_jb() -> dict | None:
    """La place et la taille choisies par JB à la souris (barre du haut : déplacer ; coin bas-droit : agrandir ou
    réduire). Tant qu'elle existe, l'encadré ne se replace plus tout seul ; double-clic sur la barre : retour auto."""
    try:
        p = json.loads(PLACE_JB.read_text(encoding="utf-8"))
        return {k: int(p[k]) for k in ("x", "y", "w", "h")} if p.get("w", 0) >= 200 and p.get("h", 0) >= 100 else None
    except Exception:
        return None


def main(url: str, avant: int = 0) -> None:
    import webview

    q = urlparse(url)
    base, token = f"{q.scheme}://{q.netloc}", parse_qs(q.query).get("t", [""])[0]
    etat = {"jb": place_jb(), "h": 300.0}

    def place(h: float) -> dict:
        with urllib.request.urlopen(f"{base}/place?t={token}&h={int(h)}", timeout=3) as r:
            return json.loads(r.read().decode("utf-8"))

    class Api:
        def taille(self, h):                    # h : hauteur du contenu, en pixels CSS
            etat["h"] = float(h)
            if etat["jb"]:                      # JB a choisi sa place et sa taille : on n'y touche plus
                if not etat.get("posee"):       # une fois, dans les mêmes unités que /place (pixels logiques) :
                    etat["posee"] = True        # create_window les lit autrement sur un écran à 150 %
                    try:
                        win.resize(etat["jb"]["w"], etat["jb"]["h"])
                        win.move(etat["jb"]["x"], etat["jb"]["y"])
                    except Exception as e:
                        print(f"[apercu] place : {type(e).__name__}: {e}")
                return
            try:
                p = place(float(h))
                win.resize(int(p["w"]), int(p["h"]))
                win.move(int(p["x"]), int(p["y"]))
            except Exception as e:
                print(f"[apercu] {type(e).__name__}: {e}")

        def redim(self, w, h):                  # coin bas-droit tiré à la souris (pixels CSS)
            try:
                win.resize(max(260, int(w)), max(120, int(h)))
            except Exception as e:
                print(f"[apercu] taille : {type(e).__name__}: {e}")

        def figer(self, x, y, w, h):            # fin du geste : la place de JB est gardée, même après redémarrage
            try:
                etat["jb"] = {"x": int(x), "y": int(y), "w": max(260, int(w)), "h": max(120, int(h))}
                etat["posee"] = True
                PLACE_JB.write_text(json.dumps(etat["jb"]), encoding="utf-8")
            except Exception as e:
                print(f"[apercu] place : {type(e).__name__}: {e}")

        def auto(self):                         # double-clic sur la barre : l'encadré se replace de nouveau tout seul
            etat["jb"], etat["posee"] = None, False
            try:
                PLACE_JB.unlink()
            except Exception:
                pass
            self.taille(etat["h"])

        def montrer(self):
            win.show()

        def fermer(self):
            win.hide()

        def clavier(self, oui):                 # zone de texte du panneau Studio : le clavier, le temps de la saisie
            try:
                import ctypes
                user = ctypes.windll.user32
                hwnd = int(str(win.native.Handle.ToInt64()))
                user.GetWindowLongPtrW.restype = ctypes.c_ssize_t
                user.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
                ex = user.GetWindowLongPtrW(ctypes.c_void_p(hwnd), -20)
                user.SetWindowLongPtrW(hwnd, -20, (ex & ~0x08000000) if oui else (ex | 0x08000000))
                if oui:
                    user.SetForegroundWindow(ctypes.c_void_p(hwnd))
            except Exception as e:
                print(f"[apercu] clavier : {type(e).__name__}: {e}")

    p = etat["jb"] or place(300)
    win = webview.create_window("Jarvis · Aperçu", url, js_api=Api(), width=int(p["w"]), height=int(p["h"]),
                                x=int(p["x"]), y=int(p["y"]), frameless=True, on_top=True, focus=False,
                                resizable=False, easy_drag=False, shadow=True, background_color="#0d0f16")
    def arrondir() -> None:            # coins arrondis de Windows 11, comme les autres encadrés du système
        try:
            import ctypes
            hwnd = int(str(win.native.Handle.ToInt64()))
            pref = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
            user = ctypes.windll.user32
            user.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            user.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
            ex = user.GetWindowLongPtrW(ctypes.c_void_p(hwnd), -20)
            user.SetWindowLongPtrW(hwnd, -20, (ex | 0x80 | 0x08000000) & ~0x40000)  # pas dans la barre des tâches
            if avant:                       # la main revient tout de suite à ce que JB faisait
                user.SetForegroundWindow(ctypes.c_void_p(avant))
        except Exception as e:
            print(f"[apercu] habillage : {type(e).__name__}: {e}")

    win.events.shown += arrondir
    webview.start(private_mode=False)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 0)
