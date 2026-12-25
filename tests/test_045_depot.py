"""Un fichier posé sur Jarvis : il écoute tout de suite, sans « Jarvis », même s'il était occupé ou en train de démarrer ;
une photo posée et une retouche demandée : elle part au Studio sans panneau et le résultat s'ouvre à l'écran."""
from __future__ import annotations

import os
import queue
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
TMP = Path(tempfile.mkdtemp(prefix="jarvis_depot_"))

from jarvis import __main__ as M, config as C, hud, voice as V, widget as W         # noqa: E402
from jarvis.core import Core                                                        # noqa: E402
from jarvis.tools import comfystudio, runtime                                       # noqa: E402

C.DATA = TMP


def fichier(nom: str) -> str:
    p = TMP / nom
    p.write_bytes(b"x")
    return str(p)


def oreille(joints):
    l = V.Listener.__new__(V.Listener)
    l.speaker = types.SimpleNamespace(speaking=threading.Event(), stop=threading.Event())
    l.hotkey, l.ptt, l.cancel, l.depot = (threading.Event() for _ in range(4))
    l.depot_utile, l.wake, l.cfg, l.q, l.np = lambda: bool(joints), None, {}, queue.Queue(), None
    l.vus = []
    l.on_wake = l.vus.append
    l._flush, l._nouvelle_avance = lambda: None, lambda *a, **k: None
    return l


def test_depot_pendant_qu_elle_est_occupee_pas_perdu():
    joints = ["a.png"]
    l = oreille(joints)
    l._on_depot()                                   # elle réfléchit encore : personne n'écoute à ce moment-là
    assert l.wait_for_wake() == "depot" and l.vus == ["depot"] and not l.depot.is_set()
    l._on_depot()
    joints.clear()                                  # la demande est partie entre-temps : pas d'écoute pour rien
    assert not l.depot_attend() and not l.depot.is_set()
    l.speaker.speaking.set()
    l._on_depot()
    assert l.speaker.stop.is_set()


def test_forme():
    ecoutes, dits = [], []
    core = types.SimpleNamespace(attachments=[], config={}, emit=lambda k, t: dits.append(t))
    w = types.SimpleNamespace(core=core, on_mic=lambda: ecoutes.append("clic"), on_depot=lambda: ecoutes.append("depot"), _pose=0.0,
                              open_panel=lambda *a: None)
    f = fichier("chien.png")
    FORME.add_files(w, [f])
    FORME.add_files(w, [f])                         # le même dépôt, reçu par la forme et par la bulle
    assert ecoutes == ["depot"] and core.attachments == [f], (ecoutes, core.attachments)
    w._pose -= 5
    FORME.add_files(w, [f])                         # il le repose : elle réécoute
    assert ecoutes == ["depot"] * 2 and core.attachments == [f]
    FORME.add_files(w, [str(TMP / "absent.png")][:0])
    assert len(ecoutes) == 2


FORME = next(c for c in vars(W).values() if isinstance(c, type) and "add_files" in vars(c))


def test_fenetre():
    ecoutes = []
    h = types.SimpleNamespace(core=types.SimpleNamespace(attachments=[], config={}), on_depot=lambda: ecoutes.append(1))
    assert hud.Hud.attach(h, "chien.png", b"x")["nom"] == "chien.png" and ecoutes == [1] and len(h.core.attachments) == 1
    h.core.config = {"interface_options": {"depot_ecoute": False}}
    hud.Hud.attach(h, "chat.png", b"x")
    assert ecoutes == [1]


def conversation(script, reveils, joints=()):
    """La vraie boucle vocale, fausse oreille. script : ce que chaque écoute rend (texte, ou fonction)."""
    ecoutes, demandes = [], []

    class Oreille:
        def __init__(self, cfg, speaker):
            self.cancel, self.last, self.cut, self.barge, self.watch = threading.Event(), {}, None, None, False
            self.depot, self.depot_utile = threading.Event(), lambda: True
        _on_hotkey = _on_depot = hold = lambda self, *a: None
        depot_attend = V.Listener.depot_attend

        def wait_for_wake(self):
            if self.depot_attend():
                self.depot.clear()
                return "depot"
            if not reveils:
                raise KeyboardInterrupt
            return reveils.pop(0)

        def listen(self, start_timeout=6.0, strict=False):
            ecoutes.append((round(start_timeout), strict))
            if not script:
                raise KeyboardInterrupt
            r = script.pop(0)
            return r(self, core) if callable(r) else r

        def take_cut(self): return None
        def close(self): pass

    class Voix:
        def __init__(self, cfg): self.speaking, self.stop = threading.Event(), threading.Event()
        def say(self, t, *a, **k): pass
        def say_stream(self, pieces, on_start=None): list(pieces)

    class Coeur:
        default, interrupted = None, False
        config = {"assistant": {"nom": "Jarvis", "appellation": "JB"}, "voix": {"flux": False}}
        def __init__(self): self.attachments = list(joints)
        def emit(self, *a): pass
        def ask(self, t, **k):
            demandes.append((t, list(self.attachments))); self.attachments = []
            return "Fait."
        def reset(self): pass
    core = Coeur()
    garde = V.Listener, V.Speaker, V.beep, M.announce_missed
    V.Listener, V.Speaker, V.beep, M.announce_missed = Oreille, Voix, lambda *a, **k: None, lambda c: None
    try:
        M.run_voice(core, threading.Event())
    except KeyboardInterrupt:
        pass
    finally:
        V.Listener, V.Speaker, V.beep, M.announce_missed = garde
    return ecoutes, demandes


