"""À qui parle-t-il ? (0.45) Règles de la conversation ouverte, sans micro ni modèle : tout s'essaie à la main.

voice.adressee compte des points (0.40) ; ce module l'encadre :
  1. ce qui est dit à quelqu'un d'autre (prénom de voix.noms_tiers, proche interpellé, vie de la maison) est refusé ;
  2. un ordre direct reconnu (heure, volume, capture…) est accepté ;
  3. les verbes et demandes que le comptage ne connaît pas sont acceptés ;
  4. juste après sa réponse, une suite elliptique (« et à Paris ? », « la deuxième », « plus court ») est acceptée.
Dans le doute on se tait : « Jarvis, … » marche toujours. On y trouve aussi les oui / non naturels et la mise en veille.
"""
from __future__ import annotations

import re


def _p(text: str) -> str:
    from .voice import _plain
    return " ".join(_plain(text).replace("-", " ").split())


# --------------------------------------------------------------------------- ce qui n'est pas pour elle
# vie de la maison : un ordre donné à un enfant, une question entre adultes
_MAISON = re.compile(
    r"\b(?:manteau|blouson|chaussures?|chaussettes?|chaussons?|pyjama|doudou|tetine|biberon|cartable|trottinette|gouter|"
    r"assiette|fourchette|cuillere|bisous?|pipi|caca|canape|devoirs|les cles|mes cles|tes cles|les dents|les mains|la main|ma main|la viande|la table|"
    r"le sel|le poivre|le pain|l'eau|a table|a manger|le bain|la douche|le pot|au lit|dans le lit|la vaisselle|le linge|"
    r"la porte|le frigo|le robinet|la poubelle|la balle|le ballon|mon frere|ma soeur|ton frere|ta soeur|te coucher|"
    r"te laver|t'habiller)\b")
# … sauf si la phrase demande quand même quelque chose à un assistant
_NUMERIQUE = re.compile(
    r"\b(?:cherche|recherche|trouve|rappelle|rappel|minuteur|note|ajoute|liste|recette|combien|calcule|envoie|ecris|redige|"
    r"mail|message|appelle|traduis|internet|google|youtube|photos?|video|fichier|dossier|programme|previens|commande|"
    r"image|dessine|cree|genere|retiens|lumiere)\b")
# « mets ton manteau », « range ta chambre » : ton / ta / tes = une personne, sauf ce qui est à elle
_A_ELLE = (r"voix|reponses?|volume|memoire|modele|mode|avis|travail|liste|idees?|recherches?|outils?|parametres?|reglages?|"
           r"vitesse|studio|plan|nom|age|reglage|opinion|conseils?|proposition|debit|style|phrases?|explications?|bulle|fenetre|version|taches?|historique|sources?")
_TON = re.compile(rf"\b(?:ton|ta|tes) (?!(?:{_A_ELLE})\b)[a-z]")
_REFLECHI = re.compile(r"^(?:\w+ ){0,2}?(?!souviens|tais|occupe|rappelle|mets|connecte|arrete)([a-z]{4,}) toi\b")
# téléphone, plans à plusieurs, vie du corps : « allô ? oui », « je te rappelle », « on y va ? », « tu viens manger ? »
_ENTRE_NOUS = re.compile(
    r"^(?:(?:oui|ouais|non|bon|ok|mais|et|ah|allez|hein)\b[ ,]*)*(?:allo\b|je (?:te|vous) rappelle\b|j'arrive[ .!]*$|qui (?:veut|vient|a (?:pris|mange|fini))\b|"
    r"a (?:demain|table|toute|lundi|plus)[ .!]*$|c'est a (?:qui|moi|toi|lui|nous) (?:le |de |!|$)|"
    r"(?:si )?on (?:mange|part|rentre|sort|joue|y va|y allait|allait|va (?:au|a|chez|dehors|manger)|regarde un (?:dessin|film))\b|"
    r"(?:tu|vous) (?:viens|venez|rentres|manges|dors|pleures|cries|boudes|rigoles|joues|descends|montes|grandis|tombes|m'aides a (?:mettre|porter|ranger))\b(?! (?:la|le) (?:son|volume))|"
    r"(?:t'es|tu es|tu vas|t'etais|tu etais) (?:ou|pret|prete|malade|fatiguee?|en retard)\b|"
    r"arretez? de (?:crier|pleurer|courir|taper|sauter|bouger|hurler|pousser|gigoter|te battre|vous battre|faire (?:le|la|des))\b)|"
    r"\b(?:mon|ma) (?:cheri|cherie|coeur|puce|amour|grand|grande|belle|bebe|poussin|loulou)\b")
