"""Jarvis apprend tout seul (0.45) : ce que le modèle a réussi une fois se refait ensuite sans lui, en quelques millisecondes.

- Raccourcis : une demande réussie par des outils (aucune erreur au bout, pas de correction de JB dans la minute) est
  gardée : phrase → actions. La même demande, ou une formulation vraiment équivalente (habitudes_texte.py), repart sans
  modèle. Ce qui varie (durée, nombre, heure, jour, nom) est recalculé à chaque fois, et libre après deux exemples.
- Jamais en direct : envois, suppressions, paiements, commandes, réponses à des questions, tout résultat trouvé ce
  jour-là (page, « dernier » fichier). Ce qui demande un accord le demande toujours.
- « Non, pas ça » : l'association est retirée, et l'action qui suit prend sa place. Une phrase qui change de sens à chaque
  fois n'est plus apprise. Ce qui ne ressert jamais s'efface.
- Ses mots (« la compta », « le truc de vidéo ») : surnoms posés sur la carte du PC (carte_pc) ou gardés ici, donnés au
  modèle seulement quand la phrase les contient.
- Ses habitudes : ce qu'il ouvre, à quelle heure, dans quel ordre ; départage deux candidats, propose UNE fois une routine.

Tout est dans data/habitudes.json, petit et lisible ; ce qui est retiré reste récupérable. Relié à l'existant : carte_pc
(surnoms), savoir (les routines acceptées sont des procédures), souvenirs (fil de fond), journal.log (départ)."""
from __future__ import annotations

import atexit
import datetime as dt
import functools
import inspect
import json
import os
import re
import threading
import time
from pathlib import Path

from . import config as _config
from . import direct
from . import habitudes_texte as T
from .direct import Order, fold, key

FICHIER = "habitudes.json"
CHEMIN: Path | None = None              # remplacés dans les essais
_maintenant = dt.datetime.now
_existe = os.path.exists

MINUTE = 60                             # secondes sans correction avant qu'une réussite soit gardée
CORRIGE = 90                            # secondes pendant lesquelles « non, pas ça » vise la dernière action
SUITE = 180                             # secondes pendant lesquelles l'action d'après remplace celle qu'il a refusée
MAX = {"appris": 300, "mots": 150, "usage": 150, "suites": 100, "jours": 12, "retires": 20, "bloques": 60}
OUBLI = 60                              # jours : une association jamais resservie s'efface
VECTEUR_S = 0.12                        # secondes au plus pour demander au modèle de sens
SEUILS = {"libre": (0.93, 1), "exact": (0.955, 2)}      # ressemblance, réussites déjà vues : pour une formulation proche
SEUIL_SENS = 0.90                       # ressemblance de sens (vecteurs), seulement pour ouvrir ou afficher

_verrou = threading.RLock()
_etat: dict = {"d": None, "stat": None, "version": 0, "index": None, "dernier": None, "corrige": None, "demande": "", "sale": 0.0,
               "tour": 0.0, "sens": {}}
_garde = threading.local()              # .n > 0 : on rejoue déjà un raccourci, pas de raccourci dans le raccourci

# --------------------------------------------------------------------------- ce qui peut se rejouer
# outil[:actions] | risque | argument=genre… ; tout ce qui n'est pas là ne se rejoue JAMAIS sans le modèle.
# libre : ouvrir, afficher, régler ; exact : formulation presque identique ; accord : l'accord est demandé à chaque fois.
# genres : cle (valeur fixe), nom, lieu (chemin), url, texte (ce qu'il dit), message (annonce), nombre, duree, heure,
# jour, valeur, non (l'argument doit être absent).
_TABLE = """
ouvrir_application|libre|nom=nom arguments=non
ouvrir_fichier|libre|chemin=lieu
ouvrir_url|libre|url=url
carte_pc:ouvrir,fermer|libre|nom=nom genre=cle chemin=non
recherche_navigateur|libre|requete=texte site=cle
fichier_recent|libre|type=cle dossier=cle action=cle avec=cle
lire_media|libre|titre=texte debut=texte zoom=texte plein_ecran=cle avec=cle
media|libre|action=cle
volume|libre|action=cle niveau=nombre
fermer_application|exact|nom=nom force=non
fenetres:activer,reduire,agrandir,fermer|exact|titre=nom
geste:gauche,droite,agrandir,reduire,restaurer,plein_ecran,quitter_plein_ecran,autre_ecran,aller_a,cote_a_cote,bureau,remettre_fenetres|libre|valeur=nom
geste:fermer_fenetre,onglet_nouveau,onglet_fermer,onglet_rouvrir,actualiser,zoom_plus,zoom_moins,zoom_normal,debut,fin,descendre,monter|exact|valeur=valeur
numeros:montrer,cacher,grille|libre|numero=non
capture_ecran|libre|enregistrer=cle fenetre=nom
encadre_meteo|libre|ville=nom quand=quand
encadre_agenda|libre|quand=quand
encadre_taches|libre|
encadre_machine|libre|
plus_gros_dossiers|libre|nombre=nombre
plus_gros_fichiers|libre|nombre=nombre chemin=lieu
preparer_journee|libre|quand=quand
titres_du_jour|libre|rubrique=cle nombre=nombre
studio_app:ouvrir,suivi,choisir_lora,demarrer_comfy|libre|prompt=non want=cle lora=non recherche=non duree=non ensuite=non
maison:allumer,eteindre,basculer,ouvrir,fermer,lecture,pause,suivant,precedent,activer,regler,chaine,source|libre|appareil=nom valeur=valeur
tele:allumer,eteindre,volume_plus,volume_moins,muet,volume,chaine,chaine_suivante,chaine_precedente,application,source,lecture,pause,lecture_pause,stop,suivant,precedent,avance,recul,accueil,retour,menu,guide|libre|valeur=valeur repetitions=nombre
minuteur|libre|secondes=duree message=message
rappel|exact|heure=heure message=message jour=jour
taches:ajouter|exact|texte=texte
agenda:ajouter|exact|titre=texte date=jour heure=heure lieu=texte rappel_minutes=nombre
reglage_windows:luminosite,mode_sombre,page_parametres|libre|valeur=valeur
reglage_windows:wifi|exact|valeur=valeur
reglage_windows:vider_corbeille|accord|valeur=non
reglages:changer|exact|reglage=reglage valeur=valeur
profil_modele:changer|exact|profil=cle
projet:ouvrir|exact|nom=nom texte=non dossier=non
outil_perso:ouvrir|libre|nom=nom demande=non
piloter_appli:faire|exact|appli=nom ordre=texte
refaire|exact|nom=cle valeurs=non
ressources:liberer|libre|cible=cle
liberer_carte_graphique|libre|
alimentation:verrouiller|exact|minutes=non
alimentation:veille,eteindre,redemarrer|accord|minutes=nombre
ecrire_mail|accord|a_qui=nom message=texte sujet=non repondre=cle
imprimer|accord|chemin=lieu
trier_fichiers:deplacer,copier|exact|dossier=cle types=cle taille_min_mo=nombre taille_max_mo=nombre plus_vieux_que_jours=nombre nom_contient=texte destination=cle par=cle sous_dossiers=cle
creer_document|exact|type=cle titre=texte contenu=non dossier=cle ouvrir=cle
"""
OUTILS: dict[str, list] = {}
for _l in _TABLE.strip().splitlines():
    _nom, _risque, _args_ = _l.split("|")
    _nom, _, _acts = _nom.partition(":")
    OUTILS.setdefault(_nom, []).append((set(_acts.split(",")) if _acts else None, _risque, dict(x.split("=") for x in _args_.split())))
_CHOIX = {"reglage_windows": "reglage"}                     # l'argument qui dit quoi faire, quand ce n'est pas « action »
OUVRIR = {"ouvrir_application", "ouvrir_fichier", "ouvrir_url", "carte_pc"}
FERMER = {"fermer_application", "fenetres"}
_TATONNE = OUVRIR | {"fichier_recent", "lire_media", "chercher_fichiers", "lister_dossier", "studio_app", "chercher_index"}
NEUTRES = {"memoriser", "attendre", "notification"}         # à côté de la demande : ne changent pas ce qu'elle veut dire
_NOMME = {"maison", "tele", "lire_media", "ecrire_mail", "outil_perso", "projet"}      # l'outil vérifie lui-même le nom donné
_REPETE = {"volume", "media", "tele", "geste"}              # redire la même chose y est normal
_REGLAGES_NON = {"cerveau", "confirmations", "mot_de_reveil", "ordres_directs", "appellation", "ville"}
# il a lu dehors avant d'agir : l'adresse vient de là, pas de lui
_DEHORS = {"chercher_web", "repondre_web", "lire_page_web", "lire_emails", "emails_a_traiter", "voir_ecran", "lire_fichier", "chercher_index", "titres_du_jour"}
_SERRURE = re.compile(r"\b(?:serrure|verrou|porte|portail|garage|alarme|coffre|cle|clef)s?\b")
_TERMINE = set("rappel minuteur est sont termine terminee fini finie pret prete prets temps ecoule heure c'est voila il y".split())


def _spec(outil: str, a: dict) -> tuple[str, dict] | None:
    """(risque, genre de chaque argument) si cet appel peut se rejouer sans le modèle, sinon None."""
    for actes, risque, genres in OUTILS.get(outil, []):
        choix = _CHOIX.get(outil, "action")
        if actes is not None and str(a.get(choix) or "") not in actes:
            continue
        genres = {**genres, choix: "cle"} if actes is not None else genres
        if any(k not in genres for k in a):
            return None
        if outil == "maison" and _SERRURE.search(fold(str(a.get("appareil")))):
            return "accord", genres
        if outil == "reglages" and a.get("reglage") in _REGLAGES_NON:
            return None
        return risque, genres
    return None


def _args(outil: str, a: dict | None) -> dict | None:
    """Les arguments utiles d'un appel, au bon type ; ceux laissés à leur valeur d'origine sont retirés."""
    from .tools.registry import TOOLS, _arranger, _coerce
    t = TOOLS.get(outil)
    if t is None:
        return None
    a = {k: v for k, v in (a or {}).items() if v is not None}
    if any(k not in t.params for k in a):                   # le modèle écrit parfois « query » pour « requete »
        a = _arranger(t, a)
        if any(k not in t.params for k in a):
            return None
    try:
        origine = {k: x.default for k, x in inspect.signature(t.func).parameters.items()}
    except (TypeError, ValueError):
        origine = {}
    out = {}
    for k, v in a.items():
        if v == "":
            continue
        v = _coerce(v, t.params.get(k) or {})
        if not (k in origine and origine[k] == v and k not in t.required):
            out[k] = v
    return out


# --------------------------------------------------------------------------- le fichier
def _vide() -> dict:
    return {"version": 1, "appris": [], "attente": [], "mots": {}, "usage": {}, "suites": {}, "jours": {}, "routines": [], "retires": [],
            "bloques": {}, "prochain": 1, "importe": ""}


def chemin() -> Path:
    return CHEMIN or _config.DATA / FICHIER


def donnees() -> dict:
    """Ce qui est appris, relu si le fichier a changé (JB peut l'ouvrir et le corriger à la main)."""
    p = chemin()
    try:
        st = p.stat()
        stat = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        stat = (str(p), 0, 0)
    with _verrou:
        if _etat["d"] is not None and (stat == _etat["stat"] or _etat["sale"] and stat[0] == (_etat["stat"] or ("",))[0]):
            return _etat["d"]
        d = _vide()
        for f in (p, p.with_suffix(".json.bak")):
            try:
                lu = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(lu, dict):
                    d.update({k: v for k, v in lu.items() if k in d and isinstance(v, type(d[k]))})
                    break
            except (OSError, ValueError):
                continue
        d["appris"] = [a for a in d["appris"] if isinstance(a, dict) and a.get("id") and a.get("phrases")
                       and (a.get("actions") or a.get("vers"))]
        _etat.update(d=d, stat=stat, sale=0.0, index=None, version=_etat["version"] + 1)
        return d


def _change(fort: bool = True) -> None:
    """Quelque chose a changé : écrit au calme (fil à part), jamais pendant qu'il attend une réponse."""
    _etat["version"] += 1
    if fort:
        _etat["index"] = None
    if not _etat["sale"]:
        _etat["sale"] = time.time()
        t = threading.Timer(1.5, enregistrer)
        t.daemon = True
        t.start()


def enregistrer() -> None:
    with _verrou:
        d = _etat["d"]
        if d is None or not _etat["sale"]:
            return
        p = Path((_etat["stat"] or (str(chemin()),))[0])
        if not p.parent.is_dir():                           # le dossier a disparu : ne pas le recréer
            _etat["sale"] = 0.0
            return
        try:
            _rogner(d)
            try:                                            # la version de la veille reste à côté
                bak = p.with_suffix(".json.bak")
                if p.exists() and (not bak.exists() or time.time() - bak.stat().st_mtime > 86400):
                    bak.write_bytes(p.read_bytes())
            except OSError:
                pass
            _config.ecrire_texte(p, _texte(d))
            st = p.stat()
            _etat.update(stat=(str(p), st.st_mtime_ns, st.st_size), sale=0.0)
        except OSError as e:
            _etat["sale"] = 0.0
            print(f"[habitudes] {type(e).__name__}: {e}")


atexit.register(enregistrer)            # fermée juste après avoir appris : rien n'est perdu


def _texte(d: dict) -> str:
    """Une ligne par raccourci, par mot, par jour : petit, et lisible dans le Bloc-notes."""
    plat = lambda v: json.dumps(v, ensure_ascii=False)                              # noqa: E731
    out = []
    for k, v in d.items():
        if v and isinstance(v, list):
            corps = "[\n  " + ",\n  ".join(plat(x) for x in v) + "\n ]"
        elif v and isinstance(v, dict):
            corps = "{\n  " + ",\n  ".join(f"{plat(x)}: {plat(y)}" for x, y in v.items()) + "\n }"
        else:
            corps = plat(v)
        out.append(f" {plat(k)}: {corps}")
    return "{\n" + ",\n".join(out) + "\n}\n"


def _rogner(d: dict) -> None:
    """Le fichier reste petit : au-delà des maximums, ce qui sert le moins part d'abord."""
    if len(d["appris"]) > MAX["appris"]:
        garde = sorted(d["appris"], key=lambda a: (a.get("source") == "dit", a.get("fois", 0), a.get("dernier", "")), reverse=True)
        gardes_ = {a["id"] for a in garde[:MAX["appris"]]}
        d["appris"] = [a for a in d["appris"] if a["id"] in gardes_]
    for k in ("mots", "usage"):
        if len(d[k]) > MAX[k]:
            d[k] = dict(sorted(d[k].items(), key=lambda kv: (kv[1].get("source") == "dit", kv[1].get("fois", 0), kv[1].get("dernier", "")),
                               reverse=True)[:MAX[k]])
    if len(d["suites"]) > MAX["suites"]:
        d["suites"] = dict(sorted(d["suites"].items(), key=lambda kv: -kv[1])[:MAX["suites"]])
    d["jours"] = dict(sorted(d["jours"].items())[-MAX["jours"]:])
    d["bloques"] = dict(sorted(d["bloques"].items(), key=lambda kv: str(kv[1]))[-MAX["bloques"]:])
    d["retires"] = d["retires"][-MAX["retires"]:]


def actif(config: dict | None = None) -> bool:
    from .tools.registry import runtime
    c = config if config is not None else (runtime.config or {})
    return bool(c.get("habitudes", True))


def _log(texte: str) -> None:
    from .tools.registry import runtime
    try:
        runtime.log("habitude", texte)
    except Exception:
        pass


_lire = functools.lru_cache(4096)(T.lire)


def _nouvel_id() -> str:
    d = donnees()
    d["prochain"] += 1
    return f"h{d['prochain'] - 1}"


def _jour() -> str:
    return _maintenant().strftime("%Y-%m-%d")


