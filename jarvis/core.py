"""Le coeur de Jarvis : un seul cerveau partagé entre la voix, le clavier, l'interface, Telegram et le planning."""
from __future__ import annotations

import json
import os
import queue
import re
import threading
import time
import unicodedata
from pathlib import Path

from . import config as _cfgmod
from . import accords, chrono, direct, habitudes, tools
from .brain import make_brain
from .config import DATA
from .tools import registry

OUI = re.compile(r"\b(oui|ouais|yes|ok|okay|d'accord|vas-y|vas y|confirme|affirmatif|absolument|bien sur|fais-le|fais le)\b")
QUIT = re.compile(r"^(au revoir|arrete-toi|arrete toi|eteins-toi|eteins toi|quitte|quitter|exit|quit)( jarvis)?[ .!]*$")
NON = re.compile(r"\b(non|no|annule|stop|surtout pas|negatif|laisse tomber)\b")


INTERROMPU = "(interrompu)"
SANS_REPONSE = "Décide toi-même au mieux et continue sans poser de question."
CHEMINS = ("chemin", "fichier", "source", "destination", "dossier", "cible", "sortie", "path", "file")
TROP_LONG = "Je n'y arrive pas, j'arrête. Redis-moi plus précisément, ou dis « prends ton temps »."
# Une action annoncée (« je lance », « c'est fait ») alors qu'aucun outil n'a réussi : le petit modèle local le fait.
ANNONCE = re.compile(r"\b(?:je (?:te |vous )?(?:le |la |les |l')?(?:lance|relance|demarre|ouvre|telecharge|cree|genere|"
                     r"anime|retouche|envoie|installe|bascule|passe en)\b|j'ai (?:bien )?(?:lance|relance|demarre|ouvert|"
                     r"cree|genere|anime|retouche|envoye|installe|bascule|change|active|fait)\b|c'est (?:fait|lance|parti|"
                     r"regle|active)\b(?! (?:avec|de|par|en \d))|(?:telechargement|generation|creation|video|image) (?:est )?lancee?\b|"
                     r"je m'en occupe|mode local active)")
AUTOMATIQUE = re.compile(r"\[(?:Règle|Instruction planifiée) « .*? »\] ", re.S)      # demandes que Jarvis se fait elle-même
ETRANGER = re.compile(r"^\[Écran|^- \[(?:e-mail|document) ", re.M)        # souvenirs écrits par quelqu'un d'autre que lui
LONGS = {"creer", "verifier_workflow", "executer_powershell", "telecharger", "chercher_web", "lire_page_web"}
# 0.40 : la dernière réponse de Jarvis et son heure (time.monotonic) : l'écoute s'en sert pour savoir si une phrase
# entendue sans mot de réveil lui est adressée (suite de l'échange) ou vient d'une conversation de la pièce.
DERNIERE = {"texte": "", "t": 0.0, "dit": ""}
CLAUDE_OK = {"forfait": "Tu veux vraiment passer sur Claude ? Tes demandes partiraient en ligne.",
             "mixte": "Le mode mixte peut envoyer des demandes à Claude, en ligne. Je l'active ?"}



def plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return s.lower().strip()


def journal(kind: str, text: str) -> None:
    """Trace des échanges dans data/journal.log (utile pour comprendre un raté après coup). Jamais un mot de passe."""
    text = accords.masquer(text)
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
    "lire_page_web": "Je lis une page web", "chercher_web": "Je cherche sur Internet", "repondre_web": "Je cherche sur Internet",
    "lire_resultat": "Je lis l'article", "titres_du_jour": "Je regarde les titres", "navigateur": "Je navigue sur le site",
    "lister_dossier": "Je regarde le dossier", "lire_fichier": "Je lis le fichier", "ecrire_fichier": "J'écris le fichier",
    "chercher_fichiers": "Je cherche le fichier", "taille_dossiers": "Je mesure les dossiers",
    "copier": "Je copie", "deplacer": "Je déplace", "supprimer": "Je mets à la corbeille", "ouvrir_fichier": "J'ouvre le fichier",
    "archive": "Je prépare l'archive", "telecharger": "Je télécharge", "afficher": "Je prépare la fiche",
    "envoyer_email": "Je prépare l'e-mail", "lire_emails": "Je lis tes e-mails",
    "emails_a_traiter": "Je regarde tes mails suivis", "repondre_email": "Je prépare la réponse", "capture_ecran": "Je regarde l'écran",
    "souris": "Je clique", "cliquer": "Je clique sur {nom}", "geste": "Je m'en occupe", "numeros": "Je numérote l'écran",
    "voir_ecran": "Je regarde l'écran", "taper_texte": "J'écris", "raccourci_clavier": "J'appuie sur les touches",
    "volume": "Je règle le volume", "media": "Je pilote la lecture", "executer_powershell": "J'exécute une commande",
    "logiciels": "Je m'occupe du logiciel", "reglage_windows": "Je change le réglage", "infos_systeme": "Je regarde l'état du PC",
    "agenda": "Je regarde l'agenda", "contacts": "Je regarde les contacts", "taches": "Je regarde tes tâches",
    "memoriser": "Je le retiens", "se_souvenir": "Je cherche dans ma mémoire", "chercher_index": "Je cherche dans tes documents",
    "index_pc": "Je regarde l'index", "historique": "Je cherche dans l'historique", "lancer_mission": "Je lance la mission",
    "planifier": "Je le programme", "minuteur": "Je lance le minuteur", "rappel": "Je note le rappel",
    "creer_extension": "Je m'ajoute une capacité", "renfort_claude": "Claude s'en occupe", "profil_modele": "Je change de modèle", "refaire": "Je refais {nom}", "faire_le_bilan": "Je fais mon bilan", "marees": "Je regarde la marée", "attendre": "Je patiente", "reglages": "Je change le réglage", "tele": "Je commande la télé", "maison": "Je commande {appareil}", "regle": "Je note la règle", "annuler": "J'annule", "interface": "Je pilote {fenetre}",
    "apprendre_procedure": "Je retiens comment faire", "proposition_procedure": "Je m'occupe de la procédure",
    "lancer_travail": "Je prépare le travail", "travaux": "Je regarde les travaux",
    "confier_a_hermes": "Je confie le travail à Hermes", "projet": "Je m'occupe du projet", "blender": "Je pilote Blender",
    "ressources": "Je regarde la mémoire", "services": "Je vérifie mes services",
    "liberer_carte_graphique": "Je libère la carte graphique", "envoyer_sur_telephone": "J'envoie sur ton téléphone",
    "trier_fichiers": "Je m'occupe des fichiers", "fichier_recent": "Je prends le dernier", "lire_media": "Je lance {titre}",
    "ecrire_mail": "Je rédige le mail", "suite_mail": "Je m'occupe du brouillon", "calculer_et_noter": "Je calcule",
    "creer_document": "Je crée le document", "preparer_journee": "Je fais le point", "resumer_fichier": "Je lis le document",
    "habitudes": "Je fais comme d'habitude",
}


def looks_like_path(value: str) -> bool:
    value = str(value).strip()
    return bool(0 < len(value) < 300 and "\n" not in value and re.search(
        r"^(?:[A-Za-z]:[\\/]|~|\.{1,2}[\\/]|/|\\\\)|[\\/][^\\/]+\.[A-Za-z0-9]{1,6}$|^[^\\/ ]+\.[A-Za-z0-9]{1,6}$", value))


def paths(args: dict | None) -> list[str]:
    """Les fichiers et dossiers qu'un appel d'outil désigne (pour la vue « travail »)."""
    out = []
    for key, value in (args or {}).items():
        if not isinstance(value, str) or not any(k in key.lower() for k in CHEMINS):
            continue
        value = value.strip().split(" (")[0]
        if looks_like_path(value) or value in ("bureau", "documents", "telechargements", "images"):
            out.append(value)
    return out[:6]


def code_of(name: str, args: dict | None) -> str:
    """Le code qu'un appel d'outil écrit ou exécute (fichier texte, commande)."""
    args = args or {}
    for key in ("contenu", "commande", "script", "code"):
        value = args.get(key)
        if isinstance(value, str) and value.strip() and (key != "contenu" or name in ("ecrire_fichier", "creer_extension")):
            return value[:20000]
    return ""


