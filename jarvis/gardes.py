"""Jugements rapides du cerveau local, sans modèle (0.45) : nature de la phrase de JB (action, question, autre), action
affirmée sans avoir été faite, réponse abîmée (chinois, boucle, balises). Fonctions pures, testées sous Linux."""
from __future__ import annotations

import re
import unicodedata


def plat(text) -> str:
    """Minuscules, sans accents, apostrophes droites."""
    t = str(text or "").replace("’", "'").replace("œ", "oe").replace("Œ", "oe")
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def sans_citation(text) -> str:
    """Retire ce qui est entre guillemets (texte à corriger, à traduire, à écrire) : ce ne sont pas des ordres."""
    t = str(text or "")
    out = re.sub(r"«[^»]*»|“[^”]*”|\"[^\"]*\"", " ", t)
    return out if len(re.findall(r"\w+", out)) >= 2 else t


# --------------------------------------------------------------------------- la phrase de JB
def _formes(table: str) -> tuple[str, str]:
    imp, inf = [], []
    for couple in table.split():
        a, b = couple.split("/")
        imp.append(a)
        inf.append(b)
    alt = lambda mots: "(?:" + "|".join(sorted({m for m in mots if m}, key=len, reverse=True)) + ")"
    return alt(imp), alt(inf)


SIMPLES = ("ouvre/ouvrir lance/lancer relance/relancer demarre/demarrer ferme/fermer quitte/quitter mets/mettre met/mettre "
           "remets/remettre monte/monter baisse/baisser augmente/augmenter diminue/diminuer coupe/couper joue/jouer "
           "allume/allumer eteins/eteindre eteint/eteindre reduis/reduire agrandis/agrandir passe/passer reprends/reprendre "
           "arrete/arreter stoppe/stopper retablis/retablir affiche/afficher rouvre/rouvrir remonte/remonter redescends/redescendre "
           "enleve/enlever")
COMPOSES = ("envoie/envoyer reponds/repondre ecris/ecrire note/noter ajoute/ajouter rajoute/rajouter inscris/inscrire "
            "programme/programmer rappelle/rappeler reveille/reveiller deplace/deplacer copie/copier colle/coller trie/trier "
            "range/ranger classe/classer supprime/supprimer efface/effacer vide/vider jette/jeter cree/creer fais/faire "
            "renomme/renommer enregistre/enregistrer sauvegarde/sauvegarder telecharge/telecharger installe/installer "
            "desinstalle/desinstaller imprime/imprimer change/changer active/activer desactive/desactiver regle/regler "
            "genere/generer dessine/dessiner anime/animer retouche/retoucher transforme/transformer remplis/remplir "
            "clique/cliquer tape/taper prepare/preparer redige/rediger transfere/transferer transmets/transmettre "
            "publie/publier connecte/connecter deconnecte/deconnecter annule/annuler refais/refaire memorise/memoriser "
            "retiens/retenir oublie/oublier prends/prendre previens/prevenir compresse/compresser extrais/extraire "
            "partage/partager epingle/epingler selectionne/selectionner planifie/planifier redemarre/redemarrer "
            "verrouille/verrouiller corrige/corriger convertis/convertir reserve/reserver commande/commander archive/archiver "
            "fusionne/fusionner decoupe/decouper va/aller retire/retirer vire/virer balance/balancer libere/liberer")
RECHERCHE = ("cherche/chercher recherche/rechercher trouve/trouver retrouve/retrouver recupere/recuperer regarde/regarder "
             "lis/lire resume/resumer calcule/calculer compare/comparer verifie/verifier analyse/analyser "
             "montre/montrer liste/lister compte/compter")
PAROLE = ("dis/dire explique/expliquer raconte/raconter donne/donner parle/parler propose/proposer conseille/conseiller "
          "traduis/traduire imagine/imaginer invente/inventer decris/decrire chante/chanter aide/aider")
_ACT_IMP, _ACT_INF = _formes(SIMPLES + " " + COMPOSES)
_SIM_IMP, _SIM_INF = _formes(SIMPLES)
_ETAPE_IMP, _ETAPE_INF = _formes(SIMPLES + " " + COMPOSES + " " + RECHERCHE)
_PAR_IMP, _PAR_INF = _formes(PAROLE)

# début d'une proposition : début de phrase, ponctuation, ou mot de liaison (« et lance », « puis imprime »)
_DEBUT = (r"(?:^|(?<=[,;:(\n])|(?<=[.!?…])|\b(?:et|puis|ensuite|apres|alors|bon|allez|jarvis|ok|oui|non|maintenant|aussi|sinon|"
          r"plutot|voila|euh|stp|plait|enfin|hop))[\s,]*(?:s'il te plait[\s,]*)?(?:me |m'|le |la |les |l')?")
_IMPERATIF = re.compile(_DEBUT + rf"\b({_ACT_IMP})\b(?!')")
_SI = re.compile(rf"^(?:si|s'il|s'ils|quand|des que|une fois que|lorsque|avant|apres|pendant)\b[^?]*,\s*(?:(?:tu )?(?:me |m'|le |la |les |l')?)(?:{_ACT_IMP})s?\b")
_ETAPE = re.compile(_DEBUT + rf"\b({_ETAPE_IMP})\b(?!')(?!\s+(?:surtout )?(?:pas|rien|jamais)\b)(?!(?:-\w+)+ (?:pas|rien|jamais)\b)")
_DEMANDE = (r"\b(?:(?:tu|vous) (?:me |m'|le |la |les |l')?(?:peux|pourrais|pouvez|pourriez|veux bien|voudrais bien|saurais)|"
            r"(?:peux|pourrais|pouvez|pourriez|veux|voudrais)[- ](?:tu|vous)|j'aimerais|je (?:veux|voudrais)|"
            r"(?:il )?(?:faut|faudrait|va falloir)|merci (?:de|d')|(?:ca|cela) (?:te|t'|vous) ?(?:derange|embete|ennuie|gene)(?:rait)?(?: pas)? (?:de|d')|"
            r"(?:n')?oublie pas (?:de|d'))\b")