def _index() -> dict:
    """Recherche rapide : clé exacte → association, modèles à trous, mots déjà distingués."""
    d = donnees()
    if _etat["index"] is None:
        cles: dict[str, dict] = {}
        modeles, connus = [], set()
        for a in d["appris"]:
            ps = [_lire(x) for x in a["phrases"]]
            for p in ps:
                if not a.get("trous"):
                    cles.setdefault(p.cle, a)
                connus.update(x.cle for x in p.utiles if x.genre == "mot")
            if a.get("trous") or a.get("varie"):
                modeles.append(a)
        for m in d["mots"].values():
            connus.update(x.cle for x in _lire(m.get("dit", ""), False).utiles)
        _etat["index"] = {"cles": cles, "modeles": modeles, "connus": frozenset(connus)}
    return _etat["index"]


# --------------------------------------------------------------------------- lire ce qui vient d'être fait
def _parties(chemin_: str) -> list[str]:
    return [x for x in re.split(r"[\\/]+", str(chemin_)) if x]


def _nom_de(chemin_: str) -> str:
    """« C:\\Users\\JB\\Downloads » → « Téléchargements » (le nom de la carte du PC), sinon le nom du fichier sans extension."""
    from . import carte_pc
    for e in carte_pc._etat.get("entrees") or []:
        if e["genre"] != "app" and os.path.normcase(e["chemin"]) == os.path.normcase(chemin_):
            return e["nom"]
    nom = (_parties(chemin_) or [chemin_])[-1]
    return re.sub(r"\.\w{1,5}$", "", nom)


def _site_de(url: str) -> str:
    for nom, u, _, _ in direct.SITES.values():
        if str(url).rstrip("/") == u.rstrip("/"):
            return nom
    m = re.match(r"(?:https?://)?(?:www\.)?([^/?#]+)", str(url))
    return m.group(1) if m else str(url)[:40]


def cible(outil: str, a: dict) -> dict | None:
    """Ce que l'action touche : {"cle", "nom", "genre"} ; None si ce n'est rien de reconnaissable."""
    a = a or {}
    if outil == "ouvrir_application" or outil == "carte_pc" and a.get("genre") == "app":
        nom = str(a.get("nom") or "")
        nom = nom if not re.search(r"[\\/]", nom) else re.sub(r"\.\w+$", "", _parties(nom)[-1])
        return {"cle": "app:" + key(nom), "nom": nom[:1].upper() + nom[1:], "genre": "app"} if key(nom) else None
    if outil == "ouvrir_fichier" and a.get("chemin"):
        c = str(a["chemin"])
        return {"cle": "lieu:" + os.path.normcase(c), "nom": _nom_de(c), "genre": "fichier" if re.search(r"\.\w{2,5}$", c) else "dossier"}
    if outil == "ouvrir_url" and a.get("url"):
        return {"cle": "site:" + fold(re.sub(r"^https?://(?:www\.)?|/$", "", str(a["url"]))), "nom": _site_de(a["url"]), "genre": "site"}
    if outil == "maison" and a.get("action") in ("allumer", "eteindre", "ouvrir", "fermer", "activer", "regler") and a.get("appareil"):
        return {"cle": f"maison:{a['action']} {fold(str(a['appareil']))}", "nom": str(a["appareil"]), "genre": "maison"}
    if outil == "tele" and (a.get("action") in ("allumer", "eteindre") or a.get("action") == "application" and a.get("valeur")):
        return {"cle": f"tele:{a['action']} {fold(str(a.get('valeur') or ''))}".strip(), "nom": str(a.get("valeur") or "la télé"), "genre": "tele"}
    quoi = " ".join(str(a[k]) for k in (_CHOIX.get(outil, "action"), "appareil", "nom", "type", "quand") if a.get(k))
    return {"cle": f"{outil}:{fold(quoi)}", "nom": quoi or outil.replace("_", " "), "genre": ""}


def _voisin(chemin_: str) -> str:
    from . import carte_pc
    return carte_pc.plus_recent(chemin_)


def lien(p: T.Phrase, nom: str) -> float:
    """Part des mots de sa demande (sans le verbe) qui se retrouvent dans le nom de ce qui a été ouvert."""
    dits = [x for x in p.utiles if x.genre in ("mot", "nombre")]
    dits = [x for n, x in enumerate(dits) if (n or len(dits) == 1) and x.classe not in ("dossier", "appli", "fichier", "site", "page")]
    la = _lire(nom, False).mots
    if not dits:
        return 0.0
    bon = lambda x: any(T._pareil(x, y, frozenset(), frozenset()) or x.genre == y.genre == "mot" and len(x.plat) >= 4      # noqa: E731
                        and (y.plat.startswith(x.plat[:5]) or x.plat.startswith(y.plat) and len(y.plat) >= 4) for y in la)
    return sum(1 for x in dits if bon(x)) / len(dits)


_MOINS = {"ferme", "coupe", "baisse", "enleve", "retire", "desactive", "reduis", "vire", "cache", "eteins", "arrete"}
_PLUS = {"ouvre", "lance", "allume", "monte", "active", "affiche", "agrandis", "remets"}
_AGIT_MOINS = {"fermer_application": True, "maison": {"eteindre", "fermer"}, "volume": {"baisser", "muet"}, "tele": {"eteindre", "volume_moins", "muet"},
               "geste": {"reduire", "fermer_fenetre", "onglet_fermer", "zoom_moins", "quitter_plein_ecran"}, "fenetres": {"fermer", "reduire"},
               "carte_pc": {"fermer"}}
_AGIT_PLUS = {"ouvrir_application": True, "ouvrir_fichier": True, "ouvrir_url": True, "maison": {"allumer", "ouvrir"}, "volume": {"monter", "retablir"},
              "tele": {"allumer", "volume_plus"}, "geste": {"agrandir", "zoom_plus", "plein_ecran", "onglet_nouveau"}, "carte_pc": {"ouvrir"}}


def _a_l_envers(p: T.Phrase, outil: str, a: dict) -> bool:
    """« ferme la compta » et le modèle l'ouvre : ce n'est pas à retenir."""
    verbe = p.utiles[0].classe if p.utiles else ""
    dit = -1 if verbe in _MOINS else 1 if verbe in _PLUS else 0
    dans = lambda t: (x := t.get(outil)) is True or bool(x) and str(a.get("action")) in x                                   # noqa: E731
    fait = -1 if dans(_AGIT_MOINS) else 1 if dans(_AGIT_PLUS) else 0
    return dit * fait < 0


def actions_de(p: T.Phrase, trace: list[dict], quand: dt.datetime | None = None) -> tuple[list[dict], str, str]:
    """(actions rejouables, risque, raison du refus) d'après les outils réellement appelés pour cette phrase, à ce moment-là."""
    from . import gardes
    from .tools.souvenirs import secret
    faits = [{**t, "outil": str(t.get("outil", "")).replace("mcp__jarvis__", "")} for t in trace or [] if not t.get("dans")]
    bons = [n for n, t in enumerate(faits) if t.get("ok")]
    if not bons:
        return [], "", "rien n'a réussi"
    for n, t in enumerate(faits):                           # il a cherché avant de trouver : normal ; un raté à la fin : non
        if not t.get("ok") and (n > bons[-1] or not any(faits[m]["outil"] == t["outil"] or {faits[m]["outil"], t["outil"]} <= _TATONNE
                                                        for m in bons if m > n)):
            return [], "", f"{t['outil']} a raté"
    now = quand or _maintenant()
    dites = {nom: T.valeurs_de(x, now) for nom, x in T.nommer(p.utiles)}
    out, risque, servies = [], "libre", set()
    dehors = any(t["outil"] in _DEHORS for t in faits)
    for n in bons:
        t = faits[n]
        outil = t["outil"]
        if outil in NEUTRES or outil not in OUTILS and not gardes.a_agi(outil, t.get("arguments") or {}, p.texte):
            continue
        a = _args(outil, t.get("arguments"))
        spec = _spec(outil, a) if a is not None else None
        if spec is None:
            if gardes.a_agi(outil, t.get("arguments") or {}, p.texte):
                return [], "", f"{outil} ne se rejoue pas"
            continue
        r, genres = spec
        if _a_l_envers(p, outil, a):
            return [], "", "l'action dit le contraire de la phrase"
        gab = {}
        for k, v in a.items():
            g, pourquoi = _argument(genres[k], v, p, dites, outil)
            if not pourquoi and genres[k] == "url" and dehors and re.sub(r"^https?://", "", str(v)).strip("/").count("/"):
                pourquoi = "une page trouvée ce jour-là"    # l'accueil d'un site, oui ; un article, non
            if pourquoi:
                return [], "", pourquoi
            gab[k] = g
            servies |= T.marques(g)
        if any(isinstance(v, str) and (secret(v) or _masque(v)) for v in a.values()):
            return [], "", "un secret"
        act = {"outil": outil, "arguments": gab}
        if act not in out:
            out.append(act)
        risque = max(risque, r, key=["libre", "exact", "accord"].index)
    if not out:
        return [], "", "aucune action à refaire"
    if len(out) > 6 or len(out) > 1 and risque == "accord":
        return [], "", "trop d'étapes"
    if T.en_cours(p) and any(x["outil"] not in ("media", "volume", "geste", "tele") for x in out):
        return [], "", "dépend de ce qui précède"
    if len(p.utiles) == 1 and not (len(out) == 1 and out[0]["outil"] in OUVRIR):
        return [], "", "un seul mot"                        # « lumière » tout court : à lui de l'enseigner s'il y tient
    texte = " ".join(json.dumps(x["arguments"], ensure_ascii=False) for x in out)
    for nom, x in T.nommer(p.utiles):                       # « demain, ouvre la compta » : demain n'a pas servi, mal compris
        if nom not in servies and not _dans(x.plat, texte):
            return [], "", f"« {x.dit} » n'a pas servi"
    if len(out) == 1 and re.search(r"\b(?:et|puis|ensuite)\b", p.plate) and not _dans(re.split(r"\b(?:et|puis|ensuite)\b", p.plate)[-1], texte):
        return [], "", "une partie seulement"
    manque = gardes.oublis(p.texte, [str(t.get("outil", "")).replace("mcp__jarvis__", "") for t in trace])
    if manque and not (manque == ["répondre ou envoyer"] and out[0]["outil"] in OUVRIR | {"tele", "media", "lire_media"}):     # « envoie Spotify »
        return [], "", "tout n'est pas fait"
    return out, risque, ""


def _masque(texte: str) -> bool:
    """Contient-il la valeur d'un code ou d'un mot de passe ? (celles du coffre aussi, voir accords.py)"""
    from . import accords
    return accords.masquer(texte) != str(texte)


def _dans(dit: str, texte: str) -> bool:
    """Chaque mot utile de ce bout de phrase se retrouve-t-il dans ce texte ?"""
    la = {x.cle for x in _lire(re.sub(r"[{}\"\\]", " ", texte), False).mots}
    return all(x.cle in la or x.plat in la for x in _lire(dit, False).utiles)


_CONTENU = re.compile(r"(?:19|20)\d\d-\d\d-\d\d|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}(?:h|:)\d\d\b")


def _argument(genre: str, v, p: T.Phrase, dites: dict, outil: str) -> tuple[object, str]:
    """(argument à garder, « » ou pourquoi il ne peut pas l'être). Rien qui vienne d'un résultat du jour."""
    if genre == "non":
        return v, "" if v in (False, 0, "", [], {}) else "un argument qui change"
    if genre == "cle" or isinstance(v, bool):
        return v, ""
    if genre == "reglage":
        return v, ""
    if isinstance(v, (list, dict)):
        return v, "un argument trop riche"
    if genre == "texte" and len(p.utiles) > 1 and (T._place_exacte(p, str(v), False) or T.place(p, str(v))):
        return v, ""                                        # « c'est d'accord pour jeudi » : ses mots, tels quels
    g = T.gabarit(v, dites)
    if genre in ("nombre", "duree", "valeur"):
        if isinstance(g, str) and _CONTENU.search(T._MARQUE.sub("", g)):
            return g, "une date ou une heure figée"
        return g, ""
    if genre in ("jour", "quand"):
        fixe = isinstance(g, str) and T.marques(g) or genre == "quand" and not _CONTENU.search(str(v))
        return g, "" if fixe else "une date figée"
    if genre == "heure":
        return g, "" if T.marques(g) or not any(x.genre in ("duree", "jour", "heure") for x in p.utiles) else "une heure figée"
    if genre == "lieu":
        if T.recente(p):
            return g, "« dernier », « nouveau » : à rechercher à chaque fois"
        c = {"nom": _nom_de(str(v))}
        if re.search(r"\.\w{2,5}$", str(v)) and lien(p, c["nom"]) < 0.99 and _parties(str(v))[-1].lower().endswith((".tmp", ".part")):
            return g, "un fichier provisoire"
        return g, ""
    if genre == "url":
        u = str(v)
        if T.recente(p) or "?" in u or len([x for x in re.sub(r"^https?://", "", u).split("/")[1:] if x]) > 2:
            return g, "une page trouvée ce jour-là"
        return g, ""
    reste = T._MARQUE.sub(" ", str(g))
    if _CONTENU.search(reste) or len(str(v)) > 160:
        return g, "un contenu daté"
    if genre in ("texte", "message"):                       # ce qu'il a dit, pas ce que le modèle a inventé
        dits = {x.cle for x in p.mots} | {x.plat for x in p.mots}
        inconnus = [x for x in _lire(reste, False).utiles if x.cle not in dits and x.plat not in dits
                    and not (genre == "message" and x.plat in _TERMINE)]
        if inconnus and not (genre == "message" and outil == "minuteur"):
            return g, "un texte écrit par le modèle"
        if inconnus:                                        # « Les pâtes sont prêtes » : l'annonce ordinaire suffit
            return "", ""
    if genre == "nom" and T.recente(p) and outil not in ("maison", "tele", "geste"):
        return g, "« dernier », « nouveau » : à rechercher à chaque fois"
    return g, ""


def apprenable(phrase: str, reponse: str = "") -> tuple[T.Phrase, str]:
    """(phrase lue, « » ou pourquoi elle ne s'apprend pas)."""
    from . import gardes
    from .tools.souvenirs import secret
    p = _lire(phrase)
    if not p.utiles or str(phrase).startswith("[") or len(p.texte) > 160 or len(p.utiles) > 14:
        return p, "trop longue ou vide"
    if T.contextuelle(p) and not T.en_cours(p):
        return p, "dépend de ce qui précède"
    if T.niee(p):
        return p, "une négation"
    if "question" in (gardes.nature(phrase), gardes.nature(p.texte)) or re.match(r"(?:qui|que|quoi|quel|quelle|combien|comment|pourquoi|quand|ou est)\b", p.plate):
        return p, "une question"
    if secret(phrase) or _masque(phrase):
        return p, "un secret"
    if str(reponse).rstrip(" »\"").endswith("?") or re.search(
            r"\bje n'(?:ai|arrive) pas (?:pu|reussi|trouve|a)|\bpas reussi|\bimpossible\b|\bintrouvable\b|\bje ne (?:trouve|peux|sais) pas\b|\bn'a pas (?:marche|repondu|abouti)|"
            r"\b(?:n'est|ne s'est) pas (?:apparue?|ouverte?|affichee?|installee?)|\bn'apparait pas|\bne repond pas|\bechou|\ben erreur\b", fold(reponse)):
        return p, "la réponse n'était pas une réussite"
    if p.cle in donnees()["bloques"]:
        return p, "change de sens à chaque fois"
    return p, ""


