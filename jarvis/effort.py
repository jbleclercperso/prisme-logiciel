"""Combien d'effort mérite cette phrase ? (0.45) Décidé sur les mots seuls, sans modèle, en moins d'une milliseconde.

VIF         ordre, fait, bavardage : la réponse part tout de suite.
NORMAL      conversation, avis, conseil, explication : le modèle répond de lui-même.
APPROFONDI  problème à résoudre, panne, achat, démarche, décision qui engage, comparaison pour choisir, « cherche une
            solution » : plusieurs recherches sont menées avant de répondre (approfondi.py).
« réfléchis bien », « prends ton temps », « creuse » forcent APPROFONDI ; « vite », « en deux mots » forcent VIF.
Au doute : NORMAL. Trente secondes de recherche pour rien coûtent plus cher qu'une réponse simple.
"""
from __future__ import annotations

import functools
import re
from dataclasses import dataclass

from .direct import fold

VIF, NORMAL, APPROFONDI = "vif", "normal", "approfondi"


@dataclass(frozen=True)
class Effort:
    niveau: str = NORMAL
    genre: str = ""             # panne | achat | demarche | decision | recherche | reflexion ; vide hors APPROFONDI
    force: str = ""             # « bien » ou « vite » : il l'a demandé lui-même
    urgence: str = ""           # ce qu'il faut savoir tout de suite (gaz, malaise, feu…), à glisser devant la question
    sans_sujet: bool = False    # « cherche une solution » : le sujet est dans les échanges d'avant


# --------------------------------------------------------------------------- il force lui-même
_BIEN = re.compile(
    r"\breflechis(?: y)?(?: (?:bien|a fond|vraiment|un peu|serieusement|deux secondes|avant de repondre))\b|^reflechis\b(?! a (?:ton|ta|tes)\b| pas\b| plus\b)|"
    r"\bprends? (?:bien )?(?:tout )?(?:ton|le) temps\b(?! (?:qu'il|de (?:manger|dormir)))|"
    r"\b(?:creuse|approfondis)(?: (?:bien|un peu|encore|ca|le sujet|la question|davantage|plus))*\W*$|\bcreuse (?:le sujet|la question|ca)\b|"
    r"\b(?:cherche|regarde|fouille|verifie|analyse|etudie|compare)(?: moi)? (?:ca )?(?:(?:tres |vraiment |plus )?(?:bien|serieusement)|a fond|en profondeur|partout)\b|"
    r"\b(?:va|vas) (?:plus loin|au fond des choses)\b|\bpese (?:bien )?(?:le|les) pour et (?:le|les) contre\b|"
    r"\b(?:fais|fait)(?: moi)? une? (?:vraie|bonne|grosse|serieuse) (?:recherche|analyse|etude)\b|"
    r"\b(?:recherche|analyse) (?:approfondie|serieuse|complete)\b|\brenseigne toi (?:bien|a fond|serieusement)\b")
_VITE = re.compile(
    r"^(?:vite|rapidement|en bref|bref)\b(?=[ ,])|\b(?:vite fait|en vitesse|rapido|en (?:un|deux|trois|quelques) mots?|en une (?:seule )?phrase|"
    r"fais (?:vite|court|bref)|sois (?:bref|breve|rapide)|(?:reponds|dis(?: moi)?|donne(?: moi)?)(?: moi)? (?:vite|rapidement|court|juste)|"
    r"juste (?:oui ou non|la reponse|le chiffre|un mot)|oui ou non|sans (?:les )?details?|pas (?:besoin )?(?:de|d') ?(?:details?|explications?)|"
    r"reponse (?:courte|rapide|breve)|brievement)\b|, ?vite ?(?:,|$)|\bvite s'il te plait\W*$")
_PAS_VITE = re.compile(r"\b(?:plus|moins|trop|aussi|si|tres|assez|le plus|pas) (?:vite|rapidement)\b")

