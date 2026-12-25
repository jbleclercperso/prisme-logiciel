"""0.45 : mise à jour sans risque (copie de secours, ajouts du PC gardés, retour à la version d'avant)."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jarvis import direct, maj, tools                                    # noqa: E402
from jarvis.config import DEFAULTS                                       # noqa: E402

A, B = "a" * 40, "b" * 40


def test_fichiers_windows():
    for nom in ("Jarvis-Installer.bat", "Revenir-en-arriere.bat"):
        b = (ROOT / nom).read_bytes()
        assert b"#PS#" in b and all(c < 128 for c in b) and b.count(b"\n") == b.count(b"\r\n"), nom
    # cmd relit le fichier .bat à la même position après PowerShell, alors que l'installateur vient de se remplacer :
    # l'en-tête ne doit jamais changer d'un octet
    import hashlib
    tete = (ROOT / "Jarvis-Installer.bat").read_bytes().split(b"#PS#")[0]
    assert hashlib.sha1(tete).hexdigest() == "b1deae730dab90ab5c0d3bbc58014d2059c0be88", "l'en-tête de l'installateur a changé"
    code = (ROOT / "Jarvis-Installer.bat").read_text()
    assert "/MIR" not in code.replace("/E et pas /MIR", ""), "l'installateur effacerait ce qui a été ajouté sur le PC"
    assert code.index("La copie de secours a echoue") < code.index("robocopy $source $dossier")


def test_version_validee_et_refusee():
    demandes = []

    class R:
        def __init__(self, t): self.t = t
        def read(self, n): return self.t
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def ouvrir(pages):
        def f(url, timeout=0):
            demandes.append(url.rsplit("/", 1)[1])
            r = pages[demandes[-1]]
            if isinstance(r, Exception): raise r
            return R(r)
        return f
    import urllib.error
    import urllib.request
    absent = urllib.error.HTTPError("u", 404, "absent", {}, None)
    garde = urllib.request.urlopen
    try:
        urllib.request.urlopen = ouvrir({"VERSION-VALIDEE": f"{B} 0.45.0\n".encode(), "STABLE": f"{A} 0.44.0".encode()})
        assert maj.validee() == (B, "0.45.0") and demandes == ["VERSION-VALIDEE"]
        demandes.clear()
        urllib.request.urlopen = ouvrir({"VERSION-VALIDEE": absent, "STABLE": f"{A} 0.44.0".encode()})
        assert maj.validee() == (A, "0.44.0") and len(demandes) == 2
        demandes.clear()
        urllib.request.urlopen = ouvrir({"VERSION-VALIDEE": OSError("pas de réseau"), "STABLE": b""})
        assert maj.validee() == ("", "") and len(demandes) == 1
    finally:
        urllib.request.urlopen = garde


def test_retour():
    with tempfile.TemporaryDirectory() as t:
        garde = maj.SAUVEGARDES, maj.MARQUE, maj.REFUSEE
        maj.SAUVEGARDES, maj.MARQUE, maj.REFUSEE = Path(t) / "sauvegardes", Path(t) / "m.txt", Path(t) / "r.txt"
        try:
            assert maj.precedente() == "" and maj.refusee() == ""
            maj.MARQUE.write_text(f"{B} {maj.__version__}")
            for nom, v, c in (("2026-12-20_10-00-00_0.43.0", "0.43.0", A), ("2026-12-25_10-00-00_0.44.0", "0.44.0", A),
                              (f"2026-12-26_10-00-00_{maj.__version__}", maj.__version__, B),
                              ("2026-12-27_10-00-00_0.46.0_avant-retour", "0.46.0", A), ("mes affaires", "9.9.9", A)):
                d = maj.SAUVEGARDES / nom
                (d / "jarvis").mkdir(parents=True); (d / "data").mkdir()
                (d / "jarvis" / "__init__.py").write_text(f'__version__ = "{v}"\n')
                (d / "data" / "version-installee.txt").write_text(f"{c} {v}")
            assert maj.precedente() == "0.44.0"
            assert "0.44.0" in tools.TOOLS["services"].confirm({"action": "version_precedente"})
            assert tools.TOOLS["services"].confirm({"action": "etat"}) == ""
            questions = []
            ancien, tools.runtime.confirm = tools.runtime.confirm, lambda q, d="": questions.append(q) or False
            try:
                assert tools.execute("services", {"action": "version_precedente"}).startswith("Action annulée")
                assert len(questions) == 1
                tools.execute("services", {"action": "version"})
                assert len(questions) == 1                                  # rien d'autre ne demande
            finally:
                tools.runtime.confirm = ancien
        finally:
            maj.SAUVEGARDES, maj.MARQUE, maj.REFUSEE = garde


def test_ordres():
    for p in ("Reviens à la version d'avant", "Jarvis, remets l'ancienne version", "annule la mise à jour", "reviens à l'ancienne version s'il te plaît"):
        o = direct.match(p, DEFAULTS, shortcuts={})
        assert o and o.tool == "services" and o.args == {"action": "version_precedente"}, (p, o)
    for p in ("c'était mieux la version d'avant", "la version précédente du film était mieux", "reviens", "annule"):
        o = direct.match(p, DEFAULTS, shortcuts={})
        assert o is None or o.args != {"action": "version_precedente"}, p


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("ok ", name)
            except Exception as e:
                import traceback
                fails += 1; print("ECHEC", name, type(e).__name__, e); traceback.print_exc()
    print("TOUS LES TESTS PASSENT" if not fails else f"{fails} échec(s)")
    sys.exit(bool(fails))
