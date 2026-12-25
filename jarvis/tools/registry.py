"""Registre des outils que le cerveau (Claude ou IA locale) peut appeler."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .. import chrono

_depth = threading.local()
accorde = threading.local()     # .outil : l'accord vient d'être donné de vive voix pour cet outil (direct.run), ne pas redemander
                                # .direct : sa phrase elle-même, sans modèle ; .procedure : étape d'une procédure rejouée
forcer = threading.local()      # .on = True : appel venu de Hermes (MCP), les questions des outils sont toujours posées


@dataclass
class Tool:
    name: str
    description: str
    params: dict
    required: list
    func: Callable[..., Any]
    confirm: Callable[[dict], str] | None = None  # renvoie la question à poser
    always: bool = False            # demander l'accord même quand les confirmations sont coupées
    court: str = ""                 # 0.45 : description courte (140 caractères) pour les modèles locaux ; vide = l'autre


@dataclass
class Runtime:
    """Ponts vers l'interface (voix ou texte), renseignés au démarrage."""
    config: dict = field(default_factory=dict)
    core: Any = None                # le coeur de Jarvis (jarvis.core.Core), pour les outils qui en ont besoin
    confirm: Callable[[str], bool] = lambda question: True
    log: Callable[[str, str], None] = lambda kind, text: None      # écrit dans le journal
    demande: int = 0                # numéro de la demande en cours (regroupe les actions à annuler)
    phrase: str = ""                # ce que l'utilisateur vient de dire (pour les accords qui doivent venir de lui)
    notify: Callable[[str], None] = print
    suivi: list | None = None       # appels d'outils de la demande en cours : {outil, arguments, ok}
    apres: Callable[..., None] | None = None           # appelé après chaque outil : (nom, arguments, ok, texte, secondes)
    garde: Callable[[str, dict], str] | None = None    # pendant une étape de travail long : refuse (texte) ou laisse passer ('')
    attendre: bool = False          # True : les créations longues (vidéos) attendent leur fin au lieu de partir en fond


RETRY = {"meteo", "chercher_web", "lire_page_web", "lire_emails", "emails_a_traiter", "reseau"}
TOOLS: dict[str, Tool] = {}
runtime = Runtime()
dirty = False           # passe à True quand un outil est ajouté ou retiré en cours de route


def tool(name: str, description: str, params: dict | None = None,
         required: list | None = None, confirm: Callable[[dict], str] | None = None, always: bool = False,
         court: str = ""):
    props, req = dict(params or {}), list(required or [])
    if props.get("type") == "object" and isinstance(props.get("properties"), dict):
        req = req or list(props.get("required") or [])      # schéma JSON complet fourni : on le déplie
        props = props["properties"]
    if not re.fullmatch(r"[A-Za-z0-9_]{1,60}", name or ""):
        raise ValueError(f"nom d'outil invalide : {name!r} (lettres, chiffres et _ uniquement)")
    for key, spec in props.items():
        if not isinstance(spec, dict):
            raise ValueError(f"outil {name} : le paramètre '{key}' doit être décrit par un dictionnaire "
                             "JSON Schema, par exemple {\"type\": \"string\"}")
    missing = [r for r in req if r not in props]
    if missing:
        raise ValueError(f"outil {name} : paramètres obligatoires non déclarés : {missing}")

    def deco(func):
        TOOLS[name] = Tool(name, description, props, req, func, confirm, always, court)
        return func
    return deco


def schema(t: Tool) -> dict:
    return {"type": "object", "properties": t.params, "required": t.required}


def anthropic_tools() -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": schema(t)}
            for t in sorted(TOOLS.values(), key=lambda t: t.name)]


def ollama_tools(names=None) -> list[dict]:
    return [{"type": "function",
             "function": {"name": t.name, "description": description(t), "parameters": schema(t)}}
            for t in sorted(TOOLS.values(), key=lambda t: t.name) if names is None or t.name in names]


# --- choix des outils pour un modèle local (0.38, refait en 0.45) ------------------------------------------------
# Tous les outils décrits pèsent plus de 50 000 caractères : un modèle local n'en reçoit qu'un SOCLE FIXE (même liste,
# même ordre : Ollama le reprend de son cache) et les PAQUETS que la demande évoque, entiers, les plus précis d'abord.
SOCLE = ("ouvrir_application", "fermer_application", "ouvrir_url", "recherche_navigateur", "repondre_web", "chercher_web",
         "lire_page_web", "telecharger", "meteo", "volume", "media", "memoriser", "se_souvenir", "minuteur", "rappel",
         "lister_dossier", "lire_fichier", "ecrire_fichier", "chercher_fichiers", "ouvrir_fichier", "chercher_index",
         "executer_powershell", "afficher", "reglages", "profil_modele", "calculer", "taches", "agenda",
         "presse_papiers", "infos_systeme")
SOCLE_LOCAL = ("ouvrir_application", "fermer_application", "ouvrir_fichier", "repondre_web", "chercher_index",
               "se_souvenir", "memoriser", "calculer", "rappel", "volume", "lire_media", "trier_fichiers", "ecrire_mail",
               "voir_ecran")
REMPLACANTS = {"repondre_web": "chercher_web", "lire_media": "media", "trier_fichiers": "chercher_fichiers",
               "ecrire_mail": "lire_emails"}   # outil composé absent : l'outil simple tient sa place, en fin de socle


def socle_local() -> list[str]:
    """Le socle présent, dans son ordre fixe, puis les remplaçants des outils composés qui manquent."""
    out = [n for n in SOCLE_LOCAL if n in TOOLS]
    return out + [r for n, r in REMPLACANTS.items() if n not in TOOLS and r in TOOLS and r not in out]


