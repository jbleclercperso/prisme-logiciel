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


# sortie du son : la télé (HDMI) devient vite la sortie par défaut de Windows ; si elle est éteinte ou sur une autre
# entrée, Jarvis parle dans le vide (19/12 : « je ne l'entends plus »). voix.sortie = auto évite alors la télé.
TV_SORTIE = re.compile(r"hdmi|display ?audio|displayport|high definition audio|\btv\b|t[eé]l[eé]|moniteur|monitor", re.I)
PC_SORTIE = re.compile(r"haut.?parleur|speaker|casque|headphone|headset|[eé]couteur|realtek|usb audio", re.I)


def choisir_sortie(noms: list[str], defaut: str, voulu: str = "auto") -> str | None:
    """Le nom de l'appareil où parler, ou None (sortie par défaut de Windows).
    voulu : auto | haut-parleurs | tv | un morceau du nom d'un appareil."""
    noms = [n for n in noms if n]
    v = str(voulu or "auto").strip().lower()
    pc = [n for n in noms if not TV_SORTIE.search(n)]
    pc = [n for n in pc if PC_SORTIE.search(n)] + [n for n in pc if not PC_SORTIE.search(n)]
    tv = [n for n in noms if TV_SORTIE.search(n)]
    if v in ("auto", "", "defaut", "none", "null"):
        return pc[0] if defaut and TV_SORTIE.search(defaut) and pc else None
    if v in ("haut-parleurs", "haut parleurs", "hautparleurs", "pc", "ordinateur", "casque", "speakers"):
        return pc[0] if pc else None
    if v in ("tv", "tele", "télé", "television", "télévision", "hdmi", "ecran", "écran"):
        return tv[0] if tv else None
    return next((n for n in noms if v in n.lower()), None)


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


def find_wake(text: str, partout: bool = False) -> tuple[bool, str]:
    """Le texte commence-t-il par « Jarvis » (ou « hé Jarvis », « dis Jarvis »…), même mal transcrit ?
    partout=True : « Jarvis » n'importe où dans la phrase (« bon, Jarvis, ouvre… », bruit de la télé avant).
    Renvoie aussi la suite de la phrase, qui sert de demande si elle fait au moins deux mots."""
    text = text or ""
    start = LEAD.match(text).end()
    words = list(re.finditer(r"[^\s,.;:!?…]+", text[start:]))
    firsts = range(len(words)) if partout else range(min(1, len(words)))
    for i in firsts:
        for n in (3, 2, 1):                             # « J'en revisse » = 2 mots, « J'ai un vis » = 3
            if len(words) < i + n:
                continue
            chunk = text[start + words[i].start():start + words[i + n - 1].end()]
            letters = re.sub(r"[^a-zà-ÿ]", "", chunk.lower())
            letters = letters.translate(str.maketrans("àâäéèêëîïôöùûüç", "aaaeeeeiioouuuc"))
            if _looks_like_jarvis(letters):
                rest = text[start + words[i + n - 1].end():].lstrip(" ,.;:!?…-").strip()
                return True, rest if len(rest.split()) >= 2 else ""
    return False, ""


def plancher(noise: float, cfg: dict | None = None) -> float:
    """Niveau à partir duquel on considère qu'il parle (RMS int16) : 4 fois le bruit de la pièce, au moins
    voix.seuil_micro (120). Le plancher fixe de 350 d'avant laissait passer sa voix quand il est loin du micro
    d'un portable (pièce calme mesurée le 19/12 : bruit 10)."""
    try:
        mini = float((cfg or {}).get("seuil_micro", 120) or 120)
    except (TypeError, ValueError):
        mini = 120.0
    return max(mini, noise * 4.0)


# mots seuls acceptés en conversation ouverte (sans mot de réveil) : réponses et ordres courants
SHORT_OK = set("oui non merci ok d'accord daccord stop arrete annule continue ensuite suivant precedent pause "
               "encore exactement parfait voila bien super vas-y".split())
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


class SentenceFeed:
    """Reçoit la réponse morceau par morceau, pendant que Claude l'écrit, et livre des phrases complètes à
    la voix. Itérable : on y lit les phrases jusqu'à la fermeture. La liste des sources n'est jamais dite."""

    BOUND = re.compile(r"[.!?…](?=\s)|\n")
    CLAUSE = re.compile(r"[,;:](?=\s)")
    PREMIER = 70                # au-delà, la première phrase est dite en deux fois (coupée à une virgule)
    SOURCES = re.compile(r"(?im)(?:^|\n)[\s*_#]*sources?[\s*_]*:")

    def __init__(self, minimum: int = 12):
        self.buf, self.minimum = "", minimum
        self.q: queue.Queue = queue.Queue()
        self.pieces: list[str] = []
        self.muted = self.closed = False
        self._lock = threading.Lock()

    def feed(self, chunk: str) -> None:
        with self._lock:
            if self.muted or self.closed or not chunk:
                return
            self.buf += chunk
            cut = self.SOURCES.search(self.buf)
            if cut:
                self.buf, self.muted = self.buf[:cut.start()], True
            while self.buf.count("```") % 2 == 0:          # pas de coupe au milieu d'un bloc de code
                m = self.BOUND.search(self.buf, min(self.minimum, len(self.buf)))
                if not self.pieces and (m.end() > self.PREMIER if m else len(self.buf) >= self.PREMIER):
                    m = self.CLAUSE.search(self.buf[:self.PREMIER], 20) or m
                    # premier morceau court (jusqu'à la première virgule) : la voix part en ≈ 1,5 s au lieu
                    # d'attendre la synthèse d'une longue phrase entière (4 s mesurées avec Edge le 19/12)
                if not m:
                    break
                self._emit(self.buf[:m.end()])
                self.buf = self.buf[m.end():]
            if self.muted:
                self._emit(self.buf)
                self.buf = ""

    def _emit(self, piece: str) -> None:
        if clean_for_speech(piece):
            self.pieces.append(piece)
            self.q.put(piece)

    def close(self) -> None:
        with self._lock:
            if self.closed:
                return
            if not self.muted:
                self._emit(self.buf)
            self.buf, self.closed = "", True
            self.q.put(None)

    def text(self) -> str:
        return " ".join(self.pieces)

    def __iter__(self):
        while True:
            piece = self.q.get()
            if piece is None:
                return
            yield piece