_POUR_QUI = re.compile(r"\b(?:pour|à|a|de|d'|du|chez|avec|par|au nom de) ?(?:(?:[Mm]onsieur|[Mm]adame|[Mm]ademoiselle)\s+[A-ZÀ-Ý][\w'-]+|"
                       r"les enfants)")
_REDIGER = set("envoie ecris redige prepare reponds rappelle ajoute note cree cherche trouve appelle programme planifie mets "
               "previens reserve commande".split())
_APPEL = re.compile(r",\s*(?!Jarvis\b)[A-ZÀ-Ý][a-zà-ÿ]{2,}\s*[.!?]*$")        # « on y va, Hugo ? »

# --------------------------------------------------------------------------- demandes que le comptage ignore
_DEBUT = re.compile(r"^(?:(?:bon|alors|et|ok|euh|ah|eh|ben|bah|oui|non|mais|allez|puis|ensuite|maintenant|stp|s'il te plait|"
                    r"du coup|en fait|attends|tiens|merci|d'accord)\b[ ,.!]*)+")
VERBES = set("valide consulte retiens memorise detaille developpe precise reformule synthetise redige prepare reserve "
             "commande organise trie classe mute verrouille defile dicte planifie agrandis reduis minimise maximise "
             "deverrouille simplifie raccourcis rallonge resume epelle convertis visite".split())
_DEMANDES = re.compile(
    r"^(?:appuie sur .+|va (?:sur|dans (?:mes|mon|ma|le dossier|les parametres|les reglages)) .+"
    r"|(?:regarde|vois|verifie|consulte|lis|ecoute) (?:mes|mon|ma|la meteo|l'agenda|le calendrier|sur (?:internet|google|youtube|le web)|"
    r"dans (?:mes|mon)|de la musique|la musique|la radio|du |les (?:mails|messages|infos)).*"
    r"|je cherche (?:un|une|des|le|la|les|l'|comment|quel|quelle) ?.+"
    r"|je (?:veux|voudrais) (?:aller sur|ecouter|ouvrir|savoir|envoyer|ecrire|lancer|trouver|acheter|reserver|chercher|creer|"
    r"generer|installer|imprimer) .+"
    r"|(?:je (?:veux|voudrais)|il me faut|il me faudrait) (?:une? |le |la |des )(?:video|images?|photos?|pdf|rapport|resume|recettes?|tableau|liste).*"
    r"|(?:n'oublie pas|souviens toi|retiens|memorise|note) (?:que |qu'|ca\b|bien ).*"
    r"|(?:descends|remonte|defile|reviens|monte)(?: (?:un peu|encore|plus|plus bas|plus haut|en haut|en bas|en arriere|au debut|"
    r"a la fin|tout en (?:haut|bas)|vers le (?:haut|bas)|la page|de la page))+"
    r"|(?:mes|mon|les|le|la|un|une|prochain|prochaine|derniers?|dernieres?)? ?(?:prochains? |derniers? |nouveaux? )?(?:mails?|e mails?|messages|agenda|"
    r"rendez vous(?: ?,? c'est quand)?|calendrier|meteo(?: (?:de demain|du jour|du week end|de la semaine|de ce soir))?|resultats? (?:du|de la|des|de) .+|numero (?:du|de la|de l'|de) .+|horaires (?:du|de la|de|des) .+|"
    r"itineraire (?:pour|vers|jusqu'a) .+|definition (?:de|du) .+|prix (?:du|de la|de|des) .+|recette (?:du|de la|de|des) .+|"
    r"actualites?(?: du jour)?|infos? du jour)"
    r"|(?:page|chanson|piste|video|onglet) (?:suivante?|precedente?)|tu (?:me )?l'?(?:les )?(?:envoies|ouvres|ecris|ajoutes|notes|imprimes|copies|enregistres|ranges) .+"
    r"|luminosite (?:a|au) .+|retour(?: en arriere| a l'accueil)?|nouvel onglet|clic droit|double clic|plein ecran"
    r"|on en etait ou|c'etait quoi .+|c'est quoi (?:deja |le |la |l'|les |un |une |des ).+"
    r")[ .!?]*$")

