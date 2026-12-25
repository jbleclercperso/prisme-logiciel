"""Écoute naturelle (0.35) : conversation continue, patience selon la longueur de ce qui est dit, phrase
laissée en suspens, transcription affichée pendant qu'il parle, appui-pour-parler, raccourcis sans crochet
clavier. Rien ici ne dépend du micro : tout s'essaie sans matériel."""
from __future__ import annotations

import re
import sys
import threading
import time

SR = 16000
FRAME = 1280


# --------------------------------------------------------------------------- conversation continue
def mode(cfg: dict) -> str:
    """continue = une fois réveillée, elle écoute sans mot de réveil jusqu'à la veille ; suivi = quelques
    secondes d'écoute après chaque réponse (comportement d'avant la 0.35)."""
    value = str(cfg.get("conversation", "continue") or "").strip().lower()
    return "suivi" if value in ("suivi", "false", "non", "0", "mot", "reveil") else "continue"


def window(cfg: dict) -> float:
    """Secondes d'écoute sans mot de réveil après une réponse (0 = retour immédiat à la veille)."""
    try:
        if mode(cfg) == "continue":
            return max(5.0, float(cfg.get("conversation_veille", 45) or 45))
        return max(0.0, float(cfg.get("suivi_secondes", 6) or 0))
    except (TypeError, ValueError):
        return 45.0 if mode(cfg) == "continue" else 6.0


def apres_reponse(cfg: dict, voie: str = "", derniere: str = "") -> float:
    """Écoute sans mot de réveil après CETTE réponse (19/12 au soir : 45 s d'écoute libre après « quelle heure
    est-il » faisaient prendre les conversations de la pièce pour des demandes, et Jarvis parlait par-dessus).
    Ordre simple : 5 s ; réponse qui pose une question : le délai réglé ; autre réponse : 12 s au plus."""
    w = window(cfg)
    if w <= 0:
        return 0.0
    if voie == "direct":
        return min(w, 5.0)
    if str(derniere or "").rstrip(" »\"')").endswith("?"):
        return w
    # 22/12 : après une vraie réponse (développée), l'écoute réglée (45 s) ; une confirmation courte : 12 s
    return w if voie != "direct" and len(str(derniere or "").split()) >= 12 else min(w, 12.0)


CONV_ON = re.compile(r"^(?:jarvis )?(?:passe en |mets toi en |active (?:le |la )?)?(?:mode conversation|conversation continue|"
                     r"mode discussion|reste a l'ecoute|restes? avec moi|on discute)(?: jarvis)?[ .!]*$")
CONV_OFF = re.compile(r"^(?:jarvis )?(?:(?:arrete|coupe|desactive|quitte) (?:le |la )?(?:mode conversation|conversation continue|"
                      r"mode discussion)|mode mot de reveil|conversation normale)(?: jarvis)?[ .!]*$")
# « écoute-moi jusqu'au bout » : longue demande, finie par « à toi » (pas une dictée à recopier)
LONGUE = re.compile(r"^(?:jarvis )?(?:ecoute[- ]moi(?: bien)?(?: jusqu'au bout)?|laisse[- ]moi (?:parler|finir|expliquer|"
                    r"t'expliquer)|je vais (?:t'expliquer|te raconter|parler longtemps|etre long)|longue demande|"
                    r"j'ai (?:un long truc|beaucoup de choses|plein de choses) a (?:te )?dire)\b[ ,.:!]*(.*)$")
A_TOI = re.compile(r"\b(?:a toi|j'ai fini|j'ai termine|c'est tout|voila c'est tout|fin de (?:la )?demande|"
                   r"tu peux y aller|vas-y jarvis)(?: jarvis)?[ .!]*$")


# --------------------------------------------------------------------------- pauses
def patience(spoken: float, cfg: dict, short: float | None = None) -> float:
    """Silence toléré avant de conclure que la phrase est finie. Un ordre court se conclut vite (fin_vad) ;
    plus il parle depuis longtemps, plus les pauses sont tolérées (jusqu'à pause_longue après 12 s de parole) :
    une longue explication avec des hésitations n'est pas coupée à la première respiration."""
    try:
        if short is None:
            short = float(cfg.get("fin_vad", 0.7) or 0) or float(cfg.get("silence_fin", 1.3) or 1.3)
        long = float(cfg.get("pause_longue", 2.5) or 0)
    except (TypeError, ValueError):
        short, long = short or 0.7, 2.5
    if long <= short:
        return short
    if spoken <= 4.0:
        return short
    return short + (long - short) * min(1.0, (spoken - 4.0) / 8.0)