class Speaker:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.talk = threading.RLock()        # une seule voix à la fois (réponse en flux, question, notification)
        self.speaking = threading.Event()
        self.stop = threading.Event()        # mis par le raccourci ou par la voix (« stop ») pour couper la parole
        self.recent = collections.deque(maxlen=2)   # dernières phrases dites : ce que le micro entend d'elle
        self._sapi = None
        self._mixer = None
        self._sortie = None                  # (réglage voix.sortie, appareil choisi) du mélangeur ouvert
        self.prechauffer()

    def sortie(self) -> str | None:
        """Ouvre (ou rouvre si voix.sortie a changé) le mélangeur sur la bonne sortie. Renvoie l'appareil choisi."""
        import pygame
        voulu = str(self.cfg.get("sortie", "auto") or "auto")
        if self._mixer is not None and self._sortie and self._sortie[0] == voulu:
            return self._sortie[1]
        appareil = None
        try:
            if self._mixer is not None:
                pygame.mixer.quit()
            pygame.mixer.init()
            from pygame._sdl2 import audio as sdl_audio
            noms = list(sdl_audio.get_audio_device_names(False))
            pygame.mixer.quit()
            try:
                import sounddevice as sd
                defaut = str(sd.query_devices(kind="output")["name"])
            except Exception:
                defaut = ""
            appareil = choisir_sortie(noms, defaut, voulu)
            pygame.mixer.init(devicename=appareil) if appareil else pygame.mixer.init()
            if appareil or voulu != "auto":
                print(f"[voix] sortie du son : {appareil or 'défaut de Windows'} (réglage {voulu}, défaut {defaut or '?'})")
        except Exception as e:
            print(f"[voix] sortie {voulu} impossible ({type(e).__name__}: {e}) : sortie par défaut")
            appareil = None
            try:
                pygame.mixer.init()
            except Exception:
                pass
        self._mixer = pygame.mixer
        self._sortie = (voulu, appareil)
        return appareil

    def volume(self) -> float:
        """Volume de sa voix (voix.volume, 0 à 100), de 0.0 à 1.0 : indépendant du volume de Windows."""
        try:
            return max(0.0, min(1.0, float(self.cfg.get("volume", 100)) / 100.0))
        except (TypeError, ValueError):
            return 1.0

    def _engine(self) -> str:
        """Voix en service : piper (locale) tant qu'elle marche, sinon edge, sinon sapi (voix Windows)."""
        want = str(self.cfg.get("tts_moteur") or self.cfg.get("tts", "edge") or "edge").lower()
        if want == "piper" and getattr(self, "_piper_broken", False):
            return "edge"
        if want in ("local_neural", "neural", "neurale"):   # 0.40 : voix neuronale locale, repli Edge phrase par phrase
            return "local_neural"
        return want if want in ("edge", "piper") else "sapi"

    def _neural(self):
        """Voix neuronale locale (tts_neural.py), lancée en fond à la première demande."""
        if getattr(self, "_neural_voice", None) is None:
            from .tts_neural import NeuralVoice
            self._neural_voice = NeuralVoice(self.cfg)
        return self._neural_voice

    def prechauffer(self) -> None:
        """Démarre la voix neuronale en fond (son chargement prend quelques secondes) : Edge parle en attendant."""
        if self._engine() == "local_neural":
            threading.Thread(target=lambda: self._neural().demarrer(), daemon=True, name="voix-neurale").start()

    def _piper_clip(self, text: str) -> tuple[str, bool]:
        """Phrase dite par Piper, sur ce PC, sans Internet. Fichier WAV ; phrases courtes gardées en cache."""
        if getattr(self, "_piper", None) is None:
            self._piper = load_piper(self.cfg)
        voice, rate = str(self.cfg.get("tts_voix_locale", PIPER_VOICE)), self.cfg.get("tts_vitesse", "+0%")
        keep = len(text) <= 60
        if keep:
            from . import config as _config
            folder = _config.DATA / "voix_cache"
            folder.mkdir(parents=True, exist_ok=True)
            path = str(folder / (hashlib.sha1(f"piper|{voice}|{rate}|{text}".encode()).hexdigest()[:20] + ".wav"))
            if os.path.exists(path) and os.path.getsize(path) > 500:
                return path, False
        else:
            fd, path = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
        try:
            piper_to_wav(self._piper, text, path, rate)
        except BaseException:
            try:
                os.remove(path)
            except OSError:
                pass
            raise
        return path, not keep

    def _clip(self, text: str) -> tuple[str, bool]:
        """Fichier son d'une phrase (Piper si la voix locale est choisie et marche, sinon Edge)."""
        if self._engine() == "local_neural":
            try:
                return self._neural().clip(text)
            except Exception as e:                      # pas prête, en panne, carte prise par ComfyUI : Edge
                if self._neural().repli_signale(str(e)):
                    print(f"[voix] voix neuronale indisponible ({e}) : repli sur Edge.")
        if self._engine() == "piper":
            try:
                return self._piper_clip(text)
            except Exception as e:
                self._piper_broken = True
                print(f"[voix] voix locale Piper indisponible ({type(e).__name__}: {e}) : repli sur Edge.")
        return self._edge_clip(text)

    def _edge_clip(self, text: str) -> tuple[str, bool]:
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
            async def synth() -> None:              # 0.44 : jamais plus de 6 s (12 s vus chez JB), sinon voix Windows
                await asyncio.wait_for(edge_tts.Communicate(text, voice, rate=rate).save(path), 6.0)
            asyncio.run(synth())
        except BaseException:
            try:
                os.remove(path)
            except OSError:
                pass
            raise
        return path, not keep

    def _play(self, path: str) -> None:
        self.sortie()
        self._mixer.music.load(path)
        self._mixer.music.set_volume(self.volume())
        self._mixer.music.play()
        from . import chrono
        chrono.premier_son()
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
                    self._note(parts[said])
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
        self._note(text)
        try:
            self._sapi.setProperty("volume", self.volume())
        except Exception:
            pass
        self._sapi.say(text)
        from . import chrono
        chrono.premier_son()
        self._sapi.runAndWait()

    def muted(self) -> bool:
        """Voix coupée (voix.muet) : les réponses sont seulement écrites."""
        return bool(self.cfg.get("muet"))

    def say(self, text: str) -> None:
        text = clean_for_speech(text)
        if not text or self.muted():
            return
        with self.talk:
            self.stop.clear()
            self.speaking.set()
            try:
                if self._engine() != "sapi":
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

    def _note(self, text: str) -> None:
        if getattr(self, "recent", None) is None:
            self.recent = collections.deque(maxlen=2)
        self.recent.append(text)

    def said(self) -> str:
        """Ce qu'elle est en train de dire (les deux dernières phrases) : sert à reconnaître son propre écho."""
        return " ".join(getattr(self, "recent", None) or ())

    def say_stream(self, pieces, on_start=None) -> int:
        """Dit les phrases à mesure qu'elles arrivent (pieces peut attendre : la réponse s'écrit encore). La
        suivante se prépare pendant que la précédente est dite. Le micro n'est coupé que pendant qu'elle
        parle vraiment : une question posée entre deux phrases (oui / non) reste audible. Renvoie le nombre
        de phrases dites."""
        self.stop.clear()
        ready: queue.Queue = queue.Queue()

        def prepare() -> None:
            broken = self._engine() == "sapi"
            for piece in pieces:
                text = clean_for_speech(piece)
                if not text or self.stop.is_set() or self.muted():
                    continue
                if not broken:
                    try:
                        ready.put(("clip", text, self._clip(text)))
                        continue
                    except Exception as e:
                        print(f"[voix] edge-tts indisponible ({e}), suite par la voix Windows.")
                        broken = True
                ready.put(("sapi", text, None))
            ready.put(None)

        threading.Thread(target=prepare, daemon=True).start()
        said = 0
        while True:
            item = ready.get()
            if item is None:
                if self.speaking.is_set():
                    time.sleep(0.25)
                    self.speaking.clear()
                return said
            kind, text, clip = item
            with self.talk:
                try:
                    if not self.stop.is_set():
                        if not said and on_start is not None:
                            on_start()
                        self.speaking.set()
                        if kind == "clip":
                            self._note(text)
                            self._play(clip[0])
                        else:
                            self._sapi_say(text)
                        said += 1
                except Exception as e:
                    print(f"[voix] synthèse impossible : {e}")
                finally:
                    if kind == "clip" and clip[1]:
                        try:
                            os.remove(clip[0])
                        except OSError:
                            pass
                    if ready.empty():
                        time.sleep(0.25)        # l'écho retombe ; s'il reste à dire, le micro reste coupé
                        if ready.empty():
                            self.speaking.clear()    # Claude travaille encore : micro rouvert (question oui / non)