# --------------------------------------------------------------------------- urgences : dites tout de suite, numéros sûrs
URGENCES = (
    (re.compile(r"\b(?:odeur|fuite|sent)\b.{0,14}\bgaz\b(?! d'echappement)|\bgaz\b.{0,10}\bfuit"),
     "odeur ou fuite de gaz : ne toucher ni interrupteur ni flamme, ouvrir les fenêtres, fermer le robinet de gaz, sortir, puis appeler "
     "de dehors Urgence sécurité gaz au 0 800 47 33 33 (gratuit, jour et nuit) ou les pompiers au 18"),
    (re.compile(r"\bne respire (?:plus|pas)|\brespire (?:plus|tres mal)\b|\bs'etouffe\b|\barret cardiaque|\binconsciente?\b|\bperdu connaissance|"
                r"\bconvuls|\bfait un avc\b|\binfarctus\b|\bbouche de travers|\b(?:mal|douleur|serre|oppress\w+) (?:a|dans|dans la|au) (?:la )?poitrine|"
                r"\bpoitrine qui (?:serre|fait mal)"),
     "urgence vitale possible : appeler le 15 ou le 112 tout de suite, avant tout le reste, et suivre ce que dit le médecin"),
    (re.compile(r"\b(?:avale|avalee|bu|boit|ingere|mange)\b.{0,45}\b(?:javel|destop|soude|deboucheur|medicaments?|cachets?|pile bouton|piles?|lessive|antigel|"
                r"mort aux rats|produit (?:menager|toxique|vaisselle|lave vaisselle)|pastille de lave)\b|\bchampignons?\b.{0,60}\b(?:vomi\w*|malades?|mal au ventre|veneneux|toxiques?|diarrhee)\b"),
     "intoxication possible : appeler le 15, ou le centre antipoison (01 40 05 48 48 à Paris, jour et nuit) ; ne pas faire vomir, ne rien "
     "donner à boire avant leur avis, garder l'emballage sous la main"),
    (re.compile(r"\b(?:y a|il y a|c'est) (?:le |un )?feu\b(?! (?:de|d'|tricolore|rouge|vert|orange))|\bincendie (?:chez|dans)|\bhuile (?:en feu|qui brule|a pris feu)|\ba pris feu\b|\bca crame\b"),
     "feu : sortir, fermer la porte derrière soi, appeler le 18 ou le 112 ; une friteuse ou une poêle en feu se couvre, jamais d'eau dessus"),
    (re.compile(r"\belectrocut|\bpris (?:une|la) (?:grosse )?decharge|\bpris le courant\b"),
     "électrisation : couper le courant avant de toucher la personne ; malaise, brûlure ou courant fort : le 15 ou le 18, même si elle semble aller bien"),
    (re.compile(r"\b(?:envie|idees?) (?:d'en finir|de mourir|de me (?:tuer|suicider|foutre en l'air)|suicidaires?)|\bme (?:suicider|tuer)\b|\bplus envie de vivre\b|\bfoutre en l'air\b(?=\W*$)"),
     "détresse : l'écouter, sans morale ni recette, rester avec lui dans la conversation, et lui donner le 3114, gratuit, jour et nuit "
     "(le 15 si le danger est immédiat)"),
)

# --------------------------------------------------------------------------- de quoi on parle
_TETE = re.compile(r"^(?:\W|(?:jarvis|dis|ecoute|euh+|hum+|bon|ben|bah|alors|ok|okay|et|mais|oui|non|allez|tiens|voila|donc|du coup|en fait|au fait|sinon|enfin|"
                   r"s'il te plait|stp|je me demandais|j'aimerais (?:bien )?savoir|je voudrais savoir|dis moi|tu sais|a ton avis|selon toi)(?!\w))+")
# légers : un avis suffit, jamais trente secondes de recherche
_LEGER = re.compile(r"\b(?:films?|series?|livres?|romans?|bd|manga|chansons?|musiques?|albums?|jeux?|jouets?|vins?|bieres?|aperos?|plats?|recettes?|desserts?|gateaux?|"
                    r"prenoms?|surnoms?|couleurs?|cadeaux?|tenues?|chemises?|robes?|coiffures?|titres?|blagues?|menus?|repas|pizzas?|pates|a manger|on mange|"
                    r"je mange|a boire|deguisements?|musee|resto|restaurant|sport a la tele|parfums? de glace)\b")
# ce PC et ses logiciels : le modèle a des outils pour regarder lui-même
_ICI = re.compile(r"\b(?:mon|le|ce|mes) (?:pc|ordi|ordinateur|disque|processus|onglets?|fichiers?|dossiers?|bureau|telechargements)\b(?!.{0,40}\b(?:ecran bleu|ecran noir|"
                  r"code|erreur|ne s'allume|s'allume pas|demarre pas|demarre plus|portable))|\b(?:comfyui|ollama|studio|spotify|chrome|vlc|ton micro|ta voix)\b")