# vraie question de connaissance ou de machine, assez longue et sans personne dedans : « quelle est la marée à Granville ? »
_SAVOIR = re.compile(r"^(?:combien|quel|quelle|quels|quelles|qui est|c'est quoi|ou se trouve|quand (?:est|a|commence|finit))\b(?!.*\b(?:on|nous|"
                     r"vous|tu|ton|ta|tes|votre|vos|il est ou|papa|maman)\b).*\?")

# --------------------------------------------------------------------------- suite elliptique de l'échange
_JOUR = (r"(?:demain|apres demain|hier|aujourd'hui|ce (?:soir|matin|week end|midi)|cet apres midi|cette (?:semaine|nuit)|"
         r"lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|la semaine prochaine|le week end)(?: (?:soir|matin|midi|prochain|apres midi))?")
_RANG = (r"(?:premiere?|deuxieme|seconde?|troisieme|quatrieme|cinquieme|sixieme|derniere?|suivante?|precedente?|autre|meme)s?")
_FORT = re.compile(                         # suites sans ambiguïté : tant que la conversation est ouverte
    rf"^(?:(?:et|ou|mais|non|oui|plutot|alors|euh|bon) ?,? ?)*(?:(?:et |pour |plutot )?{_JOUR}"
    rf"|(?:le|la|les|l') ?{_RANG}(?: (?:video|lien|resultat|image|photo|dossier|fichier|ligne|option|choix|page))?"
    r"|(?:pas )?(?:celui|celle|ceux|celles) ?(?:la|ci|d'avant|d'apres|du (?:haut|bas|milieu)|de (?:gauche|droite))"
    r"|(?:un peu |encore )?(?:plus|moins) (?:court|long|simple|simplement|precis|precisement|detaille|de details?|clair|vite|lentement|"
    r"fort|bas|haut|grand|petit)"
    r"|en (?:francais|anglais|espagnol|allemand|italien|plus court|deux mots|une phrase|resume|detail)"
    r"|(?:dans|a) (?:\d+|une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|midi|minuit|vingt|trente|quinze)(?: (?:heures?|minutes?|h))?(?: \w+)?"
    r")[ .!?]*$")
# « à Paris », « et à Marseille ? », « plutôt pour Lyon et samedi » : préposition + nom propre (majuscule de la transcription)
_LIEU = re.compile(r"^(?:(?:[Ee]t|[Oo]u|[Nn]on|[Mm]ais|[Pp]lut[oô]t|[Oo]ui)\b[ ,]*)*(?:[ÀAàa]|[Ee]n|[Pp]our|[Cc]hez|[Vv]ers|[Aa]vec) "
                   r"(?!Table|Toi|Moi)[A-ZÀ-Ý][\w'-]+(?: [\w'-]+){0,3}[ .!?]*$")
_FAIBLE = re.compile(                       # réactions courtes : seulement dans la foulée
    r"^(?:(?:et|mais|ah|bon|ok) ?,? ?)*(?:trop (?:cher|long|court|tard|tot|loin|petit|grand|complique|vague)|interessant|pas mal|"
    r"pourquoi(?: pas)?|comment(?: ca)?|combien|quand|lequel|laquelle|lesquels|c'est a dire|et apres|et ensuite|quoi d'autre|"
    r"autre chose|rien d'autre|une? autre|encore une?|continue|la suite|"
    r"(?:le|la|les) (?:dossier|fichier|photo|image|video|page|lien)s? \w+(?: \w+)?)[ .!?]*$")
