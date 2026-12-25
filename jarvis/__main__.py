"""Point d'entrée : python -m jarvis [--texte] [--diagnostic] [--autotest] [--connexion] [--micros]"""
from __future__ import annotations

import argparse
import importlib
import io
import os
import re
import sys
import threading
import time

from . import __version__, adresse, tools
from .config import load_config
from .core import QUIT, Channel, Core, plain

SUITE = re.compile(r"^((?:donne-moi |lis-moi |dis-moi )?la suite|dis la suite|continue|continuez|vas-y|vas-y continue|et ensuite|ensuite|termine)( jarvis)?[ .!]*$")
LONG = re.compile(r"\b(expliqu\w*|detaill\w*|en detail|racont\w*|lis|lire|lecture|resum\w*|developp\w*|dict\w*|"
                  r"rapport|la suite|recit\w*|histoire|complet\w*|en entier|tout dire|dis-moi tout)\b")
def _lettres(text: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in t if c.isalnum())


def deja_dit(answer: str, heard: str) -> bool:
    """La réponse finale a-t-elle déjà été dite en flux ? Comparaison sur les seules lettres (apostrophes droites
    ou courbes, espaces, ponctuation) : avant le 19/12 au soir, un écart de ce genre la faisait redire en entier
    (45 s de voix pour une réponse de 20 s)."""
    a, h = _lettres(answer), _lettres(heard)
    if not a:
        return True
    if not h:
        return False
    return a[:20] in h or a[-20:] in h


NEW = re.compile(r"^(nouvelle conversation|oublie la conversation|on recommence)[ .!]*$")


# --------------------------------------------------------------------------- compte Claude
def _cli_env() -> dict:
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)      # sinon Claude Code facturerait l'API au lieu du forfait
    env.pop("ANTHROPIC_AUTH_TOKEN", None)
    return env


def logged_in() -> bool:
    import json
    import subprocess
    from .brain import claude_cli
    cli = claude_cli()
    if not cli:
        return False
    try:
        out = subprocess.run([cli, "auth", "status"], capture_output=True, text=True, timeout=30, env=_cli_env()).stdout
        return bool(json.loads(out).get("loggedIn"))
    except Exception:
        return False


def login() -> None:
    import subprocess
    from .brain import claude_cli
    cli = claude_cli()
    if not cli:
        sys.exit("[!] Claude Code introuvable : relancez install.bat.")
    if logged_in():
        return print("Déjà connecté à votre compte Claude. Rien à faire.")
    print("Une page de connexion va s'ouvrir dans le navigateur : connectez-vous avec votre compte Claude.")
    subprocess.run([cli, "auth", "login", "--claudeai"], env=_cli_env())
    print("Connexion réussie." if logged_in() else "[!] Connexion non aboutie, relancez Connexion-Claude.bat.")


