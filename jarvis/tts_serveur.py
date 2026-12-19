"""Petit serveur de voix neuronale locale (0.40). Tourne dans son propre environnement (`.venv-voix`, PyTorch CUDA)
pour ne jamais casser celui de Jarvis. Lancé et surveillé par `jarvis/tts_neural.py` ; s'arrête seul si Jarvis
disparaît. N'importe rien de `jarvis` : ce fichier est lancé tel quel (`python -I tts_serveur.py ...`).

Requêtes (127.0.0.1 seulement) :
  GET  /etat       -> {"pret", "moteur", "device", "voix", "erreur", "vram_mo"}
  POST /dire       {"texte": "..."} -> son WAV (PCM 16 bits)
  POST /liberer    rend la carte graphique (Pocket passe sur le processeur, Chatterbox se décharge)
  POST /reprendre  revient sur la carte graphique
  POST /quitter
Moteurs : pocket (Kyutai Pocket TTS, français 6 couches sur le processeur, ou 24 couches sur la carte ~1,6 Go) | chatterbox (Resemble, multilingue).
"""
from __future__ import annotations

import argparse
import ctypes
import io
import json
import os
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np


class Moteur:
    def __init__(self, a: argparse.Namespace):
        self.a = a
        self.nom, self.voix = a.moteur, a.voix
        self.device = a.device
        self.model = None
        self.state = None
        self.sr = 24000
        self.erreur = ""
        self.pret = False
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ chargement
    def charger(self, device: str | None = None) -> None:
        import torch
        device = device or self.device
        if device == "cuda" and not torch.cuda.is_available():
            device = "cpu"
        if self.nom == "pocket":
            from pocket_tts import TTSModel
            if self.model is None:
                self.model = TTSModel.load_model(language=self.a.langue)
            self.model = self.model.to(device)
            self.sr = self.model.sample_rate
            self.state = self.model.get_state_for_audio_prompt(self.voix)   # état recalculé sur le bon appareil
        else:
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS
            self.model = ChatterboxMultilingualTTS.from_pretrained(device=device)
            self.sr = self.model.sr
            if self.voix and os.path.exists(self.voix):
                self.model.prepare_conditionals(self.voix, exaggeration=self.a.exageration)
        self.device = device
        self.synth("Bonjour.")                       # chauffe : la première vraie phrase part tout de suite
        self.pret, self.erreur = True, ""

    def liberer(self) -> None:
        import torch
        with self.lock:
            if self.nom == "pocket" and self.model is not None:
                self.model = self.model.to("cpu")
                self.state = self.model.get_state_for_audio_prompt(self.voix)
                self.device = "cpu"
            else:
                self.model, self.state, self.pret = None, None, False
                self.device = "aucun"
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    def reprendre(self) -> None:
        with self.lock:
            if self.device != "cuda" and self.a.device == "cuda":
                self.charger("cuda")

    # ------------------------------------------------------------------ synthèse
    def synth(self, texte: str) -> np.ndarray:
        if self.nom == "pocket":
            parts = [c.detach().float().cpu().numpy().reshape(-1)
                     for c in self.model.generate_audio_stream(self.state, texte)]
            return np.concatenate(parts) if parts else np.zeros(1, dtype=np.float32)
        w = self.model.generate(texte, language_id="fr", exaggeration=self.a.exageration, cfg_weight=self.a.cfg)
        return w.squeeze(0).numpy()

    def wav(self, texte: str) -> bytes:
        with self.lock:
            if not self.pret or self.model is None:
                raise RuntimeError("voix non prête")
            audio = self.synth(texte)
        pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(self.sr))
            w.writeframes(pcm)
        return buf.getvalue()

    def etat(self) -> dict:
        vram = None
        try:
            import torch
            if torch.cuda.is_available():
                vram = round(torch.cuda.memory_reserved() / 2**20)
        except Exception:
            pass
        return {"pret": self.pret, "moteur": self.nom, "device": self.device, "voix": self.voix,
                "erreur": self.erreur, "vram_mo": vram}


def parent_vivant(pid: int) -> bool:
    if pid <= 0:
        return True
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return code.value == 259                          # STILL_ACTIVE


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=5139)
    p.add_argument("--moteur", default="pocket", choices=["pocket", "chatterbox"])
    p.add_argument("--voix", default="estelle")
    p.add_argument("--langue", default="french")
    p.add_argument("--device", default="cpu")
    p.add_argument("--exageration", type=float, default=0.7)
    p.add_argument("--cfg", type=float, default=0.4)
    p.add_argument("--parent", type=int, default=0)
    a = p.parse_args()
    m = Moteur(a)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *args):                 # pas de journal à chaque phrase
            pass

        def _json(self, obj: dict, code: int = 200) -> None:
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path.startswith("/etat"):
                return self._json(m.etat())
            self._json({"erreur": "inconnu"}, 404)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            try:
                if self.path.startswith("/dire"):
                    data = m.wav(str(body.get("texte") or ""))
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if self.path.startswith("/liberer"):
                    m.liberer()
                    return self._json(m.etat())
                if self.path.startswith("/reprendre"):
                    m.reprendre()
                    return self._json(m.etat())
                if self.path.startswith("/quitter"):
                    self._json({"ok": True})
                    threading.Thread(target=lambda: (time.sleep(0.2), os._exit(0)), daemon=True).start()
                    return
                self._json({"erreur": "inconnu"}, 404)
            except Exception as e:
                self._json({"erreur": f"{type(e).__name__}: {e}"}, 503)

    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)

    def charge() -> None:
        try:
            m.charger()
            print(f"[voix-neurale] prête : {m.nom} / {m.voix} sur {m.device}", flush=True)
        except Exception as e:
            m.erreur = f"{type(e).__name__}: {e}"
            print(f"[voix-neurale] chargement impossible : {m.erreur}", flush=True)

    def garde() -> None:
        while True:
            time.sleep(3)
            if not parent_vivant(a.parent):
                os._exit(0)

    threading.Thread(target=charge, daemon=True).start()
    threading.Thread(target=garde, daemon=True).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
