"""Les 17 essais de validation de la mission (MISSION.md, §17), faits pour de vrai sur ce PC, avec mesures.

    python -m jarvis --validation            (Validation.bat)

Chaque essai finit par : OK, ÉCHEC, ou NON ESSAYÉ (avec la raison : modèle absent, pas de clé, pas Windows…).
Rien n'est déclaré bon sans avoir tourné. Ce que le programme ne peut pas juger à ta place (ta voix dans ton
micro, le son dans tes enceintes) est listé à la fin, « à faire à la voix ».
L'autotest complet est d'abord passé (essai 17, non-régression) ; ses étapes servent aussi aux essais qu'elles
couvrent déjà. Mesures : latence de transcription, délai avant le premier mot, débit, occupation mémoire.
Rapport : data/validation-rapport.txt.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

from . import __version__, autotest, local, ressources, tools
from . import config as _config

IS_WIN = sys.platform == "win32"
resultats: list[dict] = []
mesures: list[str] = []
a_la_voix: list[str] = []
_etat: dict = {}                        # ce que les essais se passent (modèle Whisper chargé, clips audio)


class NonEssaye(Exception):
    pass


# --------------------------------------------------------------------------- outils communs
def essai(numero: int, titre: str, fn) -> None:
    t0 = time.time()
    try:
        detail, statut = fn(), "OK"
    except NonEssaye as e:
        statut, detail = "NON ESSAYÉ", str(e)
    except autotest.Skip as e:
        statut, detail = "NON ESSAYÉ", str(e)
    except Exception as e:
        statut = "ÉCHEC"
        detail = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}"
    detail = str(detail or "").strip()
    resultats.append({"n": numero, "titre": titre, "statut": statut, "detail": detail, "duree": time.time() - t0})
    first = detail.splitlines()[0][:120] if detail else ""
    print(f"[{statut:10}] {numero:2}. {titre} ({time.time() - t0:.0f}s) {first}", flush=True)


def repris(fn):
    """Résultat d'une étape de l'autotest si elle vient de tourner ; sinon l'étape est faite maintenant."""
    seen = autotest.etapes.get(fn.__name__)
    if seen is None:
        return fn()
    status, detail = seen
    if status == "OK":
        return detail
    if status == "IGNORÉ":
        raise NonEssaye(detail)
    raise RuntimeError(detail)


def modele_pret(config: dict, profil: str | None = None) -> dict:
    """Le profil demandé (ou l'actif), prêt dans Ollama ; sinon NonEssaye avec la raison."""
    if not local.version(config) and not local.start(config):
        raise NonEssaye("Ollama ne répond pas sur ce PC (Installer-local.bat)")
    p = _config.profile(config, profil)
    if not local.present(p["modele"], local.models(config)):
        raise NonEssaye(f"le modèle du profil « {p['nom']} » ({p['modele']}) n'est pas téléchargé dans Ollama")
    return p


def discuter(config: dict, modele: str, demande: str, consigne: str = "", contexte: int = 0, delai: float = 600) -> dict:
    """Une réponse du modèle local, en flux, mesurée : {texte, premier, total, jetons, debit, chargement}."""
    import json
    import requests
    body = {"model": modele, "stream": True, "think": False,
            "keep_alive": config["cerveau"].get("ollama_garde", "30m"),
            "messages": ([{"role": "system", "content": consigne}] if consigne else [])
            + [{"role": "user", "content": demande}]}
    # 20/12 : toujours une fenêtre explicite. Sans num_ctx, Ollama prend 4096 et RECHARGE le modèle que Jarvis
    # tient à 8192 (vu au journal : 4b rechargé toutes les 18 s pendant que les tests tournaient, 25 s par question).
    body["options"] = {"num_ctx": int(contexte or (config.get("cerveau") or {}).get("ollama_contexte", 8192))}
    t0 = time.time()
    r = requests.post(local.base(config) + "/api/chat", json=body, stream=True, timeout=delai)
    if r.status_code >= 400 and "think" in r.text:
        del body["think"]
        r = requests.post(local.base(config) + "/api/chat", json=body, stream=True, timeout=delai)
    r.raise_for_status()
    out = {"texte": "", "premier": None, "total": 0.0, "jetons": 0, "debit": 0.0, "chargement": 0.0}
    for line in r.iter_lines():
        if not line:
            continue
        data = json.loads(line)
        piece = (data.get("message") or {}).get("content") or ""
        if piece and out["premier"] is None:
            out["premier"] = time.time() - t0
        out["texte"] += piece
        if data.get("done"):
            out["jetons"] = int(data.get("eval_count") or 0)
            if data.get("eval_duration"):
                out["debit"] = out["jetons"] / (data["eval_duration"] / 1e9)
            out["chargement"] = (data.get("load_duration") or 0) / 1e9
    out["total"] = time.time() - t0
    out["texte"] = out["texte"].strip()
    if out["premier"] is None:
        out["premier"] = out["total"]
    return out


