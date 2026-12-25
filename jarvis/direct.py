"""Ordres directs : les phrases simples et connues sont exécutées sur place, sans appeler le cerveau.

« Monte le volume », « pause », « ouvre Chrome », « quelle heure est-il », « minuteur de 5 minutes »,
« retiens que… », « ajoute … à ma liste », « refais <procédure apprise> ». La phrase entière doit
correspondre à un modèle connu ; au moindre doute (phrase composée, logiciel inconnu, procédure à
paramètres, première personne à reformuler, erreur de l'outil), on renvoie None et le cerveau s'en occupe
comme avant. Le cerveau est mis au courant de ce qui a été fait sans lui, à sa demande suivante.
"""
from __future__ import annotations

import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- texte
_SPECIAL = {"’": "'", "‘": "'", "«": '"', "»": '"', "-": " ", "œ": "o", "æ": "a", "\u00a0": " "}


def fold(text: str) -> str:
    """Minuscules sans accents, caractère pour caractère (même longueur : les positions restent valables)."""
    out = []
    for c in text:
        c = _SPECIAL.get(c, c)
        base = unicodedata.normalize("NFKD", c).encode("ascii", "ignore").decode()[:1]
        out.append((base or c).lower())
    return "".join(out)


UNITS = {"zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
         "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15,
         "seize": 16, "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60,
         "cent": 100}
_WORD = "|".join(sorted(UNITS, key=len, reverse=True))
NUM = rf"(?:\d+|(?:{_WORD})(?:\s+(?:et\s+)?(?:{_WORD}))*)"


