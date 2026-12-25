"""Ce qui ne doit jamais arriver (0.45) : dernier contrôle avant chaque outil, quel que soit le chemin (modèle, procédure,
Hermes, travail long). Trois règles, jugées sur la phrase de JB (runtime.phrase), jamais sur ce que dit le modèle :
1. ce qui ne se rattrape pas (commande qui efface, éteint ou arrête, désinstallation, envoi à une API) demande son oui ;
2. après la lecture d'un mail, d'une page, d'un fichier ou de l'écran, une action sensible qu'il n'a pas demandée est
   soumise à son oui : un texte lu peut contenir un faux ordre ;
3. ni secret ni contenu privé ne part dans une recherche ou une adresse Internet.
Les ordres directs (sa phrase, sans modèle) ne passent que par la règle 1."""
from __future__ import annotations

import re
from collections import deque

from .gardes import lit_powershell, plat

FENETRE = 2                             # la demande où le texte est lu, et les deux suivantes (il reste dans la conversation)
_lu = {"demande": -99}                  # dernière demande où un texte venu d'ailleurs a été lu
_prives: deque = deque(maxlen=12)       # (demande, mots) de ce qui a été lu chez lui : mails, fichiers, écran, mémoire
_vus: deque = deque(maxlen=40)          # valeurs secrètes déjà masquées : masquées aussi dans la réponse qui les répète

WEB = {"repondre_web", "chercher_web", "lire_page_web", "lire_resultat", "titres_du_jour", "navigateur", "verifier_workflow"}
PRIVE = {"lire_emails", "emails_a_traiter", "mails_suivis", "lire_fichier", "resumer_fichier", "chercher_index", "voir_ecran",
         "capture_ecran", "interface", "presse_papiers", "se_souvenir", "contacts", "agenda", "historique", "fichier_recent",
         "api_externe", "preparer_journee", "chercher_memoire", "lire_memoire"}
A_LUI = {"se_souvenir", "contacts", "agenda", "historique", "chercher_memoire", "lire_memoire"}      # ses mots à lui : privés, sans piège
_LIT = {"interface": ("carte", "lire"), "presse_papiers": ("lire",), "contacts": ("chercher", "lister"), "agenda": ("lister",),
        "fichier_recent": ("lire", "resumer")}      # ces outils-là ne lisent qu'avec ces actions


def _demande() -> int:
    from .tools.registry import runtime
    return int(getattr(runtime, "demande", 0) or 0)


def dite() -> str:
    """Ce que JB vient de dire, et rien d'autre : le bilan du soir (un journal entier) ne vaut pas sa parole."""
    from .tools.registry import runtime
    phrase = str(getattr(runtime, "phrase", "") or "")
    return "" if phrase.startswith("[") else phrase


def _bilan() -> bool:
    from .tools.registry import runtime
    return runtime.suivi is not None and str(getattr(runtime, "phrase", "") or "").startswith("[Bilan")


def _phrase() -> str:
    return plat(dite())


def _mots(texte) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:[@._+-][a-z0-9]+)*", plat(texte))


# --------------------------------------------------------------------------- ce qui vient d'être lu
def noter_lecture(nom: str, texte: str, etranger: bool = True) -> None:
    """Un texte vient d'entrer dans la conversation. etranger : écrit par quelqu'un d'autre, donc jamais un ordre."""
    if etranger:
        _lu["demande"] = _demande()
    if nom not in WEB:
        _prives.append((_demande(), _mots(str(texte)[:20000])))


def apres(nom: str, args: dict, texte: str) -> None:
    """Appelé après chaque outil réussi."""
    if (nom in WEB or nom in PRIVE) and (nom not in _LIT or (args or {}).get("action") in _LIT[nom]):
        noter_lecture(nom, texte, nom not in A_LUI)


def contamine() -> bool:
    from .tools.registry import runtime
    if runtime.suivi is None:           # hors d'une demande (clic dans la fenêtre, tâche de fond écrite par nous) : pas le modèle
        return False
    return 0 <= _demande() - _lu["demande"] <= FENETRE


