"""Ordres directs sur l'encadré (0.45) : « agrandis l'encadré », « mets-le à gauche », « enregistre-le en PDF »,
« lis-le-moi », « descends », « remontre-moi le résumé d'hier »… sans passer par le modèle.

Deux sortes de phrases : celles qui nomment l'encadré (toujours reconnues), et celles qui disent « le », « ça » ou rien
(« ferme-le », « descends »), comprises comme telles seulement si l'encadré est à l'écran et vient de servir. Sinon elles
gardent leur sens habituel (fenêtre au premier plan, musique…). Les retouches du texte (« raccourcis-le ») vont au
modèle : voir document.modification()."""
from __future__ import annotations

import datetime as dt
import re
import time

from . import artefacts, document
from .direct import Order

_NOM = r"(?:l'encadre|l'artefact|l'apercu|la fiche|le document|le doc|la carte|le resume|le tableau|la page de jarvis|ta fenetre|l'affichage|la reponse|le texte|le tuto(?:riel)?|la recette|le plan|le comparatif|la lettre)"
_NOM_S = r"(?:l'encadre|l'artefact|l'apercu|la fiche|le document affiche|ta fenetre|la carte de reponse|la fenetre (?:de jarvis|de l'encadre|de l'artefact))"      # sans doute possible
_LE = r"(?:le|la|les|ca|cela|le moi|la moi|moi ca|moi le|moi la)"

