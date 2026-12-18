"""Le coeur de Jarvis : un seul cerveau partagé entre la voix, le clavier, l'interface, Telegram et le planning."""
from __future__ import annotations

import re
import threading
import time
import unicodedata

from . import chrono, direct, tools
from .brain import make_brain
from .config import DATA
from .tools import registry

OUI = re.compile(r"\b(oui|ouais|yes|ok|okay|d'accord|vas-y|vas y|confirme|affirmatif|absolument|bien sur|fais-le|fais le)\b")
QUIT = re.compile(r"^(au revoir|arrete-toi|arrete toi|eteins-toi|eteins toi|quitte|quitter|exit|quit)( jarvis)?[ .!]*$")
NON = re.compile(r"\b(non|no|annule|stop|surtout pas|negatif|laisse tomber)\b")


INTERROMPU = "(interrompu)"
TROP_LONG = "Je n'y arrive pas, j'arrête. Redis-moi plus précisément, ou dis « prends ton temps »."



def plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return s.lower().strip()


def journal(kind: str, text: str) -> None:
    """Trace des échanges dans data/journal.log (utile pour comprendre un raté après coup)."""
    try:
        DATA.mkdir(exist_ok=True)
        with open(DATA / "journal.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{kind}] {' '.join(str(text).split())}\n")
    except OSError:
        pass


ACTIONS = {     # ce que la bulle affiche pendant qu'un outil travaille
    "ouvrir_application": "J'ouvre {nom}", "fermer_application": "Je ferme {nom}", "ouvrir_url": "J'ouvre la page",
    "recherche_navigateur": "J'ouvre la recherche", "WebSearch": "Je cherche sur Internet",
    "WebFetch": "Je lis une page web", "web_search": "Je cherche sur Internet", "meteo": "Je regarde la météo",
    "lire_page_web": "Je lis une page web", "chercher_web": "Je cherche sur Internet", "navigateur": "Je navigue sur le site",
    "lister_dossier": "Je regarde le dossier", "lire_fichier": "Je lis le fichier", "ecrire_fichier": "J'écris le fichier",
    "chercher_fichiers": "Je cherche le fichier", "taille_dossiers": "Je mesure les dossiers",
    "copier": "Je copie", "deplacer": "Je déplace", "supprimer": "Je mets à la corbeille", "ouvrir_fichier": "J'ouvre le fichier",
    "archive": "Je prépare l'archive", "telecharger": "Je télécharge", "afficher": "Je prépare la fiche",
    "envoyer_email": "Je prépare l'e-mail", "lire_emails": "Je lis tes e-mails",
    "emails_a_traiter": "Je regarde tes mails suivis", "repondre_email": "Je prépare la réponse", "capture_ecran": "Je regarde l'écran",
    "souris": "Je clique", "taper_texte": "J'écris", "raccourci_clavier": "J'appuie sur les touches",
    "volume": "Je règle le volume", "media": "Je pilote la lecture", "executer_powershell": "J'exécute une commande",
    "logiciels": "Je m'occupe du logiciel", "reglage_windows": "Je change le réglage", "infos_systeme": "Je regarde l'état du PC",
    "agenda": "Je regarde l'agenda", "contacts": "Je regarde les contacts", "taches": "Je regarde tes tâches",
    "memoriser": "Je le retiens", "se_souvenir": "Je cherche dans ma mémoire", "chercher_index": "Je cherche dans tes documents",
    "index_pc": "Je regarde l'index", "historique": "Je cherche dans l'historique", "lancer_mission": "Je lance la mission",
    "planifier": "Je le programme", "minuteur": "Je lance le minuteur", "rappel": "Je note le rappel",
    "creer_extension": "Je m'ajoute une capacité", "renfort_claude": "Je passe la main à Claude", "profil_modele": "Je change de modèle", "refaire": "Je refais {nom}", "faire_le_bilan": "Je fais mon bilan", "marees": "Je regarde la marée", "attendre": "Je patiente", "reglages": "Je change le réglage", "tele": "Je commande la télé", "maison": "Je commande {appareil}", "regle": "Je note la règle", "annuler": "J'annule", "interface": "Je pilote {fenetre}",
    "apprendre_procedure": "Je retiens comment faire", "proposition_procedure": "Je m'occupe de la procédure",
    "lancer_travail": "Je prépare le travail", "travaux": "Je regarde les travaux",
    "confier_a_hermes": "Je confie le travail à Hermes",
    "liberer_carte_graphique": "Je libère la carte graphique", "envoyer_sur_telephone": "J'envoie sur ton téléphone",
}