def diagnostic(config: dict) -> None:
    print(f"\nJarvis {__version__} — diagnostic")
    print(f"  Python {sys.version.split()[0]} sur {sys.platform}")
    kind = config["cerveau"]["fournisseur"]
    print(f"  Cerveau : {kind}")
    if kind == "forfait":
        print(f"  Compte Claude : {'connecté' if logged_in() else 'NON CONNECTÉ -> lancez Connexion-Claude.bat'}")
    elif kind == "api":
        print(f"  Clé API : {'présente' if os.environ.get('ANTHROPIC_API_KEY') else 'ABSENTE (remplir .env)'}")
    try:
        from . import local
        from .config import profile
        state = local.check(config, launch=False)
        if kind in ("ollama", "mixte"):
            print(f"  Moteur local : {state['message']}")
            if kind == "mixte":
                print("  Claude : seulement sur un oui (renfort "
                      f"{'autorisé une fois pour toutes' if config['cerveau'].get('renfort_claude') else 'coupé'})")
        else:
            print(f"  Moteur local (non utilisé) : {'Ollama ' + state['version'] if state['version'] else 'Ollama absent ou arrêté'}")
        names = state["installes"]
        for name in config["cerveau"]["profils"]:
            p = profile(config, name)
            here = "" if not state["version"] else (" — téléchargé" if local.present(p["modele"], names) else " — pas téléchargé")
            print(f"    profil {name}{' (actif)' if name == config['cerveau']['profil'] else ''} : {p['modele']}{here}")
    except Exception as e:
        print(f"  Moteur local : vérification impossible ({type(e).__name__}: {e})")
    try:
        from . import hermes, mcp_serveur
        h = hermes.check(config, launch=False)
        print(f"  Hermes (tâches complexes) : {h['message']}")
        if h["etat"] not in ("absent", "coupe"):
            print(f"    outils de Jarvis offerts à Hermes : {len(mcp_serveur.offered(config))} ({mcp_serveur.url(config)})")
    except Exception as e:
        print(f"  Hermes : vérification impossible ({type(e).__name__}: {e})")
    try:
        from . import projets
        from .tools import blender as blender_tool
        items = projets.listing()
        print(f"  Projets : {len(items)} dans {projets.root(config)} ; Git "
              f"{'présent' if projets.has_git() else 'ABSENT (pas de versions ni de retour en arrière : installe Git for Windows)'}")
        prog = blender_tool.find(config)
        print(f"  Blender : {(blender_tool.version(prog) or 'version inconnue') + ' — ' + prog if prog else 'non trouvé (blender.chemin dans config.yaml)'}")
    except Exception as e:
        print(f"  Projets : vérification impossible ({type(e).__name__}: {e})")
    print(f"  E-mail : {'configuré' if os.environ.get('JARVIS_EMAIL_PASSWORD') else 'non configuré (brouillons mailto)'}")
    print(f"  Telegram : {'configuré' if os.environ.get('JARVIS_TELEGRAM_TOKEN') else 'non configuré'}")
    print(f"  Outils disponibles : {len(tools.TOOLS)}")
    try:
        from . import ressources, services
        for line in ressources.text(ressources.snapshot(config)).splitlines():
            print(f"  {line}")
        for s in services.etat(config):
            print(f"  Service {s['libelle']} : {s['detail']}" + ("" if s["utile"] or s["ok"] else " (pas nécessaire ici)"))
        auto = services.autostart()
        if auto is not None:
            print(f"  Démarrage avec Windows : {'oui' if auto else 'non (dis « démarre avec Windows », ou demarrage-auto.bat)'}")
        exposed = services.local_only(config)
        print("  Réseau : " + ("; ".join(exposed) if exposed else "tous les services restent sur cette machine"))
    except Exception as e:
        print(f"  Ressources et services : {type(e).__name__}: {e}")
    try:
        from .voice import cuda_devices, whisper_plan
        v = config["voix"]
        plan = whisper_plan(v)
        cards = cuda_devices() if plan[0][0] == "cuda" else 0
        where = (f"Whisper '{plan[0][1]}' sur la carte graphique ({cards} carte NVIDIA vue), repli : '{plan[-1][1]}' "
                 "sur le processeur") if plan[0][0] == "cuda" else f"Whisper '{plan[0][1]}' sur le processeur"
        print(f"  Écoute : {where} ; fin de phrase {v.get('fin_vad', 0.5)} s (détecteur de voix)")
        print(f"  Voix : {v.get('tts', 'edge')}{' (flux continu)' if v.get('flux', True) else ''} ; ordres directs : "
              f"{'oui' if config.get('ordres_directs', True) else 'non'} ; rappel automatique : "
              f"{'oui' if config.get('rappel_automatique', True) else 'non'}")
    except Exception as e:
        print(f"  Écoute : {type(e).__name__}: {e}")
    mods = ["claude_agent_sdk", "psutil", "pyautogui", "pyperclip", "PIL", "pygetwindow", "send2trash", "pypdf",
            "playwright", "pystray", "sounddevice", "faster_whisper", "openwakeword", "edge_tts", "pygame", "pyttsx3", "keyboard", "piper_tts"]
    for m in mods:
        try:
            importlib.import_module(m)
            print(f"  [ok] {m}")
        except Exception as e:
            print(f"  [--] {m} : {type(e).__name__}: {str(e)[:80]}")


# --------------------------------------------------------------------------- démarrage commun
def _module(nom: str):
    return importlib.import_module(f"{__package__}.{nom}")


def _service(nom: str, lancer) -> None:
    try:
        lancer()
    except Exception as e:
        print(f"[{nom}] service non lancé ({type(e).__name__}: {e}).")


def boot(config: dict) -> Core:
    """Crée le coeur et lance les services de fond (extensions, rappels, planning, Telegram)."""
    from . import telegram                  # avant le coeur : déclare l'outil envoyer_sur_telephone
    from .tools import extensions, planning
    for err in extensions.load_all():
        print(f"[!] {err}")
    try:
        from . import ressources
        print(f"[ressources] {ressources.priorite_carte(config)}")
    except Exception as e:
        print(f"[ressources] priorité non posée : {e}")
    core = Core(config)
    from .tools import system
    # chaque service à part : une panne de l'un (fichier abîmé, Windows qui refuse) ne doit jamais empêcher le lancement
    _service("planning", lambda: planning.start(core))
    _service("applications", lambda: system.app_catalog(wait=False))    # catalogue des logiciels, en arrière-plan
    _service("mémoire", lambda: _module("tools.souvenirs").start(core))
    _service("index", lambda: _module("tools.index").start(core))       # index du PC : mis à jour au calme
    _service("travaux", lambda: _module("tools.travaux").start(core))   # travaux longs : une étape à la fois, au calme
    _service("orchestre", lambda: _module("orchestre").start(core))     # tâches longues (0.40) : reprise après un arrêt
    _service("ressources", lambda: _module("ressources").start(core))   # mémoire vive et carte : mesure, partage avec ComfyUI
    _service("alertes", lambda: _module("alertes").start(core))         # 0.40 : alertes à seuils (forfait, disque, mails suivis)
    _service("générations", lambda: _module("generations").start(core))     # 0.42 : barre « Générations du Studio »
    _service("services", lambda: _module("services").start(core))       # garde des services et battement de la session
    _service("mise à jour", lambda: _module("maj").start(core))         # version validée plus récente : annoncée
    threading.Thread(target=hermes_boot, args=(config,), daemon=True).start()
    if telegram.start(core):
        print("Telegram : bot actif, Jarvis est joignable depuis le téléphone.")
    return core


