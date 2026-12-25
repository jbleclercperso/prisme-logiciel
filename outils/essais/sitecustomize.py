"""Chargé d'office par les tests lancés sous Windows (outils/tests_paralleles.py), jamais par Jarvis.
Windows réessaie deux secondes un port local où personne n'écoute ; Ollama et ComfyUI manquent sur la machine d'essai, et
chaque demande payait ces deux secondes plusieurs fois : des séries entières dépassaient leur délai. Ici, refus en 0,3 s.
Et si une série se fige quand même, elle dit où."""
import faulthandler
import os
import socket

_connect = socket.socket.connect


def connect(self, adresse):
    if isinstance(adresse, tuple) and adresse and adresse[0] in ("127.0.0.1", "localhost", "::1"):
        avant = self.gettimeout()
        if avant is None or avant > 0.3:
            self.settimeout(0.3)
            try:
                return _connect(self, adresse)
            except TimeoutError:
                raise ConnectionRefusedError(10061, "personne n'écoute sur ce port local") from None
            finally:
                self.settimeout(avant)
    return _connect(self, adresse)


socket.socket.connect = connect
if os.environ.get("JARVIS_FIGE_S"):
    faulthandler.dump_traceback_later(float(os.environ["JARVIS_FIGE_S"]), repeat=True, exit=False)     # plusieurs relevés : ce qui revient est ce qui traîne