# Descriptions courtes des outils les plus lourds, pour les modèles locaux (l'attribut court= de l'outil passe avant).
# « refaire » n'y est pas : sa description liste les procédures apprises.
COURTS = {
    "creer": "Crée ou retouche une image ou une vidéo avec ComfyUI. Retouche, photo animée ou vidéo : recette « "
        "studio » avec les fichiers dans image, image2. action lister = les autres recettes. texte = le résultat voulu.",
    "fiche_recette": "Affiche une recette ou une idée de repas à l'écran. Dis d'abord le plat et le temps en une phrase, "
        "puis appelle-le ; 8 ingrédients et 6 étapes au plus.",
    "apprendre_procedure": "Enregistre une suite d'actions réussie pour la rejouer plus tard à la demande.",
    "projet": "Crée, modifie, lance, teste ou corrige un programme dans son dossier de projet.",
    "lancer_tache_longue": "Lance en fond une recherche longue avec document à produire (rapport, dossier, PDF, page).",
    "interface": "Agit dans un logiciel ouvert : carte = ses boutons et champs (à faire d'abord), puis cliquer, "
        "ecrire, choisir par leur nom.",
    "studio_app": "Ouvre le Studio (images, vidéos), y remplit une demande, ou y cherche un résultat.",
    "regle": "Règle « quand ceci arrive, fais cela ». valeur : le dossier surveillé, le programme ou le "
        "pourcentage de batterie ; filtre : *.pdf, ou un mot du mail.",
    "navigateur": "Agit sur un site : ouvrir (rend les éléments numérotés), puis cliquer ou remplir avec le numéro, puis lire.",
    "outil_perso": "Crée, montre, installe, ouvre ou modifie une mini-application pour lui (convertisseur, suivi, "
        "calculateur, tableau de bord).",
    "afficher": "Montre une fiche visuelle à l'écran (tableau, classement, comparaison, chiffres), écrite en HTML simple.",
    "lancer_travail": "Écrit le plan d'un long travail sur le PC, exécuté ensuite étape par étape.",
    "chercher_index": "Retrouve un document, une photo ou un e-mail de JB par son nom, son contenu ou l'expéditeur.",
    "piloter_appli": "Fait une action dans un logiciel appris (menus, boutons) à partir d'un ordre en français.",
    "maison": "Commande la maison connectée : lumières, volets, chauffage, prises, scènes. regler : valeur en % ou en degrés.",
    "reglages": "Lit ou change un réglage de Jarvis : voix, vitesse, style des réponses, micro, mode.",
    "alertes": "Règle les alertes automatiques (disque plein, limites, mails suivis) et leurs seuils.",
    "agenda": "Agenda de JB : ajouter, lister, chercher ou supprimer un rendez-vous.",
    "services": "Montre, lance ou relance les services dont Jarvis a besoin (Ollama, ComfyUI, Hermes…).",
    "souris": "Clique ou fait défiler à des coordonnées de la dernière capture_ecran (même fenetre).",
    "envoyer_email": "Envoie un nouvel e-mail ; le texte est montré à JB, qui donne son accord.",
    "tele": "Commande la télé. action : allumer, eteindre, volume (valeur 0-100), muet, chaine (valeur = "
        "numéro), application (valeur = Netflix…), pause, lecture, accueil, retour, ok, haut, bas, gauche, droite.",
    "envoyer_fichier_telephone": "Envoie un fichier du PC sur le téléphone de JB (« la photo que je viens de faire »…).",
    "confier_a_hermes": "Confie une tâche complexe et longue à l'agent Hermes.",
    "blender": "Ouvre Blender ou y exécute un script (objet 3D, rendu).",
    "creer_extension": "Ajoute un nouvel outil à Jarvis en écrivant son code Python.",
    "carte_pc": "Cherche où se trouve un logiciel, un dossier ou un jeu sur le PC, ou apprend un nouveau nom.",
    "profil_modele": "Change de modèle local (généraliste, rapide, sans filtre, développement, gros) ou dit lequel sert.",
    "api_externe": "Appelle un service web déjà déclaré, avec sa clé gardée dans le coffre.",
    "lancer_mission": "Lance un agent de fond sur une mission de programmation dans un dossier.",
    "travaux": "Suit un long travail : où ça en est, pause, reprise, annulation, accord.",
    "se_souvenir": "Cherche dans toute la mémoire : JB, ses proches, ses projets, ses décisions, les échanges passés.",
    "marees": "Donne les horaires et coefficients de marée d'un port.",
    "taille_dossiers": "Mesure la place prise par les sous-dossiers d'un dossier.",
    "reglage_windows": "Règle Windows : luminosite (0-100), mode_sombre, wifi (oui/non), vider_corbeille, ou "
        "page_parametres (valeur = bluetooth, son, affichage…).",
    "lire_fichier": "Lit le contenu d'un fichier (texte, PDF, Word, Excel).",
    "planifier": "Programme une instruction répétée à heure fixe, certains jours.",
    "verifier_workflow": "Vérifie qu'un workflow ComfyUI peut tourner sur ce PC, ou ce qui lui manque.",
    "annuler": "Annule les dernières actions de Jarvis sur les fichiers.",
    "plus_gros_fichiers": "Affiche les plus gros fichiers du PC ou d'un dossier.",
    "proposition_procedure": "Enregistre ou refuse la procédure que Jarvis vient de proposer.",
    "telecharger": "Télécharge un fichier depuis son adresse ; sur une page, donne les liens de ses fichiers.",
    "ressources": "Dit qui occupe la carte graphique et la mémoire, ou libère de la place.",
    "capture_ecran": "Prend une capture de l'écran ou d'une fenêtre, et l'enregistre si besoin.",
    "mails_suivis": "Montre les mails suivis (étoile) restés sans réponse.",
    "ouvrir_application": "Ouvre un logiciel ou un jeu par son nom, avec des arguments si besoin ; vérifie qu'il s'est ouvert.",
    "emails_a_traiter": "Liste les mails qui attendent une réponse de JB.",
    "tache_longue": "Suit une recherche longue : avancement, pause, reprise, annulation.",
    "repondre_email": "Répond à un e-mail lu (son identifiant) ; le texte est montré à JB, qui donne son accord.",
    "index_pc": "Dit où en est l'index du PC, le relance ou le met en pause.",
    "chercher_memoire": "Cherche dans la mémoire par le sens.",
    "calculer": "Calcule exactement (total, TVA, pourcentage, moyenne), jamais de tête. Point pour les décimales : "
        "(180 + 65.5) * 1.2",
    "liberer_carte_graphique": "Libère la carte graphique (décharge les modèles).",
    "brouillon_mail": "Range un brouillon de réponse à un mail, sans l'envoyer.",
    "infos_systeme": "Donne l'état du PC : processeur, mémoire, carte graphique, disques, programmes gourmands.",
    "encadre_machine": "Affiche l'état du PC (RAM, VRAM, processus gourmands) et le résume.",
    "encadre_meteo": "Affiche et donne la météo d'une ville, pour aujourd'hui ou un jour prochain.",
    "plus_gros_dossiers": "Affiche les plus gros dossiers du PC.",
    "minuteur": "Lance un minuteur en secondes, avec un message dit à la fin.",
    "attendre": "Attend quelques secondes pendant un chargement.",
    "hermes": "Dit où en est l'agent Hermes.",
}


