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
    r"te laver|t'habiller|les yeux|la bouche|dodo|ta? soupe|telecommande|lunettes|jouets|la dame|le monsieur|"
    r"(?:ta|ton) (?:mere|pere|mamie|papi|tante|oncle|cousine?))\b")
# « à quelle température cuire la viande ? » : question de connaissance, même si elle parle de la maison
_PRATIQUE = re.compile(r"^(?:comment|combien|(?:a )?quelle? (?:est|temperature|quantite|taille|duree)|c'est quoi|quelle? difference)\b"
                       r"(?!.*\b(?:on|nous|vous|tu|ton|ta|tes|papa|maman)\b)(?:.* ){3}")
# … sauf si la phrase demande quand même quelque chose à un assistant
_NUMERIQUE = re.compile(
    r"\b(?:cherche|recherche|trouve|rappelle|rappel|minuteur|note|ajoute|liste|recette|combien|calcule|envoie|ecris|redige|"
    r"mail|message|appelle|traduis|internet|google|youtube|photos?|video|fichier|dossier|programme|previens|commande|"
    r"image|dessine|cree|genere|retiens|lumiere|meteo|tableau|definition|(?:prends|reprends|rends moi) la main)\b")
# « mets ton manteau », « range ta chambre » : ton / ta / tes = une personne, sauf ce qui est à elle
_A_ELLE = (r"voix|reponses?|volume|memoire|modele|mode|avis|travail|liste|idees?|recherches?|outils?|parametres?|reglages?|"
           r"vitesse|studio|plan|nom|age|reglage|opinion|conseils?|proposition|debit|style|phrases?|explications?|bulle|fenetre|version|taches?|historique|sources?|"
           r"derniere?s?|premiere?s?|prochaine?s?|message|lecture|traduction|calcul|analyse|micro|interface|theme|code|langue|accent|"
           r"agents?|fiche|recette|connexion|etat|role|travaux|resultats?|capacites?")
_TON = re.compile(rf"\b(?:ton|ta|tes) (?!(?:{_A_ELLE})\b)[a-z]")
_REFLECHI = re.compile(r"^(?:\w+ ){0,2}?(?!souviens|tais|occupe|rappelle|mets|connecte|arrete|pour|avec|sans|"
                       r"chez|selon|comme|entre|contre|meme|decide|debrouille|exprime|corrige|adapte|limite|concentre|base|inspire|"
                       r"renseigne|desactive|active|eteins|coupe|lance|explique)([a-z]{4,}) toi\b")
# téléphone, plans à plusieurs, vie du corps : « allô ? oui », « je te rappelle », « on y va ? », « tu viens manger ? »
_ENTRE_NOUS = re.compile(
    r"^(?:(?:oui|ouais|non|bon|ok|mais|et|ah|allez|hein)\b[ ,]*)*(?:allo\b|je (?:te|vous) rappelle\b(?! (?:que|qu'|de|d'))|j'arrive[ .!]*$|(?:je t'aime|tu me fais (?:mal|peur))\b|arrete,? tu me fais\b|"
    r"qui (?:veut|vient|a (?:pris|mange|fini(?! (?:premier|deuxieme|dernier|champion))))\b|"
    r"a (?:demain|table|toute|lundi|plus)[ .!]*$|c'est a (?:qui|moi|toi|lui|nous) (?:le |de |!|$)|"
    r"(?:si )?on (?:mange|part|rentre|sort|joue|y va|y allait|allait|va (?:au|a|chez|dehors|manger)|regarde un (?:dessin|film))\b|"
    r"(?:tu|vous) (?:viens|venez|rentres|manges|dors|pleures|cries|boudes|rigoles|joues(?! (?:du|de la|de l'|un|une|le|la|les) )|descends|montes|grandis|tombes|m'aides a (?:mettre|porter|ranger))\b(?! (?:la|le|les) (?:son|volume|page|fenetre|curseur|luminosite))|"
    r"(?:t'es|tu es|tu vas|t'etais|tu etais) (?:ou|pret|prete|malade|fatiguee?|en retard)\b|"
    r"arretez? de (?:crier|pleurer|courir|taper|sauter|bouger|hurler|pousser|gigoter|te battre|vous battre|faire (?:le|la|des))\b)|"
    r"(?:^|, ?)(?:mon|ma) (?:cheri|cherie|coeur|puce|amour|grand|grande|belle|bebe|poussin|loulou)(?= ?[,.!?]|$)|"
    r"(?<!pour )(?<!de )(?<!a )(?<!avec )(?<!chez )(?<!et )(?<!par )(?<!sur )(?<!que )(?<!rappelle )(?<!appelle )(?<!est )(?<!previens )"
    r"\b(?:mon|ma) (?:cheri|cherie|coeur|puce|amour|grand|grande|bebe|poussin|loulou)[ .!?]*$")
