"""Ordres directs des gestes (0.45) : fenêtres, défilement, onglets, touches, numéros, clic par nom, pause et son.

Appelé par direct.match avant ses propres règles : match(phrase, phrase repliée, config) -> Order | None. La phrase
entière doit être un ordre connu ; au moindre doute (suite, destinataire, « moi un… »), None : le cerveau s'en charge.
Un nombre seul n'est un clic que si des numéros sont affichés, « stop » n'agit que si la page défile.
"""
from __future__ import annotations

import re
import time

from . import bureau
from .direct import NUM, PRE, Order, fold, full, number


def _g():
    from .tools import gestes
    return gestes


def _n():
    from .tools import numeros
    return numeros


FEN = r"(?:la |cette |ma )?fenetre(?: active| ouverte)?"
CETTE = rf"(?:{FEN}|ca|cette appli(?:cation)?|ce logiciel)"
PAGE = r"(?:la |cette )?page(?: web| internet)?"
FOIS = rf"(?: (?P<n>{NUM}) fois)?"
METS = r"(?:mets|met|mettre|colle|ancre|place|passe|deplace|pousse|envoie|bascule)"
TOUCHE = r"(?:appuie|appuyer|tape|fais|presse)(?: encore)?(?: sur)?(?: la touche| le bouton| la(?= fleche)| les(?= fleche))?|touche"
_T = {"entree": r"entree?|entrer|enter|retour chariot", "echap": r"echap(?:pe|er|pement)?|escape", "tabulation": r"tab(?:ulation)?",
      "espace": r"(?:la barre d')?espace", "effacer": r"(?:retour arriere|backspace|effacer)", "supprimer": r"suppr(?:imer)?|delete",
      "fleche_haut": r"fleche (?:du |vers le |en )?haut", "fleche_bas": r"fleche (?:du |vers le |en )?bas",
      "fleche_gauche": r"fleche (?:de |vers la |a )?gauche", "fleche_droite": r"fleche (?:de |vers la |a )?droite"}