# mots sur lesquels une phrase ne finit jamais, même si la transcription y a mis un point
STRONG = set("et ou mais donc car or ni que qu qui dont de du des d le la les l un une au aux pour avec sans dans sur "
             "sous puis alors euh heu hum hmm parce comme quand lorsque mon ma mes ton ta tes ses ce cet cette ces "
             "par vers chez entre je tu il ne n".split())
# mots qui laissent la phrase en suspens seulement si rien ne la ponctue
# (0.45 : « baisse le son », « quel âge il a », « tu en as » sont finies, même sans point : son, sa, a, as, en retirés)
HANGING = STRONG | set("ben bah enfin si elle on nous vous ils elles est sont ai avons plus tres aussi "
                       "c'est-a-dire genre style".split())


def unfinished(text: str) -> bool:
    """La phrase reconnue s'arrête-t-elle en plein élan (« … et », « euh », une virgule, des points de
    suspension) ? Alors on écoute encore un peu avant de répondre."""
    t = str(text or "").strip()
    if len(t.split()) < 2:
        return False
    if t.endswith((",", "…", "...", ":", ";", "-", "—")):
        return True
    if t.endswith(("!", "?")):
        return False
    from .core import plain
    words = re.findall(r"[a-z0-9'-]+", plain(t))
    if not words:
        return False
    last = words[-1]
    group = STRONG if t.endswith(".") else HANGING
    return last in group or last.split("'")[-1] in group or last.endswith("'")


def join(first: str, more: str) -> str:
    """Recolle deux morceaux d'une même phrase."""
    first, more = str(first or "").strip(), str(more or "").strip()
    if not first or not more:
        return first or more
    first = re.sub(r"(?:\.\.\.|…|[,;:—-])$", "", first).strip()
    if first.endswith((".", "!", "?")):
        return f"{first} {more}"
    if more[:1].isupper() and (more[1:2] in (" ", "'", "’") or not more[:2].isupper()):     # « À Lyon », pas « PDF »
        more = more[0].lower() + more[1:]
    return f"{first} {more}"


# --------------------------------------------------------------------------- transcription en direct
class Live:
    """Transcrit ce qui est dit pendant qu'il parle encore, pour l'afficher. Un seul calcul à la fois, lancé
    à part ; par blocs : au-delà de `block` secondes, à la première pause, le début est figé et seule la
    suite est recalculée (le coût reste borné pendant une longue explication)."""

    def __init__(self, transcribe, on_text, every: float = 0.7, block: float = 10.0, threaded: bool = True):
        self.transcribe, self.on_text = transcribe, on_text
        self.every, self.block, self.threaded = every, block, threaded
        self.lock = threading.Lock()
        self.prefix = ""                    # ce qui a déjà été dit avant cet enregistrement (dictée, phrase reprise)
        self.failed = self.off = False
        self.start()

    def start(self) -> None:
        with self.lock:
            self.gen = getattr(self, "gen", 0) + 1
            self.done, self.base, self.last, self.busy, self.t = "", 0, "", False, 0.0

    stop = start                            # un calcul encore en route n'affichera plus rien

    def feed(self, chunks: list, quiet: int = 0) -> None:
        """Appelé à chaque trame par l'enregistrement. chunks : toutes les trames depuis le début."""
        if self.failed or self.off or self.busy or len(chunks) - self.base < 6 or time.monotonic() - self.t < self.every:
            return
        self.busy = True
        part, n = list(chunks[self.base:]), len(chunks)
        commit = len(part) * FRAME / SR >= self.block and quiet >= 3
        if self.threaded:
            threading.Thread(target=self._job, args=(self.gen, part, n, commit), daemon=True).start()
        else:
            self._job(self.gen, part, n, commit)

    def _job(self, gen: int, part: list, n: int, commit: bool) -> None:
        try:
            import numpy as np
            text = self.transcribe(np.concatenate(part).astype("float32") / 32768.0)
        except Exception as e:
            self.failed = True
            print(f"[voix] transcription en direct arrêtée ({type(e).__name__}: {e}).")
            text = None
        with self.lock:
            if gen != self.gen:
                return
            self.busy, self.t = False, time.monotonic()
            if text is None:
                return
            full = join(self.done, text)
            if commit and text:
                self.done, self.base = full, n
            shown = join(self.prefix, full)
            if not shown or shown == self.last:
                return
            self.last = shown
        try:
            self.on_text(shown)
        except Exception:
            pass