def description(t: Tool) -> str:
    """Ce qu'un modèle local lit de l'outil : court=, sinon la table ci-dessus, sinon la description d'origine."""
    return t.court or COURTS.get(t.name) or t.description


DYNAMIQUES: list = []                       # fonctions (demande repliée) -> noms d'outils

# Un paquet = (motif, outils). Il est donné ENTIER ; son rang vient de PRECIS puis du nombre de mots qui l'évoquent.
FAMILLES = [
    (r"\bmails?\b|e-?mails?|courriels?|boite (?:mail|de reception|aux lettres)|\bcontacts?\b|newsletter|piece jointe|expediteur|"
     r"\b(?:ecris|reponds|repondre|ecrire|envoie|transfere)[- ](?:a\b|lui|leur|un message)",
     ("lire_emails", "repondre_email", "envoyer_email", "contacts")),
    (r"brouillon|mails? (?:suivis?|a traiter|en attente|sans reponse|importants?)|a traiter|suivis|qui attend",
     ("emails_a_traiter", "mails_suivis", "brouillon_mail")),
    (r"\btelecharg", ("telecharger", "chercher_web", "lire_page_web")),
    (r"\bsites?\b|\burl\b|\bliens?\b|\bpages?\b|navigat|internet|youtube|google|\bweb\b|en ligne|actualite|\bprix\b|horaires?|"
     r"\bnews\b|infos? du jour|\bcours (?:du|de la|de l)|wikipedia|leboncoin|amazon",
     ("chercher_web", "lire_page_web", "ouvrir_url", "recherche_navigateur")),
    (r"\blis\b|\blire\b|contenu|\becris\b|\becrire\b|redige|note dans|\.(?:txt|pdf|docx?|xlsx?|csv|md|py|json)\b|\bfichiers?\b|"
     r"\bdocuments?\b|bloc-?notes|enregistre|sauvegarde|sur (?:mon|le) bureau|\bresume|\bdevis\b|factures?\b|contrat|tableur",
     ("lire_fichier", "ecrire_fichier", "chercher_fichiers", "resumer_fichier")),
    (r"\b(?:word|excel|docx|xlsx|tableur|courrier|lettre|attestation)\b|(?:cree|fais|redige).{0,25}\bdocument|converti\w*.{0,40}\b(?:pdf|word|excel)", ("creer_document",)),
    (r"\btva\b|\bttc\b|hors taxes?|\btotal\b|additionne|factures?\b.{0,60}(?:euros?|€)", ("calculer_et_noter",)),
    (r"(?:ma|de la|cette) journee|programme du jour|point du jour|briefing|qu'est-ce que j'ai (?:aujourd|demain)",
     ("preparer_journee", "agenda")),
    (r"actualite|\bnews\b|nouvelles\b|\binfos?\b|gros titres|titres du jour", ("titres_du_jour",)),
    (r"article|resultats?\b|lien suivant|(?:lis|ouvre).{0,20}(?:premier|deuxieme|troisieme|suivant)|la suite\b", ("lire_resultat",)),
    (r"copi|deplac|renomm|supprim|effac|corbeille|dossiers?\b|\brange|\btri(?:e|er|es)\b|\bvide|telechargements|captures? d'ecran|"
     r"mes (?:images|photos|videos|documents|fichiers|pdf)|doublons|"
     r"derni(?:er|ere|ers|eres) (?:captures?|fichiers?|photos?|images?|telechargements?|videos?|documents?)",
     ("deplacer", "copier", "creer_dossier", "supprimer", "lister_dossier", "chercher_fichiers", "fichier_recent")),
    (r"\b(?:de)?zipp?|compress|archiv|\bextrai", ("archive",)),
    (r"imprim", ("imprimer", "chercher_fichiers")),
    (r"\btaille|espace|\bgros(?:se|ses)?\b|volumineu|\bplace\b|disque|\bgo\b|gigas?\b|\blourds?\b",
     ("plus_gros_fichiers", "plus_gros_dossiers", "taille_dossiers", "infos_systeme")),
    (r"\brame|ralenti|\blente?\b|\bram\b|memoire vive|\bvram\b|processeur|\bcpu\b|\bgpu\b|carte graphique|ressources?\b|"
     r"\b(?:mon|le|ce) pc\b|\bordi|machine\b|surchauff|\b(?:ca|pc|il) chauffe\b|\bplante|processus|temperature du",
     ("encadre_machine", "infos_systeme", "ressources")),
    (r"\bservices?\b|ollama|comfy|libere", ("services", "liberer_carte_graphique")),
    (r"cliqu|fenetres?\b|boutons?\b|\btape|raccourci|touches?\b|\becran\b|interface|\bchamp|\bmenu\b|\bcoche|selectionn|onglet|"
     r"formulaire|plein ecran|\bzoom|defil|scroll|minimis|\bdescends|\bremonte|\breduis|agrandi|maximis|\bcolle|numeros\b|\bvalide|appuie|echap",
     ("geste", "cliquer", "numeros", "interface", "fenetres", "taper_texte", "raccourci_clavier")),
    (r"\bcaptures?\b|souris|copie d'ecran|\bglisse|scroll", ("capture_ecran", "souris")),
    (r"\bsites?\b|\bpages?\b|navigateur|onglet|formulaire|\bconnecte|\bcompte\b", ("navigateur",)),
    (r"musique|chanson|morceau|\bpause\b|lecture|playlist|spotify|deezer|radio\b|album|\bjoue|piste|suivante?\b|precedente?\b|"
     r"videos?\b|\bfilms?\b|\bvlc\b|episode|\bseries?\b|podcast|\bson\b", ("media", "lire_media")),
    (r"minut|\bsecondes?\b|chrono|compte a rebours|alarme|reveil|\bdans (?:une|\d+|deux|trois) heures?|\brappels?\b",
     ("minuteur", "lister_rappels", "gerer_rappels")),
    (r"meteo|quel temps|temps (?:fait|va|qu'il)|pluie|pleu[vt]|neige|temperature|\bvent\b|soleil|orage|\bdegres\b|parapluie",
     ("encadre_meteo", "meteo")),
    (r"agenda|rendez|calendrier|reunion|programme de|emploi du temps|\bprevu\b", ("agenda", "encadre_agenda")),
    (r"\btaches?\b|a faire|\btodo\b|liste de|\bcourses\b|\bacheter\b", ("taches", "encadre_taches")),
    (r"affich|\bmontre|tableau|classement|\bcompar|graphique\b|schema|encadre|\bliste", ("afficher",)),
    (r"presse.papier|\bcopie|\bcolle|\bcorrige|orthographe", ("presse_papiers",)),
    (r"powershell|\bcommande\b|\bscript|terminal|invite de|ligne de commande", ("executer_powershell",)),
    (r"\breglages?\b|\bregle (?:ta|le|la|ton)|parametr|ta voix|plus vite|moins vite|\bstyle\b|sois bref|plus court|tes reponses|"
     r"artefacts?\b|\bapercu|\bencadres?\b|(?:cadre|fenetre) de resultat",          # 21/12 : taille de l'aperçu
     ("reglages",)),
    (r"\bprofil|\bmodeles?\b|intelligence (?:max|art)|mode (?:rapide|gros|generaliste|sans filtre|dev|equilibre)",
     ("profil_modele", "meilleur_modele")),
    (r"telephone|\btel\b|portable|smartphone|localsend|mobile|\bsms\b",
     ("envoyer_fichier_telephone", "telephone", "envoyer_sur_telephone")),
    (r"alerte|previens|\bseuil|\blimite|forfait|\busage\b", ("alertes",)),
    (r"logiciel|\bapplis?\b|application|apprends|nouveau projet|dans le menu", ("piloter_appli", "interface")),
    (r"\bgener|dessin|\banime|comfy|montage|civitai|\blora\b|retouch|illustr|portrait|\bstudio\b|en video|"
     r"(?:cett?e|la|une|ma) (?:image|photo|video|affiche)\b|\b(?:image|photo|video|logo) (?:de|d'|avec)", ("creer", "studio_app")),
    (r"workflow|civitai", ("verifier_workflow",)),
    (r"wifi|wi-fi|bluetooth|reseau|connexion|\bip\b|luminosite|\bsombre\b|mode clair|notif|parametre|fond d'ecran|corbeille|lumiere de l'ecran",
     ("reglage_windows", "reseau", "notification")),
    (r"\betein|redemarr|\bveille\b|verrouill|batterie|ferme (?:la )?session", ("alimentation",)),
    (r"install|mises? a jour|\ba jour\b|\bversion\b", ("logiciels",)),
    (r"planifi|planning|tous les|toutes les|\bchaque\b|routine|\bregles?\b|habitude|automatique", ("planifier", "planning", "regle")),
    (r"procedure|\brefai|apprend|comme (?:la derniere fois|d'habitude)", ("refaire", "procedures", "apprendre_procedure",
                                                                      "proposition_procedure")),
    (r"\bappris\b|raccourcis? (?!clavier)|mes habitudes|quand je (?:te )?dis|veut dire|veux dire", ("habitudes",)),
    (r"historique|\bbilan|rapport du matin|j'ai fait|tu as fait|on a (?:fait|dit|parle|discute)|(?:t'ai|m'as) (?:dit|demande)",
     ("historique", "faire_le_bilan", "rapport_du_matin")),
    (r"\bannul|\bdefai|derniere action|remets comme", ("annuler", "dernieres_actions")),
    (r"\boublie|\bmemoire\b(?! vive| du pc| graphique)|souviens|\bretenu", ("oublier", "lire_memoire", "chercher_memoire")),
    (r"\battend|patiente", ("attendre",)),
    (r"recette|repas|cuisin|\bdiner|dejeuner|\bplats?\b|\bmanger|\bmenu\b|dessert|ingredient|gouter|petit.dej", ("fiche_recette",)),
    (r"\btele\b|television|\bchaine\b|netflix", ("tele",)),
    (r"lumieres?\b|\blampe|chauffage|\bprises? (?:connect|electr|du|de la)|volets?\b|thermostat|domotique|maison connectee|\ballume|"
     r"\beteins (?:la|le|les)", ("maison",)),
    (r"marees?\b|coefficient", ("marees",)),
    (r"\bprojets?\b|programme (?:qui|pour|en)|\bcode[rz]?\b", ("projet",)),
    (r"blender|\b3d\b", ("blender",)),
    (r"hermes|\bmission|approfondi", ("confier_a_hermes", "hermes", "lancer_mission", "missions")),
    (r"\btravail long|\btravaux\b|plusieurs (?:temps|etapes)|en fond\b", ("lancer_travail", "travaux")),
    (r"extension|nouvel outil|\bapi\b|\bcles?\b", ("creer_extension", "extensions", "api_externe")),
    (r"\brapport\b|dossier (?:complet|sur)|expose\b|\bguide\b|interacti|recherche (?:longue|complete|approfondie)|tache longue|"
     r"document (?:sur|complet)|renseigne-toi|ou en est|\bpdf (?:sur|complet)", ("lancer_tache_longue", "tache_longue")),
    (r"\bclaude\b|renfort", ("renfort_claude",)),
    (r"\bindex", ("index_pc",)),
    (r"\boutils? (?:pour|qui|de)|convertisseur|tableau de bord|pomodoro|suivi de|calculateur|tracker|mini-?appli", ("outil_perso",)),
    (r"\bou (?:est|se trouve) (?:installe|le logiciel|le jeu|l'appli)|carte du pc|\bappelle (?:ca|ce|cette)", ("carte_pc",)),
]
_CONNUS = set(SOCLE) | set(SOCLE_LOCAL) | {n for _, names in FAMILLES for n in names}