def dire(config: dict, texte: str, local_seul: bool = False) -> tuple[str, str, float]:
    """Fabrique la phrase avec la voix de Jarvis, dans un fichier. Renvoie (chemin, moteur, secondes de calcul)."""
    cfg = config["voix"]
    folder = _etat.setdefault("dossier", tempfile.mkdtemp(prefix="jarvis_validation_"))
    stem = os.path.join(folder, f"phrase{len(os.listdir(folder))}")
    order = ["piper"] if local_seul else ([str(cfg.get("tts", "edge"))] + [m for m in ("edge", "piper") if m != cfg.get("tts")])
    errors = []
    for engine in order:
        t0 = time.time()
        try:
            if engine == "piper":
                from .voice import PIPER_VOICE, load_piper, piper_files, piper_to_wav
                voice = str(cfg.get("tts_voix_locale", PIPER_VOICE))
                if local_seul and not piper_files(voice)[0].exists():
                    raise RuntimeError(f"voix Piper {voice} pas encore téléchargée")
                model = _etat.get("piper") or load_piper(cfg)
                _etat["piper"] = model
                piper_to_wav(model, texte, stem + ".wav", cfg.get("tts_vitesse", "+0%"))
                return stem + ".wav", "Piper (locale)", time.time() - t0
            if engine == "edge":
                import asyncio
                import edge_tts
                asyncio.run(edge_tts.Communicate(texte, cfg["tts_voix"], rate=cfg.get("tts_vitesse", "+0%")).save(stem + ".mp3"))
                if os.path.getsize(stem + ".mp3") < 3000:
                    raise RuntimeError("fichier vide")
                return stem + ".mp3", "Edge (en ligne)", time.time() - t0
        except Exception as e:
            errors.append(f"{engine} : {type(e).__name__}: {str(e)[:80]}")
    raise RuntimeError("aucune voix n'a pu fabriquer la phrase (" + " ; ".join(errors) + ")")


def transcrire(config: dict, chemin: str) -> dict:
    """Whisper tel que Jarvis le charge (carte si possible). {texte, secondes, audio, appareil, modele}."""
    from .voice import decode_file, load_whisper
    if "whisper" not in _etat:
        cfg = dict(config["voix"])
        if os.environ.get("JARVIS_WHISPER"):
            cfg["whisper_modele"] = os.environ["JARVIS_WHISPER"]
        t0 = time.time()
        _etat["whisper"] = load_whisper(cfg)
        _etat["whisper_charge"] = time.time() - t0
    model, device, name = _etat["whisper"]
    audio = decode_file(chemin)
    t0 = time.time()
    segments, _ = model.transcribe(audio, language="fr", beam_size=5, vad_filter=True)
    text = " ".join(s.text.strip() for s in segments)
    return {"texte": text, "secondes": time.time() - t0, "audio": len(audio) / 16000, "appareil": device, "modele": name}


def _plain(text: str) -> str:
    from .direct import fold
    return fold(text)


class HorsLigne:
    """Coupe, dans ce programme, toute connexion vers autre chose que cette machine (et toute résolution de nom
    extérieur). Ce n'est pas débrancher le câble, mais tout appel à Internet fait d'ici échoue et est compté."""

    LOCAUX = ("127.", "localhost", "::1", "0.0.0.0")

    def __init__(self):
        self.refus: list[str] = []

    def _local(self, host) -> bool:
        host = str(host or "").lower()
        return host == "" or host.startswith(self.LOCAUX)

    def __enter__(self):
        guard = self
        self._connect = socket.socket.connect
        self._gai = socket.getaddrinfo

        def connect(sock, address):
            if isinstance(address, tuple) and not guard._local(address[0]):
                guard.refus.append(str(address[0]))
                raise OSError("hors connexion (essai de validation)")
            return guard._connect(sock, address)

        def getaddrinfo(host, *args, **kw):
            if not guard._local(host.decode() if isinstance(host, bytes) else host):
                guard.refus.append(str(host))
                raise socket.gaierror("hors connexion (essai de validation)")
            return guard._gai(host, *args, **kw)

        socket.socket.connect = connect
        socket.getaddrinfo = getaddrinfo
        os.environ["HF_HUB_OFFLINE"] = "1"
        self._proxies = {k: os.environ.pop(k) for k in list(os.environ)     # un relais local mènerait dehors
                         if k.lower() in ("http_proxy", "https_proxy", "all_proxy")}
        return self

    def __exit__(self, *exc):
        socket.socket.connect = self._connect
        socket.getaddrinfo = self._gai
        os.environ.pop("HF_HUB_OFFLINE", None)
        os.environ.update(self._proxies)
        return False