# « il est quelle heure maman ? » : un proche interpellé en fin de phrase, sans virgule entendue
_PROCHE_FIN = re.compile(r"(?:^| )([a-z']+) (?:papa|maman|mamie|papi|papy|tonton|tata|tatie|les enfants|les gars)[ .!?]*$")
_LIEN = set("a de d' pour chez avec et ou appelle rappelle rappeler appeler previens prevenir ecris envoie contacte est sont que "
            "comme par sur mon ma ton ta sa son ses mes tes la le cher chere dit".split())
_POUR_QUI = re.compile(r"\b(?:pour|à|a|de|d'|du|chez|avec|par|au nom de) ?(?:(?:[Mm]onsieur|[Mm]adame|[Mm]ademoiselle)\s+[A-ZÀ-Ý][\w'-]+|"
                       r"les enfants)")
_REDIGER = set("envoie ecris redige prepare reponds rappelle ajoute note cree cherche trouve appelle programme planifie mets "
               "previens reserve commande".split())
_ORDRES_MAISON = set("baisse monte ferme ouvre eteins allume mets donne passe arrete coupe range prends fais dis lance joue regarde "
                     "attends viens ecoute laisse enleve".split())
_APPEL = re.compile(r",\s*(?!Jarvis\b)[A-ZÀ-Ý][a-zà-ÿ]{2,}\s*[.!?]*$")        # « on y va, Hugo ? »

# --------------------------------------------------------------------------- demandes que le comptage ignore
_DEBUT = re.compile(r"^(?:(?:bon|alors|et|ok|euh|ah|eh|ben|bah|oui|non|mais|allez|puis|ensuite|maintenant|stp|s'il te plait|"
                    r"du coup|en fait|attends|tiens|merci|d'accord)\b[ ,.!]*)+")
VERBES = set("valide consulte retiens memorise detaille developpe precise reformule synthetise redige prepare reserve "
             "commande organise trie classe mute verrouille defile dicte planifie agrandis reduis minimise maximise "
             "deverrouille simplifie raccourcis rallonge resume epelle convertis visite "
             "creuse approfondis reflechis renseigne fouille".split())