# --------------------------------------------------------------------------- écoute
class Listener:
    # valeurs d'attente (un Listener monté à la main dans les essais n'a pas de micro)
    ptt = threading.Event()
    ring: collections.deque = collections.deque(maxlen=6)
    live = None
    on_partial = None
    prefix = ""
    keys = None
    _fin_parole = 0.0                       # dernier instant où elle parlait (time.monotonic) : filtre « adressé »

    def __init__(self, cfg: dict, speaker: Speaker):
        import numpy as np
        import sounddevice as sd
        self.np, self.cfg, self.speaker = np, cfg, speaker
        self.q: queue.Queue = queue.Queue()
        self.noise = 30.0                   # niveau de bruit ambiant (RMS int16), ajusté en continu
        self.hotkey = threading.Event()
        self.pending = ""                   # demande déjà entendue avec le mot de réveil
        self.cancel = threading.Event()     # mis quand la demande arrive par le clavier : on arrête d'écouter
        self.on_level = None                # fonction(niveau 0..1) : anime l'interface
        self._loud = False
        self.on_wake = None                 # fonction() appelée à l'instant où le réveil est reconnu
        self._keep = False                  # après un réveil : garder ce qui a été dit pendant la reconnaissance
        self.watch = False                  # une demande est en cours : on guette « stop » même quand elle se tait
        self.cut = None                     # coupure à la voix en attente : {kind, text, said, t}
        self.on_cut = None                  # fonction(genre, texte entendu) appelée à l'instant de la coupure
        self._recording = False
        self.barge = None
        self.ptt = threading.Event()        # appui-pour-parler : la touche (ou le bouton de la fenêtre) est tenue
        self.ring = collections.deque(maxlen=6)     # la dernière demi-seconde, pour ne pas perdre le premier mot
        self.on_partial = None              # fonction(texte) : ce qui est compris pendant qu'il parle encore
        self.live = None
        self.prefix = ""
        self.keys = None
        self.stream = sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=FRAME,
                                     device=cfg.get("micro"), callback=self._callback)
        self.stream.start()

        self.whisper, self.device, self.model_name = load_whisper(cfg)
        self.fast = None                    # petit modèle réservé au réveil : répond en une fraction de seconde
        quick = str(cfg.get("whisper_reveil", "base") or "")
        if quick and quick != self.model_name:
            try:
                from faster_whisper import WhisperModel
                self.fast = WhisperModel(quick, device=self.device, compute_type=_compute(self.device))
            except Exception as e:
                print(f"[voix] modèle de réveil rapide '{quick}' indisponible ({e}) : réveil par le modèle principal.")
        if cfg.get("coupure", True):        # écoute pendant qu'elle parle : un mot suffit à la couper
            self.barge = BargeIn(cfg, self.cut_text, self._cut, said=speaker.said)
        self.vad = EndDetector.create(cfg)  # détecteur de voix : fin de phrase sans attendre 1,3 s de silence
        from . import ecoute
        self.live = ecoute.Live(self.live_text, self._partial)     # ce qu'elle comprend, affiché pendant qu'il parle
        combo = str(cfg.get("appui_parler", "") or "").strip()
        if combo:                           # appui-pour-parler : tenir la touche, parler, relâcher
            self.keys = ecoute.KeyWatch(combo, self.hold)
            if not self.keys.start():
                print(f"[voix] appui-pour-parler « {combo} » indisponible (touche inconnue ou autre système).")
                self.keys = None
        self.last: dict = {}                # mesures de la dernière phrase (chronomètre)
        self.wake = None
        self.wake_name = "hey_jarvis"       # détecteur dédié, gardé en plus de la reconnaissance du mot « Jarvis »
        try:
            self.wake = load_wake_model(self.wake_name)
        except Exception as e:
            print(f"[voix] modèle « Hey Jarvis » indisponible ({e}) : repli sur la détection du mot "
                  "« Jarvis » par Whisper (dites « Jarvis, ... »).")
        combo = cfg.get("raccourci", "ctrl+alt+j")
        if not ecoute.native_hotkey(combo, self._on_hotkey):
            try:
                import keyboard
                keyboard.add_hotkey(combo, self._on_hotkey)
            except Exception as e:
                print(f"[voix] raccourci clavier indisponible ({e}).")

    def _on_hotkey(self) -> None:
        if self.speaker.speaking.is_set():
            self.speaker.stop.set()         # pendant qu'il parle : le raccourci le fait taire
        self.hotkey.set()

    def hold(self, on: bool) -> None:
        """Appui-pour-parler : tenu = elle écoute sans mot de réveil ni fin de phrase ; relâché = c'est dit."""
        if on:
            if self.speaker.speaking.is_set():
                self.speaker.stop.set()     # il prend la parole : elle se tait
            self.ptt.set()
        else:
            self.ptt.clear()

    def _partial(self, text: str) -> None:
        if self.on_partial is not None:
            try:
                self.on_partial(text)
            except Exception:
                pass

    def live_text(self, audio) -> str:
        """Transcription rapide de ce qui est en train d'être dit (affichage seulement : le texte retenu est
        celui de la transcription finale). Sur la carte, le grand modèle ; sur le processeur, le petit."""
        model = self.whisper if self.device == "cuda" or self.fast is None else self.fast
        options = dict(language="fr", beam_size=1, without_timestamps=True, condition_on_previous_text=False,
                       vad_filter=True)
        segments, _ = model.transcribe(audio, **options)
        text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.6).strip()
        return "" if re.search(r"sous-titr|merci d'avoir regard|abonnez-vous|amara\.org|^\W*$", text, flags=re.I) else text

    def _callback(self, indata, frames, t, status) -> None:
        speaking = self.speaker.speaking.is_set()
        if speaking:
            self._fin_parole = time.monotonic()
        cut = self.cut
        if cut is not None:                         # il vient de la couper : tout ce qu'il dit ensuite est gardé
            age = time.monotonic() - cut["t"]
            if age < 180 and not (speaking and age > 1.5):
                self.q.put(indata[:, 0].copy())
                return
            self.cut = None                         # coupure jamais reprise (notification) : on repart
        barge = self.barge
        if barge is not None and (speaking or (self.watch and not self._recording)):
            frame = indata[:, 0].copy()
            barge.feed(frame, self._rms(frame), speaking, self.noise)
            return
        if not speaking:                            # Jarvis ne s'écoute pas parler
            frame = indata[:, 0].copy()
            self.q.put(frame)
            self.ring.append(frame)
            if self.on_level is not None:
                level = min(1.0, max(0.0, self._rms(frame) - self.noise) / 2500.0)
                if level > 0.04 or self._loud:      # rien à envoyer pendant les silences
                    self._loud = level > 0.04
                    try:
                        self.on_level(level)
                    except Exception:
                        pass

    def _cut(self, kind: str, text: str, frames) -> None:
        """Appelé par le guetteur : il a dit « stop » (ou autre) par-dessus elle. La parole s'arrête net et
        ce qu'il a commencé à dire est remis dans la file, pour que la suite de sa phrase ne soit pas perdue."""
        if self.cut is not None:
            return
        self._flush()
        for frame in frames:
            self.q.put(frame)
        self.cut = {"kind": kind, "text": text, "said": self.speaker.said(), "t": time.monotonic()}
        self.speaker.stop.set()
        print(f"[coupure] entendu « {text} » → {'arrêt de la demande' if kind == 'stop' else 'silence'}")
        if self.on_cut is not None:
            try:
                self.on_cut(kind, text)
            except Exception as e:
                print(f"[coupure] {type(e).__name__}: {e}")

    def take_cut(self):
        """La coupure en attente, s'il y en a une ; l'écoute qui suit reprend là où il a commencé à parler."""
        cut, self.cut = self.cut, None
        if cut is not None:
            self._keep = True
            if self.barge is not None:
                self.barge.reset()
        return cut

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
                try:
                    self.on_wake(how)
                except TypeError:
                    self.on_wake()
            except Exception:
                pass
        return how

    def quick_text(self, audio, hotwords: str = "Jarvis", model=None) -> str:
        """Transcription éclair pour le réveil : petit modèle, sans recherche ni filtrage."""
        model = model or self.fast or self.whisper
        options = dict(language="fr", beam_size=1, without_timestamps=True, condition_on_previous_text=False)
        try:
            segments, _ = model.transcribe(audio, hotwords=hotwords, **options) if hotwords \
                else model.transcribe(audio, **options)
        except TypeError:
            segments, _ = model.transcribe(audio, **options)
        return " ".join(s.text.strip() for s in segments).strip()

    def cut_text(self, audio) -> str:
        """Transcription éclair pendant qu'elle parle. Sur la carte graphique, c'est le grand modèle qui
        écoute (il démêle mieux deux voix mêlées et reste instantané) ; sur le processeur, le petit. Aucun
        mot n'est soufflé au modèle : il les inventerait (essai du banc : « Arrête. » entendu dans sa seule voix)."""
        which = str(self.cfg.get("coupure_modele", "auto")).lower()
        big = which != "reveil"                     # banc : le modèle principal entend 8 mots sur 10, le petit 5
        return self.quick_text(audio, hotwords="", model=self.whisper if big else None)

    def spot_wake(self, audio) -> tuple[bool, str]:
        """Le mot de réveil est-il au début de ce qui vient d'être dit ? Essai éclair d'abord ; si le petit
        modèle ne l'a pas entendu, le modèle principal réécoute le début (2,5 s au plus)."""
        t0 = time.time()
        found, rest = find_wake(self.quick_text(audio), partout=True) if self.fast else (False, "")
        how = "rapide"
        if not found:
            how = "principal"
            found, rest = find_wake(self.transcribe(audio[:int(SR * 6)], hotwords="Jarvis"), partout=True)
            if found and len(audio) > SR * 6:
                rest = "?"                                      # la suite n'a pas été transcrite
        if not found:
            return False, ""
        print(f"[voix] réveil reconnu en {(time.time() - t0) * 1000:.0f} ms (modèle {how}).")
        if self.on_wake is not None:                            # l'interface réagit tout de suite
            try:
                self.on_wake()
            except Exception:
                pass
        if how == "principal" and len(audio) <= SR * 6:        # le principal a déjà tout entendu
            pass
        elif rest and len(audio) > SR * 1.4:                    # une demande suit : le modèle principal la relit
            again, better = find_wake(self.transcribe(audio, hotwords="Jarvis"), partout=True)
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
            if self.ptt.is_set():                               # appui-pour-parler : le début de sa phrase est déjà là
                self._flush()
                for frame in list(self.ring):
                    self.q.put(frame)
                return self._woken("appui")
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
            limit = plancher(self.noise, self.cfg)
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
            t_end = time.monotonic()
            found, rest = self.spot_wake(audio)
            if found:
                self.last = {"parole": spoken, "fin": quiet * FRAME / SR, "fin_par": "silence", "t_fin": t_end,
                             "transcription": time.monotonic() - t_end, "modele": f"{self.model_name}, {self.device}"}
                self.pending = rest
                self._keep = True
                return "mot"

    def record(self, start_timeout: float = 6.0, max_seconds: float | None = None, silence: float | None = None):
        """Enregistre une phrase. Renvoie l'audio (float32) ou None si personne n'a parlé.
        Fin de phrase : dès que le détecteur de voix confirme un silence (fin_vad pour un ordre court, de plus
        en plus patient à mesure qu'il parle longtemps : ecoute.patience), sinon après silence_fin secondes
        sous le seuil de bruit (repli, et cas d'une dictée où les pauses sont longues). Touche d'appui-pour-parler
        tenue : ni seuil ni silence, la phrase finit quand il relâche."""
        if max_seconds is None:                                 # 0.44 : un ordre dure rarement plus de 30 s ; avec la
            try:                                                # télé ou des voix dans la pièce, on finissait à 300 s
                max_seconds = max(10.0, float(self.cfg.get("duree_max", 30) or 30))
            except (TypeError, ValueError):
                max_seconds = 30.0
        np = self.np
        if self._keep:                                          # juste après le réveil : il a peut-être déjà enchaîné
            self._keep = False
        else:
            self._flush()
        threshold = plancher(self.noise, self.cfg)
        silence_frames = int(float(silence if silence else self.cfg.get("silence_fin", 1.0)) * SR / FRAME)
        vad = self.vad if silence is None else None             # dictée : on tolère les pauses
        vad_frames = max(2, int(round(vad.tail * SR / FRAME))) if vad else 0
        t0 = time.time()
        self._recording = True                                  # une question oui / non passe avant le guet de « stop »
        if self.live is not None:
            self.live.start()
            self.live.prefix = self.prefix
            self.live.off = not self.cfg.get("transcription_directe", True)
        try:
            return self._record(np, t0, start_timeout, max_seconds, threshold, silence_frames, vad, vad_frames)
        finally:
            self._recording = False
            if self.live is not None:
                self.live.stop()

    def _record(self, np, t0, start_timeout, max_seconds, threshold, silence_frames, vad, vad_frames):
        from . import ecoute
        pre = collections.deque(maxlen=5)
        chunks, started, quiet, loud, by = [], False, 0, 0, "silence"
        held = False
        while True:
            if self.cancel.is_set():
                return None
            if self.ptt.is_set():
                held, by = True, "appui"
            elif held:
                break                                           # touche relâchée : c'est dit
            try:
                frame = self.q.get(timeout=0.5)
            except queue.Empty:
                if not started and time.time() - t0 > start_timeout:
                    return None                                 # micro muet : on n'attend pas la durée maximale
                if time.time() - t0 > start_timeout + max_seconds:
                    break
                continue
            level = self._rms(frame)
            if not started:
                pre.append(frame)
                loud = loud + 1 if level > threshold else 0
                if loud >= 2 or held:
                    started = True
                    chunks.extend(pre)
                elif time.time() - t0 > start_timeout:
                    return None
            else:
                chunks.append(frame)
                quiet = quiet + 1 if level < threshold else 0
                if self.live is not None:
                    self.live.feed(chunks, quiet)
                if len(chunks) * FRAME / SR > max_seconds:
                    break
                if held:
                    continue
                if vad:                                         # plus il parle longtemps, plus ses pauses sont tolérées
                    wait = ecoute.patience((len(chunks) - quiet) * FRAME / SR, self.cfg, vad.tail)
                    need = max(2, int(round(wait * SR / FRAME)))
                    limit = max(silence_frames, need + int(0.6 * SR / FRAME))
                else:
                    wait, need, limit = 0.0, 0, silence_frames
                if quiet >= limit:
                    break
                if vad and len(chunks) >= 8 and need <= quiet < limit and quiet % 2 == 0:
                    if vad.ended(chunks, wait):
                        by = "détecteur"
                        break
                elif vad and quiet < need and len(chunks) * FRAME / SR > 1.5 and len(chunks) % 8 == 0:
                    # 0.44 : bruit de fond au-dessus du seuil (télé, ventilateur, pièce) : le volume ne redescend
                    # jamais, alors le détecteur de voix est consulté quand même (enregistrements de 44 à 101 s)
                    if vad.ended(chunks, wait):
                        by = "détecteur (bruit)"
                        break
        if not chunks:
            return None
        end = quiet * FRAME / SR
        self.last = {"parole": max(0.0, len(chunks) * FRAME / SR - end), "fin": end, "fin_par": by,
                     "t_fin": time.monotonic()}
        return np.concatenate(chunks).astype("float32") / 32768.0

    def transcribe(self, audio, strict: bool = False, hotwords: str | None = None) -> str:
        """Texte reconnu, ou "" si ce n'est pas de la parole nette. strict = écoute sans mot de réveil
        (suite de conversation) : on exige une transcription sûre, sinon on ignore."""
        if len(audio) < SR * 0.35:
            return ""
        beam = beam_for(self.cfg, len(audio) / SR)
        options = dict(language="fr", beam_size=beam, vad_filter=True, condition_on_previous_text=False)
        hotwords = vocabulary(self.cfg, hotwords)       # ses mots à lui : Jarvis, ComfyUI, « passe en local »…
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
        if strict and len(text.split()) < 2:        # un mot isolé sans mot de réveil : seulement une réponse courante
            from .core import plain
            if re.sub(r"[^a-z' -]", "", plain(text)).strip() not in SHORT_OK:
                return ""
        return text

    def listen(self, start_timeout: float = 6.0, strict: bool = False) -> str:
        if self.pending:
            text, self.pending = self.pending, ""
            more = self.record(start_timeout=0.6)   # il a marqué une pause et continue sa phrase : on la prend entière
            if more is not None:
                rest = self.transcribe(more)
                if rest:
                    text = f"{text.rstrip(' .!?…')} {rest}"
            return text
        self.prefix = ""
        audio = self.record(start_timeout=start_timeout)
        if audio is None:
            return ""
        t0 = time.monotonic()
        held = self.last.get("fin_par") == "appui"
        text = self.transcribe(audio, strict and not held, hotwords="Jarvis")
        self.last.update(transcription=time.monotonic() - t0, modele=f"{self.model_name}, {self.device}")
        first = dict(self.last)
        from . import ecoute
        try:
            wait = float(self.cfg.get("pause_longue", 2.5) or 0)
        except (TypeError, ValueError):
            wait = 2.5
        again = 0
        wait = min(wait, 1.5)                       # 0.44 : 2 relances de 1,5 s au plus (avant 6 × 2,5 s)
        for _ in range(2):                          # phrase laissée en suspens (« … et », « euh ») : il n'a pas fini
            if held or wait <= 0 or not ecoute.unfinished(text) or self.cancel.is_set():
                break
            self.prefix = text
            self._partial(text + " …")
            self._keep = True                       # ce qu'il a dit pendant la transcription n'est pas perdu
            more = self.record(start_timeout=max(1.5, wait))
            if more is None:
                break
            rest = self.transcribe(more)
            if rest:
                again += 1
                text = ecoute.join(text, rest)
                first["parole"] = first.get("parole", 0.0) + self.last.get("parole", 0.0)
        self.prefix = ""
        first.update(t_fin=self.last.get("t_fin", first.get("t_fin")), reprises=again)
        self.last = first
        if text and strict and not held and not self.for_me(text):
            text = ""                               # conversation de la pièce : elle se tait
        if not text:
            self._partial("")
        return text

    def for_me(self, text: str) -> bool:
        """Conversation ouverte, sans mot de réveil : la phrase lui est-elle adressée ? Sinon elle se tait et le
        note (« [écoute] ignoré : … » dans la console et data/journal.log). voix.filtre_adresse: false = tout passe."""
        if not self.cfg.get("filtre_adresse", True):
            return True
        try:                                            # 0.45 : numéros affichés ou défilement en cours : « 12 », « stop »
            from .gestes_voix import attendu
            if attendu(text):
                return True
        except Exception:
            pass
        try:
            from . import core as _core
            last = dict(_core.DERNIERE)
        except Exception:
            last = {"texte": "", "t": 0.0}
        spoken = float(self.last.get("parole") or 0.0)
        end = max(self._fin_parole, float(last.get("t") or 0.0))
        since = max(0.0, time.monotonic() - spoken - end) if end else None
        ok, why = adressee(text, str(last.get("texte") or ""), since, self.cfg.get("noms_tiers") or ())
        if not ok:
            print(f"[écoute] ignoré : {text}  ({why})")
            try:
                from .core import journal
                journal("écoute", f"ignoré : {text} ({why})")
            except Exception:
                pass
        return ok

    def dictate(self, end_words=None, idle: float = 20.0) -> str:
        """Dictée longue : écoute phrase après phrase, en tolérant les pauses, jusqu'à « fin de dictée »
        (ou vingt secondes de silence). Renvoie tout le texte dicté. end_words : autre formule de fin
        (« à toi » pour une longue demande)."""
        from .core import plain
        end_words = end_words or DICT_END
        try:
            pause = max(1.0, float(self.cfg.get("pause_dictee", 2.5) or 2.5))
        except (TypeError, ValueError):
            pause = 2.5
        parts = []
        while True:
            self.prefix = " ".join(parts)
            audio = self.record(start_timeout=idle, max_seconds=120.0, silence=pause)
            self.prefix = ""
            if audio is None:
                break
            text = self.transcribe(audio)
            if not text:
                continue
            self._partial(" ".join(parts + [text]))
            end = end_words.search(plain(text))
            if end:
                kept = text[:len(text) - (len(plain(text)) - end.start())].strip() if end.start() else ""
                if kept:
                    parts.append(kept)
                break
            parts.append(text)
        return " ".join(parts).strip()

    def close(self) -> None:
        if self.keys is not None:
            self.keys.stop()
        self.stream.stop()
        self.stream.close()