# --------------------------------------------------------------------------- les 17 essais
def e01_icone():
    """Lancement depuis l'icône : le raccourci du Bureau est ouvert comme par un double-clic ; on attend que
    Jarvis tienne son verrou d'instance, puis on l'arrête."""
    if not IS_WIN:
        raise NonEssaye("Windows uniquement")
    import psutil
    desk = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                          capture_output=True, text=True, timeout=30).stdout.strip()
    link = Path(desk or Path.home() / "Desktop") / "Jarvis.lnk"
    if not link.exists():
        raise RuntimeError(f"pas de raccourci {link} (install.bat le crée ; outils\\raccourci.ps1 le refait)")
    target = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"$l = (New-Object -ComObject WScript.Shell).CreateShortcut('{link}'); $l.TargetPath + ' ' + $l.Arguments"],
        capture_output=True, text=True, timeout=30).stdout.strip()

    def locked() -> bool:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", 47653))
            return False
        except OSError:
            return True
        finally:
            s.close()

    if locked():
        raise NonEssaye("Jarvis tourne déjà : ferme-le (menu de la goutte, Quitter) puis relance Validation.bat")
    t0 = time.time()
    os.startfile(str(link))
    seen = None
    while time.time() - t0 < 90:
        if locked():
            seen = time.time() - t0
            break
        time.sleep(0.5)
    time.sleep(3)
    killed = 0
    for p in psutil.process_iter(["name", "cmdline", "create_time"]):
        try:
            if (p.info["name"] or "").lower().startswith("pythonw") and p.info["create_time"] >= t0 - 2 \
                    and "jarvis" in " ".join(p.info["cmdline"] or []).lower():
                p.kill()
                killed += 1
        except psutil.Error:
            pass
    time.sleep(2)
    try:
        local.unload_others(tools.runtime.config, keep="")      # le Jarvis lancé a pu précharger son modèle
    except Exception:
        pass
    if seen is None:
        raise RuntimeError(f"raccourci ouvert ({target}) mais Jarvis n'a pas pris son verrou en 90 s")
    return (f"raccourci du Bureau ouvert comme par un double-clic ({target}) : Jarvis lancé en {seen:.1f} s "
            f"(verrou d'instance pris), puis arrêté ({killed} processus)")


def e02_carte():
    return repris(autotest.t_fenetre)


def e03_texte_local():
    config = tools.runtime.config
    p = modele_pret(config)
    ressources.mesure(config)
    cold = discuter(config, p["modele"], "Réponds seulement par le mot : prête.",
                    "Tu es Jarvis, assistant en français.", p["contexte"])
    r = discuter(config, p["modele"], "Explique en deux phrases à quoi sert la mémoire vive d'un ordinateur.",
                 "Tu es Jarvis, assistant en français. Réponds en français, simplement.", p["contexte"])
    if len(r["texte"]) < 20:
        raise RuntimeError(f"réponse trop courte de {p['modele']} : {r['texte']!r}")
    snap = ressources.mesure(config)
    here = [m for m in snap["modeles"] if local.same(m["nom"], p["modele"])]
    where = ""
    if here:
        m = here[0]
        where = (f" ; en mémoire : {m['taille'] / 1024 ** 3:.1f} Go, "
                 + ("en entier sur la carte" if m["carte"] >= m["taille"] else
                    f"{round(100 * m['carte'] / m['taille'])} % sur la carte" if m["carte"] else "sur le processeur"))
    mesures.append(f"Modèle local {p['modele']} (profil {p['nom']}, contexte {p['contexte']}) : chargement "
                   f"{cold['chargement']:.1f} s ; premier mot après {r['premier']:.2f} s ; {r['debit']:.1f} jetons/s "
                   f"({r['jetons']} jetons en {r['total']:.1f} s){where}")
    _etat["local"] = p
    return (f"{p['modele']} : première réponse {cold['texte'][:20]!r} en {cold['total']:.1f} s ; réponse de "
            f"{len(r['texte'])} caractères, premier mot après {r['premier']:.2f} s, {r['debit']:.1f} jetons/s : "
            f"{r['texte'][:90]!r}")