_DEMANDE_ACTION = re.compile(_DEMANDE + rf"[^.?!]{{0,40}}?\b(?:{_ACT_INF})\b")
_DEMANDE_AUTRE = re.compile(_DEMANDE + rf"[^.?!]{{0,25}}?\b(?:{_PAR_INF}|savoir|comprendre|connaitre)\b")
# « Tu m'ouvres Spotify ? », « tu fermes Chrome » : l'ordre le plus courant à l'oral
_TU_FAIS = re.compile(rf"^tu (?:me |m'|nous |le |la |les |l'|lui |leur )*({_ACT_IMP})(?:s|es)?\b(?!')(?!-)")
_QUE_TU = re.compile(rf"\bque tu (?:me |m'|le |la |les |l'|lui )?({_ETAPE_IMP})(?:s|es)?\b")
_INTERRO = re.compile(r"^(?:(?:et|mais|alors|dis|bon|euh|au fait|jarvis|dis[- ]moi|tu sais|sinon|donc|ok|d'accord)[\s,]+)*"
                      r"(?:qui\b|que\b|qu'|quels?\b|quelles?\b|quoi\b|quand\b|ou (?:est|sont|se|en|je|on|tu|il|va|trouver|"
                      r"acheter|c'est|ca)\b|comment\b|pourquoi\b|combien\b|lequel|laquelle|lesquel|"
                      r"est[- ]ce (?:que|qu')(?! ?tu (?:peux|pourrais|veux bien))|c'est (?:quoi|qui|quand|ou|combien|comment)\b|"
                      r"(?:a|de|en|pour|depuis|dans|avec|sur|chez|jusqu'a|par) (?:qui|quoi|quels?|quelles?|quand|combien)\b|"
                      r"y a[- ]t[- ]il|as[- ]tu|es[- ]tu|(?:sais|connais|crois|penses)[- ]tu|tu (?:sais|connais|crois|penses)\b)")
_INTERRO_DEDANS = re.compile(r"\b(?:combien|quoi|quels?|quelles?|qui (?:est|a|c'est)|pourquoi|comment|c'est qui|a quelle heure|quand (?:la|le|les|est|c'est|il|elle|on))\b|\bquand\W*$")
_OUI = re.compile(r"^(?:(?:oui|ouais|ok|okay|d'accord|allez|go|bah|ben|bon|vas[- ]y|jarvis|stp|exactement|parfait|absolument|"
                  r"fais[- ](?:le|la|les|ca)|envoie(?:[- ](?:le|la|les))?|continue|c'est ca|volontiers|carrement|merci|et|puis|"
                  r"s'il te plait|bien sur|tout de suite|maintenant|supprime|confirme|valide)[\s,.!]*)+$")
_ECRIT_PAROLE = re.compile(r"\b(?:ecris|fais|redige|cree|genere|prepare|compose|invente|trouve)[- ]?(?:moi)?\b[^.?!]{0,30}\b(?:texto|sms|textes?|legende|"
                           r"post|discours|toast|tweet|petit mot|annonce|poeme|histoire|blague|chanson|slogan|"
                           r"phrase|devinette|conte|haiku|liste d'idees|plan de|definition|phrase d'accroche)\b")


def nature(phrase) -> str:
    """« action » (JB veut que quelque chose soit fait), « question » (il attend des mots : fait, avis, récit) ou « autre »
    (recherche, remarque, doute : les contrôles restent actifs, sur les seules affirmations franches)."""
    t = plat(sans_citation(phrase)).strip()
    if not t:
        return "autre"
    if _OUI.match(t):
        return "autre" if re.fullmatch(r"(?:merci|parfait|ok|okay|d'accord)[\s,.!]*", t) else "action"
    vues = []
    for bout in re.split(r"(?<=[.!?…])\s+", t):
        bout = bout.strip()
        if not bout:
            continue
        tete = re.sub(r"^(?:(?:jarvis|alors|bon|dis|euh|ok|et|donc|stp|allez|vas[- ]y)[\s,]+)+", "", bout)
        if re.match(r"(?:rappelle|redis|refais)[- ]moi (?:le|la|les|ce|qui|quel|comment|pourquoi|combien)\b", tete) and \
                not re.search(r"\b(?:demain|dans \d|a \d|ce soir)\b", tete):
            vues.append("question")                 # « rappelle-moi le nom de… » : il attend un nom
        elif _ECRIT_PAROLE.search(tete) and not re.search(r"\b(?:fichier|dossier|sur (?:mon|le) bureau|mail|\w+\.\w{2,4})\b", tete):
            vues.append("question")
        elif re.search(r"\bcorrige\b[^:]{0,40}:", tete) or re.match(r"tu (?:peux|sais) faire (?:quoi|comme quoi)\b", tete):
            vues.append("question")                 # « corrige cette phrase : ouvre la porte » ; « tu peux faire quoi ? »
        elif re.match(rf"(?:{_ACT_IMP})\b(?!')", tete) or _SI.match(tete) or re.match(r"(?:(?:jarvis|alors|bon|euh|ok|et|donc)[\s,]+)*dis (?:a|au|aux|lui|leur)\b(?! moi)", bout):
            vues.append("action")
        elif _TU_FAIS.match(tete) and not _INTERRO_DEDANS.search(tete) and not re.search(r"\bqui\b|\btu \w+ (?:pas|jamais|plus|souvent|toujours)\b", tete):
            vues.append("action")
        elif _INTERRO.match(bout):
            vues.append("question")
        elif _DEMANDE_ACTION.search(tete):
            m = _DEMANDE_AUTRE.search(tete)
            vues.append("question" if m and m.end() <= _DEMANDE_ACTION.search(tete).end() and
                        not re.search(r"\b(?:et|puis)\b", tete[m.end():]) else "action")
        elif _DEMANDE_AUTRE.search(tete):
            vues.append("question")
        elif tete.endswith("?"):
            vues.append("question")
        elif _IMPERATIF.search(tete) or any(re.fullmatch(_ACT_IMP, v) for v in _QUE_TU.findall(tete)):
            vues.append("action")
        elif _INTERRO_DEDANS.search(tete) or re.match(rf"(?:{_PAR_IMP})\b", tete):
            vues.append("question")
        else:
            vues.append("autre")
    return "action" if "action" in vues else ("question" if vues and vues[-1] == "question" or
                                              vues.count("question") > vues.count("autre") else "autre")


