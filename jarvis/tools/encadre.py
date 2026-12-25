"""L'encadré (artefacts) piloté à la voix ou par le modèle : taille, place, texte, enregistrer, copier, retrouver."""
from __future__ import annotations

from .. import artefacts
from .registry import tool

_ACTIONS = ["montrer", "fermer", "agrandir", "caler", "defiler", "zoom", "theme", "epingler", "precedent", "suivant", "copier", "enregistrer",
            "imprimer", "retrouver", "titre", "remplacer", "enlever", "reponses"]


@tool("encadre",
      "Pilote l'encadré où Jarvis affiche ses documents et ses réponses. Actions : montrer, fermer, agrandir (valeur plus, moins, plein, "
      "retablir), caler (gauche, droite, haut, bas, milieu, place), defiler (bas, haut, debut, fin), zoom du texte (1 ou -1), theme (clair, "
      "sombre), epingler (oui, non), precedent (valeur version : celle d'avant la retouche), suivant, copier, enregistrer (pdf, docx, md : dans Documents\\Jarvis, ou « pdf bureau »), imprimer, titre (valeur : le nouveau), remplacer (valeur : ancien => nouveau), enlever une partie (valeur : « la partie sur… »), retrouver un "
      "ancien document (valeur : ce qu'il en dit), reponses (auto, documents, jamais : quand l'encadré s'ouvre).",
      {"action": {"type": "string", "enum": _ACTIONS}, "valeur": {"type": "string"}}, ["action"],
      court="L'encadré affiché : montrer, fermer, agrandir, caler, copier, enregistrer (pdf, docx), imprimer, retrouver un ancien document.")
def encadre(action: str, valeur: str = "") -> str:
    v = str(valeur or "").strip().lower()
    if action == "reponses":
        from .. import config as _config
        from .registry import runtime
        v = {"toujours": "auto", "oui": "auto", "non": "jamais", "document": "documents"}.get(v, v)
        if v not in ("auto", "documents", "jamais"):
            return "ERREUR : valeurs possibles : auto, documents, jamais."
        runtime.config.setdefault("artefacts", {})["reponses"] = v
        _config.save_setting("artefacts", "reponses", v)
        return {"auto": "D'accord, mes réponses s'affichent dans l'encadré.", "documents": "D'accord, l'encadré ne s'ouvre que pour les vrais documents.",
                "jamais": "D'accord, je n'ouvre plus l'encadré pour mes réponses."}[v]
    if action == "retrouver":
        from ..artefacts_voix import retrouver
        it = retrouver(valeur)
        if it is None or artefacts.remontrer(it["cle"]) is None:
            return "Je ne retrouve pas ça dans ce que je t'ai montré."
        return f"Voilà : {it['titre']}."
    if action == "montrer":
        it = artefacts.remontrer()
        return "Le revoilà." if it else "Je n'ai encore rien affiché."
    it = artefacts.courant()
    if it is None:
        return "Rien n'est affiché."
    if action == "titre":
        t = artefacts.renommer(valeur)
        return f"C'est renommé : {t}." if t else "Je n'ai pas de document à renommer."
    if action == "remplacer":
        vieux, _, neuf = str(valeur).partition("=>")
        n = artefacts.remplacer(vieux.strip(), neuf.strip()) if neuf.strip() else 0
        return (f"C'est remplacé, {n} fois." if n > 1 else "C'est remplacé.") if n else f"Je ne trouve pas « {vieux.strip()} » dans le document."
    if action == "enlever":
        nom = artefacts.enlever(valeur if valeur.lower().startswith(("enl", "ret", "sup", "vir", "eff")) else f"enlève {valeur}")
        return f"C'est enlevé : {nom}." if nom else "Je ne trouve pas cette partie dans le document."
    if action == "copier":
        r = artefacts.copier({})
        return "C'est copié." if r["ok"] else r["message"]
    if action == "enregistrer":
        artefacts.commande("message", texte="J'enregistre…")
        lieu = next((x for x in ("bureau", "telechargements", "documents") if x in v), "")
        r = artefacts.enregistrer({"format": v.replace(lieu, "").strip() or "pdf", "lieu": lieu})
        artefacts.commande("message", texte=f"Enregistré : {r['nom']}" if r.get("ok") else r["message"])
        return r["message"]
    if action == "imprimer":
        artefacts.commande("montrer")
        artefacts.commande("imprimer")
        return "La fenêtre d'impression s'ouvre."
    if action == "fermer":
        artefacts.commande("fermer")
        return "Fermé."
    if action == "precedent" and v == "version":            # celle que la retouche a remplacée, où qu'elle soit
        parent = str(it["donnees"].get("parent") or "")
        if artefacts.trouver(parent):
            artefacts.commande("montrer", ident=parent)
            return "Voilà la version d'avant."
        cle = next((x["cle"] for x in artefacts.historique(artefacts.GARDER_DISQUE) if x["ident"] == parent), "")
        return "Voilà la version d'avant." if cle and artefacts.remontrer(cle) else "Je n'ai pas gardé la version d'avant."
    if action in ("precedent", "suivant"):
        artefacts.commande(action)
        return "Voilà."
    if action == "agrandir":
        artefacts.commande("agrandir", comment=v if v in ("plus", "moins", "plein", "retablir") else "plus")
    elif action == "caler":
        artefacts.commande("caler", cote=v or "place")
    elif action == "defiler":
        artefacts.commande("defiler", sens=v or "bas")
    elif action == "zoom":
        artefacts.commande("zoom", sens=-1 if v.startswith("-") or v in ("moins", "petit") else 1)
    elif action == "theme":
        artefacts.commande("theme", theme="clair" if v == "clair" else "sombre")
    elif action == "epingler":
        artefacts.commande("epingler", oui=v != "non")
    return "Voilà."
