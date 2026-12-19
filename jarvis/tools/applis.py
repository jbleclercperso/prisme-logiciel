"""Outil « outil_perso » : les mini-applications sur mesure de JB (logique dans jarvis/applis.py)."""
from __future__ import annotations

from .. import applis
from .registry import tool


def _question(a: dict) -> str:
    if a.get("action") == "supprimer":
        nom = applis.trouver(a.get("nom", "")) or a.get("nom", "")
        return f"Je supprime l'outil « {nom} » (raccourcis retirés, dossier à la corbeille) ?"
    return ""


@tool("outil_perso",
      "Mini-applications sur mesure de JB (« crée-moi un outil pour… » : convertisseur, suivi de dépenses, minuteur "
      "Pomodoro, tableau de bord, liste, calculateur…). Jarvis écrit une petite appli autonome, la montre en aperçu "
      "(boutons Installer, Modifier, Jeter), puis l'installe avec une icône sur le Bureau qui l'ouvre dans sa propre "
      "fenêtre. Actions : creer (demande = la phrase de JB), modifier (demande = le changement, ex. « ajoute un bouton "
      "pour tout effacer » ; nom facultatif, sinon le dernier outil montré), installer (le brouillon montré, après "
      "accord de JB), jeter (le brouillon), ouvrir (nom), lister, supprimer (nom). Ne pas confondre avec "
      "creer_extension (nouvelle capacité de Jarvis lui-même, en Python) ni avec creer (images et vidéos).",
      {"action": {"type": "string", "enum": ["creer", "modifier", "installer", "jeter", "ouvrir", "lister", "supprimer"]},
       "demande": {"type": "string", "description": "Pour creer/modifier : ce que JB veut, avec ses mots."},
       "nom": {"type": "string", "description": "Nom de l'outil visé (approximatif accepté)."}},
      ["action"], confirm=_question, always=True)
def outil_perso(action: str, demande: str = "", nom: str = "") -> str:
    if action == "creer":
        return applis.creer(demande or nom, nom if demande else "")
    if action == "modifier":
        return applis.modifier(demande, nom)
    if action == "installer":
        return applis.installer(nom)
    if action == "jeter":
        return applis.jeter(nom)
    if action == "ouvrir":
        return applis.ouvrir(nom)
    if action == "supprimer":
        return applis.supprimer(nom)
    if action == "lister":
        tous = applis.lister()
        if not tous:
            return "Tu n'as pas encore d'outil à toi : dis « crée-moi un outil pour… »."
        noms = ", ".join(f"{m.get('emoji', '')} {m.get('titre', m['nom'])}".strip() for m in tous)
        return f"Tu as {len(tous)} outil{'s' if len(tous) > 1 else ''} : {noms}."
    return f"ERREUR : action inconnue : {action}"