# ses affaires, ou un site nommé : d'autres outils s'en chargent
_AFFAIRES = re.compile(r"\b(?:cherche|trouve|retrouve|regarde|fouille)\b.{0,30}\b(?:fichiers?|dossiers?|mails?|courriels?|photos?|documents?|factures?|devis|messages?|captures?|contacts?|notes?|agenda|pdf)\b|"
                       r"\bsur (?:le ?bon ?coin|amazon|vinted|ebay|cdiscount|la fnac|darty|leroy merlin|castorama|ikea|youtube|marketplace)\b")
_SUITE = re.compile(r"^(?:et|mais|ou|sinon|du coup|donc|et du coup|ok et)\b(?! (?:si|est ce que) (?:je|on))")      # suite de l'échange : elle a déjà le sujet en tête
# un ordre à exécuter ou un texte à écrire : ce n'est pas une recherche
_FAIRE = re.compile(r"^(?:ouvre|ferme|lance|relance|mets|met|remets|monte|baisse|coupe|augmente|diminue|joue|arrete|stoppe|envoie|reponds|ecris|redige|note|ajoute|supprime|efface|"
                    r"deplace|copie|colle|renomme|range|trie|imprime|telecharge|installe|clique|tape|affiche|programme|rappelle|reveille|retiens|memorise|oublie|annule|genere|"
                    r"cree|dessine|traduis|resume|calcule|convertis|lis|chante|corrige|reformule|eteins|allume|redemarre|verrouille|prends (?:une|des) (?:photo|capture|note)s?|"
                    r"passe|bascule|active|desactive|vide|libere|scanne|epelle|minuteur|rappel|(?:tu )?(?:peux|pourrais)(?: tu)? (?:ouvrir|fermer|lancer|mettre|envoyer|ecrire|monter|baisser|"
                    r"couper|imprimer|noter|ajouter|supprimer|telecharger|installer|traduire|resumer|m'ouvrir|me (?:lancer|mettre|rappeler)))\b")

_OBJET = (r"(?:chaudiere|chauffe eau|cumulus|ballon d'eau chaude|radiateurs?|robinets?|mitigeur|chasse d'eau|toilettes|wc|evier|lavabo|douche|baignoire|siphon|canalisations?|"
          r"tuyaux?|evacuation|lave linge|machine a laver|lave vaisselle|seche linge|frigo|refrigerateur|congelateur|four|plaques?|micro ondes?|hotte|aspirateurs?|cafetiere|"
          r"machine a cafe|bouilloire|poeles?|insert|cheminee|pompes? a chaleur|clim\w*|vmc|volets?|portail|porte (?:de garage|d'entree)|fenetres?|serrure|alarme|interphone|"
          r"tableau electrique|disjoncteur|prises?|interrupteurs?|ampoules?|lampes?|leds?|murs?|plafond|toit|toiture|gouttieres?|carrelage|parquet|peinture|joints?|facade|cave|"
          r"terrasse|dalle|fosse septique|puits|pompe|surpresseur|voiture|auto|moteur|batterie|embrayage|freins?|pneus?|demarreur|alternateur|camion|fourgon|utilitaire|moto|scooter|velo|"
          r"tondeuse|tronconneuse|debroussailleuse|remorque|bateau|hors bord|telephone|iphone|samsung|smartphone|tablette|ordinateur|pc|ecran|clavier|souris|imprimante|scanner|"
          r"box|livebox|freebox|wifi|internet|connexion|fibre|routeur|repeteur|tele|television|console|ps ?5|xbox|switch|casque|enceinte|barre de son|appareil photo|drone|windows|"
          r"carte graphique|disque dur|ssd|cle usb|piscine|spa|montre|lunettes|canape|matelas|chaudiere a granules)")