# (action de l'outil geste, valeur, phrases) ; {n} : nombre de fois ou numéro ; {x} : nom ou texte
_REGLES = [
    # fenêtre
    ("gauche", "", rf"{METS} (?:{CETTE}|la|le) (?:a|vers la|sur la|cote) gauche|{FEN} a gauche"),
    ("droite", "", rf"{METS} (?:{CETTE}|la|le) (?:a|vers la|sur la|cote) droite|{FEN} a droite"),
    ("agrandir", "", rf"(?:agrandis|agrandir|maximise|maximiser) (?:{CETTE}|au maximum)|{METS} {FEN} en grand"),
    ("reduire", "", rf"(?:reduis|reduire|minimise|minimiser|cache) (?:{FEN}|cette appli(?:cation)?|ce logiciel)"),
    ("restaurer", "", rf"(?:restaure|retrecis) {FEN}|(?:remets|remettre) {FEN} (?:normale?|en taille normale|a sa taille|comme avant)"),
    ("bureau", "", r"(?:reduis|reduire|minimise|cache) (?:tout(?:es)?(?: les fenetres)?)|"
                   r"(?:affiche|afficher|montre|montrer|reviens (?:sur|au)|va sur)(?: moi)? le bureau(?: windows)?"),
    ("remettre_fenetres", "", r"(?:remets|remettre|reaffiche|remontre|rouvre|restaure) (?:toutes )?(?:les|mes) fenetres"),
    ("fermer_fenetre", "", rf"(?:ferme|fermer|quitte)(?: moi)? (?:{FEN}|cette appli(?:cation)?|ce logiciel)"),
    ("autre_ecran", "", rf"{METS} {CETTE} (?:sur|vers|dans|a) (?:l'autre|le deuxieme|le second|mon autre|l') ?ecran(?: suivant)?|"
                        rf"(?:change|changer) {FEN} d'ecran|{FEN} sur l'autre ecran"),
    ("fenetre_suivante", "", r"(?:passe a la |va a la |va sur la )?(?:fenetre|autre fenetre) (?:suivante|d'apres)|(?:passe a |va sur |montre )l'autre fenetre|"
                             r"(?:change|changer) de fenetre|(?:bascule|basculer) (?:de|sur l'autre) fenetre|"
                             r"(?:reviens a la |retourne a la |va a la )?fenetre (?:precedente|d'avant)|alt tab"),
    ("bureau_nouveau", "", r"(?:ouvre|cree|creer|ajoute|fais)(?: moi)? un (?:nouveau bureau(?: virtuel)?|(?:autre )?bureau virtuel)|nouveau bureau(?: virtuel)?"),
    ("bureau_fermer", "", r"(?:ferme|supprime) (?:ce|le) bureau virtuel"),
    ("bureau_suivant", "", r"(?:(?:passe|va|change) (?:au|sur le|de) )?bureau (?:virtuel )?(?:suivant|d'apres|de droite)|(?:va|passe) (?:au|sur le) prochain bureau"),
    ("bureau_precedent", "", r"(?:(?:passe|va|reviens|retourne) (?:au|sur le) )?bureau (?:virtuel )?(?:precedent|d'avant|de gauche)"),
    ("quitter_plein_ecran", "", r"(?:quitte|quitter|sors du|sors de|enleve|arrete|ferme) (?:le |ce )?(?:mode )?plein ecran|fin du plein ecran"),
    ("plein_ecran", "", rf"(?:(?:{METS} )?(?:la video |le film |{FEN} |{PAGE} |ca |toi |le |la )?en )?(?:mode )?plein ecran|"
                        r"(?:mets|passe)(?: moi)? (?:la video|le film|ca)? ?en plein ecran"),
    # défiler
    ("defiler", "bas", r"(?:continue|continuer) (?:de |a )?(?:descendre|defiler)(?: tout seul| doucement| lentement)?|"
                       r"(?:descends|defile|fais defiler(?: la page| le texte)?|defilement)(?: tout seul| doucement| lentement| en continu| automatiquement| automatique| sans t'arreter)"),
    ("defiler", "haut", r"(?:continue|continuer) (?:de |a )?(?:remonter|monter)|remonte (?:tout seul|doucement|lentement|en continu)"),
    ("debut", "", rf"(?:(?:remonte|monte|va|reviens|retourne|scrolle) (?:tout )?|tout )en haut(?: (?:de {PAGE}|du document|du texte|de la fenetre))?|"
                  rf"(?:va |reviens |retourne |remonte )?au debut (?:de {PAGE}|du document|du texte)"),
    ("fin", "", rf"(?:(?:descends|descend|va|scrolle) (?:tout )?|tout )en bas(?: (?:de {PAGE}|du document|du texte|de la fenetre))?|"
                rf"(?:va |descends )?a la fin (?:de {PAGE}|du document|du texte)|(?:va|descends) jusqu'(?:en|au) bas"),
    ("descendre", "peu", rf"(?:descends|descendre|defile|scrolle|baisse {PAGE})(?: {PAGE})? (?:encore )?(?:un (?:petit )?peu|legerement)(?: plus bas| vers le bas)?|un peu plus bas"),
    ("monter", "peu", rf"(?:remonte|remonter|scrolle)(?: {PAGE})? (?:encore )?(?:un (?:petit )?peu|legerement)(?: plus haut| vers le haut)?|un peu plus haut"),
    ("descendre", "beaucoup", r"(?:descends|defile|scrolle) (?:beaucoup|bien plus bas|loin|a fond)"),
    ("monter", "beaucoup", r"remonte (?:beaucoup|bien plus haut|loin)"),
    ("descendre", "{n} pages", rf"(?:descends|defile) (?:de |d')?(?P<n>{NUM}) (?:pages?|ecrans?|fois)"),
    ("monter", "{n} pages", rf"remonte (?:de |d')?(?P<n>{NUM}) (?:pages?|ecrans?|fois)"),
    ("descendre", "", rf"(?:descends|descend|scrolle|defile|fais defiler|faire defiler|descendre)(?: {PAGE}| dans {PAGE}| le texte)?(?: encore)?(?: plus bas| vers le bas)?|baisse {PAGE}"),
    ("monter", "", rf"(?:remonte|remonter|fais remonter|fais defiler|defile|scrolle)(?: {PAGE}| dans {PAGE}| le texte)?(?: encore)?(?: plus haut| vers le haut)|"
                   rf"(?:remonte|remonter)(?: {PAGE}| dans {PAGE})?(?: encore)?|monte {PAGE}"),
    # onglets et pages
    ("onglet_rouvrir", "", r"(?:rouvre|rouvrir|remets|recupere|retrouve)(?: moi)? (?:l'onglet|le dernier onglet|mon onglet|l'onglet que (?:j'ai|tu as) ferme)(?: ferme| que (?:j'ai|tu as|je viens de) (?:ferme|fermer))?"),
    ("onglet_nouveau", "", r"(?:(?:ouvre|ouvrir|cree|fais|ajoute)(?: moi)? )?(?:un )?(?:nouvel|autre) onglet|(?:ouvre|cree)(?: moi)? un onglet"),
    ("onglet_fermer", "", rf"(?:ferme|fermer)(?: moi)? (?:(?:l'|cet |mon )onglet(?: actif| ouvert)?|cette page(?: web)?|la page(?: web)?)"),
    ("onglet_suivant", "", r"(?:(?:passe|va) (?:a l'|sur l'))?onglet (?:suivant|d'apres|de droite)|(?:passe|va) (?:a|sur) l'autre onglet|(?:change|changer) d'onglet"),
    ("onglet_precedent", "", r"(?:(?:passe|va|reviens|retourne) (?:a l'|sur l'))?onglet (?:precedent|d'avant|de gauche)"),
    ("onglet_numero", "dernier", r"(?:(?:va|passe) (?:au|sur le) )?dernier onglet"),
    ("onglet_numero", "{n}", rf"(?:(?:va|passe) (?:a l'|sur l'|au )?)?onglet (?:numero )?(?P<n>{NUM})"),
    ("onglet_numero", "{o}", r"(?:va|passe) (?:au|sur le) (?P<o>premier|deuxieme|second|troisieme|quatrieme|cinquieme|sixieme|septieme|huitieme) onglet"),
    ("page_precedente", "", r"(?:(?:reviens|retourne|va|retour) a la )?page (?:precedente|d'avant)|reviens (?:a|sur) la page (?:precedente|d'avant)|retour a la page precedente"),
    ("page_suivante", "", r"(?:(?:va|passe|avance) a la )?page (?:suivante|d'apres)"),
    ("actualiser", "", rf"(?:actualise|actualiser|recharge|recharger|rafraichis|rafraichir)(?: {PAGE}| l'onglet| le site)?"),
    ("zoom_normal", "", rf"(?:zoom|taille) (?:normale?|a cent|a 100)(?: ?%| pour ?cent)?|(?:remets|remettre) le zoom(?: normal| a zero| a cent| a 100(?: ?%)?)?|(?:enleve|annule) le zoom"),
    ("zoom_plus", "", rf"(?:zoome|zoomer|zoom)(?: encore| un peu| plus| avant)?(?: sur {PAGE}| {PAGE})?|(?:agrandis|grossis) (?:{PAGE}|le texte|l'affichage)"),
    ("zoom_moins", "", rf"(?:dezoome|dezoomer|de zoome)(?: encore| un peu| plus)?(?: {PAGE})?|zoom arriere|(?:reduis|rapetisse) (?:{PAGE}|le texte|l'affichage)"),
    # édition
    ("tout_selectionner", "", r"(?:selectionne|selectionner|prends)(?: moi)? tout(?: le texte)?|tout selectionner"),
    ("copier", "", r"(?:copie|copier|fais copier)(?: ca| le| la| la selection| le texte selectionne| ce qui est selectionne| ce texte)?|copie le texte"),
    ("coller", "", r"(?:colle|coller|fais coller)(?: ca| le| la)?(?: ici| la| dedans)?|colle (?:le texte|ce que j'ai copie|le presse papiers?)(?: ici)?"),
    ("couper", "", r"coupe (?:ca|la selection|le texte|le texte selectionne|ce texte)|fais couper"),
    ("retablir", "", r"(?:retablis|retablir) ca|(?:retablis|retablir|refais) (?:la frappe|ce que j'ai annule|ce que tu as annule)|fais retablir|(?:controle|control|ctrl) y"),
    ("annuler", "", r"annule (?:la frappe|la saisie|ce que (?:je viens|tu viens) de (?:taper|ecrire|faire dans le texte)|le collage|la mise en forme)|(?:controle|control|ctrl) z|fais annuler"),
    ("effacer_mot", "{n}", rf"(?:efface|supprime|enleve) (?:le dernier mot|(?:les )?(?P<n>{NUM}) derniers mots)"),
    ("enregistrer", "", r"(?:enregistre|sauvegarde|enregistrer|sauvegarder)(?: (?:le|ce|mon) (?:document|fichier|travail|texte|classeur|tableau|dessin))?|(?:controle|control|ctrl) s"),
    ("imprimer", "", rf"imprime(?: (?:ca|{PAGE}|(?:le|ce|mon) document|cette feuille))?|lance l'impression"),
    # touches
    *[(a, "{n}", rf"(?:{TOUCHE}) (?:{t}){FOIS}|(?:{TOUCHE}) (?P<n2>{NUM}) fois sur (?:la touche )?(?:{t})") for a, t in _T.items()],
    *[(a, "{n}", rf"(?:{t}){FOIS}") for a, t in _T.items() if a in ("echap", "tabulation") or a.startswith("fleche")],
    ("tabulation_arriere", "", rf"(?:{TOUCHE}) (?:maj|shift|majuscule) tab(?:ulation)?|tabulation arriere"),
    ("entree", "", r"(?:va |passe |reviens )?a la ligne|valide(?:r)? avec (?:la touche )?entree"),
]
REGLES = [(a, val, full(r)) for a, val, r in _REGLES]
ORDINAUX = {"premier": 1, "deuxieme": 2, "second": 2, "troisieme": 3, "quatrieme": 4, "cinquieme": 5, "sixieme": 6,
            "septieme": 7, "huitieme": 8}