class Channel:
    """Un moyen de parler à l'utilisateur. Les sous-classes : console, voix, Telegram, interface."""
    name = "console"

    def confirm(self, question: str) -> bool:
        return bool(OUI.search(plain(input(f"   ❓ {question} (oui/non) > "))))

    def notify(self, message: str) -> None:
        print(f"\n🔔 {message}")


class Core:
    def __init__(self, config: dict):
        self.config = config
        self.lock = threading.RLock()           # une seule demande traitée à la fois
        self.default: Channel = Channel()       # canal principal (voix ou console)
        self.channel: Channel | None = None     # canal de la demande en cours
        self.observers: list = []               # fonctions(kind, text) : interface, journal...
        self.extra_notifiers: list = []         # ex. Telegram : reçoit aussi les notifications
        self.last = time.time()                 # fin de la dernière demande (les travaux longs attendent le calme)
        self.trace: list = []                   # appels d'outils de la dernière demande
        self.aside: list[str] = []              # ordres directs exécutés sans le cerveau, à lui raconter ensuite
        self.late = False                       # la demande en cours a dépassé son délai
        self.interrupted = False                # la demande en cours a été arrêtée (« stop », menu Annuler)
        self.coupee = False                     # il lui a coupé la parole : le cerveau l'apprend à la demande suivante
        self.hermes_actif = False               # un travail est en cours chez Hermes
        self.hermes_stop: threading.Event | None = None
        tools.runtime.config = config
        tools.runtime.core = self
        tools.runtime.log = journal
        tools.runtime.confirm = self.confirm
        tools.runtime.notify = self.notify
        self.brain = make_brain(config, on_tool=self._on_tool)

    # --- événements -------------------------------------------------------
    def emit(self, kind: str, text: str) -> None:
        if kind not in ("etat", "niveau", "action"):
            journal(kind, text)
        for obs in list(self.observers):
            try:
                obs(kind, text)
            except Exception:
                pass

    def _on_tool(self, name: str, args: dict) -> None:
        short = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in (args or {}).items())
        print(f"   ⚙ {name}({short})")
        self.emit("outil", f"{name}({short})")
        label = ACTIONS.get(name, "Je m'en occupe")
        try:
            label = label.format(**{k: str(v)[:30] for k, v in (args or {}).items()})
        except (KeyError, IndexError, ValueError):
            label = label.split("{")[0].strip()
        self.emit("action", label)
        self.emit("etat", "agit")

    # --- demandes ---------------------------------------------------------
    def ask(self, text: str, channel: Channel | None = None, note: bool = True, stream=None) -> str:
        """note=False : demande interne (étape d'un travail long), ni retenue ni proposée en procédure.
        stream : fonction(morceau) qui reçoit la réponse pendant qu'elle s'écrit (voix en flux continu)."""
        with self.lock:
            self.channel = channel or self.default
            tools.runtime.demande += 1
            if note:
                tools.runtime.phrase = text
            trace = tools.runtime.suivi = self.trace = []       # appels d'outils de cette demande
            self.interrupted = False
            try:
                self.emit("vous", text)
                if note and self.config.get("ordres_directs", True):
                    answer = self._direct(text)
                    if answer is not None:
                        self.emit("jarvis", answer)
                        return answer
                self.emit("etat", "réfléchit")
                if note:                            # demande complexe : confiée à Hermes, le moteur des tâches longues
                    answer = self._route_hermes(text)
                    if answer is not None:
                        self.emit("jarvis", answer)
                        return answer
                if registry.dirty:
                    registry.dirty = False
                    self.brain.reload_tools()
                asked = text
                if note and self.config.get("rappel_automatique", True):
                    t1 = time.monotonic()
                    try:                        # ce qu'elle sait déjà sur le sujet, glissé devant la demande
                        block = tools.souvenirs.recall_block(text, getattr(self.brain, "system", ""))
                    except Exception as e:
                        block = ""
                        print(f"[rappel] {type(e).__name__}: {e}")
                    if block:
                        asked = block + asked
                        journal("rappel", f"{block.count(chr(10) + '- ')} souvenir(s) glissé(s)")
                    if chrono.current is not None:
                        chrono.current.mesure("rappel", time.monotonic() - t1)
                if self.aside:                  # le cerveau apprend ce qui a été fait sans lui
                    asked = ("[Fait directement depuis ta dernière réponse, sans toi : " + " ; ".join(self.aside)
                             + "]\n" + asked)
                    self.aside = []
                if self.coupee:
                    self.coupee = False
                    asked = ("[Il vient de te couper la parole : ta réponse précédente n'a pas été entendue en "
                             "entier et ce que tu faisais est abandonné. Ne la reprends pas ; réponds à ceci, très "
                             "brièvement.]\n" + asked)
                t0 = time.monotonic()
                self.brain.on_text = stream
                self.late = False
                guard = self._deadline(text, note)
                try:
                    answer = self.brain.ask(asked)
                finally:
                    self.brain.on_text = None
                    if guard is not None:
                        guard.set()
                if self.late:                       # délai dépassé : elle s'arrête et le dit, au lieu de tourner
                    journal("délai", f"demande arrêtée après {time.monotonic() - t0:.0f} s : {text}")
                    self.interrupted = False
                    answer = TROP_LONG
                    self.emit("jarvis", answer)
                    return answer
                if chrono.current is not None:
                    chrono.current.mesure("cerveau", time.monotonic() - t0)
                if self.interrupted:                # arrêtée en route : ni dite, ni retenue
                    journal("coupure", f"demande arrêtée : {text}")
                    self.emit("jarvis", INTERROMPU)
                    return INTERROMPU
                # la liste de liens ajoutée après une recherche web n'est ni dite ni affichée
                answer = re.sub(r"\n\s*sources?\s*:.*\Z", "", answer, flags=re.S | re.I).strip() or answer
                self.emit("jarvis", answer)
                try:                                # mis de côté : les faits durables seront retenus au calme
                    if not note:
                        return answer
                    tools.souvenirs.note(text, answer)
                    tools.competences.note(text, answer, trace)     # manipulation réussie : à proposer en procédure
                except Exception:
                    pass
                return answer
            finally:
                tools.runtime.suivi = None
                self.last = time.time()
                self.emit("etat", "repos")
                self.channel = None

    def _deadline(self, text: str, note: bool):
        """Garde-fou : passé cerveau.delai_max secondes (90 par défaut ; 300 pour une étape de travail long ou
        s'il a dit « prends ton temps »), la demande est interrompue ; quinze secondes plus tard, abandonnée de
        force. 0 = pas de limite."""
        try:
            limit = float((self.config.get("cerveau") or {}).get("delai_max", 90) or 0)
        except (TypeError, ValueError):
            limit = 90.0
        if limit <= 0:
            return None
        if not note or re.search(r"prends? (?:tout )?(?:ton|le) temps", plain(text)):
            limit = max(limit, 300.0)
        done = threading.Event()

        def watch() -> None:
            if done.wait(limit):
                return
            waited = False
            while self.hermes_actif:            # travail confié à Hermes en cours de route : il a son propre délai
                waited = True
                if done.wait(2):
                    return
            if waited and done.wait(limit):     # le temps de formuler la réponse après le retour de Hermes
                return
            self.late = True
            print(f"[délai] {limit:.0f} s dépassées, j'interromps : {text[:80]}")
            self.cancel()
            if not done.wait(15):
                abort = getattr(self.brain, "abort", None)
                if abort is not None:
                    try:
                        abort()
                    except Exception as e:
                        print(f"[délai] {type(e).__name__}: {e}")
        threading.Thread(target=watch, daemon=True).start()
        return done

    def _direct(self, text: str) -> str | None:
        """Ordre simple reconnu sur place : exécuté sans le cerveau. None = au cerveau (doute ou échec)."""
        try:
            order = direct.match(text, self.config)
        except Exception as e:
            print(f"[direct] {type(e).__name__}: {e}")
            return None
        if order is None:
            return None
        t0 = time.monotonic()
        if order.tool:
            self._on_tool(order.tool, order.args)
        try:
            answer = direct.run(order, tools.execute)
        except Exception as e:
            answer = None
            print(f"[direct] {type(e).__name__}: {e}")
        if answer is None:
            journal("direct", f"échec, le cerveau prend la suite : {text}")
            return None
        if chrono.current is not None:
            chrono.current.voie = "direct"
            chrono.current.mesure("direct", time.monotonic() - t0)
        journal("direct", f"{order.kind} en {(time.monotonic() - t0) * 1000:.0f} ms")
        self.aside = (self.aside + [f"« {text} » → {answer}"])[-8:]
        return answer

    # --- Hermes, moteur des tâches complexes ---------------------------------
    def _route_hermes(self, text: str) -> str | None:
        """Demande complexe reconnue : confiée à Hermes. None = le cerveau de Jarvis s'en charge."""
        from . import hermes
        try:
            task = hermes.route(text, self.config)
        except Exception as e:
            print(f"[hermes] {type(e).__name__}: {e}")
            return None
        if task is None:
            return None
        explicit = task != " ".join(text.split())
        answer = self.hermes_task(task, fallback=not explicit)
        if answer is None:
            return None
        if chrono.current is not None:
            chrono.current.voie = "hermes"
        if answer != INTERROMPU:
            self.aside = (self.aside + [f"« {text} » confié à Hermes → {answer[:300]}"])[-8:]
        return answer

    def hermes_task(self, task: str, fallback: bool = False) -> str | None:
        """Confie un travail à Hermes et attend sa réponse. fallback=True : None si Hermes n'est pas en état
        (le cerveau prend la demande) ; sinon la raison est renvoyée en clair."""
        from . import hermes, local
        state = hermes.check(self.config)
        if not state["ok"]:
            journal("hermes", f"indisponible ({state['etat']}) : {task}")
            return None if fallback else state["message"]
        if not state["local"]:                  # rien ne part vers un modèle en ligne sans un oui
            route = hermes.model_route()
            if not self.confirm("Hermes est réglé sur un modèle en ligne : " + ", ".join(route["en_ligne"])
                                + ". J'envoie quand même cette demande hors du PC ?"):
                journal("hermes", "modèle en ligne refusé : rien n'est parti")
                return None if fallback else "Je n'ai rien envoyé : Hermes est réglé sur un modèle en ligne."
        elif self.config["cerveau"].get("fournisseur") in ("ollama", "mixte") and state["modele"]:
            try:                                # un seul gros modèle sur la carte : celui de Hermes pendant son travail
                local.unload_others(self.config, keep=state["modele"])
            except Exception:
                pass
        self.emit("action", "Je confie le travail à Hermes")
        self.emit("etat", "agit")
        journal("hermes", f"travail lancé : {task}")
        stop = self.hermes_stop = threading.Event()
        self.hermes_actif = True
        t0 = time.monotonic()
        try:
            res = hermes.run(self.config, task, confirm=self.confirm, on_event=self._hermes_event, cancel=stop,
                             session=hermes.session_id(self.config), instructions=hermes.instructions(self.config))
        finally:
            self.hermes_actif = False
            self.hermes_stop = None
        if chrono.current is not None:
            chrono.current.mesure("hermes", time.monotonic() - t0)
        journal("hermes", f"{res['etat']} en {res['duree']:.0f} s, {len(res['outils'])} outil(s), "
                          f"{res['accords']} accord(s), modèle {res['modele'] or '?'}"
                          + (f" : {res['erreur'][:200]}" if res["erreur"] else ""))
        if res["ok"]:
            return res["texte"]
        if res["etat"] == "arrete":
            return INTERROMPU
        if res["etat"] == "refuse" and fallback:
            return None
        if res["etat"] == "delai":
            return "Hermes n'a pas fini dans le temps prévu, je l'ai arrêté. Dis-moi si je relance."
        return "Hermes n'a pas abouti" + (f" : {res['erreur'][:200]}" if res["erreur"] else ".")

    def _hermes_event(self, event: dict) -> None:
        name = event.get("event")
        if name == "tool.started":
            tool = str(event.get("tool") or "")
            print(f"   ⚙ hermes:{tool}({str(event.get('preview') or '')[:80]})")
            self.emit("outil", f"hermes:{tool}({str(event.get('preview') or '')[:120]})")
            if not tool.startswith("mcp_jarvis_"):      # les outils de Jarvis s'annoncent eux-mêmes
                self.emit("action", f"Hermes travaille ({tool})")
                self.emit("etat", "agit")
        elif name == "tool.completed" and event.get("error"):
            self.emit("outil", f"hermes:{event.get('tool')} a échoué : {str(event.get('preview') or '')[:120]}")

    def cancel(self) -> bool:
        """Interrompt la demande en cours (menu « Annuler »)."""
        if self.hermes_actif and self.hermes_stop is not None:
            self.interrupted = True
            self.hermes_stop.set()              # le travail est arrêté chez Hermes ; le cerveau aussi, plus bas
        stop = getattr(self.brain, "cancel", None)
        if stop is None:
            return False
        self.interrupted = True
        try:
            stop()
            return True
        except Exception:
            return False

    def reset(self) -> None:
        with self.lock:
            self.brain.reset()

    def confirm(self, question: str, detail: str = "") -> bool:
        """La question courte est dite ou affichée par le canal ; le détail n'est qu'affiché."""
        self.emit("question", question + ("\n" + detail if detail else ""))
        return (self.channel or self.default).confirm(question)

    def notify(self, message: str) -> None:
        self.emit("notification", message)
        for target in [self.default] + self.extra_notifiers:
            try:
                target.notify(message)
            except Exception as e:
                print(f"[notification] {type(e).__name__}: {e}")