_JARDIN = r"(?:pelouse|gazon|haies?|arbres?|plantes?|tomates|tomatiers|rosiers?|potager|olivier|citronnier|laurier|pommier|cerisier|vigne|buis)"
_SYMPTOME = (r"(?:(?:ne |n')?(?:marche|fonctionne|demarre|allume|s'allume|s'ouvre|s'eteint|se ferme|ferme|se lance|chauffe|charge|imprime|vidange|essore|repond|capte|refroidit|tourne|coule|"
             r"s'evacue|se connecte|se vide|se remplit|tient|colle|pousse|reconnait|detecte|affiche)(?:nt)? (?:plus|pas|mal|rien)|"
             r"\bfuit|\bfuites?\b|\bgoutte|\bsuinte|\bdisjoncte|\bfait (?:tout )?(?:sauter|disjoncter)|\bsaute(?:nt)? (?:tout le temps|sans arret|toujours)|\bplante\b|\bbugge?|\bbloque|\bcoince|\bgrince|\bsiffle|"
             r"\bclaque\b|\bvibre|\bsurchauffe|\bchauffe (?:trop|beaucoup)|\bclignote|\bcodes? (?:d'|de )?(?:erreurs?|defauts?)|\baffiche (?:une erreur|un code|le code|[a-z]{0,3} ?\d+|err)|\berreur [a-z]{0,3} ?\d+|"
             r"\becran (?:bleu|noir)|\ben panne\b|\bfait (?:un|du) (?:\w+ )?bruit|\bs'eteint (?:tout|toute|au bout|toutes|sans|des|en plein)|\bs'arrete (?:tout|toute|au bout|toutes|sans|en plein)|\bmoisi|\bmoisissures?|\bhumidite|"
             r"\binfiltration|\bbouchee?s?\b|\bfissure|\brouille|\bjauni|\bse decolle|\bcloque|\bperd (?:de la pression|de l'eau|de l'huile|la connexion)|\brame\b|\btombe en panne|\bne sort (?:plus|pas)|\breste(?:nt)? (?:froide?|bloquee?|allumee?|ouverte?|fermee?)s?\b|\bredemarre (?:tout|toute|sans|toutes|en boucle)|\bcale\b)")
_APPEL = re.compile(r"\bque faire\b|\bquoi faire\b|\b(?:je|on) (?:dois |peux )?fai(?:s|t|re) (?:quoi|comment)\b|\bcomment (?:je |on |tu )?(?:fai(?:s|t|re)|regler|reparer|resoudre|repare|regle|m'y prendre|m'en sortir|"
                    r"eviter|enlever|virer|debloquer|deboucher|arreter|savoir|m'en debarrasse)|\bd'ou (?:ca|cela) (?:vient|peut venir|pourrait venir)|\bca vient d'ou|\bpourquoi\b|\bune idee\b|\baide moi\b|\bm'aider\b|"
                    r"\bqu'est ce (?:que c'est|qui se passe|que ca (?:peut|pourrait) etre|que je (?:peux|dois|devrais|fais|pourrais))|\bc'est quoi (?:le probleme|la cause|a ton avis)|\bc'est quoi$|\bsolutions?\b|"
                    r"\btu ferais quoi\b|\ba ton avis\b|\bc'est grave\b|\bca peut etre quoi\b|\btu (?:sais|saurais) (?:pourquoi|comment|ce que|d'ou|si)|\bce que c'est\b|\bj'ai un (?:gros |petit |serieux |vrai )?(?:souci|probleme) (?:avec|de|sur|d')|"
                    r"\bon a un (?:souci|probleme) (?:avec|de|sur|d')")
_PANNE = re.compile(rf"\b{_OBJET}\b.{{0,60}}{_SYMPTOME}|{_SYMPTOME}.{{0,40}}\b{_OBJET}\b|\becran bleu\b|\bcodes? (?:d'|d )?(?:erreurs?|defauts?)\b|\b(?:erreur|code) (?:0x|[a-z]{{1,3}} ?\d)|"
                    rf"\b{_JARDIN}\b.{{0,50}}\b(?:jaunissent|jaunit|meurt|meurent|crevent?|seche(?:nt)?|malades?|taches|pucerons?|pourri\w*|ne (?:pousse|donne|fleurit)\w* (?:plus|pas))")
_FLEAU = re.compile(r"\b(?:moisissures?|humidite|salpetre|merule|infiltrations?|fourmis|cafards|punaises de lit|termites|rats|souris|taupes|frelons|guepes|mites)\b")
_SOUCI = re.compile(r"\bj'ai un (?:gros |petit |serieux |vrai )?(?:souci|probleme) (?:avec|de|sur) (?:mon|ma|mes|le|la|les|l'|un|une|notre|nos)? ?\w{3,}")
_REPARER = re.compile(rf"\bcomment (?:(?:je |on )?(?:peux |peut |pourrais )?|faire pour )(?:regler|reparer|resoudre|deboucher|debloquer|depanner|demonter|purger|etancher|reboucher|remettre en route)\b.{{0,40}}\b{_OBJET}\b|"
                      r"\bcomment (?:se )?(?:debarrasser|enlever|eliminer|traiter)\b.{0,30}\b(?:moisissures?|humidite|salpetre|mousse|fourmis|cafards|rats|souris|taupes|punaises|mites|guepes|frelons|termites|rouille)")

