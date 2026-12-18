"""Hermes Agent, le moteur des tâches complexes : l'outil qui lui confie un travail, et son état."""
from __future__ import annotations

from .registry import runtime, tool


@tool("confier_a_hermes",
      "Confie un travail complexe à Hermes, l'agent autonome installé sur ce PC : créer une application, un site, "
      "un script ou un modèle 3D, programmer et tester, mener une recherche approfondie sur Internet, enchaîner "
      "de nombreuses actions. Il travaille seul (plusieurs minutes parfois), contrôle ses résultats et renvoie "
      "un compte rendu. Donne-lui la demande complète, avec tout le contexte utile (dossier, fichiers, but). "
      "À ne pas utiliser pour une question simple ou une action que tes outils font en un appel. Pour créer ou "
      "modifier un logiciel, un script ou un site que l'utilisateur voudra reprendre, préfère l'outil projet "
      "(dossier, versions, tests contrôlés).",
      {"tache": {"type": "string", "description": "le travail à faire, complet et autonome"}}, ["tache"])
def confier_a_hermes(tache: str) -> str:
    core = runtime.core
    if core is None:
        return "ERREUR : Jarvis n'est pas lancé."
    answer = core.hermes_task(tache.strip())
    return answer or "ERREUR : Hermes n'a rien renvoyé."


@tool("hermes",
      "État de Hermes, l'agent des tâches complexes : installé ou non, passerelle en marche, modèle utilisé, "
      "local ou en ligne, outils de Jarvis qui lui sont offerts. Pour « Hermes est-il prêt », « quel modèle "
      "utilise Hermes ».", {})
def hermes_etat() -> str:
    from .. import hermes, mcp_serveur
    state = hermes.check(runtime.config, launch=False)
    names = [t.name for t in mcp_serveur.offered(runtime.config)]
    return (state["message"] + f"\nOutils de Jarvis offerts à Hermes ({len(names)}) : " + ", ".join(names)
            + ("" if mcp_serveur._server is not None else "\nLe serveur d'outils de Jarvis n'est pas démarré."))
