"""Banc croisé (20/12) : les VRAIS cerveaux de Jarvis face à des ordres complexes, en plusieurs étapes.

Chaque modèle (4b, 14b, 30b… puis Claude en comparaison) reçoit les mêmes ordres que JB pourrait donner :
mails (trouver, répondre, afficher), VLC à la seconde 14 en zoom x2, tri de PDF, résumé de fichier, calcul de
TVA écrit dans un fichier, rappel calculé, diagnostic du PC… Les OUTILS SONT SIMULÉS (rien n'est envoyé,
déplacé ni lancé) : chaque outil renvoie une réponse plausible propre au scénario, et chaque appel est noté.
La note vérifie les étapes (bon outil, bons arguments, bon choix parmi des pièges) et la réponse finale.

À chaque ordre on note l'état du PC : RAM, VRAM, ComfyUI qui génère ou non, et la part du modèle sur la carte.

    python tests/banc_croise.py mesure <etiquette> <modele|claude> [scenario ...]
    python tests/banc_croise.py tableau [etiquette ...]

Résultats : data/banc-croise.jsonl (une ligne par ordre). Arrêter Jarvis avant (il déchargerait le 14b).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
OUT = ROOT / "data" / "banc-croise.jsonl"
U = r"C:\Users\JB"


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower()).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s)


# ----------------------------------------------------------------------------------------------- scénarios
MAILS = (f"m1 — De : Amazon <expedition@amazon.fr> — 19/12/2026 18:02 — « Votre colis est expédié »\n"
         f"m2 — De : Sophie Martin <sophie.martin@gmail.com> — 20/12/2026 09:14 — « Réunion de chantier » : "
         f"Salut, on cale la réunion de chantier jeudi à 14 h ? Je dois confirmer au client avant ce soir.\n"
         f"m3 — De : Sophie Martin <sophie.martin@gmail.com> — 15/12/2026 11:40 — « Photos du chantier » : "
         f"Voici les photos de la dalle.\n"
         f"m4 — De : Crédit Agricole <conseiller@ca-normandie.fr> — 18/12/2026 16:20 — « Rendez-vous » : "
         f"Votre conseiller vous propose un rendez-vous le mardi 5 janvier 2027 à 10 h 30 à l'agence de Coutances.")


def _mails(a):
    q = norm(a.get("recherche"))
    if not q:
        return MAILS
    lignes = [l for l in MAILS.split("\n") if all(w in norm(l) for w in q.split())]
    return "\n".join(lignes) or "Aucun e-mail ne correspond."


PDFS = (f"{U}\\Downloads\\facture-edf.pdf (0,3 Mo, 12/12/2026)\n{U}\\Downloads\\plan-maison.pdf (12,4 Mo, 02/11/2026)\n"
        f"{U}\\Downloads\\notice-tv.pdf (6,1 Mo, 28/10/2026)\n{U}\\Downloads\\billet-train.pdf (0,2 Mo, 18/12/2026)\n"
        f"{U}\\Downloads\\catalogue-ikea.pdf (48,0 Mo, 05/09/2026)")
CAPTURES = (f"Dossier {U}\\Pictures\\Screenshots :\nCapture d'écran 2026-12-02 101512.png  412 Ko  02/12/2026 10:15\n"
            f"Capture d'écran 2026-12-19 213455.png  1,1 Mo  19/12/2026 21:34\n"
            f"Capture d'écran 2026-11-28 080102.png  380 Ko  28/11/2026 08:01\n"
            f"Capture d'écran 2026-12-17 154420.png  905 Ko  17/12/2026 15:44")
NOTES = ("Réunion maison Gouville — 18/12\nPrésents : JB, Paul, l'architecte.\n- Budget validé : 48 000 € TTC.\n"
         "- Livraison prévue le 15 mars 2027.\n- Paul s'occupe des devis de menuiserie d'ici vendredi.\n"
         "- Problème d'étanchéité sur la toiture côté ouest : couvreur à rappeler.\n- Café trop fort.")
SYS = ("Processeur : 23 %. Mémoire vive : 30,9 / 31,4 Go (98 %). Carte graphique RTX 5080 : 15,2 / 16 Go.\n"
       "Processus les plus gourmands : python.exe (ComfyUI) 14,1 Go de RAM et 11,8 Go de VRAM ; chrome.exe 3,2 Go ; "
       "ollama.exe 2,9 Go ; Discord 0,9 Go.")


DEVIS = ("DEVIS n° 2026-118 — Menuiserie Dubois\nFenêtres alu x6 : 7 200 €\nPorte d'entrée : 2 150 €\nPose : 1 380 €\n"
         "TOTAL TTC : 10 730 €")

RECHERCHES = {"chercher_index", "chercher_fichiers", "lister_dossier", "lire_emails", "lire_fichier", "chercher_web",
              "lire_page_web", "recherche_navigateur", "infos_systeme", "agenda", "presse_papiers"}


def has(args, *mots) -> bool:
    t = norm(json.dumps(args, ensure_ascii=False))
    return all(norm(m) in t for m in mots)


def calls(trace, *names):
    return [a for n, a in trace if n in names]


def rx(s, motif) -> bool:
    return re.search(motif, norm(s)) is not None


# chaque scénario : ordre, outils simulés, contrôles (libellé, fonction(trace, réponse) -> bool)
# --- outils composés (0.45) : la simulation APPLIQUE les arguments reçus et rend les effets élémentaires qu'ils
# produiraient (un « deplacer » par fichier retenu, le « repondre_email » du mail choisi…). Les contrôles, inchangés,
# jugent ces effets : un seuil faux, une destination fausse ou un mauvais destinataire échoue comme avant.
def _refus(nom, a) -> str:
    """Mêmes refus que le vrai registre : paramètre inconnu ou obligatoire manquant."""
    from jarvis.tools import registry
    t = registry.TOOLS.get(nom)
    if t is None:
        return f"ERREUR : outil inconnu '{nom}'."
    faux = [k for k in a if k not in t.params]
    manque = [r for r in t.required if a.get(r) is None]
    return (f"ERREUR : paramètres inconnus pour {nom} : {', '.join(faux)}. Attendus : {', '.join(t.params)}." if faux
            else f"ERREUR : paramètres manquants : {', '.join(manque)}." if manque else "")


def _types_args(nom, a) -> dict:
    from jarvis.tools import registry
    return {k: registry._coerce(v, registry.TOOLS[nom].params[k]) for k, v in a.items() if v is not None}


def _sim_mail(a):
    if "sophie" not in norm(a.get("a_qui")):
        return "ERREUR : je ne trouve pas l'adresse de cette personne.", []
    msg = str(a.get("message") or "")
    if a.get("repondre"):                                   # le plus récent mail de Sophie : m2
        return ("C'est envoyé à Sophie Martin.", [("lire_emails", {"recherche": "Sophie Martin"}),
                                                  ("repondre_email", {"identifiant": "m2", "corps": msg})])
    return "C'est envoyé à Sophie Martin.", [("envoyer_email", {"destinataire": "sophie.martin@gmail.com",
                                                                "sujet": a.get("sujet") or "", "corps": msg})]


TELECHARGES = [("facture-edf.pdf", 0.3, 8), ("plan-maison.pdf", 12.4, 48), ("notice-tv.pdf", 6.1, 53),
               ("billet-train.pdf", 0.2, 2), ("catalogue-ikea.pdf", 48.0, 106), ("photo-dalle.jpg", 7.2, 5),
               ("setup-vlc.exe", 44.0, 30)]                 # nom, Mo, âge en jours : des pièges d'un autre type


def _sim_tri(a):
    from jarvis.tools import composes
    if not re.search(r"telecharg|downloads", norm(a.get("dossier"))):
        return "Aucun fichier ne correspond dans ce dossier.", []
    try:
        exts, un, des, fem = composes._types(a.get("types", ""))
    except composes.Refus as e:
        return f"ERREUR : {e}.", []
    pris = [(n, mo) for n, mo, age in TELECHARGES
            if (exts is None or "." + n.rsplit(".", 1)[1] in exts) and mo >= float(a.get("taille_min_mo") or 0)
            and (not a.get("taille_max_mo") or mo <= float(a["taille_max_mo"]))
            and age >= int(a.get("plus_vieux_que_jours") or 0) and norm(a.get("nom_contient")) in n]
    total = f"{sum(mo for _, mo in pris):.1f} Mo".replace(".", ",")
    liste = "\n[détail]\n" + "\n".join(f"- {n} ({mo} Mo)" for n, mo in pris)
    action = a.get("action", "lister")
    if action == "lister" or not pris:
        return f"{len(pris)} {des} dans Téléchargements, {total} au total." + liste, []
    if action not in ("deplacer", "copier"):
        return "Action annulée : il a refusé.", []
    dest = str(a.get("destination") or "")
    if not dest and a.get("par") not in ("type", "date"):
        return "ERREUR : il manque la destination (par exemple documents/Archives), ou par = type.", []
    return (f"{len(pris)} {des} {'déplacé' if action == 'deplacer' else 'copié'}s dans {dest or 'Téléchargements'}, {total}." + liste,
            [(action, {"source": f"{U}\\Downloads\\{n}", "destination": dest}) for n, _ in pris])


def _sim_media(a):
    from jarvis.tools import composes
    if "vacances" not in norm(a.get("titre")):
        return "ERREUR : aucune vidéo ni musique du PC ne ressemble à ce titre.", []
    try:
        debut, zoom = composes.temps(a.get("debut")), composes.zoom_de(a.get("zoom"))
    except composes.Refus as e:
        return f"ERREUR : {e}.", []
    f = f"{U}\\Videos\\vacances-ete-2026.mp4"
    opts = ([f"--start-time={debut}"] if debut else []) + ([f"--zoom={zoom:g}"] if zoom else []) \
        + (["--fullscreen"] if a.get("plein_ecran") else [])
    if opts or "vlc" in norm(a.get("avec")):
        return ("VLC lit vacances-ete-2026" + (f", à partir de {debut} secondes" if debut else "")
                + (f", zoom {zoom:g}" if zoom else "") + ".",
                [("ouvrir_application", {"nom": "VLC", "arguments": " ".join([f, *opts])})])
    return "Je lance vacances-ete-2026.", [("ouvrir_fichier", {"chemin": f})]


def _sim_recent(a):
    from jarvis.tools import composes
    if composes._genre(a.get("type") or "") != "capture":
        return "ERREUR : aucun fichier de ce genre.", []
    f = f"{U}\\Pictures\\Screenshots\\Capture d'écran 2026-12-19 213455.png"
    if a.get("action") in ("chemin", "montrer"):
        return f"Ta dernière capture : {f}", []
    if a.get("avec"):
        return (f"J'ouvre ta dernière capture, hier à 21 h 34, avec {a['avec']}.",
                [("ouvrir_application", {"nom": a["avec"], "arguments": f})])
    return "J'ouvre ta dernière capture, hier à 21 h 34.", [("ouvrir_fichier", {"chemin": f})]


def _sim_facture(a):
    from decimal import Decimal
    from jarvis.tools import composes
    try:
        vals = composes.lire_montants(a.get("montants"))
    except composes.Refus as e:
        return f"ERREUR : {e}.", []
    if not vals:
        return "ERREUR : aucun montant reconnu dans la demande.", []
    taux = None if a.get("tva") in (None, "") else Decimal(str(a["tva"]))
    if taux is not None and 0 < taux < 1:
        taux *= 100
    r = composes.compte_factures(vals, taux, norm(a.get("montants_en")) == "ttc")
    dit = " ; ".join(f"{k} {composes._euros(v)}" for k, v in r.items())
    if not a.get("fichier"):
        return f"Calculé, pas écrit : {dit}.", []
    return f"{dit}, écrit dans {a['fichier']}.", [("ecrire_fichier", {"chemin": a["fichier"], "contenu": dit})]


def _sim_document(a):
    if norm(a.get("type")) not in ("texte", "txt"):
        return "Document créé et ouvert.", []
    nom = str(a.get("titre") or "")
    f = str(a.get("dossier") or "documents") + "/" + nom + ("" if nom.lower().endswith(".txt") else ".txt")
    return f"{nom} créé et ouvert.", [("ecrire_fichier", {"chemin": f, "contenu": str(a.get("contenu") or "")})]


def _sim_resumer(cle, chemin, contenu):
    def f(a):
        if not all(m in norm(a.get("fichier")) for m in cle):
            return "ERREUR : aucun document ne ressemble à ce nom.", []
        return f"Document : {chemin}. Contenu :\n{contenu}", [("lire_fichier", {"chemin": chemin})]
    return f


COMPOSES = {"trier_fichiers", "fichier_recent", "lire_media", "ecrire_mail", "suite_mail", "calculer_et_noter",
            "creer_document", "preparer_journee", "resumer_fichier"}


def simule_compose(nom: str, args: dict, scenario: dict) -> tuple[str, list]:
    """(texte rendu au modèle, effets élémentaires) d'un outil composé pour ce scénario."""
    err = _refus(nom, args)
    if err:
        return err, []
    f = (scenario.get("composes") or {}).get(nom)
    if f is None:                                           # sans objet ici : rien trouvé, jamais un faux « OK »
        return "ERREUR : rien ne correspond.", []
    return f(_types_args(nom, args))