# (action, valeur, phrase entière) ; {c} : la cible, nommée ou non
_REGLES = [
    ("zoom", "1", r"(?:ecris|mets|affiche)(?: {c})?(?: (?:le texte|ca))? (?:en )?plus gros|(?:agrandis|grossis|augmente) (?:le texte|les lettres|la police|l'ecriture|les caracteres)|(?:le )?texte plus (?:gros|grand)|c'est (?:ecrit )?trop petit(?: a lire)?|je (?:n'arrive pas|arrive pas) a lire,? c'est (?:trop )?petit"),
    ("zoom", "-1", r"(?:ecris|mets|affiche)(?: {c})?(?: (?:le texte|ca))? (?:en )?plus petit|(?:reduis|diminue|rapetisse) (?:le texte|les lettres|la police|l'ecriture|les caracteres)|(?:le )?texte plus petit|c'est (?:ecrit )?trop gros"),
    ("agrandir", "plein", r"(?:mets|met|passe|affiche|ouvre|montre|agrandis)(?: {c})? (?:en |sur )?(?:plein ecran|tout l'ecran|en grand ecran)"),
    ("agrandir", "plus", r"(?:agrandis|agrandir|elargis)(?: {c})(?: un peu| encore)?|(?:mets|met|affiche)(?: {c}) (?:en )?(?:plus grande?|en grand)|{c} plus grande?"),
    ("agrandir", "moins", r"(?:reduis|reduire|retrecis|rapetisse|diminue)(?: {c})(?: un peu| encore)?|(?:mets|met)(?: {c}) (?:en )?(?:plus petite?|en petit)"),
    ("agrandir", "retablir", r"(?:quitte|sors du|enleve|arrete)(?: le| du)? plein ecran|(?:remets|retablis)(?: {c}) (?:a )?(?:sa|la) taille(?: normale| d'avant)?"),
    ("caler", "gauche", r"(?:mets|met|deplace|pousse|place|bouge|cale|colle|decale)(?: {c})(?: un peu| plus)? (?:a|vers la|sur la|cote) gauche"),
    ("caler", "droite", r"(?:mets|met|deplace|pousse|place|bouge|cale|colle|decale)(?: {c})(?: un peu| plus)? (?:a|vers la|sur la|cote) droite|(?:mets|met|pousse)(?: {c}) sur le cote"),
    ("caler", "milieu", r"(?:mets|met|deplace|place|centre)(?: {c})(?: au (?:milieu|centre)(?: de l'ecran)?)"),
    ("caler", "haut", r"(?:mets|met|deplace|pousse|place|bouge)(?: {c}) en haut"),
    ("caler", "bas", r"(?:mets|met|deplace|pousse|place|bouge)(?: {c}) en bas"),
    ("caler", "place", r"(?:remets|replace|ramene)(?: {c}) (?:a sa place|pres de toi|a cote de toi|pres de la forme)"),
    ("fermer", "", r"(?:ferme|fermer|cache|cacher|masque|enleve|vire|retire|degage)(?: {c})"),
    ("montrer", "", r"(?:remontre|reaffiche|rouvre|re montre|reouvre|fais revenir)(?: moi)?(?: {c})"),
    ("precedent", "", r"(?:reviens (?:au|a la)|montre(?: moi)?|remontre(?: moi)?|affiche)? ?(?:l'|le |la )?(?:encadre|artefact|document|doc|fiche|resume) (?:precedente?|d'avant)"),
    ("suivant", "", r"(?:montre(?: moi)?|affiche|passe a)? ?(?:l'|le |la )?(?:encadre|artefact|document|doc|fiche|resume) (?:suivante?|d'apres)"),
    ("enregistrer", "docx", r"(?:enregistre|sauvegarde|exporte|telecharge|garde|mets|fais)(?: {c})?(?: moi)?(?: ca)? (?:en|dans un|comme|au format)(?: fichier| document)? (?:word|docx)|fais en (?:moi )?un (?:document |fichier )?word"),
    ("enregistrer", "pdf", r"(?:enregistre|sauvegarde|exporte|telecharge|garde|mets|fais)(?: {c})?(?: moi)?(?: ca)? (?:en|dans un|comme|au format)(?: fichier| document)? pdf(?: (?:dans|sur) .+)?|(?:enregistre|sauvegarde)(?: {c})|fais en (?:moi )?un (?:document |fichier )?pdf"),
    ("enregistrer", "md", r"(?:enregistre|sauvegarde|exporte)(?: {c})? (?:en|au format) (?:markdown|texte|txt)"),
    ("copier", "", r"(?:copie|copier)(?: {c})(?: dans le presse papiers?)?"),
    ("imprimer", "", r"(?:imprime|imprimer)(?: {c})"),
    ("theme", "clair", r"(?:mets|met|passe|affiche)(?: {c}) (?:en )?(?:theme |mode )?(?:clair|blanc|sur fond (?:clair|blanc))"),
    ("theme", "sombre", r"(?:mets|met|passe|remets|affiche)(?: {c}) (?:en )?(?:theme |mode )?(?:sombre|noir|sur fond (?:sombre|noir))"),
    ("epingler", "oui", r"(?:epingle|garde|laisse)(?: {c})(?: affichee?| ouverte?| a l'ecran| sous les yeux)?"),
    ("epingler", "non", r"(?:desepingle|detache|libere)(?: {c})"),
]
# La souris est dessus : ce qui viserait d'habitude la fenêtre de devant vise l'encadré
_DESSUS = [("fermer", "", re.compile(r"ferme(?: moi)? (?:la|cette) fenetre")), ("zoom", "1", re.compile(r"zoome?(?: un peu| plus| encore)?")), ("zoom", "-1", re.compile(r"dezoome?(?: un peu| encore)?"))]
# Sans aucune cible nommée : seulement quand l'encadré est au premier plan
_NUES = [
    ("agrandir", "plein", r"(?:en )?plein ecran|en grand"), ("agrandir", "plus", r"agrandis(?: un peu| encore)?|(?:un peu )?plus grand"),
    ("agrandir", "moins", r"reduis(?: un peu| encore)?|(?:un peu )?(?:plus petit|moins grand)"), ("fermer", "", r"ferme|cache"),
    ("copier", "", r"copie(?: tout)?"), ("enregistrer", "pdf", r"(?:fais|enregistre|sauvegarde)(?: moi)?(?: un| en)? pdf|enregistre|sauvegarde"),
    ("theme", "clair", r"(?:en |sur )?(?:mode |theme |fond )(?:clair|blanc)"), ("theme", "sombre", r"(?:en |sur )?(?:mode |theme |fond )(?:sombre|noir)"),
    ("precedent", "", r"(?:le |la )?(?:precedente?|d'avant)|reviens en arriere"),
    ("suivant", "", r"(?:le |la )?(?:suivante?|d'apres)"),
    ("defiler", "debut", r"(?:remonte|va|reviens|retourne) (?:tout )?(?:en haut|au debut|au titre)|tout en haut|au debut"),
    ("defiler", "fin", r"(?:descends|va) (?:tout )?(?:en bas|a la fin|jusqu'en bas)|tout en bas|a la fin"),
    ("defiler", "bas", r"(?:descends|descend|defile|fais defiler|scrolle)(?: la page| le texte| encore| un peu| plus bas)*|plus bas|page suivante"),
    ("defiler", "haut", r"(?:remonte)(?: la page| le texte| encore| un peu| plus haut)*|plus haut|page precedente"),
]
_COMPILEES = [(a, v, re.compile(r"(?:tu peux (?:me )?|peux tu (?:me )?)?(?:" + r.replace("{c}", rf"(?:{_NOM}|{_LE})") + ")"),
               re.compile(r"(?:tu peux (?:me )?|peux tu (?:me )?)?(?:" + r.replace("{c}", _NOM_S) + ")")) for a, v, r in _REGLES]