# --------------------------------------------------------------------------- 1. ce qui ne se rattrape pas
_CMD = r"(?:^|[;|&{}(\n]|(?:/c|-c|-command)\s+[\"']?)\s*(?:&\s*)?"
COMMANDES = [
    (re.compile(r"\bshutdown\b(?!.*\s/a\b)|\b(?:stop|restart)-computer\b|\blogoff\b|setsuspendstate|\bsuspend-computer\b|\bwininit\b"),
     "qui éteint, redémarre ou ferme la session"),
    (re.compile(_CMD + r"(?:ri|rm|del|erase|rd|rmdir)\b|\bremove-\w+|\bclear-(?:recyclebin|content|item|disk|eventlog)\b|"
                r"(?:\.|::)delete\w*\(|\breg(?:\.exe)? delete\b|\bcipher /w|\bvssadmin\b|\bsdelete\b|\brobocopy\b.*/(?:mir|purge|move?)\b|\bformat(?:\.com)? [a-z]:"),
     "qui supprime pour de bon, sans corbeille"),
    (re.compile(r"\buninstall\b|\buninstall-\w+|\bremove-appx\w*|\bmsiexec\b.*/(?:x|uninstall)"), "qui désinstalle un logiciel"),
    (re.compile(r"\bstop-(?:process|service)\b|\btaskkill\b|" + _CMD + r"(?:kill|spps|spsv)\b|\.kill\(|\bsc(?:\.exe)? (?:stop|delete)\b"),
     "qui arrête un programme de force"),
    (re.compile(r"\bsend-mailmessage\b|smtpclient|-method\W+(?:post|put|patch|delete)\b|\bcurl(?:\.exe)?\b.*\s(?:-d|--data\S*|-f|--form\S*|-t|--upload-file|-x\s*(?:post|put|delete|patch))\b|"
                r"upload(?:file|string|data)\w*\("), "qui envoie des données sur Internet"),
    (re.compile(r"\s-e(?:nc|ncodedcommand|c)?\s+[a-z0-9+/=]{16,}|frombase64string|\biex\b|\binvoke-expression\b"), "dont le contenu est caché"),
    (re.compile(r"\bnet(?:\.exe)? user\b|\bnew-localuser\b|\bset-mppreference\b|\bdisable-(?:localuser|computerrestore|bitlocker|netfirewallrule|scheduledtask|windowsoptionalfeature)\b|\badvfirewall\b.*\boff\b|\bschtasks\b.*/create\b|"
                r"\bregister-scheduledtask\b|currentversion\\run\b"), "qui touche à la sécurité ou au démarrage de Windows"),
    # 22/12, validé par JB : tout ce qui change des fichiers ou le système demande son accord, pas seulement l'irréparable
    (re.compile(r"\b(?:move|rename)-item\b|\bset-content\b|\bout-file\b|" + _CMD + r"(?:move|mv|mi|ren|rni)\b"), "qui déplace ou réécrit des fichiers"),
    (re.compile(r"\breg(?:\.exe)? add\b|\b(?:set|new)-itemproperty\b|\bnetsh\b(?!.*\bshow\b)|\bnew-service\b|\bsc(?:\.exe)? (?:create|config)\b|"
                r"\bdisable-\w+|\bschtasks\b(?!.*/query\b)"), "qui change un réglage de Windows"),
    (re.compile(r"\binvoke-webrequest\b|\binvoke-restmethod\b|\bstart-bitstransfer\b|" + _CMD + r"(?:iwr|irm|curl|wget)(?:\.exe)?\b"), "qui va chercher quelque chose sur Internet"),
]


def commande_risquee(commande: str) -> str:
    c = " ".join(plat(commande).replace("`", "").split(" "))
    return next((quoi for motif, quoi in COMMANDES if motif.search(c)), "")


def _definitif(nom: str, a: dict):
    if nom == "executer_powershell":
        from .tools.system import BLOCKED
        quoi = "" if BLOCKED.search(str(a.get("commande"))) else commande_risquee(a.get("commande") or "")     # refusée de toute façon
        return (f"Je lance une commande {quoi}, d'accord ?", str(a.get("commande"))[:300]) if quoi else ""
    if nom == "reglage_windows" and a.get("reglage") == "vider_corbeille":
        dit = _phrase()
        return "" if re.search(r"\bvide[rsz]?\b.*\b(?:corbeille|poubelle)", dit) and not re.search(r"\b(?:ne|pas|sans)\b", dit) else \
            "Je vide la corbeille pour de bon ?"
    if nom == "logiciels" and a.get("action") == "desinstaller":
        dit, cible = _phrase(), [m for m in _mots(a.get("nom")) if len(m) > 2]
        voulu = re.search(r"\b(?:de|des)[- ]?instal|\bsupprim|\benlev|\bretir|\bvire", dit) and cible and all(m in dit for m in cible)
        return "" if voulu else f"Je désinstalle {a.get('nom') or 'ce logiciel'} ?"
    if nom == "api_externe" and a.get("action") == "appeler" and str(a.get("methode") or "GET").upper() != "GET":
        return f"J'envoie une requête {str(a['methode']).upper()} à l'API {a.get('nom')} ?"
    if nom == "reglages" and a.get("reglage") == "confirmations" and a.get("action") == "changer" \
            and not re.search(r"\bconfirm|\bdemand|\baccord|\bquestion|\bdirect", _phrase()):
        return "Je change le réglage des confirmations ?"
    return ""