# Le verbe ou le nom exact qui désigne UN outil : il passe devant le reste de son paquet, et ne se perd pas.
PRECIS = {
    "deplacer": r"deplac|\brange|\bmets .{0,40}\bdans (?:le dossier|documents|images)|\btrie", "copier": r"\bcopi", "supprimer": r"supprim|effac|jette",
    "creer_dossier": r"(?:cree|nouveau|creer|fais).{0,20}dossier", "archive": r"\b(?:de)?zipp?|compress|\bextrai", "imprimer": r"imprim",
    "lister_dossier": r"contenu du dossier|qu'y a-t-il dans|telechargements|captures?", "lire_fichier": r"\blis\b|\blire\b|resume|contenu|montant",
    "ecrire_fichier": r"\becris|\becrire|note dans|enregistre|\.txt", "chercher_fichiers": r"trouve|cherche|ou est|derniere?|\bmes videos",
    "envoyer_email": r"\b(?:ecris|envoie|envoyer).{0,30}(?:mail|message|courriel)|ecris a", "repondre_email": r"repond",
    "contacts": r"contact|numero de|adresse (?:de|mail)|(?:mail|message|ecris|reponds) a ", "lire_emails": r"\bmails?\b|courriel",
    "fenetres": r"fenetre|\breduis|agrandi", "interface": r"cliqu|bouton|champ|menu|coche", "taper_texte": r"\btape|\becris .{0,40}dans la",
    "raccourci_clavier": r"raccourci|touche|\bcolle|control|ctrl|echap", "capture_ecran": r"\bcapture", "souris": r"souris|defile",
    "navigateur": r"formulaire|sur (?:le|ce) site", "geste": r"onglet|fenetre|defil|plein ecran|touche|\breduis|agrandi|\bcolle",
    "cliquer": r"cliqu", "numeros": r"numeros", "minuteur": r"minut|compte a rebours", "media": r"musique|\bpause|morceau|chanson|\bjoue",
    "encadre_machine": r"\brame|\bram\b|vram|lent", "encadre_meteo": r"meteo|temps|pleu|pluie", "agenda": r"agenda|rendez",
    "taches": r"\btache|a faire|liste de|courses", "presse_papiers": r"presse.papier", "executer_powershell": r"powershell|commande",
    "telecharger": r"telecharg", "reglage_windows": r"vide.{0,12}corbeille|lumiere de l'ecran|luminosite|wifi|bluetooth|sombre", "reseau": r"reseau|connexion|\bip\b",
    "alimentation": r"etein|redemarr|veille|verrouill", "logiciels": r"install|mise a jour|a jour", "annuler": r"annul|defai",
    "creer": r"\bgener|dessin|anime|retouch|image|photo", "afficher": r"affich|tableau|\bmontre", "ouvrir_url": r"\bouvre.{0,30}(?:site|page)|\bva sur",
    "lire_page_web": r"(?:lis|resume).{0,30}page", "plus_gros_fichiers": r"gros fichier", "plus_gros_dossiers": r"gros dossier|place",
    "planifier": r"tous les|toutes les|chaque", "historique": r"historique|j'ai fait|(?:t'ai|m'as) (?:dit|demande)",
    "projet": r"projet", "fichier_recent": r"derniere?s?\b", "refaire": r"\brefai", "oublier": r"oublie", "tele": r"\btele\b",
    "studio_app": r"\bstudio", "services": r"service", "chercher_web": r"cherche|prix|actualite",
    "resumer_fichier": r"\bresume", "calculer_et_noter": r"\btva\b|\bttc\b", "titres_du_jour": r"actualite|nouvelles|titres",
    "lire_resultat": r"article|resultat", "creer_document": r"\bword|\bexcel|document",
}