# --------------------------------------------------------------------------- coupure à la voix
# (genre, mots, faible). stop = se taire et abandonner la demande en cours ; tais = seulement se taire.
# faible = mot trop courant pour suffire seul : il doit ouvrir la phrase et être dit plus fort que l'écho.
CUTS = [
    ("stop", ("stop",), False), ("stop", ("stoppe",), False), ("stop", ("arrete",), False),
    ("stop", ("arretes",), False), ("stop", ("arretez",), False), ("stop", ("annule",), False),
    ("stop", ("laisse", "tomber"), False), ("stop", ("embete", "pas"), False), ("stop", ("embetes", "pas"), False),
    ("stop", ("pas", "la", "peine"), False), ("stop", ("mauvaise", "route"), False), ("stop", ("non",), True),
    ("tais", ("tais", "toi"), False), ("tais", ("silence",), False), ("tais", ("chut",), False),
    ("tais", ("ca", "suffit"), False), ("tais", ("jarvis",), False), ("tais", ("j", "ai", "compris"), False),
    ("tais", ("c", "est", "bon"), True),
]
CUT_FILLER = frozenset("avec ca cela c est bon merci s il te plait maintenant tout de suite oui ok d accord jarvis "
                       "non mais la pas peine ne t j ai compris ce que tu dis fais une hein voila".split())