def key(text: str) -> str:
    """Nom comparable : sans accents, ponctuation ni tirets (« Bloc-notes » = « bloc notes »)."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", fold(text)).split())


def number(text: str) -> int | None:
    text = text.strip()
    if text.isdigit():
        return int(text)
    total = 0
    for w in text.split():
        if w == "et":
            continue
        v = UNITS.get(w)
        if v is None:
            return None
        if v == 100:
            total = max(total, 1) * 100
        elif v == 20 and total % 20 == 4:           # quatre-vingt(s)
            total = total - 4 + 80
        else:
            total += v
    return total


UNIT = r"(?:secondes?|sec|s|minutes?|min|mn|heures?|h)"
HEURE = (rf"(?:midi|minuit|(?:\d{{1,2}}|{NUM}) ?(?:h|heures?)(?: ?(?:\d{{2}}|{NUM}|et quart|et demie?|moins le quart))?)")
DURATION = (rf"(?:une demi heure|un quart d'heure|trois quarts d'heure|"
            rf"{NUM}\s*{UNIT}(?:\s+(?:et\s+)?{NUM}(?:\s*{UNIT})?)?(?:\s+et\s+demie?)?)")


def seconds(text: str) -> int | None:
    text = " ".join(text.split())
    fixed = {"une demi heure": 1800, "un quart d'heure": 900, "trois quarts d'heure": 2700}
    if text in fixed:
        return fixed[text]
    m = re.fullmatch(rf"({NUM})\s*({UNIT})(?:\s+(?:et\s+)?({NUM})(?:\s*({UNIT}))?)?(\s+et\s+demie?)?", text)
    if not m:
        return None
    size = {"s": 1, "m": 60, "h": 3600}

    def unit(u):
        return size["h"] if u.startswith("h") else size["m"] if u.startswith("m") else size["s"]
    n1, u1 = number(m.group(1)), unit(m.group(2))
    if n1 is None:
        return None
    total = n1 * u1
    if m.group(3):
        n2 = number(m.group(3))
        if n2 is None:
            return None
        u2 = unit(m.group(4)) if m.group(4) else (60 if u1 == 3600 else 1 if u1 == 60 else None)
        if u2 is None or u2 >= u1:
            return None
        total += n2 * u2
    if m.group(5):
        total += u1 // 2
    return total


# --------------------------------------------------------------------------- modèles de phrases
VERBS = {"mets": "mettre", "monte": "monter", "baisse": "baisser", "augmente": "augmenter", "diminue": "diminuer",
         "coupe": "couper", "remets": "remettre", "regle": "regler", "ouvre": "ouvrir", "lance": "lancer",
         "demarre": "demarrer", "fais": "faire", "refais": "refaire", "relance": "relancer", "reprends": "reprendre",
         "passe": "passer", "programme": "programmer", "ajoute": "ajouter", "retiens": "retenir", "note": "noter",
         "previens": "prevenir", "rappelle": "rappeler", "execute": "executer", "arrete": "arreter",
         "retablis": "retablir", "libere": "liberer", "vide": "vider", "decharge": "decharger",
         "redemarre": "redemarrer", "reduis": "reduire", "fixe": "fixer", "donne": "donner", "dis": "dire",
         "ferme": "fermer", "quitte": "quitter", "verrouille": "verrouiller", "cherche": "chercher",
         "recherche": "rechercher", "montre": "montrer", "affiche": "afficher", "lis": "lire", "prends": "prendre"}


def v(*names: str) -> str:
    return "(?:" + "|".join(f"{n}|{VERBS.get(n, n)}" for n in names) + ")"


PRE = r"(?:(?:est ce que )?(?:tu peux|tu pourrais|peux tu|pourrais tu|tu veux bien|vas y|allez|stp|s'il te plait)(?: me| m')?\s+)?"
SUF = r"(?:\s*,?\s*(?:s'il te plait|s'il vous plait|stp|svp|merci|jarvis|please))*"


def full(core: str) -> re.Pattern:
    return re.compile(rf"^\W*(?:(?:dis |hey |ok )?jarvis\W*)?{PRE}(?:{core}){SUF}[\s.!?]*$")


LOUDER = r"(?: un peu| encore| un peu plus| un cran)?"
RULES = [
    ("voix_fort", full(rf"parle{LOUDER} plus fort|{v('monte', 'augmente')}{LOUDER} ta voix")),
    ("voix_bas", full(rf"parle{LOUDER} (?:moins fort|plus doucement)|{v('baisse', 'diminue')}{LOUDER} ta voix")),
    ("voix_vite", full(rf"parle{LOUDER} plus vite|accelere(?: un peu)?(?: ta voix| le debit)?")),
    ("sortie_pc", full(r"(?:parle|parles|reponds)(?: moi)? (?:sur|dans|par) (?:les |le )?(?:haut parleurs?|enceintes?|pc|ordi|ordinateur|casque)|"
                       r"(?:je ne t'entends|je t'entends|j'entends|on t'entend|on ne t'entend) (?:pas|plus|rien|que dalle)(?: du tout)?|"
                       r"(?:mets|remets|passe|repasse)(?: le son| ta voix)? sur (?:les )?(?:haut parleurs?|enceintes?|pc|ordi)")),
    ("sortie_tv", full(r"(?:parle|parles|reponds)(?: moi)? (?:sur|dans|par) (?:la )?(?:tele|television|tv)|"
                       r"(?:mets|passe)(?: le son| ta voix)? sur (?:la )?(?:tele|television|tv)")),
    ("voix_lent", full(rf"parle{LOUDER} (?:moins vite|plus lentement)|ralentis(?: un peu)?(?: ta voix| le debit)?")),
    # style des réponses (0.38) : développées comme une conversation, ou brèves
    ("style_long", full(r"(?:reponds|parle)(?: moi)? (?:plus longuement|plus long|plus en detail|normalement|comme une personne)|"
                        r"(?:developpe|detaille)(?: un peu)?(?: plus)? tes reponses|(?:fais|donne)(?: moi)? des reponses "
                        r"(?:plus )?(?:longues|developpees|detaillees|completes)|sois (?:plus )?(?:bavarde?|loquace|causante?)|"
                        r"(?:tes reponses sont|tu reponds) trop (?:courtes?|court|bref|brievement)|"
                        r"(?:arrete|cesse) (?:de repondre en|les reponses de) (?:trois|quatre|quelques|deux) mots|"
                        r"(?:mode|reponses?) (?:bavarde?|developpees?|longues?|discussion)")),
    ("style_bref", full(r"sois (?:plus )?(?:bref|breve|courte?|concise?)|(?:reponds|parle)(?: moi)? (?:plus court|plus brievement|"
                        r"brievement|en bref|moins longuement)|fais (?:plus )?court|(?:fais|donne)(?: moi)? des reponses "
                        r"(?:plus )?(?:courtes|breves)|(?:tes reponses sont|tu reponds|tu parles) trop (?:longues?|long|longuement)|"
                        r"(?:mode|reponses?) (?:bref|breves?|courtes?|concis)")),
    # voix coupée / remise (0.41) : elle écoute toujours, mais répond seulement par écrit, en grand
    ("muet_oui", full(rf"(?:{v('passe', 'mets')} (?:toi )?(?:en |au )?)?(?:(?:mode )?(?:muet|muette)|mode (?:silencieux|silencieuse|silence|ecrit|texte))|"
                      rf"{v('coupe', 'arrete', 'enleve')} (?:ta|la) voix|(?:reponds|ecris)(?: moi)? (?:seulement |juste |uniquement )?"
                      r"(?:par ecrit|a l'ecrit|en silence|sans parler)|ne parle plus|arrete de parler|"
                      r"tais toi et (?:ecris|reponds par ecrit)|sans la voix|sans le son")),
    ("muet_non", full(rf"reparle(?: moi)?|{v('remets', 'retablis', 'rallume', 'rends')}(?: moi)? (?:ta|la) voix|"
                      r"parle(?: moi)?(?: de nouveau| a nouveau| encore)?|tu peux (?:re)?parler|(?:mode )?(?:voix|vocal|parole)|"
                      r"reponds(?: moi)? (?:a voix haute|a la voix|en parlant)|avec la voix")),
    ("gros_installer", full(rf"{v('installe', 'telecharge', 'mets', 'prends')}(?: moi)? (?:le|un) (?:gros|grand|plus gros) modele"
                            r"(?: local)?(?: de 27 milliards| 27 milliards)?")),
    ("volume_haut", full(rf"{v('monte', 'augmente')}{LOUDER} (?:le volume|le son){LOUDER}|(?:un peu )?plus fort")),
    ("volume_bas", full(rf"{v('baisse', 'diminue', 'reduis')}{LOUDER} (?:le volume|le son){LOUDER}|(?:un peu )?moins fort")),
    ("volume_niveau", full(rf"(?:{v('mets', 'regle', 'fixe', 'monte', 'baisse')} )?(?:le )?(?:volume|son) a (?P<n>{NUM})(?: ?%| pour ?cent)?")),
    ("muet", full(rf"{v('coupe')} (?:le son|le volume)|{v('mets')} (?:le son )?en sourdine|sourdine|"
                  rf"{v('remets', 'retablis')} le son")),
    ("pause", full(rf"(?:{v('mets')} )?(?:la musique |la video |la lecture )?(?:en )?pause|pause (?:la musique|la video)|"
                   rf"{v('reprends', 'relance', 'remets')} (?:la lecture|la musique|la video)")),
    ("stop", full(rf"{v('arrete', 'coupe')} la musique")),
    ("suivant", full(rf"(?:{v('passe')} (?:a la |au )?|{v('mets')} la )?(?:chanson |musique |piste |morceau |titre |video )?suivante?|"
                     rf"{v('passe')} (?:a la suivante|au suivant)")),
    ("precedent", full(rf"(?:{v('mets', 'remets')} la )?(?:chanson |musique |piste |morceau |titre |video )?precedente?")),
    ("heure", full(r"quelle heure (?:est il|il est|qu'il est)|il est quelle heure|(?:tu as |tu peux me donner |"
                   rf"{v('donne', 'dis')} moi )?l'heure|quelle heure")),
    ("date", full(r"(?:on est|nous sommes|c'est) quel jour(?: aujourd'hui)?|quel jour (?:on est|sommes nous|est on|nous sommes)"
                  r"(?: aujourd'hui)?|quelle est la date(?: d'aujourd'hui)?|quelle date (?:on est|sommes nous)|"
                  r"on est le combien")),
    ("minuteur", full(rf"(?:{v('mets', 'lance', 'programme', 'demarre', 'regle', 'fais')} (?:moi )?)?un (?:minuteur|chrono|compte a rebours|timer) "
                      rf"(?:de |d'|pour |sur )?(?P<d>{DURATION})(?: (?:pour|de|d') ?(?P<m>.+))?|"
                      rf"minuteur (?:de |d')?(?P<d2>{DURATION})(?: (?:pour|de|d') ?(?P<m2>.+))?|"
                      rf"{v('previens', 'rappelle')} moi dans (?P<d3>{DURATION})(?: (?:pour|de|d'|qu') ?(?P<m3>.+))?")),
    ("retenir", full(rf"{v('retiens', 'note')} (?:bien )?(?:que|qu') ?(?P<x>.+)|souviens toi (?:que|qu') ?(?P<x2>.+)")),
    ("tache", full(rf"{v('ajoute', 'note', 'mets')} (?P<x>.+?) (?:a|dans|sur) (?:ma|la|mes) "
                   r"(?:liste(?: de choses a faire| des taches| de taches| de trucs a faire)?|taches|choses a faire|todo)")),
    ("profil", full(rf"(?:{v('passe', 'mets', 'bascule', 'repasse', 'prends', 'utilise', 'change')} (?:toi )?)?"
                    r"(?:en |au |sur |le |pour le )?(?:mode|profil|modele) (?P<x>[a-z' ]{3,30})")),
    ("encore", full(r"encore(?: une fois| un peu| un coup| plus)?|(?:une )?autre fois")),
    # projets (0.36) : reconnus sur place, sans IA ; ceux qui visent « le projet » exigent un projet ouvert
    ("projet_liste", full(rf"(?:quels sont|{v('liste', 'montre', 'donne', 'dis')}(?: moi)?) (?:la liste de )?mes projets|"
                          r"(?:la )?liste (?:de mes|des) projets|mes projets")),
    ("projet_editeur", full(rf"{v('ouvre', 'montre')}(?: moi)? (?:le|ce|mon) projet(?: (?P<x>.+?))? (?:dans|avec|sous) "
                            r"(?P<e>vs code|vscode|visual studio code|android studio|l'explorateur|l explorateur)")),
    ("projet_dossier", full(rf"{v('ouvre', 'montre')}(?: moi)? le dossier (?:du|de ce|de mon) projet")),
    ("projet_ouvrir", full(rf"(?:{v('ouvre', 'reprends', 'rouvre', 'continue')}|retourne sur|reviens sur|on reprend|"
                           r"on continue)(?: moi)? (?:le |mon |sur le )?projet (?P<x>.+)")),
    ("projet_fermer", full(rf"(?:{v('ferme', 'quitte')}|sors de|sors du) (?:le |ce |mon )?projet|on arrete (?:le|ce) projet")),
    ("projet_lancer", full(rf"{v('lance', 'demarre', 'execute', 'relance')}(?: moi)? (?:le|ce|mon) (?:projet|programme|logiciel)|"
                           rf"{v('lance', 'relance', 'demarre', 'execute')} le|{v('montre')} moi le resultat")),
    ("projet_arreter", full(rf"{v('arrete', 'ferme', 'coupe')} (?:le|ce|mon) (?:programme|logiciel)")),
    ("projet_tester", full(rf"{v('teste')} (?:le|ce|mon) (?:projet|programme|logiciel)|{v('teste')} le|"
                           rf"(?:{v('lance', 'relance', 'fais', 'refais', 'passe', 'repasse')} )?(?:tourner )?les tests(?: du projet)?")),
    ("projet_annuler", full(rf"{v('annule')} (?:la|ta) derniere modif(?:ication)?(?: du projet)?|"
                            rf"{v('annule')} (?:le|ton) dernier (?:travail|changement)(?: du projet)?|"
                            r"reviens en arriere|reviens a la version (?:precedente|d'avant)|"
                            rf"{v('remets')} (?:la version|comme) (?:precedente|d'avant|avant)")),
    ("projet_etat", full(r"(?:ou en est|ou en est on (?:sur|avec)) (?:le|ce|mon) projet|(?:l')?etat du projet|"
                         rf"{v('resume')}(?: moi)? (?:le|ce|mon) projet|c'est quoi le projet (?:ouvert|en cours)|"
                         r"quel projet est ouvert|quel est le projet (?:ouvert|en cours)")),
    # mémoire, carte graphique, services (0.37)
    ("ressources_etat", full(r"(?:combien de memoire (?:il reste|reste t il|est utilisee|tu utilises|est prise)|"
                             r"(?:quel est |c'est quoi |donne moi )?(?:l')?(?:etat|occupation) de la (?:memoire|carte graphique|carte|vram)|"
                             r"(?:ou en est|comment va) la (?:memoire|carte graphique|vram)|"
                             r"la carte(?: graphique)? est (?:elle )?(?:pleine|libre|occupee))")),
    ("ressources_liberer", full(rf"{v('libere', 'vide', 'decharge')} (?:la |de la )?(?:memoire de la )?(?:carte graphique|carte|vram)|"
                                rf"{v('fais')} de la place sur la carte(?: graphique)?")),
    # artefacts (0.39) : les plus gros fichiers, affichés dans la fenêtre d'aperçu sans passer par le modèle
    ("calcul", full(r"(?:combien (?:font|fait|ca fait)|calcule(?: moi)?|ca fait combien) (?P<a>[\d ,.]+|" + NUM + r") "
                    r"(?P<op>fois|x|multiplie par|plus|\+|moins|-|divise par|sur) (?P<b>[\d ,.]+|" + NUM + r")")),
    ("machine_ram", full(r"combien (?:de |d')?(?:ram|rame|memoire(?: vive)?) (?:il me reste|il reste|reste t il|j'ai(?: de libre)?|"
                         r"est (?:utilisee|libre|prise|occupee)|de libre|libre)|(?:il me reste|il reste) combien de (?:ram|memoire)")),
    ("gros_dossiers", full(rf"(?:(?:quels|quel) (?:sont|est) |{v('montre', 'donne', 'liste', 'affiche', 'dis', 'trouve', 'cherche')}"
                           r"(?: moi)? )?(?:les |mes |le )?(?:(?P<n>" + NUM + r") )?(?:plus (?:gros|grands|lourds|volumineux) "
                           r"(?:dossiers?|repertoires?)|(?:dossiers?|repertoires?) (?:les )?plus (?:gros|grands|lourds|volumineux)"
                           r"|(?:dossiers?|repertoires?) qui (?:prennent|occupent|bouffent) (?:le plus de )?(?:la )?place)"
                           r"(?: (?:de|du|sur|dans) (?:mon |le |l')?(?:pc|ordinateur|ordi|disque(?: dur)?(?: c)?|machine))?")),
    ("gros_fichiers", full(rf"(?:(?:quels|quel) (?:sont|est) |{v('montre', 'donne', 'liste', 'affiche', 'dis', 'trouve', 'cherche')}"
                           r"(?: moi)? )?(?:les |mes |le )?(?:(?P<n>" + NUM + r") )?(?:plus (?:gros|grands|lourds|volumineux) fichiers?|"
                           r"fichiers? les plus (?:gros|lourds|volumineux))(?: (?:de|du|sur|dans) (?:mon |le |l')?"
                           r"(?:pc|ordinateur|ordi|disque(?: dur)?(?: c)?|machine))?|qu'est ce qui (?:prend|occupe|bouffe) "
                           r"(?:le plus )?(?:de )?(?:la )?place(?: sur (?:mon |le )?(?:pc|disque(?: dur)?|ordinateur|ordi))?")),
    ("services_etat", full(rf"(?:quel est |c'est quoi |donne moi )?(?:l')?etat (?:des|de tes) services|"
                           r"(?:est ce que )?tout tourne(?: bien)?|(?:est ce que )?(?:tes|les) services tournent")),
    ("services_relancer", full(rf"{v('relance', 'redemarre')} (?:les|tes) services")),
    ("maj_faire", full(r"(?:mets toi a jour|mets a jour jarvis|fais (?:la|ta) mise a jour|installe la (?:nouvelle|derniere) version)")),
    ("maj_etat", full(r"(?:es tu a jour|tu es a jour|y a t il une (?:mise a jour|nouvelle version)|quelle est ta version|quelle version (?:es tu|as tu))")),
    ("demarrage_oui", full(rf"(?:{v('demarre', 'lance')}(?: toi)?|tu (?:te lances|demarres)) (?:avec windows|au demarrage(?: de windows| du pc)?|"
                           r"a l'ouverture de (?:la )?session)")),
    ("demarrage_non", full(r"ne (?:demarre|te lance) (?:plus|pas) (?:avec windows|au demarrage(?: de windows| du pc)?)")),
    ("reprise", full(rf"(?:oui,? |ok,? |d.accord,? )?(?:{v('reprends')}|vas y reprends)(?: le travail| ce travail| ou tu en etais| la ou tu en etais)?|"
                     rf"{v('relance')} le travail(?: interrompu)?")),
    # tâches longues orchestrées (0.40, jarvis/orchestre.py) : lancer, suivre, pause, reprendre, annuler
    ("orchestre_lancer", full(rf"(?:va sur (?:internet|le web)\W+(?:et )?)?{v('fais', 'prepare', 'redige', 'cree', 'genere', 'ecris')}"
                              r"(?: moi| nous)? (?:un|une) (?:pdf|rapport|dossier complet|dossier documentaire|document complet|"
                              r"guide complet|expose|synthese complete|page interactive|livret)(?: \w+){0,4}? "
                              r"(?:sur|a propos de|au sujet de|concernant) (?P<x>.+)")),
    ("orchestre_etat", full(r"(?:ou en (?:est|sont)|ca avance|ca en est ou|tu en es ou)(?: avec)? (?:ma|mes|la|les|ta|tes|mon|le|ton) "
                            r"(?:taches?|recherches?|dossiers?|pdf|rapports?|documents?|guides?)(?: longues?| de fond| en cours)?|"
                            r"(?:mon|le|ton) (?:dossier|pdf|rapport|document),? (?:ca avance|il en est ou)|"
                            r"(?:ma|la) tache longue,? (?:ca avance|elle en est ou)")),
    ("orchestre_pause", full(rf"{v('mets')} (?:ma|la) (?:tache|recherche)(?: longue)? en pause|pause (?:sur )?(?:ma|la) tache(?: longue)?")),
    ("orchestre_reprendre", full(rf"{v('reprends', 'relance')} (?:ma|la) (?:tache|recherche)(?: longue)?")),
    ("orchestre_annuler", full(r"(?:annule|annuler|arrete|arreter|laisse tomber) (?:ma|la) (?:tache|recherche)(?: longue)?")),
    # le Studio de création (http://127.0.0.1:8190, outil studio_app) : l'ouvrir, choisir un LoRA en cartes, suivre
    ("studio_ouvrir", full(rf"{v('ouvre', 'lance', 'demarre', 'affiche', 'montre')}(?: moi)? (?:le |mon |ton )?studio"
                           r"(?: de creation| video| d'images?| images?)?(?: (?:pour|en) (?:une |la )?(?P<w>video|image|photo))?")),
    ("studio_faire", full(rf"(?:{v('fais', 'fait', 'cree', 'genere', 'realise')}(?: moi| nous)?|je veux|j'aimerais|on fait) "
                          r"(?:une |un )(?P<w>video|image|photo|clip)(?: (?:dans|avec|sur) (?:le |mon |ton )?studio)?|"
                          rf"{v('fais', 'fait', 'cree', 'genere')}(?: moi)? (?:une |un )(?P<w2>video|image|photo|clip) "
                          r"(?P<x>.+?) (?:dans|avec|sur) (?:le |mon |ton )?studio")),
    ("studio_lora", full(r"(?:quel|quels|quelle) loras?(?: (?:je prends|prendre|choisir|on prend|utiliser))?"
                         r"(?: (?:pour|en) (?:la |une |l')?(?P<w>video|image|photo))?|"
                         rf"{v('montre', 'affiche', 'propose', 'liste', 'donne')}(?: moi)? (?:les |des |mes |un |tes )?loras?"
                         r"(?: (?:du studio|disponibles))?(?: (?:pour|en) (?:la |une |l')?(?P<w2>video|image|photo))?|"
                         r"(?:aide moi a |je veux |laisse moi )?choisir (?:un |le )?lora(?: (?:pour|en) (?:la |une |l')?(?P<w3>video|image|photo))?")),
    ("studio_suivi", full(r"(?:(?:montre|affiche)(?: moi)? )?(?:mes|les) generations(?: (?:du|en cours|dans le) ?(?:studio|cours)?)?|"
                          r"(?:ou en (?:est|sont)|ca avance|ca en est ou)(?: (?:ma|mes|la|les) (?:video|image|creation|generation)s?"
                          r"(?: (?:dans|du) (?:le )?studio)?| (?:le |dans le )studio)|(?:et )?(?:ma|la) (?:video|creation|generation) "
                          r"(?:est|sera) (?:elle )?(?:prete|finie)|(?:ma|la) (?:video|creation),? (?:ca avance|elle en est ou)")),
    ("studio_comfy", full(rf"{v('demarre', 'lance', 'allume', 'relance')}(?: moi)? comfy ?ui(?: (?:dans|avec|par) le studio)?")),
    ("projet_versions", full(rf"(?:quelles sont|{v('montre', 'liste', 'donne')}(?: moi)?) les versions(?: du projet)?")),
    # 0.40 : encore plus d'ordres sans modèle
    ("meteo", full(rf"(?:(?:quel temps|quelle meteo)(?: (?:fait il|il fait|fera t il|il fera|va t il faire|on a|on aura|"
                   rf"qu'il fait|qu'il fera|il va faire))?|(?:{v('donne', 'dis', 'montre', 'affiche')}(?: moi)? )?(?:la )?meteo|"
                   r"(?:est ce qu')?il (?:va|risque de) pleuvoir|(?:est ce qu')?il pleut)"
                   r"(?P<q> aujourd'hui| demain| de demain| d'aujourd'hui| du jour| pour demain| ce soir| cet apres midi| ce matin| cette semaine| ce week end)?"
                   r"(?: (?:a|pour|sur|de|du cote de) (?P<ville>[a-z][a-z' ]{1,30}?))?(?P<q2> aujourd'hui| demain| ce soir| cette semaine)?")),
    ("capture", full(rf"(?:{v('fais', 'prends')}(?: moi)? )?une capture(?: d'ecran| de l'ecran)?|capture(?: d'ecran| l'ecran| de l'ecran)|"
                     r"(?:fais |prends )?(?:un |une )?screenshot")),
    ("verrouiller", full(rf"{v('verrouille')}(?: le pc| l'ordinateur| l'ordi| la session| l'ecran| la machine| tout)?")),
    ("veille", full(rf"{v('mets')} (?:le pc|l'ordinateur|l'ordi|la machine|le systeme) en veille|mise en veille(?: du pc| de l'ordinateur)?")),
    ("presse_papiers", full(rf"(?:{v('lis', 'dis')}(?: moi)? (?:ce qu'il y a dans |ce que contient )?le presse papiers?|"
                            r"qu'est ce qu'il y a dans le presse papiers?|(?:que )?contient le presse papiers?|"
                            r"(?:le )?contenu du presse papiers?)")),
    ("recherche_web", full(rf"{v('cherche', 'recherche', 'trouve')}(?: moi)? (?P<x>.+?) sur (?P<s>google|youtube|internet|le web|"
                           r"wikipedia|wiki|amazon|google maps|maps)|(?:fais|lance)(?: moi)? une recherche (?:google |youtube |internet )?"
                           r"(?:sur|de|pour) (?P<x2>.+?)(?: sur (?P<s2>google|youtube|internet|le web))?")),
    ("rappel_heure", full(rf"{v('rappelle')} moi (?:de |d'|qu'|que )?(?P<x>.+?) (?:a|vers|pour) (?P<h>{HEURE})|"
                          rf"{v('rappelle')} moi (?:a|vers) (?P<h2>{HEURE}) (?:de |d'|qu'|que )?(?P<x2>.+)")),
    ("taches_voir", full(rf"(?:quels sont |quelles sont |{v('montre', 'affiche', 'lis', 'donne', 'dis')}(?: moi)? )?(?:la liste de )?"
                         r"mes (?:rappels|taches|choses a faire|minuteurs)(?: en cours| en attente)?|(?:ma|la) liste(?: de taches| de choses a faire)?|"
                         r"qu'est ce que j'ai a faire|j'ai quoi a faire|qu'est ce qu'il me reste a faire|(?:il y a )?quoi a faire")),
    ("agenda_voir", full(r"(?:qu'est ce que j'ai|j'ai quoi|qu'est ce qu'il y a|qu'est ce qui est prevu|quoi) (?:au programme|de prevu|"
                         r"dans (?:mon|l') ?agenda)(?P<q> aujourd'hui| demain| cette semaine)?|"
                         rf"(?:{v('montre', 'affiche', 'lis', 'donne')}(?: moi)? )?(?:mon|l') ?agenda(?P<q2> du jour| d'aujourd'hui| de demain| de la semaine)?|"
                         r"(?:mes|les) rendez vous(?P<q3> d'aujourd'hui| de demain| du jour| de la semaine)?|"
                         r"(?:mon )?programme (?P<q4>du jour|d'aujourd'hui|de demain)")),
    ("machine", full(r"(?:affiche|montre|donne|dis)(?: moi)? (?:la |le |l'|ma |mon |les )?(?:ram|rame|arabe|v ?ram|memoire(?: vive)?|"
                     r"carte graphique|gpu|ressources|utilisation(?: de la (?:ram|memoire|carte graphique))?)"
                     r"(?: (?:et|ou) (?:la |le |l')?(?:ram|v ?ram|memoire(?: vive)?|carte graphique|gpu))?(?: du pc| de l'ordi)?|"
                     r"(?:qu'est ce qui|qui) (?:prend|occupe|utilise|bouffe) (?:la |ma )?(?:ram|v ?ram|memoire|carte graphique)|"
                     r"(?:quel est |c'est quoi |donne moi |montre moi |affiche )?l'?etat (?:du pc|de la machine|de l'ordinateur|de l'ordi|"
                     r"du systeme|de mon pc)|comment va (?:le pc|la machine|l'ordinateur|l'ordi|mon pc)|(?:le pc|la machine|l'ordi) "
                     r"(?:tient le coup|va bien)|(?:etat|sante) (?:du pc|de la machine)")),
    # 0.40 (intégrations, jarvis/alertes.py) : fichier vers le téléphone, mails suivis, seuils d'alerte
    ("integ_telephone", full(rf"{v('envoie', 'transfere', 'balance', 'copie', 'mets', 'met', 'passe')}(?: moi)? (?P<x>.+?) "
                             r"(?:sur|vers|dans|a) (?:mon|le|ton) (?:telephone|tel|portable|smartphone|phone|mobile|iphone|android)")),
    ("integ_mails", full(rf"(?:{v('affiche', 'montre', 'liste', 'donne', 'sors', 'ouvre')}(?: moi)? |quels sont |"
                         r"(?:est ce que )?j'ai (?:des |encore des )?)(?:les |mes |des )?(?:mails?|e mails?|emails?|courriels?|messages?) "
                         r"(?:suivis?|en suivi|etoiles?|marques?)(?: (?:sans reponse|auxquels? je n'ai pas (?:encore )?repondu|"
                         r"en attente|non repondus?|a traiter))?(?:,? (?:et )?(?:propose|suggere|prepare|redige)(?: moi)? "
                         r"(?:des |les |une )?reponses?)?")),
    ("integ_alerte", full(rf"(?:{v('previens', 'alerte', 'avertis', 'signale')}(?: moi)?|(?:ne )?me {v('previens')}(?: plus)?|"
                          r"je veux (?:etre )?(?:prevenu|alerte)|(?:mets|regle|change) (?:une |l'|les )?alertes?) (?P<x>.*"
                          r"(?:%|pour ?cent|claude|forfait|limite|gigas?|\bgo\b|disque|degres|temperature).*)")),
    ("integ_alertes_voir", full(rf"(?:{v('montre', 'affiche', 'donne', 'liste')}(?: moi)? (?:mes |les |tes )alertes|"
                                r"(?:ou en est|ou j'en suis (?:de|sur)|combien (?:il me reste|reste t il) (?:de|sur)) (?:mon |le |ma )?"
                                r"(?:forfait|limite|abonnement|quota)(?: claude)?(?: de la semaine)?|(?:quel est )?(?:mon |l')?usage (?:de )?claude)")),
    # 0.40 (mini-applications, jarvis/applis.py) : créer, installer, ouvrir, lister ses outils ; modifier après « Modifier »
    ("applis_liste", full(rf"(?:quels sont |{v('liste', 'montre', 'affiche', 'donne')}(?: moi)? )?(?:la liste de )?mes "
                          r"(?:outils|applis|applications|mini applis)(?: perso| a moi| maison)?")),
    ("applis_ouvrir", full(rf"{v('ouvre', 'lance', 'demarre', 'affiche')}(?: moi)? (?:mon |l'|le |la |ma )?(?:outil|appli|application) (?P<x>.+)")),
    ("applis_creer", full(rf"(?:{v('cree', 'fais', 'genere', 'construis', 'developpe', 'programme', 'code')}(?: moi| nous)?|je veux|"
                          r"j'aimerais|il me faut|il me faudrait) (?:un |une )(?:petit |nouvel |nouveau )?outil(?P<x> .+)|"
                          rf"{v('cree', 'fais', 'genere', 'construis')}(?: moi| nous)? une (?:petite|mini) appli(?:cation)?(?P<x2> .+)")),
    ("applis_installer", full(rf"{v('installe')}(?: le| la| l'| moi)?(?: le| l')?(?: outil| appli| application)?"
                              r"(?: sur (?:le|mon) (?:pc|bureau|ordinateur|ordi))?")),
    ("applis_modif", full(rf"{v('ajoute', 'enleve', 'retire', 'supprime', 'change', 'modifie', 'rends', 'mets', 'agrandis', 'remplace', 'fais')}"
                          r" .{3,}")),
]
CLOSE = full(rf"{v('ferme', 'quitte')}(?: moi)?(?: (?:les|le|la|mon|ma|mes)\b| l')?\s*(?P<x>[^,]{{2,50}}?)")
SHOW = full(rf"(?:{v('montre', 'affiche')}(?: moi)?|va dans|vas dans|emmene moi dans|{v('ouvre')} moi) (?:le |la |les |l'|mon |ma |mes )?"
            r"(?P<x>(?:dossier|repertoire|fichier)s? (?:de |des |du |d')?[^,]{2,60}?)")
SHOW_DOSSIER = full(rf"(?:{v('montre', 'affiche')}(?: moi)?|va dans|vas dans|emmene moi dans|{v('ouvre')} moi) "
                    r"(?:le |la |les |l'|mon |ma |mes )?(?P<x>[^,]{2,40}?)")
PROC = full(rf"(?:{v('refais', 'relance', 'lance', 'fais', 'execute', 'demarre')} (?:la procedure |la routine |ma procedure )?)?(?P<x>.+)")
OPEN = full(rf"{v('ouvre', 'lance', 'demarre')}(?: moi)?(?: (?:les|le|la|une|un|mon|ma|mes)\b| l')?\s*(?P<x>[^,]+?)")
FIRST_PERSON = re.compile(r"\b(?:je|j'|me|m'|moi|mon|ma|mes)\b")
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]


@dataclass
class Order:
    kind: str
    tool: str = ""                      # "" : réponse sans outil (heure, date)
    args: dict = field(default_factory=dict)
    reply: str = ""                     # ce qui est dit si l'outil réussit
    background: bool = False            # lancé à part : on répond sans attendre la fin (ouverture d'un logiciel)
    verbatim: bool = False              # la réponse de l'outil est dite telle quelle, erreur comprise (projets)
    apres: object = None                # appelé après réussite (usage de la carte, encadré de choix…)
    confirmer: str = ""                 # question posée avant d'agir (mise en veille)
    dire: bool = False                  # dire la première ligne de la réponse de l'outil (encadrés) ; erreur → cerveau


# --------------------------------------------------------------------------- reconnaissance
_apps_cache: dict = {"t": 0.0, "noms": {}}
_last: dict = {"order": None, "t": 0.0}
REPEATABLE = {"volume_haut", "volume_bas", "suivant", "precedent"}


def _known_apps(config: dict, shortcuts=None) -> dict[str, str]:
    """Noms de logiciels sûrs : ceux de config.yaml (applications) et le catalogue du PC (menu Démarrer,
    Bureau, logiciels déjà trouvés). Lu en mémoire, sans jamais attendre."""
    names = {key(k): str(k) for k in (config.get("applications") or {})}
    if shortcuts is None:
        from .tools import system
        try:
            shortcuts = {key(label): label for label, _, _ in system.app_catalog(wait=False).values()}
        except Exception:
            shortcuts = {}
    for k, stem in shortcuts.items():
        names.setdefault(k, stem)
    return names


def _procedures() -> dict[str, dict]:
    try:
        from .tools import savoir
        return {key(p["nom"].replace("_", " ")): p for p in savoir.load() if p.get("nom")}
    except Exception:
        return {}


_GO = r"(?:(?:passe|bascule|rebascule|repasse|mets|met|reste|retourne|reviens|reviens|va|utilise|active|tourne|travaille|fonctionne|je veux|on passe|je veux que tu (?:passes?|restes?))(?: toi| te| moi)?\s+)?"
_MODE_ORDRES = [
    ("ollama", full(_GO + r"(?:en |sur |au |le |la )?(?:mode |modele |model |cerveau |ia )?(?:tout |100 ?% ?|100 pour (?:100|cent) |cent pour cent |purement |entierement |completement |uniquement )?(?:en )?local(?:e|ement)?(?: (?:sur le pc|sur ce pc|uniquement|seulement|sans claude))?")),
    ("mixte", full(_GO + r"(?:en |sur |au |le )?(?:mode |modele )?mixte")),
    ("forfait", full(_GO + r"(?:en |sur |au |le |a )?(?:mode |modele )?(?:claude|clode|claud|forfait|le forfait|cloud|le cloud|en ligne|abonnement)(?: (?:claude|forfait))?")),
]


def mode_order(text: str) -> str | None:
    """Qui réfléchit, dit en peu de mots : « passe en local », « passons local », « reste en local », « mode
    mixte », « reviens sur Claude »… → 'ollama' | 'mixte' | 'forfait' ; « tu es en local ? » → 'etat' ; sinon None.
    Tolérant aux à-peu-près de la transcription : une phrase courte qui parle du mode suffit."""
    f = fold(" ".join(str(text or "").replace("’", "'").split()))
    f = re.sub(r"^(?:(?:hey |ok |dis )?jarvis\b[ ,.!]*)", "", f).strip(" .!,")
    if not f or len(f.split()) > 12:
        return None
    for kind, rule in _MODE_ORDRES:
        if rule.match(f):
            return kind
    if re.search(r"\b(?:pas|plus|jamais|sans) (?:en |le |du )?(?:mode )?local", f):
        return None                                     # « ne passe pas en local » : au cerveau
    local = re.search(r"\b(?:local|locale|localement|ollama|hors ligne|sur (?:le|ce|mon) pc)\b", f)
    claude = re.search(r"\b(?:claude|clode|claud|cloud|clou|forfait|en ligne|abonnement)\b", f)
    mixte = re.search(r"\bmixte?\b", f)
    question = f.endswith("?") or re.match(r"(?:est ce que |es tu |t'es |t es |tu es |tu tournes |tu marches |"
                                           r"tu fonctionnes |tu utilises |on est |c'est quoi )", f)
    if question and not re.search(r"\b(?:bascul|rebascul|passe|passer|repass|met|rest|reviens|reven|retourn|change)", f):
        return "etat" if (local or claude or mixte or re.search(r"\bmode\b|quel (?:modele|cerveau)|sur quoi", f)) else None
    if sum(bool(x) for x in (local, claude, mixte)) != 1:
        return None
    if not re.search(r"\b(?:pass|bascul|repass|rebascul|met|rest|reviens|reven|retourn|va |vas |utilis|activ|tourn|"
                     r"travaill|fonctionn|chang|mode|modele|cerveau|tout|100|cent|purement|uniquement|seulement|"
                     r"je veux|on |allez|go)", f):
        return None
    return "mixte" if mixte else ("ollama" if local else "forfait")


MODULES_VOIX = ("gestes_voix", "composes_voix", "web_voix")             # chacun : match(phrase, phrase repliée, config) -> Order | None
_voix_charges: list | None = None


def _modules_voix() -> list:
    global _voix_charges
    if _voix_charges is None:
        import importlib
        import importlib.util
        _voix_charges = [importlib.import_module(f"{__package__}.{n}") for n in MODULES_VOIX
                         if importlib.util.find_spec(f"{__package__}.{n}")]
    return _voix_charges


def match(text: str, config: dict, shortcuts=None, now=None, carte: bool | None = None) -> Order | None:
    """L'ordre direct reconnu dans cette phrase, ou None (le cerveau s'en chargera).
    carte : consulter la carte du PC (dossiers, applications, fichiers récents, tolérante aux fautes) ; par défaut
    oui, sauf quand les essais fournissent leur propre liste de logiciels (shortcuts)."""
    orig = " ".join(str(text or "").replace("’", "'").split())
    if not orig or len(orig) > 160:
        return None
    # « ouvre mon dossier, mes téléchargements » (19/12 au soir : parti au cerveau, 44 s) → « … dossier téléchargements »
    orig = re.sub(r"\b(dossier|r[ée]pertoire)\s*,\s*(?:(?:mes|mon|ma|les|le|la|l')\s*)?", r"\1 ", orig, flags=re.I)
    f = fold(orig)
    use_carte = (shortcuts is None) if carte is None else carte
    if use_carte:
        order = _choice_order(orig, f)                      # réponse à « lequel ? »
        if order is not None:
            return order
    for mod in _modules_voix():                             # 0.45 : gestes, dictée, fichiers et médias composés
        try:
            order = mod.match(orig, f, config)
        except Exception as e:
            print(f"[direct] {mod.__name__} : {type(e).__name__}: {e}")
            order = None
        if order is not None:
            return order
    for kind, rule in RULES:
        m = rule.match(f)
        if not m:
            continue
        g = {k: orig[m.start(k):m.end(k)].strip(" .!?,") for k, val in m.groupdict().items() if val}
        if kind == "profil":                                # « passe en mode développement » : seulement en local
            from .tools.pc import find_profile
            name = find_profile(config, m.group("x")) if config["cerveau"].get("fournisseur") in ("ollama", "mixte") else None
            if name is None:
                continue                                    # pas un profil (« mode sombre »…) : règles suivantes, puis cerveau
            return Order("profil", "profil_modele", {"action": "changer", "profil": name}, f"Profil {name}.")
        if kind in ("sortie_pc", "sortie_tv"):              # où elle parle : haut-parleurs du PC ou télé
            pc_ = kind == "sortie_pc"
            return Order(kind, "reglages", {"action": "changer", "reglage": "sortie_voix",
                                            "valeur": "haut-parleurs" if pc_ else "tv"},
                         "Je parle maintenant sur les haut-parleurs du PC." if pc_ else "Je parle maintenant sur la télé.")
        if kind.startswith("voix_"):                        # sa voix à elle : volume et vitesse, par crans
            return _voice_order(kind, config)
        if kind == "meteo":                                 # il faut une ville : dite, réglée ou retenue
            order = _meteo_order(g, f)
            if order is None:
                continue
            return order
        if kind == "reprise":                               # seulement s'il y a un travail interrompu à reprendre
            from . import services
            if services.a_reprendre() is None:
                continue
            return Order("reprise", "services", {"action": "reprendre"}, "", verbatim=True)
        if kind.startswith("integ_"):                       # 0.40 : téléphone, mails suivis, seuils d'alerte
            from . import alertes
            order = alertes.ordre_direct(kind, g, orig)
            if order is None:
                continue
            return order
        if kind.startswith("applis_"):                      # 0.40 : mini-applications (« crée-moi un outil… »)
            from . import applis
            order = applis.ordre_direct(kind, g, orig)
            if order is None:
                continue
            return order
        if kind.startswith("orchestre_"):
            order = _orchestre_order(kind, g, orig)
            if order is None:
                continue                                    # aucune tâche longue : règles suivantes, puis cerveau
            return order
        if kind.startswith("projet_"):
            order = _project_order(kind, g, config)
            if order is None:
                continue                                    # pas de projet ouvert ou inconnu : règles suivantes, puis cerveau
            return order
        order = _build(kind, g, f, m, now)
        if order is not None:
            return order
        return None                                         # reconnu mais douteux : au cerveau
    procs = _procedures()
    m = PROC.match(f)
    if m and procs:
        name = key(m.group("x"))
        proc = procs.get(name) or procs.get(re.sub(r"^(?:le|la|l|les|ma|mon|mes) ", "", name))
        if proc is not None:
            if proc.get("parametres"):
                return None                                 # il faut des valeurs : le cerveau les demandera
            return Order("procedure", "refaire", {"nom": proc["nom"]}, f"C'est fait : {proc['nom'].replace('_', ' ')}.")
    m = OPEN.match(f)
    if m:
        wanted = re.sub(r"^(?:(?:le|la|l|mon|ma) )?(?:logiciel|application|appli|programme|jeu)s? (?:de |d )?", "",
                        key(m.group("x")))                  # « lance le logiciel Prisme » → « prisme »
        apps = _known_apps(config, shortcuts)
        if wanted in apps:
            label = orig[m.start("x"):m.end("x")].strip(" .!?,")
            if key(label) != wanted:                        # « le logiciel Prisme » → « Prisme »
                label = apps[wanted][:1].upper() + apps[wanted][1:]
            return Order("ouvrir", "ouvrir_application", {"nom": apps[wanted]}, f"J'ouvre {label}.", background=True)
        if use_carte:                                       # carte du PC : dossiers, applications, fichiers, au son près
            before = f[:m.start("x")]
            order = _carte_resolve(orig[m.start("x"):m.end("x")], "ouvrir",
                                   lancer=bool(re.search(r"\b(?:lance|lancer|demarre|demarrer)\b", before)),
                                   indefini=bool(re.search(r"\b(?:une?|des)\s*$", before)))
            if order is not None:
                return order
        if len(wanted.split()) <= 4:                        # nom écorché par la reconnaissance vocale : le plus ressemblant
            from .tools import system
            squashed = {system.squash(k): v for k, v in apps.items()}
            hit, score = system.match_app(wanted, squashed, cutoff=0.84)
            if hit:                                         # elle dit le nom compris : il entend si c'est le bon
                return Order("ouvrir", "ouvrir_application", {"nom": squashed[hit]}, f"J'ouvre {squashed[hit]}.",
                             background=True)
    if use_carte:
        m = SHOW.match(f)                                   # « montre-moi le dossier X », « va dans le dossier X »
        if m:
            order = _carte_resolve(orig[m.start("x"):m.end("x")], "ouvrir")
            if order is not None:
                return order
        m = SHOW_DOSSIER.match(f)                           # « montre-moi mes documents », « va dans téléchargement »
        if m:
            order = _carte_resolve(orig[m.start("x"):m.end("x")], "ouvrir")
            if order is not None and order.tool == "ouvrir_fichier" and os.path.isdir(str(order.args.get("chemin", ""))):
                return order
        m = CLOSE.match(f)                                  # « ferme Word », « ferme le dossier Téléchargements »
        if m and key(m.group("x")) not in NE_PAS_FERMER:
            order = _carte_resolve(orig[m.start("x"):m.end("x")], "fermer")
            if order is not None:
                return order
    return None


TETE_SURS = {"ouvrir", "machine", "gros_dossiers", "gros_fichiers", "heure", "date", "meteo", "calcul", "volume_haut",
             "volume_bas", "pause", "suivant", "precedent", "studio_ouvrir", "studio_suivi"}


BAVARDAGE = set("je j'ai tu toi moi il elle on nous vous ils ca c'est deja meme parce alors bon euh ben bah "
                "donc mais puis apres enfin genre quoi voila tiens attends regarde ecoute ah oh hein".split())
# pas « la » (article), ni « et », « pour », « de » : « ouvre Word et Excel », « le navigateur de la maison »


def match_tete(text: str, config: dict, shortcuts=None, now=None) -> Order | None:
    """0.44 : l'ordre reconnu en TÊTE de phrase quand la suite est du bavardage de la pièce collé par la
    transcription (vu le 20/12 : « ouvre mes téléchargements déjà tout ce que je crée dans mes projets… »).
    Phrase entière d'abord ; sinon les débuts de phrase, du plus long au plus court (2 mots au moins), et seulement
    pour des ordres sans risque (ouvrir, afficher, heure, volume…)."""
    order = match(text, config, shortcuts, now)
    if order is not None:
        return order
    words = " ".join(str(text or "").replace("’", "'").split()).split(" ")
    if len(words) < 4:
        return None
    for k in range(min(len(words) - 1, 9), 1, -1):
        nxt = fold(words[k]).strip(" ,;:.")
        if not (words[k - 1].endswith((",", ";", ":")) or nxt in BAVARDAGE):
            continue                                    # « ouvre le navigateur habituel… » : la suite fait partie de l'ordre
        head = " ".join(words[:k]).rstrip(" ,;:")
        o = match(head, config, shortcuts, now)
        if o is not None and o.kind in TETE_SURS:
            print(f"[direct] ordre pris en tête de phrase : « {head} » (suite ignorée : « {' '.join(words[k:])[:80]} »)")
            return o
    return None


NE_PAS_FERMER = {"projet", "le projet", "programme", "logiciel", "fenetre", "la fenetre", "porte", "session", "tout",
                 "ta gueule", "la", "toi"}


def _carte_order(e: dict, action: str = "ouvrir", learn: str = "") -> Order | None:
    from . import carte_pc
    if action == "fermer" and e["genre"] == "fichier":
        return None
    tool, args = carte_pc.commande(e, action)

    def after() -> None:
        carte_pc.noter_usage(e["chemin"])
        if learn:                                           # « lequel ? » → réponse retenue comme surnom
            carte_pc.apprendre_alias(learn, e["chemin"], e["genre"])
            carte_pc.vider_choix()
    verb = "J'ouvre" if action == "ouvrir" else "Je ferme"
    return Order("ouvrir" if action == "ouvrir" else "fermer", tool, args, f"{verb} {e['nom']}.",
                 background=e["genre"] == "app" and action == "ouvrir", apres=after)


def _carte_resolve(said: str, action: str, lancer: bool = False, indefini: bool = False) -> Order | None:
    """Un candidat clair : l'ordre ; plusieurs proches : « lequel ? » et l'encadré de choix ; sinon None."""
    from . import carte_pc
    said = said.strip(" .!?,")
    genre = carte_pc.genre_demande(said)
    if not said or len(said.split()) > 6:
        return None
    r = carte_pc.resoudre(said, genre, prefere="" if genre else "app")
    items = r["items"]
    if not genre:                                           # « lance la musique », « ouvre une image » : pas un dossier
        if lancer or indefini:
            items = [e for e in items if e["genre"] == "app"]
    if not items:
        return None
    if r["etat"] == "un" or len(items) == 1:
        if r["etat"] != "un" and r["scores"][0] < carte_pc.AGIR:
            return None
        return _carte_order(items[0], action)
    if action == "fermer":
        return None
    return Order("choix", reply=carte_pc.question(items),
                 apres=lambda: carte_pc.proposer(items, carte_pc.normaliser(said), action))


def _choice_order(orig: str, f: str) -> Order | None:
    from . import carte_pc
    if not carte_pc.choix_actif() or len(f.split()) > 7:
        return None
    if re.fullmatch(r"\W*(?:non,? )?(?:aucun|aucune|ni l'un ni l'autre|aucun des deux|laisse tomber|annule|non merci|rien|"
                    r"aucun d'eux|c'est pas ca)\W*", f):
        return Order("choix_annule", reply="D'accord.", apres=carte_pc.vider_choix)
    e = carte_pc.choisir(orig)
    if e is None:
        return None
    return _carte_order(e, carte_pc.choix["action"], learn=carte_pc.choix["texte"] or "-")


def _meteo_order(g: dict, f: str) -> Order | None:
    from .tools.encadres import ville_par_defaut
    ville = (g.get("ville") or "").strip()
    if ville and fold(ville) in ("la semaine", "ce week end", "demain", "aujourd'hui"):
        ville = ""
    ville = ville or ville_par_defaut()
    if not ville:
        return None                                         # sans ville : le cerveau la demandera
    q = fold(g.get("q") or g.get("q2") or "")
    quand = "demain" if "demain" in q else "semaine" if ("semaine" in q or "week" in q) else "aujourd'hui"
    return Order("meteo", "encadre_meteo", {"ville": ville, "quand": quand}, "", dire=True)


def _project_order(kind: str, g: dict, config: dict) -> Order | None:
    """Ordres sur les projets. reply='' : la réponse de l'outil est dite telle quelle (première ligne)."""
    from . import projets
    if not (config.get("projets") or {}).get("actif", True):
        return None
    action = kind[len("projet_"):]
    if action == "liste":
        return Order(kind, "projet", {"action": "liste"}, "", verbatim=True) if projets.listing() else None
    if action == "ouvrir":
        project = projets.find(g.get("x", ""))
        if project is None:
            return None
        return Order(kind, "projet", {"action": "ouvrir", "nom": project["nom"]}, "", verbatim=True)
    if action == "editeur":
        project = projets.find(g["x"]) if g.get("x") else projets.current(config)
        if project is None:
            return None
        return Order(kind, "projet", {"action": "editeur", "nom": project["nom"], "texte": g.get("e", "vs code")}, "",
                     verbatim=True)
    if projets.current(config, alive=action in ("lancer", "arreter", "tester", "annuler")) is None:
        return None
    return Order(kind, "projet", {"action": action}, "", verbatim=True)