# --------------------------------------------------------------------------- apprendre
def observer(phrase: str, reponse: str, trace: list[dict]) -> str:
    """Appelé après chaque réponse du modèle. Rien n'est gardé avant une minute sans correction. Renvoie ce qui
    a été mis de côté, ou pourquoi rien ne l'est (essais)."""
    from . import gardes
    if not actif():
        return "rien à apprendre"
    with _verrou:
        t, avant = _maintenant().timestamp(), _etat["dernier"]
        question = str(reponse).rstrip(" »\"").endswith("?")
        if not trace:                                       # « Laquelle ? » : la suite dira ce que voulait dire la première phrase
            _etat["dernier"] = {"t": t, "phrase": phrase, "voie": "modele", "ident": "", "actions": [], "question": question}
            return "rien à apprendre"
        faits = [(str(x.get("outil", "")).replace("mcp__jarvis__", ""), x.get("arguments") or {}) for x in trace if x.get("ok") and not x.get("dans")]
        faits = [x for x in faits if x[0] in OUTILS]
        for outil, a in faits:
            _compter(outil, a, t, phrase if len(faits) == 1 else "")
        c = _etat["corrige"]
        p, non = apprenable(phrase, reponse)
        acts, risque, pourquoi = actions_de(p, trace)
        _etat["dernier"] = {"t": t, "phrase": phrase, "voie": "modele", "ident": "", "actions": acts, "question": question}
        if avant and avant["question"] and avant["voie"] == "modele" and t - avant["t"] <= SUITE and (non or gardes.nature(phrase) != "action"):
            dit = _preciser(avant, reponse, trace, t)       # « ouvre la compta », « Laquelle ? », « celle de 2026 »
            if dit:
                return dit
        if c and t - c["t"] <= SUITE:
            dit = _apprendre_origine(c, trace, t, phrase)
            if non or dit:                                  # « non, celle de 2026 » n'apprend rien par elle-même
                return dit or non
        a = _index()["cles"].get(p.cle) if p.utiles else None
        if a is not None and a.get("cerveau"):              # « quand je dis bonne nuit… » : le modèle vient de montrer comment
            acts, risque, pourquoi = actions_de(_lire(a["vers"]), trace)
            if not acts:
                return pourquoi
            d = donnees()
            d["attente"] = [x for x in d["attente"] if x.get("ident") != a["id"]][-4:] + [
                {"t": t, "genre": "enseigne", "ident": a["id"], "phrase": _dite(p), "actions": acts, "risque": risque}]
            _change(False)
            return "mis de côté"
        if non or not acts:
            return non or pourquoi
        lu = any(str(x.get("outil", "")).replace("mcp__jarvis__", "") in _DEHORS for x in trace)
        return _de_cote(p, acts, risque, "modele", t, phrase, lu)


def _preciser(avant: dict, reponse: str, trace: list[dict], t: float) -> str:
    """Elle a demandé une précision, il l'a donnée, elle a ouvert ou allumé la chose : c'est ce que disait la première phrase."""
    p, non = apprenable(avant["phrase"], reponse)
    if non:
        return ""
    acts, risque, _ = actions_de(p, trace)
    if not acts or any(x["outil"] not in OUVRIR | {"maison", "tele"} for x in acts):
        return ""                                           # « mets un rappel », « à quelle heure ? » : l'heure changera
    return _de_cote(p, acts, risque, "precise", t, avant["phrase"])


def _dite(p: T.Phrase) -> str:
    """La phrase telle qu'on la garde : « Allume le salon » → « allume le salon » (« Word » reste « Word »)."""
    return T.accentuer(p.texte[:1].lower() + p.texte[1:] if len(p.utiles) > 1 and not p.texte[1:2].isupper() else p.texte)


def _de_cote(p: T.Phrase, acts: list[dict], risque: str, source: str, t: float, brut: str = "", lu: bool = False) -> str:
    d = donnees()
    item = {"t": t, "phrase": _dite(p), "actions": acts, "risque": risque, "source": source}
    besoin = 1
    for a in acts:
        c = cible(a["outil"], a["arguments"])
        if c and (c["genre"] == "fichier" and lien(p, c["nom"]) < 0.99 or lu and c["genre"] and lien(p, c["nom"]) < 0.5):
            besoin = 2                                      # un fichier précis, ou trouvé dans ce qu'elle a lu : à revoir une deuxième fois
        if a["outil"] == "ouvrir_fichier" and (v := _voisin(str(a["arguments"].get("chemin", "")))) and not _annee_dite(p, c["nom"]):
            item["voisin"] = v
    o = _direct(brut or p.texte) if len(acts) == 1 else None
    if len(acts) == 1 and source == "modele" and o is None and _autre_chose(p, acts[0]):
        besoin = 2                                          # « éteins la cuisine » et c'est le bureau qui s'éteint : à revoir
    if besoin > 1:
        item["besoin"] = besoin
    mot = _mot_nouveau(p, acts) if besoin == 1 else None
    if mot:
        item["mot"] = mot
    elif source == "modele" and o is not None and not _meme_cible(o, acts[0]):
        item["avant"] = True                                # la règle d'origine a échoué, le modèle a su faire
    d["attente"] = [x for x in d["attente"] if x.get("phrase") != item["phrase"]][-4:] + [item]
    _change(False)
    return "mis de côté"


def _autre_chose(p: T.Phrase, act: dict) -> bool:
    """La phrase nomme quelque chose de connu, et l'action a touché autre chose : le modèle s'est peut-être trompé."""
    from . import carte_pc
    c = cible(act["outil"], act["arguments"])
    if c is None or not c["genre"]:
        return False

    def nomme(nom: str) -> bool:                            # un mot de ce nom est-il dans la phrase ?
        return any(len(x.plat) >= 4 and any(T._pareil(x, y, frozenset(), frozenset()) for y in p.utiles) for x in _lire(nom, False).utiles)
    if nomme(c["nom"]) or lien(p, c["nom"]):
        return False
    if any(u["genre"] == c["genre"] and k != c["cle"] and nomme(u["nom"]) for k, u in donnees()["usage"].items()):
        return True
    if act["outil"] == "tele":
        return act["arguments"].get("action") == "application"
    x = _objet(p) if act["outil"] in OUVRIR else ""
    if not x:
        return False
    if (o := _direct(f"ouvre {x}")) is not None and o.tool:
        return not _meme_cible(o, act)
    ici = str(act["arguments"].get("chemin") or "")
    return any(s >= carte_pc.PROCHE and e["chemin"] != ici and not (c["genre"] == "app" and key(c["nom"]) in key(e["nom"])) for s, e in carte_pc.chercher(x, "", 3))


def _annee_dite(p: T.Phrase, nom: str) -> bool:
    """« ouvre la compta 2026 » : 2026 restera 2026, même quand 2027 arrivera."""
    n = re.findall(r"\d+", nom)
    return bool(n) and set(n) <= set(re.findall(r"\d+", p.plate))


def _rapport(p: T.Phrase, suite: str, c: dict, neuf: list[dict], t: float) -> int:
    """La demande d'après a-t-elle un rapport avec celle qu'il a refusée ? 2 : oui (« non, la calculatrice », les mêmes mots, le
    nom de la chose) ; 1 : peut-être (la même sorte d'action, aussitôt) ; 0 : il est passé à autre chose."""
    if (correction(suite) or ("", ""))[0] in ("nue", "suite") or 0 <= t - _etat.get("attend", 0.0) <= 30:
        return 2
    s, x = _lire(suite), cible(neuf[0]["outil"], neuf[0]["arguments"])
    if {w.classe for w in p.utiles[1:] or p.utiles} & {w.classe for w in s.utiles[1:] or s.utiles} or x and x["genre"] and lien(p, x["nom"]) >= 0.5:
        return 2
    vieux = (c.get("actions") or [{}])[0].get("outil")
    return 1 if t - c["t"] <= 45 and (vieux == neuf[0]["outil"] or {vieux, neuf[0]["outil"]} <= OUVRIR) else 0


def _apprendre_origine(c: dict, trace: list[dict], t: float, suite: str) -> str:
    """Il a refusé la première action, puis celle-ci a marché : c'est elle que voulait dire la première phrase."""
    p, non = apprenable(c["phrase"])
    if non:
        return ""
    acts, risque, pourquoi = actions_de(p, trace)
    if not acts:
        return ""
    rapport = _rapport(p, suite, c, acts, t)
    if not rapport:
        return ""                                           # « non ! », puis « mets pause » : rien à voir, on attend encore la bonne
    _etat["corrige"] = None
    vieux, neuf = c.get("actions") or [], acts
    if c["voie"] == "direct" and vieux and vieux[0]["outil"] in OUTILS and not (vieux[0]["outil"] in OUVRIR and neuf[0]["outil"] in OUVRIR):
        return ""                                           # « monte le son », « non, baisse » : il change d'avis
    if vieux and vieux[0]["outil"] in OUVRIR and neuf[0]["outil"] in OUVRIR:
        cv, cn = cible(vieux[0]["outil"], vieux[0]["arguments"]), cible(neuf[0]["outil"], neuf[0]["arguments"])
        if cv and cn and (cv["cle"] == cn["cle"] or lien(p, cv["nom"]) >= 0.99 > lien(p, cn["nom"])):
            return ""                                       # « ouvre Chrome », « non, Firefox » : Chrome veut toujours dire Chrome
    if _memes(vieux, neuf):
        return ""
    d = donnees()
    deja = d["bloques"].get("~" + p.cle, 0) + 1             # combien de fois son sens a changé
    d["bloques"]["~" + p.cle] = deja
    if deja >= 2:
        _bloquer(p)
        return "change de sens à chaque fois"
    dit = _de_cote(p, acts, risque, "corrige", t)
    if rapport < 2:                                         # « ouvre Chrome » juste après : pas sûr que ce soit la même demande
        item = donnees()["attente"][-1]
        item.update(besoin=2, source="modele")
        item.pop("mot", None)
    return dit


def _bloquer(p: T.Phrase) -> None:
    d = donnees()
    d["bloques"].pop("~" + p.cle, None)
    d["bloques"][p.cle] = _jour()
    for a in [a for a in d["appris"] if any(_lire(x).cle == p.cle for x in a["phrases"])]:
        _retirer(a, "sens changeant")
    _log(f"« {p.texte} » change de sens à chaque fois : laissé au cerveau")
    _change()


def _memes(a: list[dict], b: list[dict]) -> bool:
    plat = lambda xs: [(x["outil"], {k: fold(str(v)) for k, v in x["arguments"].items()}) for x in xs]              # noqa: E731
    return plat(a) == plat(b)


def _regler(t: float, force: bool = False) -> None:
    """Les réussites mises de côté que personne n'a corrigées deviennent des raccourcis."""
    d = donnees()
    murs = [x for x in d["attente"] if force or t - float(x.get("t", 0)) >= MINUTE]
    if not murs:
        return
    d["attente"] = [x for x in d["attente"] if x not in murs]
    for x in murs:
        try:
            _confirmer(x)
        except Exception as e:                              # une ligne abîmée à la main ne bloque pas les autres
            print(f"[habitudes] {type(e).__name__}: {e}")
    _change()


def _confirmer(x: dict) -> None:
    d = donnees()
    p = _lire(x["phrase"])
    if x.get("genre") == "enseigne":
        a = next((a for a in d["appris"] if a["id"] == x.get("ident") and a.get("cerveau")), None)
        if a is not None:
            a.update(actions=x["actions"], risque=x["risque"], dit=a.pop("vers"), dernier=_jour())
            del a["cerveau"]
            _log(f"appris : « {a['phrases'][0]} » → {decrire(a)}")
        return
    if x.get("genre") == "reprise":                         # un raccourci qui vient de resservir, sans protestation
        a = next((a for a in d["appris"] if a["id"] == x.get("ident")), None)
        if a is not None:
            a["fois"], a["dernier"] = a.get("fois", 0) + 1, _jour()
            a.pop("rates", None)
            d["bloques"].pop("~" + p.cle, None)             # confirmée : son sens ne bouge plus
            if x.get("nouvelle") and not a.get("trous") and T.moule(p) not in {T.moule(_lire(y)) for y in a["phrases"]}:
                a["phrases"] = a["phrases"][:1] + (a["phrases"][1:] + [_dite(p)])[-7:]
        return
    if x.get("mot") and _poser_mot(x["mot"]) and (o := _direct(x["phrase"])) is not None and _meme_cible(o, x["actions"][0]):
        return                                              # le surnom rend la phrase directe à lui seul
    meme = _index()["cles"].get(p.cle)
    if meme is not None and _memes(meme.get("actions") or [], x["actions"]):
        meme["fois"], meme["dernier"] = meme.get("fois", 0) + 1, _jour()
        meme.pop("suspendu", None)
        return
    if meme is not None:                                    # la même phrase a fait autre chose
        if x["source"] == "modele" and meme.get("source") == "dit":
            return                                          # ce qu'il a enseigné lui-même ne bouge pas
        n = d["bloques"].get("~" + p.cle, 0) + (x["source"] != "corrige")
        d["bloques"]["~" + p.cle] = n
        if n >= 2:
            _bloquer(p)
            return
        _retirer(meme, "remplacé")
    a = {"id": _nouvel_id(), "phrases": [x["phrase"]], "actions": x["actions"], "risque": x["risque"], "source": x["source"], "fois": 1,
         "cree": _jour(), "dernier": _jour(), **{k: x[k] for k in ("besoin", "voisin", "vers", "avant") if x.get(k)}}
    pareil = next((b for b in d["appris"] if not b.get("trous") and not b.get("vers") and b.get("source") != "dit" and _memes(b["actions"], a["actions"])
                   and len(b["phrases"]) < 8 and not p.valeurs()), None)
    if pareil is not None and a["source"] == "modele":      # une autre façon de dire la même chose
        pareil["phrases"].append(x["phrase"])
        pareil["fois"], pareil["dernier"] = pareil.get("fois", 0) + 1, _jour()
        _log(f"« {p.texte} » : comme « {pareil['phrases'][0]} »")
        _etat["index"] = None
        return
    if generaliser(a) is None:
        d["appris"].append(a)
        _log(f"appris : « {p.texte} » → {decrire(a)}")
    _etat["index"] = None


# --------------------------------------------------------------------------- généraliser après deux exemples
def generaliser(neuf: dict) -> dict | None:
    """« allume le salon » puis « allume la cuisine » → « allume {appareil} » ; « un minuteur de 10 minutes » puis « … de
    25 » → n'importe quelle durée. Renvoie l'association élargie, ou None."""
    d = donnees()
    p = _lire(neuf["phrases"][0])
    for a in d["appris"]:
        if a.get("trous") or a.get("vers") or a.get("source") == "dit" or len(a["actions"]) != len(neuf["actions"]):
            continue
        q = _lire(a["phrases"][0])
        if T.moule(p) == T.moule(q) and p.valeurs() and [x.valeur for x in p.valeurs()] != [x.valeur for x in q.valeurs()]:
            acts = _communes(a["actions"], neuf["actions"])
            if acts is not None and all(any(n in T.marques(v) for x in acts for v in x["arguments"].values()) for n, _ in T.nommer(p.utiles)):
                a.update(actions=acts, varie=True, fois=a.get("fois", 1) + 1, dernier=_jour(),
                         exemples=(a.get("exemples") or []) + [p.texte])
                a["exemples"] = a["exemples"][-3:]
                _log(f"généralisé : « {q.texte} » vaut pour d'autres valeurs")
                return a
    for a in d["appris"]:
        if a.get("trous") or a.get("vers") or a.get("source") == "dit" or not a.get("actions"):
            continue
        got = _trous(a, neuf) or _verbe(a, neuf)
        if got is not None:
            if any(_memes_modeles(b, got) for b in d["appris"]):
                return None
            got.update(id=_nouvel_id(), risque=neuf["risque"], source="deux exemples", fois=2, cree=_jour(), dernier=_jour(),
                       exemples=[a["phrases"][0], p.texte])
            d["appris"].append(got)
            _log(f"généralisé : « {got['phrases'][0]} »")
            return None                                     # l'exemple lui-même est gardé aussi, tel quel
    return None