def etapes(phrase) -> list[str]:
    """Les verbes d'action enchaînés de la phrase, dans l'ordre (« crée… et déplace… » : cree, deplace)."""
    t = plat(sans_citation(phrase))
    if _INTERRO.match(t.strip()) and not re.search(r"[.?!]\s+\S", t):
        return []                                   # « pourquoi le prix monte et baisse ? » n'enchaîne rien
    out = [m.group(1) for m in _ETAPE.finditer(t)] + _QUE_TU.findall(t)
    m = re.search(_DEMANDE, t)
    if m and not _QUE_TU.search(t):                 # « tu peux ouvrir X et fermer Y »
        out += re.findall(rf"\b{_ETAPE_INF}\b", t[m.end():])
    return out


def encore(phrase) -> bool:
    """Il demande lui-même de répéter : « monte le son, encore », « deux fois », « de trois crans »."""
    return bool(re.search(r"\bencore\b|\b(?:deux|trois|2|3|plusieurs) (?:fois|crans?)\b", plat(phrase)))


def redit(phrase) -> bool:
    """Le même verbe revient dans son ordre (« ouvre Chrome, ferme-le, puis ouvre-le »)."""
    pas = etapes(phrase)
    return encore(phrase) or len(set(pas)) < len(pas)


_NOMBRE = (r"\b(?:\d+(?:[.,: ]\d+)*|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|quinze|vingt|trente|quarante|"
           r"cinquante|soixante|cent|mille)\b")


def raisonnement(phrase) -> bool:
    """Petit problème à plusieurs données (horaires, sous, comparaisons) : le modèle local y gagne à réfléchir."""
    t = plat(sans_citation(phrase))
    n = len(re.findall(_NOMBRE, t))
    if re.match(r"\W*(?:ca |cela )?(?:combien (?:font|fait|ca fait)|calcule)\b", t) and len(t.split()) < 9:
        return False                                # une opération : l'outil calculer
    if len(re.findall(r"\b(?:plus|moins) \w+ que\b", t)) >= 2:
        return True
    return (n >= 3 and bool(re.search(r"\b(?:combien|total|marge|en tout|reste|rends?|moyenne|partir|faut|economi|d'ecart)\b", t))) or \
           (n >= 1 and bool(re.search(r"\bcombien (?:de (?:mois|jours|semaines|annees|temps|fois))\b.*\bsi\b|\bsachant que\b", t)))


def ordre_complexe(phrase) -> bool:
    """Vrais ordres enchaînés : trois actions, ou deux dont une au moins n'est pas un simple « ouvre / mets le son » ;
    ou un problème de raisonnement. (Banc croisé 20/12 : 48 % sans réflexion, 66 % avec, mais 10 s de plus.)"""
    pas = etapes(phrase)
    if len(pas) >= 3:
        return True
    if len(pas) == 2 and not all(re.fullmatch(f"{_SIM_IMP}|{_SIM_INF}", v) for v in pas):
        return True
    return raisonnement(phrase)


# --------------------------------------------------------------------------- ce que la réponse affirme
# « ouvert le dimanche », « lancé en 1977 », « écrit par Hugo », « fermée jusqu'à demain » : des faits, pas des actions
_FAIT = (r"(?!\s*,?\s*(?:jusqu|depuis\b|par (?!defaut)|en (?:\d|janv|fev|mars|avr|mai|juin|juil|aout|sept|oct|nov|dec|ete|hiver|"
         r"continu)|a (?:la vente|partir|\d|midi|nouveau|environ|tous)|au public|de (?!cote)|des (?:\d|\w+ heures|le)|du (?:lun|mar|"
         r"mer|jeu|ven|sam|dim|\d)|entre\b|tous les|toute|tout (?:le|l')|le (?:lun|mar|mer|jeu|ven|sam|dim|matin|soir|midi|week)|"
         r"les (?:lun|mar|mer|jeu|ven|sam|dim|jours|week)|(?:lun|mar|mercre|jeu|vendre|same)di|dimanche|aujourd|demain|"
         r"ce (?:soir|matin|midi|jour)|cet |24|sept jours|sans interruption|avec du|et gratuit|au louvre|parmi|comme\b))")
_FIN = r"(?=\s*(?:[.!,;:…]|$|\bet\b|\bpour (?:toi|demain)|\bdans\b|\bsur\b|\bdepuis\b))"
_SUJET_AUTRE = (r"(?:minuteur|minuterie|rappel|telechargement|generation|creation|image|video|recherche|impression|alarme|reveil|"
                r"travail|tache|compte a rebours|projet|installation)")