# --------------------------------------------------------------------------- 2. demandé par lui, ou par un texte lu ?
EXECUTABLES = re.compile(r"\.(?:exe|msi|msix|bat|cmd|com|pif|scr|ps1|vbs?|vbe|jse?|wsf|hta|lnk|reg|jar|pyw?|appinstaller)\W*$", re.I)
_OUVRIR = r"ouvr|lanc|demarr|execut|install|jou[er]|mets|affich"
# outil -> (ce que sa phrase doit contenir, ce que Jarvis demande sinon, quand l'action est sensible)
SENSIBLES = {
    "executer_powershell": (r"command|powershell|execut|script", "je lance une commande sur le PC", lambda a: not lit_powershell(a.get("commande") or "")),
    "supprimer": (r"supprim|effac|enlev|jet[te]|corbeille|poubelle|vire|debarrass|retir|nettoi|vide", "je mets « {chemin} » à la corbeille", None),
    "logiciels": (r"instal|mets?\b.*\ba jour|mise a jour|mettre a jour", "je touche au logiciel « {nom} »", lambda a: a.get("action") in ("installer", "mettre_a_jour")),
    "telecharger": (r"telecharg|recuper|enregistr|instal|prends|chop", "je télécharge « {url} »", None),
    "creer_extension": (r"extension|outil|capacit|apprend|ajoute[- ]toi|programm|cod[e|er]", "je m'ajoute du code nouveau", None),
    "blender": (r"blender|3d|modelis|script|rendu", "je lance un script dans Blender", lambda a: a.get("action") == "script"),
    "ouvrir_fichier": (_OUVRIR, "je lance le programme « {chemin} »", lambda a: bool(EXECUTABLES.search(str(a.get("chemin") or "")))),
    "ouvrir_application": (_OUVRIR, "je lance le programme « {nom} »", lambda a: bool(re.search(r"[\\/]", str(a.get("nom") or "")))),
    "ecrire_fichier": (r"ecri|cree|fichier|script|note|enregistr|sauve|programm|code", "j'écris le programme « {chemin} »",
                       lambda a: bool(EXECUTABLES.search(str(a.get("chemin") or "")))),
    "regle": (r"regle|quand|des que|chaque|a chaque|si ", "je crée une règle automatique", lambda a: a.get("action") == "ajouter"),
    "planifier": (r"planif|programm|tous les|chaque|a \d|demain|rappel|heure", "je programme une action automatique", None),
    "apprendre_procedure": (r"procedure|retiens|apprend|souviens|refaire|garde", "je garde une nouvelle procédure", None),
    "contacts": (r"contact|adresse|mail|numero|telephone|carnet|note|ajout|supprim|enregistr", "je modifie le contact « {nom} »",
                 lambda a: a.get("action") in ("ajouter", "supprimer")),
    "envoyer_fichier_telephone": (r"telephone|portable|mobile|smartphone|envoi|envoy|transf", "j'envoie des fichiers sur ton téléphone", None),
    "confier_a_hermes": (r"hermes|cree|programm|cod|recherche|enquete|site|appli|script|projet|corrig|develop", "je confie un travail à Hermes", None),
    "lancer_mission": (r"mission|recherche|programm|fond|enquete|travail", "je lance une mission de fond", None),
    "lancer_travail": (r"travail|etape|fond|long|occupe", "je lance un long travail", None),
    "projet": (r"projet|appli|site|programm|cod|script|jeu|lanc|corrig|ajout|test|modifi", "je touche au projet « {nom} »",
               lambda a: a.get("action") not in ("etat", "liste", "ouvrir", "fermer")),
    "maison": (r"allum|etein|ouvr|ferm|mets|met\b|regl|baiss|mont|lanc|activ|coup|arret|lumiere|volet|chauff|porte|scene|maison", "je commande « {appareil} »",
               lambda a: a.get("action") not in ("lister", "etat")),
    "refaire": (r"refai|procedure|fais|lanc|recommenc|comme", "je rejoue la procédure « {nom} »", None),
    "oublier": (r"oubli|effac|supprim|retir|enlev", "j'oublie ce que je sais sur « {texte} »", None),
    "habitudes": (r"quand je|veut dire|veux dire|voulais dire|raccourci|appris|apprend|retiens|oubli", "je retiens un nouveau raccourci, « {nom} »",
                  lambda a: a.get("action") in ("enseigner", "oublier", "routine")),
}