def _voice_order(kind: str, config: dict) -> Order | None:
    voix = config.get("voix") or {}
    try:
        if kind in ("voix_fort", "voix_bas"):
            now_ = int(float(voix.get("volume", 100)))
            new = max(10, min(100, now_ + (20 if kind == "voix_fort" else -20)))
            if new == now_:
                return Order(kind, reply="Je suis déjà au maximum." if kind == "voix_fort" else "Je suis déjà au plus bas.")
            return Order(kind, "reglages", {"action": "changer", "reglage": "volume_voix", "valeur": str(new)},
                         "Je parle plus fort." if kind == "voix_fort" else "Je parle moins fort.")
        now_ = int(float(str(voix.get("tts_vitesse", "+0%")).replace("%", "").replace("+", "") or 0))
        new = max(-30, min(50, now_ + (12 if kind == "voix_vite" else -12)))
        if new == now_:
            return Order(kind, reply="Je ne peux pas aller plus vite." if kind == "voix_vite" else "Je ne peux pas aller plus lentement.")
        return Order(kind, "reglages", {"action": "changer", "reglage": "vitesse_voix", "valeur": str(new)},
                     "Je parle plus vite." if kind == "voix_vite" else "Je parle plus lentement.")
    except (TypeError, ValueError):
        return None