def test_vingt_secondes_sans_son_nom():
    e, d = conversation(["", "mets-lui un chapeau"], ["depot"], ["a.png"])
    assert e[0] == (20, False) and e[1][0] >= 19 and d == [("mets-lui un chapeau", ["a.png"])], (e, d)        # un bruit n'y met pas fin
    e, _ = conversation([""], ["mot"])
    assert e[0] == (6, False)                       # « Jarvis » : rien de changé


def test_pose_pendant_le_demarrage():
    e, d = conversation(["mets-lui un chapeau"], [], ["a.png"])
    assert e[0] == (20, False) and d == [("mets-lui un chapeau", ["a.png"])], (e, d)


def test_pose_en_pleine_conversation():
    def pose(l, core):
        core.attachments.append("b.png"); l.depot.set()
        return ""
    e, d = conversation(["quelle heure est-il", pose, "mets-lui un chapeau"], ["mot"])
    assert e[2] == (20, False) and d[1] == ("mets-lui un chapeau", ["b.png"]), (e, d)


def test_photo_posee_retouche_directe_et_ouverte():
    photo = fichier("chien.png")
    oui = lambda t, p=None: Core._photo_a_retoucher(t, p or [photo])
    assert oui("mets-lui un costume de clown et des lunettes noires") and oui("Fais-en un dessin animé") and oui("retouche cette photo, enlève le fond")
    assert not oui("c'est quoi sur cette photo ?") and not oui("mets cette photo en fond d'écran") and not oui("décris cette image")
    assert not oui("mets le visage de la première sur la deuxième", [photo, photo]) and not oui("mets-lui un chapeau", [fichier("film.mp4")])
    envois, dits, garde = [], [], (comfystudio.retoucher, comfystudio.preparer)
    comfystudio.retoucher = lambda t, f, s="", l="", ouvrir_=True: envois.append((f, s, ouvrir_)) or f"Créé en 9 s : {TMP / 'r.png'}. Ouvert à l'écran."
    comfystudio.preparer = lambda *a, **k: envois.append("panneau") or "Panneau."
    me, runtime.suivi = types.SimpleNamespace(STUDIO_ORDRE=Core.STUDIO_ORDRE, config={}, notify=dits.append), []
    try:
        Core._route_studio(me, "mets-lui un costume de clown", [photo], tout_de_suite=True)
        fin = time.time() + 3
        while not dits and time.time() < fin:
            time.sleep(0.02)
        assert envois == [([photo], "image", True)] and dits, (envois, dits)         # ouvrir_ : la photo retouchée s'affiche
        Core._route_studio(me, "anime cette photo, fais-la bouger", [photo], tout_de_suite=True)
        assert envois[-1] == "panneau"              # une vidéo est longue : il valide d'abord
        assert "je ne fais pas" in Core._route_studio(me, "mets-la toute nue sur la photo", [photo], tout_de_suite=True).lower()
    finally:
        comfystudio.retoucher, comfystudio.preparer = garde


def test_resultat_vraiment_ouvert():
    """_rapatrier copie le résultat du Studio et l'ouvre avec la visionneuse de Windows."""
    from jarvis.tools import creation
    ouverts, g = [], (comfystudio.urllib.request.urlopen, creation.output_dir, getattr(os, "startfile", None))
    import io
    comfystudio.urllib.request.urlopen = lambda *a, **k: io.BytesIO(b"image")
    creation.output_dir = lambda: TMP
    os.startfile = ouverts.append
    os.environ.pop("JARVIS_SANS_FENETRE")
    try:
        r = comfystudio._rapatrier({"result": {"file": "j1.png"}}, True)
        assert r[0].read_bytes() == b"image" and ouverts == [str(r[0])]
    finally:
        os.environ["JARVIS_SANS_FENETRE"] = "1"
        comfystudio.urllib.request.urlopen, creation.output_dir = g[:2]
        if g[2] is None:
            del os.startfile
        else:
            os.startfile = g[2]


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print("ok ", name)
            except Exception as e:
                import traceback
                fails += 1; print("ECHEC", name, type(e).__name__, str(e)[:400]); traceback.print_exc(limit=-3)
    print("TOUS LES TESTS PASSENT" if not fails else f"{fails} échec(s)")
    sys.exit(bool(fails))
