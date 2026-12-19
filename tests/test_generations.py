"""Barre « Générations du Studio » : calculs, suivi contre un faux Studio (même API), notification de fin."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from faux_studio import FauxStudio  # noqa: E402

from jarvis import generations as g  # noqa: E402


def test_pourcentage_par_segments():
    job = {"status": "running", "nseg": 4, "segDone": 1, "progress": {"value": 10, "max": 20}, "started": 100, "estimate": 80}
    assert abs(g.avancement(job, 120) - 0.375) < 1e-9                       # (1 + 10/20) / 4
    assert round(g.restant(job, 120)) == 33                                 # 20 s pour 37,5 % → reste 33 s
    assert g.avancement({"status": "running", "nseg": 1, "segDone": 1, "progress": {"value": 20, "max": 20}}, 0) == 0.99


def test_pourcentage_par_le_temps_plafonne():
    job = {"status": "running", "nseg": 1, "segDone": 0, "progress": {"value": 0, "max": 0}, "started": 100, "estimate": 40}
    assert abs(g.avancement(job, 110) - 0.25) < 1e-9 and g.restant(job, 110) == 30
    assert g.avancement(job, 1000) == 0.95 and g.restant(job, 1000) == 0
    job["started"] = 100_000_000_000_000                                    # millisecondes acceptées
    assert abs(g.avancement(job, 100_000_000_010) - 0.25) < 1e-9
    assert g.avancement({"status": "running"}, 5) == 0.0                    # rien de connu : 0, sans planter


def test_etats_et_textes():
    assert [g.etat({"status": s}) for s in ("waiting", "queued", "running", "done", "error", "cancelled")] == \
        ["file", "file", "cours", "fini", "erreur", "annule"]
    l = g.ligne({"id": 7, "label": "Voilier", "status": "done", "result": {"file": "a b.mp4", "thumb": "a.jpg", "kind": "video"}},
                "http://127.0.0.1:8190")
    assert l["pct"] == 100 and l["url"] == "http://127.0.0.1:8190/out/a%20b.mp4" and l["vignette"].endswith("/thumb/a.jpg")
    assert g.annonce(l).startswith("Vidéo prête : Voilier")
    assert g.duree(5) == "5 s" and g.duree(80) == "1 min 20" and g.duree(900) == "15 min" and g.duree(3700) == "1 h 01"
    assert g.detail(g.ligne({"status": "queued", "estimate": 90, "label": "x"}, "")) == "en file · ≈ 1 min 30"


def test_suivi_contre_le_faux_studio():
    studio = FauxStudio(vitesse=1.0)
    try:
        suivi = g.Suivi({"generations": {"adresse": studio.adresse}})
        finies = []
        suivi.on_fini.append(finies.append)
        t0 = studio.debut
        suivi._lire = lambda: studio.jobs(suivi.maintenant)
        suivi.maintenant = t0 + 5
        assert suivi.lire() and suivi.actif()
        lignes = suivi.lignes(t0 + 5)
        assert [l["etat"] for l in lignes] == ["cours"] + ["file"] * 5      # toute la file est visible, l'ancien non
        assert lignes[0]["nom"].startswith("Voilier") and 0 < lignes[0]["pct"] < 100 and lignes[0]["restant"] > 0
        assert not finies                                                   # déjà fini avant le lancement : pas d'annonce
        assert suivi.attente(True) == 2.5
        suivi.maintenant = t0 + 50                                          # j1 fini (48 s), j2 en cours
        suivi.lire()
        assert [l["id"] for l in finies] == ["j1"] and finies[0]["url"].endswith("/out/j1.mp4")
        lignes = suivi.lignes(time.time())
        assert lignes[0]["id"] == "j2" and lignes[0]["etat"] == "cours" and lignes[-1]["id"] == "j1" and lignes[-1]["etat"] == "fini"
        j2 = g.ligne(studio.jobs(t0 + 56)["active"][0], studio.adresse, t0 + 56)
        assert j2["id"] == "j2" and j2["pct"] == 40 and j2["restant"] == 12  # sans détail : temps écoulé / estimation
        suivi.maintenant = t0 + 100000                                      # tout est fini, dont une erreur
        suivi.lire()
        assert not suivi.actif() and suivi.attente(True) == 20
        assert sorted(l["id"] for l in finies) == ["j1", "j2", "j3", "j4", "j5", "j6"]
        assert [l for l in finies if l["id"] == "j4"][0]["etat"] == "erreur"
        assert len(suivi.lignes(time.time())) == 6
        suivi.cacher("j4")
        assert "j4" not in [l["id"] for l in suivi.lignes(time.time())]
        assert suivi.lignes(time.time() + 11 * 60) == []                    # après 10 minutes, la barre se vide
    finally:
        studio.stop()


def test_lecture_http_et_studio_ferme():
    studio = FauxStudio()
    suivi = g.Suivi({"generations": {"adresse": studio.adresse}})
    assert suivi.lire() and len(suivi.lignes()) == 6                        # la vraie lecture par HTTP
    studio.stop()
    studio.http.server_close()
    assert not suivi.lire() and suivi.lignes() == [] and suivi.attente(False) == 30


def test_notification_par_la_bulle_sans_la_voix():
    from types import SimpleNamespace
    emis, dits = [], []
    core = SimpleNamespace(config={"generations": {"actif": True, "adresse": "http://127.0.0.1:9"}},
                           emit=lambda k, t: emis.append((k, t)), notify=dits.append)
    g.SUIVI = None
    suivi = g.start(core)
    try:
        suivi.on_fini[0](g.ligne({"id": "a", "label": "Voilier", "status": "done", "out": "image"}, ""))
        assert emis == [("notification", "Image prête : Voilier. Clic sur la barre pour l'ouvrir.")] and not dits
    finally:
        suivi.stop()
        g.SUIVI = None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
    print("TOUS LES TESTS PASSENT")