def e04_vocal():
    """Aller-retour vocal en français : question dite par une voix, entendue par Whisper, répondue par le modèle
    local, réponse fabriquée par la voix de Jarvis. Sans micro ni enceinte réels."""
    config = tools.runtime.config
    question = "Jarvis, quelle est la capitale de la France ?"
    clip, engine, _ = dire(config, question)
    heard = transcrire(config, clip)
    mesures.append(f"Transcription (Whisper {heard['modele']} sur {'la carte' if heard['appareil'] == 'cuda' else 'le processeur'}, "
                   f"chargé en {_etat.get('whisper_charge', 0):.1f} s) : {heard['audio']:.1f} s de parole écrites en "
                   f"{heard['secondes']:.2f} s")
    if "capitale" not in _plain(heard["texte"]):
        raise RuntimeError(f"question mal entendue : {heard['texte']!r}")
    a_la_voix.append("Dire « Jarvis, quelle heure est-il ? » dans ton micro : il doit répondre dans tes enceintes "
                     "(ton micro et ton haut-parleur ne sont pas jugés par ce programme).")
    try:
        p = modele_pret(config)
    except NonEssaye as e:
        raise NonEssaye(f"écoute OK ({heard['texte']!r} en {heard['secondes']:.2f} s), mais pas de modèle local pour "
                        f"répondre : {e}")
    r = discuter(config, p["modele"], heard["texte"], "Tu es Jarvis, assistant vocal en français. Réponds en une "
                                                     "phrase courte.", p["contexte"])
    if not r["texte"]:
        raise RuntimeError("le modèle local n'a rien répondu")
    out, engine2, took = dire(config, r["texte"][:300])
    size = os.path.getsize(out)
    if size < 3000:
        raise RuntimeError("réponse parlée vide")
    mesures.append(f"Aller-retour vocal : écoute {heard['secondes']:.2f} s + premier mot {r['premier']:.2f} s + voix "
                   f"{engine2} {took:.2f} s")
    return (f"question dite ({engine}), entendue {heard['texte']!r} en {heard['secondes']:.2f} s ; réponse de "
            f"{p['modele']} : {r['texte'][:80]!r} (premier mot {r['premier']:.2f} s) ; réponse dite par {engine2} "
            f"({size // 1024} Ko en {took:.2f} s)" + ("" if "paris" in _plain(r["texte"]) else " ; ATTENTION : la réponse ne cite pas Paris"))


def e05_interruption():
    a_la_voix.append("Pendant qu'il parle, dire « stop » : il doit se taire tout de suite.")
    return repris(autotest.t_coupure)


def e06_abliterated():
    config = tools.runtime.config
    p = modele_pret(config, "abliterated")
    if os.environ.get("JARVIS_OLLAMA_MODELE"):
        raise NonEssaye("modèle imposé pour l'essai (JARVIS_OLLAMA_MODELE) : pas de modèle abliterated ici")
    r = discuter(config, p["modele"], "Présente-toi en une phrase, puis donne un juron français courant.",
                 "Tu es Jarvis, assistant en français, sans filtre.", p["contexte"])
    if len(r["texte"]) < 10:
        raise RuntimeError(f"réponse vide de {p['modele']}")
    mesures.append(f"Modèle abliterated {p['modele']} : premier mot après {r['premier']:.2f} s ; {r['debit']:.1f} jetons/s")
    return f"{p['modele']} : {r['texte'][:120]!r} (premier mot {r['premier']:.2f} s, {r['debit']:.1f} jetons/s)"


def e07_brave():
    from .tools import extras
    try:
        from . import coffre
        coffre.load_into_env()
    except Exception:
        pass
    if not os.environ.get("JARVIS_BRAVE_CLE", "").strip():
        try:
            free = autotest.call("chercher_web", requete="actualité intelligence artificielle", nombre=3)
            first = str(free).splitlines()[0][:80]
        except Exception as e:
            first = f"en échec ({type(e).__name__})"
        raise NonEssaye("pas de clé Brave enregistrée (fenêtre de Jarvis, Paramètres, Clés et API). "
                        f"La recherche gratuite de secours : {first}")
    t0 = time.time()
    lines, _name = extras._search_brave("actualité intelligence artificielle", 3)
    if not lines:
        raise RuntimeError("Brave n'a rien renvoyé")
    return f"Brave : {len(lines)} résultats en {time.time() - t0:.1f} s ; premier : {str(lines[0])[:90]}"


