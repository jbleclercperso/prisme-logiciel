"""Ordres directs des outils composés (0.45, tools/composes.py et tools/mail.py) : la phrase suffit, sans modèle.

« Déplace les PDF de plus de 5 Mo de mes téléchargements dans Documents Archives », « ouvre ma dernière capture avec
Paint », « lance la vidéo des vacances à partir de la seconde 14, zoom x2 », « réponds à Sophie que je suis d'accord »,
« total TTC de 128,40, 76,15 et 310 avec 20 % de TVA dans factures.txt », « fais-moi le point ». Chaque ordre doit être
reconnu en ENTIER ; au moindre mot en trop, None : le cerveau s'en charge, avec les mêmes outils. Appelé par direct.match
avec (phrase, phrase repliée de même longueur, configuration)."""
from __future__ import annotations

import re
import time

from .direct import NUM, Order, full, number, v

# --------------------------------------------------------------------------- vocabulaire
TYPE = (r"(?:fichiers? )?(?:pdfs?|images?|photos?|captures?(?: d'ecran)?|videos?|musiques?|documents? word|documents?|"
        r"fichiers? (?:excel|word|texte|zip)|archives?|zips?|programmes?|installateurs?|fichiers?|[a-z0-9]{3,4}(?<=mp3|mp4|jpg|png|txt|zip|exe|mkv))")
LIEU = (r"(?:telechargements?|bureau|documents?|images|photos|videos|musiques?)")
POSS = r"(?:(?:mon|ma|mes|le|la|les|l'|du|des|de|ce) ?)*(?:dossier |repertoire )?(?:des |de |du |d')?"
SOURCE = rf"(?:dans|de|du|des|sur|depuis) {POSS}(?P<src>{LIEU})"
MIN = rf"(?:de |d'|qui (?:font|pesent) )?plus (?:de |d'|grands? que |gros(?:ses)? que |lourds? que )?(?P<min>{NUM}(?:,\d+)?) ?(?P<umin>mo|mega(?:octets?|s)?|go|giga(?:octets?|s)?|ko)"
MAX = rf"(?:de |d'|qui (?:font|pesent) )?moins (?:de |d')?(?P<max>{NUM}(?:,\d+)?) ?(?P<umax>mo|mega(?:octets?|s)?|go|giga(?:octets?|s)?|ko)"
AGE = rf"(?:qui ont |de |d'|vieux de |ages de )?plus (?:de |d'|vieux que |vieilles que )?(?P<age>{NUM}) (?P<uage>jours?|semaines?|mois|ans?)"
CRITERE = rf"(?: (?:{MIN}|{MAX}|{AGE}))"
TOTAL = (r"(?:,? (?:et|puis) (?:dis|donne|annonce)(?: moi)? (?:combien (?:de place )?(?:ca|cela) (?:fait|prend|represente)|"
         r"(?:la taille|le poids) (?:totale?|que ca fait))(?: au total| en tout)?)?")
VERS = r"(?:dans|vers|sur) (?P<dest>(?:(?!\bet\b|,|\bdans\b).){2,60}?)"

DEPLACE = v("deplace", "mets", "range", "bouge", "transfere")
COPIE = v("copie")
QUOI = r"(?:tous |toutes )?(?:les |mes |des )?"
TRI = [
    # « déplace les PDF de plus de 5 Mo de mes téléchargements dans Documents Archives »
    full(rf"(?P<verbe>{DEPLACE}|{COPIE}) {QUOI}(?P<types>{TYPE}){CRITERE}? {SOURCE}{CRITERE.replace('min', 'min2').replace('max', 'max2').replace('age', 'age2')}? {VERS}{TOTAL}"),
    # « dans mes téléchargements, trouve les PDF de plus de 5 Mo, déplace-les dans Documents\Archives et dis-moi… »
    full(rf"{SOURCE},? (?:trouve|cherche|prends|repere)(?: moi)? {QUOI}(?P<types>{TYPE}){CRITERE}?,? (?:et |puis )?"
         rf"(?P<verbe>deplace|mets|range|copie)[ -]les {VERS}{TOTAL}"),
]
RANGE = full(rf"{v('range', 'trie')}(?: moi)? {POSS}(?P<src>telechargements?|bureau|images|photos|videos|documents?)"
             r"(?: par (?P<par>types?|dates?|mois))?")