def _build(kind: str, g: dict, f: str, m, now) -> Order | None:
    if kind == "profil":
        return None                                         # traité dans match() : il faut la configuration
    if kind == "ressources_etat":
        return Order(kind, "ressources", {"action": "etat"}, "", verbatim=True)
    if kind == "ressources_liberer":
        return Order(kind, "ressources", {"action": "liberer"}, "", verbatim=True)
    if kind == "services_etat":
        return Order(kind, "services", {"action": "etat"}, "", verbatim=True)
    if kind == "services_relancer":
        return Order(kind, "services", {"action": "relancer"}, "", verbatim=True)
    if kind in ("maj_faire", "maj_etat"):
        return Order(kind, "services", {"action": "mettre_a_jour" if kind == "maj_faire" else "version"}, "", verbatim=True)
    if kind in ("demarrage_oui", "demarrage_non"):
        return Order(kind, "services", {"action": "demarrage_windows", "actif": kind == "demarrage_oui"}, "", verbatim=True)
    if kind in ("muet_oui", "muet_non"):
        return Order(kind, "reglages", {"action": "changer", "reglage": "muet",
                                        "valeur": "oui" if kind == "muet_oui" else "non"}, "", verbatim=True)
    if kind.startswith("studio_"):
        return _studio_order(kind, g)
    if kind == "machine_ram":
        return Order("machine", "encadre_machine", {}, "")
    if kind == "calcul":
        def val(x: str):
            x = x.strip().replace(" ", "").replace(",", ".")
            try:
                return float(x)
            except ValueError:
                return number(fold(x))
        a, b, op = val(g.get("a", "")), val(g.get("b", "")), fold(g.get("op", ""))
        if a is None or b is None:
            return None
        if op in ("fois", "x", "multiplie par"):
            r = a * b
        elif op in ("plus", "+"):
            r = a + b
        elif op in ("moins", "-"):
            r = a - b
        elif b:
            r = a / b
        else:
            return None
        txt = (f"{r:.0f}" if abs(r - round(r)) < 1e-9 else f"{r:.4g}".replace(".", ",")).replace("-", "moins ")
        return Order(kind, reply=f"Ça fait {txt}.")
    if kind == "gros_dossiers":
        n = number(fold(g.get("n", ""))) if g.get("n") else 5
        if n is None or not 1 <= n <= 25:
            return None
        return Order(kind, "plus_gros_dossiers", {"nombre": n}, "", verbatim=True)
    if kind == "gros_fichiers":
        n = number(fold(g.get("n", ""))) if g.get("n") else 5
        if n is None or not 1 <= n <= 25:
            return None
        return Order(kind, "plus_gros_fichiers", {"nombre": n}, "", verbatim=True)
    if kind == "capture":
        return Order(kind, "capture_ecran", {"enregistrer": True}, "Capture d'écran enregistrée dans Images.")
    if kind == "verrouiller":
        return Order(kind, "alimentation", {"action": "verrouiller"}, "Je verrouille.")
    if kind == "veille":
        return Order(kind, "alimentation", {"action": "veille"}, "Je mets le PC en veille.",
                     confirmer="Je mets le PC en veille ?")
    if kind == "presse_papiers":
        return Order(kind, "presse_papiers", {"action": "lire"}, "")
    if kind == "recherche_web":
        x = g.get("x") or g.get("x2") or ""
        site = fold(g.get("s") or g.get("s2") or "google")
        site = {"internet": "google", "le web": "google", "wiki": "wikipedia", "google maps": "maps"}.get(site, site)
        if not x or len(x) > 100:
            return None
        # 0.45 : il veut la réponse, pas une page à lire (web_voix) ; des images, elles, se regardent
        if site == "google" and not re.match(r"(?:une? |des |les? )?(?:images?|photos?|logos?|fonds? d'ecran)\b", fold(x)):
            return None
        noms = {"google": "Google", "youtube": "YouTube", "wikipedia": "Wikipédia", "amazon": "Amazon", "maps": "Google Maps"}
        return Order(kind, "recherche_navigateur", {"requete": x, "site": site}, f"Je cherche « {x} » sur {noms.get(site, site)}.")
    if kind == "rappel_heure":
        x = g.get("x") or g.get("x2") or ""
        when = heure_texte(fold(g.get("h") or g.get("h2") or ""), now)
        if not x or when is None or len(x) > 100 or FIRST_PERSON.search(fold(x)) or re.search(r"\bdemain\b", f):
            return None                                     # message à reformuler, ou un autre jour : au cerveau
        h, mn = when
        return Order(kind, "rappel", {"heure": f"{h:02d}:{mn:02d}", "message": f"Rappel : {x}."},
                     f"Je te le rappelle à {h} h {mn:02d}.")
    if kind == "taches_voir":
        return Order(kind, "encadre_taches", {}, "", dire=True)
    if kind == "agenda_voir":
        q = fold(g.get("q") or g.get("q2") or g.get("q3") or g.get("q4") or "")
        quand = "demain" if "demain" in q else "semaine" if "semaine" in q else "aujourd'hui"
        return Order(kind, "encadre_agenda", {"quand": quand}, "", dire=True)
    if kind == "machine":
        return Order(kind, "encadre_machine", {}, "", dire=True)
    if kind == "gros_installer":
        return Order(kind, "profil_modele", {"action": "installer_gros"}, "", verbatim=True)
    if kind in ("style_long", "style_bref"):
        return Order(kind, "reglages", {"action": "changer", "reglage": "reponses",
                                        "valeur": "conversation" if kind == "style_long" else "bref"}, "", verbatim=True)
    if kind == "volume_haut":
        return Order(kind, "volume", {"action": "monter"}, "Volume monté.")
    if kind == "volume_bas":
        return Order(kind, "volume", {"action": "baisser"}, "Volume baissé.")
    if kind == "volume_niveau":
        n = number(fold(g.get("n", "")))
        if n is None or not 0 <= n <= 100:
            return None
        return Order(kind, "volume", {"action": "niveau", "niveau": n}, f"Volume à {n} %.")
    if kind == "muet":
        return Order(kind, "volume", {"action": "muet"}, "Sourdine.")
    if kind == "pause":
        return Order(kind, "media", {"action": "lecture_pause"}, "Pause.")
    if kind == "stop":
        return Order(kind, "media", {"action": "stop"}, "Musique arrêtée.")
    if kind in ("suivant", "precedent"):
        return Order(kind, "media", {"action": kind}, "Suivant." if kind == "suivant" else "Précédent.")
    if kind == "heure":
        t = now or time.localtime()
        return Order(kind, reply=f"Il est {t.tm_hour} h {t.tm_min:02d}." if t.tm_min else f"Il est {t.tm_hour} heures.")
    if kind == "date":
        t = now or time.localtime()
        day = "1er" if t.tm_mday == 1 else str(t.tm_mday)
        return Order(kind, reply=f"Nous sommes le {JOURS[t.tm_wday]} {day} {MOIS[t.tm_mon - 1]}.")
    if kind == "minuteur":
        d = g.get("d") or g.get("d2") or g.get("d3") or ""
        total = seconds(fold(d))
        if not total or total > 24 * 3600:
            return None
        what = g.get("m") or g.get("m2") or g.get("m3") or ""
        if what and (len(what) > 80 or FIRST_PERSON.search(fold(what))):
            return None                                     # message à reformuler : le cerveau le fera mieux
        message = f"Le minuteur de {_say_duration(total)} est terminé" + (f" : {what}." if what else ".")
        return Order(kind, "minuteur", {"secondes": total, "message": message},
                     f"Minuteur de {_say_duration(total)} lancé.")
    if kind == "retenir":
        x = g.get("x") or g.get("x2") or ""
        if not x or FIRST_PERSON.search(fold(x)) or len(x) > 140:
            return None                                     # « je », « mon »… : à reformuler par le cerveau
        return Order(kind, "memoriser", {"information": x[0].upper() + x[1:]}, "C'est noté.")
    if kind == "tache":
        x = g.get("x", "")
        if not x or len(x) > 100 or re.search(r"\b(?:et|puis)\b", fold(x)):
            return None
        return Order(kind, "taches", {"action": "ajouter", "texte": x}, "Ajouté à ta liste.")
    if kind == "encore":
        last = _last["order"]
        if last is None or last.kind not in REPEATABLE or time.time() - _last["t"] > 90:
            return None
        return Order(last.kind, last.tool, dict(last.args), last.reply)
    return None