def _memes_modeles(a: dict, b: dict) -> bool:
    return bool(a.get("trous")) and _lire(a["phrases"][0]).cle == _lire(b["phrases"][0]).cle


def _communes(x: list[dict], y: list[dict]) -> list[dict] | None:
    """Les actions communes à deux exemples ; un message d'annonce qui diffère est laissé à l'outil."""
    out = []
    for a, b in zip(x, y):
        if a["outil"] != b["outil"]:
            return None
        args = {}
        for k in {**a["arguments"], **b["arguments"]}:
            u, v = a["arguments"].get(k), b["arguments"].get(k)
            if fold(str(u)) == fold(str(v)):
                args[k] = u
            elif not (a["outil"] == "minuteur" and k == "message"):
                return None
        out.append({"outil": a["outil"], "arguments": args})
    return out


def _trous(a: dict, b: dict) -> dict | None:
    """Deux exemples d'une même tournure dont les arguments qui changent sont DITS dans chaque phrase."""
    if [x["outil"] for x in a["actions"]] != [x["outil"] for x in b["actions"]]:
        return None
    pa, pb = _lire(a["phrases"][0]), _lire(b["phrases"][0])
    va, vb, noms = [], [], {}
    for n, (x, y) in enumerate(zip(a["actions"], b["actions"])):
        if set(x["arguments"]) != set(y["arguments"]):
            return None
        spec = _spec(x["outil"], x["arguments"])
        for k, u in x["arguments"].items():
            v = y["arguments"][k]
            if fold(str(u)) == fold(str(v)):
                continue
            if spec is None or spec[1].get(k) not in ("nom", "texte", "message", "valeur") or not isinstance(u, str) or not isinstance(v, str):
                return None
            nom = k if k not in noms.values() else f"{k}{n + 1}"
            noms[(n, k)] = nom
            libre = spec[1][k] in ("texte", "message")
            va.append((nom, u, libre))
            vb.append((nom, v, libre))
    if not noms or len(noms) > 3:
        return None
    ta, tb = T.trouer(pa, va), T.trouer(pb, vb)
    if ta is None or tb is None or T.moule(T.lire(ta[0], False)) != T.moule(T.lire(tb[0], False)) or ta[2] != tb[2]:
        return None
    modele, autre = T.lire(ta[0], False), T.lire(tb[0], False)
    varie = modele.cle != autre.cle                         # « … lundi à 10 h », « … mardi à 17 h » : ces valeurs-là aussi changent
    if varie and any(nom not in {x for y in a["actions"] for v in y["arguments"].values() for x in T.marques(v)} for nom, _ in T.nommer(modele.valeurs())):
        return None
    fixes = [x for x in modele.utiles if x.genre == "mot"]
    if len(fixes) < (1 if a["actions"][0]["outil"] in _NOMME else 2):
        return None                                         # « note {tout} » avalerait n'importe quelle phrase
    actions = [{"outil": x["outil"], "arguments": {k: f"{{{noms[(n, k)]}.mots}}" if (n, k) in noms else v for k, v in x["arguments"].items()}}
               for n, x in enumerate(a["actions"])]
    dates = any(x.genre in ("jour", "heure", "duree") for t in (ta, tb) for v in t[1].values() for x in _lire(v, False).utiles)
    return {"phrases": [T.accentuer(ta[0])], "actions": actions, "suites": sorted(ta[2]), **({"dates": True} if dates else {}), **({"varie": True} if varie else {}),
            "trous": {nom: max(len(_lire(t[1][nom], False).utiles) for t in (ta, tb)) + 1 for nom in ta[1]}}


def _verbe(a: dict, b: dict) -> dict | None:
    """« sors-moi Excel », « sors-moi la compta » → « sors {x} » veut dire « ouvre {x} » : la carte du PC fera le reste."""
    if len(a["actions"]) != 1 or len(b["actions"]) != 1:
        return None
    for verbe, outils in (("ouvre", OUVRIR), ("ferme", FERMER)):
        if a["actions"][0]["outil"] not in outils or b["actions"][0]["outil"] not in outils:
            continue
        pa, pb = _lire(a["phrases"][0]), _lire(b["phrases"][0])
        if len(pa.utiles) < 2 or len(pb.utiles) < 2 or pa.utiles[0].cle != pb.utiles[0].cle or pa.utiles[0].cle in T.OUVRANTS | T.FERMANTS:
            return None
        xa, xb = pa.texte[pa.utiles[1].i:], pb.texte[pb.utiles[1].i:]
        if fold(xa) == fold(xb):
            return None
        for x, y in ((xa, a), (xb, b)):
            o = _direct(f"{verbe} {x}")
            if o is None or not _meme_cible(o, y["actions"][0]):
                return None
        return {"phrases": [pa.texte[:pa.utiles[1].i] + "{x}"], "actions": [], "vers": verbe + " {x}", "suites": [],
                "trous": {"x": max(len(pa.utiles), len(pb.utiles))}}
    return None


def _meme_cible(o: Order, act: dict) -> bool:
    x, y = cible(o.tool, o.args), cible(act["outil"], act["arguments"])
    if not x or not y:
        return False
    if x["cle"] == y["cle"]:
        return True
    return x["genre"] == y["genre"] == "app" and (key(x["nom"]) in key(y["nom"]) or key(y["nom"]) in key(x["nom"]))


def _direct(texte: str) -> Order | None:
    """L'ordre direct d'origine (règles et carte du PC), sans repasser par les raccourcis."""
    from .tools.registry import runtime
    _garde.n = getattr(_garde, "n", 0) + 1
    try:
        return direct.match(texte, runtime.config or {})
    except Exception as e:
        print(f"[habitudes] {type(e).__name__}: {e}")
        return None
    finally:
        _garde.n -= 1


# --------------------------------------------------------------------------- rejouer
def _famille(a: dict) -> tuple[frozenset, frozenset]:
    """(verbes qui se valent, mots génériques facultatifs) selon ce que l'association ouvre ou ferme."""
    if len(a.get("actions") or []) != 1:
        return frozenset(), frozenset()
    act = a["actions"][0]
    if act["outil"] in OUVRIR:
        c = cible(act["outil"], act["arguments"]) or {}
        return frozenset(T.OUVRANTS), frozenset(T.GENERIQUES.get(c.get("genre", ""), ()))
    if act["outil"] == "fermer_application":
        return frozenset(T.FERMANTS), frozenset(T.GENERIQUES["app"])
    return frozenset(), frozenset()


def chercher(phrase: str, sens: bool = False) -> tuple[dict | None, float, dict]:
    """(association, ressemblance, valeurs dites) pour cette phrase, ou (None, meilleure ressemblance, {})."""
    p = _lire(phrase)
    if not p.utiles or len(p.utiles) > 40 or not donnees()["appris"]:
        return None, 0.0, {}
    ix = _index()
    a = ix["cles"].get(p.cle)
    if a is not None and _pret(a, 1.0):
        return a, 1.0, _dites(p)
    if T.contextuelle(p) or T.niee(p):
        return None, 0.0, {}
    for a in ix["modeles"]:                                 # « allume {appareil} », « un minuteur de … »
        for texte in a["phrases"]:
            modele = _lire(texte, False) if a.get("trous") else _lire(texte)
            v = T.reconnaitre(modele, p, bool(a.get("varie")), a.get("trous"), a.get("suites") or (), bool(a.get("dates")))
            if v is not None and _pret(a, 1.0):
                now = _maintenant()
                return a, 0.99, {k: x if isinstance(x, dict) else T.valeurs_de(x, now) for k, x in v.items()}
    if len(p.utiles) < 2 or len(p.utiles) > 14:
        return None, 0.0, {}
    classes = {x.classe for x in p.utiles}
    notes = []
    for a in donnees()["appris"]:
        if a.get("trous"):
            continue
        famille, generiques = _famille(a)
        best = 0.0
        for texte in a["phrases"]:
            q = _lire(texte)
            if len(q.utiles) >= 2 and (classes & {x.classe for x in q.utiles} or famille):
                best = max(best, T.proximite(q.utiles, p.utiles, famille, generiques, ix["connus"]))
        if best:
            notes.append((best, a))
    notes.sort(key=lambda x: -x[0])
    if notes:
        s, a = notes[0]
        autre = next((x for x, b in notes[1:] if not _memes(b.get("actions") or [], a.get("actions") or []) or b.get("vers") != a.get("vers")), 0.0)
        if _pret(a, s) and s - autre >= 0.03:
            return a, s, _dites(p)
    if sens:
        a = _par_le_sens(p)
        if a is not None:
            return a, SEUIL_SENS, _dites(p)
    return None, notes[0][0] if notes else 0.0, {}


def _dites(p: T.Phrase) -> dict:
    now = _maintenant()
    return {nom: T.valeurs_de(x, now) for nom, x in T.nommer(p.utiles)}


def _pret(a: dict, score: float) -> bool:
    """Peut-on l'exécuter sans le modèle ? Mot pour mot : dès la première réussite ; formulation proche : selon le risque."""
    if a.get("suspendu") or a.get("cerveau") or a.get("fois", 0) < a.get("besoin", 1):
        return False
    if score >= 0.985:
        return True
    seuil = SEUILS.get(a.get("risque") or "exact")
    return seuil is not None and score >= seuil[0] and a.get("fois", 0) >= seuil[1]


def rejouer(orig: str, f: str = "", config: dict | None = None) -> Order | None:
    """L'ordre appris pour cette phrase, ou None. Appelé par direct.match quand aucune règle ne l'a reconnue."""
    if getattr(_garde, "n", 0) or not actif(config):
        return None
    from . import gardes
    if orig.rstrip().endswith("?") and gardes.nature(orig) == "question":       # « tu peux allumer la télé ? » est un ordre
        return None
    with _verrou:
        entier = key(orig) == key(_etat["demande"])         # le sens (vecteurs) : une fois par demande, sur la phrase entière
        a, score, dites = chercher(orig, sens=entier)
        if a is not None:
            return _ordre(a, dites, _lire(orig), score)
        return _avec_ses_mots(_lire(orig))


def prioritaire(orig: str, config: dict | None = None) -> Order | None:
    """Ce qu'il a enseigné ou corrigé passe AVANT les règles d'origine, mot pour mot seulement."""
    if getattr(_garde, "n", 0) or not actif(config):
        return None
    with _verrou:
        if not donnees()["appris"]:
            return None
        p = _lire(orig)
        a = _index()["cles"].get(p.cle) if p.utiles else None
        if a is None or not (a.get("source") in ("dit", "corrige") or a.get("avant")) or not _pret(a, 1.0):
            return None
        return _ordre(a, _dites(p), p, 1.0)


_POLITESSE = re.compile(r"\W*(?:bonjour|bonsoir|bon(?:ne)? (?:nuit|journee|soiree|annee|appetit)|salut|coucou|au revoir|au lit|a (?:demain|plus|table|bientot|ce soir))\b.*")


def prete(phrase: str) -> bool:
    """La phrase est-elle, telle quelle, un raccourci qui n'attend pas de suite ? (fin de phrase : on n'attend plus)"""
    try:
        with _verrou:
            if not actif() or not donnees()["appris"]:
                return False
            a, score, _ = chercher(phrase)
            return a is not None and score >= 0.985 and not a.get("suites")
    except Exception as e:
        print(f"[habitudes] {type(e).__name__}: {e}")
        return False


def enseignee(phrase: str) -> bool:
    """Lui a-t-il appris lui-même ce que cette phrase veut dire (« quand je dis bonne nuit… ») ?"""
    if not actif():
        return False
    with _verrou:
        a = _index()["cles"].get(_lire(phrase).cle) if donnees()["appris"] else None
        return a is not None and a.get("source") == "dit"


def connue(phrase: str) -> bool:
    """Entendue sans « Jarvis », en conversation : est-ce, mot pour mot, un raccourci qui a déjà servi deux fois ?"""
    if not actif() or _POLITESSE.fullmatch(fold(phrase)):  # « bonne nuit » se dit aussi aux enfants : il faut « Jarvis »
        return False
    with _verrou:
        if not donnees()["appris"]:
            return False
        p = _lire(phrase)
        a = _index()["cles"].get(p.cle) if len(p.utiles) >= 2 else None
        return a is not None and (a.get("fois", 0) >= 2 or a.get("source") == "dit") and _pret(a, 1.0)


def _ordre(a: dict, dites: dict, p: T.Phrase, score: float) -> Order | None:
    import dataclasses
    fini = lambda: _rejoue(a["id"], p.texte, score)                                 # noqa: E731
    if a.get("vers"):
        texte = re.sub(r"\{(\w+)\}", lambda m: str((dites.get(m.group(1)) or {}).get("mots", "")), a["vers"])
        o = _direct(texte)
        if o is not None:
            avant = o.apres

            def apres() -> None:
                if callable(avant):
                    avant()
                fini()
            return dataclasses.replace(o, kind="appris", apres=apres)
        s = _suite(texte)
        if s is None or not s.ordres or s.reste or s.ignore:
            return None
        reply = direct.ensemble([_en_bref(o) for o in s.ordres])
        return Order("appris", "habitudes", {"action": "rejouer", "nom": a["id"], "vers": texte}, apres=fini, reply=reply,
                     dit=lambda fait: fait or reply, background=not any(o.confirmer for o in s.ordres))
    try:
        acts = [{"outil": x["outil"], "arguments": {k: v for k, v in ((k, T.remplir(v, dites)) for k, v in x["arguments"].items()) if v != ""}}
                for x in a["actions"]]
    except ValueError:
        return None
    for x in acts:
        spec = _spec(x["outil"], x["arguments"])            # « ouvre {appareil} » : « le garage » ne s'ouvre pas tout seul
        if spec is None or spec[0] == "accord" and a.get("risque") != "accord" or not _valide(x, a):
            return None
        for k in ("a_qui", "appareil", "nom"):              # « ma sœur » → Léa
            if k in x["arguments"] and (m := donnees()["mots"].get(_lire(str(x["arguments"][k]), False).cle)) and m["genre"] in ("personne", "mot", "appareil"):
                x["arguments"][k] = m["vers"]
    if len(acts) > 1:
        reply = direct.ensemble([replique(x, p)[0] or "C'est parti." for x in acts])
        return Order("appris", "habitudes", {"action": "rejouer", "nom": a["id"]}, reply=reply, dit=lambda fait: fait or reply, background=True, apres=fini)
    x = acts[0]
    dit, dire = replique(x, _lire(a["dit"]) if a.get("dit") else p)
    question = ""
    if a.get("risque") == "accord" and not _demande_deja(x["outil"]):
        question = f"{dit.rstrip('.')} ?" if dit else f"« {p.texte} », je le fais ?"
    return Order("appris", x["outil"], x["arguments"], reply=dit, dire=dire, apres=fini, confirmer=question,
                 background=x["outil"] == "ouvrir_application" and not question)


def _demande_deja(outil: str) -> bool:
    """L'outil pose-t-il lui-même sa question à chaque fois ?"""
    from .tools.registry import TOOLS
    t = TOOLS.get(outil)
    return outil == "ecrire_mail" or bool(t and t.always and t.confirm)


def _suite(texte: str):
    from .tools.registry import runtime
    _garde.n = getattr(_garde, "n", 0) + 1
    try:
        return direct.enchainer(texte, runtime.config or {})
    except Exception as e:
        print(f"[habitudes] {type(e).__name__}: {e}")
        return None
    finally:
        _garde.n -= 1


def _en_bref(o: Order) -> str:
    return o.reply or replique({"outil": o.tool, "arguments": o.args}, _lire(""))[0] or "C'est parti."