WORD = re.compile(r"[^\W_]+")


def _tokens(text: str) -> list[tuple[str, int]]:
    """Mots sans accent ni majuscule, avec leur place dans le texte d'origine."""
    from .core import plain
    return [(plain(m.group()), m.start()) for m in WORD.finditer(text or "") if plain(m.group())]


def _cut_list(extra=()) -> list:
    more = [("stop", tuple(t for t, _ in _tokens(str(e))), False) for e in (extra or [])]
    return CUTS + [m for m in more if m[1]]


def _cut_at(words: list[str], i: int, cuts: list):
    for kind, phrase, weak in cuts:
        if tuple(words[i:i + len(phrase)]) == phrase:
            return kind, len(phrase), weak
    return None


def spot_cut(text: str, said: str = "", loud: bool = True, extra=(), strict: bool = False) -> str | None:
    """Y a-t-il un mot de coupure dans ce que le micro vient d'entendre ? said = ce que Jarvis est en train
    de dire : un mot qu'elle prononce elle-même ne compte pas (écho des enceintes). strict = tous les mots
    doivent être dits plus fort que l'écho (réglage coupure: fort). Renvoie 'stop', 'tais' ou None."""
    words = [t for t, _ in _tokens(text)]
    own = {t for t, _ in _tokens(said)}
    cuts = _cut_list(extra)
    first = 0
    while first < len(words) and words[first] in own:       # début de phrase qui n'est que son écho
        first += 1
    for i in range(len(words)):
        found = _cut_at(words, i, cuts)
        if not found:
            continue
        kind, n, weak = found
        if all(w in own for w in words[i:i + n]):
            continue
        if (weak and (i != first or not loud)) or (strict and not loud):
            continue
        return kind
    return None


def follow_up(text: str, said: str = "", extra=()) -> str:
    """Phrase complète réentendue après la coupure → la demande qui suit le mot de coupure, ou "" s'il a
    seulement voulu la faire taire. Ce qui précède le mot de coupure (la fin de sa phrase à elle, captée par
    le micro) est jeté."""
    toks = _tokens(text)
    words = [t for t, _ in toks]
    cuts = _cut_list(extra)
    start = next((i for i in range(len(words)) if _cut_at(words, i, cuts)), None)
    if start is None:                                       # mot de coupure pas réentendu
        own = {t for t, _ in _tokens(said)}
        mine = [w for w in words if w not in own]
        return text.strip() if len(mine) >= 2 and len(mine) * 2 >= len(words) else ""
    i = last = start
    while i < len(words):                                   # « stop, non, tu fais une mauvaise route, … »
        found = _cut_at(words, i, cuts)
        if found:
            i += found[1]
            last = i
        elif words[i] in CUT_FILLER:
            i += 1
        else:
            break
    if i >= len(words):                                     # « t'embête pas avec ça », « c'est bon merci »
        return ""
    return text[toks[last][1]:].strip()