def heure_texte(text: str, now=None) -> tuple[int, int] | None:
    """« 15 h 30 », « 3 heures et quart », « midi » → (heure, minute) ; une heure ≤ 12 déjà passée devient
    celle de l'après-midi (« à 3 heures » dit à 14 h : 15 h)."""
    text = " ".join(text.split())
    if text in ("midi", "minuit"):
        return (12, 0) if text == "midi" else (0, 0)
    m = re.fullmatch(rf"(\d{{1,2}}|{NUM}) ?(?:h|heures?)(?: ?(\d{{2}}|{NUM}|et quart|et demie?|moins le quart))?", text)
    if not m:
        return None
    h = number(m.group(1))
    rest = m.group(2) or ""
    mn = {"et quart": 15, "et demi": 30, "et demie": 30, "moins le quart": -15}.get(rest)
    if mn is None:
        mn = number(rest) if rest else 0
    if h is None or mn is None or not 0 <= h <= 23 or not -15 <= mn <= 59:
        return None
    if mn < 0:
        h, mn = (h - 1) % 24, 60 + mn
    t = now or time.localtime()
    if h < 12 and (h, mn) <= (t.tm_hour, t.tm_min) and (h + 12, mn) > (t.tm_hour, t.tm_min):
        h += 12
    return h, mn


