"""Voix neuronale locale (0.40) : `voix.tts: local_neural` (ou `voix.tts_moteur: local_neural`).

Le modèle tourne dans un petit serveur à part (`tts_serveur.py`, environnement `.venv-voix` avec PyTorch CUDA) :
Jarvis n'a rien de lourd à charger. Ce module le lance en fond, lui demande le son de chaque phrase (la phrase
suivante se prépare pendant que la précédente est dite, comme avec Edge), et :
- rend la carte graphique quand ComfyUI génère et qu'il manque de place (Pocket passe sur le processeur,
  Chatterbox se décharge), puis la reprend quand ComfyUI a fini ;
- lève NeuralIndisponible dès que quelque chose cloche (serveur pas prêt, en panne, trop lent, pas de place) :
  le Speaker se replie alors aussitôt sur Edge (Vivienne), sans attendre.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SERVEUR = Path(__file__).resolve().parent / "tts_serveur.py"
D = {"tts_neural_moteur": "pocket", "tts_neural_voix": "estelle", "tts_neural_langue": "french",
     "tts_neural_port": 5139, "tts_neural_device": "cpu", "tts_neural_exageration": 0.7,
     "tts_neural_python": str(RACINE / ".venv-voix" / "Scripts" / "python.exe"),
     "tts_neural_vram_mo": 1800, "tts_neural_delai": 6.0}


class NeuralIndisponible(Exception):
    pass


def voulu(cfg: dict) -> bool:
    return str(cfg.get("tts_moteur") or cfg.get("tts") or "").lower() in ("local_neural", "neural", "neurale")


def pour_la_voix(texte: str) -> str:
    """Retouches de prononciation propres aux voix neuronales (Edge n'en a pas besoin)."""
    texte = re.sub(r"\bJB\b", "Jibé", texte)
    return texte


class NeuralVoice:
    def __init__(self, cfg: dict, http=None, ressources=None):
        self.cfg = cfg
        self.o = {k: cfg.get(k, v) for k, v in D.items()}
        self.url = f"http://127.0.0.1:{int(self.o['tts_neural_port'])}"
        self._http = http or self._http_reel          # remplaçable par un faux dans les tests
        self._res = ressources                        # idem (module ressources par défaut)
        self.proc: subprocess.Popen | None = None
        self.pret = False
        self.libere = False                           # carte rendue à ComfyUI
        self.erreur = ""
        self._vu = 0.0
        self._lock = threading.Lock()
        self._dit_repli: set[str] = set()

    # ------------------------------------------------------------------ transport
    def _http_reel(self, method: str, path: str, body: dict | None = None, timeout: float = 3.0):
        data = json.dumps(body or {}).encode() if method == "POST" else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if r.headers.get("Content-Type", "").startswith("application/json"):
                return json.loads(raw or b"{}")
            return raw

    # ------------------------------------------------------------------ cycle de vie
    def demarrer(self) -> bool:
        """Lance le serveur s'il ne répond pas déjà (sans attendre qu'il soit prêt). False : impossible."""
        with self._lock:
            if self._etat().get("pret"):
                self.pret = True
                return True
            if self.proc is not None and self.proc.poll() is None:
                return True                           # en cours de chargement
            py = Path(str(self.o["tts_neural_python"]))
            if not py.exists():
                self.erreur = f"environnement de voix absent ({py})"
                return False
            args = [str(py), "-I", str(SERVEUR), "--port", str(int(self.o["tts_neural_port"])),
                    "--moteur", str(self.o["tts_neural_moteur"]), "--voix", self._voix(),
                    "--langue", str(self.o["tts_neural_langue"]), "--device", str(self.o["tts_neural_device"]),
                    "--exageration", str(self.o["tts_neural_exageration"]), "--parent", str(os.getpid())]
            log = RACINE / "data" / "voix-neurale.log"
            try:
                log.parent.mkdir(parents=True, exist_ok=True)
                out = open(log, "a", encoding="utf-8")
                env = dict(os.environ, PYTHONIOENCODING="utf-8", HF_HUB_DISABLE_SYMLINKS_WARNING="1")
                if str(self.o["tts_neural_device"]) == "cpu":
                    env["CUDA_VISIBLE_DEVICES"] = ""      # pas de contexte CUDA : moins de mémoire vive
                self.proc = subprocess.Popen(args, stdout=out, stderr=subprocess.STDOUT, env=env, cwd=str(RACINE),
                                             creationflags=0x08000000 if sys.platform == "win32" else 0)
            except OSError as e:
                self.erreur = f"lancement impossible : {e}"
                return False
            return True

    def _voix(self) -> str:
        v = str(self.o["tts_neural_voix"])
        p = RACINE / v if not os.path.isabs(v) else Path(v)
        return str(p) if p.suffix.lower() in (".wav", ".mp3", ".flac") and p.exists() else v

    def _etat(self) -> dict:
        try:
            e = self._http("GET", "/etat", timeout=0.6)
            return e if isinstance(e, dict) else {}
        except Exception:
            return {}

    def arreter(self) -> None:
        try:
            self._http("POST", "/quitter", timeout=1.0)
        except Exception:
            pass
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass
        self.proc, self.pret = None, False

    # ------------------------------------------------------------------ partage de la carte avec ComfyUI
    def _ressources(self):
        if self._res is None:
            from . import ressources
            self._res = ressources
        return self._res

    def partage(self) -> None:
        """Au plus toutes les 5 s : ComfyUI génère et la carte manque de place -> la voix la lui rend ;
        ComfyUI a fini -> elle la reprend (en fond)."""
        now = time.time()
        if now - self._vu < 5 or str(self.o["tts_neural_device"]) == "cpu":   # sur le processeur : rien à rendre
            return
        self._vu = now
        r = self._ressources()
        try:
            c = r.comfy({}, timeout=0.8) or {}
        except Exception:
            c = {}
        if c.get("en_cours"):
            if not self.libere:
                libre = None
                try:
                    cartes = r.cartes()
                    if cartes and cartes[0].get("total"):
                        libre = cartes[0]["total"] - cartes[0]["utilise"]
                except Exception:
                    pass
                if libre is None or libre < int(self.o["tts_neural_vram_mo"]):
                    try:
                        self._http("POST", "/liberer", timeout=10)
                    except Exception:
                        pass
                    self.libere = True
                    print("[voix] ComfyUI génère : la voix neuronale lui laisse la carte.")
        elif self.libere:
            self.libere = False
            threading.Thread(target=self._reprendre, daemon=True).start()

    def _reprendre(self) -> None:
        try:
            self._http("POST", "/reprendre", timeout=120)
        except Exception:
            pass

    # ------------------------------------------------------------------ synthèse
    def clip(self, text: str) -> tuple[str, bool]:
        """Fichier WAV de la phrase. Lève NeuralIndisponible si la voix locale ne peut pas la dire tout de suite."""
        if not self.pret:
            if not self.demarrer():
                raise NeuralIndisponible(self.erreur or "serveur absent")
            if not self._etat().get("pret"):
                raise NeuralIndisponible("voix neuronale en cours de chargement")
            self.pret = True
        self.partage()
        if self.libere and str(self.o["tts_neural_moteur"]) != "pocket":
            raise NeuralIndisponible("carte laissée à ComfyUI")
        texte = pour_la_voix(text)
        keep = len(text) <= 60
        if keep:
            from . import config as _config
            folder = _config.DATA / "voix_cache"
            folder.mkdir(parents=True, exist_ok=True)
            key = "neural|" + "|".join(str(self.o[k]) for k in ("tts_neural_moteur", "tts_neural_langue",
                                                                 "tts_neural_voix", "tts_neural_exageration")) + "|" + texte
            path = str(folder / (hashlib.sha1(key.encode()).hexdigest()[:20] + ".wav"))
            if os.path.exists(path) and os.path.getsize(path) > 500:
                return path, False
        else:
            fd, path = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
        try:
            data = self._http("POST", "/dire", {"texte": texte}, timeout=float(self.o["tts_neural_delai"]))
            if not isinstance(data, (bytes, bytearray)) or len(data) < 100:
                raise NeuralIndisponible(f"réponse inattendue : {str(data)[:80]}")
            with open(path, "wb") as f:
                f.write(data)
        except BaseException as e:
            try:
                os.remove(path)
            except OSError:
                pass
            if isinstance(e, NeuralIndisponible):
                raise
            if isinstance(e, Exception):
                self.pret = False                     # on revérifiera l'état à la phrase suivante
                raise NeuralIndisponible(f"{type(e).__name__}: {e}") from e
            raise
        return path, not keep

    def repli_signale(self, raison: str) -> bool:
        """True la première fois qu'une raison de repli est vue (pour ne pas remplir le journal)."""
        cle = raison.split(":")[0][:60]
        if cle in self._dit_repli:
            return False
        self._dit_repli.add(cle)
        return True