_NUES = [(a, v, re.compile(r)) for a, v, r in _NUES]
_POLI = re.compile(r"^(?:(?:ok|bon|alors|et|jarvis|s'il te plait|maintenant|voila|attends|non)[ ,]+)*|[ ,]*(?:s'il te plait|stp|jarvis|merci)?[ .!?]*$")
_LIRE = re.compile(rf"(?:lis|lire|relis)(?: (?:{_LE}|moi {_NOM}|{_NOM}))(?: (?:a voix haute|en entier|a haute voix|jusqu'au bout|entierement|tout))?|fais (?:moi )?la lecture(?: d(?:u|e la) (?:document|resume|fiche))?|lis tout")
_QUOI = r"(?:resume|synthese|comparatif|comparaison|tableau|tuto(?:riel)?|lettre|plan|programme|planning|chronologie|biographie|fiche|recette|document|artefact|encadre|texte|poeme|discours|guide|liste)"
_REMONTRE = re.compile(r"(?:remontre|remontrer|retrouve|rouvre|reaffiche|ressors|re montre|reouvre)(?: moi)? (?P<x>.{3,120})|(?:montre|affiche|ouvre)(?: moi)? (?:a nouveau|de nouveau|encore) (?P<y>.{3,120})|"
                       rf"(?:ou (?:est|sont) (?:passee?s? )?|ou as tu mis |montre(?: moi)? |affiche(?: moi)? |ouvre(?: moi)? )(?P<z>(?:le |la |l'|mon |ma |ton |ta ){_QUOI}\b.{{0,110}})")
_DERNIER = re.compile(r"(?:remontre|rouvre|reaffiche|reouvre|remets)(?: moi)? (?:le |la |l'|ton |ta )?(?:derniere? )(?:document|artefact|encadre|resume|fiche|reponse)|(?:montre|affiche|ouvre)(?: moi)? (?:le |l'|ton )?dernier (?:artefact|encadre)")
# Devant un document retouché : sa version d'avant (ailleurs, « reviens à la version d'avant » parle de la mise à jour de Jarvis)
_VERSION = re.compile(rf"(?:reviens|retourne|repasse|remets|redonne|rends|reprends|montre|remontre)(?: moi)?(?: a| sur)?(?: la| l')? ?(?:version (?:d'avant|precedente|d'origine|initiale)|(?:ancienne|premiere) version)|"
                      rf"(?:remets|refais|remettre)(?: (?:{_LE}|{_NOM})) comme (?:avant|(?:c'|il |elle |ca )etait(?: avant)?)|(?:c'est|c'etait) mieux avant|"
                      r"la version (?:d'avant|precedente)|l'ancienne version|annule (?:la |ta |cette |les |tes |ces )?(?:dernieres? )?(?:modifs?|modifications?|retouches?|changements?)|annule ce que tu (?:viens de (?:faire|changer)|as (?:fait|change|modifie))")
_REPONSES = re.compile(r"(?:(?P<jamais>(?:arrete|n'ouvre plus|ne montre plus|plus) (?:d'ouvrir |de montrer |d'afficher )?(?:jamais )?(?:d'|des |les |tes )?(?:encadres|artefacts|cartes|fenetres de reponse))|"
                       r"(?P<documents>(?:n'ouvre|ouvre|affiche|montre) (?:des |les )?(?:encadres|artefacts) (?:seulement|que|uniquement) (?:pour )?(?:les )?documents|plus de petites cartes|arrete les petites cartes)|"
                       r"(?P<auto>(?:remets|rouvre|reactive|affiche (?:toujours|encore)|ouvre toujours) (?:tes reponses (?:dans|en) |les |tes |des )?(?:encadres|artefacts|cartes)|reponds (?:toujours )?(?:en|dans des) (?:artefacts|encadres)))")