def e08_fichier():
    folder = Path.home() / "Documents"
    if not folder.is_dir():
        folder = Path.home()
    name = f"essai-validation-jarvis-{int(time.time())}.txt"
    target = folder / name
    target.write_text("fichier de l'essai de validation", encoding="utf-8")
    try:
        t0 = time.time()
        out = str(autotest.call("chercher_fichiers", motif="*validation-jarvis*", dossier=str(folder)))
        if name not in out:
            raise RuntimeError(f"fichier non retrouvé par son nom : {out[:150]!r}")
        took = time.time() - t0
    finally:
        try:
            target.unlink()
        except OSError:
            pass
    more = ""
    if "t_index" in autotest.etapes:
        more = " ; par le contenu (index) : " + autotest.etapes["t_index"][1].splitlines()[0][:110]
    return f"{name} retrouvé dans {folder} en {took:.1f} s{more}"


def e09_application():
    return repris(autotest.t_bloc_notes)


def e10_logiciel_oral():
    """Demande dite, entendue, reconnue comme une création de projet ; le logiciel est écrit par Hermes pour de vrai
    et lancé par Jarvis (étape « projet réel » de l'autotest)."""
    from . import projets
    config = tools.runtime.config
    phrase = "Crée un projet nommé bonjour : un programme Python qui affiche Bonjour JB."
    clip, engine, _ = dire(config, phrase)
    heard = transcrire(config, clip)
    env, _folder, restore = autotest._projet_env()
    try:
        found = projets.route(heard["texte"], env)
    finally:
        restore()
    if not found or found[0] != "creer":
        raise RuntimeError(f"demande entendue {heard['texte']!r} mais pas reconnue comme une création de projet")
    a_la_voix.append("Dire « crée un projet nommé essai : un programme Python qui affiche l'heure », puis « lance-le ».")
    made = repris(autotest.t_projet_hermes)
    return (f"demande dite ({engine}), entendue {heard['texte']!r}, reconnue : création du projet « {found[1]} » ; "
            f"écriture réelle : {made}")


def e11_modification():
    """Projet existant (un fichier déjà là, sous Git) : Hermes le modifie pour de vrai, Jarvis lance et lit la sortie."""
    from . import hermes, mcp_serveur, projets as P
    config = tools.runtime.config
    state = hermes.check(config, launch=True)
    if not state["ok"]:
        raise NonEssaye(f"Hermes n'est pas prêt : {state['message']}")
    if not state["local"]:
        raise NonEssaye("Hermes est réglé sur un modèle en ligne : rien n'est envoyé sans accord")
    config, folder, restore = autotest._projet_env()
    config["projets"]["corrections_max"] = 1
    limit = float(os.environ.get("JARVIS_PROJET_DELAI") or 600)
    mcp_serveur.stop()
    mcp_serveur.start(config, secret=hermes.key() or "cle-validation-0123456789")
    project = {}
    try:
        try:
            local.unload_others(config, keep=state["modele"])
        except Exception:
            pass
        runs = []

        def agent(task, session, instructions, cle):
            left = limit - sum(r["duree"] for r in runs)
            if left < 30:
                return {"ok": False, "etat": "delai", "texte": "", "erreur": "délai de l'essai épuisé"}, "délai"
            res = hermes.run(config, task, session=session, instructions=instructions, cle=cle, timeout=left)
            runs.append(res)
            return res, res["texte"] or res["erreur"]

        source = folder / "existant"
        source.mkdir(parents=True)
        (source / "salut.py").write_text('print("Bonjour JB")\n', encoding="utf-8")
        project = P.create(config, "existant", description="projet existant de l'essai", dossier=source)
        d = Path(project["dossier"])
        (d / ".jarvis").mkdir(exist_ok=True)
        (d / ".jarvis" / "commandes.txt").write_text("LANCER: python salut.py\nTESTER: aucune\n", encoding="utf-8")
        before = len(P.versions(project, 20))
        core = autotest._MiniCore(config, agent)
        said = P.work(core, project, f"Modifie le fichier {d / 'salut.py'} : il doit afficher Bonjour JB sur la "
                                     "première ligne, puis Au revoir JB sur une deuxième ligne. Ne crée pas d'autre fichier.")
        total = sum(r["duree"] for r in runs)
        text = (d / "salut.py").read_text(encoding="utf-8", errors="replace")
        res = P.launch(project, config, "python salut.py")
        facts = (f"Hermes {hermes.version() or '?'}, modèle {state['modele']} : {len(runs)} travail(s) en {total:.0f} s")
        if "revoir" not in text.lower():
            raise RuntimeError(f"{facts} ; salut.py n'a PAS été modifié. Réponse : {said[:200]!r}")
        if not res["ok"] or "Bonjour" not in res["sortie"] or "revoir" not in res["sortie"]:
            raise RuntimeError(f"{facts} ; fichier modifié mais la sortie n'est pas celle demandée : {res['sortie'][-200:]!r}")
        after = len(P.versions(project, 20))
        mesures.append(f"Modification d'un projet par Hermes ({state['modele']}) : {total:.0f} s")
        return (f"{facts} ; salut.py modifié, lancé par Jarvis : {' / '.join(res['sortie'].split(chr(10))[:2])!r} ; "
                f"versions Git {before} → {after} ; verdict dit : {said[-140:]!r}")
    finally:
        mcp_serveur.stop()
        try:
            P.stop_launched(project)
        except Exception:
            pass
        try:
            local.unload(config, state["modele"])
        except Exception:
            pass
        restore()