def hermes_boot(config: dict) -> None:
    """Hermes, s'il est installé : serveur d'outils de Jarvis démarré, passerelle relancée si elle est arrêtée."""
    try:
        from . import hermes, mcp_serveur
        if not config.get("hermes", {}).get("actif", True) or not (hermes.program() or hermes.health(config)):
            return
        served = mcp_serveur.start(config)
        state = hermes.check(config)
        print(f"Hermes : {state['message']}" + ("" if served else " Serveur d'outils de Jarvis non démarré."))
    except Exception as e:
        print(f"[hermes] {type(e).__name__}: {e}")


LOCAL_OFFER = ("Nouveau : je peux maintenant tourner entièrement sur ce PC, sans Claude. Rien ne change tant que "
               "tu ne le demandes pas. Pour essayer : lance Installer-local.bat dans mon dossier, puis dis-moi "
               "« passe en mode local ».")


def local_notes(config: dict) -> list[str]:
    """Ce qu'il faut dire au lancement à propos du moteur local : un souci clair (Ollama absent, modèle manquant),
    ou, une seule fois, la proposition de passer au local à une installation restée sur le forfait."""
    from . import local
    from .config import DATA
    kind = config["cerveau"]["fournisseur"]
    if kind in ("ollama", "mixte"):
        state = local.check(config)
        print(f"Moteur local : {state['message']}")
        if state["ok"]:
            threading.Thread(target=local.warm, args=(config,), daemon=True).start()
            return []
        return ["Je ne peux pas réfléchir pour l'instant : " + state["message"]
                + " Les ordres simples (volume, heure, ouvrir un logiciel) marchent quand même."]
    flag = DATA / "local_propose.json"
    if kind == "forfait" and not flag.exists():
        try:
            flag.write_text('{"propose": true}', encoding="utf-8")
        except OSError:
            return []
        return [LOCAL_OFFER]
    return []


def announce_missed(core: Core) -> None:
    for note in getattr(core, "startup_notes", []):
        core.notify(note)
    core.startup_notes = []
    from .tools.extras import restore_reminders
    for item in restore_reminders():
        core.notify(f"Rappel manqué pendant que j'étais éteint : {item}")


def quit_now() -> None:
    """Arrêt voulu depuis la fenêtre : la session est fermée proprement (rien à reprendre au prochain lancement)."""
    from . import grand, services
    services.fermer_session()
    config = tools.runtime.config
    t = threading.Thread(target=grand.fermer, args=(config,), daemon=True)      # le gros modèle rend la carte
    t.start()
    t.join(3)
    os._exit(0)