# médias et son : la bonne phrase, et l'état réel plutôt qu'une bascule
MEDIAS = [(k, t, a, full(r)) for k, t, a, r in [
    ("reprendre", "media", "lecture", r"(?:reprends|reprendre|relance|remets|redemarre|continue) (?:la lecture|la musique|la video|le film|la chanson|le morceau|l'episode)|"
                                      r"(?:enleve|retire|arrete|leve) (?:la )?pause|(?:remets|appuie sur|fais) (?:la )?(?:lecture|play)|play"),
    ("pause", "media", "pause", r"(?:mets |met |mettre )?(?:(?:la musique|la video|la lecture|le film|la chanson|l'episode|ca) )?(?:en |sur )?pause|"
                                r"pause (?:la musique|la video|le film)|appuie sur pause|(?:arrete|stoppe) (?:la video|le film|la lecture)"),
    ("son_remis", "volume", "retablir", r"(?:remets|remettre|retablis|retablir|reactive|rallume|rends)(?: moi)? (?:le |du )?son|(?:enleve|retire|coupe) (?:la sourdine|le mute)|demute"),
    ("muet", "volume", "muet", r"(?:coupe|couper|enleve|eteins)(?: moi)? le (?:son|volume)|(?:mets|met) (?:le son |le pc |l'ordi )?en sourdine|sourdine|mute(?: le son)?"),
]]

