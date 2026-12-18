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


@tool("services",
      "Les services dont Jarvis dépend (Ollama, Hermes, serveur d'outils, ComfyUI) et son démarrage avec Windows. "
      "Action 'etat' : ce qui tourne. 'relancer' : relance un service arrêté (nom : ollama, hermes, outils, "
      "comfyui ; vide = tous ceux qui sont utiles). 'demarrage_windows' : avec actif oui/non, Jarvis se lance "
      "ou non à l'ouverture de session ; sans 'actif', dit l'état. 'reprendre' : relance le travail interrompu "
      "par un arrêt du PC. 'version' : dit si une version plus récente est prête. 'mettre_a_jour' : "
      "installe la version validée et relance Jarvis (réglages et mémoire gardés).",
      {"action": {"type": "string", "enum": ["etat", "relancer", "demarrage_windows", "reprendre", "version", "mettre_a_jour"]},
       "nom": {"type": "string", "description": "Service à relancer."},
       "actif": {"type": "boolean", "description": "Pour demarrage_windows."}}, ["action"])
def services(action: str, nom: str = "", actif: bool | None = None) -> str:
    config = runtime.config
    if action in ("version", "mettre_a_jour"):
        from .. import maj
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
