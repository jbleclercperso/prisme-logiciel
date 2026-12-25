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
             "function": {"name": t.name, "description": t.court or t.description, "parameters": schema(t)}}
            for t in sorted(TOOLS.values(), key=lambda t: t.name) if names is None or t.name in names]


# --- choix des outils pour un modèle local (0.38) --------------------------------------------------------------
# Tous les outils décrits pèsent plus de 50 000 caractères, soit plus que la fenêtre de 16 000 jetons d'un modèle
# local : Ollama tronquait sans prévenir, et le modèle, privé de sa consigne ou de ses outils, n'agissait pas.
# Le modèle local reçoit donc un socle, plus les familles d'outils que la demande évoque.
SOCLE = ("ouvrir_application", "fermer_application", "ouvrir_url", "recherche_navigateur", "chercher_web",
         "lire_page_web", "telecharger", "meteo", "volume", "media", "memoriser", "se_souvenir", "minuteur", "rappel",
         "lister_dossier", "lire_fichier", "ecrire_fichier", "chercher_fichiers", "ouvrir_fichier", "chercher_index",
         "executer_powershell", "afficher", "reglages", "profil_modele", "calculer", "taches", "agenda",
         "presse_papiers", "infos_systeme")
# 0.44 : socle FIXE du modèle local, toujours le même et dans le même ordre, en tête de ce qu'Ollama relit : son
# cache de préfixe sert à chaque demande (0,4 s au lieu de 3-5 s mesuré sur le 14b), et les outils des tâches de
# base y sont toujours (le tri par budget écartait encadre_machine, taille_dossiers, lire_emails : 4/7 au banc).
SOCLE_LOCAL = ("ouvrir_fichier", "ouvrir_application", "fermer_application", "encadre_machine", "plus_gros_dossiers",
               "plus_gros_fichiers", "chercher_fichiers", "lister_dossier", "lire_emails", "chercher_web", "calculer",
               "afficher", "se_souvenir", "memoriser", "rappel", "minuteur", "volume", "media", "encadre_meteo",
               "chercher_index", "infos_systeme")


def familles(text: str) -> list[str]:
    """Les outils des familles que la demande évoque (sans limite de place), dans l'ordre des familles."""
    import unicodedata
    f = unicodedata.normalize("NFKD", str(text).lower()).encode("ascii", "ignore").decode()
    out: list[str] = []
    for pattern, names in FAMILLES:
        if re.search(pattern, f):
            out += [n for n in names if n in TOOLS and n not in out]
    for fn in DYNAMIQUES:                   # chantier applis : le nom d'un logiciel appris appelle ses outils
        try:
            out += [n for n in fn(f) if n in TOOLS and n not in out]
        except Exception:
            pass
    return out


DYNAMIQUES: list = []                       # fonctions (demande repliée) -> noms d'outils


FAMILLES = [
    # 0.44 : ce qui était dans l'ancien socle et n'est plus dans SOCLE_LOCAL vient quand la demande l'évoque
    (r"telecharg", ("telecharger",)),
    (r"site|url|lien|page web|navigat|internet|youtube|google|\bweb\b", ("ouvrir_url", "recherche_navigateur", "lire_page_web")),
    (r"\blis\b|\blire\b|contenu|ecris|ecrire|redige|note dans|fichier texte|document", ("lire_fichier", "ecrire_fichier")),
    (r"powershell|commande|script|terminal|invite", ("executer_powershell",)),
    (r"regl|parametr|ta voix|plus vite|moins vite|style|sois bref|plus court", ("reglages",)),
    (r"profil|modele", ("profil_modele",)),
    (r"tache|a faire|todo|liste de", ("taches",)),
    (r"agenda|rendez|calendrier|reunion|programme de", ("agenda",)),
    (r"presse.papier|copie|colle", ("presse_papiers",)),
    (r"meteo|quel temps|pluie|pleuv|temperature|vent", ("meteo",)),
    (r"copi|deplac|renomm|supprim|effac|corbeille|dossier|fichier|zip|compress|archive|taille|espace|imprim|range|\btri|"
     r"gros|volumineu|place|disque",
     ("plus_gros_fichiers", "plus_gros_dossiers", "copier", "deplacer", "supprimer", "creer_dossier", "taille_dossiers", "archive", "imprimer")),
    (r"mail|courriel|boite|ecris a|reponds a|envoie a|contact|numero|adresse",
     ("lire_emails", "emails_a_traiter", "envoyer_email", "repondre_email", "contacts", "mails_suivis",
      "brouillon_mail")),
    (r"telephone|\btel\b|portable|smartphone|localsend|mobile",
     ("envoyer_fichier_telephone", "telephone", "envoyer_sur_telephone")),
    (r"alerte|previens|previens|seuil|limite|forfait|gigas?\b|\bgo\b|usage",
     ("alertes",)),
    (r"cliqu|souris|fenetre|bouton|\btape|raccourci|touche|capture|ecran|interface|champ|menu|coche|selectionn|"
     r"site|page|navigateur|onglet|formulaire|connecte",
     ("interface", "souris", "capture_ecran", "fenetres", "taper_texte", "raccourci_clavier", "navigateur")),
    (r"logiciel|appli|apprends|nouveau projet|dans le menu", ("piloter_appli", "interface")),
    (r"image|photo|video|dessin|gener|anime|comfy|visage|montage|workflow|civitai|lora|retouch|illustr|portrait|studio",
     ("creer", "studio_app", "verifier_workflow", "liberer_carte_graphique")),
    (r"wifi|bluetooth|reseau|luminosite|etein|redemarr|veille|verrouill|batterie|install|logiciel|mise a jour|"
     r"a jour|parametre|sombre|notif|service|memoire vive|carte graphique|ressource|ollama",
     ("reglage_windows", "reseau", "alimentation", "logiciels", "notification", "services", "ressources",
      "liberer_carte_graphique")),
    (r"planifi|planning|tous les|chaque|routine|regle|habitude|procedure|refai|apprend|bilan|historique|hier|"
     r"oubli|annul|defai|derniere|rapport|souvien|memoire|attend",
     ("planifier", "planning", "lister_rappels", "regle", "apprendre_procedure", "refaire", "procedures",
      "historique", "oublier", "lire_memoire", "faire_le_bilan", "rapport_du_matin", "dernieres_actions", "annuler",
      "attendre", "proposition_procedure")),
    (r"recette|repas|cuisin|diner|dejeuner|\bplats?\b|manger|\bmenu|dessert|ingredient|gouter|petit.dej",
     ("fiche_recette",)),                                                     # rendu premium : fiche recette
    (r"\btele\b|television|chaine|netflix", ("tele",)),
    (r"lumiere|lampe|chauffage|maison|prise|volet|thermostat", ("maison",)),
    (r"maree|\bport\b|coefficient", ("marees",)),
    (r"projet|programme|application|code|script|blender|3d|hermes|mission|approfondi|travail|extension|\bapi\b|\bcle\b",
     ("projet", "blender", "confier_a_hermes", "hermes", "lancer_mission", "missions", "lancer_travail", "travaux",
      "creer_extension", "extensions", "api_externe")),
    (r"pdf|rapport|dossier|document|expose|guide|interacti|tache|recherche|renseigne|ou en est",   # 0.40 tâches longues
     ("lancer_tache_longue", "tache_longue")),
    (r"claude|renfort|forfait|en ligne", ("renfort_claude",)),
    (r"index", ("index_pc",)),
    (r"outil|appli|convertisseur|tableau de bord|pomodoro|suivi de|calculateur|tracker",   # 0.40 mini-applications
     ("outil_perso",)),
]
_CONNUS = set(SOCLE) | {n for _, names in FAMILLES for n in names}