COTE = full(rf"{METS} (?P<x>.+?) (?:a|sur la|cote) (?P<c>gauche|droite)(?: (?:et|puis) (?:{METS} )?(?P<y>.+?) (?:a|sur la|cote) (?P<d>gauche|droite))?")
COTE_A_COTE = full(rf"{METS} (?P<x>.+?) et (?P<y>.+?) cote a cote|{METS} (?:les (?:deux )?|mes (?:deux )?)?fenetres cote a cote")
ALLER = full(r"(?:va|vas|bascule|passe|reviens|retourne|mets toi|affiche|montre)(?: moi)? (?:sur |dans |a )?(?P<x>.+)")
TAILLE = full(r"(?P<v>agrandis|maximise|reduis|minimise) (?P<x>.+)")
RECHERCHE = full(rf"(?:cherche|recherche|rechercher)(?: moi)? (?P<x>.+?) (?:dans|sur) (?:{PAGE}|(?:le|ce) (?:document|texte|pdf))|"
                 rf"(?:cherche|recherche) dans (?:{PAGE}|(?:le|ce) (?:document|texte|pdf)) (?P<x2>.+)")
MONTRE_NUM = full(r"(?:montre|affiche|mets|montrer|afficher|remontre|remets|reaffiche)(?: moi)? (?:les |des )?(?:numeros|pastilles)(?: a l'ecran| partout| sur (?:la page|la fenetre|l'ecran|les boutons))?|"
                  r"(?:les )?numeros|numerote(?: moi)? (?:les boutons|la page|la fenetre|l'ecran|tout)|(?:ou|sur quoi) (?:est ce que )?je (?:peux|dois) cliquer")