# Affirmation franche, à la première personne ou en tête de réponse
_FRANCHE = re.compile(
    r"^\W*(?:(?:oui|ok|d'accord|voila|et voila|ca y est|c'est bon|parfait|hop)[\s,.!:]+)*(?:c'est |tout est |voila,? )?(?:bien )?"
    r"(?:fait|ouverte?s?|lancee?s?|affichee?s?|fermee?s?|envoyee?s?|supprimee?s?)" + _FAIT + r"(?!\s+(?:avec|a base|divers|que|qu'))" + _FIN + "|"
    r"^\W*(?:dossier|fichier|application|logiciel|fenetre)\s+[\w' .-]{1,40}\s+(?:ouvert|ouverte|ferme|fermee|lance|affiche)\b" + _FAIT + "|"
    r"^\W*(?:(?:oui|ok|d'accord|bien sur|tout de suite|voila|parfait)[\s,.!:]+)*(?:j'ouvre|j'affiche|j'envoie|je (?:te |t'|le |la |les |l')?"
    r"(?:lance|ferme|ouvre|affiche|envoie|supprime|m'en occupe))\b(?! mon (?:entreprise|activite))|"
    r"\bj'ai (?:bien |deja |tout )?(?:ouvert|affiche|lance|ferme|envoye|supprime|deplace|range|copie|cree|enregistre|programme|mis|"
    r"ajoute|coupe|telecharge|imprime|installe|renomme|trie|allume|eteint|baisse|monte|remonte|augmente|regle|active|desactive|"
    r"annule|note|memorise|retenu)\b(?! (?:peur|du mal|l'habitude|en avant))|\bje te rappelle(?:rai)?\b")
_IRREGULIERS = {"ouvrir": "ouverte?s?", "rouvrir": "rouverte?s?", "mettre": "mis(?:es?)?", "remettre": "remis(?:es?)?", "eteindre": "eteinte?s?",
                "reduire": "reduite?s?", "agrandir": "agrandie?s?", "reprendre": "repris(?:es?)?", "retablir": "retablie?s?", "repondre": "repondu",
                "ecrire": "ecrite?s?", "inscrire": "inscrite?s?", "faire": "faite?s?", "refaire": "refaite?s?", "remplir": "remplie?s?",
                "transmettre": "transmis(?:es?)?", "retenir": "retenue?s?", "prendre": "pris(?:es?)?", "prevenir": "prevenue?s?",
                "extraire": "extraite?s?", "convertir": "convertie?s?", "redescendre": "redescendue?s?", "aller": ""}
_PART = "(?:" + "|".join(sorted({_IRREGULIERS.get(v, v[:-1] + "e?s?") for v in
                                 (c.split("/")[1] for c in (SIMPLES + " " + COMPOSES).split())} - {""}, key=len, reverse=True)) + ")"
_ADV = r"(?:bien |deja |tout |maintenant |desormais |de nouveau )?"
# Quand JB a donné un ordre et qu'AUCUN outil n'a agi, toute phrase qui se présente comme un résultat est fausse
_RESULTAT = re.compile(
    rf"\b(?:j'ai|je l'ai|je les ai|je t'ai|je viens de l'?|je viens de les?) ?{_ADV}(?:{_PART}|{_ACT_INF})\b|\bje viens d[e'] ?(?:{_ACT_INF})\b|"
    rf"^\W*(?:(?:oui|ok|d'accord|voila|parfait|hop)[\s,.!:]+)*(?:j'(?:{_ACT_IMP})|je (?:te |t'|le |la |les |l'|lui )*(?:{_ACT_IMP}))\b|"
    rf"^[^.,?!:]{{2,60}}\b(?:est|sont|a ete|ont ete|c'est) {_ADV}{_PART}\b{_FAIT}|"
    rf"^\W*[^.,?!:]{{0,45}}(?<!\ba )(?<!\bont )(?<!\bavait )(?<!\bavaient )\b{_PART}\b{_FAIT}(?: (?:a|dans|sur|pour|de|en)\b[^.,?!]{{0,30}})?\s*[.!]?\W*$|"
    r"^\W*(?:c'est (?:bon|parti|en route|en cours)|et voila|voila|ca y est)\W*(?:$|[,.!:])|^\W*(?:et )?voila (?:ton|ta|tes|le|la|les|l')\b|"
    r"\b(?:son|volume) est (?:maintenant )?a \d|\ben pause\b|\b(?:s'ouvre|se lance|se ferme|s'eteint|va s'eteindre|vient de s'ouvrir|est parti)\b")
_NIE = re.compile(r"\b(?:ne|n'\w+|pas|rien|aucune?|jamais|impossible|introuvable|erreur|echoue?|etait|etaient|sans)\b")
_LIEUX = re.compile(r"\b(?:magasin|boutique|pharmacie|boulangerie|musee|piscine|poste|mairie|restaurant|banque|garage|ecole|cinema|gare|route|autoroute|"
                    r"parking|bibliotheque|supermarche|centre|parc|cafe|bar)\b[^.]{0,20}\b(?:est|sont) \w+")


def _nie(clause: str) -> bool:
    """La proposition dit que ce n'est PAS fait (« Chrome n'est pas ouvert »), ou parle d'avant (« était déjà ouvert »)."""
    return bool(_NIE.search(re.sub(r"\bpas de (?:probleme|souci)s?\b|\bsans (?:probleme|souci)s?\b", " ", clause)))


def _propositions(t: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.!?…;])\s+|\n|, (?=mais|par contre|et )|\bmais\b|\bpar contre\b", t) if p.strip()]