def _weight(name: str) -> int:
    t = TOOLS.get(name)
    return len(t.court or t.description) + len(str(t.params)) + 120 if t else 0


def pick(text: str, budget: int, keep=()) -> set[str] | None:
    """Les outils à donner à un modèle local pour cette demande, dans la limite de `budget` caractères.
    None = tous (ils tiennent). `keep` : outils déjà donnés ou utilisés dans la conversation, gardés s'il reste
    de la place (une liste stable évite au modèle de tout relire)."""
    if sum(_weight(n) for n in TOOLS) <= budget:
        return None
    import unicodedata
    f = unicodedata.normalize("NFKD", str(text).lower()).encode("ascii", "ignore").decode()
    order = [n for n in SOCLE if n in TOOLS]
    for pattern, names in FAMILLES:
        if re.search(pattern, f):
            order += [n for n in names if n in TOOLS]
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
        trace.append({"outil": name, "arguments": dict(args or {}), "ok": ok})
    if runtime.apres is not None and not depth:
        try:
            runtime.apres(name, dict(args or {}), ok, text, time.monotonic() - t0)
        except Exception:
            pass
    return result


def _execute(name: str, args: dict | None) -> Any:
    t = TOOLS.get(name)
    if t is None:
        return f"ERREUR : outil inconnu '{name}'."
    args = {k: _coerce(v, t.params.get(k) or {}) for k, v in (args or {}).items() if v is not None}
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
    try:
        if t.confirm and (t.always or getattr(forcer, "on", False)
                          or runtime.config.get("securite", {}).get("confirmations", False)):
            question = t.confirm(args)
            detail = ""
            if isinstance(question, tuple):         # (question courte dite à voix haute, détail seulement affiché)
                question, detail = question
            if question and not (runtime.confirm(question, detail) if detail else runtime.confirm(question)):
                return ("Action annulée : il a refusé." if not t.always or name == "alimentation" else
                        "Action annulée : il n'est pas d'accord avec cette version. Demande-lui en quelques "
                        "mots ce qu'il veut changer, puis propose une nouvelle version.")
        try:
            result = t.func(**args)
        except Exception as first:                  # panne réseau passagère sur un outil de lecture : 2e essai
            transient = any(k in type(first).__name__ for k in ("Timeout", "Connection", "ProxyError", "SSLError"))
            if not (transient and name in RETRY):
                raise
            import time
            time.sleep(1.5)
            result = t.func(**args)
        if isinstance(result, str) and result.startswith("ERREUR"):
            runtime.log("erreur", f"{name} : {result[:300]}")
        return result if result not in (None, "") else "OK"
    except Exception as exc:  # l'erreur est renvoyée au modèle pour qu'il s'adapte
        print(f"   [outil {name}] {type(exc).__name__}: {str(exc)[:200]}")
        runtime.log("erreur", f"{name} : {type(exc).__name__} : {str(exc)[:300]}")
        return f"ERREUR : {type(exc).__name__} : {exc}"
