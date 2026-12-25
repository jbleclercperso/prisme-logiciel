"""Rendu premium généralisé (20/12) : une réponse structurée du cerveau (étapes numérotées, liste à puces, tableau)
s'affiche aussi dans l'encadré au-dessus de Jarvis, genre « liste » (artefacts_rendu.js), même quand aucun outil
d'affichage n'a été appelé. Rien n'est montré si un outil a déjà ouvert un artefact pendant la demande.

0.45 : une réponse longue devient un document ; une vraie réponse courte (fait, chiffre, définition) ouvre une petite
carte (genre « reponse ») : la question, la réponse, et le chiffre ou le nom qui répond mis en valeur — pris mot pour
mot dans la réponse, jamais inventé. Rien pour un ordre exécuté, un bonjour, un oui ou non, du bavardage."""
from __future__ import annotations

import re

from . import artefacts
from .direct import fold
from .gardes import LECTURE as _LECTURE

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


# --------------------------------------------------------------------------- petites cartes (0.45)
# Outils qui renseignent : la réponse qui les suit est une vraie réponse. Tout autre outil réussi : un ordre exécuté.
LECTURE = _LECTURE | {"WebSearch", "WebFetch", "contacts", "index_pc", "capture_ecran", "renfort_claude", "lire_media"}
_QUESTION = re.compile(
    r"^(?:\W|jarvis|dis(?: moi)?|et|mais|alors|au fait|sinon|tu sais|tu peux me dire|tu pourrais me dire|peux tu me dire|est ce que tu sais|j'aimerais savoir|je voudrais savoir|je veux savoir)*"
    r"(?:quel(?:le)?s?\b|qui\b|que\b|qu'|quoi\b|quand\b|ou\b|comment\b|combien\b|pourquoi\b|c'est (?:quoi|qui|quand|ou|combien)\b|en quelle\b|a quelle\b|a quoi\b|de quoi\b|"
    r"dans quel|depuis quand\b|il y a combien\b|ca (?:veut dire|fait combien|coute)|la definition\b|definition\b|calcule\b|donne(?: moi)? (?:la definition|la date|le nom|la capitale|le prix|le nombre)|"
    r"dis(?: moi)? (?:qui|quand|ou|combien|quel))")
_INTERRO = re.compile(r"\b(?:quel(?:le)?s?|combien|quand|qui|quoi|ou est|ou se|c'est quoi|veut dire|signifie)\b")
_PERSO = re.compile(r"\b(?:tu (?:es|vas|fais|m'|penses|as|peux|sais|dors|t'|aimes|veux|crois|parles)|vas tu|es tu|as tu|fais tu|peux tu|penses tu|ca va|t'appelles|ton (?:nom|avis)|quoi de neuf|"
                    r"quelle heure (?:est|il)|il est quelle heure|quel jour (?:est|on|sommes)|bonjour|bonsoir|salut|merci|ca roule|la forme)\b")
_VIDE = re.compile(r"^(?:oui|non|ok|d'accord|bien sur|pardon|desolee?|je n'ai (?:pas|rien)|je ne (?:sais|peux|trouve|suis|vois|comprends)|c'est (?:fait|note|affiche|parti|copie)|voila|bonjour|salut|bonsoir|"
                   r"avec plaisir|de rien|ca va|je vais|mon modele|erreur|impossible|rien)\b")
_NB = r"(?:\d{1,3}(?:[ \u00a0\u202f.]\d{3})+|\d+)(?:,\d+|\.\d+)?"
_UNITE = (r"(?:%|€|\$|°C?|degrés?|(?:mille|millions?|milliards?)(?: (?:d'|de )?(?:habitants|euros?|dollars?|personnes|kilomètres(?: carrés)?|km²?|années|tonnes|litres|mètres|francs))?|euros?|dollars?|centimes?|ans?|années?|mois|semaines?|jours?|"
          r"heures?|minutes?|secondes?|min|h|kilomètres(?: (?:par heure|carrés))?|km(?:/h|²)?|mètres?(?: carrés| cubes)?|m²?|centimètres?|cm|millimètres?|mm|kilogrammes?|kilos?|kg|grammes?|g|tonnes?|litres?|cl|ml|"
          r"calories|kcal|habitants|personnes|fois|joueurs|pays|départements|États|Go|Mo|To|watts?|kWh?|volts?|points?|pages?|épisodes?|saisons?|buts?|os|dents|planètes|lettres|marches|étages)")