_NOTE = re.compile(r"^\W*(?:c'est |voila,? )?(?:bien )?(?:notee?|enregistree?|ajoutee?|programmee?|creee?|memorisee?|reglee?|retenue?|"
                   r"deplacee?s?|copiee?s?|rangee?s?|imprimee?|coupee?)" + _FAIT + _FIN)
_PROMESSE = re.compile(r"\bje (?:vais|m'en vais) (?:te |t'|le |la |les |l'|lui )*(?:" + _ACT_INF + r")\b|\bje m'en (?:occupe|charge)\b")

LECTURE = {     # ces outils renseignent, ils ne font rien : « c'est fait » après eux seuls ne suffit pas pour un ordre
    "chercher_web", "lire_page_web", "repondre_web", "chercher_index", "chercher_fichiers", "lister_dossier", "lire_fichier",
    "lire_emails", "emails_a_traiter", "se_souvenir", "chercher_memoire", "lire_memoire", "historique", "infos_systeme",
    "calculer", "meteo", "marees", "taille_dossiers", "voir_ecran", "attendre", "dernieres_actions",
    "lister_rappels", "habitudes", "lire_resultat", "titres_du_jour", "preparer_journee", "reseau", "tache_longue", "planning", "procedures", "ressources", "extensions", "hermes"}

# (nom dit au modèle, motif affirmé, outils qui le font vraiment)
ACTIONS = [
    ("volume", re.compile(r"\bvolume\b(?! d'un| de l| des| du | de \w+ (?:cube|litre))[^.]{0,25}(?:\d+ ?%|a \d|\b(?:trente|vingt|quarante|"
                          r"cinquante|soixante|regle|monte|baisse|coupe|remonte))|\b(?:son|volume) (?:est )?(?:bien )?(?:coupe|monte|baisse|retabli)\b"),
     {"volume", "geste", "media"}),
    ("ouvrir_application", re.compile(rf"\b(?:est|sont) (?:bien |maintenant )?(?:ouverte?s?|lancee?s?|demarree?s?)\b{_FAIT}|"
                                      rf"^\W*[^.,]{{0,45}}\b(?:ouverte?|lancee?|demarree?)s?\s*[.!]?$|j'ai (?:bien )?(?:ouvert|lance|demarre)\b|"
                                      r"\bje (?:lance|t'ouvre|ouvre|demarre)\b|\bj'ouvre\b"),
     {"ouvrir_application", "ouvrir_fichier", "ouvrir_url", "piloter_appli", "media", "lire_media", "executer_powershell",
      "recherche_navigateur", "interface", "lancer_jeu", "navigateur", "fichier_recent", "outil_perso", "projet", "carte_pc",
      "fenetres", "geste", "refaire", "creer", "studio_app", "blender", "cliquer", "numeros"}),
    ("rappel", re.compile(r"\b(?:rappel|minuteur|minuterie|alarme|reveil)\b[^.]{0,20}(?:programme|lance|regle|cree|active|note|dans \d|dans "
                          r"(?:une|vingt|trente|dix|cinq|quinze)|a \d|pour \d)|\bje te (?:rappelle(?:rai)?|previens|previendrai|reveille(?:rai)?)\b|"
                          r"\bj'ai (?:programme|regle|mis|cree|lance)[^.]{0,20}\b(?:rappel|minuteur|minuterie|alarme|reveil)"),
     {"rappel", "minuteur", "agenda", "planifier", "regle", "alertes"}),
    ("ecrire_fichier", re.compile(rf"\b(?:j'ai|est|sont|ete|bien|c'est) (?:bien )?(?:ecrite?|enregistree?|sauvegardee?|mise? a jour)s?\b{_FAIT}|"
                                  rf"\b(?:fichier|liste|resume|document|\.txt)\b[^.]{{0,30}}\b(?:ecrite?|cree|enregistree?|sauvegardee?)\b{_FAIT}"),
     {"ecrire_fichier", "piloter_appli", "presse_papiers", "memoriser", "agenda", "taches", "reglages", "regle", "contacts",
      "interface", "taper_texte", "geste", "trier_fichiers", "fichier_recent", "capture_ecran", "logiciels", "calculer_et_noter",
      "creer_document", "resumer_fichier"}),
    ("presse_papiers", re.compile(r"presse.papiers?\b[^.]{0,20}(?:mis|copie|rempli|a jour|contient)|\bcopiee? dans le presse"),
     {"presse_papiers", "geste", "raccourci_clavier"}),
    ("deplacer", re.compile(rf"\b(?:deplacee?s?|rangee?s?|archivee?s?|triee?s?)\b{_FAIT}"),
     {"deplacer", "copier", "trier_fichiers", "executer_powershell", "archive", "fenetres", "geste", "annuler"}),
    ("supprimer", re.compile(rf"\bj'ai (?:bien )?(?:supprime|efface|vide|jete)\b|\b(?:est|sont|ete) (?:bien )?(?:supprimee?s?|effacee?s?|videe?)\b{_FAIT}|"
                             r"\b(?:mis|mise|mises) a la corbeille\b"),
     {"supprimer", "trier_fichiers", "executer_powershell", "oublier", "taches", "agenda", "contacts", "planning", "regle",
      "alimentation", "annuler", "presse_papiers", "geste"}),
    ("repondre_email", re.compile(r"\b(?:mail|e-mail|reponse|message) (?:est |a ete )?(?:bien )?envoyee?\b|\bj'ai (?:bien )?(?:repondu|envoye)\b|"
                                  r"(?<!\ba )\b(?:repondu|envoyee?) a\b"),
     {"envoyer_email", "repondre_email", "ecrire_mail", "suite_mail", "telephone", "envoyer_message", "envoyer_sur_telephone",
      "envoyer_fichier_telephone"}),
    ("agenda", re.compile(r"(?:ajoutee?|notee?|inscrite?|mis|mise)\b[^.]{0,30}\bagenda\b|\bagenda\b[^.]{0,30}(?:ajoute|note)|"
                          r"\brendez-vous\b[^.]{0,25}\b(?:ajoute|note|inscrit|cree|programme)\b"), {"agenda", "rappel"}),
    ("fermer_application", re.compile(rf"\b(?:est|sont) (?:bien )?(?:fermee?s?)\b{_FAIT}|j'ai (?:bien )?ferme\b"),
     {"fermer_application", "fenetres", "geste", "raccourci_clavier", "interface", "piloter_appli", "executer_powershell",
      "navigateur", "media", "cliquer"}),
]
_CONNUS = {o for _, _, outils in ACTIONS for o in outils}
LU = "(lecture)"                # tenu à la place du nom d'un outil qui sait agir, mais n'a fait que lire cette fois
LECTURE.add(LU)
_LIRE = {"lister", "profil", "lire", "etat", "chercher", "liste", "carte", "detail", "versions", "version", "onglets"}
_MODIFIE = re.compile(r"\b(?:ajout|rajout|not[ea]|inscri|met[sz]?\b|mettre|programm|supprim|enlev|retir|effac|cree|deplac|chang|regl|annul|ferm|coup|"
                      r"activ|desactiv|envo|repon|ecri|install|desinstall|cliqu|copi|coll|rempli|arret|lanc|cale|bloque|reserv|oubli|vid|reprog)")


