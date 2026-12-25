"""Document en direct (0.45) : quand la demande appelle un contenu (résumé de livre, explication, comparaison, plan,
tutoriel, lettre…), le modèle répond en UN appel : une ou deux phrases à dire, une ligne « --- », puis le document
en markdown simple. La voix dit l'essentiel pendant que le document s'écrit dans l'encadré (artefacts.py).

- veut_document(phrase) : cette demande appelle-t-elle un document ? (sans modèle, sans réseau, au doute : non)
- modification(phrase)  : « raccourcis-le », « ajoute une partie sur… » : reprend le document affiché
- consigne(…)           : la forme attendue, ajoutée à la FIN de la demande (le préfixe en cache ne bouge pas)
- Decoupeur             : sépare au vol ce qui se dit de ce qui s'affiche, même si le modèle oublie la consigne
- Seance                : ce que core.py utilise (préparer, recevoir le flux, conclure)
"""
from __future__ import annotations

import re
import time

from .direct import fold

# --------------------------------------------------------------------------- reconnaître la demande
_TETE = re.compile(
    r"^(?:\W|(?:ok(?:ay)?|bon|ben|bah|alors|dis|hey|he|eh|et|euh|heu|hum|ah|oh|oui|allez|aller|vas y|du coup|sinon|maintenant|ensuite|apres|en fait|tiens|ecoute|stp|svp|jarvis|s'il te plait|"
    r"est ce que|dis moi|"
    r"(?:tu|vous) (?:peux|pourrais|pouvez|pourriez|veux bien|voudrais bien|saurais)|(?:peux|pourrais|sais) tu|"
    r"(?:j'|je )(?:aimerais|voudrais|veux|souhaite|souhaiterais|cherche)(?: bien)?(?: que tu)?|j'ai (?:besoin|envie) que tu|"
    r"il me (?:faut|faudrait))(?!\w)|j'ai (?:besoin|envie) (?:d'|de ))+")
_TU_ME = re.compile(r"^tu (?:me |m'|nous )(\w+)")           # « tu me résumes Dune », « tu m'expliques »… : dit comme un ordre

# Ce que la demande touche dans le PC, la vie de JB ou la création d'images : jamais un document
_PC = re.compile(
    r"\b(?:mes|mon|ma|nos|notre) (?:e ?mails?|mails?|courriels?|messages?|agenda|rendez vous|journee|semaine de|taches?|rappels?|"
    r"fichiers?|dossiers?|photos?|factures?|notes?|contacts?|onglets?|bureau|telechargements?|disques?|liste|courses|telephone|"
    r"ecran|pc|ordinateur|ordi|musique|playlists?)\b|"
    r"\b(?:liste|listes) (?:de |des )?(?:courses|taches|choses a faire|achats|lecture spotify)\b|\bplaylists?\b|"
    r"\b(?:fichiers?|dossiers?|programmes?|processus|applis?|applications?|logiciels?|onglets?|fenetres?) "
    r"(?:(?:du|de mon|de la|de ce|sur le|sur mon|sur la) (?:pc|ordi\w*|bureau|disque|machine|dossier|cle|carte)|ouverts?|ouvertes?|installes?|installees?|en cours|"
    r"qui (?:tourne\w*|sont|prenne\w*|consomme\w*|rame\w*))\b|"
    r"\btableau de bord\b|\b(?:excel|powerpoint|word|google (?:doc|sheet)s?|bloc notes|notepad)\b|"
    r"\b(?:programme|chaine|soiree)s? tele\b|\ba la tele\b|\bprogrammes? (?:de |du )?(?:tf1|france \d|m6|canal|arte|w9|ce soir|cinema|la chaine)\b|"
    r"\bsur (?:youtube|google|amazon|leboncoin|le bon coin|netflix|spotify|deezer|facebook|instagram|tiktok|twitch)\b|"
    r"\bmeteo\b|\bquel temps\b|"
    r"\b(?:script|programme|code|fonction|macro|bot|appli|application|site|logiciel|jeu|outil|extension|page web|page html)s? "
    r"(?:en|qui|pour|python|javascript|web|html|powershell|vba|arduino)\b|"
    r"\b(?:un|une|le|la|mon|petite?|nouvelle?|nouveau) (?:appli|application|site|jeu video|logiciel|script|convertisseur|calculateur)\b")
_IMAGE = re.compile(r"\b(?:images?|photos?|videos?|dessins?|dessine|logos?|affiches?|illustrations?|wallpaper|fonds? d'ecran|"
                    r"musique|chanson audio|montage|animation|gif|avatar|portrait|comfyui|workflow)\b")
_ACTION = re.compile(
    r"^(?:ouvre|ouvrir|ferme|fermer|lance|lancer|demarre|arrete|stop|coupe|monte|baisse|mets|met|mettre|remets|joue|pause|passe|"
    r"envoie|envoyer|reponds|appelle|telecharge|installe|desinstalle|supprime|efface|deplace|copie|colle|renomme|range|trie|"
    r"imprime|clique|tape|appuie|scrolle|descends|remonte|zoome|agrandis|reduis|verrouille|eteins|allume|redemarre|"
    r"rappelle|programme (?:un|une|le|la|l'|ca)|note|retiens|memorise|oublie|annule|cherche (?:sur|dans)|trouve (?:le|la|mon|ma|mes)|"
    r"regarde|active|desactive|connecte|deconnecte|branche|va |vas |affiche (?:le|la|les|mes|mon|ma|l')|montre (?:moi )?(?:le|la|les|mes|mon|ma|l')|"
    r"enregistre|sauvegarde|lis\b|lire\b|dicte|chante|calcule|combien|quand|ou est|ou se|qui (?:est|a|etait)|quelle heure)")
_COURT = re.compile(r"\b(?:en (?:une|deux|1|2|quelques) (?:phrases?|mots?|lignes?)|en un mot|juste a l'oral|a l'oral|de vive voix|"
                    r"sans (?:document|artefact|encadre|fenetre|rien afficher)|(?:tres )?brievement|vite fait|en bref|en gros)\b")
_FORCE = re.compile(r"\b(?:dans|sous forme d'|avec|en|fais(?: moi)?|cree(?: moi)?|prepare(?: moi)?|ecris(?: moi)?|redige(?: moi)?|ouvre(?: moi)?|affiche(?: moi)?|montre(?: moi)?)"
                    r" ?(?:un|une)? ?(?:bel |beau |joli |petit |grand )?(?:artefact|document|encadre|fiche|dossier)"
                    r" (?:qui (?:explique|resume|compare|presente|raconte)|sur |a propos|complet sur|detaille sur|pour (?:comprendre|apprendre|expliquer))")
_LECON = r"(?:une? |des |le |la |les |l'|un petit |une petite |un bon |une bonne |un vrai |une vraie |\d+ |quelques |plusieurs |deux |trois |quatre |cinq |six |sept |huit |dix |quinze |vingt )"
_QUALIF = r"(?:(?:petite?|grande?|bonn?e?s?|belle?|jolie?|vraie?|meilleure?s?|courte?|longue?|simple|complet|complete|nouveaux|premiere?s?|principa(?:le|ux|les)|grandes?|vraies?|autres?) )*"
_NOMS = (
    ("resume", r"resumes?|syntheses?|synopsis|fiches? de lecture|(?:l')?intrigue"),
    ("comparaison", r"comparaisons?|comparatifs?|tableaux? comparatifs?|differences?|avantages?|inconvenients|points? forts?"),
    ("chronologie", r"chronologies?|frises?(?: chronologiques?)?|dates? (?:cles?|importantes?|de l'histoire|de la|du)"),
    ("biographie", r"biographies?|bio\b"),
    ("tutoriel", r"tutoriels?|tutos?|guides?|modes? d'emploi|pas a pas|procedures?|marche a suivre|cours|lecons?"),
    ("programme", r"plannings?|programmes? (?:de|d'|sportif|minceur|pour|sur|detaille|complet|hebdomadaire)|itineraires?|circuits?|emplois? du temps|routines? (?:de|d'|sportive|du|pour|beaute|matinale)"),
    ("plan", r"plans? (?:de|d'|pour|detaille|marketing|sur|en|complet|du|des|en)|strategies?|feuille de route|business ?plan"),
    ("texte", r"lettres?|discours|poemes?|dissertations?|redactions?|essais?|articles?|textes?|courriers?|nouvelles? (?:de|sur|policiere)|contes?|histoires?|"
              r"exposes?|argumentaires?|toasts?|eloges?|scenarios?|slogans?|communiques?|description (?:de|pour)|lettres? de motivation|cv\b|annonces?|posts?|legendes?"),
    ("idees", r"idees|suggestions|propositions|activites|cadeaux|prenoms|noms? (?:de|pour)"),
    ("methode", r"methodes?|conseils?|astuces?|techniques?|exercices?|etapes|facons? de|strategies"),
    ("liste", r"listes? (?:des?|d'|complete)|check ?lists?|tableaux? (?:des?|d'|avec|recapitulatif|qui)|top \d+|classements? (?:des?|d')|fiches? (?:de revision|revision|sur|technique|recap\w*)"),
    ("explication", r"topos?|tours? d'horizon|explications?|explication detaillee|analyses?|presentations? (?:de|du|des|sur)|introduction (?:a|au|aux)|"
                    r"causes?|consequences?|raisons|origines?|quiz|questions? (?:sur|de)"),
)
_CREE = (r"(?:fais|fait|faire|ecris|ecrire|redige|rediger|prepare|preparer|donne|donner|propose|proposer|cree|creer|dresse|dresser|etablis|trouve|trouver|"
         r"construis|elabore|file|balance|me faire|m'ecrire|m'ecrives|me fasses|me donnes|me donner|me rediger|me prepares|me trouver|compose|composer|invente|inventer|montre|sors|organise|organiser|imagine|affiche|concocte|bricole|pond|ponds|planifie|suggere|"
         r"conseille|avoir|genere|generer|cherche|chercher|recherche)")
_AMORCE = re.compile(rf"^(?:{_CREE}(?: moi| nous)? )?(?:{_LECON})?{_QUALIF}")
_VERBE_CREE = re.compile(rf"^{_CREE}\b")
_CONSTAT = re.compile(r"\b(?:est|sont|etait|etaient|c'est|sera|seront|se trouve|marche|manque|existe|vient|arrive|plait|commence|a ete|ont ete|ou)\b")
_PANNE = re.compile(r"^pourquoi .*\b(?:pc|ordi(?:nateur)?|windows|wi ?fi|volume|son|micro|ecran|imprimante|clavier|souris|telephone|tele|disque|batterie|"
                    r"bluetooth|reseau|connexion|chrome|spotify|appli(?:cation)?|logiciel|mise a jour|ventilateur|jarvis)\b")
_PROGRAMME_VIE = re.compile(r"\b(?:entrainement|muscu\w*|sport\w*|course|courir|revisions?|regime|repas|menage|formation|vacances|sejour|voyage|semaine|journee|"
                            r"jardin\w*|yoga|fitness|forme|lecture|poids|minceur|etirements?|natation|velo|soiree|activites|week end|remise|abdos?|gainage|marche|sommeil|detox)\b")