def _want(g: dict) -> str:
    w = fold(g.get("w") or g.get("w2") or g.get("w3") or "")
    return {"video": "video", "clip": "video", "image": "image", "photo": "image"}.get(w, "")


def _studio_order(kind: str, g: dict) -> Order | None:
    """Le Studio de création : seulement s'il est installé (sinon la phrase va au cerveau, comme avant)."""
    from .tools import comfystudio
    if not (comfystudio._dossier() / "server.py").is_file() and comfystudio.joignable(1.0) is None:
        return None
    if kind == "studio_lora":
        return Order(kind, "studio_app", {"action": "choisir_lora", "want": _want(g)}, "", verbatim=True)
    if kind == "studio_suivi":
        return Order(kind, "studio_app", {"action": "suivi"}, "", verbatim=True)
    if kind == "studio_comfy":
        return Order(kind, "studio_app", {"action": "demarrer_comfy"}, "", verbatim=True)
    return Order(kind, "studio_app", {"action": "ouvrir", "want": _want(g), "prompt": re.sub(r"^(?:de |d')", "", g.get("x", ""))},
                 "", verbatim=True)


def _orchestre_order(kind: str, g: dict, orig: str) -> Order | None:
    """Tâches longues (0.40) : le suivi seulement s'il y a une tâche ; le lancement avec la phrase entière."""
    from . import orchestre
    if kind == "orchestre_lancer":
        sujet = re.split(r",| avec | et (?:un|une|des) | en (?:\d+|deux|trois|quatre|cinq) pages", g.get("x", ""))[0]
        if len(sujet.split()) < 2:
            return None
        return Order(kind, "lancer_tache_longue", {"sujet": sujet.strip(), "demande": orig},
                     f"C'est parti, je prépare le dossier sur {sujet.strip()}. Je te préviens quand c'est prêt.")
    data = orchestre.load()
    if not data["taches"] or (kind != "orchestre_etat" and orchestre._find(data) is None):
        return None
    action = {"orchestre_etat": "etat", "orchestre_pause": "pause", "orchestre_reprendre": "reprendre",
              "orchestre_annuler": "annuler"}[kind]
    return Order(kind, "tache_longue", {"action": action}, "", verbatim=True)