def _valide(x: dict, a: dict) -> bool:
    """Le dossier est toujours là, et aucun plus récent (« Compta 2027 ») n'est arrivé depuis."""
    if x["outil"] in ("ouvrir_fichier", "imprimer"):
        c = str(x["arguments"].get("chemin") or "")
        if re.search(r"^[A-Za-z]:[\\/]|^/|^\\\\", c) and not _existe(c):
            return False
        v = _voisin(c)
        if v and a.get("voisin") and v != a["voisin"]:
            return False
        if re.search(r"\.\w{2,5}$", c) and _plus_neuf(_lire(a["phrases"][0]), c):
            return False
    return True


def _plus_neuf(p: T.Phrase, chemin_: str) -> bool:
    """« ouvre la facture du garage » : une autre facture du garage, plus récente, est-elle arrivée à côté ?"""
    try:
        base, ext, n = os.stat(chemin_).st_mtime, os.path.splitext(chemin_)[1].lower(), 0
        for e in os.scandir(os.path.dirname(chemin_)):
            n += 1
            if n > 1500:                                    # un dossier énorme : on ne traîne pas
                return False
            if e.name.lower().endswith(ext) and os.path.normcase(e.path) != os.path.normcase(chemin_) and lien(p, os.path.splitext(e.name)[0]) >= 0.99 \
                    and e.stat().st_mtime > base:
                return True
    except OSError:
        pass
    return False


_VERBES_DITS = {"ouvre": "J'ouvre", "lance": "Je lance", "affiche": "J'affiche", "montre": "J'affiche", "allume": "J'allume", "eteins": "J'éteins",
                "ferme": "Je ferme", "mets": "Je mets", "monte": "Je monte", "baisse": "Je baisse", "coupe": "Je coupe", "remets": "Je remets",
                "augmente": "J'augmente", "diminue": "Je diminue", "active": "J'active", "desactive": "Je désactive", "range": "Je range",
                "regle": "Je règle", "passe": "Je passe", "arrete": "J'arrête", "quitte": "Je ferme", "demarre": "Je démarre", "reduis": "Je réduis",
                "agrandis": "J'agrandis", "vide": "Je vide", "enleve": "J'enlève"}


def _echo(p: T.Phrase) -> str:
    """« allume la lampe de mon bureau » → « J'allume la lampe de ton bureau. »"""
    if not p.utiles or p.utiles[0].i != 0 or p.utiles[0].cle not in _VERBES_DITS:
        return ""
    reste = re.sub(r"(?i)^[- ]*moi\b", "", p.texte[p.utiles[0].j:]).strip()
    reste = re.sub(r"(?i)\b(mon|ma|mes)\b", lambda m: "t" + m[1][1:].lower(), reste)
    return f"{_VERBES_DITS[p.utiles[0].cle]} {reste}." if reste and len(reste) <= 70 else ""


# ces outils rendent déjà une phrase qui se dit
_PARLE = {"volume", "media", "geste", "numeros", "encadre_meteo", "encadre_agenda", "encadre_taches", "encadre_machine", "plus_gros_dossiers", "fenetres",
          "plus_gros_fichiers", "preparer_journee", "titres_du_jour", "studio_app", "fichier_recent", "lire_media", "trier_fichiers", "tele",
          "fermer_application", "reglage_windows", "reglages", "profil_modele", "ecrire_mail", "creer_document", "outil_perso", "piloter_appli",
          "projet", "ressources", "carte_pc"}


def replique(x: dict, p: T.Phrase) -> tuple[str, bool]:
    """(phrase dite, dire plutôt la réponse de l'outil ?) : au présent, jamais « c'est fait » pour ce qui n'est pas vérifié."""
    outil, a = x["outil"], x["arguments"]
    c = cible(outil, a)
    if outil in OUVRIR and outil != "carte_pc" and c:
        return f"J'ouvre {c['nom']}.", False
    if outil == "minuteur":
        return f"Minuteur de {direct._say_duration(int(a.get('secondes') or 0))} lancé.", False
    if outil == "rappel":
        jour = ""
        try:
            from .tools.horloge import dire_jour, quand
            w = quand(str(a.get("heure")), str(a.get("jour") or ""), _maintenant())
            jour = dire_jour(w.date(), _maintenant().date()) + " " if w.date() != _maintenant().date() else ""
        except (ValueError, TypeError):
            pass
        return f"Je te le rappelle {jour}à {str(a.get('heure')).replace(':', ' h ')}.", False
    if outil == "taches":
        return "Ajouté à ta liste.", False
    if outil == "agenda":
        return "C'est dans ton agenda.", False
    if outil == "recherche_navigateur":
        return f"J'ouvre la recherche « {a.get('requete')} ».", False
    if outil == "refaire":
        return f"C'est parti : {str(a.get('nom')).replace('_', ' ')}.", False
    if outil == "capture_ecran":
        return "Capture d'écran enregistrée dans Images." if a.get("enregistrer") else "Capture prise.", False
    if outil == "alimentation":
        return {"verrouiller": "Je verrouille.", "veille": "Je mets le PC en veille.", "eteindre": "J'éteins le PC.",
                "redemarrer": "Je redémarre le PC."}.get(str(a.get("action")), ""), False
    if outil == "imprimer":
        return f"J'imprime {_nom_de(str(a.get('chemin')))}.", False
    if outil in _PARLE:
        return "", True
    return _echo(p) or "C'est parti.", False


def _rejoue(ident: str, phrase: str, score: float) -> None:
    """Un raccourci vient de marcher : compté dans une minute, s'il ne proteste pas."""
    with _verrou:
        d = donnees()
        _etat["rejoue"] = ident
        if _etat.get("echec") == ident:                     # une étape a raté : pas une réussite
            _etat["echec"] = ""
            return
        t = _maintenant().timestamp()
        d["attente"] = [x for x in d["attente"] if x.get("ident") != ident][-4:] + [
            {"t": t, "genre": "reprise", "ident": ident, "phrase": _dite(_lire(phrase)), "nouvelle": score < 0.999}]
        _change(False)


def executer(ident: str, vers: str = "") -> str:
    """Plusieurs actions d'affilée (outil habitudes, action rejouer). S'arrête au premier raté et le dit."""
    from .tools import registry
    a = next((x for x in donnees()["appris"] if x["id"] == ident), None)
    if a is None and not vers:
        return "ERREUR : raccourci inconnu."
    t0, faits = time.monotonic(), []

    def rate(quoi: str, texte: str) -> str:
        with _verrou:
            _etat["echec"] = ident
            if a is not None and a.get("source") != "dit":
                a["rates"] = a.get("rates", 0) + 1
                if a["rates"] >= 2:                         # deux ratés de suite : au modèle de retrouver comment faire
                    _retirer(a, "ne marche plus")
                _change()
        texte = re.sub(r"^ERREUR : ?", "", texte).split("\n")[0][:160]
        if not faits:
            return f"ERREUR : « {quoi} » : {texte}"
        dit = f"Par contre, « {quoi} » n'a pas marché : {texte}"
        if time.monotonic() - t0 > 0.9:                     # la réponse est déjà partie : le raté se dit à part
            try:
                registry.runtime.notify(dit)
            except Exception:
                pass
        return " ".join(faits) + " " + dit
    if vers:
        s = _suite(vers)
        if s is None:
            return "ERREUR : je ne sais plus le faire."
        for o in s.ordres:
            _garde.n = getattr(_garde, "n", 0) + 1
            try:
                dit = direct.run(o, registry.execute)
            finally:
                _garde.n -= 1
            if dit is None:
                return rate(_en_bref(o).rstrip("."), "l'outil a échoué")
            faits.append(dit)
        return direct.ensemble(faits)
    for x in a["actions"]:
        r = registry.execute(x["outil"], x["arguments"])
        texte = r.get("text", "") if isinstance(r, dict) else str(r)
        if texte.startswith(("ERREUR", "Action annulée")):
            return rate(decrire_action(x), texte)
        faits.append(replique(x, _lire(""))[0] or texte.split("\n")[0][:120])
    return direct.ensemble(faits)


# --------------------------------------------------------------------------- le sens (vecteurs), s'il est prêt
def _par_le_sens(p: T.Phrase) -> dict | None:
    """Une formulation toute différente, reconnue par le modèle de sens en 120 ms au plus. Seulement pour ouvrir ou
    afficher, si les valeurs, le verbe et la négation disent la même chose."""
    from . import gardes, second_cerveau
    s = _etat["sens"]
    if not s.get("v") or not second_cerveau._etat.get("sens") or time.time() - s.get("chaud", 0) > 540 or gardes.nature(p.texte) != "action":
        return None
    boite: dict = {}

    def demander() -> None:
        boite["v"] = second_cerveau.vecteurs([p.texte], timeout=VECTEUR_S * 4)
    fil = threading.Thread(target=demander, daemon=True, name="habitudes-sens")
    fil.start()
    fil.join(VECTEUR_S)
    v = (boite.get("v") or [None])[0]
    if not v:
        return None
    s["chaud"] = time.time()
    notes = []
    for a in donnees()["appris"]:
        if a.get("risque") != "libre" or a.get("trous") or a.get("vers") or not _pret(a, 1.0):
            continue
        famille, _ = _famille(a)
        for texte in a["phrases"]:
            w, q = s["v"].get(texte), _lire(texte)
            if not w or [x.valeur for x in q.valeurs()] != [x.valeur for x in p.valeurs()]:
                continue
            va, vb = q.utiles[0].classe, p.utiles[0].classe
            if va != vb and not (vb in famille and (va in famille or q.utiles[0].cle not in direct.FORMES)):
                continue                                    # « balance » n'a pas d'autre sens connu : ici, il ouvre
            notes.append((sum(x * y for x, y in zip(v, w)) / ((sum(x * x for x in v) * sum(y * y for y in w)) ** 0.5 + 1e-9), a))
    notes.sort(key=lambda x: -x[0])
    if not notes or notes[0][0] < SEUIL_SENS:
        return None
    autre = next((x for x, b in notes if b is not notes[0][1]), 0.0)
    return notes[0][1] if notes[0][0] - autre >= 0.04 else None


def preparer_sens(present: bool = True) -> int:
    """En fond, au calme : les vecteurs des phrases apprises (jamais pendant une demande). present : il s'en est servi il y a
    peu ; sinon le modèle de sens n'est pas tenu en mémoire pour rien."""
    from . import second_cerveau
    s = _etat["sens"]
    s.setdefault("v", {})
    if not second_cerveau._etat.get("sens"):
        return 0
    phrases = [x for a in donnees()["appris"] if a.get("risque") == "libre" and not a.get("trous") and not a.get("vers") for x in a["phrases"]]
    manquent = [x for x in phrases if x not in s["v"]][:64]
    if not manquent:
        if present and time.time() - s.get("chaud", 0) > 480 and phrases and second_cerveau.vecteurs(["ouvre"], timeout=60.0):
            s["chaud"] = time.time()                        # gardé prêt : la réponse tient alors dans les 120 ms
        return 0
    vs = second_cerveau.vecteurs(manquent, timeout=60.0)
    if not vs or len(vs) != len(manquent):
        return 0
    s["v"].update(zip(manquent, vs))
    s["v"] = {k: v for k, v in s["v"].items() if k in set(phrases)}
    s["chaud"] = time.time()
    return len(manquent)


# --------------------------------------------------------------------------- « non, pas ça »
_NON = r"(?:(?:ah|mais|euh|oh|bah|ben|hein)\W+)*(?:non|nan|nope)(?:\W+(?:non|nan))*"
_PAS_CA = (r"(?:(?:c'est|c'etait) )?pas (?:du tout |vraiment )?(?:ca|ce que (?:je|j'ai|j'avais) (?:voulais|veux|voulait|demande|dit|t'ai demande|t'ai dit)|celui[- ]la|celle[- ]la|"
           r"le bon|la bonne|les bons|les bonnes|cette? \w+|ce \w+[- ]la)|(?:c'est )?(?:pas |ce n'est pas )(?:le bon|la bonne) \w+|(?:c'est (?:le |la )?)?mauvaise? \w+|tu (?:t'es|te) tromp\w+|t'as (?:rien|mal) compris|"
           r"tu (?:n')?as (?:rien|mal) compris|c'est (?:faux|rate|une erreur)|(?:ce n'est|c'est) pas ce que je t'ai (?:dit|demande)|j'ai pas (?:dit|demande) ca")
_NUE = re.compile(rf"\W*(?:{_NON}|(?:{_NON}\W+)?(?:{_PAS_CA})(?:\W+(?:{_PAS_CA}|jarvis|enfin))*)\W*")
_REPRISE = re.compile(rf"\W*(?:{_NON}\W+(?:(?:{_PAS_CA})\W+)?|(?:{_PAS_CA})\W+)(?:(?:mais|en fait|plutot|enfin|je (?:voulais|veux|voulait) (?:dire |plutot )?|je parlais (?:de |d'|du |des )|"
                      r"j'ai dit |c'est |c'etait |je t'ai (?:dit|demande) )\W*)*(?P<x>\S.*?)\W*")
_DIRE = re.compile(r"\W*(?:je voulais (?:dire )?|je parlais (?:de |d'|du |des )|j'ai dit |pas \w+(?: \w+){0,3}, ?)(?P<x>\S.*?)\W*")
_LAISSE = re.compile(r"\W*(?:(?:non|bon|ok)\W+)*(?:merci|c'est bon|laisse(?: tomber| beton)?|rien|ca va|pas grave|tant pis|oublie(?: ca)?|annule(?: ca| tout)?|arrete|stop|"
                     r"(?:c'est )?bon|parfait|super|t'inquiete.*|ca ira)\b.*")


def correction(phrase: str) -> tuple[str, str] | None:
    """(« nue », « »), (« suite », ce qu'il voulait), (« laisse », « ») ou None si la phrase ne corrige rien."""
    t = " ".join(str(phrase or "").replace("’", "'").split())
    f = fold(t)
    f = re.sub(r"^\W*jarvis\W+", lambda m: " " * m.end(), f)
    if len(f.split()) > 16:
        return None
    if _NUE.fullmatch(f):
        return "nue", ""
    if _LAISSE.fullmatch(f):
        return "laisse", ""
    for rx in (_REPRISE, _DIRE):
        m = rx.fullmatch(f)
        if m and len(m["x"]) > 1:
            return "suite", t[m.start("x"):m.end("x")].strip(" .!?,")
    return None


def attendue(phrase: str) -> bool:
    """Cette phrase répond-elle à quelque chose qui attend (mail montré, rappel proposé, numéros à l'écran) ?"""
    try:
        from . import suites
        return suites.repond(phrase)
    except Exception:
        return False


def entendre(phrase: str) -> None:
    """Au début de chaque demande : corrige-t-il ce qui vient d'être fait ? Sinon, ce qui attendait est gardé."""
    if not actif():
        return
    with _verrou:
        t = _maintenant().timestamp()
        _etat["demande"], _etat["entendu"] = phrase, t
        d, last = donnees(), _etat["dernier"]
        c = correction(phrase)
        if c and attendue(phrase):                          # « non » répond au mail montré, au rappel proposé : pas une correction
            c = None
        if _etat["corrige"] and t - _etat["corrige"]["t"] > SUITE:
            _etat["corrige"] = None
        if last and c and t - last["t"] <= CORRIGE and not last.get("question"):
            if c[0] == "laisse":                            # « laisse tomber » : rien n'est appris, rien n'est remplacé
                d["attente"] = [x for x in d["attente"] if x.get("phrase") != _dite(_lire(last["phrase"]))]
                _etat["corrige"] = None
            else:
                _corriger(last, t)
            _etat["dernier"] = None
            _change(False)
            return
        # le même objet redemandé aussitôt autrement : la première fois n'avait sans doute pas marché. La même phrase, elle,
        # se rejoue telle quelle (« et si je te le redis ? ») : le modèle ne ferait rien d'autre, et il dirait « non » sinon
        if d["attente"]:
            p = _lire(phrase)
            for x in list(d["attente"]):
                if x.get("genre") or t - float(x.get("t", 0)) > CORRIGE:
                    continue
                q = _lire(x["phrase"])
                if x["actions"][0]["outil"] in _REPETE:
                    continue
                objet = {w.cle for w in q.utiles[1:]} & {w.cle for w in p.utiles[1:]}
                if p.cle != q.cle and objet and len(x["actions"]) == 1 and x["actions"][0]["outil"] in OUVRIR and T.proximite(p.utiles, q.utiles) < 0.9:
                    d["attente"].remove(x)
                    _change(False)
        _regler(t, force=bool(d["attente"]))


