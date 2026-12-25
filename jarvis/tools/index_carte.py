"""Outils du cerveau pour la carte du PC (0.40) et la mémoire « second cerveau »."""
from __future__ import annotations

from .. import carte_pc, second_cerveau
from . import souvenirs
from .registry import tool


@tool("carte_pc",
      "Carte du PC tolérante aux fautes de transcription : retrouve un dossier, une application ou un fichier récent "
      "malgré un nom écorché (« documant » → Documents), l'ouvre, ou retient un surnom (« mon dossier Comfy » → un "
      "chemin). Actions : chercher, ouvrir, fermer, alias (nom + chemin), oublier_alias, actualiser, etat.",
      {"action": {"type": "string", "enum": ["chercher", "ouvrir", "fermer", "alias", "oublier_alias", "actualiser", "etat"]},
       "nom": {"type": "string", "description": "Ce qu'il a dit (« le dossier documant », « snap built »)."},
       "chemin": {"type": "string", "description": "Pour alias : le chemin complet que ce nom désigne."},
       "genre": {"type": "string", "enum": ["", "dossier", "app", "fichier"]}},
      ["action"])
def carte_pc_outil(action: str, nom: str = "", chemin: str = "", genre: str = "") -> str:
    if action == "etat":
        carte_pc.carte()
        s = carte_pc.stats()
        return (f"Carte : {s['nombre']} entrées ({', '.join(f'{v} {k}' for k, v in s['par_genre'].items())}), "
                f"construite en {s['duree']:.1f} s, {s['alias']} surnom(s).")
    if action == "actualiser":
        r = carte_pc.actualiser()
        return f"Carte refaite : {r['nombre']} entrées en {r['duree']:.1f} s."
    if action == "alias":
        import os
        if not nom or not chemin or not os.path.exists(chemin):
            return "ERREUR : il faut un nom et un chemin qui existe."
        k = carte_pc.apprendre_alias(nom, chemin, genre)
        return f"Retenu : « {k} » → {chemin}."
    if action == "oublier_alias":
        return "Surnom oublié." if carte_pc.oublier_alias(nom) else "Ce surnom n'existait pas."
    g = genre or carte_pc.genre_demande(nom)
    if action == "chercher":
        hits = carte_pc.chercher(nom, g, 6)
        return "\n".join(f"- {e['nom']} ({e['genre']}, score {s:.2f}) : {e['chemin']}" for s, e in hits) or "Rien de ressemblant."
    r = carte_pc.resoudre(nom, g, prefere="" if g else "app")
    if r["etat"] == "aucun":
        return f"ERREUR : rien de ressemblant à « {nom} » sur la carte du PC."
    if r["etat"] == "plusieurs":
        return carte_pc.proposer(r["items"], nom, action)
    from . import execute
    e = r["items"][0]
    t, args = carte_pc.commande(e, action)
    out = execute(t, args)
    text = out.get("text", "") if isinstance(out, dict) else str(out)
    if not text.startswith("ERREUR"):
        carte_pc.noter_usage(e["chemin"])
    return text


@tool("chercher_memoire",
      "Recherche classée dans TOUTE la mémoire (faits retenus, résumés, bilans, conversations, historique), par les "
      "mots (plein texte) ET par le sens (vecteurs locaux), plus les fiches des personnes et projets nommés. À utiliser "
      "avant de dire « je ne sais pas » sur lui, ses proches, ses projets ou un échange passé.",
      {"recherche": {"type": "string"}, "nombre": {"type": "integer"}}, ["recherche"])
def chercher_memoire(recherche: str, nombre: int = 8) -> str:
    lignes = second_cerveau.fiches_pour(recherche, 3)
    for x in second_cerveau.chercher(recherche, max(1, min(int(nombre or 8), 20))):
        if x["source"] != "fait" and souvenirs.oublie(x["texte"]):
            continue                                        # il l'a fait oublier ou corriger
        lignes.append(f"[{x['source']} {x['jour']}{' · sens' if 'sens' in x['par'] else ''}] {x['texte'][:300]}")
    try:
        from .index import search
        for d in search(recherche, limit=3):
            lignes.append(f"[{'e-mail' if d['genre'] == 'mail' else 'document'} {d.get('jour', '')}] {d['titre']} : "
                          f"{d['extrait'][:160]} ({d['ref']})")
    except Exception:
        pass
    return "\n".join(lignes) or "Rien trouvé dans la mémoire."