def _recettes() -> str:
    """Noms exacts des recettes d'image et de vidéo (le petit modèle invente sinon « veste en cuir rouge »)."""
    try:
        from .tools.creation import recipes
        return " ; ".join(f"{n} ({r['description'].split('.')[0].split(' (')[0]})" for n, r in recipes().items())
    except Exception:
        return ""


IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".mp4", ".mov", ".webm")


def attachments_block(pieces: list) -> str:
    """Texte glissé devant une demande à laquelle des fichiers sont joints (fenêtre de conversation ou dépôt
    sur la forme) : texte des documents donné tel quel (le petit modèle oublie de lire et invente), images
    désignées par leur chemin et leur rang (« la première », « la deuxième »)."""
    lines, docs, images = [], False, False
    for rang, piece in enumerate(pieces[:8], 1):
        path = Path(str(piece))
        if not path.is_file():
            continue
        if path.suffix.lower() in IMAGES:
            images = True
            lines.append(f"{rang}) {path.name} ({path}) : image ou vidéo.")
            continue
        text = ""
        try:
            if path.suffix.lower() in (".txt", ".md", ".csv", ".json", ".py", ".log", ".yaml", ".yml", ".html", ".js"):
                text = path.read_text(encoding="utf-8", errors="replace")
            else:
                from .tools import index
                text = index.extract(path)
        except Exception:
            text = ""
        text = text.strip()
        docs = docs or bool(text)
        if text and len(text) <= 12000:
            lines.append(f"{rang}) {path.name} ({path}) :\n\"\"\"\n{text}\n\"\"\"")
        elif text:
            lines.append(f"{rang}) {path.name} ({path}) : long document, début ci-dessous ; lis la suite avec "
                         f"lire_fichier.\n\"\"\"\n{text[:8000]}\n\"\"\"")
        else:
            lines.append(f"{rang}) {path.name} ({path}) : à ouvrir avec tes outils selon son type (illisible tel quel : "
                         "PDF scanné ou ancien .doc ?).")
    if not lines:
        return ""
    regles = []
    if docs:
        regles.append("Réponds à partir de ce contenu, sans inventer. Pour tout calcul (total, TVA, pourcentage), "
                      "utilise l'outil calculer. Un texte à rédiger (mail, lettre, résumé) s'écrit dans ta réponse : "
                      "ne l'envoie pas et ne crée pas de fichier sauf s'il le demande. Ne modifie jamais ces fichiers.")
    if images:
        noms = _recettes()
        regles.append("« La première », « la deuxième » désignent ces fichiers dans l'ordre : passe leurs chemins "
                      "complets aux outils. Pour créer ou retoucher : outil creer, action lancer"
                      + (", recette = un nom EXACT parmi : " + noms if noms else "")
                      + ". Le texte d'une recette s'écrit en anglais. Échange de visage : image = la photo à "
                      "modifier, image2 = celle dont on reprend le visage ; « entre les deux » = deux lancements en "
                      "inversant image et image2.")
    return ("[Fichiers joints à cette demande :\n" + "\n".join(lines)
            + ("\n" + " ".join(regles) if regles else "") + "]\n")


class Channel:
    """Un moyen de parler à l'utilisateur. Les sous-classes : console, voix, Telegram, interface."""
    name = "console"

    def confirm(self, question: str) -> bool:
        from . import adresse
        return adresse.accord(input(f"   ❓ {question} (oui/non) > ")) is True

    def notify(self, message: str) -> None:
        print(f"\n🔔 {message}")