CACHE_NUM = full(r"(?:cache|enleve|efface|retire|masque|vire|ferme|cacher|enlever)(?: moi)? (?:les |la |ces |cette )?(?:numeros?|chiffres|pastilles|grille)")
GRILLE = full(r"(?:(?:montre|affiche|mets)(?: moi)? )?(?:la |une )?grille(?: sur l'ecran| de clic)?")
VERBE = r"(?P<v>double[ -]?cliqu\w*|double clic|(?:fais |fait )?(?:un )?(?:double clic|clic droit|clic)|cliqu\w+ droit|clic droit|cliqu\w+|clic|appuie|appuyer|selectionne|choisis|prends|ouvre)"
CLIC_NUM = full(rf"(?:{VERBE} )?(?:sur |avec )?(?:le |la )?(?:numero |case |chiffre |bouton )?(?P<n>{NUM})(?: (?P<fin>double[ -]?clic\w*|clic droit))?")
CLIC_SEUL = full(r"(?P<v>double[ -]?cliqu\w*|double clic|clic droit|cliqu\w+ droit|cliqu\w+|clic)(?: (?:ici|la|dessus|dedans|au milieu|au centre))?")
RETOUR_GRILLE = full(r"(?:grille precedente|(?:reviens|recule|retour)(?: en arriere| d'un cran)?)")
CLIC_NOM = full(r"(?:(?:clique|cliquer|click|appuie|appuyer)(?: moi)?(?: sur| dans)?|clic sur|active|coche|decoche) (?P<x>.+?)"
                r"(?: (?:dans|sur|de) (?:la |cette )(?:page|fenetre))?")
LECTEURS = {"vlc", "microsoft.media.player", "wmplayer", "video.ui", "mpc-hc64", "mpc-hc", "mpc-be64", "mpv", "potplayermini64", "kmplayer"}
FERME_VIDEO = full(r"(?:ferme|quitte|arrete et ferme)(?: moi)? (?:la video|le film|l'episode|le lecteur(?: video)?)")
FORCE = full(r"(?:force|forcer) (?:la fermeture|l'arret|a fermer|a quitter)(?: (?:de |du |d'|de l')?(?P<x>.+))?|"
             r"(?:ferme|tue|arrete) (?P<x2>.+?) de force|(?:ferme|arrete) (?:le |la )?de force|(?:force|tue) (?P<x3>[^ ]+)")
TAPE = re.compile(rf"^\W*(?:(?:dis |hey |ok )?jarvis\W*)?{PRE}(?:tape(?: ici| le texte| le mot| les mots| ca)?|(?:ecris|ecrire)(?: moi)?(?: ici| a l'endroit du curseur| au curseur))"
                  r"(?: ?: ?|,? )(?P<x>.+?)\s*$")
PAS_TAPE = re.compile(r"(?:un|une|des|moi|toi|nous|vous|quelque chose|n'importe|rien|tout|juste|le|la|les|l'|du|de la|mon|ma|mes|ton|ta|tes|son|sa|ses|dans|sur|a|au|aux|pour|lui|leur|plus|moins|"
                      r"ce que|tout ce|dessus|fort|vite|doucement|pas|en|avec|encore|du pied|ici)\b|[mtsd]'|\d+ fois|.* (?:dans|sur) (?:le|la|les|un|une|mon|ma|google|word|chrome|youtube)\b")
SUITE = re.compile(r"\b(?:puis|ensuite|apres)\b|\bet (?:mets|ouvre|ferme|clique|tape|ecris|descends|remonte|dis|lance|cherche|va|envoie|appuie|coupe|monte|baisse|reviens|copie|colle|fais)\b")
PAS_NOM = re.compile(r"^(?:ca|la|ici|dessus|dedans|lui|elle|moi|toi|quelque chose|un truc|un bouton|le bouton|un lien|le lien|droit\b.*|gauche|fort|"
                     r"(?:le |la |les )?(?:premier|premiere|deuxieme|second|seconde|troisieme|dernier|derniere)s?\b.*|(?:le|ce|cette|un) (?:meme|autre)\b.*)$")
# ce qui se dit de la voix, de la lumière… et n'est pas une fenêtre
PAS_FENETRE = re.compile(r"^(?:le |la |les |l'|mon |ma |mes |ce |cette )?(?:son|volume|musique|lumiere|luminosite|image|photo|video|police|voix|"
                         r"temperature|chauffage|tele|television|local|claude|mixte|suite|autre chose|projet|programme)\b")


