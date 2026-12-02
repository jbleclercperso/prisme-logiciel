"""Voix : micro, mot de réveil (openWakeWord), reconnaissance (faster-whisper), synthèse (edge-tts / SAPI)."""
from __future__ import annotations

import asyncio
import collections
import hashlib
import os
import queue
import re
import sys
import tempfile
import threading
import time

SR = 16000
FRAME = 1280            # 80 ms : taille attendue par openWakeWord


LEAD = re.compile(r"^\W*(?:(?:h[eé]y?|et|eh|ok|dis|bonjour|salut)\b\W*)?", flags=re.I)
NOT_WAKE = ("jarrive", "jarriv", "jaivu", "jairevu", "jaireçu", "jaurais", "javais", "jaime", "jadore", "jarrete")


def _looks_like_jarvis(letters: str) -> bool:
    """Whisper écrit parfois « Jarvis » de travers : « J'ai revis », « J'ai un vis », « J'en revisse »,
    « Jarvice »… On compare les lettres, sans espaces ni apostrophes, au mot attendu."""
    import difflib
    if not letters or letters.startswith(NOT_WAKE):
        return False
    if letters in ("jarvis", "jarvi", "jarvice", "jarvisse", "djarvis", "jervis", "charvis", "gervis", "jarviz",
                   "jenrevisse", "jenrevis", "jairevis", "jaiunvis", "jarevis", "jaravis", "javise", "javis"):
        return True
    return letters.startswith(("ja", "dja")) and letters.endswith(("vis", "vice", "visse", "viz", "vi")) \
        and difflib.SequenceMatcher(None, letters, "jarvis").ratio() >= 0.7


def find_wake(text: str) -> tuple[bool, str]:
    """Le texte commence-t-il par « Jarvis » (ou « hé Jarvis », « dis Jarvis »…), même mal transcrit ?
    Renvoie aussi la suite de la phrase, qui sert de demande si elle fait au moins deux mots."""
    text = text or ""
    start = LEAD.match(text).end()
    words = list(re.finditer(r"[^\s,.;:!?…]+", text[start:]))
    for n in (3, 2, 1):                                 # « J'en revisse » = 2 mots, « J'ai un vis » = 3
        if len(words) < n:
            continue
        chunk = text[start:start + words[n - 1].end()]
        letters = re.sub(r"[^a-zà-ÿ]", "", chunk.lower())
        letters = letters.translate(str.maketrans("àâäéèêëîïôöùûüç", "aaaeeeeiioouuuc"))
        if _looks_like_jarvis(letters):
            rest = text[start + words[n - 1].end():].lstrip(" ,.;:!?…-").strip()
            return True, rest if len(rest.split()) >= 2 else ""
    return False, ""


DICT_END = re.compile(r"\b(fin de (la )?dictee|dictee terminee|fin de dictee jarvis)\b")


def dictation_prompt(text: str, instruction: str) -> str:
    what = instruction.strip() or ("affiche le texte mis au propre dans une fiche et copie-le dans le "
                                   "presse-papiers")
    return ("[Dictée terminée] Voici mot pour mot ce qu'il vient de dicter, transcrit par reconnaissance vocale "
            f"(il peut rester des erreurs de transcription) :\n\n{text}\n\n"
            "Mets ce texte au propre : ponctuation, majuscules, paragraphes, mots visiblement mal transcrits "
            "corrigés, sans changer le sens ni rien ajouter. Puis fais ceci avec le texte : " + what
            + ". À voix haute, dis seulement en quelques mots ce que tu en as fait.")


def beep(freq: int = 880, ms: int = 120) -> None:
    if sys.platform == "win32":
        import winsound
        try:
            winsound.Beep(freq, ms)
        except RuntimeError:
            pass


