"""Outil « le meilleur modèle » (0.45) : installer le modèle local le plus intelligent pour ce PC, intelligence max ou équilibrée."""
from __future__ import annotations

from .registry import runtime, tool


def _accord(args: dict) -> str:
    """Supprimer demande toujours un oui, avec les noms et la taille ; télécharger, seulement si c'est le cerveau qui y pense seul."""
    from .. import grand_voix
    if args.get("action") == "supprimer_perdants":
        return grand_voix.question_perdants(runtime.config)
    if args.get("action") == "installer" and not grand_voix.demande(runtime.phrase):
        return "J'installe les meilleurs modèles pour ton PC ? Il peut y avoir une trentaine de gigas à télécharger."
    return ""


@tool("meilleur_modele",
      "Le modèle d'IA local le plus intelligent pour ce PC. Action 'installer' : choisit la version qui tient sur la carte graphique, la "
      "télécharge, la règle, la compare au modèle actuel et garde la meilleure, en fond (« installe le meilleur modèle ») ; sans_filtre : "
      "les versions sans censure. 'etat' : où en est l'installation, ou son résultat. 'arreter' : l'interrompt. 'max' : quand ComfyUI est "
      "fermé, le plus gros modèle installé répond (« intelligence max »). 'equilibre' : revient au modèle habituel. "
      "'supprimer_perdants' : rend la place des modèles téléchargés pour rien, après accord.",
      {"action": {"type": "string", "enum": ["installer", "etat", "arreter", "max", "equilibre", "supprimer_perdants"]},
       "sans_filtre": {"type": "boolean"}}, ["action"], confirm=_accord, always=True,
      court="Installe le modèle d'IA le plus intelligent pour ce PC et dit où ça en est ; intelligence max ou équilibrée.")
def meilleur_modele(action: str, sans_filtre: bool = False) -> str:
    from .. import grand_voix
    if action == "installer":
        return grand_voix.lancer(runtime.config, runtime.core, sans_filtre)
    if action == "arreter":
        return grand_voix.arreter()
    if action in ("max", "equilibre"):
        return grand_voix.regler(runtime.config, action, runtime.core)
    if action == "supprimer_perdants":
        return grand_voix.supprimer_perdants(runtime.config, runtime.core)
    return grand_voix.etat()