COMBIEN = full(rf"(?:combien (?:j'ai|ai je|est ce que j'ai|y a t il|il y a|d'|de )?(?: ?de |d'| )?(?P<types>{TYPE}){CRITERE}?"
               rf"(?: est ce que j'ai| j'ai| y a t il| il y a| ai je)? {SOURCE})")

RECENT = {"capture d'ecran": "capture", "capture": "capture", "screenshot": "capture", "telechargement": "telechargement",
          "fichier telecharge": "telechargement", "photo": "photo", "image": "photo", "video": "video", "pdf": "pdf",
          "document word": "word", "fichier excel": "excel", "document": "document"}
DERNIER = full(rf"(?P<verbe>{v('ouvre', 'montre', 'affiche', 'lance')}|ou (?:est|se trouve))(?: moi)? (?:ma |mon |la |le )?"
               rf"(?:toute )?derni(?:er|ere) (?P<quoi>{'|'.join(sorted(RECENT, key=len, reverse=True))})(?: d'ecran)?"
               r"(?: (?P<exp>dans l'explorateur))?(?: (?:avec|dans|sur) (?P<avec>paint|vlc|photoshop|word|excel|chrome|edge|gimp|photos))?")

# « à partir de la seconde 14 », « à 1 minute 30 », « à la minute 3 »
_T = rf"(?:(?:la )?(?:seconde|minute) {NUM}|{NUM} ?(?:heures?|h|minutes?|min|mn|secondes?|sec|s)(?: ?(?:et )?{NUM}(?: ?(?:minutes?|min|secondes?|sec|s))?)?|\d+:\d\d)"
OPTION = (rf"(?:,? (?:et )?(?:(?:avec|sur|dans) (?P<avec>vlc)|(?:en commencant )?(?:a partir de |a |depuis )(?:la )?(?P<debut>{_T})|"
          rf"(?:avec )?(?:un |le )?zoom(?: de| a)? (?:x ?|par |fois )?(?P<zoom>\d(?:,\d+)?|\d{{3}} ?%|deux|trois)(?: ?x| fois)?|"
          r"(?:zoomee?|agrandie?) (?:x ?|par |fois )?(?P<zoom2>deux|trois|\d)(?: ?x| fois)?|(?P<plein>en plein ecran)))")
MEDIA = re.compile(rf"^\W*(?:jarvis\W*)?(?:{v('lance', 'ouvre', 'mets', 'joue', 'lis', 'demarre')})(?: moi)? "
                   r"(?P<quoi>(?:la |ma |le |mon )(?:video|film)(?: (?:de |des |du |d'))?(?P<nom>[^,]{2,60}?))"
                   r"(?: qui (?:est|se trouve) dans (?:mes videos|mon dossier videos)| (?:dans|de) mes videos)?"
                   rf"(?P<opts>(?:{re.sub(r'[?]P<[a-z0-9]+>', '?:', OPTION)})*)(?: s'il te plait| stp)?[\s.!]*$")
MUSIQUE = full(r"(?:mets|joue|lance|lis)(?: moi)? (?P<quoi>(?:la musique|la chanson|le morceau|l'album) (?P<nom>[^,]{2,60}?))(?: (?P<pc>du pc|de mon pc|de mes musiques))?")