def _corriger(last: dict, t: float) -> None:
    d = donnees()
    p = _lire(last["phrase"])
    d["attente"] = [x for x in d["attente"] if x.get("phrase") != _dite(p) and x.get("ident") != (last.get("ident") or "-")]
    a = next((x for x in d["appris"] if x["id"] == last["ident"]), None) if last.get("ident") else None
    if a is None and last["voie"] == "modele" and last.get("actions"):       # retenue entre-temps (redite, relecture des journaux)
        a = next((x for x in d["appris"] if x.get("source") != "dit" and x.get("fois", 0) <= 1 and _memes(x["actions"], last["actions"])
                  and any(_lire(y).cle == p.cle for y in x["phrases"])), None)
    if a is not None:
        _retirer(a, "corrigé")
    elif last["voie"] == "direct":
        for k, m in list(d["mots"].items()):                # un surnom appris l'a égaré
            if m.get("source") != "dit" and _contient(p, k):
                oublier_mot(k)
    _etat["corrige"] = {"phrase": last["phrase"], "voie": last["voie"], "actions": last.get("actions") or [], "t": t}


def _retirer(a: dict, pourquoi: str) -> None:
    d = donnees()
    d["appris"] = [x for x in d["appris"] if x["id"] != a["id"]]
    d["retires"] = d["retires"][-(MAX["retires"] - 1):] + [{**a, "retire": _jour(), "pourquoi": pourquoi}]
    _log(f"retiré ({pourquoi}) : « {a['phrases'][0]} »")
    _change()


def fait(suite, dits: list[str]) -> None:
    """Après des ordres directs réussis : l'habitude est comptée, et l'action peut remplacer celle qu'il vient de refuser."""
    if not actif() or suite is None:
        return
    with _verrou:
        t = _maintenant().timestamp()
        n = min(len(dits), len(suite.ordres))
        faits = [(o, x) for o, x in zip(suite.ordres[:n], suite.textes[:n]) if o.tool]
        rejoue, _etat["rejoue"] = _etat.get("rejoue", ""), ""
        for o, x in faits:
            _compter(o.tool, o.args, t, x)
        if not faits:                                       # l'heure, un calcul : rien à corriger
            _etat["dernier"] = None
            return
        o, texte = faits[-1]
        c = _etat["corrige"]
        if c and t - c["t"] <= SUITE and len(faits) == 1 and o.kind not in ("choix", "choix_annule") and o.tool != "habitudes":
            _apprendre_origine(c, [{"outil": o.tool, "arguments": o.args, "ok": True}], t, texte)
        _etat["dernier"] = {"t": t, "phrase": texte, "voie": "appris" if o.kind == "appris" else "direct", "question": False, "kind": o.kind,
                            "ident": rejoue if o.kind == "appris" else "",
                            "actions": [{"outil": o.tool, "arguments": o.args}] if o.tool != "habitudes" else []}


def corrigeable() -> dict | None:
    """La dernière action faite sans le modèle, si « non, pas ça » la vise (déjà retirée par entendre, ou pas encore)."""
    c = _etat["corrige"]
    if c and c["t"] == _etat.get("entendu") and _maintenant().timestamp() - c["t"] <= CORRIGE:
        return c if c["voie"] != "modele" else None
    x = _etat["dernier"]
    if not x or x["voie"] == "modele" or _maintenant().timestamp() - x["t"] > CORRIGE:
        return None
    return x


# --------------------------------------------------------------------------- ses mots
_VERBE_OUVRIR = re.compile(r"(?:ouvre|lance|demarre|affiche|montre|va|vas|mets|veux|sors)")


def _objet(p: T.Phrase) -> str:
    """« ouvre-moi la compta » → « la compta » (avec son article) ; « » si la phrase dit autre chose."""
    if len(p.utiles) < 2 or not _VERBE_OUVRIR.fullmatch(p.utiles[0].cle) or p.utiles[0].i != 0 or len(p.utiles) > 6:
        return ""
    return re.sub(r"(?i)^[- ]*(?:moi\b)?\s*(?:(?:voir )?(?:sur|dans) )?", "", p.texte[p.utiles[0].j:]).strip(" .!?,")


def _mot_nouveau(p: T.Phrase, acts: list[dict]) -> dict | None:
    """« ouvre la compta » a fini par ouvrir Comptabilité 2026 : « la compta », c'est ça."""
    if len(acts) != 1:
        return None
    outil, a = acts[0]["outil"], acts[0]["arguments"]
    if outil == "ecrire_mail":
        m = re.search(r"\ba ((?:ma|mon|le|la|mes) \w+)\b", p.plate)
        if m and a.get("a_qui") and not T.marques(a["a_qui"]) and not _dans(str(a["a_qui"]), p.texte):
            return {"dit": p.texte[m.start(1):m.end(1)], "genre": "personne", "vers": str(a["a_qui"]), "nom": str(a["a_qui"])}
        return None
    if outil == "projet" and not T.marques(a.get("nom")):
        x = re.sub(r"(?i)^(?:le |mon )?projet (?:de |du |des |d')?", "", _objet(p))
        return {"dit": x, "genre": "projet", "vers": str(a["nom"]), "nom": str(a["nom"])} if x and not _dans(str(a["nom"]), x) else None
    if outil == "maison" and a.get("appareil") and not T.marques(a["appareil"]):       # « allume le sapin » : la guirlande
        x = re.sub(r"(?i)^[- ]*(?:moi\b)?\s*", "", p.texte[p.utiles[0].j:]).strip(" .!?,") if p.utiles and p.utiles[0].i == 0 else ""
        q = _lire(x, False)
        if x and 1 <= len(q.utiles) <= 3 and all(y.genre == "mot" for y in q.utiles) and not lien(p, str(a["appareil"])) \
                and not any(T._pareil(y, z, frozenset(), frozenset()) for y in _lire(str(a["appareil"]), False).utiles for z in p.utiles):
            return {"dit": x, "genre": "appareil", "vers": str(a["appareil"]), "nom": str(a["appareil"])}
        return None
    if outil not in OUVRIR:
        return None
    x = _objet(p)
    q = _lire(x, False)
    if not x or not 1 <= len(q.utiles) <= 4 or any(y.genre not in ("mot", "nombre") for y in q.utiles) or T.marques(next(iter(a.values()), "")):
        return None
    if all(y.classe in ("dossier", "appli", "fichier", "site", "page", "truc", "machin", "bidule", "chose") for y in q.utiles):
        return None
    k = q.cle
    if _direct(f"ouvre {x}") is not None and k not in donnees()["mots"]:        # un nom déjà connu : rien à retenir de plus
        return None
    c = cible(outil, a)
    if c is None or c["genre"] == "fichier" and lien(p, c["nom"]) < 0.99:
        return None
    vers = str(a.get("url") or a.get("chemin") or a.get("nom") or "")
    return {"dit": x, "genre": c["genre"], "vers": vers, "nom": c["nom"]}


def _sur_la_carte(mot: dict) -> dict | None:
    """L'entrée de la carte du PC que ce surnom peut désigner (dossier, fichier, application), sinon None."""
    from . import carte_pc
    if mot["genre"] in ("dossier", "fichier"):
        return {"chemin": mot["vers"], "genre": mot["genre"]} if _existe(mot["vers"]) else None
    if mot["genre"] == "app":
        for e in carte_pc.carte():
            if e["genre"] == "app" and key(mot["vers"]) in (key(e["nom"]), key(e.get("cible") or "")):
                return e
        r = carte_pc.resoudre(mot["vers"], "app")
        return r["items"][0] if r["etat"] == "un" and r["scores"][0] >= 0.95 else None
    return None


def _poser_mot(m: dict, source: str = "") -> bool:
    if not m.get("dit"):
        return False
    from . import carte_pc
    d = donnees()
    k = _lire(m["dit"], False).cle
    if not k:
        return False
    vieux = d["mots"].get(k)
    if vieux and vieux.get("source") == "dit" and source != "dit":
        return False
    e = _sur_la_carte(m)
    if e is not None:
        carte_pc.apprendre_alias(m["dit"], e["chemin"], m["genre"], suivre=not m.get("fige"))
    d["mots"][k] = {"dit": m["dit"], "genre": m["genre"], "vers": m["vers"], "nom": m.get("nom") or m["vers"], "carte": e is not None,
                    "fois": (vieux or {}).get("fois", 0) + 1, "dernier": _jour(), **({"source": source} if source else {}), **({"fige": True} if m.get("fige") else {})}
    _log(f"son mot : « {m['dit']} » = {m.get('nom') or m['vers']}")
    _change()
    return True


def oublier_mot(cle: str) -> dict | None:
    from . import carte_pc
    d = donnees()
    m = d["mots"].pop(cle, None)
    if m is None:
        return None
    if m.get("carte"):
        carte_pc.oublier_alias(m["dit"])
    d["retires"] = d["retires"][-(MAX["retires"] - 1):] + [{"mot": cle, **m, "retire": _jour()}]
    _log(f"mot oublié : « {m['dit']} »")
    _change()
    return m


def _a_jour(m: dict) -> str:
    """Ce que ce mot désigne aujourd'hui (« le dossier Comptabilité 2026 (C:\\…) »), d'après la carte du PC : un surnom posé
    ou retiré ailleurs compte ici aussi, et un voisin plus récent est signalé. « » : ce mot ne veut plus rien dire."""
    from . import carte_pc
    if m.get("carte") and m["genre"] in ("dossier", "fichier"):
        a = carte_pc._usage().get("alias", {}).get(carte_pc.normaliser(m["dit"]))
        if a is None or not _existe(a["chemin"]):
            return ""
        if a["chemin"] != m["vers"]:
            m.update(vers=a["chemin"], nom=_nom_de(a["chemin"]))
        v = carte_pc.plus_recent(m["vers"]) if a.get("voisin") else ""
        if v and v != a["voisin"]:
            return f"jusqu'ici {m['nom']}, mais « {v} » vient d'apparaître à côté ({os.path.dirname(m['vers'])})"
    genre = {"app": "le logiciel ", "dossier": "le dossier ", "fichier": "le fichier ", "site": "le site ", "projet": "le projet ", "appareil": "l'appareil "}.get(m["genre"], "")
    return f"{genre}{m['nom']}" + (f" ({m['vers']})" if m["vers"] != m["nom"] else "")


def _contient(p: T.Phrase, cle: str) -> tuple[int, int] | None:
    """Où ce mot à lui est dit dans la phrase (suite de mots utiles), sinon None."""
    q = next((_lire(m["dit"], False).utiles for k, m in donnees()["mots"].items() if k == cle), [])
    if not q:
        return None
    for i in range(len(p.utiles) - len(q) + 1):
        if all(T._pareil(x, y, frozenset(), frozenset()) >= 0.95 for x, y in zip(q, p.utiles[i:i + len(q)])):
            return i, i + len(q)
    return None


def _avec_ses_mots(p: T.Phrase) -> Order | None:
    """« ouvre le site de la mairie » : le site qu'il appelle ainsi ; « ouvre mon boulot » : ce qu'il a dit que ça voulait dire."""
    import dataclasses
    d = donnees()
    if not d["mots"] or len(p.utiles) < 2 or T.contextuelle(p) or T.niee(p):
        return None
    for k, m in d["mots"].items():
        ou = _contient(p, k) if not m.get("carte") else None
        if ou is None:
            continue
        if m["genre"] == "site":
            if _VERBE_OUVRIR.fullmatch(p.utiles[0].cle) and ou == (1, len(p.utiles)):
                return Order("appris", "ouvrir_url", {"url": m["vers"]}, f"J'ouvre {m['nom']}.", apres=lambda k=k: _mot_servi(k))
        elif m["genre"] == "appareil":                      # « éteins le sapin » quand « éteins la guirlande » est connu
            i = p.utiles[ou[0]].i
            neuf = re.sub(r"(?i)(?:\b(?:le|la|les|mon|ma|mes) |\bl')$", "", p.texte[:i]) + m["vers"] + p.texte[p.utiles[ou[1] - 1].j:]
            a, score, dites = chercher(neuf)
            o = _ordre(a, dites, p, score) if a is not None and a.get("actions") and a["actions"][0]["outil"] == "maison" else None
            if o is not None:
                return o
        elif m["genre"] == "mot":
            i, j = p.utiles[ou[0]].i, p.utiles[ou[1] - 1].j
            i -= len(re.search(r"(?i)(?:\b(?:le|la|les|mon|ma|mes) |\bl')?$", p.texte[:i])[0])
            o = _direct(p.texte[:i] + m["vers"] + p.texte[j:])
            if o is not None:
                avant = o.apres
                return dataclasses.replace(o, kind="appris", apres=lambda k=k: (avant() if callable(avant) else None, _mot_servi(k)))
    return None


def _mot_servi(cle: str) -> None:
    m = donnees()["mots"].get(cle)
    if m:
        m["fois"], m["dernier"] = m.get("fois", 0) + 1, _jour()
        _change(False)


def vocabulaire(maxi: int = 10) -> list[str]:
    """Ses mots les plus employés, soufflés à la transcription (« la compta », « le truc de vidéo », « Blender »)."""
    if not actif():
        return []
    with _verrou:
        mots = sorted((m for m in donnees()["mots"].values() if m.get("fois", 0) >= 2 or m.get("source") == "dit"), key=lambda m: -m.get("fois", 0))
        return [m["dit"] for m in mots[:maxi] if len(m["dit"]) <= 30]


def bloc(phrase: str) -> str:
    """Ce que le modèle doit savoir de ses mots, pour CETTE phrase : cinq lignes au plus, rien si rien ne la concerne."""
    if not actif():
        return ""
    with _verrou:
        d = donnees()
        if not d["mots"] and not d["appris"]:
            return ""
        p = _lire(phrase)
        lignes = []
        for k, m in d["mots"].items():
            if _contient(p, k) and (quoi := _a_jour(m)):
                lignes.append(f"- « {m['dit']} » : {quoi}")
        dits = {x.cle for x in p.utiles if x.genre == "mot"}
        proches = []
        for a in d["appris"]:
            if a.get("fois", 0) < 1 or any(x["outil"] == "ouvrir_fichier" and not _existe(str(x["arguments"].get("chemin"))) for x in a["actions"]):
                continue
            mots = {x.cle for x in _lire(a["phrases"][0], not a.get("trous")).utiles if x.genre == "mot"}
            commun = len(mots & dits) / max(len(mots | dits), 1)
            if a.get("cerveau") and mots <= dits:
                commun = 1.0
            if commun >= 0.5:
                proches.append((commun, a))
        for _, a in sorted(proches, key=lambda x: (-x[0], -x[1].get("fois", 0)))[:3]:
            quoi = f"« {a['vers']} »" if a.get("vers") else " puis ".join(
                x["outil"] + "(" + ", ".join(f"{k}={v}" for k, v in x["arguments"].items()) + ")" for x in a["actions"])
            lignes.append(f"- quand il dit « {a['phrases'][0]} » : {quoi}"[:240])
            if v := next((v for x in a["actions"] if a.get("voisin") and x["outil"] == "ouvrir_fichier"
                          and (v := _voisin(str(x["arguments"].get("chemin")))) != a["voisin"]), ""):
                lignes[-1] += f" ; mais « {v} » vient d'apparaître à côté"
        lignes = lignes[:5]
        return "[Ses mots à lui, déjà appris :\n" + "\n".join(lignes) + "]\n" if lignes else ""