def clean_for_speech(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"(?im)^\s*sources?\s*:.*\Z", " ", text, flags=re.S)      # la liste des sources ne se lit pas
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)                    # [titre](lien) -> titre
    text = re.sub(r"https?://\S+", "le lien", text)
    text = re.sub(r"[*_#`>|]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    return " ".join(text.split())


# --------------------------------------------------------------------------- synthèse
def split_sentences(text: str) -> list[str]:
    """Découpe en phrases pour la voix, sans isoler de tout petits morceaux (« Oui. »)."""
    out: list[str] = []
    for piece in re.split(r"(?<=[.!?…])\s+", text.strip()):
        if out and len(piece) < 12:
            out[-1] += " " + piece
        elif piece:
            out.append(piece)
    return out


class Speaker:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.speaking = threading.Event()
        self.stop = threading.Event()        # mis par le raccourci clavier pour couper la parole
        self._sapi = None
        self._mixer = None

    def _clip(self, text: str) -> tuple[str, bool]:
        """Fichier son d'une phrase. Les phrases courtes (« C'est fait. ») sont gardées sur le disque : la
        fois suivante elles partent tout de suite, sans passer par Internet. Renvoie (chemin, à effacer)."""
        import edge_tts
        voice, rate = self.cfg["tts_voix"], self.cfg.get("tts_vitesse", "+0%")
        keep = len(text) <= 60
        if keep:
            from . import config as _config
            folder = _config.DATA / "voix_cache"
            folder.mkdir(parents=True, exist_ok=True)
            path = str(folder / (hashlib.sha1(f"{voice}|{rate}|{text}".encode()).hexdigest()[:20] + ".mp3"))
            if os.path.exists(path) and os.path.getsize(path) > 500:
                return path, False
        else:
            fd, path = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
        try:
            asyncio.run(edge_tts.Communicate(text, voice, rate=rate).save(path))
        except BaseException:
            try:
                os.remove(path)
            except OSError:
                pass
            raise
        return path, not keep

    def _play(self, path: str) -> None:
        import pygame
        if self._mixer is None:
            pygame.mixer.init()
            self._mixer = pygame.mixer
        self._mixer.music.load(path)
        self._mixer.music.play()
        while self._mixer.music.get_busy():
            if self.stop.is_set():
                self._mixer.music.stop()
                break
            time.sleep(0.03)
        self._mixer.music.unload()

    def _edge(self, text: str) -> None:
        """Dit le texte phrase par phrase : la première part dès qu'elle est prête, les suivantes se
        préparent pendant qu'elle est dite."""
        parts = split_sentences(text)
        ready: queue.Queue = queue.Queue()

        def prepare() -> None:
            for part in parts:
                if self.stop.is_set():
                    break
                try:
                    ready.put(self._clip(part))
                except Exception as e:
                    ready.put(e)
                    return
            ready.put(None)

        threading.Thread(target=prepare, daemon=True).start()
        said = 0
        while True:
            item = ready.get()
            if item is None:
                return
            if isinstance(item, Exception):
                if said:                                        # coupure en cours de route : la suite par la voix Windows
                    self._sapi_say(" ".join(parts[said:]))
                    return
                raise item
            path, temporary = item
            try:
                if not self.stop.is_set():
                    self._play(path)
            finally:
                if temporary:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            said += 1

    def _sapi_say(self, text: str) -> None:
        import pyttsx3
        if self._sapi is None:
            self._sapi = pyttsx3.init()
            french = [v for v in self._sapi.getProperty("voices") if "fr" in (v.id + v.name).lower()]
            women = [v for v in french if any(n in v.name.lower() for n in ("hortense", "julie", "denise", "female"))]
            if women or french:
                self._sapi.setProperty("voice", (women or french)[0].id)
            self._sapi.setProperty("rate", 185)
        self._sapi.say(text)
        self._sapi.runAndWait()

    def say(self, text: str) -> None:
        text = clean_for_speech(text)
        if not text:
            return
        self.stop.clear()
        self.speaking.set()
        try:
            if self.cfg.get("tts", "edge") == "edge":
                try:
                    self._edge(text)
                    return
                except Exception as e:      # pas d'Internet, etc. : repli sur la voix Windows
                    print(f"[voix] edge-tts indisponible ({e}), repli sur la voix Windows.")
            self._sapi_say(text)
        except Exception as e:
            print(f"[voix] synthèse impossible : {e}")
        finally:
            time.sleep(0.25)                # laisse l'écho retomber avant de réécouter
            self.speaking.clear()


# --------------------------------------------------------------------------- écoute
class Listener:
    def __init__(self, cfg: dict, speaker: Speaker):
        import numpy as np
        import sounddevice as sd
        self.np, self.cfg, self.speaker = np, cfg, speaker
        self.q: queue.Queue = queue.Queue()
        self.noise = 150.0                  # niveau de bruit ambiant (RMS int16), ajusté en continu
        self.hotkey = threading.Event()
        self.pending = ""                   # demande déjà entendue avec le mot de réveil
        self.cancel = threading.Event()     # mis quand la demande arrive par le clavier : on arrête d'écouter
        self.on_level = None                # fonction(niveau 0..1) : anime l'interface
        self._loud = False
        self.on_wake = None                 # fonction() appelée à l'instant où le réveil est reconnu
        self._keep = False                  # après un réveil : garder ce qui a été dit pendant la reconnaissance
        self.stream = sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=FRAME,
                                     device=cfg.get("micro"), callback=self._callback)
        self.stream.start()

        from faster_whisper import WhisperModel
        device = cfg.get("whisper_device", "cpu")
        print(f"[voix] chargement de Whisper '{cfg['whisper_modele']}' (1er lancement : téléchargement)...")
        self.whisper = WhisperModel(cfg["whisper_modele"], device=device,
                                    compute_type="float16" if device == "cuda" else "int8")
        self.fast = None                    # petit modèle réservé au réveil : répond en une fraction de seconde
        quick = str(cfg.get("whisper_reveil", "base") or "")
        if quick and quick != cfg["whisper_modele"]:
            try:
                self.fast = WhisperModel(quick, device=device, compute_type="float16" if device == "cuda" else "int8")
            except Exception as e:
                print(f"[voix] modèle de réveil rapide '{quick}' indisponible ({e}) : réveil par le modèle principal.")
        self.wake = None
        self.wake_name = "hey_jarvis"       # détecteur dédié, gardé en plus de la reconnaissance du mot « Jarvis »
        try:
            self.wake = load_wake_model(self.wake_name)
        except Exception as e:
            print(f"[voix] modèle « Hey Jarvis » indisponible ({e}) : repli sur la détection du mot "
                  "« Jarvis » par Whisper (dites « Jarvis, ... »).")
        try:
            import keyboard
            keyboard.add_hotkey(cfg.get("raccourci", "ctrl+alt+j"), self._on_hotkey)
        except Exception as e:
            print(f"[voix] raccourci clavier indisponible ({e}).")

    def _on_hotkey(self) -> None:
        if self.speaker.speaking.is_set():
            self.speaker.stop.set()         # pendant qu'il parle : le raccourci le fait taire
        self.hotkey.set()

    def _callback(self, indata, frames, t, status) -> None:
        if not self.speaker.speaking.is_set():      # Jarvis ne s'écoute pas parler
            frame = indata[:, 0].copy()
            self.q.put(frame)
            if self.on_level is not None:
                level = min(1.0, max(0.0, self._rms(frame) - self.noise) / 2500.0)
                if level > 0.04 or self._loud:      # rien à envoyer pendant les silences
                    self._loud = level > 0.04
                    try:
                        self.on_level(level)
                    except Exception:
                        pass

    def _flush(self) -> None:
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break

    def _rms(self, frame) -> float:
        return float(self.np.sqrt(self.np.mean(frame.astype("float32") ** 2)))

    def _woken(self, how: str) -> str:
        self._keep = True
        if self.on_wake is not None:
            try:
                self.on_wake()
            except Exception:
                pass
        return how

    def quick_text(self, audio) -> str:
        """Transcription éclair pour le réveil : petit modèle, sans recherche ni filtrage."""
        model = self.fast or self.whisper
        options = dict(language="fr", beam_size=1, without_timestamps=True, condition_on_previous_text=False)
        try:
            segments, _ = model.transcribe(audio, hotwords="Jarvis", **options)
        except TypeError:
            segments, _ = model.transcribe(audio, **options)
        return " ".join(s.text.strip() for s in segments).strip()

    def spot_wake(self, audio) -> tuple[bool, str]:
        """Le mot de réveil est-il au début de ce qui vient d'être dit ? Essai éclair d'abord ; si le petit
        modèle ne l'a pas entendu, le modèle principal réécoute le début (2,5 s au plus)."""
        t0 = time.time()
        found, rest = find_wake(self.quick_text(audio)) if self.fast else (False, "")
        how = "rapide"
        if not found:
            how = "principal"
            found, rest = find_wake(self.transcribe(audio[:int(SR * 2.5)], hotwords="Jarvis"))
            if found and len(audio) > SR * 2.5:
                rest = "?"                                      # la suite n'a pas été transcrite
        if not found:
            return False, ""
        print(f"[voix] réveil reconnu en {(time.time() - t0) * 1000:.0f} ms (modèle {how}).")
        if self.on_wake is not None:                            # l'interface réagit tout de suite
            try:
                self.on_wake()
            except Exception:
                pass
        if rest and len(audio) > SR * 1.4:                      # une demande suit : le modèle principal la relit
            again, better = find_wake(self.transcribe(audio, hotwords="Jarvis"))
            rest = better if again else ("" if rest == "?" else rest)
        elif rest == "?":
            rest = ""
        return True, rest

    def wait_for_wake(self) -> str:
        """Bloque jusqu'au réveil. Trois façons de la réveiller, en même temps : dire « Jarvis » (seul ou en
        tête de phrase, reconnu par Whisper), dire « Hey Jarvis » (détecteur dédié), ou le raccourci / le clic
        sur la forme. Renvoie 'mot' ou 'raccourci'."""
        np = self.np
        self._flush()
        self.hotkey.clear()
        self.cancel.clear()
        if self.wake:
            self.wake.reset()
        threshold = float(self.cfg.get("seuil_reveil", 0.5))
        by_name = str(self.cfg.get("mot_reveil", "jarvis")).lower() != "hey_jarvis"     # « Jarvis » tout court
        pre = collections.deque(maxlen=4)
        chunks, quiet, speaking = [], 0, False
        while True:
            if self.hotkey.is_set():
                self.hotkey.clear()
                return self._woken("raccourci")
            try:
                frame = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            level = self._rms(frame)
            if self.wake:
                scores = self.wake.predict(frame)
                if max(scores.values()) >= threshold:
                    self.wake.reset()
                    return self._woken("mot")
            if not by_name:
                self.noise = 0.97 * self.noise + 0.03 * level
                continue
            limit = max(350.0, self.noise * 3.0)
            if not speaking:
                pre.append(frame)
                if level > limit:
                    speaking, quiet, chunks = True, 0, list(pre)
                else:
                    self.noise = 0.97 * self.noise + 0.03 * level
                continue
            chunks.append(frame)
            quiet = quiet + 1 if level < limit else 0
            seconds = len(chunks) * FRAME / SR
            spoken = seconds - quiet * FRAME / SR
            enough = 4 if spoken < 1.3 else 8                   # « Jarvis » seul : 0,3 s de silence suffisent
            if quiet < enough and seconds < 12:                 # sinon on attend la fin de la phrase (0,6 s)
                continue
            speaking = False
            if seconds < 0.4:
                continue
            audio = np.concatenate(chunks).astype("float32") / 32768.0
            found, rest = self.spot_wake(audio)
            if found:
                self.pending = rest
                self._keep = True
                return "mot"

    def record(self, start_timeout: float = 6.0, max_seconds: float = 30.0, silence: float | None = None):
        """Enregistre une phrase. Renvoie l'audio (float32) ou None si personne n'a parlé."""
        np = self.np
        if self._keep:                                          # juste après le réveil : il a peut-être déjà enchaîné
            self._keep = False
        else:
            self._flush()
        threshold = max(350.0, self.noise * 3.0)
        silence_frames = int(float(silence if silence else self.cfg.get("silence_fin", 1.0)) * SR / FRAME)
        pre = collections.deque(maxlen=5)
        chunks, started, quiet, loud = [], False, 0, 0
        t0 = time.time()
        while True:
            if self.cancel.is_set():
                return None
            try:
                frame = self.q.get(timeout=0.5)
            except queue.Empty:
                if time.time() - t0 > start_timeout + max_seconds:
                    break
                continue
            level = self._rms(frame)
            if not started:
                pre.append(frame)
                loud = loud + 1 if level > threshold else 0
                if loud >= 2:
                    started = True
                    chunks.extend(pre)
                elif time.time() - t0 > start_timeout:
                    return None
            else:
                chunks.append(frame)
                quiet = quiet + 1 if level < threshold else 0
                if quiet >= silence_frames or len(chunks) * FRAME / SR > max_seconds:
                    break
        if not chunks:
            return None
        return np.concatenate(chunks).astype("float32") / 32768.0

    def transcribe(self, audio, strict: bool = False, hotwords: str | None = None) -> str:
        """Texte reconnu, ou "" si ce n'est pas de la parole nette. strict = écoute sans mot de réveil
        (suite de conversation) : on exige une transcription sûre, sinon on ignore."""
        if len(audio) < SR * 0.35:
            return ""
        options = dict(language="fr", beam_size=5, vad_filter=True, condition_on_previous_text=False)
        try:
            segments, _ = self.whisper.transcribe(audio, hotwords=hotwords, **options) if hotwords \
                else self.whisper.transcribe(audio, **options)
        except TypeError:                                       # version de Whisper sans l'option hotwords
            segments, _ = self.whisper.transcribe(audio, **options)
        floor = -0.75 if strict else -1.1
        kept = [s for s in segments if s.no_speech_prob < 0.5 and s.avg_logprob > floor
                and s.compression_ratio < 2.4]
        text = " ".join(s.text.strip() for s in kept).strip()
        # phrases que Whisper invente sur du silence ou de la musique
        if re.search(r"sous-titr|merci d'avoir regard|abonnez-vous|amara\.org|^\W*$", text, flags=re.I):
            return ""
        if strict and len(text.split()) < 2:
            return ""
        return text

    def listen(self, start_timeout: float = 6.0, strict: bool = False) -> str:
        if self.pending:
            text, self.pending = self.pending, ""
            return text
        audio = self.record(start_timeout=start_timeout)
        return self.transcribe(audio, strict, hotwords="Jarvis") if audio is not None else ""

    def dictate(self) -> str:
        """Dictée longue : écoute phrase après phrase, en tolérant les pauses, jusqu'à « fin de dictée »
        (ou vingt secondes de silence). Renvoie tout le texte dicté."""
        from .core import plain
        parts = []
        while True:
            audio = self.record(start_timeout=20.0, max_seconds=120.0, silence=2.5)
            if audio is None:
                break
            text = self.transcribe(audio)
            if not text:
                continue
            end = DICT_END.search(plain(text))
            if end:
                kept = text[:len(text) - (len(plain(text)) - end.start())].strip() if end.start() else ""
                if kept:
                    parts.append(kept)
                break
            parts.append(text)
        return " ".join(parts).strip()

    def close(self) -> None:
        self.stream.stop()
        self.stream.close()