QUI = r"(?P<qui>(?:ma |mon )?[^\W\d_][\w'.@+-]*(?: (?!(?:pour|que|de|en|a|et|qui|dans|sur|par)\b)[^\W\d_][\w'.@+-]*){0,2}?)"      # « Paul pour dire » n'est pas un nom
DIRE = r"(?P<msg>(?:que |qu'|pour (?:lui |leur )?(?:dire |demander |confirmer |proposer |annoncer |rappeler |souhaiter )).{3,})"
MAIL = r"(?:un |une |le )?(?:mail|e mail|email|courriel)"
ECRIRE = re.compile(rf"^\W*(?:jarvis\W*)?(?:tu peux |peux tu )?(?:{v('ecris', 'envoie', 'redige', 'prepare')})(?:-| )?(?:moi )?{MAIL} a {QUI},? {DIRE}$")
ECRIRE_A = re.compile(rf"^\W*(?:jarvis\W*)?(?:tu peux |peux tu )?(?:{v('ecris')}) a {QUI} (?P<msg>(?:que |qu'|pour (?:lui |leur )?(?:dire|demander|confirmer|proposer) ).{{3,}})$")
REPONDRE = re.compile(rf"^\W*(?:jarvis\W*)?(?:tu peux |peux tu )?(?:reponds|repondre) (?:(?:au|a son) (?:dernier )?(?:mail|e mail|email|message) de |a ){QUI},? {DIRE}$")
REPONDRE_DERNIER = re.compile(rf"^\W*(?:jarvis\W*)?(?:reponds|repondre) (?:au dernier (?:mail|e mail|email)|a ce mail),? {DIRE}$")
PAS_UNE_PERSONNE = re.compile(r"^(?:ta|ton|tes|sa|son|ses|notre|votre|leur|la|le|les|l'|un|une|cette|ce|cet|ma question|mon (?:mail|message)|tout|tous|toutes|moi|quoi|ca|cela|qui|"
                              r"quelqu'un|personne|voix|quelle)\b(?! ?@)")

JOURNEE = full(r"(?:fais|donne)(?: moi)? (?:le|un) (?:petit )?point(?: (?:de|sur) (?:ma |la )?journee| du matin| de la journee)?|"
               r"(?:c'est quoi|quelle est|dis moi|raconte moi|prepare(?: moi)?|resume(?: moi)?|montre moi|donne moi)? ?ma journee|"
               r"(?:qu'est ce qui|quoi qui) m'attend (?:aujourd'hui|ce matin)|a quoi ressemble ma journee|"
               r"(?:quel est |c'est quoi |donne moi )?(?:le|mon) programme (?:du jour|de la journee|de ma journee)|mon briefing")
DEMAIN = full(r"(?:fais|donne)(?: moi)? (?:le|un) point (?:pour|sur|de) (?:la journee de )?demain|(?:c'est quoi |a quoi ressemble )?ma journee de demain|"
              r"qu'est ce qui m'attend demain")

VIDE = full(rf"{v('cree', 'ouvre', 'fais', 'prepare', 'commence')}(?: moi)? un (?:nouveau )?(?P<type>(?:document|fichier) (?:word|excel|texte)|"
            r"document (?:pdf|vierge)|classeur excel|tableur(?: excel)?)(?: vide| vierge)?"
            r"(?: (?:appele|nomme|intitule|qui s'appelle) (?P<titre>[^,.]{2,60}?))?(?: sur (?P<bureau>le bureau|mon bureau))?")

# calcul de factures : montants, taux, et au besoin le fichier
FACTURE = re.compile(r"\b(?:t\.?t\.?c|h\.?t|tva|factures?|hors taxes?)\b")
TAUX = re.compile(r"(?:\b(?:avec|et|plus|a|de|une?|tva) )*(\d{1,2}(?:[.,]\d)?) ?(?:%|pour ?cents?)(?: de (?:tva|taxes?))?")
FICHIER = re.compile(r"(?:,? ?(?:et |puis )?(?:(?:ecris|note|mets|enregistre|sauvegarde)(?:[ -](?:le|la|les|moi))?(?: (?:le (?:resultat|total)|tout|ca))? )?"
                     r"(?:dans|sous) (?:le fichier |un fichier )?(?P<nom>[\w-]+\.(?:txt|xlsx|csv|md))"
                     r"(?: (?:sur|dans) (?:mon |le |mes |les )?(?P<lieu>bureau|documents))?)")