# --------------------------------------------------------------------------- ses habitudes
def _compter(outil: str, a: dict, t: float, dit: str = "") -> None:
    """Ce qu'il ouvre, allume ou éteint : à quelle heure, après quoi. dit : la phrase, quand elle ne demandait que ça (une
    phrase qui fait déjà tout d'un coup n'a pas besoin d'une routine)."""
    if outil == "habitudes":
        x = next((x for x in donnees()["appris"] if x["id"] == (a or {}).get("nom")), None)
        for act in (x or {}).get("actions") or []:
            _compter(act["outil"], act["arguments"], t)
        return
    a = {k: v for k, v in (a or {}).items() if v not in (None, "")}
    spec, c = _spec(outil, a), cible(outil, a)
    if spec is None or c is None or not c["genre"]:
        return
    d, quand = donnees(), dt.datetime.fromtimestamp(t)
    u = d["usage"].setdefault(c["cle"], {"nom": c["nom"], "genre": c["genre"], "fois": 0, "heures": {}})
    u.update(nom=c["nom"], genre=c["genre"], action={"outil": outil, "arguments": a}, fois=u.get("fois", 0) + 1, dernier=quand.strftime("%Y-%m-%d"))
    if dit and len(dit) <= 60:
        u["dit"] = _dite(_lire(dit))
    h = u.setdefault("heures", {})
    h[str(quand.hour)] = h.get(str(quand.hour), 0) + 1
    if dit and spec[0] != "accord" and a.get("action") != "regler":        # une serrure ne sera jamais dans une routine
        jour = d["jours"].setdefault(quand.strftime("%Y-%m-%d"), [])
        if jour and jour[-1][1] != c["cle"] and _ecart(jour[-1][0], quand) <= 15:
            s = f"{jour[-1][1]} > {c['cle']}"
            d["suites"][s] = d["suites"].get(s, 0) + 1
        if len(jour) < 40:
            jour.append([quand.strftime("%H:%M"), c["cle"]])
    _change(False)


def _ecart(hhmm: str, quand: dt.datetime) -> float:
    h, m = (int(x) for x in hhmm.split(":"))
    return quand.hour * 60 + quand.minute - (h * 60 + m)


def _poids(cle: str, quand: dt.datetime) -> float:
    """À quel point cette chose fait partie de ses habitudes, à cette heure-ci."""
    u = donnees()["usage"].get(cle)
    if not u:
        return 0.0
    a_cette_heure = sum(n for h, n in (u.get("heures") or {}).items() if min(abs(int(h) - quand.hour), 24 - abs(int(h) - quand.hour)) <= 1)
    jour = donnees()["jours"].get(quand.strftime("%Y-%m-%d")) or []
    suite = donnees()["suites"].get(f"{jour[-1][1]} > {cle}", 0) if jour and _ecart(jour[-1][0], quand) <= 15 else 0
    return u["fois"] + 2 * a_cette_heure + 3 * suite


def departager(items: list[dict]) -> dict | None:
    """Deux candidats de la carte du PC se valent : celui qu'il ouvre toujours, si l'habitude est nette. Sinon None (on demande)."""
    if not actif() or len(items) < 2:
        return None
    from . import carte_pc
    with _verrou:
        quand, notes = _maintenant(), []
        for e in items:
            c = cible(*carte_pc.commande(e))
            cles = [c["cle"]] if c else []
            if e["genre"] == "app":
                cles.append("app:" + key(e["nom"]))
            u = max((donnees()["usage"].get(k, {}).get("fois", 0) for k in cles), default=0)
            notes.append((max((_poids(k, quand) for k in cles), default=0.0), u, e))
        notes.sort(key=lambda x: -x[0])
        (n1, fois, e), (n2, _, _) = notes[0], notes[1]
        moule = lambda x: re.sub(r"\d+", "#", fold(x["nom"]))                       # noqa: E731
        if any(x is not e and moule(x) == moule(e) and x["nom"] != e["nom"] for x in items):
            return None                                     # « Compta 2026 » ou « Compta 2027 » : l'habitude ne dit pas laquelle
        return e if fois >= 4 and n1 >= 4 * max(n2, 1) else None


# --- la routine, proposée une seule fois ---------------------------------------
MOMENTS = (("matin", 5, 12, "Tous les matins", "au boulot"), ("midi", 12, 14, "Tous les midis", "ma pause"),
           ("apres-midi", 14, 18, "Tous les après-midi", "on reprend"), ("soir", 18, 24, "Tous les soirs", "ma soirée"))


def _mot_libre(mot: str) -> bool:
    """Ce mot ne sert encore à rien d'autre (procédure, raccourci, ordre connu)."""
    return key(mot) not in direct._procedures() and _lire(mot).cle not in _index()["cles"] and _direct(mot) is None


def routine_vue(quand: dt.datetime | None = None) -> dict | None:
    """Au moins trois choses demandées une par une, au même moment, cinq jours sur les sept derniers jours actifs."""
    now = quand or _maintenant()
    d = donnees()
    moment = next((m for m in MOMENTS if m[1] <= now.hour < m[2]), None)
    if moment is None:
        return None
    vus = []
    for jour, liste in sorted(d["jours"].items()):
        ici = [(h, c) for h, c in liste if moment[1] <= int(h[:2]) < moment[2]]
        if ici:
            debut = dt.datetime.combine(dt.date.fromisoformat(jour), dt.time.fromisoformat(ici[0][0]))
            vus.append((jour, list(dict.fromkeys(c for h, c in ici if 0 <= (dt.datetime.combine(debut.date(), dt.time.fromisoformat(h)) - debut).seconds <= 1500))))
    vus = vus[-7:]
    if len(vus) < 5 or vus[-1][0] != now.strftime("%Y-%m-%d"):
        return None
    compte: dict[str, int] = {}
    for _, cles in vus:
        for c in cles:
            compte[c] = compte.get(c, 0) + 1
    besoin = 5 if len(vus) < 7 else 6
    choisies = [c for c in vus[-1][1] if compte.get(c, 0) >= min(besoin, len(vus)) and d["usage"].get(c, {}).get("action")]
    if not 3 <= len(choisies) <= 6:
        return None
    ident = moment[0] + ":" + "+".join(sorted(choisies))
    if any(r["id"] == ident or r["moment"] == moment[0] and len(set(r["cles"]) & set(choisies)) >= 2 for r in d["routines"]):
        return None                                         # déjà proposée (acceptée ou non) : on n'insiste jamais
    eteint = sum(str(d["usage"][c]["action"]["arguments"].get("action")) in ("eteindre", "fermer") for c in choisies)
    mots = (["mode nuit"] if moment[0] == "soir" and 2 * eteint > len(choisies) else []) + [moment[4], f"ma routine du {moment[0]}", "comme d'habitude"]
    return {"id": ident, "moment": moment[0], "cles": choisies, "dit": moment[3], "mot": next((m for m in mots if _mot_libre(m)), mots[-1])}


_LIEUX = ("app", "dossier", "fichier", "site")


def _etapes_dites(cles: list[str], tu: bool = True) -> str:
    """« tu ouvres Outlook, Chrome et Comptabilité 2026 », ou ses propres phrases dès qu'il y a une lampe ou la télé."""
    us = [donnees()["usage"][c] for c in cles]
    if all(u["genre"] in _LIEUX for u in us):
        return ("tu ouvres " if tu else "j'ouvre ") + _enumere([u["nom"] for u in us])
    return ("tu me demandes : " if tu else "je fais tout ça : ") + _enumere([f"« {u.get('dit') or decrire_action(u['action'])} »" for u in us])


def _enumere(noms: list[str]) -> str:
    return ", ".join(noms[:-1]) + (" et " if len(noms) > 1 else "") + noms[-1] if noms else ""


def proposer(core) -> dict | None:
    """Au calme, juste après que la routine a été faite : la question, une seule fois dans la vie de cette routine."""
    from .tools.registry import runtime
    from .engagements import _calme
    with _verrou:
        if (runtime.config or {}).get("routines_proposees", True) is False:
            return None
        d = donnees()
        if any(t - 3 * 86400 < r.get("quand", 0) for t in (_maintenant().timestamp(),) for r in d["routines"]):
            return None                                     # au plus une proposition tous les trois jours
        r = routine_vue()
        if r is None or not _calme(core):
            return None
        r.update(etat="proposee", quand=_maintenant().timestamp(), demande=int(runtime.demande or 0),
                 etapes=[d["usage"][c]["action"] for c in r["cles"]], fait=_etapes_dites(r["cles"], False))
        dit = _etapes_dites(r["cles"])
        d["routines"].append(r)                             # noté AVANT de parler : jamais deux fois
        _change(False)
    core.notify(f"Au fait. {r['dit']}, {dit}. Je te le fais d'un mot ? Dis mon nom, puis oui : ce sera « {r['mot']} ». "
                "Ou oui, avec le mot que tu veux.")
    return r


def routine_en_attente() -> dict | None:
    from .tools.registry import runtime
    r = next((r for r in reversed(donnees()["routines"]) if r.get("etat") == "proposee"), None)
    if r and _maintenant().timestamp() - r["quand"] < 300 and int(runtime.demande or 0) - int(r.get("demande", -9)) <= 1:
        return r
    return None


def repondre_routine(oui: bool, mot: str = "") -> str:
    from .tools import savoir
    from .tools.registry import runtime
    with _verrou:
        r = routine_en_attente()
        if r is None:
            return "ERREUR : aucune routine proposée en attente."
        if not oui:
            r["etat"] = "refusee"
            _change(False)
            return "D'accord, je ne te le proposerai plus."
        mot = " ".join(mot.split()).strip(" .!?,«»\"") or r["mot"]
        nom = re.sub(r"[^a-z0-9]+", "_", fold(mot)).strip("_")[:40]
        if not nom or not _mot_libre(mot):
            r.update(quand=_maintenant().timestamp(), demande=int(runtime.demande or 0))
            _change(False)
            return f"« {mot} » sert déjà à autre chose. Redis oui, avec un autre mot."
        out = savoir.apprendre_procedure(nom, f"Sa routine ({r['moment']}) : {r['fait']}.", [
            {"outil": e["outil"], "arguments": e["arguments"]} for e in r["etapes"]])
        if out.startswith("ERREUR"):
            return out
        r.update(etat="acceptee", mot=mot, procedure=nom)
        _change(False)
    return f"C'est noté. Dis « {mot} » et {r['fait']}."


# --------------------------------------------------------------------------- enseigner, lister, oublier
def enseigner(x: str, y: str) -> str:
    """« Quand je dis X, je veux dire Y » : Y est un ordre, ou le nom de quelque chose."""
    from . import carte_pc, gardes
    from .tools import annulation
    from .tools.souvenirs import secret
    dit = re.sub(r"(?i)^(?:juste |simplement )", "", " ".join(str(x or "").split()).strip(" .!?,;:«»\""))
    p = _lire(dit)
    vers = " ".join(str(y or "").split()).strip(" .!?,;:«»\"")
    if not p.utiles or not vers or len(p.utiles) > 8 or len(vers) > 200:
        return "ERREUR : il me faut ce que tu dis, et ce que ça veut dire."
    if secret(vers) or secret(dit):
        return "Je ne garde ni code ni mot de passe dans mes raccourcis."
    if re.fullmatch(r"\W*(?:ca|cela|ceci|oui|non|stop|merci|jarvis)\W*", fold(dit)):
        return f"« {dit} » sert à trop de choses, choisis un autre mot."
    if p.cle == _lire(vers).cle:
        return "C'est la même chose, je n'ai rien à retenir."
    with _verrou:
        d = donnees()
        ordre = direct.nettoyer(vers)
        s = _suite(ordre)
        nom_seul = gardes.nature(ordre) != "action" and not re.match(rf"{direct._ORDRE}\b", fold(ordre))
        if s is not None and s.ordres and not s.reste and not s.ignore and not (nom_seul and s.ordres[0].kind == "procedure"):
            nouveau = {"vers": ordre}
        elif nom_seul:
            genre = carte_pc.genre_demande(vers)
            r = carte_pc.resoudre(vers, genre, prefere="" if genre else "app")
            site = direct._site(vers)
            if r["etat"] == "un":
                e = r["items"][0]
                mot = {"dit": dit, "genre": e["genre"], "vers": e["chemin"] if e["genre"] != "app" else e.get("cible") or e["nom"], "nom": e["nom"],
                       "fige": bool(re.search(r"\d", vers))}
            elif site:
                mot = {"dit": dit, "genre": "site", "vers": direct.SITES[site][1], "nom": direct.SITES[site][0]}
            else:
                mot = {"dit": dit, "genre": "mot", "vers": vers, "nom": vers}
            _poser_mot(mot, "dit")
            k = _lire(dit, False).cle
            annulation.record(f"mot « {dit} »", lambda: oublier_mot(k))
            return f"C'est noté : {dit}, c'est {mot['nom']}."
        else:
            nouveau = {"vers": ordre, "cerveau": True}      # il faudra réfléchir : le modèle le saura
        vieux = _index()["cles"].get(p.cle)
        if vieux is not None:
            _retirer(vieux, "remplacé")
        d = donnees()
        a = {"id": _nouvel_id(), "phrases": [dit], "actions": [], "risque": "exact", "source": "dit", "fois": 1, "cree": _jour(),
             "dernier": _jour(), **nouveau}
        d["appris"].append(a)
        d["bloques"].pop(p.cle, None)
        _change()
        annulation.record(f"raccourci « {dit} »", lambda: _oublier_id(a["id"]))
    return f"C'est noté. Quand tu dis « {dit} », " + (_a_faire(s) if not nouveau.get("cerveau") else f"je comprends « {vers} »") + "."


def _a_faire(s) -> str:
    dits = direct.ensemble([_en_bref(o) for o in s.ordres]).rstrip(".")
    return dits[:1].lower() + dits[1:] if dits else "je le fais"


def _oublier_id(ident: str) -> None:
    with _verrou:
        a = next((x for x in donnees()["appris"] if x["id"] == ident), None)
        if a is not None:
            _retirer(a, "annulé")


def oublier(quoi: str = "") -> str:
    """« oublie ce raccourci » (le dernier appris ou rejoué), « oublie le raccourci balance la compta », « oublie tout »."""
    from .tools import annulation, savoir
    with _verrou:
        d = donnees()
        _regler(_maintenant().timestamp(), force=True)
        dit = re.sub(r"(?i)^(?:le |la |mon |ma |ce |cette )?(?:raccourci|mot|habitude|routine)s? ?(?:(?:de|du|des|d'|pour|qui dit) ?)?", "",
                     " ".join(str(quoi or "").split())).strip(" .!?,«»\"")
        if fold(dit) == "tout":
            n = len(d["appris"]) + len(d["mots"])
            for k in list(d["mots"]):
                oublier_mot(k)
            d["retires"] = (d["retires"] + d["appris"])[-MAX["appris"]:]
            d["appris"], d["attente"], d["bloques"] = [], [], {}
            _change()
            return f"C'est oublié : {n} raccourcis et mots." if n else "Je n'avais encore rien appris."
        if not dit:
            last = _etat["dernier"] or {}
            a = next((x for x in d["appris"] if x["id"] == (last.get("ident") or _etat.get("rejoue") or "-")), None)
            a = a or next((x for x in reversed(d["appris"]) if x.get("dernier") == _jour()), None)
            if a is None:
                return "ERREUR : quel raccourci ? Dis « oublie le raccourci », puis la phrase."
            _retirer(a, "oublié")
            annulation.record(f"oubli de « {a['phrases'][0]} »", lambda: remettre(a["id"]))
            return f"C'est oublié : « {a['phrases'][0]} »."
        p = _lire(dit)
        cle_mot = _lire(dit, False).cle
        a = _index()["cles"].get(p.cle) or next((x for x in d["appris"] if any(_lire(y).cle == p.cle for y in x["phrases"])), None)
        if a is None and cle_mot not in d["mots"]:
            notes = sorted(((max(T.proximite(_lire(y).utiles, p.utiles) for y in x["phrases"]), x) for x in d["appris"]), key=lambda z: -z[0])
            a = notes[0][1] if notes and notes[0][0] >= 0.9 else None
        fait_ = []
        if a is not None:
            _retirer(a, "oublié")
            annulation.record(f"oubli de « {a['phrases'][0]} »", lambda: remettre(a["id"]))
            fait_.append(a["phrases"][0])
        m = oublier_mot(cle_mot)
        if m:
            fait_.append(m["dit"])
        r = next((r for r in d["routines"] if r.get("etat") == "acceptee" and key(r.get("mot", "")) == key(dit)), None)
        if r is not None and not savoir.procedures("supprimer", r["procedure"]).startswith("ERREUR"):
            r["etat"] = "refusee"
            fait_.append(r["mot"])
        return f"C'est oublié : « {fait_[0]} »." if fait_ else f"ERREUR : je n'ai rien appris pour « {dit} »."