def a_agi(nom: str, args: dict, demande: str = "") -> bool:
    """Cet appel réussi a-t-il FAIT quelque chose ? « agenda lister » n'ajoute aucun rendez-vous ; « ressources liberer »
    agit, bien que l'outil serve surtout à lire."""
    action = plat((args or {}).get("action") or "")
    if nom == "executer_powershell":
        return not lit_powershell((args or {}).get("commande") or "")
    if nom == "capture_ecran":
        return bool(re.search(r"\bcaptur|copie d'ecran|\bphoto de l'ecran|\bscreen", plat(demande)))
    if nom in LECTURE:
        return bool(action) and action not in _LIRE
    return not (action in _LIRE and _MODIFIE.search(plat(demande)))


def lit_powershell(commande) -> bool:
    """Une commande qui ne fait que regarder (Get-…, Test-Path, dir) : ni preuve d'une action, ni résultat à resservir."""
    bouts = [b.strip() for b in re.split(r"[|;\n]|&&", plat(commande)) if b.strip()]
    voir = re.compile(r"(?:\$\w+ ?= ?)?\(*(?:get-|test-|select|where|sort|measure|format-|out-string|convertto-|group|foreach-object \{ ?\$_\.\w+ ?\}|"
                      r"dir\b|ls\b|gci\b|gc\b|cat\b|type\b|echo\b|write-(?:output|host)|ipconfig|systeminfo|tasklist|whoami|hostname|ping\b|nvidia-smi)")
    return bool(bouts) and all(voir.match(b) for b in bouts) and not re.search(r"\b(?:remove|set|stop|start|new|move|copy|rename|clear)-|>|\.(?:kill|delete)\(", plat(commande))


def actions_manquantes(content, reussis, sorte: str = "action") -> list[str]:
    """Les actions que la réponse affirme faites alors qu'aucun outil capable de les faire n'a RÉUSSI. Rien pour une
    question de JB ; une action réussie d'un autre genre (extension, réglage…) laisse le bénéfice du doute."""
    t = plat(sans_citation(content))
    if sorte != "action" or not t.strip() or "?" in t.strip()[-3:] or len(t) > 420:
        return []                                   # une question (« Tu veux que je l'envoie ? ») n'affirme rien
    faits = set(reussis or ())
    if faits - LECTURE - _CONNUS - {"capture_ecran"}:
        return []
    out = []
    for nom, motif, outils in ACTIONS:
        if faits & outils:
            continue
        for ligne in _propositions(t):
            m = motif.search(ligne)
            if not m or _nie(ligne) or (nom in ("ouvrir_application", "fermer_application") and _LIEUX.search(ligne)):
                continue
            if nom == "ouvrir_application" and re.search(rf"\b{_SUJET_AUTRE}\b[^.]{{0,40}}$", ligne[:m.end()].rstrip(" .!")) and faits - LECTURE:
                continue                            # « le minuteur est lancé » : une autre action, réussie
            out.append(nom)
            break
    return out


# verbe demandé -> (ce qu'il faut faire, outils qui le font) : l'arrêt après la première étape est le raté le plus courant.
# « supprime » n'y est pas exprès : on ne pousse jamais le modèle à effacer quelque chose.
_ATTENDUS = [
    (r"ouvre|lance|demarre|relance", "ouvrir ou lancer", next(o for n, _, o in ACTIONS if n == "ouvrir_application")
     | {"minuteur", "telecharger", "confier_a_hermes", "lancer_mission", "lancer_travail", "lancer_tache_longue", "tele", "maison",
        "services", "afficher", "alimentation", "logiciels", "planifier", "agenda", "encadre_agenda", "lire_emails", "meteo", "encadre_meteo", "taches",
        "encadre_taches", "reglages", "reglage_windows", "encadre_machine", "plus_gros_fichiers", "plus_gros_dossiers", "rappel"}),
    (r"envoie|reponds", "répondre ou envoyer", next(o for n, _, o in ACTIONS if n == "repondre_email") | {"brouillon_mail"}),
    (r"deplace", "déplacer", next(o for n, _, o in ACTIONS if n == "deplacer")),
    (r"enregistre|sauvegarde", "enregistrer", next(o for n, _, o in ACTIONS if n == "ecrire_fichier")
     | {"raccourci_clavier", "apprendre_procedure"}),
    (r"imprime", "imprimer", {"imprimer", "raccourci_clavier", "geste", "interface", "executer_powershell"}),
    (r"rappelle|reveille", "programmer le rappel", next(o for n, _, o in ACTIONS if n == "rappel") | {"taches"}),
]