class Avance:
    """Transcription lancée dès le premier silence (0,24 s), pendant qu'on attend encore la fin de phrase (0,55 s) :
    le texte est souvent prêt quand la phrase est finie. S'il reprend la parole, elle est jetée. Une à la fois, et
    trois jetées au plus par phrase : la carte sert aussi au modèle et à ComfyUI."""
    SILENCE = 3                             # trames de 80 ms de silence avant de lancer

    def __init__(self, transcribe, threaded: bool = True, jetees_max: int = 3):
        self.transcribe, self.threaded, self.jetees_max = transcribe, threaded, jetees_max
        self._fil = None
        self.debut()

    def debut(self) -> None:
        """Nouvelle phrase."""
        self.n = self.jetees = 0
        self._boite: dict = {}

    def lancer(self, chunks: list) -> bool:
        if self.n or self.jetees >= self.jetees_max or (self._fil is not None and self._fil.is_alive()):
            return False
        import numpy as np
        self.n, self._boite = len(chunks), {}
        audio, boite = np.concatenate(chunks).astype("float32") / 32768.0, self._boite

        def calcule() -> None:
            try:
                boite["texte"] = self.transcribe(audio)
            except Exception as e:
                print(f"[voix] transcription anticipée ratée ({type(e).__name__}: {e}).")
        if self.threaded:
            self._fil = threading.Thread(target=calcule, daemon=True, name="transcription-anticipee")
            self._fil.start()
        else:
            calcule()
        return True

    def jeter(self) -> None:
        """Il a repris la parole : ce calcul ne vaut plus rien."""
        if self.n:
            self.n, self._boite = 0, {}
            self.jetees += 1

    def prendre(self, total: int, silence: float | None = None):
        """Le texte, si le calcul couvre toute la parole ; sinon None (il faut transcrire). total : trames de la phrase
        finie ; silence : secondes sans parole à la fin, vues par le détecteur de voix (une fin de mot dite tout bas,
        sous le seuil de volume, n'est donc pas perdue)."""
        if not self.n or (silence is not None and (total - self.n) * FRAME / SR > silence + 0.01):
            self.n = 0
            return None
        if self._fil is not None:
            self._fil.join(8)
        self.n = 0
        return self._boite.get("texte")


# --------------------------------------------------------------------------- touches sans crochet clavier
VK = {"ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "maj": 0x10, "win": 0x5B, "windows": 0x5B,
      "ctrl droite": 0xA3, "right ctrl": 0xA3, "ctrl gauche": 0xA2, "left ctrl": 0xA2,
      "alt droite": 0xA5, "right alt": 0xA5, "alt gr": 0xA5, "alt gauche": 0xA4, "left alt": 0xA4,
      "maj droite": 0xA1, "right shift": 0xA1, "maj gauche": 0xA0, "left shift": 0xA0,
      "space": 0x20, "espace": 0x20, "enter": 0x0D, "entree": 0x0D, "tab": 0x09, "esc": 0x1B, "echap": 0x1B,
      "pause": 0x13, "insert": 0x2D, "inser": 0x2D, "home": 0x24, "end": 0x23, "fin": 0x23,
      "page up": 0x21, "page down": 0x22, "scroll lock": 0x91, "arret defil": 0x91, "caps lock": 0x14,
      "verr maj": 0x14, "menu": 0x5D, "apps": 0x5D}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
MODS = {0x12: 1, 0x11: 2, 0x10: 4, 0x5B: 8}             # MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN
SIDES = {0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5C}      # variantes gauche / droite des touches de modification
# touches ordinaires (lettres, chiffres, flèches, fonctions, ponctuation), hors souris et modificateurs
OTHERS = [k for k in range(0x08, 0xE0) if k not in MODS and k not in SIDES and k not in (0x14, 0x90, 0x91)]


def parse_keys(combo: str) -> list[int]:
    """« ctrl+alt+espace », « ctrl droite », « f9 » → codes de touches Windows ; [] si une touche est inconnue."""
    from .core import plain
    out = []
    for name in re.split(r"\s*\+\s*", plain(str(combo or "")).replace("_", " ").strip()):
        name = " ".join(name.split())
        if not name:
            return []
        if name in VK:
            out.append(VK[name])
        elif len(name) == 1 and (name.isalpha() or name.isdigit()):
            out.append(ord(name.upper()))
        else:
            return []
    return out