_OEUVRE = r"(?:films?|livres?|romans?|bouquins?|serie|series|bd|manga|piece)"
_VERBES = (
    ("resume", re.compile(r"^(?:resume|resumer|synthetise|me resumer|me resumes|fais le resume)\b")),
    ("comparaison", re.compile(r"^(?:compare|comparer|me compare[rs]?)\b|\b(?:difference|differences) entre\b.+\bet\b|\bavantages (?:et|ou) (?:les |des )?inconvenients\b|"
                               r"\b(?:les )?pour et (?:les )?contre\b")),
    ("explication", re.compile(r"^(?:explique|expliquer|m'explique[rs]?|detaille|developpe|decris|decrypte|vulgarise|analyse|presente|parle(?: moi| nous)? (?:de|du|des|d')|me parler (?:de|du|des|d')|"
                               r"(?:dis |raconte )?(?:moi )?tout (?:ce que tu sais |savoir )?sur|apprends(?: moi)?|fais moi comprendre|comprendre|en savoir plus sur|savoir plus sur)")),
    ("biographie", re.compile(r"(?:^|, ?| et )(?:raconte|retrace)(?: moi| nous)? (?:la|sa|leur) vie\b")),
    ("chronologie", re.compile(r"^(?:raconte|retrace)(?: moi| nous)? les grandes")),
    ("resume", re.compile(rf"^(?:raconte|c'est quoi|quelle est|donne)(?: moi| nous)? (?:l'intrigue (?:de|du|des|d')|(?:l'histoire )?(?:le |la |l'|du |de la |de l'|de |d')?{_OEUVRE}\b)|"
                          r"^(?:c'est quoi|quelle est) l'histoire (?:de |du |des |d')(?!(?:ce|cet|cette|ces|mon|ma|mes|ton|ta|tes)\b)|"
                          r"^(?:de quoi (?:ca )?(?:parle(?:nt)?|raconte)|(?:ca|il|elle) (?:parle de quoi|raconte quoi))\b(?!,? ?(?:ce|cet|cette|ces|ton|ta|tes|tu|on|vous|la)\b)")),
    ("recit", re.compile(r"^(?:raconte|retrace)(?: moi| nous)? (?:un peu )?l'histoire (?:de|du|des|d')")),
    ("explication", re.compile(r"^(?:(?:dis|dites|donne) )?(?:m'en|moi en) (?:un peu )?plus (?:sur|a propos)")),
    ("programme", re.compile(r"^(?:organise|planifie|prepare|imagine|concocte|propose)(?: moi| nous)? (?:un |une |mon |notre )(?:petite? |beau |belle )?(?:voyages?|sejours?|week ends?|road ?trips?|escapades?|vacances)\b(?!.*\b(?:pas cher|billets?|vols?)\b)")),
    ("texte", re.compile(r"^(?:redige|rediger|me rediger)\b")),
    ("traduction", re.compile(r"^(?:traduis|traduire)(?: moi)? (?:ce|cet|cette|le) (?:texte|document|article|paragraphe|lettre)\b")),
    ("methode", re.compile(r"^aide(?: moi| nous)? a (?:preparer|organiser|rediger|choisir|reviser|comprendre|trouver des|planifier|ecrire|apprendre|progresser)")),
)
_QUESTIONS = (
    ("methode", re.compile(r"^comment (?:faire|bien |on (?:fait|peut|change|remplace|repare|prepare|construit|installe un|plante|nettoie)|fait on|s'y prendre|"
                           r"(?:reussir|apprendre|preparer|changer|reparer|nettoyer|construire|planter|cultiver|perdre|gagner|economiser|investir|negocier|organiser|"
                           r"choisir|fabriquer|demarrer|creer une entreprise|arreter|ameliorer|debuter|se debarrasser|enlever|entretenir|reviser|ecrire|monter un|devenir|obtenir))")),
    ("explication", re.compile(r"^comment (?:ca (?:fonctionne|marche) (?:un|une|le|la|les|l')|(?:fonctionne|marche|fonctionnent|marchent|se forme|se forment|est ne|sont nes|est nee|naissent|nait|expliquer) )")),
    ("explication", re.compile(r"^pourquoi (?!(?:tu|t'|vous|toi|ca|pas|mon|ma|mes|moi|je|j'|mon pc|c'est pas|il ne marche|elle ne marche)\b)\S+(?: \S+){2,}")),
    ("liste", re.compile(r"^(?:quels|quelles|quels sont|quelles sont|c'est quoi|ce sont quoi) (?:sont )?(?:les |mes )?(?:\d+ |deux |trois |quatre |cinq |dix )?"
                         r"(?:meilleure?s?|differente?s?|principa(?:les|ux)|grandes?|etapes?|causes?|consequences?|avantages?|inconvenients?|symptomes?|"
                         r"bienfaits?|effets?|regles?|types?|sortes?|themes?|personnages?|raisons|activites|incontournables|outils pour|exercices?|erreurs)\b")),
    ("idees", re.compile(r"^que (?:faire|visiter|voir|offrir|cuisiner|lire|regarder) (?:a|au|en|aux|dans|pour|avec|ce|quand|comme|sur|cette)\b|"
                         r"^qu'est ce qu(?:e je|'on) (?:peut|pourrais|peux|pourrait) (?:faire|visiter|voir|offrir|lire) (?:a|au|en|aux|dans|pour)\b")),
)
_PAS = re.compile(
    r"^comment (?:ca va|vas? tu|tu |s'appelle|on dit|dit on|s'ecrit|on ecrit|ecrit on|se (?:dit|prononce)|il |elle |va )|"
    r"\bce que tu (?:fais|as fait|viens|sais faire|peux faire)\b|^explique(?: moi)? (?:toi|pourquoi tu|ce que tu|ton|ta|tes)\b|"
    r"^(?:raconte|dis)(?: moi)? (?:une? |ta |ton |ce que|des? )(?:blagues?|histoires? (?:drole|courte)|devinette|bonjour|journee)?|"
    r"\b(?:une?|des) (?:blague|devinette|charade|fait insolite|anecdote)s?\b|\brecettes?\b|\brepas\b|\bmenu\b|"
    r"\b(?:sms|textos?|messages?|mails?|e ?mails?|courriels?|whatsapp) (?:a|pour|de|au|aux)\b|\bun (?:sms|texto|message|mail|e ?mail|courriel)\b|"
    r"\bparle(?: moi)? (?:moins|plus) (?:vite|fort|bas|lentement)|^parle(?: moi)? (?:de toi|en )|\bdonne(?: moi)? (?:l'heure|la date|le |la |l'|ton |ta |tes )(?!liste|recapitul|plan\b|programme d|tableau|chronolog|resume|synopsis|intrigue|methode|definition detail|comparat|differen|top \d|classement|guide|topo|tuto|mode d'emploi|biograph)|"
    r"\bdefinition\b|^(?:plus|moins) |\brapport du matin\b|\bpoint du jour\b|\bhistoire (?:de|du|des) (?:navigation|recherches|commandes)\b|\bhistorique\b")
_RECITE = re.compile(r"^(?:\W|jarvis|bon|allez|alors|tu peux(?: me)?|peux tu(?: me)?)*(?:dis|dire|recite|reciter|raconte|raconter|chante|chanter|declame)(?: moi| nous)? (?:une? |des |le |la |les |l')?"
                     r"(?:petite? |belle |bel |beau |jolie? )?(?:poemes?|poesies?|comptines?|contes?|fables?|histoires? (?!de|du|des|d')|chansons?|vers|berceuse|priere)\b")    # à entendre, pas à lire
_PETITS = {"un", "une", "des", "le", "la", "les", "l", "d", "de", "du", "moi", "ca", "cela", "lui", "eux", "elle", "il", "le moi", "la moi",
           "ce truc", "tout", "tout ca", "rien", "quelque chose", "autre chose", "plus", "encore", "la suite", "suite"}


def _nettoyer(phrase: str) -> str:
    f = " ".join(re.sub(r"[«»\"“”!?.;:]+", " ", fold(" ".join(str(phrase or "").replace("’", "'").split()))).split())
    f = re.sub(r"[ ,]+(?:s'il te plait|stp|svp|merci|jarvis)$", "", f)
    f = _TETE.sub("", f).strip(" ,") if _TETE.match(f) else f
    return _TU_ME.sub(lambda m: re.sub(r"(?<=[a-z]e)s$", "", m.group(1)), f)


def type_demande(phrase: str) -> str:
    """Le genre de document que cette phrase appelle (resume, comparaison, tutoriel…), ou « » : pas un document."""
    brut = str(phrase or "").strip()
    if not brut or len(brut) > 1200 or brut.startswith(("[", "(")):       # consignes internes, étapes de travaux
        return ""
    f = _nettoyer(brut)
    mots = f.split()
    if len(mots) < 2 or _COURT.search(f) or _RECITE.match(fold(brut)):
        return ""
    force = _FORCE.search(f)
    pc = _PC.search(f)
    if pc and pc.group(0).startswith("programme") and _PROGRAMME_VIE.search(f):
        pc = None                                                        # « un programme pour courir » n'est pas un logiciel
    if not force and (_ACTION.match(f) and not re.search(r"\braconte(?: moi| nous)? (?:la|sa|leur) vie\b", f) or _PAS.search(f) or pc):
        return ""
    if re.search(r"\b(?:pdf|interactif|approfondie?)\b", f) and re.search(r"\b(?:rapport|dossier|recherche|guide)\b", f):
        return ""                                                        # tâche longue (orchestre.py)
    trouve = ""
    for nom, regle in _VERBES:
        m = regle.search(f)
        if m:
            reste = f[m.end():].strip(" ,") if m.start() == 0 else f
            reste = re.sub(r"^(?:moi|nous) ?", "", reste)
            if reste in _PETITS or (not reste and nom != "comparaison") or re.match(r"(?:quoi|qui)\b(?: \S+)?$", reste):
                return ""
            trouve = nom
            break
    if not trouve:
        for nom, regle in _QUESTIONS:
            if regle.search(f) and not re.search(r"\b(?:tu|toi|ton|ta|tes|jarvis)\b", f):      # « comment marche ta mémoire ? » : on en parle
                trouve = nom
                break
    if trouve == "explication" and _PANNE.match(f):
        return ""                                                        # « pourquoi le PC redémarre ? » : on en parle
    m = _AMORCE.match(f)
    m = m if m and m.group(0) else None                                  # « fais-moi un », « des »… ; sinon rien devant
    if m or not trouve:
        reste = f[m.end():] if m else f
        if not _VERBE_CREE.match(f) and _CONSTAT.search(f):              # « le mode d'emploi du four est sur le PC ? »
            return trouve
        for nom, noms in _NOMS:
            n = re.match(rf"(?:{_QUALIF})(?:{noms})", reste)
            if n and (m or len(mots) >= 3):
                suite = reste[n.end():].strip()
                if nom in ("texte", "liste") and not m:                   # « lettre à la poste » sans verbe : au doute, non
                    continue
                if not suite and nom not in ("texte",) and not re.search(r"\b(?:de|d'|pour|sur)$", n.group(0)):
                    continue                                             # « donne-moi des conseils » tout court : conversation
                trouve = nom
                break
    if not trouve and force:
        trouve = "explication"
    if trouve and _IMAGE.search(re.sub(r"^affiche\w* ", "", f)) and not re.match(r"^(?:explique|compare|resume|comment|pourquoi)", f) and not re.search(r"\b(?:idees?|conseils?|liste|tuto\w*|guide|histoire de)\b", f):
        return ""
    return trouve


def veut_document(phrase: str) -> bool:
    return bool(type_demande(phrase))


# --------------------------------------------------------------------------- modifier le document affiché
_LE = (r"(?:(?:moi )?(?:le |la |les |ce |cette )?(?:document|doc|texte|resume|artefact|encadre|lettre|article|plan|programme|tableau|tutoriel|guide|liste|fiche|comparatif|poeme|discours|tout)|"
       r"le|la|les|ca|cela|le moi|la moi|moi ca|moi le|moi la|tout ca|moi tout ca)")