def _replie(text) -> str:
    import unicodedata
    t = str(text or "").replace("’", "'").replace("œ", "oe").lower()
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()


# Une question de culture générale (« pourquoi les volets se ferment », « la relativité générale », « ouvrir un compte ») n'a
# besoin que du socle : les paquets que ses mots évoquent par hasard égarent le modèle, et chaque changement de liste
# lui fait relire toute la conversation (0.45). Un mot sur lui, son PC ou ses affaires : ce n'est plus de la culture.
_GENERALE = re.compile(r"^(?:et |mais |sinon |dis |jarvis |, ?)*(?:pourquoi|comment|c'est quoi|qu'est-ce qu|c'est qui|qui (?:a|est|etait|sont|etaient)\b|quand|"
                       r"quel(?:le)?s? |combien|a quoi|ca veut dire|que veut dire|c'etait|explique|raconte|compare|parle-moi|decris|"
                       r"(?:ecris|invente|fais|donne)[- ]moi (?:un|une|des|les|trois|\d) ?(?:petite? |etapes|idees?|exemples?|poeme|blague|histoire|chanson|conte|devinette)|"
                       r"entre un|tu (?:penses|preferes|prendrais|crois|conseilles))")
_CHEZ_LUI = re.compile(r"\b(?:mon|ma|mes|notre|nos|ton|ta|tes|moi(?<!explique-moi)(?<!raconte-moi)(?<!parle-moi)(?<!donne-moi)(?<!ecris-moi)(?<!fais-moi)(?<!invente-moi)|pc|ordi\w*|disque|ecran|"
                       r"windows|fichiers?|dossiers?|documents?|devis|factures?|contrats?|mails?|messages?|courriels?|corbeille|telecharg\w*|captures?|"
                       r"fenetres?|onglets?|pages?|sites?|liens?|articles?|resultats?|logiciels?|applis?|applications?|batterie|wifi|reseau|connexion|ram|vram|processeur|cpu|gpu|"
                       r"agenda|calendrier|rendez|reunion|prevu|taches?(?! d[eu']| sur)|courses|rappels?|minuteurs?|alarme|projets?|procedures?|regles? (?:actives?|que)|"
                       r"historique|bureau|photos?|videos?|images?|missions?|carte graphique|qui (?:passe|joue)|tu (?:as|peux|viens|connais|fais)|me|m|t'(?:ai|avais)|comfy\w*|ollama|hermes|claude|modeles?|studio|reglages?|voix|services?|"
                       r"cett?e(?! (?:annee|semaine|nuit|saison))|cet(?! (?:ete|hiver|automne))|ces|ceci|cela)\b|\bce (?!qu|moment|soir|matin|midi|week|mois|jour|sont|serait|n'est)|"
                       r"\bj'(?:ai|avais) (?:fait|dit|quoi|combien|recu|telecharge|demande|note)|\b(?:recettes?|repas|cuisine\w*|manger|dejeuner|diner)\b")