# --------------------------------------------------------------------------- mode texte
def run_text(core: Core) -> None:
    name = core.config["assistant"]["nom"]
    print(f"{name} est prêt (mode texte). Tapez votre demande, ou 'quitter'.")
    announce_missed(core)
    while True:
        try:
            text = input("\nVous > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if QUIT.match(plain(text)):
            break
        if NEW.match(plain(text)):
            core.reset()
            print("Conversation réinitialisée.")
            continue
        print(f"{name} > {core.ask(text)}")


# --------------------------------------------------------------------------- mode voix
class VoiceChannel(Channel):
    name = "voix"

    def __init__(self, core: Core, speaker, listener, beep):
        self.core, self.speaker, self.listener, self.beep = core, speaker, listener, beep
        self.busy = False                       # le cerveau travaille sur une demande venue par la voix
        self.rest = ""                          # fin d'une réponse longue, non dite (« la suite » la dit)

    def say(self, text: str) -> None:
        print(f"{self.core.config['assistant']['nom']} > {text}")
        self.core.emit("etat", "parle")
        self.speaker.say(text)
        self.core.emit("etat", "repos")

    def _limit(self, request: str) -> int:
        """Nombre de phrases dites au plus (voix.phrases_max) ; 0 = tout, quand il demande du détail.
        19/12 au soir (« elle parle pendant 4 minutes, tous les détails ») : même en style conversation, au plus
        5 phrases dites ; le reste est affiché, et « la suite » le dit."""
        from .brain import style_of
        try:
            n = int(self.core.config["voix"].get("phrases_max", 3) or 0)
        except (TypeError, ValueError):
            n = 3
        if style_of(self.core.config) == "conversation":
            n = max(n, 5) if n > 0 else 5
        return 0 if LONG.search(plain(request)) else n

    def _jusque(self, pieces, limit: int, reste: list):
        """Ce qui se dit d'une réponse : `limit` phrases ; en conversation, la fin est dite quand elle est proche (jamais un
        arrêt une phrase trop tôt), sinon « le reste est à l'écran »."""
        from . import oral
        from .brain import style_of
        if style_of(self.core.config) == "conversation":
            return oral.jusque(pieces, limit, reste=reste, queue=3)
        return oral.jusque(pieces, limit, caracteres=10 ** 6, reste=reste, queue=0, signaler=False)

    def _say_short(self, answer: str, limit: int) -> None:
        from .voice import clean_for_speech, split_sentences
        parts, reste = split_sentences(clean_for_speech(answer)) if limit else [], []
        dites = list(self._jusque(parts, limit, reste)) if limit else []
        if reste:
            self.rest = " ".join(reste)
            print(f"{self.core.config['assistant']['nom']} > {answer}")
            self.core.emit("etat", "parle")
            self.speaker.say(" ".join(dites))
            self.core.emit("etat", "repos")
        else:
            self.say(answer)

    def _ask_core(self, text: str, **kw) -> str:
        ear = self.listener
        self.busy = True
        if ear is not None:
            ear.watch = True                        # « stop » est guetté pendant tout le travail, pas seulement la parole
            if ear.barge is not None:
                ear.barge.reset()
            if getattr(ear, "garde", None):
                ear.garde.clear()                   # rien de resté d'une demande précédente
        try:
            return self.core.ask(text, channel=self, **kw)
        finally:
            self.busy = False
            if ear is not None:
                ear.watch = False

    def ask(self, text: str) -> str:
        """Pose la demande au cerveau et dit la réponse ; en flux continu (voix.flux), la première phrase part
        pendant que Claude écrit encore la suite."""
        limit, self.rest = self._limit(text), ""
        if self.listener is not None:
            self.listener.cut = None
        self.speaker.stop.clear()
        if not self.core.config["voix"].get("flux", True):
            answer = self._ask_core(text)
            if not self._cut():
                self._say_short(answer, limit)
            return answer
        import threading as _th
        from .voice import SentenceFeed, clean_for_speech
        feed, reste = SentenceFeed(), []
        spoken = self._jusque(feed, limit, reste) if limit else feed    # les premières phrases seulement
        player = _th.Thread(target=self.speaker.say_stream, args=(spoken,),
                            kwargs={"on_start": lambda: self.core.emit("etat", "parle")}, daemon=True)
        player.start()
        try:
            answer = self._ask_core(text, stream=feed.feed)
            feed.finir(answer)
        finally:
            feed.close()
        if player.is_alive():
            self.core.emit("etat", "parle")
        player.join()
        self.core.emit("etat", "repos")
        if self._cut():
            return answer
        heard = clean_for_speech(feed.text())
        if not feed.pieces:                     # rien en flux (ordre direct, erreur, cerveau local) : dite d'un bloc
            self._say_short(answer, limit)
        else:
            print(f"{self.core.config['assistant']['nom']} > {answer}")
            if not deja_dit(clean_for_speech(answer), heard) and not self.speaker.stop.is_set():
                self._say_short(answer, limit)  # la réponse finale n'est pas celle qui a été dite (erreur en route)
            elif reste:
                self.rest = " ".join(clean_for_speech(p) for p in reste)
        return answer

    def _cut(self) -> bool:
        """A-t-il coupé la parole ou arrêté la demande ? Alors plus rien n'est dit."""
        return (getattr(self.listener, "cut", None) is not None or getattr(self.core, "interrupted", False)
                or self.speaker.stop.is_set())

    def question(self, text: str, choices: list | None = None) -> str:
        """Question ouverte (Hermes a besoin d'une précision) : dite, puis une réponse libre est écoutée."""
        self.say(text + (" " + ", ou ".join(choices) + " ?" if choices else ""))
        self.beep(660)
        self.core.emit("etat", "écoute")
        answer = self.listener.listen(start_timeout=10).strip()
        print(f"   (réponse : {answer or '...'})")
        return answer

    def confirm(self, question: str) -> bool:
        # « …, d'accord ? » renvoyé par le haut-parleur se lisait comme un oui : la question finit par « non »
        self.say(re.sub(r"[ ,.]*\bd'accord ?\?\s*$", ", oui ou non ?", question, flags=re.I))
        for _ in range(2):
            self.beep(660)
            self.core.emit("etat", "écoute")
            answer = plain(self.listener.listen(start_timeout=8))
            print(f"   (réponse : {answer or '...'})")
            oui = adresse.accord(answer)            # « carrément », « envoie », « surtout pas » ; mêlé : on redemande
            if oui is not None:
                return oui
            self.say("Oui ou non ?")
        return False

    def notify(self, message: str) -> None:
        self.say(message)


DEPOT_S = 20.0          # après un fichier posé, le temps qu'il a pour commencer à parler


def run_voice(core: Core, stop: threading.Event, ui=None) -> None:
    core.emit("notification", "Je démarre… (au tout premier lancement, quelques minutes de téléchargement)")
    from . import chrono, grand
    from .voice import Listener, Speaker, beep
    config = core.config
    name, vcfg = config["assistant"]["nom"], config["voix"]
    speaker = Speaker(vcfg)
    try:
        listener = Listener(vcfg, speaker)
    finally:
        grand.voix_prete()                  # 0.45 : Whisper a sa place sur la carte, le gros modèle peut prendre le reste
    listener.config = config                # le filtre « adressé » reconnaît aussi les ordres directs
    if hasattr(speaker, "preparer_accuses"):
        speaker.preparer_accuses()          # « C'est fait. », « D'accord. »… prêts sans attendre Internet
    core.couper_voix = getattr(getattr(speaker, "stop", None), "set", None)   # 0.44 : « annuler » fait taire la voix
    core.emit("notification", "Je suis prête. Dis « Jarvis », ou clique sur moi.")
    voice = VoiceChannel(core, speaker, listener, beep)
    core.default = voice
    if hasattr(core, "on_mute"):            # voix coupée pendant qu'elle parle : elle se tait tout de suite
        core.on_mute.append(lambda on: speaker.stop.set() if on and speaker.speaking.is_set() else None)
    listener.on_level = lambda v: core.emit("niveau", f"{v:.2f}")       # anime l'interface
    for face in (ui, getattr(ui, "panel", None)):     # la forme et la fenêtre : micro, saisie, lecture à voix haute
        if face is not None:
            face.on_mic = listener._on_hotkey
            face.on_depot = getattr(listener, "_on_depot", None)
            face.on_typed = listener.cancel.set
            if hasattr(face, "on_say"):
                face.on_say = voice.say
    from . import telegram
    if telegram._bot is not None:           # les messages vocaux Telegram passent par le même Whisper
        from .voice import decode_file
        telegram._bot.transcribe = lambda path: listener.transcribe(decode_file(path))
    from . import ecoute
    for face in (ui, getattr(ui, "panel", None)):     # bouton micro tenu dans la fenêtre = appui-pour-parler
        if face is not None and hasattr(face, "on_hold"):
            face.on_hold = listener.hold
    listener.on_partial = lambda t: core.emit("dictee", t)             # ce qu'elle comprend pendant qu'il parle

    def on_wake(how: str = "") -> None:               # réaction immédiate au réveil
        core.emit("etat", "écoute")
        if how not in ("appui", "suite"):             # touche tenue, ou « Jarvis, fais ceci » : pas de bip par-dessus lui
            beep(880)
    listener.on_wake = on_wake

    listener.depot_utile = lambda: bool(getattr(core, "attachments", None))
    if getattr(core, "attachments", None) and hasattr(listener, "depot"):        # posé pendant qu'elle démarrait
        listener.depot.set()

    def hear(timeout: float, strict: bool, depot: bool = False) -> str:
        """Une phrase. Conversation ouverte (strict) : un bruit ou des mots incompris ne la referment pas,
        on écoute jusqu'au bout du délai. depot : un fichier vient d'être posé, il a DEPOT_S secondes pour dire quoi en
        faire, sans son nom, et un bruit n'y met pas fin."""
        end = time.monotonic() + timeout
        while not stop.is_set():
            if getattr(listener, "depot_attend", bool)():       # posé en pleine conversation : pareil
                listener.depot.clear()
                end, strict, depot = time.monotonic() + DEPOT_S, False, True
            text = listener.listen(start_timeout=max(0.5, end - time.monotonic()), strict=strict)
            if getattr(listener, "depot_attend", bool)() and not text and not listener.cancel.is_set():
                continue                                        # posé pendant cette écoute-là
            if text or not (strict or depot) or listener.cancel.is_set() or end - time.monotonic() < 0.5:
                return text
        return ""

    def on_cut(kind: str, heard: str) -> None:      # il l'a coupée à la voix : elle se tait déjà
        if kind == "stop" and voice.busy:           # « stop », « non », « arrête » : la demande en cours s'arrête aussi
            core.emit("etat", "repos")              # 0.44 : plus « écoute » pendant que le cerveau finit
            threading.Thread(target=core.cancel, daemon=True).start()
        else:
            core.emit("etat", "écoute")
        beep(880, 60)
    listener.on_cut = on_cut
    carry = ""                                      # ce qu'il a dit en la coupant, à traiter comme une demande
    from . import dictee, suites
    dictee.lancer = getattr(listener, "_on_hotkey", None)             # « dictée » écrite dans la fenêtre : le micro s'ouvre
    dictee.prevenir = lambda t: core.emit("jarvis", t)
    voice.say(f"{name} en ligne.")
    announce_missed(core)
    try:
        while not stop.is_set():
            core.emit("conversation", "veille")
            pose = listener.wait_for_wake() == "depot"
            listener.cancel.clear()
            timeout = 6.0
            core.emit("conversation", "ouverte")
            demandee = dictee.prendre()
            if demandee is not None:
                dictee.seance(core, listener, voice, beep, demandee, stop)
            while not stop.is_set():        # conversation : on enchaîne sans mot de réveil
                if carry:
                    text, carry = carry, ""
                else:
                    core.emit("etat", "écoute")
                    text = hear(DEPOT_S if pose else timeout, strict=timeout != 6.0, depot=pose)
                    pose = False
                    listener.suites_apres = 0.0
                    core.emit("etat", "repos")
                if not text:
                    break
                from .voice import find_wake
                called, rest = find_wake(text)
                if not called:                  # « …bavardage de la pièce…, Jarvis, c'est quoi… » : la demande après son nom
                    later, after = find_wake(text, partout=True)
                    if later and after and len(text) - len(after) > 25:
                        print(f"[écoute] avant « Jarvis », ignoré : {text[:len(text) - len(after)].strip()[:120]}")
                        text = after
                if called and not rest:         # il a juste (re)dit « Jarvis » : on écoute sa demande
                    beep(880)
                    timeout = 6.0
                    continue
                if called:                      # « Jarvis, fais ceci » en cours de conversation
                    text = rest
                print(f"\nVous > {text}")
                p = plain(text)
                if QUIT.match(p):
                    voice.say(f"Au revoir, {config['assistant']['appellation']}.")
                    stop.set()
                    return
                if adresse.veille(p):               # « merci beaucoup », « laisse tomber », « c'est bon merci »
                    break
                if voice.rest and SUITE.match(p) and not suites.repond(p):   # la fin d'une réponse raccourcie
                    rest, voice.rest = voice.rest, ""
                    listener.cut = None
                    voice.say(rest)
                    p = ""
                else:
                    voice.rest = ""
                if not p:
                    pass
                elif NEW.match(p):
                    core.reset()
                    voice.say("Très bien, on repart de zéro.")
                    continue
                elif ecoute.CONV_ON.match(p) or ecoute.CONV_OFF.match(p):   # conversation continue, à la voix
                    value = "continue" if ecoute.CONV_ON.match(p) else "suivi"
                    vcfg["conversation"] = value
                    from . import config as _config
                    _config.save_setting("voix", "conversation", value)
                    core.emit("vous", text)
                    answer = ("Je reste à l'écoute, sans mot de réveil. Dis « merci » pour me mettre en veille."
                              if value == "continue" else "D'accord : après une réponse, je n'écoute que quelques secondes.")
                    core.emit("jarvis", answer)
                    voice.say(answer)
                    timeout = max(ecoute.window(vcfg), 5.0)
                    continue
                long = ecoute.LONGUE.match(p) if p else None
                if long:                            # longue demande : il parle autant qu'il veut, « à toi » la termine
                    voice.say("Je t'écoute jusqu'au bout. Dis « à toi » quand tu as fini.")
                    beep(660)
                    core.emit("etat", "écoute")
                    said = listener.dictate(end_words=ecoute.A_TOI, idle=12.0)
                    core.emit("etat", "repos")
                    said = ecoute.join(text[len(text) - len(long.group(1)):] if long.group(1) else "", said)
                    if not said:
                        core.emit("dictee", "")
                        voice.say("Je n'ai rien entendu.")
                        continue
                    print(f"\nVous (longue demande) > {said}")
                    text, p = said, plain(said)
                wants = dictee.depart(text) if p and not long else None
                if not p:
                    pass
                elif wants and wants.genre == "curseur":    # 0.45 : tapé au fur et à mesure dans la fenêtre active
                    dictee.seance(core, listener, voice, beep, wants, stop)
                    timeout = max(ecoute.window(vcfg), 5.0)
                    continue
                elif wants:                       # note dictée : on écoute jusqu'à « fin de dictée », puis mise au propre
                    from .voice import dictation_prompt
                    voice.say("Je t'écoute. Dis « fin de dictée » pour terminer.")
                    beep(660)
                    core.emit("etat", "écoute")
                    dictated = listener.dictate(end_words=dictee.FIN_NOTE, idle=dictee.ATTENTE)
                    core.emit("etat", "repos")
                    dictated = " ".join(x for x in (wants.debut, dictated) if x)
                    if not dictated:
                        core.emit("dictee", "")
                        voice.say("Je n'ai rien entendu.")
                        continue
                    print(f"\nDictée > {dictated}")
                    voice.ask(dictation_prompt(dictated, wants.consigne))
                else:
                    chrono.begin(listener.last)
                    try:
                        voice.ask(text)
                    finally:
                        chrono.finish()
                cut = listener.take_cut()
                if cut:                         # il l'a coupée : on écoute la fin de sa phrase, sans mot de réveil
                    from .voice import follow_up
                    core.emit("etat", "écoute")
                    heard = listener.listen(start_timeout=2.0)
                    core.emit("etat", "repos")
                    carry = follow_up(heard, cut["said"], vcfg.get("coupure_mots"))
                    autre = adresse.pour_quelqu_un(carry, vcfg.get("noms_tiers") or ()) if carry else ""
                    if autre and not find_wake(carry, partout=True)[0]:     # « attends, mets ton manteau » : pas pour elle
                        print(f"[écoute] ignoré : {carry}  ({autre})")
                        carry = ""
                    print(f"[coupure] ensuite : « {heard} » → {carry or 'rien à faire'}")
                    core.coupee = True
                    voice.rest = ""
                    timeout = max(ecoute.window(vcfg), 5.0)
                    continue
                carry = listener.reprise() if hasattr(listener, "reprise") else ""
                if carry and adresse.meme_demande(carry, text):     # répété par impatience : déjà fait, pas deux fois
                    print(f"[écoute] déjà traité : {carry}")
                    carry = ""
                if carry:                       # dit pendant qu'elle réfléchissait (« à Lyon, pour samedi »)
                    print(f"[écoute] dit pendant la réponse : {carry}")
                    timeout = max(ecoute.window(vcfg), 5.0)
                    continue
                from . import core as _core_mod                 # relu à chaque tour : le réglage change sans relancer
                follow = ecoute.apres_reponse(vcfg, getattr(core, "voie", ""), _core_mod.DERNIERE.get("texte", ""))
                if follow <= 0:
                    break
                timeout = max(follow, suites.delai())   # numéros affichés, page qui défile, mail montré : 5 s ne suffisent pas
                listener.suites_apres = time.monotonic() + follow if timeout > follow else 0.0     # … et rien d'autre au-delà
                beep(520, 60)
            beep(440, 80)
    except KeyboardInterrupt:
        pass
    finally:
        dictee.lancer = None                        # plus de boucle vocale : « dictée » écrite irait dans le vide
        listener.close()


def run_app(core: Core) -> None:
    """Voix + interface. Si la voix est indisponible, l'interface reste utilisable au clavier."""
    stop = threading.Event()
    mode = core.config.get("interface", "discret")
    mode = {True: "forme", False: "aucune", None: "aucune", "discret": "forme"}.get(mode, mode)
    widget = hud = tray = None
    options = core.config.get("interface_options") or {}
    if mode in ("forme", "tableau"):            # la fenêtre unique : carte, conversation, travail, paramètres
        try:
            from .hud import Hud
            hud = Hud(core)
            hud.on_quit = lambda: quit_now()
        except Exception as e:
            print(f"[interface] fenêtre indisponible ({type(e).__name__}: {e}).")
    try:
        if mode == "forme":
            from .widget import Widget
            widget = Widget(core, on_quit=stop.set)
            if hud is not None:
                widget.panel = hud
                widget.on_open = hud.open_window
    except Exception as e:
        print(f"[interface] indisponible ({type(e).__name__}: {e}), Jarvis continue sans.")
    if hud is not None:
        def leave() -> None:
            if tray is not None:
                tray.stop()
            if widget is not None:
                stop.set()
                return widget.events.put(("fermer", ""))
            quit_now()
        hud.on_quit = leave
        from . import fenetre
        if options.get("zone_notification", True):
            try:
                tray = fenetre.Tray(hud, core.config["assistant"]["nom"], on_quit=leave)
                tray.start()
            except Exception as e:
                print(f"[interface] zone de notification indisponible ({type(e).__name__}: {e}).")
        fenetre.hotkey(options.get("raccourci", ""), hud.toggle)
        if mode == "tableau" or widget is None:
            hud.open_window()

    try:                                    # couper ou remettre la voix d'une touche (Ctrl+Alt+M)
        combo = str(core.config["voix"].get("raccourci_muet") or "")
        if combo:
            from . import fenetre as _fenetre
            _fenetre.hotkey(combo, lambda: core.set_mute(None, announce=True))
    except Exception as e:
        print(f"[interface] raccourci du mode muet indisponible ({type(e).__name__}: {e}).")

    if widget is None:
        try:
            return run_voice(core, stop, hud)
        except ImportError as e:
            if hud is None:
                raise
            core.emit("notification", f"Voix indisponible ({e}). Écrivez vos demandes dans cette fenêtre.")
            return stop.wait()

    def voice_thread() -> None:                 # la fenêtre garde le fil principal, la voix tourne à côté
        try:
            run_voice(core, stop, widget)
        except ImportError as e:
            return core.emit("notification", f"Voix indisponible ({e}). Cliquez sur le point pour écrire.")
        except Exception as e:
            return core.emit("notification", f"La voix s'est arrêtée : {type(e).__name__}: {e}")
        widget.events.put(("fermer", ""))       # « au revoir Jarvis » ferme aussi l'interface

    threading.Thread(target=voice_thread, daemon=True).start()
    widget.run()
    stop.set()
    if tray is not None:
        tray.stop()


def popup(text: str) -> None:
    """Message à l'écran quand il n'y a pas de terminal pour l'afficher."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "Jarvis", 0x40)
    else:
        print(text)


def hide_child_consoles() -> None:
    """Le moteur Claude est un programme en mode texte : lancé depuis Jarvis sans terminal, Windows lui
    ouvrirait sa propre fenêtre noire. On la lui retire (et à lui seul : un terminal demandé reste visible)."""
    if sys.platform != "win32":
        return
    import subprocess
    original = subprocess.Popen.__init__
    if getattr(original, "_jarvis", False):
        return

    def init(self, args, *rest, **kw):
        try:
            if isinstance(args, (str, bytes, os.PathLike)):
                line = os.fsdecode(args).strip()
                first = line.split('"')[1] if line.startswith('"') else line.split(" ")[0]
            else:
                first = os.fsdecode(list(args)[0])
            if os.path.basename(first.replace("\\", "/")).lower().split(".")[0] in ("claude", "node"):
                kw["creationflags"] = kw.get("creationflags", 0) | 0x08000000       # CREATE_NO_WINDOW
        except Exception:
            pass
        original(self, args, *rest, **kw)

    init._jarvis = True
    subprocess.Popen.__init__ = init


class Console(io.TextIOWrapper):
    """data/console.log : tout ce qui s'écrirait à l'écran, sauf la valeur d'un mot de passe ou d'un code."""
    _dedans = False

    def write(self, texte: str) -> int:
        if self._dedans or not texte.strip():
            return super().write(texte)
        self._dedans = True
        try:
            from .accords import masquer
            return super().write(masquer(texte))
        finally:
            self._dedans = False


def no_console() -> bool:
    """Lancé sans terminal (pythonw) : tout ce qui s'écrirait à l'écran part dans data/console.log."""
    if sys.stdout is not None and sys.stderr is not None:
        return False
    from .config import DATA
    DATA.mkdir(exist_ok=True)
    log = Console(open(DATA / "console.log", "ab"), encoding="utf-8", errors="replace", line_buffering=True)
    sys.stdout = sys.stderr = log
    import time
    print(f"\n===== Jarvis {__version__} lancé le {time.strftime('%d/%m/%Y %H:%M:%S')} =====")
    return True


_instance = None


def already_running() -> bool:
    """Une seule instance à la fois : deux Jarvis s'écouteraient et se répondraient en double."""
    global _instance
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 47653))
        s.listen(1)
    except OSError:
        return True
    _instance = s
    return False