_ADV = r"(?: (?:plutot|tout|aussi|maintenant|moi|encore|entierement|un peu|completement))?"
_LANGUE = r"(?P<x>anglais|espagnol|italien|allemand|portugais|neerlandais|arabe|chinois|japonais|russe|creole|catalan|basque|breton|corse|francais|polonais|turc|grec|latin)"
_RANG = r"(?:(?:tout )?(?:premiere?|deuxieme|seconde?|troisieme|quatrieme|cinquieme|sixieme|avant derniere?|derniere?) )?"
_MORCEAU = r"(?:parties?|sections?|paragraphes?|chapitres?|colonnes?|points?|etapes?|conclusion|introduction|intro|personnages|themes|dates|exemples?|phrases?|passages?|debut|fin|titres?|sous titres?|chapeau)"
_MODIFS = (
    ("passage", re.compile(rf"^(?:reformule|reecris|refais|reprends|simplifie|raccourcis|developpe|detaille|corrige|ameliore|modifie|change|allonge|rallonge|precise|approfondis|enrichis|complete|condense|resume)"
                           rf"(?: moi)?(?: un peu| encore| davantage| mieux)? (?:le |la |les |l'){_RANG}{_MORCEAU}\b.*$")),
    ("ajouter", re.compile(r"^(?:ajoute|rajoute|insere|mets|complete)(?: y| lui| moi)? (?:avec )?(?:une? |des |le |la |les |aussi |encore |en plus )*"
                           r"(?:autres? |petite? |nouvelles? |nouveaux? )?(?:parties?|sections?|paragraphes?|chapitres?|colonnes?|lignes?|points?|exemples?|etapes?|conclusion|introduction|intro|anecdotes?|chiffres?|dates?|citations?|sources?|personnages?|details|tableau)\b(?P<x>.*)$")),
    ("raccourcir", re.compile(rf"^(?:raccourcis|resume|condense|abrege|allege)(?: {_LE})?(?: (?:en )?(?:plus (?:court|concis)|de moitie|un peu|encore|beaucoup|en (?:une|deux|trois|quatre|cinq|\d+) (?:lignes?|phrases?|points?|paragraphes?)))*$|"
                              rf"^(?:fais|refais|mets|rends)(?: {_LE})?{_ADV} (?:en )?(?:plus (?:court|concis)|moins (?:long|detaille))$|"
                              r"^(?:fais en |fais |donne )?(?:moi )?une version (?:plus |beaucoup plus )?(?:courte|concise|legere)$")),
    ("simplifier", re.compile(rf"^simplifie(?: {_LE})?{_ADV}$|^(?:fais|refais|mets|rends)(?: {_LE})?{_ADV} (?:en )?(?:plus simple|moins (?:complique|technique|complexe))$|"
                              r"^(?:fais en |fais |donne )?(?:moi )?une version (?:plus )?simple$")),
    ("allonger", re.compile(rf"^(?:rallonge|allonge|developpe|detaille|approfondis|enrichis|etoffe|complete)(?: {_LE})(?: (?:plus|un peu|encore|davantage|beaucoup|plus long|plus detaille|plus complet))*$|"
                            rf"^(?:fais|refais|mets|rends)(?: {_LE})?{_ADV} (?:en )?plus (?:long|detaille|complet|developpe)$|"
                            r"^(?:fais en |fais |donne )?(?:moi )?une version (?:plus |beaucoup plus )?(?:longue|complete|detaillee|developpee)$")),
    ("tableau", re.compile(rf"^(?:refais|fais|mets|transforme|passe|presente|remets|convertis)(?: {_LE}){_ADV} (?:en|sous forme de|sous forme d'un|dans un) tableau$|^fais en (?:moi )?un tableau$")),
    ("forme", re.compile(rf"^(?:refais|transforme|presente|convertis|reecris|reformule|adapte|redige|ecris|reprends|retravaille|modifie)(?: {_LE}){_ADV} (?:en|sous forme de|sous forme d'une?|dans un|comme|avec|plus|pour|a la|au|sans|moins|de facon|d'une facon|dans le style) .+$|"
                          rf"^(?:fais|mets|remets|rends)(?: {_LE}){_ADV} (?:en (?:liste|puces|points|etapes|paragraphes|poeme|vers|chronologie|resume|lettre|deux colonnes|une page)|plus \w+|moins \w+|sous forme d.+|pour (?:un|des|mon|ma|mes|les) .+)$|"
                          r"^fais en (?:moi )?une? (?:liste|lettre|poeme|article|resume|chronologie|plan|fiche|quiz|histoire|chanson|discours|post|version)\b.*$|"
                          r"^(?:mets|fais|ajoute|utilise)(?: y| moi)? des (?:puces|tirets|sous titres|listes)$")),
    ("traduire", re.compile(rf"^(?:traduis|mets|passe|fais)(?: {_LE}) (?:en|vers l'|vers le) ?{_LANGUE}\b.*$|^fais en (?:moi )?une (?:version|traduction) (?:en )?(?P<y>anglaise?|espagnole?|italienne?|allemande?|portugaise?)$")),
    ("retirer", re.compile(rf"^(?:enleve|retire|supprime|vire|efface)(?: moi)? (?:le |la |les |l'){_RANG}(?:{_MORCEAU}|tableau)\b(?P<x>.*)$")),
    ("corriger", re.compile(rf"^(?:corrige|reecris|reformule|ameliore|refais|recommence|relis et corrige|reprends|retravaille)(?: {_LE}){_ADV}(?: (?:en|pour|avec|sans|plus|moins|de facon|d'une|dans|stp|completement|entierement|autrement|mieux|a partir) ?.*)?$|"
                            rf"^(?:corrige|enleve|retire)(?: moi)? (?:les |ses |toutes les )?(?:fautes|coquilles)(?: d'orthographe| de frappe| de francais| de grammaire)?$|^(?:mets|remets)(?: {_LE}) au propre$")),
    ("suite", re.compile(rf"^(?:continue|termine|finis|poursuis)(?: (?:le document|le texte|le resume|la lettre|d'ecrire|l'ecriture|la redaction|l'article|le guide|le tableau)).*$")),
)
# Des mots qui, seuls, ne parlent du document que s'il est là, devant lui, et qu'il vient de servir
_TROP = r"(?:(?:c'est|il est|elle est|ca fait|je le trouve|je trouve ca) )?(?:encore |beaucoup |un peu |bien |vraiment )?trop"
_MODIFS_NUES = (
    ("raccourcir", re.compile(rf"^{_TROP} (?:long(?:ue)?|detaillee?|bavarde?)$|^(?:en )?(?:beaucoup |un peu |encore )?(?:plus (?:court|concis)|moins (?:long|detaille))e?s?$")),
    ("allonger", re.compile(rf"^{_TROP} (?:courte?|vague|leger|legere|superficiel(?:le)?)$|^(?:en )?(?:beaucoup |un peu |encore )?plus (?:long|longue|detaille|complet|complete|developpe)e?s?$|"
                            r"^(?:developpe|detaille|approfondis|etoffe)(?: un peu| plus| davantage| encore| tout ca)*$")),
    ("simplifier", re.compile(rf"^{_TROP} (?:compliquee?|technique|complexe|difficile|dure?|savante?)(?: a (?:lire|comprendre))?$|^(?:en )?(?:beaucoup |un peu |encore )?(?:plus (?:simple|clair|accessible)|moins (?:complique|technique|complexe))e?s?$")),
    ("forme", re.compile(rf"^(?:en )?(?:beaucoup |un peu |encore )?(?:plus|moins) (?:formel|serieux|drole|poetique|familier|professionnel|direct|vivant|chaleureux|neutre|commercial|joli|beau|moderne)(?:le|se|e)?s?$|"
                         r"^en (?:liste|puces|tableau|paragraphes)$")),
    ("passage", re.compile(r"^(?:mets|trouve|donne)(?: moi| lui| y)? (?:un |d'|de )(?:autres? |meilleurs? |nouveaux? )?titres?\b.*$")),
    ("traduire", re.compile(rf"^(?:traduis(?: moi)? )?(?:en|vers l'|vers le) ?{_LANGUE}$")),
    ("corriger", re.compile(r"^(?:remplace|change) (?!de |.*\b(?:musique|chanson|fichier|dossier|fenetre|onglet|modele|voix|fond|volume|ecran|raccourci)\b).+ (?:par|en) .+$")),
    ("suite", re.compile(r"^(?:(?:vas y )?continue|la suite|finis|termine|poursuis)$")),
)
# « tu peux le raccourcir », « que tu rajoutes une section » : ramenés à l'ordre
_INF = {"raccourcir": "raccourcis", "traduire": "traduis", "refaire": "refais", "faire": "fais", "mettre": "mets", "remettre": "remets", "rendre": "rends", "reecrire": "reecris", "ecrire": "ecris",
        "reprendre": "reprends", "convertir": "convertis", "enrichir": "enrichis", "approfondir": "approfondis", "finir": "finis"}
_IMPER = set("resume corrige developpe simplifie ajoute rajoute transforme reformule detaille complete adapte continue termine rallonge allonge condense allege ameliore presente change "
             "remplace enleve retire supprime vire efface modifie insere abrege etoffe recommence precise retravaille redige".split())


def _imperatif(f: str) -> str:
    m = re.match(r"(?:(?:me|nous) )?(?:(le|la|les|ca|y|lui|l')(?: |(?<=')))?([a-z]+)\b(.*)$", f)
    if not m:
        return f
    v = m.group(2)
    v = _INF.get(v) or (v[:-1] if v[-2:] in ("er", "es") and v[:-1] in _IMPER else "")
    pron = "le" if m.group(1) == "l'" else m.group(1) or ""
    return v + (" " + pron if pron else "") + m.group(3) if v else f


FRAIS = 1800.0                      # secondes : au-delà, « raccourcis-le » ne parle plus du document resté affiché


_HORS = re.compile(r"\bfichiers?\b|\b(?:ma|mes|mon) (?:liste|agenda|calendrier|taches?|courses|rappels?|photo|image|video|site|appli|projet|code)\b|\ba (?:la|ma) liste\b|"
                   r"^\S+ (?:moi )?(?:(?:le |la |les |l'|une? |des |ce |cette )?(?:bug|erreur|probleme|taille|qualite) )?(?:d(?:u|e la|e l'|e) ?)?(?:(?:le |la |les |l'|une? |des |ce |cette ))?"
                   r"(?:photos?|images?|videos?|site|appli(?:cation)?|code|volume|son|luminosite|musique|dictee)\b")


def devant() -> bool:
    """Le document est-il sous ses yeux, et la dernière chose qu'elle lui a répondue ? Alors « trop long » parle de lui."""
    from . import artefacts
    return bool(_encours.get("fil")) and artefacts.au_premier_plan()


def modification(phrase: str, devant: bool = False) -> tuple[str, str]:
    """(genre de retouche, ce qui la précise) si la phrase retouche « le » document ; ("", "") sinon. `devant` : le document
    est sous ses yeux et vient de servir ; « trop long » ou « en anglais » suffisent alors."""
    if len(str(phrase or "")) > 300 or str(phrase or "").startswith("[") or re.search(r"\w ?: ?\w", str(phrase or "")):     # « traduis ça : bonjour »
        return "", ""
    f = _nettoyer(phrase)
    m = re.match(rf"{_TROP} \w+(?: a (?:lire|comprendre))?[ ,]+(?:et |donc |alors )?(?=\w)(.+)$", f)       # « c'est trop long, raccourcis »
    f = _imperatif(m.group(1) if m else re.sub(rf"[ ,]+{_TROP} \w+$", "", f) or f)
    if _HORS.search(f):
        return "", ""
    for nom, regle in _MODIFS + (_MODIFS_NUES if devant else ()):
        m = regle.match(f)
        if m:
            g = m.groupdict()
            return nom, (g.get("x") or {"anglais": "anglais", "espagno": "espagnol", "italien": "italien", "alleman": "allemand", "portuga": "portugais"}.get((g.get("y") or "")[:7], "")).strip()
    return "", ""


# --------------------------------------------------------------------------- la consigne
MARQUE = "[[Mise en forme demandée par Jarvis"           # début de la consigne : retirée par sans_consigne()
JOINT = "[[Texte affiché en ce moment"
_FIN = "]]"