MOTS_CALCUL = set("j'ai ai trois deux quatre cinq six une un des mes les la le de du d et avec facture factures ces hors taxe taxes ht ttc "
                  "tva total totaux calcule calculer fais faire additionne addition somme donne moi dis combien ca fait font en euros "
                  "euro montant montants pour jarvis est quel c'est sur ajoute plus toutes taxes comprises resultat s'il te plait stp "
                  "peux tu au".split())


# --------------------------------------------------------------------------- outils de lecture
def _mega(n: str, unite: str) -> float | None:
    n = n.replace(",", ".")
    try:
        x = float(n)
    except ValueError:
        x = number(n)
    if x is None:
        return None
    return x * 1024 if unite.startswith("g") else round(x / 1024, 3) if unite.startswith("k") else x


def _criteres(g: dict) -> dict | None:
    """Taille et âge lus dans la phrase ; None si un nombre reste incompris."""
    out: dict = {}
    for suff in ("", "2"):
        if g.get("min" + suff):
            out["taille_min_mo"] = _mega(g["min" + suff], g["umin" + suff])
        if g.get("max" + suff):
            out["taille_max_mo"] = _mega(g["max" + suff], g["umax" + suff])
        if g.get("age" + suff):
            n, u = number(g["age" + suff]), g["uage" + suff]
            out["plus_vieux_que_jours"] = None if n is None else n * (7 if u.startswith("s") else 30 if u == "mois" else 365 if u.startswith("a") else 1)
    return None if any(x is None for x in out.values()) else out


def _type(t: str) -> str:
    t = re.sub(r" d'ecran$", "", re.sub(r"^fichiers? (?=\w)", "", t))
    return "" if re.fullmatch(r"fichiers?", t) else t


def _coupe(orig: str, m: re.Match, nom: str) -> str:
    return orig[m.start(nom):m.end(nom)].strip(" .!?,") if m.groupdict().get(nom) else ""


# une destination qui contient un de ces mots porte une autre consigne (« … puis ouvre-le », « … sauf le premier »)
SUITE = re.compile(r"\b(?:puis|ensuite|apres|avant|sauf|sans|par|pour|si|mais|quand|qui|que|en|ouvre|montre|supprime|vide|envoie|"
                   r"renomme|compresse|dis|avec|comme)\b")


def _dossier_sur(dest: str, f: str) -> bool:
    """Est-ce bien un dossier (« Documents Archives », « le dossier photos », un dossier existant) ? « sur la télé »,
    « dans l'ordre » : non, la phrase va au cerveau."""
    if SUITE.search(f):
        from .tools import composes
        try:
            return composes._dossier(dest).is_dir()         # « Photos pour maman » : seulement s'il existe déjà
        except Exception:
            return False
    if re.match(rf"(?:(?:mes |mon |le |les |la |l')?{LIEU}\b|(?:un |le |mon )?(?:nouveau )?dossier )", f) or re.search(r"[\\/]", dest):
        return True
    from .tools import composes
    if re.fullmatch(r"(?:les |mes )?archives?", f):
        return True
    try:
        return composes._dossier(dest).is_dir()
    except Exception:
        return False


def _tri(orig: str, f: str) -> Order | None:
    for rule in TRI:
        m = rule.match(f)
        if not m:
            continue
        g, crit = m.groupdict(), _criteres(m.groupdict())
        dest = _coupe(orig, m, "dest")
        if crit is None or not _dossier_sur(dest, m["dest"]):
            return None
        args = {"dossier": m["src"], "action": "copier" if g["verbe"].startswith("copi") else "deplacer", "types": _type(m["types"]),
                "destination": dest, **crit}
        return Order("tri", "trier_fichiers", {k: x for k, x in args.items() if x != ""}, dire=True)
    m = RANGE.match(f)
    if m:
        # des photos rangées « par type » finiraient toutes dans Images\Images : par mois, sauf s'il précise
        par = "date" if re.match(r"date|mois", m["par"] or "") or not m["par"] and re.match(r"image|photo|video", m["src"]) \
            else "type"
        ou = "ton Bureau" if m["src"] == "bureau" else "ton dossier " + _coupe(orig, m, "src").capitalize()
        return Order("tri", "trier_fichiers", {"dossier": m["src"], "action": "deplacer", "par": par}, dire=True,
                     confirmer="" if m["src"].startswith("telecharg") else      # le Bureau change de tête : on demande
                     f"Je range tous les fichiers de {ou} dans des dossiers par {'mois' if par == 'date' else 'type'}, d'accord ?")
    m = COMBIEN.match(f)
    if m and (_type(m["types"]) or "fichier" in m["types"]):
        crit = _criteres(m.groupdict())
        if crit is not None:
            return Order("tri", "trier_fichiers", {"dossier": m["src"], "action": "lister", "types": _type(m["types"]), **crit}, dire=True)
    return None


