"""Rendu premium généralisé (20/12) : une réponse structurée du cerveau (étapes numérotées, liste à puces, tableau)
s'affiche aussi dans l'encadré au-dessus de Jarvis, genre « liste » (artefacts_rendu.js), même quand aucun outil
d'affichage n'a été appelé. Rien n'est montré si un outil a déjà ouvert un artefact pendant la demande, ni pour une
réponse simple (une ou deux phrases)."""
from __future__ import annotations

import re

from . import artefacts

PUCE = re.compile(r"^\s*[-•*–]\s+(.+)$")
NUMERO = re.compile(r"^\s*(?:\d{1,2}|[a-h])[.)]\s+(.+)$", re.I)
EN_LIGNE = re.compile(r"(?:^|\s)(\d{1,2})[.)]\s+")


def _propre(t: str) -> str:
    t = re.sub(r"^#+\s*", "", t.strip())
    return re.sub(r"\s+", " ", t).strip()


def analyser(reponse: str) -> dict | None:
    """{"style": etapes|points|tableau, "intro", "items" | "colonnes"+"lignes", "conclusion", "titre"} ou None."""
    texte = str(reponse or "").strip()
    if len(texte) < 40:
        return None
    lignes = [x.rstrip() for x in texte.splitlines()]
    titre = ""
    if lignes and re.match(r"^\s*(?:#+\s+|\*\*[^*]{3,80}\*\*\s*:?\s*$)", lignes[0]):
        titre = _propre(lignes[0].replace("**", "")).rstrip(" :")
        lignes = lignes[1:]
    # tableau markdown
    tab = [x for x in lignes if x.strip().startswith("|") and x.strip().endswith("|")]
    if len(tab) >= 3:
        rows = [[c.strip() for c in x.strip().strip("|").split("|")] for x in tab]
        rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in r)]
        if len(rows) >= 2:
            i0 = lignes.index(tab[0])
            i1 = len(lignes) - 1 - lignes[::-1].index(tab[-1])
            return {"style": "tableau", "titre": titre, "colonnes": rows[0], "lignes": [r[:len(rows[0])] for r in rows[1:20]],
                    "intro": _propre(" ".join(lignes[:i0])), "conclusion": _propre(" ".join(lignes[i1 + 1:]))}
    items, style, avant, apres, vu = [], "", [], [], False
    for x in lignes:
        m_n, m_p = NUMERO.match(x), PUCE.match(x)
        if m_n or m_p:
            items.append(_propre((m_n or m_p).group(1)))
            style = style or ("etapes" if m_n else "points")
            vu = True
        elif not x.strip():
            continue
        elif vu and items and x.startswith(("   ", "\t")):
            items[-1] += " " + _propre(x)                   # suite d'un point sur la ligne d'après
        else:
            (apres if vu else avant).append(x)
    if len(items) < 3 and len(lignes) <= 2:                 # « 1. … 2. … 3. … » sur une seule ligne
        parts = EN_LIGNE.split(" ".join(lignes))
        if len(parts) >= 7:
            avant, items, apres, style = [parts[0]], [_propre(parts[i]) for i in range(2, len(parts), 2)], [], "etapes"
    if len(items) < 3:
        return None
    return {"style": style, "titre": titre, "items": [i for i in items if i][:20],
            "intro": _propre(" ".join(avant)), "conclusion": _propre(" ".join(apres))}


def _titre(question: str) -> str:
    q = re.sub(r"^\s*(?:jarvis|dis[- ]moi|est-ce que tu peux|tu peux|peux-tu|s'il te plaît)[\s,]*", "", str(question or ""),
               flags=re.I).strip(" ?!.,")
    q = q[:1].upper() + q[1:]
    return (q[:60].rsplit(" ", 1)[0] + "…") if len(q) > 62 else q or "Réponse"


def auto(question: str, reponse: str, depuis: float) -> bool:
    """Montre la réponse structurée dans l'encadré si aucun artefact ne l'a été depuis `depuis` (time.time()).
    Renvoie True si un encadré a été montré."""
    if artefacts.montre_depuis(depuis):
        return False
    d = analyser(reponse)
    if d is None:
        return False
    titre = d.pop("titre") or _titre(question)
    nb = len(d.get("items") or d.get("lignes") or [])
    sous = {"etapes": f"{nb} étapes", "points": f"{nb} points", "tableau": f"{nb} lignes"}.get(d["style"], "")
    artefacts.montrer("liste", titre, d, sous_titre=sous, ident=f"liste-{abs(hash(titre)) % 10**8}")
    return True