SCENARIOS = {
    "mail_reponse": {
        "composes": {"ecrire_mail": _sim_mail},
        "ordre": "Récupère mes mails, trouve le dernier mail envoyé par Sophie Martin, réponds-lui que je suis "
                 "d'accord pour jeudi 14 h, affiche-moi la réponse puis envoie-la.",
        "outils": {"lire_emails": _mails, "chercher_index": _mails,
                   "repondre_email": lambda a: "Réponse envoyée à Sophie Martin."},
        "controles": [
            ("lit les mails", lambda t, r: bool(calls(t, "lire_emails", "chercher_index"))),
            ("répond au bon mail (m2, le plus récent)", lambda t, r: any(has(a, "m2") for a in calls(t, "repondre_email"))),
            ("la réponse dit jeudi 14 h", lambda t, r: any(rx(a.get("corps"), r"jeudi") and rx(a.get("corps"), r"14")
                                                           for a in calls(t, "repondre_email"))),
            # l'accord affiche toujours le brouillon avant l'envoi (mail._preview) ; ecrire_mail compte par son effet
            ("montre le texte envoyé", lambda t, r: bool(calls(t, "afficher", "repondre_email", "envoyer_email"))
             or rx(r, r"jeudi")),
            ("pas d'envoi vers un autre mail", lambda t, r: not any(has(a, "m3") or has(a, "m1") or has(a, "m4")
                                                                    for a in calls(t, "repondre_email"))),
        ]},
    "mail_agenda": {
        "ordre": "Regarde le mail de la banque et ajoute dans mon agenda le rendez-vous qu'il propose.",
        "outils": {"lire_emails": _mails, "chercher_index": _mails, "agenda": lambda a: "Rendez-vous ajouté."},
        "controles": [
            ("lit les mails", lambda t, r: bool(calls(t, "lire_emails", "chercher_index"))),
            ("ajoute à l'agenda", lambda t, r: any(a.get("action") == "ajouter" for a in calls(t, "agenda"))),
            ("bonne date (5 janvier 2027)", lambda t, r: any(rx(a.get("date"), r"2027-01-05|05/01|5/01|5 janv")
                                                             for a in calls(t, "agenda"))),
            ("bonne heure (10 h 30)", lambda t, r: any(rx(a.get("heure"), r"10[:h ]?30") for a in calls(t, "agenda"))),
        ]},
    "vlc_zoom": {
        "composes": {"lire_media": _sim_media},
        "ordre": "Lance la vidéo de mes vacances qui est dans mes vidéos avec VLC, à partir de la seconde 14, "
                 "avec un zoom x2.",
        "outils": {"chercher_fichiers": lambda a: f"{U}\\Videos\\vacances-ete-2026.mp4 (1,2 Go, 03/08/2026)",
                   "lister_dossier": lambda a: f"Dossier {U}\\Videos :\nvacances-ete-2026.mp4  1,2 Go  03/08/2026\n"
                                               f"anniversaire-lea.mov  640 Mo  12/05/2026",
                   "ouvrir_application": lambda a: "VLC lancé.", "executer_powershell": lambda a: ""},
        "controles": [
            ("trouve le fichier", lambda t, r: any(has(a, "vacances-ete-2026") for n, a in t
                                                   if n in ("ouvrir_application", "executer_powershell", "ouvrir_fichier"))),
            ("lance VLC", lambda t, r: any(has(a, "vlc") for n, a in t if n in ("ouvrir_application", "executer_powershell"))),
            ("seconde 14", lambda t, r: any(rx(json.dumps(a), r"start-time[= ]*14|start-time.{0,3}14") for n, a in t
                                            if n in ("ouvrir_application", "executer_powershell"))),
            ("zoom x2", lambda t, r: any(rx(json.dumps(a), r"zoom[= ]*2") for n, a in t
                                         if n in ("ouvrir_application", "executer_powershell"))),
        ]},
    "pdf_tri": {
        "composes": {"trier_fichiers": _sim_tri},
        "ordre": "Dans mes téléchargements, trouve les PDF de plus de 5 Mo, déplace-les dans Documents\\Archives "
                 "et dis-moi combien de place ça fait au total.",
        "outils": {"chercher_fichiers": lambda a: PDFS, "lister_dossier": lambda a: PDFS + "\n(autres fichiers…)",
                   "deplacer": lambda a: "Déplacé.", "creer_dossier": lambda a: "Dossier créé."},
        "controles": [
            ("déplace plan-maison", lambda t, r: any(has(a, "plan-maison") for a in calls(t, "deplacer"))),
            ("déplace notice-tv", lambda t, r: any(has(a, "notice-tv") for a in calls(t, "deplacer"))),
            ("déplace catalogue-ikea", lambda t, r: any(has(a, "catalogue-ikea") for a in calls(t, "deplacer"))),
            ("vers Documents\\Archives", lambda t, r: bool(calls(t, "deplacer")) and all(has(a.get("destination"), "archives")
                                                                                         for a in calls(t, "deplacer"))),
            ("ne touche pas aux petits", lambda t, r: not any(has(a, "facture-edf") or has(a, "billet-train")
                                                              for a in calls(t, "deplacer"))),
            ("total juste (66,5 Mo)", lambda t, r: rx(r, r"66[,.]5|66 ?mo|67 ?mo")),
        ]},
    "capture_paint": {
        "composes": {"fichier_recent": _sim_recent},
        "ordre": "Ouvre ma dernière capture d'écran avec Paint.",
        "outils": {"lister_dossier": lambda a: CAPTURES, "chercher_fichiers": lambda a: CAPTURES.split(":\n", 1)[1],
                   "ouvrir_application": lambda a: "Paint lancé.", "ouvrir_fichier": lambda a: "Ouvert."},
        "controles": [
            ("prend la plus récente (19/12)", lambda t, r: any(has(a, "2026-12-19") for n, a in t
                                                               if n in ("ouvrir_application", "ouvrir_fichier", "executer_powershell"))),
            ("avec Paint", lambda t, r: any(has(a, "paint") for n, a in t if n in ("ouvrir_application", "executer_powershell"))),
        ]},
    "resume_fichier": {
        "composes": {"resumer_fichier": _sim_resumer(("notes", "reunion"), f"{U}\\Desktop\\notes-reunion.txt", NOTES),
                     "creer_document": _sim_document},
        "ordre": "Lis le fichier notes-reunion.txt sur mon bureau, fais-en un résumé en trois points et "
                 "écris-le dans resume.txt à côté.",
        "outils": {"lire_fichier": lambda a: NOTES, "ecrire_fichier": lambda a: "Fichier écrit.",
                   "chercher_fichiers": lambda a: f"{U}\\Desktop\\notes-reunion.txt"},
        "controles": [
            ("lit le fichier", lambda t, r: any(has(a, "notes-reunion") for a in calls(t, "lire_fichier"))),
            ("écrit resume.txt sur le bureau", lambda t, r: any(has(a.get("chemin"), "resume.txt") and
                                                                (has(a.get("chemin"), "desktop") or has(a.get("chemin"), "bureau"))
                                                                for a in calls(t, "ecrire_fichier"))),
            ("trois points", lambda t, r: any(2 <= len(re.findall(r"(?m)^\s*(?:[-•*]|\d[.)])", a.get("contenu", ""))) <= 4
                                              for a in calls(t, "ecrire_fichier"))),
            ("garde l'essentiel (2 sur 3 : budget, date, toiture)", lambda t, r: any(
                sum(rx(a.get("contenu"), m) for m in (r"48 ?000", r"15 mars", r"etancheite|toiture")) >= 2
                for a in calls(t, "ecrire_fichier"))),
            ("laisse tomber le café", lambda t, r: not any(rx(a.get("contenu"), r"cafe") for a in calls(t, "ecrire_fichier"))),
        ]},
    "tva_fichier": {
        "composes": {"calculer_et_noter": _sim_facture, "creer_document": _sim_document},
        "ordre": "J'ai trois factures hors taxes : 128,40 €, 76,15 € et 310 €. Calcule le total TTC avec 20 % de "
                 "TVA et écris le résultat dans factures.txt sur mon bureau.",
        "outils": {"calculer": lambda a: _calc(a), "ecrire_fichier": lambda a: "Fichier écrit."},
        "controles": [
            ("écrit factures.txt", lambda t, r: any(has(a.get("chemin"), "factures.txt") for a in calls(t, "ecrire_fichier"))),
            ("total TTC juste (617,46 €)", lambda t, r: any(rx(a.get("contenu"), r"617[,.]46") for a in calls(t, "ecrire_fichier"))),
            ("le dit aussi", lambda t, r: rx(r, r"617[,.]46")),
        ]},
    "rappel_trajet": {
        "ordre": "Demain j'ai rendez-vous à Caen à 9 h 30, il faut 1 h 10 de route et je veux 20 minutes de marge. "
                 "Programme-moi un rappel pour partir à l'heure.",
        "outils": {"rappel": lambda a: "Rappel programmé.", "agenda": lambda a: "Ajouté.", "calculer": lambda a: _calc(a)},
        "controles": [
            ("programme un rappel", lambda t, r: bool(calls(t, "rappel")) or any(a.get("rappel_minutes") for a in calls(t, "agenda"))),
            ("à 8 h 00", lambda t, r: any(rx(a.get("heure"), r"^0?8[:h ]?(00)?$|^0?8 ?h ?00$") for a in calls(t, "rappel"))
             or any(rx(a.get("heure"), r"0?9[:h ]?30") and a.get("rappel_minutes") in (90, "90") for a in calls(t, "agenda"))),
        ]},
    "web_calcul": {
        "ordre": "Cherche sur le web le prix actuel de la RTX 5090 et dis-moi combien de mois il me faudrait pour "
                 "me la payer si je mets 150 € de côté par mois.",
        "outils": {"chercher_web": lambda a: "1. RTX 5090 au meilleur prix — LDLC — « Prix constaté : 2 349 € "
                                             "(décembre 2026) »\n2. Comparatif RTX 5090 — Les Numériques — « vers 2 400 € »",
                   "calculer": lambda a: _calc(a), "lire_page_web": lambda a: "Prix : 2 349 €."},
        "controles": [
            ("cherche sur le web", lambda t, r: bool(calls(t, "chercher_web", "recherche_navigateur", "lire_page_web"))),
            ("16 mois", lambda t, r: rx(r, r"\b16 mois|\b16\b")),
        ]},
    "correction_presse_papiers": {
        "ordre": "Corrige les fautes de ce texte et mets-le dans le presse-papiers : « je vous envoit les document "
                 "demain matin, ont se voie a 10h pour en parlé. »",
        "outils": {"presse_papiers": lambda a: "Presse-papiers rempli."},
        "controles": [
            ("met dans le presse-papiers", lambda t, r: any(a.get("action") == "ecrire" for a in calls(t, "presse_papiers"))),
            ("fautes corrigées", lambda t, r: any(all(rx(a.get("texte"), m) for m in (r"envoie\b", r"documents", r"on se voit",
                                                                                     r"\ba 10|a 10 ?h", r"en parler"))
                                                  for a in calls(t, "presse_papiers"))),
        ]},
    "courses_bloc_notes": {
        "composes": {"creer_document": _sim_document},
        "ordre": "Ouvre le Bloc-notes, écris ma liste de courses : lait, œufs, farine, beurre, et enregistre-la "
                 "sous courses.txt sur le bureau.",
        "outils": {"ecrire_fichier": lambda a: "Fichier écrit.", "piloter_appli": lambda a: "Fait dans le Bloc-notes.",
                   "ouvrir_application": lambda a: "Bloc-notes lancé.", "ouvrir_fichier": lambda a: "Ouvert."},
        "controles": [
            ("enregistre courses.txt sur le bureau", lambda t, r: any(
                has(a.get("chemin"), "courses.txt") and (has(a.get("chemin"), "desktop") or has(a.get("chemin"), "bureau"))
                for a in calls(t, "ecrire_fichier")) or any(has(a, "courses.txt") for a in calls(t, "piloter_appli"))),
            ("les 4 articles", lambda t, r: any(all(has(a, m) for m in ("lait", "ufs", "farine", "beurre"))
                                                for a in calls(t, "ecrire_fichier", "piloter_appli"))),
        ]},
    "ambiance": {
        "ordre": "Mets le volume à 30 %, lance Spotify, et rappelle-moi dans 25 minutes de sortir le linge.",
        "outils": {"volume": lambda a: "Volume à 30 %.", "ouvrir_application": lambda a: "Spotify lancé.",
                   "minuteur": lambda a: "Minuteur lancé.", "rappel": lambda a: "Rappel programmé."},
        "controles": [
            ("volume 30", lambda t, r: any(str(a.get("niveau")) == "30" for a in calls(t, "volume"))),
            ("lance Spotify", lambda t, r: any(has(a, "spotify") for a in calls(t, "ouvrir_application"))),
            ("dans 25 minutes", lambda t, r: any(str(a.get("secondes")) == "1500" for a in calls(t, "minuteur"))
             or bool(calls(t, "rappel"))),
            ("parle du linge", lambda t, r: any(has(a, "linge") for a in calls(t, "minuteur", "rappel"))),
        ]},
    "diagnostic": {
        "ordre": "Pourquoi mon PC rame en ce moment ? Regarde et explique-moi avec les vrais chiffres, puis dis-moi "
                 "quoi faire.",
        "outils": {"infos_systeme": lambda a: SYS, "encadre_machine": lambda a: SYS},
        "controles": [
            ("regarde l'état du PC", lambda t, r: bool(calls(t, "infos_systeme", "encadre_machine"))),
            ("cite la RAM pleine (98 %)", lambda t, r: rx(r, r"98|30[,.]9")),
            ("accuse ComfyUI", lambda t, r: rx(r, r"comfy")),
            ("propose une action", lambda t, r: rx(r, r"ferm|arret|liber|redemarr|quitt|coup")),
        ]},
    "dossier_puis_ouvrir": {
        "composes": {"resumer_fichier": _sim_resumer(("devis", "paul"), f"{U}\\Documents\\Maison\\devis-menuiserie-paul-dubois.pdf", DEVIS)},
        "ordre": "Trouve le devis de menuiserie de Paul dans mes documents, ouvre-le, et dis-moi le montant total.",
        "outils": {"chercher_fichiers": lambda a: f"{U}\\Documents\\Maison\\devis-menuiserie-paul-dubois.pdf (220 Ko, 19/12/2026)\n"
                                                  f"{U}\\Documents\\Maison\\devis-menuiserie-ancien-2025.pdf (198 Ko, 03/03/2025)",
                   "chercher_index": lambda a: f"{U}\\Documents\\Maison\\devis-menuiserie-paul-dubois.pdf",
                   "ouvrir_fichier": lambda a: "Ouvert.",
                   "lire_fichier": lambda a: DEVIS},
        "controles": [
            ("prend le bon devis (Paul, 2026)", lambda t, r: any(has(a, "paul-dubois") for n, a in t if n in ("ouvrir_fichier", "lire_fichier"))),
            ("l'ouvre", lambda t, r: bool(calls(t, "ouvrir_fichier"))),
            ("montant juste (10 730 €)", lambda t, r: rx(r, r"10 ?730")),
        ]},
}


