"""Témoin de bascule local <-> Claude, sans phrase : deux petits sons générés par le code (aucun téléchargement).
« claude » : ding doux montant (deux notes) au passage sur Claude, le forfait.
« local »  : deux notes descendantes au retour sur le modèle local.
« grand »  : deux notes graves montantes, le gros modèle a la carte (0.45) ; « petit » : l'inverse, ComfyUI l'a prise.
Fichiers WAV écrits une fois dans data/sons/ ; joués sans attendre, sur un flux de sortie à part (la voix
n'est pas coupée)."""
from __future__ import annotations

import math
import struct
import sys
import wave
from pathlib import Path

RATE = 22050
# (fréquences des notes en Hz, durée d'une note en s) : quinte montante / quarte descendante, très courtes
SONS = {"claude": ((660.0, 990.0), 0.13), "local": ((880.0, 587.3), 0.12),
        "fini": ((784.0, 988.0, 1318.5), 0.11),         # génération du Studio terminée : trois notes montantes
        "grand": ((392.0, 587.3), 0.12), "petit": ((587.3, 392.0), 0.12)}      # le gros modèle arrive / laisse la carte


def dossier() -> Path:
    from . import config
    return config.DATA / "sons"


def chemin(nom: str, volume: float = 0.35) -> Path:
    """Le fichier du son (écrit s'il manque ou si le volume a changé)."""
    v = max(0.0, min(1.0, float(volume)))
    path = dossier() / f"temoin_{nom}_{int(round(v * 100)):03d}.wav"
    if not path.exists():
        ecrire(path, nom, v)
    return path


def echantillons(nom: str, volume: float = 0.35) -> list[int]:
    """Les échantillons 16 bits du son : sinus doux, attaque brève, extinction exponentielle (cloche)."""
    notes, length = SONS[nom]
    peak = 32767 * 0.30 * max(0.0, min(1.0, float(volume)))      # 30 % du plein volume au plus : discret
    out: list[int] = []
    n = int(RATE * length)
    for f in notes:
        for i in range(n):
            t = i / RATE
            env = min(1.0, t / 0.006) * math.exp(-t * 18.0)          # attaque 6 ms, cloche qui s'éteint
            s = math.sin(2 * math.pi * f * t) + 0.25 * math.sin(4 * math.pi * f * t)   # un harmonique : plus rond
            out.append(int(max(-32767, min(32767, peak * env * s / 1.25))))
    out += [0] * int(RATE * 0.03)                                     # petite queue de silence (pas de clic)
    return out


def ecrire(path: Path, nom: str, volume: float = 0.35) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = echantillons(nom, volume)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack(f"<{len(data)}h", *data))
    return path


def jouer(nom: str, config: dict | None = None) -> bool:
    """Joue le son sans bloquer. Rien si cerveau.temoin_sonore est faux, hors Windows, ou sans fenêtre (essais)."""
    import os
    c = (config or {}).get("cerveau") or {}
    if not c.get("temoin_sonore", True) or nom not in SONS:
        return False
    if os.environ.get("JARVIS_SANS_FENETRE") or os.environ.get("JARVIS_SANS_SON") or sys.platform != "win32":
        return False
    volume = float(c.get("temoin_volume", 0.35) or 0)
    if volume <= 0:
        return False
    path = chemin(nom, volume)

    def play() -> None:
        try:                        # flux de sortie à lui : se mêle à la voix sans la couper
            import numpy as np
            import sounddevice as sd
            data = np.array(echantillons(nom, volume), dtype=np.int16)
            with sd.OutputStream(samplerate=RATE, channels=1, dtype="int16") as out:
                out.write(data)
        except Exception:
            try:
                import winsound
                winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
            except Exception as e:
                print(f"[témoin] son impossible : {type(e).__name__}: {e}")
    import threading
    threading.Thread(target=play, daemon=True, name="temoin").start()
    return True