# Un titre dicté, un mot à remplacer : faits ici, tout de suite, sans faire réécrire le texte par le modèle
_TITRE = re.compile(r"^\W*(?:jarvis\W+)?(?:(?:change|modifie|remplace) (?:le |son )titre (?:en|par|pour) |(?:mets|donne)(?:[- ]lui)?(?: comme| pour) titre |"
                    r"(?:(?:appelle|intitule|renomme|nomme)(?:-l[ea]| ça| le (?:document|texte|résumé))|(?:intitule|renomme) l[ea])(?: en)? )(?!demain|ce soir|plus tard|tout de suite|au tél|à \d|dans )[\s:«\"]*(\S.{0,90}?)[\s»\".!]*$", re.I)
_REMPLACE = re.compile(r"^\W*(?:jarvis\W+)?(?:tu peux )?(?:remplace|remplacer|change)(?: partout| tous les| toutes les| le mot| le nom)*[\s«\"]+(\S.{0,60}?)[\s»\"]+par(?: le mot| le nom)?[\s«\"]+(\S.{0,80}?)[\s»\"]*(?: partout| dans (?:le |tout le )?(?:document|texte))*[\s.!]*$", re.I)


def _ordre(action: str, valeur: str = "", **k) -> Order:
    return Order(f"encadre_{action}", "encadre", {"action": action, **({"valeur": valeur} if valeur else {})}, dire=True, **k)


def _quand(f: str) -> tuple[float, float] | None:
    """Le jour dit : (début, fin) en secondes."""
    j = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    jours = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
    if re.search(r"\bavant hier\b", f):
        d, n = 2, 1
    elif re.search(r"\bhier\b", f):
        d, n = 1, 1
    elif re.search(r"\b(?:aujourd'hui|ce matin|tout a l'heure|cet apres midi|de ce midi)\b", f):
        d, n = 0, 1
    elif re.search(r"\b(?:la )?semaine derniere\b|\bcette semaine\b", f):
        d, n = 8, 9
    else:
        for i, nom in enumerate(jours):
            if re.search(rf"\b{nom}\b", f):
                d, n = ((j.weekday() - i) % 7 or 7), 1
                break
        else:
            return None
    a = j - dt.timedelta(days=d)
    return a.timestamp(), (a + dt.timedelta(days=n)).timestamp()


_VIDES = set("le la les l un une des du de d en au aux ce cette ces que tu j ai as m avais avait fait faite fais montre moi me sur et a mon ma mes ton ta "
             "dernier derniere hier avant matin midi heure tout semaine cette aujourd hui jour lundi mardi mercredi jeudi vendredi samedi dimanche encadre artefact "
             "document fiche doc truc chose livre film plus dont parle parlait parlais parlaient affiche affichee qui ou il elle on y te se ne pas avec dans pour est etait "
             "quand ca cela propos sujet disait racontait expliquait dit tres bien aussi voir revoir question reponse".split())
_GENRES = {"resume": "resume", "comparaison": "comparaison", "comparatif": "comparaison", "tuto": "tutoriel", "tutoriel": "tutoriel", "plan": "plan", "programme": "programme",
           "chronologie": "chronologie", "biographie": "biographie", "lettre": "texte", "recette": "recette", "liste": "liste", "tableau": "", "explication": "explication", "poeme": "texte"}


_AILLEURS = re.compile(r"\b(?:dossiers?|fichiers?|applis?|applications?|logiciels?|sites?|onglets?|fenetres?|mails?|messages?|photos?|images?|videos?|musiques?|"
                       r"chansons?|telechargements|factures?|projets?|studio|bureau|corbeille|playlists?)\b")