# --------------------------------------------------------------------------- à qui parle-t-il ? (0.40)
# En conversation ouverte (sans mot de réveil), le micro entend aussi la pièce : enfants, jeux, discussions.
# Une phrase n'est prise que si elle ressemble à une demande ou à une suite de l'échange.
_ACTIONS = set(
    "ouvre ouvrez rouvre lance lancez relance ferme fermez mets met remets enleve enlevez retire ajoute rajoute "
    "cherche recherche trouve retrouve montre affiche fais refais dis redis joue rejoue eteins allume baisse monte "
    "augmente diminue coupe note rappelle envoie lis relis ecris cree genere recommence arrete continue explique "
    "donne aide passe repasse bascule active desactive change regle installe desinstalle telecharge efface supprime "
    "range copie deplace imprime traduis resume calcule appelle publie scanne recupere branche connecte demarre "
    "redemarre annule reprends prends garde enregistre sauvegarde programme previens verifie mesure compare "
    "corrige modifie renomme colle selectionne clique tape zoome agrandis reduis vide nettoie raconte balance "
    "chante parle reponds essaie essaye teste configure passons repassons allons tais-toi rallume".split())
_ATTACHES = re.compile(r"\b([a-z]+)-(?:moi|lui|le|la|les|leur|nous)\b")     # « mets-lui », « enlève-le »
_AMBIGUS = set("attends regarde ecoute vois tiens viens".split())
_DEMANDE = re.compile(r"\b(?:je voudrais|j'aimerais|j'ai besoin|il faudrait que tu|il faut que tu|peux[- ]tu|pourrais[- ]tu|"
                      r"tu peux|tu pourrais|tu (?:me )?peux|est[- ]ce que tu|dis[- ]moi|montre[- ]moi|aide[- ]moi|"
                      r"explique[- ]moi|rappelle[- ]moi|vas[- ]y|va[- ]y)\b")
_TOI = re.compile(r"\b(?:tu|toi|te|ton|ta|tes)\b|\bt'")
_QUESTION = re.compile(r"^(?:pourquoi|comment|combien|quand|ou est|ou sont|est[- ]ce que|qu'est[- ]ce|c'est quoi|"
                       r"quel|quelle|quels|quelles|qui est)\b")
_PLAINTE = re.compile(r"\b(?:c'est (?:toujours )?pas fait|(?:ca|ce) (?:ne )?(?:marche|fonctionne) (?:pas|toujours pas)|"
                      r"ca a pas marche|(?:il )?(?:ne )?se passe rien|rien (?:qui|ne) se passe|putain|bordel|"
                      r"j'en ai marre|je (?:ne )?comprends (?:pas|rien)|impossible|ca bug|ca plante)\b")
_REPONSE = re.compile(r"^(?:(?:mais|eh|ah|bah|ben|bon|et) )?(?:oui|ouais|non|nan|ok|okay|d'accord|si|exactement|voila|parfait|merci|super|stop|"
                      r"pas du tout|bien sur|c'est ca)\b")
_PROCHES = (r"papa|maman|mamie|mamy|papi|papy|tonton|tata|tatie|cheri|cherie|ma puce|mon coeur|mon cheri|"
            r"ma cherie|bebe|les enfants|les gars|les filles|mon grand|ma grande|fiston|ma belle|mon bonhomme")
_INTERPELLE = re.compile(rf"^(?:{_PROCHES})\b|,\s*(?:{_PROCHES})\s*[.!?,]*$")
_TIERS = re.compile(r"\b(?:cet|cette) (?:enfant|petit|petite|bebe|monsieur|dame|fille|garcon)\b|\bles enfants\b")
_NOMME = re.compile(r"\b(?:[Mm]onsieur|[Mm]adame|[Mm]ademoiselle)\s+[A-ZÀ-Ý]|"
                    r"\b(?:[Ss]alut|[Cc]oucou|[Bb]ravo|[Bb]onjour|[Bb]onsoir|[Bb]onne nuit|[Vv]iens|[Aa]llez)\s+"
                    r"(?!Jarvis\b)[A-ZÀ-Ý][a-zà-ÿ]+")
_INVITE = re.compile(r"(?:\?\s*[)»\"]?\s*$|je t'ecoute|dis[- ]moi|a toi\b|je t'en prie)")
_VIDES = set("alors aussi autre avant avec avoir bien cela cette comme dans depuis dire donc elle elles encore "
             "est-ce etre faire fait juste leur mais meme moins peut peux plus pour quand quel quelle sans sont "
             "suis tout tous tres vais veux voila voir vois vous votre quoi rien chose truc".split())


def _plain(text: str) -> str:
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    return text.replace("’", "'")


def _stems(text: str) -> set[str]:
    words = re.findall(r"[a-z]{4,}", _plain(text))
    return {w[:5] for w in words if w not in _VIDES}


def adressee(text: str, derniere: str = "", depuis: float | None = None, tiers=()) -> tuple[bool, str]:
    """Une phrase entendue SANS mot de réveil lui est-elle adressée ? Renvoie (oui/non, raisons).
    derniere : sa dernière réponse ; depuis : secondes écoulées depuis qu'elle a fini de la dire ;
    tiers : prénoms d'enfants ou de proches (cfg voix.noms_tiers).
    Pour : impératif d'action, 2e personne, question, formule de demande, réponse courte (oui, non…),
    mots repris de sa dernière réponse, réponse à sa question juste posée.
    Contre : interpellation d'un proche (« Papa… », « salut Hugo », « Monsieur Rose »), enfant désigné,
    phrase hachée en nombreux bouts courts, bout répété, phrase laissée en suspens. Pris à partir de 3 points (0.44)."""
    raw = " ".join(str(text or "").split())
    p = _plain(raw).strip()
    if not p:
        return False, "vide"
    words = re.findall(r"[a-z']+", p)
    if any(_looks_like_jarvis(re.sub(r"[^a-z]", "", w)) for w in words) or find_wake(raw)[0]:
        return True, "nommée"
    score, why = 0, []

    def add(points: int, reason: str) -> None:
        nonlocal score
        score += points
        why.append(f"{reason} {points:+d}")
    starts = [m.group(1) for m in re.finditer(r"(?:^|[,.;!?:]\s*|\b(?:et|puis|alors|bon|allez|oui|non|mais|"
                                               r"ensuite|maintenant|stp|s'il te plait)\s+)([a-z]+)", p)]
    tu_fais = re.findall(r"\btu (?:lui |leur |le |la |les |me |m'|y |en )*([a-z]+)", p)    # « tu lui mets un habit »
    if any(w in _ACTIONS for w in starts) or any(w in _ACTIONS for w in _ATTACHES.findall(p)) \
            or any(w in _ACTIONS for w in tu_fais):
        add(3, "ordre")
    elif any(w in _AMBIGUS for w in starts):
        add(1, "impératif ambigu")
    if _DEMANDE.search(p):
        add(3, "demande")
    if _TOI.search(p):                          # 0.44 : « tu vois… » au milieu d'un long récit ne suffit plus
        add(3 if re.search(r"\bje (?:te |t')", p) else 2 if len(words) <= 8 else 1, "2e personne")
    if "?" in raw:
        add(2, "question")
    elif _QUESTION.match(p) or any(_QUESTION.match(_plain(x).strip()) for x in re.split(r"[,;.]", raw)):
        add(2, "tournure de question")
    if _PLAINTE.search(p):
        add(2, "plainte")
    if _REPONSE.match(p) and len(words) <= 6:   # 0.44 : « voilà, elle va auditer de tous les côtés » n'en est pas une
        add(2, "réponse")
    if derniere:
        common = _stems(raw) & _stems(derniere)
        if common:
            add(3 if len(common) >= 2 or len(words) <= 12 else 2, "suite (" + ", ".join(sorted(common)[:3]) + ")")
        if depuis is not None and depuis <= 45 and _INVITE.search(_plain(derniere)[-90:]):
            add(3, "réponse à sa question")
    if depuis is not None and depuis <= 8:
        add(1, "juste après sa réponse")
    names = [str(n).strip() for n in (tiers or ()) if str(n).strip()]
    if _INTERPELLE.search(p) or _NOMME.search(raw) or any(re.search(rf"\b{re.escape(_plain(n))}\b", p) for n in names):
        add(-4, "parle à quelqu'un d'autre")
    if _TIERS.search(p):
        add(-2, "désigne un enfant")
    parts = [_plain(x).strip(" .!?…") for x in re.split(r"[,;]", raw) if x.strip(" .!?…")]
    if len(parts) >= 5 and len(words) / len(parts) <= 5:
        add(-3, "phrase hachée")                # bouts courts enchaînés : jeu, comptine, récit d'enfant
    if raw.rstrip().endswith(","):
        add(-1, "en suspens")
    short = [x for x in parts if len(x.split()) <= 3]
    if len(short) != len(set(short)):
        add(-2, "répétition")                   # « Monsieur Rose, Monsieur Rose »
    if len(words) > 15 and not any(w.startswith(("ordre", "demande")) for w in why):
        add(-2, "long récit sans demande")      # 0.44 : conversation de la pièce
    return score >= 3, f"{score} : " + ", ".join(why)