def _ouverte(nom: str) -> bool:
    """Une fenêtre de ce nom est-elle ouverte ? (Sinon la phrase n'est pas pour nous.)"""
    if bureau.ecran is None or not nom or PAS_FENETRE.match(fold(nom)):
        return False
    try:
        return bureau.chercher(nom, sur=True) is not None
    except Exception:
        return False


def _geste(action: str, valeur: str = "") -> Order:
    return Order("geste", "geste", {"action": action, **({"valeur": valeur} if valeur else {})}, "", verbatim=True)


def _numeros(action: str, n: int | None = None) -> Order:
    return Order("numeros", "numeros", {"action": action, **({"numero": n} if n else {})}, "", verbatim=True)


def _comment(v: str) -> str:
    v = fold(v or "")
    return "double_cliquer" if "double" in v else "clic_droit" if "droit" in v else "cliquer"


def attendu(text: str) -> bool:
    """Dite sans « Jarvis », cette phrase est-elle la suite logique d'un geste en cours ? (filtre de la pièce)"""
    f = fold(" ".join(str(text or "").split()))
    if _n().actif() and len(f.split()) <= 7:
        o = _match_numeros(f)
        return o is not None
    return _g().defilement.actif() and _match_defilement(f) is not None


def _match_numeros(f: str) -> Order | None:
    """Phrases qui n'ont de sens que quand des numéros (ou la grille) sont à l'écran."""
    mode = _n().actif()
    if not mode:
        return None
    m = CLIC_NUM.match(f)
    if m:
        n = number(m.group("n"))
        if n is None or not 1 <= n <= 999:
            return None
        v = m.group("v") or m.group("fin") or ""
        if mode == "grille":                                    # « 5 » précise, « clique sur le 5 » clique
            return _numeros(_comment(v) if v and not re.match(r"(?:prends|choisis|selectionne|ouvre)", v) else "choisir", n)
        return _numeros(_comment(v), n)
    if mode == "grille":
        m = CLIC_SEUL.match(f)
        if m:
            return _numeros(_comment(m.group("v")))
        if RETOUR_GRILLE.match(f):
            return _numeros("retour")
    if re.fullmatch(r"\W*(?:laisse tomber|annule|non merci|rien|aucun|c'est bon|stop)\W*", f):
        return _numeros("cacher")
    return None


_STOP = full(r"stop|stoppe|arrete(?: toi)?(?: la| de (?:descendre|defiler|remonter))?|c'est bon|ca suffit|la c'est bon|pause")
_VITE = full(r"(?:un peu )?(?:plus vite|moins vite|plus lentement|moins lentement)|accelere(?: un peu)?|ralentis(?: un peu)?")


def _match_defilement(f: str) -> Order | None:
    if _STOP.match(f):
        return _geste("stop")
    if _VITE.match(f):
        lent = re.search(r"moins vite|plus lentement|ralentis", f)
        return _geste("defiler", "moins vite" if lent else "plus vite")
    return None


_pause: dict = {"t": 0.0, "demande": 0}        # la vidéo ou la musique qu'il vient de mettre en pause : « reprends » la relance
_REPRENDS = full(r"(?:c'est bon,? )?(?:reprends?|remets(?: la| le)?)")
_CONTINUE = full(r"continue")


def _noter_pause(on: bool) -> None:
    from .tools.registry import runtime
    _pause.update(t=time.time() if on else 0.0, demande=runtime.demande)


def _en_pause(aussitot: bool = False) -> bool:
    from .tools.registry import runtime
    if time.time() - _pause["t"] > 3600 or aussitot and runtime.demande - _pause["demande"] > 1:
        return False
    from . import services
    return services.a_reprendre() is None                       # un travail interrompu : « reprends » est pour lui