_DEFINITION = re.compile(r"^(?:et )?(?:c'est quoi|qu'est-ce que c'est|qu'est-ce qu(?:e |'))\s*(?:une? |des |la difference entre )(?!.*\b(?:mon|ma|mes|cett?e|ce|cet)\b)")
_TOUJOURS = {"meteo", "encadre_meteo", "marees", "voir_ecran", "repondre_web", "afficher"}
# le web, pour une question : repondre_web (socle) suffit, sauf s'il parle d'un site ou d'une page
_PAQUET_WEB = {"chercher_web", "lire_page_web", "ouvrir_url", "recherche_navigateur", "navigateur"}


def familles(text: str) -> list[str]:
    """Les outils que la demande évoque, une question générale mise à part (voir _GENERALE)."""
    from ..gardes import nature
    out, f = _familles(text), _replie(text).strip()
    if "://" in f and "lire_page_web" in TOOLS:     # une adresse donnée : c'est cette page-là qu'il faut lire
        return ["lire_page_web"] + [n for n in out if n != "lire_page_web"]
    genre = nature(text) if out else "action"
    if genre == "action":
        return out
    if _DEFINITION.search(f) or _GENERALE.search(f) and not _CHEZ_LUI.search(f):
        return [n for n in out if n in _TOUJOURS or n not in _CONNUS]
    if genre == "question" and "repondre_web" in TOOLS and not re.search(r"\bsites?\b|\burl\b|\bliens?\b|\bpages?\b|navigat|youtube|google|telecharg|formulaire|onglet|cherche|internet|\bweb\b", f):
        out = [n for n in out if n not in _PAQUET_WEB]
    return out