_SQUELETTES = {
    "resume": "# Titre de l'œuvre\n*Auteur, année, genre*\n## En bref\nun court paragraphe\n## Personnages\n- **Nom** : son rôle\n"
              "## L'histoire\nle récit, dans l'ordre, en trois ou quatre paragraphes\n## Thèmes\n- **Thème** : une phrase\n> À retenir : une phrase",
    "synthese": "# Titre\n*le sujet en une ligne*\n## En bref\nun court paragraphe\n## Les points clés\n- **Point** : une phrase\n(cinq à huit points)\n"
                "## Ce qu'il faut comprendre\nun ou deux paragraphes\n> À retenir : une phrase",
    "presentation": "# Titre\n*le sujet en une ligne*\n## En bref\nun court paragraphe\n(puis trois ou quatre parties, chacune avec un titre ## précis et un paragraphe)\n"
                    "## Repères\n- **Chiffre, date ou nom** : une phrase\n> À retenir : une phrase",
    "comparaison": "# Les noms de ce que tu compares\n*le point de vue choisi, en une ligne*\n| Critère | Nom 1 | Nom 2 |\n|---|---|---|\n| … | … | … |\n(six à neuf lignes)\n"
                   "## Pour qui ?\n- **Nom 1** : une phrase\n- **Nom 2** : une phrase\n> À retenir : le verdict en une phrase",
    "tutoriel": "# Titre\n*niveau et durée*\n## Ce qu'il faut\n- [ ] matériel ou préalable\n## Étapes\n1. **Action** : comment la faire\n2. …\n"
                "(s'il y a des lignes à taper, un bloc entre ``` et ```, avec le langage)\n## Si ça coince\n- **Problème** : solution\n> Astuce : une phrase",
    "chronologie": "# Titre\n*période*\n## Les dates\n- **année ou date** : ce qui se passe, en une phrase\n(huit à douze dates, dans l'ordre)\n"
                   "## Pourquoi ça compte\nun paragraphe\n> À retenir : une phrase",
    "recit": "# Titre\n*le sujet en une ligne*\n## En bref\nun court paragraphe\n(puis l'histoire, dans l'ordre, en trois à cinq parties, chacune avec un titre ## et un ou deux paragraphes)\n"
             "## Dates clés (seulement pour des faits réels)\n- **année** : ce qui se passe, en une phrase\n> À retenir : une phrase",
    "biographie": "# Nom\n*dates, métier*\n## En bref\nun paragraphe\n## Dates clés\n- **année** : fait\n## Ce qu'on lui doit\n- **Œuvre ou fait** : une phrase\n> À retenir : une phrase",
    "programme": "# Titre\n*durée et objectif*\n| Quand | Quoi | Combien |\n|---|---|---|\n| … | … | … |\n## Conseils\n- **Mot clé** : une phrase\n> À retenir : une phrase",
    "plan": "# Titre\n*objectif*\n## 1. Première partie\n- [ ] action concrète\n## 2. Deuxième partie\n- [ ] …\n(trois à six parties)\n> À retenir : une phrase",
    "texte": "# Titre\nle texte lui-même, prêt à servir, en paragraphes, sans commentaire autour",
    "idees": "# Titre\n*une ligne de contexte*\n## Première famille d'idées\n- **Idée** : pourquoi, en une phrase\n## Deuxième famille\n- **Idée** : …\n(huit à douze idées en tout)\n> À retenir : ton coup de cœur",
    "methode": "# Titre\n*ce que ça apporte*\n## La méthode\n1. **Étape** : comment faire\n2. …\n## Les erreurs à éviter\n- **Erreur** : une phrase\n> À retenir : une phrase",
    "liste": "# Titre\n*une ligne de contexte*\n- **Élément** : une phrase utile\n(ou un tableau | Colonne | Colonne | si plusieurs informations par ligne)\n> À retenir : une phrase",
    "explication": "# Titre\n*le sujet en une ligne*\n## L'idée\nun paragraphe simple\n## Comment ça marche\ntrois à cinq points ou paragraphes\n## Un exemple\nun paragraphe concret\n> À retenir : une phrase",
    "traduction": "# Titre traduit\nle texte traduit en entier, même mise en page",
}
_LETTRE = "# Lettre de …\nton nom et la date en une ligne\n**Objet :** …\nla formule d'appel, le corps en trois paragraphes, la formule de politesse, sans commentaire autour"


def _forme(phrase: str, genre: str) -> str:
    """Le modèle de page qui convient : un livre a des personnages, un article a des points clés, une lettre un objet."""
    f = _nettoyer(phrase)
    if genre == "texte" and re.search(r"\b(?:lettre|courrier)\b", f):
        return _LETTRE
    if genre == "resume":
        if re.search(r"https?|\b(?:article|document|pdf|page|texte|mail|rapport|video|reunion|cours|chapitre|site|conference|discours|loi|debat|fichier|podcast|emission)\b", f):
            return _SQUELETTES["synthese"]
        sujet = re.sub(r"^.*?\b(?:r[ée]sum\w*|synth\w*)(?:[- ]moi)?\s*(?:de |du |des |d'|sur )?", "", str(phrase).replace("’", "'"), flags=re.I).strip()
        m = re.search(r"\bl'histoire (de |du |des |d')(.*)$", str(phrase).replace("’", "'"), re.I)
        if m:                                                # « l'histoire de la tour Eiffel » : un récit ; « l'histoire du Parrain » : une œuvre
            sujet = ("le " if m.group(1).lower() in ("du ", "des ") else "") + m.group(2)
            if re.match(r"(?:la |les |le |l')[a-zà-ÿ]", sujet) and not re.search(r"\b(?:livre|roman|film|serie|bd|manga|piece)\b", f):
                return _SQUELETTES["recit"]
        oeuvre = re.search(r"\b(?:livre|roman|film|serie|piece|bd|manga|conte|nouvelle|saison|episode|tome|auteur)\b", f)
        if not oeuvre and re.match(r"(?:la |les |le |l'|un |une )[a-zà-ÿ]", sujet):        # « la révolution française » : un sujet, pas une œuvre
            return _SQUELETTES["synthese"]
    if genre == "explication" and re.match(r"(?:parle|presente|raconte|dis|tout|decris)\b", f):
        return _SQUELETTES["presentation"]
    return _SQUELETTES.get(genre, _SQUELETTES["explication"])


def _longueur(f: str, genre: str) -> str:
    if re.search(r"\b(?:court|courte|petit|petite|rapide|rapidement|simple|bref|breve)\b", f):
        return "150 à 250 mots"
    if re.search(r"\b(?:complet|complete|detaille|detaillee|en detail|long|longue|approfondi|tout savoir|chapitre par chapitre|exhaustif)\b", f):
        return "900 à 1200 mots"
    return "200 à 400 mots" if genre in ("texte", "liste") else "400 à 650 mots"


def consigne(phrase: str, genre: str = "", modif: tuple = ("", ""), passage: dict | None = None) -> str:
    """La forme attendue. Placée en fin de demande ; aucun mot n'y appelle un outil ni ne la fait passer pour un
    ordre compliqué (vérifié par les essais)."""
    f = _nettoyer(phrase)
    dire = ("ce que contient le texte, en deux mots" if genre == "texte" and not modif[0] else "ce que tu as changé" if modif[0] else
            "l'essentiel de la réponse, comme à un ami")
    tete = (MARQUE + ". Ta réponse a deux morceaux, séparés par une ligne qui porte seulement trois tirets.\n"
            f"D'abord une ou deux phrases à voix haute : {dire}, sans recopier la date, sans dire « je vais » ni « voici ».\n"
            "---\n")
    if modif[0] == "ajouter":
        corps = ("Puis seulement le morceau à ajouter, sans répéter le reste : un titre « ## », puis son texte, dans le même style.")
    elif passage:
        corps = {"titre": "Puis seulement le nouveau titre, sur une ligne qui commence par « # ».",
                 "encadre": "Puis seulement l'encadré final refait, sur une ligne qui commence par « > ».",
                 "tableau": "Puis seulement le tableau refait, | Colonne | Colonne |, sans répéter le reste du texte.",
                 "paragraphe": f"Puis seulement ce paragraphe, refait comme il le demande, sans titre, sans répéter le reste du texte : celui qui commence par « {passage['nom']}… »."}.get(
            passage["sorte"], f"Puis seulement la partie « {passage['nom']} », refaite en entier comme il le demande, en commençant par « ## {passage['nom']} », sans répéter les autres parties.")
    elif modif[0] == "suite":
        corps = "Puis seulement la suite, à partir de l'endroit où le texte s'arrête, sans répéter ce qui précède."
    elif modif[0]:
        quoi = {"raccourcir": "deux fois plus court, sans perdre l'essentiel", "allonger": "plus développé, avec des précisions utiles",
                "tableau": "sous forme d'un tableau | Colonne | Colonne |, avec une phrase avant et une après",
                "traduire": f"traduit en {modif[1] or 'français'}, titres compris, même mise en page (la phrase à voix haute reste en français)",
                "retirer": "sans la partie qu'il ne veut plus", "simplifier": "en plus simple, avec des mots de tous les jours et des phrases courtes",
                "passage": "où seul le passage dont il parle est retouché, le reste mot pour mot", "corriger": "corrigé et mieux tourné",
                "forme": "sous la forme qu'il demande"}.get(modif[0], "modifié comme il le demande")
        corps = f"Puis le texte entier, {quoi}, en commençant par « # titre »."
    else:
        modele = _forme(phrase, genre)
        corps = (f"Puis la réponse complète, bien présentée, {_longueur(f, genre)}, dans cette forme (adapte les titres au sujet) :\n{modele}")
    return ("\n\n" + tete + corps + "\nAprès les trois tirets, le markdown est voulu : seulement #, ##, **gras**, listes, tableaux, « > ». "
            "Français soigné, faits exacts : si tu ignores quelque chose, dis-le au lieu de l'imaginer. "
            "Réponds directement si tu connais le sujet. Rien après la fin du texte." + _FIN)


def sans_consigne(texte: str) -> str:
    """La demande de JB seule : ni la forme attendue, ni le document joint (choix des outils, réflexion, mémoire)."""
    t = str(texte or "")
    if MARQUE in t:
        t = t[:t.index(MARQUE)].rstrip()
    if JOINT in t:
        a = t.index(JOINT)
        b = t.find(_FIN + "\n", a)
        t = t[:a] + (t[b + len(_FIN) + 1:] if b >= 0 else "")
    return t


# --------------------------------------------------------------------------- séparer ce qui se dit de ce qui s'affiche
_SEP = re.compile(r"^[ \t>]*(?:[-=_~—–]{3,}|\*{3,}|(?:\* ){2,}\*|(?:[-=*#\[<_]+ ?)?(?:document|doc|artefact|partie 2|deuxi[eè]me (?:partie|morceau))(?: ?[-=*#\]>:_]+)?|```(?:markdown|md)?|</?document>)[ \t]*$", re.I | re.M)
_SEP_COLLE = re.compile(r"(?<=[.!?…»\")*_])[ \t]*(?:-{3,}|={3,}|—{2,})[ \t]*(?=#|\*|\n|[A-ZÉÈÀ])")
_BLOC = re.compile(r"^(?:#{1,6}[ \t]*\S|\|.*\S|[-*•+][ \t]+\S|\d{1,2}[.)][ \t]+\S|```|>[ \t]*\S|\*\*[^*\n]{3,90}(?<![.!?…])\*\*[ \t]*:?[ \t]*(?=\n))", re.M)
_DOUTE = re.compile(r"(?:^|\n)[ \t]*(?:[-=_~*#>|`<\[—–•+]|\d{1,2}[.)]?|D(?:o(?:c(?:u(?:m(?:e(?:n(?:t)?)?)?)?)?)?)?|P(?:a(?:r(?:t(?:i(?:e)?)?)?)?)?)?[^\n]{0,14}$")
_JOUR = r"(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)"
_MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")


def _debuts(mots) -> str:
    """Tout ce qui peut devenir l'un de ces mots en train de s'écrire : « v », « ven », « vendredi »."""
    def un(mot):
        out = ""
        for lettre in reversed(mot):
            out = re.escape(lettre) + (f"(?:{out})?" if out else "")
        return out
    return "(?:" + "|".join(un(m) for m in mots) + ")"