MOTS_SEULS = set("developpe detaille precise reformule copie colle valide enregistre annule traduis resume meteo retour "
                 "descends remonte coupe recommence repete relis imprime sauvegarde demain samedi dimanche lundi mardi "
                 "mercredi jeudi vendredi interessant pourquoi comment combien supprime efface "
                 "entree echap agenda mails suivante precedente envoie ferme zoome dezoome agrandis reduis".split())
_VAGUES = set("encore pause suivant suivante precedent precedente parole vocal voix parle".split())  # ordres d'un mot, courants à la maison


def _tete(p: str) -> str:
    """La phrase repliée, sans « bon, alors, attends… » au début."""
    return _DEBUT.sub("", p).strip(" ,.;!")


def ordre_direct(text: str, config: dict | None):
    """L'ordre direct (sans modèle) reconnu dans la phrase, ou None. Sans la carte du PC, sauf si elle vient de
    demander « lequel ? »."""
    if not config:
        return None
    try:
        from . import carte_pc, direct
        return direct.match(text, config, shortcuts={}, carte=bool(carte_pc.choix_actif()))
    except Exception as e:
        print(f"[écoute] ordre direct non vérifié ({type(e).__name__}: {e})")
        return None


def pour_quelqu_un(text: str, tiers=()) -> str:
    """Pourquoi la phrase est dite à quelqu'un d'autre (ou "" si rien ne le montre)."""
    p = _p(text)
    for name in tiers or ():
        n = _p(str(name))
        if n and re.search(rf"\b{re.escape(n)}\b", p):
            return "prénom de la maison"
    if _ENTRE_NOUS.search(p):
        return "téléphone ou projet à plusieurs"
    if _TON.search(p) and len(p.split()) <= 9:
        from .voice import _ACTIONS
        tete = _tete(p).split()
        if tete and (tete[0] in _ACTIONS or tete[0] in VERBES or tete[0] in ("finis", "va", "viens", "pose", "laisse", "tiens")):
            return "« ton / ta » : à une personne"
    if not _NUMERIQUE.search(p):
        if _MAISON.search(p):
            return "vie de la maison"
        if _REFLECHI.search(p):
            return "« … toi » : à une personne"
    return ""


def pour_elle(text: str, derniere: str = "", depuis: float | None = None, tiers=(), config: dict | None = None) -> tuple[bool, str]:
    """Une phrase entendue SANS mot de réveil lui est-elle adressée ? (oui/non, raison). Mêmes paramètres que
    voice.adressee, plus la configuration entière (pour reconnaître les ordres directs)."""
    from .voice import _INTERPELLE, _plain, adressee, find_wake
    raw = " ".join(str(text or "").split())
    p = _p(raw)
    if not p:
        return False, "vide"
    if find_wake(raw, partout=True)[0]:
        return True, "nommée"
    autre = pour_quelqu_un(raw, tiers)
    if autre:
        return False, autre
    if veille(p):
        return True, "mise en veille"
    tete = _tete(p)
    premier = re.match(r"[a-z']+", tete)
    premier = premier.group(0) if premier else ""
    juge = raw                              # « un devis pour monsieur Martin » cite quelqu'un, il ne lui parle pas
    if premier in _REDIGER:
        juge = _POUR_QUI.sub(" ", raw)
    ok, why = adressee(juge, derniere, depuis, tiers)
    if ok:
        return True, why
    if "quelqu'un d'autre" in why or "enfant" in why or "hachée" in why or "répétition" in why:
        return False, why
    if _INTERPELLE.search(_plain(raw).strip()) or _APPEL.search(raw):
        return False, why + ", interpelle quelqu'un"
    recent = depuis is not None and depuis <= 6
    ouvert = depuis is not None and depuis <= 15
    order = ordre_direct(raw, config)
    if order is not None:
        constat = order.kind == "meteo" and "?" not in raw and re.match(r"^il (?:pleut|va pleuvoir|risque)", tete)
        if not constat and (recent or p.strip(" .!?") not in _VAGUES):
            return True, f"ordre direct ({order.kind})"
    if premier in VERBES:
        return True, f"verbe « {premier} »"
    if _DEMANDES.match(tete):
        return True, "demande"
    if ouvert and "?" in raw and len(p.split()) >= 5 and _SAVOIR.match(_DEBUT.sub("", p)):
        return True, "question"
    if ouvert and (_FORT.match(p) or _LIEU.match(raw)):
        return True, "suite de l'échange"
    if recent and (_FAIBLE.match(p) or p.strip(" .!?") in MOTS_SEULS):
        return True, "réaction à sa réponse"
    return False, why