def _familles(text: str) -> list[str]:
    """Les outils évoqués (sans limite de place) : ceux que nomme un mot précis d'abord, puis le reste
    de leurs paquets, puis les autres paquets, le plus évoqué en premier."""
    f = _replie(text)
    vus = []
    for rang, (pattern, names) in enumerate(FAMILLES):
        mots = {m.group(0) for m in re.finditer(pattern, f)}
        if mots:
            la = [n for n in names if n in TOOLS]
            nets = [n for n in la if n in PRECIS and re.search(PRECIS[n], f)]
            vus.append((-(len(nets) * 2 + len(mots)), rang, nets, la))
    vus.sort(key=lambda v: v[:2])
    out: list[str] = []
    for fn in DYNAMIQUES:                   # chantier applis : le nom d'un logiciel appris appelle ses outils
        try:
            out += [n for n in fn(f) if n in TOOLS and n not in out]
        except Exception:
            pass
    for n in TOOLS:                         # extensions ajoutées par lui : un mot de leur nom suffit
        if n not in _CONNUS and n not in out and any(len(m) >= 4 and m[:5] in f for m in _replie(n).split("_")):
            out.append(n)
    for groupe in (2, 3):
        for v in vus:
            out += [n for n in v[groupe] if n not in out]
    return out


# 22/12 (validé par JB) : accord demandé même quand securite.confirmations est coupé, un modèle local peut inventer une
# action ou se tromper de fichier. La question vient du `confirm` de l'outil ; s'il renvoie "" (sans risque), rien n'est
# demandé. Son « oui » à une question que Jarvis vient de poser sur cette action suffit (accords.deja_accorde).
TOUJOURS_DEMANDER = {"supprimer", "alimentation", "executer_powershell"}

def _weight(name: str) -> int:
    t = TOOLS.get(name)
    return len(description(t)) + len(str(t.params)) + 120 if t else 0


def pick(text: str, budget: int, keep=()) -> set[str] | None:
    """Les outils à donner à un modèle local pour cette demande, dans la limite de `budget` caractères.
    None = tous (ils tiennent). `keep` : outils déjà donnés ou utilisés dans la conversation, gardés s'il reste
    de la place (une liste stable évite au modèle de tout relire)."""
    if sum(_weight(n) for n in TOOLS) <= budget:
        return None
    order = [n for n in SOCLE if n in TOOLS] + familles(text)
    order += [n for n in TOOLS if n not in _CONNUS]   # extensions ajoutées par lui
    order += list(keep)
    out, used = set(), 0
    for n in order:
        if n in out or n not in TOOLS:
            continue
        w = _weight(n)
        if used + w > budget:
            continue
        out.add(n)
        used += w
    return out


def _coerce(value: Any, spec: dict) -> Any:
    """Les modèles envoient parfois 'true' ou '3' en texte : on remet le type annoncé par le schéma."""
    kind = spec.get("type")
    if isinstance(value, str):
        v = value.strip()
        if kind == "boolean":
            return v.lower() in ("true", "1", "oui", "yes", "vrai")
        if kind == "integer" and re.fullmatch(r"-?\d+(\.0+)?", v):
            return int(float(v))
        if kind == "number" and re.fullmatch(r"-?\d+([.,]\d+)?", v):
            return float(v.replace(",", "."))
        if kind == "array":
            import json
            try:
                parsed = json.loads(v)
                return parsed if isinstance(parsed, list) else [parsed]
            except ValueError:
                return [x.strip() for x in v.split(",") if x.strip()]
    if kind == "integer" and isinstance(value, float) and value.is_integer():
        return int(value)
    return value


_SYNONYMES = [set(g.split()) for g in (       # le même argument, dit autrement par le modèle (souvent en anglais)
    "query requete question recherche q search demande", "path chemin file fichier filename filepath file_path chemin_fichier",
    "name nom app application app_name logiciel appli titre", "text texte contenu content message corps body",
    "url adresse lien link", "subject sujet objet titre", "to destinataire a_qui recipient email", "location ville city lieu",
    "level niveau volume percent pourcentage valeur value", "time heure quand", "date jour day", "folder dossier directory repertoire",
    "expression calcul formule operation", "information fait info souvenir texte", "count nombre limit limite", "seconds secondes duree")]
_VERBEUX = {"langue", "language", "lang", "locale", "raison", "reason", "explication", "thought"}


def nom_proche(name: Any) -> str:
    """Le nom d'un outil écrit de travers par le modèle (« Volume », « functions.volume », « ouvrir-application »,
    « ouvrir_aplication ») ; rendu tel quel si aucun ne lui ressemble vraiment."""
    brut = str(name or "").strip()
    if brut in TOOLS:
        return brut
    n = re.split(r"[.:/]", _replie(brut).strip())[-1].strip().replace("-", "_").replace(" ", "_")
    if n in TOOLS:
        return n
    import difflib
    pres = difflib.get_close_matches(n, list(TOOLS), n=2, cutoff=0.88)
    return pres[0] if len(pres) == 1 or pres and n[:4] == pres[0][:4] != pres[1][:4] else brut


def _arranger(t: Tool, args: dict) -> dict:
    """Remet les noms d'arguments approchés (« query » pour « requete », « niveaux » pour « niveau ») quand un seul
    paramètre libre peut convenir ; le reste est laissé tel quel, et refusé comme avant avec la liste attendue."""
    import difflib
    out, inconnus = {k: v for k, v in args.items() if k in t.params}, [k for k in args if k not in t.params]
    for k in inconnus:
        v, n = args[k], _replie(k).strip().replace("-", "_").replace(" ", "_")
        libres = [p for p in t.params if p not in out and p not in args]
        va = lambda p: not (t.params[p].get("enum") and v not in t.params[p]["enum"]) and (
            (t.params[p].get("type") == "boolean") == isinstance(v, bool))
        choix = [p for p in libres if p == n]
        choix = choix or [p for p in libres if va(p) and difflib.SequenceMatcher(None, p, n).ratio() >= 0.85]
        choix = choix or [p for p in libres if va(p) and any(n in g and p in g for g in _SYNONYMES)]
        requis = [p for p in choix if p in t.required]
        choix = requis if len(requis) == 1 else choix
        if len(choix) == 1:
            out[choix[0]] = v
        elif n not in _VERBEUX and v not in ("", [], {}):       # commentaire du modèle, ou vide : sans effet, laissé de côté
            out[k] = v
    for p in t.required:                                # « volume(niveau=30) » : l'action est dite par l'argument donné
        if p not in out:
            dits = [k for k in out if k in (t.params[p].get("enum") or [])]
            if len(dits) == 1:
                out[p] = dits[0]
    return out