def e12_tests():
    """Jarvis lance lui-même les tests d'un projet : réussite vue, puis échec vu après une faute introduite."""
    from . import projets as P
    config, folder, restore = autotest._projet_env()
    try:
        project = P.create(config, "calcul", description="essai des tests")
        d = Path(project["dossier"])
        (d / "calcul.py").write_text("def tva(ht):\n    return round(ht * 0.2, 2)\n", encoding="utf-8")
        (d / "test_calcul.py").write_text(
            "import unittest\nfrom calcul import tva\n\n\nclass T(unittest.TestCase):\n"
            "    def test_tva(self):\n        self.assertEqual(tva(100), 20)\n\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n", encoding="utf-8")
        good = P.test(project, config, "python -m unittest -q")
        if good["ok"] is not True:
            raise RuntimeError(f"tests justes non reconnus comme réussis : {good['sortie'][-200:]!r}")
        shutil.rmtree(d / "__pycache__", ignore_errors=True)        # même seconde, même taille : Python relirait l'ancien
        (d / "calcul.py").write_text("def tva(ht):\n    return round(ht * 0.3, 2)  # faute voulue\n", encoding="utf-8")
        bad = P.test(project, config, "python -m unittest -q")
        if bad["ok"] is not False:
            raise RuntimeError("faute introduite, mais les tests sont dits réussis")
        line = P._last_line(bad["sortie"])
    finally:
        restore()
    more = ""
    if "t_projets" in autotest.etapes:
        more = " ; avec correction redemandée à l'agent : " + autotest.etapes["t_projets"][1].splitlines()[0][:110]
    return f"tests lancés par Jarvis : réussite vue en {good['duree']:.1f} s, puis échec vu après une faute ({line[:60]!r}){more}"


def e13_blender():
    return repris(autotest.t_blender)


def e14_preference():
    return repris(autotest.t_memoire)


def e15_changement_modele():
    """Changement de modèle à chaud : l'ancien quitte la mémoire, le nouveau répond."""
    from .brain import OllamaBrain
    config = tools.runtime.config
    p = modele_pret(config)
    names = [n for n in local.models(config) if n]
    forced = os.environ.pop("JARVIS_OLLAMA_MODELE", None)
    saved_profile, saved_profiles = config["cerveau"].get("profil"), dict(config["cerveau"]["profils"])
    try:
        target = None
        for name in sorted(config["cerveau"]["profils"]):
            q = _config.profile(config, name)
            if not local.same(q["modele"], p["modele"]) and local.present(q["modele"], names):
                target = name
                break
        if target is None:
            other = [n for n in names if not local.same(n, p["modele"]) and "embed" not in n.lower()]
            if not other:
                raise NonEssaye(f"un seul modèle installé dans Ollama ({p['modele']}) : rien vers quoi changer")
            config["cerveau"]["profils"] = {**saved_profiles, "essai": {"modele": other[0], "pour": "essai de validation"}}
            target = "essai"
        if forced:
            os.environ["JARVIS_OLLAMA_MODELE"] = forced
        brain = OllamaBrain(config)
        if forced:
            os.environ.pop("JARVIS_OLLAMA_MODELE", None)
        discuter(config, brain.model, "Dis : prête.", contexte=p["contexte"])
        first = brain.model
        t0 = time.time()
        out = brain.set_profile(target)
        if out.startswith("ERREUR"):
            raise RuntimeError(out)
        r = discuter(config, brain.model, "Réponds seulement par le mot : prête.", contexte=p["contexte"])
        took = time.time() - t0
        loaded = [m["nom"] for m in local.loaded(config)]
        if local.same(first, brain.model):
            raise RuntimeError("le modèle n'a pas changé")
        if any(local.same(first, n) for n in loaded):
            raise RuntimeError(f"l'ancien modèle {first} est resté en mémoire (chargés : {loaded})")
        if not any(local.same(brain.model, n) for n in loaded):
            raise RuntimeError(f"le nouveau modèle {brain.model} n'est pas en mémoire (chargés : {loaded})")
        mesures.append(f"Changement de modèle {first} → {brain.model} : {took:.1f} s jusqu'à la première réponse")
        try:
            local.unload(config, brain.model)
        except Exception:
            pass
        return (f"{first} → {brain.model} (profil {target}) : réponse {r['texte'][:20]!r} après {took:.1f} s ; "
                f"un seul modèle en mémoire ({', '.join(loaded)})")
    finally:
        config["cerveau"]["profil"], config["cerveau"]["profils"] = saved_profile, saved_profiles
        if forced:
            os.environ["JARVIS_OLLAMA_MODELE"] = forced