def mot_seul(text: str, config: dict | None = None, question: bool = False) -> bool:
    """Un mot isolé, sans mot de réveil, vaut-il d'être gardé (avant le filtre « adressé ») ? question : elle vient
    de poser une question, donc tout mot peut être la réponse."""
    from .voice import _ACTIONS
    w = _p(text).strip(" .!?,")
    if not w:
        return False
    return question or w in MOTS_SEULS or w in VERBES or w in _ACTIONS or ordre_direct(w, config) is not None


# --------------------------------------------------------------------------- interruption et suites
_CORRIGE = re.compile(r"^(?:mais |ah |eh |euh )*(?:non\b|attends|plutot|en fait|et (?:a|en|pour|si|demain|sinon)\b|excuse|pardon|pas )")


def interrompt(text: str, said: str = "", config: dict | None = None) -> bool:
    """Phrase ordinaire entendue par-dessus sa voix : est-ce lui qui reprend la parole (« mais non, à Marseille »,
    « ouvre plutôt Chrome ») ? Son écho mal transcrit et le bavardage n'en sont pas."""
    from .voice import _ACTIONS, _tokens
    own = {t for t, _ in _tokens(said)}
    words = [t for t, _ in _tokens(text)]
    mine = [w for w in words if w not in own]
    if len(words) < 2 or len([w for w in mine if len(w) >= 3]) < 2 or len(mine) < 0.6 * len(words):
        return False
    if pour_quelqu_un(text):
        return False
    p = _p(text)
    premier = (_tete(p).split() or [""])[0].strip(" ,.!?")
    return bool(_CORRIGE.match(p) or premier in _ACTIONS or premier in VERBES or ordre_direct(text, config))


def complete(text: str, config: dict | None = None) -> bool:
    """La demande dite avec « Jarvis, … » est-elle finie ? Alors aucune suite n'est attendue. Oui pour un ordre
    direct ou une question ; sinon il a peut-être seulement hésité (« cherche un hôtel… à Lyon »)."""
    from .ecoute import unfinished
    t = str(text or "").strip()
    if not t or unfinished(t):
        return False
    if t.endswith("?") and len(t.split()) >= 3:
        return True
    return ordre_direct(t, config) is not None


# --------------------------------------------------------------------------- mise en veille naturelle
_MERCI = r"(?:merci(?: (?:beaucoup|bien|a toi|mille fois|pour tout|infiniment|c'est (?:gentil|tout|bon|parfait)))*)"
VEILLE = re.compile(
    rf"^(?:(?:ok|okay|bon|bah|ben|allez|super|parfait|non|nickel|genial|tres bien|d'accord|voila|c'est (?:bon|parfait|tout)|ca ira|ca va)[ ,.!]*)*"
    rf"(?:{_MERCI}|c'est tout|ce sera tout|ca sera tout|ca ira|rien(?: du tout)?|non merci|stop|silence|tais toi|laisse(?: tomber| beton)?|"
    r"oublie(?: ca)?|c'est bon laisse(?: tomber)?|bonne nuit|a plus(?: tard)?|a tout a l'heure|va dormir|"
    r"(?:tu peux )?(?:te mettre|mets toi|te remettre|remets toi|retourne|repasse|passe) en veille|je n'ai plus besoin de toi|"
    r"j'ai plus besoin de toi)(?:[ ,.!]*(?:merci|jarvis|bonne nuit|c'est bon|pour l'instant|pour le moment))*[ ,.!]*$")


