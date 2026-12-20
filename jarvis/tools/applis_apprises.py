"""Outil « piloter_appli » : les logiciels que Jarvis a appris en regardant JB s'en servir (jarvis/cartes_applis.py).
Un ordre en plusieurs étapes, à la voix, exécuté par les noms des éléments, avec un compte rendu court."""
from __future__ import annotations

import time

from .. import cartes_applis as ca
from . import registry
from .registry import runtime, tool

_noms = {"t": 0.0, "noms": []}


def _evoque(texte_replie: str) -> list:
    """Le nom d'un logiciel appris dans la demande (« dans le bloc-notes… ») appelle piloter_appli."""
    if time.time() - _noms["t"] > 60:
        noms = set()
        for c in ca.toutes():
            for n in [c.get("nom", ""), c["appli"]] + list(c.get("alias", [])):
                n = ca.fold(n)
                if len(n) >= 4:
                    noms.add(n)
        _noms.update(t=time.time(), noms=sorted(noms))
    return ["piloter_appli", "interface"] if any(n in texte_replie for n in _noms["noms"]) else []


registry.DYNAMIQUES.append(_evoque)


@tool("piloter_appli",
      "Logiciels appris en regardant JB s'en servir (carte de leurs fenêtres, menus, boutons, champs, et du chemin "
      "pour y arriver). Actions : faire (un ordre en plusieurs étapes dans un logiciel OUVERT, ex. « crée un nouveau "
      "projet avec telle option » : planifie, exécute par les noms des éléments, renvoie un compte rendu court), "
      "carte (ce qui est connu d'un logiciel), apprendre (relève tout de suite la fenêtre et ses menus), lister "
      "(logiciels appris), etat (apprentissage en fond). Si le logiciel est fermé, l'ouvrir d'abord avec "
      "ouvrir_application. Préférer à « interface » pour tout ordre de plus d'une étape.",
      {"action": {"type": "string", "enum": ["faire", "carte", "apprendre", "lister", "etat"]},
       "appli": {"type": "string", "description": "Nom du logiciel (approximatif accepté), ex. Bloc-notes, NapBuild."},
       "ordre": {"type": "string", "description": "Pour faire : l'ordre complet de JB, avec ses mots."}},
      ["action"])
def piloter_appli(action: str, appli: str = "", ordre: str = "") -> str:
    if action == "lister":
        cs = sorted(ca.toutes(), key=lambda c: -c.get("usage", 0))
        if not cs:
            return "Je n'ai encore appris aucun logiciel : sers-t'en normalement, j'apprends en fond."
        return f"Je connais {len(cs)} logiciels : " + ", ".join(
            f"{c.get('nom')} ({len(c['elements'])} éléments)" for c in cs[:20]) + "."
    if action == "etat":
        e = ca.etat()
        return (f"Apprentissage en fond : {'actif' if e['actif'] else 'arrêté'} ; {e['clics']} clics notés, "
                f"{e['releves']} fenêtres relevées, {e['sautes_ram']} relevés remis (mémoire pleine), "
                f"{e['attente']} en attente ; mémoire libre {e['ram_libre_mo']} Mo."
                + (f" Dernier : {e['dernier_releve']}." if e["dernier_releve"] else "")
                + (f" Erreur : {e['derniere_erreur']}" if e["derniere_erreur"] else ""))
    if not appli:
        return "ERREUR : il faut le nom du logiciel."
    if action == "apprendre":
        return ca.explorer(appli)
    if action == "carte":
        c = ca.trouver(appli)
        return ca.resume(c) if c else f"Je ne connais pas encore « {appli} » : ouvre-le et sers-t'en, ou dis « apprends {appli} »."
    if action == "faire":
        if not ordre:
            return "ERREUR : il faut l'ordre."
        core = runtime.core
        brain = getattr(core, "brain", None) if core is not None else None
        return ca.executer(appli, ordre, brain=brain, confirmer=runtime.confirm)
    return f"ERREUR : action inconnue : {action}"