class Core:
    etat, _agite_t, route, _claude_n, _route_gen = "repos", 0.0, "local", 0, 0     # valeurs d'attente (essais)
    reste, _en_suite, _hermes_ko = None, False, 0.0         # 0.45 : ordres enchaînés, Hermes déjà trouvé absent

    def __init__(self, config: dict):
        self.config = config
        self.lock = threading.RLock()           # une seule demande traitée à la fois
        self.on_mute: list = []                 # fonctions(coupée) appelées quand la voix est coupée ou remise
        self.default: Channel = Channel()       # canal principal (voix ou console)
        self.channel: Channel | None = None     # canal de la demande en cours
        self.observers: list = []               # fonctions(kind, text) : interface, journal...
        self.extra_notifiers: list = []         # ex. Telegram : reçoit aussi les notifications
        self.last = time.time()                 # fin de la dernière demande (les travaux longs attendent le calme)
        self.trace: list = []                   # appels d'outils de la dernière demande
        self.aside: list[str] = []              # ordres directs exécutés sans le cerveau, à lui raconter ensuite
        self.attachments: list[str] = []        # fichiers glissés sur la forme, joints à la prochaine demande
        self.late = False                       # la demande en cours a dépassé son délai
        self.interrupted = False                # la demande en cours a été arrêtée (« stop », menu Annuler)
        self.coupee = False                     # il lui a coupé la parole : le cerveau l'apprend à la demande suivante
        self.hermes_actif = False               # un travail est en cours chez Hermes
        self.hermes_stop: threading.Event | None = None
        self.preface = ""                       # conversation reprise : ses derniers échanges, glissés une fois
        self.panel = None                       # la fenêtre (hud.Hud), si elle existe : questions ouvertes à l'écran
        self.outil_long = 0                     # outils longs en cours (création ComfyUI, téléchargement…)
        self.erreurs: list[str] = []            # erreurs d'outils de la demande en cours
        tools.runtime.apres = self._after_tool
        tools.runtime.config = config
        tools.runtime.core = self
        tools.runtime.log = journal
        tools.runtime.confirm = self.confirm
        tools.runtime.notify = self.notify
        self.route = "local"                    # 0.40 : qui répond en mode mixte (témoin visuel et sonore)
        self._claude_n = 0                      # travaux de Claude en cours (réponse, étape d'une tâche longue)
        self._route_gen = 0
        self._route_lock = threading.Lock()
        self.etat, self._agite_t = "repos", 0.0  # état affiché, fin du dernier « parle / réfléchit / agit »
        from . import brain as _brainmod
        _brainmod.on_route = self._route
        self.brain = make_brain(config, on_tool=self._on_tool)
        self.warm()
        if not os.environ.get("JARVIS_SANS_FENETRE"):
            try:                        # « mes plus gros fichiers » : réponse immédiate (parcours fait en fond)
                from .tools import gros_fichiers
                gros_fichiers.prechauffer()
            except Exception as e:
                print(f"[gros fichiers] {type(e).__name__}: {e}")
            try:                        # générations du Studio : bandeau de progression dans l'encadré
                from . import studio_suivi
                studio_suivi.demarrer(config)
            except Exception as e:
                print(f"[studio] suivi : {type(e).__name__}: {e}")
            try:                        # chantier applis : cartes des logiciels apprises en fond
                from . import cartes_applis
                cartes_applis.demarrer(config)
            except Exception as e:
                print(f"[applis] apprentissage : {type(e).__name__}: {e}")

    def warm(self) -> None:
        """Cerveau local : consigne et outils lus d'avance, en fond (première réponse rapide)."""
        def modules() -> None:                      # 0.45 : ordres vocaux chargés d'avance (0,2 à 0,5 s sur la 1re demande)
            try:
                from . import gardes, second_cerveau, web_voix  # noqa: F401
                from .tools import repondre_web, voir_ecran  # noqa: F401
                direct._modules_voix()
            except Exception as e:
                print(f"[préchauffage] {type(e).__name__}: {e}")
        threading.Thread(target=modules, daemon=True, name="prechauffage-ordres").start()
        target = getattr(self.brain, "local", None) or self.brain
        if hasattr(target, "warm"):
            threading.Thread(target=target.warm, daemon=True, name="prechauffage").start()

    # --- événements -------------------------------------------------------
    def emit(self, kind: str, text: str) -> None:
        if kind not in ("etat", "niveau", "action", "travail", "dictee", "flux", "conversation", "muet"):
            journal(kind, text)
        if kind == "jarvis":
            DERNIERE.update(texte=str(text), t=time.monotonic())
            if text not in (INTERROMPU, TROP_LONG):
                DERNIERE["dit"] = str(text)         # 0.45 : ce que « répète » redit
        elif kind == "etat":
            if self.etat in ("parle", "réfléchit", "agit") or text in ("parle", "réfléchit", "agit"):
                self._agite_t = time.monotonic()
            self.etat = text
        for obs in list(self.observers):
            try:
                obs(kind, text)
            except Exception:
                pass

    # --- témoin de bascule local <-> Claude (mode mixte) : liseré et petit son, jamais de phrase ------------
    def _route(self, route: str) -> None:
        """Appelé par le cerveau : « claude » (Claude se met au travail), « fin » (il a fini), « local »
        (le modèle local répond). Le retour au local attend qu'elle ait fini de dire la réponse de Claude."""
        if route == "claude":
            with self._route_lock:
                self._claude_n += 1
                self._route_gen += 1
            self._set_route("claude")
        elif route == "fin":
            with self._route_lock:
                self._claude_n = max(0, self._claude_n - 1)
                idle, gen = self._claude_n == 0, self._route_gen
            if idle:
                threading.Thread(target=self._retour_local, args=(gen,), daemon=True, name="temoin").start()
        elif route == "local" and not self._claude_n:
            self._set_route("local")

    def _set_route(self, route: str) -> bool:
        if self.mode() != "mixte":              # tout local ou tout Claude : pas de bascule à signaler
            return False
        with self._route_lock:
            if route == self.route:
                return False
            self.route = route
        self.emit("cerveau", route)
        try:
            from . import temoin
            temoin.jouer(route, self.config)
        except Exception as e:
            print(f"[témoin] {type(e).__name__}: {e}")
        return True

    def _retour_local(self, gen: int, calme: float = 1.5, attente: float = 180.0) -> None:
        """Retour au local quand Claude a fini ET qu'elle a fini de parler (calme d'1,5 s)."""
        end = time.monotonic() + attente
        time.sleep(0.3)
        while time.monotonic() < end:
            if self._claude_n or gen != self._route_gen:
                return                          # Claude s'est remis au travail entre-temps
            busy = self.etat in ("parle", "réfléchit", "agit")
            if not busy and time.monotonic() - self._agite_t >= calme:
                break
            time.sleep(0.2)
        if not self._claude_n and gen == self._route_gen:
            self._set_route("local")

    def _on_tool(self, name: str, args: dict) -> None:
        short = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in (args or {}).items())
        print(f"   ⚙ {name}({accords.masquer(short)})")      # console.log est gardé aussi
        self.emit("outil", f"{name}({short})")
        label = ACTIONS.get(name, "Je m'en occupe")
        try:
            label = label.format(**{k: str(v)[:30] for k, v in (args or {}).items()})
        except (KeyError, IndexError, ValueError):
            label = label.split("{")[0].strip()
        if name in LONGS:
            self.outil_long += 1                # le délai de la demande ne court pas pendant un outil long
        self.emit("action", label)
        self.emit("etat", "agit")
        self.work("debut", outil=name, libelle=label, detail=short[:300], fichiers=paths(args),
                  code=code_of(name, args))

    def _after_tool(self, name: str, args: dict, ok: bool, text: str, seconds: float) -> None:
        if name in LONGS:
            self.outil_long = max(0, self.outil_long - 1)
        if ok:
            tools.annulation.noter_action(name, args)
        else:
            self.erreurs.append(f"{name} : " + " ".join(str(text).split())[:300])
        self.work("fin", outil=name, ok=ok, duree=round(seconds, 2),
                  erreur="" if ok else " ".join(str(text).split())[:400])

    def work(self, event: str, **data) -> None:
        """Suivi du travail en cours, pour la vue « travail » de la fenêtre (étapes, fichiers, code, erreurs)."""
        self.emit("travail", json.dumps({"e": event, **data}, ensure_ascii=False))

    # --- demandes ---------------------------------------------------------
    def ask(self, text: str, channel: Channel | None = None, note: bool = True, stream=None,
            pieces: list | None = None) -> str:
        """Toute demande passe ici : elle est chronométrée et notée dans data/journal-ordres.jsonl (20/12)."""
        if not note and chrono.current is None:     # étape interne d'un travail : pas un ordre de JB
            return self._ask(text, channel, note, stream, pieces)
        own = chrono.current is None
        c = chrono.current or chrono.begin()
        if not c.texte:
            c.texte = str(text)
        answer = ""
        try:
            answer = self._ask(text, channel, note, stream, pieces)
            return answer
        finally:
            b = self.brain
            c.modele = c.modele or str(getattr(b, "model", "") or getattr(getattr(b, "local", None), "model", "")
                                       or type(b).__name__)
            if c.voie != "cerveau":
                c.modele = ""
            c.reponse = str(answer or "")
            c.fin_reponse = time.monotonic()
            if own:
                chrono.finish()

    def _ask(self, text: str, channel: Channel | None = None, note: bool = True, stream=None,
             pieces: list | None = None) -> str:
        """note=False : demande interne (étape d'un travail long), ni retenue ni proposée en procédure.
        stream : fonction(morceau) qui reçoit la réponse pendant qu'elle s'écrit (voix en flux continu).
        pieces : chemins de fichiers joints à la demande (fenêtre de conversation)."""
        pieces = list(dict.fromkeys(list(pieces or []) + self.attachments))    # + fichiers glissés, chacun une fois
        self.attachments = []
        if pieces and note:                         # dernier dépôt : visé par les consignes qui suivent (10 min)
            self._depot = (time.time(), [str(x) for x in pieces])
        if pieces:                                  # le Studio retrouve un chemin écorché par le modèle
            self.derniers_fichiers = (list(getattr(self, "derniers_fichiers", [])) + [str(x) for x in pieces])[-20:]
        attached = attachments_block(pieces)
        with self.lock:
            self.channel = channel or self.default
            tools.runtime.demande += 1
            tools.runtime.phrase = text if note else ""         # une étape interne n'est pas sa parole
            auto = AUTOMATIQUE.match(text) if note else None
            if auto:                                            # règle ou planning : sa consigne, pas le mail qui l'a déclenchée
                tools.runtime.phrase = text[len(auto.group(0)):].rsplit("Consigne à appliquer maintenant : ", 1)[-1]
            if auto or attached:
                accords.noter_lecture("fichier joint", text if auto else attached)
            trace = tools.runtime.suivi = self.trace = []       # appels d'outils de cette demande
            self.erreurs = []
            self.voie = ""                                      # « direct » si un ordre simple a suffi (écoute après)
            self.interrupted = self.late = False
            doc = None
            debut = time.time()                                 # ce qu'un outil (ou la recherche d'office) montre dès maintenant
            try:
                if not self._en_suite:              # la fin d'une phrase déjà affichée : pas une deuxième fois
                    self.emit("vous", text + ("\n📎 " + ", ".join(Path(str(p)).name for p in pieces) if attached else ""))
                self.work("demande", texte=text)
                if note and not attached and not self._en_suite and self.config.get("ordres_directs", True):
                    answer = self._direct(text)
                    if answer is not None:
                        self.emit("jarvis", answer)
                        return answer
                    if self.reste:                  # 0.45 : le début est fait, le cerveau prend la suite
                        return self._suite_au_cerveau(channel, stream)
                if note and not pieces:             # rien de joint, mais un fichier déposé il y a peu : c'est lui
                    t0, recents = getattr(self, "_depot", (0.0, []))
                    recents = [f for f in recents if Path(f).is_file()]
                    if recents and time.time() - t0 < self.DEPOT_S and self._vise_fichier(text):
                        pieces, attached = recents, attachments_block(recents)
                        self._depot = (time.time(), recents)        # on travaille dessus : la fenêtre repart
                        self.emit("etat", "📎 " + ", ".join(Path(f).name for f in recents))
                vue = False
                if note and not pieces:             # 0.45 : « cette photo-là, mets-lui… » : celle qu'il a devant les yeux
                    from . import regarde
                    try:
                        vus, manque = regarde.photo(text) if regarde.retouche(text) else ([], "")
                    except Exception as e:
                        print(f"[regarde] {type(e).__name__}: {e}")
                        vus, manque = [], ""
                    if manque:
                        self.emit("jarvis", manque)
                        return manque
                    if vus:
                        pieces, attached, vue = vus, attachments_block(vus), True
                        self._depot = (time.time(), vus)            # « et enlève-lui les lunettes » : la même
                        self.derniers_fichiers = (list(getattr(self, "derniers_fichiers", [])) + vus)[-20:]
                        self.emit("etat", "📎 " + Path(vus[0]).name)
                if note and pieces:                 # retouche ou vidéo d'un fichier déposé : droit au Studio
                    try:
                        answer = self._route_studio(text, pieces, tout_de_suite=vue or self._photo_a_retoucher(text, pieces))
                    except Exception as e:
                        print(f"[studio] {type(e).__name__}: {e}")
                        answer = "Le Studio a rencontré une erreur. Je reste à ton écoute."
                    if answer is not None:
                        self.emit("jarvis", answer)
                        return answer
                if note:                            # 0.45 : ComfyUI crée et aucun petit modèle : la demande attend son tour
                    from . import attente
                    if attente.concerne(self):
                        self.voie = "attente"
                        answer = attente.garder(self, text, channel, pieces)
                        self.emit("jarvis", answer)
                        return answer
                self.emit("etat", "réfléchit")
                from . import document              # 0.45 : résumé, comparaison, plan… : dit en bref, écrit dans l'encadré
                doc = document.preparer(text, self.config, self.channel, self.brain) if note else None
                from .brain import agace
                if doc is not None:
                    note_routes = False             # un texte à écrire : ni projet ni Hermes
                    doc.ouvrir()                    # l'encadré est là tout de suite
                elif note and hasattr(self.brain, "set_renfort") and agace(text):
                    note_routes = False             # il s'agace : droit au cerveau mixte (excuse, Claude reprend)
                else:
                    note_routes = note
                if note_routes:                     # création ou suite d'un projet : espace du projet, Hermes au travail
                    answer = self._route_projet(text, attached)
                    if answer is not None:
                        self.emit("jarvis", answer)
                        return answer
                if note_routes:                     # demande complexe : confiée à Hermes, le moteur des tâches longues
                    answer = self._route_hermes(text, attached)
                    if answer is not None:
                        self.emit("jarvis", answer)
                        return answer
                if registry.dirty:
                    registry.dirty = False
                    self.brain.reload_tools()
                asked = attached + text
                if note:
                    try:                        # 0.45 : ses mots à lui, appris, si la phrase en contient
                        asked = habitudes.bloc(text) + asked
                    except Exception as e:
                        print(f"[habitudes] {type(e).__name__}: {e}")
                if note and self.config.get("rappel_automatique", True):
                    t1 = time.monotonic()
                    try:                        # ce qu'elle sait déjà sur le sujet, glissé devant la demande
                        block = tools.souvenirs.recall_block(text, getattr(self.brain, "system", ""))
                    except Exception as e:
                        block = ""
                        print(f"[rappel] {type(e).__name__}: {e}")
                    if block:
                        asked = block + asked
                        accords.noter_lecture("souvenir", block, bool(ETRANGER.search(block)))
                        journal("rappel", f"{block.count(chr(10) + '- ')} souvenir(s) glissé(s)")
                    if chrono.current is not None:
                        chrono.current.mesure("rappel", time.monotonic() - t1)
                web, lu = "", False
                if note and not attached:       # 0.45 : question dont la réponse périme, cherchée avant le modèle
                    t1 = time.monotonic()
                    try:                        # … ou problème, achat, démarche : plusieurs recherches recoupées (approfondi.py)
                        from . import approfondi, web_voix
                        web = approfondi.preparer(self, text, stream, asked, doc is not None)
                        lu = approfondi.en_cours() is not None
                        if not lu:
                            trouve = web_voix.preparer(self, text, stream)
                            web, lu = trouve + web, bool(trouve)
                    except Exception as e:
                        print(f"[web] {type(e).__name__}: {e}")
                    if self.interrupted:
                        self.emit("jarvis", INTERROMPU)
                        return INTERROMPU
                    if web:
                        asked = web + asked
                        if lu:                      # « il est pressé », le fil rappelé : ce n'est pas un texte d'Internet
                            accords.noter_lecture("repondre_web", web)
                        if chrono.current is not None:
                            chrono.current.mesure("web", time.monotonic() - t1)
                if self.aside:                  # le cerveau apprend ce qui a été fait sans lui
                    asked = ("[Fait directement depuis ta dernière réponse, sans toi : " + " ; ".join(self.aside)
                             + "]\n" + asked)
                    self.aside = []
                if self.preface and note:           # conversation reprise : le fil est rendu au cerveau
                    asked, self.preface = self.preface + asked, ""
                if self.muted() and doc is None and not (web and approfondi.en_cours()):    # 0.44 : voix coupée → réponse écrite très courte
                    asked = "[Voix coupée : réponds par écrit, en une ou deux phrases courtes.]\n" + asked
                if self.coupee:
                    self.coupee = False
                    asked = ("[Il vient de te couper la parole : ta réponse précédente n'a pas été entendue en "
                             "entier et ce que tu faisais est abandonné. Ne la reprends pas ; réponds à ceci, très "
                             "brièvement.]\n" + asked)
                if doc is not None:                 # la forme attendue, en FIN de demande : le cache du modèle ne bouge pas
                    asked = doc.demande(asked)
                t0 = time.monotonic()
                def relay(chunk: str) -> None:      # la réponse au fil de l'écriture : à la voix et à la fenêtre
                    chunk = approfondi.a_dire(chunk) if web else chunk      # réponse approfondie : le détail va à l'écran
                    self.emit("flux", chunk)
                    if stream is not None:
                        stream(chunk)
                self.brain.on_text = relay
                if doc is not None:                 # la voix ne reçoit que ce qui se dit ; le reste s'écrit à l'écran
                    document.commencer(doc, relay)
                    self.brain.on_text = doc.recoit
                self.late = False
                guard = self._deadline(text + (" prends ton temps" if doc is not None else ""), note)
                avant, answer = len(trace), ""      # 0.45 : ce qui a été tenté en direct, sans succès, n'est pas de lui
                try:
                    answer = self.brain.ask(asked)
                finally:
                    self.brain.on_text = None
                    if guard is not None:
                        guard.set()
                    if doc is not None:             # même coupé en route, ce qui est écrit reste affiché
                        answer = document.conclure(doc, answer, self.late or self.interrupted, self.brain)
                if self.late and not (doc is not None and doc.montre):     # délai dépassé : elle s'arrête et le dit, au lieu de tourner
                    journal("délai", f"demande arrêtée après {time.monotonic() - t0:.0f} s : {text}")
                    self.interrupted = False
                    answer = TROP_LONG
                    self.emit("jarvis", answer)
                    return answer
                if chrono.current is not None:
                    chrono.current.mesure("cerveau", time.monotonic() - t0)
                if self.interrupted and not (self.late and doc is not None and doc.montre):     # arrêtée en route : ni dite, ni retenue
                    journal("coupure", f"demande arrêtée : {text}")
                    self.emit("jarvis", INTERROMPU)
                    return INTERROMPU
                # la liste de liens ajoutée après une recherche web n'est ni dite ni affichée
                answer = re.sub(r"\n\s*sources?\s*:.*\Z", "", answer, flags=re.S | re.I).strip() or answer
                if web:                             # réponse approfondie : le détail et ses vraies sources vont à l'écran
                    answer = approfondi.conclure(self, answer, doc)
                if web and not (doc is not None and doc.montre):    # IA locale injoignable : ce qu'Internet dit, plutôt que rien
                    answer = web_voix.secours(answer, web)
                if note and doc is None:
                    answer = self._honnete(answer, trace)
                    try:                            # rendu premium : réponse structurée, longue ou précise → encadré
                        from . import rendu
                        rendu.auto(text, answer, debut, trace, self.config,
                                   ecran=not (self.muted() or getattr(self.channel, "sans_ecran", False)))
                    except Exception as e:
                        print(f"[rendu] {type(e).__name__}: {e}")
                self.emit("jarvis", answer)
                try:                                # mis de côté : les faits durables seront retenus au calme
                    if not note:
                        return answer
                    tools.souvenirs.note(text, answer)
                    tools.competences.note(text, answer, trace)     # manipulation réussie : à proposer en procédure
                    if not attached:                    # 0.45 : la prochaine fois, sans le modèle
                        habitudes.observer(text, answer, trace[avant:])
                except Exception:
                    pass
                return answer
            finally:
                if doc is not None and not doc.fini:            # arrêtée avant le modèle : pas d'encadré « en cours » pour toujours
                    document.conclure(doc, "", True)
                tools.runtime.suivi = None
                self.last = time.time()
                self.work("repos")
                self.emit("etat", "repos")
                self.channel = None

    def _honnete(self, answer: str, trace: list) -> str:
        """Garde-fou : jamais « je lance » ou « c'est fait » sans action faite. Aucun outil appelé : le cerveau a
        une seconde chance d'appeler l'outil ; tous les outils en échec : l'erreur est dite telle quelle.
        0.45 : ni pour une question de JB, ni pour une réponse longue ou qui demande, et une seule relance par demande."""
        from .gardes import nature
        dit = plain(answer)
        if not ANNONCE.search(dit) or any(t.get("ok") for t in trace) or len(dit) > 160 \
                or dit.rstrip(" \"»)").endswith("?") or nature(tools.runtime.phrase) == "question":
            return answer
        if trace:
            journal("honnete", f"action annoncée, outils en échec : {answer[:150]}")
            err = self.erreurs[-1].split(" : ", 1)[-1] if self.erreurs else "l'outil a échoué"
            return "Je n'ai pas réussi, rien n'est lancé : " + err.removeprefix("ERREUR : ").rstrip(".") + "."
        if getattr(getattr(self.brain, "local", self.brain), "_relances", 0) and getattr(self.brain, "last_route", "") != "claude":
            journal("honnete", f"action annoncée sans outil après relance : {answer[:150]}")
            return "Je n'ai rien fait, je n'ai lancé aucune action. Redis-moi ce que tu veux, je m'en occupe vraiment."
        journal("honnete", f"action annoncée sans outil, seconde chance : {answer[:150]}")
        guard = self._deadline("", True)
        try:
            again = self.brain.ask("[Contrôle de Jarvis : tu viens de répondre « " + answer[:160] + " » sans appeler "
                                   "aucun outil, donc rien n'a été fait. Appelle MAINTENANT l'outil qui le fait "
                                   "vraiment. Si aucun outil ne le peut, dis-le en une phrase, sans prétendre l'avoir fait.]")
        except Exception as e:
            again = ""
            print(f"[honnete] {type(e).__name__}: {e}")
        finally:
            if guard is not None:
                guard.set()
        if any(t.get("ok") for t in trace):
            return again or answer
        if trace:
            err = self.erreurs[-1].split(" : ", 1)[-1] if self.erreurs else "l'outil a échoué"
            return "Je n'ai pas réussi, rien n'est lancé : " + err.removeprefix("ERREUR : ").rstrip(".") + "."
        if again and not ANNONCE.search(plain(again)) and not self.late and not self.interrupted:
            return again
        journal("honnete", "toujours sans outil : réponse remplacée")
        return "Je n'ai rien fait, je n'ai lancé aucune action. Redis-moi ce que tu veux, je m'en occupe vraiment."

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
        if self.mode() in ("ollama", "mixte"):          # un gros modèle local écrit plus lentement : son propre délai
            try:
                from . import config as _config
                limit = max(limit, _config.profile(self.config).get("delai_max") or 0)
            except Exception:
                pass
        from .effort import juger                       # « réfléchis bien », « creuse » : autant que « prends ton temps »
        if not note or re.search(r"prends? (?:tout )?(?:ton|le) temps", plain(text)) or juger(text).force == "bien":
            limit = max(limit, 300.0)
        done = threading.Event()

        def watch() -> None:
            if done.wait(limit):
                return
            waited = False
            while self.hermes_actif or self.outil_long:     # Hermes ou outil long (création…) : leur propre délai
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

    STUDIO_ORDRE = re.compile(
        r"\b(mets?|met|ajoute|rajoute|change|remplace|enleve|retire|transforme|habille|deguise|donne|fais|fait|cree|genere|"
        r"anime|animer|retouche|modifie|rends|colore|face ?swap|echange|swap|video|en video|bouger)\b", re.I)

    # consigne qui vise un fichier sans le nommer : « mets-lui un costume », « trouve le montant total »…
    VISE_FICHIER = re.compile(
        r"\b(mets?|met|ajoute|rajoute|change|remplace|enleve|retire|transforme|habille|deguise|donne|fais|fait|cree|"
        r"anime|retouche|modifie|rends|colore|ameliore|agrandis|recadre|lis|resume|trouve|cherche|extrais|releve|"
        r"traduis|analyse|explique|decris|compte|calcule|quel|quelle|quels|quelles|combien|montant|total|date|"
        r"remove|add|make|turn|put|dessus|dedans)\b")      # 21/12 : plus « le, la, ça, ce, lui… » seuls (toute phrase passait)

    # 22/12 : il faut aussi que la phrase DÉSIGNE le fichier (« lui », « dessus », « la photo », « anime-la »…) :
    # un verbe seul (« cherche », « donne », « quel », « explique ») rattachait toute question au fichier déposé,
    # pendant dix minutes. Fenêtre ramenée à trois minutes, relancée tant qu'on travaille dessus.
    DEPOT_S = 180
    DESIGNE_FICHIER = re.compile(
        r"\b(lui|dessus|dedans|la ?dessus|la ?dedans|celle ?la|celui ?la|"
        r"(?:la|cette|ma|sa) (?:photo|image|video|capture|facture|piece jointe)|l ?image|"
        r"(?:le|ce|mon) (?:fichier|document|pdf|doc|texte|tableau|scan|courrier|contrat|devis|clip|portrait)|"
        r"ce que je (?:viens de|t ?ai) (?:deposer?|envoyer?|donner?|mis|joint))\b")

    def _vise_fichier(self, text: str) -> bool:
        from .tools import studio
        said = studio._fold(text)
        if len(said.split()) < 2 or not self.VISE_FICHIER.search(said):
            return False
        return bool(self.DESIGNE_FICHIER.search(said)
                    or re.search(r"\w[- ](?:la|le|les|lui)\b\s*(?:[,.!?]|$| en | avec | dans | sur | pour | plus )",
                                 text.lower().replace("’", "'")))

    @staticmethod
    def _photo_a_retoucher(text: str, pieces: list) -> bool:
        """Une seule photo posée et une vraie retouche demandée : elle part sans panneau, le résultat s'ouvre à l'écran.
        Plusieurs fichiers, une vidéo, une question ou un rangement : comme avant."""
        from . import regarde
        return (len(pieces) == 1 and str(pieces[0]).lower().endswith(regarde.PHOTOS) and
                (regarde.retouche(text) or "?" not in text and bool(re.search(r"\bfais[- ]en (?:un|une|le|la)\b", text.lower()))))

    def _route_studio(self, text: str, pieces: list, tout_de_suite: bool = False) -> str | None:
        """Photo ou vidéo déposée + ordre de retouche ou d'animation : le Studio (127.0.0.1:8190) choisit le
        workflow et garde le résultat dans sa galerie ; Jarvis l'ouvre à l'écran dès qu'il est prêt. Sans le Studio :
        l'ancien chemin (Studio de ComfyUI). Le modèle local ne réfléchit pas (rapide, sûr avec un petit modèle)."""
        if not pieces:
            return None
        from .tools import studio
        media = [str(p) for p in pieces if str(p).lower().endswith(studio.IMAGE_EXT + studio.VIDEO_EXT)]
        if not media:
            return None
        said = studio._fold(text)
        from . import studio_guard                          # RÈGLE FERME (RELAIS.md) : refus clair, sans modèle
        refuse = studio_guard.refus(text, *(Path(m).name for m in media), reel=True)
        if "?" in text or len(said.split()) < 3 or not self.STUDIO_ORDRE.search(said):
            return None
        if re.search(r"\b(lis|resume|decris|explique|analyse|qu ?est ce|c ?est quoi|combien|traduis)\b", said):
            return None                                 # une question sur le fichier, pas une retouche
        if refuse:
            return refuse[:1].upper() + refuse[1:]
        from .tools import comfystudio
        video = bool(re.search(r"\bvideo|anime|animer|bouger|mouvement|face ?swap|echange", said))
        lora = ""
        m = re.search(r"\blora\s+([\w.\- ]{2,40}?)(?=[,.;]|$| avec| sur| pour| et )", said)
        if m:
            lora = m.group(1).strip()
        # une photo qu'il regarde ou vient de poser : la retouche part sans panneau à valider (« directement ») ; une vidéo, longue, garde le panneau
        if not lora and not (tout_de_suite and not video) and (((getattr(self, "config", None) or {}).get("studio_app") or {}).get("panneau", True)):
            # le panneau « Nouvelle création », prérempli avec ces fichiers : JB voit, règle et valide
            answer = comfystudio.preparer(text, "video" if video else "", 0, media[:3])
            if not answer.startswith("ERREUR"):
                tools.runtime.suivi.append({"outil": "studio_app", "arguments": {"action": "preparer", "fichiers": media[:3]},
                                            "ok": True})
                return answer
        if tout_de_suite and not video:                 # il continue à lui parler pendant que la photo se fait
            def fond() -> None:
                try:
                    rep = comfystudio.retoucher(text, media[:1], "image", lora)
                    if rep is None:
                        rep = studio.lancer(text, media[:1], "", "", lora) if studio.disponible() else "ERREUR : le Studio ne répond pas."
                except Exception as e:
                    rep = f"ERREUR : {type(e).__name__}: {str(e)[:120]}"
                from .brain import _said_creation
                self.notify("La retouche n'a pas marché : " + rep.removeprefix("ERREUR").lstrip(" :") if rep.startswith("ERREUR")
                            else _said_creation(rep))
            threading.Thread(target=fond, daemon=True, name="retouche-photo").start()
            tools.runtime.suivi.append({"outil": "creer", "arguments": {"recette": "studio", "fichiers": media[:1]}, "ok": True})
            return f"C'est parti au Studio, avec {Path(media[0]).name}. Je te montre le résultat, l'original ne bouge pas."
        answer = comfystudio.retoucher(text, media[:2], "video" if video else "", lora)
        if answer is None:                              # Studio injoignable : l'ancien chemin
            if not studio.disponible():
                return None
            answer = studio.lancer(text, media[:2], "video" if video else "", "", lora)
        tools.runtime.suivi.append({"outil": "creer", "arguments": {"recette": "studio", "fichiers": media[:2]},
                                    "ok": not answer.startswith("ERREUR")})
        if answer.startswith("ERREUR"):
            why = answer.removeprefix("ERREUR").lstrip(" :")
            return ("Non : " + why) if why.startswith("je ne fais pas") else "Ça n'a pas marché : " + why
        from .brain import _said_creation
        return _said_creation(answer)

    def _direct(self, text: str) -> str | None:
        """Ordre simple reconnu sur place : exécuté sans le cerveau. None = au cerveau (doute ou échec)."""
        try:                                        # 0.45 : « non, pas ça » retire ce qu'elle avait appris
            habitudes.entendre(text)
        except Exception as e:
            print(f"[habitudes] {type(e).__name__}: {e}")
        from . import attente
        oublie = attente.oublier(text)              # « laisse tomber » : la demande qui attendait ComfyUI
        if oublie:
            return oublie
        try:                                        # « passe en local », « reviens sur Claude » : tout de suite
            kind = direct.mode_order(text)
        except Exception:
            kind = None
        if kind == "etat":
            mode = self.mode()
            where = "par Claude, le forfait" if mode == "forfait" else (
                ("en local" if mode == "ollama" else "en mixte") + f", sur {_cfgmod.profile(self.config)['modele']}")
            from . import grand
            if mode != "forfait" and grand.cible(self.config)[0]:       # 0.45 : le modèle qui répond vraiment, et pourquoi
                return f"Je tourne {'en local' if mode == 'ollama' else 'en mixte'}. {grand.etat_dit(self.config)}"
            return f"Je tourne {where}."
        if kind:
            self._on_tool("reglages", {"action": "changer", "reglage": "cerveau", "valeur": kind})
            answer = self.demander_mode(kind)
            ok = not answer.startswith("ERREUR")
            self._after_tool("reglages", {}, ok, answer, 0.0)
            journal("direct", f"mode {kind} : {answer}")
            answer = answer.removeprefix("ERREUR : ")
            self.aside = (self.aside + [f"« {text} » → {answer}"])[-8:]
            return answer
        try:
            suite = direct.enchainer(text, self.config)
        except Exception as e:
            print(f"[direct] {type(e).__name__}: {e}")
            return None
        if suite is None:
            return None
        t0, dits, reste = time.monotonic(), [], suite.reste
        for i, order in enumerate(suite.ordres):
            if order.tool:
                self._on_tool(order.tool, order.args)
            # un logiciel qui s'ouvre, puis un geste dedans : on attend sa fenêtre
            suivant = suite.ordres[i + 1].tool if i + 1 < len(suite.ordres) else ""
            attente = 10.0 if suivant in ("geste", "cliquer", "numeros", "taper_texte", "raccourci_clavier") else 1.0
            try:
                answer = direct.run(order, tools.execute, wait=attente)
            except Exception as e:
                answer = None
                print(f"[direct] {type(e).__name__}: {e}")
            if answer is None:
                journal("direct", f"échec, le cerveau prend la suite : {suite.textes[i]}")
                if not dits:
                    return None                     # rien n'est fait : toute la phrase au cerveau
                reste = ", puis ".join(suite.textes[i:] + ([suite.reste] if suite.reste else []))
                break
            seul = len(suite.ordres) == 1 and not reste
            self.aside = (self.aside + [f"« {text if seul else suite.textes[i]} » → {answer[:300]}"
                                        + (f" (dit aussi, non traité : « {suite.ignore[:120]} »)" if suite.ignore else "")])[-8:]
            dits.append(answer)
            if self.interrupted:                    # « stop » pendant une série : la suite est abandonnée
                reste = ""
                break
        answer = direct.ensemble(dits)
        try:
            habitudes.fait(suite, dits)             # 0.45 : ce qu'il fait souvent, et quand
        except Exception as e:
            print(f"[habitudes] {type(e).__name__}: {e}")
        journal("direct", f"{'+'.join(o.kind for o in suite.ordres)} en {(time.monotonic() - t0) * 1000:.0f} ms"
                + (f" ; suite au cerveau : {reste}" if reste else "") + (f" ; laissé de côté : {suite.ignore}" if suite.ignore else ""))
        if chrono.current is not None:
            chrono.current.mesure("direct", time.monotonic() - t0)
        if reste:
            self.reste = (answer, reste)
            return None
        if any(o.kind == "continue" for o in suite.ordres):
            self.coupee = False                     # il voulait la suite de la réponse coupée : il l'a
        if chrono.current is not None:
            chrono.current.voie = "direct"
        self.voie = "direct"
        if [o.kind for o in suite.ordres] == ["calcul"]:    # 0.45 : un résultat se lit aussi, dans une petite carte
            try:
                from . import rendu
                rendu.auto(text, answer, time.time(), [], self.config,
                           ecran=not (self.muted() or getattr(self.channel, "sans_ecran", False)))
            except Exception as e:
                print(f"[rendu] {type(e).__name__}: {e}")
        return answer

    def _suite_au_cerveau(self, channel, stream) -> str:
        """« Ouvre Word et écris une lettre » : « J'ouvre Word. » est dit tout de suite, puis le cerveau reçoit
        seulement la suite ; ce qui est déjà fait lui est raconté (self.aside), il ne le refait pas."""
        (fait, reste), self.reste = self.reste, None
        self.emit("jarvis", fait)
        if stream is not None:
            stream(fait + " ")
        self._en_suite = True
        try:
            suite = self._ask(reste, channel, True, stream)
        finally:
            self._en_suite = False
        return suite if suite == INTERROMPU else f"{fait} {suite}"

    # --- projets (vibe coding) -----------------------------------------------
    def _route_projet(self, text: str, attached: str = "") -> str | None:
        """Phrase qui crée un projet ou continue le projet ouvert : confiée à Hermes dans l'espace du projet.
        None = pas une affaire de projet (ou Hermes pas en état pour une création : le cerveau prend la demande)."""
        from . import hermes, projets
        try:
            if hermes.EXPLICITE.match(direct.fold(" ".join(text.split()))):
                return None                         # « demande à Hermes de… » : travail libre, sans projet
            found = projets.route(text, self.config)
        except Exception as e:
            print(f"[projets] {type(e).__name__}: {e}")
            return None
        if found is None:
            return None
        if not hermes.settings(self.config).get("actif", True):
            return None
        state = hermes.check(self.config)
        if not state["ok"]:
            journal("projets", f"Hermes indisponible ({state['etat']}) : {text}")
            self._hermes_ko = time.monotonic()
            if found[0] == "creer":
                return None
            return f"Je ne peux pas travailler sur le projet {found[1]['nom']} : {state['message']}"
        previous = None
        if found[0] == "creer":
            previous = projets.current(self.config)
            project = projets.create(self.config, found[1], description=text)
            journal("projets", f"projet créé : {project['nom']} ({project['dossier']})")
            self.emit("action", f"Nouveau projet : {project['nom']}")
            prefix = f"Nouveau projet « {project['nom']} »" + (
                f" (je ferme {previous['nom']})" if previous and previous["id"] != project["id"] else "") + (
                "" if project.get("git") else ", sans versions car Git n'est pas installé") + ". "
        else:
            project, prefix = found[1], ""
            projets.open_project(project)
        self.emit("projet", project["nom"])
        answer = projets.work(self, project, attached + found[2])
        if project.get("_parti") is False:          # rien n'est parti chez Hermes (modèle en ligne refusé…)
            if found[0] == "creer":
                projets.discard(project)
                if previous:
                    projets.open_project(previous)
                self.emit("projet", previous["nom"] if previous else "")
                return None                         # le cerveau prend la demande, comme avant
            return answer
        if chrono.current is not None:
            chrono.current.voie = "projet"
        if answer == INTERROMPU:
            return answer
        answer = prefix + answer
        self.aside = (self.aside + [f"« {text} » fait dans le projet {project['nom']} ({project['dossier']}) → "
                                    f"{answer[:300]}"])[-8:]
        return answer

    # --- Hermes, moteur des tâches complexes ---------------------------------
    def _route_hermes(self, text: str, attached: str = "") -> str | None:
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
        if not explicit and time.monotonic() - self._hermes_ko < 10:
            return None                             # vu absent à l'instant pour un projet : pas deux attentes de suite
        answer = self.hermes_task(attached + task, fallback=not explicit)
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
        res, message = self.hermes_run(task)
        if res is None:
            return None if fallback else message
        if res["etat"] == "refuse" and fallback:
            return None
        return message

    def hermes_run(self, task: str, session: str = "", instructions: str = "", cle: str = "") -> tuple[dict | None, str]:
        """Confie un travail à Hermes. Renvoie (résultat complet, phrase à dire) ; résultat None = rien n'est parti
        (Hermes pas en état, ou modèle en ligne refusé). session / instructions / cle : ceux d'un projet."""
        from . import hermes, local
        state = hermes.check(self.config)
        if not state["ok"]:
            journal("hermes", f"indisponible ({state['etat']}) : {task[:300]}")
            return None, state["message"]
        if not state["local"]:                  # rien ne part vers un modèle en ligne sans un oui
            route = hermes.model_route()
            if not self.confirm("Hermes est réglé sur un modèle en ligne : " + ", ".join(route["en_ligne"])
                                + ". J'envoie quand même cette demande hors du PC ?"):
                journal("hermes", "modèle en ligne refusé : rien n'est parti")
                return None, "Je n'ai rien envoyé : Hermes est réglé sur un modèle en ligne."
        elif self.config["cerveau"].get("fournisseur") in ("ollama", "mixte") and state["modele"]:
            try:                                # un seul gros modèle sur la carte : celui de Hermes pendant son travail
                local.unload_others(self.config, keep=state["modele"])
            except Exception:
                pass
        self.emit("action", "Je confie le travail à Hermes")
        self.emit("etat", "agit")
        journal("hermes", f"travail lancé : {task[:500]}")
        stop = self.hermes_stop = threading.Event()
        self.hermes_actif = True
        t0 = time.monotonic()
        from . import services
        if not cle:                             # travail libre : noté pour être repris après une coupure du PC
            services.travail_debut("hermes", task)
        try:
            res = hermes.run(self.config, task, confirm=self.confirm, on_event=self._hermes_event, cancel=stop,
                             ask=lambda q, choices=None: self.question(q, choices, default=SANS_REPONSE),
                             session=session or hermes.session_id(self.config),
                             instructions=instructions or hermes.instructions(self.config), cle=cle)
        finally:
            self.hermes_actif = False
            self.hermes_stop = None
            if not cle:
                services.travail_fin()
        if chrono.current is not None:
            chrono.current.mesure("hermes", time.monotonic() - t0)
        journal("hermes", f"{res['etat']} en {res['duree']:.0f} s, {len(res['outils'])} outil(s), "
                          f"{res['accords']} accord(s), modèle {res['modele'] or '?'}"
                          + (f" : {res['erreur'][:200]}" if res["erreur"] else ""))
        if res["ok"]:
            return res, res["texte"]
        if res["etat"] == "arrete":
            return res, INTERROMPU
        if res["etat"] == "delai":
            return res, "Hermes n'a pas fini dans le temps prévu, je l'ai arrêté. Dis-moi si je relance."
        return res, "Hermes n'a pas abouti" + (f" : {res['erreur'][:200]}" if res["erreur"] else ".")

    def _hermes_event(self, event: dict) -> None:
        name = event.get("event")
        if name == "tool.started":
            tool = str(event.get("tool") or "")
            print(f"   ⚙ hermes:{tool}({str(event.get('preview') or '')[:80]})")
            self.emit("outil", f"hermes:{tool}({str(event.get('preview') or '')[:120]})")
            if "jarvis" not in tool:      # les outils de Jarvis s'annoncent eux-mêmes
                self.emit("action", f"Hermes travaille ({tool})")
                self.emit("etat", "agit")
                preview = str(event.get("preview") or "")
                self.work("debut", outil=tool, source="hermes", libelle=f"Hermes : {tool}", detail=preview[:300],
                          fichiers=paths({"chemin": preview}) if looks_like_path(preview) else [],
                          code=preview if any(k in tool for k in ("terminal", "shell", "code", "exec")) else "")
        elif name == "tool.completed":
            tool = str(event.get("tool") or "")
            failed = bool(event.get("error"))
            if failed:
                self.emit("outil", f"hermes:{tool} a échoué : {str(event.get('preview') or '')[:120]}")
            if "jarvis" not in tool:
                try:
                    seconds = round(float(event.get("duration") or 0), 2)
                except (TypeError, ValueError):
                    seconds = 0
                err = event.get("error")
                self.work("fin", outil=tool, source="hermes", ok=not failed, duree=seconds,
                          resultat=str(event.get("preview") or "")[:500],
                          erreur=(str(err if isinstance(err, str) else event.get("preview") or "échec")[:400]
                                  if failed else ""))
        elif name == "message.interim" and event.get("text"):
            self.work("note", texte=str(event["text"])[:400])

    def cancel(self) -> bool:
        """Interrompt la demande en cours (menu « Annuler »)."""
        if self.hermes_actif and self.hermes_stop is not None:
            self.interrupted = True
            self.hermes_stop.set()              # le travail est arrêté chez Hermes ; le cerveau aussi, plus bas
        couper = getattr(self, "couper_voix", None)
        if couper is not None:                  # 0.44 : la voix se tait tout de suite (avant : phrases prêtes dites)
            try:
                couper()
            except Exception:
                pass
        stop = getattr(self.brain, "cancel", None)
        if stop is None:
            return False
        self.interrupted = True
        self.emit("etat", "repos")
        try:
            stop()
            return True
        except Exception:
            return False

    def reset(self) -> None:
        with self.lock:
            self.brain.reset()
            from . import fil                       # « nouvelle conversation » : son fil est effacé aussi sur le disque
            fil.oublier(getattr(self.brain, "local", None) or self.brain)

    # --- mode et modèle, changés à chaud (menu du clic droit, zone de notification) ---
    MODES = {"ollama": "Tout local", "mixte": "Mixte (local, Claude au besoin)", "forfait": "Claude (forfait)"}

    def mode(self) -> str:
        return str(self.config["cerveau"].get("fournisseur") or "")

    def demander_mode(self, kind: str) -> str:
        """Changement de mode venu d'une phrase ou d'un outil (les menus appellent set_mode) : 0.45, rien ne passe
        en ligne sans un oui de JB, même si le modèle croit l'avoir compris (« mets du Claude François »)."""
        if kind in CLAUDE_OK and self.mode() not in (kind, "forfait") and not self.confirm(CLAUDE_OK[kind]):
            journal("direct", f"mode {kind} refusé")
            return "D'accord, je reste " + ("en local." if self.mode() == "ollama" else "comme je suis.")
        return self.set_mode(kind)

    def set_mode(self, kind: str) -> str:
        """Change qui réfléchit, tout de suite et sans relancer. Refusé sans rien changer si le local n'est pas prêt."""
        from . import config as _config
        from . import local
        if kind not in self.MODES:
            return f"ERREUR : mode inconnu ({kind})."
        if kind == self.mode():
            where = "par Claude, le forfait" if kind == "forfait" else (
                ("en local" if kind == "ollama" else "en mixte") + f", sur {_config.profile(self.config)['modele']}")
            return f"C'est déjà le cas : je tourne {where}."
        if kind in ("ollama", "mixte"):
            local.adopt(self.config)
            state = local.check(self.config)
            if not state["ok"]:
                return f"ERREUR : le mode local n'est pas prêt, je ne change rien. {state['message']}"
        with self.lock:
            before = self.config["cerveau"]["fournisseur"]
            self.config["cerveau"]["fournisseur"] = kind
            if self.config["cerveau"].get("renfort_auto"):          # le mixte vient d'être choisi par lui : Claude au besoin
                self.config["cerveau"]["renfort_claude"] = kind == "mixte" and _config.claude_connecte()
            try:
                brain = make_brain(self.config, on_tool=self._on_tool)
            except Exception as e:
                self.config["cerveau"]["fournisseur"] = before
                return f"ERREUR : impossible de passer en mode {self.MODES[kind].lower()} ({e})."
            old, self.brain = self.brain, brain
            if kind == "forfait" and hasattr(old, "release"):
                try:
                    old.release()                       # le modèle local quitte la carte
                except Exception:
                    pass
        _config.save_setting("cerveau", "fournisseur", kind)
        self.warm()
        if kind == "forfait":
            return "C'est fait : je passe par Claude, le forfait."
        return f"C'est fait : je tourne {'en local' if kind == 'ollama' else 'en mixte'}, sur {_config.profile(self.config)['modele']}."

    def muted(self) -> bool:
        return bool((self.config.get("voix") or {}).get("muet"))

    def set_mute(self, on: bool | None = None, announce: bool = False) -> str:
        """Voix coupée (réponses seulement écrites, en grand à l'écran) ou remise. on=None : bascule.
        announce : le changement vient d'un raccourci ou d'un menu, il faut le signaler soi-même."""
        from . import config as _config
        on = (not self.muted()) if on is None else bool(on)
        self.config.setdefault("voix", {})["muet"] = on
        try:
            _config.save_setting("voix", "muet", on)
        except Exception as e:
            print(f"[muet] {type(e).__name__}: {e}")
        for fn in list(getattr(self, "on_mute", [])):       # la voix en cours se tait tout de suite
            try:
                fn(on)
            except Exception:
                pass
        self.emit("muet", "1" if on else "")
        out = ("Voix coupée : je réponds par écrit, en grand. Dis « reparle » pour me rendre la voix." if on
               else "Je te reparle.")
        if announce:
            self.notify(out)
        return out

    def set_style(self, style: str) -> str:
        """Réponses développées (conversation) ou brèves (bref) : tout de suite, gardé pour les prochains lancements."""
        from . import config as _config
        from .brain import style_of
        style = style_of({"assistant": {"reponses": style}})
        self.config["assistant"]["reponses"] = style
        _config.save_setting("assistant", "reponses", style)
        refresh = getattr(self.brain, "refresh_system", None)
        if refresh is not None:
            try:
                with self.lock:
                    refresh()
            except Exception as e:
                print(f"[style] {type(e).__name__}: {e}")
        return ("D'accord, je réponds plus longuement, comme dans une conversation." if style == "conversation"
                else "D'accord, je fais court.")

    def local_models(self) -> list[str]:
        """Modèles installés dans Ollama qu'on peut choisir (sans les modèles d'index ni les variantes -64k)."""
        from . import local
        return [n for n in local.models(self.config) if n and "embed" not in n.lower()
                and not n.rsplit("-", 1)[-1].lower().rstrip("k").isdigit()]

    def set_model(self, name: str) -> str:
        """Donne ce modèle (déjà dans Ollama) au profil actif, tout de suite."""
        from . import config as _config
        from . import local
        if not local.present(name, local.models(self.config)):
            return f"ERREUR : le modèle {name} n'est pas dans Ollama."
        c = self.config["cerveau"]
        profil = c.get("profil") or "generaliste"
        c["profils"].setdefault(profil, {})["modele"] = name
        _config.save_model(profil, name)
        if hasattr(self.brain, "set_profile"):
            with self.lock:
                out = self.brain.set_profile(profil)
            if out.startswith("ERREUR"):
                return out
        return f"Modèle {name} (profil {profil})."

    def confirm(self, question: str, detail: str = "") -> bool:
        """La question courte est dite ou affichée par le canal ; le détail n'est qu'affiché."""
        self.emit("question", question + ("\n" + detail if detail else ""))
        self.outil_long += 1                        # le délai de la demande ne court pas pendant qu'il réfléchit
        try:
            oui = bool((self.channel or self.default).confirm(question))
        finally:
            self.outil_long = max(0, self.outil_long - 1)
        # « stop » dit entre-temps : un oui tardif ne compte plus (hors d'une demande, ces drapeaux sont ceux d'avant)
        return oui and (self.channel is None or not (self.interrupted or self.late))

    def question(self, text: str, choices: list | None = None, default: str = "", wait: float = 180.0) -> str:
        """Question ouverte (posée par Hermes en cours de travail) : dite par le canal de la demande et affichée
        dans la fenêtre si elle est ouverte ; la première réponse l'emporte. Sans réponse : default."""
        text = " ".join(str(text).split()) or "Hermes a besoin d'une précision."
        options = [str(c) for c in (choices or []) if str(c).strip()][:6]
        self.emit("question", text + ("\n" + " / ".join(options) if options else ""))
        chan = self.channel or self.default
        askers = [a for a in (getattr(chan, "question", None),) if a is not None]
        panel = self.panel
        if panel is not None and panel is not chan and panel.opened():
            askers.append(panel.question)
        if not askers:
            return default
        answers: queue.Queue = queue.Queue()

        def run(asker) -> None:
            try:
                answers.put(str(asker(text, options) or "").strip())
            except Exception as e:
                print(f"[question] {type(e).__name__}: {e}")
                answers.put("")
        for asker in askers:
            threading.Thread(target=run, args=(asker,), daemon=True).start()
        end, got = time.monotonic() + wait, ""
        for _ in askers:
            try:
                got = answers.get(timeout=max(0.1, end - time.monotonic()))
            except queue.Empty:
                break
            if got:
                break
        if panel is not None:
            panel.question_done()
        journal("question", f"{text} → {got or '(sans réponse)'}")
        return got or default

    def notify(self, message: str) -> None:
        self.emit("notification", message)
        for target in [self.default] + self.extra_notifiers:
            try:
                target.notify(message)
            except Exception as e:
                print(f"[notification] {type(e).__name__}: {e}")