def retrouver(phrase: str, items: list | None = None) -> dict | None:
    """L'artefact gardé dont parle « le résumé du livre d'hier », ou None. Le titre et la demande d'abord ; à défaut, le
    texte lui-même (« le document qui parlait des vers des sables »)."""
    f = document._nettoyer(phrase)
    if _AILLEURS.search(f) and not re.search(r"\b(?:artefact|encadre|document|resume|fiche)\b", f):
        return None                                         # « rouvre le dossier Dune » : le PC, pas l'encadré
    items = artefacts.historique(artefacts.GARDER_DISQUE, complet=True) if items is None else items
    quand = _quand(f)
    mots = [m for m in re.findall(r"[a-z0-9]{2,}", f) if m not in _VIDES and m not in ("remontre", "retrouve", "rouvre", "reaffiche", "ressors", "nouveau", "encore", "reouvre")]
    sujets, genres = [m for m in mots if m not in _GENRES], [m for m in mots if m in _GENRES]
    best, score = None, 0.0
    for k, it in enumerate(items):
        t = document.fold(f"{it.get('titre', '')} {it.get('question', '')} {it.get('sous_titre', '')}")
        if quand and not quand[0] <= it.get("t", 0) < quand[1]:
            continue
        s = 0.0
        if sujets:
            cherche = lambda ou: sum(1 for m in sujets if re.search(rf"\b{re.escape(m[:max(4, len(m) - 1)])}", ou))
            vus = cherche(t)
            poids = 4.0
            if vus < len(sujets):                           # pas dans le titre : dans le texte, qui compte moins
                dedans = cherche(t + " " + document.fold(it.get("texte", "")))
                if dedans == len(sujets) and dedans > vus:
                    vus, poids = dedans, 2.0
            if vus < max(1, len(sujets) * 0.6):
                continue
            s += poids * vus / len(sujets)
        if genres:
            g = sum(1 for m in genres if m in t or (m == "recette" and it.get("genre") == "recette"))
            if not g and not sujets:
                continue
            s += g
        if not sujets and not genres and not quand:
            continue
        s += 1.0 if it.get("genre") != "reponse" else 0.0
        s -= k * 0.002                                      # à égalité, le plus récent
        if best is None or s > score:
            best, score = it, s
    return best


def _tout_pres() -> bool:
    """La souris est sur l'encadré, ou il vient d'arriver (ou de servir) il y a moins d'une minute."""
    e = artefacts._etat
    return bool(e["page"].get("survol")) or time.time() - max(e["montre_a"], e["touche_a"]) < 60


def _sujets(phrase: str) -> list[str]:
    return [m for m in re.findall(r"[a-z0-9]{2,}", document._nettoyer(phrase)) if m not in _VIDES and m not in _GENRES and m not in (
        "remontre", "retrouve", "rouvre", "reaffiche", "ressors", "nouveau", "encore", "reouvre", "passe", "passee", "mis")]


def _dans_le_titre(phrase: str, it: dict) -> bool:
    """Tous les mots du sujet sont dans le titre ou la demande : c'est bien celui-là, sans hésiter."""
    t = document.fold(f"{it.get('titre', '')} {it.get('question', '')}")
    return all(re.search(rf"\b{re.escape(m)}", t) for m in _sujets(phrase))