_CHOIX = (r"(?:acheter|choisir|prendre|investir|me conseilles?|conseilles? tu|tu conseilles?|recommandes?|me recommandes?|vaut mieux|vaut il mieux|il me faut|il me faudrait|me faudrait il)")
_ACHAT = re.compile(
    rf"\b(?:quel(?:le)?s?|quoi comme)\b.{{0,70}}\b{_CHOIX}\b|\b{_CHOIX}\b.{{0,15}}\b(?:quoi comme|quel(?:le)?s?|comme)\b \w+|"
    r"\b(?:le|la|les|quel est le|quelle est la) meilleure?s? .{3,60}\b(?:pour|a moins de|sous les|autour de|rapport qualite|du moment|en ce moment|cette annee)\b|"
    r"\b(?:avec un |mon |j'ai un )?budget (?:de |d'environ |max(?:imum)? (?:de )?|c'est )?\d|\b(?:a|pour|en dessous de|sous) (?:moins de )?\d[\d ]* ?(?:euros?|€|balles)\b.{0,40}\b(?:quoi|quel|conseil)|"
    r"\brapport qualite ?/? ?prix\b|\b(?:ca |est ce que ca |il |elle )?(?:vaut|valent|vaut il|vaut elle) (?:le coup|la peine|vraiment le coup)\b.{0,50}\b(?:d'acheter|de prendre|d'investir|de changer|de payer|d'installer|de passer)")
# « je veux remplacer ma chaudière » ouvre une discussion ; avec « tu me conseilles quoi » ou un budget, il attend une réponse
_PROJET = re.compile(r"\bje (?:cherche|veux|voudrais|vais|pense|dois|compte)(?: a| m')? ?(?:acheter|m'acheter|racheter|changer de|remplacer|investir dans)\b")
_QUOI = re.compile(r"\bquoi\b|\bquel(?:le)?s?\b|\blequel|\blaquelle|\bconseil|\bbudget\b|\bune idee\b|\baide|\bmieux\b|\bvaut\b")
_BIENS = re.compile(rf"\b(?:{_OBJET}|voitures?|maison|appartement|portable|pc portable|ordinateur portable|cartes? graphiques?|processeur|ram|perceuse|visseuse|scie|ponceuse|poncer|perforateur|compresseur|groupe electrogene|"
                    r"generateur|panneaux? solaires?|isolant|isolation|laine de (?:verre|roche|bois)|granules|pellets|bois de chauffage|matelas|sommier|canape|poussette|siege auto|electrique|hybride|diesel|essence|gps|forfait|abonnement|"
                    r"box|operateur|assurance|mutuelle|banque|credit|pret|placement|livret|assurance vie|per\b|bourse|robot|tondeuse robot|cuisine equipee|chaussures? de (?:securite|marche|randonnee|course)|sac a dos|tente|camera|"
                    r"cameras? de surveillance|alarme|nas|onduleur|imprimante 3d|micro|chaise de bureau|bureau assis|trottinette|casque|montre connectee|friteuse|robot cuisine|climatiseur|deshumidificateur|purificateur|adoucisseur|"
                    r"fournisseur d'(?:electricite|energie|acces)|fenetres|double vitrage|store|pergola|carport|abri de jardin|piscine|peinture|parquet|carrelage|revetement|enduit|logiciel|antivirus|vpn|hebergeur)s?\b")
