"""Essai de l'encadré sur un vrai Windows, appelé par autotest.py : la fenêtre s'ouvre près de la forme sans prendre le
clavier, se déplace par son en-tête, se redimensionne par un coin, s'aimante, s'agrandit au double-clic, se ferme et
revient à sa place ; le document s'enregistre en PDF et en Word. La souris est vraiment déplacée."""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

DOC = ("# Essai de l'encadré\n*Autotest de Jarvis*\n## En bref\nCe document vérifie que la fenêtre se laisse déplacer et redimensionner.\n"
       "## Étapes\n1. **Ouvrir** : la fenêtre arrive sans prendre le clavier.\n2. **Tirer** : elle suit la souris.\n"
       "| Critère | A | B |\n|---|---|---|\n| Prix | 12 € | 15 € |\n\n> À retenir : tout doit rester lisible.")


def t_artefacts() -> str:
    from . import artefacts as A, document_export as E
    from .autotest import Skip, need_win
    need_win()
    try:
        import webview  # noqa: F401
    except ImportError:
        raise Skip("pywebview absent : l'encadré s'ouvre dans une fenêtre d'Edge") from None
    import ctypes
    from .apercu import Cadre
    u, notes, echelle = ctypes.WinDLL("user32"), [], None       # à lui : les autres essais gardent le leur tel quel
    try:                                            # vrais pixels, comme la fenêtre de l'encadré
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        echelle = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        pass
    u.FindWindowW.restype = u.GetForegroundWindow.restype = ctypes.c_void_p

    def attendre(cond, secondes: float, quoi: str):
        fin = time.time() + secondes
        while time.time() < fin:
            v = cond()
            if v:
                return v
            time.sleep(0.1)
        raise AssertionError(quoi)

    def glisser(x0: int, y0: int, x1: int, y1: int) -> None:
        u.SetCursorPos(int(x0), int(y0))
        time.sleep(0.25)
        u.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.35)                            # le temps que la page prévienne la fenêtre
        for i in range(1, 16):
            u.SetCursorPos(int(x0 + (x1 - x0) * i / 15), int(y0 + (y1 - y0) * i / 15))
            time.sleep(0.02)
        time.sleep(0.15)
        u.mouse_event(4, 0, 0, 0, 0)
        time.sleep(0.5)

    def proche(a, b, marge=8) -> bool:
        return all(abs(p - q) <= marge for p, q in zip(a, b))

    garde, dossier = dict(A.memo()), E.DOSSIER
    A.noter(pos=None, doc=None, petit=None)
    try:
        devant = u.GetForegroundWindow()
        t0 = time.time()
        A.montrer("document", "Essai de l'encadré", {"md": DOC, "type": "tutoriel", "vivant": False}, ident="autotest-doc")
        A._fenetre(essai=True)
        hwnd = attendre(lambda: u.FindWindowW(None, "Jarvis · Aperçu"), 40, "fenêtre « Jarvis · Aperçu » introuvable")
        c = Cadre(hwnd)
        attendre(lambda: c.visible() and A.visible(), 40, f"la page ne s'est pas annoncée : {A._etat['page']}")
        notes.append(f"ouverte en {time.time() - t0:.1f} s")
        time.sleep(1.0)
        r = c.rect()
        e = c.ecrans()[0]["utile"]
        k = c.echelle()
        assert r[2] - r[0] >= 480 * k and r[3] - r[1] >= 300 * k, f"trop petite pour une page à lire : {r}"
        assert e[0] <= r[0] and r[2] <= e[2] and e[1] <= r[1] and r[3] <= e[3], f"hors de l'écran : {r} dans {e}"
        notes.append("le clavier reste où il était" if u.GetForegroundWindow() == devant else "ATTENTION : elle a pris le premier plan")
        if os.environ.get("GITHUB_ACTIONS"):        # la vraie fenêtre, déposée avec les autres aperçus
            try:
                from PIL import ImageGrab
                ImageGrab.grab(r, all_screens=True).save(Path(__file__).resolve().parent.parent / "docs" / "apercu" / "windows_artefact.png")
            except Exception as x:
                notes.append(f"capture : {type(x).__name__}")
        # déplacer par l'en-tête
        x, y = r[0] + int(110 * k), r[1] + int(20 * k)
        but = (max(e[0] + 40, r[0] - 160), max(e[1] + 40, r[1] - 60))
        glisser(x, y, x + but[0] - r[0], y + but[1] - r[1])
        r2 = c.rect()
        assert proche(r2[:2], but), f"déplacement : {r} vers {r2}, attendu {but}"
        attendre(lambda: A.memo().get("pos"), 5, "la place choisie n'est pas retenue")
        # redimensionner par le coin en bas à droite
        glisser(r2[2] - 5, r2[3] - 5, r2[2] - 5 - 60, r2[3] - 5 - 90)
        r3 = c.rect()
        assert proche(r3, (r2[0], r2[1], r2[2] - 60, r2[3] - 90)), f"redimensionnement : {r2} vers {r3}"
        attendre(lambda: A.memo().get("doc"), 5, "la taille choisie n'est pas retenue")
        notes.append(f"déplacée puis redimensionnée ({r3[2] - r3[0]}×{r3[3] - r3[1]})")
        # double-clic sur l'en-tête : agrandie, puis rétablie
        for voulu, quoi in ((e, "agrandie"), (r3, "rétablie")):
            q = c.rect()
            u.SetCursorPos(q[0] + int(110 * k), q[1] + int(20 * k))
            time.sleep(0.6)
            for _ in range(2):
                u.mouse_event(2, 0, 0, 0, 0)
                time.sleep(0.05)
                u.mouse_event(4, 0, 0, 0, 0)
                time.sleep(0.09)
            attendre(lambda: proche(c.rect(), voulu), 4, f"double-clic : pas {quoi} ({c.rect()} au lieu de {voulu})")
        notes.append("double-clic : agrandie, rétablie")
        # aimantée au bord gauche, puis reprise à sa taille
        glisser(r3[0] + int(110 * k), r3[1] + int(20 * k), c.ecrans()[0]["tout"][0] + 1, (e[1] + e[3]) // 2)
        moitie = (e[0], e[1], (e[0] + e[2]) // 2, e[3])
        assert proche(c.rect(), moitie), f"aimantation : {c.rect()} au lieu de {moitie}"
        glisser(e[0] + int(110 * k), e[1] + int(20 * k), e[0] + 500, e[1] + 200)
        q = c.rect()
        assert proche((q[2] - q[0], q[3] - q[1]), (r3[2] - r3[0], r3[3] - r3[1])), f"après l'aimantation : {q}"
        notes.append("aimantée à gauche, puis reprise à sa taille")
        # à la voix : fermée, remontrée au même endroit, sans prendre le clavier
        A.commande("fermer")
        attendre(lambda: not c.visible(), 5, "« ferme l'encadré » sans effet")
        A.commande("montrer")
        attendre(c.visible, 5, "« remontre-le » sans effet")
        assert proche(c.rect(), q), f"elle ne revient pas à sa place : {c.rect()} au lieu de {q}"
        notes.append("fermée et remontrée à la voix")
        with tempfile.TemporaryDirectory() as tmp:
            E.DOSSIER = Path(tmp)
            it = A.trouver("autotest-doc")
            for f, tete in (("pdf", b"%PDF"), ("docx", b"PK")):
                s = E.enregistrer(it, f)
                assert s["ok"] and Path(s["chemin"]).suffix == "." + f and Path(s["chemin"]).read_bytes().startswith(tete), f"{f} : {s}"
        notes.append("PDF et Word enregistrés")
    finally:
        E.DOSSIER = dossier
        A.noter(pos=garde.get("pos"), doc=garde.get("doc"), petit=garde.get("petit"))
        A.fermer()
        A._proc["p"] = None
        if echelle:
            u.SetThreadDpiAwarenessContext(ctypes.c_void_p(echelle))
    return ", ".join(notes)


if __name__ == "__main__":
    print(t_artefacts())
    sys.exit(0)