def main() -> None:
    hide_child_consoles()
    silent = no_console()
    try:
        _main(silent)
    except SystemExit:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        if silent:
            popup("Jarvis s'est arrêté sur une erreur.\nLe détail est dans le fichier data\\console.log.")
        raise


def _main(silent: bool) -> None:
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    ap = argparse.ArgumentParser(prog="jarvis", description="Jarvis, assistant vocal pour Windows")
    ap.add_argument("--texte", action="store_true", help="mode clavier dans la console (sans micro)")
    ap.add_argument("--diagnostic", action="store_true", help="vérifie l'installation")
    ap.add_argument("--connexion", action="store_true", help="connecte Jarvis à votre compte Claude (forfait)")
    ap.add_argument("--autotest", action="store_true", help="teste chaque fonction sur ce PC et écrit un rapport")
    ap.add_argument("--sans-audio", action="store_true", help="autotest sans micro ni haut-parleur")
    ap.add_argument("--micros", action="store_true", help="liste les microphones")
    ap.add_argument("-c", "--commande", help="exécute une seule demande puis quitte")
    ap.add_argument("--validation", action="store_true",
                    help="les 17 essais de validation de la mission, avec mesures (rapport data/validation-rapport.txt)")
    ap.add_argument("--sans-autotest", action="store_true", help="validation sans refaire l'autotest complet")
    ap.add_argument("--demarrage", action="store_true", help="lancé par Windows à l'ouverture de session")
    ap.add_argument("--demarrage-windows", choices=["oui", "non", "etat"],
                    help="Jarvis se lance (ou non) à l'ouverture de session Windows")
    args = ap.parse_args()

    config = load_config()
    tools.runtime.config = config
    if args.connexion:
        return login()
    if args.diagnostic:
        return diagnostic(config)
    if args.autotest:
        from .autotest import run
        sys.exit(run(config, audio=not args.sans_audio))
    if args.validation:
        from .validation import run as validate
        sys.exit(validate(config, audio=not args.sans_audio, autotest=not args.sans_autotest))
    if args.demarrage_windows:
        from . import services
        state = services.autostart(None if args.demarrage_windows == "etat" else args.demarrage_windows == "oui")
        return print("Le démarrage avec Windows n'existe que sous Windows." if state is None else
                     "Jarvis se lancera à chaque ouverture de session Windows." if state else
                     "Jarvis ne se lance pas avec Windows.")
    if args.micros:
        from .voice import list_microphones
        return print(list_microphones())
    interactive = not (args.commande or args.texte)
    if interactive and already_running():
        if args.demarrage:                      # lancé par Windows alors qu'il tourne déjà : rien à dire
            return None
        return popup("Jarvis est déjà lancé (la forme est dans le coin de l'écran).")
    from . import services
    previous = None
    if interactive or args.texte:
        if args.demarrage:
            try:
                services.attendre_session(config)
            except Exception as e:
                print(f"[services] {type(e).__name__}: {e}")
        previous = services.ouvrir_session()
    if config["cerveau"]["fournisseur"] == "forfait" and not logged_in():
        if silent:
            return popup("Jarvis n'est pas encore connecté à ton compte Claude.\n"
                         "Double-clique sur Connexion-Claude.bat, puis relance Jarvis.")
        login()
    from . import grand
    if interactive:
        grand.voix_attendue(config)             # 0.45 : le gros modèle attend que Whisper soit sur la carte
    try:
        notes = local_notes(config)
    except Exception as e:
        notes = []
        print(f"[local] {type(e).__name__}: {e}")
    try:
        core = boot(config)
    except RuntimeError as e:
        sys.exit(f"\n[!] {e}")
    if previous is not None:
        try:
            if previous["existe"] and not previous["propre"]:
                print("Session précédente : " + ("le PC a redémarré" if previous["redemarre"] else "arrêt brutal")
                      + (" pendant un travail." if previous["travail"] else ", aucun travail en cours."))
            notes = notes + services.notes_reprise(previous, config)
        except Exception as e:
            print(f"[services] reprise : {type(e).__name__}: {e}")
    core.startup_notes = notes if interactive or args.texte else []
    if args.commande:
        for note in notes:
            print(f"[!] {note}")
    if args.commande:
        return print(core.ask(args.commande))
    if args.texte:
        run_text(core)
        return services.fermer_session()
    try:
        run_app(core)
    except ImportError as e:
        grand.voix_prete()
        print(f"\n[!] Module voix manquant ({e}). Relancez install.bat, ou utilisez Jarvis-texte.bat.")
        print("    Passage en mode texte.\n")
        run_text(core)
    services.fermer_session()                   # sortie voulue (« au revoir », menu Quitter)
    grand.fermer(config)


if __name__ == "__main__":
    main()