_DEMARCHE = re.compile(
    r"\bcomment (?:je |on )(?:conteste|resilie|declare|renouvelle|me fais rembourser|recupere (?:ma|mon) (?:caution|argent|depot))\b|\b(?:contester|resilier)\b.{0,40}\bcomment\b|"
    r"\b(?:comment|quoi faire pour|que faire pour|je dois faire quoi pour|on fait comment pour)\b.{0,25}\b(?:contester|resilier|declarer|obtenir|renouveler|refaire (?:ma|mon|mes|une)|immatriculer|porter plainte|reclamer|"
    r"se faire rembourser|me faire rembourser|annuler (?:un|une|mon|ma)|transferer|creer (?:une|mon|ma) (?:entreprise|micro|auto|societe|association|sci)|beneficier|toucher|percevoir|divorcer|heriter|"
    r"faire (?:une|ma) (?:reclamation|demande|declaration)|demander (?:une|un|mon|ma|la|le|des)|donner (?:mon|ma) (?:preavis|demission)|recuperer (?:ma|mon) (?:caution|depot|argent))\b|"
    r"\b(?:quelles?|quels?)(?: sont| est)?(?: les| la| le| mes| l')? ?(?:demarches?|papiers?|justificatifs?|aides?|droits|recours|obligations?|delais? (?:legal|de)|pieces? a fournir|formulaires?|subventions?)\b|"
    r"\b(?:ai je|j'ai|est ce que j'ai|a t on|on a|il a|elle a|avons nous) (?:bien )?(?:le )?droit (?:de|a|au|aux|d').{0,40}\b(?:refus\w+|heures? sup\w*|conges?|absence|arret|salaire|primes?|licenci\w+|travailler|repos|rembours\w+|garantie|retract\w+|aides?|chomage|retraite|construire|louer|sous louer|filmer|enregistrer|jours? feries?|pause|indemnites?|allocations?|rsa|apl|cloture|arbres?|percer|bruler|expuls\w+|augmenter|garder (?:la|ma) caution|avocat|formation|teletravail|dedommag\w+|resili\w+|entrer|couper)|\bil a le droit$|\b(?:est ce que je peux|puis je|je peux) (?:refuser|exiger|contester|resilier|retenir|deduire|me retracter|demander un remboursement|rompre)\b|"
    r"\b(?:faut il|il faut|est ce qu'il faut|est ce que j'ai besoin d'|j'ai besoin d'|ai je besoin d')(?: avoir)? ?(?:un|une|des|faire une?|demander une?) (?:permis|declaration|autorisation|notaire|assurance|attestation|architecte|expert|avocat|huissier|diagnostic|etude)\b|"
    r"\b(?:mon|ma|mes|notre|le|la|l') ?(?:ancien(?:ne)?|nouvel(?:le)?|nouveau|futur\w*)? ?(?:employeur|patron|proprietaire|proprio|locataire|voisin|assurance|assureur|banque|syndic|bailleur|garagiste|artisan|operateur|vendeur)\b.{0,60}\b(?:refuse|veut pas|ne veut|m'oblige|me demande|me reclame|ne repond|a le droit|me doit|ne me rembourse|rend pas|facture)\b")
_HESITE = re.compile(
    r"\btu (?:ferais|choisirais) quoi\b(?=.*\ba ma place\b)|\bje (?:ne )?sais (?:pas|plus) (?:si je (?:dois|devrais|fais bien|prends|garde|repare|change|vends|loue|achete|accepte)|quoi (?:choisir|decider|prendre)|lequel|laquelle)|\bj'hesite (?:entre|a |a\b|encore)|\bje me demande si (?:je (?:dois|devrais|ferais|fais)|on (?:doit|devrait|ferait|fait)|ca vaut|il vaut|c'est)\b|"
    r"\b(?:est ce que |tu crois que |tu penses que |faut il que )(?:je (?:dois|devrais|ferais mieux de)|on (?:doit|devrait|ferait mieux de))\b|\b(?:dois je|devrais je|je devrais|je ferais mieux de)\b|"
    r"\bil (?:vaut|vaudrait) mieux\b|\bc'est (?:rentable|interessant|une bonne idee|raisonnable) (?:de|d')|"
    r"\bje (?:le |la |les )?(?:repare|garde|vends|loue|achete|change|prends|accepte|signe|refais|remplace)\b.{0,60}\bou (?:bien )?(?:je|j'|plutot|un|une|neuf|neuve|d'occasion)\b|"
    r"\b(?:faut il|vaut il mieux|est ce qu'il vaut mieux|il vaut mieux)\b.{3,70}\bou\b|\bque choisir entre\b|\b(?:choisir|decider|trancher) entre\b")
_ENJEU = re.compile(rf"\b(?:{_OBJET}|voitures?|maison|appart(?:ement)?|chauffage|isolation|travaux|credit|pret|emprunt|banque|assurance|mutuelle|travail|boulot|emploi|poste|cdi|cdd|metier|formation|reconversion|entreprise|"
                    r"micro entreprise|statut|associe|client|devis|artisan|euros?|€|balles|investi\w*|placement|epargne|bourse|crypto|immobilier|locati(?:on|f)|louer|loyer|demenage\w*|abonnement|forfait|panneaux solaires|electrique|"
                    r"ecole|college|lycee|universite|etudes|creche|nounou|retraite|heritage|donation|divorce|garde des enfants|operation|avocat|notaire|terrain|construire|extension|veranda|piscine|camping car|chien|"
                    r"proposition d'embauche|offre)\b")