_DEMANDES = re.compile(
    r"^(?:appuie sur .+|va (?:sur|dans (?:mes|mon|ma|le dossier|les parametres|les reglages)) .+|va dans (?:telechargements?|documents|images|videos|musique|parametres)"
    r""
    r"|(?:regarde|vois|verifie|consulte|lis|ecoute) (?:mes|mon|ma|la meteo|l'agenda|le calendrier|sur (?:internet|google|youtube|le web)|"
    r"dans (?:mes|mon)|de la musique|la musique|la radio|du |les (?:mails|messages|infos)).*"
    r"|je cherche (?:un|une|des|le|la|les|l'|comment|quel|quelle) ?.+"
    r"|(?:reviens|revenons|on revient|retourne) (?:a|sur) ce que (?:tu|on) .+"
    r"|va (?:me )?(?:chercher|trouver) (?:des |une |la |les )?(?:solutions?|reponses?|infos?|informations?|avis)\b.*|va (?:voir|regarder|fouiller|chercher) sur (?:internet|google|le net|le web|les forums)\b.*"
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
# (« \b[ ,]* » et non « ?,? ? » : « oui oui oui oui… » transcrit en boucle figeait l'écoute pendant des minutes)
_FORT = re.compile(                         # suites sans ambiguïté : tant que la conversation est ouverte
    rf"^(?:(?:et|ou|mais|non|oui|plutot|alors|euh|bon)\b[ ,]*)*(?:(?:et |pour |plutot )?{_JOUR}"
    rf"|(?:le|la|les|l') ?{_RANG}(?: (?:video|lien|resultat|image|photo|dossier|fichier|ligne|option|choix|page))?"
    r"|(?:pas )?(?:celui|celle|ceux|celles) ?(?:la|ci|d'avant|d'apres|du (?:haut|bas|milieu)|de (?:gauche|droite))"
    r"|(?:un peu |encore )?(?:plus|moins) (?:court|long|simple|simplement|precis|precisement|detaille|de details?|clair)"
    r"|(?:c'est|ce n'est) pas ce que (?:je|j'ai) .+|(?:tu t'es|t'es) trompee?|(?:tu |t'|j')(?:n')?(?:as|ai|m'as) (?:pas|mal|rien) compris"
    r"|en (?:francais|anglais|espagnol|allemand|italien|plus court|deux mots|une phrase|resume|detail)"
    r"|(?:dans|a) (?:\d+|une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|midi|minuit|vingt|trente|quinze)(?: (?:heures?|minutes?|h))?(?: \w+)?"
    r")[ .!?]*$")
# « à Paris », « et à Marseille ? », « plutôt pour Lyon et samedi » : préposition + nom propre (majuscule de la transcription)
_LIEU = re.compile(r"^(?:(?:[Ee]t|[Oo]u|[Nn]on|[Mm]ais|[Pp]lut[oô]t|[Oo]ui)\b[ ,]*)*(?:[ÀAàa]|[Ee]n|[Pp]our|[Cc]hez|[Vv]ers|[Aa]vec) "
                   r"(?!Table|Toi|Moi)[A-ZÀ-Ý][\w'-]+(?: (?:et|ou|pour|[A-ZÀ-Ý][\w'-]+|\d+|demain|samedi|dimanche|lundi|mardi|mercredi|jeudi|vendredi|"
                   r"soir|matin|midi|ce|le|week-end|plut[oô]t|aussi)){0,4}[ .!?]*$")
# une date ou une heure seule ne répond qu'à une phrase qui en parlait (« Vendredi soir. » dit dans la pièce, sinon)
_DATE_SEULE = re.compile(rf"^(?:{_JOUR}|(?:dans|a) (?:\d+|une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|midi|minuit|vingt|trente|"
                         r"quinze)(?: (?:heures?|minutes?|h))?(?: \w+)?)[ .!?]*$")
_PARLE_DATE = re.compile(r"\b(?:demain|hier|aujourd'hui|ce soir|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|semaine|heures?|minutes?|"
                         r"degres|pluie|meteo|rappel|rendez[- ]vous|agenda|minuteur|date|jour|train|billet|hotel)\b|\d+ ?h\b")
_FAIBLE = re.compile(                       # réactions courtes : seulement dans la foulée
    r"^(?:(?:et|mais|ah|bon|ok)\b[ ,]*)*(?:trop (?:cher|long|court|tard|tot|loin|petit|grand|complique|vague)|interessant|pas mal|"
    r"pourquoi(?: pas)?|comment(?: ca)?|combien|quand|lequel|laquelle|lesquels|c'est a dire|et apres|et ensuite|quoi d'autre|"
    r"(?:un peu |encore )?(?:plus|moins) (?:vite|lentement|fort|bas|haut|grand|petit)|autre chose|rien d'autre|une? autre|encore une?|continue|la suite|"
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


def pour_quelqu_un(text: str, tiers=(), question: bool = False) -> str:
    """Pourquoi la phrase est dite à quelqu'un d'autre (ou "" si rien ne le montre). question : elle vient d'en poser
    une ; « le pain » peut alors être la réponse, seuls un prénom ou un appel à un proche l'écartent."""
    p = _p(text)
    for name in tiers or ():
        n = _p(str(name))
        if n and re.search(rf"\b{re.escape(n)}\b", p):
            return "prénom de la maison"
    if _ENTRE_NOUS.search(p):
        return "téléphone ou projet à plusieurs"
    fin = _PROCHE_FIN.search(p)
    if fin and fin.group(1).split("'")[-1] not in _LIEN and fin.group(1) not in _LIEN:
        return "interpelle un proche"
    if question:
        return ""
    if _TON.search(p) and len(p.split()) <= 9:
        from .voice import _ACTIONS
        tete = _tete(p).split()
        if tete and (tete[0] in _ACTIONS or tete[0] in VERBES or tete[0] in ("finis", "va", "viens", "pose", "laisse", "tiens")):
            return "« ton / ta » : à une personne"
    if not _NUMERIQUE.search(p) and not _PRATIQUE.match(p):
        if _MAISON.search(p):
            return "vie de la maison"
        if _REFLECHI.search(p):
            return "« … toi » : à une personne"
    return ""


def pour_elle(text: str, derniere: str = "", depuis: float | None = None, tiers=(), config: dict | None = None) -> tuple[bool, str]:
    """Une phrase entendue SANS mot de réveil lui est-elle adressée ? (oui/non, raison). Mêmes paramètres que
    voice.adressee, plus la configuration entière (pour reconnaître les ordres directs)."""
    from .voice import _INTERPELLE, _INVITE, _plain, adressee, find_wake
    raw = " ".join(str(text or "").split())
    p = _p(raw)
    if not p:
        return False, "vide"
    if find_wake(raw, partout=True)[0]:
        return True, "nommée"
    question = depuis is not None and depuis <= 15 and bool(derniere) and bool(_INVITE.search(_plain(derniere)[-90:]))
    autre = pour_quelqu_un(raw, tiers, question)
    if autre:
        return False, autre
    if veille(p):
        return True, "mise en veille"
    tete = _tete(p)
    premier = re.match(r"[a-z']+", tete)
    premier = premier.group(0) if premier else ""
    if premier in _ORDRES_MAISON and _APPEL.search(raw) and not re.search(r"\b[A-ZÀ-Ý]", raw[1:raw.rindex(",")]):
        return False, "interpelle quelqu'un"            # « baisse le son de la télé, Hugo ! »
    juge = raw                              # « un devis pour monsieur Martin » cite quelqu'un, il ne lui parle pas
    if premier in _REDIGER:
        juge = _POUR_QUI.sub(" ", raw)
    elif premier in ("tape", "ecris"):      # « tape bonjour Paul » : le prénom est dans le texte à écrire
        order = ordre_direct(raw, config)
        if order is not None and order.tool == "taper_texte":
            return True, "texte à taper"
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
        if order.kind in ("appris", "corrige") or order.args.get("action") == "routine":       # 0.45 : « non, pas ça », « oui » : juste après elle
            constat = order.kind == "appris" or not ouvert
        if not constat and (recent or p.strip(" .!?") not in _VAGUES):
            return True, f"ordre direct ({order.kind})"
    from . import artefacts, document       # « rends-le plus simple » devant le document qu'elle vient d'afficher
    if artefacts.au_premier_plan() and document.modification(raw, document.devant())[0]:
        return True, "retouche du document affiché"
    try:                                    # un raccourci appris, mot pour mot, qui a déjà servi (habitudes.py)
        from . import habitudes
        if config and habitudes.connue(raw):
            return True, "raccourci appris"
    except Exception as e:
        print(f"[écoute] habitudes : {type(e).__name__}: {e}")
    if premier in VERBES:
        return True, f"verbe « {premier} »"
    if _DEMANDES.match(tete) and not re.match(r"(?:et )?(?:maintenant|tout de suite|place)\b[ ,]*(?:a )?(?:la|le|les|l'|votre)\b", p):
        return True, "demande"
    if ouvert and "?" in raw and len(p.split()) >= 5 and _SAVOIR.match(_DEBUT.sub("", p)):
        return True, "question"
    if ouvert and (_FORT.match(p) or _LIEU.match(raw)) and (
            question or not _DATE_SEULE.match(p) or _PARLE_DATE.search(_plain(derniere))):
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
    seul = re.sub(r" (?:le|la|les|lui|moi)$", "", w)        # « rouvre-le », « ferme-les » : un seul mot pour la transcription
    return question or seul in MOTS_SEULS or seul in VERBES or seul in _ACTIONS or ordre_direct(w, config) is not None


# --------------------------------------------------------------------------- interruption et suites
_CORRIGE = re.compile(r"^(?:mais |ah |eh |euh )*(?:non\b|attends|plutot|en fait|et (?:a|en|pour|si|demain|sinon)\b|excuse|pardon|pas )")


def interrompt(text: str, said: str = "", config: dict | None = None, tiers=()) -> bool:
    """Phrase ordinaire entendue par-dessus sa voix : est-ce lui qui reprend la parole (« mais non, à Marseille »,
    « ouvre plutôt Chrome ») ? Son écho mal transcrit et le bavardage n'en sont pas."""
    from .voice import _ACTIONS, _tokens
    own = {t for t, _ in _tokens(said)}
    words = [t for t, _ in _tokens(text)]
    mine = [w for w in words if w not in own]
    if len(words) < 2 or len([w for w in mine if len(w) >= 3]) < 2 or len(mine) < 0.6 * len(words):
        return False
    if pour_quelqu_un(text, tiers) or _APPEL.search(text):
        return False
    p = _p(text)
    premier = (_tete(p).split() or [""])[0].strip(" ,.!?")
    return bool(_CORRIGE.match(p) or premier in _ACTIONS or premier in VERBES or ordre_direct(text, config))


def meme_demande(a: str, b: str) -> bool:
    """« Ouvre Chrome ! » répété pendant qu'elle y travaille : la même demande, à un mot près (nom, politesse).
    Ce qui se répète exprès (« plus fort », « suivant ») n'en est pas."""
    def mots(t: str) -> list[str]:
        return [w for w in re.findall(r"[a-z0-9]+", _p(t)) if w not in ("jarvis", "alors", "bon", "allez", "stp", "s", "il", "te", "plait")]
    if not mots(a) or mots(a) != mots(b):
        return False
    return not re.search(r"\b(?:plus|moins|encore|suivante?|precedente?|monte|baisse|descends|remonte|zoome|dezoome|augmente|diminue)\b", _p(a))


def complete(text: str, config: dict | None = None) -> bool:
    """La demande dite avec « Jarvis, … » est-elle finie ? Alors aucune suite n'est attendue. Oui pour un ordre
    direct ou une question ; sinon il a peut-être seulement hésité (« cherche un hôtel… à Lyon »)."""
    from .ecoute import unfinished
    t = str(text or "").strip()
    if not t or unfinished(t):
        return False
    if t.endswith("?") and len(t.split()) >= 3:
        return True
    from . import habitudes
    return ordre_direct(t, config) is not None or bool(config) and habitudes.prete(t)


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
        from . import habitudes, suites
        if habitudes.enseignee(p):          # « quand je dis bonne nuit, éteins le salon »
            return False
        if suites.repond(p):                # page qui défile, numéros, mail ou rappel en attente : « stop » leur répond
            return False
    except Exception:
        pass
    return True


# --------------------------------------------------------------------------- oui / non naturels
# un oui n'est cru qu'en tête de réponse (« dis oui à papa », « il est ok » ne répondent pas à sa question)
_AVANT_OUI = r"(?:(?:euh|heu|hum|bon|bah|ben|eh|ah|et|alors|mais|moi|je|tres bien|parfait|super|c'est|allez|jarvis|hein|voila|si|genial)[ ,.!]+)*"
_OUI = re.compile(
    rf"^{_AVANT_OUI}(?:oui|ouais|ouaip|yes|yep|ok|okay|d'accord(?! avec)|vas y|allez y|confirme|affirmatif|absolument|bien sur|fais le|"
    r"carrement|evidemment|volontiers|tout a fait|bien entendu|je veux bien|avec plaisir|c'est parti|ca marche|ca roule|"
    r"tu peux(?: (?:y aller|le faire|commencer|continuer|(?:l'|les |la |le )?(?:envoyer|lancer|supprimer|effacer|fermer)))?[ .!]*$)(?![a-z])")
_OUI_COURT = re.compile(
    r"^(?:(?:oui|ouais|allez|bon|bah|ben|ok|alors|super|si|et|ah)[ ,.!]*)*(?:parfait|exact|exactement|c'est (?:bon|ca|parfait)|go|banco|si|"
    r"nickel|super|impeccable|"
    r"(?:envoie|supprime|efface|lance|valide|fais|ferme|eteins|execute|installe|publie|imprime|continue|reserve|commande|remplace|"
    r"ecrase|redemarre|demarre|ouvre|cree|enregistre|deplace|range|vide)(?: (?:le|la|les|lui|leur|ca|tout|tout ca))?)"
    r"(?:[ ,.!]*(?:jarvis|maintenant|s'il te plait|stp|tout de suite|vas y|oui))*[ .!]*$")
# tout « pas » est un frein : « pas d'accord », « ça marche pas », « vas-y pas »… sauf les tournures neutres ci-dessous
_NON = re.compile(r"\b(?:non|nan|nope|no|annules?|annuler|stop|arretes?|negatif|laisse(?: tomber)?|jamais|hors de question|evite|"
                  r"pas|plus tard|oublie|aucun|aucune|rien|refuse)\b")
_NEUTRE = re.compile(r"\b(?:pas de (?:souci|probleme|soucis|problemes)|sans (?:souci|probleme|soucis|problemes|hesiter|hesitation)|pourquoi pas|"
                     r"(?:ne )?t'inquiete pas|pas besoin de (?:demander|confirmer))\b")
_RESERVE = re.compile(r"\b(?:mais|sauf|plutot|sans|avant|d'abord|changes?|enleves?|ajoutes?|modifies?|attends?|seulement|allo|google|"
                      r"je crois|je pense|peut etre|ou|qui|quoi|comment|pourquoi|j'arrive|maman|papa|mon cheri|ma cherie)\b")
_OUI_NIE = re.compile(r"\bpas (?:tout a fait |du tout |trop |vraiment |tres )?(?:ok|okay|d'accord|confirme|question|bon|sur)\b|"
                      r"\b(?:vas y|allez y|ca marche|ca roule|confirme|carrement|absolument|evidemment|fais le|bien sur|c'est parti) pas\b|"
                      r"\b(?:surtout|pas du) (?:pas|tout)\b")


def accord(text: str) -> bool | None:
    """Réponse à « on y va ? » : vrai, faux, ou None (pas clair, ou oui avec une réserve : on repose la question).
    Un envoi ou une suppression ne part jamais sur une réponse mêlée (« oui, surtout pas demain »)."""
    p = re.sub(r"\s*\?\s*", " ? ", _p(text)).strip()
    if not p.strip(" .!?,"):
        return None
    if re.search(r"\b(?:bien sur|evidemment|je crois|je pense) que non\b", p):
        return False
    if re.search(r"\bje (?:ne |n')?(?:crois|sais|suis|comprends|vois) pas\b|\b(?:pas|rien) (?:compris|entendu|mal)\b", p) and "d'accord" not in p:
        return None
    q = _NEUTRE.sub(" ", p).strip()
    if q != p and not q.strip(" .!?,"):
        return None if "pourquoi" in p or "inquiete" in p else True         # « pas de souci » seul
    nie = _OUI_NIE.sub(" non ", q)
    if _NON.search(nie):
        reste = _NON.sub(" ", nie).strip(" ,.!")
        if _OUI.match(reste) or _OUI_COURT.match(q) or re.search(r"\b(?:oui|ouais|ok|vas y)\b", reste):
            return None                                     # mêlé
        return False if len(p.split()) <= 6 or re.match(r"(?:euh |ah |mais |oh |ben |bah )*(?:non|nan|annule|stop|surtout|n'|ne )", p) else None
    if _OUI.match(q) or _OUI_COURT.match(q):
        return None if _RESERVE.search(q) or "?" in q or len(p.split()) > 11 else True     # longue phrase : pas une réponse
    return None
