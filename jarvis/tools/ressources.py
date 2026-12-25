"""Outils : mémoire du PC et de la carte graphique, services de Jarvis, démarrage avec Windows, reprise."""
from __future__ import annotations

from .. import ressources as R
from .. import services as S
from .registry import runtime, tool


@tool("ressources",
      "Mémoire du PC et de la carte graphique. Action 'etat' : mémoire vive, occupation de la carte (VRAM), "
      "modèle local chargé, ComfyUI. Action 'liberer' : fait de la place sur la carte graphique en déchargeant "
      "le modèle local, ComfyUI, ou les deux (« libère la carte », « vide la mémoire de la carte »).",
      {"action": {"type": "string", "enum": ["etat", "liberer"]},
       "cible": {"type": "string", "enum": ["tout", "modele", "comfyui"],
                 "description": "Pour 'liberer' : quoi décharger (défaut tout)."}}, ["action"])
def ressources(action: str, cible: str = "tout") -> str:
    config = runtime.config
    if action == "liberer":
        return R.liberer(config, cible if cible in ("tout", "modele", "comfyui") else "tout",
                         getattr(runtime.core, "brain", None))
    out = R.text(R.snapshot(config))
    if R.pics["ram"]:
        out += f"\nPlus haut depuis le lancement : mémoire vive {R.pics['ram']:.0f} %" + (
            f", carte {R.pics['carte']:.0f} %." if R.pics["carte"] else ".")
    return out


def _question_retour(a: dict) -> str:
    """Remettre l'ancienne version se confirme ; tout le reste de l'outil se fait sans question."""
    if a.get("action") != "version_precedente":
        return ""
    from .. import maj
    version = maj.precedente()
    return f"Je remets la version {version}, celle d'avant la mise à jour ?" if version else ""


@tool("services",
      "Les services dont Jarvis dépend (Ollama, Hermes, serveur d'outils, ComfyUI) et son démarrage avec Windows. "
      "Action 'etat' : ce qui tourne. 'relancer' : relance un service arrêté (nom : ollama, hermes, outils, "
      "comfyui ; vide = tous ceux qui sont utiles). 'demarrage_windows' : avec actif oui/non, Jarvis se lance "
      "ou non à l'ouverture de session ; sans 'actif', dit l'état. 'reprendre' : relance le travail interrompu "
      "par un arrêt du PC. 'version' : dit si une version plus récente est prête. 'mettre_a_jour' : "
      "installe la version validée et relance Jarvis (réglages et mémoire gardés). 'version_precedente' : remet la version "
      "d'avant la dernière mise à jour.",
      {"action": {"type": "string", "enum": ["etat", "relancer", "demarrage_windows", "reprendre", "version", "mettre_a_jour",
                                             "version_precedente"]},
       "nom": {"type": "string", "description": "Service à relancer."},
       "actif": {"type": "boolean", "description": "Pour demarrage_windows."}}, ["action"],
      confirm=lambda a: _question_retour(a), always=True)
def services(action: str, nom: str = "", actif: bool | None = None) -> str:
    config = runtime.config
    if action in ("version", "mettre_a_jour", "version_precedente"):
        from .. import maj
        if action == "version_precedente":
            return maj.revenir()
        return maj.text() if action == "version" else maj.lancer()
    if action == "etat":
        auto = S.autostart()
        notes = S.local_only(config)
        return (S.text(S.etat(config))
                + ("" if auto is None else f"\n- Démarrage avec Windows : {'oui' if auto else 'non'}")
                + "".join(f"\n- Attention : {n}" for n in notes))
    if action == "relancer":
        names = [nom.strip().lower()] if nom.strip() else [s["nom"] for s in S.etat(config) if s["utile"] and not s["ok"]]
        if nom.strip() and names[0] not in S.LIBELLES:
            return "ERREUR : service inconnu. Services : " + ", ".join(S.LIBELLES) + "."
        if not names:
            return "Tous les services utiles tournent déjà."
        done = []
        for name in names:
            was = S.en_marche(config, name)
            ok = was or S.relancer(config, name)
            done.append(f"{S.LIBELLES[name]} : " + ("tournait déjà" if was else "relancé" if ok else "ne redémarre pas"))
        failed = any("ne redémarre pas" in d for d in done)
        return ("ERREUR : " if failed and len(done) == 1 else "") + " ; ".join(done) + "."
    if action == "demarrage_windows":
        if actif is None:
            state = S.autostart()
            return ("Le démarrage avec Windows n'existe que sous Windows." if state is None else
                    "Je me lance avec Windows." if state else "Je ne me lance pas avec Windows.")
        state = S.autostart(bool(actif))
        if state is None:
            return "ERREUR : le démarrage avec Windows n'existe que sous Windows."
        if state != bool(actif):
            return "ERREUR : Windows n'a pas gardé le réglage."
        return ("Je me lancerai à chaque ouverture de session Windows." if state else
                "Je ne me lancerai plus avec Windows.")
    if action == "reprendre":
        if runtime.core is None:
            return "ERREUR : Jarvis n'est pas lancé."
        return S.reprendre(runtime.core)
    return "ERREUR : action inconnue."


def _accord_modeles(args: dict) -> str:
    """« Oui » ou « applique les modèles » vaut accord ; si c'est le cerveau qui y pense seul, on demande."""
    from .. import modeles_voix
    if args.get("action") != "appliquer" or modeles_voix.accord(runtime.phrase):
        return ""
    return "Je remplace mes modèles par ceux que l'essai conseille ?"


@tool("essai_modeles",
      "Compare sur ce PC les modèles d'IA locaux déjà installés dans Ollama, sans rien télécharger (« teste mes modèles », "
      "« quel est mon meilleur modèle »). Action 'lancer' : l'essai, 25 minutes au plus, en fond ; 'arreter' ; "
      "'resultat' : où il en est ou ce qu'il a donné ; 'appliquer' : prend les modèles conseillés, seulement s'il le demande.",
      {"action": {"type": "string", "enum": ["lancer", "arreter", "resultat", "appliquer"]}}, ["action"],
      confirm=_accord_modeles, always=True, court="Teste et compare les modèles d'IA installés sur ce PC (« teste mes modèles »), donne le résultat.")
def essai_modeles(action: str) -> str:
    from .. import modeles_voix
    if action == "lancer":
        return modeles_voix.lancer(runtime.config, runtime.core)
    if action == "arreter":
        return modeles_voix.arreter()
    if action == "appliquer":
        return modeles_voix.appliquer(runtime.config, runtime.core)
    return modeles_voix.resultat()