_COMPARE = re.compile(r"\b(?:compare|comparer|comparatif|comparaison|lequel|laquelle|le meilleur entre|mieux entre|choisir entre)\b")
_POUR_CHOISIR = re.compile(r"\b(?:choisir|prendre|acheter|mieux|conseil\w*|prix|tarifs?|rentable|interessant|vaut|pour (?:moi|nous|ma|mon|la maison|chauffer|un usage))\b")
_AIDE = re.compile(r"\baide(?:s|r)?(?: moi| nous)? (?:a |pour )(?:resoudre|regler|reparer|depanner|choisir|decider|trancher|trouver (?:une solution|un moyen|la cause|d'ou|comment|un bon)|diagnostiquer|negocier|contester|economiser|reduire (?:ma|mes|la|les)|"
                   r"comprendre (?:pourquoi (?:mon|ma|mes|le|la)|d'ou|ce qui (?:cloche|se passe|ne va pas))|y voir plus clair|m'en sortir|faire (?:le|un) (?:bon )?choix)\b")
_CHERCHE = re.compile(
    r"\b(?:cherche|chercher|recherche|trouve|trouver|fouille|regarde|regarder|va (?:me )?(?:chercher|voir|fouiller|regarder)|vois|renseigne toi)\b.{0,30}\b(?:une? |des |la |les |l')?(?:solutions?|explications?|pistes?|cause|d'ou (?:ca|cela) vient|"
    r"ce que (?:ca peut etre|les gens (?:en )?(?:disent|pensent|conseillent))|comment (?:faire|regler|reparer|resoudre|on (?:fait|repare|regle)|s'en debarrasser)|(?:des |les )?(?:avis|retours|temoignages|conseils) (?:sur|de|a propos))|"
    r"\brenseigne toi\b(?: (?:sur|a propos|pour)|$)|\btrouve(?: moi)? (?:une|la|des) solutions?\b")
_SUR_LE_NET = re.compile(r"\b(?:cherche|regarde|fouille|va voir|va chercher|verifie|trouve)\b.{0,60}\b(?:sur (?:internet|le net|le web|google|les forums)|en ligne)\b")
_FOND = re.compile(r"\b(?:comment|pourquoi|solutions?|avis|conseils?|comparatifs?|meilleure?s?|retours|que faire|quoi faire|les gens)\b")
# « cherche une solution », « creuse », « va voir sur internet » : le sujet est dans ce qui vient d'être dit
_VIDES = set("jarvis va vas voir chercher cherche cherches trouve trouver regarde regarder fouille creuse approfondis reflechis bien fond serieusement prends ton temps le la les l un une des du de d sur internet net web google forums "
             "ligne en a au aux pour moi ca cela y solution solutions reponse reponses et alors ok oui bon stp s'il te plait plus loin encore mieux sujet question fais fait recherche recherches vraie bonne grosse approfondie serieuse "
             "complete tu peux pourrais me m il plait savoir si que qu'est ce qui dit on disent gens avis conseils la dessus idee idees autre autres dessus s renseigne toi aide aider probleme mon ce cet cette vraiment un peu davantage avant repondre "
             "deux secondes repond reponds s'il merci je veux voudrais comment faire quoi verifie analyse etudie compare partout".split())

# --------------------------------------------------------------------------- faits et bavardage : tout de suite
_FAIT = re.compile(r"^(?:quel(?:le)?s? (?:est|sont|etait|heure|jour|age|temps|taille|annee|date|capitale|distance)|qui (?:est|a|etait|sont|joue|chante|c'est)|quand (?:est|a|sort|commence|finit|c'est)|combien|ou (?:est|se trouve|c'est|sont)|"
                   r"c'est quoi (?:la|le|l'|deja)|ca (?:s'ecrit|se dit|veut dire) |comment (?:on dit|ca s'ecrit|s'appelle|on ecrit)|en quelle annee|il est quelle heure|on est quel jour)\b|^(?:il|elle|ils|elles|ca)\b.{0,14}\bcombien\b")
_AVIS = re.compile(r"\b(?:tu (?:penses|en penses|preferes|crois|ferais|prendrais|choisirais|trouves)|t'en penses|ton avis|a ton avis|selon toi|pourquoi|explique|conseil|difference|comment (?:ca marche|fonctionne|on fait)|meilleure?)\b")
_CAUSETTE = re.compile(r"^(?:salut|coucou|bonjour|bonsoir|hello|hey|yo|merci|bonne nuit|ca va|comment (?:ca )?vas? tu|comment ca va|ca roule|quoi de neuf|tu (?:es|t'es) la|t'es la|a demain|super|genial|nickel|parfait|cool|haha|lol|mdr|bravo|"
                       r"je t'aime bien)\b|^c'est (?:gentil|drole|cool|bien|bon|super|genial)$")