def _state():
    import ctypes
    fn = ctypes.windll.user32.GetAsyncKeyState
    return lambda code: bool(fn(code) & 0x8000)


class KeyWatch:
    """Appui-pour-parler : surveille une touche (ou une combinaison) en lisant l'état du clavier 40 fois par
    seconde, sans crochet clavier. on_change(True) quand elle est tenue depuis `hold` secondes, on_change(False)
    au relâchement. Un appui bref (une frappe ordinaire) ne déclenche rien."""

    def __init__(self, combo: str, on_change, hold: float = 0.25, state=None, period: float = 0.025):
        self.keys = parse_keys(combo)
        # touche de modification seule (Ctrl droite) : si une autre touche est enfoncée avec elle, c'est un
        # raccourci ordinaire (Ctrl+C), pas un appui-pour-parler
        self.solo = bool(self.keys) and all(k in SIDES or k in MODS for k in self.keys)
        self._blocked = False
        self.combo, self.on_change, self.hold, self.period = combo, on_change, hold, period
        self.state = state
        self.down = False
        self._since = None
        self._stop = threading.Event()

    def usable(self) -> bool:
        return bool(self.keys) and (self.state is not None or sys.platform == "win32")

    def tick(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        pressed = all(self.state(k) for k in self.keys)
        if pressed and not self.down:
            if self._blocked:
                return
            if self.solo and any(self.state(k) for k in OTHERS if k not in self.keys):
                self._blocked, self._since = True, None
                return
            if self._since is None:
                self._since = now
            elif now - self._since >= self.hold:
                self.down = True
                self.on_change(True)
        elif not pressed:
            self._since, self._blocked = None, False
            if self.down:
                self.down = False
                self.on_change(False)

    def start(self) -> bool:
        if not self.usable():
            return False
        if self.state is None:
            self.state = _state()

        def loop() -> None:
            while not self._stop.wait(self.period):
                try:
                    self.tick()
                except Exception as e:
                    print(f"[voix] appui-pour-parler arrêté ({type(e).__name__}: {e}).")
                    return
        threading.Thread(target=loop, daemon=True, name="appui-pour-parler").start()
        return True

    def stop(self) -> None:
        self._stop.set()


_hotkeys: dict = {}
_idents = iter(range(0xB000, 0xBFFF))


def native_hotkey(combo: str, fn) -> bool:
    """Raccourci global par Windows lui-même (RegisterHotKey) : pas de crochet clavier, donc rien à perdre
    quand un autre logiciel en pose un. Faux si le système ou la combinaison ne s'y prêtent pas (l'appelant
    retombe alors sur la bibliothèque keyboard)."""
    keys = parse_keys(combo)
    if sys.platform != "win32" or not keys:
        return False
    mods = sum(MODS[k] for k in keys if k in MODS)
    main = [k for k in keys if k not in MODS]
    if len(main) != 1 or not mods:
        return False
    ready, ok = threading.Event(), []

    def loop() -> None:
        import ctypes
        from ctypes import wintypes
        user = ctypes.windll.user32
        ident = next(_idents)
        ok.append(bool(user.RegisterHotKey(None, ident, mods | 0x4000, main[0])))       # MOD_NOREPEAT
        ready.set()
        if not ok[0]:
            return
        _hotkeys[combo] = ident
        msg = wintypes.MSG()
        while user.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and msg.wParam == ident:                           # WM_HOTKEY
                threading.Thread(target=fn, daemon=True).start()
    threading.Thread(target=loop, daemon=True, name=f"raccourci {combo}").start()
    ready.wait(3)
    return bool(ok and ok[0])


def press(combo: str, seconds: float = 0.05) -> bool:
    """Appuie pour de bon sur une combinaison (essais du banc) : keybd_event, vu par Windows comme le clavier."""
    keys = parse_keys(combo)
    if sys.platform != "win32" or not keys:
        return False
    import ctypes
    event = ctypes.windll.user32.keybd_event
    for k in keys:
        event(k, 0, 0, 0)
        time.sleep(0.03)
    time.sleep(seconds)
    for k in reversed(keys):
        event(k, 0, 2, 0)
        time.sleep(0.03)
    return True
