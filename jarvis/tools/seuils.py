"""Outil « alertes » : voir et régler les alertes à seuils (forfait Claude, disque, mails suivis, carte)."""
from __future__ import annotations

from .registry import runtime, tool


@tool("alertes",
      "Alertes à seuils de Jarvis : forfait Claude (limite de la semaine, des 5 heures), espace disque libre, "
      "mails suivis sans réponse, température de la carte graphique. 'etat' montre l'usage du forfait Claude, la "
      "place libre et les réglages dans un encadré modifiable ; 'regler' change les seuils (ex. alerte "
      "claude_semaine, seuils « 50 » ou « 25, 50, 75, 90 » ; disque_go « 30, 10 » ; « aucun » pour couper) ; "
      "'tester' fait un tour de mesure tout de suite. Pour « préviens-moi à 50 % de ma limite Claude », "
      "« où en est mon forfait Claude ».",
      {"action": {"type": "string", "enum": ["etat", "regler", "tester"]},
       "alerte": {"type": "string", "enum": ["claude_semaine", "claude_5h", "disque_go", "carte_temperature",
                                             "mails_suivis", "mails_heure", "voix", "silence", "actif"]},
       "seuils": {"type": "string", "description": "Valeurs, ex. « 50 », « 25, 50, 75, 90 », « oui », « 22:30-08:00 »."}},
      ["action"])
def alertes(action: str, alerte: str = "", seuils: str = "") -> str:
    from .. import alertes as a
    if action == "regler":
        if not alerte:
            return "ERREUR : précise l'alerte à régler (claude_semaine, claude_5h, disque_go…)."
        out = a.regler(alerte, "" if seuils.strip().lower() in ("aucun", "aucune", "rien", "non") and
                       alerte in ("claude_semaine", "claude_5h", "disque_go") else seuils)
        return out
    if action == "tester":
        said = a.un_tour(runtime.config)
        return "Rien à signaler." if not said else "Annoncé : " + " ".join(said)
    d = a.etat(runtime.config)
    try:
        a.montrer_tableau(runtime.config)
    except Exception:
        pass
    parts = []
    c = d.get("claude")
    if c:
        if c.get("semaine") is not None:
            parts.append(f"Forfait Claude : {c['semaine']:.0f} % de la limite de la semaine"
                         + (f" (remise à zéro {c['semaine_fin_txt']})" if c.get("semaine_fin_txt") else ""))
        if c.get("cinq_heures") is not None:
            parts.append(f"{c['cinq_heures']:.0f} % de la limite des 5 heures")
    elif d.get("claude_indispo"):
        parts.append(f"Usage Claude illisible : {d['claude_indispo']}")
    for x in d.get("disques") or []:
        parts.append(f"disque {x['disque']} : {x['libre_txt']} Go libres")
    r = d["reglages"]
    parts.append(f"Alertes Claude à {', '.join(f'{v:g}' for v in r['claude_semaine']) or 'aucune'} %, "
                 f"disque sous {', '.join(f'{v:g}' for v in r['disque_go']) or 'aucun'} Go")
    return ". ".join(parts) + "."