# Ce que les modèles écrivent parfois avant la vraie première phrase : la date recopiée de la demande (« Vendredi 25/12/2026
# 03:27 » seul sur sa ligne, à CHAQUE réponse du 26 milliards), une étiquette copiée de la consigne (« À voix haute : »)
_HORODATE = re.compile(rf"^\s*\[?(?:{_JOUR},?\s+)?\d{{1,2}}/\d{{1,2}}/\d{{4}},?\s+(?:à\s+)?\d{{1,2}}\s?[:h]\s?\d{{2}}\]?[ \t]*(?:[:.,–—-](?=\s|$))?\s*|"
                       rf"^\s*\[?(?:le )?{_JOUR} \d{{1,2}}(?:er)? (?:{'|'.join(_MOIS)}|fevrier|aout|decembre)(?: \d{{4}})?(?:,? (?:à |il est )?\d{{1,2}} ?[h:](?: ?\d{{2}})?)?\]?[ \t.,:]*\n\s*", re.I)
_DATE_EN_ROUTE = re.compile(rf"^\s*\[?(?:le )?(?:{_debuts(('lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche'))}?\s*|(?:{_JOUR},?\s+)?\d[\d/:, hà]*\]?[ \t]*[:.,–—-]?\s*|"
                            rf"{_JOUR} \d{{1,2}}(?:er)? {_debuts(_MOIS)}?[ ,]*\d{{0,4}}[ ,]*(?:à ?)?\d{{0,2}} ?[h:]? ?\d{{0,2}}\]?[ .,:]*)$", re.I)
_ETIQUETTES = ("d'abord une ou deux phrases à voix haute", "une ou deux phrases à voix haute", "deux phrases à voix haute", "phrases à voix haute", "phrase à voix haute",
               "à voix haute", "à dire à voix haute", "à dire", "voix haute", "voix", "oral", "à l'oral", "partie orale", "partie 1", "premier morceau", "phrases à dire", "phrase à dire",
               "réponse à voix haute", "résumé à voix haute", "introduction à voix haute", "l'essentiel à voix haute")
_MOT_SEUL = ("voix", "oral", "à l'oral", "partie 1", "partie orale")            # « Oral » seul sur sa ligne peut être un vrai titre
_ETIQ = re.compile(rf"^\s*(?:(?:1[).]|\*+|#+|\[|\()\s*)*(?:(?:{'|'.join(sorted((re.escape(x) for x in _ETIQUETTES if x not in _MOT_SEUL), key=len, reverse=True))})(?P<net>)|"
                   rf"{'|'.join(map(re.escape, _MOT_SEUL))})[ \t]*(?:\([^)\n]{{0,40}}\))?[\])]?\**[ \t]*(?::\**[ \t]*|(?(net)(?=\n)|(?!)))\s*", re.I)
_PENSE = re.compile(r"<think(?:ing)?>.*?(?:</think(?:ing)?>|\Z)|<\|channel\|?>\s*(?:thought|analysis|commentary).*?(?:<channel\|>|<\|end\|>|\Z)|"
                    r"<\|?channel\|?>(?:\s*final\b)?|<\|[^|>\n]{0,40}\|?>", re.S)


_CADRE = re.compile(r"^\s*(?:[-=_*—–]{3,}|```(?:markdown|md)?)[ \t]*\n\s*", re.I)


def _sans_tete(texte: str) -> str:
    """Le texte à partir de sa vraie première phrase."""
    while True:
        t = _CADRE.sub("", _ETIQ.sub("", _HORODATE.sub("", texte, count=1), count=1), count=1)
        if t == texte:
            return t
        texte = t


def _tete_en_route(texte: str) -> bool:
    """La réponse commence-t-elle peut-être par une date ou une étiquette, pas encore finie d'écrire ? On attend."""
    x = re.sub(r"^(?:[\s*#\[(]|1[).](?=\s|$))+", "", texte.replace("’", "'")).lower().rstrip(" *:])")
    if re.fullmatch(r"\s*(?:`{1,3}[a-z]*|[-=_*—–]+)[ \t]*", texte, re.I):
        return True
    return bool(_DATE_EN_ROUTE.match(texte)) or len(x) < 45 and any(e.startswith(x) for e in _ETIQUETTES)


_FIN_PHRASE = re.compile(r"[.!?…]+[»\")]*(?=\s|$)")
_ABREGE = re.compile(r"(?:\b(?:M|Mme|Mlle|Dr|St|Ste|av|apr|etc|cf|ex|vol|chap|n°|p|J|C)|\b[A-Z])\.$")
_POLI = re.compile(r"(?:n'h[ée]site pas|(?:veux|souhaites|voudrais|aimerais)[- ]tu|si tu (?:veux|souhaites|as (?:d'autres|besoin))|dis[- ]moi si|je reste [àa] ta disposition|j'esp[èe]re que|(?:la |cette )?mise en forme|(?:ce|le) (?:document|texte|r[ée]sum[ée]) (?:respecte|suit|est (?:conforme|pr[êe]t))|voil[àa],? (?:j'esp|le doc|ton))", re.I)
_CREUX = {fold(x) for x in ("titre", "titre de l'œuvre", "titre court", "nom", "a ou b", "titre traduit", "les noms de ce que tu compares", "sans titre", "document",
                            "lettre de", "lettre de …", "titre du document")}
MAX_DIT, MAX_PHRASES = 420, 3


def phrases(texte: str) -> list[str]:
    """Phrases entières, sans couper aux abréviations ni aux initiales."""
    out, debut = [], 0
    for m in _FIN_PHRASE.finditer(texte):
        if m.group(0).startswith(".") and _ABREGE.search(texte[debut:m.start() + 1]):
            continue
        out.append(texte[debut:m.end()].strip())
        debut = m.end()
    if texte[debut:].strip():
        out.append(texte[debut:].strip())
    return [p for p in out if p]


def oral(texte: str) -> str:
    """Le texte sans aucune marque de mise en forme : ce qui peut se dire."""
    t = _PENSE.sub("", str(texte or ""))
    t = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"(?m)^\s*(?:#{1,6}\s*|>\s*|[-*•+]\s+|\d{1,2}[.)]\s+(?=\S))", "", t)
    t = re.sub(r"\[[ xX]\]\s*", "", t)
    t = re.sub(r"(?:^|(?<=\s))[-=_—]{2,}(?=\s|$)", "", t)
    t = re.sub(r"[*`~|#]+|</?[a-z]+>", "", t)
    t = re.sub(r"(?<!\w)_+|_+(?!\w)", "", t)
    return re.sub(r"[ \t]+", " ", t).strip()


class Decoupeur:
    """Reçoit la réponse morceau par morceau. `dire(morceau)` reçoit ce qui part à la voix, `ecrire(markdown)` le
    document tel qu'il est à cet instant. Tolère l'oubli du séparateur, un titre ou des puces d'emblée, des balises,
    un séparateur collé ou écrit autrement ; ne perd jamais rien : sans repère, le document reprend tout le texte."""

    def __init__(self, dire=None, ecrire=None):
        self.dire, self.ecrire = dire or (lambda t: None), ecrire or (lambda t: None)
        self.brut, self.dit, self.md = "", "", ""
        self.net = False                    # séparation franche (tirets, titre) ; sinon devinée d'après la longueur
        self._coupe: int | None = None
        self._dit_du_document = False       # la voix a pris sa phrase dans le document (il a commencé sans rien à dire)

    # --- où finit ce qui se dit ---------------------------------------------------------------------------
    def _chercher(self, t: str, fini: bool) -> tuple[int, int, bool] | None:
        """(fin de la partie dite, début du document, franche ?)"""
        best = None
        for m in _SEP.finditer(t):
            if m.end() == len(t) and not fini:              # « --- » ou « --- je continue » ? la ligne n'est pas finie
                break
            if t[:m.start()].strip() or t[m.end():].strip():
                best = (m.start(), m.end(), True)
                break
        m = _SEP_COLLE.search(t)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), m.end(), True)
        m = re.search(r"\n[ \t]*2[.)][ \t]*\n?(?=#)", t)        # « 1. la phrase, 2. le document » : numérotés comme dans la consigne
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), m.end(), True)
        m = _BLOC.search(t)
        if m and not t[:m.start()].strip() and re.match(r"[-•+\d]", m.group(0)) and not re.search(r"^(?:#|\|)", t, re.M if best is None else 0):
            if best is not None and best[0] - m.start() < 420:
                return best                                 # ce qui se dit, écrit en puces ou numéroté
            if best is None and not fini and len(t) - m.start() < 420:
                return None                                 # on ne sait pas encore : la voix commence, la page attend
        if m and (best is None or m.start() < best[0]):
            avant, code = t[:m.start()].strip(), best is not None and t[best[0]:best[1]].strip() == "```"
            # un titre, un tableau, du code avant les tirets : le document a déjà commencé (ils ne sont qu'un filet) ;
            # une ligne en gras ou une puce, elle, peut encore faire partie de ce qui se dit
            if best is None or code or len(avant) < 12 or m.group(0)[0] in "#|`" or best[0] - m.start() > 200:
                return (m.start(), m.start(), True)
        return best

    def _deviner(self, t: str) -> tuple[int, int, bool] | None:
        """Pas de repère : le premier paragraphe (trois phrases au plus) se dit, le document reprend tout."""
        m = re.search(r"\S[ \t]*\n[ \t]*\n[ \t]*(?=\S)", t.lstrip())
        dec = len(t) - len(t.lstrip())
        if m and len(t) - dec - m.end() >= 80:
            return (dec + m.start() + 1, 0, False)
        ph = phrases(t)
        if len(ph) > MAX_PHRASES + 1 and len(t) > MAX_DIT:
            return (len(t), 0, False)
        return None

    def _parler(self, texte: str, fini: bool) -> None:
        if not fini:                                        # seulement des mots entiers, hors d'une marque en cours
            d = _DOUTE.search(texte)
            if d:
                texte = texte[:d.start()]
            texte = re.sub(r"\S*$", "", texte)
            texte = re.sub(r"[-=—]+\s*$", "", texte)
            for marque, large in (("**", 48), ("`", 60)):
                i = texte.rfind(marque) if texte.count(marque) % 2 else -1
                if i >= 0 and len(texte) - i < large and (marque == "`" or not texte[:i].rsplit("\n", 1)[-1].strip()):
                    texte = texte[:i]                       # une ligne qui s'ouvre en gras : un titre, peut-être
            if texte.count("[") > texte.count("]") and len(texte) - texte.rindex("[") < 160:
                texte = texte[:texte.rindex("[")]
        net = oral(texte)
        ph, garde = phrases(net), ""
        for i, p in enumerate(ph):
            if i >= MAX_PHRASES or len(garde) > MAX_DIT * 0.6:      # sur les phrases déjà finies : jamais coupée au milieu
                break
            garde += (" " if garde else "") + p
        self._ajouter(re.sub(r"\s+", " ", garde), fini)

    def _ajouter(self, net: str, fini: bool) -> None:
        """À la voix, ce que `net` a de plus que ce qui est déjà parti."""
        if self.dit and not net.startswith(self.dit.rstrip()) and len(self.dit) < 40 and len(net) > 25:
            self.dit = ""                                   # les premiers mots étaient une étiquette (date, « À dire ») : la vraie phrase suit
        if net.startswith(self.dit) and len(net) > len(self.dit):
            morceau, self.dit = net[len(self.dit):], net
            self.dire(morceau if fini or re.search(r"\s$", morceau) else morceau + " ")
            if not self.dit.endswith(" ") and not fini:
                self.dit += " "

    def _du_document(self, fini: bool) -> None:
        """Le modèle a commencé par le document : la voix prend la première vraie phrase (après le titre, s'il était
        déjà en train d'être dit)."""
        deja = self.dit.strip()
        if deja and not re.search(r"[.!?…]$", deja):
            ligne = next((x for x in (oral(y) for y in self.md.split("\n")) if x.startswith(deja)), "")
            deja = (ligne or deja).rstrip(" .:") + "."
            self._ajouter(deja + " ", True)
        for b in re.sub(r"```.*?(?:```|\Z)", "", self.md, flags=re.S).split("\n"):
            b = b.strip()
            if not b or re.match(r"[#|>`]|[-*•+] |\d+[.)] |\*[^*]+\*$|\[", b):
                continue
            ph = phrases(oral(b))
            ph = [p for p in ph if re.search(r"[.!?…]", p[-2:])]
            if ph and len(ph[0]) > 25:
                x = " ".join(ph[:2]) if len(ph[0]) < 90 and len(ph) > 1 else ph[0]
                if x not in deja:
                    self.dit = (deja + " " + x).strip()
                    self.dire(x + " ")
                self._dit_du_document = True
                return
        if fini and not deja:
            t = titre_de(self.md)
            self.dit = f"Voilà : {t}." if t else "C'est affiché."
            self.dire(self.dit)

    def recoit(self, morceau: str) -> None:
        self.brut += str(morceau or "")
        self._avancer(False)

    def _avancer(self, fini: bool) -> None:
        t = _PENSE.sub("", self.brut)
        if not fini and not self.net and _tete_en_route(t):
            return
        t = _sans_tete(t)
        if not self.net:
            c = self._chercher(t, fini)
            if c is not None and c[0] <= 900 + (10 ** 6 if fini else 0):
                self._coupe, self.net, self._fin_dit = c[1], True, c[0]
            elif self._coupe is None:
                c = self._deviner(t)
                if c is not None:
                    self._coupe, self._fin_dit = c[1], c[0]
        if self._coupe is None:
            m = None if fini else re.search(r"\S[ \t]*\n[ \t]*\n", t)     # un second paragraphe commence : à dire, ou à afficher ?
            self._parler(t[:m.start() + 1] + " " if m else t, fini)
            return
        if t[:self._fin_dit].strip():
            self._parler(t[:self._fin_dit], True)
        self.md = nettoyer_md(t[self._coupe:], fini)
        if self.net and not self._dit_du_document and (not self.dit or not t[:self._fin_dit].strip()):
            self._du_document(fini)
        if self.md:
            self.ecrire(self.md)

    def _texte(self) -> str:
        return _sans_tete(_PENSE.sub("", self.brut))

    def fin(self) -> tuple[str, str]:
        """(ce qui a été dit, le document) ; document vide si la réponse n'en contenait pas."""
        self._avancer(True)
        if self.net and self.md:                            # phrases de trop avant les tirets : gardées en chapeau
            dites = re.sub(r"\W+", "", self.dit)
            reste = [p for p in phrases(oral(self._texte()[:self._fin_dit])) if re.sub(r"\W+", "", p) not in dites]
            if reste:
                self.md = _chapeau(self.md, " ".join(reste))
        elif not self.md:                                   # réponse courte sans repère : tout a été dit
            tout = re.sub(r"\s+", " ", oral(self._texte()))
            if len(tout) > len(self.dit.strip()) + 2:       # plus long que ce qui se dit : le reste s'affiche
                self.md = nettoyer_md(self._texte(), True)
        self.dit = self.dit.strip()
        return self.dit, self.md