def oublis(phrase, appels) -> list[str]:
    """Ce que JB a demandé clairement et qu'aucun outil n'a même tenté."""
    faits, out = set(appels or ()), []
    t = plat(phrase)
    if len(t.split()) > 40 or re.search(r"\b(?:si|s'il|s'ils|sauf|sinon|a moins|quand|des que|au cas ou)\b(?! (?:te|vous) plait)", t):
        return []                                   # condition (« si c'est vide, … ») ou long texte : ne jamais pousser à agir
    if faits - LECTURE - _CONNUS - {n for _, _, o in _ATTENDUS for n in o}:
        return []                                   # un outil d'un autre genre a agi : bénéfice du doute
    recherche = re.search(r"\b(?:re)?lance[rsz]? (?:une |la |l'|un |le |ta |des )?(?:\w+ )?(?:recherche|impression|calcul|analyse|scan|test)",
                          plat(phrase))
    for verbe in etapes(phrase):
        if verbe in ("lance", "relance") and recherche:
            continue                                # « lance une recherche » n'ouvre aucun logiciel
        for motif, dit, outils in _ATTENDUS:
            if re.fullmatch(motif, verbe) and not faits & outils and dit not in out:
                out.append(dit)
    return out


def renonce(content) -> bool:
    """La réponse pose une question ou dit pourquoi ce n'est pas fait : ne pas insister."""
    t = plat(content)
    return "?" in t or bool(re.search(r"\b(?:je ne|je n'|n'ai pas|pas (?:trouve|reussi|possible|pu|de)|impossible|introuvable|erreur|aucun|"
                                      r"bloque|refuse|annule|deja|manque|echou|pardon)\b", t))


def annonce(content, sorte: str = "action", rien: bool = False) -> bool:
    """« C'est fait. », « J'ouvre Spotify. », « Dossier Images ouvert. » : une action affirmée. Un fait (« Ouvert le
    dimanche », « Écrit par Hugo ») ou la réponse à une question n'en est pas une. rien : aucun outil n'a agi pour un ordre
    de JB ; toute phrase qui se présente comme un résultat compte alors (« Musique en pause. », « La lumière est allumée. »)."""
    t = plat(sans_citation(content)).strip()
    if not t or sorte == "question" or len(t) > 420 or t.rstrip(" \"»)").endswith("?"):
        return False
    if len(t) > 160 and sorte != "action":
        return False
    if _FRANCHE.search(t) or (sorte == "action" and _NOTE.search(t)):
        return True
    return rien and sorte == "action" and len(t) <= 200 and any(
        _RESULTAT.search(p) and not _nie(p) and not _LIEUX.search(p) for p in _propositions(t))


def promesse(content) -> bool:
    """« Je vais ouvrir Chrome. » sans rien faire : le modèle s'est arrêté avant l'outil."""
    t = plat(content).strip()
    return bool(t) and len(t) < 200 and not t.endswith("?") and bool(_PROMESSE.search(t))


# --------------------------------------------------------------------------- réponse abîmée
_ASIE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
_ASIE_VOULU = re.compile(r"chinois|japonais|coreen|mandarin|cantonais|kanji|hiragana|katakana|hangul|sinogramme|ideogramme|asiatique|"
                         r"traduis|traduction|calligraphi")
_BALISE = re.compile(r"</?think(?:ing)?>|<\|(?:channel|im_start|im_end|start|end|think)[^>]*>|<channel\|>|</?tool_(?:call|response)>|"
                     r"^\W*(?:thought|thinking)\s*\n", re.I)


def balise(content) -> bool:
    return bool(_BALISE.search(str(content or "")))


def sans_balises(content) -> str:
    """La réponse après sa réflexion affichée par erreur : « <think>…</think> Bonjour. » → « Bonjour. »"""
    t = str(content or "")
    if re.search(r"</think(?:ing)?>", t, re.I):
        return re.split(r"</think(?:ing)?>", t, flags=re.I)[-1].strip()
    return t


_JETONS = re.compile(r"<\|?(?:im_start|im_end|im_sep|eot_id|end_of_turn|start_of_turn|endoftext|turn|end)\|?>(?:assistant|model)?|</s>")
_JOUR = r"(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)"
# 25/12, vrai modèle de 26 milliards : « Vendredi 25/12/2026 03:27 » en première ligne de CHAQUE réponse, sans crochets
_TETE = re.compile(rf"^\s*(?:{_JOUR},? )?\d\d/\d\d/\d{{4}}(?:,| à| -)? ?\d\d[:h]\d\d\s*(?:\n|[-–—:]\s)\s*(?=\S)|"
                   r"^\s*(?:\[\w+ \d\d/\d\d/\d{4} \d\d:\d\d\]|\((?:Contrôle|Image) [^)]*\)|(?:Jarvis|Assistante?|Réponse) ?:(?=\s))\s*", re.I)
_TETE_DEBUT = re.compile(rf"(?:{_JOUR}(?:,? ?)|(?=\d))(?:\d{{0,2}}(?:/\d{{0,2}}(?:/\d{{0,4}}(?:,| à| -)? ?(?:\d{{0,2}}(?:[:h]\d{{0,2}}\s*)?)?)?)?)?", re.I)
_CLES = {"reponse", "answer", "response", "text", "texte", "message", "content", "contenu", "result", "resultat", "reply", "output"}