def match(phrase: str, f: str, config: dict) -> Order | None:
    q = " ".join(re.sub(r"[«»\"“”!?.;:]+", " ", f).replace("-", " ").split())
    q = _POLI.sub("", _POLI.sub("", q, count=1)).strip(" ,")
    if not q or len(q) > 140:
        return None
    m = _REPONSES.fullmatch(q)
    if m:
        v = next(k for k in ("jamais", "documents", "auto") if m.group(k))
        return Order("encadre_reponses", "encadre", {"action": "reponses", "valeur": v}, dire=True)
    devant = artefacts.au_premier_plan()
    genre = (artefacts.courant() or {}).get("genre", "")
    if devant and genre == "document" and ((artefacts.courant() or {}).get("donnees") or {}).get("parent") and _VERSION.fullmatch(q):
        return _ordre("precedent", "version")
    if devant and genre == "document":
        m = _TITRE.match(phrase.replace("’", "'"))
        if m:
            return _ordre("titre", m.group(1))
        if document.modification(phrase)[0] == "retirer" and document.cible(phrase, str(artefacts.courant()["donnees"].get("md") or "")):
            return _ordre("enlever", phrase.strip())
        m = _REMPLACE.match(phrase.replace("’", "'"))
        # « remplace la conclusion par… », « le premier exemple par un autre » : un passage, le modèle le réécrit
        if m and not re.match(rf"(?:le |la |les |l')?{document._RANG}(?:{document._MORCEAU}|tableau|liste|texte)\b", document.fold(m.group(1))) and artefacts.compter(m.group(1)):
            return _ordre("remplacer", f"{m.group(1)} => {m.group(2)}")
    if devant and artefacts._etat["page"].get("survol"):
        for action, valeur, regle in _DESSUS:
            if regle.fullmatch(q):
                return _ordre(action, valeur)
    lieu = re.search(r" (?:sur|dans) (?:le |mon |mes |les )?(bureau|telechargements|documents)$", q)       # « enregistre-le en PDF sur mon bureau »
    if lieu and re.match(r"(?:enregistre|sauvegarde|exporte|telecharge|mets|garde|fais)\b", q):
        o = match(q[:lieu.start()], q[:lieu.start()], config)
        return _ordre("enregistrer", f"{o.args.get('valeur', 'pdf')} {lieu.group(1)}") if o is not None and o.args.get("action") == "enregistrer" else None
    nomme_sur = re.search(rf"\b{_NOM_S}\b", q)
    for action, valeur, large, sur in _COMPILEES:
        if (nomme_sur and sur.fullmatch(q)) or (devant and large.fullmatch(q)):
            if genre == "reponse" and not nomme_sur and action not in ("fermer", "copier", "montrer", "zoom"):
                continue                                    # une petite carte : « en plein écran » parle d'autre chose
            if (action in ("copier", "enregistrer") or valeur == "plein") and not nomme_sur and not _tout_pres():
                continue                                    # « copie ça », « mets en plein écran », deux minutes après : ce qu'il a devant lui
            if valeur == "retablir" and "plein ecran" in q and not nomme_sur and not artefacts._etat["page"].get("agrandi"):
                continue                                    # l'encadré n'est pas en plein écran : c'est sa vidéo
            if action == "montrer" and not artefacts._etat["items"] and not artefacts.historique(1):
                return None
            return _ordre(action, valeur)
    lecture = devant or genre == "document" and bool(document._encours.get("fil")) and artefacts.au_premier_plan(600)      # un long document se lit longtemps
    if lecture and genre != "reponse":
        for action, valeur, regle in _NUES:
            if regle.fullmatch(q) and (devant or action == "defiler"):
                if (action in ("copier", "enregistrer") or valeur == "plein") and not _tout_pres():
                    continue
                if action == "defiler" and not artefacts._etat["page"].get("deborde"):
                    return None                             # rien à faire défiler ici : la fenêtre au premier plan, comme avant
                if action in ("precedent", "suivant"):
                    ids = [x["ident"] for x in artefacts._etat["items"]]
                    ici = ids.index(artefacts.courant()["ident"])
                    if not 0 <= ici + (1 if action == "suivant" else -1) < len(ids):
                        return None
                    if q in ("suivant", "suivante", "precedent", "precedente") and not (
                            artefacts._etat["page"].get("survol") or time.time() - artefacts._etat["touche_a"] < 60):
                        return None                         # « suivant » tout court : la musique, sauf s'il est dessus
                return _ordre(action, valeur)
    if _LIRE.fullmatch(q):
        it = artefacts.document_courant()
        nomme = re.search(_NOM, q)
        if it is not None and (artefacts.visible() or devant or nomme):
            texte = document.a_lire(it["donnees"].get("md") or "")
            if texte:
                return Order("encadre_lire", "", {}, texte)
        return None
    if devant or artefacts._etat["items"]:
        if re.fullmatch(r"(?:remontre|reaffiche)(?: (?:le|la|ca))?(?: moi)?(?: ca)?", q) and artefacts._etat["items"]:
            return _ordre("montrer")
    if _DERNIER.fullmatch(q) and (artefacts._etat["items"] or artefacts.historique(1)) or (
            re.fullmatch(r"remets(?: (?:le|la|ca))", q) and artefacts._etat["items"] and not artefacts.visible() and time.time() - artefacts._etat["touche_a"] < 120):
        return _ordre("montrer")
    m = _REMONTRE.fullmatch(q)
    if m:
        dit = m.group("x") or m.group("y") or m.group("z")
        it = retrouver(dit)
        if m.group("z"):                                    # « montre-moi le résumé de Dune » : déjà fait ? le revoilà ; sinon, le modèle l'écrit
            return _ordre("retrouver", dit) if it is not None and _dans_le_titre(dit, it) else None
        if it is not None:
            return _ordre("retrouver", dit)
        if re.search(r"\b(?:artefact|encadre|resume|document que tu)\b", dit) and artefacts.historique(1):
            return Order("encadre_absent", "", {}, "Je ne retrouve pas ça dans ce que je t'ai montré.")
    return None