def _sans_sujet(f: str) -> bool:
    return not [w for w in re.findall(r"[a-z']+", f) if len(w) > 2 and w not in _VIDES]


def _genre(f: str, demande: bool) -> str:
    """Le genre de demande qui mérite une recherche, ou « »."""
    leger = bool(_LEGER.search(f))
    if _AFFAIRES.search(f):
        return ""
    if _CHERCHE.search(f) or (_SUR_LE_NET.search(f) and (_FOND.search(f) or _sans_sujet(f))):
        return "" if leger and not _APPEL.search(f) else (
            "panne" if _PANNE.search(f) else "demarche" if _DEMARCHE.search(f) else "achat" if _ACHAT.search(f) else "recherche")
    if _ICI.search(f):
        return ""
    a_lui = demande and re.search(r"\b(?:mon|ma|mes|notre|nos|le|la|les|l'|j'ai|on a)(?=\b|\w)", f)     # « un PC bloqué » : question générale
    if _HESITE.search(f) and _ENJEU.search(f) and len(f.split()) >= 6 and not leger:
        return "decision"
    if (_PANNE.search(f) and (a_lui or _APPEL.search(f))) or (_FLEAU.search(f) and _APPEL.search(f) and re.search(r"\bj'ai\b|\bon a\b|\by a\b|\bdes\b|\bcomment (?:je|on)\b", f)) or _REPARER.search(f) or (_SOUCI.search(f) and (demande or re.search(_SYMPTOME, f))):
        return "panne"
    if _DEMARCHE.search(f):
        return "demarche"
    if leger:
        return ""
    if (_ACHAT.search(f) or _PROJET.search(f) and _QUOI.search(f)) and (_BIENS.search(f) or re.search(rf"\d ?(?:euros?|€|balles)\b.*\b{_CHOIX}\b|\b{_CHOIX}\b.*\d ?(?:euros?|€|balles)\b|\bqualite ?/? ?prix\b", f)):
        return "achat"
    if _COMPARE.search(f) and _BIENS.search(f) and _POUR_CHOISIR.search(f):
        return "achat"
    if _AIDE.search(f):
        return "decision" if re.search(r"\b(?:choisir|decider|trancher|choix)\b", f) else "recherche"
    return ""


@functools.lru_cache(maxsize=64)
def juger(phrase: str) -> Effort:
    """L'effort que mérite la phrase de JB (sans les blocs que le coeur glisse devant)."""
    brut = " ".join(str(phrase or "").replace("’", "'").split())
    f = " ".join(re.sub(r"[?!.…;:\"()]+|\bjarvis\b", " ", fold(brut)).split()).strip(" ,")
    if not f:
        return Effort(VIF)
    if brut.startswith("[") or len(brut) > 1500:            # consigne interne, texte collé
        return Effort(NORMAL)
    urgence = next((dit for motif, dit in URGENCES if motif.search(f)), "")
    if urgence:
        return Effort(VIF, urgence=urgence)
    coeur = _TETE.sub("", f).strip(" ,") or f
    if _VITE.search(f) and not (_PAS_VITE.search(f) and not re.search(r"\b(?:vite fait|en (?:deux|trois|quelques) mots)\b", f)):
        return Effort(VIF, force="vite")
    if _FAIRE.match(coeur) and not (_BIEN.search(f) and not re.match(r"(?:ouvre|ferme|lance|mets|envoie)\b", coeur)):
        return Effort(VIF)
    if _BIEN.search(f) and not _AFFAIRES.search(f):
        genre = _genre(f, True) or ("recherche" if re.search(r"\brecherche\b|\bcherche\b|\brenseigne|\bfouille\b|\binternet\b", f) else "reflexion")
        return Effort(APPROFONDI, genre, force="bien", sans_sujet=_sans_sujet(f))
    genre = _genre(f, "?" in brut)
    if genre and genre != "recherche" and _SUITE.match(f) and len(f.split()) <= 16 and not _SUR_LE_NET.search(f):
        genre = ""
    if genre:
        return Effort(APPROFONDI, genre, sans_sujet=_sans_sujet(f))
    from . import gardes
    if gardes.nature(brut) == "action":
        return Effort(VIF)
    mots = len(coeur.split())
    if _CAUSETTE.match(coeur) and mots <= 7 or (_FAIT.match(coeur) and mots <= 14 and not _AVIS.search(coeur)) or mots <= 2:
        return Effort(VIF)
    return Effort(NORMAL)