def remettre(ident: str = "") -> str:
    """Le dernier raccourci (ou mot) retiré revient."""
    with _verrou:
        d = donnees()
        x = next((x for x in reversed(d["retires"]) if not ident or x.get("id") == ident), None)
        if x is None:
            return "ERREUR : je n'ai rien retiré récemment."
        d["retires"].remove(x)
        propre = {k: v for k, v in x.items() if k not in ("retire", "pourquoi", "mot")}
        if x.get("mot"):
            _poser_mot({k: propre[k] for k in ("dit", "genre", "vers", "nom", "fige") if k in propre}, propre.get("source", ""))
            return f"C'est remis : « {x['dit']} »."
        d["appris"].append(propre)
        for y in propre["phrases"]:
            d["bloques"].pop(_lire(y).cle, None)
        _change()
        return f"C'est remis : « {propre['phrases'][0]} »."


def decrire_action(x: dict) -> str:
    outil, a = x["outil"], x["arguments"]
    c = cible(outil, a)
    montre = lambda v: T._MARQUE.sub("…", str(v))                                   # noqa: E731
    if outil in OUVRIR and c:
        return f"{'ferme' if a.get('action') == 'fermer' else 'ouvre'} {montre(c['nom'])}"
    simples = {"minuteur": "lance un minuteur", "rappel": "met un rappel", "taches": "ajoute à ta liste", "agenda": "ajoute à ton agenda",
               "ecrire_mail": "prépare un mail", "fermer_application": f"ferme {montre(a.get('nom'))}", "refaire": f"refait {montre(a.get('nom')).replace('_', ' ')}"}
    if outil in simples:
        return simples[outil]
    return " ".join(montre(a[k]) for k in (_CHOIX.get(outil, "action"), "appareil", "valeur", "niveau", "type", "quand", "titre", "nom", "requete") if a.get(k) not in (None, "")) \
        or outil.replace("_", " ")


def decrire(a: dict) -> str:
    return f"« {T.accentuer(a.get('dit') or a['vers'])} »" if a.get("vers") or a.get("dit") else _enumere([decrire_action(x) for x in a["actions"]])


def lister() -> str:
    """« Qu'est-ce que tu as appris ? » : l'essentiel à la voix, tout dans l'encadré."""
    with _verrou:
        d = donnees()
        _regler(_maintenant().timestamp())
        appris = sorted(d["appris"], key=lambda a: (-a.get("fois", 0), a.get("dernier", "")))
        mots = sorted(d["mots"].values(), key=lambda m: -m.get("fois", 0))
        routines = [r for r in d["routines"] if r.get("etat") == "acceptee"]
        if not appris and not mots and not routines:
            return "Rien encore. J'apprends au fil de tes demandes : ce qui a marché une fois se refera tout seul."
        lignes = ([[f"« {m['dit']} »", m["nom"], "un mot à toi"] for m in mots]
                  + [[" / ".join(f"« {x} »" for x in a["phrases"][:3]), decrire(a), f"{a.get('fois', 1)} fois"] for a in appris]
                  + [[f"« {r['mot']} »", r.get("fait", ""), "routine"] for r in routines])
    try:
        from . import artefacts
        artefacts.montrer("liste", "Ce que j'ai appris de toi", {"style": "tableau", "colonnes": ["Quand tu dis", "Je comprends", "Vu"],
                                                                 "lignes": lignes[:40], "intro": "", "conclusion":
                                                                 "« Oublie le raccourci… » en retire un. « Quand je dis…, je veux dire… » en ajoute un."},
                          sous_titre=f"{len(lignes)} raccourcis et mots", ident="habitudes")
    except Exception as e:
        print(f"[habitudes] encadré : {type(e).__name__}: {e}")
    n, m = len(appris) + len(routines), len(mots)
    tete = _enumere([x for x in (f"{n} raccourci{'s' if n > 1 else ''}" if n else "", f"{m} mot{'s' if m > 1 else ''} à toi" if m else "") if x])
    ex = [f"« {a['phrases'][0]} » {decrire(a)}" if not a.get("vers") else f"« {a['phrases'][0]} » veut dire {decrire(a)}" for a in appris if not a.get("trous")][:2]
    ex += [f"{x['dit']}, c'est {x['nom']}" for x in mots][:2]
    return f"J'ai appris {tete}." + (" Par exemple : " + " ; ".join(ex) + "." if ex else "") + (" Le reste est à l'écran." if len(lignes) > len(ex) else "")


def profil() -> str:
    """« C'est quoi mes habitudes ? »"""
    usage = sorted((u for u in donnees()["usage"].values() if u.get("fois", 0) >= 3), key=lambda u: -u["fois"])
    if not usage:
        return "Je ne te connais pas encore assez : laisse-moi quelques jours."
    ouvre, reste = [u for u in usage if u["genre"] in _LIEUX], [u for u in usage if u["genre"] not in _LIEUX and u.get("dit")]
    moments = []
    for nom, h1, h2, _, _ in MOMENTS:
        x = sorted(((sum(n for h, n in (u.get("heures") or {}).items() if h1 <= int(h) < h2), u["nom"]) for u in ouvre), key=lambda z: -z[0])
        x = [n for f, n in x if f >= 3][:3]
        if x:
            moments.append({"matin": "le matin", "midi": "le midi", "apres-midi": "l'après-midi", "soir": "le soir"}[nom] + ", surtout " + _enumere(x))
    out = [f"Ce que tu ouvres le plus : {_enumere([u['nom'] for u in ouvre[:5]])}."] if ouvre else []
    if moments:
        out.append(moments[0][:1].upper() + " ; ".join(moments)[1:] + ".")
    if reste:
        out.append("Et à la maison, tu me demandes surtout " + _enumere(["« " + u["dit"] + " »" for u in reste[:3]]) + ".")
    return " ".join(out)


# --------------------------------------------------------------------------- départ : ce que les journaux savent déjà
_LIGNE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \[(\w+)\] (.*)$")


def _appel(texte: str) -> tuple[str, dict] | None:
    """« ouvrir_application(nom='excel') » → (outil, arguments) ; None si une valeur a pu être coupée (60 caractères)."""
    import ast
    m = re.fullmatch(r"(\w+)\((.*)\)", texte.strip(), re.S)
    if not m:
        return None
    try:
        noeud = ast.parse(f"f({m.group(2)})", mode="eval").body
        args = {k.arg: ast.literal_eval(k.value) for k in noeud.keywords}
    except (SyntaxError, ValueError):
        return None
    for k, v in args.items():
        if isinstance(v, str) and len(v) >= 60:             # coupé dans le journal : un chemin se retrouve sur la carte du PC
            from . import carte_pc
            c = {e["chemin"] for e in carte_pc._etat.get("entrees") or [] if os.path.normcase(e["chemin"]).startswith(os.path.normcase(v))} if k == "chemin" else ()
            if len(c) != 1:
                return None
            args[k] = c.pop()
    if any("•••" in str(v) for v in args.values()):
        return None
    return m.group(1), args


def echanges_passes(journal: Path, ordres: Path) -> list[dict]:
    """Les demandes des journaux : {"t", "phrase", "outils": [{outil, arguments, ok}], "direct", "reponse"}, dans l'ordre."""
    out: list[dict] = []
    try:
        lignes = journal.read_text(encoding="utf-8", errors="replace").splitlines()[-40000:]
    except OSError:
        lignes = []
    cur = None
    for ln in lignes:
        m = _LIGNE.match(ln)
        if not m:
            continue
        quand, genre, texte = m.groups()
        if genre == "vous":
            try:
                t = dt.datetime.strptime(quand, "%Y-%m-%d %H:%M:%S").timestamp()
            except ValueError:
                continue
            cur = {"t": t, "phrase": texte, "outils": [], "direct": False, "reponse": "", "sur": True}
            out.append(cur)
        elif cur is not None and genre == "outil":
            got = _appel(texte)
            cur["outils"].append({"outil": got[0], "arguments": got[1], "ok": True} if got else {"outil": texte.split("(")[0], "arguments": {}, "ok": True})
            cur["sur"] = cur["sur"] and got is not None
        elif cur is not None and genre == "erreur":
            nom = texte.split(" : ")[0].strip()
            x = next((x for x in reversed(cur["outils"]) if x["outil"] == nom), None)
            if x is not None:
                x["ok"] = False
        elif cur is not None and genre == "direct":
            cur["direct"] = " en " in texte and "échec" not in texte
        elif cur is not None and genre == "jarvis":
            cur["reponse"] = texte
    try:                                                    # le journal des ordres dit quels outils ont vraiment réussi
        lus = [json.loads(x) for x in ordres.read_text(encoding="utf-8", errors="replace").splitlines()[-20000:] if x.startswith("{")]
    except (OSError, ValueError):
        lus = []
    par_phrase: dict[str, list] = {}
    for x in lus:
        try:
            par_phrase.setdefault(str(x["ordre"])[:300], []).append((dt.datetime.strptime(x["heure"], "%Y-%m-%d %H:%M:%S").timestamp(), x))
        except (KeyError, TypeError, ValueError):
            continue
    for e in out:
        x = next((x for t, x in par_phrase.get(e["phrase"][:300], []) if -5 <= t - e["t"] <= 600), None)
        if x is not None:
            rates = [str(o.get("nom")) for o in x.get("outils") or [] if not o.get("ok")]
            for o in e["outils"]:
                if o["outil"] in rates:
                    o["ok"] = False
                    rates.remove(o["outil"])
            e["direct"] = e["direct"] or x.get("voie") == "direct"
    return out


def importer(dossier: Path | None = None) -> dict:
    """Au premier lancement : habitudes et raccourcis tirés des journaux déjà sur le PC. Prudent : une phrase n'est gardée
    que si la même action a suivi deux fois, ou si ce qui s'est ouvert porte le nom qu'il a dit ; jamais une demande corrigée."""
    base = dossier or _config.DATA
    ech = echanges_passes(base / "journal.log", base / "journal-ordres.jsonl")
    limite = _maintenant().timestamp() - 120 * 86400
    ech = [e for e in ech if e["t"] >= limite and not e["phrase"].startswith("[")]
    vus: dict[str, list] = {}
    n_usage = 0
    for i, e in enumerate(ech):                             # le verrou est rendu entre deux échanges : il peut parler pendant ce temps
        suivant = ech[i + 1] if i + 1 < len(ech) else None
        if not e["outils"]:
            continue
        corrige = suivant is not None and suivant["t"] - e["t"] <= CORRIGE and (
            correction(suivant["phrase"]) is not None or _lire(suivant["phrase"]).cle == _lire(e["phrase"]).cle)
        with _verrou:
            for o in e["outils"]:
                if o["ok"] and o["arguments"]:
                    _compter(o["outil"], _args(o["outil"], o["arguments"]) or {}, e["t"], e["phrase"] if len(e["outils"]) == 1 else "")
                    n_usage += 1
            if e["direct"] or not e["sur"] or corrige:
                continue
            p, non = apprenable(e["phrase"], e["reponse"])
            if non:
                continue
            acts, risque, non = actions_de(p, e["outils"], dt.datetime.fromtimestamp(e["t"]))
            if not non:
                vus.setdefault(p.cle, []).append((e, p, acts, risque))
    gardes_ = 0
    for cle, xs in vus.items():
        with _verrou:
            d = donnees()
            if any(not _memes(xs[0][2], x[2]) for x in xs[1:]) or cle in d["bloques"]:
                d["bloques"][cle] = _jour()
                continue
            e, p, acts, risque = xs[-1]
            c = cible(acts[0]["outil"], acts[0]["arguments"]) if len(acts) == 1 else None
            if len(xs) < 2 and not (c and c["genre"] and lien(p, c["nom"]) >= 0.99):
                continue
            o = _direct(p.texte)
            if o is not None and len(acts) == 1 and (o.tool, str(o.args)) == (acts[0]["outil"], str(acts[0]["arguments"])) or _index()["cles"].get(p.cle):
                continue                                    # déjà compris sans modèle
            _de_cote(p, acts, risque, "journal", _maintenant().timestamp())
            _regler(_maintenant().timestamp(), force=True)
            a = _index()["cles"].get(p.cle)
            if a is not None:
                a["fois"] = max(a.get("fois", 1), len(xs))
            gardes_ += 1
    with _verrou:
        donnees()["importe"] = _jour()
        _change()
    return {"echanges": len(ech), "appris": gardes_, "usage": n_usage}


# --------------------------------------------------------------------------- entretien, en fond
def purger() -> int:
    """Ce qui n'a jamais resservi s'efface ; les surnoms vers un dossier disparu aussi."""
    with _verrou:
        d, auj, n = donnees(), _maintenant().date(), 0

        def age(x: dict) -> int:
            try:
                return (auj - dt.date.fromisoformat(x.get("dernier") or x.get("cree") or _jour())).days
            except ValueError:
                return 0
        for a in list(d["appris"]):
            if a.get("source") != "dit" and (a.get("fois", 0) <= 1 and age(a) > OUBLI or age(a) > 6 * OUBLI):
                _retirer(a, "jamais resservi")
                n += 1
        for k, m in list(d["mots"].items()):
            if m.get("source") != "dit" and (m.get("fois", 0) <= 1 and age(m) > 2 * OUBLI
                                             or m["genre"] in ("dossier", "fichier") and age(m) > 7 and not _existe(m["vers"])):
                oublier_mot(k)
                n += 1
        for k, v in list(d["bloques"].items()):
            if isinstance(v, str) and age({"dernier": v}) > 90:
                del d["bloques"][k]                         # trois mois après, on peut retenter de l'apprendre
        for k, u in list(d["usage"].items()):
            if age(u) > 120:
                del d["usage"][k]
        for u in d["usage"].values():                       # l'habitude d'aujourd'hui compte plus que celle d'il y a un an
            if u["fois"] > 400:
                u["fois"] //= 2
                u["heures"] = {k: v // 2 for k, v in (u.get("heures") or {}).items() if v // 2}
        if n:
            _change()
        return n


def tour(core) -> None:
    """Un passage du fil de fond (souvenirs.tour), toutes les cinq secondes : presque toujours rien à faire."""
    if not actif():
        return
    now = time.time()
    if now - _etat["tour"] < 20:
        return
    _etat["tour"] = now
    from .tools.souvenirs import libre
    with _verrou:
        if donnees()["attente"]:
            _regler(_maintenant().timestamp())
        _index()                                            # prêt avant la prochaine demande
    if not libre(core):
        return
    if not donnees()["importe"]:
        r = importer()
        _log(f"départ : {r['echanges']} échanges relus, {r['appris']} raccourcis repris")
        return
    if now - _etat.get("purge", 0) > 86400:
        _etat["purge"] = now
        purger()
    proposer(core)
    if now - _etat.get("sens_t", 0) > 120:
        _etat["sens_t"] = now
        preparer_sens(now - float(getattr(core, "last", 0) or 0) < 900)
