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
from urllib.parse import parse_qs, urlparse


def main(url: str, avant: int = 0) -> None:
    import webview

    q = urlparse(url)
    base, token = f"{q.scheme}://{q.netloc}", parse_qs(q.query).get("t", [""])[0]

    def place(h: float) -> dict:
        with urllib.request.urlopen(f"{base}/place?t={token}&h={int(h)}", timeout=3) as r:
            return json.loads(r.read().decode("utf-8"))

    class Api:
        def taille(self, h):                    # h : hauteur du contenu, en pixels CSS
            try:
                p = place(float(h))
                win.resize(int(p["w"]), int(p["h"]))
                win.move(int(p["x"]), int(p["y"]))
            except Exception as e:
                print(f"[apercu] {type(e).__name__}: {e}")

        def montrer(self):
            win.show()

        def fermer(self):
            win.hide()

    p = place(300)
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