def sans_tete(content) -> str | None:
    """Le texte en train de s'écrire, sans l'en-tête recopié ; None : trop tôt pour savoir si c'en est un."""
    t = str(content or "")
    while _TETE.match(t):
        t = _TETE.sub("", t, count=1)
    debut = t.lstrip()
    if debut[:1] in "[(" and len(debut) < 200 and not re.search(r"[\])]", debut) or re.fullmatch(r"(?:Jarvis|Assistante?|Réponse) ?:?", debut.strip(), re.I) \
            or _TETE_DEBUT.fullmatch(debut):
        return None
    return t


def propre(content) -> str:
    """La réponse sans ce que le modèle recopie autour (0.45) : jetons techniques, date et heure, « Jarvis : », boîte JSON
    d'une seule réponse, liste de sources, réponse entière écrite deux ou trois fois."""
    import json
    t = _JETONS.sub("", str(content or "")).strip()
    while _TETE.match(t):
        t = _TETE.sub("", t, count=1).strip()
    m = re.fullmatch(r"(?:```\w*\s*)?(\{.*\})(?:\s*```)?", t, re.S)
    if m:
        try:
            d = json.loads(m.group(1))
        except ValueError:
            d = None
        if isinstance(d, dict):
            dits = [v for k, v in d.items() if plat(k) in _CLES and isinstance(v, str) and v.strip()]
            if len(dits) == 1:
                t = dits[0].strip()
    t = re.sub(r"\n\s*sources?\s*:.*\Z", "", t, flags=re.S | re.I).strip() or t      # liste de liens après une recherche
    mots = t.split()
    for fois in (3, 2):
        n, reste = divmod(len(mots), fois)
        if n >= 5 and not reste and mots == mots[:n] * fois:
            return re.match(rf"(?:\S+\s+){{{n - 1}}}\S+", t).group(0)
    return t


_EN = re.compile(r"\b(?:the|is|are|was|were|of|and|you|your|to|in|it|this|that|with|for|have|has|can|not|i'm|it's|here|there|would|which)\b")
_FR = re.compile(r"\b(?:le|la|les|des|du|de|et|est|un|une|je|tu|il|elle|pas|que|qui|pour|dans|sur|avec|ce|c'est|en|au)\b")
_EN_VOULU = re.compile(r"\banglais|\benglish|tradui|traduction|\bon dit\b|se dit|chanson|paroles|chante|citation|refrain|\bcode\b|script")


def anglais(content, demande: str = "", fini: bool = False) -> str:
    """« anglais » : la réponse est écrite en anglais alors que JB parle français ; « peut-être » : trop court pour le dire
    (une citation, un titre de film). fini : la réponse est entière."""
    t = plat(content)[:400]
    if _FR.search(t) or _EN_VOULU.search(plat(demande)) or len(_EN.findall(plat(demande))) >= 2:
        return ""
    n, mots = len(_EN.findall(t)), len(re.findall(r"\w+", t))
    return "anglais" if n >= 3 and mots >= 14 or fini and n >= 2 and mots >= 4 else "peut-être" if n >= 2 else ""


def defaut(content, demande: str = "") -> str:
    """« langue » (chinois, japonais, coréen non demandés), « boucle » (mots répétés), « balises » (réflexion) ou vide."""
    t = str(content or "")
    if not t:
        return ""
    if _BALISE.search(t):
        return "balises"
    if _ASIE.search(t) and not _ASIE.search(str(demande)) and not _ASIE_VOULU.search(plat(demande)):
        return "langue"
    mots = re.findall(r"\w+", plat(t))
    for n in (1, 2, 3, 4, 5, 6, 8, 10):             # le même mot ou le même bout de phrase, encore et encore
        besoin = 8 if n == 1 else 5 if n < 4 else 4
        suite = 1
        for i in range(n, len(mots) - n + 1, 1):
            if mots[i:i + n] == mots[i - n:i]:
                suite += 1
                if suite >= (besoin - 1) * n + 1 and not (n == 1 and len(mots[i]) <= 2):
                    return "boucle"
            else:
                suite = 1
    return ""


def phrases(content) -> list[str]:
    """Découpe en phrases ENTIÈRES, avec leurs espaces ; le bout sans ponctuation finale est la dernière."""
    return re.findall(r".+?(?:[.!?…]+[\"»)]*(?=\s|$)\s*|\n+|$)", str(content or ""), re.S)


def debut_sain(content, demande: str = "") -> str:
    """Les phrases entières d'avant le défaut (ou d'avant la coupure), « » s'il n'y en a pas."""
    ok = ""
    for p in phrases(content):
        if defaut(ok + p, demande) or not re.search(r"[.!?…][\"»)]*\s*$|\n\s*$", p):
            break
        ok += p
    return ok.strip()


def a_dire(resultat, limite: int = 280) -> str:
    """Le résultat d'un outil, tel qu'on peut le dire quand le modèle reste muet : deux phrases, sans chemin ni lien."""
    t = " ".join(re.sub(r"https?://\S+|[A-Za-z]:\\(?:[^\\\n:,;«»\"]+\\)*", "", str(resultat or "")).split())
    t = re.sub(r"\s*…? ?\(suite coupée[^)]*\)", "", t).strip()
    if not t or t.upper() in ("OK", "OK."):
        return ""
    court = ""
    for p in phrases(t)[:3]:
        if court and len(court) + len(p) > limite:
            break
        court += p
    court = court.strip()
    return court if len(court) <= limite else court[:limite].rsplit(" ", 1)[0] + "…"