def match(orig: str, f: str, config: dict) -> Order | None:
    g = _g()
    if g.defilement.actif():
        o = _match_defilement(f)
        if o is not None:
            return o
    o = _match_numeros(f)
    if o is not None:
        return o
    if MONTRE_NUM.match(f):
        return _numeros("montrer")
    if CACHE_NUM.match(f):
        return _numeros("cacher")
    if GRILLE.match(f):
        return _numeros("grille")
    for kind, outil, action, rule in MEDIAS:
        if rule.match(f):
            return Order(kind, outil, {"action": action}, "", verbatim=True,
                         apres=(lambda: _noter_pause(action == "pause")) if outil == "media" else None)
    if _REPRENDS.match(f) and _en_pause() or _CONTINUE.match(f) and _en_pause(aussitot=True):
        return Order("reprendre", "media", {"action": "lecture"}, "", verbatim=True, apres=lambda: _noter_pause(False))
    # « encore » après un geste ; « plus bas », « annule ça » seulement dans la foulée d'un geste
    recent = g.dernier["action"] if time.time() - g.dernier["t"] < 90 and _enchaine(g) else ""
    if recent:
        from . import direct
        if g.dernier["t"] > direct._last["t"] and recent in g.REPETABLES and re.fullmatch(
                r"\W*(?:jarvis\W*)?(?:encore(?: une fois| un peu| un coup| plus)?|(?:une )?autre fois|continue|pareil)[\s.!]*", f):
            return _geste(recent, g.dernier["valeur"])
        if recent in ("descendre", "monter", "debut", "fin", "defiler") and re.fullmatch(r"\W*(?:encore )?plus (?:bas|haut)[\s.!]*", f):
            return _geste("descendre" if "bas" in f else "monter")
        if recent in ("coller", "couper", "effacer", "effacer_mot", "supprimer", "entree", "tabulation", "espace") and \
                re.fullmatch(r"\W*(?:jarvis\W*)?annule(?: ca)?[\s.!]*", f):
            return _geste("annuler")
    for action, valeur, rule in REGLES:
        m = rule.match(f)
        if not m:
            continue
        d = m.groupdict()
        n = number(d.get("n") or d.get("n2") or "") if (d.get("n") or d.get("n2")) else None
        if n is not None and not 1 <= n <= 50:
            return None
        if action in ("zoom_plus", "zoom_moins") and re.search(r"agrandi|grossi|reduis|rapetisse", f) and _projet_ouvert(config):
            return None                                         # « agrandis le texte » : celui du projet en cours
        if "{o}" in valeur:
            valeur = str(ORDINAUX[d["o"]])
        elif "{n}" in valeur:
            valeur = valeur.format(n=n) if n is not None else ""
        return _geste(action, valeur)
    if re.fullmatch(r"\W*(?:jarvis\W*)?(?:reviens|retourne|retour)(?: en)? arriere[\s.!]*", f) and _navigue(config):
        return _geste("page_precedente")
    return _noms(orig, f)


def _enchaine(g) -> bool:
    """Rien d'autre demandé depuis ce geste : « annule ça » après un minuteur ne doit pas faire Ctrl+Z dans Word."""
    from .tools.registry import runtime
    return runtime.demande - g.dernier.get("demande", 0) <= 1


def _projet_ouvert(config: dict) -> bool:
    try:
        from . import projets
        return projets.current(config, alive=True) is not None
    except Exception:
        return False


def _navigue(config: dict) -> bool:
    """« reviens en arrière » : la page d'avant si un navigateur est devant et qu'aucun projet n'est ouvert."""
    if bureau.ecran is None:
        return False
    try:
        from . import projets
        w = bureau.cible()
        return bool(w and w.exe in bureau.NAVIGATEURS) and projets.current(config, alive=True) is None
    except Exception:
        return False