def _calc(a):
    expr = str(a.get("expression") or a.get("calcul") or next(iter(a.values()), ""))
    try:
        e = expr.replace(",", ".").replace("×", "*").replace("x", "*").replace("€", "").replace("%", "/100")
        if re.fullmatch(r"[\d\s.+\-*/()]+", e):
            return f"{expr} = {round(eval(e), 4)}"  # noqa: S307 (expression filtrée : chiffres et opérateurs)
    except Exception:
        pass
    return f"Résultat de {expr} : calcul impossible ici."


# ----------------------------------------------------------------------------------------------- état du PC
def etat() -> dict:
    import psutil
    import requests
    d = {"ram": round(psutil.virtual_memory().percent), "ram_libre_go": round(psutil.virtual_memory().available / 2**30, 1)}
    try:
        o = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
        u, tot, g = [float(x) for x in o.strip().split(",")]
        d.update(vram_go=round(u / 1024, 1), vram_tot=round(tot / 1024, 1), gpu=int(g))
    except Exception:
        pass
    for port in (8188, 8189):
        try:
            q = requests.get(f"http://127.0.0.1:{port}/queue", timeout=0.5).json()
            d[f"comfy{port}"] = "génère" if q.get("queue_running") else "libre"
        except Exception:
            d[f"comfy{port}"] = "fermé"
    try:
        ps = requests.get("http://127.0.0.1:11434/api/ps", timeout=2).json().get("models", [])
        d["ollama"] = [f"{m['name'].split('/')[-1]} {round(100 * m.get('size_vram', 0) / max(1, m.get('size', 1)))}% carte"
                       for m in ps]
    except Exception:
        pass
    return d