_MOIS = r"(?:janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)"
_DATE = re.compile(rf"(?:\d{{1,2}}(?:er)? )?{_MOIS} \d{{3,4}}|\d{{1,2}}(?:er)? {_MOIS}|(?<![\d,.])[12]\d{{3}}(?![\d,.]\d)|\b[IVXL]+e siècle")
_HEURE = re.compile(r"\b\d{1,2} ?(?:h|heures?)(?: ?\d{2})?\b")
_MESURE = re.compile(rf"(?:(?:environ|près de|plus de|moins de|à peu près) )?{_NB} ?{_UNITE}(?![\w²])", re.I)
_NOMBRE = re.compile(rf"(?<![\w,.]){_NB}(?![\w,.]?\d)")
_PROPRE = re.compile(r"(?:(?:la |le |les |l'|La |Le |Les |L')?[A-ZÀ-Ý][\wÀ-ÿ'’-]+(?: (?:de |du |des |d'|la |le |van |von |da |di |et )*[A-ZÀ-Ý][\wÀ-ÿ'’-]+)*)")
_OUVREURS = {"C'est", "Il", "Elle", "Ils", "Elles", "La", "Le", "Les", "L", "Un", "Une", "En", "Au", "Aux", "Dans", "Selon", "Cette", "Ce", "Ces", "On", "Oui", "Non", "Voilà", "D'après", "Depuis",
             "Pour", "Par", "Son", "Sa", "Ses", "Tu", "Je", "Environ", "Actuellement", "Aujourd'hui", "Avec", "À", "Il", "Et", "Mais", "Des", "Du", "JB"}


def cle(question: str, reponse: str) -> str:
    """Le chiffre, la date ou le nom qui répond à la question, tel qu'il est écrit dans la réponse ; « » au doute."""
    q, r = fold(question), " ".join(str(reponse).split())
    nette = r.strip(" .!")
    if nette and len(nette) <= 32 and len(nette.split()) <= 4 and "." not in nette and not re.match(
            r"(?:c'est|ca|il|elle|on|tu|je|ils|elles|oui|non|en|au|dans|depuis|vers)\b", fold(nette)):
        return nette
    g = re.findall(r"\*\*([^*]{2,40})\*\*", str(reponse))
    if len(g) == 1:
        return g[0].strip(" .:")
    tete = re.split(r"(?<=[.!?]) (?=[A-ZÀ-Ý])", r)[0]                # la première phrase répond ; la suite précise
    if re.search(r"\b(?:quand|quelle (?:date|annee)|en quelle annee|depuis quand)\b", q):
        m = _DATE.search(tete) or _DATE.search(r)
        return m.group(0) if m else ""
    if re.search(r"\ba quelle heure\b|\bhoraires?\b", q):
        m = _HEURE.search(tete)
        return m.group(0) if m else ""
    if re.search(r"\b(?:combien|hauteur|taille|poids|distance|superficie|population|prix|temperature|vitesse|duree|profondeur|longueur|age|nombre|surface|altitude|cout|coute|pourcentage|score)\b", q):
        m = list(_MESURE.finditer(tete)) or list(_NOMBRE.finditer(tete))
        dits = {x for x in re.findall(r"\d+", q)}
        m = [x for x in m if not set(re.findall(r"\d+", x.group(0))) <= dits]
        return m[0].group(0) if m else ""
    if re.search(r"\b(?:qui|capitale|ou|quel (?:pays|acteur|auteur|peintre|president|realisateur|animal|fleuve|roi|livre|film)|quelle (?:ville|planete|actrice|capitale|equipe|langue|monnaie)|comment s'appelle|quel(?:le)? est l[ea] (?:plus|premiere?|principale?|seule?))\b", q):
        for m in _PROPRE.finditer(tete):
            mots = m.group(0)
            while mots and (mots.split()[0] in _OUVREURS and not re.match(r"L[ae]s? [A-ZÀ-Ý]|L'[A-ZÀ-Ý]", mots)):
                mots = mots[len(mots.split()[0]):].lstrip()     # « C'est Léonard de Vinci » → « Léonard de Vinci »
            if not mots:
                continue
            nus = [w for w in re.findall(r"[a-z0-9]{3,}", fold(mots))]
            if nus and not all(re.search(rf"\b{re.escape(w)}", q) for w in nus) and fold(mots) not in ("jarvis",):
                return re.sub(r"^(?:[lL]es?|[lL]a) (?=[A-ZÀ-Ý])", "", mots) if mots[0].islower() else mots
    return ""