def _noms(orig: str, f: str) -> Order | None:
    """Les ordres qui citent une fenêtre, un bouton ou un texte."""
    def dit(m, *noms) -> str:
        for k in noms:
            if m.groupdict().get(k):
                return orig[m.start(k):m.end(k)].strip(" .!?,")
        return ""
    if FERME_VIDEO.match(f):                                    # « ferme la vidéo » : le lecteur, pas le dossier Vidéos
        x = next((w for w in bureau.ouvertes() if w.exe in LECTEURS), None) if bureau.ecran is not None else None
        return _geste("fermer_fenetre", bureau.nom(x)) if x else None
    m = FORCE.match(f)
    if m:
        nom = re.sub(r"^(?:le |la |l'|les |l |de |du )", "", dit(m, "x", "x2", "x3"), flags=re.I)
        if (m.group("x3") or (m.group("x2") and fold(nom) not in ("fenetre", "cette fenetre", "ca"))) and not _ouverte(nom):
            return None                                         # « arrête la voiture de force »
        if not nom or fold(nom) in ("fenetre", "cette fenetre", "ca"):
            from .tools import system
            nom = system._refus["nom"] if time.time() - system._refus["t"] < 180 else ""
        return Order("fermer", "fermer_application", {"nom": nom, "force": True}, "", verbatim=True) if nom else None
    m = COTE_A_COTE.match(f)
    if m:
        x, y = dit(m, "x"), dit(m, "y")
        if not x:
            return _geste("cote_a_cote")
        return _geste("cote_a_cote", f"{x} | {y}") if _ouverte(x) and _ouverte(y) else None
    m = COTE.match(f)
    if m:
        x, y = dit(m, "x"), dit(m, "y")
        if y:
            if m.group("c") == m.group("d") or not (_ouverte(x) and _ouverte(y)):
                return None
            return _geste("cote_a_cote", f"{x} | {y}" if m.group("c") == "gauche" else f"{y} | {x}")
        return _geste(m.group("c"), x) if _ouverte(x) else None
    m = TAILLE.match(f)
    if m:
        x = dit(m, "x")
        return _geste("agrandir" if m.group("v") in ("agrandis", "maximise") else "reduire", x) if _ouverte(x) else None
    m = RECHERCHE.match(f)
    if m:
        x = re.sub(r"^(?:le mot|les mots|le texte|l'expression)\s+", "", dit(m, "x", "x2"), flags=re.I).strip("«»\" ")
        return _geste("rechercher", x) if x and len(x.split()) <= 8 and not SUITE.search(fold(x)) else None
    m = CLIC_NOM.match(f)
    if m:
        x = dit(m, "x")
        fx = fold(x)
        if PAS_NOM.match(fx) or SUITE.search(fx) or len(fx.split()) > 7:
            return None
        if re.match(r"\W*(?:(?:dis |hey |ok )?jarvis\W+)?(?:active|coche|decoche)", f) and not re.match(r"(?:la |le |l')?(?:case|option|bouton)", fx):
            return None                                         # « active le mode sombre » : pas un clic
        o = re.search(r" dans ([^ ]+(?: [^ ]+)?)$", x)
        if o and _ouverte(o.group(1)):                          # « … dans Word » : seulement si Word est devant
            w, v = bureau.cible(), bureau.chercher(o.group(1), sur=True)
            if w is None or v is None or w.hwnd != v.hwnd:
                return None
            x = x[:o.start()]
        return Order("cliquer", "cliquer", {"nom": x}, "", verbatim=True)
    m = TAPE.match(f)
    if m:
        o = _taper(orig[m.start("x"):m.end("x")], ici=bool(re.search(r"\b(?:le texte|les? mots?)\s*$|:\s*$", f[:m.start("x")])))
        return o if o is not None and o.args.get("entree") else None    # sans Entrée : dictee_voix a déjà tranché, avant nous
    m = ALLER.match(f)
    if m and not SUITE.search(f):
        x = dit(m, "x")
        if re.match(r"\W*(?:jarvis\W*)?(?:affiche|montre)", f) and re.match(r"(?:le |la |les |l'|mes |mon |ma |un |une |des )", fold(x)):
            return None                                         # « montre-moi mes documents » : la carte du PC
        return _geste("aller_a", x) if _ouverte(x) else None
    return None


def _taper(x: str, ici: bool) -> Order | None:
    """« tape bonjour Paul » : mot à mot, là où est le curseur. « tape un résumé de… » : au cerveau."""
    x = x.strip()
    x = re.sub(r"\s*,?\s*(?:s'il te pla[iî]t|stp|svp)\s*[.!]*$", "", x, flags=re.I)
    entree = False
    m = re.search(r"\s*,?\s+(?:et |puis )?(?:appuie sur |fais |tape )?(?:entr[ée]e|valide)\s*[.!]*$", x, re.I)
    if m and m.start() > 0:
        x, entree = x[:m.start()], True
    x = re.sub(r"(?<!\.)\.$", "", x).strip()                    # le point final est de la transcription
    if len(x) > 1 and x[0] in "«\"“" and x[-1] in "»\"”":
        x = x[1:-1].strip()
    fx = fold(x)
    if not x or (not ici and PAS_TAPE.match(fx)) or SUITE.search(fx):
        return None
    return Order("taper", "taper_texte", {"texte": x, **({"entree": True} if entree else {})}, "", verbatim=True)