def _chapeau(md: str, texte: str) -> str:
    lignes = md.split("\n")
    i = 0
    while i < len(lignes) and (not lignes[i].strip() or re.match(r"#\s|\*[^*]+\*\s*$", lignes[i].strip())):
        i += 1
    return "\n".join(lignes[:i] + [texte, ""] + lignes[i:])


def nettoyer_md(md: str, fini: bool = True) -> str:
    """Le document sans ce qui l'emballe : clôture ```markdown, tirets du début, formule de politesse finale."""
    t = _PENSE.sub("", md).replace("\r", "").replace("\u200b", "")
    for _ in range(3):
        t = re.sub(r"^\s*(?:[-=_~—–]{3,}|\*{3,}|</?document>|\[document\]|```(?:markdown|md)?)[ \t]*(?:\n|$)", "", t, flags=re.I)
    t = t.lstrip("\n ").replace("</document>", "")
    t = re.sub(r"\A# [^\n]*\n(?:(?!\n#).){0,700}?\n[-=_*]{3,}[ \t]*\n\s*(?=# )", "", t, flags=re.S)      # titre, phrase à dire, tirets, puis le document
    if fini:
        if t.count("```") % 2 and re.search(r"```\s*$", t):  # clôture orpheline de l'emballage
            t = re.sub(r"```\s*$", "", t)
        blocs = re.split(r"\n\s*\n", t.rstrip())
        while len(blocs) > 1 and (_POLI.match(oral(blocs[-1])) or re.fullmatch(r"\s*(?:[-=_*]{3,})\s*", blocs[-1])):
            blocs.pop()
        t = "\n\n".join(blocs).rstrip()
        t = re.sub(r"\n[-=_*]{3,}\s*$", "", t)
        if t.count("```") % 2:
            t += "\n```"
    return t


def titre_de(md: str) -> str:
    m = re.search(r"^#{1,3}[ \t]*(\S.*)$", md, re.M)
    return oral(m.group(1)).strip(" :.") if m else ""


_AVANT_TITRE = re.compile(
    r"^(?:(?:ok|bon|alors|et|dis|jarvis|dis[- ]moi|est-ce que|(?:tu|vous) (?:peux|pourrais|pouvez)|peux[- ]tu|pourrais[- ]tu|s'il te pla[iî]t|"
    r"j'aimerais(?: bien)?(?: que tu)?|je (?:voudrais|veux)(?: bien)?(?: que tu)?|j'ai besoin d'|me |m')[\s,]*)+", re.I)
_ART = r"(?:une |des |un |les |le |la |l')"


def titre_question(question: str) -> str:
    """Un titre court tiré de la demande : « résume-moi Dune » → « Résumé : Dune »."""
    q = " ".join(str(question or "").replace("’", "'").split()).strip(" ?!.,")
    if not re.match(r"dis[- ]moi tout", q, re.I):
        q = _AVANT_TITRE.sub("", q)
    q = re.sub(r"[\s,]*(?:s'il te pla[iî]t|stp|jarvis|merci)$", "", q, flags=re.I)
    m = re.match(rf"^(?:fai\w+|donne\w*|[ée]cri\w+|pr[ée]par\w+|r[ée]dig\w+|propose\w*|trouve\w*|cr[ée]\w+|dresse\w*|affiche\w*)(?:[- ]moi)? {_ART}?(.+)$", q, re.I)
    if m:
        q = m.group(1)
    else:
        m = re.match(r"^(r[ée]sum|compar|expliqu|parl|dis|pr[ée]sent)\w*(?:[- ]moi)?\s+(?:tout (?:ce que tu sais )?sur |de |d')?(.+)$", q, re.I)
        if m:
            q = {"r": "Résumé : ", "c": "Comparaison : "}.get(m.group(1)[0].lower(), "") + m.group(2)
    q = q[:1].upper() + q[1:]
    return (q[:68].rsplit(" ", 1)[0] + "…") if len(q) > 70 else q or "Document"


def inserer(md: str, morceau: str) -> str:
    """Le document avec une partie de plus, placée avant la conclusion ou l'encadré final."""
    ajout = nettoyer_md(morceau)
    ajout = re.sub(r"^# ", "## ", ajout)
    if not ajout:
        return md
    if not re.match(r"##", ajout) and len(ajout) > 40 and "\n" in ajout:
        ajout = "## Complément\n\n" + ajout
    blocs = md.rstrip().split("\n")
    i = len(blocs)
    for k in range(len(blocs) - 1, max(0, len(blocs) - 24), -1):
        if re.match(r"##+\s*(?:conclusion|[àa] retenir|en r[ée]sum[ée]|pour conclure|sources?|en bref|le mot de la fin)\b", blocs[k], re.I):
            i = k
            break
        if re.match(r">\s*", blocs[k]):
            i = k
        elif blocs[k].strip():
            break
    return "\n".join(blocs[:i]).rstrip() + "\n\n" + ajout + ("\n\n" + "\n".join(blocs[i:]).strip() if i < len(blocs) else "")


# --- retoucher un seul passage : le modèle n'écrit que lui, le reste ne bouge pas (et la réponse vient en quelques secondes)
_ORDRE = {"premier": 1, "premiere": 1, "deuxieme": 2, "second": 2, "seconde": 2, "troisieme": 3, "quatrieme": 4, "cinquieme": 5, "sixieme": 6, "avant dernier": -2,
          "avant derniere": -2, "dernier": -1, "derniere": -1}
_CIBLE = re.compile(rf"^[a-z]+(?: moi)?(?: un peu| encore| davantage| mieux)? (?:le |la |les |l'|du |de la |de l'|des )(?:tout )?(?P<rang>{'|'.join(sorted(_ORDRE, key=len, reverse=True))})? ?(?P<quoi>{_MORCEAU}|tableau)\b(?P<suite>.*)$")
_MOTS_VIDES = set("sur de du des la le les l d qui que dont ou parle parlent parlant a au aux avec pour dans en un une plus moins et ce cette il elle je tu est sont concernant propos "
                  "facon simple simplement court courte detail details encore peu toi stp".split())


def _parties(md: str) -> list[tuple[int, int, str]]:
    """(première ligne, ligne après la dernière, titre) de chaque partie « ## » ; l'encadré « > » final n'est à aucune."""
    L = md.split("\n")
    code, tetes = False, []
    for i, x in enumerate(L):
        if x.lstrip().startswith("```"):
            code = not code
        elif not code and re.match(r"##[ \t]+\S", x):
            tetes.append(i)
    out = []
    for k, i in enumerate(tetes):
        fin = tetes[k + 1] if k + 1 < len(tetes) else len(L)
        if k + 1 == len(tetes):
            while fin > i + 1 and (not L[fin - 1].strip() or L[fin - 1].lstrip().startswith(">")):
                fin -= 1
        out.append((i, fin, oral(re.sub(r"^##[ \t]+", "", L[i])).strip(" :")))
    return out


def _paragraphes(md: str) -> list[tuple[int, int, str]]:
    L, out, i, code = md.split("\n"), [], 0, False
    while i < len(L):
        x = L[i].strip()
        if x.startswith("```"):
            code = not code
        if code or not x or re.match(r"#|>|\||```|[-*•+][ \t]|\d{1,3}[.)][ \t]|\*[^*]+\*$|(?:[-_*=]\s*){3,}$", x):
            i += 1
            continue
        j = i
        while j < len(L) and L[j].strip() and not re.match(r"\s*(?:#|>|\||```|[-*•+][ \t]|\d{1,3}[.)][ \t])", L[j]):
            j += 1
        out.append((i, j, " ".join(oral(" ".join(L[i:j])).split()[:9])))
        i = j
    return out