def _plate(question: str) -> str:
    return " ".join(re.sub(r"[-«»\"?!.]+", " ", fold(question)).split())


def attendue(question: str) -> bool:
    """Cette phrase est-elle une vraie question, dont la réponse mérite une petite carte ?"""
    question = str(question or "")
    q = _plate(question)
    if question.lstrip().startswith(("[", "(")) or len(question) > 220 or _PERSO.search(q):
        return False
    return bool(_QUESTION.match(q) or (question.strip().endswith("?") and _INTERRO.search(q)))


def carte(question: str, reponse: str, trace=None) -> dict | None:
    """Les données d'une petite carte, ou None : ce n'est pas une vraie réponse à une vraie question."""
    q, r = _plate(question), str(reponse or "").strip()
    if not r or not attendue(question):
        return None
    if any(t.get("ok") and str(t.get("outil")).replace("mcp__jarvis__", "") not in LECTURE for t in trace or []):
        return None
    f = fold(r)
    if _VIDE.match(f) or r.endswith("?") or len(r) < 2:
        return None
    if len(r.split()) < 3 and len(q.split()) < 4:
        return None
    dite = re.sub(r"^\W*(?:jarvis|dis[- ]moi)\W+", "", " ".join(str(question).split()), flags=re.I)
    dite = dite[:1].upper() + dite[1:]
    if not re.search(r"[?.!]$", dite):
        dite += " ?"
    return {"question": dite, "texte": r, "cle": cle(question, r)}


def auto(question: str, reponse: str, depuis: float, trace=None, config: dict | None = None, ecran: bool = True) -> bool:
    """Montre la réponse dans l'encadré si elle le mérite et si aucun outil ne l'a déjà fait depuis `depuis`
    (time.time()). Une liste de liens ouverte par une recherche est enrichie de la réponse. True : quelque chose est montré."""
    from .document import nettoyer_md, reglage
    mode = reglage(config or {})
    if mode == "jamais":
        return False
    if artefacts.montre_depuis(depuis):
        it = artefacts._etat["items"][-1] if artefacts._etat["items"] else None
        if it and it["genre"] == "liens" and it.get("t", 0) >= depuis and "?" not in reponse[-3:] and len(reponse) > 20 and ecran:
            artefacts.maj(it["ident"], {"reponse": reponse[:900], "cle": cle(question, reponse)}, garder=True)
            return True
        return False
    from .document import phrases, titre_de, titre_question
    d, long = analyser(reponse), len(reponse) > 900 or bool(re.search(r"^#{1,3} \S", reponse, re.M))
    if d is not None and long and ecran:                    # structurée et longue : une vraie page
        artefacts.montrer("document", titre_de(reponse) or titre_question(question),
                          {"md": nettoyer_md(reponse), "vivant": False, "type": "", "question": question})
        return True
    if d is not None:
        titre = d.pop("titre") or _titre(question)
        nb = len(d.get("items") or d.get("lignes") or [])
        sous = {"etapes": f"{nb} étapes", "points": f"{nb} points", "tableau": f"{nb} lignes"}.get(d["style"], "")
        d["question"] = question
        artefacts.montrer("liste", titre, d, sous_titre=sous, ident=f"liste-{abs(hash(titre)) % 10**8}")
        return True
    if trace is None or not ecran:                          # voix coupée : l'encadré de lecture montre déjà la réponse
        return False
    c = carte(question, reponse, trace)
    if (len(reponse) > 600 or (len(reponse) > 350 and len(phrases(reponse)) > 5)) and (c is not None or not trace):   # plus que ce qui se dit
        artefacts.montrer("document", titre_question(question), {"md": nettoyer_md(reponse), "vivant": False, "type": "", "question": question})
        return True
    if c is None or mode != "auto":
        return False
    artefacts.montrer("reponse", _titre(question), c)
    return True