def _recent(orig: str, f: str) -> Order | None:
    m = DERNIER.match(f)
    if not m:
        return None
    genre = RECENT[m["quoi"]]
    if genre in ("photo", "video") and m["quoi"] != "photo" and not re.search(r"\bma derniere\b", f):
        return None                                         # « la dernière image » : peut-être celle que Jarvis vient de créer
    action = "chemin" if m["verbe"].startswith("ou ") else "montrer" if m["exp"] else "ouvrir"
    args = {"type": genre, "action": action}
    if m["avec"]:
        args["avec"] = _coupe(orig, m, "avec")
    return Order("recent", "fichier_recent", args, dire=True)


_vus: dict = {}                     # titre → (instant, trouvé) : match() est rappelé plusieurs fois par phrase


def _sur_le_pc(titre: str) -> bool:
    """Une vidéo ou musique du PC porte-t-elle ce nom ? Coup d'œil court ; dans le doute, le cerveau décide."""
    t, ok = _vus.get(titre, (0.0, False))
    if time.time() - t > 30:
        from .tools import composes
        try:
            p = composes.trouver_media(titre, 0.3)[0]
            noms = composes._mots(p.stem) if p is not None else []
            # chaque mot dit est dans le nom : « … en boucle », « … sur l'écran de gauche » disent autre chose
            ok = p is not None and all(any(composes._proche(w, x) for x in noms) for w in composes._mots(titre))
        except Exception:
            ok = False
        if len(_vus) > 30:
            _vus.clear()
        _vus[titre] = (time.time(), ok)
    return ok


def _media(orig: str, f: str) -> Order | None:
    m = MEDIA.match(f)
    if m:
        # le titre s'arrête à la première option dite (« … de mes vacances avec VLC à partir de… »)
        args: dict = {"titre": _coupe(orig, m, "quoi")}
        for o in re.finditer(OPTION, m["opts"] or ""):
            if o["avec"]:
                args["avec"] = "VLC"
            if o["debut"]:
                args["debut"] = o["debut"]
            if o["zoom"] or o["zoom2"]:
                args["zoom"] = o["zoom"] or o["zoom2"]
            if o["plein"]:
                args["plein_ecran"] = True
        if re.fullmatch(r"\W*(?:suivante?|precedente?|actuelle?|en cours|d'avant|d'apres)\W*", m["nom"]):
            return None                                     # celle qui est à l'écran, pas un fichier de ce nom
        if re.search(r"\b(?:a partir|seconde|zoom|plein ecran|en pause|en boucle|volume)\b", m["nom"]):
            return None                                     # une option restée dans le titre serait perdue en silence
        if re.search(r"\b(?:youtube|netflix|internet|studio|spotify|disney|prime|tele|generee?)\b", m["nom"]):
            return None
        if len(args) == 1 and not _sur_le_pc(args["titre"]):
            return None
        return Order("lire_media", "lire_media", args, dire=True)
    m = MUSIQUE.match(f)
    if m and not re.search(r"\b(?:youtube|spotify|deezer|plus fort|moins fort|pause)\b", f):
        titre = _coupe(orig, m, "quoi")
        if m["pc"] or _sur_le_pc(titre):
            return Order("lire_media", "lire_media", {"titre": titre}, dire=True)
    return None