def cible(phrase: str, md: str) -> dict | None:
    """Le passage dont parle « développe la partie sur l'épice », « reformule le deuxième paragraphe », « enlève la
    conclusion » : {"sorte": partie | paragraphe | titre | tableau, "debut", "fin", "nom"}. None : pas trouvé, ou pas sûr."""
    m = _CIBLE.match(_imperatif(_nettoyer(phrase)))
    if not m or not md:
        return None
    quoi, rang, L = m.group("quoi"), _ORDRE.get(m.group("rang") or "", 0), md.split("\n")
    mots = [w for w in re.findall(r"[a-z0-9]{2,}", m.group("suite")) if w not in _MOTS_VIDES]
    faire = lambda sorte, x: {"sorte": sorte, "debut": x[0], "fin": x[1], "nom": x[2]}                 # noqa: E731
    vu = lambda w, t: re.search(rf"\b{re.escape(w[:max(4, len(w) - 1)])}", fold(t))                    # noqa: E731
    if re.match(r"titre", quoi) and not rang and not mots:
        i = next((k for k, x in enumerate(L) if re.match(r"#[ \t]+\S", x)), None)
        return faire("titre", (i, i + 1, titre_de(md))) if i is not None else None
    if quoi == "tableau":
        tables, i = [], 0
        while i < len(L):
            j = i
            while j < len(L) and L[j].lstrip().startswith("|"):
                j += 1
            if j > i + 1:
                tables.append((i, j, "tableau"))
            i = max(j, i + 1)
        return faire("tableau", tables[rang - 1 if rang > 0 else rang]) if tables and abs(rang or 1) <= len(tables) and (rang or len(tables) == 1) else None
    parag = quoi.startswith("paragraphe")
    choix = _paragraphes(md) if parag else _parties(md)
    if not choix:
        return None
    if re.match(r"parties?|sections?|chapitres?|paragraphes?", quoi):
        if rang:
            return faire("paragraphe" if parag else "partie", choix[rang - 1 if rang > 0 else rang]) if abs(rang) <= len(choix) else None
        textes = ["\n".join(L[a:b]) for a, b, _ in choix]
        for ou in ([n for _, _, n in choix], textes):                       # le titre d'abord, le texte ensuite
            notes = [sum(1 for w in mots if vu(w, t)) for t in ou]
            haut = max(notes) if mots else 0
            if haut and notes.count(haut) == 1 and haut >= len(mots) * 0.5:
                return faire("paragraphe" if parag else "partie", choix[notes.index(haut)])
        return None
    if mots or rang:                                                        # « le premier exemple », « l'introduction de Dune » : au doute, tout le texte
        return None
    noms = {"conclusion": r"conclusion|pour conclure|en resume|a retenir|bilan|le mot de la fin", "introduction": r"introduction|en bref|resume|apercu|presentation", "intro": r"introduction|en bref|resume|apercu|presentation",
            "personnages": r"personnages?", "themes": r"themes?", "dates": r"dates?|chronologie|reperes", "exemples": r"exemples?", "exemple": r"exemples?", "etapes": r"etapes?|methode", "points": r"points?"}.get(quoi)
    if noms:
        vus = [x for x in choix if re.search(rf"\b(?:{noms})\b", fold(x[2]))]
        if len(vus) == 1:
            return faire("partie", vus[0])
        if quoi == "conclusion" and not vus:                                # pas de partie de ce nom : l'encadré « à retenir » de la fin
            b = len(md.rstrip().split("\n"))
            a = b
            while a and L[a - 1].lstrip().startswith(">"):
                a -= 1
            return faire("encadre", (a, b, "encadré final")) if a < b else None
    return None


def raccorder(md: str, c: dict, neuf: str) -> str:
    """Le document avec ce passage-là remplacé par ce que le modèle vient d'écrire."""
    neuf = nettoyer_md(neuf).strip("\n")
    if c["sorte"] == "partie":
        siennes = _parties(neuf)
        if len(siennes) > 1:                                                # il a tout réécrit : on n'en prend que la partie voulue
            meme = [x for x in siennes if fold(x[2]) == fold(c["nom"])]
            if meme:
                neuf = "\n".join(neuf.split("\n")[meme[0][0]:meme[0][1]]).strip("\n")
        neuf = re.sub(r"\A#{1,6}[ \t]*", "## ", neuf) if re.match(r"#{1,6}[ \t]*\S", neuf) else f"## {c['nom']}\n{neuf}"
    elif c["sorte"] == "titre":
        t = next((x for x in neuf.split("\n") if x.strip()), "")
        neuf = "# " + (oral(t).strip(" .«»\"") or c["nom"])
    elif c["sorte"] == "encadre":
        neuf = "\n".join("> " + re.sub(r"^\s*(?:>|#{1,6})\s*", "", x) for x in neuf.split("\n") if x.strip())
    elif c["sorte"] == "paragraphe":
        neuf = "\n".join(x for x in neuf.split("\n") if not re.match(r"#{1,6}[ \t]", x)).strip("\n")
    if not neuf.strip():
        return md
    L = md.split("\n")
    suite = L[c["fin"]:]
    return "\n".join(L[:c["debut"]] + [neuf] + ([""] if suite and suite[0].strip() and c["sorte"] != "titre" else []) + suite)


def enlever(md: str, c: dict) -> str:
    L = md.split("\n")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(L[:c["debut"]] + L[c["fin"]:])).strip("\n")