def veille(text: str) -> bool:
    """« merci beaucoup », « laisse tomber », « c'est bon merci » : il a fini, elle retourne en veille."""
    p = _p(text)
    if not VEILLE.match(p):
        return False
    try:
        from . import carte_pc, direct
        if carte_pc.choix_actif():          # « lequel ? » en attente : « laisse tomber » répond au choix
            return p.startswith(("merci", "bonne nuit"))
        if direct.key(p) in direct._procedures():
            return False                    # une procédure porte ce nom (« bonne nuit ») : on la joue
    except Exception:
        pass
    return True


# --------------------------------------------------------------------------- oui / non naturels
_OUI = re.compile(r"\b(?:oui|ouais|ouaip|yes|yep|ok|okay|d'accord|vas y|confirme|affirmatif|absolument|bien sur|fais le|"
                  r"carrement|evidemment|volontiers|tout a fait|bien entendu|je veux bien|c'est parti|ca marche|ca roule)\b")
_OUI_COURT = re.compile(
    r"^(?:(?:oui|ouais|allez|bon|bah|ben|ok|alors|super|si|et|ah)[ ,.!]*)*(?:parfait|exact|exactement|c'est (?:bon|ca|parfait)|allez|go|banco|si|"
    r"nickel|super|impeccable|pas de (?:souci|probleme)|"
    r"(?:envoie|supprime|efface|lance|valide|fais|ferme|eteins|execute|installe|publie|imprime|continue|reserve|commande|remplace|"
    r"ecrase|redemarre|demarre|ouvre|cree|enregistre|deplace|range|vide)(?: (?:le|la|les|lui|leur|ca|tout|tout ca))?)"
    r"(?:[ ,.!]*(?:jarvis|maintenant|s'il te plait|stp|tout de suite|vas y|oui))*[ .!]*$")
_NON = re.compile(r"\b(?:non|nan|nope|no|annule|annuler|stop|arrete|surtout pas|negatif|laisse(?: tomber)?|jamais|hors de question|"
                  r"certainement pas|absolument pas|pas du tout|pas question|pas maintenant|pas la peine|pas encore|pas ca|pas tout de suite|"
                  r"plus tard|oublie|aucun|rien)\b|\b(?:ne |n')[\w' ]{1,24}? (?:pas|rien)\b|"
                  r"^(?:envoie|supprime|efface|fais|lance|touche|ferme|eteins)(?: (?:le|la|les|ca))? pas\b")
_RESERVE = re.compile(r"\b(?:mais|sauf|plutot|sans|avant|d'abord|change|enleve|ajoute|modifie|attends|attend|seulement|euh non|sauf que)\b")


def accord(text: str) -> bool | None:
    """Réponse à « on y va ? » : vrai, faux, ou None (pas clair, ou oui avec une réserve : on repose la question).
    Un envoi ou une suppression ne part jamais sur une réponse mêlée (« oui, surtout pas demain »)."""
    p = _p(text)
    if not p:
        return None
    if re.search(r"\b(?:bien sur|evidemment|je crois|je pense) que non\b", p):
        return False
    if re.search(r"\bje crois pas\b|\bje (?:ne )?(?:sais|suis) pas\b", p):
        return None
    q = re.sub(r"\bpas de (?:souci|probleme)s?\b|\bpourquoi pas\b", " ", p)
    non = bool(_NON.search(q))
    oui = bool(_OUI.search(q)) or bool(_OUI_COURT.match(p))
    if non and oui:
        fort = re.search(r"\b(?:absolument pas|surtout pas|pas du tout)[ .!]*$", q)
        reste = re.sub(r"\babsolument pas\b", " ", q)
        return False if fort and not _OUI.search(reste) else None
    if non:
        return False
    if oui:
        return None if _RESERVE.search(q) else True
    return None