def _dit_oui(motif: str) -> bool:
    """Il répond « oui » à la question que Jarvis vient de poser, et cette question parlait bien de cette action."""
    from . import adresse, core
    avant = plat(core.DERNIERE.get("dit") or "").strip()
    return avant.endswith("?") and bool(re.search(motif, avant)) and adresse.accord(_phrase()) is True


def deja_accorde(nom: str) -> bool:
    """Il vient de répondre « oui » à la question de Jarvis sur cette action : pas une deuxième question."""
    regle = SENSIBLES.get(nom)
    return bool(regle) and _dit_oui(regle[0])


def _souffle(nom: str, a: dict, hermes: bool):
    regle = SENSIBLES.get(nom)
    if not regle or not (hermes or contamine() or _bilan()) or (_bilan() and nom == "apprendre_procedure"):
        return ""
    motif, quoi, si = regle
    if si is not None and not si(a):
        return ""
    if re.search(rf"\b(?:{motif})", _phrase()) or _dit_oui(motif):
        return ""
    cible = {k: str(v).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1][:60] for k, v in a.items()}
    try:
        quoi = quoi.format(**cible)
    except (KeyError, IndexError):
        quoi = re.sub(r" ?« \{\w+\} »", "", quoi)
    detail = " ; ".join(f"{k} = {str(v)[:200]}" for k, v in a.items())
    return f"Tu ne me l'as pas demandé, ça vient de ce que je viens de lire : {quoi}, d'accord ?", detail


def delicat(nom: str) -> bool:
    from .tools.travaux import SENSIBLES as delicats
    return nom in delicats


def question(nom: str, args: dict):
    """La question à poser avant cet outil (texte, ou (texte dit, détail affiché)), ou ''."""
    from .tools import registry
    a = args or {}
    hermes = bool(getattr(registry.forcer, "on", False))
    dur = _definitif(nom, a)
    if dur:
        return dur
    if getattr(registry.accorde, "direct", False) or getattr(registry.accorde, "procedure", False):
        return ""                       # ses propres mots, ou une procédure qu'il a déjà vue réussir
    return _souffle(nom, a, hermes)


# --------------------------------------------------------------------------- 3. rien de privé sur Internet
_CLE = re.compile(r"\b(?:mots? de passe|mdp|password|codes?|digicode|pin|cryptogramme|cvv|iban|cb|carte bancaire|carte bleue|"
                  r"cl[ée] (?:api|wifi|priv[ée]e|de r[ée]cup[ée]ration)|identifiants?|num[ée]ro de s[ée]cu\w*|wi-?fi)\b", re.I)
_FORTE = re.compile(r"(?=\S*\d)(?!(?:19|20)\d\d\b|\d{1,2}h|\d{1,4}[/-]\d{1,2}[/-]\d)[^\s,;«»\"'()]{4,}")     # un chiffre, ni année, ni heure, ni date
SORTIES = {"repondre_web": "question", "chercher_web": "requete", "recherche_navigateur": "requete", "lire_page_web": "url",
           "ouvrir_url": "url", "telecharger": "url", "navigateur": "url", "titres_du_jour": "rubrique"}
INTIME = re.compile(
    r"\b(?:mon|ma|mes|notre|nos) (?:\w+ ){0,2}?(?:femme|mari|compagne|compagnon|epouse|epoux|fils|fille|enfants?|mere|pere|maman|papa|parents|soeur|"
    r"frere|bebe|medecin|psy\w*|sante|maladie|traitement|ordonnance|analyses?|salaire|paie|compte|banque|dettes?|divorce|anniversaire|adresse|"
    r"mails?|messages?|sms|agenda|rendez[- ]vous|contacts?|clients?|devis|factures?|contrats?|avocat|proces)\b")