OUI_MAIL = re.compile(r"\W*(?:jarvis\W*)?(?:oui|ouais|vas y)(?:\W+(?:oui|vas y|c'est bon|parfait|merci))*\W*")


def _rappel_attend() -> bool:
    from . import engagements
    return engagements.en_attente() is not None


def suite_brouillon(orig: str, f: str) -> Order | None:
    """La suite d'un brouillon montré il y a peu : envoyer, annuler, changer. None : la phrase vise autre chose."""
    from .tools import mail
    b = mail.brouillon_en_attente()
    if b is None:
        return None
    if mail.envoie_dit(orig) or mail.brouillon_frais() and OUI_MAIL.fullmatch(f) and not _rappel_attend():     # « oui » : remontré, pas envoyé
        return Order("mail", "suite_mail", {"action": "envoyer"}, dire=True)
    # « annule », « plus court » tout court après une autre demande (un minuteur, une question) visent celle-là, pas le mail
    vise = re.search(r"\b(?:mail|brouillon|message|envoie)\b", f) or (mail.brouillon_frais() and not _agi_depuis(b))
    if vise and re.fullmatch(r"\W*(?:jarvis\W*)?(?:non\W+)?(?:(?:annule|abandonne|oublie|jette|laisse tomber)(?: (?:ca|tout|tout ca|(?:le |ce |ton )?(?:mail|brouillon|message)))?|"
                             r"ne l'envoie pas|n'envoie (?:pas|rien)(?: (?:le|ce) mail)?)\W*", f):
        return Order("mail", "suite_mail", {"action": "annuler"}, dire=True)
    if vise and CHANGE_MAIL.match(f) and not AUTRE_CHOSE.search(f):
        return Order("mail", "suite_mail", {"action": "changer", "consigne": orig}, dire=True)
    return None


def _mail(orig: str, f: str) -> Order | None:
    o = suite_brouillon(orig, f)
    if o is not None:
        return o
    m = REPONDRE_DERNIER.match(f)
    if m:                                                   # « réponds au dernier mail que… »
        return Order("mail", "ecrire_mail", {"a_qui": "", "message": _coupe(orig, m, "msg"), "repondre": True}, dire=True)
    for rule, rep in ((ECRIRE, False), (REPONDRE, True), (ECRIRE_A, False)):
        m = rule.match(f)
        if m and not PAS_UNE_PERSONNE.match(m["qui"]):
            return Order("mail", "ecrire_mail", {"a_qui": _coupe(orig, m, "qui"), "message": _coupe(orig, m, "msg"),
                                                 "repondre": rep}, dire=True)
    return None


def _agi_depuis(b: dict) -> bool:
    from .tools import annulation
    return any(r["quand"] > b["t"] and not r.get("annule") for r in annulation._records[-20:])


# « change l'heure de mon rendez-vous », « ajoute qu'il faut du pain à ma liste » : pas le mail, même s'il attend encore
AUTRE_CHOSE = re.compile(r"\b(?:rendez vous|rdv|agenda|calendrier|rappels?|alarme|minuteur|reveil|ma liste|la liste|mes taches|"
                         r"fichier|dossier|document|fond d'ecran|a ma |a mon )\b")
# corrections d'un brouillon : seulement si un mail attend, et jamais « change de musique » ou « mets le volume »
CHANGE_MAIL = re.compile(r"^\W*(?:jarvis\W*)?(?:non\W+)?(?:"
                         r"(?:change|modifie|corrige|enleve|retire|remplace)(?: le| la| les| l'| ton)? ?(?:mail|message|texte|brouillon|ton|fin|debut|formule|"
                         r"date|heure|objet|sujet|phrase|signature|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|\d+ ?h|bonjour|dernier|derniere|"
                         r"premier|premiere)\b.*|"
                         r"(?:dis|mets|ecris)(?:[ -]lui)? plutot .+|(?:ajoute|rajoute|precise)(?:[ -]lui)? (?:que|qu') ?.+|dis[ -]lui (?:aussi |plutot )?(?:que|qu').+|"
                         r"(?:fais |fais le |mets le )?plus (?:court|long|poli|simple|amical|formel|chaleureux|direct)|(?:tutoie|vouvoie)[ -](?:le|la|les))\W*$")