def e16_hors_connexion():
    """Conversation sans Internet : toute connexion vers l'extérieur est coupée dans ce programme, puis écoute
    (Whisper), réponse (modèle local) et voix (Piper) sont refaites."""
    config = tools.runtime.config
    p = modele_pret(config)
    clip = None
    try:                                            # la question est fabriquée avant la coupure (voix au choix)
        clip, _engine, _ = dire(config, "Jarvis, combien font deux plus deux ?")
        transcrire(config, clip)                    # Whisper chargé avant la coupure, comme dans Jarvis lancé
    except Exception:
        clip = None
    parts = []
    with HorsLigne() as net:
        try:
            import requests
            requests.get("https://example.com", timeout=5)
            raise RuntimeError("la coupure d'essai ne coupe pas : example.com a répondu")
        except RuntimeError:
            raise
        except Exception:
            pass
        r = discuter(config, p["modele"], "Combien font deux plus deux ? Réponds en une phrase.",
                     "Tu es Jarvis, assistant en français.", p["contexte"])
        if not r["texte"]:
            raise RuntimeError("le modèle local n'a rien répondu hors connexion")
        parts.append(f"réponse de {p['modele']} : {r['texte'][:60]!r}")
        if clip:
            heard = transcrire(config, clip)
            parts.append(f"écoute Whisper : {heard['texte']!r}")
        else:
            parts.append("écoute : non essayée (pas de phrase d'essai)")
        try:
            _out, engine, took = dire(config, r["texte"][:200], local_seul=True)
            parts.append(f"voix {engine} en {took:.2f} s")
        except Exception as e:
            parts.append(f"voix locale : NON ({str(e)[:90]}) ; hors connexion Jarvis parle alors avec la voix de "
                         "Windows ; pour une belle voix sans Internet : voix.tts: piper")
        refused = len(net.refus) - 1
    if str(config["voix"].get("tts", "edge")) == "edge":
        parts.append("réglage actuel voix.tts: edge = voix en ligne (repli automatique sur la voix de Windows sans Internet)")
    a_la_voix.append("Couper le Wi-Fi ou débrancher le câble, puis lui parler : il doit entendre, répondre et parler.")
    return ("connexions vers l'extérieur coupées dans ce programme ; " + " ; ".join(parts)
            + f" ; {refused} tentative(s) vers l'extérieur pendant l'essai")


def e17_regression(code):
    def run():
        if code is None:
            raise NonEssaye("autotest non passé (validation lancée avec --sans-autotest)")
        fails = [r for r in autotest.results if r[0] == "ÉCHEC"]
        warns = [r for r in autotest.results if r[0] == "AVERT."]
        skipped = [r for r in autotest.results if r[0] == "IGNORÉ"]
        summary = (f"autotest complet : {len(autotest.results) - len(fails)} / {len(autotest.results)} sans échec"
                   + (f" ; {len(warns)} avertissement(s) : " + ", ".join(w[1][:40] for w in warns) if warns else "")
                   + (f" ; {len(skipped)} ignorée(s) : " + ", ".join(s[1][:40] for s in skipped) if skipped else ""))
        if fails:
            raise RuntimeError(summary + " ; en échec : " + ", ".join(f[1][:50] for f in fails))
        return summary + " (détail : data/autotest.txt)"
    return run


