"""Projets (0.36, « vibe coding ») : l'outil qui crée, ouvre, lance, teste, corrige et remet en arrière un projet."""
from __future__ import annotations

import os
import subprocess
import sys

from .. import projets as P
from .registry import runtime, tool


def _current(nom: str = ""):
    project = P.find(nom) if nom else P.current(runtime.config)
    if project is None:
        return None, ("ERREUR : je ne connais pas de projet « " + nom + " »." if nom else
                      "ERREUR : aucun projet n'est ouvert. Dis « ouvre le projet … » ou « crée-moi un logiciel … ».")
    return project, ""


def _say_check(chk: dict) -> str:
    text = P.verdict(chk)
    if chk["ok"] is False:
        text += "\nCommande : " + chk["commande"] + "\nSortie :\n" + chk["sortie"][-1200:]
    return text


@tool("projet",
      "Les projets de développement de l'utilisateur (logiciels, scripts, sites, 3D) : chacun a son dossier, ses "
      "versions Git, son historique et sa mémoire ; Hermes y écrit le code et Jarvis contrôle le résultat. Actions : "
      "liste ; creer (nom, texte = ce qu'il faut construire : crée le projet et lance le travail) ; "
      "adopter (dossier = un dossier existant, nom facultatif) ; ouvrir (nom) ; fermer ; etat ; "
      "travailler (texte = la modification demandée, dans le projet ouvert ou `nom`) ; lancer ; arreter ; tester ; "
      "annuler (revient à l'état d'avant le dernier travail, sans rien perdre) ; versions ; noter (texte à garder "
      "dans la mémoire du projet) ; dossier (l'ouvre dans l'explorateur) ; editeur (texte = vs code, android studio) ; "
      "oublier (retire le projet de la liste, le dossier reste).",
      {"action": {"type": "string", "enum": ["liste", "creer", "adopter", "ouvrir", "fermer", "etat", "travailler",
                                              "lancer", "arreter", "tester", "annuler", "versions", "noter", "dossier",
                                              "editeur", "oublier"]},
       "nom": {"type": "string", "description": "nom du projet (facultatif si un projet est ouvert)"},
       "texte": {"type": "string", "description": "demande, note, ou nom de l'éditeur selon l'action"},
       "dossier": {"type": "string", "description": "dossier existant à adopter comme projet"}},
      ["action"])
def projet(action: str, nom: str = "", texte: str = "", dossier: str = "") -> str:
    config = runtime.config
    core = runtime.core
    if action == "liste":
        items = P.listing()
        if not items:
            return "Aucun projet pour l'instant. Dossier des projets : " + str(P.root(config))
        return "Projets :\n" + "\n".join(
            f"- {e['nom']}{' (ouvert)' if e['courant'] else ''}{'' if e['present'] else ' (dossier introuvable)'} : "
            f"{e['dossier']}" for e in items)
    if action in ("creer", "adopter"):
        if action == "adopter":
            if not dossier:
                return "ERREUR : il faut le dossier à adopter."
            from .files import resolve
            try:
                project = P.create(config, nom, description=texte, dossier=resolve(dossier))
            except FileNotFoundError as e:
                return f"ERREUR : {e}"
            git = "versions Git prêtes" if project.get("git") else "sans versions Git (Git absent ou dossier trop gros)"
            if core is not None:
                core.emit("projet", project["nom"])
            return f"Projet {project['nom']} ouvert sur {project['dossier']} ({git})."
        if not (nom or texte):
            return "ERREUR : il faut un nom ou une description."
        project = P.create(config, nom or P.name_from(texte), description=texte)
        if core is not None:
            core.emit("projet", project["nom"])
        if not texte.strip() or core is None:
            return f"Projet {project['nom']} créé : {project['dossier']}."
        return f"Projet {project['nom']} créé ({project['dossier']}). " + P.work(core, project, texte)
    if action == "fermer":
        name = P.close()
        if core is not None:
            core.emit("projet", "")
        return f"Projet {name} fermé." if name else "Aucun projet n'était ouvert."
    project, error = _current(nom)
    if project is None:
        return error
    if action == "ouvrir":
        P.open_project(project)
        if core is not None:
            core.emit("projet", project["nom"])
        last = P.history_tail(project, 1, ("travail",))
        return (f"Projet {project['nom']} ouvert." + (f" Dernier travail : {last[-1]['texte'][:120]}"
                                                       f" → {last[-1].get('verdict', '')}" if last else ""))
    P.touch()
    if action == "etat":
        return P.summary(project)
    if action == "travailler":
        if not texte.strip():
            return "ERREUR : il faut dire quoi faire dans le projet."
        if core is None:
            return "ERREUR : Jarvis n'est pas lancé."
        P.open_project(project)
        return P.work(core, project, texte.strip())
    if action == "lancer":
        res = P.launch(project, config)
        if res["ok"] is None:
            return ("ERREUR : je ne sais pas encore comment lancer ce projet (pas de commande connue). "
                    "Demande une modification, ou dis-moi la commande.")
        P.history(project, "essai", "lancement", commande=res["commande"],
                  **({"sortie": res["sortie"][-2500:]} if not res["ok"] else {}))
        if res["etat"] == "en_marche":
            return f"Le projet {project['nom']} est lancé."
        if res["etat"] == "termine":
            return f"Le programme s'est exécuté sans erreur.\n{res['sortie'][-800:]}".strip()
        return (f"Le programme plante au lancement : {P._last_line(res['sortie']) or 'code ' + str(res['code'])}. "
                f"Dis « corrige » pour que je m'en occupe.\nSortie :\n{res['sortie'][-1200:]}")
    if action == "arreter":
        return "Programme arrêté." if P.stop_launched(project) else "Aucun programme lancé par moi ne tourne pour ce projet."
    if action == "tester":
        res = P.test(project, config)
        if res["ok"] is None:
            return "Ce projet n'a pas encore de test automatique : rien n'est vérifié."
        P.history(project, "essai", "tests", commande=res["commande"],
                  **({"sortie": res["sortie"][-2500:]} if not res["ok"] else {}))
        if res["ok"]:
            return f"Tests réussis en {res['duree']:.0f} s."
        return (f"Les tests échouent : {P._last_line(res['sortie']) or 'voir la sortie'}. Dis « corrige » pour que je "
                f"m'en occupe.\nSortie :\n{res['sortie'][-1200:]}")
    if action == "annuler":
        ok, what = P.revert(project)
        if not ok:
            return f"ERREUR : {what}."
        return f"Je suis revenu à l'état d'avant « {what[:120]} ». Rien n'est perdu : la version annulée reste dans l'historique Git."
    if action == "versions":
        v = P.versions(project, 10)
        return "Versions :\n" + "\n".join(v) if v else "Ce projet n'a pas de versions (Git absent)."
    if action == "noter":
        if not texte.strip():
            return "ERREUR : il faut le texte à retenir."
        P.remember(project, texte)
        P.history(project, "note", texte)
        return f"C'est noté dans la mémoire du projet {project['nom']}."
    if action == "dossier":
        return P.open_in(project, "explorateur", config)
    if action == "editeur":
        return P.open_in(project, texte or "vs code", config)
    if action == "oublier":
        P.forget(project["id"])
        if core is not None:
            core.emit("projet", (P.current(config) or {}).get("nom", ""))
        return f"Projet {project['nom']} retiré de ma liste. Son dossier est toujours là : {project['dossier']}"
    return "ERREUR : action inconnue."