def execute(name: str, args: dict | None) -> Any:
    """Exécute un outil. Renvoie du texte, ou {"text":..., "image_b64":..., "media_type":...}."""
    trace = runtime.suivi
    t0, depth = time.monotonic(), getattr(_depth, "n", 0)
    _depth.n = depth + 1
    try:
        result = _execute(name, args)
    finally:
        _depth.n = depth
    text = result.get("text", "") if isinstance(result, dict) else str(result)
    ok = not text.startswith(("ERREUR", "Action annulée"))
    if not depth:                                   # un outil qui en appelle d'autres (refaire) compte une fois
        chrono.outil_nomme(time.monotonic() - t0, name, ok)
    if trace is not None:
        trace.append({"outil": name, "arguments": dict(args or {}), "ok": ok, **({"dans": depth} if depth else {})})      # dans : appelé par un autre outil
    if runtime.apres is not None and not depth:
        try:
            runtime.apres(name, dict(args or {}), ok, text, time.monotonic() - t0)
        except Exception:
            pass
    return result


ALIAS = {"recherche_web": "repondre_web"}      # anciens noms : procédures déjà apprises, habitudes du modèle


def _execute(name: str, args: dict | None) -> Any:
    name = ALIAS.get(name, name) if name not in TOOLS else name
    t = TOOLS.get(name)
    if t is None:
        mots = {m for m in _replie(name).split("_") if len(m) > 3}
        pres = [n for n in TOOLS if mots & set(n.split("_"))][:4]
        return f"ERREUR : outil inconnu '{name}'." + (f" Outils proches : {', '.join(pres)}." if pres else "")
    args = {k: v for k, v in (args or {}).items() if v is not None}
    if any(k not in t.params for k in args) or any(r not in args for r in t.required):
        args = _arranger(t, args)
    args = {k: _coerce(v, t.params.get(k) or {}) for k, v in args.items()}
    unknown = [k for k in args if k not in t.params]
    if unknown:
        return f"ERREUR : paramètres inconnus pour {name} : {', '.join(unknown)}. Attendus : {', '.join(t.params) or 'aucun'}."
    missing = [r for r in t.required if r not in args]
    if missing:
        return f"ERREUR : paramètres manquants : {', '.join(missing)}."
    if runtime.garde is not None:
        refusal = runtime.garde(name, args)
        if refusal:
            return refusal
    from .. import accords
    refusal = accords.refus(name, args)
    if refusal:
        runtime.log("accord", f"{name} : rien n'est parti sur Internet")
        return refusal
    try:
        posee = False
        if t.confirm and (t.always or name in TOUJOURS_DEMANDER and not accords.deja_accorde(name) or getattr(forcer, "on", False)
                          or runtime.config.get("securite", {}).get("confirmations", False)):
            question = t.confirm(args)
            detail = ""
            if isinstance(question, tuple):         # (question courte dite à voix haute, détail seulement affiché)
                question, detail = question
            posee = bool(question)
            if question and not (runtime.confirm(question, detail) if detail else runtime.confirm(question)):
                return ("Action annulée : il a refusé." if not t.always or name == "alimentation" else
                        "Action annulée : il n'est pas d'accord avec cette version. Demande-lui en quelques "
                        "mots ce qu'il veut changer, puis propose une nouvelle version.")
        if not posee:                               # 0.45 : ce qui ne se rattrape pas, ou qu'un texte lu a soufflé
            question = accords.question(name, args)
            if not question and t.confirm and getattr(forcer, "on", False) and accords.delicat(name):
                question = f"Hermes veut utiliser {name}. D'accord ?", ", ".join(f"{k} = {str(v)[:60]}" for k, v in args.items())
            question, detail = question if isinstance(question, tuple) else (question, "")
            if question and not (runtime.confirm(question, detail) if detail else runtime.confirm(question)):
                return "Action annulée : il a refusé."
        procedure, accorde.procedure = getattr(accorde, "procedure", False), name == "refaire" or getattr(accorde, "procedure", False)
        try:
            result = t.func(**args)
        except Exception as first:                  # panne réseau passagère sur un outil de lecture : 2e essai
            transient = any(k in type(first).__name__ for k in ("Timeout", "Connection", "ProxyError", "SSLError"))
            if not (transient and name in RETRY):
                raise
            import time
            time.sleep(1.5)
            result = t.func(**args)
        finally:
            accorde.procedure = procedure
        texte = str(result.get("text", "") if isinstance(result, dict) else result or "")
        if not texte.startswith("ERREUR"):
            accords.apres(name, args, texte)
        if isinstance(result, str) and result.startswith("ERREUR"):
            runtime.log("erreur", f"{name} : {result[:300]}")
        return result if result not in (None, "") else "OK"
    except Exception as exc:  # l'erreur est renvoyée au modèle pour qu'il s'adapte
        print(f"   [outil {name}] {type(exc).__name__}: {str(exc)[:200]}")
        runtime.log("erreur", f"{name} : {type(exc).__name__} : {str(exc)[:300]}")
        return f"ERREUR : {type(exc).__name__} : {exc}"