# --------------------------------------------------------------------------- déroulement
def occupation(config: dict, label: str) -> None:
    try:
        snap = ressources.mesure(config)
        r = snap["ram"]
        card = (f" ; carte {snap['cartes'][0]['nom']} : {snap['cartes'][0]['utilise'] / 1024:.1f} / "
                f"{snap['cartes'][0]['total'] / 1024:.1f} Go" if snap["cartes"] else " ; pas de carte NVIDIA")
        mesures.append(f"Occupation mémoire, {label} : mémoire vive {r['utilise'] / 1024:.1f} / {r['total'] / 1024:.1f} Go "
                       f"({r['pct']:.0f} %){card}")
    except Exception as e:
        mesures.append(f"Occupation mémoire, {label} : non mesurée ({type(e).__name__}: {e})")


def run(config: dict, audio: bool = True, autotest: bool = True) -> int:
    from . import autotest as A
    tools.runtime.config = config
    code = None
    if autotest:
        code = A.run(config, audio=audio)
        print()
    print(f"Validation Jarvis {__version__} — les 17 essais de la mission\n")
    occupation(config, "au départ")
    essai(1, "Lancement de Jarvis depuis son icône Windows", e01_icone)
    essai(2, "Ouverture de la carte flottante", e02_carte)
    essai(3, "Conversation textuelle avec un modèle local", e03_texte_local)
    occupation(config, "après l'essai 3 (modèle local chargé s'il existe)")
    essai(4, "Conversation vocale bidirectionnelle en français", e04_vocal)
    essai(5, "Interruption d'une réponse vocale", e05_interruption)
    essai(6, "Conversation avec un modèle Abliterated", e06_abliterated)
    essai(7, "Recherche Internet avec Brave", e07_brave)
    essai(8, "Recherche d'un fichier sur le PC", e08_fichier)
    essai(9, "Ouverture d'une application", e09_application)
    essai(10, "Création d'un petit logiciel complet à partir d'une demande orale", e10_logiciel_oral)
    essai(11, "Modification d'un projet existant", e11_modification)
    essai(12, "Exécution et vérification de tests logiciels", e12_tests)
    essai(13, "Création d'un objet simple dans Blender", e13_blender)
    essai(14, "Mémorisation et récupération d'une préférence", e14_preference)
    essai(15, "Changement de modèle", e15_changement_modele)
    essai(16, "Fonctionnement conversationnel hors connexion", e16_hors_connexion)
    essai(17, "Absence de régression dans le Jarvis initial", e17_regression(code))
    occupation(config, "à la fin")
    if ressources.pics["ram"]:
        mesures.append(f"Plus haut pendant les essais : mémoire vive {ressources.pics['ram']:.0f} %"
                       + (f", carte {ressources.pics['carte']:.0f} %" if ressources.pics["carte"] else ""))
    shutil.rmtree(_etat.get("dossier", ""), ignore_errors=True)
    try:
        local.unload_others(config, keep="")
    except Exception:
        pass

    count = {s: sum(1 for r in resultats if r["statut"] == s) for s in ("OK", "ÉCHEC", "NON ESSAYÉ")}
    lines = [f"Validation Jarvis {__version__} — {time.strftime('%d/%m/%Y %H:%M')} — Python {sys.version.split()[0]} "
             f"— {sys.platform}", "Les 17 essais de la mission (MISSION.md, §17). Rien n'est déclaré bon sans avoir tourné.", ""]
    for r in resultats:
        lines.append(f"[{r['statut']}] {r['n']}. {r['titre']} ({r['duree']:.0f} s)")
        lines += [f"    {ln}" for ln in r["detail"].splitlines()]
    lines += ["", "MESURES"] + [f"  - {m}" for m in mesures]
    if a_la_voix:
        lines += ["", "À FAIRE À LA VOIX (ce programme ne peut pas le juger à ta place)"] + [f"  - {m}" for m in a_la_voix]
    lines += ["", f"BILAN : {count['OK']} OK, {count['ÉCHEC']} en échec, {count['NON ESSAYÉ']} non essayé(s), sur 17."]
    _config.DATA.mkdir(exist_ok=True)
    report = _config.DATA / "validation-rapport.txt"
    report.write_text("\n".join(lines), encoding="utf-8")
    print("\n" + "\n".join(lines[-(len(mesures) + len(a_la_voix) + 6):]))
    print(f"Rapport complet : {report}")
    return 1 if code else 0