def load_wake_model(name: str, loader=None, downloader=None, folder=None):
    """Charge le modèle du mot de réveil. Si un fichier s'est mal téléchargé (coupure réseau), il est
    illisible et le resterait à jamais : on efface alors les fichiers du modèle et on recommence une fois."""
    import glob
    if loader is None:
        import openwakeword
        from openwakeword.model import Model
        loader = lambda: Model(wakeword_models=[name], inference_framework="onnx")  # noqa: E731
        downloader = lambda: openwakeword.utils.download_models([name])  # noqa: E731
        folder = os.path.join(os.path.dirname(openwakeword.__file__), "resources", "models")
    try:
        downloader()
    except Exception:
        pass
    try:
        return loader()
    except Exception as first:
        print(f"[voix] modèle du mot de réveil illisible ({type(first).__name__}) : nouveau téléchargement.")
        for path in glob.glob(os.path.join(folder, "*.onnx")) + glob.glob(os.path.join(folder, "*.tflite")):
            try:
                os.remove(path)
            except OSError:
                pass
        downloader()
        return loader()


def decode_file(path: str):
    """Décode un fichier audio (mp3, ogg, wav...) en float32 mono 16 kHz."""
    import av
    import numpy as np
    chunks = []
    with av.open(path) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SR)
        for frame in container.decode(audio=0):
            chunks += [f.to_ndarray().reshape(-1) for f in resampler.resample(frame)]
        try:
            chunks += [f.to_ndarray().reshape(-1) for f in resampler.resample(None)]
        except Exception:
            pass
    if not chunks:
        return np.zeros(0, dtype="float32")
    return np.concatenate(chunks).astype("float32") / 32768.0


def list_microphones() -> str:
    import sounddevice as sd
    lines = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            lines.append(f"{i} : {d['name']}")
    return "\n".join(lines)