# --------------------------------------------------------------------------- lire à voix haute
def a_lire(md: str) -> str:
    """Le document en phrases à dire : titres suivis d'un point, tableaux dits ligne par ligne, code passé."""
    out, entete, code = [], None, False
    for brut in str(md or "").split("\n"):
        x = brut.strip()
        if x.startswith("```"):
            if not code:
                out.append("Un morceau de code est affiché.")
            code = not code
            continue
        if code or not x or re.fullmatch(r"[-=_*\s]{3,}", x):
            continue
        if x.startswith("|"):
            cells = [oral(c) for c in x.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?|", c.replace(" ", "")) for c in cells):
                continue
            if entete is None:
                entete = cells
                continue
            out.append((cells[0] + " : " if cells[0] else "") + ", ".join(
                f"{h.lower()} {c}" if h and len(cells) > 2 else c for h, c in zip(entete[1:], cells[1:]) if c).rstrip(".") + ".")
            continue
        entete = None
        t = oral(x)
        if t:
            out.append(t if re.search(r"[.!?…:;»]$", t) else t + ".")
    return re.sub(r"\s+", " ", " ".join(out)).strip()


# --------------------------------------------------------------------------- la séance (utilisée par core.py)
_encours: dict = {"seance": None}


def en_cours() -> bool:
    """Une réponse en document s'écrit : le cerveau ne réfléchit pas à part, ne contrôle pas le texte comme un ordre
    exécuté et laisse passer le flux tel quel."""
    return _encours["seance"] is not None


_OUTILS = re.compile(r"https?|\b(?:documents?|pdf|fichiers?|pages?|articles?|mails?|courriels?|site|ecran|photos?|images?|captures?|presse papiers?|notes?|agenda|joints?|"
                     r"dossiers?|excel|word|youtube|video|actualites?|infos?|internet|web)\b")


def sans_outils_de_plus(phrase: str) -> bool:
    """Un document écrit de tête (« résume-moi Dune ») garde la liste d'outils de la demande d'avant : ce qu'Ollama a déjà
    lu reste en cache et les premiers mots viennent aussi vite. « Résume ce PDF », lui, a besoin des siens."""
    return en_cours() and not _OUTILS.search(fold(phrase))


def _ampleur() -> float:
    """Combien de fois la fenêtre du modèle local contient celle de 8 192 jetons pour laquelle ces tailles sont faites."""
    from . import config as _config
    from .tools.registry import runtime
    try:
        return max(1.0, min(3.0, _config.profile(runtime.config)["contexte"] / 8192))
    except Exception:
        return 1.0


def trop_long(place: float) -> bool:
    """Le document à réécrire ne tient pas à côté des outils (la moitié de la fenêtre du modèle local) : on s'en passe,
    plutôt que d'en couper le milieu."""
    s = _encours["seance"]
    return s is not None and s.joint > 0 and s.joint + 1500 > place


def jetons(fenetre: int, base: int = 2800) -> int:
    """La longueur permise à la réponse : un long document traduit ou corrigé doit ressortir en entier, si la fenêtre du
    modèle le permet."""
    s = _encours["seance"]
    joint = s.joint if s is not None and s.modif[0] not in ("ajouter", "suite") and s.passage is None else 0
    return int(max(base, min(joint / 2.4 + 500, fenetre * 0.4)))


def tronquer() -> None:
    """Le modèle s'est arrêté avant la fin (longueur maximale, boucle) : le document le dira."""
    if _encours["seance"] is not None:
        _encours["seance"].tronque = True


def prose(texte: str) -> str:
    """Le texte sans ses tableaux ni ses blocs de code, pour y chercher une boucle : « 8h-12h » cinq fois de suite dans un
    planning n'en est pas une. Une même ligne quatre fois de suite, si : elle est rendue telle quelle."""
    if not en_cours():
        return texte
    lignes = [x.strip() for x in texte.split("\n") if x.strip()]
    n = 9 if lignes and lignes[-1].startswith("|") else 4       # un tableau vide à remplir a des lignes pareilles
    if len(lignes) >= n and len(set(lignes[-n:])) == 1 and len(lignes[-1]) > 3:
        return texte + (" boucle" * 9)
    return "\n".join(x for x in texte.split("\n") if "|" not in x and not re.match(r"\s*[-*+] \[[ x]\]", x))


class Porte:
    """Ce que le modèle local écrit va tel quel au découpeur, mot à mot : ni contrôle d'action, ni phrase répétée retirée
    (un document en a le droit). Seul un appel d'outil écrit en toutes lettres est retenu : il sera exécuté, pas dit."""

    def __init__(self, brain):
        self.brain, self.pos, self.vu, self.ferme = brain, 0, "", False

    def recoit(self, texte: str) -> None:
        if self.ferme:
            return
        if not self.pos:
            tete = texte.lstrip()
            mot = re.match(r"[a-z][a-z0-9_]*", tete)
            if tete[:1] == "{" or tete.startswith(("<tool", "<|")) or mot and re.match(r"[a-z0-9]*_[a-z0-9_]*\s*[({\"]?|[a-z0-9]+\s*[({]", tete) and (
                    "_" in mot.group(0) or not tete[mot.end():].startswith(" (")):
                self.ferme = True
                return
            if not tete or (mot and len(tete) < 20):        # « calcu… » : peut-être un nom d'outil
                return
            if getattr(self.brain, "_dit", ""):             # après un outil : le nouveau texte ne se colle pas au précédent
                self.brain._dire("\n")
        self.brain._dire(texte[self.pos:])
        self.pos, self.vu = len(texte), texte


def reglage(config: dict) -> str:
    v = str(((config or {}).get("artefacts") or {}).get("reponses", "auto")).strip().lower()
    return v if v in ("auto", "documents", "jamais") else "auto"


def _deballer(texte: str) -> str:
    """Réponse rendue en JSON par un petit modèle ({"dire": "…", "document": "…"}) : remise dans la forme attendue."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", texte.strip())
    if not (t.startswith("{") and t.endswith("}")):
        return texte
    try:
        import json
        d = json.loads(t, strict=False)
    except ValueError:
        return texte
    mots = [str(v).strip() for v in d.values() if isinstance(v, str) and str(v).strip()]
    if not mots:
        return texte
    long = max(mots, key=len)
    return mots[0] + "\n---\n" + long if mots[0] != long and len(long) > 80 else long


def _couper(md: str, place: int) -> str:
    """Le début du texte, arrêté à une fin de paragraphe si elle n'est pas trop loin, sinon de phrase, sinon de mot."""
    t = md[:place]
    for fin in ("\n", ". ", " "):
        i = t.rfind(fin)
        if i > place * 0.7:
            return t[:i + (fin == ". ")]
    return t


class Seance:
    CADENCE = 0.07                          # secondes entre deux mises à jour de l'encadré

    def __init__(self, phrase: str, genre: str, modif: tuple = ("", ""), base: dict | None = None):
        self.phrase, self.genre, self.modif, self.base = phrase, genre, modif, base
        self.ident, self.md, self.t0, self._t = "", "", time.time(), 0.0
        self.relais = None                  # fonction(morceau) : la voix et la fenêtre
        self.coupe = Decoupeur(self._dire, self._ecrire)
        self.fini = False
        self.passage = cible(phrase, str(base["donnees"].get("md") or "")) if base is not None and modif[0] in ("passage", "raccourcir", "allonger", "simplifier", "corriger") else None
        self.joint, self.partiel = 0, False         # longueur du document joint ; trop long, seul son début l'a été
        self.contenu, self._avant = False, True     # quelque chose y est écrit ; l'encadré était-il déjà ouvert ?
        self.tronque, self._garde = False, ""       # le modèle s'est arrêté avant la fin ; début de réponse en JSON
        self.prete = False                  # la forme attendue est déjà dans la demande gardée par le cerveau

    # --- la demande
    def demande(self, texte: str) -> str:
        """La demande telle que le cerveau la reçoit : le document à reprendre devant, la forme attendue derrière."""
        if self.prete:
            return texte
        joint = ""
        if self.base is not None:
            md, place = str(self.base["donnees"].get("md") or ""), int((6500 if self.modif[0] == "ajouter" else 9000) * _ampleur())
            if self.modif[0] == "suite" and len(md) > 5000:     # pour continuer, c'est la fin qui compte
                md = md.split("\n", 1)[0] + "\n…\n" + md[-4500:].split("\n", 1)[-1]
            elif len(md) > place:
                md = _couper(md, place) + "\n…"
                self.partiel = self.modif[0] != "ajouter" and self.passage is None
            self.joint = len(md)
            joint = f"{JOINT}, celui dont il parle :\n{md}\n{_FIN}\n"
        return joint + texte + consigne(self.phrase, self.genre, self.modif, self.passage)

    def ouvrir(self) -> None:
        """L'encadré s'ouvre à l'instant où il demande, avec le titre : il voit que c'est parti. (Une retouche laisse le
        document d'avant sous ses yeux jusqu'aux premiers mots du nouveau.)"""
        from . import artefacts
        self._avant = artefacts.visible()
        try:
            if self.base is None:
                self._publier("", True)
            else:
                artefacts.commande("message", texte="Je reprends le document…")
        except Exception as e:
            print(f"[document] {type(e).__name__}: {e}")

    # --- le flux
    def _dire(self, morceau: str) -> None:
        if self.relais is not None:
            self.relais(morceau)

    def recoit(self, morceau: str) -> None:
        if not self.coupe.brut and (self._garde + str(morceau or "")).lstrip()[:1] == "{":
            self._garde += str(morceau)                 # du JSON : déballé à la fin, jamais lu tel quel
            return
        self.coupe.recoit(self._garde + str(morceau or ""))
        self._garde = ""

    def _entier(self, md: str) -> str:
        if self.base is not None and self.modif[0] == "ajouter":
            return inserer(self.base["donnees"]["md"], md)
        if self.passage is not None and not (re.match(r"\s*#[ \t]+\S", md) and len(_parties(md)) > 1 and len(_parties(md)) >= len(_parties(self.base["donnees"]["md"]))):
            return raccorder(self.base["donnees"]["md"], self.passage, md)
        if self.base is not None and self.modif[0] == "suite":
            return self.base["donnees"]["md"].rstrip() + "\n\n" + nettoyer_md(md)
        return md

    def _ecrire(self, md: str) -> None:
        now = time.time()
        if len(md) < 12 or (self.ident and now - self._t < self.CADENCE):
            return
        if not (titre_de(md) and "\n" in md) and len(md) < 60:
            return                                                        # le titre n'est pas fini d'écrire
        if self._carte_riche() and len(md) < 500:                         # la fiche d'un outil est déjà ouverte
            return
        self._t = now
        self._publier(self._entier(md), True)

    def _carte_riche(self) -> bool:
        from . import artefacts
        return any(i.get("t", 0) >= self.t0 and i["genre"] in artefacts.RICHES for i in artefacts._etat["items"][-4:])

    def _publier(self, md: str, vivant: bool, note: str = "") -> None:
        from . import artefacts
        self.contenu = self.contenu or bool(md)
        titre = titre_de(md)
        if fold(titre).strip(" ?!.…:") in _CREUX:            # le modèle a recopié l'exemple au lieu de nommer le sujet
            nom = titre_question(self.phrase)
            md = re.sub(r"^(#{1,3})[ \t]*\S.*$", lambda m: f"{m.group(1)} {nom}", md, count=1, flags=re.M)
            titre = nom
        titre = titre or (self.base["titre"] if self.base else titre_question(self.phrase))
        d = {"md": md, "vivant": vivant, "type": self.genre, "question": self.phrase, "note": note}
        if self.base is not None:
            d["version"] = int(self.base["donnees"].get("version") or 1) + 1
            d["modif"] = self.modif[0]
            d["parent"] = self.base["ident"]
        if not self.ident:
            self.ident = f"doc-{int(self.t0 * 1000)}"
            artefacts.montrer("document", titre, d, ident=self.ident)
        else:
            artefacts.maj(self.ident, d, titre=titre, garder=not vivant)

    # --- la fin
    def finir(self, reponse: str, coupee: bool = False) -> str:
        """Range la réponse finale. Renvoie ce qui est dit (et noté dans la conversation)."""
        self.fini = True
        flux = self.coupe
        if self._garde:
            flux.recoit(_deballer(self._garde))
            self._garde = ""
        dit, md = flux.fin() if flux.brut else ("", "")
        reponse = _deballer(str(reponse or "").strip())
        if reponse and not coupee:
            net = Decoupeur()
            net.recoit(reponse)
            dit2, md2 = net.fin()
            if md2 and (len(md2) >= 200 or len(md2) >= len(md) * 0.6):      # la réponse finale fait foi (relance, deuxième étape)
                md = md2
            if not flux.brut or (not md2 and not md):
                dit = dit2 or dit
            elif not md2 and reponse not in flux.brut:      # une panne dite après un début de document
                dit = (dit + " " + reponse).strip()
        if self.contenu and not md:
            md = flux.md
        if md and not (self._carte_riche() and len(md) < 500):
            tronque = coupee or self.tronque or _tronque(md)
            self._publier(self._entier(md), False, "Écriture interrompue : dis « continue le document »." if tronque else
                          "Le document était très long : seul son début a été repris. L'ancienne version est juste avant, flèche ‹." if self.partiel else "")
        else:
            if self.ident:                                  # ouvert puis rien à y mettre (réponse courte, panne) : il s'en va
                from . import artefacts
                artefacts.retirer(self.ident, cacher=not self._avant and not self._carte_riche())
                self.ident, self.contenu = "", False
            if md:
                dit = dit or oral(md)
        return dit or reponse or ("C'est affiché." if self.contenu else "")

    @property
    def montre(self) -> bool:
        """Un document est affiché, avec quelque chose dedans."""
        return bool(self.ident) and self.contenu


def _tronque(md: str) -> bool:
    """La réponse s'arrête-t-elle au milieu d'une phrase (longueur maximale atteinte) ?"""
    der = md.rstrip().split("\n")[-1].strip()
    if not der or der.startswith("|") and der.endswith("|") or der == "```":
        return False
    if re.match(r"[-*•+>#|\[]|\d+[.)] ", der):
        return False
    t = oral(der)
    return len(md) > 1500 and len(t) > 60 and not re.search(r"[.!?…:»\")\]]$", t)


def preparer(phrase: str, config: dict, canal=None, cerveau=None) -> Seance | None:
    """La séance de document pour cette demande, ou None (réponse ordinaire, avec peut-être une petite carte)."""
    mode = reglage(config)
    if mode == "jamais" or getattr(canal, "sans_ecran", False):
        return None
    s = _choisir(phrase, config, cerveau)
    if s is None:
        _encours["fil"] = False                         # on parle d'autre chose : « en anglais » ne vise plus le document
    if s is None and mode == "auto":
        from . import artefacts, rendu
        if rendu.attendue(phrase):
            artefacts.preparer()
    return s


def _choisir(phrase: str, config: dict, cerveau=None) -> Seance | None:
    attente = getattr(cerveau, "pending", None)         # « oui, passe par Claude » : la demande gardée attendait un document
    if isinstance(attente, str) and MARQUE in attente and len(str(phrase).split()) <= 8:
        garde = sans_consigne(attente).rsplit("]\n", 1)[-1].strip()
        s = Seance(garde, type_demande(garde) or "explication")
        s.prete = True
        return s
    from . import artefacts
    modif = modification(phrase, devant())
    if modif[0] == "suite" and len(_nettoyer(phrase).split()) < 3:      # « continue » tout court : seulement si l'écriture a été interrompue
        it = artefacts.document_courant()
        modif = modif if it is not None and "interrompue" in str(it["donnees"].get("note") or "") else ("", "")
    if modif[0]:
        nomme = re.search(r"\b(?:document|texte|resume|artefact|encadre|lettre|article|tutoriel|guide|comparatif|fiche|poeme|plan)\b", fold(phrase))
        base = artefacts.document_courant(FRAIS if nomme else 300.0)
        if base is not None and (artefacts.au_premier_plan(900) or not _autre_travail(phrase, config)):   # un projet ouvert garde ses « corrige… »
            return Seance(phrase, str(base["donnees"].get("type") or ""), modif, base)
    genre = type_demande(phrase) or _precision(phrase)
    if not genre or (not (genre == "programme" and _PROGRAMME_VIE.search(fold(phrase))) and _autre_travail(phrase, config)):
        return None
    return Seance(phrase, genre)


_AUTRE_CHOSE = re.compile(r"^(?:non|oui|ok|d'accord|merci|rien|laisse|annule|oublie|stop|tant pis|peu importe|aucune?|je (?:ne |n')?(?:sais|veux)|arrete|attends|plus tard|bonjour|salut|bonne)\b")


def _precision(phrase: str) -> str:
    """« Résume-moi un livre. — Lequel ? — Dune. » : la réponse à la question qu'elle vient de poser, donc le document."""
    attente, _encours["attente"] = _encours.get("attente"), None
    f = _nettoyer(phrase)
    if not attente or time.time() - attente[1] > 120 or not f or len(f.split()) > 9 or _AUTRE_CHOSE.match(f) or _ACTION.match(f) or _PC.search(f):
        return ""
    from .rendu import attendue
    return "" if attendue(phrase) or str(phrase).strip().endswith("?") or str(phrase).startswith(("[", "(")) else attente[0]


def _autre_travail(phrase: str, config: dict) -> bool:
    """« développe un jeu », « fais une recherche approfondie » : un travail pour Hermes ou un projet, pas un texte."""
    try:
        from . import hermes, projets
        return bool(hermes.route(phrase, config) or projets.route(phrase, config))
    except Exception as e:
        print(f"[document] {type(e).__name__}: {e}")
        return False


def commencer(seance: Seance, relais) -> None:
    seance.relais = relais
    _encours["seance"] = seance


def conclure(seance: Seance, reponse: str, coupee: bool = False, cerveau=None) -> str:
    _encours["seance"] = None
    if seance.fini:
        return reponse
    dit = seance.finir(reponse, coupee)
    _encours["fil"] = seance.montre
    if not seance.montre and not coupee and seance.base is None and dit.rstrip(" »\")").endswith("?"):
        _encours["attente"] = (seance.genre, time.time())       # elle a demandé une précision : voir _precision()
    try:
        if cerveau is not None and seance.montre:
            alleger(cerveau, seance, dit)
    except Exception as e:
        print(f"[document] {type(e).__name__}: {e}")
    return dit


def alleger(cerveau, seance: Seance, dit: str) -> None:
    """Dans l'historique du modèle local, le document est remplacé par son début et son plan : la fenêtre reste à la
    conversation, et la demande suivante ne relit pas tout."""
    messages = getattr(getattr(cerveau, "local", cerveau), "messages", None)
    if not isinstance(messages, list):
        return
    from . import artefacts
    it = artefacts.trouver(seance.ident) or {}
    md = str((it.get("donnees") or {}).get("md") or "")
    plan = " ; ".join(oral(x) for x in re.findall(r"^##\s+(.+)$", md, re.M))[:300]
    debut = a_lire(re.sub(r"(?m)^(?:#|\|).*$", "", md))[:700]
    for m in reversed(messages):
        if m.get("role") == "assistant" and isinstance(m.get("content"), str) and len(m["content"]) > len(dit) + 200:
            m["content"] = (f"{dit}\n(Texte affiché à l'écran : « {it.get('titre', '')} »"
                            f"{'. Parties : ' + plan if plan else ''}. Il commence ainsi : {debut}…)")
            break
    for m in reversed(messages):
        if m.get("role") == "user" and isinstance(m.get("content"), str) and MARQUE in m["content"]:
            m["content"] = sans_consigne(m["content"])
            break