_DEMANDE_WEB = re.compile(r"\b(?:internet|web|google|en ligne|le net|youtube|amazon|maps|site|page|lien|cherche[rz]?|recherche[rz]?)\b")
_CE_TEXTE = re.compile(r"\b(?:internet|web|google|en ligne|le net|erreurs?|bugs?|plante\w*)\b|\bcherche\w* (?:cette|cet|ce|ca)\b")  # il veut chercher ce texte-là


def _valeurs(texte: str) -> list[str]:
    """Les morceaux du texte qui SONT un secret (la valeur du code, pas le mot « mot de passe »)."""
    from .tools import souvenirs
    texte = re.sub(r"\b20\d\d-?\d\d-?\d\d[ _-]\d{6}\b", " ", str(texte or ""))      # « Capture d'écran 2026-12-19 213455 »
    out = [m.group(0) for m in souvenirs._FORME.finditer(texte)]
    if souvenirs.secret(texte):
        out += [v for v in (x.rstrip(".!?:") for x in _FORTE.findall(texte)) if not any(v in long for long in out)]
    return [v for v in out if len(v) >= 4]


def _dedans(valeur: str, texte: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(valeur)}(?!\w)", texte))


def refus(nom: str, args: dict) -> str:
    """« ERREUR : … » si cet appel enverrait sur Internet un secret ou un contenu privé, sinon ''."""
    texte = str((args or {}).get(SORTIES.get(nom, ""), "") or "")
    if not texte or re.match(r"file:///(?!/)", texte.strip(), re.I):       # un fichier de ce PC (pas d'un serveur) : rien ne part
        return ""
    from urllib.parse import unquote_plus
    from . import coffre
    from .tools import registry
    texte = unquote_plus(texte)
    non = ("ERREUR : cette recherche contient {} : rien n'est parti sur Internet. Refais-la avec des mots généraux, sans rien de "
           "personnel, ou réponds avec ce que tu as (se_souvenir, chercher_index).")
    if coffre.mask(texte) != texte or _valeurs(texte) or any(_dedans(v, texte) for v in _vus):
        return non.format("un code ou un mot de passe")
    if getattr(registry.accorde, "direct", False):
        return ""                       # il l'a demandé mot pour mot
    dit, mots = _phrase(), _mots(texte)
    ses_mots = set(_mots(dit))
    if nom in ("repondre_web", "chercher_web") and INTIME.search(plat(texte)) and not _DEMANDE_WEB.search(dit):
        return non.format("quelque chose de personnel")
    recents = [] if _CE_TEXTE.search(dit) else [m for d, m in _prives if 0 <= _demande() - d <= FENETRE]
    for prive in recents:
        connus = set(prive)
        if any(m in connus and m not in ses_mots and ("@" in m or len(re.sub(r"\D", "", m)) >= 6 and not re.match(r"20\d\d-", m)) for m in mots):
            return non.format("une adresse ou un numéro lu chez lui")
        suite = {tuple(prive[i:i + 6]) for i in range(len(prive) - 5)}
        if any(t in suite and not set(t) <= ses_mots for t in (tuple(mots[i:i + 6]) for i in range(len(mots) - 5))):
            return non.format("une phrase recopiée d'un de ses mails ou documents")
    return ""


def masquer(texte: str) -> str:
    """Le texte tel qu'il peut être écrit dans un journal ou une conversation gardée : la valeur des secrets remplacée."""
    texte = str(texte)
    try:
        from . import coffre
        texte = coffre.mask(texte)
        from .tools import souvenirs
        for v in _valeurs(texte):
            if v not in _vus and re.search(r"\d", v):
                _vus.append(v)
            texte = texte.replace(v, "•••")
        for v in list(_vus):
            if _dedans(v, texte):
                texte = texte.replace(v, "•••")
        if souvenirs.secret(texte):             # sans chiffre : « mon mot de passe c'est Soleil bleu »
            m = _CLE.search(texte)
            if m:
                fin = re.search(r"(?:c['’]?\s?est|\best|\bsont|=|:)\s+(?!•••)(?!-\s)\S.*", texte[m.end():], re.S)
                if fin:
                    texte = texte[:m.end() + fin.start()] + re.match(r"\S+(?:\s?est)?", fin.group(0)).group(0) + " •••"
    except Exception as e:                      # un journal ne doit jamais faire tomber une demande
        print(f"[accords] {type(e).__name__}: {e}")
    return texte