def _factures(orig: str, f: str) -> Order | None:
    if not FACTURE.search(f) or not re.search(r"\d", f) or not re.search(r"\b(?:total|additionne|calcule|somme|combien|ca fait)\b", f):
        return None
    from .tools import composes
    reste = f.replace("(", " ").replace(")", " ")
    args: dict = {}
    m = FICHIER.search(reste)
    if m:
        args["fichier"] = f"{m['lieu'] or 'bureau'}/{orig[m.start('nom'):m.end('nom')]}"
        reste = reste[:m.start()] + " " + reste[m.end():]
    taux = TAUX.findall(reste)
    if len(taux) > 1:
        return None
    if taux:
        args["tva"] = float(taux[0].replace(",", "."))
        reste = TAUX.sub(" ", reste)
    annonces = [number(x) for x in re.findall(rf"\b({NUM}) (?:factures?|montants?)\b", reste)]
    reste = re.sub(r"\b\d+ (?:factures?|montants?)\b", " ", reste)
    if re.search(r"(?<![\d ,.])\s*\d{3}(?: \d{3})+(?!\d)|\d ?[x*/+-] ?\d|\b(?:19|20)\d\d\b(?! ?(?:€|euros?))(?![,.]\d)", reste):
        return None                                         # « 120 300 » : un ou deux montants ? « factures de 2026 » : une année
    try:
        vals = composes.lire_montants(reste)
    except composes.Refus:
        return None
    if annonces and sum(x or 0 for x in annonces) != len(vals):
        return None                                         # « trois factures de 50 euros » : 150, pas 50
    if len(vals) == 1 and not taux:
        return None                                         # rien à additionner
    if len(vals) < 1 or (not taux and re.search(r"\b(?:tva|ttc)\b", f)):
        return None                                         # « combien ça fait TTC » sans taux : au cerveau de demander
    mots = re.sub(r"[^a-z' ]", " ", re.sub(r"euros?|€", " ", reste)).split()
    if any(w not in MOTS_CALCUL for w in mots):             # un mot inconnu : la demande dit autre chose
        return None
    if taux and re.search(r"(?:factures?|montants?|euros?|€)(?: (?:sont |en )?)ttc\b", f):       # « 120 € TTC, combien HT »
        args["montants_en"] = "TTC"
    args["montants"] = " ; ".join(f"{x:.2f}".replace(".", ",") for x in vals)
    return Order("factures", "calculer_et_noter", args, dire=True)


def _document(orig: str, f: str) -> Order | None:
    m = VIDE.match(f)
    if not m or (re.search(r"\bouvr(?:e|ir)\b", f) and not re.search(r"\b(?:nouveau|vierge|vide)\b", f)):
        return None                                         # « ouvre un fichier texte » : lequel ? pas un nouveau
    t = next((x for x in ("word", "pdf", "excel", "texte") if x in m["type"]), "excel" if "tableur" in m["type"] else "word")
    args = {"type": t, "titre": _coupe(orig, m, "titre") or "Nouveau document"}
    if m["bureau"]:
        args["dossier"] = "bureau"
    return Order("document", "creer_document", args, dire=True)


def match(orig: str, f: str, config: dict) -> Order | None:
    """L'ordre composé reconnu dans cette phrase, ou None."""
    o = _mail(orig, f)
    if o is not None:
        return o
    if JOURNEE.match(f):
        return Order("journee", "preparer_journee", {}, dire=True)
    if DEMAIN.match(f):
        return Order("journee", "preparer_journee", {"quand": "demain"}, dire=True)
    for fn in (_recent, _tri, _media, _factures, _document):
        o = fn(orig, f)
        if o is not None:
            return o
    return None