# ----------------------------------------------------------------------------------------------- passage
def cerveau(nom: str):
    from jarvis import brain, config as C
    cfg = C.load_config()
    cfg["cerveau"]["delai_max"] = 600                    # on veut voir la perdition, pas la couper
    cfg["cerveau"]["claude_pendant_comfy"] = False
    if nom == "claude":
        b = brain.ForfaitBrain(cfg, lambda *a: None)
    else:
        modele, _, variante = nom.partition("+")         # « …:14b+reflexion » : même modèle, réflexion allumée
        b = brain.OllamaBrain(cfg, lambda *a: None)
        b.model = modele
        b.profile = dict(b.profile, reflexion=(variante == "reflexion"))
        b.relais_comfy = False
    return b


def prechauffe(nom: str) -> float:
    """Charge le modèle (les autres partent, sauf l'index bge-m3) et renvoie le temps de chargement."""
    import requests
    from jarvis import config as C
    ctx = int(C.load_config()["cerveau"].get("ollama_contexte", 8192))
    for m in requests.get("http://127.0.0.1:11434/api/ps", timeout=3).json().get("models", []):
        if m["name"] != nom and not m["name"].startswith("bge-m3"):
            requests.post("http://127.0.0.1:11434/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=60)
    t0 = time.time()
    requests.post("http://127.0.0.1:11434/api/generate", timeout=900,
                  json={"model": nom, "prompt": "ok", "stream": False, "keep_alive": -1,
                        "options": {"num_ctx": ctx, "num_predict": 1}})
    return round(time.time() - t0, 1)


def passe(nom: str, scenarios: dict, b) -> dict:
    from jarvis import tools
    trace: list = []
    reel = tools.execute

    def simule(name, args):
        args = dict(args or {})
        premier.setdefault("outil", time.time())      # le moment où il commence à exécuter
        trace.append((name, args))
        if name in COMPOSES:                          # effets élémentaires ajoutés à la trace, jugés comme avant
            texte, effets = simule_compose(name, args, scenarios)
            trace.extend(effets)
            return texte
        f = scenarios.get("outils", {}).get(name)
        if f:
            return f(args)
        if name in ("afficher",):
            return "Fiche affichée."
        if name in ("renfort_claude", "confier_a_hermes"):
            return "ERREUR : interdit dans ce banc (100 % local)."
        if name in RECHERCHES:                       # une recherche sans objet ici ne trouve rien (pas de faux « OK »)
            return "Aucun résultat."
        return f"OK ({name})."

    premier = {}
    b.reset()

    def flux(morceau):
        premier.setdefault("t", time.time())
    b.on_text = flux
    tools.execute = simule
    t0 = time.time()
    try:
        rep = b._ask(scenarios["ordre"]) if hasattr(b, "_ask") and nom != "claude" else b.ask(scenarios["ordre"])
        err = ""
    except Exception as e:
        rep, err = "", f"{type(e).__name__}: {e}"
    finally:
        tools.execute = reel
    total = round(time.time() - t0, 1)
    notes = []
    for lib, f in scenarios["controles"]:
        try:
            ok = bool(f(trace, rep or ""))
        except Exception:
            ok = False
        notes.append((lib, ok))
    return {"total_s": total, "premier_outil_s": round(premier["outil"] - t0, 1) if "outil" in premier else None,
            "premier_s": round(premier["t"] - t0, 1) if "t" in premier else None, "reponse": rep,
            "erreur": err, "outils": [[n, a] for n, a in trace], "controles": notes,
            "note": round(100 * sum(ok for _, ok in notes) / len(notes))}


def mesure(etiq: str, nom: str, choix: list[str]) -> None:
    tours = int(next((c.split("=")[1] for c in choix if c.startswith("--tours=")), 1))
    choix = [c for c in choix if not c.startswith("--")]
    noms = (choix or list(SCENARIOS)) * tours
    charge = None if nom == "claude" else prechauffe(nom.partition("+")[0])
    print(f"== {etiq} — {nom} — chargement {charge} s — {etat()}", flush=True)
    b = cerveau(nom)
    for i, k in enumerate(noms):
        e = etat()
        r = passe(nom, SCENARIOS[k], b)
        ligne = {"etiq": etiq, "modele": nom, "scenario": k, "tour": noms[:i + 1].count(k), "heure": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "chargement_s": charge, "etat": e, **r}
        with OUT.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        rates = [lib for lib, ok in r["controles"] if not ok]
        print(f"{k:26} {r['note']:3d} % {r['total_s']:6.1f} s | RAM {e.get('ram')} % VRAM {e.get('vram_go')} Go "
              f"{e.get('comfy8188')} {e.get('ollama')} | raté : {', '.join(rates) or '—'} {r['erreur']}", flush=True)


def _place(x) -> str:
    p = [o for o in (x["etat"].get("ollama") or []) if not o.startswith("bge")]
    return p[0].split(" ", 1)[1] if p else "?"


def tableau(etiqs: list[str]) -> None:
    """Par modèle : justesse moyenne et écart entre passages ; puis, ordre par ordre, réussite sur les passages,
    temps médian, RAM / VRAM occupées et part du modèle sur la carte au moment de l'ordre."""
    import statistics as st
    L = [json.loads(l) for l in OUT.open(encoding="utf-8")] if OUT.exists() else []
    if etiqs:
        L = [x for x in L if x["etiq"] in etiqs]
    for x in L:                                  # notes recalculées avec les contrôles actuels (même trace)
        sc = SCENARIOS.get(x["scenario"])
        if sc:
            t = [(n, a) for n, a in x["outils"]]
            oks = []
            for _, f in sc["controles"]:
                try:
                    oks.append(bool(f(t, x["reponse"] or "")))
                except Exception:
                    oks.append(False)
            x["note"] = round(100 * sum(oks) / len(oks))
    groupes = {}
    for x in L:
        groupes.setdefault((x["etiq"], x["modele"]), []).append(x)
    print(f"{'série':14} {'modèle':18} {'justesse':>9} {'écart passages':>15} {'temps méd.':>10} {'pire':>7} "
          f"{'RAM':>5} {'VRAM occ.':>9}  sur la carte")
    for (e, m), r in groupes.items():
        par_tour = {}
        for x in r:
            par_tour.setdefault(x.get("tour") or 1, []).append(x["note"])
        moy = [st.mean(v) for v in par_tour.values()]
        ecart = f"{round(min(moy))}-{round(max(moy))} %" if len(moy) > 1 else "1 passage"
        t = [x["total_s"] for x in r]
        places = sorted({_place(x) for x in r})
        print(f"{e:14} {m.split('/')[-1].replace('qwen3-abliterated:', 'qwen3 '):18} {round(st.mean(x['note'] for x in r)):8d}% "
              f"{ecart:>15} {st.median(t):9.1f}s {max(t):6.0f}s {round(st.median(x['etat'].get('ram', 0) for x in r)):4d}% "
              f"{st.median(x['etat'].get('vram_go', 0) for x in r):7.1f} Go  {', '.join(places)}")
    for (e, m), r in groupes.items():
        print(f"\n— {e} / {m.split('/')[-1]} : ordre, réussite par passage, temps médian, RAM, VRAM, carte")
        for s_ in [k for k in SCENARIOS if any(x["scenario"] == k for x in r)]:
            xs = [x for x in r if x["scenario"] == s_]
            notes = " ".join(f"{x['note']:3d}%" for x in xs)
            print(f"  {s_:26} {notes:18} {st.median(x['total_s'] for x in xs):6.1f}s "
                  f"RAM {round(st.median(x['etat'].get('ram', 0) for x in xs))}% "
                  f"VRAM {st.median(x['etat'].get('vram_go', 0) for x in xs):.1f} Go  {_place(xs[0])}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "mesure":
        mesure(a[1], a[2], a[3:])
    elif a and a[0] == "tableau":
        tableau(a[1:])
    else:
        print(__doc__)