class BargeIn:
    """Guette un mot de coupure pendant que Jarvis parle ou travaille. Garde les dernières secondes du micro,
    les fait transcrire par le petit modèle (une transcription à la fois, dans un fil à part) et appelle
    on_cut(genre, texte, trames) au premier mot reconnu. Contre l'écho : les mots qu'elle dit elle-même sont
    écartés, et le niveau habituel du micro pendant qu'elle parle sert de repère (plus fort = c'est lui)."""

    def __init__(self, cfg: dict, transcribe, on_cut, said=None, threaded: bool = True):
        self.transcribe, self.on_cut, self.said, self.threaded = transcribe, on_cut, said or (lambda: ""), threaded
        self.strict = str(cfg.get("coupure", True)).lower() == "fort"
        self.sens = float(cfg.get("coupure_sensibilite", 1.8))
        self.extra = cfg.get("coupure_mots") or []
        self.span = float(cfg.get("coupure_fenetre", 2.4))      # secondes réécoutées à chaque contrôle
        self.attack = bool(cfg.get("coupure_attaque", True))    # repartir de l'instant où le son monte (sa voix à lui)
        self.window = collections.deque(maxlen=int(self.span * SR / FRAME))
        self.track = collections.deque(maxlen=self.window.maxlen)   # niveau de chaque trame de la fenêtre
        self.levels = collections.deque(maxlen=12)
        self.echo = collections.deque(maxlen=125)           # niveaux du micro pendant qu'elle parle (10 s)
        self.busy = False
        self.fresh = self.since = 0
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self.window.clear()
            self.track.clear()
            self.levels.clear()
            self.fresh = self.since = 0

    def loud(self, speaking: bool, noise: float) -> bool:
        """Les dernières trames dépassent-elles nettement ce que le micro capte d'habitude ?"""
        if len(self.levels) < 3:
            return False
        top = sorted(self.levels)[-3]
        floor = max(350.0, noise * 3.0)
        if not speaking:
            return top > floor
        if len(self.echo) < 15:
            return False
        usual = sorted(self.echo)[len(self.echo) // 2]
        return top > max(floor, usual * self.sens)

    def _segment(self, speaking: bool, noise: float) -> list:
        """Ce qu'on fait transcrire : depuis l'instant où le son est monté au-dessus de ce que le micro capte
        d'elle (c'est là qu'il a commencé à parler), sinon toute la fenêtre."""
        frames = list(self.window)
        if not self.attack or len(frames) < 6:
            return frames
        floor = max(350.0, noise * 3.0)
        if speaking:
            if len(self.echo) < 15:
                return frames
            floor = max(floor, sorted(self.echo)[len(self.echo) // 2] * 2.0)   # deux fois son niveau habituel
        track = list(self.track)
        start = next((i for i, v in enumerate(track) if v > floor), None)
        if start is None or len(track) - start < 4:           # rien de net, ou il vient à peine de commencer
            return frames
        return frames[max(0, start - 2):]

    def feed(self, frame, level: float, speaking: bool, noise: float) -> None:
        with self._lock:
            self.window.append(frame)
            self.track.append(level)
            self.levels.append(level)
            if speaking:
                self.echo.append(level)
            if level > max(350.0, noise * 3.0):
                self.fresh += 1
            self.since += 1
            if self.busy or self.since < 3 or self.fresh < 2:
                return
            self.busy, self.fresh, self.since = True, 0, 0
            frames, loud = self._segment(speaking, noise), self.loud(speaking, noise)
        if self.threaded:
            threading.Thread(target=self._check, args=(frames, loud), daemon=True).start()
        else:
            self._check(frames, loud)

    def _check(self, frames, loud: bool) -> None:
        try:
            import numpy as np
            text = self.transcribe(np.concatenate(frames).astype("float32") / 32768.0)
            kind = spot_cut(text, self.said(), loud, self.extra, self.strict) if text else None
            if kind:
                with self._lock:
                    frames = list(self.window)
                self.on_cut(kind, text, frames)
        except Exception as e:
            print(f"[coupure] {type(e).__name__}: {e}")
        finally:
            self.busy = False


# --------------------------------------------------------------------------- voix locale (Piper)
PIPER_VOICE = "fr_FR-siwis-medium"
PIPER_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/{fam}/{code}/{name}/{quality}/{voice}{ext}?download=true"


def piper_files(voice: str, folder=None):
    """Chemins du modèle Piper (.onnx et .onnx.json) dans data/voix_locales."""
    from pathlib import Path
    if folder is None:
        from . import config as _config
        folder = _config.DATA / "voix_locales"
    folder = Path(folder)
    return folder / f"{voice}.onnx", folder / f"{voice}.onnx.json"


def download_piper(voice: str, folder=None, get=None) -> tuple:
    """Télécharge la voix (une soixantaine de Mo, une seule fois) depuis le dépôt officiel des voix Piper."""
    m = re.fullmatch(r"(?P<fam>[a-z]+)_(?P<reg>[A-Z]+)-(?P<name>[^-]+)-(?P<quality>.+)", voice)
    if not m:
        raise ValueError(f"nom de voix Piper inattendu : {voice}")
    model, conf = piper_files(voice, folder)
    if model.exists() and conf.exists() and model.stat().st_size > 1_000_000:
        return model, conf
    if get is None:
        import requests
        get = requests.get
    model.parent.mkdir(parents=True, exist_ok=True)
    for path, ext in ((conf, ".onnx.json"), (model, ".onnx")):
        url = PIPER_URL.format(fam=m["fam"], code=f"{m['fam']}_{m['reg']}", name=m["name"], quality=m["quality"],
                               voice=voice, ext=ext)
        print(f"[voix] téléchargement de la voix locale {voice}{ext}...")
        r = get(url, timeout=300, stream=True)
        r.raise_for_status()
        part = path.with_suffix(path.suffix + ".part")
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        os.replace(part, path)
    return model, conf


def load_piper(cfg: dict, folder=None):
    try:
        from piper_tts import PiperVoice
    except ImportError:
        from piper import PiperVoice                    # anciennes versions
    model, conf = download_piper(str(cfg.get("tts_voix_locale", PIPER_VOICE)), folder)
    return PiperVoice.load(str(model), config_path=str(conf))


def piper_to_wav(voice, text: str, path: str, rate: str = "+0%") -> None:
    import wave
    try:
        speed = 1.0 + float(str(rate).replace("%", "").replace("+", "") or 0) / 100.0
    except ValueError:
        speed = 1.0
    length = 1.0 / max(0.5, min(2.0, speed))
    with wave.open(path, "wb") as wav:
        if hasattr(voice, "synthesize_wav"):
            try:
                from piper_tts import SynthesisConfig
            except ImportError:
                from piper import SynthesisConfig
            voice.synthesize_wav(text, wav, syn_config=SynthesisConfig(length_scale=length))
        else:
            voice.synthesize(text, wav, length_scale=length)


# --------------------------------------------------------------------------- carte graphique et détecteur de voix
def _compute(device: str, cfg: dict | None = None) -> str:
    """Précision de calcul : sur la carte, voix.whisper_calcul_carte (int8_float16 = moitié de mémoire, même
    justesse mesurée ; float16 sinon)."""
    if device == "cuda":
        return str((cfg or {}).get("whisper_calcul_carte") or "float16")
    return "int8"


def add_cuda_dlls() -> list[str]:
    """Windows : les bibliothèques NVIDIA installées par pip (requirements-carte.txt) sont rangées dans
    site-packages/nvidia/*/bin, hors du chemin de recherche. On les y ajoute. Renvoie les dossiers ajoutés."""
    if sys.platform != "win32":
        return []
    import site
    from pathlib import Path
    roots = list(getattr(site, "getsitepackages", lambda: [])()) + [site.getusersitepackages()]
    added = []
    for root in roots:
        for folder in sorted(Path(root).glob("nvidia/*/bin")):
            path = str(folder)
            if path in added:
                continue
            added.append(path)
            try:
                os.add_dll_directory(path)
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = path + os.pathsep + os.environ.get("PATH", "")
    return added


def cuda_devices() -> int:
    """Nombre de cartes NVIDIA utilisables par Whisper (0 si pas de carte, pas de pilote ou pas de CUDA)."""
    try:
        import ctranslate2
        return int(ctranslate2.get_cuda_device_count())
    except Exception:
        return 0


def whisper_plan(cfg: dict, cards: int | None = None) -> list[tuple[str, str]]:
    """Essais dans l'ordre : [(appareil, modèle), ...]. « auto » essaie la carte si elle est là, puis le
    processeur avec les réglages d'origine. « cuda » force la carte mais garde le repli."""
    want = str(cfg.get("whisper_device", "auto") or "auto").lower()
    cpu_model = str(cfg.get("whisper_modele", "small"))
    gpu_model = str(cfg.get("whisper_modele_carte") or cpu_model)
    if want == "cpu":
        return [("cpu", cpu_model)]
    if cards is None:
        add_cuda_dlls()
        cards = cuda_devices()
    if want == "cuda" or cards > 0:
        return [("cuda", gpu_model), ("cpu", cpu_model)]
    return [("cpu", cpu_model)]


def load_whisper(cfg: dict, factory=None, cards: int | None = None):
    """Charge Whisper sur la carte graphique si possible, sinon sur le processeur. Sur la carte, une courte
    transcription d'essai est faite tout de suite : les bibliothèques CUDA manquantes ne se révèlent souvent
    qu'à ce moment-là. Renvoie (modèle, appareil, nom du modèle)."""
    if factory is None:
        from faster_whisper import WhisperModel as factory
    plan = whisper_plan(cfg, cards)
    error = None
    for i, (device, name) in enumerate(plan):
        t0 = time.time()
        try:
            print(f"[voix] chargement de Whisper '{name}' sur {'la carte graphique' if device == 'cuda' else 'le processeur'}"
                  " (1er lancement : téléchargement)...")
            model = factory(name, device=device, compute_type=_compute(device, cfg))
            if device == "cuda":
                import numpy as np
                list(model.transcribe(np.zeros(SR // 2, dtype="float32"), language="fr", beam_size=1)[0])
            print(f"[voix] Whisper '{name}' prêt sur {device} en {time.time() - t0:.1f} s.")
            return model, device, name
        except Exception as e:
            error = e
            if i + 1 < len(plan):
                print(f"[voix] carte graphique inutilisable pour Whisper ({type(e).__name__}: {str(e)[:160]}) : "
                      "repli sur le processeur.")
    raise error


VOCABULAIRE = ["Jarvis", "ComfyUI", "Claude", "Ollama", "Qwen", "Hermes", "Civitai", "passe en local",
               "mode local", "mode mixte", "reviens sur Claude", "tu es en local", "forfait", "monte le volume",
               "baisse le volume", "ouvre", "anime cette photo", "recette", "la RAM", "la VRAM"]


def vocabulary(cfg: dict, extra: str | None = None) -> str:
    """Mots que Whisper doit reconnaître en priorité (noms propres, ordres de Jarvis) : voix.vocabulaire
    s'ajoute à la liste de base. Gardé court : c'est un indice donné au modèle, pas un texte à recopier."""
    words = [w for w in ([extra] if extra else []) + VOCABULAIRE + list(cfg.get("vocabulaire") or []) if w]
    return ", ".join(dict.fromkeys(words))[:400]


def beam_for(cfg: dict, seconds: float) -> int:
    """Faisceau de recherche : 1 (glouton, le plus rapide) pour les phrases courtes, 5 pour les longues."""
    short = float(cfg.get("phrase_courte", 6) or 0)
    if short and seconds <= short:
        return max(1, int(cfg.get("faisceau_court", 1) or 1))
    return max(1, int(cfg.get("faisceau", 5) or 5))


class EndDetector:
    """Détecteur de voix (Silero, livré avec faster-whisper) : dit si la parole a cessé à la fin de
    l'enregistrement. Permet de finir une phrase après 0,5 s de silence au lieu de 1,3 s."""

    def __init__(self, tail: float, detect):
        self.tail, self.detect = tail, detect        # detect(audio float32) -> [(début, fin) en échantillons]
        self.failed = False

    @classmethod
    def create(cls, cfg: dict, detect=None) -> "EndDetector | None":
        tail = float(cfg.get("fin_vad", 0.5) or 0)
        if tail <= 0:
            return None
        if detect is None:
            try:
                from faster_whisper.vad import VadOptions, get_speech_timestamps
                import numpy as np
                options = VadOptions(threshold=0.5, min_speech_duration_ms=120, min_silence_duration_ms=150,
                                     speech_pad_ms=0)

                def detect(audio):
                    return [(s["start"], s["end"]) for s in get_speech_timestamps(audio, vad_options=options)]
                detect(np.zeros(SR // 2, dtype="float32"))          # charge le modèle maintenant, pas en pleine phrase
            except Exception as e:
                print(f"[voix] détecteur de voix indisponible ({type(e).__name__}: {e}) : fin de phrase au silence.")
                return None
        return cls(tail, detect)

    def ended(self, chunks, tail: float | None = None) -> bool:
        """chunks : trames int16 de 80 ms. Vrai si de la parole a été entendue et qu'il n'y en a plus dans les
        dernières `tail` secondes. Au moindre souci, faux (on retombe sur la fin au silence)."""
        if self.failed:
            return False
        import numpy as np
        tail = self.tail if tail is None else max(self.tail, tail)
        window = np.concatenate(chunks[-int((tail + 1.1) * SR / FRAME):]).astype("float32") / 32768.0
        try:
            spans = self.detect(window)
        except Exception as e:
            self.failed = True
            print(f"[voix] détecteur de voix en panne ({type(e).__name__}: {e}) : fin de phrase au silence.")
            return False
        if not spans:
            return False                                    # rien reconnu comme parole : prudence, on attend
        return max(end for _, end in spans) <= len(window) - int(tail * SR)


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