def _say_duration(total: int) -> str:
    h, rest = divmod(total, 3600)
    mn, s = divmod(rest, 60)
    parts = []
    if h:
        parts.append(f"{h} heure" + ("s" if h > 1 else ""))
    if mn:
        parts.append(f"{mn} minute" + ("s" if mn > 1 else ""))
    if s:
        parts.append(f"{s} seconde" + ("s" if s > 1 else ""))
    return " et ".join(parts) if len(parts) <= 2 else f"{parts[0]}, {parts[1]} et {parts[2]}"


# --------------------------------------------------------------------------- exécution
def _after(order: Order) -> None:
    if callable(order.apres):
        try:
            order.apres()
        except Exception as e:
            print(f"[direct] après {order.kind} : {type(e).__name__}: {e}")


def run(order: Order, execute, wait: float = 1.0) -> str | None:
    """Exécute l'ordre. Renvoie la phrase à dire, ou None si l'outil a échoué (le cerveau prend la suite)."""
    if order.confirmer:                                     # sauf si l'outil pose déjà la question (réglage)
        from .tools.registry import runtime
        if not (runtime.config.get("securite") or {}).get("confirmations", False):
            try:
                ok = runtime.confirm(order.confirmer)
            except Exception:
                ok = False
            if not ok:
                return "D'accord, je ne fais rien."
    if not order.tool:
        result = ""
    elif order.background:
        box: dict = {}
        worker = threading.Thread(target=lambda: box.setdefault("r", execute(order.tool, order.args)), daemon=True)
        worker.start()
        worker.join(wait)
        result = box.get("r", "")                           # encore en cours (vérification de la fenêtre) : lancé
    else:
        result = execute(order.tool, order.args)
    text = result.get("text", "") if isinstance(result, dict) else str(result or "")
    if order.verbatim:                                      # sans la sortie brute des commandes, gardée dans le projet
        said = re.split(r"\n(?:Commande|Sortie) :|\n\[détail\]", text, maxsplit=1)[0].strip()
        if not text.startswith("ERREUR"):
            _after(order)
        return re.sub(r"^ERREUR : ", "", said)[:600] or "C'est fait."
    if text.startswith("ERREUR"):
        return None
    if order.kind == "presse_papiers":
        _after(order)
        return ("Dans le presse-papiers : " + " ".join(text.split())[:300]) if text and text != "(presse-papiers vide)" \
            else "Le presse-papiers est vide."
    if order.dire:
        _after(order)
        return text.split("\n[détail]")[0].strip()[:600] or "C'est fait."
    if text.startswith("Action annulée"):
        return "D'accord, j'annule."
    if order.kind == "procedure" and not text.startswith("Procédure"):
        return text[:200] or order.reply
    _last.update(order=order, t=time.time())
    _after(order)
    return order.reply or "C'est fait."
