"""Presse-papiers tenu un instant par un autre programme (vu sur le banc Windows le 25/12) : quelques essais, puis l'erreur."""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis import presse  # noqa: E402


class Occupe(RuntimeError):
    def __str__(self):
        return "Error calling OpenClipboard"


def faux(rates: int, erreur=Occupe):
    boite = {"n": 0, "texte": ""}

    def copy(t):
        boite["n"] += 1
        if boite["n"] <= rates:
            raise erreur()
        boite["texte"] = t
    return types.SimpleNamespace(copy=copy, paste=lambda: boite["texte"], boite=boite)


def avec(clip, fn):
    avant, pause = sys.modules.get("pyperclip"), presse.PAUSE
    sys.modules["pyperclip"], presse.PAUSE = clip, 0.0
    try:
        return fn()
    finally:
        presse.PAUSE = pause
        sys.modules.pop("pyperclip") if avant is None else sys.modules.__setitem__("pyperclip", avant)


def test_occupe_un_instant():
    clip = faux(3)
    assert avec(clip, lambda: (presse.copier("été 5 €"), presse.lire())[1]) == "été 5 €" and clip.boite["n"] == 4


def test_occupe_pour_de_bon_ou_autre_panne():
    for clip, essais in ((faux(99), presse.ESSAIS), (faux(99, lambda: ValueError("autre chose")), 1)):
        try:
            avec(clip, lambda: presse.copier("x"))
        except (Occupe, ValueError):
            assert clip.boite["n"] == essais
        else:
            raise AssertionError("l'échec doit remonter")


if __name__ == "__main__":
    for nom, fn in list(globals().items()):
        if nom.startswith("test_") and callable(fn):
            fn()
            print("ok ", nom)
    print("TOUS LES TESTS PASSENT")
