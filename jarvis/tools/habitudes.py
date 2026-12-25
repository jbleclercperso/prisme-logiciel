"""L'outil de l'apprentissage automatique (0.45, jarvis/habitudes.py) : dire, oublier, enseigner, et rejouer d'affilée les
étapes d'un raccourci."""
from __future__ import annotations

from .. import habitudes as H
from .registry import tool


@tool("habitudes",
      "Ce que Jarvis a appris toute seule de lui : raccourcis (une phrase → ce qu'elle fait) et mots à lui (« la compta » = un "
      "dossier). lister ; profil = ses habitudes (ce qu'il ouvre, quand) ; enseigner = quand il dit `nom`, il veut dire `vers` ; "
      "oublier `nom` (vide = le dernier) ; remettre = le dernier oublié revient.",
      {"action": {"type": "string", "enum": ["lister", "profil", "enseigner", "oublier", "remettre", "rejouer", "routine"]},
       "nom": {"type": "string", "description": "La phrase ou le mot qu'il dit."},
       "vers": {"type": "string", "description": "Pour enseigner : ce que ça veut dire (un ordre, ou le nom de la chose)."}},
      ["action"], court="Raccourcis et mots appris de lui : lister, profil, enseigner (nom = ce qu'il dit, vers = ce que ça veut dire), oublier, remettre.")
def habitudes(action: str, nom: str = "", vers: str = "") -> str:
    if action == "lister":
        return H.lister()
    if action == "profil":
        return H.profil()
    if action == "enseigner":
        return H.enseigner(nom, vers)
    if action == "oublier":
        return H.oublier(nom)
    if action == "remettre":
        return H.remettre()
    if action == "routine":
        return H.repondre_routine(vers == "oui", nom)
    if action == "rejouer":
        return H.executer(nom, vers)
    return f"ERREUR : action inconnue « {action} »."
